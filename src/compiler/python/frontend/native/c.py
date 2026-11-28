"""C declaration import owner."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ...abi.native_generated import (
    NativeAlias,
    NativeArrayType,
    NativeBuiltin,
    NativeConstant,
    NativeEnumType,
    NativeFunction,
    NativeFunctionType,
    NativeGlobal,
    NativeObjectiveCMethod,
    NativeObjectiveCObject,
    NativePointer,
    NativePointerConstant,
    NativeQualifiedType,
    NativeQualifiers,
    NativeRecordDeclaration,
    NativeRecordType,
    NativeStringConstant,
    NativeTypedef,
)
from ...syntax.ast import generated as ast
from .models import (
    NativeCallbackProjection,
    NativeCallbackTableMethod,
    NativeCallbackTableProjection,
    NativeCallContract,
    NativeCopiedInput,
    NativeCopiedResult,
    NativeDispatchMethod,
    NativeGeneratedSource,
    NativeHeaderSource,
    NativeImportError,
    NativeInitializer,
    NativeOutputOffset,
    NativeOwnedOutput,
    NativeRealtimeOperation,
    NativeRealtimeRegistration,
    NativeRecordInput,
    NativeRecordInputField,
    NativeRecordOutput,
    NativeRecordPath,
    NativeRecordSnapshot,
    NativeSizedResourceOutput,
    NativeStringViewProjection,
)

if TYPE_CHECKING:
    from .callbacks import NativeCallbackImporter
    from .com import ComNativeImporter
    from .objc import ObjcNativeImporter
    from .state import NativeBindingState
    from .types import NativeTypeImporter


class CNativeImporter:
    """Import C declarations: functions, globals, constants, records, resources and tables.

    A selected declaration is dispatched here, so this owner sits above the
    COM and Objective-C owners it hands their declarations to.
    """

    def __init__(
        self,
        state: NativeBindingState,
        types: NativeTypeImporter,
        callbacks: NativeCallbackImporter,
        com: ComNativeImporter,
        objc: ObjcNativeImporter,
    ) -> None:
        self._state = state
        self._types = types
        self._callback_importer = callbacks
        self._com = com
        self._objc = objc

    def prepare_record_fields(self, binding):
        self._state.record_private_fields = {}
        for name in binding.owned_records:
            declaration = self._state.callback_exports.get(name)
            native = (
                declaration.underlying
                if isinstance(declaration, NativeTypedef)
                else declaration.record_type
                if isinstance(declaration, NativeRecordDeclaration)
                else None
            )
            record = self._types.unqualified_native(native) if native is not None else None
            if not isinstance(record, NativeRecordType) or record.identity not in self._state.layouts:
                continue
            for field in self._state.layouts[record.identity].fields:
                resource = self._types.resource_name(field.field_type)
                if not resource:
                    continue
                if (
                    field.field_type.qualifiers.is_const
                    or self._types.unqualified_native(field.field_type).qualifiers.is_const
                ):
                    raise NativeImportError("owning resource fields require assignable storage")
                projected = NativeRecordInputField(
                    field.name, self._types.resource_call_type(field.field_type), resource_type=resource
                )
                self._state.record_resource_fields[(binding.module, record.identity, field.name)] = projected
                self._state.record_private_fields.setdefault(record.identity, set()).add(field.name)
        for callback in binding.callbacks:
            if not callback.field:
                continue
            if callback.realtime is not None:
                selected = self._state.callback_exports.get(callback.realtime.record)
                record = (
                    self._types.unqualified_native(selected.underlying) if isinstance(selected, NativeTypedef) else None
                )
                if not isinstance(record, NativeRecordType) or record.identity not in self._state.layouts:
                    raise NativeImportError("realtime callback record requires a complete selected SDK struct typedef")
                self._state.record_private_fields.setdefault(record.identity, set()).update(
                    (callback.field, *callback.contexts)
                )
                continue
            function, parameter = callback.parameter.rsplit(".", 1)
            declaration = self._state.callback_exports.get(function)
            if not isinstance(declaration, NativeFunction):
                raise NativeImportError("callback field requires a selected native function")
            for index, semantics in enumerate(declaration.parameter_semantics):
                if semantics.name != parameter:
                    continue
                record = self._types.unqualified_native(declaration.signature.parameters[index])
                if isinstance(record, NativeRecordType):
                    self._state.record_private_fields.setdefault(record.identity, set()).update(
                        (callback.field, *callback.contexts)
                    )
        for declaration in self._state.callback_exports.values():
            if not isinstance(declaration, NativeFunction):
                continue
            if self._record_contains_resources(declaration.signature.return_type):
                raise NativeImportError("resource-bearing record results require a checked output ownership mapping")
            for native, parameter in zip(
                declaration.signature.parameters, declaration.parameter_semantics, strict=True
            ):
                if self._record_contains_resources(native) and f"{declaration.name}.{parameter.name}" not in (
                    *binding.record_inputs,
                    *binding.record_outputs,
                    *dict(binding.owned_outputs),
                ):
                    raise NativeImportError("resource-bearing record parameters require record-inputs")

    def _record_contains_resources(self, native, active=()):
        if self._types.resource_name(native):
            return False
        native = self._types.unqualified_native(native)
        while isinstance(native, (NativePointer, NativeArrayType)):
            native = self._types.unqualified_native(
                native.pointee if isinstance(native, NativePointer) else native.element
            )
        if (
            not isinstance(native, NativeRecordType)
            or native.identity in active
            or native.identity not in self._state.layouts
        ):
            return False
        return any(
            self._types.resource_name(field.field_type)
            or self._record_contains_resources(field.field_type, (*active, native.identity))
            for field in self._state.layouts[native.identity].fields
        )

    def prepare_string_views(self, binding):
        self._state.string_views = {}
        self._state.used_string_views = set()
        for view in binding.string_views:
            declaration = self._state.callback_exports.get(view.name)
            native = (
                declaration.underlying
                if isinstance(declaration, NativeTypedef)
                else declaration.record_type
                if isinstance(declaration, NativeRecordDeclaration)
                else None
            )
            if native is None:
                raise NativeImportError("string-views requires a complete selected struct")
            record = self._types.unqualified_native(native)
            layout = self._state.layouts.get(record.identity) if isinstance(record, NativeRecordType) else None
            if layout is None or layout.record_kind != "struct" or len(layout.fields) != 2:
                raise NativeImportError("string-views requires a complete two-field struct")
            fields = {field.name: field.field_type for field in layout.fields}
            if set(fields) != {view.data, view.length} or any(
                field.is_anonymous or field.is_bitfield for field in layout.fields
            ):
                raise NativeImportError("string-view data/length must name its two ordinary fields")
            data = self._types.unqualified_native(fields[view.data])
            element = self._types.unqualified_native(data.pointee) if isinstance(data, NativePointer) else None
            length = self._types.unqualified_native(fields[view.length])
            if not isinstance(element, NativeBuiltin) or element.name != "char":
                raise NativeImportError("string-view data requires a char pointer")
            if (
                not isinstance(length, NativeBuiltin)
                or length.signedness != "unsigned"
                or length.name
                not in {"unsigned char", "unsigned short", "unsigned int", "unsigned long", "unsigned long long"}
            ):
                raise NativeImportError("string-view length requires an unsigned integer byte count")
            for field in fields.values():
                while True:
                    if field.qualifiers.is_volatile or field.qualifiers.is_restrict:
                        raise NativeImportError("string-view fields cannot be volatile or restrict-qualified")
                    if isinstance(field, (NativeAlias, NativeQualifiedType)):
                        field = field.underlying
                    elif isinstance(field, NativePointer):
                        field = field.pointee
                    else:
                        break
            spelling = f"struct {record.tag_name}" if record.tag_name else view.name
            projection = NativeStringViewProjection(
                spelling, view.data, view.length, length.name, view.null_length == "zero-or-max"
            )
            previous = self._state.string_views.get(record.identity)
            if previous and previous != projection:
                raise NativeImportError("conflicting string-view mappings for the same native record")
            self._state.string_views[record.identity] = projection

    def project_realtime_callbacks(self, binding):
        for selected in binding.callbacks:
            shape = selected.realtime
            if shape is None:
                continue
            function, parameter = selected.parameter.split(".", 1)
            native = self._state.callback_exports.get(function)
            if (
                not isinstance(native, NativeFunction)
                or native.signature.variadic
                or not self._types.realtime_scalar(native.signature.return_type)
            ):
                raise NativeImportError("realtime registration requires a selected fixed-arity status function")
            names = self._types.parameter_names(native.parameter_semantics)
            if (
                any(names.count(name) != 1 for name in (parameter, shape.owner, shape.size))
                or len({parameter, shape.owner, shape.size}) != 3
            ):
                raise NativeImportError("realtime registration requires distinct callback, owner and size parameters")
            index, owner_index, size_index = names.index(parameter), names.index(shape.owner), names.index(shape.size)
            storage = self._types.unqualified_native(native.signature.parameters[index])
            pointee = self._types.unqualified_native(storage.pointee) if isinstance(storage, NativePointer) else None
            size = self._types.unqualified_native(native.signature.parameters[size_index])
            resource = self._types.resource_name(native.signature.parameters[owner_index])
            if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or not pointee.qualifiers.is_const:
                raise NativeImportError("realtime callback record requires const void* SDK input storage")
            if (
                not isinstance(size, NativeBuiltin)
                or size.signedness != "unsigned"
                or not self._types.realtime_scalar(size)
            ):
                raise NativeImportError("realtime callback record requires an unsigned SDK size parameter")
            if not resource or self._state.resources[resource].ownership != "unique":
                raise NativeImportError("realtime callback owner requires a declared unique resource")
            if len(selected.contexts) != 1 or len(selected.context_indices) != 1:
                raise NativeImportError("realtime callback requires one compiler-owned context slot")
            record = self._types.unqualified_native(self._state.callback_exports[shape.record].underlying)
            fields = {field.name: field.field_type for field in self._state.layouts[record.identity].fields}
            if (
                len(fields) != 2
                or selected.field not in fields
                or selected.contexts[0] not in fields
                or selected.field == selected.contexts[0]
            ):
                raise NativeImportError("realtime callback field/context must identify distinct SDK fields")
            callback_pointer = self._types.unqualified_native(fields[selected.field])
            signature = (
                self._types.unqualified_native(callback_pointer.pointee)
                if isinstance(callback_pointer, NativePointer)
                else None
            )
            context = self._types.unqualified_native(fields[selected.contexts[0]])
            context_type = (
                self._types.unqualified_native(context.pointee) if isinstance(context, NativePointer) else None
            )
            if (
                not isinstance(signature, NativeFunctionType)
                or signature.variadic
                or not self._types.realtime_scalar(signature.return_type)
            ):
                raise NativeImportError("realtime callback requires a fixed-arity scalar-result function pointer")
            context_index = selected.context_indices[0]
            if (
                context_index >= len(signature.parameters)
                or not isinstance(context_type, NativeBuiltin)
                or context_type.name != "void"
                or context_type.qualifiers.is_const
            ):
                raise NativeImportError("realtime callback context requires unqualified void* SDK storage")
            callback_context = self._types.unqualified_native(signature.parameters[context_index])
            callback_pointee = (
                self._types.unqualified_native(callback_context.pointee)
                if isinstance(callback_context, NativePointer)
                else None
            )
            if (
                not isinstance(callback_pointee, NativeBuiltin)
                or callback_pointee.name != "void"
                or callback_pointee.qualifiers.is_const
            ):
                raise NativeImportError("realtime callback context-index must identify an unqualified void* argument")
            operations = []
            for method, key in shape.operations:
                operation_name, owner_name = key.split(".", 1)
                operation = self._state.callback_exports.get(operation_name)
                if (
                    not isinstance(operation, NativeFunction)
                    or operation.signature.variadic
                    or operation_name not in self._state.realtime
                ):
                    raise NativeImportError(
                        "callback operation requires an explicitly realtime-safe fixed-arity SDK function"
                    )
                operation_names = self._types.parameter_names(operation.parameter_semantics)
                if operation_names.count(owner_name) != 1:
                    raise NativeImportError("callback operation owner names an unknown SDK parameter")
                position = operation_names.index(owner_name)
                if (
                    self._types.resource_name(operation.signature.parameters[position]) != resource
                    or key not in self._state.resource_borrows
                    or not self._types.resource_pointer_accepts(
                        operation.signature.parameters[position], self._state.resource_types[resource]
                    )
                ):
                    raise NativeImportError(
                        "callback operation requires a borrowed parameter of its registration owner"
                    )
                if not self._types.realtime_scalar(operation.signature.return_type) or any(
                    item.cf_consumed or item.ns_consumed for item in operation.parameter_semantics
                ):
                    raise NativeImportError("callback operations require non-consuming scalar-result calls")
                parameters = tuple(
                    ast.Param(type=self._types.realtime_parameter(value), name=operation_names[slot])
                    for slot, value in enumerate(operation.signature.parameters)
                    if slot != position
                )
                operations.append(
                    NativeRealtimeOperation(
                        method,
                        operation_name,
                        position,
                        parameters,
                        self._types.call_type(operation.signature.return_type),
                    )
                )
                self._state.resource_borrows.remove(key)
                self._state.realtime.remove(operation_name)
            unregister = self._state.callback_exports.get(selected.unregister)
            if (
                not isinstance(unregister, NativeFunction)
                or unregister.signature.variadic
                or len(unregister.signature.parameters) != 1
                or not self._types.realtime_scalar(unregister.signature.return_type)
            ):
                raise NativeImportError("realtime unregister requires one borrowed owner and a scalar status")
            unregister_key = f"{unregister.name}.{self._types.parameter_names(unregister.parameter_semantics)[0]}"
            if (
                self._types.resource_name(unregister.signature.parameters[0]) != resource
                or unregister_key not in self._state.resource_borrows
                or not self._types.resource_pointer_accepts(
                    unregister.signature.parameters[0], self._state.resource_types[resource]
                )
                or any(item.cf_consumed or item.ns_consumed for item in unregister.parameter_semantics)
            ):
                raise NativeImportError("realtime unregister must borrow its registration owner without consumption")
            self._state.resource_borrows.remove(unregister_key)
            arguments = tuple(
                self._types.realtime_parameter(value)
                if slot != context_index
                else ast.TypeExpr(base="void", pointer_depth=1)
                for slot, value in enumerate(signature.parameters)
            )
            result = self._types.call_type(signature.return_type)
            invocation = NativeRealtimeRegistration(
                shape.name,
                shape.invocation,
                resource,
                function,
                owner_index,
                size_index,
                tuple(self._types.realtime_native_spelling(value) for value in native.signature.parameters),
                tuple(operations),
                self._types.call_type(native.signature.return_type),
            )
            projection = NativeCallbackProjection(
                selected.interface,
                index,
                -1,
                context_index,
                arguments,
                result,
                unregister=unregister,
                activation_failure=selected.activation_failure,
                field=selected.field,
                record=shape.record,
                context_fields=selected.contexts,
                callback_context_indices=selected.context_indices,
                unregister_result=self._types.call_type(unregister.signature.return_type),
                realtime=invocation,
            )
            payload = [
                ast.Param(type=value, name=f"argument{slot}")
                for slot, value in enumerate(arguments)
                if slot != context_index
            ]
            self._types.add(
                selected.interface,
                ast.InterfaceDecl(
                    name=selected.interface,
                    methods=[
                        ast.MethodSig(
                            name="invoke",
                            return_type=result,
                            params=[ast.Param(type=ast.TypeExpr(base=shape.invocation), name="invocation"), *payload],
                        )
                    ],
                ),
                ("realtime-callback", selected, self._types.type_identity(signature)),
            )
            origin = NativeHeaderSource(
                str(self._state.origin), self._state.origin.header, language="", invocation=shape.invocation
            )
            members = [
                ast.FieldDecl(access="private", name="_context", type=ast.TypeExpr(base="void", pointer_depth=1))
            ]
            for operation in operations:
                method = ast.MethodDecl(
                    access="public",
                    name=operation.name,
                    return_type=operation.return_type,
                    params=list(operation.parameters),
                )
                method.source_file = NativeHeaderSource(
                    str(self._state.origin),
                    self._state.origin.header,
                    language="",
                    call_contract=NativeCallContract(realtime_safe=True),
                )
                origin.methods[operation.name] = method.source_file.call_contract
                members.append(method)
            self._state.input_classes.append(
                ast.ClassDecl(name=shape.invocation, is_abstract=True, members=members, source_file=origin)
            )
            visible = [slot for slot in range(len(names)) if slot not in {index, size_index}]
            parameters = [
                ast.Param(
                    type=self._types.resource_call_type(native.signature.parameters[slot])
                    if slot == owner_index
                    else self._types.call_type(native.signature.parameters[slot], parameter=True),
                    name=names[slot],
                )
                for slot in visible
            ]
            fallback = ast.TypeExpr(
                base="__realtime_fn_ptr", generic_args=[result, *[parameter.type for parameter in payload]]
            )
            occupied = set(names)
            for name, value in (
                ("receiver", ast.TypeExpr(base=selected.interface)),
                ("denied", fallback),
                ("scope", ast.TypeExpr(base="CallbackScope")),
            ):
                while name in occupied:
                    name += "_"
                occupied.add(name)
                parameters.append(ast.Param(type=value, name=name))
            alias = ast.FunctionDecl(name=shape.name, return_type=ast.TypeExpr(base="CallbackState"), params=parameters)
            self._types.add(
                shape.name,
                alias,
                ("realtime-registration", selected),
                call_contract=NativeCallContract(callbacks=(projection,)),
            )
            self._state.callbacks.pop(selected.parameter)

    def _table_function_type(self, field_type, what):
        pointer = self._types.unqualified_native(field_type)
        signature = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if not isinstance(signature, NativeFunctionType) or signature.variadic:
            raise NativeImportError(f"callback table {what} requires a fixed-arity function pointer field")
        return signature

    def _table_context_argument(self, native, what):
        pointer = self._types.unqualified_native(native)
        pointee = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or pointee.qualifiers.is_const:
            raise NativeImportError(f"callback table {what} requires an unqualified void* context")

    def _table_record_pointer(self, native, identity, what):
        pointer = self._types.unqualified_native(native)
        pointee = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if (
            not isinstance(pointee, NativeRecordType)
            or pointee.identity != identity
            or self._types.native_is_const(pointer.pointee)
        ):
            raise NativeImportError(f"callback table {what} requires a mutable pointer to the table record")

    def _table_text_pointer(self, native, what):
        pointer = self._types.unqualified_native(native)
        pointee = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if (
            not isinstance(pointee, NativeBuiltin)
            or pointee.name != "char"
            or not self._types.native_is_const(pointer.pointee)
        ):
            raise NativeImportError(f"callback table {what} requires const char* text")

    def project_callback_tables(self, binding):
        for resource in binding.resources:
            table = resource.table
            if table is None:
                continue
            pointer = self._state.resource_types[resource.name]
            record = self._types.unqualified_native(pointer.pointee)
            layout = self._state.layouts.get(record.identity) if isinstance(record, NativeRecordType) else None
            if resource.ownership != "unique" or resource.storage or layout is None or layout.record_kind != "struct":
                raise NativeImportError("callback table requires a unique pointer resource over a complete SDK struct")
            if any(field.is_anonymous or field.is_bitfield for field in layout.fields):
                raise NativeImportError("callback table fields must be ordinary named SDK fields")
            fields = {field.name: field.field_type for field in layout.fields}
            mapped = [table.context, *(field for _, field in table.methods)]
            mapped.extend(field for field in (table.label, table.reopen, table.release) if field)
            if set(mapped) != set(fields) or len(mapped) != len(fields):
                raise NativeImportError("callback table must map every SDK field exactly once")
            for name in mapped:
                storage = fields[name]
                while True:
                    if storage.qualifiers.is_const or storage.qualifiers.is_volatile or storage.qualifiers.is_restrict:
                        raise NativeImportError("callback table fields require assignable unqualified storage")
                    if not isinstance(storage, (NativeAlias, NativeQualifiedType)):
                        break
                    storage = storage.underlying
            self._table_context_argument(fields[table.context], "context field")
            methods = []
            for method, field in table.methods:
                signature = self._table_function_type(fields[field], f"method {method}")
                if table.context_index >= len(signature.parameters):
                    raise NativeImportError("callback table context-index is outside a method signature")
                self._table_context_argument(signature.parameters[table.context_index], f"method {method}")
                result = self._types.unqualified_native(signature.return_type)
                if not (
                    isinstance(result, NativeBuiltin) and result.name == "void"
                ) and not self._types.realtime_scalar(signature.return_type):
                    raise NativeImportError("callback table methods require scalar or void results")
                parameters = []
                for slot, value in enumerate(signature.parameters):
                    if slot == table.context_index:
                        continue
                    try:
                        parameters.append(self._types.realtime_parameter(value))
                    except NativeImportError as error:
                        raise NativeImportError(
                            "callback table method arguments require SDK scalar or POD data-pointer types"
                        ) from error
                methods.append(
                    NativeCallbackTableMethod(
                        method,
                        field,
                        tuple(parameters),
                        self._types.call_type(signature.return_type),
                        tuple(self._types.realtime_native_spelling(value) for value in signature.parameters),
                        self._types.realtime_native_spelling(signature.return_type),
                    )
                )
            if table.label:
                signature = self._table_function_type(fields[table.label], "label")
                if len(signature.parameters) != 1:
                    raise NativeImportError("callback table label requires exactly the context argument")
                self._table_context_argument(signature.parameters[0], "label")
                self._table_text_pointer(signature.return_type, "label result")
            if table.reopen:
                signature = self._table_function_type(fields[table.reopen], "reopen")
                if len(signature.parameters) != 2:
                    raise NativeImportError("callback table reopen requires context and name arguments")
                self._table_context_argument(signature.parameters[0], "reopen")
                self._table_text_pointer(signature.parameters[1], "reopen name")
                self._table_record_pointer(signature.return_type, record.identity, "reopen result")
            if table.release:
                signature = self._table_function_type(fields[table.release], "release")
                result = self._types.unqualified_native(signature.return_type)
                if len(signature.parameters) != 1 or not isinstance(result, NativeBuiltin) or result.name != "void":
                    raise NativeImportError("callback table release requires one table argument and void result")
                self._table_record_pointer(signature.parameters[0], record.identity, "release")
            interface_methods = [
                ast.MethodSig(
                    name=method.name,
                    return_type=method.return_type,
                    params=[
                        ast.Param(type=value, name=f"argument{slot}") for slot, value in enumerate(method.parameters)
                    ],
                )
                for method in methods
            ]
            self._types.add(
                table.interface,
                ast.InterfaceDecl(name=table.interface, methods=interface_methods),
                ("callback-table", resource.name, self._types.type_identity(pointer)),
            )
            native_type = self._state.declarations[(str(self._state.origin), resource.name)].source_file.type_spelling
            projection = NativeCallbackTableProjection(
                resource.name,
                table.interface,
                native_type.removesuffix("*").strip() if native_type else resource.name,
                table.context,
                table.context_index,
                tuple(methods),
                table.label,
                table.reopen,
                table.release,
            )
            parameters = [ast.Param(type=ast.TypeExpr(base=table.interface), name="receiver")]
            if table.label:
                parameters.append(ast.Param(type=ast.TypeExpr(base="string"), name="label"))
            factory = ast.FunctionDecl(
                name=table.name,
                return_type=ast.TypeExpr(base=resource.name),
                params=parameters,
                body=None,
            )
            contract = NativeCallContract(
                tuple(True for _ in parameters),
                True,
                tuple(False for _ in parameters),
                False,
                resource_parameters=tuple("" for _ in parameters),
                resource_result=resource.name,
                callback_table=projection,
            )
            self._types.add(table.name, factory, ("callback-table-factory", resource.name), call_contract=contract)

    def _dispatch_context(self, resource, record, signature, what):
        """The argument at context-index takes the context field, or the object itself."""
        dispatch = resource.dispatch
        if dispatch.context_index >= len(signature.parameters):
            raise NativeImportError(f"resource {resource.name}: dispatch context-index is outside {what}")
        argument = signature.parameters[dispatch.context_index]
        if dispatch.context:
            self._table_context_argument(argument, what)
        elif not self._types.dispatch_receiver(argument, record):
            raise NativeImportError(f"resource {resource.name}: {what} must take the object at context-index")

    def project_dispatch_tables(self, binding):
        """Project each mapped slot of an SDK-owned table as a method of its unique owner.

        The object owns its table: every call reloads the table pointer and the
        slot and checks both for null, so a table swapped by the SDK is honored
        and nothing is cached (native-interop-ownership.md section 2.1).
        """
        for resource in binding.resources:
            dispatch = resource.dispatch
            if dispatch is None:
                continue
            pointer = self._state.resource_types[resource.name]
            record = self._types.unqualified_native(pointer.pointee)
            layout = self._state.layouts.get(record.identity) if isinstance(record, NativeRecordType) else None
            if resource.storage or layout is None or layout.record_kind != "struct":
                raise NativeImportError(
                    f"resource {resource.name}: dispatch requires a unique pointer resource over a complete SDK struct"
                )
            fields = {field.name: field for field in layout.fields}
            table_field = fields.get(dispatch.table)
            table_pointer = self._types.unqualified_native(table_field.field_type) if table_field else None
            table_record = (
                self._types.unqualified_native(table_pointer.pointee)
                if isinstance(table_pointer, NativePointer)
                else None
            )
            table_layout = (
                self._state.layouts.get(table_record.identity) if isinstance(table_record, NativeRecordType) else None
            )
            if table_layout is None or table_layout.record_kind != "struct":
                raise NativeImportError(
                    f"resource {resource.name}: dispatch table {dispatch.table} must point to a complete SDK struct"
                )
            if dispatch.context:
                if dispatch.context not in fields:
                    raise NativeImportError(
                        f"resource {resource.name}: dispatch context {dispatch.context} is not a field"
                    )
                self._table_context_argument(fields[dispatch.context].field_type, "dispatch context field")
            table_type = self._types.realtime_native_spelling(table_field.field_type)
            slots = {field.name: field for field in table_layout.fields}

            methods = {}
            for method, slot in dispatch.methods:
                field = slots.get(slot)
                if field is None:
                    raise NativeImportError(f"resource {resource.name}: dispatch slot {slot} is not a table field")
                signature = self._table_function_type(field.field_type, f"dispatch method {method}")
                self._types.require_qualified_convention(signature)
                self._dispatch_context(resource, record, signature, f"dispatch method {method}")
                result = self._types.unqualified_native(signature.return_type)
                if not (
                    isinstance(result, NativeBuiltin) and result.name == "void"
                ) and not self._types.realtime_scalar(signature.return_type):
                    raise NativeImportError("dispatch methods require scalar or void results")
                names = self._types.parameter_names(field.callback_parameters) if field.callback_parameters else ()
                kept = [index for index in range(len(signature.parameters)) if index != dispatch.context_index]
                parameters, resources, outputs, copies = [], [], [], []
                for index in kept:
                    native = signature.parameters[index]
                    if resource.ownership == "com":
                        # Aggregation is never supported, so no call passes an outer IUnknown.
                        parameter = names[index] if names else f"argument{index}"
                        if parameter == "pUnkOuter":
                            raise NativeImportError(
                                f"dispatch method {resource.name}.{method}: COM aggregation is not supported; "
                                "pUnkOuter must be hidden or null"
                            )
                        # A copied [out] string is hidden and returned as a BTRC string.
                        if f"{resource.name}.{method}.{parameter}" in self._state.copied_outputs:
                            copies.append(index)
                            continue
                        # An [in] interface is borrowed for the call; an [out]
                        # IFoo** is adopted under a declared status form.
                        borrowed = self._types.resource_name(native)
                        if borrowed and self._state.resources[borrowed].ownership == "com":
                            parameters.append(self._types.resource_call_type(native, borrowed))
                            resources.append(borrowed)
                            continue
                        if self._com.com_output(native):
                            outputs.append(index)
                            continue
                    try:
                        parameters.append(self._types.realtime_parameter(native))
                    except NativeImportError as error:
                        raise NativeImportError(
                            "dispatch method arguments require SDK scalar or POD data-pointer types"
                        ) from error
                    resources.append("")
                visible = [index for index in kept if index not in outputs and index not in copies]
                projected = NativeDispatchMethod(
                    method,
                    slot,
                    tuple(names[index] if names else f"argument{index}" for index in visible),
                    tuple(parameters),
                    self._types.call_type(signature.return_type),
                    tuple(self._types.realtime_native_spelling(signature.parameters[index]) for index in visible),
                    self._types.realtime_native_spelling(signature.return_type),
                    table_type,
                    resources=tuple(resources) if resource.ownership == "com" else (),
                )
                if resource.ownership == "com":
                    projected = self._com.com_method_status(resource, projected, signature, names, outputs, copies)
                methods[method] = projected
            if dispatch.release:
                field = slots.get(dispatch.release)
                if field is None:
                    raise NativeImportError(
                        f"resource {resource.name}: dispatch release slot {dispatch.release} is not a table field"
                    )
                signature = self._table_function_type(field.field_type, "dispatch release")
                self._types.require_qualified_convention(signature)
                result = self._types.unqualified_native(signature.return_type)
                if len(signature.parameters) != 1 or not isinstance(result, NativeBuiltin) or result.name != "void":
                    raise NativeImportError("dispatch release requires one object argument and a void result")
                self._dispatch_context(resource, record, signature, "dispatch release")
                methods[""] = NativeDispatchMethod(
                    "", dispatch.release, (), (), ast.TypeExpr(base="void"), (), "void", table_type
                )
            declaration = self._state.declarations[(str(self._state.origin), resource.name)]
            for method in methods.values():
                if not method.name:
                    continue
                declaration.members.append(
                    ast.MethodDecl(
                        name=method.name,
                        return_type=method.return_type,
                        params=[
                            ast.Param(type=value, name=name)
                            for name, value in zip(method.names, method.parameters, strict=True)
                        ],
                        access="public",
                    )
                )
            declaration.source_file.methods.update(
                {name: NativeCallContract(dispatch_method=method) for name, method in methods.items()}
            )

    def prepare_unmanaged_handles(self, binding, header):
        """A raw record-pointer handle released directly by one selected lifetime operation.

        The release joins the reserved operations, so it is never an ordinary
        call; the analyzer admits only a call passing exactly such a handle.
        """
        self._state.binding_operations = {
            operation
            for resource in binding.resources
            for operation in (resource.retain, resource.release)
            if operation
        }
        self._state.unmanaged_handles = dict(binding.unmanaged_handles)
        exports = {declaration.name: declaration for declaration in header.exports}
        for handle, release in binding.unmanaged_handles:
            typedef = exports.get(handle)
            pointer = self._types.unqualified_native(typedef.underlying) if isinstance(typedef, NativeTypedef) else None
            record = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
            if not isinstance(record, NativeRecordType):
                raise NativeImportError(
                    f"unmanaged-handles.{handle} requires a selected record-pointer typedef that is not a resource"
                )
            function = exports.get(release)
            if (
                not isinstance(function, NativeFunction)
                or len(function.signature.parameters) != 1
                or function.signature.variadic
                or not isinstance(self._types.unqualified_native(function.signature.parameters[0]), NativePointer)
                or not isinstance(self._types.unqualified_native(function.signature.return_type), NativeBuiltin)
                or self._types.unqualified_native(function.signature.return_type).name != "void"
                or function.returned_ownership != "unspecified"
                or any(parameter.ns_consumed for parameter in function.parameter_semantics)
            ):
                raise NativeImportError(
                    f"unmanaged-handles.{handle}: release {release} must take one pointer and return void"
                )
            self._types.require_qualified_convention(function.signature)
            owner = self._state.unmanaged_owners.setdefault(handle, (release, binding.module))
            if owner[0] != release:
                raise NativeImportError(f"unmanaged handle '{handle}' declares releases {owner[0]} and {release}")
            self._state.resource_operations.add(release)
            self._state.binding_operations.add(release)

    def prepare_resources(self, binding, header):
        self._state.resources = {resource.name: resource for resource in binding.resources}
        self._state.resource_types = {}
        self._state.resource_records = {}
        self._state.owned_results = set(binding.owned_results)
        self._state.borrowed_results = dict(binding.borrowed_results)
        self._state.resource_borrows = set(binding.borrowed_parameters)
        exports = {declaration.name: declaration for declaration in header.exports}
        for resource in binding.resources:
            declaration = exports.get(resource.name)
            if resource.ownership == "com":
                # A COM interface is a record typedef: `typedef struct IStream IStream;`
                # represents IStream* (native-interop-ownership.md section 2.4).
                if not isinstance(declaration, NativeTypedef) or not isinstance(
                    self._types.unqualified_native(declaration.underlying), NativeRecordType
                ):
                    raise NativeImportError(f"resource {resource.name}: com resources require a record typedef")
                if not self._state.com_runtime:
                    raise NativeImportError("COM resources require import Library.Interop.COM.COMApartment")
            if isinstance(declaration, NativeTypedef):
                native = declaration.underlying
                spelling = resource.name
            elif resource.ownership == "unique" and isinstance(declaration, NativeRecordDeclaration):
                native = declaration.record_type
                spelling = f"{native.record_kind} {native.tag_name}"
            else:
                raise NativeImportError(
                    f"resource {resource.name}: expected a selected pointer typedef or unique record"
                )
            pointer = self._types.unqualified_native(native)
            record_spelling = ""
            if resource.ownership in ("unique", "com") and isinstance(pointer, NativeRecordType):
                if pointer.identity in self._state.resource_records:
                    raise NativeImportError("one SDK record cannot declare multiple unique owners")
                self._state.resource_records[pointer.identity] = resource.name
                pointer = NativePointer(pointee=native, qualifiers=NativeQualifiers(nullability="unannotated"))
                record_spelling = spelling + "*"
            if not isinstance(pointer, NativePointer) or not (
                isinstance(self._types.unqualified_native(pointer.pointee), NativeRecordType)
                or (
                    resource.ownership == "reference-counted"
                    and isinstance(self._types.unqualified_native(pointer.pointee), NativeBuiltin)
                    and self._types.unqualified_native(pointer.pointee).name == "void"
                )
            ):
                raise NativeImportError(f"resource {resource.name}: expected a record-pointer typedef")
            self._state.resource_types[resource.name] = pointer
            if resource.storage and (
                self._types.native_is_const(pointer.pointee)
                or self._types.unqualified_native(pointer.pointee).identity
                not in {record.identity for record in header.records}
            ):
                raise NativeImportError("inline resource storage requires a complete mutable SDK record")
            if resource.ownership == "unique" and (
                binding.owned_records
                or binding.record_inputs
                or binding.record_outputs
                or any(
                    callback.owned_arguments or (callback.lifetime != "call" and callback.realtime is None)
                    for callback in binding.callbacks
                )
            ):
                raise NativeImportError("unique resource records and completion payloads require owning projections")
            close_type = ast.TypeExpr(base="void")
            resource_identity = self._types.type_identity(pointer)
            if resource.ownership == "com":
                # AddRef and Release are table slots, checked with the table
                # when the interface is projected.
                operations = ()
                resource_identity = (resource_identity, "com", resource.iid, resource.base)
            elif resource.dispatch is not None and resource.dispatch.release:
                # The table's release slot is the destructor; it is checked with
                # the table when the dispatched methods are projected.
                operations = ()
            elif resource.ownership == "unique":
                operations = (resource.release,)
            else:
                operations = (resource.retain, resource.release)
            for operation in operations:
                function = exports.get(operation)
                if (
                    not isinstance(function, NativeFunction)
                    or function.signature.variadic
                    or len(function.signature.parameters) != 1
                ):
                    raise NativeImportError(
                        f"resource {resource.name}: lifetime operation {operation} requires one pointer parameter"
                    )
                if not self._types.resource_pointer_accepts(function.signature.parameters[0], pointer):
                    raise NativeImportError(f"resource {resource.name}: incompatible lifetime parameter in {operation}")
                result = self._types.unqualified_native(function.signature.return_type)
                returns_void = isinstance(result, NativeBuiltin) and result.name == "void"
                status_release = resource.ownership == "unique" and bool(resource.release_consumption)
                if status_release:
                    scalar = (
                        self._types.unqualified_native(result.underlying)
                        if isinstance(result, NativeEnumType)
                        else result
                    )
                    if not isinstance(scalar, NativeBuiltin) or scalar.name not in {
                        "bool",
                        "_Bool",
                        "char",
                        "signed char",
                        "unsigned char",
                        "short",
                        "unsigned short",
                        "int",
                        "unsigned int",
                        "long",
                        "unsigned long",
                        "long long",
                        "unsigned long long",
                    }:
                        raise NativeImportError(
                            f"resource {resource.name}: status policy requires an integral or enum destructor result"
                        )
                    close_type = self._types.type(function.signature.return_type)
                elif not returns_void and (
                    operation == resource.release or not self._types.resource_pointer_accepts(result, pointer)
                ):
                    raise NativeImportError(f"resource {resource.name}: unsupported lifetime result in {operation}")
                if resource.ownership == "unique":
                    resource_identity = (resource_identity, self._types.type_identity(function.signature))
                if function.returned_ownership not in ("unspecified", "cf_retained") or any(
                    parameter.ns_consumed or (parameter.cf_consumed and operation != resource.release)
                    for parameter in function.parameter_semantics
                ):
                    raise NativeImportError(f"resource {resource.name}: conflicting lifetime ownership in {operation}")
                self._state.resource_operations.add(operation)
            self._types.add(
                resource.name,
                ast.ClassDecl(
                    name=resource.name,
                    is_abstract=True,
                    members=[
                        ast.MethodDecl(name="close", return_type=close_type, access="public"),
                        ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
                    ]
                    if resource.ownership == "unique"
                    else [],
                ),
                resource_identity,
                type_spelling=record_spelling,
                resource=resource,
            )

    def prepare_resource_conversions(self, binding, header):
        exports = {declaration.name: declaration for declaration in header.exports}
        resources = {resource.name: resource for resource in binding.resources}
        for resource in binding.resources:
            if resource.ownership == "com":
                # A COM interface widens statically along its declared base chain;
                # the table prefix is checked when the interface is projected.
                ancestors, base = [], resource.base
                while base:
                    ancestors.append(base)
                    base = resources[base].base
                self._state.declarations[(str(self._state.origin), resource.name)].source_file.native_ancestors = tuple(
                    ancestors
                )
                continue
            if resource.ownership != "reference-counted":
                continue
            origin = self._state.declarations[(str(self._state.origin), resource.name)].source_file
            origin.native_ancestors = tuple(
                other.name
                for other in binding.resources
                if other.name != resource.name
                and other.ownership == "reference-counted"
                and (other.retain, other.release) == (resource.retain, resource.release)
                and self._types.resource_pointer_accepts(
                    self._state.resource_types[other.name], self._state.resource_types[resource.name]
                )
            )
            if not resource.type_query:
                continue
            query, tag = exports.get(resource.type_query), exports.get(resource.type_tag)
            if (
                not isinstance(query, NativeFunction)
                or not isinstance(tag, NativeFunction)
                or query.signature.variadic
                or tag.signature.variadic
                or len(query.signature.parameters) != 1
                or tag.signature.parameters
                or self._types.type_identity(query.signature.return_type)
                != self._types.type_identity(tag.signature.return_type)
            ):
                raise NativeImportError(
                    "resource type-query/type-tag require one-parameter/zero-parameter functions with the same scalar result"
                )
            result = self._types.unqualified_native(query.signature.return_type)
            if isinstance(result, NativeEnumType):
                result = self._types.unqualified_native(result.underlying)
            if not isinstance(result, NativeBuiltin) or result.name not in {
                "bool",
                "_Bool",
                "char",
                "signed char",
                "unsigned char",
                "short",
                "unsigned short",
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
            }:
                raise NativeImportError("resource type discriminator must return an integral SDK type")
            source = self._types.resource_name(query.signature.parameters[0])
            if (
                not source
                or self._state.resources[source].ownership != "reference-counted"
                or (self._state.resources[source].retain, self._state.resources[source].release)
                != (resource.retain, resource.release)
                or not self._types.resource_pointer_accepts(
                    query.signature.parameters[0], self._state.resource_types[resource.name]
                )
                or f"{query.name}.{self._types.parameter_names(query.parameter_semantics)[0]}"
                not in self._state.resource_borrows
            ):
                raise NativeImportError("resource type-query requires a compatible borrowed reference-counted source")
            origin.resource_query_type = source
            origin.resource_discriminator_type = result.name

    def _project_resource_position(self, key, native, *, result=False, consume=True):
        mappings = self._state.resource_results if result else self._state.resource_parameters
        selected = mappings.pop(key, None) if consume else mappings.get(key)
        inferred = self._types.resource_name(native)
        if selected is None:
            return inferred
        resource = self._state.resources[selected]
        pointer = self._types.unqualified_native(native)
        if (
            resource.ownership != "reference-counted"
            or inferred
            or not isinstance(pointer, NativePointer)
            or not isinstance(self._types.unqualified_native(pointer.pointee), NativeBuiltin)
            or self._types.unqualified_native(pointer.pointee).name != "void"
            or not self._types.resource_pointer_accepts(native, self._state.resource_types[selected])
        ):
            raise NativeImportError(
                "resource projection requires an unprojected compatible erased pointer and reference-counted resource"
            )
        return selected

    def _snapshot_unqualified(self, native):
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("record snapshot paths cannot be volatile or restrict-qualified")
            native = native.underlying
        if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
            raise NativeImportError("record snapshot paths cannot be volatile or restrict-qualified")
        return native

    def _snapshot_path(self, owner, path, kind="scalar", guarded=False):
        native = self._state.resource_types[owner]
        steps = []
        visited = set()
        for name in path.split("."):
            native = self._snapshot_unqualified(native)
            pointer = isinstance(native, NativePointer)
            record = self._snapshot_unqualified(native.pointee) if pointer else native
            if not isinstance(record, NativeRecordType) or record.identity not in self._state.layouts:
                raise NativeImportError("record snapshot path requires a complete SDK record")
            if record.identity in visited:
                raise NativeImportError("record snapshot path cannot traverse cyclic SDK records")
            visited.add(record.identity)
            layout = self._state.layouts[record.identity]
            fields = [field for field in layout.fields if field.name == name]
            if (
                layout.record_kind not in ({"struct", "union"} if guarded else {"struct"})
                or len(fields) != 1
                or fields[0].is_anonymous
                or fields[0].is_bitfield
            ):
                raise NativeImportError(f"record snapshot path names an unavailable SDK field: {path}")
            steps.append((name, pointer))
            native = fields[0].field_type
        native = self._snapshot_unqualified(native)
        scalar = self._snapshot_unqualified(native.underlying) if isinstance(native, NativeEnumType) else native
        if kind == "pointer":
            element = self._snapshot_unqualified(native.pointee) if isinstance(native, NativePointer) else None
            if (
                not isinstance(element, NativeBuiltin)
                or element.name not in {"char", "signed char", "unsigned char"}
                or element.qualifiers.is_volatile
            ):
                raise NativeImportError("record snapshot byte plane requires a byte pointer")
            value_type = ast.TypeExpr(base="unsigned char", pointer_depth=1, is_const=True)
        else:
            if not isinstance(scalar, NativeBuiltin) or scalar.name == "void":
                raise NativeImportError("record snapshot leaves must be scalar SDK fields")
            if kind in {"width", "rows", "pitch", "length"} and (
                scalar.name in {"float", "double", "bool", "_Bool"} or scalar.bits > 64
            ):
                raise NativeImportError("record snapshot plane dimensions require integral fields of at most 64 bits")
            if kind == "pitch" and scalar.signedness != "signed":
                raise NativeImportError("record snapshot pitch requires a signed integral field")
            value_type = replace(self._types.type(scalar), is_const=False)
        return NativeRecordPath(tuple(steps), value_type, native.identity if isinstance(native, NativeEnumType) else "")

    def project_record_snapshots(self, binding):
        for selected in binding.record_snapshots:
            existing = {name for _, name in self._state.declarations} | {
                value.name for value in self._state.input_classes
            }
            if selected.result in existing or selected.name in existing:
                raise NativeImportError("conflicting native record snapshot name")
            if selected.owner not in self._state.resource_types:
                raise NativeImportError("record snapshot requires an authenticated selected native owner")
            guard_path = self._snapshot_path(selected.owner, selected.guard[0]) if selected.guard else None
            if guard_path:
                constant = self._state.callback_exports.get(selected.guard[1])
                if (
                    not guard_path.enum_identity
                    or not isinstance(constant, NativeConstant)
                    or constant.enum_identity != guard_path.enum_identity
                ):
                    raise NativeImportError(
                        "record snapshot guard requires a selected constant of exactly the field's SDK enum"
                    )
            paths = tuple(
                self._snapshot_path(selected.owner, path, guarded=bool(guard_path)) for _, path in selected.fields
            )
            fields = tuple(
                NativeRecordInputField(name, path.value_type)
                for (name, _), path in zip(selected.fields, paths, strict=True)
            )
            byte_paths = (
                tuple(
                    self._snapshot_path(selected.owner, path, kind, bool(guard_path))
                    for path, kind in zip(selected.byte_plane[1:], ("pointer", "width", "rows", "pitch"), strict=True)
                )
                if selected.byte_plane
                else ()
            )
            byte_field = selected.byte_plane[0] if selected.byte_plane else ""
            if selected.byte_span:
                byte_field = selected.byte_span[0]
                byte_paths = tuple(
                    self._snapshot_path(selected.owner, path, kind, bool(guard_path))
                    for path, kind in zip(selected.byte_span[1:], ("pointer", "length"), strict=True)
                )
            strings = tuple(
                (name, self._snapshot_path(selected.owner, path, "pointer", bool(guard_path)))
                for name, path in selected.strings
            )
            projection = NativeRecordSnapshot(
                selected.result,
                fields,
                paths,
                byte_field,
                byte_paths,
                guard_path,
                selected.guard[1] if guard_path else "",
                strings,
                bool(selected.byte_span),
            )
            members = [ast.FieldDecl(access="public", name=field.name, type=field.value_type) for field in fields]
            members.extend(
                ast.FieldDecl(access="public", name=name, type=ast.TypeExpr(base="string", is_nullable=True))
                for name, _ in strings
            )
            if byte_field:
                members.append(ast.FieldDecl(access="public", name=byte_field, type=ast.TypeExpr(base="Bytes")))
            self._state.input_classes.append(
                ast.ClassDecl(name=selected.result, members=members, source_file=NativeGeneratedSource(binding.module))
            )
            parameters = [ast.Param(name="owner", type=ast.TypeExpr(base=selected.owner))]
            if byte_field or strings:
                parameters.append(ast.Param(name="maximumBytes", type=ast.TypeExpr(base="int")))
            declaration = ast.FunctionDecl(
                name=selected.name,
                params=parameters,
                return_type=ast.TypeExpr(base=selected.result, is_nullable=True, pointer_depth=1),
                body=None,
            )
            contract = NativeCallContract(
                nonnull_parameters=(True,) + ((False,) if byte_field or strings else ()),
                resource_parameters=(selected.owner,) + (("",) if byte_field or strings else ()),
                record_snapshot=projection,
            )
            self._types.add(selected.name, declaration, ("record-snapshot", selected), call_contract=contract)

    def project_record_inputs(self, plan):
        generated = set()
        outputs = {}
        for binding in plan.bindings:
            if not binding.owned_records and not binding.record_inputs and not binding.record_outputs:
                continue
            if binding.language == "c++":
                # C++ owned records are scalar factory results, already copied by
                # the opaque-owner projection; they never become record inputs.
                continue
            projections = {}
            object_fields = dict(binding.object_fields)
            callback_fields = {}
            for symbol in binding.symbols:
                declaration = self._state.declarations.get((binding.module, symbol))
                contract = declaration.source_file.call_contract if isinstance(declaration, ast.FunctionDecl) else None
                for callback in contract.callbacks if contract else ():
                    if not callback.field:
                        continue
                    if (
                        callback.record not in binding.owned_records
                        or f"{symbol}.{declaration.params[callback.parameter_index].name}" not in binding.record_inputs
                    ):
                        raise NativeImportError("callback fields require owned-records and record-inputs")
                    key = f"{callback.record}.{callback.field}"
                    previous = callback_fields.get(key)
                    if previous and (previous.interface, previous.context_fields) != (
                        callback.interface,
                        callback.context_fields,
                    ):
                        raise NativeImportError("conflicting callback field projection")
                    callback_fields[key] = callback
            for name in binding.owned_records:
                self._record_input(binding, name, projections, object_fields, callback_fields, ())
            if object_fields:
                raise NativeImportError(
                    f"{binding.module}: unknown projected object field {next(iter(object_fields))!r}"
                )
            for name in sorted(projections):
                projection = projections[name]
                if projection.input_name in generated or any(
                    key[1] == projection.input_name for key in self._state.declarations
                ):
                    raise NativeImportError(f"conflicting native input class {projection.input_name!r}")
                generated.add(projection.input_name)
                self._state.input_classes.append(
                    ast.ClassDecl(
                        name=projection.input_name,
                        members=[
                            ast.FieldDecl(access="public", name=field.name, type=field.value_type)
                            for field in projection.fields
                        ],
                        source_file=NativeGeneratedSource(binding.module),
                    )
                )
            by_function = {}
            for selected in binding.record_inputs:
                function, parameter = selected.split(".")
                by_function.setdefault(function, set()).add(parameter)
            for name, selected in by_function.items():
                declaration = self._state.declarations.get((binding.module, name))
                if not isinstance(declaration, ast.FunctionDecl):
                    raise NativeImportError(f"record-inputs requires a function: {name!r}")
                contract = declaration.source_file.call_contract
                if contract.realtime_safe:
                    raise NativeImportError("owning record input adapters are not realtime-safe")
                inputs = []
                nonnull = list(contract.nonnull_parameters)
                for index, parameter in enumerate(declaration.params):
                    if parameter.name not in selected:
                        inputs.append(None)
                        continue
                    selected.remove(parameter.name)
                    original = parameter.type
                    if (
                        original.base not in projections
                        or not (original.pointer_depth == 0 or (original.pointer_depth == 1 and original.is_const))
                        or original.is_array
                    ):
                        raise NativeImportError(
                            f"{name}.{parameter.name}: record-inputs requires a const pointer to an owned record or a record value"
                        )
                    projection = replace(projections[original.base], by_value=original.pointer_depth == 0)
                    for field in projection.fields:
                        if field.callback and not any(
                            callback.field == field.name and callback.parameter_index == index
                            for callback in contract.callbacks
                        ):
                            raise NativeImportError(
                                "record callback fields require a callback mapping on every input call"
                            )
                    inputs.append(projection)
                    parameter.type = ast.TypeExpr(
                        base=projection.input_name,
                        is_nullable=original.is_nullable,
                        pointer_depth=int(original.is_nullable),
                    )
                    nonnull[index] = not original.is_nullable
                if selected:
                    raise NativeImportError(f"{name}: record-inputs names an unknown parameter")
                declaration.source_file.call_contract = replace(
                    contract,
                    nonnull_parameters=tuple(nonnull),
                    record_inputs=tuple(inputs),
                    record_types=tuple(projections[name] for name in sorted(projections)),
                )
            self._project_record_outputs(binding, projections, outputs)

        for declaration in self._state.declarations.values():
            if not isinstance(declaration, ast.FunctionDecl):
                continue
            contract = declaration.source_file.call_contract
            for callback in contract.callbacks if contract else ():
                if (
                    callback.field
                    and getattr(callback, "realtime", None) is None
                    and (
                        callback.parameter_index >= len(contract.record_inputs)
                        or contract.record_inputs[callback.parameter_index] is None
                    )
                ):
                    raise NativeImportError("callback fields require owned-records and record-inputs")

    def _project_record_outputs(self, binding, projections, outputs):
        functions = set()
        for selected in binding.record_outputs:
            name, parameter = selected.split(".")
            declaration = self._state.declarations.get((binding.module, name))
            if not isinstance(declaration, ast.FunctionDecl) or name in functions:
                raise NativeImportError("record-outputs requires one output parameter per selected function")
            functions.add(name)
            contract = declaration.source_file.call_contract
            if contract.variadic_arguments:
                raise NativeImportError("record-outputs cannot combine a selected variadic-calls shape")
            if any(contract.transparent_parameters):
                raise NativeImportError("record-outputs cannot combine transparent-union parameters")
            if contract.callbacks or contract.realtime_safe or contract.resource_result:
                raise NativeImportError("record-outputs cannot combine callbacks, realtime or a managed native result")
            indices = [index for index, value in enumerate(declaration.params) if value.name == parameter]
            if not indices:
                raise NativeImportError("record-outputs names an unknown parameter")
            index = indices[0]
            original = declaration.params[index].type
            if (
                original.base not in projections
                or original.pointer_depth != 1
                or original.is_const
                or original.is_array
            ):
                raise NativeImportError("record-outputs requires a mutable pointer to an owned record")
            projection = projections[original.base]
            owned = {
                value.rsplit(".", 1)[1] for value in binding.owned_output_fields if value.startswith(selected + ".")
            }
            nulls = {
                value.rsplit(".", 1)[1] for value in binding.null_output_fields if value.startswith(selected + ".")
            }
            if owned != {field.name for field in projection.fields if field.resource_type}:
                raise NativeImportError("owned-output-fields must declare every resource field exactly")
            layout = self._state.binding_layouts[binding.module][
                self._state.native_types[(binding.module, original.base)][0]
            ]
            native_fields = {field.name: field.field_type for field in layout.fields}
            fields = []
            for field in projection.fields:
                if field.callback or field.record or field.object_type:
                    raise NativeImportError("record-outputs supports scalar fields and declared C resources")
                if field.resource_type:
                    fields.append(field)
                elif field.name in nulls:
                    if not isinstance(self._types.unqualified_native(native_fields[field.name]), NativePointer):
                        raise NativeImportError("null-output-fields requires unmanaged pointer fields")
                elif isinstance(
                    self._types.unqualified_native(native_fields[field.name]), (NativeBuiltin, NativeEnumType)
                ):
                    fields.append(field)
                else:
                    raise NativeImportError(
                        "record-outputs requires null-output-fields for pointer storage; aggregates are unsupported"
                    )
            if not nulls <= set(native_fields):
                raise NativeImportError("null-output-fields names an unknown field")
            result_type = declaration.return_type
            if result_type.base != "void" or result_type.pointer_depth or result_type.is_array:
                raise NativeImportError(
                    "record-outputs currently requires a void native result; managed tuple cleanup is not supported"
                )
            output = NativeRecordOutput(index, replace(projection, fields=tuple(fields)), tuple(sorted(nulls)))
            previous = outputs.get(output.output_name)
            if previous is not None and previous.record != output.record:
                raise NativeImportError("conflicting native output class")
            if previous is None:
                if any(key[1] == output.output_name for key in self._state.declarations):
                    raise NativeImportError("conflicting native output class")
                outputs[output.output_name] = output
                self._state.input_classes.append(
                    ast.ClassDecl(
                        name=output.output_name,
                        members=[
                            ast.FieldDecl(access="public", name=field.name, type=field.value_type) for field in fields
                        ],
                        source_file=NativeGeneratedSource(binding.module),
                    )
                )
            del declaration.params[index]
            owner = ast.TypeExpr(base=output.output_name)
            declaration.return_type = owner
            declaration.source_file.call_contract = replace(
                contract,
                nonnull_parameters=contract.nonnull_parameters[:index] + contract.nonnull_parameters[index + 1 :],
                nonnull_return=False,
                read_only_borrows=contract.read_only_borrows[:index] + contract.read_only_borrows[index + 1 :],
                resource_parameters=contract.resource_parameters[:index] + contract.resource_parameters[index + 1 :],
                record_inputs=contract.record_inputs[:index] + contract.record_inputs[index + 1 :],
                record_output=output,
            )

    def _record_input(self, binding, name, projections, object_fields, callback_fields, active):
        if name in projections:
            return projections[name]
        if name in active:
            raise NativeImportError(f"cyclic native record input projection: {name}")
        declaration = self._state.declarations.get((binding.module, name))
        if not isinstance(declaration, ast.StructDecl) or declaration.is_forward:
            raise NativeImportError(f"owned-records requires a complete selected struct: {name}")
        identity = self._state.native_types[(binding.module, name)][0]
        layout = self._state.binding_layouts[binding.module][identity]
        native_fields = {field.name: field for field in layout.fields}
        imported_fields = {field.name: field for field in declaration.fields}
        fields = []
        callbacks = [callback for callback in callback_fields.values() if callback.record == name]
        hidden = {field for callback in callbacks for field in callback.context_fields}
        for field in layout.fields:
            if field.name in hidden:
                continue
            callback = callback_fields.get(f"{name}.{field.name}")
            if callback:
                fields.append(NativeRecordInputField(field.name, ast.TypeExpr(base=callback.interface), callback=True))
                continue
            resource = self._state.record_resource_fields.get((binding.module, identity, field.name))
            if resource:
                if f"{name}.{field.name}" in object_fields:
                    raise NativeImportError("resource field type/nullability comes from its SDK declaration")
                fields.append(resource)
                continue
            field = imported_fields[field.name]
            native = self._types.unqualified_native(native_fields[field.name].field_type)
            target = object_fields.pop(f"{name}.{field.name}", None)
            if isinstance(native, NativeRecordType) and field.type.base in binding.owned_records:
                target = target or field.type.base
            if field.type.is_array or (field.type.is_const and field.type.pointer_depth == 0):
                raise NativeImportError(f"{name}.{field.name}: owning input requires assignable non-array fields")
            if target is None:
                if self._record_contains_resources(native):
                    raise NativeImportError(f"{name}.{field.name}: embedded resource record requires owned-records")
                fields.append(NativeRecordInputField(field.name, field.type))
                continue
            nullable = target.endswith("?")
            target = target.removesuffix("?")
            by_value = isinstance(native, NativeRecordType)
            if not isinstance(native, NativePointer) and not by_value:
                raise NativeImportError(
                    f"{name}.{field.name}: object projection requires a pointer field or record value"
                )
            pointee = native if by_value else self._types.unqualified_native(native.pointee)
            if target in binding.owned_records:
                if by_value and nullable:
                    raise NativeImportError(f"{name}.{field.name}: embedded record input cannot be nullable")
                child = self._record_input(
                    binding, target, projections, object_fields, callback_fields, (*active, name)
                )
                if any(field.callback for field in child.fields):
                    raise NativeImportError("callback fields currently require a root by-value record input")
                child_identity = self._state.native_types[(binding.module, target)][0]
                child_layout = self._state.binding_layouts[binding.module][child_identity]
                prefix = ""
                if not isinstance(pointee, NativeRecordType) or pointee.identity != child_identity:
                    if by_value:
                        raise NativeImportError(f"{name}.{field.name}: incompatible projected record value")
                    first = child_layout.fields[0]
                    first_type = self._types.unqualified_native(first.field_type)
                    if (
                        not isinstance(pointee, NativeRecordType)
                        or not isinstance(first_type, NativeRecordType)
                        or first.offset_bits != "0"
                        or first_type.identity != pointee.identity
                    ):
                        raise NativeImportError(f"{name}.{field.name}: incompatible projected record pointer")
                    prefix = first.name
                value_type = ast.TypeExpr(base=child.input_name, is_nullable=nullable, pointer_depth=int(nullable))
                fields.append(NativeRecordInputField(field.name, value_type, child.name, prefix, by_value=by_value))
            else:
                selected = any(
                    isinstance(owner, ast.ClassDecl)
                    and owner.name == target
                    and owner.source_file.language == "objective-c"
                    for owner in self._state.declarations.values()
                )
                if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or not selected:
                    raise NativeImportError(
                        f"{name}.{field.name}: expected an erased pointer to a selected Objective-C object"
                    )
                value_type = ast.TypeExpr(base=target, is_nullable=nullable, pointer_depth=int(nullable))
                fields.append(NativeRecordInputField(field.name, value_type, object_type=target))
        result = NativeRecordInput(name, declaration.source_file.type_spelling, tuple(fields))
        projections[name] = result
        return result

    def _validate_copy_qualifiers(self, native):
        while True:
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("copied-results/output-offsets does not support volatile or restrict storage")
            if isinstance(native, (NativeAlias, NativeQualifiedType)):
                native = native.underlying
            elif isinstance(native, NativePointer):
                native = native.pointee
            else:
                return

    def _project_copied_result(self, declaration, parameter_names):
        binding = self._state.copied_results.get(declaration.name)
        if binding is None:
            return None
        kind, owner, length_function, arguments = binding
        self._validate_copy_qualifiers(declaration.signature.return_type)
        pointer = self._types.unqualified_native(declaration.signature.return_type)
        element = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        accepted = {"char"} if kind == "string" else {"char", "signed char", "unsigned char", "void"}
        if (
            not isinstance(element, NativeBuiltin)
            or element.name not in accepted
            or not self._types.native_is_const(pointer.pointee)
        ):
            raise NativeImportError("copied-results requires a const character/byte pointer result")
        owner_index = -1
        if owner:
            if owner not in parameter_names:
                raise NativeImportError("copied-results names an unknown owner parameter")
            owner_index = parameter_names.index(owner)
            key = f"{declaration.name}.{owner}"
            if key not in self._state.resource_borrows or not self._project_resource_position(
                key, declaration.signature.parameters[owner_index], consume=False
            ):
                raise NativeImportError("copied-results owner requires a borrowed native resource")
        indices = []
        if kind == "bytes":
            function = self._state.callback_exports.get(length_function)
            if (
                not isinstance(function, NativeFunction)
                or length_function in self._state.resource_operations
                or function.signature.variadic
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in function.parameter_semantics)
            ):
                raise NativeImportError("copied-results length-function requires a selected non-consuming C function")
            result = self._types.unqualified_native(function.signature.return_type)
            if not isinstance(result, NativeBuiltin) or result.name != "int":
                raise NativeImportError("copied-results length-function requires a signed int byte count")
            if len(arguments) != len(function.signature.parameters) or any(
                argument not in parameter_names for argument in arguments
            ):
                raise NativeImportError(
                    "copied-results length-arguments must match the length-function arity and parameters"
                )
            for target, name in zip(function.signature.parameters, arguments, strict=True):
                index = parameter_names.index(name)
                source = declaration.signature.parameters[index]
                if self._types.type_identity(target) != self._types.type_identity(source):
                    raise NativeImportError("copied-results length argument has incompatible SDK type")
                indices.append(index)
            if owner_index not in indices:
                raise NativeImportError("copied-results length-function must use the original owner")
        self._state.copied_results.pop(declaration.name)
        return NativeCopiedResult(kind, owner_index, length_function, tuple(indices))

    def _project_output_offset(self, declaration, parameter_names, owned_index):
        selected = [
            (key, value)
            for key, value in self._state.output_offsets.items()
            if key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return None
        key, (input_name, length_name, field) = selected[0]
        output_name = key.split(".", 1)[1]
        if any(name not in parameter_names for name in (output_name, input_name, length_name)):
            raise NativeImportError("output-offsets names an unknown parameter")
        output_index, input_index, length_index = (
            parameter_names.index(name) for name in (output_name, input_name, length_name)
        )
        if owned_index in {output_index, input_index, length_index}:
            raise NativeImportError("output-offsets cannot reuse an owned resource output")
        signature = declaration.signature
        for index in (output_index, input_index, length_index):
            self._validate_copy_qualifiers(signature.parameters[index])
        output = self._types.unqualified_native(signature.parameters[output_index])
        pointer = self._types.unqualified_native(output.pointee) if isinstance(output, NativePointer) else None
        element = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        source = self._types.unqualified_native(signature.parameters[input_index])
        source_element = self._types.unqualified_native(source.pointee) if isinstance(source, NativePointer) else None
        length = self._types.unqualified_native(signature.parameters[length_index])
        if (
            not isinstance(element, NativeBuiltin)
            or element.name != "char"
            or not self._types.native_is_const(pointer.pointee)
            or self._types.native_is_const(output.pointee)
        ):
            raise NativeImportError("output-offsets requires a mutable const-char-pointer output slot")
        if (
            not isinstance(source_element, NativeBuiltin)
            or source_element.name != "char"
            or not self._types.native_is_const(source.pointee)
        ):
            raise NativeImportError("output-offsets input requires a const char pointer")
        if not isinstance(length, NativeBuiltin) or length.name != "int":
            raise NativeImportError("output-offsets length requires the supported signed int byte count")
        if f"{declaration.name}.{input_name}" not in self._state.borrows:
            raise NativeImportError("output-offsets input requires read-only-borrows")
        self._state.output_offsets.pop(key)
        return NativeOutputOffset(output_index, input_index, length_index, field)

    def _project_owned_output(self, declaration, parameter_names):
        if declaration.name in self._state.initializers:
            return self._project_initializer(declaration, parameter_names)
        # A dispatched COM method's "<R>.<method>.<parameter>" output is
        # projected with its table, not by a function of the same name.
        selected = [
            (key, result)
            for key, result in self._state.owned_outputs.items()
            if key.count(".") == 1 and key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return None
        key, result_name = selected[0]
        if key in self._state.owned_output_resources:
            return None
        parameter_name = key.split(".", 1)[1]
        if parameter_name not in parameter_names:
            raise NativeImportError("owned-outputs names an unknown parameter")
        index = parameter_names.index(parameter_name)
        pointer = self._types.unqualified_native(declaration.signature.parameters[index])
        if (
            not isinstance(pointer, NativePointer)
            or not isinstance(self._types.unqualified_native(pointer.pointee), NativePointer)
            or self._types.native_is_const(pointer.pointee)
        ):
            raise NativeImportError("owned-outputs requires a mutable resource pointer output slot")
        resource = self._types.resource_name(pointer.pointee)
        if not resource or self._state.resources[resource].ownership not in ("unique", "com"):
            raise NativeImportError("owned-outputs requires a declared unique resource")
        if self._state.resources[resource].storage:
            raise NativeImportError("inline resources require checked initializers, not owned pointer outputs")
        if not self._types.resource_pointer_accepts(
            self._state.resource_types[resource], pointer.pointee
        ) or not self._types.resource_pointer_accepts(pointer.pointee, self._state.resource_types[resource]):
            raise NativeImportError("owned-outputs has incompatible resource pointer qualifiers")
        native_status = self._types.unqualified_native(declaration.signature.return_type)
        if isinstance(native_status, NativeEnumType):
            native_status = self._types.unqualified_native(native_status.underlying)
        if not isinstance(native_status, NativeBuiltin) or native_status.name not in {
            "bool",
            "_Bool",
            "char",
            "signed char",
            "unsigned char",
            "short",
            "unsigned short",
            "int",
            "unsigned int",
            "long",
            "unsigned long",
            "long long",
            "unsigned long long",
        }:
            raise NativeImportError("owned-outputs requires an integral or enum status result")
        # A COM [out] interface reports an HRESULT (native-interop-ownership.md section 2.4).
        if (self._state.resources[resource].ownership == "com") != (
            self._state.owned_output_statuses.get(key) == "hresult"
        ):
            raise NativeImportError("owned-outputs status = hresult pairs with a com interface output")
        if self._state.owned_output_statuses.get(key) == "hresult" and not self._com.com_integer(
            declaration.signature.return_type, "signed"
        ):
            raise NativeImportError(
                f"owned-outputs {key}: status = hresult and status-results require a 32-bit signed result"
            )
        status_type = self._types.type(declaration.signature.return_type)
        offset = self._project_output_offset(declaration, parameter_names, index)
        self._types.owned_output_class(result_name, status_type, resource, offset)
        self._state.owned_outputs.pop(key)
        return NativeOwnedOutput(index, result_name, resource, status_type, offset)

    def _project_initializer(self, declaration, names):
        binding = self._state.initializers[declaration.name]
        if binding.parameter not in names:
            raise NativeImportError("initializer names an unknown storage parameter")
        index = names.index(binding.parameter)
        native = declaration.signature.parameters[index]
        resource_type = self._state.resource_types[binding.resource]
        if not self._types.resource_pointer_accepts(native, resource_type) or not self._types.resource_pointer_accepts(
            resource_type, native
        ):
            raise NativeImportError("initializer requires exactly its mutable inline resource pointer")
        success = self._state.callback_exports.get(binding.success)
        if (
            binding.success
            and not isinstance(success, NativeConstant)
            and not (isinstance(success, NativeGlobal) and success.read_only)
        ):
            raise NativeImportError("initializer success requires a selected read-only SDK constant")
        statuses = []
        for value in (
            declaration.signature.return_type,
            success.value_type if success else declaration.signature.return_type,
        ):
            value = self._types.unqualified_native(value)
            if isinstance(value, NativeEnumType):
                value = self._types.unqualified_native(value.underlying)
            if not isinstance(value, NativeBuiltin) or value.name not in {
                "bool",
                "_Bool",
                "char",
                "signed char",
                "unsigned char",
                "short",
                "unsigned short",
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
            }:
                raise NativeImportError("initializer status and success require matching integral SDK types")
            statuses.append(value.name)
        if statuses[0] != statuses[1]:
            raise NativeImportError("initializer status and success require matching integral SDK types")
        copied_input, length = -1, -1
        if binding.copied_input:
            if binding.copied_input not in names or binding.length not in names:
                raise NativeImportError("initializer copied input names an unknown parameter")
            copied_input, length = names.index(binding.copied_input), names.index(binding.length)
            pointer = self._types.unqualified_native(declaration.signature.parameters[copied_input])
            scalar = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
            if (
                not isinstance(pointer, NativePointer)
                or not self._types.native_is_const(pointer.pointee)
                or not isinstance(scalar, NativeBuiltin)
                or scalar.name not in {"void", "char", "signed char", "unsigned char"}
            ):
                raise NativeImportError("initializer copied input requires a const byte pointer")
            self._validate_copy_qualifiers(declaration.signature.parameters[copied_input])
            native_length = self._types.unqualified_native(declaration.signature.parameters[length])
            if not isinstance(native_length, NativeBuiltin) or native_length.name not in {
                "unsigned int",
                "unsigned long",
                "unsigned long long",
            }:
                raise NativeImportError("initializer copied input requires an unsigned byte length")
            if f"{declaration.name}.{binding.copied_input}" not in self._state.borrows:
                raise NativeImportError("initializer copied input requires read-only-borrows")
        for parameter_index, parameter in enumerate(declaration.signature.parameters):
            if parameter_index in (index, copied_input):
                continue
            resource = self._types.resource_name(parameter)
            borrowed = resource and f"{declaration.name}.{names[parameter_index]}" in self._state.resource_borrows
            if not borrowed and not isinstance(
                self._types.unqualified_native(parameter), (NativeBuiltin, NativeEnumType)
            ):
                raise NativeImportError(
                    "initializer additional parameters require SDK scalars; retained dependencies need an explicit contract"
                )
        if any(name == binding.result for _, name in self._state.declarations) or any(
            value.name == binding.result for value in self._state.input_classes
        ):
            raise NativeImportError("conflicting initializer result class")
        status_type = self._types.type(declaration.signature.return_type)
        self._state.input_classes.append(
            ast.ClassDecl(
                name=binding.result,
                members=[
                    ast.FieldDecl(access="public", name="called", type=ast.TypeExpr(base="bool")),
                    ast.FieldDecl(access="public", name="status", type=status_type),
                    ast.FieldDecl(
                        access="public",
                        name="value",
                        type=ast.TypeExpr(base=binding.resource, is_nullable=True, pointer_depth=1),
                    ),
                ],
                source_file=NativeGeneratedSource(self._state.origin),
            )
        )
        self._state.initializers.pop(declaration.name)
        return NativeOwnedOutput(
            index,
            binding.result,
            binding.resource,
            status_type,
            initializer=NativeInitializer(binding.success, copied_input, length),
        )

    def _project_copied_input(self, declaration, names):
        selected = [
            (key, value) for key, value in self._state.copied_inputs.items() if key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return None
        key, (owner, length) = selected[0]
        input_name = key.split(".", 1)[1]
        native_return = self._types.unqualified_native(declaration.signature.return_type)
        if (
            declaration.signature.variadic
            or len(names) != 3
            or any(name not in names for name in (owner, input_name, length))
            or not isinstance(native_return, NativeBuiltin)
            or native_return.name != "void"
        ):
            raise NativeImportError(
                "copied-inputs requires a void SDK setter with exactly owner, byte pointer and length"
            )
        owner_index, input_index, length_index = names.index(owner), names.index(input_name), names.index(length)
        resource = self._types.resource_name(declaration.signature.parameters[owner_index])
        if (
            not resource
            or self._state.resources[resource].storage != "inline"
            or resource not in self._state.resource_initializers
        ):
            raise NativeImportError("copied-inputs requires an initialized inline resource owner")
        if self._state.resource_initializers[resource].copied_input or resource in self._state.attached_resources:
            raise NativeImportError(
                "copied-inputs requires one write-once attachment per resource without initializer input"
            )
        pointer = self._types.unqualified_native(declaration.signature.parameters[input_index])
        scalar = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if (
            not isinstance(pointer, NativePointer)
            or not self._types.native_is_const(pointer.pointee)
            or not isinstance(scalar, NativeBuiltin)
            or scalar.name not in {"void", "char", "signed char", "unsigned char"}
        ):
            raise NativeImportError("copied-inputs requires a const byte pointer")
        self._validate_copy_qualifiers(declaration.signature.parameters[input_index])
        size = self._types.unqualified_native(declaration.signature.parameters[length_index])
        if not isinstance(size, NativeBuiltin) or size.name not in {
            "unsigned int",
            "unsigned long",
            "unsigned long long",
        }:
            raise NativeImportError("copied-inputs requires an unsigned byte length")
        self._state.attached_resources.add(resource)
        self._state.copied_inputs.pop(key)
        return NativeCopiedInput(owner_index, input_index, length_index, resource)

    def _import_resource_output(self, declaration, imported):
        selected = [
            (key, value)
            for key, value in self._state.owned_output_resources.items()
            if key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return
        key, projection = selected[0]
        names = self._types.parameter_names(declaration.parameter_semantics)
        output_name = key.split(".", 1)[1]
        if output_name not in names or projection.size_parameter not in names:
            raise NativeImportError("erased owned-outputs names an unknown output or size parameter")
        index, size_index = names.index(output_name), names.index(projection.size_parameter)
        output_pointer = self._types.unqualified_native(declaration.signature.parameters[index])
        size_pointer = self._types.unqualified_native(declaration.signature.parameters[size_index])
        if (
            not isinstance(output_pointer, NativePointer)
            or self._types.native_is_const(output_pointer.pointee)
            or not isinstance(self._types.unqualified_native(output_pointer.pointee), NativeBuiltin)
            or self._types.unqualified_native(output_pointer.pointee).name != "void"
        ):
            raise NativeImportError("erased owned-outputs requires mutable void-pointer output storage")
        size_value = (
            self._types.unqualified_native(size_pointer.pointee) if isinstance(size_pointer, NativePointer) else None
        )
        if (
            not isinstance(size_value, NativeBuiltin)
            or self._types.native_is_const(size_pointer.pointee)
            or size_value.name
            not in {"unsigned char", "unsigned short", "unsigned int", "unsigned long", "unsigned long long"}
        ):
            raise NativeImportError("erased owned-outputs requires an unsigned integral mutable size pointer")
        status = self._types.unqualified_native(declaration.signature.return_type)
        if isinstance(status, NativeEnumType):
            status = self._types.unqualified_native(status.underlying)
        if not isinstance(status, NativeBuiltin) or status.name not in {
            "bool",
            "_Bool",
            "char",
            "signed char",
            "unsigned char",
            "short",
            "unsigned short",
            "int",
            "unsigned int",
            "long",
            "unsigned long",
            "long long",
            "unsigned long long",
        }:
            raise NativeImportError("owned-outputs requires an integral or enum status result")
        contract = imported.source_file.call_contract
        if (
            contract.callbacks
            or contract.realtime_safe
            or contract.owned_output
            or contract.record_output
            or any(contract.record_inputs)
            or any(offset.split(".", 1)[0] == declaration.name for offset in self._state.output_offsets)
        ):
            raise NativeImportError(
                "erased owned-outputs cannot combine callbacks, realtime, record outputs or output-offsets"
            )
        resource = projection.resource
        if resource not in self._state.resources or self._state.resources[resource].ownership != "reference-counted":
            raise NativeImportError("erased owned-outputs requires a declared reference-counted resource")
        result_name = self._state.owned_outputs[key]
        if any(name in {result_name, projection.alias} for _, name in self._state.declarations) or any(
            value.name in {result_name, projection.alias} for value in self._state.input_classes
        ):
            raise NativeImportError("conflicting erased owned-output alias or result class")
        size_type = self._types.type(size_pointer.pointee)
        result_type = ast.TypeExpr(base=result_name)
        self._state.input_classes.append(
            ast.ClassDecl(
                name=result_name,
                members=[
                    ast.FieldDecl(access="public", name="status", type=imported.return_type),
                    ast.FieldDecl(access="public", name="size", type=size_type),
                    ast.FieldDecl(access="public", name="sizeValid", type=ast.TypeExpr(base="bool")),
                    ast.FieldDecl(
                        access="public",
                        name="value",
                        type=ast.TypeExpr(base=resource, is_nullable=True, pointer_depth=1),
                    ),
                ],
                source_file=NativeGeneratedSource(self._state.origin),
            )
        )
        output = NativeOwnedOutput(
            index,
            result_name,
            resource,
            imported.return_type,
            sized_resource=NativeSizedResourceOutput(size_index, size_type, declaration.name),
        )
        visible = [position for position in range(len(names)) if not output.hides(position)]
        alias_contract = replace(
            contract,
            nonnull_parameters=tuple(contract.nonnull_parameters[position] for position in visible),
            read_only_borrows=tuple(contract.read_only_borrows[position] for position in visible),
            resource_parameters=tuple(contract.resource_parameters[position] for position in visible),
            owned_output=output,
        )
        alias = ast.FunctionDecl(
            name=projection.alias,
            return_type=result_type,
            params=[imported.params[position] for position in visible],
            body=None,
        )
        self._types.add(
            projection.alias,
            alias,
            ("sized-resource-output", declaration.name, key, projection),
            call_contract=alias_contract,
        )
        self._state.owned_outputs.pop(key)
        self._state.owned_output_resources.pop(key)

    def _project_variadic(self, declaration, parameter_names):
        selected = [
            (key, shape)
            for key, shape in self._state.variadic_calls.items()
            if key == declaration.name or key.startswith(declaration.name + ".")
        ]
        if not selected:
            if declaration.signature.variadic:
                raise NativeImportError("variadic native calls require a selected variadic-calls shape")
            return -1, "", (), ()
        key, shape = selected[0]
        if not declaration.signature.variadic:
            raise NativeImportError("variadic-calls requires an SDK variadic function")
        if key == declaration.name:
            # A whole-function shape keeps every fixed parameter visible and
            # fixes the tail for every call, whatever the fixed arguments say.
            index, bound = -1, ""
        else:
            index, bound = self._variadic_selector(declaration, parameter_names, key, shape), shape.value
        parameters = []
        occupied = set(parameter_names)
        for position, spelling in enumerate(shape.arguments):
            pointer = spelling.endswith("*")
            scalar = spelling[:-1].strip() if pointer else spelling
            const = scalar.startswith("const ")
            base = scalar[6:] if const else scalar
            name = f"variadicArgument{position}"
            while name in occupied:
                name += "_"
            occupied.add(name)
            parameters.append(
                ast.Param(type=ast.TypeExpr(base=base, is_const=const, pointer_depth=int(pointer)), name=name)
            )
        self._state.variadic_calls.pop(key)
        return index, bound, tuple(parameters), shape.arguments

    def _variadic_selector(self, declaration, parameter_names, key, shape):
        parameter = key.split(".", 1)[1]
        if parameter not in parameter_names:
            raise NativeImportError("variadic-calls names an unknown selector parameter")
        index = parameter_names.index(parameter)
        constant = self._state.callback_exports.get(shape.value)
        if not isinstance(constant, NativeConstant) and not (isinstance(constant, NativeGlobal) and constant.read_only):
            raise NativeImportError("variadic-calls value must be a selected read-only SDK integer constant")
        types = [declaration.signature.parameters[index], constant.value_type]
        bases = []
        for native in types:
            while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
                native = native.underlying
            if not isinstance(native, NativeBuiltin) or native.name not in {
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
            }:
                raise NativeImportError("variadic-calls selector and value must be promoted integral SDK types")
            bases.append(native.name)
        if bases[0] != bases[1]:
            raise NativeImportError("variadic-calls selector and value must have the same SDK integer type")
        return index

    def _transparent_union_member(self, native):
        """The first member of a GNU transparent-union parameter, else None.

        GCC passes such an argument with its first member's convention and
        converts any member type at the call, so that member is the projected
        parameter type (glibc's `__CONST_SOCKADDR_ARG` becomes the portable
        `const struct sockaddr*`). Every other by-value union stays refused.
        """
        record = self._types.unqualified_native(native)
        if not isinstance(record, NativeRecordType) or record.opaque:
            return None
        layout = self._state.layouts.get(record.identity)
        if layout is None or not layout.transparent_union:
            return None
        member = layout.fields[0]
        if member.is_anonymous or member.is_bitfield:
            raise NativeImportError("transparent-union parameters require a named first member")
        return member.field_type

    def import_declaration(self, declaration):
        if declaration.name in self._state.callback_operations:
            return
        if (
            self._state.origin.language == "objective-c"
            and isinstance(declaration, NativeFunction)
            and any(
                key.startswith(declaration.name + ".") and binding.lifetime == "instantiated"
                for key, binding in self._state.callbacks.items()
            )
        ):
            self._objc.import_instantiated_entry(declaration)
            return
        if self._state.origin.language == "objective-c" and not isinstance(
            declaration, (NativeObjectiveCMethod, NativeConstant, NativeStringConstant, NativeGlobal)
        ):
            raise NativeImportError("Objective-C header declarations require adapter lowering")
        contract = None
        if isinstance(declaration, NativeFunction):
            if declaration.name in self._state.resource_operations:
                # Only the binding that declares the operation hides it; an
                # ordinary selection elsewhere is the reserved conflict,
                # whichever binding is resolved first.
                if declaration.name not in self._state.binding_operations:
                    raise NativeImportError("resource lifetime operations are reserved across native bindings")
                return
            signature = declaration.signature
            self._types.require_qualified_convention(signature)
            if self._state.com_binding and "pUnkOuter" in (
                parameter.name for parameter in declaration.parameter_semantics
            ):
                raise NativeImportError(
                    f"{declaration.name}: COM aggregation is not supported; pUnkOuter must be hidden or null"
                )
            # Emit calls through the included header's source spelling. The C
            # compiler owns SDK asm labels (including Darwin's pthread aliases);
            # redeclaring or calling the linker spelling would discard that ABI.
            resource_result = self._project_resource_position(declaration.name, signature.return_type, result=True)
            parameter_names = self._types.parameter_names(declaration.parameter_semantics)
            bound_parameter, bound_constant, variadic_parameters, variadic_arguments = self._project_variadic(
                declaration, parameter_names
            )
            owned_output = self._project_owned_output(declaration, parameter_names)
            copied_input = self._project_copied_input(declaration, parameter_names)
            copied_result = self._project_copied_result(declaration, parameter_names)
            borrowed_owner = self._state.borrowed_results.get(declaration.name)
            borrowed_owner_index = -1
            if borrowed_owner is not None:
                if not resource_result or self._state.resources[resource_result].ownership != "reference-counted":
                    raise NativeImportError("borrowed-results requires a reference-counted result")
                if declaration.returned_ownership not in ("unspecified", "cf_not_retained"):
                    raise NativeImportError("borrowed-results contradicts SDK retained ownership")
                for index, parameter_name in enumerate(parameter_names):
                    if parameter_name == borrowed_owner:
                        owner_resource = self._project_resource_position(
                            f"{declaration.name}.{parameter_names[index]}", signature.parameters[index], consume=False
                        )
                        if not owner_resource or self._state.resources[owner_resource].ownership != "reference-counted":
                            raise NativeImportError(
                                "borrowed-results owner must be a borrowed reference-counted parameter"
                            )
                        borrowed_owner_index = index
                if borrowed_owner_index < 0:
                    raise NativeImportError("borrowed-results names an unknown owner parameter")
                self._state.borrowed_results.pop(declaration.name)
            if (declaration.returned_ownership != "unspecified" and not resource_result) or any(
                parameter.cf_consumed or parameter.ns_consumed for parameter in declaration.parameter_semantics
            ):
                raise NativeImportError("annotated native ownership requires managed native lowering")
            if resource_result and borrowed_owner is None:
                if self._state.resources[resource_result].storage:
                    raise NativeImportError("inline resources require checked initializers, not owned pointer results")
                if self._state.resources[
                    resource_result
                ].ownership == "unique" and not self._types.resource_pointer_accepts(
                    self._state.resource_types[resource_result], signature.return_type
                ):
                    raise NativeImportError("unique resource result has incompatible pointer qualifiers")
                if declaration.returned_ownership not in ("unspecified", "cf_retained"):
                    raise NativeImportError(
                        "resource result contradicts owned ownership; borrowed results require an owner"
                    )
                if (
                    declaration.name not in self._state.owned_results
                    and declaration.returned_ownership != "cf_retained"
                ):
                    raise NativeImportError("resource result requires owned-results or SDK retained ownership")
                self._state.owned_results.discard(declaration.name)
            parameters = []
            borrows = []
            resource_parameters = []
            callbacks = self._callback_importer.project_callbacks(declaration)
            if copied_input and (
                callbacks
                or owned_output
                or copied_result
                or resource_result
                or declaration.name in self._state.realtime
                or variadic_arguments
            ):
                raise NativeImportError(
                    "copied-inputs cannot combine callbacks, other result mappings or realtime calls"
                )
            if copied_result and (
                callbacks
                or owned_output
                or resource_result
                or declaration.name in self._state.realtime
                or variadic_arguments
            ):
                raise NativeImportError(
                    "copied-results does not support callbacks, other owned results, variadic, or realtime calls"
                )
            if variadic_arguments and (
                callbacks or owned_output or resource_result or declaration.name in self._state.realtime
            ):
                raise NativeImportError(
                    "variadic-calls does not support callbacks, owned outputs/results, or realtime calls"
                )
            if owned_output and (callbacks or declaration.name in self._state.realtime):
                raise NativeImportError("owned-outputs does not support callbacks or realtime calls")
            callback_parameters = {projection.parameter_index: projection for projection in callbacks}
            callback_contexts = {projection.context_index for projection in callbacks if projection.context_index >= 0}
            callback_contexts.update(
                position for projection in callbacks for position in getattr(projection, "registration_contexts", ())
            )
            transparent = []
            for index, (native, _) in enumerate(
                zip(signature.parameters, declaration.parameter_semantics, strict=True)
            ):
                name = parameter_names[index]
                key = f"{declaration.name}.{name}"
                if owned_output and owned_output.hides(index):
                    parameters.append(ast.Param(type=ast.TypeExpr(base="void", pointer_depth=1), name=name))
                    resource_parameters.append("")
                    borrows.append(False)
                    transparent.append(False)
                    continue
                resource_parameter = self._project_resource_position(key, native)
                if resource_parameter:
                    if self._state.resources[
                        resource_parameter
                    ].ownership == "unique" and not self._types.resource_pointer_accepts(
                        native, self._state.resource_types[resource_parameter]
                    ):
                        raise NativeImportError("unique resource parameter has incompatible pointer qualifiers")
                    if key not in self._state.resource_borrows:
                        raise NativeImportError(f"resource parameter {key} requires borrowed-parameters")
                    self._state.resource_borrows.remove(key)
                resource_parameters.append(resource_parameter)
                member = self._transparent_union_member(native)
                transparent.append(member is not None)
                parameters.append(
                    ast.Param(
                        type=ast.TypeExpr(base=callback_parameters[index].interface)
                        if index in callback_parameters and not callback_parameters[index].field
                        else self._types.resource_call_type(native, resource_parameter)
                        if resource_parameter
                        else self._types.call_type(native if member is None else member, parameter=True),
                        name=name,
                    )
                )
                borrowed = key in self._state.borrows
                if borrowed:
                    projected = parameters[-1].type
                    # A declaration is a trusted lifetime promise, not permission
                    # to mutate managed storage or borrow pointer-containing graphs.
                    scalar = native
                    while isinstance(scalar, (NativeAlias, NativeQualifiedType)):
                        scalar = scalar.underlying
                    if isinstance(scalar, NativePointer):
                        scalar = scalar.pointee
                    while isinstance(scalar, (NativeAlias, NativeQualifiedType)):
                        scalar = scalar.underlying
                    if projected.pointer_depth != 1 or not projected.is_const or not isinstance(scalar, NativeBuiltin):
                        raise NativeImportError("read-only-borrows requires a const scalar pointer parameter")
                    self._state.borrows.remove(key)
                borrows.append(borrowed)
            if any(borrows[index] or resource_parameters[index] for index in callback_contexts):
                raise NativeImportError("callback context cannot also declare a borrow or resource mapping")
            if bound_parameter >= 0 and (borrows[bound_parameter] or resource_parameters[bound_parameter]):
                raise NativeImportError("variadic-calls selector cannot carry a resource or borrow mapping")
            if any(transparent) and (
                callbacks
                or owned_output
                or copied_input
                or copied_result
                or resource_result
                or any(borrows)
                or any(resource_parameters)
                or declaration.name in self._state.realtime
            ):
                raise NativeImportError(
                    "transparent-union parameters do not support callbacks, borrows, resources, "
                    "owned or copied results, or realtime calls"
                )
            parameters.extend(variadic_parameters)
            borrows.extend(False for _ in variadic_parameters)
            resource_parameters.extend("" for _ in variadic_parameters)
            transparent.extend(False for _ in variadic_parameters)
            visible = [
                index
                for index in range(len(parameters))
                if index != bound_parameter
                and index not in callback_contexts
                and not (owned_output and owned_output.hides(index))
            ]
            imported = ast.FunctionDecl(
                name=declaration.name,
                return_type=ast.TypeExpr(base="bool")
                if copied_input
                else ast.TypeExpr(base=owned_output.result_name)
                if owned_output
                else ast.TypeExpr(base="string" if copied_result.kind == "string" else "Bytes", is_nullable=True)
                if copied_result
                else self._types.resource_call_type(signature.return_type, resource_result),
                params=[parameters[index] for index in visible],
                body=None,
            )
            contract = NativeCallContract(
                tuple(
                    index in callback_parameters
                    or (
                        index < len(signature.parameters)
                        and not (copied_input and index == copied_input.input_index)
                        and self._types.call_nullability(signature.parameters[index]) == "nonnull"
                    )
                    for index in visible
                ),
                self._types.call_nullability(signature.return_type) == "nonnull",
                tuple(borrows[index] for index in visible),
                declaration.name in self._state.realtime,
                resource_parameters=tuple(resource_parameters[index] for index in visible),
                resource_result=resource_result,
                callbacks=callbacks,
                borrowed_result_owner=visible.index(borrowed_owner_index) if borrowed_owner_index >= 0 else -1,
                owned_output=owned_output,
                bound_parameter=bound_parameter,
                bound_constant=bound_constant,
                variadic_arguments=variadic_arguments,
                copied_result=copied_result,
                copied_input=copied_input,
                transparent_parameters=tuple(transparent[index] for index in visible),
            )
            if any(getattr(callback, "registration_contexts", ()) for callback in callbacks):
                # A stored C registration returns its managed registration; the
                # native status is consumed by the generated adapter.
                if borrowed_owner is not None or resource_result or len(callbacks) != 1:
                    raise NativeImportError("a stored C registration takes exactly one callback and no result mapping")
                token = ast.TypeExpr(
                    base="OwnedClosure",
                    generic_args=[
                        # CFunction<void, void*>, in the parser's exact callback spelling.
                        ast.TypeExpr(
                            base="__fn_ptr",
                            generic_args=[ast.TypeExpr(base="void"), ast.TypeExpr(base="void", pointer_depth=1)],
                        )
                    ],
                )
                imported.return_type = ast.TypeExpr(
                    base="CallbackContext", generic_args=[ast.TypeExpr(base=callbacks[0].interface), token]
                )
                scope_name = "scope"
                while any(parameter.name == scope_name for parameter in imported.params):
                    scope_name += "_"
                imported.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name=scope_name))
                contract = replace(
                    contract,
                    nonnull_parameters=(*contract.nonnull_parameters, True),
                    read_only_borrows=(*contract.read_only_borrows, False),
                    resource_parameters=(*contract.resource_parameters, ""),
                )
            if any(callback.one_shot for callback in callbacks):
                if borrowed_owner is not None:
                    raise NativeImportError("borrowed-results does not support one-shot callback registration")
                if len(callbacks) != 1:
                    raise NativeImportError("one-shot currently requires exactly one callback")
                request_type = ast.TypeExpr(
                    base="CallbackRequest", generic_args=[ast.TypeExpr(base=callbacks[0].interface)]
                )
                imported.return_type = (
                    request_type
                    if imported.return_type.base == "void"
                    else ast.TypeExpr(base="CallbackResult", generic_args=[imported.return_type, request_type])
                )
                scope_name = "scope"
                while any(parameter.name == scope_name for parameter in imported.params):
                    scope_name += "_"
                imported.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name=scope_name))
                contract = replace(
                    contract,
                    nonnull_parameters=(*contract.nonnull_parameters, True),
                    read_only_borrows=(*contract.read_only_borrows, False),
                    resource_parameters=(*contract.resource_parameters, ""),
                )
            if contract.realtime_safe and (resource_result or any(resource_parameters) or callbacks):
                raise NativeImportError("managed resource adapters are not realtime-safe")
            self._state.realtime.discard(declaration.name)
        elif isinstance(declaration, NativeGlobal):
            resource_global = ""
            if declaration.name in self._state.static_globals:
                resource_global = self._types.resource_name(declaration.value_type)
                if not resource_global or self._state.resources[resource_global].ownership != "reference-counted":
                    raise NativeImportError("static-globals requires reference-counted resource globals")
                if not declaration.read_only:
                    raise NativeImportError("static-globals requires read-only SDK storage")
                contract = NativeCallContract(
                    resource_result=resource_global,
                    nonnull_return=self._types.call_nullability(declaration.value_type) == "nonnull",
                )
                self._state.static_globals.remove(declaration.name)
            native = declaration.value_type
            while isinstance(native, (NativeAlias, NativeQualifiedType)):
                native = native.underlying
            object_global = self._state.origin.language == "objective-c" and isinstance(native, NativeObjectiveCObject)
            if declaration.name in self._state.main_thread_globals:
                if not object_global:
                    raise NativeImportError("main-thread-globals requires Objective-C object globals")
                contract = NativeCallContract(executor="main")
                self._state.main_thread_globals.remove(declaration.name)
            if object_global and not declaration.read_only and contract is None:
                raise NativeImportError("Mutable Objective-C object globals require managed storage lowering")
            projected = (
                self._types.resource_call_type(declaration.value_type)
                if resource_global
                else self._types.objective_c_type(declaration.value_type, read_only_slot=True)
                if object_global
                else self._types.abi_scalar(declaration.value_type)
                if self._state.origin.language == "objective-c"
                else self._types.type(declaration.value_type)
            )
            imported = ast.VarDeclStmt(
                type=replace(
                    projected,
                    is_extern=True,
                    is_const=projected.is_const
                    or (
                        declaration.read_only
                        and not object_global
                        and not resource_global
                        and not isinstance(native, NativePointer)
                    ),
                ),
                name=declaration.name,
                initializer=None,
            )
        elif isinstance(declaration, NativeConstant):
            native = declaration.value_type
            while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
                native = native.underlying
            raw = declaration.decimal_value + (
                "U" if isinstance(native, NativeBuiltin) and native.signedness == "unsigned" else ""
            )
            imported = ast.VarDeclStmt(
                type=replace(
                    self._types.abi_scalar(declaration.value_type)
                    if self._state.origin.language == "objective-c"
                    else self._types.type(declaration.value_type),
                    is_const=True,
                ),
                name=declaration.name,
                initializer=ast.IntLiteral(value=int(declaration.decimal_value), raw=raw),
            )
        elif isinstance(declaration, NativePointerConstant):
            if self._state.origin.language != "c":
                raise NativeImportError("native pointer constants require C header visibility")
            # The included SDK owns the value expression. Keep its typed name;
            # the decimal address is semantic identity, never an initializer.
            imported = ast.VarDeclStmt(
                type=replace(self._types.type(declaration.value_type), is_extern=True),
                name=declaration.name,
                initializer=None,
            )
        elif isinstance(declaration, NativeStringConstant):
            # The C use names the macro, whose literal decays to `const char*`:
            # the same projection, and the same read-only protection, as an SDK
            # `const char* const` global.
            pointee = declaration.value_type.pointee if isinstance(declaration.value_type, NativePointer) else None
            if (
                not isinstance(pointee, NativeBuiltin)
                or pointee.name != "char"
                or not pointee.qualifiers.is_const
                or declaration.value_type.qualifiers.is_const
            ):
                raise NativeImportError("native string constant requires its literal's const char pointer")
            if self._state.origin.language == "objective-c":
                raise NativeImportError("Objective-C string constants require adapter lowering")
            imported = ast.VarDeclStmt(
                type=replace(self._types.type(declaration.value_type), is_extern=True),
                name=declaration.name,
                initializer=None,
            )
        elif isinstance(declaration, NativeTypedef):
            if declaration.name in self._state.resources:
                return
            self._types.type(
                NativeAlias(
                    name=declaration.name,
                    underlying=declaration.underlying,
                    qualifiers=NativeQualifiers(nullability="unannotated"),
                )
            )
            release = self._state.unmanaged_handles.get(declaration.name)
            if release:
                imported = self._state.declarations.get((str(self._state.origin), declaration.name))
                if not isinstance(imported, ast.TypedefDecl):
                    raise NativeImportError(
                        f"unmanaged-handles.{declaration.name} requires a selected record-pointer typedef that is not a resource"
                    )
                imported.source_file.unmanaged_release = release
            return
        elif isinstance(declaration, NativeRecordDeclaration):
            if declaration.name in self._state.resources:
                return
            self._types.type(declaration.record_type)
            return
        elif isinstance(declaration, NativeObjectiveCMethod):
            self._objc.import_objective_c_method(declaration)
            return
        else:
            raise NativeImportError("selected native records require native-type lowering")
        self._types.add(
            declaration.name,
            imported,
            self._types.declaration_identity(declaration),
            read_only=isinstance(declaration, (NativeStringConstant, NativePointerConstant))
            or (isinstance(declaration, NativeGlobal) and (declaration.read_only or contract is not None)),
            call_contract=contract,
            value_only=isinstance(declaration, NativePointerConstant),
        )
        if isinstance(declaration, NativeFunction):
            self._import_resource_output(declaration, imported)
