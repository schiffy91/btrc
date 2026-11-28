"""The wgpu backend of the GPU driver on a real device (docs/design/gpu-native.md, sections 5 and 9).

Each ``tests/native/gpu/wgpu/*.c`` program links the front
(``src/runtime/gpu/btrc_gpu.c``) with the wgpu backend
(``src/stdlib/GPU/Wgpu/WgpuDriver.c``) and wgpu-native, and drives the backend
through the front with hand-written WGSL payloads and descriptor records laid
out as section 4.3 emits them. A program asserts its own results, prints one
PASS line per check, and exits with status 77 when the machine has no GPU.
This module builds each as strict C11 and runs it.

Every case needs a GPU and the wgpu-native build flags the dev shell exports,
and skips with the reason of section 9.7 without them.
"""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
GPU = ROOT / "src" / "runtime" / "gpu"
WGPU = ROOT / "src" / "stdlib" / "GPU" / "Wgpu"
NATIVE = ROOT / "tests" / "native" / "gpu" / "wgpu"
STRICT = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"]
PROGRAMS = sorted(path.stem for path in NATIVE.glob("*.c"))
COMPILERS = [name for name in ("clang", "gcc") if shutil.which(name)] or ["cc"]
SKIP_STATUS = 77
NO_DEVICE = "requires a GPU device"
NO_METAL = "requires a Metal device"


def _flags() -> tuple[list[str], list[str]]:
    """wgpu-native's compile and link flags, or a skip: without them no GPU is reachable from C."""
    cflags = os.environ.get("GPU_CFLAGS")
    ldflags = os.environ.get("GPU_LDFLAGS")
    if not cflags or not ldflags:
        pytest.skip(NO_DEVICE)
    return shlex.split(cflags), shlex.split(ldflags)


def _build(program: Path, output: Path, language_flags: list[str]) -> None:
    cflags, ldflags = _flags()
    command = [
        os.environ.get("CC", "cc"),
        *cflags,
        *language_flags,
        f"-I{GPU}",
        f"-I{WGPU}",
        f"-I{NATIVE}",
        str(program),
        str(GPU / "btrc_gpu.c"),
        str(WGPU / "WgpuDriver.c"),
        *ldflags,
        "-lm",
        "-o",
        str(output),
    ]
    built = subprocess.run(command, capture_output=True, text=True, check=False, timeout=C_COMPILE_TIMEOUT)
    assert built.returncode == 0, built.stderr


def _run(executable: Path, name: str) -> str:
    ran = subprocess.run([str(executable)], capture_output=True, text=True, check=False, timeout=RUN_TIMEOUT)
    if ran.returncode == SKIP_STATUS:
        assert f"SKIP: {NO_DEVICE}" in ran.stdout, ran.stdout
        pytest.skip(NO_DEVICE)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "FAIL" not in ran.stdout + ran.stderr, ran.stdout + ran.stderr
    assert ran.stdout.rstrip().endswith(f"PASS: {name}"), ran.stdout
    return ran.stdout


def test_wgpu_programs_are_discovered() -> None:
    assert PROGRAMS == [
        "compute_roundtrip",
        "compute_shapes",
        "fences_and_errors",
        "interop",
        "limits",
        "render_features",
        "render_offscreen",
        "texture_copies",
    ]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_wgpu_driver_is_strict_c11(compiler: str) -> None:
    cflags, _ldflags = _flags()
    # A nix compiler wrapper adds linker search paths, which a syntax check leaves unused.
    quiet = ["-Wno-unused-command-line-argument"] if "clang" in compiler else []
    checked = subprocess.run(
        [compiler, *cflags, *STRICT, *quiet, "-fsyntax-only", str(WGPU / "WgpuDriver.c")],
        capture_output=True,
        text=True,
        check=False,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert checked.returncode == 0, checked.stderr


@pytest.mark.parametrize("program", PROGRAMS)
def test_wgpu_program(program: str, tmp_path: Path) -> None:
    executable = tmp_path / program
    _build(NATIVE / f"{program}.c", executable, STRICT)
    _run(executable, program)


def test_wgpu_limits_are_the_adapters(tmp_path: Path) -> None:
    """The device reports what the adapter grants, not WebGPU's defaults (8192 texels for a 2D texture)."""
    executable = tmp_path / "limits"
    _build(NATIVE / "limits.c", executable, STRICT)
    printed = dict(line.split(": ", 1) for line in _run(executable, "limits").splitlines() if ": " in line)
    assert int(printed["maxTextureDimension2D"]) >= 8192
    assert int(printed["maxBufferSize"]) >= 268435456
    # Render and indirect only: the WGSL subset expresses no other optional feature.
    assert int(printed["features"], 16) == (1 << 6) | (1 << 10)
    if sys.platform == "darwin" and os.uname().machine == "arm64":
        assert int(printed["maxTextureDimension2D"]) >= 16384


def test_wgpu_surface_on_a_metal_layer(tmp_path: Path) -> None:
    """Configure, acquire, draw, read back and present on a CAMetalLayer that belongs to no window."""
    if sys.platform != "darwin":
        pytest.skip(NO_METAL)
    executable = tmp_path / "surface_metal_layer"
    _build(NATIVE / "surface_metal_layer.m", executable, ["-std=c11", "-Wall", "-Wextra", "-Werror", "-fobjc-arc"])
    _run(executable, "surface_metal_layer")
