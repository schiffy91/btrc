"""Native GUI fixtures, shard partitioning, E40 qualification, and headless session wrappers.

Collection and execution run inside the same platform session. A partition is
qualified only with exact JUnit/skip membership; a session requires the disjoint
union of all of its partitions. Loading this module as a pytest plugin
(``-p tests.harness.gui``) attaches canonical JUnit identities and writes
collection manifests.

CLI subcommands (``python3 -m tests.harness.gui <command>``):
- ``provider``: run the compiler against a native GUI fixture data root
- ``run`` / ``aggregate``: execute or verify GUI partition cells
- ``e40``: run a serial E40 qualification cell and retain its evidence inventory
- ``wayland-preview``: build a public Linux Wayland Library.GUI executable
- ``status-notifier-watcher``: host a stand-in D-Bus StatusNotifierWatcher
- ``session-evidence``: record the headless session's AT-SPI accessibility tree
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    import pytest
except ImportError:  # pragma: no cover - bare Python CI jobs without pytest
    pytest = None

from tests.harness.skips import HOSTED_RUNNERS, SkipGate, SkipReport
from tests.harness.toolchains import TOOL_TIMEOUT, TRANSPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[2]


def _hookimpl(**kwargs: Any):
    return pytest.hookimpl(**kwargs) if pytest is not None else (lambda func: func)


SCHEMA = "btrc.gui-partition/2"
LEGACY_SCHEMA = "btrc.gui-partition/1"
NODE_PROPERTY = "btrc.gui-shard-nodeid"


class GUIProviderRoot:
    """Build and use the white-box data root for native provider fixtures."""

    PROVIDERS = ("MacOS", "Shim")

    @classmethod
    def create(cls, root: Path) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / "src/language", root / "language")
        shutil.copytree(ROOT / "src/stdlib", root / "stdlib")
        shutil.copytree(ROOT / "src/runtime", root / "runtime")
        manifest = root / "stdlib/UI/Native/btrc.toml"
        text = manifest.read_text(encoding="utf-8")
        exported = set(tomllib.loads(text)["package"]["exports"])
        # The providers stay private: fixtures reach them through GUI and WebView.
        provider = [
            f"{platform}.{path.stem}"
            for platform in cls.PROVIDERS
            for path in sorted((root / "stdlib/UI/Native" / platform).glob("*.btrc"))
            if path.stem not in ("GUIProvider", "WebViewProvider") and f"{platform}.{path.stem}" not in exported
        ]
        # White-box fixtures inspect these private owners.
        for name in (
            "ControlEvents",
            "ControlEventQueue",
            "ActionMailbox",
            "SliderValue",
            "SliderInteraction",
            "ApplicationPublisher",
            "ApplicationScheduler",
            "ApplicationNativeWake",
            "Linux.Wayland.WaylandFeatures",
            "Linux.Wayland.WaylandUnicode",
        ):
            if name not in exported:
                provider.append(name)
        assert text.count("exports = [") == 1, "the GUI manifest declares one export list"
        manifest.write_text(
            text.replace("exports = [", "exports = [" + "".join(f'"{name}", ' for name in provider)), encoding="utf-8"
        )
        for rel, extra in (
            ("stdlib/Media/Image/btrc.toml", ("Apple.AppleEncodedImageDecoder",)),
            ("stdlib/Media/Audio/btrc.toml", ("MacOS.MacOSAudioDevice",)),
        ):
            extra_manifest = root / rel
            extra_text = extra_manifest.read_text(encoding="utf-8")
            extra_exported = set(tomllib.loads(extra_text)["package"]["exports"])
            missing = [name for name in extra if name not in extra_exported]
            if missing:
                extra_manifest.write_text(
                    extra_text.replace("exports = [", "exports = [" + "".join(f'"{name}", ' for name in missing), 1),
                    encoding="utf-8",
                )
        return root

    @classmethod
    def compile(cls, root: Path, arguments: list[str]) -> int:
        """Run the reference compiler with the native provider fixture data root."""

        from src.compiler.python.frontend import sources

        sources._DEFAULT_STDLIB_DIRECTORY = str(root / "stdlib")
        from src.compiler.python.main import main

        sys.argv = [sys.argv[0], *arguments]
        return main()


class GUIPartition:
    """An exact collection and the deterministic portion owned by one cell."""

    @staticmethod
    def nodes(values: object) -> list[str]:
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(node, str) or "::" not in node for node in values)
            or len(values) != len(set(values))
        ):
            raise ValueError("GUI nodes must be nonempty, unique canonical node IDs")
        return sorted(values)

    @classmethod
    def collection(cls, path: Path) -> list[str]:
        report = json.loads(path.read_text())
        if (
            report.get("schema") != "btrc.gui-collection/1"
            or report.get("exitstatus") != 0
            or report.get("problems") != []
        ):
            raise ValueError("GUI collection failed or skipped a collector; no partition was admitted")
        return cls.nodes(report["nodes"])

    @staticmethod
    def digest(nodes: list[str]) -> str:
        return hashlib.sha256(json.dumps(nodes, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()

    @staticmethod
    def runner(session: str) -> str:
        if session == "macos":
            return "macos-hosted"
        if session in ("x11", "wayland"):
            return "linux-devcontainer"
        raise ValueError(f"Unknown GUI session: {session}")

    @classmethod
    def create(
        cls, whole: list[str], session: str, index: int, count: int, revision: str, *, schema: str = SCHEMA
    ) -> dict:
        cls.runner(session)
        whole = cls.nodes(whole)
        if count < 1 or not 0 <= index < count or len(whole) < count:
            raise ValueError("GUI partition index/count must describe nonempty cells")
        if schema not in (SCHEMA, LEGACY_SCHEMA):
            raise ValueError("Unsupported GUI partition schema")
        # Fixed strides align repeated parameter matrices with individual cells.
        # Rotate each block while retaining sorted invocation order and full coverage.
        selected = (
            whole[index::count]
            if schema == LEGACY_SCHEMA
            else [
                node for position, node in enumerate(whole) if (position % count + position // count) % count == index
            ]
        )
        return {
            "schema": schema,
            "session": session,
            "cell": f"{session}-{index}",
            "index": index,
            "count": count,
            "revision": revision,
            "whole": whole,
            "whole_sha256": cls.digest(whole),
            "selected": selected,
            "status": "collected",
        }

    @classmethod
    def validate(cls, record: dict, session: str, count: int, revision: str) -> list[str]:
        expected = cls.create(record["whole"], session, record["index"], count, revision, schema=record.get("schema"))
        if any(record.get(key) != value for key, value in expected.items() if key != "status"):
            raise ValueError("GUI partition source, manifest, hash or membership differs")
        if record.get("status") != "passed":
            raise ValueError("GUI partition did not complete successfully")
        return record["selected"]

    @classmethod
    def outcomes(cls, directory: Path, selected: list[str], revision: str, session: str) -> None:
        selected = cls.nodes(selected)
        cases = list(ET.parse(directory / "junit.xml").getroot().iter("testcase"))
        found: dict[str, str] = {}
        for case in cases:
            identities = [
                prop.get("value") for prop in case.findall("./properties/property") if prop.get("name") == NODE_PROPERTY
            ]
            if len(identities) != 1 or identities[0] in found:
                raise ValueError("GUI JUnit has missing or duplicate canonical identities")
            if case.find("failure") is not None or case.find("error") is not None:
                raise ValueError("GUI JUnit contains a failed/error test")
            found[identities[0]] = "skipped" if case.find("skipped") is not None else "passed"
        if sorted(found) != selected:
            raise ValueError("GUI JUnit membership differs from the selected nodes")
        skip_path = directory / "skip-report.json"
        skip = SkipReport.load(skip_path)
        if (
            skip["runner"] != cls.runner(session)
            or skip["tests"] != found
            or skip.get("invocation", {}).get("exitstatus") != 0
            or skip.get("revision") != revision
        ):
            raise ValueError("GUI skip report identity/outcomes differ from JUnit and selected nodes")
        gate = SkipGate().check([skip_path])
        if not gate.passed:
            raise ValueError("GUI skip policy failed: " + "; ".join(gate.failures))

    @classmethod
    def aggregate(cls, root: Path, session: str, count: int, revision: str) -> dict:
        paths = sorted(root.rglob("partition.json"))
        records = [(path, json.loads(path.read_text())) for path in paths]
        if len(records) != count:
            raise ValueError(f"GUI session needs exactly {count} cell receipts, got {len(records)}")
        if any(record.get("schema") != records[0][1].get("schema") for _, record in records):
            raise ValueError("GUI cells mix partition assignment schemas")
        indexes: set[int] = set()
        union: set[str] = set()
        whole: list[str] | None = None
        for path, record in records:
            selected = cls.validate(record, session, count, revision)
            if cls.collection(path.parent / "collection.json") != record["whole"]:
                raise ValueError("GUI partition differs from its retained collection")
            if record["index"] in indexes or union.intersection(selected):
                raise ValueError("GUI cells or their node memberships overlap")
            indexes.add(record["index"])
            union.update(selected)
            if whole is not None and record["whole"] != whole:
                raise ValueError("GUI cells collected different complete manifests")
            whole = record["whole"]
            cls.outcomes(path.parent, selected, revision, session)
        if indexes != set(range(count)) or sorted(union) != whole:
            raise ValueError("GUI cells do not cover the complete collection")
        return {
            "schema": "btrc.gui-union/1",
            "session": session,
            "revision": revision,
            "count": count,
            "nodes": len(union),
            "whole_sha256": cls.digest(whole),
            "status": "passed",
        }


class GUIShardRun:
    """Own collection, the existing pytest invocation and retained cell evidence."""

    def __init__(
        self,
        session: str,
        index: int,
        count: int,
        output: Path,
        skip_report: Path,
        selectors: list[str],
        arguments: list[str],
    ):
        self.session, self.index, self.count = session, index, count
        self.output, self.skip_report = output.resolve(), skip_report.resolve()
        self.selectors, self.arguments = selectors, arguments
        self.record: dict = {}

    def save(self) -> None:
        (self.output / "partition.json").write_text(json.dumps(self.record, indent=2) + "\n")

    def command(self, phase: str, arguments: list[str]) -> int:
        command = [sys.executable, "-m", "pytest", "-p", "tests.harness.gui", *arguments]
        with (self.output / f"{phase}.txt").open("w") as log:
            process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            assert process.stdout is not None
            for line in process.stdout:
                log.write(line)
                log.flush()
                print(line, end="", flush=True)
            code = process.wait()
        self.record.setdefault("commands", []).append({"phase": phase, "argv": command, "returncode": code})
        self.save()
        return code

    def run(self) -> None:
        runner = GUIPartition.runner(self.session)
        if self.session == "macos":
            admitted = sys.platform == "darwin"
        else:
            admitted = sys.platform == "linux" and os.environ.get("GDK_BACKEND") == self.session
        if not admitted or os.environ.get("BTRC_TEST_RUNNER") != runner:
            raise ValueError(f"GUI partitions require the selected {self.session} session on {runner}")
        self.output.mkdir(parents=True, exist_ok=True)
        if (
            any(
                (self.output / name).exists()
                for name in ("partition.json", "collection.json", "junit.xml", "skip-report.json")
            )
            or self.skip_report.exists()
        ):
            raise ValueError("GUI evidence paths already exist; use a fresh cell output")
        revision = subprocess.check_output(
            ["git", "-c", f"safe.directory={ROOT}", "rev-parse", "HEAD"],
            cwd=ROOT,
            text=True,
            timeout=TOOL_TIMEOUT,
        ).strip()
        self.record = {
            "schema": SCHEMA,
            "session": self.session,
            "index": self.index,
            "count": self.count,
            "revision": revision,
            "status": "starting",
            "commands": [],
        }
        self.save()
        try:
            collection = self.output / "collection.json"
            code = self.command(
                "collection",
                [
                    *self.selectors,
                    *self.arguments,
                    "--collect-only",
                    "-n",
                    "0",
                    f"--gui-collection={collection}",
                    f"--skip-report={self.skip_report}",
                ],
            )
            whole = GUIPartition.collection(collection)
            if code:
                raise ValueError(f"GUI collection exited {code}")
            self.record.update(GUIPartition.create(whole, self.session, self.index, self.count, revision))
            self.save()
            code = self.command(
                "tests",
                [
                    *self.record["selected"],
                    *self.arguments,
                    # Explicit fixture groups share one build per configuration.
                    # Unmarked cases remain independent scheduling units.
                    "--dist=loadgroup",
                    f"--basetemp={self.output / 'pytest'}",
                    f"--junitxml={self.output / 'junit.xml'}",
                    f"--skip-report={self.skip_report}",
                ],
            )
            if self.skip_report.is_file():
                (self.output / "skip-report.json").write_bytes(self.skip_report.read_bytes())
            if code:
                raise ValueError(f"GUI tests exited {code}")
            GUIPartition.outcomes(self.output, self.record["selected"], revision, self.session)
            self.record["status"] = "passed"
        except Exception as error:
            self.record.update(status="failed", error=str(error))
            raise
        finally:
            self.save()


# ---------------------------------------------------------------------------
# Pytest plugin for GUI partition collection
# ---------------------------------------------------------------------------


class GUICollection:
    """Retain collection problems instead of turning them into absent test nodes."""

    def __init__(self, path: Path | None):
        self.path = path
        self.nodes: list[str] = []
        self.problems: list[dict[str, str]] = []

    @_hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        # xdist may decorate scheduling IDs. The original identity belongs in
        # JUnit, including skipped/setup-error cases that never enter the test.
        originals = {id(item): item.nodeid for item in items}
        result = yield
        self.nodes = [originals[id(item)] for item in items]
        for item in items:
            item.user_properties.append((NODE_PROPERTY, originals[id(item)]))
        return result

    def pytest_collectreport(self, report):
        if report.failed or report.skipped:
            self.problems.append({"nodeid": report.nodeid, "outcome": report.outcome, "detail": str(report.longrepr)})

    def pytest_sessionfinish(self, session, exitstatus):
        if self.path is not None:
            self.path.write_text(
                json.dumps(
                    {
                        "schema": "btrc.gui-collection/1",
                        "nodes": self.nodes,
                        "problems": self.problems,
                        "exitstatus": int(exitstatus),
                    },
                    indent=2,
                )
                + "\n"
            )


def pytest_addoption(parser):
    parser.addoption("--gui-collection", help="write the complete GUI collection manifest")


def pytest_configure(config):
    path = config.getoption("--gui-collection")
    config.pluginmanager.register(GUICollection(Path(path) if path else None), "btrc-gui-collection")


# ---------------------------------------------------------------------------
# Serial E40 qualification
# ---------------------------------------------------------------------------


class LinuxE40Cases:
    """The complete Linux burst/load denominator for one compiler variant."""

    suite = "tests/unit/python/test_native_ui2_fairness_linux.py"

    @classmethod
    def nodes(cls, frontend: str, variant: str) -> list[str]:
        prefix = f"{cls.suite}::"
        parameter = f"{frontend}-{variant}"
        return [
            f"{prefix}test_linux_e40_repeated_bursts[{parameter}-{terminal}-{count}]"
            for terminal in ("keys", "release", "text", "close")
            for count in (4095, 4096, 4097, 8193)
        ] + [f"{prefix}test_linux_e40_sustained_load[{parameter}]"]

    @classmethod
    def validate_evidence(cls, output: Path, metadata: dict[str, object]) -> None:
        expected = {(count, terminal) for count in (4095, 4096, 4097, 8193) for terminal in range(4)}
        found = []
        reports = list((output / "pytest").rglob("e40-bursts.json"))
        loads = list((output / "pytest").rglob("e40-load.json"))
        if len(reports) != 16 or len(loads) != 1:
            raise RuntimeError("E40 evidence requires 16 burst reports and one load report")
        for path in reports + loads:
            report = json.loads(path.read_text())
            if (
                report["frontend"] != metadata["frontend"]
                or report["sanitized"] != (metadata["variant"] == "sanitized")
                or report["backend"] != metadata["session"]
                or report["returncode"] != 0
                or report["revision"] != metadata["revision"]
                or report["source_changes"] != metadata["source_changes"]
            ):
                raise RuntimeError(f"E40 report provenance/outcome differs: {path}")
            for name in ("stdout.txt", "stderr.txt"):
                if not (path.parent / name).is_file():
                    raise RuntimeError(f"Missing E40 native output: {path.parent / name}")
            if path.name == "e40-bursts.json":
                found.append((report["count"], report["terminal"]))
                if report["repetitions"] != 100 or len(report["trials"]) != 100 or len(report["admission"]) != 100:
                    raise RuntimeError(f"Incomplete 100-repetition E40 report: {path}")
            else:
                native = report["native"]
                if (
                    report["requested_seconds"] != 600
                    or report["qualifying"] is not True
                    or len(native) != 1
                    or native[0]["duration_ns"] < 600_000_000_000
                    or native[0]["qualifying"] is not True
                ):
                    raise RuntimeError(f"Incomplete 600-second E40 report: {path}")
                presentation = path.parent / "presentations.csv"
                if not presentation.is_file() or not presentation.stat().st_size:
                    raise RuntimeError(f"Missing E40 presentation evidence: {presentation}")
        if set(found) != expected:
            raise RuntimeError("E40 burst evidence must cover every count/final pair exactly once")


class MetalPresentation:
    """What the direct Metal control saw this host's GPU do with the drawables it acquired."""

    CONTROL = "metal"
    COUNTS = ("acquired", "command_completed", "command_errors", "presented")

    def __init__(self, acquired: int, completed: int, errors: int, presented: int):
        self.acquired = acquired
        self.completed = completed
        self.errors = errors
        self.presented = presented

    @classmethod
    def read(cls, artifact_root: Path) -> MetalPresentation | None:
        """The control's retained counts, or None when it left no usable report."""
        try:
            report = json.loads((artifact_root / f"{cls.CONTROL}-control" / "observations.json").read_text())
            counts = [report[name] for name in cls.COUNTS]
        except OSError, ValueError, KeyError, TypeError:
            return None
        if not all(type(count) is int and count >= 0 for count in counts):
            return None
        return cls(*counts)

    @property
    def presents_nothing(self) -> bool:
        """Every acquired drawable's command completed without error and none was presented."""
        return self.acquired > 0 and self.completed == self.acquired and self.errors == 0 and self.presented == 0

    def withheld(self, runner: str | None) -> str | None:
        """Why presentation trials skip here; None runs them, as on every acceptance host."""
        if runner not in HOSTED_RUNNERS or not self.presents_nothing:
            return None
        return (
            "this hosted runner's GPU presents no frames (direct Metal control: "
            f"{self.acquired} acquired, {self.completed} completed, {self.presented} presented)"
        )


