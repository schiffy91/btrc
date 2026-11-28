"""Enumerate and hydrate files from the BTRC owner thread on a real NTFS projection."""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native_bindings import NativeBindingPackage
from tests.harness.target_runner import TargetEnvironment, TargetRows
from tests.unit.python.native_ui_shell_fixtures import transpile
from tests.unit.python.windows_evidence_fixtures import WINDOWS_TARGETS, windows_toolchain

SOURCE = Path(__file__).resolve().parents[2] / "native/userspace/DesktopMount.btrc"


@pytest.mark.parametrize("target", sorted(WINDOWS_TARGETS))
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_projected_filesystem(target, frontend, request, tmp_path):
    label = WINDOWS_TARGETS[target]
    evidence = os.environ.get("BTRC_WIN32_EVIDENCE_DIR")
    published = Path(evidence) / f"projfs-{target}" / f"{frontend}.exe" if evidence else None
    if sys.platform == "win32":
        assert published and published.is_file()
        root = tmp_path / "projection"
        root.mkdir()
        smoke = subprocess.run([published, root, "close"], capture_output=True, timeout=30)
        if smoke.returncode == 77 and b"service unavailable" in smoke.stdout:
            pytest.skip("Windows Projected File System is unavailable")
        assert smoke.returncode == 0, (smoke.stdout, smoke.stderr)
        worker = subprocess.Popen([published, root], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        pool = ThreadPoolExecutor()
        try:
            assert pool.submit(worker.stdout.readline).result(timeout=30).strip() == b"READY"
            assert pool.submit(lambda: sorted(entry.name for entry in root.iterdir())).result(timeout=30) == [
                "dropped",
                "go",
                "quick",
                "slow",
            ]
            slow = pool.submit((root / "slow").read_bytes)
            assert pool.submit(worker.stdout.readline).result(timeout=15).strip() == b"WAITING"
            assert pool.submit((root / "quick").read_bytes).result(timeout=15) == b"quick\n"
            assert pool.submit((root / "go").read_bytes).result(timeout=15) == b"going\n"
            assert slow.result(timeout=15) == b"later\n"
            with pytest.raises(OSError):
                pool.submit((root / "dropped").read_bytes).result(timeout=15)
        finally:
            worker.kill()
            worker.wait(timeout=10)
            pool.shutdown()
        return
    NativeBindingPackage.require_reader()
    toolchain = windows_toolchain(label)
    generated, plan, executable = tmp_path / "mount.c", tmp_path / "mount.json", tmp_path / "mount.exe"
    with TargetEnvironment(TargetRows.row(label), toolchain, tmp_path / "target").applied():
        result = transpile(SOURCE, generated, plan, frontend, request, label)
        assert result.returncode == 0, result.stderr
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable)
    if published:
        published.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(executable, published)
