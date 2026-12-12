"""Run one CUJ twice, through commands and through real input, and compare the journals.

A journey is a TOML (or JSON) file with a list of steps. An action step names a
command with its arguments and the input that triggers the same command in the
UI: a click on the bound button, a shortcut, a drag. The runner starts the app,
plays every action step through `command` and records what the command journal
gained; then it starts the app again, plays the same steps through the input
form and records again. The two journals must hold the same commands with the
same arguments, from `DRIVER` in the first run and from a UI source in the
second. That proves the control is wired to the command rather than to a side
path. The journey format is documented in `docs/devex/drive.md`.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

from src.devex.driver.btrc_drive import (
    AppDriverClient,
    ManagedAppSession,
    execute_driver_step,
    finish_session,
    step_action_and_params,
)
from src.devex.driver.command_channel import (
    CommandChannel,
    CommandChannelError,
    compare_step_journals,
    json_subset_matches,
    outcome_is_done,
    outcome_summary,
)

PASSES = ("commands", "input")
"""The two runs of a journey, in the order they run."""

_JOURNEY_KEYS = frozenset(
    {
        "name",
        "args",
        "env",
        "timeout_sec",
        "budgets",
        "undo_check",
        "settle_ms",
        "step",
        "steps",
        "foreground",
        "metal_debug",
        "watchdog_fail",
    }
)
_ACTION_KEYS = frozenset(
    {
        "name",
        "command",
        "arguments",
        "input",
        "source",
        "compare_args",
        "args_tolerance",
        "undo_check",
        "history",
        "label",
        "settle_ms",
    }
)
_ASSERT_KEYS = frozenset(
    {"name", "assert", "query", "arguments", "expect", "equals", "differs", "dirty", "count", "label"}
)
_ASSERT_KINDS = ("query", "digest", "revision", "history")
_INPUT_SETTLE_FLOOR_SEC = 2.0


def load_journey(path: str | Path) -> dict[str, Any]:
    """Read a journey from TOML, or from JSON when the file ends in `.json`."""
    source = Path(path)
    if source.suffix == ".json":
        data = json.loads(source.read_text(encoding="utf-8"))
    else:
        with source.open("rb") as handle:
            data = tomllib.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{source}: a journey is a table")
    data.setdefault("name", source.stem)
    return data


def journey_steps(journey: dict[str, Any]) -> list[dict[str, Any]]:
    """The steps of a journey: `[[step]]` tables in TOML, a `steps` list in JSON."""
    steps = journey.get("steps", journey.get("step", []))
    return steps if isinstance(steps, list) else []


def step_kind(step: dict[str, Any]) -> str:
    """`assert`, `action` (a command, an input form or both) or `driver` (a plain driver step)."""
    if "assert" in step:
        return "assert"
    if "command" in step or "input" in step:
        return "action"
    return "driver"


def _step_label(step: dict[str, Any], index: int) -> str:
    return str(step.get("name") or step.get("command") or step.get("assert") or step.get("action") or index)


def validate_journey(journey: dict[str, Any]) -> list[str]:
    """Every problem in a journey's shape, so a typo fails before any app starts."""
    errors = [f"unknown journey key '{key}'" for key in sorted(set(journey) - _JOURNEY_KEYS)]
    steps = journey_steps(journey)
    if not steps:
        errors.append("the journey has no steps")
    labels = {"start"}
    for index, step in enumerate(steps):
        where = f"step {index}"
        if not isinstance(step, dict):
            errors.append(f"{where}: a step is a table")
            continue
        kind = step_kind(step)
        if kind == "action":
            errors.extend(f"{where}: unknown key '{key}'" for key in sorted(set(step) - _ACTION_KEYS))
            if "command" in step and not isinstance(step["command"], str):
                errors.append(f"{where}: 'command' is a command name")
            if not isinstance(step.get("arguments", {}), dict):
                errors.append(f"{where}: 'arguments' is a table")
            inputs = step.get("input", [])
            if not isinstance(inputs, list) or not all(isinstance(i, dict) and "action" in i for i in inputs):
                errors.append(f"{where}: 'input' is a list of driver actions, each with an 'action'")
            if "input" in step and not inputs:
                errors.append(f"{where}: 'input' is empty")
            history = step.get("history")
            if history is not None and (not isinstance(history, int) or isinstance(history, bool) or history < 0):
                errors.append(f"{where}: 'history' is a count of history steps")
        elif kind == "assert":
            errors.extend(f"{where}: unknown key '{key}'" for key in sorted(set(step) - _ASSERT_KEYS))
            assertion = step.get("assert")
            if assertion not in _ASSERT_KINDS:
                errors.append(f"{where}: 'assert' is one of {', '.join(_ASSERT_KINDS)}")
            elif assertion == "query":
                if not isinstance(step.get("query"), str):
                    errors.append(f"{where}: a query assertion names its 'query'")
                if "expect" not in step:
                    errors.append(f"{where}: a query assertion needs 'expect'")
            elif assertion in ("digest", "revision"):
                refs = [step[k] for k in ("equals", "differs") if k in step]
                if len(refs) != 1:
                    errors.append(f"{where}: a {assertion} assertion takes exactly one of 'equals' or 'differs'")
                elif refs[0] not in labels:
                    errors.append(f"{where}: label '{refs[0]}' is not set by an earlier step")
            elif "dirty" not in step and "count" not in step:
                errors.append(f"{where}: a history assertion checks 'dirty', 'count' or both")
        elif not (step.get("action") or step.get("method")):
            errors.append(f"{where}: a step has 'command', 'input', 'assert' or 'action'")
        if "label" in step:
            labels.add(str(step["label"]))
    return errors


