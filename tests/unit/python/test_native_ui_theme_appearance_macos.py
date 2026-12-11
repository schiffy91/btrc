"""Library.UI.Theme's macOS appearance monitor, driven without touching the system settings.

The probe sets only its own NSApp.appearance and posts NSSystemColorsDidChange
on its own default notification center, so the reading changes and the
notification arrives exactly as a system switch would deliver them.
"""

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/theme"

MANIFEST = """manifest-version = 1
[package]
name = "themeAppearanceProbe"
[[native.bindings]]
module = "Probe"
header = "ThemeAppearanceProbe.h"
language = "objective-c"
standard = "c11"
os = ["macos"]
symbols = ["+[ThemeProbe useAppearance:]", "+[ThemeProbe postSystemColorsChanged]", "+[ThemeProbe spin:]"]
[[native.sources]]
path = "ThemeAppearanceProbe.m"
language = "objective-c"
standard = "c11"
os = ["macos"]
[[native.frameworks]]
name = "AppKit"
os = ["macos"]
"""


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
def test_macos_appearance_monitor_follows_notifications(native_project, native_compile, sanitized):
    source, _, _ = native_project
    package = source.parent.parent
    (package / "btrc.toml").write_text(MANIFEST)
    for name in ("ThemeAppearanceProbe.h", "ThemeAppearanceProbe.m"):
        (package / name).write_text((PROBE / name).read_text())
    (source.parent / "Probe.btrc").write_text("")
    source.write_text((PROBE / "ThemeAppearanceMacOS.btrc").read_text())
    plan = package / "Appearance.link.json"
    result = native_compile(source, plan_path=plan)
    assert result.successful, str(result.failure) + str(result.diagnostics)
    generated = package / "Appearance.c"
    generated.write_text(result.c_source)
    executable = package / "Appearance"

    def runner(command, **kwargs):
        flags = ["-O1"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitized:
            flags += [
                "-fsanitize=address,undefined",
                "-fno-sanitize-recover=all",
                "-fno-omit-frame-pointer",
            ]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    ran = subprocess.run(
        [str(executable)],
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS: NSAppearance change notification" in ran.stdout
