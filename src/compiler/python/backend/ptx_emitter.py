"""PTX text for one compute entry of an IRGpuModule (the CUDA payload).

The emitter formats: every decision was taken in Stage 4 and is in the IR.
What it owns is the representation of a value in PTX. A value is its scalar
leaves, in layout order, one register each; a reference is either the
registers of a local that is never indexed dynamically or an address in one
of PTX's state spaces. Structured regions become branches to the labels the
IR already assigned.

The kernel's parameters are the uniform block by value, when the entry has
one, then one 64-bit device pointer per buffer in slot order, which is the
order the CUDA driver passes them to ``cuLaunchKernel``.
"""

from __future__ import annotations

from typing import ClassVar

from src.compiler.python.backend.gpu_shaders import GpuEmissionError
from src.compiler.python.ir.nodes import (
    IRGpuEntry,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuOp,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuStage,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)


class PtxValue:
    """The registers of a value, or a reference to storage.

    A reference with an empty ``space`` names the registers of a local. Any
    other reference is ``[base + offset]`` or ``[symbol + offset]`` in the
    state space ``space``. ``literal`` is the text of an integer constant, so
    an index that is one costs no address arithmetic.
    """

    def __init__(self, type: IRGpuType) -> None:
        self.type = type
        self.registers: list[str] = []
        self.is_reference = False
        self.space = ""
        self.symbol = ""
        self.base = ""
        self.offset = 0
        self.literal = ""


