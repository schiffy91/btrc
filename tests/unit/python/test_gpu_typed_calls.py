"""Typed dispatch and draw arguments must match the driver ABI with both C compilers."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS, requires_host_c_compiler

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


def held_operand(c_source: str, call: str, pattern: str, value: str) -> bool:
    """Whether ``pattern`` in the pack reads an operand temporary assigned ``value``.

    A pack that calls driver* methods evaluates its call's operands into
    temporaries first (G3), so a uniform or constant reaches it through one.
    """
    held = re.search(pattern.replace("OPERAND", r"(__btrc_call_operand_\d+)"), call)
    return held is not None and f"{held.group(1)} = {value})" in c_source


@pytest.mark.parametrize("name", OUTPUT)
def test_shader_pack_layout(name: str) -> None:
    source = reference_c(name)
    calls = binding_lines(source)
    assert len(calls) == 2
    if name == "Compute":
        assert "const BtrcGpuShaderDescriptor paintStroke__gpu =" in source
        assert ".shaders = {(&paintStroke__gpu), NULL}" in calls[0]
        assert held_operand(source, calls[0], r"\.settings = OPERAND\}", "settings")
        # A driver* method can raise, so its value reaches the pack through a guarded temporary.
        texture = re.search(
            r"(__btrc_call_result_\d+) = GPUTexture2D_driverTexture\((__btrc_call_operand_\d+)\)", source
        )
        assert texture is not None and f".texture = {texture.group(1)}" in calls[0]
        assert f"{texture.group(2)} = prevMask)" in source
        assert ".resourceCount = 2u" in calls[0]
        assert held_operand(source, calls[1], r"\.flip = \(\(uint32_t\)OPERAND\)", "true")
        size = re.search(r"(__btrc_call_result_\d+) = IGPUBuffer_elementSize\((__btrc_call_operand_\d+)\)", source)
        assert size is not None and f"{size.group(2)} = erased)" in source
        check = re.search(
            r"__btrc_gpu_require_element_size\("
            + size.group(1)
            + r", 4, \"GPU argument 'output' of 'scale' needs elements of 4 bytes\"\)\);\n\s*if \(\w+->error_pending\) \{",
            source,
        )
        assert check is not None and check.start() < source.index(calls[1])
    elif name == "Specialization":
        assert "BTRC_GPU_SPECIALIZE_I32, BTRC_GPU_SPECIALIZE_BOOL, BTRC_GPU_SPECIALIZE_F32" in source
        assert held_operand(source, calls[0], r"\.offset = OPERAND\}", "2.0f") and ".scale = " not in calls[0]
        assert ".specializationCount = {3u, 0u}" in calls[0]
        assert ".specializationCount = {1u, 2u}" in calls[1]
        captured = re.findall(r"btrc_gpu_specialization_f32\((\w+)\)", calls[1])
        assert len(captured) == 2 and captured[0] == captured[1]
        # drawScale() can raise, so the operands after it are evaluated into temporaries first (G3).
        enabled = re.search(
            r"\(\(uint64_t\)\(\(bool\)(\w+)\)\), \(\(uint64_t\)btrc_gpu_specialization_f32\(" + captured[0] + r"\)\)",
            calls[1],
        )
        assert enabled is not None and f"{enabled.group(1)} = true" in source
    else:
        for call in calls:
            assert ".shaders = {(&placeCorner__gpu), (&colorPixel__gpu)}" in call
            assert call.count(".scale = ") == 2
            handles = re.search(r"\.texture = (\w+), \.sampler = (\w+)\}", call)
            assert handles is not None
            texture = re.search(rf"{handles.group(1)} = GPUTexture2D_driverTexture\((\w+)\)", source)
            assert texture is not None
            assert f"{handles.group(2)} = GPUTexture2D_driverSampler({texture.group(1)})" in source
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


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS)
def test_computed_operands_are_evaluated_before_the_pack(c_compiler: str, tmp_path: Path) -> None:
    # The pack's driver* calls can raise, so the division before it is held in a temporary (G3).
    source = reference_c("ComputedCount")
    (call,) = binding_lines(source)
    assert "__btrc_div(" not in call
    assert run_c(source, [c_compiler], tmp_path) == "8\n"


def test_specialization_declared_widths() -> None:
    path = SOURCES / "SpecializationWidths.btrc"
    result = Compiler().compile(path.read_text(), str(path), CompilerOptions(use_cache=False, gpu_target="msl"))
    assert result.successful, result.diagnostics
    (pack,) = binding_lines(result.c_source)
    assert "((uint64_t)((unsigned char)258))" in pack
    assert "((uint64_t)((unsigned int)(-1)))" in pack
