"""Objective-C adapter lowering owner."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from src.compiler.python.analyzer.types import (
    TypeSystem,
)
from src.compiler.python.frontend.native_imports import (
    NativeActionProjection,
    NativeControlActionProjection,
    NativeDelegateProjection,
    NativeHeaderSource,
    NativeInstantiatedProjection,
)
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRCompoundLiteral,
    IRDeref,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionPointerTypedef,
    IRFunctionRef,
    IRGlobalDecl,
    IRIf,
    IRInclude,
    IRIndex,
    IRInitializerList,
    IRLiteral,
    IRModule,
    IRObjectiveCAutoreleasePool,
    IRObjectiveCBlock,
    IRObjectiveCClass,
    IRObjectiveCExceptionBoundary,
    IRObjectiveCMessage,
    IRObjectiveCMethod,
    IRObjectiveCSelector,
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
)
from src.compiler.python.syntax.ast.generated import (
    TypeExpr,
)

from ..types import CodegenError

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from ..calls import CallableSignatureLowerer
    from ..exceptions import ExceptionLowerer
    from ..ownership import ManagedLifetimeLowerer
    from ..session import LoweringSession
    from ..types import CTypeLowerer
    from .boundary import NativeBoundaryLowerer


class ObjcNativeLowerer:
    """Own Objective-C adapter, callback and global lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        exceptions: ExceptionLowerer,
        lifetime: ManagedLifetimeLowerer,
        boundary: NativeBoundaryLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._signatures = signatures
        self._exceptions = exceptions
        self._lifetime = lifetime
        self._boundary = boundary

    def _objective_c_unit(self, declaration):
        module = self._session.module
        native = module.native_units.setdefault(
            "ObjectiveCAdapters", IRModule(language="objective-c", error_return=module.error_return)
        )
        for header in declaration.source_file.headers:
            include = IRInclude(header=header, is_system=False)
            if include not in native.preprocessor_decls:
                native.preprocessor_decls.append(include)
        standard = IRInclude(header="stdlib.h")
        if standard not in native.preprocessor_decls:
            native.preprocessor_decls.insert(0, standard)
        records = {
            record.name: record
            for record in self._analyzed.struct_table.values()
            if isinstance(record.source_file, NativeHeaderSource) and record.source_file.language == "objective-c"
        }
        declared = {item.name for item in native.struct_defs}

        def append_record(record):
            name = f"__btrc_value_{record.name}"
            if name in declared:
                return
            declared.add(name)
            self._require_objective_c_struct(record)
            # The analyzer has validated by-value layouts. Preserve the same
            # dependency-first order as the self-hosted native declaration owner.
            for field in TypeSystem.record_fields(record):
                if not field.type.pointer_depth and field.type.base in records:
                    append_record(records[field.type.base])
            fields = [
                IRStructField(c_type=CType(text=self._types.render(field.type)), name=field.name)
                for field in TypeSystem.record_declarators(record)
            ]
            for unit in (module, native):
                unit.struct_forwards.append(IRStructForward(name=name))
                unit.struct_defs.append(IRStructDef(name=name, fields=fields))

        for record in records.values():
            append_record(record)
        return native

    @staticmethod
    def _require_objective_c_struct(record) -> None:
        """The Objective-C adapters rebuild a record member by member, which is
        wrong for a union; native union values stay refused (ref:3191-3192),
        so meeting one here is a compiler defect, never a user error."""
        if record.is_union:
            raise CodegenError(f"internal error: Objective-C record '{record.name}' is a union")

    def _objective_c_record(self, value_type):
        if value_type.pointer_depth or value_type.is_array:
            return None
        record = self._analyzed.struct_table.get(value_type.base)
        origin = getattr(record, "source_file", None)
        return record if isinstance(origin, NativeHeaderSource) and origin.language == "objective-c" else None

    def _objective_c_value(self, value_type, value, *, to_native):
        record = self._objective_c_record(value_type)
        if record is None:
            return value
        self._require_objective_c_struct(record)
        spelling = record.source_file.type_spelling if to_native else self._types.render(value_type)
        return IRCompoundLiteral(
            c_type=CType(text=spelling),
            fields=[
                (
                    field.name,
                    self._objective_c_value(
                        field.type, IRFieldAccess(obj=value, field=field.name), to_native=to_native
                    ),
                )
                for field in TypeSystem.record_fields(record)
            ],
        )

    def emit_native_global(self, declaration):
        """Expose scalar storage; object reads cross ARC as independent owned values."""
        if declaration.source_file.language == "c":
            name = f"__btrc_native_read_{declaration.name}"
            result_type = CType(text=self._types.render(declaration.type))
            result_name = "__btrc_native_global_result"
            while result_name == declaration.name:
                result_name += "_"
            result = IRVar(name=result_name)
            statements = [
                IRVarDecl(
                    c_type=result_type,
                    name=result.name,
                    init=IRCast(target_type=result_type, expr=IRVar(name=declaration.name)),
                )
            ]
            if not declaration.type.is_nullable:
                statements.append(
                    self._boundary.native_null_guard(result, f"Native global {declaration.name}: null result")
                )
            statements.append(IRExprStmt(expr=self._lifetime.retain_value(result, declaration.type)))
            statements.append(IRReturn(value=result))
            self._session.module.function_decls.append(
                IRFunctionDecl(name=name, return_type=result_type, params=[], is_static=True)
            )
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=name, return_type=result_type, params=[], is_static=True, body=IRBlock(stmts=statements)
                )
            )
            return
        native = self._objective_c_unit(declaration)
        if declaration.name in self._analyzed.native_owned_globals:
            self._emit_objective_c_object_global(declaration, native)
            return
        name = f"__btrc_objc_address_{declaration.name}"
        return_type = CType(text=self._types.render(declaration.type) + "*")
        native.function_defs.append(
            IRFunctionDef(
                name=name,
                return_type=return_type,
                params=[],
                body=IRBlock(stmts=[IRReturn(value=IRAddressOf(expr=IRVar(name=declaration.name)))]),
            )
        )
        self._session.module.function_decls.append(IRFunctionDecl(name=name, return_type=return_type, params=[]))

    def _emit_objective_c_object_global(self, declaration, native):
        module = self._session.module
        name = f"__btrc_objc_read_{declaration.name}"
        adapter = f"{name}_adapter"
        result_type = CType(text=self._types.render(declaration.type))
        result = IRVar(name="nativeResult")
        parameters = [IRParam(c_type=CType(text=result_type.text + "*"), name="nativeResult")]
        boundary = IRObjectiveCExceptionBoundary(
            body=IRBlock(
                stmts=[
                    IRAssign(
                        target=IRDeref(expr=result),
                        value=IRCast(target_type=result_type, expr=IRVar(name=declaration.name), bridge="retain"),
                    ),
                    IRReturn(value=IRLiteral(text="0")),
                ]
            ),
            failure=IRBlock(stmts=[IRReturn(value=IRLiteral(text="1"))]),
        )
        native.function_defs.append(
            IRFunctionDef(
                name=adapter,
                return_type=CType(text="int"),
                params=parameters,
                body=IRBlock(stmts=[IRObjectiveCAutoreleasePool(body=IRBlock(stmts=[boundary]))]),
            )
        )
        module.function_decls.append(IRFunctionDecl(name=adapter, return_type=CType(text="int"), params=parameters))
        self._session.require_helper("__btrc_throw")
        statements = [
            IRVarDecl(c_type=result_type, name="nativeResult", init=IRLiteral(text="0")),
            IRIf(
                condition=IRCall(callee=adapter, args=[IRAddressOf(expr=result)]),
                then_block=IRBlock(
                    stmts=[
                        IRExprStmt(
                            expr=IRCall(
                                callee="__btrc_throw",
                                helper_ref="__btrc_throw",
                                never_returns=True,
                                args=[IRLiteral(text=json.dumps(f"Objective-C exception reading {declaration.name}"))],
                            )
                        ),
                    ]
                ),
            ),
        ]
        contract = declaration.source_file.call_contract
        if contract is not None and contract.executor == "main":
            include = IRInclude(header="pthread.h")
            if include not in module.preprocessor_decls:
                module.preprocessor_decls.append(include)
            statements.insert(
                0,
                IRIf(
                    condition=IRBinOp(
                        left=IRCall(callee="pthread_main_np", args=[]), op="==", right=IRLiteral(text="0")
                    ),
                    then_block=IRBlock(
                        stmts=[
                            self._boundary.objective_c_null_guard(
                                IRLiteral(text="NULL"), f"Native global {declaration.name} requires the main thread"
                            )
                        ]
                    ),
                ),
            )
        if not declaration.type.is_nullable:
            statements.append(
                self._boundary.objective_c_null_guard(result, f"Objective-C global {declaration.name}: null result")
            )
        statements.append(IRReturn(value=result))
        module.function_decls.append(IRFunctionDecl(name=name, return_type=result_type, params=[], is_static=True))
        module.function_defs.append(
            IRFunctionDef(name=name, return_type=result_type, params=[], is_static=True, body=IRBlock(stmts=statements))
        )

    def emit_objective_c_adapters(self, declaration):
        """Keep ARC/foreign unwinding inside a generated unit; throw only after it returns."""
        module = self._session.module
        native = self._objective_c_unit(declaration)
        for info in self._analyzed.class_table.values():
            if info.native_language != "objective-c":
                continue
            forward = IRStructForward(name=f"__btrc_native_{info.name}")
            if forward not in native.struct_forwards:
                native.struct_forwards.append(forward)
                module.struct_forwards.append(forward)
        self._emit_objective_c_lifetime(declaration, native)
        self._emit_objective_c_downcast(declaration, native)
        for method in declaration.members:
            contract = declaration.source_file.methods[method.name]
            if any(callback.one_shot for callback in contract.callbacks):
                self._emit_one_shot_objective_c_adapter(declaration, method, contract, native)
                continue
            if any(getattr(callback, "scoped_super", False) for callback in contract.callbacks):
                self._emit_scoped_super_adapter(declaration, method, contract, native)
                continue
            if any(isinstance(callback, NativeInstantiatedProjection) for callback in contract.callbacks):
                self._emit_instance_instantiated_adapter(declaration, method, contract, native)
                continue
            if any(callback.unregister is not None for callback in contract.callbacks):
                self._emit_stored_objective_c_adapter(declaration, method, contract, native)
                continue
            descriptor = contract.objective_c_method
            initializer = (
                descriptor.method_family == "init" and not descriptor.class_method and descriptor.related_result
            )
            class_factory = descriptor.class_method or initializer
            callbacks = {callback.parameter_index: callback for callback in contract.callbacks}
            name = f"{declaration.name}_{method.name}"
            adapter = f"__btrc_objc_{name}"
            result_type = CType(text=self._types.render(method.return_type))
            object_return = self._analyzed.class_table.get(method.return_type.base)
            parameters = [self._signatures.lower_source_param(parameter) for parameter in method.params]
            arguments = [IRVar(name=parameter.name) for parameter in parameters]
            native_arguments = []
            for index, (parameter, argument) in enumerate(zip(method.params, arguments)):
                info = self._analyzed.class_table.get(parameter.type.base)
                if index in callbacks:
                    native_arguments.append(IRLiteral("0"))
                elif info is not None and info.native_language:
                    native_arguments.append(
                        IRCast(self._objective_c_object_type(parameter.type.base), argument, bridge="borrow")
                    )
                else:
                    native_arguments.append(self._objective_c_value(parameter.type, argument, to_native=True))
            # The adapter passes its own NSError for an error output (F1).
            native_error = IRVar("nativeError")
            for position in contract.error_outputs:
                native_arguments.insert(position, IRAddressOf(native_error))
            receiver = IRVar(name=declaration.name)
            if initializer:
                receiver = IRObjectiveCMessage(receiver, "alloc", [])
            if not class_factory:
                parameters.insert(
                    0, IRParam(c_type=CType(text=f"struct __btrc_native_{declaration.name}*"), name="self")
                )
                arguments.insert(0, IRVar(name="self"))
                receiver = IRCast(
                    target_type=self._objective_c_object_type(declaration.name),
                    expr=IRVar(name="self"),
                    bridge="borrow",
                )
            result = IRVar(name="nativeResult")
            returns_value = result_type.text != "void"
            offset = int(not class_factory)
            adapter_parameters = []
            for index, parameter in enumerate(parameters):
                callback = callbacks.get(index - offset)
                if callback is None:
                    adapter_parameters.append(parameter)
                    continue
                value_types = self._boundary.native_callback_types(callback)
                signature = IRFunctionPointerTypedef(
                    name=f"{adapter}_callback{callback.parameter_index}",
                    return_type=CType(self._types.render(callback.return_type)),
                    param_types=[CType(self._types.render(value)) for value in value_types],
                )
                module.function_pointer_typedefs.append(signature)
                native.function_pointer_typedefs.append(signature)
                adapter_parameters.extend(
                    [
                        IRParam(CType(signature.name), parameter.name),
                        IRParam(CType("void*"), parameter.name + "Context"),
                    ]
                )
                block_parameters = [
                    IRParam(CType(value), f"__btrc_block_value{position}")
                    for position, value in enumerate(callback.native_parameters)
                ]
                forwarded = IRCall(
                    callee=IRVar(parameter.name),
                    args=[
                        *[
                            IRCast(CType(self._types.render(value_type)), IRVar(value.name), bridge="borrow")
                            if (info := self._analyzed.class_table.get(value_type.base)) is not None
                            and info.native_language
                            else IRVar(value.name)
                            for value, value_type in zip(block_parameters, value_types)
                        ],
                        IRVar(parameter.name + "Context"),
                    ],
                )
                block_body = (
                    [IRExprStmt(forwarded), IRReturn()]
                    if signature.return_type.text == "void"
                    else [IRReturn(IRCast(CType(callback.native_return), forwarded))]
                )
                native_arguments[callback.parameter_index] = IRObjectiveCBlock(
                    CType(callback.native_return), block_parameters, IRBlock(block_body)
                )
            if returns_value:
                output_type = CType.qualify_volatile_object(
                    result_type.text, object_return is not None and bool(object_return.native_language)
                )
                adapter_parameters.append(IRParam(CType(f"{output_type}*"), "nativeResult"))
            if contract.error_outputs:
                adapter_parameters.append(IRParam(CType("char*"), "nativeMessage"))
            call = IRObjectiveCMessage(receiver=receiver, selector=descriptor.selector, args=native_arguments)
            record_return = self._objective_c_record(method.return_type)
            if contract.error_outputs:
                body = self._objective_c_error_call(native, call, method, result_type, record_return, returns_value)
            else:
                if object_return is not None and object_return.native_language:
                    call = IRCast(target_type=result_type, expr=call, bridge="retain")
                body = []
                if record_return is not None:
                    body.append(
                        IRVarDecl(
                            c_type=CType(text=record_return.source_file.type_spelling), name="sdkResult", init=call
                        )
                    )
                    call = self._objective_c_value(method.return_type, IRVar(name="sdkResult"), to_native=False)
                body.extend(
                    [
                        IRAssign(target=IRDeref(expr=result), value=call) if returns_value else IRExprStmt(expr=call),
                        IRReturn(value=IRLiteral(text="0")),
                    ]
                )
            boundary = IRObjectiveCExceptionBoundary(
                body=IRBlock(stmts=body), failure=IRBlock(stmts=[IRReturn(value=IRLiteral(text="1"))])
            )
            pool = IRObjectiveCAutoreleasePool(body=IRBlock(stmts=[boundary]))
            native.function_defs.append(
                IRFunctionDef(
                    name=adapter,
                    return_type=CType(text="int"),
                    params=adapter_parameters,
                    body=IRBlock(stmts=[pool]),
                )
            )
            module.function_decls.append(
                IRFunctionDecl(name=adapter, return_type=CType(text="int"), params=adapter_parameters)
            )
            self._session.require_helper("__btrc_throw")
            statements = (
                [
                    IRVarDecl(
                        c_type=result_type,
                        name="nativeResult",
                        init=IRInitializerList(elements=[IRLiteral(text="0")])
                        if (
                            method.return_type.base in self._analyzed.struct_table
                            and not method.return_type.pointer_depth
                            and not method.return_type.is_array
                        )
                        else IRLiteral(text="0"),
                    )
                ]
                if returns_value
                else []
            )
            message = IRVar("nativeMessage")
            if contract.error_outputs:
                statements.append(IRVarDecl(CType("char"), message.name, array_size=IRLiteral("1024")))
            required = [
                parameter.name
                for index, parameter in enumerate(method.params)
                if index in callbacks or (parameter.type.pointer_depth > 0 and not parameter.type.is_nullable)
            ]
            if not class_factory:
                required.insert(0, "self")
            for parameter in required:
                statements.append(
                    self._boundary.objective_c_null_guard(
                        IRVar(name=parameter), f"Objective-C call {descriptor.name}: null argument {parameter}"
                    )
                )
            argument_types = [parameter.type for parameter in method.params]
            if not class_factory:
                argument_types.insert(0, TypeExpr(base=declaration.name, pointer_depth=1))
            leases = [
                index
                for index, value_type in enumerate(argument_types)
                if index - offset in callbacks
                or ((info := self._analyzed.class_table.get(value_type.base)) is not None and info.native_language)
            ]
            releases = []
            cleanup = self._boundary.native_cleanup_scope(parameters, statements) if leases else []
            for index in leases:
                arguments[index] = self._boundary.native_lease(
                    index, argument_types[index], arguments[index], parameters, statements, releases
                )
            call_arguments = []
            for index, argument in enumerate(arguments):
                callback = callbacks.get(index - offset)
                if callback is None:
                    call_arguments.append(argument)
                else:
                    call_arguments.extend(
                        self._boundary.native_callback_context(name, callback, argument, parameters, statements)
                    )
            adapter_call = IRCall(
                callee=adapter,
                args=[
                    *call_arguments,
                    *([IRAddressOf(expr=result)] if returns_value else []),
                    *([message] if contract.error_outputs else []),
                ],
            )
            if contract.error_outputs:
                # A non-nil NSError is a BTRC exception, thrown after the
                # adapter's pool has drained; leases unwind as the throw runs.
                status = IRVar("nativeStatus")
                statements.extend(
                    [
                        IRVarDecl(CType("int"), status.name, init=adapter_call),
                        IRIf(
                            IRBinOp(status, "==", IRLiteral("2")),
                            IRBlock(
                                [
                                    IRExprStmt(
                                        IRCall("__btrc_throw", [message], helper_ref="__btrc_throw", never_returns=True)
                                    )
                                ]
                            ),
                        ),
                    ]
                )
                adapter_call = status
            statements.append(
                IRIf(
                    condition=adapter_call,
                    then_block=IRBlock(
                        stmts=[
                            IRExprStmt(
                                expr=IRCall(
                                    callee="__btrc_throw",
                                    helper_ref="__btrc_throw",
                                    never_returns=True,
                                    args=[IRLiteral(text=json.dumps(f"Objective-C exception in {descriptor.name}"))],
                                )
                            )
                        ]
                    ),
                )
            )
            if leases and object_return is not None and object_return.native_language:
                statements.append(IRExprStmt(self._lifetime.register_cleanup_slot(statements[0], method.return_type)))
            statements.extend(releases)
            flush = self._lifetime.flush_release_batch(type_exprs=[argument_types[index] for index in leases])
            if flush is not None:
                statements.append(IRExprStmt(flush))
            statements.extend(cleanup)
            if returns_value:
                if object_return is not None and object_return.native_language and not method.return_type.is_nullable:
                    statements.append(
                        self._boundary.objective_c_null_guard(
                            result, f"Objective-C call {descriptor.name}: null result"
                        )
                    )
                statements.append(IRReturn(value=result))
            module.function_decls.append(
                IRFunctionDecl(name=name, return_type=result_type, params=parameters, is_static=True)
            )
            module.function_defs.append(
                IRFunctionDef(
                    name=name,
                    return_type=result_type,
                    params=parameters,
                    is_static=True,
                    body=IRBlock(stmts=statements),
                )
            )

    def _stored_context_holder(self, prefix, native, lifetime_type, main_executor=False):
        """One ARC-captured Objective-C object transports the managed root claim.

        A main-executor holder that the SDK releases on another thread posts
        its claim's release to the main queue (rule 4 in
        native-interop-ownership.md section 1), so ARC is touched on main only.
        """
        name = prefix + "Holder"
        release = IRExprStmt(IRCall(IRVar("_release"), [IRVar("_context")]))
        if main_executor:
            for header in ("pthread.h", "dispatch/dispatch.h"):
                include = IRInclude(header=header)
                if include not in native.preprocessor_decls:
                    native.preprocessor_decls.append(include)
            release = IRIf(
                IRBinOp(IRCall("pthread_main_np", []), "!=", IRLiteral("0")),
                IRBlock([release]),
                IRBlock(
                    [
                        IRExprStmt(
                            IRCall(
                                "dispatch_async_f",
                                [IRCall("dispatch_get_main_queue", []), IRVar("_context"), IRVar("_release")],
                            )
                        )
                    ]
                ),
            )
        native.objective_c_classes.append(
            IRObjectiveCClass(
                name=name,
                superclass="NSObject",
                fields=[IRStructField(CType("void*"), "_context"), IRStructField(CType(lifetime_type), "_release")],
                methods=[
                    IRObjectiveCMethod(
                        "configure:retain:release:",
                        CType("void"),
                        [
                            IRParam(CType("void*"), "context"),
                            IRParam(CType(lifetime_type), "retainContext"),
                            IRParam(CType(lifetime_type), "releaseContext"),
                        ],
                        IRBlock(
                            [
                                IRExprStmt(IRCall(IRVar("retainContext"), [IRVar("context")])),
                                IRAssign(IRVar("_context"), IRVar("context")),
                                IRAssign(IRVar("_release"), IRVar("releaseContext")),
                            ]
                        ),
                    ),
                    IRObjectiveCMethod("context", CType("void*"), [], IRBlock([IRReturn(IRVar("_context"))])),
                    IRObjectiveCMethod(
                        "dealloc", CType("void"), [], IRBlock([IRIf(IRVar("_context"), IRBlock([release]))])
                    ),
                ],
            )
        )
        return name

    def _emit_one_shot_objective_c_adapter(self, declaration, method, contract, native):
        """One terminal block, using the same managed holder and admitted ingress."""
        module = self._session.module
        descriptor = contract.objective_c_method
        callback = contract.callbacks[0]
        name = f"{declaration.name}_{method.name}"
        prefix = f"__btrc_objc_{name}"
        context_type = method.return_type
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        self._boundary.stored_context_lifetime(prefix, context_type, context_symbol)
        invoke, values = self._boundary.stored_context_invoker(prefix, callback, context_type, context_symbol)
        lifetime_type = prefix + "_lifetime"
        invocation_type = prefix + "_callback"
        typedefs = [
            IRFunctionPointerTypedef(lifetime_type, CType("void"), [CType("void*")]),
            IRFunctionPointerTypedef(invocation_type, CType("void"), [CType(self._types.render(v)) for v in values]),
        ]
        module.function_pointer_typedefs.extend(typedefs)
        native.function_pointer_typedefs.extend(typedefs)
        holder_name = self._stored_context_holder(prefix, native, lifetime_type)
        parameters = [self._signatures.lower_source_param(parameter) for parameter in method.params]
        parameter_types = [parameter.type for parameter in method.params]
        offset = int(not descriptor.class_method)
        if offset:
            source_type = TypeExpr(base=declaration.name, pointer_depth=1)
            parameters.insert(0, IRParam(CType(self._types.render(source_type)), "self"))
            parameter_types.insert(0, source_type)
        native_receiver = (
            IRCast(self._objective_c_object_type(declaration.name), IRVar("self"), bridge="borrow")
            if offset
            else IRVar(declaration.name)
        )
        adapter_parameters = parameters[:offset]
        native_arguments = []
        for index, parameter in enumerate(parameters[offset:-1]):
            if index == callback.parameter_index:
                adapter_parameters.extend(
                    [
                        IRParam(CType(invocation_type), "invoke"),
                        IRParam(CType("void*"), "context"),
                        IRParam(CType(lifetime_type), "retainContext"),
                        IRParam(CType(lifetime_type), "releaseContext"),
                    ]
                )
                block_parameters = [
                    IRParam(CType(value), f"value{i}") for i, value in enumerate(callback.native_parameters)
                ]
                block_arguments = []
                for block_parameter, value_type in zip(block_parameters, values):
                    argument = IRVar(block_parameter.name)
                    info = self._analyzed.class_table.get(value_type.base)
                    if info is not None and info.native_language:
                        argument = IRCast(CType(self._types.render(value_type)), argument, bridge="borrow")
                    block_arguments.append(argument)
                block_arguments.append(IRObjectiveCMessage(IRVar("holder"), "context", []))
                native_arguments.append(
                    IRObjectiveCBlock(
                        CType("void"), block_parameters, IRBlock([IRExprStmt(IRCall(IRVar("invoke"), block_arguments))])
                    )
                )
            else:
                adapter_parameters.append(parameter)
                value_type = method.params[index].type
                argument = IRVar(parameter.name)
                info = self._analyzed.class_table.get(value_type.base)
                native_arguments.append(
                    IRCast(self._objective_c_object_type(value_type.base), argument, bridge="borrow")
                    if info is not None and info.native_language
                    else self._objective_c_value(value_type, argument, to_native=True)
                )
        holder = IRVar("holder")
        native_body = IRBlock(
            [
                IRVarDecl(CType(holder_name + "*"), "holder", init=IRObjectiveCMessage(IRVar(holder_name), "new", [])),
                IRIf(IRBinOp(holder, "==", IRLiteral("nil")), IRBlock([IRReturn(IRLiteral("2"))])),
                IRExprStmt(
                    IRObjectiveCMessage(
                        holder,
                        "configure:retain:release:",
                        [
                            IRVar("context"),
                            IRVar("retainContext"),
                            IRVar("releaseContext"),
                        ],
                    )
                ),
                IRExprStmt(IRObjectiveCMessage(native_receiver, descriptor.selector, native_arguments)),
                IRReturn(IRLiteral("0")),
            ]
        )
        native.function_defs.append(
            IRFunctionDef(
                name=prefix,
                return_type=CType("int"),
                params=adapter_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCAutoreleasePool(
                            IRBlock(
                                [
                                    IRObjectiveCExceptionBoundary(native_body, IRBlock([IRReturn(IRLiteral("1"))])),
                                ]
                            )
                        )
                    ]
                ),
            )
        )
        module.function_decls.append(IRFunctionDecl(prefix, CType("int"), adapter_parameters))
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        arguments = [IRVar(parameter.name) for parameter in parameters]
        releases = []
        for index, (parameter, value_type) in enumerate(zip(parameters, parameter_types)):
            if value_type.base in self._analyzed.class_table or value_type.base in self._analyzed.interface_table:
                if not value_type.is_nullable:
                    body.append(
                        self._boundary.objective_c_null_guard(
                            arguments[index], f"One-shot {descriptor.name}: null {parameter.name}"
                        )
                    )
                arguments[index] = self._boundary.native_lease(
                    index, value_type, arguments[index], parameters, body, releases
                )
        context_slot = IRVarDecl(
            context_c, "context", init=IRCall(f"{context_symbol}_new", [arguments[callback.parameter_index + offset]])
        )
        context = IRVar("context")
        body.extend(
            [
                context_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(context_slot, context_type)),
                IRExprStmt(IRCall(f"{context_symbol}_activate", [context, arguments[-1]])),
            ]
        )
        adapter_arguments = []
        for index, argument in enumerate(arguments[:-1]):
            adapter_arguments.extend(
                [
                    IRFunctionRef(invoke),
                    IRCast(CType("void*"), context),
                    IRFunctionRef(prefix + "_retain"),
                    IRFunctionRef(prefix + "_release"),
                ]
                if index == callback.parameter_index + offset
                else [argument]
            )
        body.extend(
            [
                IRVarDecl(CType("int"), "activationStatus", init=IRCall(prefix, adapter_arguments)),
                IRIf(
                    IRBinOp(IRVar("activationStatus"), "!=", IRLiteral("0")),
                    self._boundary.stored_activation_failure(
                        callback,
                        context_symbol,
                        context,
                        f"One-shot {descriptor.name}: activation failed before publication",
                    ),
                ),
                IRExprStmt(IRCall(f"{context_symbol}_publish", [context])),
                *releases,
                *cleanup,
                IRReturn(context),
            ]
        )
        module.function_decls.append(IRFunctionDecl(name, context_c, parameters, is_static=True))
        module.function_defs.append(
            IRFunctionDef(name=name, return_type=context_c, params=parameters, is_static=True, body=IRBlock(body))
        )

    def _stored_delegate_holder(self, callback, native, invocation_types, value_types):
        """Protocol methods forward through the same rooted context and C boundary."""
        holder = native.objective_c_classes[-1]
        holder.protocols = [callback.protocol]
        configure = holder.methods[0]
        for index, (method, invocation_type, parameters) in enumerate(
            zip(callback.methods, invocation_types, value_types)
        ):
            field = f"_invoke{index}"
            configure.selector += f"invoke{index}:"
            configure.params.append(IRParam(CType(invocation_type), f"invoke{index}"))
            configure.body.stmts.append(IRAssign(IRVar(field), IRVar(f"invoke{index}")))
            holder.fields.append(IRStructField(CType(invocation_type), field))
            native_parameters = [
                IRParam(CType(value), f"argument{position}") for position, value in enumerate(method.native_parameters)
            ]
            arguments = []
            for parameter, value_type in zip(native_parameters, parameters):
                value = IRVar(parameter.name)
                info = self._analyzed.class_table.get(value_type.base)
                if info is not None and info.native_language:
                    value = IRCast(CType(self._types.render(value_type)), value, bridge="borrow")
                arguments.append(value)
            invocation = IRCall(IRVar(field), [*arguments, IRVar("_context")])
            body = (
                IRExprStmt(invocation)
                if self._types.render(method.return_type) == "void"
                else IRReturn(IRCast(CType(method.native_return), invocation))
            )
            holder.methods.append(
                IRObjectiveCMethod(
                    method.native_method.selector, CType(method.native_return), native_parameters, IRBlock([body])
                )
            )
        return configure.selector

    def _stored_action_holder(self, native, invocation_type, captured_types=()):
        """The target answers btrcInvoke: from its own source only.

        A control action's holder also keeps the registration values its
        remove call repeats, read back through btrcCaptured<i>.
        """
        holder = native.objective_c_classes[-1]
        configure = holder.methods[0]
        configure.selector += "invoke:source:"
        configure.params.extend([IRParam(CType(invocation_type), "invoke"), IRParam(CType("id"), "source")])
        holder.fields.extend([IRStructField(CType(invocation_type), "_invoke"), IRStructField(CType("id"), "_source")])
        configure.body.stmts.extend(
            [IRAssign(IRVar("_invoke"), IRVar("invoke")), IRAssign(IRVar("_source"), IRVar("source"))]
        )
        for index, captured_type in enumerate(captured_types):
            configure.selector += f"captured{index}:"
            configure.params.append(IRParam(captured_type, f"captured{index}"))
            holder.fields.append(IRStructField(captured_type, f"_captured{index}"))
            configure.body.stmts.append(IRAssign(IRVar(f"_captured{index}"), IRVar(f"captured{index}")))
            holder.methods.append(
                IRObjectiveCMethod(
                    f"btrcCaptured{index}", captured_type, [], IRBlock([IRReturn(IRVar(f"_captured{index}"))])
                )
            )
        holder.methods.append(
            IRObjectiveCMethod(
                "btrcInvoke:",
                CType("void"),
                [IRParam(CType("id"), "sender")],
                IRBlock(
                    [
                        IRIf(
                            IRBinOp(IRVar("sender"), "!=", IRVar("_source")),
                            IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
                        ),
                        IRExprStmt(IRCall(IRVar("_invoke"), [IRVar("_context")])),
                    ]
                ),
            )
        )
        return configure.selector

    def _emit_stored_objective_c_adapter(self, declaration, method, contract, native):
        """Compose checked native block storage with the shared BTRC context."""
        module = self._session.module
        descriptor = contract.objective_c_method
        callback = contract.callbacks[0]
        action = isinstance(callback, NativeActionProjection)
        control = isinstance(callback, NativeControlActionProjection)
        object_callback = isinstance(
            callback, (NativeDelegateProjection, NativeActionProjection, NativeControlActionProjection)
        )
        # The projected method omits a control action's selector parameter.
        target_position = callback.parameter_index - int(control and callback.parameter_index > callback.action_index)

        captured_types = []
        if control:
            for position in callback.captured:
                value_type = method.params[position - int(position > callback.action_index)].type
                captured_types.append((position, value_type, CType(self._types.render(value_type))))
        name = f"{declaration.name}_{method.name}"
        prefix = f"__btrc_objc_{name}"
        context_type = method.return_type
        context_symbol = self._types.render(context_type).removesuffix("*").strip()
        token_type = context_type.generic_args[1]
        paired = bool(callback.unregister.signature.parameters) and not callback.unregister.class_method
        native_token_type = token_type.generic_args[1] if paired else token_type
        native_token_c = CType(self._types.render(native_token_type))
        token_symbol = self._types.render(token_type).removesuffix("*").strip()
        token_c = CType(self._types.render(token_type))
        context_c = CType(self._types.render(context_type))
        self._boundary.stored_context_lifetime(prefix, context_type, context_symbol)
        lifetime_type = prefix + "_lifetime"
        typedefs = [IRFunctionPointerTypedef(lifetime_type, CType("void"), [CType("void*")])]
        invokers = []
        invocation_types = []
        callback_types = []
        for index, projection in enumerate(callback.methods if object_callback else (callback,)):
            invocation_type = f"{prefix}_callback{index}"
            invoke, value_types = self._boundary.stored_context_invoker(
                f"{prefix}_{index}", projection, context_type, context_symbol
            )
            invokers.append(invoke)
            invocation_types.append(invocation_type)
            callback_types.append(value_types)
            typedefs.append(
                IRFunctionPointerTypedef(
                    invocation_type,
                    CType(self._types.render(self._boundary.native_callback_result(projection))),
                    [CType(self._types.render(value)) for value in value_types],
                )
            )
        for typedef in typedefs:
            module.function_pointer_typedefs.append(typedef)
            native.function_pointer_typedefs.append(typedef)
        # A block bound to the main thread (executor = "main"); delegates and
        # actions keep the caller executor.
        main_executor = not object_callback and callback.main_executor
        holder_name = self._stored_context_holder(prefix, native, lifetime_type, main_executor)
        configure_selector = (
            self._stored_action_holder(native, invocation_types[0], [c_type for _, _, c_type in captured_types])
            if action or control
            else self._stored_delegate_holder(callback, native, invocation_types, callback_types)
            if object_callback
            else "configure:retain:release:"
        )
        token = IRVar("token")
        unregister_adapter = prefix + "_unregister_adapter"
        unregister_parameters = [IRParam(native_token_c, token.name)]
        unregister_receiver = IRCast(self._objective_c_object_type(native_token_type.base), token, bridge="borrow")
        unregister_arguments = []
        if callback.unregister.class_method:
            unregister_arguments.append(unregister_receiver)
            unregister_receiver = IRVar(callback.unregister.receiver)
        if paired:
            source_type = token_type.generic_args[0]
            unregister_parameters.insert(0, IRParam(CType(self._types.render(source_type)), "source"))
            unregister_arguments.append(unregister_receiver)
            unregister_receiver = IRCast(
                self._objective_c_object_type(source_type.base), IRVar("source"), bridge="borrow"
            )
        unregister_body = [
            IRExprStmt(
                IRObjectiveCMessage(
                    unregister_receiver,
                    callback.unregister.selector,
                    [IRLiteral("nil")] if object_callback else unregister_arguments,
                )
            )
        ]
        if control:
            stored_holder = IRCast(CType(holder_name + "*"), token, bridge="borrow")
            remove_arguments = []
            for position in range(len(callback.unregister.signature.parameters)):
                if position == callback.parameter_index:
                    remove_arguments.append(IRCast(CType("id"), token, bridge="borrow"))
                elif position == callback.action_index:
                    remove_arguments.append(IRObjectiveCSelector("btrcInvoke:"))
                else:
                    index = [captured for captured, _, _ in captured_types].index(position)
                    remove_arguments.append(
                        self._objective_c_value(
                            captured_types[index][1],
                            IRObjectiveCMessage(stored_holder, f"btrcCaptured{index}", []),
                            to_native=True,
                        )
                    )
            unregister_body = [
                IRExprStmt(IRObjectiveCMessage(unregister_receiver, callback.unregister.selector, remove_arguments))
            ]
        elif object_callback:
            current = IRObjectiveCMessage(unregister_receiver, callback.getter.selector, [])
            reject = IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))])
            unregister_body.insert(0, IRIf(IRBinOp(current, "!=", IRCast(CType("id"), token, bridge="borrow")), reject))
            unregister_body.append(IRIf(IRBinOp(current, "!=", IRLiteral("nil")), reject))
            if action:
                selector = IRObjectiveCMessage(unregister_receiver, callback.action_getter.selector, [])
                unregister_body.insert(1, IRIf(IRBinOp(selector, "!=", IRObjectiveCSelector("btrcInvoke:")), reject))
                unregister_body.insert(
                    2,
                    IRExprStmt(
                        IRObjectiveCMessage(unregister_receiver, callback.action_setter.selector, [IRLiteral("NULL")])
                    ),
                )
                unregister_body.append(IRIf(IRBinOp(selector, "!=", IRLiteral("NULL")), reject))
        native.function_defs.append(
            IRFunctionDef(
                name=unregister_adapter,
                return_type=CType("void"),
                params=unregister_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCAutoreleasePool(
                            IRBlock(
                                [
                                    IRObjectiveCExceptionBoundary(
                                        IRBlock(unregister_body),
                                        IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
                                    )
                                ]
                            )
                        )
                    ]
                ),
            )
        )
        module.function_decls.append(IRFunctionDecl(unregister_adapter, CType("void"), unregister_parameters))
        unregister = prefix + "_unregister"
        unregister_body = []
        unregister_cleanup = self._boundary.native_cleanup_scope([IRParam(token_c, token.name)], unregister_body)
        unregister_values = [token]
        unregister_releases = []
        if paired:
            unregister_values = []
            for accessor, value_type in (("source", source_type), ("value", native_token_type)):
                slot = IRVarDecl(
                    CType(self._types.render(value_type)), accessor, init=IRCall(f"{token_symbol}_{accessor}", [token])
                )
                unregister_body.extend([slot, IRExprStmt(self._lifetime.register_cleanup_slot(slot, value_type))])
                value = IRVar(slot.name)
                unregister_values.append(value)
                release_locals = []
                release = self._lifetime.release_and_clear(value, value_type, release_locals, slot.c_type.text)
                unregister_releases[0:0] = [*release_locals, *[IRExprStmt(item) for item in release]]
        unregister_body.extend(
            [
                IRExprStmt(IRCall(unregister_adapter, unregister_values)),
                *unregister_releases,
                *unregister_cleanup,
                IRReturn(IRLiteral("true")),
            ]
        )
        module.function_defs.append(
            IRFunctionDef(
                name=unregister,
                return_type=CType("bool"),
                params=[IRParam(token_c, token.name)],
                is_static=True,
                body=IRBlock(unregister_body),
            )
        )
        parameters = [self._signatures.lower_source_param(parameter) for parameter in method.params]
        parameter_types = [parameter.type for parameter in method.params]
        if paired:
            parameters.insert(0, IRParam(CType(self._types.render(source_type)), "self"))
            parameter_types.insert(0, source_type)
        receiver_offset = int(paired)
        adapter_parameters = []
        native_receiver = IRVar(declaration.name)
        if paired:
            adapter_parameters.append(parameters[0])
            native_receiver = IRCast(self._objective_c_object_type(source_type.base), IRVar("self"), bridge="borrow")
        native_arguments = []
        for index, parameter in enumerate(parameters[receiver_offset:-1]):
            if index == target_position:
                adapter_parameters.extend(
                    [
                        *[
                            IRParam(CType(value), f"invoke{position}")
                            for position, value in enumerate(invocation_types)
                        ],
                        IRParam(CType("void*"), "context"),
                        IRParam(CType(lifetime_type), "retainContext"),
                        IRParam(CType(lifetime_type), "releaseContext"),
                    ]
                )
                if object_callback:
                    native_arguments.append(IRVar("holder"))
                    continue
                block_parameters = [
                    IRParam(CType(value), f"value{position}")
                    for position, value in enumerate(callback.native_parameters)
                ]
                block_arguments = []
                for block_parameter, value_type in zip(block_parameters, value_types):
                    argument = IRVar(block_parameter.name)
                    info = self._analyzed.class_table.get(value_type.base)
                    if info is not None and info.native_language:
                        argument = IRCast(CType(self._types.render(value_type)), argument, bridge="borrow")
                    block_arguments.append(argument)
                block_arguments.append(IRObjectiveCMessage(IRVar("holder"), "context", []))
                invocation = IRCall(IRVar("invoke0"), block_arguments)
                native_arguments.append(
                    IRObjectiveCBlock(
                        CType(callback.native_return),
                        block_parameters,
                        IRBlock(
                            [
                                IRExprStmt(invocation)
                                if self._types.render(callback.return_type) == "void"
                                else IRReturn(
                                    IRCast(
                                        CType(callback.native_return),
                                        invocation,
                                        bridge="transfer"
                                        if self._analyzed.class_table.get(callback.return_type.base) is not None
                                        else "",
                                    )
                                ),
                            ]
                        ),
                    )
                )
            else:
                adapter_parameters.append(parameter)
                value_type = method.params[index].type
                argument = IRVar(parameter.name)
                info = self._analyzed.class_table.get(value_type.base)
                native_arguments.append(
                    IRCast(self._objective_c_object_type(value_type.base), argument, bridge="borrow")
                    if info is not None and info.native_language
                    else self._objective_c_value(value_type, argument, to_native=True)
                )
        if control:
            native_arguments.insert(callback.action_index, IRObjectiveCSelector("btrcInvoke:"))
        adapter_parameters.append(IRParam(CType(f"{native_token_c.text} volatile*"), "nativeResult"))
        holder = IRVar("holder")
        native_body = [
            IRVarDecl(CType(holder_name + "*"), holder.name, init=IRObjectiveCMessage(IRVar(holder_name), "new", [])),
            IRIf(IRBinOp(holder, "==", IRLiteral("nil")), IRBlock([IRReturn(IRLiteral("2"))])),
            IRExprStmt(
                IRObjectiveCMessage(
                    holder,
                    configure_selector,
                    [
                        IRVar("context"),
                        IRVar("retainContext"),
                        IRVar("releaseContext"),
                        *([IRVar(f"invoke{index}") for index in range(len(invokers))] if object_callback else []),
                        *([native_receiver] if action or control else []),
                        *[
                            IRVar(parameters[receiver_offset + position - int(position > callback.action_index)].name)
                            for position, _, _ in captured_types
                        ],
                    ],
                )
            ),
            IRAssign(
                IRDeref(IRVar("nativeResult")),
                IRCast(
                    native_token_c,
                    IRObjectiveCMessage(native_receiver, descriptor.selector, native_arguments),
                    bridge="retain",
                ),
            ),
            IRReturn(IRLiteral("0")),
        ]
        if control:
            # The control adds a pair and keeps every other target; it has no slot to verify.
            native_body[-2:-1] = [
                IRExprStmt(IRObjectiveCMessage(native_receiver, descriptor.selector, native_arguments)),
                IRAssign(IRDeref(IRVar("nativeResult")), IRCast(native_token_c, holder, bridge="retain")),
            ]
        elif object_callback:
            current = IRObjectiveCMessage(native_receiver, callback.getter.selector, [])
            native_body.insert(0, IRIf(IRBinOp(current, "!=", IRLiteral("nil")), IRBlock([IRReturn(IRLiteral("3"))])))
            native_body[-2:-1] = [
                IRExprStmt(IRObjectiveCMessage(native_receiver, descriptor.selector, native_arguments)),
                IRIf(IRBinOp(current, "!=", holder), IRBlock([IRReturn(IRLiteral("4"))])),
                IRAssign(IRDeref(IRVar("nativeResult")), IRCast(native_token_c, holder, bridge="retain")),
            ]
            if action:
                selector = IRObjectiveCMessage(native_receiver, callback.action_getter.selector, [])
                native_body.insert(
                    1, IRIf(IRBinOp(selector, "!=", IRLiteral("NULL")), IRBlock([IRReturn(IRLiteral("3"))]))
                )
                native_body[-2:-2] = [
                    IRExprStmt(
                        IRObjectiveCMessage(
                            native_receiver, callback.action_setter.selector, [IRObjectiveCSelector("btrcInvoke:")]
                        )
                    ),
                    IRIf(
                        IRBinOp(selector, "!=", IRObjectiveCSelector("btrcInvoke:")),
                        IRBlock([IRReturn(IRLiteral("4"))]),
                    ),
                    IRIf(IRBinOp(current, "!=", holder), IRBlock([IRReturn(IRLiteral("4"))])),
                ]
        native.function_defs.append(
            IRFunctionDef(
                name=prefix,
                return_type=CType("int"),
                params=adapter_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCAutoreleasePool(
                            IRBlock(
                                [
                                    IRObjectiveCExceptionBoundary(
                                        IRBlock(native_body),
                                        IRBlock([IRReturn(IRLiteral("1"))]),
                                    )
                                ]
                            )
                        )
                    ]
                ),
            )
        )
        module.function_decls.append(IRFunctionDecl(prefix, CType("int"), adapter_parameters))
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        if main_executor:
            # The context is created below, so its own thread check then
            # admits entries and the final release on the main thread only.
            include = IRInclude(header="pthread.h")
            if include not in module.preprocessor_decls:
                module.preprocessor_decls.append(include)
            body.append(
                IRIf(
                    IRBinOp(IRCall("pthread_main_np", []), "==", IRLiteral("0")),
                    IRBlock(
                        [
                            self._boundary.objective_c_null_guard(
                                IRLiteral("NULL"), f"Stored callback {descriptor.name} requires the main thread"
                            )
                        ]
                    ),
                )
            )
        arguments = [IRVar(parameter.name) for parameter in parameters]
        releases = []
        for index, (parameter, value_type) in enumerate(zip(parameters, parameter_types)):
            if value_type.base in self._analyzed.class_table or value_type.base in self._analyzed.interface_table:
                if not value_type.is_nullable:
                    body.append(
                        self._boundary.objective_c_null_guard(
                            arguments[index], f"Stored callback {descriptor.name}: null {parameter.name}"
                        )
                    )
                arguments[index] = self._boundary.native_lease(
                    index, value_type, arguments[index], parameters, body, releases
                )
        if paired:
            pair_slot = IRVarDecl(token_c, "cancellationToken", init=IRCall(f"{token_symbol}_new", [arguments[0]]))
            body.extend([pair_slot, IRExprStmt(self._lifetime.register_cleanup_slot(pair_slot, token_type))])
        context_slot = IRVarDecl(
            context_c,
            "context",
            init=IRCall(
                f"{context_symbol}_new",
                [arguments[target_position + receiver_offset], IRFunctionRef(unregister)],
            ),
        )
        context = IRVar(context_slot.name)
        body.extend([context_slot, IRExprStmt(self._lifetime.register_cleanup_slot(context_slot, context_type))])
        body.append(IRExprStmt(IRCall(f"{context_symbol}_activate", [context, arguments[-1]])))
        token_slot = IRVarDecl(native_token_c, "nativeResult", init=IRLiteral("NULL"))
        body.extend([token_slot, IRExprStmt(self._lifetime.register_cleanup_slot(token_slot, native_token_type))])
        adapter_arguments = []
        for index, argument in enumerate(arguments[:-1]):
            adapter_arguments.extend(
                [
                    *[IRFunctionRef(invoke) for invoke in invokers],
                    IRCast(CType("void*"), context),
                    IRFunctionRef(prefix + "_retain"),
                    IRFunctionRef(prefix + "_release"),
                ]
                if index == target_position + receiver_offset
                else [argument]
            )
        adapter_arguments.append(IRAddressOf(IRVar(token_slot.name)))
        body.append(IRVarDecl(CType("int"), "activationStatus", init=IRCall(prefix, adapter_arguments)))
        if object_callback:
            body.append(
                IRIf(
                    IRBinOp(IRVar("activationStatus"), "==", IRLiteral("3")),
                    IRBlock(
                        [
                            IRExprStmt(IRCall(f"{context_symbol}_abortActivation", [context])),
                            self._boundary.objective_c_null_guard(
                                IRLiteral("NULL"),
                                "Native action slots are already occupied"
                                if action
                                else "Native delegate slot is already occupied",
                            ),
                        ]
                    ),
                )
            )
        body.append(
            IRIf(
                IRBinOp(IRVar("activationStatus"), "!=", IRLiteral("0")),
                self._boundary.stored_activation_failure(
                    callback,
                    context_symbol,
                    context,
                    f"Stored callback {descriptor.name}: activation failed before publication",
                ),
            )
        )
        body.append(
            IRIf(
                IRBinOp(IRVar(token_slot.name), "==", IRLiteral("NULL")),
                self._boundary.stored_activation_failure(
                    callback,
                    context_symbol,
                    context,
                    f"Stored callback {descriptor.name}: null cancellation token",
                ),
            )
        )
        published_token = IRVar(token_slot.name)
        if paired:
            published_token = IRVar(pair_slot.name)
            body.append(IRExprStmt(IRCall(f"{token_symbol}_publish", [published_token, IRVar(token_slot.name)])))
        body.append(IRExprStmt(IRCall(f"{context_symbol}_publish", [context, published_token])))
        token_release_locals = []
        token_release = self._lifetime.release_and_clear(
            IRVar(token_slot.name), native_token_type, token_release_locals, native_token_c.text
        )
        if paired:
            token_release.extend(
                self._lifetime.release_and_clear(published_token, token_type, token_release_locals, token_c.text)
            )
        body.extend(
            [
                *token_release_locals,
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

    def emit_instantiated_adapter(self, declaration, contract):
        """Name a generated adapter class to the SDK entry that instantiates it.

        The C wrapper roots the receiver in a CallbackRoot and passes the root,
        its retain function and one invoker per protocol method to the
        Objective-C unit. There the adapter keeps them in file statics for the
        generated class, takes the permanent external claim and calls the SDK
        entry with that class's name. With scope = "process" the first `-init`
        claims the root; a second instantiation or registration aborts. A
        class that extends an SDK class (a UIResponder app delegate) answers
        its instance overrides through the same root, sending super after an
        override the SDK marks NS_REQUIRES_SUPER.
        """
        module = self._session.module
        native = self._objective_c_unit(declaration)
        for info in self._analyzed.class_table.values():
            if info.native_language != "objective-c":
                continue
            forward = IRStructForward(name=f"__btrc_native_{info.name}")
            if forward not in native.struct_forwards:
                native.struct_forwards.append(forward)
                module.struct_forwards.append(forward)
        callback = contract.callbacks[0]
        prefix = f"__btrc_objc_{declaration.name}"
        root_type = TypeExpr(
            base="CallbackRoot", generic_args=[declaration.params[callback.parameter_index].type], pointer_depth=1
        )
        root_symbol = self._types.render(root_type).removesuffix("*").strip()
        self._boundary.stored_context_lifetime(prefix, root_type, root_symbol)
        lifetime_type = prefix + "_lifetime"
        typedefs = [IRFunctionPointerTypedef(lifetime_type, CType("void"), [CType("void*")])]
        invokers = []
        invocation_types = []
        callback_types = []
        for index, projection in enumerate(callback.methods):
            invocation_type = f"{prefix}_callback{index}"
            invoke, value_types = self._boundary.stored_context_invoker(
                f"{prefix}_{index}", projection, root_type, root_symbol
            )
            invokers.append(invoke)
            invocation_types.append(invocation_type)
            callback_types.append(value_types)
            typedefs.append(
                IRFunctionPointerTypedef(
                    invocation_type,
                    CType(self._types.render(self._boundary.native_callback_result(projection))),
                    [CType(self._types.render(value)) for value in value_types],
                )
            )
        for typedef in typedefs:
            module.function_pointer_typedefs.append(typedef)
            native.function_pointer_typedefs.append(typedef)
        context = IRVar(prefix + "_context")
        instances = IRVar(prefix + "_instances")
        native.global_decls.extend(
            [
                IRGlobalDecl(CType("void*"), context.name, init=IRLiteral("NULL")),
                IRGlobalDecl(CType("int"), instances.name, init=IRLiteral("0")),
                *[
                    IRGlobalDecl(CType(invocation_type), f"{prefix}_invoke{index}", init=IRLiteral("NULL"))
                    for index, invocation_type in enumerate(invocation_types)
                ],
            ]
        )

        def reject():
            return IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))])

        holder = prefix + "Holder"
        methods = [
            IRObjectiveCMethod(
                "init",
                CType("instancetype"),
                [],
                IRBlock(
                    [
                        IRAssign(IRVar("self"), IRObjectiveCMessage(IRVar("super"), "init", [])),
                        IRIf(IRBinOp(IRVar("self"), "==", IRLiteral("nil")), IRBlock([IRReturn(IRLiteral("nil"))])),
                        IRIf(
                            IRBinOp(
                                IRBinOp(instances, "!=", IRLiteral("0")),
                                "||",
                                IRBinOp(context, "==", IRLiteral("NULL")),
                            ),
                            reject(),
                        ),
                        IRAssign(instances, IRLiteral("1")),
                        IRReturn(IRVar("self")),
                    ]
                ),
            )
        ]
        for index, (method, value_types) in enumerate(zip(callback.methods, callback_types)):
            native_parameters, arguments = self._instantiated_arguments(method, value_types)
            invocation = IRCall(IRVar(f"{prefix}_invoke{index}"), [*arguments, context])
            body = (
                [IRExprStmt(invocation)]
                if self._types.render(method.return_type) == "void"
                else self._instantiated_result(method, invocation)
            )
            if method.native_method.requires_super:
                # An override of a superclass method the SDK marks
                # NS_REQUIRES_SUPER: the superclass's part follows the receiver.
                body.append(
                    IRExprStmt(
                        IRObjectiveCMessage(
                            IRVar("super"),
                            method.native_method.selector,
                            [IRVar(parameter.name) for parameter in native_parameters],
                        )
                    )
                )
            methods.append(
                IRObjectiveCMethod(
                    method.native_method.selector, CType(method.native_return), native_parameters, IRBlock(body)
                )
            )
        native.objective_c_classes.append(
            IRObjectiveCClass(
                name=holder,
                superclass=callback.superclass or "NSObject",
                methods=methods,
                protocols=[callback.protocol],
            )
        )
        parameters = [self._signatures.lower_source_param(parameter) for parameter in declaration.params]
        result_type = CType(self._types.render(declaration.return_type))
        returns = result_type.text != "void"
        adapter_parameters = [
            parameter for index, parameter in enumerate(parameters) if index != callback.parameter_index
        ]
        adapter_parameters.extend(
            [
                *[IRParam(CType(value), f"invoke{index}") for index, value in enumerate(invocation_types)],
                IRParam(CType("void*"), "context"),
                IRParam(CType(lifetime_type), "retainContext"),
            ]
        )
        native_arguments = []
        for index, (parameter, source) in enumerate(zip(parameters, declaration.params)):
            if index == callback.parameter_index:
                native_arguments.append(IRVar("className"))
                continue
            argument = IRVar(parameter.name)
            info = self._analyzed.class_table.get(source.type.base)
            native_arguments.append(
                IRCast(self._objective_c_object_type(source.type.base), argument, bridge="borrow")
                if info is not None and info.native_language
                else argument
            )
        call = IRCall(declaration.name, native_arguments)
        native_body = [
            IRIf(IRBinOp(context, "!=", IRLiteral("NULL")), reject()),
            IRExprStmt(IRCall(IRVar("retainContext"), [IRVar("context")])),
            IRAssign(context, IRVar("context")),
            *[IRAssign(IRVar(f"{prefix}_invoke{index}"), IRVar(f"invoke{index}")) for index in range(len(invokers))],
            IRVarDecl(
                CType("NSString*"),
                "className",
                init=IRCall("NSStringFromClass", [IRObjectiveCMessage(IRVar(holder), "class", [])]),
            ),
            IRReturn(call) if returns else IRExprStmt(call),
        ]
        native.function_defs.append(
            IRFunctionDef(
                name=prefix,
                return_type=result_type,
                params=adapter_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCAutoreleasePool(
                            IRBlock([IRObjectiveCExceptionBoundary(IRBlock(native_body), reject())])
                        )
                    ]
                ),
            )
        )
        module.function_decls.append(IRFunctionDecl(prefix, result_type, adapter_parameters))
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        arguments = [IRVar(parameter.name) for parameter in parameters]
        for index, nonnull in enumerate(contract.nonnull_parameters):
            if nonnull:
                body.append(
                    self._boundary.native_null_guard(
                        arguments[index], f"Native call {declaration.name}: null argument {parameters[index].name}"
                    )
                )
        root_slot = IRVarDecl(
            CType(self._types.render(root_type)),
            "root",
            init=IRCall(f"{root_symbol}_new", [arguments[callback.parameter_index]]),
        )
        body.extend([root_slot, IRExprStmt(self._lifetime.register_cleanup_slot(root_slot, root_type))])
        adapter_arguments = [argument for index, argument in enumerate(arguments) if index != callback.parameter_index]
        adapter_arguments.extend(
            [
                *[IRFunctionRef(invoke) for invoke in invokers],
                IRCast(CType("void*"), IRVar(root_slot.name)),
                IRFunctionRef(prefix + "_retain"),
            ]
        )
        call = IRCall(prefix, adapter_arguments)
        if returns:
            body.append(IRVarDecl(result_type, "result", init=call))
            body.extend(cleanup)
            body.append(IRReturn(IRVar("result")))
        else:
            body.append(IRExprStmt(call))
            body.extend(cleanup)
        name = contract.adapter_symbol(declaration.name)
        module.function_decls.append(IRFunctionDecl(name, result_type, parameters, is_static=True))
        module.function_defs.append(
            IRFunctionDef(name=name, return_type=result_type, params=parameters, body=IRBlock(body), is_static=True)
        )

    def _instantiated_arguments(self, method, value_types):
        """A generated instantiated class's native parameters and the invoker arguments they become."""
        parameters = [
            IRParam(CType(value), f"argument{position}") for position, value in enumerate(method.native_parameters)
        ]
        arguments = []
        for parameter, value_type in zip(parameters, value_types):
            value = IRVar(parameter.name)
            info = self._analyzed.class_table.get(value_type.base)
            if info is not None and info.native_language:
                value = IRCast(CType(self._types.render(value_type)), value, bridge="borrow")
            else:
                # An SDK record (a drawRect: rectangle) becomes its BTRC record value.
                value = self._objective_c_value(value_type, value, to_native=False)
            arguments.append(value)
        return parameters, arguments

    def _instantiated_result(self, method, invocation, before_return=()):
        """Return one protocol method's result from a generated instantiated class.

        A managed object result is the receiver's own claim, transferred to
        ARC; null for an SDK non-null object result terminates here.
        """
        info = self._analyzed.class_table.get(method.return_type.base)
        managed = info is not None and bool(info.native_language)
        value = IRCast(CType(method.native_return), invocation, bridge="transfer" if managed else "")
        statements = [IRVarDecl(CType(method.native_return), "result", init=value), *before_return]
        if managed and not method.return_type.is_nullable:
            statements.append(
                IRIf(
                    IRBinOp(IRVar("result"), "==", IRLiteral("nil")),
                    IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
                )
            )
        statements.append(IRReturn(IRVar("result")))
        return statements

    def _instantiated_receiver_creator(self, prefix, callback, factory_root, receiver_root):
        """Enter the rooted factory, call create() and root the receiver it returns for one instance.

        The new root carries one claim, which the instance owns.
        """
        factory_type, receiver_type = factory_root.generic_args[0], receiver_root.generic_args[0]
        factory_symbol = self._types.render(factory_root).removesuffix("*").strip()
        receiver_symbol = self._types.render(receiver_root).removesuffix("*").strip()
        parameters = [IRParam(CType("void*"), "rawFactory")]
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        context = IRCast(CType(self._types.render(factory_root)), IRVar("rawFactory"))
        factory_slot = IRVarDecl(
            CType(self._types.render(factory_type)), "factory", init=IRCall(f"{factory_symbol}_enter", [context])
        )
        receiver_slot = IRVarDecl(CType(self._types.render(receiver_type)), "receiver", init=IRLiteral("NULL"))
        factory, receiver = IRVar(factory_slot.name), IRVar(receiver_slot.name)
        body.extend(
            [
                factory_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(factory_slot, factory_type)),
                receiver_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(receiver_slot, receiver_type)),
                IRIf(
                    factory,
                    IRBlock(
                        [
                            IRAssign(receiver, IRCall(f"{callback.factory}_create", [factory])),
                            IRExprStmt(IRCall(f"{factory_symbol}_leave", [context])),
                        ]
                    ),
                ),
                self._boundary.native_null_guard(receiver, "Instantiated adapter factory returned no receiver"),
                IRVarDecl(
                    CType(self._types.render(receiver_root)), "root", init=IRCall(f"{receiver_symbol}_new", [receiver])
                ),
            ]
        )
        release_locals = []
        releases = [
            *self._lifetime.release_and_clear(
                receiver, receiver_type, release_locals, self._types.render(receiver_type)
            ),
            *self._lifetime.release_and_clear(factory, factory_type, release_locals, self._types.render(factory_type)),
        ]
        body.extend(
            [
                *release_locals,
                *[IRExprStmt(value) for value in releases],
                *cleanup,
                *self._exceptions.pop_try_frames(1),
                IRReturn(IRCast(CType("void*"), IRVar("root"))),
            ]
        )
        name = prefix + "_create"
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=name,
                return_type=CType("void*"),
                params=parameters,
                is_static=True,
                body=self._exceptions.native_callback_boundary(IRBlock(body)),
            )
        )
        return name

    def _super_admission_thunks(self, prefix, callback, context_type, entry_type):
        """One entered receiver survives the before/super/after native extent."""
        module = self._session.module
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        receiver_type = context_type.generic_args[0]
        receiver_c = CType(self._types.render(receiver_type))
        entry = IRVar("entry")
        raw_receiver = IRFieldAccess(entry, "receiver", arrow=True)
        receiver = IRCast(receiver_c, raw_receiver)
        context = IRCast(context_c, IRVar("rawContext"))
        failed = IRFieldAccess(entry, "failed", arrow=True)
        error = IRFieldAccess(entry, "error", arrow=True)
        self._session.require_helper("__btrc_copy_error_message")

        def boundary(body):
            return self._exceptions.native_callback_boundary(
                IRBlock([*body, *self._exceptions.pop_try_frames(1)]),
                IRBlock(
                    [
                        IRIf(
                            IRUnaryOp("!", failed),
                            IRBlock(
                                [
                                    IRExprStmt(
                                        IRCall(
                                            "__btrc_copy_error_message",
                                            [error, IRSizeof(error), IRFieldAccess(IRVar("__btrc_tls"), "error_msg")],
                                            helper_ref="__btrc_copy_error_message",
                                        )
                                    ),
                                    IRAssign(failed, IRLiteral("true")),
                                ]
                            ),
                        )
                    ]
                ),
            )

        def define(suffix, result, parameters, body):
            name = prefix + suffix
            module.function_defs.append(
                IRFunctionDef(
                    name=name, return_type=CType(result), params=parameters, body=IRBlock(body), is_static=True
                )
            )
            return name

        common = [IRParam(CType("void*"), "rawContext"), IRParam(entry_type, "entry")]
        before_names, after_names, value_types = [], [], []
        for index, projection in enumerate(callback.methods):
            values = self._boundary.native_callback_types(projection)[:-1]
            value_types.append(values)
            parameters = [
                *common,
                *[
                    IRParam(CType(self._types.render(value)), f"argument{position}")
                    for position, value in enumerate(values)
                ],
            ]
            body = [IRAssign(raw_receiver, IRCast(CType("void*"), IRCall(f"{context_symbol}_enter", [context])))]
            invocation_body = []
            cleanup = self._boundary.native_cleanup_scope(parameters, invocation_body)
            arguments, releases = [], []
            for position, value in enumerate(values):
                if not projection.super_before_arguments:
                    continue
                argument = IRVar(f"argument{position}")
                info = self._analyzed.class_table.get(value.base)
                if info is not None and info.native_language:
                    if not value.is_nullable:
                        invocation_body.append(
                            self._boundary.objective_c_null_guard(argument, "super-admission: null argument")
                        )
                    argument = self._boundary.native_lease(
                        position, value, argument, parameters, invocation_body, releases
                    )
                arguments.append(argument)
            invocation_body.extend(
                [
                    IRAssign(
                        IRVar("admitted"),
                        IRCall(f"{callback.interface}_{projection.method_name}", [receiver, *arguments]),
                    ),
                    *releases,
                    *cleanup,
                ]
            )
            body.append(IRIf(raw_receiver, IRBlock(invocation_body)))
            before_names.append(
                define(
                    f"_before{index}",
                    "bool",
                    parameters,
                    [
                        IRVarDecl(CType("bool"), "admitted", init=IRLiteral("false")),
                        boundary(body),
                        IRReturn(IRBinOp(IRUnaryOp("!", failed), "&&", IRVar("admitted"))),
                    ],
                )
            )
            after_names.append(
                define(
                    f"_after{index}",
                    "void",
                    [*common, IRParam(CType("bool"), "invokedSuper"), IRParam(CType("bool"), "nativeFailed")],
                    [
                        boundary(
                            [
                                IRIf(
                                    raw_receiver,
                                    IRBlock(
                                        [
                                            IRExprStmt(
                                                IRCall(
                                                    f"{callback.interface}_{projection.super_after}",
                                                    [receiver, IRVar("invokedSuper"), IRVar("nativeFailed")],
                                                )
                                            )
                                        ]
                                    ),
                                )
                            ]
                        ),
                    ],
                )
            )
        # The receiver's claim belongs to this extent, outside each hook's
        # unwind cleanups. Leave and release are separate contained operations.
        finish = define(
            "_finish",
            "void",
            common,
            [
                IRIf(
                    raw_receiver,
                    IRBlock(
                        [
                            boundary(
                                [IRIf(failed, IRBlock([IRExprStmt(IRCall(f"{context_symbol}_cancel", [context]))]))]
                            ),
                            boundary([IRExprStmt(IRCall(f"{context_symbol}_leave", [context]))]),
                            IRVarDecl(receiver_c, "receiver", init=receiver),
                            IRAssign(raw_receiver, IRLiteral("NULL")),
                            boundary([IRExprStmt(self._lifetime.release_value(IRVar("receiver"), receiver_type))]),
                            boundary([IRExprStmt(IRCall(f"{context_symbol}_pollCompletion", [context]))]),
                        ]
                    ),
                )
            ],
        )
        cancel = define(
            "_cancelContext",
            "void",
            [IRParam(CType("void*"), "rawContext")],
            [
                self._exceptions.native_callback_boundary(
                    IRBlock(
                        [
                            IRExprStmt(IRCall(f"{context_symbol}_cancel", [context])),
                            *self._exceptions.pop_try_frames(1),
                        ]
                    )
                )
            ],
        )
        failure = define(
            "_failed",
            "void",
            [IRParam(entry_type, "entry")],
            [
                IRIf(
                    failed,
                    IRBlock(
                        [
                            IRExprStmt(
                                IRCall("fputs", [IRLiteral('"BTRC native callback failed: "'), IRVar("stderr")])
                            ),
                            IRExprStmt(IRCall("fputs", [error, IRVar("stderr")])),
                            IRExprStmt(IRCall("abort", [], never_returns=True)),
                        ]
                    ),
                ),
            ],
        )
        return before_names, after_names, value_types, finish, cancel, failure

    def _emit_scoped_super_adapter(self, declaration, method, contract, native):
        """Construct one scoped subclass; each override gates one call to super."""
        module = self._session.module
        callback = contract.callbacks[0]
        prefix = f"__btrc_objc_{declaration.name}_{method.name}"
        context_type = TypeExpr(
            base="CallbackContext",
            generic_args=[method.params[0].type, TypeExpr(base="void", pointer_depth=1)],
            pointer_depth=1,
        )
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        self._boundary.stored_context_lifetime(prefix, context_type, context_symbol)
        native.function_decls.append(
            IRFunctionDecl(f"__btrc_objc_{declaration.name}_release", CType("void"), [IRParam(CType("void*"), "value")])
        )
        entry_name = prefix + "Entry"
        entry_c = CType(f"struct {entry_name}")
        entry_pointer = CType(entry_c.text + "*")
        record = IRStructDef(
            entry_name,
            [
                IRStructField(CType("void*"), "receiver"),
                IRStructField(CType("bool"), "failed"),
                IRStructField(CType("char"), "error", array_size=IRLiteral("1024")),
            ],
        )
        for unit in (module, native):
            unit.struct_forwards.append(IRStructForward(entry_name))
            unit.struct_defs.append(record)
        before, after, values, finish, cancel, failure = self._super_admission_thunks(
            prefix, callback, context_type, entry_pointer
        )
        definitions = [
            IRFunctionPointerTypedef(prefix + "Lifetime", CType("void"), [CType("void*")]),
            IRFunctionPointerTypedef(prefix + "Finish", CType("void"), [CType("void*"), entry_pointer]),
            IRFunctionPointerTypedef(prefix + "Failure", CType("void"), [entry_pointer]),
            IRFunctionPointerTypedef(
                prefix + "After", CType("void"), [CType("void*"), entry_pointer, CType("bool"), CType("bool")]
            ),
        ]
        for index, arguments in enumerate(values):
            definitions.append(
                IRFunctionPointerTypedef(
                    f"{prefix}Before{index}",
                    CType("bool"),
                    [CType("void*"), entry_pointer, *[CType(self._types.render(value)) for value in arguments]],
                )
            )
        for unit in (module, native):
            unit.function_pointer_typedefs.extend(definitions)
        include = IRInclude("pthread.h")
        if include not in native.preprocessor_decls:
            native.preprocessor_decls.append(include)
        holder_name = prefix + "Holder"
        holder_c = CType(holder_name + "*")
        native_context = IRVar("_context")
        raw = IRVar("context")
        fields = [
            IRStructField(CType("void*"), "_context"),
            IRStructField(CType("pthread_t"), "_executor"),
            IRStructField(CType("bool"), "_configured"),
        ]
        configure_parameters = [IRParam(CType("void*"), "context")]
        configure = [IRAssign(IRVar("_executor"), IRCall("pthread_self", []))]
        transports = [
            ("retain", prefix + "Lifetime"),
            ("release", prefix + "Lifetime"),
            ("cancel", prefix + "Lifetime"),
            ("finish", prefix + "Finish"),
            ("failed", prefix + "Failure"),
        ]
        for index in range(len(values)):
            transports.extend([(f"before{index}", f"{prefix}Before{index}"), (f"after{index}", prefix + "After")])
        configure_selector = "btrcConfigure:"
        for name, value_type in transports:
            fields.append(IRStructField(CType(value_type), "_" + name))
            configure_parameters.append(IRParam(CType(value_type), name))
            configure_selector += name + ":"
            configure.append(IRAssign(IRVar("_" + name), IRVar(name)))
        configure.extend(
            [
                IRExprStmt(IRCall(IRVar("_retain"), [raw])),
                IRAssign(native_context, raw),
                IRAssign(IRVar("_configured"), IRLiteral("true")),
            ]
        )
        wrong_thread = IRIf(
            IRBinOp(IRCall("pthread_equal", [IRVar("_executor"), IRCall("pthread_self", [])]), "==", IRLiteral("0")),
            IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
        )
        methods = [IRObjectiveCMethod(configure_selector, CType("void"), configure_parameters, IRBlock(configure))]
        methods.append(
            IRObjectiveCMethod(
                "btrcUnregister",
                CType("BOOL"),
                [],
                IRBlock(
                    [
                        wrong_thread,
                        IRVarDecl(CType("void*"), "context", init=native_context),
                        IRAssign(native_context, IRLiteral("NULL")),
                        IRIf(raw, IRBlock([IRExprStmt(IRCall(IRVar("_release"), [raw]))])),
                        IRReturn(IRLiteral("YES")),
                    ]
                ),
            )
        )
        for index, projection in enumerate(callback.methods):
            parameters, arguments = self._instantiated_arguments(
                projection, [*values[index], TypeExpr(base="void", pointer_depth=1)]
            )
            returns = projection.return_type.base != "void"
            refused_result = "YES" if projection.super_refused_result else "NO"
            early = IRReturn(IRLiteral(refused_result)) if returns else IRReturn()
            entry = IRAddressOf(IRVar("entry"))
            body = [
                IRIf(IRUnaryOp("!", IRVar("_configured")), IRBlock([early])),
                wrong_thread,
                IRIf(IRUnaryOp("!", native_context), IRBlock([early])),
                IRVarDecl(CType("void*"), "selfPin", init=IRCast(CType("void*"), IRVar("self"), bridge="retain")),
                IRVarDecl(CType("void*"), "context", init=native_context),
                IRExprStmt(IRCall(IRVar("_retain"), [raw])),
                IRVarDecl(entry_c, "entry", init=IRInitializerList([IRLiteral("0")])),
                IRVarDecl(CType("bool"), "invokedSuper", init=IRLiteral("false")),
                IRVarDecl(CType("bool"), "nativeFailed", init=IRLiteral("false")),
            ]
            argument_releases = []
            for position, (parameter, value) in enumerate(zip(parameters, values[index], strict=True)):
                info = self._analyzed.class_table.get(value.base)
                if info is None or not info.native_language:
                    continue
                # The explicit pin must end before a fatal callback report;
                # an implicit ARC parameter claim would survive until return.
                parameter.c_type = CType(parameter.c_type.text + " __unsafe_unretained")
                pin = IRVar(f"argumentPin{position}")
                body.append(
                    IRVarDecl(
                        CType("void*"), pin.name, init=IRCast(CType("void*"), IRVar(parameter.name), bridge="retain")
                    )
                )
                release_name = f"__btrc_objc_{value.base}_release"
                native.function_decls.append(
                    IRFunctionDecl(release_name, CType("void"), [IRParam(CType("void*"), "value")])
                )
                argument_releases.insert(0, IRExprStmt(IRCall(release_name, [pin])))
            if returns:
                body.append(IRVarDecl(CType(projection.native_return), "result", init=IRLiteral(refused_result)))
            super_call = IRObjectiveCMessage(
                IRVar("super"), projection.native_method.selector, [IRVar(parameter.name) for parameter in parameters]
            )
            body.extend(
                [
                    IRIf(
                        IRCall(IRVar(f"_before{index}"), [raw, entry, *arguments]),
                        IRBlock(
                            [
                                IRAssign(IRVar("invokedSuper"), IRLiteral("true")),
                                IRObjectiveCExceptionBoundary(
                                    IRBlock(
                                        [IRAssign(IRVar("result"), super_call) if returns else IRExprStmt(super_call)]
                                    ),
                                    IRBlock([IRAssign(IRVar("nativeFailed"), IRLiteral("true"))]),
                                ),
                            ]
                        ),
                    ),
                    IRExprStmt(
                        IRCall(IRVar(f"_after{index}"), [raw, entry, IRVar("invokedSuper"), IRVar("nativeFailed")])
                    ),
                    IRExprStmt(IRCall(IRVar("_finish"), [raw, entry])),
                    *argument_releases,
                    # Save the failure thunk before releasing native self.
                    IRVarDecl(CType(prefix + "Failure"), "failed", init=IRVar("_failed")),
                    IRExprStmt(IRCall(IRVar("_release"), [raw])),
                    IRExprStmt(IRCall(f"__btrc_objc_{declaration.name}_release", [IRVar("selfPin")])),
                    IRExprStmt(IRCall(IRVar("failed"), [entry])),
                ]
            )
            if returns:
                body.append(IRReturn(IRVar("result")))
            methods.append(
                IRObjectiveCMethod(
                    projection.native_method.selector, CType(projection.native_return), parameters, IRBlock(body)
                )
            )
        methods.append(
            IRObjectiveCMethod(
                "dealloc",
                CType("void"),
                [],
                IRBlock(
                    [
                        IRIf(
                            native_context,
                            IRBlock(
                                [
                                    wrong_thread,
                                    IRVarDecl(CType("void*"), "context", init=native_context),
                                    IRExprStmt(IRCall(IRVar("_retain"), [raw])),
                                    IRExprStmt(IRCall(IRVar("_cancel"), [raw])),
                                    IRExprStmt(IRCall(IRVar("_release"), [raw])),
                                ]
                            ),
                        ),
                    ]
                ),
            )
        )
        native.objective_c_classes.append(
            IRObjectiveCClass(holder_name, callback.superclass, fields=fields, methods=methods)
        )
        cancel_parameters = [IRParam(CType("void*"), "token")]
        cancel_name = prefix + "Unregister"
        module.function_decls.append(IRFunctionDecl(cancel_name, CType("bool"), cancel_parameters))
        native.function_defs.append(
            IRFunctionDef(
                name=cancel_name,
                return_type=CType("bool"),
                params=cancel_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCExceptionBoundary(
                            IRBlock(
                                [
                                    IRReturn(
                                        IRObjectiveCMessage(
                                            IRCast(holder_c, IRVar("token"), bridge="borrow"), "btrcUnregister", []
                                        )
                                    ),
                                ]
                            ),
                            IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
                        )
                    ]
                ),
            )
        )
        source_parameters = [self._signatures.lower_source_param(parameter) for parameter in method.params]
        result_c = CType(self._types.render(method.return_type))
        adapter_parameters = [
            IRParam(CType("void*"), "context"),
            *[IRParam(CType(value_type), name) for name, value_type in transports],
            *source_parameters[2:],
            IRParam(CType(result_c.text + " volatile*"), "nativeResult"),
        ]
        init_arguments = []
        for parameter, source in zip(source_parameters[2:], method.params[2:], strict=True):
            info = self._analyzed.class_table.get(source.type.base)
            value = IRVar(parameter.name)
            init_arguments.append(
                IRCast(self._objective_c_object_type(source.type.base), value, bridge="borrow")
                if info is not None and info.native_language
                else self._objective_c_value(source.type, value, to_native=True)
            )
        configured = IRVar("created")
        native_body = [
            IRVarDecl(
                holder_c,
                "created",
                init=IRObjectiveCMessage(
                    IRObjectiveCMessage(IRVar(holder_name), "alloc", []), callback.initializer.selector, init_arguments
                ),
            ),
            IRIf(IRUnaryOp("!", configured), IRBlock([IRReturn(IRLiteral("1"))])),
            IRExprStmt(
                IRObjectiveCMessage(configured, configure_selector, [raw, *[IRVar(name) for name, _ in transports]])
            ),
            IRAssign(IRDeref(IRVar("nativeResult")), IRCast(result_c, configured, bridge="retain")),
            IRReturn(IRLiteral("0")),
        ]
        native.function_defs.append(
            IRFunctionDef(
                name=prefix,
                return_type=CType("int"),
                params=adapter_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCAutoreleasePool(
                            IRBlock(
                                [
                                    IRObjectiveCExceptionBoundary(
                                        IRBlock(native_body), IRBlock([IRReturn(IRLiteral("1"))])
                                    )
                                ]
                            )
                        )
                    ]
                ),
            )
        )
        module.function_decls.append(IRFunctionDecl(prefix, CType("int"), adapter_parameters))
        body = [IRVarDecl(result_c, "nativeResult", init=IRLiteral("NULL"))]
        cleanup = self._boundary.native_cleanup_scope(source_parameters, body)
        body.append(self._boundary.objective_c_null_guard(IRVar("receiver"), "super-admission requires a receiver"))
        body.append(self._boundary.objective_c_null_guard(IRVar("scope"), "super-admission requires a scope"))
        context = IRVar("context")
        context_slot = IRVarDecl(
            context_c, "context", init=IRCall(f"{context_symbol}_new", [IRVar("receiver"), IRFunctionRef(cancel_name)])
        )
        body.extend(
            [
                context_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(context_slot, context_type)),
            ]
        )
        callbacks = [prefix + "_retain", prefix + "_release", cancel, finish, failure]
        for index in range(len(values)):
            callbacks.extend([before[index], after[index]])
        arguments = [IRCast(CType("void*"), context), *[IRFunctionRef(value) for value in callbacks]]
        argument_releases = []
        for index, (parameter, source) in enumerate(zip(source_parameters[2:], method.params[2:], strict=True), 2):
            argument = IRVar(parameter.name)
            info = self._analyzed.class_table.get(source.type.base)
            if info is not None and info.native_language:
                if not source.type.is_nullable:
                    body.append(
                        self._boundary.objective_c_null_guard(argument, "super-admission: null initializer argument")
                    )
                argument = self._boundary.native_lease(
                    index, source.type, argument, source_parameters, body, argument_releases
                )
            arguments.append(argument)
        body.append(IRExprStmt(IRCall(f"{context_symbol}_activate", [context, IRVar("scope")])))
        arguments.append(IRAddressOf(IRVar("nativeResult")))
        self._session.require_helper("__btrc_throw")
        body.extend(
            [
                IRIf(
                    IRCall(prefix, arguments),
                    IRBlock(
                        [
                            IRExprStmt(IRCall(f"{context_symbol}_abortActivation", [context])),
                            IRExprStmt(
                                IRCall(
                                    "__btrc_throw",
                                    [IRLiteral('"super-admission initializer failed before publication"')],
                                    helper_ref="__btrc_throw",
                                    never_returns=True,
                                )
                            ),
                        ]
                    ),
                ),
                IRExprStmt(self._lifetime.register_cleanup_slot(body[0], method.return_type)),
                IRExprStmt(
                    IRCall(f"{context_symbol}_publish", [context, IRCast(CType("void*"), IRVar("nativeResult"))])
                ),
            ]
        )
        release_locals = []
        releases = self._lifetime.release_and_clear(context, context_type, release_locals, context_c.text)
        body.extend(
            [
                *release_locals,
                *[IRExprStmt(value) for value in releases],
                *argument_releases,
                *cleanup,
                IRReturn(IRVar("nativeResult")),
            ]
        )
        name = f"{declaration.name}_{method.name}"
        module.function_decls.append(IRFunctionDecl(name, result_c, source_parameters, is_static=True))
        module.function_defs.append(
            IRFunctionDef(name=name, return_type=result_c, params=source_parameters, body=IRBlock(body), is_static=True)
        )

    def _emit_instance_instantiated_adapter(self, declaration, method, contract, native):
        """Hand the SDK a generated class it instantiates once per instance (scope = "instance").

        `-[UISceneConfiguration setDelegateClass:]` takes a class, and UIKit
        creates one delegate per scene. The C wrapper roots the factory in a
        CallbackRoot. The Objective-C unit keeps that root, the receiver
        creator and one invoker per protocol method in file statics, replacing
        and then releasing a previous factory, and passes the generated
        class. Each `-init` takes a new receiver root from the factory, and
        each method pins that root for its call. After the terminal method
        returns the instance releases its receiver: later void methods do
        nothing and value methods abort. `-dealloc` releases a receiver still
        held. Instances that already exist keep their receivers when the
        factory is replaced.

        A subclass adapter (`callback.initializer`) extends its SDK
        superclass instead of NSObject. Its BTRC entry is the superclass's
        designated initializer: the call registers the factory the same way,
        then sends that initializer to a new instance, whose override sends it
        to super before claiming its receiver. A class override enters the
        factory and resolves the class name it returns. An override the SDK
        marks NS_REQUIRES_SUPER sends super after BTRC returns, also when the
        instance has no receiver.
        """
        module = self._session.module
        descriptor = contract.objective_c_method
        callback = contract.callbacks[0]
        subclass = callback.initializer is not None
        prefix = f"__btrc_objc_{declaration.name}_{method.name}"
        factory_type = method.params[callback.parameter_index].type
        factory_root = TypeExpr(base="CallbackRoot", generic_args=[factory_type], pointer_depth=1)
        receiver_root = TypeExpr(
            base="CallbackRoot", generic_args=[TypeExpr(base=callback.interface, pointer_depth=1)], pointer_depth=1
        )
        factory_symbol = self._types.render(factory_root).removesuffix("*").strip()
        receiver_symbol = self._types.render(receiver_root).removesuffix("*").strip()
        self._boundary.stored_context_lifetime(prefix, factory_root, factory_symbol)
        self._boundary.stored_context_lifetime(prefix + "_receiver", receiver_root, receiver_symbol)
        lifetime_type = prefix + "_lifetime"
        creator_type = prefix + "_creator"
        typedefs = [
            IRFunctionPointerTypedef(lifetime_type, CType("void"), [CType("void*")]),
            IRFunctionPointerTypedef(creator_type, CType("void*"), [CType("void*")]),
        ]
        invokers = []
        callback_types = []
        for index, projection in enumerate(callback.methods):
            invoke, value_types = self._boundary.stored_context_invoker(
                f"{prefix}_{index}", projection, receiver_root, receiver_symbol
            )
            invokers.append(invoke)
            callback_types.append(value_types)
            typedefs.append(
                IRFunctionPointerTypedef(
                    f"{prefix}_callback{index}",
                    CType(self._types.render(self._boundary.native_callback_result(projection))),
                    [CType(self._types.render(value)) for value in value_types],
                )
            )
        for typedef in typedefs:
            module.function_pointer_typedefs.append(typedef)
            native.function_pointer_typedefs.append(typedef)
        creator = self._instantiated_receiver_creator(prefix, callback, factory_root, receiver_root)
        # Each class override's C thunk has the creator's shape: factory in, class out.
        class_invokers = [
            self._subclass_class_invoker(prefix, index, projection, factory_root, native)
            for index, projection in enumerate(callback.class_methods)
        ]
        statics = {
            "factory": "void*",
            "retainFactory": lifetime_type,
            "releaseFactory": lifetime_type,
            "createReceiver": creator_type,
            "retainReceiver": lifetime_type,
            "releaseReceiver": lifetime_type,
            **{f"invoke{index}": f"{prefix}_callback{index}" for index in range(len(invokers))},
            **{f"classInvoke{index}": creator_type for index in range(len(class_invokers))},
        }
        native.global_decls.extend(
            IRGlobalDecl(CType(value), f"{prefix}_{name}", init=IRLiteral("NULL")) for name, value in statics.items()
        )

        def static(name):
            return IRVar(f"{prefix}_{name}")

        def reject():
            return IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))])

        receiver = IRVar("receiver")
        held = IRVar("_receiver")
        factory = IRVar("factory")
        initializer = callback.initializer
        init_parameters = [
            IRParam(CType(spelling), f"argument{position}")
            for position, spelling in enumerate(callback.initializer_parameters)
        ]
        methods = [
            IRObjectiveCMethod(
                initializer.selector if subclass else "init",
                CType("instancetype"),
                init_parameters,
                IRBlock(
                    [
                        IRAssign(
                            IRVar("self"),
                            IRObjectiveCMessage(
                                IRVar("super"),
                                initializer.selector if subclass else "init",
                                [IRVar(parameter.name) for parameter in init_parameters],
                            ),
                        ),
                        IRIf(IRBinOp(IRVar("self"), "==", IRLiteral("nil")), IRBlock([IRReturn(IRLiteral("nil"))])),
                        IRVarDecl(CType("void*"), factory.name, init=static("factory")),
                        IRIf(IRBinOp(factory, "==", IRLiteral("NULL")), reject()),
                        IRExprStmt(IRCall(static("retainFactory"), [factory])),
                        IRAssign(held, IRCall(static("createReceiver"), [factory])),
                        IRExprStmt(IRCall(static("releaseFactory"), [factory])),
                        IRReturn(IRVar("self")),
                    ]
                ),
            )
        ]
        for index, (projection, value_types) in enumerate(zip(callback.methods, callback_types)):
            parameters, arguments = self._instantiated_arguments(projection, value_types)
            returns = self._types.render(projection.return_type) != "void"
            # The terminal method takes the instance's claim; any other
            # method pins the receiver root for its call.
            claim = (
                IRAssign(held, IRLiteral("NULL"))
                if index == callback.terminal_index
                else IRExprStmt(IRCall(static("retainReceiver"), [receiver]))
            )
            invocation = IRCall(static(f"invoke{index}"), [*arguments, receiver])
            release = IRExprStmt(IRCall(static("releaseReceiver"), [receiver]))
            if projection.native_method.requires_super:
                # The superclass's own part runs after the receiver, and without one.
                body = [
                    IRVarDecl(CType("void*"), receiver.name, init=held),
                    IRIf(IRBinOp(receiver, "!=", IRLiteral("NULL")), IRBlock([claim, IRExprStmt(invocation), release])),
                    IRExprStmt(
                        IRObjectiveCMessage(
                            IRVar("super"),
                            projection.native_method.selector,
                            [IRVar(parameter.name) for parameter in parameters],
                        )
                    ),
                ]
            else:
                body = [
                    IRVarDecl(CType("void*"), receiver.name, init=held),
                    IRIf(IRBinOp(receiver, "==", IRLiteral("NULL")), reject() if returns else IRBlock([IRReturn()])),
                    claim,
                ]
                body.extend(
                    self._instantiated_result(projection, invocation, (release,))
                    if returns
                    else [IRExprStmt(invocation), release]
                )
            methods.append(
                IRObjectiveCMethod(
                    projection.native_method.selector, CType(projection.native_return), parameters, IRBlock(body)
                )
            )
        for index, projection in enumerate(callback.class_methods):
            value = IRVar("value")
            methods.append(
                IRObjectiveCMethod(
                    projection.native_method.selector,
                    CType("Class"),
                    [],
                    IRBlock(
                        [
                            IRVarDecl(CType("void*"), factory.name, init=static("factory")),
                            IRIf(IRBinOp(factory, "==", IRLiteral("NULL")), reject()),
                            IRExprStmt(IRCall(static("retainFactory"), [factory])),
                            IRVarDecl(
                                CType("Class"),
                                value.name,
                                init=IRCast(
                                    CType("Class"), IRCall(static(f"classInvoke{index}"), [factory]), bridge="borrow"
                                ),
                            ),
                            IRExprStmt(IRCall(static("releaseFactory"), [factory])),
                            IRReturn(value),
                        ]
                    ),
                    is_class_method=True,
                )
            )
        methods.append(
            IRObjectiveCMethod(
                "dealloc",
                CType("void"),
                [],
                IRBlock(
                    [
                        IRVarDecl(CType("void*"), receiver.name, init=held),
                        IRIf(
                            IRBinOp(receiver, "!=", IRLiteral("NULL")),
                            IRBlock(
                                [
                                    IRAssign(held, IRLiteral("NULL")),
                                    IRExprStmt(IRCall(static("releaseReceiver"), [receiver])),
                                ]
                            ),
                        ),
                    ]
                ),
            )
        )
        holder = prefix + "Holder"
        native.objective_c_classes.append(
            IRObjectiveCClass(
                name=holder,
                superclass=callback.superclass or "NSObject",
                fields=[IRStructField(CType("void*"), held.name)],
                methods=methods,
                protocols=[callback.protocol] if callback.protocol else [],
            )
        )
        source_parameters = [self._signatures.lower_source_param(item) for item in method.params]
        receiver_parameter = IRParam(CType(f"struct __btrc_native_{declaration.name}*"), "self")
        value_parameters = source_parameters[1:] if subclass else []
        result_type = CType(self._types.render(method.return_type))
        adapter_parameters = [
            *([] if subclass else [receiver_parameter]),
            *[IRParam(CType(f"{prefix}_callback{index}"), f"invoke{index}") for index in range(len(invokers))],
            IRParam(CType(creator_type), "create"),
            *[IRParam(CType(creator_type), f"classInvoke{index}") for index in range(len(class_invokers))],
            IRParam(CType("void*"), "context"),
            *[
                IRParam(CType(lifetime_type), name)
                for name in ("retainContext", "releaseContext", "retainReceiver", "releaseReceiver")
            ],
            *value_parameters,
            *(
                [IRParam(CType(f"{CType.qualify_volatile_object(result_type.text, True)}*"), "nativeResult")]
                if subclass
                else []
            ),
        ]
        registration = [
            IRExprStmt(IRCall(IRVar("retainContext"), [IRVar("context")])),
            IRVarDecl(CType("void*"), "previous", init=static("factory")),
            IRAssign(static("factory"), IRVar("context")),
            IRAssign(static("retainFactory"), IRVar("retainContext")),
            IRAssign(static("releaseFactory"), IRVar("releaseContext")),
            IRAssign(static("createReceiver"), IRVar("create")),
            IRAssign(static("retainReceiver"), IRVar("retainReceiver")),
            IRAssign(static("releaseReceiver"), IRVar("releaseReceiver")),
            *[IRAssign(static(f"invoke{index}"), IRVar(f"invoke{index}")) for index in range(len(invokers))],
            *[
                IRAssign(static(f"classInvoke{index}"), IRVar(f"classInvoke{index}"))
                for index in range(len(class_invokers))
            ],
        ]
        if subclass:
            # The new instance, through the designated initializer BTRC called.
            values = []
            for parameter, source in zip(value_parameters, method.params[1:], strict=True):
                info = self._analyzed.class_table.get(source.type.base)
                values.append(
                    IRCast(self._objective_c_object_type(source.type.base), IRVar(parameter.name), bridge="borrow")
                    if info is not None and info.native_language
                    else self._objective_c_value(source.type, IRVar(parameter.name), to_native=True)
                )
            created = IRObjectiveCMessage(IRObjectiveCMessage(IRVar(holder), "alloc", []), initializer.selector, values)
            registration.append(IRAssign(IRDeref(IRVar("nativeResult")), IRCast(result_type, created, bridge="retain")))
        else:
            registration.append(
                IRExprStmt(
                    IRObjectiveCMessage(
                        IRCast(self._objective_c_object_type(declaration.name), IRVar("self"), bridge="borrow"),
                        descriptor.selector,
                        [IRObjectiveCMessage(IRVar(holder), "class", [])],
                    )
                )
            )
        # Instances already created keep their own receiver roots.
        registration.append(
            IRIf(
                IRBinOp(IRVar("previous"), "!=", IRLiteral("NULL")),
                IRBlock([IRExprStmt(IRCall(IRVar("releaseContext"), [IRVar("previous")]))]),
            )
        )
        native.function_defs.append(
            IRFunctionDef(
                name=prefix,
                return_type=CType("void"),
                params=adapter_parameters,
                body=IRBlock(
                    [
                        IRObjectiveCAutoreleasePool(
                            IRBlock([IRObjectiveCExceptionBoundary(IRBlock(registration), reject())])
                        )
                    ]
                ),
            )
        )
        module.function_decls.append(IRFunctionDecl(prefix, CType("void"), adapter_parameters))
        parameters = source_parameters if subclass else [receiver_parameter, *source_parameters]
        self._session.require_helper("__btrc_throw")
        statements = [IRVarDecl(result_type, "nativeResult", init=IRLiteral("NULL"))] if subclass else []
        argument_types = [item.type for item in method.params]
        if not subclass:
            argument_types.insert(0, TypeExpr(base=declaration.name, pointer_depth=1))
        for parameter, value_type in zip(parameters, argument_types, strict=True):
            if value_type is factory_type or not subclass or (value_type.pointer_depth and not value_type.is_nullable):
                statements.append(
                    self._boundary.objective_c_null_guard(
                        IRVar(parameter.name), f"Objective-C call {descriptor.name}: null argument {parameter.name}"
                    )
                )
        releases = []
        cleanup = self._boundary.native_cleanup_scope(parameters, statements)
        arguments = [IRVar(parameter.name) for parameter in parameters]
        leased_types = []
        for index, value_type in enumerate(argument_types):
            info = self._analyzed.class_table.get(value_type.base)
            if index != callback.parameter_index or not subclass:
                if info is not None and info.native_language:
                    arguments[index] = self._boundary.native_lease(
                        index, value_type, arguments[index], parameters, statements, releases
                    )
                    leased_types.append(value_type)
        root_slot = IRVarDecl(
            CType(self._types.render(factory_root)),
            "root",
            init=IRCall(
                f"{factory_symbol}_new",
                [IRVar(parameters[callback.parameter_index + (0 if subclass else 1)].name)],
            ),
        )
        adapter_arguments = [
            *([] if subclass else [arguments[0]]),
            *[IRFunctionRef(invoke) for invoke in invokers],
            IRFunctionRef(creator),
            *[IRFunctionRef(invoke) for invoke in class_invokers],
            IRCast(CType("void*"), IRVar(root_slot.name)),
            IRFunctionRef(prefix + "_retain"),
            IRFunctionRef(prefix + "_release"),
            IRFunctionRef(prefix + "_receiver_retain"),
            IRFunctionRef(prefix + "_receiver_release"),
            *(arguments[1:] if subclass else []),
            *([IRAddressOf(IRVar("nativeResult"))] if subclass else []),
        ]
        statements.extend(
            [
                root_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(root_slot, factory_root)),
                IRExprStmt(IRCall(prefix, adapter_arguments)),
            ]
        )
        if subclass:
            statements.append(IRExprStmt(self._lifetime.register_cleanup_slot(statements[0], method.return_type)))
        release_locals = []
        root_release = self._lifetime.release_and_clear(
            IRVar(root_slot.name), factory_root, release_locals, self._types.render(factory_root)
        )
        statements.extend([*release_locals, *[IRExprStmt(value) for value in root_release], *releases])
        flush = self._lifetime.flush_release_batch(type_exprs=leased_types)
        if flush is not None:
            statements.append(IRExprStmt(flush))
        statements.extend(cleanup)
        if subclass:
            if not method.return_type.is_nullable:
                statements.append(
                    self._boundary.objective_c_null_guard(
                        IRVar("nativeResult"), f"Objective-C call {descriptor.name}: null result"
                    )
                )
            statements.append(IRReturn(IRVar("nativeResult")))
        name = f"{declaration.name}_{method.name}"
        module.function_decls.append(
            IRFunctionDecl(name=name, return_type=result_type, params=parameters, is_static=True)
        )
        module.function_defs.append(
            IRFunctionDef(
                name=name, return_type=result_type, params=parameters, is_static=True, body=IRBlock(statements)
            )
        )

    def _subclass_class_invoker(self, prefix, index, projection, factory_root, native):
        """Enter the rooted factory for one class override and resolve the class it names.

        The factory's method returns the runtime name of an Objective-C class.
        The Objective-C unit resolves it with objc_lookUpClass and terminates
        when no class answers; the name is released here.
        """
        lookup = f"{prefix}_class{index}_lookUp"
        for header in ("objc/runtime.h", "stdio.h"):
            include = IRInclude(header=header)
            if include not in native.preprocessor_decls:
                native.preprocessor_decls.append(include)
        name, value = IRVar("name"), IRVar("value")
        message = f"Objective-C override {projection.native_method.name} names no Objective-C class: %s\n"
        lookup_parameters = [IRParam(CType("const char*"), name.name)]
        native.function_defs.append(
            IRFunctionDef(
                lookup,
                CType("void*"),
                lookup_parameters,
                IRBlock(
                    [
                        IRVarDecl(CType("Class"), value.name, init=IRCall("objc_lookUpClass", [name])),
                        IRIf(
                            IRBinOp(value, "==", IRLiteral("Nil")),
                            IRBlock(
                                [
                                    IRExprStmt(
                                        IRCall("fprintf", [IRVar("stderr"), IRLiteral(json.dumps(message)), name])
                                    ),
                                    IRExprStmt(IRCall("abort", [], never_returns=True)),
                                ]
                            ),
                        ),
                        IRReturn(IRCast(CType("void*"), value, bridge="borrow")),
                    ]
                ),
            )
        )
        self._session.module.function_decls.append(IRFunctionDecl(lookup, CType("void*"), lookup_parameters))
        factory_type = factory_root.generic_args[0]
        factory_symbol = self._types.render(factory_root).removesuffix("*").strip()
        text_type = TypeExpr(base="string")
        parameters = [IRParam(CType("void*"), "rawFactory")]
        body = []
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        context = IRCast(CType(self._types.render(factory_root)), IRVar("rawFactory"))
        factory_slot = IRVarDecl(
            CType(self._types.render(factory_type)), "factory", init=IRCall(f"{factory_symbol}_enter", [context])
        )
        name_slot = IRVarDecl(CType(self._types.render(text_type)), name.name, init=IRLiteral("NULL"))
        factory = IRVar(factory_slot.name)
        body.extend(
            [
                factory_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(factory_slot, factory_type)),
                name_slot,
                IRExprStmt(self._lifetime.register_cleanup_slot(name_slot, text_type)),
                IRIf(
                    factory,
                    IRBlock(
                        [
                            IRAssign(name, IRCall(f"{projection.interface}_{projection.method_name}", [factory])),
                            IRExprStmt(IRCall(f"{factory_symbol}_leave", [context])),
                        ]
                    ),
                ),
                self._boundary.native_null_guard(
                    name, f"Objective-C override {projection.native_method.name} returned no class name"
                ),
                IRVarDecl(CType("void*"), "type", init=IRCall(lookup, [name])),
            ]
        )
        release_locals = []
        releases = [
            *self._lifetime.release_and_clear(name, text_type, release_locals, self._types.render(text_type)),
            *self._lifetime.release_and_clear(factory, factory_type, release_locals, self._types.render(factory_type)),
        ]
        body.extend(
            [
                *release_locals,
                *[IRExprStmt(item) for item in releases],
                *cleanup,
                *self._exceptions.pop_try_frames(1),
                IRReturn(IRVar("type")),
            ]
        )
        thunk = f"{prefix}_class{index}"
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=thunk,
                return_type=CType("void*"),
                params=parameters,
                is_static=True,
                body=self._exceptions.native_callback_boundary(IRBlock(body)),
            )
        )
        return thunk

    def _objective_c_object_type(self, name):
        """The generated unit's spelling of a managed Objective-C object: Class*, id, or id<P> for a protocol handle."""
        info = self._analyzed.class_table.get(name)
        if info is not None and info.native_protocol:
            return CType(text=f"id<{name}>")
        return CType(text="id" if name == "id" else f"{name}*")

    def _emit_objective_c_lifetime(self, declaration, native):
        """Foreign ownership uses ARC bridges, never BTRC object headers or cycle metadata."""
        for operation in ("retain", "release"):
            name = f"__btrc_objc_{declaration.name}_{operation}"
            parameters = [IRParam(c_type=CType(text="void*"), name="value")]
            value = IRVar(name="value")
            if operation == "retain":
                borrowed = IRCast(
                    target_type=self._objective_c_object_type(declaration.name), expr=value, bridge="borrow"
                )
                owned = IRCast(target_type=CType(text="void*"), expr=borrowed, bridge="retain")
                body = [IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=owned))]
            else:
                body = [
                    IRVarDecl(
                        c_type=self._objective_c_object_type(declaration.name),
                        name="owned",
                        init=IRCast(
                            target_type=self._objective_c_object_type(declaration.name), expr=value, bridge="transfer"
                        ),
                    ),
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name="owned"))),
                ]
            failure = IRBlock(stmts=[IRExprStmt(expr=IRCall(callee="abort", args=[], never_returns=True))])
            boundary = IRObjectiveCExceptionBoundary(body=IRBlock(stmts=body), failure=failure)
            pool = IRObjectiveCAutoreleasePool(body=IRBlock(stmts=[boundary]))
            native.function_defs.append(
                IRFunctionDef(name=name, return_type=CType(text="void"), params=parameters, body=IRBlock(stmts=[pool]))
            )
            self._session.module.function_decls.append(
                IRFunctionDecl(name=name, return_type=CType(text="void"), params=parameters)
            )

    def _emit_objective_c_downcast(self, declaration, native):
        """M3 for Objective-C: `(T?)value` asks the object isKindOfClass: in the Objective-C unit.

        Every class gets the C helper, which the optimizer drops when no cast
        reaches it. The helper leases the source, and a match takes a new
        native claim before that lease ends; null skips the test.
        """
        if declaration.name == "id":
            return
        # A protocol handle's cast asks conformsToProtocol: instead.
        test = (
            self._emit_objective_c_conformance_test(native)
            if self._analyzed.class_table[declaration.name].native_protocol
            else self._emit_objective_c_kind_test(native)
        )
        target_type = TypeExpr(base=declaration.name, is_nullable=True, pointer_depth=1)
        result_type = CType(self._types.render(target_type))
        parameters = [IRParam(result_type, "source")]
        statements, releases = [], []
        cleanup = self._boundary.native_cleanup_scope(parameters, statements)
        source = self._boundary.native_lease(0, target_type, IRVar("source"), parameters, statements, releases)
        matches = IRBinOp(
            source,
            "&&",
            IRCall(test, [IRCast(CType("void*"), source), IRLiteral(json.dumps(declaration.name))]),
        )
        result = IRVarDecl(result_type, "__btrc_native_projection", init=IRTernary(matches, source, IRLiteral("NULL")))
        value = IRVar(result.name)
        statements.extend(
            [
                result,
                IRExprStmt(self._lifetime.retain_value(value, target_type)),
                IRExprStmt(self._lifetime.register_cleanup_slot(result, target_type)),
                *releases,
                *cleanup,
                IRReturn(value),
            ]
        )
        name = f"__btrc_objc_{declaration.name}_try_cast"
        self._session.module.function_decls.append(IRFunctionDecl(name, result_type, parameters, is_static=True))
        self._session.module.function_defs.append(
            IRFunctionDef(name, result_type, parameters, IRBlock(statements), is_static=True)
        )

    def _objective_c_error_call(self, native, call, method, result_type, record_return, returns_value):
        """An adapter body whose method reports failure through its NSError** output (F1).

        The SDK writes the adapter's own error. A nil error is success: the
        result is stored as usual. A non-nil error copies its message into
        the caller's buffer and returns status 2; ARC releases the result and
        the pool the error before the caller throws.
        """
        native_error = IRVar("nativeError")
        body = [IRVarDecl(CType("NSError*"), native_error.name, init=IRLiteral("nil"))]
        value = None
        if returns_value:
            info = self._analyzed.class_table.get(method.return_type.base)
            managed = info is not None and bool(info.native_language)
            spelling = (
                self._objective_c_object_type(method.return_type.base)
                if managed
                else CType(record_return.source_file.type_spelling)
                if record_return is not None
                else result_type
            )
            body.append(IRVarDecl(spelling, "sdkValue", init=call))
            value = IRVar("sdkValue")
            if managed:
                value = IRCast(result_type, value, bridge="retain")
            elif record_return is not None:
                value = self._objective_c_value(method.return_type, value, to_native=False)
        else:
            body.append(IRExprStmt(call))
        body.append(
            IRIf(
                IRBinOp(native_error, "!=", IRLiteral("nil")),
                IRBlock(
                    [
                        IRExprStmt(
                            IRCall(self._emit_objective_c_error_message(native), [native_error, IRVar("nativeMessage")])
                        ),
                        IRReturn(IRLiteral("2")),
                    ]
                ),
            )
        )
        if value is not None:
            body.append(IRAssign(IRDeref(IRVar("nativeResult")), value))
        body.append(IRReturn(IRLiteral("0")))
        return body

    def _emit_objective_c_error_message(self, native):
        """One message writer per Objective-C unit: "NSError: " and the error's localizedDescription.

        The caller's buffer holds the runtime's 1,023 message bytes; the UTF-8
        description is cut at a character boundary to fit.
        """
        name = "__btrc_objc_error_message"
        if any(function.name == name for function in native.function_defs):
            return name
        include = IRInclude(header="string.h")
        if include not in native.preprocessor_decls:
            native.preprocessor_decls.append(include)
        prefix = "NSError: "
        error, message, text, used = IRVar("error"), IRVar("message"), IRVar("text"), IRVar("used")
        start = IRBinOp(message, "+", IRLiteral(str(len(prefix))))
        body = [
            IRExprStmt(IRCall("memcpy", [message, IRLiteral(json.dumps(prefix)), IRLiteral(str(len(prefix)))])),
            IRVarDecl(CType("NSString*"), text.name, init=IRObjectiveCMessage(error, "localizedDescription", [])),
            IRVarDecl(CType("NSUInteger"), used.name, init=IRLiteral("0")),
            IRExprStmt(
                IRObjectiveCMessage(
                    text,
                    "getBytes:maxLength:usedLength:encoding:options:range:remainingRange:",
                    [
                        start,
                        IRLiteral(str(1023 - len(prefix))),
                        IRAddressOf(used),
                        IRVar("NSUTF8StringEncoding"),
                        IRLiteral("0"),
                        IRCall("NSMakeRange", [IRLiteral("0"), IRObjectiveCMessage(text, "length", [])]),
                        IRLiteral("NULL"),
                    ],
                )
            ),
            IRAssign(IRIndex(message, IRBinOp(IRLiteral(str(len(prefix))), "+", used)), IRLiteral("'\\0'")),
        ]
        parameters = [IRParam(CType("NSError*"), error.name), IRParam(CType("char*"), message.name)]
        native.function_defs.append(IRFunctionDef(name, CType("void"), parameters, IRBlock(body), is_static=True))
        return name

    def _emit_objective_c_kind_test(self, native):
        """One isKindOfClass: test per Objective-C unit, naming the class by its runtime name.

        An imported class may be only a forward declaration in the selected
        headers, where `[T class]` would neither compile nor link, so the
        unit looks the class up with objc_lookUpClass. A class missing at run
        time matches no object.
        """
        name = "__btrc_objc_is_kind"
        if any(function.name == name for function in native.function_defs):
            return name
        include = IRInclude(header="objc/runtime.h")
        if include not in native.preprocessor_decls:
            native.preprocessor_decls.append(include)
        parameters = [IRParam(CType("void*"), "value"), IRParam(CType("const char*"), "name")]
        test = IRObjectiveCMessage(
            IRCast(CType("id"), IRVar("value"), bridge="borrow"),
            "isKindOfClass:",
            [IRCall("objc_lookUpClass", [IRVar("name")])],
        )
        boundary = IRObjectiveCExceptionBoundary(
            IRBlock([IRReturn(IRTernary(test, IRLiteral("1"), IRLiteral("0")))]),
            IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
        )
        native.function_defs.append(
            IRFunctionDef(name, CType("int"), parameters, IRBlock([IRObjectiveCAutoreleasePool(IRBlock([boundary]))]))
        )
        self._session.module.function_decls.append(IRFunctionDecl(name, CType("int"), parameters))
        return name

    def _emit_objective_c_conformance_test(self, native):
        """One conformsToProtocol: test per Objective-C unit, naming the protocol by its runtime name.

        objc_getProtocol finds every protocol a loaded image registers, which
        includes each protocol a loaded class adopts; a protocol no image
        registers matches no object, and no message is sent for it.
        """
        name = "__btrc_objc_conforms"
        if any(function.name == name for function in native.function_defs):
            return name
        include = IRInclude(header="objc/runtime.h")
        if include not in native.preprocessor_decls:
            native.preprocessor_decls.append(include)
        parameters = [IRParam(CType("void*"), "value"), IRParam(CType("const char*"), "name")]
        protocol = IRVar("protocol")
        test = IRObjectiveCMessage(
            IRCast(CType("id"), IRVar("value"), bridge="borrow"), "conformsToProtocol:", [protocol]
        )
        boundary = IRObjectiveCExceptionBoundary(
            IRBlock(
                [
                    IRVarDecl(CType("Protocol*"), protocol.name, init=IRCall("objc_getProtocol", [IRVar("name")])),
                    IRReturn(
                        IRTernary(
                            IRBinOp(IRBinOp(protocol, "!=", IRLiteral("nil")), "&&", test),
                            IRLiteral("1"),
                            IRLiteral("0"),
                        )
                    ),
                ]
            ),
            IRBlock([IRExprStmt(IRCall("abort", [], never_returns=True))]),
        )
        native.function_defs.append(
            IRFunctionDef(name, CType("int"), parameters, IRBlock([IRObjectiveCAutoreleasePool(IRBlock([boundary]))]))
        )
        self._session.module.function_decls.append(IRFunctionDecl(name, CType("int"), parameters))
        return name