class PtxRegion:
    """One open ``if``, ``loop`` or ``switch`` and the labels it branches to."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.header_label = 0
        self.else_label = 0
        self.merge_label = 0
        self.has_else = False
        self.merge_used = False


class PtxEmitter:
    """Formats one compute entry, its helpers and the math routines it uses."""

    _ZERO: ClassVar[str] = "0f00000000"
    _HALF: ClassVar[str] = "0f3F000000"
    _ONE: ClassVar[str] = "0f3F800000"
    _TWO: ClassVar[str] = "0f40000000"
    _THREE: ClassVar[str] = "0f40400000"
    _INFINITY: ClassVar[str] = "0f7F800000"

    # The routines of the math prelude in emission order: the four f64 cores,
    # then the f32 functions of the language's built-in table that PTX has no
    # correctly rounded instruction for.
    _MATH_ORDER: ClassVar[tuple[str, ...]] = (
        "exp64",
        "log64",
        "trig64",
        "atan64",
        "exp",
        "exp2",
        "log",
        "log2",
        "pow",
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "atan",
        "atan2",
        "sinh",
        "cosh",
        "tanh",
    )

    def __init__(self) -> None:
        self._module: IRGpuModule = IRGpuModule()
        self._entry: IRGpuEntry = IRGpuEntry()
        self._structs: dict[str, IRGpuStruct] = {}
        self._lines: list[str] = []
        self._body: list[str] = []
        self._counts: dict[str, int] = {}
        self._values: list[PtxValue | None] = []
        self._locals: list[PtxValue] = []
        self._local_lines: list[str] = []
        self._params: list[PtxValue] = []
        self._regions: list[PtxRegion] = []
        self._buffers: dict[int, str] = {}
        self._function: IRGpuFunction = IRGpuFunction()
        self._ordinal = 0
        self._is_entry = False
        self._uniform_copied = False

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> str:
        return cls()._emit_entry(module, entry)

    def _emit_entry(self, module: IRGpuModule, entry: IRGpuEntry) -> str:
        self._module = module
        self._entry = entry
        if entry.stage not in (IRGpuStage.COMPUTE, IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._fail("entry '" + entry.name + "' is not a compute or stage entry")
        for resource in entry.resources:
            if resource.kind != IRGpuResourceKind.UNIFORM_BLOCK and resource.kind != IRGpuResourceKind.BUFFER:
                self._fail("entry '" + entry.name + "' binds the texture or sampler '" + resource.name + "'")
        for index in entry.structs:
            struct = module.structs[index]
            self._structs[struct.name] = struct
        self._lines.append("//")
        self._lines.append("// btrc PTX: " + entry.name)
        self._lines.append("//")
        self._lines.append("")
        self._lines.append(".version 7.0")
        self._lines.append(".target sm_60")
        self._lines.append(".address_size 64")
        self._lines.append("")
        for index in range(len(entry.specializations)):
            self._lines.append(f".const .align 8 .u64 __btrc_spec_{index} = 0x0000000000000000;")
        self._emit_math()
        ordinal = 0
        for index in entry.functions:
            if index != entry.function_index:
                self._emit_function(module.functions[index], ordinal, False)
                ordinal = ordinal + 1
        position = 0
        for shared in entry.shared:
            size = shared.length * self._size_of(shared.element)
            align = self._align_of(shared.element)
            self._lines.append(
                ".shared .align " + str(align) + " .b8 " + self._shared_symbol(position) + "[" + str(size) + "];"
            )
            position = position + 1
        if len(entry.shared) > 0:
            self._lines.append("")
        self._emit_function(module.functions[entry.function_index], ordinal, True)
        self._lines.pop()
        return "\n".join(self._lines) + "\n"

    def _fail(self, message: str) -> None:
        raise GpuEmissionError("PTX: " + message)

    # ------------------------------------------------------------------
    # Layout: the canonical layout of section 2.6, read from the IR.
    # ------------------------------------------------------------------

    def _struct(self, name: str) -> IRGpuStruct:
        if name not in self._structs:
            self._fail("struct '" + name + "' is not listed by entry '" + self._entry.name + "'")
        return self._structs[name]

    def _scalar_size(self, scalar: IRGpuScalar | None) -> int:
        if scalar == IRGpuScalar.BOOL or scalar == IRGpuScalar.UINT8:
            return 1
        if scalar == IRGpuScalar.FLOAT16 or scalar == IRGpuScalar.BFLOAT16:
            return 2
        if scalar == IRGpuScalar.INT64 or scalar == IRGpuScalar.UINT64:
            return 8
        return 4

    def _vector_size(self, rows: int) -> int:
        if rows == 2:
            return 8
        return 16

    def _size_of(self, type: IRGpuType) -> int:
        if type.kind == IRGpuTypeKind.SCALAR:
            return self._scalar_size(type.scalar)
        if type.kind == IRGpuTypeKind.ATOMIC:
            return 4
        if type.kind == IRGpuTypeKind.VECTOR:
            return self._vector_size(type.rows)
        if type.kind == IRGpuTypeKind.MATRIX:
            return type.columns * self._vector_size(type.rows)
        if type.kind == IRGpuTypeKind.ARRAY and type.element is not None:
            return type.length * self._size_of(type.element)
        if type.kind == IRGpuTypeKind.STRUCT:
            return self._struct(type.struct_name).size
        self._fail("a void value has no size")
        return 0

    def _align_of(self, type: IRGpuType) -> int:
        if type.kind == IRGpuTypeKind.SCALAR:
            return self._scalar_size(type.scalar)
        if type.kind == IRGpuTypeKind.ATOMIC:
            return 4
        if type.kind == IRGpuTypeKind.VECTOR or type.kind == IRGpuTypeKind.MATRIX:
            return self._vector_size(type.rows)
        if type.kind == IRGpuTypeKind.ARRAY and type.element is not None:
            return self._align_of(type.element)
        if type.kind == IRGpuTypeKind.STRUCT:
            return self._struct(type.struct_name).align
        self._fail("a void value has no alignment")
        return 0

    def _append_leaves(self, type: IRGpuType, base: int, scalars: list[IRGpuScalar], offsets: list[int]) -> None:
        if type.kind == IRGpuTypeKind.SCALAR or type.kind == IRGpuTypeKind.ATOMIC:
            if type.scalar is None:
                self._fail("a scalar type names no scalar")
                return
            scalars.append(type.scalar)
            offsets.append(base)
        elif type.kind == IRGpuTypeKind.VECTOR:
            if type.scalar is None:
                self._fail("a vector type names no scalar")
                return
            for row in range(type.rows):
                scalars.append(type.scalar)
                offsets.append(base + 4 * row)
        elif type.kind == IRGpuTypeKind.MATRIX:
            if type.scalar is None:
                self._fail("a matrix type names no scalar")
                return
            for column in range(type.columns):
                for row in range(type.rows):
                    scalars.append(type.scalar)
                    offsets.append(base + column * self._vector_size(type.rows) + 4 * row)
        elif type.kind == IRGpuTypeKind.ARRAY and type.element is not None:
            stride = self._size_of(type.element)
            for index in range(type.length):
                self._append_leaves(type.element, base + index * stride, scalars, offsets)
        elif type.kind == IRGpuTypeKind.STRUCT:
            for field in self._struct(type.struct_name).fields:
                self._append_leaves(field.type, base + field.offset, scalars, offsets)

    def _leaf_count(self, type: IRGpuType) -> int:
        scalars: list[IRGpuScalar] = []
        offsets: list[int] = []
        self._append_leaves(type, 0, scalars, offsets)
        return len(scalars)

    def _scalar_type(self, scalar: IRGpuScalar | None) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=scalar)

    def _vector_type(self, scalar: IRGpuScalar | None, rows: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=scalar, rows=rows)

    # ------------------------------------------------------------------
    # Registers and text.
    # ------------------------------------------------------------------

    def _register_class(self, scalar: IRGpuScalar | None) -> str:
        if scalar == IRGpuScalar.BOOL:
            return "p"
        if scalar == IRGpuScalar.INT64 or scalar == IRGpuScalar.UINT64:
            return "rd"
        if scalar == IRGpuScalar.FLOAT:
            return "f"
        if scalar == IRGpuScalar.FLOAT16 or scalar == IRGpuScalar.BFLOAT16:
            return "rs"
        return "r"

    def _register(self, register_class: str) -> str:
        count = self._counts.get(register_class, 0)
        self._counts[register_class] = count + 1
        return "%" + register_class + str(count)

    def _register_for(self, scalar: IRGpuScalar | None) -> str:
        return self._register(self._register_class(scalar))

    def _move_type(self, register_class: str) -> str:
        if register_class == "p":
            return "pred"
        if register_class == "rd":
            return "b64"
        if register_class == "f":
            return "f32"
        if register_class == "rs":
            return "b16"
        return "b32"

    def _memory_type(self, scalar: IRGpuScalar | None) -> str:
        if scalar == IRGpuScalar.BOOL or scalar == IRGpuScalar.UINT8:
            return "u8"
        if scalar == IRGpuScalar.FLOAT16 or scalar == IRGpuScalar.BFLOAT16:
            return "u16"
        if scalar == IRGpuScalar.INT64 or scalar == IRGpuScalar.UINT64:
            return "u64"
        if scalar == IRGpuScalar.FLOAT:
            return "f32"
        return "u32"

    def _is_signed(self, scalar: IRGpuScalar | None) -> bool:
        return scalar == IRGpuScalar.INT or scalar == IRGpuScalar.INT64

    def _emit(self, text: str) -> None:
        self._body.append("    " + text + ";")

    def _raw(self, text: str) -> None:
        self._body.append(text)

    def _op(self, mnemonic: str, register_class: str, operands: str) -> str:
        out = self._register(register_class)
        self._emit(mnemonic + " " + out + ", " + operands)
        return out

    def _label(self, number: int) -> str:
        return "$L" + str(self._ordinal) + "_" + str(number)

    def _shared_symbol(self, index: int) -> str:
        return "__btrc_shared_" + str(index)

    def _local_symbol(self, index: int) -> str:
        return "__btrc_local_" + str(self._ordinal) + "_" + str(index)

    # ------------------------------------------------------------------
    # Memory.
    # ------------------------------------------------------------------

    def _address(self, reference: PtxValue, extra: int) -> str:
        total = reference.offset + extra
        name = reference.base
        if name == "":
            name = reference.symbol
        if total == 0:
            return "[" + name + "]"
        return "[" + name + "+" + str(total) + "]"

    def _load_leaf(self, space: str, address: str, scalar: IRGpuScalar | None) -> str:
        if scalar == IRGpuScalar.BOOL:
            raw = self._op("ld." + space + ".u8", "r", address)
            return self._op("setp.ne.b32", "p", raw + ", 0")
        return self._op("ld." + space + "." + self._memory_type(scalar), self._register_class(scalar), address)

    def _store_leaf(self, space: str, address: str, scalar: IRGpuScalar | None, register: str) -> None:
        if scalar == IRGpuScalar.BOOL:
            raw = self._op("selp.b32", "r", "1, 0, " + register)
            self._emit("st." + space + ".u8 " + address + ", " + raw)
            return
        self._emit("st." + space + "." + self._memory_type(scalar) + " " + address + ", " + register)

    def _copy(self, register: str, scalar: IRGpuScalar | None) -> str:
        register_class = self._register_class(scalar)
        return self._op("mov." + self._move_type(register_class), register_class, register)

    def _load(self, reference: PtxValue, type: IRGpuType) -> PtxValue:
        result = PtxValue(type)
        scalars: list[IRGpuScalar] = []
        offsets: list[int] = []
        self._append_leaves(reference.type, 0, scalars, offsets)
        for index in range(len(scalars)):
            if reference.space == "":
                result.registers.append(self._copy(reference.registers[index], scalars[index]))
            else:
                address = self._address(reference, offsets[index])
                result.registers.append(self._load_leaf(reference.space, address, scalars[index]))
        return result

    def _store(self, reference: PtxValue, value: PtxValue) -> None:
        scalars: list[IRGpuScalar] = []
        offsets: list[int] = []
        self._append_leaves(reference.type, 0, scalars, offsets)
        if len(scalars) != len(value.registers):
            self._fail("a store's value does not have the type of its reference")
        for index in range(len(scalars)):
            if reference.space == "":
                move = self._move_type(self._register_class(scalars[index]))
                self._emit("mov." + move + " " + reference.registers[index] + ", " + value.registers[index])
            else:
                address = self._address(reference, offsets[index])
                self._store_leaf(reference.space, address, scalars[index], value.registers[index])

    def _memory_reference(self, type: IRGpuType, space: str, symbol: str, base: str, offset: int) -> PtxValue:
        reference = PtxValue(type)
        reference.is_reference = True
        reference.space = space
        reference.symbol = symbol
        reference.base = base
        reference.offset = offset
        return reference

    def _register_reference(self, type: IRGpuType, registers: list[str], first: int, count: int) -> PtxValue:
        reference = PtxValue(type)
        reference.is_reference = True
        for index in range(count):
            reference.registers.append(registers[first + index])
        return reference

    def _element(self, reference: PtxValue, index: PtxValue, stride: int, element: IRGpuType) -> PtxValue:
        """Element ``index`` of the storage ``reference`` starts at."""
        if index.literal == "":
            return self._indexed(reference, index, stride, element)
        text = index.literal
        if text.endswith("u"):
            text = text[: len(text) - 1]
        position = self._decimal(text)
        if reference.space == "":
            count = self._leaf_count(element)
            return self._register_reference(element, reference.registers, position * count, count)
        offset = reference.offset + position * stride
        return self._memory_reference(element, reference.space, reference.symbol, reference.base, offset)

    def _indexed(self, reference: PtxValue, index: PtxValue, stride: int, element: IRGpuType) -> PtxValue:
        """The same for a computed index: 64-bit address arithmetic."""
        if reference.space == "":
            self._fail("a local that is indexed was not given memory")
        base = reference.base
        if base == "":
            base = self._op("mov.u64", "rd", reference.symbol)
        scalar = index.type.scalar
        wide = index.registers[0]
        if scalar == IRGpuScalar.INT:
            wide = self._op("cvt.s64.s32", "rd", wide)
        elif scalar != IRGpuScalar.INT64 and scalar != IRGpuScalar.UINT64:
            wide = self._op("cvt.u64.u32", "rd", wide)
        scaled = self._op("mul.lo.s64", "rd", wide + ", " + str(stride))
        address = self._op("add.s64", "rd", base + ", " + scaled)
        return self._memory_reference(element, reference.space, "", address, reference.offset)

    # ------------------------------------------------------------------
    # Scalar operations.
    # ------------------------------------------------------------------

    def _mask_byte(self, scalar: IRGpuScalar | None, register: str) -> str:
        if scalar == IRGpuScalar.UINT8:
            return self._op("and.b32", "r", register + ", 255")
        return register

    def _shift_count(self, register_class: str, count: str) -> str:
        if register_class == "rd":
            narrow = self._op("cvt.u32.u64", "r", count)
            return self._op("and.b32", "r", narrow + ", 63")
        return self._op("and.b32", "r", count + ", 31")

    def _unary_leaf(self, op: IRGpuOp, scalar: IRGpuScalar | None, value: str) -> str:
        register_class = self._register_class(scalar)
        if op == IRGpuOp.NOT and register_class == "p":
            return self._op("not.pred", "p", value)
        if op == IRGpuOp.NEG and register_class == "f":
            return self._op("neg.f32", "f", value)
        if register_class == "r" or register_class == "rd":
            width = "32"
            if register_class == "rd":
                width = "64"
            if op == IRGpuOp.NEG:
                return self._mask_byte(scalar, self._op("neg.s" + width, register_class, value))
            if op == IRGpuOp.BIT_NOT:
                return self._mask_byte(scalar, self._op("not.b" + width, register_class, value))
        self._fail("a unary operator is not defined for its operand")
        return value

    def _binary_leaf(self, op: IRGpuOp, scalar: IRGpuScalar | None, left: str, right: str) -> str:
        register_class = self._register_class(scalar)
        operands = left + ", " + right
        if register_class == "f":
            if op == IRGpuOp.ADD:
                return self._op("add.rn.f32", "f", operands)
            if op == IRGpuOp.SUB:
                return self._op("sub.rn.f32", "f", operands)
            if op == IRGpuOp.MUL:
                return self._op("mul.rn.f32", "f", operands)
            if op == IRGpuOp.DIV:
                return self._op("div.rn.f32", "f", operands)
        if register_class == "p":
            if op == IRGpuOp.LOGICAL_AND or op == IRGpuOp.BIT_AND:
                return self._op("and.pred", "p", operands)
            if op == IRGpuOp.LOGICAL_OR or op == IRGpuOp.BIT_OR:
                return self._op("or.pred", "p", operands)
            if op == IRGpuOp.BIT_XOR:
                return self._op("xor.pred", "p", operands)
        if register_class == "r" or register_class == "rd":
            width = "32"
            if register_class == "rd":
                width = "64"
            sign = "u"
            if self._is_signed(scalar):
                sign = "s"
            if op == IRGpuOp.ADD:
                return self._mask_byte(scalar, self._op("add.s" + width, register_class, operands))
            if op == IRGpuOp.SUB:
                return self._mask_byte(scalar, self._op("sub.s" + width, register_class, operands))
            if op == IRGpuOp.MUL:
                return self._mask_byte(scalar, self._op("mul.lo.s" + width, register_class, operands))
            if op == IRGpuOp.DIV:
                return self._op("div." + sign + width, register_class, operands)
            if op == IRGpuOp.REM:
                return self._op("rem." + sign + width, register_class, operands)
            if op == IRGpuOp.BIT_AND:
                return self._op("and.b" + width, register_class, operands)
            if op == IRGpuOp.BIT_OR:
                return self._op("or.b" + width, register_class, operands)
            if op == IRGpuOp.BIT_XOR:
                return self._op("xor.b" + width, register_class, operands)
            if op == IRGpuOp.SHL:
                count = self._shift_count(register_class, right)
                return self._mask_byte(scalar, self._op("shl.b" + width, register_class, left + ", " + count))
            if op == IRGpuOp.SHR:
                count = self._shift_count(register_class, right)
                return self._op("shr." + sign + width, register_class, left + ", " + count)
        self._fail("an operator is not defined for its operands")
        return left

    def _compare_name(self, op: IRGpuOp) -> str:
        if op == IRGpuOp.EQ:
            return "eq"
        if op == IRGpuOp.NE:
            return "ne"
        if op == IRGpuOp.LT:
            return "lt"
        if op == IRGpuOp.LE:
            return "le"
        if op == IRGpuOp.GT:
            return "gt"
        return "ge"

    def _compare_leaf(self, op: IRGpuOp, scalar: IRGpuScalar | None, left: str, right: str) -> str:
        register_class = self._register_class(scalar)
        operands = left + ", " + right
        if register_class == "p":
            differs = self._op("xor.pred", "p", operands)
            if op == IRGpuOp.NE:
                return differs
            if op == IRGpuOp.EQ:
                return self._op("not.pred", "p", differs)
        if register_class == "f":
            if op == IRGpuOp.NE:
                return self._op("setp.neu.f32", "p", operands)
            return self._op("setp." + self._compare_name(op) + ".f32", "p", operands)
        if register_class == "r" or register_class == "rd":
            width = "32"
            if register_class == "rd":
                width = "64"
            if self._is_signed(scalar) or op == IRGpuOp.EQ or op == IRGpuOp.NE:
                return self._op("setp." + self._compare_name(op) + ".s" + width, "p", operands)
            name = "hs"
            if op == IRGpuOp.LT:
                name = "lo"
            elif op == IRGpuOp.LE:
                name = "ls"
            elif op == IRGpuOp.GT:
                name = "hi"
            return self._op("setp." + name + ".u" + width, "p", operands)
        self._fail("an operator is not defined for its operands")
        return left

    def _select_leaf(self, scalar: IRGpuScalar | None, condition: str, if_true: str, if_false: str) -> str:
        register_class = self._register_class(scalar)
        if register_class == "p":
            taken = self._op("and.pred", "p", condition + ", " + if_true)
            inverse = self._op("not.pred", "p", condition)
            other = self._op("and.pred", "p", inverse + ", " + if_false)
            return self._op("or.pred", "p", taken + ", " + other)
        move = self._move_type(register_class)
        return self._op("selp." + move, register_class, if_true + ", " + if_false + ", " + condition)

    def _convert_leaf(self, source: IRGpuScalar | None, target: IRGpuScalar | None, value: str) -> str:
        if source == target:
            return value
        if source == IRGpuScalar.FLOAT16:
            return self._convert_leaf(IRGpuScalar.FLOAT, target, self._op("cvt.f32.f16", "f", value))
        if source == IRGpuScalar.BFLOAT16:
            wide = self._op("cvt.u32.u16", "r", value)
            shifted = self._op("shl.b32", "r", wide + ", 16")
            return self._convert_leaf(IRGpuScalar.FLOAT, target, self._op("mov.b32", "f", shifted))
        if target == IRGpuScalar.FLOAT16:
            return self._op("cvt.rn.f16.f32", "rs", self._convert_leaf(source, IRGpuScalar.FLOAT, value))
        if target == IRGpuScalar.BFLOAT16:
            return self._to_bfloat16(self._convert_leaf(source, IRGpuScalar.FLOAT, value))
        source_class = self._register_class(source)
        target_class = self._register_class(target)
        if target_class == "p":
            if source_class == "f":
                return self._op("setp.neu.f32", "p", value + ", " + self._ZERO)
            if source_class == "rd":
                return self._op("setp.ne.b64", "p", value + ", 0")
            return self._op("setp.ne.b32", "p", value + ", 0")
        if source_class == "p":
            if target_class == "f":
                return self._op("selp.f32", "f", self._ONE + ", " + self._ZERO + ", " + value)
            if target_class == "rd":
                return self._op("selp.b64", "rd", "1, 0, " + value)
            return self._op("selp.b32", "r", "1, 0, " + value)
        if source_class == "r":
            if target_class == "r":
                return self._mask_byte(target, value)
            if target_class == "rd":
                if source == IRGpuScalar.INT:
                    return self._op("cvt.s64.s32", "rd", value)
                return self._op("cvt.u64.u32", "rd", value)
            if source == IRGpuScalar.INT:
                return self._op("cvt.rn.f32.s32", "f", value)
            return self._op("cvt.rn.f32.u32", "f", value)
        if source_class == "rd":
            if target_class == "rd":
                return value
            if target_class == "r":
                return self._mask_byte(target, self._op("cvt.u32.u64", "r", value))
            if source == IRGpuScalar.INT64:
                return self._op("cvt.rn.f32.s64", "f", value)
            return self._op("cvt.rn.f32.u64", "f", value)
        if target_class == "rd":
            if target == IRGpuScalar.INT64:
                return self._op("cvt.rzi.s64.f32", "rd", value)
            return self._op("cvt.rzi.u64.f32", "rd", value)
        if target == IRGpuScalar.INT:
            return self._op("cvt.rzi.s32.f32", "r", value)
        return self._mask_byte(target, self._op("cvt.rzi.u32.f32", "r", value))

    def _to_bfloat16(self, value: str) -> str:
        """Round to nearest even into the high 16 bits; a NaN stays a quiet NaN."""
        bits = self._op("mov.b32", "r", value)
        high = self._op("shr.u32", "r", bits + ", 16")
        odd = self._op("and.b32", "r", high + ", 1")
        bias = self._op("add.s32", "r", odd + ", 32767")
        total = self._op("add.s32", "r", bits + ", " + bias)
        rounded = self._op("shr.u32", "r", total + ", 16")
        quiet = self._op("or.b32", "r", high + ", 64")
        is_nan = self._op("setp.nan.f32", "p", value + ", " + value)
        chosen = self._op("selp.b32", "r", quiet + ", " + rounded + ", " + is_nan)
        return self._op("cvt.u16.u32", "rs", chosen)

    def _bitcast_leaf(self, source: IRGpuScalar | None, target: IRGpuScalar | None, value: str) -> str:
        source_class = self._register_class(source)
        target_class = self._register_class(target)
        if source_class == target_class:
            return value
        if (source_class == "r" and target_class == "f") or (source_class == "f" and target_class == "r"):
            return self._op("mov.b32", target_class, value)
        self._fail("a bitcast between these types is not defined")
        return value

    # ------------------------------------------------------------------
    # Literals.
    # ------------------------------------------------------------------

    def _decimal(self, text: str) -> int:
        """A signed decimal integer; the IR's literals are canonical, so nothing else occurs."""
        position = 0
        negative = False
        if text.startswith("-") or text.startswith("+"):
            negative = text.startswith("-")
            position = 1
        value = 0
        if position >= len(text):
            self._fail("'" + text + "' is not a decimal integer")
        while position < len(text):
            digit = "0123456789".find(text[position])
            if digit < 0:
                self._fail("'" + text + "' is not a decimal integer")
            value = value * 10 + digit
            position = position + 1
        if negative:
            return -value
        return value

    def _hex_digit(self, character: str) -> int:
        digits = "0123456789abcdef"
        return digits.find(character.lower())

    def _hex(self, value: int, digits: int) -> str:
        text = ""
        for _ in range(digits):
            text = "0123456789ABCDEF"[value % 16] + text
            value = value // 16
        return text

    def _float_bits(self, text: str) -> int:
        """The binary32 bits of a canonical C99 hexadecimal float literal."""
        sign = 0
        if text.startswith("-"):
            sign = 0x80000000
            text = text[1:]
        if text == "inf":
            return sign + 0x7F800000
        if text == "nan":
            return 0x7FC00000
        if not text.startswith("0x"):
            self._fail("'" + text + "' is not a canonical float literal")
        position = 2
        mantissa = 0
        fraction_digits = 0
        seen_point = False
        while position < len(text) and text[position] != "p":
            character = text[position]
            position = position + 1
            if character == ".":
                seen_point = True
                continue
            digit = self._hex_digit(character)
            if digit < 0 or mantissa >= 0x1000000000000000:
                self._fail("'" + text + "' is not a canonical float literal")
            mantissa = mantissa * 16 + digit
            if seen_point:
                fraction_digits = fraction_digits + 1
        if position >= len(text):
            self._fail("'" + text + "' is not a canonical float literal")
        exponent = self._decimal(text[position + 1 :]) - 4 * fraction_digits
        if mantissa == 0:
            return sign
        # Normalize to a 24-bit mantissa: value = mantissa * 2 ** exponent.
        while mantissa >= 0x1000000:
            mantissa = mantissa // 2
            exponent = exponent + 1
        while mantissa < 0x800000:
            mantissa = mantissa * 2
            exponent = exponent - 1
        while exponent < -149:
            mantissa = mantissa // 2
            exponent = exponent + 1
        if mantissa < 0x800000:
            return sign + mantissa
        if exponent > 104:
            return sign + 0x7F800000
        return sign + (exponent + 150) * 0x800000 + (mantissa - 0x800000)

    def _constant(self, type: IRGpuType, text: str) -> str:
        scalar = type.scalar
        register_class = self._register_class(scalar)
        if register_class == "p":
            if text == "true":
                return self._op("mov.pred", "p", "1")
            return self._op("mov.pred", "p", "0")
        if register_class == "f":
            return self._op("mov.f32", "f", "0f" + self._hex(self._float_bits(text), 8))
        if register_class == "rs":
            self._fail("a 16-bit float has no literal")
        literal = text
        if literal.endswith("u"):
            literal = literal[: len(literal) - 1] + "U"
        return self._op("mov." + self._move_type(register_class), register_class, literal)

    # ------------------------------------------------------------------
    # Functions.
    # ------------------------------------------------------------------

    def _parameter(self, name: str, type: IRGpuType) -> str:
        return ".param .align " + str(self._align_of(type)) + " .b8 " + name + "[" + str(self._size_of(type)) + "]"

    def _local_roots(self, function: IRGpuFunction) -> list[bool]:
        """Which locals a ``ref.index`` with a computed index reaches.

        Those live in memory and the rest in registers. The uniform block is
        treated the same way: when one of its arrays is indexed by a computed
        value the entry copies the block into local memory first, so a
        parameter is only ever read at a constant offset.
        """
        roots: list[int] = []
        constants: list[bool] = []
        for _ in range(function.value_count + 1):
            roots.append(-1)
            constants.append(False)
        indexed: list[bool] = []
        for _ in function.locals:
            indexed.append(False)
        self._uniform_copied = False
        for instruction in function.instructions:
            if instruction.op == IRGpuOp.CONST:
                constants[instruction.result] = True
            elif instruction.op == IRGpuOp.REF_LOCAL:
                roots[instruction.result] = instruction.index
            elif instruction.op == IRGpuOp.REF_UNIFORM:
                roots[instruction.result] = -2
            elif instruction.op == IRGpuOp.REF_FIELD or instruction.op == IRGpuOp.REF_COMPONENT:
                roots[instruction.result] = roots[instruction.operands[0]]
            elif instruction.op == IRGpuOp.REF_INDEX:
                root = roots[instruction.operands[0]]
                roots[instruction.result] = root
                if not constants[instruction.operands[1]]:
                    if root >= 0:
                        indexed[root] = True
                    elif root == -2:
                        self._uniform_copied = True
        return indexed

    def _emit_function(self, function: IRGpuFunction, ordinal: int, is_entry: bool) -> None:
        self._function = function
        self._ordinal = ordinal
        self._is_entry = is_entry
        self._body = []
        self._counts = {}
        self._values = []
        self._locals = []
        self._local_lines = []
        self._params = []
        self._regions = []
        self._buffers = {}
        for _ in range(function.value_count + 1):
            self._values.append(None)
        header: list[str] = []
        indexed = self._local_roots(function)
        if is_entry and self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._stage_header(function, header)
        elif is_entry:
            self._entry_header(header)
        else:
            self._helper_header(function, header)
        for index in range(len(function.locals)):
            slot = function.locals[index]
            if indexed[index]:
                symbol = self._local_symbol(index)
                self._local_lines.append(
                    "    .local .align "
                    + str(self._align_of(slot.type))
                    + " .b8 "
                    + symbol
                    + "["
                    + str(self._size_of(slot.type))
                    + "];"
                )
                self._locals.append(self._memory_reference(slot.type, "local", symbol, "", 0))
            else:
                scalars: list[IRGpuScalar] = []
                offsets: list[int] = []
                self._append_leaves(slot.type, 0, scalars, offsets)
                reference = PtxValue(slot.type)
                reference.is_reference = True
                for scalar in scalars:
                    reference.registers.append(self._register_for(scalar))
                self._locals.append(reference)
        for position in range(len(function.instructions)):
            self._instruction(function.instructions[position], position)
        if len(self._regions) != 0:
            self._fail("function '" + function.name + "' leaves a region open")
        count = len(function.instructions)
        if count == 0 or function.instructions[count - 1].op != IRGpuOp.RETURN:
            self._emit("ret")
        self._lines.extend(header)
        self._lines.append("{")
        self._declare("p", ".pred")
        self._declare("rs", ".b16")
        self._declare("r", ".b32")
        self._declare("rd", ".b64")
        self._declare("f", ".f32")
        self._lines.extend(self._local_lines)
        self._lines.extend(self._body)
        self._lines.append("}")
        self._lines.append("")

    def _declare(self, register_class: str, type: str) -> None:
        count = self._counts.get(register_class, 0)
        if count > 0:
            self._lines.append("    .reg " + type + " %" + register_class + "<" + str(count) + ">;")

    def _entry_header(self, header: list[str]) -> None:
        entry = self._entry
        parameters: list[str] = []
        if entry.uniform_struct != "":
            block = self._struct(entry.uniform_struct)
            parameters.append(".param .align 16 .b8 __btrc_uniforms[" + str(block.size) + "]")
            if self._uniform_copied:
                self._local_lines.append("    .local .align 16 .b8 __btrc_uniform_copy[" + str(block.size) + "];")
                offset = 0
                while offset + 8 <= block.size:
                    word = self._op("ld.param.u64", "rd", "[__btrc_uniforms+" + str(offset) + "]")
                    self._emit("st.local.u64 [__btrc_uniform_copy+" + str(offset) + "], " + word)
                    offset = offset + 8
                while offset < block.size:
                    byte = self._op("ld.param.u8", "r", "[__btrc_uniforms+" + str(offset) + "]")
                    self._emit("st.local.u8 [__btrc_uniform_copy+" + str(offset) + "], " + byte)
                    offset = offset + 1
        for resource in entry.resources:
            if resource.kind == IRGpuResourceKind.BUFFER:
                name = "__btrc_buffer_" + str(resource.slot)
                parameters.append(".param .u64 " + name)
                pointer = self._op("ld.param.u64", "rd", "[" + name + "]")
                self._buffers[resource.slot] = self._op("cvta.to.global.u64", "rd", pointer)
        self._signature(".visible .entry " + entry.symbol, parameters, header)

    def _stage_header(self, function: IRGpuFunction, header: list[str]) -> None:
        entry = self._entry
        parameters: list[str] = []
        for index in range(len(function.params)):
            slot = function.params[index]
            name = "__btrc_p" + str(index)
            parameters.append(self._parameter(name, slot.type))
            self._params.append(self._load(self._memory_reference(slot.type, "param", name, "", 0), slot.type))
        if entry.uniform_struct != "":
            block = self._struct(entry.uniform_struct)
            parameters.append(".param .align 16 .b8 __btrc_uniforms[" + str(block.size) + "]")
            if self._uniform_copied:
                self._local_lines.append("    .local .align 16 .b8 __btrc_uniform_copy[" + str(block.size) + "];")
                offset = 0
                while offset + 8 <= block.size:
                    word = self._op("ld.param.u64", "rd", "[__btrc_uniforms+" + str(offset) + "]")
                    self._emit("st.local.u64 [__btrc_uniform_copy+" + str(offset) + "], " + word)
                    offset = offset + 8
                while offset < block.size:
                    byte = self._op("ld.param.u8", "r", "[__btrc_uniforms+" + str(offset) + "]")
                    self._emit("st.local.u8 [__btrc_uniform_copy+" + str(offset) + "], " + byte)
                    offset = offset + 1
        for resource in entry.resources:
            if resource.kind == IRGpuResourceKind.BUFFER:
                name = "__btrc_buffer_" + str(resource.slot)
                parameters.append(".param .u64 " + name)
                pointer = self._op("ld.param.u64", "rd", "[" + name + "]")
                self._buffers[resource.slot] = self._op("cvta.to.global.u64", "rd", pointer)
        prefix = ".visible .func "
        if function.return_type.kind != IRGpuTypeKind.VOID:
            prefix = ".visible .func (" + self._parameter("__btrc_ret", function.return_type) + ") "
        self._signature(prefix + entry.symbol, parameters, header)

    def _helper_header(self, function: IRGpuFunction, header: list[str]) -> None:
        parameters: list[str] = []
        for index in range(len(function.params)):
            slot = function.params[index]
            name = "__btrc_p" + str(index)
            parameters.append(self._parameter(name, slot.type))
            self._params.append(self._load(self._memory_reference(slot.type, "param", name, "", 0), slot.type))
        prefix = ".func "
        if function.return_type.kind != IRGpuTypeKind.VOID:
            prefix = ".func (" + self._parameter("__btrc_ret", function.return_type) + ") "
        self._signature(prefix + function.name, parameters, header)

    def _signature(self, prefix: str, parameters: list[str], header: list[str]) -> None:
        if len(parameters) == 0:
            header.append(prefix + "()")
            return
        header.append(prefix + "(")
        for index in range(len(parameters)):
            comma = ","
            if index + 1 == len(parameters):
                comma = ""
            header.append("    " + parameters[index] + comma)
        header.append(")")

    # ------------------------------------------------------------------
    # Instructions.
    # ------------------------------------------------------------------

    def _value(self, number: int) -> PtxValue:
        value = None
        if number > 0 and number < len(self._values):
            value = self._values[number]
        if value is None:
            self._fail("value %" + str(number) + " is used before it is defined")
            return PtxValue(IRGpuType())
        return value

    def _result_type(self, instruction: IRGpuInstruction) -> IRGpuType:
        if instruction.type is None:
            self._fail("an instruction defines a value without a type")
            return IRGpuType()
        return instruction.type

    def _define(self, instruction: IRGpuInstruction, value: PtxValue) -> None:
        if instruction.result <= 0 or instruction.result >= len(self._values):
            self._fail("an instruction defines a value without a number")
        self._values[instruction.result] = value

    def _element_scalar(self, type: IRGpuType) -> IRGpuScalar | None:
        return type.scalar

    def _is_terminator(self, op: IRGpuOp) -> bool:
        return (
            op == IRGpuOp.BREAK
            or op == IRGpuOp.CONTINUE
            or op == IRGpuOp.SWITCH_BREAK
            or op == IRGpuOp.RETURN
            or op == IRGpuOp.DISCARD
        )

    def _instruction(self, instruction: IRGpuInstruction, position: int) -> None:
        op = instruction.op
        if op == IRGpuOp.CONST:
            type = self._result_type(instruction)
            value = PtxValue(type)
            value.registers.append(self._constant(type, instruction.text))
            if type.scalar == IRGpuScalar.INT or type.scalar == IRGpuScalar.UINT:
                value.literal = instruction.text
            self._define(instruction, value)
        elif op == IRGpuOp.SPECIALIZATION:
            type = self._result_type(instruction)
            value = PtxValue(type)
            value.registers.append(self._load_leaf("const", f"[__btrc_spec_{instruction.index}]", type.scalar))
            self._define(instruction, value)
        elif op == IRGpuOp.PARAM:
            if instruction.index < 0 or instruction.index >= len(self._params):
                self._fail("'param' names no parameter of '" + self._function.name + "'")
            self._define(instruction, self._params[instruction.index])
        elif op == IRGpuOp.INPUT:
            self._define(instruction, self._input(instruction))
        elif op == IRGpuOp.REF_LOCAL:
            self._define(instruction, self._locals[instruction.index])
        elif op == IRGpuOp.REF_UNIFORM:
            field = self._struct(self._entry.uniform_struct).fields[instruction.index]
            if self._uniform_copied:
                self._define(
                    instruction, self._memory_reference(field.type, "local", "__btrc_uniform_copy", "", field.offset)
                )
            else:
                self._define(
                    instruction, self._memory_reference(field.type, "param", "__btrc_uniforms", "", field.offset)
                )
        elif op == IRGpuOp.REF_BUFFER:
            self._define(instruction, self._buffer_reference(instruction))
        elif op == IRGpuOp.REF_SHARED:
            shared = self._entry.shared[instruction.index]
            symbol = self._shared_symbol(instruction.index)
            array = self._memory_reference(shared.element, "shared", symbol, "", 0)
            index = self._value(instruction.operands[0])
            self._define(instruction, self._element(array, index, self._size_of(shared.element), shared.element))
        elif op == IRGpuOp.REF_FIELD:
            self._define(instruction, self._field_reference(instruction))
        elif op == IRGpuOp.REF_INDEX:
            self._define(instruction, self._index_reference(instruction))
        elif op == IRGpuOp.REF_COMPONENT:
            reference = self._value(instruction.operands[0])
            scalar = self._scalar_type(reference.type.scalar)
            if reference.space == "":
                self._define(instruction, self._register_reference(scalar, reference.registers, instruction.index, 1))
            else:
                offset = reference.offset + 4 * instruction.index
                self._define(
                    instruction,
                    self._memory_reference(scalar, reference.space, reference.symbol, reference.base, offset),
                )
        elif op == IRGpuOp.LOAD or op == IRGpuOp.ATOMIC_LOAD:
            self._define(instruction, self._load(self._value(instruction.operands[0]), self._result_type(instruction)))
        elif op == IRGpuOp.STORE or op == IRGpuOp.ATOMIC_STORE:
            self._store(self._value(instruction.operands[0]), self._value(instruction.operands[1]))
        elif op == IRGpuOp.ATOMIC_UPDATE:
            self._define(instruction, self._atomic_update(instruction))
        elif op == IRGpuOp.NEG or op == IRGpuOp.NOT or op == IRGpuOp.BIT_NOT:
            operand = self._value(instruction.operands[0])
            result = PtxValue(self._result_type(instruction))
            for register in operand.registers:
                result.registers.append(self._unary_leaf(op, operand.type.scalar, register))
            self._define(instruction, result)
        elif op == IRGpuOp.EQ or op == IRGpuOp.NE:
            self._define(instruction, self._equality(instruction))
        elif op == IRGpuOp.LT or op == IRGpuOp.LE or op == IRGpuOp.GT or op == IRGpuOp.GE:
            left = self._value(instruction.operands[0])
            right = self._value(instruction.operands[1])
            result = PtxValue(self._result_type(instruction))
            result.registers.append(self._compare_leaf(op, left.type.scalar, left.registers[0], right.registers[0]))
            self._define(instruction, result)
        elif op == IRGpuOp.MAT_MUL:
            self._define(instruction, self._matrix_multiply(instruction))
        elif op == IRGpuOp.SELECT:
            condition = self._value(instruction.operands[0])
            if_true = self._value(instruction.operands[1])
            if_false = self._value(instruction.operands[2])
            result = PtxValue(self._result_type(instruction))
            scalars: list[IRGpuScalar] = []
            offsets: list[int] = []
            self._append_leaves(result.type, 0, scalars, offsets)
            for index in range(len(scalars)):
                result.registers.append(
                    self._select_leaf(
                        scalars[index], condition.registers[0], if_true.registers[index], if_false.registers[index]
                    )
                )
            self._define(instruction, result)
        elif op == IRGpuOp.CONVERT or op == IRGpuOp.BITCAST:
            operand = self._value(instruction.operands[0])
            result = PtxValue(self._result_type(instruction))
            for register in operand.registers:
                if op == IRGpuOp.CONVERT:
                    result.registers.append(self._convert_leaf(operand.type.scalar, result.type.scalar, register))
                else:
                    result.registers.append(self._bitcast_leaf(operand.type.scalar, result.type.scalar, register))
            self._define(instruction, result)
        elif op == IRGpuOp.SPLAT:
            operand = self._value(instruction.operands[0])
            result = PtxValue(self._result_type(instruction))
            for _ in range(result.type.rows):
                result.registers.append(operand.registers[0])
            self._define(instruction, result)
        elif op == IRGpuOp.CONSTRUCT:
            result = PtxValue(self._result_type(instruction))
            for number in instruction.operands:
                result.registers.extend(self._value(number).registers)
            if len(result.registers) != self._leaf_count(result.type):
                self._fail("a 'construct' does not fill its type")
            self._define(instruction, result)
        elif op == IRGpuOp.EXTRACT:
            self._define(instruction, self._extract(instruction))
        elif op == IRGpuOp.SWIZZLE:
            operand = self._value(instruction.operands[0])
            result = PtxValue(self._result_type(instruction))
            for letter in instruction.text:
                result.registers.append(operand.registers["xyzw".find(letter)])
            self._define(instruction, result)
        elif op == IRGpuOp.CALL:
            self._call(instruction)
        elif op == IRGpuOp.BUILTIN:
            self._builtin(instruction)
        elif op == IRGpuOp.BARRIER:
            self._emit("bar.sync 0")
        elif op == IRGpuOp.IF:
            region = PtxRegion("if")
            region.else_label = instruction.labels[1]
            region.merge_label = instruction.labels[2]
            self._regions.append(region)
            condition = self._value(instruction.operands[0])
            self._emit("@!" + condition.registers[0] + " bra " + self._label(region.else_label))
        elif op == IRGpuOp.ELSE:
            region = self._innermost("if")
            region.has_else = True
            if not self._is_terminator(self._function.instructions[position - 1].op):
                self._emit("bra " + self._label(region.merge_label))
                region.merge_used = True
            self._raw(self._label(region.else_label) + ":")
        elif op == IRGpuOp.END_IF:
            region = self._regions.pop()
            if not region.has_else or region.merge_used:
                self._raw(self._label(region.merge_label) + ":")
        elif op == IRGpuOp.LOOP:
            region = PtxRegion("loop")
            region.header_label = instruction.labels[0]
            region.merge_label = instruction.labels[3]
            self._regions.append(region)
            self._raw(self._label(region.header_label) + ":")
        elif op == IRGpuOp.END_LOOP:
            region = self._regions.pop()
            if not self._is_terminator(self._function.instructions[position - 1].op):
                self._emit("bra " + self._label(region.header_label))
            if region.merge_used:
                self._raw(self._label(region.merge_label) + ":")
        elif op == IRGpuOp.BREAK:
            region = self._innermost("loop")
            region.merge_used = True
            self._emit("bra " + self._label(region.merge_label))
        elif op == IRGpuOp.CONTINUE:
            self._emit("bra " + self._label(self._innermost("loop").header_label))
        elif op == IRGpuOp.SWITCH:
            region = PtxRegion("switch")
            region.merge_label = instruction.labels[0]
            self._regions.append(region)
            self._switch_dispatch(instruction, position)
        elif op == IRGpuOp.CASE or op == IRGpuOp.DEFAULT:
            region = self._innermost("switch")
            previous = self._function.instructions[position - 1].op
            if previous != IRGpuOp.SWITCH and not self._is_terminator(previous):
                self._emit("bra " + self._label(region.merge_label))
                region.merge_used = True
            self._raw(self._label(instruction.labels[0]) + ":")
        elif op == IRGpuOp.SWITCH_BREAK:
            region = self._innermost("switch")
            region.merge_used = True
            self._emit("bra " + self._label(region.merge_label))
        elif op == IRGpuOp.END_SWITCH:
            region = self._regions.pop()
            if region.merge_used:
                self._raw(self._label(region.merge_label) + ":")
        elif op == IRGpuOp.RETURN:
            if len(instruction.operands) > 0:
                value = self._value(instruction.operands[0])
                self._store(self._memory_reference(value.type, "param", "__btrc_ret", "", 0), value)
            self._emit("ret")
        elif (
            op == IRGpuOp.ADD
            or op == IRGpuOp.SUB
            or op == IRGpuOp.MUL
            or op == IRGpuOp.DIV
            or op == IRGpuOp.REM
            or op == IRGpuOp.BIT_AND
            or op == IRGpuOp.BIT_OR
            or op == IRGpuOp.BIT_XOR
            or op == IRGpuOp.SHL
            or op == IRGpuOp.SHR
            or op == IRGpuOp.LOGICAL_AND
            or op == IRGpuOp.LOGICAL_OR
        ):
            left = self._value(instruction.operands[0])
            right = self._value(instruction.operands[1])
            result = PtxValue(self._result_type(instruction))
            for index in range(len(left.registers)):
                result.registers.append(
                    self._binary_leaf(op, left.type.scalar, left.registers[index], right.registers[index])
                )
            self._define(instruction, result)
        else:
            self._fail("a texture or pixel-stage instruction has no PTX form: CUDA runs compute entries only")

    def _innermost(self, kind: str) -> PtxRegion:
        index = len(self._regions) - 1
        while index >= 0:
            if self._regions[index].kind == kind:
                return self._regions[index]
            index = index - 1
        self._fail("an instruction closes or leaves a '" + kind + "' that is not open")
        return PtxRegion(kind)

    def _input(self, instruction: IRGpuInstruction) -> PtxValue:
        result = PtxValue(self._result_type(instruction))
        for axis in ("x", "y", "z"):
            if instruction.text == "local_id":
                result.registers.append(self._op("mov.u32", "r", "%tid." + axis))
            elif instruction.text == "group_id":
                result.registers.append(self._op("mov.u32", "r", "%ctaid." + axis))
            elif instruction.text == "global_id":
                group = self._op("mov.u32", "r", "%ctaid." + axis)
                size = self._op("mov.u32", "r", "%ntid." + axis)
                first = self._op("mul.lo.s32", "r", group + ", " + size)
                local = self._op("mov.u32", "r", "%tid." + axis)
                result.registers.append(self._op("add.s32", "r", first + ", " + local))
            else:
                self._fail("input '" + instruction.text + "' does not exist in a compute stage")
        return result

    def _buffer_reference(self, instruction: IRGpuInstruction) -> PtxValue:
        for resource in self._entry.resources:
            if resource.slot == instruction.index and resource.kind == IRGpuResourceKind.BUFFER:
                element = resource.element
                if element is None or instruction.index not in self._buffers:
                    break
                array = self._memory_reference(element, "global", "", self._buffers[instruction.index], 0)
                index = self._value(instruction.operands[0])
                return self._element(array, index, self._size_of(element), element)
        self._fail("'ref.buffer' names slot " + str(instruction.index) + ", which is not a buffer")
        return PtxValue(IRGpuType())

    def _field_reference(self, instruction: IRGpuInstruction) -> PtxValue:
        reference = self._value(instruction.operands[0])
        fields = self._struct(reference.type.struct_name).fields
        field = fields[instruction.index]
        if reference.space != "":
            offset = reference.offset + field.offset
            return self._memory_reference(field.type, reference.space, reference.symbol, reference.base, offset)
        first = 0
        for index in range(instruction.index):
            first = first + self._leaf_count(fields[index].type)
        return self._register_reference(field.type, reference.registers, first, self._leaf_count(field.type))

    def _index_reference(self, instruction: IRGpuInstruction) -> PtxValue:
        reference = self._value(instruction.operands[0])
        index = self._value(instruction.operands[1])
        type = reference.type
        if type.kind == IRGpuTypeKind.ARRAY and type.element is not None:
            return self._element(reference, index, self._size_of(type.element), type.element)
        if type.kind == IRGpuTypeKind.MATRIX:
            return self._element(
                reference, index, self._vector_size(type.rows), self._vector_type(type.scalar, type.rows)
            )
        if type.kind == IRGpuTypeKind.VECTOR:
            return self._element(reference, index, 4, self._scalar_type(type.scalar))
        self._fail("'ref.index' applies to an array, a matrix or a vector")
        return reference

    def _atomic_update(self, instruction: IRGpuInstruction) -> PtxValue:
        reference = self._value(instruction.operands[0])
        operand = self._value(instruction.operands[1]).registers[0]
        if reference.space != "global" and reference.space != "shared":
            self._fail("an atomic lives in a buffer or in shared memory")
        prefix = "atom." + reference.space + "."
        address = self._address(reference, 0)
        sign = "u32"
        if reference.type.scalar == IRGpuScalar.INT:
            sign = "s32"
        result = PtxValue(self._result_type(instruction))
        name = instruction.text
        if name == "add":
            result.registers.append(self._op(prefix + "add." + sign, "r", address + ", " + operand))
        elif name == "sub":
            negated = self._op("neg.s32", "r", operand)
            result.registers.append(self._op(prefix + "add." + sign, "r", address + ", " + negated))
        elif name == "min" or name == "max":
            result.registers.append(self._op(prefix + name + "." + sign, "r", address + ", " + operand))
        elif name == "and" or name == "or" or name == "xor":
            result.registers.append(self._op(prefix + name + ".b32", "r", address + ", " + operand))
        elif name == "exchange":
            result.registers.append(self._op(prefix + "exch.b32", "r", address + ", " + operand))
        else:
            self._fail("atomic update '" + name + "' does not exist")
        return result

    def _equality(self, instruction: IRGpuInstruction) -> PtxValue:
        left = self._value(instruction.operands[0])
        right = self._value(instruction.operands[1])
        result = PtxValue(self._result_type(instruction))
        combined = ""
        for index in range(len(left.registers)):
            one = self._compare_leaf(instruction.op, left.type.scalar, left.registers[index], right.registers[index])
            if combined == "":
                combined = one
            elif instruction.op == IRGpuOp.EQ:
                combined = self._op("and.pred", "p", combined + ", " + one)
            else:
                combined = self._op("or.pred", "p", combined + ", " + one)
        result.registers.append(combined)
        return result

    def _dot(
        self, left: list[str], left_first: int, left_step: int, right: list[str], right_first: int, count: int
    ) -> str:
        """Sum of products in index order, every operation rounded on its own."""
        total = ""
        for index in range(count):
            product = self._op(
                "mul.rn.f32", "f", left[left_first + index * left_step] + ", " + right[right_first + index]
            )
            if total == "":
                total = product
            else:
                total = self._op("add.rn.f32", "f", total + ", " + product)
        return total

    def _matrix_multiply(self, instruction: IRGpuInstruction) -> PtxValue:
        left = self._value(instruction.operands[0])
        right = self._value(instruction.operands[1])
        result = PtxValue(self._result_type(instruction))
        left_matrix = left.type.kind == IRGpuTypeKind.MATRIX
        right_matrix = right.type.kind == IRGpuTypeKind.MATRIX
        if left_matrix and right_matrix:
            rows = left.type.rows
            for column in range(right.type.columns):
                for row in range(rows):
                    result.registers.append(
                        self._dot(
                            left.registers, row, rows, right.registers, column * right.type.rows, left.type.columns
                        )
                    )
        elif left_matrix:
            rows = left.type.rows
            for row in range(rows):
                result.registers.append(self._dot(left.registers, row, rows, right.registers, 0, left.type.columns))
        elif right_matrix:
            for column in range(right.type.columns):
                result.registers.append(
                    self._dot(left.registers, 0, 1, right.registers, column * right.type.rows, right.type.rows)
                )
        else:
            self._fail("'matmul' needs a matrix operand")
        return result

    def _extract(self, instruction: IRGpuInstruction) -> PtxValue:
        operand = self._value(instruction.operands[0])
        result = PtxValue(self._result_type(instruction))
        type = operand.type
        first = 0
        if type.kind == IRGpuTypeKind.VECTOR:
            first = instruction.index
        elif type.kind == IRGpuTypeKind.MATRIX:
            first = instruction.index * type.rows
        elif type.kind == IRGpuTypeKind.ARRAY and type.element is not None:
            first = instruction.index * self._leaf_count(type.element)
        elif type.kind == IRGpuTypeKind.STRUCT:
            fields = self._struct(type.struct_name).fields
            for index in range(instruction.index):
                first = first + self._leaf_count(fields[index].type)
        else:
            self._fail("'extract' applies to an aggregate")
        for index in range(self._leaf_count(result.type)):
            result.registers.append(operand.registers[first + index])
        return result

    def _switch_dispatch(self, instruction: IRGpuInstruction, position: int) -> None:
        """Compares the selector with every case literal, in case order, then takes the default."""
        selected = self._value(instruction.operands[0])
        selector = selected.registers[0]
        unsigned = selected.type.scalar == IRGpuScalar.UINT
        instructions = self._function.instructions
        depth = 0
        default_label = 0
        scan = position + 1
        while scan < len(instructions):
            other = instructions[scan]
            scan = scan + 1
            if other.op == IRGpuOp.SWITCH:
                depth = depth + 1
            elif other.op == IRGpuOp.END_SWITCH:
                if depth == 0:
                    break
                depth = depth - 1
            elif depth == 0 and other.op == IRGpuOp.CASE:
                for literal in other.text.split(","):
                    text = literal
                    if text.endswith("u"):
                        text = text[: len(text) - 1]
                    if unsigned:
                        matches = self._op("setp.eq.u32", "p", selector + ", " + text + "U")
                    else:
                        matches = self._op("setp.eq.s32", "p", selector + ", " + text)
                    self._emit("@" + matches + " bra " + self._label(other.labels[0]))
            elif depth == 0 and other.op == IRGpuOp.DEFAULT:
                default_label = other.labels[0]
        if default_label == 0:
            self._fail("a 'switch' has no default region")
        self._emit("bra " + self._label(default_label))

    def _call(self, instruction: IRGpuInstruction) -> None:
        if instruction.index < 0 or instruction.index >= len(self._module.functions):
            self._fail("'call' names no function of the module")
        callee = self._module.functions[instruction.index]
        self._raw("    {")
        names: list[str] = []
        for index in range(len(instruction.operands)):
            value = self._value(instruction.operands[index])
            name = "__btrc_a" + str(index)
            self._raw("    " + self._parameter(name, callee.params[index].type) + ";")
            self._store(self._memory_reference(callee.params[index].type, "param", name, "", 0), value)
            names.append(name)
        if callee.return_type.kind == IRGpuTypeKind.VOID:
            self._emit("call.uni " + callee.name + ", (" + ", ".join(names) + ")")
        else:
            self._raw("    " + self._parameter("__btrc_r", callee.return_type) + ";")
            self._emit("call.uni (__btrc_r), " + callee.name + ", (" + ", ".join(names) + ")")
            returned = self._memory_reference(callee.return_type, "param", "__btrc_r", "", 0)
            self._define(instruction, self._load(returned, callee.return_type))
        self._raw("    }")

    # ------------------------------------------------------------------
    # Built-in functions (section 2.4).
    # ------------------------------------------------------------------

    def _is_math(self, name: str) -> bool:
        return name in self._MATH_ORDER and not name.endswith("64")

    def _math_call(self, name: str, arguments: list[str]) -> str:
        self._raw("    {")
        names: list[str] = []
        for index in range(len(arguments)):
            parameter = "__btrc_a" + str(index)
            self._raw("    .param .f32 " + parameter + ";")
            self._emit("st.param.f32 [" + parameter + "+0], " + arguments[index])
            names.append(parameter)
        self._raw("    .param .f32 __btrc_r;")
        self._emit("call.uni (__btrc_r), __btrc_ptx_" + name + ", (" + ", ".join(names) + ")")
        out = self._op("ld.param.f32", "f", "[__btrc_r+0]")
        self._raw("    }")
        return out

    def _saturate(self, value: str) -> str:
        low = self._op("max.f32", "f", value + ", " + self._ZERO)
        return self._op("min.f32", "f", low + ", " + self._ONE)

    def _float_builtin(self, name: str, a: list[str]) -> str:
        if self._is_math(name):
            return self._math_call(name, a)
        if name == "abs":
            return self._op("abs.f32", "f", a[0])
        if name == "min" or name == "max":
            return self._op(name + ".f32", "f", a[0] + ", " + a[1])
        if name == "clamp":
            low = self._op("max.f32", "f", a[0] + ", " + a[1])
            return self._op("min.f32", "f", low + ", " + a[2])
        if name == "sign":
            positive = self._op("setp.gt.f32", "p", a[0] + ", " + self._ZERO)
            negative = self._op("setp.lt.f32", "p", a[0] + ", " + self._ZERO)
            below = self._op("selp.f32", "f", "0fBF800000, " + self._ZERO + ", " + negative)
            return self._op("selp.f32", "f", self._ONE + ", " + below + ", " + positive)
        if name == "floor":
            return self._op("cvt.rmi.f32.f32", "f", a[0])
        if name == "ceil":
            return self._op("cvt.rpi.f32.f32", "f", a[0])
        if name == "trunc":
            return self._op("cvt.rzi.f32.f32", "f", a[0])
        if name == "round":
            whole = self._op("cvt.rzi.f32.f32", "f", a[0])
            rest = self._op("sub.rn.f32", "f", a[0] + ", " + whole)
            distance = self._op("abs.f32", "f", rest)
            away = self._op("setp.ge.f32", "p", distance + ", " + self._HALF)
            negative = self._op("setp.lt.f32", "p", a[0] + ", " + self._ZERO)
            step = self._op("selp.f32", "f", "0fBF800000, " + self._ONE + ", " + negative)
            next = self._op("add.rn.f32", "f", whole + ", " + step)
            return self._op("selp.f32", "f", next + ", " + whole + ", " + away)
        if name == "fract":
            whole = self._op("cvt.rmi.f32.f32", "f", a[0])
            return self._op("sub.rn.f32", "f", a[0] + ", " + whole)
        if name == "sqrt":
            return self._op("sqrt.rn.f32", "f", a[0])
        if name == "inverseSqrt":
            root = self._op("sqrt.rn.f32", "f", a[0])
            return self._op("div.rn.f32", "f", self._ONE + ", " + root)
        if name == "saturate":
            return self._saturate(a[0])
        if name == "mix":
            span = self._op("sub.rn.f32", "f", a[1] + ", " + a[0])
            part = self._op("mul.rn.f32", "f", span + ", " + a[2])
            return self._op("add.rn.f32", "f", a[0] + ", " + part)
        if name == "step":
            reached = self._op("setp.ge.f32", "p", a[1] + ", " + a[0])
            return self._op("selp.f32", "f", self._ONE + ", " + self._ZERO + ", " + reached)
        if name == "smoothstep":
            above = self._op("sub.rn.f32", "f", a[2] + ", " + a[0])
            span = self._op("sub.rn.f32", "f", a[1] + ", " + a[0])
            t = self._saturate(self._op("div.rn.f32", "f", above + ", " + span))
            square = self._op("mul.rn.f32", "f", t + ", " + t)
            twice = self._op("mul.rn.f32", "f", self._TWO + ", " + t)
            rest = self._op("sub.rn.f32", "f", self._THREE + ", " + twice)
            return self._op("mul.rn.f32", "f", square + ", " + rest)
        if name == "fma":
            return self._op("fma.rn.f32", "f", a[0] + ", " + a[1] + ", " + a[2])
        self._fail("built-in '" + name + "' is not defined for float operands")
        return a[0]

    def _integer_builtin(self, name: str, scalar: IRGpuScalar | None, a: list[str]) -> str:
        sign = "u32"
        if scalar == IRGpuScalar.INT:
            sign = "s32"
        if name == "abs":
            if scalar == IRGpuScalar.INT:
                return self._op("abs.s32", "r", a[0])
            return a[0]
        if name == "min" or name == "max":
            return self._op(name + "." + sign, "r", a[0] + ", " + a[1])
        if name == "clamp":
            low = self._op("max." + sign, "r", a[0] + ", " + a[1])
            return self._op("min." + sign, "r", low + ", " + a[2])
        if name == "sign" and scalar == IRGpuScalar.INT:
            positive = self._op("setp.gt.s32", "p", a[0] + ", 0")
            negative = self._op("setp.lt.s32", "p", a[0] + ", 0")
            below = self._op("selp.b32", "r", "-1, 0, " + negative)
            return self._op("selp.b32", "r", "1, " + below + ", " + positive)
        if name == "countOneBits":
            return self._op("popc.b32", "r", a[0])
        if name == "reverseBits":
            return self._op("brev.b32", "r", a[0])
        self._fail("built-in '" + name + "' is not defined for integer operands")
        return a[0]

    def _length(self, registers: list[str]) -> str:
        if len(registers) == 1:
            return self._op("abs.f32", "f", registers[0])
        return self._op("sqrt.rn.f32", "f", self._dot(registers, 0, 1, registers, 0, len(registers)))

    def _determinant(self, m: list[str], size: int) -> str:
        if size == 3:
            first = self._minor(m[4], m[8], m[5], m[7])
            second = self._minor(m[3], m[8], m[5], m[6])
            third = self._minor(m[3], m[7], m[4], m[6])
            total = self._op("mul.rn.f32", "f", m[0] + ", " + first)
            total = self._op("sub.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", m[1] + ", " + second))
            return self._op("add.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", m[2] + ", " + third))
        s0 = self._minor(m[0], m[5], m[1], m[4])
        s1 = self._minor(m[0], m[6], m[2], m[4])
        s2 = self._minor(m[0], m[7], m[3], m[4])
        s3 = self._minor(m[1], m[6], m[2], m[5])
        s4 = self._minor(m[1], m[7], m[3], m[5])
        s5 = self._minor(m[2], m[7], m[3], m[6])
        c5 = self._minor(m[10], m[15], m[11], m[14])
        c4 = self._minor(m[9], m[15], m[11], m[13])
        c3 = self._minor(m[9], m[14], m[10], m[13])
        c2 = self._minor(m[8], m[15], m[11], m[12])
        c1 = self._minor(m[8], m[14], m[10], m[12])
        c0 = self._minor(m[8], m[13], m[9], m[12])
        total = self._op("mul.rn.f32", "f", s0 + ", " + c5)
        total = self._op("sub.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", s1 + ", " + c4))
        total = self._op("add.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", s2 + ", " + c3))
        total = self._op("add.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", s3 + ", " + c2))
        total = self._op("sub.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", s4 + ", " + c1))
        return self._op("add.rn.f32", "f", total + ", " + self._op("mul.rn.f32", "f", s5 + ", " + c0))

    def _minor(self, a: str, b: str, c: str, d: str) -> str:
        """``a * b - c * d``, three rounded operations."""
        first = self._op("mul.rn.f32", "f", a + ", " + b)
        second = self._op("mul.rn.f32", "f", c + ", " + d)
        return self._op("sub.rn.f32", "f", first + ", " + second)

    def _builtin(self, instruction: IRGpuInstruction) -> None:
        name = instruction.text
        if name == "workgroupBarrier":
            self._emit("bar.sync 0")
            return
        arguments: list[PtxValue] = []
        for number in instruction.operands:
            arguments.append(self._value(number))
        if len(arguments) == 0:
            self._fail("built-in '" + name + "' does not exist in a compute stage")
        result = PtxValue(self._result_type(instruction))
        first = arguments[0]
        if name == "pack4x8unorm":
            packed = ""
            for index in range(4):
                clamped = self._saturate(first.registers[index])
                scaled = self._op("mul.rn.f32", "f", clamped + ", 0f437f0000")
                rounded = self._op("cvt.rni.u32.f32", "r", scaled)
                if index == 0:
                    packed = rounded
                else:
                    shifted = self._op("shl.b32", "r", rounded + ", " + str(index * 8))
                    packed = self._op("or.b32", "r", packed + ", " + shifted)
            result.registers.append(packed)
        elif name == "unpack4x8unorm":
            source_word = first.registers[0]
            for index in range(4):
                shifted = source_word if index == 0 else self._op("shr.u32", "r", source_word + ", " + str(index * 8))
                masked = self._op("and.b32", "r", shifted + ", 255")
                as_float = self._op("cvt.rn.f32.u32", "f", masked)
                result.registers.append(self._op("div.rn.f32", "f", as_float + ", 0f437f0000"))
        elif name == "dot":
            result.registers.append(self._dot(first.registers, 0, 1, arguments[1].registers, 0, len(first.registers)))
        elif name == "cross":
            a = first.registers
            b = arguments[1].registers
            result.registers.append(self._minor(a[1], b[2], a[2], b[1]))
            result.registers.append(self._minor(a[2], b[0], a[0], b[2]))
            result.registers.append(self._minor(a[0], b[1], a[1], b[0]))
        elif name == "length":
            result.registers.append(self._length(first.registers))
        elif name == "distance":
            difference: list[str] = []
            for index in range(len(first.registers)):
                difference.append(
                    self._op("sub.rn.f32", "f", first.registers[index] + ", " + arguments[1].registers[index])
                )
            result.registers.append(self._length(difference))
        elif name == "normalize":
            length = self._length(first.registers)
            for register in first.registers:
                result.registers.append(self._op("div.rn.f32", "f", register + ", " + length))
        elif name == "reflect":
            normal = arguments[1].registers
            along = self._dot(normal, 0, 1, first.registers, 0, len(normal))
            twice = self._op("mul.rn.f32", "f", self._TWO + ", " + along)
            for index in range(len(normal)):
                part = self._op("mul.rn.f32", "f", twice + ", " + normal[index])
                result.registers.append(self._op("sub.rn.f32", "f", first.registers[index] + ", " + part))
        elif name == "isNan":
            result.registers.append(self._op("setp.nan.f32", "p", first.registers[0] + ", " + first.registers[0]))
        elif name == "isInf":
            magnitude = self._op("abs.f32", "f", first.registers[0])
            result.registers.append(self._op("setp.eq.f32", "p", magnitude + ", " + self._INFINITY))
        elif name == "transpose":
            size = first.type.rows
            for column in range(size):
                for row in range(size):
                    result.registers.append(first.registers[row * size + column])
        elif name == "determinant":
            result.registers.append(self._determinant(first.registers, first.type.rows))
        else:
            is_float = first.type.scalar == IRGpuScalar.FLOAT
            for index in range(len(first.registers)):
                leaves: list[str] = []
                for argument in arguments:
                    if len(argument.registers) == 1:
                        leaves.append(argument.registers[0])
                    else:
                        leaves.append(argument.registers[index])
                if is_float:
                    result.registers.append(self._float_builtin(name, leaves))
                else:
                    result.registers.append(self._integer_builtin(name, first.type.scalar, leaves))
        self._define(instruction, result)

    # ------------------------------------------------------------------
    # The math prelude. PTX on sm_60 has no instruction for these functions
    # that stays inside the 4 ULP budget, so each is a routine that evaluates
    # in binary64 and rounds once to binary32. The text is fixed.
    # ------------------------------------------------------------------

    def _math_needs(self, name: str) -> list[str]:
        if name == "exp" or name == "exp2" or name == "sinh" or name == "cosh" or name == "tanh":
            return ["exp64"]
        if name == "log" or name == "log2":
            return ["log64"]
        if name == "pow":
            return ["log64", "exp64"]
        if name == "sin" or name == "cos" or name == "tan":
            return ["trig64"]
        if name == "asin" or name == "acos" or name == "atan" or name == "atan2":
            return ["atan64"]
        return []

    def _emit_math(self) -> None:
        used: dict[str, bool] = {}
        for index in self._entry.functions:
            self._collect_math(self._module.functions[index], used)
        self._collect_math(self._module.functions[self._entry.function_index], used)
        for name in self._MATH_ORDER:
            if name in used:
                self._lines.extend(self._math_lines(name))
                self._lines.append("")

    def _collect_math(self, function: IRGpuFunction, used: dict[str, bool]) -> None:
        for instruction in function.instructions:
            if instruction.op == IRGpuOp.BUILTIN and self._is_math(instruction.text):
                used[instruction.text] = True
                for needed in self._math_needs(instruction.text):
                    used[needed] = True

    def _math_lines(self, name: str) -> list[str]:
        return list(self._MATH_TEXT[name])

    # BEGIN MATH TABLE
    _MATH_TEXT: ClassVar[dict[str, tuple[str, ...]]] = {
        "exp64": (
            ".func (.param .f64 __btrc_ret) __btrc_ptx_exp64(",
            "    .param .f64 __btrc_p0",
            ")",
            "{",
            "    .reg .pred %p<2>;",
            "    .reg .b32 %r<2>;",
            "    .reg .b64 %rd<2>;",
            "    .reg .f64 %fd<30>;",
            "    ld.param.f64 %fd0, [__btrc_p0];",
            "    setp.gt.f64 %p0, %fd0, 0d4069000000000000;",
            "    selp.f64 %fd1, 0d4069000000000000, %fd0, %p0;",
            "    setp.lt.f64 %p1, %fd1, 0dC069000000000000;",
            "    selp.f64 %fd2, 0dC069000000000000, %fd1, %p1;",
            "    mul.rn.f64 %fd3, %fd2, 0d3FF71547652B82FE;",
            "    cvt.rni.s32.f64 %r0, %fd3;",
            "    cvt.rn.f64.s32 %fd4, %r0;",
            "    mul.rn.f64 %fd5, %fd4, 0d3FE62E42FEE00000;",
            "    sub.rn.f64 %fd6, %fd2, %fd5;",
            "    mul.rn.f64 %fd7, %fd4, 0d3DEA39EF35793C76;",
            "    sub.rn.f64 %fd8, %fd6, %fd7;",
            "    mov.f64 %fd9, 0d3EC71DE3A556C734;",
            "    mul.rn.f64 %fd10, %fd9, %fd8;",
            "    add.rn.f64 %fd11, %fd10, 0d3EFA01A01A01A01A;",
            "    mul.rn.f64 %fd12, %fd11, %fd8;",
            "    add.rn.f64 %fd13, %fd12, 0d3F2A01A01A01A01A;",
            "    mul.rn.f64 %fd14, %fd13, %fd8;",
            "    add.rn.f64 %fd15, %fd14, 0d3F56C16C16C16C17;",
            "    mul.rn.f64 %fd16, %fd15, %fd8;",
            "    add.rn.f64 %fd17, %fd16, 0d3F81111111111111;",
            "    mul.rn.f64 %fd18, %fd17, %fd8;",
            "    add.rn.f64 %fd19, %fd18, 0d3FA5555555555555;",
            "    mul.rn.f64 %fd20, %fd19, %fd8;",
            "    add.rn.f64 %fd21, %fd20, 0d3FC5555555555555;",
            "    mul.rn.f64 %fd22, %fd21, %fd8;",
            "    add.rn.f64 %fd23, %fd22, 0d3FE0000000000000;",
            "    mul.rn.f64 %fd24, %fd23, %fd8;",
            "    add.rn.f64 %fd25, %fd24, 0d3FF0000000000000;",
            "    mul.rn.f64 %fd26, %fd25, %fd8;",
            "    add.rn.f64 %fd27, %fd26, 0d3FF0000000000000;",
            "    add.s32 %r1, %r0, 1023;",
            "    cvt.u64.u32 %rd0, %r1;",
            "    shl.b64 %rd1, %rd0, 52;",
            "    mov.b64 %fd28, %rd1;",
            "    mul.rn.f64 %fd29, %fd27, %fd28;",
            "    st.param.f64 [__btrc_ret+0], %fd29;",
            "    ret;",
            "}",
        ),
        "log64": (
            ".func (.param .f64 __btrc_ret) __btrc_ptx_log64(",
            "    .param .f64 __btrc_p0",
            ")",
            "{",
            "    .reg .pred %p<5>;",
            "    .reg .b32 %r<4>;",
            "    .reg .b64 %rd<5>;",
            "    .reg .f64 %fd<34>;",
            "    ld.param.f64 %fd0, [__btrc_p0];",
            "    mov.b64 %rd0, %fd0;",
            "    shr.u64 %rd1, %rd0, 52;",
            "    and.b64 %rd2, %rd1, 2047;",
            "    cvt.u32.u64 %r0, %rd2;",
            "    sub.s32 %r1, %r0, 1023;",
            "    and.b64 %rd3, %rd0, 4503599627370495;",
            "    or.b64 %rd4, %rd3, 4607182418800017408;",
            "    mov.b64 %fd1, %rd4;",
            "    setp.gt.f64 %p0, %fd1, 0d3FF6A09E667F3BCD;",
            "    mul.rn.f64 %fd2, %fd1, 0d3FE0000000000000;",
            "    selp.f64 %fd3, %fd2, %fd1, %p0;",
            "    add.s32 %r2, %r1, 1;",
            "    selp.b32 %r3, %r2, %r1, %p0;",
            "    sub.rn.f64 %fd4, %fd3, 0d3FF0000000000000;",
            "    add.rn.f64 %fd5, %fd3, 0d3FF0000000000000;",
            "    div.rn.f64 %fd6, %fd4, %fd5;",
            "    mul.rn.f64 %fd7, %fd6, %fd6;",
            "    mov.f64 %fd8, 0d3FB1111111111111;",
            "    mul.rn.f64 %fd9, %fd8, %fd7;",
            "    add.rn.f64 %fd10, %fd9, 0d3FB3B13B13B13B14;",
            "    mul.rn.f64 %fd11, %fd10, %fd7;",
            "    add.rn.f64 %fd12, %fd11, 0d3FB745D1745D1746;",
            "    mul.rn.f64 %fd13, %fd12, %fd7;",
            "    add.rn.f64 %fd14, %fd13, 0d3FBC71C71C71C71C;",
            "    mul.rn.f64 %fd15, %fd14, %fd7;",
            "    add.rn.f64 %fd16, %fd15, 0d3FC2492492492492;",
            "    mul.rn.f64 %fd17, %fd16, %fd7;",
            "    add.rn.f64 %fd18, %fd17, 0d3FC999999999999A;",
            "    mul.rn.f64 %fd19, %fd18, %fd7;",
            "    add.rn.f64 %fd20, %fd19, 0d3FD5555555555555;",
            "    mul.rn.f64 %fd21, %fd20, %fd7;",
            "    add.rn.f64 %fd22, %fd21, 0d3FF0000000000000;",
            "    add.rn.f64 %fd23, %fd6, %fd6;",
            "    mul.rn.f64 %fd24, %fd23, %fd22;",
            "    cvt.rn.f64.s32 %fd25, %r3;",
            "    mul.rn.f64 %fd26, %fd25, 0d3DEA39EF35793C76;",
            "    mul.rn.f64 %fd27, %fd25, 0d3FE62E42FEE00000;",
            "    add.rn.f64 %fd28, %fd24, %fd26;",
            "    add.rn.f64 %fd29, %fd28, %fd27;",
            "    setp.eq.f64 %p1, %fd0, 0d0000000000000000;",
            "    selp.f64 %fd30, 0dFFF0000000000000, %fd29, %p1;",
            "    setp.lt.f64 %p2, %fd0, 0d0000000000000000;",
            "    selp.f64 %fd31, 0d7FF8000000000000, %fd30, %p2;",
            "    setp.eq.f64 %p3, %fd0, 0d7FF0000000000000;",
            "    selp.f64 %fd32, 0d7FF0000000000000, %fd31, %p3;",
            "    setp.nan.f64 %p4, %fd0, %fd0;",
            "    selp.f64 %fd33, %fd0, %fd32, %p4;",
            "    st.param.f64 [__btrc_ret+0], %fd33;",
            "    ret;",
            "}",
        ),
        "trig64": (
            ".func (.param .f64 __btrc_ret) __btrc_ptx_trig64(",
            "    .param .f64 __btrc_p0,",
            "    .param .b32 __btrc_p1",
            ")",
            "{",
            "    .reg .pred %p<3>;",
            "    .reg .b32 %r<1>;",
            "    .reg .b64 %rd<5>;",
            "    .reg .f64 %fd<42>;",
            "    ld.param.f64 %fd0, [__btrc_p0];",
            "    ld.param.b32 %r0, [__btrc_p1];",
            "    abs.f64 %fd1, %fd0;",
            "    mul.rn.f64 %fd2, %fd0, 0d3FE45F306DC9C883;",
            "    cvt.rni.f64.f64 %fd3, %fd2;",
            "    neg.f64 %fd4, %fd3;",
            "    fma.rn.f64 %fd5, %fd4, 0d3FF921FB54442D18, %fd0;",
            "    fma.rn.f64 %fd6, %fd4, 0d3C91A62633145C07, %fd5;",
            "    fma.rn.f64 %fd7, %fd4, 0dB91F1976B7ED8FBC, %fd6;",
            "    cvt.rzi.s64.f64 %rd0, %fd3;",
            "    cvt.u64.u32 %rd1, %r0;",
            "    add.s64 %rd2, %rd0, %rd1;",
            "    mul.rn.f64 %fd8, %fd7, %fd7;",
            "    mov.f64 %fd9, 0d3DE6124613A86D09;",
            "    mul.rn.f64 %fd10, %fd9, %fd8;",
            "    add.rn.f64 %fd11, %fd10, 0dBE5AE64567F544E4;",
            "    mul.rn.f64 %fd12, %fd11, %fd8;",
            "    add.rn.f64 %fd13, %fd12, 0d3EC71DE3A556C734;",
            "    mul.rn.f64 %fd14, %fd13, %fd8;",
            "    add.rn.f64 %fd15, %fd14, 0dBF2A01A01A01A01A;",
            "    mul.rn.f64 %fd16, %fd15, %fd8;",
            "    add.rn.f64 %fd17, %fd16, 0d3F81111111111111;",
            "    mul.rn.f64 %fd18, %fd17, %fd8;",
            "    add.rn.f64 %fd19, %fd18, 0dBFC5555555555555;",
            "    mul.rn.f64 %fd20, %fd19, %fd8;",
            "    add.rn.f64 %fd21, %fd20, 0d3FF0000000000000;",
            "    mul.rn.f64 %fd22, %fd7, %fd21;",
            "    mov.f64 %fd23, 0dBDA93974A8C07C9D;",
            "    mul.rn.f64 %fd24, %fd23, %fd8;",
            "    add.rn.f64 %fd25, %fd24, 0d3E21EED8EFF8D898;",
            "    mul.rn.f64 %fd26, %fd25, %fd8;",
            "    add.rn.f64 %fd27, %fd26, 0dBE927E4FB7789F5C;",
            "    mul.rn.f64 %fd28, %fd27, %fd8;",
            "    add.rn.f64 %fd29, %fd28, 0d3EFA01A01A01A01A;",
            "    mul.rn.f64 %fd30, %fd29, %fd8;",
            "    add.rn.f64 %fd31, %fd30, 0dBF56C16C16C16C17;",
            "    mul.rn.f64 %fd32, %fd31, %fd8;",
            "    add.rn.f64 %fd33, %fd32, 0d3FA5555555555555;",
            "    mul.rn.f64 %fd34, %fd33, %fd8;",
            "    add.rn.f64 %fd35, %fd34, 0dBFE0000000000000;",
            "    mul.rn.f64 %fd36, %fd35, %fd8;",
            "    add.rn.f64 %fd37, %fd36, 0d3FF0000000000000;",
            "    and.b64 %rd3, %rd2, 1;",
            "    setp.ne.b64 %p0, %rd3, 0;",
            "    selp.f64 %fd38, %fd37, %fd22, %p0;",
            "    and.b64 %rd4, %rd2, 2;",
            "    setp.ne.b64 %p1, %rd4, 0;",
            "    neg.f64 %fd39, %fd38;",
            "    selp.f64 %fd40, %fd39, %fd38, %p1;",
            "    setp.lt.f64 %p2, %fd1, 0d4310000000000000;",
            "    selp.f64 %fd41, %fd40, 0d7FF8000000000000, %p2;",
            "    st.param.f64 [__btrc_ret+0], %fd41;",
            "    ret;",
            "}",
        ),
        "atan64": (
            ".func (.param .f64 __btrc_ret) __btrc_ptx_atan64(",
            "    .param .f64 __btrc_p0",
            ")",
            "{",
            "    .reg .pred %p<3>;",
            "    .reg .f64 %fd<43>;",
            "    ld.param.f64 %fd0, [__btrc_p0];",
            "    abs.f64 %fd1, %fd0;",
            "    setp.gt.f64 %p0, %fd1, 0d3FF0000000000000;",
            "    div.rn.f64 %fd2, 0d3FF0000000000000, %fd1;",
            "    selp.f64 %fd3, %fd2, %fd1, %p0;",
            "    setp.gt.f64 %p1, %fd3, 0d3FDA827999FCEF34;",
            "    sub.rn.f64 %fd4, %fd3, 0d3FF0000000000000;",
            "    add.rn.f64 %fd5, %fd3, 0d3FF0000000000000;",
            "    div.rn.f64 %fd6, %fd4, %fd5;",
            "    selp.f64 %fd7, %fd6, %fd3, %p1;",
            "    selp.f64 %fd8, 0d3FE921FB54442D18, 0d0000000000000000, %p1;",
            "    mul.rn.f64 %fd9, %fd7, %fd7;",
            "    mov.f64 %fd10, 0dBFA2F684BDA12F68;",
            "    mul.rn.f64 %fd11, %fd10, %fd9;",
            "    add.rn.f64 %fd12, %fd11, 0d3FA47AE147AE147B;",
            "    mul.rn.f64 %fd13, %fd12, %fd9;",
            "    add.rn.f64 %fd14, %fd13, 0dBFA642C8590B2164;",
            "    mul.rn.f64 %fd15, %fd14, %fd9;",
            "    add.rn.f64 %fd16, %fd15, 0d3FA8618618618618;",
            "    mul.rn.f64 %fd17, %fd16, %fd9;",
            "    add.rn.f64 %fd18, %fd17, 0dBFAAF286BCA1AF28;",
            "    mul.rn.f64 %fd19, %fd18, %fd9;",
            "    add.rn.f64 %fd20, %fd19, 0d3FAE1E1E1E1E1E1E;",
            "    mul.rn.f64 %fd21, %fd20, %fd9;",
            "    add.rn.f64 %fd22, %fd21, 0dBFB1111111111111;",
            "    mul.rn.f64 %fd23, %fd22, %fd9;",
            "    add.rn.f64 %fd24, %fd23, 0d3FB3B13B13B13B14;",
            "    mul.rn.f64 %fd25, %fd24, %fd9;",
            "    add.rn.f64 %fd26, %fd25, 0dBFB745D1745D1746;",
            "    mul.rn.f64 %fd27, %fd26, %fd9;",
            "    add.rn.f64 %fd28, %fd27, 0d3FBC71C71C71C71C;",
            "    mul.rn.f64 %fd29, %fd28, %fd9;",
            "    add.rn.f64 %fd30, %fd29, 0dBFC2492492492492;",
            "    mul.rn.f64 %fd31, %fd30, %fd9;",
            "    add.rn.f64 %fd32, %fd31, 0d3FC999999999999A;",
            "    mul.rn.f64 %fd33, %fd32, %fd9;",
            "    add.rn.f64 %fd34, %fd33, 0dBFD5555555555555;",
            "    mul.rn.f64 %fd35, %fd34, %fd9;",
            "    add.rn.f64 %fd36, %fd35, 0d3FF0000000000000;",
            "    mul.rn.f64 %fd37, %fd7, %fd36;",
            "    add.rn.f64 %fd38, %fd8, %fd37;",
            "    sub.rn.f64 %fd39, 0d3FF921FB54442D18, %fd38;",
            "    selp.f64 %fd40, %fd39, %fd38, %p0;",
            "    setp.lt.f64 %p2, %fd0, 0d0000000000000000;",
            "    neg.f64 %fd41, %fd40;",
            "    selp.f64 %fd42, %fd41, %fd40, %p2;",
            "    st.param.f64 [__btrc_ret+0], %fd42;",
            "    ret;",
            "}",
        ),
        "exp": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_exp(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<2>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_exp64, (__btrc_a0);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd1;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "exp2": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_exp2(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<3>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    mul.rn.f64 %fd1, %fd0, 0d3FE62E42FEFA39EF;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd1;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_exp64, (__btrc_a0);",
            "    ld.param.f64 %fd2, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd2;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "log": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_log(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<2>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_log64, (__btrc_a0);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd1;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "log2": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_log2(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<3>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_log64, (__btrc_a0);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    mul.rn.f64 %fd2, %fd1, 0d3FF71547652B82FE;",
            "    cvt.rn.f32.f64 %f1, %fd2;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "pow": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_pow(",
            "    .param .f32 __btrc_p0,",
            "    .param .f32 __btrc_p1",
            ")",
            "{",
            "    .reg .pred %p<7>;",
            "    .reg .b64 %rd<2>;",
            "    .reg .f32 %f<3>;",
            "    .reg .f64 %fd<14>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    ld.param.f32 %f1, [__btrc_p1];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    cvt.f64.f32 %fd1, %f1;",
            "    abs.f64 %fd2, %fd0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd2;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_log64, (__btrc_a0);",
            "    ld.param.f64 %fd3, [__btrc_r+0];",
            "    }",
            "    mul.rn.f64 %fd4, %fd1, %fd3;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd4;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_exp64, (__btrc_a0);",
            "    ld.param.f64 %fd5, [__btrc_r+0];",
            "    }",
            "    cvt.rzi.f64.f64 %fd6, %fd1;",
            "    setp.eq.f64 %p0, %fd6, %fd1;",
            "    cvt.rzi.s64.f64 %rd0, %fd1;",
            "    and.b64 %rd1, %rd0, 1;",
            "    setp.ne.b64 %p1, %rd1, 0;",
            "    abs.f64 %fd7, %fd1;",
            "    setp.lt.f64 %p2, %fd7, 0d4170000000000000;",
            "    and.pred %p3, %p1, %p2;",
            "    setp.lt.f64 %p4, %fd0, 0d0000000000000000;",
            "    neg.f64 %fd8, %fd5;",
            "    selp.f64 %fd9, %fd8, %fd5, %p3;",
            "    selp.f64 %fd10, %fd9, 0d7FF8000000000000, %p0;",
            "    selp.f64 %fd11, %fd10, %fd5, %p4;",
            "    setp.eq.f64 %p5, %fd0, 0d3FF0000000000000;",
            "    selp.f64 %fd12, 0d3FF0000000000000, %fd11, %p5;",
            "    setp.eq.f64 %p6, %fd1, 0d0000000000000000;",
            "    selp.f64 %fd13, 0d3FF0000000000000, %fd12, %p6;",
            "    cvt.rn.f32.f64 %f2, %fd13;",
            "    st.param.f32 [__btrc_ret+0], %f2;",
            "    ret;",
            "}",
        ),
        "sin": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_sin(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<2>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .b32 __btrc_a1;",
            "    st.param.b32 [__btrc_a1+0], 0;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_trig64, (__btrc_a0, __btrc_a1);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd1;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "cos": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_cos(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<2>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .b32 __btrc_a1;",
            "    st.param.b32 [__btrc_a1+0], 1;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_trig64, (__btrc_a0, __btrc_a1);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd1;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "tan": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_tan(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<4>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .b32 __btrc_a1;",
            "    st.param.b32 [__btrc_a1+0], 0;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_trig64, (__btrc_a0, __btrc_a1);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .b32 __btrc_a1;",
            "    st.param.b32 [__btrc_a1+0], 1;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_trig64, (__btrc_a0, __btrc_a1);",
            "    ld.param.f64 %fd2, [__btrc_r+0];",
            "    }",
            "    div.rn.f64 %fd3, %fd1, %fd2;",
            "    cvt.rn.f32.f64 %f1, %fd3;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "asin": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_asin(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<7>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    sub.rn.f64 %fd1, 0d3FF0000000000000, %fd0;",
            "    add.rn.f64 %fd2, 0d3FF0000000000000, %fd0;",
            "    mul.rn.f64 %fd3, %fd1, %fd2;",
            "    sqrt.rn.f64 %fd4, %fd3;",
            "    div.rn.f64 %fd5, %fd0, %fd4;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd5;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_atan64, (__btrc_a0);",
            "    ld.param.f64 %fd6, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd6;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "acos": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_acos(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .pred %p<1>;",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<10>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    sub.rn.f64 %fd1, 0d3FF0000000000000, %fd0;",
            "    add.rn.f64 %fd2, 0d3FF0000000000000, %fd0;",
            "    mul.rn.f64 %fd3, %fd1, %fd2;",
            "    sqrt.rn.f64 %fd4, %fd3;",
            "    abs.f64 %fd5, %fd0;",
            "    div.rn.f64 %fd6, %fd4, %fd5;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd6;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_atan64, (__btrc_a0);",
            "    ld.param.f64 %fd7, [__btrc_r+0];",
            "    }",
            "    setp.lt.f64 %p0, %fd0, 0d0000000000000000;",
            "    sub.rn.f64 %fd8, 0d400921FB54442D18, %fd7;",
            "    selp.f64 %fd9, %fd8, %fd7, %p0;",
            "    cvt.rn.f32.f64 %f1, %fd9;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "atan": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_atan(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<2>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd0;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_atan64, (__btrc_a0);",
            "    ld.param.f64 %fd1, [__btrc_r+0];",
            "    }",
            "    cvt.rn.f32.f64 %f1, %fd1;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "atan2": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_atan2(",
            "    .param .f32 __btrc_p0,",
            "    .param .f32 __btrc_p1",
            ")",
            "{",
            "    .reg .pred %p<8>;",
            "    .reg .f32 %f<3>;",
            "    .reg .f64 %fd<12>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    ld.param.f32 %f1, [__btrc_p1];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    cvt.f64.f32 %fd1, %f1;",
            "    abs.f64 %fd2, %fd0;",
            "    abs.f64 %fd3, %fd1;",
            "    div.rn.f64 %fd4, %fd2, %fd3;",
            "    setp.eq.f64 %p0, %fd2, 0d7FF0000000000000;",
            "    setp.eq.f64 %p1, %fd3, 0d7FF0000000000000;",
            "    and.pred %p2, %p0, %p1;",
            "    selp.f64 %fd5, 0d3FF0000000000000, %fd4, %p2;",
            "    setp.eq.f64 %p3, %fd2, 0d0000000000000000;",
            "    setp.eq.f64 %p4, %fd3, 0d0000000000000000;",
            "    and.pred %p5, %p3, %p4;",
            "    selp.f64 %fd6, 0d0000000000000000, %fd5, %p5;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd6;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_atan64, (__btrc_a0);",
            "    ld.param.f64 %fd7, [__btrc_r+0];",
            "    }",
            "    setp.lt.f64 %p6, %fd1, 0d0000000000000000;",
            "    sub.rn.f64 %fd8, 0d400921FB54442D18, %fd7;",
            "    selp.f64 %fd9, %fd8, %fd7, %p6;",
            "    setp.lt.f64 %p7, %fd0, 0d0000000000000000;",
            "    neg.f64 %fd10, %fd9;",
            "    selp.f64 %fd11, %fd10, %fd9, %p7;",
            "    cvt.rn.f32.f64 %f2, %fd11;",
            "    st.param.f32 [__btrc_ret+0], %f2;",
            "    ret;",
            "}",
        ),
        "sinh": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_sinh(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .pred %p<2>;",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<16>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    abs.f64 %fd1, %fd0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd1;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_exp64, (__btrc_a0);",
            "    ld.param.f64 %fd2, [__btrc_r+0];",
            "    }",
            "    div.rn.f64 %fd3, 0d3FF0000000000000, %fd2;",
            "    sub.rn.f64 %fd4, %fd2, %fd3;",
            "    mul.rn.f64 %fd5, %fd4, 0d3FE0000000000000;",
            "    mul.rn.f64 %fd6, %fd1, %fd1;",
            "    mov.f64 %fd7, 0d3F81111111111111;",
            "    mul.rn.f64 %fd8, %fd7, %fd6;",
            "    add.rn.f64 %fd9, %fd8, 0d3FC5555555555555;",
            "    mul.rn.f64 %fd10, %fd9, %fd6;",
            "    add.rn.f64 %fd11, %fd10, 0d3FF0000000000000;",
            "    mul.rn.f64 %fd12, %fd1, %fd11;",
            "    setp.lt.f64 %p0, %fd1, 0d3F50624DD2F1A9FC;",
            "    selp.f64 %fd13, %fd12, %fd5, %p0;",
            "    setp.lt.f64 %p1, %fd0, 0d0000000000000000;",
            "    neg.f64 %fd14, %fd13;",
            "    selp.f64 %fd15, %fd14, %fd13, %p1;",
            "    cvt.rn.f32.f64 %f1, %fd15;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "cosh": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_cosh(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<6>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    abs.f64 %fd1, %fd0;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd1;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_exp64, (__btrc_a0);",
            "    ld.param.f64 %fd2, [__btrc_r+0];",
            "    }",
            "    div.rn.f64 %fd3, 0d3FF0000000000000, %fd2;",
            "    add.rn.f64 %fd4, %fd2, %fd3;",
            "    mul.rn.f64 %fd5, %fd4, 0d3FE0000000000000;",
            "    cvt.rn.f32.f64 %f1, %fd5;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
        "tanh": (
            ".func (.param .f32 __btrc_ret) __btrc_ptx_tanh(",
            "    .param .f32 __btrc_p0",
            ")",
            "{",
            "    .reg .pred %p<2>;",
            "    .reg .f32 %f<2>;",
            "    .reg .f64 %fd<17>;",
            "    ld.param.f32 %f0, [__btrc_p0];",
            "    cvt.f64.f32 %fd0, %f0;",
            "    abs.f64 %fd1, %fd0;",
            "    add.rn.f64 %fd2, %fd1, %fd1;",
            "    {",
            "    .param .f64 __btrc_a0;",
            "    st.param.f64 [__btrc_a0+0], %fd2;",
            "    .param .f64 __btrc_r;",
            "    call.uni (__btrc_r), __btrc_ptx_exp64, (__btrc_a0);",
            "    ld.param.f64 %fd3, [__btrc_r+0];",
            "    }",
            "    sub.rn.f64 %fd4, %fd3, 0d3FF0000000000000;",
            "    add.rn.f64 %fd5, %fd3, 0d3FF0000000000000;",
            "    div.rn.f64 %fd6, %fd4, %fd5;",
            "    mul.rn.f64 %fd7, %fd1, %fd1;",
            "    mov.f64 %fd8, 0d3FC1111111111111;",
            "    mul.rn.f64 %fd9, %fd8, %fd7;",
            "    add.rn.f64 %fd10, %fd9, 0dBFD5555555555555;",
            "    mul.rn.f64 %fd11, %fd10, %fd7;",
            "    add.rn.f64 %fd12, %fd11, 0d3FF0000000000000;",
            "    mul.rn.f64 %fd13, %fd1, %fd12;",
            "    setp.lt.f64 %p0, %fd1, 0d3F50624DD2F1A9FC;",
            "    selp.f64 %fd14, %fd13, %fd6, %p0;",
            "    setp.lt.f64 %p1, %fd0, 0d0000000000000000;",
            "    neg.f64 %fd15, %fd14;",
            "    selp.f64 %fd16, %fd15, %fd14, %p1;",
            "    cvt.rn.f32.f64 %f1, %fd16;",
            "    st.param.f32 [__btrc_ret+0], %f1;",
            "    ret;",
            "}",
        ),
    }
    # END MATH TABLE
