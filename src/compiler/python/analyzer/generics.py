"""Generic inference, validation, and instance closure."""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from typing import TYPE_CHECKING

from src.compiler.python.abi.generated import HOSTED_GENERIC_ARGUMENT_NESTING_LIMIT
from src.compiler.python.analyzer.gpu import GpuCallTypes
from src.compiler.python.analyzer.program import (
    ClassCallableIdentity,
    ClassCallableKind,
    DeclarationIndex,
    GenericClassCallableDependency,
    GenericMethodInstanceDependency,
    GenericTemplateDependency,
)
from src.compiler.python.analyzer.types import TypeIdentity, TypeShapeError
from src.compiler.python.frontend.native.models import NativeHeaderSource, NativeInstantiatedProjection
from src.compiler.python.frontend.sources import CompilerStdlibSource
from src.compiler.python.syntax.ast.generated import (
    AssignExpr,
    BinaryExpr,
    FieldDecl,
    FunctionDecl,
    Identifier,
    LambdaExpr,
    MethodDecl,
    PropertyDecl,
    TypeExpr,
)

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalysisSession
    from src.compiler.python.analyzer.types import TypeSystem

_UNREGISTERED_GENERIC_INSTANCE_BASES = frozenset(
    {"Array", "Atomic", "List", "Map", "Mutex", "Set", "Span", "Thread", "Vector"}
)
_RUNTIME_GENERIC_ARITIES = {
    "Array": 1,
    "Atomic": 1,
    "List": 1,
    "Map": 2,
    "Mutex": 1,
    "Set": 1,
    "Span": 1,
    "Thread": 1,
    "Vector": 1,
}
_RUNTIME_GENERIC_MIN_ARITIES = {"Tuple": 2, "__fn_ptr": 1, "__realtime_fn_ptr": 1}
# The realtime plain-data payload rules a specialization must keep: the
# container, how its payload is named, the rule, and whether the payload must
# be atomic (otherwise realtime POD). A template's own payload is checked when
# the template is declared; these recheck it under each specialization's
# arguments.
_REALTIME_PAYLOAD_RULES = {
    "OwnedBuffer": ("OwnedBuffer<T> payload", "must be realtime POD without managed or atomic ownership", False),
    "SPSCQueue": ("SPSCQueue<T> payload", "must be realtime POD without managed ownership", False),
    "MPSCQueue": ("MPSCQueue<T> payload", "must be realtime POD without managed ownership", False),
    "SlabPool": ("SlabPool<T> payload", "must be realtime POD without managed ownership", False),
    "ArenaSlice": ("ArenaSlice<T> payload", "must be realtime POD without managed ownership", False),
    "Span": ("Span<T> element type", "must be realtime POD without managed ownership", False),
    "AtomicBuffer": ("AtomicBuffer<T> payload", "must be bool, int, uint, or a raw pointer", True),
    "Atomic": ("Atomic<T> payload", "must be bool, int, uint, or a raw pointer", True),
}


@dataclass(frozen=True)
class GenericMethodInferencePlan:
    arguments: tuple
    bindings: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class GenericSpecializationScanPlan:
    """Cached type and binary-operator facts revisited under substitutions."""

    type_uses: tuple[tuple[TypeExpr, frozenset[str]], ...]
    binary_operations: tuple[AssignExpr | BinaryExpr, ...]


@dataclass(frozen=True)
class RealtimePayloadCheck:
    """An instantiation site whose payloads are checked after finite closure."""

    site_name: str
    members: tuple
    substitutions: dict[str, TypeExpr]
    line: int
    col: int


