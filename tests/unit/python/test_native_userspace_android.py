"""Check the public mount capability and its Android-specific failure on the target."""

import shlex
from pathlib import Path
from uuid import uuid4

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_ui_shell_fixtures import transpile
from tests.unit.python.test_native_jni_android import AndroidBuildTools, android_device  # noqa: F401

ROOT = Path(__file__).resolve().parents[3]


def test_android_mount_capability(android_device, compiler, tmp_path, request, monkeypatch):  # noqa: F811
    device = android_device
    tools = AndroidBuildTools(device.sdk, device.property("ro.product.cpu.abi"))
    monkeypatch.setenv("BTRC_NATIVE_TARGET", tools.triple)
    monkeypatch.setenv("BTRC_NATIVE_SYSROOT", str(tools.sysroot))
    monkeypatch.setenv("ANDROID_NDK_HOME", str(tools.ndk))
    source = ROOT / "tests/native/userspace/MobileMount.btrc"
    generated, plan, executable = tmp_path / "mount.c", tmp_path / "mount.json", tmp_path / "mount"
    result = transpile(source, generated, plan, "python" if compiler == "python" else "selfhost", request, tools.label)
    assert result.returncode == 0, result.stderr
    NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable)
    remote = f"/data/local/tmp/btrc-mount-{uuid4().hex}"
    try:
        device.adb("push", str(executable), remote)
        device.shell(shlex.join(["chmod", "0700", remote]))
        ran = device.shell(remote)
        assert ran.stdout.strip() == "PASS mobile filesystem capability"
    finally:
        device.shell(shlex.join(["rm", "-f", remote]))
