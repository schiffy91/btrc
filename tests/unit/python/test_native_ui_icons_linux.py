"""Library.UI.Icons' freedesktop provider against a synthetic icon theme.

The test writes a theme and its parent into a private XDG data directory and
names the theme in a private GTK settings file, so the lookup runs without
depending on, or reading, the icon themes the machine has installed.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.python.test_dbus_runtime import _build
from tests.unit.python.test_network_runtime import _transpile

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = ROOT / "tests/native/gui/icons/IconThemeLinux.btrc"
PASS = "PASS: the freedesktop theme in use, its nearest size, its parent and the bundled fallback\n"

SQUARE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M2 2h12v12H2z"/></svg>'
FULL = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16"/></svg>'
CROSS = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path d="M6 6l12 12M18 6 6 18" stroke="#000" stroke-width="3" fill="none"/></svg>'
)


def _theme(tmp_path: Path) -> dict[str, str]:
    icons = tmp_path / "data/icons"
    theme = icons / "TestTheme"
    (theme / "16x16/actions").mkdir(parents=True)
    (theme / "scalable/actions").mkdir(parents=True)
    (theme / "index.theme").write_text(
        "[Icon Theme]\nName=TestTheme\nInherits=Parent\nDirectories=16x16/actions,scalable/actions\n\n"
        "[16x16/actions]\nSize=16\nType=Fixed\n\n"
        "[scalable/actions]\nSize=16\nMinSize=8\nMaxSize=512\nType=Scalable\n"
    )
    (theme / "16x16/actions/edit-find-symbolic.svg").write_text(FULL)
    (theme / "scalable/actions/edit-find-symbolic.svg").write_text(SQUARE)
    # A plain icon the symbolic one must win over.
    (theme / "scalable/actions/edit-find.svg").write_text(FULL)
    parent = icons / "Parent"
    (parent / "scalable/actions").mkdir(parents=True)
    (parent / "index.theme").write_text(
        "[Icon Theme]\nName=Parent\nDirectories=scalable/actions\n\n[scalable/actions]\nSize=24\nType=Scalable\nMinSize=8\nMaxSize=512\n"
    )
    (parent / "scalable/actions/window-close.svg").write_text(CROSS)
    settings = tmp_path / "config/gtk-3.0"
    settings.mkdir(parents=True)
    (settings / "settings.ini").write_text("[Settings]\ngtk-icon-theme-name=TestTheme\n")
    (tmp_path / "home").mkdir()
    (tmp_path / "empty").mkdir()
    return {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
        "XDG_DATA_DIRS": str(tmp_path / "empty"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_CURRENT_DESKTOP": "GNOME",
    }


@pytest.mark.parametrize("c_compiler,sanitized", [("gcc", False), ("clang", True)])
def test_linux_icons_follow_the_freedesktop_theme(
    compiler: str,
    c_compiler: str,
    sanitized: bool,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    if sys.platform != "linux":
        pytest.skip("requires Linux: Library.UI.Icons reads freedesktop icon themes on Linux only")
    generated = tmp_path / f"IconThemeLinux-{compiler}.c"
    executable = tmp_path / f"IconThemeLinux-{compiler}"
    plan = _transpile(compiler, PROGRAM, generated, request)
    _build(c_compiler, plan, generated, executable, sanitized=sanitized)
    ran = subprocess.run([str(executable)], env=_theme(tmp_path), capture_output=True, text=True, timeout=120)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == PASS
