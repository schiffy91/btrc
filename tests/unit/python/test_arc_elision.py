"""Unit tests for Stage 5 ARC retain/release elision (items a-e)."""

from __future__ import annotations

from src.compiler.python.ir.nodes import (
    IRAddressOf,
    IRAssign,
    IRBlock,
    IRCall,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDef,
    IRModule,
    IRLiteral,
    IRParam,
    IRReturn,
    IRStmtExpr,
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
            IRExprStmt(expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_released_operand_1")])),
        ]
    )
    return IRStmtExpr(stmts=stmts, result=IRVar(name="__btrc_call_operand_1"))


def test_elides_item_a_local_pin_and_keeps_escaped_pin() -> None:
    fn_clean = IRFunctionDef(
        name="clean_fn",
        return_type="void",
        params=[IRParam(c_type="Arr*", name="dst")],
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type="Arr*", name="__btrc_kept_operand_1", init=IRLiteral(text="NULL")),
                IRVarDecl(c_type="Arr*", name="__btrc_released_operand_1", init=IRLiteral(text="NULL")),
                IRExprStmt(expr=_build_pin_stmt_expr(IRVar(name="dst"))),
            ]
        ),
    )
    fn_escaped = IRFunctionDef(
        name="escaped_fn",
        return_type="void",
        params=[IRParam(c_type="Arr*", name="dst")],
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


def test_elides_item_b_field_borrow_when_unmutated() -> None:
    pure_helper = IRFunctionDef(name="pure_get", return_type="int", params=[], body=IRBlock(stmts=[IRReturn(value=IRLiteral(text="NULL"))]))
    arr_set = IRFunctionDef(
        name="btrc_Array_int_set",
        return_type="void",
        params=[IRParam(c_type="Arr*", name="a")],
        body=IRBlock(
            stmts=[IRAssign(target=IRFieldAccess(obj=IRVar(name="a"), field="length", arrow=True), value=IRLiteral(text="0"))]
        ),
    )
    mut_helper = IRFunctionDef(
        name="mut_plane",
        return_type="void",
        params=[IRParam(c_type="Tile*", name="t")],
        body=IRBlock(
            stmts=[IRAssign(target=IRFieldAccess(obj=IRVar(name="t"), field="plane0", arrow=True), value=IRLiteral(text="NULL"))]
        ),
    )
    fn_ok = IRFunctionDef(
        name="ok_field",
        return_type="void",
        params=[IRParam(c_type="Tile*", name="t")],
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
        return_type="void",
        params=[IRParam(c_type="Tile*", name="t")],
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


def test_specializes_item_c_borrowed_getter() -> None:
    getter = IRFunctionDef(
        name="btrc_Array_Obj_get",
        return_type="Obj*",
        params=[IRParam(c_type="Arr*", name="self"), IRParam(c_type="int", name="i")],
        is_static=True,
        body=IRBlock(
            stmts=[
                IRVarDecl(c_type="Obj*", name="__btrc_ret_1", init=IRLiteral(text="NULL")),
                IRExprStmt(expr=IRCall(callee="__btrc_arc_retain", args=[IRVar(name="__btrc_ret_1")])),
                IRReturn(value=IRVar(name="__btrc_ret_1")),
            ]
        ),
    )
    caller = IRFunctionDef(
        name="use_table",
        return_type="void",
        params=[IRParam(c_type="Arr*", name="tables")],
        body=IRBlock(
            stmts=[
                IRExprStmt(
                    expr=IRStmtExpr(
                        stmts=[
                            IRAssign(
                                target=IRVar(name="__btrc_call_result_1"),
                                value=IRCall(callee="btrc_Array_Obj_get", args=[IRVar(name="tables")]),
                            ),
                            IRExprStmt(
                                expr=IRCall(callee="__btrc_arc_release_acyclic", args=[IRVar(name="__btrc_call_result_1")])
                            ),
                        ],
                        result=IRVar(name="__btrc_call_result_1"),
                    )
                )
            ]
        ),
    )
    module = IRModule(function_defs=[getter, caller])
    opt = ArcElisionPass(module)
    opt.run()
    assert opt.stats["borrowed_getters"] == 1
    assert any(fn.name == "btrc_Array_Obj_get__btrc_borrowed" for fn in module.function_defs)
