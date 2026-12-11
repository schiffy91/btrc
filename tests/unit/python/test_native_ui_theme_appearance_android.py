"""Library.UI.Theme's Android appearance monitor, built for both Android ABIs.

Running it needs an Android device or emulator, which these tests do not
start. They prove that the provider is selected and links for each ABI with
the JNI entry points its Java half calls, and that the Java half compiles
with the shim activity that installs it.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanError, TargetToolchain
from tests.harness.runner import TargetEnvironment, TargetRows

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = ROOT / "tests/native/gui/theme/ThemeAppearanceRead.btrc"
COMPILE_TIMEOUT = 600
JNI_ENTRIES = (b"Java_dev_btrc_theme_Appearance_nativeInstall", b"Java_dev_btrc_theme_Appearance_nativeChanged")


def _toolchain(target: str):
    row = TargetRows.row(target)
    try:
        return row, TargetToolchain(row)
    except NativePlanError as error:
        pytest.skip(f"{row.label} is NDK-bound: {error}")


@pytest.mark.parametrize("target", ["android-aarch64", "android-x86_64"])
def test_android_provider_links_for_each_abi(target, compiler, tmp_path, request):
    row, toolchain = _toolchain(target)
    generated, plan = tmp_path / "program.c", tmp_path / "plan.json"
    with TargetEnvironment(row, toolchain, tmp_path / "env").applied():
        environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache"), "BTRC_HOME": str(ROOT / "src")}
        options = ["--strict-imports", "--target", target, "--emit-link-plan", str(plan), "--no-cache"]
        if compiler == "python":
            command = [sys.executable, "-m", "src.compiler.python.main", str(PROGRAM), *options, "-o", str(generated)]
        else:
            command = [str(request.getfixturevalue("immutable_btrcc")), *options, "-o", str(generated), str(PROGRAM)]
        transpiled = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
        )
        assert transpiled.returncode == 0, transpiled.stderr
        assert "UI/Theme/Android/Appearance.c" in plan.read_text()
        assert "UI/Theme/Web/Appearance.c" not in plan.read_text()
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=tmp_path / "program")
    linked = (tmp_path / "program").read_bytes()
    for entry in JNI_ENTRIES:
        assert entry in linked, f"{entry.decode()} is missing from the {target} link"


def test_android_java_half_compiles_with_the_shim_activity(tmp_path):
    sdk = os.environ.get("ANDROID_HOME")
    if not sdk:
        pytest.skip("android-x86_64 is NDK-bound: no toolchain for android-x86_64: ANDROID_HOME is not set")
    from tests.targets.android.gui import (
        BLUETOOTH_JAVA,
        GAMEPAD_JAVA,
        MEDIA_TRASH_JAVA,
        MIDI_JAVA,
        SHIM_JAVA,
        THEME_JAVA,
        USB_HOST_JAVA,
        GUIAppBuilder,
    )

    builder = GUIAppBuilder(sdk)
    sources = [SHIM_JAVA, MEDIA_TRASH_JAVA, MIDI_JAVA, USB_HOST_JAVA, BLUETOOTH_JAVA, GAMEPAD_JAVA, THEME_JAVA]
    dex = builder.dex(sources, tmp_path)
    assert b"Ldev/btrc/theme/Appearance;" in dex.read_bytes()