def _snapshot(channel: CommandChannel) -> dict[str, Any]:
    digest = channel.digest()
    return {"digest": digest["digest"], "revision": channel.revision()["revision"]}


def _run_assert(
    channel: CommandChannel, step: dict[str, Any], snapshots: dict[str, dict[str, Any]], label: str
) -> tuple[dict[str, Any], str | None]:
    assertion = step["assert"]
    record: dict[str, Any] = {"step": label, "assert": assertion}
    failure: str | None = None
    if assertion == "query":
        before = channel.revision()["revision"]
        reply = channel.query(step["query"], step.get("arguments", {}))
        after = channel.revision()["revision"]
        record["result"] = reply["result"]
        if not json_subset_matches(step["expect"], reply["result"]):
            failure = f"step {label}: {step['query']} returned {json.dumps(reply['result'])}, expected {json.dumps(step['expect'])}"
        elif after != before:
            failure = f"step {label}: query {step['query']} moved the revision from {before} to {after}"
    elif assertion in ("digest", "revision"):
        now = _snapshot(channel)
        field = "digest" if assertion == "digest" else "revision"
        want_equal = "equals" in step
        reference = snapshots[str(step["equals" if want_equal else "differs"])]
        record["value"] = now[field]
        record["reference"] = reference[field]
        if (now[field] == reference[field]) != want_equal:
            relation = "equal" if want_equal else "differ from"
            failure = f"step {label}: {field} {now[field]} does not {relation} '{step.get('equals', step.get('differs'))}' ({reference[field]})"
    else:
        history = channel.history()
        record["history"] = {k: history.get(k) for k in ("position", "savedPosition", "dirty")}
        record["history"]["count"] = len(history["steps"])
        if "dirty" in step and bool(history.get("dirty")) != bool(step["dirty"]):
            failure = f"step {label}: dirty is {history.get('dirty')}, expected {step['dirty']}"
        elif "count" in step and len(history["steps"]) != int(step["count"]):
            failure = f"step {label}: history has {len(history['steps'])} steps, expected {step['count']}"
    record["ok"] = failure is None
    return record, failure


