"""Library.System.Concurrency.Parallel keeps ownership work off its idle and per-index paths.

A pool worker waiting for work must make no ARC operation: an idle worker can
wake while the process exits, after the runtime has shut ARC down. The loop
that runs a chunk of indices must only call the worker. Every target (Linux,
macOS, iOS, Android, Windows) compiles the shared pool with target-appropriate
OS threads and synchronization primitives (Win32 SRWLOCK/CONDITION_VARIABLE/
CreateThread on Windows; POSIX threads elsewhere).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.process_limits import C_COMPILE_TIMEOUT
from tests.harness.toolchains import requires_host_c_compiler

REPO = Path(__file__).resolve().parents[3]

SOURCE = """
import Library.System.Concurrency.Parallel;

class Squares implements IParallelWork {
    private int _out[64];

    public Squares() {}

    public void run(int index) { self._out[index] = index * index; }

    public int at(int index) { return self._out[index]; }
}

int main() {
    var squares = Squares();
    Parallel.forRange(64, ParallelBudget.all(), squares);
    print(f"{squares.at(9)}");
    return 0;
}
"""

FORBIDDEN = (
    "__btrc_arc_retain",
    "__btrc_arc_release",
    "__btrc_register_cleanup",
    "__btrc_register_direct_cleanup",
    "__btrc_cleanup_mark",
    "__btrc_push_try",
    "__btrc_safe_realloc",
    "__btrc_safe_calloc",
    "__btrc_string_alloc",
)


def _compile(
    target: str | None = None,
    work: Path | None = None,
    source: str = SOURCE,
    filename: str = "parallel_pool_contract.btrc",
) -> str:
    options = CompilerOptions(map_stdlib_positions=True, use_cache=False, target=target)
    if target is not None:
        from tests.unit.python.test_windows_filesystem_handles import (
            _target_environment,
        )

        assert work is not None
        with _target_environment(target, work):
            result = Compiler().compile(source, filename, options)
    else:
        result = Compiler().compile(source, filename, options)
    assert result.failure is None, result.failure
    assert result.analyzed is None or not result.analyzed.errors, result.analyzed.errors
    assert result.c_source is not None
    return result.c_source


def _body(generated: str, symbol: str) -> str:
    match = re.search(
        rf"\b{re.escape(symbol)}\([^;{{]*?\)\s*\{{(?P<body>.*?)\n\}}",
        generated,
        re.DOTALL,
    )
    assert match is not None, f"{symbol} has no definition in the generated C"
    return match.group("body")


def _block(text: str, opening: str) -> str:
    """The braced block that follows `opening`, by brace depth."""
    start = text.index(opening)
    depth = 0
    for index in range(text.index("{", start), len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    raise AssertionError(f"unbalanced block after {opening!r}")


@pytest.fixture(scope="module")
def host_c() -> str:
    return _compile()


@requires_host_c_compiler
@pytest.mark.parametrize(
    "symbol",
    ["ParallelPool_workLoop", "ParallelPool_claimLocked", "ParallelPool_leave"],
)
def test_idle_worker_path_makes_no_ownership_calls(host_c: str, symbol: str) -> None:
    body = _body(host_c, symbol)
    found = [token for token in FORBIDDEN if token in body]
    assert found == [], f"{symbol} calls {found}:\n{body}"


@requires_host_c_compiler
def test_index_loop_only_calls_the_worker(host_c: str) -> None:
    loop = _block(_body(host_c, "ParallelJob_runUnits"), "for (; (index < end)")
    assert "IParallelWork_run(work, " in loop, loop
    found = [token for token in FORBIDDEN if token in loop]
    assert found == [], f"the index loop calls {found}:\n{loop}"


@pytest.mark.parametrize(
    "target", ["windows-x86_64", "windows-aarch64", "windows-aarch64-msvc"]
)
def test_windows_uses_win32_thread_pool_without_pthreads(
    target: str, tmp_path: Path
) -> None:
    generated = _compile(target, tmp_path)
    assert "Windows/Win32Threads.h" in generated.replace("\\", "/")
    assert "ParallelPool_workLoop" in generated
    for symbol in (
        "ParallelPool_workLoop",
        "ParallelPool_claimLocked",
        "ParallelPool_leave",
    ):
        body = _body(generated, symbol)
        assert [token for token in FORBIDDEN if token in body] == [], body
    loop = _block(_body(generated, "ParallelJob_runUnits"), "for (; (index < end)")
    assert "IParallelWork_run(work, " in loop
    assert [token for token in FORBIDDEN if token in loop] == [], loop
    assert "pthread_cond_wait" not in generated
    assert "pthread_create" not in generated


@pytest.mark.parametrize("target", ["android-aarch64", "android-x86_64", "ios-aarch64"])
def test_mobile_targets_emit_shared_thread_pool(target: str, tmp_path: Path) -> None:
    generated = _compile(target, tmp_path)
    assert "NativeThreads.h" in generated.replace("\\", "/")
    assert "ParallelPool_workLoop" in generated
    for symbol in (
        "ParallelPool_workLoop",
        "ParallelPool_claimLocked",
        "ParallelPool_leave",
    ):
        body = _body(generated, symbol)
        assert [token for token in FORBIDDEN if token in body] == [], body
    loop = _block(_body(generated, "ParallelJob_runUnits"), "for (; (index < end)")
    assert "IParallelWork_run(work, " in loop
    assert [token for token in FORBIDDEN if token in loop] == [], loop


@pytest.mark.parametrize("target", ["android-aarch64", "android-x86_64"])
def test_android_host_worker_pools_and_process_threads_resolve(
    target: str, tmp_path: Path
) -> None:
    source = """
