"""The Vulkan backend's BtrcGpuDriver members on a real device (docs/design/gpu-native.md, 9.4).

``tests/native/gpu/vulkan/DriverProbe.c`` drives the table of
``src/stdlib/GPU/Vulkan/VulkanDriver.c`` directly, with SPIR-V the Python
emitter makes from hand-built modules, and checks every result in C. Each
case runs in its own process with the Khronos validation layer on, and the
layer must stay silent; a deliberate misuse shows that it reports.

The device is whatever the loader finds: MoltenVK on a Mac in the dev shell,
the system's driver or lavapipe on Linux. Without a loader and device every
test skips with the reason of section 9.7.
"""

from __future__ import annotations

import os
import platform
import re
from pathlib import Path

import pytest

from tests.harness.gpu import NO_VULKAN, PROBES, ProbeResult, ShaderHeader, VulkanProbe, VulkanRuntime
from tests.harness.skips import HOSTED_RUNNERS
from tests.unit.python.gpu_spirv_fixtures import fixtures
from tests.unit.python.gpu_vulkan_kernels import kernels

# The entries DriverProbe.c names.
SHADERS = (
    "scaleValues",
    "invert",
    "rotate",
    "histogram",
    "mixTypes",
    "classify",
    "spin",
    "sampleCombined",
    "sampleSeparate",
    "placeQuad",
    "tintQuad",
    "markQuad",
    "indirectStamp",
    "indirectRead",
    "indirectSeed",
)
CASES = (
    "limits",
    "storage",
    "wrap_host",
    "barriers",
    "indirect_barriers",
    "ring",
    "layouts",
    "fence",
    "control_flow",
    "shared_memory",
    "atomics",
    "storage_types",
    "sampling",
    "msaa",
    "lifetime",
    "errors",
)
RENDER_FORMS = ("direct", "indexed", "indirect", "indirect-indexed")
# The attachments a configured GPU view renders with: 4x color and depth, or
# 4x color, depth and stencil, resolved into one sample per pixel.
VIEW_ATTACHMENTS = ("depth", "depth-stencil")
VALIDATION_PREFIX = "btrc-vulkan-validation:"
# Metal's own verdict that the GPU hung a command buffer, as MoltenVK relays it.
METAL_GPU_HANG = re.compile(r"Caused GPU Hang Error \(\w+:kIOGPUCommandBufferCallbackErrorHang\)")
UNAVAILABLE = 3
FEATURE_UNIFIED_MEMORY = 1 << 8


def _header() -> ShaderHeader:
    header = ShaderHeader()
    for fixture in [*fixtures(), *kernels()]:
        for entry in fixture.module.entries:
            if entry.name in SHADERS:
                header.add(fixture.module, entry)
    return header


@pytest.fixture(scope="module")
def runtime() -> VulkanRuntime:
    return VulkanRuntime.discover()


@pytest.fixture(scope="module")
def probe(tmp_path_factory: pytest.TempPathFactory) -> VulkanProbe:
    directory: Path = tmp_path_factory.mktemp("vulkan-probe")
    return VulkanProbe.build(PROBES / "DriverProbe.c", _header(), directory)


@pytest.fixture(scope="module")
def device(probe: VulkanProbe, runtime: VulkanRuntime, record_testsuite_property) -> dict[str, str]:
    """The opened device's BtrcGpuDeviceInfo, or a skip without one."""
    result = probe.run("available", runtime.environment)
    if result.returncode == UNAVAILABLE:
        pytest.skip(NO_VULKAN)
    assert result.returncode == 0 and "PASS available" in result.stdout, result.stdout + result.stderr
    info = dict(line.split("=", 1) for line in result.lines("INFO "))
    record_testsuite_property("vulkan.device", info["name"])
    record_testsuite_property("vulkan.icd", runtime.environment.get("VK_DRIVER_FILES", ""))
    return info


@pytest.fixture(scope="module")
def validated(runtime: VulkanRuntime, device: dict[str, str]) -> dict[str, str]:
    environment = runtime.validated()
    assert environment is not None, "BTRC_VULKAN_LAYERS names no Khronos validation layer; the dev shell provides one"
    return environment


