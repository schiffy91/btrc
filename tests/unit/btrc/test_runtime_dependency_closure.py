"""Self-hosted runtime-helper reachability follows C tokens, not prose."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.unit.btrc.selfhost_snippet_harness import compile_source

# The ordinary retain helper documents the recoverable retain in a C comment.
# Publishing a reference to a global outside a destructor needs only the ordinary retain.
RETAIN_SOURCE = """
class Item {
    public int value;
}

Item? saved = null;

int main() {
    Item original = new Item();
    saved = original;
    original.value = 7;
    if (saved == null || saved.value != 7) { return 1; }
    saved = null;
    print("PASS");
    return 0;
}
"""


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS)
def test_helper_comment_does_not_materialize_an_unused_runtime_function(
    semantic_btrcc: Path,
    tmp_path: Path,
    c_compiler: str,
) -> None:
    """Comments cannot create reachability or Clang-O0 unused functions."""

    result, generated = compile_source(semantic_btrcc, tmp_path, RETAIN_SOURCE)
    assert result.returncode == 0, result.stderr
    emitted = generated.read_text()
    assert "static inline int __btrc_arc_retain_checked(" in emitted
    assert "__btrc_arc_try_retain raises." in emitted
    assert "static inline int __btrc_arc_try_retain(" not in emitted

    binary = tmp_path / "program"
    compiled = subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O0",
            str(generated),
            "-o",
            str(binary),
            "-lm",
            "-lpthread",
        ],
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert compiled.returncode == 0, compiled.stderr

    run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "PASS" in run.stdout
