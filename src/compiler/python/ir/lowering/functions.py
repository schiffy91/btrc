"""Cohesive functions IR lowering owner."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from src.compiler.python.ir.nodes import (
    CType,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRExpr,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRIndex,
    IRLiteral,
    IRParam,
    IRStmt,
    IRStructDef,
    IRStructField,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.syntax.ast.generated import (
    Block,
    FunctionDecl,
    LambdaBlock,
    LambdaExpr,
    LambdaExprBody,
    MethodDecl,
    ReturnStmt,
    TypeExpr,
)

from .calls import (
    CallableProvenance,
    CallableReturnABI,
    CallableSignatureLowerer,
    CallLowerer,
    DefaultArgumentLoweringContext,
    GenericDefaultHelperPlan,
)
from .ownership import CycleReturnBoundaryLowerer, IterationBinding, OwnershipLowerer
from .types import CTypeLowerer

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from .collections import CollectionLowerer
    from .concurrency import ConcurrencyLowerer
    from .control_flow import ControlFlowLowerer
    from .expressions import ExpressionLowerer
    from .generics import SpecializedDeclarationView
    from .gpu import GpuLowerer
    from .session import LoweringSession
    from .statements import StatementLowerer


class FunctionLowerer:
    """Own functions lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        default_context: DefaultArgumentLoweringContext,
        expressions: ExpressionLowerer,
        statements: StatementLowerer,
        ownership: OwnershipLowerer,
        concurrency: ConcurrencyLowerer,
        gpu: GpuLowerer,
        calls: CallLowerer,
        control_flow: ControlFlowLowerer,
        collections: CollectionLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._signatures = signatures
        self._default_arguments = default_context
        self._expressions = expressions
        self._statements = statements
        self._ownership = ownership
        self._concurrency = concurrency
        self._gpu = gpu
        self._calls = calls
        self._control_flow = control_flow
        self._collections = collections
        self._last_lambda_id = 0
        self._normalizing_void_main = False

    def lower_declaration(self, declaration):
        return self.emit_function_decl(
            declaration,
        )

    def lower_specialization(self, view: SpecializedDeclarationView[MethodDecl]) -> None:
        method = view.declaration
        if method.body is None:
            return
        declaration = self.specialization_declaration(view)
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        previous_class = self._session.current_class
        previous_class_name = self._session.current_class_name
        self._session.current_class = self._analyzed.class_table.get(view.owner_name)
        self._session.current_class_name = view.owner_name
        return_type = self._types.resolve_active_type(method.return_type)
        return_c_type = self._types.render(return_type) if return_type is not None else "void"
        self._session.function_declarations = []
        collection_instance_method = method.access != "class" and self._collections.owns_persistent_element_edges(
            view.owner_name
        )
        collection_type = (
            TypeExpr(
                base=view.owner_name,
                generic_args=list(view.type_arguments[: len(self._session.current_class.generic_params)]),
            )
            if collection_instance_method
            else None
        )
        definition_owner = (
            self._session.current_class.method_owners.get(method.name, view.owner_name)
            if self._session.current_class is not None
            else view.owner_name
        )
        inherited_instance_method = method.access != "class" and definition_owner != view.owner_name
        function = IRFunctionDef(
            name=declaration.name,
            return_type=declaration.return_type,
            params=list(declaration.params),
            is_static=True,
        )
        try:
            with (
                self.isolated_function_context(return_c_type, return_type),
                self._session.persistent_edge_scope("self" if collection_instance_method else None),
                self._session.explicit_release_scope(
                    collection_instance_method and method.access == "public"
                ) as release_batch,
            ):
                body = self._statements.lower_block(
                    method.body,
                    provenance,
                    local_bindings=[
                        *([] if method.access == "class" else ["self"]),
                        *(parameter.name for parameter in method.params),
                    ],
                    callable_bindings=method.params,
                )
                if inherited_instance_method:
                    def_info = self._analyzed.class_table.get(definition_owner)
                    def_self_type = TypeExpr(
                        base=definition_owner,
                        generic_args=[TypeExpr(base=p) for p in (def_info.generic_params if def_info else ())],
                        pointer_depth=1,
                    )
                    def_c_type = self._types.render(def_self_type)
                    body.stmts.insert(
                        0,
                        IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name="self"))),
                    )
                    body.stmts.insert(
                        0,
                        IRVarDecl(
                            c_type=CType(text=def_c_type),
                            name="self",
                            init=IRCast(target_type=CType(text=def_c_type), expr=IRVar(name="__btrc_self")),
                        ),
                    )
                function.body = body
                if collection_type is not None:
                    self._collections.protect_collection_boundary(
                        function, collection_type, return_type, batched_release=release_batch.deferred
                    )
                if release_batch.deferred:
                    CycleReturnBoundaryLowerer.install_batched_release_boundary(function)
        finally:
            self._session.current_class = previous_class
            self._session.current_class_name = previous_class_name
        self._session.module.function_defs.append(function)

    def declare_specialization(self, view: SpecializedDeclarationView[MethodDecl]) -> None:
        declaration = self.specialization_declaration(view)
        self._session.declare_function_once(declaration)

    def specialization_declaration(
        self,
        view: SpecializedDeclarationView[MethodDecl],
    ) -> IRFunctionDecl:
        """Describe one generic method instance through shared signature policy."""
        method = view.declaration
        owner_info = self._analyzed.class_table.get(view.owner_name)
        definition_owner = (
            owner_info.method_owners.get(method.name, view.owner_name) if owner_info is not None else view.owner_name
        )
        inherited_instance_method = method.access != "class" and definition_owner != view.owner_name
        params = []
        if method.access != "class":
            params.append(
                IRParam(
                    c_type=CType(text=f"{view.owner_symbol}*"),
                    name="__btrc_self" if inherited_instance_method else "self",
                )
            )
        for parameter in method.params:
            resolved = self._types.resolve_active_type(parameter.type)
            params.append(self._signatures.lower_source_param(parameter, resolved_type=resolved))
        return_type = self._types.resolve_active_type(method.return_type)
        return IRFunctionDecl(
            name=view.symbol,
            return_type=CType(text=self._types.render(return_type) if return_type is not None else "void"),
            params=params,
            is_static=True,
        )

    def materialize_default_helpers(
        self,
        plans: list[GenericDefaultHelperPlan],
    ) -> None:
        """Lower deferred defaults through the ordinary statement stack."""
        while plans:
            plan = plans.pop(0)
            target = plan.target
            parameters = list(plan.parameters)
            parameter = parameters[plan.parameter_index]
            provenance = CallableProvenance(
                self._analyzed, self._session, self._types, self._signatures, self._expressions
            )
            previous_class = self._session.current_class
            previous_class_name = self._session.current_class_name
            self._session.current_class = self._analyzed.class_table.get(target.owner_name)
            self._session.current_class_name = target.owner_name
            source_file = getattr(target.declaration, "source_file", None) or self._session.source_file
            try:
                with (
                    self.isolated_function_context(self._types.render(parameter.type), parameter.type),
                    self._default_arguments.scope(
                        parameter,
                        True,
                        function_name=target.c_name,
                        source_file=source_file,
                        source_map=self._session.source_map,
                    ),
                ):
                    body = self._statements.lower_block(
                        Block(
                            statements=[
                                ReturnStmt(
                                    value=parameter.default,
                                    line=parameter.default.line,
                                    col=parameter.default.col,
                                )
                            ]
                        ),
                        provenance,
                        local_bindings=[
                            *(["self"] if target.self_type is not None else []),
                            *(item.name for item in parameters[: plan.parameter_index]),
                        ],
                        callable_bindings=parameters[: plan.parameter_index],
                    )
            finally:
                self._session.current_class = previous_class
                self._session.current_class_name = previous_class_name
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=plan.symbol,
                    return_type=CType(text=self._types.render(parameter.type)),
                    params=list(plan.helper_parameters),
                    body=body,
                    is_static=True,
                )
            )

    def materialize_deferred_closure(
        self,
        default_plans: list[GenericDefaultHelperPlan],
    ) -> None:
        """Reach a fixed point across mutually discovered deferred bodies."""

        while default_plans or self._session.pending_lambdas or self._session.pending_thread_spawns:
            self.materialize_default_helpers(default_plans)
            self.materialize_deferred_functions()

    @contextmanager
    def _deferred_specialization_context(self, specialization, current_class, current_class_name):
        previous_class = self._session.current_class
        previous_class_name = self._session.current_class_name
        self._session.current_class = current_class
        self._session.current_class_name = current_class_name
        try:
            if specialization is not None:
                with self._session.specialization(specialization):
                    yield
            else:
                yield
        finally:
            self._session.current_class = previous_class
            self._session.current_class_name = previous_class_name

    def materialize_deferred_functions(
        self,
    ) -> None:
        """Materialize deferred lambdas and thread wrappers through this stack."""
        while self._session.pending_lambdas:
            plan = self._session.pending_lambdas.pop(0)
            with self._deferred_specialization_context(
                plan.specialization, plan.current_class, plan.current_class_name
            ):
                self.lower_lambda(
                    plan.node,
                    function_name=plan.function_name,
                    capture_abis=plan.capture_abis,
                    captured_array_names=plan.captured_array_names,
                )
        while self._session.pending_thread_spawns:
            plan = self._session.pending_thread_spawns.pop(0)
            with self._deferred_specialization_context(
                plan.specialization, plan.current_class, plan.current_class_name
            ):
                provenance = CallableProvenance(
                    self._analyzed, self._session, self._types, self._signatures, self._expressions
                )
                body_plan = self._concurrency.plan_spawn_wrapper_body(
                    plan,
                    provenance,
                )
                with self.isolated_function_context(
                    plan.return_c_type,
                    plan.return_type,
                ):
                    lowered_body = (
                        self._statements.lower_block(
                            body_plan.source,
                            provenance,
                            local_bindings=body_plan.local_bindings,
                            callable_bindings=plan.function.params,
                            callable_abis=body_plan.callable_abis,
                        )
                        if body_plan.source is not None
                        else None
                    )
                self._concurrency.materialize_spawn_wrapper(
                    plan,
                    body_plan,
                    lowered_body,
                )

    def emit_function_decl(self, decl: FunctionDecl):
        """Lower a top-level FunctionDecl to an IRFunctionDef or forward decl."""
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        if decl.gpu is not None:
            # An entry point's body is never compiled to C (section 2.9);
            # GpuLowerer builds it into the unit's IRGpuModule.
            return
        ret_type = self._types.render(decl.return_type) if decl.return_type else "void"
        if decl.name == "main" and ret_type == "void":
            ret_type = "int"
        is_vector_main = False
        vec_param = None
        if decl.name == "main" and len(decl.params) == 1 and decl.params[0].type is not None:
            resolved_param = self._types.canonical_type(decl.params[0].type)
            if (
                resolved_param is not None
                and resolved_param.base == "Vector"
                and not resolved_param.is_array
                and resolved_param.pointer_depth <= 1
                and len(resolved_param.generic_args) == 1
            ):
                is_vector_main = True
                vec_param = resolved_param
        if is_vector_main:
            params = [
                IRParam(c_type=CType(text="int"), name="__btrc_argc"),
                IRParam(c_type=CType(text="char**"), name="__btrc_argv"),
            ]
        else:
            params = [provenance.lower_source_param(parameter) for parameter in decl.params]
        is_static = bool(decl.return_type and decl.return_type.is_static)
        c_name = provenance.source_function_c_name(decl.name)
        if decl.body is None:
            self._session.module.function_decls.append(
                IRFunctionDecl(name=c_name, return_type=CType(text=ret_type), params=params, is_static=is_static)
            )
            return
        name = decl.name
        self._session.function_declarations = []
        previous_return_type = self._session.current_return_type
        previous_return_c_type = self._session.current_return_c_type
        previous_return_owned = self._session.current_return_owned
        previous_void_main = self._normalizing_void_main
        previous_realtime = self._session.realtime_body
        previous_dsp_kernel = self._session.dsp_kernel_body
        is_realtime = decl.is_realtime or decl.dsp_mode == "elementwise"
        self._session.current_return_c_type = ret_type
        self._session.current_return_type = decl.return_type
        self._session.current_return_owned = True
        self._session.realtime_body = is_realtime
        self._session.dsp_kernel_body = decl.dsp_mode in {"elementwise", "per_track"}
        self._normalizing_void_main = bool(name == "main" and decl.return_type.base == "void")
        try:
            if is_vector_main and vec_param is not None:
                param_decl = decl.params[0]
                vec_c_type = self._types.render(vec_param)
                vec_prefix = vec_c_type[:-1] if vec_c_type.endswith("*") else vec_c_type
                if not vec_c_type.endswith("*"):
                    vec_c_type += "*"
                arg_idx = self._session.fresh_temp("__btrc_arg_i")
                main_binding = IterationBinding(
                    name=param_decl.name,
                    c_type=vec_c_type,
                    type_expr=vec_param,
                    value=IRCall(callee=f"{vec_prefix}_new", args=[]),
                    owned=True,
                )

                def _build_main_prologue() -> list[IRStmt]:
                    args_c_name = self._ownership.source_binding_c_name(param_decl.name, provenance)
                    argv_elem = IRIndex(obj=IRVar(name="__btrc_argv"), index=IRVar(name=arg_idx))
                    safe_arg = IRTernary(
                        condition=IRBinOp(left=argv_elem, op="!=", right=IRLiteral(text="NULL")),
                        true_expr=argv_elem,
                        false_expr=IRLiteral(text='""'),
                    )
                    return [
                        IRFor(
                            init=IRVarDecl(c_type=CType(text="int"), name=arg_idx, init=IRLiteral(text="1")),
                            condition=IRBinOp(left=IRVar(name=arg_idx), op="<", right=IRVar(name="__btrc_argc")),
                            update=IRUnaryOp(op="++", operand=IRVar(name=arg_idx), prefix=False),
                            body=IRBlock(
                                stmts=[
                                    IRExprStmt(
                                        expr=IRCall(
                                            callee=f"{vec_prefix}_push",
                                            args=[IRVar(name=args_c_name), safe_arg],
                                        )
                                    )
                                ]
                            ),
                        )
                    ]

                body = self._statements.lower_block(
                    decl.body,
                    provenance,
                    iteration_bindings=(main_binding,),
                    body_prologue=_build_main_prologue,
                )
            else:
                body = self._statements.lower_block(
                    decl.body,
                    provenance,
                    local_bindings=[parameter.name for parameter in decl.params],
                    callable_bindings=decl.params,
                )
        finally:
            self._normalizing_void_main = previous_void_main
            self._session.realtime_body = previous_realtime
            self._session.dsp_kernel_body = previous_dsp_kernel
            self._session.current_return_type = previous_return_type
            self._session.current_return_c_type = previous_return_c_type
            self._session.current_return_owned = previous_return_owned
        function = IRFunctionDef(
            name=c_name,
            return_type=CType(text=ret_type),
            params=params,
            body=body,
            is_static=is_static,
            is_realtime=is_realtime,
        )
        if c_name in CycleReturnBoundaryLowerer.PROGRAM_ENTRIES:
            # Every exit of a program entry drains cycles. Whether the program
            # releases a cyclable value is known only after reachability, so
            # the optimizer deletes these calls when it does not.
            CycleReturnBoundaryLowerer.install_program_boundary(function)
            # An error that reaches it is reported there (section 3.3).
            function.role = "program_entry"
        self._session.module.function_defs.append(function)

    @contextmanager
    def isolated_function_context(self, return_c_type, return_type):
        """Prevent a lambda/thread wrapper from inheriting outer control state."""
        previous_lambda_id = self._last_lambda_id
        previous_void_main = self._normalizing_void_main
        self._last_lambda_id = 0
        self._normalizing_void_main = False
        try:
            with (
                self._ownership.isolated_function_state(return_c_type, return_type),
                self._control_flow.isolated_jump_frames(),
            ):
                yield
        finally:
            self._last_lambda_id = previous_lambda_id
            self._normalizing_void_main = previous_void_main

    def lower_lambda(
        self,
        node: LambdaExpr,
        *,
        function_name: str | None = None,
        capture_abis: tuple[tuple[object, CallableReturnABI], ...] = (),
        captured_array_names: frozenset[str] = frozenset(),
    ) -> IRFunctionRef:
        """Lower a lambda expression to a static function + capture struct.

        Returns a structured function-name reference for function-pointer use.
        """
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        if function_name is None:
            lambda_id = self._session.fresh_lambda_id()
            fn_name = f"__btrc_lambda_{lambda_id}"
        else:
            fn_name = function_name
            lambda_id = int(function_name.rsplit("_", 1)[-1])
        env_name = f"__btrc_lambda_{lambda_id}_env"
        has_captures = bool(node.captures)
        captured_array_lengths: list[tuple[str, IRExpr]] = []
        if has_captures:
            cap_fields = []
            for cap in node.captures:
                c_type = self._types.render_parameter(cap.type) if cap.type else "int"
                field_name = provenance.source_binding_c_name(cap.name)
                cap_fields.append(
                    IRStructField(
                        c_type=CType(text=c_type),
                        name=field_name,
                        is_volatile=self._types.volatile_qualifies_object(cap.type),
                        effective_is_volatile=self._types.effective_outer_volatile(cap.type),
                    )
                )
                if cap.name in captured_array_names:
                    len_field = f"__btrc_cap_len_{field_name}"
                    cap_fields.append(IRStructField(c_type=CType(text="size_t"), name=len_field))
                    captured_array_lengths.append(
                        (cap.name, IRFieldAccess(obj=IRVar(name="__env"), field=len_field, arrow=True))
                    )
            self._session.module.struct_defs.append(IRStructDef(name=env_name, fields=cap_fields))
        params = []
        for p in node.params:
            params.append(provenance.lower_source_param(p))
        if has_captures:
            params.append(IRParam(c_type=CType(text="void*"), name="__btrc_env"))
        return_type = self._types.resolve_active_type(self.resolved_lambda_return_type(node))
        ret_type = self._types.render(return_type) if return_type else "void"
        body_stmts = []
        if has_captures:
            body_stmts.append(
                IRVarDecl(
                    c_type=CType(text=f"struct {env_name}*"),
                    name="__env",
                    init=IRCast(target_type=CType(text=f"struct {env_name}*"), expr=IRVar(name="__btrc_env")),
                )
            )
            for cap in node.captures:
                c_type = self._types.render_parameter(cap.type) if cap.type else "int"
                body_stmts.append(
                    IRVarDecl(
                        c_type=CType(text=c_type),
                        name=provenance.source_binding_c_name(cap.name),
                        is_volatile=self._types.volatile_qualifies_object(cap.type),
                        effective_is_volatile=self._types.effective_outer_volatile(cap.type),
                        init=IRFieldAccess(
                            obj=IRVar(name="__env"),
                            field=provenance.source_binding_c_name(cap.name),
                            arrow=True,
                        ),
                    )
                )
        local_bindings = [param.name for param in node.params]
        local_bindings.extend(capture.name for capture in node.captures)
        with self.isolated_function_context(ret_type, return_type):
            if isinstance(node.body, LambdaBlock) and node.body.body:
                block = self._statements.lower_block(
                    node.body.body,
                    provenance,
                    local_bindings=local_bindings,
                    callable_bindings=node.params,
                    callable_abis=capture_abis,
                    captured_array_lengths=captured_array_lengths,
                )
                body_stmts.extend(block.stmts)
            elif isinstance(node.body, LambdaExprBody) and node.body.expression:
                self._ownership.push_local_ownership_scope()
                self._statements.push_captured_array_scope(captured_array_lengths)
                enclosing_callables = provenance.begin_scope()
                try:
                    for name in local_bindings:
                        self._ownership.declare_local_ownership(name, provenance)
                        provenance.shadow(name)
                    for parameter in node.params:
                        provenance.bind_borrowed(parameter.name, parameter.type)
                        if parameter.type is not None and parameter.type.is_register:
                            self._ownership.mark_register_local(parameter.name)
                    for capture, return_abi in capture_abis:
                        provenance.bind_with_abi(capture.name, capture.type, return_abi)
                    body_stmts.extend(
                        self._statements.lower_expression_body(
                            ReturnStmt(
                                value=node.body.expression,
                                line=node.body.expression.line,
                                col=node.body.expression.col,
                            ),
                            provenance,
                        )
                    )
                finally:
                    provenance.finish_scope(enclosing_callables)
                    self._statements.pop_captured_array_scope()
                    self._ownership.pop_local_ownership_scope()
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=fn_name,
                return_type=CType(text=ret_type),
                params=params,
                body=IRBlock(stmts=body_stmts),
                is_static=True,
            )
        )
        self._last_lambda_id = lambda_id
        return IRFunctionRef(name=fn_name)

    def resolved_lambda_return_type(self, node: LambdaExpr):
        """Return the analyzer-resolved lambda result type, if one is known."""
        if node.return_type:
            return node.return_type
        fn_type = self._session.type_of(node)
        if fn_type and fn_type.base in {"__fn_ptr", "__realtime_fn_ptr"} and fn_type.generic_args:
            return fn_type.generic_args[0]
        if isinstance(node.body, LambdaExprBody) and node.body.expression:
            return self._session.type_of(node.body.expression)
        return None
