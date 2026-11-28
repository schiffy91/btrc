"""Library.GPU.Blas picks its kernel and both kernels are right (docs/design/gpu-native.md 9.5).

`ParityGemm.btrc` runs every case through `Blas.gemm`, which takes the vendor
GEMM where the device reports GPU_FEATURE_BLAS, and through the portable
`gemmTiled` kernel directly, so both pass the GEMM parity cases on a device
with a vendor GEMM. `blas_gemm.c` checks the CUDA backend's argument mapping
to cuBLAS. The selection itself is checked here on the stand-in libcuda:
with cuBLAS present the backend has a vendor GEMM, without it the member
fails with UNSUPPORTED, which is what sends Blas to the tiled kernel.
"""

from __future__ import annotations

import pytest

from tests.unit.python.gpu_cuda_fixtures import StandInLibraries, build_native_test, run_native_test
from tests.unit.python.ml_program_fixtures import BACKENDS, build_program, expect_passed, run_program


@pytest.fixture(scope="module")
def gemm_program(tmp_path_factory):
    return build_program("ParityGemm", tmp_path_factory.mktemp("gemm"))


@pytest.mark.parametrize("backend", sorted(BACKENDS))
def test_vendor_and_tiled_gemm_match_the_reference(gemm_program, backend):
    expect_passed(run_program(gemm_program, backend), backend)


@pytest.mark.parametrize("blas", [True, False])
def test_the_cuda_backend_reports_its_vendor_gemm(tmp_path, blas):
    stand_in = StandInLibraries(tmp_path / "libraries", "cc", blas=blas)
    executable = build_native_test("cc", "blas_gemm", tmp_path / "programs")
    ran = run_native_test(executable, environment=stand_in.environment(), directory=stand_in.directory)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ("PASS vendor GEMM" if blas else "PASS no vendor GEMM: the member refuses") in ran.stdout
