"""Strict runtime coverage for typed hashing in the real Map/Set stdlib."""

from __future__ import annotations

import functools
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.ir.lowering.lowerer import IRLowerer
from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT

COLLECTION_SOURCE = r"""
import Library.Core.Collections.Map;
import Library.Core.Collections.Set;
import Library.Core.Collections.Vector;
#include <assert.h>
int main() {
    Vector<int> indexed = [1, 2];
    assert(indexed[0] == 1);
    indexed[1] = 5;
    indexed[0] += 4;
    assert(indexed[0] == 5 && indexed[1] == 5);
    int old = indexed[0]++;
    int current = ++indexed[0];
    assert(old == 5 && current == 7 && indexed[0] == 7);

    Map<float, int> values = {};
    values.put(1.5, 15);
    values.put(-0.0, 7);
    assert(values.get(1.5) == 15);
    assert(values.get(0.0) == 7);

    Set<double> numbers = {};
    numbers.add(-0.0);
    numbers.add(0.0);
    numbers.add(INFINITY);
    assert(numbers.length == 2);
    assert(numbers.contains(0.0));
    assert(numbers.contains(INFINITY));

    Map<string, int> high_hash = {};
    high_hash.put("zzzzzzzz", 9);
    assert(high_hash.get("zzzzzzzz") == 9);
    assert(high_hash.has("zzzzzzzz"));
    indexed.free();
    values.free();
    numbers.free();
    high_hash.free();
    return 0;
}
"""


@functools.lru_cache(maxsize=1)
def _emit_collection_runtime() -> str:
    compiler = Compiler()
    analyzed = compiler.compile_frontend(
        COLLECTION_SOURCE,
        __file__,
        filename="<typed-collections>",
    ).analyzed
    assert not analyzed.errors
    module = compiler.pipeline.optimize(IRLowerer(analyzed).lower(), CompilerOptions())
    return compiler.pipeline.emit(module)


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_float_collections_and_high_unsigned_hash_are_strict_c11(
    tmp_path: Path,
    c_compiler: str,
):
    c_path = tmp_path / "typed_collections.c"
    binary = tmp_path / "typed_collections"
    c_path.write_text(_emit_collection_runtime())
    subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            str(c_path),
            "-lm",
            "-lpthread",
            "-o",
            str(binary),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    subprocess.run([str(binary)], check=True, timeout=10)
