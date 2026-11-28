"""Cohesive ownership IR lowering owner."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.analyzer.program import STRING_CONSTANT_NODES, AnalyzedProgram
from src.compiler.python.analyzer.storage import StorageModel
from src.compiler.python.analyzer.types import IndexedProtocolResolver, TypeIdentity, TypeShapeError, TypeSystem
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRCleanupSlot,
    IRCommaExpr,
    IRCompoundLiteral,
    IRDeref,
    IRDoWhile,
    IRExpr,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRGlobalDecl,
    IRGoto,
    IRIf,
    IRInitializerList,
    IRLabel,
    IRLiteral,
    IRParam,
    IRReturn,
    IRSizeof,
    IRStatementSequence,
    IRStmt,
    IRStmtExpr,
    IRStructField,
    IRSwitch,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from src.compiler.python.syntax.ast.generated import (
    AssignExpr,
    BinaryExpr,
    BoolLiteral,
    BraceInitializer,
    CallExpr,
    CastExpr,
    CharLiteral,
    ClassDecl,
    FieldAccessExpr,
    FloatLiteral,
    FStringExpr,
    FStringLiteral,
    Identifier,
    IndexExpr,
    IntLiteral,
    LambdaExpr,
    ListLiteral,
    MapLiteral,
    NewExpr,
    NullLiteral,
    ReturnStmt,
    SelfExpr,
    SizeofExpr,
    SpawnExpr,
    SuperExpr,
    TernaryExpr,
    TupleLiteral,
    TypeExpr,
    UnaryExpr,
)

from .types import CodegenError, CTypeLowerer

if TYPE_CHECKING:
    from src.compiler.python.runtime.catalog import RuntimeHelperCatalog

    from .session import LoweringSession, TryJumpFrame

ARC_HEADER_FIELD = "__arc"
_MANAGED_REGISTER = "__btrc_register_cleanup"
_DIRECT_REGISTER = "__btrc_register_direct_cleanup"
BUILTIN_COLLECTION_LAYOUTS = {
    "Vector": (1, frozenset({"data", "len"})),
    "Array": (1, frozenset({"data", "len"})),
    "List": (1, frozenset({"head", "tail", "len"})),
    "Map": (2, frozenset({"keys", "values", "occupied", "cap"})),
    "Set": (1, frozenset({"keys", "occupied", "cap"})),
}
STRING_RUNTIME_NAME = "__btrc_managed_string"
MUTEX_RUNTIME_NAME = "__btrc_managed_mutex"


@dataclass(frozen=True)
class IterationBinding:
    """One value bound into an iteration or synthetic entry scope."""

    name: str
    c_type: str
    type_expr: TypeExpr | None
    value: IRExpr
    owned: bool
    retain_on_bind: bool = False


@dataclass(frozen=True, slots=True)
class ManagedSlotTarget:
    """One typed physical ownership slot after single-evaluation stabilization."""

    source: object
    type_expr: TypeExpr | None
    slot: IRExpr
    edge_owner: IRExpr | None
    declarations: tuple[IRVarDecl, ...]
    setup: tuple[IRExpr, ...]


@dataclass(frozen=True, slots=True)
class ProjectionStorageOperand:
    """One backing expression stabilized before deriving a raw projection."""

    expression: object
    owned: bool
    keep: bool


@dataclass(frozen=True, slots=True)
class ReturnPlan:
    """Return ownership facts awaiting an explicitly lowered source value."""

    source: object | None
    return_type: TypeExpr | None
    return_c_type: str
    returned_local: str | None


@dataclass(frozen=True, slots=True)
class TerminalOperand:
    """A terminal-call value whose owned lifetime remains unwind-visible."""

    statements: tuple[IRStmt, ...]
    value: IRExpr


class CleanupSlotRegistry:
    """Own typed cleanup/access adapters for one generated translation unit."""

    def __init__(self, session: LoweringSession) -> None:
        self.module = session.module
        self._session = session
        self._take_adapters: dict[str, str] = {}
        self._arc_slot_adapters: dict[str, str] = {}
        self._mutex_value_adapters: dict[str, str] = {}
        self._store_adapters: dict[str, str] = {}
        self._definitions: list[IRFunctionDef] = []
        self._finalized = False

    def register(self, declaration, cleanup_fn, *, visitor=None, direct: bool = False) -> IRCall:
        """Build a registration that clears a slot through its exact type."""
        if not isinstance(declaration, IRVarDecl):
            raise TypeError("cleanup registration requires its IRVarDecl")
        if declaration.is_static or declaration.is_extern or declaration.array_size is not None:
            raise ValueError(f"cleanup slot {declaration.name!r} must be an automatic pointer object")
        take_function = self._ensure_take_adapter(declaration.c_type)
        proposed = IRCleanupSlot(name=declaration.name, c_type=declaration.c_type, take_function=take_function)
        metadata = declaration.cleanup_slot
        if metadata is not None and metadata != proposed:
            raise ValueError(f"cleanup slot {declaration.name!r} has conflicting typed metadata")
        if metadata is None:
            metadata = proposed
            declaration.cleanup_slot = metadata
        declaration.is_volatile = True
        helper = _DIRECT_REGISTER if direct else _MANAGED_REGISTER
        self._session.require_helper(helper)
        args = [
            IRCast(target_type=CType(text="void*"), expr=IRAddressOf(expr=IRVar(name=declaration.name))),
            IRFunctionRef(name=take_function),
            cleanup_fn,
        ]
        if not direct:
            if visitor is None:
                raise ValueError("managed cleanup registration requires a visitor expression")
            args.append(visitor)
        return IRCall(callee=helper, args=args, helper_ref=helper, cleanup_slot=metadata)

    def require_declaration(self, statements, name: str) -> IRVarDecl:
        """Resolve the innermost declaration preceding a registration."""
        for statement in reversed(statements):
            if isinstance(statement, IRVarDecl) and statement.name == name:
                return statement
        raise ValueError(f"cleanup registration for {name!r} has no preceding IRVarDecl")

    def finalize(self) -> None:
        """Place typed adapters before every function that references them."""
        if not self._definitions:
            return
        if self._finalized:
            raise ValueError("cleanup take adapters were finalized more than once")
        self.module.function_defs[0:0] = self._definitions
        self._finalized = True

    def ensure_arc_slot_adapter(self, slot_type: CType) -> str:
        """Return an exact-typed transactional callback for one ARC slot."""
        existing = self._arc_slot_adapters.get(slot_type.text)
        if existing is not None:
            return existing
        name = f"__btrc_arc_slot_access_{len(self._arc_slot_adapters) + 1}"
        self._arc_slot_adapters[slot_type.text] = name
        self._definitions.append(self._delete_slot_adapter(name, slot_type))
        return name

    def ensure_mutex_value_adapter(self, value_type: CType) -> str:
        """Return an exact-typed load callback for opaque Mutex storage."""
        existing = self._mutex_value_adapters.get(value_type.text)
        if existing is not None:
            return existing
        name = f"__btrc_mutex_value_access_{len(self._mutex_value_adapters) + 1}"
        self._mutex_value_adapters[value_type.text] = name
        self._definitions.append(self._mutex_value_adapter(name, value_type))
        return name

    def ensure_store_adapter(self, value_type: CType) -> str:
        """Return a typed store for an assignment that stays inside an expression.

        GCC reports -Wsequence-point whenever an assignment and a read of the
        same object are both visible in one full expression, including where
        C11 6.5.15p4 sequences them -- a conditional whose test assigns what its
        arms read. Performing the store inside a call leaves only reads in the
        expression, so both compilers accept it, and the call's own sequencing
        keeps the store exactly where the source put it.
        """

        existing = self._store_adapters.get(value_type.text)
        if existing is not None:
            return existing
        name = f"__btrc_store_{len(self._store_adapters) + 1}"
        self._store_adapters[value_type.text] = name
        self._definitions.append(self._store_adapter(name, value_type))
        return name

    def _store_adapter(self, name: str, value_type: CType) -> IRFunctionDef:
        slot = IRVar(name="slot")
        value = IRVar(name="value")
        return IRFunctionDef(
            name=name,
            return_type=value_type,
            params=[
                IRParam(c_type=CType(text=f"{value_type}*"), name="slot"),
                IRParam(c_type=value_type, name="value"),
            ],
            body=IRBlock(
                stmts=[
                    IRAssign(target=IRDeref(expr=slot), value=value),
                    IRReturn(value=value),
                ]
            ),
            is_static=True,
        )

    def _ensure_take_adapter(self, slot_type: CType) -> str:
        existing = self._take_adapters.get(slot_type.text)
        if existing is not None:
            return existing
        name = f"__btrc_cleanup_take_{len(self._take_adapters) + 1}"
        self._take_adapters[slot_type.text] = name
        self._definitions.append(self._take_adapter(name, slot_type))
        return name

    def _take_adapter(self, name: str, slot_type: CType) -> IRFunctionDef:
        typed_slot_type = CType(text=f"{slot_type} volatile*")
        typed_slot = IRVar(name="typed_slot")
        return IRFunctionDef(
            name=name,
            return_type=CType(text="void*"),
            params=[IRParam(c_type=CType(text="void*"), name="raw_slot")],
            body=IRBlock(
                stmts=[
                    IRVarDecl(
                        c_type=typed_slot_type,
                        name="typed_slot",
                        init=IRCast(target_type=typed_slot_type, expr=IRVar(name="raw_slot")),
                    ),
                    IRVarDecl(c_type=slot_type, name="value", init=IRDeref(expr=typed_slot)),
                    IRAssign(target=IRDeref(expr=typed_slot), value=IRLiteral(text="NULL")),
                    IRReturn(value=IRCast(target_type=CType(text="void*"), expr=IRVar(name="value"))),
                ]
            ),
            is_static=True,
        )

    def _delete_slot_adapter(self, name: str, slot_type: CType) -> IRFunctionDef:
        typed_slot_type = CType(text=f"{slot_type} volatile*")
        typed_slot = IRVar(name="typed_slot")
        current = IRVar(name="current")
        return IRFunctionDef(
            name=name,
            return_type=CType(text="void*"),
            params=[
                IRParam(c_type=CType(text="volatile void*"), name="raw_slot"),
                IRParam(c_type=CType(text="void*"), name="expected"),
                IRParam(c_type=CType(text="void*"), name="replacement"),
                IRParam(c_type=CType(text="int"), name="replace_if_equal"),
            ],
            body=IRBlock(
                stmts=[
                    IRVarDecl(
                        c_type=typed_slot_type,
                        name="typed_slot",
                        init=IRCast(target_type=typed_slot_type, expr=IRVar(name="raw_slot")),
                    ),
                    IRVarDecl(c_type=slot_type, name="current", init=IRDeref(expr=typed_slot)),
                    IRIf(
                        condition=IRBinOp(
                            left=IRVar(name="replace_if_equal"),
                            op="&&",
                            right=IRBinOp(
                                left=current, op="==", right=IRCast(target_type=slot_type, expr=IRVar(name="expected"))
                            ),
                        ),
                        then_block=IRBlock(
                            stmts=[
                                IRAssign(
                                    target=IRDeref(expr=typed_slot),
                                    value=IRCast(target_type=slot_type, expr=IRVar(name="replacement")),
                                )
                            ]
                        ),
                    ),
                    IRReturn(value=IRCast(target_type=CType(text="void*"), expr=current)),
                ]
            ),
            is_static=True,
        )

    def _mutex_value_adapter(self, name: str, value_type: CType) -> IRFunctionDef:
        storage_type = CType(text=f"{value_type} const*")
        return IRFunctionDef(
            name=name,
            return_type=CType(text="void*"),
            params=[IRParam(c_type=CType(text="const void*"), name="raw_storage")],
            body=IRBlock(
                stmts=[
                    IRReturn(
                        value=IRCast(
                            target_type=CType(text="void*"),
                            expr=IRDeref(expr=IRCast(target_type=storage_type, expr=IRVar(name="raw_storage"))),
                        )
                    )
                ]
            ),
            is_static=True,
        )


@dataclass(frozen=True)
class DirectVisitAction:
    """A managed slot whose target must join the collector candidate graph."""

    emitted_name: str


class CycleMetadata:
    """Own cycle graph queries and one lowering run's emitted classifications."""

    def __init__(self, analyzed: AnalyzedProgram, values: ManagedValueSemantics, type_identity: TypeIdentity) -> None:
        self._analyzed = analyzed
        self._values = values
        self._type_identity = type_identity
        self._graph_values = ManagedValueSemantics(analyzed, type_identity)
        self._visitor_types: set[str] = set()
        self._generic_instances: dict[str, tuple[str, list[TypeExpr]]] | None = None
        self._emitted_may_cycle: dict[str, bool] = {}
        self._may_cycle_cache: dict[str, bool] = {}
        # Inheritance closure per name and its inverse in class-table order:
        # the cycle walk asks for the runtime candidates of every field type.
        self._ancestor_cache: dict[str, frozenset[str]] = {}
        self._descendant_lists: dict[str, list[str]] | None = None

    def visitor_symbol(self, emitted_name: str) -> str:
        return f"__btrc_arc_visit_{emitted_name}"

    def generic_instance_needs_visitor(
        self, base: str, arguments: list[TypeExpr], seen: set[tuple] | None = None
    ) -> bool:
        """Whether a concrete generic representation owns managed slots."""
        info = self._analyzed.class_table.get(base)
        if info is None or not info.generic_params:
            return False
        key = self._type_identity.generic_instance_key(base, arguments)
        seen = set() if seen is None else seen
        if key in seen:
            return False
        seen.add(key)
        try:
            if base in BUILTIN_COLLECTION_LAYOUTS:
                arity, _fields = BUILTIN_COLLECTION_LAYOUTS[base]
                if len(arguments) != arity:
                    return False
                return base == "List" or any(self.visit_action(argument, seen) is not None for argument in arguments)
            substitutions = dict(zip(info.generic_params, arguments))
            return any(
                (
                    field.type is not None
                    and self._type_has_visit_action(self._substitute_type(field.type, substitutions), seen)
                    for _name, field in info.instance_storage
                )
            )
        finally:
            seen.remove(key)

    def visitor_for(self, type_expr: TypeExpr) -> str | None:
        """Return the concrete cycle visitor for a managed source type."""
        type_expr = self._values.canonical(type_expr) or type_expr
        if self._values.is_mutex(type_expr):
            return "__btrc_mutex_arc_visit"
        if not self.type_needs_visitor(type_expr, set()):
            return None
        emitted = (
            self._type_identity.specialization_symbol(type_expr.base, type_expr.generic_args)
            if type_expr.generic_args
            else type_expr.base
        )
        return self.visitor_symbol(emitted)

    def register_visitor(self, emitted_name: str) -> None:
        self._visitor_types.add(emitted_name)

    def emitted_has_visitor(self, emitted_name: str) -> bool:
        """Check metadata without confusing a source method named ``visit``."""
        if emitted_name == MUTEX_RUNTIME_NAME:
            return True
        if emitted_name in self._visitor_types:
            return True
        # A specialization has a visitor wherever it is lowered; decide from
        # the program's instances, since a module unit lowers only its own.
        instance = self._generic_instance(emitted_name)
        if instance is not None:
            return self.generic_instance_needs_visitor(*instance)
        info = self.lookup_class_info(emitted_name)
        return bool(
            info is not None and (not info.generic_params) and self.type_needs_visitor(TypeExpr(base=info.name), set())
        )

    def _generic_instance(self, emitted_name: str) -> tuple[str, list[TypeExpr]] | None:
        """The program's generic instance emitted as `emitted_name`, if any."""
        if self._generic_instances is None:
            self._generic_instances = {}
            # The instances lowering specializes: those of generic source classes.
            classes = {
                declaration.name
                for declaration in self._analyzed.program.declarations
                if isinstance(declaration, ClassDecl) and declaration.generic_params
            }
            for base, instances in self._analyzed.generic_instances.items():
                if base not in classes or base not in self._analyzed.class_table:
                    continue
                for arguments in instances:
                    self._generic_instances.setdefault(
                        self._type_identity.specialization_symbol(base, arguments), (base, list(arguments))
                    )
        return self._generic_instances.get(emitted_name)

    def emitted_visitor_symbol(self, emitted_name: str) -> str | None:
        if emitted_name == MUTEX_RUNTIME_NAME:
            return "__btrc_mutex_arc_visit"
        if not self.emitted_has_visitor(emitted_name):
            return None
        return self.visitor_symbol(emitted_name)

    def emitted_may_cycle(self, emitted_name: str) -> bool:
        """Whether an emitted representation can join a retain cycle."""
        if emitted_name in self._emitted_may_cycle:
            return self._emitted_may_cycle[emitted_name]
        result = True
        info = self._analyzed.class_table.get(emitted_name) or self._analyzed.interface_table.get(emitted_name)
        instance = self._generic_instance(emitted_name)
        if info is not None and (not info.generic_params):
            # An interface value is one of its implementers at run time, so it
            # answers from them, exactly as the typed query does.
            result = self.type_may_cycle(TypeExpr(base=emitted_name))
        elif instance is not None:
            # A specialization answers from its concrete type, exactly as the
            # typed query does; only an unknown emitted name stays conservative.
            base, arguments = instance
            result = self.type_may_cycle(TypeExpr(base=base, generic_args=list(arguments)))
        self._emitted_may_cycle[emitted_name] = result
        return result

    def visit_action(self, type_expr: TypeExpr, seen: set[tuple] | None = None) -> DirectVisitAction | None:
        """Return one typed heap edge, or ``None`` for unmanaged storage."""
        type_expr = self._values.canonical(type_expr) or type_expr
        if type_expr.is_array:
            return None
        if self._values.is_mutex(type_expr):
            return DirectVisitAction(MUTEX_RUNTIME_NAME)
        if not self._values.is_arc(type_expr):
            return None
        info = self._analyzed.class_table.get(type_expr.base)
        if info is None and type_expr.base not in self._analyzed.interface_table:
            return None
        emitted = (
            self._type_identity.specialization_symbol(type_expr.base, type_expr.generic_args)
            if type_expr.generic_args
            else type_expr.base
        )
        return DirectVisitAction(emitted)

    def type_needs_visitor(self, type_expr: TypeExpr, seen: set[tuple] | None = None) -> bool:
        """Whether this concrete representation has managed outgoing edges."""
        type_expr = self._values.canonical(type_expr) or type_expr
        if type_expr.is_array:
            return False
        if self._values.is_mutex(type_expr):
            return True
        if not self._values.is_arc(type_expr):
            return False
        info = self._analyzed.class_table.get(type_expr.base)
        if info is None:
            return False
        if type_expr.generic_args:
            return self.generic_instance_needs_visitor(type_expr.base, list(type_expr.generic_args), seen)
        return any(
            (
                getattr(field, "type", None) is not None and self._type_has_visit_action(field.type, set())
                for _name, field in info.instance_storage
            )
        )

    def type_may_cycle(self, type_expr: TypeExpr) -> bool:
        """Return whether any runtime value of this type may join a cycle."""
        type_expr = self._values.canonical(type_expr) or type_expr
        return any(self._concrete_type_may_cycle(candidate) for candidate in self._runtime_type_candidates(type_expr))

    def lookup_class_info(self, class_name: str):
        """Look up class metadata by source or concrete specialization name."""
        info = self._analyzed.class_table.get(class_name)
        if info is not None:
            return info
        for source_name, candidate in self._analyzed.class_table.items():
            if class_name.startswith(f"btrc_{source_name}"):
                return candidate
        return None

    def _concrete_type_may_cycle(self, type_expr: TypeExpr) -> bool:
        type_expr = self._graph_values.canonical(type_expr) or type_expr
        if not self._graph_values.is_arc(type_expr):
            return False
        info = self._analyzed.class_table.get(type_expr.base)
        if info is not None and info.generic_params and (not type_expr.generic_args):
            return True
        root = self._emitted_name(type_expr)
        cached = self._may_cycle_cache.get(root)
        if cached is not None:
            return cached
        visited: set[str] = set()
        stack = self._outgoing_managed_types(type_expr)
        while stack:
            current = stack.pop()
            emitted = self._emitted_name(current)
            if emitted == root:
                self._may_cycle_cache[root] = True
                return True
            if emitted in visited:
                continue
            visited.add(emitted)
            stack.extend(self._outgoing_managed_types(current))
        self._may_cycle_cache[root] = False
        return False

    def _outgoing_managed_types(self, type_expr: TypeExpr) -> list[TypeExpr]:
        type_expr = self._graph_values.canonical(type_expr) or type_expr
        if not self._graph_values.is_arc(type_expr):
            return []
        if self._graph_values.is_mutex(type_expr):
            payload = type_expr.generic_args[0]
            if not self._graph_values.is_arc(payload):
                return []
            return self._runtime_type_candidates(payload)
        info = self._analyzed.class_table[type_expr.base]
        arguments = list(type_expr.generic_args)
        if arguments and type_expr.base in BUILTIN_COLLECTION_LAYOUTS:
            candidates = (
                [TypeExpr(base="ListNode", generic_args=[arguments[0]])] if type_expr.base == "List" else arguments
            )
            return [
                runtime_type
                for candidate in candidates
                if self._graph_values.is_arc(candidate)
                for runtime_type in self._runtime_type_candidates(candidate)
            ]
        substitutions = dict(zip(info.generic_params, arguments))
        candidates = (
            [
                self._substitute_type(field.type, substitutions)
                for _name, field in info.instance_storage
                if field.type is not None
            ]
            if substitutions
            else [field.type for _name, field in info.instance_storage if field.type is not None]
        )
        outgoing = []
        for candidate in candidates:
            if self._graph_values.is_arc(candidate):
                outgoing.extend(self._runtime_type_candidates(candidate))
        return outgoing

    def _runtime_type_candidates(self, static_type: TypeExpr) -> list[TypeExpr]:
        static_type = self._graph_values.canonical(static_type) or static_type
        if static_type.base in self._analyzed.interface_table:
            candidates = []
            for name in self._subclasses_of(static_type.base):
                candidates.append(TypeExpr(base=name))
                if self._analyzed.class_table[name].generic_params:
                    candidates.extend(
                        TypeExpr(base=name, generic_args=list(arguments))
                        for arguments in self._analyzed.generic_instances.get(name, ())
                    )
            return candidates
        candidates = [static_type]
        if static_type.generic_args or static_type.base not in self._analyzed.class_table:
            return candidates
        candidates.extend(
            TypeExpr(base=name) for name in self._subclasses_of(static_type.base) if name != static_type.base
        )
        return candidates

    def _is_subclass(self, child: str, parent: str) -> bool:
        return parent in self._ancestors(child)

    def _ancestors(self, child: str) -> frozenset[str]:
        """Every name the inheritance walk from `child` visits, itself included."""
        cached = self._ancestor_cache.get(child)
        if cached is not None:
            return cached
        pending = [child]
        seen: set[str] = set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            info = self._analyzed.class_table.get(current)
            if info is not None:
                pending.extend(info.interfaces)
            else:
                info = self._analyzed.interface_table.get(current)
            if info is not None and info.parent:
                pending.append(info.parent)
        result = frozenset(seen)
        self._ancestor_cache[child] = result
        return result

    def _subclasses_of(self, base: str) -> list[str]:
        """The classes for which _is_subclass(class, base) holds, in class-table order."""
        if self._descendant_lists is None:
            lists: dict[str, list[str]] = {}
            for name in self._analyzed.class_table:
                for ancestor in self._ancestors(name):
                    lists.setdefault(ancestor, []).append(name)
            self._descendant_lists = lists
        return self._descendant_lists.get(base, [])

    def _substitute_type(self, type_expr: TypeExpr, substitutions: dict[str, TypeExpr]) -> TypeExpr:
        try:
            result = self._type_identity.substitute(
                type_expr, substitutions, reference_resolver=self._graph_values.canonical
            )
        except TypeShapeError as error:
            raise CodegenError(str(error)) from error
        if result is None:
            raise CodegenError("cycle metadata requires a concrete field type")
        return result

    def _type_has_visit_action(self, type_expr: TypeExpr, seen: set[tuple]) -> bool:
        return self.visit_action(type_expr, seen) is not None

    def _emitted_name(self, type_expr: TypeExpr) -> str:
        if type_expr.generic_args:
            return self._type_identity.specialization_symbol(type_expr.base, type_expr.generic_args)
        return type_expr.base


