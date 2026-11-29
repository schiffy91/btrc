"""The built-in GPU value types and functions as ordinary CPU features.

docs/design/gpu-native.md 2.3 and 2.4 make Float2..Float4, Int2..Int4,
UInt2..UInt4, Matrix3x3, Matrix4x4, Float16 and BFloat16 value types of CPU
code too, and the built-in functions callable from it. D35 forbids
redeclaring a built-in GPU type name and D07 forbids calling an entry point.
Each diagnostic is pinned with its exact text and position; the self-hosted
compiler's parity with these is tests/unit/btrc/test_gpu_cpu_types_parity.py.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS, requires_host_c_compiler

MAIN = "int main() { return 0; }\n"
ENTRY = "@gpu compute void fill(ElementIndex element, ReadWriteBuffer<float> values) { values[element.index] = 1.0f; }\n"
D07 = "@gpu function '{}' cannot be called; dispatch it through GPUCommandBatch or draw it through GPURenderPass"


def errors(source: str) -> list[str]:
    return (
        SemanticAnalyzer()
        .analyze(Parser(Lexer(source, "<t>").tokenize()).parse())
        .errors
    )


# (id, program, first error as "<message> at <line>:<col>")
INVALID = (
    (
        "specialization-resource",
        "@gpu compute void f(ElementIndex e, @specialize ReadBuffer<int> values) {}\n"
        + MAIN,
        "@gpu function 'f': '@specialize' parameter 'values' must have scalar or enum type at 1:37",
    ),
    (
        "specialization-vector",
        "@gpu compute void f(ElementIndex e, @specialize Float2 scale) {}\n" + MAIN,
        "@gpu function 'f': '@specialize' parameter 'scale' must have scalar or enum type at 1:37",
    ),
    (
        "specialization-context",
        "@gpu compute void f(@specialize ElementIndex e) {}\n" + MAIN,
        "@gpu function 'f': '@specialize' parameter 'e' must have scalar or enum type at 1:21",
    ),
    (
        "specialization-assigned",
        "@gpu compute void f(ElementIndex e, @specialize int mode) { mode += 2; }\n"
        + MAIN,
        "@gpu function 'f': parameter 'mode' is a specialization constant and cannot be assigned at 1:61",
    ),
    (
        "specialization-rich-enum",
        "enum class Choice { One(int value), Two }\n@gpu compute void f(ElementIndex e, @specialize Choice mode) {}\n"
        + MAIN,
        "@gpu function 'f': '@specialize' parameter 'mode' must have scalar or enum type at 2:37",
    ),
    (
        "d35-struct",
        "struct Float3 { float x; }\n" + MAIN,
        "'Float3' is a built-in GPU type and cannot be redeclared at 1:8",
    ),
    (
        "d35-class",
        "class Sampler { }\n" + MAIN,
        "'Sampler' is a built-in GPU type and cannot be redeclared at 1:7",
    ),
    (
        "d35-enum",
        "enum Int2 { A, B };\n" + MAIN,
        "'Int2' is a built-in GPU type and cannot be redeclared at 1:6",
    ),
    (
        "d35-typedef",
        "typedef int Float16;\n" + MAIN,
        "'Float16' is a built-in GPU type and cannot be redeclared at 1:13",
    ),
    (
        "d35-interface",
        "interface ReadBuffer { void f(); }\n" + MAIN,
        "'ReadBuffer' is a built-in GPU type and cannot be redeclared at 1:11",
    ),
    (
        "d35-rich-enum",
        "enum class GPUArguments { One(int value), Two }\n" + MAIN,
        "'GPUArguments' is a built-in GPU type and cannot be redeclared at 1:12",
    ),
    (
        "d07-free",
        ENTRY + "int main() {\n\tfill(1, 2);\n\treturn 0;\n}\n",
        D07.format("fill") + " at 3:2",
    ),
    (
        "d07-static",
        "class Kernels { class @gpu compute void fill(ElementIndex element, ReadWriteBuffer<float> values) { values[element.index] = 1.0f; } }\n"
        "int main() {\n\tKernels.fill();\n\treturn 0;\n}\n",
        D07.format("fill") + " at 3:2",
    ),
    (
        "operator-int-scalar",
        "int main() {\n\tFloat3 v = Float3(1.0f);\n\tFloat3 w = v * 2;\n\treturn 0;\n}\n",
        "Operator '*' is not defined for 'Float3' and 'int' at 3:13",
    ),
    (
        "operator-mixed-vectors",
        "int main() {\n\tFloat3 v = Float3(1.0f);\n\tvar w = v + Int3(1);\n\treturn 0;\n}\n",
        "Operator '+' is not defined for 'Float3' and 'Int3' at 3:10",
    ),
    (
        "operator-ordered",
        "int main() {\n\tFloat2 v = Float2(1.0f);\n\tbool b = v < v;\n\treturn 0;\n}\n",
        "Operator '<' is not defined for 'Float2' and 'Float2' at 3:11",
    ),
    (
        "operator-float-remainder",
        "int main() {\n\tFloat2 v = Float2(1.0f);\n\tvar w = v % v;\n\treturn 0;\n}\n",
        "Operator '%' is not defined for 'Float2' and 'Float2' at 3:10",
    ),
    (
        "operator-matrix-equality",
        "int main() {\n\tMatrix3x3 m = Matrix3x3(1.0f);\n\tbool b = m == m;\n\treturn 0;\n}\n",
        "Operator '==' is not defined for 'Matrix3x3' and 'Matrix3x3' at 3:11",
    ),
    (
        "compound-result-type",
        "int main() {\n\tMatrix3x3 m = Matrix3x3(1.0f);\n\tm *= Float3(1.0f);\n\treturn 0;\n}\n",
        "Operator '*=' is not defined for 'Matrix3x3' and 'Float3' at 3:2",
    ),
    (
        "unary-not",
        "int main() {\n\tFloat2 v = Float2(1.0f);\n\tbool b = !v;\n\treturn 0;\n}\n",
        "Unary operator '!' is not defined for 'Float2' at 3:11",
    ),
    (
        "unary-complement-float",
        "int main() {\n\tFloat2 v = Float2(1.0f);\n\tvar w = ~v;\n\treturn 0;\n}\n",
        "Unary operator '~' is not defined for 'Float2' at 3:10",
    ),
    (
        "no-member",
        "int main() {\n\tFloat3 v = Float3(1.0f);\n\tfloat w = v.w;\n\treturn 0;\n}\n",
        "'Float3' has no member 'w' at 3:12",
    ),
    (
        "swizzle-not-assignable",
        "int main() {\n\tFloat3 v = Float3(1.0f);\n\tv.xy = Float2(0.0f);\n\treturn 0;\n}\n",
        "Assignment target is not assignable at 3:2",
    ),
    (
        "float16-has-no-member",
        "int main() {\n\tFloat16 h = 1.0f;\n\tvar b = h.bits;\n\treturn 0;\n}\n",
        "'Float16' has no member 'bits' at 3:10",
    ),
    (
        "no-constructor",
        "int main() {\n\tFloat3 v = Float3(1.0f, 2.0f);\n\treturn 0;\n}\n",
        "No constructor 'Float3' takes ('float', 'float') at 2:13",
    ),
    (
        "no-builtin",
        "int main() {\n\tfloat d = dot(Float3(1.0f), Int3(1));\n\treturn 0;\n}\n",
        "No built-in 'dot' takes ('Float3', 'Int3') at 2:12",
    ),
    (
        "gpu-only-builtin",
        "int main() {\n\tworkgroupBarrier();\n\treturn 0;\n}\n",
        "'workgroupBarrier' is only available in GPU code at 2:2",
    ),
    (
        "index-type",
        "int main() {\n\tFloat3 v = Float3(1.0f);\n\tfloat x = v[1.5f];\n\treturn 0;\n}\n",
        "Index expression must have an integral type at 3:14",
    ),
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [case[1:] for case in INVALID],
    ids=[case[0] for case in INVALID],
)
def test_cpu_value_diagnostics_are_exact(source: str, expected: str) -> None:
    reported = errors(source)
    assert reported, "the program must be rejected"
    assert reported[0] == expected


def test_value_types_are_ordinary_value_types() -> None:
    source = (
        "struct Particle { Float3 position; Float16 weight; Int2 cell; Matrix4x4 transform; }\n"
        "class Body { public Float4 color; public Body() { self.color = Float4(0.0f); } }\n"
        "Float3 origin = {1.0f, 2.0f, 3.0f};\n"
        "UInt3 counts(UInt3 previous) { return previous + UInt3(1u); }\n"
        "int main() {\n"
        "\tParticle particles[4];\n"
        "\tparticles[0].position = origin;\n"
        "\tFloat2 corners[2] = {{0.0f, 1.0f}, {1.0f, 0.0f}};\n"
        "\tBFloat16 heat = corners[1].x;\n"
        "\tfloat read = heat + particles[0].weight;\n"
        "\treturn (int)read;\n"
        "}\n"
    )
    assert errors(source) == []


def test_builtin_resolution_keeps_hosted_scalar_calls() -> None:
    """A hosted C declaration wins for the arguments it accepts; a vector argument takes the built-in."""
    source = (
        "int main() {\n"
        "\tdouble root = sqrt(2.0);\n"
        "\tFloat3 roots = sqrt(Float3(4.0f));\n"
        "\tfloat blended = clamp(2.0f, 0.0f, 1.0f);\n"
        "\treturn (int)(root + roots.x + blended);\n"
        "}\n"
    )
    analyzed = SemanticAnalyzer().analyze(
        Parser(Lexer(source, "<t>").tokenize()).parse()
    )
    assert analyzed.errors == []
    assert (
        len(analyzed.gpu_value_call_ids) == 3
    )  # sqrt(Float3), the Float3 constructor, clamp


def test_a_source_declaration_wins_over_a_builtin() -> None:
    source = "float clamp(float value) { return value; }\nint main() { return (int)clamp(2.0f); }\n"
    analyzed = SemanticAnalyzer().analyze(
        Parser(Lexer(source, "<t>").tokenize()).parse()
    )
    assert analyzed.errors == []
    assert not analyzed.gpu_value_call_ids


def _transpile(source: str, tmp_path: Path) -> str:
    path = tmp_path / "Program.btrc"
    path.write_text(source, encoding="utf-8")
    result = Compiler().compile(source, str(path), CompilerOptions(use_cache=False))
    assert result.failure is None, result.failure
    return result.c_source


def test_programs_without_value_types_select_no_value_helper(tmp_path: Path) -> None:
    c_source = _transpile(
        'int main() {\n\tfloat x = 2.0f;\n\tprint(f"{x}");\n\treturn 0;\n}\n', tmp_path
    )
    assert "btrc_Float" not in c_source
    assert "__btrc_gpu_" not in c_source


def test_value_types_lower_to_their_c_twins(tmp_path: Path) -> None:
    c_source = _transpile(
        "struct Particle { Float3 position; Float16 weight; }\n"
        "int main() {\n\tParticle p;\n\tp.position = Float3(1.0f) + Float3(2.0f);\n\tp.weight = 0.5f;\n"
        '\tprint(f"{p.position.y} {p.weight}");\n\treturn 0;\n}\n',
        tmp_path,
    )
    assert (
        "typedef struct btrc_Float3 { _Alignas(16) float x; float y; float z; } btrc_Float3;"
        in c_source
    )
    assert "btrc_Float3 position;" in c_source
    assert "btrc_Float16 weight;" in c_source
    assert "__btrc_gpu_splat_Float3(1.0f)" in c_source
    assert "__btrc_gpu_add_Float3(" in c_source
    assert "__btrc_gpu_from_float_Float16(0.5f)" in c_source


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler_path", HOST_C_COMPILERS)
def test_value_programs_compile_as_strict_c11_and_run(
    c_compiler_path: str, tmp_path: Path
) -> None:
    c_source = _transpile(
        "int main() {\n"
        "\tFloat4 c = Float4(1.0f, 2.0f, 3.0f, 4.0f);\n"
        "\tc.g = 5.0f;\n"
        "\tc[3] = c.x + c[1];\n"
        "\tMatrix4x4 m = Matrix4x4(2.0f);\n"
        "\tFloat4 scaled = m * c;\n"
        "\tFloat3 picked = scaled.wzy;\n"
        "\tFloat16 h = dot(picked, Float3(1.0f));\n"
        "\th += 0.5f;\n"
        '\tprint(f"{picked.x} {picked.y} {picked.z} {h} {scaled == Float4(2.0f, 10.0f, 6.0f, 12.0f)}");\n'
        "\treturn 0;\n"
        "}\n",
        tmp_path,
    )
    source = tmp_path / "program.c"
    binary = tmp_path / "program"
    source.write_text(c_source, encoding="utf-8")
    subprocess.run(
        [
            c_compiler_path,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
            "-lm",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    run = subprocess.run(
        [str(binary)], check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT
    )
    assert run.stdout == "12.000000 6.000000 10.000000 28.500000 true\n"


ORDERED_AND_EXPRESSION_BRACES = """
float nextValue() { return 5.0f; }
Float3 makeVector() { return {1.0f, 2.0f, 3.0f}; }
Matrix3x3 makeMatrix() { return {{{1.0f, 0.0f, 0.0f}, {0.0f, 2.0f, 0.0f}, {0.0f, 0.0f, 3.0f}}}; }
Float16 halvedHalf(Float16 h) { return h * 0.5f; }
int main() {
\tFloat16 h = 1.5f;
\tFloat3 a = {nextValue(), nextValue() + 1.0f, h};
\tFloat3 rows[2] = {{nextValue(), 0.0f, h}, {0.0f, nextValue(), 0.0f}};
\tMatrix3x3 m = {{{nextValue(), 0.0f, 0.0f}, {0.0f, nextValue(), 0.0f}, {0.0f, 0.0f, h}}};
\tFloat3 b;
\tb = {7.0f, 8.0f, 9.0f};
\tFloat3 c = makeVector();
\tMatrix3x3 d = makeMatrix();
\tFloat16 w = halvedHalf(3.0f);
\tFloat4 mut = Float4(1.0f, 2.0f, 3.0f, 4.0f);
\tmut[1]++;
\tmut[2] += 10.0f;
\tprint(f"{a.x} {a.y} {a.z} {rows[0].z} {rows[1].y} {m[0][0]} {m[1][1]} {m[2][2]} {b.z} {c.y} {d[1][1]} {w} {mut[1]} {mut[2]}");
\treturn 0;
}
"""
ORDERED_AND_EXPRESSION_OUTPUT = (
    "5.000000 6.000000 1.500000 1.500000 5.000000 5.000000 5.000000 1.500000 "
    "9.000000 2.000000 2.000000 1.500000 3.000000 13.000000\n"
)


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler_path", HOST_C_COMPILERS)
def test_ordered_and_expression_gpu_brace_initializers_run_under_strict_c11(
    c_compiler_path: str, tmp_path: Path
) -> None:
    c_source = _transpile(ORDERED_AND_EXPRESSION_BRACES, tmp_path)
    source = tmp_path / "braces.c"
    binary = tmp_path / "braces"
    source.write_text(c_source, encoding="utf-8")
    subprocess.run(
        [
            c_compiler_path,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
            "-lm",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    run = subprocess.run(
        [str(binary)], check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT
    )
    assert run.stdout == ORDERED_AND_EXPRESSION_OUTPUT
