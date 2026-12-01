"""Lookup, overload resolution and naming over the generated GPU tables."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from .generated import (
    GPU_BFLOAT16_FROM_FLOAT,
    GPU_BFLOAT16_TO_FLOAT,
    GPU_CALL_TYPE_ROWS,
    GPU_CONTEXT_ROWS,
    GPU_FEATURE_ROWS,
    GPU_FORMAT_ROWS,
    GPU_FUNCTION_ROWS,
    GPU_LIMITS,
    GPU_PLATFORM_BACKEND_ROWS,
    GPU_RESERVED_WORDS,
    GPU_RESOURCE_ROWS,
    GPU_SCALAR_ROWS,
    GPU_SIGNED_WRAPPING,
    GPU_SIGNED_WRAPPING_OPS,
    GPU_TARGET_ROWS,
    GPU_TYPED_CALL_NAMES,
    GPU_VALUE_TYPE_ROWS,
    GeneratedGpuCallTypeRow,
    GeneratedGpuContextRow,
    GeneratedGpuFormatRow,
    GeneratedGpuFunctionRow,
    GeneratedGpuPlatformBackendRow,
    GeneratedGpuResourceRow,
    GeneratedGpuScalarRow,
    GeneratedGpuTargetRow,
)


class GpuEmissionError(Exception):
    """An emitter met an ``IRGpuModule`` that breaks an invariant of section 3.3.

    Stage 4 and Stage 5 establish the invariants, so this is an internal
    compiler error, never a diagnostic about the program.
    """


@dataclass(frozen=True)
class GpuType:
    """One GPU value type as Stage 3 sees it; Stage 4 copies it into IRGpuType.

    ``kind`` is "void", "scalar", "vector", "matrix", "array", "struct" or
    "atomic"; ``scalar`` an IRGpuScalar spelling; ``rows`` a vector's width or
    a matrix's row count.
    """

    kind: str = "void"
    scalar: str = ""
    rows: int = 0
    columns: int = 0
    element: GpuType | None = None
    length: int = 0
    struct_name: str = ""

    VOID: ClassVar[GpuType]
    BOOL: ClassVar[GpuType]
    INT: ClassVar[GpuType]
    UINT: ClassVar[GpuType]
    FLOAT: ClassVar[GpuType]

    @classmethod
    def scalar_of(cls, scalar: str) -> GpuType:
        return cls("scalar", scalar)

    @classmethod
    def vector_of(cls, scalar: str, rows: int) -> GpuType:
        return cls("vector", scalar, rows)

    @classmethod
    def matrix_of(cls, size: int) -> GpuType:
        return cls("matrix", "f32", size, size)

    @classmethod
    def array_of(cls, element: GpuType, length: int) -> GpuType:
        return cls("array", element=element, length=length)

    @classmethod
    def struct_of(cls, name: str) -> GpuType:
        return cls("struct", struct_name=name)

    @classmethod
    def atomic_of(cls, scalar: str) -> GpuType:
        return cls("atomic", scalar)

    @property
    def is_void(self) -> bool:
        return self.kind == "void"

    @property
    def is_scalar(self) -> bool:
        return self.kind == "scalar"

    @property
    def is_vector(self) -> bool:
        return self.kind == "vector"

    @property
    def is_matrix(self) -> bool:
        return self.kind == "matrix"

    @property
    def is_numeric_scalar(self) -> bool:
        return self.kind == "scalar" and self.scalar != "bool"

    @property
    def is_integer(self) -> bool:
        """An integer scalar or a vector of them."""
        return self.kind in ("scalar", "vector") and self.scalar in ("u8", "i32", "u32", "i64", "u64")

    @property
    def is_float(self) -> bool:
        """A float scalar or a vector of them."""
        return self.kind in ("scalar", "vector") and self.scalar == "f32"

    @property
    def is_storage_only(self) -> bool:
        """Float16 and BFloat16: read as float, never computed on."""
        return self.kind == "scalar" and self.scalar in ("f16", "bf16")

    @property
    def component(self) -> GpuType:
        """The scalar type of a vector's or matrix's components."""
        return GpuType("scalar", self.scalar)

    @property
    def column(self) -> GpuType:
        """The vector type of one matrix column."""
        return GpuType("vector", self.scalar, self.rows)

    def spelling(self) -> str:
        """The type's spelling in the canonical dump (section 3.1)."""
        if self.kind == "void":
            return "void"
        if self.kind == "scalar":
            return self.scalar
        if self.kind == "vector":
            return f"{self.scalar}x{self.rows}"
        if self.kind == "matrix":
            return f"{self.scalar}x{self.columns}x{self.rows}"
        if self.kind == "array":
            return f"[{self.element.spelling()};{self.length}]"
        if self.kind == "struct":
            return f"struct.{self.struct_name}"
        return f"atomic.{self.scalar}"