@dataclass(frozen=True, slots=True)
class CleanupRegistration:
    """Inputs for rebuilding a registration against the same typed slot."""

    declaration: IRVarDecl
    destroy: str | None
    visitor: str | None = None
    direct: bool = False


@dataclass
class ManagedLocal:
    """A local owner and whether releasing it may expose an unreachable cycle."""

    name: str
    type_name: str
    cycle_seed: bool
    value_type: TypeExpr | None = None
    c_name: str | None = None
    cleanup_kind: str = "arc"
    cleanup_registration: CleanupRegistration | None = None

    def mark_cycle_seed(self) -> None:
        """Conservatively dirty this live ARC alias after graph mutation."""
        if self.cleanup_kind == "arc":
            self.cycle_seed = True


class ManagedValueSemantics:
    """Own managed-domain classification and concrete runtime names."""

    def __init__(
        self,
        analyzed: AnalyzedProgram,
        type_identity: TypeIdentity,
        types: CTypeLowerer | None = None,
    ) -> None:
        self._analyzed = analyzed
        self._type_identity = type_identity
        self._types = types

    def canonical(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        if self._types is not None:
            return self._types.canonical_type(type_expr)
        # Declaration graphs have their own substitutions. Applying the
        # currently lowered method's type parameters here captures unrelated
        # runtime class names (for example Receiver -> IReceiver).
        return TypeSystem.canonical_declaration_type(type_expr, self._analyzed.typedef_table)

    def is_string(self, type_expr: TypeExpr | None) -> bool:
        return self._type_identity.is_scalar_string(self.canonical(type_expr))

    def is_class(self, type_expr: TypeExpr | None) -> bool:
        canonical = self.canonical(type_expr)
        depth = (
            canonical.pointer_depth - int(TypeSystem.nullable_collapses_reference_layer(canonical)) if canonical else 0
        )
        return bool(
            canonical is not None
            and (not canonical.is_array)
            and (depth <= 1)
            and (canonical.base in self._analyzed.class_table or canonical.base in self._analyzed.interface_table)
        )

    def is_mutex(self, type_expr: TypeExpr | None) -> bool:
        canonical = self.canonical(type_expr)
        depth = (
            canonical.pointer_depth
            - int(TypeSystem.nullable_collapses_reference_layer(canonical, base_is_reference=True))
            if canonical
            else 0
        )
        return bool(
            canonical is not None
            and (not canonical.is_array)
            and (depth == 0)
            and (canonical.base == "Mutex")
            and (len(canonical.generic_args or ()) == 1)
        )

    def is_arc(self, type_expr: TypeExpr | None) -> bool:
        return (self.is_class(type_expr) and not self.is_native(type_expr)) or self.is_mutex(type_expr)

    def is_native_name(self, name: str) -> bool:
        info = self._analyzed.class_table.get(name)
        return info is not None and bool(info.native_language)

    def native_lifetime_symbol(self, name: str, operation: str) -> str:
        language = self._analyzed.class_table[name].native_language
        prefix = "objc" if language == "objective-c" else "native"
        return f"__btrc_{prefix}_{name}_{operation}"

    def is_native(self, type_expr: TypeExpr | None) -> bool:
        canonical = self.canonical(type_expr)
        return canonical is not None and self.is_class(canonical) and self.is_native_name(canonical.base)

    def is_managed(self, type_expr: TypeExpr | None) -> bool:
        canonical = self.canonical(type_expr)
        info = self._analyzed.class_table.get(canonical.base) if canonical else None
        if info is not None and info.native_invocation:
            return False
        return self.is_string(type_expr) or self.is_class(type_expr) or self.is_mutex(type_expr)

    def runtime_name(self, type_expr: TypeExpr) -> str:
        """Return the concrete ownership-bookkeeping name for a value."""
        if self.is_string(type_expr):
            return STRING_RUNTIME_NAME
        if self.is_mutex(type_expr):
            return MUTEX_RUNTIME_NAME
        canonical = self.canonical(type_expr)
        if canonical is None:
            raise ValueError("managed runtime names require a concrete type")
        info = self._analyzed.class_table.get(canonical.base)
        if canonical.generic_args and info is not None and info.generic_params:
            return self._type_identity.specialization_symbol(canonical.base, canonical.generic_args)
        return canonical.base

    def cleanup_destroy_symbol(self, emitted_name: str) -> str:
        if self.is_native_name(emitted_name):
            return self.native_lifetime_symbol(emitted_name, "release")
        if emitted_name == STRING_RUNTIME_NAME:
            return "__btrc_string_release_cleanup"
        if emitted_name == MUTEX_RUNTIME_NAME:
            return "__btrc_mutex_arc_destroy"
        return f"{emitted_name}_destroy"

    def destroy_symbol(self, type_expr: TypeExpr) -> str:
        """Return the terminal destroy callback for one managed value type."""
        if self.is_string(type_expr):
            return "__btrc_string_release_cleanup"
        if self.is_mutex(type_expr):
            return "__btrc_mutex_arc_destroy"
        return f"{self.runtime_name(type_expr)}_destroy"

    def emitted_value_c_type(self, emitted_name: str) -> str:
        """Return the exact C value type stored by lexical ownership state."""
        if self.is_native_name(emitted_name):
            return f"struct __btrc_native_{emitted_name}*"
        if emitted_name == STRING_RUNTIME_NAME:
            return "const char*"
        if emitted_name == MUTEX_RUNTIME_NAME:
            return "__btrc_mutex_val_t*"
        return f"struct {emitted_name}*"


class CleanupScope(Protocol):
    """The lexical cleanup contract used by one retained domain owner."""

    def exception_cleanup_active(self) -> bool: ...

    def mark_cleanup_registration(self) -> None: ...


class CallableBodyFacts(Protocol):
    """Per-body callable facts consumed by ownership decisions."""

    def call_returns_owned(self, expression, effect=None) -> bool: ...

    def resolved_type(self, expression: object) -> TypeExpr | None: ...

    def conditional_branch_entries(self, expression): ...

    def at_flow(self, state): ...

    def source_binding_c_name(self, name: str) -> str: ...


@dataclass(slots=True)
class UnwindSlot:
    """One slot of a lexical scope under error returns.

    Its pad stage takes the value, clears the slot and releases the taken
    value: through the emitted type's release when ``emitted_name`` is set,
    otherwise by passing it to ``release_function``
    (docs/design/error-return-exceptions.md, section 2.5).
    """

    name: str
    c_type: str
    emitted_name: str = ""
    release_function: str = ""


@dataclass(slots=True)
class UnwindScope:
    """The slots of one lexical scope and the unwind jumps that name its stages.

    ``entry`` is the number of the enclosing scope's slots declared when this
    scope opened, the stage its pad continues at. ``jumps[k]`` holds the gotos
    of the guards and raises lowered while ``k`` of this scope's slots were
    declared. They are named when the scope closes.
    """

    entry: int
    slots: list[UnwindSlot]
    jumps: dict[int, list[IRGoto]]


@dataclass(slots=True)
class UnwindFrame:
    """The error exit of one function body under error returns.

    ``exits`` are the jumps that reach the frame exit. ``exit`` names it and
    ``state`` the local holding the thread record's address; each is
    allocated when first needed and is "" until then.
    """

    exits: list[IRGoto]
    exit: str = ""
    state: str = ""


class CleanupScopeState:
    """Own lexical exception-cleanup markers for one lowering session.

    Under error returns the same scopes own slots in place of runtime
    markers: each registration site declares a slot of the innermost scope,
    and a scope's pad releases its slots when an error leaves it
    (docs/design/error-return-exceptions.md, section 2.5).
    """

    # The mark a placed call carries until its guard's label is named; the
    # frame finish replaces it with that label (IRCall.unwind, section 2.3).
    GUARDED = "__btrc_guarded"
    RAISE = "__btrc_error_raise"

    def __init__(
        self,
        session: LoweringSession,
        *,
        cross_function_enabled: bool,
        error_return: bool = False,
        runtime_catalog: RuntimeHelperCatalog | None = None,
    ) -> None:
        self._session = session
        self._cross_function_enabled = cross_function_enabled
        self.error_return = error_return
        self._runtime_catalog = runtime_catalog
        # The C type of a guarded call's value, recorded by the typed lowerer
        # that made the call, for placement to hold it in a temporary when the
        # value is used inside a larger expression (G1). By call identity.
        self._value_types: dict[int, tuple[IRExpr, str]] = {}
        # Calls to foreign functions whose value has no C type the lowerer
        # knows, which placement leaves unguarded. By call identity. The value
        # types are kept until the outermost function body that recorded them
        # closes, the contained calls for the whole session.
        self._contained: dict[int, IRExpr] = {}
        # How many isolated lowerings (a lifted body, a generated function) are open.
        self._isolation_depth = 0
        self._markers: list[str | None] = []
        self._active_markers: set[str] = set()
        self._control_depths: list[int] = []
        self._unwind: list[UnwindScope] = []
        self._frame = UnwindFrame([])
        # Every frame that reached its exit or read the flag, in close order.
        self.closed_frames: list[UnwindFrame] = []
        # The foreign-entry thunk of each function a source function value
        # names, by target, in first-reference order (section 3.2).
        self.foreign_entries: dict[str, str] = {}
        # The slots each function's frame exit releases, by function name.
        self.frame_slots: dict[str, list[UnwindSlot]] = {}

    @contextmanager
    def isolated(self):
        """Isolate marker state while lowering a lifted function body."""
        previous = (self._markers, self._active_markers, self._control_depths, self._unwind, self._frame)
        self._markers = []
        self._active_markers = set()
        self._control_depths = []
        self._unwind = []
        self._frame = UnwindFrame([])
        self._isolation_depth += 1
        try:
            yield
        finally:
            self._isolation_depth -= 1
            self._markers, self._active_markers, self._control_depths, self._unwind, self._frame = previous

    def push_control_context(self) -> None:
        self._control_depths.append(len(self._markers))

    def pop_control_context(self) -> None:
        if self._control_depths:
            self._control_depths.pop()

    def push(self) -> str | None:
        active = self.exception_cleanup_active() and not self.error_return
        marker = self._session.fresh_temp("__btrc_cleanup_scope") if active else None
        self._markers.append(marker)
        if self.error_return:
            self._unwind.append(UnwindScope(len(self._unwind[-1].slots) if self._unwind else 0, [], {}))
        return marker

    def pop(self) -> None:
        if not self._markers:
            return
        marker = self._markers.pop()
        if marker is not None:
            self._active_markers.discard(marker)
        if self.error_return and self._unwind:
            self._unwind.pop()
            if not self._unwind:
                self._close_frame()

    # -- slots, under error returns -----------------------------------------

    @property
    def unwind_scope(self) -> UnwindScope:
        if not self._unwind:
            raise CodegenError("internal compiler error: an error-return slot or jump outside any scope")
        return self._unwind[-1]

    def declare_slot(self, declaration: IRVarDecl, *, emitted_name: str = "", release_function: str = "") -> None:
        """Make ``declaration`` a slot of the innermost scope: NULL or owned from here on."""
        if declaration.is_static or declaration.is_extern or declaration.array_size is not None:
            raise ValueError(f"cleanup slot {declaration.name!r} must be an automatic pointer object")
        if declaration.init is None:
            declaration.init = IRLiteral(text="NULL")
        self.unwind_scope.slots.append(
            UnwindSlot(declaration.name, declaration.c_type.text, emitted_name, release_function)
        )

    def declare_frame_slot(self, function: str, name: str, c_type: str, release_function: str) -> None:
        """A slot of a whole function body that a rewrite after lowering added:
        the frame exit releases it."""
        self.frame_slots.setdefault(function, []).append(UnwindSlot(name, c_type, release_function=release_function))

    def unwind_jump(self, stage: int | None = None) -> IRGoto:
        """The goto of a guard or raise made after ``stage`` of the innermost
        scope's slots were declared, by default all of them so far. Its stage
        is named when the scope closes."""
        scope = self.unwind_scope
        jump = IRGoto(name="")
        scope.jumps.setdefault(len(scope.slots) if stage is None else stage, []).append(jump)
        return jump

    def push_handler(self) -> None:
        """Open the handler of one ``try`` statement (section 2.7): the scope
        the outermost scope of its body continues at. It has no slots."""
        self._unwind.append(UnwindScope(len(self.unwind_scope.slots), [], {}))

    def push_array_scope(self) -> None:
        """Open the scope that a runtime-sized array declared in the middle of
        a block starts (section 2.5). The array's nested block closes its pad,
        so no jump from before the array enters its scope."""
        self._unwind.append(UnwindScope(len(self.unwind_scope.slots), [], {}))

    def pop_array_scope(self) -> None:
        self._unwind.pop()

    def pop_handler(self) -> list[IRGoto]:
        """Close the handler the innermost ``try`` opened and return the jumps
        that reach it, for the statement to name after its entry label."""
        scope = self._unwind.pop()
        return [jump for stage in sorted(scope.jumps) for jump in scope.jumps[stage]]

    def slot_count(self) -> int:
        """How many slots the innermost scope has declared so far."""
        return len(self.unwind_scope.slots) if self.error_return else 0

    def slot_names(self) -> list[str]:
        return [slot.name for slot in self.unwind_scope.slots]

    # -- guards, under error returns (section 2.6) -----------------------------

    def guards(self, call: IRExpr) -> bool:
        """Whether Stage 4 follows ``call`` with a guard: the callee table of section 4.3.

        Not a catalog helper without ``"raise"``, a hosted function that is not
        callback-capable, a realtime-safe external, or a call in a realtime
        function. An indirect call is guarded unless it is typed realtime.
        """
        if not self.error_return or self._session.realtime_body or not isinstance(call, IRCall):
            return False
        if self._contained.get(id(call)) is call:
            return False
        callee = call.callee
        if not isinstance(callee, str):
            return call.realtime_provenance != "typed-realtime-function"
        if callee == self.RAISE:
            # A raise is followed by its own jump to the pad, not by a guard.
            return False
        catalog = self._runtime_catalog
        if catalog is not None and catalog.intrinsic_target(callee):
            return False
        if catalog is not None and (
            catalog.contains(callee) or (call.helper_ref and catalog.contains(call.helper_ref))
        ):
            return catalog.raises(callee) or catalog.raises(call.helper_ref)
        if HOSTED_ABI.function(callee) is not None:
            return HOSTED_ABI.callback_capable(callee)
        return callee not in self._session.module.realtime_safe_externals

    def runtime_helper(self, name: str) -> bool:
        return self._runtime_catalog is not None and self._runtime_catalog.contains(name)

    ENTRY_PREFIX = "__btrc_entry_"

    def foreign_entry(self, target: str) -> str:
        """The name a function value the source wrote refers to (section 3.2):
        under error returns its target's foreign-entry thunk, which the frame
        finish builds once the target's signature is lowered."""
        if not self.error_return:
            return target
        return self.foreign_entries.setdefault(target, f"{self.ENTRY_PREFIX}{target}")

    # The try retains that count a borrowed value (section 2.8). An adopt
    # leaves the value owned where it was when it fails; a replacement's
    # failure leaves the edge unchanged.
    COUNTING_TRY_RETAINS = frozenset({"__btrc_arc_try_retain", "__btrc_arc_try_retain_edge"})

    def retained_slot(self, call: IRExpr) -> UnwindSlot | None:
        """The open slot whose borrowed value a counting try retain counts, by
        its first operand naming it, or None (slot rule 2)."""
        if not (
            isinstance(call, IRCall)
            and isinstance(call.callee, str)
            and call.callee in self.COUNTING_TRY_RETAINS
            and call.args
            and isinstance(call.args[0], IRVar)
        ):
            return None
        name = call.args[0].name
        return next((slot for scope in reversed(self._unwind) for slot in scope.slots if slot.name == name), None)

    def unplaced(self, call: IRExpr) -> bool:
        """A call Stage 4 guards that has no guard yet."""
        return isinstance(call, IRCall) and not call.unwind and self.guards(call)

    def guard(self, call: IRCall, stage: int | None = None) -> IRIf:
        """Mark ``call`` placed and return the guard its statement is followed by."""
        call.unwind = self.GUARDED
        return IRIf(condition=self.pending(), then_block=IRBlock(stmts=[self.unwind_jump(stage)]))

    def contained(self, call: IRExpr) -> bool:
        return self._contained.get(id(call)) is call

    def contain(self, call: IRExpr) -> None:
        """Leave a call with no typed value unguarded: only a foreign function
        has one, and an error a callback raises under it, with no frame waiting,
        is reported where the callback returns to it (section 3.2)."""
        if self.error_return:
            self._contained[id(call)] = call

    def mark_release(self, call: IRExpr) -> None:
        """Leave a call to a compiler-generated release unguarded: a release
        cannot raise (D2), and the hand-built function making it has no scope."""
        if self.error_return:
            self._contained[id(call)] = call

    def record_value_type(self, value: IRExpr, c_type: str) -> None:
        """Note the C type of a guarded call or a conditional, for a temporary placement may need (G1, G2)."""
        if self.error_return and c_type and c_type != "void":
            self._value_types[id(value)] = (value, c_type)

    def value_type(self, value: IRExpr) -> str:
        entry = self._value_types.get(id(value))
        return entry[1] if entry is not None and entry[0] is value else ""

    def continue_unwind(self, scope: UnwindScope, jumps: list[IRGoto]) -> None:
        """Hand the jumps that leave ``scope`` to the stage it continues at.

        ``scope`` is the innermost scope; its parent names the stage when it
        closes, and the function body's scope hands them to the frame exit.
        """
        if not jumps:
            return
        if len(self._unwind) > 1:
            self._unwind[-2].jumps.setdefault(scope.entry, []).extend(jumps)
        else:
            self._frame.exits.extend(jumps)

    def name_frame_exit(self) -> str:
        """Allocate the frame exit and name every jump that reaches it."""
        frame = self._frame
        if frame.exits and not frame.exit:
            frame.exit = self._session.fresh_temp("__btrc_error_exit")
        for jump in frame.exits:
            jump.name = frame.exit
        return frame.exit

    def error_state(self) -> IRVar:
        """The local holding this thread's record, through which the flag is read (D14)."""
        if not self._frame.state:
            self._frame.state = self._session.fresh_temp("__btrc_error_state")
        return IRVar(name=self._frame.state)

    def pending(self) -> IRFieldAccess:
        """``state->error_pending`` through the function's error-state local."""
        return IRFieldAccess(obj=self.error_state(), field="error_pending", arrow=True)

    def _close_frame(self) -> None:
        frame = self._frame
        if frame.exits or frame.state:
            self.name_frame_exit()
            self.closed_frames.append(frame)
        self._frame = UnwindFrame([])
        if not self._isolation_depth:
            # Every value a body recorded was placed when its statement was.
            # The contained calls stay: the frame finish verifies against them.
            self._value_types.clear()

    def mark_cleanup_registration(self) -> None:
        if not self._markers:
            return
        marker = self._markers[-1]
        if marker is not None:
            self._active_markers.add(marker)

    def is_active(self, marker: str | None) -> bool:
        return marker is not None and marker in self._active_markers

    def exception_cleanup_active(self) -> bool:
        return self._session.in_try_depth > 0 or self._cross_function_enabled or self.error_return

    def control_marker(self, targets: set[str]) -> str | None:
        for index in range(len(self._session.control_context) - 1, -1, -1):
            if self._session.control_context[index] not in targets:
                continue
            depth = self._control_depths[index]
            return next(
                (marker for marker in self._markers[depth:] if self.is_active(marker)),
                None,
            )
        return None

    def return_marker(self) -> str | None:
        return next(
            (marker for marker in self._markers if self.is_active(marker)),
            None,
        )

    @property
    def depth(self) -> int:
        return len(self._markers)

    def marker_from(self, position: int) -> str | None:
        return next((marker for marker in self._markers[position:] if self.is_active(marker)), None)

    def entry(self, marker: str | None) -> list[IRStmt]:
        if marker is None:
            return []
        self._session.require_helper("__btrc_cleanup_mark")
        return [
            IRVarDecl(
                c_type=CType(text="int"),
                name=marker,
                init=IRCall(
                    callee="__btrc_cleanup_mark",
                    args=[],
                    helper_ref="__btrc_cleanup_mark",
                ),
            )
        ]

    def exit(self, marker: str | None) -> list[IRStmt]:
        if marker is None:
            return []
        self._session.require_helper("__btrc_discard_cleanups_to")
        return [
            IRExprStmt(
                expr=IRCall(
                    callee="__btrc_discard_cleanups_to",
                    args=[IRVar(name=marker)],
                    helper_ref="__btrc_discard_cleanups_to",
                )
            )
        ]


class CycleReturnBoundaryLowerer:
    """Drain cycles on every exit of one function body.

    The structured-IR shape of a cycle boundary, shared by a public collection
    method's batched release boundary and a program entry's boundary:
    ``return v;`` becomes
    ``T __btrc_cycle_return_N = v; <drain>; return __btrc_cycle_return_N;``,
    a bare ``return;`` gets the drain before it, and a body that can fall off
    its end gets one last. A return whose value an earlier boundary already
    materialized keeps that temporary, and trailing cleanup exits stay after
    the drain.

    The transformation depends only on the function it rewrites, never on the
    lowering session: each function numbers its return temporaries from 1,
    skipping every name the function already declares. btrcc's
    CycleReturnBoundaryLowerer is the same rule, so placement and names are
    identical in both compilers.
    """

    PROGRAM_ENTRIES = frozenset({"btrc_main", "main"})
    BATCHED_RELEASE_DRAIN = "__btrc_flush_cycles"
    # A program entry's drain has its own helper so Stage 5 can delete it, by
    # callee name, when the program releases no cyclable value.
    PROGRAM_DRAIN = "__btrc_program_cycle_boundary"
    _DRAINS = frozenset({BATCHED_RELEASE_DRAIN, PROGRAM_DRAIN})

    def __init__(self, function: IRFunctionDef, drain: str) -> None:
        self._function = function
        self._drain = drain
        self._counter = 0
        self._local_names = {parameter.name for parameter in function.params}

    @classmethod
    def install_batched_release_boundary(cls, function: IRFunctionDef) -> bool:
        """Flush at each exit of a public collection method that batched an explicit release."""
        return cls(function, cls.BATCHED_RELEASE_DRAIN).install()

    @classmethod
    def install_program_boundary(cls, function: IRFunctionDef) -> bool:
        """Drain at each exit of a program entry; Stage 5 deletes the calls a program does not need."""
        return cls(function, cls.PROGRAM_DRAIN).install()

    @classmethod
    def is_program_drain(cls, statement: object) -> bool:
        """Whether ``statement`` is one program-entry drain call."""
        return (
            isinstance(statement, IRExprStmt)
            and isinstance(statement.expr, IRCall)
            and statement.expr.callee == cls.PROGRAM_DRAIN
        )

    def install(self) -> bool:
        body = self._function.body
        if body is None:
            return False
        self._local_names.update(node.name for node in IRStmt.walk_value(body) if isinstance(node, IRVarDecl))
        self._rewrite_block(body)
        if IRStatementSequence(body.stmts).may_fall_through() and not self._ends_with_drain(body.stmts):
            body.stmts.append(self._drain_statement())
        return True

    def _rewrite_block(self, block: IRBlock) -> None:
        rewritten: list[IRStmt] = []
        for statement in block.stmts:
            self._rewrite_nested(statement)
            if isinstance(statement, IRReturn):
                cleanup_exits = IRStatementSequence(rewritten).take_cleanup_exits()
                if statement.value is not None and not self._is_materialized_return(rewritten, statement):
                    result = self._next_return_name()
                    rewritten.append(
                        IRVarDecl(
                            c_type=self._function.return_type,
                            name=result,
                            init=statement.value,
                            is_cycle_return_temp=True,
                        )
                    )
                    statement.value = IRVar(name=result)
                if not self._ends_with_drain(rewritten):
                    rewritten.append(self._drain_statement())
                rewritten.extend(cleanup_exits)
            rewritten.append(statement)
        block.stmts = rewritten

    def _rewrite_nested(self, statement: IRStmt) -> None:
        if isinstance(statement, IRBlock):
            self._rewrite_block(statement)
        elif isinstance(statement, IRIf):
            self._rewrite_block(statement.then_block)
            if statement.else_block is not None:
                self._rewrite_block(statement.else_block)
        elif isinstance(statement, (IRWhile, IRDoWhile, IRFor)):
            self._rewrite_block(statement.body)
        elif isinstance(statement, IRSwitch):
            for case in statement.cases:
                block = IRBlock(stmts=case.body)
                self._rewrite_block(block)
                case.body = block.stmts

    def _next_return_name(self) -> str:
        while True:
            self._counter += 1
            name = f"__btrc_cycle_return_{self._counter}"
            if name not in self._local_names:
                self._local_names.add(name)
                return name

    @staticmethod
    def _is_materialized_return(statements: list[IRStmt], statement: IRReturn) -> bool:
        if not isinstance(statement.value, IRVar):
            return False
        return any(
            isinstance(declaration, IRVarDecl)
            and declaration.is_cycle_return_temp
            and declaration.name == statement.value.name
            for declaration in statements
        )

    def _drain_statement(self) -> IRExprStmt:
        return IRExprStmt(expr=IRCall(callee=self._drain, helper_ref=self._drain, args=[]))

    @classmethod
    def _ends_with_drain(cls, statements: list[IRStmt]) -> bool:
        if not statements:
            return False
        statement = statements[-1]
        return bool(
            isinstance(statement, IRExprStmt)
            and isinstance(statement.expr, IRCall)
            and (statement.expr.helper_ref in cls._DRAINS or statement.expr.callee in cls._DRAINS)
        )


class ManagedLifetimeLowerer:
    """Lower every managed-value lifetime transition for one lexical context."""

    def __init__(
        self,
        *,
        context: LoweringSession,
        analyzed: AnalyzedProgram,
        values: ManagedValueSemantics,
        cycles: CycleMetadata,
        cleanup_slots: CleanupSlotRegistry,
        cleanup_scope: CleanupScope,
        types: CTypeLowerer,
    ) -> None:
        self._session = context
        self._analyzed = analyzed
        self._values = values
        self._cycles = cycles
        self._cleanup_slots = cleanup_slots
        self._cleanup_scope = cleanup_scope
        self._types = types

    def require_helper(self, name: str) -> None:
        self._session.require_helper(name)

    def _retain_form(self, plain: str) -> str:
        """The retain helper for this point (section 2.8): under error returns
        the try form in the body of a destructor hook or a destroy function,
        whose failure raises and is guarded; the plain form, fatal on a
        destroying object, everywhere else."""
        if self._cleanup_scope.error_return and self._session.destructor_body:
            return plain.replace("__btrc_arc_", "__btrc_arc_try_", 1)
        return plain

    def retain_value(self, value, type_expr):
        if self._values.is_native(type_expr):
            return IRCall(
                callee=self._values.native_lifetime_symbol(self._values.runtime_name(type_expr), "retain"), args=[value]
            )
        helper = "__btrc_string_retain" if self._values.is_string(type_expr) else self._retain_form("__btrc_arc_retain")
        self._session.require_helper(helper)
        return IRCall(callee=helper, args=[value], helper_ref=helper)

    def retain_edge_value(self, value, type_expr, owner):
        if self._values.is_string(type_expr) or self._values.is_native(type_expr):
            return self.retain_value(value, type_expr)
        helper = self._retain_form("__btrc_arc_retain_edge")
        self._session.require_helper(helper)
        return IRCall(callee=helper, args=[value, owner], helper_ref=helper)

    def adopt_edge_value(self, value, type_expr, owner):
        if self._values.is_string(type_expr) or self._values.is_native(type_expr):
            return self._no_op()
        helper = self._retain_form("__btrc_arc_adopt_edge")
        self._session.require_helper(helper)
        return IRCall(callee=helper, args=[value, owner], helper_ref=helper)

    def unlink_edge_value(self, value, type_expr, owner=None):
        if self._values.is_string(type_expr) or self._values.is_native(type_expr):
            return self._no_op()
        helper = "__btrc_arc_unlink_edge"
        self._session.require_helper(helper)
        return IRCall(
            callee=helper, args=[value, owner if owner is not None else IRLiteral(text="NULL")], helper_ref=helper
        )

    def replace_edge_value(self, slot, replacement, type_expr, owner, *, adopt: bool):
        """Replace one persistent class edge as one topology transaction."""
        if not self._values.is_arc(type_expr):
            raise ValueError("transactional edge replacement requires an ARC type")
        access = self._cleanup_slots.ensure_arc_slot_adapter(CType(text=self._types.render(type_expr)))
        # Clearing the edge is a release, never a try retain (D10).
        releasing = isinstance(replacement, IRLiteral) and replacement.text == "NULL"
        helper = "__btrc_arc_replace_edge" if releasing else self._retain_form("__btrc_arc_replace_edge")
        self._session.require_helper(helper)
        return IRCall(
            callee=helper,
            helper_ref=helper,
            args=[
                IRCast(target_type=CType(text="volatile void*"), expr=IRAddressOf(expr=slot)),
                IRFunctionRef(name=access),
                replacement,
                owner,
                self.arc_type_descriptor(type_expr),
                IRLiteral(text="1" if adopt else "0"),
            ],
        )

    def destroy_slot(self, slot, type_expr, *, edge_owner=None):
        """Exclusively destroy the value still held by one exact-typed slot."""
        access = self._cleanup_slots.ensure_arc_slot_adapter(CType(text=self._types.render(type_expr)))
        helper = "__btrc_arc_destroy_edge" if edge_owner is not None else "__btrc_arc_destroy_slot"
        self._session.require_helper(helper)
        args = [
            IRCast(target_type=CType(text="volatile void*"), expr=slot),
            IRFunctionRef(name=access),
        ]
        if edge_owner is not None:
            args.append(edge_owner)
        args.append(self.arc_type_descriptor(type_expr))
        return IRCall(callee=helper, args=args, helper_ref=helper)

    def release_value(self, value, type_expr):
        if self._values.is_native(type_expr):
            return self.release_emitted_value(value, self._values.runtime_name(type_expr))
        if self._values.is_string(type_expr):
            helper = "__btrc_string_release"
            self._session.require_helper(helper)
            return IRCall(callee=helper, args=[value], helper_ref=helper)
        helper = "__btrc_arc_release" if self._cycles.type_may_cycle(type_expr) else "__btrc_arc_release_acyclic"
        self._session.require_helper(helper)
        return IRCall(callee=helper, args=[value, self.arc_type_descriptor(type_expr)], helper_ref=helper)

    def replace_managed_slot(
        self,
        target: IRExpr,
        target_type: TypeExpr,
        value: IRExpr,
        *,
        value_owned: bool,
    ) -> IRExpr:
        """Commit one new persistent +1 before releasing a slot's old value."""
        replacement_decl = self._managed_temporary(target_type, "__btrc_slot_new")
        old_decl = self._managed_temporary(target_type, "__btrc_slot_old")
        declarations = [replacement_decl, old_decl]
        replacement = IRVar(name=replacement_decl.name)
        old = IRVar(name=old_decl.name)
        sequence = [IRBinOp(left=replacement, op="=", right=value)]
        if not value_owned:
            sequence.append(self.retain_value(replacement, target_type))
        # A string's release runs no destructor and cannot throw, so nothing
        # can unwind while the new reference waits to be stored.
        if not self._values.is_string(target_type):
            self.protect_temporary(
                replacement_decl,
                target_type,
                declarations,
                sequence,
                "__btrc_slot_cleanup",
            )
        sequence.extend(
            [
                IRBinOp(left=old, op="=", right=target),
                IRBinOp(left=target, op="=", right=replacement),
                IRBinOp(left=replacement, op="=", right=IRLiteral(text="NULL")),
                self.release_value(old, target_type),
            ]
        )
        poll = self.poll_released_values(target_type)
        if poll is not None:
            sequence.append(poll)
        sequence.append(target)
        return IRStmtExpr(stmts=declarations, result=IRCommaExpr(expressions=sequence))

    def _managed_temporary(self, type_expr: TypeExpr, prefix: str) -> IRVarDecl:
        declaration = IRVarDecl(
            c_type=CType(text=self._types.render(type_expr)),
            name=self._session.fresh_temp(prefix),
            init=IRLiteral(text="NULL"),
        )
        self._session.record_declaration(declaration)
        return declaration

    def release_edge_value(self, value, type_expr, replacement=None):
        if self._values.is_string(type_expr) or self._values.is_native(type_expr):
            return self.release_value(value, type_expr)
        helper = "__btrc_arc_release_edge"
        self._session.require_helper(helper)
        return IRCall(
            callee=helper,
            helper_ref=helper,
            args=[
                value,
                self.arc_type_descriptor(type_expr),
                replacement if replacement is not None else IRLiteral(text="NULL"),
            ],
        )

    def release_emitted_value(self, value, emitted_name: str):
        if self._values.is_native_name(emitted_name):
            return IRCall(callee=self._values.native_lifetime_symbol(emitted_name, "release"), args=[value])
        if emitted_name == STRING_RUNTIME_NAME:
            helper = "__btrc_string_release"
            self._session.require_helper(helper)
            return IRCall(callee=helper, args=[value], helper_ref=helper)
        helper = (
            "__btrc_arc_release" if self.emitted_release_can_enqueue(emitted_name) else "__btrc_arc_release_acyclic"
        )
        self._session.require_helper(helper)
        return IRCall(callee=helper, args=[value, self.emitted_type_descriptor(emitted_name)], helper_ref=helper)

    def release_scope(self, managed, *, force: bool = True) -> list[IRStmt]:
        """Clear and release every owner leaving one lexical scope."""
        statements: list[IRStmt] = []
        for local in reversed(managed):
            local_c_name = local.c_name or local.name
            if local.cleanup_kind == "thread":
                self._session.require_helper("__btrc_thread_free")
                statements.append(
                    IRExprStmt(
                        expr=IRCall(
                            callee="__btrc_thread_free",
                            args=[self._take_thread_handle(IRVar(name=local_c_name))],
                            helper_ref="__btrc_thread_free",
                        )
                    )
                )
                continue
            value_decl = IRVarDecl(
                c_type=CType(text=self._values.emitted_value_c_type(local.type_name)),
                name=self._session.fresh_temp("__btrc_scope_released"),
                init=IRVar(name=local_c_name),
            )
            self._session.record_declaration(value_decl)
            statements.extend(
                [
                    value_decl,
                    IRAssign(target=IRVar(name=local_c_name), value=IRLiteral(text="NULL")),
                    IRExprStmt(expr=self.release_emitted_value(IRVar(name=value_decl.name), local.type_name)),
                ]
            )
        emitted_names = [
            local.type_name
            for local in managed
            if local.cleanup_kind == "arc" and local.type_name != STRING_RUNTIME_NAME
        ]
        flush = (
            self.flush_release_batch(emitted_names=emitted_names)
            if force
            else self.poll_release_batch(emitted_names=emitted_names)
        )
        if flush is not None:
            statements.append(IRExprStmt(expr=flush))
        return statements

    def arc_type_descriptor_size(self, type_expr):
        """Interfaces use the receiver's descriptor, not a copied static fallback."""
        type_expr = self._values.canonical(type_expr) or type_expr
        return (
            IRLiteral(text="0")
            if type_expr.base in self._analyzed.interface_table
            else IRSizeof(operand=CType(text="__btrc_arc_type"))
        )

    def arc_type_descriptor(self, type_expr):
        """Build the copied runtime descriptor for one concrete managed type."""
        type_expr = self._values.canonical(type_expr) or type_expr
        if type_expr.base in self._analyzed.interface_table:
            return IRLiteral(text="NULL")
        if self._values.is_native(type_expr):
            raise CodegenError("Native objects do not have a BTRC ARC descriptor")
        if self._values.is_mutex(type_expr):
            self._session.require_helper("__btrc_mutex_arc_type")
            return IRAddressOf(expr=IRVar(name="__btrc_mutex_arc_descriptor"))
        visitor = self._cycles.visitor_for(type_expr)
        return IRAddressOf(
            expr=IRCompoundLiteral(
                c_type=CType(text="__btrc_arc_type"),
                fields=[
                    ("visit", IRFunctionRef(name=visitor) if visitor else IRLiteral(text="NULL")),
                    ("destroy", IRFunctionRef(name=self._values.destroy_symbol(type_expr))),
                    ("hook", IRLiteral(text="NULL")),
                    ("guard", IRLiteral(text="NULL")),
                    ("raise", IRLiteral(text="NULL")),
                ],
            )
        )

    def emitted_type_descriptor(self, emitted_name: str):
        if emitted_name in self._analyzed.interface_table:
            return IRLiteral(text="NULL")
        if self._values.is_native_name(emitted_name):
            raise CodegenError("Native objects do not have a BTRC ARC descriptor")
        if emitted_name == MUTEX_RUNTIME_NAME:
            self._session.require_helper("__btrc_mutex_arc_type")
            return IRAddressOf(expr=IRVar(name="__btrc_mutex_arc_descriptor"))
        visitor = self._cycles.emitted_visitor_symbol(emitted_name)
        return IRAddressOf(
            expr=IRCompoundLiteral(
                c_type=CType(text="__btrc_arc_type"),
                fields=[
                    ("visit", IRFunctionRef(name=visitor) if visitor else IRLiteral(text="NULL")),
                    ("destroy", IRFunctionRef(name=f"{emitted_name}_destroy")),
                    ("hook", IRLiteral(text="NULL")),
                    ("guard", IRLiteral(text="NULL")),
                    ("raise", IRLiteral(text="NULL")),
                ],
            )
        )

    def poll_released_values(self, *type_exprs):
        return self.release_batch_boundary(
            type_exprs=[value for value in type_exprs if self._values.is_arc(value)], force=False
        )

    def flush_released_values(self, *type_exprs):
        return self.release_batch_boundary(
            type_exprs=[value for value in type_exprs if self._values.is_arc(value)], force=True
        )

    def poll_release_batch(self, *, type_exprs=(), emitted_names=()):
        return self.release_batch_boundary(
            type_exprs=type_exprs,
            emitted_names=emitted_names,
            force=False,
        )

    def flush_release_batch(self, *, type_exprs=(), emitted_names=()):
        return self.release_batch_boundary(
            type_exprs=type_exprs,
            emitted_names=emitted_names,
            force=True,
        )

    def release_batch_boundary(self, *, type_exprs=(), emitted_names=(), force: bool):
        can_enqueue = any(self._cycles.type_may_cycle(item) for item in type_exprs) or any(
            self.emitted_release_can_enqueue(item) for item in emitted_names
        )
        if not can_enqueue:
            return None
        helper = "__btrc_flush_cycles" if force else "__btrc_poll_cycles"
        self._session.require_helper(helper)
        if not force:
            self._session.require_helper("__btrc_flush_cycles")
        return IRCall(callee=helper, args=[], helper_ref=helper)

    def emitted_release_can_enqueue(self, emitted_name: str) -> bool:
        if emitted_name == MUTEX_RUNTIME_NAME:
            return True
        return self._cycles.emitted_may_cycle(emitted_name)

    def cleanup_registration(self, declaration, type_expr, prefix, *, active: bool | None = None):
        """Build one exception cleanup registration guarded by a local flag.

        Under error returns the declaration becomes a slot of the innermost
        scope instead, and nothing is emitted.
        """
        if active is None:
            active = self._cleanup_scope.exception_cleanup_active()
        if not active:
            return ([], [])
        if self._cleanup_scope.error_return:
            self._cleanup_scope.declare_slot(declaration, emitted_name=self._values.runtime_name(type_expr))
            return ([], [])
        flag_decl = IRVarDecl(
            c_type=CType(text="bool"), name=self._session.fresh_temp(prefix), init=IRLiteral(text="false")
        )
        self._session.record_declaration(flag_decl)
        flag = IRVar(name=flag_decl.name)
        register = self.register_cleanup_slot(declaration, type_expr)
        register_once = IRTernary(
            condition=flag,
            true_expr=IRLiteral(text="0"),
            false_expr=IRCommaExpr(
                expressions=[register, IRBinOp(left=flag, op="=", right=IRLiteral(text="true")), IRLiteral(text="0")]
            ),
        )
        return ([flag_decl], [register_once])

    def register_cleanup_slot(self, declaration, type_expr):
        """Protect one initialized managed slot using ordinary exception cleanup."""
        self._cleanup_scope.mark_cleanup_registration()
        emitted_name = self._values.runtime_name(type_expr)
        destroy = self._values.cleanup_destroy_symbol(emitted_name)
        direct_cleanup = emitted_name == STRING_RUNTIME_NAME or self._values.is_native_name(emitted_name)
        if emitted_name == STRING_RUNTIME_NAME:
            self._session.require_helper(destroy)
        visitor = None if direct_cleanup else self._visitor_expression(type_expr)
        destroy_callback = (
            IRLiteral(text="NULL") if emitted_name in self._analyzed.interface_table else IRFunctionRef(name=destroy)
        )
        return self._cleanup_slots.register(declaration, destroy_callback, visitor=visitor, direct=direct_cleanup)

    def cleanup_slot_expressions(self, declaration, type_expr) -> list[IRExpr]:
        """Protect one initialized managed slot: its registration, or under
        error returns nothing, the declaration being a slot of its scope."""
        if self._cleanup_scope.error_return:
            self._cleanup_scope.declare_slot(declaration, emitted_name=self._values.runtime_name(type_expr))
            return []
        return [self.register_cleanup_slot(declaration, type_expr)]

    def release_call(self, callee: str, args: list[IRExpr]) -> IRCall:
        """A call to a compiler-generated release function, never guarded (D2)."""
        call = IRCall(callee=callee, args=args)
        self._cleanup_scope.mark_release(call)
        return call

    def record_value_type(self, value: IRExpr, c_type: str) -> None:
        """Note a generated call's C value type for guard placement (G1)."""
        self._cleanup_scope.record_value_type(value, c_type)

    def declare_direct_slot(self, declaration: IRVarDecl, release_function: str) -> None:
        """Under error returns: a slot whose pad passes its value to ``release_function``."""
        self._session.require_helper(release_function)
        self._cleanup_scope.declare_slot(declaration, release_function=release_function)

    def unwind_pad(self, falls_through: bool) -> list[IRStmt]:
        """Close the innermost scope's pad (docs/design/error-return-exceptions.md, 2.5).

        Each stage some guard or raise names gets its label, and below the
        highest named stage every slot is taken and released in reverse
        declaration order; the last stage continues where the scope's own
        slots end, in the enclosing scope or at the frame exit. A body that
        may fall through skips the pad. A scope no jump names emits nothing,
        and jumps made before its first slot go straight to its continuation.
        """
        scope = self._cleanup_scope.unwind_scope
        staged = sorted(stage for stage, jumps in scope.jumps.items() if stage > 0 and jumps)
        leaving = list(scope.jumps.get(0, ()))
        statements: list[IRStmt] = []
        if staged:
            labels = {stage: self._session.fresh_temp("__btrc_unwind") for stage in staged}
            end = self._session.fresh_temp("__btrc_scope_end") if falls_through else ""
            if end:
                statements.append(IRGoto(name=end))
            for stage in range(staged[-1], 0, -1):
                label = labels.get(stage)
                if label is not None:
                    statements.append(IRLabel(name=label))
                    for jump in scope.jumps[stage]:
                        jump.name = label
                statements.extend(self.release_slot(scope.slots[stage - 1]))
            continuation = IRGoto(name="")
            statements.append(continuation)
            leaving.append(continuation)
            if end:
                statements.append(IRLabel(name=end))
        self._cleanup_scope.continue_unwind(scope, leaving)
        return statements

    def release_slot(self, slot: UnwindSlot) -> list[IRStmt]:
        """Take one slot, clear it and release what it held, as an early return does."""
        if slot.release_function == "__btrc_thread_free":
            return [
                IRExprStmt(
                    expr=IRCall(
                        callee="__btrc_thread_free",
                        args=[self._take_thread_handle(IRVar(name=slot.name))],
                        helper_ref="__btrc_thread_free",
                    )
                )
            ]
        value_type = self._values.emitted_value_c_type(slot.emitted_name) if slot.emitted_name else slot.c_type.rstrip()
        value_decl = IRVarDecl(
            c_type=CType(text=value_type),
            name=self._session.fresh_temp("__btrc_scope_released"),
            init=IRVar(name=slot.name),
        )
        self._session.record_declaration(value_decl)
        value = IRVar(name=value_decl.name)
        if slot.emitted_name:
            release = self.release_emitted_value(value, slot.emitted_name)
        else:
            helper = slot.release_function if self._cleanup_scope.runtime_helper(slot.release_function) else ""
            release = IRCall(callee=slot.release_function, args=[value], helper_ref=helper)
        return [
            value_decl,
            IRAssign(target=IRVar(name=slot.name), value=IRLiteral(text="NULL")),
            IRExprStmt(expr=release),
        ]

    def register_named_cleanup(
        self, var_name: str, emitted_name: str, statements: list[IRStmt]
    ) -> CleanupRegistration | None:
        """Register one named managed local with the active cleanup scope.

        Under error returns the local becomes a slot of its scope, and there
        is no recipe: a slot never needs registering again.
        """
        if not self._cleanup_scope.exception_cleanup_active():
            return
        if self._cleanup_scope.error_return:
            declaration = self._cleanup_slots.require_declaration(statements, var_name)
            self._cleanup_scope.declare_slot(declaration, emitted_name=emitted_name)
            return None
        self._cleanup_scope.mark_cleanup_registration()
        declaration = self._cleanup_slots.require_declaration(statements, var_name)
        destroy = self._values.cleanup_destroy_symbol(emitted_name)
        if emitted_name == STRING_RUNTIME_NAME or self._values.is_native_name(emitted_name):
            if emitted_name == STRING_RUNTIME_NAME:
                self._session.require_helper(destroy)
            recipe = CleanupRegistration(declaration, destroy, direct=True)
            statements.extend(self.reissue_cleanup(recipe))
            return recipe
        visitor_name = self._cycles.emitted_visitor_symbol(emitted_name)
        if emitted_name == MUTEX_RUNTIME_NAME:
            self._session.require_helper("__btrc_mutex_arc_type")
        recipe = CleanupRegistration(
            declaration, None if emitted_name in self._analyzed.interface_table else destroy, visitor_name
        )
        statements.extend(self.reissue_cleanup(recipe))
        return recipe

    def register_direct_cleanup(
        self, var_name: str, cleanup_fn: str, statements: list[IRStmt]
    ) -> CleanupRegistration | None:
        if not self._cleanup_scope.exception_cleanup_active():
            return
        if self._cleanup_scope.error_return:
            self.declare_direct_slot(self._cleanup_slots.require_declaration(statements, var_name), cleanup_fn)
            return None
        self._cleanup_scope.mark_cleanup_registration()
        declaration = self._cleanup_slots.require_declaration(statements, var_name)
        self._session.require_helper(cleanup_fn)
        recipe = CleanupRegistration(declaration, cleanup_fn, direct=True)
        statements.extend(self.reissue_cleanup(recipe))
        return recipe

    def reissue_cleanup(self, recipe: CleanupRegistration) -> list[IRStmt]:
        if self._cleanup_scope.error_return:
            # A slot is declared once and stays one: nothing to register again.
            return []
        destroy = IRFunctionRef(name=recipe.destroy) if recipe.destroy else IRLiteral(text="NULL")
        visitor = IRFunctionRef(name=recipe.visitor) if recipe.visitor else IRLiteral(text="NULL")
        return [
            IRExprStmt(
                expr=self._cleanup_slots.register(recipe.declaration, destroy, visitor=visitor, direct=recipe.direct)
            )
        ]

    def protect_temporary(
        self, declaration, type_expr, declarations, prefix, flag_prefix, *, active: bool | None = None
    ) -> None:
        cleanup_decls, cleanup_exprs = self.cleanup_registration(declaration, type_expr, flag_prefix, active=active)
        declarations.extend(cleanup_decls)
        prefix.extend(cleanup_exprs)

    def release_and_clear(self, value, type_expr, declarations, c_type) -> list:
        saved_decl = IRVarDecl(c_type=CType(text=c_type), name=self._session.fresh_temp("__btrc_released_operand"))
        self._session.record_declaration(saved_decl)
        declarations.append(saved_decl)
        saved = IRVar(name=saved_decl.name)
        expressions = [
            IRBinOp(left=saved, op="=", right=value),
            IRBinOp(left=value, op="=", right=IRLiteral(text="NULL")),
            self.release_value(saved, type_expr),
        ]
        poll = self.poll_release_batch(type_exprs=[type_expr] if self._values.is_arc(type_expr) else [])
        if poll is not None:
            expressions.append(poll)
        return expressions

    def _visitor_expression(self, type_expr):
        visitor = self._cycles.visitor_for(type_expr)
        if self._values.is_mutex(type_expr):
            self._session.require_helper("__btrc_mutex_arc_type")
        return IRFunctionRef(name=visitor) if visitor else IRLiteral(text="NULL")

    def _take_thread_handle(self, value):
        """Move one addressable thread handle before runtime disposal."""
        slot_name = self._session.fresh_temp("__btrc_thread_slot")
        handle_name = self._session.fresh_temp("__btrc_thread_handle")
        slot = IRVar(name=slot_name)
        handle = IRVar(name=handle_name)
        return IRStmtExpr(
            stmts=[
                IRVarDecl(c_type=CType(text="__btrc_thread_t* volatile*"), name=slot_name),
                IRVarDecl(c_type=CType(text="__btrc_thread_t*"), name=handle_name),
            ],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=slot, op="=", right=IRAddressOf(expr=value)),
                    IRBinOp(left=handle, op="=", right=IRDeref(expr=slot)),
                    IRBinOp(left=IRDeref(expr=slot), op="=", right=IRLiteral(text="NULL")),
                    handle,
                ]
            ),
        )

    def _no_op(self):
        return IRCast(target_type=CType(text="void"), expr=IRLiteral(text="0"))


