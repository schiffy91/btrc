"""Builds the Metal driver backend and its native case programs for the slice 3C tests.

The driver is compiled as the native plan compiles a stdlib Objective-C
source (strict C11, warnings as errors, no ARC); the case programs under
``tests/native/gpu/metal`` are compiled with ARC and with floating-point
contraction off, so their CPU references round like the shaders. The shader
payloads come from the hand-built modules in ``msl_module_fixtures``.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.python.msl_module_fixtures import MetalPayloadHeader, MslFixtures
from tests.unit.python.native_import_fixtures import apple_environment

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "tests/native/gpu/metal"
DRIVER = ROOT / "src/stdlib/GPU/Metal/MetalDriver.m"
DRIVER_HEADERS = ROOT / "src/runtime/gpu"

# The skip reasons of docs/design/gpu-native.md, section 9.7.
REQUIRES_METAL = "requires a Metal device"
REQUIRES_METAL_COMPILER = "requires Xcode's metal compiler (xcrun metal)"

CLANG = "/usr/bin/clang"
STRICT = ("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror")
# What section 6.1 lists for the backend, and CoreGraphics for the colour
# space of an extended-range surface.
FRAMEWORKS = ("Metal", "QuartzCore", "Foundation", "MetalPerformanceShaders", "CoreGraphics")
NO_DEVICE = 77
TIMEOUT = 120


class MetalNativeBuild:
    """One build directory holding the driver object, the payload header and the case programs."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.driver_object = directory / "MetalDriver.o"
        self._programs: dict[str, Path] = {}

    @classmethod
    def require_macos(cls) -> None:
        if sys.platform != "darwin":
            pytest.skip(REQUIRES_METAL)

    @classmethod
    def run_tool(cls, command: list[str], timeout: int = TIMEOUT) -> subprocess.CompletedProcess:
        return subprocess.run(command, env=apple_environment(), capture_output=True, text=True, timeout=timeout)

    def compile_driver(self, *flags: str, output: Path | None = None) -> Path:
        """Compile MetalDriver.m alone; `flags` extend the native plan's own."""
        target = self.driver_object if output is None else output
        command = [
            CLANG,
            "-x",
            "objective-c",
            *STRICT,
            *flags,
            f"-I{DRIVER_HEADERS}",
            "-O2",
            "-c",
            str(DRIVER),
            "-o",
            str(target),
        ]
        built = self.run_tool(command)
        assert built.returncode == 0, built.stderr
        return target

    def payload_header(self) -> Path:
        header = self.directory / "MetalPayloads.h"
        if not header.is_file():
            header.write_text(MetalPayloadHeader.render(MslFixtures.all()), encoding="utf-8")
        return header

    def program(self, name: str) -> Path:
        """Build `tests/native/gpu/metal/<name>.m` against the driver, once."""
        if name in self._programs:
            return self._programs[name]
        if not self.driver_object.is_file():
            self.compile_driver()
        self.payload_header()
        executable = self.directory / name
        command = [
            CLANG,
            *STRICT,
            "-fobjc-arc",
            "-ffp-contract=off",
            "-O1",
            f"-I{DRIVER_HEADERS}",
            f"-I{self.directory}",
        ]
        command.extend([str(CASES / f"{name}.m"), str(self.driver_object)])
        for framework in FRAMEWORKS:
            command.extend(["-framework", framework])
        command.extend(["-o", str(executable)])
        built = self.run_tool(command)
        assert built.returncode == 0, built.stderr
        self._programs[name] = executable
        return executable

    def run_case(self, program: str, *arguments: str) -> str:
        """Run one case; skip without a Metal device, fail with the program's own message."""
        result = self.run_tool([str(self.program(program)), *arguments])
        if result.returncode == NO_DEVICE:
            pytest.skip(REQUIRES_METAL)
        assert result.returncode == 0, result.stderr or result.stdout
        return result.stdout

    def cases(self, program: str) -> list[str]:
        return self.run_case(program, "--list").split()


@pytest.fixture(scope="session")
def metal_build(tmp_path_factory) -> MetalNativeBuild:
    MetalNativeBuild.require_macos()
    return MetalNativeBuild(tmp_path_factory.mktemp("metal-driver"))