def _passes(probe: VulkanProbe, environment: dict[str, str], case: str, *arguments: str) -> list[str]:
    return _passed(probe.run(case, environment, *arguments), case)


def _passed(result: ProbeResult, case: str) -> list[str]:
    reports = [line for line in result.stderr.splitlines() if line.startswith(VALIDATION_PREFIX)]
    assert result.returncode == 0 and f"PASS {case}" in result.stdout, result.stdout + result.stderr
    assert not reports, "the validation layer reported:\n" + "\n".join(reports[:20])
    return result.lines("INFO ")


def test_the_device_reports_its_limits(device: dict[str, str]) -> None:
    assert device["name"]
    assert int(device["maxTextureDimension2D"]) >= 4096
    assert int(device["maxBufferBindingSize"]) > 0
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        # Apple silicon offers 16384, and device_open must ask for it.
        assert int(device["maxTextureDimension2D"]) >= 16384


@pytest.mark.parametrize("case", CASES)
def test_driver_case(probe: VulkanProbe, validated: dict[str, str], case: str) -> None:
    _passes(probe, validated, case)


@pytest.mark.parametrize("form", RENDER_FORMS)
def test_render_case(probe: VulkanProbe, validated: dict[str, str], form: str) -> None:
    result = probe.run("render", validated, form)
    if os.environ.get("BTRC_TEST_RUNNER") in HOSTED_RUNNERS and result.returncode != 0:
        # GitHub's hosted macOS images expose a paravirtualized GPU, which
        # Metal reports hung on the indexed draws (runs 48279206913 and
        # 48734725166); every host with a real GPU runs these and must pass.
        hang = METAL_GPU_HANG.search(result.stderr)
        if hang is not None:
            pytest.skip(f"this hosted runner's GPU hung the render command buffer (Metal: {hang.group(0)})")
    _passed(result, "render")


@pytest.mark.parametrize("form", VIEW_ATTACHMENTS)
def test_depth_tested_multisampled_case(probe: VulkanProbe, validated: dict[str, str], form: str) -> None:
    """Occlusion order and per-sample edge coverage of a depth-tested 4x
    render, read back from the resolve target."""
    (edge,) = (line for line in _passes(probe, validated, "depth_msaa", form) if line.startswith("edge="))
    red, green, blue = (int(channel) for channel in edge.removeprefix("edge=").split(","))
    assert green == 0 and 32 <= red <= 223 and abs(red + blue - 255) <= 2, edge


def test_shared_buffers_through_a_host_mirror(probe: VulkanProbe, validated: dict[str, str]) -> None:
    """BTRC_GPU_VULKAN_MIRROR_SHARED=1 gives SHARED buffers the discrete-GPU
    form on any device: dirty ranges go up before a batch and written
    buffers come back after it."""
    mirrored = {**validated, "BTRC_GPU_VULKAN_MIRROR_SHARED": "1"}
    assert "unified=0" in _passes(probe, mirrored, "storage")
    _passes(probe, mirrored, "indirect_barriers")


def test_vulkan_1_1_fence_fallback(probe: VulkanProbe, validated: dict[str, str]) -> None:
    """BTRC_GPU_VULKAN_FORCE_V11=1 exercises the Vulkan 1.1 loader and per-batch
    VkFence synchronization path used on Android API 29."""
    v11 = {**validated, "BTRC_GPU_VULKAN_FORCE_V11": "1"}
    for case in ("limits", "fence", "barriers", "ring", "lifetime"):
        _passes(probe, v11, case)
    _passes(probe, v11, "render", "direct")


def test_unified_memory_matches_the_device(
    probe: VulkanProbe, validated: dict[str, str], device: dict[str, str]
) -> None:
    unified = (int(device["features"]) & FEATURE_UNIFIED_MEMORY) != 0
    assert f"unified={int(unified)}" in _passes(probe, validated, "storage")


def test_the_validation_layer_reports_a_misuse(probe: VulkanProbe, validated: dict[str, str]) -> None:
    result = probe.run("validation_control", validated)
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(line.startswith(VALIDATION_PREFIX) for line in result.stderr.splitlines()), result.stderr
