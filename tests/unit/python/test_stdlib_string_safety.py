"""Strict runtime coverage for null-safe stdlib string composition."""

from __future__ import annotations

import functools
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.toolchains import HOST_C_COMPILERS, requires_host_c_compiler

STRING_SOURCE = r"""
import Library.System.Terminal.Console;
import Library.Core.Text.Strings;
import Library.Core.Collections.Vector;
#include <assert.h>
#include <string.h>

int main() {
    string? missing = null;
    Vector<string> values = ["a"];
    values.push(missing);
    values.push("c");
    string joined = values.join(null);
    assert(strcmp(joined, "ac") == 0);

    Vector<string> nulls = [];
    nulls.push(missing);
    nulls.push(missing);
    string separated = nulls.join(",");
    assert(strcmp(separated, ",") == 0);

    assert(Strings.checkedLength(missing) == 0);
    string repeated = "ignored".repeat(0);
    assert(strcmp(repeated, "") == 0);
    Console.log(missing);
    return 0;
}
"""


@functools.lru_cache(maxsize=1)
def _emit_string_runtime() -> str:
    result = Compiler().compile(
        STRING_SOURCE,
        __file__,
        CompilerOptions(use_cache=False, warn_nullable=True),
    )
    assert result.successful and result.c_source is not None, result.failure or result.diagnostics
    return result.c_source


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_nullable_vector_join_and_console_are_strict_c11(
    tmp_path: Path,
    c_compiler: str,
):
    c_path = tmp_path / "stdlib_string_safety.c"
    binary = tmp_path / "stdlib_string_safety"
    c_path.write_text(_emit_string_runtime())
    compiled = subprocess.run(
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
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert compiled.returncode == 0, compiled.stderr
    result = subprocess.run(
        [str(binary)],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "\n"
