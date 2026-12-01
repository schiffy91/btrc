"""Scalar bit reinterpretation is shared by host helpers and shader entry points."""

from pathlib import Path

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.application.results import CompilerOutput
from src.compiler.python.backend.msl_emitter import MslEmitter
from src.compiler.python.backend.ptx_emitter import PtxEmitter
from src.compiler.python.backend.spirv_emitter import SpirvEmitter
from src.compiler.python.backend.wgsl_emitter import WgslEmitter
from src.compiler.python.gpu.catalog import GpuCatalog, GpuType
from src.compiler.python.ir.nodes import IRGpuOp
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.ptx_interpreter import Machine, Module

SOURCE = Path(__file__).resolve().parents[2] / "corpus/gpu/GpuScalarBitcasts.btrc"


def test_bitcasts_use_the_exact_scalar_type():
    catalog = GpuCatalog.shared()
    for name, operand in (("uintBitsToFloat", GpuType.UINT), ("floatBitsToUint", GpuType.FLOAT)):
        assert catalog.resolve(name, [operand]) is not None
        for other in (GpuType.INT, GpuType.BOOL, GpuType("vector", operand.scalar, 2)):
            assert catalog.resolve(name, [other]) is None
        assert catalog.cpu_operand("double", converting=True, float_literal=True, call_name=name) is None
        assert catalog.cpu_operand("Float16", converting=True, call_name=name) is None


def test_shader_bitcasts_reach_each_backend():
    result = Compiler().compile(
        SOURCE.read_text(), str(SOURCE), CompilerOptions(output=CompilerOutput.GPU_IR, use_cache=False)
    )
    assert result.successful, result.diagnostics
    module = result.ir_module.gpu_module
    (entry,) = module.entries
    helper = next(function for function in module.functions if function.name == "roundTrip")
    casts = [op for op in helper.instructions if op.op == IRGpuOp.BITCAST]
    assert [op.type.scalar.value for op in casts] == ["f32", "u32"]
    assert casts[1].operands == [casts[0].result]
    msl = MslEmitter.emit(module, entry)
    wgsl = WgslEmitter.emit(module, entry)
    assert "as_type<float>(" in msl and "as_type<uint>(" in msl
    assert "bitcast<f32>(" in wgsl and "bitcast<u32>(" in wgsl

    words = SpirvEmitter.emit(module, entry)
    scalar_types = {}
    target_types = {}
    pairs = []
    offset = 5
    while offset < len(words):
        size, opcode = divmod(words[offset], 65536)
        assert size
        operands = words[offset + 1 : offset + size]
        if opcode == 22 and operands[1] == 32:  # OpTypeFloat
            scalar_types[operands[0]] = "f32"
        if opcode == 21 and operands[1:] == [32, 0]:  # OpTypeInt
            scalar_types[operands[0]] = "u32"
        if opcode == 124:  # OpBitcast
            result_type, result_id, operand = operands
            if operand in target_types:
                pairs.append((target_types[operand], result_type))
            target_types[result_id] = result_type
        offset += size
    assert ("f32", "u32") in [(scalar_types.get(before), scalar_types.get(after)) for before, after in pairs]

    machine = Machine(Module(PtxEmitter.emit(module, entry)))
    for word in (0x3F800000, 0x80000000, 0x7FC12345, 1):
        bits = word.to_bytes(4, "little")
        assert machine.call_function("roundTrip", [bits]) == bits