class MenuDismissal:
    """How long AppKit alone takes to dismiss a pop-up menu after Return on this host.

    The bare control (MenuDismissal.m) links no btrc code and repeats the popup
    trial's stimulus. The popup trial's evidence credits this time to the one
    interval that contains the dismissal; a host without a complete measurement
    has no credit to give, and the trial's plain bound then fails.
    """

    CONTROL = "menu-dismissal"
    SAMPLES = 5
    ITEMS = 21

    @classmethod
    def _complete(cls, sample: dict[str, object]) -> bool:
        """One sample walked every item, committed the last one and ended on its own."""
        entered, submitted, ended, dismissal = (
            sample[name] for name in ("entered_ns", "return_submitted_ns", "tracking_ended_ns", "dismissal_ns")
        )
        return (
            all(type(value) is int for value in (entered, submitted, ended, dismissal))
            and 0 < entered < submitted < ended
            and dismissal == ended - submitted
            and sample["keys"] == cls.ITEMS
            and sample["highlight_changes"] == cls.ITEMS - 1
            and sample["selected_index"] == cls.ITEMS - 1
            and sample["application_active"] is True
            and sample["window_key"] is True
            and sample["forced_cleanup"] is False
        )

    @classmethod
    def floor(cls, artifact_root: Path) -> int | None:
        """The smallest complete sample in nanoseconds; None unless every sample is complete.

        The smallest sample is the least the platform is seen to need, so any
        noise in the control makes the trial's bound stricter, never looser.
        """
        directory = artifact_root / f"{cls.CONTROL}-control"
        try:
            execution = json.loads((directory / "execution.json").read_text())
            report = json.loads((directory / "observations.json").read_text())
            samples = report["samples"]
            usable = (
                execution["status"] == "completed"
                and execution["returncode"] == 0
                and report["schema"] == "btrc.ui2.macos-menu-dismissal-control/1"
                and report["native_backend"] == "AppKit"
                and report["btrc_code"] is False
                and report["clock"] == "mach_continuous_time nanoseconds"
                and report["input_route"] == "menu-arrow-highlight-return"
                and report["items"] == cls.ITEMS
                and report["unavailable"] is None
                and len(samples) == cls.SAMPLES
                and all(cls._complete(sample) for sample in samples)
            )
        except OSError, ValueError, KeyError, TypeError:
            return None
        return min(sample["dismissal_ns"] for sample in samples) if usable else None


