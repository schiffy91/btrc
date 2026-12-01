"""Build the extension and exercise FSKit mounts on a Mac with the signed extension enabled."""

import os
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.process_limits import TOOL_TIMEOUT
from tests.unit.python.native_ui_shell_fixtures import apple_environment, transpile

ROOT = Path(__file__).resolve().parents[3]
EXTENSION = ROOT / "src/stdlib/System/FUSE/MacOS/Extension"
FIXTURE = ROOT / "tests/native/userspace/DesktopMount.btrc"
pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="FSKit requires macOS")


def test_build_fskit_extension(tmp_path):
    env = apple_environment()
    sdk_version = subprocess.check_output(
        ["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-version"], env=env, timeout=TOOL_TIMEOUT
    )
    if int(sdk_version.split(b".")[0]) < 27:
        pytest.skip("the FSKit extension requires the macOS 27 SDK")
    bundle = tmp_path / "BtrcFSKit.appex"
    subprocess.run([EXTENSION / "build.sh", bundle], env=env, check=True, timeout=180)
    binary = bundle / "Contents/MacOS/BtrcFSKit"
    subprocess.run(["/usr/bin/lipo", binary, "-verify_arch", "arm64", "x86_64"], check=True, timeout=TOOL_TIMEOUT)
    subprocess.run(["/usr/bin/plutil", "-lint", bundle / "Contents/Info.plist"], check=True, timeout=TOOL_TIMEOUT)


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_fskit_mount(frontend, request, tmp_path):
    target = "macos-aarch64" if platform.machine() == "arm64" else "macos-x86_64"
    generated, plan, exe = tmp_path / "mount.c", tmp_path / "plan.json", tmp_path / "mount"
    built = transpile(FIXTURE, generated, plan, frontend, request, target)
    assert built.returncode == 0, built.stderr
    NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=exe)
    root = tmp_path / "mounted"
    root.mkdir()
    smoke = subprocess.run([exe, root, "close"], capture_output=True, timeout=30)
    if smoke.returncode == 77 and b"service unavailable" in smoke.stdout:
        pytest.skip("the signed BTRC FSKit extension is not installed and enabled")
    assert smoke.returncode == 0, (smoke.stdout, smoke.stderr)
    worker = subprocess.Popen([exe, root, "memory"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    pool = ThreadPoolExecutor()
    try:
        assert pool.submit(worker.stdout.readline).result(timeout=30).strip() == b"READY"

        def file_operations():
            folder = root / "über"
            folder.mkdir()
            file = folder / "large"
            payload = bytes(range(251)) * 8201
            file.write_bytes(payload)
            assert file.read_bytes() == payload
            renamed = folder / "moved"
            file.rename(renamed)
            os.setxattr(renamed, "org.btrc.fixture", b"value")
            assert os.getxattr(renamed, "org.btrc.fixture") == b"value"
            linked = folder / "link"
            linked.symlink_to(renamed.name)
            assert linked.read_bytes() == payload
            assert sorted(x.name for x in folder.iterdir()) == ["link", "moved"]
            linked.unlink()
            renamed.unlink()
            folder.rmdir()

        pool.submit(file_operations).result(timeout=45)
        subprocess.run(["/sbin/umount", root], check=True, timeout=30)
        assert worker.wait(timeout=15) == 0
    finally:
        if worker.poll() is None:
            subprocess.run(["/sbin/umount", "-f", root], timeout=30)
            worker.kill()
            worker.wait(timeout=10)
        pool.shutdown()