import Library.System.Concurrency.HostWorkerPools;
import Library.System.Concurrency.ProcessThreads;

class EchoHandler implements IWorkerRequestHandler {
    public EchoHandler() {}
    public string handle(string req) { return req; }
}

int main() {
    var pools = HostWorkerPools();
    var pool = pools.open(1, EchoHandler());
    int n = ProcessThreads.count();
    return pool != null && n >= -1 ? 0 : 1;
}
"""
    generated = _compile(
        target, tmp_path, source=source, filename="android_concurrency_contract.btrc"
    )
    assert "LinuxKernel/ProcessThreads.h" in generated.replace("\\", "/")
    assert "InlineWorkerPool" in generated


@pytest.mark.parametrize(
    ("target", "arch"), [("windows-x64", "x86_64"), ("windows-arm64", "aarch64")]
)
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_windows_concurrency_builds_strict_c11(
    target: str, arch: str, frontend: str, request, tmp_path: Path
) -> None:
    zig = shutil.which("zig")
    if zig is None:
        pytest.skip("requires zig to cross-compile Windows Concurrency targets")
    from tests.unit.python.test_windows_filesystem_handles import (
        transpile_reference,
        transpile_selfhost,
    )

    row_label = f"windows-{arch}"
    program = tmp_path / "WinConcurrency.btrc"
    program.write_text(
        """
import Library.System.Concurrency;
import Library.System.Concurrency.Parallel;
import Library.System.Concurrency.HostWorkerPools;
import Library.System.Concurrency.ProcessThreads;

class WinWork implements IParallelWork {
    public int values[16];
    public WinWork() {}
    public void run(int index) { self.values[index] = index * 2; }
}

class EchoHandler implements IWorkerRequestHandler {
    public EchoHandler() {}
    public string handle(string req) { return req; }
}

BackgroundJobCompletionKind winJob(BackgroundJobWork work, BackgroundJobCancellation cancel) {
    return cancel.requested() ? BACKGROUND_JOB_CANCELLED : BACKGROUND_JOB_COMPLETED;
}

int main() {
    var work = WinWork();
    Parallel.forRange(16, ParallelBudget.all(), work);
    var opened = BackgroundJobExecutor.open(2, 4);
    var executor = opened.executor;
    if (executor != null) {
        executor.submit(BackgroundJobGeneration(1ULL), BackgroundJobWork(), winJob);
        executor.awaitCompletion();
        executor.close();
    }
    var pools = HostWorkerPools();
    var pool = pools.open(1, EchoHandler());
    int threads = ProcessThreads.count();
    return Parallel.machineCores() >= 1 && pool != null && threads >= -1 ? 0 : 1;
}
""",
        encoding="utf-8",
    )
    generated_text = (
        transpile_reference(program, row_label)
        if frontend == "reference"
        else transpile_selfhost(
            request.getfixturevalue("immutable_btrcc"), program, row_label
        )
    )
    generated = tmp_path / f"win-concurrency-{frontend}-{arch}.c"
    generated.write_text(generated_text, encoding="utf-8")
    exe = tmp_path / f"win-concurrency-{frontend}-{arch}.exe"
    built = subprocess.run(
        [
            zig,
            "cc",
            "-target",
            f"{arch}-windows-gnu",
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            "-I",
            str(REPO / "src/runtime/windows-posix"),
            "-include",
            str(REPO / "src/runtime/windows-posix/btrc_win_compat.h"),
            str(generated),
            "-o",
            str(exe),
            "-lm",
        ],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    binary = exe.read_bytes()
    assert binary[:2] == b"MZ"
    for sym in (
        b"CreateThread",
        b"InitializeSRWLock",
        b"AcquireSRWLockExclusive",
        b"SleepConditionVariableSRW",
        b"GetActiveProcessorCount",
    ):
        assert sym in binary, f"{exe.name} missing Win32 symbol {sym!r}"
