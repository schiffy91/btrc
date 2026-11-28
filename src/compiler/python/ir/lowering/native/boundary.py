"""Shared managed/native boundary lowering owner."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRCompoundLiteral,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRIf,
    IRInclude,
    IRLiteral,
    IRParam,
    IRReturn,
    IRSizeof,
    IRStructDef,
    IRStructField,
    IRStructForward,
    IRTernary,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from src.compiler.python.syntax.ast.generated import (
    ClassDecl,
)

from ..types import CodegenError

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from ..exceptions import ExceptionLowerer
    from ..ownership import ManagedLifetimeLowerer, OwnershipLowerer
    from ..session import LoweringSession
    from ..types import CTypeLowerer


class NativeBoundaryLowerer:
    """Own the adapter primitives every foreign-language lowerer shares for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        ownership: OwnershipLowerer,
        exceptions: ExceptionLowerer,
        lifetime: ManagedLifetimeLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._ownership = ownership
        self._exceptions = exceptions
        self._lifetime = lifetime
        self.native_resources = {
            declaration.name: declaration.source_file.resource
            for declaration in analyzed.program.declarations
            if isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            and declaration.source_file.resource is not None
        }
        # The C type each resource's adapters convert to: a COM interface is
        # its record pointer (`IStream*`), a reference-counted resource its typedef.
        self.native_spellings = {
            declaration.name: declaration.source_file.type_spelling or declaration.source_file.resource.name
            for declaration in analyzed.program.declarations
            if isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            and declaration.source_file.resource is not None
        }

    def thread_token(self) -> IRAddressOf:
        """The address that names this thread to an adapter (section 2.2): a field
        of the thread-local record, under error returns its pending flag."""
        field = "error_pending" if self._session.module.error_return else "try_top"
        return IRAddressOf(expr=IRFieldAccess(obj=IRVar(name="__btrc_tls"), field=field))

    def unique_resource(self, name):
        resource = self.native_resources.get(name)
        return resource if resource is not None and resource.ownership == "unique" else None

    def com_resource(self, name):
        resource = self.native_resources.get(name)
        return resource if resource is not None and resource.ownership == "com" else None

    @staticmethod
    def native_null_guard(value, message, realtime=False):
        if realtime:
            return IRIf(
                condition=IRBinOp(left=value, op="==", right=IRLiteral(text="NULL")),
                then_block=IRBlock(
                    stmts=[IRExprStmt(expr=IRCall(callee="__builtin_trap", args=[], never_returns=True))]
                ),
            )
        return IRIf(
            condition=IRBinOp(left=value, op="==", right=IRLiteral(text="NULL")),
            then_block=IRBlock(
                stmts=[
                    IRExprStmt(
                        expr=IRCall(
                            callee="fputs", args=[IRLiteral(text=json.dumps(message + "\n")), IRVar(name="stderr")]
                        )
                    ),
                    IRExprStmt(expr=IRCall(callee="abort", args=[], never_returns=True)),
                ]
            ),
        )

    def throw_call(self, message) -> IRCall:
        helper = "__btrc_error_raise" if self._session.module.error_return else "__btrc_throw"
        self._session.require_helper(helper)
        return IRCall(helper, [message], helper_ref=helper, never_returns=not self._session.module.error_return)

    def protect_slot(self, declaration, value_type, release: str = "") -> IRBlock | IRExprStmt:
        """Protect the claim the adapter owns from this point until it clears or transfers the slot."""
        if self._session.module.error_return:
            return self._exceptions.native_slot(declaration, value_type, release)
        call = self._lifetime.register_cleanup_slot(declaration, value_type)
        if release:
            call.args[2] = IRFunctionRef(release)
        return IRExprStmt(call)

    def native_cleanup_scope(self, parameters, statements):
        if self._session.module.error_return:
            return [IRBlock()]
        marker = "__btrc_native_cleanup_mark"
        while any(parameter.name == marker for parameter in parameters):
            marker += "_"
        self._session.require_helper("__btrc_cleanup_mark")
        self._session.require_helper("__btrc_discard_cleanups_to")
        statements.append(
            IRVarDecl(
                c_type=CType(text="int"),
                name=marker,
                init=IRCall(callee="__btrc_cleanup_mark", args=[], helper_ref="__btrc_cleanup_mark"),
            )
        )
        return [
            IRExprStmt(
                expr=IRCall(
                    callee="__btrc_discard_cleanups_to",
                    args=[IRVar(name=marker)],
                    helper_ref="__btrc_discard_cleanups_to",
                )
            )
        ]

    def native_lease(
        self, index, value_type, argument, parameters, statements, releases, owned=False, locals=None, attachment=False
    ):
        name = f"__btrc_native_argument_{index}"
        while any(parameter.name == name for parameter in parameters):
            name += "_"
        slot = IRVarDecl(
            c_type=CType(text=self._types.render(value_type)),
            name=name,
            init=argument if locals is None else IRLiteral("NULL"),
        )
        value = IRVar(name=name)
        if locals is None:
            statements.append(slot)
        else:
            locals.append(slot)
            statements.append(IRAssign(value, argument))
        if not owned:
            statements.append(IRExprStmt(expr=self._lifetime.retain_value(value, value_type)))
        if self.unique_resource(value_type.base):
            prefix = f"__btrc_unique_{value_type.base}"
            operation = "attachment" if attachment else "borrow"
            statements.append(IRExprStmt(IRCall(prefix + "_begin_" + operation, [value])))
            statements.append(self.protect_slot(slot, value_type, prefix + "_end_" + operation))
            released = f"__btrc_native_released_{index}"
            while any(parameter.name == released for parameter in parameters):
                released += "_"
            releases[:0] = [
                IRVarDecl(slot.c_type, released, init=value),
                IRAssign(value, IRLiteral("NULL")),
                IRExprStmt(IRCall(prefix + "_end_" + operation, [IRVar(released)])),
            ]
            return value
        statements.append(self.protect_slot(slot, value_type))
        release_statements = []
        release_expressions = self._lifetime.release_and_clear(
            value, value_type, release_statements, self._types.render(value_type)
        )
        releases[:0] = [*release_statements, *[IRExprStmt(expr=expression) for expression in release_expressions]]
        return value

    def native_callback_context(self, function, callback, receiver, parameters, statements):
        thunk = self._native_callback(function, callback)
        context_type = CType(text=f"struct {thunk.name}_context")
        context_name = f"__btrc_callback_context_{callback.parameter_index}"
        while any(parameter.name == context_name for parameter in parameters):
            context_name += "_"
        statements.append(
            IRVarDecl(
                c_type=context_type,
                name=context_name,
                init=IRCompoundLiteral(
                    c_type=context_type,
                    fields=[
                        ("receiver", receiver),
                        ("thread", self.thread_token()),
                    ],
                ),
            )
        )
        return thunk, IRAddressOf(expr=IRVar(name=context_name))

    def native_callback_types(self, callback):
        if not callback.super_before_arguments:
            # Scoped overrides remain ordinary callable native methods. Their
            # analyzed signatures preserve object references and record values
            # even when the managed hook has no payload parameters.
            method = None
            for declaration in self._analyzed.program.declarations:
                if (
                    not isinstance(declaration, ClassDecl)
                    or not isinstance(declaration.source_file, NativeHeaderSource)
                    or declaration.source_file.language != "objective-c"
                ):
                    continue
                for candidate in declaration.members:
                    contract = declaration.source_file.methods.get(candidate.name)
                    if contract is None:
                        continue
                    native = contract.objective_c_method
                    if native is not None and native.name == callback.native_method.name:
                        method = candidate
                        break
                if method is not None:
                    break
            if method is None or len(method.params) != len(callback.native_parameters):
                raise CodegenError("Missing analyzed native signature for payload-free admission")
        else:
            method = self._analyzed.interface_table[callback.interface].methods[callback.method_name]
        parameters = iter(method.params)
        return tuple(
            value if callback.is_context(index) else next(parameters).type
            for index, value in enumerate(callback.parameters)
        )

    def native_callback_result(self, callback):
        return self._analyzed.interface_table[callback.interface].methods[callback.method_name].return_type

    def _native_callback(self, function, callback):
        value_types = self.native_callback_types(callback)
        name = f"__btrc_native_callback_{function}_{callback.parameter_index}"
        self._session.module.struct_defs.append(
            IRStructDef(
                name=f"{name}_context",
                fields=[
                    IRStructField(c_type=CType(text=f"{callback.interface}*"), name="receiver"),
                    IRStructField(c_type=CType(text="volatile int*"), name="thread"),
                ],
            )
        )
        parameters = [
            IRParam(c_type=CType(text=self._types.render(value)), name=f"argument{index}")
            for index, value in enumerate(value_types)
        ]
        result_type = CType(text=self._types.render(self.native_callback_result(callback)))
        context_type = CType(text=f"const struct {name}_context*")
        context = IRVar(name="__btrc_context")
        context_declaration = IRVarDecl(
            c_type=context_type,
            name=context.name,
            init=IRCast(
                target_type=context_type,
                expr=IRVar(name=parameters[callback.callback_context_index].name),
            ),
        )
        receiver = IRFieldAccess(obj=context, field="receiver", arrow=True)
        body = []
        releases = []
        cleanup = []
        arguments = [IRVar(name=parameter.name) for parameter in parameters]
        for index, value_type in enumerate(value_types):
            info = self._analyzed.class_table.get(value_type.base)
            if info is None or not info.native_language:
                continue
            if not value_type.is_nullable:
                body.append(
                    self.native_null_guard(arguments[index], f"Native callback {function}: null argument {index}")
                )
            if not cleanup:
                cleanup = self.native_cleanup_scope(parameters, body)
            arguments[index] = self.native_lease(index, value_type, arguments[index], parameters, body, releases)
        call = IRCall(
            callee=f"{callback.interface}_invoke",
            args=[
                receiver,
                *[argument for index, argument in enumerate(arguments) if index != callback.callback_context_index],
            ],
        )
        body.extend(
            [IRExprStmt(expr=call)]
            if result_type.text == "void"
            else [IRVarDecl(c_type=result_type, name="__btrc_callback_result", init=call)]
        )
        body.extend(releases)
        body.extend(cleanup)
        body.extend(self._exceptions.leave_callback())
        body.append(IRReturn(value=None if result_type.text == "void" else IRVar(name="__btrc_callback_result")))
        self._session.module.function_decls.append(
            IRFunctionDecl(name=name, return_type=result_type, params=parameters, is_static=True)
        )
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=name,
                return_type=result_type,
                params=parameters,
                is_static=True,
                body=IRBlock(
                    stmts=[
                        context_declaration,
                        IRIf(
                            condition=IRBinOp(
                                left=IRFieldAccess(obj=context, field="thread", arrow=True),
                                op="!=",
                                right=self.thread_token(),
                            ),
                            then_block=IRBlock(
                                stmts=[
                                    IRExprStmt(
                                        expr=IRCall(
                                            callee="fputs",
                                            args=[
                                                IRLiteral(
                                                    text='"BTRC native callback delivered on the wrong thread\\n"'
                                                ),
                                                IRVar(name="stderr"),
                                            ],
                                        )
                                    ),
                                    IRExprStmt(expr=IRCall(callee="abort", args=[], never_returns=True)),
                                ]
                            ),
                        ),
                        *self._exceptions.native_callback_boundary(IRBlock(stmts=body)).stmts,
                    ]
                ),
            )
        )
        return IRFunctionRef(name=name)

    def native_unique_function(self, name, result, parameters, statements):
        self._session.module.function_decls.append(IRFunctionDecl(name, CType(result), parameters, is_static=True))
        self._session.module.function_defs.append(
            IRFunctionDef(name, CType(result), parameters, IRBlock(statements), is_static=True)
        )

    def native_unique_checked(self, function, arguments):
        guard = self.native_null_guard(IRLiteral("NULL"), f"Native resource synchronization: {function} failed")
        guard.condition = IRBinOp(
            self._exceptions.native_value(IRCall(function, arguments), "int"), "!=", IRLiteral("0")
        )
        return guard

    def emit_unique_resource(self, declaration, symbol=None, release_symbol=None):
        resource = declaration.source_file.resource
        native_type = declaration.source_file.type_spelling or resource.name
        status_release = bool(resource.release_consumption)
        close_type = self._types.render(
            next(member.return_type for member in declaration.members if member.name == "close")
        )
        include = IRInclude(header="pthread.h")
        if include not in self._session.module.preprocessor_decls:
            self._session.module.preprocessor_decls.append(include)
        # C++ owners are published under their BTRC alias and released through a
        # generated extern "C" adapter rather than a selected C function.
        symbol = symbol or resource.name
        release_symbol = release_symbol or resource.release
        native_prefix = f"__btrc_native_{symbol}"
        prefix = f"__btrc_unique_{symbol}"
        forward = IRStructForward(name=native_prefix)
        if forward not in self._session.module.struct_forwards:
            self._session.module.struct_forwards.append(forward)
        pointer_type = f"struct {native_prefix}*"
        pointer = CType(pointer_type)
        owner = IRVar("self")
        value = IRFieldAccess(owner, "value", arrow=True)
        borrows = IRFieldAccess(owner, "borrows", arrow=True)
        closing = IRFieldAccess(owner, "closing", arrow=True)
        status = IRFieldAccess(owner, "status", arrow=True)
        closing_thread = IRFieldAccess(owner, "closingThread", arrow=True)
        mutex = IRAddressOf(IRFieldAccess(owner, "lock", arrow=True))
        completed = IRAddressOf(IRFieldAccess(owner, "completed", arrow=True))
        parameters = [IRParam(pointer, "self")]
        self._session.module.struct_defs.append(
            IRStructDef(
                native_prefix,
                [
                    IRStructField(CType("__btrc_arc_header"), "__arc"),
                    IRStructField(CType(native_type), "value"),
                    IRStructField(CType("unsigned int"), "borrows"),
                    IRStructField(CType("bool"), "closing"),
                    IRStructField(CType("pthread_t"), "closingThread"),
                    IRStructField(CType("pthread_mutex_t"), "lock"),
                    IRStructField(CType("pthread_cond_t"), "completed"),
                    *([IRStructField(CType(close_type), "status")] if status_release else []),
                    *(
                        [
                            IRStructField(CType(native_type), "storage"),
                            IRStructField(CType("void*"), "input"),
                            IRStructField(CType("bool"), "inputAttached"),
                        ]
                        if resource.storage
                        else []
                    ),
                ],
            )
        )
        for helper in ("__btrc_arc_retain", "__btrc_arc_release", "__btrc_safe_calloc"):
            self._session.require_helper(helper)
        if release_symbol == resource.release:
            self._session.module.native_external_names.add(resource.release)
        lock = self.native_unique_checked("pthread_mutex_lock", [mutex])
        unlock = self.native_unique_checked("pthread_mutex_unlock", [mutex])
        reentrant = self.native_null_guard(IRLiteral("NULL"), f"Native resource {resource.name}: reentrant close")
        reentrant.condition = self._exceptions.native_value(
            IRCall(
                "pthread_equal",
                [closing_thread, self._exceptions.native_value(IRCall("pthread_self", []), "pthread_t")],
            ),
            "int",
        )
        wait = IRWhile(
            closing,
            IRBlock(
                [
                    reentrant,
                    self.native_unique_checked("pthread_cond_wait", [completed, mutex]),
                ]
            ),
        )
        borrowed = self.native_null_guard(IRLiteral("NULL"), f"Native resource {resource.name}: close during borrow")
        borrowed.condition = IRBinOp(borrows, "!=", IRLiteral("0"))
        close = [
            IRIf(
                IRBinOp(owner, "==", IRLiteral("NULL")), IRBlock([IRReturn(IRLiteral("0") if status_release else None)])
            ),
            lock,
            wait,
        ]
        if status_release:
            close.append(
                IRIf(
                    IRBinOp(value, "==", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRVarDecl(CType(close_type), "result", init=status),
                            unlock,
                            IRReturn(IRVar("result")),
                        ]
                    ),
                )
            )
        close.extend(
            [
                borrowed,
                IRVarDecl(CType(native_type), "native", init=value),
                IRAssign(value, IRLiteral("NULL")),
                IRAssign(closing, IRLiteral("true")),
                IRAssign(closing_thread, self._exceptions.native_value(IRCall("pthread_self", []), "pthread_t")),
                unlock,
                IRVarDecl(CType(close_type), "result", init=IRCall(release_symbol, [IRVar("native")]))
                if status_release
                else IRIf(IRVar("native"), IRBlock([IRExprStmt(IRCall(release_symbol, [IRVar("native")]))])),
                *(
                    [
                        IRExprStmt(IRCall("free", [IRFieldAccess(owner, "input", arrow=True)])),
                        IRAssign(IRFieldAccess(owner, "input", arrow=True), IRLiteral("NULL")),
                        IRExprStmt(IRCall("free", [IRFieldAccess(owner, "storage", arrow=True)])),
                        IRAssign(IRFieldAccess(owner, "storage", arrow=True), IRLiteral("NULL")),
                    ]
                    if resource.storage
                    else []
                ),
                lock,
                *([IRAssign(status, IRVar("result"))] if status_release else []),
                IRAssign(closing, IRLiteral("false")),
                self.native_unique_checked("pthread_cond_broadcast", [completed]),
                unlock,
                *([IRReturn(IRVar("result"))] if status_release else []),
            ]
        )
        self.native_unique_function(prefix + "_close", close_type, parameters, close)
        self.native_unique_function(
            prefix + "_isOpen_public",
            "bool",
            parameters,
            [
                IRIf(IRBinOp(owner, "==", IRLiteral("NULL")), IRBlock([IRReturn(IRLiteral("false"))])),
                lock,
                IRVarDecl(
                    CType("bool"),
                    "opened",
                    init=IRBinOp(
                        IRBinOp(value, "!=", IRLiteral("NULL")), "&&", IRBinOp(closing, "==", IRLiteral("false"))
                    ),
                ),
                unlock,
                IRReturn(IRVar("opened")),
            ],
        )
        destroy_close = IRCall(prefix + "_close", [owner])
        destroy_check = self.native_null_guard(
            IRLiteral("NULL"), f"Native resource {resource.name}: destruction outcome is indeterminate"
        )
        destroy_check.condition = IRBinOp(destroy_close, "!=", IRLiteral("0"))
        self.native_unique_function(
            prefix + "_destroy",
            "void",
            [IRParam(CType("void*"), "raw")],
            [
                IRVarDecl(pointer, "self", init=IRCast(pointer, IRVar("raw"))),
                destroy_check if resource.cleanup_status == "abort" else IRExprStmt(destroy_close),
                *(
                    [
                        IRExprStmt(IRCall("free", [IRFieldAccess(owner, "input", arrow=True)])),
                        IRExprStmt(IRCall("free", [IRFieldAccess(owner, "storage", arrow=True)])),
                    ]
                    if resource.storage
                    else []
                ),
                self.native_unique_checked("pthread_cond_destroy", [completed]),
                self.native_unique_checked("pthread_mutex_destroy", [mutex]),
                IRExprStmt(IRCall("free", [owner])),
            ],
        )
        self._ownership.emit_arc_descriptor(prefix, None)
        self.native_unique_function(
            prefix + "_new",
            pointer_type,
            [],
            [
                IRVarDecl(
                    pointer,
                    "self",
                    init=IRCast(
                        pointer,
                        IRCall(
                            "__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(operand=CType(f"struct {native_prefix}"))]
                        ),
                    ),
                ),
                self.native_unique_checked("pthread_mutex_init", [mutex, IRLiteral("NULL")]),
                self.native_unique_checked("pthread_cond_init", [completed, IRLiteral("NULL")]),
                *self._ownership.arc_header_initialization(prefix, "self"),
                IRReturn(owner),
            ],
        )
        self.native_unique_function(
            native_prefix + "_retain",
            "void",
            [IRParam(CType("void*"), "raw")],
            [
                IRExprStmt(IRCall("__btrc_arc_retain", [IRVar("raw")])),
            ],
        )
        self.native_unique_function(
            native_prefix + "_release",
            "void",
            [IRParam(CType("void*"), "raw")],
            [
                IRExprStmt(IRCall("__btrc_arc_release", [IRVar("raw"), self._ownership.descriptor_pointer(prefix)])),
            ],
        )
        self.native_unique_function(
            prefix + "_close_public",
            close_type,
            parameters,
            [
                *(
                    [self.native_null_guard(owner, f"Native resource {resource.name}: close on null owner")]
                    if status_release
                    else []
                ),
                IRExprStmt(IRCall(native_prefix + "_retain", [owner])),
                IRVarDecl(CType(close_type), "result", init=IRCall(prefix + "_close", [owner]))
                if status_release
                else IRExprStmt(IRCall(prefix + "_close", [owner])),
                IRExprStmt(IRCall(native_prefix + "_release", [owner])),
                *([IRReturn(IRVar("result"))] if status_release else []),
            ],
        )
        overflow = self.native_null_guard(IRLiteral("NULL"), f"Native resource {resource.name}: borrow overflow")
        overflow.condition = IRBinOp(borrows, "==", IRVar("UINT_MAX"))
        exclusive = self.native_null_guard(
            IRLiteral("NULL"), f"Native resource {resource.name}: exclusive operation in progress"
        )
        exclusive.condition = closing
        self.native_unique_function(
            prefix + "_begin_borrow",
            "void",
            parameters,
            [
                IRIf(IRBinOp(owner, "==", IRLiteral("NULL")), IRBlock([IRReturn()])),
                lock,
                self.native_null_guard(value, f"Native resource {resource.name}: use after close"),
                exclusive,
                overflow,
                IRAssign(borrows, IRBinOp(borrows, "+", IRLiteral("1"))),
                unlock,
            ],
        )
        self.native_unique_function(
            prefix + "_end_borrow",
            "void",
            [IRParam(CType("void*"), "raw")],
            [
                IRIf(IRBinOp(IRVar("raw"), "==", IRLiteral("NULL")), IRBlock([IRReturn()])),
                IRVarDecl(pointer, "self", init=IRCast(pointer, IRVar("raw"))),
                lock,
                IRAssign(borrows, IRBinOp(borrows, "-", IRLiteral("1"))),
                unlock,
                IRExprStmt(IRCall(native_prefix + "_release", [owner])),
            ],
        )
        if resource.storage:
            attachment_borrowed = self.native_null_guard(
                IRLiteral("NULL"), f"Native resource {resource.name}: attachment during borrow"
            )
            attachment_borrowed.condition = IRBinOp(borrows, "!=", IRLiteral("0"))
            attached = self.native_null_guard(
                IRLiteral("NULL"), f"Native resource {resource.name}: input already attached"
            )
            attached.condition = IRFieldAccess(owner, "inputAttached", arrow=True)
            self.native_unique_function(
                prefix + "_begin_attachment",
                "void",
                parameters,
                [
                    self.native_null_guard(owner, f"Native resource {resource.name}: attachment on null owner"),
                    lock,
                    exclusive,
                    self.native_null_guard(value, f"Native resource {resource.name}: use after close"),
                    attachment_borrowed,
                    attached,
                    IRAssign(closing, IRLiteral("true")),
                    IRAssign(closing_thread, self._exceptions.native_value(IRCall("pthread_self", []), "pthread_t")),
                    unlock,
                ],
            )
            self.native_unique_function(
                prefix + "_end_attachment",
                "void",
                [IRParam(CType("void*"), "raw")],
                [
                    IRIf(IRBinOp(IRVar("raw"), "==", IRLiteral("NULL")), IRBlock([IRReturn()])),
                    IRVarDecl(pointer, "self", init=IRCast(pointer, IRVar("raw"))),
                    lock,
                    IRAssign(closing, IRLiteral("false")),
                    self.native_unique_checked("pthread_cond_broadcast", [completed]),
                    unlock,
                    IRExprStmt(IRCall(native_prefix + "_release", [owner])),
                ],
            )

    def stored_context_lifetime(self, prefix, context_type, context_symbol):
        """Foreign holders acquire ordinary external ARC claims, never field edges."""
        raw = IRVar("rawContext")
        context = IRCast(CType(self._types.render(context_type)), raw)
        for operation in ("retain", "release"):
            action = (
                self._lifetime.retain_value(context, context_type)
                if operation == "retain"
                else self._lifetime.release_value(context, context_type)
            )
            body = IRBlock(
                [
                    IRExprStmt(IRCall(f"{context_symbol}_isOpen", [context])),
                    IRExprStmt(action),
                    *self._exceptions.leave_callback(),
                ]
            )
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=f"{prefix}_{operation}",
                    return_type=CType("void"),
                    params=[IRParam(CType("void*"), raw.name)],
                    is_static=True,
                    body=self._exceptions.native_callback_boundary(body),
                )
            )

    def _native_string_view(self, index, view, argument, receiver, value_type, parameters, statements, releases):
        value = self.native_lease(index, value_type, IRLiteral("NULL"), parameters, statements, releases, owned=True)
        data = IRFieldAccess(argument, view.data)
        length = IRFieldAccess(argument, view.length)
        present = IRBinOp(data, "!=", IRLiteral("NULL"))
        nonempty = IRBinOp(present, "&&", IRBinOp(length, "!=", IRLiteral("0")))
        invalid_null = IRBinOp(length, "!=", IRLiteral("0"))
        if view.null_maximum:
            invalid_null = IRBinOp(
                invalid_null, "&&", IRBinOp(length, "!=", IRCast(CType(view.length_spelling), IRLiteral("-1")))
            )
        conditions = [
            (IRBinOp(IRBinOp(data, "==", IRLiteral("NULL")), "&&", invalid_null), "null data with nonempty length"),
            (
                IRBinOp(
                    present, "&&", IRBinOp(IRCast(CType("unsigned long long"), length), ">", IRLiteral("2147483647ULL"))
                ),
                "byte length exceeds BTRC string range",
            ),
            (
                IRBinOp(
                    nonempty,
                    "&&",
                    IRBinOp(
                        IRCall("memchr", [data, IRLiteral("0"), IRCast(CType("size_t"), length)]),
                        "!=",
                        IRLiteral("NULL"),
                    ),
                ),
                "embedded NUL cannot be represented as a BTRC string",
            ),
        ]
        body = []
        for condition, message in conditions:
            guard = self.native_null_guard(data, f"Native string view: {message}")
            guard.condition = condition
            body.append(guard)
        body.append(
            IRAssign(
                value,
                IRTernary(nonempty, IRCall("__btrc_string_alloc", [IRCast(CType("int"), length)]), IRLiteral('""')),
            )
        )
        body.append(
            IRIf(nonempty, IRBlock([IRExprStmt(IRCall("memcpy", [value, data, IRCast(CType("size_t"), length)]))]))
        )
        statements.append(IRIf(receiver, IRBlock(body)))
        return value

    def stored_context_invoker(self, prefix, callback, context_type, context_symbol, consume_native_claim=False):
        value_types = self.native_callback_types(callback)
        string_arguments = dict(callback.string_arguments)
        result_value_type = self.native_callback_result(callback)
        result_type = CType(self._types.render(result_value_type))
        returns_value = result_type.text != "void"
        parameters = [
            IRParam(
                CType(
                    string_arguments[index].native_spelling
                    if index in string_arguments
                    else callback.parameters[index].base
                    if index in callback.owned_arguments
                    else self._types.render(value)
                ),
                f"argument{index}",
            )
            for index, value in enumerate(value_types)
        ]
        context_index = callback.callback_context_index
        context_value = IRVar(parameters[context_index].name)
        if getattr(callback, "context_spelling", "") not in {"", "pointer"}:
            # A pointer-width integer slot holds the context pointer exactly.
            context_value = IRCast(CType("uintptr_t"), context_value)
        context = IRCast(CType(self._types.render(context_type)), context_value)
        receiver_type = context_type.generic_args[0]
        receiver_slot = IRVarDecl(
            CType(self._types.render(receiver_type)), "receiver", init=IRCall(f"{context_symbol}_enter", [context])
        )
        receiver = IRVar(receiver_slot.name)
        body = []
        cleanup = self.native_cleanup_scope(parameters, body)
        for index in callback.callback_context_indices:
            if index != context_index:
                guard = self.native_null_guard(
                    IRVar(parameters[index].name), f"Native callback {prefix}: inconsistent context slots"
                )
                guard.condition = IRBinOp(IRVar(parameters[index].name), "!=", IRVar(parameters[context_index].name))
                body.append(guard)
        body.extend([receiver_slot, self.protect_slot(receiver_slot, receiver_type)])
        if returns_value:
            # A cancelled query has no valid default answer. Use the binding's
            # terminal failure boundary, rather than silently returning zero.
            body.append(self.objective_c_null_guard(receiver, f"Stored callback {prefix}: query after cancellation"))
            result_slot = IRVarDecl(result_type, "result", init=IRLiteral("0"))
            body.append(result_slot)
            info = self._analyzed.class_table.get(callback.return_type.base)
            if info is not None and info.native_language:
                # The callback returns one ordinary managed claim. Unwinding
                # releases it; normal return transfers it to the native block.
                body.append(self.protect_slot(result_slot, result_value_type))
        payload_indices = [index for index in range(len(value_types)) if not callback.is_context(index)]
        argument_types = [value_types[index] for index in payload_indices]
        arguments = [IRVar(parameters[index].name) for index in payload_indices]
        releases = []
        for index, value_type in enumerate(argument_types):
            native_index = payload_indices[index]
            owned = native_index in callback.owned_arguments
            if native_index in string_arguments:
                arguments[index] = self._native_string_view(
                    index,
                    string_arguments[native_index],
                    arguments[index],
                    receiver,
                    value_type,
                    parameters,
                    body,
                    releases,
                )
                continue
            info = self._analyzed.class_table.get(value_type.base)
            if info is not None and info.native_language:
                if owned:
                    arguments[index] = IRCast(CType(self._types.render(value_type)), arguments[index])
                if not value_type.is_nullable:
                    body.append(
                        self.objective_c_null_guard(
                            arguments[index], f"Stored callback {prefix}: null argument {index}"
                        )
                    )
                arguments[index] = self.native_lease(
                    index, value_type, arguments[index], parameters, body, releases, owned
                )
        body.append(
            IRIf(
                receiver,
                IRBlock(
                    [
                        IRAssign(
                            IRVar("result"),
                            IRCall(f"{callback.interface}_{callback.method_name}", [receiver, *arguments]),
                        )
                        if returns_value
                        else IRExprStmt(IRCall(f"{callback.interface}_{callback.method_name}", [receiver, *arguments])),
                        IRExprStmt(IRCall(f"{context_symbol}_leave", [context])),
                    ]
                ),
            )
        )
        body.extend(releases)
        release_locals = []
        release = self._lifetime.release_and_clear(
            receiver, receiver_type, release_locals, self._types.render(receiver_type)
        )
        body.extend(
            [
                *release_locals,
                *[IRExprStmt(value) for value in release],
                *([IRExprStmt(IRCall(f"{context_symbol}_complete", [context]))] if callback.one_shot else []),
                *([IRExprStmt(self._lifetime.release_value(context, context_type))] if consume_native_claim else []),
                *cleanup,
                *self._exceptions.leave_callback(),
            ]
        )
        if returns_value:
            body.append(IRReturn(IRVar("result")))
        name = prefix + "_invoke"
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=name,
                return_type=result_type,
                params=parameters,
                is_static=True,
                body=self._exceptions.native_callback_boundary(IRBlock(body)),
            )
        )
        return name, value_types

    def stored_activation_failure(self, callback, context_symbol, context, message):
        if callback.activation_failure == "abort":
            return IRBlock(
                [
                    IRExprStmt(
                        IRCall(
                            "fputs",
                            [
                                IRLiteral(
                                    json.dumps("BTRC stored callback activation failed: publication state is unknown\n")
                                ),
                                IRVar("stderr"),
                            ],
                        )
                    ),
                    IRExprStmt(IRCall("abort", [], never_returns=True)),
                ]
            )
        return IRBlock(
            [
                IRExprStmt(IRCall(f"{context_symbol}_abortActivation", [context])),
                self.objective_c_null_guard(IRLiteral("NULL"), message),
            ]
        )

    def objective_c_null_guard(self, value, message):
        return IRIf(
            condition=IRBinOp(left=value, op="==", right=IRLiteral(text="NULL")),
            then_block=IRBlock(stmts=[IRExprStmt(expr=self.throw_call(IRLiteral(text=json.dumps(message))))]),
        )
