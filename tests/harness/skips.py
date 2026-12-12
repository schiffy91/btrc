"""Expected-skip manifests, and the gate that fails a run on an unexpected skip.

Every gate's pytest session writes a skip report (``tests/harness/skips.py``
collects it): every test's outcome, every skip with its reason and location,
the environment variables and tools that gate skips, and every capability
gate a test evaluated. This module classifies those skips against the
runner's expected-skip manifest and fails the gate on any skip the manifest
does not explain.

Runners
-------
``macos`` (the acceptance Mac), ``macos-hosted`` (GitHub's hosted macOS
runners, which ``macos.yml`` names), ``linux-hosted`` (direct hosted Ubuntu
test sessions, including the provisioned Android JNI harness),
``linux-devcontainer`` (the CI and
``make linux-ci`` container), ``linux`` (a physical Linux desktop outside any
container; its manifest qualifies the headless ``make test`` there),
``windows``, and later the ``ios`` and ``android`` executors. A run names its
runner through ``BTRC_TEST_RUNNER``, or it is detected from the host; a Darwin
host detects as ``macos``, so a hosted runner must name itself. Each runner's
manifest is ``.github/ci/expected-skips/<runner>.json``.

A hosted runner is a CI image of a platform whose acceptance host is another
runner (``HOSTED_RUNNERS``). Everything the image can run, it runs: its
manifest may expect only ``platform`` skips (tests for another OS) and
``hardware`` skips (a device the image lacks), and each hardware rule names
the acceptance host in ``covered_by``.

Manifest schema ``btrc.expected-skips/1``
-----------------------------------------
``schema``        ``btrc.expected-skips/1``
``runner``        the runner the manifest qualifies; matches the file name.
``enforce``       true: an unexpected skip fails the gate. false: report only,
                  for a runner whose manifest is still being established.
``description``   what this runner is and how it was qualified.
``rules``         list; a skip takes the first rule that matches it.
  ``id``          unique kebab-case name.
  ``files``       fnmatch globs on the node id's file (the part before ``::``).
  ``nodes``       optional fnmatch globs on the whole node id, to split a
                  file whose skips are covered differently.
  ``reason``      a regular expression searched in the skip reason.
  ``category``    ``platform`` (the test is for another OS) |
                  ``missing-tool`` | ``missing-sdk`` |
                  ``provider-configuration`` (an environment-configured
                  provider is absent) | ``capability`` (a host capability
                  probe found it absent) | ``runtime-probe`` (a sanitizer or
                  runtime does not start here) | ``hardware`` (a device is
                  absent: ``gating.capabilities`` names it from
                  ``HARDWARE_CAPABILITIES``, and ``covered_by`` names a runner
                  that has it).
  ``gating``      optional ``{"env": [...], "tools": [...], "capabilities":
                  [...]}``: what would have to change for the test to run.
  ``covered_by``  the runners that do run these tests; ``[]`` marks them
                  uncovered, which is a gap the report shows, not a pass.
  ``note``        why the skip is expected on this runner.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import functools
import json
import os
import platform
import re
import shlex
import shutil
import socket
import subprocess
import sys
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

try:
    import pytest
except ImportError:  # pragma: no cover - bare Python CI jobs without pytest
    pytest = None

from tests.harness.toolchains import TOOL_TIMEOUT


def _hookimpl(**kwargs: Any):
    return pytest.hookimpl(**kwargs) if pytest is not None else (lambda func: func)


# ---------------------------------------------------------------------------
# Host- and target-capability probes
# ---------------------------------------------------------------------------

CAPABILITY_DIRECTIVE = "BTRC_TEST_REQUIRES:"
HOST_CAPABILITIES = frozenset({"loopback-listener"})
TARGET_CAPABILITIES = frozenset(
    {
        "android-emulator",
        "audio-loopback",
        "ios-simulator",
        "physical-device",
        "wayland",
        "windows-native",
        "x11",
    }
)
# A program that declares one of these checks the facility itself when it
# runs: without it, it exits PROGRAM_SKIP_STATUS and prints "SKIP: <reason>"
# (docs/design/gpu-native.md, section 9.7), which the runner reports as a skip.
RUNTIME_CAPABILITIES = frozenset({"gpu"})
KNOWN_CAPABILITIES = HOST_CAPABILITIES | TARGET_CAPABILITIES | RUNTIME_CAPABILITIES
PROGRAM_SKIP_STATUS = 77
PROGRAM_SKIP_PREFIX = "SKIP: "
GRANTED_CAPABILITIES_VARIABLE = "BTRC_TEST_CAPABILITIES"


class CapabilityGateLog:
    """Every capability verdict reached in this process, until the skip ledger drains it."""

    _pending: ClassVar[list[dict[str, Any]]] = []

    @classmethod
    def record(cls, capability: str, error: str | None) -> str | None:
        """Note one verdict against the running test, and return `error` unchanged."""

        current = os.environ.get("PYTEST_CURRENT_TEST", "")
        cls._pending.append(
            {
                "capability": capability,
                "available": error is None,
                "reason": error,
                "nodeid": current.rsplit(" (", 1)[0] if current else None,
            }
        )
        return error

    @classmethod
    def drain(cls) -> list[dict[str, Any]]:
        drained = list(cls._pending)
        cls._pending.clear()
        return drained

    @classmethod
    def gate[**P, R](cls, capability: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record a probe's verdict: its result is an error string, or a (value, error) pair."""

        def decorate(probe: Callable[P, R]) -> Callable[P, R]:
            @functools.wraps(probe)
            def evaluate(*args: P.args, **kwargs: P.kwargs) -> R:
                result = probe(*args, **kwargs)
                cls.record(capability, result[1] if isinstance(result, tuple) else result)
                return result

            return evaluate

        return decorate


