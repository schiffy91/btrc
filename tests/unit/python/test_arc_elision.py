"""Unit tests for Stage 5 ARC retain/release elision (items a-e)."""

from __future__ import annotations

import ast
from pathlib import Path

from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCase,
    IRDoWhile,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDef,
    IRIf,
    IRLabel,
    IRLiteral,
    IRModule,
    IRParam,
    IRReturn,
    IRStmtExpr,
    IRSwitch,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.ir.optimization.arc_elision import ArcElisionPass


def _build_pin_stmt_expr(source_expr, *, extra_stmts=None) -> IRStmtExpr:
    stmts = [
        IRAssign(target=IRVar(name="__btrc_call_operand_1"), value=source_expr),
        IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="__btrc_call_operand_1")])),
        IRAssign(target=IRVar(name="__btrc_kept_operand_1"), value=IRVar(name="__btrc_call_operand_1")),
    ]
    if extra_stmts:
        stmts.extend(extra_stmts)
    stmts.extend(
        [
            IRExprStmt(expr=IRCall(callee="btrc_Array_int_set", args=[IRVar(name="__btrc_call_operand_1")])),
            IRAssign(target=IRVar(name="__btrc_released_operand_1"), value=IRVar(name="__btrc_kept_operand_1")),
            IRAssign(target=IRVar(name="__btrc_kept_operand_1"), value=IRLiteral(text="NULL")),
            IRExprStmt(
                expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_released_operand_1")])
            ),
        ]
    )
    return IRStmtExpr(stmts=stmts, result=IRVar(name="__btrc_call_operand_1"))


def test_arc_elision_module_has_no_loose_functions() -> None:
    path = Path(__file__).resolve().parents[3] / "src/compiler/python/ir/optimization/arc_elision.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    loose = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    assert loose == []


def test_elides_item_a_local_pin_and_keeps_escaped_pin() -> None:
    fn_clean = IRFunctionDef(
        name="clean_fn",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="dst")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Arr*"), name="__btrc_kept_operand_1", init=IRLiteral(text="NULL")),
                IRVarDecl(c_type=CType(text="Arr*"), name="__btrc_released_operand_1", init=IRLiteral(text="NULL")),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="dst"))),
            ]
        ),
    )
    fn_escaped = IRFunctionDef(
        name="escaped_fn",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="dst")],
        body=IRBlock(
            stmts=[
                IRExprStmt(expr=IRCall(callee="take_ptr", args=[IRAddressOf(expr=IRVar(name="dst"))])),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="dst"))),
            ]
        ),
    )
    module = IRModule(function_defs=[fn_clean, fn_escaped])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["pins"] == 1
    assert len(fn_clean.body.stmts) == 1
    clean_calls = [
        s.expr.callee
        for s in fn_clean.body.stmts[0].expr.stmts
        if isinstance(s, IRExprStmt) and isinstance(s.expr, IRCall)
    ]
    assert "__btrc_arc_retain" not in clean_calls
    esc_calls = [
        s.expr.callee
        for s in fn_escaped.body.stmts[1].expr.stmts
        if isinstance(s, IRExprStmt) and isinstance(s.expr, IRCall)
    ]
    assert "__btrc_arc_retain" in esc_calls


