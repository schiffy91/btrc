"""The PTX emitter on hand-built compute modules (docs/design/gpu-native.md 4.1, 4.4, 9.5).

Each fixture module of `ptx_emitter_fixtures.py` is emitted, checked for the
text rules of section 4.1 and for well-formed PTX, and then run in
`ptx_interpreter.py` against a correctly rounded reference computed here.
`test_ptx_assembles.py` loads the same text into a real CUDA driver where
there is one; `tests/unit/btrc/test_ptx_emitter_parity.py` compares it with
the self-hosted emitter.
"""

from __future__ import annotations

import math
import re
import struct
import subprocess
import sys
from fractions import Fraction
from functools import cache
from pathlib import Path

import pytest

from src.compiler.python.backend.gpu_shaders import GpuEmissionError
from src.compiler.python.backend.ptx_emitter import PtxEmitter
from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuInstruction,
    IRGpuOp,
    IRGpuResource,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuSlot,
    IRGpuStage,
    IRGpuType,
    IRGpuTypeKind,
)
from tests.unit.python import ptx_emitter_fixtures as fixtures
from tests.unit.python.ptx_interpreter import Machine, Module, bits_f16, bits_f32, f16_bits, f32_bits

REPO = Path(__file__).resolve().parents[3]

# Every opcode a compute entry can contain. Texture opcodes have no PTX form
# (4.2: an entry with a texture gets no PTX payload) and `discard` is pixel-only.
COMPUTE_OPCODES = frozenset(IRGpuOp) - {
    IRGpuOp.TEXTURE_SIZE,
    IRGpuOp.TEXTURE_LOAD,
    IRGpuOp.TEXTURE_STORE,
    IRGpuOp.TEXTURE_SAMPLE,
    IRGpuOp.TEXTURE_SAMPLE_LEVEL,
    IRGpuOp.DISCARD,
}

PTX_OPCODES = frozenset(
    {
        "mov", "add", "sub", "mul", "div", "rem", "neg", "abs", "min", "max", "sqrt", "fma", "and", "or", "xor",
        "not", "shl", "shr", "popc", "brev", "setp", "selp", "cvt", "cvta", "ld", "st", "atom", "bra", "call",
        "ret", "bar",
    }
)  # fmt: skip


@cache
def emitted(name: str) -> str:
    module = fixtures.all_modules()[name]
    return PtxEmitter.emit(module, module.entries[0])


def f32(value: float) -> float:
    """`value` rounded to the nearest float32."""

    try:
        return bits_f32(f32_bits(value))
    except OverflowError:
        return math.inf if value > 0 else -math.inf


def bfloat16_bits(value: float) -> int:
    bits = f32_bits(value)
    if math.isnan(value):
        return (bits >> 16) | 64
    return ((bits + 0x7FFF + ((bits >> 16) & 1)) >> 16) & 0xFFFF


def ulp_error(got: float, want: float) -> float:
    """|got - want| in units of the last place of float32 at `want`."""

    nearest = abs(f32(want))
    ulp = bits_f32(f32_bits(nearest) + 1) - nearest
    return abs(got - want) / ulp


