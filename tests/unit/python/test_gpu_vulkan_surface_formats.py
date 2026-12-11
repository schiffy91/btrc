"""The Vulkan backend's swapchain format and color space choice (docs/design/gpu-native.md, 5.7).

``tests/native/gpu/vulkan/SurfaceFormats.c`` runs ``bvk_surface_pick`` and
``bvk_surface_spaces`` of ``src/stdlib/GPU/Vulkan/VulkanSurfaceFormat.h``, the
functions ``surface_configure`` and ``surface_capabilities`` call, over
surface format lists written in the probe: an sRGB desktop, an HDR desktop,
an Android wide-gamut device, and lists in an unusual order. The choice is a
function of the list, so this needs no Vulkan loader, device or window
system and runs on every host with a C compiler.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.harness.gpu import DRIVER, DRIVER_HEADER_DIRECTORY, PROBE_TIMEOUT, PROBES, STRICT_C11
from tests.harness.toolchains import C_COMPILE_TIMEOUT, configured_c_compiler


def test_swapchain_color_space_selection(tmp_path: Path) -> None:
    binary = tmp_path / "SurfaceFormats"
    built = subprocess.run(
        [
            *configured_c_compiler(),
            *STRICT_C11,
            f"-I{DRIVER.parent}",
            f"-I{DRIVER_HEADER_DIRECTORY}",
            str(PROBES / "SurfaceFormats.c"),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=PROBE_TIMEOUT, check=False)
    assert ran.returncode == 0 and ran.stdout.rstrip() == "PASS", ran.stdout + ran.stderr
