"""Drawn elements reach the platform's accessibility API in a real window, and assistive actions reach them back.

macOS reads them through NSAccessibility in an AppKit window. The iOS rows
run the same program as an app on the iPhone simulator, where it reads its
elements back through the UIAccessibility protocol; they run where
BTRC_IOS_UI_DEVICES asks for them, and are never physical-device evidence.
"""

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project
from tests.unit.python.ios_simulator_fixtures import FRONTENDS, simulators  # noqa: F401

PROGRAM = REPO / "tests/native/gui/AccessibilityLive.btrc"


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.macos_gui
def test_drawn_elements_are_exposed_to_nsaccessibility(native_project, native_compile, sanitize):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    source.write_text((REPO / "tests/native/gui/AccessibilityLive.btrc").read_text())
    plan = root / "Accessibility.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Accessibility.c"
    generated.write_text(compiled.c_source)
    executable = root / "Accessibility"

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    completed = subprocess.run(
        [str(executable)],
        cwd=root,
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert completed.stdout.splitlines() == [
        "PASS: five drawn elements exposed: AXGroup AXButton AXSlider AXCheckBox AXStaticText",
        "PASS: press, increment, focus and cancel reached the elements and their new state is exposed",
        "PASS: hit testing finds drawn elements and a disabled element refuses actions",
        "PASS: a mirrored description puts elements on the right",
    ]


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.xdist_group(name="ios_ui")
def test_drawn_elements_are_exposed_to_uiaccessibility_on_the_simulator(simulators, request, frontend):  # noqa: F811
    runner = simulators.runner("iphone", "accessibility", PROGRAM, frontend, False, request)
    status, stdout, stderr = runner.run([], {}, 90)
    report = f"accessibility on {simulators.host.provenance()['device']} ({frontend})\n{stdout}{stderr}"
    assert status == 0, report
    assert stdout.splitlines() == [
        "PASS: five drawn elements exposed: group button adjustable button staticText",
        "PASS: press, increment, focus and cancel reached the elements and their new state is exposed",
        "PASS: hit testing finds drawn elements and a disabled element refuses actions",
        "PASS: a mirrored description puts elements on the right",
    ], report
