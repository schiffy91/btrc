"""Native type projection and the declaration table every language owner shares."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ...abi.native_generated import (
    NativeAlias,
    NativeArrayType,
    NativeBuiltin,
    NativeEnumType,
    NativeFunction,
    NativeFunctionType,
    NativeGlobal,
    NativeObjectiveCBlock,
    NativeObjectiveCObject,
    NativePointer,
    NativePointerConstant,
    NativeQualifiedType,
    NativeQualifiers,
    NativeRecordType,
    NativeStringConstant,
)
from ...syntax.ast import generated as ast
from ..packages import IncludeResolutionError
from .models import (
    NativeCallContract,
    NativeGeneratedSource,
    NativeHeaderSource,
    NativeImportError,
)

if TYPE_CHECKING:
    from .state import NativeBindingState


class NativeTypeImporter:
    """Project native types into BTRC types and own the imported declaration table.

    Every language owner retains this one. It projects C types and the
    Objective-C object types a C record or callback can carry, registers
    the declarations those types name, and selects one declaration per
    name across bindings.
    """

    def __init__(self, state: NativeBindingState) -> None:
        self._state = state

    def realtime_scalar(self, native):
        scalar = self.unqualified_native(native)
        if isinstance(scalar, NativeEnumType):
            scalar = self.unqualified_native(scalar.underlying)
        return isinstance(scalar, NativeBuiltin) and scalar.name in {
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
        }

    def _realtime_pod(self, native, seen=()):
        if self.resource_name(native):
            return False
        value = self.unqualified_native(native)
        if isinstance(value, (NativeBuiltin, NativeEnumType)):
            return True
        if isinstance(value, NativePointer):
            return self._realtime_pod(value.pointee, seen)
        if isinstance(value, NativeArrayType):
            return (
                value.count is not None
                and value.count.isdecimal()
                and int(value.count) > 0
                and self._realtime_pod(value.element, seen)
            )
        if isinstance(value, NativeRecordType):
            if value.identity in seen:
                return True
            record = self._state.layouts.get(value.identity)
            return record is not None and all(
                self._realtime_pod(field.field_type, (*seen, value.identity)) for field in record.fields
            )
        return False

    def realtime_parameter(self, native):
        value = self.unqualified_native(native)
        if isinstance(value, (NativeBuiltin, NativeEnumType)):
            return self.call_type(native, parameter=True)
        if isinstance(value, NativePointer):
            pointee = self.unqualified_native(value.pointee)
            if isinstance(pointee, (NativeBuiltin, NativeEnumType, NativeRecordType)) and self._realtime_pod(native):
                return self.call_type(native, parameter=True)
        raise NativeImportError("realtime callback arguments require SDK scalar or POD data-pointer types")

    def realtime_native_spelling(self, native):
        if isinstance(native, NativeQualifiedType):
            return self.realtime_native_spelling(native.underlying)
        prefix = "const " if native.qualifiers.is_const else ""
        if isinstance(native, NativePointer):
            return self.realtime_native_spelling(native.pointee) + "*" + (" const" if prefix else "")
        if isinstance(native, NativeRecordType) and native.tag_name:
            return f"{prefix}{native.record_kind} {native.tag_name}"
        return prefix + self.block_type_spelling(native)

    def owned_output_class(self, result_name, status_type, resource, offset=None):
        """The generated class an owning output returns: its status, the adopted resource and any offset."""
        if any(name == result_name for _, name in self._state.declarations) or any(
            value.name == result_name for value in self._state.input_classes
        ):
            raise NativeImportError(f"conflicting owned-output result class {result_name!r}")
        self._state.input_classes.append(
            ast.ClassDecl(
                name=result_name,
                members=[
                    ast.FieldDecl(access="public", name="status", type=status_type),
                    ast.FieldDecl(
                        access="public",
                        name="value",
                        type=ast.TypeExpr(base=resource, is_nullable=True, pointer_depth=1),
                    ),
                    *(
                        [ast.FieldDecl(access="public", name=offset.field, type=ast.TypeExpr(base="int"))]
                        if offset
                        else []
                    ),
                ],
                source_file=NativeGeneratedSource(self._state.origin),
            )
        )

    def dispatch_receiver(self, native, record):
        """A slot's receiver argument takes a pointer to the dispatching object."""
        pointer = self.unqualified_native(native)
        pointee = self.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return isinstance(pointee, NativeRecordType) and pointee.identity == record.identity

    def block_type_spelling(self, native):
        while isinstance(native, NativeQualifiedType):
            native = native.underlying
        if isinstance(native, (NativeBuiltin, NativeAlias)):
            return native.name
        if isinstance(native, NativeObjectiveCObject):
            # The SDK's own type arguments, so a generated implementation
            # matches its declaration although BTRC erases them.
            arguments = (
                f"<{', '.join(self.block_type_spelling(value) for value in native.type_arguments)}>"
                if native.type_arguments
                else ""
            )
            return f"{native.name}{arguments}*" if native.name and native.name != "id" else "id"
        if isinstance(native, NativeEnumType) and native.name:
            return f"enum {native.name}"
        raise NativeImportError("anonymous native block scalar requires a named SDK type")

    def resource_pointer_accepts(self, target, source):
        target = self.unqualified_native(target)
        source = self.unqualified_native(source)
        if not isinstance(target, NativePointer) or not isinstance(source, NativePointer):
            return False
        target_value = self.unqualified_native(target.pointee)
        source_value = self.unqualified_native(source.pointee)
        if self.native_is_const(source.pointee) and not self.native_is_const(target.pointee):
            return False
        return (isinstance(target_value, NativeBuiltin) and target_value.name == "void") or (
            isinstance(target_value, NativeRecordType)
            and isinstance(source_value, NativeRecordType)
            and target_value.identity == source_value.identity
        )

    def native_is_const(self, value):
        while True:
            if value.qualifiers.is_const:
                return True
            if not isinstance(value, (NativeAlias, NativeQualifiedType)):
                return False
            value = value.underlying

    def resource_name(self, native):
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            if (
                isinstance(native, NativeAlias)
                and native.name in self._state.resources
                and isinstance(self.unqualified_native(native), NativePointer)
            ):
                return native.name
            native = native.underlying
        if isinstance(native, NativePointer):
            pointee = self.unqualified_native(native.pointee)
            if isinstance(pointee, NativeRecordType):
                return self._state.resource_records.get(pointee.identity, "")
        elif isinstance(native, NativeRecordType) and native.identity in self._state.resource_records:
            raise NativeImportError("unique record resource requires pointer use, not by-value storage")
        return ""

    def resource_call_type(self, native, name=None):
        name = name or self.resource_name(native)
        if not name:
            return self.call_type(native)
        current = native
        while isinstance(current, (NativeAlias, NativeQualifiedType, NativePointer)):
            if current.qualifiers.is_volatile or current.qualifiers.is_restrict:
                raise NativeImportError("resource qualifiers require managed native lowering")
            current = current.pointee if isinstance(current, NativePointer) else current.underlying
        nullable = self.call_nullability(native) != "nonnull"
        return ast.TypeExpr(base=name, is_nullable=nullable, pointer_depth=int(nullable))

    def unqualified_native(self, value):
        while isinstance(value, (NativeAlias, NativeQualifiedType)):
            value = value.underlying
        return value

    def layout_identity(self, record):
        return (
            record.record_kind,
            record.transparent_union,
            record.size_bits,
            record.alignment_bits,
            tuple(
                (
                    field.name,
                    self.type_identity(field.field_type),
                    field.offset_bits,
                    field.is_anonymous,
                    field.is_bitfield,
                    field.width_bits,
                )
                for field in record.fields
            ),
        )

    def coalesce(self):
        """Keep all visibility owners, but select one checked semantic declaration."""
        selected = {}
        for key, declaration in self._state.declarations.items():
            name = key[1]
            if isinstance(declaration, ast.ClassDecl) and declaration.source_file.language == "objective-c":
                current = self._state.interfaces.get(name)
                ancestors = []
                while current is not None and current.superclass:
                    current = self._state.interfaces[self._state.interface_names[current.superclass]]
                    ancestors.append(current.name)
                if name != "id":
                    ancestors.append("id")
                declaration.source_file.native_ancestors = tuple(ancestors)
            if name not in selected:
                selected[name] = key
                continue
            previous_key = selected[name]
            previous = self._state.declarations[previous_key]
            origin = declaration.source_file
            previous_origin = previous.source_file
            shared_c_record = (
                isinstance(previous, ast.StructDecl)
                and isinstance(declaration, ast.StructDecl)
                and bool(previous.fields)
                and bool(declaration.fields)
                and {previous_origin.language, origin.language} == {"c", "objective-c"}
            )
            if (
                type(previous) is not type(declaration)
                or self._state.native_types[previous_key] != self._state.native_types[key]
                or previous_origin.type_spelling != origin.type_spelling
                or previous_origin.read_only != origin.read_only
                or previous_origin.value_only != origin.value_only
                or previous_origin.call_contract != origin.call_contract
                or previous_origin.resource != origin.resource
                or (previous_origin.language != origin.language and not shared_c_record)
                or (
                    isinstance(declaration, ast.StructDecl)
                    and previous.fields
                    and declaration.fields
                    and previous_origin.field_contracts != origin.field_contracts
                )
            ):
                raise IncludeResolutionError(
                    f"{origin}: conflicting native declaration {name!r} also imported by {previous_origin}"
                )
            if shared_c_record:
                # Layout identity was checked across SDK reads above. When C
                # also owns the complete record, use that SDK type in both
                # translation units, not an Objective-C-only value projection.
                if origin.language == "c":
                    previous_origin.coalesced = True
                    selected[name] = key
                else:
                    origin.coalesced = True
                continue
            if isinstance(declaration, ast.ClassDecl) and origin.language == "objective-c":
                self._merge_objective_c_methods(previous, declaration)
                origin.coalesced = True
                continue
            if isinstance(declaration, ast.ClassDecl) and origin.resource is not None:
                previous_origin.native_ancestors = tuple(
                    dict.fromkeys((*previous_origin.native_ancestors, *origin.native_ancestors))
                )
                origin.native_ancestors = previous_origin.native_ancestors
            # Prefer selected record fields to an opaque parameter type,
            # retaining both modules' pre-analysis visibility owners.
            if isinstance(declaration, ast.StructDecl) and (
                (previous.is_forward and not declaration.is_forward) or (not previous.fields and declaration.fields)
            ):
                previous_origin.coalesced = True
                selected[name] = key
            else:
                origin.coalesced = True

    def _merge_objective_c_methods(self, previous, declaration):
        origin = declaration.source_file
        selected = previous.source_file
        for name, method in origin.methods.items():
            if name in selected.methods and selected.methods[name] != method:
                raise IncludeResolutionError(
                    f"{origin}: conflicting native declaration {declaration.name!r}, method {name!r}, also imported by {selected}"
                )
        previous.members.extend(member for member in declaration.members if member.name not in selected.methods)
        selected.methods.update(origin.methods)
        selected.headers = tuple(dict.fromkeys((*selected.headers, *origin.headers)))

    def add(
        self,
        name,
        declaration,
        native_type=None,
        type_spelling="",
        read_only=False,
        call_contract=None,
        resource=None,
        value_only=False,
        objective_c_protocol=False,
    ):
        key = (str(self._state.origin), name)
        if key in self._state.declarations:
            previous = self._state.declarations[key]
            if (
                self._state.native_types.get(key) != native_type
                or type(previous) is not type(declaration)
                or previous.source_file.type_spelling != type_spelling
                or previous.source_file.read_only != read_only
                or previous.source_file.value_only != value_only
                or previous.source_file.call_contract != call_contract
                or previous.source_file.resource != resource
                or previous.source_file.objective_c_protocol != objective_c_protocol
            ):
                raise NativeImportError(f"conflicting native declaration {name!r}")
            return
        declaration.source_file = NativeHeaderSource(
            str(self._state.origin),
            self._state.origin.header,
            type_spelling,
            read_only,
            call_contract,
            language=self._state.origin.language,
            resource=resource,
            value_only=value_only,
            objective_c_protocol=objective_c_protocol,
        )
        self._state.declarations[key] = declaration
        self._state.native_types[key] = native_type

    def _qualify(self, projected, native, *, call_boundary=False):
        qualifiers = native.qualifiers
        if (
            qualifiers.is_restrict
            or qualifiers.is_volatile
            or (not call_boundary and qualifiers.nullability != "unannotated")
        ):
            raise NativeImportError("native qualifier requires native-type lowering; refusing a lossy projection")
        qualified_type = native
        while isinstance(qualified_type, (NativeAlias, NativeQualifiedType)):
            qualified_type = qualified_type.underlying
        handle_record = (
            self._without_spelling_wrappers(qualified_type.pointee)
            if isinstance(qualified_type, NativePointer)
            else None
        )
        # Preserve the SDK typedef: const qualifies its handle slot, not the
        # opaque pointee. Unnamed/layered native pointers remain unsupported.
        handle_alias = (
            isinstance(native, NativeAlias)
            and projected.base == native.name
            and projected.pointer_depth == 0
            and isinstance(handle_record, NativeRecordType)
            and not handle_record.complete
        )
        if (
            qualifiers.is_const
            and not handle_alias
            and not isinstance(qualified_type, (NativeBuiltin, NativeRecordType, NativeEnumType))
        ):
            raise NativeImportError("pointer/alias const requires native-type lowering; refusing a lossy projection")
        return replace(projected, is_const=projected.is_const or qualifiers.is_const)

    def type_identity(self, native):
        # Typedef and spelling layers do not create new C types. Peel only
        # layers that add no qualifiers; retain all pointer/record identities
        # and qualification boundaries rather than comparing storage size.
        while (
            isinstance(native, (NativeAlias, NativeQualifiedType)) and native.qualifiers == native.underlying.qualifiers
        ):
            native = native.underlying
        identity = (type(native), native.qualifiers)
        if isinstance(native, NativeBuiltin):
            return (*identity, native.name, native.bits, native.alignment_bits, native.signedness)
        if isinstance(native, NativeRecordType):
            # Opaque describes this use of the record, not a distinct C type.
            return (*identity, native.identity, native.record_kind)
        if isinstance(native, NativeObjectiveCObject):
            return (
                *identity,
                native.identity,
                native.name,
                native.class_object,
                tuple(native.protocols),
                tuple(self.type_identity(argument) for argument in native.type_arguments),
            )
        if isinstance(native, NativePointer):
            return (*identity, self.type_identity(native.pointee))
        if isinstance(native, NativeObjectiveCBlock):
            return (*identity, self.type_identity(native.signature))
        if isinstance(native, NativeAlias):
            return (*identity, native.name, self.type_identity(native.underlying))
        if isinstance(native, NativeQualifiedType):
            return (*identity, self.type_identity(native.underlying))
        if isinstance(native, NativeFunctionType):
            return (
                *identity,
                native.variadic,
                native.calling_convention,
                self.type_identity(native.return_type),
                tuple(self.type_identity(parameter) for parameter in native.parameters),
            )
        if isinstance(native, NativeArrayType):
            return (*identity, native.count, self.type_identity(native.element))
        if isinstance(native, NativeEnumType):
            return (*identity, native.identity, self.type_identity(native.underlying))
        raise NativeImportError("unsupported native type identity")

    def _record(self, native, alias=""):
        key = (str(self._state.origin), native.identity)
        if key not in self._state.records:
            name = native.name or alias
            if not name:
                raise NativeImportError("anonymous native record requires a named typedef")
            # A complete SDK type can own storage even when imported through
            # a pointer. Its fields remain unavailable until explicitly read;
            # the included header, not a mirrored record, owns sizeof/alignment.
            declaration = ast.StructDecl(
                name=name, fields=[], is_forward=not native.complete, is_union=native.record_kind == "union"
            )
            spelling = f"{native.record_kind} {native.tag_name}" if native.tag_name else name
            self.add(name, declaration, (native.identity, native.record_kind), spelling)
            self._state.records[key] = declaration
        declaration = self._state.records[key]
        if not native.opaque and key not in self._state.expanded_records:
            layout = self._state.layouts[native.identity]
            if layout.record_kind != "struct" or layout.record_kind != native.record_kind:
                raise NativeImportError("native union values require native-type lowering")
            # Register the owner before walking fields so recursive pointers
            # share its identity without recursively copying its layout.
            declaration.is_forward = False
            self._state.expanded_records.add(key)
            for field in self._member_fields(layout):
                if self._managed_callback_signature(field.field_type):
                    self._state.record_private_fields.setdefault(native.identity, set()).add(field.name)
                if field.name in self._state.record_private_fields.get(native.identity, ()):
                    declaration.source_file.private_fields = True
                    continue
                if self._state.origin.language == "objective-c":
                    value_type = self._objective_c_value(field.field_type)
                    if value_type.is_const:
                        raise NativeImportError("Objective-C const record fields require initialization-only lowering")
                    declaration.fields.append(ast.FieldDef(name=field.name, type=value_type))
                    continue
                callback = self._callback_field(field.field_type)
                if callback is None:
                    projected = self._field_type(field.field_type)
                else:
                    projected, contract = callback
                    if any(contract.nonnull_parameters):
                        declaration.source_file.field_contracts[field.name] = contract
                declaration.fields.append(ast.FieldDef(name=field.name, type=projected))
        return ast.TypeExpr(base=declaration.name)

    def _member_fields(self, layout):
        """The named fields C code reaches through ``layout``.

        An anonymous struct or union member contributes its own fields to the
        enclosing record, as in ``rusage.ru_maxrss``. A bitfield has no
        projection yet and stays an error.
        """
        for field in layout.fields:
            if field.is_bitfield:
                raise NativeImportError("anonymous fields and bitfields require native-type lowering")
            if field.name and not field.is_anonymous:
                yield field
                continue
            inner = self.unqualified_native(field.field_type)
            if not isinstance(inner, NativeRecordType) or inner.identity not in self._state.layouts:
                raise NativeImportError("anonymous fields and bitfields require native-type lowering")
            yield from self._member_fields(self._state.layouts[inner.identity])

    def _managed_callback_signature(self, native):
        pointer = self.unqualified_native(native)
        signature = self.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return isinstance(signature, NativeFunctionType) and any(
            self.resource_name(value) for value in (signature.return_type, *signature.parameters)
        )

    def _callback_field(self, native):
        pointer = native
        while isinstance(pointer, (NativeAlias, NativeQualifiedType)):
            pointer = pointer.underlying
        if not isinstance(pointer, NativePointer):
            return None
        signature = pointer.pointee
        while isinstance(signature, (NativeAlias, NativeQualifiedType)):
            signature = signature.underlying
        if not isinstance(signature, NativeFunctionType):
            return None
        self.require_qualified_convention(signature)
        if self.call_nullability(native) == "nonnull":
            raise NativeImportError("nested native non-null contracts require native-type lowering")
        if signature.variadic:
            raise NativeImportError("variadic native callbacks require adapter lowering")
        if self.call_nullability(signature.return_type) == "nonnull":
            raise NativeImportError("native callback non-null results require adapter lowering")
        contract = NativeCallContract(
            tuple(self.call_nullability(value) == "nonnull" for value in signature.parameters)
        )
        projected = ast.TypeExpr(
            base="__fn_ptr",
            generic_args=[
                self.type(self._without_call_nullability(signature.return_type)),
                *(self.type(self._without_call_nullability(value, parameter=True)) for value in signature.parameters),
            ],
        )
        # Incoming callback arguments may have stronger guarantees than BTRC
        # requires. Keep that direction on the field: a read cannot erase it.
        current = native
        while True:
            projected = self._qualify(projected, current, call_boundary=True)
            if not isinstance(current, (NativeAlias, NativeQualifiedType)):
                break
            current = current.underlying
        return self._qualify(projected, signature), contract

    def _field_type(self, native):
        native = self._without_spelling_wrappers(self._without_nested_nullable(native))
        if isinstance(native, NativeArrayType):
            if native.count is None or not 0 < int(native.count) <= 2147483647:
                raise NativeImportError("native array field requires a positive representable fixed bound")
            element = self._field_type(native.element)
            if element.is_array:
                raise NativeImportError("multidimensional native array fields require native-type lowering")
            return self._qualify(
                replace(element, is_array=True, array_size=ast.IntLiteral(value=int(native.count), raw=native.count)),
                native,
            )
        return self.type(native)

    @staticmethod
    def require_qualified_convention(function) -> None:
        """Only the C convention is qualified; the reader reports the others."""
        if function.calling_convention != "c":
            raise NativeImportError(f"native calling convention '{function.calling_convention}' is not supported")

    def _without_spelling_wrappers(self, native):
        while isinstance(native, NativeQualifiedType):
            if native.qualifiers != native.underlying.qualifiers:
                raise NativeImportError("qualified native wrapper requires native-type lowering")
            native = native.underlying
        return native

    def type(self, native):
        if self.resource_name(native) or any(
            self.type_identity(native) == self.type_identity(resource_type)
            for resource_type in self._state.resource_types.values()
            if not isinstance(self.unqualified_native(resource_type.pointee), NativeBuiltin)
        ):
            raise NativeImportError("resource storage requires a checked managed call boundary")
        native = self._without_spelling_wrappers(native)
        if isinstance(native, NativeBuiltin):
            if native.name not in {
                "void",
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
                "float",
                "double",
            }:
                raise NativeImportError(f"unsupported native scalar {native.name!r}")
            projected = ast.TypeExpr(base="bool" if native.name in {"bool", "_Bool"} else native.name)
        elif isinstance(native, NativeAlias):
            original = (
                self._qualify(self._record(native.underlying, native.name), native.underlying)
                if isinstance(native.underlying, NativeRecordType)
                else self._enum(native.underlying, native.name)
                if isinstance(native.underlying, NativeEnumType)
                else self.type(native.underlying)
            )
            if original.base != native.name:
                self.add(
                    native.name,
                    ast.TypedefDecl(original=original, alias=native.name),
                    self.type_identity(native.underlying),
                )
            projected = ast.TypeExpr(base=native.name)
        elif isinstance(native, NativeEnumType):
            projected = self._enum(native)
        elif isinstance(native, NativePointer):
            pointee = self._without_spelling_wrappers(native.pointee)
            if isinstance(pointee, NativeFunctionType):
                function = pointee
                self.require_qualified_convention(function)
                if function.variadic:
                    raise NativeImportError("variadic native callbacks require adapter lowering")
                projected = ast.TypeExpr(
                    base="__fn_ptr",
                    generic_args=[self.type(function.return_type), *(self.type(t) for t in function.parameters)],
                )
                projected = self._qualify(projected, function)
            else:
                pointee = self.type(native.pointee)
                projected = replace(pointee, pointer_depth=pointee.pointer_depth + 1)
        elif isinstance(native, NativeRecordType):
            projected = self._record(native)
        else:
            raise NativeImportError(f"{type(native).__name__} requires native-type lowering")
        return self._qualify(projected, native)

    def _enum(self, native, alias=""):
        underlying = self.type(native.underlying)
        name = native.name or alias
        if not name:
            return self._qualify(underlying, native)
        self.add(
            name,
            ast.TypedefDecl(original=underlying, alias=name),
            ("native-enum", native.identity, self.type_identity(native.underlying)),
            type_spelling=f"enum {native.name}" if native.name else alias,
        )
        return self._qualify(ast.TypeExpr(base=name), native)

    def parameter_names(self, semantics):
        occupied = {parameter.name for parameter in semantics if parameter.name}
        names = []
        for index, parameter in enumerate(semantics):
            name = parameter.name
            if not name:
                name = f"argument{index}"
                while name in occupied:
                    name += "_"
                occupied.add(name)
            names.append(name)
        return tuple(names)

    def abi_scalar(self, native):
        """Project scalar ABI values without leaking Objective-C SDK typedefs into C."""
        const = False
        while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("Objective-C scalar qualifiers require native-type lowering")
            const |= native.qualifiers.is_const
            native = native.underlying
        if not isinstance(native, NativeBuiltin):
            raise NativeImportError("Objective-C objects, pointers and aggregates require managed native lowering")
        if native.name in ("bool", "_Bool"):
            return self._qualify(ast.TypeExpr(base="bool", is_const=const), native)
        projected = self.type(native)
        return replace(projected, is_const=const or projected.is_const)

    def objective_c_class(self, name):
        key = (str(self._state.origin), name)
        if key not in self._state.declarations:
            self.add(name, ast.ClassDecl(name=name, is_abstract=True), ("objective-c-class", name))
        owner = self._state.declarations[key]
        if (
            not isinstance(owner, ast.ClassDecl)
            or owner.source_file.language != "objective-c"
            or owner.source_file.objective_c_protocol
        ):
            raise NativeImportError(f"conflicting native declaration {name!r}")
        return owner

    def _objective_c_value(self, native):
        original = native
        constant = False
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("Objective-C value qualifiers require native-type lowering")
            constant |= native.qualifiers.is_const
            native = native.underlying
        if not isinstance(native, NativeRecordType):
            return self.abi_scalar(original)
        if not native.complete or native.opaque or not self._state.layouts[native.identity].fields:
            raise NativeImportError("Objective-C record values require complete nonempty fields")
        projected = self._qualify(self._record(native), native)
        return replace(projected, is_const=constant or projected.is_const)

    def objective_c_type(
        self, native, *, parameter=False, related_owner="", read_only_slot=False, cancellation_token=False
    ):
        original = native
        nullability = "unannotated"
        qualified = False
        while True:
            qualified |= (
                (native.qualifiers.is_const and not read_only_slot)
                or native.qualifiers.is_volatile
                or native.qualifiers.is_restrict
            )
            annotation = native.qualifiers.nullability
            if annotation != "unannotated":
                if nullability not in ("unannotated", annotation):
                    raise NativeImportError("conflicting Objective-C nullability")
                nullability = annotation
            if not isinstance(native, (NativeAlias, NativeQualifiedType)):
                break
            native = native.underlying
        if (
            isinstance(native, NativePointer)
            and isinstance(native.pointee, NativeBuiltin)
            and native.pointee.name == "SEL"
        ):
            if (
                qualified
                or native.pointee.qualifiers != NativeQualifiers(nullability="unannotated")
                or nullability not in ("unannotated", "nullable", "nonnull")
            ):
                raise NativeImportError("unsupported Objective-C selector qualifiers")
            # Clang models ObjC SEL as a builtin pointee. The SDK's C binding
            # owns its opaque pointer typedef; never substitute id or void*.
            self._state.requires_selector = True
            nullable = nullability != "nonnull"
            return ast.TypeExpr(base="SEL", is_nullable=nullable, pointer_depth=int(nullable))
        if parameter and isinstance(native, NativePointer):
            if qualified or nullability not in ("unannotated", "nullable", "nonnull"):
                raise NativeImportError("unsupported Objective-C pointer qualifiers")
            projected = self.abi_scalar(native.pointee)
            return replace(projected, pointer_depth=1, is_nullable=nullability != "nonnull")
        if not isinstance(native, NativeObjectiveCObject):
            return self._objective_c_value(original)
        name = related_owner or native.name
        opaque_token = cancellation_token and name in {"", "id"}
        # Lightweight generics are erased to their bound: NSArray<NSString *> *
        # is NSArray, whose elements are its type parameter's bound (id), as
        # the reader reports them. Only object type arguments exist.
        if any(
            not isinstance(self.unqualified_native(value), NativeObjectiveCObject) for value in native.type_arguments
        ):
            raise NativeImportError("Objective-C protocol/generic/dynamic objects require managed native lowering")
        if native.class_object or (native.protocols and not opaque_token) or name == "Class":
            raise NativeImportError("Objective-C protocol/generic/dynamic objects require managed native lowering")
        # Unqualified id is a managed object with no statically callable methods,
        # not a void pointer and not an assertion that it inherits NSObject.
        if not name:
            name = "id"
        if nullability not in ("unannotated", "nullable", "nonnull") or qualified:
            raise NativeImportError("unsupported Objective-C object qualifiers")
        if (
            not related_owner
            and name in self._state.interfaces
            and self._state.interfaces[name].identity != native.identity
        ):
            raise NativeImportError(f"conflicting Objective-C object identity {name!r}")
        self.objective_c_class(name)
        nullable = nullability != "nonnull"
        return ast.TypeExpr(base=name, is_nullable=nullable, pointer_depth=int(nullable))

    def declaration_identity(self, declaration):
        if isinstance(declaration, NativeFunction):
            return (
                type(declaration),
                declaration.link_name,
                self.type_identity(declaration.signature),
                declaration.returned_ownership,
                tuple(
                    (parameter.cf_consumed, parameter.ns_consumed, parameter.no_escape)
                    for parameter in declaration.parameter_semantics
                ),
            )
        if isinstance(declaration, NativeGlobal):
            return type(declaration), self.type_identity(declaration.value_type), declaration.read_only
        if isinstance(declaration, NativePointerConstant):
            return (
                type(declaration),
                self.type_identity(declaration.value_type),
                declaration.pointer_bits,
                declaration.decimal_value,
            )
        if isinstance(declaration, NativeStringConstant):
            return type(declaration), self.type_identity(declaration.value_type), declaration.string_value
        return type(declaration), self.type_identity(declaration.value_type), declaration.decimal_value

    def call_nullability(self, native):
        nullability = "unannotated"
        while True:
            annotation = native.qualifiers.nullability
            if annotation != "unannotated":
                if annotation not in {"nullable", "nonnull"} or nullability not in {"unannotated", annotation}:
                    raise NativeImportError("conflicting/unsupported native nullability requires native-type lowering")
                nullability = annotation
            if not isinstance(native, (NativeAlias, NativeQualifiedType)):
                break
            native = native.underlying
        if nullability != "unannotated" and not isinstance(native, (NativePointer, NativeObjectiveCObject)):
            raise NativeImportError("native nullability on non-pointer requires native-type lowering")
        return nullability

    def _without_call_nullability(self, native, *, parameter=False):
        # Top-level parameter restrict qualifies the callee's local pointer,
        # not the compatible function type. Keep the original SDK declaration
        # at the call site; do not erase nested/pointee qualifiers or apply this
        # rule to returns, globals, or typedef declarations.
        if (
            parameter
            and native.qualifiers.is_restrict
            and not isinstance(native, (NativeAlias, NativeQualifiedType, NativePointer))
        ):
            raise NativeImportError("native restrict parameter must be a pointer")
        qualifiers = replace(
            native.qualifiers,
            nullability="unannotated",
            is_restrict=False if parameter else native.qualifiers.is_restrict,
        )
        if isinstance(native, (NativeAlias, NativeQualifiedType)):
            return replace(
                native,
                qualifiers=qualifiers,
                underlying=self._without_call_nullability(native.underlying, parameter=parameter),
            )
        if isinstance(native, NativePointer):
            return replace(native, qualifiers=qualifiers, pointee=self._without_nested_nullable(native.pointee))
        if isinstance(native, NativeFunctionType):
            return replace(
                native,
                qualifiers=qualifiers,
                return_type=self._without_nested_nullable(native.return_type),
                parameters=[self._without_nested_nullable(item, parameter=True) for item in native.parameters],
            )
        return replace(native, qualifiers=qualifiers)

    def _without_nested_nullable(self, native, *, parameter=False):
        # BTRC raw pointers already permit null. A nested nullable output slot
        # or callback value therefore has exactly that value domain, with no
        # extra indirection and no non-null assumption. Keep the original SDK
        # declaration at the C boundary. Nested non-null is different: it needs
        # directional output/callback validation and must not be projected away.
        if self.call_nullability(native) == "nonnull":
            raise NativeImportError("nested native non-null contracts require native-type lowering")
        return self._without_call_nullability(native, parameter=parameter)

    def call_type(self, native, *, parameter=False):
        nullability = self.call_nullability(native)
        projected = self.type(self._without_call_nullability(native, parameter=parameter))
        if nullability == "nullable":
            if projected.is_nullable:
                raise NativeImportError("nested native nullability requires native-type lowering")
            projected = replace(
                projected,
                is_nullable=True,
                pointer_depth=projected.pointer_depth
                if projected.base == "__fn_ptr"
                else max(1, projected.pointer_depth),
            )
        return projected