class GenericAnalyzer:
    """Generic inference, validation, and instance closure."""

    def __init__(self, session: AnalysisSession, index: DeclarationIndex, types: TypeSystem) -> None:
        self.session = session
        self.index = index
        self.types = types
        # r13: one refusal per call site, whether the call check or the
        # dependency collector reaches the inferred arguments first.
        self._flexible_array_refusals: set[tuple[str, int, int]] = set()
        # The declaration whose specialization is being scanned, as (class,
        # method or None); the type-parameter use graph its uses add to;
        # whether it holds a growing cycle (which stops derived
        # specialization); and whether specialization was refused (which ends
        # it).
        self._scope: tuple[str, str | None] | None = None
        # The generic method of the scanned class instance whose body or
        # signature is being scanned, as (class, method).
        self._member_method: tuple[str, str] | None = None
        self._uses: dict[tuple, None] = {}
        self._successors: dict[str, set[str]] = {}
        self._growth_found = False
        self._expansion_refused = False
        self._realtime_checks: list[RealtimePayloadCheck] = []

    def type_of(self, expression):
        """Read a type fact produced by ExpressionAnalyzer."""
        return self.session.node_types.get(id(expression))

    def collect_native_callback_instances(self, program) -> None:
        """Select the ordinary stdlib methods used by generated stored bindings."""
        for declaration in self.session.declarations(program):
            origin = getattr(declaration, "source_file", None)
            if not isinstance(origin, NativeHeaderSource):
                continue
            for method in (
                (declaration,) if isinstance(declaration, FunctionDecl) else getattr(declaration, "members", ())
            ):
                contract = (
                    origin.call_contract if method is declaration else origin.methods.get(getattr(method, "name", ""))
                )
                if contract and (
                    (contract.copied_result and contract.copied_result.kind == "bytes")
                    or (contract.record_snapshot and contract.record_snapshot.byte_field)
                ):
                    owner = self.index.class_table.get("Bytes")
                    if (
                        owner is None
                        or not CompilerStdlibSource.authenticated(getattr(owner.constructor, "source_file", None))
                        or not CompilerStdlibSource.authenticated(
                            getattr(owner.methods.get("fromRaw"), "source_file", None)
                        )
                    ):
                        self.session.error(
                            "Copied native bytes require authenticated import Library.Bytes", method.line, method.col
                        )
                    else:
                        self.record_class_method_use(TypeExpr(base="Bytes"), "fromRaw")
                if contract and any(
                    isinstance(callback, NativeInstantiatedProjection) for callback in contract.callbacks
                ):
                    self._collect_instantiated_root(contract.callbacks[0], method)
                    continue
                if contract and (contract.com_sink is not None or contract.java_natives is not None):
                    # A COM sink's or Java natives registration is a CallbackContext
                    # whose token owns its record.
                    context = method.return_type
                    self._require_callback_methods(
                        [
                            (context, self._STORED_CONTEXT_METHODS),
                            (context.generic_args[1], ("unregister", "close")),
                        ],
                        method,
                    )
                    continue
                if not contract or not any(callback.unregister or callback.one_shot for callback in contract.callbacks):
                    continue
                if getattr(contract.callbacks[0], "realtime", None) is not None:
                    state = self.index.class_table.get("CallbackState")
                    if state is None or not CompilerStdlibSource.authenticated(
                        getattr(state.constructor, "source_file", None)
                    ):
                        self.session.error(
                            "Stored native callbacks require import Library.Callback", method.line, method.col
                        )
                    else:
                        for owner_name, names in (
                            ("CallbackScope", ("createNative",)),
                            ("CallbackState", ("activationGate", "finishActivation")),
                        ):
                            for name in names:
                                self.record_class_method_use(TypeExpr(base=owner_name), name)
                    continue
                context = method.return_type
                result = context if contract.callbacks[0].one_shot and context.base == "CallbackResult" else None
                if result:
                    context = context.generic_args[1]
                required = self._STORED_CONTEXT_METHODS
                dependencies = [(context, required)]
                if contract.callbacks[0].one_shot:
                    dependencies = [(context, (*required, "complete"))]
                elif getattr(contract.callbacks[0], "registration_contexts", ()):
                    # A stored C registration's token owns its native holder.
                    dependencies.append((context.generic_args[1], ("unregister", "close")))
                elif (
                    contract.callbacks[0].unregister.signature.parameters
                    and not contract.callbacks[0].unregister.class_method
                ):
                    dependencies.append((context.generic_args[1], ("publish", "source", "value")))
                if result:
                    dependencies.append((result, ()))
                self._require_callback_methods(dependencies, method)

    # The CallbackContext methods every generated stored registration calls.
    _STORED_CONTEXT_METHODS = (
        "activate",
        "publish",
        "abortActivation",
        "enter",
        "leave",
        "close",
        "cancel",
        "pollCompletion",
    )

    def _require_callback_methods(self, dependencies, method) -> None:
        """Instantiate each authenticated Library.Callback type a generated adapter calls, with those methods."""
        for value_type, methods in dependencies:
            owner = self.index.class_table.get(value_type.base)
            if (
                owner is None
                or not CompilerStdlibSource.authenticated(getattr(owner.constructor, "source_file", None))
                or any(
                    not CompilerStdlibSource.authenticated(getattr(owner.methods.get(name), "source_file", None))
                    for name in methods
                )
            ):
                self.session.error("Stored native callbacks require import Library.Callback", method.line, method.col)
                continue
            self.collect_type_instances(value_type)
            for name in methods:
                self.record_class_method_use(value_type, name)

    def _collect_instantiated_root(self, callback, method) -> None:
        """An SDK-instantiated adapter enters its receiver through an authenticated CallbackRoot.

        An instance-scoped adapter also roots its factory, and each instance
        roots the receiver the factory creates.
        """
        if callback.scoped_super:
            context = TypeExpr(
                base="CallbackContext",
                generic_args=[method.params[0].type, TypeExpr(base="void", pointer_depth=1)],
                pointer_depth=1,
            )
            self._require_callback_methods([(context, (*self._STORED_CONTEXT_METHODS, "isOpen"))], method)
            return
        receivers = [method.params[callback.parameter_index].type]
        if callback.factory:
            receivers.append(TypeExpr(base=callback.interface, pointer_depth=1))
        methods = ("isOpen", "enter", "leave")
        owner = self.index.class_table.get("CallbackRoot")
        if (
            owner is None
            or not CompilerStdlibSource.authenticated(getattr(owner.constructor, "source_file", None))
            or any(
                not CompilerStdlibSource.authenticated(getattr(owner.methods.get(name), "source_file", None))
                for name in methods
            )
        ):
            self.session.error("Instantiated native adapters require import Library.Callback", method.line, method.col)
            return
        for receiver in receivers:
            root = TypeExpr(base="CallbackRoot", generic_args=[receiver], pointer_depth=1)
            self.collect_type_instances(root)
            for name in methods:
                self.record_class_method_use(root, name)

    def close_generic_instance_graph(self) -> None:
        """Discover concrete generic types used by instantiated templates.

        Initial semantic analysis records source-level specializations.  This pass
        then walks each concrete class and generic-method instance under its type
        substitution map.  Newly found instances extend the work queue; structural
        keys make recursive/self-referential templates terminate deterministically.
        """
        processed_classes: set[tuple] = set()
        processed_methods: set[tuple] = set()
        scan_plans: dict[int, GenericSpecializationScanPlan] = {}
        saved_class = self.session.current_class
        saved_method = self.session.current_method
        self.session.current_class = None
        self.session.current_method = None
        try:
            while True:
                class_work = self._pending_classes(processed_classes)
                method_work = self._pending_methods(processed_methods)
                if not class_work and (not method_work):
                    self._close_template_dependencies()
                    class_work = self._pending_classes(processed_classes)
                    method_work = self._pending_methods(processed_methods)
                    if not class_work and (not method_work):
                        self._report_growth()
                        if not self._expansion_refused:
                            self._validate_realtime_checks()
                        return
                for base, args, key in class_work:
                    processed_classes.add(key)
                    self._scan_class_instance(base, args, scan_plans)
                    if self._expansion_refused:
                        return
                for owner, name, class_args, method_args, key in method_work:
                    processed_methods.add(key)
                    self._scan_method_instance(owner, name, class_args, method_args, scan_plans)
                    if self._expansion_refused:
                        return
        finally:
            self.session.current_class = saved_class
            self.session.current_method = saved_method

    def _pending_classes(self, processed):
        work = []
        for base, instances in self.session.generic_instances.items():
            for args in instances:
                key = self.types.generic_instance_key(base, args)
                if key not in processed:
                    work.append((base, tuple(args), key))
        return work

    def _pending_methods(self, processed):
        work = []
        for (owner, name), instances in self.session.generic_method_instances.items():
            for class_args, method_args in instances:
                key = (
                    owner,
                    name,
                    tuple(self.types.type_shape_key(arg) for arg in class_args),
                    tuple(self.types.type_shape_key(arg) for arg in method_args),
                )
                if key not in processed:
                    work.append((owner, name, tuple(class_args), tuple(method_args), key))
        return work

    def _scan_class_instance(self, base, args, scan_plans) -> None:
        cls = self.index.class_table.get(base)
        if cls is None or not cls.generic_params:
            return
        previous = self._scope
        self._scope = (base, None)
        try:
            self._scan_class_members(cls, base, args, scan_plans)
        finally:
            self._scope = previous

    def _scan_class_members(self, cls, base, args, scan_plans) -> None:
        substitutions = dict(zip(cls.generic_params, args))
        if cls.parent and cls.parent_generic_args:
            parent_type = TypeExpr(base=cls.parent, generic_args=list(cls.parent_generic_args), pointer_depth=1)
            resolved_parent = self.types.substitute_type(parent_type, substitutions)
            if resolved_parent is not None and resolved_parent.generic_args:
                self._validate_specialized_contracts(resolved_parent, resolved_parent.line, resolved_parent.col)
                self._record_uses(parent_type)
                self.collect_type_instances(resolved_parent)
        scanned: set[int] = set()
        for _storage_name, member in cls.instance_storage:
            owner = self._member_owner(cls, base, member)
            target_member, member_subs = self._member_scan_target(base, args, member, owner, substitutions)
            self._scan_value(target_member, member_subs, (), scan_plans)
            scanned.add(id(member))
        for name, field in cls.fields.items():
            if id(field) not in scanned:
                owner = cls.field_owners.get(name, base)
                target_field, field_subs = self._member_scan_target(base, args, field, owner, substitutions)
                self._scan_value(target_field, field_subs, (), scan_plans)
        for name, field in cls.static_fields.items():
            owner = cls.field_owners.get(name, base)
            target_field, field_subs = self._member_scan_target(base, args, field, owner, substitutions)
            self._scan_value(target_field, field_subs, (), scan_plans)
        for name, prop in cls.properties.items():
            owner = cls.property_owners.get(name, base)
            target_prop, prop_subs = self._member_scan_target(base, args, prop, owner, substitutions)
            self._scan_value(target_prop, prop_subs, (), scan_plans)
        for name, prop in cls.static_properties.items():
            owner = cls.property_owners.get(name, base)
            target_prop, prop_subs = self._member_scan_target(base, args, prop, owner, substitutions)
            self._scan_value(target_prop, prop_subs, (), scan_plans)
        if cls.constructor is not None:
            self._scan_value(cls.constructor, substitutions, (), scan_plans)
        for name, method in cls.methods.items():
            if method.is_constructor:
                continue
            owner = cls.method_owners.get(name, base)
            target_method, method_subs = self._member_scan_target(base, args, method, owner, substitutions)
            previous = self._member_method
            self._member_method = (base, name) if target_method.generic_params else None
            try:
                self._scan_value(target_method, method_subs, tuple(target_method.generic_params), scan_plans)
            finally:
                self._member_method = previous

    @staticmethod
    def _member_owner(cls, base, member):
        name = getattr(member, "name", "")
        if name in cls.field_owners:
            return cls.field_owners[name]
        return cls.property_owners.get(name, base)

    def _member_scan_target(self, base, args, member, owner, substitutions):
        if owner == base:
            return member, substitutions
        owner_cls = self.index.class_table.get(owner)
        member_subs = self.types.ancestor_substitution(base, args, owner)
        if owner_cls is None:
            return member, member_subs
        name = getattr(member, "name", "")
        if isinstance(member, FieldDecl):
            if member.access == "class":
                return owner_cls.static_fields.get(name, member), member_subs
            return owner_cls.fields.get(name, member), member_subs
        if isinstance(member, PropertyDecl):
            table = owner_cls.static_properties if member.access == "class" else owner_cls.properties
            return table.get(name, member), member_subs
        if isinstance(member, MethodDecl):
            return owner_cls.methods.get(name, member), member_subs
        return member, member_subs

    def _scan_method_instance(self, owner, name, class_args, method_args, scan_plans) -> None:
        cls = self.index.class_table.get(owner)
        if cls is None:
            return
        definition_owner = cls.method_owners.get(name, owner)
        definition_cls = self.index.class_table.get(definition_owner) or cls
        method = definition_cls.methods.get(name) or cls.methods.get(name)
        if method is None:
            return
        substitutions = self.types.ancestor_substitution(owner, class_args, definition_owner)
        substitutions.update(zip(method.generic_params, method_args))
        previous = self._scope
        self._scope = (owner, name)
        try:
            self._scan_value(method, substitutions, (), scan_plans)
        finally:
            self._scope = previous

    def record_class_method_use(self, receiver_type: TypeExpr | None, method_name: str) -> None:
        """Record demand for one ordinary method on a generic class instance."""
        self.record_class_callable_use(receiver_type, "method", method_name)

    def record_class_callable_use(
        self,
        receiver_type: TypeExpr | None,
        kind: ClassCallableKind,
        callable_name: str,
    ) -> None:
        """Record one method or property-accessor demand on a generic instance."""
        receiver = self.types.canonical_type(receiver_type)
        bucket = self._active_template_dependency_bucket()
        cls = self.index.class_table.get(receiver.base) if receiver is not None else None
        if cls is None:
            active_parameters = self._active_template_parameter_names()
            if (
                receiver is not None
                and bucket is not None
                and self.types.type_references_names(receiver, active_parameters)
            ):
                self._append_dependency(
                    bucket,
                    GenericClassCallableDependency(
                        receiver,
                        ClassCallableIdentity(receiver.base, kind, callable_name),
                    ),
                )
            return
        self.session.callable_owner_demands.add(receiver.base)
        if not cls.generic_params:
            return
        callable_identity = ClassCallableIdentity(receiver.base, kind, callable_name)
        if kind == "method":
            member = cls.methods.get(callable_name)
            if member is None or member.generic_params:
                return
        elif kind == "get":
            member = cls.properties.get(callable_name) or cls.static_properties.get(callable_name)
            if member is None or not member.has_getter:
                return
        elif kind == "set":
            member = cls.properties.get(callable_name) or cls.static_properties.get(callable_name)
            if member is None or not member.has_setter:
                return
        else:
            raise ValueError(f"unknown class callable kind: {kind}")
        dependency = GenericClassCallableDependency(receiver, callable_identity)
        if bucket is not None:
            self._append_dependency(bucket, dependency)
            return
        self._select_class_callable(receiver, callable_identity)

    def _active_template_parameter_names(self) -> frozenset[str]:
        names = set(self.session.declaration_type_parameters)
        if self.session.current_class is not None:
            names.update(self.session.current_class.generic_params)
        if self.session.current_method is not None:
            names.update(self.session.current_method.generic_params)
        return frozenset(names)

    def _active_template_dependency_bucket(self) -> list[GenericTemplateDependency] | None:
        """Return the dependency list owned by the active generic template body."""
        current_class = self.session.current_class
        current_method = self.session.current_method
        if current_class is not None and current_method is not None and current_method.generic_params:
            return self.session.generic_method_callable_dependencies.setdefault(
                (current_class.name, current_method.name), []
            )
        if current_class is not None and current_class.generic_params:
            owner_identity = self.session.current_class_callable
            if owner_identity is None:
                return self.session.generic_class_lifecycle_dependencies.setdefault(current_class.name, [])
            return self.session.generic_class_callable_dependencies.setdefault(owner_identity, [])
        return None

    def _close_template_dependencies(self) -> None:
        """Close template bodies over concrete method and class-callable demand."""
        processed_lifecycles: set[tuple] = set()
        processed_methods: set[tuple] = set()
        processed_callables: set[tuple] = set()
        while True:
            if self._expansion_refused:
                return
            pending: list[tuple[tuple[GenericTemplateDependency, ...], dict[str, TypeExpr], object]] = []

            for owner, dependencies in tuple(self.session.generic_class_lifecycle_dependencies.items()):
                cls = self.index.class_table.get(owner)
                if cls is None:
                    continue
                for arguments in tuple(self.session.generic_instances.get(owner, ())):
                    key = (owner, tuple(self.types.type_shape_key(argument) for argument in arguments))
                    if key in processed_lifecycles:
                        continue
                    processed_lifecycles.add(key)
                    pending.append(
                        (
                            tuple(dependencies),
                            dict(zip(cls.generic_params, arguments)),
                            (owner, None),
                        )
                    )

            for (instance_owner, method_name), instances in tuple(self.session.generic_method_instances.items()):
                cls = self.index.class_table.get(instance_owner)
                method = cls.methods.get(method_name) if cls is not None else None
                if cls is None or method is None:
                    continue
                definition_owner = cls.method_owners.get(method_name, instance_owner)
                dependencies = tuple(
                    self.session.generic_method_callable_dependencies.get((definition_owner, method_name), ())
                )
                for class_arguments, method_arguments in tuple(instances):
                    key = (
                        instance_owner,
                        method_name,
                        tuple(self.types.type_shape_key(argument) for argument in class_arguments),
                        tuple(self.types.type_shape_key(argument) for argument in method_arguments),
                    )
                    if key in processed_methods:
                        continue
                    processed_methods.add(key)
                    substitutions = self.types.ancestor_substitution(instance_owner, class_arguments, definition_owner)
                    substitutions.update(zip(method.generic_params, method_arguments))
                    pending.append((dependencies, substitutions, (instance_owner, method_name)))

            for callable_identity, instances in tuple(self.session.generic_class_callable_instances.items()):
                cls = self.index.class_table.get(callable_identity.owner)
                if cls is None:
                    continue
                for arguments in instances:
                    key = (
                        callable_identity,
                        tuple(self.types.type_shape_key(arg) for arg in arguments),
                    )
                    if key in processed_callables:
                        continue
                    processed_callables.add(key)
                    dependencies = tuple(self.session.generic_class_callable_dependencies.get(callable_identity, ()))
                    pending.append(
                        (
                            dependencies,
                            dict(zip(cls.generic_params, arguments)),
                            (callable_identity.owner, None),
                        )
                    )

            if not pending:
                return
            for dependencies, substitutions, scope in pending:
                previous = self._scope
                self._scope = scope
                try:
                    for dependency in dependencies:
                        self._select_resolved_dependency(dependency, substitutions)
                        if self._expansion_refused:
                            return
                finally:
                    self._scope = previous

    def _select_resolved_dependency(
        self,
        dependency: GenericTemplateDependency,
        substitutions: dict[str, TypeExpr],
    ) -> None:
        if isinstance(dependency, GenericMethodInstanceDependency):
            class_arguments = tuple(
                self.types.substitute_type(argument, substitutions) if substitutions else argument
                for argument in dependency.class_arguments
            )
            method_arguments = tuple(
                self.types.substitute_type(argument, substitutions) if substitutions else argument
                for argument in dependency.method_arguments
            )
            if any(argument is None for argument in (*class_arguments, *method_arguments)):
                return
            self._record_method_use(dependency)
            self._select_method_dependency(
                GenericMethodInstanceDependency(
                    owner=dependency.owner,
                    method_name=dependency.method_name,
                    class_arguments=class_arguments,
                    method_arguments=method_arguments,
                    line=dependency.line,
                    col=dependency.col,
                )
            )
            return
        resolved = (
            self.types.substitute_type(dependency.receiver, substitutions) if substitutions else dependency.receiver
        )
        if resolved is None:
            return
        callable_identity = ClassCallableIdentity(
            resolved.base,
            dependency.callable.kind,
            dependency.callable.name,
        )
        self._select_class_callable(resolved, callable_identity)

    def _select_class_callable(
        self,
        receiver: TypeExpr | None,
        callable_identity: ClassCallableIdentity,
    ) -> None:
        if self._growth_found and self._scope is not None:
            return
        receiver = self.types.canonical_type(receiver)
        cls = self.index.class_table.get(receiver.base) if receiver is not None else None
        if (
            receiver is None
            or cls is None
            or not cls.generic_params
            or len(receiver.generic_args) != len(cls.generic_params)
            or callable_identity.owner != receiver.base
        ):
            return
        bucket = self.session.generic_class_callable_instances.setdefault(callable_identity, [])
        target = tuple(self.types.type_shape_key(argument) for argument in receiver.generic_args)
        if any(tuple(self.types.type_shape_key(argument) for argument in existing) == target for existing in bucket):
            return
        bucket.append(tuple(receiver.generic_args))
        if cls.parent:
            owner = (
                cls.method_owners.get(callable_identity.name, cls.name)
                if callable_identity.kind == "method"
                else cls.property_owners.get(callable_identity.name, cls.name)
            )
            if owner != cls.name:
                parent_args = self.types.parent_arguments_of(cls.name, receiver.generic_args)
                parent_cls = self.index.class_table.get(cls.parent)
                if (
                    parent_cls is not None
                    and parent_cls.generic_params
                    and len(parent_args) == len(parent_cls.generic_params)
                ):
                    parent_receiver = TypeExpr(base=cls.parent, generic_args=list(parent_args), pointer_depth=1)
                    self._select_class_callable(
                        parent_receiver,
                        ClassCallableIdentity(cls.parent, callable_identity.kind, callable_identity.name),
                    )

    def _append_dependency(
        self,
        bucket: list[GenericTemplateDependency],
        dependency: GenericTemplateDependency,
    ) -> None:
        target = self._dependency_key(dependency)
        if any(self._dependency_key(existing) == target for existing in bucket):
            return
        bucket.append(dependency)

    def _dependency_key(self, dependency: GenericTemplateDependency) -> tuple:
        if isinstance(dependency, GenericClassCallableDependency):
            return ("class_callable", self.types.type_shape_key(dependency.receiver), dependency.callable)
        return (
            "generic_method",
            dependency.owner,
            dependency.method_name,
            tuple(self.types.type_shape_key(argument) for argument in dependency.class_arguments),
            tuple(self.types.type_shape_key(argument) for argument in dependency.method_arguments),
        )

    def _scan_value(self, value, substitutions, unresolved, scan_plans) -> None:
        key = id(value)
        plan = scan_plans.get(key)
        if plan is None:
            plan = self._build_scan_plan(value)
            scan_plans[key] = plan
        substitution_names = substitutions.keys()
        for type_expr, referenced_names in plan.type_uses:
            resolved = type_expr
            specialized = bool(substitutions) and (not referenced_names.isdisjoint(substitution_names))
            if specialized:
                resolved = self.types.substitute_type(type_expr, substitutions)
            if resolved is not None and resolved.generic_args:
                if specialized:
                    self._validate_specialized_contracts(resolved, resolved.line, resolved.col)
                    self._record_uses(type_expr)
                self.collect_type_instances(resolved, unresolved)
        self._scan_binary_operator_dependencies(plan.binary_operations, substitutions)

    def _scan_binary_operator_dependencies(self, operations, substitutions) -> None:
        """Select concrete operator and conversion callables hidden by template types."""
        for operation in operations:
            compound = isinstance(operation, AssignExpr)
            target = self._specialized_node_type(operation.target if compound else operation.left, substitutions)
            source = self._specialized_node_type(operation.value if compound else operation.right, substitutions)
            if target is None or source is None:
                continue
            op = operation.op[:-1] if compound else operation.op
            resolved = self.types.operator_method(target, op, right_type=source)
            if resolved is None and not compound:
                rev = self.types.reverse_operator_method(target, source, op)
                if rev is not None:
                    self._select_class_callable(
                        source,
                        ClassCallableIdentity.method(source.base, rev[0].name),
                    )
                    continue
            if resolved is None:
                continue
            method, method_substitutions = resolved
            self._select_class_callable(
                target,
                ClassCallableIdentity.method(target.base, method.name),
            )
            if not method.params:
                continue
            expected = method.params[0].type
            if method_substitutions:
                expected = self.types.substitute_type(expected, method_substitutions)
            if self.types.requires_string_conversion(expected, source):
                self._select_class_callable(
                    source,
                    ClassCallableIdentity.method(source.base, "toString"),
                )

    def _specialized_node_type(self, node, substitutions):
        type_expr = self.session.node_types.get(id(node))
        if type_expr is None:
            return None
        resolved = self.types.substitute_type(type_expr, substitutions) if substitutions else type_expr
        return self.types.canonical_type(resolved)

    def _build_scan_plan(self, root):
        """Index type-bearing nodes once for every reused template subtree."""
        plan: list[tuple[TypeExpr, frozenset[str]]] = []
        binary_operations: list[AssignExpr | BinaryExpr] = []
        seen_values: set[int] = set()
        seen_types: set[int] = set()

        def add_type(type_expr):
            if type_expr is None or id(type_expr) in seen_types:
                return
            seen_types.add(id(type_expr))
            plan.append((type_expr, self._substitution_names(type_expr)))

        def visit(value):
            if value is None or id(value) in self.session.unreached_stdlib_bodies:
                return
            if isinstance(value, TypeExpr):
                add_type(value)
                visit(value.array_size)
                return
            if isinstance(value, (list, tuple)):
                for item in value:
                    visit(item)
                return
            if isinstance(value, dict):
                for item in value.values():
                    visit(item)
                return
            if not is_dataclass(value) or id(value) in seen_values:
                return
            seen_values.add(id(value))
            if isinstance(value, BinaryExpr) or (isinstance(value, AssignExpr) and value.op != "="):
                binary_operations.append(value)
            add_type(self.session.node_types.get(id(value)))
            for field in fields(value):
                visit(getattr(value, field.name))

        visit(root)
        return GenericSpecializationScanPlan(tuple(plan), tuple(binary_operations))

    @staticmethod
    def _substitution_names(type_expr):
        if not type_expr.generic_args:
            return frozenset((type_expr.base,))
        names: set[str] = set()
        for argument in type_expr.generic_args:
            names.update(GenericAnalyzer._substitution_names(argument))
        return frozenset(names)

    def _method_definition_context(self, cls, method, class_arguments):
        definition_owner = cls.method_owners.get(method.name, cls.name)
        definition_cls = self.index.class_table.get(definition_owner) or cls
        definition_method = definition_cls.methods.get(method.name) or method
        class_subs = self.types.ancestor_substitution(cls.name, class_arguments, definition_owner)
        return definition_method, class_subs

    def record_method_instance(self, expr, cls, method, obj_type, plan: GenericMethodInferencePlan):
        """Record or defer the monomorphization target for a generic-method call."""
        class_args = tuple(obj_type.generic_args) if obj_type.generic_args else ()
        definition_method, class_subs = self._method_definition_context(cls, method, class_args)
        method_subs = self.infer_method_type_args(plan, definition_method, class_subs)
        if method_subs is None:
            return
        method_args = tuple(method_subs[gp] for gp in definition_method.generic_params)
        dependency = GenericMethodInstanceDependency(
            owner=obj_type.base,
            method_name=definition_method.name,
            class_arguments=class_args,
            method_arguments=method_args,
            line=expr.line,
            col=expr.col,
        )
        if not self._validate_method_dependency(dependency):
            return
        self.session.generic_method_call_args[id(expr)] = method_args
        bucket = self._active_template_dependency_bucket()
        if bucket is not None:
            self._append_dependency(bucket, dependency)
            return
        self._select_method_dependency(dependency, already_validated=True)

    def _validate_method_dependency(self, dependency: GenericMethodInstanceDependency) -> bool:
        cls = self.index.class_table.get(dependency.owner)
        method = cls.methods.get(dependency.method_name) if cls is not None else None
        if cls is None or method is None:
            return False
        if len(dependency.class_arguments) != len(cls.generic_params) or len(dependency.method_arguments) != len(
            method.generic_params
        ):
            return False
        owner = f"{dependency.owner}.{dependency.method_name}"
        templated = any(
            self.types.type_references_names(argument, self._active_template_parameter_names())
            for argument in (*dependency.class_arguments, *dependency.method_arguments)
        )
        bucket = self.session.generic_method_instances.get((dependency.owner, dependency.method_name), [])
        entry = (dependency.class_arguments, dependency.method_arguments)
        if (
            not templated
            and not self._method_instance_seen(bucket, entry)
            and not self._admit_specialization(
                f"method '{owner}'",
                (*dependency.class_arguments, *dependency.method_arguments),
                dependency.line,
                dependency.col,
            )
        ):
            return False
        if not self._validate_generic_arguments(
            owner,
            dependency.method_arguments,
            dependency.line,
            dependency.col,
        ):
            return False
        if not self._reject_flexible_array_method_arguments(owner, dependency):
            return False
        for index, argument in enumerate(dependency.method_arguments, 1):
            contained = self.types.contains_nonescaping_rich_enum(argument)
            if contained is not None:
                self.types.report_type_shape_error(
                    f"Generic argument {index} for method '{dependency.method_name}' cannot contain "
                    f"nonescaping rich enum '{contained}'",
                    None,
                    dependency.line,
                    dependency.col,
                )
                return False
            contained_struct = self.types.contains_nonescaping_struct(argument)
            if contained_struct is not None:
                self.types.report_type_shape_error(
                    f"Generic argument {index} for method '{dependency.method_name}' cannot contain "
                    f"nonescaping struct '{contained_struct}'",
                    None,
                    dependency.line,
                    dependency.col,
                )
                return False
        definition_method, substitutions = self._method_definition_context(cls, method, dependency.class_arguments)
        substitutions.update(zip(definition_method.generic_params, dependency.method_arguments))
        signature_types = [definition_method.return_type, *(parameter.type for parameter in definition_method.params)]
        return self._validate_substitution_shapes(
            owner,
            signature_types,
            substitutions,
            dependency.line,
            dependency.col,
        )

    def _select_method_dependency(
        self,
        dependency: GenericMethodInstanceDependency,
        *,
        already_validated: bool = False,
    ) -> None:
        if not already_validated and not self._validate_method_dependency(dependency):
            return
        cls = self.index.class_table.get(dependency.owner)
        method = cls.methods.get(dependency.method_name) if cls is not None else None
        if cls is None or method is None:
            return
        key = (dependency.owner, dependency.method_name)
        bucket = self.session.generic_method_instances.setdefault(key, [])
        entry = (dependency.class_arguments, dependency.method_arguments)
        definition_method, substitutions = self._method_definition_context(cls, method, dependency.class_arguments)
        substitutions.update(zip(definition_method.generic_params, dependency.method_arguments))
        if not self._method_instance_seen(bucket, entry):
            bucket.append(entry)
            owner = (
                self.specialization_spelling(dependency.owner, dependency.class_arguments)
                if dependency.class_arguments
                else dependency.owner
            )
            self._queue_realtime_payloads(
                f"{owner}.{self.specialization_spelling(definition_method.name, dependency.method_arguments)}",
                [definition_method],
                substitutions,
                dependency.line,
                dependency.col,
            )
        previous = self._scope
        self._scope = (dependency.owner, dependency.method_name)
        try:
            for type_expr in [
                definition_method.return_type,
                *(parameter.type for parameter in definition_method.params),
            ]:
                resolved = self.types.substitute_type(type_expr, substitutions)
                if resolved and resolved.generic_args:
                    self._record_uses(type_expr)
                    self.collect_type_instances(resolved)
        finally:
            self._scope = previous

    def _method_instance_seen(self, bucket, entry) -> bool:
        class_args, method_args = entry
        target = (
            tuple(self._normalize_type_key(a) for a in class_args),
            tuple(self._normalize_type_key(a) for a in method_args),
        )
        for ex_class, ex_method in bucket:
            existing = (
                tuple(self._normalize_type_key(a) for a in ex_class),
                tuple(self._normalize_type_key(a) for a in ex_method),
            )
            if existing == target:
                return True
        return False

    def infer_method_type_args(self, plan: GenericMethodInferencePlan, method, class_subs):
        """Infer concrete bindings for each method type parameter.

        Returns a dict {param_name: TypeExpr} when every parameter is resolved,
        otherwise None. Inference unifies each method parameter's declared type
        (after class-level substitution) against the corresponding argument's
        inferred type.
        """
        type_params = set(method.generic_params)
        effective_class_subs = {k: v for k, v in class_subs.items() if k not in type_params}
        subs: dict[str, TypeExpr] = {}
        for param_index, arg_index in plan.bindings:
            param = method.params[param_index]
            declared = self.types.substitute_type(param.type, effective_class_subs)
            actual = self.argument_type_for_inference(plan.arguments[arg_index])
            if declared is None or actual is None:
                continue
            if not self.unify_type_parameter(declared, actual, type_params, subs):
                return None
        for gp in method.generic_params:
            if gp not in subs:
                return None
        return subs

    def argument_type_for_inference(self, arg) -> TypeExpr | None:
        """Inferred TypeExpr of a call argument, normalized for unification.

        Lambdas infer to ``__fn_ptr<ret, params...>`` already. A bare function
        reference (Identifier naming a top-level function) is reconstructed into
        the same ``__fn_ptr`` shape so it unifies the same way.
        """
        if isinstance(arg, Identifier) and arg.name in self.index.function_table:
            func = self.index.function_table[arg.name]
            return self.types.function_value_type(func)
        if isinstance(arg, LambdaExpr):
            return self.type_of(arg)
        return self.type_of(arg)

    def unify_type_parameter(self, declared, actual, type_params, subs) -> bool:
        """Structurally unify ``declared`` (may mention type params) with ``actual``.

        Records bindings for any name in ``type_params`` into ``subs``. Pointer
        depth and extra structure are ignored beyond what's needed to bind the
        type parameters.
        """
        if declared is None or actual is None:
            return True
        if declared.base in type_params and (not declared.generic_args):
            binding = self._strip_one_pointer(actual, declared)
            if binding is None:
                return False
            existing = subs.get(declared.base)
            if existing is not None:
                return self.types.types_equal(existing, binding)
            subs[declared.base] = binding
            return True
        if declared.generic_args or actual.generic_args:
            if (
                declared.base != actual.base
                or declared.pointer_depth != actual.pointer_depth
                or declared.is_array != actual.is_array
                or (len(declared.generic_args) != len(actual.generic_args))
            ):
                return False
            return all(
                (
                    self.unify_type_parameter(d, a, type_params, subs)
                    for d, a in zip(declared.generic_args, actual.generic_args)
                )
            )
        return True

    def _strip_one_pointer(self, actual, declared) -> TypeExpr | None:
        """Adjust ``actual`` for the pointer depth the declared param adds.

        When the declared parameter is ``U*`` and the actual is ``int*``, the
        bound ``U`` is ``int``. Pointer depths beyond the type-parameter slot are
        subtracted. Plain (non-pointer) parameters bind to ``actual`` as-is.
        """
        binding = actual
        if getattr(declared, "is_array", False):
            if not getattr(binding, "is_array", False):
                return None
            binding = self.types.strip_outer_storage(binding, array=True)
        extra = getattr(declared, "pointer_depth", 0)
        if extra:
            if getattr(binding, "pointer_depth", 0) < extra:
                return None
            for _ in range(extra):
                if binding.pointer_depth <= 0:
                    return None
                binding = self.types.strip_outer_storage(binding)
        return binding

    def _normalize_type_key(self, type_expr: TypeExpr) -> tuple:
        return self.types.type_shape_key(type_expr)

    def _reject_flexible_array_method_arguments(self, owner, dependency) -> bool:
        return self.reject_flexible_array_method_arguments(
            owner, dependency.method_arguments, dependency.line, dependency.col
        )

    def reject_flexible_array_method_arguments(self, owner, arguments, line, col) -> bool:
        """An inferred method type argument is by-value storage in the
        instance, so it is never a struct with a flexible array member (r13).
        An argument naming the enclosing template's own type parameters is
        checked per instance, once they are resolved."""
        template = set(self.session.current_class.generic_params if self.session.current_class else ())
        if self.session.current_method is not None:
            template.update(self.session.current_method.generic_params or ())
        for index, argument in enumerate(arguments, 1):
            if argument is None or self._names_any(argument, template):
                continue
            name = self.types.flexible_array_value_struct(argument)
            if name is not None:
                if (owner, line, col) in self._flexible_array_refusals:
                    return False
                self._flexible_array_refusals.add((owner, line, col))
                self.session.error(
                    f"Generic argument {index} for '{owner}' uses struct '{name}' with a flexible array member "
                    "by value; use a pointer",
                    line,
                    col,
                )
                return False
        return True

    @classmethod
    def _names_any(cls, type_expr, names) -> bool:
        return bool(names) and (
            type_expr.base in names or any(cls._names_any(argument, names) for argument in type_expr.generic_args)
        )

    def _admit_specialization(self, generic, arguments, line, col) -> bool:
        """Refuse a derived specialization nested past hosted_abi.toml's limit, a backstop.

        Growth itself is refused through the use graph (_add_use): once a
        growing cycle is seen no derived specialization is admitted, and
        _report_growth names it when the closure drains. Types a program writes
        out are not limited."""
        if self._expansion_refused:
            return False
        if self._scope is None:
            return True
        if self._growth_found:
            return False
        depth = max((TypeIdentity.type_nesting_depth(argument) for argument in arguments), default=0)
        if depth > HOSTED_GENERIC_ARGUMENT_NESTING_LIMIT:
            return self._refuse_specialization(
                f"Generic {generic} needs type arguments nested deeper than {HOSTED_GENERIC_ARGUMENT_NESTING_LIMIT} "
                "levels, the limit that keeps specialization finite",
                line,
                col,
            )
        return True

    def _scope_nodes(self, scope=None) -> dict[str, str]:
        """Each type parameter of the scanned declaration, with its node in the use graph."""
        scope = scope or self._scope
        if scope is None:
            return {}
        owner, method_name = scope
        cls = self.index.class_table.get(owner)
        if cls is None:
            return {}
        prefix = owner if method_name is None else f"{owner}.{method_name}"
        nodes = {parameter: f"{prefix}.{parameter}" for parameter in cls.generic_params}
        method = cls.methods.get(method_name) if method_name is not None else None
        if method is not None:
            nodes.update({parameter: f"{prefix}.{parameter}" for parameter in method.generic_params})
        return nodes

    def _record_uses(self, template) -> None:
        """Add the use graph's edges for one template type the scanned declaration uses.

        A class instance's scan specializes its generic methods' bodies and
        signatures too: a type there that names only the class's parameters
        is a use of every class instance, and one that names the method's own
        parameters is a use of the method's scope, which holds only once the
        method is specialized."""
        scope = self._scope
        member = self._member_method
        if member is not None and scope == (member[0], None) and template is not None:
            cls = self.index.class_table.get(member[0])
            method = cls.methods.get(member[1]) if cls is not None else None
            if method is not None and self.types.type_references_names(template, tuple(method.generic_params)):
                scope = member
        nodes = self._scope_nodes(scope)
        if nodes and template is not None:
            self._record_type_uses(template, nodes)

    def _record_type_uses(self, type_expr, nodes) -> None:
        arguments = type_expr.generic_args or []
        cls = self.index.class_table.get(type_expr.base)
        if cls is not None and cls.generic_params and len(arguments) == len(cls.generic_params):
            for parameter, argument in zip(cls.generic_params, arguments):
                target = f"{type_expr.base}.{parameter}"
                self._record_argument(
                    argument, nodes, target, (type_expr.line, type_expr.col), f"class '{type_expr.base}'"
                )
        for argument in arguments:
            self._record_type_uses(argument, nodes)

    def _record_method_use(self, dependency) -> None:
        """Add the use graph's edges for one generic-method call in the scanned declaration."""
        nodes = self._scope_nodes()
        cls = self.index.class_table.get(dependency.owner)
        method = cls.methods.get(dependency.method_name) if cls is not None else None
        if not nodes or method is None:
            return
        site = (dependency.line, dependency.col)
        # A call specializes the method's own scope, whose nodes carry the
        # class's parameters as well as the method's.
        prefix = f"{dependency.owner}.{dependency.method_name}"
        for parameter, argument in zip(cls.generic_params, dependency.class_arguments):
            self._record_argument(argument, nodes, f"{prefix}.{parameter}", site, f"class '{dependency.owner}'")
        generic = f"method '{dependency.owner}.{dependency.method_name}'"
        for parameter, argument in zip(method.generic_params, dependency.method_arguments):
            self._record_argument(argument, nodes, f"{prefix}.{parameter}", site, generic)
        for argument in (*dependency.class_arguments, *dependency.method_arguments):
            self._record_type_uses(argument, nodes)

    def _record_argument(self, argument, nodes, target, site, generic) -> None:
        for name, node in nodes.items():
            if self.types.type_references_names(argument, (name,)):
                # A pure nullable marker saturates: (T?)? has the same
                # storage shape as T?. Its parsed pointer layer is not an
                # additional pointer constructor on every specialization.
                nullable_layer = int(argument.is_nullable and argument.nullable_outer_depth == 0)
                non_growing = (
                    argument.base == name
                    and not argument.generic_args
                    and argument.pointer_depth <= nullable_layer
                    and not argument.is_array
                )
                self._add_use(node, target, not non_growing, site, generic)

    def _add_use(self, source, target, growing, site, generic) -> None:
        """Add one use edge, and note a growing use that lies on a cycle.

        A type parameter flows into a parameter of the generic it uses; the
        use is growing when the argument wraps the parameter (Chain<(T, int)>
        inside Chain<T>). A cycle through a growing use makes every pass
        around it nest one more level, so specialization never ends. Edges
        come from the uses specialization follows, so the cycle is found
        once each declaration on it has been scanned, however many uses
        grow. From then on no derived specialization is admitted, and the
        uses of the specializations already found still join the graph, so
        _report_growth sees the same graph whatever order they were scanned."""
        key = (source, target, growing, site, generic)
        if key in self._uses or self._expansion_refused:
            return
        self._uses[key] = None
        self._successors.setdefault(source, set()).add(target)
        if not self._growth_found and source in self._reachable(target, self._successors):
            self._growth_found = bool(self._growing_cycle_uses())

    def _growing_cycle_uses(self) -> list[tuple]:
        """The growing uses that lie on a cycle of the use graph."""
        return [use for use in self._uses if use[2] and use[0] in self._reachable(use[1], self._successors)]

    def _report_growth(self) -> None:
        """Refuse the growing use on a cycle that comes first in source, once.

        A use the analyzer inferred carries no source position; it is named
        only when no use on a growing cycle has one."""
        if not self._growth_found or self._expansion_refused:
            return
        growing = self._growing_cycle_uses()
        located = [use for use in growing if use[3] != (0, 0)]
        _source, _target, _growing, (line, col), name = min(located or growing, key=lambda use: (use[3], use[4]))
        self._refuse_specialization(
            f"Generic {name} grows its own type arguments through this use, so its specializations never end",
            line,
            col,
        )

    @staticmethod
    def _reachable(start, edges) -> set[str]:
        seen = {start}
        pending = [start]
        while pending:
            for following in edges.get(pending.pop(), ()):
                if following not in seen:
                    seen.add(following)
                    pending.append(following)
        return seen

    def _refuse_specialization(self, message, line, col) -> bool:
        self._expansion_refused = True
        self.types.report_type_shape_error(message, None, line, col)
        return False

    def _validate_generic_arguments(self, owner, args, line=0, col=0):
        valid = True
        for index, argument in enumerate(args, 1):
            problem = self.types.generic_argument_problem(argument)
            if problem is None:
                continue
            message, bad_type = problem
            self.types.report_type_shape_error(
                f"Generic argument {index} for '{owner}' is invalid: {message}", bad_type, line, col
            )
            valid = False
        return valid

    def _validate_substitution_shapes(self, owner, declared_types, substitutions, line=0, col=0):
        valid = True
        for declared in declared_types:
            if declared is None:
                continue
            try:
                resolved = self.types.substitute_type(declared, substitutions)
            except TypeShapeError as error:
                self.types.report_type_shape_error(
                    f"Generic specialization '{owner}' is invalid: {error}", error.type_expr or declared, line, col
                )
                valid = False
                continue
            if not self._validate_nested_class_arguments(owner, resolved, line, col):
                valid = False
            if not self._validate_specialized_contracts(resolved, line, col):
                valid = False
            self.session.generic_resolved_type_facts.append((resolved, line, col))
        return valid

    def _validate_specialized_contracts(self, type_expr, line=0, col=0):
        if type_expr is None:
            return True
        valid = True
        if not self.types.owned_closure_invoke_is_admissible(type_expr):
            contract_key = ("OwnedClosure.invoke", self.types.type_shape_key(type_expr))
            if contract_key not in self.session.reported_type_shape_errors:
                self.session.reported_type_shape_errors.add(contract_key)
                self.types.report_type_shape_error(
                    "OwnedClosure<Invoke> requires an exact CFunction<Signature> invoke type",
                    type_expr,
                    line,
                    col,
                )
            valid = False
        for argument in type_expr.generic_args or []:
            if not self._validate_specialized_contracts(argument, line, col):
                valid = False
        return valid

    def _queue_realtime_payloads(self, site_name, members, substitutions, line, col) -> None:
        # The use graph must reject growing specializations before the payload
        # walk follows concrete class arguments. Keep the original call site.
        self._realtime_checks.append(RealtimePayloadCheck(site_name, tuple(members), dict(substitutions), line, col))

    def _validate_realtime_checks(self) -> None:
        checks, self._realtime_checks = self._realtime_checks, []
        for check in checks:
            self._validate_realtime_payloads(check.site_name, check.members, check.substitutions, check.line, check.col)

    def _validate_realtime_payloads(self, site_name, members, substitutions, line, col) -> None:
        """Reject a specialization whose arguments break a realtime payload rule.

        A template checks its own payloads only where they are concrete, so a
        payload spelled with a type parameter is rechecked here, under the
        arguments of each instance, through every generic class the template
        reaches. The least message is reported, so the walk order is not part
        of the diagnostic.
        """
        problems: set[str] = set()
        visiting: set[tuple] = set()
        self._realtime_template_problems(members, substitutions, visiting, problems)
        if problems:
            self.session.error(f"Generic specialization '{site_name}' is invalid: {min(problems)}", line, col)

    def _realtime_template_problems(self, members, substitutions, visiting, problems) -> None:
        for member in members:
            unresolved = frozenset(getattr(member, "generic_params", None) or ()) - substitutions.keys()
            for type_expr in self._template_type_expressions(member):
                # A type no argument reaches was checked where it is declared.
                if not self.types.type_references_names(type_expr, substitutions.keys()):
                    continue
                resolved = self.types.substitute_type_quietly(type_expr, substitutions)
                self._realtime_type_problems(resolved, unresolved, visiting, problems)

    def _realtime_type_problems(self, type_expr, unresolved, visiting, problems) -> None:
        if type_expr is None:
            return
        canonical = self.types.canonical_type(type_expr)
        if canonical is None:
            return
        shape = type_expr if type_expr.base == canonical.base else canonical
        rule = _REALTIME_PAYLOAD_RULES.get(canonical.base)
        if rule is not None and shape.generic_args:
            payload = shape.generic_args[0]
            label, requirement, atomic = rule
            if not self.types.type_references_names(payload, unresolved):
                admitted = self.types.is_atomic_payload(payload) if atomic else self.types.is_realtime_pod(payload)
                if not admitted:
                    problems.add(f"{label} '{self.source_spelling(payload)}' {requirement}")
        cls = self.index.class_table.get(canonical.base)
        if (
            rule is None
            and cls is not None
            and cls.generic_params
            and len(shape.generic_args) == len(cls.generic_params)
            and not any(self.types.type_references_names(argument, unresolved) for argument in shape.generic_args)
        ):
            key = self.types.generic_instance_key(canonical.base, shape.generic_args)
            if key not in visiting:
                visiting.add(key)
                self._realtime_template_problems(
                    self._own_template_members(cls, canonical.base),
                    dict(zip(cls.generic_params, shape.generic_args)),
                    visiting,
                    problems,
                )
        for argument in shape.generic_args or ():
            self._realtime_type_problems(argument, unresolved, visiting, problems)

    @staticmethod
    def _own_template_members(cls, base) -> list:
        """The members a class template declares itself, which its arguments specialize."""
        members = [field for name, field in cls.fields.items() if cls.field_owners.get(name, base) == base]
        members.extend(field for name, field in cls.static_fields.items() if cls.field_owners.get(name, base) == base)
        members.extend(prop for name, prop in cls.properties.items() if cls.property_owners.get(name, base) == base)
        members.extend(
            prop for name, prop in cls.static_properties.items() if cls.property_owners.get(name, base) == base
        )
        members.extend(method for name, method in cls.methods.items() if cls.method_owners.get(name, base) == base)
        return members

    @staticmethod
    def _template_type_expressions(root) -> list[TypeExpr]:
        """Every type a template spells, outermost first; arguments are walked by the caller."""
        found: list[TypeExpr] = []
        seen: set[int] = set()

        def visit(value):
            if value is None:
                return
            if isinstance(value, TypeExpr):
                found.append(value)
                visit(value.array_size)
                return
            if isinstance(value, (list, tuple)):
                for item in value:
                    visit(item)
                return
            if not is_dataclass(value) or id(value) in seen:
                return
            seen.add(id(value))
            for field in fields(value):
                visit(getattr(value, field.name))

        visit(root)
        return found

    def specialization_spelling(self, base, args) -> str:
        """One specialization as source names it: ``Base<Arg, ...>``."""
        return f"{base}<{', '.join(self.source_spelling(argument) for argument in args)}>"

    def source_spelling(self, type_expr) -> str:
        """A type as source spells it: a class or interface without its implicit pointer."""
        pointers = type_expr.pointer_depth
        if pointers and (type_expr.base in self.index.class_table or type_expr.base in self.index.interface_table):
            pointers -= 1
        result = "const " if type_expr.is_const else ""
        if type_expr.base == "__fn_ptr":
            result += "CFunction"
        elif type_expr.base == "__realtime_fn_ptr":
            result += "RealtimeFunction"
        else:
            result += type_expr.base
        if type_expr.generic_args:
            result += "<" + ", ".join(self.source_spelling(argument) for argument in type_expr.generic_args) + ">"
        result += "*" * pointers
        if type_expr.is_array:
            result += "[]"
        return result

    def _validate_nested_class_arguments(self, owner, type_expr, line=0, col=0):
        if type_expr is None:
            return True
        valid = True
        cls = self.index.class_table.get(type_expr.base)
        if cls is not None and cls.generic_params:
            valid = self._validate_generic_arguments(
                f"{owner} via {type_expr.base}", type_expr.generic_args or [], line, col
            )
        for argument in type_expr.generic_args or []:
            if not self._validate_nested_class_arguments(owner, argument, line, col):
                valid = False
        return valid

    def _validate_generic_specialization(self, type_expr):
        args = type_expr.generic_args or []
        cls = self.index.class_table.get(type_expr.base)
        if cls is None or not cls.generic_params:
            return True
        valid = self._validate_generic_arguments(type_expr.base, args, type_expr.line, type_expr.col)
        if len(args) != len(cls.generic_params):
            return valid
        substitutions = dict(zip(cls.generic_params, args))
        declared_types = [field.type for field in cls.fields.values()]
        declared_types.extend(field.type for field in cls.static_fields.values())
        declared_types.extend(prop.type for prop in cls.properties.values())
        declared_types.extend(prop.type for prop in cls.static_properties.values())
        declared_types.extend(cls.parent_generic_args)
        for method in cls.methods.values():
            declared_types.append(method.return_type)
            declared_types.extend(param.type for param in method.params)
        return (
            self._validate_substitution_shapes(
                type_expr.base, declared_types, substitutions, type_expr.line, type_expr.col
            )
            and valid
        )

    def collect_type_instances(self, type_expr, unresolved_names=()):
        if type_expr is None or self._expansion_refused:
            return
        if GpuCallTypes.is_refinement(type_expr, self.index.class_table):
            # A shader refinement names entry points and has no specialization.
            return
        active = set(unresolved_names)
        if self.session.current_class is not None:
            active.update(self.session.current_class.generic_params)
        if self.session.current_method is not None:
            active.update(self.session.current_method.generic_params)
        base_is_parameter = type_expr.base in active
        self._validate_generic_arity(type_expr, base_is_parameter)
        if not base_is_parameter and not type_expr.generic_args and type_expr.base in self.index.typedef_table:
            expanded = self.types.canonical_type(type_expr)
            if expanded is not None and expanded is not type_expr and expanded.base != type_expr.base:
                self.collect_type_instances(expanded, unresolved_names)
            return
        if type_expr.generic_args:
            normalized_te = self.types.normalize_value_generic_args(
                type_expr, active, report_errors=not base_is_parameter
            )
            if normalized_te.generic_args != type_expr.generic_args:
                type_expr.generic_args[:] = normalized_te.generic_args
            self._collect_concrete_specialization(type_expr, active, base_is_parameter)
            for argument in type_expr.generic_args:
                self.collect_type_instances(argument, unresolved_names)

    def _validate_generic_arity(self, type_expr, base_is_parameter):
        if base_is_parameter:
            return
        declaration = self.index.class_table.get(type_expr.base)
        if declaration is None:
            declaration = self.index.interface_table.get(type_expr.base)
        expected = (
            len(declaration.generic_params) if declaration is not None else _RUNTIME_GENERIC_ARITIES.get(type_expr.base)
        )
        actual = len(type_expr.generic_args)
        if expected is not None and actual != expected:
            self.types.report_type_shape_error(
                f"Type '{type_expr.base}' expects {expected} generic argument(s) but got {actual}", type_expr
            )
            return
        minimum = _RUNTIME_GENERIC_MIN_ARITIES.get(type_expr.base)
        if minimum is not None and actual < minimum:
            self.types.report_type_shape_error(
                f"Type '{type_expr.base}' expects at least {minimum} generic argument(s) but got {actual}", type_expr
            )

    def _collect_concrete_specialization(self, type_expr, active, base_is_parameter):
        args = tuple(type_expr.generic_args)
        key = type_expr.base
        cls = self.index.class_table.get(key)
        registered = bool(cls and cls.generic_params and (not base_is_parameter))
        runtime = (
            cls is None and key not in self.index.interface_table and (key in _UNREGISTERED_GENERIC_INSTANCE_BASES)
        )
        unresolved = any(self.types.type_references_names(argument, active) for argument in args)
        instances = self.session.generic_instances.setdefault(key, []) if registered or runtime else []
        normalized = tuple(self._normalize_type_key(argument) for argument in args)
        if registered and (not unresolved) and (cls is not None) and (len(args) == len(cls.generic_params)):
            if any(
                tuple(self._normalize_type_key(argument) for argument in existing) == normalized
                for existing in instances
            ):
                return
        if (
            registered
            and (not unresolved)
            and not self._admit_specialization(f"class '{key}'", args, type_expr.line, type_expr.col)
        ):
            return
        valid = self._validate_generic_specialization(type_expr) if registered else True
        if not ((registered or runtime) and valid and (not unresolved)):
            return
        if cls is not None and len(args) != len(cls.generic_params):
            return
        self.session.generic_resolved_type_facts.append((type_expr, type_expr.line, type_expr.col))
        if not any(
            tuple(self._normalize_type_key(argument) for argument in existing) == normalized for existing in instances
        ):
            instances.append(args)
            if registered and cls is not None and key not in _REALTIME_PAYLOAD_RULES:
                self._queue_realtime_payloads(
                    self.specialization_spelling(key, args),
                    self._own_template_members(cls, key),
                    dict(zip(cls.generic_params, args)),
                    type_expr.line,
                    type_expr.col,
                )
        if cls and cls.generic_params:
            for name, interface in self.index.interface_table.items():
                if not interface.generic_params and self.types.is_subclass(cls.name, name):
                    for method in interface.methods.values():
                        self._select_class_callable(type_expr, ClassCallableIdentity.method(cls.name, method.name))
            substitutions = dict(zip(cls.generic_params, type_expr.generic_args))
            previous = (self._scope, self._member_method)
            try:
                for name, method in cls.methods.items():
                    result = method.return_type
                    if result and result.generic_args:
                        resolved = self.types.substitute_type(result, substitutions)
                        if resolved and resolved.generic_args and (resolved.base != key):
                            self._scope = (key, None)
                            self._member_method = (key, name) if method.generic_params else None
                            self._record_uses(result)
                            self.collect_type_instances(resolved, method.generic_params)
            finally:
                self._scope, self._member_method = previous


__all__ = ["GenericAnalyzer", "GenericMethodInferencePlan"]
