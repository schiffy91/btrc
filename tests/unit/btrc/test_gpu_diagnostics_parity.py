"""The self-hosted compiler reports GPU diagnostics at the same source token."""

import subprocess
from pathlib import Path

import pytest

from tests.harness.toolchains import TRANSPILE_TIMEOUT
from tests.unit.btrc.diagnostic_harness import REFERENCE_DIAGNOSTIC
from tests.unit.python.test_analyzer_gpu import CASES, diagnostic_case

# D31b calls `discardPixel()` inside an ordinary non-@gpu helper; ordinary
# validation rejects that in both compilers before GPU analysis runs, and btrcc
# stops at the first diagnostic while Python accumulates the later D31 error.
FIRST_DIAGNOSTIC_OVERRIDES = {
    "D31b": ("'discardPixel' is only available in GPU code", 2, 2),
}


@pytest.mark.parametrize("name", CASES)
def test_gpu_source_diagnostic_parity(name: str, semantic_btrcc: Path, tmp_path: Path):
    source, expected = diagnostic_case(name)
    expected = FIRST_DIAGNOSTIC_OVERRIDES.get(name, expected)
    path = tmp_path / "Shader.btrc"
    path.write_text(source)
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--no-stdlib", str(path)],
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode != 0
    actual = [(m[1], int(m[2]), int(m[3])) for m in REFERENCE_DIAGNOSTIC.finditer(result.stderr)]
    assert expected in actual, result.stderr
