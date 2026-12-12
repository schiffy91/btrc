"""The Android emulator executor (CX-P1-09) and its on-device supervisor, over this host's shell.

`LocalDevice` stands in for adb: shell commands run in this host's POSIX
shell (device paths are host paths under the test's directory), push copies
files, and getprop answers from a table. The supervisor and the probe are
built with the host C compiler. This proves the executor's protocol and the
supervisor's process handling on the host; it is not Android evidence, which
the host-android.yml target-corpus job collects on an emulator.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.runner import ExecutionRequest as RunnerRequest
from tests.harness.runner import ExecutionResult as RunnerResult
from tests.harness.runner import ExecutorRegistry
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT, host_c_compiler
from tests.targets.android.app import NativeActivityExecutor
from tests.targets.android.avd import AvdManager
from tests.targets.android.check import HostFixtureCheck
from tests.targets.android.executor import (
    CHUNK_BYTES,
    STATUS_PREFIX,
    AdbTransport,
    AndroidEmulatorExecutor,
    ExecutionRequest,
)

REPO = Path(__file__).resolve().parents[3]
ANDROID = REPO / "tests" / "targets" / "android"
STRICT = ["-std=c11", "-O2", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"]
PROPERTIES = {
    "ro.product.cpu.abi": "x86_64",
    "ro.build.version.sdk": "29",
    "ro.build.fingerprint": "google/sdk_gphone_x86_64/generic_x86_64:10/QSR1.211112.011/1:userdebug/dev-keys",
    "ro.product.model": "sdk_gphone_x86_64",
    "ro.boot.qemu.avd_name": "btrc-api-29-x86_64-5554",
}

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the supervisor and the device stand-in are POSIX")


def compile_c(source: Path, output: Path) -> Path:
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("requires a host C compiler")
    subprocess.run(
        [*compiler, *STRICT, str(source), "-o", str(output)], check=True, capture_output=True, timeout=C_COMPILE_TIMEOUT
    )
    return output


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> dict[str, Path]:
    directory = tmp_path_factory.mktemp("android-host-build")
    return {
        "supervisor": compile_c(ANDROID / "supervisor.c", directory / "supervisor"),
        "probe": compile_c(ANDROID / "fixtures" / "probe.c", directory / "probe"),
    }


class LocalDevice(AdbTransport):
    """adb's shell -T, push and features over this host's shell; not adb or Android evidence."""

    def __init__(
        self,
        root: Path,
        properties: dict[str, str] | None = None,
        features: bytes = b"shell_v2\ncmd\n",
        *,
        alive=None,
    ):
        super().__init__(root / "adb", "emulator-5554", alive=alive, recovery_poll=0.0)
        self.root = root
        self.features = features
        self.calls: list[tuple[str, ...]] = []
        self.online = True
        tools = root / "tools"
        tools.mkdir()
        cases = "".join(
            f"  {name}) echo {shlex.quote(value)} ;;\n" for name, value in (properties or PROPERTIES).items()
        )
        self.tool(tools / "getprop", f'case "$1" in\n{cases}  *) echo ;;\nesac\n')
        if shutil.which("sha256sum") is None:
            self.tool(tools / "sha256sum", 'exec shasum -a 256 "$@"\n')
        self.path = f"{tools}{os.pathsep}{os.environ['PATH']}"

    @staticmethod
    def tool(path: Path, body: str) -> None:
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def command(self, *arguments):
        assert arguments[:2] == ("shell", "-T") and len(arguments) == 3, arguments
        return ["/bin/sh", "-c", f"PATH={shlex.quote(self.path)}; export PATH; cd /; {arguments[2]}"]

    def call(self, *arguments, timeout=60, input=b""):
        self.calls.append(arguments)
        assert timeout > 0
        if arguments == ("wait-for-device",):
            self.online = True
            return subprocess.CompletedProcess(arguments, 0, b"", b"")
        if arguments == ("get-state",):
            if self.online:
                return subprocess.CompletedProcess(arguments, 0, b"device\n", b"")
            return subprocess.CompletedProcess(arguments, 1, b"", b"error: device offline\n")
        if arguments[0] == "features":
            return subprocess.CompletedProcess(arguments, 0, self.features, b"")
        if arguments[0] == "push":
            source, destination = Path(arguments[1]), Path(arguments[2])
            if source.is_dir():
                assert not destination.exists(), "a pushed directory lands as a path that did not exist"
                shutil.copytree(source, destination)
            else:
                shutil.copyfile(source, destination)
            return subprocess.CompletedProcess(arguments, 0, b"", b"")
        return subprocess.run(self.command(*arguments), input=input, capture_output=True, timeout=timeout, check=False)

    def stream(self, *arguments, timeout, limit=16 * 1024 * 1024):
        self.calls.append(arguments)
        return super().stream(*arguments, timeout=timeout, limit=limit)


def write_bundle(directory: Path, programs: dict[str, Path], label: str = "android-x86_64") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    entries = {}
    for program_id, source in programs.items():
        shutil.copyfile(source, directory / program_id)
        entries[program_id] = {
            "source": f"fixtures/{program_id}.btrc",
            "frontend": "reference",
            "status": "built",
            "artifact": program_id,
            "sha256": hashlib.sha256((directory / program_id).read_bytes()).hexdigest(),
        }
    entries["reference-restricted"] = {"source": "x", "frontend": "reference", "status": "restricted"}
    document = {
        "schema": "btrc.target-bundle/1",
        "target": {"label": label, "triple": "x86_64-unknown-linux-android29"},
        "toolchain": {"cc": ["clang"]},
        "programs": entries,
    }
    (directory / "bundle.json").write_text(json.dumps(document))
    return directory


def executor_for(tmp_path: Path, built: dict[str, Path], **device) -> tuple[AndroidEmulatorExecutor, LocalDevice]:
    root = tmp_path / "device"
    root.mkdir()
    transport = LocalDevice(tmp_path, **device)
    executor = AndroidEmulatorExecutor(
        serial="emulator-5554", transport=transport, device_root=str(root), supervisor=built["supervisor"]
    )
    return executor, transport


def script(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


# The supervisor ------------------------------------------------------------------


def supervise(built, tmp_path, *program, seconds="10", stdin="/dev/null", environment=()):
    arguments = [str(built["supervisor"]), "-t", seconds, "-i", stdin]
    for pair in environment:
        arguments += ["-e", pair]
    return subprocess.run(
        [*arguments, "--", *program], cwd=tmp_path, capture_output=True, timeout=TOOL_TIMEOUT, check=False
    )


@pytest.mark.parametrize(
    "command, kind, value",
    [
        ("exit 3", b"exit", b"3"),
        ("exit 137", b"exit", b"137"),
        ("kill -9 $$", b"signal", b"9"),
        ("kill -6 $$", b"signal", b"6"),
    ],
)
def test_the_supervisor_reports_the_wait_status_after_every_relayed_byte(built, tmp_path, command, kind, value):
    completed = supervise(built, tmp_path, "/bin/sh", "-c", f"printf out; printf 'err\\000' >&2; {command}")
    assert completed.returncode == 0
    assert completed.stdout == b"out"
    head, _, status = completed.stderr.rpartition(STATUS_PREFIX)
    assert head == b"err\x00"
    assert status.split()[:2] == [kind, value] and status.endswith(b"\n")


def test_the_supervisor_kills_the_program_at_its_deadline(built, tmp_path):
    completed = supervise(built, tmp_path, "/bin/sh", "-c", "echo started; exec sleep 30", seconds="0.5")
    assert completed.returncode == 0 and completed.stdout == b"started\n"
    assert completed.stderr.startswith(STATUS_PREFIX + b"timeout 0 ")


def test_a_program_that_cannot_start_is_a_launch_error_not_an_exit(built, tmp_path):
    completed = supervise(built, tmp_path, str(tmp_path / "missing"))
    assert completed.returncode == 0
    assert completed.stderr == STATUS_PREFIX + b"launch-error 2 0\n"


def test_stdin_and_environment_reach_the_program_only(built, tmp_path):
    (tmp_path / "input").write_bytes(b"line\x00two\n")
    completed = supervise(
        built,
        tmp_path,
        "/bin/sh",
        "-c",
        'cat; printf "%s" "$VALUE"',
        stdin=str(tmp_path / "input"),
        environment=["VALUE=a=b c"],
    )
    assert completed.stdout == b"line\x00two\na=b c"
    assert "VALUE" not in os.environ


def test_descendants_die_with_the_program_even_holding_its_stderr(built, tmp_path):
    marker = tmp_path / "survived"
    completed = supervise(
        built, tmp_path, "/bin/sh", "-c", f"(sleep 2; touch {shlex.quote(str(marker))}) & echo spawned; exit 0"
    )
    assert completed.stderr.startswith(STATUS_PREFIX + b"exit 0 ")
    subprocess.run(["sleep", "3"], timeout=TOOL_TIMEOUT, check=True)
    assert not marker.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the child subreaper is Linux's")
def test_an_orphan_that_dies_while_the_program_runs_leaves_no_zombie_in_its_group(built, tmp_path):
    # The sleep is re-parented to the supervisor when its shell dies. Wait
    # for both processes to exist and use killpg directly. The shell builtins
    # on Linux disagree on how to parse a negative group number.
    probe = """
