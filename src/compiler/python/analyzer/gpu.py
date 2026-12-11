"""Stage 3 GPU analysis: entry points, the GPU call graph, struct layout and typed bodies.

``GpuAnalyzer`` runs after ordinary analysis. It classifies every ``@gpu``
entry point's parameters, types the body of each entry and of every function
its call graph reaches under the GPU rules of docs/design/gpu-native.md
(section 2.9), and reports the diagnostics of section 2.12. Its result, a
``GpuProgram``, holds one typed tree per GPU function, so Stage 4 lowers
without consulting the source AST or checking anything again.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, ClassVar, Protocol

from src.compiler.python.gpu.catalog import GpuCatalog, GpuCpuOperation, GpuType
from src.compiler.python.syntax.ast.generated import (
    AnonymousMember,
    AssignExpr,
    BinaryExpr,
    Block,
    BoolLiteral,
    BraceInitializer,
    BreakStmt,
    CallExpr,
    CastExpr,
    CForStmt,
    CharLiteral,
    ClassDecl,
    CommaExpr,
    CompoundLiteral,
    ContinueStmt,
    DeleteStmt,
    DoWhileStmt,
    ElseBlock,
    ElseIf,
    ExprStmt,
    FieldAccessExpr,
    FieldDesignator,
    FloatLiteral,
    ForInitExpr,
    ForInitVar,
    ForInStmt,
    FStringLiteral,
    FunctionDecl,
    GotoStmt,
    Identifier,
    IfStmt,
    IndexDesignator,
    IndexExpr,
    IntLiteral,
    KeepStmt,
    LabelStmt,
    LambdaExpr,
    ListLiteral,
    MapLiteral,
    MethodDecl,
    NewExpr,
    NullLiteral,
    ParallelForStmt,
    ReleaseStmt,
    ReturnStmt,
    SelfExpr,
    SizeofExpr,
    SizeofType,
    SpawnExpr,
    StringConcat,
    StringLiteral,
    StructDecl,
    SuperExpr,
    SwitchStmt,
    TernaryExpr,
    ThrowStmt,
    TryCatchStmt,
    TupleLiteral,
    TypeExpr,
    UnaryExpr,
    VarDeclStmt,
    WhileStmt,
)

from .dsp import DSP_CMATH_TO_GPU, DSP_MATH_GPU
from .value_generics import ValueGenericEvaluator

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalysisSession, DeclarationIndex


class GpuTypeQueries(Protocol):
    """Narrow type-system surface consumed by GPU value semantics and typed calls."""

    def canonical_type(self, type_expr: TypeExpr) -> TypeExpr: ...

    def format_type(self, type_expr: TypeExpr) -> str: ...

    def format_source_type(self, type_expr: TypeExpr) -> str: ...

    def types_compatible(self, expected: TypeExpr, actual: TypeExpr) -> bool: ...


@dataclass
class GpuNode:
    """One node of a GPU function's typed tree.

    ``op`` names the node; which of ``children``, ``index``, ``text``,
    ``flag`` and ``extra`` it uses is stated beside each constructor call in
    ``GpuBodyTyper``. Every conversion is explicit: the children of an
    operator already have the operand types Stage 4 needs.
    """

    op: str
    type: GpuType = GpuType.VOID
    children: list[GpuNode] = field(default_factory=list)
    index: int = -1
    text: str = ""
    line: int = 0
    flag: bool = False
    extra: int = -1


@dataclass
class GpuFieldLayout:
    """One struct field with its place in the canonical layout."""

    name: str
    source_name: str
    type: GpuType
    offset: int = 0
    size: int = 0
    align: int = 0
    is_position: bool = False
    is_flat: bool = False


@dataclass
class GpuStructInfo:
    """A GPU-legal struct and its layout: that of its C11 twin (section 2.6)."""

    name: str
    c_name: str
    fields: list[GpuFieldLayout] = field(default_factory=list)
    size: int = 0
    align: int = 1
    # A uniform block the compiler made; it has no source declaration.
    compiler_made: bool = False

    def field_index(self, name: str) -> int:
        for index, candidate in enumerate(self.fields):
            if candidate.source_name == name:
                return index
        return -1


@dataclass
class GpuParameter:
    """One entry-point parameter after classification (section 2.8).

    ``role`` is "context", "input" (a ``@vertex_input`` struct or a pixel
    stage's interface struct), "uniform", "specialization", "resource" or "shared".
    """

    name: str
    safe_name: str
    role: str
    line: int = 0
    col: int = 0
    type: GpuType = GpuType.VOID
    type_text: str = ""
    # The declared type of a uniform, before a bool is widened to uint.
    resource: str = ""
    kind: str = ""
    access: str = ""
    dimension: int = 0
    sample: str = ""
    format: int = 0
    length: int = 0
    per_instance: bool = False
    uv_shorthand: bool = False
    # Assigned when the entry's body has been typed.
    slot: int = -1
    uniform_field: int = -1
    length_field: int = -1
    input_index: int = -1
    shared_index: int = -1
    specialization_index: int = -1
    # Body facts.
    length_read: bool = False
    guarded: bool = False
    element_indexed_reads: int = 0
    other_reads: int = 0

    @property
    def element_indexed(self) -> bool:
        return self.kind == "buffer" and self.element_indexed_reads > 0 and self.other_reads == 0

    @property
    def needs_length(self) -> bool:
        return self.kind == "buffer" and (self.length_read or self.guarded)

    @property
    def binds(self) -> bool:
        """Whether a typed GPU call passes an argument for it (section 2.10)."""
        return self.role in ("uniform", "resource", "specialization")


@dataclass
class GpuFunctionInfo:
    """One function of the GPU call graph with its typed body."""

    key: str
    name: str
    source_name: str
    declaration: object
    params: list[tuple[str, GpuType]] = field(default_factory=list)
    # Parameters the body assigns: Stage 4 copies each into a local.
    written_params: set[int] = field(default_factory=set)
    return_type: GpuType = GpuType.VOID
    locals: list[tuple[str, GpuType]] = field(default_factory=list)
    body: GpuNode | None = None
    # Keys of the helpers the body calls, in first-call order.
    callees: list[str] = field(default_factory=list)
    uses_discard: bool = False
    features: int = 0
    structs: list[str] = field(default_factory=list)
    valid: bool = True


@dataclass
class GpuEntryInfo:
    """One ``@gpu`` entry point."""

    name: str
    key: str
    stage: str
    declaration: object
    c_function: str
    c_name: str
    symbol: str
    context: str = ""
    shape: str = ""
    workgroup: tuple[int, int, int] = (1, 1, 1)
    params: list[GpuParameter] = field(default_factory=list)
    # The struct a vertex stage returns and a pixel stage takes.
    interface_struct: str = ""
    # A pixel stage's return type: Float4 or a struct of color targets.
    output_type: GpuType = GpuType.VOID
    uniform_struct: GpuStructInfo | None = None
    slots: int = 0
    function: GpuFunctionInfo | None = None
    # Keys of every helper the entry reaches, callees first.
    helpers: list[str] = field(default_factory=list)
    required_features: int = 0
    valid: bool = True
    # The file that declares the entry (its class's file for a method), which
    # decides the module unit that defines its descriptor.
    source_file: str | None = None

    def bindings(self) -> list[GpuParameter]:
        """The uniform and resource parameters a typed call binds, in order."""
        return [parameter for parameter in self.params if parameter.binds]


@dataclass
class GpuProgram:
    """Everything Stage 4 needs to build one ``IRGpuModule``."""

    entries: list[GpuEntryInfo] = field(default_factory=list)
    functions: dict[str, GpuFunctionInfo] = field(default_factory=dict)
    structs: dict[str, GpuStructInfo] = field(default_factory=dict)
    # The plan of each valid typed GPU call, by id() of its CallExpr.
    typed_calls: dict[int, GpuTypedCallPlan] = field(default_factory=dict)

    def entry(self, key: str) -> GpuEntryInfo | None:
        return next((entry for entry in self.entries if entry.key == key), None)


class GpuStructLayout:
    """The one layout rule: fields in declaration order, each at the next
    multiple of its alignment; the struct is as aligned as its widest field
    and its size is rounded up to that alignment."""

    def __init__(self, catalog: GpuCatalog, structs: dict[str, GpuStructInfo]) -> None:
        self._catalog = catalog
        self._structs = structs

    def size_align(self, gpu_type: GpuType) -> tuple[int, int]:
        if gpu_type.kind == "array":
            size, align = self.size_align(gpu_type.element)
            return size * gpu_type.length, align
        if gpu_type.kind == "struct":
            # Keyed by C name; a GPU type names the struct by its module name.
            info = next(info for info in self._structs.values() if info.name == gpu_type.struct_name)
            return info.size, info.align
        return self._catalog.layout(gpu_type)

    def place(self, info: GpuStructInfo, *, round_to: int = 1) -> None:
        """Assign every field's offset, then the struct's size and alignment."""
        offset = 0
        widest = 1
        for member in info.fields:
            member.size, member.align = self.size_align(member.type)
            offset = self.round_up(offset, member.align)
            member.offset = offset
            offset += member.size
            widest = max(widest, member.align)
        info.align = widest
        info.size = self.round_up(self.round_up(offset, widest), round_to)

    @staticmethod
    def round_up(value: int, multiple: int) -> int:
        return (value + multiple - 1) // multiple * multiple


class GpuLiterals:
    """Canonical literal spellings of the GPU IR (section 3.2)."""

    @staticmethod
    def float_text(value: float) -> str:
        """A value rounded to binary32, as a C99 hexadecimal float."""
        try:
            (bits,) = struct.unpack("<I", struct.pack("<f", value))
        except OverflowError:
            return "-inf" if value < 0 else "inf"
        sign = "-" if bits >> 31 else ""
        exponent = (bits >> 23) & 0xFF
        mantissa = bits & 0x7FFFFF
        if exponent == 0xFF:
            return "nan" if mantissa else sign + "inf"
        if exponent == 0 and mantissa == 0:
            return sign + "0x0p+0"
        if exponent == 0:
            # Subnormal: shift the leading one up to the implicit position.
            power = -126
            while mantissa & 0x800000 == 0:
                mantissa <<= 1
                power -= 1
            mantissa &= 0x7FFFFF
        else:
            power = exponent - 127
        digits = f"{mantissa << 1:06x}".rstrip("0")
        point = "." + digits if digits else ""
        return f"{sign}0x1{point}p{'+' if power >= 0 else '-'}{abs(power)}"

    @staticmethod
    def integer_text(value: int, scalar: str) -> str:
        """An integer wrapped to its type's width: decimal, with ``u`` when unsigned."""
        bits = 64 if scalar in ("i64", "u64") else 8 if scalar == "u8" else 32
        value &= (1 << bits) - 1
        if scalar in ("u8", "u32", "u64"):
            return f"{value}u"
        if value >= 1 << (bits - 1):
            value -= 1 << bits
        return str(value)

    @staticmethod
    def integer_value(text: str) -> int:
        return int(text.rstrip("u"))


class GpuValueSemantics:
    """The built-in value types and functions as ordinary CPU features (sections 2.3 and 2.4).

    Ordinary analysis asks this owner what a member, an index, an operator, a
    constructor or a built-in call means when a vector, a matrix or a 16-bit
    storage type takes part. A ``GpuCpuOperation`` is the whole meaning of an
    operation; Stage 4 recomputes it from the same operand types through the
    same catalog, so both stages agree by construction.
    """

    FLOAT: ClassVar[TypeExpr] = TypeExpr(base="float")

    def __init__(self, types: GpuTypeQueries | None) -> None:
        self.types = types
        self.catalog = GpuCatalog.shared()

    # ---- types ---------------------------------------------------------

    def plain(self, type_expr) -> TypeExpr | None:
        """The canonical type when it is one plain value (no pointer, array, nullable or generic shape)."""
        canonical = self.types.canonical_type(type_expr) if type_expr is not None else None
        if (
            canonical is None
            or canonical.pointer_depth
            or canonical.is_array
            or canonical.is_nullable
            or canonical.generic_args
        ):
            return None
        return canonical

    def value_type(self, type_expr) -> GpuType | None:
        """The built-in vector or matrix type a CPU type is, or None."""
        plain = self.plain(type_expr)
        if plain is None or not self.catalog.is_vector_or_matrix_name(plain.base):
            return None
        return self.catalog.value_type(plain.base)

    def is_storage(self, type_expr) -> bool:
        """Float16 or BFloat16: read as float, stored from float."""
        plain = self.plain(type_expr)
        return plain is not None and plain.base in GpuCatalog.STORAGE_NAMES

    def read_type(self, type_expr):
        """The type a value has where an expression reads it: float for a 16-bit storage type."""
        return self.FLOAT if self.is_storage(type_expr) else type_expr

    def operand(self, type_expr, node, *, converting: bool, call_name: str = "") -> GpuType | None:
        """The GPU type one CPU operand takes part in a built-in operation as."""
        plain = self.plain(type_expr)
        if plain is None:
            return None
        return self.catalog.cpu_operand(
            plain.base, converting=converting, float_literal=self.is_float_literal(node), call_name=call_name
        )

    @staticmethod
    def is_float_literal(node) -> bool:
        """An unsuffixed floating constant, possibly signed: C would convert it exactly as a float initializer."""
        while isinstance(node, UnaryExpr) and node.op in ("-", "+"):
            node = node.operand
        return isinstance(node, FloatLiteral)

    def type_expr(self, gpu_type: GpuType) -> TypeExpr:
        """A GPU value type as the CPU names it."""
        return TypeExpr(base=self.catalog.cpu_type_name(gpu_type))

    # ---- members and indexing ------------------------------------------

    def member(self, receiver_type, field: str) -> tuple[str, TypeExpr] | None:
        """A component or swizzle of a vector: its ``xyzw`` letters and its type."""
        vector = self.value_type(receiver_type)
        if vector is None or not vector.is_vector:
            return None
        found = self.catalog.swizzle(vector, field)
        if found is None:
            return None
        return found[0], self.type_expr(found[1])

    def is_swizzle(self, receiver_type, field: str) -> bool:
        """A member of two to four letters: a value, never storage."""
        found = self.member(receiver_type, field)
        return found is not None and len(found[0]) > 1

    def index_type(self, receiver_type) -> TypeExpr | None:
        """``v[i]`` is a component; ``m[c]`` a column."""
        value = self.value_type(receiver_type)
        if value is None:
            return None
        return self.type_expr(value.component if value.is_vector else value.column)

    # ---- operations ----------------------------------------------------

    def involves_value(self, *type_exprs) -> bool:
        return any(self.value_type(type_expr) is not None for type_expr in type_exprs)

    def binary(self, op: str, left_type, right_type, left_node, right_node) -> GpuCpuOperation | None:
        left = self.operand(left_type, left_node, converting=False)
        right = self.operand(right_type, right_node, converting=False)
        if left is None or right is None:
            return None
        return self.catalog.cpu_binary(op, left, right)

    def unary(self, op: str, operand_type) -> GpuCpuOperation | None:
        operand = self.value_type(operand_type)
        return None if operand is None else self.catalog.cpu_unary(op, operand)

    def arguments(self, argument_types, argument_nodes, call_name: str = "") -> list[GpuType] | None:
        operands = [
            self.operand(type_expr, node, converting=True, call_name=call_name)
            for type_expr, node in zip(argument_types, argument_nodes, strict=True)
        ]
        return None if any(operand is None for operand in operands) else operands

    def construct(self, name: str, argument_types, argument_nodes) -> GpuCpuOperation | None:
        operands = self.arguments(argument_types, argument_nodes)
        return None if operands is None else self.catalog.cpu_construct(name, operands)

    def builtin(self, name: str, argument_types, argument_nodes) -> GpuCpuOperation | None:
        operands = self.arguments(argument_types, argument_nodes, name)
        return None if operands is None else self.catalog.cpu_builtin(name, operands)

    def may_be_value_call(self, name: str, *, declared: bool) -> bool:
        """Whether a bare call to ``name`` can be a constructor or a built-in at all, before typing its arguments."""
        return self.catalog.is_cpu_value_name(name) or (not declared and self.catalog.function(name) is not None)

    def call_form(self, name: str, argument_types, *, declared: bool, hosted: bool) -> str:
        """What a bare call to ``name`` is on the CPU (section 2.4, "Resolution").

        "construct" for a built-in value type; "builtin" for a built-in
        function no visible declaration takes; "gpu-only" for
        workgroupBarrier and discardPixel; "" otherwise. A visible source
        declaration always wins. A hosted C declaration wins unless an
        argument is a vector or a matrix, which no C function accepts.
        """
        if self.catalog.is_cpu_value_name(name):
            return "construct"
        if declared or self.catalog.function(name) is None:
            return ""
        if hosted and not self.involves_value(*argument_types):
            return ""
        return "gpu-only" if self.catalog.is_gpu_only_function(name) else "builtin"

    def type_list(self, argument_types) -> str:
        """The argument types of a call as diagnostics list them: ``'T1', 'T2'`` ("unknown" when none is inferred)."""
        return ", ".join(
            f"'{self.types.format_type(type_expr) if type_expr is not None else 'unknown'}'"
            for type_expr in argument_types
        )


class GpuAnalyzer:
    """Find the entry points, walk their call graphs and type every body."""

    BINARY_OPS: ClassVar[dict[str, str]] = {
        "+": "add",
        "-": "sub",
        "*": "mul",
        "/": "div",
        "%": "rem",
        "&": "bitand",
        "|": "bitor",
        "^": "bitxor",
        "<<": "shl",
        ">>": "shr",
        "==": "eq",
        "!=": "ne",
        "<": "lt",
        "<=": "le",
        ">": "gt",
        ">=": "ge",
        "&&": "and",
        "||": "or",
    }
    COMPARISONS: ClassVar[frozenset[str]] = frozenset({"eq", "ne", "lt", "le", "gt", "ge"})
    INTEGER_ONLY: ClassVar[frozenset[str]] = frozenset({"rem", "bitand", "bitor", "bitxor", "shl", "shr"})
    ATOMIC_METHODS: ClassVar[dict[str, str]] = {
        "load": "load",
        "store": "store",
        "exchange": "exchange",
        "fetchAdd": "add",
        "fetchSub": "sub",
        "fetchAnd": "and",
        "fetchOr": "or",
        "fetchXor": "xor",
        "fetchMin": "min",
        "fetchMax": "max",
    }
    STRUCT_LEGALITY_TEXT: ClassVar[str] = (
        "a GPU struct holds only bool, int, uint, float, Float16, BFloat16, 64-bit integers, vectors, "
        "matrices, fixed arrays and GPU structs"
    )

    def __init__(self, session: AnalysisSession, index: DeclarationIndex, types: GpuTypeQueries | None = None) -> None:
        self.session = session
        self.index = index
        self.catalog = GpuCatalog.shared()
        self.values = GpuValueSemantics(types)
        self.program = GpuProgram()
        self.layout = GpuStructLayout(self.catalog, self.program.structs)
        self._struct_states: dict[str, bool] = {}
        self._struct_files: dict[str, str | None] = {}
        self._entry_decls: dict[str, object] = {}
        self._class_files: dict[str, str | None] = {}
        self._in_progress: list[str] = []
        self._function_names: set[str] = set()
        self._pixel_uv_struct: GpuStructInfo | None = None
        self.typed_calls = GpuTypedCalls(self)

    # ---- discovery -----------------------------------------------------

    @staticmethod
    def callable_key(owner: str | None, name: str) -> str:
        return f"{owner}.{name}" if owner else name

    def entry_declarations(self, program) -> list[tuple[str | None, object, str | None]]:
        """Every ``@gpu`` declaration of the program, in source order."""
        found = []
        for declaration in program.declarations:
            source_file = getattr(declaration, "source_file", None)
            if isinstance(declaration, FunctionDecl) and declaration.gpu is not None:
                found.append((None, declaration, source_file))
            elif isinstance(declaration, ClassDecl):
                for member in declaration.members:
                    if isinstance(member, MethodDecl) and member.gpu is not None:
                        found.append((declaration.name, member, source_file))
        return found

    def analyze_program(self, program) -> GpuProgram:
        """Classify every entry, then type the entries and what they reach."""
        declarations = self.entry_declarations(program)
        for declaration in program.declarations:
            if isinstance(declaration, ClassDecl):
                self._class_files[declaration.name] = getattr(declaration, "source_file", None)
        for owner, declaration, _ in declarations:
            self._entry_decls[self.callable_key(owner, declaration.name)] = declaration
        entries = []
        for owner, declaration, source_file in declarations:
            with self.session.source(source_file):
                entry = self._classify_entry(owner, declaration)
            entry.source_file = source_file
            entries.append((entry, source_file))
        for entry, source_file in entries:
            self.program.entries.append(entry)
            if not entry.valid or entry.declaration.body is None:
                entry.valid = False
                continue
            with self.session.source(source_file):
                GpuBodyTyper(self, entry, None).type_entry()
                self._finish_entry(entry)
        self.typed_calls.finish()
        return self.program

    # ---- diagnostics ---------------------------------------------------

    def error(self, message: str, node) -> None:
        self.session.error(message, getattr(node, "line", 0), getattr(node, "col", 0))

    def entry_error(self, entry_name: str, detail: str, node) -> None:
        self.error(f"@gpu function '{entry_name}': {detail}", node)

    # ---- types ---------------------------------------------------------

    def type_text(self, type_expr: TypeExpr | None) -> str:
        """A type as written, for diagnostics."""
        if type_expr is None:
            return "var"
        text = type_expr.base
        if type_expr.generic_args:
            text += "<" + ", ".join(self.type_text(argument) for argument in type_expr.generic_args) + ">"
        text += "*" * type_expr.pointer_depth
        if type_expr.is_nullable:
            text += "?"
        if type_expr.is_array:
            text += "[]"
        return text

    def resolve_alias(self, type_expr: TypeExpr) -> TypeExpr:
        """Follow typedefs of a plain named type to the type they name."""
        seen = set()
        while (
            type_expr.base in self.index.typedef_table
            and type_expr.base not in seen
            and not type_expr.generic_args
            and self.catalog.value_type(type_expr.base) is None
        ):
            seen.add(type_expr.base)
            target = self.index.typedef_table[type_expr.base]
            if target.pointer_depth or target.is_array or target.is_nullable:
                return type_expr if type_expr.pointer_depth or type_expr.is_array else target
            if type_expr.pointer_depth or type_expr.is_array or type_expr.is_nullable:
                merged = TypeExpr(base=target.base, generic_args=list(target.generic_args))
                merged.pointer_depth = type_expr.pointer_depth
                merged.is_array = type_expr.is_array
                merged.array_size = type_expr.array_size
                merged.elements = type_expr.elements
                merged.is_nullable = type_expr.is_nullable
                type_expr = merged
            else:
                type_expr = target
        return type_expr

    def struct_name(self, base: str) -> str | None:
        """The declared struct a type base names, with or without ``struct``."""
        name = base[len("struct ") :] if base.startswith("struct ") else base
        declaration = self.index.struct_table.get(name)
        if declaration is None or base.startswith(("union ", "enum ")):
            return None
        return name

    def non_gpu_reason(self, type_expr: TypeExpr) -> str:
        """Why a type is not a GPU type: "double", or a D14 construct."""
        resolved = self.resolve_alias(type_expr)
        if resolved.pointer_depth or resolved.array_pointer_depth or resolved.base in ("__fn_ptr", "__realtime_fn_ptr"):
            return "a pointer"
        if resolved.is_nullable:
            return "a nullable value"
        if resolved.base in ("double", "long double"):
            return "double"
        if resolved.base == "string":
            return "a string"
        if resolved.base == "Tuple":
            return "a tuple"
        if resolved.base in self.index.class_table:
            info = self.index.class_table[resolved.base]
            return "a collection" if info.generic_params else "a class value"
        return ""

    def value_type(self, type_expr: TypeExpr | None, *, allow_atomic: bool = False) -> GpuType | None:
        """The GPU value type a source type spells, or None.

        A struct type is returned only when the struct is GPU-legal; asking
        registers the struct and reports D10 to D12 once when it is not.
        """
        if type_expr is None:
            return None
        resolved = self.resolve_alias(type_expr)
        if resolved.pointer_depth or resolved.array_pointer_depth or resolved.is_nullable:
            return None
        element = self._element_type(resolved, allow_atomic)
        if element is None:
            return None
        if not resolved.is_array:
            return element
        if resolved.elements or resolved.array_size is None:
            return None
        length = self.constant_integer(resolved.array_size)
        if length is None or length <= 0:
            return None
        return GpuType.array_of(element, length)

    def _element_type(self, resolved: TypeExpr, allow_atomic: bool) -> GpuType | None:
        if resolved.base == "Atomic" and len(resolved.generic_args) == 1:
            inner = self.catalog.value_type(self.resolve_alias(resolved.generic_args[0]).base)
            if allow_atomic and inner in (GpuType.INT, GpuType.UINT):
                return GpuType.atomic_of(inner.scalar)
            return None
        if resolved.generic_args:
            return None
        direct = self.catalog.value_type(resolved.base)
        if direct is not None:
            return direct
        name = self.struct_name(resolved.base)
        if name is not None and self.struct_is_legal(name):
            return GpuType.struct_of(self.program.structs[name].name)
        return None

    def constant_integer(self, expression) -> int | None:
        """An integer constant expression's value, or None."""
        if isinstance(expression, IntLiteral):
            return expression.value
        if isinstance(expression, UnaryExpr) and expression.op in ("-", "+", "~"):
            value = self.constant_integer(expression.operand)
            if value is None:
                return None
            return -value if expression.op == "-" else ~value if expression.op == "~" else value
        if isinstance(expression, BinaryExpr):
            left = self.constant_integer(expression.left)
            right = self.constant_integer(expression.right)
            if left is None or right is None:
                return None
            if expression.op == "+":
                return left + right
            if expression.op == "-":
                return left - right
            if expression.op == "*":
                return left * right
            if expression.op == "<<" and 0 <= right < 63:
                return left << right
            if expression.op == ">>" and 0 <= right < 63:
                return left >> right
            if expression.op in ("/", "%") and right != 0:
                quotient = abs(left) // abs(right) * (1 if (left < 0) == (right < 0) else -1)
                return quotient if expression.op == "/" else left - quotient * right
            return None
        if isinstance(expression, Identifier):
            declaration = self.index.global_declarations.get(expression.name)
            declared = getattr(declaration, "type", None)
            initializer = getattr(declaration, "initializer", None)
            if declared is not None and declared.is_const and initializer is not None:
                return self.constant_integer(initializer)
        return None

    # ---- structs -------------------------------------------------------

    def struct_is_legal(self, name: str) -> bool:
        """Whether a struct is GPU-legal (section 2.5); lays it out when it is."""
        if name in self._struct_states:
            return self._struct_states[name]
        declaration: StructDecl = self.index.struct_table[name]
        # A struct that reaches itself is refused by ordinary analysis.
        self._struct_states[name] = False
        info = GpuStructInfo(name=self.catalog.safe_name(name), c_name=name)
        legal = True
        with self.session.source(getattr(declaration, "source_file", None)):
            if declaration.is_union or declaration.is_forward:
                self.error(self._struct_shape_text(name), declaration)
                legal = False
            for position, member in enumerate(declaration.fields):
                if not legal:
                    break
                if isinstance(member, AnonymousMember) or member.value is not None or not member.name:
                    self.error(self._struct_shape_text(name), member)
                    legal = False
                    break
                resolved = self.resolve_alias(member.type)
                if resolved.is_array and resolved.array_size is None:
                    if position == len(declaration.fields) - 1:
                        self.error(self._struct_shape_text(name), member)
                    else:
                        self.error(self._struct_extent_text(name, member.name), member)
                    legal = False
                    break
                if resolved.is_array and not resolved.elements:
                    extent = self.constant_integer(resolved.array_size)
                    if extent is None or extent <= 0:
                        self.error(self._struct_extent_text(name, member.name), member)
                        legal = False
                        break
                member_type = self.value_type(member.type)
                if member_type is None:
                    self.error(
                        f"struct '{name}' crosses the GPU boundary but field '{name}.{member.name}' has type "
                        f"'{self.type_text(member.type)}'; {self.STRUCT_LEGALITY_TEXT}",
                        member,
                    )
                    legal = False
                    break
                info.fields.append(
                    GpuFieldLayout(
                        name=self.catalog.safe_name(member.name),
                        source_name=member.name,
                        type=member_type,
                        is_position=member.is_position,
                        is_flat=member.is_flat,
                    )
                )
        if legal and not info.fields:
            self.error(self._struct_shape_text(name), declaration)
            legal = False
        if legal:
            self.layout.place(info)
            self.program.structs[name] = info
        self._struct_states[name] = legal
        return legal

    @staticmethod
    def _struct_shape_text(name: str) -> str:
        return (
            f"struct '{name}' crosses the GPU boundary but is a union, is packed, or has an anonymous member, "
            "a bit-field or a flexible array member"
        )

    @staticmethod
    def _struct_extent_text(name: str, member: str) -> str:
        return f"struct '{name}' crosses the GPU boundary but its array field '{name}.{member}' has no constant extent"

    def struct_info(self, gpu_type: GpuType) -> GpuStructInfo:
        return next(info for info in self.program.structs.values() if info.name == gpu_type.struct_name)

    def struct_features(self, gpu_type: GpuType) -> int:
        """The features the stored fields of a type need, transitively."""
        if gpu_type.kind == "array":
            return self.struct_features(gpu_type.element)
        if gpu_type.kind != "struct":
            return self.catalog.features(gpu_type, stored=True)
        mask = 0
        for member in self.struct_info(gpu_type).fields:
            mask |= self.struct_features(member.type)
        return mask

    # ---- entry signatures ---------------------------------------------

    def _classify_entry(self, owner: str | None, declaration) -> GpuEntryInfo:
        stage = declaration.gpu.kind
        name = declaration.name
        c_function = f"{owner}_{name}" if owner else name
        entry = GpuEntryInfo(
            name=name,
            key=self.callable_key(owner, name),
            stage=stage,
            declaration=declaration,
            c_function=c_function,
            c_name=f"{c_function}__gpu",
            symbol=f"btrc_{c_function}",
        )
        is_method = isinstance(declaration, MethodDecl)
        if (
            declaration.body is None
            or (
                is_method
                and (declaration.access != "class" or declaration.generic_params or declaration.is_constructor)
            )
            or declaration.keep_return
            or any(parameter.default is not None or parameter.keep for parameter in declaration.params)
        ):
            self.entry_error(name, "an entry point must be a free function or a static method with a body", declaration)
            entry.valid = False
            return entry
        names: set[str] = set()
        for position, parameter in enumerate(declaration.params):
            classified = self._classify_parameter(entry, position, parameter)
            if classified is None:
                entry.valid = False
                continue
            while classified.safe_name in names:
                classified.safe_name += "_"
            names.add(classified.safe_name)
            entry.params.append(classified)
        if not entry.valid:
            return entry
        if stage == "compute":
            self._check_compute(entry, declaration)
        elif stage == "vertex":
            self._check_vertex(entry, declaration)
        elif stage == "stage":
            self._check_stage(entry, declaration)
        else:
            self._check_pixel(entry, declaration)
        return entry

    def _classify_parameter(self, entry: GpuEntryInfo, position: int, parameter) -> GpuParameter | None:
        resolved = self.resolve_alias(parameter.type)
        result = GpuParameter(
            name=parameter.name,
            safe_name=self.catalog.safe_name(parameter.name),
            role="uniform",
            line=parameter.line,
            col=parameter.col,
            type_text=self.type_text(parameter.type),
        )
        plain = not (resolved.pointer_depth or resolved.is_array or resolved.is_nullable)
        if parameter.specialize:
            base = resolved.base.removeprefix("enum ")
            value = GpuType.INT if plain and base in self.index.enum_table else self.value_type(parameter.type)
            if value is None or not value.is_scalar or not plain:
                self.entry_error(
                    entry.name, f"'@specialize' parameter '{parameter.name}' must have scalar or enum type", parameter
                )
                return None
            result.role = "specialization"
            result.type = value
            return result
        context = self.catalog.context(resolved.base) if plain else None
        if context is not None:
            result.role = "context"
            result.resource = context.name
            return result
        resource = self.catalog.resource(resolved.base) if plain else None
        if resource is not None:
            return self._classify_resource(entry, parameter, resolved, resource, result)
        if parameter.vertex_input:
            result.role = "input"
            result.per_instance = parameter.vertex_input == "instance"
            value = self.value_type(parameter.type)
            if value is None or value.kind != "struct" or not self._is_attribute_struct(value):
                self.entry_error(
                    entry.name,
                    f"'@vertex_input' parameter '{parameter.name}' must be a struct of float, int, uint and vector fields",
                    parameter,
                )
                return None
            result.type = value
            return result
        reason = self.non_gpu_reason(parameter.type)
        if reason == "double":
            self.entry_error(entry.name, "'double' is not a GPU type; use 'float'", parameter)
            return None
        value = None if reason else self.value_type(parameter.type)
        if value is None or value.kind in ("array", "atomic"):
            name = self.struct_name(resolved.base) if plain else None
            if name is None or self._struct_states.get(name, True):
                self.entry_error(
                    entry.name,
                    f"parameter '{parameter.name}' has the non-GPU type '{self.type_text(parameter.type)}'",
                    parameter,
                )
            return None
        result.type = value
        return result

    def _classify_resource(self, entry: GpuEntryInfo, parameter, resolved: TypeExpr, resource, result: GpuParameter):
        result.role = "shared" if resource.kind == "shared" else "resource"
        result.resource = resource.name
        result.kind = resource.kind
        result.access = resource.access
        result.dimension = resource.dimension
        arguments = resolved.generic_args
        if entry.stage not in resource.stages:
            self.entry_error(
                entry.name,
                f"parameter '{parameter.name}' is a {resource.name}, which only a compute entry may take",
                parameter,
            )
            return None
        malformed = f"'{self.type_text(parameter.type)}' is not a GPU resource type"
        if resource.argument in ("element", "element_length"):
            expected = 1 if resource.argument == "element" else 2
            if len(arguments) != expected:
                self.entry_error(entry.name, malformed, parameter)
                return None
            element = self.value_type(arguments[0], allow_atomic=resource.access == "readwrite")
            if element is None or element.kind == "array":
                name = self.struct_name(self.resolve_alias(arguments[0]).base)
                if name is None or self._struct_states.get(name, True):
                    self.entry_error(entry.name, malformed, parameter)
                return None
            result.type = element
            if expected == 2:
                len_arg = arguments[1]
                length_val: int | None = None
                if len_arg.generic_value is not None:
                    ok, val, err = ValueGenericEvaluator.evaluate_const_generic_from_index(
                        len_arg.generic_value, self.index
                    )
                    if ok and err is None and val is not None:
                        length_val = val
                elif len_arg.base.isdigit():
                    length_val = int(len_arg.base)
                else:
                    ok, val, err = ValueGenericEvaluator.evaluate_const_generic_from_index(
                        Identifier(name=len_arg.base, line=len_arg.line, col=len_arg.col), self.index
                    )
                    if ok and err is None and val is not None:
                        length_val = val
                if length_val is None or length_val <= 0:
                    self.entry_error(entry.name, malformed, parameter)
                    return None
                result.length = length_val
        elif resource.argument == "texel":
            texel = GpuType.vector_of("f32", 4)
            if len(arguments) > 1:
                self.entry_error(entry.name, malformed, parameter)
                return None
            if arguments:
                texel = self.catalog.value_type(arguments[0].base)
                if texel is None or not texel.is_vector or texel.rows != 4 or texel.scalar not in ("f32", "i32", "u32"):
                    self.entry_error(entry.name, malformed, parameter)
                    return None
            result.sample = texel.scalar
        elif resource.argument == "format":
            result.sample = "f32"
            if len(arguments) > 1:
                self.entry_error(entry.name, malformed, parameter)
                return None
            format_name = arguments[0].base if arguments else "Rgba8Unorm"
            row = self.catalog.format(format_name)
            if row is None:
                self.entry_error(entry.name, malformed, parameter)
                return None
            result.format = row.value
            result.sample = row.sample
        else:
            if arguments:
                self.entry_error(entry.name, malformed, parameter)
                return None
            if resource.kind == "sampled":
                result.sample = "f32"
        return result

    def _is_attribute_struct(self, struct_type: GpuType) -> bool:
        return all(self._is_interface_value(member.type) for member in self.struct_info(struct_type).fields)

    @staticmethod
    def _is_interface_value(gpu_type: GpuType) -> bool:
        return gpu_type.kind in ("scalar", "vector") and gpu_type.scalar in ("f32", "i32", "u32")

    def _check_compute(self, entry: GpuEntryInfo, declaration) -> None:
        contexts = [parameter for parameter in entry.params if parameter.role == "context"]
        first = entry.params[0] if entry.params else None
        row = self.catalog.context(first.resource) if first is not None and first.role == "context" else None
        if row is None or row.stage != "compute" or len(contexts) != 1:
            self.entry_error(
                entry.name,
                "the first parameter of a compute entry must be ElementIndex, PixelCoordinate or WorkgroupPosition",
                declaration,
            )
            entry.valid = False
            return
        if self.resolve_alias(declaration.return_type).base != "void" or declaration.return_type.pointer_depth:
            self.entry_error(entry.name, "a compute entry must return void", declaration)
            entry.valid = False
        entry.context = row.name
        entry.shape = row.shape
        stage = declaration.gpu
        if stage.workgroup:
            extents = [self.constant_integer(extent) for extent in stage.workgroup]
            if any(extent is None or extent <= 0 for extent in extents):
                self.error("'@gpu(compute)' workgroup must have one to three positive integer constants", stage)
                entry.valid = False
                return
            extents += [1] * (3 - len(extents))
            entry.workgroup = (extents[0], extents[1], extents[2])
        elif not row.workgroup:
            self.entry_error(
                entry.name,
                "a WorkgroupPosition kernel must state its size: '@gpu(compute, workgroup = [x, y, z])'",
                declaration,
            )
            entry.valid = False
        else:
            entry.workgroup = (row.workgroup[0], row.workgroup[1], row.workgroup[2])

    def _interface_struct(self, type_expr: TypeExpr) -> GpuStructInfo | None:
        """A struct with exactly one ``@position Float4`` field, or None."""
        resolved = self.resolve_alias(type_expr)
        name = None if resolved.pointer_depth or resolved.is_array else self.struct_name(resolved.base)
        if name is None or not self.struct_is_legal(name):
            return None
        info = self.program.structs[name]
        positions = [member for member in info.fields if member.is_position]
        if len(positions) != 1 or positions[0].type != GpuType.vector_of("f32", 4):
            return None
        return info

    def _check_interface_fields(self, name: str, info: GpuStructInfo, declaration) -> bool:
        legal = True
        source: StructDecl = self.index.struct_table[info.c_name]
        for member, source_field in zip(info.fields, source.fields, strict=True):
            if member.is_position:
                continue
            if not self._is_interface_value(member.type):
                self.entry_error(
                    name,
                    f"varying '{info.c_name}.{member.source_name}' must be a float, int, uint or vector",
                    declaration,
                )
                legal = False
            elif member.type.scalar != "f32" and not member.is_flat:
                with self.session.source(getattr(source, "source_file", None)):
                    self.error(
                        f"struct '{info.c_name}': varying '{info.c_name}.{member.source_name}' has an integer type "
                        "and must be '@flat'",
                        source_field,
                    )
                legal = False
        return legal

    def _check_vertex(self, entry: GpuEntryInfo, declaration) -> None:
        contexts = [index for index, parameter in enumerate(entry.params) if parameter.role == "context"]
        if contexts and (contexts != [0] or entry.params[0].resource != "VertexContext"):
            self.entry_error(entry.name, "'VertexContext' must be the first parameter of a vertex entry", declaration)
            entry.valid = False
            return
        if contexts:
            entry.context = "VertexContext"
        info = self._interface_struct(declaration.return_type)
        if info is None:
            self.entry_error(
                entry.name, "a vertex entry must return a struct with one '@position Float4' field", declaration
            )
            entry.valid = False
            return
        if not self._check_interface_fields(entry.name, info, declaration):
            entry.valid = False
        entry.interface_struct = info.c_name
        buffers = [parameter for parameter in entry.params if parameter.role == "input"]
        attributes = sum(len(self.struct_info(parameter.type).fields) for parameter in buffers)
        if len(buffers) > self.catalog.limit("vertex_buffers") or attributes > self.catalog.limit("vertex_attributes"):
            self.entry_error(
                entry.name,
                f"a vertex entry takes at most {self.catalog.limit('vertex_buffers')} '@vertex_input' parameters "
                f"and {self.catalog.limit('vertex_attributes')} attributes",
                declaration,
            )
            entry.valid = False

    def _pixel_uv_interface_struct(self) -> GpuStructInfo:
        if self._pixel_uv_struct is not None:
            return self._pixel_uv_struct
        name = self.catalog.safe_name("BtrcPixelUvInput")
        while any(info.name == name for info in self.program.structs.values()):
            name += "_"
        info = GpuStructInfo(
            name=name,
            c_name=name,
            fields=[
                GpuFieldLayout(
                    name="position",
                    source_name="position",
                    type=GpuType.vector_of("f32", 4),
                    is_position=True,
                ),
                GpuFieldLayout(
                    name="uv",
                    source_name="uv",
                    type=GpuType.vector_of("f32", 2),
                ),
            ],
            compiler_made=True,
        )
        self.layout.place(info)
        self.program.structs[name] = info
        self._pixel_uv_struct = info
        return info

    def _check_pixel(self, entry: GpuEntryInfo, declaration) -> None:
        first = declaration.params[0] if declaration.params else None
        info = self._interface_struct(first.type) if first is not None else None
        has_context = any(parameter.role == "context" for parameter in entry.params)
        uv_shorthand = False
        if info is None and first is not None and not has_context and entry.params:
            first_type = self.value_type(first.type)
            if first_type == GpuType.vector_of("f32", 2):
                info = self._pixel_uv_interface_struct()
                uv_shorthand = True
        if info is None or has_context:
            self.entry_error(
                entry.name,
                "the first parameter of a pixel entry must be the struct its vertex stage returns",
                declaration,
            )
            entry.valid = False
            return
        if not uv_shorthand and not self._check_interface_fields(entry.name, info, declaration):
            entry.valid = False
        entry.params[0].role = "input"
        if uv_shorthand:
            entry.params[0].type = GpuType.struct_of(info.name)
            entry.params[0].uv_shorthand = True
        entry.interface_struct = info.c_name
        output = self.value_type(declaration.return_type)
        color = GpuType.vector_of("f32", 4)
        legal = output == color
        if output is not None and output.kind == "struct":
            targets = self.struct_info(output).fields
            legal = 1 <= len(targets) <= self.catalog.limit("color_targets") and all(
                target.type.is_vector and target.type.rows == 4 and target.type.scalar in ("f32", "i32", "u32")
                for target in targets
            )
        if not legal:
            self.entry_error(entry.name, "a pixel entry must return Float4 or a struct of color targets", declaration)
            entry.valid = False
            return
        entry.output_type = output

    def _check_stage(self, entry: GpuEntryInfo, declaration) -> None:
        if len(entry.params) < 2:
            self.entry_error(
                entry.name,
                "a '@gpu(stage)' entry requires a PixelCoordinate or ElementIndex first parameter and a value second parameter",
                declaration,
            )
            entry.valid = False
            return
        first = entry.params[0]
        contexts = [parameter for parameter in entry.params if parameter.role == "context"]
        if first.role != "context" or first.resource not in ("PixelCoordinate", "ElementIndex") or len(contexts) != 1:
            self.entry_error(
                entry.name,
                "the first parameter of a '@gpu(stage)' entry must be PixelCoordinate or ElementIndex",
                declaration,
            )
            entry.valid = False
            return
        if any(parameter.role in ("input", "shared") for parameter in entry.params):
            self.entry_error(
                entry.name,
                "'@vertex_input' and 'SharedMemory' are not allowed in a '@gpu(stage)' entry",
                declaration,
            )
            entry.valid = False
            return
        second = entry.params[1]
        if second.role != "uniform" or second.type is None:
            self.entry_error(
                entry.name,
                "the second parameter of a '@gpu(stage)' entry must be its input value (Float4 for PixelCoordinate, or a GPU value type for ElementIndex)",
                declaration,
            )
            entry.valid = False
            return
        entry.context = first.resource
        entry.shape = "pixels" if first.resource == "PixelCoordinate" else "elements"
        entry.workgroup = (8, 8, 1) if first.resource == "PixelCoordinate" else (64, 1, 1)
        float4 = GpuType.vector_of("f32", 4)
        if first.resource == "PixelCoordinate" and second.type != float4:
            self.entry_error(
                entry.name,
                f"a PixelCoordinate '@gpu(stage)' second parameter must be 'Float4', got '{second.type_text}'",
                declaration,
            )
            entry.valid = False
            return
        ret_type = declaration.return_type
        reason = self.non_gpu_reason(ret_type) if ret_type is not None else "void"
        if reason == "double":
            self.entry_error(entry.name, "'double' is not a GPU type; use 'float'", declaration)
            entry.valid = False
            return
        output = None if reason else self.value_type(ret_type)
        if output is None or output != second.type:
            self.entry_error(
                entry.name,
                f"a '@gpu(stage)' entry must return the same type as its second parameter ('{second.type_text}')",
                declaration,
            )
            entry.valid = False
            return
        second.role = "input"
        entry.output_type = output

    def _finish_entry(self, entry: GpuEntryInfo) -> None:
        """Number the binding slots and build the uniform block (section 2.8)."""
        function = entry.function
        if function is None or not function.valid:
            entry.valid = False
            return
        block = GpuStructInfo(
            name=f"{function.name}_GpuUniforms", c_name=f"{entry.c_name}__GpuUniforms", compiler_made=True
        )
        if entry.stage in ("compute", "stage"):
            block.fields.append(GpuFieldLayout("btrc_dispatch", "btrc_dispatch", GpuType.array_of(GpuType.UINT, 4)))
        for parameter in entry.params:
            if parameter.needs_length:
                parameter.length_field = len(block.fields)
                name = f"btrc_length_{parameter.name}"
                block.fields.append(GpuFieldLayout(name, name, GpuType.UINT))
        for parameter in entry.params:
            if parameter.role == "uniform":
                parameter.uniform_field = len(block.fields)
                stored = GpuType.UINT if parameter.type == GpuType.BOOL else parameter.type
                block.fields.append(GpuFieldLayout(parameter.safe_name, parameter.name, stored))
        slot = 0
        if block.fields:
            self.layout.place(block, round_to=self.catalog.limit("uniform_block_alignment"))
            entry.uniform_struct = block
            slot = 1
        inputs = 0
        shared = 0
        specializations = 0
        features = function.features
        for parameter in entry.params:
            if parameter.role == "resource":
                parameter.slot = slot
                slot += self.catalog.resource(parameter.resource).slots
                if parameter.kind == "buffer":
                    features |= self.struct_features(parameter.type)
                if parameter.kind == "storage" and parameter.format == 0:
                    features |= self.catalog.feature_bit("FORMATLESS_STORAGE")
            elif parameter.role == "specialization":
                parameter.specialization_index = specializations
                specializations += 1
                features |= self.catalog.features(parameter.type, stored=False)
            elif parameter.role == "input":
                parameter.input_index = inputs
                inputs += 1
            elif parameter.role == "shared":
                parameter.shared_index = shared
                shared += 1
                features |= self.struct_features(parameter.type)
            elif parameter.role == "uniform":
                features |= self.struct_features(parameter.type) if parameter.type.kind == "struct" else 0
                if parameter.type != GpuType.BOOL:
                    features |= self.catalog.features(parameter.type, stored=parameter.type.kind != "struct")
        entry.slots = slot
        limit = self.catalog.limit("binding_slots")
        if slot > limit:
            self.error(
                f"@gpu function '{entry.name}' needs {slot} binding slots; the limit is {limit}", entry.declaration
            )
            entry.valid = False
        helpers: list[str] = []
        self._collect_helpers(function, helpers)
        entry.helpers = helpers
        for key in helpers:
            helper = self.program.functions[key]
            features |= helper.features
            if helper.uses_discard and entry.stage != "pixel":
                self.entry_error(entry.name, "discardPixel is only available in a pixel stage", entry.declaration)
                entry.valid = False
        entry.required_features = features

    def _collect_helpers(self, function: GpuFunctionInfo, order: list[str]) -> None:
        for key in function.callees:
            callee = self.program.functions.get(key)
            if callee is None or key in order:
                continue
            self._collect_helpers(callee, order)
            if key not in order:
                order.append(key)

    # ---- helpers of the call graph -------------------------------------

    def unique_function_name(self, name: str) -> str:
        safe = self.catalog.safe_name(name)
        while safe in self._function_names or any(info.name == safe for info in self.program.structs.values()):
            safe += "_"
        self._function_names.add(safe)
        return safe

    def helper(self, key: str, declaration, typer: GpuBodyTyper, call) -> GpuFunctionInfo | None:
        """The typed helper a call names, typed on first use; None after an error."""
        known = self.program.functions.get(key)
        if known is not None:
            return known if known.valid else None
        if key in self._in_progress:
            typer.plain_error(f"'{declaration.name}' is recursive, and GPU code cannot recurse", call)
            return None
        self._in_progress.append(key)
        owner = key.rpartition(".")[0]
        source_file = self._class_files.get(owner) if owner else getattr(declaration, "source_file", None)
        with self.session.source(source_file if source_file is not None else self.session.current_source_file):
            info = GpuBodyTyper(self, typer.entry, declaration).type_helper(key)
        self._in_progress.pop()
        self.program.functions[key] = info
        return info if info.valid else None


class GpuBodyTyper:
    """Type one function body for the GPU and build its typed tree."""

    D14_STATEMENTS: ClassVar[dict[type, str]] = {
        GotoStmt: "goto",
        LabelStmt: "a labeled statement",
        ForInStmt: "for-in",
        ParallelForStmt: "for-in",
        TryCatchStmt: "try/catch",
        ThrowStmt: "throw",
        DeleteStmt: "delete",
        KeepStmt: "keep",
        ReleaseStmt: "release",
    }
    D14_EXPRESSIONS: ClassVar[dict[type, str]] = {
        StringLiteral: "a string",
        StringConcat: "a string",
        FStringLiteral: "a string",
        CharLiteral: "a string",
        NullLiteral: "a pointer",
        SelfExpr: "self",
        SuperExpr: "self",
        LambdaExpr: "a lambda",
        SpawnExpr: "spawn",
        NewExpr: "a class value",
        TupleLiteral: "a tuple",
        ListLiteral: "a collection",
        MapLiteral: "a collection",
    }

    def __init__(self, gpu: GpuAnalyzer, entry: GpuEntryInfo, helper_declaration) -> None:
        self.gpu = gpu
        self.catalog = gpu.catalog
        self.entry = entry
        self.declaration = helper_declaration if helper_declaration is not None else entry.declaration
        self.is_entry = helper_declaration is None
        self.info: GpuFunctionInfo | None = None
        self.scopes: list[dict[str, tuple[str, int]]] = []
        self.local_names: set[str] = set()
        self.loop_depth = 0
        self.switch_depth = 0
        self.failed = False

    # ---- diagnostics ---------------------------------------------------

    def subject(self) -> str:
        if self.is_entry:
            return f"@gpu function '{self.entry.name}'"
        return f"function '{self.declaration.name}', called from @gpu function '{self.entry.name}'"

    def error(self, detail: str, node) -> None:
        """A diagnostic that names the helper when the fault lies in one."""
        self.failed = True
        self.gpu.error(f"{self.subject()}: {detail}", node)

    def plain_error(self, detail: str, node) -> None:
        """A diagnostic that always names the entry point."""
        self.failed = True
        self.gpu.entry_error(self.entry.name, detail, node)

    def not_allowed(self, construct: str, node) -> None:
        self.error(f"{construct} is not allowed in GPU code", node)

    def no_operator(self, op: str, left: GpuType, right: GpuType | None, node) -> None:
        names = f"'{self.catalog.type_name(left)}'"
        if right is not None:
            names += f" and '{self.catalog.type_name(right)}'"
        self.error(f"operator '{op}' is not defined for {names}", node)

    def bad_type(self, type_expr: TypeExpr | None, node) -> None:
        """Report why a declared type is not a GPU type."""
        reason = self.gpu.non_gpu_reason(type_expr) if type_expr is not None else ""
        resolved = self.gpu.resolve_alias(type_expr) if type_expr is not None else None
        if reason == "double":
            self.error("'double' is not a GPU type; use 'float'", node)
        elif reason:
            self.not_allowed(reason, node)
        elif resolved is not None and (
            self.catalog.resource(resolved.base) is not None or self.catalog.context(resolved.base) is not None
        ):
            self.plain_error(f"'{resolved.base}' is only allowed as a parameter of an entry point", node)
        else:
            name = self.gpu.struct_name(resolved.base) if resolved is not None else None
            self.failed = True
            # An illegal struct was already reported with D10 to D12.
            if name is None or self.gpu._struct_states.get(name, True):
                self.error(f"'{self.gpu.type_text(type_expr)}' is not a GPU type", node)

    # ---- functions -----------------------------------------------------

    def type_entry(self) -> None:
        entry = self.entry
        info = GpuFunctionInfo(
            key=entry.key,
            name=self.gpu.unique_function_name(entry.c_function),
            source_name=entry.name,
            declaration=entry.declaration,
        )
        self.info = info
        entry.function = info
        self.gpu.program.functions[entry.key] = info
        self.scopes.append({})
        for position, parameter in enumerate(entry.params):
            self.scopes[0][parameter.name] = ("binding", position)
            self.local_names.add(parameter.safe_name)
            if parameter.role == "input":
                parameter.input_index = len(info.params)
                info.params.append((parameter.safe_name, parameter.type))
                self.use_struct(parameter.type)
        if entry.stage == "vertex":
            info.return_type = GpuType.struct_of(self.gpu.program.structs[entry.interface_struct].name)
        elif entry.stage in ("pixel", "stage"):
            info.return_type = entry.output_type
        self.use_struct(info.return_type)
        info.body = self.block(entry.declaration.body, new_scope=True)
        if not info.return_type.is_void and not self.terminates(info.body):
            self.error(f"'{entry.name}' must return a value on every path", entry.declaration)
        info.valid = not self.failed

    def type_helper(self, key: str) -> GpuFunctionInfo:
        declaration = self.declaration
        owner = key.rpartition(".")[0]
        info = GpuFunctionInfo(
            key=key,
            name=self.gpu.unique_function_name(f"{owner}_{declaration.name}" if owner else declaration.name),
            source_name=declaration.name,
            declaration=declaration,
        )
        self.info = info
        self.scopes.append({})
        for position, parameter in enumerate(declaration.params):
            parameter_type = self.gpu.value_type(parameter.type)
            if parameter_type is None or parameter_type.kind in ("array", "atomic"):
                self.bad_type(parameter.type, parameter)
                parameter_type = GpuType.INT
            name = self.fresh_name(parameter.name)
            self.scopes[0][parameter.name] = ("param", position)
            info.params.append((name, parameter_type))
            self.use_value(parameter_type, parameter)
        resolved = self.gpu.resolve_alias(declaration.return_type)
        if resolved.base != "void" or resolved.pointer_depth:
            returned = self.gpu.value_type(declaration.return_type)
            if returned is None or returned.kind in ("array", "atomic"):
                self.bad_type(declaration.return_type, declaration)
                returned = GpuType.INT
            info.return_type = returned
            self.use_value(returned, declaration)
        info.body = self.block(declaration.body, new_scope=True)
        info.valid = not self.failed
        return info

    def fresh_name(self, source_name: str) -> str:
        name = self.catalog.safe_name(source_name)
        while name in self.local_names:
            name += "_"
        self.local_names.add(name)
        return name

    def new_local(self, source_name: str, gpu_type: GpuType) -> int:
        self.info.locals.append((self.fresh_name(source_name), gpu_type))
        return len(self.info.locals) - 1

    def use_struct(self, gpu_type: GpuType) -> None:
        """Record every struct a type holds, members first."""
        if gpu_type.kind == "array":
            self.use_struct(gpu_type.element)
        elif gpu_type.kind == "struct" and gpu_type.struct_name not in self.info.structs:
            for member in self.gpu.struct_info(gpu_type).fields:
                self.use_struct(member.type)
            if gpu_type.struct_name not in self.info.structs:
                self.info.structs.append(gpu_type.struct_name)

    def use_value(self, gpu_type: GpuType, node) -> None:
        """Record the features and structs a value of the type needs."""
        self.use_struct(gpu_type)
        if gpu_type.kind == "struct" or (gpu_type.kind == "array" and gpu_type.element.kind == "struct"):
            self.info.features |= self.gpu.struct_features(gpu_type)
        else:
            self.info.features |= self.catalog.features(gpu_type, stored=False)

    def lookup(self, name: str) -> tuple[str, int] | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    # ---- statements ----------------------------------------------------

    def block(self, block: Block, *, new_scope: bool) -> GpuNode:
        """op "block": children are the statements."""
        if new_scope:
            self.scopes.append({})
        node = GpuNode("block", line=block.line)
        for statement in block.statements:
            node.children.extend(self.statement(statement))
        if new_scope:
            self.scopes.pop()
        return node

    def statement(self, statement) -> list[GpuNode]:
        construct = self.D14_STATEMENTS.get(type(statement))
        if construct is not None:
            self.not_allowed(construct, statement)
            return []
        if isinstance(statement, Block):
            return [self.block(statement, new_scope=True)]
        if isinstance(statement, VarDeclStmt):
            return self.declaration_statement(statement)
        if isinstance(statement, ExprStmt):
            return [GpuNode("expr", children=[self.discarded(statement.expr)], line=statement.line)]
        if isinstance(statement, IfStmt):
            return [self.if_statement(statement)]
        if isinstance(statement, WhileStmt):
            # op "while": children are the condition and the body.
            condition = self.condition(statement.condition)
            return [GpuNode("while", children=[condition, self.loop_body(statement.body)], line=statement.line)]
        if isinstance(statement, DoWhileStmt):
            # op "dowhile": children are the body and the condition.
            body = self.loop_body(statement.body)
            return [GpuNode("dowhile", children=[body, self.condition(statement.condition)], line=statement.line)]
        if isinstance(statement, CForStmt):
            return [self.for_statement(statement)]
        if isinstance(statement, SwitchStmt):
            return [self.switch_statement(statement)]
        if isinstance(statement, BreakStmt):
            if self.switch_depth == 0 and self.loop_depth == 0:
                self.error("'break' is outside a loop or switch", statement)
            # op "break": flag is set when it leaves a switch, not a loop.
            return [GpuNode("break", line=statement.line, flag=self.breaks_switch)]
        if isinstance(statement, ContinueStmt):
            if self.loop_depth == 0:
                self.error("'continue' is outside a loop", statement)
            return [GpuNode("continue", line=statement.line)]
        if isinstance(statement, ReturnStmt):
            return [self.return_statement(statement)]
        self.not_allowed("this statement", statement)
        return []

    def declaration_statement(self, statement: VarDeclStmt) -> list[GpuNode]:
        """op "var": index is the local; the child, when present, is its initial value."""
        declared = None
        if statement.type is not None:
            declared = self.gpu.value_type(statement.type)
            if declared is None or declared.kind == "atomic":
                self.bad_type(statement.type, statement)
                return []
        initializer = statement.initializer
        value = None
        if initializer is not None:
            if isinstance(initializer, BraceInitializer):
                if declared is None:
                    self.error(f"'{statement.name}' needs a type to be initialized from braces", statement)
                    return []
                value = self.braces(initializer, declared)
            else:
                value = self.value(initializer)
                if value is None:
                    return []
                if declared is None:
                    declared = value.type
                    if declared.is_void or declared.kind == "atomic":
                        self.error(f"'{statement.name}' cannot be initialized from a value of no type", statement)
                        return []
                else:
                    value = self.convert(value, declared, initializer)
        elif declared is None:
            self.error(f"'{statement.name}' needs a type or an initializer", statement)
            return []
        if value is None and initializer is not None:
            return []
        self.use_value(declared, statement)
        local = self.new_local(statement.name, declared)
        self.scopes[-1][statement.name] = ("local", local)
        node = GpuNode("var", declared, index=local, line=statement.line)
        if value is not None:
            node.children.append(value)
        return [node]

    def if_statement(self, statement: IfStmt) -> GpuNode:
        """op "if": children are the condition, the then block and, when written, the else block."""
        node = GpuNode("if", line=statement.line)
        node.children.append(self.condition(statement.condition))
        node.children.append(self.block(statement.then_block, new_scope=True))
        other = statement.else_block
        if isinstance(other, ElseBlock):
            node.children.append(self.block(other.body, new_scope=True))
        elif isinstance(other, ElseIf):
            nested = GpuNode("block", line=other.if_stmt.line)
            nested.children.extend(self.statement(other.if_stmt))
            node.children.append(nested)
        return node

    def loop_body(self, body: Block) -> GpuNode:
        self.loop_depth += 1
        saved, self.switch_depth = self.switch_depth, 0
        node = self.block(body, new_scope=True)
        self.switch_depth = saved
        self.loop_depth -= 1
        return node

    @property
    def breaks_switch(self) -> bool:
        return self.switch_depth > 0

    def for_statement(self, statement: CForStmt) -> GpuNode:
        """op "for": children are an init block, the condition, an update block and the body.

        An absent condition is a "none" node; absent init and update are empty blocks.
        """
        self.scopes.append({})
        init = GpuNode("block", line=statement.line)
        if isinstance(statement.init, ForInitVar):
            for declaration in statement.init.declarations:
                init.children.extend(self.statement(declaration))
        elif isinstance(statement.init, ForInitExpr):
            init.children.append(GpuNode("expr", children=[self.discarded(statement.init.expression)]))
        condition = GpuNode("none") if statement.condition is None else self.condition(statement.condition)
        update = GpuNode("block", line=statement.line)
        if statement.update is not None:
            update.children.append(GpuNode("expr", children=[self.discarded(statement.update)]))
        body = self.loop_body(statement.body)
        self.scopes.pop()
        return GpuNode("for", children=[init, condition, update, body], line=statement.line)

    def switch_statement(self, statement: SwitchStmt) -> GpuNode:
        """op "switch": the first child is the selector, the rest are "case" nodes.

        A "case" node's text is its comma-separated literals, or "default";
        its children are its statements. The default case comes last.
        """
        selector = self.value(statement.value)
        node = GpuNode("switch", line=statement.line)
        if selector is None:
            return node
        if selector.type not in (GpuType.INT, GpuType.UINT):
            self.error(
                f"a switch selects on int or uint, not '{self.catalog.type_name(selector.type)}'", statement.value
            )
            return node
        node.children.append(selector)
        self.switch_depth += 1
        labels: list[str] = []
        has_default = False
        default: GpuNode | None = None
        seen: set[str] = set()
        for position, clause in enumerate(statement.cases):
            if clause.value is None:
                has_default = True
            else:
                constant = self.gpu.constant_integer(clause.value)
                if constant is None:
                    self.error("a case label must be an integer constant", clause)
                    continue
                text = GpuLiterals.integer_text(constant, selector.type.scalar)
                if text in seen:
                    self.error(f"duplicate case label {text}", clause)
                seen.add(text)
                labels.append(text)
            last = position == len(statement.cases) - 1
            if not clause.body and not last:
                continue
            self.scopes.append({})
            case = GpuNode("case", line=clause.line)
            for inner in clause.body:
                case.children.extend(self.statement(inner))
            self.scopes.pop()
            if not last and not self.terminates(case):
                self.not_allowed("a switch case that falls through", clause)
            if has_default:
                # A default that shares its body with labels takes them all.
                case.text = "default"
                default = case
            else:
                case.text = ",".join(labels)
                node.children.append(case)
            labels = []
            has_default = False
        self.switch_depth -= 1
        node.children.append(default if default is not None else GpuNode("case", text="default", line=statement.line))
        return node

    def return_statement(self, statement: ReturnStmt) -> GpuNode:
        """op "return": the child, when present, is the returned value."""
        node = GpuNode("return", line=statement.line)
        expected = self.info.return_type
        if statement.value is None:
            if not expected.is_void:
                self.error("a value must be returned", statement)
            return node
        if expected.is_void:
            self.error("a void function cannot return a value", statement)
            return node
        if isinstance(statement.value, BraceInitializer):
            value = self.braces(statement.value, expected)
        else:
            value = self.value(statement.value)
            if value is not None:
                value = self.convert(value, expected, statement.value)
        if value is not None:
            node.children.append(value)
        return node

    def terminates(self, node: GpuNode) -> bool:
        """Whether control cannot run past a statement node."""
        if node.op in ("return", "continue", "discard"):
            return True
        if node.op == "break":
            return True
        if node.op in ("block", "case"):
            return any(self.terminates(child) for child in node.children)
        if node.op == "if":
            return len(node.children) == 3 and self.terminates(node.children[1]) and self.terminates(node.children[2])
        if node.op == "expr" and node.children and node.children[0] is not None:
            return node.children[0].op == "discard"
        return False

    # ---- expressions: entry points --------------------------------------

    def discarded(self, expression) -> GpuNode:
        """An expression statement; its value, if any, is dropped."""
        node = self.expression(expression)
        return node if node is not None else GpuNode("none")

    def value(self, expression) -> GpuNode | None:
        """An expression read as a value."""
        node = self.expression(expression)
        if node is None:
            return None
        if node.op == "binding":
            parameter = self.entry.params[node.index]
            self.plain_error(f"'{parameter.type_text}' is only allowed as a parameter of an entry point", expression)
            return None
        if node.type.is_void:
            self.error("this expression has no value", expression)
            return None
        if node.type.kind == "atomic":
            self.error("an Atomic is read with load()", expression)
            return None
        if node.type.is_storage_only:
            # Float16 and BFloat16 convert to float wherever they are read.
            return GpuNode("convert", GpuType.FLOAT, [node], line=node.line)
        return node

    def condition(self, expression) -> GpuNode:
        node = self.value(expression)
        if node is None:
            return GpuNode("const", GpuType.BOOL, text="false")
        return self.to_bool(node, expression)

    def to_bool(self, node: GpuNode, expression) -> GpuNode:
        if node.type == GpuType.BOOL:
            return node
        if not node.type.is_numeric_scalar:
            self.error(f"cannot convert '{self.catalog.type_name(node.type)}' to 'bool'", expression)
            return GpuNode("const", GpuType.BOOL, text="false")
        zero = self.zero(node.type)
        return GpuNode("compare", GpuType.BOOL, [node, zero], text="ne", line=node.line)

    def zero(self, scalar_type: GpuType) -> GpuNode:
        if scalar_type == GpuType.BOOL:
            return GpuNode("const", scalar_type, text="false")
        if scalar_type.scalar == "f32":
            return GpuNode("const", scalar_type, text=GpuLiterals.float_text(0.0))
        return GpuNode("const", scalar_type, text=GpuLiterals.integer_text(0, scalar_type.scalar))

    def convert(self, node: GpuNode, target: GpuType, expression) -> GpuNode | None:
        """An implicit conversion as in a C assignment; scalars convert, nothing else does."""
        if node.type == target:
            return node
        if target == GpuType.BOOL and node.type.is_numeric_scalar:
            return self.to_bool(node, expression)
        if target.is_scalar and node.type.is_scalar:
            if target.is_storage_only and node.type != GpuType.FLOAT:
                node = self.convert(node, GpuType.FLOAT, expression)
            folded = self.fold(node, target)
            if folded is not None:
                return folded
            return GpuNode("convert", target, [node], line=node.line)
        self.error(
            f"cannot convert '{self.catalog.type_name(node.type)}' to '{self.catalog.type_name(target)}'", expression
        )
        return None

    def fold(self, node: GpuNode, target: GpuType) -> GpuNode | None:
        """A literal converted at compile time: integers to integers and to float."""
        if node.op != "const" or node.type.scalar not in ("i32", "u32"):
            return None
        value = GpuLiterals.integer_value(node.text)
        if target.scalar in ("i32", "u32", "i64", "u64", "u8"):
            return GpuNode("const", target, text=GpuLiterals.integer_text(value, target.scalar), line=node.line)
        if target.scalar == "f32":
            return GpuNode("const", target, text=GpuLiterals.float_text(float(value)), line=node.line)
        return None

    def constant(self, node: GpuNode) -> int | None:
        """The value of an integer literal node, through a negation."""
        if node.op == "const" and node.type.is_integer:
            return GpuLiterals.integer_value(node.text)
        if node.op == "unary" and node.text == "neg":
            inner = self.constant(node.children[0])
            return None if inner is None else -inner
        return None

    # ---- expressions ---------------------------------------------------

    def expression(self, expression) -> GpuNode | None:
        construct = self.D14_EXPRESSIONS.get(type(expression))
        if construct is not None:
            self.not_allowed(construct, expression)
            return None
        line = getattr(expression, "line", 0)
        if isinstance(expression, IntLiteral):
            return self.integer_literal(expression)
        if isinstance(expression, FloatLiteral):
            # op "const": text is the canonical literal.
            return GpuNode("const", GpuType.FLOAT, text=GpuLiterals.float_text(expression.value), line=line)
        if isinstance(expression, BoolLiteral):
            return GpuNode("const", GpuType.BOOL, text="true" if expression.value else "false", line=line)
        if isinstance(expression, Identifier):
            return self.identifier(expression)
        if isinstance(expression, UnaryExpr):
            return self.unary(expression)
        if isinstance(expression, BinaryExpr):
            return self.binary(expression)
        if isinstance(expression, TernaryExpr):
            return self.ternary(expression)
        if isinstance(expression, AssignExpr):
            return self.assignment(expression)
        if isinstance(expression, CastExpr):
            return self.cast(expression)
        if isinstance(expression, FieldAccessExpr):
            return self.member(expression)
        if isinstance(expression, IndexExpr):
            return self.subscript(expression)
        if isinstance(expression, CallExpr):
            return self.call(expression)
        if isinstance(expression, SizeofExpr):
            return self.sizeof(expression)
        if isinstance(expression, CommaExpr):
            # op "comma": the children are evaluated in order; the value is the last one's.
            children = [self.discarded(element) for element in expression.elements[:-1]]
            last = self.expression(expression.elements[-1])
            if last is None:
                return None
            return GpuNode("comma", last.type, [*children, last], line=line)
        if isinstance(expression, CompoundLiteral):
            literal_type = self.gpu.value_type(expression.target_type)
            if literal_type is None or literal_type.kind == "atomic":
                self.bad_type(expression.target_type, expression)
                return None
            self.use_value(literal_type, expression)
            return self.braces(expression.initializer, literal_type)
        if isinstance(expression, BraceInitializer):
            self.error("a brace initializer needs a declared type", expression)
            return None
        self.not_allowed("this expression", expression)
        return None

    def integer_literal(self, expression: IntLiteral) -> GpuNode:
        suffix = expression.raw.lower().lstrip("0123456789abcdefx")
        value = expression.value
        if "l" in suffix or value > 0xFFFFFFFF:
            scalar = "u64" if "u" in suffix or value > 0x7FFFFFFFFFFFFFFF else "i64"
        elif "u" in suffix or value > 0x7FFFFFFF:
            scalar = "u32"
        else:
            scalar = "i32"
        gpu_type = GpuType.scalar_of(scalar)
        self.use_value(gpu_type, expression)
        return GpuNode("const", gpu_type, text=GpuLiterals.integer_text(value, scalar), line=expression.line)

    def identifier(self, expression: Identifier) -> GpuNode | None:
        symbol = self.lookup(expression.name)
        line = expression.line
        if symbol is not None:
            kind, index = symbol
            if kind == "local":
                # op "local": index is the local slot. Storage.
                return GpuNode("local", self.info.locals[index][1], index=index, line=line)
            if kind == "param":
                # op "param": index is the parameter. Storage once assigned.
                return GpuNode("param", self.info.params[index][1], index=index, line=line)
            parameter = self.entry.params[index]
            if parameter.role == "input":
                if parameter.uv_shorthand:
                    return GpuNode(
                        "field",
                        GpuType.vector_of("f32", 2),
                        [GpuNode("param", parameter.type, index=parameter.input_index, line=line)],
                        index=1,
                        line=line,
                    )
                return GpuNode("param", parameter.type, index=parameter.input_index, line=line)
            if parameter.role == "specialization":
                return GpuNode("specialization", parameter.type, index=index, line=line)
            if parameter.role == "uniform":
                # op "uniform": index is the entry parameter. Read-only storage.
                return GpuNode("uniform", parameter.type, index=index, line=line)
            # op "binding": a context, resource or shared parameter; only a
            # member access, an index or a method call may consume it.
            return GpuNode("binding", index=index, line=line)
        owners = self.gpu.index.enum_member_owners.get(expression.name, ())
        if len(owners) == 1:
            value = self.gpu.index.enum_constant_values.get((next(iter(owners)), expression.name))
            if value is not None:
                return GpuNode("const", GpuType.INT, text=str(value), line=line)
        declaration = self.gpu.index.global_declarations.get(expression.name)
        declared = getattr(declaration, "type", None)
        initializer = getattr(declaration, "initializer", None)
        if declaration is not None and declared is not None:
            constant_type = self.gpu.value_type(declared)
            if not declared.is_const or initializer is None or constant_type is None:
                self.not_allowed("a global variable", expression)
                return None
            self.use_value(constant_type, expression)
            if isinstance(initializer, BraceInitializer):
                return self.braces(initializer, constant_type)
            value = self.value(initializer)
            return None if value is None else self.convert(value, constant_type, expression)
        if expression.name in self.gpu.index.function_table or expression.name in self.gpu._entry_decls:
            self.not_allowed("an indirect call", expression)
            return None
        self.error(f"'{expression.name}' is not declared", expression)
        return None

    def unary(self, expression: UnaryExpr) -> GpuNode | None:
        op = expression.op
        if op in ("++", "--"):
            # op "incdec": text is "add" or "sub"; flag is set for the
            # prefix form; the child is the storage. Its value is the
            # storage's value after (prefix) or before the step.
            target = self.storage(expression.operand)
            if target is None:
                return None
            if not target.type.is_numeric_scalar or target.type.is_storage_only:
                self.no_operator(op, target.type, None, expression)
                return None
            return GpuNode(
                "incdec",
                target.type,
                [target],
                text="add" if op == "++" else "sub",
                flag=expression.prefix,
                line=expression.line,
            )
        if op in ("&", "*"):
            self.not_allowed("a pointer", expression)
            return None
        operand = self.value(expression.operand)
        if operand is None:
            return None
        if op == "!":
            return GpuNode("unary", GpuType.BOOL, [self.to_bool(operand, expression)], text="not", line=expression.line)
        if operand.type.is_scalar and operand.type.scalar in ("bool", "u8"):
            operand = self.convert(operand, GpuType.INT, expression)
        numeric = operand.type.is_numeric_scalar or operand.type.is_vector
        if op == "+" and numeric:
            return operand
        # op "unary": text is "neg", "not" or "bitnot".
        if op == "-" and numeric:
            return GpuNode("unary", operand.type, [operand], text="neg", line=expression.line)
        if op == "~" and operand.type.is_integer:
            return GpuNode("unary", operand.type, [operand], text="bitnot", line=expression.line)
        self.no_operator(op, operand.type, None, expression)
        return None

    def binary(self, expression: BinaryExpr) -> GpuNode | None:
        op = GpuAnalyzer.BINARY_OPS.get(expression.op)
        if op is None:
            self.not_allowed("this expression", expression)
            return None
        left = self.value(expression.left)
        right = self.value(expression.right)
        if left is None or right is None:
            return None
        if op in ("and", "or"):
            # ops "and", "or": lazy; both children are bool.
            children = [self.to_bool(left, expression.left), self.to_bool(right, expression.right)]
            return GpuNode(op, GpuType.BOOL, children, line=expression.line)
        return self.operate(op, expression.op, left, right, expression)

    def operate(self, op: str, spelling: str, left: GpuNode, right: GpuNode, node) -> GpuNode | None:
        """One binary operator on typed operands (section 2.3, "Operators")."""
        line = getattr(node, "line", 0)
        if left.type.is_scalar and right.type.is_scalar:
            return self.scalar_operate(op, spelling, left, right, node)
        if left.type.is_matrix or right.type.is_matrix:
            return self.matrix_operate(op, spelling, left, right, node)
        vector = left.type if left.type.is_vector else right.type
        if not vector.is_vector:
            self.no_operator(spelling, left.type, right.type, node)
            return None
        # A scalar operand must have exactly the component type; it is splatted.
        for side, operand in (("left", left), ("right", right)):
            if operand.type.is_scalar:
                if operand.type != vector.component:
                    self.no_operator(spelling, left.type, right.type, node)
                    return None
                # op "splat": the child is the scalar.
                splat = GpuNode("splat", vector, [operand], line=operand.line)
                if side == "left":
                    left = splat
                else:
                    right = splat
        if left.type != right.type:
            self.no_operator(spelling, left.type, right.type, node)
            return None
        if op in ("eq", "ne"):
            # op "compare": text is the comparison; the result is bool.
            return GpuNode("compare", GpuType.BOOL, [left, right], text=op, line=line)
        if op in GpuAnalyzer.COMPARISONS or (op in GpuAnalyzer.INTEGER_ONLY and not vector.is_integer):
            self.no_operator(spelling, left.type, right.type, node)
            return None
        # op "binary": text is the IR mnemonic; both children have the result type.
        return GpuNode("binary", vector, [left, right], text=op, line=line)

    def scalar_operate(self, op: str, spelling: str, left: GpuNode, right: GpuNode, node) -> GpuNode | None:
        line = getattr(node, "line", 0)
        if op in ("eq", "ne") and left.type == GpuType.BOOL and right.type == GpuType.BOOL:
            return GpuNode("compare", GpuType.BOOL, [left, right], text=op, line=line)
        if op in ("shl", "shr"):
            common = self.promoted(left.type)
        else:
            common = self.common_type(left.type, right.type)
        if common is None or (op in GpuAnalyzer.INTEGER_ONLY and not common.is_integer):
            self.no_operator(spelling, left.type, right.type, node)
            return None
        if op in ("shl", "shr") and not self.promoted(right.type).is_integer:
            self.no_operator(spelling, left.type, right.type, node)
            return None
        self.use_value(common, node)
        left = self.convert(left, common, node)
        right = self.convert(right, common, node)
        if op in GpuAnalyzer.COMPARISONS:
            return GpuNode("compare", GpuType.BOOL, [left, right], text=op, line=line)
        return GpuNode("binary", common, [left, right], text=op, line=line)

    @staticmethod
    def promoted(gpu_type: GpuType) -> GpuType:
        """C's integer promotion: bool and unsigned char become int."""
        return GpuType.INT if gpu_type.scalar in ("bool", "u8") else gpu_type

    def common_type(self, left: GpuType, right: GpuType) -> GpuType | None:
        """C's usual arithmetic conversions over the GPU scalars."""
        ranks = {"i32": 1, "u32": 2, "i64": 3, "u64": 4, "f32": 5}
        left = self.promoted(left)
        right = self.promoted(right)
        if left.scalar not in ranks or right.scalar not in ranks:
            return None
        return left if ranks[left.scalar] >= ranks[right.scalar] else right

    def matrix_operate(self, op: str, spelling: str, left: GpuNode, right: GpuNode, node) -> GpuNode | None:
        line = getattr(node, "line", 0)
        both = left.type.is_matrix and right.type.is_matrix
        if op in ("add", "sub") and both and left.type == right.type:
            return GpuNode("binary", left.type, [left, right], text=op, line=line)
        if op == "mul":
            if both and left.type == right.type:
                # op "matmul": the linear-algebra product; the type is the result's.
                return GpuNode("matmul", left.type, [left, right], line=line)
            if left.type.is_matrix and right.type == left.type.column:
                return GpuNode("matmul", right.type, [left, right], line=line)
            if right.type.is_matrix and left.type == right.type.column:
                return GpuNode("matmul", left.type, [left, right], line=line)
            # op "scale": the children are the matrix and the float, in that order.
            if left.type.is_matrix and right.type == GpuType.FLOAT:
                return GpuNode("scale", left.type, [left, right], line=line)
            if right.type.is_matrix and left.type == GpuType.FLOAT:
                return GpuNode("scale", right.type, [right, left], line=line)
        self.no_operator(spelling, left.type, right.type, node)
        return None

    def ternary(self, expression: TernaryExpr) -> GpuNode | None:
        """op "ternary": lazy; children are the condition and the two values, of one type."""
        condition = self.condition(expression.condition)
        when_true = self.value(expression.true_expr)
        when_false = self.value(expression.false_expr)
        if when_true is None or when_false is None:
            return None
        if when_true.type != when_false.type:
            common = None
            if when_true.type.is_scalar and when_false.type.is_scalar:
                common = self.common_type(when_true.type, when_false.type)
            if common is None:
                self.no_operator("?:", when_true.type, when_false.type, expression)
                return None
            when_true = self.convert(when_true, common, expression)
            when_false = self.convert(when_false, common, expression)
        return GpuNode("ternary", when_true.type, [condition, when_true, when_false], line=expression.line)

    def cast(self, expression: CastExpr) -> GpuNode | None:
        target = self.gpu.value_type(expression.target_type)
        if target is None or not target.is_scalar:
            if target is None:
                self.bad_type(expression.target_type, expression)
            else:
                self.error(
                    f"a cast converts between GPU scalars, not to '{self.catalog.type_name(target)}'", expression
                )
            return None
        operand = self.value(expression.expr)
        if operand is None:
            return None
        if not operand.type.is_scalar:
            self.error(
                f"cannot convert '{self.catalog.type_name(operand.type)}' to '{self.catalog.type_name(target)}'",
                expression,
            )
            return None
        self.use_value(target, expression)
        converted = self.convert(operand, target, expression)
        if converted is not None and target.is_storage_only:
            return GpuNode("convert", GpuType.FLOAT, [converted], line=expression.line)
        return converted

    def sizeof(self, expression: SizeofExpr) -> GpuNode | None:
        operand = expression.operand
        measured = self.gpu.value_type(operand.type) if isinstance(operand, SizeofType) else None
        if measured is None or measured.kind == "atomic":
            self.not_allowed("sizeof", expression)
            return None
        size, _ = self.gpu.layout.size_align(measured)
        return GpuNode("const", GpuType.UINT, text=GpuLiterals.integer_text(size, "u32"), line=expression.line)

    # ---- storage and assignment ----------------------------------------

    def storage(self, expression) -> GpuNode | None:
        """An expression that must denote assignable storage."""
        node = self.expression(expression)
        if node is None:
            return None
        root = node
        while root.op in ("field", "index", "component"):
            root = root.children[0]
        if root.op == "specialization":
            self.plain_error(
                f"parameter '{self.entry.params[root.index].name}' is a specialization constant and cannot be assigned",
                expression,
            )
            return None
        if root.op == "uniform":
            name = self.entry.params[root.index].name
            self.plain_error(f"parameter '{name}' is a uniform and cannot be assigned", expression)
            return None
        if root.op == "buffer" and self.entry.params[root.index].access == "read":
            name = self.entry.params[root.index].name
            self.plain_error(f"parameter '{name}' is a ReadBuffer and cannot be written", expression)
            return None
        if root.op == "param":
            self.info.written_params.add(root.index)
        elif root.op not in ("local", "buffer", "shared"):
            self.error("this expression cannot be assigned", expression)
            return None
        if node.type.kind == "atomic":
            self.error("an Atomic is written with store()", expression)
            return None
        return node

    def assignment(self, expression: AssignExpr) -> GpuNode | None:
        target = self.storage(expression.target)
        if expression.op == "=":
            if target is None:
                self.expression(expression.value)
                return None
            if isinstance(expression.value, BraceInitializer):
                value = self.braces(expression.value, target.type)
            else:
                value = self.value(expression.value)
                value = None if value is None else self.convert(value, target.type, expression.value)
            if value is None:
                return None
            # op "assign": children are the storage and the value.
            return GpuNode("assign", target.type, [target, value], line=expression.line)
        op = GpuAnalyzer.BINARY_OPS.get(expression.op[:-1])
        value = self.value(expression.value)
        if target is None or value is None or op is None:
            return None
        # A compound assignment computes on the value the storage holds,
        # read once; a "load" child stands for that value.
        current = GpuNode("load", target.type, line=expression.line)
        read = current
        if target.type.is_storage_only:
            read = GpuNode("convert", GpuType.FLOAT, [current], line=expression.line)
        result = self.operate(op, expression.op[:-1], read, value, expression)
        if result is None:
            return None
        result = self.convert(result, target.type, expression) if result.type.is_scalar else result
        if result is None or result.type != target.type:
            if result is not None:
                self.no_operator(expression.op, target.type, value.type, expression)
            return None
        # op "compound": children are the storage and the new value, in
        # which the one "load" node denotes the storage's current value.
        return GpuNode("compound", target.type, [target, result], line=expression.line)

    def braces(self, initializer: BraceInitializer, target: GpuType) -> GpuNode | None:
        """op "construct": one child per component, column, field or element, in order."""
        line = initializer.line
        if target.is_scalar:
            if len(initializer.elements) != 1:
                self.error("a scalar takes one initializer", initializer)
                return None
            value = self.value(initializer.elements[0])
            return None if value is None else self.convert(value, target, initializer)
        if target.kind == "struct":
            info = self.gpu.struct_info(target)
            slots = [member.type for member in info.fields]
        elif target.kind == "array":
            slots = [target.element] * target.length
        elif target.is_vector:
            slots = [target.component] * target.rows
        else:
            slots = [target.column] * target.columns
        values: list[GpuNode | None] = [None] * len(slots)
        position = 0
        for number, element in enumerate(initializer.elements):
            designation = initializer.entries[number] if initializer.entries else None
            if designation is not None and designation.parts:
                part = designation.parts[0]
                if len(designation.parts) != 1:
                    self.error("a GPU initializer designates one field or element at a time", initializer)
                    return None
                if isinstance(part, FieldDesignator) and target.kind == "struct":
                    position = info.field_index(part.field)
                elif isinstance(part, IndexDesignator) and target.kind == "array":
                    constant = self.gpu.constant_integer(part.index)
                    position = -1 if constant is None else constant
                else:
                    position = -1
            if not 0 <= position < len(slots):
                self.error("an initializer does not name a field or element of its type", initializer)
                return None
            if isinstance(element, BraceInitializer):
                item = self.braces(element, slots[position])
            else:
                item = self.value(element)
                item = None if item is None else self.convert(item, slots[position], element)
            if item is None:
                return None
            values[position] = item
            position += 1
        children = [
            value if value is not None else self.zero_value(slot, line)
            for value, slot in zip(values, slots, strict=True)
        ]
        return GpuNode("construct", target, children, line=line)

    def zero_value(self, gpu_type: GpuType, line: int) -> GpuNode:
        """The zero of any GPU value type, as a typed node."""
        if gpu_type.is_scalar:
            node = self.zero(GpuType.FLOAT if gpu_type.is_storage_only else gpu_type)
            node.line = line
            return node if not gpu_type.is_storage_only else GpuNode("convert", gpu_type, [node], line=line)
        if gpu_type.is_vector:
            return GpuNode("splat", gpu_type, [self.zero(gpu_type.component)], line=line)
        if gpu_type.is_matrix:
            return GpuNode(
                "construct",
                gpu_type,
                [self.zero_value(gpu_type.column, line) for _ in range(gpu_type.columns)],
                line=line,
            )
        if gpu_type.kind == "array":
            return GpuNode(
                "construct",
                gpu_type,
                [self.zero_value(gpu_type.element, line) for _ in range(gpu_type.length)],
                line=line,
            )
        members = self.gpu.struct_info(gpu_type).fields
        return GpuNode("construct", gpu_type, [self.zero_value(member.type, line) for member in members], line=line)

    # ---- members and indices -------------------------------------------

    def member(self, expression: FieldAccessExpr) -> GpuNode | None:
        if (
            isinstance(expression.obj, Identifier)
            and not expression.arrow
            and not expression.optional
            and self.lookup(expression.obj.name) is None
        ):
            value = self.gpu.index.enum_constant_values.get((expression.obj.name, expression.field))
            if value is not None:
                return GpuNode("const", GpuType.INT, text=str(value), line=expression.line)
        if expression.arrow:
            self.not_allowed("a pointer", expression)
            return None
        if expression.optional:
            self.not_allowed("a nullable value", expression)
            return None
        target = self.expression(expression.obj)
        if target is None:
            return None
        line = expression.line
        name = expression.field
        if target.op == "binding":
            return self.binding_member(target, name, expression)
        if target.type.is_vector:
            found = self.catalog.swizzle(target.type, name)
            if found is None:
                self.error(f"'{self.catalog.type_name(target.type)}' has no member '{name}'", expression)
                return None
            letters, result = found
            if len(letters) == 1:
                # op "component": index is the component; storage when the child is.
                return GpuNode("component", result, [target], index="xyzw".index(letters), line=line)
            # op "swizzle": text is the letters from xyzw. Never storage.
            return GpuNode("swizzle", result, [target], text=letters, line=line)
        if target.type.kind == "struct":
            info = self.gpu.struct_info(target.type)
            position = info.field_index(name)
            if position < 0:
                self.error(f"'{info.c_name}' has no member '{name}'", expression)
                return None
            # op "field": index is the field; storage when the child is.
            return GpuNode("field", info.fields[position].type, [target], index=position, line=line)
        if target.type.kind == "array" and name == "length":
            return GpuNode("const", GpuType.INT, text=GpuLiterals.integer_text(target.type.length, "i32"), line=line)
        if target.type.is_void:
            self.error("this expression has no value", expression)
        else:
            self.error(f"'{self.catalog.type_name(target.type)}' has no member '{name}'", expression)
        return None

    def binding_member(self, target: GpuNode, name: str, expression) -> GpuNode | None:
        parameter = self.entry.params[target.index]
        line = expression.line
        if parameter.role == "context":
            row = self.catalog.context(parameter.resource)
            member_type = dict(row.members).get(name)
            if member_type is None:
                self.error(f"'{row.name}' has no member '{name}'", expression)
                return None
            # op "context": text is the member of the entry's context type.
            return GpuNode("context", self.catalog.value_type(member_type), text=name, line=line)
        row = self.catalog.resource(parameter.resource)
        member_type = dict(row.members).get(name)
        if member_type is None:
            self.error(f"'{row.name}' has no member '{name}'", expression)
            return None
        if parameter.role == "shared":
            return GpuNode("const", GpuType.INT, text=GpuLiterals.integer_text(parameter.length, "i32"), line=line)
        if parameter.kind == "buffer":
            parameter.length_read = True
            # op "length": index is the buffer's entry parameter.
            return GpuNode("length", GpuType.INT, index=target.index, line=line)
        # op "texture.size": index is the texture's entry parameter; text the member.
        return GpuNode("texture.size", GpuType.INT, index=target.index, text=name, line=line)

    def index_value(self, expression) -> GpuNode | None:
        node = self.value(expression)
        if node is None:
            return None
        if node.type not in (GpuType.INT, GpuType.UINT):
            self.error(f"an index is int or uint, not '{self.catalog.type_name(node.type)}'", expression)
            return None
        return node

    def subscript(self, expression: IndexExpr) -> GpuNode | None:
        target = self.expression(expression.obj)
        position = self.index_value(expression.index)
        if target is None or position is None:
            return None
        line = expression.line
        if target.op == "binding":
            parameter = self.entry.params[target.index]
            if parameter.role == "shared":
                constant = self.constant(position)
                guarded = constant is None or not 0 <= constant < parameter.length
                # op "shared": index is the entry parameter; the child is the
                # element index; flag asks for a bounds guard; extra is the length.
                return GpuNode(
                    "shared",
                    parameter.type,
                    [position],
                    index=target.index,
                    flag=guarded,
                    extra=parameter.length,
                    line=line,
                )
            if parameter.kind != "buffer":
                self.error(f"'{parameter.resource}' cannot be indexed", expression)
                return None
            by_element = position.op == "context" and position.text == "index" and self.entry.context == "ElementIndex"
            if by_element:
                parameter.element_indexed_reads += 1
            else:
                parameter.other_reads += 1
                parameter.guarded = True
            # op "buffer": index is the entry parameter; the child is the
            # element index; flag asks for a bounds guard.
            return GpuNode("buffer", parameter.type, [position], index=target.index, flag=not by_element, line=line)
        if target.type.kind == "array":
            element, extent = target.type.element, target.type.length
        elif target.type.is_vector:
            element, extent = target.type.component, target.type.rows
        elif target.type.is_matrix:
            element, extent = target.type.column, target.type.columns
        else:
            if target.type.is_void:
                self.error("this expression has no value", expression)
            else:
                self.error(f"'{self.catalog.type_name(target.type)}' cannot be indexed", expression)
            return None
        constant = self.constant(position)
        if constant is not None and not 0 <= constant < extent:
            self.error(f"index {constant} is outside the {extent} elements of its operand", expression)
            return None
        # op "index": children are the aggregate and the index; flag asks
        # for a bounds guard; extra is the extent. Storage when the first child is.
        return GpuNode("index", element, [target, position], flag=constant is None, extra=extent, line=line)

    # ---- calls ---------------------------------------------------------

    def arguments(self, call: CallExpr) -> list[GpuNode] | None:
        if any(call.arg_names):
            self.error("named arguments are not available in GPU code", call)
            return None
        values = [self.value(argument) for argument in call.args]
        return None if any(value is None for value in values) else values

    def call(self, call: CallExpr) -> GpuNode | None:
        callee = call.callee
        if isinstance(callee, FieldAccessExpr):
            if isinstance(callee.obj, Identifier) and callee.obj.name == "Math" and callee.field in DSP_MATH_GPU:
                arguments = self.arguments(call)
                if arguments is None:
                    return None
                return self.builtin_call(call, DSP_MATH_GPU[callee.field], arguments)
            return self.member_call(call, callee)
        if not isinstance(callee, Identifier):
            self.not_allowed("an indirect call", call)
            return None
        name = callee.name
        if self.lookup(name) is not None:
            self.not_allowed("an indirect call", call)
            return None
        if name in DSP_CMATH_TO_GPU:
            arguments = self.arguments(call)
            if arguments is None:
                return None
            return self.builtin_call(call, DSP_CMATH_TO_GPU[name], arguments)
        constructed = self.catalog.value_type(name)
        if (constructed is not None and not constructed.is_scalar) or name in ("Float16", "BFloat16"):
            return self.construct(call, constructed)
        if name in self.gpu._entry_decls:
            self.gpu.error(
                f"@gpu function '{name}' cannot be called; dispatch it through GPUCommandBatch or draw it through "
                "GPURenderPass",
                call,
            )
            self.failed = True
            return None
        declaration = self.gpu.index.function_table.get(name)
        if isinstance(declaration, FunctionDecl) and declaration.body is not None:
            return self.helper_call(call, name, declaration)
        arguments = self.arguments(call)
        if arguments is None:
            return None
        if self.catalog.function(name) is not None:
            return self.builtin_call(call, name, arguments)
        if declaration is not None:
            self.plain_error(f"call to '{name}' cannot be compiled for the GPU because it has no body", call)
            return None
        self.error(f"'{name}' is not declared", call)
        return None

    def builtin_call(self, call: CallExpr, name: str, arguments: list[GpuNode]) -> GpuNode | None:
        match = self.catalog.resolve(name, [argument.type for argument in arguments])
        if match is None:
            types = ", ".join(f"'{self.catalog.type_name(argument.type)}'" for argument in arguments)
            self.error(f"no built-in '{name}' takes ({types})", call)
            return None
        row = match.row
        if row.stage == "compute" and not (self.is_entry and self.entry.stage == "compute"):
            self.plain_error("workgroupBarrier and SharedMemory are only available in a compute entry", call)
            return None
        if row.op == "discard":
            if self.is_entry and self.entry.stage != "pixel":
                self.plain_error("discardPixel is only available in a pixel stage", call)
                return None
            self.info.uses_discard = True
            return GpuNode("discard", line=call.line)
        if row.op == "barrier":
            return GpuNode("barrier", line=call.line)
        converted = []
        for argument, expected in zip(arguments, match.params, strict=True):
            if argument.type != expected and expected.is_vector and argument.type == expected.component:
                converted.append(GpuNode("splat", expected, [argument], line=argument.line))
            else:
                converted.append(self.convert(argument, expected, call))
        # A row whose last parameter is a scalar blend factor is formatted
        # through the all-vector row: the factor is splatted.
        if match.signature > 0 and match.params and match.params[0].is_vector and match.params[-1] == GpuType.FLOAT:
            converted[-1] = GpuNode("splat", match.params[0], [converted[-1]], line=call.line)
        return GpuNode(row.op, match.returns, converted, text=name, line=call.line)

    def helper_call(self, call: CallExpr, key: str, declaration) -> GpuNode | None:
        arguments = self.arguments(call)
        name = declaration.name
        reason = ""
        if getattr(declaration, "generic_params", None):
            reason = "it is generic"
        elif declaration.body is None:
            reason = "it has no body"
        else:
            for typed in (declaration.return_type, *(parameter.type for parameter in declaration.params)):
                resolved = self.gpu.resolve_alias(typed)
                if resolved.base == "void" and not resolved.pointer_depth and typed is declaration.return_type:
                    continue
                if self.catalog.resource(resolved.base) is not None or self.catalog.context(resolved.base) is not None:
                    self.plain_error(f"'{resolved.base}' is only allowed as a parameter of an entry point", call)
                    return None
                gpu_type = self.gpu.value_type(typed)
                if gpu_type is None or gpu_type.kind in ("array", "atomic"):
                    if self.gpu.non_gpu_reason(typed) == "double":
                        continue
                    reason = f"its signature uses the non-GPU type '{self.gpu.type_text(typed)}'"
                    break
        if reason:
            self.plain_error(f"call to '{name}' cannot be compiled for the GPU because {reason}", call)
            return None
        helper = self.gpu.helper(key, declaration, self, call)
        if helper is None or arguments is None:
            self.failed = True
            return None
        if len(arguments) != len(helper.params):
            self.error(f"'{name}' expects {len(helper.params)} arguments, got {len(arguments)}", call)
            return None
        converted = [
            self.convert(argument, expected, call)
            for argument, (_, expected) in zip(arguments, helper.params, strict=True)
        ]
        if any(argument is None for argument in converted):
            return None
        if key not in self.info.callees:
            self.info.callees.append(key)
        if helper.uses_discard:
            self.info.uses_discard = True
        # op "call": text is the helper's key; children are the arguments.
        return GpuNode("call", helper.return_type, converted, text=key, line=call.line)

    def member_call(self, call: CallExpr, callee: FieldAccessExpr) -> GpuNode | None:
        target = callee.obj
        if isinstance(target, Identifier) and self.lookup(target.name) is None:
            owner = self.gpu.index.class_table.get(target.name)
            if owner is not None:
                key = GpuAnalyzer.callable_key(target.name, callee.field)
                if key in self.gpu._entry_decls:
                    self.gpu.error(
                        f"@gpu function '{callee.field}' cannot be called; dispatch it through GPUCommandBatch or "
                        "draw it through GPURenderPass",
                        call,
                    )
                    self.failed = True
                    return None
                method = owner.methods.get(callee.field)
                if method is None or method.access != "class":
                    self.plain_error(
                        f"call to '{callee.field}' cannot be compiled for the GPU because it is a method of a class "
                        "instance",
                        call,
                    )
                    return None
                return self.helper_call(call, key, method)
        receiver = self.expression(target)
        if receiver is None:
            return None
        if receiver.op == "binding":
            return self.resource_call(call, receiver, callee.field)
        if receiver.type.kind == "atomic":
            return self.atomic_call(call, receiver, callee.field)
        self.not_allowed("a method call", call)
        return None

    def resource_call(self, call: CallExpr, receiver: GpuNode, name: str) -> GpuNode | None:
        parameter = self.entry.params[receiver.index]
        row = self.catalog.resource(parameter.resource) if parameter.role == "resource" else None
        method = None if row is None else next((item for item in row.methods if item.name == name), None)
        if method is None:
            self.error(f"'{parameter.resource}' has no method '{name}'", call)
            return None
        if method.stages and self.entry.stage not in method.stages:
            self.plain_error(
                "'sample' needs screen-space derivatives and is only available in a pixel stage; use 'sampleLevel'",
                call,
            )
            return None
        if len(call.args) != len(method.params) or any(call.arg_names):
            self.error(f"'{name}' expects {len(method.params)} arguments, got {len(call.args)}", call)
            return None
        texel = GpuType.vector_of(parameter.sample, 4)
        sampler = receiver.index if parameter.kind == "sampled" else -1
        values: list[GpuNode] = []
        for argument, expected_name in zip(call.args, method.params, strict=True):
            if expected_name == "Sampler":
                bound = self.expression(argument)
                is_sampler = (
                    bound is not None and bound.op == "binding" and self.entry.params[bound.index].kind == "sampler"
                )
                if not is_sampler:
                    self.error(f"'{name}' takes a Sampler parameter of the entry point first", argument)
                    return None
                sampler = bound.index
                continue
            if expected_name == "PixelCoordinate":
                bound = self.expression(argument)
                is_pixel = (
                    bound is not None
                    and bound.op == "binding"
                    and self.entry.params[bound.index].role == "context"
                    and self.entry.params[bound.index].resource == "PixelCoordinate"
                )
                if not is_pixel:
                    self.error(f"'{name}' takes a PixelCoordinate parameter of the entry point", argument)
                    return None
                values.append(GpuNode("context", GpuType.INT, text="column", line=argument.line))
                values.append(GpuNode("context", GpuType.INT, text="row", line=argument.line))
                continue
            expected = texel if expected_name == "C" else self.catalog.value_type(expected_name)
            value = self.value(argument)
            value = None if value is None else self.convert(value, expected, argument)
            if value is None:
                return None
            values.append(value)
        returns = texel if method.returns == "C" else self.catalog.value_type(method.returns) or GpuType.VOID
        if method.returns == "void":
            returns = GpuType.VOID
        op_name = "load" if name == "get" else ("store" if name == "put" else name)
        # op "texture": text is "load", "store", "sample" or "sampleLevel";
        # index is the texture's entry parameter and extra the entry
        # parameter that supplies the sampler; children are the arguments.
        return GpuNode("texture", returns, values, index=receiver.index, text=op_name, extra=sampler, line=call.line)

    def atomic_call(self, call: CallExpr, receiver: GpuNode, name: str) -> GpuNode | None:
        if name == "compareExchangeStrong":
            self.plain_error("'compareExchangeStrong' is not available on a GPU Atomic", call)
            return None
        operation = GpuAnalyzer.ATOMIC_METHODS.get(name)
        expected = 0 if name == "load" else 1
        if operation is None or len(call.args) != expected:
            self.error(f"a GPU Atomic has no method '{name}' taking {len(call.args)} arguments", call)
            return None
        scalar = GpuType.scalar_of(receiver.type.scalar)
        children = [receiver]
        if expected:
            value = self.value(call.args[0])
            value = None if value is None else self.convert(value, scalar, call.args[0])
            if value is None:
                return None
            children.append(value)
        # op "atomic": text is "load", "store" or an update operation; the
        # children are the atomic storage and, except for a load, the operand.
        return GpuNode("atomic", GpuType.VOID if name == "store" else scalar, children, text=operation, line=call.line)

    def construct(self, call: CallExpr, target: GpuType | None) -> GpuNode | None:
        """A constructor of section 2.3."""
        arguments = self.arguments(call)
        if arguments is None:
            return None
        line = call.line
        name = call.callee.name
        if target is None or target.is_scalar:
            target = self.catalog.value_type(name)
            if len(arguments) != 1 or not arguments[0].type.is_numeric_scalar:
                self.constructor_error(name, arguments, call)
                return None
            self.use_value(target, call)
            return self.convert(arguments[0], target, call)
        self.use_value(target, call)
        types = [argument.type for argument in arguments]
        if target.is_vector:
            component = target.component
            if len(arguments) == 1 and types[0].is_scalar:
                return GpuNode("splat", target, [self.convert(arguments[0], component, call)], line=line)
            if len(arguments) == 1 and types[0].is_vector and types[0].rows == target.rows:
                if types[0] == target:
                    return arguments[0]
                return GpuNode("convert", target, arguments, line=line)
            if all(item.is_scalar for item in types) and len(arguments) == target.rows:
                children = [self.convert(argument, component, call) for argument in arguments]
                if any(child is None for child in children):
                    return None
                return GpuNode("construct", target, children, line=line)
            pieces = [item.rows if item.is_vector else 1 for item in types]
            concatenation = (
                len(arguments) > 1
                and types[0].is_vector
                and types[0].scalar == target.scalar
                and sum(pieces) == target.rows
                and pieces in ([2, 1], [3, 1], [2, 2], [2, 1, 1])
                and all(item.is_scalar or item.scalar == target.scalar for item in types)
            )
            if concatenation:
                # op "concat": the children are vectors and scalars of the
                # component type whose components, in order, fill the result.
                children = [
                    argument if argument.type.is_vector else self.convert(argument, component, call)
                    for argument in arguments
                ]
                return GpuNode("concat", target, children, line=line)
            self.constructor_error(name, arguments, call)
            return None
        column = target.column
        if len(arguments) == 1 and types[0].is_numeric_scalar:
            # op "diagonal": a matrix with the child on its diagonal.
            return GpuNode("diagonal", target, [self.convert(arguments[0], GpuType.FLOAT, call)], line=line)
        if len(arguments) == 1 and types[0].is_matrix and types[0].columns > target.columns:
            # op "resize": the upper-left part of the child matrix.
            return GpuNode("resize", target, arguments, line=line)
        if len(arguments) == target.columns and all(item == column for item in types):
            return GpuNode("construct", target, arguments, line=line)
        self.constructor_error(name, arguments, call)
        return None

    def constructor_error(self, name: str, arguments: list[GpuNode], call) -> None:
        types = ", ".join(f"'{self.catalog.type_name(argument.type)}'" for argument in arguments)
        self.error(f"no constructor '{name}' takes ({types})", call)


class GpuCallTypes:
    """The built-in types of typed GPU calls and the shader refinement (section 2.10).

    ``GPUComputeShader``, ``GPUVertexShader`` and ``GPUPixelShader`` are the
    types of entry names; ``GPUArguments`` is the argument pack. Each lowers
    to the C type in its ``gpu.toml`` row. ``GPURenderPipeline<V, P>`` is a
    shader refinement of the Library.GPU class of that name: two entry names
    as type arguments, checked by ``GpuTypedCalls`` and erased in C.
    """

    SHADER_RECORD: ClassVar[str] = "BtrcGpuShaderDescriptor"
    ARGUMENTS_RECORD: ClassVar[str] = "BtrcGpuArguments"
    ARGUMENTS: ClassVar[str] = "GPUArguments"

    @staticmethod
    def _plain(type_expr) -> bool:
        return bool(
            type_expr is not None
            and not type_expr.generic_args
            and not type_expr.pointer_depth
            and not type_expr.is_array
            and not type_expr.is_nullable
        )

    @classmethod
    def call_type(cls, type_expr):
        """The ``call_types`` row a plain type names, or None."""
        if not cls._plain(type_expr):
            return None
        return GpuCatalog.shared().call_type(type_expr.base)

    @classmethod
    def shader_stage(cls, type_expr) -> str:
        """The entry stage a shader type names, or ""."""
        row = cls.call_type(type_expr)
        return row.stage if row is not None else ""

    @classmethod
    def is_arguments(cls, type_expr) -> bool:
        return cls._plain(type_expr) and type_expr.base == cls.ARGUMENTS

    @staticmethod
    def render_pipeline() -> str:
        return GpuCatalog.shared().typed_call_name("render_pipeline")

    @classmethod
    def is_refinement(cls, type_expr, class_table) -> bool:
        """A type argument list on the non-generic GPURenderPipeline class."""
        if type_expr is None or type_expr.base != cls.render_pipeline() or not type_expr.generic_args:
            return False
        declaration = class_table.get(type_expr.base)
        return declaration is not None and not declaration.generic_params

    @staticmethod
    def refinement_names(type_expr) -> tuple[str, str] | None:
        """The vertex and pixel entry names a well-formed refinement spells."""
        arguments = type_expr.generic_args
        if len(arguments) != 2 or any(
            argument.generic_args or argument.pointer_depth or argument.is_array or argument.is_nullable
            for argument in arguments
        ):
            return None
        return arguments[0].base, arguments[1].base

    @classmethod
    def refined(cls, type_expr, vertex: str, pixel: str):
        return replace(type_expr, generic_args=[TypeExpr(base=vertex), TypeExpr(base=pixel)])

    @staticmethod
    def erased(type_expr):
        """The plain class type a refinement lowers to."""
        return replace(type_expr, generic_args=[])

    @classmethod
    def refinement_compatible(cls, target, source, class_table) -> bool | None:
        """A refined type converts to the plain type and to an identical refinement only.

        None when neither type is a refinement.
        """
        target_refined = cls.is_refinement(target, class_table)
        source_refined = cls.is_refinement(source, class_table)
        if not (target_refined or source_refined):
            return None
        if target.base != source.base or target.pointer_depth != source.pointer_depth:
            return False
        if not target_refined:
            return True
        if not source_refined:
            return False
        return cls.refinement_names(target) == cls.refinement_names(source) is not None

    @classmethod
    def c_record_compatible(cls, target, source) -> bool:
        """A shader value is the driver's descriptor pointer, and a pack the driver's record.

        This is the one conversion out of the call types, for Library.GPU's
        binding of btrc_gpu_driver.h: ``GPUComputeShader`` to ``const
        BtrcGpuShaderDescriptor*`` and ``GPUArguments*`` to ``const
        BtrcGpuArguments*``.
        """
        if source is None or target is None or source.generic_args or source.is_array or source.is_nullable:
            return False
        row = GpuCatalog.shared().call_type(source.base)
        if row is None or target.generic_args or target.is_array:
            return False
        record = row.c.removeprefix("const ").removesuffix("*")
        depth = source.pointer_depth + (1 if row.c.endswith("*") else 0)
        return target.base == record and target.pointer_depth == depth


@dataclass(frozen=True)
class GpuBoundArgument:
    """One binding argument of a typed GPU call and the parameters it binds.

    ``form`` is "uniform", "buffer" (a ``GPUBuffer<T>``), "erased" (an
    ``IGPUBuffer``, element size checked at run time), "texture", "sampled"
    (a texture that also supplies its sampler) or "sampler". ``targets`` are
    (stage position, entry parameter) pairs: position 0 is the compute or
    vertex entry, 1 the pixel entry. ``parameter_type`` is the type Stage 4
    evaluates the argument as.
    """

    position: int
    form: str
    parameter_type: TypeExpr
    targets: tuple[tuple[int, GpuParameter], ...]
    element_size: int = 0


@dataclass(frozen=True)
class GpuTypedCallPlan:
    """How Stage 4 packs one typed GPU call into its ``GPUArguments`` (section 4.3)."""

    entries: tuple[GpuEntryInfo, ...]
    # The call arguments before the binding arguments.
    declared: int
    bindings: tuple[GpuBoundArgument, ...]

    @property
    def binds_resources(self) -> bool:
        """Whether the pack calls a binding's driver* methods, which can raise."""
        return any(binding.form != "uniform" for binding in self.bindings)


@dataclass
class GpuPendingCall:
    """A typed GPU call seen by ordinary analysis, checked once the entries are classified."""

    call: CallExpr
    form: str
    shader: object
    shader_type: TypeExpr | None
    declared: int
    arguments: list
    argument_types: list
    source_file: str | None


class GpuTypedCalls:
    """Typed GPU calls and shader refinements (section 2.10): D23 and D25 to D29.

    Ordinary analysis records each typed call and each refinement where it
    meets it; ``finish`` checks them once ``GpuAnalyzer`` has classified the
    entries, and leaves one ``GpuTypedCallPlan`` per valid call for Stage 4.
    """

    CONSTRUCTION: ClassVar[str] = (
        "'GPUArguments' cannot be constructed; a typed GPU call builds it from its GPU arguments"
    )
    # The run-time check of an IGPUBuffer bound to a buffer parameter (section 2.10).
    ELEMENT_SIZE: ClassVar[str] = "GPU argument '{parameter}' of '{entry}' needs elements of {size} bytes"

    def __init__(self, gpu: GpuAnalyzer) -> None:
        self.gpu = gpu
        self.session = gpu.session
        self.index = gpu.index
        self.catalog = gpu.catalog
        self._calls: dict[int, GpuPendingCall] = {}
        self._refinements: dict[int, tuple[TypeExpr, str | None]] = {}
        self._pairings: dict[int, tuple[object, str, str, str | None]] = {}
        self.plans: dict[int, GpuTypedCallPlan] = {}

    @property
    def types(self):
        return self.gpu.values.types

    # ---- entry names ---------------------------------------------------

    def entry_key(self, expression) -> str | None:
        """The key of the entry point an expression names, or None.

        A name is a free function's identifier or ``Class.method`` for a
        static method; a local of the same name hides the function.
        """
        if isinstance(expression, Identifier):
            if self.session.scope.lookup(expression.name) is not None:
                return None
            declaration = self.index.function_table.get(expression.name)
            if isinstance(declaration, FunctionDecl) and declaration.gpu is not None:
                return expression.name
            return None
        if isinstance(expression, FieldAccessExpr) and isinstance(expression.obj, Identifier):
            if self.session.scope.lookup(expression.obj.name) is not None:
                return None
            class_info = self.index.class_table.get(expression.obj.name)
            method = class_info.methods.get(expression.field) if class_info is not None else None
            if isinstance(method, MethodDecl) and method.gpu is not None and method.access == "class":
                return GpuAnalyzer.callable_key(expression.obj.name, expression.field)
        return None

    def entry_value_type(self, expression) -> TypeExpr | None:
        """The shader type of an entry name used as a value."""
        key = self.entry_key(expression)
        if key is None:
            return None
        owner, _, name = key.rpartition(".")
        declaration = self.index.class_table[owner].methods[name] if owner else self.index.function_table[name]
        return TypeExpr(base=self.catalog.shader_type_for_stage(declaration.gpu.kind))

    def _declared_stage(self, name: str) -> str:
        declaration = self.index.function_table.get(name)
        if isinstance(declaration, FunctionDecl) and declaration.gpu is not None:
            return declaration.gpu.kind
        return ""

    # ---- recording during ordinary analysis ----------------------------

    @staticmethod
    def is_typed_callee(params) -> bool:
        return bool(params) and GpuCallTypes.is_arguments(params[-1].type)

    def is_forwarding(self, params, args, argument_types) -> bool:
        """A call that passes a GPUArguments value on: not a typed call."""
        return len(args) == len(params) and GpuCallTypes.is_arguments(argument_types[-1])

    def shader_parameter(self, params) -> tuple[int, str]:
        """The position and form ("compute" or "render") of the callee's shader parameter."""
        for position, parameter in enumerate(params[:-1]):
            stage = GpuCallTypes.shader_stage(parameter.type)
            if stage in ("compute", "stage"):
                return position, stage
            if parameter.type is not None and parameter.type.base == GpuCallTypes.render_pipeline():
                return position, "render"
        return -1, ""

    def record_call(self, call, callee: str, params, argument_types) -> None:
        """Record one typed GPU call; its declared arguments were checked by the caller."""
        if id(call) in self._calls:
            return
        position, form = self.shader_parameter(params)
        declared = len(params) - 1
        if not form:
            self.session.error(
                f"'{callee}' declares GPUArguments but neither a GPUComputeShader nor a GPURenderPipeline parameter",
                call.line,
                call.col,
            )
            return
        shader = call.args[position] if position < len(call.args) else None
        self._calls[id(call)] = GpuPendingCall(
            call=call,
            form=form,
            shader=shader,
            shader_type=argument_types[position] if position < len(argument_types) else None,
            declared=declared,
            arguments=list(call.args[declared:]),
            argument_types=list(argument_types[declared:]),
            source_file=self.session.current_source_file,
        )

    def record_refinement(self, type_expr) -> None:
        """Record a written ``GPURenderPipeline<V, P>`` for checking.

        A refinement a call's result type took (``refined_result``) has
        unpositioned arguments; its pairing is checked at that call.
        """
        if all(not argument.line for argument in type_expr.generic_args):
            return
        self._refinements.setdefault(id(type_expr), (type_expr, self.session.current_source_file))

    def refined_result(self, call, result, argument_types):
        """The refined type of a call returning GPURenderPipeline that names a vertex and a pixel shader."""
        if result is None or result.base != GpuCallTypes.render_pipeline() or result.generic_args:
            return result
        if result.base not in self.index.class_table or self.index.class_table[result.base].generic_params:
            return result
        vertex = pixel = None
        for argument, argument_type in zip(call.args, argument_types, strict=False):
            stage = GpuCallTypes.shader_stage(argument_type)
            if stage not in ("vertex", "pixel") or not isinstance(argument, Identifier):
                continue
            if self._declared_stage(argument.name) != stage or self.session.scope.lookup(argument.name) is not None:
                continue
            if stage == "vertex" and vertex is None:
                vertex = argument.name
            elif stage == "pixel" and pixel is None:
                pixel = argument.name
        if vertex is None or pixel is None:
            return result
        self._pairings.setdefault(id(call), (call, vertex, pixel, self.session.current_source_file))
        return GpuCallTypes.refined(result, vertex, pixel)

    # ---- checks once the entries are classified ------------------------

    def finish(self) -> None:
        for type_expr, source_file in self._refinements.values():
            with self.session.source(source_file):
                self._check_refinement(type_expr)
        for call, vertex, pixel, source_file in self._pairings.values():
            with self.session.source(source_file):
                self._check_pairing(call, vertex, pixel)
        for pending in self._calls.values():
            with self.session.source(pending.source_file):
                plan = self._check_call(pending)
            if plan is not None:
                self.plans[id(pending.call)] = plan
        self.gpu.program.typed_calls = self.plans

    def _entry(self, key: str) -> GpuEntryInfo | None:
        return self.gpu.program.entry(key)

    def _check_refinement(self, type_expr) -> None:
        names = GpuCallTypes.refinement_names(type_expr)
        if names is None or self._declared_stage(names[0]) != "vertex" or self._declared_stage(names[1]) != "pixel":
            self.gpu.error(
                f"'{self.types.format_source_type(type_expr)}' must name a '@gpu(vertex)' function and a '@gpu(pixel)' "
                "function",
                type_expr,
            )
            return
        self._check_pairing(type_expr, names[0], names[1])

    def _check_pairing(self, node, vertex_name: str, pixel_name: str) -> bool:
        """D23: a pipeline's two stages share one interface struct."""
        vertex = self._entry(vertex_name)
        pixel = self._entry(pixel_name)
        if vertex is None or pixel is None or not vertex.interface_struct or not pixel.interface_struct:
            return False
        if vertex.interface_struct == pixel.interface_struct:
            return True
        self.gpu.error(
            f"vertex shader '{vertex_name}' returns '{vertex.interface_struct}' but pixel shader '{pixel_name}' "
            f"takes '{pixel.interface_struct}'; a pipeline's stages must share one interface struct",
            node,
        )
        return False

    def _check_call(self, pending: GpuPendingCall) -> GpuTypedCallPlan | None:
        if pending.form in ("compute", "stage"):
            key = self.entry_key(pending.shader) if pending.shader is not None else None
            entry = self._entry(key) if key is not None else None
            if entry is None or entry.stage != pending.form:
                noun = "kernel" if pending.form == "compute" else "stage"
                self.gpu.error(
                    f"the {noun} of a typed GPU call must be the name of a '@gpu({pending.form})' function",
                    pending.shader if pending.shader is not None else pending.call,
                )
                return None
            if not entry.valid:
                return None
            entries = (entry,)
            title = entry.name
            parameters = [(0, parameter, ((0, parameter),)) for parameter in entry.bindings()]
        else:
            shader_type = pending.shader_type
            refined = shader_type is not None and GpuCallTypes.is_refinement(shader_type, self.index.class_table)
            names = GpuCallTypes.refinement_names(shader_type) if refined else None
            if names is None:
                self.gpu.error(
                    "the shaders of this pipeline are not known here; declare it as "
                    "'GPURenderPipeline<vertexFunction, pixelFunction>'",
                    pending.shader if pending.shader is not None else pending.call,
                )
                return None
            vertex = self._entry(names[0])
            pixel = self._entry(names[1])
            if vertex is None or pixel is None or not vertex.valid or not pixel.valid:
                return None
            entries = (vertex, pixel)
            title = self.types.format_source_type(shader_type)
            parameters = self._render_parameters(vertex, pixel, pending.shader or pending.call)
            if parameters is None:
                return None
        names = ", ".join(parameter.name for _, parameter, _ in parameters)
        if len(pending.arguments) != len(parameters):
            self.gpu.error(
                f"'{title}' expects {len(parameters)} GPU arguments ({names}), got {len(pending.arguments)}",
                pending.call,
            )
            return None
        bindings = []
        valid = True
        for number, ((stage, parameter, targets), argument, argument_type) in enumerate(
            zip(parameters, pending.arguments, pending.argument_types, strict=True), start=1
        ):
            bound = self._match_binding(entries[stage], number, parameter, targets, argument, argument_type, pending)
            if bound is None:
                valid = False
                continue
            bindings.append(bound)
        if not valid or not self._check_aliasing(entries[0], parameters, pending):
            return None
        return GpuTypedCallPlan(entries=entries, declared=pending.declared, bindings=tuple(bindings))

    def _render_parameters(self, vertex: GpuEntryInfo, pixel: GpuEntryInfo, node):
        """V's binding parameters in order, then P's whose names V lacks (D27).

        Each is (stage position, parameter, targets): a parameter both stages
        declare is bound once and targets both.
        """
        pixel_by_name = {parameter.name: parameter for parameter in pixel.bindings()}
        parameters = []
        for parameter in vertex.bindings():
            shared = pixel_by_name.get(parameter.name)
            targets = ((0, parameter),) if shared is None else ((0, parameter), (1, shared))
            parameters.append((0, parameter, targets))
        by_name = {parameter.name: parameter for parameter in vertex.bindings()}
        for parameter in pixel.bindings():
            shared = by_name.get(parameter.name)
            if shared is None:
                parameters.append((1, parameter, ((1, parameter),)))
                continue
            if self._written_type(shared) != self._written_type(parameter):
                self.gpu.error(
                    f"parameter '{parameter.name}' has type '{self._written_type(shared)}' in vertex shader "
                    f"'{vertex.name}' and '{self._written_type(parameter)}' in pixel shader '{pixel.name}'; "
                    "a parameter shared by both stages must have one type",
                    node,
                )
                return None
        return parameters

    def _written_type(self, parameter: GpuParameter) -> str:
        return parameter.type_text

    def _declared_type(self, entry: GpuEntryInfo, parameter: GpuParameter) -> TypeExpr:
        for declared in entry.declaration.params:
            if declared.name == parameter.name:
                return declared.type
        raise AssertionError(f"entry '{entry.name}' has no parameter '{parameter.name}'")

    def _match_binding(
        self, entry, number, parameter, targets, argument, argument_type, pending
    ) -> GpuBoundArgument | None:
        """Match one binding argument against its parameter (the table of section 2.10)."""
        declared = self._declared_type(entry, parameter)
        if parameter.role in ("uniform", "specialization"):
            if argument_type is None or self.types.types_compatible(declared, argument_type):
                return GpuBoundArgument(number - 1 + pending.declared, "uniform", declared, targets)
            self._mismatch(entry, number, parameter, self.types.format_source_type(declared), argument_type, argument)
            return None
        row = self.catalog.resource(parameter.resource)
        if parameter.kind == "buffer":
            element_text = self.gpu.type_text(self.gpu.resolve_alias(declared).generic_args[0])
            expected = f"{row.binds}<{element_text}>"
            canonical = self.types.canonical_type(argument_type) if argument_type is not None else None
            if canonical is not None and canonical.base == row.binds and len(canonical.generic_args) == 1:
                element = self.gpu.value_type(canonical.generic_args[0], allow_atomic=True)
                # An Atomic<T> buffer element has the layout of T, so a GPUBuffer<T> binds it.
                atomic_base = GpuType.scalar_of(parameter.type.scalar) if parameter.type.kind == "atomic" else None
                if (
                    element is not None
                    and element in (parameter.type, atomic_base)
                    and not canonical.is_nullable
                    and not canonical.is_array
                ):
                    return GpuBoundArgument(number - 1 + pending.declared, "buffer", argument_type, targets)
            erased = TypeExpr(base=self.catalog.typed_call_name("erased_buffer"), pointer_depth=1)
            if (
                canonical is not None
                and erased.base in self.index.interface_table
                and canonical.base != row.binds
                and self.types.types_compatible(erased, argument_type)
            ):
                size = self.gpu.layout.size_align(parameter.type)[0]
                return GpuBoundArgument(number - 1 + pending.declared, "erased", erased, targets, size)
            self._mismatch(entry, number, parameter, expected, argument_type, argument)
            return None
        expected = TypeExpr(base=row.binds, pointer_depth=1)
        if argument_type is not None and row.binds in self.index.class_table:
            canonical = self.types.canonical_type(argument_type)
            if (
                canonical is not None
                and not canonical.is_nullable
                and self.types.types_compatible(expected, argument_type)
            ):
                form = {"sampled": "sampled", "sampler": "sampler"}.get(parameter.kind, "texture")
                return GpuBoundArgument(number - 1 + pending.declared, form, argument_type, targets)
        self._mismatch(entry, number, parameter, row.binds, argument_type, argument)
        return None

    def _mismatch(self, entry, number, parameter, expected: str, argument_type, argument) -> None:
        actual = self.types.format_source_type(argument_type) if argument_type is not None else "unknown"
        self.gpu.error(
            f"GPU argument {number} of '{entry.name}' ('{parameter.name}') must be '{expected}', got '{actual}'",
            argument,
        )

    @staticmethod
    def storage_text(expression) -> str:
        """The spelling of a local or field argument, or "" for any other expression (D29)."""
        if isinstance(expression, Identifier):
            return expression.name
        if isinstance(expression, SelfExpr):
            return "self"
        if isinstance(expression, FieldAccessExpr):
            receiver = GpuTypedCalls.storage_text(expression.obj)
            return f"{receiver}.{expression.field}" if receiver else ""
        return ""

    def _check_aliasing(self, entry: GpuEntryInfo, parameters, pending: GpuPendingCall) -> bool:
        """D29: one local or field bound to a ReadWriteBuffer and to another parameter."""
        spelled = [self.storage_text(argument) for argument in pending.arguments]
        for later, (_, parameter, _) in enumerate(parameters):
            if not spelled[later] or parameter.role != "resource":
                continue
            for earlier in range(later):
                other = parameters[earlier][1]
                if spelled[earlier] != spelled[later] or other.role != "resource":
                    continue
                writable = [
                    candidate
                    for candidate in (other, parameter)
                    if candidate.kind == "buffer" and candidate.access == "readwrite"
                ]
                if not writable:
                    continue
                first = writable[0]
                second = parameter if first is other else other
                self.gpu.error(
                    f"'{spelled[later]}' is bound to ReadWriteBuffer '{first.name}' and to '{second.name}' of "
                    f"'{entry.name}' in one call",
                    pending.arguments[later],
                )
                return False
        return True
