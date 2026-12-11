"""Drawn accessibility and text input where they cannot run here: compiled for every target, and the UI Automation mapping run on the host.

Windows: Win32Accessibility.c (UI Automation providers and IMM32) and the
shim compile for x64 and arm64 with zig's MinGW target under the strict
flags. Its pure mapping (src/stdlib/UI/Native/Windows/UIAMapping.h: roles,
patterns, states, toggle and range values, runtime ids and the element
store's lookups) runs on the host under the sanitizers, through
tests/native/gui/UIAMappingCheck.c.

Android: AndroidDrawn.c and the shim compile for arm64-v8a and x86_64 with
the NDK (ANDROID_NDK_HOME), and ShimDrawn.java (the AccessibilityNodeProvider
and InputConnection) compiles against android.jar (ANDROID_HOME or
ANDROID_SDK_ROOT) with the build's own javac flags.

Nothing here runs on Windows or Android.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
NATIVE = ROOT / "src/stdlib/UI/Native"
STRICT = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic-errors"]
WINDOWS = {"x64": "x86_64-windows-gnu", "arm64": "aarch64-windows-gnu"}
ANDROID = {"arm64-v8a": "aarch64-linux-android29-clang", "x86_64": "x86_64-linux-android29-clang"}
JAVA_ROOTS = [
    "src/stdlib/UI/Native/Android/Java",
    "src/stdlib/Hardware/Bluetooth/Android",
    "src/stdlib/Hardware/USB/Android",
    "src/stdlib/Hardware/Gamepad/Android",
    "src/stdlib/System/FileSystem/Android",
    "src/stdlib/Media/MIDI/Android",
]


# Nix's compiler wrappers and SDK variables break Apple's sanitizer runtimes.
APPLE_UNSET = ("DEVELOPER_DIR", "SDKROOT", "NIX_CFLAGS_COMPILE", "NIX_LDFLAGS", "MACOSX_DEPLOYMENT_TARGET")


def host_environment():
    if sys.platform != "darwin":
        return dict(os.environ)
    return {key: value for key, value in os.environ.items() if key not in APPLE_UNSET}


def compiled(command, environment=None):
    result = subprocess.run(
        [*map(str, command)], capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT, env=environment
    )
    assert result.returncode == 0, result.stderr
    assert "warning" not in result.stderr.lower(), result.stderr


def test_the_ui_automation_mapping_runs_on_the_host(tmp_path):
    cc = "/usr/bin/clang" if sys.platform == "darwin" else shutil.which("clang") or shutil.which("cc")
    if cc is None or not Path(cc).exists():
        pytest.skip("needs a host C compiler")
    program = tmp_path / "uia"
    sanitizers = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
    compiled(
        [
            cc,
            *STRICT,
            *sanitizers,
            ROOT / "tests/native/gui/UIAMappingCheck.c",
            NATIVE / "Shim/ShimAccessibility.c",
            "-o",
            program,
        ],
        host_environment(),
    )
    environment = {
        **host_environment(),
        "ASAN_OPTIONS": "detect_leaks=0" if sys.platform == "darwin" else "detect_leaks=1",
    }
    result = subprocess.run([program], capture_output=True, text=True, timeout=60, env=environment)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "PASS: UI Automation mapping and the shared element store"


@pytest.mark.parametrize("architecture", sorted(WINDOWS))
def test_windows_drawn_accessibility_and_ime_compile(architecture, tmp_path):
    zig = shutil.which("zig")
    if zig is None:
        pytest.skip("needs zig for the MinGW targets")
    for source in ("Windows/Win32Accessibility.c", "Windows/Win32Shim.c", "Shim/ShimAccessibility.c"):
        compiled(
            [zig, "cc", "-target", WINDOWS[architecture], *STRICT, "-c", NATIVE / source, "-o", tmp_path / "out.o"]
        )


def ndk_clang(name):
    home = os.environ.get("ANDROID_NDK_HOME", "")
    found = sorted(Path(home).glob(f"toolchains/llvm/prebuilt/*/bin/{name}")) if home else []
    if not found:
        pytest.skip("needs the Android NDK (ANDROID_NDK_HOME)")
    return found[0]


@pytest.mark.parametrize("abi", sorted(ANDROID))
def test_android_drawn_accessibility_and_input_connection_compile(abi, tmp_path):
    clang = ndk_clang(ANDROID[abi])
    for source in ("Android/AndroidDrawn.c", "Android/AndroidShim.c", "Shim/ShimAccessibility.c"):
        compiled([clang, *STRICT, "-c", NATIVE / source, "-o", tmp_path / "out.o"])


def test_android_shim_java_compiles_against_the_platform(tmp_path):
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
    platforms = sorted(Path(sdk).glob("platforms/android-*/android.jar")) if sdk else []
    javac = shutil.which("javac")
    if not platforms or javac is None:
        pytest.skip("needs javac and an Android platform (ANDROID_HOME)")
    files = sorted(path for root in JAVA_ROOTS for path in (ROOT / root).rglob("*.java"))
    flags = ["-Xlint:all,-options", "-Werror", "-source", "11", "-target", "11"]
    compiled([javac, *flags, "-cp", platforms[-1], "-d", tmp_path, *files])
    assert (tmp_path / "dev/btrc/shim/ShimDrawn.class").is_file()