GpuType.VOID = GpuType()
GpuType.BOOL = GpuType("scalar", "bool")
GpuType.INT = GpuType("scalar", "i32")
GpuType.UINT = GpuType("scalar", "u32")
GpuType.FLOAT = GpuType("scalar", "f32")


@dataclass(frozen=True)
class GpuFunctionMatch:
    """A built-in call resolved against one signature row."""

    row: GeneratedGpuFunctionRow
    signature: int
    params: tuple[GpuType, ...]
    returns: GpuType

    @property
    def name(self) -> str:
        return self.row.name


@dataclass(frozen=True)
class GpuCpuArgument:
    """How one operand reaches a CPU helper: converted to ``type``, then splatted by ``splat`` when set."""

    type: GpuType
    splat: str = ""


@dataclass(frozen=True)
class GpuCpuOperation:
    """A built-in value operation on the CPU (sections 2.3 and 2.4).

    ``helper`` is the runtime helper the operation calls, or "" when the
    operation is its only argument unchanged (``Float3(v)`` of a ``Float3``).
    ``negate`` wraps the call in ``!`` (``!=`` is the negated ``==``);
    ``swap`` passes the two operands to the helper in reverse order (``s * m``).
    ``arguments`` are always in source order.
    """

    helper: str
    arguments: tuple[GpuCpuArgument, ...]
    returns: GpuType
    negate: bool = False
    swap: bool = False


