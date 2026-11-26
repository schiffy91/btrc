"""Strict optimization coverage for formatted-string allocation."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.unit.btrc.dual_frontend_harness import REPO, compile_snippet_pair

pytestmark = pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a C11 compiler")

FIXTURES = (
    (
        REPO / "tests/corpus/strings/FstringBasic.btrc",
        "x=42\nPASS: test_fstring_basic\n",
    ),
    (
        Path(__file__).with_name("fixtures") / "FstringAllocationC11.btrc",
        "\nPASS: formatted string allocation is non-null\n",
    ),
    (
        Path(__file__).with_name("fixtures") / "FstringQualifiedValues.btrc",
        "7|11|1.500000|true|pointer|text|converted|12\n",
    ),
)


@pytest.mark.parametrize(("fixture", "expected_stdout"), FIXTURES, ids=[fixture.stem for fixture, _ in FIXTURES])
def test_fstring_allocation_is_warning_clean_after_optimization(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture: Path,
    expected_stdout: str,
) -> None:
    compiled = compile_snippet_pair(
        semantic_btrcc,
        tmp_path,
        fixture.read_text(),
        fixture.stem,
    )
    for frontend, generated in compiled:
        for compiler in HOST_C_COMPILERS:
            for optimization in ("-O0", "-O1", "-O2"):
                output = tmp_path / f"{frontend}-{Path(compiler).name}-{optimization[1:]}"
                build = subprocess.run(
                    [
                        compiler,
                        "-std=c11",
                        "-pedantic-errors",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        optimization,
                        str(generated),
                        "-pthread",
                        "-lm",
                        "-o",
                        str(output),
                    ],
                    cwd=REPO,
                    env=os.environ,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                assert build.returncode == 0, build.stderr
                executed = subprocess.run(
                    [str(output)],
                    cwd=REPO,
                    env=os.environ,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                assert executed.returncode == 0, executed.stderr
                assert executed.stdout == expected_stdout
