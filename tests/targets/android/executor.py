"""The Android emulator target executor, executor protocol 1 (CX-P1-09).

``tests/harness/runner.py`` freezes the protocol and finds this class as
``android-emulator``. The module imports nothing from the runner.

Admission. ``prepare(bundle_dir, label)`` reads the bundle's ``bundle.json``
(``btrc.target-bundle/1``) for the ``targets.toml`` row ``label``, which must
be the bundle's own row and an Android row of `ROWS`, and refuses a device
whose primary ABI is not the row's: an arm64 program on an x86_64 image runs
under the image's binary translation, which is emulation, not evidence. Each
built program is copied to a host staging directory, checked against its
SHA-256, pushed once to a fresh directory under ``/data/local/tmp`` and
checked again there, by the device's own ``sha256sum``, before admission
commits. A failure removes that directory and leaves the executor as it was.

Launch. Every run is one ``adb shell -T`` command (shell protocol v2: raw
stdout and stderr streams and the remote exit status). It makes the run's
fresh cwd, re-checks the staged supervisor's and program's digests -- nothing
of an earlier run is alive by then, so the checked bytes are the launched
bytes -- and execs the supervisor (``supervisor.c``), which the executor
builds for the row with the NDK. The supervisor starts the program in its own
session from that cwd, with the staged stdin, the request's environment
overrides and arguments, enforces the deadline, and kills every descendant
before it reports.

Outcome. Only the supervisor's ``waitpid`` decides: its status line is the
last line of adb's stderr, after any inline bytes the program wrote there, and
the adb command must exit 0. Streams up to 32 KiB stay inline; larger streams
spill to staging files under ``control/`` and are read back in 32 KiB chunks so
a single ``adb shell -T`` burst cannot trip API 36 ``adbd``'s transport write
failure. The program can write neither that status line nor adb's streams' ends
(see ``supervisor.c``); a missing line, or a supervisor killed from outside, is
an infrastructure error, never an outcome. Transient adb transport resets while
the emulator process remains alive wait for ``adb wait-for-device`` and
``get-state == device`` and record every recovery event in provenance. The
request's stdin is staged in a control directory beside, never inside, the
run's cwd, and nothing the program can write decides its outcome.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from tests.targets.android.avd import AvdManager

BUNDLE_SCHEMA = "btrc.target-bundle/1"
BUNDLE_MANIFEST = "bundle.json"
PROGRAM_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
ENVIRONMENT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
# The targets.toml rows this executor runs, and the primary ABI each needs.
ROWS = {"android-x86_64": "x86_64", "android-aarch64": "arm64-v8a"}
SUPERVISOR_SOURCE = Path(__file__).resolve().with_name("supervisor.c")
STATUS_PREFIX = b"BTRC-ANDROID-SUPERVISOR/1 "
STATUS_LINE = re.compile(
    rb"BTRC-ANDROID-SUPERVISOR/1 (exit|signal|timeout|launch-error|output-limit) "
    rb"([0-9]{1,10}) ([0-9]{1,20})"
    rb"(?: staged-stdout=([0-9]{1,10}))?"
    rb"(?: staged-stderr=([0-9]{1,10}))?\n"
)
# The supervisor's limit on -e pairs.
ENVIRONMENT_LIMIT = 256
# Retained per stream; more is an infrastructure error, never a truncated result.
OUTPUT_LIMIT_BYTES = 16 * 1024 * 1024
# Streams past this size spill to a control file and are read back in chunks of
# this size so a single adb shell_v2 pipe never bursts hundreds of KiB at once.
CHUNK_BYTES = 32 * 1024
# Every adb call is bounded: an ordinary command, a bulk push, and the margin a
# launch gets beyond the program's own deadline for transport and cleanup.
ADB_TIMEOUT = 120
PUSH_TIMEOUT = 1800
LAUNCH_MARGIN = 30
# Bounded recovery when adbd drops its emulator pipe and reconnects (~0.5s on API 36).
RECOVERY_TIMEOUT = 20.0
RECOVERY_SLICE = 2.0
RECOVERY_POLL = 0.2
TRANSPORT_RETRIES = 2
ADB_TRANSPORT_ERROR = re.compile(
    rb"(?i)(?:"
    rb"(?:adb|error):\s*(?:device\s+(?:'.*?'\s+)?(?:offline|not found)|closed|protocol fault)"
    rb"|protocol fault\b"
    rb"|cannot connect to daemon"
    rb"|adb server didn't ack"
    rb"|connection reset by peer"
    rb"|broken pipe"
    rb"|failed to read copy response"
    rb"|device offline"
    rb")"
)
# The NDK's prebuilt toolchain directory for each build host (as src/runtime/link_plan/native_plan.py).
NDK_HOSTS = {"darwin": "darwin-x86_64", "linux": "linux-x86_64", "win32": "windows-x86_64"}
# A launch command's own exits, before the supervisor replaces its shell.
PREFLIGHT = {
    90: "the run's cwd could not be created",
    91: "the run's cwd could not be entered",
    92: "the staged supervisor no longer matches its digest",
    93: "the staged program no longer matches its bundle digest",
}


@dataclass(frozen=True)
class ExecutionRequest:
    """The runner's request (protocol 1); `check.py` builds these without importing the runner."""

    program_id: str
    argv: tuple[str, ...] = ()
    stdin: bytes = b""
    env: dict[str, str] = field(default_factory=dict)
    timeout_s: float = 10
    cwd_policy: str = "isolated"
    launch_mode: str = "process"
    app_roots: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExecutionResult:
    exit_status: int | None
    signal: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool
    duration_s: float
    provenance: dict