class MacOSE40Cases:
    """Hosted AppKit desktop/attached-host trials for one compiler variant."""

    suite = "tests/unit/python/test_native_ui2_macos_e40.py"
    entries = ("desktop", "host")
    presented_trials = ("load", "popup", "slider", "resize", "sheet")  # their evidence requires presented frames
    trials = ("bursts", *presented_trials)
    controls = ("metal", "metal-vsync", "resize", MenuDismissal.CONTROL)

    @classmethod
    def nodes(cls, frontend: str, variant: str, trials: tuple[str, ...] | None = None) -> list[str]:
        return [
            f"{cls.suite}::test_macos_ui2_e40[{variant}-{frontend}-{entry}-{trial}]"
            for entry in cls.entries
            for trial in (cls.trials if trials is None else trials)
        ]

    @classmethod
    def presentation_withheld(cls, output: Path, metadata: dict[str, object]) -> str | None:
        """The skip reason this cell's retained Metal control gives its presentation trials."""
        control = MetalPresentation.read(output / "native")
        runner = metadata.get("runner")
        return control.withheld(runner if isinstance(runner, str) else None) if control else None

    @classmethod
    def expected_skips(cls, output: Path, metadata: dict[str, object]) -> dict[str, str]:
        reason = cls.presentation_withheld(output, metadata)
        if reason is None:
            return {}
        nodes = cls.nodes(str(metadata["frontend"]), str(metadata["variant"]), cls.presented_trials)
        return dict.fromkeys(nodes, reason)

    @classmethod
    def all_nodes(cls) -> list[str]:
        return [
            node
            for frontend in ("reference", "selfhost")
            for variant in ("plain", "sanitized")
            for node in cls.nodes(frontend, variant)
        ]

    @staticmethod
    def require_hosted(host: str, environment: dict[str, str]) -> None:
        if host != "darwin" or environment.get("CI") != "true" or environment.get("BTRC_UI2_HOSTED_E40") != "1":
            raise RuntimeError("macOS E40 requires Darwin and explicit hosted CI opt-in")

    @classmethod
    def validate_evidence(cls, output: Path, metadata: dict[str, object]) -> None:
        from tests.unit.python.native_ui2_e40_evidence import E40Evidence

        root = output / "native" / str(metadata["frontend"]) / str(metadata["variant"])
        withheld = cls.presentation_withheld(output, metadata) is not None
        trials = [trial for trial in cls.trials if not (withheld and trial in cls.presented_trials)]
        expected = {root / entry / trial / "observations.json" for entry in cls.entries for trial in trials}
        retained = {output / "native" / f"{control}-control" / "observations.json" for control in cls.controls}
        if set((output / "native").rglob("observations.json")) - retained != expected:
            raise RuntimeError(f"macOS E40 requires exactly {len(expected)} distinct native trial reports")
        for entry in cls.entries:
            for trial in trials:
                directory = root / entry / trial
                for name in ("provenance.json", "stdout.txt", "stderr.txt"):
                    if not (directory / name).is_file():
                        raise RuntimeError(f"Missing macOS E40 evidence: {directory / name}")
                identity = json.loads((directory / "provenance.json").read_text())
                if (
                    identity["revision"] != metadata["revision"]
                    or identity["source_changes"] != metadata["source_changes"]
                    or identity["frontend"] != metadata["frontend"]
                    or identity["sanitized"] != (metadata["variant"] == "sanitized")
                ):
                    raise RuntimeError(f"macOS E40 report identity differs: {directory}")
                commands = identity["native_build_commands"]
                if (
                    not isinstance(commands, list)
                    or not commands
                    or not all(
                        isinstance(command, list) and command and all(isinstance(arg, str) for arg in command)
                        for command in commands
                    )
                    or not any("-c" in command for command in commands)
                    or not any("-o" in command and "-c" not in command for command in commands)
                    or identity["native_optimization"] != 2
                    or re.fullmatch(r"[0-9a-f]{64}", identity["executable_sha256"]) is None
                ):
                    raise RuntimeError(f"Incomplete macOS E40 build provenance: {directory}")
                report = json.loads((directory / "observations.json").read_text())
                if report["entry"] != entry or report["trial"] != trial:
                    raise RuntimeError(f"macOS E40 native trial identity differs: {directory}")
                sanitized = metadata["variant"] == "sanitized"
                floor = MenuDismissal.floor(output / "native") if trial == "popup" and not sanitized else None
                evidence = E40Evidence(report, sanitized, floor)
                if trial == "bursts":
                    evidence.bursts()
                elif trial == "load":
                    evidence.load()
                else:
                    evidence.tracking(trial)
                if trial != "bursts":
                    evidence.presentations(directory / "observations.json.presentations.csv")


