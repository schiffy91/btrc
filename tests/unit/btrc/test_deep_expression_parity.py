"""Deeply nested expressions compile in both compilers, or fail cleanly.

Every compiler stage walks an expression recursively, so nesting depth costs
stack. ``btrcc`` once ran on the main thread's 8 MiB stack and segfaulted while
lowering a left-associative chain of about 950 terms; it now runs its pipeline
on its main thread with a 512 MiB stack reservation (``BtrccCompilerStack``). The reference compiler's budget is
its recursion limit, and past it the compiler reports a diagnostic instead of a
traceback. Each program is generated here, at depths the old stack could not
reach, and must produce the same C through both compilers. The emitted C nests
as deeply as the source, past what some host C compilers accept (macOS clang
crashes on 2,000 nested parentheses), so the C is built and run at a depth
every host compiler handles.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.harness.toolchains import selfhost_link_flags
from tests.unit.btrc.selfhost_snippet_harness import strict_build_and_run

REPO = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires the POSIX self-host driver")

DEPTH = 2000
RUN_DEPTH = 200
TOO_DEEP_DIAGNOSTIC = "error: expression or declaration nested too deeply to compile"


def _program(expression: str, prelude: str = "") -> str:
    setup = "\tLink link = new Link();\n" if "class Link" in prelude else ""
    return (
        prelude
        + "int main() {\n\tint k = 1;\n"
        + setup
        + "\tint total = "
        + expression
        + ";\n\tprint(total);\n\treturn 0;\n}\n"
    )


def _left_chain(terms: int) -> str:
    return " + ".join(["k"] * terms)


def _right_nested(terms: int) -> str:
    return "k + (" * (terms - 1) + "k" + ")" * (terms - 1)


def _reference(source: Path, output: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-stdlib",
            "--no-cache",
            "-o",
            str(output),
        ],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "reference-cache")},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def _selfhost(btrcc: Path, source: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(btrcc), "--no-stdlib", str(source)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def _nested_calls(terms: int) -> str:
    return "identity(" * terms + "k" + ")" * terms


def _call_chain(terms: int) -> str:
    return "link" + ".next()" * terms + ".value()"


IDENTITY = "int identity(int value) { return value; }\n"
LINK = "class Link { public Link next() { return self; } public int value() { return 1; } }\n"
CHAIN_PRELUDE = LINK

# Each shape: name, source expression for a term count, prelude, value at run time.
SHAPES = [
    ("left-chain", _left_chain, "", lambda terms: terms),
    ("right-nested", _right_nested, "", lambda terms: terms),
    ("nested-calls", _nested_calls, IDENTITY, lambda terms: 1),
    ("call-chain", _call_chain, CHAIN_PRELUDE, lambda terms: 1),
]


def _compile_both(btrcc: Path, tmp_path: Path, shape: str, source_text: str) -> str:
    source = tmp_path / "Deep.btrc"
    source.write_text(source_text)
    reference_c = tmp_path / "reference.c"

    selfhost = _selfhost(btrcc, source)
    reference = _reference(source, reference_c, tmp_path)

    assert selfhost.returncode == 0, f"{shape}: btrcc exited {selfhost.returncode}: {selfhost.stderr[-2000:]}"
    assert reference.returncode == 0, f"{shape}: {reference.stderr[-2000:]}"
    assert selfhost.stdout == reference_c.read_text(), f"{shape}: the compilers' C diverged"
    return selfhost.stdout


@pytest.mark.parametrize(("shape", "expression", "prelude", "value"), SHAPES)
def test_deep_expression_compiles_identically_in_both_compilers(
    immutable_btrcc: Path, tmp_path: Path, shape: str, expression, prelude: str, value
) -> None:
    _compile_both(immutable_btrcc, tmp_path, shape, _program(expression(DEPTH), prelude))


@pytest.mark.parametrize(("shape", "expression", "prelude", "value"), SHAPES)
def test_nested_expression_runs_with_its_value(
    immutable_btrcc: Path, tmp_path: Path, shape: str, expression, prelude: str, value
) -> None:
    generated = tmp_path / "selfhost.c"
    generated.write_text(_compile_both(immutable_btrcc, tmp_path, shape, _program(expression(RUN_DEPTH), prelude)))
    strict_build_and_run(generated, tmp_path / "nested")
    run = subprocess.run([str(tmp_path / "nested")], capture_output=True, text=True, timeout=30)
    assert run.stdout == f"{value(RUN_DEPTH)}\n"


# Compiles with the reference lowerer's recursion budget cut to a few hundred
# frames above the call being lowered, so any descent proportional to the
# nesting depth raises. "recursive" lifts the depth guard and keeps the
# ordinary limit: the C it emits is what the guarded path must reproduce.
_FLAT_LOWERING_DRIVER = """
import sys
from src.compiler.python.ir.lowering.expressions import ExpressionLowerer

mode, source, output = sys.argv[1:4]
if mode == "recursive":
    ExpressionLowerer.CALL_NESTING_LIMIT = 10**9
