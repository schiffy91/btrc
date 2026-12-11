"""btrc-drive's command channel: verbs, the CUJ runner and both driver transports.

The stdlib command system is not merged yet, so these tests drive
`fixtures/driver_command_app.py`, a process that answers the same wire
contract. Each live test runs once over the Unix socket and once over
`tcp://127.0.0.1:<port>`, the transport Windows uses.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from src.devex.driver.btrc_drive import ManagedAppSession, StdioMcpServer
from src.devex.driver.command_channel import compare_step_journals, json_subset_matches, json_values_match
from src.devex.driver.cuj import load_journey, run_journey, validate_journey

REPO = Path(__file__).resolve().parents[3]
BTRC_DRIVE = REPO / "bin" / "btrc-drive"
FAKE_APP = REPO / "tests" / "unit" / "python" / "fixtures" / "driver_command_app.py"

TRANSPORTS = [
    pytest.param("unix", marks=pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no Unix domain sockets")),
    "tcp",
]

JOURNEY = """
name = "add and clear"
undo_check = true

[[step]]
name = "add"
command = "item.add"
arguments = { text = "item" }
input = [ { action = "click", role = "button", title = "Add" } ]
source = "BUTTON"
history = 1
label = "added"

[[step]]
assert = "query"
query = "item.list"
expect = { count = 1, items = ["item"] }

[[step]]
name = "zoom"
command = "view.zoom"
arguments = { level = 2.0 }

[[step]]
name = "clear"
command = "item.clear"
input = [ { action = "key", key = "backspace", modifiers = ["primary"] } ]
source = "SHORTCUT"

[[step]]
assert = "digest"
equals = "start"

[[step]]
assert = "digest"
differs = "added"

