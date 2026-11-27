"""The Linux stdlib providers on real SDKs: native Wayland GUI with WebGPU,
first-party PNG and JPEG decoding, and Linux audio duplex sessions. The GUI's portable
contract is held by the conformance suite (test_native_ui_conformance.py);
here are the provider's own boundaries.

Each program compiles through both frontends against the Linux target, links
through the native plan, and runs optimized and under ASan/UBSan. Display and
hardware loopback cases are opt-in. The standard Linux audio sessions use a clocked
Pulse native peer and a kernel ioctl fault fixture without host audio packages."""

import os
import re
import struct
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.harness.c_toolchains import configured_c_compiler
from tests.harness.dependencies import DependencyAudit
from tests.harness.native_bindings import NativeBindingPackage
from tests.harness.process_limits import TOOL_TIMEOUT
from tests.harness.runner_capabilities import linux_display_error
from tests.unit.python.linux_provider_fixtures import (
    ROOT,
    TARGET,
    build_provider_program,
    provider_environment,
    require_linux_reader,
)
from tests.unit.python.pulse_audio_peer import PulseTestServer

# The fault fixture's test controls LinuxAudioFaults.btrc binds from AlsaFaults.h.
ALSA_FAULT_CONTROLS = (
    "unitReset",
    "unitFail",
    "allowSessionCleanup",
    "pendingSessions",
    "unitDisposals",
    "unitStops",
    "unitRenders",
    "unitReads",
    "unitDeviceChannels",
    "unitFixedChannels",
    "unitConfiguredChannels",
    "unitExclusive",
)


