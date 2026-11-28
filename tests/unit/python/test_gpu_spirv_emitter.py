"""The SPIR-V emitter on hand-built modules (docs/design/gpu-native.md, 4.1 and 4.4).

The fixtures of ``gpu_spirv_fixtures`` and ``gpu_vulkan_kernels`` together
use every opcode of section 3.2. These tests decode the words and check the
module form of 4.1 and each SPIR-V cell of the duties table in 4.4 against
the IR the words came from. ``spirv-val`` (test_gpu_spirv_validation.py),
the self-hosted emitter's identical words (test_gpu_spirv_parity.py) and
execution on a Vulkan device (test_gpu_vulkan_driver.py) are checked apart.
"""

from __future__ import annotations

import struct as binary
from dataclasses import dataclass, field

import pytest

from src.compiler.python.backend.spirv_emitter import SpirvEmitter
from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuEntry,
    IRGpuInstruction,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuOp,
    IRGpuResourceKind,
    IRGpuStage,
    IRGpuTypeKind,
)
from tests.unit.python.gpu_spirv_fixtures import (
    GpuFixture,
    elementwise_module,
    fixtures,
)
from tests.unit.python.gpu_vulkan_kernels import kernels

# SPIR-V numbers this test reads (the SPIR-V 1.5 specification, section 3).
OP_EXT_INST = 12
OP_MEMORY_MODEL = 14
OP_ENTRY_POINT = 15
OP_EXECUTION_MODE = 16
OP_CAPABILITY = 17
OP_TYPE_INT = 21
OP_TYPE_FLOAT = 22
OP_TYPE_IMAGE = 25
OP_TYPE_SAMPLED_IMAGE = 27
OP_TYPE_RUNTIME_ARRAY = 29
OP_TYPE_STRUCT = 30
OP_TYPE_POINTER = 32
OP_CONSTANT = 43
OP_VARIABLE = 59
OP_STORE = 62
OP_DECORATE = 71
OP_MEMBER_DECORATE = 72
OP_COMPOSITE_EXTRACT = 81
OP_COMPOSITE_INSERT = 82
OP_F_NEGATE = 127
OP_CONTROL_BARRIER = 224
FLOAT_ARITHMETIC = {
    129: "OpFAdd",
    131: "OpFSub",
    133: "OpFMul",
    136: "OpFDiv",
    140: "OpFRem",
}
# Instructions that define no result id, and those whose result id is the
# first operand (no result type).
NO_RESULT = frozenset(
    {
        3,
        4,
        5,
        6,
        8,
        10,
        14,
        15,
        16,
        17,
        56,
        62,
        63,
        71,
        72,
        99,
        224,
        225,
        228,
        246,
        247,
        249,
        250,
        251,
        252,
        253,
        254,
        255,
    }
)
RESULT_FIRST = frozenset({7, 11, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 248})

DECORATION_BLOCK = 2
DECORATION_COL_MAJOR = 5
DECORATION_ARRAY_STRIDE = 6
DECORATION_MATRIX_STRIDE = 7
DECORATION_BUILT_IN = 11
DECORATION_FLAT = 14
DECORATION_NON_WRITABLE = 24
DECORATION_LOCATION = 30
DECORATION_BINDING = 33
DECORATION_DESCRIPTOR_SET = 34
DECORATION_OFFSET = 35
DECORATION_NO_CONTRACTION = 42
STORAGE_INPUT = 1
STORAGE_OUTPUT = 3
STORAGE_WORKGROUP = 4
STORAGE_BUFFER = 12
BUILT_IN_POSITION = 0
EXECUTION_MODE_ORIGIN_UPPER_LEFT = 7
EXECUTION_MODE_LOCAL_SIZE = 17
GLSL_FMA = 50
SCOPE_WORKGROUP = 2
SEMANTICS_WORKGROUP_ACQUIRE_RELEASE = 0x100 | 0x8
EXECUTION_MODELS = {IRGpuStage.VERTEX: 0, IRGpuStage.PIXEL: 4, IRGpuStage.COMPUTE: 5}
CAPABILITIES = {
    "Shader": 1,
    "Float16": 9,
    "Int64": 11,
    "Int16": 22,
    "Int8": 39,
    "ImageQuery": 50,
    "StorageImageWriteWithoutFormat": 56,
    "StorageBuffer16BitAccess": 4433,
    "StorageBuffer8BitAccess": 4448,
}
IMAGE_FORMAT_UNKNOWN = 0
IMAGE_FORMAT_RGBA8 = 4


