"""Unit tests for value generics, constant folding, and const-literal parity."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.analyzer.value_generics import ValueGenericEvaluator
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.generated import TypeExpr
from tests.harness.process_limits import (
    C_COMPILE_TIMEOUT,
    RUN_TIMEOUT,
    TRANSPILE_TIMEOUT,
)
from tests.harness.toolchains import configured_c_compiler

REPO = Path(__file__).resolve().parents[3]


def _analyze(source: str):
    program = Parser(Lexer(source, filename="test.btrc").tokenize()).parse()
    return SemanticAnalyzer().analyze(program)


def _transpile_python(
    source: Path,
    output: Path,
    tmp_path: Path,
    *,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            *extra_args,
            "-o",
            str(output),
        ],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "py-cache")},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def _transpile_btrcc(
    btrcc: Path,
    source: Path,
    *,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(btrcc), "--no-cache", *extra_args, str(source)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def _compile_and_run_strict_c11(c_path: Path, exe_path: Path) -> subprocess.CompletedProcess[str]:
    cc = configured_c_compiler()
    build = subprocess.run(
        [
            *cc,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(c_path),
            "-o",
            str(exe_path),
            "-lm",
            "-lpthread",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(exe_path)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert run.returncode == 0, run.stderr
    return run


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


def test_fixed_array_primitive_and_managed_dual_compiler_parity(immutable_btrcc: Path, tmp_path: Path) -> None:
    src = """
import Library.Core.Collections.FixedArray;

const int TWO = 2;
const int FOUR = 4;
int gDestroyed = 0;

class Box {
    public int value;
    public Box(int value) { self.value = value; }
    public void __del__() { gDestroyed = gDestroyed + 1; }
}

class TreeNode {
    public TreeNode? next;
    public int id;
    public TreeNode(int id) { self.id = id; self.next = null; }
}

class Holder<T, const int N> {
    public T? primary;
    public T data[N];
    public Holder() {}
    public void set(int index, T value) { self.data[index] = value; }
    public T get(int index) { return self.data[index]; }
}

class Offset<T, const int SHIFT> {
    public int shift() { return SHIFT; }
}

class Flag<const bool ON> {
    public bool enabled() { return ON; }
}

class FixedOps {
    public class int sumPair<const int N>(FixedArray<int, N> a, FixedArray<int, N> b) {
        int total = 0;
        for (int i = 0; i < N; i++) {
            total += a.get(i) + b.get(i);
        }
        return total;
    }
}

int runScope() {
    FixedArray<int, 2 + 2> a = new FixedArray<int, 0x4>();
    FixedArray<int, FOUR> b = new FixedArray<int, 1 << 2>();
    FixedArray<int, TWO + TWO> c = new FixedArray<int, (8 >> 1)>();
    for (int i = 0; i < 4; i++) {
        a.set(i, i + 1);
        b.set(i, (i + 1) * 10);
        c.set(i, i);
    }
    int total = FixedOps.sumPair(a, b) + c.get(3);

    var floats = new FixedArray<float, 3>();
    floats.fill(1.5f);

    var boxes = new FixedArray<Box, 3>();
    boxes.set(0, new Box(7));
    boxes.set(1, new Box(8));
    boxes.set(2, new Box(9));
    boxes.set(1, new Box(80));

    var names = new FixedArray<string, 2>();
    names.set(0, "alpha");
    names.set(1, "beta");

    var holder = new Holder<TreeNode, 2>();
    holder.set(0, new TreeNode(11));
    holder.set(1, new TreeNode(22));

    var off = new Offset<int, -4>();
    var flg = new Flag<true>();
    printf(
        "%d %d %d %d %s %d %d %d\\n",
        a.length(),
        total,
        (int)(floats.get(0) * 2.0f),
        boxes.get(1).value + boxes.get(2).value,
        names.get(1),
        holder.get(1).id,
        off.shift(),
        flg.enabled() ? 1 : 0
    );
    return 0;
}

int main() {
    runScope();
    printf("destroyed=%d\\n", gDestroyed);
    return 0;
}
"""
    source = tmp_path / "FixedArrayParity.btrc"
    source.write_text(src)
    py_c = tmp_path / "py.c"
    bt_c = tmp_path / "btrcc.c"

    py = _transpile_python(source, py_c, tmp_path)
    bt = _transpile_btrcc(immutable_btrcc, source)
    assert py.returncode == 0, py.stderr
    assert bt.returncode == 0, bt.stderr
    assert bt.stdout == py_c.read_text(), "Python and btrcc emitted different C for FixedArray"

    bt_c.write_text(bt.stdout)
    run = _compile_and_run_strict_c11(bt_c, tmp_path / "fixed_array_parity")
    assert run.stdout == "4 113 3 89 beta 22 -4 1\ndestroyed=4\n"


def test_shared_memory_const_expr_dual_compiler_parity(immutable_btrcc: Path, tmp_path: Path) -> None:
    src = """
const int TILE = 8;

@gpu compute(workgroup = [TILE, 1, 1])
void smemConstExprKernel(
    ElementIndex i,
    ReadWriteBuffer<float> dst,
    SharedMemory<float, TILE * 2> scratch,
    SharedMemory<float, (TILE + 4) << 1> wide
) {
    uint idx = i.index;
    scratch[idx] = (float)idx;
    wide[idx] = scratch[idx] + 1.0f;
    workgroupBarrier();
    dst[idx] = wide[idx];
}

