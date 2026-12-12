"""`btrc-build bundle`, `watch` and `update` (`src/devex/build/`).

Covers:
1. `[bundle]` and `[update]` manifest validation, including unknown keys.
2. A macOS `.app` built from a workspace whose executable loads two non-system
   dylibs (one through `@rpath`): libraries copied into `Contents/Frameworks`,
   install names rewritten, signed ad hoc, `codesign --verify --deep --strict`
   passing, and the bundled executable and helper launching.
3. A Linux AppDir (FHS tree) with the standard interpreter and `$ORIGIN` run
   paths, on Linux hosts, and MSIX layouts cross-built for both Windows
   architectures with zig.
4. `watch`: a rebuild after an edit, one rebuild for a burst of saves, and a
   failed build that prints diagnostics and keeps watching.
5. `update`: a local git repository standing in for btrc, two flakes and a
   `btrc.lock` git pin moved together, and `--check` changing nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TOOL_TIMEOUT, ZIG_CROSS_COMPILE_TIMEOUT
from tests.unit.python.test_btrc_build_cli import _compile_btrc_build, _repo_python_env, _write_text

MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")


@pytest.fixture(scope="module")
def btrc_build(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _compile_btrc_build(tmp_path_factory.mktemp("btrc-build-packaging-bin"))[0]


def _run(binary: Path, args: list[str], cwd: Path, env: dict[str, str] | None = None, timeout: int = 300):
    return subprocess.run(
        [str(binary), *args],
        cwd=cwd,
        env=_repo_python_env(env),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


BASE_MANIFEST = """manifest-version = 1

[package]
name = "packaging_check"

[workspace]
build_dir = "build"

[bin.app]
entry = "App.btrc"

