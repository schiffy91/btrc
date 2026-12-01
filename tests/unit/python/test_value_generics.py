"""Unit tests for value generics, constant folding, and const-literal parity."""

from __future__ import annotations

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.analyzer.value_generics import ValueGenericEvaluator
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.generated import TypeExpr


def _analyze(source: str):
    program = Parser(Lexer(source, filename="test.btrc").tokenize()).parse()
    return SemanticAnalyzer().analyze(program)


def test_value_generic_encoding_roundtrip() -> None:
    enc_pos = ValueGenericEvaluator.encode_const_generic_base(TypeExpr(base="int"), 4, {})
    assert ValueGenericEvaluator.decode_const_generic_base(enc_pos) == ("i", 4)
    assert ValueGenericEvaluator.legacy_const_generic_component(enc_pos) == "vi4"
    assert ValueGenericEvaluator.c_literal_for_const_generic(enc_pos) == "4"

    enc_neg = ValueGenericEvaluator.encode_const_generic_base(TypeExpr(base="int"), -4, {})
    assert ValueGenericEvaluator.decode_const_generic_base(enc_neg) == ("i", -4)
    assert ValueGenericEvaluator.legacy_const_generic_component(enc_neg) == "vim4"
    assert ValueGenericEvaluator.c_literal_for_const_generic(enc_neg) == "(-4)"

    enc_bool = ValueGenericEvaluator.encode_const_generic_base(TypeExpr(base="bool"), 1, {})
    assert ValueGenericEvaluator.decode_const_generic_base(enc_bool) == ("b", 1)
    assert ValueGenericEvaluator.legacy_const_generic_component(enc_bool) == "vb1"
    assert ValueGenericEvaluator.c_literal_for_const_generic(enc_bool) == "true"


def test_value_generic_folding_equivalence_and_shift() -> None:
    src = """
const int FOUR = 4;
class Buf<T, const int N> {
    private T data[N];
    public int length() { return N; }
}
int main() {
    Buf<int, 2 + 2> a = new Buf<int, 0x4>();
    Buf<int, FOUR> b = new Buf<int, (8 >> 1)>();
    return a.length() + b.length();
}
"""
    analyzed = _analyze(src)
    assert not analyzed.errors, analyzed.errors
    assert len(analyzed.generic_instances.get("Buf", [])) == 1


def test_value_generic_rejects_float_assign_and_addr() -> None:
    bad_float = """
class Bad<const float X> {
    public float get() { return X; }
}
int main() { return 0; }
"""
    assert any("integral" in e for e in _analyze(bad_float).errors)

    bad_assign = """
class BadAssign<const int N> {
    public int bump() { N = 1; return N; }
}
int main() { return 0; }
"""
    assert any("Cannot assign to constant generic parameter 'N'" in e for e in _analyze(bad_assign).errors)

    bad_addr = """
class BadAddr<const int N> {
    public const int* addr() { return &N; }
}
int main() { return 0; }
"""
    assert any("Cannot take the address of constant generic parameter 'N'" in e for e in _analyze(bad_addr).errors)


def test_value_generic_rejects_infinite_recursion_cycle() -> None:
    src = """
class Countdown<const int N> {
    public int go() {
        var next = new Countdown<N - 1>();
        return next.go();
    }
}
int main() {
    var c = new Countdown<4>();
    return c.go();
}
"""
    analyzed = _analyze(src)
    assert analyzed.errors


def test_const_list_literal_strips_outer_const_while_explicit_const_arg_rejected() -> None:
    ok_src = """
class Vector<T> { public int length; public Vector() {} public void push(T x) {} }
const int R = 8;
const int V = 16;
int main() {
    var dims = [R, V];
    return dims.length;
}
"""
    analyzed_ok = _analyze(ok_src)
    assert not analyzed_ok.errors, analyzed_ok.errors

    bad_src = """
class Box<T> { public T value; }
int main() {
    Box<const int> b = new Box<const int>();
    return b.value;
}
"""
    analyzed_bad = _analyze(bad_src)
    assert any("const-qualified" in e for e in analyzed_bad.errors)
