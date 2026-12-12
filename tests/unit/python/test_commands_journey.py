"""A journey through the notes example's window over btrc-drive's command channel.

The app (tests/fixtures/commands/Notes.btrc --window) runs with a driver
socket and a per-run BTRC_DRIVER_TOKEN, as `btrc-drive cuj` starts it. The
test speaks the channel in docs/devex/drive.md directly: once it runs the
journey through `command`, once through a click on the Add Note button and the
Primary+N shortcut, and the two runs' journals must hold the same calls from
the expected sources. Undo through the channel restores the digest exactly,
and a request without the token is refused.

On macOS the window opens in the background; on Linux it opens in a private
headless Wayland session (.github/ci/headless-session.sh).
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from tests.unit.python.test_commands_mcp import notes  # noqa: F401  (the built example)

pytestmark = [
    pytest.mark.skipif(
        sys.platform not in ("darwin", "linux"),
        reason="the driver socket journey runs on macOS and Linux",
    ),
    pytest.mark.macos_gui,
    pytest.mark.linux_gui,
]

REPO = Path(__file__).resolve().parents[3]
TOKEN = "journey-token"
ADD = {"text": "note"}


class Channel:
    """One connection to the app's driver socket."""

    def __init__(self, path: Path) -> None:
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(30)
        self.socket.connect(str(path))
        self.stream = self.socket.makefile("rwb")
        self.sequence = 0

    def call(self, method: str, params: dict | None = None, *, token: str | None = TOKEN) -> dict:
        self.sequence += 1
        request = {"id": self.sequence, "method": method, "params": params or {}}
        if token is not None:
            request["token"] = token
        self.stream.write((json.dumps(request) + "\n").encode())
        self.stream.flush()
        reply = json.loads(self.stream.readline())
        assert reply.get("id") == self.sequence, reply
        return reply

    def close(self) -> None:
        self.stream.close()
        self.socket.close()


class App:
    """The notes window with a driver socket, inside a headless session on Linux."""

    def __init__(self, executable: Path) -> None:
        self.directory = Path(tempfile.mkdtemp(prefix="nj"))
        self.path = self.directory / "driver.sock"
        environment = {
            **os.environ,
            "BTRC_GUI_BACKGROUND": "1",
            "BTRC_DRIVER_SOCK": str(self.path),
            "BTRC_DRIVER_TOKEN": TOKEN,
        }
        command = [str(executable), "--window"]
        if sys.platform == "linux":
            from tests.unit.python.test_headless_session import (
                SESSION,
                _require_session_tools,
            )

            _require_session_tools("labwc")
            command = [str(SESSION), "--wayland", "--", *command]
        self.process = subprocess.Popen(
            command,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 60
        while not self.path.exists():
            if self.process.poll() is not None:
                raise AssertionError(f"the app exited early: {self.process.communicate()}")
            assert time.monotonic() < deadline, "the driver socket never appeared"
            time.sleep(0.05)
        self.channel = Channel(self.path)

    def close(self) -> int:
        with contextlib.suppress(OSError):
            self.channel.call("quit")
        self.channel.close()
        try:
            return self.process.wait(timeout=30)
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait()


def _button(node: object, title: str) -> dict | None:
    if isinstance(node, dict):
        if node.get("role") == "button" and node.get("title") == title:
            return node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            found = _button(child, title)
            if found is not None:
                return found
    return None


def _count(channel: Channel) -> int:
    reply = channel.call("query", {"name": "notes.list"})
    assert reply["ok"], reply
    return reply["result"]["count"]


def _settle(channel: Channel, count: int) -> None:
    """Input reaches the app's main thread asynchronously; wait for its effect."""
    deadline = time.monotonic() + 10
    while _count(channel) != count:
        assert time.monotonic() < deadline, f"expected {count} notes"
        time.sleep(0.05)


def _calls(journal: dict) -> list[tuple[str, dict, str, str]]:
    return [(entry["name"], entry["args"], entry["source"], entry["outcome"]) for entry in journal["entries"]]


def test_notes_journey_matches_through_commands_and_input(notes: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    if sys.platform != "linux":
        _notes_journey(notes)
        return
    # A native button handles its own activation. Exercise each toolkit
    # built alongside this program as well as the linked-in Wayland views.
    for toolkit in ("wayland", "gtk", "qt"):
        if toolkit == "wayland" or notes.with_name(f"libbtrc-toolkit-{toolkit}.so").is_file():
            monkeypatch.setenv("BTRC_UI_TOOLKIT", toolkit)
            _notes_journey(notes)


def _notes_journey(executable: Path) -> None:
    by_command = App(executable)
    try:
        channel = by_command.channel
        refused = channel.call("revision", token=None)
        assert refused == {
            "id": refused["id"],
            "ok": False,
            "error": "driver token missing or wrong",
        }
        listing = {entry["name"]: entry for entry in channel.call("commands")["commands"]}
        assert listing["note.add"]["kind"] == "EDIT" and listing["notes.clear"]["kind"] == "DESTRUCTIVE"
        assert listing["note.add"]["inputSchema"]["required"] == ["text"]
        empty = channel.call("digest")["digest"]
        for count in (1, 2):
            reply = channel.call("command", {"name": "note.add", "arguments": ADD})
            assert reply["ok"] and reply["outcome"] == "done" and reply["position"] == count, reply
        assert _count(channel) == 2
        stale = channel.call("command", {"name": "note.add", "arguments": ADD, "expectRevision": 0})
        assert stale["outcome"] == "stale" and stale["revision"] == 2
        history = channel.call("history")
        assert [step["title"] for step in history["steps"]] == [
            "Add Note",
            "Add Note",
        ] and history["dirty"]
        clear = channel.call("command", {"name": "notes.clear"})
        assert clear["outcome"] == "needs-confirmation" and clear["token"]
        command_journal = channel.call("journal", {"since": 0})
        assert channel.call("undo")["outcome"] == "done"
        assert channel.call("undo")["outcome"] == "done"
        assert channel.call("undo")["outcome"] == "rejected"
        assert channel.call("digest")["digest"] == empty
        assert by_command.close() == 0
    finally:
        if by_command.process.poll() is None:
            by_command.process.kill()

    by_input = App(executable)
    try:
        channel = by_input.channel
        button = _button(channel.call("inspect")["windows"], "Add Note")
        assert button is not None, "the window has an Add Note button"
        frame = button.get("frame", button)  # the shim's inspect nests the frame; AppKit's is flat
        clicked = channel.call(
            "click",
            {"x": frame["x"] + frame["w"] / 2, "y": frame["y"] + frame["h"] / 2},
        )
        assert clicked["ok"], clicked
        _settle(channel, 1)
        pressed = channel.call("key", {"key": "n", "modifiers": ["primary"]})
        assert pressed["ok"], pressed
        _settle(channel, 2)
        input_journal = channel.call("journal", {"since": 0})
        assert channel.call("journal", {"since": 1})["entries"] == input_journal["entries"][1:]
        assert by_input.close() == 0
    finally:
        if by_input.process.poll() is None:
            by_input.process.kill()

    done = [call for call in _calls(command_journal) if call[3] == "done"]
    assert [call[:2] for call in done] == [("note.add", ADD), ("note.add", ADD)]
    assert {call[2] for call in _calls(command_journal)} == {"DRIVER"}
    assert ("note.add", ADD, "DRIVER", "stale") in _calls(command_journal)
    assert _calls(input_journal) == [
        ("note.add", ADD, "BUTTON", "done"),
        ("note.add", ADD, "SHORTCUT", "done"),
    ]
    assert input_journal["next"] == 2
