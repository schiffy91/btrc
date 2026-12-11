"""Driver key events carry the physical key a real press would.

Apps that forward raw keys (a VM console, an emulator) read `AppScanCode`, so
a key the app driver injects must name a physical key in the platform's own
scan-code namespace. `UI/Native/DriverKeys.h` maps each driver key name to its
USB HID usage and to the evdev, AT set 1 and macOS virtual codes of the same
key. The shim providers put it in the namespace their real events use: XKB on
Wayland, AT set 1 on Win32, HID usages on UIKit and evdev on Android. The
AppKit path is checked live in `test_ui_telemetry_and_driver.py`.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PROBE = REPO / "tests" / "native" / "gui" / "DriverKeyInjection.c"

# Driver key name: (USB HID usage, Linux evdev KEY_*, AT set 1 make code with E0 prefix).
EXPECTED = {
    "a": (0x04, 30, 0x1E),
    "M": (0x10, 50, 0x32),
    "q": (0x14, 16, 0x10),
    "z": (0x1D, 44, 0x2C),
    "text:q": (0x14, 16, 0x10),
    "1": (0x1E, 2, 0x02),
    "5": (0x22, 6, 0x06),
    "0": (0x27, 11, 0x0B),
    "shift": (0xE1, 42, 0x2A),
    "rightshift": (0xE5, 54, 0x36),
    "control": (0xE0, 29, 0x1D),
    "rightctrl": (0xE4, 97, 0xE01D),
    "alt": (0xE2, 56, 0x38),
    "rightalt": (0xE6, 100, 0xE038),
    "command": (0xE3, 125, 0xE05B),
    "rightgui": (0xE7, 126, 0xE05C),
    "f1": (0x3A, 59, 0x3B),
    "f10": (0x43, 68, 0x44),
    "f11": (0x44, 87, 0x57),
    "F12": (0x45, 88, 0x58),
    "left": (0x50, 105, 0xE04B),
    "right": (0x4F, 106, 0xE04D),
    "up": (0x52, 103, 0xE048),
    "arrowdown": (0x51, 108, 0xE050),
    "return": (0x28, 28, 0x1C),
    "escape": (0x29, 1, 0x01),
    "backspace": (0x2A, 14, 0x0E),
    "space": (0x2C, 57, 0x39),
    "delete": (0x4C, 111, 0xE053),
}

# BtrcShimPhysicalKeySet values, and how each derives from the HID, evdev and AT codes.
SETS = {
    "BTRC_SHIM_PHYSICAL_XKB": (1, lambda usage, evdev, at: evdev + 8),
    "BTRC_SHIM_PHYSICAL_AT_SET1": (2, lambda usage, evdev, at: at),
    "BTRC_SHIM_PHYSICAL_USB_KEYBOARD": (3, lambda usage, evdev, at: usage),
    "BTRC_SHIM_PHYSICAL_EVDEV": (4, lambda usage, evdev, at: evdev),
}


def _probe(tmp_path: Path, define: str | None) -> dict[str, tuple[int, int]]:
    binary = tmp_path / f"probe-{define or 'default'}"
    flags = [f"-DBTRC_SHIM_DRIVER_PHYSICAL_SET={define}"] if define else []
    subprocess.run(
        [
            *shlex.split(os.environ.get("CC", "cc")),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            *flags,
            f"-I{REPO / 'src' / 'stdlib'}",
            str(PROBE),
            "-o",
            str(binary),
        ],
        check=True,
        timeout=120,
    )
    names = [*EXPECTED, "no-such-key"]
    out = subprocess.run([str(binary), *names], capture_output=True, text=True, check=True, timeout=30).stdout
    result: dict[str, tuple[int, int]] = {}
    for line in out.splitlines():
        name, physical_set, code = line.split()
        result[name] = (int(physical_set), int(code))
    return result


@pytest.mark.parametrize("set_name", list(SETS))
def test_driver_keys_carry_each_platforms_scan_code(tmp_path: Path, set_name: str) -> None:
    set_value, derive = SETS[set_name]
    seen = _probe(tmp_path, set_name)
    expected = {name: (set_value, derive(*codes)) for name, codes in EXPECTED.items()}
    assert {name: seen[name] for name in EXPECTED} == expected
    assert seen["no-such-key"] == (0, 0)


def test_host_build_picks_its_platforms_namespace(tmp_path: Path) -> None:
    seen = _probe(tmp_path, None)
    if sys.platform == "darwin":
        set_name = "BTRC_SHIM_PHYSICAL_USB_KEYBOARD"
    elif sys.platform.startswith("linux"):
        set_name = "BTRC_SHIM_PHYSICAL_XKB"
    else:
        pytest.skip(f"no shim default checked for {sys.platform}")
    set_value, derive = SETS[set_name]
    assert seen["a"] == (set_value, derive(*EXPECTED["a"]))
