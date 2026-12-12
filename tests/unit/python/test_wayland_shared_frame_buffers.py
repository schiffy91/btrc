"""The Wayland shared frame's compositor buffer cache under AddressSanitizer.

A view keeps BUFFER_LIMIT imported wl_buffers. bufferFor() made each new one
with `used` 0 and then evicted the oldest, so from the ninth distinct frame
on it freed the buffer it was about to return and place() attached freed
memory. SharedFrameEviction.c imports 24 distinct frames into one view with
the wire stubbed out; under ASan the old cache failed with a
heap-use-after-free on the ninth.
"""

from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.native import ProviderSources
from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT
from tests.unit.python.asan_toolchain import find_asan_compiler

ROOT = Path(__file__).resolve().parents[3]
HARNESS = ROOT / "tests/native/gui/shared_frame_view/SharedFrameEviction.c"


@pytest.mark.skipif(sys.platform != "linux", reason="the Wayland provider's sources build on Linux")
def test_more_distinct_frames_than_the_cache_keeps_reuse_no_freed_buffer(tmp_path: Path):
    compiler = find_asan_compiler(tmp_path)
    linux = ROOT / "src/stdlib/UI/Native/Linux"
    plan = ProviderSources.of(f"linux-{platform.machine()}")
    executable = tmp_path / "eviction"
    build = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-g",
            "-O1",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            str(HARNESS),
            *(source for source in plan.sources if source.parent == linux),
            "-o",
            str(executable),
            "-lm",
        ],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert build.returncode == 0, build.stderr
    run = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
        env={"ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout == "imported 24 frames, kept 8\n"