def test_item_a_keeps_pin_for_reassigned_param_global_static_and_cleared() -> None:
    fn_reassigned_param = IRFunctionDef(
        name="reassigned_param",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="dst"), IRParam(c_type=CType(text="Arr*"), name="other")],
        body=IRBlock(
            stmts=[
                IRAssign(target=IRVar(name="dst"), value=IRVar(name="other")),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="dst"))),
            ]
        ),
    )
    fn_binop_reassigned_param = IRFunctionDef(
        name="binop_reassigned_param",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="dst")],
        body=IRBlock(
            stmts=[
                IRExprStmt(expr=IRBinOp(left=IRVar(name="dst"), op="=", right=IRLiteral(text="NULL"))),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="dst"))),
            ]
        ),
    )
    fn_global = IRFunctionDef(
        name="global_var",
        return_type=CType(text="void"),
        params=[],
        body=IRBlock(stmts=[IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="g_shared")))]),
    )
    fn_static = IRFunctionDef(
        name="static_local",
        return_type=CType(text="void"),
        params=[],
        body=IRBlock(
            stmts=[
                IRVarDecl(
                    c_type=CType(text="Arr*"),
                    name="cached",
                    init=IRLiteral(text="NULL"),
                    is_static=True,
                ),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="cached"))),
            ]
        ),
    )
    fn_cleared = IRFunctionDef(
        name="cleared_local",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="src")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Arr*"), name="local", init=IRVar(name="src")),
                IRAssign(target=IRVar(name="local"), value=IRLiteral(text="NULL")),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="local"))),
            ]
        ),
    )
    module = IRModule(function_defs=[fn_reassigned_param, fn_binop_reassigned_param, fn_global, fn_static, fn_cleared])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["pins"] == 0


def test_elides_item_b_field_borrow_when_unmutated() -> None:
    pure_helper = IRFunctionDef(
        name="pure_get",
        return_type=CType(text="int"),
        params=[],
        body=IRBlock(stmts=[IRReturn(value=IRLiteral(text="NULL"))]),
    )
    arr_set = IRFunctionDef(
        name="btrc_Array_int_set",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="a")],
        body=IRBlock(
            stmts=[
                IRAssign(
                    target=IRFieldAccess(obj=IRVar(name="a"), field="length", arrow=True),
                    value=IRLiteral(text="0"),
                )
            ]
        ),
    )
    mut_helper = IRFunctionDef(
        name="mut_plane",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="t")],
        body=IRBlock(
            stmts=[
                IRAssign(
                    target=IRFieldAccess(obj=IRVar(name="t"), field="plane0", arrow=True),
                    value=IRLiteral(text="NULL"),
                )
            ]
        ),
    )
    fn_ok = IRFunctionDef(
        name="ok_field",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="t")],
        body=IRBlock(
            stmts=[
                IRExprStmt(
                    expr=_build_pin_stmt_expr(
                        IRFieldAccess(obj=IRVar(name="t"), field="plane0", arrow=True),
                        extra_stmts=[IRExprStmt(expr=IRCall(callee="pure_get", args=[]))],
                    )
                )
            ]
        ),
    )
    fn_mut = IRFunctionDef(
        name="mut_field",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="t")],
        body=IRBlock(
            stmts=[
                IRExprStmt(
                    expr=_build_pin_stmt_expr(
                        IRFieldAccess(obj=IRVar(name="t"), field="plane0", arrow=True),
                        extra_stmts=[IRExprStmt(expr=IRCall(callee="mut_plane", args=[IRVar(name="t")]))],
                    )
                )
            ]
        ),
    )
    module = IRModule(function_defs=[pure_helper, arr_set, mut_helper, fn_ok, fn_mut])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["field_borrows"] == 1


