"""Each GPU backend consumes typed specialization slots from the same entry IR."""

from pathlib import Path

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.application.results import CompilerOutput
from src.compiler.python.backend.msl_emitter import MslEmitter
from src.compiler.python.backend.ptx_emitter import PtxEmitter
from src.compiler.python.backend.spirv_emitter import SpirvEmitter
from src.compiler.python.backend.wgsl_emitter import WgslEmitter
from src.compiler.python.ir.nodes import IRGpuOp

SOURCE = Path(__file__).resolve().parents[2] / "fixtures/gpu/typed_calls/Specialization.btrc"


def test_shader_constants():
    result = Compiler().compile(
        SOURCE.read_text(), str(SOURCE), CompilerOptions(output=CompilerOutput.GPU_IR, use_cache=False)
    )
    assert result.successful, result.diagnostics
    module = result.ir_module.gpu_module
    entry = next(e for e in module.entries if e.name == "blend")
    assert [slot.type.scalar.value for slot in entry.specializations] == ["i32", "bool", "f32"]
    function = module.functions[entry.function_index]
    assert {i.index for i in function.instructions if i.op == IRGpuOp.SPECIALIZATION} == {0, 1, 2}
    uniform = next(record for record in module.structs if record.name == entry.uniform_struct)
    assert not {"mode", "enabled", "scale"}.intersection(member.name for member in uniform.fields)
    msl = MslEmitter.emit(module, entry)
    wgsl = WgslEmitter.emit(module, entry)
    ptx = PtxEmitter.emit(module, entry)
    for index, (metal, web) in enumerate([("int", "i32"), ("bool", "bool"), ("float", "u32")]):
        assert f"constant {metal} __btrc_spec_{index} [[function_constant({index})]]" in msl
        assert f"@id({index}) override btrc_spec_{index}: {web}" in wgsl
        assert f".const .align 8 .u64 __btrc_spec_{index} = 0x0000000000000000;" in ptx
        assert f"[__btrc_spec_{index}]" in ptx
    assert "bitcast<f32>(btrc_spec_2)" in wgsl
    words = SpirvEmitter.emit(module, entry)
    operations = {}
    spec_ids = {}
    offset = 5
    while offset < len(words):
        count, opcode = divmod(words[offset], 65536)
        assert count
        operands = words[offset + 1 : offset + count]
        if opcode in (49, 50):
            operations[operands[1]] = opcode
        if opcode == 71 and operands[1] == 1:
            spec_ids[operands[2]] = operands[0]
        offset += count
    assert {index: operations[result] for index, result in spec_ids.items()} == {0: 50, 1: 49, 2: 50}
