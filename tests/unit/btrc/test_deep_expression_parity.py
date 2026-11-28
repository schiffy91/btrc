"""Compile deep arithmetic trees on the ordinary compiler stack.

The execution cases use a smaller tree that the host C compilers can parse.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.unit.btrc.selfhost_snippet_harness import strict_build_and_run

REPO = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires the POSIX self-host driver")

DEPTH = 2000
RUN_DEPTH = 200
TOO_DEEP_DIAGNOSTIC = "error: expression or declaration nested too deeply to compile"


def _program(expression: str) -> str:
    return "int main() {\n\tint k = 1;\n\tint total = " + expression + ";\n\tprint(total);\n\treturn 0;\n}\n"


def _left_chain(terms: int) -> str:
    return " + ".join(["k"] * terms)


def _right_nested(terms: int) -> str:
    return "k + (" * (terms - 1) + "k" + ")" * (terms - 1)


def _reference(source: Path, output: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", str(source), "--no-stdlib", "--no-cache", "-o", str(output)],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "reference-cache")},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def _selfhost(btrcc: Path, source: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(btrcc), "--no-stdlib", "--no-cache", str(source)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


SHAPES = [("left-chain", _left_chain), ("right-nested", _right_nested)]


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


@pytest.mark.parametrize(("shape", "expression"), SHAPES)
def test_deep_expression_compiles_identically_in_both_compilers(
    immutable_btrcc: Path, tmp_path: Path, shape: str, expression
) -> None:
    _compile_both(immutable_btrcc, tmp_path, shape, _program(expression(DEPTH)))


@pytest.mark.parametrize(("shape", "expression"), SHAPES)
def test_nested_expression_runs_with_its_value(immutable_btrcc: Path, tmp_path: Path, shape: str, expression) -> None:
    generated = tmp_path / "selfhost.c"
    generated.write_text(_compile_both(immutable_btrcc, tmp_path, shape, _program(expression(RUN_DEPTH))))
    strict_build_and_run(generated, tmp_path / "nested")
    run = subprocess.run([str(tmp_path / "nested")], capture_output=True, text=True, timeout=30)
    assert run.stdout == f"{RUN_DEPTH}\n"


def test_reference_compiler_reports_exhausted_recursion_as_a_diagnostic(tmp_path: Path) -> None:
    source = tmp_path / "TooDeep.btrc"
    source.write_text("int identity(int value) { return value; }\n" + _program("identity(" * 20000 + "k" + ")" * 20000))

    reference = _reference(source, tmp_path / "reference.c", tmp_path)

    assert reference.returncode == 1
    assert reference.stderr.strip() == TOO_DEEP_DIAGNOSTIC
    assert "Traceback" not in reference.stderr


@pytest.fixture(scope="module")
def compiler_stack_probe(selfhost_driver, tmp_path_factory) -> Path:
    source = tmp_path_factory.mktemp("compiler-stack") / "CompilerStackProbe.btrc"
    source.write_text(
        """
#include <unistd.h>
import Library.System.Concurrency.HostWorkerPools;
import Library.System.Concurrency.ProcessThreads;
import Library.System.Concurrency.WorkerPools;
import Library.Core.Text.Strings;

class StackWorker implements IWorkerRequestHandler {
    public string handle(string request) { return Strings.fromInt((int)getpid()); }
}

int main() {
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
        && first.payload != second.payload
        && first.payload != owner && second.payload != owner;
    bool closed = pool.close();
    if (!distinct || !closed) { return 13; }
    print("single-threaded compiler startup and separate workers passed");
    return 0;
}

"""
    )
    return selfhost_driver(source)


def test_compiler_stack_startup_keeps_forked_workers_single_threaded(compiler_stack_probe: Path) -> None:
    result = subprocess.run([str(compiler_stack_probe)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "single-threaded compiler startup and separate workers passed\n"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux main-stack resource limit")
@pytest.mark.parametrize(("shape", "expression"), SHAPES, ids=[shape for shape, _ in SHAPES])
def test_compiler_stack_respects_process_hard_limit(
    immutable_btrcc: Path, tmp_path: Path, shape: str, expression
) -> None:
    source = tmp_path / "Deep.btrc"
    source.write_text(_program(expression(DEPTH)))
    launcher = (
        "import os,resource,sys; "
        "limit=8*1024*1024; "
        "resource.setrlimit(resource.RLIMIT_STACK,(limit,limit)); "
        "os.execv(sys.argv[1],sys.argv[1:])"
    )
    result = subprocess.run(
        [sys.executable, "-c", launcher, str(immutable_btrcc), "--no-cache", "--no-stdlib", str(source)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, f"{shape}: {result.stderr[-2000:]}"
    assert "int main(" in result.stdout
