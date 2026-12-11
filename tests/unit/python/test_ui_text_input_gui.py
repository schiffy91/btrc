"""Text input reaches a drawn view through the platform's input-method protocol in a real window.

macOS drives NSTextInputClient in an AppKit window. The iOS rows run the same
program as an app on the iPhone simulator, through UITextInput; they run
where BTRC_IOS_UI_DEVICES asks for them, and are never physical-device
evidence.
"""

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project
from tests.unit.python.ios_simulator_fixtures import FRONTENDS, simulators  # noqa: F401

PROGRAM = REPO / "tests/native/gui/TextInputLive.btrc"
EXPECTED_AFTER_FIRST = [
    "PASS: the delete key went through the input method as deleteBackward:",
    "PASS: the input method is given the drawn caret's rectangle",
]


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.macos_gui
def test_drawn_views_receive_text_input(native_project, native_compile, sanitize):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    source.write_text((REPO / "tests/native/gui/TextInputLive.btrc").read_text())
    plan = root / "TextInput.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "TextInput.c"
    generated.write_text(compiled.c_source)
    executable = root / "TextInput"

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
    lines = completed.stdout.splitlines()
    assert lines[0].startswith("PASS: committed and composed text arrived: insert caf")
    assert lines[1:] == [
        "PASS: the delete key went through the input method as deleteBackward:",
        "PASS: the input method is given the drawn caret's rectangle",
    ]


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.xdist_group(name="ios_ui")
def test_drawn_views_receive_text_input_on_the_simulator(simulators, request, frontend):  # noqa: F811
    runner = simulators.runner("iphone", "textinput", PROGRAM, frontend, False, request)
    status, stdout, stderr = runner.run([], {}, 90)
    report = f"text input on {simulators.host.provenance()['device']} ({frontend})\n{stdout}{stderr}"
    assert status == 0, report
    lines = stdout.splitlines()
    assert lines[:1] == ["PASS: committed and composed text arrived: insert café | compose に 1 0 | insert 日本 | command insertNewline:"], report
    assert lines[1:] == EXPECTED_AFTER_FIRST, report
