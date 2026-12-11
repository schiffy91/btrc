"""Library.System.IPC's shared-memory ring between processes, through both frontends.

The BTRC program forks its own peers: a producer and a consumer in separate
processes, six producers at once, peers that are killed between messages and in
the middle of a claim. The C program drives the ring's core from threads under
ThreadSanitizer, which the forking program cannot run under.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanReader
from tests.unit.python.test_network_runtime import _transpile

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "native" / "shm_ring"
PACKAGE = ROOT / "src" / "stdlib" / "System" / "IPC"
RUN_TIMEOUT = 240
COMPILE_TIMEOUT = 240
# Nix's developer variables select a toolchain that does not match Apple's
# clang, and its sanitizer runtimes deadlock in dyld under them.
NIX_ON_APPLE = {"DEVELOPER_DIR", "SDKROOT", "NIX_CFLAGS_COMPILE", "NIX_LDFLAGS", "MACOSX_DEPLOYMENT_TARGET"}
WAKE_LATENCY = re.compile(r"wake latency: \d+ of 100 under 10 ms, slowest \d+ us\n")


def _plain_environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in NIX_ON_APPLE}


def _compile(c_compiler: str, generated: Path, executable: Path, *, sanitized: bool) -> None:
    flags = ("-fsanitize=address,undefined", "-fno-sanitize-recover=all") if sanitized else ()
    if sys.platform != "darwin" or not sanitized:
        NativePlanBuilder().build(
            plan_path=generated.with_suffix(".json"),
            generated_c=generated,
            output=executable,
            cc=c_compiler,
            compile_flags=flags,
            link_flags=flags,
        )
        return

    def run(command, **options):
        return subprocess.run(["/usr/bin/clang", *command[1:]], **{**options, "env": _plain_environment()})

    NativePlanBuilder(runner=run).build(
        plan_path=generated.with_suffix(".json"),
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        compile_flags=flags,
        link_flags=flags,
    )


@pytest.mark.parametrize("c_compiler,sanitized", [("gcc", False), ("clang", False), ("clang", True)])
def test_ring_between_processes_on_both_frontends(
    compiler: str, c_compiler: str, sanitized: bool, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Order across wraps, many producers, killed and closed peers, timeouts, wake-ups, descriptors."""
    generated = tmp_path / f"ring-{compiler}.c"
    executable = tmp_path / f"ring-{compiler}"
    _transpile(compiler, FIXTURE / "ShmRingProcesses.btrc", generated, request)
    _compile(c_compiler, generated, executable, sanitized=sanitized)
    ran = subprocess.run(
        [str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT, env=_plain_environment()
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == (FIXTURE / "shm_ring_processes.expected").read_text()
    assert WAKE_LATENCY.fullmatch(ran.stderr), ran.stderr


def test_ring_program_plans_its_native_sources_alike(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Both frontends plan the one ring core and the region backend of the host's family."""
    generated = tmp_path / f"ring-{compiler}.c"
    plan = _transpile(compiler, FIXTURE / "ShmRingProcesses.btrc", generated, request)
    sources = {
        Path(unit.path).resolve().relative_to(PACKAGE.resolve()).as_posix()
        for unit in NativePlanReader().read(plan).units
        if unit.package == "btrc_stdlib_system_ipc"
    }
    assert sources == {"ShmRing.c", "Unix/ShmRegion.c"}
    if compiler == "btrc":
        reference = _transpile("python", FIXTURE / "ShmRingProcesses.btrc", tmp_path / "ring-reference.c", request)
        assert plan.read_bytes() == reference.read_bytes()


def test_ring_core_from_threads_under_thread_sanitizer(tmp_path: Path) -> None:
    """Four producer threads and a consumer on a 1 KiB ring, with no data race reported."""
    executable = tmp_path / "ring-threads"
    driver = "/usr/bin/clang" if sys.platform == "darwin" else "clang"
    libraries = [] if sys.platform == "darwin" else ["-lrt"]
    command = [
        driver,
        "-std=c11",
        "-pedantic-errors",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-g",
        "-pthread",
        "-fsanitize=thread",
        str(PACKAGE / "ShmRing.c"),
        str(PACKAGE / "Unix" / "ShmRegion.c"),
        str(FIXTURE / "ShmRingThreads.c"),
        "-o",
        str(executable),
        *libraries,
    ]
    built = subprocess.run(command, capture_output=True, text=True, timeout=COMPILE_TIMEOUT, env=_plain_environment())
    assert built.returncode == 0, built.stderr
    ran = subprocess.run(
        [str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT, env=_plain_environment()
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "PASS: 80000 messages from 4 producer threads in order\n"
    assert ran.stderr == ""