def _build_and_run(
    source: Path,
    tmp_path: Path,
    frontend: str,
    sanitized: bool,
    request,
    expected: str,
    timeout: int = 120,
    data_root: Path | None = None,
) -> Path:
    executable = build_provider_program(source, tmp_path, frontend, sanitized, request, data_root=data_root)
    result = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=provider_environment(sanitized),
    )
    assert result.returncode == 0, result.stderr
    assert expected in result.stdout
    return executable


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
def test_linux_image_decoding(tmp_path, request, frontend, sanitized):
    require_linux_reader()
    executable = _build_and_run(
        ROOT / "tests/native/image/linux/LinuxImageDecoding.btrc",
        tmp_path,
        frontend,
        sanitized,
        request,
        "PASS: linux image decoding",
    )
    if not sanitized:
        assert DependencyAudit().binary_problems(executable, TARGET) == []


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
def test_linux_audio_session(tmp_path, request, frontend, sanitized):
    require_linux_reader()
    executable = build_provider_program(
        ROOT / "tests/native/audio/linux/LinuxAudioSession.btrc",
        tmp_path,
        frontend,
        sanitized,
        request,
    )
    assert DependencyAudit().binary_problems(executable, TARGET) == []
    for hosted in (False, True):
        directory = tmp_path / ("jack" if hosted else "pulse")
        directory.mkdir()
        extra = {"BTRC_TEST_AUDIO_JACK": "1"} if hosted else {}
        with PulseTestServer(directory, hosted_jack=hosted) as server:
            result = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                timeout=30,
                env=provider_environment(
                    sanitized,
                    ALSA_CONFIG_PATH=os.devnull,
                    **server.environment,
                    **extra,
                ),
            )
            assert result.returncode == 0, result.stderr
            assert "PASS: linux audio session" in result.stdout
            assert len(server.playback) > 100 and all(len(block) == 1024 for block in server.playback)


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
def test_linux_pulse_faults(tmp_path, request, frontend, sanitized):
    require_linux_reader()
    executable = build_provider_program(
        ROOT / "tests/native/audio/linux/LinuxPulseFaults.btrc",
        tmp_path,
        frontend,
        sanitized,
        request,
    )
    assert DependencyAudit().binary_problems(executable, TARGET) == []
    for fault in (
        "underflow",
        "overflow",
        "disconnect",
        "malformed",
        "split-header",
        "split-body",
    ):
        directory = tmp_path / fault
        directory.mkdir()
        with PulseTestServer(directory, fault) as server:
            environment = provider_environment(
                sanitized,
                ALSA_CONFIG_PATH=os.devnull,
                **server.environment,
                BTRC_TEST_PULSE_FAULT=fault,
            )
            result = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                timeout=30,
                env=environment,
            )
            assert result.returncode == 0, f"{fault}: {result.stdout}{result.stderr}"
            assert "PASS: Pulse stream fault" in result.stdout


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_linux_saved_pcm(tmp_path, request, frontend):
    """The saved device must receive the samples even with an independent default."""
    require_linux_reader()
    work = tmp_path / "configuration"
    work.mkdir()
    capture = work / "selected.raw"
    capture.write_bytes(b"old file contents")
    config = work / "asound.conf"
    # The first-party built-in accesses an ordinary file in the isolated root.
    target = '"/work/selected.raw"'
    config.write_text(
        "defaults.namehint.showall on\n"
        'namehint.pcm.saved "plughw:CARD=SavedRoute,DEV=7|My persisted stereo output"\n'
        "pcm.plughw { @args [ CARD DEV ] @args.CARD { type string } @args.DEV { type integer } "
        "type plug slave.pcm savedfile }\n"
        f'pcm.savedfile {{ type file slave.pcm {{ type null }} file {target} format "raw" }}\n'
        'pcm.!default { type null hint { show on description "Independent default" } }\n'
        'pcm.unlisted { type null hint { show on description "Ineligible bare PCM name" } }\n'
    )
    client = build_provider_program(
        ROOT / "tests/native/audio/linux/LinuxSavedPcm.btrc",
        tmp_path,
        frontend,
        False,
        request,
    )
    assert DependencyAudit().binary_problems(client, TARGET) == []
    environment = provider_environment(
        False,
        ALSA_CONFIG_PATH=str(config),
        PULSE_SERVER="unix:/absent",
        BTRC_AUDIO_TEST_OUTPUT=str(capture),
    )
    listing = subprocess.check_output(["ldd", client], text=True, timeout=TOOL_TIMEOUT)
    dependencies = re.findall(r"(?:=>\s+|^\s*)(/[^ ]+)\s+\(", listing, re.M)
    assert dependencies and "not found" not in listing
    assert all(
        Path(lib).name.startswith(("ld-linux", "libc.so.", "libm.so.", "libpthread.so.")) for lib in dependencies
    ), listing
    command = [
        "bwrap",
        "--die-with-parent",
        "--unshare-all",
        "--clearenv",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--bind",
        str(work),
        "/work",
        "--ro-bind",
        str(client),
        "/app",
        "--setenv",
        "ALSA_CONFIG_PATH",
        "/work/asound.conf",
        "--setenv",
        "PULSE_SERVER",
        "unix:/absent",
        "--setenv",
        "LD_LIBRARY_PATH",
        "/lib",
    ]
    bound = set()
    for dependency in dependencies:
        name = Path(dependency).name
        destination = dependency if name.startswith("ld-linux") else f"/lib/{name}"
        command.extend(["--ro-bind", dependency, destination])
        bound.add(destination)
    headers = subprocess.check_output(["readelf", "-lW", client], text=True, timeout=TOOL_TIMEOUT)
    match = re.search(r"\[Requesting program interpreter:\s*([^]]+)\]", headers)
    if match:
        interpreter = match.group(1).strip()
        if interpreter not in bound:
            command.extend(["--ro-bind", interpreter, interpreter])
    command.extend(["--", "/app"])
    result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: persisted Linux PCM" in result.stdout
    wanted = struct.pack("<ff", 0.25, -0.5) * 256
    with capture.open("rb") as stream:
        assert not stream.read(17).startswith(b"old file contents")
        stream.seek(0)
        assert any(block == wanted for block in iter(lambda: stream.read(len(wanted)), b""))

    document = config.read_text()
    for unsupported in (
        document.replace("type null", "type null unknown 1", 1),
        document.replace('format "raw"', 'format "wav"'),
        document.replace("slave.pcm savedfile", "slave.pcm plughw"),
        document.replace('"/work/selected.raw"', '"/dev/null"'),
        document.replace('"/work/selected.raw"', "{ @func getenv vars [ BTRC_AUDIO_TEST_OUTPUT ] }"),
    ):
        config.write_text(unsupported)
        rejected = subprocess.run([*command, "unavailable"], capture_output=True, text=True, timeout=10)
        assert rejected.returncode == 0, rejected.stderr
        assert "PASS: rejected unsupported PCM" in rejected.stdout