def ptx_problems(text: str) -> list[str]:
    """Rule violations in emitted text: layout (4.1) and well-formedness.

    Every register is declared before use and every branch target defined and
    used, address registers are 64-bit, guards are predicates, and every
    instruction is one of the PTX opcodes the emitter writes.
    """

    problems: list[str] = []
    if not text.endswith("\n") or text.endswith("\n\n"):
        problems.append("the text does not end with exactly one newline")
    lines = text.split("\n")[:-1]
    for number, line in enumerate(lines, 1):
        if line != line.rstrip():
            problems.append(f"{number}: trailing whitespace")
        if "\t" in line:
            problems.append(f"{number}: tab")
    for required in (".version 7.0", ".target sm_60", ".address_size 64"):
        if required not in lines:
            problems.append(f"missing '{required}'")
    function: str | None = None
    declared: dict[str, str] = {}
    labels_defined: set[str] = set()
    labels_used: set[str] = set()
    functions_defined: set[str] = set()
    depth = 0
    in_header = False
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        if function is None:
            if stripped.startswith((".func", ".visible .entry")):
                name = re.search(r"([\w$]+)\(", stripped).group(1)
                if name in functions_defined:
                    problems.append(f"{number}: function {name} defined twice")
                functions_defined.add(name)
                function = name
                declared, labels_defined, labels_used = {}, set(), set()
                in_header = not stripped.endswith(")") or stripped.count("(") != stripped.count(")")
            elif not stripped.startswith((".version", ".target", ".address_size", ".shared")):
                problems.append(f"{number}: unexpected module line {stripped}")
            continue
        if in_header:
            if stripped == ")":
                in_header = False
            elif not re.fullmatch(r"\.param\s+(?:\.align \d+ )?\.\w+ ([\w$]+)(?:\[\d+\])?,?", stripped):
                problems.append(f"{number}: bad parameter {stripped}")
            continue
        if stripped == "{":
            depth += 1
            continue
        if stripped == "}":
            depth -= 1
            if depth == 0:
                problems.extend(f"{function}: label {label} is not defined" for label in labels_used - labels_defined)
                problems.extend(f"{function}: label {label} is never used" for label in labels_defined - labels_used)
                function = None
            continue
        if stripped.endswith(":"):
            label = stripped[:-1]
            if label in labels_defined:
                problems.append(f"{number}: label {label} defined twice")
            labels_defined.add(label)
            if line != stripped:
                problems.append(f"{number}: label is indented")
            continue
        if not line.startswith("    ") or line.startswith("     "):
            problems.append(f"{number}: indentation is not four spaces")
        if not stripped.endswith(";"):
            problems.append(f"{number}: no semicolon")
            continue
        body = stripped[:-1]
        declaration = re.fullmatch(r"\.reg \.(\w+) (%\w+)<(\d+)>", body)
        if declaration:
            for index in range(int(declaration.group(3))):
                register = declaration.group(2) + str(index)
                if register in declared:
                    problems.append(f"{number}: {register} declared twice")
                declared[register] = declaration.group(1)
            continue
        if body.startswith((".local", ".param")):
            continue
        if body.startswith("@"):
            guard, body = body.split(None, 1)
            if declared.get(guard[1:].lstrip("!")) != "pred":
                problems.append(f"{number}: guard {guard} is not a declared predicate")
        opcode = body.split()[0]
        if opcode.split(".")[0] not in PTX_OPCODES:
            problems.append(f"{number}: unknown opcode {opcode}")
        if opcode == "bra" or opcode.startswith("bra."):
            labels_used.add(body.split()[1])
        problems.extend(
            f"{number}: register {register} is not declared in {function}"
            for register in re.findall(r"%[a-z]+\d+", body)
            if register not in declared
        )
        if opcode.startswith(("ld.", "st.", "atom.")):
            for address in re.findall(r"\[([^\]]+)\]", body):
                base = address.split("+")[0]
                if base.startswith("%") and declared.get(base) != "b64":
                    problems.append(f"{number}: address register {base} is not 64-bit")
    return problems


@pytest.mark.parametrize("name", sorted(fixtures.all_modules()))
def test_text_follows_the_payload_rules_and_is_well_formed(name):
    module = fixtures.all_modules()[name]
    text = emitted(name)
    assert PtxEmitter.emit(module, module.entries[0]) == text, "the emitter is not deterministic"
    assert ptx_problems(text) == []
    assert f".visible .entry btrc_{name}(" in text
    assert "/Users/" not in text and "/home/" not in text


def test_the_fixtures_cover_every_compute_opcode():
    used = {
        instruction.op
        for module in fixtures.all_modules().values()
        for function in module.functions
        for instruction in function.instructions
    }
    spec_type = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.INT)
    spec_module = fixtures.scale_module()
    spec_entry = spec_module.entries[0]
    spec_entry.specializations.append(IRGpuSlot(name="mode", type=spec_type))
    spec_fn = spec_module.functions[spec_entry.function_index]
    spec_fn.value_count += 1
    spec_fn.instructions.insert(
        0,
        IRGpuInstruction(
            op=IRGpuOp.SPECIALIZATION,
            result=spec_fn.value_count,
            type=spec_type,
            index=0,
        ),
    )
    spec_ptx = PtxEmitter.emit(spec_module, spec_entry)
    assert ".const .align 8 .u64 __btrc_spec_0 = 0x0000000000000000;" in spec_ptx
    used.update(instruction.op for instruction in spec_fn.instructions)
    assert COMPUTE_OPCODES - used == set()


