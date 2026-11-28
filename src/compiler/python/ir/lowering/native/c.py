"""C adapter lowering owner."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, ClassVar

from src.compiler.python.frontend.native.models import NativeInstantiatedProjection
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRDeref,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionPointerTypedef,
    IRFunctionRef,
    IRIf,
    IRInitializerList,
    IRLiteral,
    IRParam,
    IRReturn,
    IRSizeof,
    IRStructDef,
    IRStructField,
    IRStructForward,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from src.compiler.python.syntax.ast.generated import (
    TypeExpr,
)

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from ..calls import CallableSignatureLowerer
    from ..exceptions import ExceptionLowerer
    from ..ownership import ManagedLifetimeLowerer
    from ..session import LoweringSession
    from ..types import CTypeLowerer
    from .boundary import NativeBoundaryLowerer
    from .com import ComNativeLowerer
    from .java import JavaNativeLowerer
    from .objc import ObjcNativeLowerer


class CNativeLowerer:
    """Own C call, callback and resource adapter lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        exceptions: ExceptionLowerer,
        lifetime: ManagedLifetimeLowerer,
        boundary: NativeBoundaryLowerer,
        com: ComNativeLowerer,
        java: JavaNativeLowerer,
        objc: ObjcNativeLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._signatures = signatures
        self._exceptions = exceptions
        self._lifetime = lifetime
        self._boundary = boundary
        self._com = com
        self._java = java
        self._objc = objc

    def emit_native_adapter(self, declaration):
        contract = declaration.source_file.call_contract
        if contract is None:
            return
        name = contract.adapter_symbol(declaration.name)
        if name == declaration.name:
            return
        if any(getattr(callback, "realtime", None) is not None for callback in contract.callbacks):
            self._emit_realtime_c_adapter(declaration, contract)
            return
        if any(callback.one_shot for callback in contract.callbacks):
            self._emit_one_shot_c_adapter(declaration, contract)
            return
        if any(getattr(callback, "registration_contexts", ()) for callback in contract.callbacks):
            self._emit_stored_c_adapter(declaration, contract)
            return
        if any(isinstance(callback, NativeInstantiatedProjection) for callback in contract.callbacks):
            self._objc.emit_instantiated_adapter(declaration, contract)
            return
        if contract.callback_table is not None:
            self._emit_callback_table_adapter(declaration, contract)
            return
        if contract.com_sink is not None:
            self._com.emit_com_sink_adapter(declaration, contract)
            return
        if contract.java_natives is not None:
            self._java.emit_java_natives_adapter(declaration, contract)
            return
        parameters = [self._signatures.lower_source_param(parameter) for parameter in declaration.params]
        return_type = CType(text=self._types.render(declaration.return_type))
        statements = []
        arguments = [IRVar(name=parameter.name) for parameter in parameters]
        for index, nonnull in enumerate(contract.nonnull_parameters):
            if nonnull:
                statements.append(
                    self._boundary.native_null_guard(
                        arguments[index],
                        f"Native call {declaration.name}: null argument {parameters[index].name}",
                        contract.realtime_safe,
                    )
                )
        releases = []
        cleanup = []
        contexts = {callback.context_index for callback in contract.callbacks}
        visible = [index for index in range(len(arguments) + len(contexts)) if index not in contexts]
        leases = {index for index, resource in enumerate(contract.resource_parameters) if resource}
        leases.update(visible.index(callback.parameter_index) for callback in contract.callbacks)
        if (
            (self._session.module.error_return and contract.resource_result)
            or contract.record_output
            or contract.record_snapshot
            or contract.owned_output
            or contract.copied_result
            or leases
            or any(field.managed for record in contract.record_types for field in record.fields)
        ):
            cleanup = self._boundary.native_cleanup_scope(parameters, statements)
            for index in sorted(leases):
                arguments[index] = self._boundary.native_lease(
                    index,
                    declaration.params[index].type,
                    arguments[index],
                    parameters,
                    statements,
                    releases,
                    attachment=bool(contract.copied_input and index == contract.copied_input.owner_index),
                )
            flush = self._lifetime.flush_release_batch(
                type_exprs=[declaration.params[index].type for index in sorted(leases)]
            )
            if flush is not None:
                cleanup.insert(0, IRExprStmt(expr=flush))
        locals = []
        for index, projection in enumerate(contract.record_inputs):
            if projection is not None:
                arguments[index] = self._native_record_input(
                    projection,
                    arguments[index],
                    locals,
                    statements,
                    declaration.name,
                    parameters[index].name,
                    parameters,
                    {record.name: record for record in contract.record_types},
                    releases,
                )
        statements = [*locals, *statements]
        for index, resource in enumerate(contract.resource_parameters):
            if resource:
                if contract.copied_input and index == contract.copied_input.owner_index:
                    continue
                arguments[index] = (
                    IRTernary(
                        IRBinOp(arguments[index], "==", IRLiteral("NULL")),
                        IRLiteral("NULL"),
                        IRFieldAccess(arguments[index], "value", arrow=True),
                    )
                    if self._boundary.unique_resource(resource)
                    else IRCast(
                        target_type=CType(text=self._boundary.native_spellings[resource]), expr=arguments[index]
                    )
                )
        if contract.callbacks:
            native_arguments = dict(zip(visible, arguments, strict=True))
            for callback in contract.callbacks:
                receiver = native_arguments[callback.parameter_index]
                thunk, context = self._boundary.native_callback_context(
                    declaration.name, callback, receiver, parameters, statements
                )
                native_arguments[callback.context_index] = context
                native_arguments[callback.parameter_index] = thunk
            arguments = [native_arguments[index] for index in range(len(native_arguments))]
        if contract.bound_parameter >= 0:
            arguments.insert(contract.bound_parameter, IRVar(name=contract.bound_constant))
        call = IRCall(callee=declaration.name, args=arguments)
        if contract.copied_input:
            self._native_copied_input(
                declaration, contract.copied_input, arguments, parameters, statements, releases, cleanup
            )
            call = None
        elif contract.record_snapshot:
            self._native_record_snapshot(
                declaration, contract.record_snapshot, arguments, parameters, statements, releases, cleanup
            )
            call = None
        elif contract.copied_result:
            self._native_copied_result(declaration, contract, arguments, parameters, statements, releases, cleanup)
            call = None
        elif contract.owned_output:
            self._native_owned_output(
                declaration, contract.owned_output, arguments, parameters, statements, releases, cleanup
            )
            call = None
        elif self._boundary.unique_resource(contract.resource_result):
            self._native_unique_result(declaration, call, parameters, statements, releases, cleanup)
            call = None
        if contract.resource_result and call is not None:
            call = self._exceptions.native_value(call, self._boundary.native_spellings[contract.resource_result])
            if self._boundary.com_resource(contract.resource_result) and contract.borrowed_result_owner < 0:
                # A factory's interface pointer is one claim, counted against the apartment.
                call = IRCall(f"__btrc_com_{contract.resource_result}_adopt", [call])
            call = IRCast(target_type=return_type, expr=call)
        if call is None:
            pass
        elif contract.record_output:
            self._native_record_output(
                declaration, contract.record_output, arguments, parameters, statements, releases, cleanup
            )
        elif return_type.text == "void":
            statements.append(IRExprStmt(expr=call))
            statements.extend(releases)
            statements.extend(cleanup)
        elif contract.nonnull_return or cleanup:
            result = "__btrc_native_result"
            while any(parameter.name == result for parameter in parameters):
                result += "_"
            result_slot = IRVarDecl(c_type=return_type, name=result, init=call)
            statements.append(result_slot)
            if contract.borrowed_result_owner >= 0:
                # The declared foreign lifetime promise extends through this
                # retain. No argument lease may end before the claim is owned.
                statements.append(
                    IRExprStmt(expr=self._lifetime.retain_value(IRVar(name=result), declaration.return_type))
                )
            if cleanup and contract.resource_result:
                statements.append(self._boundary.protect_slot(result_slot, declaration.return_type))
            statements.extend(releases)
            if contract.nonnull_return:
                statements.append(
                    self._boundary.native_null_guard(
                        IRVar(name=result), f"Native call {declaration.name}: null result", contract.realtime_safe
                    )
                )
            statements.extend(cleanup)
            statements.append(IRReturn(value=IRVar(name=result)))
        else:
            statements.append(IRReturn(value=call))
        self._session.module.function_decls.append(
            IRFunctionDecl(name=name, return_type=return_type, params=parameters, is_static=True)
        )
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=name, return_type=return_type, params=parameters, body=IRBlock(stmts=statements), is_static=True
            )
        )

    def _native_copied_result(self, declaration, contract, arguments, parameters, statements, releases, cleanup):
        projection = contract.copied_result
        names = {parameter.name for parameter in parameters}
        locals = []
        for stem in ("copied_result", "copied_pointer", "copied_length"):
            name = "__btrc_native_" + stem
            while name in names:
                name += "_"
            names.add(name)
            locals.append(name)
        result, pointer, length = (IRVar(name) for name in locals)
        result_type = declaration.return_type
        slot = IRVarDecl(CType(self._types.render(result_type)), locals[0], init=IRLiteral("NULL"))
        statements.extend(
            [
                slot,
                self._boundary.protect_slot(slot, result_type),
                IRVarDecl(
                    CType("const char*" if projection.kind == "string" else "const void*"),
                    locals[1],
                    init=IRCall(declaration.name, arguments),
                ),
            ]
        )
        if contract.nonnull_return:
            statements.append(self._boundary.native_null_guard(pointer, f"Native call {declaration.name}: null result"))
        if projection.kind == "string":
            self._session.require_helper("__btrc_string_alloc")
            statements.append(
                IRIf(
                    IRBinOp(pointer, "!=", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRVarDecl(CType("size_t"), locals[2], init=IRCall("strlen", [pointer])),
                            IRIf(
                                IRBinOp(length, "<=", IRLiteral("2147483647U")),
                                IRBlock(
                                    [
                                        IRAssign(result, IRCall("__btrc_string_alloc", [IRCast(CType("int"), length)])),
                                        IRExprStmt(IRCall("memcpy", [result, pointer, length])),
                                    ]
                                ),
                            ),
                        ]
                    ),
                )
            )
        else:
            statements.extend(
                [
                    IRVarDecl(
                        CType("int"),
                        locals[2],
                        init=IRCall(
                            projection.length_function, [arguments[index] for index in projection.length_arguments]
                        ),
                    ),
                    IRIf(
                        IRBinOp(
                            IRBinOp(
                                IRBinOp(length, ">=", IRLiteral("0")),
                                "&&",
                                IRBinOp(length, "<=", IRLiteral("2147483646")),
                            ),
                            "&&",
                            IRBinOp(
                                IRBinOp(pointer, "!=", IRLiteral("NULL")), "||", IRBinOp(length, "==", IRLiteral("0"))
                            ),
                        ),
                        IRBlock([IRAssign(result, IRCall("Bytes_fromRaw", [IRCast(CType("char*"), pointer), length]))]),
                    ),
                ]
            )
        statements.extend([*releases, *cleanup, IRReturn(result)])

    def _native_owned_output(self, declaration, output, arguments, parameters, statements, releases, cleanup):
        if output.initializer:
            self._native_initializer(declaration, output, arguments, parameters, statements, releases, cleanup)
            return
        if output.sized_resource:
            self._native_resource_output(declaration, output, arguments, parameters, statements, releases, cleanup)
            return
        name = "__btrc_native_owned_output"
        while any(parameter.name == name for parameter in parameters):
            name += "_"
        owner_type = declaration.return_type
        owner_c = CType(self._types.render(owner_type))
        slot = IRVarDecl(owner_c, name, init=IRCall(f"{output.result_name}_new", []))
        owner = IRVar(name)
        if self._boundary.com_resource(output.resource):
            # The [out] interface lands in a zeroed slot; a nonnull one is one
            # adopted claim on every HRESULT, which the caller inspects.
            interface = IRVar(name + "_interface")
            statements.extend(
                [
                    slot,
                    self._boundary.protect_slot(slot, owner_type),
                    IRVarDecl(
                        CType(self._boundary.native_spellings[output.resource]), interface.name, init=IRLiteral("NULL")
                    ),
                ]
            )
            arguments.insert(output.parameter_index, IRAddressOf(interface))
            statements.extend(
                [
                    IRAssign(
                        IRFieldAccess(owner, "status", arrow=True),
                        self._exceptions.native_value(
                            IRCall(declaration.name, arguments), self._types.render(output.status_type)
                        ),
                    ),
                    IRAssign(
                        IRFieldAccess(owner, "value", arrow=True),
                        IRCast(
                            CType(f"struct __btrc_native_{output.resource}*"),
                            IRCall(f"__btrc_com_{output.resource}_adopt", [interface]),
                        ),
                    ),
                    *releases,
                    *cleanup,
                    IRReturn(owner),
                ]
            )
            return
        child = IRFieldAccess(owner, "value", arrow=True)
        native = IRFieldAccess(child, "value", arrow=True)
        statements.extend(
            [
                slot,
                self._boundary.protect_slot(slot, owner_type),
                IRAssign(child, IRCall(f"__btrc_unique_{output.resource}_new", [])),
            ]
        )
        offset = output.offset
        if offset:
            visible = [index for index in range(len(arguments) + 2) if not output.hides(index)]
            native_arguments = dict(zip(visible, arguments, strict=True))
            reserved = {parameter.name for parameter in parameters} | {name}
            offset_names = []
            for stem in ("tail", "tail_base", "tail_address"):
                local = f"__btrc_native_{stem}"
                while local in reserved:
                    local += "_"
                reserved.add(local)
                offset_names.append(local)
            tail, base, address = (IRVar(local) for local in offset_names)
            source, length = native_arguments[offset.input_index], native_arguments[offset.length_index]
            statements.extend(
                [
                    IRVarDecl(CType("const char*"), offset_names[0], init=IRLiteral("NULL")),
                    IRIf(
                        IRBinOp(length, "<", IRLiteral("0")),
                        self._boundary.native_null_guard(
                            IRLiteral("NULL"), f"Native call {declaration.name}: negative bounded input length"
                        ).then_block,
                    ),
                ]
            )
            native_arguments[output.parameter_index] = IRAddressOf(native)
            native_arguments[offset.parameter_index] = IRAddressOf(tail)
            arguments = [native_arguments[index] for index in range(len(native_arguments))]
        else:
            arguments.insert(output.parameter_index, IRAddressOf(native))
        statements.append(
            IRAssign(
                IRFieldAccess(owner, "status", arrow=True),
                self._exceptions.native_value(
                    IRCall(declaration.name, arguments), self._types.render(output.status_type)
                ),
            )
        )
        if offset:
            difference = IRBinOp(address, "-", base)
            valid = IRBinOp(
                IRBinOp(IRBinOp(tail, "!=", IRLiteral("NULL")), "&&", IRBinOp(source, "!=", IRLiteral("NULL"))),
                "&&",
                IRBinOp(
                    IRBinOp(address, ">=", base), "&&", IRBinOp(difference, "<=", IRCast(CType("uintptr_t"), length))
                ),
            )
            statements.extend(
                [
                    IRVarDecl(CType("uintptr_t"), offset_names[1], init=IRCast(CType("uintptr_t"), source)),
                    IRVarDecl(CType("uintptr_t"), offset_names[2], init=IRCast(CType("uintptr_t"), tail)),
                    IRAssign(IRFieldAccess(owner, offset.field, arrow=True), IRLiteral("-1")),
                    IRIf(
                        valid,
                        IRBlock(
                            [IRAssign(IRFieldAccess(owner, offset.field, arrow=True), IRCast(CType("int"), difference))]
                        ),
                    ),
                ]
            )
        statements.append(
            IRIf(
                IRBinOp(native, "==", IRLiteral("NULL")),
                IRBlock(
                    [
                        IRExprStmt(IRCall(f"__btrc_native_{output.resource}_release", [child])),
                        IRAssign(child, IRLiteral("NULL")),
                    ]
                ),
            )
        )
        statements.extend([*releases, *cleanup, IRReturn(owner)])

    def _native_copied_input(self, declaration, shape, arguments, parameters, statements, releases, cleanup):
        owner = arguments[shape.owner_index]
        source, length = arguments[shape.input_index], arguments[shape.length_index]
        backing = IRFieldAccess(owner, "input", arrow=True)
        called_name = "__btrc_native_input_called"
        while any(parameter.name == called_name for parameter in parameters):
            called_name += "_"
        called = IRVar(called_name)
        invalid = self._boundary.native_null_guard(
            IRLiteral("NULL"), f"Native call {declaration.name}: invalid copied input span"
        )
        invalid.condition = IRBinOp(
            IRBinOp(IRCast(CType("uintmax_t"), length), ">", IRCast(CType("uintmax_t"), IRVar("SIZE_MAX"))),
            "||",
            IRBinOp(IRBinOp(length, "!=", IRLiteral("0")), "&&", IRBinOp(source, "==", IRLiteral("NULL"))),
        )
        native_arguments = list(arguments)
        native_arguments[shape.owner_index] = IRFieldAccess(owner, "value", arrow=True)
        native_arguments[shape.input_index] = backing
        statements.extend(
            [
                IRVarDecl(CType("bool"), called_name, init=IRLiteral("false")),
                invalid,
                IRAssign(
                    backing,
                    IRCall(
                        "calloc",
                        [IRLiteral("1"), IRTernary(IRBinOp(length, "==", IRLiteral("0")), IRLiteral("1"), length)],
                    ),
                ),
                IRIf(
                    IRBinOp(backing, "!=", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRIf(
                                IRBinOp(length, "!=", IRLiteral("0")),
                                IRBlock([IRExprStmt(IRCall("memcpy", [backing, source, length]))]),
                            ),
                            IRExprStmt(IRCall(declaration.name, native_arguments)),
                            IRAssign(IRFieldAccess(owner, "inputAttached", arrow=True), IRLiteral("true")),
                            IRAssign(called, IRLiteral("true")),
                        ]
                    ),
                ),
                *releases,
                *cleanup,
                IRReturn(called),
            ]
        )

    def _native_initializer(self, declaration, output, arguments, parameters, statements, releases, cleanup):
        name = "__btrc_native_initializer"
        while any(parameter.name == name for parameter in parameters):
            name += "_"
        owner_type = declaration.return_type
        owner = IRVar(name)
        child = IRFieldAccess(owner, "value", arrow=True)
        storage = IRFieldAccess(child, "storage", arrow=True)
        backing = IRFieldAccess(child, "input", arrow=True)
        native = IRFieldAccess(child, "value", arrow=True)
        called = IRFieldAccess(owner, "called", arrow=True)
        status = IRFieldAccess(owner, "status", arrow=True)
        slot = IRVarDecl(CType(self._types.render(owner_type)), name, init=IRCall(f"{output.result_name}_new", []))
        statements.extend(
            [
                slot,
                self._boundary.protect_slot(slot, owner_type),
                IRAssign(child, IRCall(f"__btrc_unique_{output.resource}_new", [])),
                IRAssign(storage, IRCall("calloc", [IRLiteral("1"), IRSizeof(operand=IRDeref(storage))])),
            ]
        )
        shape = output.initializer
        arguments = list(arguments)
        arguments.insert(output.parameter_index, storage)
        ready = IRBinOp(storage, "!=", IRLiteral("NULL"))
        if shape.copied_input >= 0:
            source, length = arguments[shape.copied_input], arguments[shape.length]
            self._session.require_helper("__btrc_safe_calloc")
            invalid = self._boundary.native_null_guard(
                IRLiteral("NULL"), f"Native call {declaration.name}: invalid copied input span"
            )
            invalid.condition = IRBinOp(
                IRBinOp(IRCast(CType("uintmax_t"), length), ">", IRCast(CType("uintmax_t"), IRVar("SIZE_MAX"))),
                "||",
                IRBinOp(IRBinOp(length, "!=", IRLiteral("0")), "&&", IRBinOp(source, "==", IRLiteral("NULL"))),
            )
            statements.extend(
                [
                    invalid,
                    IRIf(
                        ready,
                        IRBlock(
                            [
                                IRAssign(
                                    backing,
                                    IRCall(
                                        "calloc",
                                        [
                                            IRLiteral("1"),
                                            IRTernary(IRBinOp(length, "==", IRLiteral("0")), IRLiteral("1"), length),
                                        ],
                                    ),
                                ),
                                IRIf(
                                    IRBinOp(
                                        IRBinOp(backing, "!=", IRLiteral("NULL")),
                                        "&&",
                                        IRBinOp(length, "!=", IRLiteral("0")),
                                    ),
                                    IRBlock([IRExprStmt(IRCall("memcpy", [backing, source, length]))]),
                                ),
                            ]
                        ),
                    ),
                ]
            )
            ready = IRBinOp(ready, "&&", IRBinOp(backing, "!=", IRLiteral("NULL")))
            arguments[shape.copied_input] = IRTernary(source, backing, IRLiteral("NULL"))
        statements.append(
            IRIf(
                ready,
                IRBlock(
                    [
                        IRAssign(
                            status,
                            self._exceptions.native_value(
                                IRCall(declaration.name, arguments), self._types.render(output.status_type)
                            ),
                        ),
                        IRAssign(called, IRLiteral("true")),
                        IRIf(
                            IRBinOp(
                                status,
                                "==" if shape.success else "!=",
                                IRVar(shape.success) if shape.success else IRLiteral("0"),
                            ),
                            IRBlock([IRAssign(native, storage)]),
                        ),
                    ]
                ),
            )
        )
        statements.append(
            IRIf(
                IRBinOp(native, "==", IRLiteral("NULL")),
                IRBlock(
                    [
                        IRExprStmt(IRCall(f"__btrc_native_{output.resource}_release", [child])),
                        IRAssign(child, IRLiteral("NULL")),
                    ]
                ),
            )
        )
        statements.extend([*releases, *cleanup, IRReturn(owner)])

    def _native_resource_output(self, declaration, output, arguments, parameters, statements, releases, cleanup):
        names = {parameter.name for parameter in parameters}
        slots = []
        for stem in ("owner", "value", "size"):
            name = "__btrc_native_output_" + stem
            while name in names:
                name += "_"
            names.add(name)
            slots.append(name)
        owner_name, value_name, size_name = slots
        owner_type = declaration.return_type
        value_type = TypeExpr(base=output.resource, is_nullable=True, pointer_depth=1)
        owner_slot = IRVarDecl(
            CType(self._types.render(owner_type)), owner_name, init=IRCall(output.result_name + "_new", [])
        )
        value_slot = IRVarDecl(CType(output.resource), value_name, init=IRLiteral("NULL"), is_volatile=True)
        size_slot = IRVarDecl(
            CType(self._types.render(output.sized_resource.size_type)),
            size_name,
            init=IRSizeof(operand=CType(output.resource)),
            is_volatile=True,
        )
        owner, value, size = IRVar(owner_name), IRVar(value_name), IRVar(size_name)
        statements.extend(
            [
                owner_slot,
                self._boundary.protect_slot(owner_slot, owner_type),
                value_slot,
                self._boundary.protect_slot(value_slot, value_type),
                size_slot,
            ]
        )
        native_arguments = []
        cursor = 0
        for index in range(len(arguments) + 2):
            if index == output.parameter_index:
                native_arguments.append(IRCast(CType("void*"), IRAddressOf(value)))
            elif index == output.sized_resource.size_index:
                native_arguments.append(
                    IRCast(CType(self._types.render(output.sized_resource.size_type) + "*"), IRAddressOf(size))
                )
            else:
                native_arguments.append(arguments[cursor])
                cursor += 1
        statements.extend(
            [
                IRAssign(
                    IRFieldAccess(owner, "status", arrow=True),
                    self._exceptions.native_value(
                        IRCall(output.sized_resource.native_function, native_arguments),
                        self._types.render(output.status_type),
                    ),
                ),
                IRAssign(IRFieldAccess(owner, "size", arrow=True), size),
                IRAssign(
                    IRFieldAccess(owner, "sizeValid", arrow=True),
                    IRBinOp(size, "==", IRSizeof(operand=CType(output.resource))),
                ),
                IRAssign(
                    IRFieldAccess(owner, "value", arrow=True), IRCast(CType(self._types.render(value_type)), value)
                ),
                IRAssign(value, IRLiteral("NULL")),
                *releases,
                *cleanup,
                IRReturn(owner),
            ]
        )

    def _native_record_snapshot(self, declaration, snapshot, arguments, parameters, statements, releases, cleanup):
        failure = [*releases, *cleanup, IRReturn(IRLiteral("NULL"))]
        if snapshot.byte_field or snapshot.strings:
            statements.append(IRIf(IRBinOp(arguments[1], "<", IRLiteral("0")), IRBlock(list(failure))))
        if snapshot.guard_path:
            guard = self._native_snapshot_path(snapshot.guard_path, arguments[0], statements, failure)
            statements.append(IRIf(IRBinOp(guard, "!=", IRVar(snapshot.guard_constant)), IRBlock(list(failure))))
            self._session.module.native_external_names.add(snapshot.guard_constant)
        values = []
        for index, path in enumerate(snapshot.paths):
            value = self._native_snapshot_path(path, arguments[0], statements, failure)
            name = f"__btrc_snapshot_field_{index}"
            statements.append(IRVarDecl(CType(self._types.render(path.value_type)), name, init=value))
            values.append(IRVar(name))
        plane = None
        if snapshot.byte_field:
            plane = (self._native_snapshot_span if snapshot.byte_span else self._native_snapshot_plane)(
                snapshot.byte_paths, arguments, statements, failure
            )
        strings = []
        for index, (name, path) in enumerate(snapshot.strings):
            value = self._native_snapshot_path(path, arguments[0], statements, failure)
            pointer, length = IRVar(f"__btrc_snapshot_string_{index}"), IRVar(f"__btrc_snapshot_length_{index}")
            statements.extend(
                [
                    IRVarDecl(CType("const char*"), pointer.name, init=IRCast(CType("const char*"), value)),
                    IRVarDecl(CType("size_t"), length.name, init=IRLiteral("0")),
                    IRIf(
                        IRBinOp(pointer, "!=", IRLiteral("NULL")),
                        IRBlock(
                            [
                                IRWhile(
                                    IRBinOp(
                                        IRBinOp(length, "<=", IRCast(CType("size_t"), arguments[1])),
                                        "&&",
                                        IRBinOp(IRDeref(IRBinOp(pointer, "+", length)), "!=", IRLiteral("0")),
                                    ),
                                    IRBlock([IRAssign(length, IRBinOp(length, "+", IRLiteral("1")))]),
                                ),
                                IRIf(
                                    IRBinOp(
                                        IRBinOp(length, ">", IRCast(CType("size_t"), arguments[1])),
                                        "||",
                                        IRBinOp(length, ">", IRLiteral("2147483646U")),
                                    ),
                                    IRBlock(list(failure)),
                                ),
                            ]
                        ),
                    ),
                ]
            )
            strings.append((name, pointer, length))
        owner_name = "__btrc_snapshot_result"
        owner = IRVar(owner_name)
        owner_slot = IRVarDecl(
            CType(self._types.render(declaration.return_type)),
            owner_name,
            init=IRCall(snapshot.result_name + "_new", []),
        )
        statements.extend([owner_slot, self._boundary.protect_slot(owner_slot, declaration.return_type)])
        for field, value in zip(snapshot.fields, values, strict=True):
            statements.append(IRAssign(IRFieldAccess(owner, field.name, arrow=True), value))
        if strings:
            self._session.require_helper("__btrc_string_alloc")
        for name, pointer, length in strings:
            field = IRFieldAccess(owner, name, arrow=True)
            statements.append(
                IRIf(
                    IRBinOp(pointer, "!=", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRAssign(field, IRCall("__btrc_string_alloc", [IRCast(CType("int"), length)])),
                            IRExprStmt(IRCall("memcpy", [field, pointer, length])),
                        ]
                    ),
                )
            )
        if snapshot.byte_field:
            statements.append(
                IRExprStmt(
                    self._lifetime.replace_edge_value(
                        IRFieldAccess(owner, snapshot.byte_field, arrow=True),
                        IRCall("Bytes_fromRaw", [IRCast(CType("char*"), plane[0]), IRCast(CType("int"), plane[1])]),
                        TypeExpr(base="Bytes", pointer_depth=1),
                        owner,
                        adopt=True,
                    )
                )
            )
        statements.extend([*releases, *cleanup, IRReturn(owner)])

    def _native_snapshot_span(self, paths, arguments, statements, failure):
        length_path = paths[1]
        length = IRVar("__btrc_snapshot_length")
        pointer = IRVar("__btrc_snapshot_pointer")
        value = self._native_snapshot_path(length_path, arguments[0], statements, failure)
        statements.append(IRVarDecl(CType(self._types.render(length_path.value_type)), length.name, init=value))
        if not length_path.value_type.base.startswith("unsigned"):
            statements.append(IRIf(IRBinOp(length, "<", IRLiteral("0")), IRBlock(list(failure))))
        wide = IRCast(CType("uintmax_t"), length)
        statements.append(
            IRIf(
                IRBinOp(
                    IRBinOp(wide, ">", IRCast(CType("uintmax_t"), arguments[1])),
                    "||",
                    IRBinOp(wide, ">", IRLiteral("2147483646U")),
                ),
                IRBlock(list(failure)),
            )
        )
        value = self._native_snapshot_path(paths[0], arguments[0], statements, failure)
        statements.extend(
            [
                IRVarDecl(
                    CType("const unsigned char*"), pointer.name, init=IRCast(CType("const unsigned char*"), value)
                ),
                IRIf(
                    IRBinOp(IRBinOp(length, "!=", IRLiteral("0")), "&&", IRBinOp(pointer, "==", IRLiteral("NULL"))),
                    IRBlock(list(failure)),
                ),
                IRIf(
                    IRBinOp(
                        wide,
                        ">",
                        IRBinOp(
                            IRCast(CType("uintmax_t"), IRVar("UINTPTR_MAX")),
                            "-",
                            IRCast(CType("uintmax_t"), IRCast(CType("uintptr_t"), pointer)),
                        ),
                    ),
                    IRBlock(list(failure)),
                ),
            ]
        )
        return pointer, length

    def _native_snapshot_plane(self, paths, arguments, statements, failure):
        width, rows, pitch, pointer, span, stride, offset, address = (
            IRVar("__btrc_snapshot_" + name)
            for name in ("width", "rows", "pitch", "pointer", "span", "stride", "offset", "address")
        )
        for name, path in ((width.name, paths[1]), (rows.name, paths[2])):
            value = self._native_snapshot_path(path, arguments[0], statements, failure)
            statements.append(IRVarDecl(CType(self._types.render(path.value_type)), name, init=value))
            if not path.value_type.base.startswith("unsigned"):
                statements.append(IRIf(IRBinOp(IRVar(name), "<", IRLiteral("0")), IRBlock(list(failure))))
        statements.extend(
            [
                IRVarDecl(CType("const unsigned char*"), pointer.name, init=IRLiteral("NULL")),
                IRVarDecl(CType("unsigned long long"), span.name, init=IRLiteral("0ULL")),
            ]
        )
        nonempty = []
        value = self._native_snapshot_path(paths[3], arguments[0], nonempty, failure)
        nonempty.extend(
            [
                IRVarDecl(CType("long long"), pitch.name, init=IRCast(CType("long long"), value)),
                IRVarDecl(
                    CType("unsigned long long"),
                    stride.name,
                    init=IRTernary(
                        IRBinOp(pitch, "<", IRLiteral("0LL")),
                        IRBinOp(IRLiteral("0ULL"), "-", IRCast(CType("unsigned long long"), pitch)),
                        IRCast(CType("unsigned long long"), pitch),
                    ),
                ),
                IRIf(IRBinOp(stride, "==", IRLiteral("0ULL")), IRBlock(list(failure))),
                IRIf(
                    IRBinOp(
                        IRCast(CType("unsigned long long"), rows),
                        ">",
                        IRBinOp(IRCast(CType("unsigned long long"), arguments[1]), "/", stride),
                    ),
                    IRBlock(list(failure)),
                ),
                IRAssign(span, IRBinOp(IRCast(CType("unsigned long long"), rows), "*", stride)),
                IRIf(IRBinOp(span, ">", IRLiteral("2147483646ULL")), IRBlock(list(failure))),
            ]
        )
        data = self._native_snapshot_path(paths[0], arguments[0], nonempty, failure)
        nonempty.extend(
            [
                IRAssign(pointer, IRCast(CType("const unsigned char*"), data)),
                IRIf(IRBinOp(pointer, "==", IRLiteral("NULL")), IRBlock(list(failure))),
                IRVarDecl(CType("uintptr_t"), address.name, init=IRCast(CType("uintptr_t"), pointer)),
                IRVarDecl(CType("unsigned long long"), offset.name, init=IRBinOp(span, "-", stride)),
                IRIf(
                    IRBinOp(pitch, "<", IRLiteral("0LL")),
                    IRBlock(
                        [
                            IRIf(
                                IRBinOp(IRCast(CType("unsigned long long"), address), "<=", offset),
                                IRBlock(list(failure)),
                            ),
                            IRAssign(address, IRBinOp(address, "-", IRCast(CType("uintptr_t"), offset))),
                        ]
                    ),
                ),
                IRIf(
                    IRBinOp(
                        span,
                        ">",
                        IRBinOp(
                            IRCast(CType("unsigned long long"), IRVar("UINTPTR_MAX")),
                            "-",
                            IRCast(CType("unsigned long long"), address),
                        ),
                    ),
                    IRBlock(list(failure)),
                ),
                IRIf(
                    IRBinOp(pitch, "<", IRLiteral("0LL")),
                    IRBlock([IRAssign(pointer, IRBinOp(pointer, "-", IRCast(CType("size_t"), offset)))]),
                ),
            ]
        )
        statements.append(
            IRIf(
                IRBinOp(IRBinOp(width, "!=", IRLiteral("0")), "&&", IRBinOp(rows, "!=", IRLiteral("0"))),
                IRBlock(nonempty),
            )
        )
        return pointer, span

    def _native_snapshot_path(self, path, root, statements, failure):
        value = root
        for field, pointer in path.steps:
            if pointer:
                statements.append(IRIf(IRBinOp(value, "==", IRLiteral("NULL")), IRBlock(list(failure))))
            value = IRFieldAccess(value, field, arrow=pointer)
        return value

    def _native_record_output(self, declaration, output, arguments, parameters, statements, releases, cleanup):
        names = {parameter.name for parameter in parameters}
        reserved = []
        for stem in ("owner", "output"):
            name = f"__btrc_native_{stem}"
            while name in names:
                name += "_"
            names.add(name)
            reserved.append(name)
        owner_name, native_name = reserved
        owner_type = declaration.return_type
        owner_c = CType(self._types.render(owner_type))
        owner_slot = IRVarDecl(owner_c, owner_name, init=IRCall(f"{output.output_name}_new", []))
        statements.extend(
            [
                owner_slot,
                self._boundary.protect_slot(owner_slot, owner_type),
                IRVarDecl(CType(output.record.native_spelling), native_name, init=IRInitializerList([IRLiteral("0")])),
            ]
        )
        arguments.insert(output.parameter_index, IRAddressOf(IRVar(native_name)))
        statements.append(IRExprStmt(IRCall(declaration.name, arguments)))
        # Fresh, empty managed fields adopt all native claims before validation.
        for field in output.record.fields:
            value = IRFieldAccess(IRVar(native_name), field.name)
            if field.resource_type:
                value = IRCast(CType(self._types.render(field.value_type)), value)
            statements.append(IRAssign(IRFieldAccess(IRVar(owner_name), field.name, arrow=True), value))
        for field in output.record.fields:
            if field.resource_type and not field.value_type.is_nullable:
                statements.append(
                    self._boundary.native_null_guard(
                        IRFieldAccess(IRVar(owner_name), field.name, arrow=True),
                        f"Native call {declaration.name}: null output {field.name}",
                    )
                )
        for field in output.null_fields:
            guard = self._boundary.native_null_guard(
                IRLiteral("NULL"), f"Native call {declaration.name}: nonnull output {field}"
            )
            guard.condition = IRBinOp(IRFieldAccess(IRVar(native_name), field), "!=", IRLiteral("NULL"))
            statements.append(guard)
        statements.extend([*releases, *cleanup, IRReturn(IRVar(owner_name))])

    def _emit_realtime_c_adapter(self, declaration, contract):
        """Publish one pre-owned receiver and stable native lease, never ARC on ingress."""
        callback = contract.callbacks[0]
        shape = callback.realtime
        prefix = contract.adapter_symbol(declaration.name)
        context_name = prefix + "_context"
        context_type = CType("struct " + context_name + "*")
        receiver_type = TypeExpr(base=callback.interface, pointer_depth=1)
        owner_type = TypeExpr(base=shape.resource, pointer_depth=1)
        unique_prefix = "__btrc_unique_" + shape.resource
        context = IRVar("context")
        owner = IRFieldAccess(context, "owner", arrow=True)
        receiver = IRFieldAccess(context, "receiver", arrow=True)
        gate = IRFieldAccess(context, "gate", arrow=True)
        unit = IRFieldAccess(owner, "value", arrow=True)
        payload = [
            IRParam(CType(self._types.render(value)), f"argument{index}")
            for index, value in enumerate(callback.parameters)
            if not callback.is_context(index)
        ]
        result_type = CType(self._types.render(callback.return_type))
        fallback_name = prefix + "_fallback"
        interface_table = f"__btrc_interface_{len(callback.interface)}_{callback.interface}"
        self._session.module.function_pointer_typedefs.append(
            IRFunctionPointerTypedef(fallback_name, result_type, [value.c_type for value in payload])
        )
        self._session.module.struct_defs.append(
            IRStructDef(
                context_name,
                [
                    IRStructField(CType(self._types.render(receiver_type)), "receiver"),
                    IRStructField(CType(self._types.render(owner_type)), "owner"),
                    IRStructField(
                        CType(
                            self._types.render(
                                TypeExpr(base="Atomic", generic_args=[TypeExpr(base="uint")], pointer_depth=1)
                            )
                        ),
                        "gate",
                    ),
                    IRStructField(CType(fallback_name), "denied"),
                    IRStructField(CType(interface_table + "_invoke_fn"), "invoke"),
                ],
            )
        )
        self._session.module.struct_defs.append(
            IRStructDef(shape.invocation, [IRStructField(CType("void*"), "_context")])
        )
        self._session.module.struct_forwards.append(IRStructForward(shape.invocation))
        self._session.module.struct_forwards.append(IRStructForward(context_name))
        raw = IRVar("raw")
        load_context = IRVarDecl(context_type, "context", init=IRCast(context_type, raw))
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=prefix + "_destroy",
                return_type=CType("void"),
                params=[IRParam(CType("void*"), "raw")],
                is_static=True,
                body=IRBlock(
                    [
                        load_context,
                        IRExprStmt(IRCall(unique_prefix + "_end_borrow", [owner])),
                        IRExprStmt(self._lifetime.release_value(receiver, receiver_type)),
                        IRExprStmt(IRCall("free", [context])),
                    ]
                ),
            )
        )
        unregister_call = self._exceptions.native_value(
            IRCall(callback.unregister.name, [unit]), self._types.render(callback.unregister_result)
        )
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=prefix + "_unregister",
                return_type=CType("bool"),
                params=[IRParam(CType("void*"), "raw")],
                is_static=True,
                body=IRBlock(
                    [
                        load_context,
                        IRReturn(IRBinOp(unregister_call, "==", IRLiteral("0"))),
                    ]
                ),
            )
        )
        capability_type = CType("struct " + shape.invocation)
        parameters = [
            IRParam(CType(self._types.render(value)), f"argument{index}")
            for index, value in enumerate(callback.parameters)
        ]
        payload_values = [IRVar(value.name) for value in payload]
        body = [
            IRVarDecl(
                context_type,
                "context",
                init=IRCast(context_type, IRVar(parameters[callback.callback_context_index].name)),
            ),
            IRIf(
                IRBinOp(IRCall("callbackGateTryEnter", [gate]), "==", IRLiteral("false")),
                IRBlock(
                    [
                        IRReturn(
                            IRCall(
                                IRFieldAccess(context, "denied", arrow=True),
                                payload_values,
                                realtime_provenance="typed-realtime-function",
                            )
                        ),
                    ]
                ),
            ),
            IRVarDecl(capability_type, "invocation", init=IRInitializerList([IRLiteral("0")])),
            IRAssign(IRFieldAccess(IRVar("invocation"), "_context"), context),
            IRVarDecl(
                result_type,
                "result",
                init=IRCall(
                    IRFieldAccess(context, "invoke", arrow=True),
                    [receiver, IRAddressOf(IRVar("invocation")), *payload_values],
                    realtime_provenance="typed-realtime-function",
                ),
            ),
            IRExprStmt(IRCall("callbackGateLeave", [gate])),
            IRReturn(IRVar("result")),
        ]
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=prefix + "_invoke",
                return_type=result_type,
                params=parameters,
                is_static=True,
                body=IRBlock(body),
                is_realtime=True,
            )
        )
        for operation in shape.operations:
            operation_parameters = [
                IRParam(CType("struct " + shape.invocation + "*"), "self"),
                *[self._signatures.lower_source_param(value) for value in operation.parameters],
            ]
            arguments = [IRVar(value.name) for value in operation_parameters[1:]]
            arguments.insert(operation.owner_index, unit)
            self._session.module.native_external_names.add(operation.function)
            self._session.module.realtime_safe_externals.add(operation.function)
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=shape.invocation + "_" + operation.name,
                    return_type=CType(self._types.render(operation.return_type)),
                    params=operation_parameters,
                    body=IRBlock(
                        [
                            IRVarDecl(
                                context_type,
                                "context",
                                init=IRCast(context_type, IRFieldAccess(IRVar("self"), "_context", arrow=True)),
                            ),
                            IRReturn(IRCall(operation.function, arguments)),
                        ]
                    ),
                    is_realtime=True,
                )
            )
        parameters = [self._signatures.lower_source_param(value) for value in declaration.params]
        visible = [
            index
            for index in range(len(shape.native_parameters))
            if index not in {callback.parameter_index, shape.size_index}
        ]
        owner_argument = IRVar(parameters[visible.index(shape.owner_index)].name)
        receiver_argument, denied_argument, scope_argument = [IRVar(value.name) for value in parameters[-3:]]
        self._session.require_helper("__btrc_safe_calloc")
        statements = [
            self._boundary.native_null_guard(owner_argument, "Realtime registration requires an owner"),
            self._boundary.native_null_guard(receiver_argument, "Realtime registration requires a receiver"),
            self._boundary.native_null_guard(
                denied_argument, "Realtime registration requires a denied-admission fallback"
            ),
            self._boundary.native_null_guard(scope_argument, "Realtime registration requires a scope"),
            IRVarDecl(
                context_type,
                "context",
                init=IRCast(
                    context_type,
                    IRCall("__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(CType("struct " + context_name))]),
                ),
            ),
            IRAssign(owner, owner_argument),
            IRExprStmt(self._lifetime.retain_value(owner, owner_type)),
            IRExprStmt(IRCall(unique_prefix + "_begin_borrow", [owner])),
            IRAssign(receiver, receiver_argument),
            IRExprStmt(self._lifetime.retain_value(receiver, receiver_type)),
            IRAssign(IRFieldAccess(context, "denied", arrow=True), denied_argument),
            IRAssign(
                IRFieldAccess(context, "invoke", arrow=True),
                IRFieldAccess(
                    IRCast(
                        CType("const struct " + interface_table + "*"),
                        IRCall(
                            "__btrc_interface_methods",
                            [receiver, IRLiteral(json.dumps(callback.interface))],
                            helper_ref="__btrc_interface_methods",
                        ),
                    ),
                    "invoke",
                    arrow=True,
                ),
            ),
            IRVarDecl(
                CType("struct CallbackState*"),
                "registration",
                init=IRCall(
                    "CallbackScope_createNative",
                    [
                        scope_argument,
                        context,
                        IRFunctionRef(prefix + "_destroy"),
                        IRFunctionRef(prefix + "_unregister"),
                    ],
                ),
            ),
            IRAssign(gate, IRCall("CallbackState_activationGate", [IRVar("registration")])),
            IRVarDecl(CType(callback.record), "record", init=IRInitializerList([IRLiteral("0")])),
            IRAssign(IRFieldAccess(IRVar("record"), callback.field), IRFunctionRef(prefix + "_invoke")),
            IRAssign(IRFieldAccess(IRVar("record"), callback.context_fields[0]), context),
        ]
        native_arguments = dict(zip(visible, [IRVar(value.name) for value in parameters[:-3]], strict=True))
        native_arguments[shape.owner_index] = unit
        native_arguments[callback.parameter_index] = IRAddressOf(IRVar("record"))
        native_arguments[shape.size_index] = IRSizeof(CType(callback.record))
        failure = self._boundary.native_null_guard(
            IRLiteral("NULL"), "Realtime callback activation failed with indeterminate publication"
        )
        failure.condition = IRBinOp(IRVar("status"), "!=", IRLiteral("0"))
        status_type = CType(self._types.render(shape.status_type))
        activate = IRCall(shape.function, [native_arguments[index] for index in range(len(native_arguments))])
        statements.extend(
            [
                IRVarDecl(status_type, "status", init=self._exceptions.native_value(activate, status_type.text)),
                failure,
                IRExprStmt(IRCall("CallbackState_finishActivation", [IRVar("registration"), IRLiteral("true")])),
                IRReturn(IRVar("registration")),
            ]
        )
        self._session.module.native_external_names.update((shape.function, callback.unregister.name))
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=prefix,
                return_type=CType(self._types.render(declaration.return_type)),
                params=parameters,
                body=IRBlock(statements),
            )
        )

    def _emit_callback_table_adapter(self, declaration, contract):
        """One holder claim per live SDK table: the original and every SDK reopen."""
        table = contract.callback_table
        prefix = f"__btrc_native_table_{table.resource}"
        holder_name = prefix + "_holder"
        holder_type = CType(f"struct {holder_name}*")
        receiver_type = TypeExpr(base=table.interface, pointer_depth=1)
        receiver_c = CType(self._types.render(receiver_type))
        table_type = CType(table.native_type + "*")
        self._session.module.struct_forwards.append(IRStructForward(holder_name))
        self._session.module.struct_defs.append(
            IRStructDef(
                holder_name,
                [
                    IRStructField(receiver_c, "receiver"),
                    IRStructField(CType("char*"), "label"),
                    IRStructField(CType("long"), "claims"),
                    IRStructField(CType("volatile int*"), "thread"),
                ],
            )
        )
        self._session.require_helper("__btrc_safe_calloc")
        holder = IRVar("holder")
        claims = IRFieldAccess(holder, "claims", arrow=True)
        receiver = IRFieldAccess(holder, "receiver", arrow=True)
        label = IRFieldAccess(holder, "label", arrow=True)

        def load(context):
            return IRVarDecl(holder_type, "holder", init=IRCast(holder_type, context))

        def thread_guard():
            return IRIf(
                IRBinOp(
                    IRFieldAccess(holder, "thread", arrow=True),
                    "!=",
                    self._boundary.thread_token(),
                ),
                IRBlock(
                    [
                        IRExprStmt(
                            IRCall(
                                "fputs",
                                [IRLiteral('"BTRC native callback delivered on the wrong thread\\n"'), IRVar("stderr")],
                            )
                        ),
                        IRExprStmt(IRCall("abort", [], never_returns=True)),
                    ]
                ),
            )

        def define(name, result, params, body):
            self._session.module.function_decls.append(IRFunctionDecl(name, result, params, is_static=True))
            self._session.module.function_defs.append(
                IRFunctionDef(name=name, return_type=result, params=params, is_static=True, body=IRBlock(body))
            )

        assignments = []
        for method in table.methods:
            params = [
                IRParam(CType(spelling), f"argument{index}") for index, spelling in enumerate(method.native_parameters)
            ]
            result = CType(method.native_return)
            arguments = [IRVar(param.name) for index, param in enumerate(params) if index != table.context_index]
            call = IRCall(f"{table.interface}_{method.name}", [receiver, *arguments])
            inner = [IRExprStmt(call)] if result.text == "void" else [IRVarDecl(result, "result", init=call)]
            inner.extend(self._exceptions.leave_callback())
            inner.append(IRReturn(None if result.text == "void" else IRVar("result")))
            define(
                f"{prefix}_{method.name}",
                result,
                params,
                [
                    load(IRVar(params[table.context_index].name)),
                    thread_guard(),
                    self._exceptions.native_callback_boundary(IRBlock(inner)),
                ],
            )
            assignments.append((method.field, f"{prefix}_{method.name}"))
        if table.label:
            define(
                f"{prefix}_label",
                CType("const char*"),
                [IRParam(CType("void*"), "argument0")],
                [load(IRVar("argument0")), thread_guard(), IRReturn(label)],
            )
            assignments.append((table.label, f"{prefix}_label"))
        if table.reopen:
            assignments.append((table.reopen, f"{prefix}_reopen"))
        if table.release:
            assignments.append((table.release, f"{prefix}_release"))
        native_table = IRVar("table")
        body = [
            IRVarDecl(
                table_type,
                "table",
                init=IRCast(
                    table_type, IRCall("__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(CType(table.native_type))])
                ),
            ),
            IRAssign(IRFieldAccess(native_table, table.context, arrow=True), IRCast(CType("void*"), holder)),
            *(
                IRAssign(IRFieldAccess(native_table, field, arrow=True), IRFunctionRef(function))
                for field, function in assignments
            ),
            IRAssign(claims, IRBinOp(claims, "+", IRLiteral("1"))),
            IRReturn(native_table),
        ]
        define(f"{prefix}_table", table_type, [IRParam(holder_type, "holder")], body)
        if table.reopen:
            name = IRVar("argument1")
            mismatch = IRBinOp(
                IRBinOp(name, "==", IRLiteral("NULL")),
                "||",
                IRBinOp(IRCall("strcmp", [name, label]), "!=", IRLiteral("0")),
            )
            define(
                f"{prefix}_reopen",
                table_type,
                [IRParam(CType("void*"), "argument0"), IRParam(CType("const char*"), "argument1")],
                [
                    load(IRVar("argument0")),
                    thread_guard(),
                    IRIf(mismatch, IRBlock([IRReturn(IRLiteral("NULL"))])),
                    IRReturn(IRCall(f"{prefix}_table", [holder])),
                ],
            )
        if table.release:
            argument = IRVar("argument0")
            final = [
                IRExprStmt(self._lifetime.release_value(receiver, receiver_type)),
                IRExprStmt(IRCall("free", [label])),
                IRExprStmt(IRCall("free", [holder])),
                *self._exceptions.leave_callback(),
            ]
            define(
                f"{prefix}_release",
                CType("void"),
                [IRParam(table_type, "argument0")],
                [
                    IRIf(IRBinOp(argument, "==", IRLiteral("NULL")), IRBlock([IRReturn(None)])),
                    load(IRFieldAccess(argument, table.context, arrow=True)),
                    thread_guard(),
                    IRExprStmt(IRCall("free", [argument])),
                    IRAssign(claims, IRBinOp(claims, "-", IRLiteral("1"))),
                    IRIf(
                        IRBinOp(claims, "==", IRLiteral("0")), self._exceptions.native_callback_boundary(IRBlock(final))
                    ),
                ],
            )
        create_params = [IRParam(receiver_c, "receiver")]
        body = [
            IRVarDecl(
                holder_type,
                "holder",
                init=IRCast(
                    holder_type,
                    IRCall("__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(CType(f"struct {holder_name}"))]),
                ),
            ),
            IRAssign(receiver, IRVar("receiver")),
            IRExprStmt(self._lifetime.retain_value(IRVar("receiver"), receiver_type)),
            IRAssign(IRFieldAccess(holder, "thread", arrow=True), self._boundary.thread_token()),
        ]
        if table.label:
            create_params.append(IRParam(CType("char*"), "label"))
            body.extend(
                [
                    IRVarDecl(CType("size_t"), "length", init=IRCall("strlen", [IRVar("label")])),
                    IRAssign(
                        label,
                        IRCast(
                            CType("char*"),
                            IRCall(
                                "__btrc_safe_calloc", [IRLiteral("1"), IRBinOp(IRVar("length"), "+", IRLiteral("1"))]
                            ),
                        ),
                    ),
                    IRExprStmt(IRCall("memcpy", [label, IRVar("label"), IRVar("length")])),
                ]
            )
        body.append(IRReturn(IRCall(f"{prefix}_table", [holder])))
        define(f"{prefix}_create", table_type, create_params, body)
        name = contract.adapter_symbol(declaration.name)
        parameters = [self._signatures.lower_source_param(parameter) for parameter in declaration.params]
        statements = [
            self._boundary.native_null_guard(
                IRVar(parameter.name), f"Native call {declaration.name}: null argument {parameter.name}"
            )
            for parameter in parameters
        ]
        call = IRCall(f"{prefix}_create", [IRVar(parameter.name) for parameter in parameters])
        releases, cleanup = [], []
        self._native_unique_result(declaration, call, parameters, statements, releases, cleanup)
        return_type = CType(self._types.render(declaration.return_type))
        self._session.module.function_decls.append(IRFunctionDecl(name, return_type, parameters, is_static=True))
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=name, return_type=return_type, params=parameters, is_static=True, body=IRBlock(statements)
            )
        )

    def emit_resource_lifetime(self, declaration):
        resource = declaration.source_file.resource
        if resource.ownership == "unique":
            dispatch = resource.dispatch
            release = self._emit_dispatch_release(declaration) if dispatch is not None and dispatch.release else None
            self._boundary.emit_unique_resource(declaration, release_symbol=release)
            if dispatch is not None:
                for method in declaration.members:
                    if method.name not in {"close", "isOpen"}:
                        self._emit_dispatch_method(
                            declaration, method, declaration.source_file.methods[method.name].dispatch_method
                        )
            return
        if resource.ownership == "com":
            self._com.emit_com_interface(declaration)
            return
        module = self._session.module
        forward = IRStructForward(name=f"__btrc_native_{declaration.name}")
        if forward not in module.struct_forwards:
            module.struct_forwards.append(forward)
        for operation, native_name in (("retain", resource.retain), ("release", resource.release)):
            module.native_external_names.add(native_name)
            name = f"__btrc_native_{declaration.name}_{operation}"
            parameters = [IRParam(c_type=CType(text="void*"), name="value")]
            value = IRVar(name="value")
            call = IRCall(callee=native_name, args=[IRCast(target_type=CType(text=resource.name), expr=value)])
            body = IRBlock(
                stmts=[
                    IRIf(
                        condition=IRBinOp(left=value, op="!=", right=IRLiteral(text="NULL")),
                        then_block=IRBlock(stmts=[IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=call))]),
                    )
                ]
            )
            module.function_decls.append(
                IRFunctionDecl(name=name, return_type=CType(text="void"), params=parameters, is_static=True)
            )
            module.function_defs.append(
                IRFunctionDef(name=name, return_type=CType(text="void"), params=parameters, body=body, is_static=True)
            )
        if declaration.source_file.resource_query_type:
            self._emit_resource_query(declaration)

    def _emit_resource_query(self, declaration):
        resource = declaration.source_file.resource
        source_name = declaration.source_file.resource_query_type
        source_type = TypeExpr(base=source_name, is_nullable=True, pointer_depth=1)
        target_type = TypeExpr(base=resource.name, is_nullable=True, pointer_depth=1)
        result_type = CType(self._types.render(target_type))
        parameters = [IRParam(CType(self._types.render(source_type)), "source")]
        statements, releases = [], []
        cleanup = self._boundary.native_cleanup_scope(parameters, statements)
        source = self._boundary.native_lease(0, source_type, IRVar("source"), parameters, statements, releases)
        matches = IRBinOp(
            source,
            "&&",
            IRBinOp(
                self._exceptions.native_value(
                    IRCall(resource.type_query, [IRCast(CType(source_name), source)]),
                    declaration.source_file.resource_discriminator_type,
                ),
                "==",
                self._exceptions.native_value(
                    IRCall(resource.type_tag, []), declaration.source_file.resource_discriminator_type
                ),
            ),
        )
        result = IRVarDecl(
            result_type,
            "__btrc_native_projection",
            init=IRTernary(matches, IRCast(result_type, source), IRLiteral("NULL")),
        )
        value = IRVar(result.name)
        statements.extend(
            [
                result,
                IRExprStmt(self._lifetime.retain_value(value, target_type)),
                self._boundary.protect_slot(result, target_type),
                *releases,
                *cleanup,
                IRReturn(value),
            ]
        )
        name = f"__btrc_native_{resource.name}_try_cast"
        self._session.module.function_decls.append(IRFunctionDecl(name, result_type, parameters, is_static=True))
        self._session.module.function_defs.append(
            IRFunctionDef(name, result_type, parameters, IRBlock(statements), is_static=True)
        )

    def _dispatch_call(self, declaration, method, native, arguments):
        """Reload the object's table and slot, check both, and call through the slot.

        The object owns its table, so nothing is cached between calls: an SDK
        that swaps tables is honored on the next call (M1 dispatch).
        """
        resource = declaration.source_file.resource
        dispatch = resource.dispatch
        what = f"{declaration.name}.{method.name or 'release'}"
        table = IRVar("table")
        slot = IRFieldAccess(table, method.slot, arrow=True)
        context = IRFieldAccess(native, dispatch.context, arrow=True) if dispatch.context else native
        arguments = [*arguments[: dispatch.context_index], context, *arguments[dispatch.context_index :]]
        return [
            IRVarDecl(CType(method.table_type), "table", init=IRFieldAccess(native, dispatch.table, arrow=True)),
            self._boundary.native_null_guard(table, f"Native dispatch {what}: null function table"),
            self._boundary.native_null_guard(slot, f"Native dispatch {what}: null table slot {method.slot}"),
        ], self._exceptions.native_value(IRCall(slot, arguments), method.native_return)

    def _emit_dispatch_release(self, declaration):
        """Final owner cleanup runs the table's release slot exactly once."""
        resource = declaration.source_file.resource
        method = declaration.source_file.methods[""].dispatch_method
        name = f"__btrc_dispatch_{declaration.name}_release"
        native_type = declaration.source_file.type_spelling or resource.name
        native = IRVar("native")
        statements, call = self._dispatch_call(declaration, method, native, [])
        self._boundary.native_unique_function(
            name, "void", [IRParam(CType(native_type), "native")], [*statements, IRExprStmt(call)]
        )
        return name

    def _emit_dispatch_method(self, declaration, member, method):
        """A dispatched slot borrows the unique owner for exactly the native call."""
        resource = declaration.source_file.resource
        symbol = declaration.name
        owner = IRVar("self")
        native = IRVar("native")
        native_type = declaration.source_file.type_spelling or resource.name
        parameters = [self._signatures.lower_source_param(parameter) for parameter in member.params]
        result_type = CType(self._types.render(member.return_type))
        statements, call = self._dispatch_call(
            declaration,
            method,
            native,
            [
                IRCast(CType(spelling), IRVar(parameter.name))
                for parameter, spelling in zip(parameters, method.native_parameters, strict=True)
            ],
        )
        returns_value = result_type.text != "void"
        body = [
            self._boundary.native_null_guard(owner, f"Native dispatch {symbol}.{method.name}: null receiver"),
            IRExprStmt(IRCall(f"__btrc_native_{symbol}_retain", [owner])),
            IRExprStmt(IRCall(f"__btrc_unique_{symbol}_begin_borrow", [owner])),
            IRVarDecl(CType(native_type), "native", init=IRFieldAccess(owner, "value", arrow=True)),
            *statements,
            IRVarDecl(result_type, "result", init=IRCast(result_type, call)) if returns_value else IRExprStmt(call),
            IRExprStmt(IRCall(f"__btrc_unique_{symbol}_end_borrow", [owner])),
            *([IRReturn(IRVar("result"))] if returns_value else []),
        ]
        self._boundary.native_unique_function(
            f"__btrc_unique_{symbol}_{method.name}_public",
            result_type.text,
            [IRParam(CType(f"struct __btrc_native_{symbol}*"), "self"), *parameters],
            body,
        )

    def _native_unique_result(self, declaration, call, parameters, statements, releases, cleanup):
        # Allocate and register the ordinary ARC owner before native publication.
        # Null factory results discard that empty owner; no native claim can leak
        # if allocating the owner fails.
        resource = declaration.source_file.call_contract.resource_result
        prefix = f"__btrc_unique_{resource}"
        name = "__btrc_unique_result"
        while any(parameter.name == name for parameter in parameters):
            name += "_"
        result_type = CType(self._types.render(declaration.return_type))
        if not cleanup:
            cleanup.extend(self._boundary.native_cleanup_scope(parameters, statements))
        slot = IRVarDecl(result_type, name, init=IRCall(prefix + "_new", []))
        result = IRVar(name)
        value = IRFieldAccess(result, "value", arrow=True)
        statements.extend(
            [
                slot,
                self._boundary.protect_slot(slot, declaration.return_type),
                IRAssign(value, self._exceptions.native_value(call, self._boundary.native_spellings[resource])),
            ]
        )
        statements.append(
            IRIf(
                IRBinOp(value, "==", IRLiteral("NULL")),
                IRBlock(
                    [
                        IRExprStmt(IRCall(f"__btrc_native_{resource}_release", [result])),
                        IRAssign(result, IRLiteral("NULL")),
                    ]
                ),
            )
        )
        statements.extend(releases)
        if declaration.source_file.call_contract.nonnull_return:
            statements.append(self._boundary.native_null_guard(result, f"Native call {declaration.name}: null result"))
        statements.extend([*cleanup, IRReturn(result)])

    def _native_record_input(
        self,
        projection,
        value,
        locals,
        statements,
        function,
        path,
        parameters,
        record_types,
        releases,
        prefix="",
        by_value=False,
    ):
        # Storage is adapter-scoped, including children initialized conditionally.
        # None of these SDK descriptor addresses escape to BTRC caller storage.
        name = f"__btrc_record_input_{len(locals)}"
        while any(parameter.name == name for parameter in parameters):
            name += "_"
        native = IRVar(name=name)
        locals.append(
            IRVarDecl(
                c_type=CType(text=projection.native_spelling),
                name=name,
                init=IRInitializerList(elements=[IRLiteral(text="0")]),
            )
        )
        assignments = []
        for field in projection.fields:
            if field.callback:
                continue
            source = IRFieldAccess(obj=value, field=field.name, arrow=True)
            target = IRFieldAccess(obj=native, field=field.name)
            field_path = f"{path}.{field.name}"
            if (field.record or field.managed) and not field.value_type.is_nullable:
                assignments.append(
                    self._boundary.native_null_guard(source, f"Native call {function}: null input {field_path}")
                )
            if field.record:
                source = self._native_record_input(
                    record_types[field.record],
                    source,
                    locals,
                    assignments,
                    function,
                    field_path,
                    parameters,
                    record_types,
                    releases,
                    field.prefix,
                    field.by_value,
                )
            elif field.managed:
                source = self._boundary.native_lease(
                    len(parameters) + len(locals),
                    self._analyzed.class_table[projection.input_name].fields[field.name].type,
                    source,
                    parameters,
                    assignments,
                    releases,
                    locals=locals,
                )
                source = IRCast(target_type=CType(text=field.resource_type or "void*"), expr=source)
            assignments.append(IRAssign(target=target, value=source))
        statements.append(
            IRIf(
                condition=IRBinOp(left=value, op="!=", right=IRLiteral(text="NULL")),
                then_block=IRBlock(stmts=assignments),
            )
        )
        if projection.by_value or by_value:
            return native
        address = IRAddressOf(expr=IRFieldAccess(obj=native, field=prefix) if prefix else native)
        return IRTernary(
            condition=IRBinOp(left=value, op="==", right=IRLiteral(text="NULL")),
            true_expr=IRLiteral(text="NULL"),
            false_expr=address,
        )

    def _emit_one_shot_c_adapter(self, declaration, contract):
        """C owns one ordinary ARC claim until its promised terminal callback."""
        callback = contract.callbacks[0]
        name = contract.adapter_symbol(declaration.name)
        result_type = declaration.return_type
        returns_value = result_type.base == "CallbackResult"
        context_type = result_type.generic_args[1] if returns_value else result_type
        result_c = CType(self._types.render(result_type))
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        invoke, _values = self._boundary.stored_context_invoker(name, callback, context_type, context_symbol, True)
        parameters = [self._signatures.lower_source_param(parameter) for parameter in declaration.params]
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        arguments = [IRVar(parameter.name) for parameter in parameters]
        releases = []
        for index, parameter in enumerate(declaration.params):
            if contract.nonnull_parameters[index]:
                body.append(
                    self._boundary.native_null_guard(
                        arguments[index], f"Native call {declaration.name}: null {parameter.name}"
                    )
                )
            if (
                parameter.type.base in self._analyzed.class_table
                or parameter.type.base in self._analyzed.interface_table
            ):
                arguments[index] = self._boundary.native_lease(
                    index, parameter.type, arguments[index], parameters, body, releases
                )
        context_count = int(callback.context_index >= 0)
        visible = [index for index in range(len(parameters) - 1 + context_count) if index != callback.context_index]
        receiver = arguments[visible.index(callback.parameter_index)]
        if callback.field:
            receiver = IRFieldAccess(receiver, callback.field, arrow=True)
            body.append(
                self._boundary.native_null_guard(
                    receiver, f"Native call {declaration.name}: null callback {callback.field}"
                )
            )
            input_type = declaration.params[visible.index(callback.parameter_index)].type
            receiver = self._boundary.native_lease(
                len(parameters),
                self._analyzed.class_table[input_type.base].fields[callback.field].type,
                receiver,
                parameters,
                body,
                releases,
            )
        locals = []
        for index, projection in enumerate(contract.record_inputs):
            if projection is not None:
                arguments[index] = self._native_record_input(
                    projection,
                    arguments[index],
                    locals,
                    body,
                    declaration.name,
                    parameters[index].name,
                    parameters,
                    {record.name: record for record in contract.record_types},
                    releases,
                )
        body = [*locals, *body]
        for index, resource in enumerate(contract.resource_parameters):
            if resource:
                arguments[index] = IRCast(CType(resource), arguments[index])
        native_arguments = dict(zip(visible, arguments[:-1], strict=True))
        context_name = "__btrc_native_request"
        while any(parameter.name == context_name for parameter in parameters):
            context_name += "_"
        context_slot = IRVarDecl(context_c, context_name, init=IRCall(f"{context_symbol}_new", [receiver]))
        context = IRVar(context_name)
        body.extend(
            [
                context_slot,
                self._boundary.protect_slot(context_slot, context_type),
            ]
        )
        result = context
        if returns_value:
            result_name = "__btrc_native_result"
            while any(parameter.name == result_name for parameter in parameters):
                result_name += "_"
            result_symbol = result_c.text.removesuffix("*").strip()
            result_slot = IRVarDecl(result_c, result_name, init=IRCall(f"{result_symbol}_new", [context]))
            result = IRVar(result_name)
            body.extend([result_slot, self._boundary.protect_slot(result_slot, result_type)])
        body.extend(
            [
                IRExprStmt(IRCall(f"{context_symbol}_activate", [context, arguments[-1]])),
                IRExprStmt(self._lifetime.retain_value(context, context_type)),
            ]
        )
        if callback.field:
            descriptor = native_arguments[callback.parameter_index]
            body.extend(
                [
                    IRAssign(IRFieldAccess(descriptor, callback.field), IRFunctionRef(invoke)),
                    *(
                        IRAssign(IRFieldAccess(descriptor, field), IRCast(CType("void*"), context))
                        for field in callback.context_fields
                    ),
                ]
            )
        else:
            native_arguments[callback.parameter_index] = IRFunctionRef(invoke)
            native_arguments[callback.context_index] = IRCast(CType("void*"), context)
        native_call = IRCall(declaration.name, [native_arguments[index] for index in range(len(native_arguments))])
        if returns_value:
            value_type = self._types.render(result_type.generic_args[0])
            body.append(
                IRAssign(
                    IRFieldAccess(result, "value", arrow=True), self._exceptions.native_value(native_call, value_type)
                )
            )
        else:
            body.append(IRExprStmt(native_call))
        body.append(IRExprStmt(IRCall(f"{context_symbol}_publish", [context])))
        if returns_value:
            release_locals = []
            release = self._lifetime.release_and_clear(context, context_type, release_locals, context_c.text)
            body.extend([*release_locals, *[IRExprStmt(value) for value in release]])
        body.extend(
            [
                *releases,
                *cleanup,
                IRReturn(result),
            ]
        )
        self._session.module.function_decls.append(IRFunctionDecl(name, result_c, parameters, is_static=True))
        self._session.module.function_defs.append(
            IRFunctionDef(name=name, return_type=result_c, params=parameters, is_static=True, body=IRBlock(body))
        )

    _STATUS_SUCCESS: ClassVar[dict[str, tuple[str, str]]] = {
        "nonzero": ("!=", "0"),
        "positive": (">", "0"),
        "nonnegative": (">=", "0"),
        "zero": ("==", "0"),
    }

    def _emit_stored_c_adapter(self, declaration, contract):
        """Register a C callback the SDK stores until its unregister call returns.

        A calloc'd holder records the context and every captured unregister
        argument. The registration's token is an OwnedClosure over that holder:
        its unregister calls the SDK with the same callback, context and
        captured values; its destroy, run once the registration has drained,
        drops the external context claim the SDK held and frees the holder.
        Context slots carry the context itself, so each live registration is
        distinct to the SDK (a Win32 subclass id, its reference data).
        """
        module = self._session.module
        callback = contract.callbacks[0]
        name = contract.adapter_symbol(declaration.name)
        prefix = f"__btrc_native_{declaration.name}_stored"
        context_type = declaration.return_type
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        token_type = context_type.generic_args[1]
        token_c = CType(self._types.render(token_type))
        token_symbol = token_c.text.removesuffix("*").strip()
        invoke, _values = self._boundary.stored_context_invoker(prefix, callback, context_type, context_symbol)
        integer_context = callback.context_spelling not in {"", "pointer"}

        def context_argument(value):
            raw = IRCast(CType("void*"), value)
            if integer_context:
                return IRCast(CType(callback.context_spelling), IRCast(CType("uintptr_t"), raw))
            return raw

        parameters = [self._signatures.lower_source_param(parameter) for parameter in declaration.params]
        native_count = len(parameters) - 1 + len(callback.registration_contexts)
        visible = [index for index in range(native_count) if index not in callback.registration_contexts]
        holder_type = CType(f"struct {prefix}_holder*")
        captured = sorted(
            {source for kind, *rest in callback.unregister_arguments if kind == "captured" for source in rest}
        )
        module.struct_defs.append(
            IRStructDef(
                name=f"{prefix}_holder",
                fields=[
                    IRStructField(CType("void*"), "context"),
                    *(
                        IRStructField(CType(parameters[visible.index(source)].c_type.text), f"captured{source}")
                        for source in captured
                    ),
                ],
            )
        )
        holder = IRVar("holder")
        raw = IRVar("rawHolder")

        def status_check(value, status):
            if not status:
                return []
            operator, bound = self._STATUS_SUCCESS[status]
            return [
                IRIf(
                    IRUnaryOp(op="!", operand=IRBinOp(value, operator, IRLiteral(bound))),
                    IRBlock([IRReturn(IRLiteral("false"))]),
                )
            ]

        # Destroy: the registration has drained; drop the SDK's claim and the holder.
        stored_context = IRCast(context_c, IRFieldAccess(holder, "context", arrow=True))
        module.function_defs.append(
            IRFunctionDef(
                name=f"{prefix}_destroy",
                return_type=CType("void"),
                params=[IRParam(CType("void*"), raw.name)],
                is_static=True,
                body=IRBlock(
                    [
                        IRVarDecl(holder_type, holder.name, init=IRCast(holder_type, raw)),
                        IRIf(
                            IRFieldAccess(holder, "context", arrow=True),
                            IRBlock([IRExprStmt(self._lifetime.release_value(stored_context, context_type))]),
                        ),
                        IRExprStmt(IRCall("free", [holder])),
                    ]
                ),
            )
        )
        module.function_decls.append(
            IRFunctionDecl(f"{prefix}_destroy", CType("void"), [IRParam(CType("void*"), raw.name)], is_static=True)
        )
        # Native unregister: the same callback, context and captured values.
        unregister = callback.unregister
        unregister_arguments = []
        for kind, *rest in callback.unregister_arguments:
            if kind == "callback":
                unregister_arguments.append(IRFunctionRef(invoke))
            elif kind == "context":
                unregister_arguments.append(context_argument(IRFieldAccess(holder, "context", arrow=True)))
            else:
                unregister_arguments.append(IRFieldAccess(holder, f"captured{rest[0]}", arrow=True))
        unregister_call = IRCall(unregister.name, unregister_arguments)
        self._session.module.native_external_names.add(unregister.name)
        unregister_body = [IRVarDecl(holder_type, holder.name, init=IRCast(holder_type, raw))]
        if callback.unregister_status:
            result_c = CType(self._types.render(callback.unregister_result))
            unregister_body.append(
                IRVarDecl(result_c, "status", init=self._exceptions.native_value(unregister_call, result_c.text))
            )
            unregister_body.extend(status_check(IRVar("status"), callback.unregister_status))
        else:
            unregister_body.append(IRExprStmt(unregister_call))
        unregister_body.append(IRReturn(IRLiteral("true")))
        module.function_defs.append(
            IRFunctionDef(
                name=f"{prefix}_unregister",
                return_type=CType("bool"),
                params=[IRParam(CType("void*"), raw.name)],
                is_static=True,
                body=IRBlock(unregister_body),
            )
        )
        module.function_decls.append(
            IRFunctionDecl(f"{prefix}_unregister", CType("bool"), [IRParam(CType("void*"), raw.name)], is_static=True)
        )
        # The context's cancellation operation forwards to its token.
        token = IRVar("token")
        module.function_defs.append(
            IRFunctionDef(
                name=f"{prefix}_cancel",
                return_type=CType("bool"),
                params=[IRParam(token_c, token.name)],
                is_static=True,
                body=IRBlock([IRReturn(IRCall(f"{token_symbol}_unregister", [token]))]),
            )
        )
        module.function_decls.append(
            IRFunctionDecl(f"{prefix}_cancel", CType("bool"), [IRParam(token_c, token.name)], is_static=True)
        )
        # The registration adapter.
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        arguments = [IRVar(parameter.name) for parameter in parameters]
        releases = []
        for index, parameter in enumerate(declaration.params):
            if contract.nonnull_parameters[index]:
                body.append(
                    self._boundary.native_null_guard(
                        arguments[index], f"Native call {declaration.name}: null {parameter.name}"
                    )
                )
            if (
                parameter.type.base in self._analyzed.class_table
                or parameter.type.base in self._analyzed.interface_table
            ):
                arguments[index] = self._boundary.native_lease(
                    index, parameter.type, arguments[index], parameters, body, releases
                )
        scope = arguments[-1]
        receiver = arguments[visible.index(callback.parameter_index)]
        self._session.require_helper("__btrc_safe_calloc")
        body.append(
            IRVarDecl(
                holder_type,
                holder.name,
                init=IRCast(
                    holder_type,
                    IRCall("__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(CType(f"struct {prefix}_holder"))]),
                ),
            )
        )
        for source in captured:
            body.append(
                IRAssign(IRFieldAccess(holder, f"captured{source}", arrow=True), arguments[visible.index(source)])
            )
        token_slot = IRVarDecl(
            token_c,
            "registrationToken",
            init=IRCall(
                f"{token_symbol}_new",
                [
                    IRFunctionRef(f"{prefix}_destroy"),
                    IRCast(CType("void*"), holder),
                    IRFunctionRef(f"{prefix}_destroy"),
                    IRFunctionRef(f"{prefix}_unregister"),
                    IRCast(CType("void*"), holder),
                ],
            ),
        )
        body.extend([token_slot, self._boundary.protect_slot(token_slot, token_type)])
        context = IRVar("context")
        context_slot = IRVarDecl(
            context_c, context.name, init=IRCall(f"{context_symbol}_new", [receiver, IRFunctionRef(f"{prefix}_cancel")])
        )
        body.extend([context_slot, self._boundary.protect_slot(context_slot, context_type)])
        # The SDK holds one external claim from here until destroy.
        body.extend(
            [
                IRExprStmt(self._lifetime.retain_value(context, context_type)),
                IRAssign(IRFieldAccess(holder, "context", arrow=True), IRCast(CType("void*"), context)),
                IRExprStmt(IRCall(f"{context_symbol}_activate", [context, scope])),
            ]
        )
        native_arguments = {}
        for position, index in enumerate(visible):
            native_arguments[index] = arguments[position]
        native_arguments[callback.parameter_index] = IRFunctionRef(invoke)
        for index in callback.registration_contexts:
            native_arguments[index] = context_argument(context)
        registration = IRCall(declaration.name, [native_arguments[index] for index in range(native_count)])
        if callback.registration_status:
            operator, bound = self._STATUS_SUCCESS[callback.registration_status]
            result_c = CType(self._types.render(callback.registration_result))
            body.append(
                IRVarDecl(
                    result_c, "registrationStatus", init=self._exceptions.native_value(registration, result_c.text)
                )
            )
            body.append(
                IRIf(
                    IRUnaryOp(op="!", operand=IRBinOp(IRVar("registrationStatus"), operator, IRLiteral(bound))),
                    self._boundary.stored_activation_failure(
                        callback, context_symbol, context, f"Stored callback {declaration.name}: registration failed"
                    ),
                )
            )
        else:
            body.append(IRExprStmt(registration))
        body.append(IRExprStmt(IRCall(f"{context_symbol}_publish", [context, IRVar(token_slot.name)])))
        release_locals = []
        token_release = self._lifetime.release_and_clear(
            IRVar(token_slot.name), token_type, release_locals, token_c.text
        )
        body.extend(
            [
                *release_locals,
                *[IRExprStmt(value) for value in token_release],
                *releases,
                *cleanup,
                IRReturn(context),
            ]
        )
        module.function_decls.append(IRFunctionDecl(name, context_c, parameters, is_static=True))
        module.function_defs.append(
            IRFunctionDef(name=name, return_type=context_c, params=parameters, is_static=True, body=IRBlock(body))
        )
