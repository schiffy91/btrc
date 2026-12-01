"""Every CPU runtime helper of the built-in GPU values agrees with a float32 reference.

docs/design/gpu-native.md 9.1: the helpers ``__btrc_gpu_<name>_<type>`` of
``src/runtime/core/gpu.c`` (sections 2.3 and 2.4 on the CPU) are compiled as
strict C11, called on fixed inputs, and each result is compared with a Python
model that rounds to float32 (``struct``) after every operation, in the order
the helper performs it. Operations C rounds correctly are compared bit for
bit; libm's transcendental functions within two units in the last place.
"""

from __future__ import annotations

import math
import re
import struct
import subprocess
from pathlib import Path

import pytest

from src.compiler.python.gpu.catalog import GpuCatalog, GpuType
from src.compiler.python.gpu.generated import GPU_FUNCTION_ROWS
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS, requires_host_c_compiler

CATALOG = GpuCatalog.shared()
RUNTIME = RuntimeHelperCatalog()
SIGNATURE = re.compile(r"static inline (?P<returns>[\w ]+?\*?) (?P<name>__btrc_gpu_\w+)\((?P<params>[^)]*)\) \{")
TRANSCENDENTAL = frozenset(
    {"exp", "exp2", "log", "log2", "pow", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh"}
)
VALUE_NAMES = {CATALOG.cpu_c_type(name): name for name in ("Float2", "Float3", "Float4", "Int2", "Int3", "Int4")} | {
    CATALOG.cpu_c_type(name): name for name in ("UInt2", "UInt3", "UInt4", "Matrix3x3", "Matrix4x4")
}
SCALARS = {"float": "f32", "int32_t": "i32", "uint32_t": "u32", "int": "i32", "bool": "bool", "int64_t": "i64"}


def f32(value: float) -> float:
    """Round a double to the nearest float32."""
    try:
        return struct.unpack("<f", struct.pack("<f", value))[0]
    except OverflowError:
        return math.copysign(math.inf, value)


def bits(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


def wrap(value: int, scalar: str) -> int:
    value &= 0xFFFFFFFF
    return value - (1 << 32) if scalar == "i32" and value >= 1 << 31 else value


def signed_zero(result: float, operand: float) -> float:
    """floor, ceil, trunc and round keep the operand's sign on a zero result, as C's do."""
    return math.copysign(result, operand) if result == 0 else result


# ---- float32 models, one operation per rounding, as gpu.c computes them ----


def fmin(a, b):
    return b if a != a else a if b != b else min(a, b)


def fmax(a, b):
    return b if a != a else a if b != b else max(a, b)


SCALAR_FLOAT = {
    "abs": lambda a: abs(a),
    "floor": lambda a: signed_zero(float(math.floor(a)), a),
    "ceil": lambda a: signed_zero(float(math.ceil(a)), a),
    "round": lambda a: signed_zero(float(math.floor(abs(a) + 0.5)), 1.0) * (1.0 if a >= 0 else -1.0),
    "trunc": lambda a: signed_zero(float(math.trunc(a)), a),
    "sqrt": lambda a: f32(math.sqrt(a)),
    "exp": lambda a: f32(math.exp(a)),
    "exp2": lambda a: f32(2.0**a),
    "log": lambda a: f32(math.log(a)),
    "log2": lambda a: f32(math.log2(a)),
    "sin": lambda a: f32(math.sin(a)),
    "cos": lambda a: f32(math.cos(a)),
    "tan": lambda a: f32(math.tan(a)),
    "asin": lambda a: f32(math.asin(a)),
    "acos": lambda a: f32(math.acos(a)),
    "atan": lambda a: f32(math.atan(a)),
    "sinh": lambda a: f32(math.sinh(a)),
    "cosh": lambda a: f32(math.cosh(a)),
    "tanh": lambda a: f32(math.tanh(a)),
    "saturate": lambda a: fmin(fmax(a, 0.0), 1.0),
    "sign": lambda a: 1.0 if a > 0 else (-1.0 if a < 0 else 0.0),
    "fract": lambda a: f32(a - signed_zero(float(math.floor(a)), a)),
    "inverseSqrt": lambda a: f32(1.0 / f32(math.sqrt(a))),
    "min": fmin,
    "max": fmax,
    "pow": lambda a, b: f32(math.pow(a, b)),
    "atan2": lambda a, b: f32(math.atan2(a, b)),
    "step": lambda edge, x: 0.0 if x < edge else 1.0,
    "clamp": lambda x, low, high: fmin(fmax(x, low), high),
    "mix": lambda a, b, t: f32(a + f32(f32(b - a) * t)),
    "fma": lambda a, b, c: f32(math.fma(a, b, c)),
}


def smoothstep(low, high, x):
    ratio = f32(f32(x - low) / f32(high - low))
    t = fmin(fmax(ratio, 0.0), 1.0)
    return f32(f32(t * t) * f32(3.0 - f32(2.0 * t)))


SCALAR_FLOAT["smoothstep"] = smoothstep


def scalar_integer(function: str, scalar: str, *args: int) -> int:
    a = args[0]
    if function == "abs":
        return wrap(-a, scalar) if a < 0 else a
    if function == "min":
        return min(args)
    if function == "max":
        return max(args)
    if function == "clamp":
        raised = a if a > args[1] else args[1]
        return raised if raised < args[2] else args[2]
    if function == "sign":
        return 1 if a > 0 else (-1 if a < 0 else 0)
    word = a & 0xFFFFFFFF
    if function == "countOneBits":
        return bin(word).count("1")
    if function == "reverseBits":
        return wrap(int(f"{word:032b}"[::-1], 2), scalar)
    raise AssertionError(function)


def integer_binary(op: str, scalar: str, a: int, b: int) -> int:
    if op in ("add", "sub", "mul"):
        return wrap({"add": a + b, "sub": a - b, "mul": a * b}[op], scalar)
    if op == "div":
        if b == 0:
            return 0
        if scalar == "i32" and a == -(1 << 31) and b == -1:
            return a
        quotient = abs(a) // abs(b)
        return quotient if (a < 0) == (b < 0) else -quotient
    if op == "rem":
        if b == 0 or (scalar == "i32" and a == -(1 << 31) and b == -1):
            return 0
        return a - integer_binary("div", scalar, a, b) * b
    if op in ("and", "or", "xor"):
        result = {"and": a & b, "or": a | b, "xor": a ^ b}[op]
        return wrap(result, scalar)
    shift = (b & 0xFFFFFFFF) & 31
    if op == "shl":
        return wrap((a & 0xFFFFFFFF) << shift, scalar)
    return a >> shift if scalar == "i32" else (a & 0xFFFFFFFF) >> shift


def float_binary(op: str, a: float, b: float) -> float:
    return f32({"add": a + b, "sub": a - b, "mul": a * b}[op]) if op != "div" else f32(a / b)


def dot(a: list[float], b: list[float]) -> float:
    total = f32(a[0] * b[0])
    for x, y in zip(a[1:], b[1:], strict=True):
        total = f32(total + f32(x * y))
    return total


def determinant(columns: list[list[float]], used: list[int], rows: list[int]) -> float:
    if len(used) == 2:
        a = f32(columns[used[0]][rows[0]] * columns[used[1]][rows[1]])
        b = f32(columns[used[1]][rows[0]] * columns[used[0]][rows[1]])
        return f32(a - b)
    total = None
    for index, column in enumerate(used):
        minor = determinant(columns, [other for other in used if other != column], rows[1:])
        term = f32(columns[column][rows[0]] * minor)
        total = term if total is None else f32(total - term if index % 2 else total + term)
    return total


def float16_bits(value: float) -> int:
    try:
        return struct.unpack("<H", struct.pack("<e", value))[0]
    except OverflowError:
        return 0xFC00 if value < 0 else 0x7C00


def bfloat16_bits(value: float) -> int:
    word = bits(value)
    high = word >> 16
    nearest = ((word + (high & 1) + 32767) & 0xFFFFFFFF) >> 16
    return high | 64 if value != value else nearest


# ---- values and their C spelling -------------------------------------------------


class Value:
    """A helper operand or result: a scalar, a vector's components or a matrix's columns."""

    def __init__(self, c_type: str) -> None:
        self.c_type = c_type
        if c_type in VALUE_NAMES:
            self.gpu = CATALOG.value_type(VALUE_NAMES[c_type])
        elif c_type in ("btrc_Float16", "btrc_BFloat16"):
            self.gpu = GpuType("scalar", "u16")
        else:
            self.gpu = GpuType("scalar", SCALARS[c_type])

    @property
    def scalar(self) -> str:
        return self.gpu.scalar

    def literal(self, value) -> str:
        if self.gpu.kind == "matrix":
            return "{{" + ", ".join(Value.vector_literal(column, "f32") for column in value) + "}}"
        if self.gpu.kind == "vector":
            return Value.vector_literal(value, self.scalar)
        if self.c_type in ("btrc_Float16", "btrc_BFloat16"):
            return f"{{{value}u}}"
        return Value.scalar_literal(value, self.scalar)

    @staticmethod
    def vector_literal(components, scalar: str) -> str:
        return "{" + ", ".join(Value.scalar_literal(component, scalar) for component in components) + "}"

    @staticmethod
    def scalar_literal(value, scalar: str) -> str:
        if scalar == "f32":
            return f"{float(value).hex()}f"
        if scalar == "bool":
            return "true" if value else "false"
        if scalar == "u32":
            return f"{value}u"
        return f"({value})" if value != -(1 << 31) else "INT32_MIN"

    def tokens(self, value) -> list[str]:
        """Comparable result tokens: float bits, integers in decimal, bools as 0/1."""
        if self.gpu.kind == "matrix":
            return [token for column in value for token in Value.scalar_tokens(column, "f32")]
        if self.gpu.kind == "vector":
            return Value.scalar_tokens(value, self.scalar)
        if self.c_type in ("btrc_Float16", "btrc_BFloat16"):
            return [str(value)]
        return Value.scalar_tokens([value], self.scalar)

    @staticmethod
    def scalar_tokens(components, scalar: str) -> list[str]:
        if scalar == "f32":
            return [f"{bits(component):08x}" for component in components]
        if scalar == "bool":
            return [str(int(bool(component))) for component in components]
        return [str(component) for component in components]

    def printer(self, expression: str) -> str:
        """C statements printing a result of this type."""
        if self.gpu.kind == "matrix":
            parts = [
                f"{expression}.columns[{column}].{'xyzw'[row]}"
                for column in range(self.gpu.columns)
                for row in range(self.gpu.rows)
            ]
            return "".join(Value.print_scalar(part, "f32") for part in parts)
        if self.gpu.kind == "vector":
            return "".join(
                Value.print_scalar(f"{expression}.{letter}", self.scalar) for letter in "xyzw"[: self.gpu.rows]
            )
        if self.c_type in ("btrc_Float16", "btrc_BFloat16"):
            return f'printf(" %u", (unsigned){expression}.bits);'
        return Value.print_scalar(expression, self.scalar)

    @staticmethod
    def print_scalar(expression: str, scalar: str) -> str:
        if scalar == "f32":
            return f'{{ float value_ = {expression}; uint32_t word_; memcpy(&word_, &value_, 4); printf(" %08x", (unsigned)word_); }}'
        if scalar == "bool":
            return f'printf(" %d", (int)({expression}));'
        if scalar == "u32":
            return f'printf(" %u", (unsigned)({expression}));'
        return f'printf(" %d", (int)({expression}));'


# Every float operand is a float32 value, as its C literal is.
FLOATS = [f32(value) for value in (1.5, -2.25, 0.375, 3.0, -0.625, 7.5, 0.1)]
POSITIVE = [f32(value) for value in (1.5, 0.25, 4.0, 9.0, 0.7, 2.0, 100.0)]
UNIT = [f32(value) for value in (0.5, -0.25, 0.75, -0.9, 0.0625, 0.3, -0.6)]
INTS = [7, -9, 12, 0, -(1 << 31), 3, -1]
DIVISORS = [3, 4, 0, -1, -1, 5, 2]
UINTS = [5, 0, 4294967295, 12, 7, 1, 2147483648]
UDIVISORS = [3, 0, 2, 5, 4, 7, 1]
SHIFTS = [1, 33, 0, 31, 2, 5, 64]


def pool(scalar: str, function: str, position: int):
    if scalar == "f32":
        if function in ("sqrt", "log", "log2", "inverseSqrt", "pow") or (function == "convert_to_uint"):
            return POSITIVE
        if function in ("asin", "acos"):
            return UNIT
        return FLOATS
    if scalar == "u32":
        if function in ("div", "rem") and position == 1:
            return UDIVISORS
        return SHIFTS if function in ("shl", "shr") and position == 1 else UINTS
    if function in ("div", "rem") and position == 1:
        return DIVISORS
    return SHIFTS if function in ("shl", "shr") and position == 1 else INTS


def sample(value: Value, function: str, position: int, case: int):
    """The case-th operand of a parameter, from a fixed pool."""
    choose = lambda offset: pool(value.scalar if value.gpu.kind != "matrix" else "f32", function, position)[  # noqa: E731
        (case + offset * 3 + position) % 7
    ]
    if value.gpu.kind == "matrix":
        return [[choose(column * 4 + row) for row in range(value.gpu.rows)] for column in range(value.gpu.columns)]
    if value.gpu.kind == "vector":
        return [choose(component) for component in range(value.gpu.rows)]
    if value.c_type == "btrc_Float16":
        return [0x3E00, 0xC100, 0x0001, 0x7BFF, 0x3555, 0x8400, 0x3C00][case]
    if value.c_type == "btrc_BFloat16":
        return [0x3FC0, 0xC010, 0x0001, 0x7F7F, 0x3EAA, 0x8080, 0x3F80][case]
    return choose(0)


# ---- the reference of one helper on one set of operands -------------------------


def component_wise(gpu: GpuType, function, *operands):
    if gpu.kind == "vector":
        return [function(*parts) for parts in zip(*operands, strict=True)]
    return function(*operands)


def reference(name: str, params: list[Value], returns: Value, operands: list):
    """What the helper ``name`` returns for ``operands``, computed in float32 steps."""
    for prefix, to_float in (("__btrc_gpu_to_float_", True), ("__btrc_gpu_from_float_", False)):
        if name.startswith(prefix):
            storage = name[len(prefix) :]
            if to_float:
                half = operands[0]
                if storage == "Float16":
                    return struct.unpack("<e", struct.pack("<H", half))[0]
                return struct.unpack("<f", struct.pack("<I", half << 16))[0]
            return float16_bits(operands[0]) if storage == "Float16" else bfloat16_bits(operands[0])
    if name.startswith("__btrc_gpu_convert_"):
        target = Value(returns.c_type)
        caster = (lambda v: float(v)) if target.scalar == "f32" else (lambda v: wrap(int(v), target.scalar))
        return [caster(component) for component in operands[0]]
    operation, _, type_name = name[len("__btrc_gpu_") :].rpartition("_")
    gpu = CATALOG.value_type(type_name) if type_name not in ("float", "int", "uint") else None
    gpu = gpu or GpuType("scalar", {"float": "f32", "int": "i32", "uint": "u32"}[type_name])
    scalar = gpu.scalar
    if operation == "uintBitsToFloat":
        return struct.unpack("<f", struct.pack("<I", operands[0]))[0]
    if operation == "floatBitsToUint":
        return bits(operands[0])
    if operation == "pack4x8unorm":
        packed = 0
        for index, lane in enumerate(operands[0]):
            clamped = (lane if lane < 1.0 else 1.0) if lane > 0.0 else 0.0
            byte_val = math.floor(f32(f32(clamped * 255.0) + 0.5))
            packed |= (byte_val & 0xFF) << (index * 8)
        return packed
    if operation == "unpack4x8unorm":
        word = operands[0]
        return [f32(float((word >> (index * 8)) & 0xFF) / 255.0) for index in range(4)]
    if gpu.kind == "matrix":
        return matrix_reference(operation, gpu, operands)
    if operation in ("make", "splat"):
        return list(operands) if operation == "make" else [operands[0]] * gpu.rows
    if operation.startswith("concat"):
        flat = []
        for operand in operands:
            flat.extend(operand if isinstance(operand, list) else [operand])
        return flat
    if operation.startswith("swizzle"):
        vector, *selectors = operands
        return [vector[selector] if 0 <= selector < len(vector) else 0 for selector in selectors]
    if operation in ("get", "at"):
        vector, index = operands
        zero = 0.0 if scalar == "f32" else 0
        return vector[index] if 0 <= index < len(vector) else zero
    if operation == "eq":
        return all(x == y for x, y in zip(*operands, strict=True))
    if operation == "neg":
        return [-x if scalar == "f32" else wrap(-x, scalar) for x in operands[0]]
    if operation == "not":
        return [wrap(~x, scalar) for x in operands[0]]
    if operation in ("add", "sub", "mul", "div", "rem", "and", "or", "xor", "shl", "shr"):
        if scalar == "f32":
            return [float_binary(operation, x, y) for x, y in zip(*operands, strict=True)]
        return [integer_binary(operation, scalar, x, y) for x, y in zip(*operands, strict=True)]
    if operation in ("dot", "length", "distance", "normalize", "reflect", "cross", "isNan", "isInf"):
        return geometry_reference(operation, gpu, operands)
    if scalar == "f32":
        return component_wise(gpu, SCALAR_FLOAT[operation], *operands)
    return component_wise(gpu, lambda *parts: scalar_integer(operation, scalar, *parts), *operands)


def geometry_reference(operation: str, gpu: GpuType, operands: list):
    if operation == "isNan":
        return operands[0] != operands[0]
    if operation == "isInf":
        return abs(operands[0]) > 3.4028234663852886e38
    if gpu.kind == "scalar":
        a = operands[0]
        if operation == "dot":
            return f32(a * operands[1])
        if operation == "length":
            return abs(a)
        if operation == "distance":
            return abs(f32(a - operands[1]))
        if operation == "normalize":
            return SCALAR_FLOAT["sign"](a)
        b = operands[1]
        return f32(a - f32(f32(f32(2.0 * b) * b) * a))
    if operation == "dot":
        return dot(*operands)
    if operation == "length":
        return f32(math.sqrt(dot(operands[0], operands[0])))
    if operation == "distance":
        difference = [f32(x - y) for x, y in zip(*operands, strict=True)]
        return f32(math.sqrt(dot(difference, difference)))
    if operation == "normalize":
        length = f32(math.sqrt(dot(operands[0], operands[0])))
        return [f32(component / length) for component in operands[0]]
    if operation == "reflect":
        incident, normal = operands
        twice = f32(2.0 * dot(normal, incident))
        return [f32(i - f32(twice * n)) for i, n in zip(incident, normal, strict=True)]
    a, b = operands
    return [
        f32(f32(a[1] * b[2]) - f32(a[2] * b[1])),
        f32(f32(a[2] * b[0]) - f32(a[0] * b[2])),
        f32(f32(a[0] * b[1]) - f32(a[1] * b[0])),
    ]


def matrix_reference(operation: str, gpu: GpuType, operands: list):
    size = gpu.columns
    if operation in ("add", "sub"):
        return [
            [float_binary(operation, x, y) for x, y in zip(*columns, strict=True)]
            for columns in zip(*operands, strict=True)
        ]
    if operation == "mul":
        a, b = operands
        return [[dot([a[k][row] for k in range(size)], b[column]) for row in range(size)] for column in range(size)]
    if operation == "mulvec":
        m, v = operands
        return [dot([m[k][row] for k in range(size)], v) for row in range(size)]
    if operation == "vecmul":
        v, m = operands
        return [dot(v, m[column]) for column in range(size)]
    if operation == "scale":
        m, s = operands
        return [[f32(x * s) for x in column] for column in m]
    if operation == "make":
        return list(operands)
    if operation == "splat":
        return [[operands[0] if row == column else 0.0 for row in range(size)] for column in range(size)]
    if operation in ("get", "at"):
        m, column = operands
        return m[column] if 0 <= column < size else [0.0] * size
    if operation == "transpose":
        return [[operands[0][row][column] for row in range(size)] for column in range(size)]
    if operation == "determinant":
        return determinant(operands[0], list(range(size)), list(range(size)))
    if operation == "resize":
        return [column[:3] for column in operands[0][:3]]
    raise AssertionError(operation)


# ---- the C harness -------------------------------------------------------------------


def helpers() -> list[tuple[str, list[Value], Value, bool]]:
    """Every CPU value helper with its parameters, result type, and whether it takes a storage pointer."""
    found = []
    for definition in RUNTIME.definitions_in_category("gpu"):
        match = SIGNATURE.search(definition.c_source)
        if match is None:
            continue
        name = match.group("name")
        if name != definition.name or name in ("__btrc_gpu_index_check", "__btrc_gpu_require_element_size"):
            continue
        returns = match.group("returns").strip()
        pointer = returns.endswith("*")
        params = [part.rsplit(" ", 1)[0].strip() for part in match.group("params").split(", ")]
        storage_receiver = bool(params) and params[0].endswith("*")
        params = [param.rstrip("*").strip() for param in params]
        found.append((name, [Value(param) for param in params], Value(returns.rstrip("*").strip()), storage_receiver))
        assert pointer == storage_receiver, name
    return found


HELPERS = helpers()
CASES = 7


def selectors(name: str, case: int) -> list[int] | None:
    match = re.match(r"__btrc_gpu_swizzle(\d)_\w+?(\d)$", name)
    if match is None:
        return None
    width, source = int(match.group(1)), int(match.group(2))
    return [(case + offset) % source for offset in range(width)]


def operands_for(name: str, params: list[Value], case: int) -> list:
    function = name[len("__btrc_gpu_") :].rpartition("_")[0]
    if name.startswith("__btrc_gpu_convert_") and Value(params[0].c_type).scalar == "f32":
        target = name[len("__btrc_gpu_convert_") :].split("_")[0]
        function = "convert_to_uint" if target.startswith("UInt") else "convert"
    chosen = selectors(name, case)
    if chosen is not None:
        return [sample(params[0], function, 0, case), *chosen]
    operands = [sample(param, function, position, case) for position, param in enumerate(params)]
    if function in ("get", "at"):
        operands[1] = [0, 1, 2, 3, -1, 4, 9][case]
    return operands


def harness() -> tuple[str, dict[str, list[list[str]]], set[str]]:
    lines = []
    expected: dict[str, list[list[str]]] = {}
    for name, params, returns, storage_receiver in HELPERS:
        expected[name] = []
        for case in range(CASES):
            operands = operands_for(name, params, case)
            declarations = []
            arguments = []
            for position, (param, operand) in enumerate(zip(params, operands, strict=True)):
                declarations.append(f"{param.c_type} a{position} = {param.literal(operand)};")
                arguments.append(f"&a{position}" if position == 0 and storage_receiver else f"a{position}")
            call = f"{name}({', '.join(arguments)})"
            if storage_receiver:
                call = f"*{call}"
            result_declaration = f"{returns.c_type} r = {call};"
            lines.append(
                "{ "
                + " ".join(declarations)
                + f' {result_declaration} printf("{name}"); {returns.printer("r")} printf("\\n"); }}'
            )
            expected[name].append(returns.tokens(reference(name, params, returns, operands)))
    names = {name for name, *_ in HELPERS}
    sources = "\n".join(definition.c_source for definition in RUNTIME.definitions_for(names))
    program = (
        "#include <stdint.h>\n#include <stdbool.h>\n#include <stdio.h>\n#include <string.h>\n"
        "#include <float.h>\n#include <math.h>\n"
        f"{sources}\nint main(void) {{\n" + "\n".join(lines) + "\nreturn 0;\n}\n"
    )
    return program, expected, names


def within_ulps(expected: str, actual: str, ulps: int) -> bool:
    def ordered(token: str) -> int:
        word = int(token, 16)
        return (1 << 31) - (word & 0x7FFFFFFF) if word & 0x80000000 else (1 << 31) + word

    return abs(ordered(expected) - ordered(actual)) <= ulps


def test_every_cpu_value_helper_is_covered() -> None:
    covered = {name for name, *_ in HELPERS}
    declared = {
        definition.name
        for definition in RUNTIME.definitions_in_category("gpu")
        if definition.name
        not in (
            "__btrc_gpu_index_check",
            "__btrc_gpu_require_element_size",
            "__btrc_gpu_value_types",
        )
    }
    assert covered == declared
    for row in GPU_FUNCTION_ROWS:
        if row.op not in ("builtin", "bitcast"):
            continue
        assert any(name.startswith(f"__btrc_gpu_{row.name}_") for name in covered), row.name


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler_path", HOST_C_COMPILERS)
def test_cpu_value_helpers_match_the_float32_reference(c_compiler_path: str, tmp_path: Path) -> None:
    program, expected, _ = harness()
    source = tmp_path / "helpers.c"
    binary = tmp_path / "helpers"
    source.write_text(program, encoding="utf-8")
    subprocess.run(
        [
            c_compiler_path,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O1",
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
    output = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT).stdout
    actual: dict[str, list[list[str]]] = {}
    for line in output.splitlines():
        name, *tokens = line.split()
        actual.setdefault(name, []).append(tokens)
    mismatches = []
    for name, cases in expected.items():
        operation = name[len("__btrc_gpu_") :].rpartition("_")[0]
        ulps = 2 if operation in TRANSCENDENTAL else 0
        for case, (want, got) in enumerate(zip(cases, actual.get(name, []), strict=True)):
            agree = want == got or (
                ulps and len(want) == len(got) and all(within_ulps(w, g, ulps) for w, g in zip(want, got, strict=True))
            )
            if not agree:
                mismatches.append(f"{name} case {case}: expected {want}, got {got}")
    assert not mismatches, "\n".join(mismatches[:40])
