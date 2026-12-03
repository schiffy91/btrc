"""Open AudioManager routes and run duplex AAudio inside an emulator NativeActivity."""

import json
import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import NativeBindingPackage
from tests.targets.android.app import NativeActivityExecutor
from tests.targets.android.build import AndroidHostBuilder
from tests.targets.android.executor import ExecutionRequest
from tests.unit.python.native_ui_shell_fixtures import transpile
from tests.unit.python.test_native_jni_android import AndroidBuildTools, android_device  # noqa: F401

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tests/native/audio/NativeAudioDeviceConformance.btrc"


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_android_audio(android_device, tmp_path, request, frontend, monkeypatch):  # noqa: F811
    device = android_device
    NativeBindingPackage.require_reader()
    abi = device.property("ro.product.cpu.abi")
    tools = AndroidBuildTools(device.sdk, abi)
    monkeypatch.setenv("BTRC_NATIVE_TARGET", tools.triple)
    monkeypatch.setenv("BTRC_NATIVE_SYSROOT", str(tools.sysroot))
    monkeypatch.setenv("ANDROID_NDK_HOME", str(tools.ndk))
    generated, plan = tmp_path / "audio.c", tmp_path / "audio.json"
    result = transpile(SOURCE, generated, plan, frontend, request, tools.label)
    assert result.returncode == 0, result.stderr
    glue = tools.ndk / "sources/android/native_app_glue"
    objects = []
    for source in (
        ROOT / "tests/targets/android/app/host_main.c",
        glue / "android_native_app_glue.c",
    ):
        obj = tmp_path / (source.stem + ".o")
        subprocess.run(
            [
                tools.readelf.with_name("clang"),
                f"--target={tools.triple}",
                "-fPIC",
                "-std=c11",
                "-isystem",
                glue,
                "-c",
                source,
                "-o",
                obj,
            ],
            check=True,
            timeout=120,
        )
        objects.append(str(obj))
    native = tmp_path / "jniLibs" / abi
    native.mkdir(parents=True)
    library = native / "libbtrcprogram.so"
    NativePlanBuilder().build(
        plan_path=plan,
        generated_c=generated,
        output=library,
        compile_flags=("-fPIC", "-Dmain=btrc_program_main"),
        link_flags=(
            "-shared",
            *objects,
            "-landroid",
            "-llog",
            "-Wl,--no-undefined",
            "-Wl,-z,max-page-size=16384",
        ),
    )
    tools.check_alignment(library)
    package = f"dev.btrc.testhost.audio.{frontend}"
    AndroidHostBuilder(tools.ndk, tmp_path, abi=abi).package_app(native, package)
    (tmp_path / "programs.json").write_text(
        json.dumps({"audio": {"mode": "app", "apk": "host.apk", "package": package}})
    )
    executor = NativeActivityExecutor(device.sdk, device.serial, record_audio=True)
    try:
        executor.prepare(tmp_path, tools.label)
        for arguments in ((), ("duplex",)):
            ran = executor.run(ExecutionRequest("audio", argv=arguments, timeout_s=30))
            if ran.exit_status != 0 or ran.timed_out:
                logs = device.adb("logcat", "-d", "-t", "120", check=False).stdout
                pytest.fail(
                    f"arguments={arguments!r} status={ran.exit_status} timed_out={ran.timed_out}\nstdout={ran.stdout!r}\nstderr={ran.stderr!r}\nlogcat:\n{logs}"
                )
            assert ran.stdout.splitlines()[-1:] == [b"PASS native audio callbacks and drain"]
    finally:
        executor.close()
