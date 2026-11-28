"""Both compilers dump byte-identical GPU IR, including uncalled entries."""

import subprocess
from pathlib import Path

import pytest

from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.unit.btrc.test_wgsl_emitter_parity import DRIVER, GpuModuleText
from tests.unit.python.test_gpu_ir import CORPUS, INVALID_INSTRUCTIONS, SOURCES, dump_source, probe_module


@pytest.mark.parametrize("filename", SOURCES)
def test_gpu_ir_parity(filename: str, semantic_btrcc: Path):
    path = CORPUS / filename
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--no-dce", "--emit-gpu-ir", str(path)],
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == dump_source(path)


def test_selfhost_verifier_rejects_invalid_instructions(reference_driver, tmp_path):
    driver = reference_driver(DRIVER, compile_flags=("-pedantic-errors",))
    records = tmp_path / "records.txt"
    modules = {f"case{n}": probe_module(body) for n, (body, _) in enumerate(INVALID_INSTRUCTIONS)}
    records.write_text(GpuModuleText.render(modules))
    result = subprocess.run([str(driver), str(records), "--verify"], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        f"case{n} invalid GPU IR: {reason}" for n, (_, reason) in enumerate(INVALID_INSTRUCTIONS)
    ]