def _collect_entries(
    channel: CommandChannel, cursor: int, *, expected: int | None, settle_ms: float
) -> tuple[list[dict[str, Any]], int]:
    """Journal entries since `cursor`, waiting for asynchronous input to reach the dispatcher."""
    settle = max(0.0, settle_ms / 1000.0)
    if expected is None:
        time.sleep(settle)
        reply = channel.journal(cursor)
        return list(reply["entries"]), int(reply["next"])
    deadline = time.monotonic() + max(settle, _INPUT_SETTLE_FLOOR_SEC)
    while True:
        reply = channel.journal(cursor)
        if len(reply["entries"]) >= expected or time.monotonic() >= deadline:
            return list(reply["entries"]), int(reply["next"])
        time.sleep(0.02)


def _run_action(
    channel: CommandChannel,
    client: AppDriverClient,
    step: dict[str, Any],
    *,
    mode: str,
    label: str,
    index: int,
    artifacts_dir: Path,
    timeout: float,
    cursor: int,
    undo_check: bool,
    settle_ms: float,
    expected_entries: int | None,
) -> tuple[dict[str, Any], list[str], int]:
    failures: list[str] = []
    record: dict[str, Any] = {"step": label, "mode": mode}
    before = channel.digest()["digest"] if undo_check else None
    history_before = len(channel.history()["steps"]) if "history" in step else None

    use_command = "command" in step and (mode == "commands" or "input" not in step)
    if use_command:
        reply = channel.invoke(step["command"], step.get("arguments", {}))
        record["via"] = "command"
        record["outcome"] = reply
        if not outcome_is_done(reply):
            failures.append(f"step {label}: {step['command']} {outcome_summary(reply)}")
    else:
        record["via"] = "input"
        record["input"] = []
        for offset, raw in enumerate(step["input"]):
            action, params = step_action_and_params(raw)
            sub, failure, _visual = execute_driver_step(
                client,
                action,
                params,
                label=f"{label}/{action}",
                index=index * 100 + offset,
                artifacts_dir=artifacts_dir,
                timeout=timeout,
            )
            record["input"].append(sub)
            if failure is not None:
                failures.append(failure)

    entries, cursor = _collect_entries(
        channel,
        cursor,
        expected=None if use_command else (1 if expected_entries is None else expected_entries),
        settle_ms=float(step.get("settle_ms", settle_ms)),
    )
    record["entries"] = entries

    if history_before is not None:
        added = len(channel.history()["steps"]) - history_before
        record["history_added"] = added
        if added != int(step["history"]):
            failures.append(f"step {label}: added {added} history steps, expected {step['history']}")

    if undo_check:
        after = channel.digest()["digest"]
        record["digest_before"] = before
        record["digest_after"] = after
        if after != before:
            undone = channel.undo()
            if not outcome_is_done(undone):
                failures.append(f"step {label}: undo {outcome_summary(undone)}")
            elif channel.digest()["digest"] != before:
                failures.append(f"step {label}: undo did not restore the digest from before the step")
            redone = channel.redo()
            if not outcome_is_done(redone):
                failures.append(f"step {label}: redo {outcome_summary(redone)}")
            elif channel.digest()["digest"] != after:
                failures.append(f"step {label}: redo did not restore the digest from after the step")
        cursor = int(channel.journal(cursor)["next"])

    record["ok"] = not failures
    return record, failures, cursor


