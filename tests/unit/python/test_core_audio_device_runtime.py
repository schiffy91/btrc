import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.c_toolchains import HOST_CLANG, HOST_CLANGXX
from tests.unit.python.core_audio_fixtures import audio_provider_data_root, fault_package

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "native" / "audio"
CONFORMANCE = FIXTURE / "CoreAudioDeviceConformance.btrc"
PACKAGE_NAME = "btrc_stdlib_media_audio"
COMPILE_TIMEOUT = 240
RUN_TIMEOUT = 30

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="CoreAudio is available only on macOS")


def _transpile(
    frontend: str,
    generated: Path,
    plan: Path,
    request: pytest.FixtureRequest,
    fixture: Path = CONFORMANCE,
    *,
    home: Path | None = None,
) -> None:
    environment = {
        **os.environ,
        "BTRC_CACHE_DIR": str(generated.parent / f"cache-{frontend}"),
        "BTRC_HOME": str(home or (ROOT / "src")),
    }
    if frontend == "python":
        if home is not None:
            command = [sys.executable, "-m", "tests.harness.gui_provider_root", str(home)]
        else:
            command = [sys.executable, "-m", "src.compiler.python.main"]
        command.extend(
            [
                "--strict-imports",
                "--no-cache",
                "--target",
                "macos-arm64",
                "--emit-link-plan",
                str(plan),
                str(fixture),
                "-o",
                str(generated),
            ]
        )
        completed = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
        )
    else:
        btrcc = request.getfixturevalue("immutable_btrcc")
        command = [
            str(btrcc),
            "--strict-imports",
            "--target",
            "macos-arm64",
            "--emit-link-plan",
            str(plan),
            str(fixture),
        ]
        completed = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
        )
        if completed.returncode == 0:
            generated.write_text(completed.stdout)
    assert completed.returncode == 0 and generated.is_file() and plan.is_file(), completed.stderr


