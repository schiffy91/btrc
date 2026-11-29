"""Both compilers treat the built-in GPU value types and functions alike on the CPU.

The diagnostics pinned in tests/unit/python/test_gpu_cpu_types.py (D35,
D07 and the CPU operator, member, constructor and built-in errors of
docs/design/gpu-native.md 2.3 and 2.4) must be the first diagnostic of the
self-hosted ``btrcc`` too: identical message, line and column. A valid
program must transpile with both compilers to C that compiles as strict C11
and prints the same output.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.process_limits import (
    C_COMPILE_TIMEOUT,
    RUN_TIMEOUT,
    TRANSPILE_TIMEOUT,
)
from tests.harness.toolchains import configured_c_compiler
from tests.unit.btrc.diagnostic_harness import diagnostic_identity
from tests.unit.python.test_gpu_cpu_types import (
    INVALID,
    ORDERED_AND_EXPRESSION_BRACES,
    ORDERED_AND_EXPRESSION_OUTPUT,
)

REPO = Path(__file__).resolve().parents[3]
CORPUS_PROGRAM = REPO / "tests/corpus/gpu/GpuVectorMathCpu.btrc"
GOLDEN = REPO / "tests/corpus/gpu/expected/GpuVectorMathCpu.stdout"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="requires the POSIX self-host driver"
)


def _environment(tmp_path: Path) -> dict[str, str]:
    return {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache")}


def _reference(
    source: Path, output: Path, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            str(source),
            "-o",
            str(output),
        ],
        cwd=REPO,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def _selfhost(
    btrcc: Path, source: Path, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(btrcc), str(source)],
        cwd=REPO,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [case[1:] for case in INVALID],
    ids=[case[0] for case in INVALID],
)
def test_both_compilers_report_the_same_first_diagnostic(
    semantic_btrcc: Path, tmp_path: Path, source: str, expected: str
) -> None:
    program = tmp_path / "Probe.btrc"
    program.write_text(source, encoding="utf-8")
    reference = _reference(program, tmp_path / "Probe.c", tmp_path)
    selfhost = _selfhost(semantic_btrcc, program, tmp_path)
    assert reference.returncode == 1, reference.stderr
    assert selfhost.returncode == 1, selfhost.stderr
    message, _, position = expected.rpartition(" at ")
    line, col = (int(part) for part in position.split(":"))
    assert diagnostic_identity(reference.stderr) == (message, line, col)
    assert diagnostic_identity(selfhost.stderr) == (message, line, col)


def _run_c(c_source: str, tmp_path: Path, name: str) -> str:
    source = tmp_path / f"{name}.c"
    binary = tmp_path / name
    source.write_text(c_source, encoding="utf-8")
    subprocess.run(
        [
            *configured_c_compiler(),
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
    return subprocess.run(
        [str(binary)], check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT
    ).stdout


def test_the_cpu_vector_program_runs_alike_through_both_compilers(
    semantic_btrcc: Path, tmp_path: Path
) -> None:
    reference_c = tmp_path / "reference.c"
    reference = _reference(CORPUS_PROGRAM, reference_c, tmp_path)
    assert reference.returncode == 0, reference.stderr
    selfhost = _selfhost(semantic_btrcc, CORPUS_PROGRAM, tmp_path)
    assert selfhost.returncode == 0, selfhost.stderr
    golden = GOLDEN.read_text(encoding="utf-8")
    assert (
        _run_c(reference_c.read_text(encoding="utf-8"), tmp_path, "reference") == golden
    )
    assert _run_c(selfhost.stdout, tmp_path, "selfhost") == golden


def test_ordered_and_expression_gpu_braces_run_alike(
    semantic_btrcc: Path, tmp_path: Path
) -> None:
    program = tmp_path / "OrderedBraces.btrc"
    program.write_text(ORDERED_AND_EXPRESSION_BRACES, encoding="utf-8")
    reference_c = tmp_path / "reference.c"
    reference = _reference(program, reference_c, tmp_path)
    assert reference.returncode == 0, reference.stderr
    selfhost = _selfhost(semantic_btrcc, program, tmp_path)
    assert selfhost.returncode == 0, selfhost.stderr
    assert (
        _run_c(reference_c.read_text(encoding="utf-8"), tmp_path, "reference_braces")
        == ORDERED_AND_EXPRESSION_OUTPUT
    )
    assert (
        _run_c(selfhost.stdout, tmp_path, "selfhost_braces")
        == ORDERED_AND_EXPRESSION_OUTPUT
    )