[bin.helper]
entry = "Helper.btrc"
"""


def _minimal_workspace(root: Path, extra: str) -> Path:
    _write_text(root / "btrc.toml", BASE_MANIFEST + extra)
    _write_text(root / "App.btrc", 'int main() {\n\tprint("app ok");\n\treturn 0;\n}\n')
    _write_text(root / "Helper.btrc", 'int main() {\n\tprint("helper ok");\n\treturn 0;\n}\n')
    return root


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ('[bundle]\nbin = "app"\nid = "dev.example.app"\ncolour = "red"\n', "unexpected key 'colour' in [bundle]"),
        (
            '[bundle]\nbin = "app"\nid = "dev.example.app"\n\n[bundle.macos]\nsign = "-"\n',
            "unexpected key 'sign' in [bundle.macos]",
        ),
        (
            '[bundle]\nbin = "app"\nid = "dev.example.app"\n\n[bundle.linux]\nicon = "x.png"\n',
            "unexpected key 'icon' in [bundle.linux]",
        ),
        (
            '[bundle]\nbin = "app"\nid = "dev.example.app"\n\n[bundle.windows]\narch = "x64"\n',
            "unexpected key 'arch' in [bundle.windows]",
        ),
        ('[bundle]\nbin = "app"\n', "required key 'id' is missing"),
        ('[bundle]\nbin = "missing"\nid = "dev.example.app"\n', "[bundle].bin references unknown binary 'missing'"),
        (
            '[bundle]\nbin = "app"\nid = "dev.example.app"\nhelpers = ["nope"]\n',
            "[bundle].helpers references unknown binary 'nope'",
        ),
        ('[bundle]\nbin = "app"\nid = "dev.example.app"\nversion = "1.x"\n', "[bundle].version parts must be numbers"),
        ('[bundle]\nbin = "app"\nid = "dev.exa mple"\n', "[bundle].id may hold only letters"),
        (
            '[bundle]\nbin = "app"\nid = "dev.example.app"\nresources = ["../escape"]\n',
            "must not escape the workspace root",
        ),
        (
            '[bundle]\nbin = "app"\nid = "dev.example.app"\n\n[bundle.macos]\nhelper_entitlements = { helper = "h.plist" }\n',
            "names 'helper', which is not in [bundle].helpers",
        ),
        ('[update]\ninput = "btrc"\nlocks = []\n', "unexpected key 'locks' in [update]"),
        ('[update]\nflakes = ["/abs"]\n', "[update].flakes must be a workspace-relative path"),
    ],
)
def test_bundle_and_update_tables_are_validated(btrc_build, tmp_path, extra, message):
    workspace = _minimal_workspace(tmp_path / "ws", extra)
    result = _run(btrc_build, ["list"], workspace)
    assert result.returncode != 0
    assert message in result.stderr, result.stderr


def test_valid_bundle_table_lists_and_dry_runs(btrc_build, tmp_path):
    workspace = _minimal_workspace(
        tmp_path / "ws",
        '[bundle]\nbin = "app"\nname = "Example"\nid = "dev.example.app"\nversion = "2.1"\nhelpers = ["helper"]\n'
        '\n[bundle.macos]\nsigning_identity = "-"\nhardened_runtime = false\n'
        '\n[bundle.linux]\ncategories = ["Development"]\nappimage = false\n'
        '\n[update]\ninput = "btrc"\nflakes = ["nix/edge"]\n',
    )
    listed = _run(btrc_build, ["list"], workspace)
    assert listed.returncode == 0, listed.stderr
    dry = _run(btrc_build, ["bundle", "--dry-run"], workspace)
    assert dry.returncode == 0, dry.stderr
    assert "[dry-run] bundle Example" in dry.stdout


def _dylib_workspace(root: Path) -> Path:
    """A workspace whose app loads libgreet (absolute install name), which loads
    libinner through @rpath: the shapes a Nix-built dependency closure has."""
    vendor = root / "vendor"
    (vendor / "lib").mkdir(parents=True)
    _write_text(vendor / "include" / "greet.h", "#ifndef GREET_H\n#define GREET_H\nint greetValue(void);\n#endif\n")
    _write_text(vendor / "inner.c", "int innerValue(void) { return 40; }\n")
    _write_text(vendor / "greet.c", "int innerValue(void);\nint greetValue(void) { return innerValue() + 2; }\n")
    lib = vendor / "lib"
    subprocess.run(
        [
            "clang",
            "-dynamiclib",
            str(vendor / "inner.c"),
            "-install_name",
            "@rpath/libinner.dylib",
            "-o",
            str(lib / "libinner.dylib"),
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    subprocess.run(
        [
            "clang",
            "-dynamiclib",
            str(vendor / "greet.c"),
            "-L",
            str(lib),
            "-linner",
            "-Wl,-rpath," + str(lib),
            "-install_name",
            str(lib / "libgreet.1.dylib"),
            "-o",
            str(lib / "libgreet.1.dylib"),
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    (lib / "libgreet.dylib").symlink_to("libgreet.1.dylib")
    _write_text(
        vendor / "pkgconfig" / "greet.pc",
        f"Name: greet\nDescription: test\nVersion: 1\nCflags: -I{vendor / 'include'}\nLibs: -L{lib} -lgreet\n",
    )
    _write_text(
        root / "btrc.toml",
        """manifest-version = 1

[package]
name = "greetApp"

[[native.pkg-config]]
name = "greet"
modules = ["Greet"]
os = ["macos"]

[[native.bindings]]
module = "Greet"
header = "vendor/include/greet.h"
language = "c"
standard = "c11"
symbols = ["greetValue"]
os = ["macos"]

[workspace]
build_dir = "build"

[bin.greet-app]
entry = "Main.btrc"

[bin.greet-helper]
entry = "Helper.btrc"

[bundle]
bin = "greet-app"
name = "Greet App"
id = "dev.btrc.greet-app"
version = "1.4.2"
executable = "GreetApp"
helpers = ["greet-helper"]
resources = ["assets/note.txt", "assets/data"]
substitutions = { GREETING = "hello" }

