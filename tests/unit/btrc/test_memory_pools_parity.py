"""Reference/self-host, POD-payload rejection, and strict-C11 proofs for Library.Core.Memory."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]
FIXTURE = REPOSITORY / "tests/corpus/memory/MemoryPools.btrc"
EXPECTED = "PASS MemoryPools\n"


def _reference(source: Path, output: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "-o",
            str(output),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(cache)},
        capture_output=True,
        text=True,
        timeout=120,
    )


def _selfhost(compiler: Path, source: Path, output: Path) -> subprocess.CompletedProcess[str]:
    compiled = subprocess.run(
        [str(compiler), str(source)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if compiled.returncode == 0:
        output.write_text(compiled.stdout)
    return compiled


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a strict C11 compiler")
def test_memory_pools_fixture_runs_from_both_frontends_with_gcc_and_clang(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    generated = {
        "reference": tmp_path / "MemoryPoolsReference.c",
        "selfhost": tmp_path / "MemoryPoolsSelfhost.c",
    }
    reference = _reference(FIXTURE, generated["reference"], tmp_path / "reference-cache")
    selfhost = _selfhost(semantic_btrcc, FIXTURE, generated["selfhost"])
    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr

    for frontend, source in generated.items():
        for compiler in HOST_C_COMPILERS:
            executable = tmp_path / f"MemoryPools-{frontend}-{Path(compiler).name}"
            built = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(source),
                    "-pthread",
                    "-lm",
                    "-o",
                    str(executable),
                ],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert built.returncode == 0, built.stderr
            run = subprocess.run(
                [str(executable)],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert run.returncode == 0, run.stderr
            assert run.stdout == EXPECTED


@pytest.mark.parametrize(
    ("source_text", "expected_diagnostic"),
    (
        (
            "import Library.Core.Memory.SlabPool;\nint main() { SlabPool<string> pool; return 0; }\n",
            "SlabPool<T> payload must be realtime POD without managed ownership",
        ),
        (
            "import Library.Core.Memory.SlabPool;\n"
            "struct BadSlot { string name; };\n"
            "int main() { SlabPool<BadSlot> pool; return 0; }\n",
            "SlabPool<T> payload must be realtime POD without managed ownership",
        ),
        (
            "import Library.Core.Memory.Arena;\nint main() { ArenaSlice<string> slice; return 0; }\n",
            "ArenaSlice<T> payload must be realtime POD without managed ownership",
        ),
        (
            "import Library.Core.Memory.SlabPool;\n"
            "class Holder<T> { private SlabPool<T> _pool; public Holder() { self._pool = new SlabPool<T>(4); } }\n"
            "int main() { Holder<string> h = new Holder<string>(); return 0; }\n",
            "SlabPool<T> payload 'string' must be realtime POD without managed ownership",
        ),
    ),
)
def test_memory_pool_pod_rejections_match_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    source = tmp_path / "MemoryPoolsRejected.btrc"
    source.write_text(source_text)
    reference = _reference(source, tmp_path / "Ref.c", tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, tmp_path / "Self.c")
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert expected_diagnostic in reference.stderr
    assert expected_diagnostic in selfhost.stderr
