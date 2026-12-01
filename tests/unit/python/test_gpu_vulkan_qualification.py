"""The hosted Vulkan lane accepts only measured driver results from lavapipe."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.harness import gpu
from tests.harness.gpu import DRIVER_SUITE, KernelRunner, VulkanRuntime, check_report


def test_lavapipe_evidence_requires_every_driver_result_on_the_named_adapter(tmp_path: Path) -> None:
    collection = tmp_path / "collected.txt"
    collection.write_text(f"{DRIVER_SUITE}::test_driver_case[storage]\n{DRIVER_SUITE}::test_render_case[direct]\n")
    junit = tmp_path / "junit.xml"
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite")
    properties = ET.SubElement(suite, "properties")
    device = ET.SubElement(properties, "property", name="vulkan.device", value="llvmpipe (LLVM)")
    ET.SubElement(properties, "property", name="vulkan.icd", value="lvp.json")
    classname = DRIVER_SUITE.removesuffix(".py").replace("/", ".")
    ET.SubElement(suite, "testcase", classname=classname, name="test_driver_case[storage]")
    draw = ET.SubElement(suite, "testcase", classname=classname, name="test_render_case[direct]")
    optional = ET.SubElement(suite, "testcase", classname="metal_parity", name="test_other_device")
    ET.SubElement(optional, "skipped")

    def verify() -> int:
        ET.ElementTree(root).write(junit)
        return check_report(collection, junit, "lvp.json")

    assert verify() == 2
    device.set("value", "hardware GPU")
    with pytest.raises(ValueError, match="adapter"):
        verify()
    device.set("value", "llvmpipe (LLVM)")
    for outcome in ("skipped", "failure", "error"):
        detail = ET.SubElement(draw, outcome)
        with pytest.raises(ValueError, match=outcome):
            verify()
        draw.remove(detail)
    draw.set("name", "test_driver_case[storage]")
    with pytest.raises(ValueError, match="differ"):
        verify()
    suite.remove(draw)
    with pytest.raises(ValueError, match="differ"):
        verify()


def test_darwin_vulkan_runtime_and_kernel_runner_disable_moltenvk_fast_math(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gpu.platform, "system", lambda: "Darwin")
    monkeypatch.delenv("MVK_CONFIG_FAST_MATH_ENABLED", raising=False)
    assert VulkanRuntime.discover().environment["MVK_CONFIG_FAST_MATH_ENABLED"] == "0"

    seen: dict[str, dict[str, str]] = {}

    def fake_run(command, **kwargs):
        seen[command[1]] = kwargs["env"]
        return SimpleNamespace(returncode=0, stdout="DONE\n", stderr="")

    monkeypatch.setattr(gpu.subprocess, "run", fake_run)
    runner = KernelRunner(tmp_path / "KernelRunner")
    assert runner.run("vulkan", {"PATH": "/usr/bin"}) == {}
    assert seen["vulkan"]["MVK_CONFIG_FAST_MATH_ENABLED"] == "0"
    assert runner.run("metal", {"PATH": "/usr/bin"}) == {}
    assert "MVK_CONFIG_FAST_MATH_ENABLED" not in seen["metal"]
