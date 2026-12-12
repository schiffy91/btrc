"""The GUI conformance suite's Windows rows: cross-built on Linux or macOS, run on Windows.

On a host with the dev shell, the build tests compile the suite
(tests/native/gui/conformance) for windows-x86_64 and windows-aarch64
through both compilers, plain and under UBSan, the way the shell rows are
built (test_native_ui_shell_windows.py). With BTRC_WIN32_EVIDENCE_DIR set,
each row's executable, the toolkit module built beside it
(btrc-toolkit-winui.dll), and the suite's web bundle are copied into
gui-conformance-<target> there; WebView2 runs directly against the
system Evergreen runtime without shipping WebView2Loader.dll. On Windows, each
case of each published executable runs as its own process, with real input: the
probe moves the session's pointer and types on its keyboard (SendInput), so the
rows run only in a session made for tests. windows.yml's win32-native job
is one; the local guest is another (tests/targets/windows/vm.py).
"""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.harness.native import BinaryImports, DependencyAudit, NativeBindingPackage
from tests.unit.python import test_native_ui_shell_windows as shell
from tests.unit.python.native_ui_shell_fixtures import transpile

REPO = Path(__file__).resolve().parents[3]
SUITE = REPO / "tests/native/gui/conformance"
CASES = tomllib.loads((SUITE / "cases.toml").read_text(encoding="utf-8"))["case"]
NAMES = [case["name"] for case in CASES]
NEEDS = {case["name"]: case["needs"] for case in CASES if "needs" in case}
# What the Windows provider has of what a case may need: a web view, and no
# FreeType (a font face from a file is FreeType's, which the Windows SDK
# does not carry).
HAS = {"web", "modal", "wheel"}


def suite_name(frontend, target, sanitized):
    return f"gui-conformance-{shell.FRONTENDS[frontend]}-{target}{'-ubsan' if sanitized else ''}.exe"


def published(target):
    evidence = os.environ.get("BTRC_WIN32_EVIDENCE_DIR")
    return Path(evidence) / f"gui-conformance-{target}" if evidence else None


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "ubsan"])
@pytest.mark.parametrize("target", sorted(shell.TARGETS))
@pytest.mark.parametrize("frontend", sorted(shell.FRONTENDS))
def test_windows_conformance_builds(tmp_path, request, monkeypatch, frontend, target, sanitized):
    if sys.platform == "win32":
        pytest.skip("cross-builds on a Linux or macOS host with the dev shell; Windows runs the published executables")
    NativeBindingPackage.require_reader()
    shell.cross_environment(target, monkeypatch)
    generated, plan = tmp_path / "Suite.c", tmp_path / "Suite.json"
    result = transpile(SUITE / "Main.btrc", generated, plan, frontend, request, shell.TARGETS[target][0])
    assert result.returncode == 0, result.stderr
    assert "warning:" not in result.stderr.lower(), result.stderr
    executable = shell.link(
        plan, generated, tmp_path / suite_name(frontend, target, sanitized), [], shell.UBSAN if sanitized else []
    )
    target_label = shell.TARGETS[target][0]
    assert DependencyAudit().binary_problems(executable, target_label) == []
    # The toolkit modules the plan builds beside the executable (winui).
    toolkits = sorted(executable.parent.glob("btrc-toolkit-*.dll"))
    assert [path.name for path in toolkits] == ["btrc-toolkit-winui.dll"]
    for module in toolkits:
        assert DependencyAudit().binary_problems(module, target_label) == []
    imports = {name.lower() for name in BinaryImports.read(executable)}
    assert "advapi32.dll" in imports and "webview2loader.dll" not in imports, sorted(imports)
    binary = executable.read_bytes()
    assert b"webview2loader" not in binary.lower()
    assert re.search(b"w\x00e\x00b\x00v\x00i\x00e\x00w\x002\x00l\x00o\x00a\x00d\x00e\x00r\x00", binary, re.I) is None
    architecture = "x64" if target == "windows-x64" else "arm64"
    assert f"EBWebView\\{architecture}\\EmbeddedBrowserWebView.dll".encode("utf-16le") in binary
    assert b"CreateWebViewEnvironmentWithOptionsInternal" in binary
    directory = published(target)
    if directory is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copy2(executable, directory / executable.name)
    for module in toolkits:
        # Every row of a target publishes a module of the same name: replace
        # it whole, so rows building at once never leave a mixed file.
        staged = directory / f"{module.name}.{os.getpid()}"
        shutil.copy2(module, staged)
        os.replace(staged, directory / module.name)
    stale_loader = directory / "WebView2Loader.dll"
    if stale_loader.exists():
        stale_loader.unlink()
    shutil.copytree(SUITE / "web", directory / "web", dirs_exist_ok=True)


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "ubsan"])
@pytest.mark.parametrize("target", sorted(shell.TARGETS))
@pytest.mark.parametrize("frontend", sorted(shell.FRONTENDS))
@pytest.mark.parametrize("name", [name for name in NAMES if name not in NEEDS or NEEDS[name] in HAS])
def test_windows_conformance_case(name, frontend, target, sanitized):
    if sys.platform != "win32":
        pytest.skip("requires Windows: windows.yml's win32-native job runs the executables the build tests publish")
    directory = published(target)
    if directory is None:
        pytest.skip("BTRC_WIN32_EVIDENCE_DIR names no published Windows conformance executables")
    directory = directory.resolve()
    assert not (directory / "WebView2Loader.dll").exists()
    executable = directory / suite_name(frontend, target, sanitized)
    assert executable.is_file(), sorted(path.name for path in directory.iterdir()) if directory.is_dir() else directory
    environment = {
        **os.environ,
        # The probe sends real input: this session was made for tests.
        "BTRC_UI_PRIVATE_SESSION": "1",
        # A hosted runner cannot be watched: the probe says what it found.
        "BTRC_CONFORMANCE_TRACE": "1",
        "BTRC_CONFORMANCE_WEB": str(directory / "web"),
        "UBSAN_OPTIONS": "halt_on_error=1",
    }
    result = shell.run_shell([str(executable), name], environment, 180)
    report = f"{name} on {target} ({frontend}, {'ubsan' if sanitized else 'plain'})\n{result.stdout}{result.stderr}"
    assert result.returncode == 0 and f"CASE {name} PASS" in result.stdout, report


