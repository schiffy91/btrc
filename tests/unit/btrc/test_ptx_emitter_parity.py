"""The two PTX emitters write the same text for one module (docs/design/gpu-native.md 4.1, 9.5).

`ptx_emitter_fixtures.describe` writes each hand-built module in a line format
that `fixtures/PtxEmitterDriver.btrc` reads back into the self-hosted IR model,
so `GpuPtxEmitter` formats exactly the records `PtxEmitter` formatted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.compiler.python.backend.ptx_emitter import PtxEmitter
from tests.unit.python import ptx_emitter_fixtures as fixtures

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def ptx_driver(selfhost_driver) -> Path:
    return selfhost_driver(
        REPO / "tests/unit/btrc/fixtures/PtxEmitterDriver.btrc",
        compile_flags=("-pedantic-errors", "-Wall", "-Wextra", "-Werror"),
    )


@pytest.mark.parametrize("name", sorted(fixtures.all_modules()))
def test_selfhost_ptx_is_identical(ptx_driver, tmp_path, name):
    module = fixtures.all_modules()[name]
    description = tmp_path / f"{name}.module"
    description.write_text(fixtures.describe(module), encoding="utf-8")
    result = subprocess.run(
        [str(ptx_driver), str(description), "0"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == PtxEmitter.emit(module, module.entries[0])