@pytest.mark.parametrize("backend", ["alsa-loopback", "pulse-monitor"])
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_linux_audio_loopback(tmp_path, request, frontend, backend):
    """Round-trip the public API's distinct left/right samples through a real Linux audio service or driver."""
    require_linux_reader()
    if backend == "alsa-loopback":
        if not os.environ.get("BTRC_TEST_AUDIO_HARDWARE") or not list(Path("/dev/snd").glob("pcmC*D*p")):
            pytest.skip("requires BTRC_TEST_AUDIO_HARDWARE=1 and snd-aloop")
        environment = provider_environment(False, ALSA_CONFIG_PATH=os.devnull)
        environment.pop("BTRC_TEST_PULSE_MONITOR", None)
    else:
        if not os.environ.get("BTRC_TEST_PULSE_MONITOR"):
            pytest.skip("requires BTRC_TEST_PULSE_MONITOR=1 with a default sink and its monitor source")
        environment = provider_environment(False, ALSA_CONFIG_PATH=os.devnull)
    executable = build_provider_program(
        ROOT / "tests/native/audio/linux/LinuxAudioLoopback.btrc",
        tmp_path,
        frontend,
        False,
        request,
    )
    assert DependencyAudit().binary_problems(executable, TARGET) == []
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30, env=environment)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: Linux audio loopback" in result.stdout


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_linux_audio_resampling(tmp_path, request, frontend):
    """An independent 48 kHz kernel peer verifies the public 44.1 kHz frame clock in both directions."""
    require_linux_reader()
    if not os.environ.get("BTRC_TEST_AUDIO_HARDWARE"):
        pytest.skip("requires BTRC_TEST_AUDIO_HARDWARE=1 and snd-aloop")
    card = next(
        (
            entry.parent.name[4:]
            for entry in Path("/proc/asound").glob("card[0-9]*/id")
            if entry.read_text().strip() == "Loopback"
        ),
        None,
    )
    if card is None:
        pytest.skip("requires snd-aloop")
    source = ROOT / "tests/native/audio/linux"
    client = build_provider_program(source / "LinuxAudioRate.btrc", tmp_path, frontend, False, request)
    assert DependencyAudit().binary_problems(client, TARGET) == []
    peer = tmp_path / "RatePeer"
    subprocess.run(
        [
            *configured_c_compiler(),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            str(source / "AlsaRatePeer.c"),
            "-o",
            str(peer),
        ],
        check=True,
        timeout=60,
    )
    result = subprocess.run(
        [str(peer), card, str(client)],
        env=provider_environment(False, ALSA_CONFIG_PATH=os.devnull),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: Linux audio sample-rate conversion" in result.stdout


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
def test_linux_audio_faults(tmp_path, request, frontend, sanitized):
    """The ALSA provider over the fault fixture: no hardware, every failure point,
    and the retained indeterminate close that ends the process on destruction."""
    require_linux_reader()
    faults = ROOT / "tests/native/audio/linux/AlsaFaults"
    executable = build_provider_program(
        NativeBindingPackage.write(
            ROOT / "tests/native/audio/linux/LinuxAudioFaults.btrc",
            tmp_path / "package",
            faults.with_suffix(".h"),
            ALSA_FAULT_CONTROLS,
        ),
        tmp_path,
        frontend,
        sanitized,
        request,
        faults=faults,
    )
    assert DependencyAudit().binary_problems(executable, TARGET) == []
    environment = provider_environment(sanitized, ALSA_CONFIG_PATH=os.devnull, PULSE_SERVER=f"unix:{tmp_path}/absent")
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=120, env=environment)
    assert result.returncode == 0, result.stderr
    assert "PASS: linux audio faults" in result.stdout
    terminal = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=120,
        env={**environment, "BTRC_ALSA_FAULT_TERMINAL": "1"},
    )
    assert terminal.returncode != 0
    assert "PASS: indeterminate ALSA close is retained and never retried" in terminal.stderr
    assert "audio session could not close during destruction" in terminal.stderr


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.linux_gui
def test_linux_gui_shutdown_deadline(tmp_path, request, frontend, sanitized):
    """A subtree that never finishes closing fails run() after one deadline instead of hanging quit.
    The stalled view extends the provider's LinuxNodeView, so it compiles against gui_provider_root."""
    require_linux_reader()
    if error := linux_display_error():
        pytest.skip(error)
    _build_and_run(
        ROOT / "tests/native/gui/linux/LinuxGUIShutdown.btrc",
        tmp_path,
        frontend,
        sanitized,
        request,
        "PASS: linux gui shutdown deadline",
        timeout=180,
        data_root=request.getfixturevalue("gui_provider_root"),
    )


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.linux_gui
def test_linux_gui_gpu_view_reparent(tmp_path, request, frontend, sanitized):
    """A GPU view moved to a window with another device never samples its old target there."""
    require_linux_reader()
    if error := linux_display_error():
        pytest.skip(error)
    _build_and_run(
        ROOT / "tests/native/gui/linux/LinuxGUIReparent.btrc",
        tmp_path,
        frontend,
        sanitized,
        request,
        "PASS: linux gui reparent",
        timeout=180,
    )


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize(
    "declaration, body, diagnostic",
    [
        ("import Library.UI.Native.Shim.Shim;", "return 0;", "private to package"),
        ('#include "UI/Native/Shim/Shim.btrc"', "return 0;", "private to package"),
        (
            "import Library.UI.Native.Shim.ShimControls;",
            "return 0;",
            "private to package",
        ),
        ("import Library.UI.Native.Shim.ShimWeb;", "return 0;", "private to package"),
        (
            "import Library.UI.Native.Shim.ShimSurface;",
            "return 0;",
            "private to package",
        ),
        (
            "import Library.UI.Native.Shim.ShimApplication;",
            "return 0;",
            "private to package",
        ),
        (
            "import Library.UI.Native.Shim.ShimWindow;",
            "return 0;",
            "private to package",
        ),
        (
            '#include "UI/Native/Shim/ShimWindow.btrc"',
            "return 0;",
            "private to package",
        ),
        ("import Library.UI.Native.Shim.ShimView;", "return 0;", "private to package"),
        (
            "import Library.UI.Native.Shim.ShimContext;",
            "return 0;",
            "private to package",
        ),
        (
            "import Library.UI.Native.Shim.ShimActionQueue;",
            "return 0;",
            "private to package",
        ),
        (
            "import Library.UI.Native.Shim.GUIProvider;",
            "return 0;",
            "private to package",
        ),
        (
            "import Library.UI.Native.Shim.WebViewProvider;",
            "return 0;",
            "private to package",
        ),
        # A provider type reached by name through Library.GUI: the provider
        # analyzes with the program, so this case needs the header reader.
        (
            "import Library.UI.Native;",
            "var queue = ShimActionQueue(16); return 0;",
            "'ShimActionQueue' is defined in ShimActionQueue.btrc but Program.btrc does not import it",
        ),
    ],
)
def test_linux_gui_keeps_provider_modules_private(tmp_path, request, frontend, declaration, body, diagnostic):
    # Consumers mount and drive views through Library.GUI; the provider's own
    # conformance fixtures reach these modules through gui_provider_root.
    if "private to package" not in diagnostic:
        require_linux_reader()
    source = tmp_path / "Program.btrc"
    source.write_text(f"{declaration}\nint main() {{ {body} }}\n")
    environment = {**os.environ, "BTRC_HOME": str(ROOT / "src")}
    flags = ["--target", TARGET, str(source)]
    command = (
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            *flags,
            "-o",
            str(tmp_path / "Program.c"),
        ]
        if frontend == "python"
        else [str(request.getfixturevalue("immutable_btrcc")), *flags]
    )
    compiled = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=600)
    assert compiled.returncode != 0
    assert diagnostic in compiled.stdout + compiled.stderr


