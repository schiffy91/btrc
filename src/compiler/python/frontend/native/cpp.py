"""C++ declaration import owner."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ...abi.native_generated import (
    NativeAlias,
    NativeBuiltin,
    NativeConstant,
    NativeCxxClass,
    NativeCxxMethod,
    NativeEnumType,
    NativePointer,
    NativeQualifiedType,
    NativeRecordDeclaration,
    NativeRecordType,
)
from ...syntax.ast import generated as ast
from .models import (
    NativeCallContract,
    NativeCopiedResult,
    NativeCxxProjection,
    NativeGeneratedSource,
    NativeImportError,
    NativeRecordInput,
    NativeRecordInputField,
)

if TYPE_CHECKING:
    from .state import NativeBindingState
    from .types import NativeTypeImporter


class CppNativeImporter:
    """Import C++ bindings: constants, class owners and value records."""

    def __init__(self, state: NativeBindingState, types: NativeTypeImporter) -> None:
        self._state = state
        self._types = types

    def import_cxx_binding(self, binding, header):
        """C++ bindings publish opaque owners, owner-bound views and scoped constants only."""
        if binding.callbacks or binding.record_snapshots or binding.string_views or binding.variadic_calls:
            raise NativeImportError("C++ bindings support resources, initializers, copied strings and constants")
        self._prepare_cxx_resources(binding, header)
        for declaration in header.exports:
            if isinstance(declaration, NativeConstant):
                self._import_cxx_constant(declaration)
            elif not isinstance(declaration, (NativeCxxClass, NativeCxxMethod, NativeRecordDeclaration)):
                raise NativeImportError("C++ header declarations require opaque class, method or constant lowering")
        if self._state.borrows:
            raise NativeImportError(
                f"read-only-borrows names unknown method parameter: {sorted(self._state.borrows)[0]}"
            )

    def _import_cxx_constant(self, declaration):
        """A scoped C++ constant is visible under its `::`-joined identifier with its underlying scalar type."""
        name = declaration.name.replace("::", "_")
        if any(existing == name for _, existing in self._state.declarations) or any(
            value.name == name for value in self._state.input_classes
        ):
            raise NativeImportError(f"C++ constant {declaration.name} projects to an occupied name {name!r}")
        native = declaration.value_type
        while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
            native = native.underlying
        raw = declaration.decimal_value + (
            "U" if isinstance(native, NativeBuiltin) and native.signedness == "unsigned" else ""
        )
        imported = ast.VarDeclStmt(
            type=replace(self._types.abi_scalar(declaration.value_type), is_const=True),
            name=name,
            initializer=ast.IntLiteral(value=int(declaration.decimal_value), raw=raw),
        )
        self._types.add(name, imported, ("c++-constant", declaration.name, declaration.decimal_value), read_only=True)

    def _prepare_cxx_resources(self, binding, header):
        """Authenticate opaque C++ owners before projecting any callable surface.

        Published document owners have no mutation entry point. Value views
        carry their originating owner, rather than acquiring a new native
        lifetime or deriving ownership from the immediately preceding view.
        """
        exports = {declaration.name: declaration for declaration in header.exports}
        resources = {resource.name: resource for resource in binding.resources}
        classes = {}
        self._state.layouts = {record.identity: record for record in header.records}
        for resource in binding.resources:
            declaration = exports.get(resource.name)
            if not isinstance(declaration, NativeCxxClass) or not declaration.record_type.complete:
                raise NativeImportError(f"C++ resource {resource.name}: expected a complete selected SDK class")
            if not declaration.public_destructor:
                raise NativeImportError(f"C++ resource {resource.name}: a public nondeleted destructor is required")
            if resource.ownership == "unique":
                if not declaration.default_constructor:
                    raise NativeImportError("C++ unique resource requires an available public default constructor")
                if resource.constructor != "default" or resource.release != "delete":
                    raise NativeImportError("C++ unique resource requires checked default/delete lifetime")
            elif resource.ownership == "owner-bound-value":
                if not declaration.trivially_copyable or not declaration.trivially_destructible:
                    raise NativeImportError("C++ owner-bound values require trivial copy and destruction")
                if resource.owner not in resources or resources[resource.owner].ownership != "unique":
                    raise NativeImportError("C++ value requires a selected unique originating owner")
            else:
                raise NativeImportError("unsupported C++ resource lifetime")
            if declaration.record_type.identity in classes:
                raise NativeImportError("one SDK C++ class cannot declare multiple managed resources")
            classes[declaration.record_type.identity] = resource
            self._types.add(
                resource.alias,
                ast.ClassDecl(
                    name=resource.alias,
                    is_abstract=True,
                    members=[
                        ast.MethodDecl(name="close", return_type=ast.TypeExpr(base="void"), access="public"),
                        ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
                    ]
                    if resource.ownership == "unique"
                    else [],
                ),
                ("c++-resource", declaration, resource),
                type_spelling="void*",
                resource=resource,
            )
        factories = {factory.function: factory for factory in binding.initializers}
        selected = {
            f"{resource.name}::{method}": resource for resource in binding.resources for method in resource.methods
        }
        selected.update({name: resources[factory.resource] for name, factory in factories.items()})
        copies = {function: (kind, owner) for function, kind, owner, _, _ in binding.copied_results}
        for name, resource in selected.items():
            method = exports.get(name)
            if not isinstance(method, NativeCxxMethod) or method.receiver != resource.name:
                raise NativeImportError(f"C++ method {name}: expected its selected SDK receiver")
            factory = factories.get(name)
            if method.signature.variadic or any(
                item.cf_consumed or item.ns_consumed for item in method.parameter_semantics
            ):
                raise NativeImportError("C++ methods require fixed, non-consuming SDK parameters")
            if not factory and not method.const_method:
                raise NativeImportError("published C++ owners and views expose only const traversal methods")
            root = resource if resource.ownership == "unique" else resources[resource.owner]
            parameters, borrows = [], []
            names = self._types.parameter_names(method.parameter_semantics)
            for index, native in enumerate(method.signature.parameters):
                path = f"{method.name.removesuffix('()')}.{names[index]}"
                pointer = self._types.unqualified_native(native)
                if isinstance(pointer, NativePointer):
                    pointee = self._types.unqualified_native(pointer.pointee)
                    if (
                        not self._types.native_is_const(pointer.pointee)
                        or not isinstance(pointee, NativeBuiltin)
                        or pointee.name not in {"void", "char", "unsigned char"}
                        or path not in binding.read_only_borrows
                    ):
                        raise NativeImportError("C++ pointer inputs require explicit read-only byte borrows")
                    projected = ast.TypeExpr(base=pointee.name, pointer_depth=1, is_const=True)
                    self._state.borrows.discard(path)
                    borrows.append(True)
                else:
                    projected = replace(self._types.abi_scalar(native), is_const=False)
                    borrows.append(False)
                parameters.append(ast.Param(name=names[index], type=projected))
            native_result = self._types.unqualified_native(method.signature.return_type)
            record = None
            result_resource = ""
            copied = None
            if factory:
                if resource.ownership != "unique" or method.const_method:
                    raise NativeImportError("C++ factory requires its private mutable document receiver")
                record = self._cxx_result_record(native_result, binding, exports, factory.result + "Status")
                status_native = next(
                    (
                        field.field_type
                        for field in self._state.layouts[native_result.identity].fields
                        if field.name == factory.status_field
                    ),
                    None,
                )
                success = exports.get(factory.success)
                status_enum = self._types.unqualified_native(status_native) if status_native else None
                if (
                    not isinstance(status_enum, NativeEnumType)
                    or not isinstance(success, NativeConstant)
                    or success.enum_identity != status_enum.identity
                ):
                    raise NativeImportError("C++ initializer success must belong to exactly the SDK status field enum")
                return_type = ast.TypeExpr(base=factory.result)
                self._cxx_value_class(
                    factory.result,
                    (
                        NativeRecordInputField("called", ast.TypeExpr(base="bool")),
                        NativeRecordInputField("status", ast.TypeExpr(base=record.name)),
                        NativeRecordInputField(
                            "value", ast.TypeExpr(base=resource.alias, is_nullable=True, pointer_depth=1)
                        ),
                    ),
                )
            elif isinstance(native_result, NativeRecordType):
                target = classes.get(native_result.identity)
                if target is None or target.ownership != "owner-bound-value" or target.owner != root.name:
                    raise NativeImportError("C++ returned views must retain exactly the same originating owner")
                result_resource = target.alias
                return_type = ast.TypeExpr(base=target.alias)
            elif isinstance(native_result, NativePointer):
                key = name.removesuffix("()")
                pointee = self._types.unqualified_native(native_result.pointee)
                if (
                    copies.pop(key, None) != ("string", "self")
                    or not self._types.native_is_const(native_result.pointee)
                    or not isinstance(pointee, NativeBuiltin)
                    or pointee.name != "char"
                ):
                    raise NativeImportError("C++ pointer results require checked receiver-owned string copying")
                copied = NativeCopiedResult("string", -1)
                return_type = ast.TypeExpr(base="string", is_nullable=True, pointer_depth=1)
            else:
                return_type = replace(self._types.abi_scalar(method.signature.return_type), is_const=False)
            projection = NativeCxxProjection(
                method,
                resource.alias,
                root.alias,
                record,
                factory.result if factory else "",
                factory.success if factory else "",
                factory.status_field if factory else "",
            )
            contract = NativeCallContract(
                read_only_borrows=tuple(borrows),
                resource_result=result_resource,
                copied_result=copied,
                cxx_method=projection,
            )
            owner = self._state.declarations[(str(self._state.origin), resource.alias)]
            if method.method_name in owner.source_file.methods:
                raise NativeImportError("ambiguous C++ method source projection")
            owner.source_file.methods[method.method_name] = contract
            owner.members.append(
                ast.MethodDecl(
                    access="class" if factory else "public",
                    name=method.method_name,
                    return_type=return_type,
                    params=parameters,
                )
            )
        if copies:
            raise NativeImportError("C++ copied-results names a method without a copied pointer result")

    def _cxx_value_class(self, name, fields):
        if any(key[1] == name for key in self._state.declarations) or any(
            item.name == name for item in self._state.input_classes
        ):
            raise NativeImportError(f"conflicting C++ copied result class {name!r}")
        self._state.input_classes.append(
            ast.ClassDecl(
                name=name,
                source_file=NativeGeneratedSource(self._state.origin),
                members=[ast.FieldDecl(access="public", name=field.name, type=field.value_type) for field in fields],
            )
        )

    def _cxx_result_record(self, native, binding, exports, name):
        if not isinstance(native, NativeRecordType) or native.opaque or native.identity not in self._state.layouts:
            raise NativeImportError("C++ factory result requires an explicitly selected scalar SDK record")
        selected = next(
            (
                exports[item]
                for item in binding.owned_records
                if isinstance(exports.get(item), NativeCxxClass)
                and exports[item].record_type.identity == native.identity
            ),
            None,
        )
        if selected is None or not selected.trivially_copyable or not selected.trivially_destructible:
            raise NativeImportError("C++ factory result requires a trivial selected scalar SDK record")
        layout = self._state.layouts[native.identity]
        if not layout.fields:
            raise NativeImportError("C++ factory result requires nonempty public scalar fields")
        fields = tuple(
            NativeRecordInputField(field.name, replace(self._types.abi_scalar(field.field_type), is_const=False))
            for field in layout.fields
        )
        self._cxx_value_class(name, fields)
        return NativeRecordInput(name, selected.name, fields, by_value=True)
