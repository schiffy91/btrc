"""Runtime coverage for collection allocation and capacity guards."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TRANSPILE_TIMEOUT


@pytest.mark.parametrize(
    ("stdlib_module", "init", "c_setup", "c_cleanup", "operation", "diagnostic"),
    [
        (
            "Core.Collections.Vector",
            "Vector<int> value = [];",
            "value->cap = 1073741824; value->len = value->cap;",
            "value->cap = 0; value->len = 0;",
            "value.push(1);",
            "Vector capacity overflow",
        ),
        (
            "Core.Collections.List",
            "List<int> value = new List<int>();",
            "value->len = 2147483647;",
            "value->len = 0;",
            "value.push(1);",
            "List length overflow",
        ),
        (
            "Core.Collections.Array",
            "",
            "",
            "",
            "Array<int> value = new Array<int>(-1);",
            "Array size must be non-negative",
        ),
        (
            "Core.Collections.Map",
            "Map<int, int> value = {};",
            "value->cap = 1073741824; value->len = 805306368;",
            "value->cap = 16; value->len = 0;",
            "value.put(1, 1);",
            "Map capacity overflow",
        ),
        (
            "Core.Collections.Set",
            "Set<int> value = {};",
            "value->cap = 1073741824; value->len = 805306368;",
            "value->cap = 16; value->len = 0;",
            "value.add(1);",
            "Set capacity overflow",
        ),
    ],
)
def test_collection_growth_fails_before_integer_overflow(
    tmp_path,
    stdlib_module,
    init,
    c_setup,
    c_cleanup,
    operation,
    diagnostic,
):
    source = tmp_path / "guard.btrc"
    c_source = tmp_path / "guard.c"
    executable = tmp_path / "guard"
    marker = "int _guard_marker = 123456789;" if c_setup else ""
    cleanup_marker = "int _guard_cleanup = 987654321;" if c_cleanup else ""
    if c_cleanup:
        body = f"try {{\n        {operation}\n    }} catch (string _err) {{\n        {cleanup_marker}\n        throw _err;\n    }}"
    else:
        body = operation
    source.write_text(
        f"import Library.{stdlib_module};\n\nint main() {{\n    {init}\n    {marker}\n    {body}\n    return 0;\n}}\n"
    )

    transpile = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "-o",
            str(c_source),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert transpile.returncode == 0, transpile.stderr
    if c_setup or c_cleanup:
        c_text = c_source.read_text(encoding="utf-8")
        if c_setup:
            assert marker in c_text
            c_text = c_text.replace(marker, c_setup, 1)
        if c_cleanup:
            assert cleanup_marker in c_text
            c_text = c_text.replace(cleanup_marker, c_cleanup, 1)
        c_source.write_text(c_text, encoding="utf-8")

    compile_result = subprocess.run(
        [
            "cc",
            "-std=c11",
            "-pedantic-errors",
            str(c_source),
            "-o",
            str(executable),
            "-lm",
            "-lpthread",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert compile_result.returncode == 0, compile_result.stderr

    run = subprocess.run([str(executable)], check=False, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert run.returncode == 1
    assert diagnostic in run.stderr
