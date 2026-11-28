"""The Metal driver's vendor GEMM (``blas_gemm`` over MetalPerformanceShaders) against a CPU ``double`` reference.

The cases live in ``tests/native/gpu/metal/MetalBlasCases.m``, which states the
tolerance: section 9.5's relative ``1e-5`` with an absolute floor of ``1e-6``,
measured against the magnitude of the summed terms.
"""

from __future__ import annotations

import pytest

from tests.unit.python.metal_native_fixtures import metal_build as metal_build

BLAS_CASES = (
    "gemm_float",
    "gemm_strides_and_scaling",
    "gemm_transposed",
    "gemm_batched",
    "gemm_large",
    "gemm_unsupported",
)


def test_case_list_matches_the_program(metal_build):
    assert tuple(metal_build.cases("MetalBlasCases")) == BLAS_CASES


@pytest.mark.parametrize("case", BLAS_CASES)
def test_blas_case(metal_build, case):
    assert f"ok {case}" in metal_build.run_case("MetalBlasCases", case)