[[step]]
assert = "history"
dirty = true
count = 2
"""


def _entry(name: str, source: str, **args: Any) -> dict[str, Any]:
    return {"name": name, "args": args, "source": source}


@pytest.fixture
def fake_app(request: pytest.FixtureRequest) -> Iterator[ManagedAppSession]:
    transport, mode = request.param
    if transport == "unix" and not hasattr(socket, "AF_UNIX"):
        pytest.skip("no Unix domain sockets")
    session = ManagedAppSession(
        binary=sys.executable,
        args=[str(FAKE_APP)],
        use_lock=False,
        transport=transport,
        extra_env={"FAKE_APP_MODE": mode},
        startup_timeout=10.0,
    )
    session.start()
    # The driver serves one client at a time; hang up so the verbs under test can connect.
    assert session.client is not None
    session.client.close()
    try:
        yield session
    finally:
        session.cleanup()


def _drive(session: ManagedAppSession, *args: str, token: str | None = None) -> tuple[int, Any, str]:
    env = dict(os.environ)
    env.pop("BTRC_DRIVER_SOCK", None)
    env["BTRC_DRIVER_TOKEN"] = session.token if token is None else token
    proc = subprocess.run(
        [sys.executable, str(BTRC_DRIVE), args[0], "--socket", session.driver_endpoint, *args[1:]],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else None
    return proc.returncode, payload, proc.stderr


def _write_journey(tmp_path: Path, text: str = JOURNEY) -> Path:
    path = tmp_path / "journey.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _run(tmp_path: Path, transport: str, mode: str = "good") -> dict[str, Any]:
    journey = load_journey(_write_journey(tmp_path))
    journey["env"] = {"FAKE_APP_MODE": mode}
    return run_journey(
        journey,
        binary=sys.executable,
        extra_args=[str(FAKE_APP)],
        use_lock=False,
        transport=transport,
        timeout_sec=60.0,
        artifacts_dir=tmp_path / "artifacts",
        watchdog_fail=False,
    )


def test_paired_step_journals_match_and_report_each_wiring_fault() -> None:
    command_run = [_entry("item.add", "DRIVER", text="a")]
    assert compare_step_journals(command_run, [_entry("item.add", "BUTTON", text="a")], paired=True) == []
    assert (
        compare_step_journals(
            command_run, [_entry("item.add", "BUTTON", text="a")], paired=True, expect_source="button"
        )
        == []
    )

    bypass = compare_step_journals(command_run, [], paired=True)
    assert len(bypass) == 1 and "input run recorded no command" in bypass[0]

    driver_input = compare_step_journals(command_run, [_entry("item.add", "DRIVER", text="a")], paired=True)
    assert any("must not arrive as DRIVER" in p for p in driver_input)

    wrong_source = compare_step_journals(
        command_run, [_entry("item.add", "MENU", text="a")], paired=True, expect_source="BUTTON"
    )
    assert any("expected source BUTTON" in p for p in wrong_source)

    wrong_name = compare_step_journals(command_run, [_entry("item.remove", "BUTTON", text="a")], paired=True)
    assert any("input run ran item.remove" in p for p in wrong_name)

    extra = compare_step_journals(
        command_run, [_entry("item.add", "BUTTON", text="a"), _entry("item.add", "BUTTON", text="a")], paired=True
    )
    assert any("command run recorded 1 entries, input run 2" in p for p in extra)

    not_driver = compare_step_journals([_entry("item.add", "MENU", text="a")], [], paired=True)
    assert any("expected source DRIVER" in p for p in not_driver)


def test_step_journal_arguments_compare_exactly_or_within_tolerance() -> None:
    command_run = [_entry("clip.move", "DRIVER", beat=4.0)]
    dragged = [_entry("clip.move", "GESTURE", beat=3.98)]
    assert any("arguments differ" in p for p in compare_step_journals(command_run, dragged, paired=True))
    assert compare_step_journals(command_run, dragged, paired=True, tolerance=0.05) == []
    assert compare_step_journals(command_run, dragged, paired=True, compare_args=False) == []
    # An unpaired step ran the command in both runs, so DRIVER is fine in both.
    assert compare_step_journals(command_run, list(command_run), paired=False) == []


def test_json_matching_helpers() -> None:
    assert json_values_match({"a": [1, 2.0]}, {"a": [1, 2]})
    assert not json_values_match(True, 1)
    assert not json_values_match({"a": 1}, {"a": 1, "b": 2})
    assert json_subset_matches({"count": 2}, {"count": 2, "items": ["x", "y"]})
    assert json_subset_matches({"nested": {"a": 1}}, {"nested": {"a": 1, "b": 2}})
    assert not json_subset_matches({"count": 2}, {"items": []})


def test_journey_shape_errors_fail_before_any_app_starts(tmp_path: Path) -> None:
    journey = {
        "name": "typos",
        "retries": 2,
        "step": [
            {"command": "item.add", "argumnets": {}},
            {"assert": "digest", "equals": "later"},
            {"assert": "query", "query": "item.list"},
            {"assert": "history"},
            {"input": []},
            {"label": "later", "action": "wait", "ms": 1},
            {"what": "nothing"},
        ],
    }
    errors = validate_journey(journey)
    assert "unknown journey key 'retries'" in errors
    assert "step 0: unknown key 'argumnets'" in errors
    assert "step 1: label 'later' is not set by an earlier step" in errors
    assert "step 2: a query assertion needs 'expect'" in errors
    assert "step 3: a history assertion checks 'dirty', 'count' or both" in errors
    assert "step 4: 'input' is empty" in errors
    assert "step 6: a step has 'command', 'input', 'assert' or 'action'" in errors

    report = run_journey(journey, binary=str(tmp_path / "missing-binary"), use_lock=False)
    assert report["verdict"] == "FAIL" and report["passes"] == {}
    assert validate_journey(load_journey(_write_journey(tmp_path))) == []


@pytest.mark.parametrize("fake_app", [(t, "good") for t in ("unix", "tcp")], indirect=True)
def test_channel_verbs_drive_commands_queries_undo_and_journal(fake_app: ManagedAppSession) -> None:
    if fake_app.driver_endpoint.startswith("tcp://"):
        assert fake_app.token, "a TCP session gets a per-run token"
    else:
        assert fake_app.token == ""

    code, listing, _ = _drive(fake_app, "commands")
    assert code == 0
    assert [c["name"] for c in listing["commands"]] == ["item.add", "item.clear", "view.zoom"]
    assert [q["name"] for q in listing["queries"]] == ["item.list", "undo"]

    code, start, _ = _drive(fake_app, "digest")
    assert code == 0 and start["revision"] == 0

    code, reply, _ = _drive(fake_app, "command", "item.add", '{"text": "a"}')
    assert code == 0 and reply["outcome"] == "done" and reply["revision"] == 1

    code, reply, _ = _drive(fake_app, "command", "item.add", '{"text": 3}')
    assert code == 1 and reply["outcome"] == "rejected"

    code, reply, _ = _drive(fake_app, "command", "item.add", '{"text": "b"}', "--expect-revision", "0")
    assert code == 1 and reply["outcome"] == "stale" and reply["revision"] == 1

    code, reply, _ = _drive(fake_app, "query", "item.list")
    assert code == 0 and reply["result"] == {"items": ["a"], "count": 1}

    code, reply, _ = _drive(fake_app, "revision")
    assert code == 0 and (reply["revision"], reply["position"]) == (1, 1)

    code, history, _ = _drive(fake_app, "history")
    assert code == 0 and len(history["steps"]) == 1 and history["dirty"] is True

    code, reply, _ = _drive(fake_app, "undo")
    assert code == 0 and reply["outcome"] == "done"
    code, after_undo, _ = _drive(fake_app, "digest")
    assert after_undo["digest"] == start["digest"]
    code, reply, _ = _drive(fake_app, "undo")
    assert code == 1 and reply["outcome"] == "rejected"
    code, reply, _ = _drive(fake_app, "redo")
    assert code == 0 and reply["outcome"] == "done"

    code, journal, _ = _drive(fake_app, "journal")
    assert code == 0
    assert [(e["name"], e["source"]) for e in journal["entries"]] == [
        ("item.add", "DRIVER"),
        ("item.add", "DRIVER"),
        ("history.undo", "DRIVER"),
        ("history.redo", "DRIVER"),
    ]
    assert journal["entries"][1]["outcome"] == "rejected"
    code, tail, _ = _drive(fake_app, "journal", "--since", "3")
    assert [e["seq"] for e in tail["entries"]] == [3] and tail["next"] == 4


@pytest.mark.parametrize("fake_app", [("tcp", "good")], indirect=True)
def test_tcp_driver_refuses_requests_without_the_run_token(fake_app: ManagedAppSession) -> None:
    code, _reply, err = _drive(fake_app, "commands", token="")
    assert code == 1 and "driver token missing or wrong" in err
    code, _reply, err = _drive(fake_app, "digest", token="not-the-token")
    assert code == 1 and "driver token missing or wrong" in err


@pytest.mark.parametrize("fake_app", [(t, "no-commands") for t in ("unix", "tcp")], indirect=True)
def test_app_without_a_command_channel_gets_a_clear_error(fake_app: ManagedAppSession) -> None:
    code, _reply, err = _drive(fake_app, "commands")
    assert code == 1
    assert "has no command channel" in err and "UIAppDriver.attachCommands" in err


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_cuj_runner_matches_command_and_input_journals(tmp_path: Path, transport: str) -> None:
    report = _run(tmp_path, transport)
    assert report["failures"] == []
    assert report["verdict"] == "PASS"
    assert set(report["passes"]) == {"commands", "input"}
    rows = {row["step"]: row for row in report["equivalence"]}
    assert set(rows) == {"add", "zoom", "clear"}
    assert all(row["matched"] for row in rows.values())
    assert [e["source"] for e in rows["add"]["commands_run"]] == ["DRIVER"]
    assert [e["source"] for e in rows["add"]["input_run"]] == ["BUTTON"]
    assert [e["source"] for e in rows["clear"]["input_run"]] == ["SHORTCUT"]
    # The zoom step has no input form, so both runs invoked it through the driver.
    assert [e["source"] for e in rows["zoom"]["input_run"]] == ["DRIVER"]
    add_step = report["passes"]["input"]["steps"][0]
    assert add_step["via"] == "input" and add_step["history_added"] == 1
    assert add_step["digest_before"] != add_step["digest_after"]


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("bypass", "input run recorded no command"),
        ("wrong-args", "arguments differ"),
        ("bad-undo", "undo did not restore the digest from before the step"),
        ("no-commands", "has no command channel"),
    ],
)
def test_cuj_runner_reports_miswired_controls(tmp_path: Path, mode: str, expected: str) -> None:
    report = _run(tmp_path, "tcp", mode)
    assert report["verdict"] == "FAIL"
    assert any(expected in failure for failure in report["failures"]), report["failures"]


def test_cuj_command_line_runs_one_pass_or_both(tmp_path: Path) -> None:
    journey = _write_journey(tmp_path)
    report_path = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(BTRC_DRIVE),
            "cuj",
            str(journey),
            "--binary",
            sys.executable,
            "--no-lock",
            "--transport",
            "tcp",
            "--no-watchdog-fail",
            "--report",
            str(report_path),
            "--args",
            str(FAKE_APP),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("PASS: add and clear commands=PASS input=PASS matched=3/3")
    assert json.loads(report_path.read_text(encoding="utf-8"))["verdict"] == "PASS"

    only_input = run_journey(
        load_journey(journey),
        binary=sys.executable,
        extra_args=[str(FAKE_APP)],
        passes=("input",),
        use_lock=False,
        transport="tcp",
    )
    assert only_input["verdict"] == "PASS" and only_input["equivalence"] == []


@pytest.mark.parametrize("fake_app", [("tcp", "good")], indirect=True)
def test_mcp_server_lists_and_calls_the_apps_commands(
    fake_app: ManagedAppSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BTRC_DRIVER_TOKEN", fake_app.token)
    server = StdioMcpServer(socket_path=fake_app.driver_endpoint)

    def call(name: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        reply = server.handle_message(
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        )
        assert reply is not None
        return reply["result"]["isError"], json.loads(reply["result"]["content"][0]["text"])

    listed = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert listed is not None
    tools = {tool["name"]: tool for tool in listed["result"]["tools"]}
    for own in ("click", "commands", "command", "query", "undo", "redo", "history", "digest", "revision", "journal"):
        assert own in tools
    assert tools["item.add"]["inputSchema"]["required"] == ["text"]
    assert tools["item.add"]["annotations"] == {"readOnlyHint": False}
    assert tools["item.list"]["annotations"] == {"readOnlyHint": True}
    assert tools["app.undo"]["description"] == "Collides with btrc-drive's own tool."

    is_error, result = call("item.add", {"text": "via-mcp"})
    assert not is_error and result["outcome"] == "done"
    is_error, result = call("item.add", {})
    assert is_error and result["outcome"] == "rejected"
    is_error, result = call("item.list", {})
    assert not is_error and result["result"]["items"] == ["via-mcp"]
    is_error, result = call("command", {"name": "item.clear"})
    assert not is_error and result["outcome"] == "done"
    is_error, result = call("undo", {})
    assert not is_error and result["outcome"] == "done"
    is_error, result = call("journal", {"since": 0})
    assert [(e["name"], e["source"]) for e in result["entries"]][-2:] == [
        ("item.clear", "DRIVER"),
        ("history.undo", "DRIVER"),
    ]
    assert server._attached_client is not None
    server._attached_client.close()