def test_core_audio_provider_on_both_frontends(compiler: str, tmp_path: Path, request: pytest.FixtureRequest) -> None:
    # The Core Audio provider is built with the Apple toolchain's Clang pair.
    clang = HOST_CLANG
    clangxx = HOST_CLANGXX
    if clang is None or clangxx is None:
        pytest.skip("Clang is unavailable")
    generated = tmp_path / f"core-audio-{compiler}.c"
    plan = tmp_path / f"core-audio-{compiler}.link.json"
    _transpile(compiler, generated, plan, request)
    assert "Media/Audio/MacOS/Hardware.h" in generated.read_text()
    assert "CoreAudioNativeDeviceRecord" not in generated.read_text()
    if compiler == "btrc":
        reference_generated = tmp_path / "core-audio-reference.c"
        reference_plan = tmp_path / "core-audio-reference.link.json"
        _transpile("python", reference_generated, reference_plan, request)
        assert plan.read_bytes() == reference_plan.read_bytes()
    payload = json.loads(plan.read_text())
    assert payload["frameworks"] == [
        {"name": "AudioToolbox", "package": PACKAGE_NAME},
        {"name": "CoreAudio", "package": PACKAGE_NAME},
        {"name": "CoreFoundation", "package": PACKAGE_NAME},
    ]
    assert payload["units"] == []
    executable = tmp_path / f"core-audio-{compiler}"
    NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable, cc=clang, cxx=clangxx)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stderr == ""
    assert ran.stdout in {
        "PASS: CoreAudio provider callback and drain barrier\n",
        "SKIP: CoreAudio provider unavailable\n",
        "SKIP: CoreAudio output capability unavailable\n",
        "SKIP: CoreAudio output session unavailable\n",
    }
    if ran.stdout.startswith("SKIP:"):
        pytest.skip(ran.stdout.strip())


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize(
    "fixture_name, adapter, expected",
    [
        (
            "CoreAudioUnitConformance.btrc",
            "UnitFaults",
            "PASS: BTRC CoreAudio unit preserves samples, clocks and retryable ownership",
        ),
        (
            "CoreAudioInventoryConformance.btrc",
            "HardwareFaults",
            "PASS: CoreAudio inventory validates SDK data and publishes stable snapshots",
        ),
        ("CoreAudioResourcesConformance.btrc", "ResourceFaults", "PASS: CoreAudio resource ownership and rollback"),
        (
            "CoreAudioAggregateAllocations.btrc",
            "AggregateAllocationFaults",
            "PASS: CoreAudio aggregate releases every partial allocation",
        ),
        (
            "CoreAudioPendingSession.btrc",
            "HardwareFaults",
            "PASS: CoreAudio provider retains sessions until retryable cleanup succeeds",
        ),
    ],
)
def test_core_audio_inventory_sdk_failures(
    compiler: str,
    sanitized: bool,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    fixture_name: str,
    adapter: str,
    expected: str,
) -> None:
    generated = tmp_path / "Inventory.c"
    plan = tmp_path / "Inventory.link.json"
    _transpile(
        compiler,
        generated,
        plan,
        request,
        fault_package(tmp_path / "package", fixture_name),
        home=audio_provider_data_root(tmp_path / "audio-home"),
    )
    executable = tmp_path / "Inventory"
    environment = {key: value for key, value in os.environ.items() if key not in {"DEVELOPER_DIR", "SDKROOT"}}
    sdk_flags = ["-isysroot", os.environ["BTRC_NATIVE_SYSROOT"], "-target", os.environ["BTRC_NATIVE_TARGET"]]
    command = [
        "/usr/bin/clang",
        "-std=c11",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic-errors",
        *sdk_flags,
        *(["-fsanitize=address,undefined", "-fno-omit-frame-pointer"] if sanitized else []),
        "-include",
        str(FIXTURE / f"{adapter}.h"),
        str(generated),
        str(FIXTURE / f"{adapter}.c"),
        *(
            ["-include", str(FIXTURE / "UnitFaults.h"), str(FIXTURE / "UnitFaults.c")]
            if fixture_name == "CoreAudioPendingSession.btrc"
            else []
        ),
        "-framework",
        "CoreAudio",
        "-framework",
        "CoreFoundation",
        "-framework",
        "AudioToolbox",
        "-o",
        str(executable),
    ]
    # Link only SDK-shaped fault probes; no handwritten production bridge.
    built = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(executable)], env=environment, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == expected + "\n"
    if fixture_name == "CoreAudioUnitConformance.btrc":
        for phase, marker, failure in (
            (
                1,
                "install attempted only after successful initialization",
                "Realtime callback activation failed with indeterminate publication",
            ),
            (
                2,
                "failed stop retains lease and silences late entry without retry",
                "CoreAudio teardown is indeterminate",
            ),
        ):
            terminal = subprocess.run(
                [str(executable), str(phase)], env=environment, capture_output=True, text=True, timeout=RUN_TIMEOUT
            )
            assert terminal.returncode != 0
            assert marker in terminal.stderr and failure in terminal.stderr, terminal.stderr
            assert "Assertion failed" not in terminal.stderr and "ERROR: AddressSanitizer" not in terminal.stderr
    if fixture_name == "CoreAudioPendingSession.btrc":
        # SDK failure can leave the instance alive or already consumed. Neither
        # permits another disposal attempt without a documented lifetime claim.
        for phase in (1, 2, 3):
            terminal = subprocess.run(
                [str(executable), str(phase)], env=environment, capture_output=True, text=True, timeout=RUN_TIMEOUT
            )
            assert terminal.returncode != 0, terminal.stdout
            assert "retains dependencies without retry" in terminal.stderr, terminal.stderr
            assert "Assertion failed" not in terminal.stderr and "ERROR: AddressSanitizer" not in terminal.stderr
            assert (
                "CoreAudio provider destroyed before its sessions closed" in terminal.stderr
                or "audio session could not close during destruction" in terminal.stderr
                or "Native resource AudioComponentInstance: destruction outcome is indeterminate" in terminal.stderr
            ), terminal.stderr