def test_parameters_are_the_uniform_block_then_one_pointer_per_buffer():
    header = emitted("extras").split(".visible .entry btrc_extras(", 1)[1].split(")", 1)[0]
    parameters = [line.strip().rstrip(",") for line in header.strip().splitlines()]
    assert parameters[0].startswith(".param .align 16 .b8 ") and parameters[0].endswith("[80]")
    assert [parameter.split()[1] for parameter in parameters[1:]] == [".u64", ".u64"]


def test_contraction_is_never_introduced():
    # 4.4: `a * b + c` stays two rounded operations; only the fma built-in fuses.
    for name in fixtures.all_modules():
        for line in emitted(name).splitlines():
            if re.match(r"\s+(add|sub|mul)\.f(32|64) ", line):
                pytest.fail(f"{name}: floating-point arithmetic without a rounding mode lets ptxas contract: {line}")


def test_a_vertex_entry_is_an_internal_error():
    module = fixtures.scale_module()
    module.entries[0].stage = IRGpuStage.VERTEX
    with pytest.raises(GpuEmissionError):
        PtxEmitter.emit(module, module.entries[0])


def test_a_texture_resource_is_an_internal_error():
    module = fixtures.scale_module()
    module.entries[0].resources.append(
        IRGpuResource(name="image", slot=2, kind=IRGpuResourceKind.TEXTURE, access=IRGpuAccess.READ, dimension=2)
    )
    function = module.functions[0]
    function.value_count += 1
    function.instructions.insert(
        len(function.instructions) - 1,
        IRGpuInstruction(
            op=IRGpuOp.TEXTURE_SIZE, result=function.value_count, type=fixtures.vec(fixtures.S.INT, 2), index=2
        ),
    )
    with pytest.raises(GpuEmissionError):
        PtxEmitter.emit(module, module.entries[0])


