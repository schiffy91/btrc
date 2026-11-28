"""Callback parameter projection shared by C functions and Objective-C methods."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...abi.native_generated import (
    NativeAlias,
    NativeBuiltin,
    NativeEnumType,
    NativeFunction,
    NativeFunctionType,
    NativeObjectiveCBlock,
    NativeObjectiveCMethod,
    NativeObjectiveCObject,
    NativePointer,
    NativeQualifiedType,
    NativeRecordType,
)
from ...syntax.ast import generated as ast
from .models import (
    NativeActionProjection,
    NativeCallbackProjection,
    NativeControlActionProjection,
    NativeDelegateProjection,
    NativeImportError,
    NativeInstantiatedProjection,
)

if TYPE_CHECKING:
    from .state import NativeBindingState
    from .types import NativeTypeImporter


class NativeCallbackImporter:
    """Project the callback parameters of a native function or method.

    One projector serves C function pointers and Objective-C blocks,
    delegates, actions and instantiated classes, because a binding names
    them all in its callbacks table. It sits below the C and Objective-C
    owners, which both call it.
    """

    def __init__(self, state: NativeBindingState, types: NativeTypeImporter) -> None:
        self._state = state
        self._types = types

    def project_callbacks(self, declaration):
        projections = []
        names = [parameter.name for parameter in declaration.parameter_semantics]
        prefix = declaration.name + "."
        known = {prefix + name for name in names}
        for key in self._state.callbacks:
            if key.startswith(prefix) and key not in known:
                raise NativeImportError(f"callbacks names an unknown function parameter: {key}")
        for index, name in enumerate(names):
            selected = self._state.callbacks.get(f"{declaration.name}.{name}")
            if selected is not None and selected.realtime is not None:
                continue
            binding = self._state.callbacks.pop(f"{declaration.name}.{name}", None)
            if binding is None:
                continue
            if binding.lifetime == "instantiated":
                projections.append(self._project_instantiated(declaration, binding, index))
                continue
            if binding.action_parameter:
                projections.append(self._project_control_action(declaration, binding, index))
                continue
            if binding.action_setter:
                projections.append(self._project_action(declaration, binding, index))
                continue
            if binding.methods:
                projections.append(self._project_delegate(declaration, binding, index))
                continue
            native = self._types.unqualified_native(declaration.signature.parameters[index])
            record_name = ""
            record_contexts = []
            if binding.field:
                if not isinstance(native, NativeRecordType) or native.identity not in self._state.layouts:
                    raise NativeImportError("callback field requires a complete by-value record parameter")
                layout = self._state.layouts[native.identity]
                fields = {field.name: field.field_type for field in layout.fields}
                if layout.record_kind != "struct" or any(
                    name not in fields for name in (binding.field, *binding.contexts)
                ):
                    raise NativeImportError("callback field/context must identify fields of the native struct")
                if binding.field in binding.contexts:
                    raise NativeImportError("callback field and context must be distinct")
                for storage in (fields[name] for name in (binding.field, *binding.contexts)):
                    while True:
                        if (
                            storage.qualifiers.is_const
                            or storage.qualifiers.is_volatile
                            or storage.qualifiers.is_restrict
                        ):
                            raise NativeImportError("callback fields require assignable unqualified storage")
                        if not isinstance(storage, (NativeAlias, NativeQualifiedType)):
                            break
                        storage = storage.underlying
                record_name = self._types.call_type(declaration.signature.parameters[index]).base
                record_contexts = [fields[name] for name in binding.contexts]
                native = self._types.unqualified_native(fields[binding.field])
            is_block = isinstance(native, NativeObjectiveCBlock)
            if is_block != isinstance(declaration, NativeObjectiveCMethod):
                raise NativeImportError(
                    f"callback {binding.parameter}: Objective-C method callbacks require block parameters"
                )
            context_index = -1
            callback_context_indices = binding.context_indices
            callback_context_index = callback_context_indices[0] if callback_context_indices else -1
            if is_block:
                qualified = declaration.signature.parameters[index]
                while True:
                    if qualified.qualifiers.is_volatile or qualified.qualifiers.is_restrict:
                        raise NativeImportError("unsupported Objective-C block qualifiers")
                    if qualified.qualifiers.nullability not in {"unannotated", "nullable", "nonnull"}:
                        raise NativeImportError("unsupported Objective-C block nullability")
                    if not isinstance(qualified, (NativeAlias, NativeQualifiedType)):
                        break
                    qualified = qualified.underlying
                if binding.contexts or binding.context_indices:
                    raise NativeImportError(
                        f"callback {binding.parameter}: block context is compiler-owned; omit context/context-index"
                    )
                signature = self._types.unqualified_native(native.signature)
            else:
                if not binding.field and any(names.count(context) != 1 for context in binding.contexts):
                    raise NativeImportError(f"callback {binding.parameter}: context must identify one native parameter")
                context_index = -1 if binding.field else names.index(binding.contexts[0])
                signature = (
                    self._types.unqualified_native(native.pointee) if isinstance(native, NativePointer) else None
                )
            stored_c = binding.lifetime == "stored" and not is_block
            registration_contexts = tuple(names.index(context) for context in binding.contexts) if stored_c else ()
            if not isinstance(signature, NativeFunctionType) or signature.variadic:
                raise NativeImportError(f"callback {binding.parameter}: expected a nonvariadic function pointer")
            if is_block:
                callback_context_index = len(signature.parameters)
                callback_context_indices = (callback_context_index,)
            if not is_block and any(position >= len(signature.parameters) for position in callback_context_indices):
                raise NativeImportError(f"callback {binding.parameter}: context-index is outside the native signature")
            context_slots = (
                [
                    *(
                        record_contexts
                        if binding.field
                        else [declaration.signature.parameters[position] for position in registration_contexts]
                        if stored_c
                        else [declaration.signature.parameters[context_index]]
                    ),
                    *(signature.parameters[position] for position in callback_context_indices),
                ]
                if not is_block
                else []
            )
            context_spelling = ""
            for context in context_slots:
                if stored_c and self._pointer_width_integer(context):
                    # Slots may spell different typedefs of one integer
                    # (UINT_PTR, DWORD_PTR); conversions use the shared type.
                    spelling = self._types.unqualified_native(context).name
                else:
                    pointer = self._types.unqualified_native(context)
                    pointee = (
                        self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
                    )
                    if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or pointee.qualifiers.is_const:
                        raise NativeImportError(
                            f"callback {binding.parameter}: context must be an unqualified void pointer"
                            + (" or a pointer-width integer" if stored_c else "")
                        )
                    spelling = "pointer"
                if context_spelling and spelling != context_spelling:
                    raise NativeImportError(f"callback {binding.parameter}: context slots must share one type")
                context_spelling = spelling
            for position in binding.owned_arguments:
                if position >= len(signature.parameters) or position in callback_context_indices:
                    raise NativeImportError("callback owned-arguments must identify resource payload parameters")
                if not self._types.resource_name(signature.parameters[position]):
                    raise NativeImportError("callback owned-arguments requires a declared native resource")
            projected = []
            string_arguments = []
            for position, parameter in enumerate(signature.parameters):
                if position in callback_context_indices:
                    projected.append(
                        self._types.call_type(parameter, parameter=True)
                        if context_spelling not in {"", "pointer"}
                        else ast.TypeExpr(base="void", pointer_depth=1)
                    )
                    continue
                if stored_c and self._opaque_handle(parameter):
                    # Borrowed for the call: BTRC can neither dereference nor own it.
                    projected.append(self._types.call_type(parameter, parameter=True))
                    continue
                scalar = self._types.unqualified_native(parameter)
                if isinstance(scalar, NativeRecordType) and scalar.identity in self._state.string_views:
                    if is_block or binding.lifetime != "one-shot":
                        raise NativeImportError("string-views currently requires a C one-shot callback")
                    string_arguments.append((position, self._state.string_views[scalar.identity]))
                    self._state.used_string_views.add(scalar.identity)
                    projected.append(ast.TypeExpr(base="string"))
                    continue
                if position in binding.owned_arguments:
                    projected.append(self._types.resource_call_type(parameter))
                    continue
                if is_block and isinstance(scalar, NativeObjectiveCObject):
                    projected.append(self._types.objective_c_type(parameter, parameter=True))
                    continue
                if not isinstance(scalar, (NativeBuiltin, NativeEnumType)):
                    raise NativeImportError(
                        f"callback {binding.parameter}: non-scalar arguments require a borrow mapping"
                    )
                projected.append(
                    self._types.abi_scalar(parameter) if is_block else self._types.call_type(parameter, parameter=True)
                )
            object_result = is_block and isinstance(
                self._types.unqualified_native(signature.return_type), NativeObjectiveCObject
            )
            if object_result and binding.lifetime != "stored":
                raise NativeImportError("object callback results require a stored Objective-C block")
            if not object_result and not isinstance(
                self._types.unqualified_native(signature.return_type), (NativeBuiltin, NativeEnumType)
            ):
                raise NativeImportError(
                    f"callback {binding.parameter}: non-scalar results require an ownership mapping"
                )
            if is_block:
                projected.append(ast.TypeExpr(base="void", pointer_depth=1))
            result = (
                self._types.objective_c_type(signature.return_type)
                if object_result
                else self._types.abi_scalar(signature.return_type)
                if is_block
                else self._types.call_type(signature.return_type)
            )
            unregister = None
            if binding.lifetime == "one-shot":
                native_result = self._types.unqualified_native(declaration.signature.return_type)
                if is_block and declaration.parameter_semantics[index].no_escape:
                    raise NativeImportError("one-shot requires an escaping Objective-C block")
                if result.base != "void":
                    raise NativeImportError(
                        "one-shot currently requires void native and callback results"
                        if is_block
                        else "one-shot currently requires void callback results"
                    )
                if is_block:
                    if not isinstance(native_result, NativeBuiltin) or native_result.name != "void":
                        raise NativeImportError("one-shot currently requires void native and callback results")
                else:
                    self._require_completion_value(declaration.signature.return_type)
            unregister_arguments = ()
            if stored_c:
                unregister, unregister_arguments = self._stored_c_unregister(
                    declaration, binding, index, registration_contexts, names
                )
            elif binding.lifetime == "stored":
                unregister = self._state.callback_exports.get(binding.unregister)
                if not is_block or declaration.parameter_semantics[index].no_escape:
                    raise NativeImportError("stored callback requires an escaping Objective-C block")
                if (
                    not isinstance(unregister, NativeObjectiveCMethod)
                    or len(unregister.signature.parameters) > 1
                    or unregister.signature.variadic
                ):
                    raise NativeImportError(
                        "stored callback unregister requires a method with at most one token argument"
                    )
                cancellation_result = self._types.unqualified_native(unregister.signature.return_type)
                if (
                    not isinstance(cancellation_result, NativeBuiltin)
                    or cancellation_result.name != "void"
                    or unregister.consumes_self
                    or any(
                        parameter.cf_consumed or parameter.ns_consumed for parameter in unregister.parameter_semantics
                    )
                ):
                    raise NativeImportError("stored callback unregister requires a non-consuming void result")
                token = self._types.unqualified_native(declaration.signature.return_type)
                token_name = declaration.receiver if declaration.related_result else getattr(token, "name", "")
                if not isinstance(token, NativeObjectiveCObject):
                    raise NativeImportError("stored callback requires a native object cancellation token")
                if unregister.signature.parameters:
                    self._types.objective_c_type(unregister.signature.parameters[0], parameter=True)
                    argument = self._types.unqualified_native(unregister.signature.parameters[0])
                    if (
                        declaration.class_method != unregister.class_method
                        or declaration.receiver != unregister.receiver
                        or not isinstance(argument, NativeObjectiveCObject)
                        or argument.class_object
                        or argument.protocols
                        or argument.type_arguments
                        or argument.name not in {token_name, "id", ""}
                    ):
                        raise NativeImportError(
                            "stored callback unregister must accept the token on its registration receiver"
                        )
                elif unregister.class_method or not declaration.class_method or token_name != unregister.receiver:
                    raise NativeImportError("stored callback requires a factory returning its unregister receiver")
            if binding.executor == "main" and (not is_block or binding.lifetime != "stored"):
                raise NativeImportError(
                    f"callback {binding.parameter}: executor main requires a stored Objective-C block"
                )
            method = ast.MethodSig(
                name="invoke",
                return_type=result,
                params=[
                    ast.Param(type=parameter, name=f"argument{position}")
                    for position, parameter in enumerate(
                        parameter for index, parameter in enumerate(projected) if index not in callback_context_indices
                    )
                ],
            )
            self._types.add(
                binding.interface,
                ast.InterfaceDecl(name=binding.interface, methods=[method]),
                (
                    "callback-interface",
                    self._types.type_identity(signature.return_type),
                    tuple(
                        self._types.type_identity(parameter)
                        for position, parameter in enumerate(signature.parameters)
                        if position not in callback_context_indices
                    ),
                ),
            )
            projections.append(
                NativeCallbackProjection(
                    binding.interface,
                    index,
                    context_index,
                    callback_context_index,
                    tuple(projected),
                    result,
                    tuple(self._types.block_type_spelling(parameter) for parameter in signature.parameters)
                    if is_block
                    else (),
                    self._types.block_type_spelling(signature.return_type) if is_block else "",
                    unregister,
                    binding.activation_failure,
                    one_shot=binding.lifetime == "one-shot",
                    owned_arguments=binding.owned_arguments,
                    field=binding.field,
                    record=record_name,
                    context_fields=binding.contexts if binding.field else (),
                    callback_context_indices=callback_context_indices,
                    string_arguments=tuple(string_arguments),
                    registration_contexts=registration_contexts,
                    context_spelling=context_spelling if stored_c else "",
                    registration_status=binding.registration_status,
                    unregister_status=binding.unregister_status,
                    unregister_arguments=unregister_arguments,
                    registration_result=self._types.call_type(declaration.signature.return_type) if stored_c else None,
                    unregister_result=self._types.call_type(unregister.signature.return_type) if stored_c else None,
                    main_executor=binding.executor == "main",
                )
            )
        occupied = [
            index
            for projection in projections
            for index in (
                projection.parameter_index,
                *(
                    getattr(projection, "registration_contexts", ())
                    or ((projection.context_index,) if projection.context_index >= 0 else ())
                ),
            )
            if index >= 0
        ]
        if len(set(occupied)) != len(occupied):
            raise NativeImportError(
                f"{declaration.name}: callback and context parameters must be distinct and unshared"
            )
        return tuple(projections)

    def _pointer_width_integer(self, native):
        """An unqualified, non-enum integer of the target's pointer width (uintptr_t, DWORD_PTR)."""
        if native.qualifiers.is_const or native.qualifiers.is_volatile:
            return False
        scalar = self._types.unqualified_native(native)
        return (
            isinstance(scalar, NativeBuiltin)
            and scalar.name not in {"bool", "_Bool", "char", "signed char", "unsigned char", "float", "double"}
            and scalar.signedness in {"signed", "unsigned"}
            and scalar.bits == self._state.pointer_bits
        )

    def _opaque_handle(self, native):
        """A pointer to an SDK record reached only through pointers (HWND, ALooper*)."""
        pointer = self._types.unqualified_native(native)
        record = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return isinstance(record, NativeRecordType) and (record.opaque or not record.complete)

    def _stored_c_unregister(self, declaration, binding, index, registration_contexts, names):
        """Check a stored C registration's unregister call and how each argument is supplied.

        Each unregister parameter repeats the registration parameter of the
        same name and type: the callback becomes the same generated function,
        a context slot the same context, and any other parameter a value the
        registration captures (`captured-handles`).
        """
        if declaration.parameter_semantics[index].no_escape:
            raise NativeImportError("a stored C registration requires an escaping callback parameter")
        unregister = self._state.callback_exports.get(binding.unregister)
        if not isinstance(unregister, NativeFunction) or unregister.signature.variadic:
            raise NativeImportError("stored C registration unregister requires a selected C function")
        self._types.require_qualified_convention(unregister.signature)
        for function, status, what in (
            (declaration, binding.registration_status, "registration-status"),
            (unregister, binding.unregister_status, "unregister-status"),
        ):
            result = self._types.unqualified_native(function.signature.return_type)
            void = isinstance(result, NativeBuiltin) and result.name == "void"
            integral = (
                isinstance(result, (NativeBuiltin, NativeEnumType))
                and not void
                and (isinstance(result, NativeEnumType) or result.signedness in {"signed", "unsigned"})
            )
            if (void and status) or (integral and not status) or not (void or integral):
                raise NativeImportError(
                    f"{function.name}: {what} must describe an integral result, or be omitted for void"
                )
            if function.returned_ownership != "unspecified" or any(
                parameter.cf_consumed or parameter.ns_consumed for parameter in function.parameter_semantics
            ):
                raise NativeImportError(f"{function.name}: stored C registrations require non-consuming functions")
        unregister_names = self._types.parameter_names(unregister.parameter_semantics)
        arguments = []
        captured = set()
        for position, name in enumerate(unregister_names):
            if name not in names:
                raise NativeImportError(f"unregister parameter {name} must repeat a registration parameter")
            source = names.index(name)
            if self._types.type_identity(unregister.signature.parameters[position]) != self._types.type_identity(
                declaration.signature.parameters[source]
            ):
                raise NativeImportError(f"unregister parameter {name} must have its registration parameter's type")
            if source == index:
                arguments.append(("callback",))
            elif source in registration_contexts:
                arguments.append(("context",))
            else:
                if name not in binding.captured_handles:
                    raise NativeImportError(f"unregister parameter {name} must be listed in captured-handles")
                native = declaration.signature.parameters[source]
                scalar = self._types.unqualified_native(native)
                if not self._opaque_handle(native) and not isinstance(scalar, (NativeBuiltin, NativeEnumType)):
                    raise NativeImportError(f"captured-handles.{name} must be a scalar or an opaque handle")
                captured.add(name)
                arguments.append(("captured", source))
        if set(binding.captured_handles) != captured:
            raise NativeImportError("captured-handles must name registration parameters the unregister call takes")
        return unregister, tuple(arguments)

    def _project_action(self, declaration, binding, index):
        getter = self._state.callback_exports.get(binding.slot_getter)
        setter = self._state.callback_exports.get(binding.action_setter)
        action_getter = self._state.callback_exports.get(binding.action_getter)
        operations = ((declaration, 1), (getter, 0), (setter, 1), (action_getter, 0))
        if (
            index != 0
            or any(
                not isinstance(operation, NativeObjectiveCMethod)
                or operation.class_method
                or operation.protocol_owner
                or operation.optional
                or operation.receiver != declaration.receiver
                or operation.signature.variadic
                or len(operation.signature.parameters) != arity
                or operation.consumes_self
                or operation.returns_inner_pointer
                or operation.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in operation.parameter_semantics)
                for operation, arity in operations
            )
            or len({operation.name for operation, _ in operations}) != 4
        ):
            raise NativeImportError("action binding requires distinct non-consuming instance target/action accessors")
        if any(
            self._types.abi_scalar(operation.signature.return_type).base != "void"
            for operation in (declaration, setter)
        ):
            raise NativeImportError("action setters must return void")
        for native in (declaration.signature.parameters[0], getter.signature.return_type):
            value = self._types.unqualified_native(native)
            if (
                not isinstance(value, NativeObjectiveCObject)
                or value.name not in {"", "id"}
                or value.protocols
                or value.class_object
                or value.type_arguments
                or self._types.call_nullability(native) != "nullable"
            ):
                raise NativeImportError("action target requires nullable id setter and getter")
            self._types.objective_c_type(native, cancellation_token=True)
        for native in (setter.signature.parameters[0], action_getter.signature.return_type):
            value = self._types.unqualified_native(native)
            if (
                not isinstance(value, NativePointer)
                or not isinstance(value.pointee, NativeBuiltin)
                or value.pointee.name != "SEL"
                or self._types.call_nullability(native) != "nullable"
            ):
                raise NativeImportError("action selector requires nullable SEL setter and getter")
        result = ast.TypeExpr(base="void")
        self._types.add(
            binding.interface,
            ast.InterfaceDecl(
                name=binding.interface, methods=[ast.MethodSig(name="invoke", return_type=result, params=[])]
            ),
            ("action-interface",),
        )
        invocation = NativeCallbackProjection(
            binding.interface, index, -1, 0, (ast.TypeExpr(base="void", pointer_depth=1),), result, native_return="void"
        )
        return NativeActionProjection(
            binding.interface,
            index,
            declaration,
            binding.activation_failure,
            getter,
            setter,
            action_getter,
            (invocation,),
        )

    def _project_control_action(self, declaration, binding, index):
        unregister = self._state.callback_exports.get(binding.unregister)
        names = [parameter.name for parameter in declaration.parameter_semantics]
        if (
            not isinstance(declaration, NativeObjectiveCMethod)
            or not isinstance(unregister, NativeObjectiveCMethod)
            or any(
                operation.class_method
                or operation.protocol_owner
                or operation.optional
                or operation.signature.variadic
                or operation.consumes_self
                or operation.returns_inner_pointer
                or operation.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in operation.parameter_semantics)
                or self._types.abi_scalar(operation.signature.return_type).base != "void"
                for operation in (declaration, unregister)
            )
            or unregister.receiver != declaration.receiver
            or unregister.name == declaration.name
            or [parameter.name for parameter in unregister.parameter_semantics] != names
        ):
            raise NativeImportError(
                "control action requires void instance add and remove methods with the same parameters"
            )
        if binding.action_parameter not in names or names.index(binding.action_parameter) == index:
            raise NativeImportError("control action-parameter must name the registration's selector parameter")
        action_index = names.index(binding.action_parameter)
        for operation in (declaration, unregister):
            target = self._types.unqualified_native(operation.signature.parameters[index])
            if (
                not isinstance(target, NativeObjectiveCObject)
                or target.name not in {"", "id"}
                or target.protocols
                or target.class_object
                or target.type_arguments
                or self._types.call_nullability(operation.signature.parameters[index]) != "nullable"
            ):
                raise NativeImportError("control action target requires nullable id")
            self._types.objective_c_type(operation.signature.parameters[index], cancellation_token=True)
            action = self._types.unqualified_native(operation.signature.parameters[action_index])
            if (
                not isinstance(action, NativePointer)
                or not isinstance(action.pointee, NativeBuiltin)
                or action.pointee.name != "SEL"
            ):
                raise NativeImportError("control action-parameter requires SEL")
        captured = []
        for position, name in enumerate(names):
            if position in {index, action_index}:
                continue
            if name not in binding.captured_handles:
                raise NativeImportError(f"control action parameter {name} must be listed in captured-handles")
            native = declaration.signature.parameters[position]
            if self._types.type_identity(native) != self._types.type_identity(
                unregister.signature.parameters[position]
            ):
                raise NativeImportError(f"unregister parameter {name} must repeat the registration's type")
            if not isinstance(self._types.unqualified_native(native), (NativeBuiltin, NativeEnumType)):
                raise NativeImportError(f"captured-handles.{name} must be a scalar")
            captured.append(position)
        if set(binding.captured_handles) != {names[position] for position in captured}:
            raise NativeImportError("captured-handles must name registration parameters the unregister call takes")
        result = ast.TypeExpr(base="void")
        self._types.add(
            binding.interface,
            ast.InterfaceDecl(
                name=binding.interface, methods=[ast.MethodSig(name="invoke", return_type=result, params=[])]
            ),
            ("action-interface",),
        )
        invocation = NativeCallbackProjection(
            binding.interface, index, -1, 0, (ast.TypeExpr(base="void", pointer_depth=1),), result, native_return="void"
        )
        return NativeControlActionProjection(
            binding.interface,
            index,
            unregister,
            binding.activation_failure,
            action_index,
            tuple(captured),
            (invocation,),
        )

    def _project_delegate(self, declaration, binding, index):
        getter = self._state.callback_exports.get(binding.slot_getter)
        if (
            not isinstance(declaration, NativeObjectiveCMethod)
            or declaration.class_method
            or index != 0
            or len(declaration.signature.parameters) != 1
            or self._types.abi_scalar(declaration.signature.return_type).base != "void"
            or not isinstance(getter, NativeObjectiveCMethod)
            or getter.class_method
            or getter.optional
            or getter.signature.parameters
            or getter.signature.variadic
            or getter.receiver != declaration.receiver
            or getter.consumes_self
            or getter.returns_inner_pointer
            or getter.returned_ownership != "unspecified"
        ):
            raise NativeImportError("delegate slot requires an instance void setter and matching non-consuming getter")
        argument = self._types.unqualified_native(declaration.signature.parameters[0])
        result = self._types.unqualified_native(getter.signature.return_type)
        if (
            not isinstance(argument, NativeObjectiveCObject)
            or argument.name not in {"", "id"}
            or argument.class_object
            or argument.type_arguments
            or len(argument.protocols) != 1
            or not isinstance(result, NativeObjectiveCObject)
            or (result.name, result.protocols, result.class_object, result.type_arguments)
            != (argument.name, argument.protocols, argument.class_object, argument.type_arguments)
            or not self._types.objective_c_type(
                declaration.signature.parameters[0], cancellation_token=True
            ).is_nullable
            or not self._types.objective_c_type(getter.signature.return_type, cancellation_token=True).is_nullable
        ):
            raise NativeImportError("delegate slot requires matching nullable id<Protocol> setter and getter")
        protocol = argument.protocols[0]
        methods = self.protocol_methods(binding, index, protocol)
        return NativeDelegateProjection(
            binding.interface, index, declaration, binding.activation_failure, getter, protocol, methods
        )

    def _callback_method_name(self, binding, method):
        """Choose the receiver method while retaining the SDK selector separately."""
        name = dict(binding.method_names).get(method.name)
        if name is None:
            return method.selector.split(":", 1)[0]
        if (
            name in self._state.grammar.load().keywords
            or name.startswith("__")
            or (len(name) > 1 and name[0] == "_" and "A" <= name[1] <= "Z")
        ):
            raise NativeImportError(f"callback method-names requires a nonreserved BTRC identifier: {name}")
        return name

    def protocol_methods(self, binding, index, protocol, *, object_results=False, overrides=()):
        """Project the selected protocol methods into the binding's interface.

        Every method must be a non-consuming instance requirement of
        `protocol`; an empty `protocol` takes the first method's protocol.
        Instantiated adapters may also return managed Objective-C objects
        (`object_results`): the receiver's claim is transferred to the SDK.
        A subclass adapter's checked instance `overrides` join the same
        interface after the protocol methods.
        """
        methods = []
        names = set()
        signatures = []
        identities = []
        selected = []
        for symbol in binding.methods:
            method = self._state.callback_exports.get(symbol)
            if not protocol and isinstance(method, NativeObjectiveCMethod) and method.protocol_owner:
                protocol = method.receiver
            if (
                not isinstance(method, NativeObjectiveCMethod)
                or not method.protocol_owner
                or method.receiver != protocol
                or method.class_method
                or method.signature.variadic
                or method.consumes_self
                or method.returns_inner_pointer
                or method.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in method.parameter_semantics)
            ):
                raise NativeImportError(
                    f"delegate method requires a non-consuming instance method of {protocol or 'one protocol'}: {symbol}"
                )
            selected.append(method)
        for method in (*selected, *overrides):
            name = self._callback_method_name(binding, method)
            if name in names:
                raise NativeImportError(f"ambiguous delegate method projection: {name}")
            names.add(name)
            return_type = (
                self._types.objective_c_type(method.signature.return_type)
                if object_results
                and isinstance(self._types.unqualified_native(method.signature.return_type), NativeObjectiveCObject)
                else self._types.abi_scalar(method.signature.return_type)
            )
            parameters = tuple(
                self._types.objective_c_type(parameter, parameter=True) for parameter in method.signature.parameters
            )
            signatures.append(
                ast.MethodSig(
                    name=name,
                    return_type=return_type,
                    params=[
                        ast.Param(type=value, name=f"argument{position}") for position, value in enumerate(parameters)
                    ],
                )
            )
            identities.append((method.name, name, self._types.type_identity(method.signature)))
            methods.append(
                NativeCallbackProjection(
                    binding.interface,
                    index,
                    -1,
                    len(parameters),
                    (*parameters, ast.TypeExpr(base="void", pointer_depth=1)),
                    return_type,
                    tuple(self._types.block_type_spelling(parameter) for parameter in method.signature.parameters),
                    self._types.block_type_spelling(method.signature.return_type),
                    method_name=name,
                    native_method=method,
                )
            )
        self._types.add(
            binding.interface,
            ast.InterfaceDecl(name=binding.interface, methods=signatures),
            ("delegate-interface", tuple(identities)),
        )
        return tuple(methods)

    def _project_instantiated(self, declaration, binding, index):
        """The SDK instantiates a generated adapter class from its name or its class object.

        With scope = "process" the NSString class-name parameter of a C entry
        (UIApplicationMain) names the class. With scope = "instance" the Class
        parameter of a void Objective-C instance method (-[UISceneConfiguration
        setDelegateClass:]) receives it, and BTRC passes I<Interface>Factory,
        a generated interface whose create() supplies each instance's receiver.

        Either form may extend an SDK class (`superclass`, such as a
        UIResponder app delegate). Its instance overrides join the receiver
        interface after the protocol methods; class overrides join the
        factory, so only the instance form takes them.
        """
        argument = self._types.unqualified_native(declaration.signature.parameters[index])
        if binding.scope == "instance":
            result = self._types.unqualified_native(declaration.signature.return_type)
            if (
                not isinstance(declaration, NativeObjectiveCMethod)
                or declaration.class_method
                or len(declaration.signature.parameters) != 1
                or not isinstance(result, NativeBuiltin)
                or result.name != "void"
                or not isinstance(argument, NativeObjectiveCObject)
                or not argument.class_object
                or argument.protocols
                or argument.type_arguments
            ):
                raise NativeImportError(
                    "instance-scoped instantiated adapters require a Class parameter of a void Objective-C instance method"
                )
            instance_overrides, class_overrides = self.superclass_overrides(binding) if binding.superclass else ([], [])
            methods = self.protocol_methods(binding, index, "", object_results=True, overrides=instance_overrides)
            terminal = self.instantiated_terminal(binding, methods)
            factory, class_methods = self.instantiated_factory(binding, class_overrides)
            return NativeInstantiatedProjection(
                binding.interface,
                index,
                methods[0].native_method.receiver,
                binding.scope,
                methods,
                terminal_index=terminal,
                factory=factory,
                superclass=binding.superclass,
                class_methods=class_methods,
            )
        if (
            not isinstance(declaration, NativeFunction)
            or not isinstance(argument, NativeObjectiveCObject)
            or argument.name != "NSString"
            or argument.protocols
            or argument.class_object
            or argument.type_arguments
        ):
            raise NativeImportError("instantiated adapters require an NSString class-name parameter of a C function")
        instance_overrides, class_overrides = self.superclass_overrides(binding) if binding.superclass else ([], [])
        if class_overrides:
            # The process form has no factory to answer a class method.
            raise NativeImportError(
                f"class-method overrides require an instance-scoped adapter: {class_overrides[0].name}"
            )
        methods = self.protocol_methods(binding, index, "", object_results=True, overrides=instance_overrides)
        return NativeInstantiatedProjection(
            binding.interface,
            index,
            methods[0].native_method.receiver,
            binding.scope,
            methods,
            superclass=binding.superclass,
        )

    def _require_completion_value(self, native):
        value = self._types.unqualified_native(native)
        if isinstance(value, (NativeBuiltin, NativeEnumType)):
            return
        if isinstance(value, NativeRecordType) and value.complete and not value.opaque:
            layout = self._state.layouts[value.identity]
            if layout.record_kind == "struct" and layout.fields:
                for field in layout.fields:
                    self._require_completion_value(field.field_type)
                return
        raise NativeImportError("C one-shot native result requires a pointer-free scalar or record value")

    def superclass_overrides(self, binding):
        """The checked instance and class overrides of an adapter that extends `binding.superclass`.

        The superclass needs a complete interface. Each override is a
        method selected on the superclass (including inherited methods and
        adopted protocol requirements) outside the init, alloc, new, copy and
        dealloc families, non-variadic and non-consuming. A class override
        returns Class and takes no parameters; an override the SDK marks
        NS_REQUIRES_SUPER returns void.
        """
        superclass = binding.superclass
        interface = self._state.interfaces.get(superclass)
        if interface is None or not interface.complete:
            raise NativeImportError(f"subclass adapters require a complete superclass interface: {superclass}")
        instance_overrides = []
        class_overrides = []
        for symbol in binding.overrides:
            method = self._state.callback_exports.get(symbol)
            # Clang resolves the selected class receiver through its superclass,
            # categories and adopted protocols; the declaration keeps its owner.
            if not isinstance(method, NativeObjectiveCMethod) or method.receiver != superclass:
                raise NativeImportError(f"overrides require a method of the superclass {superclass}: {symbol}")
            if method.method_family != "none":
                raise NativeImportError(
                    f"overrides cannot name an initializer, allocator, copy or dealloc method: {symbol}"
                )
            if (
                method.signature.variadic
                or method.consumes_self
                or method.returns_inner_pointer
                or method.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in method.parameter_semantics)
            ):
                raise NativeImportError(f"overrides require a non-consuming, non-variadic method: {symbol}")
            result = self._types.unqualified_native(method.signature.return_type)
            if method.class_method:
                if (
                    method.signature.parameters
                    or not isinstance(result, NativeObjectiveCObject)
                    or not result.class_object
                    or result.protocols
                ):
                    raise NativeImportError(
                        f"class-method overrides require a Class result and no parameters: {symbol}"
                    )
                class_overrides.append(method)
            elif not (isinstance(result, NativeBuiltin) and result.name == "void") and method.requires_super:
                raise NativeImportError(f"overrides that require super must return void: {symbol}")
            else:
                instance_overrides.append(method)
            if method.class_method and method.requires_super:
                raise NativeImportError(f"overrides that require super must return void: {symbol}")
        return instance_overrides, class_overrides

    def instantiated_factory(self, binding, class_overrides):
        """I<Interface>Factory: create() and one class-name method per class override.

        A class override returns the runtime name of the Objective-C class it
        answers; the factory is the class's receiver.
        """
        factory = binding.interface + "Factory"
        names = {"create"}
        signatures = [ast.MethodSig(name="create", return_type=ast.TypeExpr(base=binding.interface), params=[])]
        identities = []
        class_methods = []
        for method in class_overrides:
            name = self._callback_method_name(binding, method)
            if name in names:
                raise NativeImportError(f"ambiguous delegate method projection: {name}")
            names.add(name)
            text = ast.TypeExpr(base="string")
            signatures.append(ast.MethodSig(name=name, return_type=text, params=[]))
            identities.append((method.name, name))
            class_methods.append(
                NativeCallbackProjection(
                    factory,
                    0,
                    -1,
                    0,
                    (ast.TypeExpr(base="void", pointer_depth=1),),
                    text,
                    (),
                    "Class",
                    method_name=name,
                    native_method=method,
                )
            )
        self._types.add(
            factory,
            ast.InterfaceDecl(name=factory, methods=signatures),
            ("instantiated-factory", binding.interface, tuple(identities)),
        )
        return factory, tuple(class_methods)

    def instantiated_terminal(self, binding, methods):
        """The position of `binding.terminal` among the projected instance methods, or -1 without one."""
        if not binding.terminal:
            return -1
        terminal_method = self._state.callback_exports.get(binding.terminal)
        terminal = next(
            (position for position, method in enumerate(methods) if method.native_method == terminal_method), -1
        )
        if terminal < 0:
            raise NativeImportError(f"terminal must name an instance method: {binding.terminal}")
        return terminal