def test_strip_cleanups_recurses_into_switch_dowhile_and_var_decl_unwind() -> None:
    fn = IRFunctionDef(
        name="switch_and_dowhile",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Arr*"), name="dst"), IRParam(c_type=CType(text="int"), name="tag")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Arr*"), name="__btrc_call_operand_1"),
                IRVarDecl(c_type=CType(text="Arr*"), name="__btrc_kept_operand_1", init=IRLiteral(text="NULL")),
                IRVarDecl(c_type=CType(text="Arr*"), name="__btrc_released_operand_1"),
                IRExprStmt(expr=IRBinOp(left=IRVar(name="__btrc_call_operand_1"), op="=", right=IRVar(name="dst"))),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="__btrc_call_operand_1")])),
                IRExprStmt(
                    expr=IRBinOp(
                        left=IRVar(name="__btrc_kept_operand_1"),
                        op="=",
                        right=IRVar(name="__btrc_call_operand_1"),
                    )
                ),
                IRExprStmt(expr=IRCall(callee="btrc_Array_int_set", args=[IRVar(name="__btrc_call_operand_1")])),
                IRExprStmt(
                    expr=IRBinOp(
                        left=IRVar(name="__btrc_released_operand_1"),
                        op="=",
                        right=IRVar(name="__btrc_kept_operand_1"),
                    )
                ),
                IRExprStmt(
                    expr=IRBinOp(left=IRVar(name="__btrc_kept_operand_1"), op="=", right=IRLiteral(text="NULL"))
                ),
                IRExprStmt(
                    expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_released_operand_1")])
                ),
                IRSwitch(
                    value=IRVar(name="tag"),
                    cases=[
                        IRCase(
                            value=IRLiteral(text="1"),
                            body=[
                                IRLabel(name="__btrc_unwind_1"),
                                IRVarDecl(
                                    c_type=CType(text="Arr*"),
                                    name="__btrc_scope_released_2",
                                    init=IRVar(name="__btrc_kept_operand_1"),
                                ),
                                IRAssign(target=IRVar(name="__btrc_kept_operand_1"), value=IRLiteral(text="NULL")),
                                IRExprStmt(
                                    expr=IRCall(
                                        callee="__btrc_arc_release_acyclic",
                                        args=[IRVar(name="__btrc_scope_released_2")],
                                    )
                                ),
                            ],
                        )
                    ],
                ),
                IRDoWhile(
                    condition=IRLiteral(text="0"),
                    body=IRBlock(
                        stmts=[
                            IRVarDecl(
                                c_type=CType(text="Arr*"),
                                name="__btrc_scope_released_3",
                                init=IRVar(name="__btrc_kept_operand_1"),
                            ),
                            IRAssign(target=IRVar(name="__btrc_kept_operand_1"), value=IRLiteral(text="NULL")),
                            IRExprStmt(
                                expr=IRCall(
                                    callee="__btrc_arc_release_acyclic",
                                    args=[IRVar(name="__btrc_scope_released_3")],
                                )
                            ),
                        ]
                    ),
                ),
            ]
        ),
    )
    module = IRModule(function_defs=[fn])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["pins"] == 1
    remaining_vars = [node.name for node in fn.body.walk() if isinstance(node, (IRVar, IRVarDecl))]
    assert "__btrc_kept_operand_1" not in remaining_vars
    assert "__btrc_released_operand_1" not in remaining_vars
    assert "__btrc_scope_released_2" not in remaining_vars
    assert "__btrc_scope_released_3" not in remaining_vars


