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
