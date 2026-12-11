"""Library.UI.Theme's Windows appearance monitor builds from zig's MinGW-w64 headers with both compilers.

The probe reads the live settings and polls the registry watch; on a Windows
host it runs, elsewhere the test stops at a linked PE executable.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import zig_libc

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/theme/ThemeAppearanceRead.btrc"
TARGETS = {"windows-x64": "x86_64", "windows-arm64": "aarch64"}


def transpile(compiler: str, target: str, output: Path, plan: Path, request: pytest.FixtureRequest) -> None:
    environment = {
        **os.environ,
        "BTRC_HOME": str(ROOT / "src"),
        "BTRC_NATIVE_TARGET": f"{TARGETS[target]}-w64-windows-gnu",
        "BTRC_NATIVE_SYSROOT": str(zig_libc()),
    }
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main", "--no-cache", "-o", str(output)]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc")), "--no-cache", "-o", str(output)]
    command += ["--strict-imports", "--target", target, "--emit-link-plan", str(plan), str(PROBE)]
    compiled = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=600)
    assert compiled.returncode == 0, compiled.stderr


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_windows_appearance_monitor_builds(compiler: str, target: str, tmp_path: Path, request) -> None:
    generated = tmp_path / "Appearance.c"
    plan = tmp_path / "Appearance.link.json"
    transpile(compiler, target, generated, plan, request)
    executable = tmp_path / "Appearance.exe"
    zig = shutil.which("zig")

    def runner(command, **kwargs):
        if command[0] == "zig-cc":
            command = [zig, "cc", "-target", f"{TARGETS[target]}-windows-gnu", *command[1:]]
        return subprocess.run(command, **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=executable, cc="zig-cc", compile_flags=["-Werror"]
    )
    assert executable.read_bytes()[:2] == b"MZ"
    if sys.platform == "win32" and target == "windows-x64":
        ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        assert ran.stdout.startswith("PASS: Windows personalization settings: ")
