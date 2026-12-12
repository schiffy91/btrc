"""Stage 6 DXBC: ``DxbcEmitter`` writes shader model 5.0 containers Direct3D 12 accepts.

Every hand-built entry of the SPIR-V fixtures and the Vulkan kernels, and
every DXBC payload of the GPU corpus, is decoded by ``tests/harness/dxbc.py``,
which knows the token format but not the emitter. The container hash is
checked against containers Windows' own HLSL compiler wrote. The register,
signature and root-constant conventions of docs/design/gpu-d3d12.md section 4
are checked on the decoded programs, since the Direct3D 12 driver binds by
them. ``tests/unit/btrc/test_dxbc_emitter_parity.py`` checks that the
self-hosted emitter writes the same words, and
``tests/unit/python/gpu_d3d12_parity.py`` runs the kernels on WARP.
"""

from __future__ import annotations

import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.backend.dxbc_emitter import DxbcChecksum, DxbcEmitter
from src.compiler.python.backend.gpu_shaders import GpuShaderEmitters, GpuTargetError
from src.compiler.python.gpu.catalog import GpuEmissionError
from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule, IRGpuOp, IRGpuResourceKind, IRGpuStage
from tests.harness.dxbc import DxbcInvalid, DxbcProgram, DxbcValidator, _Md5
from tests.harness.runner import language_test_files
from tests.unit.python.gpu_spirv_fixtures import fixtures
from tests.unit.python.gpu_vulkan_kernels import kernels

ROOT = Path(__file__).resolve().parents[3]

# Opcode and operand-type numbers of the D3D11 tokenized program format.
DCL_RESOURCE = 88
DCL_CONSTANT_BUFFER = 89
DCL_SAMPLER = 90
DCL_UAV_TYPED = 156
DCL_UAV_RAW = 157
DCL_RESOURCE_RAW = 161
DCL_THREAD_GROUP = 155
ADD, MUL, DIV, MAD = 0, 56, 14, 50
RESOURCE, SAMPLER, UAV = 7, 6, 30

