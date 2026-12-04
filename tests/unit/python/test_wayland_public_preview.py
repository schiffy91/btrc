"""Mount and click a public Library.GUI application on a real compositor in an empty runtime root."""

import ctypes
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.linux_provider_fixtures import require_linux_reader
from tests.unit.python.test_first_party_wayland_window import (
    ROOT,
    SESSION,
    client,  # noqa: F401
    connected_mouse,
    input_device,  # noqa: F401
    wayland_session_env,
)

SAMPLE = ROOT / "tests/fixtures/gui/Wayland.btrc"
SDK_PACKAGES = {"gtk4", "gtk4-wayland", "gtk4-x11", "wayland-client", "x11", "webkitgtk-6.0"}
RUNTIME_FORBIDDEN = ("libgtk", "libgdk", "libX11", "libwayland", "libfontconfig", "libfreetype", "libpango")


def load_shared_library(name):
    try:
        return ctypes.CDLL(name)
    except OSError:
        pass
    candidates = []
    for var in ("GI_TYPELIB_PATH", "LD_LIBRARY_PATH"):
        for entry in os.environ.get(var, "").split(":"):
            if not entry:
                continue
            path = Path(entry)
            candidates.append(path / name)
            candidates.append(path.parent / name)
    for candidate in candidates:
        if candidate.is_file():
            return ctypes.CDLL(str(candidate))
    raise OSError(f"cannot load {name}")


def can_load_atspi():
    try:
        load_shared_library("libatspi.so.0")
        load_shared_library("libglib-2.0.so.0")
        return True
    except OSError:
        return False


def _is_static_truetype(path: str) -> bool:
    """Return True when `path` is a single-face static TrueType font without fvar/morx/mort/Silf."""
    file = Path(path)
    if not file.is_file():
        return False
    data = file.read_bytes()
    if len(data) < 12:
        return False
    flavor = data[:4]
    if flavor not in (b"\x00\x01\x00\x00", b"true"):
        return False
    tables = int.from_bytes(data[4:6], "big")
    if len(data) < 12 + tables * 16:
        return False
    tags = {data[12 + i * 16 : 16 + i * 16] for i in range(tables)}
    return not tags.intersection({b"fvar", b"morx", b"mort", b"Silf"})


def matched_sans_font(style=""):
    candidates = ("Noto Sans", "DejaVu Sans", "FreeSans", "Liberation Sans", "sans-serif")
    last = ("", [])
    for candidate in candidates:
        query = f"{candidate}:style={style}" if style else candidate
        lines = subprocess.check_output(
            ["fc-match", "-f", "%{file}\n%{family}", query], text=True, timeout=TOOL_TIMEOUT
        ).splitlines()
        font = lines[0] if lines else ""
        family = lines[1].split(",", 1)[0].strip() if len(lines) > 1 and lines[1].strip() else candidate
        last = (query, lines)
        if (candidate == "sans-serif" or family.lower() == candidate.lower()) and _is_static_truetype(font):
            return font, family
    raise AssertionError(f"no static TrueType sans font matched: {last}")


def build_app(frontend, source, tmp_path, request, *, timeout=600):
    require_linux_reader()
    for tool in ("bwrap", "fc-match"):
        if not shutil.which(tool):
            pytest.skip(f"the real GUI/empty-root observer needs {tool}")
    packages = tmp_path / "packages"
    packages.mkdir()
    env = {
        **os.environ,
        "PKG_CONFIG_PATH": "",
        "PKG_CONFIG_PATH_FOR_TARGET": "",
        "PKG_CONFIG_PATH_FOR_BUILD": "",
        "PKG_CONFIG_LIBDIR": str(packages),
    }
    # The devcontainer sets BASH_ENV to .nix-devshell.sh, which Nix's bash
    # pkg-config wrapper would re-source and overwrite PKG_CONFIG_PATH with.
    env.pop("BASH_ENV", None)
    for package in SDK_PACKAGES:
        assert subprocess.run(["pkg-config", "--exists", package], env=env, timeout=TOOL_TIMEOUT).returncode != 0
    executable = tmp_path / "wayland"
    compiler = "python" if frontend == "python" else str(request.getfixturevalue("immutable_btrcc"))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.harness.gui",
            "wayland-preview",
            "--compiler",
            compiler,
            source,
            "-o",
            executable,
        ],
        cwd=ROOT,
        env=env,
        check=True,
        timeout=timeout,
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.harness.native",
            "binary",
            "--target",
            f"linux-{platform.machine()}",
            executable,
        ],
        cwd=ROOT,
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    return executable


@pytest.fixture(scope="module", params=["python", "selfhost"])
def preview_app(request, tmp_path_factory):
    return build_app(request.param, SAMPLE, tmp_path_factory.mktemp("native-wayland-" + request.param), request)


