"""Read a program's drawn elements over AT-SPI2 from another process and act on them.

Runs inside a private session (.github/ci/headless-session.sh) whose own
accessibility bus the program registers on. The program is
tests/native/gui/AccessibilityLive.btrc in `peer` mode: it publishes a group
with a button, a slider, a check box and a live status text, and quits once
this script writes `<directory>/done`.
"""

import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

WINDOW = "Drawn accessibility"


def pump(seconds=0.0):
    end = time.monotonic() + seconds
    context = GLib.MainContext.default()
    while True:
        while context.iteration(False):
            pass
        if time.monotonic() >= end:
            return
        time.sleep(0.01)


def children(node):
    return [node.get_child_at_index(index) for index in range(node.get_child_count())]


def find_window():
    desktop = Atspi.get_desktop(0)
    for application in children(desktop):
        if application is None:
            continue
        for window in children(application):
            if window is not None and window.get_name() == WINDOW:
                return application, window
    return None, None


def by_name(nodes, name):
    for node in nodes:
        if node.get_name() == name:
            return node
    raise AssertionError(f"no element named {name}: {[node.get_name() for node in nodes]}")


def action_index(node, name):
    action = node.get_action_iface()
    names = [action.get_action_name(index) for index in range(action.get_n_actions())]
    assert name in names, names
    return action, names.index(name)


def wait_until(predicate, what, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pump(0.05)
        if predicate():
            return
    raise AssertionError(f"timed out waiting for {what}")


def main(executable, directory, *extra):
    directory = Path(directory)
    Atspi.init()
    announcements = []
    states = []

    def heard(event):
        if event.type.startswith("object:announcement"):
            announcements.append(str(event.any_data))
        elif event.type.startswith("object:state-changed"):
            states.append((event.type, event.detail1))

    listener = Atspi.EventListener.new(heard)
    listener.register("object:announcement")
    listener.register("object:state-changed")
    with subprocess.Popen([executable, "peer", str(directory), *extra], stdout=subprocess.PIPE, text=True) as app:
        try:
            ready = app.stdout.readline().strip()
            assert ready == "READY AT-SPI2", ready
            application, window = None, None
            end = time.monotonic() + 15
            while window is None and time.monotonic() < end:
                pump(0.1)
                application, window = find_window()
            assert window is not None, "the program's window is not on the accessibility bus"
            groups = [node for node in children(window) if node.get_name() == "Player"]
            assert len(groups) == 1, [node.get_name() for node in children(window)]
            group = groups[0]
            assert group.get_role_name() == "panel", group.get_role_name()
            elements = children(group)
            assert [node.get_role_name() for node in elements] == ["push button", "slider", "check box", "label"], [
                node.get_role_name() for node in elements
            ]
            play = by_name(elements, "Play")
            volume = by_name(elements, "Volume")
            mute = by_name(elements, "Mute")
            status = by_name(elements, "Status")
            assert play.get_description() == "Starts playback"
            extents = play.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
            assert (extents.x, extents.y, extents.width, extents.height) == (20, 20, 100, 32), extents
            value = volume.get_value_iface()
            assert (value.get_minimum_value(), value.get_current_value(), value.get_maximum_value()) == (0.0, 5.0, 10.0)
            assert mute.get_state_set().contains(Atspi.StateType.CHECKABLE)
            assert not mute.get_state_set().contains(Atspi.StateType.CHECKED)
            assert status.get_text_iface().get_text(0, -1) == "Ready"
            print(f"PASS: another process reads the drawn tree: {group.get_role_name()} with "
                  + ", ".join(f"{node.get_role_name()} {node.get_name()!r}" for node in elements))

            click, index = action_index(play, "click")
            assert click.do_action(index)
            increment, index = action_index(volume, "increment")
            assert increment.do_action(index)
            toggle, index = action_index(mute, "click")
            assert toggle.do_action(index)
            assert play.get_component_iface().grab_focus()
            wait_until(lambda: volume.get_value_iface().get_current_value() == 6.0, "the new volume")
            wait_until(lambda: mute.get_state_set().contains(Atspi.StateType.CHECKED), "the mute check")
            wait_until(lambda: play.get_state_set().contains(Atspi.StateType.FOCUSED), "the play focus")
            wait_until(lambda: "Status Playing" in announcements, "the live status announcement")
            assert any(kind.startswith("object:state-changed:checked") and detail == 1 for kind, detail in states), states
            print("PASS: actions from another process reach the elements, and the new value, check, focus "
                  "and the live announcement come back as AT-SPI2 events")
            hit = window.get_component_iface().get_accessible_at_point(40, 75, Atspi.CoordType.WINDOW)
            assert hit is not None and hit.get_name() == "Volume", hit
            print("PASS: hit testing over AT-SPI2 finds the drawn slider")
        finally:
            (directory / "done").write_text("done")
            output, _ = app.communicate(timeout=20)
        assert app.returncode == 0, output
        heard = next((line for line in output.splitlines() if line.startswith("HEARD ")), "")
        assert "presses=1 " in heard and "volume=6" in heard and "muted=true" in heard and "focused=true" in heard, output
        print("PASS: the program heard press, increment, check and focus")


if __name__ == "__main__":
    main(*sys.argv[1:])
