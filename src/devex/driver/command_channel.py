"""The command channel of a live btrc app, as btrc-drive sees it.

`Library.Core.Commands` gives every user action a named command, one undo
history and a journal of invocations. An app that calls
`UIAppDriver.attachCommands(commands)` answers the methods below on its driver
endpoint (a Unix socket, or `tcp://127.0.0.1:<port>` on Windows), next to the
input verbs. This module is the client half of that contract. It never imports
the stdlib module; the wire format is documented in `docs/devex/drive.md`.

Every method rides the driver's request envelope
`{"id", "method", "params", "token"?}` and its reply envelope
`{"id", "ok", "error"?}`; the fields below sit beside `ok`.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Protocol

COMMAND_KINDS = ("EDIT", "VIEW", "ACTION", "DESTRUCTIVE", "QUERY")
"""`CommandSpec` kinds, as the `commands` method spells them."""

OUTCOMES = ("done", "rejected", "stale", "needs-confirmation", "pending", "failed")
"""`CommandOutcome` cases, as the `command`, `undo` and `redo` methods spell them."""

DRIVER_SOURCE = "DRIVER"
"""The `CommandSource` that the app records for invocations arriving over the driver."""


class DriverCaller(Protocol):
    """Anything with `AppDriverClient.call`'s signature."""

    def call(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> dict[str, Any]:
        """Send one request and return the decoded reply."""
        ...


class CommandChannelError(RuntimeError):
    """The app rejected a command-channel request, or answered in an unexpected shape."""


class CommandChannelUnavailable(CommandChannelError):
    """The app answers the driver but has no command channel attached."""


@dataclass(frozen=True)
class CommandSpecView:
    """One entry of the app's `commands` listing."""

    name: str
    kind: str
    raw: dict[str, Any]

    @property
    def is_query(self) -> bool:
        """True for `QUERY` specs, which the `query` method runs."""
        return self.kind == "QUERY"


class CommandChannel:
    """Calls the command-channel methods of one live app through a driver client."""

    def __init__(self, client: DriverCaller, *, timeout: float | None = None) -> None:
        self._client = client
        self._timeout = timeout

    def _call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        reply = self._client.call(method, params or {}, timeout=self._timeout)
        if not isinstance(reply, dict):
            raise CommandChannelError(f"{method}: reply is not a JSON object: {reply!r}")
        if not reply.get("ok", False):
            error = str(reply.get("error", "request failed"))
            if "unknown driver method" in error or "Method not found" in error:
                raise CommandChannelUnavailable(
                    f"the app does not answer '{method}': it has no command channel "
                    "(the app never called UIAppDriver.attachCommands)"
                )
            raise CommandChannelError(f"{method}: {error}")
        return reply

    def specs(self) -> list[CommandSpecView]:
        """Every registered command and query, in the app's order."""
        reply = self._call("commands")
        entries = reply.get("commands")
        if not isinstance(entries, list):
            raise CommandChannelError("commands: reply has no 'commands' list")
        specs: list[CommandSpecView] = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                raise CommandChannelError(f"commands: malformed entry {entry!r}")
            kind = str(entry.get("kind", "")).upper()
            if kind not in COMMAND_KINDS:
                raise CommandChannelError(f"commands: {entry['name']} has unknown kind {entry.get('kind')!r}")
            specs.append(CommandSpecView(entry["name"], kind, entry))
        return specs

    def listing(self) -> dict[str, list[dict[str, Any]]]:
        """The `commands` listing split into commands and queries."""
        specs = self.specs()
        return {"commands": [s.raw for s in specs if not s.is_query], "queries": [s.raw for s in specs if s.is_query]}

    def invoke(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        expect_revision: int | None = None,
        confirm: str | None = None,
    ) -> dict[str, Any]:
        """Invoke a command; the reply carries `outcome`, `revision` and the case's fields."""
        params: dict[str, Any] = {"name": name, "arguments": arguments or {}}
        if expect_revision is not None:
            params["expectRevision"] = int(expect_revision)
        if confirm is not None:
            params["confirm"] = confirm
        return _checked_outcome("command", self._call("command", params))

    def query(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run a query; the reply carries `result` and the unchanged `revision`."""
        reply = self._call("query", {"name": name, "arguments": arguments or {}})
        if "result" not in reply:
            raise CommandChannelError(f"query {name}: reply has no 'result'")
        return reply

    def undo(self) -> dict[str, Any]:
        """Undo one history step."""
        return _checked_outcome("undo", self._call("undo"))

    def redo(self) -> dict[str, Any]:
        """Redo one history step."""
        return _checked_outcome("redo", self._call("redo"))

    def history(self) -> dict[str, Any]:
        """History steps, the current position, the save point and the dirty flag."""
        reply = self._call("history")
        if not isinstance(reply.get("steps"), list):
            raise CommandChannelError("history: reply has no 'steps' list")
        return reply

    def digest(self) -> dict[str, Any]:
        """The document digest and revision."""
        reply = self._call("digest")
        if not isinstance(reply.get("digest"), str):
            raise CommandChannelError("digest: reply has no 'digest' string")
        return reply

    def revision(self) -> dict[str, Any]:
        """The document revision and history position."""
        reply = self._call("revision")
        if not isinstance(reply.get("revision"), int):
            raise CommandChannelError("revision: reply has no integer 'revision'")
        return reply

    def journal(self, since: int = 0) -> dict[str, Any]:
        """Journal entries with `seq >= since`, and `next`, the seq the next entry will get."""
        reply = self._call("journal", {"since": int(since)})
        entries = reply.get("entries")
        if not isinstance(entries, list) or not isinstance(reply.get("next"), int):
            raise CommandChannelError("journal: reply needs an 'entries' list and an integer 'next'")
        return reply


def _checked_outcome(method: str, reply: dict[str, Any]) -> dict[str, Any]:
    outcome = reply.get("outcome")
    if outcome not in OUTCOMES:
        raise CommandChannelError(f"{method}: unknown outcome {outcome!r}")
    return reply


def outcome_is_done(reply: dict[str, Any]) -> bool:
    """True when a `command`, `undo` or `redo` reply finished with `done`."""
    return reply.get("outcome") == "done"


def outcome_summary(reply: dict[str, Any]) -> str:
    """One line describing a non-`done` outcome for failure messages."""
    outcome = str(reply.get("outcome"))
    detail = reply.get("reason") or reply.get("message") or reply.get("summary") or reply.get("job")
    if outcome == "stale":
        detail = f"document is at revision {reply.get('revision')}"
    return f"{outcome}: {detail}" if detail else outcome


# ---------------------------------------------------------------------------
# Comparing what two runs of one journey recorded
# ---------------------------------------------------------------------------


def json_values_match(expected: Any, actual: Any, *, tolerance: float = 0.0) -> bool:
    """Exact JSON equality, except that numbers may differ by at most `tolerance`."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if tolerance <= 0.0:
            return expected == actual
        return math.isclose(float(expected), float(actual), rel_tol=0.0, abs_tol=tolerance)
    if isinstance(expected, dict) and isinstance(actual, dict):
        if expected.keys() != actual.keys():
            return False
        return all(json_values_match(expected[k], actual[k], tolerance=tolerance) for k in expected)
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return False
        return all(json_values_match(e, a, tolerance=tolerance) for e, a in zip(expected, actual, strict=True))
    return expected == actual


def json_subset_matches(expected: Any, actual: Any) -> bool:
    """True when every key in an `expect` object is present in `actual` with a matching value."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(k in actual and json_subset_matches(v, actual[k]) for k, v in expected.items())
    return json_values_match(expected, actual)


def _entry_line(entry: dict[str, Any]) -> str:
    args = json.dumps(entry.get("args", {}), sort_keys=True, separators=(",", ":"))
    return f"{entry.get('name')} {args} from {entry.get('source')}"


def compare_step_journals(
    command_entries: list[dict[str, Any]],
    input_entries: list[dict[str, Any]],
    *,
    paired: bool,
    expect_source: str | None = None,
    compare_args: bool = True,
    tolerance: float = 0.0,
) -> list[str]:
    """Problems between the journal entries one step produced in the command run and the input run.

    The two runs must record the same command names and arguments in the same
    order. A paired step (one with both a command and an input form) also has
    its sources checked: every entry of the command run comes from `DRIVER`,
    no entry of the input run does, and the input run uses `expect_source`
    when the journey names one. An unpaired step did the same thing in both
    runs, so only the names and arguments are compared.
    """
    problems: list[str] = []
    if paired:
        for entry in command_entries:
            if entry.get("source") != DRIVER_SOURCE:
                problems.append(f"command run recorded {_entry_line(entry)}, expected source {DRIVER_SOURCE}")
        if command_entries and not input_entries:
            problems.append(
                "input run recorded no command; the control changed state outside the command system "
                "or is not wired to one"
            )
        for entry in input_entries:
            source = entry.get("source")
            if source == DRIVER_SOURCE:
                problems.append(f"input run recorded {_entry_line(entry)}; real input must not arrive as DRIVER")
            elif expect_source is not None and str(source).upper() != expect_source.upper():
                problems.append(f"input run recorded {_entry_line(entry)}, expected source {expect_source.upper()}")
    if len(command_entries) != len(input_entries):
        if not (paired and command_entries and not input_entries):
            problems.append(
                f"command run recorded {len(command_entries)} entries, input run {len(input_entries)}: "
                f"[{'; '.join(_entry_line(e) for e in command_entries)}] vs "
                f"[{'; '.join(_entry_line(e) for e in input_entries)}]"
            )
        return problems
    for index, (a, b) in enumerate(zip(command_entries, input_entries, strict=True)):
        if a.get("name") != b.get("name"):
            problems.append(f"entry {index}: command run ran {a.get('name')}, input run ran {b.get('name')}")
            continue
        if compare_args and not json_values_match(a.get("args", {}), b.get("args", {}), tolerance=tolerance):
            problems.append(f"entry {index}: arguments differ: {_entry_line(a)} vs {_entry_line(b)}")
        if "outcome" in a and "outcome" in b and a["outcome"] != b["outcome"]:
            problems.append(
                f"entry {index}: outcome {a['outcome']} in the command run, {b['outcome']} in the input run"
            )
    return problems