class E40Run:
    """Own collection, one serial test process and its durable evidence record."""

    def __init__(
        self,
        nodes: list[str],
        output: Path,
        metadata: dict[str, object],
        validate_evidence: Callable[[Path, dict[str, object]], None],
        *,
        fresh_output: bool = False,
        environment: dict[str, str] | None = None,
        native_compiler: str = "cc",
        catalog_nodes: list[str] | None = None,
        expected_skips: Callable[[Path, dict[str, object]], dict[str, str]] | None = None,
    ):
        self.nodes = nodes
        self.output = output
        self.metadata = metadata
        self.validate_evidence = validate_evidence
        self.fresh_output = fresh_output
        self.environment = dict(os.environ) | (environment or {})
        self.native_compiler = native_compiler
        self.catalog_nodes = catalog_nodes
        self.expected_skips = expected_skips
        self.record: dict[str, object] = {
            "schema": "btrc.e40-run/1",
            **metadata,
            "expected_nodes": nodes,
            "status": "not_started",
            "phases": [],
        }

    @staticmethod
    def digest(path: str | None) -> dict[str, str] | None:
        if not path:
            return None
        source = Path(path)
        if not source.is_file():
            raise RuntimeError(f"Configured evidence input does not exist: {source}")
        return {"path": str(source.resolve()), "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}

    @staticmethod
    def command_line(command: list[str]) -> str:
        return subprocess.check_output(command, cwd=ROOT, text=True, timeout=30).strip()

    def save(self) -> None:
        (self.output / "provenance.json").write_text(json.dumps(self.record, indent=2) + "\n")

    def phase(self, name: str, command: list[str]) -> subprocess.CompletedProcess:
        began = time.monotonic()
        self.record["status"] = name
        self.save()
        # Stream pytest progress to the CI log while retaining its full output.
        log = self.output / f"{name}.txt"
        with log.open("w") as stream:
            process = subprocess.Popen(
                command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.environment
            )
            assert process.stdout is not None
            for line in process.stdout:
                stream.write(line)
                stream.flush()
                print(line, end="", flush=True)
            returncode = process.wait()
        self.record["phases"].append(
            {"name": name, "command": command, "returncode": returncode, "wall_seconds": time.monotonic() - began}
        )
        self.save()
        if returncode:
            raise RuntimeError(f"E40 {name} exited {returncode}; see {log}")
        return subprocess.CompletedProcess(command, returncode, log.read_text())

    @staticmethod
    def validate_collection(output: str, expected: list[str]) -> None:
        actual = [line.strip() for line in output.splitlines() if re.match(r"^\S+\.py::", line)]
        if len(actual) != len(expected) or set(actual) != set(expected):
            raise RuntimeError(f"E40 collection differs: expected {expected!r}; got {actual!r}")

    @staticmethod
    def validate_junit(path: Path, expected: list[str], skips: dict[str, str] | None = None) -> None:
        wanted = {}
        for node in expected:
            source, name = node.split("::")
            wanted[(source.removesuffix(".py").replace("/", "."), name)] = node
        cases = list(ET.parse(path).getroot().iter("testcase"))
        actual = {(case.get("classname"), case.get("name")) for case in cases}
        if len(cases) != len(expected) or actual != set(wanted):
            raise RuntimeError("E40 JUnit must account for every selected node exactly once")
        skips = skips or {}
        for case in cases:
            node = wanted[(case.get("classname"), case.get("name"))]
            skipped = case.find("skipped")
            if case.find("failure") is not None or case.find("error") is not None:
                raise RuntimeError("E40 qualification requires every selected case to pass without skips")
            if node in skips:
                if skipped is None or skipped.get("message") != skips[node]:
                    raise RuntimeError(f"E40 requires {node} to skip with its declared reason: {skips[node]}")
            elif skipped is not None:
                raise RuntimeError("E40 qualification requires every selected case to pass without skips")

    def run(self) -> None:
        self.output.mkdir(parents=True, exist_ok=not self.fresh_output)
        cell = str(self.metadata["cell"])
        self.record.update(
            revision=self.command_line(["git", "-c", f"safe.directory={ROOT}", "rev-parse", "HEAD"]),
            source_changes=self.command_line(
                ["git", "-c", f"safe.directory={ROOT}", "status", "--porcelain"]
            ).splitlines(),
            platform=platform.platform(),
            machine=platform.machine(),
            runner=os.environ.get("BTRC_TEST_RUNNER", "unconfigured"),
            compiler=self.command_line([self.native_compiler, "--version"]).splitlines()[0],
            native_reader=self.digest(os.environ.get("BTRC_NATIVE_HEADER_READER")),
            selfhost_compiler=self.digest(os.environ.get("BTRC_TEST_BTRCC")),
            display={name: os.environ.get(name) for name in ("GDK_BACKEND", "DISPLAY", "WAYLAND_DISPLAY")},
            graphics={
                name: os.environ.get(name)
                for name in (
                    "VK_DRIVER_FILES",
                    "VK_ICD_FILENAMES",
                    "BTRC_LAVAPIPE_ICD",
                    "__EGL_VENDOR_LIBRARY_FILENAMES",
                )
            },
            physical_device_latency="not measured",
            native_environment={
                name: self.environment.get(name) for name in ("CI", "BTRC_UI2_HOSTED_E40", "BTRC_UI2_E40_ARTIFACTS")
            },
        )
        self.save()
        try:
            if self.catalog_nodes is not None:
                catalog = self.phase(
                    "catalog",
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "--collect-only",
                        "-q",
                        "-n",
                        "0",
                        "-m",
                        "e40_qualification",
                        f"--skip-report=build/skip-report-e40-{cell}-catalog.json",
                        *dict.fromkeys(node.split("::")[0] for node in self.catalog_nodes),
                    ],
                )
                self.validate_collection(catalog.stdout, self.catalog_nodes)
            collection = self.phase(
                "collection",
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "--collect-only",
                    "-q",
                    "-n",
                    "0",
                    "-m",
                    "e40_qualification",
                    f"--skip-report=build/skip-report-e40-{cell}-collection.json",
                    *self.nodes,
                ],
            )
            self.validate_collection(collection.stdout, self.nodes)
            junit = self.output / "junit.xml"
            self.phase(
                "qualification",
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-vv",
                    "-rs",
                    "-n",
                    "0",
                    "--durations=0",
                    "-m",
                    "e40_qualification",
                    "--junitxml=" + str(junit),
                    "--basetemp=" + str(self.output / "pytest"),
                    f"--skip-report=build/skip-report-e40-{cell}.json",
                    *self.nodes,
                ],
            )
            skips = self.expected_skips(self.output, self.record) if self.expected_skips else {}
            self.record["expected_skips"] = skips
            self.validate_junit(junit, self.nodes, skips)
            self.validate_evidence(self.output, self.record)
            self.record["status"] = "passed"
        except Exception as error:
            self.record["status"] = "failed"
            self.record["error"] = str(error)
            raise
        finally:
            self.record["evidence"] = [
                {"path": str(path.relative_to(self.output)), "bytes": path.stat().st_size}
                for path in sorted(self.output.rglob("*"))
                if path.is_file()
                and path.suffix in {".json", ".csv", ".txt", ".xml"}
                and path != self.output / "provenance.json"
            ]
            self.save()