class BoundedOutput:
    """Drain a child's stdout and stderr concurrently, failing past a fixed byte budget."""

    def __init__(self, process, limit=OUTPUT_LIMIT_BYTES):
        self.limit = limit
        self.buffers = [bytearray(), bytearray()]
        self.errors = []
        self.threads = [
            threading.Thread(target=self.read, args=(index, stream), daemon=True)
            for index, stream in enumerate((process.stdout, process.stderr))
        ]
        for thread in self.threads:
            thread.start()

    def read(self, index, stream):
        # Keep reading past the limit, so adb never blocks on a full pipe.
        try:
            with stream:
                while chunk := stream.read(65536):
                    room = self.limit - len(self.buffers[index])
                    if len(chunk) > room and not self.errors:
                        self.errors.append(
                            RuntimeError(f"the program's {('stdout', 'stderr')[index]} exceeded {self.limit} bytes")
                        )
                    self.buffers[index].extend(chunk[: max(room, 0)])
        except Exception as error:
            self.errors.append(error)

    def join(self, timeout):
        deadline = time.monotonic() + timeout
        for thread in self.threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        if any(thread.is_alive() for thread in self.threads):
            raise RuntimeError("adb's output pipes stayed open after it exited")
        if self.errors:
            raise self.errors[0]
        return bytes(self.buffers[0]), bytes(self.buffers[1])


