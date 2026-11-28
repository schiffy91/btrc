"""Unsupported lowering paths fail explicitly instead of emitting invalid C."""

import pytest

from src.compiler.python.backend.c_emitter import CEmitter
from src.compiler.python.ir.lowering.expressions import ExpressionLowerer
from src.compiler.python.ir.lowering.types import CodegenError
from src.compiler.python.ir.nodes import IRBinOp, IRExpr, IRLiteral, IRStmt


class UnknownNode:
    pass


class UnknownIRExpr(IRExpr):
    pass


class UnknownIRStmt(IRStmt):
    pass


def test_unknown_statement_raises_codegen_error():
    with pytest.raises(CodegenError, match="unsupported statement node: UnknownNode"):
        raise ExpressionLowerer.unsupported_node("statement", UnknownNode())


def test_unknown_expression_raises_codegen_error():
    with pytest.raises(CodegenError, match="unsupported expression node: UnknownNode"):
        raise ExpressionLowerer.unsupported_node("expression", UnknownNode())


def test_unknown_ir_expression_raises_emitter_error():
    with pytest.raises(TypeError, match="unsupported IR expression: UnknownIRExpr"):
        CEmitter()._expr(UnknownIRExpr())


def test_unknown_ir_statement_raises_emitter_error():
    with pytest.raises(TypeError, match="unsupported IR statement: UnknownIRStmt"):
        CEmitter()._emit_stmt(UnknownIRStmt())


def test_binary_layout_preserves_nested_line_breaks_without_host_recursion():
    emitter = CEmitter()
    leaf = IRLiteral("k")
    tree = leaf
    text = "k"
    for depth in range(2200):
        if depth % 2:
            tree = IRBinOp(leaf, "-", tree)
            text = emitter._compound("(", ["k", "-", text], ")", inline_separator=" ")
        else:
            tree = IRBinOp(tree, "+", leaf)
            text = emitter._compound("(", [text, "+", "k"], ")", inline_separator=" ")
    assert emitter._expr(tree) == text
