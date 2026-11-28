"""Library.System.Concurrency.Parallel keeps ownership work off its idle and per-index paths.

A pool worker waiting for work must make no ARC operation: an idle worker can
wake while the process exits, after the runtime has shut ARC down. The loop
that runs a chunk of indices must only call the worker. And a target without
a pool (Windows, Android) selects the inline provider, with no pool code.
"""

from __future__ import annotations

import re

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.c_toolchains import requires_host_c_compiler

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


def _compile(target: str | None = None) -> str:
    options = CompilerOptions(map_stdlib_positions=True, use_cache=False, target=target)
    result = Compiler().compile(SOURCE, "parallel_pool_contract.btrc", options)
    assert result.failure is None, result.failure
    assert result.analyzed is None or not result.analyzed.errors, result.analyzed.errors
    assert result.c_source is not None
    return result.c_source


def _body(generated: str, symbol: str) -> str:
    match = re.search(rf"\b{re.escape(symbol)}\([^;{{]*?\)\s*\{{(?P<body>.*?)\n\}}", generated, re.DOTALL)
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
@pytest.mark.parametrize("symbol", ["ParallelPool_workLoop", "ParallelPool_claimLocked", "ParallelPool_leave"])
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


def test_windows_runs_every_call_inline() -> None:
    generated = _compile("windows-x86_64")
    assert "return false;" in _body(generated, "ParallelPoolProvider_run")
    assert "ParallelPool_workLoop" not in generated
    assert "pthread_cond_wait" not in generated
