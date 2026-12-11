"""ShimPainter's shaders compile to SPIR-V that ``spirv-val`` accepts for Vulkan.

The painter composites every window of the Shim provider on Linux, Windows
and Android, where the GPU backend is Vulkan, so its vertex and pixel stages
must be valid Vulkan SPIR-V: the pixel stage with its color space conversion
included. tests/fixtures/gpu/ShimPainterShaders.btrc reaches the two entries;
their module is private to the UI package, so the fixture compiles against
the GUI provider data root. Nothing here needs a GPU.
"""

import struct
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.gui import GUIProviderRoot
from tests.harness.toolchains import TOOL_TIMEOUT, TRANSPILE_TIMEOUT
from tests.unit.python.test_gpu_spirv_validation import NO_SPIRV_VAL, SPIRV_VAL, payloads

REPO = Path(__file__).resolve().parents[3]
FIXTURE = REPO / "tests/fixtures/gpu/ShimPainterShaders.btrc"
ENTRIES = ("shimPainterVertex", "shimPainterPixel")


@pytest.mark.skipif(SPIRV_VAL is None, reason=NO_SPIRV_VAL)
def test_shim_painter_shaders_are_valid_vulkan_spirv(tmp_path_factory, tmp_path):
    data_root = GUIProviderRoot.create(tmp_path_factory.mktemp("spirv-gui-provider") / "data")
    output = tmp_path / "ShimPainterShaders.c"
    arguments = ["--strict-imports", "--gpu-target", "spirv", str(FIXTURE), "-o", str(output)]
    compiled = subprocess.run(
        [sys.executable, "-m", "tests.harness.gui", "provider", str(data_root), *arguments],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    modules = payloads(output.read_text(encoding="utf-8"))
    for entry in ENTRIES:
        named = [name for name in modules if name.removesuffix("__gpu").endswith(entry)]
        assert len(named) == 1, f"SPIR-V payloads {sorted(modules)} lack {entry}"
        words = modules[named[0]]
        path = tmp_path / f"{entry}.spv"
        path.write_bytes(struct.pack(f"<{len(words)}I", *words))
        validated = subprocess.run(
            [SPIRV_VAL, "--target-env", "vulkan1.2", str(path)],
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
            check=False,
        )
        assert validated.returncode == 0, f"spirv-val rejected {entry}:\n{validated.stdout}{validated.stderr}"