@pytest.mark.parametrize("target", sorted(shell.TARGETS))
@pytest.mark.parametrize("frontend", sorted(shell.FRONTENDS))
def test_windows_winui_starts_or_says_why(frontend, target):
    """BTRC_UI_TOOLKIT=winui starts WinUI or refuses with the probe's reason;
    with no choice made, a machine without the Windows App Runtime runs on
    win32."""
    if sys.platform != "win32":
        pytest.skip("requires Windows: windows.yml's win32-native job runs the executables the build tests publish")
    directory = published(target)
    if directory is None:
        pytest.skip("BTRC_WIN32_EVIDENCE_DIR names no published Windows conformance executables")
    executable = directory.resolve() / suite_name(frontend, target, False)
    assert (executable.parent / "btrc-toolkit-winui.dll").is_file()
    environment = {key: value for key, value in os.environ.items() if key != "BTRC_UI_TOOLKIT"}
    environment.update({"BTRC_UI_PRIVATE_SESSION": "1", "BTRC_CONFORMANCE_TRACE": "1"})
    automatic = shell.run_shell([str(executable), "toolkit.report"], environment, 180)
    assert automatic.returncode == 0 and "CASE toolkit.report PASS" in automatic.stdout, (
        automatic.stdout + automatic.stderr
    )
    forced = shell.run_shell([str(executable), "toolkit.report"], {**environment, "BTRC_UI_TOOLKIT": "winui"}, 180)
    output = forced.stdout + forced.stderr
    if forced.returncode != 0:
        assert "BTRC_UI_TOOLKIT=winui: winui cannot start here: " in output, output
    else:
        assert "CASE toolkit.report PASS" in output, output


@pytest.mark.parametrize("target", sorted(shell.TARGETS))
@pytest.mark.parametrize("frontend", sorted(shell.FRONTENDS))
def test_windows_shared_frame_builds(tmp_path, request, monkeypatch, frontend, target):
    if sys.platform == "win32":
        pytest.skip("cross-builds on a Linux or macOS host with the dev shell; Windows runs the published executables")
    NativeBindingPackage.require_reader()
    shell.cross_environment(target, monkeypatch)
    source = SUITE.parent / "shared_frame_view"
    generated, plan = tmp_path / "Viewer.c", tmp_path / "Viewer.json"
    result = transpile(source / "Main.btrc", generated, plan, frontend, request, shell.TARGETS[target][0])
    assert result.returncode == 0, result.stderr
    executable = shell.link(plan, generated, tmp_path / f"frame-view-{frontend}.exe", [])
    assert DependencyAudit().binary_problems(executable, shell.TARGETS[target][0]) == []
    sender = tmp_path / "frame-producer.exe"
    subprocess.run(
        [
            "zig",
            "cc",
            "-target",
            f"{shell.TARGETS[target][2]}-windows-gnu",
            "-std=c11",
            "-O1",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source / "ProducerWindows.c"),
            "-ldxguid",
            "-ld3d11",
            "-ldxgi",
            "-lgdi32",
            "-lole32",
            "-o",
            str(sender),
        ],
        check=True,
        timeout=180,
    )
    directory = published(target)
    if directory:
        directory.mkdir(parents=True, exist_ok=True)
        for path in (executable, sender):
            shutil.copy2(path, directory / path.name)


@pytest.mark.parametrize("target", sorted(shell.TARGETS))
@pytest.mark.parametrize("frontend", sorted(shell.FRONTENDS))
def test_windows_shared_frame_case(tmp_path, frontend, target):
    if sys.platform != "win32":
        pytest.skip("requires Windows: windows.yml's win32-native job runs the executables the build tests publish")
    from tests.unit.python.test_gui_shared_frame_view import exercise_viewer

    directory = published(target)
    assert directory, "BTRC_WIN32_EVIDENCE_DIR must contain the cross-built viewer and producer"
    directory = directory.resolve()
    exercise_viewer(
        tmp_path,
        os.environ,
        directory / f"frame-view-{frontend}.exe",
        [directory / "frame-producer.exe"],
        "1",
        "0",
        verify_dxgi=True,
    )