def _run_pass(
    journey: dict[str, Any],
    mode: str,
    *,
    binary: str,
    extra_args: list[str],
    artifacts_dir: Path,
    timeout_sec: float,
    use_lock: bool,
    transport: str,
    foreground: bool,
    watchdog_fail: bool,
    metal_debug: bool,
    expected_entries: dict[int, int] | None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    steps = journey_steps(journey)
    session = ManagedAppSession(
        binary=binary,
        args=[*[str(a) for a in journey.get("args", [])], *extra_args],
        foreground=foreground,
        watchdog_fail=watchdog_fail,
        metal_debug=metal_debug,
        use_lock=use_lock,
        transport=transport,
        extra_env={str(k): str(v) for k, v in journey.get("env", {}).items()},
        startup_timeout=min(20.0, timeout_sec),
    )
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    failures: list[str] = []
    entries_by_step: dict[int, list[dict[str, Any]]] = {}
    live_telemetry: dict[str, Any] = {}
    sent_quit = False
    deadline = t0 + timeout_sec
    journey_undo = bool(journey.get("undo_check", False))
    journey_settle = float(journey.get("settle_ms", 0.0))
    try:
        session.start()
        assert session.client is not None
        channel = CommandChannel(session.client)
        specs = {spec.name: spec for spec in channel.specs()}
        for index, step in enumerate(steps):
            name = step.get("command") if step_kind(step) == "action" else None
            if name is not None and (name not in specs or specs[name].is_query):
                failures.append(f"step {_step_label(step, index)}: the app has no command '{name}'")
            query = step.get("query") if step.get("assert") == "query" else None
            if query is not None and (query not in specs or not specs[query].is_query):
                failures.append(f"step {_step_label(step, index)}: the app has no query '{query}'")
        if failures:
            raise CommandChannelError("the journey names commands the app does not register")

        snapshots = {"start": _snapshot(channel)}
        cursor = int(channel.journal(0)["next"])
        for index, step in enumerate(steps):
            remaining = deadline - time.monotonic()
            label = _step_label(step, index)
            if remaining <= 0:
                failures.append(f"journey timed out at step {label}")
                break
            kind = step_kind(step)
            if kind == "assert":
                record, failure = _run_assert(channel, step, snapshots, label)
                if failure is not None:
                    failures.append(failure)
            elif kind == "action":
                record, step_failures, cursor = _run_action(
                    channel,
                    session.client,
                    step,
                    mode=mode,
                    label=label,
                    index=index,
                    artifacts_dir=artifacts_dir,
                    timeout=remaining,
                    cursor=cursor,
                    undo_check=bool(step.get("undo_check", journey_undo)),
                    settle_ms=journey_settle,
                    expected_entries=None if expected_entries is None else expected_entries.get(index),
                )
                entries_by_step[index] = record["entries"]
                failures.extend(step_failures)
            else:
                action, params = step_action_and_params(step)
                record, failure, _visual = execute_driver_step(
                    session.client,
                    action,
                    params,
                    label=label,
                    index=index,
                    artifacts_dir=artifacts_dir,
                    timeout=remaining,
                )
                if failure is not None:
                    failures.append(failure)
                response = record.get("response")
                if action == "telemetry" and record["ok"] and isinstance(response, dict):
                    if isinstance(response.get("telemetry"), dict):
                        live_telemetry = response["telemetry"]
                if action == "quit" and response is not None:
                    sent_quit = True
            records.append(record)
            if "label" in step and not sent_quit:
                snapshots[str(step["label"])] = _snapshot(channel)
    except CommandChannelError as exc:
        if not failures:
            failures.append(str(exc))
    except Exception as exc:
        failures.append(f"driver session failed: {exc}")
    finally:
        exit_code, telemetry, budget_failures = finish_session(
            session, live_telemetry=live_telemetry, sent_quit=sent_quit, budgets=journey.get("budgets")
        )
        failures.extend(budget_failures)
        result = {
            "pass": mode,
            "passed": not failures,
            "exit_code": exit_code,
            "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "telemetry": telemetry,
            "steps": records,
            "entries": {str(k): v for k, v in entries_by_step.items()},
            "failures": failures,
            "stdout": session.stdout_text,
            "stderr": session.stderr_text,
        }
        session.cleanup()
    return result


def _run_passes(
    journey: dict[str, Any],
    passes: tuple[str, ...],
    pass_results: dict[str, dict[str, Any]],
    failures: list[str],
    *,
    work_root: Path,
    **session: Any,
) -> None:
    for mode in (p for p in PASSES if p in passes):
        expected = None
        if mode == "input" and "commands" in pass_results:
            expected = {int(k): len(v) for k, v in pass_results["commands"]["entries"].items()}
        result = _run_pass(journey, mode, artifacts_dir=work_root / mode, expected_entries=expected, **session)
        pass_results[mode] = result
        failures.extend(f"{mode} run: {f}" for f in result["failures"])


def run_journey(
    journey: dict[str, Any],
    *,
    binary: str,
    extra_args: list[str] | None = None,
    passes: tuple[str, ...] = PASSES,
    report_path: str | Path | None = None,
    artifacts_dir: str | Path | None = None,
    timeout_sec: float | None = None,
    use_lock: bool = True,
    transport: str = "auto",
    foreground: bool | None = None,
    watchdog_fail: bool | None = None,
    metal_debug: bool | None = None,
) -> dict[str, Any]:
    """Run a journey through each pass in `passes` and compare the journals when both ran.

    Each pass starts the app fresh, so both begin from the same document. The
    command pass runs first; the input pass then waits, per step, until the
    journal holds as many new entries as the command pass recorded, or two
    seconds (or the step's `settle_ms`) pass.
    """
    t0 = time.monotonic()
    name = str(journey.get("name", Path(binary).name))
    unknown = [p for p in passes if p not in PASSES]
    errors = validate_journey(journey) + [f"unknown pass '{p}'" for p in unknown]
    art_root = Path(artifacts_dir) if artifacts_dir is not None else None
    pass_results: dict[str, dict[str, Any]] = {}
    equivalence: list[dict[str, Any]] = []
    failures: list[str] = list(errors)

    work_root = art_root if art_root is not None else Path(tempfile.mkdtemp(prefix="btrc-drive-cuj-"))
    try:
        if not errors:
            _run_passes(
                journey,
                passes,
                pass_results,
                failures,
                binary=binary,
                extra_args=list(extra_args or []),
                work_root=work_root,
                timeout_sec=float(timeout_sec if timeout_sec is not None else journey.get("timeout_sec", 90.0)),
                use_lock=use_lock,
                transport=transport,
                foreground=bool(foreground if foreground is not None else journey.get("foreground", False)),
                watchdog_fail=bool(watchdog_fail if watchdog_fail is not None else journey.get("watchdog_fail", True)),
                metal_debug=bool(metal_debug if metal_debug is not None else journey.get("metal_debug", False)),
            )
    finally:
        if art_root is None:
            shutil.rmtree(work_root, ignore_errors=True)

    if "commands" in pass_results and "input" in pass_results:
        for index, step in enumerate(journey_steps(journey)):
            if step_kind(step) != "action":
                continue
            key = str(index)
            command_entries = pass_results["commands"]["entries"].get(key, [])
            input_entries = pass_results["input"]["entries"].get(key, [])
            problems = compare_step_journals(
                command_entries,
                input_entries,
                paired="command" in step and "input" in step,
                expect_source=step.get("source"),
                compare_args=bool(step.get("compare_args", True)),
                tolerance=float(step.get("args_tolerance", 0.0)),
            )
            label = _step_label(step, index)
            equivalence.append(
                {
                    "step": label,
                    "matched": not problems,
                    "problems": problems,
                    "commands_run": command_entries,
                    "input_run": input_entries,
                }
            )
            failures.extend(f"step {label}: {p}" for p in problems)

    report = {
        "journey": name,
        "binary": binary,
        "passed": not failures,
        "verdict": "PASS" if not failures else "FAIL",
        "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
        "passes": pass_results,
        "equivalence": equivalence,
        "failures": failures,
    }
    if report_path is not None:
        out = Path(report_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