class OwnershipOperandOrder:
    """Compute stabilization pins and concrete temporary value types."""

    def __init__(
        self,
        context: LoweringSession,
        analyzed: AnalyzedProgram,
        values: ManagedValueSemantics,
        types: CTypeLowerer,
        ownership: OwnershipLowerer,
    ) -> None:
        self._session = context
        self._analyzed = analyzed
        self._values = values
        self._types = types
        self._ownership = ownership

    def has_effect(self, node) -> bool:
        """Whether evaluating ``node`` can change a later operand."""
        return self._ownership.has_observable_effect(node)

    def operands_require_order(self, nodes) -> bool:
        """Whether C's unspecified operand order can change semantics."""
        effects = [self.has_effect(node) for node in nodes]
        for left_index, left in enumerate(nodes):
            for right_index in range(left_index + 1, len(nodes)):
                right = nodes[right_index]
                if effects[left_index] and (not self._ownership.reorder_inert(right)):
                    return True
                if effects[right_index] and (not self._ownership.reorder_inert(left)):
                    return True
        return False

    def source_order_pin_flags(self, nodes, type_exprs, owned, *, effects=None) -> list[bool]:
        if effects is None:
            effects = [self.has_effect(node) for node in nodes]
        elif len(effects) != len(nodes):
            raise ValueError("operand effect facts do not match source operands")
        return [
            bool(
                OwnershipLowerer.borrowed_value_can_be_pinned(nodes[index])
                and (not owned[index])
                and self._values.is_managed(type_exprs[index])
                and any(effects[index + 1 :])
            )
            for index in range(len(nodes))
        ]

    def operand_c_type(self, node, type_expr):
        if isinstance(node, Identifier) and any(node.name in values for values in self._analyzed.enum_table.values()):
            return "int"
        source_type = self._session.type_of(node)
        if source_type is not None:
            source_type = self._types.resolve_active_type(source_type)
        source_canonical = self._types.canonical_type(source_type)
        effective_canonical = self._types.canonical_type(type_expr)
        if (
            effective_canonical is not None
            and effective_canonical.pointer_depth == 0
            and not effective_canonical.is_array
            and not self._types.render(effective_canonical).rstrip().endswith("*")
        ):
            # Sequenced operands are assigned after declaration. A scalar's
            # source-slot constness does not qualify its copied value. Implicit
            # pointers such as string retain their pointee's qualification.
            return self._types.value_storage_c_type(effective_canonical)
        if (
            source_type is not None
            and source_canonical is not None
            and effective_canonical is not None
            and self._types.same_canonical_shape(source_canonical, effective_canonical)
        ):
            # The typedef spelling is the only representation of qualifiers on
            # an intermediate pointer layer. Keep it on ordered temporaries
            # whenever target preparation did not change the physical C type.
            return self._types.render(source_type)
        return self._types.render(type_expr)


