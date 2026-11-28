"""The self-hosted compiler emits the same GPU argument packs as the reference compiler."""

import subprocess
from pathlib import Path

import pytest

from tests.harness.c_toolchains import configured_c_compiler
from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.unit.python.test_gpu_typed_calls import (
    OUTPUT,
    ROOT,
    SOURCES,
    binding_lines,
    reference_c,
    run_c,
)


@pytest.mark.parametrize("name", OUTPUT)
def test_emit_and_run_typed_calls(
    name: str, semantic_btrcc: Path, tmp_path: Path
) -> None:
    source = SOURCES / f"{name}.btrc"
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--gpu-target", "wgsl", str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    reference = reference_c(name)
    assert binding_lines(result.stdout) == binding_lines(reference)
    assert run_c(result.stdout, configured_c_compiler(), tmp_path) == OUTPUT[name]
