"""The CUDA backend's compute members (docs/design/gpu-native.md 5, 9.5).

Each program of `tests/native/gpu/cuda` drives `btrc_gpu_cuda_driver()` the way
the driver front does. They run twice:

- against the stand-in libcuda, cuBLAS and NCCL of `fake_cuda.c`, which runs
  the backend's own logic (pool, streams, fences, error names, the cuBLAS
  argument mapping) on any machine with a C compiler;
- against the machine's real libcuda, which skips without an NVIDIA GPU.

On an NVIDIA machine: `nix develop --command python3 -m pytest -c
src/compiler/python/pyproject.toml --rootdir=. tests/unit/python/test_gpu_cuda_driver.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.python.gpu_cuda_fixtures import (
    BACKEND,
    NVIDIA_REASON,
    SKIPPED,
    StandInLibraries,
    build_native_test,
    compile_strict,
    run_native_test,
)

COMPILER = "cc"

# Programs and the stand-in settings each needs. device_lost injects a fault
# and pool_trim needs a 64 MiB device; only the stand-in can do either.
STAND_IN_CASES = {
    "compute_members": {},
    "render_unsupported": {},
    "fence_timeout": {},
    "pool_reuse": {},
    "pinned_overlap": {},
    "blas_gemm": {},
    "device_lost": {},
    "pool_trim": {"FAKE_CUDA_MEMORY_MIB": "64"},
}
DEVICE_CASES = ("compute_members", "render_unsupported", "fence_timeout", "pool_reuse", "pinned_overlap", "blas_gemm")


@pytest.fixture(scope="module")
def programs(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("cuda-programs")


@pytest.fixture(scope="module")
def stand_in(tmp_path_factory) -> StandInLibraries:
    return StandInLibraries(tmp_path_factory.mktemp("cuda-stand-in"), COMPILER)


@pytest.mark.parametrize("source", ["CudaDriver.c", "CudaCollective.c"])
def test_backend_sources_are_strict_c11(tmp_path, source):
    compiled = compile_strict(COMPILER, BACKEND / source, tmp_path / "unit.o")
    assert compiled.returncode == 0, compiled.stderr


@pytest.mark.parametrize("program", sorted(STAND_IN_CASES))
def test_members_on_the_stand_in(programs, stand_in, program):
    executable = build_native_test(COMPILER, program, programs)
    ran = run_native_test(
        executable, environment=stand_in.environment(**STAND_IN_CASES[program]), directory=stand_in.directory
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS" in ran.stdout


@pytest.mark.parametrize("program", DEVICE_CASES)
def test_members_on_a_device(programs, program):
    executable = build_native_test(COMPILER, program, programs)
    ran = run_native_test(executable)
    if ran.returncode == SKIPPED:
        pytest.skip(NVIDIA_REASON)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS" in ran.stdout
