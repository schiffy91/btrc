"""Stage 6 MSL parity: the self-hosted ``GpuMslEmitter`` prints the text ``MslEmitter`` prints.

Both emitters run on the hand-built modules of
``tests/unit/python/msl_module_fixtures.py``. The self-hosted one receives
them as the records ``GpuModuleText`` writes, which the driver
``fixtures/MslEmitterDriver.btrc`` reads back into ``IRGpuModule`` values.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.unit.python.msl_module_fixtures import GpuModuleText, MslFixtures

REPO = Path(__file__).resolve().parents[3]
DRIVER = REPO / "tests/unit/btrc/fixtures/MslEmitterDriver.btrc"


@pytest.fixture(scope="module")
def selfhost_text(selfhost_driver, tmp_path_factory) -> dict[str, tuple[str, str]]:
    """`{module.entry: (language version, MSL)}` from the self-hosted emitter."""
    driver = selfhost_driver(DRIVER, compile_flags=("-pedantic-errors",))
    records = tmp_path_factory.mktemp("msl-parity") / "modules.txt"
    records.write_text(GpuModuleText.render(MslFixtures.all()), encoding="utf-8")
    result = subprocess.run([str(driver), str(records)], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    emitted: dict[str, tuple[str, str]] = {}
    key = ""
    for line in result.stdout.splitlines(keepends=True):
        if line.startswith("== "):
            _, key, version = line.split()
            emitted[key] = (version, "")
        else:
            emitted[key] = (emitted[key][0], emitted[key][1] + line)
    return emitted


def test_both_emitters_cover_the_same_entries(selfhost_text):
    assert list(selfhost_text) == MslFixtures.entries()


@pytest.mark.parametrize("key", MslFixtures.entries())
def test_selfhost_text_is_the_reference_text(selfhost_text, key):
    assert selfhost_text[key][1] == MslFixtures.emitted()[key]


@pytest.mark.parametrize("key", MslFixtures.entries())
def test_selfhost_text_is_the_committed_text(selfhost_text, key):
    assert selfhost_text[key][1] == MslFixtures.golden(key)


def test_language_versions_agree(selfhost_text):
    assert {key: version for key, (version, _) in selfhost_text.items()} == MslFixtures.language_versions()
