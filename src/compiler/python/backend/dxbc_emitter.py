"""Stage 6: a DXBC container (shader model 5.0) for one entry point of an IRGpuModule.

Direct3D 12 takes DXBC for shader models up to 5.1 as well as DXIL, and
checks only the container's checksum on DXBC, which this emitter computes,
so no Windows tool takes part (docs/design/gpu-d3d12.md). The emitter
formats and decides nothing (docs/design/gpu-native.md, section 4): every
value of the IR becomes temporary registers, every reference becomes an
address in a raw buffer, a register range or an indexable temporary, and
every structured region becomes the DXBC region of the same shape.

Resources follow the binding slots: slot ``s`` of a stage is ``t{s}`` for
the uniform block, a read-only buffer and a texture, ``u{s}`` for a writable
buffer and a storage texture, and ``s{s}`` for a sampler; a sampled texture
at ``s`` has its sampler at ``s{s + 1}``. Buffers and the uniform block are
raw (byte-addressed) views. ``cb0`` holds the driver's root constants: the
vertex and instance bases in ``cb0[0].xy`` and specialization value ``i`` in
``cb0[1 + i / 4]``, component ``i % 4``. The vertex output and the pixel
input put the position in register 0 and the varying at location ``n`` in
register ``n + 1``, semantic ``TEXCOORD{n}``; color target ``n`` is ``o{n}``.

``GpuDxbcEmitter`` in ``src/compiler/btrc/ir/gpu/Dxbc.btrc`` is the same
emitter, function for function; the two must produce identical words.
"""

from __future__ import annotations

import struct
from typing import ClassVar

from src.compiler.python.gpu.catalog import GpuCatalog, GpuEmissionError
from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuEntry,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuInterfaceField,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuOp,
    IRGpuResource,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuStage,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)


class DxbcOperand:
    """One operand of one DXBC instruction, before it is encoded."""

    def __init__(self, kind: int, components: int = 0, mode: int = 0, bits: int = 0) -> None:
        self.kind = kind
        self.components = components  # 0, 1 or 4
        self.mode = mode  # 0 mask, 1 swizzle, 2 select one
        self.bits = bits
        self.indices: list[int] = []
        self.relative: list[DxbcOperand | None] = []
        self.modifier = 0  # 1 negate, 2 absolute value, 3 both
        self.values: list[int] = []
        # A temporary register numbered for the whole program, not the function.
        self.fixed = False

    def index(self, value: int, relative: DxbcOperand | None = None) -> DxbcOperand:
        self.indices.append(value)
        self.relative.append(relative)
        return self

    def copy(self) -> DxbcOperand:
        """An operand equal to this one that can be changed without changing it."""
        twin = DxbcOperand(self.kind, self.components, self.mode, self.bits)
        twin.indices = list(self.indices)
        twin.relative = list(self.relative)
        twin.modifier = self.modifier
        twin.values = list(self.values)
        twin.fixed = self.fixed
        return twin


class DxbcInstruction:
    """One instruction: its opcode token's type and control bits, its operands and any literal words."""

    def __init__(self, opcode: int, controls: int, operands: list[DxbcOperand], words: list[int]) -> None:
        self.opcode = opcode
        self.controls = controls
        self.operands = operands
        self.words = words


class DxbcValue:
    """The registers of one IR value, or the literal of a scalar constant.

    ``parts`` holds one ``(register, components)`` pair per register the
    value spans, in the register layout of its type. ``owned`` is what the
    value frees when its last use is past.
    """

    def __init__(self, type: IRGpuType | None) -> None:
        self.type = type
        self.parts: list[tuple[int, int]] = []
        self.owned: list[int] = []
        self.literal = -1  # the 32 bits of a scalar constant, else -1


class DxbcReference:
    """Storage a ``ref.*`` value denotes.

    ``space`` is "local" (temporary registers), "indexed" (an indexable
    temporary), "buffer", "uniform" or "shared". A local has its registers in
    ``parts``; an indexed local has its ``array`` number and a register
    offset; memory has a byte offset. ``dynamic`` is a register whose ``.x``
    adds to the offset, -1 when none. ``component`` selects one scalar of a
    vector, -1 for the whole value; ``dynamic_component`` a register that
    selects it at run time.
    """

    def __init__(self, space: str, type: IRGpuType | None) -> None:
        self.space = space
        self.type = type
        self.parts: list[tuple[int, int]] = []
        self.array = 0
        self.slot = 0
        self.offset = 0
        self.dynamic = -1
        self.component = -1
        self.dynamic_component = -1
        self.owned: list[int] = []


class DxbcChecksum:
    """The DXBC container hash: MD5 over the bytes after the hash field, with its own final block."""

    _SHIFTS: ClassVar[tuple[int, ...]] = (
        7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
        5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
        4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
        6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
    )  # fmt: skip

    @classmethod
    def _constant(cls, index: int) -> int:
        """floor(|sin(index + 1)| * 2^32), the MD5 table, from its fixed bit patterns."""
        return cls._TABLE[index]

    _TABLE: ClassVar[tuple[int, ...]] = (
        0xD76AA478, 0xE8C7B756, 0x242070DB, 0xC1BDCEEE, 0xF57C0FAF, 0x4787C62A, 0xA8304613, 0xFD469501,
        0x698098D8, 0x8B44F7AF, 0xFFFF5BB1, 0x895CD7BE, 0x6B901122, 0xFD987193, 0xA679438E, 0x49B40821,
        0xF61E2562, 0xC040B340, 0x265E5A51, 0xE9B6C7AA, 0xD62F105D, 0x02441453, 0xD8A1E681, 0xE7D3FBC8,
        0x21E1CDE6, 0xC33707D6, 0xF4D50D87, 0x455A14ED, 0xA9E3E905, 0xFCEFA3F8, 0x676F02D9, 0x8D2A4C8A,
        0xFFFA3942, 0x8771F681, 0x6D9D6122, 0xFDE5380C, 0xA4BEEA44, 0x4BDECFA9, 0xF6BB4B60, 0xBEBFBC70,
        0x289B7EC6, 0xEAA127FA, 0xD4EF3085, 0x04881D05, 0xD9D4D039, 0xE6DB99E5, 0x1FA27CF8, 0xC4AC5665,
        0xF4292244, 0x432AFF97, 0xAB9423A7, 0xFC93A039, 0x655B59C3, 0x8F0CCC92, 0xFFEFF47D, 0x85845DD1,
        0x6FA87E4F, 0xFE2CE6E0, 0xA3014314, 0x4E0811A1, 0xF7537E82, 0xBD3AF235, 0x2AD7D2BB, 0xEB86D391,
    )  # fmt: skip

    @classmethod
    def _transform(cls, state: list[int], block: list[int]) -> None:
        a, b, c, d = state[0], state[1], state[2], state[3]
        for index in range(64):
            if index < 16:
                f = (b & c) | (~b & d)
                g = index
            elif index < 32:
                f = (d & b) | (~d & c)
                g = (5 * index + 1) % 16
            elif index < 48:
                f = b ^ c ^ d
                g = (3 * index + 5) % 16
            else:
                f = c ^ (b | ~d)
                g = (7 * index) % 16
            f = (f + a + cls._constant(index) + block[g]) & 0xFFFFFFFF
            a = d
            d = c
            c = b
            shift = cls._SHIFTS[index]
            b = (b + (((f << shift) | (f >> (32 - shift))) & 0xFFFFFFFF)) & 0xFFFFFFFF
        state[0] = (state[0] + a) & 0xFFFFFFFF
        state[1] = (state[1] + b) & 0xFFFFFFFF
        state[2] = (state[2] + c) & 0xFFFFFFFF
        state[3] = (state[3] + d) & 0xFFFFFFFF

    @classmethod
    def _words(cls, data: bytes, start: int) -> list[int]:
        return [int.from_bytes(data[start + 4 * index : start + 4 * index + 4], "little") for index in range(16)]

    @classmethod
    def compute(cls, container: bytes) -> list[int]:
        """The four hash words of a container whose hash field is to be filled."""
        data = container[20:]
        length = len(data)
        state = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]
        full = length // 64 * 64
        for start in range(0, full, 64):
            cls._transform(state, cls._words(data, start))
        tail = bytearray(data[full:])
        bits = (length * 8) & 0xFFFFFFFF
        count = len(tail)
        if count >= 56:
            block = bytes(tail + b"\x80" + bytes(63 - count))
            cls._transform(state, cls._words(block, 0))
            last = bytearray(64)
        else:
            # The bit count leads the final block and the tail follows it.
            last = bytearray(4) + tail + b"\x80" + bytes(59 - count)
        last[0:4] = bits.to_bytes(4, "little")
        last[60:64] = (((length * 8) >> 2 | 1) & 0xFFFFFFFF).to_bytes(4, "little")
        cls._transform(state, cls._words(bytes(last), 0))
        return state