[bundle.macos]
info_plist = "Info.plist.in"
category = "public.app-category.developer-tools"
""",
    )
    _write_text(root / "Greet.btrc", "class Greet {\n\tclass int value() { return greetValue(); }\n}\n")
    _write_text(
        root / "Main.btrc",
        'import ./Greet.btrc;\n\nint main() {\n\tprint(f"greet {Greet.value()}");\n\treturn Greet.value() == 42 ? 0 : 1;\n}\n',
    )
    _write_text(root / "Helper.btrc", 'int main() {\n\tprint("helper ok");\n\treturn 0;\n}\n')
    _write_text(root / "assets" / "note.txt", "note\n")
    _write_text(root / "assets" / "data" / "nested.txt", "nested\n")
    plist = {
        "CFBundleExecutable": "@BUNDLE_EXECUTABLE@",
        "CFBundleIdentifier": "@BUNDLE_ID@",
        "CFBundleName": "@BUNDLE_NAME@",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "@BUNDLE_VERSION@",
        "GreetingText": "@GREETING@",
    }
    _write_text(root / "Info.plist.in", plistlib.dumps(plist).decode())
    return root


@pytest.mark.skipif(not MAC, reason="macOS bundles are signed with codesign on a macOS host")
def test_macos_bundle_relinks_signs_verifies_and_launches(btrc_build, tmp_path):
    workspace = _dylib_workspace(tmp_path / "ws")
    out = tmp_path / "out"
    env = {"PKG_CONFIG_PATH": str(workspace / "vendor" / "pkgconfig")}
    result = _run(btrc_build, ["bundle", "--out", str(out), "--debug"], workspace, env)
    assert result.returncode == 0, result.stdout + result.stderr
    app = out / "Greet App.app"
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "GreetApp"
    assert info["CFBundleIdentifier"] == "dev.btrc.greet-app"
    assert info["CFBundleShortVersionString"] == "1.4.2"
    assert info["GreetingText"] == "hello"
    assert sorted(path.name for path in (contents / "Frameworks").iterdir()) == ["libgreet.1.dylib", "libinner.dylib"]
    assert (contents / "Resources" / "note.txt").read_text() == "note\n"
    assert (contents / "Resources" / "data" / "nested.txt").read_text() == "nested\n"
    linked = subprocess.run(
        ["otool", "-L", str(contents / "MacOS" / "GreetApp")],
        capture_output=True,
        text=True,
        check=True,
        timeout=TOOL_TIMEOUT,
    ).stdout
    assert "@executable_path/../Frameworks/libgreet.1.dylib" in linked
    assert str(workspace) not in linked
    for library in (contents / "Frameworks").iterdir():
        commands = subprocess.run(
            ["otool", "-l", str(library)], capture_output=True, text=True, check=True, timeout=TOOL_TIMEOUT
        ).stdout
        assert str(workspace) not in commands
    verify = subprocess.run(
        ["codesign", "--verify", "--deep", "--strict", str(app)], capture_output=True, text=True, timeout=TOOL_TIMEOUT
    )
    assert verify.returncode == 0, verify.stderr
    details = subprocess.run(["codesign", "-dvv", str(app)], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
    assert "Signature=adhoc" in details.stderr and "runtime" in details.stderr
    # Ad hoc signatures have no Team ID: without this, library validation refuses Frameworks.
    entitlements = subprocess.run(
        ["codesign", "-d", "--entitlements", "-", "--xml", str(app)],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )
    assert "com.apple.security.cs.disable-library-validation" in entitlements.stdout
    # The vendored libraries move away: only the bundle's copies can satisfy the loads.
    shutil.move(str(workspace / "vendor"), str(tmp_path / "vendor-moved"))
    env = {**os.environ, "BTRC_GUI_BACKGROUND": "1"}
    launched = subprocess.run(
        [str(contents / "MacOS" / "GreetApp")], capture_output=True, text=True, timeout=30, env=env
    )
    assert launched.returncode == 0, launched.stderr
    assert launched.stdout.strip() == "greet 42"
    helper_details = subprocess.run(
        ["codesign", "-dvv", str(contents / "MacOS" / "greet-helper")],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )
    assert "Identifier=dev.btrc.greet-app.greet-helper" in helper_details.stderr
    helper = subprocess.run(
        [str(contents / "MacOS" / "greet-helper")], capture_output=True, text=True, timeout=30, env=env
    )
    assert helper.stdout.strip() == "helper ok"


@pytest.mark.skipif(not MAC, reason="macOS bundles are signed with codesign on a macOS host")
def test_macos_bundle_rejects_a_plist_that_disagrees_with_the_manifest(btrc_build, tmp_path):
    workspace = _minimal_workspace(
        tmp_path / "ws",
        '[bundle]\nbin = "app"\nid = "dev.example.app"\n\n[bundle.macos]\ninfo_plist = "Info.plist"\n',
    )
    _write_text(
        workspace / "Info.plist",
        plistlib.dumps(
            {"CFBundleExecutable": "app", "CFBundleIdentifier": "dev.other.app", "CFBundlePackageType": "APPL"}
        ).decode(),
    )
    result = _run(btrc_build, ["bundle", "--out", str(tmp_path / "out"), "--debug"], workspace)
    assert result.returncode != 0
    assert "CFBundleIdentifier is 'dev.other.app' but [bundle].id is 'dev.example.app'" in result.stderr
    assert not (tmp_path / "out" / "app.app").exists()
    _write_text(
        workspace / "Info.plist", "<plist><dict><key>CFBundleExecutable</key><string>@UNSET@</string></dict></plist>"
    )
    result = _run(btrc_build, ["bundle", "--out", str(tmp_path / "out"), "--no-build"], workspace)
    assert "placeholder '@UNSET@' has no value" in result.stderr


def _shared_library_workspace(root: Path) -> Path:
    """A Linux workspace whose app loads libgreet.so.1 (found through its build
    run path), which loads libinner.so: a Nix-style dependency closure."""
    vendor = root / "vendor"
    lib = vendor / "lib"
    lib.mkdir(parents=True)
    _write_text(vendor / "include" / "greet.h", "#ifndef GREET_H\n#define GREET_H\nint greetValue(void);\n#endif\n")
    _write_text(vendor / "inner.c", "int innerValue(void) { return 40; }\n")
    _write_text(vendor / "greet.c", "int innerValue(void);\nint greetValue(void) { return innerValue() + 2; }\n")
    compiler = os.environ.get("CC", "cc")
    subprocess.run(
        [
            compiler,
            "-shared",
            "-fPIC",
            str(vendor / "inner.c"),
            "-Wl,-soname,libinner.so",
            "-o",
            str(lib / "libinner.so"),
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    subprocess.run(
        [
            compiler,
            "-shared",
            "-fPIC",
            str(vendor / "greet.c"),
            "-L",
            str(lib),
            "-linner",
            f"-Wl,-rpath,{lib}",
            "-Wl,-soname,libgreet.so.1",
            "-o",
            str(lib / "libgreet.so.1"),
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    (lib / "libgreet.so").symlink_to("libgreet.so.1")
    _write_text(
        vendor / "pkgconfig" / "greet.pc",
        f"Name: greet\nDescription: test\nVersion: 1\nCflags: -I{vendor / 'include'}\nLibs: -L{lib} -Wl,-rpath,{lib} -lgreet\n",
    )
    _write_text(
        root / "btrc.toml",
        """manifest-version = 1

