"""System/Daemon/Unix/PosixDaemon.h compiles as the first include of a strict C11 unit.

glibc declares O_CLOEXEC, O_NOFOLLOW, lstat and realpath only for a feature
macro, which strict C11 does not set. The Daemon manifest defines _GNU_SOURCE
for Linux ahead of every include of generated C; the header defines it too,
so a unit that includes it first on its own (as the SVM build did) compiles.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, HOST_C_COMPILERS, requires_host_c_compiler

ROOT = Path(__file__).resolve().parents[3]
HEADER = ROOT / "src/stdlib/System/Daemon/Unix/PosixDaemon.h"


@requires_host_c_compiler
@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX header")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_posix_daemon_header_compiles_alone_under_strict_c11(tmp_path: Path, c_compiler: str, level: str):
    unit = tmp_path / "daemon.c"
    unit.write_text(f'#include "{HEADER}"\n\nint main(void) {{ return btrcPosixDaemonPathAbsent("/") ? 1 : 0; }}\n')
    result = subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            level,
            "-c",
            str(unit),
            "-o",
            str(tmp_path / "daemon.o"),
        ],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
