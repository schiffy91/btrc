"""GPUStagingPool unit tests: fake-driver backpressure/zero-alloc and real-GPU readback."""

from __future__ import annotations

import sys

import pytest

from tests.unit.python.gpu_library_fixtures import FRONTENDS, GpuLibraryProgram


@pytest.mark.skipif(sys.platform == "win32", reason="the fake GPU driver waits on POSIX threads")
@pytest.mark.parametrize("frontend", FRONTENDS)
def test_staging_pool_backpressure_and_deferred_retirement(frontend: str, tmp_path, request) -> None:
    output = GpuLibraryProgram.create("StagingPool", tmp_path, fake=True).run(frontend, request)
    assert output.splitlines() == [
        "capacity: 2048",
        "staged ok: true",
        "backpressured: true",
        "zero extra staging creates: true",
        "fence waits: 0",
        "retired still open while pending: true",
        "reclaim while pending: 0",
        "reclaimed after signal: 2",
        "inFlight after reclaim: 0",
        "retired closed after reclaim: true",
        "reused cleanly: true",
        "PASS: staging pool fake",
    ]


@pytest.mark.parametrize("frontend", FRONTENDS)
def test_staging_pool_real_gpu_buffer_and_texture_roundtrip(frontend: str, tmp_path, request) -> None:
    output = GpuLibraryProgram.create("RealStagingPool", tmp_path, fake=False).run(frontend, request)
    assert output.splitlines() == ["PASS: staging pool real"]
