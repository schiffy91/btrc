"""The command system's MCP server, end to end, through the notes example app.

The example (tests/fixtures/commands/Notes.btrc) is built once with the
reference compiler and a strict C11 compile. Over standard input and output
an MCP client initializes, lists tools and calls them; over the same-user
channel socket a running app is driven both through the app's own relay
mode and, on Unix, by a raw client speaking the four-byte framing.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import RUN_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
NOTES = REPO / "tests/fixtures/commands/Notes.btrc"
COMPILE_TIMEOUT = 600


def _cc() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang").is_file():
        return "/usr/bin/clang"
    return shutil.which("clang") or shutil.which("cc") or "cc"


@pytest.fixture(scope="module")
def notes(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("notes")
    c_path = directory / "notes.c"
    plan = directory / "notes.json"
    environment = {**os.environ, "BTRC_HOME": str(REPO / "src"), "BTRC_CACHE_DIR": str(directory / "cache")}
    transpiled = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(NOTES),
            "--strict-imports",
            "--emit-link-plan",
            str(plan),
            "--no-cache",
            "-o",
            str(c_path),
        ],
        cwd=REPO,
        env=environment,
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert transpiled.returncode == 0, transpiled.stderr
    executable = directory / ("notes.exe" if sys.platform == "win32" else "notes")
    NativePlanBuilder(
        runner=lambda command, **kwargs: subprocess.run(command, timeout=COMPILE_TIMEOUT, **kwargs)
    ).build(
        plan_path=plan,
        generated_c=c_path,
        output=executable,
        cc=_cc(),
        optimization=1,
        compile_flags=["-Wall", "-Wextra", "-Werror", "-pedantic-errors"],
        link_flags=[],
    )
    return executable


def _request(identifier: int, method: str, params: dict | None = None) -> dict:
    message: dict = {"jsonrpc": "2.0", "id": identifier, "method": method}
    if params is not None:
        message["params"] = params
    return message


def _call(identifier: int, tool: str, arguments: dict | None = None) -> dict:
    return _request(identifier, "tools/call", {"name": tool, "arguments": arguments or {}})


def _lines(*messages: dict) -> str:
    return "".join(json.dumps(message) + "\n" for message in messages)


def _replies(stdout: str) -> dict[int, dict]:
    replies = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    return {reply["id"]: reply for reply in replies}


def test_scripted_run_undoes_the_edit(notes: Path) -> None:
    ran = subprocess.run([str(notes)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[:2] == ["n1:buy milk", "n2:call Sam"]


def test_stdio_round_trip(notes: Path) -> None:
    stdin = _lines(
        _request(
            1,
            "initialize",
            {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "0"}},
        ),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _request(2, "tools/list"),
        _call(3, "note.add", {"text": "draft"}),
        _call(4, "note.edit", {"id": "n1", "text": "final"}),
        _call(5, "history.undo"),
        _call(6, "notes.list"),
        _call(7, "note.add", {"text": 3}),
        _call(8, "notes.clear"),
    )
    ran = subprocess.run([str(notes), "--mcp-stdio"], input=stdin, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    replies = _replies(ran.stdout)
    assert sorted(replies) == [1, 2, 3, 4, 5, 6, 7, 8], "notifications get no reply"
    assert replies[1]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[1]["result"]["serverInfo"] == {"name": "notes", "version": "1.0"}

    tools = {tool["name"]: tool for tool in replies[2]["result"]["tools"]}
    assert {
        "note.add",
        "note.edit",
        "note.remove",
        "notes.clear",
        "notes.list",
        "app.quit",
        "history.undo",
        "history.redo",
    } <= set(tools)
    add = tools["note.add"]["inputSchema"]
    assert add["type"] == "object" and add["additionalProperties"] is False
    assert add["required"] == ["text"] and add["properties"]["text"] == {
        "type": "string",
        "description": "The note's text.",
        "maxLength": 1000,
    }
    assert tools["notes.list"]["annotations"]["readOnlyHint"] is True
    assert tools["notes.clear"]["annotations"]["destructiveHint"] is True
    assert "confirmation" in tools["notes.clear"]["inputSchema"]["properties"]

    assert replies[3]["result"]["structuredContent"]["result"] == "n1"
    assert replies[4]["result"]["isError"] is False
    assert replies[5]["result"]["isError"] is False
    assert replies[6]["result"]["structuredContent"]["result"]["notes"] == [{"id": "n1", "text": "draft"}], (
        "undo restored the text"
    )
    assert replies[7]["result"]["isError"] is True and replies[7]["result"]["structuredContent"]["status"] == "rejected"
    asked = replies[8]["result"]["structuredContent"]
    assert asked["status"] == "needs-confirmation" and asked["token"]


def _wait_for(path: Path, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 20
    while not path.exists():
        assert process.poll() is None, process.stderr.read() if process.stderr else ""
        assert time.monotonic() < deadline, "the socket never appeared"
        time.sleep(0.02)


def _framed(path: Path, message: dict) -> dict:
    payload = json.dumps(message).encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(10)
        client.connect(str(path))
        client.sendall(struct.pack(">I", len(payload)) + payload)
        header = b""
        while len(header) < 4:
            chunk = client.recv(4 - len(header))
            assert chunk, "the server closed before replying"
            header += chunk
        (length,) = struct.unpack(">I", header)
        body = b""
        while len(body) < length:
            chunk = client.recv(length - len(body))
            assert chunk, "the reply was cut short"
            body += chunk
    return json.loads(body)


def test_socket_round_trip(notes: Path) -> None:
    # A short private directory: socket paths are limited to about 100 bytes.
    directory = Path(tempfile.mkdtemp(prefix="mcp"))
    os.chmod(directory, 0o700)
    endpoint = directory / "n.sock"
    server = subprocess.Popen(
        [str(notes), "--mcp-socket", str(endpoint)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        _wait_for(endpoint, server)
        relayed = subprocess.run(
            [str(notes), "--mcp-relay", str(endpoint)],
            input=_lines(_call(1, "note.add", {"text": "from the relay"}), _call(2, "notes.list")),
            capture_output=True,
            text=True,
            timeout=RUN_TIMEOUT,
        )
        assert relayed.returncode == 0, relayed.stderr
        replies = _replies(relayed.stdout)
        assert replies[2]["result"]["structuredContent"]["result"]["notes"] == [{"id": "n1", "text": "from the relay"}]

        if sys.platform != "win32":
            listed = _framed(endpoint, _request(3, "tools/list"))
            assert any(tool["name"] == "note.add" for tool in listed["result"]["tools"])
            stale = _framed(endpoint, _call(4, "note.add", {"text": "late", "expectRevision": 0}))
            assert stale["result"]["structuredContent"]["status"] == "stale"
            current = _framed(endpoint, _call(5, "note.add", {"text": "on time", "expectRevision": 1}))
            assert current["result"]["structuredContent"]["revision"] == 2

        quit_reply = _replies(
            subprocess.run(
                [str(notes), "--mcp-relay", str(endpoint)],
                input=_lines(_call(6, "app.quit")),
                capture_output=True,
                text=True,
                timeout=RUN_TIMEOUT,
            ).stdout
        )
        assert quit_reply[6]["result"]["isError"] is False
        assert server.wait(timeout=RUN_TIMEOUT) == 0
        assert not endpoint.exists(), "the server removes its socket"
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()
        shutil.rmtree(directory, ignore_errors=True)
