"""Unit tests for Stage 5 ARC retain/release elision (items a-e)."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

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
from src.compiler.python.main import Compiler
from tests.harness.toolchains import HOST_C_COMPILERS, requires_host_c_compiler, sanitizer_clang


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


def _compiler_env(compiler: str) -> dict[str, str] | None:
    if sys.platform != "darwin" or os.path.realpath(compiler) != "/usr/bin/clang":
        return None
    env = {
        name: os.environ[name]
        for name in ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE")
        if name in os.environ
    }
    env.update({"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": "/tmp"})
    return env


def _extract_c_function(c_source: str, signature_prefix: str) -> str:
    pos = 0
    while True:
        start = c_source.index(signature_prefix, pos)
        line_end = c_source.index("\n", start)
        header = c_source[start:line_end]
        if header.rstrip().endswith("{"):
            brace = c_source.index("{", start)
            break
        pos = line_end + 1
    depth = 0
    for idx in range(brace, len(c_source)):
        ch = c_source[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return c_source[start : idx + 1]
    raise AssertionError(f"unterminated function body for {signature_prefix}")


def _build_and_run_c11(
    tmp_path: Path,
    c_source: str,
    compiler: str,
    label: str,
    *,
    opt_flag: str = "-O2",
    extra_flags: tuple[str, ...] = (),
    pthread: bool = False,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    c_file = tmp_path / f"{label}.c"
    binary = tmp_path / label
    c_file.write_text(c_source, encoding="utf-8")
    env = _compiler_env(compiler)
    cmd = [
        compiler,
        "-std=c11",
        "-pedantic-errors",
        "-Wall",
        "-Wextra",
        "-Werror",
        opt_flag,
        *extra_flags,
        str(c_file),
        *(("-pthread",) if pthread else ()),
        "-o",
        str(binary),
    ]
    built = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, f"{compiler} {opt_flag} failed:\n{built.stderr}"
    run_env = dict(os.environ if env is None else env)
    if extra_env:
        run_env.update(extra_env)
    return subprocess.run([str(binary)], env=run_env, capture_output=True, text=True, timeout=60)


_STACK_PROMO_SOURCE = """
#include <assert.h>
int destroyedCount = 0;
int destroyedSum = 0;

class Resource {
    public int id;
    public string tag;
    public Resource(int id, string tag) {
        self.id = id;
        self.tag = tag;
    }
    public int score() {
        return self.id * 2 + self.tag.length;
    }
    public void __del__() {
        destroyedCount = destroyedCount + 1;
        destroyedSum = destroyedSum + self.id;
    }
}

int inspectResource(Resource r) {
    return r.score();
}

int useNormal(int base) {
    Resource a = new Resource(base, "ok");
    return inspectResource(a);
}

int useThrowing(int base) {
    int result = 0;
    try {
        Resource b = new Resource(base, "unwind");
        result = b.score();
        if (result > 0) {
            throw "boom";
        }
    } catch (string err) {
        result = result + 1;
    }
    return result;
}

int main() {
    int s1 = useNormal(10);
    assert(s1 == 22);
    assert(destroyedCount == 1);
    assert(destroyedSum == 10);

    int s2 = useThrowing(25);
    assert(s2 == 57);
    assert(destroyedCount == 2);
    assert(destroyedSum == 35);
    return 0;
}
"""

_STACK_PROMO_ESCAPE_SOURCE = """
#include <assert.h>
class Box {
    public int v;
    public Box(int v) { self.v = v; }
    public int get() { return self.v; }
}

class Holder {
    public Box? item;
    public Holder() { self.item = null; }
}

class Fragile {
    public int x;
    public Fragile(int x) {
        self.x = x;
        if (x < 0) { throw "negative"; }
    }
}

Box? gBox = null;
Box? gSink = null;

Box makeReturned(int v) {
    Box b = new Box(v);
    return b;
}

void sinkBox(Box b) {
    gSink = b;
}

int storeInField() {
    Holder h = new Holder();
    Box f = new Box(2);
    h.item = f;
    if (h.item != null) { return h.item.get(); }
    return -1;
}

int storeInVector() {
    Vector<Box> items = [];
    Box elem = new Box(3);
    items.push(elem);
    return items.get(0).get();
}

int storeInGlobal() {
    Box g = new Box(4);
    gBox = g;
    Box? saved = gBox;
    if (saved != null) { return saved.get(); }
    return -1;
}

int allocInLoop() {
    int total = 0;
    for (int i = 0; i < 3; i++) {
        Box lp = new Box(i + 1);
        total = total + lp.get();
    }
    return total;
}

int passToEscaping() {
    Box p = new Box(5);
    sinkBox(p);
    Box? saved = gSink;
    if (saved != null) { return saved.get(); }
    return -1;
}

