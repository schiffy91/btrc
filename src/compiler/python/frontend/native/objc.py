"""Objective-C declaration import owner."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ...abi.native_generated import (
    NativeAlias,
    NativeBuiltin,
    NativeObjectiveCMethod,
    NativeObjectiveCObject,
    NativePointer,
    NativeQualifiedType,
)
from ...syntax.ast import generated as ast
from .models import (
    NativeActionProjection,
    NativeCallbackProjection,
    NativeCallContract,
    NativeControlActionProjection,
    NativeDelegateProjection,
    NativeImportError,
    NativeInstantiatedProjection,
)

if TYPE_CHECKING:
    from .callbacks import NativeCallbackImporter
    from .state import NativeBindingState
    from .types import NativeTypeImporter


class ObjcNativeImporter:
    """Import Objective-C methods, protocols, error outputs and instantiated subclasses."""

    def __init__(self, state: NativeBindingState, types: NativeTypeImporter, callbacks: NativeCallbackImporter) -> None:
        self._state = state
        self._types = types
        self._callback_importer = callbacks

    def validate_selector_storage(self):
        if not self._state.requires_selector:
            return
        for (module, name), declaration in self._state.declarations.items():
            if name != "SEL" or not isinstance(declaration, ast.TypedefDecl) or declaration.source_file.language != "c":
                continue
            target = declaration.original
            record = self._state.declarations.get((module, target.base))
            if (
                target.pointer_depth == 1
                and not target.is_const
                and isinstance(record, ast.StructDecl)
                and record.is_forward
            ):
                return
        raise NativeImportError("Objective-C selectors require an imported opaque C SEL typedef from the SDK")

    def merge_interfaces(self, interfaces):
        for entry in interfaces:
            previous = self._state.interfaces.get(entry.name)
            if self._state.interface_names.get(entry.identity, entry.name) != entry.name or (
                previous is not None
                and (
                    previous.identity != entry.identity or (previous.complete and entry.complete and previous != entry)
                )
            ):
                raise NativeImportError(f"conflicting Objective-C interface {entry.name!r}")
            self._state.interface_names[entry.identity] = entry.name
            if previous is None or entry.complete:
                self._state.interfaces[entry.name] = entry

    def import_instantiated_entry(self, declaration):
        """A C entry naming an SDK-instantiated adapter class, such as UIApplicationMain.

        The class-name parameter becomes the receiver interface. The call runs
        in the Objective-C adapter unit, where the generated class is named;
        other arguments are C scalars and pointers or borrowed Objective-C
        objects, and the result is a scalar or void.
        """
        signature = declaration.signature
        self._types.require_qualified_convention(signature)
        if (
            signature.variadic
            or declaration.returned_ownership != "unspecified"
            or any(parameter.cf_consumed or parameter.ns_consumed for parameter in declaration.parameter_semantics)
        ):
            raise NativeImportError("instantiated entry functions require a non-variadic, non-consuming signature")
        callbacks = self._callback_importer.project_callbacks(declaration)
        if len(callbacks) != 1 or not isinstance(callbacks[0], NativeInstantiatedProjection):
            raise NativeImportError("an instantiated entry function takes exactly one instantiated adapter")
        callback = callbacks[0]
        names = self._types.parameter_names(declaration.parameter_semantics)
        parameters = []
        nonnull = []
        for index, native in enumerate(signature.parameters):
            if index == callback.parameter_index:
                projected = ast.TypeExpr(base=callback.interface)
                nonnull.append(True)
            else:
                projected = (
                    self._types.objective_c_type(native, parameter=True)
                    if isinstance(self._types.unqualified_native(native), NativeObjectiveCObject)
                    else self._types.call_type(native, parameter=True)
                )
                nonnull.append(self._types.call_nullability(native) == "nonnull")
            parameters.append(ast.Param(type=projected, name=names[index]))
        if isinstance(self._types.unqualified_native(signature.return_type), (NativeObjectiveCObject, NativePointer)):
            raise NativeImportError("instantiated entry functions require a scalar or void result")
        imported = ast.FunctionDecl(
            name=declaration.name,
            return_type=self._types.call_type(signature.return_type),
            params=parameters,
            body=None,
        )
        contract = NativeCallContract(
            tuple(nonnull),
            False,
            tuple(False for _ in parameters),
            resource_parameters=tuple("" for _ in parameters),
            callbacks=callbacks,
        )
        self._types.add(
            declaration.name, imported, self._types.declaration_identity(declaration), call_contract=contract
        )

    def _objective_c_protocol(self, name):
        """The handle of an Objective-C protocol P: a managed object that conforms to P.

        Its methods are the protocol's selected instance requirements. It
        converts to id unchecked, and `(P?)value` asks conformsToProtocol:
        (M3, native-interop-ownership.md section 2.2). The generated unit
        spells it id<P>.
        """
        key = (str(self._state.origin), name)
        if key not in self._state.declarations:
            self._types.add(
                name,
                ast.ClassDecl(name=name, is_abstract=True),
                ("objective-c-protocol", name),
                objective_c_protocol=True,
            )
        owner = self._state.declarations[key]
        if (
            not isinstance(owner, ast.ClassDecl)
            or owner.source_file.language != "objective-c"
            or not owner.source_file.objective_c_protocol
        ):
            raise NativeImportError(f"conflicting native declaration {name!r}")
        return owner

    def import_objective_c_method(self, declaration):
        initializer = (
            declaration.method_family == "init" and not declaration.class_method and declaration.related_result
        )
        # A method of a protocol that names no class (the reader resolves a
        # class first) belongs to the protocol's handle, P: a managed object
        # that a checked (P?)value cast proved to conform (M3).
        protocol_handle = declaration.protocol_owner and declaration.receiver not in self._state.interfaces
        if protocol_handle and (declaration.class_method or declaration.method_family == "init"):
            raise NativeImportError(
                f"Objective-C protocol handles take instance methods outside the init family: {declaration.name}"
            )
        if declaration.optional:
            raise NativeImportError(f"Optional Objective-C calls require an availability check: {declaration.name}")
        if (
            declaration.signature.variadic
            or (declaration.consumes_self and not initializer)
            or declaration.returns_inner_pointer
            or any(parameter.cf_consumed or parameter.ns_consumed for parameter in declaration.parameter_semantics)
        ):
            raise NativeImportError("Objective-C instance/ownership calls require managed native lowering")
        subclass = self._state.callbacks.pop(f"{declaration.name}.self", None)
        if subclass is not None:
            self._import_objective_c_subclass(declaration, subclass, initializer)
            return
        errors = self._objective_c_error_outputs(declaration)
        callbacks = self._callback_importer.project_callbacks(declaration)
        if initializer and callbacks:
            raise NativeImportError("Objective-C initializer callbacks require an explicit publication contract")
        if errors and callbacks:
            raise NativeImportError(f"error-outputs require a method without callback parameters: {declaration.name}")
        if protocol_handle and callbacks:
            raise NativeImportError(f"Objective-C protocol handle methods take no callbacks: {declaration.name}")
        stored = [callback for callback in callbacks if callback.unregister is not None]
        opaque_token = bool(
            stored
            and stored[0].unregister.signature.parameters
            and self._types.unqualified_native(stored[0].unregister.signature.parameters[0]).name in {"", "id"}
        )
        contract = NativeCallContract(callbacks=callbacks, objective_c_method=declaration, error_outputs=errors)
        projected = {callback.parameter_index: callback for callback in callbacks}
        # The compiler supplies a control action's selector itself, and the
        # adapter its own NSError** output.
        hidden = {
            callback.action_index for callback in callbacks if isinstance(callback, NativeControlActionProjection)
        } | set(errors)
        name = declaration.selector.split(":", 1)[0]
        method = ast.MethodDecl(
            access="class" if declaration.class_method or initializer else "public",
            name=name,
            # A protocol's instancetype is any conforming class: its result stays id.
            return_type=self._types.objective_c_type(
                declaration.signature.return_type,
                related_owner=declaration.receiver if declaration.related_result and not protocol_handle else "",
                cancellation_token=opaque_token,
            ),
            params=[
                ast.Param(
                    type=ast.TypeExpr(
                        base=projected[index].parameter_interface
                        if isinstance(projected[index], NativeInstantiatedProjection)
                        else projected[index].interface
                    )
                    if index in projected
                    else self._types.objective_c_type(native, parameter=True),
                    name=f"argument{index}",
                )
                for index, native in enumerate(declaration.signature.parameters)
                if index not in hidden
            ],
        )
        if stored:
            if len(callbacks) != 1:
                raise NativeImportError("stored callback factory currently requires exactly one callback")
            token = (
                ast.TypeExpr(base="id")
                if isinstance(
                    stored[0], (NativeDelegateProjection, NativeActionProjection, NativeControlActionProjection)
                )
                else replace(method.return_type, is_nullable=False, pointer_depth=0)
            )
            if stored[0].unregister.signature.parameters and not stored[0].unregister.class_method:
                self._types.objective_c_class(declaration.receiver)
                token = ast.TypeExpr(
                    base="CallbackToken", generic_args=[ast.TypeExpr(base=declaration.receiver), token]
                )
            method.return_type = ast.TypeExpr(
                base="CallbackContext", generic_args=[ast.TypeExpr(base=stored[0].interface), token]
            )
            method.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"))
        elif any(callback.one_shot for callback in callbacks):
            if len(callbacks) != 1:
                raise NativeImportError("one-shot currently requires exactly one callback")
            method.return_type = ast.TypeExpr(
                base="CallbackRequest", generic_args=[ast.TypeExpr(base=callbacks[0].interface)]
            )
            method.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"))
        owner = (
            self._objective_c_protocol(declaration.receiver)
            if protocol_handle
            else self._types.objective_c_class(declaration.receiver)
        )
        previous = owner.source_file.methods.get(name)
        if previous is not None:
            if previous != contract:
                raise NativeImportError(f"ambiguous Objective-C method projection {declaration.receiver}.{name}")
            return
        owner.source_file.methods[name] = contract
        owner.members.append(method)

    def _objective_c_error_outputs(self, declaration):
        """The native positions of the NSError** parameters error-outputs maps (F1).

        The adapter supplies each such output itself, so the BTRC method omits
        it; an NSError** parameter that error-outputs does not map has no BTRC
        projection.
        """
        names = [parameter.name for parameter in declaration.parameter_semantics]
        prefix = declaration.name + "."
        for key in sorted(self._state.error_outputs):
            if key.startswith(prefix) and key.removeprefix(prefix) not in names:
                raise NativeImportError(f"error-outputs names an unknown Objective-C method parameter: {key}")
        positions = []
        for position, (name, native) in enumerate(zip(names, declaration.signature.parameters, strict=True)):
            key = prefix + name
            mapped = key in self._state.error_outputs
            self._state.error_outputs.discard(key)
            shape = self._error_output_shape(native)
            if mapped and shape != "output":
                raise NativeImportError(f"error-outputs require an NSError** parameter of an Objective-C method: {key}")
            if shape and not mapped:
                raise NativeImportError(f"NSError** parameters require error-outputs: {declaration.name}")
            if mapped:
                positions.append(position)
        if len(positions) > 1:
            raise NativeImportError(f"error-outputs take one NSError** parameter per method: {declaration.name}")
        return tuple(positions)

    def _error_output_shape(self, native):
        """ "output" for an unqualified NSError**, "other" for another NSError** form, else ""."""
        qualified = False
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            qualified |= native.qualifiers.is_const or native.qualifiers.is_volatile or native.qualifiers.is_restrict
            native = native.underlying
        if not isinstance(native, NativePointer):
            return ""
        qualified |= native.qualifiers.is_const or native.qualifiers.is_volatile or native.qualifiers.is_restrict
        error = native.pointee
        nullability = "unannotated"
        while isinstance(error, (NativeAlias, NativeQualifiedType)):
            qualified |= error.qualifiers.is_const or error.qualifiers.is_volatile or error.qualifiers.is_restrict
            if error.qualifiers.nullability != "unannotated":
                nullability = error.qualifiers.nullability
            error = error.underlying
        if not isinstance(error, NativeObjectiveCObject) or error.name != "NSError":
            return ""
        if error.qualifiers.nullability != "unannotated":
            nullability = error.qualifiers.nullability
        if (
            qualified
            or error.class_object
            or error.protocols
            or error.type_arguments
            or nullability not in {"unannotated", "nullable"}
            or native.qualifiers.nullability not in {"unannotated", "nullable"}
        ):
            return "other"
        return "output"

    def _import_objective_c_subclass(self, declaration, binding, initializer):
        """A generated subclass of an SDK class, created by BTRC through the superclass's designated initializer.

        The key maps the initializer's implicit self (`-[UIView
        initWithFrame:].self`). Instance overrides and protocol methods join
        the receiver interface; class overrides, which must return Class, join
        I<Interface>Factory beside create() and return the runtime name of an
        Objective-C class. The initializer becomes a class method that takes
        the factory first and returns the new instance (native-interop-ownership.md
        section 2.2).
        """
        if (
            not isinstance(declaration, NativeObjectiveCMethod)
            or not initializer
            or declaration.protocol_owner
            or not declaration.designated_initializer
        ):
            raise NativeImportError(
                f"subclass adapters require a designated initializer of their superclass: {declaration.name}"
            )
        superclass = binding.superclass
        if declaration.receiver != superclass:
            raise NativeImportError(f"subclass adapter superclass must be the initializer's class: {declaration.name}")
        instance_overrides, class_overrides = self._callback_importer.superclass_overrides(binding)
        if any(key.startswith(declaration.name + ".") for key in self._state.callbacks) or any(
            key.startswith(declaration.name + ".") for key in self._state.error_outputs
        ):
            raise NativeImportError(f"subclass adapter initializers take no other mapping: {declaration.name}")
        protocol = ""
        if binding.methods:
            first = self._state.callback_exports.get(binding.methods[0])
            protocol = first.receiver if isinstance(first, NativeObjectiveCMethod) and first.protocol_owner else ""
        if binding.super_admission:
            methods = self._super_admission_methods(binding, instance_overrides, class_overrides)
            terminal, factory, class_methods = -1, "", ()
        else:
            methods = self._callback_importer.protocol_methods(
                binding, 0, protocol, object_results=True, overrides=instance_overrides
            )
            terminal = self._callback_importer.instantiated_terminal(binding, methods)
            factory, class_methods = self._callback_importer.instantiated_factory(binding, class_overrides)
        projection = NativeInstantiatedProjection(
            binding.interface,
            0,
            protocol,
            binding.scope,
            methods,
            terminal_index=terminal,
            factory=factory,
            superclass=superclass,
            initializer=declaration,
            initializer_parameters=tuple(
                self._types.block_type_spelling(parameter) for parameter in declaration.signature.parameters
            ),
            class_methods=class_methods,
            scoped_super=bool(binding.super_admission),
        )
        name = declaration.selector.split(":", 1)[0]
        method = ast.MethodDecl(
            access="class",
            name=name,
            return_type=self._types.objective_c_type(
                declaration.signature.return_type, related_owner=declaration.receiver
            ),
            params=[
                *(
                    [
                        ast.Param(type=ast.TypeExpr(base=binding.interface), name="receiver"),
                        ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"),
                    ]
                    if binding.super_admission
                    else [ast.Param(type=ast.TypeExpr(base=factory), name="factory")]
                ),
                *[
                    ast.Param(type=self._types.objective_c_type(native, parameter=True), name=f"argument{index}")
                    for index, native in enumerate(declaration.signature.parameters)
                ],
            ],
        )
        contract = NativeCallContract(callbacks=(projection,), objective_c_method=declaration)
        owner = self._types.objective_c_class(declaration.receiver)
        if name in owner.source_file.methods:
            raise NativeImportError(f"ambiguous Objective-C method projection {declaration.receiver}.{name}")
        owner.source_file.methods[name] = contract
        owner.members.append(method)

    def _super_admission_methods(self, binding, methods, class_methods):
        """Checked before/after hooks for one scoped native superclass extent."""
        if class_methods:
            raise NativeImportError("super-admission requires instance overrides")
        hooks = {
            symbol: (before, after, refused, arguments)
            for symbol, before, after, refused, arguments in binding.super_admission
        }
        signatures, projections, identities = [], [], []
        for method in methods:
            if method.selector == "btrcUnregister" or method.selector.startswith("btrcConfigure:"):
                raise NativeImportError(
                    f"super-admission override collides with a generated private selector: {method.name}"
                )
            native_result = method.signature.return_type
            sdk_bool = False
            while isinstance(native_result, (NativeAlias, NativeQualifiedType)):
                sdk_bool |= isinstance(native_result, NativeAlias) and native_result.name == "BOOL"
                native_result = native_result.underlying
            result = self._types.abi_scalar(method.signature.return_type)
            if sdk_bool and isinstance(native_result, NativeBuiltin) and native_result.name == "signed char":
                result = replace(result, base="bool")
            if method.requires_super or result.base not in {"void", "bool"} or result.pointer_depth:
                raise NativeImportError(f"super-admission requires void or BOOL without requires-super: {method.name}")
            before, after, refused, arguments = hooks[method.name]
            before_arguments = arguments == "all"
            if refused is not None and not sdk_bool:
                raise NativeImportError(f"super-admission refused-result requires BOOL: {method.name}")
            refused_result = refused is True
            for name in (before, after):
                if (
                    name in self._state.grammar.load().keywords
                    or name.startswith("__")
                    or (len(name) > 1 and name[0] == "_" and "A" <= name[1] <= "Z")
                ):
                    raise NativeImportError(f"super-admission requires a nonreserved BTRC identifier: {name}")
            parameters = tuple(
                self._types.objective_c_type(value, parameter=True) for value in method.signature.parameters
            )
            signatures.extend(
                [
                    ast.MethodSig(
                        name=before,
                        return_type=ast.TypeExpr(base="bool"),
                        params=[
                            ast.Param(type=value, name=f"argument{index}")
                            for index, value in enumerate(parameters)
                            if before_arguments
                        ],
                    ),
                    ast.MethodSig(
                        name=after,
                        return_type=ast.TypeExpr(base="void"),
                        params=[
                            ast.Param(type=ast.TypeExpr(base="bool"), name="invokedSuper"),
                            ast.Param(type=ast.TypeExpr(base="bool"), name="nativeFailed"),
                        ],
                    ),
                ]
            )
            projections.append(
                NativeCallbackProjection(
                    binding.interface,
                    0,
                    -1,
                    len(parameters),
                    (*parameters, ast.TypeExpr(base="void", pointer_depth=1)),
                    result,
                    tuple(self._types.block_type_spelling(value) for value in method.signature.parameters),
                    self._types.block_type_spelling(method.signature.return_type),
                    method_name=before,
                    native_method=method,
                    super_after=after,
                    super_refused_result=refused_result,
                    super_before_arguments=before_arguments,
                )
            )
            identities.append(
                (
                    method.name,
                    before,
                    after,
                    refused_result,
                    before_arguments,
                    self._types.type_identity(method.signature),
                )
            )
        self._types.add(
            binding.interface,
            ast.InterfaceDecl(name=binding.interface, methods=signatures),
            ("super-admission-interface", tuple(identities)),
        )
        return tuple(projections)
