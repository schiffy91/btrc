"""COM declaration import owner."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, ClassVar

from ...abi.native_generated import (
    NativeBuiltin,
    NativeFunction,
    NativeFunctionType,
    NativeGlobal,
    NativePointer,
    NativeRecordType,
)
from ...syntax.ast import generated as ast
from .models import (
    NativeCallContract,
    NativeComInterface,
    NativeComSink,
    NativeComSinkMethod,
    NativeImportError,
)

if TYPE_CHECKING:
    from .state import NativeBindingState
    from .types import NativeTypeImporter


class ComNativeImporter:
    """Import COM interfaces, their dispatched methods and COM sinks."""

    def __init__(self, state: NativeBindingState, types: NativeTypeImporter) -> None:
        self._state = state
        self._types = types

    def com_integer(self, native, signedness):
        """Whether `native` is COM's 32-bit integer: an HRESULT (signed) or a ULONG (unsigned)."""
        value = self._types.unqualified_native(native)
        return (
            isinstance(value, NativeBuiltin)
            and value.name in {"int", "unsigned int", "long", "unsigned long"}
            and value.bits == 32
            and value.signedness == signedness
        )

    def _com_iid_record(self, native):
        """The GUID record a REFIID parameter (`const IID*`) points to, or None."""
        pointer = self._types.unqualified_native(native)
        if not isinstance(pointer, NativePointer) or not self._types.native_is_const(pointer.pointee):
            return None
        record = self._types.unqualified_native(pointer.pointee)
        return record if isinstance(record, NativeRecordType) else None

    def _com_slot(self, field, name):
        """A COM table slot: the named fixed-arity function-pointer field, or None."""
        if field is None or field.name != name or field.is_bitfield:
            return None
        pointer = self._types.unqualified_native(field.field_type)
        signature = self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return signature if isinstance(signature, NativeFunctionType) and not signature.variadic else None

    def com_output(self, native):
        """The COM interface an [out] `IFoo**` parameter receives, or empty."""
        pointer = self._types.unqualified_native(native)
        if not isinstance(pointer, NativePointer) or self._types.native_is_const(pointer.pointee):
            return ""
        inner = self._types.unqualified_native(pointer.pointee)
        if not isinstance(inner, NativePointer) or self._types.native_is_const(inner.pointee):
            return ""
        name = self._types.resource_name(pointer.pointee)
        return name if name and self._state.resources[name].ownership == "com" else ""

    def _com_slot_matches(self, slot, base_slot, record, base_record):
        """A derived table's slot repeats its base's: same name and signature except This."""
        signature = self._com_slot(slot, base_slot.name)
        base = self._com_slot(base_slot, base_slot.name)
        return (
            signature is not None
            and base is not None
            and len(signature.parameters) == len(base.parameters) >= 1
            and signature.calling_convention == base.calling_convention
            and self._types.dispatch_receiver(signature.parameters[0], record)
            and self._types.dispatch_receiver(base.parameters[0], base_record)
            and self._types.type_identity(signature.return_type) == self._types.type_identity(base.return_type)
            and all(
                self._types.type_identity(mine) == self._types.type_identity(theirs)
                for mine, theirs in zip(signature.parameters[1:], base.parameters[1:], strict=True)
            )
        )

    def _com_guid_global(self, name, identity):
        """Whether `name` is a selected read-only global of the GUID record `identity`."""
        selected = self._state.callback_exports.get(name)
        if not isinstance(selected, NativeGlobal) or not selected.read_only:
            return False
        value = self._types.unqualified_native(selected.value_type)
        return isinstance(value, NativeRecordType) and value.identity == identity

    def project_com_interfaces(self, binding):
        """Check each COM interface's lpVtbl slots 0-2 against IUnknown, and its base prefix.

        The importer reads the table's real layout: QueryInterface(This, REFIID,
        void**) returning a 32-bit signed HRESULT, then AddRef(This) and
        Release(This) returning a 32-bit unsigned ULONG. A declared base must be
        a slot-by-slot prefix whose signatures differ only in This, so widening
        to the base is static (native-interop-ownership.md section 2.4).
        """
        interfaces = [resource for resource in binding.resources if resource.ownership == "com"]
        tables = {}
        for resource in interfaces:
            record = self._types.unqualified_native(self._state.resource_types[resource.name].pointee)
            layout = self._state.layouts.get(record.identity)
            members = layout.fields if layout is not None and layout.record_kind == "struct" else ()
            first = members[0] if members else None
            pointer = (
                self._types.unqualified_native(first.field_type)
                if first is not None and first.name == "lpVtbl"
                else None
            )
            table_record = (
                self._types.unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
            )
            table = (
                self._state.layouts.get(table_record.identity) if isinstance(table_record, NativeRecordType) else None
            )
            if table is None or table.record_kind != "struct":
                raise NativeImportError(
                    f"resource {resource.name}: com requires a complete record whose first field lpVtbl "
                    "points to a complete SDK table"
                )
            tables[resource.name] = (record, tuple(table.fields), first)
        # COM sinks implement these tables (_project_com_sinks).
        self._state.com_tables = tables
        for resource in interfaces:
            record, slots, first = tables[resource.name]
            query, add_ref, release = (
                self._com_slot(slots[index] if index < len(slots) else None, name)
                for index, name in enumerate(("QueryInterface", "AddRef", "Release"))
            )
            iid_record = self._com_iid_record(query.parameters[1]) if query and len(query.parameters) == 3 else None
            output = self._types.unqualified_native(query.parameters[2]) if iid_record is not None else None
            target = self._types.unqualified_native(output.pointee) if isinstance(output, NativePointer) else None
            if (
                iid_record is None
                or add_ref is None
                or release is None
                or len(add_ref.parameters) != 1
                or len(release.parameters) != 1
                or not all(
                    self._types.dispatch_receiver(slot.parameters[0], record) for slot in (query, add_ref, release)
                )
                or not self.com_integer(query.return_type, "signed")
                or not all(self.com_integer(slot.return_type, "unsigned") for slot in (add_ref, release))
                or self._types.native_is_const(output.pointee)
                or not isinstance(target, NativePointer)
                or not isinstance(self._types.unqualified_native(target.pointee), NativeBuiltin)
                or self._types.unqualified_native(target.pointee).name != "void"
            ):
                raise NativeImportError(
                    f"resource {resource.name}: lpVtbl slots 0-2 are not IUnknown-shaped "
                    "(QueryInterface, AddRef, Release)"
                )
            for slot in (query, add_ref, release):
                self._types.require_qualified_convention(slot)
            if not self._com_guid_global(resource.iid, iid_record.identity):
                raise NativeImportError(f"resource {resource.name}: iid {resource.iid} is not a read-only GUID global")
            if resource.base:
                base_record, base_slots, _ = tables[resource.base]
                if len(base_slots) > len(slots) or not all(
                    self._com_slot_matches(mine, theirs, record, base_record) for mine, theirs in zip(slots, base_slots)
                ):
                    raise NativeImportError(
                        f"resource {resource.name}: base {resource.base} is not a slot-by-slot prefix of its lpVtbl table"
                    )
            declaration = self._state.declarations[(str(self._state.origin), resource.name)]
            interface = NativeComInterface(
                resource.name,
                declaration.source_file.type_spelling,
                self._types.realtime_native_spelling(first.field_type),
                self._types.realtime_native_spelling(query.return_type),
                self._types.realtime_native_spelling(query.parameters[1]),
                resource.iid,
                # sameObject asks each object for its IUnknown identity.
                "IID_IUnknown" if self._com_guid_global("IID_IUnknown", iid_record.identity) else "",
            )
            declaration.source_file.methods[""] = NativeCallContract(com_interface=interface)
            if interface.unknown_iid:
                declaration.members.append(
                    ast.MethodDecl(
                        access="class",
                        name="sameObject",
                        return_type=ast.TypeExpr(base="bool"),
                        params=[
                            ast.Param(
                                type=ast.TypeExpr(base=resource.name, is_nullable=True, pointer_depth=1), name=name
                            )
                            for name in ("first", "second")
                        ],
                    )
                )
                declaration.source_file.methods["sameObject"] = NativeCallContract(com_interface=interface)

    def com_method_status(self, resource, method, signature, names, outputs, copies=()):
        """How a COM method's HRESULT and its one [out] interface reach BTRC.

        With status-results a failing (negative) HRESULT throws after the
        adopted output is released, and the method returns that output, or else
        the nonnegative HRESULT. An owned-outputs result class carries the
        HRESULT and the adopted output instead. An [out] interface with neither
        form is rejected (native-interop-ownership.md section 2.4). A copied
        [out] string (copied-outputs) takes the status-results form.
        """
        key = f"{resource.name}.{method.name}"
        throws = self._state.status_results.pop(key, "") == "hresult"
        if len(outputs) > 1:
            raise NativeImportError(f"dispatch method {key} adopts at most one [out] interface")
        parameter = (names[outputs[0]] if names else f"argument{outputs[0]}") if outputs else ""
        output_key = f"{key}.{parameter}"
        result_class = self._state.owned_outputs.pop(output_key, "") if outputs else ""
        if (throws or result_class) and not self.com_integer(signature.return_type, "signed"):
            raise NativeImportError(
                f"dispatch method {key}: status = hresult and status-results require a 32-bit signed result"
            )
        if copies:
            if outputs or len(copies) > 1:
                raise NativeImportError(f"dispatch method {key} adopts at most one [out] value")
            return self._com_copied_output(key, method, signature, copies[0], names, throws)
        if not outputs:
            return replace(method, status="throw") if throws else method
        if not throws and not result_class:
            raise NativeImportError(
                f"dispatch method {key}: an [out] interface requires status-results or owned-outputs"
            )
        native = signature.parameters[outputs[0]]
        output = self.com_output(native)
        projected = replace(
            method,
            output_position=outputs[0],
            output_resource=output,
            output_spelling=self._types.realtime_native_spelling(self._types.unqualified_native(native).pointee),
        )
        if throws:
            return replace(
                projected, status="throw", return_type=ast.TypeExpr(base=output, is_nullable=True, pointer_depth=1)
            )
        if self._state.owned_output_statuses.get(output_key) != "hresult":
            raise NativeImportError("owned-outputs status = hresult pairs with a com interface output")
        self._types.owned_output_class(result_class, self._types.type(signature.return_type), output)
        return replace(
            projected, status="result", result_class=result_class, return_type=ast.TypeExpr(base=result_class)
        )

    def _com_copied_output(self, key, method, signature, index, names, throws):
        """A copied [out] UTF-16 string: a BSTR or CoTaskMemAlloc text the adapter copies and frees.

        The slot writes a mutable 16-bit-unit string pointer; the method returns
        its copy as `string?` (null when the slot left it null), and the
        declared free function, which must take that pointer and return void,
        releases it inside the adapter on every HRESULT.
        """
        parameter = names[index] if names else f"argument{index}"
        free = self._state.copied_outputs.pop(f"{key}.{parameter}")
        if not throws:
            raise NativeImportError(f"dispatch method {key}: a copied output requires status-results")
        outer = self._types.unqualified_native(signature.parameters[index])
        inner = self._types.unqualified_native(outer.pointee) if isinstance(outer, NativePointer) else None
        unit = self._types.unqualified_native(inner.pointee) if isinstance(inner, NativePointer) else None
        if (
            not isinstance(unit, NativeBuiltin)
            or unit.bits != 16
            or unit.signedness != "unsigned"
            or self._types.native_is_const(outer.pointee)
            or self._types.native_is_const(inner.pointee)
        ):
            raise NativeImportError(f"copied-outputs {key}.{parameter} requires a mutable UTF-16 string pointer output")
        function = self._state.callback_exports.get(free)
        accepted = (
            function.signature.parameters
            if isinstance(function, NativeFunction) and not function.signature.variadic
            else ()
        )
        argument = self._types.unqualified_native(accepted[0]) if len(accepted) == 1 else None
        result = self._types.unqualified_native(function.signature.return_type) if argument is not None else None
        if free == "SysFreeString":
            # SysFreeString takes the BSTR itself.
            matches = argument is not None and self._types.type_identity(accepted[0]) == self._types.type_identity(
                outer.pointee
            )
        else:
            # CoTaskMemFree takes any task-allocated block as void*.
            pointee = self._types.unqualified_native(argument.pointee) if isinstance(argument, NativePointer) else None
            matches = (
                isinstance(pointee, NativeBuiltin)
                and pointee.name == "void"
                and not self._types.native_is_const(argument.pointee)
            )
        if not matches or not isinstance(result, NativeBuiltin) or result.name != "void":
            raise NativeImportError(f"copied-outputs free {free} must take the string and return void")
        self._types.require_qualified_convention(function.signature)
        return replace(
            method,
            status="throw",
            output_position=index,
            output_spelling=self._types.realtime_native_spelling(outer.pointee),
            output_free=free,
            return_type=ast.TypeExpr(base="string", is_nullable=True),
        )

    # The IUnknown methods, as a sink handler would spell them.
    _COM_UNKNOWN_METHODS: ClassVar[frozenset[str]] = frozenset({"queryInterface", "addRef", "release"})

    def _com_slot_signature(self, resource, slot, what):
        """The signature of a named slot of a COM resource's lpVtbl table."""
        _, slots, _ = self._state.com_tables[resource]
        field = next((candidate for candidate in slots if candidate.name == slot), None)
        signature = self._com_slot(field, slot)
        if signature is None:
            raise NativeImportError(f"{what}: slot {slot} is not a function pointer of {resource}'s table")
        return signature

    def project_com_sinks(self, binding):
        """Generate each COM sink: its handler interface and its registration factory (M2).

        The sink implements a selected `com` resource's table. Every slot after
        IUnknown's becomes a method of the BTRC handler interface, named by
        the slot with a lowercase first letter, and must return a 32-bit signed
        HRESULT. QueryInterface answers IID_IUnknown, the resource's IID and its
        bases'. `register` is the source's Advise(sink, cookie*) and
        `unregister` its Unadvise(cookie) (native-interop-ownership.md section
        2.4).
        """
        resources = {resource.name: resource for resource in binding.resources}
        for sink in binding.com_sinks:
            resource = resources[sink.resource]
            what = f"com-sinks {sink.resource}"
            record, slots, first = self._state.com_tables[sink.resource]
            interface = (
                self._state.declarations[(str(self._state.origin), sink.resource)].source_file.methods[""].com_interface
            )
            if not interface.unknown_iid:
                raise NativeImportError(
                    f"{what}: a com sink answers IID_IUnknown, which must be a read-only GUID global"
                )
            table_record = self._types.unqualified_native(self._types.unqualified_native(first.field_type).pointee)
            if not table_record.tag_name:
                raise NativeImportError(f"{what}: the sink's lpVtbl table must be a tagged struct")
            query, add_ref = (
                self._com_slot(slots[index], name) for index, name in enumerate(("QueryInterface", "AddRef"))
            )
            methods, signatures = [], []
            for field in slots[3:]:
                signature = self._com_slot(field, field.name)
                if signature is None:
                    raise NativeImportError(f"{what}: sink slot {field.name} is not a fixed-arity function pointer")
                self._types.require_qualified_convention(signature)
                name = field.name[:1].lower() + field.name[1:]
                if name in self._COM_UNKNOWN_METHODS:
                    raise NativeImportError(f"{what}: sink method {field.name} collides with IUnknown")
                if any(method.name == name for method in methods):
                    raise NativeImportError(f"{what}: sink methods {name} must have distinct names")
                if not signature.parameters or not self._types.dispatch_receiver(signature.parameters[0], record):
                    raise NativeImportError(f"{what}: sink method {field.name} must take the sink first")
                if not self.com_integer(signature.return_type, "signed"):
                    raise NativeImportError(f"{what}: sink method {field.name} must return a 32-bit signed HRESULT")
                names = self._types.parameter_names(field.callback_parameters) if field.callback_parameters else ()
                parameters = []
                for index, native in enumerate(signature.parameters[1:], 1):
                    try:
                        parameters.append(
                            ast.Param(
                                type=self._types.realtime_parameter(native),
                                name=names[index] if names else f"argument{index}",
                            )
                        )
                    except NativeImportError as error:
                        raise NativeImportError(
                            f"{what}: sink method {field.name} arguments require SDK scalar or POD data-pointer types"
                        ) from error
                methods.append(
                    NativeComSinkMethod(
                        name,
                        field.name,
                        tuple(self._types.realtime_native_spelling(value) for value in signature.parameters),
                        self._types.realtime_native_spelling(signature.return_type),
                    )
                )
                signatures.append(
                    ast.MethodSig(
                        name=name, return_type=self._types.call_type(signature.return_type), params=parameters
                    )
                )
            self._types.add(
                sink.interface,
                ast.InterfaceDecl(name=sink.interface, methods=signatures),
                ("com-sink", sink.resource, self._types.type_identity(self._state.resource_types[sink.resource])),
            )
            # QueryInterface answers IID_IUnknown, the sink's IID and its bases'.
            chain, current = [], resource
            while current is not None:
                chain.append(current)
                current = resources.get(current.base) if current.base else None
            iids = ("IID_IUnknown", *(value.iid for value in chain if value.iid != "IID_IUnknown"))
            # Advise(sink, cookie*) and Unadvise(cookie) on the source.
            source_name, _, register_name = sink.register.partition(".")
            unregister_name = sink.unregister.partition(".")[2]
            source = self._state.declarations[(str(self._state.origin), source_name)].source_file
            register = source.methods[register_name].dispatch_method
            unregister = source.methods[unregister_name].dispatch_method
            # The sink widens statically to its own interface or any base.
            accepted = {value.name for value in chain}
            sinks = [index for index, value in enumerate(register.resources) if value]
            advise = self._com_slot_signature(source_name, register.slot, what)
            cookie_index = 1 - sinks[0] if len(register.parameters) == 2 and len(sinks) == 1 else -1
            cookie = self._types.unqualified_native(advise.parameters[cookie_index + 1]) if cookie_index >= 0 else None
            unit = self._types.unqualified_native(cookie.pointee) if isinstance(cookie, NativePointer) else None
            if (
                register.output_position >= 0
                or cookie_index < 0
                or register.resources[sinks[0]] not in accepted
                or not isinstance(unit, NativeBuiltin)
                or not self._types.realtime_scalar(unit)
                or unit.name in {"bool", "_Bool", "float", "double", "long double"}
                or self._types.native_is_const(cookie.pointee)
                or not self.com_integer(advise.return_type, "signed")
            ):
                raise NativeImportError(
                    f"{what}: register {sink.register} must take the sink and a cookie pointer and return an HRESULT"
                )
            unadvise = self._com_slot_signature(source_name, unregister.slot, what)
            if (
                len(unregister.parameters) != 1
                or unregister.output_position >= 0
                or any(unregister.resources)
                or len(unadvise.parameters) != 2
                or self._types.type_identity(cookie.pointee) != self._types.type_identity(unadvise.parameters[1])
                or not self.com_integer(unadvise.return_type, "signed")
            ):
                raise NativeImportError(
                    f"{what}: unregister {sink.unregister} must take the register's cookie and return an HRESULT"
                )
            source_interface = source.methods[""].com_interface
            projection = NativeComSink(
                sink.resource,
                sink.interface,
                interface.native_type,
                interface.table_type,
                f"struct {table_record.tag_name}",
                tuple(self._types.realtime_native_spelling(value) for value in query.parameters),
                self._types.realtime_native_spelling(add_ref.parameters[0]),
                self._types.realtime_native_spelling(add_ref.return_type),
                interface.status_type,
                iids,
                tuple(methods),
                source_name,
                source_interface.native_type,
                source_interface.table_type,
                register_name,
                register.slot,
                register.native_return,
                sinks[0],
                register.native_parameters[sinks[0]],
                self._types.realtime_native_spelling(cookie.pointee),
                unregister_name,
                unregister.slot,
                unregister.native_return,
                sink.activation_failure,
            )
            token = ast.TypeExpr(
                base="OwnedClosure",
                generic_args=[
                    ast.TypeExpr(
                        base="__fn_ptr",
                        generic_args=[ast.TypeExpr(base="void"), ast.TypeExpr(base="void", pointer_depth=1)],
                    )
                ],
            )
            parameters = [
                ast.Param(type=ast.TypeExpr(base=source_name), name="source"),
                ast.Param(type=ast.TypeExpr(base=sink.interface), name="receiver"),
                ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"),
            ]
            factory = ast.FunctionDecl(
                name=sink.name,
                return_type=ast.TypeExpr(
                    base="CallbackContext", generic_args=[ast.TypeExpr(base=sink.interface), token]
                ),
                params=parameters,
                body=None,
            )
            contract = NativeCallContract(
                tuple(True for _ in parameters),
                True,
                tuple(False for _ in parameters),
                False,
                resource_parameters=tuple("" for _ in parameters),
                com_sink=projection,
            )
            self._types.add(sink.name, factory, ("com-sink-factory", sink.resource), call_contract=contract)