class OwnershipLowerer:
    """Own ownership lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        index_protocols: IndexedProtocolResolver,
        values: ManagedValueSemantics,
        cycles: CycleMetadata,
        lifetime: ManagedLifetimeLowerer,
        cleanup_scope: CleanupScopeState,
        *,
        program_has_exceptions: bool,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._index_protocols = index_protocols
        self._values = values
        self._cycles = cycles
        self._lifetime = lifetime
        self._cleanup_scope = cleanup_scope
        self.program_has_exceptions = bool(program_has_exceptions)
        self._normalizing_void_main = False
        self._init_ownership_state()

    def materialize_release_target(self, target: ManagedSlotTarget) -> list[IRStmt]:
        """Take and clear one owned alias before its ordinary release."""
        resolved = self._types.canonical_type(target.type_expr)
        managed = self._values.is_managed(resolved)
        if not managed and self._session.type_of_is_specialized(target.source):
            return []

        statements, slot = self._materialize_slot(target, resolved, "__btrc_release_slot")
        if managed and self._values.is_arc(resolved) and target.edge_owner is not None:
            statements.append(
                IRExprStmt(
                    expr=self._lifetime.replace_edge_value(
                        slot,
                        IRLiteral(text="NULL"),
                        resolved,
                        target.edge_owner,
                        adopt=False,
                    )
                )
            )
        else:
            statements.extend(self._take_clear_release(slot, resolved, managed=managed))

        batch = self._session.explicit_release_batch
        flush = None
        if managed:
            flush = (
                self._lifetime.poll_released_values(resolved)
                if batch is not None
                else self._lifetime.flush_released_values(resolved)
            )
        if flush is not None:
            if batch is not None:
                batch.deferred = True
            statements.append(IRExprStmt(expr=flush))
        return statements

    def materialize_delete_target(self, target: ManagedSlotTarget) -> list[IRStmt]:
        """Clear one slot while enforcing exclusive ARC terminal destruction."""
        resolved = self._types.canonical_type(target.type_expr)
        if resolved is None:
            raise CodegenError("delete requires a resolved physical slot type")
        managed = self._values.is_managed(resolved)
        statements, slot = self._materialize_slot(target, resolved, "__btrc_delete_slot")
        if managed and self._values.is_arc(resolved):
            statements.append(
                IRExprStmt(
                    expr=self._lifetime.destroy_slot(
                        slot.expr,
                        resolved,
                        edge_owner=target.edge_owner,
                    )
                )
            )
            return statements
        statements.extend(self._take_clear_destroy(slot, resolved, managed=managed))
        return statements

    def _materialize_slot(
        self,
        target: ManagedSlotTarget,
        type_expr: TypeExpr | None,
        prefix: str,
    ) -> tuple[list[IRStmt], IRDeref]:
        if type_expr is None:
            raise CodegenError("ownership operation requires a resolved physical slot type")
        value_c_type = self._types.render(type_expr)
        slot_declaration = IRVarDecl(
            c_type=CType(text=f"{CType.qualify_volatile_object(value_c_type, True)}*"),
            name=self._session.fresh_temp(prefix),
            init=IRAddressOf(expr=target.slot),
        )
        self._session.record_declaration(slot_declaration)
        statements: list[IRStmt] = [
            *target.declarations,
            *(IRExprStmt(expr=expression) for expression in target.setup),
            slot_declaration,
        ]
        return statements, IRDeref(expr=IRVar(name=slot_declaration.name))

    def _take_clear_release(
        self,
        slot: IRDeref,
        type_expr: TypeExpr,
        *,
        managed: bool,
    ) -> list[IRStmt]:
        value_declaration = IRVarDecl(
            c_type=CType(text=self._types.render(type_expr)),
            name=self._session.fresh_temp("__btrc_release_value"),
            init=slot,
        )
        self._session.record_declaration(value_declaration)
        value = IRVar(name=value_declaration.name)
        release = self._lifetime.release_value(value, type_expr) if managed else IRCall(callee="free", args=[value])
        return [
            value_declaration,
            IRAssign(target=slot, value=IRLiteral(text="NULL")),
            IRExprStmt(expr=release),
        ]

    def _take_clear_destroy(
        self,
        slot: IRDeref,
        type_expr: TypeExpr,
        *,
        managed: bool,
    ) -> list[IRStmt]:
        value_declaration = IRVarDecl(
            c_type=CType(text=self._types.render(type_expr)),
            name=self._session.fresh_temp("__btrc_delete_value"),
            init=slot,
        )
        self._session.record_declaration(value_declaration)
        value = IRVar(name=value_declaration.name)
        destroy = self._lifetime.release_value(value, type_expr) if managed else IRCall(callee="free", args=[value])
        return [
            value_declaration,
            IRAssign(target=slot, value=IRLiteral(text="NULL")),
            IRIf(
                condition=IRBinOp(left=value, op="!=", right=IRLiteral(text="NULL")),
                then_block=IRBlock(stmts=[IRExprStmt(expr=destroy)]),
            ),
        ]

    def materialize(self, plan, lowered):
        return lowered

    def owns_result(
        self,
        expression,
        *,
        provenance: CallableBodyFacts,
        call_effect: object | None = None,
        result_type: TypeExpr | None = None,
    ) -> bool:
        """Whether evaluating ``expression`` produces caller-owned +1."""
        if isinstance(expression, Identifier):
            return expression.name in self._analyzed.native_owned_globals and not self._session.local_is_declared(
                expression.name
            )
        if isinstance(expression, NewExpr):
            return self._values.is_managed(result_type or self._session.type_of(expression))
        if isinstance(expression, (BraceInitializer, ListLiteral, MapLiteral)):
            result_type = self._session.type_of(expression)
            return bool(result_type and result_type.base in self._analyzed.class_table)
        if isinstance(expression, CastExpr):
            target = TypeSystem.canonical_declaration_type(expression.target_type, self._analyzed.typedef_table)
            source = TypeSystem.canonical_declaration_type(
                self._session.type_of(expression.expr), self._analyzed.typedef_table
            )
            if TypeSystem.native_resource_query_type(
                self._analyzed.class_table, target, source
            ) or TypeSystem.native_objective_c_downcast(self._analyzed.class_table, target, source):
                return True
            return self._values.is_managed(self._session.type_of(expression)) and self.owns_result(
                expression.expr, provenance=provenance
            )
        if isinstance(expression, FStringLiteral):
            return any(isinstance(part, FStringExpr) for part in expression.parts)
        if isinstance(expression, AssignExpr):
            return self._assignment_owns_result(expression, provenance)
        if isinstance(expression, (FieldAccessExpr, IndexExpr)):
            result_type = self._session.type_of(expression)
            custom_getter = self._custom_getter(expression)
            return bool(
                self._values.is_managed(result_type)
                and (
                    self.projection_is_owned_call(expression)
                    or custom_getter
                    or self.owns_result(expression.obj, provenance=provenance)
                )
            )
        if isinstance(expression, TernaryExpr):
            return self._conditional_result_is_owned(
                expression, (expression.true_expr, expression.false_expr), provenance
            )
        if isinstance(expression, BinaryExpr) and expression.op == "??":
            return self._conditional_result_is_owned(expression, (expression.left, expression.right), provenance)
        if isinstance(expression, BinaryExpr):
            result_type = self._session.type_of(expression)
            if self._is_string_concat(expression, result_type):
                return True
            return self._overloaded_result_is_owned(expression, expression.left, expression.op)
        if isinstance(expression, UnaryExpr):
            return self._overloaded_result_is_owned(expression, expression.operand, expression.op, unary=True)
        if not isinstance(expression, CallExpr):
            return False
        return self.source_call_owns_result(
            expression,
            provenance,
            call_effect,
            result_type=result_type,
        )

    def lowered_result_is_owned(
        self,
        expression,
        *,
        provenance: CallableBodyFacts,
        result_type: TypeExpr | None = None,
    ) -> bool:
        """Whether ordinary expression lowering returns caller-owned +1 IR."""
        key = id(expression)
        if key in self._session.owning_overrides:
            return self._session.ownership_overrides.get(key, False)
        resolved_result_type = result_type or self._session.type_of(expression)
        if self._values.is_managed(resolved_result_type) and isinstance(expression, CallExpr):
            return True
        source_owned = self.owns_result(
            expression,
            provenance=provenance,
            result_type=resolved_result_type,
        )
        if source_owned:
            return True
        if isinstance(expression, CastExpr) and self._values.is_managed(resolved_result_type):
            return self.lowered_result_is_owned(
                expression.expr,
                provenance=provenance,
                result_type=provenance.resolved_type(expression.expr),
            )
        return False

    def source_call_owns_result(
        self,
        expression: CallExpr,
        provenance: CallableBodyFacts,
        call_effect: object | None = None,
        *,
        result_type: TypeExpr | None = None,
    ) -> bool:
        """Whether the callee ABI supplies +1 before call-result normalization."""
        resolved_result_type = result_type or self._session.type_of(expression)
        if not self._values.is_managed(resolved_result_type):
            return False
        if self._values.is_string(resolved_result_type):
            return self._string_call_owns_result(expression, provenance, call_effect)
        return provenance.call_returns_owned(expression, call_effect)

    def normalize_branch(
        self,
        expression,
        lowered,
        provenance: CallableBodyFacts,
        *,
        source_owned: bool | None = None,
    ):
        """Promote a selected borrowed branch when its conditional yields +1."""
        if source_owned is None:
            source_owned = self.owns_result(expression, provenance=provenance)
        if isinstance(expression, NullLiteral) or source_owned:
            return lowered
        type_expr = self._session.type_of(expression)
        if not self._values.is_managed(type_expr):
            return lowered
        from ..nodes import CType, IRBinOp, IRCommaExpr, IRStmtExpr, IRVar, IRVarDecl

        declaration = IRVarDecl(
            c_type=CType(text=self._types.render(type_expr)), name=self._session.fresh_temp("__btrc_promoted_branch")
        )
        self._session.record_declaration(declaration)
        value = IRVar(name=declaration.name)
        return IRStmtExpr(
            stmts=[declaration],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=value, op="=", right=lowered),
                    self._lifetime.retain_value(value, type_expr),
                    value,
                ]
            ),
        )

    def projection_is_owned_call(self, expression) -> bool:
        """Whether a projection invokes a managed-return source callable."""
        receiver_type = self._session.type_of(expression.obj)
        if receiver_type is None:
            return False
        if isinstance(expression, IndexExpr):
            return self._index_protocols.class_info(receiver_type, method="get") is not None
        return bool(self._custom_getter(expression))

    def _assignment_owns_result(self, expression: AssignExpr, provenance: CallableBodyFacts) -> bool:
        result_type = self._session.type_of(expression)
        target = expression.target
        rhs_owned = self._virtual_assignment_owns(target)
        return bool(
            self._values.is_managed(result_type)
            and (
                (
                    isinstance(target, (FieldAccessExpr, IndexExpr))
                    and (
                        self.owns_result(target.obj, provenance=provenance)
                        or self._assignment_pins_borrowed_target(target, provenance)
                    )
                )
                or (expression.op == "=" and rhs_owned)
            )
        )

    def _assignment_pins_borrowed_target(self, target, provenance: CallableBodyFacts) -> bool:
        operands = self.assignment_target_operands(target, provenance)
        return bool(self.kept_target_operands(target, operands, provenance))

    def assignment_rhs_supplies_owned_result(
        self,
        expression: AssignExpr,
        provenance: CallableBodyFacts,
    ) -> bool:
        """Whether a virtual store's RHS already supplies the assignment result +1."""
        return bool(expression.op == "=" and self._virtual_assignment_owns(expression.target))

    def _virtual_assignment_owns(self, target) -> bool:
        """Whether a virtual store of a managed value yields a +1 result.

        A property or indexed setter can invalidate whatever the value was
        borrowed from, so the store retains it and the assignment result is
        always owned, exactly as the self-hosted frontend spells it.
        """

        if not self._virtual_assignment_target(target):
            return False
        return self._values.is_managed(self._types.canonical_type(self._session.type_of(target)))

    def _virtual_assignment_target(self, target) -> bool:
        if isinstance(target, IndexExpr):
            return self._index_protocols.class_info(self._session.type_of(target.obj), method="set") is not None
        if not isinstance(target, FieldAccessExpr):
            return False
        receiver_type = self._session.type_of(target.obj)
        class_info = self._analyzed.class_table.get(receiver_type.base) if receiver_type else None
        prop = class_info.properties.get(target.field) if class_info else None
        if prop is None:
            return False
        return not (
            isinstance(target.obj, SelfExpr)
            and self._session.current_property_backing == target.field
            and StorageModel.property_needs_backing(prop)
        )

    def _conditional_result_is_owned(self, expression, branches, provenance: CallableBodyFacts) -> bool:
        result_type = provenance.resolved_type(expression)
        branch_ownership = self.conditional_branch_ownership(expression, provenance)
        return bool(
            self._values.is_managed(result_type)
            and any(branch_ownership)
            and all(
                (
                    owned
                    or isinstance(branch, NullLiteral)
                    or self._values.is_managed(provenance.resolved_type(branch))
                    for branch, owned in zip(branches, branch_ownership)
                )
            )
        )

    def conditional_branch_ownership(self, expression, provenance: CallableBodyFacts) -> tuple[bool, ...]:
        """Classify the lowered selected value at its branch's semantic entry."""
        branch_ownership = []
        for branch, entry in provenance.conditional_branch_entries(expression):
            with provenance.at_flow(entry):
                branch_type = provenance.resolved_type(branch)
                branch_ownership.append(
                    self.lowered_result_is_owned(branch, provenance=provenance, result_type=branch_type)
                )
        return tuple(branch_ownership)

    def _is_string_concat(self, expression: BinaryExpr, result_type) -> bool:
        if expression.op != "+" or not self._values.is_string(result_type):
            return False
        return self._values.is_string(self._session.type_of(expression.left)) and self._values.is_string(
            self._session.type_of(expression.right)
        )

    def _string_call_owns_result(
        self,
        expression: CallExpr,
        provenance: CallableBodyFacts,
        call_effect: object | None = None,
    ) -> bool:
        if provenance.call_returns_owned(expression, call_effect):
            return True
        callee = expression.callee
        if isinstance(callee, Identifier):
            return callee.name in {"__btrc_string_adopt", "__btrc_string_alloc"}
        if not isinstance(callee, FieldAccessExpr):
            return False
        receiver_type = self._session.type_of(callee.obj)
        if self._values.is_string(receiver_type):
            from src.compiler.python.analyzer.types import STRING_METHODS

            method = STRING_METHODS.get(callee.field)
            return bool(method and method.tracked)
        if callee.field != "toString" or receiver_type is None:
            return False
        return bool(
            receiver_type.base != "bool"
            and receiver_type.base not in self._analyzed.enum_table
            and (receiver_type.base not in self._analyzed.rich_enum_table)
        )

    def _custom_getter(self, expression):
        if not isinstance(expression, FieldAccessExpr):
            return None
        from src.compiler.python.analyzer.storage import StorageModel

        return StorageModel.custom_property_getter(
            self._analyzed.class_table, self._session.type_of(expression.obj), expression.field
        )

    def _overloaded_result_is_owned(self, expression, operand, operator: str, *, unary: bool = False) -> bool:
        result_type = self._session.type_of(expression)
        expression_type = self._session.type_of(operand)
        if expression_type is None:
            return False
        class_info = self._analyzed.class_table.get(expression_type.base)
        magic = {"+": "__add__", "-": "__sub__", "*": "__mul__", "/": "__div__", "%": "__mod__"}.get(operator)
        if unary:
            magic = "__neg__" if operator == "-" else None
        return bool(
            result_type is not None
            and result_type.base in self._analyzed.class_table
            and (class_info is not None)
            and (magic in class_info.methods)
        )

    def _init_ownership_state(self) -> None:
        self._managed_vars_stack: list[list[ManagedLocal]] = []
        self._session.local_ownership_scopes: list[dict[str, str | None]] = []
        self._local_c_name_scopes: list[dict[str, str]] = []
        self._local_register_scopes: list[set[str]] = []
        self._loop_scope_depths: list[int] = []
        self._session.control_context = []
        self._session.try_jump_stack = []
        self._control_managed_depths: list[int] = []
        self._session.in_try_depth = 0
        self._session.in_trycatch_depth = 0
        self._session.function_declarations = []

    @contextmanager
    def isolated_function_state(self, return_c_type: str, return_type):
        """Isolate lexical ownership state for a lifted function body."""
        owner_state = (
            self._managed_vars_stack,
            self._local_c_name_scopes,
            self._local_register_scopes,
            self._loop_scope_depths,
            self._control_managed_depths,
        )
        session_state = (
            self._session.local_ownership_scopes,
            self._session.control_context,
            self._session.try_jump_stack,
            self._session.in_try_depth,
            self._session.in_trycatch_depth,
            self._session.function_declarations,
            self._session.current_return_c_type,
            self._session.current_return_type,
            self._session.current_return_owned,
            self._session.owning_overrides,
            self._session.ownership_overrides,
            self._session.type_overrides,
            self._session.c_array_scopes,
            self._session.jump_index,
            self._session.variable_length_declarations,
            self._session.destructor_body,
        )
        self._managed_vars_stack = []
        self._local_c_name_scopes = []
        self._local_register_scopes = []
        self._loop_scope_depths = []
        self._control_managed_depths = []
        self._session.local_ownership_scopes = []
        self._session.control_context = []
        self._session.try_jump_stack = []
        self._session.in_try_depth = 0
        self._session.in_trycatch_depth = 0
        self._session.function_declarations = []
        self._session.current_return_c_type = return_c_type
        self._session.current_return_type = return_type
        self._session.current_return_owned = True
        self._session.owning_overrides = {}
        self._session.ownership_overrides = {}
        self._session.type_overrides = {}
        self._session.c_array_scopes = []
        self._session.jump_index = None
        self._session.variable_length_declarations = set()
        # A lambda or thread entry lifted out of a destructor hook is a
        # function of its own: its retains take the plain form (section 2.8).
        self._session.destructor_body = False
        try:
            with self._cleanup_scope.isolated(), self._session.explicit_release_scope(False):
                yield
        finally:
            (
                self._managed_vars_stack,
                self._local_c_name_scopes,
                self._local_register_scopes,
                self._loop_scope_depths,
                self._control_managed_depths,
            ) = owner_state
            (
                self._session.local_ownership_scopes,
                self._session.control_context,
                self._session.try_jump_stack,
                self._session.in_try_depth,
                self._session.in_trycatch_depth,
                self._session.function_declarations,
                self._session.current_return_c_type,
                self._session.current_return_type,
                self._session.current_return_owned,
                self._session.owning_overrides,
                self._session.ownership_overrides,
                self._session.type_overrides,
                self._session.c_array_scopes,
                self._session.jump_index,
                self._session.variable_length_declarations,
                self._session.destructor_body,
            ) = session_state

    def push_control_context(self, kind: str) -> None:
        self._session.control_context.append(kind)
        self._control_managed_depths.append(len(self._managed_vars_stack))
        self._cleanup_scope.push_control_context()

    def pop_control_context(self) -> None:
        if self._session.control_context:
            self._session.control_context.pop()
            self._control_managed_depths.pop()
            self._cleanup_scope.pop_control_context()

    def exited_try_depth(self, targets: set[str]) -> int:
        """Return try frames crossed before the nearest control target."""
        depth = 0
        for kind in reversed(self._session.control_context):
            if kind in targets:
                return depth
            if kind == "try":
                depth += 1
        return 0

    def get_control_managed_vars(self, targets: set[str]) -> list[ManagedLocal]:
        """Return managed locals exited by the nearest control target."""
        for index in range(len(self._session.control_context) - 1, -1, -1):
            if self._session.control_context[index] not in targets:
                continue
            scope_depth = self._control_managed_depths[index]
            result: list[ManagedLocal] = []
            for scope in self._managed_vars_stack[scope_depth:]:
                result.extend(scope)
            return result
        return []

    def nearest_control_index(self, targets: set[str]) -> int:
        """Return the innermost control-context index matching ``targets``, or -1."""
        for index in range(len(self._session.control_context) - 1, -1, -1):
            if self._session.control_context[index] in targets:
                return index
        return -1

    def managed_from(self, scope_depth: int) -> list[ManagedLocal]:
        """Return managed locals declared at or inside ``scope_depth``."""
        result: list[ManagedLocal] = []
        for scope in self._managed_vars_stack[scope_depth:]:
            result.extend(scope)
        return result

    def register_synthetic_managed_slot(
        self,
        c_name: str,
        class_type: str,
        value_type: TypeExpr,
        *,
        cycle_seed: bool,
    ) -> None:
        if self._managed_vars_stack:
            self._managed_vars_stack[-1].append(
                ManagedLocal(
                    c_name,
                    class_type,
                    cycle_seed,
                    value_type=value_type,
                    c_name=c_name,
                )
            )

    def register_synthetic_thread_slot(self, c_name: str) -> None:
        if self._managed_vars_stack:
            self._managed_vars_stack[-1].append(
                ManagedLocal(
                    c_name,
                    "",
                    False,
                    c_name=c_name,
                    cleanup_kind="thread",
                )
            )

    def push_managed_scope(self) -> None:
        self._managed_vars_stack.append([])

    @property
    def managed_scope_depth(self) -> int:
        return len(self._managed_vars_stack)

    @property
    def cleanup_scope_depth(self) -> int:
        return self._cleanup_scope.depth

    def is_managed_type(self, type_expr: TypeExpr | None) -> bool:
        return self._values.is_managed(type_expr)

    @contextmanager
    def finally_return_slot_guard(self, plan):
        """Guard a finally block's intercepted return slot with managed/exception cleanup.

        Under error returns the slot is already a slot of the scope holding
        the try statement (D13); here it is only an owner a `return`, `break`
        or `continue` in the finally body releases.
        """
        guard_return = bool(
            plan.jump_frame is not None
            and plan.jump_frame.has_return_slot
            and (plan.return_slot_managed or plan.return_slot_is_thread)
        )
        if self._cleanup_scope.error_return:
            if guard_return:
                self.push_managed_scope()
                if plan.return_slot_managed and self._session.current_return_type is not None:
                    return_type = self._session.current_return_type
                    self.register_synthetic_managed_slot(
                        plan.jump_frame.return_name,
                        self._values.runtime_name(return_type),
                        return_type,
                        cycle_seed=self._cycles.type_may_cycle(return_type),
                    )
                else:
                    self.register_synthetic_thread_slot(plan.jump_frame.return_name)
            try:
                yield
            finally:
                if guard_return:
                    self.pop_managed_scope()
                if plan.finally_body is not None:
                    plan.finally_falls_through = IRStatementSequence(plan.finally_body.stmts).may_fall_through()
            return
        marker: str | None = None
        reg_stmts: list[IRStmt] = []
        if guard_return and plan.jump_frame is not None:
            marker = self._cleanup_scope.push()
            self.push_managed_scope()
            if plan.return_slot_managed and self._session.current_return_type is not None:
                return_type = self._session.current_return_type
                runtime_type = self._values.runtime_name(return_type)
                self.register_synthetic_managed_slot(
                    plan.jump_frame.return_name,
                    runtime_type,
                    return_type,
                    cycle_seed=self._cycles.type_may_cycle(return_type),
                )
                if self._cleanup_scope.exception_cleanup_active():
                    scratch = [*plan.statements]
                    reg_start = len(scratch)
                    recipe = self._lifetime.register_named_cleanup(plan.jump_frame.return_name, runtime_type, scratch)
                    self.record_cleanup_registration(recipe)
                    reg_stmts = scratch[reg_start:]
            else:
                self.register_synthetic_thread_slot(plan.jump_frame.return_name)
                if self._cleanup_scope.exception_cleanup_active():
                    self._session.require_helper("__btrc_thread_free")
                    scratch = [*plan.statements]
                    reg_start = len(scratch)
                    recipe = self._lifetime.register_direct_cleanup(
                        plan.jump_frame.return_name, "__btrc_thread_free", scratch
                    )
                    self.record_cleanup_registration(recipe)
                    reg_stmts = scratch[reg_start:]
        try:
            yield
        finally:
            if guard_return:
                self.pop_managed_scope()
                if plan.finally_body is not None:
                    falls_through = IRStatementSequence(plan.finally_body.stmts).may_fall_through()
                    plan.finally_falls_through = falls_through
                    marker_active = self._cleanup_scope.is_active(marker)
                    marker_referenced = falls_through or IRStatementSequence(
                        plan.finally_body.stmts
                    ).references_variable(marker or "")
                    if marker_active and marker_referenced:
                        plan.statements.extend(self._cleanup_scope.entry(marker))
                    plan.statements.extend(reg_stmts)
                    if falls_through and marker_active:
                        plan.return_cleanup_exit = tuple(self._cleanup_scope.exit(marker))
                self._cleanup_scope.pop()
            elif plan.finally_body is not None:
                plan.finally_falls_through = IRStatementSequence(plan.finally_body.stmts).may_fall_through()

    def managed_scope(self, position: int) -> list[ManagedLocal]:
        return self._managed_vars_stack[position]

    def jump_owners(self, position: int, prefix: int) -> list[ManagedLocal]:
        return [
            *self._managed_vars_stack[position][prefix:],
            *(owner for scope in self._managed_vars_stack[position + 1 :] for owner in scope),
        ]

    def record_cleanup_registration(self, recipe: CleanupRegistration | None) -> None:
        if recipe is None:
            return
        for owner in reversed(self._managed_vars_stack[-1]):
            if (owner.c_name or owner.name) == recipe.declaration.name:
                owner.cleanup_registration = recipe
                return
        raise CodegenError("named cleanup registration has no local owner")

    def pop_managed_scope(self) -> list[ManagedLocal]:
        if self._managed_vars_stack:
            return self._managed_vars_stack.pop()
        return []

    def register_managed_var(
        self,
        var_name: str,
        class_type: str,
        value_type: TypeExpr,
        provenance: CallableBodyFacts,
        *,
        cycle_seed: bool,
    ) -> None:
        resolved = self._types.resolve_active_type(value_type)
        if not self._values.is_managed(resolved):
            raise CodegenError("registered managed local has an unmanaged semantic type")
        if self._managed_vars_stack:
            self._managed_vars_stack[-1].append(
                ManagedLocal(
                    var_name,
                    class_type,
                    cycle_seed,
                    value_type=value_type,
                    c_name=self.source_binding_c_name(var_name, provenance),
                )
            )

    def register_thread_var(self, var_name: str, provenance: CallableBodyFacts) -> None:
        """Register one unique joinable owner for structured scope cleanup."""
        if self._managed_vars_stack:
            self._managed_vars_stack[-1].append(
                ManagedLocal(
                    var_name,
                    "",
                    False,
                    c_name=self.source_binding_c_name(var_name, provenance),
                    cleanup_kind="thread",
                )
            )

    def local_cleanup_kind(self, var_name: str, provenance: CallableBodyFacts) -> str | None:
        c_name = self.source_binding_c_name(var_name, provenance)
        for scope in reversed(self._managed_vars_stack):
            for local in reversed(scope):
                if (local.c_name or local.name) == c_name:
                    return local.cleanup_kind
        return None

    def push_local_ownership_scope(self) -> None:
        self._session.local_ownership_scopes.append({})
        self._local_c_name_scopes.append({})
        self._local_register_scopes.append(set())

    def pop_local_ownership_scope(self) -> None:
        if self._session.local_ownership_scopes:
            self._session.local_ownership_scopes.pop()
            self._local_c_name_scopes.pop()
            self._local_register_scopes.pop()

    def mark_register_local(self, name: str) -> None:
        self._local_register_scopes[-1].add(name)

    def is_register_c_name(self, name: str) -> bool:
        for bindings, registers in zip(
            reversed(self._local_c_name_scopes), reversed(self._local_register_scopes), strict=True
        ):
            if name in bindings.values():
                return any(bindings[source] == name for source in registers)
        return False

    def next_source_binding_c_name(self, var_name: str, provenance: CallableBodyFacts) -> str:
        """Allocate a C identity without making the source binding visible."""
        c_name = provenance.source_binding_c_name(var_name)
        active_c_names = {active_name for scope in self._local_c_name_scopes for active_name in scope.values()}
        if c_name in active_c_names:
            c_name = self._session.fresh_temp(c_name)
        return c_name

    def declare_local_ownership(
        self,
        var_name: str,
        provenance: CallableBodyFacts,
        class_type: str | None = None,
        *,
        c_name: str | None = None,
    ) -> str:
        if self._session.local_ownership_scopes:
            self._session.local_ownership_scopes[-1][var_name] = class_type
            current_names = self._local_c_name_scopes[-1]
            # A declaration's own C name replaces a binding the scope already
            # holds: a lambda body local that shadows a capture or parameter
            # is the name every later use in that scope reads.
            if var_name not in current_names or c_name is not None:
                if c_name is None:
                    c_name = self.next_source_binding_c_name(var_name, provenance)
                current_names[var_name] = c_name
            return current_names[var_name]
        return c_name or self.next_source_binding_c_name(var_name, provenance)

    def source_binding_c_name(self, var_name: str, provenance: CallableBodyFacts) -> str:
        """Return the active declaration-specific C name for a source local."""
        for scope in reversed(self._local_c_name_scopes):
            if var_name in scope:
                return scope[var_name]
        return provenance.source_binding_c_name(var_name)

    def managed_local_type(self, var_name: str) -> str | None:
        for scope in reversed(self._session.local_ownership_scopes):
            if var_name in scope:
                return scope[var_name]
        return None

    def managed_local_value_type(
        self,
        var_name: str,
        provenance: CallableBodyFacts,
    ) -> TypeExpr | None:
        """Return the exact semantic type of the active physical owned slot."""
        c_name = self.source_binding_c_name(var_name, provenance)
        for scope in reversed(self._managed_vars_stack):
            for local in reversed(scope):
                if (local.c_name or local.name) == c_name:
                    return local.value_type
        return None

    def unregister_managed_var(self, var_name: str, provenance: CallableBodyFacts) -> None:
        """Stop automatic destruction after an explicit free/delete."""
        c_name = self.source_binding_c_name(var_name, provenance)
        for scope in self._managed_vars_stack:
            scope[:] = [local for local in scope if (local.c_name or local.name) != c_name]
        for scope in reversed(self._session.local_ownership_scopes):
            if var_name in scope:
                scope[var_name] = None
                break

    def get_all_managed_vars(self) -> list[ManagedLocal]:
        result: list[ManagedLocal] = []
        for scope in self._managed_vars_stack:
            result.extend(scope)
        return result

    def mark_borrowed_cycle_seeds(self) -> None:
        """Invalidate the cycle proof of every live lexical ARC alias."""
        for scope in self._managed_vars_stack:
            for local in scope:
                local.mark_cycle_seed()

    def push_loop_scope(self) -> None:
        self._loop_scope_depths.append(len(self._managed_vars_stack))

    def pop_loop_scope(self) -> None:
        if self._loop_scope_depths:
            self._loop_scope_depths.pop()

    @staticmethod
    def descriptor_symbol(emitted_name: str) -> str:
        """Return the interned descriptor symbol for one concrete C type."""
        return f"__btrc_{emitted_name}_arc_type"

    def arc_header_field(self) -> IRStructField:
        """Return the mandatory first field for a managed representation."""
        self._session.require_helper("__btrc_arc_callback_types")
        return IRStructField(c_type=CType(text="__btrc_arc_header"), name=ARC_HEADER_FIELD)

    @staticmethod
    def arc_header_member(value, member: str):
        """Project one member from a pointer's embedded ARC header."""
        header = IRFieldAccess(obj=value, field=ARC_HEADER_FIELD, arrow=True)
        return IRFieldAccess(obj=header, field=member, arrow=False)

    @staticmethod
    def arc_header_initialization(emitted_name: str, self_name: str = "self"):
        """Initialize refcounts and concrete metadata before user constructor code."""
        self_value = IRVar(name=self_name)
        return [
            IRAssign(target=OwnershipLowerer.arc_header_member(self_value, "rc"), value=IRLiteral(text="1")),
            IRAssign(target=OwnershipLowerer.arc_header_member(self_value, "edge_rc"), value=IRLiteral(text="0")),
            IRAssign(
                target=OwnershipLowerer.arc_header_member(self_value, "live_witness"), value=IRLiteral(text="NULL")
            ),
            IRAssign(
                target=OwnershipLowerer.arc_header_member(self_value, "type"),
                value=OwnershipLowerer.descriptor_pointer(emitted_name),
            ),
            IRAssign(target=OwnershipLowerer.arc_header_member(self_value, "incoming"), value=IRLiteral(text="NULL")),
            IRAssign(
                target=OwnershipLowerer.arc_header_member(self_value, "deferred_next"), value=IRLiteral(text="NULL")
            ),
            IRAssign(target=OwnershipLowerer.arc_header_member(self_value, "suppress_hook"), value=IRLiteral(text="0")),
            IRAssign(
                target=OwnershipLowerer.arc_header_member(self_value, "state"), value=IRVar(name="__BTRC_ARC_LIVE")
            ),
        ]

    @staticmethod
    def descriptor_pointer(emitted_name: str):
        return IRAddressOf(expr=IRVar(name=OwnershipLowerer.descriptor_symbol(emitted_name)))

    def emit_arc_descriptor(
        self, emitted_name: str, visitor_name: str | None, hook_name: str | None = None, interface_count: int = 0
    ) -> None:
        """Emit one process-lifetime descriptor for a concrete managed type."""
        emitted = self._session.arc_descriptor_types
        if emitted_name in emitted:
            return
        emitted.add(emitted_name)
        self._session.require_helper("__btrc_arc_callback_types")
        raise_name = None
        guard_name = None
        # Under error returns a descriptor raises by setting the pending error,
        # and an error that leaves a destructor hook is fatal at its guard (D2).
        error_return = self._cleanup_scope.error_return
        if hook_name is not None:
            guard_name = "__btrc_arc_hook_guard" if error_return else "__btrc_arc_guard_hook"
            raise_name = "__btrc_error_raise" if error_return else "__btrc_throw"
            self._session.require_helper(guard_name)
            self._session.require_helper(raise_name)
            declaration = IRFunctionDecl(
                name=hook_name,
                return_type=CType(text="void"),
                params=[IRParam(c_type=CType(text="void*"), name="object")],
                is_static=True,
            )
            self._session.declare_function_once(declaration)
        elif self.program_has_exceptions:
            raise_name = "__btrc_error_raise" if error_return else "__btrc_throw"
            self._session.require_helper(raise_name)
        self._session.module.global_decls.append(
            IRGlobalDecl(
                c_type=CType(text="const __btrc_arc_type"),
                name=OwnershipLowerer.descriptor_symbol(emitted_name),
                init=IRInitializerList(
                    elements=[
                        IRFunctionRef(name=visitor_name) if visitor_name is not None else IRLiteral(text="NULL"),
                        IRFunctionRef(name=f"{emitted_name}_destroy"),
                        IRFunctionRef(name=hook_name) if hook_name is not None else IRLiteral(text="NULL"),
                        IRFunctionRef(name=guard_name) if guard_name is not None else IRLiteral(text="NULL"),
                        IRFunctionRef(name=raise_name) if raise_name is not None else IRLiteral(text="NULL"),
                        IRVar(name=f"__btrc_interfaces_{emitted_name}") if interface_count else IRLiteral(text="NULL"),
                        IRLiteral(text=str(interface_count)),
                    ]
                ),
            )
        )

    def materialize_terminal_operand(
        self,
        value: IRExpr,
        value_type: TypeExpr | None,
        *,
        owned: bool,
    ) -> TerminalOperand:
        """Keep an owned value registered until a non-returning call unwinds it."""
        if not owned:
            return TerminalOperand(statements=(), value=value)
        resolved = self._types.canonical_type(value_type)
        if resolved is None or not self._values.is_managed(resolved):
            raise CodegenError("owned terminal operand requires a resolved managed type")
        declaration = IRVarDecl(
            c_type=CType(text=self._types.render(resolved)),
            name=self._session.fresh_temp("__btrc_terminal_operand"),
            init=value,
        )
        self._session.record_declaration(declaration)
        declarations = [declaration]
        registrations: list[IRExpr] = []
        self._lifetime.protect_temporary(
            declaration,
            resolved,
            declarations,
            registrations,
            "__btrc_terminal_operand_cleanup",
            active=True,
        )
        return TerminalOperand(
            statements=tuple([*declarations, *(IRExprStmt(expr=item) for item in registrations)]),
            value=IRVar(name=declaration.name),
        )

    def plan_return(self, node: ReturnStmt, provenance: CallableBodyFacts) -> ReturnPlan:
        """Capture return ownership facts before expression materialization."""
        returned_local = None
        return_type = self._types.canonical_type(self._session.current_return_type)
        if isinstance(node.value, Identifier):
            if self.managed_local_type(node.value.name) is not None:
                returned_local = node.value.name
            if (
                return_type is not None
                and return_type.base == "Thread"
                and self.local_cleanup_kind(node.value.name, provenance) == "thread"
            ):
                returned_local = node.value.name
        return ReturnPlan(
            source=node.value,
            return_type=self._session.current_return_type,
            return_c_type=self._session.current_return_c_type,
            returned_local=returned_local,
        )

    def materialize_return(
        self,
        plan: ReturnPlan,
        value: IRExpr | None,
        provenance: CallableBodyFacts,
        *,
        effective_type: TypeExpr | None = None,
        owned: bool = False,
        converted: bool = False,
    ) -> list[IRStmt]:
        """Materialize a return from a value lowered by the expression owner."""
        if plan.source is None:
            void_return_value = (
                IRLiteral(text="0")
                if (
                    self._session.current_return_c_type == "int"
                    and self._session.current_return_type is not None
                    and self._session.current_return_type.base == "void"
                    and self._session.current_return_type.pointer_depth == 0
                )
                else None
            )
            return [
                *self._lifetime.release_scope(self.get_all_managed_vars()),
                *self._emit_return_try_pop(),
                *self._emit_return_cleanup_discard(),
                IRReturn(value=void_return_value),
            ]
        if value is None:
            raise ValueError("non-void return materialization requires a value")
        value = self._types.upcast_class_pointer(plan.return_type, effective_type, value)
        managed_value_type = self._values.is_managed(plan.return_type)
        managed_return = managed_value_type and self._session.current_return_owned
        owned_value = bool(managed_return and managed_value_type and owned)
        returned_local = plan.returned_local
        if returned_local is not None and converted:
            returned_local = None
        if returned_local is not None and managed_return:
            owned_value = True
        returned_c_name = self.source_binding_c_name(returned_local, provenance) if returned_local is not None else None
        release_stmts = self._lifetime.release_scope(
            [local for local in self.get_all_managed_vars() if (local.c_name or local.name) != returned_c_name]
        )
        promote_borrowed = managed_return and (not owned_value)
        try_pop = self._emit_return_try_pop()
        cleanup_discard = self._emit_return_cleanup_discard()
        if not release_stmts and (not try_pop) and (not cleanup_discard) and (not promote_borrowed):
            return [IRReturn(value=self._maybe_launder_return(value))]
        temporary = IRVarDecl(
            c_type=CType(text=plan.return_c_type), name=self._session.fresh_temp("__btrc_ret"), init=value
        )
        result = IRVar(name=temporary.name)
        promote = []
        if promote_borrowed:
            promote.append(IRExprStmt(expr=self._lifetime.retain_value(result, plan.return_type)))
        prefix = [temporary, *promote]
        # The returned reference needs an unwind cleanup only while a local's
        # release, whose destructor may throw, runs before the return.
        if managed_return and returned_local is None and release_stmts:
            runtime_type = self._values.runtime_name(plan.return_type)
            self._lifetime.register_named_cleanup(temporary.name, runtime_type, prefix)
            cleanup_discard = self._emit_return_cleanup_discard()
        return [*prefix, *release_stmts, *try_pop, *cleanup_discard, IRReturn(value=self._maybe_launder_return(result))]

    def materialize_intercepted_return(
        self,
        frame: TryJumpFrame,
        plan: ReturnPlan,
        value: IRExpr | None,
        provenance: CallableBodyFacts | None,
        *,
        effective_type: TypeExpr | None = None,
        owned: bool = False,
        converted: bool = False,
    ) -> list[IRStmt]:
        """Store an escaping return into ``frame`` and jump to its branch exit."""
        if frame.in_try_branch:
            frame.try_exit_used = True
            label = frame.try_exit_label
        else:
            frame.catch_exit_used = True
            label = frame.catch_exit_label
        branch_managed = self.managed_from(frame.managed_depth)
        cleanup_exit = self._cleanup_scope.exit(self._cleanup_scope.marker_from(frame.cleanup_depth))
        if plan.source is None or not frame.has_return_slot:
            return [
                *self._lifetime.release_scope(branch_managed, force=True),
                *cleanup_exit,
                IRAssign(target=IRVar(name=frame.action_name), value=IRLiteral(text="1")),
                IRGoto(name=label),
            ]
        if value is None:
            raise ValueError("non-void return materialization requires a value")
        value = self._types.upcast_class_pointer(plan.return_type, effective_type, value)
        canonical_return = self._types.canonical_type(plan.return_type)
        managed_value_type = self._values.is_managed(plan.return_type)
        managed_return = managed_value_type and self._session.current_return_owned
        is_thread_return = bool(
            canonical_return is not None
            and canonical_return.base == "Thread"
            and canonical_return.pointer_depth == 0
            and not canonical_return.is_array
        )
        returned_local = None if converted else plan.returned_local
        returned_c_name = (
            self.source_binding_c_name(returned_local, provenance)
            if returned_local is not None and provenance is not None
            else None
        )
        branch_c_names = {local.c_name or local.name for local in branch_managed}
        moved_branch_c_name = (
            returned_c_name
            if returned_c_name is not None
            and returned_c_name in branch_c_names
            and (managed_return or is_thread_return)
            else None
        )
        moved_outer_thread_c_name = (
            returned_c_name
            if returned_c_name is not None and returned_c_name not in branch_c_names and is_thread_return
            else None
        )
        owned_value = bool(managed_return and (owned or moved_branch_c_name is not None))
        promote_borrowed = managed_return and (not owned_value)
        release_stmts = self._lifetime.release_scope(
            [local for local in branch_managed if (local.c_name or local.name) != moved_branch_c_name],
            force=True,
        )
        prefix: list[IRStmt] = [IRAssign(target=IRVar(name=frame.return_name), value=value)]
        if moved_branch_c_name is not None and self._cleanup_scope.error_return:
            # D13: the branch local moves into the return slot, which then
            # holds the only reference (section 2.7).
            prefix.append(IRAssign(target=IRVar(name=moved_branch_c_name), value=IRLiteral(text="NULL")))
        if moved_outer_thread_c_name is not None:
            prefix.append(IRAssign(target=IRVar(name=moved_outer_thread_c_name), value=IRLiteral(text="NULL")))
        if promote_borrowed and plan.return_type is not None:
            prefix.append(IRExprStmt(expr=self._lifetime.retain_value(IRVar(name=frame.return_name), plan.return_type)))
        if (
            (managed_return or is_thread_return)
            and moved_branch_c_name is None
            and release_stmts
            and frame.return_decl is not None
            and self._cleanup_scope.exception_cleanup_active()
        ):
            self._cleanup_scope.mark_cleanup_registration()
            if managed_return and plan.return_type is not None:
                runtime_type = self._values.runtime_name(plan.return_type)
                destroy = self._values.cleanup_destroy_symbol(runtime_type)
                if runtime_type == STRING_RUNTIME_NAME:
                    self._session.require_helper(destroy)
                if runtime_type == MUTEX_RUNTIME_NAME:
                    self._session.require_helper("__btrc_mutex_arc_type")
                direct = runtime_type == STRING_RUNTIME_NAME or self._values.is_native_name(runtime_type)
                visitor = None if direct else self._cycles.emitted_visitor_symbol(runtime_type)
                recipe = CleanupRegistration(
                    frame.return_decl,
                    None if runtime_type in self._analyzed.interface_table else destroy,
                    visitor,
                    direct=direct,
                )
            else:
                self._session.require_helper("__btrc_thread_free")
                recipe = CleanupRegistration(frame.return_decl, "__btrc_thread_free", direct=True)
            prefix.extend(self._lifetime.reissue_cleanup(recipe))
            cleanup_exit = self._cleanup_scope.exit(self._cleanup_scope.marker_from(frame.cleanup_depth))
        return [
            *prefix,
            *release_stmts,
            *cleanup_exit,
            IRAssign(target=IRVar(name=frame.action_name), value=IRLiteral(text="1")),
            IRGoto(name=label),
        ]

    def materialize_prepared_return(
        self,
        value: IRExpr | None,
    ) -> tuple[list[IRStmt], TryJumpFrame | None]:
        """Return an already-prepared owned return slot after a finally block."""
        if self._session.try_jump_stack and self._session.try_jump_stack[-1].intercept_return:
            outer = self._session.try_jump_stack[-1]
            return (
                self.materialize_intercepted_return(
                    outer,
                    ReturnPlan(
                        source=object() if value is not None else None,
                        return_type=self._session.current_return_type,
                        return_c_type=self._session.current_return_c_type,
                        returned_local=None,
                    ),
                    value,
                    None,
                    effective_type=self._session.current_return_type,
                    owned=True,
                ),
                outer,
            )
        if value is None:
            void_return_value = (
                IRLiteral(text="0")
                if (
                    self._session.current_return_c_type == "int"
                    and self._session.current_return_type is not None
                    and self._session.current_return_type.base == "void"
                    and self._session.current_return_type.pointer_depth == 0
                )
                else None
            )
            return (
                [
                    *self._lifetime.release_scope(self.get_all_managed_vars()),
                    *self._emit_return_try_pop(),
                    *self._emit_return_cleanup_discard(),
                    IRReturn(value=void_return_value),
                ],
                None,
            )
        return_type = self._session.current_return_type
        return_c_type = self._session.current_return_c_type
        managed_return = self._values.is_managed(return_type) and self._session.current_return_owned
        release_stmts = self._lifetime.release_scope(self.get_all_managed_vars())
        try_pop = self._emit_return_try_pop()
        cleanup_discard = self._emit_return_cleanup_discard()
        if not release_stmts and (not try_pop) and (not cleanup_discard):
            return ([IRReturn(value=self._maybe_launder_return(value))], None)
        temporary = IRVarDecl(
            c_type=CType(text=return_c_type),
            name=self._session.fresh_temp("__btrc_ret"),
            init=value,
        )
        self._session.record_declaration(temporary)
        result = IRVar(name=temporary.name)
        prefix: list[IRStmt] = [temporary]
        if managed_return and release_stmts and return_type is not None:
            runtime_type = self._values.runtime_name(return_type)
            self._lifetime.register_named_cleanup(temporary.name, runtime_type, prefix)
            cleanup_discard = self._emit_return_cleanup_discard()
        return (
            [*prefix, *release_stmts, *try_pop, *cleanup_discard, IRReturn(value=self._maybe_launder_return(result))],
            None,
        )

    def _emit_return_try_pop(self) -> list[IRStmt]:
        """Discard cleanups and pop try levels bypassed by a return."""
        return self._emit_try_pop(self._session.in_try_depth)

    def _emit_return_cleanup_discard(self) -> list[IRStmt]:
        """Forget this function's registered slots after ordinary ARC release."""
        return self._cleanup_scope.exit(self._cleanup_scope.return_marker())

    def _emit_try_pop(self, depth: int) -> list[IRStmt]:
        """Discard cleanup registrations and pop ``depth`` active try frames.
        Under error returns a try statement has neither."""
        if depth <= 0 or self._cleanup_scope.error_return:
            return []
        stmts: list[IRStmt] = []
        if self._session.uses_any_helper({"__btrc_register_cleanup", "__btrc_register_direct_cleanup"}):
            self._session.require_helper("__btrc_discard_cleanups")
            level = IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="try_top")
            if depth > 1:
                level = IRBinOp(left=level, op="-", right=IRLiteral(text=str(depth - 1)))
            stmts.append(
                IRExprStmt(
                    expr=IRCall(callee="__btrc_discard_cleanups", args=[level], helper_ref="__btrc_discard_cleanups")
                )
            )
        stmts.extend(OwnershipLowerer._pop_try_frames(depth))
        return stmts

    def materialize_try_exit(self, depth: int) -> list[IRStmt]:
        """Materialize cleanup and try-frame exit for an outward jump."""
        return self._emit_try_pop(depth)

    @staticmethod
    def _pop_try_frames(depth: int) -> list[IRStmt]:
        if depth <= 0:
            return []
        top = IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="try_top")
        expression = (
            IRUnaryOp(op="--", operand=top, prefix=False)
            if depth == 1
            else IRBinOp(left=top, op="-=", right=IRLiteral(text=str(depth)))
        )
        return [IRExprStmt(expr=expression)]

    def _maybe_launder_return(self, value):
        """Prevent setjmp branch folding for managed returns inside try/catch.
        Under error returns there is no setjmp to fold across."""
        if self._session.in_trycatch_depth <= 0 or self._cleanup_scope.error_return:
            return value
        return_type = self._session.current_return_type
        if not self._values.is_managed(return_type):
            return value
        self._session.require_helper("__btrc_launder")
        laundered = IRCall(callee="__btrc_launder", args=[value], helper_ref="__btrc_launder")
        return IRCast(target_type=CType(text=self._session.current_return_c_type), expr=laundered)

    def assignment_target_operands(self, target, provenance: CallableBodyFacts) -> list:
        """Collect target dependencies in source evaluation order.

        A receiver selected for stabilization is kept as one operand.  Otherwise
        raw field/index projections are followed until a receiver whose lifetime
        matters is reached.  This preserves lvalue shape while allowing the outer
        ownership boundary to evaluate each dependency exactly once.
        """
        if isinstance(target, FieldAccessExpr):
            return self._receiver_operands(target.obj, provenance)
        if isinstance(target, IndexExpr):
            return [*self._receiver_operands(target.obj, provenance), target.index]
        return [target]

    def borrowed_projection_owner_operands(
        self,
        expression,
        provenance: CallableBodyFacts,
        *,
        overridden_ids: frozenset[int] = frozenset(),
    ) -> list:
        """Return owned receivers backing an otherwise borrowed projection."""
        if self._overridden(expression, overridden_ids) or self.owns_result(expression, provenance=provenance):
            return []
        if not isinstance(expression, (FieldAccessExpr, IndexExpr)):
            return []
        receiver = expression.obj
        if not self._overridden(receiver, overridden_ids) and self.owns_result(receiver, provenance=provenance):
            return [receiver]
        return self.borrowed_projection_owner_operands(receiver, provenance, overridden_ids=overridden_ids)

    def projection_storage_operands(
        self,
        expression,
        provenance: CallableBodyFacts,
        *,
        call: CallExpr | None = None,
        parameter_index: int | None = None,
        has_later_effects: bool = True,
    ) -> tuple[ProjectionStorageOperand, ...]:
        """Return storage requiring explicit call-scoped stabilization."""
        if self._overridden(expression, frozenset()):
            return ()
        leaf = self._raw_projection_leaf(expression, addressed=False)
        if leaf is None:
            return ()
        projection, direct = leaf
        root = self._projection_storage_root(projection, direct=direct)
        if root is None:
            return ()
        root_expression, managed = root
        owned = bool(managed and self.owns_result(root_expression, provenance=provenance))
        operand = ProjectionStorageOperand(
            expression=root_expression,
            owned=owned,
            keep=bool(managed and not owned),
        )
        if not owned and self._readonly_hosted_borrow_needs_no_guard(
            call,
            parameter_index,
            has_later_effects=has_later_effects,
        ):
            return ()
        return (operand,)

    def _readonly_hosted_borrow_needs_no_guard(
        self,
        call: CallExpr | None,
        parameter_index: int | None,
        *,
        has_later_effects: bool,
    ) -> bool:
        """Recognize an ephemeral FFI read whose owner cannot be invalidated."""
        if has_later_effects or call is None or parameter_index is None:
            return False
        if id(call) not in self._analyzed.hosted_call_ids or not isinstance(call.callee, Identifier):
            return False
        return HOSTED_ABI.parameter_is_read_only_borrow(call.callee.name, parameter_index)

    def _raw_projection_leaf(self, expression, *, addressed: bool):
        """Resolve only unconditional raw-carrier leaves; choices stay lazy."""
        alias_argument = HOSTED_ABI.resolved_alias_argument(expression, self._analyzed.hosted_call_ids)
        if alias_argument is not None:
            nested = self._raw_projection_leaf(alias_argument, addressed=False)
            if nested is not None:
                return nested
            if self._values.is_managed(self._session.type_of(alias_argument)):
                return (alias_argument, True)
            return None
        if isinstance(expression, CastExpr):
            if not self._is_raw_projection_carrier(self._session.type_of(expression)):
                return None
            nested = self._raw_projection_leaf(expression.expr, addressed=False)
            if nested is not None:
                return nested
            if self._values.is_managed(self._session.type_of(expression.expr)):
                return (expression.expr, True)
            return None
        if isinstance(expression, UnaryExpr) and expression.op == "&":
            return self._raw_projection_leaf(expression.operand, addressed=True)
        if (
            isinstance(expression, UnaryExpr)
            and expression.op == "*"
            and (addressed or self._is_raw_projection_carrier(self._session.type_of(expression)))
        ):
            return self._raw_projection_leaf(expression.operand, addressed=False)
        if isinstance(expression, TernaryExpr) or (isinstance(expression, BinaryExpr) and expression.op == "??"):
            return None
        if isinstance(expression, BinaryExpr) and expression.op in {"+", "-"}:
            if not self._is_raw_projection_carrier(self._session.type_of(expression)):
                return None
            candidates = (expression.left, expression.right) if expression.op == "+" else (expression.left,)
            for candidate in candidates:
                if self._is_raw_projection_carrier(self._session.type_of(candidate)):
                    nested = self._raw_projection_leaf(candidate, addressed=False)
                    if nested is not None:
                        return nested
            return None
        if isinstance(expression, (FieldAccessExpr, IndexExpr)) and (
            addressed or self._is_raw_projection_carrier(self._session.type_of(expression))
        ):
            nested = self._raw_projection_leaf(expression.obj, addressed=False)
            return nested if nested is not None else (expression, False)
        return None

    def _projection_storage_root(self, projection, *, direct: bool = False):
        """Find the nearest managed or temporary-struct projection owner."""
        if direct:
            projection_type = self._session.type_of(projection)
            if (
                projection_type is not None
                and self._values.is_managed(projection_type)
                and not isinstance(projection, (SelfExpr, SuperExpr))
            ):
                return (projection, True)
            return None
        if isinstance(projection, CastExpr):
            return self._projection_storage_root(projection.expr)
        if isinstance(projection, UnaryExpr) and projection.op == "*":
            return self._projection_storage_root(projection.operand)
        if isinstance(projection, BinaryExpr) and projection.op in {"+", "-"}:
            candidates = (projection.left, projection.right) if projection.op == "+" else (projection.left,)
            for candidate in candidates:
                if self._is_raw_projection_carrier(self._session.type_of(candidate)):
                    return self._projection_storage_root(candidate)
            return None
        if not isinstance(projection, (FieldAccessExpr, IndexExpr)):
            return None
        receiver = projection.obj
        if self._overridden(receiver, frozenset()):
            return None
        receiver_type = self._session.type_of(receiver)
        if (
            receiver_type is not None
            and self._values.is_managed(receiver_type)
            and not isinstance(receiver, (SelfExpr, SuperExpr))
        ):
            return (receiver, True)
        canonical_receiver = self._types.canonical_type(receiver_type)
        if (
            isinstance(receiver, CallExpr)
            and canonical_receiver is not None
            and canonical_receiver.pointer_depth == 0
            and not canonical_receiver.is_array
            and TypeSystem.record_tag_name(canonical_receiver.base) in self._analyzed.struct_table
        ):
            return (receiver, False)
        return self._projection_storage_root(receiver)

    def _is_raw_projection_carrier(self, type_expr) -> bool:
        canonical = self._types.canonical_type(type_expr)
        return bool(
            canonical
            and not self._values.is_managed(canonical)
            and (canonical.is_array or canonical.pointer_depth > 0 or canonical.base in {"intptr_t", "uintptr_t"})
        )

    def kept_target_operands(self, target, operands, provenance: CallableBodyFacts) -> tuple:
        """Return borrowed managed operands that must outlive target evaluation."""
        if not isinstance(target, (FieldAccessExpr, IndexExpr)):
            return ()
        return tuple(
            operand
            for operand in operands
            if not isinstance(operand, (SelfExpr, SuperExpr))
            and self._values.is_managed(self._session.type_of(operand))
            and (not self.owns_result(operand, provenance=provenance))
        )

    def property_projection(self, target) -> bool:
        """Whether a field-shaped expression is implemented by a getter."""
        if not isinstance(target, FieldAccessExpr):
            return False
        receiver_type = self._session.type_of(target.obj)
        if receiver_type is None:
            return False
        class_info = self._analyzed.class_table.get(receiver_type.base)
        return bool(class_info is not None and target.field in class_info.properties)

    def _receiver_operands(self, receiver, provenance: CallableBodyFacts) -> list:
        receiver_type = self._canonical_receiver_type(self._session.type_of(receiver))
        if receiver_type is not None and receiver_type.is_array:
            return [receiver]
        if (
            isinstance(receiver, Identifier)
            and receiver_type is not None
            and receiver_type.pointer_depth == 0
            and not self._values.is_managed(receiver_type)
        ):
            # A direct value aggregate names the storage itself.  Stabilizing
            # its value would redirect a later field store into a copy.
            return []
        if (
            self.owns_result(receiver, provenance=provenance)
            or self._values.is_managed(self._session.type_of(receiver))
            or self.property_projection(receiver)
        ):
            return [receiver]
        return self.assignment_target_operands(receiver, provenance)

    def _overridden(self, expression, overridden_ids: frozenset[int]) -> bool:
        return bool(id(expression) in overridden_ids or id(expression) in self._session.owning_overrides)

    @staticmethod
    def borrowed_value_can_be_pinned(node) -> bool:
        """Whether a borrowed expression may be retained for local stabilization."""
        return not isinstance(node, (SelfExpr, SuperExpr))

    def has_observable_effect(self, node) -> bool:
        """Whether evaluating an operand or one of its projections can change a sibling."""
        pending = [node]
        projections = []
        while pending:
            node = pending.pop()
            if isinstance(node, Identifier):
                if self._enum_constant_identifier(node):
                    continue
                if node.name in self._analyzed.native_owned_globals and not self._session.local_is_declared(node.name):
                    return True
                if self._session.type_of(node) is None:
                    return True
            elif isinstance(
                node,
                (
                    AssignExpr,
                    BraceInitializer,
                    CallExpr,
                    FStringLiteral,
                    LambdaExpr,
                    ListLiteral,
                    MapLiteral,
                    NewExpr,
                    SpawnExpr,
                ),
            ):
                return True
            elif isinstance(node, UnaryExpr):
                if node.op in {"++", "--"}:
                    return True
                pending.append(node.operand)
            elif isinstance(node, BinaryExpr):
                pending.extend((node.right, node.left))
            elif isinstance(node, TernaryExpr):
                pending.extend((node.false_expr, node.true_expr, node.condition))
            elif isinstance(node, CastExpr):
                pending.append(node.expr)
            elif isinstance(node, TupleLiteral):
                pending.extend(reversed(node.elements))
            elif isinstance(node, FieldAccessExpr):
                if self._rich_enum_variant_tag(node):
                    continue
                if node.optional:
                    return True
                projections.append(node)
                pending.append(node.obj)
            elif isinstance(node, IndexExpr):
                projections.append(node)
                pending.extend((node.index, node.obj))
        # Resolve getter types only if evaluating the operands did not already
        # establish an effect. Inner receiver types are consulted first.
        for node in reversed(projections):
            receiver = self._canonical_receiver_type(self._session.type_of(node.obj))
            if receiver is None:
                continue
            if isinstance(node, IndexExpr):
                if self._index_protocols.class_info(receiver, method="get"):
                    return True
            else:
                owner = self._analyzed.class_table.get(receiver.base)
                if owner is not None and node.field in owner.properties:
                    return True
        return False

    def reorder_inert(self, node) -> bool:
        """Whether evaluating ``node`` cannot observe or change sibling state."""
        while isinstance(node, (CastExpr, UnaryExpr)):
            if isinstance(node, CastExpr):
                node = node.expr
            elif node.op in {"+", "-", "!", "~"}:
                node = node.operand
            else:
                return False
        if isinstance(
            node, (BoolLiteral, CharLiteral, FloatLiteral, IntLiteral, NullLiteral, SizeofExpr, *STRING_CONSTANT_NODES)
        ):
            return True
        if isinstance(node, Identifier):
            return self._enum_constant_identifier(node)
        return isinstance(node, FieldAccessExpr) and self._rich_enum_variant_tag(node)

    def _canonical_receiver_type(self, type_expr):
        return self._types.canonical_type(type_expr)

    def _rich_enum_variant_tag(self, node) -> bool:
        """Whether one projection names a rich enum variant's tag constant."""
        if node.optional or not isinstance(node.obj, Identifier) or self._session.local_is_declared(node.obj.name):
            return False
        declaration = self._analyzed.rich_enum_table.get(node.obj.name)
        return declaration is not None and any(variant.name == node.field for variant in declaration.variants)

    def _enum_constant_identifier(self, node) -> bool:
        """Whether one identifier names a declared enum constant.

        A hosted macro is deliberately excluded: its expansion is unknown, so it
        can neither be assumed free of effects nor reordered against a sibling.
        The self-hosted frontend makes the same fail-closed judgement.
        """

        return any(node.name in values for values in self._analyzed.enum_table.values())

    def reject_opaque_ordering(self, node, context: str, *, typed_declaration: bool = False) -> None:
        """Reject an opaque C value that cannot be sequenced without guessing its type."""
        remedy = "cast it explicitly"
        if typed_declaration:
            remedy += " or provide a typed declaration"
        mapped = self._session.source_map.combined(node.line) if self._session.source_map and node.line else None
        line = mapped[1] if mapped is not None else node.line
        raise CodegenError(f"opaque C operand at {line}:{node.col} precedes an ordered sibling in {context}; {remedy}")

    def materialize_discarded_value(
        self,
        value: IRExpr,
        value_type: TypeExpr,
    ) -> list[IRStmt]:
        """Release one caller-owned result discarded by a statement."""
        temporary = IRVarDecl(
            c_type=CType(text=self._types.render(value_type)),
            name=self._session.fresh_temp("__btrc_discarded"),
            init=value,
        )
        self._session.record_declaration(temporary)
        target = IRVar(name=temporary.name)
        expressions = [self._lifetime.release_value(target, value_type)]
        flush = self._lifetime.poll_release_batch(type_exprs=[value_type] if self._values.is_arc(value_type) else [])
        if flush is not None:
            expressions.append(flush)
        return [
            temporary,
            IRExprStmt(expr=IRCommaExpr(expressions=expressions)),
        ]
