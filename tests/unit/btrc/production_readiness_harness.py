"""Dual-frontend execution helpers for production-readiness contracts."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.unit.btrc.allocation_tracking_harness import compiler_environment, tracked_strict_matrix
from tests.unit.btrc.dual_frontend_harness import REPO
from tests.unit.btrc.selfhost_snippet_harness import compile_reference_source, compile_source
from tests.unit.btrc.string_coercion_harness import compile_pair

CompiledPair = tuple[tuple[str, Path], tuple[str, Path]]
OutputValidator = Callable[[str], None]


def compile_no_dce_pair(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    name: str,
) -> CompiledPair:
    """Compile one standalone fixture with reachability pruning disabled."""
    program = tmp_path / f"{name}.btrc"
    program.write_text(source)

    selfhost_c = tmp_path / f"{name}.selfhost.c"
    selfhost = subprocess.run(
        [str(semantic_btrcc), "--no-stdlib", "--no-dce", str(program)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if selfhost.returncode == 0:
        selfhost_c.write_text(selfhost.stdout)

    reference_c = tmp_path / f"{name}.reference.c"
    reference = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(program),
            "--no-stdlib",
            "--no-cache",
            "--no-dce",
            "-o",
            str(reference_c),
        ],
        cwd=REPO,
        env={
            **os.environ,
            "BTRC_CACHE_DIR": str(tmp_path / f"{name}-cache"),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    return ("selfhost-no-dce", selfhost_c), ("reference-no-dce", reference_c)


def compile_fixture_pair(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture: Path,
    *,
    include_stdlib: bool = False,
) -> CompiledPair:
    """Compile one standalone fixture through both production frontends."""
    return compile_pair(
        semantic_btrcc,
        tmp_path,
        fixture.read_text(),
        fixture.stem,
        include_stdlib=include_stdlib,
    )


def run_strict_pair(
    compiled: CompiledPair,
    tmp_path: Path,
    *,
    validate_stdout: OutputValidator | None = None,
) -> None:
    """Build and execute both outputs with every strict hosted C compiler."""
    for frontend, generated in compiled:
        for compiler in HOST_C_COMPILERS:
            compiler_name = Path(compiler).name
            executable = tmp_path / f"{frontend}-{compiler_name}-production"
            environment = compiler_environment(compiler)
            build = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(generated),
                    "-pthread",
                    "-lm",
                    "-o",
                    str(executable),
                ],
                cwd=REPO,
                env=environment,
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert build.returncode == 0, build.stderr
            run = subprocess.run(
                [str(executable)],
                cwd=REPO,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert run.returncode == 0, run.stderr
            if validate_stdout is not None:
                validate_stdout(run.stdout)


def run_tracked_fixture_pair(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture: Path,
    *,
    fatal_error: str | None = None,
) -> None:
    """Execute a dual-frontend fixture with strict allocation accounting."""
    for artifact in compile_fixture_pair(semantic_btrcc, tmp_path, fixture):
        tracked_strict_matrix(artifact, tmp_path, fatal_error=fatal_error)


def compile_diagnostic_pair(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    """Compile an invalid standalone source through both semantic frontends."""
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    return selfhost, reference


__all__ = [
    "compile_diagnostic_pair",
    "compile_fixture_pair",
    "compile_no_dce_pair",
    "run_strict_pair",
    "run_tracked_fixture_pair",
]
