"""A failing destructor stops unwinding. Clean destructors leave the primary error intact."""

import subprocess
from pathlib import Path

import pytest

from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.unit.btrc.dual_frontend_harness import compile_snippet_pair
from tests.unit.btrc.selfhost_snippet_harness import REPO

FIXTURES = Path(__file__).with_name("fixtures")


@requires_host_c_compiler
@pytest.mark.parametrize(
    "fixture, stderr",
    [
        ("CleanupReentrancyRuntime", "Unhandled exception: cleanup failure\n"),
        (
            "CleanupUnhandledRuntime",
            "cleanup:3\ncleanup:2\nUnhandled exception: cleanup failure\n",
        ),
        (
            "CleanupUnhandledCleanRuntime",
            "cleanup:3\ncleanup:2\ncleanup:1\nUnhandled exception: unhandled primary\n",
        ),
    ],
)
def test_destructors_during_unwinding(semantic_btrcc: Path, tmp_path: Path, fixture: str, stderr: str) -> None:
    source = (FIXTURES / f"{fixture}.btrc").read_text()
    for frontend, generated in compile_snippet_pair(semantic_btrcc, tmp_path, source, fixture):
        for compiler in HOST_C_COMPILERS:
            executable = tmp_path / f"{frontend}-{Path(compiler).name}"
            built = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(generated),
                    "-lm",
                    "-lpthread",
                    "-o",
                    str(executable),
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert built.returncode == 0, built.stderr
            ran = subprocess.run([executable], cwd=REPO, capture_output=True, text=True, timeout=15)
            assert (ran.returncode, ran.stdout, ran.stderr) == (1, "", stderr)