def test_pack4x8unorm_and_unpack4x8unorm_all_backends(tmp_path):
    import shutil
    import struct
    import subprocess

    catalog = GpuCatalog.shared()
    float4 = GpuType("vector", "f32", 4)
    assert catalog.resolve("pack4x8unorm", [float4]) is not None
    assert catalog.resolve("unpack4x8unorm", [GpuType.UINT]) is not None
    assert catalog.resolve("pack4x8unorm", [GpuType.FLOAT]) is None
    assert catalog.resolve("unpack4x8unorm", [GpuType.FLOAT]) is None

    source = (
        "uint packColor(Float4 color) { return pack4x8unorm(color); }\n"
        "Float4 unpackColor(uint packed) { return unpack4x8unorm(packed); }\n"
        "@gpu compute void roundTripPack(ElementIndex element, ReadWriteBuffer<uint> dst, ReadBuffer<Float4> src) {\n"
        "    uint p = packColor(src[element.index]);\n"
        "    Float4 u = unpackColor(p);\n"
        "    dst[element.index] = packColor(u);\n"
        "}\n"
        "int main() {\n"
        "    GPUComputeShader shader = roundTripPack;\n"
        "    if (shader != roundTripPack) { return 3; }\n"
        "    Float4 clamped = Float4(-0.5f, 0.0f, 0.5f, 2.0f);\n"
        "    uint p = pack4x8unorm(clamped);\n"
        "    if (p != 0xFF800000u) { return 1; }\n"
        "    Float4 u = unpack4x8unorm(0xFF804000u);\n"
        "    if (pack4x8unorm(u) != 0xFF804000u) { return 2; }\n"
        "    return 0;\n"
        "}\n"
    )
    ir_result = Compiler().compile(
        source, "pack_unorm.btrc", CompilerOptions(output=CompilerOutput.GPU_IR, use_cache=False)
    )
    assert ir_result.successful, ir_result.diagnostics
    module = ir_result.ir_module.gpu_module
    (entry,) = module.entries

    msl = MslEmitter.emit(module, entry)
    wgsl = WgslEmitter.emit(module, entry)
    assert "pack_float_to_unorm4x8(" in msl and "unpack_unorm4x8_to_float(" in msl
    assert "pack4x8unorm(" in wgsl and "unpack4x8unorm(" in wgsl

    words = SpirvEmitter.emit(module, entry)
    spirv_val = shutil.which("spirv-val")
    if spirv_val is not None:
        spv = tmp_path / "pack_unorm.spv"
        spv.write_bytes(struct.pack(f"<{len(words)}I", *words))
        proc = subprocess.run(
            [spirv_val, "--target-env", "vulkan1.2", str(spv)],
            capture_output=True,
            text=True,
            check=False,
            timeout=TOOL_TIMEOUT,
        )
        assert proc.returncode == 0, proc.stderr

    ptx = PtxEmitter.emit(module, entry)
    machine = Machine(Module(ptx))
    packed_bytes = machine.call_function("packColor", [struct.pack("<4f", -0.25, 0.0, 0.5, 1.5)])
    assert struct.unpack("<I", packed_bytes)[0] == 0xFF800000
    unpacked_bytes = machine.call_function("unpackColor", [struct.pack("<I", 0xFF804000)])
    x, y, z, w = struct.unpack("<4f", unpacked_bytes)
    assert (
        abs(x - 0.0) < 1e-5
        and abs(y - (0x40 / 255.0)) < 1e-5
        and abs(z - (0x80 / 255.0)) < 1e-5
        and abs(w - 1.0) < 1e-5
    )

    c_result = Compiler().compile(source, "pack_unorm.btrc", CompilerOptions(use_cache=False))
    assert c_result.successful, c_result.diagnostics
    c_file = tmp_path / "pack_unorm.c"
    exe = tmp_path / "pack_unorm"
    c_file.write_text(c_result.c_source)
    cc = shutil.which("clang") or shutil.which("cc")
    if cc is not None:
        comp = subprocess.run(
            [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(c_file), "-lm", "-o", str(exe)],
            capture_output=True,
            text=True,
            check=False,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert comp.returncode == 0, comp.stderr
        run = subprocess.run([str(exe)], capture_output=True, text=True, check=False, timeout=RUN_TIMEOUT)
        assert run.returncode == 0, run.stderr