else:
    guarded = ExpressionLowerer._lower_call_with_depth_guard

    def flat(self, node, provenance):
        frames, frame = 0, sys._getframe()
        while frame is not None:
            frames, frame = frames + 1, frame.f_back
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(frames + 400)
        try:
            return guarded(self, node, provenance)
        finally:
            sys.setrecursionlimit(limit)

    ExpressionLowerer._lower_call_with_depth_guard = flat
sys.argv = ["btrc", source, "--no-stdlib", "--no-cache", "-o", output]
from src.compiler.python.main import main

sys.exit(main())
"""


@pytest.mark.parametrize(
    ("shape", "expression", "prelude"),
    [
        ("nested-calls", _nested_calls, IDENTITY),
        ("call-chain", _call_chain, CHAIN_PRELUDE),
    ],
)
def test_reference_call_lowering_is_iterative_and_matches_the_recursive_path(
    tmp_path: Path, shape: str, expression, prelude: str
) -> None:
    source = tmp_path / "DeepCalls.btrc"
    source.write_text(_program(expression(DEPTH), prelude))
    emitted = {}
    for mode in ("recursive", "guarded"):
        output = tmp_path / f"{mode}.c"
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                _FLAT_LOWERING_DRIVER,
                mode,
                str(source),
                str(output),
            ],
            cwd=REPO,
            env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / f"{mode}-cache")},
            capture_output=True,
            text=True,
            timeout=TRANSPILE_TIMEOUT,
        )
        assert result.returncode == 0, f"{shape} {mode}: {result.stderr[-2000:]}"
        emitted[mode] = output.read_text()
    assert emitted["guarded"] == emitted["recursive"], f"{shape}: the guarded path emitted different C"


def test_reference_compiler_reports_exhausted_recursion_as_a_diagnostic(
    tmp_path: Path,
) -> None:
    source = tmp_path / "TooDeep.btrc"
    source.write_text("int identity(int value) { return value; }\n" + _program("identity(" * 20000 + "k" + ")" * 20000))

    reference = _reference(source, tmp_path / "reference.c", tmp_path)

    assert reference.returncode == 1
    assert reference.stderr.strip() == TOO_DEEP_DIAGNOSTIC
    assert "Traceback" not in reference.stderr


@pytest.fixture(scope="module")
def compiler_stack_probe(selfhost_driver, tmp_path_factory) -> Path:
    source = tmp_path_factory.mktemp("compiler-stack") / "CompilerStackProbe.btrc"
    driver = (REPO / "src/compiler/btrc/cli/Driver.btrc").as_posix()
    source.write_text(
        f'import "{driver}";\n'
        + """
import Library.System.Concurrency.HostWorkerPools;
import Library.System.Concurrency.ProcessThreads;
import Library.System.Concurrency.WorkerPools;
import Library.Core.Text.Strings;

class StackWorker implements IWorkerRequestHandler {
    public string handle(string request) { return Strings.fromInt((int)getpid()); }
}

int runCompiler() {
    if (ProcessThreads.count() != 1) { return 10; }
    var pools = HostWorkerPools();
    IWorkerPool? opened = pools.open(2, StackWorker());
    if (opened == null) { return 11; }
    IWorkerPool pool = opened;
    if (!pool.send(0, "pid") || !pool.send(1, "pid")) { pool.close(); return 12; }
    WorkerReply first = pool.awaitReply();
    WorkerReply second = pool.awaitReply();
    string owner = Strings.fromInt((int)getpid());
    bool distinct = first.kind == WorkerReplyKind.WORKER_REPLY_READY
        && second.kind == WorkerReplyKind.WORKER_REPLY_READY
        && !first.payload.equals(second.payload)
        && !first.payload.equals(owner) && !second.payload.equals(owner);
    bool closed = pool.close();
    if (!distinct || !closed) { return 13; }
    print("single-threaded compiler startup and separate workers passed");
    return 0;
}

int main() {
    if (!BtrccCompilerStack.prepare()) { return 1; }
    return runCompiler();
}
"""
    )
    return selfhost_driver(source, compile_flags=selfhost_link_flags())


def test_compiler_stack_startup_keeps_forked_workers_single_threaded(
    compiler_stack_probe: Path,
) -> None:
    result = subprocess.run([str(compiler_stack_probe)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "single-threaded compiler startup and separate workers passed\n"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux main-stack resource limit")
@pytest.mark.parametrize("hard_mib", [16, 64])
def test_compiler_stack_respects_process_hard_limit(compiler_stack_probe: Path, hard_mib: int) -> None:
    # Change only the launcher child's limits before replacing it with the
    # probe. The pytest process and host settings retain their original limits.
    launcher = (
        "import os,resource,sys; "
        "bound=int(sys.argv[2])*1024*1024; "
        "resource.setrlimit(resource.RLIMIT_STACK,(8*1024*1024,bound)); "
        "os.execv(sys.argv[1],[sys.argv[1]])"
    )
    result = subprocess.run(
        [sys.executable, "-c", launcher, str(compiler_stack_probe), str(hard_mib)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if hard_mib < 64:
        assert result.returncode == 1
        assert result.stderr == "btrcc: error: compiler requires at least 64 MiB of stack\n"
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "single-threaded compiler startup and separate workers passed\n"