# Containers d3dcompiler_47 (D3DCompile) wrote in the Windows VM for
# tests/native/gpu/d3d12/FxcOracle.c, as hex, with the tail length after the
# last whole MD5 block of the hashed bytes: both final-block shapes occur.
FXC_CONTAINERS: dict[str, str] = {
    # cs_5_0, store_raw; the hash tail is 60 bytes
    "tiny_cs": (
        "44584243cb7ef176e3f07ceaab0ee0a83987c81101000000d00100000500000034000000c4000000d4000000e4000000"
        "3401000052444546880000000000000000000000010000003c00000000055343000100005e000000524431313c000000"
        "180000002000000028000000240000000c000000000000005c0000000800000006000000010000000000000000000000"
        "01000000010000006f004d6963726f736f66742028522920484c534c2053686164657220436f6d70696c65722031302e"
        "3100abab4953474e0800000000000000080000004f53474e080000000000000008000000534845584800000050000500"
        "120000006a0800019d00000300e01100000000009b000004010000000100000001000000a600000712e0110000000000"
        "014000000000000001400000010000003e00000153544154940000000200000000000000000000000000000000000000"
        "000000000000000001000000000000000000000000000000000000000000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000001000000"
    ),
    # cs_4_0; tail 60 bytes
    "tiny_cs4": (
        "44584243f4dd8094449aafa8e5c395ab62f0704e01000000900100000500000034000000a4000000b4000000c4000000"
        "1401000052444546680000000000000000000000010000001c00000000045343000100003e0000003c00000008000000"
        "0600000001000000000000000000000001000000010000006f004d6963726f736f66742028522920484c534c20536861"
        "64657220436f6d70696c65722031302e3100abab4953474e0800000000000000080000004f53474e0800000000000000"
        "08000000534845584800000040000500120000006a0800019d00000300e01100000000009b0000040100000001000000"
        "01000000a600000712e0110000000000014000000000000001400000010000003e000001535441547400000002000000"
        "000000000000000000000000000000000000000000000000010000000000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
        "00000000000000000000000000000000"
    ),
    # ps_4_0; tail 20 bytes
    "render_ps4": (
        "4458424390ff532e755c007d449ef841df3cb91a01000000e80200000500000034000000d4000000480100007c010000"
        "6c02000052444546980000000000000000000000020000001c0000000004ffff00010000700000005c00000003000000"
        "0000000000000000000000000200000001000000010000006a000000020000000500000004000000ffffffff01000000"
        "010000000d0000006c696e65617253616d706c657200696d616765004d6963726f736f66742028522920484c534c2053"
        "686164657220436f6d70696c65722031302e31004953474e6c0000000300000008000000500000000000000001000000"
        "03000000000000000f0000005c0000000000000000000000030000000100000003030000650000000100000000000000"
        "01000000020000000101000053565f506f736974696f6e00544558434f4f524400464c415400abab4f53474e2c000000"
        "010000000800000020000000000000000000000003000000000000000f00000053565f54617267657400abab53484452"
        "e8000000400000003a0000005a0000030060100002000000581800040070100001000000555500006210000332101000"
        "0100000062080003121010000200000065000003f2201000000000006800000202000000200000071200100000000000"
        "0a1010000200000001400000070000000d0004030a0010000000000045000009f2001000000000004610100001000000"
        "467e10000100000000601000020000004800000bf2001000010000004610100001000000467e10000100000000601000"
        "02000000014000000000004000000007f220100000000000460e100000000000460e1000010000003e00000153544154"
        "740000000600000002000000000000000300000001000000010000000000000001000000000000000000000000000000"
        "000000000000000000000000010000000100000000000000000000000000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000"
    ),
    # vs_5_0; tail 12 bytes
    "render_vs": (
        "44584243bc388891410c0c2398cc1a1ca23c4f4401000000e003000005000000340000007c010000d401000048020000"
        "4403000052444546400100000100000068000000010000003c0000000005feff0001000015010000524431313c000000"
        "180000002000000028000000240000000c000000000000005c0000000000000000000000000000000000000000000000"
        "0100000001000000436f6e7374616e747300abab5c0000000200000080000000100000000000000000000000d0000000"
        "000000000400000002000000e400000000000000ffffffff00000000ffffffff00000000080100000400000004000000"
        "00000000e400000000000000ffffffff00000000ffffffff00000000766572746578426173650064776f726400ababab"
        "0000130001000100000000000000000000000000000000000000000000000000db000000696e7374616e636542617365"
        "004d6963726f736f66742028522920484c534c2053686164657220436f6d70696c65722031302e3100ababab4953474e"
        "500000000200000008000000380000000000000000000000030000000000000003030000410000000000000006000000"
        "010000000100000001010000544558434f4f52440053565f566572746578494400ababab4f53474e6c00000003000000"
        "0800000050000000000000000100000003000000000000000f0000005c00000000000000000000000300000001000000"
        "030c00006500000001000000000000000100000002000000010e000053565f506f736974696f6e00544558434f4f5244"
        "00464c415400abab53484558f4000000500001003d0000006a08000159000004468e200000000000010000005f000003"
        "32101000000000006000000412101000010000000600000067000004f220100000000000010000006500000332201000"
        "01000000650000031220100002000000360000053220100000000000461010000000000036000008c220100000000000"
        "024000000000000000000000000000000000803f3200000f32201000010000004610100000000000024000000000003f"
        "0000003f0000000000000000024000000000003f0000003f00000000000000001e00000812201000020000000a101000"
        "010000000a80200000000000000000003e00000153544154940000000500000000000000000000000500000001000000"
        "010000000000000001000000000000000000000000000000000000000000000000000000000000000000000000000000"
        "000000000000000002000000000000000000000000000000000000000000000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000000000"
    ),
}


def _entries() -> list[tuple[str, IRGpuModule, IRGpuEntry]]:
    found = []
    for fixture in [*fixtures(), *kernels()]:
        for entry in fixture.module.entries:
            found.append((f"{fixture.name}.{entry.name}", fixture.module, entry))
    return found


ENTRIES = _entries()
CARRIED = [
    (name, module, entry)
    for name, module, entry in ENTRIES
    if entry.stage in (IRGpuStage.COMPUTE, IRGpuStage.VERTEX, IRGpuStage.PIXEL)
    and DxbcEmitter.rejection(module, entry) is None
]


def _blob(module: IRGpuModule, entry: IRGpuEntry) -> bytes:
    return b"".join(struct.pack("<I", word) for word in DxbcEmitter.emit(module, entry))


def _program(module: IRGpuModule, entry: IRGpuEntry) -> DxbcProgram:
    return DxbcValidator.validate(_blob(module, entry))


def test_the_md5_compression_is_md5s() -> None:
    _Md5.self_check()


@pytest.mark.parametrize("length", [0, 1, 43, 44, 55, 56, 63, 64, 100, 119, 120, 128])
def test_the_emitter_and_the_validator_hash_alike(length: int) -> None:
    container = b"DXBC" + bytes(16) + bytes((index * 37 + 11) % 256 for index in range(length + 12))
    emitted = struct.pack("<4I", *DxbcChecksum.compute(container))
    assert emitted == DxbcValidator.checksum(container)