int localNonEscaping() {
    Box localOnly = new Box(99);
    return localOnly.get();
}

int throwingCtor() {
    Fragile ok = new Fragile(7);
    return ok.x;
}

int main() {
    Box r = makeReturned(1);
    assert(r.get() == 1);
    assert(storeInField() == 2);
    assert(storeInVector() == 3);
    assert(storeInGlobal() == 4);
    assert(allocInLoop() == 6);
    assert(passToEscaping() == 5);
    assert(localNonEscaping() == 99);
    assert(throwingCtor() == 7);
    gBox = null;
    gSink = null;
    return 0;
}
"""

_THREAD_LOCAL_AND_SHARED_SOURCE = """
#include <assert.h>
class LocalToken {
    public int v;
    public string label;
    public LocalToken(int v, string label) {
        self.v = v;
        self.label = label;
    }
    public int value() {
        return self.v + self.label.length;
    }
}

class SharedCounter {
    public int v;
    public SharedCounter(int v) {
        self.v = v;
    }
}

LocalToken makeLocalToken(int v) {
    LocalToken tok = new LocalToken(v, "local");
    return tok;
}

int exerciseLocalTokens() {
    LocalToken heapTok = makeLocalToken(10);
    LocalToken alias = heapTok;
    LocalToken stackTok = new LocalToken(20, "stack");
    return alias.value() + stackTok.value();
}

int main() {
    int localSum = exerciseLocalTokens();
    assert(localSum == 40);

    SharedCounter shared = new SharedCounter(7);
    Thread<int> t1 = spawn(() => {
        int acc = 0;
        for (int i = 0; i < 50; i++) {
            acc = acc + shared.v;
        }
        return acc;
    });
    Thread<int> t2 = spawn(() => {
        int acc = 0;
        for (int i = 0; i < 50; i++) {
            acc = acc + shared.v;
        }
        return acc;
    });
    int r1 = t1.join();
    int r2 = t2.join();
    assert(r1 == 350);
    assert(r2 == 350);
    return 0;
}
"""


@requires_host_c_compiler
def test_stack_promotion_end_to_end_normal_and_exception_unwind(tmp_path: Path) -> None:
    compiled = Compiler().compile(_STACK_PROMO_SOURCE, str(tmp_path / "stack_promo.btrc"))
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    c_source = compiled.c_source

    assert "Resource __btrc_stack_obj_1 = {0};" in c_source
    assert "__btrc_Resource_arc_type_stack" in c_source
    destroy_stack = _extract_c_function(c_source, "static void Resource__btrc_destroy_stack(")
    assert "free(" not in destroy_stack
    assert "__btrc_string_release(" in destroy_stack

    use_normal = _extract_c_function(c_source, "int useNormal(")
    assert "Resource_new(" not in use_normal
    assert "Resource_init(" in use_normal
    assert "__btrc_Resource_arc_type_stack" in use_normal

    use_throwing = _extract_c_function(c_source, "int useThrowing(")
    assert "Resource_new(" not in use_throwing
    assert "Resource_init(" in use_throwing
    # Both unwind paths release through a hoisted descriptor that destroys in place.
    descriptors = set(re.findall(r"__btrc_arc_release_stack\(\w+, \(&(__btrc_fb_\d+)\)\)", use_throwing))
    assert len(descriptors) == 1
    assert use_throwing.count("__btrc_arc_release_stack(") == 2
    assert (
        f"static const __btrc_arc_type {descriptors.pop()} = "
        "{NULL, Resource__btrc_destroy_stack, NULL, NULL, NULL, NULL, 0};" in c_source
    )

    for compiler in HOST_C_COMPILERS:
        cc_name = Path(compiler).name
        for opt_flag in ("-O0", "-O2"):
            res = _build_and_run_c11(tmp_path, c_source, compiler, f"stack-{cc_name}-{opt_flag[1:]}", opt_flag=opt_flag)
            assert res.returncode == 0, res.stderr

    san = sanitizer_clang()
    if san is not None:
        res = _build_and_run_c11(
            tmp_path,
            c_source,
            san,
            "stack-asan-ubsan",
            opt_flag="-O1",
            extra_flags=("-fsanitize=address,undefined", "-fno-omit-frame-pointer"),
            extra_env={"ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1"},
        )
        assert res.returncode == 0, res.stderr


@requires_host_c_compiler
def test_stack_promotion_rejects_escaping_and_loop_allocations(tmp_path: Path) -> None:
    compiled = Compiler().compile(_STACK_PROMO_ESCAPE_SOURCE, str(tmp_path / "stack_escape.btrc"))
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    c_source = compiled.c_source

    # Non-escaping local IS stack-promoted
    local_fn = _extract_c_function(c_source, "int localNonEscaping(")
    assert "Box __btrc_stack_obj_1 = {0};" in local_fn
    assert "Box_new(" not in local_fn

    # Every escaping / loop / throwing-constructor allocation MUST stay on the heap
    for fn_sig, new_call in (
        ("Box* makeReturned(", "Box_new("),
        ("int storeInField(", "Box_new("),
        ("int storeInVector(", "Box_new("),
        ("int storeInGlobal(", "Box_new("),
        ("int allocInLoop(", "Box_new("),
        ("int passToEscaping(", "Box_new("),
        ("int throwingCtor(", "Fragile_new("),
    ):
        body = _extract_c_function(c_source, fn_sig)
        assert new_call in body, f"expected heap {new_call} in {fn_sig}"
        assert "__btrc_stack_obj_" not in body, f"unexpected stack promotion in {fn_sig}"

    res = _build_and_run_c11(tmp_path, c_source, HOST_C_COMPILERS[0], "stack-escape-c11", opt_flag="-O2")
    assert res.returncode == 0, res.stderr

    san = sanitizer_clang()
    if san is not None:
        res = _build_and_run_c11(
            tmp_path,
            c_source,
            san,
            "stack-escape-asan",
            opt_flag="-O1",
            extra_flags=("-fsanitize=address,undefined", "-fno-omit-frame-pointer"),
            extra_env={"ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1"},
        )
        assert res.returncode == 0, res.stderr


@requires_host_c_compiler
def test_thread_local_arc_rewrites_local_and_keeps_shared_atomic_tsan(tmp_path: Path) -> None:
    compiled = Compiler().compile(_THREAD_LOCAL_AND_SHARED_SOURCE, str(tmp_path / "thread_local.btrc"))
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    c_source = compiled.c_source

    exercise_fn = _extract_c_function(c_source, "int exerciseLocalTokens(")
    assert "__btrc_arc_retain_local(" in exercise_fn
    assert "__btrc_arc_release_acyclic_local(" in exercise_fn
    assert "__btrc_arc_retain(" not in exercise_fn
    assert "__btrc_arc_release_acyclic(" not in exercise_fn
    assert "LocalToken __btrc_stack_obj_1 = {0};" in exercise_fn

    main_fn = _extract_c_function(c_source, "int main(")
    assert re.search(r"__btrc_arc_retain\(shared\)", main_fn)
    assert "__btrc_arc_release_acyclic(" in main_fn
    assert "__btrc_arc_retain_local(" not in main_fn
    assert "__btrc_arc_release_acyclic_local(" not in main_fn

    for compiler in HOST_C_COMPILERS:
        cc_name = Path(compiler).name
        res = _build_and_run_c11(tmp_path, c_source, compiler, f"tl-arc-{cc_name}", opt_flag="-O2", pthread=True)
        assert res.returncode == 0, res.stderr

    san = sanitizer_clang()
    if san is not None:
        res = _build_and_run_c11(
            tmp_path,
            c_source,
            san,
            "tl-arc-tsan",
            opt_flag="-O1",
            extra_flags=("-fsanitize=thread",),
            pthread=True,
            extra_env={"TSAN_OPTIONS": "halt_on_error=1"},
        )
        assert res.returncode == 0, res.stderr


_STACK_PROMO_REENTRANT_SOURCE = """
#include <assert.h>