class DxbcEmitter:
    """Formats one ``IRGpuEntry`` as a DXBC container of 32-bit words."""

    # Opcode types (d3d11TokenizedProgramFormat.hpp).
    ADD = 0
    AND = 1
    BREAK = 2
    CALL = 4
    CASE = 6
    CONTINUE = 7
    DEFAULT = 10
    DISCARD = 13
    DIV = 14
    ELSE = 18
    ENDIF = 21
    ENDLOOP = 22
    ENDSWITCH = 23
    EQ = 24
    EXP = 25
    FRC = 26
    FTOI = 27
    FTOU = 28
    GE = 29
    IADD = 30
    IF = 31
    IEQ = 32
    IGE = 33
    ILT = 34
    IMAD = 35
    IMAX = 36
    IMIN = 37
    IMUL = 38
    INE = 39
    INEG = 40
    ISHL = 41
    ISHR = 42
    ITOF = 43
    LABEL = 44
    LD = 45
    LOG = 47
    LOOP = 48
    LT = 49
    MAD = 50
    MIN = 51
    MAX = 52
    MOV = 54
    MOVC = 55
    MUL = 56
    NE = 57
    NOT = 59
    OR = 60
    RESINFO = 61
    RET = 62
    ROUND_NE = 64
    ROUND_NI = 65
    ROUND_PI = 66
    ROUND_Z = 67
    RSQ = 68
    SAMPLE = 69
    SAMPLE_L = 72
    SQRT = 75
    SWITCH = 76
    SINCOS = 77
    UDIV = 78
    ULT = 79
    UGE = 80
    UMAX = 83
    UMIN = 84
    USHR = 85
    UTOF = 86
    XOR = 87
    DCL_RESOURCE = 88
    DCL_CONSTANT_BUFFER = 89
    DCL_SAMPLER = 90
    DCL_INPUT = 95
    DCL_INPUT_SGV = 96
    DCL_INPUT_PS = 98
    DCL_INPUT_PS_SIV = 100
    DCL_OUTPUT = 101
    DCL_OUTPUT_SIV = 103
    DCL_TEMPS = 104
    DCL_INDEXABLE_TEMP = 105
    COUNTBITS = 134
    UBFE = 138
    BFREV = 141
    DCL_THREAD_GROUP = 155
    DCL_UAV_TYPED = 156
    DCL_UAV_RAW = 157
    DCL_TGSM_RAW = 159
    DCL_RESOURCE_RAW = 161
    LD_UAV_TYPED = 163
    STORE_UAV_TYPED = 164
    LD_RAW = 165
    STORE_RAW = 166
    IMM_ATOMIC_IADD = 180
    IMM_ATOMIC_AND = 181
    IMM_ATOMIC_OR = 182
    IMM_ATOMIC_XOR = 183
    IMM_ATOMIC_EXCH = 184
    IMM_ATOMIC_IMAX = 186
    IMM_ATOMIC_IMIN = 187
    IMM_ATOMIC_UMAX = 188
    IMM_ATOMIC_UMIN = 189
    SYNC = 190

    # Operand types.
    TEMP = 0
    INPUT = 1
    OUTPUT = 2
    INDEXABLE_TEMP = 3
    IMMEDIATE = 4
    SAMPLER = 6
    RESOURCE = 7
    CONSTANT_BUFFER = 8
    LABEL_OPERAND = 10
    NULL = 13
    UAV = 30
    SHARED = 31
    THREAD_ID = 32
    GROUP_ID = 33
    THREAD_ID_IN_GROUP = 34

    # Control bits of the opcode token.
    SATURATE = 1 << 13
    TEST_NONZERO = 1 << 18
    PRECISE_SHIFT = 19
    RESINFO_UINT = 2 << 11
    SYNC_GROUP_SHARED = (1 << 11) | (1 << 12)

    # Resource dimensions and return types of declarations.
    DIMENSION_TEXTURE2D = 3
    DIMENSION_TEXTURE3D = 5
    DIMENSION_TEXTURE2DARRAY = 8
    RETURN_SINT = 3
    RETURN_UINT = 4
    RETURN_FLOAT = 5

    # Interpolation modes and system values.
    INTERPOLATION_CONSTANT = 1
    INTERPOLATION_LINEAR = 2
    INTERPOLATION_LINEAR_NOPERSPECTIVE = 4
    NAME_POSITION = 1
    NAME_VERTEX_ID = 6
    NAME_INSTANCE_ID = 8
    NAME_TARGET = 64

    # Program types of the version token.
    PROGRAM_PIXEL = 0
    PROGRAM_VERTEX = 1
    PROGRAM_COMPUTE = 5

    IDENTITY = 0xE4  # the swizzle xyzw
    FLOAT_ONE = 0x3F800000
    TRUE = 0xFFFFFFFF

    _FLOATS: ClassVar[dict[str, int]] = {"inf": 0x7F800000, "-inf": 0xFF800000, "nan": 0x7FC00000}
    _STAGE_OPS: ClassVar[frozenset[IRGpuOp]] = frozenset(
        {IRGpuOp.BREAK, IRGpuOp.CONTINUE, IRGpuOp.SWITCH_BREAK, IRGpuOp.RETURN, IRGpuOp.DISCARD}
    )
    # The features DXBC shader model 5.0 cannot express, in the order a rejection names them.
    UNSUPPORTED: ClassVar[tuple[str, ...]] = ("STORAGE_8BIT", "INT64", "FLOAT16", "BFLOAT16", "STORAGE_16BIT")

    def __init__(self, module: IRGpuModule, entry: IRGpuEntry) -> None:
        self._module = module
        self._entry = entry
        self._catalog = GpuCatalog.shared()
        self._structs: dict[str, IRGpuStruct] = {struct.name: struct for struct in module.structs}
        self._labels: dict[int, int] = {}
        self._parameters: dict[int, list[DxbcValue]] = {}
        self._returns: dict[int, DxbcValue] = {}
        self._bases: dict[int, int] = {}
        self._arrays: list[int] = []  # register count of each indexable temporary
        # Per function.
        self._function: IRGpuFunction = module.functions[entry.function_index]
        self._function_index = entry.function_index
        self._is_entry = False
        self._code: list[DxbcInstruction] = []
        self._free: list[int] = []
        self._next = 0
        self._values: list[DxbcValue | DxbcReference | None] = []
        self._last: list[int] = []
        self._locals: list[DxbcReference] = []
        self._previous: IRGpuOp | None = None
        self._inputs: dict[str, int] = {}
        self._uses_system = False

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> list[int]:
        return cls(module, entry)._emit_entry()

    @classmethod
    def rejection(cls, module: IRGpuModule, entry: IRGpuEntry) -> str | None:
        """Why DXBC cannot carry an entry, or None."""
        catalog = GpuCatalog.shared()
        for slot in entry.specializations:
            scalar = slot.type.scalar
            if scalar not in (IRGpuScalar.BOOL, IRGpuScalar.INT, IRGpuScalar.UINT, IRGpuScalar.FLOAT):
                return f"specialization parameter '{slot.name}' of '{entry.name}' is not a 32-bit scalar"
        for name in cls.UNSUPPORTED:
            if entry.required_features & catalog.feature_bit(name):
                return f"'{entry.name}' needs {name}, which shader model 5.0 does not have"
        return None

    # ------------------------------------------------------------------
    # Failures and types
    # ------------------------------------------------------------------

    def _fail(self, message: str) -> None:
        raise GpuEmissionError(f"DXBC emitter: {self._entry.name}: {message}")

    def _struct(self, name: str) -> IRGpuStruct:
        if name not in self._structs:
            self._fail("no struct named '" + name + "'")
        return self._structs[name]

    def _scalar_type(self, scalar: IRGpuScalar | None) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=scalar)

    def _element(self, type: IRGpuType | None) -> IRGpuType:
        """The type one index into an array, a matrix or a vector denotes."""
        if type is None:
            self._fail("an index has no base type")
            return IRGpuType()
        if type.kind is IRGpuTypeKind.ARRAY:
            return type.element
        if type.kind is IRGpuTypeKind.MATRIX:
            return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=type.scalar, rows=type.rows)
        return self._scalar_type(type.scalar)

    def _register_count(self, type: IRGpuType | None) -> int:
        if type is None or type.kind is IRGpuTypeKind.VOID:
            return 0
        if type.kind is IRGpuTypeKind.MATRIX:
            return type.columns
        if type.kind is IRGpuTypeKind.ARRAY:
            return type.length * self._register_count(type.element)
        if type.kind is IRGpuTypeKind.STRUCT:
            return sum(self._register_count(field.type) for field in self._struct(type.struct_name).fields)
        return 1

    def _widths(self, type: IRGpuType | None, widths: list[int]) -> None:
        """Appends the component count of each register of a type, in register order."""
        if type is None or type.kind is IRGpuTypeKind.VOID:
            return
        if type.kind is IRGpuTypeKind.VECTOR:
            widths.append(type.rows)
        elif type.kind is IRGpuTypeKind.MATRIX:
            widths.extend([type.rows] * type.columns)
        elif type.kind is IRGpuTypeKind.ARRAY:
            for _ in range(type.length):
                self._widths(type.element, widths)
        elif type.kind is IRGpuTypeKind.STRUCT:
            for field in self._struct(type.struct_name).fields:
                self._widths(field.type, widths)
        else:
            widths.append(1)

    def _byte_size(self, type: IRGpuType | None) -> int:
        """The C layout size of a type, which is also its array stride."""
        if type is None:
            return 0
        if type.kind is IRGpuTypeKind.SCALAR or type.kind is IRGpuTypeKind.ATOMIC:
            return self._catalog.scalar_row(type.scalar.value).size
        if type.kind is IRGpuTypeKind.VECTOR:
            return 8 if type.rows == 2 else 16
        if type.kind is IRGpuTypeKind.MATRIX:
            return 16 * type.columns
        if type.kind is IRGpuTypeKind.ARRAY:
            return type.length * self._byte_size(type.element)
        if type.kind is IRGpuTypeKind.STRUCT:
            return self._struct(type.struct_name).size
        return 0

    def _leaves(self, type: IRGpuType | None, offset: int, leaves: list[tuple[int, int]]) -> None:
        """Appends ``(byte offset, components)`` for each register of a type stored at ``offset``."""
        if type is None:
            return
        if type.kind is IRGpuTypeKind.VECTOR:
            leaves.append((offset, type.rows))
        elif type.kind is IRGpuTypeKind.MATRIX:
            for column in range(type.columns):
                leaves.append((offset + 16 * column, type.rows))
        elif type.kind is IRGpuTypeKind.ARRAY:
            stride = self._byte_size(type.element)
            for index in range(type.length):
                self._leaves(type.element, offset + index * stride, leaves)
        elif type.kind is IRGpuTypeKind.STRUCT:
            for field in self._struct(type.struct_name).fields:
                self._leaves(field.type, offset + field.offset, leaves)
        else:
            if self._byte_size(type) != 4:
                self._fail("a " + type.scalar.value + " is stored in memory, which DXBC addresses in 32-bit words")
            leaves.append((offset, 1))

    def _is_float(self, type: IRGpuType | None) -> bool:
        return type is not None and type.scalar is IRGpuScalar.FLOAT

    def _is_signed(self, type: IRGpuType | None) -> bool:
        return type is not None and type.scalar is IRGpuScalar.INT

    def _width(self, type: IRGpuType | None) -> int:
        """Components of a scalar or vector."""
        if type is not None and type.kind is IRGpuTypeKind.VECTOR:
            return type.rows
        return 1

    # ------------------------------------------------------------------
    # Operands
    # ------------------------------------------------------------------

    def _mask(self, components: int) -> int:
        return (1 << components) - 1

    def _destination(self, register: int, mask: int) -> DxbcOperand:
        return DxbcOperand(self.TEMP, 4, 0, mask).index(register)

    def _swizzle(self, register: int, swizzle: int) -> DxbcOperand:
        return DxbcOperand(self.TEMP, 4, 1, swizzle).index(register)

    def _select(self, register: int, component: int) -> DxbcOperand:
        return DxbcOperand(self.TEMP, 4, 2, component).index(register)

    def _immediate(self, values: list[int]) -> DxbcOperand:
        operand = DxbcOperand(self.IMMEDIATE, 1 if len(values) == 1 else 4)
        operand.values = list(values)
        return operand

    def _null(self) -> DxbcOperand:
        return DxbcOperand(self.NULL)

    def _broadcast(self, component: int) -> int:
        return component * 0x55

    def _source(self, value: DxbcValue, part: int, components: int) -> DxbcOperand:
        """One register of a value as a source for an operation on ``components`` components.

        A scalar is replicated; a literal becomes an immediate.
        """
        if value.literal >= 0:
            return self._immediate([value.literal] * (1 if components == 1 else 4))
        register, width = value.parts[part]
        if width == 1 and components > 1:
            return self._swizzle(register, 0)
        return self._swizzle(register, self.IDENTITY)

    def _scalar_source(self, value: DxbcValue) -> DxbcOperand:
        if value.literal >= 0:
            return self._immediate([value.literal])
        return self._select(value.parts[0][0], 0)

    def _modified(self, operand: DxbcOperand, modifier: int) -> DxbcOperand:
        """A copy of the operand with a source modifier; the operand itself is used elsewhere unchanged."""
        twin = operand.copy()
        twin.modifier = modifier
        return twin

    def _emit(
        self, opcode: int, operands: list[DxbcOperand], controls: int = 0, words: list[int] | None = None
    ) -> None:
        self._code.append(DxbcInstruction(opcode, controls, operands, [] if words is None else words))

    def _precise(self, components: int) -> int:
        return self._mask(components) << self.PRECISE_SHIFT

    # ------------------------------------------------------------------
    # Registers
    # ------------------------------------------------------------------

    def _allocate(self) -> int:
        if self._free:
            return self._free.pop(0)
        register = self._next
        self._next += 1
        return register

    def _release(self, registers: list[int]) -> None:
        for register in registers:
            position = 0
            while position < len(self._free) and self._free[position] < register:
                position += 1
            self._free.insert(position, register)

    def _new_value(self, type: IRGpuType | None) -> DxbcValue:
        value = DxbcValue(type)
        widths: list[int] = []
        self._widths(type, widths)
        for width in widths:
            register = self._allocate()
            value.parts.append((register, width))
            value.owned.append(register)
        return value

    def _literal_value(self, type: IRGpuType | None, bits: int) -> DxbcValue:
        value = DxbcValue(type)
        value.literal = bits & 0xFFFFFFFF
        return value

    def _drop(self, value: DxbcValue) -> None:
        """Frees a value made inside one instruction's expansion."""
        self._release(value.owned)
        value.owned = []

    # ------------------------------------------------------------------
    # Entry
    # ------------------------------------------------------------------

    def _emit_entry(self) -> list[int]:
        entry = self._entry
        if entry.stage not in (IRGpuStage.COMPUTE, IRGpuStage.VERTEX, IRGpuStage.PIXEL):
            self._fail("DXBC carries compute, vertex and pixel entries only")
        helpers = [index for index in entry.functions if index != entry.function_index]
        for number, index in enumerate(helpers):
            self._labels[index] = number
        bodies: list[tuple[int, list[DxbcInstruction]]] = []
        base = 0
        for index in helpers:
            self._bases[index] = base
            code, count = self._function_body(index, False)
            bodies.append((base, code))
            base += count
        code, count = self._function_body(entry.function_index, True)
        main_base = base
        base += count
        program: list[int] = []
        self._declarations(program, base)
        self._encode_all(program, code, main_base)
        for (function_base, body), index in zip(bodies, helpers):
            self._encode(
                program,
                DxbcInstruction(self.LABEL, 0, [DxbcOperand(self.LABEL_OPERAND).index(self._labels[index])], []),
                0,
            )
            self._encode_all(program, body, function_base)
        return self._container(program)

    def _program_type(self) -> int:
        if self._entry.stage is IRGpuStage.VERTEX:
            return self.PROGRAM_VERTEX
        if self._entry.stage is IRGpuStage.PIXEL:
            return self.PROGRAM_PIXEL
        return self.PROGRAM_COMPUTE

    # ------------------------------------------------------------------
    # Declarations
    # ------------------------------------------------------------------

    def _declare(
        self, program: list[int], opcode: int, controls: int, operands: list[DxbcOperand], words: list[int]
    ) -> None:
        self._encode(program, DxbcInstruction(opcode, controls, operands, words), 0)

    def _return_type(self, scalar: IRGpuScalar | None) -> int:
        if scalar is IRGpuScalar.INT:
            kind = self.RETURN_SINT
        elif scalar is IRGpuScalar.UINT:
            kind = self.RETURN_UINT
        else:
            kind = self.RETURN_FLOAT
        return kind | kind << 4 | kind << 8 | kind << 12

    def _dimension(self, resource: IRGpuResource) -> int:
        if resource.dimension == 2:
            return self.DIMENSION_TEXTURE2DARRAY
        if resource.dimension == 3:
            return self.DIMENSION_TEXTURE3D
        return self.DIMENSION_TEXTURE2D

    def _format_scalar(self, resource: IRGpuResource) -> IRGpuScalar | None:
        """The component type a storage texture's format holds; float when the format is unstated."""
        for name in sorted(self._catalog.builtin_type_names()):
            row = self._catalog.format(name)
            if row is not None and row.value == resource.format:
                return IRGpuScalar(row.sample)
        return resource.sample_type

    def _system_rows(self) -> int:
        return 1 + (len(self._entry.specializations) + 3) // 4

    def _declarations(self, program: list[int], temps: int) -> None:
        entry = self._entry
        if self._uses_system or entry.specializations:
            operand = DxbcOperand(self.CONSTANT_BUFFER, 4, 1, self.IDENTITY).index(0).index(self._system_rows())
            self._declare(program, self.DCL_CONSTANT_BUFFER, 0, [operand], [])
        for resource in entry.resources:
            kind = resource.kind
            if kind is IRGpuResourceKind.SAMPLER:
                self._declare(program, self.DCL_SAMPLER, 0, [DxbcOperand(self.SAMPLER).index(resource.slot)], [])
            elif kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                self._declare(program, self.DCL_SAMPLER, 0, [DxbcOperand(self.SAMPLER).index(resource.slot + 1)], [])
        for resource in entry.resources:
            kind = resource.kind
            if kind is IRGpuResourceKind.UNIFORM_BLOCK or (
                kind is IRGpuResourceKind.BUFFER and resource.access is IRGpuAccess.READ
            ):
                self._declare(program, self.DCL_RESOURCE_RAW, 0, [DxbcOperand(self.RESOURCE).index(resource.slot)], [])
            elif kind is IRGpuResourceKind.TEXTURE or kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                operand = DxbcOperand(self.RESOURCE).index(resource.slot)
                controls = self._dimension(resource) << 11
                self._declare(
                    program, self.DCL_RESOURCE, controls, [operand], [self._return_type(resource.sample_type)]
                )
        for resource in entry.resources:
            kind = resource.kind
            if kind is IRGpuResourceKind.BUFFER and resource.access is not IRGpuAccess.READ:
                self._declare(program, self.DCL_UAV_RAW, 0, [DxbcOperand(self.UAV).index(resource.slot)], [])
            elif kind is IRGpuResourceKind.STORAGE_TEXTURE:
                operand = DxbcOperand(self.UAV).index(resource.slot)
                controls = self._dimension(resource) << 11
                words = [self._return_type(self._format_scalar(resource))]
                self._declare(program, self.DCL_UAV_TYPED, controls, [operand], words)
        self._declare_inputs(program)
        self._declare_outputs(program)
        if temps > 0:
            self._declare(program, self.DCL_TEMPS, 0, [], [temps])
        for number, count in enumerate(self._arrays):
            self._declare(program, self.DCL_INDEXABLE_TEMP, 0, [], [number, count, 4])
        if entry.stage is IRGpuStage.COMPUTE:
            x, y, z = entry.workgroup_size
            self._declare(program, self.DCL_THREAD_GROUP, 0, [], [x, y, z])
        for number, shared in enumerate(entry.shared):
            size = shared.length * self._byte_size(shared.element)
            self._declare(
                program, self.DCL_TGSM_RAW, 0, [DxbcOperand(self.SHARED).index(number)], [(size + 3) // 4 * 4]
            )

    def _declare_inputs(self, program: list[int]) -> None:
        entry = self._entry
        if entry.stage is IRGpuStage.COMPUTE:
            for name, kind in (
                ("global_id", self.THREAD_ID),
                ("group_id", self.GROUP_ID),
                ("local_id", self.THREAD_ID_IN_GROUP),
            ):
                if name in self._inputs:
                    self._declare(program, self.DCL_INPUT, 0, [DxbcOperand(kind, 4, 0, 0x7)], [])
            return
        for element in self._input_signature():
            name, _, system, scalar, register, width = element
            operand = DxbcOperand(self.INPUT, 4, 0, self._mask(width)).index(register)
            if entry.stage is IRGpuStage.VERTEX:
                if system == 0:
                    self._declare(program, self.DCL_INPUT, 0, [operand], [])
                else:
                    self._declare(program, self.DCL_INPUT_SGV, 0, [operand], [system])
            elif system == self.NAME_POSITION:
                controls = self.INTERPOLATION_LINEAR_NOPERSPECTIVE << 11
                self._declare(program, self.DCL_INPUT_PS_SIV, controls, [operand], [system])
            else:
                mode = (
                    self.INTERPOLATION_LINEAR
                    if scalar == 3 and not name.startswith("F")
                    else self.INTERPOLATION_CONSTANT
                )
                self._declare(program, self.DCL_INPUT_PS, mode << 11, [operand], [])

    def _declare_outputs(self, program: list[int]) -> None:
        for element in self._output_signature():
            _, _, system, _, register, width = element
            operand = DxbcOperand(self.OUTPUT, 4, 0, self._mask(width)).index(register)
            if system == self.NAME_POSITION:
                self._declare(program, self.DCL_OUTPUT_SIV, 0, [operand], [system])
            else:
                self._declare(program, self.DCL_OUTPUT, 0, [operand], [])

    # ------------------------------------------------------------------
    # Signatures
    # ------------------------------------------------------------------

    def _component_type(self, type: IRGpuType | None) -> int:
        """The signature's component type: 1 uint, 2 sint, 3 float."""
        if type is not None and type.scalar is IRGpuScalar.UINT:
            return 1
        if type is not None and type.scalar in (IRGpuScalar.INT, IRGpuScalar.BOOL):
            return 2
        return 3

    def _interface_register(self, field: IRGpuInterfaceField) -> int:
        if field.role is IRGpuInterfaceRole.POSITION:
            return 0
        if field.role is IRGpuInterfaceRole.COLOR or field.role is IRGpuInterfaceRole.ATTRIBUTE:
            return field.location
        return field.location + 1

    def _interface_element(self, field: IRGpuInterfaceField) -> tuple[str, int, int, int, int, int]:
        """(semantic, index, system value, component type, register, components) of one interface field."""
        width = self._width(field.type)
        scalar = self._component_type(field.type)
        register = self._interface_register(field)
        if field.role is IRGpuInterfaceRole.POSITION:
            return ("SV_Position", 0, self.NAME_POSITION, 3, 0, 4)
        if field.role is IRGpuInterfaceRole.COLOR:
            return ("SV_Target", field.location, self.NAME_TARGET, scalar, register, width)
        # A flat varying is spelled FLAT so the pixel stage declares it constant.
        semantic = "FLAT" if field.role is IRGpuInterfaceRole.FLAT else "TEXCOORD"
        return (semantic, field.location, 0, scalar, register, width)

    def _input_signature(self) -> list[tuple[str, int, int, int, int, int]]:
        entry = self._entry
        elements: list[tuple[str, int, int, int, int, int]] = []
        if entry.stage is IRGpuStage.COMPUTE:
            return elements
        for field in entry.inputs:
            elements.append(self._interface_element(field))
        if entry.stage is IRGpuStage.VERTEX:
            register = 0
            for field in entry.inputs:
                register = max(register, field.location + 1)
            for name, system, semantic in (
                ("vertex_index", self.NAME_VERTEX_ID, "SV_VertexID"),
                ("instance_index", self.NAME_INSTANCE_ID, "SV_InstanceID"),
            ):
                if name in self._inputs:
                    elements.append((semantic, 0, system, 1, register, 1))
                    register += 1
        elements.sort(key=lambda element: element[4])
        return elements

    def _output_signature(self) -> list[tuple[str, int, int, int, int, int]]:
        elements = [self._interface_element(field) for field in self._entry.outputs]
        elements.sort(key=lambda element: element[4])
        return elements

    def _input_register(self, name: str) -> int:
        """The input register of SV_VertexID or SV_InstanceID."""
        for element in self._input_signature():
            if (name == "vertex_index" and element[2] == self.NAME_VERTEX_ID) or (
                name == "instance_index" and element[2] == self.NAME_INSTANCE_ID
            ):
                return element[4]
        self._fail("input '" + name + "' has no register")
        return 0

    # ------------------------------------------------------------------
    # Functions
    # ------------------------------------------------------------------

    def _function_body(self, index: int, is_entry: bool) -> tuple[list[DxbcInstruction], int]:
        """The code of one function and the number of temporary registers it uses, from register 0."""
        function = self._module.functions[index]
        self._function = function
        self._function_index = index
        self._is_entry = is_entry
        self._code = []
        self._free = []
        self._next = 0
        self._values = [None] * (function.value_count + 1)
        self._previous = None
        self._liveness(function)
        if not is_entry:
            parameters: list[DxbcValue] = []
            for slot in function.params:
                parameters.append(self._new_value(slot.type))
            self._parameters[index] = parameters
            if function.return_type is not None and function.return_type.kind is not IRGpuTypeKind.VOID:
                self._returns[index] = self._new_value(function.return_type)
        if is_entry:
            for instruction in function.instructions:
                if instruction.op is IRGpuOp.INPUT:
                    self._inputs[instruction.text] = 1
        dynamic = self._dynamic_locals(function)
        self._locals = []
        for number, slot in enumerate(function.locals):
            if number in dynamic:
                reference = DxbcReference("indexed", slot.type)
                reference.array = len(self._arrays)
                self._arrays.append(self._register_count(slot.type))
            else:
                reference = DxbcReference("local", slot.type)
                value = self._new_value(slot.type)
                reference.parts = value.parts
            self._locals.append(reference)
        for position, instruction in enumerate(function.instructions):
            self._instruction(instruction)
            self._previous = instruction.op
            for operand in instruction.operands:
                self._expire(operand, position)
            if instruction.result > 0:
                self._expire(instruction.result, position)
        if self._previous not in self._STAGE_OPS:
            self._emit_return_tail()
        return self._code, self._next

    def _expire(self, number: int, position: int) -> None:
        if number <= 0 or number >= len(self._values):
            return
        value = self._values[number]
        if value is None or self._last[number] > position:
            return
        self._release(value.owned)
        value.owned = []

    def _liveness(self, function: IRGpuFunction) -> None:
        """The position of each value's last use, held to the end of every loop it is used in but defined outside."""
        last = [-1] * (function.value_count + 1)
        defined = [-1] * (function.value_count + 1)
        opened: list[int] = []
        loops: list[tuple[int, int]] = []
        for position, instruction in enumerate(function.instructions):
            for number in [instruction.result, *instruction.operands]:
                if number < 0 or number > function.value_count:
                    self._fail(f"value %{number} is outside the function's value count")
            if instruction.result > 0:
                defined[instruction.result] = position
                last[instruction.result] = max(last[instruction.result], position)
            for operand in instruction.operands:
                last[operand] = max(last[operand], position)
            if instruction.op is IRGpuOp.LOOP:
                opened.append(position)
            elif instruction.op is IRGpuOp.END_LOOP:
                loops.append((opened.pop(), position))
        for number in range(1, function.value_count + 1):
            for start, end in loops:
                if defined[number] < start < last[number] < end:
                    last[number] = end
        # Loops close inner first, so a later outer loop may extend a value again.
        for number in range(1, function.value_count + 1):
            for start, end in loops:
                if defined[number] < start < last[number] < end:
                    last[number] = end
        self._last = last

    def _dynamic_locals(self, function: IRGpuFunction) -> set[int]:
        """Locals indexed at run time inside an array or a matrix, which live in indexable temporaries."""
        roots: dict[int, int] = {}
        constants: set[int] = set()
        types: dict[int, IRGpuType | None] = {}
        dynamic: set[int] = set()
        for instruction in function.instructions:
            if instruction.op is IRGpuOp.CONST:
                constants.add(instruction.result)
            elif instruction.op is IRGpuOp.REF_LOCAL:
                roots[instruction.result] = instruction.index
                types[instruction.result] = function.locals[instruction.index].type
            elif instruction.op in (IRGpuOp.REF_FIELD, IRGpuOp.REF_INDEX, IRGpuOp.REF_COMPONENT):
                base = instruction.operands[0]
                if base not in roots:
                    continue
                roots[instruction.result] = roots[base]
                base_type = types[base]
                if instruction.op is IRGpuOp.REF_FIELD:
                    types[instruction.result] = self._struct(base_type.struct_name).fields[instruction.index].type
                elif instruction.op is IRGpuOp.REF_INDEX:
                    types[instruction.result] = self._element(base_type)
                    container = base_type.kind in (IRGpuTypeKind.ARRAY, IRGpuTypeKind.MATRIX)
                    if container and instruction.operands[1] not in constants:
                        dynamic.add(roots[base])
                else:
                    types[instruction.result] = self._scalar_type(base_type.scalar)
        return dynamic

    def _emit_return_tail(self) -> None:
        self._emit(self.RET, [])

    # ------------------------------------------------------------------
    # Values
    # ------------------------------------------------------------------

    def _bind(self, number: int, value: DxbcValue | DxbcReference) -> None:
        if number <= 0 or number >= len(self._values):
            self._fail("value %" + str(number) + " is outside the function's value count")
        if self._values[number] is not None:
            self._fail("value %" + str(number) + " is defined twice")
        self._values[number] = value

    def _value(self, number: int) -> DxbcValue:
        if number <= 0 or number >= len(self._values) or self._values[number] is None:
            self._fail("value %" + str(number) + " is used before it is defined")
        value = self._values[number]
        if not isinstance(value, DxbcValue):
            self._fail("reference %" + str(number) + " is used as a value")
        return value

    def _reference(self, number: int) -> DxbcReference:
        if number <= 0 or number >= len(self._values) or self._values[number] is None:
            self._fail("reference %" + str(number) + " is used before it is defined")
        value = self._values[number]
        if not isinstance(value, DxbcReference):
            self._fail("value %" + str(number) + " is used as a reference")
        return value

    def _operand(self, instruction: IRGpuInstruction, position: int) -> DxbcValue:
        if position >= len(instruction.operands):
            self._fail(instruction.op.value + " has no operand " + str(position))
        return self._value(instruction.operands[position])

    def _constant_bits(self, instruction: IRGpuInstruction) -> int:
        type = instruction.type
        text = instruction.text
        if type is None or type.kind is not IRGpuTypeKind.SCALAR:
            self._fail("a constant is not a scalar")
        if type.scalar is IRGpuScalar.BOOL:
            return self.TRUE if text == "true" else 0
        if type.scalar is IRGpuScalar.FLOAT:
            if text in self._FLOATS:
                return self._FLOATS[text]
            return struct.unpack("<I", struct.pack("<f", float.fromhex(text)))[0]
        if type.scalar in (IRGpuScalar.INT, IRGpuScalar.UINT):
            digits = text[:-1] if text.endswith("u") else text
            return int(digits) & 0xFFFFFFFF
        self._fail("DXBC has no constant of type '" + type.scalar.value + "'")
        return 0

    # ------------------------------------------------------------------
    # Instructions
    # ------------------------------------------------------------------

    def _instruction(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.CONST:
            self._bind(instruction.result, self._literal_value(instruction.type, self._constant_bits(instruction)))
        elif op is IRGpuOp.SPECIALIZATION:
            self._specialization(instruction)
        elif op is IRGpuOp.PARAM:
            self._param(instruction)
        elif op is IRGpuOp.INPUT:
            self._input(instruction)
        elif op in (
            IRGpuOp.REF_LOCAL,
            IRGpuOp.REF_UNIFORM,
            IRGpuOp.REF_BUFFER,
            IRGpuOp.REF_SHARED,
            IRGpuOp.REF_FIELD,
            IRGpuOp.REF_INDEX,
            IRGpuOp.REF_COMPONENT,
        ):
            self._bind(instruction.result, self._make_reference(instruction))
        elif op is IRGpuOp.LOAD:
            self._bind(instruction.result, self._load(self._reference(instruction.operands[0])))
        elif op is IRGpuOp.STORE:
            self._store(self._reference(instruction.operands[0]), self._operand(instruction, 1))
        elif op in (IRGpuOp.NEG, IRGpuOp.NOT, IRGpuOp.BIT_NOT):
            self._unary(instruction)
        elif op is IRGpuOp.MAT_MUL:
            self._bind(instruction.result, self._matrix_multiply(instruction))
        elif op in (
            IRGpuOp.ADD,
            IRGpuOp.SUB,
            IRGpuOp.MUL,
            IRGpuOp.DIV,
            IRGpuOp.REM,
            IRGpuOp.BIT_AND,
            IRGpuOp.BIT_OR,
            IRGpuOp.BIT_XOR,
            IRGpuOp.SHL,
            IRGpuOp.SHR,
            IRGpuOp.LOGICAL_AND,
            IRGpuOp.LOGICAL_OR,
        ):
            self._binary(instruction)
        elif op in (IRGpuOp.EQ, IRGpuOp.NE, IRGpuOp.LT, IRGpuOp.LE, IRGpuOp.GT, IRGpuOp.GE):
            self._comparison(instruction)
        elif op is IRGpuOp.SELECT:
            self._select_value(instruction)
        elif op is IRGpuOp.CONVERT:
            self._convert(instruction)
        elif op is IRGpuOp.BITCAST:
            self._bind(instruction.result, self._copy_as(self._operand(instruction, 0), instruction.type))
        elif op is IRGpuOp.SPLAT:
            self._splat(instruction)
        elif op is IRGpuOp.CONSTRUCT:
            self._construct(instruction)
        elif op is IRGpuOp.EXTRACT:
            self._extract(instruction)
        elif op is IRGpuOp.SWIZZLE:
            self._swizzle_value(instruction)
        elif op is IRGpuOp.CALL:
            self._call(instruction)
        elif op is IRGpuOp.BUILTIN:
            self._builtin(instruction)
        elif op in (
            IRGpuOp.TEXTURE_SIZE,
            IRGpuOp.TEXTURE_LOAD,
            IRGpuOp.TEXTURE_STORE,
            IRGpuOp.TEXTURE_SAMPLE,
            IRGpuOp.TEXTURE_SAMPLE_LEVEL,
        ):
            self._texture(instruction)
        elif op in (IRGpuOp.ATOMIC_LOAD, IRGpuOp.ATOMIC_STORE, IRGpuOp.ATOMIC_UPDATE):
            self._atomic(instruction)
        elif op is IRGpuOp.BARRIER:
            self._emit(self.SYNC, [], self.SYNC_GROUP_SHARED)
        else:
            self._control(instruction)

    def _specialization(self, instruction: IRGpuInstruction) -> None:
        slot = instruction.index
        if slot < 0 or slot >= len(self._entry.specializations):
            self._fail("specialization #" + str(slot) + " does not exist")
        source = DxbcOperand(self.CONSTANT_BUFFER, 4, 2, slot % 4).index(0).index(1 + slot // 4)
        result = self._new_value(instruction.type)
        if instruction.type is not None and instruction.type.scalar is IRGpuScalar.BOOL:
            self._emit(self.INE, [self._destination(result.parts[0][0], 1), source, self._immediate([0])])
        else:
            self._emit(self.MOV, [self._destination(result.parts[0][0], 1), source])
        self._bind(instruction.result, result)

    def _param(self, instruction: IRGpuInstruction) -> None:
        function = self._function
        if instruction.index < 0 or instruction.index >= len(function.params):
            self._fail("param #" + str(instruction.index) + " is not a parameter")
        slot = function.params[instruction.index]
        if not self._is_entry:
            source = self._parameters[self._function_index][instruction.index]
            value = DxbcValue(slot.type)
            value.parts = source.parts
            self._bind(instruction.result, value)
            return
        if slot.type is None or slot.type.kind is not IRGpuTypeKind.STRUCT:
            self._fail("stage input " + str(instruction.index) + " is not an interface struct")
        struct_type = self._struct(slot.type.struct_name)
        result = self._new_value(slot.type)
        part = 0
        for field_index, field in enumerate(struct_type.fields):
            interface = self._stage_input(instruction.index, field_index)
            register = self._interface_register(interface)
            for _ in range(self._register_count(field.type)):
                target, width = result.parts[part]
                source = DxbcOperand(self.INPUT, 4, 1, self.IDENTITY).index(register)
                self._emit(self.MOV, [self._destination(target, self._mask(width)), source])
                part += 1
        self._bind(instruction.result, result)

    def _stage_input(self, parameter: int, field_index: int) -> IRGpuInterfaceField:
        for field in self._entry.inputs:
            if field.field_index != field_index:
                continue
            if field.role is not IRGpuInterfaceRole.ATTRIBUTE or field.buffer == parameter:
                return field
        self._fail("field " + str(field_index) + " of stage input " + str(parameter) + " has no interface entry")
        return self._entry.inputs[0]

    def _input(self, instruction: IRGpuInstruction) -> None:
        name = instruction.text
        if not self._is_entry:
            self._fail("input '" + name + "' is read outside the entry function")
        result = self._new_value(instruction.type)
        target = result.parts[0][0]
        if name in ("global_id", "local_id", "group_id"):
            if self._entry.stage is not IRGpuStage.COMPUTE:
                self._fail("input '" + name + "' is not available in a " + self._entry.stage.value + " entry")
            kind = {"global_id": self.THREAD_ID, "local_id": self.THREAD_ID_IN_GROUP, "group_id": self.GROUP_ID}[name]
            self._emit(self.MOV, [self._destination(target, 0x7), DxbcOperand(kind, 4, 1, self.IDENTITY)])
        elif name in ("vertex_index", "instance_index"):
            if self._entry.stage is not IRGpuStage.VERTEX:
                self._fail("input '" + name + "' is not available in a " + self._entry.stage.value + " entry")
            self._uses_system = True
            register = self._input_register(name)
            base = DxbcOperand(self.CONSTANT_BUFFER, 4, 2, 0 if name == "vertex_index" else 1).index(0).index(0)
            source = DxbcOperand(self.INPUT, 4, 2, 0).index(register)
            self._emit(self.IADD, [self._destination(target, 1), source, base])
        else:
            self._fail("unknown input '" + name + "'")
        self._bind(instruction.result, result)

    # ------------------------------------------------------------------
    # Small sequences
    # ------------------------------------------------------------------

    def _scratch(self) -> int:
        return self._allocate()

    def _alu(
        self, opcode: int, target: int, width: int, sources: list[DxbcOperand], precise: bool = False, controls: int = 0
    ) -> None:
        if precise:
            controls |= self._precise(width)
        self._emit(opcode, [self._destination(target, self._mask(width)), *sources], controls)

    def _register(self, register: int) -> DxbcOperand:
        return self._swizzle(register, self.IDENTITY)

    def _component(self, register: int, component: int) -> DxbcOperand:
        """One component of a register replicated, as a source."""
        return self._swizzle(register, self._broadcast(component))

    def _bits(self, bits: int, width: int) -> DxbcOperand:
        return self._immediate([bits] * (1 if width == 1 else 4))

    def _negated(self, operand: DxbcOperand, floating: bool = True) -> DxbcOperand:
        """The operand negated: an immediate is folded, a register gets the modifier."""
        if operand.kind == self.IMMEDIATE:
            twin = operand.copy()
            if floating:
                twin.values = [value ^ 0x80000000 for value in operand.values]
            else:
                twin.values = [-value & 0xFFFFFFFF for value in operand.values]
            return twin
        return self._modified(operand, 1)

    def _absolute(self, operand: DxbcOperand) -> DxbcOperand:
        """The absolute value of a float operand, folded for an immediate."""
        if operand.kind == self.IMMEDIATE:
            twin = operand.copy()
            twin.values = [value & 0x7FFFFFFF for value in operand.values]
            return twin
        return self._modified(operand, 2)

    # ------------------------------------------------------------------
    # References
    # ------------------------------------------------------------------

    def _derived(self, base: DxbcReference, type: IRGpuType | None) -> DxbcReference:
        """A reference into ``base`` with its own copy of any run-time offset."""
        reference = DxbcReference(base.space, type)
        reference.parts = base.parts
        reference.array = base.array
        reference.slot = base.slot
        reference.offset = base.offset
        reference.component = base.component
        if base.dynamic >= 0:
            reference.dynamic = self._scratch()
            reference.owned.append(reference.dynamic)
            self._emit(self.MOV, [self._destination(reference.dynamic, 1), self._select(base.dynamic, 0)])
        if base.dynamic_component >= 0:
            reference.dynamic_component = self._scratch()
            reference.owned.append(reference.dynamic_component)
            self._emit(
                self.MOV, [self._destination(reference.dynamic_component, 1), self._select(base.dynamic_component, 0)]
            )
        return reference

    def _add_scaled(self, reference: DxbcReference, index: DxbcValue, stride: int) -> None:
        """Adds ``index * stride`` to a reference's offset, at run time when the index is not a constant."""
        if index.literal >= 0:
            reference.offset += (index.literal if index.literal < 0x80000000 else index.literal - 0x100000000) * stride
            return
        if reference.dynamic < 0:
            reference.dynamic = self._scratch()
            reference.owned.append(reference.dynamic)
            self._emit(
                self.IMUL,
                [
                    self._null(),
                    self._destination(reference.dynamic, 1),
                    self._scalar_source(index),
                    self._immediate([stride]),
                ],
            )
            return
        self._emit(
            self.IMAD,
            [
                self._destination(reference.dynamic, 1),
                self._scalar_source(index),
                self._immediate([stride]),
                self._select(reference.dynamic, 0),
            ],
        )

    def _make_reference(self, instruction: IRGpuInstruction) -> DxbcReference:
        op = instruction.op
        if op is IRGpuOp.REF_LOCAL:
            if instruction.index < 0 or instruction.index >= len(self._locals):
                self._fail("ref.local #" + str(instruction.index) + " is not a local")
            return self._derived(self._locals[instruction.index], self._locals[instruction.index].type)
        if op is IRGpuOp.REF_UNIFORM:
            fields = self._struct(self._entry.uniform_struct).fields
            if instruction.index < 0 or instruction.index >= len(fields):
                self._fail("ref.uniform #" + str(instruction.index) + " is not a uniform field")
            reference = DxbcReference("uniform", fields[instruction.index].type)
            reference.slot = self._uniform_slot()
            reference.offset = fields[instruction.index].offset
            return reference
        if op is IRGpuOp.REF_BUFFER:
            resource = self._resource(instruction.index)
            if resource.kind is not IRGpuResourceKind.BUFFER:
                self._fail("ref.buffer #" + str(instruction.index) + " is not a buffer")
            reference = DxbcReference("buffer", resource.element)
            reference.slot = resource.slot
            self._add_scaled(reference, self._operand(instruction, 0), self._byte_size(resource.element))
            return reference
        if op is IRGpuOp.REF_SHARED:
            if instruction.index < 0 or instruction.index >= len(self._entry.shared):
                self._fail("ref.shared #" + str(instruction.index) + " is not a workgroup array")
            shared = self._entry.shared[instruction.index]
            reference = DxbcReference("shared", shared.element)
            reference.array = instruction.index
            self._add_scaled(reference, self._operand(instruction, 0), self._byte_size(shared.element))
            return reference
        base = self._reference(instruction.operands[0])
        base_type = base.type
        if base_type is None:
            self._fail(op.value + " has an untyped base")
        if op is IRGpuOp.REF_FIELD:
            if base_type.kind is not IRGpuTypeKind.STRUCT:
                self._fail("ref.field needs a struct reference")
            fields = self._struct(base_type.struct_name).fields
            field = fields[instruction.index]
            reference = self._derived(base, field.type)
            before = 0
            for earlier in fields[: instruction.index]:
                before += self._register_count(earlier.type)
            if base.space == "local":
                reference.parts = base.parts[before : before + self._register_count(field.type)]
            elif base.space == "indexed":
                reference.offset += before
            else:
                reference.offset += field.offset
            return reference
        if op is IRGpuOp.REF_COMPONENT:
            reference = self._derived(base, self._scalar_type(base_type.scalar))
            self._pick_component(reference, self._literal_value(None, instruction.index))
            return reference
        index = self._operand(instruction, 1)
        element = self._element(base_type)
        reference = self._derived(base, element)
        if base_type.kind is IRGpuTypeKind.VECTOR:
            self._pick_component(reference, index)
        elif base.space == "local":
            if index.literal < 0:
                self._fail("a local indexed at run time is not an indexable temporary")
            count = self._register_count(element)
            reference.parts = base.parts[index.literal * count : (index.literal + 1) * count]
        elif base.space == "indexed":
            self._add_scaled(reference, index, self._register_count(element))
        else:
            stride = 16 if base_type.kind is IRGpuTypeKind.MATRIX else self._byte_size(element)
            self._add_scaled(reference, index, stride)
        return reference

    def _pick_component(self, reference: DxbcReference, index: DxbcValue) -> None:
        if reference.space in ("local", "indexed"):
            if index.literal >= 0:
                reference.component = index.literal
                return
            reference.dynamic_component = self._scratch()
            reference.owned.append(reference.dynamic_component)
            self._emit(self.MOV, [self._destination(reference.dynamic_component, 1), self._scalar_source(index)])
            return
        self._add_scaled(reference, index, 4)

    def _uniform_slot(self) -> int:
        for resource in self._entry.resources:
            if resource.kind is IRGpuResourceKind.UNIFORM_BLOCK:
                return resource.slot
        self._fail("a uniform is read but the entry has no uniform block")
        return 0

    def _resource(self, slot: int) -> IRGpuResource:
        for resource in self._entry.resources:
            if resource.slot == slot:
                return resource
        self._fail("no resource at slot " + str(slot))
        return self._entry.resources[0]

    def _memory(self, reference: DxbcReference, swizzle: int, mask: int, destination: bool) -> DxbcOperand:
        """The raw view a memory reference reads or writes."""
        if reference.space == "shared":
            kind, number = self.SHARED, reference.array
        elif reference.space == "uniform" or self._resource(reference.slot).access is IRGpuAccess.READ:
            kind, number = self.RESOURCE, reference.slot
        else:
            kind, number = self.UAV, reference.slot
        if destination:
            return DxbcOperand(kind, 4, 0, mask).index(number)
        return DxbcOperand(kind, 4, 1, swizzle).index(number)

    def _address(self, reference: DxbcReference, offset: int) -> tuple[DxbcOperand, int]:
        """The byte address of ``offset`` past a memory reference, and a scratch register to free or -1."""
        if reference.dynamic < 0:
            return self._immediate([(reference.offset + offset) & 0xFFFFFFFF]), -1
        if reference.offset + offset == 0:
            return self._select(reference.dynamic, 0), -1
        register = self._scratch()
        self._emit(
            self.IADD,
            [
                self._destination(register, 1),
                self._select(reference.dynamic, 0),
                self._immediate([(reference.offset + offset) & 0xFFFFFFFF]),
            ],
        )
        return self._select(register, 0), register

    def _indexed(
        self, reference: DxbcReference, register: int, swizzle: int, mask: int, destination: bool
    ) -> DxbcOperand:
        relative = None if reference.dynamic < 0 else self._select(reference.dynamic, 0)
        if destination:
            operand = DxbcOperand(self.INDEXABLE_TEMP, 4, 0, mask)
        else:
            operand = DxbcOperand(self.INDEXABLE_TEMP, 4, 1, swizzle)
        return operand.index(reference.array).index(reference.offset + register, relative)

    def _register_source(self, reference: DxbcReference, part: int, swizzle: int) -> DxbcOperand:
        """Register ``part`` of a local or indexed reference as a source."""
        if reference.space == "local":
            return self._swizzle(reference.parts[part][0], swizzle)
        return self._indexed(reference, part, swizzle, 0, False)

    def _register_destination(self, reference: DxbcReference, part: int, mask: int) -> DxbcOperand:
        if reference.space == "local":
            return self._destination(reference.parts[part][0], mask)
        return self._indexed(reference, part, 0, mask, True)

    def _load(self, reference: DxbcReference) -> DxbcValue:
        type = reference.type
        if type is not None and type.kind is IRGpuTypeKind.ATOMIC:
            self._fail("an atomic is read without atomic.load")
        result = self._new_value(type)
        if reference.space in ("local", "indexed"):
            if reference.dynamic_component >= 0:
                target = result.parts[0][0]
                self._emit(
                    self.MOV, [self._destination(target, 1), self._register_source(reference, 0, self._broadcast(0))]
                )
                test = self._scratch()
                for component in range(1, 4):
                    self._emit(
                        self.IEQ,
                        [
                            self._destination(test, 1),
                            self._select(reference.dynamic_component, 0),
                            self._immediate([component]),
                        ],
                    )
                    self._emit(
                        self.MOVC,
                        [
                            self._destination(target, 1),
                            self._select(test, 0),
                            self._register_source(reference, 0, self._broadcast(component)),
                            self._select(target, 0),
                        ],
                    )
                self._release([test])
            elif reference.component >= 0:
                self._emit(
                    self.MOV,
                    [
                        self._destination(result.parts[0][0], 1),
                        self._register_source(reference, 0, self._broadcast(reference.component)),
                    ],
                )
            else:
                for part, (register, width) in enumerate(result.parts):
                    self._emit(
                        self.MOV,
                        [
                            self._destination(register, self._mask(width)),
                            self._register_source(reference, part, self.IDENTITY),
                        ],
                    )
            return result
        leaves: list[tuple[int, int]] = []
        self._leaves(type, 0, leaves)
        for part, (offset, width) in enumerate(leaves):
            address, scratch = self._address(reference, offset)
            register = result.parts[part][0]
            source = self._memory(reference, self.IDENTITY, 0, False)
            self._emit(self.LD_RAW, [self._destination(register, self._mask(width)), address, source])
            if scratch >= 0:
                self._release([scratch])
        return result

    def _store(self, reference: DxbcReference, value: DxbcValue) -> None:
        type = reference.type
        if type is not None and type.kind is IRGpuTypeKind.ATOMIC:
            self._fail("an atomic is written without atomic.store")
        if reference.space in ("local", "indexed"):
            if reference.dynamic_component >= 0:
                test = self._scratch()
                for component in range(4):
                    self._emit(
                        self.IEQ,
                        [
                            self._destination(test, 1),
                            self._select(reference.dynamic_component, 0),
                            self._immediate([component]),
                        ],
                    )
                    self._emit(
                        self.MOVC,
                        [
                            self._register_destination(reference, 0, 1 << component),
                            self._component(test, 0),
                            self._source(value, 0, 4),
                            self._register_source(reference, 0, self.IDENTITY),
                        ],
                    )
                self._release([test])
            elif reference.component >= 0:
                self._emit(
                    self.MOV,
                    [self._register_destination(reference, 0, 1 << reference.component), self._source(value, 0, 4)],
                )
            else:
                widths: list[int] = []
                self._widths(type, widths)
                for part, width in enumerate(widths):
                    self._emit(
                        self.MOV,
                        [
                            self._register_destination(reference, part, self._mask(width)),
                            self._source(value, part, width),
                        ],
                    )
            return
        if reference.space == "uniform":
            self._fail("a uniform is written")
        leaves: list[tuple[int, int]] = []
        self._leaves(type, 0, leaves)
        for part, (offset, width) in enumerate(leaves):
            address, scratch = self._address(reference, offset)
            target = self._memory(reference, 0, self._mask(width), True)
            self._emit(self.STORE_RAW, [target, address, self._source(value, part, width)])
            if scratch >= 0:
                self._release([scratch])

    # ------------------------------------------------------------------
    # Operators
    # ------------------------------------------------------------------

    def _unary(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        type = instruction.type
        result = self._new_value(type)
        for part, (register, width) in enumerate(result.parts):
            source = self._source(operand, part, width)
            if instruction.op is IRGpuOp.NEG:
                if self._is_float(type):
                    self._alu(self.MOV, register, width, [self._negated(source)])
                else:
                    self._alu(self.INEG, register, width, [source])
            else:
                self._alu(self.NOT, register, width, [source])
        self._bind(instruction.result, result)

    def _binary(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        left = self._operand(instruction, 0)
        right = self._operand(instruction, 1)
        type = left.type
        result = self._new_value(instruction.type)
        floating = self._is_float(type)
        for part, (register, width) in enumerate(result.parts):
            a = self._source(left, part, width)
            b = self._source(right, part, width)
            if op is IRGpuOp.ADD:
                self._alu(self.ADD if floating else self.IADD, register, width, [a, b], floating)
            elif op is IRGpuOp.SUB:
                self._alu(
                    self.ADD if floating else self.IADD, register, width, [a, self._negated(b, floating)], floating
                )
            elif op is IRGpuOp.MUL:
                if floating:
                    self._alu(self.MUL, register, width, [a, b], True)
                else:
                    self._emit(self.IMUL, [self._null(), self._destination(register, self._mask(width)), a, b])
            elif op is IRGpuOp.DIV or op is IRGpuOp.REM:
                if floating:
                    self._float_divide(op, register, width, left, right, part)
                elif self._is_signed(type):
                    self._signed_divide(op, register, width, left, right, part)
                elif op is IRGpuOp.DIV:
                    self._emit(self.UDIV, [self._destination(register, self._mask(width)), self._null(), a, b])
                else:
                    self._emit(self.UDIV, [self._null(), self._destination(register, self._mask(width)), a, b])
            elif op is IRGpuOp.BIT_AND or op is IRGpuOp.LOGICAL_AND:
                self._alu(self.AND, register, width, [a, b])
            elif op is IRGpuOp.BIT_OR or op is IRGpuOp.LOGICAL_OR:
                self._alu(self.OR, register, width, [a, b])
            elif op is IRGpuOp.BIT_XOR:
                self._alu(self.XOR, register, width, [a, b])
            elif op is IRGpuOp.SHL:
                self._alu(self.ISHL, register, width, [a, b])
            else:
                self._alu(self.ISHR if self._is_signed(type) else self.USHR, register, width, [a, b])
        self._bind(instruction.result, result)

    def _float_divide(
        self, op: IRGpuOp, register: int, width: int, left: DxbcValue, right: DxbcValue, part: int
    ) -> None:
        a = self._source(left, part, width)
        b = self._source(right, part, width)
        if op is IRGpuOp.DIV:
            self._alu(self.DIV, register, width, [a, b], True)
            return
        # x - y * trunc(x / y), each step rounded on its own.
        quotient = self._scratch()
        self._alu(self.DIV, quotient, width, [a, b], True)
        self._alu(self.ROUND_Z, quotient, width, [self._register(quotient)])
        self._alu(self.MUL, quotient, width, [self._register(quotient), self._source(right, part, width)], True)
        self._alu(
            self.ADD, register, width, [self._source(left, part, width), self._negated(self._register(quotient))], True
        )
        self._release([quotient])

    def _signed_divide(
        self, op: IRGpuOp, register: int, width: int, left: DxbcValue, right: DxbcValue, part: int
    ) -> None:
        """Truncating signed division and remainder on magnitudes; shader model 5.0 divides unsigned only."""
        magnitude_a = self._scratch()
        magnitude_b = self._scratch()
        sign = self._scratch()
        self._alu(self.INEG, magnitude_a, width, [self._source(left, part, width)])
        self._alu(self.IMAX, magnitude_a, width, [self._source(left, part, width), self._register(magnitude_a)])
        self._alu(self.INEG, magnitude_b, width, [self._source(right, part, width)])
        self._alu(self.IMAX, magnitude_b, width, [self._source(right, part, width), self._register(magnitude_b)])
        if op is IRGpuOp.DIV:
            self._emit(
                self.UDIV,
                [
                    self._destination(magnitude_a, self._mask(width)),
                    self._null(),
                    self._register(magnitude_a),
                    self._register(magnitude_b),
                ],
            )
            self._alu(self.XOR, sign, width, [self._source(left, part, width), self._source(right, part, width)])
        else:
            self._emit(
                self.UDIV,
                [
                    self._null(),
                    self._destination(magnitude_a, self._mask(width)),
                    self._register(magnitude_a),
                    self._register(magnitude_b),
                ],
            )
            self._alu(self.MOV, sign, width, [self._source(left, part, width)])
        self._alu(self.ILT, sign, width, [self._register(sign), self._bits(0, width)])
        self._alu(self.INEG, magnitude_b, width, [self._register(magnitude_a)])
        self._alu(
            self.MOVC, register, width, [self._register(sign), self._register(magnitude_b), self._register(magnitude_a)]
        )
        self._release([magnitude_a, magnitude_b, sign])

    def _comparison(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        left = self._operand(instruction, 0)
        right = self._operand(instruction, 1)
        type = left.type
        width = self._width(type)
        result = self._new_value(instruction.type)
        target = result.parts[0][0]
        a = self._source(left, 0, width)
        b = self._source(right, 0, width)
        if self._is_float(type):
            opcodes = {
                IRGpuOp.EQ: self.EQ,
                IRGpuOp.NE: self.NE,
                IRGpuOp.LT: self.LT,
                IRGpuOp.GE: self.GE,
                IRGpuOp.GT: self.LT,
                IRGpuOp.LE: self.GE,
            }
        elif self._is_signed(type):
            opcodes = {
                IRGpuOp.EQ: self.IEQ,
                IRGpuOp.NE: self.INE,
                IRGpuOp.LT: self.ILT,
                IRGpuOp.GE: self.IGE,
                IRGpuOp.GT: self.ILT,
                IRGpuOp.LE: self.IGE,
            }
        else:
            opcodes = {
                IRGpuOp.EQ: self.IEQ,
                IRGpuOp.NE: self.INE,
                IRGpuOp.LT: self.ULT,
                IRGpuOp.GE: self.UGE,
                IRGpuOp.GT: self.ULT,
                IRGpuOp.LE: self.UGE,
            }
        sources = [b, a] if op in (IRGpuOp.GT, IRGpuOp.LE) else [a, b]
        if width == 1:
            self._alu(opcodes[op], target, 1, sources)
        else:
            # A vector compares equal when every component does, unequal when any does not.
            self._alu(opcodes[op], target, width, sources)
            combine = self.AND if op is IRGpuOp.EQ else self.OR
            for component in range(1, width):
                self._alu(combine, target, 1, [self._select(target, 0), self._select(target, component)])
        self._bind(instruction.result, result)

    def _select_value(self, instruction: IRGpuInstruction) -> None:
        condition = self._operand(instruction, 0)
        chosen = self._operand(instruction, 1)
        otherwise = self._operand(instruction, 2)
        result = self._new_value(instruction.type)
        vector_condition = condition.type is not None and condition.type.kind is IRGpuTypeKind.VECTOR
        for part, (register, width) in enumerate(result.parts):
            test = self._source(condition, 0, width if vector_condition else 4)
            if not vector_condition and condition.literal < 0:
                test = self._component(condition.parts[0][0], 0)
            self._alu(
                self.MOVC,
                register,
                width,
                [test, self._source(chosen, part, width), self._source(otherwise, part, width)],
            )
        self._bind(instruction.result, result)

    def _convert(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        source = operand.type
        target = instruction.type
        result = self._new_value(target)
        if source is not None and source.kind is IRGpuTypeKind.MATRIX:
            # A smaller matrix is the upper-left block, column by column.
            for column, (register, width) in enumerate(result.parts):
                self._alu(self.MOV, register, width, [self._source(operand, column, width)])
            self._bind(instruction.result, result)
            return
        register, width = result.parts[0]
        value = self._source(operand, 0, width)
        from_scalar = None if source is None else source.scalar
        to_scalar = None if target is None else target.scalar
        integers = (IRGpuScalar.INT, IRGpuScalar.UINT)
        if from_scalar is to_scalar or (from_scalar in integers and to_scalar in integers):
            self._alu(self.MOV, register, width, [value])
        elif from_scalar is IRGpuScalar.FLOAT and to_scalar is IRGpuScalar.INT:
            self._alu(self.FTOI, register, width, [value])
        elif from_scalar is IRGpuScalar.FLOAT and to_scalar is IRGpuScalar.UINT:
            self._alu(self.FTOU, register, width, [value])
        elif from_scalar is IRGpuScalar.INT and to_scalar is IRGpuScalar.FLOAT:
            self._alu(self.ITOF, register, width, [value])
        elif from_scalar is IRGpuScalar.UINT and to_scalar is IRGpuScalar.FLOAT:
            self._alu(self.UTOF, register, width, [value])
        elif from_scalar is IRGpuScalar.BOOL and to_scalar in integers:
            self._alu(self.AND, register, width, [value, self._bits(1, width)])
        elif from_scalar is IRGpuScalar.BOOL and to_scalar is IRGpuScalar.FLOAT:
            self._alu(self.AND, register, width, [value, self._bits(self.FLOAT_ONE, width)])
        elif from_scalar in integers and to_scalar is IRGpuScalar.BOOL:
            self._alu(self.INE, register, width, [value, self._bits(0, width)])
        elif from_scalar is IRGpuScalar.FLOAT and to_scalar is IRGpuScalar.BOOL:
            self._alu(self.NE, register, width, [value, self._bits(0, width)])
        else:
            names = ("-" if from_scalar is None else from_scalar.value, "-" if to_scalar is None else to_scalar.value)
            self._fail("DXBC cannot convert " + names[0] + " to " + names[1])
        self._bind(instruction.result, result)

    def _copy_as(self, value: DxbcValue, type: IRGpuType | None) -> DxbcValue:
        if value.literal >= 0:
            return self._literal_value(type, value.literal)
        result = self._new_value(type)
        for part, (register, width) in enumerate(result.parts):
            self._alu(self.MOV, register, width, [self._source(value, part, width)])
        return result

    def _splat(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        result = self._new_value(instruction.type)
        register, width = result.parts[0]
        self._alu(self.MOV, register, width, [self._source(operand, 0, 4)])
        self._bind(instruction.result, result)

    def _construct(self, instruction: IRGpuInstruction) -> None:
        type = instruction.type
        result = self._new_value(type)
        if type is not None and type.kind is IRGpuTypeKind.VECTOR:
            register = result.parts[0][0]
            for component, number in enumerate(instruction.operands):
                value = self._value(number)
                self._emit(self.MOV, [self._destination(register, 1 << component), self._source(value, 0, 4)])
        else:
            part = 0
            for number in instruction.operands:
                value = self._value(number)
                widths: list[int] = []
                self._widths(value.type, widths)
                for index, width in enumerate(widths):
                    self._alu(self.MOV, result.parts[part][0], width, [self._source(value, index, width)])
                    part += 1
        self._bind(instruction.result, result)

    def _extract(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        source = operand.type
        if source is None:
            self._fail("extract needs a typed aggregate")
            return
        result = self._new_value(instruction.type)
        if source.kind is IRGpuTypeKind.VECTOR:
            self._alu(self.MOV, result.parts[0][0], 1, [self._component(operand.parts[0][0], instruction.index)])
            self._bind(instruction.result, result)
            return
        first = 0
        if source.kind is IRGpuTypeKind.STRUCT:
            for earlier in self._struct(source.struct_name).fields[: instruction.index]:
                first += self._register_count(earlier.type)
        elif source.kind is IRGpuTypeKind.ARRAY:
            first = instruction.index * self._register_count(source.element)
        else:
            first = instruction.index
        for part, (register, width) in enumerate(result.parts):
            self._alu(self.MOV, register, width, [self._source(operand, first + part, width)])
        self._bind(instruction.result, result)

    def _swizzle_value(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        result = self._new_value(instruction.type)
        swizzle = 0
        letters = instruction.text
        for position in range(4):
            letter = letters[position] if position < len(letters) else letters[-1]
            swizzle |= "xyzw".index(letter) << (2 * position)
        register, width = result.parts[0]
        self._alu(self.MOV, register, width, [self._swizzle(operand.parts[0][0], swizzle)])
        self._bind(instruction.result, result)

    def _matrix_multiply(self, instruction: IRGpuInstruction) -> DxbcValue:
        left = self._operand(instruction, 0)
        right = self._operand(instruction, 1)
        result = self._new_value(instruction.type)
        left_matrix = left.type is not None and left.type.kind is IRGpuTypeKind.MATRIX
        right_matrix = right.type is not None and right.type.kind is IRGpuTypeKind.MATRIX
        if left_matrix and right_matrix:
            for column, (register, width) in enumerate(result.parts):
                self._matrix_vector(
                    register, width, left, [(right.parts[column][0], row) for row in range(left.type.columns)]
                )
        elif left_matrix:
            register, width = result.parts[0]
            self._matrix_vector(register, width, left, [(right.parts[0][0], row) for row in range(left.type.columns)])
        else:
            # A row vector times a matrix: one dot product per column.
            register = result.parts[0][0]
            product = self._scratch()
            for column in range(right.type.columns):
                for row in range(right.type.rows):
                    a = self._component(left.parts[0][0], row)
                    b = self._component(right.parts[column][0], row)
                    if row == 0:
                        self._emit(
                            self.MUL, [self._destination(register, 1 << column), a, b], self._precise(1) << column
                        )
                    else:
                        self._emit(self.MUL, [self._destination(product, 1), a, b], self._precise(1))
                        self._emit(
                            self.ADD,
                            [
                                self._destination(register, 1 << column),
                                self._component(register, column),
                                self._component(product, 0),
                            ],
                            self._precise(1) << column,
                        )
            self._release([product])
        return result

    def _matrix_vector(self, register: int, width: int, matrix: DxbcValue, scalars: list[tuple[int, int]]) -> None:
        """The matrix's columns weighted by one scalar each, summed in column order."""
        product = self._scratch()
        for column, (scalar_register, component) in enumerate(scalars):
            weight = self._component(scalar_register, component)
            column_source = self._register(matrix.parts[column][0])
            if column == 0:
                self._alu(self.MUL, register, width, [column_source, weight], True)
            else:
                self._alu(self.MUL, product, width, [column_source, weight], True)
                self._alu(self.ADD, register, width, [self._register(register), self._register(product)], True)
        self._release([product])

    def _call(self, instruction: IRGpuInstruction) -> None:
        callee = instruction.index
        if callee not in self._labels:
            self._fail("call #" + str(callee) + " is not one of the entry's helpers")
        base = self._bases[callee]
        for number, parameter in zip(instruction.operands, self._parameters[callee]):
            value = self._value(number)
            for part, (register, width) in enumerate(parameter.parts):
                target = self._destination(base + register, self._mask(width))
                target.fixed = True
                self._emit(self.MOV, [target, self._source(value, part, width)])
        self._emit(self.CALL, [DxbcOperand(self.LABEL_OPERAND).index(self._labels[callee])])
        if instruction.result > 0:
            returned = self._returns[callee]
            result = self._new_value(instruction.type)
            for part, (register, width) in enumerate(result.parts):
                source = self._register(base + returned.parts[part][0])
                source.fixed = True
                self._alu(self.MOV, register, width, [source])
            self._bind(instruction.result, result)

    # ------------------------------------------------------------------
    # Control flow
    # ------------------------------------------------------------------

    def _end_case(self) -> None:
        """Ends a case that control can leave by its bottom; DXBC cases never fall through here."""
        if self._previous is not IRGpuOp.SWITCH and self._previous not in self._STAGE_OPS:
            self._emit(self.BREAK, [])

    def _control(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.IF:
            self._emit(self.IF, [self._scalar_source(self._operand(instruction, 0))], self.TEST_NONZERO)
        elif op is IRGpuOp.ELSE:
            self._emit(self.ELSE, [])
        elif op is IRGpuOp.END_IF:
            self._emit(self.ENDIF, [])
        elif op is IRGpuOp.LOOP:
            self._emit(self.LOOP, [])
        elif op is IRGpuOp.END_LOOP:
            self._emit(self.ENDLOOP, [])
        elif op is IRGpuOp.BREAK or op is IRGpuOp.SWITCH_BREAK:
            self._emit(self.BREAK, [])
        elif op is IRGpuOp.CONTINUE:
            self._emit(self.CONTINUE, [])
        elif op is IRGpuOp.SWITCH:
            self._emit(self.SWITCH, [self._scalar_source(self._operand(instruction, 0))])
        elif op is IRGpuOp.CASE:
            self._end_case()
            for label in instruction.text.split(","):
                digits = label.strip()
                if digits.endswith("u"):
                    digits = digits[:-1]
                self._emit(self.CASE, [self._immediate([int(digits) & 0xFFFFFFFF])])
        elif op is IRGpuOp.DEFAULT:
            self._end_case()
            self._emit(self.DEFAULT, [])
        elif op is IRGpuOp.END_SWITCH:
            self._end_case()
            self._emit(self.ENDSWITCH, [])
        elif op is IRGpuOp.RETURN:
            self._return(instruction)
        elif op is IRGpuOp.DISCARD:
            self._emit(self.DISCARD, [self._immediate([self.TRUE])], self.TEST_NONZERO)
            self._emit(self.RET, [])
        else:
            self._fail("unknown instruction '" + op.value + "'")

    def _return(self, instruction: IRGpuInstruction) -> None:
        if not instruction.operands:
            self._emit(self.RET, [])
            return
        value = self._operand(instruction, 0)
        if not self._is_entry:
            returned = self._returns[self._function_index]
            for part, (register, width) in enumerate(returned.parts):
                self._alu(self.MOV, register, width, [self._source(value, part, width)])
            self._emit(self.RET, [])
            return
        if self._entry.stage is IRGpuStage.COMPUTE:
            self._fail("a compute entry returns a value")
        type = value.type
        for field in self._entry.outputs:
            part = 0
            if type is not None and type.kind is IRGpuTypeKind.STRUCT:
                for earlier in self._struct(type.struct_name).fields[: field.field_index]:
                    part += self._register_count(earlier.type)
            width = self._width(field.type)
            target = DxbcOperand(self.OUTPUT, 4, 0, self._mask(width)).index(self._interface_register(field))
            self._emit(self.MOV, [target, self._source(value, part, width)])
        self._emit(self.RET, [])

    # ------------------------------------------------------------------
    # Built-in functions
    # ------------------------------------------------------------------

    LOG2E = 0x3FB8AA3B
    LN2 = 0x3F317218
    HALF = 0x3F000000
    TWO = 0x40000000
    THREE = 0x40400000
    PI = 0x40490FDB
    HALF_PI = 0x3FC90FDB
    QUARTER_PI = 0x3F490FDB
    INFINITY = 0x7F800000
    BYTE_MAX = 0x437F0000
    TAN_3PI_8 = 0x401A827A
    TAN_PI_8 = 0x3ED413CD
    TANH_SPLIT = 0x3F200000
    # Cephes single-precision minimax coefficients, highest power first.
    ATAN: ClassVar[tuple[int, ...]] = (0x3DA4F0D1, 0xBE0E1B85, 0x3E4C925F, 0xBEAAAA2A)
    ASIN: ClassVar[tuple[int, ...]] = (0x3D2CB352, 0x3CC617E3, 0x3D3A3EC7, 0x3D9980F6, 0x3E2AAAE4)
    SINH: ClassVar[tuple[int, ...]] = (0x39559E2F, 0x3C087BBE, 0x3E2AAACC)
    TANH: ClassVar[tuple[int, ...]] = (0xBBBAF0EA, 0x3CA9134E, 0xBD5C1E2D, 0x3E088393, 0xBEAAAA99)

    def _builtin(self, instruction: IRGpuInstruction) -> None:
        name = instruction.text
        if name == "workgroupBarrier":
            self._emit(self.SYNC, [], self.SYNC_GROUP_SHARED)
            return
        if name == "discardPixel":
            self._emit(self.DISCARD, [self._immediate([self.TRUE])], self.TEST_NONZERO)
            return
        arguments = [self._value(number) for number in instruction.operands]
        if not arguments:
            self._fail("built-in '" + name + "' has no arguments")
        first = arguments[0]
        result = self._new_value(instruction.type)
        if name == "transpose":
            size = first.type.rows
            for column in range(size):
                for row in range(size):
                    self._emit(
                        self.MOV,
                        [
                            self._destination(result.parts[column][0], 1 << row),
                            self._component(first.parts[row][0], column),
                        ],
                    )
        elif name == "determinant":
            self._determinant(result.parts[0][0], first)
        elif name in ("dot", "length", "distance", "normalize", "reflect", "cross", "pack4x8unorm", "unpack4x8unorm"):
            self._geometric(name, result, arguments)
        else:
            register, width = result.parts[0]
            sources = [self._source(argument, 0, width) for argument in arguments]
            scalar = first.type.scalar if first.type is not None else None
            self._componentwise(name, register, width, scalar, sources, arguments)
        self._bind(instruction.result, result)

    def _componentwise(
        self,
        name: str,
        register: int,
        width: int,
        scalar: IRGpuScalar | None,
        sources: list[DxbcOperand],
        arguments: list[DxbcValue],
    ) -> None:
        def source(index: int) -> DxbcOperand:
            return self._source(arguments[index], 0, width)

        floating = scalar is IRGpuScalar.FLOAT
        signed = scalar is IRGpuScalar.INT
        if name == "abs":
            if floating:
                self._alu(self.MOV, register, width, [self._absolute(source(0))])
            elif signed:
                self._alu(self.INEG, register, width, [source(0)])
                self._alu(self.IMAX, register, width, [source(0), self._register(register)])
            else:
                self._alu(self.MOV, register, width, [source(0)])
        elif name == "min" or name == "max" or name == "clamp":
            low = self.MIN if floating else (self.IMIN if signed else self.UMIN)
            high = self.MAX if floating else (self.IMAX if signed else self.UMAX)
            if name == "min":
                self._alu(low, register, width, [source(0), source(1)])
            elif name == "max":
                self._alu(high, register, width, [source(0), source(1)])
            else:
                self._alu(high, register, width, [source(0), source(1)])
                self._alu(low, register, width, [self._register(register), source(2)])
        elif name == "sign":
            self._sign(register, width, source(0), floating)
        elif name in (
            "floor",
            "ceil",
            "trunc",
            "fract",
            "sqrt",
            "inverseSqrt",
            "exp2",
            "log2",
            "saturate",
            "countOneBits",
            "reverseBits",
        ):
            opcodes = {
                "floor": self.ROUND_NI,
                "ceil": self.ROUND_PI,
                "trunc": self.ROUND_Z,
                "fract": self.FRC,
                "sqrt": self.SQRT,
                "inverseSqrt": self.RSQ,
                "exp2": self.EXP,
                "log2": self.LOG,
                "saturate": self.MOV,
                "countOneBits": self.COUNTBITS,
                "reverseBits": self.BFREV,
            }
            self._alu(opcodes[name], register, width, [source(0)], controls=self.SATURATE if name == "saturate" else 0)
        elif name == "round":
            # sign(x) * floor(|x| + 0.5)
            magnitude = self._scratch()
            self._alu(self.ADD, magnitude, width, [self._absolute(source(0)), self._bits(self.HALF, width)], True)
            self._alu(self.ROUND_NI, magnitude, width, [self._register(magnitude)])
            self._sign(register, width, source(0), True)
            self._alu(self.MUL, register, width, [self._register(register), self._register(magnitude)], True)
            self._release([magnitude])
        elif name == "exp":
            self._alu(self.MUL, register, width, [source(0), self._bits(self.LOG2E, width)], True)
            self._alu(self.EXP, register, width, [self._register(register)])
        elif name == "log":
            self._alu(self.LOG, register, width, [source(0)])
            self._alu(self.MUL, register, width, [self._register(register), self._bits(self.LN2, width)], True)
        elif name == "pow":
            self._alu(self.LOG, register, width, [source(0)])
            self._alu(self.MUL, register, width, [self._register(register), source(1)], True)
            self._alu(self.EXP, register, width, [self._register(register)])
        elif name == "sin":
            self._emit(self.SINCOS, [self._destination(register, self._mask(width)), self._null(), source(0)])
        elif name == "cos":
            self._emit(self.SINCOS, [self._null(), self._destination(register, self._mask(width)), source(0)])
        elif name == "tan":
            cosine = self._scratch()
            self._emit(
                self.SINCOS,
                [
                    self._destination(register, self._mask(width)),
                    self._destination(cosine, self._mask(width)),
                    source(0),
                ],
            )
            self._alu(self.DIV, register, width, [self._register(register), self._register(cosine)], True)
            self._release([cosine])
        elif name == "atan":
            self._atan(register, width, source(0))
        elif name == "atan2":
            self._atan2(register, width, source(0), source(1))
        elif name == "asin" or name == "acos":
            self._arcsine(register, width, source(0), name == "acos")
        elif name == "sinh" or name == "cosh" or name == "tanh":
            self._hyperbolic(name, register, width, source(0))
        elif name == "mix":
            self._alu(self.ADD, register, width, [source(1), self._negated(source(0))], True)
            self._alu(self.MUL, register, width, [self._register(register), source(2)], True)
            self._alu(self.ADD, register, width, [source(0), self._register(register)], True)
        elif name == "step":
            self._alu(self.LT, register, width, [source(1), source(0)])
            self._alu(
                self.MOVC,
                register,
                width,
                [self._register(register), self._bits(0, width), self._bits(self.FLOAT_ONE, width)],
            )
        elif name == "smoothstep":
            span = self._scratch()
            self._alu(self.ADD, register, width, [source(2), self._negated(source(0))], True)
            self._alu(self.ADD, span, width, [source(1), self._negated(source(0))], True)
            self._alu(self.DIV, register, width, [self._register(register), self._register(span)], True, self.SATURATE)
            self._alu(self.MUL, span, width, [self._register(register), self._bits(self.TWO, width)], True)
            self._alu(self.ADD, span, width, [self._bits(self.THREE, width), self._negated(self._register(span))], True)
            self._alu(self.MUL, register, width, [self._register(register), self._register(register)], True)
            self._alu(self.MUL, register, width, [self._register(register), self._register(span)], True)
            self._release([span])
        elif name == "fma":
            self._alu(self.MAD, register, width, [source(0), source(1), source(2)])
        elif name == "uintBitsToFloat" or name == "floatBitsToUint":
            self._alu(self.MOV, register, width, [source(0)])
        elif name == "isNan":
            self._alu(self.NE, register, width, [source(0), source(0)])
        elif name == "isInf":
            self._alu(self.EQ, register, width, [self._absolute(source(0)), self._bits(self.INFINITY, width)])
        else:
            self._fail("DXBC has no built-in '" + name + "'")

    def _sign(self, register: int, width: int, value: DxbcOperand, floating: bool) -> None:
        positive = self._scratch()
        less = self.LT if floating else self.ILT
        self._alu(less, positive, width, [self._bits(0, width), value])
        self._alu(less, register, width, [value, self._bits(0, width)])
        self._alu(
            self.IADD, register, width, [self._register(register), self._negated(self._register(positive), False)]
        )
        if floating:
            self._alu(self.ITOF, register, width, [self._register(register)])
        self._release([positive])

    def _polynomial(self, register: int, width: int, variable: int, coefficients: tuple[int, ...]) -> None:
        """Horner's rule, every step rounded on its own."""
        self._alu(self.MOV, register, width, [self._bits(coefficients[0], width)])
        for coefficient in coefficients[1:]:
            self._alu(self.MUL, register, width, [self._register(register), self._register(variable)], True)
            self._alu(self.ADD, register, width, [self._register(register), self._bits(coefficient, width)], True)

    def _copy_sign(self, register: int, width: int, value: DxbcOperand) -> None:
        """Negates the result where ``value`` is negative."""
        negative = self._scratch()
        self._alu(self.LT, negative, width, [value, self._bits(0, width)])
        self._alu(
            self.MOVC,
            register,
            width,
            [self._register(negative), self._negated(self._register(register)), self._register(register)],
        )
        self._release([negative])

    def _atan(self, register: int, width: int, value: DxbcOperand) -> None:
        """Cephes atanf: reduce |x| by tan(3pi/8) and tan(pi/8), then a degree-9 odd polynomial."""
        magnitude = self._scratch()
        reduced = self._scratch()
        other = self._scratch()
        test = self._scratch()
        offset = self._scratch()
        self._alu(self.MOV, magnitude, width, [self._absolute(value)])
        # (|x| - 1) / (|x| + 1) above tan(pi/8).
        self._alu(self.ADD, reduced, width, [self._register(magnitude), self._bits(0xBF800000, width)], True)
        self._alu(self.ADD, other, width, [self._register(magnitude), self._bits(self.FLOAT_ONE, width)], True)
        self._alu(self.DIV, reduced, width, [self._register(reduced), self._register(other)], True)
        self._alu(self.LT, test, width, [self._bits(self.TAN_PI_8, width), self._register(magnitude)])
        self._alu(self.MOVC, reduced, width, [self._register(test), self._register(reduced), self._register(magnitude)])
        self._alu(
            self.MOVC, offset, width, [self._register(test), self._bits(self.QUARTER_PI, width), self._bits(0, width)]
        )
        # -1 / |x| above tan(3pi/8).
        self._alu(self.DIV, other, width, [self._bits(0xBF800000, width), self._register(magnitude)], True)
        self._alu(self.LT, test, width, [self._bits(self.TAN_3PI_8, width), self._register(magnitude)])
        self._alu(self.MOVC, reduced, width, [self._register(test), self._register(other), self._register(reduced)])
        self._alu(
            self.MOVC, offset, width, [self._register(test), self._bits(self.HALF_PI, width), self._register(offset)]
        )
        # offset + (p(z) * z * x + x) with z = x * x.
        self._alu(self.MUL, other, width, [self._register(reduced), self._register(reduced)], True)
        self._polynomial(register, width, other, self.ATAN)
        self._alu(self.MUL, register, width, [self._register(register), self._register(other)], True)
        self._alu(self.MUL, register, width, [self._register(register), self._register(reduced)], True)
        self._alu(self.ADD, register, width, [self._register(register), self._register(reduced)], True)
        self._alu(self.ADD, register, width, [self._register(offset), self._register(register)], True)
        self._copy_sign(register, width, value)
        self._release([magnitude, reduced, other, test, offset])

    def _atan2(self, register: int, width: int, y: DxbcOperand, x: DxbcOperand) -> None:
        """atan(y / x), moved by pi into the left half-plane."""
        quotient = self._scratch()
        turn = self._scratch()
        test = self._scratch()
        self._alu(self.DIV, quotient, width, [y, x], True)
        self._atan(register, width, self._register(quotient))
        self._alu(self.LT, test, width, [y, self._bits(0, width)])
        self._alu(
            self.MOVC, turn, width, [self._register(test), self._bits(0xC0490FDB, width), self._bits(self.PI, width)]
        )
        self._alu(self.LT, test, width, [x, self._bits(0, width)])
        self._alu(self.MOVC, turn, width, [self._register(test), self._register(turn), self._bits(0, width)])
        self._alu(self.ADD, register, width, [self._register(register), self._register(turn)], True)
        self._release([quotient, turn, test])

    def _arcsine(self, register: int, width: int, value: DxbcOperand, cosine: bool) -> None:
        """Cephes asinf and acosf: a polynomial near zero, sqrt((1 - |x|) / 2) above one half."""
        magnitude = self._scratch()
        big = self._scratch()
        z = self._scratch()
        s = self._scratch()
        other = self._scratch()
        self._alu(self.MOV, magnitude, width, [self._absolute(value)])
        self._alu(self.LT, big, width, [self._bits(self.HALF, width), self._register(magnitude)])
        self._alu(
            self.ADD, other, width, [self._bits(self.FLOAT_ONE, width), self._negated(self._register(magnitude))], True
        )
        self._alu(self.MUL, other, width, [self._register(other), self._bits(self.HALF, width)], True)
        self._alu(self.SQRT, s, width, [self._register(other)])
        small_argument = value if cosine else self._register(magnitude)
        self._alu(self.MUL, z, width, [small_argument, small_argument], True)
        self._alu(self.MOVC, z, width, [self._register(big), self._register(other), self._register(z)])
        self._alu(self.MOVC, s, width, [self._register(big), self._register(s), small_argument])
        self._polynomial(register, width, z, self.ASIN)
        self._alu(self.MUL, register, width, [self._register(register), self._register(z)], True)
        self._alu(self.MUL, register, width, [self._register(register), self._register(s)], True)
        self._alu(self.ADD, register, width, [self._register(register), self._register(s)], True)
        # `other` is twice the core.
        self._alu(self.ADD, other, width, [self._register(register), self._register(register)], True)
        if cosine:
            self._alu(self.ADD, z, width, [self._bits(self.PI, width), self._negated(self._register(other))], True)
            self._alu(self.LT, s, width, [self._bits(0, width), value])
            self._alu(self.MOVC, z, width, [self._register(s), self._register(other), self._register(z)])
            self._alu(
                self.ADD,
                register,
                width,
                [self._bits(self.HALF_PI, width), self._negated(self._register(register))],
                True,
            )
            self._alu(self.MOVC, register, width, [self._register(big), self._register(z), self._register(register)])
        else:
            self._alu(
                self.ADD, other, width, [self._bits(self.HALF_PI, width), self._negated(self._register(other))], True
            )
            self._alu(
                self.MOVC, register, width, [self._register(big), self._register(other), self._register(register)]
            )
            self._copy_sign(register, width, value)
        self._release([magnitude, big, z, s, other])

    def _hyperbolic(self, name: str, register: int, width: int, value: DxbcOperand) -> None:
        """Cephes sinhf, coshf and tanhf: exponentials, and odd polynomials near zero."""
        magnitude = self._scratch()
        exponential = self._scratch()
        other = self._scratch()
        self._alu(self.MOV, magnitude, width, [self._absolute(value)])
        if name == "tanh":
            # 1 - 2 / (e^(2|x|) + 1)
            self._alu(self.MUL, exponential, width, [self._register(magnitude), self._bits(0x4038AA3B, width)], True)
            self._alu(self.EXP, exponential, width, [self._register(exponential)])
            self._alu(
                self.ADD, exponential, width, [self._register(exponential), self._bits(self.FLOAT_ONE, width)], True
            )
            self._alu(self.DIV, exponential, width, [self._bits(self.TWO, width), self._register(exponential)], True)
            self._alu(
                self.ADD,
                exponential,
                width,
                [self._bits(self.FLOAT_ONE, width), self._negated(self._register(exponential))],
                True,
            )
            self._copy_sign(exponential, width, value)
            coefficients = self.TANH
            split = self.TANH_SPLIT
        else:
            # e^|x| / 2 -+ e^-|x| / 2
            self._alu(self.MUL, exponential, width, [self._register(magnitude), self._bits(self.LOG2E, width)], True)
            self._alu(self.EXP, exponential, width, [self._register(exponential)])
            self._alu(self.DIV, other, width, [self._bits(self.HALF, width), self._register(exponential)], True)
            self._alu(self.MUL, exponential, width, [self._register(exponential), self._bits(self.HALF, width)], True)
            if name == "cosh":
                self._alu(self.ADD, register, width, [self._register(exponential), self._register(other)], True)
                self._release([magnitude, exponential, other])
                return
            self._alu(
                self.ADD, exponential, width, [self._register(exponential), self._negated(self._register(other))], True
            )
            self._copy_sign(exponential, width, value)
            coefficients = self.SINH
            split = self.FLOAT_ONE
        self._alu(self.MUL, other, width, [value, value], True)
        self._polynomial(register, width, other, coefficients)
        self._alu(self.MUL, register, width, [self._register(register), self._register(other)], True)
        self._alu(self.MUL, register, width, [self._register(register), value], True)
        self._alu(self.ADD, register, width, [self._register(register), value], True)
        self._alu(self.LT, other, width, [self._register(magnitude), self._bits(split, width)])
        self._alu(
            self.MOVC, register, width, [self._register(other), self._register(register), self._register(exponential)]
        )
        self._release([magnitude, exponential, other])

    def _dot(self, target: int, first: DxbcValue, second: DxbcValue, count: int) -> None:
        """target.x = sum of products in component order, every operation rounded on its own."""
        product = self._scratch()
        for component in range(count):
            a = self._component(first.parts[0][0], component) if first.literal < 0 else self._immediate([first.literal])
            b = (
                self._component(second.parts[0][0], component)
                if second.literal < 0
                else self._immediate([second.literal])
            )
            if component == 0:
                self._alu(self.MUL, target, 1, [a, b], True)
            else:
                self._alu(self.MUL, product, 1, [a, b], True)
                self._alu(self.ADD, target, 1, [self._select(target, 0), self._select(product, 0)], True)
        self._release([product])

    def _geometric(self, name: str, result: DxbcValue, arguments: list[DxbcValue]) -> None:
        first = arguments[0]
        width = self._width(first.type)
        register = result.parts[0][0]
        if name == "dot":
            self._dot(register, first, arguments[1], width)
        elif name == "length" or name == "distance":
            value = first
            difference = None
            if name == "distance":
                difference = self._new_value(first.type)
                self._alu(
                    self.ADD,
                    difference.parts[0][0],
                    width,
                    [self._source(first, 0, width), self._negated(self._source(arguments[1], 0, width))],
                    True,
                )
                value = difference
            if width == 1:
                self._alu(self.MOV, register, 1, [self._absolute(self._source(value, 0, 1))])
            else:
                self._dot(register, value, value, width)
                self._alu(self.SQRT, register, 1, [self._select(register, 0)])
            if difference is not None:
                self._drop(difference)
        elif name == "normalize":
            if width == 1:
                self._sign(register, 1, self._source(first, 0, 1), True)
                return
            length = self._scratch()
            self._dot(length, first, first, width)
            self._alu(self.SQRT, length, 1, [self._select(length, 0)])
            self._alu(self.DIV, register, width, [self._source(first, 0, width), self._component(length, 0)], True)
            self._release([length])
        elif name == "reflect":
            normal = arguments[1]
            twice = self._scratch()
            if width == 1:
                # I - 2 * N * N * I
                self._alu(self.MUL, twice, 1, [self._bits(self.TWO, 1), self._source(normal, 0, 1)], True)
                self._alu(self.MUL, twice, 1, [self._select(twice, 0), self._source(normal, 0, 1)], True)
                self._alu(self.MUL, twice, 1, [self._select(twice, 0), self._source(first, 0, 1)], True)
                self._alu(
                    self.ADD, register, 1, [self._source(first, 0, 1), self._negated(self._select(twice, 0))], True
                )
            else:
                self._dot(twice, normal, first, width)
                self._alu(self.MUL, twice, 1, [self._bits(self.TWO, 1), self._select(twice, 0)], True)
                self._alu(self.MUL, register, width, [self._component(twice, 0), self._source(normal, 0, width)], True)
                self._alu(
                    self.ADD,
                    register,
                    width,
                    [self._source(first, 0, width), self._negated(self._register(register))],
                    True,
                )
            self._release([twice])
        elif name == "cross":
            other = self._scratch()
            a = first.parts[0][0]
            b = arguments[1].parts[0][0]
            yzx = 1 | 2 << 2 | 0 << 4 | 1 << 6
            zxy = 2 | 0 << 2 | 1 << 4 | 2 << 6
            self._alu(self.MUL, register, 3, [self._swizzle(a, yzx), self._swizzle(b, zxy)], True)
            self._alu(self.MUL, other, 3, [self._swizzle(a, zxy), self._swizzle(b, yzx)], True)
            self._alu(self.ADD, register, 3, [self._register(register), self._negated(self._register(other))], True)
            self._release([other])
        elif name == "pack4x8unorm":
            bytes_register = self._scratch()
            self._alu(self.MOV, bytes_register, 4, [self._source(first, 0, 4)], controls=self.SATURATE)
            self._alu(self.MUL, bytes_register, 4, [self._register(bytes_register), self._bits(self.BYTE_MAX, 4)], True)
            self._alu(self.ROUND_NE, bytes_register, 4, [self._register(bytes_register)])
            self._alu(self.FTOU, bytes_register, 4, [self._register(bytes_register)])
            self._alu(self.ISHL, bytes_register, 4, [self._register(bytes_register), self._immediate([0, 8, 16, 24])])
            self._alu(self.OR, register, 1, [self._select(bytes_register, 0), self._select(bytes_register, 1)])
            self._alu(self.OR, register, 1, [self._select(register, 0), self._select(bytes_register, 2)])
            self._alu(self.OR, register, 1, [self._select(register, 0), self._select(bytes_register, 3)])
            self._release([bytes_register])
        else:
            word = self._source(first, 0, 4)
            self._alu(self.UBFE, register, 4, [self._immediate([8, 8, 8, 8]), self._immediate([0, 8, 16, 24]), word])
            self._alu(self.UTOF, register, 4, [self._register(register)])
            self._alu(self.DIV, register, 4, [self._register(register), self._bits(self.BYTE_MAX, 4)], True)

    def _minor(self, target: int, a: DxbcOperand, b: DxbcOperand, c: DxbcOperand, d: DxbcOperand) -> None:
        """target.x = a * b - c * d, three rounded operations."""
        other = self._scratch()
        self._alu(self.MUL, target, 1, [a, b], True)
        self._alu(self.MUL, other, 1, [c, d], True)
        self._alu(self.ADD, target, 1, [self._select(target, 0), self._negated(self._select(other, 0))], True)
        self._release([other])

    def _determinant(self, register: int, matrix: DxbcValue) -> None:
        size = matrix.type.rows

        def m(index: int) -> DxbcOperand:
            return self._component(matrix.parts[index // size][0], index % size)

        def r(scratch: int) -> DxbcOperand:
            return self._select(scratch, 0)

        product = self._scratch()
        if size == 3:
            minors = [self._scratch() for _ in range(3)]
            self._minor(minors[0], m(4), m(8), m(5), m(7))
            self._minor(minors[1], m(3), m(8), m(5), m(6))
            self._minor(minors[2], m(3), m(7), m(4), m(6))
            terms = [(m(0), minors[0], 1), (m(1), minors[1], -1), (m(2), minors[2], 1)]
        else:
            pairs = [
                ((0, 5, 1, 4), (10, 15, 11, 14), 1),
                ((0, 6, 2, 4), (9, 15, 11, 13), -1),
                ((0, 7, 3, 4), (9, 14, 10, 13), 1),
                ((1, 6, 2, 5), (8, 15, 11, 12), 1),
                ((1, 7, 3, 5), (8, 14, 10, 12), -1),
                ((2, 7, 3, 6), (8, 13, 9, 12), 1),
            ]
            minors = []
            terms = []
            lower: list[int] = []
            for upper_indices, _, _ in pairs:
                scratch = self._scratch()
                self._minor(scratch, *(m(index) for index in upper_indices))
                minors.append(scratch)
            for _, lower_indices, _ in reversed(pairs):
                scratch = self._scratch()
                self._minor(scratch, *(m(index) for index in lower_indices))
                lower.insert(0, scratch)
            for position, (_, _, sign) in enumerate(pairs):
                terms.append((r(minors[position]), lower[position], sign))
            minors.extend(lower)
        for position, (a, scratch, sign) in enumerate(terms):
            if position == 0:
                self._alu(self.MUL, register, 1, [a, r(scratch)], True)
            else:
                self._alu(self.MUL, product, 1, [a, r(scratch)], True)
                operand = r(product) if sign > 0 else self._negated(r(product))
                self._alu(self.ADD, register, 1, [self._select(register, 0), operand], True)
        self._release([product, *minors])

    # ------------------------------------------------------------------
    # Textures and atomics
    # ------------------------------------------------------------------

    def _texture(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        resource = self._resource(instruction.index)
        storage = resource.kind is IRGpuResourceKind.STORAGE_TEXTURE
        if resource.kind not in (
            IRGpuResourceKind.TEXTURE,
            IRGpuResourceKind.STORAGE_TEXTURE,
            IRGpuResourceKind.SAMPLED_TEXTURE,
        ):
            self._fail(op.value + " #" + str(instruction.index) + " is not a texture")
        view = (
            DxbcOperand(self.UAV, 4, 1, self.IDENTITY).index(resource.slot)
            if storage
            else DxbcOperand(self.RESOURCE, 4, 1, self.IDENTITY).index(resource.slot)
        )
        if op is IRGpuOp.TEXTURE_SIZE:
            result = self._new_value(instruction.type)
            register, width = result.parts[0]
            self._emit(
                self.RESINFO,
                [self._destination(register, self._mask(width)), self._immediate([0]), view],
                self.RESINFO_UINT,
            )
            self._bind(instruction.result, result)
            return
        if op is IRGpuOp.TEXTURE_STORE:
            address = self._coordinates(instruction, 2, False)
            target = DxbcOperand(self.UAV, 4, 0, 0xF).index(resource.slot)
            self._emit(
                self.STORE_UAV_TYPED,
                [target, self._register(address), self._source(self._operand(instruction, 2), 0, 4)],
            )
            self._release([address])
            return
        result = self._new_value(instruction.type)
        register = result.parts[0][0]
        if op is IRGpuOp.TEXTURE_LOAD:
            count = 3 if resource.dimension in (2, 3) else 2
            address = self._coordinates(instruction, count, not storage)
            self._emit(
                self.LD_UAV_TYPED if storage else self.LD,
                [self._destination(register, 0xF), self._register(address), view],
            )
            self._release([address])
        else:
            sampler = DxbcOperand(self.SAMPLER).index(int(instruction.text))
            coordinates = self._scratch()
            uv = self._operand(instruction, 0)
            # A volume takes three coordinates, a 2D texture or array two.
            width = 3 if resource.dimension == 3 else 2
            self._alu(self.MOV, coordinates, width, [self._source(uv, 0, width)])
            following = 1
            if resource.dimension == 2:
                layer = self._operand(instruction, 1)
                layer_type = layer.type
                if layer_type is not None and layer_type.scalar is IRGpuScalar.INT:
                    self._emit(self.ITOF, [self._destination(coordinates, 4), self._source(layer, 0, 1)])
                elif layer_type is not None and layer_type.scalar is IRGpuScalar.UINT:
                    self._emit(self.UTOF, [self._destination(coordinates, 4), self._source(layer, 0, 1)])
                else:
                    self._emit(self.MOV, [self._destination(coordinates, 4), self._source(layer, 0, 1)])
                following = 2
            if op is IRGpuOp.TEXTURE_SAMPLE_LEVEL:
                level = self._operand(instruction, following)
                self._emit(
                    self.SAMPLE_L,
                    [
                        self._destination(register, 0xF),
                        self._register(coordinates),
                        view,
                        sampler,
                        self._scalar_source(level),
                    ],
                )
            else:
                self._emit(self.SAMPLE, [self._destination(register, 0xF), self._register(coordinates), view, sampler])
            self._release([coordinates])
        self._bind(instruction.result, result)

    def _coordinates(self, instruction: IRGpuInstruction, count: int, level: bool) -> int:
        """The first ``count`` integer operands in one register, and mip level 0 after them for ``ld``."""
        register = self._scratch()
        for position in range(count):
            self._emit(
                self.MOV,
                [self._destination(register, 1 << position), self._source(self._operand(instruction, position), 0, 4)],
            )
        if level:
            self._emit(self.MOV, [self._destination(register, 0xF & ~self._mask(count)), self._immediate([0, 0, 0, 0])])
        return register

    _ATOMIC_OPCODES: ClassVar[dict[str, int]] = {
        "add": IMM_ATOMIC_IADD,
        "sub": IMM_ATOMIC_IADD,
        "and": IMM_ATOMIC_AND,
        "or": IMM_ATOMIC_OR,
        "xor": IMM_ATOMIC_XOR,
        "exchange": IMM_ATOMIC_EXCH,
    }

    def _atomic(self, instruction: IRGpuInstruction) -> None:
        reference = self._reference(instruction.operands[0])
        type = reference.type
        if type is None or type.kind is not IRGpuTypeKind.ATOMIC:
            self._fail(instruction.op.value + " needs an atomic reference")
        if reference.space not in ("buffer", "shared"):
            self._fail(instruction.op.value + " needs a buffer or workgroup atomic")
        address, scratch = self._address(reference, 0)
        if instruction.op is IRGpuOp.ATOMIC_LOAD:
            result = self._new_value(self._scalar_type(type.scalar))
            self._emit(
                self.LD_RAW,
                [self._destination(result.parts[0][0], 1), address, self._memory(reference, self.IDENTITY, 0, False)],
            )
        else:
            value = self._operand(instruction, 1)
            operand = self._source(value, 0, 1)
            if instruction.op is IRGpuOp.ATOMIC_STORE:
                opcode = self.IMM_ATOMIC_EXCH
            elif instruction.text in ("min", "max"):
                signed = type.scalar is IRGpuScalar.INT
                if instruction.text == "min":
                    opcode = self.IMM_ATOMIC_IMIN if signed else self.IMM_ATOMIC_UMIN
                else:
                    opcode = self.IMM_ATOMIC_IMAX if signed else self.IMM_ATOMIC_UMAX
            elif instruction.text in self._ATOMIC_OPCODES:
                opcode = self._ATOMIC_OPCODES[instruction.text]
            else:
                self._fail("unknown atomic update '" + instruction.text + "'")
                return
            negated = -1
            if instruction.text == "sub":
                negated = self._scratch()
                self._emit(self.INEG, [self._destination(negated, 1), operand])
                operand = self._select(negated, 0)
            result = self._new_value(self._scalar_type(type.scalar))
            target = self._memory(reference, 0, 0xF, True)
            self._emit(opcode, [self._destination(result.parts[0][0], 1), target, address, operand])
            if negated >= 0:
                self._release([negated])
            if instruction.op is IRGpuOp.ATOMIC_STORE:
                self._drop(result)
                result = None
        if scratch >= 0:
            self._release([scratch])
        if result is not None:
            self._bind(instruction.result, result)

    # ------------------------------------------------------------------
    # Encoding
    # ------------------------------------------------------------------

    def _operand_words(self, operand: DxbcOperand, base: int, words: list[int]) -> None:
        token = 0
        if operand.components == 1:
            token = 1
        elif operand.components == 4:
            token = 2 | operand.mode << 2 | operand.bits << 4
        token |= operand.kind << 12
        token |= len(operand.indices) << 20
        for dimension, relative in enumerate(operand.relative):
            if relative is not None:
                representation = 3 if operand.indices[dimension] != 0 else 2
                token |= representation << (22 + 3 * dimension)
        if operand.modifier:
            token |= 1 << 31
        words.append(token)
        if operand.modifier:
            words.append(1 | operand.modifier << 6)
        for dimension, value in enumerate(operand.indices):
            relative = operand.relative[dimension]
            if operand.kind == self.TEMP and not operand.fixed:
                value += base
            if relative is None or value != 0:
                words.append(value & 0xFFFFFFFF)
            if relative is not None:
                self._operand_words(relative, base, words)
        words.extend(operand.values)

    def _encode(self, program: list[int], instruction: DxbcInstruction, base: int) -> None:
        words: list[int] = []
        for operand in instruction.operands:
            self._operand_words(operand, base, words)
        words.extend(instruction.words)
        length = 1 + len(words)
        program.append(instruction.opcode | instruction.controls | length << 24)
        program.extend(words)

    def _encode_all(self, program: list[int], code: list[DxbcInstruction], base: int) -> None:
        for instruction in code:
            self._encode(program, instruction, base)

    def _signature_chunk(self, elements: list[tuple[str, int, int, int, int, int]], output: bool) -> bytes:
        header = struct.pack("<II", len(elements), 8)
        strings = b""
        names: dict[str, int] = {}
        table_start = 8 + 24 * len(elements)
        for element in elements:
            if element[0] not in names:
                names[element[0]] = table_start + len(strings)
                strings += element[0].encode("ascii") + b"\0"
        body = b""
        for name, index, system, scalar, register, width in elements:
            mask = self._mask(width)
            used = 0 if output else mask
            body += struct.pack("<IIIIII", names[name], index, system, scalar, register, mask | used << 8)
        data = header + body + strings
        return data + bytes((4 - len(data) % 4) % 4)

    def _container(self, program: list[int]) -> list[int]:
        version = self._program_type() << 16 | 5 << 4
        shader = struct.pack("<II", version, len(program) + 2) + b"".join(struct.pack("<I", word) for word in program)
        chunks = [
            (b"ISGN", self._signature_chunk(self._input_signature(), False)),
            (b"OSGN", self._signature_chunk(self._output_signature(), True)),
            (b"SHEX", shader),
        ]
        offset = 32 + 4 * len(chunks)
        offsets = []
        for _, data in chunks:
            offsets.append(offset)
            offset += 8 + len(data)
        container = b"DXBC" + bytes(16) + struct.pack("<III", 1, offset, len(chunks))
        container += b"".join(struct.pack("<I", value) for value in offsets)
        for tag, data in chunks:
            container += tag + struct.pack("<I", len(data)) + data
        checksum = DxbcChecksum.compute(container)
        container = container[:4] + b"".join(struct.pack("<I", word) for word in checksum) + container[20:]
        return [int.from_bytes(container[index : index + 4], "little") for index in range(0, len(container), 4)]
