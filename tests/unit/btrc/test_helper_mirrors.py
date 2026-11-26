"""Runtime parity contracts for self-hosted helper mirrors."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.c_toolchains import HOST_CLANG, configured_c_compiler, host_c_compiler

REPO = Path(__file__).resolve().parents[3]
BTRCC_SOURCE = REPO / "src/compiler/btrc/BtrccMain.btrc"
CC = configured_c_compiler()
# The depth test measures Clang's own default bracket-depth limit.
CLANG = HOST_CLANG

pytestmark = pytest.mark.skipif(
    host_c_compiler() is None,
    reason="needs a C compiler",
)


def _run(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=REPO,
        capture_output=True,
        text=True,
        **kwargs,
    )


@pytest.fixture(scope="module")
def btrcc_driver(immutable_btrcc: Path) -> Path:
    """The production self-host driver the whole suite already shares."""

    return immutable_btrcc


def _emit(btrcc_driver: Path, tmp_path: Path, source: str) -> str:
    program = tmp_path / "helper_mirror.btrc"
    program.write_text(source)
    emitted = _run(
        [str(btrcc_driver), "--no-stdlib", str(program)],
        timeout=30,
    )
    assert emitted.returncode == 0 and emitted.stderr == ""
    return emitted.stdout


def _reference_emit(tmp_path: Path, source: str) -> str:
    program = tmp_path / "reference.btrc"
    output = tmp_path / "reference.c"
    program.write_text(source)
    emitted = _run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-stdlib",
            "--no-cache",
            str(program),
            "-o",
            str(output),
        ],
        timeout=120,
    )
    assert emitted.returncode == 0 and emitted.stderr == "" and output.exists()
    return output.read_text()


def _compile(tmp_path: Path, source_text: str) -> Path:
    source = tmp_path / "helper_mirror.c"
    binary = tmp_path / "helper_mirror"
    source.write_text(source_text)
    compiled = _run(
        [
            *CC,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
        ],
        timeout=30,
    )
    assert compiled.returncode == 0 and binary.exists(), compiled.stderr
    return binary


def test_mirrored_helpers_execute_without_libm(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    generated = _emit(
        btrcc_driver,
        tmp_path,
        "#include <assert.h>\n"
        "class MagicOps<T> {\n"
        "    public MagicOps() {}\n"
        "    public uint hash(T value) { return __btrc_hash(value); }\n"
        "}\n"
        "int main() {\n"
        '    assert("  +12tail".toLong() == 12);\n'
        '    assert("999999999999999999999999".toInt() == 2147483647);\n'
        '    assert("yes".toBool() && !"false".toBool() && !"0".toBool());\n'
        "    assert(7.9 % 2.0 == 1);\n"
        "    MagicOps<double> reals = new MagicOps<double>();\n"
        "    uint zeroHash = reals.hash(0.0);\n"
        "    uint negativeZeroHash = reals.hash(-0.0);\n"
        "    assert(zeroHash == negativeZeroHash);\n"
        "    uint infinityHash = reals.hash(INFINITY);\n"
        "    uint sameInfinityHash = reals.hash(INFINITY);\n"
        "    assert(infinityHash == sameInfinityHash);\n"
        "    delete reals;\n"
        "    return 0;\n"
        "}\n",
    )

    for obsolete in (
        "strtol(",
        "truncl(",
        "isfinite(",
        "isnan(",
        "isinf(",
        "signbit(",
        "frexpl(",
        "fabsl(",
    ):
        assert obsolete not in generated
    assert "__btrc_parseBool" in generated
    assert "memcpy(bytes, &canonical, sizeof canonical);" in generated

    binary = _compile(tmp_path, generated)
    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 0
    assert executed.stdout == ""
    assert executed.stderr == ""


def test_real_modulo_rejects_open_cast_boundary_before_conversion(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    generated = _emit(
        btrcc_driver,
        tmp_path,
        "int main() {\n    double outside = 2147483648.0;\n    return outside % 2.0;\n}\n",
    )
    binary = _compile(tmp_path, generated)

    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 1
    assert executed.stdout == ""
    assert executed.stderr == "Floating modulo conversion out of range\n"


def test_nested_function_pointer_typedefs_are_dependency_ordered(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    generated = _emit(
        btrcc_driver,
        tmp_path,
        "#include <assert.h>\n"
        "int main() {\n"
        "    __fn_ptr<int, __fn_ptr<int, int> >? callback = null;\n"
        "    assert(callback == null);\n"
        "    return 0;\n"
        "}\n",
    )

    binary = _compile(tmp_path, generated)
    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 0


def test_selfhost_binary_inference_small_shapes_match_reference(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    source = (
        "int main() {\n"
        "    var integer = 1 + 2 + 3;\n"
        "    var floating = 1 + 2.0 + 3;\n"
        "    var rightNested = 1 + (2.0 + 3);\n"
        "    var comparison = 1 + 2 < 4;\n"
        "    return integer == 6 && floating == 6.0\n"
        "        && rightNested == 6.0 && comparison ? 0 : 1;\n"
        "}\n"
    )
    generated = _emit(btrcc_driver, tmp_path, source)
    reference = _reference_emit(tmp_path, source)

    assert generated == reference
    assert "int integer = ((1 + 2) + 3);" in generated
    assert "double floating = ((1 + 2.0) + 3);" in generated
    assert "double rightNested = (1 + (2.0 + 3));" in generated
    assert "bool comparison = ((1 + 2) < 4);" in generated

    binary = _compile(tmp_path, generated)
    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 0


@pytest.mark.skipif(not CLANG, reason="requires Clang's default depth limit")
def test_selfhost_long_string_concat_has_bounded_c_expression_depth(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    expression = " + ".join('"x"' for _ in range(500))
    generated = _emit(
        btrcc_driver,
        tmp_path,
        "string joined() { return "
        + expression
        + "; }\n"
        + "int main() { string value = joined(); "
        + "return value.length() == 500 ? 0 : 1; }\n",
    )
    source = tmp_path / "long_string_concat.c"
    binary = tmp_path / "long_string_concat"
    source.write_text(generated)
    compiled = _run(
        [
            CLANG,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
        ],
        timeout=120,
    )
    assert compiled.returncode == 0 and binary.exists(), compiled.stderr
    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 0


def test_structured_arc_header_type_roots_callback_abi_helper(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    generated = _emit(
        btrcc_driver,
        tmp_path,
        "class Box {\n"
        "    public int value;\n"
        "    public Box(int value) { self.value = value; }\n"
        "}\n"
        "int main() {\n"
        "    Box box = new Box(42);\n"
        "    return box.value == 42 ? 0 : 1;\n"
        "}\n",
    )

    callback_types = generated.index("typedef struct __btrc_arc_header {")
    embedded_header = generated.index("__btrc_arc_header __arc;")
    assert callback_types < embedded_header

    binary = _compile(tmp_path, generated)
    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 0
    assert executed.stdout == ""
    assert executed.stderr == ""


def test_helper_name_in_string_literal_does_not_root_helper(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    generated = _emit(
        btrcc_driver,
        tmp_path,
        'int main() { string marker = "__btrc_replace"; return marker.length() == 14 ? 0 : 1; }\n',
    )

    assert "static inline char* __btrc_replace(" not in generated
    binary = _compile(tmp_path, generated)
    executed = _run([str(binary)], timeout=15)
    assert executed.returncode == 0


def test_thread_only_runtime_omits_optional_cycle_and_launder_callables(
    btrcc_driver: Path,
    tmp_path: Path,
) -> None:
    emitted = _run(
        [
            str(btrcc_driver),
            str(REPO / "tests/corpus/threads/ThreadVoid.btrc"),
        ],
        timeout=120,
    )
    assert emitted.returncode == 0 and emitted.stderr == ""
    assert "static _Thread_local void** __btrc_suspects" not in emitted.stdout
    assert "void* volatile launder_slot;" in emitted.stdout
    assert "static inline void __btrc_suspect(" not in emitted.stdout
    assert "static inline void* __btrc_launder(" not in emitted.stdout

    source = tmp_path / "thread_only.c"
    binary = tmp_path / "thread_only"
    source.write_text(emitted.stdout)
    compiled = _run(
        [
            *CC,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-pthread",
            "-o",
            str(binary),
        ],
        timeout=60,
    )
    assert compiled.returncode == 0, compiled.stderr
    executed = _run([str(binary)], timeout=30)
    assert executed.returncode == 0
    assert executed.stdout == "PASS thread_void\n"
