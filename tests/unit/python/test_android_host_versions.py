"""Android host version drift and the NativeActivity spike's transport contracts, without a device.

The protocol-1 shell executor and its supervisor are tested in test_android_executor.py.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urljoin
from xml.dom import minidom

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS, TOOL_TIMEOUT, requires_host_c_compiler
from tests.targets.android.app import NativeActivityExecutor
from tests.targets.android.avd import AvdManager
from tests.targets.android.build import AndroidHostBuilder
from tests.targets.android.executor import ExecutionRequest
from tests.targets.android.sdk import SDKVersions

REPO = Path(__file__).resolve().parents[3]
ANDROID = REPO / "tests/targets/android"


def test_16k_arm_image_archive_resolves_against_the_google_apis_feed():
    # The SDK package tag differs from the directory that serves its feed.
    feed = "https://dl.google.com/android/repository/sys-img/google_apis/sys-img2-3.xml"
    images = json.loads((REPO / "nix/android-repo-overlay.json").read_text())["images"]
    for archive in images["36"]["page_size_16kb"]["arm64-v8a"]["archives"]:
        url = archive["url"]
        assert url == urljoin(feed, url.rsplit("/", 1)[1])


def test_sdkmanager_package_list_uses_the_integrator_pins():
    versions = SDKVersions()
    packages = versions.packages()
    assert len(packages) == len(set(packages))
    assert f"ndk;{versions.ndk}" in packages
    assert f"cmdline-tools;{versions.commandline}" in packages
    for api in versions.apis:
        assert f"platforms;android-{api}" in packages
        assert f"system-images;android-{api};google_apis;x86_64" in packages
    assert not any("ps16k" in name or "arm64" in name for name in packages)
    overlay = json.loads((REPO / "nix/android-repo-overlay.json").read_text())["packages"]
    for name, revision in (
        ("emulator", versions.emulator),
        ("platform-tools", versions.platform_tools),
        ("cmdline-tools", versions.commandline),
    ):
        assert overlay[name][revision]["revision"] == revision


def test_one_apis_packages_keep_the_tools_and_only_its_image():
    versions = SDKVersions()
    api = versions.apis[0]
    packages = versions.packages(api)
    assert set(packages) == {name for name in versions.packages() if "android-" not in name} | {
        f"platforms;android-{api}",
        f"system-images;android-{api};google_apis;x86_64",
    }
    for image in versions.apis:
        assert versions.packages(image, all_platforms=True) == [
            name
            for name in versions.packages()
            if not name.startswith("system-images;") or name == f"system-images;android-{image};google_apis;x86_64"
        ]
    with pytest.raises(ValueError, match="not pinned"):
        versions.packages("28")


def test_a_pinned_archive_that_does_not_match_its_checksum_is_never_installed(tmp_path):
    (tmp_path / "emulator").mkdir()
    (tmp_path / "emulator/package.xml").write_bytes(b"<registration/>")
    with pytest.raises(ValueError, match=r"emulator .*: size/sha1 mismatch"):
        SDKVersions().install_archives(tmp_path, fetch=lambda url: b"not the archive")
    assert (tmp_path / "emulator/package.xml").read_bytes() == b"<registration/>"


def test_pin_change_updates_packages_and_cache_key(tmp_path):
    original = (REPO / "nix/platforms.nix").read_text()
    original_versions = SDKVersions()
    changed = tmp_path / "platforms.nix"
    changed.write_text(original.replace(f'ndkVersion = "{original_versions.ndk}"', 'ndkVersion = "99.0.123"'))
    current = SDKVersions(changed)
    assert "ndk;99.0.123" in current.packages()
    assert f"ndk;{original_versions.ndk}" not in current.packages()
    assert current.cache_key() != original_versions.cache_key()


def test_nonliteral_pin_cannot_silently_select_latest(tmp_path):
    path = tmp_path / "platforms.nix"
    path.write_text(
        (REPO / "nix/platforms.nix").read_text().replace('emulatorVersion = "37.2.12";', "emulatorVersion = latest;")
    )
    with pytest.raises(ValueError, match="emulatorVersion"):
        SDKVersions(path)


def test_installed_sdk_revisions_are_checked(tmp_path):
    versions = SDKVersions()
    directories = {
        "emulator": versions.emulator,
        "platform-tools": versions.platform_tools,
        f"cmdline-tools/{versions.commandline}": versions.commandline,
        f"ndk/{versions.ndk}": versions.ndk,
        **{f"build-tools/{version}": version for version in versions.build_tools},
    }
    for relative, revision in directories.items():
        path = tmp_path / relative / "source.properties"
        path.parent.mkdir(parents=True)
        path.write_text(f"Pkg.Revision = {revision}\n")
    for api in versions.apis:
        for relative in (
            f"platforms/android-{api}/android.jar",
            f"system-images/android-{api}/google_apis/x86_64/system.img",
        ):
            path = tmp_path / relative
            path.parent.mkdir(parents=True)
            path.touch()
    versions.verify(tmp_path)
    # One API's check needs only that API's payloads.
    for api in versions.apis[1:]:
        (tmp_path / f"system-images/android-{api}/google_apis/x86_64/system.img").unlink()
    versions.verify(tmp_path, versions.apis[0])
    versions.verify(tmp_path, versions.apis[0], all_platforms=True)
    if versions.apis[1:]:
        with pytest.raises(ValueError, match="missing SDK package payload"):
            versions.verify(tmp_path)
        (tmp_path / f"platforms/android-{versions.apis[1]}/android.jar").unlink()
        with pytest.raises(ValueError, match=r"android\.jar"):
            versions.verify(tmp_path, versions.apis[0], all_platforms=True)
        versions.verify(tmp_path, versions.apis[0])
    (tmp_path / "emulator/source.properties").write_text("Pkg.Revision = 99.0.0\n")
    with pytest.raises(ValueError, match="expected revision"):
        versions.verify(tmp_path)


@pytest.mark.parametrize("package", ["emulator", "platform-tools"])
def test_pinned_archive_keeps_sdk_registration_with_actual_revision(tmp_path, package):
    versions = SDKVersions()
    expected = {"emulator": versions.emulator, "platform-tools": versions.platform_tools}[package]
    directory = tmp_path / package
    directory.mkdir()
    (directory / "source.properties").write_text(f"Pkg.Revision={expected}\n")
    registration = f'''<repository xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
        xmlns:generic="http://schemas.android.com/repository/android/generic/02">
        <license id="android-sdk-license" type="text">original license</license>
        <localPackage path="{package}" obsolete="false">
        <type-details xsi:type="generic:genericDetailsType"/>
        <revision><major>99</major><minor>0</minor><micro>1</micro><preview>2</preview></revision>
        <dependencies><dependency path="future-package"/></dependencies>
        <display-name>Android tools</display-name><uses-license ref="android-sdk-license"/>
        </localPackage></repository>'''
    versions.register_archive(tmp_path, package, registration)
    document = minidom.parse(str(directory / "package.xml"))
    row = document.getElementsByTagName("localPackage")[0]
    assert row.getAttribute("path") == package
    revision = row.getElementsByTagName("revision")[0]
    assert (
        ".".join(revision.getElementsByTagName(part)[0].firstChild.data for part in ("major", "minor", "micro"))
        == expected
    )
    assert not revision.getElementsByTagName("preview")
    assert not row.getElementsByTagName("dependencies")
    assert document.documentElement.getAttribute("xmlns:generic").endswith("/generic/02")
    assert row.getElementsByTagName("type-details")[0].getAttribute("xsi:type") == "generic:genericDetailsType"
    assert document.getElementsByTagName("license")[0].firstChild.data == "original license"


def test_archive_registration_refuses_wrong_payload_and_identity(tmp_path):
    versions = SDKVersions()
    directory = tmp_path / "emulator"
    directory.mkdir()
    properties = directory / "source.properties"
    properties.write_text("Pkg.Revision=99.0.0\n")
    with pytest.raises(ValueError, match="expected revision"):
        versions.register_archive(tmp_path, "emulator", "<repository/>")
    properties.write_text(f"Pkg.Revision={versions.emulator}\n")
    with pytest.raises(ValueError, match="wrong package identity"):
        versions.register_archive(
            tmp_path, "emulator", '<repository><localPackage path="platform-tools"/></repository>'
        )
    assert not (directory / "package.xml").exists()


def test_a_gradle_build_that_could_not_fetch_its_dependencies_is_tried_again(capsys):
    """Maven Central's "429 Too Many Requests" stopped a hosted build before it compiled anything."""

    refused = (
        "> Could not resolve org.ow2.asm:asm-commons:9.9.\n"
        "   > Could not GET 'https://repo.maven.apache.org/maven2/org/ow2/asm/asm-commons/9.9/asm-commons-9.9.pom'. "
        "Received status code 429 from server: Too Many Requests\nBUILD FAILED in 21s\n"
    )

    def builds(outputs):
        """Run the build against Gradle runs that end as `outputs` say; what ran and how long it waited."""

        remaining, commands, waits = list(outputs), [], []

        def run(command, **options):
            commands.append(command)
            assert options["timeout"] == 600 and options["text"] is True
            code, text = remaining.pop(0)
            return subprocess.CompletedProcess(command, code, text)

        try:
            AndroidHostBuilder.gradle(["gradlew", "assembleDebug"], run=run, sleep=waits.append)
            failure = None
        except subprocess.CalledProcessError as error:
            failure = error
        return len(commands), waits, failure

    # Refused twice, then served: the build goes through, having waited longer the second time.
    assert builds([(1, refused), (1, refused), (0, "BUILD SUCCESSFUL\n")]) == (3, [30.0, 60.0], None)
    assert "attempt 2 of 3" in capsys.readouterr().out
    # Still refused at the last attempt: the failure is the build's, with Gradle's own words.
    runs, waits, failure = builds([(1, refused)] * 3)
    assert (runs, waits) == (3, [30.0, 60.0]) and failure.returncode == 1 and "429" in failure.output
    # A build that fails for a reason of its own is not run again.
    runs, waits, failure = builds([(1, "e: Main.kt: (3, 5): Unresolved reference: nothing\nBUILD FAILED in 9s\n")])
    assert (runs, waits) == (1, []) and failure.returncode == 1
    assert builds([(0, "BUILD SUCCESSFUL\n")]) == (1, [], None)