def test_specializes_item_c_borrowed_getter_and_checks_actual_field_and_nested_returns() -> None:
    getter = IRFunctionDef(
        name="btrc_Tile_getPlane",
        return_type=CType(text="Obj*"),
        params=[IRParam(c_type=CType(text="Tile*"), name="self")],
        is_static=True,
        body=IRBlock(
            stmts=[
                IRVarDecl(
                    c_type=CType(text="Obj*"),
                    name="__btrc_ret_1",
                    init=IRFieldAccess(obj=IRVar(name="self"), field="plane0", arrow=True),
                ),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="__btrc_ret_1")])),
                IRReturn(value=IRVar(name="__btrc_ret_1")),
            ]
        ),
    )
    nested_unretained_getter = IRFunctionDef(
        name="btrc_Tile_badGetter",
        return_type=CType(text="Obj*"),
        params=[IRParam(c_type=CType(text="Tile*"), name="self"), IRParam(c_type=CType(text="int"), name="flag")],
        is_static=True,
        body=IRBlock(
            stmts=[
                IRIf(
                    condition=IRVar(name="flag"),
                    then_block=IRBlock(
                        stmts=[
                            IRVarDecl(
                                c_type=CType(text="Obj*"),
                                name="other",
                                init=IRFieldAccess(obj=IRVar(name="self"), field="plane0", arrow=True),
                            ),
                            IRReturn(value=IRVar(name="other")),
                        ]
                    ),
                ),
                IRVarDecl(
                    c_type=CType(text="Obj*"),
                    name="__btrc_ret_1",
                    init=IRFieldAccess(obj=IRVar(name="self"), field="plane0", arrow=True),
                ),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="__btrc_ret_1")])),
                IRReturn(value=IRVar(name="__btrc_ret_1")),
            ]
        ),
    )
    mut_plane0 = IRFunctionDef(
        name="mut_plane0",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="t")],
        body=IRBlock(
            stmts=[
                IRAssign(
                    target=IRFieldAccess(obj=IRVar(name="t"), field="plane0", arrow=True),
                    value=IRLiteral(text="NULL"),
                )
            ]
        ),
    )
    caller_ok = IRFunctionDef(
        name="use_clean",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="tile")],
        body=IRBlock(
            stmts=[
                IRExprStmt(
                    expr=IRStmtExpr(
                        stmts=[
                            IRAssign(
                                target=IRVar(name="__btrc_call_result_1"),
                                value=IRCall(callee="btrc_Tile_getPlane", args=[IRVar(name="tile")]),
                            ),
                            IRExprStmt(
                                expr=IRCall(
                                    callee="__btrc_arc_release_acyclic",
                                    args=[IRVar(name="__btrc_call_result_1")],
                                )
                            ),
                        ],
                        result=IRVar(name="__btrc_call_result_1"),
                    )
                )
            ]
        ),
    )
    caller_mutated_field = IRFunctionDef(
        name="use_mutated_plane",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="tile")],
        body=IRBlock(
            stmts=[
                IRExprStmt(
                    expr=IRStmtExpr(
                        stmts=[
                            IRAssign(
                                target=IRVar(name="__btrc_call_result_1"),
                                value=IRCall(callee="btrc_Tile_getPlane", args=[IRVar(name="tile")]),
                            ),
                            IRExprStmt(expr=IRCall(callee="mut_plane0", args=[IRVar(name="tile")])),
                            IRExprStmt(
                                expr=IRCall(
                                    callee="__btrc_arc_release_acyclic",
                                    args=[IRVar(name="__btrc_call_result_1")],
                                )
                            ),
                        ],
                        result=IRVar(name="__btrc_call_result_1"),
                    )
                )
            ]
        ),
    )
    caller_bad_getter = IRFunctionDef(
        name="use_bad_getter",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Tile*"), name="tile")],
        body=IRBlock(
            stmts=[
                IRExprStmt(
                    expr=IRStmtExpr(
                        stmts=[
                            IRAssign(
                                target=IRVar(name="__btrc_call_result_1"),
                                value=IRCall(
                                    callee="btrc_Tile_badGetter",
                                    args=[IRVar(name="tile"), IRLiteral(text="1")],
                                ),
                            ),
                            IRExprStmt(
                                expr=IRCall(
                                    callee="__btrc_arc_release_acyclic",
                                    args=[IRVar(name="__btrc_call_result_1")],
                                )
                            ),
                        ],
                        result=IRVar(name="__btrc_call_result_1"),
                    )
                )
            ]
        ),
    )
    module = IRModule(
        function_defs=[
            getter,
            nested_unretained_getter,
            mut_plane0,
            caller_ok,
            caller_mutated_field,
            caller_bad_getter,
        ]
    )
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["borrowed_getters"] == 1
    assert any(fn.name == "btrc_Tile_getPlane__btrc_borrowed" for fn in module.function_defs)
    assert any(decl.name == "btrc_Tile_getPlane__btrc_borrowed" for decl in module.function_decls)
    assert not any(fn.name == "btrc_Tile_badGetter__btrc_borrowed" for fn in module.function_defs)
    # caller_mutated_field must keep the retaining getter because plane0 was modified
    mut_call = caller_mutated_field.body.stmts[0].expr.stmts[0].value
    assert mut_call.callee == "btrc_Tile_getPlane"


