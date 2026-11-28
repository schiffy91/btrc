"""Typed dispatch and draw arguments must match the driver ABI with both C compilers."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
SOURCES = ROOT / "tests/fixtures/gpu/typed_calls"
OUTPUT = {"Compute": "same\n24\n", "Render": "9\n", "Specialization": "11\n1\n"}


def reference_c(name: str) -> str:
    source = SOURCES / f"{name}.btrc"
    result = Compiler().compile(
        source.read_text(),
        str(source),
        CompilerOptions(use_cache=False, gpu_target="wgsl"),
    )
    assert result.failure is None, result.failure
    return result.c_source


def binding_lines(c_source: str) -> list[str]:
    return [line.strip() for line in c_source.splitlines() if "(BtrcGpuArguments){" in line]


@pytest.mark.parametrize("name", OUTPUT)
def test_shader_pack_layout(name: str) -> None:
    source = reference_c(name)
    calls = binding_lines(source)
    assert len(calls) == 2
    if name == "Compute":
        assert "const BtrcGpuShaderDescriptor paintStroke__gpu =" in source
        assert ".shaders = {(&paintStroke__gpu), NULL}" in calls[0]
        assert ".settings = settings" in calls[0]
        assert ".texture = GPUTexture2D_driverTexture(prevMask)" in calls[0]
        assert ".resourceCount = 2u" in calls[0]
        assert ".flip = ((uint32_t)true)" in calls[1]
        assert "IGPUBuffer_elementSize(erased) == 4" in calls[1]
    elif name == "Specialization":
        assert "BTRC_GPU_SPECIALIZE_I32, BTRC_GPU_SPECIALIZE_BOOL, BTRC_GPU_SPECIALIZE_F32" in source
        assert ".offset = 2.0f" in calls[0] and ".scale = " not in calls[0]
        assert ".specializationCount = {3u, 0u}" in calls[0]
        assert ".specializationCount = {1u, 2u}" in calls[1]
        captured = re.findall(r"btrc_gpu_specialization_f32\((\w+)\)", calls[1])
        assert len(captured) == 2 and captured[0] == captured[1]
        assert "((uint64_t)((bool)true)), ((uint64_t)btrc_gpu_specialization_f32(" + captured[0] + "))" in calls[1]
    else:
        for call in calls:
            assert ".shaders = {(&placeCorner__gpu), (&colorPixel__gpu)}" in call
            assert call.count(".scale = ") == 2
            assert re.search(
                r"\.texture = GPUTexture2D_driverTexture\((\w+)\), \.sampler = GPUTexture2D_driverSampler\(\1\)", call
            )
            assert ".resourceCount = 2u" in call


def run_c(c_source: str, c_compiler: list[str], tmp_path: Path) -> str:
    source = tmp_path / "program.c"
    binary = tmp_path / "program"
    source.write_text(c_source)
    subprocess.run(
        [
            *c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(ROOT / "src/runtime/gpu"),
            str(source),
            "-o",
            str(binary),
            "-lm",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    return subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT).stdout


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS)
@pytest.mark.parametrize("name", OUTPUT)
def test_argument_packs_run_as_strict_c11(c_compiler: str, name: str, tmp_path: Path) -> None:
    assert run_c(reference_c(name), [c_compiler], tmp_path) == OUTPUT[name]


def test_specialization_declared_widths() -> None:
    path = SOURCES / "SpecializationWidths.btrc"
    result = Compiler().compile(path.read_text(), str(path), CompilerOptions(use_cache=False, gpu_target="msl"))
    assert result.successful, result.diagnostics
    (pack,) = binding_lines(result.c_source)
    assert "((uint64_t)((unsigned char)258))" in pack
    assert "((uint64_t)((unsigned int)(-1)))" in pack