def test_gradle_wrapper_is_the_pinned_official_artifact():
    wrapper = ANDROID / "app/gradle/wrapper"
    assert (
        hashlib.sha256((wrapper / "gradle-wrapper.jar").read_bytes()).hexdigest()
        == "497c8c2a7e5031f6aa847f88104aa80a93532ec32ee17bdb8d1d2f67a194a9c7"
    )
    properties = (wrapper / "gradle-wrapper.properties").read_text()
    assert "gradle-9.6.0-bin.zip" in properties
    assert "distributionSha256Sum=bbaeb2fef8710818cf0e261201dab964c572f92b942812df0c3620d62a529a01" in properties


@pytest.mark.parametrize(
    "row",
    [
        "",
        "LOAD 0x000000 0x0 0x0 0x10 0x10 R E 0x1000",
        "LOAD 0x0 0x0 0x0 0x10 0x10 RW 0x4000\nLOAD 0x0 0x0 0x0 0x10 0x10 R 0x1000",
    ],
)
def test_alignment_check_rejects_any_small_load_segment(row):
    with pytest.raises(ValueError, match="LOAD"):
        AndroidHostBuilder.load_alignment(row)


def test_alignment_check_accepts_all_16k_or_larger_segments():
    AndroidHostBuilder.load_alignment(
        "LOAD 0x0 0x0 0x0 0x10 0x10 R E 0x4000\nLOAD 0x4000 0x4000 0x4000 0x10 0x10 RW 0x10000"
    )