@dataclass
class Instruction:
    opcode: int
    operands: list[int]

    @property
    def result(self) -> int | None:
        if self.opcode in NO_RESULT:
            return None
        if self.opcode in RESULT_FIRST:
            return self.operands[0]
        return self.operands[1]


@dataclass
class SpirvModule:
    """The instructions of one module, with the lookups the checks need."""

    words: list[int]
    instructions: list[Instruction] = field(default_factory=list)

    def __post_init__(self) -> None:
        position = 5
        while position < len(self.words):
            count = self.words[position] >> 16
            assert count > 0, f"a zero word count at word {position}"
            self.instructions.append(
                Instruction(
                    self.words[position] & 0xFFFF,
                    self.words[position + 1 : position + count],
                )
            )
            position += count
        assert position == len(self.words), "the last instruction runs past the end"

    def of(self, opcode: int) -> list[Instruction]:
        return [instruction for instruction in self.instructions if instruction.opcode == opcode]

    def defining(self, result: int) -> Instruction:
        return next(instruction for instruction in self.instructions if instruction.result == result)

    def decorations(self, target: int, decoration: int) -> list[list[int]]:
        return [
            instruction.operands[2:]
            for instruction in self.of(OP_DECORATE)
            if instruction.operands[0] == target and instruction.operands[1] == decoration
        ]

    def member_decorations(self, target: int, decoration: int) -> dict[int, list[int]]:
        return {
            instruction.operands[1]: instruction.operands[3:]
            for instruction in self.of(OP_MEMBER_DECORATE)
            if instruction.operands[0] == target and instruction.operands[2] == decoration
        }

    def variables(self, storage: int) -> list[Instruction]:
        return [instruction for instruction in self.of(OP_VARIABLE) if instruction.operands[2] == storage]

    def pointee(self, variable: Instruction) -> Instruction:
        return self.defining(self.defining(variable.operands[0]).operands[2])

    def constant(self, result: int) -> int:
        defined = self.defining(result)
        assert defined.opcode == OP_CONSTANT, f"%{result} is not a constant"
        return defined.operands[2]

    def capabilities(self) -> set[int]:
        return {instruction.operands[0] for instruction in self.of(OP_CAPABILITY)}

    def binding(self, slot: int) -> Instruction:
        matches = [
            variable
            for variable in self.of(OP_VARIABLE)
            if [slot] in self.decorations(variable.operands[1], DECORATION_BINDING)
        ]
        assert len(matches) == 1, f"binding {slot} is declared {len(matches)} times"
        return matches[0]


def _fixtures() -> list[GpuFixture]:
    return [*fixtures(), *kernels()]


def _entries() -> list[tuple[str, IRGpuModule, IRGpuEntry]]:
    return [
        (f"{fixture.name}.{entry.name}", fixture.module, entry)
        for fixture in _fixtures()
        for entry in fixture.module.entries
    ]


ENTRIES = _entries()
IDS = [name for name, _, _ in ENTRIES]


def _entry(name: str) -> tuple[IRGpuModule, IRGpuEntry, SpirvModule]:
    module, entry = next((module, entry) for key, module, entry in ENTRIES if key == name)
    return module, entry, SpirvModule(SpirvEmitter.emit(module, entry))


def _instructions(module: IRGpuModule) -> list[IRGpuInstruction]:
    return [instruction for function in module.functions for instruction in function.instructions]


def test_the_fixtures_use_every_opcode() -> None:
    used = {instruction.op for fixture in _fixtures() for instruction in _instructions(fixture.module)}
    assert {op for op in IRGpuOp if op not in used} == set()