class TargetCapabilities:
    """Executor facilities a test may require; each is absent until a runner grants it."""

    def __init__(self, environ: Mapping[str, str] | None = None, host: str | None = None) -> None:
        self.environ = os.environ if environ is None else environ
        self.host = sys.platform if host is None else host

    def granted(self) -> frozenset[str]:
        raw = self.environ.get(GRANTED_CAPABILITIES_VARIABLE, "")
        return frozenset(name.strip() for name in raw.split(",") if name.strip())

    def error(self, capability: str) -> str | None:
        """Return why `capability` is unavailable to this runner, or None."""

        if capability not in TARGET_CAPABILITIES:
            raise ValueError(f"unknown target capability: {capability}")
        if capability not in self.granted():
            return (
                f"{capability} is not granted to this runner: an executor that provides it "
                f"sets {GRANTED_CAPABILITIES_VARIABLE}={capability}"
            )
        if problem := self.precondition_error(capability):
            return f"{capability} is granted but unavailable: {problem}"
        return None

    def precondition_error(self, capability: str) -> str | None:
        """The host-side fact a granted capability still depends on."""

        if capability == "windows-native" and self.host not in {"win32", "cygwin"}:
            return "the host is not Windows"
        if capability == "ios-simulator" and self.host != "darwin":
            return "iOS simulators run only on a macOS host"
        if capability == "wayland" and not self.environ.get("WAYLAND_DISPLAY"):
            return "WAYLAND_DISPLAY is unset"
        if capability == "x11" and not self.environ.get("DISPLAY"):
            return "DISPLAY is unset"
        return None


def program_skip_reason(returncode: int, stdout: str, stderr: str) -> str | None:
    """The reason a corpus program gave for skipping itself, or None when it did not.

    A program skips by exiting PROGRAM_SKIP_STATUS after printing one line
    ``SKIP: <reason>`` on stdout or stderr; a GPU program does so when no
    GPU device is present ("SKIP: requires a GPU device").
    """
    if returncode != PROGRAM_SKIP_STATUS:
        return None
    for line in (*stdout.splitlines(), *stderr.splitlines()):
        if line.startswith(PROGRAM_SKIP_PREFIX) and line[len(PROGRAM_SKIP_PREFIX) :].strip():
            return line[len(PROGRAM_SKIP_PREFIX) :].strip()
    return None


def target_capability_error(capability: str) -> str | None:
    """Return why a target capability is absent for this process, recording the verdict."""
    return CapabilityGateLog.record(capability, TargetCapabilities().error(capability))