int main() {
    printf("%d %d\\n", TILE * 2, (TILE + 4) << 1);
    return 0;
}
"""
    source = tmp_path / "SharedMemoryConstExpr.btrc"
    source.write_text(src)
    py_c = tmp_path / "smem_py.c"
    bt_c = tmp_path / "smem_btrcc.c"

    py = _transpile_python(source, py_c, tmp_path)
    bt = _transpile_btrcc(immutable_btrcc, source)
    assert py.returncode == 0, py.stderr
    assert bt.returncode == 0, bt.stderr
    assert bt.stdout == py_c.read_text(), "Python and btrcc emitted different C for SharedMemory const expr"

    py_ir = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "--emit-gpu-ir",
        ],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "py-gpuir-cache")},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    bt_ir = _transpile_btrcc(immutable_btrcc, source, extra_args=("--emit-gpu-ir",))
    assert py_ir.returncode == 0, py_ir.stderr
    assert bt_ir.returncode == 0, bt_ir.stderr
    assert bt_ir.stdout == py_ir.stdout, "Python and btrcc emitted different GPU IR for SharedMemory const expr"

    bt_c.write_text(bt.stdout)
    run = _compile_and_run_strict_c11(bt_c, tmp_path / "smem_const_expr")
    assert run.stdout == "16 24\n"


@pytest.mark.parametrize(
    ("case_name", "source_text", "expected_fragment"),
    [
        (
            "bad_float_param",
            "class Bad<const float X> { public float get() { return X; } }\nint main() { return 0; }\n",
            "integral",
        ),
        (
            "bad_assign",
            "class BadAssign<const int N> { public int bump() { N = 1; return N; } }\nint main() { return 0; }\n",
            "Cannot assign to constant generic parameter 'N'",
        ),
        (
            "bad_increment",
            "class BadInc<const int N> { public int bump() { N++; return N; } }\nint main() { return 0; }\n",
            "Cannot assign to constant generic parameter 'N'",
        ),
        (
            "bad_address",
            "class BadAddr<const int N> { public const int* addr() { return &N; } }\nint main() { return 0; }\n",
            "Cannot take the address of constant generic parameter 'N'",
        ),
        (
            "countdown_cycle",
            (
                "class Countdown<const int N> {\n"
                "    public int go() { var next = new Countdown<N - 1>(); return next.go(); }\n"
                "}\n"
                "int main() { var c = new Countdown<4>(); return c.go(); }\n"
            ),
            "Countdown",
        ),
        (
            "type_for_value",
            "class Buf<const int N> { public int len() { return N; } }\nint main() { var b = new Buf<int>(); return b.len(); }\n",
            "compile-time constant",
        ),
        (
            "value_for_type",
            "class Box<T> { public T value; }\nint main() { var b = new Box<42>(); return 0; }\n",
            "must be a type",
        ),
        (
            "out_of_range",
            "class Small<const uint8_t N> { public int len() { return (int)N; } }\nint main() { var s = new Small<300>(); return s.len(); }\n",
            "out of range",
        ),
        (
            "div_by_zero",
            "class BadDiv<const int N> { public int len() { return N; } }\nint main() { var b = new BadDiv<1 / 0>(); return b.len(); }\n",
            "Division by zero",
        ),
        (
            "explicit_const_arg",
            "class Box<T> { public T value; }\nint main() { Box<const int> b = new Box<const int>(); return b.value; }\n",
            "const-qualified",
        ),
    ],
)
def test_value_generic_diagnostics_dual_compiler_parity(
    immutable_btrcc: Path,
    tmp_path: Path,
    case_name: str,
    source_text: str,
    expected_fragment: str,
) -> None:
    source = tmp_path / f"{case_name}.btrc"
    source.write_text(source_text)
    py = _transpile_python(source, tmp_path / f"{case_name}_py.c", tmp_path, extra_args=("--no-stdlib",))
    bt = _transpile_btrcc(immutable_btrcc, source, extra_args=("--no-stdlib",))
    assert py.returncode != 0, f"python unexpectedly accepted {case_name}"
    assert bt.returncode != 0, f"btrcc unexpectedly accepted {case_name}"
    assert expected_fragment in py.stderr, f"python stderr missing {expected_fragment!r}: {py.stderr}"
    assert expected_fragment in bt.stderr, f"btrcc stderr missing {expected_fragment!r}: {bt.stderr}"


def test_const_list_literal_dual_compiler_parity(immutable_btrcc: Path, tmp_path: Path) -> None:
    src = """
class Vector<T> { public int length; public Vector() {} public void push(T x) {} }
const int R = 8;
const int V = 16;
int main() {
    var dims = [R, V];
    return dims.length;
}
"""
    source = tmp_path / "ConstList.btrc"
    source.write_text(src)
    py_c = tmp_path / "const_list_py.c"

    py = _transpile_python(source, py_c, tmp_path, extra_args=("--no-stdlib",))
    bt = _transpile_btrcc(immutable_btrcc, source, extra_args=("--no-stdlib",))
    assert py.returncode == 0, py.stderr
    assert bt.returncode == 0, bt.stderr
    assert bt.stdout == py_c.read_text(), "Python and btrcc emitted different C for const list literal"