def test_gui_provider_root_exports_the_linux_provider(gui_provider_root):
    """The white-box root re-exports every module of the shim provider but the two facades' own."""
    exported = set(tomllib.loads((gui_provider_root / "stdlib/UI/Native/btrc.toml").read_text())["package"]["exports"])
    modules = {f"Shim.{path.stem}" for path in (ROOT / "src/stdlib/UI/Native/Shim").glob("*.btrc")}
    factories = {"Shim.GUIProvider", "Shim.WebViewProvider"}
    assert modules - factories <= exported
    assert not factories & exported
    public = set(tomllib.loads((ROOT / "src/stdlib/UI/Native/btrc.toml").read_text())["package"]["exports"])
    assert not {name for name in public if name.startswith(("Shim.", "Linux."))}


@pytest.mark.parametrize("target", ["ios-aarch64", "ios-aarch64-simulator"])
def test_gui_selects_a_provider_on_the_last_target_to_get_one(target, tmp_path):
    """A portable GUI program (Library.GUI only) has a provider on every target: on iOS it stops at the row's SDK."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            "--target",
            target,
            str(ROOT / "tests/native/gui/linux/LinuxGUIReparent.btrc"),
            "-o",
            str(tmp_path / "Program.c"),
        ],
        cwd=ROOT,
        env={**os.environ, "BTRC_HOME": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "provider" not in result.stderr.lower()
    assert f"native imports for {target} require BTRC_NATIVE_TARGET" in result.stderr
