"""A stand-in btrc app that answers the driver protocol with a command channel.

`Library.Core.Commands` and `UIAppDriver.attachCommands` are not merged yet, so
the btrc-drive tests drive this process instead. It speaks the wire contract
in `docs/devex/drive.md` over `BTRC_DRIVER_SOCK` (a Unix socket path or
`tcp://127.0.0.1:<port>`) and refuses requests without `BTRC_DRIVER_TOKEN`
when that variable is set.

The document is a list of item names. Commands: `item.add {text}` (EDIT),
`item.clear` (EDIT), `view.zoom {level}` (VIEW); query: `item.list`. The
window has an "Add" button at (20, 20, 80, 30) that invokes `item.add` with
source BUTTON, and Primary+Backspace invokes `item.clear` with source SHORTCUT.

`FAKE_APP_MODE` breaks one thing on purpose:
- `bypass`: the Add button appends to the document without a command.
- `bad-undo`: undo leaves the document as it is.
- `no-commands`: the app has no command channel at all.
- `wrong-args`: the Add button invokes `item.add` with different text.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import socket
import sys
from pathlib import Path
from typing import Any

MODE = os.environ.get("FAKE_APP_MODE", "good")
TOKEN = os.environ.get("BTRC_DRIVER_TOKEN", "")
BUTTON = {"x": 20.0, "y": 20.0, "w": 80.0, "h": 30.0}

SPECS = [
    {
        "name": "item.add",
        "title": "Add Item",
        "summary": "Appends an item.",
        "kind": "EDIT",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        "enabled": True,
    },
    {"name": "item.clear", "title": "Clear", "summary": "Removes every item.", "kind": "EDIT", "enabled": True},
    {
        "name": "view.zoom",
        "title": "Zoom",
        "summary": "Sets the zoom level.",
        "kind": "VIEW",
        "inputSchema": {"type": "object", "properties": {"level": {"type": "number"}}},
        "enabled": True,
    },
    {"name": "item.list", "title": "Items", "summary": "Lists the items.", "kind": "QUERY", "enabled": True},
    {"name": "undo", "title": "Colliding Name", "summary": "Collides with btrc-drive's own tool.", "kind": "QUERY"},
]


class Document:
    def __init__(self) -> None:
        self.items: list[str] = []
        self.zoom = 1.0
        self.revision = 0
        self.undo_stack: list[tuple[list[str], list[str], str]] = []
        self.redo_stack: list[tuple[list[str], list[str], str]] = []
        self.position = 0
        self.saved_position = 0
        self.journal: list[dict[str, Any]] = []

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.items).encode()).hexdigest()

    def record(self, name: str, args: dict[str, Any], source: str, outcome: str = "done") -> None:
        self.journal.append(
            {
                "seq": len(self.journal),
                "name": name,
                "args": args,
                "source": source,
                "position": self.position,
                "outcome": outcome,
            }
        )

    def edit(self, title: str, after: list[str]) -> None:
        self.undo_stack.append((list(self.items), list(after), title))
        self.redo_stack.clear()
        self.items = after
        self.revision += 1
        self.position += 1

    def invoke(self, name: str, args: dict[str, Any], source: str) -> dict[str, Any]:
        if name == "item.add":
            text = args.get("text")
            if not isinstance(text, str) or set(args) != {"text"}:
                self.record(name, args, source, "rejected")
                return {"outcome": "rejected", "reason": "item.add takes one string argument, text"}
            self.edit("Add Item", [*self.items, text])
        elif name == "item.clear":
            self.edit("Clear", [])
        elif name == "view.zoom":
            self.zoom = float(args.get("level", 1.0))
        else:
            return {"outcome": "rejected", "reason": f"no command {name}"}
        self.record(name, args, source)
        return {"outcome": "done", "result": None, "position": self.position, "revision": self.revision}

    def undo(self, source: str) -> dict[str, Any]:
        if not self.undo_stack:
            return {"outcome": "rejected", "reason": "nothing to undo", "revision": self.revision}
        before, after, title = self.undo_stack.pop()
        self.redo_stack.append((before, after, title))
        if MODE != "bad-undo":
            self.items = list(before)
        self.revision += 1
        self.position -= 1
        self.record("history.undo", {}, source)
        return {"outcome": "done", "position": self.position, "revision": self.revision}

    def redo(self, source: str) -> dict[str, Any]:
        if not self.redo_stack:
            return {"outcome": "rejected", "reason": "nothing to redo", "revision": self.revision}
        before, after, title = self.redo_stack.pop()
        self.undo_stack.append((before, after, title))
        self.items = list(after)
        self.revision += 1
        self.position += 1
        self.record("history.redo", {}, source)
        return {"outcome": "done", "position": self.position, "revision": self.revision}


DOC = Document()


def handle(request: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Answer one request; the flag asks the server to exit after replying."""
    if TOKEN and request.get("token") != TOKEN:
        return {"ok": False, "error": "driver token missing or wrong"}, False
    method = request.get("method")
    params = request.get("params") or {}
    if method == "ping":
        return {"ok": True, "pid": os.getpid()}, False
    if method == "telemetry":
        return {"ok": True, "telemetry": {"frame_count": 0}}, False
    if method == "quit":
        return {"ok": True}, True
    if method == "inspect":
        view = {"role": "button", "title": "Add", "visible": True, "frame": BUTTON, "children": []}
        return {"ok": True, "windows": [{"index": 0, "views": [view]}]}, False
    if method == "click":
        x, y = float(params.get("x", -1)), float(params.get("y", -1))
        inside = BUTTON["x"] <= x <= BUTTON["x"] + BUTTON["w"] and BUTTON["y"] <= y <= BUTTON["y"] + BUTTON["h"]
        if inside:
            if MODE == "bypass":
                DOC.items.append("item")
                DOC.revision += 1
            else:
                DOC.invoke("item.add", {"text": "other" if MODE == "wrong-args" else "item"}, "BUTTON")
        return {"ok": True}, False
    if method == "key":
        if params.get("key") == "backspace" and "primary" in params.get("modifiers", []):
            DOC.invoke("item.clear", {}, "SHORTCUT")
        return {"ok": True}, False
    if MODE == "no-commands" or method not in (
        "commands",
        "command",
        "query",
        "undo",
        "redo",
        "history",
        "digest",
        "revision",
        "journal",
    ):
        return {"ok": False, "error": f"unknown driver method: {method}"}, False
    if method == "commands":
        return {"ok": True, "commands": SPECS}, False
    if method == "command":
        if "expectRevision" in params and int(params["expectRevision"]) != DOC.revision:
            return {"ok": True, "outcome": "stale", "revision": DOC.revision}, False
        return {"ok": True, **DOC.invoke(str(params.get("name")), dict(params.get("arguments") or {}), "DRIVER")}, False
    if method == "query":
        if params.get("name") != "item.list":
            return {"ok": False, "error": f"no query {params.get('name')}"}, False
        return {"ok": True, "result": {"items": DOC.items, "count": len(DOC.items)}, "revision": DOC.revision}, False
    if method == "undo":
        return {"ok": True, **DOC.undo("DRIVER")}, False
    if method == "redo":
        return {"ok": True, **DOC.redo("DRIVER")}, False
    if method == "history":
        steps = [{"position": i + 1, "title": t, "source": "DRIVER"} for i, (_b, _a, t) in enumerate(DOC.undo_stack)]
        return {
            "ok": True,
            "steps": steps,
            "position": DOC.position,
            "savedPosition": DOC.saved_position,
            "dirty": DOC.position != DOC.saved_position,
        }, False
    if method == "digest":
        return {"ok": True, "digest": DOC.digest(), "revision": DOC.revision}, False
    if method == "revision":
        return {"ok": True, "revision": DOC.revision, "position": DOC.position}, False
    since = int(params.get("since", 0))
    return {"ok": True, "entries": DOC.journal[since:], "next": len(DOC.journal)}, False


def listen(endpoint: str) -> socket.socket:
    if endpoint.startswith("tcp://"):
        host, port = endpoint[6:].rsplit(":", 1)
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, int(port)))
    else:
        with contextlib.suppress(FileNotFoundError):
            Path(endpoint).unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(endpoint)
    server.listen(4)
    return server


def serve_connection(conn: socket.socket) -> None:
    """Answer one client until it disconnects."""
    with conn:
        buffer = b""
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                return
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                request = json.loads(line)
                reply, stop = handle(request)
                reply["id"] = request.get("id")
                conn.sendall(json.dumps(reply).encode() + b"\n")
                if stop:
                    os._exit(0)


def serve(server: socket.socket) -> None:
    """Serve one client at a time, as the AppKit and shim drivers do."""
    while True:
        conn, _addr = server.accept()
        serve_connection(conn)


def main() -> int:
    endpoint = os.environ.get("BTRC_DRIVER_SOCK", "")
    if not endpoint:
        print("BTRC_DRIVER_SOCK is not set", file=sys.stderr)
        return 2
    server = listen(endpoint)
    try:
        serve(server)
    finally:
        server.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
