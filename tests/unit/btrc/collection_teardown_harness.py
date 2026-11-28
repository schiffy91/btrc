"""Shared dual-frontend harness for stdlib collection teardown contracts."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT
from tests.unit.btrc.dual_frontend_harness import REPO, strict_c11_matrix
from tests.unit.btrc.selfhost_snippet_harness import compile_source


def compile_stdlib_pair(
    semantic_btrcc: Path,
    output: Path,
    fixture: Path,
) -> tuple[tuple[str, Path], ...]:
    """Compile one stdlib-backed fixture through both production frontends."""
    source = fixture.read_text()
    selfhost, selfhost_c = compile_source(
        semantic_btrcc,
        output,
        source,
        no_stdlib=False,
    )

    program = output / f"{fixture.stem}.reference.btrc"
    reference_c = output / f"{fixture.stem}.reference.c"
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
            "BTRC_CACHE_DIR": str(output / "reference-cache"),
        },
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    return ("selfhost", selfhost_c), ("reference", reference_c)


def run_strict_matrix(
    artifacts: tuple[tuple[str, Path], ...],
    output: Path,
    *,
    fatal_error: str | None = None,
) -> None:
    """Build and execute both frontend outputs with every strict C compiler."""
    for artifact in artifacts:
        strict_c11_matrix(artifact, output, fatal_error=fatal_error)


__all__ = ["compile_stdlib_pair", "run_strict_matrix"]
