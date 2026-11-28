"""Build with the Windows target toolchain, then run each artifact on its matching Windows host."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native_bindings import NativeBindingPackage
from tests.harness.target_runner import TargetEnvironment, TargetRows
from tests.unit.python.native_ui_shell_fixtures import transpile
from tests.unit.python.windows_evidence_fixtures import (
    WINDOWS_TARGETS,
    windows_toolchain,
)

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tests/native/audio/NativeAudioDeviceConformance.btrc"


@pytest.mark.parametrize("target", sorted(WINDOWS_TARGETS))
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_windows_audio(target, frontend, request, tmp_path):
    label = WINDOWS_TARGETS[target]
    evidence = os.environ.get("BTRC_WIN32_EVIDENCE_DIR")
    published = Path(evidence) / f"audio-{target}" / f"audio-{frontend}.exe" if evidence else None
    if sys.platform == "win32":
        assert published and published.is_file()
        ran = subprocess.run([published], capture_output=True, timeout=30)
        if ran.returncode == 77 and b"No audio endpoint" in ran.stdout:
            pytest.skip("the Windows runner has no active WASAPI output endpoint")
        assert ran.returncode == 0, (ran.stdout, ran.stderr)
        assert ran.stdout.splitlines()[-1:] == [b"PASS native audio callbacks and drain"]
        return
    NativeBindingPackage.require_reader()
    toolchain = windows_toolchain(label)
    generated, plan, executable = (
        tmp_path / "audio.c",
        tmp_path / "audio.json",
        tmp_path / "audio.exe",
    )
    with TargetEnvironment(TargetRows.row(label), toolchain, tmp_path / "target").applied():
        result = transpile(SOURCE, generated, plan, frontend, request, label)
        assert result.returncode == 0, result.stderr
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable)
    if published:
        published.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(executable, published)
