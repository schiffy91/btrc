"""GUI.createTrayItem(): the typed tray item, live on each desktop's status area.

Every fixture runs tests/native/tray/TrayItemScenario.btrc: create, update, read the
menu back from the native objects, choose entries through the item's own native
dispatch (never global input), cancel, replace, 100 create and close cycles, close.
On macOS TrayItemNative.btrc adds an Objective-C witness (TrayItemProbe.m) that
shares no code with the provider.
"""

import os
import platform
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT
from tests.harness.skips import linux_display_error, linux_tray_backend_error
from tests.unit.python.linux_provider_fixtures import (
    build_provider_program,
    provider_environment,
    require_linux_reader,
)
from tests.unit.python.native_import_fixtures import apple_environment

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests/native/tray"
RUN_TIMEOUT = 60

PROBE_MANIFEST = """manifest-version = 1
[package]
name = "trayItemNative"

[[native.bindings]]
module = "TrayItemProbe"
header = "TrayItemProbe.h"
language = "c"
standard = "c11"
os = ["macos"]
symbols = ["btrcTrayItemProbeCount", "btrcTrayItemProbeVisibleCount", "btrcTrayItemProbeMatches"]
read-only-borrows = ["btrcTrayItemProbeMatches.expected"]

[[native.sources]]
path = "TrayItemProbe.m"
language = "objective-c"
standard = "c11"
os = ["macos"]

[[native.frameworks]]
name = "AppKit"
os = ["macos"]
"""


def _macos_project(tmp_path: Path) -> Path:
    """TrayItemNative.btrc as the main module of a package that binds the probe."""
    (tmp_path / "src").mkdir()
    for name in ("TrayItemProbe.h", "TrayItemProbe.m"):
        shutil.copyfile(FIXTURE / name, tmp_path / name)
    shutil.copyfile(
        FIXTURE / "TrayItemScenario.btrc", tmp_path / "src/TrayItemScenario.btrc"
    )
    shutil.copyfile(FIXTURE / "TrayItemNative.btrc", tmp_path / "src/Main.btrc")
    # The module the probe's binding attaches to; its declarations come from the header.
    (tmp_path / "src/TrayItemProbe.btrc").write_text("")
    (tmp_path / "btrc.toml").write_text(PROBE_MANIFEST)
    return tmp_path / "src/Main.btrc"


@pytest.mark.skipif(sys.platform != "darwin", reason="requires real AppKit")
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.macos_gui
def test_tray_item_appkit(tmp_path, request, frontend, sanitized):
    """The NSStatusItem, its NSMenu and their actions, read back by the provider and by the probe."""
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires the explicitly built native header reader")
    environment = apple_environment()
    sdk = subprocess.run(
        ["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.strip()
    architecture = "arm64" if platform.machine() == "arm64" else "x86_64"
    environment.update(
        BTRC_NATIVE_SYSROOT=sdk,
        BTRC_NATIVE_TARGET=f"{architecture}-apple-macosx14.0.0",
        BTRC_HOME=str(ROOT / "src"),
    )
    source = _macos_project(tmp_path)
    generated = tmp_path / "TrayItem.c"
    plan = tmp_path / "TrayItem.json"
    flags = [
        "--target",
        f"macos-{architecture}",
        "--emit-link-plan",
        str(plan),
        str(source),
    ]
    command = (
        [
            sys.executable,
            "-B",
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            *flags,
            "-o",
            str(generated),
        ]
        if frontend == "python"
        else [str(request.getfixturevalue("immutable_btrcc")), *flags]
    )
    compiled = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert compiled.returncode == 0, compiled.stderr
    if frontend == "selfhost":
        generated.write_text(compiled.stdout)

    def run(command, **kwargs):
        if sanitized and "-o" in command:
            command = [
                *command,
                "-fsanitize=address,undefined",
                "-fno-omit-frame-pointer",
            ]
        return subprocess.run(
            command, env=apple_environment(kwargs.pop("env", environment)), **kwargs
        )

    executable = tmp_path / "TrayItem"
    NativePlanBuilder(runner=run).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    result = subprocess.run(
        [str(executable)],
        env={**apple_environment(), "BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: test_tray_item_native\n"


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.linux_gui
def test_tray_item_linux(tmp_path, request, frontend, sanitized):
    """A StatusNotifierItem with its com.canonical.dbusmenu menu on a live watcher, beside a Wayland window loop."""
    require_linux_reader()
    if error := linux_display_error():
        pytest.skip(error)
    if error := linux_tray_backend_error():
        pytest.skip(error)
    executable = build_provider_program(
        FIXTURE / "TrayItemDesktop.btrc", tmp_path, frontend, sanitized, request
    )
    result = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
        env=provider_environment(sanitized),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: test_tray_item_desktop\n"


def test_tray_item_providers_cover_every_operating_system():
    """Each desktop has its own peer; iOS, Android and the browser share the unsupported one."""
    manifest = tomllib.loads((ROOT / "src/stdlib/UI/Native/Tray/btrc.toml").read_text())
    rows = {
        system: row["implementation"]
        for row in manifest["package"]["providers"]
        if row["module"] == "TrayItemPeer"
        for system in row["os"]
    }
    assert rows == {
        "macos": "MacOS.TrayItemPeerProvider",
        "linux": "Linux.TrayItemPeerProvider",
        "windows": "Windows.TrayItemPeerProvider",
        "ios": "Unsupported.TrayItemPeerProvider",
        "android": "Unsupported.TrayItemPeerProvider",
        "web": "Unsupported.TrayItemPeerProvider",
    }


def test_tray_item_unsupported_target(tmp_path):
    """Where there is no status area the capability query is false and creating an item throws.

    iOS stands for the three: this host transpiles it without an SDK, and Android and the
    browser select the same provider row."""
    source = tmp_path / "Unsupported.btrc"
    source.write_text(
        "import Library.UI.Native.Tray.TrayItemPeer;\n\n"
        "class Silent implements ITrayItemPeerEvents {\n"
        "\tpublic void entryChosen(int id) {}\n"
        "}\n\n"
        "int main() {\n"
        "\tif (TrayItemPeers.supported()) { return 1; }\n"
        "\ttry { TrayItemPeers.create(Silent()); }\n"
        '\tcatch (string error) { return error == "Tray items are unavailable on this platform" ? 0 : 2; }\n'
        "\treturn 3;\n"
        "}\n"
    )
    output = tmp_path / "Unsupported.c"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            "--target",
            "ios-aarch64",
            str(source),
            "-o",
            str(output),
        ],
        cwd=ROOT,
        env={**os.environ, "BTRC_HOME": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    generated = output.read_text()
    assert "Tray items are unavailable on this platform" in generated
    assert "NSStatusBar" not in generated and "Shell_NotifyIcon" not in generated
