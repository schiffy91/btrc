"""Tape gradients against finite differences on every backend (docs/design/gpu-native.md 9.5).

`tests/corpus/ml/GradientOperations.btrc` checks the analytic gradient of
every Library.ML.Tape operation against a central finite difference of the
tape's own forward computation (h = 1e-3, float, relative 2e-2), then
gradient accumulation and clipping. `ReferenceGradients.btrc`, a plain corpus
program, checks the same rules in double precision with no GPU.
"""

from __future__ import annotations

import pytest

from tests.unit.python.ml_program_fixtures import BACKENDS, build_program, expect_passed, run_program


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    return build_program("GradientOperations", tmp_path_factory.mktemp("gradients"))


@pytest.mark.parametrize("backend", sorted(BACKENDS))
def test_tape_gradients_match_finite_differences(program, backend):
    expect_passed(run_program(program, backend), backend)