[package]
name = "greetApp"

[[native.pkg-config]]
name = "greet"
modules = ["Greet"]
os = ["linux"]

[[native.bindings]]
module = "Greet"
header = "vendor/include/greet.h"
language = "c"
standard = "c11"
symbols = ["greetValue"]
os = ["linux"]

[workspace]
build_dir = "build"

[bin.greet-app]
entry = "Main.btrc"

[bin.greet-helper]
entry = "Helper.btrc"

[bundle]
bin = "greet-app"
name = "Greet App"
id = "dev.btrc.greet-app"
version = "1.4.2"
summary = "Greets through two libraries"
icon = "icon.png"
helpers = ["greet-helper"]
resources = ["note.txt"]

[bundle.linux]
categories = ["Development"]
""",
    )
    _write_text(root / "Greet.btrc", "class Greet {\n\tclass int value() { return greetValue(); }\n}\n")
    _write_text(
        root / "Main.btrc",
        'import ./Greet.btrc;\n\nint main() {\n\tprint(f"greet {Greet.value()}");\n\treturn Greet.value() == 42 ? 0 : 1;\n}\n',
    )
    _write_text(root / "Helper.btrc", 'int main() {\n\tprint("helper ok");\n\treturn 0;\n}\n')
    _write_text(root / "note.txt", "note\n")
    # A 48x48 PNG header is all the icon placement reads.
    (root / "icon.png").write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (48).to_bytes(4, "big") * 2 + b"\x08\x06\x00\x00\x00"
    )
    return root


@pytest.mark.skipif(not LINUX, reason="Linux bundles read libraries with ldd on a Linux host")
def test_linux_appdir_bundles_libraries_in_an_fhs_tree(btrc_build, tmp_path):
    workspace = _shared_library_workspace(tmp_path / "ws")
    env = {"PKG_CONFIG_PATH": str(workspace / "vendor" / "pkgconfig")}
    result = _run(btrc_build, ["bundle", "--out", str(tmp_path / "out"), "--no-appimage", "--debug"], workspace, env)
    assert result.returncode == 0, result.stdout + result.stderr
    appdir = tmp_path / "out" / "Greet App.AppDir"
    usr = appdir / "usr"
    assert sorted(path.name for path in (usr / "bin").iterdir()) == ["greet-app", "greet-helper"]
    assert sorted(path.name for path in (usr / "lib").iterdir()) == ["libgreet.so.1", "libinner.so"]
    assert (usr / "share" / "greet-app" / "note.txt").read_text() == "note\n"
    desktop = (usr / "share" / "applications" / "dev.btrc.greet-app.desktop").read_text()
    assert "Exec=greet-app" in desktop and "Categories=Development;" in desktop
    assert "Comment=Greets through two libraries" in desktop and "Icon=dev.btrc.greet-app" in desktop
    assert (appdir / "dev.btrc.greet-app.desktop").read_text() == desktop
    assert (usr / "share" / "icons" / "hicolor" / "48x48" / "apps" / "dev.btrc.greet-app.png").is_file()
    assert os.readlink(appdir / ".DirIcon") == "dev.btrc.greet-app.png"
    assert os.access(appdir / "AppRun", os.X_OK)

    def patchelf(*args: str) -> str:
        return subprocess.run(
            ["patchelf", *args], capture_output=True, text=True, check=True, timeout=TOOL_TIMEOUT
        ).stdout.strip()

    for program in (usr / "bin").iterdir():
        assert patchelf("--print-interpreter", str(program)) in {
            "/lib64/ld-linux-x86-64.so.2",
            "/lib/ld-linux-aarch64.so.1",
        }
        assert patchelf("--print-rpath", str(program)) == "$ORIGIN/../lib"
    for library in (usr / "lib").iterdir():
        assert patchelf("--print-rpath", str(library)) == "$ORIGIN"
        assert str(workspace) not in library.read_bytes().decode("latin-1")

    # The vendored libraries move away, so only the AppDir's copies can satisfy
    # the loads. The build's own loader runs the program: a NixOS host has no
    # FHS loader at the standard path unless nix-ld provides one.
    loader = patchelf("--print-interpreter", str(workspace / "build" / "bin" / "greet-app"))
    shutil.move(str(workspace / "vendor"), str(tmp_path / "vendor-moved"))
    env = {key: value for key, value in os.environ.items() if key != "LD_LIBRARY_PATH"}
    launched = subprocess.run(
        [loader, str(usr / "bin" / "greet-app")], capture_output=True, text=True, timeout=30, env=env
    )
    assert launched.returncode == 0, launched.stderr
    assert launched.stdout.strip() == "greet 42"


@pytest.mark.skipif(shutil.which("zig") is None or os.name == "nt", reason="cross-builds Windows executables with zig")
def test_windows_msix_layout_from_a_cross_build(btrc_build, tmp_path):
    workspace = _minimal_workspace(
        tmp_path / "ws",
        '[bundle]\nbin = "app"\nname = "Win Check"\nid = "dev.example.win-check"\nversion = "1.2.3"\n'
        'summary = "A <check> & more"\nexecutable = "WinCheck"\nicon = "icon.png"\nhelpers = ["helper"]\n'
        'resources = ["note.txt"]\n\n[bundle.windows]\npublisher = "CN=Example"\n',
    )
    (workspace / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
    _write_text(workspace / "note.txt", "note\n")
    for target, machine, arch in (("windows-x86_64", b"\x64\x86", "x64"), ("windows-arm64", b"\x64\xaa", "arm64")):
        out = tmp_path / target
        result = _run(btrc_build, ["bundle", "--target", target, "--out", str(out), "--debug"], workspace)
        assert result.returncode == 0, result.stdout + result.stderr
        layout = out / "Win Check.msix-layout"
        assert sorted(str(path.relative_to(layout)) for path in layout.rglob("*") if path.is_file()) == [
            "AppxManifest.xml",
            "Assets/icon.png",
            "WinCheck.exe",
            "helper.exe",
            "note.txt",
        ]
        program = (layout / "WinCheck.exe").read_bytes()
        offset = int.from_bytes(program[0x3C:0x40], "little")
        assert program[:2] == b"MZ" and program[offset : offset + 4] == b"PE\x00\x00"
        assert program[offset + 4 : offset + 6] == machine
        manifest = (layout / "AppxManifest.xml").read_text()
        assert 'Name="dev.example.win-check" Publisher="CN=Example" Version="1.2.3.0"' in manifest
        assert f'ProcessorArchitecture="{arch}"' in manifest
        assert 'Executable="WinCheck.exe" EntryPoint="Windows.FullTrustApplication"' in manifest
        assert 'Description="A &lt;check&gt; &amp; more"' in manifest

    # A non-system DLL import must sit beside the executable, and is then copied.
    source = tmp_path / "dll"
    _write_text(source / "foo.c", "__declspec(dllexport) int foo(void) { return 7; }\n")
    _write_text(
        source / "main.c", "__declspec(dllimport) int foo(void);\nint main(void) { return foo() == 7 ? 0 : 1; }\n"
    )
    zig = ["zig", "cc", "-target", "x86_64-windows-gnu"]
    subprocess.run(
        [*zig, "-shared", "foo.c", "-o", "foo.dll"],
        cwd=source,
        check=True,
        capture_output=True,
        timeout=ZIG_CROSS_COMPILE_TIMEOUT,
    )
    bin_dir = workspace / "build" / "bin"
    subprocess.run(
        [*zig, "main.c", "foo.dll", "-o", str(bin_dir / "app.exe")],
        cwd=source,
        check=True,
        capture_output=True,
        timeout=ZIG_CROSS_COMPILE_TIMEOUT,
    )
    out = tmp_path / "with-dll"
    missing = _run(btrc_build, ["bundle", "--target", "windows-x86_64", "--no-build", "--out", str(out)], workspace)
    assert missing.returncode != 0
    assert "'WinCheck.exe' imports 'foo.dll', which is not a system DLL" in missing.stderr
    shutil.copy(source / "foo.dll", bin_dir / "foo.dll")
    copied = _run(btrc_build, ["bundle", "--target", "windows-x86_64", "--no-build", "--out", str(out)], workspace)
    assert copied.returncode == 0, copied.stderr
    assert (out / "Win Check.msix-layout" / "foo.dll").read_bytes() == (source / "foo.dll").read_bytes()


def _watch_workspace(root: Path) -> Path:
    workspace = _minimal_workspace(root, "")
    _write_text(workspace / "Value.btrc", "class Value {\n\tclass int get() { return 1; }\n}\n")
    _write_text(
        workspace / "App.btrc",
        'import ./Value.btrc;\n\nint main() {\n\tprint(f"value {Value.get()}");\n\treturn 0;\n}\n',
    )
    return workspace


class WatchProcess:
    def __init__(self, binary: Path, workspace: Path, args: list[str]) -> None:
        self.lines: list[str] = []
        self.process = subprocess.Popen(
            [str(binary), "watch", *args],
            cwd=workspace,
            env=_repo_python_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        # A reader thread, so a watch that goes quiet fails wait_for at its
        # deadline instead of blocking the test in readline forever.
        self.pending: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            self.pending.put(line)
        self.pending.put(None)

    def wait_for(self, text: str, timeout: float = 240) -> str:
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                line = self.pending.get(timeout=remaining)
            except queue.Empty:
                break
            if line is None:
                break
            self.lines.append(line)
            if text in line:
                return line
        raise AssertionError(f"watch never printed {text!r}:\n{''.join(self.lines)}")

    def finish(self) -> int:
        try:
            return self.process.wait(timeout=240)
        finally:
            if self.process.poll() is None:
                self.process.kill()


@pytest.mark.skipif(not (MAC or LINUX), reason="watch needs a file watcher")
def test_watch_rebuilds_debounces_and_survives_a_failed_build(btrc_build, tmp_path):
    workspace = _watch_workspace(tmp_path / "ws")
    binary = workspace / "build" / "bin" / "app"
    # A wide debounce window keeps a loaded host's split event deliveries in one rebuild.
    watch = WatchProcess(btrc_build, workspace, ["app", "--max-rebuilds", "3", "--debounce", "750"])
    try:
        watch.wait_for("Initial build in")
        watch.wait_for("Watching")
        assert (
            subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT).stdout.strip()
            == "value 1"
        )

        # A burst of saves becomes one rebuild.
        for value in (2, 3, 4, 5):
            (workspace / "Value.btrc").write_text(f"class Value {{\n\tclass int get() {{ return {value}; }}\n}}\n")
            time.sleep(0.01)
        watch.wait_for("Rebuilt in")
        assert (
            subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT).stdout.strip()
            == "value 5"
        )

        # A failed build prints its diagnostics and the session keeps watching.
        (workspace / "Value.btrc").write_text("class Value {\n\tclass int get() { return ; }\n")
        watch.wait_for("failed after")
        (workspace / "Value.btrc").write_text("class Value {\n\tclass int get() { return 6; }\n}\n")
        watch.wait_for("Rebuilt in")
        assert watch.finish() == 0
    finally:
        if watch.process.poll() is None:
            watch.process.kill()
    output = "".join(watch.lines)
    assert output.count("Changed ") == 3
    assert "Value.btrc" in output
    assert (
        subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT).stdout.strip() == "value 6"
    )


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env, timeout=TOOL_TIMEOUT
    ).stdout.strip()


def _flake(directory: Path, url: str) -> None:
    flake = f'{{\n  inputs.btrc = {{ url = "{url}"; flake = false; }};\n  outputs = {{ self, btrc }}: {{ }};\n}}\n'
    _write_text(directory / "flake.nix", flake)
    subprocess.run(
        ["nix", "--extra-experimental-features", "nix-command flakes", "flake", "lock"],
        cwd=directory,
        check=True,
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )


@pytest.mark.skipif(shutil.which("nix") is None or shutil.which("git") is None, reason="update needs nix and git")
def test_update_moves_flakes_and_lock_pins_together(btrc_build, tmp_path):
    upstream = tmp_path / "btrc-upstream"
    upstream.mkdir()
    _git(upstream, "init", "-q", "-b", "main")
    _write_text(upstream / "README", "one\n")
    _git(upstream, "add", "README")
    _git(upstream, "commit", "-q", "-m", "one")
    first = _git(upstream, "rev-parse", "HEAD")
    url = f"git+file://{upstream}?ref=main"

    workspaces = []
    for name in ("alpha", "beta"):
        workspace = _minimal_workspace(tmp_path / name, '[update]\nflakes = ["nix/edge"]\n' if name == "alpha" else "")
        _flake(workspace, url)
        if name == "alpha":
            _flake(workspace / "nix" / "edge", url)
        lock = {
            "manifest-hash": "0" * 64,
            "packages": [
                {"dependencies": {}, "manifest-hash": "1" * 64, "name": name, "source": {"path": "."}},
                {
                    "dependencies": {},
                    "manifest-hash": "2" * 64,
                    "name": "fromBtrc",
                    "source": {"commit": first, "git": str(upstream), "rev": "main"},
                },
                {
                    "dependencies": {},
                    "manifest-hash": "3" * 64,
                    "name": "pinnedTag",
                    "source": {"commit": first, "git": f"file://{upstream}.git", "rev": "v1"},
                },
            ],
            "root": name,
            "schema": 3,
        }
        (workspace / "btrc.lock").write_text(json.dumps(lock, sort_keys=True, separators=(",", ":")))
        workspaces.append(workspace)

    up_to_date = _run(btrc_build, ["update", "--check", "-w", str(workspaces[0]), "-w", str(workspaces[1])], tmp_path)
    assert up_to_date.returncode == 0, up_to_date.stdout + up_to_date.stderr

    _write_text(upstream / "README", "two\n")
    _git(upstream, "commit", "-q", "-am", "two")
    second = _git(upstream, "rev-parse", "HEAD")
    before = {path: path.read_bytes() for workspace in workspaces for path in workspace.rglob("*.lock")}

    check = _run(btrc_build, ["update", "--check", "-w", str(workspaces[0]), "-w", str(workspaces[1])], tmp_path)
    assert check.returncode == 1, check.stdout + check.stderr
    assert f"would move from {first[:7]} to {second[:7]}" in check.stdout
    assert {path: path.read_bytes() for path in before} == before

    moved = _run(btrc_build, ["update", "-w", str(workspaces[0]), "-w", str(workspaces[1])], tmp_path)
    assert moved.returncode == 0, moved.stdout + moved.stderr
    for lock in (
        workspaces[0] / "flake.lock",
        workspaces[0] / "nix" / "edge" / "flake.lock",
        workspaces[1] / "flake.lock",
    ):
        nodes = json.loads(lock.read_text())["nodes"]
        assert nodes["btrc"]["locked"]["rev"] == second
    for workspace in workspaces:
        text = (workspace / "btrc.lock").read_text()
        packages = {package["name"]: package["source"] for package in json.loads(text)["packages"]}
        assert packages["fromBtrc"]["commit"] == second
        assert packages["pinnedTag"]["commit"] == first
        assert "\n" not in text and ": " not in text
        # The graph hash covers the canonical packages array, as the compilers compute it.
        document = json.loads(text)
        canonical = json.dumps(document["packages"], sort_keys=True, separators=(",", ":"))
        assert document["manifest-hash"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert "package pinnedTag is pinned to 'v1' by its manifest" in moved.stdout

    settled = _run(btrc_build, ["update", "--check", "-w", str(workspaces[0]), "-w", str(workspaces[1])], tmp_path)
    assert settled.returncode == 0, settled.stdout + settled.stderr