class GpuCatalog:
    """The one reader of the generated GPU tables.

    Every lookup either compiler stage or a shader emitter needs is answered
    here, so no stage holds a table of built-in names of its own.
    """

    _SCALAR_RANK: ClassVar[dict[str, int]] = {"i32": 1, "u32": 2, "f32": 3}
    _CLASS_SCALARS: ClassVar[dict[str, tuple[str, ...]]] = {
        "F": ("f32",),
        "I": ("i32", "u32"),
        "N": ("f32", "i32", "u32"),
        "G": ("f32", "i32"),
    }
    _SWIZZLE_SETS: ClassVar[tuple[str, str]] = ("xyzw", "rgba")
    STAGES: ClassVar[tuple[str, ...]] = ("compute", "vertex", "pixel")
    STORAGE_NAMES: ClassVar[tuple[str, str]] = ("Float16", "BFloat16")
    _CLASSES: ClassVar[frozenset[str]] = frozenset({"F", "I", "N", "G", "M"})
    _CPU_BINARY: ClassVar[dict[str, str]] = {
        "+": "add",
        "-": "sub",
        "*": "mul",
        "/": "div",
        "%": "rem",
        "&": "and",
        "|": "or",
        "^": "xor",
        "<<": "shl",
        ">>": "shr",
        "==": "eq",
        "!=": "ne",
        "<": "lt",
        "<=": "le",
        ">": "gt",
        ">=": "ge",
        "&&": "land",
        "||": "lor",
    }
    _CPU_ORDERED: ClassVar[frozenset[str]] = frozenset({"lt", "le", "gt", "ge", "land", "lor"})
    _CPU_INTEGER_ONLY: ClassVar[frozenset[str]] = frozenset({"rem", "and", "or", "xor", "shl", "shr"})
    # C scalar spellings a built-in operation reads as float, int or uint
    # (an integer narrower than int promotes to int, as in C).
    _CPU_FLOATING: ClassVar[frozenset[str]] = frozenset({"double", "long double"})
    _CPU_SIGNED: ClassVar[frozenset[str]] = frozenset(
        {
            "int",
            "signed",
            "signed int",
            "int32_t",
            "short",
            "short int",
            "signed short",
            "signed short int",
            "unsigned short",
            "unsigned short int",
            "char",
            "signed char",
            "unsigned char",
            "byte",
            "int8_t",
            "int16_t",
            "uint8_t",
            "uint16_t",
        }
    )
    _CPU_UNSIGNED: ClassVar[frozenset[str]] = frozenset({"uint", "unsigned", "unsigned int", "uint32_t"})

    _shared: ClassVar[GpuCatalog | None] = None

    def __init__(self) -> None:
        self._scalars = {row.ir: row for row in GPU_SCALAR_ROWS}
        self._scalar_names = {name: row for row in GPU_SCALAR_ROWS for name in row.names}
        self._value_rows = {row.name: row for row in GPU_VALUE_TYPE_ROWS}
        self._value_types: dict[str, GpuType] = {
            name: GpuType("scalar", row.ir) for name, row in self._scalar_names.items()
        }
        for row in GPU_VALUE_TYPE_ROWS:
            kind = "matrix" if row.columns else "vector"
            self._value_types[row.name] = GpuType(kind, row.scalar, row.rows, row.columns)
        self._value_names = {value: name for name, value in reversed(list(self._value_types.items()))}
        self._contexts = {row.name: row for row in GPU_CONTEXT_ROWS}
        self._resources = {row.name: row for row in GPU_RESOURCE_ROWS}
        self._call_types = {row.name: row for row in GPU_CALL_TYPE_ROWS}
        self._formats = {row.name: row for row in GPU_FORMAT_ROWS}
        self._functions = {row.name: row for row in GPU_FUNCTION_ROWS}
        self._features = dict(GPU_FEATURE_ROWS)
        self._limits = dict(GPU_LIMITS)
        self._typed_calls = dict(GPU_TYPED_CALL_NAMES)
        self._targets = {row.name: row for row in GPU_TARGET_ROWS}
        self._platforms = {row.platform: row for row in GPU_PLATFORM_BACKEND_ROWS}
        self._reserved = frozenset(GPU_RESERVED_WORDS)
        hosted = {"bool", "int", "uint", "float", "byte", "unsigned char", "unsigned int", "int64_t", "uint64_t"}
        self._builtin_type_names = frozenset(
            (set(self._value_types) - hosted)
            | set(self._contexts)
            | set(self._resources)
            | set(self._call_types)
            | set(self._formats)
        )

    @classmethod
    def shared(cls) -> GpuCatalog:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    # ---- types ---------------------------------------------------------

    def value_type(self, name: str) -> GpuType | None:
        """The GPU scalar, vector or matrix type a btrc type name spells."""
        return self._value_types.get(name)

    def is_vector_or_matrix_name(self, name: str) -> bool:
        return name in self._value_rows

    def is_builtin_type_name(self, name: str) -> bool:
        """A name section 2 puts always in scope, which no declaration may take (D35)."""
        return name in self._builtin_type_names

    def builtin_type_names(self) -> frozenset[str]:
        return self._builtin_type_names

    def type_name(self, gpu_type: GpuType) -> str:
        """A type as source code writes it, for diagnostics."""
        if gpu_type.kind == "void":
            return "void"
        if gpu_type.kind == "array":
            return f"{self.type_name(gpu_type.element)}[{gpu_type.length}]"
        if gpu_type.kind == "struct":
            return gpu_type.struct_name
        if gpu_type.kind == "atomic":
            return f"Atomic<{self.type_name(GpuType('scalar', gpu_type.scalar))}>"
        return self._value_names[gpu_type]

    def c_type(self, gpu_type: GpuType) -> str:
        """The C twin of a scalar, vector or matrix type."""
        if gpu_type.kind == "scalar":
            return self._scalars[gpu_type.scalar].c
        return self._value_rows[self._value_names[gpu_type]].c

    def layout(self, gpu_type: GpuType) -> tuple[int, int]:
        """(size, align) of a scalar, vector, matrix or atomic by section 2.3."""
        if gpu_type.kind in ("scalar", "atomic"):
            row = self._scalars[gpu_type.scalar]
            return row.size, row.align
        row = self._value_rows[self._value_names[gpu_type]]
        return row.size, row.align

    def scalar_row(self, scalar: str) -> GeneratedGpuScalarRow:
        return self._scalars[scalar]

    def features(self, gpu_type: GpuType, *, stored: bool) -> int:
        """The BtrcGpuFeature mask a value of the type needs, or a stored one."""
        if gpu_type.kind == "array":
            return self.features(gpu_type.element, stored=stored)
        if gpu_type.kind in ("void", "struct"):
            return 0
        row = self._scalars[gpu_type.scalar]
        return row.storage_features if stored else row.features

    def feature_bit(self, name: str) -> int:
        return 1 << self._features[name]

    def feature_names(self, mask: int) -> tuple[str, ...]:
        return tuple(name for name, bit in GPU_FEATURE_ROWS if mask & (1 << bit))

    def limit(self, name: str) -> int:
        return self._limits[name]

    def context(self, name: str) -> GeneratedGpuContextRow | None:
        return self._contexts.get(name)

    def resource(self, name: str) -> GeneratedGpuResourceRow | None:
        return self._resources.get(name)

    def call_type(self, name: str) -> GeneratedGpuCallTypeRow | None:
        return self._call_types.get(name)

    def shader_type_for_stage(self, stage: str) -> str:
        return next(row.name for row in GPU_CALL_TYPE_ROWS if row.stage == stage)

    def format(self, name: str) -> GeneratedGpuFormatRow | None:
        return self._formats.get(name)

    def typed_call_name(self, role: str) -> str:
        """``render_pipeline``, ``erased_buffer`` or ``erased_buffer_handle``."""
        return self._typed_calls[role]

    # ---- members -------------------------------------------------------

    def swizzle(self, gpu_type: GpuType, name: str) -> tuple[str, GpuType] | None:
        """A component or swizzle of a vector: its ``xyzw`` letters and type.

        One letter is a component (assignable); two to four letters, all from
        ``xyzw`` or all from ``rgba``, are a read-only swizzle.
        """
        if gpu_type.kind != "vector" or not 1 <= len(name) <= 4:
            return None
        for letters in self._SWIZZLE_SETS:
            if all(letter in letters[: gpu_type.rows] for letter in name):
                canonical = "".join("xyzw"[letters.index(letter)] for letter in name)
                if len(name) == 1:
                    return canonical, gpu_type.component
                return canonical, GpuType("vector", gpu_type.scalar, len(name))
        return None

    # ---- built-in functions -------------------------------------------

    def function(self, name: str) -> GeneratedGpuFunctionRow | None:
        return self._functions.get(name)

    def resolve(self, name: str, arguments: list[GpuType]) -> GpuFunctionMatch | None:
        """The first signature row of ``name`` the argument types match.

        Every occurrence of a class in a row binds one type. Scalar arguments
        of one class unify by C's usual arithmetic conversions; vector and
        matrix arguments must be identical. A scalar argument converts to a
        concrete scalar parameter as in a C call.
        """
        row = self._functions.get(name)
        if row is None:
            return None
        for index, signature in enumerate(row.signatures):
            if len(signature.params) != len(arguments):
                continue
            bound = self._bind(signature.params, arguments)
            if bound is None:
                continue
            params = tuple(self._instantiate(param, bound) for param in signature.params)
            if any(param is None for param in params):
                continue
            if (row.op == "bitcast" or row.name in ("pack4x8unorm", "unpack4x8unorm")) and params != tuple(arguments):
                continue
            returns = self._instantiate(signature.returns, bound)
            if returns is None:
                continue
            return GpuFunctionMatch(row, index, params, returns)
        return None

    def _bind(self, params: tuple[str, ...], arguments: list[GpuType]) -> dict[str, GpuType] | None:
        bound: dict[str, GpuType] = {}
        for type_class in dict.fromkeys(param for param in params if param in ("F", "I", "N", "G", "M")):
            members = [argument for param, argument in zip(params, arguments, strict=True) if param == type_class]
            unified = self._unify(type_class, members)
            if unified is None:
                return None
            bound[type_class] = unified
        for param, argument in zip(params, arguments, strict=True):
            if param in bound:
                continue
            expected = self._value_types[param]
            if argument != expected and not (expected.is_numeric_scalar and self._is_arithmetic(argument)):
                return None
        return bound

    def _unify(self, type_class: str, members: list[GpuType]) -> GpuType | None:
        if type_class == "M":
            first = members[0]
            return first if first.is_matrix and all(member == first for member in members) else None
        scalars = self._CLASS_SCALARS[type_class]
        if all(self._is_arithmetic(member) for member in members):
            best = max(members, key=lambda member: self._SCALAR_RANK[member.scalar])
            if best.scalar in scalars:
                return best
            # C converts an integer argument to a floating parameter.
            return GpuType.FLOAT if "f32" in scalars and len(scalars) == 1 else None
        first = members[0]
        if first.is_vector and first.scalar in scalars and all(member == first for member in members):
            return first
        return None

    def _is_arithmetic(self, gpu_type: GpuType) -> bool:
        return gpu_type.kind == "scalar" and gpu_type.scalar in self._SCALAR_RANK

    def _instantiate(self, name: str, bound: dict[str, GpuType]) -> GpuType | None:
        if name in bound:
            return bound[name]
        if name == "void":
            return GpuType.VOID
        return self._value_types.get(name)

    @staticmethod
    def operand_class(gpu_type: GpuType) -> str:
        """The spelling-table key of an operand type (``f``, ``fv``, ``i``, ...)."""
        if gpu_type.kind == "matrix":
            return "m"
        letter = {"f32": "f", "i32": "i", "u32": "u"}.get(gpu_type.scalar, "f")
        return letter + "v" if gpu_type.kind == "vector" else letter

    def spelling(self, row: GeneratedGpuFunctionRow, backend: str, operand: GpuType | None) -> str:
        """A function's spelling for one backend and the class of its operand."""
        table = dict(getattr(row, backend))
        if operand is not None:
            key = self.operand_class(operand)
            if key in table:
                return table[key]
        return table["default"]

    # ---- names ---------------------------------------------------------

    def is_reserved(self, name: str) -> bool:
        return name in self._reserved

    def safe_name(self, name: str) -> str:
        """A source name as the module spells it: legal and unreserved in WGSL, MSL and C."""
        safe = name.lstrip("_") if name.startswith("__") else name
        if not safe:
            safe = "value"
        while safe in self._reserved:
            safe += "_"
        return safe

    # ---- targets -------------------------------------------------------

    def target(self, name: str) -> GeneratedGpuTargetRow | None:
        return self._targets.get(name)

    def target_names(self) -> tuple[str, ...]:
        """Every payload target, in the order an entry's payloads are embedded."""
        return tuple(row.name for row in GPU_TARGET_ROWS)

    def platform_backend(self, platform: str) -> GeneratedGpuPlatformBackendRow | None:
        return self._platforms.get(platform)

    def signed_wraps_natively(self, backend: str, op: str) -> bool:
        """Whether a backend's signed ``add``, ``sub``, ``mul`` or ``neg`` wraps as section 2.9 requires.

        False means the emitter computes on the unsigned type of the same
        width and converts back.
        """
        return op not in GPU_SIGNED_WRAPPING_OPS or dict(GPU_SIGNED_WRAPPING)[backend] == "native"

    def bfloat16_steps(self, *, to_float: bool) -> tuple[str, ...]:
        return GPU_BFLOAT16_TO_FLOAT if to_float else GPU_BFLOAT16_FROM_FLOAT

    # ---- CPU values (sections 2.3 and 2.4 compiled to C) -----------------

    def is_cpu_value_name(self, name: str) -> bool:
        """A built-in vector, matrix or 16-bit storage type: a C struct of the runtime."""
        return name in self._value_rows or name in self.STORAGE_NAMES

    def cpu_c_type(self, name: str) -> str:
        """The C twin of a built-in value type name (``btrc_Float3``)."""
        return self.c_type(self._value_types[name])

    def cpu_helper(self, operation: str, gpu_type: GpuType) -> str:
        """The runtime helper ``__btrc_gpu_<operation>_<type>``."""
        return f"__btrc_gpu_{operation}_{self.cpu_type_name(gpu_type)}"

    def cpu_type_name(self, gpu_type: GpuType) -> str:
        """A type as a helper name spells it: ``float``, ``int``, ``uint`` or the value type's name."""
        if gpu_type.kind == "scalar":
            return {"f32": "float", "i32": "int", "u32": "uint", "f16": "Float16", "bf16": "BFloat16"}.get(
                gpu_type.scalar, self.type_name(gpu_type)
            )
        return self.type_name(gpu_type)

    def cpu_operand(
        self, base: str, *, converting: bool, float_literal: bool = False, call_name: str = ""
    ) -> GpuType | None:
        """The GPU type a plain CPU value of C type ``base`` takes part in a built-in operation as.

        Float16 and BFloat16 read as float. An integer narrower than ``int``
        promotes to ``int``. ``converting`` admits every floating type as
        float, as a C call converts it (constructors and built-in functions);
        otherwise only ``float`` and an unsuffixed floating literal do
        (operators, whose scalar must have the component type).
        """
        row = self._functions.get(call_name) if call_name else None
        if row is not None and row.op == "bitcast" and base != "float" and base not in self._CPU_UNSIGNED:
            return None
        value = self._value_types.get(base)
        if value is not None and base in self._value_rows:
            return value
        if base in self.STORAGE_NAMES or base == "float" or float_literal:
            return GpuType.FLOAT
        if converting and base in self._CPU_FLOATING:
            return GpuType.FLOAT
        if base in self._CPU_SIGNED:
            return GpuType.INT
        if base in self._CPU_UNSIGNED:
            return GpuType.UINT
        return None

    def cpu_binary(self, op: str, left: GpuType, right: GpuType) -> GpuCpuOperation | None:
        """An operator of the 2.3 table applied to a vector or a matrix, or None when it does not apply."""
        mnemonic = self._CPU_BINARY.get(op)
        if mnemonic is None:
            return None
        if left.is_matrix or right.is_matrix:
            return self._cpu_matrix_binary(mnemonic, left, right)
        vector = left if left.is_vector else right
        if not vector.is_vector:
            return None
        arguments = []
        for operand in (left, right):
            if operand.is_scalar:
                if operand != vector.component:
                    return None
                arguments.append(GpuCpuArgument(operand, self.cpu_helper("splat", vector)))
            elif operand != vector:
                return None
            else:
                arguments.append(GpuCpuArgument(vector))
        if mnemonic in ("eq", "ne"):
            return GpuCpuOperation(
                self.cpu_helper("eq", vector), tuple(arguments), GpuType.BOOL, negate=mnemonic == "ne"
            )
        if mnemonic in self._CPU_ORDERED or (mnemonic in self._CPU_INTEGER_ONLY and not vector.is_integer):
            return None
        return GpuCpuOperation(self.cpu_helper(mnemonic, vector), tuple(arguments), vector)

    def _cpu_matrix_binary(self, mnemonic: str, left: GpuType, right: GpuType) -> GpuCpuOperation | None:
        both = left.is_matrix and right.is_matrix
        if mnemonic in ("add", "sub") and both and left == right:
            return GpuCpuOperation(self.cpu_helper(mnemonic, left), (GpuCpuArgument(left), GpuCpuArgument(right)), left)
        if mnemonic != "mul":
            return None
        if both and left == right:
            return GpuCpuOperation(self.cpu_helper("mul", left), (GpuCpuArgument(left), GpuCpuArgument(right)), left)
        if left.is_matrix and right == left.column:
            return GpuCpuOperation(
                self.cpu_helper("mulvec", left), (GpuCpuArgument(left), GpuCpuArgument(right)), right
            )
        if right.is_matrix and left == right.column:
            return GpuCpuOperation(
                self.cpu_helper("vecmul", right), (GpuCpuArgument(left), GpuCpuArgument(right)), left
            )
        if left.is_matrix and right == GpuType.FLOAT:
            return GpuCpuOperation(self.cpu_helper("scale", left), (GpuCpuArgument(left), GpuCpuArgument(right)), left)
        if right.is_matrix and left == GpuType.FLOAT:
            return GpuCpuOperation(
                self.cpu_helper("scale", right), (GpuCpuArgument(left), GpuCpuArgument(right)), right, swap=True
            )
        return None

    def cpu_unary(self, op: str, operand: GpuType) -> GpuCpuOperation | None:
        """Unary ``-`` on a vector and ``~`` on an integer vector."""
        if not operand.is_vector:
            return None
        if op == "-":
            return GpuCpuOperation(self.cpu_helper("neg", operand), (GpuCpuArgument(operand),), operand)
        if op == "~" and operand.is_integer:
            return GpuCpuOperation(self.cpu_helper("not", operand), (GpuCpuArgument(operand),), operand)
        return None

    def cpu_construct(self, name: str, arguments: list[GpuType]) -> GpuCpuOperation | None:
        """A constructor of section 2.3; the forms are those GpuBodyTyper.construct accepts."""
        if name in self.STORAGE_NAMES:
            target = self._value_types[name]
            if len(arguments) != 1 or not arguments[0].is_numeric_scalar:
                return None
            return GpuCpuOperation(self.cpu_helper("from_float", target), (GpuCpuArgument(GpuType.FLOAT),), target)
        target = self._value_types.get(name) if name in self._value_rows else None
        if target is None:
            return None
        if target.is_vector:
            return self._cpu_vector_construct(target, arguments)
        column = target.column
        if len(arguments) == 1 and arguments[0].is_numeric_scalar:
            return GpuCpuOperation(self.cpu_helper("splat", target), (GpuCpuArgument(GpuType.FLOAT),), target)
        if len(arguments) == 1 and arguments[0].is_matrix and arguments[0].columns > target.columns:
            return GpuCpuOperation(self.cpu_helper("resize", target), (GpuCpuArgument(arguments[0]),), target)
        if len(arguments) == target.columns and all(argument == column for argument in arguments):
            return GpuCpuOperation(
                self.cpu_helper("make", target), tuple(GpuCpuArgument(column) for _ in arguments), target
            )
        return None

    def _cpu_vector_construct(self, target: GpuType, arguments: list[GpuType]) -> GpuCpuOperation | None:
        component = target.component
        if len(arguments) == 1 and arguments[0].is_numeric_scalar:
            return GpuCpuOperation(self.cpu_helper("splat", target), (GpuCpuArgument(component),), target)
        if len(arguments) == 1 and arguments[0].is_vector and arguments[0].rows == target.rows:
            if arguments[0] == target:
                return GpuCpuOperation("", (GpuCpuArgument(target),), target)
            source = self.cpu_type_name(arguments[0])
            return GpuCpuOperation(
                f"__btrc_gpu_convert_{self.cpu_type_name(target)}_{source}",
                (GpuCpuArgument(arguments[0]),),
                target,
            )
        if len(arguments) == target.rows and all(argument.is_numeric_scalar for argument in arguments):
            return GpuCpuOperation(
                self.cpu_helper("make", target), tuple(GpuCpuArgument(component) for _ in arguments), target
            )
        pieces = [argument.rows if argument.is_vector else 1 for argument in arguments]
        concatenation = (
            len(arguments) > 1
            and arguments[0].is_vector
            and arguments[0].scalar == target.scalar
            and sum(pieces) == target.rows
            and pieces in ([2, 1], [3, 1], [2, 2], [2, 1, 1])
            and all(
                argument.is_numeric_scalar or (argument.is_vector and argument.scalar == target.scalar)
                for argument in arguments
            )
        )
        if not concatenation:
            return None
        return GpuCpuOperation(
            self.cpu_helper("concat" + "".join(str(piece) for piece in pieces), target),
            tuple(GpuCpuArgument(argument if argument.is_vector else component) for argument in arguments),
            target,
        )

    def cpu_builtin(self, name: str, arguments: list[GpuType]) -> GpuCpuOperation | None:
        """A built-in function of section 2.4 called from CPU code, or None when no row matches.

        The helper is named for the type the row's first class binds (or its
        first parameter's type); a scalar blend factor of ``mix`` is splatted.
        """
        match = self.resolve(name, arguments)
        if match is None or match.row.op not in ("builtin", "bitcast"):
            return None
        signature = match.row.signatures[match.signature]
        named = next(
            (bound for param, bound in zip(signature.params, match.params, strict=True) if param in self._CLASSES),
            match.params[0] if match.params else match.returns,
        )
        converted = []
        for index, parameter in enumerate(match.params):
            splat = ""
            if named.is_vector and parameter == named.component and signature.params[index] == "float":
                splat = self.cpu_helper("splat", named)
            converted.append(GpuCpuArgument(parameter, splat))
        return GpuCpuOperation(self.cpu_helper(name, named), tuple(converted), match.returns)

    def is_gpu_only_function(self, name: str) -> bool:
        """``workgroupBarrier`` and ``discardPixel``: statements of a GPU stage with no CPU meaning."""
        row = self._functions.get(name)
        return row is not None and row.op in ("barrier", "discard")

    def cpu_storage_helper(self, name: str, *, to_float: bool) -> str:
        """The conversion of a Float16 or BFloat16 value to or from float."""
        return self.cpu_helper("to_float" if to_float else "from_float", self._value_types[name])

    def cpu_component_helper(self, gpu_type: GpuType, *, storage: bool) -> str:
        """The helper reading component (or matrix column) ``i``: by value, or as storage to write."""
        return self.cpu_helper("at" if storage else "get", gpu_type)

    def cpu_swizzle_helper(self, gpu_type: GpuType, width: int) -> str:
        return self.cpu_helper(f"swizzle{width}", gpu_type)