@pytest.mark.parametrize(("name", "module", "entry"), ENTRIES, ids=IDS)
def test_module_form_and_dense_ids(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    words = SpirvEmitter.emit(module, entry)
    assert words == SpirvEmitter.emit(module, entry), "emission is not deterministic"
    assert words[0] == 0x07230203 and words[1] == 0x00010500 and words[2] == 0 and words[4] == 0
    assert all(0 <= word < 1 << 32 for word in words)
    decoded = SpirvModule(words)
    defined = [instruction.result for instruction in decoded.instructions if instruction.result is not None]
    assert sorted(defined) == list(range(1, words[3])), "ids are not numbered densely from 1"
    assert decoded.instructions[0].opcode == OP_CAPABILITY
    assert decoded.of(OP_MEMORY_MODEL)[0].operands == [0, 1], "Logical addressing, the GLSL450 memory model"
    (entry_point,) = decoded.of(OP_ENTRY_POINT)
    assert entry_point.operands[0] == EXECUTION_MODELS[entry.stage]
    name_bytes = binary.pack(f"<{len(entry_point.operands) - 2}I", *entry_point.operands[2:])
    assert name_bytes.split(b"\0", 1)[0].decode() == entry.symbol


@pytest.mark.parametrize(
    "fixture",
    [fixture for fixture in _fixtures() if fixture.capabilities],
    ids=lambda fixture: fixture.name,
)
def test_capabilities_follow_the_features_used(fixture: GpuFixture) -> None:
    for entry in fixture.module.entries:
        found = SpirvModule(SpirvEmitter.emit(fixture.module, entry)).capabilities()
        assert CAPABILITIES["Shader"] in found
        for capability in fixture.capabilities.get(entry.name, ()):
            assert CAPABILITIES[capability] in found, f"{entry.name} lacks {capability}"


def test_an_entry_that_needs_no_feature_declares_only_shader() -> None:
    _, _, decoded = _entry("elementwise.scaleValues")
    assert decoded.capabilities() == {CAPABILITIES["Shader"]}


def test_the_vertex_position_leaves_with_y_negated() -> None:
    for name in ("render.placeCorner", "render_targets.placeQuad"):
        _, _, decoded = _entry(name)
        (position,) = [
            variable
            for variable in decoded.variables(STORAGE_OUTPUT)
            if [BUILT_IN_POSITION] in decoded.decorations(variable.operands[1], DECORATION_BUILT_IN)
        ]
        (stored,) = [store for store in decoded.of(OP_STORE) if store.operands[0] == position.operands[1]]
        inserted = decoded.defining(stored.operands[1])
        assert inserted.opcode == OP_COMPOSITE_INSERT and inserted.operands[4:] == [1]
        negated = decoded.defining(inserted.operands[2])
        assert negated.opcode == OP_F_NEGATE
        extracted = decoded.defining(negated.operands[2])
        assert extracted.opcode == OP_COMPOSITE_EXTRACT and extracted.operands[2:] == [
            inserted.operands[3],
            1,
        ]


def test_pixel_entries_use_the_upper_left_origin() -> None:
    for name in ("render.shadePixel", "render.markPixel", "render_targets.tintQuad"):
        _, _, decoded = _entry(name)
        assert any(mode.operands[1] == EXECUTION_MODE_ORIGIN_UPPER_LEFT for mode in decoded.of(OP_EXECUTION_MODE))


@pytest.mark.parametrize(("name", "module", "entry"), ENTRIES, ids=IDS)
def test_descriptor_sets_bindings_and_layouts(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    decoded = SpirvModule(SpirvEmitter.emit(module, entry))
    expected_set = 1 if entry.stage == IRGpuStage.PIXEL else 0
    sets = {
        instruction.operands[2]
        for instruction in decoded.of(OP_DECORATE)
        if instruction.operands[1] == DECORATION_DESCRIPTOR_SET
    }
    assert sets <= {expected_set}, f"descriptor sets {sets}"
    structs = {struct.name: struct for struct in module.structs}
    for resource in entry.resources:
        variable = decoded.binding(resource.slot)
        assert decoded.decorations(variable.operands[1], DECORATION_DESCRIPTOR_SET) == [[expected_set]]
        if resource.kind == IRGpuResourceKind.SAMPLED_TEXTURE:
            # One combined image sampler at s; s + 1 is unused.
            assert decoded.pointee(variable).opcode == OP_TYPE_SAMPLED_IMAGE
            assert not any(
                [resource.slot + 1] in decoded.decorations(other.operands[1], DECORATION_BINDING)
                for other in decoded.of(OP_VARIABLE)
            )
        if resource.kind not in (
            IRGpuResourceKind.UNIFORM_BLOCK,
            IRGpuResourceKind.BUFFER,
        ):
            continue
        assert variable.operands[2] == STORAGE_BUFFER
        block = decoded.pointee(variable)
        assert block.opcode == OP_TYPE_STRUCT
        assert decoded.decorations(block.operands[0], DECORATION_BLOCK) == [[]]
        writable = resource.kind == IRGpuResourceKind.BUFFER and resource.access != IRGpuAccess.READ
        non_writable = decoded.member_decorations(block.operands[0], DECORATION_NON_WRITABLE)
        assert (non_writable == {}) == writable, f"{resource.name}: NonWritable on {sorted(non_writable)}"
        if resource.kind == IRGpuResourceKind.UNIFORM_BLOCK:
            assert resource.slot == 0
            layout = structs[resource.element.struct_name if resource.element is not None else entry.uniform_struct]
            offsets = decoded.member_decorations(block.operands[0], DECORATION_OFFSET)
            assert offsets == {index: [member.offset] for index, member in enumerate(layout.fields)}
            for index, member in enumerate(layout.fields):
                if member.type.kind == IRGpuTypeKind.MATRIX:
                    assert decoded.member_decorations(block.operands[0], DECORATION_MATRIX_STRIDE)[index] == [16]
                    assert index in decoded.member_decorations(block.operands[0], DECORATION_COL_MAJOR)
        else:
            # A runtime array of the element type, strided by its IR size.
            (member,) = block.operands[1:]
            array = decoded.defining(member)
            assert array.opcode == OP_TYPE_RUNTIME_ARRAY
            stride = decoded.decorations(array.operands[0], DECORATION_ARRAY_STRIDE)
            element = resource.element
            if element.kind == IRGpuTypeKind.STRUCT:
                assert stride == [[structs[element.struct_name].size]]
                element_type = decoded.defining(array.operands[1])
                offsets = decoded.member_decorations(element_type.operands[0], DECORATION_OFFSET)
                assert offsets == {
                    index: [member.offset] for index, member in enumerate(structs[element.struct_name].fields)
                }
            else:
                assert len(stride) == 1 and stride[0][0] > 0


@pytest.mark.parametrize(("name", "module", "entry"), ENTRIES, ids=IDS)
def test_float_arithmetic_is_never_contracted(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    decoded = SpirvModule(SpirvEmitter.emit(module, entry))
    floats = {instruction.operands[0] for instruction in decoded.of(OP_TYPE_FLOAT)}
    float_vectors = {
        instruction.operands[0]
        for instruction in decoded.instructions
        if instruction.opcode in (23, 24) and instruction.operands[1] in floats
    }
    arithmetic = [
        instruction
        for instruction in decoded.instructions
        if instruction.opcode in FLOAT_ARITHMETIC and instruction.operands[0] in floats | float_vectors
    ]
    for instruction in arithmetic:
        assert decoded.decorations(instruction.result, DECORATION_NO_CONTRACTION) == [[]], (
            f"{FLOAT_ARITHMETIC[instruction.opcode]} %{instruction.result} may contract"
        )
    uses_fma = any(
        instruction.op == IRGpuOp.BUILTIN and instruction.text == "fma" for instruction in _instructions(module)
    )
    fused = [instruction for instruction in decoded.of(OP_EXT_INST) if instruction.operands[3] == GLSL_FMA]
    assert uses_fma or not fused, "an fma the source did not write"


def test_a_separate_multiply_and_add_stay_two_rounded_operations() -> None:
    _, _, decoded = _entry("elementwise.scaleValues")
    assert not [instruction for instruction in decoded.of(OP_EXT_INST) if instruction.operands[3] == GLSL_FMA]
    assert len(decoded.of(133)) == 1 and len(decoded.of(129)) == 1


@pytest.mark.parametrize(
    ("name", "module", "entry"),
    [item for item in ENTRIES if item[2].stage == IRGpuStage.COMPUTE],
    ids=[name for name, _, entry in ENTRIES if entry.stage == IRGpuStage.COMPUTE],
)
def test_workgroup_size_and_shared_memory(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    decoded = SpirvModule(SpirvEmitter.emit(module, entry))
    (size,) = [mode for mode in decoded.of(OP_EXECUTION_MODE) if mode.operands[1] == EXECUTION_MODE_LOCAL_SIZE]
    assert tuple(size.operands[2:]) == entry.workgroup_size
    assert len(decoded.variables(STORAGE_WORKGROUP)) == len(entry.shared)


def test_the_barrier_is_a_workgroup_control_barrier() -> None:
    _, _, decoded = _entry("shared_memory.rotate")
    (barrier,) = decoded.of(OP_CONTROL_BARRIER)
    execution, memory, semantics = (decoded.constant(operand) for operand in barrier.operands)
    assert (execution, memory, semantics) == (
        SCOPE_WORKGROUP,
        SCOPE_WORKGROUP,
        SEMANTICS_WORKGROUP_ACQUIRE_RELEASE,
    )


def test_storage_types_map_to_their_widths() -> None:
    _, _, decoded = _entry("storage_types.mixTypes")
    floats = {tuple(instruction.operands[1:]) for instruction in decoded.of(OP_TYPE_FLOAT)}
    integers = {tuple(instruction.operands[1:]) for instruction in decoded.of(OP_TYPE_INT)}
    assert (16,) in floats, "Float16 is OpTypeFloat 16"
    assert (16, 0) in integers, "BFloat16 is stored as a 16-bit unsigned integer"
    assert (8, 0) in integers, "bool and unsigned char are 8-bit in storage"
    assert (64, 1) in integers and (64, 0) in integers


def test_a_storage_texture_has_its_format_or_none() -> None:
    for name, image_format in (
        ("texture.invert", IMAGE_FORMAT_RGBA8),
        ("texture.invertAnyFormat", IMAGE_FORMAT_UNKNOWN),
    ):
        _, _, decoded = _entry(name)
        storage = decoded.pointee(decoded.binding(2))
        assert storage.opcode == OP_TYPE_IMAGE
        assert storage.operands[6] == 2, "a storage image (Sampled = 2)"
        assert storage.operands[7] == image_format


def test_interface_locations_and_flat_varyings() -> None:
    for name in (
        "render.placeCorner",
        "render.shadePixel",
        "render_targets.placeQuad",
        "render_targets.markQuad",
    ):
        _, entry, decoded = _entry(name)
        for storage, fields in (
            (STORAGE_INPUT, entry.inputs),
            (STORAGE_OUTPUT, entry.outputs),
        ):
            located = sorted(
                (
                    decoded.decorations(variable.operands[1], DECORATION_LOCATION)[0][0],
                    variable.operands[1],
                )
                for variable in decoded.variables(storage)
                if decoded.decorations(variable.operands[1], DECORATION_LOCATION)
            )
            wanted = sorted(interface.location for interface in fields if interface.role != IRGpuInterfaceRole.POSITION)
            assert [location for location, _ in located] == wanted, f"{name} {storage}"
            flat = {interface.location for interface in fields if interface.role == IRGpuInterfaceRole.FLAT}
            if (storage == STORAGE_INPUT) == (entry.stage == IRGpuStage.PIXEL):
                assert {
                    location for location, variable in located if decoded.decorations(variable, DECORATION_FLAT)
                } == flat


def test_a_broken_invariant_is_an_internal_error() -> None:
    from src.compiler.python.backend.gpu_shaders import GpuEmissionError

    module = elementwise_module().module
    entry = module.entries[0]
    broken = IRGpuInstruction(
        op=IRGpuOp.LOAD,
        result=999,
        type=module.functions[0].return_type,
        operands=[998],
    )
    module.functions[0].instructions.insert(0, broken)
    with pytest.raises(GpuEmissionError, match="scaleValues"):
        SpirvEmitter.emit(module, entry)