def test_builder_cannot_claim_pinned_provenance_for_another_ndk(tmp_path):
    (tmp_path / "source.properties").write_text("Pkg.Revision = 99.0.0\n")
    with pytest.raises(ValueError, match=r"platforms\.nix revision"):
        AndroidHostBuilder(tmp_path, tmp_path / "output")


@pytest.mark.parametrize("api,port", [("1", 5554), ("29", 5555), ("29", 1)])
def test_avd_rejects_unpinned_apis_and_invalid_ports(tmp_path, api, port):
    with pytest.raises(ValueError):
        AvdManager(tmp_path, tmp_path / "state", api=api, port=port)


def test_avd_requires_kvm_before_spawning(tmp_path, monkeypatch):
    manager = AvdManager(tmp_path, tmp_path / "state")
    monkeypatch.setattr("tests.targets.android.avd.os.access", lambda *_: False)
    with pytest.raises(RuntimeError, match="KVM"):
        manager.boot()
    assert manager.process is None


class FakeAdb:
    """Stateful shell-v2 transport model, not Android execution evidence."""

    def __init__(
        self,
        *,
        app_timeout=False,
        signum=0,
        status_error=None,
        app_exit_status=3,
        pending_polls=0,
        fail_write=False,
        lingering_polls=0,
        uninstall_error=False,
        cleanup_uninstall_error=False,
        stop_error=False,
        install_error=False,
    ):
        self.calls = []
        self.app_timeout = app_timeout
        self.signum = signum
        self.status_error = status_error
        self.app_exit_status = app_exit_status
        self.pending_polls = pending_polls
        self.fail_write = fail_write
        self.lingering_polls = lingering_polls
        self.uninstall_error = uninstall_error
        self.cleanup_uninstall_error = cleanup_uninstall_error
        self.stop_error = stop_error
        self.install_error = install_error
        self.installed = self.launched = False
        self.files = {}
        self.writes = {}
        self.status_polls = 0

    def __call__(self, command, **options):
        arguments = command[3:]
        self.calls.append((arguments, options))
        code, stdout, stderr = 0, b"", b""
        if arguments[:2] == ["shell", "-T"]:
            words = shlex.split(arguments[2])
            assert words[:4] == ["run-as", "dev.btrc.testhost.fixture", "sh", "-c"]
            assert len(words) == 5 and self.installed
            script = words[4]
            if script.startswith("cat > files/"):
                name = script.removeprefix("cat > files/")
                assert name in ("request.bin", "stdin", "start")
                if self.fail_write:
                    code, stderr = 1, b"write failed"
                else:
                    self.files[name] = self.writes[name] = options["input"]
                    if name == "start":
                        assert self.files["ready"] == b"1\n" and self.launched
                        self.files.update(stdout=b"app\x00stdout", stderr=b"app\x00stderr")
                        if not self.app_timeout:
                            self.files.update(
                                exit_status=f"{self.app_exit_status}\n".encode(), signal=f"{self.signum}\n".encode()
                            )
            elif (
                chunk_match := re.fullmatch(r"dd if=files/([a-z_]+) bs=([0-9]+) skip=([0-9]+) count=1", script)
            ) is not None:
                name, block_size, skip = chunk_match[1], int(chunk_match[2]), int(chunk_match[3])
                assert self.launched
                if name in self.files:
                    offset = block_size * skip
                    code, stdout = 0, self.files[name][offset : offset + block_size]
                else:
                    code, stderr = 1, b"dd: missing file\n"
            elif (
                probe_match := re.fullmatch(
                    r"if \[ ! -e files/([a-z_]+) \]; then exit 42; fi; "
                    r"if \[ ! -f files/\1 \]; then exit 43; fi; "
                    r'size=\$\(wc -c < files/\1\) \|\| exit 44; set -- \$size; \[ -n "\$1" \] \|\| exit 44; '
                    r'if \[ "\$1" -le ([0-9]+) \]; then cat files/\1; else printf "%s\\n" "\$1" >&2; exit 45; fi',
                    script,
                )
            ) is not None:
                name, threshold = probe_match[1], int(probe_match[2])
                assert self.launched
                if name not in self.files:
                    code = 42
                elif len(self.files[name]) <= threshold:
                    code, stdout = 0, self.files[name]
                else:
                    code, stderr = 45, f"{len(self.files[name])}\n".encode()
            else:
                match = re.fullmatch(r"if \[ ! -e files/([a-z_]+) \]; then exit 42; fi; cat files/\1", script)
                assert match is not None, f"unknown remote script: {script}"
                name = match[1]
                assert self.launched
                if name == "exit_status":
                    self.status_polls += 1
                    if self.status_error == "timeout":
                        raise subprocess.TimeoutExpired(command, options["timeout"])
                    if self.status_error in ("transport", "client"):
                        return subprocess.CompletedProcess(
                            command, 255 if self.status_error == "transport" else 1, b"", b"disconnected"
                        )
                    if self.pending_polls:
                        self.pending_polls -= 1
                        return subprocess.CompletedProcess(command, 42, b"", b"")
                code, stdout = (0, self.files[name]) if name in self.files else (42, b"")
        elif arguments == ["wait-for-device"]:
            code = 0
        elif arguments == ["get-state"]:
            stdout = b"device\n"
        elif arguments[0] == "install":
            assert not self.installed
            self.installed = True
            if self.install_error:
                code, stderr = 1, b"install failed after creating package"
        elif arguments[0] == "uninstall":
            if self.uninstall_error or (self.cleanup_uninstall_error and self.launched):
                code, stderr = 1, b"uninstall failed"
            elif not self.installed:
                code, stderr = 1, b"package is not installed"
            else:
                self.installed = False
                self.files.clear()
        elif arguments[:4] == ["shell", "pm", "list", "packages"]:
            stdout = b"package:dev.btrc.testhost.fixture\n" if self.installed else b""
        elif arguments[:3] == ["shell", "am", "start"]:
            assert self.installed and set(self.files) == {"request.bin", "stdin"}
            self.launched = True
            self.files["ready"] = b"1\n"
        elif arguments[:3] == ["shell", "am", "force-stop"]:
            if self.stop_error:
                code, stderr = 1, b"force-stop failed"
        elif arguments[:2] == ["shell", "pidof"]:
            if self.lingering_polls:
                self.lingering_polls -= 1
                stdout = b"1234\n"
            else:
                code = 1
        elif arguments[:2] == ["shell", "run-as"]:
            assert arguments[3:] == ["mkdir", "-p", "files"] and self.installed
        elif arguments[:2] == ["shell", "getprop"]:
            stdout = b"fake-build\n"
        else:
            raise AssertionError(f"unexpected adb command: {arguments}")
        return subprocess.CompletedProcess(command, code, stdout, stderr)


