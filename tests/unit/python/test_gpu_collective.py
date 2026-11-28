"""Library.GPU.Collective's native side over NCCL (docs/design/gpu-native.md 6.3, 9.5).

`tests/native/gpu/cuda/collective_sum.c` drives the binding that
`Collective.btrc` calls. Against the stand-in libraries it checks the
backend's half on any machine: without NCCL no collective is created, and
with two stand-in devices `allReduceSum` sums and `broadcast` copies. On a
real machine the two-device case needs libnccl and two NVIDIA GPUs.
`tests/corpus/ml/CollectiveSingleBackend.btrc` checks that `Collective.open`
returns null for a device of another backend.

On a machine with two NVIDIA GPUs: `nix develop --command python3 -m pytest
-c src/compiler/python/pyproject.toml --rootdir=. tests/unit/python/test_gpu_collective.py`.
"""

from __future__ import annotations

import ctypes.util
from pathlib import Path

import pytest

from tests.unit.python.gpu_cuda_fixtures import (
    COLLECTIVE_REASON,
    SKIPPED,
    StandInLibraries,
    build_native_test,
    run_native_test,
)

COMPILER = "cc"


@pytest.fixture(scope="module")
def collective_program(tmp_path_factory) -> Path:
    return build_native_test(COMPILER, "collective_sum", tmp_path_factory.mktemp("collective"), collective=True)


def test_no_collective_without_nccl(tmp_path, collective_program):
    stand_in = StandInLibraries(tmp_path / "libraries", COMPILER, nccl=False)
    ran = run_native_test(collective_program, "probe", environment=stand_in.environment(), directory=stand_in.directory)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    # A machine with a system libnccl finds it even without the stand-in's.
    expected = "available" if ctypes.util.find_library("nccl") else "unavailable"
    assert f"collective: {expected}" in ran.stdout


def test_two_stand_in_devices_sum_and_broadcast(tmp_path, collective_program):
    stand_in = StandInLibraries(tmp_path / "libraries", COMPILER)
    ran = run_native_test(
        collective_program, environment=stand_in.environment(FAKE_CUDA_DEVICES="2"), directory=stand_in.directory
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS" in ran.stdout


def test_two_devices_sum_and_broadcast(collective_program):
    ran = run_native_test(collective_program)
    if ran.returncode == SKIPPED:
        pytest.skip(COLLECTIVE_REASON)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS" in ran.stdout