def test_item_e_elides_non_escaping_alias_and_preserves_returning_temp() -> None:
    fn_ok = IRFunctionDef(
        name="local_alias_ok",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Obj*"), name="p")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Obj*"), name="alias", init=IRVar(name="p")),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="alias")])),
                IRExprStmt(expr=IRCall(callee="inspect", args=[IRVar(name="alias")])),
                IRVarDecl(c_type=CType(text="Obj*"), name="__btrc_scope_released_1", init=IRVar(name="alias")),
                IRAssign(target=IRVar(name="alias"), value=IRLiteral(text="NULL")),
                IRExprStmt(
                    expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_scope_released_1")])
                ),
            ]
        ),
    )
    fn_ret_temp = IRFunctionDef(
        name="return_temp_must_stay_retained",
        return_type=CType(text="Obj*"),
        params=[IRParam(c_type=CType(text="Obj*"), name="value")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Obj*"), name="__btrc_ret_1", init=IRVar(name="value")),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="__btrc_ret_1")])),
                IRVarDecl(c_type=CType(text="Obj*"), name="__btrc_topology_return_2", init=IRVar(name="__btrc_ret_1")),
                IRReturn(value=IRVar(name="__btrc_topology_return_2")),
            ]
        ),
    )
    fn_escaped_via_decl = IRFunctionDef(
        name="escaped_via_decl",
        return_type=CType(text="Obj*"),
        params=[IRParam(c_type=CType(text="Obj*"), name="p")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Obj*"), name="alias", init=IRVar(name="p")),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="alias")])),
                IRVarDecl(c_type=CType(text="Obj*"), name="copy", init=IRVar(name="alias")),
                IRVarDecl(c_type=CType(text="Obj*"), name="__btrc_scope_released_1", init=IRVar(name="alias")),
                IRAssign(target=IRVar(name="alias"), value=IRLiteral(text="NULL")),
                IRExprStmt(
                    expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_scope_released_1")])
                ),
                IRReturn(value=IRVar(name="copy")),
            ]
        ),
    )
    module = IRModule(function_defs=[fn_ok, fn_ret_temp, fn_escaped_via_decl])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["local_aliases"] == 1
    ok_calls = [n.callee for n in fn_ok.body.walk() if isinstance(n, IRCall)]
    assert "__btrc_arc_retain" not in ok_calls
    assert "__btrc_arc_release_acyclic" not in ok_calls
    ret_calls = [n.callee for n in fn_ret_temp.body.walk() if isinstance(n, IRCall)]
    assert "__btrc_arc_retain" in ret_calls
    esc_calls = [n.callee for n in fn_escaped_via_decl.body.walk() if isinstance(n, IRCall)]
    assert "__btrc_arc_retain" in esc_calls


def test_elision_skips_functions_reachable_from_destructor_hooks() -> None:
    """Helpers called by a destructor hook may receive a destroying object; retain must stay observable."""
    fn_hold = IRFunctionDef(
        name="hold",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="Node*"), name="n")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text="Node*"), name="me", init=IRVar(name="n")),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="me")])),
                IRVarDecl(c_type=CType(text="Node*"), name="__btrc_scope_released_1", init=IRVar(name="me")),
                IRAssign(target=IRVar(name="me"), value=IRLiteral(text="NULL")),
                IRExprStmt(
                    expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_scope_released_1")])
                ),
            ]
        ),
    )
    fn_hook = IRFunctionDef(
        name="__btrc_Node_destructor_hook",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="void*"), name="object")],
        body=IRBlock(
            stmts=[
                IRExprStmt(expr=IRCall(callee="hold", args=[IRVar(name="object")])),
            ]
        ),
    )
    module = IRModule(function_defs=[fn_hold, fn_hook])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["local_aliases"] == 0
    hold_calls = [n.callee for n in fn_hold.body.walk() if isinstance(n, IRCall)]
    assert "__btrc_arc_retain" in hold_calls
    assert "__btrc_arc_release_acyclic" in hold_calls