class PkgConfig:
    """Bounded pkg-config queries that report a missing tool as an absent package."""

    @staticmethod
    def flags(package: str) -> tuple[list[str], str | None]:
        """Compile and link flags for `package`, or why they are unavailable."""
        tool = shutil.which("pkg-config")
        if tool is None:
            return [], "pkg-config is not installed"
        try:
            result = subprocess.run(
                [tool, "--cflags", "--libs", package], capture_output=True, text=True, timeout=TOOL_TIMEOUT
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return [], f"pkg-config failed for {package}: {error}"
        if result.returncode != 0:
            return [], f"pkg-config cannot find {package}"
        return shlex.split(result.stdout), None

    @classmethod
    def missing(cls, package: str) -> str | None:
        """Why `package` is unavailable through pkg-config, or None."""
        return cls.flags(package)[1]


def declared_capabilities(source_path: str | Path) -> frozenset[str]:
    """Read explicit host requirements declared by a corpus source."""
    required: set[str] = set()
    with open(source_path) as source:
        for line in source:
            _, marker, values = line.partition(CAPABILITY_DIRECTIVE)
            if not marker:
                continue
            required.update(value.strip() for value in values.split(",") if value.strip())
    unknown = required - KNOWN_CAPABILITIES
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ValueError(f"Unknown corpus capability in {source_path}: {names}")
    return frozenset(required)


@CapabilityGateLog.gate("loopback-listener")
def loopback_listener_error() -> str | None:
    """Return why an ephemeral IPv4 loopback listener cannot be created."""
    try:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except OSError as error:
        return _socket_error("socket creation", error)
    with listener:
        try:
            listener.bind(("127.0.0.1", 0))
        except OSError as error:
            return _socket_error("bind", error)
        try:
            listener.listen(1)
        except OSError as error:
            return _socket_error("listen", error)
    return None


def _socket_error(operation: str, error: OSError) -> str:
    detail = error.strerror or str(error)
    errno = f" (errno {error.errno})" if error.errno is not None else ""
    return f"IPv4 loopback listeners are unavailable: {operation} failed: {detail}{errno}"


_TRAY_WATCHER_NAME = "org.kde.StatusNotifierWatcher"


@CapabilityGateLog.gate("native-tray")
def linux_tray_backend_error() -> str | None:
    """Return why a StatusNotifierItem cannot be hosted on this session bus.

    The provider links no D-Bus library (Library.DBus speaks the protocol), so nothing is asked of pkg-config;
    dbus-send is only this probe's way of asking the bus who is on it."""
    dbus_send = shutil.which("dbus-send")
    if dbus_send is None:
        return "native tray backend is unavailable: dbus-send is not installed"
    command = [
        dbus_send,
        "--session",
        "--print-reply",
        "--dest=org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus.NameHasOwner",
        f"string:{_TRAY_WATCHER_NAME}",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"native tray backend is unavailable: {error}"
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit status {result.returncode}"
        return f"native tray backend is unavailable: no session bus ({detail[:200]})"
    if "boolean true" not in result.stdout:
        return f"native tray backend is unavailable: {_TRAY_WATCHER_NAME} is not on the session bus"
    return None


@CapabilityGateLog.gate("native-display")
def linux_display_error() -> str | None:
    """Return why a native Wayland window cannot be opened from this session."""
    return linux_wayland_display_error()


@CapabilityGateLog.gate("native-display-wayland")
def linux_wayland_display_error() -> str | None:
    """Return why a Wayland window cannot be opened from this session, such as
    `.github/ci/headless-session.sh --wayland` provides."""
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        return "native Wayland backend is unavailable: no WAYLAND_DISPLAY"
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not os.path.isabs(display) and not runtime:
        return "native Wayland backend is unavailable: XDG_RUNTIME_DIR is unset"
    socket_path = Path(runtime or "", display)
    if not socket_path.is_socket():
        return f"native Wayland backend is unavailable: no compositor listens at {socket_path}"
    return None


@CapabilityGateLog.gate("native-atspi")
def linux_atspi_error() -> str | None:
    """Return why this session has no AT-SPI accessibility bus to publish or read a tree on."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        # Without an address, libdbus may autolaunch a stray bus on the display.
        return "AT-SPI is unavailable: no session bus (DBUS_SESSION_BUS_ADDRESS is unset)"
    dbus_send = shutil.which("dbus-send")
    if dbus_send is None:
        return "AT-SPI is unavailable: dbus-send is not installed"
    command = [
        dbus_send,
        "--session",
        "--print-reply",
        "--dest=org.a11y.Bus",
        "/org/a11y/bus",
        "org.a11y.Bus.GetAddress",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"AT-SPI is unavailable: {error}"
    if result.returncode != 0 or '"unix:' not in result.stdout:
        detail = result.stderr.strip() or f"exit status {result.returncode}"
        return f"AT-SPI is unavailable: no accessibility bus on the session bus ({detail[:200]})"
    # The launcher caches its address, so a socket another session deleted is still advertised.
    address = result.stdout.split('"unix:', 1)[1].split('"', 1)[0]
    for part in address.split(","):
        key, _, value = part.partition("=")
        if key == "path" and not Path(value).is_socket():
            return f"AT-SPI is unavailable: the accessibility bus socket {value} is gone"
    return None


# ---------------------------------------------------------------------------
# Expected-skip manifests, classification, gate, and coverage
# ---------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[2]
MANIFEST_SCHEMA = "btrc.expected-skips/1"
SKIP_REPORT_SCHEMA = "btrc.skip-report/1"
MANIFEST_ROOT = REPO / ".github" / "ci" / "expected-skips"
RUNNERS = ("macos", "macos-hosted", "linux-hosted", "linux-devcontainer", "linux", "windows", "ios", "android")
CATEGORIES = (
    "platform",
    "missing-tool",
    "missing-sdk",
    "provider-configuration",
    "capability",
    "runtime-probe",
    "hardware",
)
# The devices a hardware-tier skip may wait on: an audio output device, a GPU
# compute adapter, a physical display and a physical (non-simulated) device.
# These name manifest gating, not probes: of them only physical-device is also
# a target capability in tests/harness/skips.py.
HARDWARE_CAPABILITIES = ("coreaudio-device", "gpu-adapter", "physical-display", "physical-device")
# Each hosted runner, and the acceptance host that runs its hardware tier.
HOSTED_RUNNERS = {"macos-hosted": "macos", "linux-hosted": "linux"}
HOSTED_CATEGORIES = ("platform", "hardware")
_RULE_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_ENVIRONMENT_NAME = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9]\b|\b(?:DISPLAY|CC|CXX|SDKROOT)\b")


class SkipLedgerError(ValueError):
    """A manifest or skip report is malformed, or a gate input is missing."""


class RunnerIdentity:
    """Name the runner a test session executes on."""

    VARIABLE = "BTRC_TEST_RUNNER"
    CONTAINER_MARKERS = (Path("/run/.containerenv"), Path("/.dockerenv"))

    @classmethod
    def detect(
        cls,
        environ: Mapping[str, str] | None = None,
        host: str | None = None,
        containerized: bool | None = None,
    ) -> str:
        """The configured runner, or the host's: Linux counts only inside the devcontainer."""

        environ = os.environ if environ is None else environ
        configured = environ.get(cls.VARIABLE, "").strip()
        if configured:
            return configured
        host = sys.platform if host is None else host
        if host == "darwin":
            return "macos"
        if host in {"win32", "cygwin"}:
            return "windows"
        if host.startswith("linux"):
            if containerized is None:
                containerized = any(marker.exists() for marker in cls.CONTAINER_MARKERS)
            return "linux-devcontainer" if containerized else "linux"
        return host


@dataclass(frozen=True, slots=True)
class SkipRule:
    """One documented, expected class of skips on one runner."""

    id: str
    files: tuple[str, ...]
    reason: re.Pattern[str]
    category: str
    covered_by: tuple[str, ...]
    note: str
    nodes: tuple[str, ...] = ()
    gating_env: tuple[str, ...] = ()
    gating_tools: tuple[str, ...] = ()
    gating_capabilities: tuple[str, ...] = ()

    FIELDS = ("id", "files", "nodes", "reason", "category", "gating", "covered_by", "note")

    def matches(self, nodeid: str, reason: str) -> bool:
        path = nodeid.split("::", 1)[0]
        if not any(fnmatch.fnmatchcase(path, pattern) for pattern in self.files):
            return False
        if self.nodes and not any(fnmatch.fnmatchcase(nodeid, pattern) for pattern in self.nodes):
            return False
        return self.reason.search(reason) is not None

    @classmethod
    def from_mapping(cls, data: object, where: str, runner: str) -> SkipRule:
        if not isinstance(data, Mapping):
            raise SkipLedgerError(f"{where}: expected a table")
        unknown = sorted(set(data) - set(cls.FIELDS))
        if unknown:
            raise SkipLedgerError(f"{where}: unknown field(s) {', '.join(unknown)}")
        rule_id = cls._text(data, "id", where)
        if not _RULE_ID.match(rule_id):
            raise SkipLedgerError(f"{where}.id: {rule_id!r} is not kebab-case")
        try:
            reason = re.compile(cls._text(data, "reason", where))
        except re.error as error:
            raise SkipLedgerError(f"{where}.reason: {error}") from None
        category = cls._text(data, "category", where)
        if category not in CATEGORIES:
            raise SkipLedgerError(f"{where}.category: {category!r} is not one of {', '.join(CATEGORIES)}")
        covered_by = cls._texts(data, "covered_by", where, required=True)
        for other in covered_by:
            if other not in RUNNERS:
                raise SkipLedgerError(f"{where}.covered_by: {other!r} is not one of {', '.join(RUNNERS)}")
            if other == runner:
                raise SkipLedgerError(f"{where}.covered_by: a skip on {runner} cannot be covered by {runner}")
        gating = data.get("gating") or {}
        if not isinstance(gating, Mapping) or set(gating) - {"env", "tools", "capabilities"}:
            raise SkipLedgerError(f"{where}.gating: expected env, tools and capabilities lists")
        files = cls._texts(data, "files", where, required=True)
        if not files:
            raise SkipLedgerError(f"{where}.files: name at least one file glob")
        capabilities = cls._texts(gating, "capabilities", f"{where}.gating")
        if category == "hardware":
            if not capabilities or not set(capabilities) <= set(HARDWARE_CAPABILITIES):
                raise SkipLedgerError(
                    f"{where}.gating.capabilities: a hardware rule names its devices from "
                    f"{', '.join(HARDWARE_CAPABILITIES)}"
                )
            if not covered_by:
                raise SkipLedgerError(f"{where}.covered_by: a hardware rule names a runner that has the device")
            # A device is the whole gate: a missing tool or variable is not hardware.
            if gating.get("env") or gating.get("tools"):
                raise SkipLedgerError(f"{where}.gating: a hardware rule is gated by capabilities only")
        return cls(
            id=rule_id,
            files=files,
            nodes=cls._texts(data, "nodes", where),
            reason=reason,
            category=category,
            covered_by=covered_by,
            note=cls._text(data, "note", where),
            gating_env=cls._texts(gating, "env", f"{where}.gating"),
            gating_tools=cls._texts(gating, "tools", f"{where}.gating"),
            gating_capabilities=capabilities,
        )

    @staticmethod
    def _text(data: Mapping[str, Any], name: str, where: str) -> str:
        value = data.get(name)
        if not isinstance(value, str) or not value.strip():
            raise SkipLedgerError(f"{where}.{name}: required non-empty text")
        return value

    @staticmethod
    def _texts(data: Mapping[str, Any], name: str, where: str, *, required: bool = False) -> tuple[str, ...]:
        value = data.get(name)
        if value is None:
            if required:
                raise SkipLedgerError(f"{where}.{name}: required list")
            return ()
        if not isinstance(value, Sequence) or isinstance(value, str):
            raise SkipLedgerError(f"{where}.{name}: expected a list of strings")
        if not all(isinstance(item, str) and item.strip() for item in value):
            raise SkipLedgerError(f"{where}.{name}: expected non-empty strings")
        return tuple(value)


@dataclass(frozen=True, slots=True)
class ExpectedSkipManifest:
    """The skips one runner is allowed to have, each with its covering runners."""

    runner: str
    enforce: bool
    description: str
    rules: tuple[SkipRule, ...]
    path: Path | None = None

    @classmethod
    def path_for(cls, runner: str, root: Path = MANIFEST_ROOT) -> Path:
        return root / f"{runner}.json"

    @classmethod
    def load(cls, path: Path) -> ExpectedSkipManifest:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise SkipLedgerError(f"no expected-skip manifest at {path}") from None
        except json.JSONDecodeError as error:
            raise SkipLedgerError(f"{path}: {error.msg} at line {error.lineno}") from None
        return cls.from_mapping(data, path)

    @classmethod
    def from_mapping(cls, data: object, path: Path | None = None) -> ExpectedSkipManifest:
        where = str(path) if path is not None else "manifest"
        if not isinstance(data, Mapping):
            raise SkipLedgerError(f"{where}: expected a table")
        unknown = sorted(set(data) - {"schema", "runner", "enforce", "description", "rules"})
        if unknown:
            raise SkipLedgerError(f"{where}: unknown field(s) {', '.join(unknown)}")
        if data.get("schema") != MANIFEST_SCHEMA:
            raise SkipLedgerError(f"{where}.schema: expected {MANIFEST_SCHEMA!r}")
        runner = SkipRule._text(data, "runner", where)
        if path is not None and path.stem != runner:
            raise SkipLedgerError(f"{where}: manifest for {runner!r} must be named {runner}.json")
        enforce = data.get("enforce")
        if not isinstance(enforce, bool):
            raise SkipLedgerError(f"{where}.enforce: expected true or false")
        rules_data = data.get("rules")
        if not isinstance(rules_data, Sequence) or isinstance(rules_data, str):
            raise SkipLedgerError(f"{where}.rules: expected a list")
        rules = tuple(
            SkipRule.from_mapping(rule, f"{where}.rules[{index}]", runner) for index, rule in enumerate(rules_data)
        )
        duplicates = sorted(name for name, count in Counter(rule.id for rule in rules).items() if count > 1)
        if duplicates:
            raise SkipLedgerError(f"{where}.rules: duplicate id(s) {', '.join(duplicates)}")
        acceptance = HOSTED_RUNNERS.get(runner)
        for index, rule in enumerate(rules if acceptance is not None else ()):
            if rule.category not in HOSTED_CATEGORIES:
                raise SkipLedgerError(
                    f"{where}.rules[{index}].category: the hosted runner {runner} expects only "
                    f"{' and '.join(HOSTED_CATEGORIES)} skips, not {rule.category!r}"
                )
            if rule.category == "hardware" and acceptance not in rule.covered_by:
                raise SkipLedgerError(
                    f"{where}.rules[{index}].covered_by: a {runner} hardware skip must be covered by {acceptance}"
                )
            # A test for another OS cannot run on this one's acceptance host either.
            if rule.category == "platform" and acceptance in rule.covered_by:
                raise SkipLedgerError(
                    f"{where}.rules[{index}].covered_by: a {runner} platform skip must not be covered by {acceptance}"
                )
        return cls(
            runner=runner,
            enforce=enforce,
            description=SkipRule._text(data, "description", where),
            rules=rules,
            path=path,
        )

    def classify(self, nodeid: str, reason: str) -> SkipRule | None:
        return next((rule for rule in self.rules if rule.matches(nodeid, reason)), None)


@dataclass(frozen=True, slots=True)
class SkipClassification:
    """One skip, and the rule that expects it (or None)."""

    nodeid: str
    when: str
    location: str | None
    reason: str
    rule: SkipRule | None
    gating_env: Mapping[str, str] = field(default_factory=dict)

    @property
    def expected(self) -> bool:
        return self.rule is not None

    @property
    def covered_by(self) -> tuple[str, ...] | None:
        return self.rule.covered_by if self.rule is not None else None

    def to_mapping(self) -> dict[str, Any]:
        return {
            "rule": self.rule.id if self.rule else None,
            "category": self.rule.category if self.rule else None,
            "covered_by": list(self.rule.covered_by) if self.rule else None,
            "expected": self.expected,
            "gating_env": dict(self.gating_env),
        }


class SkipClassifier:
    """Classify every skip in a skip report against a runner's manifest."""

    def __init__(self, manifest: ExpectedSkipManifest) -> None:
        self.manifest = manifest

    @staticmethod
    def environment_names(reason: str) -> list[str]:
        """Environment variables a skip reason names, such as BTRC_NATIVE_PROVIDER_CC."""

        return sorted(set(_ENVIRONMENT_NAME.findall(reason)))

    def classify(self, report: Mapping[str, Any]) -> list[SkipClassification]:
        presence = report.get("environment") or {}
        result = []
        for skip in report.get("skips") or ():
            reason = skip.get("reason") or ""
            rule = self.manifest.classify(skip["nodeid"], reason)
            names = set(self.environment_names(reason))
            if rule is not None:
                names.update(rule.gating_env)
            result.append(
                SkipClassification(
                    nodeid=skip["nodeid"],
                    when=skip.get("when") or "call",
                    location=skip.get("location"),
                    reason=reason,
                    rule=rule,
                    gating_env={name: presence.get(name, "unset") for name in sorted(names)},
                )
            )
        return result

    def annotate(self, report: dict[str, Any]) -> None:
        """Record each skip's rule, coverage and gating environment in the report itself."""

        for skip, classification in zip(report.get("skips") or (), self.classify(report)):
            skip.update(classification.to_mapping())
        report["manifest"] = {
            "path": self.manifest.path.relative_to(REPO).as_posix()
            if self.manifest.path is not None and self.manifest.path.is_relative_to(REPO)
            else (str(self.manifest.path) if self.manifest.path else None),
            "runner": self.manifest.runner,
            "enforce": self.manifest.enforce,
        }


class SkipReport:
    """Read one skip report written by the collector."""

    @staticmethod
    def load(path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise SkipLedgerError(f"no skip report at {path}; the gate's pytest session writes it") from None
        except json.JSONDecodeError as error:
            raise SkipLedgerError(f"{path}: {error.msg}") from None
        if not isinstance(data, dict) or data.get("schema") != SKIP_REPORT_SCHEMA:
            raise SkipLedgerError(f"{path}: not a {SKIP_REPORT_SCHEMA} report")
        for name in ("runner", "tests", "skips", "counts"):
            if name not in data:
                raise SkipLedgerError(f"{path}: missing {name!r}")
        return data


@dataclass
class GateOutcome:
    """What one gate run found across its reports."""

    lines: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


class SkipGate:
    """Fail when a report has a skip its runner's manifest does not expect."""

    def __init__(self, manifest_root: Path = MANIFEST_ROOT, runner: str | None = None) -> None:
        self.manifest_root = manifest_root
        self.runner = runner
        self._manifests: dict[str, ExpectedSkipManifest] = {}

    def manifest(self, runner: str) -> ExpectedSkipManifest:
        if runner not in self._manifests:
            path = ExpectedSkipManifest.path_for(runner, self.manifest_root)
            if not path.exists():
                raise SkipLedgerError(
                    f"no expected-skip manifest for runner {runner!r} ({path}); "
                    f"set {RunnerIdentity.VARIABLE} to a qualified runner or add the manifest"
                )
            self._manifests[runner] = ExpectedSkipManifest.load(path)
        return self._manifests[runner]

    def check(self, paths: Iterable[Path], *, list_skips: bool = False) -> GateOutcome:
        outcome = GateOutcome()
        matched: dict[str, set[str]] = {}
        for path in paths:
            try:
                report = SkipReport.load(path)
                runner = self.runner or report["runner"]
                manifest = self.manifest(runner)
            except SkipLedgerError as error:
                outcome.failures.append(str(error))
                outcome.lines.append(f"skip gate: {error}")
                continue
            # The gate classifies afresh: the collector's own annotation, or its
            # classification_error, describes the manifest as it was then.
            classifications = SkipClassifier(manifest).classify(report)
            matched.setdefault(runner, set()).update(item.rule.id for item in classifications if item.rule)
            self._summarize(path, report, manifest, classifications, outcome, list_skips)
        for runner, used in sorted(matched.items()):
            idle = [rule.id for rule in self.manifest(runner).rules if rule.id not in used]
            if idle:
                outcome.lines.append(f"  rules with no skip in these reports ({runner}): {', '.join(idle)}")
        return outcome

    @staticmethod
    def _summarize(
        path: Path,
        report: Mapping[str, Any],
        manifest: ExpectedSkipManifest,
        classifications: list[SkipClassification],
        outcome: GateOutcome,
        list_skips: bool,
    ) -> None:
        counts = report.get("counts") or {}
        unexpected = [item for item in classifications if not item.expected]
        covered = sum(1 for item in classifications if item.covered_by)
        uncovered = sum(1 for item in classifications if item.expected and not item.covered_by)
        mode = "enforced" if manifest.enforce else "report-only"
        outcome.lines.append(
            f"skip gate: {path} (runner {manifest.runner}, {mode}): "
            f"{counts.get('passed', 0)} passed, {counts.get('failed', 0)} failed, "
            f"{counts.get('error', 0)} errors, {len(classifications)} skipped "
            f"({len(classifications) - len(unexpected)} expected, {len(unexpected)} unexpected; "
            f"{covered} covered by another runner, {uncovered} uncovered)"
        )
        by_rule = Counter(item.rule.id for item in classifications if item.rule)
        for rule in manifest.rules:
            if by_rule[rule.id]:
                covering = ", ".join(rule.covered_by) or "uncovered"
                outcome.lines.append(f"  {by_rule[rule.id]:5d}  {rule.id:42} {rule.category:22} {covering}")
        if manifest.enforce or list_skips:
            for item in unexpected:
                where = f" at {item.location}" if item.location else ""
                outcome.lines.append(f"  UNEXPECTED {item.nodeid} ({item.when}){where}: {item.reason}")
                if manifest.enforce:
                    outcome.failures.append(f"{item.nodeid}: unexpected skip on {manifest.runner}: {item.reason}")
        else:
            # A manifest still being established would print thousands of
            # lines; group what it does not yet explain by file and reason.
            groups = Counter((item.nodeid.split("::", 1)[0], item.reason.splitlines()[0][:160]) for item in unexpected)
            for (path, reason), count in sorted(groups.items()):
                outcome.lines.append(f"  UNEXPECTED {count:5d}  {path}: {reason}")
        if list_skips:
            for item in classifications:
                covering = (", ".join(item.covered_by) or "uncovered") if item.expected else "UNEXPECTED"
                outcome.lines.append(f"  {item.nodeid}  [{covering}]")


class SkipCoverage:
    """Check skip reports against each other: shard partitions and covered_by claims."""

    @staticmethod
    def tests(reports: Iterable[Mapping[str, Any]]) -> dict[str, str]:
        merged: dict[str, str] = {}
        for report in reports:
            merged.update(report.get("tests") or {})
        return merged

    @classmethod
    def partition(cls, whole: list[Mapping[str, Any]], shards: list[Mapping[str, Any]]) -> tuple[list[str], list[str]]:
        """Node ids the shards miss, and node ids only the shards ran."""

        expected = set(cls.tests(whole))
        actual = set(cls.tests(shards))
        return sorted(expected - actual), sorted(actual - expected)

    @staticmethod
    def claims(reports: list[Mapping[str, Any]]) -> tuple[list[str], list[str], int]:
        """Contradicted claims, claims with no report to check, and the count confirmed."""

        by_runner: dict[str, dict[str, str]] = {}
        for report in reports:
            by_runner.setdefault(report["runner"], {}).update(report.get("tests") or {})
        contradicted, unchecked, confirmed = [], [], 0
        for report in reports:
            for skip in report.get("skips") or ():
                for runner in skip.get("covered_by") or ():
                    outcomes = by_runner.get(runner)
                    if outcomes is None:
                        unchecked.append(f"{skip['nodeid']}: no {runner} report")
                    elif outcomes.get(skip["nodeid"]) == "passed":
                        confirmed += 1
                    else:
                        state = outcomes.get(skip["nodeid"], "not collected")
                        contradicted.append(f"{skip['nodeid']}: claimed covered by {runner}, which {state} it")
        return contradicted, unchecked, confirmed


# ---------------------------------------------------------------------------
# Pytest skip-ledger collector plugin
# ---------------------------------------------------------------------------

DEFAULT_REPORT = REPO / "build" / "skip-report.json"
GATES_PROPERTY = "btrc.capability-gates"
GUI_IDENTITY_PROPERTY = "btrc.gui-report-identity"
_GUI_IDENTITY = pytest.StashKey[tuple[str, str, str]]() if pytest is not None else None

# Variables whose presence decides whether some test runs. Only presence is
# recorded: values hold private paths, and a report is uploaded from CI.
_GATING_VARIABLES = (
    "CC",
    "CXX",
    "DBUS_SESSION_BUS_ADDRESS",
    "DEVELOPER_DIR",
    "DISPLAY",
    "PKG_CONFIG_PATH",
    "SDKROOT",
    "WAYLAND_DISPLAY",
    "XDG_RUNTIME_DIR",
)
# Values of these are configuration words, not paths, and say which run this was.
_RECORDED_VALUES = frozenset(
    {
        "BTRC_CC",
        "BTRC_CFLAGS",
        "BTRC_SKIP_AUDIO_TESTS",
        "BTRC_TEST_CAPABILITIES",
        "BTRC_TEST_MODULE_UNITS",
        "BTRC_TEST_RUNNER",
    }
)
_TOOLS = (
    "cc",
    "clang",
    "gcc",
    "lldb",
    "naga",
    "pkg-config",
    "podman",
    "wine",
    "wine64",
    "xcrun",
    "zig",
)


class TestReportForwarder:
    """Forward capability verdicts and exact source identities across workers."""

    @_hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        originals = {id(item): item.nodeid for item in items}
        result = yield
        for item in items:
            original = originals[id(item)]
            if item.nodeid == original:
                continue
            groups = {
                str(mark.args[0] if mark.args else mark.kwargs.get("name", "default"))
                for mark in item.iter_markers("xdist_group")
            }
            if not groups:
                continue
            # A journey can claim both GUI leases. Only Darwin schedules
            # such a test in the AppKit group (see tests/conftest.py).
            if (
                sys.platform == "darwin"
                and item.get_closest_marker("macos_gui") is not None
                and groups != {"macos_gui"}
            ):
                raise pytest.UsageError(f"{original}: inconsistent AppKit scheduling identity")
            suffix = "@" + "_".join(sorted(groups))
            if item.nodeid != original + suffix:
                raise pytest.UsageError(f"{original}: inconsistent grouped scheduling identity")
            item.stash[_GUI_IDENTITY] = (original, item.nodeid, suffix)
        return result

    @_hookimpl(wrapper=True)
    def pytest_report_to_serializable(self, report):
        data = yield
        identity = getattr(report, "btrc_gui_identity", None)
        if identity is None:
            return data
        original, scheduled, suffix = identity
        if (
            not suffix.startswith("@")
            or len(suffix) == 1
            or scheduled != original + suffix
            or report.nodeid != scheduled
            or data is None
            or data.get("nodeid") != scheduled
        ):
            raise ValueError("Inconsistent grouped report identity")
        # xdist checks the live report against the scheduled item after this
        # hook. Only its serialized copy may carry the canonical source ID.
        copied = dict(data)
        copied["nodeid"] = original
        properties = []
        for name, value in data.get("user_properties", ()):
            if name == GUI_IDENTITY_PROPERTY:
                raise ValueError("Duplicate grouped report identity")
            if name == GATES_PROPERTY:
                gates = json.loads(value)
                value = json.dumps(
                    [{**gate, "nodeid": original} if gate.get("nodeid") == scheduled else gate for gate in gates]
                )
            properties.append((name, value))
        properties.append((GUI_IDENTITY_PROPERTY, json.dumps({"original": original, "scheduled": scheduled})))
        copied["user_properties"] = properties
        return copied

    @_hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        identity = item.stash.get(_GUI_IDENTITY, None)
        if identity is not None:
            if report.nodeid != identity[1]:
                raise ValueError("Changed grouped report identity")
            report.btrc_gui_identity = identity
        gates = CapabilityGateLog.drain()
        if gates:
            report.user_properties.append((GATES_PROPERTY, json.dumps(gates)))
        return report


class SkipLedger:
    """Collect outcomes, skips and capability gates; write the classified report."""

    def __init__(self, config: pytest.Config, path: Path) -> None:
        self.config = config
        self.path = path
        self.started = datetime.datetime.now(datetime.UTC)
        raw_failure_path = config.getoption("--failure-report")
        self.failure_path = Path(raw_failure_path) if raw_failure_path else None
        if self.failure_path is not None and not self.failure_path.is_absolute():
            self.failure_path = Path(config.invocation_params.dir) / self.failure_path
        raw_progress_path = config.getoption("--progress-report")
        self.progress_journal_path = Path(raw_progress_path) if raw_progress_path else None
        if self.progress_journal_path is not None and not self.progress_journal_path.is_absolute():
            self.progress_journal_path = Path(config.invocation_params.dir) / self.progress_journal_path
        journal_enabled = self.failure_path is not None or self.progress_journal_path is not None
        self.journal_session = uuid.uuid4().hex if journal_enabled else None
        self.journal_revision = self._revision() if journal_enabled else None
        self.progress_path = self.failure_path.with_suffix(".progress.json") if self.failure_path is not None else None
        self.active_tests: dict[str, dict[str, Any]] = {}
        self.completed_tests = 0
        self.collection_failures: set[tuple[str, str, tuple[tuple[str, str], ...]]] = set()
        # The environment the session was started with, before any fixture changes it.
        self.environment = {
            name: (os.environ[name] if name in _RECORDED_VALUES else "set")
            for name in sorted(os.environ)
            if name.startswith("BTRC_") or name in _GATING_VARIABLES
        }
        self.tests: dict[str, str] = {}
        self.skips: dict[str, dict[str, Any]] = {}
        self.gates: dict[tuple[str, str], dict[str, Any]] = {}

    @staticmethod
    def add_options(parser: pytest.Parser) -> None:
        parser.addoption(
            "--skip-report",
            action="store",
            default=None,
            help="where this session writes its skip report (default: build/skip-report.json)",
        )
        parser.addoption(
            "--failure-report",
            action="store",
            default=None,
            help="append failed reports to diagnostic JSONL and print them immediately (controller only)",
        )
        parser.addoption(
            "--progress-report",
            action="store",
            default=None,
            help="append test starts, completed phases and finishes to diagnostic JSONL (controller only)",
        )

    @classmethod
    def install(cls, config: pytest.Config) -> None:
        config.pluginmanager.register(TestReportForwarder(), "btrc-test-reports")
        if hasattr(config, "workerinput") or config.option.collectonly:
            return
        raw = config.getoption("--skip-report")
        path = Path(raw) if raw else DEFAULT_REPORT
        if not path.is_absolute():
            path = Path(config.invocation_params.dir) / path
        if getattr(config.option, "xmlpath", "") is None:
            # Each gate's session leaves a JUnit file beside its skip report, so a
            # run's per-test timings can be read back; --junitxml still wins.
            config.option.xmlpath = str(path.with_name(path.stem.replace("skip-report", "junit", 1) + ".xml"))
        config.pluginmanager.register(cls(config, path), "btrc-skip-ledger")

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self._failure(report)
        self._progress_report(report)
        self._gates(report)
        nodeid = report.nodeid
        current = self.tests.get(nodeid)
        outcome = self._outcome(report)
        if outcome is not None and (current is None or self._rank(outcome) >= self._rank(current)):
            self.tests[nodeid] = outcome
        if report.skipped and not hasattr(report, "wasxfail"):
            self._skip(nodeid, report.when, report.longrepr)

    def pytest_sessionstart(self, session: pytest.Session) -> None:
        self._write_progress()

    def pytest_runtest_logstart(self, nodeid: str, location) -> None:
        self._progress("start", nodeid)
        if self.progress_path is None:
            return
        self.active_tests[nodeid] = {
            "nodeid": nodeid,
            "started_at": datetime.datetime.now(datetime.UTC).isoformat(),
            "waiting_for": "setup report",
            "last_report": None,
        }
        self._write_progress()

    def pytest_runtest_logfinish(self, nodeid: str, location) -> None:
        self._progress("finish", nodeid)
        if self.progress_path is None:
            return
        if self.active_tests.pop(nodeid, None) is not None:
            self.completed_tests += 1
        self._write_progress()

    def _progress_report(self, report: pytest.TestReport) -> None:
        if self.progress_path is None and self.progress_journal_path is None:
            return
        scheduled = report.nodeid
        for name, value in report.user_properties:
            if name == GUI_IDENTITY_PROPERTY:
                identity = json.loads(value)
                if identity["original"] != report.nodeid:
                    raise ValueError("Inconsistent grouped progress identity")
                scheduled = identity["scheduled"]
        self._progress(
            "phase",
            scheduled,
            nodeid=report.nodeid,
            phase=report.when,
            outcome=report.outcome,
            duration_seconds=report.duration,
        )
        active = self.active_tests.get(scheduled)
        if active is None:
            return
        active["nodeid"] = report.nodeid
        active["last_report"] = {
            "phase": report.when,
            "outcome": report.outcome,
            "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(),
        }
        active["waiting_for"] = (
            "finish notification"
            if report.when == "teardown"
            else "call report"
            if report.when == "setup" and report.passed
            else "teardown report"
        )
        self._write_progress()

    def _write_progress(self, *, exitstatus: int | None = None) -> None:
        if self.progress_path is None:
            return
        snapshot = {
            "schema": "btrc.test-progress/1",
            "session": self.journal_session,
            "revision": self.journal_revision,
            "pid": os.getpid(),
            "started_at": self.started.isoformat(),
            "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(),
            "status": "running" if exitstatus is None else "finished",
            "exitstatus": exitstatus,
            "completed_tests": self.completed_tests,
            "active_tests": self.active_tests,
        }
        self.progress_path.parent.mkdir(parents=True, exist_ok=True)
        staged = self.progress_path.with_name(f".{self.progress_path.name}.{os.getpid()}.partial")
        staged.write_text(json.dumps(snapshot, sort_keys=True) + "\n", encoding="utf-8")
        staged.replace(self.progress_path)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        self._failure(report)
        if report.skipped:
            self.tests[report.nodeid] = "skipped"
            self._skip(report.nodeid, "collect", report.longrepr)
        elif report.failed:
            self.tests[report.nodeid] = "error"

    def _progress(self, event: str, scheduled_nodeid: str, **details: Any) -> None:
        if self.progress_journal_path is None:
            return
        record = {
            "schema": "btrc.test-progress/1",
            "session": self.journal_session,
            "started_at": self.started.isoformat(),
            "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(),
            "revision": self.journal_revision,
            "pid": os.getpid(),
            "event": event,
            "scheduled_nodeid": scheduled_nodeid,
            **details,
        }
        self.progress_journal_path.parent.mkdir(parents=True, exist_ok=True)
        with self.progress_journal_path.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(record, ensure_ascii=True) + "\n")
            journal.flush()
        if event == "start":
            print(f"\nBTRC test started {scheduled_nodeid}", flush=True)

    def _failure(self, report: pytest.TestReport | pytest.CollectReport) -> None:
        if self.failure_path is None or not report.failed:
            return
        phase = getattr(report, "when", "collect")
        traceback = report.longreprtext
        sections = list(report.sections)
        if phase == "collect":
            # Each xdist worker collects the suite. Equivalent deserialized
            # longrepr objects do not necessarily compare equal in xdist.
            identity = (report.nodeid, traceback, tuple(sections))
            if identity in self.collection_failures:
                return
            self.collection_failures.add(identity)
        # The controller receives canonical worker reports. Printing here also
        # retains evidence when a job timeout prevents the artifact upload.
        lines = [f"\nBTRC immediate failure [{phase}] {report.nodeid}", traceback]
        for title, content in sections:
            lines.extend((f"--- {title} ---", content))
        print("\n".join(lines), flush=True)
        record = {
            "schema": "btrc.failure-report/1",
            "session": self.journal_session,
            "started_at": self.started.isoformat(),
            "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(),
            "revision": self.journal_revision,
            "pid": os.getpid(),
            "nodeid": report.nodeid,
            "phase": phase,
            "longrepr": traceback,
            "sections": sections,
        }
        self.failure_path.parent.mkdir(parents=True, exist_ok=True)
        # Each record is self-contained, including its invocation identity.
        # Append preserves earlier sessions when a matrix target reuses a path.
        with self.failure_path.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(record, ensure_ascii=True) + "\n")
            journal.flush()

    @_hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        report = self.report(int(exitstatus))
        try:
            runner = report["runner"]
            path = ExpectedSkipManifest.path_for(runner)
            if path.exists():
                SkipClassifier(ExpectedSkipManifest.load(path)).annotate(report)
            else:
                report["classification_error"] = f"no expected-skip manifest for runner {runner!r}"
        except Exception as error:  # the report must still be written; the gate classifies afresh
            report["classification_error"] = f"{type(error).__name__}: {error}"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staged = self.path.with_name(f".{self.path.name}.{os.getpid()}.partial")
        staged.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        staged.replace(self.path)
        self._write_progress(exitstatus=int(exitstatus))

    def report(self, exitstatus: int) -> dict[str, Any]:
        counts = Counter(self.tests.values())
        return {
            "schema": SKIP_REPORT_SCHEMA,
            "runner": RunnerIdentity.detect(),
            "created_at": self.started.isoformat(timespec="seconds"),
            "finished_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "revision": self._revision(),
            "host": {
                "system": platform.system(),
                "release": platform.release(),
                "machine": platform.machine(),
                "python": platform.python_version(),
            },
            "invocation": {
                "args": list(self.config.invocation_params.args),
                "workers": getattr(self.config.option, "numprocesses", None),
                "exitstatus": exitstatus,
            },
            "environment": self.environment,
            "tools": {tool: shutil.which(tool) is not None for tool in _TOOLS},
            "counts": {
                name: counts.get(name, 0) for name in ("passed", "failed", "error", "skipped", "xfailed", "xpassed")
            },
            "tests": dict(sorted(self.tests.items())),
            "skips": [self.skips[nodeid] for nodeid in sorted(self.skips)],
            "capability_gates": [self.gates[key] for key in sorted(self.gates)],
        }

    @staticmethod
    def _outcome(report: pytest.TestReport) -> str | None:
        if hasattr(report, "wasxfail"):
            return "xfailed" if report.skipped else "xpassed"
        if report.failed:
            return "failed" if report.when == "call" else "error"
        if report.skipped:
            return "skipped"
        return "passed" if report.when == "call" else None

    @staticmethod
    def _rank(outcome: str) -> int:
        # A teardown error outranks the call's pass; a pass never hides a failure.
        return {"passed": 0, "xpassed": 1, "xfailed": 1, "skipped": 2, "failed": 3, "error": 4}[outcome]

    def _skip(self, nodeid: str, when: str, longrepr: object) -> None:
        location, reason = self._location_and_reason(longrepr)
        gate = next(
            (
                gate
                for (gate_node, _), gate in self.gates.items()
                if gate_node == nodeid and not gate["available"] and gate.get("reason") == reason
            ),
            None,
        )
        self.skips[nodeid] = {
            "nodeid": nodeid,
            "when": when,
            "location": location,
            "reason": reason,
            "capability": gate["capability"] if gate else None,
        }

    def _location_and_reason(self, longrepr: object) -> tuple[str | None, str]:
        if isinstance(longrepr, tuple | list) and len(longrepr) == 3:
            path, line, message = longrepr
            reason = str(message).removeprefix("Skipped: ")
            location = Path(str(path))
            if location.is_absolute() and location.is_relative_to(self.config.rootpath):
                location = location.relative_to(self.config.rootpath)
            return f"{location.as_posix()}:{line}", reason
        return None, str(longrepr).removeprefix("Skipped: ")

    def _gates(self, report: pytest.TestReport) -> None:
        for name, value in report.user_properties:
            if name != GATES_PROPERTY:
                continue
            for gate in json.loads(value):
                nodeid = gate.get("nodeid") or report.nodeid
                self.gates[(nodeid, gate["capability"])] = {**gate, "nodeid": nodeid}

    @staticmethod
    def _revision() -> str | None:
        try:
            completed = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            return None
        revision = completed.stdout.strip()
        return revision if completed.returncode == 0 and revision else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tests.harness.skips", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    gate = commands.add_parser("skip-gate", help="fail on a skip the runner's expected-skip manifest does not explain")
    gate.add_argument("reports", type=Path, nargs="+")
    gate.add_argument("--runner", help="classify as this runner instead of the one each report names")
    gate.add_argument("--manifests", type=Path, default=MANIFEST_ROOT)
    gate.add_argument("--list", action="store_true", help="list every skipped test with its coverage")
    coverage = commands.add_parser("skip-coverage", help="compare skip reports: shard partitions and covered_by claims")
    coverage.add_argument("--whole", type=Path, nargs="*", default=[], help="reports of the whole gate")
    coverage.add_argument("--shards", type=Path, nargs="*", default=[], help="reports of its shards")
    coverage.add_argument("--claims", type=Path, nargs="*", default=[], help="reports whose covered_by to check")
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "skip-gate":
            outcome = SkipGate(arguments.manifests, arguments.runner).check(
                arguments.reports, list_skips=arguments.list
            )
            for line in outcome.lines:
                print(line)
            if outcome.passed:
                return 0
            print(f"skip gate FAILED: {len(outcome.failures)} problem(s)", file=sys.stderr)
            for failure in outcome.failures:
                print(f"  {failure}", file=sys.stderr)
            return 1
        failed = False
        if arguments.whole or arguments.shards:
            whole = [SkipReport.load(path) for path in arguments.whole]
            shards = [SkipReport.load(path) for path in arguments.shards]
            missing, extra = SkipCoverage.partition(whole, shards)
            print(
                f"shards ran {len(SkipCoverage.tests(shards))} tests; the whole gate ran {len(SkipCoverage.tests(whole))}"
            )
            for nodeid in missing:
                print(f"  only in the whole gate: {nodeid}")
            for nodeid in extra:
                print(f"  only in a shard: {nodeid}")
            failed = failed or bool(missing or extra)
        if arguments.claims:
            contradicted, unchecked, confirmed = SkipCoverage.claims([SkipReport.load(p) for p in arguments.claims])
            print(
                f"covered_by claims: {confirmed} confirmed, {len(contradicted)} contradicted, {len(unchecked)} unchecked"
            )
            for line in contradicted:
                print(f"  CONTRADICTED {line}")
            failed = failed or bool(contradicted)
        return 1 if failed else 0
    except (SkipLedgerError, OSError, json.JSONDecodeError) as error:
        print(f"skip gate: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
