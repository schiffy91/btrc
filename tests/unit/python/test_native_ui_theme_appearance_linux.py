"""Library.UI.Theme's Linux appearance monitor against a synthetic desktop portal.

The probe serves org.freedesktop.portal.Settings itself on a private
dbus-daemon, changes its values and emits SettingChanged, so the monitor's
readings, signal path and Read fallback run without a desktop session and
without touching the user's settings.
"""

import subprocess
from pathlib import Path

import pytest

from tests.unit.python.test_dbus_runtime import (
    _build,
    _environment,
    _require_host,
    private_bus,
)
from tests.unit.python.test_network_runtime import _transpile

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/theme/ThemeAppearanceLinux.btrc"
PASS = "PASS: org.freedesktop.portal.Settings readings, SettingChanged, the Read fallback and the system theme\n"


@pytest.mark.parametrize("c_compiler,sanitized", [("gcc", False), ("clang", True)])
def test_linux_appearance_monitor_follows_the_portal(
    compiler: str,
    c_compiler: str,
    sanitized: bool,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    _require_host()
    generated = tmp_path / f"ThemeAppearanceLinux-{compiler}.c"
    executable = tmp_path / f"ThemeAppearanceLinux-{compiler}"
    plan = _transpile(compiler, PROBE, generated, request)
    _build(c_compiler, plan, generated, executable, sanitized=sanitized)
    with private_bus() as address:
        ran = subprocess.run(
            [str(executable)],
            env=_environment(address),
            capture_output=True,
            text=True,
            timeout=120,
        )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == PASS
