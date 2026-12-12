"""Drawn elements and drawn text input on Wayland, in a private headless session.

Each run starts its own dbus-daemon, accessibility bus and registry and a
headless labwc (.github/ci/headless-session.sh), as processes of the test.

- AccessibilityLive.btrc reads its own elements back through the AT-SPI2
  objects it exports and performs assistive actions in process.
- tests/native/gui/drawn_atspi.py reads the same elements over AT-SPI2 from
  another process with libatspi, acts on them, and hears the value, check,
  focus and announcement events come back.
- TextInputLive.btrc drives its text-input-v3 path in process.
- tests/native/gui/linux/drawn_input_method.py runs an input method in
  another process (zwp_input_method_v2) that composes and commits into the
  drawn field through labwc.
"""

import os
import shlex
import shutil
import subprocess
import sys

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.test_first_party_wayland_window import wayland_session_env
from tests.unit.python.test_headless_session import ROOT, SESSION, _require_session_tools

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="requires Linux Wayland client and compositor")

GUI = ROOT / "tests/native/gui"


def build(source, work):
    """The program built with the reference compiler through its link plan."""
    _require_session_tools("labwc")
    work.mkdir(parents=True, exist_ok=True)
    generated, plan, program = work / "program.c", work / "program.json", work / "program"
    environment = {**os.environ, "BTRC_HOME": str(ROOT / "src")}
    command = [
        sys.executable,
        "-m",
        "src.compiler.python.main",
        str(source),
        "--emit-link-plan",
        str(plan),
        "-o",
        str(generated),
    ]
    result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=program)
    return program


def font():
    """A system font path: the session's fontconfig has no usual path on NixOS."""
    if not shutil.which("fc-match"):
        pytest.skip("needs fc-match to find a font")
    return subprocess.check_output(["fc-match", "-f", "%{file}", "sans"], text=True, timeout=TOOL_TIMEOUT).strip()


def session(*command, timeout=120):
    # These probes address the built-in provider's AT-SPI objects and
    # text-input-v3 seat. A Wayland display alone can also select GTK or Qt.
    return subprocess.run(
        [str(SESSION), "--wayland", "--", *map(str, command)],
        env={**wayland_session_env(), "BTRC_UI_TOOLKIT": "wayland"},
        capture_output=True,
        text=True,
        timeout=timeout,
    )


@pytest.fixture(scope="module")
def accessibility(tmp_path_factory):
    return build(GUI / "AccessibilityLive.btrc", tmp_path_factory.mktemp("accessibility"))


@pytest.fixture(scope="module")
def text_input(tmp_path_factory):
    return build(GUI / "TextInputLive.btrc", tmp_path_factory.mktemp("text-input"))


def test_drawn_elements_are_exposed_over_atspi(accessibility):
    result = session(accessibility, "font", font())
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "PASS: five drawn elements exposed: panel push button slider check box label",
        "PASS: press, increment, focus and cancel reached the elements and their new state is exposed",
        "PASS: hit testing finds drawn elements and a disabled element refuses actions",
        "PASS: a mirrored description puts elements on the right",
    ]


def test_another_process_reads_and_acts_on_drawn_elements_over_atspi(accessibility, tmp_path):
    try:
        import gi  # noqa: F401
    except ImportError:
        pytest.skip("the AT-SPI2 client needs python3 gi with the Atspi typelib")
    result = session(sys.executable, GUI / "drawn_atspi.py", accessibility, tmp_path, "font", font())
    assert result.returncode == 0, result.stdout + result.stderr
    lines = [line for line in result.stdout.splitlines() if line.startswith("PASS")]
    assert lines == [
        "PASS: another process reads the drawn tree: panel with button 'Play', slider 'Volume', "
        "check box 'Mute', label 'Status'",
        "PASS: actions from another process reach the elements, and the new value, check, focus and the "
        "live announcement come back as AT-SPI2 events",
        "PASS: hit testing over AT-SPI2 finds the drawn slider",
        "PASS: the program heard press, increment, check and focus",
    ]


def test_drawn_text_input_on_text_input_v3(text_input):
    result = session(text_input)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == (
        "PASS: committed and composed text arrived: insert café | compose に 3 0 | insert 日本 | command insertNewline:"
    )
    # The headless seat has no keyboard, so no keymap reads a key: the command stands in.
    assert lines[1:] == [
        "NOTE: TextInputBridge: the input method refused the key",
        "PASS: the delete key arrived as deleteBackward:",
        "PASS: the input method is given the drawn caret's rectangle",
    ]


def test_an_input_method_in_another_process_composes_into_a_drawn_field(text_input, tmp_path):
    flags = shlex.split(
        subprocess.check_output(["pkg-config", "--cflags", "--libs", "wayland-client"], text=True, timeout=TOOL_TIMEOUT)
    )
    method = tmp_path / "input-method"
    subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", GUI / "linux/WaylandInputMethod.c", *flags, "-o", method],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    result = session(sys.executable, GUI / "linux/drawn_input_method.py", text_input, method)
    if result.returncode == 77:
        pytest.skip("the test compositor does not advertise an input method manager")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == (
        "PASS: another process's input method composed and committed: "
        "compose ä日 2 3 | compose  0 0 | insert 完成 | compose 🟢 4 0 | compose  0 0"
    )
