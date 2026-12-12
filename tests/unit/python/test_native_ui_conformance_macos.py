"""The GUI conformance suite's macOS rows (tests/native/gui/conformance).

The same portable program and cases as test_native_ui_conformance.py, built for
the AppKit provider with its own probe (probes/macos/AppKitProbe.m) through
each compiler, plain and sanitized. Every case runs in its own process on the
session's display.
"""

import platform
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import NativeBindingPackage
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_ui_shell_fixtures import transpile
from tests.unit.python.test_native_ui_conformance import NAMES, NEEDS, SUITE

MACOS_ONLY = "requires macOS: the GUI conformance suite's macOS rows"
# What the AppKit provider has beyond the frozen contract (cases.toml `needs`).
HAS: set[str] = {"web", "freetype", "modal", "wheel", "draw"}
# The font face case reads a font file; these ship with every macOS release.
FONTS = (Path("/System/Library/Fonts/Supplemental/Arial.ttf"), Path("/System/Library/Fonts/Helvetica.ttc"))
SANITIZERS = ("-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer")


class MacOSConformancePrograms:
    """One build per compiler and sanitizer mode, kept for the module."""

    def __init__(self, directories):
        self.directories = directories
        self.built = {}

    def program(self, request, frontend, sanitized):
        key = (frontend, sanitized)
        if key not in self.built:
            mode = "sanitized" if sanitized else "plain"
            self.built[key] = self.build(self.directories.mktemp(f"conformance-macos-{frontend}-{mode}"), request, *key)
        return self.built[key]

    def build(self, directory, request, frontend, sanitized):
        generated, plan = directory / "Program.c", directory / "Program.json"
        architecture = "aarch64" if platform.machine() == "arm64" else "x86_64"
        result = transpile(SUITE / "Main.btrc", generated, plan, frontend, request, f"macos-{architecture}")
        assert result.returncode == 0, result.stderr
        assert "warning:" not in result.stderr.lower(), result.stderr
        flags = list(SANITIZERS) if sanitized else []
        environment = apple_environment()

        def run(command, **kwargs):
            command = list(command)
            if "-c" in command:
                command[1:1] = flags
            elif "-o" in command:
                command.extend(flags)
            return subprocess.run(command, env=environment, **kwargs)

        executable = directory / "Program"
        NativePlanBuilder(runner=run).build(
            plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
        )
        return executable

    def run(self, request, frontend, sanitized, argument, traced=False):
        if sys.platform != "darwin":
            pytest.skip(MACOS_ONLY)
        NativeBindingPackage.require_reader()
        font = next((str(path) for path in FONTS if path.is_file()), "")
        program = self.program(request, frontend, sanitized)
        environment = {
            **apple_environment(),
            "ASAN_OPTIONS": "detect_leaks=0",
            "UBSAN_OPTIONS": "halt_on_error=1",
            "BTRC_CONFORMANCE_FONT": font,
            "BTRC_CONFORMANCE_WEB": str(SUITE / "web"),
            **({"BTRC_CONFORMANCE_TRACE": "1"} if traced else {}),
        }
        # The app driver registers local scroll monitors before the view subscribes.
        # A short private directory keeps its socket within Darwin's sun_path.
        socket_dir = tempfile.TemporaryDirectory(prefix="btrc-wheel-", dir="/tmp") if argument == "view.wheel" else None
        with socket_dir or nullcontext() as directory:
            if directory:
                environment["BTRC_DRIVER_SOCK"] = str(Path(directory) / "driver.sock")
            return subprocess.run(
                [str(program), argument], capture_output=True, text=True, timeout=120, env=environment
            )

    def explain(self, request, frontend, sanitized, argument):
        """A failed case once more, with the probe saying how long its turns took and what size its windows were."""
        try:
            again = self.run(request, frontend, sanitized, argument, traced=True)
        except subprocess.TimeoutExpired as expired:
            return f"\ntraced again: no end within {expired.timeout} seconds\n"
        return f"\ntraced again (status {again.returncode}):\n{again.stdout}{again.stderr}"


@pytest.fixture(scope="module")
def programs(tmp_path_factory):
    return MacOSConformancePrograms(tmp_path_factory)


@pytest.mark.macos_gui
@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("name", [name for name in NAMES if name not in NEEDS or NEEDS[name] in HAS])
def test_macos_conformance_case(programs, request, name, frontend, sanitized):
    result = programs.run(request, frontend, sanitized, name)
    report = f"{name} on macos ({frontend}, {'sanitized' if sanitized else 'plain'})\n"
    report += result.stdout + result.stderr
    if result.returncode != 0 or result.stdout.splitlines()[-2:] != [f"CASE {name} PASS", "CONFORMANCE ran=1 failed=0"]:
        report += programs.explain(request, frontend, sanitized, name)
    assert result.returncode == 0, report
    assert "ERROR: AddressSanitizer" not in result.stderr and "runtime error:" not in result.stderr, report
    assert result.stdout.splitlines()[-2:] == [f"CASE {name} PASS", "CONFORMANCE ran=1 failed=0"], report


@pytest.mark.macos_gui
def test_the_macos_program_lists_exactly_the_recorded_cases(programs, request):
    listed = programs.run(request, "python", False, "--list")
    assert listed.returncode == 0, listed.stderr
    assert sorted(listed.stdout.split()) == sorted(NAMES)
