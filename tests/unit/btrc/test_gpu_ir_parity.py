"""Both compilers dump byte-identical GPU IR, including uncalled entries."""

import subprocess
from pathlib import Path

import pytest

from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.unit.python.test_gpu_ir import CORPUS, SOURCES, dump_source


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
