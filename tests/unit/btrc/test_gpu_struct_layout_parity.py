"""Validate the self-hosted compiler's GPU struct layouts with strict C11."""

import subprocess

import pytest

from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.unit.python.test_gpu_struct_layout import SOURCE, check_layout


@requires_host_c_compiler
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
def test_struct_layout(compiler, tmp_path, semantic_btrcc):
    program = tmp_path / "Layout.btrc"
    program.write_text(SOURCE)
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--no-dce", "--gpu-target", "msl", str(program)],
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    check_layout(result.stdout, compiler, tmp_path)