class AdbTransport:
    """``adb -s SERIAL``: one command per call, each bounded in time and output."""

    def __init__(
        self,
        adb,
        serial,
        *,
        runner=subprocess.run,
        alive=None,
        recovery_timeout=RECOVERY_TIMEOUT,
        recovery_poll=RECOVERY_POLL,
    ):
        self.adb = Path(adb)
        self.serial = serial
        self.runner = runner
        self.alive = alive
        self.recovery_timeout = recovery_timeout
        self.recovery_poll = recovery_poll
        self.resets: list[dict] = []

    def command(self, *arguments):
        return [str(self.adb), "-s", self.serial, *arguments]

    def call(self, *arguments, timeout=ADB_TIMEOUT, input=b""):
        return self.runner(self.command(*arguments), input=input, capture_output=True, timeout=timeout, check=False)

    @staticmethod
    def is_transport_error(returncode, stderr, stdout=b""):
        """Whether an adb command failed because the adb transport dropped, not the remote program."""

        if returncode == 0:
            return False
        if returncode == 255:
            return True
        combined = stderr or b""
        if stdout and b"error: closed" in stdout:
            combined = combined + b"\n" + stdout
        return ADB_TRANSPORT_ERROR.search(combined) is not None

    def ensure_alive(self, reason=""):
        """Fail fast when an owned emulator process has exited instead of waiting for adb."""

        if self.alive is not None and not self.alive():
            suffix = f" ({reason})" if reason else ""
            raise RuntimeError(f"emulator {self.serial} is no longer running{suffix}")

    def drain_resets(self):
        """Return and clear the transport-recovery events observed since the last drain."""

        events = list(self.resets)
        self.resets.clear()
        return events

    def wait_for_device(self, *, timeout=None, reason=""):
        """Wait for adb to reconnect to a live emulator, recording transparent recovery telemetry."""

        self.ensure_alive(reason)
        budget = self.recovery_timeout if timeout is None else timeout
        started = time.monotonic()
        deadline = started + budget
        attempts = 0
        immediate_errors = 0
        last_detail = ""
        while True:
            self.ensure_alive(reason)
            remaining = deadline - time.monotonic()
            if remaining <= 0 and attempts > 0:
                break
            attempts += 1
            slice_timeout = min(RECOVERY_SLICE, max(0.1, remaining))
            try:
                waited = self.call("wait-for-device", timeout=slice_timeout)
            except subprocess.TimeoutExpired:
                last_detail = "wait-for-device timed out"
                continue
            if waited.returncode == 0:
                state_timeout = min(5.0, max(0.5, deadline - time.monotonic()))
                try:
                    state = self.call("get-state", timeout=state_timeout)
                except subprocess.TimeoutExpired:
                    last_detail = "get-state timed out"
                    continue
                if state.returncode == 0 and state.stdout.strip() == b"device":
                    event = {
                        "serial": self.serial,
                        "reason": reason,
                        "recovery_s": round(max(0.0, time.monotonic() - started), 4),
                        "attempts": attempts,
                    }
                    self.resets.append(event)
                    print(
                        f"[android-adb] recovered {self.serial} after transport reset "
                        f"({reason or 'adb error'}) in {event['recovery_s']:.3f}s "
                        f"(attempts={attempts})",
                        file=sys.stderr,
                        flush=True,
                    )
                    return event
                last_detail = (
                    f"get-state exited {state.returncode}: "
                    f"{(state.stderr or state.stdout).decode(errors='replace').strip()}"
                )
            else:
                last_detail = (
                    f"wait-for-device exited {waited.returncode}: "
                    f"{(waited.stderr or waited.stdout).decode(errors='replace').strip()}"
                )
                immediate_errors += 1
                if immediate_errors >= 3:
                    break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(self.recovery_poll, remaining))
        self.ensure_alive(reason)
        raise RuntimeError(
            f"adb transport for {self.serial} did not recover within {budget:g}s "
            f"({reason or 'adb error'}): {last_detail or 'device stayed offline'}"
        )

    def call_with_recovery(self, *arguments, timeout=ADB_TIMEOUT, input=b"", retries=TRANSPORT_RETRIES, reason=""):
        """Run one idempotent adb command, recovering from transient transport disconnects."""

        label = reason or " ".join(str(part) for part in arguments[:3])
        completed = None
        for attempt in range(retries + 1):
            completed = self.call(*arguments, timeout=timeout, input=input)
            if not self.is_transport_error(completed.returncode, completed.stderr, completed.stdout):
                return completed
            if attempt == retries:
                return completed
            detail = (completed.stderr or b"").decode(errors="replace").strip()[-200:]
            why = f"{label} (adb exited {completed.returncode}{': ' + detail if detail else ''})"
            self.wait_for_device(reason=why)
        return completed

    def stream(self, *arguments, timeout, limit=OUTPUT_LIMIT_BYTES):
        """Run one command, returning (status, stdout, stderr); TimeoutExpired after killing adb."""

        process = subprocess.Popen(
            self.command(*arguments), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        capture = BoundedOutput(process, limit)
        try:
            status = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
            with suppress(Exception):
                capture.join(10)
            raise
        stdout, stderr = capture.join(10)
        return status, stdout, stderr


class AndroidEmulatorExecutor:
    """Run an Android row's bundle on one emulator through adb's shell (executor protocol 1)."""

    NAME = "android-emulator"
    CWD_POLICIES: ClassVar[frozenset[str]] = frozenset({"isolated"})
    LAUNCH_MODES: ClassVar[frozenset[str]] = frozenset({"process"})
    OPTIONS: ClassVar[frozenset[str]] = frozenset({"sdk", "serial", "ndk", "boot", "state", "api", "port"})

    def __init__(
        self,
        sdk=None,
        serial="emulator-5554",
        *,
        ndk=None,
        avd=None,
        transport=None,
        device_root="/data/local/tmp",
        supervisor=None,
        alive=None,
        spill_bytes=CHUNK_BYTES,
    ):
        if not re.fullmatch(r"emulator-[0-9]+", serial):
            raise ValueError("select one emulator serial explicitly")
        sdk = sdk or os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME")
        if transport is None and not sdk:
            raise ValueError("name the Android SDK: sdk=, ANDROID_SDK_ROOT or ANDROID_HOME")
        self.serial = serial
        self.ndk = ndk
        # An AvdManager this executor boots on its first prepare and stops on close.
        self.avd = avd
        self.booted = None
        self._external_alive = alive
        self.spill_bytes = spill_bytes
        if transport is None:
            self.transport = AdbTransport(Path(sdk) / "platform-tools" / "adb", serial, alive=self._is_emulator_alive)
        else:
            self.transport = transport
            if self.transport.alive is None and (alive is not None or avd is not None):
                self.transport.alive = self._is_emulator_alive
        self.device_root = device_root.rstrip("/")
        # A supervisor already built for the row (the unit tests' host build); else the NDK builds one.
        self.prebuilt_supervisor = supervisor
        self.label, self.base, self.programs, self.supervisor_digest = None, None, {}, None
        self.capabilities = frozenset()
        self.provenance = {}
        self.runs = 0
        self.failed = False

    def _is_emulator_alive(self):
        if self._external_alive is not None:
            return bool(self._external_alive())
        if self.avd is not None and self.booted is not None:
            return self.avd.is_alive()
        return True

    @classmethod
    def from_options(cls, options):
        """The runner's ``--executor-option`` pairs: sdk, serial, ndk; boot=true with state, api and port."""

        unknown = set(options) - cls.OPTIONS
        if unknown:
            raise ValueError(f"unknown android-emulator option(s): {', '.join(sorted(unknown))}")
        sdk = options.get("sdk") or os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME")
        port = int(options.get("port", "5554"))
        avd = None
        if options.get("boot", "false").lower() in ("1", "true", "yes"):
            if not options.get("state"):
                raise ValueError("boot=true needs state=<AVD state directory>")
            avd = AvdManager(sdk, options["state"], api=options.get("api", "29"), port=port)
        return cls(sdk, options.get("serial", f"emulator-{port}"), ndk=options.get("ndk"), avd=avd)

    # Device commands ---------------------------------------------------------

    def device(self, command, *, timeout=ADB_TIMEOUT, check=True, input=b"", reason=""):
        """One ``adb shell -T`` command (shell protocol v2: its exit status is the command's)."""

        completed = self.transport.call_with_recovery(
            "shell", "-T", command, timeout=timeout, input=input, reason=reason or command[:80]
        )
        if check and completed.returncode != 0:
            raise RuntimeError(
                f"adb shell failed ({completed.returncode}) running {command[:200]!r}: "
                f"{completed.stderr.decode(errors='replace').strip()[-2000:]}"
            )
        return completed

    def push(self, local, remote, *, timeout=ADB_TIMEOUT):
        local_path = Path(local)
        for attempt in range(TRANSPORT_RETRIES + 1):
            completed = self.transport.call("push", str(local), remote, timeout=timeout)
            if completed.returncode == 0:
                return
            if attempt < TRANSPORT_RETRIES and self.transport.is_transport_error(
                completed.returncode, completed.stderr, completed.stdout
            ):
                detail = completed.stderr.decode(errors="replace").strip()[-200:]
                self.transport.wait_for_device(
                    reason=f"adb push {remote} (adb exited {completed.returncode}{': ' + detail if detail else ''})"
                )
                if local_path.is_dir():
                    # Remove any partially created directory so a retry does not nest it.
                    self.remove(remote)
                continue
            raise RuntimeError(
                f"adb push to {remote} failed ({completed.returncode}): {completed.stderr.decode(errors='replace')}"
            )

    def remove(self, *paths):
        """Remove device paths a run may have left unwritable; raise if one remains."""

        quoted = " ".join(shlex.quote(path) for path in paths)
        checks = " && ".join(f"[ ! -e {shlex.quote(path)} ]" for path in paths)
        self.device(f"chmod -R u+rwx {quoted} 2>/dev/null; rm -rf {quoted}; {checks}")

    def sweep(self):
        """Kill every device process of this executor's directory: its cwd there, or its command line naming it."""

        if self.base is None:
            return
        # A bracket around the first character keeps the sweep's own shell out
        # of the match: its command line spells both patterns with the bracket,
        # never the directory itself. pkill -f excludes only itself, not the
        # shell that runs it.
        pattern = "[" + self.base[0] + "]" + re.sub(r"([.^$*+?(){}|\\\[\]])", r"\\\1", self.base[1:])
        directory = "[" + self.base[0] + "]" + shlex.quote(self.base[1:])
        self.device(
            "for p in /proc/[0-9]*; do "
            f'case "$(readlink "$p/cwd" 2>/dev/null)" in {directory}/*) kill -9 "${{p#/proc/}}";; esac; '
            f"done 2>/dev/null; pkill -9 -f {shlex.quote(pattern)}; exit 0"
        )

    # Admission ---------------------------------------------------------------

    @staticmethod
    def read_bundle(bundle, label):
        document = json.loads((bundle / BUNDLE_MANIFEST).read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document.get("schema") != BUNDLE_SCHEMA:
            raise ValueError(f"{bundle} holds no {BUNDLE_SCHEMA} bundle")
        target = document.get("target")
        built_for = target.get("label") if isinstance(target, dict) else None
        if built_for != label:
            raise ValueError(f"the bundle was built for {built_for!r}, not {label!r}")
        if label not in ROWS:
            raise ValueError(f"{label!r} is not an Android row this executor runs ({', '.join(sorted(ROWS))})")
        if not isinstance(target.get("triple"), str) or not target["triple"]:
            raise ValueError("the bundle names no target triple")
        if not isinstance(document.get("programs"), dict):
            raise ValueError("the bundle's programs must be a table")
        return document

    @staticmethod
    def artifact(bundle, program_id, entry):
        """The bundle file a built program names, refusing any other name or location."""

        if not PROGRAM_ID.fullmatch(program_id) or not isinstance(entry, dict):
            raise ValueError(f"invalid bundle program {program_id!r}")
        if entry.get("artifact") != program_id:
            raise ValueError(f"{program_id}: an Android executable's artifact is its program id")
        if not SHA256.fullmatch(str(entry.get("sha256") or "")):
            raise ValueError(f"{program_id}: the bundle records no SHA-256")
        path = bundle / entry["artifact"]
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(bundle):
            raise ValueError(f"{program_id}: the executable must be a regular file inside the bundle")
        return path

    @staticmethod
    def digest(path):
        hasher = hashlib.sha256()
        with Path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    def acquire(self):
        """Boot this executor's own emulator once, if it owns one."""

        if self.avd is not None and self.booted is None:
            self.avd.create()
            self.booted = self.avd.boot()

    def inspect(self, label):
        """The device facts admission needs; refuse a device that would only translate the row's ABI."""

        names = {
            "abi": "ro.product.cpu.abi",
            "api": "ro.build.version.sdk",
            "fingerprint": "ro.build.fingerprint",
            "model": "ro.product.model",
            # The emulator's AVD name: ro.boot.qemu.* from API 30, ro.kernel.qemu.* before.
            "avd": "ro.boot.qemu.avd_name",
            "avd_kernel": "ro.kernel.qemu.avd_name",
        }
        listing = self.device("; ".join(f"getprop {name}" for name in names.values()) + "; getconf PAGESIZE")
        values = listing.stdout.decode(errors="replace").split("\n")
        if len(values) < len(names) + 1:
            raise RuntimeError(f"{self.serial} answered getprop with {listing.stdout!r}")
        facts = {key: values[index].strip() for index, key in enumerate(names)}
        older = facts.pop("avd_kernel")
        facts["avd"] = facts["avd"] or older
        facts["page_size"] = values[len(names)].strip()
        if facts["abi"] != ROWS[label]:
            raise ValueError(
                f"{label} needs a {ROWS[label]} device, but {self.serial}'s primary ABI is {facts['abi'] or 'unknown'}; "
                "a run there would be translated, and emulated runs are not evidence"
            )
        features = self.transport.call_with_recovery("features", timeout=ADB_TIMEOUT, reason="adb features")
        listed = re.split(r"[\s,]+", features.stdout.decode(errors="replace"))
        if features.returncode != 0 or "shell_v2" not in listed:
            raise ValueError(f"{self.serial} lacks adb shell protocol v2, which carries the remote exit status")
        return facts

    def supervisor(self, triple, directory):
        """The supervisor for `triple`: the prebuilt one, else built with the NDK's clang."""

        output = directory / "supervisor"
        if self.prebuilt_supervisor is not None:
            shutil.copyfile(self.prebuilt_supervisor, output)
            return output, {"prebuilt": str(self.prebuilt_supervisor)}
        ndk = Path(self.ndk or os.environ.get("ANDROID_NDK_HOME") or "")
        clang = ndk / "toolchains" / "llvm" / "prebuilt" / NDK_HOSTS.get(sys.platform, sys.platform) / "bin" / "clang"
        if not str(ndk) or not clang.is_file():
            raise RuntimeError(f"building the supervisor needs the NDK's clang (ndk= or ANDROID_NDK_HOME): {clang}")
        flags = ["-std=c11", "-O2", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"]
        completed = subprocess.run(
            [str(clang), f"--target={triple}", *flags, str(SUPERVISOR_SOURCE), "-o", str(output)],
            capture_output=True,
            text=True,
            timeout=ADB_TIMEOUT,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"the supervisor did not build for {triple}: {completed.stderr.strip()[-4000:]}")
        revision = None
        with suppress(OSError):
            found = re.search(r"^Pkg\.Revision\s*=\s*(\S+)", (ndk / "source.properties").read_text(), re.MULTILINE)
            revision = found[1] if found else None
        return output, {"ndk": revision, "target": triple, "cflags": flags}

    def staged_digests(self, base):
        """The SHA-256 of every file the device holds under ``base/programs``, by the device's sha256sum."""

        listing = self.device(
            f"cd {shlex.quote(base)}/programs && find . -type f -exec sha256sum {{}} +", timeout=PUSH_TIMEOUT
        )
        digests = {}
        for line in listing.stdout.decode(errors="replace").splitlines():
            found = re.fullmatch(r"([0-9a-f]{64})\s+\*?\./(\S+)", line.strip())
            if found is None:
                raise RuntimeError(f"sha256sum printed an unexpected line: {line!r}")
            digests[found[2]] = found[1]
        return digests

    def prepare(self, bundle_dir, label):
        bundle = Path(bundle_dir).resolve(strict=True)
        document = self.read_bundle(bundle, label)
        built = {
            program_id: (self.artifact(bundle, program_id, entry), entry["sha256"])
            for program_id, entry in sorted(document["programs"].items())
            if isinstance(entry, dict) and entry.get("status") == "built"
        }
        self.acquire()
        facts = self.inspect(label)
        base = f"{self.device_root}/btrc-{uuid.uuid4().hex}"
        staging = Path(tempfile.mkdtemp(prefix="btrc-android-executor-"))
        try:
            supervisor, supervisor_toolchain = self.supervisor(document["target"]["triple"], staging)
            supervisor_digest = self.digest(supervisor)
            programs = staging / "programs"
            programs.mkdir()
            for program_id, (source, expected) in built.items():
                shutil.copyfile(source, programs / program_id)
                if self.digest(programs / program_id) != expected:
                    raise ValueError(f"{program_id}: the staged copy does not match the bundle's SHA-256")
            quoted = shlex.quote(base)
            self.device(f"mkdir -p -m 700 {quoted} && mkdir -p -m 700 {quoted}/bin {quoted}/control {quoted}/runs")
            self.push(supervisor, f"{base}/bin/supervisor")
            if built:
                # A directory pushed to a path that does not exist yet lands as that path.
                self.push(programs, f"{base}/programs", timeout=PUSH_TIMEOUT)
            else:
                self.device(f"mkdir {quoted}/programs")
            self.device(
                f"chmod 700 {quoted}/programs && chmod 500 {quoted}/bin/supervisor && "
                f"find {quoted}/programs -type f -exec chmod 500 {{}} +",
                timeout=PUSH_TIMEOUT,
            )
            staged = self.staged_digests(base)
            expected = {program_id: digest for program_id, (_, digest) in built.items()}
            if staged != expected:
                wrong = sorted(set(staged) ^ set(expected) | {p for p in staged if staged[p] != expected.get(p)})
                raise ValueError(f"the device's staged copies differ from the bundle: {', '.join(wrong[:10])}")
            on_device = self.device(f"sha256sum < {quoted}/bin/supervisor").stdout.decode(errors="replace")
            if not on_device.startswith(supervisor_digest + " "):
                raise ValueError("the device's staged supervisor differs from the one built")
            probe = self.device(f"{quoted}/bin/supervisor --probe-loopback", check=False)
            capabilities = frozenset(
                {"loopback-listener"} if probe.returncode == 0 and probe.stdout == b"loopback-listener ok\n" else ()
            )
        except BaseException as error:
            with suppress(Exception):
                self.remove(base)
            if self.avd is not None and self.booted is not None:
                error.add_note(f"the executor's emulator stays up until close: {self.booted}")
            raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self.release()
        self.label, self.base, self.supervisor_digest = label, base, supervisor_digest
        self.programs = {program_id: digest for program_id, (_, digest) in built.items()}
        self.capabilities = capabilities
        self.provenance = {
            "executor": self.NAME,
            "device": f"{facts['model'] or 'unknown model'} ({self.serial})",
            "os_build": facts["fingerprint"],
            "toolchain": document.get("toolchain", {}),
            "label": label,
            "abi": facts["abi"],
            "api": facts["api"],
            "avd": facts["avd"] or None,
            "page_size": facts["page_size"],
            "supervisor": {"sha256": supervisor_digest, **supervisor_toolchain},
        }

    def granted_capabilities(self):
        return self.capabilities

    # Execution ---------------------------------------------------------------

    def check_request(self, request):
        if request.program_id not in self.programs:
            raise ValueError(f"unknown program_id: {request.program_id}")
        timeout = request.timeout_s
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, int | float)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("timeout_s must be a positive finite number of seconds")
        if request.cwd_policy not in self.CWD_POLICIES:
            raise ValueError(
                f"the Android executor runs in {sorted(self.CWD_POLICIES)} cwds, not {request.cwd_policy!r}"
            )
        if getattr(request, "launch_mode", "process") not in self.LAUNCH_MODES or getattr(request, "app_roots", ()):
            raise ValueError("the Android executor launches ordinary processes through adb's shell, with no app roots")
        if not all(isinstance(value, str) and "\0" not in value for value in request.argv):
            raise ValueError("argv must hold NUL-free strings")
        if len(request.env) > ENVIRONMENT_LIMIT or not all(
            ENVIRONMENT_NAME.fullmatch(name) and "\0" not in value for name, value in request.env.items()
        ):
            raise ValueError("env must map at most 256 names matching [A-Za-z_][A-Za-z0-9_]* to NUL-free values")

    def launch(self, request, cwd, stdin, staged_stdout=None, staged_stderr=None):
        """The device command for one run: fresh cwd, digest re-checks, then the supervisor."""

        supervisor = f"{self.base}/bin/supervisor"
        program = f"{self.base}/programs/{request.program_id}"
        arguments = [supervisor, "-t", repr(float(request.timeout_s)), "-i", stdin]
        if staged_stdout is not None and staged_stderr is not None:
            arguments += [
                "-o",
                staged_stdout,
                "-r",
                staged_stderr,
                "-s",
                str(self.spill_bytes),
                "-m",
                str(OUTPUT_LIMIT_BYTES),
            ]
        for name, value in sorted(request.env.items()):
            arguments += ["-e", f"{name}={value}"]
        arguments += ["--", program, *request.argv]
        quote = shlex.quote
        return (
            f"mkdir -m 700 {quote(cwd)} || exit 90; cd {quote(cwd)} || exit 91; "
            # Android's shell has no writable /tmp. The supervisor applies
            # explicit request overrides after inheriting this per-run default.
            f"TMPDIR={quote(cwd)}; export TMPDIR; "
            f'case "$(sha256sum < {quote(supervisor)})" in "{self.supervisor_digest} "*) ;; *) exit 92;; esac; '
            f'case "$(sha256sum < {quote(program)})" in "{self.programs[request.program_id]} "*) ;; *) exit 93;; esac; '
            f"exec {shlex.join(arguments)}"
        )

    @classmethod
    def is_recoverable_launch_drop(cls, status, stdout, stderr):
        """Whether a launch lost the adb transport before the supervisor could deliver an outcome."""

        start = stderr.rfind(STATUS_PREFIX)
        if start >= 0 and STATUS_LINE.fullmatch(stderr[start:]) is not None:
            return False
        if status in PREFLIGHT:
            return False
        if status == 125 and b"btrc supervisor:" in stderr:
            return False
        return AdbTransport.is_transport_error(status, stderr, stdout)

    @staticmethod
    def parse_outcome(status, stdout, stderr):
        """Parse one launch into ((exit_status, signal, stdout, stderr, timed_out, duration_s), staged_sizes)."""

        start = stderr.rfind(STATUS_PREFIX)
        found = STATUS_LINE.fullmatch(stderr[start:]) if start >= 0 else None
        if status != 0 or found is None:
            if found is None and status in PREFLIGHT:
                raise RuntimeError(f"the launch failed before the supervisor ran: {PREFLIGHT[status]}")
            detail = stderr[-2000:].decode(errors="replace").strip() or "no diagnostics"
            raise RuntimeError(f"the supervisor reported no outcome (adb exited {status}): {detail}")
        kind, value, microseconds = found[1].decode(), int(found[2]), int(found[3])
        if kind == "launch-error":
            raise RuntimeError(f"the supervisor could not start the program: {os.strerror(value)} (errno {value})")
        if kind == "output-limit":
            stream = {1: "stdout", 2: "stderr"}.get(value, f"stream {value}")
            raise RuntimeError(f"the program's {stream} exceeded {OUTPUT_LIMIT_BYTES} bytes")
        if (kind == "exit" and value > 255) or (kind == "signal" and not 1 <= value <= 64):
            raise RuntimeError(f"the supervisor reported an impossible {kind} {value}")
        staged = {}
        if found[4] is not None:
            if stdout:
                raise RuntimeError("the supervisor reported staged stdout alongside inline stdout bytes")
            staged["stdout"] = int(found[4])
        if found[5] is not None:
            if stderr[:start]:
                raise RuntimeError("the supervisor reported staged stderr alongside inline stderr bytes")
            staged["stderr"] = int(found[5])
        return (
            (
                value if kind == "exit" else None,
                value if kind == "signal" else None,
                stdout,
                stderr[:start],
                kind == "timeout",
                microseconds / 1e6,
            ),
            staged,
        )

    @classmethod
    def outcome(cls, status, stdout, stderr):
        """(exit_status, signal, stdout, stderr, timed_out, duration_s) from one launch, or raise."""

        parsed, staged = cls.parse_outcome(status, stdout, stderr)
        if staged:
            raise RuntimeError(f"outcome has staged output that must be read from device: {sorted(staged)}")
        return parsed

    def read_staged(self, remote_path, expected_bytes, stream_name):
        """Read a supervisor-staged output file in bounded chunks so adb never bursts a large pipe."""

        if expected_bytes > OUTPUT_LIMIT_BYTES:
            raise RuntimeError(f"the program's {stream_name} exceeded {OUTPUT_LIMIT_BYTES} bytes")
        if expected_bytes == 0:
            return b""
        chunks = bytearray()
        total_chunks = math.ceil(expected_bytes / CHUNK_BYTES)
        quoted = shlex.quote(remote_path)
        for index in range(total_chunks):
            expected_chunk = min(CHUNK_BYTES, expected_bytes - len(chunks))
            completed = self.device(
                f"dd if={quoted} bs={CHUNK_BYTES} skip={index} count=1",
                reason=f"read staged {stream_name} chunk {index + 1}/{total_chunks}",
            )
            if len(completed.stdout) != expected_chunk:
                raise RuntimeError(
                    f"staged {stream_name} chunk {index + 1}/{total_chunks} returned "
                    f"{len(completed.stdout)} bytes, expected {expected_chunk}"
                )
            chunks.extend(completed.stdout)
        return bytes(chunks)

    def run(self, request):
        if self.base is None:
            raise RuntimeError("prepare a bundle before running")
        self.check_request(request)
        self.transport.drain_resets()
        warnings = []
        for attempt in range(TRANSPORT_RETRIES + 1):
            self.runs += 1
            cwd = f"{self.base}/runs/{self.runs}"
            staged_stdout = f"{self.base}/control/{self.runs}.stdout"
            staged_stderr = f"{self.base}/control/{self.runs}.stderr"
            stdin = "/dev/null"
            staged = [staged_stdout, staged_stderr]
            try:
                if request.stdin:
                    stdin = f"{self.base}/control/{self.runs}.stdin"
                    with tempfile.TemporaryDirectory(prefix="btrc-android-stdin-") as directory:
                        local = Path(directory) / "stdin"
                        local.write_bytes(request.stdin)
                        self.push(local, stdin)
                    staged.append(stdin)
                try:
                    status, stdout, stderr = self.transport.stream(
                        "shell",
                        "-T",
                        self.launch(request, cwd, stdin, staged_stdout, staged_stderr),
                        timeout=request.timeout_s + LAUNCH_MARGIN,
                    )
                except subprocess.TimeoutExpired as error:
                    raise RuntimeError(
                        f"adb shell outlived the supervisor's {request.timeout_s:g}s deadline by {LAUNCH_MARGIN}s"
                    ) from error
                if self.is_recoverable_launch_drop(status, stdout, stderr) and attempt < TRANSPORT_RETRIES:
                    detail = stderr[-200:].decode(errors="replace").strip()
                    self.transport.wait_for_device(
                        reason=f"run {request.program_id} (adb exited {status}{': ' + detail if detail else ''})"
                    )
                    self.sweep()
                    self.remove(cwd, *staged)
                    continue
                parsed, staged_sizes = self.parse_outcome(status, stdout, stderr)
                exit_status, signal, out_bytes, err_bytes, timed_out, duration_s = parsed
                if "stdout" in staged_sizes:
                    out_bytes = self.read_staged(staged_stdout, staged_sizes["stdout"], "stdout")
                if "stderr" in staged_sizes:
                    err_bytes = self.read_staged(staged_stderr, staged_sizes["stderr"], "stderr")
                result = (exit_status, signal, out_bytes, err_bytes, timed_out, duration_s)
            except BaseException as error:
                self.failed = True
                resets = self.transport.drain_resets()
                if resets:
                    error.add_note(f"Android adb transport recovered {len(resets)} time(s) before failure: {resets}")
                if self._is_emulator_alive():
                    for action, what in (
                        (self.sweep, "process sweep"),
                        (lambda cwd=cwd, staged=staged: self.remove(cwd, *staged), "cleanup"),
                    ):
                        try:
                            action()
                        except Exception as cleanup:
                            error.add_note(f"Android {what} also failed: {cleanup}")
                else:
                    error.add_note("Android cleanup skipped: emulator process is no longer running")
                raise
            try:
                self.remove(cwd, *staged)
            except Exception as cleanup:
                warnings.append(f"removing the run's cwd failed: {cleanup}")
            resets = self.transport.drain_resets()
            return ExecutionResult(
                *result, {**self.provenance, "cleanup_warnings": warnings, "transport_resets": resets}
            )
        raise AssertionError("unreachable")

    # Release -----------------------------------------------------------------

    def release(self):
        """Remove the device directory of the bundle admitted last."""

        if self.base is not None:
            with suppress(Exception):
                self.sweep()
            with suppress(Exception):
                self.remove(self.base)
        self.label, self.base, self.programs, self.supervisor_digest = None, None, {}, None
        self.capabilities = frozenset()

    def close(self):
        self.release()
        if self.avd is not None and self.booted is not None:
            try:
                if self.failed:
                    self.avd.diagnostics()
            finally:
                self.avd.close()
                self.booted = None


TARGET_EXECUTORS = {AndroidEmulatorExecutor.NAME: "AndroidEmulatorExecutor"}