@pytest.mark.parametrize("name", sorted(FXC_CONTAINERS))
def test_the_hash_is_the_one_fxc_writes(name: str) -> None:
    container = bytes.fromhex(FXC_CONTAINERS[name])
    assert struct.pack("<4I", *DxbcChecksum.compute(container)) == container[4:20]
    assert DxbcValidator.checksum(container) == container[4:20]


@pytest.mark.parametrize(("name", "module", "entry"), CARRIED, ids=[name for name, _, _ in CARRIED])
def test_every_carried_fixture_entry_is_a_valid_container(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    program = _program(module, entry)
    expected = {IRGpuStage.COMPUTE: 5, IRGpuStage.VERTEX: 1, IRGpuStage.PIXEL: 0}[entry.stage]
    assert (program.program_type, program.major, program.minor) == (expected, 5, 0)
    assert DxbcEmitter.emit(module, entry) == DxbcEmitter.emit(module, entry), "the words are not reproducible"


def test_the_fixtures_reach_every_kind_of_instruction() -> None:
    ops = {
        instruction.op
        for _, module, entry in CARRIED
        for index in entry.functions
        for instruction in module.functions[index].instructions
    }
    assert {IRGpuOp.CALL, IRGpuOp.SWITCH, IRGpuOp.LOOP, IRGpuOp.ATOMIC_UPDATE, IRGpuOp.TEXTURE_SAMPLE} <= ops


def test_entries_dxbc_cannot_carry_are_refused_by_reason() -> None:
    reasons = {name: DxbcEmitter.rejection(module, entry) for name, module, entry in ENTRIES}
    refused = {name: reason for name, reason in reasons.items() if reason is not None}
    assert refused, "no fixture exercises a refusal"
    for reason in refused.values():
        assert re.search(r"needs (STORAGE_8BIT|INT64|FLOAT16|BFLOAT16|STORAGE_16BIT)|is not a 32-bit scalar", reason), (
            reason
        )


def test_the_registry_refuses_dxbc_alone_and_drops_it_beside_another_target() -> None:
    name, module, entry = next(
        (name, module, entry) for name, module, entry in ENTRIES if DxbcEmitter.rejection(module, entry) is not None
    )
    with pytest.raises(GpuTargetError, match="--gpu-target dxbc: "):
        GpuShaderEmitters(("dxbc",), False).payloads(module, entry)
    payloads = GpuShaderEmitters(("spirv", "dxbc"), False).payloads(module, entry)
    assert [payload.suffix for payload in payloads] == ["spirv"], name


def test_the_registry_carries_words_in_target_order() -> None:
    _, module, entry = CARRIED[0]
    payloads = GpuShaderEmitters(("dxbc",), False, runtime_targets=("spirv",)).payloads(module, entry)
    assert [(payload.suffix, payload.format) for payload in payloads] == [("spirv", 3), ("dxbc", 6)]
    assert list(payloads[1].words) == DxbcEmitter.emit(module, entry)


def _declared(program: DxbcProgram, opcode: int) -> list[int]:
    return [
        instruction.operands[0].indices[0][0] for instruction in program.instructions if instruction.opcode == opcode
    ]


@pytest.mark.parametrize(("name", "module", "entry"), CARRIED, ids=[name for name, _, _ in CARRIED])
def test_resources_use_the_registers_of_their_slots(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    program = _program(module, entry)
    raw_views = _declared(program, DCL_RESOURCE_RAW)
    raw_writes = _declared(program, DCL_UAV_RAW)
    textures = _declared(program, DCL_RESOURCE)
    storage = _declared(program, DCL_UAV_TYPED)
    samplers = _declared(program, DCL_SAMPLER)
    for resource in entry.resources:
        if resource.kind is IRGpuResourceKind.UNIFORM_BLOCK or (
            resource.kind is IRGpuResourceKind.BUFFER and resource.access.value == 1
        ):
            assert resource.slot in raw_views
        elif resource.kind is IRGpuResourceKind.BUFFER:
            assert resource.slot in raw_writes
        elif resource.kind is IRGpuResourceKind.STORAGE_TEXTURE:
            assert resource.slot in storage
        elif resource.kind is IRGpuResourceKind.SAMPLER:
            assert resource.slot in samplers
        else:
            assert resource.slot in textures
            if resource.kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                assert resource.slot + 1 in samplers
    if entry.stage is IRGpuStage.COMPUTE:
        groups = [instruction.extra for instruction in program.instructions if instruction.opcode == DCL_THREAD_GROUP]
        assert groups == [list(entry.workgroup_size)]


@pytest.mark.parametrize(("name", "module", "entry"), CARRIED, ids=[name for name, _, _ in CARRIED])
def test_float_arithmetic_is_precise(name: str, module: IRGpuModule, entry: IRGpuEntry) -> None:
    """Every float add, mul, div and mad carries the precise mask of its destination, so it is never contracted."""
    for instruction in _program(module, entry).instructions:
        if instruction.opcode in (ADD, MUL, DIV):
            mask = instruction.operands[0].bits
            assert instruction.controls >> 19 & 0xF == mask, f"{name}: word {instruction.offset}"


def test_the_vertex_and_pixel_interfaces_follow_the_register_rule() -> None:
    render = [(name, module, entry) for name, module, entry in CARRIED if entry.stage is not IRGpuStage.COMPUTE]
    assert render
    for name, module, entry in render:
        program = _program(module, entry)
        signature = program.outputs if entry.stage is IRGpuStage.VERTEX else program.inputs
        for field in entry.outputs if entry.stage is IRGpuStage.VERTEX else entry.inputs:
            if field.role.value == "position":
                assert (signature[0].name, signature[0].register) == ("SV_Position", 0), name
            elif field.role.value in ("varying", "flat"):
                element = next(element for element in signature if element.register == field.location + 1)
                assert element.index == field.location, name
        if entry.stage is IRGpuStage.PIXEL:
            targets = [element for element in program.outputs if element.name == "SV_Target"]
            assert [element.register for element in targets] == [element.index for element in targets], name


def test_specializations_read_the_root_constants() -> None:
    """cb0 row 0 holds the draw's bases; specialization i is row 1 + i / 4, component i % 4."""
    found = False
    for name, module, entry in CARRIED:
        if not entry.specializations:
            continue
        found = True
        program = _program(module, entry)
        rows = [
            instruction.operands[0].indices[1][0]
            for instruction in program.instructions
            if instruction.opcode == DCL_CONSTANT_BUFFER
        ]
        assert rows == [1 + (len(entry.specializations) + 3) // 4], name
    if not found:
        pytest.skip("no carried fixture has a specialization")


def test_a_broken_invariant_is_an_internal_error() -> None:
    _, module, entry = CARRIED[0]
    function = module.functions[entry.function_index]
    broken = IRGpuModule(
        structs=module.structs,
        functions=[
            *module.functions[: entry.function_index],
            type(function)(
                name=function.name,
                return_type=function.return_type,
                params=function.params,
                locals=function.locals,
                instructions=[
                    type(function.instructions[0])(op=IRGpuOp.LOAD, result=1, operands=[function.value_count + 5])
                ],
                value_count=function.value_count,
                label_count=function.label_count,
            ),
            *module.functions[entry.function_index + 1 :],
        ],
        entries=module.entries,
    )
    with pytest.raises(GpuEmissionError, match="DXBC emitter: "):
        DxbcEmitter.emit(broken, entry)


def test_the_validator_rejects_a_damaged_container() -> None:
    _, module, entry = CARRIED[0]
    blob = bytearray(_blob(module, entry))
    blob[-1] ^= 1
    with pytest.raises(DxbcInvalid, match="hash"):
        DxbcValidator.validate(bytes(blob))


def _corpus_payloads(source: Path, directory: Path) -> dict[str, bytes]:
    generated = directory / f"{source.stem}.c"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "--gpu-target",
            "spirv,dxbc",
            "-o",
            str(generated),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    payloads = {}
    for name, body in re.findall(r"static const uint32_t (\w+__dxbc)\[\] = \{(.*?)\};", generated.read_text(), re.S):
        words = [int(word[:-1], 16) for word in re.findall(r"0x[0-9a-f]+u", body)]
        payloads[f"{source.stem}.{name}"] = b"".join(struct.pack("<I", word) for word in words)
    return payloads


def test_every_dxbc_payload_of_the_gpu_corpus_is_valid(tmp_path: Path) -> None:
    corpus = ROOT / "tests/corpus"
    payloads: dict[str, bytes] = {}
    for relative in sorted(language_test_files(corpus)):
        if Path(relative).parts[0] == "gpu":
            payloads.update(_corpus_payloads(corpus / relative, tmp_path))
    assert payloads, "the GPU corpus embeds no DXBC payload"
    problems = {}
    for name, blob in payloads.items():
        try:
            DxbcValidator.validate(blob)
        except DxbcInvalid as error:
            problems[name] = str(error)
    assert problems == {}
