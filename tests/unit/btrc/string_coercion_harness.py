"""Strict dual-compiler harness for implicit string conversion contracts."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT
from tests.unit.btrc.allocation_tracking_harness import tracked_strict_matrix
from tests.unit.btrc.dual_frontend_harness import compile_snippet_pair
from tests.unit.btrc.selfhost_snippet_harness import REPO, compile_source


def compile_pair(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    name: str,
    *,
    include_stdlib: bool,
) -> tuple[tuple[str, Path], tuple[str, Path]]:
    """Compile one source through both production frontends."""
    if not include_stdlib:
        return compile_snippet_pair(semantic_btrcc, tmp_path, source, name)

    selfhost, selfhost_c = compile_source(
        semantic_btrcc,
        tmp_path,
        source,
        no_stdlib=False,
    )
    program = tmp_path / f"{name}.reference.btrc"
    reference_c = tmp_path / f"{name}.reference.c"
    program.write_text(source)
    reference = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(program),
            "--no-cache",
            "-o",
            str(reference_c),
        ],
        cwd=REPO,
        env={
            **os.environ,
            "BTRC_CACHE_DIR": str(tmp_path / f"cache-{name}"),
        },
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    return ("selfhost", selfhost_c), ("reference", reference_c)


def assert_tracked_strict_pair(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture: Path,
    *,
    include_stdlib: bool = False,
    expected_stdout: str | None = None,
    fatal_error: str | None = None,
) -> None:
    """Compile and execute a fixture under strict GCC and Clang."""
    compiled = compile_pair(
        semantic_btrcc,
        tmp_path,
        fixture.read_text(),
        fixture.stem,
        include_stdlib=include_stdlib,
    )
    for artifact in compiled:
        tracked_strict_matrix(
            artifact,
            tmp_path,
            expected_stdout=expected_stdout,
            fatal_error=fatal_error,
        )


__all__ = ["assert_tracked_strict_pair", "compile_pair"]