def _e40_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tests.harness.gui e40",
        description="Run a serial E40 qualification cell and retain its exact evidence inventory.",
    )
    parser.add_argument("--provider", choices=("linux", "macos"), default="linux")
    parser.add_argument("--frontend", required=True, choices=("python", "reference", "selfhost"))
    parser.add_argument("--variant", required=True, choices=("plain", "sanitized"))
    parser.add_argument("--session", choices=("x11", "wayland"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.provider == "linux":
        if sys.platform != "linux" or args.frontend not in ("python", "selfhost"):
            parser.error("Linux E40 requires Linux and the python or selfhost frontend")
        if args.session is None or os.environ.get("GDK_BACKEND") != args.session:
            parser.error("Run inside the explicitly selected native display session")
        cases = LinuxE40Cases
    else:
        try:
            MacOSE40Cases.require_hosted(sys.platform, dict(os.environ))
        except RuntimeError as error:
            parser.error(str(error))
        if args.session is not None or args.frontend not in ("reference", "selfhost"):
            parser.error("macOS E40 uses AppKit with the reference or selfhost frontend")
        cases = MacOSE40Cases
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        parser.error("E40 requires an explicit native reader")
    if args.frontend == "selfhost" and not os.environ.get("BTRC_TEST_BTRCC"):
        parser.error("Selfhost E40 requires the compiler built for this revision")
    cell = f"{args.session or args.provider}-{args.frontend}-{args.variant}"
    output = (args.output or ROOT / "build" / "e40" / cell).resolve()
    metadata = {
        "provider": args.provider,
        "cell": cell,
        "session": args.session,
        "frontend": args.frontend,
        "variant": args.variant,
    }
    if args.provider == "linux":
        metadata["linux_observer_flags"] = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2"]
        if args.variant == "sanitized":
            metadata["linux_observer_flags"] += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
    run = E40Run(
        cases.nodes(args.frontend, args.variant),
        output,
        metadata,
        cases.validate_evidence,
        fresh_output=args.provider == "macos",
        environment={"BTRC_UI2_E40_ARTIFACTS": str(output / "native")} if args.provider == "macos" else None,
        native_compiler="/usr/bin/clang" if args.provider == "macos" else "cc",
        catalog_nodes=MacOSE40Cases.all_nodes() if args.provider == "macos" else None,
        expected_skips=MacOSE40Cases.expected_skips if args.provider == "macos" else None,
    )
    try:
        run.run()
    except Exception as error:
        print(error, file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------------------
# Linux Wayland preview builder
# ---------------------------------------------------------------------------


def emit_plan(source: Path, compiler: str, folder: Path, generated: Path, plan: Path) -> int:
    """Compile a Linux Library.GUI program against the repository's default native Wayland provider."""
    folder.mkdir(parents=True, exist_ok=True)
    target = f"linux-{platform.machine()}"
    arguments = ["--target", target, "--emit-link-plan", str(plan), str(source.resolve())]
    if compiler == "python":
        from src.compiler.python.application.compiler import Compiler
        from src.compiler.python.application.pipeline import CompilationPipeline
        from src.compiler.python.cli.compiler import CompilerCommand
        from src.compiler.python.frontend.imports import ImportResolver
        from src.compiler.python.frontend.sources import StdlibRepository
        from src.compiler.python.frontend.stage import FrontendStage

        repository = StdlibRepository(directory=str(ROOT / "src/stdlib"))
        frontend = FrontendStage(imports=ImportResolver(stdlib=repository))
        command = CompilerCommand(Compiler(pipeline=CompilationPipeline(frontend=frontend)))
        status = command.run(["--no-cache", *arguments, "-o", str(generated)])
        if status:
            return status
    else:
        with generated.open("wb") as result:
            subprocess.run(
                [compiler, *arguments],
                stdout=result,
                check=True,
                env={**os.environ, "BTRC_HOME": str(ROOT / "src")},
                timeout=TRANSPILE_TIMEOUT,
            )
    return 0


def build(source: Path, output: Path, compiler: str, folder: Path) -> int:
    from src.runtime.link_plan.native_plan import NativePlanBuilder

    generated, plan = folder / "app.c", folder / "plan.json"
    status = emit_plan(source, compiler, folder, generated, plan)
    if status:
        return status
    NativePlanBuilder().build(
        plan_path=plan,
        generated_c=generated,
        output=output.resolve(),
        optimization=0,
        compile_flags=["-ffunction-sections", "-fdata-sections"],
        link_flags=["-Wl,--gc-sections", "-lm"],
    )
    return 0


def _wayland_preview_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tests.harness.gui wayland-preview",
        description="Build a public Library.GUI application for Linux (native Wayland).",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--compiler", default="python", help="python or a path to a self-hosted btrcc")
    options = parser.parse_args(argv)
    if platform.system() != "Linux":
        parser.error("building a Linux GUI executable requires a Linux build host")
    with tempfile.TemporaryDirectory(prefix="btrc-wayland-") as folder:
        return build(options.source, options.output, options.compiler, Path(folder))


# ---------------------------------------------------------------------------
# Stand-in StatusNotifierWatcher (D-Bus)
# ---------------------------------------------------------------------------

WATCHER = "org.kde.StatusNotifierWatcher"
PATH = "/StatusNotifierWatcher"
INTERFACE = """
<node>
  <interface name="org.kde.StatusNotifierWatcher">
    <method name="RegisterStatusNotifierItem"><arg name="service" type="s" direction="in"/></method>
    <method name="RegisterStatusNotifierHost"><arg name="service" type="s" direction="in"/></method>
    <property name="RegisteredStatusNotifierItems" type="as" access="read"/>
    <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
    <property name="ProtocolVersion" type="i" access="read"/>
    <signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
    <signal name="StatusNotifierItemUnregistered"><arg type="s"/></signal>
    <signal name="StatusNotifierHostRegistered"/>
  </interface>
</node>
"""


class StandInWatcher:
    """Own the watcher name, track registered items, and run the command beside it."""

    def __init__(self, command: list[str]) -> None:
        from gi.repository import Gio, GLib

        self.Gio = Gio
        self.GLib = GLib
        self.command = command
        self.items: list[str] = []
        self.watches: dict[str, int] = {}
        self.child: subprocess.Popen[bytes] | None = None
        self.status = 2
        # Set once GLib has reaped the command: only GLib may wait on its pid.
        self.reaped = False
        self.loop = GLib.MainLoop()
        self.connection = None

    def run(self) -> int:
        Gio, GLib = self.Gio, self.GLib
        info = Gio.DBusNodeInfo.new_for_xml(INTERFACE).interfaces[0]
        owner = Gio.bus_own_name(
            Gio.BusType.SESSION,
            WATCHER,
            Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
            lambda connection, _name: self.export(connection, info),
            self.acquired,
            self.lost,
        )
        try:
            import gi

            gi.require_version("GLibUnix", "2.0")
            from gi.repository import GLibUnix

            add_signal = GLibUnix.signal_add
        except AttributeError, ImportError, ValueError:
            add_signal = GLib.unix_signal_add
        for signum in (signal.SIGTERM, signal.SIGINT):
            add_signal(GLib.PRIORITY_HIGH, signum, self.forward, signum)
        self.loop.run()
        Gio.bus_unown_name(owner)
        return self.status

    def export(self, connection, info) -> None:
        self.connection = connection
        # GLib 2.84 renamed the closure-taking registration; older GLib has only the first.
        register = getattr(connection, "register_object_with_closures2", None) or connection.register_object
        register(PATH, info, self.call, self.property, None)

    def acquired(self, _connection, _name) -> None:
        try:
            self.child = subprocess.Popen(self.command)
        except OSError as error:
            print(f"status_notifier_watcher: cannot start {self.command[0]}: {error}", file=sys.stderr)
            self.status = 127
            self.loop.quit()
            return
        self.GLib.child_watch_add(self.GLib.PRIORITY_DEFAULT, self.child.pid, self.exited)

    def lost(self, _connection, _name) -> None:
        if self.child is None:
            print(f"status_notifier_watcher: could not own {WATCHER} on the session bus", file=sys.stderr)
            self.loop.quit()

    def exited(self, _pid, status) -> None:
        # GLib reaped the command and reports its wait status; a command a
        # signal ended exits as a shell reports it, 128 plus the signal.
        self.reaped = True
        try:
            code = os.waitstatus_to_exitcode(status)
        except ValueError:
            code = 1
        self.status = 128 - code if code < 0 else code
        if self.child is not None:
            self.child.returncode = code
        self.loop.quit()

    def forward(self, signum: int) -> bool:
        # Never poll() here: that would reap the pid before GLib's child watch.
        if self.child is not None and not self.reaped:
            with contextlib.suppress(ProcessLookupError):
                os.kill(self.child.pid, signum)
        elif self.child is None:
            self.status = 128 + signum
            self.loop.quit()
        return True

    def call(self, connection, sender, _path, _interface, method, parameters, invocation) -> None:
        (service,) = parameters.unpack()
        if method == "RegisterStatusNotifierHost":
            invocation.return_value(None)
            connection.emit_signal(None, PATH, WATCHER, "StatusNotifierHostRegistered", None)
            return
        # An item names its bus name or its object path; either way it lives on the sender.
        item = service if service.startswith(":") or "." in service.split("/")[0] else f"{sender}{service}"
        invocation.return_value(None)
        if item not in self.items:
            self.items.append(item)
            self.watches[item] = self.Gio.bus_watch_name_on_connection(
                connection, sender, self.Gio.BusNameWatcherFlags.NONE, None, lambda *_: self.forget(item)
            )
            connection.emit_signal(
                None, PATH, WATCHER, "StatusNotifierItemRegistered", self.GLib.Variant("(s)", (item,))
            )

    def forget(self, item: str) -> None:
        if item in self.items:
            self.items.remove(item)
            self.Gio.bus_unwatch_name(self.watches.pop(item))
            if self.connection is not None:
                self.connection.emit_signal(
                    None, PATH, WATCHER, "StatusNotifierItemUnregistered", self.GLib.Variant("(s)", (item,))
                )

    def property(self, _connection, _sender, _path, _interface, name):
        GLib = self.GLib
        return {
            "RegisteredStatusNotifierItems": GLib.Variant("as", self.items),
            "IsStatusNotifierHostRegistered": GLib.Variant("b", True),
            "ProtocolVersion": GLib.Variant("i", 0),
        }.get(name)


def _status_notifier_watcher_main(arguments: list[str]) -> int:
    command = arguments[1:] if arguments[:1] == ["--"] else arguments
    if not command:
        print("usage: python3 -m tests.harness.gui status-notifier-watcher -- <command> [args...]", file=sys.stderr)
        return 2
    try:
        import gi

        gi.require_version("Gio", "2.0")
        gi.require_version("GLib", "2.0")
    except (ImportError, ValueError) as error:
        print(f"status_notifier_watcher: GLib typelibs are unavailable: {error}", file=sys.stderr)
        return 2
    return StandInWatcher(command).run()


# ---------------------------------------------------------------------------
# Headless AT-SPI session evidence wrapper
# ---------------------------------------------------------------------------

SESSION_EVIDENCE_SCHEMA = "btrc.atspi-session/1"
# Seconds one sample may take before it is abandoned.
SAMPLE_TIMEOUT = 30
MAX_DEPTH = 24
MAX_NODES = 4000


class AccessibilityTreeWalker:
    """Walk the AT-SPI desktop into plain JSON, within fixed depth and node budgets."""

    def __init__(self, max_depth: int = MAX_DEPTH, max_nodes: int = MAX_NODES) -> None:
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.nodes = 0
        self.truncated = False

    def snapshot(self) -> dict[str, object]:
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
        except (ImportError, ValueError) as error:
            return {"status": "unavailable", "reason": f"pyatspi typelibs: {error}"}
        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return {"status": "unavailable", "reason": "no session bus (DBUS_SESSION_BUS_ADDRESS is unset)"}
        Atspi.init()
        # Milliseconds: one unresponsive application costs one call, not the sample.
        Atspi.set_timeout(2000, 5000)
        desktop = Atspi.get_desktop(0)
        tree = self.node(desktop, 0)
        return {"status": "observed", "nodes": self.nodes, "truncated": self.truncated, "desktop": tree}

    def node(self, accessible, depth: int) -> dict[str, object]:
        self.nodes += 1
        record: dict[str, object] = {}
        for field, read in (
            ("name", accessible.get_name),
            ("role", accessible.get_role_name),
            ("description", accessible.get_description),
        ):
            try:
                record[field] = read()
            except Exception as error:
                record[field] = None
                record.setdefault("errors", []).append(f"{field}: {error}")
        try:
            record["states"] = sorted(state.value_nick for state in accessible.get_state_set().get_states())
        except Exception as error:
            record.setdefault("errors", []).append(f"states: {error}")
        try:
            count = accessible.get_child_count()
        except Exception as error:
            record.setdefault("errors", []).append(f"children: {error}")
            return record
        record["child_count"] = count
        if depth >= self.max_depth:
            self.truncated = self.truncated or count > 0
            return record
        children = []
        for index in range(count):
            if self.nodes >= self.max_nodes:
                self.truncated = True
                break
            try:
                child = accessible.get_child_at_index(index)
            except Exception as error:
                children.append({"errors": [f"child {index}: {error}"]})
                continue
            if child is not None:
                children.append(self.node(child, depth + 1))
        record["children"] = children
        return record


class SessionEvidence:
    """Run a command, sampling the accessibility tree until it exits, then dump it once more."""

    def __init__(self, output: Path, interval: float) -> None:
        self.output = output
        self.interval = interval
        self.samples: list[dict[str, object]] = []
        self.applications: dict[str, dict[str, object]] = {}
        self.stopped = threading.Event()

    def sample(self) -> dict[str, object]:
        command = [sys.executable, "-m", "tests.harness.gui", "session-evidence", "--snapshot"]
        taken = datetime.now(UTC).isoformat()
        try:
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=SAMPLE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return {"taken_at": taken, "status": "timeout", "reason": f"exceeded {SAMPLE_TIMEOUT} seconds"}
        try:
            snapshot = json.loads(result.stdout)
        except json.JSONDecodeError:
            reason = (result.stderr.strip() or f"exit status {result.returncode}")[-2000:]
            return {"taken_at": taken, "status": "error", "reason": reason}
        return {"taken_at": taken, **snapshot}

    def record(self, snapshot: dict[str, object]) -> None:
        desktop = snapshot.get("desktop")
        applications = desktop.get("children", []) if isinstance(desktop, dict) else []
        names = []
        for application in applications:
            name = str(application.get("name") or "<unnamed>")
            names.append(name)
            seen = self.applications.setdefault(name, {"first_seen": snapshot["taken_at"]})
            seen["last_seen"] = snapshot["taken_at"]
            # Keep the largest tree an application exposed while it lived.
            if len(json.dumps(application)) >= len(json.dumps(seen.get("tree", {}))):
                seen["tree"] = application
        self.samples.append(
            {key: snapshot.get(key) for key in ("taken_at", "status", "reason", "nodes", "truncated")}
            | {"applications": names}
        )

    def watch(self) -> None:
        while not self.stopped.wait(self.interval):
            self.record(self.sample())

    def run(self, command: list[str]) -> int:
        self.output.mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen(command)

        def forward(signum: int, _frame: object) -> None:
            child.send_signal(signum)

        signal.signal(signal.SIGTERM, forward)
        signal.signal(signal.SIGINT, forward)
        watcher = threading.Thread(target=self.watch, daemon=True)
        started = time.monotonic()
        watcher.start()
        status = child.wait()
        self.stopped.set()
        watcher.join(SAMPLE_TIMEOUT + 5)
        final = self.sample()
        self.record(final)
        document = {
            "schema": SESSION_EVIDENCE_SCHEMA,
            "session": "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11" if os.environ.get("DISPLAY") else None,
            "display": os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"),
            "command": command,
            "returncode": status,
            "seconds": round(time.monotonic() - started, 1),
            "interval": self.interval,
            "samples": self.samples,
            "applications": self.applications,
            "final": final,
        }
        (self.output / "atspi.json").write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # A command a signal ended exits as a shell reports it: 128 plus the signal.
        return 128 - status if status < 0 else status


def _session_evidence_main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tests.harness.gui session-evidence",
        description="Record a headless GUI session's accessibility tree while a command runs in it.",
    )
    parser.add_argument("--output", type=Path, help="directory for atspi.json")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between samples")
    parser.add_argument("--snapshot", action="store_true", help="print one tree snapshot as JSON and exit")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- then the command to run")
    options = parser.parse_args(arguments)
    if options.snapshot:
        print(json.dumps(AccessibilityTreeWalker().snapshot()))
        return 0
    command = options.command[1:] if options.command[:1] == ["--"] else options.command
    if options.output is None or not command or not 0 < options.interval <= 3600:
        parser.error("--output, an interval in (0, 3600] and a command after -- are required")
    return SessionEvidence(options.output, options.interval).run(command)


def main(argv: list[str] | None = None) -> int:
    raw = sys.argv[1:] if argv is None else list(argv)
    if raw[:1] == ["status-notifier-watcher"]:
        return _status_notifier_watcher_main(raw[1:])
    if raw[:1] == ["session-evidence"]:
        return _session_evidence_main(raw[1:])
    if raw[:1] == ["e40"]:
        return _e40_main(raw[1:])
    if raw[:1] == ["wayland-preview"]:
        return _wayland_preview_main(raw[1:])

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    provider = commands.add_parser("provider", help="run the compiler against a native GUI fixture data root")
    provider.add_argument("root", type=Path)
    provider.add_argument("arguments", nargs=argparse.REMAINDER)
    run = commands.add_parser("run", help="run one GUI shard partition cell")
    run.add_argument("--session", choices=("x11", "wayland", "macos"), required=True)
    run.add_argument("--index", type=int, default=0)
    run.add_argument("--count", type=int, default=1)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--skip-report", type=Path, required=True)
    run.add_argument("--selectors", nargs="+", required=True)
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    aggregate = commands.add_parser("aggregate", help="verify disjoint union across GUI partition cells")
    aggregate.add_argument("--session", choices=("x11", "wayland", "macos"), required=True)
    aggregate.add_argument("--count", type=int, required=True)
    aggregate.add_argument("--revision", required=True)
    aggregate.add_argument("--input", type=Path, required=True)
    aggregate.add_argument("--output", type=Path, required=True)
    commands.add_parser("e40", help="run a serial E40 qualification cell")
    commands.add_parser("wayland-preview", help="build a public Linux Wayland Library.GUI executable")
    commands.add_parser("status-notifier-watcher", help="host a stand-in StatusNotifierWatcher on D-Bus")
    commands.add_parser("session-evidence", help="sample the AT-SPI accessibility tree while running a command")
    args = parser.parse_args(raw)
    if args.command == "provider":
        return GUIProviderRoot.compile(args.root, args.arguments)
    try:
        if args.command == "run":
            GUIShardRun(
                args.session,
                args.index,
                args.count,
                args.output,
                args.skip_report,
                args.selectors,
                args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments,
            ).run()
        else:
            receipt = GUIPartition.aggregate(args.input, args.session, args.count, args.revision)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(receipt, indent=2) + "\n")
    except Exception as error:
        if args.command == "aggregate":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(
                    {
                        "schema": "btrc.gui-union/1",
                        "session": args.session,
                        "revision": args.revision,
                        "count": args.count,
                        "status": "failed",
                        "error": str(error),
                    },
                    indent=2,
                )
                + "\n"
            )
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