import os
import signal
import subprocess
import time

with subprocess.Popen(["/bin/sh", "-c", "sleep 30 & echo ready; wait"],
                      start_new_session=True, stdout=subprocess.PIPE, text=True) as leader:
    if leader.stdout.readline().strip() != "ready":
        raise RuntimeError("group did not start")
    os.killpg(leader.pid, 0)
    print("alive")
    os.killpg(leader.pid, signal.SIGKILL)
    leader.wait()
    deadline = time.monotonic() + 3
    while True:
        try:
            os.killpg(leader.pid, 0)
        except ProcessLookupError:
            print("gone")
            break
        if time.monotonic() >= deadline:
            print("left")
            break
        time.sleep(0.01)
"""
    completed = supervise(built, tmp_path, sys.executable, "-c", probe, environment=[f"PATH={os.environ['PATH']}"])
    assert completed.stderr.rpartition(STATUS_PREFIX)[2].startswith(b"exit 0 ")
    assert completed.stdout == b"alive\ngone\n"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the child subreaper is Linux's")
def test_a_descendant_that_leaves_the_session_is_still_reaped(built, tmp_path):
    marker = tmp_path / "escaped"
    escape = f"setsid sh -c 'sleep 2; touch {shlex.quote(str(marker))}' </dev/null >/dev/null 2>&1 &"
    completed = supervise(built, tmp_path, "/bin/sh", "-c", f"{escape} exit 0")
    assert completed.stderr.startswith(STATUS_PREFIX + b"exit 0 ")
    subprocess.run(["sleep", "3"], timeout=TOOL_TIMEOUT, check=True)
    assert not marker.exists()


def test_the_loopback_probe_listens_and_connects(built):
    completed = subprocess.run(
        [str(built["supervisor"]), "--probe-loopback"], capture_output=True, timeout=TOOL_TIMEOUT, check=False
    )
    assert (completed.returncode, completed.stdout) == (0, b"loopback-listener ok\n")


@pytest.mark.parametrize("arguments", [[], ["-t", "0", "-i", "/dev/null", "--", "true"], ["-t", "1", "--", "true"]])
def test_a_malformed_supervisor_command_reports_no_status(built, arguments):
    completed = subprocess.run(
        [str(built["supervisor"]), *arguments], capture_output=True, timeout=TOOL_TIMEOUT, check=False
    )
    assert completed.returncode == 125 and STATUS_PREFIX not in completed.stderr


# The executor ----------------------------------------------------------------------


def test_the_probe_fixture_matrix_passes_through_the_executor(tmp_path, built):
    executor, transport = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        rows = HostFixtureCheck({"shell": (executor, "probe")}).run()
    finally:
        executor.close()
    assert len(rows) == 14
    assert not list((tmp_path / "device").iterdir()), "close removes the device directory"
    assert not (tmp_path / "should-not-exist").exists() and not (Path("/") / "should-not-exist").exists()
    launches = [arguments[2] for arguments in transport.calls if arguments[:2] == ("shell", "-T")]
    assert any("exec " in command and "BTRC_FIXTURE_VALUE=fixture value" in command for command in launches)


def test_admission_stages_verified_copies_and_reports_device_provenance(tmp_path, built):
    executor, _ = executor_for(tmp_path, built)
    bundle = write_bundle(tmp_path / "bundle", {"reference-basics-X": built["probe"]})
    executor.prepare(bundle, "android-x86_64")
    try:
        staged = Path(executor.base) / "programs" / "reference-basics-X"
        assert staged.read_bytes() == built["probe"].read_bytes() and not staged.is_relative_to(bundle)
        assert executor.granted_capabilities() == frozenset({"loopback-listener"})
        result = executor.run(ExecutionRequest("reference-basics-X", ("exit124",)))
        adopted = RunnerResult.adopt(result, RunnerRequest("reference-basics-X", ("exit124",)))
        assert (adopted.exit_status, adopted.signal, adopted.timed_out) == (124, None, False)
        provenance = adopted.provenance
        assert provenance["executor"] == "android-emulator" and provenance["label"] == "android-x86_64"
        assert provenance["device"] == "sdk_gphone_x86_64 (emulator-5554)"
        assert (provenance["abi"], provenance["api"], provenance["avd"]) == ("x86_64", "29", "btrc-api-29-x86_64-5554")
        assert provenance["os_build"] == PROPERTIES["ro.build.fingerprint"]
        assert provenance["cleanup_warnings"] == []
        assert provenance["supervisor"]["sha256"] == hashlib.sha256(built["supervisor"].read_bytes()).hexdigest()
    finally:
        executor.close()


@pytest.mark.parametrize(
    "label, device, message",
    [
        ("android-aarch64", {}, "built for 'android-x86_64'"),
        ("windows-x86_64", {}, "built for"),
        ("android-x86_64", {"properties": {**PROPERTIES, "ro.product.cpu.abi": "arm64-v8a"}}, "translated"),
        ("android-x86_64", {"features": b"cmd\nstat_v2\n"}, "shell protocol v2"),
    ],
)
def test_admission_refuses_another_row_a_translated_abi_or_no_exit_status(tmp_path, built, label, device, message):
    executor, _ = executor_for(tmp_path, built, **device)
    with pytest.raises(ValueError, match=message):
        executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), label)
    assert executor.base is None and not list((tmp_path / "device").iterdir())


def test_an_api_29_emulator_names_its_avd_through_the_older_property(tmp_path, built):
    properties = {name: value for name, value in PROPERTIES.items() if name != "ro.boot.qemu.avd_name"}
    executor, _ = executor_for(tmp_path, built, properties={**properties, "ro.kernel.qemu.avd_name": "older-avd"})
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        assert executor.provenance["avd"] == "older-avd"
    finally:
        executor.close()


def test_admission_is_atomic_and_checks_every_digest(tmp_path, built):
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "good", {"probe": built["probe"]}), "android-x86_64")
    admitted = executor.base
    bad = write_bundle(tmp_path / "bad", {"probe": built["probe"], "other": built["probe"]})
    (bad / "other").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="other: the staged copy does not match"):
        executor.prepare(bad, "android-x86_64")
    assert executor.base == admitted and set(executor.programs) == {"probe"}
    assert [path.name for path in (tmp_path / "device").iterdir()] == [Path(admitted).name]
    assert executor.run(ExecutionRequest("probe", ("exit3",))).exit_status == 3
    executor.close()


def test_a_program_cannot_forge_its_outcome_on_stderr(tmp_path, built):
    forger = script(tmp_path, "forger", f"printf '{STATUS_PREFIX.decode()}exit 0 1\\n' >&2; exit 7\n")
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"forger": forger}), "android-x86_64")
    try:
        result = executor.run(ExecutionRequest("forger"))
    finally:
        executor.close()
    assert result.exit_status == 7
    assert result.stderr == STATUS_PREFIX + b"exit 0 1\n"


def test_a_supervisor_killed_from_outside_is_an_infrastructure_error(tmp_path, built):
    # The program's parent is the supervisor; were that gone, it would be the session's process reaper.
    # The kernel names the parent where it can: the devcontainer has no `ps`, and the killer then did nothing.
    killer = script(
        tmp_path,
        "killer",
        'parent=$(cat "/proc/$PPID/comm" 2>/dev/null || ps -o comm= -p "$PPID")\n'
        'case "$parent" in *supervisor) kill -9 "$PPID" ;; esac; sleep 5\n',
    )
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"killer": killer}), "android-x86_64")
    try:
        with pytest.raises(RuntimeError, match="reported no outcome"):
            executor.run(ExecutionRequest("killer"))
        assert executor.failed
    finally:
        executor.close()


def test_a_staged_program_replaced_after_admission_never_runs(tmp_path, built):
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        staged = Path(executor.base) / "programs" / "probe"
        staged.chmod(0o700)
        staged.write_bytes(b"#!/bin/sh\nexit 0\n")
        with pytest.raises(RuntimeError, match="no longer matches its bundle digest"):
            executor.run(ExecutionRequest("probe", ("exit3",)))
    finally:
        executor.close()


def test_each_run_gets_a_fresh_cwd_and_leaves_none_behind(tmp_path, built):
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        for _ in range(2):
            result = executor.run(ExecutionRequest("probe", ("cwd",), stdin=b"x"))
            assert (result.exit_status, result.stdout) == (0, b"fresh\n")
        assert not list((Path(executor.base) / "runs").iterdir())
        assert not list((Path(executor.base) / "control").iterdir())
    finally:
        executor.close()


def test_each_run_gets_writable_temporary_storage_and_removes_it(tmp_path, built, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path / "unavailable-host-temp"))
    probe = script(
        tmp_path,
        "temporary",
        'test "$TMPDIR" = "$PWD" || exit 2\n'
        'test ! -e "$TMPDIR/marker" || exit 3\n'
        'printf data > "$TMPDIR/marker" || exit 4\n'
        'printf "%s\\n" "$TMPDIR"\n',
    )
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"temporary": probe}), "android-x86_64")
    try:
        paths = []
        for _ in range(2):
            result = executor.run(ExecutionRequest("temporary"))
            assert result.exit_status == 0, result.stderr
            path = Path(result.stdout.decode().strip())
            assert path.parent == Path(executor.base) / "runs"
            assert not path.exists()
            paths.append(path)
        assert paths[0] != paths[1]
    finally:
        executor.close()


def test_a_request_can_override_its_temporary_directory(tmp_path, built):
    temporary = tmp_path / "requested-temp"
    temporary.mkdir()
    probe = script(tmp_path, "temporary", 'printf data > "$TMPDIR/marker" || exit 4\n')
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"temporary": probe}), "android-x86_64")
    try:
        result = executor.run(ExecutionRequest("temporary", env={"TMPDIR": str(temporary)}))
        assert result.exit_status == 0, result.stderr
        assert (temporary / "marker").read_text() == "data"
    finally:
        executor.close()


@pytest.mark.parametrize(
    "request_",
    [
        ExecutionRequest("probe", cwd_policy="bundle"),
        ExecutionRequest("probe", launch_mode="app"),
        ExecutionRequest("probe", env={"BAD=NAME": "x"}),
        ExecutionRequest("probe", argv=("NUL\0",)),
        ExecutionRequest("probe", timeout_s=0),
        ExecutionRequest("unknown"),
    ],
)
def test_requests_outside_the_protocol_are_refused(tmp_path, built, request_):
    executor, _ = executor_for(tmp_path, built)
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        with pytest.raises(ValueError):
            executor.run(request_)
    finally:
        executor.close()


def test_the_registry_resolves_and_configures_the_android_executor(tmp_path):
    registry = ExecutorRegistry()
    assert registry.spec("android-emulator") == "tests.targets.android.executor:AndroidEmulatorExecutor"
    executor = registry.create(
        "android-emulator", {"sdk": str(tmp_path), "boot": "true", "state": str(tmp_path / "avds"), "api": "36"}
    )
    assert executor.serial == "emulator-5554" and executor.avd.api == "36"
    assert executor.transport.adb == tmp_path / "platform-tools" / "adb"
    with pytest.raises(ValueError, match="unknown android-emulator option"):
        registry.create("android-emulator", {"sdk": str(tmp_path), "device": "pixel"})
    with pytest.raises(ValueError, match="state"):
        registry.create("android-emulator", {"sdk": str(tmp_path), "boot": "true"})


# Output spilling and adb transport recovery (#151) ---------------------------------


def test_supervisor_spills_streams_past_threshold_and_keeps_small_streams_inline(built, tmp_path):
    out_file = tmp_path / "staged.stdout"
    err_file = tmp_path / "staged.stderr"
    small = subprocess.run(
        [
            str(built["supervisor"]),
            "-t",
            "10",
            "-i",
            "/dev/null",
            "-o",
            str(out_file),
            "-r",
            str(err_file),
            "-s",
            "32",
            "--",
            "/bin/sh",
            "-c",
            "printf small-out; printf small-err >&2",
        ],
        cwd=tmp_path,
        capture_output=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert small.returncode == 0
    assert small.stdout == b"small-out"
    assert not out_file.exists() and not err_file.exists()
    parsed, staged = AndroidEmulatorExecutor.parse_outcome(small.returncode, small.stdout, small.stderr)
    assert parsed[:4] == (0, None, b"small-out", b"small-err") and staged == {}

    large = subprocess.run(
        [
            str(built["supervisor"]),
            "-t",
            "10",
            "-i",
            "/dev/null",
            "-o",
            str(out_file),
            "-r",
            str(err_file),
            "-s",
            str(CHUNK_BYTES),
            "--",
            str(built["probe"]),
            "large",
        ],
        cwd=tmp_path,
        capture_output=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert large.returncode == 0
    assert large.stdout == b""
    parsed, staged = AndroidEmulatorExecutor.parse_outcome(large.returncode, large.stdout, large.stderr)
    assert parsed[:4] == (0, None, b"", b"")
    assert staged == {"stdout": 262144, "stderr": 262144}
    assert out_file.read_bytes() == b"O" * 262144
    assert err_file.read_bytes() == b"E" * 262144


def test_supervisor_enforces_output_limit_without_deadlocking_the_program(built, tmp_path):
    out_file = tmp_path / "limit.stdout"
    err_file = tmp_path / "limit.stderr"
    completed = subprocess.run(
        [
            str(built["supervisor"]),
            "-t",
            "10",
            "-i",
            "/dev/null",
            "-o",
            str(out_file),
            "-r",
            str(err_file),
            "-s",
            "16",
            "-m",
            "64",
            "--",
            str(built["probe"]),
            "large",
        ],
        cwd=tmp_path,
        capture_output=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stdout == b""
    with pytest.raises(RuntimeError, match="exceeded"):
        AndroidEmulatorExecutor.parse_outcome(completed.returncode, completed.stdout, completed.stderr)


def test_shell_large_recovers_from_adb_255_and_device_offline_mid_chunk_read(tmp_path, built, capsys):
    class FlakyChunkDevice(LocalDevice):
        def __init__(self, root: Path):
            super().__init__(root)
            self.dropped_stdout_chunk = False
            self.dropped_stderr_chunk = False

        def call(self, *arguments, timeout=60, input=b""):
            if arguments[:2] == ("shell", "-T") and "dd if=" in arguments[2]:
                command = arguments[2]
                if ".stdout" in command and "skip=3 " in command and not self.dropped_stdout_chunk:
                    self.calls.append(arguments)
                    self.dropped_stdout_chunk = True
                    self.online = False
                    return subprocess.CompletedProcess(arguments, 255, b"", b"")
                if ".stderr" in command and "skip=5 " in command and not self.dropped_stderr_chunk:
                    self.calls.append(arguments)
                    self.dropped_stderr_chunk = True
                    self.online = False
                    return subprocess.CompletedProcess(arguments, 1, b"", b"adb: device offline\n")
            return super().call(*arguments, timeout=timeout, input=input)

    root = tmp_path / "device"
    root.mkdir()
    transport = FlakyChunkDevice(tmp_path)
    executor = AndroidEmulatorExecutor(
        serial="emulator-5554", transport=transport, device_root=str(root), supervisor=built["supervisor"]
    )
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        result = executor.run(ExecutionRequest("probe", ("large",)))
    finally:
        executor.close()
    assert result.exit_status == 0 and not result.timed_out
    assert result.stdout == b"O" * 262144
    assert result.stderr == b"E" * 262144
    assert result.provenance["cleanup_warnings"] == []
    resets = result.provenance["transport_resets"]
    assert len(resets) == 2
    assert "staged stdout chunk 4/8" in resets[0]["reason"]
    assert "staged stderr chunk 6/8" in resets[1]["reason"]
    assert transport.calls.count(("wait-for-device",)) == 2
    assert transport.calls.count(("get-state",)) == 2
    dd_calls = [args[2] for args in transport.calls if args[:2] == ("shell", "-T") and "dd if=" in args[2]]
    assert len(dd_calls) == 18  # 8 stdout + 8 stderr + 2 retried chunks
    assert "[android-adb] recovered emulator-5554" in capsys.readouterr().err


def test_shell_large_recovers_from_adb_255_mid_launch_stream(tmp_path, built):
    class FlakyLaunchDevice(LocalDevice):
        def __init__(self, root: Path):
            super().__init__(root)
            self.dropped_launch = False
            self.dropped_sweep = False

        def stream(self, *arguments, timeout, limit=16 * 1024 * 1024):
            if not self.dropped_launch:
                self.calls.append(arguments)
                self.dropped_launch = True
                self.online = False
                return 255, b"O" * 4096, b"E" * 4096
            return super().stream(*arguments, timeout=timeout, limit=limit)

        def call(self, *arguments, timeout=60, input=b""):
            if arguments[:2] == ("shell", "-T") and "pkill -9 -f" in arguments[2] and not self.dropped_sweep:
                self.calls.append(arguments)
                self.dropped_sweep = True
                self.online = False
                return subprocess.CompletedProcess(arguments, 1, b"", b"adb: device offline\n")
            return super().call(*arguments, timeout=timeout, input=input)

    root = tmp_path / "device"
    root.mkdir()
    transport = FlakyLaunchDevice(tmp_path)
    executor = AndroidEmulatorExecutor(
        serial="emulator-5554", transport=transport, device_root=str(root), supervisor=built["supervisor"]
    )
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        result = executor.run(ExecutionRequest("probe", ("large",)))
        assert not list((Path(executor.base) / "runs").iterdir())
        assert not list((Path(executor.base) / "control").iterdir())
    finally:
        executor.close()
    assert result.exit_status == 0 and not result.timed_out
    assert result.stdout == b"O" * 262144
    assert result.stderr == b"E" * 262144
    assert len(result.provenance["transport_resets"]) == 2
    assert transport.calls.count(("wait-for-device",)) == 2


def test_app_large_reads_in_bounded_chunks_and_recovers_from_transport_drops(tmp_path, capsys):
    class FlakyLargeAppAdb:
        def __init__(self, stdout_bytes: bytes, stderr_bytes: bytes, exit_status: int = 0):
            self.stdout_bytes = stdout_bytes
            self.stderr_bytes = stderr_bytes
            self.exit_status = exit_status
            self.calls: list[list[str]] = []
            self.installed = False
            self.launched = False
            self.online = True
            self.files: dict[str, bytes] = {}
            self.dropped_stderr_chunk = False
            self.dropped_cleanup = False

        def __call__(self, command, **options):
            args = command[3:]
            self.calls.append(args)
            if args == ["wait-for-device"]:
                self.online = True
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args == ["get-state"]:
                if self.online:
                    return subprocess.CompletedProcess(command, 0, b"device\n", b"")
                return subprocess.CompletedProcess(command, 1, b"", b"adb: device offline\n")
            if args[:2] == ["shell", "getprop"]:
                return subprocess.CompletedProcess(command, 0, b"fake-api36\n", b"")
            if args[0] == "uninstall":
                if self.launched and not self.dropped_cleanup:
                    self.dropped_cleanup = True
                    self.online = False
                    return subprocess.CompletedProcess(command, 1, b"", b"adb: device offline\n")
                if not self.installed:
                    return subprocess.CompletedProcess(command, 1, b"", b"package is not installed")
                self.installed = False
                self.files.clear()
                return subprocess.CompletedProcess(command, 0, b"Success\n", b"")
            if args[:4] == ["shell", "pm", "list", "packages"]:
                payload = b"package:dev.btrc.testhost.fixture\n" if self.installed else b""
                return subprocess.CompletedProcess(command, 0, payload, b"")
            if args[0] == "install":
                self.installed = True
                return subprocess.CompletedProcess(command, 0, b"Success\n", b"")
            if args[:2] == ["shell", "run-as"]:
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:3] == ["shell", "am", "start"]:
                self.launched = True
                self.files["ready"] = b"1\n"
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:3] == ["shell", "am", "force-stop"]:
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:2] == ["shell", "pidof"]:
                return subprocess.CompletedProcess(command, 1, b"", b"")
            if args[:2] == ["shell", "-T"]:
                words = shlex.split(args[2])
                script = words[4]
                if script.startswith("cat > files/"):
                    name = script.removeprefix("cat > files/")
                    self.files[name] = options["input"]
                    if name == "start":
                        self.files.update(
                            stdout=self.stdout_bytes,
                            stderr=self.stderr_bytes,
                            exit_status=f"{self.exit_status}\n".encode(),
                            signal=b"0\n",
                        )
                    return subprocess.CompletedProcess(command, 0, b"", b"")
                if script.startswith("dd if=files/"):
                    parts = dict(token.split("=", 1) for token in script.split()[1:])
                    name = parts["if"].removeprefix("files/")
                    bs, skip = int(parts["bs"]), int(parts["skip"])
                    if name == "stderr" and skip == 4 and not self.dropped_stderr_chunk:
                        self.dropped_stderr_chunk = True
                        self.online = False
                        return subprocess.CompletedProcess(command, 255, b"", b"")
                    offset = bs * skip
                    return subprocess.CompletedProcess(command, 0, self.files[name][offset : offset + bs], b"")
                if "exit 45" in script:
                    name = "stdout" if "files/stdout" in script else "stderr"
                    data = self.files[name]
                    if len(data) <= CHUNK_BYTES:
                        return subprocess.CompletedProcess(command, 0, data, b"")
                    return subprocess.CompletedProcess(command, 45, b"", f"{len(data)}\n".encode())
                for name in ("ready", "exit_status", "signal"):
                    if f"files/{name}" in script:
                        if name in self.files:
                            return subprocess.CompletedProcess(command, 0, self.files[name], b"")
                        return subprocess.CompletedProcess(command, 42, b"", b"")
            raise AssertionError(f"unexpected adb call: {args}")

    (tmp_path / "host.apk").touch()
    (tmp_path / "programs.json").write_text(
        json.dumps({"app": {"mode": "app", "apk": "host.apk", "package": "dev.btrc.testhost.fixture"}})
    )
    transport = FlakyLargeAppAdb(b"O" * 262144, b"E" * 262144)
    executor = NativeActivityExecutor(tmp_path, "emulator-5554", transport=transport)
    executor.adb_transport.recovery_poll = 0.0
    executor.prepare(tmp_path, "android-x86_64")
    result = executor.run(ExecutionRequest("app", ("large",)))
    assert result.exit_status == 0 and not result.timed_out
    assert result.stdout == b"O" * 262144
    assert result.stderr == b"E" * 262144
    assert not transport.installed
    resets = result.provenance["transport_resets"]
    assert len(resets) == 2
    assert "read app file stderr chunk 5/8" in resets[0]["reason"]
    assert "uninstall" in resets[1]["reason"]
    assert transport.calls.count(["wait-for-device"]) == 2
    assert transport.calls.count(["get-state"]) == 2
    assert "[android-adb] recovered emulator-5554" in capsys.readouterr().err


def test_real_fixture_failures_and_wrong_bytes_are_never_masked_as_transport_retries(tmp_path, built):
    # Shell mode: non-zero exit (including 255) and scary stderr text are real outcomes, never retried.
    noisy_exit3 = script(tmp_path, "noisy3", "printf 'adb: device offline\\n' >&2; exit 3\n")
    exit255 = script(tmp_path, "exit255", "printf 'real exit 255\\n' >&2; exit 255\n")
    wrong_large = script(
        tmp_path,
        "wrong_large",
        f'"{built["probe"]}" large | sed "s/O/X/"\n',
    )
    executor, transport = executor_for(tmp_path, built)
    executor.prepare(
        write_bundle(
            tmp_path / "bundle",
            {"noisy3": noisy_exit3, "exit255": exit255, "wrong_large": wrong_large},
        ),
        "android-x86_64",
    )
    try:
        res3 = executor.run(ExecutionRequest("noisy3"))
        assert (res3.exit_status, res3.stderr, res3.provenance["transport_resets"]) == (
            3,
            b"adb: device offline\n",
            [],
        )
        res255 = executor.run(ExecutionRequest("exit255"))
        assert (res255.exit_status, res255.stderr, res255.provenance["transport_resets"]) == (
            255,
            b"real exit 255\n",
            [],
        )
        res_wrong = executor.run(ExecutionRequest("wrong_large"))
        assert res_wrong.exit_status == 0 and res_wrong.stdout != b"O" * 262144
        assert len(res_wrong.stdout) == 262144 and res_wrong.stdout.startswith(b"X")
        assert res_wrong.provenance["transport_resets"] == []
    finally:
        executor.close()
    assert ("wait-for-device",) not in transport.calls

    # App mode: real non-zero exit or wrong bytes never trigger wait-for-device and fail HostFixtureCheck.
    class WrongAppAdb:
        def __init__(self):
            self.calls: list[list[str]] = []
            self.installed = False
            self.files: dict[str, bytes] = {}

        def __call__(self, command, **options):
            args = command[3:]
            self.calls.append(args)
            if args[:2] == ["shell", "getprop"]:
                return subprocess.CompletedProcess(command, 0, b"fake\n", b"")
            if args[0] == "uninstall":
                if not self.installed:
                    return subprocess.CompletedProcess(command, 1, b"", b"not installed")
                self.installed = False
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:4] == ["shell", "pm", "list", "packages"]:
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[0] == "install":
                self.installed = True
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:2] == ["shell", "run-as"] or args[:3] == ["shell", "am", "force-stop"]:
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:2] == ["shell", "pidof"]:
                return subprocess.CompletedProcess(command, 1, b"", b"")
            if args[:3] == ["shell", "am", "start"]:
                self.files["ready"] = b"1\n"
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if args[:2] == ["shell", "-T"]:
                script_text = shlex.split(args[2])[4]
                if script_text.startswith("cat > files/"):
                    name = script_text.removeprefix("cat > files/")
                    self.files[name] = options["input"]
                    if name == "start":
                        self.files.update(
                            stdout=b"WRONG", stderr=b"adb: device offline\n", exit_status=b"7\n", signal=b"0\n"
                        )
                    return subprocess.CompletedProcess(command, 0, b"", b"")
                if "exit 45" in script_text:
                    name = "stdout" if "files/stdout" in script_text else "stderr"
                    return subprocess.CompletedProcess(command, 0, self.files[name], b"")
                for name in ("ready", "exit_status", "signal"):
                    if f"files/{name}" in script_text:
                        return subprocess.CompletedProcess(command, 0, self.files[name], b"")
            raise AssertionError(f"unexpected adb call: {args}")

    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "host.apk").touch()
    (app_dir / "programs.json").write_text(
        json.dumps({"app": {"mode": "app", "apk": "host.apk", "package": "dev.btrc.testhost.fixture"}})
    )
    app_transport = WrongAppAdb()
    app_exec = NativeActivityExecutor(app_dir, "emulator-5554", transport=app_transport)
    app_exec.prepare(app_dir, "android-x86_64")
    app_res = app_exec.run(ExecutionRequest("app", ("stdout",)))
    assert (app_res.exit_status, app_res.stdout, app_res.stderr) == (7, b"WRONG", b"adb: device offline\n")
    assert app_res.provenance["transport_resets"] == []
    assert ["wait-for-device"] not in app_transport.calls


def test_dead_emulator_fails_fast_without_waiting_for_device(tmp_path, built):
    # Shell mode with an owned AvdManager whose emulator process has exited.
    from types import SimpleNamespace

    alive_state = [True]

    class DyingDevice(LocalDevice):
        def stream(self, *arguments, timeout, limit=16 * 1024 * 1024):
            self.calls.append(arguments)
            alive_state[0] = False
            return 255, b"", b"adb: device offline\n"

    root = tmp_path / "device"
    root.mkdir()
    fake_avd = AvdManager(tmp_path, tmp_path / "state")
    fake_avd.process = SimpleNamespace(pid=9999, poll=lambda: None if alive_state[0] else 137)
    transport = DyingDevice(tmp_path)
    executor = AndroidEmulatorExecutor(
        serial="emulator-5554",
        transport=transport,
        device_root=str(root),
        supervisor=built["supervisor"],
        avd=fake_avd,
    )
    executor.booted = {"serial": "emulator-5554"}
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    with pytest.raises(RuntimeError, match="no longer running") as caught:
        executor.run(ExecutionRequest("probe", ("large",)))
    assert ("wait-for-device",) not in transport.calls
    assert any("cleanup skipped" in note for note in caught.value.__notes__)

    # App mode with alive=lambda: False fails fast without calling wait-for-device.
    app_calls: list[list[str]] = []
    app_alive = [True]

    def dead_app_transport(command, **options):
        args = command[3:]
        app_calls.append(args)
        if args[:2] == ["shell", "getprop"]:
            return subprocess.CompletedProcess(command, 0, b"fake\n", b"")
        if args[0] == "uninstall":
            return subprocess.CompletedProcess(command, 0, b"", b"")
        if args[0] == "install":
            app_alive[0] = False
            return subprocess.CompletedProcess(command, 255, b"", b"adb: device offline\n")
        raise AssertionError(f"unexpected call after emulator died: {args}")

    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "host.apk").touch()
    (app_dir / "programs.json").write_text(
        json.dumps({"app": {"mode": "app", "apk": "host.apk", "package": "dev.btrc.testhost.fixture"}})
    )
    app_exec = NativeActivityExecutor(
        app_dir, "emulator-5554", transport=dead_app_transport, alive=lambda: app_alive[0]
    )
    app_exec.prepare(app_dir, "android-x86_64")
    with pytest.raises(RuntimeError, match="no longer running") as app_caught:
        app_exec.run(ExecutionRequest("app", ("large",)))
    assert ["wait-for-device"] not in app_calls
    assert any("cleanup skipped" in note for note in app_caught.value.__notes__)


def test_cleanup_and_process_sweep_recover_after_transient_device_offline(tmp_path, built):
    class OfflineCleanupDevice(LocalDevice):
        def __init__(self, root: Path):
            super().__init__(root)
            self.fail_remove = True
            self.fail_sweep = True

        def call(self, *arguments, timeout=60, input=b""):
            if arguments[:2] == ("shell", "-T"):
                command = arguments[2]
                if "rm -rf" in command and self.fail_remove:
                    self.calls.append(arguments)
                    self.fail_remove = False
                    self.online = False
                    return subprocess.CompletedProcess(arguments, 1, b"", b"adb: device offline\n")
                if "pkill -9 -f" in command and self.fail_sweep:
                    self.calls.append(arguments)
                    self.fail_sweep = False
                    self.online = False
                    return subprocess.CompletedProcess(arguments, 1, b"", b"adb: device offline\n")
            return super().call(*arguments, timeout=timeout, input=input)

    root = tmp_path / "device"
    root.mkdir()
    transport = OfflineCleanupDevice(tmp_path)
    killer = script(
        tmp_path,
        "killer",
        'parent=$(cat "/proc/$PPID/comm" 2>/dev/null || ps -o comm= -p "$PPID")\n'
        'case "$parent" in *supervisor) kill -9 "$PPID" ;; esac; sleep 5\n',
    )
    executor = AndroidEmulatorExecutor(
        serial="emulator-5554", transport=transport, device_root=str(root), supervisor=built["supervisor"]
    )
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"], "killer": killer}), "android-x86_64")
    try:
        # 1. Normal run whose post-run remove() hits a transient offline hiccup recovers cleanly.
        ok = executor.run(ExecutionRequest("probe", ("stdout",)))
        assert (ok.exit_status, ok.stdout, ok.provenance["cleanup_warnings"]) == (0, b"stdout\n", [])
        assert len(ok.provenance["transport_resets"]) == 1
        assert not list((Path(executor.base) / "runs").iterdir())

        # 2. Failed run whose failure-path sweep() and remove() hit transient offline recover cleanly.
        transport.fail_remove = True
        with pytest.raises(RuntimeError, match="reported no outcome") as caught:
            executor.run(ExecutionRequest("killer"))
        assert not any("also failed" in note for note in getattr(caught.value, "__notes__", []))
        assert not list((Path(executor.base) / "runs").iterdir())
        assert not list((Path(executor.base) / "control").iterdir())
    finally:
        executor.close()
    assert transport.calls.count(("wait-for-device",)) == 3


def test_truncated_staged_output_and_unrecoverable_offline_fail_cleanly(tmp_path, built):
    # A truncated staged file raises immediately without retrying as a transport drop.
    class TruncatingDevice(LocalDevice):
        def call(self, *arguments, timeout=60, input=b""):
            result = super().call(*arguments, timeout=timeout, input=input)
            if arguments[:2] == ("shell", "-T") and "dd if=" in arguments[2] and ".stdout" in arguments[2]:
                return subprocess.CompletedProcess(arguments, 0, result.stdout[:10], result.stderr)
            return result

    root = tmp_path / "device"
    root.mkdir()
    truncating = TruncatingDevice(tmp_path)
    executor = AndroidEmulatorExecutor(
        serial="emulator-5554", transport=truncating, device_root=str(root), supervisor=built["supervisor"]
    )
    executor.prepare(write_bundle(tmp_path / "bundle", {"probe": built["probe"]}), "android-x86_64")
    try:
        with pytest.raises(RuntimeError, match="returned 10 bytes, expected"):
            executor.run(ExecutionRequest("probe", ("large",)))
    finally:
        executor.close()
    assert ("wait-for-device",) not in truncating.calls

    # A hung emulator whose adbd never reconnects stops cleanly at recovery_timeout.
    hung_calls = []

    def hung_runner(command, **options):
        args = command[3:]
        hung_calls.append(args)
        if args == ["wait-for-device"]:
            raise subprocess.TimeoutExpired(command, options["timeout"])
        return subprocess.CompletedProcess(command, 1, b"", b"adb: device offline\n")

    hung = AdbTransport(tmp_path / "adb", "emulator-5554", runner=hung_runner, recovery_timeout=0.05, recovery_poll=0.0)
    with pytest.raises(RuntimeError, match="did not recover within"):
        hung.wait_for_device(reason="test hung")
    assert ["wait-for-device"] in hung_calls
