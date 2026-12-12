"""Library.Media.Realtime.RealtimeWorkerPool, through both frontends and in C.

The BTRC program runs random dependency graphs on 0, 1, 3 and 7 workers,
whole and one level at a time, from a @realtime callback between period
brackets, and compares every run with the single-thread result; on glibc it
also counts the C allocator's calls around the steady-state runs and requires
none. The C harness drives the pool's core directly: under ThreadSanitizer,
AddressSanitizer and the allocation counter, and through a run that times out
while a worker still holds a task. On Linux a load test saturates every CPU
under a 100 ms RLIMIT_RTTIME and checks that no worker is killed and that an
overrunning one is demoted. The jitter benchmark runs in a short mode,
which checks its renders but not its timing.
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
FIXTURE = ROOT / "tests" / "native" / "realtime_pool"
PACKAGE = ROOT / "src" / "stdlib" / "Media" / "Realtime"
RUN_TIMEOUT = 240
COMPILE_TIMEOUT = 240
# Nix's developer variables select a toolchain that does not match Apple's
# clang, and its sanitizer runtimes deadlock in dyld under them.
NIX_ON_APPLE = {"DEVELOPER_DIR", "SDKROOT", "NIX_CFLAGS_COMPILE", "NIX_LDFLAGS", "MACOSX_DEPLOYMENT_TARGET"}
GLIBC = sys.platform.startswith("linux")
PASS = "PASS: 4080 runs matched one thread on 0, 1, 3 and 7 workers\n"


def _plain_environment() -> dict[str, str]:
    if sys.platform != "darwin":
        return dict(os.environ)
    return {key: value for key, value in os.environ.items() if key not in NIX_ON_APPLE}


def _platform_sources() -> list[Path]:
    if sys.platform == "darwin":
        return [PACKAGE / "Apple" / "WorkerThreads.c"]
    return [PACKAGE / "Posix" / "WorkerThreads.c", PACKAGE / "Linux" / "RealtimeKit.c"]


def _platform_libraries() -> list[str]:
    if sys.platform == "darwin":
        return ["-framework", "CoreAudio", "-framework", "AudioToolbox", "-framework", "CoreFoundation"]
    return ["-lm"]


def _build_c(executable: Path, program: str, *flags: str) -> None:
    driver = "/usr/bin/clang" if sys.platform == "darwin" else "clang"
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
        *flags,
        f"-I{PACKAGE / 'Native'}",
        str(PACKAGE / "Native" / "WorkerPool.c"),
        *map(str, _platform_sources()),
        str(FIXTURE / program),
        "-o",
        str(executable),
        *_platform_libraries(),
    ]
    built = subprocess.run(command, capture_output=True, text=True, timeout=COMPILE_TIMEOUT, env=_plain_environment())
    assert built.returncode == 0, built.stderr


@pytest.mark.parametrize("c_compiler", ["gcc", "clang"])
def test_pool_program_matches_one_thread_on_both_frontends(
    compiler: str, c_compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Whole, level-by-level and callback runs equal the single-thread result, and allocate nothing."""
    generated = tmp_path / f"pool-{compiler}.c"
    executable = tmp_path / f"pool-{compiler}"
    _transpile(compiler, FIXTURE / "PoolConformance.btrc", generated, request)
    NativePlanBuilder().build(
        plan_path=generated.with_suffix(".json"), generated_c=generated, output=executable, cc=c_compiler
    )
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    counted = "allocations during the counted runs: 0\n" if GLIBC else "allocations: not counted on this system\n"
    assert ran.stdout == PASS + counted
    assert ran.stderr == ""


def test_pool_program_is_the_same_c_and_plan_on_both_frontends(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Both frontends plan the pool core and the host's thread backend, and emit the same bytes."""
    generated = tmp_path / f"pool-{compiler}.c"
    plan = _transpile(compiler, FIXTURE / "PoolConformance.btrc", generated, request)
    sources = {
        Path(unit.path).resolve().relative_to(PACKAGE.resolve()).as_posix()
        for unit in NativePlanReader().read(plan).units
        if unit.package == "btrc_stdlib_media_realtime"
    }
    assert sources == {"Native/WorkerPool.c", *(p.relative_to(PACKAGE).as_posix() for p in _platform_sources())}
    if compiler == "btrc":
        reference = tmp_path / "pool-reference.c"
        reference_plan = _transpile("python", FIXTURE / "PoolConformance.btrc", reference, request)
        assert generated.read_bytes() == reference.read_bytes()
        assert plan.read_bytes() == reference_plan.read_bytes()


@pytest.mark.parametrize("sanitizer", ["thread", "address,undefined"])
def test_pool_core_under_sanitizers(sanitizer: str, tmp_path: Path) -> None:
    """Random graphs, level runs, a timed-out run and bad arguments, with nothing reported."""
    executable = tmp_path / "pool-core"
    _build_c(executable, "WorkerPoolCore.c", f"-fsanitize={sanitizer}", "-fno-sanitize-recover=all")
    ran = subprocess.run(
        [str(executable), "12"], capture_output=True, text=True, timeout=RUN_TIMEOUT, env=_plain_environment()
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.endswith("PASS: 1008 runs matched one thread on 0, 1, 3 and 7 workers\n"), ran.stdout


@pytest.mark.skipif(not GLIBC, reason="the allocation counter replaces glibc's allocator")
def test_pool_core_allocates_nothing_while_running(tmp_path: Path) -> None:
    """With every allocator entry point counted, runs on 0 to 7 workers make no call."""
    executable = tmp_path / "pool-core-allocations"
    _build_c(executable, "WorkerPoolCore.c", "-DCOUNT_ALLOCATIONS")
    ran = subprocess.run([str(executable), "40"], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.endswith("allocations while armed: 0\n"), ran.stdout


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="RLIMIT_RTTIME and SIGXCPU demotion are Linux's")
def test_pool_survives_saturated_cpus_under_a_tight_rttime(tmp_path: Path) -> None:
    """Every CPU busy and RLIMIT_RTTIME at 100 ms: no worker is killed, and an overrun demotes one."""
    executable = tmp_path / "pool-load"
    _build_c(executable, "WorkerPoolLoad.c")
    ran = subprocess.run([str(executable), "2"], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"exit {ran.returncode}: {ran.stdout}{ran.stderr}"
    summary = re.fullmatch(r"PASS runs=(\d+) promoted=(\d+) demoted=(\d+) soft=(\d+) hard=(\d+) busy=\d+\n", ran.stdout)
    assert summary is not None, ran.stdout
    runs, promoted, demoted, soft, hard = map(int, summary.groups())
    assert runs > 0 and soft <= hard // 2
    if promoted == 0:
        pytest.skip("the system gave the workers no realtime scheduling, so nothing could overrun")
    assert demoted >= 1


def test_jitter_benchmark_renders_what_one_thread_renders(tmp_path: Path) -> None:
    """A short paced run of the benchmark: every period's mix equals the inline one."""
    executable = tmp_path / "pool-jitter"
    _build_c(executable, "WorkerPoolJitter.c")
    ran = subprocess.run(
        [str(executable), "200", "32", "4"],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
        env=_plain_environment(),
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    rows = [line for line in ran.stdout.splitlines() if re.match(r"(inline|pool) ", line)]
    assert rows[0].startswith("inline     workers  0")
    assert len(rows) >= 3
    assert ran.stderr == ""
