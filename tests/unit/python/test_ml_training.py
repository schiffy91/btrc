"""Training, LoRA and inference on every backend, each within a minute (docs/design/gpu-native.md 9.5).

`MiniTransformerTraining.btrc` drives a two-layer transformer's loss on a
fixed synthetic task below a fixed threshold, `LoraFineTune.btrc` trains an
adapter on a frozen base, and `AutoregressiveInference.btrc` decodes a
memorized sequence. The same programs run in the corpus on the default
device; here each runs once per backend, and on Metal within 60 seconds.
"""

from __future__ import annotations

import time

import pytest

from tests.unit.python.ml_program_fixtures import BACKENDS, build_program, expect_passed, run_program

PROGRAMS = ("MiniTransformerTraining", "LoraFineTune", "AutoregressiveInference")
METAL_SECONDS = 60.0


@pytest.fixture(scope="module")
def binaries() -> dict[str, object]:
    """Each program is built once, by the first case that needs it."""

    return {}


@pytest.mark.parametrize("backend", sorted(BACKENDS))
@pytest.mark.parametrize("program", PROGRAMS)
def test_training_reaches_its_threshold(binaries, tmp_path_factory, program, backend):
    if program not in binaries:
        binaries[program] = build_program(program, tmp_path_factory.mktemp(program))
    started = time.monotonic()
    ran = run_program(binaries[program], backend)
    elapsed = time.monotonic() - started
    expect_passed(ran, backend)
    if backend == "metal":
        assert elapsed < METAL_SECONDS, f"{program} took {elapsed:.1f} s on Metal"
