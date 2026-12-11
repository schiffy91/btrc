"""Library.UI.Material's system materials in a real AppKit window.

The program puts one material of every kind beneath a GPU view and checks,
from a GPU readback, that the engine leaves their pixels transparent or
tinted, and, through a probe that reads only this process's own views, that
AppKit gave each the backdrop layer that does its blur. Reduced transparency
is the program's own flag, never the system setting. When the screen is
unlocked it also captures the composited window to material.png.
"""

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/material"

SYMBOLS = ", ".join(
    f'"+[MaterialProbe {name}]"'
    for name in (
        "materialViews",
        "glassViews",
        "backdropMaterials",
        "inactiveFollowers",
        "activateFollowers",
        "hiddenMaterials",
        "materialsBelowMetal",
        "transparentMetalLayers",
        "describe",
        "screenLocked",
        "captureWindow",
        "spin:",
    )
)

MANIFEST = f"""manifest-version = 1
[package]
name = "materialProbe"
[[native.bindings]]
module = "Probe"
header = "MaterialProbe.h"
language = "objective-c"
standard = "c11"
os = ["macos"]
symbols = [{SYMBOLS}]
[[native.sources]]
path = "MaterialProbe.m"
language = "objective-c"
standard = "c11"
os = ["macos"]
[[native.frameworks]]
name = "AppKit"
os = ["macos"]
[[native.frameworks]]
name = "CoreGraphics"
os = ["macos"]
[[native.frameworks]]
name = "QuartzCore"
os = ["macos"]
"""


@pytest.mark.macos_gui
def test_materials_sit_beneath_a_transparent_gpu_view(native_project, native_compile):
    source, _, _ = native_project
    package = source.parent.parent
    (package / "btrc.toml").write_text(MANIFEST)
    for name in ("MaterialProbe.h", "MaterialProbe.m"):
        (package / name).write_text((PROBE / name).read_text())
    (source.parent / "Probe.btrc").write_text("")
    source.write_text((PROBE / "MaterialLive.btrc").read_text())
    plan = package / "Material.link.json"
    result = native_compile(source, plan_path=plan)
    assert result.successful, str(result.failure) + str(result.diagnostics)
    generated = package / "Material.c"
    generated.write_text(result.c_source)
    executable = package / "Material"

    def runner(command, **kwargs):
        flags = ["-O1"] if Path(command[0]).name in {"clang", "clang++"} else []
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
        cwd=package,
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=90,
    )
    if ran.returncode == 77:
        pytest.skip("requires a system font for UIFontSet")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "FAIL" not in ran.stdout, ran.stdout
    for line in (
        "beneath a transparent GPU view, each with its backdrop layer",
        "the engine leaves the materials translucent",
        "reduced transparency swaps every material for an opaque fill",
        "materials return when transparency is allowed again",
    ):
        assert line in ran.stdout, ran.stdout
    if "CAPTURE: material.png" in ran.stdout:
        assert (package / "material.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