def test_scale_runs():
    machine = Machine(Module(emitted("scale")))
    count = 100
    data = [f32(0.37 * k - 5) for k in range(128)]
    buffer = machine.alloc(4 * 128)
    machine.write(buffer, struct.pack("<128f", *data))
    uniforms = struct.pack("<4IIf", count, 1, 1, 0, 128, 2.5) + bytes(8)
    machine.launch("btrc_scale", ((count + 63) // 64, 1, 1), (64, 1, 1), [uniforms, struct.pack("<Q", buffer)])
    got = struct.unpack("<128f", machine.read(buffer, 512))
    assert list(got) == [f32(data[k] * 2.5) if k < count else data[k] for k in range(128)]


def test_types_run():
    machine = Machine(Module(emitted("types")))
    count = 6
    records = bytearray(48 * count)
    sources = []
    for k in range(count):
        a = f32(1.25 * k - 2.0)
        h = f16_bits(0.1 * k + 0.3)
        b = bfloat16_bits(f32(3.3 * k - 1))
        c = 3 + 2 * k
        flag = k % 2
        big = -(10**12) * (k + 1)
        v = (f32(k + 0.5), f32(-k), f32(7.0))
        struct.pack_into("<fHHBB6xq8x3f4x", records, 48 * k, a, h, b, c, flag, big, *v)
        sources.append((a, h, b, c, flag, big, v))
    buffer = machine.alloc(48 * count)
    machine.write(buffer, bytes(records))
    uniforms = struct.pack("<4I", count, 1, 1, 0)
    machine.launch("btrc_types", ((count + 3) // 4, 1, 1), (4, 1, 1), [uniforms, struct.pack("<Q", buffer)])
    out = machine.read(buffer, 48 * count)
    for k, (a, h, b, c, flag, big, v) in enumerate(sources):
        got = struct.unpack_from("<fHHBB6xq8x3f4x", out, 48 * k)
        want = (
            f32(f32(a + bits_f16(h)) + bits_f32(b << 16)),
            f16_bits(f32(a * f32(0.3))),
            bfloat16_bits(f32(a * f32(3.1))),
            (c + 250) & 255,
            1 - flag,
            big * k - 1,
            f32(v[0] * 2),
            f32(v[1] * 2),
            9.0,
        )
        assert got == want, k


def test_shared_memory_barriers_and_atomics_run():
    text = emitted("tiles")
    assert ".shared .align 4 .b8 __btrc_shared_0[32];" in text and "bar.sync 0;" in text
    machine = Machine(Module(text))
    groups = 3
    output = machine.alloc(4 * 8 * groups)
    counters = machine.alloc(4 * 9)
    machine.write(counters, struct.pack("<9I", 0, 1000, 0xFFFFFFFF, 0, 0, 1000, 0, 0, 0))
    extremes = machine.alloc(16)
    machine.write(extremes, struct.pack("<4i", -100, 100, 41, 0))
    uniforms = struct.pack("<4I", groups, 1, 1, 0)
    pointers = [struct.pack("<Q", address) for address in (output, counters, extremes)]
    machine.launch("btrc_tiles", (groups, 1, 1), (4, 2, 1), [uniforms, *pointers])
    got = struct.unpack(f"<{8 * groups}f", machine.read(output, 32 * groups))
    assert list(got) == [f32(((t + 1) % 8) + 100.0 * g) for g in range(groups) for t in range(8)]
    values = list(range(1, 9)) * groups
    conjunction, disjunction, exclusive = 0xFFFFFFFF, 0, 0
    for value in values:
        conjunction &= value
        disjunction |= value
        exclusive ^= value
    added, subtracted, anded, ored, xored, smallest, largest, exchanged, shared = struct.unpack(
        "<9I", machine.read(counters, 36)
    )
    assert (added, subtracted) == (sum(values), (1000 - sum(values)) & 0xFFFFFFFF)
    assert (anded, ored, xored) == (conjunction, disjunction, exclusive)
    assert (smallest, largest, shared) == (1, 8, 8)
    assert exchanged in range(1, 9)
    signed_max, signed_min, _, stored = struct.unpack("<4i", machine.read(extremes, 16))
    assert (signed_max, signed_min, stored) == (4, -3, 42)


def _dot(a, b):
    total = None
    for p, q in zip(a, b, strict=True):
        product = f32(p * q)
        total = product if total is None else f32(total + product)
    return total


def _minor(a, b, c, d):
    return f32(f32(a * b) - f32(c * d))


def _determinant4(columns) -> float:
    matrix = [[Fraction(value) for value in row] for row in columns]
    determinant = Fraction(1)
    for column in range(4):
        pivot = next((row for row in range(column, 4) if matrix[row][column] != 0), None)
        if pivot is None:
            return 0.0
        if pivot != column:
            matrix[column], matrix[pivot] = matrix[pivot], matrix[column]
            determinant = -determinant
        determinant *= matrix[column][column]
        for row in range(column + 1, 4):
            factor = matrix[row][column] / matrix[column][column]
            for other in range(column, 4):
                matrix[row][other] -= factor * matrix[column][other]
    return float(determinant)


def _flow_reference(i: int, x: float, bias: tuple[float, float]) -> list:
    """What the flow kernel writes for element `i`; ("ulp", v) and ("approx", v) mark inexact rows."""

    r = f32
    out: list = []
    w = (r(r(x + bias[0]) * 3.0), r(r(1.0 + bias[1]) + 3.0))
    out.append(_dot(w, w))
    total = 0.0
    for j in range(10):
        if j == 3:
            continue
        if j == 7:
            break
        total = r(total + r(j * x))
    out.append(total)
    selector = i % 4
    out.append(10.0 if selector == 0 else 20.0 if selector in (1, 2) else 30.0)
    out.append(r(x * (selector + 1)))
    c0, c1, c2 = (x, 2.0, 3.0), (4.0, x, 6.0), (7.0, 8.0, x)
    columns = (c0, c1, c2)
    vector = (1.0, x, -2.0)
    out.extend(_dot([columns[k][row] for k in range(3)], vector) for row in range(3))
    out.extend(_dot(vector, columns[column]) for column in range(3))
    out.append(_dot([columns[k][2] for k in range(3)], columns[1]))
    m = [value for column in columns for value in column]
    determinant = r(m[0] * _minor(m[4], m[8], m[5], m[7]))
    determinant = r(determinant - r(m[1] * _minor(m[3], m[8], m[5], m[6])))
    determinant = r(determinant + r(m[2] * _minor(m[3], m[7], m[4], m[6])))
    out.append(determinant)
    out.append(columns[0][2])
    seed = [[1.0, 2.0, 0.5, -1.0], [0.0, 1.5, 2.0, 3.0], [4.0, -2.0, 1.0, 0.25], [2.0, 1.0, -3.0, 1.0]]
    out.append(("approx", _determinant4([[x if row == c else seed[c][row] for row in range(4)] for c in range(4)])))
    out.append(columns[i % 3][1])
    for name in fixtures.MATH1:
        argument = x
        if name in ("log", "log2"):
            argument = r(abs(x) + 0.25)
        if name in ("asin", "acos"):
            argument = r(r(math.sin(x)) * f32(0.99))
        out.append(("ulp", getattr(math, name)(argument)))
    out.append(("ulp", math.pow(r(abs(x) + 0.5), 1.5)))
    out.append(("ulp", math.atan2(x, 2.0)))
    y = r(abs(x) + 1.0)
    out.append(r(math.sqrt(y)))
    out.append(r(1.0 / r(math.sqrt(y))))
    t = r(x * 1.5)
    out.extend([float(math.floor(t)), float(math.ceil(t))])
    out.extend([float(math.copysign(math.floor(abs(t) + 0.5), t)), float(math.trunc(t))])
    out.extend([r(t - math.floor(t)), 1.0 if t > 0 else -1.0 if t < 0 else 0.0])
    out.extend([min(max(t, 0.0), 1.0), abs(t)])
    out.extend([min(x, 0.25), max(x, 0.25), min(max(x, -0.5), 0.75)])
    out.append(r(x + r(r(4.0 - x) * f32(0.3))))
    out.append(1.0 if x >= 0.5 else 0.0)
    s = min(max(r(r(x - -1.0) / 3.0), 0.0), 1.0)
    out.append(r(r(s * s) * r(3.0 - r(2.0 * s))))
    out.append(r(float(Fraction(x) * Fraction(x) + Fraction(f32(0.1)))))
    cross = (
        _minor(c0[1], c1[2], c0[2], c1[1]),
        _minor(c0[2], c1[0], c0[0], c1[2]),
        _minor(c0[0], c1[1], c0[1], c1[0]),
    )
    out.append(r(math.sqrt(_dot(cross, cross))))
    out.append(r(c2[1] / r(math.sqrt(_dot(c2, c2)))))
    difference = tuple(r(p - q) for p, q in zip(c0, c2, strict=True))
    out.append(r(math.sqrt(_dot(difference, difference))))
    length = r(math.sqrt(_dot(c1, c1)))
    normal = tuple(r(value / length) for value in c1)
    along = _dot(normal, c0)
    out.append(r(c0[0] - r(r(2.0 * along) * normal[0])))
    out.append(r(c0[2] + r(r(c1[2] - c0[2]) * 0.25)))
    out.extend([1.0, 1.0])
    bits = f32_bits(x)
    out.append(float(bin(bits).count("1")))
    out.append(r(float(int(format(bits, "032b")[::-1], 2) >> 8)))
    shifted = (i << 3) & 0xFFFFFFFF
    shifted = shifted - (1 << 32) if shifted >> 31 else shifted
    out.append(float(shifted >> 1))
    sign = 1 if i - 7 >= 0 else -1
    out.append(float(abs(i - 7) // 2 * sign))
    out.append(float((abs(i - 7) % 3) * sign))
    out.append(float(min(max(i - 3, -1), 2)))
    out.append(float((i - 2 > 0) - (i - 2 < 0)))
    out.append(float((i & 6) ^ (i | 9)))
    out.append(float(~i))
    out.append(r(float((i * 5000000000) >> 20)))
    out.append(float(-i) if x > 0 else float(i))
    out.append(float(math.trunc(x)))
    same = (c0[2], c0[1], c0[0]) == c0
    out.append(1.0 if (same if x < 0 else not same) else 0.0)
    out.append(77.0)
    return out


def test_control_flow_helpers_and_built_ins_run():
    machine = Machine(Module(emitted("flow")))
    used = fixtures.flow_module()[1]
    xs = [f32(value) for value in (-2.75, -1.0, -0.4, 0.0, 0.3, 0.5, 0.99, 1.0, 1.7, 2.5, 6.25)]
    count = len(xs)
    width = fixtures.OUTPUTS
    source = machine.alloc(4 * count)
    machine.write(source, struct.pack(f"<{count}f", *xs))
    output = machine.alloc(4 * width * count)
    bias = (f32(0.5), f32(-1.5))
    uniforms = struct.pack("<4I2f", count, 1, 1, 0, *bias) + bytes(8)
    pointers = [struct.pack("<Q", source), struct.pack("<Q", output)]
    machine.launch("btrc_flow", ((count + 7) // 8, 1, 1), (8, 1, 1), [uniforms, *pointers])
    got = struct.unpack(f"<{width * count}f", machine.read(output, 4 * width * count))
    mismatches = []
    for i, x in enumerate(xs):
        want = _flow_reference(i, x, bias)
        assert len(want) == used
        for k, expected in enumerate(want):
            value = got[i * width + k]
            if isinstance(expected, tuple) and expected[0] == "approx":
                if abs(value - expected[1]) > 1e-5 * max(1.0, abs(expected[1])):
                    mismatches.append((i, k, value, expected[1]))
            elif isinstance(expected, tuple):
                # The math routines are faithful to within 1 ulp of the exact result (4.4, decision 28).
                if math.isnan(expected[1]) != math.isnan(value) or (
                    not math.isnan(value) and ulp_error(value, expected[1]) > 1.0
                ):
                    mismatches.append((i, k, value, expected[1]))
            elif value != expected:
                mismatches.append((i, k, value, expected))
    assert mismatches == []


def _extras_reference(i: int, x: float, flag: int, offsets: tuple[int, ...]) -> list[float]:
    want = [120.0, x]
    divisor = i - 2
    want.append(0.0 if divisor == 0 else float(abs(100) // abs(divisor) * (1 if divisor > 0 else -1)))
    big = ((i + 1) << 40) & (2**64 - 1)
    want.extend([f32(float(big >> 38)), 1.0 if big > 4398046511104 else 0.0])
    want.append(f32(float((2**64 - 1) // (big + 1))))
    byte = (i * 60) & 255
    want.extend([float((byte + 200) & 255), float((~byte) & 255)])
    negative = (i - 4) & 0xFFFFFFFF
    want.extend([1.0 if negative < 1000 else 0.0, float(negative >> 28), float(negative // 1000000)])
    seen = (x > 1.0) if i % 2 == 0 else True
    want.extend([1.0 if seen else 0.0, 1.0 if x != 0 else 0.0, 0.0 if seen else 1.0])
    y = f32(x * f32(1.1))
    want.extend([bits_f16(f16_bits(y)), bits_f32(bfloat16_bits(y) << 16)])
    want.append(float(max(0, min(2**32 - 1, math.trunc(f32(x * 1000.0))))))
    want.append(f32(float(math.trunc(f32(x * f32(-1.0e12))))))
    want.append(float(max(0, min(2**32 - 1, math.trunc(f32(x * 100.0)))) & 255))
    doubled = [(offset + i) << 1 for offset in offsets]
    want.append(float(-doubled[i % 4]))
    picked = doubled if flag else list(offsets)
    want.extend([float(picked[3]), float(picked[2]), float(picked[1])])
    total, turn = 0, 0
    while (turn + i) % 5 != 4:
        total += 10 if (turn + i) % 5 in (1, 3) else 1
        turn += 1
    want.append(float(total))
    want.append(-1.0 if x <= 2.0 else 1.0)
    want.append(5.0 if ((i - 1) & 0xFFFFFFFF) in (4294967295, 2) else 6.0)
    want.append(123.0)
    return want


@pytest.mark.parametrize("flag", [0, 1])
def test_integers_conversions_and_switches_run(flag):
    text = emitted("extras")
    assert ".local .align 16 .b8 __btrc_uniform_copy[80];" in text
    machine = Machine(Module(text))
    used = fixtures.extras_module()[1]
    xs = [f32(value) for value in (0.5, 1.5, -2.25, 3.0, 40.5, 0.0, 2.5)]
    count = len(xs)
    width = fixtures.EXTRA_OUTPUTS
    visible = width * count - 9  # the last writes fall outside the bound length and are discarded
    source = machine.alloc(4 * count)
    machine.write(source, struct.pack(f"<{count}f", *xs))
    output = machine.alloc(4 * width * count)
    machine.write(output, struct.pack(f"<{width * count}f", *([-777.0] * (width * count))))
    shape, offsets = (2, 3, 1, 4, 1, 5), (3, -4, 5, 100)
    uniforms = struct.pack("<4I2I6iI12x4i", count, 1, 1, 0, count, visible, *shape, flag, *offsets)
    pointers = [struct.pack("<Q", source), struct.pack("<Q", output)]
    machine.launch("btrc_extras", ((count + 3) // 4, 1, 1), (4, 1, 1), [uniforms, *pointers])
    got = struct.unpack(f"<{width * count}f", machine.read(output, 4 * width * count))
    for i in range(count):
        x = xs[i + 3] if i + 3 < count else 0.0
        want = _extras_reference(i, x, flag, offsets)
        assert len(want) == used
        for k, expected in enumerate(want):
            index = i * width + k
            assert got[index] == (expected if index < visible else -777.0), (i, k)


def test_logic_runs():
    machine = Machine(Module(emitted("logic")))
    xs = [f32(value) for value in (-3.0, -1.0, -0.5, 0.0, 1.0, 1.5, 7.0)]
    count = len(xs)
    source = machine.alloc(4 * count)
    machine.write(source, struct.pack(f"<{count}f", *xs))
    output = machine.alloc(8 * count)
    uniforms = struct.pack("<4I", count, 1, 1, 0)
    machine.launch("btrc_logic", (1, 1, 1), (8, 1, 1), [uniforms, struct.pack("<Q", source), struct.pack("<Q", output)])
    got = struct.unpack(f"<{2 * count}f", machine.read(output, 8 * count))
    want = []
    for x in xs:
        outside = x < -1.0 or x > 1.0
        want.extend([1.0 if outside else 0.0, 0.0 if outside else 1.0])
    assert list(got) == want


# A pipeline names both stages, so Stage 5 keeps them and the registry is asked
# for their payloads. The program never runs; it only has to compile.
RENDER_PROGRAM = """
import Library.GPU.GPUDevice;
import Library.GPU.GPURenderPipeline;
import Library.GPU.GPUTexture;

struct Corner {
\t@position Float4 position;
}

@gpu(vertex) Corner placeCorner(VertexContext context) {
\tCorner corner;
\tcorner.position = Float4(0.0f, 0.0f, 0.0f, 1.0f);
\treturn corner;
}

@gpu(pixel) Float4 colorCorner(Corner corner) { return Float4(1.0f, 0.0f, 0.0f, 1.0f); }

int main(Vector<string> args) {
\tif (args.length > 99) {
\t\tGPUDevice device = GPUDevice.open();
\t\tvar pipeline = GPURenderPipeline.create(device, placeCorner, colorCorner, GPURenderState().colorTarget(GPU_FORMAT_RGBA8_UNORM));
\t\tpipeline.close();
\t}
\treturn 0;
}
"""

D34_SUFFIX = "is a vertex or pixel stage and CUDA runs compute only"


def _compile(tmp_path: Path, targets: str) -> subprocess.CompletedProcess:
    source = tmp_path / "RenderStages.btrc"
    source.write_text(RENDER_PROGRAM, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--gpu-target",
            targets,
            "-o",
            str(tmp_path / "out.c"),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def test_d34_fires_when_ptx_is_the_only_target(tmp_path):
    compiled = _compile(tmp_path, "ptx")
    assert compiled.returncode != 0
    assert re.search(r"--gpu-target ptx: '(placeCorner|colorCorner)' " + re.escape(D34_SUFFIX), compiled.stderr), (
        compiled.stderr
    )


def test_d34_is_silent_when_another_target_is_selected(tmp_path):
    compiled = _compile(tmp_path, "spirv,ptx")
    assert compiled.returncode == 0, compiled.stderr
    assert D34_SUFFIX not in compiled.stderr
    # Neither render stage has a PTX payload.
    assert "__ptx[]" not in (tmp_path / "out.c").read_text(encoding="utf-8")