def test_preview(preview_app, input_device, tmp_path):  # noqa: F811
    if not shutil.which("grim"):
        pytest.skip("observing the window pixels requires grim")
    executable = preview_app
    subprocess.run(
        [SESSION, "--wayland", "--", sys.executable, __file__, executable, input_device, tmp_path],
        env=wayland_session_env(),
        check=True,
        timeout=45,
    )


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_preview_directory_picker(frontend, tmp_path, request):
    require_linux_reader()
    if not all(shutil.which(tool) for tool in ("bwrap", "fc-match", "labwc", "dbus-daemon")):
        pytest.skip("requires a private Wayland session and an empty client filesystem")
    if subprocess.run(
        [sys.executable, "-c", "from gi.repository import Gio, GLib"], capture_output=True, timeout=TOOL_TIMEOUT
    ).returncode:
        pytest.skip("the independent desktop portal peer requires Gio")
    source = ROOT / "tests/native/gui/linux/PortalGUI.btrc"
    executable = build_app(frontend, source, tmp_path, request)
    subprocess.run(
        [SESSION, "--wayland", "--", sys.executable, __file__, "--portal", executable, tmp_path],
        env=wayland_session_env(),
        check=True,
        timeout=45,
    )


def test_preview_accessibility(preview_app, tmp_path):
    if not can_load_atspi() or not os.environ.get("BTRC_ATSPI_LIBEXEC") or not shutil.which("gdbus"):
        pytest.skip("requires the desktop's AT-SPI client library, bus launcher, and gdbus")
    subprocess.run(
        [SESSION, "--wayland", "--", sys.executable, "-m", "tests.native.gui.wayland_atspi", preview_app, tmp_path],
        cwd=ROOT,
        env=wayland_session_env(),
        check=True,
        timeout=45,
    )


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize(
    ("fixture", "mode"), [("WaylandAccessibleField", "--field"), ("WaylandAccessibleValues", "--values")]
)
def test_accessible_controls(frontend, fixture, mode, tmp_path, request):
    if not can_load_atspi() or not os.environ.get("BTRC_ATSPI_LIBEXEC") or not shutil.which("gdbus"):
        pytest.skip("requires the desktop's AT-SPI client library, bus launcher, and gdbus")
    executable = build_app(frontend, ROOT / "tests/native/gui/linux" / f"{fixture}.btrc", tmp_path, request)
    subprocess.run(
        [
            SESSION,
            "--wayland",
            "--",
            sys.executable,
            "-m",
            "tests.native.gui.wayland_atspi",
            executable,
            tmp_path,
            mode,
        ],
        cwd=ROOT,
        env=wayland_session_env(),
        check=True,
        timeout=45,
    )


def controls_visible(pixels, width, left, top, background):
    def pixel(x, y):
        at = ((top + y) * width + left + x) * 3
        return pixels[at : at + 3]

    return pixel(26, 70) != background and any(pixel(x, y) != background for x in range(16, 140) for y in range(12, 42))


def test_preview_accessibility_reconnect(preview_app, tmp_path):
    libexec = os.environ.get("BTRC_ATSPI_LIBEXEC")
    if not libexec or not (Path(libexec) / "at-spi2-registryd").is_file():
        pytest.skip("requires the desktop's AT-SPI registry")
    if not all(shutil.which(tool) for tool in ("dbus-daemon", "gdbus", "grim")):
        pytest.skip("requires the D-Bus tools and a compositor screenshot observer")
    subprocess.run(
        [
            SESSION,
            "--wayland",
            "--",
            sys.executable,
            "-m",
            "tests.native.gui.wayland_atspi_reconnect",
            preview_app,
            tmp_path,
            str(Path(libexec) / "at-spi2-registryd"),
        ],
        cwd=ROOT,
        env={**wayland_session_env(), "BTRC_ATSPI_LIBEXEC": ""},
        check=True,
        timeout=90,
    )


def elf_interpreter(executable):
    headers = subprocess.check_output(
        ["readelf", "-lW", executable], text=True, env={**os.environ, "LC_ALL": "C"}, timeout=TOOL_TIMEOUT
    )
    requested = re.search(r"\[Requesting program interpreter: (/[^\]\n]+)\]", headers)
    assert requested, headers
    return requested[1]