def executor_bundle(tmp_path, transport, mode="app"):
    assert mode == "app", "the shell mode is the protocol-1 executor (test_android_executor.py)"
    (tmp_path / "host.apk").touch()
    row = {"mode": "app", "apk": "host.apk", "package": "dev.btrc.testhost.fixture"}
    (tmp_path / "programs.json").write_text(json.dumps({"probe": row}))
    executor = NativeActivityExecutor(tmp_path, "emulator-5554", transport=transport)
    executor.prepare(tmp_path, "unit fixture")
    return executor


def test_app_mode_collects_exit_and_uninstalls_a_fresh_sandbox(tmp_path):
    transport = FakeAdb()
    executor = executor_bundle(tmp_path, transport)
    result = executor.run(ExecutionRequest("probe", ("arg",), b"input"))
    assert result.exit_status == 3 and not result.timed_out
    assert len([args for args, _ in transport.calls if args[0] == "uninstall"]) == 2
    assert transport.writes["stdin"] == b"input"
    assert transport.writes["request.bin"] == executor.configuration(ExecutionRequest("probe", ("arg",)))
    assert result.stdout == b"app\x00stdout" and result.stderr == b"app\x00stderr"
    assert result.signal is None
    assert result.provenance["install_s"] >= 0 and result.provenance["launch_s"] >= 0


def test_app_timeout_force_stops_and_verifies_process_exit(tmp_path):
    transport = FakeAdb(app_timeout=True)
    executor = executor_bundle(tmp_path, transport)
    result = executor.run(ExecutionRequest("probe", timeout_s=0.000001))
    assert result.exit_status is None and result.timed_out
    assert any(args[:3] == ["shell", "am", "force-stop"] for args, _ in transport.calls)
    assert any(args[:2] == ["shell", "pidof"] for args, _ in transport.calls)


def test_app_can_finish_before_its_first_displayed_frame(tmp_path):
    class FinishesBeforeDisplay(FakeAdb):
        def __call__(self, command, **options):
            result = super().__call__(command, **options)
            if command[3:6] == ["shell", "am", "start"] and "-W" in command:
                # API 29 run 37560687135: onCreate/onResume/onDestroy all
                # completed, but the display acknowledgement never arrived.
                assert self.files["ready"] == b"1\n"
                raise subprocess.TimeoutExpired(command, options["timeout"])
            return result

    transport = FinishesBeforeDisplay(pending_polls=1)
    executor = executor_bundle(tmp_path, transport)
    result = executor.run(ExecutionRequest("probe"))
    assert result.exit_status == 3 and not result.timed_out
    assert result.stdout == b"app\x00stdout" and result.stderr == b"app\x00stderr"
    assert transport.status_polls == 2 and not transport.installed