int gStackHookRuns = 0;

class StackScratch {
    public string label;
    public int value;

    public StackScratch(string label, int value) {
        self.label = label;
        self.value = value;
    }

    public int score() {
        return self.value + self.label.length;
    }

    public void __del__() {
        gStackHookRuns = gStackHookRuns + 1;
    }
}

int helperWithStackObj(string label, int base) {
    StackScratch scratch = new StackScratch(label, base);
    return scratch.score();
}

interface ITearDown {
    int runTearDown();
}

class TearDownWorker implements ITearDown {
    public int runTearDown() {
        return helperWithStackObj("drain", 10);
    }
}

class CyclicOwner {
    public CyclicOwner? peer;
    public ITearDown? worker;
    public int initScore;

    public CyclicOwner(ITearDown? worker) {
        self.peer = null;
        self.worker = worker;
        self.initScore = helperWithStackObj("topology", 20);
    }

    public void __del__() {
        if (self.worker != null) {
            int s = self.worker.runTearDown();
            assert(s == 15);
        }
    }
}

int runReentrantStackCases() {
    ITearDown worker = new TearDownWorker();
    CyclicOwner owner = new CyclicOwner(worker);
    return owner.initScore;
}

int main() {
    int score = runReentrantStackCases();
    assert(score == 28);
    assert(gStackHookRuns == 2);
    return 0;
}
"""


@requires_host_c_compiler
def test_stack_promotion_inside_cyclic_constructor_and_virtual_destructor(tmp_path: Path) -> None:
    compiled = Compiler().compile(_STACK_PROMO_REENTRANT_SOURCE, str(tmp_path / "stack_reentrant.btrc"))
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    c_source = compiled.c_source

    helper_fn = _extract_c_function(c_source, "int helperWithStackObj(")
    assert "StackScratch __btrc_stack_obj_1 = {0};" in helper_fn
    assert "__btrc_arc_release_stack(" in helper_fn
    assert "__btrc_arc_release_acyclic(" not in helper_fn

    for compiler in HOST_C_COMPILERS:
        cc_name = Path(compiler).name
        for opt_flag in ("-O0", "-O2"):
            res = _build_and_run_c11(
                tmp_path,
                c_source,
                compiler,
                f"stack-reentrant-{cc_name}-{opt_flag[1:]}",
                opt_flag=opt_flag,
            )
            assert res.returncode == 0, res.stderr

    san = sanitizer_clang()
    if san is not None:
        res = _build_and_run_c11(
            tmp_path,
            c_source,
            san,
            "stack-reentrant-asan",
            opt_flag="-O1",
            extra_flags=("-fsanitize=address,undefined", "-fno-omit-frame-pointer"),
            extra_env={"ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1"},
        )
        assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("stack_promo", _STACK_PROMO_SOURCE),
        ("stack_escape", _STACK_PROMO_ESCAPE_SOURCE),
        ("stack_reentrant", _STACK_PROMO_REENTRANT_SOURCE),
        ("thread_local_and_shared", _THREAD_LOCAL_AND_SHARED_SOURCE),
    ],
)
def test_stack_promotion_and_thread_local_arc_dual_compiler_parity(
    tmp_path: Path,
    immutable_btrcc: Path,
    name: str,
    source: str,
) -> None:
    src_file = tmp_path / f"{name}.btrc"
    src_file.write_text(source, encoding="utf-8")

    ref_compiled = Compiler().compile(source, str(src_file))
    assert ref_compiled.successful, (ref_compiled.failure, ref_compiled.diagnostics)

    btrcc_out = tmp_path / f"{name}_btrcc.c"
    proc = subprocess.run(
        [str(immutable_btrcc), str(src_file), "--no-cache", "-o", str(btrcc_out)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert btrcc_out.read_text(encoding="utf-8") == ref_compiled.c_source


def test_native_adapter_cleanup_cast_runs_even_when_destructor_reachable() -> None:
    """Destructor-reachable native adapters still cast raw native outputs (e.g. CFTypeRef)
    to `struct __btrc_native_*` when initializing cleanup temps under strict C11."""
    from src.compiler.python.ir.nodes import IRCast

    adapter = IRFunctionDef(
        name="__btrc_native_adapter_1",
        return_type=CType(text="int"),
        params=[IRParam(c_type=CType(text="CFTypeRef"), name="input_ref")],
        role="native_adapter",
        body=IRBlock(
            stmts=[
                IRVarDecl(
                    c_type=CType(text="CFTypeRef"),
                    name="__btrc_native_output_value",
                    init=IRLiteral(text="NULL"),
                ),
                IRVarDecl(
                    c_type=CType(text="struct __btrc_native_CFTypeRef*"),
                    name="__btrc_scope_released_4",
                    init=IRVar(name="__btrc_native_output_value"),
                ),
                IRVarDecl(
                    c_type=CType(text="struct __btrc_native_CFTypeRef*"),
                    name="__btrc_scope_released_5",
                    init=IRVar(name="input_ref"),
                ),
            ]
        ),
    )
    dtor = IRFunctionDef(
        name="AudioDevice___del__",
        return_type=CType(text="void"),
        params=[IRParam(c_type=CType(text="AudioDevice*"), name="self")],
        body=IRBlock(
            stmts=[
                IRExprStmt(expr=IRCall(callee="__btrc_native_adapter_1", args=[IRLiteral(text="NULL")])),
            ]
        ),
    )
    module = IRModule(function_defs=[adapter, dtor])
    ArcElisionPass(module).run()
    for index in (1, 2):
        init = adapter.body.stmts[index].init
        assert isinstance(init, IRCast), init
        assert init.target_type.text == "struct __btrc_native_CFTypeRef*"


def test_volatile_local_is_not_stack_promoted() -> None:
    """Stack promotion must not strip `volatile` from a local class variable."""
    source = """
class Box {
    public int value;
    public Box(int v) { self.value = v; }
}

int main() {
    volatile Box box = new Box(7);
    return box.value - 7;
}
"""
    compiled = Compiler().compile(source, "volatile_box.btrc")
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    main_fn = _extract_c_function(compiled.c_source, "int main(")
    assert "volatile" in main_fn
    assert "__btrc_stack_obj_" not in main_fn