def test_empty_root_preserves_requested_interpreter(tmp_path, monkeypatch):
    if platform.system() != "Linux" or not all(shutil.which(tool) for tool in ("cc", "bwrap", "fc-match", "readelf")):
        pytest.skip("requires Linux ELF and empty-root tools")
    alias = tmp_path / "program-interpreter"
    alias.symlink_to(elf_interpreter(sys.executable))
    program = tmp_path / "program"
    subprocess.run(
        ["cc", "-x", "c", "-", f"-Wl,--dynamic-linker={alias}", "-o", program],
        input="int main(void) { return 0; }\n",
        text=True,
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert elf_interpreter(program) == str(alias)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("WAYLAND_DISPLAY", "unused-display")
    (tmp_path / "unused-display").touch()
    subprocess.run(empty_root_command(program, tmp_path), check=True, timeout=TOOL_TIMEOUT)


def empty_root_command(executable, work, options=()):
    executable, work = Path(executable).resolve(), Path(work)
    listing = subprocess.check_output(["ldd", executable], text=True, timeout=TOOL_TIMEOUT)
    assert not any(lib in listing for lib in RUNTIME_FORBIDDEN), listing
    dependencies = re.findall(r"(?:=>\s+|^\s*)(/[^ ]+)\s+\(", listing, re.M)
    assert dependencies and "not found" not in listing
    # The kernel opens PT_INTERP before the program can resolve any shared library.
    interpreter = elf_interpreter(executable)
    if interpreter not in dependencies:
        dependencies.append(interpreter)
    font, family = matched_sans_font()
    config = work / "preview-fonts.conf"
    config.write_text(
        "<fontconfig><dir>/fonts</dir><alias><family>sans-serif</family>"
        f"<prefer><family>{xml_escape(family)}</family></prefer></alias></fontconfig>"
    )
    socket = Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]
    command = [
        "bwrap",
        "--die-with-parent",
        "--clearenv",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--dir",
        "/tmp",
        "--dir",
        "/run",
        "--perms",
        "0700",
        "--dir",
        "/run/gui",
        "--ro-bind",
        socket,
        "/run/gui/display",
        "--setenv",
        "WAYLAND_DISPLAY",
        "display",
        "--setenv",
        "XDG_RUNTIME_DIR",
        "/run/gui",
        "--dir",
        "/fonts",
        "--ro-bind",
        font,
        "/fonts/sans.ttf",
        "--ro-bind",
        config,
        "/fonts.conf",
        "--setenv",
        "FONTCONFIG_FILE",
        "/fonts.conf",
        "--setenv",
        "LD_LIBRARY_PATH",
        "/lib",
        "--ro-bind",
        executable,
        "/app",
    ]
    for dependency in dependencies:
        name = Path(dependency).name
        target = dependency if dependency == interpreter or name.startswith("ld-linux") else f"/lib/{name}"
        command.extend(("--ro-bind", dependency, target))
    return [*command, *options, "--", "/app"]


def run_in_root(executable, probe, work):
    command = empty_root_command(executable, work)
    green = bytes((37, 179, 125))
    with connected_mouse(probe) as send, subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as app:
        try:
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                assert app.poll() is None, f"app exited during startup: {app.returncode}"
                shot = subprocess.check_output(["grim", "-t", "ppm", "-"], timeout=TOOL_TIMEOUT)
                header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", shot)
                assert header
                width = int(header[1])
                pixels = shot[header.end() :]
                origin = pixels.find(green * 240)
                if origin >= 0:
                    top, left = divmod(origin // 3, width)

                    if controls_visible(pixels, width, left, top, green):
                        break
            else:
                raise AssertionError("the mounted panel, label and button did not appear")
            x, y = left + 45, top + 75
            send("m", x, y)
            send("d", x, y)
            send("u", x, y)
            output, _ = app.communicate(timeout=8)
            assert app.returncode == 0 and output.strip() == "Clicked Quit", (app.returncode, output)
        finally:
            if app.poll() is None:
                app.kill()


def run_portal(executable, work):
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    options = ["--dir", os.getcwd(), "--chdir", os.getcwd(), "--setenv", "DBUS_SESSION_BUS_ADDRESS", address]
    if address.startswith("unix:path="):
        socket = address.removeprefix("unix:path=").split(",", 1)[0]
        options.extend(("--ro-bind", socket, socket))
    peer = ROOT / "tests/native/gui/linux/PortalChooserPeer.py"
    subprocess.run(
        [sys.executable, peer, "--drive-gui", *empty_root_command(executable, work, options)],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    unavailable = subprocess.run(
        empty_root_command(executable, work, ["--setenv", "DBUS_SESSION_BUS_ADDRESS", "unix:path=/no-session"]),
        check=True,
        capture_output=True,
        text=True,
        timeout=12,
    )
    assert unavailable.stdout.strip() == "3", unavailable


if __name__ == "__main__":
    if sys.argv[1] == "--portal":
        run_portal(*sys.argv[2:])
    else:
        run_in_root(*sys.argv[1:])