def test_app_launch_readiness_does_not_spend_the_fixture_timeout(tmp_path, monkeypatch):
    clock = [0.0]

    class DelayedReady(FakeAdb):
        def __call__(self, command, **options):
            result = super().__call__(command, **options)
            if command[3:5] == ["shell", "-T"] and "files/ready" in command[-1] and clock[0] == 0:
                clock[0] = 2.0  # Launch takes twice the fixture's execution budget.
                return subprocess.CompletedProcess(command, 42, b"", b"")
            return result

    monkeypatch.setattr("tests.targets.android.executor.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(
        "tests.targets.android.executor.time.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    transport = DelayedReady(app_timeout=True)
    executor = executor_bundle(tmp_path, transport)
    result = executor.run(ExecutionRequest("probe", timeout_s=1))
    assert result.timed_out and result.stdout == b"app\x00stdout"
    assert transport.writes["start"] == b"1\n"
    assert result.provenance["launch_s"] >= 2
    assert result.duration_s >= result.provenance["launch_s"] + 1
    assert not transport.installed


@pytest.mark.parametrize("ready", [None, b"2\n"])
def test_app_failed_launch_never_starts_the_fixture(tmp_path, monkeypatch, ready):
    clock = [0.0]

    class FailedReady(FakeAdb):
        def __call__(self, command, **options):
            result = super().__call__(command, **options)
            if command[3:5] == ["shell", "-T"] and "files/ready" in command[-1]:
                clock[0] += options["timeout"]
                return subprocess.CompletedProcess(command, 42 if ready is None else 0, ready or b"", b"")
            return result

    monkeypatch.setattr("tests.targets.android.executor.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(
        "tests.targets.android.executor.time.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    transport = FailedReady()
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(RuntimeError, match="ready"):
        executor.run(ExecutionRequest("probe", timeout_s=1))
    assert "start" not in transport.writes and not transport.installed
    assert clock[0] <= 30


def test_app_poll_timeout_is_bounded_by_remaining_program_budget(tmp_path):
    transport = FakeAdb(status_error="timeout")
    executor = executor_bundle(tmp_path, transport)
    result = executor.run(ExecutionRequest("probe", timeout_s=1))
    assert result.timed_out
    assert all(
        0 < options["timeout"] <= 1
        for args, options in transport.calls
        if args[:2] == ["shell", "-T"] and "files/exit_status" in args[-1]
    )
    assert any(args[:3] == ["shell", "am", "force-stop"] for args, _ in transport.calls)


@pytest.mark.parametrize("error", ["timeout", "transport", "client"])
def test_app_infrastructure_failure_always_force_stops_and_uninstalls(tmp_path, error):
    transport = FakeAdb(status_error=error)
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(RuntimeError, match="transport"):
        executor.run(ExecutionRequest("probe", timeout_s=60))
    assert any(args[:3] == ["shell", "am", "force-stop"] for args, _ in transport.calls)
    assert transport.calls[-1][0][0] == "uninstall"


@pytest.mark.parametrize(
    "execution_request",
    [
        ExecutionRequest("probe", env={"BAD=KEY": "x"}),
        ExecutionRequest("probe", argv=("NUL\0",)),
        ExecutionRequest("probe", timeout_s=0),
        ExecutionRequest("probe", cwd_policy="host"),
    ],
)
def test_request_validation_rejects_ambiguous_transport_inputs(execution_request):
    with pytest.raises(ValueError):
        NativeActivityExecutor.validate(execution_request)


def test_native_configuration_is_length_delimited_not_shell_source():
    request = ExecutionRequest("probe", ("space and ; shell", ""), env={"VALUE": "line\nvalue"})
    payload = NativeActivityExecutor.configuration(request)
    assert struct.unpack_from("<I", payload)[0] == 3
    assert b"space and ; shell" in payload and b"line\nvalue" in payload


def test_bundle_cannot_escape_its_artifact_directory(tmp_path):
    row = {"mode": "app", "apk": "../outside", "package": "dev.btrc.testhost.fixture"}
    (tmp_path / "programs.json").write_text(json.dumps({"probe": row}))
    transport = FakeAdb()
    with pytest.raises(ValueError, match="inside the bundle"):
        NativeActivityExecutor(tmp_path, "emulator-5554", transport=transport).prepare(tmp_path, "fixture")
    assert transport.calls == []


@pytest.mark.parametrize("status,signum", [(0, 0), (3, 0), (124, 0), (137, 0), (134, 6), (137, 9)])
def test_app_pending_status_then_normal_or_signal_exit(tmp_path, status, signum):
    transport = FakeAdb(app_exit_status=status, signum=signum, pending_polls=1)
    executor = executor_bundle(tmp_path, transport)
    result = executor.run(ExecutionRequest("probe"))
    assert (result.exit_status, result.signal, result.timed_out) == (
        None if signum else status,
        signum or None,
        False,
    )
    assert transport.status_polls == 2
    assert not transport.installed


def test_failed_app_payload_write_never_launches_and_cleans_up(tmp_path):
    transport = FakeAdb(fail_write=True)
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(RuntimeError, match="write failed"):
        executor.run(ExecutionRequest("probe"))
    assert not transport.launched and not transport.installed


@pytest.mark.parametrize("payload", [b"cat: not found\n", b"", b"-1\n", b"256\n", b"3\n4\n", b"9" * 5000])
def test_app_rejects_corrupt_exit_status(payload):
    with pytest.raises(RuntimeError, match="invalid exit status"):
        NativeActivityExecutor.status_number(payload, "exit status", 255)


def test_app_shutdown_waits_for_a_dying_process(tmp_path):
    transport = FakeAdb(lingering_polls=1)
    executor = executor_bundle(tmp_path, transport)
    executor.run(ExecutionRequest("probe"))
    assert len([args for args, _ in transport.calls if args[:2] == ["shell", "pidof"]]) == 2


@pytest.mark.parametrize("running", [False, True])
def test_app_shutdown_observes_slow_transport_before_enforcing_poll_budget(tmp_path, monkeypatch, running):
    clock = [0.0]

    class SlowShutdown(FakeAdb):
        def __call__(self, command, **options):
            result = super().__call__(command, **options)
            if command[3:5] == ["shell", "pidof"]:
                clock[0] += 3.0
                if options["timeout"] < 3.0:
                    raise subprocess.TimeoutExpired(command, options["timeout"])
            return result

    monkeypatch.setattr("tests.targets.android.app.time.monotonic", lambda: clock[0])
    transport = SlowShutdown(lingering_polls=int(running))
    executor = executor_bundle(tmp_path, transport)
    if running:
        with pytest.raises(RuntimeError, match="app process survived force-stop"):
            executor.stop_app("dev.btrc.testhost.fixture")
    else:
        executor.stop_app("dev.btrc.testhost.fixture")
    assert len([args for args, _ in transport.calls if args[:2] == ["shell", "pidof"]]) == 1


def test_app_shutdown_observes_absence_after_a_scheduler_delay(tmp_path, monkeypatch):
    ticks = iter((0.0, 3.0))
    monkeypatch.setattr("tests.targets.android.app.time.monotonic", lambda: next(ticks, 3.0))

    class DelayedObservation(FakeAdb):
        def __call__(self, command, **options):
            if command[3:5] == ["shell", "pidof"]:
                assert time.monotonic() == 3.0
            return super().__call__(command, **options)

    transport = DelayedObservation()
    executor_bundle(tmp_path, transport).stop_app("dev.btrc.testhost.fixture")
    assert len([args for args, _ in transport.calls if args[:2] == ["shell", "pidof"]]) == 1


@pytest.mark.parametrize("fault", ["timeout", "disconnected"])
def test_app_shutdown_transport_failure_still_fails_cleanup(tmp_path, fault):
    class UnavailableObservation(FakeAdb):
        def __call__(self, command, **options):
            result = super().__call__(command, **options)
            if command[3:5] == ["shell", "pidof"]:
                if fault == "timeout":
                    raise subprocess.TimeoutExpired(command, options["timeout"])
                return subprocess.CompletedProcess(command, 255, b"", b"disconnected")
            return result

    transport = UnavailableObservation()
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(ExceptionGroup, match="app cleanup failed") as caught:
        executor.run(ExecutionRequest("probe"))
    assert len(caught.value.exceptions) == 1
    assert isinstance(caught.value.exceptions[0], subprocess.TimeoutExpired if fault == "timeout" else RuntimeError)
    assert not transport.installed


def test_unknown_program_is_a_request_error(tmp_path):
    executor = executor_bundle(tmp_path, FakeAdb())
    with pytest.raises(ValueError, match="unknown program_id"):
        executor.run(ExecutionRequest("unknown"))


class LocalAdbProtocol:
    """Run the real POSIX shell boundary with AOSP client quoting/status rules.

    This exercises shell parsing, files and streams on the host. It is not adb,
    run-as permission, NativeActivity or emulator execution evidence.
    """

    def __init__(self, root):
        self.root = root
        (root / "files").mkdir()
        shim = root / "run-as"
        shim.write_text('#!/bin/sh\nshift\nexec "$@"\n')
        shim.chmod(0o755)

    def __call__(self, command, **options):
        arguments = command[3:]
        if arguments[:2] == ["shell", "-T"]:
            script = " ".join(arguments[2:])
            raw = False
        else:
            assert arguments[0] in ("exec-in", "exec-out")
            # AOSP client/commandline.cpp: argv[1] verbatim, then escape_arg.
            script = arguments[1] + "".join(" " + shlex.quote(word) for word in arguments[2:])
            raw = True
        completed = subprocess.run(
            ["sh", "-c", script],
            cwd=self.root,
            env={**os.environ, "PATH": str(self.root) + os.pathsep + os.environ["PATH"]},
            input=options["input"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if raw else subprocess.PIPE,
            timeout=TOOL_TIMEOUT,
            check=False,
        )
        return subprocess.CompletedProcess(
            command,
            0 if raw else completed.returncode,
            b"" if arguments[0] == "exec-in" else completed.stdout,
            b"" if raw else completed.stderr,
        )


def test_app_transfer_and_missing_file_status_use_real_shell_boundaries(tmp_path):
    transport = LocalAdbProtocol(tmp_path)
    executor = NativeActivityExecutor(tmp_path, "emulator-5554", transport=transport)
    request = ExecutionRequest(
        "probe", ("space and ' quote", "", "$(touch should-not-exist)"), env={"VALUE": "line\nvalue"}
    )
    payloads = {"request.bin": executor.configuration(request), "stdin": bytes(range(256)) + b"\r\n\x00"}
    for name, payload in payloads.items():
        executor.remote("run-as", "dev.btrc.testhost.fixture", "sh", "-c", f"cat > files/{name}", input=payload)
        assert (tmp_path / "files" / name).read_bytes() == payload
    assert executor.app_file("dev.btrc.testhost.fixture", "exit_status", optional=True) is None
    (tmp_path / "files/exit_status").write_bytes(b"3\n")
    assert executor.app_file("dev.btrc.testhost.fixture", "exit_status") == b"3\n"
    (tmp_path / "files/exit_status").unlink()
    (tmp_path / "files/exit_status").mkdir()
    with pytest.raises(RuntimeError, match="transport failed for exit_status"):
        executor.app_file("dev.btrc.testhost.fixture", "exit_status", optional=True)
    with pytest.raises(RuntimeError, match="transport failed for signal"):
        executor.app_file("dev.btrc.testhost.fixture", "signal")
    completed = executor.remote("sh", "-c", "printf 'output'; printf 'error' >&2; exit 7", check=False)
    assert (completed.returncode, completed.stdout, completed.stderr) == (7, b"output", b"error")
    assert not (tmp_path / "should-not-exist").exists()


def test_raw_exec_regression_reproduces_double_quote_and_missing_file(tmp_path):
    transport = LocalAdbProtocol(tmp_path)
    executor = NativeActivityExecutor(tmp_path, "emulator-5554", transport=transport)
    executor.adb(
        "exec-in",
        "run-as",
        "dev.btrc.testhost.fixture",
        "sh",
        "-c",
        shlex.quote("cat > files/request.bin"),
        input=b"lost",
    )
    assert not (tmp_path / "files/request.bin").exists()
    missing = executor.adb("exec-out", "run-as", "dev.btrc.testhost.fixture", "cat", "files/exit_status")
    assert missing.returncode == 0 and missing.stderr == b"" and b"files/exit_status" in missing.stdout
    # Without prequoting, one raw-client escape pass reaches the inner shell.
    executor.adb("exec-in", "run-as", "dev.btrc.testhost.fixture", "sh", "-c", "cat > files/request.bin", input=b"ok")
    assert (tmp_path / "files/request.bin").read_bytes() == b"ok"


def test_fixture_checks_remain_enabled_with_optimized_python():
    script = """
from tests.targets.android.check import HostFixtureCheck
from tests.targets.android.executor import ExecutionResult
class BrokenExecutor:
    def run(self, request):
        if request.argv[0] != "stdout":
            raise RuntimeError("the first fixture's incorrect exit status was accepted")
        return ExecutionResult(7, None, b"stdout\\n", b"", False, 0, {})
try:
    HostFixtureCheck({"app": (BrokenExecutor(), "app")}).run()
except AssertionError as error:
    if "exit status" not in str(error):
        raise RuntimeError("fixture failed for an unrelated reason") from error
else:
    raise RuntimeError("optimized Python disabled fixture validation")
"""
    subprocess.run([sys.executable, "-O", "-c", script], cwd=REPO, check=True, timeout=TOOL_TIMEOUT)


def test_failed_uninstall_cannot_reuse_an_installed_apps_stale_success(tmp_path):
    transport = FakeAdb(uninstall_error=True)
    transport.installed = True
    transport.files.update(exit_status=b"0\n", signal=b"0\n", stdout=b"stale", stderr=b"")
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(RuntimeError, match="still installed"):
        executor.run(ExecutionRequest("probe"))
    assert not transport.launched
    assert not any(args[0] == "install" for args, _ in transport.calls)
    assert transport.files["stdout"] == b"stale"


def test_missing_package_is_confirmed_before_fresh_install(tmp_path):
    transport = FakeAdb()
    executor = executor_bundle(tmp_path, transport)
    executor.run(ExecutionRequest("probe"))
    commands = [args for args, _ in transport.calls]
    inventory = next(index for index, args in enumerate(commands) if args[:4] == ["shell", "pm", "list", "packages"])
    install = next(index for index, args in enumerate(commands) if args[0] == "install")
    assert inventory < install


def test_app_cleanup_preserves_primary_error_and_attempts_both_actions(tmp_path):
    transport = FakeAdb(status_error="transport", stop_error=True, cleanup_uninstall_error=True)
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(RuntimeError, match="app file transport failed") as caught:
        executor.run(ExecutionRequest("probe"))
    notes = " ".join(caught.value.__notes__)
    assert "force-stop failed" in notes and "still installed" in notes
    assert len([args for args, _ in transport.calls if args[0] == "uninstall"]) == 2


def test_install_failure_still_attempts_package_cleanup(tmp_path):
    transport = FakeAdb(install_error=True)
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(RuntimeError, match="install failed"):
        executor.run(ExecutionRequest("probe"))
    assert not transport.installed
    assert any(args[:3] == ["shell", "am", "force-stop"] for args, _ in transport.calls)


def test_cleanup_failure_cannot_turn_a_successful_fixture_into_a_pass(tmp_path):
    transport = FakeAdb(stop_error=True)
    executor = executor_bundle(tmp_path, transport)
    with pytest.raises(ExceptionGroup, match="app cleanup failed"):
        executor.run(ExecutionRequest("probe"))
    assert not transport.installed


def test_failed_fixture_retains_completed_rows_and_cleanup_errors(tmp_path, monkeypatch):
    from tests.targets.android import check
    from tests.targets.android.executor import ExecutionResult

    actions = []

    class Executor:
        def prepare(self, *_):
            pass

        def run(self, request):
            if request.argv == ("stdout",):
                return ExecutionResult(0, None, b"stdout\n", b"", False, 0, {})
            raise RuntimeError("package service disappeared")

        def close(self):
            actions.append("executor-close")
            raise RuntimeError("cleanup service unavailable")

    class Manager:
        def create(self):
            pass

        def boot(self):
            return {"api": "29"}

        def diagnostics(self):
            actions.append("diagnostics")

        def close(self):
            actions.append("manager-close")

    monkeypatch.setattr(check, "AndroidEmulatorExecutor", lambda *_, **__: Executor())
    (tmp_path / "bundle.json").write_text(json.dumps({"target": {"label": "android-x86_64"}}))
    monkeypatch.setattr(check, "AvdManager", lambda *_, **__: Manager())
    output = tmp_path / "evidence/results.json"
    with pytest.raises(RuntimeError, match="package service disappeared"):
        check.main(
            [
                "--sdk",
                str(tmp_path),
                "--boot",
                "--state",
                str(tmp_path / "state"),
                "--bundle",
                str(tmp_path),
                "--output",
                str(output),
            ]
        )
    report = json.loads(output.read_text())
    assert report["status"] == "failed" and report["failure_stage"] == "fixtures"
    assert report["current_case"] == {"mode": "shell", "case": "stderr"}
    assert [row["case"] for row in report["results"]] == ["stdout"]
    assert "cleanup service unavailable" in report["notes"][0]
    assert actions == ["diagnostics", "executor-close", "manager-close"]


@pytest.mark.parametrize("emulator_status", [None, 17], ids=["running", "exited"])
def test_owned_emulator_diagnostics_continue_after_a_transport_timeout(tmp_path, monkeypatch, emulator_status):
    from types import SimpleNamespace

    manager = AvdManager(tmp_path, tmp_path / "state")
    manager.process = SimpleNamespace(pid=12345, poll=lambda: emulator_status)
    calls = []
    process_evidence = manager.state / f"{manager.name}-process.json"

    def adb(*args, **kwargs):
        # The original process observation must already be durable when even
        # the first guest query starts; an offline guest can stall that query.
        snapshot = json.loads(process_evidence.read_text())
        assert snapshot["pid"] == 12345 and snapshot["returncode"] == emulator_status
        assert snapshot["stage"] == "before_guest_diagnostics"
        assert snapshot["serial"] == manager.serial
        assert snapshot["wall_time_ns"] > 0 and snapshot["monotonic_ns"] > 0
        assert snapshot["emulator_log_bytes"] is None
        calls.append(args)
        assert kwargs["timeout"] == 15
        if args[0] == "logcat":
            raise subprocess.TimeoutExpired("logcat", 15)
        return subprocess.CompletedProcess(args, 0, b"guest evidence", b"")

    monkeypatch.setattr(manager, "adb", adb)
    manager.diagnostics()
    assert len(calls) == 3
    assert "diagnostic capture failed" in (manager.state / f"{manager.name}-logcat.log").read_text()
    assert b"guest evidence" in (manager.state / f"{manager.name}-services.log").read_bytes()


@requires_host_c_compiler
@pytest.mark.skipif(sys.platform == "win32", reason="Android activity lifecycle simulation requires POSIX fork")
def test_recreated_native_activity_does_not_restart_or_outlive_the_fixture(tmp_path):
    fixture = REPO / "tests/native/android_host"
    for index, compiler in enumerate(HOST_C_COMPILERS):
        sandbox = tmp_path / str(index)
        sandbox.mkdir()
        (sandbox / "request.bin").write_bytes(NativeActivityExecutor.configuration(ExecutionRequest("probe")))
        (sandbox / "stdin").write_bytes(b"")
        (sandbox / "start").write_bytes(b"1\n")
        executable = sandbox / "lifecycle"
        subprocess.run(
            [
                compiler,
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic-errors",
                "-pthread",
                "-I",
                str(fixture),
                str(fixture / "activity_recreation.c"),
                str(ANDROID / "app/host_main.c"),
                "-o",
                str(executable),
            ],
            check=True,
            capture_output=True,
            timeout=TOOL_TIMEOUT,
        )
        completed = subprocess.run(
            [str(executable), str(sandbox)],
            capture_output=True,
            timeout=TOOL_TIMEOUT,
        )
        assert completed.returncode == 0, completed.stderr.decode(errors="replace")
        assert (sandbox / "stdout").read_bytes() == b"before\nafter\n"
        assert (sandbox / "stderr").read_bytes() == b""
        assert (sandbox / "exit_status").read_bytes() == b"0\n"
        assert (sandbox / "signal").read_bytes() == b"0\n"


def test_mismatched_fixture_retains_its_actual_result(tmp_path, monkeypatch):
    from tests.targets.android import check
    from tests.targets.android.executor import ExecutionResult

    class Executor:
        def prepare(self, *_):
            pass

        def run(self, request):
            return ExecutionResult(3, None, b"partial\x00", b"diagnostic", False, 0.5, {"mode": "app"})

        def close(self):
            pass

    monkeypatch.setattr(check, "AndroidEmulatorExecutor", lambda *_, **__: Executor())
    (tmp_path / "bundle.json").write_text(json.dumps({"target": {"label": "android-x86_64"}}))
    output = tmp_path / "results.json"
    with pytest.raises(AssertionError, match="stdout or stderr"):
        check.main(["--sdk", str(tmp_path), "--bundle", str(tmp_path), "--output", str(output)])
    report = json.loads(output.read_text())
    assert report["status"] == "failed" and report["results"] == []
    actual = report["failed_result"]
    assert actual["case"] == "stdout" and actual["mode"] == "shell"
    assert actual["exit_status"] == 3 and actual["timed_out"] is False
    assert actual["stdout"] == {"bytes": 8, "sha256": hashlib.sha256(b"partial\x00").hexdigest()}
    assert actual["stderr"] == {"bytes": 10, "sha256": hashlib.sha256(b"diagnostic").hexdigest()}


def test_app_chunked_file_transfer_over_real_shell_boundaries(tmp_path):
    transport = LocalAdbProtocol(tmp_path)
    executor = NativeActivityExecutor(tmp_path, "emulator-5554", transport=transport)
    assert executor.app_file("dev.btrc.testhost.fixture", "stdout", optional=True, chunked=True) is None
    for size, name in ((0, "stdout"), (32768, "stdout"), (32769, "stdout"), (262144, "stderr")):
        payload = (bytes(range(256)) * ((size // 256) + 1))[:size]
        (tmp_path / "files" / name).write_bytes(payload)
        assert executor.app_file("dev.btrc.testhost.fixture", name, chunked=True) == payload
    (tmp_path / "files" / "stdout").unlink()
    (tmp_path / "files" / "stdout").mkdir()
    with pytest.raises(RuntimeError, match="transport failed for stdout"):
        executor.app_file("dev.btrc.testhost.fixture", "stdout", optional=True, chunked=True)


def test_owned_emulator_diagnostics_wait_and_retry_after_transient_offline(tmp_path, monkeypatch):
    from types import SimpleNamespace

    manager = AvdManager(tmp_path, tmp_path / "state")
    manager.process = SimpleNamespace(pid=12345, poll=lambda: None)
    calls = []
    offline = [True]

    def adb(*args, **kwargs):
        calls.append(args)
        if args == ("wait-for-device",):
            offline[0] = False
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if args == ("shell", "getprop") and offline[0]:
            return subprocess.CompletedProcess(args, 1, b"", b"adb: device offline\n")
        return subprocess.CompletedProcess(args, 0, b"recovered\n", b"")

    monkeypatch.setattr(manager, "adb", adb)
    manager.diagnostics()
    assert ("wait-for-device",) in calls
    assert b"recovered\n" in (manager.state / f"{manager.name}-properties.log").read_bytes()
    assert b"recovered\n" in (manager.state / f"{manager.name}-logcat.log").read_bytes()
