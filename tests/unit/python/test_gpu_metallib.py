"""``--gpu-metallib``: an MSL payload compiled offline by Xcode's tools is a library the Metal driver loads.

The tools ship with Xcode's Metal toolchain only, so the compile skips where
``xcrun metal`` cannot run; what the flag does without them is tested where
they are absent.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from src.compiler.python.backend.msl_emitter import MetalToolchainError, MslEmitter
from tests.unit.python.metal_native_fixtures import REQUIRES_METAL_COMPILER
from tests.unit.python.metal_native_fixtures import metal_build as metal_build
from tests.unit.python.msl_module_fixtures import MslFixtures


def metal_compiler_runs() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        probe = subprocess.run(
            ["xcrun", "-sdk", "macosx", "metal", "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except OSError, subprocess.TimeoutExpired:
        return False
    return probe.returncode == 0


def test_tool_arguments_disable_fast_math_and_name_the_language_version():
    arguments = MslEmitter.metal_arguments("3.1", "payload.metal", "payload.air")
    assert arguments == ["-std=metal3.1", "-fno-fast-math", "-c", "payload.metal", "-o", "payload.air"]
    assert MslEmitter.metallib_arguments("payload.air", "payload.metallib") == ["payload.air", "-o", "payload.metallib"]


def test_a_missing_toolchain_is_a_named_failure():
    if metal_compiler_runs():
        pytest.skip("Xcode's metal compiler is installed")
    module = MslFixtures.module("saxpy")
    with pytest.raises(MetalToolchainError, match="--gpu-metallib"):
        MslEmitter.metallib(MslEmitter.emit(module, module.entries[0]), "3.0")


def test_the_driver_loads_a_compiled_library(metal_build, tmp_path):
    if not metal_compiler_runs():
        pytest.skip(REQUIRES_METAL_COMPILER)
    module = MslFixtures.module("saxpy")
    entry = module.entries[0]
    library = MslEmitter.metallib(MslEmitter.emit(module, entry), MslEmitter.language_version(entry))
    assert library[:4] == b"MTLB"
    path = tmp_path / "saxpy.metallib"
    path.write_bytes(library)
    assert "ok metallib" in metal_build.run_case("MetalLibraryCase", str(path))
