"""Complete typed intermediate-representation model for the Python compiler."""

from __future__ import annotations

import copy
import dataclasses
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from operator import attrgetter
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from ..runtime.generated import GeneratedRuntimeHelperRow


# Pre-compiled child accessors per dataclass type (in reverse field order so
# stack-pushing yields declared pre-order), or None for non-dataclass types.
# Value is ``(arity, getter)`` where arity is 0 (leaf), 1 (single field), or 2 (multi).
_TRAVERSAL_ACCESSORS: dict[type, tuple[int, object] | None] = {}
_SCALAR_TYPES = frozenset({str, int, bool, float, bytes, type(None)})
# Field annotations whose values hold no dataclass at any depth. A walk
# yields nothing beneath such a field, so the accessor leaves it out rather
# than fetch and test its value at every node.
SCALAR_FIELD_ANNOTATIONS = frozenset(
    {
        "str",
        "bool",
        "int",
        "float",
        "str | None",
        "int | None",
        "bool | None",
        "list[int]",
        "list[str]",
        "set[str]",
        "frozenset[str]",
        "dict[str, str]",
        "tuple[str, ...]",
        "tuple[int, int, int]",
        "tuple[tuple[str, int], ...]",
        "list[str] | None",
        "tuple[str, ...] | None",
    }
)
_SEQUENCE_CONTAINERS = (list, tuple)
_UNORDERED_CONTAINERS = (set, frozenset)


class IRNode:
    """Base for typed IR values with one owned acyclic tree traversal."""

    def walk(self) -> Iterator[object]:
        yield from self.walk_value(self)

    @classmethod
    def walk_value(cls, value: object) -> Iterator[object]:
        """Pre-order over dataclass values, fields in declared order, through
        dict values and sequence items. Iterative: the recursive generator
        forwarded every node through every enclosing frame, which made the
        optimizer's many whole-module walks the slowest thing in the compiler."""
        if value is None or type(value) in _SCALAR_TYPES:
            return
        # Children go on the stack unfiltered, in reverse, so the pop order is
        # the declared pre-order; a scalar child is dropped when popped.
        stack = [value]
        pop = stack.pop
        append = stack.append
        extend = stack.extend
        accessors_get = _TRAVERSAL_ACCESSORS.get
        scalars = _SCALAR_TYPES
        sentinel = _SEQUENCE_CONTAINERS
        while stack:
            value = pop()
            value_type = type(value)
            if value_type in scalars:
                continue
            accessor = accessors_get(value_type, sentinel)
            if accessor is sentinel:
                if dataclasses.is_dataclass(value):
                    names = tuple(
                        node_field.name
                        for node_field in dataclasses.fields(value)
                        if node_field.metadata.get("ir_traverse", True)
                        and not (isinstance(node_field.type, str) and node_field.type in SCALAR_FIELD_ANNOTATIONS)
                    )
                    if not names:
                        accessor = (0, None)
                    elif len(names) == 1:
                        accessor = (1, attrgetter(names[0]))
                    else:
                        accessor = (2, attrgetter(*reversed(names)))
                else:
                    accessor = None
                _TRAVERSAL_ACCESSORS[value_type] = accessor
            if accessor is not None:
                yield value
                arity, getter = accessor
                if arity == 2:
                    extend(getter(value))
                elif arity == 1:
                    append(getter(value))
            elif value_type is list or value_type is tuple:
                extend(reversed(value))
            elif value_type is dict:
                extend(reversed(tuple(value.values())))
            elif isinstance(value, dict):
                extend(reversed(list(value.values())))
            elif isinstance(value, _SEQUENCE_CONTAINERS):
                extend(reversed(value))
            elif isinstance(value, _UNORDERED_CONTAINERS):
                extend(reversed(list(value)))


@dataclass(frozen=True)
class CType(IRNode):
    """Fully-resolved C type string (e.g., ``int`` or ``btrc_List_int*``)."""

    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("CType.text must be a string")
        if not self.text:
            raise ValueError("CType.text must not be empty")
        if self.text != self.text.strip():
            raise ValueError("CType.text must not have surrounding whitespace")
        if any(character in self.text for character in "\0\r\n;{}"):
            raise ValueError("CType.text must be one declaration-free line")

    @staticmethod
    def qualify_volatile_object(c_type: str, is_volatile: bool) -> str:
        """Qualify the declared object, rather than a pointer's pointee."""
        if not is_volatile:
            return c_type
        return f"{c_type} volatile" if c_type.endswith("*") else f"volatile {c_type}"

    def __str__(self) -> str:
        return self.text


@dataclass
class IRExpr(IRNode):
    """Base for IR expressions and their automatic-storage provenance."""

    def direct_storage_root(self) -> str | None:
        """Return the automatic object changed by an lvalue, never its pointee."""
        if isinstance(self, IRVar):
            return self.name
        if isinstance(self, IRFieldAccess):
            return None if self.arrow or not isinstance(self.obj, IRExpr) else self.obj.direct_storage_root()
        if isinstance(self, (IRIndex, IRDeref)) and self.storage_root_known:
            return self.storage_root or None
        if isinstance(self, IRIndex) and isinstance(self.obj, IRExpr):
            return self.obj.direct_storage_root()
        return None

    def array_storage_root_value(self) -> str | None:
        """Return the original automatic root carried by an array value."""
        if isinstance(self, (IRVar, IRFieldAccess)) and self.array_storage_known:
            return self.array_storage_root or None
        return self.direct_storage_root()

    def record_array_stabilization(self, source: object, semantic_type: object | None) -> IRExpr:
        """Carry array storage identity across one operand temporary."""
        if semantic_type is not None and getattr(semantic_type, "is_array", False):
            self.array_storage_known = True
            self.array_storage_root = (source.array_storage_root_value() if isinstance(source, IRExpr) else None) or ""
        return self

    def record_index_storage(self, receiver_type: object | None) -> IRExpr:
        """Annotate a source index with its semantic array-vs-pointer identity."""
        self.storage_root_known = True
        if receiver_type is not None and getattr(receiver_type, "is_array", False):
            self.storage_root = (self.obj.array_storage_root_value() if isinstance(self.obj, IRExpr) else None) or ""
        return self

    def record_array_projection(self, result_type: object | None) -> IRExpr:
        """Annotate an array-valued field with its enclosing automatic root."""
        if result_type is not None and getattr(result_type, "is_array", False):
            self.array_storage_known = True
            self.array_storage_root = self.direct_storage_root() or ""
        return self

    def record_array_value(self, result_type: object | None) -> IRExpr:
        """Annotate a bare array-valued binding before C array-to-pointer decay."""
        if result_type is not None and getattr(result_type, "is_array", False):
            self.array_storage_known = True
            self.array_storage_root = self.direct_storage_root() or ""
        return self


@dataclass
class IRLiteral(IRExpr):
    """C literal text (e.g., ``42``, ``"hello"``, or ``NULL``)."""

    text: str = ""


@dataclass
class IRVar(IRExpr):
    """Variable reference by C name."""

    name: str = ""
    array_storage_root: str = ""
    array_storage_known: bool = False


@dataclass
class IRFunctionRef(IRExpr):
    """Reference to a C function symbol used as a first-class value."""

    name: str = ""


@dataclass
class IRBinOp(IRExpr):
    """Binary operator."""

    left: IRExpr = None
    op: str = ""
    right: IRExpr = None


@dataclass
class IRCommaExpr(IRExpr):
    """A left-to-right sequence of C expressions, yielding the final value."""

    expressions: list[IRExpr] = field(default_factory=list)


@dataclass
class IRUnaryOp(IRExpr):
    """Unary operator."""

    op: str = ""
    operand: IRExpr = None
    prefix: bool = True


@dataclass
class IRCall(IRExpr):
    """Function call."""

    callee: str | IRExpr = ""
    args: list[IRExpr] = field(default_factory=list)
    helper_ref: str = ""
    realtime_provenance: str = ""
    never_returns: bool = False
    # Error-return lowering: the label the guard after this call's statement
    # jumps to; "" for a call with no guard. The emitter ignores it.
    unwind: str = ""


@dataclass
class IRCxxNew(IRExpr):
    """Construct a native C++ value; the surrounding adapter owns exception policy."""

    value_type: CType
    args: list[IRExpr] = field(default_factory=list)


@dataclass
class IRObjectiveCMessage(IRExpr):
    """A receiver and selector dispatched by the Objective-C compiler."""

    receiver: IRExpr
    selector: str
    args: list[IRExpr] = field(default_factory=list)

    def validate(self) -> None:
        if (
            not isinstance(self.receiver, IRExpr)
            or not isinstance(self.args, list)
            or any(not isinstance(argument, IRExpr) for argument in self.args)
        ):
            raise TypeError("Objective-C message requires an expression receiver and arguments")
        self.validate_selector(self.selector, len(self.args))

    @staticmethod
    def validate_selector(selector: str, arity: int) -> None:
        if not isinstance(selector, str):
            raise TypeError("Objective-C selector requires str")
        pieces = selector.split(":")
        if arity:
            if pieces[-1] or len(pieces) != arity + 1:
                raise ValueError("Objective-C selector does not match argument count")
            pieces.pop()
        elif len(pieces) != 1:
            raise ValueError("Objective-C selector does not match argument count")
        if any(not piece.isascii() or not piece.isidentifier() for piece in pieces):
            raise ValueError("Objective-C selector requires identifier components")


@dataclass
class IRObjectiveCSelector(IRExpr):
    """A checked native selector value, never a provider-owned runtime string."""

    selector: str

    def validate(self) -> None:
        if not isinstance(self.selector, str):
            raise TypeError("Objective-C selector requires str")
        IRObjectiveCMessage.validate_selector(self.selector, self.selector.count(":"))


@dataclass
class IRObjectiveCBlock(IRExpr):
    """A typed native block literal; capture/lifetime policy belongs to lowering."""

    return_type: CType
    params: list[IRParam]
    body: IRBlock

    def validate(self) -> None:
        if not isinstance(self.return_type, CType) or not isinstance(self.body, IRBlock):
            raise TypeError("Objective-C block requires a return CType and IRBlock body")
        if not isinstance(self.params, list) or any(not isinstance(param, IRParam) for param in self.params):
            raise TypeError("Objective-C block requires IRParam parameters")
        names = set()
        for param in self.params:
            if not isinstance(param.c_type, CType) or param.c_type.text == "void":
                raise TypeError("Objective-C block parameter requires a non-void CType")
            if not isinstance(param.name, str) or not param.name.isascii() or not param.name.isidentifier():
                raise ValueError("Objective-C block parameter requires an identifier")
            if param.name in names:
                raise ValueError("Objective-C block parameters require distinct names")
            names.add(param.name)


@dataclass
class IRFieldAccess(IRExpr):
    """Struct field access (``.`` or ``->``)."""

    obj: IRExpr = None
    field: str = ""
    arrow: bool = False
    array_storage_root: str = ""
    array_storage_known: bool = False
    # A bit-field member (C2/r12): never addressable, so the verifier refuses
    # an address rooted at it after optimization.
    bit_field: bool = False


@dataclass
class IRCast(IRExpr):
    """C type cast."""

    target_type: CType
    expr: IRExpr
    bridge: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.target_type, CType):
            raise TypeError("IRCast.target_type must be CType")
        if not isinstance(self.expr, IRExpr):
            raise TypeError("IRCast.expr must be IRExpr")
        if self.bridge not in ("", "borrow", "retain", "transfer"):
            raise ValueError("unsupported Objective-C bridge ownership")


@dataclass
class IRTernary(IRExpr):
    """Ternary expression."""

    condition: IRExpr = None
    true_expr: IRExpr = None
    false_expr: IRExpr = None


@dataclass
class IRSizeof(IRExpr):
    """Sizeof expression."""

    operand: CType | IRExpr

    def __post_init__(self) -> None:
        if not isinstance(self.operand, (CType, IRExpr)):
            raise TypeError("IRSizeof.operand must be CType or IRExpr")


@dataclass
class IRInitializerList(IRExpr):
    """Positional C initializer list used in declaration contexts."""

    elements: list[IRExpr] = field(default_factory=list)


@dataclass
class IRCompoundLiteral(IRExpr):
    """Typed C compound literal with field initializers.

    An entry named ``""`` is positional (array and scalar literals); its value
    may be an :class:`IRDesignation`.
    """

    c_type: CType = None
    fields: list[tuple[str, IRExpr]] = field(default_factory=list)


@dataclass
class IRDesignation(IRExpr):
    """One designated initializer, ``.field = value`` or ``[index] = value``.

    Lowering normalizes a designator chain to one step, so exactly one of
    ``field`` and ``index`` (a folded :class:`IRLiteral`) is set. It appears
    only as an :class:`IRInitializerList` element or as the value of a
    positional :class:`IRCompoundLiteral` entry.
    """

    field: str = ""
    index: IRExpr = None
    value: IRExpr = None


@dataclass
class IRIndex(IRExpr):
    """Array or pointer indexing."""

    obj: IRExpr = None
    index: IRExpr = None
    storage_root: str = ""
    storage_root_known: bool = False


@dataclass
class IRAddressOf(IRExpr):
    """Address-of operator."""

    expr: IRExpr = None
    source_expression: bool = False


@dataclass
class IRDeref(IRExpr):
    """Dereference operator."""

    expr: IRExpr = None
    storage_root: str = ""
    storage_root_known: bool = False


@dataclass
class IRStmtExpr(IRExpr):
    """Hoistable declarations followed by an expression-local result.

    ``stmts`` must contain only uninitialized or literal-zero-initialized
    declarations. Runtime work belongs in ``result`` (normally an
    :class:`IRCommaExpr`) so control-sensitive evaluation is preserved.
    """

    stmts: list = field(default_factory=list)
    result: IRExpr = None


@dataclass
class IRStructForward(IRNode):
    """A ``typedef struct Name Name`` (or ``union``) declaration."""

    name: str
    is_union: bool = False


@dataclass
class IRFunctionPointerTypedef(IRNode):
    """A named C function-pointer type."""

    name: str
    return_type: CType
    param_types: list[CType] = field(default_factory=list)


@dataclass
class IRFunctionDecl(IRNode):
    """A function prototype with explicit storage metadata."""

    name: str
    return_type: CType
    params: list[IRParam] = field(default_factory=list)
    is_static: bool = False
    c_linkage: bool = False
    # Solved in Stage 5: an error can leave this function.
    may_throw: bool = False


@dataclass(frozen=True)
class IRInclude(IRNode):
    """A system ``<header>`` or local ``"header"`` include."""

    header: str
    is_system: bool = True

    @staticmethod
    def _contains_c11_trigraph(value: str) -> bool:
        suffixes = "=/'()!<>-"
        return any(value[index : index + 2] == "??" and value[index + 2] in suffixes for index in range(len(value) - 2))

    def __post_init__(self) -> None:
        if not isinstance(self.header, str):
            raise TypeError("IRInclude.header must be a string")
        if not isinstance(self.is_system, bool):
            raise TypeError("IRInclude.is_system must be a bool")
        has_control = any(ord(char) < 0x20 or ord(char) == 0x7F for char in self.header)
        if (
            not self.header
            or has_control
            or any(char in self.header for char in '<>"')
            or self._contains_c11_trigraph(self.header)
        ):
            raise ValueError(f"invalid structured include: {self.header!r}")


@dataclass
class IRMacroDef(IRNode):
    """An object-like or function-like preprocessor macro."""

    name: str
    params: list[str] | None = None
    replacement: str = ""

    @staticmethod
    def _is_c_identifier(value: object) -> bool:
        return (
            isinstance(value, str)
            and value.isascii()
            and bool(value)
            and (value[0].isalpha() or value[0] == "_")
            and all(char.isalnum() or char == "_" for char in value[1:])
        )

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not isinstance(self.name, str):
            raise TypeError("IRMacroDef.name must be a string")
        if not self._is_c_identifier(self.name):
            raise ValueError(f"invalid macro name: {self.name!r}")
        if self.params is not None:
            if not isinstance(self.params, list):
                raise TypeError("IRMacroDef.params must be a list or None")
            if any(
                not self._is_c_identifier(param) and not (param == "..." and index == len(self.params) - 1)
                for index, param in enumerate(self.params)
            ):
                raise ValueError("invalid macro parameter")
            if len(self.params) != len(set(self.params)):
                raise ValueError("duplicate macro parameter")
        if not isinstance(self.replacement, str):
            raise TypeError("IRMacroDef.replacement must be a string")
        if any(char in self.replacement for char in "\0\r\n"):
            raise ValueError("macro replacement must fit on one source line")
        if self.replacement.endswith("\\"):
            raise ValueError("multi-line macros are unsupported")


@dataclass
class IRMacroUndef(IRNode):
    """A source ``#undef NAME``, emitted in hoisted source order."""

    name: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not IRMacroDef._is_c_identifier(self.name):
            raise ValueError(f"invalid macro name: {self.name!r}")


@dataclass
class IRStructField(IRNode):
    """A field in a C struct or union.

    At most one of ``array_size``, ``is_unsized_array`` (a flexible array
    member, ``T name[];``), ``bit_width`` (a folded bit-field width,
    ``T name : w;``) and ``record_fields`` (an anonymous member: an unnamed
    field whose ``c_type`` is the keyword ``struct`` or ``union`` and whose
    untagged record's members are emitted inline) is set; IRVerifier checks
    the shape. The members sit on the field itself rather than in an
    ``IRStructDef``, so a record and its fields never retain each other.
    """

    c_type: CType
    name: str
    array_size: IRExpr = None
    is_volatile: bool = False
    effective_is_volatile: bool = False
    record_fields: list[IRStructField] | None = None
    is_unsized_array: bool = False
    bit_width: int | None = None


@dataclass
class IRStructDef(IRNode):
    """A C struct or union definition."""

    name: str
    fields: list[IRStructField] = field(default_factory=list)
    pack_alignment: int | None = None
    is_union: bool = False
    is_gpu_uniform_block: bool = False


@dataclass
class IRObjectiveCMethod(IRNode):
    """Native method ABI and body, never a free C function declaration."""

    selector: str
    return_type: CType
    params: list[IRParam]
    body: IRBlock
    is_class_method: bool = False

    def validate(self) -> None:
        if not isinstance(self.return_type, CType) or not isinstance(self.body, IRBlock):
            raise TypeError("Objective-C method requires a return CType and IRBlock body")
        if not isinstance(self.is_class_method, bool):
            raise TypeError("Objective-C class-method flag requires bool")
        if not isinstance(self.params, list) or any(not isinstance(param, IRParam) for param in self.params):
            raise TypeError("Objective-C method requires IRParam parameters")
        names = set()
        for param in self.params:
            if not isinstance(param.c_type, CType) or param.c_type.text == "void":
                raise TypeError("Objective-C method parameter requires a non-void CType")
            if not isinstance(param.name, str) or not param.name.isascii() or not param.name.isidentifier():
                raise ValueError("Objective-C method parameter requires an identifier")
            if param.name in names or param.name in {"self", "_cmd"}:
                raise ValueError("Objective-C method parameters require distinct non-reserved names")
            names.add(param.name)
        IRObjectiveCMessage.validate_selector(self.selector, len(self.params))


@dataclass
class IRObjectiveCClass(IRNode):
    """A compiler-generated native implementation with SDK-owned superclass ABI."""

    name: str
    superclass: str
    fields: list[IRStructField] = field(default_factory=list)
    methods: list[IRObjectiveCMethod] = field(default_factory=list)
    protocols: list[str] = field(default_factory=list)

    def validate(self) -> None:
        for name in (self.name, self.superclass):
            if not isinstance(name, str) or not name.isascii() or not name.isidentifier():
                raise ValueError("Objective-C class requires identifier names")
        if self.name == self.superclass:
            raise ValueError("Objective-C class cannot inherit itself")
        if not isinstance(self.protocols, list):
            raise TypeError("Objective-C class requires a protocol list")
        protocols = set()
        for protocol in self.protocols:
            if not isinstance(protocol, str) or not protocol.isascii() or not protocol.isidentifier():
                raise ValueError("Objective-C protocol requires an identifier")
            if protocol in protocols:
                raise ValueError("Objective-C protocols require distinct names")
            protocols.add(protocol)
        if not isinstance(self.fields, list) or any(not isinstance(value, IRStructField) for value in self.fields):
            raise TypeError("Objective-C class requires typed fields")
        names = set()
        for value in self.fields:
            if not isinstance(value.c_type, CType) or value.c_type.text == "void":
                raise TypeError("Objective-C field requires a non-void CType")
            if not isinstance(value.name, str) or not value.name.isascii() or not value.name.isidentifier():
                raise ValueError("Objective-C field requires an identifier")
            if value.name in names or value.name in {"self", "_cmd", "isa"}:
                raise ValueError("Objective-C fields require distinct non-reserved names")
            if (
                value.array_size is not None
                or value.is_unsized_array
                or value.bit_width is not None
                or value.record_fields is not None
            ):
                raise ValueError("Objective-C adapter array fields require a fixed native layout")
            names.add(value.name)
        if not isinstance(self.methods, list) or any(
            not isinstance(value, IRObjectiveCMethod) for value in self.methods
        ):
            raise TypeError("Objective-C class requires typed methods")
        selectors = set()
        for method in self.methods:
            method.validate()
            key = (method.is_class_method, method.selector)
            if key in selectors:
                raise ValueError("Objective-C class contains a duplicate method")
            selectors.add(key)


@dataclass
class IRTypedefDef(IRNode):
    """A named alias for a resolved C type."""

    target_type: CType
    name: str
    is_volatile: bool = False
    array_size: IRExpr | None = None


@dataclass
class IRStaticAssert(IRNode):
    """A C11 ``_Static_assert`` on the layout of one record (gpu-native.md 2.6).

    ``measure`` is ``size`` (``sizeof``), ``align`` (``_Alignof``) or
    ``offset`` (``offsetof`` of ``member``); the assertion is that the
    measure equals ``value``. ``record`` is the C type spelled in the
    assertion, ``Name`` for a source struct and ``struct Name`` for a
    compiler-made uniform block. The C emitter writes the assertions of a
    record directly after its definition.
    """

    record: CType
    measure: str
    value: int
    message: str
    member: str = ""

    MEASURES: ClassVar[frozenset[str]] = frozenset({"size", "align", "offset"})

    def __post_init__(self) -> None:
        if not isinstance(self.record, CType):
            raise TypeError("IRStaticAssert.record must be a CType")
        if self.measure not in self.MEASURES:
            raise ValueError(f"IRStaticAssert.measure must be size, align or offset, got {self.measure!r}")
        if (self.measure == "offset") != bool(self.member):
            raise ValueError("IRStaticAssert.member is set exactly for an offset assertion")
        if not isinstance(self.value, int) or isinstance(self.value, bool) or self.value < 0:
            raise ValueError("IRStaticAssert.value must be a non-negative int")
        if not isinstance(self.message, str) or any(character in self.message for character in '"\\\0\r\n'):
            raise ValueError("IRStaticAssert.message must be plain one-line text")

    @property
    def record_name(self) -> str:
        """The struct tag the assertion measures."""
        return self.record.text.removeprefix("struct ")


@dataclass
class IRGpuDescriptor(IRNode):
    """The C facts of one entry point's ``BtrcGpuShaderDescriptor`` beyond its IRGpuEntry (gpu-native.md 4.3).

    Stage 4 makes one for each entry the unit defines. ``entry`` is the
    IRGpuEntry's ``c_name``. The three lists run parallel to the entry's
    ``resources``: the source parameter name of each binding (``uniforms``
    for the uniform block), the byte offset in the uniform block of the
    buffer's length word or -1, and the element stride of a buffer or the
    byte size of the uniform block (0 for a texture or sampler).
    ``attribute_names`` are the source names of a vertex entry's attribute
    fields, parallel to its inputs. The C emitter formats this record and
    the entry, and asks GpuShaderEmitters for the payloads.
    """

    entry: str
    binding_names: list[str] = field(default_factory=list)
    length_offsets: list[int] = field(default_factory=list)
    element_sizes: list[int] = field(default_factory=list)
    uniform_size: int = 0
    attribute_names: list[str] = field(default_factory=list)
    element_byte_size: int = 0


@dataclass
class IRTaggedUnionVariant(IRNode):
    """One payload variant in a tagged-union definition."""

    name: str
    fields: list[IRStructField] = field(default_factory=list)


@dataclass
class IRTaggedUnionDef(IRNode):
    """A named struct containing a tag and optional variant payload union."""

    name: str
    tag_type: CType
    variants: list[IRTaggedUnionVariant] = field(default_factory=list)


@dataclass
class IRGlobalDecl(IRNode):
    """A typed file-scope variable declaration."""

    c_type: CType
    name: str
    init: IRExpr = None
    array_size: IRExpr = None
    is_unsized_array: bool = False
    is_static: bool = True
    is_extern: bool = False
    is_volatile: bool = False
    effective_is_volatile: bool = False


@dataclass
class IRHelperDecl(IRNode):
    """A runtime helper with its source and dependency metadata."""

    category: str
    name: str
    c_source: str
    depends_on: list[str] = field(default_factory=list)
    required_headers: list[str] = field(default_factory=list)

    @classmethod
    def from_runtime(
        cls,
        definition: GeneratedRuntimeHelperRow,
    ) -> IRHelperDecl:
        """Project one generated runtime definition into structured IR."""

        return cls(
            category=definition.category,
            name=definition.name,
            c_source=definition.c_source,
            depends_on=list(definition.depends_on),
            required_headers=list(definition.required_headers),
        )


@dataclass
class IREnumValue(IRNode):
    """A value in a C enum."""

    name: str
    value: IRExpr | None = None


@dataclass
class IREnumDef(IRNode):
    """A named C enum typedef, or an anonymous C enum declaration."""

    name: str | None
    values: list[IREnumValue] = field(default_factory=list)


@dataclass
class IRStmt(IRNode):
    """Base for IR statements."""


@dataclass
class IRParam(IRNode):
    """A C function parameter."""

    c_type: CType
    name: str
    is_volatile: bool = False
    effective_is_volatile: bool = False
    is_register: bool = False


@dataclass
class IRFunctionDef(IRNode):
    """C function definition."""

    name: str
    return_type: CType
    params: list[IRParam] = field(default_factory=list)
    body: IRBlock = None
    is_static: bool = False
    archive_export: bool = False
    is_realtime: bool = False
    c_linkage: bool = False
    source_file: str = ""  # the .btrc module this came from; "" for synthesized code
    # Error-return lowering (docs/design/error-return-exceptions.md, section
    # 2.3). Stage 4 sets every field but may_throw, which Stage 5 solves.
    # role: what the function is to the error protocol, one of ROLES.
    role: str = ""
    # On an interface implementation thunk: the dispatcher it implements.
    implements: str = ""
    # The frame-exit label, where an error leaves the function.
    error_exit: str = ""
    # The local that holds the thread record's address: the function loads it
    # once at entry and every guard reads error_pending through it.
    error_state: str = ""
    may_throw: bool = False

    ROLES: ClassVar[frozenset[str]] = frozenset(
        {
            "",
            "program_entry",
            "foreign_entry",
            "native_adapter",
            "destructor_hook",
            "destroy",
            "visit",
            "interface_dispatch",
        }
    )


@dataclass
class IRBlock(IRStmt):
    """A block of IR statements, optionally nested as a lexical scope."""

    stmts: list[IRStmt] = field(default_factory=list)


@dataclass
class IRObjectiveCAutoreleasePool(IRStmt):
    """An adapter-local pool; exception boundaries must be nested inside it."""

    body: IRBlock


@dataclass
class IRObjectiveCExceptionBoundary(IRStmt):
    """Contain any foreign exception; the failure block returns an ABI status."""

    body: IRBlock
    failure: IRBlock


@dataclass
class IRCxxDelete(IRStmt):
    value: IRExpr


@dataclass
class IRCxxExceptionBoundary(IRStmt):
    """No native C++ exception may cross the generated C ABI boundary."""

    body: IRBlock
    failure: IRBlock
    allocation_failure: IRBlock | None = None


@dataclass
class IRLineMarker(IRStmt):
    """A ``#line N "file"`` directive (emitted only under --debug).

    Re-points the C compiler's notion of the current source location at the
    originating .btrc file/line, so the generated binary's DWARF references btrc
    source directly — giving native breakpoints and step locations in .btrc."""

    file: str = ""
    line: int = 0


@dataclass
class IRVarDecl(IRStmt):
    """Local variable declaration: `type name [= init];`"""

    c_type: CType
    name: str
    init: IRExpr = None
    array_size: IRExpr = None
    is_unsized_array: bool = False
    is_volatile: bool = False
    is_static: bool = False
    is_extern: bool = False
    is_cycle_return_temp: bool = False
    effective_is_volatile: bool = False
    is_register: bool = False
    # The native adapter owns this slot from its declaration onward.
    native_slot: bool = False


@dataclass
class IRAssign(IRStmt):
    """Assignment: `target = value;`"""

    target: IRExpr = None
    value: IRExpr = None


@dataclass
class IRReturn(IRStmt):
    """Return statement."""

    value: IRExpr = None


@dataclass
class IRIf(IRStmt):
    """If/else (structured)."""

    condition: IRExpr = None
    then_block: IRBlock = None
    else_block: IRBlock = None  # None for no-else


@dataclass
class IRWhile(IRStmt):
    """While loop."""

    condition: IRExpr = None
    body: IRBlock = None


@dataclass
class IRDoWhile(IRStmt):
    """Do-while loop."""

    body: IRBlock = None
    condition: IRExpr = None


@dataclass
class IRFor(IRStmt):
    """C-style for loop: `for (init; cond; update) { body }`"""

    init: IRStmt = None  # var decl or expr stmt (None for empty init)
    condition: IRExpr = None  # loop condition (None for infinite loop)
    update: IRExpr = None  # update expression (None for no update)
    body: IRBlock = None
    realtime_bounded: bool = False


@dataclass
class IRSwitch(IRStmt):
    """Switch/case statement."""

    value: IRExpr = None
    cases: list[IRCase] = field(default_factory=list)
    can_fall_through: bool = True


@dataclass
class IRCase(IRNode):
    """A case clause in a switch."""

    value: IRExpr = None  # None for default
    body: list[IRStmt] = field(default_factory=list)
    falls_through: bool = False


@dataclass
class IRExprStmt(IRStmt):
    """Expression as statement."""

    expr: IRExpr = None


@dataclass
class IRGoto(IRStmt):
    name: str = ""


@dataclass
class IRLabel(IRStmt):
    name: str = ""
    falls_through: bool = False


@dataclass
class IRBreak(IRStmt):
    """Break statement."""


@dataclass
class IRContinue(IRStmt):
    """Continue statement."""


# ----------------------------------------------------------------------
# IRGpuModule: the backend-neutral GPU IR (docs/design/gpu-native.md).
#
# Stage 4 builds one IRGpuModule per translation unit and Stage 6 formats it:
# an emitter reads these records and decides nothing. A function body is a
# flat instruction list. Every instruction result is a single-assignment
# value, source locals are explicit slots read and written through
# references, and control flow is structured regions whose labels are
# assigned here, so no emitter numbers a block or builds a graph.
#
# The string enum values are the spellings of the canonical dump, which both
# compilers print byte for byte.
# ----------------------------------------------------------------------


class IRGpuStage(Enum):
    COMPUTE = "compute"
    VERTEX = "vertex"
    PIXEL = "pixel"
    POINTWISE = "pointwise"
    ELEMENT = "element"


class IRGpuScalar(Enum):
    BOOL = "bool"
    UINT8 = "u8"
    INT = "i32"
    UINT = "u32"
    INT64 = "i64"
    UINT64 = "u64"
    FLOAT = "f32"
    FLOAT16 = "f16"
    BFLOAT16 = "bf16"


class IRGpuTypeKind(Enum):
    VOID = "void"
    SCALAR = "scalar"
    VECTOR = "vector"
    MATRIX = "matrix"
    ARRAY = "array"
    STRUCT = "struct"
    ATOMIC = "atomic"


class IRGpuResourceKind(Enum):
    """Numbered as BtrcGpuBindingKind in btrc_gpu_driver.h."""

    UNIFORM_BLOCK = 1
    BUFFER = 2
    TEXTURE = 3
    STORAGE_TEXTURE = 4
    SAMPLED_TEXTURE = 5
    SAMPLER = 6


class IRGpuAccess(Enum):
    """Numbered as BtrcGpuAccess in btrc_gpu_driver.h."""

    READ = 1
    WRITE = 2
    READ_WRITE = 3


class IRGpuDispatchShape(Enum):
    """Numbered as BtrcGpuDispatchShape in btrc_gpu_driver.h."""

    ELEMENTS = 1
    PIXELS = 2
    GROUPS = 3


class IRGpuInterfaceRole(Enum):
    POSITION = "position"
    VARYING = "varying"
    FLAT = "flat"
    ATTRIBUTE = "attribute"
    COLOR = "color"


class IRGpuOp(Enum):
    # Values and references.
    CONST = "const"
    PARAM = "param"
    INPUT = "input"
    REF_LOCAL = "ref.local"
    REF_UNIFORM = "ref.uniform"
    REF_BUFFER = "ref.buffer"
    REF_SHARED = "ref.shared"
    REF_FIELD = "ref.field"
    REF_INDEX = "ref.index"
    REF_COMPONENT = "ref.component"
    LOAD = "load"
    STORE = "store"
    # Operators. Both operands of a binary operator have the same type:
    # Stage 4 inserted every conversion and splat.
    NEG = "neg"
    NOT = "not"
    BIT_NOT = "bitnot"
    ADD = "add"
    SUB = "sub"
    MUL = "mul"
    DIV = "div"
    REM = "rem"
    BIT_AND = "bitand"
    BIT_OR = "bitor"
    BIT_XOR = "bitxor"
    SHL = "shl"
    SHR = "shr"
    LOGICAL_AND = "and"
    LOGICAL_OR = "or"
    EQ = "eq"
    NE = "ne"
    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"
    MAT_MUL = "matmul"
    SELECT = "select"
    CONVERT = "convert"
    BITCAST = "bitcast"
    SPLAT = "splat"
    CONSTRUCT = "construct"
    EXTRACT = "extract"
    SWIZZLE = "swizzle"
    CALL = "call"
    BUILTIN = "builtin"
    # Resources.
    TEXTURE_SIZE = "texture.size"
    TEXTURE_LOAD = "texture.load"
    TEXTURE_STORE = "texture.store"
    TEXTURE_SAMPLE = "texture.sample"
    TEXTURE_SAMPLE_LEVEL = "texture.samplelevel"
    ATOMIC_LOAD = "atomic.load"
    ATOMIC_STORE = "atomic.store"
    ATOMIC_UPDATE = "atomic.update"
    BARRIER = "barrier"
    # Structured control flow.
    IF = "if"
    ELSE = "else"
    END_IF = "endif"
    LOOP = "loop"
    END_LOOP = "endloop"
    BREAK = "break"
    CONTINUE = "continue"
    SWITCH = "switch"
    CASE = "case"
    DEFAULT = "default"
    END_SWITCH = "endswitch"
    SWITCH_BREAK = "switchbreak"
    RETURN = "return"
    DISCARD = "discard"
    SPECIALIZATION = "specialization"


@dataclass(frozen=True)
class IRGpuType(IRNode):
    """One GPU value type. Equal types compare equal.

    ``rows`` is a vector's width or a matrix's row count, ``columns`` a
    matrix's column count, ``element`` and ``length`` an array's, ``struct_name``
    the name of an IRGpuStruct of the same module.
    """

    kind: IRGpuTypeKind = IRGpuTypeKind.VOID
    scalar: IRGpuScalar | None = None
    rows: int = 0
    columns: int = 0
    element: IRGpuType | None = None
    length: int = 0
    struct_name: str = ""


@dataclass
class IRGpuField(IRNode):
    name: str = ""
    type: IRGpuType = None
    offset: int = 0
    size: int = 0
    align: int = 0


@dataclass
class IRGpuStruct(IRNode):
    """A value struct with its canonical layout: the layout of its C11 twin."""

    name: str = ""
    fields: list[IRGpuField] = field(default_factory=list)
    size: int = 0
    align: int = 0
    # The C struct this layout must equal, or "" for a compiler-made block.
    c_name: str = ""


@dataclass
class IRGpuResource(IRNode):
    """One binding slot of one entry point."""

    name: str = ""
    slot: int = 0
    kind: IRGpuResourceKind = IRGpuResourceKind.BUFFER
    access: IRGpuAccess = IRGpuAccess.READ
    # Buffer element type, or the uniform block's struct type.
    element: IRGpuType | None = None
    # Textures: 1 = 2D, 2 = 2D array, 3 = 3D; the component type a load or
    # sample yields; the BtrcGpuFormat of a storage texture, 0 when unstated.
    dimension: int = 0
    sample_type: IRGpuScalar | None = None
    format: int = 0
    # Every index into the buffer is ElementIndex.index, so no guard was
    # lowered and the dispatch checks the buffer's length instead.
    element_indexed: bool = False


@dataclass
class IRGpuSharedMemory(IRNode):
    """A ``SharedMemory<T, N>`` parameter: one array per workgroup."""

    name: str = ""
    element: IRGpuType = None
    length: int = 0


@dataclass
class IRGpuInterfaceField(IRNode):
    """One field of a stage's input or output struct and where it travels."""

    name: str = ""
    type: IRGpuType = None
    role: IRGpuInterfaceRole = IRGpuInterfaceRole.VARYING
    # Varying, attribute or color-target number; 0 for the position.
    location: int = 0
    # Index of the field in its struct.
    field_index: int = 0
    # Attributes only: the vertex buffer and the byte offset inside its element.
    buffer: int = 0
    offset: int = 0


@dataclass
class IRGpuVertexBuffer(IRNode):
    struct_name: str = ""
    stride: int = 0
    per_instance: bool = False


@dataclass
class IRGpuSlot(IRNode):
    """A named, typed parameter or local of a GPU function."""

    name: str = ""
    type: IRGpuType = None


@dataclass
class IRGpuInstruction(IRNode):
    """One instruction. Which fields an opcode reads is fixed by its row in
    the opcode table of docs/design/gpu-native.md; the rest keep defaults."""

    op: IRGpuOp = IRGpuOp.CONST
    # The value this instruction defines, numbered from 1 per function; 0
    # when it defines none.
    result: int = 0
    type: IRGpuType | None = None
    operands: list[int] = field(default_factory=list)
    # A slot, field, component, resource, function or reachability number.
    index: int = -1
    # A literal, built-in name, swizzle, input name or case list.
    text: str = ""
    # Block labels this region owns, numbered from 1 per function.
    labels: list[int] = field(default_factory=list)
    # Source line, for diagnostics a backend reports; 0 when synthesized.
    line: int = 0


@dataclass
class IRGpuFunction(IRNode):
    name: str = ""
    return_type: IRGpuType = None
    params: list[IRGpuSlot] = field(default_factory=list)
    locals: list[IRGpuSlot] = field(default_factory=list)
    instructions: list[IRGpuInstruction] = field(default_factory=list)
    # The largest value and label numbers the body uses.
    value_count: int = 0
    label_count: int = 0


@dataclass
class IRGpuEntry(IRNode):
    """One ``@gpu`` entry point and everything an emitter needs to format it."""

    name: str = ""
    # The C identifier of its BtrcGpuShaderDescriptor and the entry symbol
    # every payload exports.
    c_name: str = ""
    symbol: str = ""
    stage: IRGpuStage = IRGpuStage.COMPUTE
    # Index of the entry's function, then the helpers it reaches (callees
    # first) and the structs it uses (members first), as module indices.
    function_index: int = 0
    functions: list[int] = field(default_factory=list)
    structs: list[int] = field(default_factory=list)
    # Name of the uniform block's IRGpuStruct, or "" when the entry has none.
    uniform_struct: str = ""
    resources: list[IRGpuResource] = field(default_factory=list)
    shared: list[IRGpuSharedMemory] = field(default_factory=list)
    # Compute.
    dispatch_shape: IRGpuDispatchShape | None = None
    workgroup_size: tuple[int, int, int] = (1, 1, 1)
    # Vertex and pixel.
    inputs: list[IRGpuInterfaceField] = field(default_factory=list)
    outputs: list[IRGpuInterfaceField] = field(default_factory=list)
    vertex_buffers: list[IRGpuVertexBuffer] = field(default_factory=list)
    interface_hash: int = 0
    # BtrcGpuFeature mask.
    required_features: int = 0
    specializations: list[IRGpuSlot] = field(default_factory=list)


@dataclass
class IRGpuModule(IRNode):
    structs: list[IRGpuStruct] = field(default_factory=list)
    functions: list[IRGpuFunction] = field(default_factory=list)
    entries: list[IRGpuEntry] = field(default_factory=list)


class IRGpuModuleRenderer:
    """Print an IRGpuModule in the canonical form both compilers share.

    The text is the whole of ``--emit-gpu-ir``, is embedded in the two C IR
    dumps, and is what an entry's interface hash is computed over.
    """

    _RESOURCE_KINDS: ClassVar[dict[IRGpuResourceKind, str]] = {
        IRGpuResourceKind.UNIFORM_BLOCK: "uniform",
        IRGpuResourceKind.BUFFER: "buffer",
        IRGpuResourceKind.TEXTURE: "texture",
        IRGpuResourceKind.STORAGE_TEXTURE: "storage",
        IRGpuResourceKind.SAMPLED_TEXTURE: "sampled",
        IRGpuResourceKind.SAMPLER: "sampler",
    }
    _ACCESSES: ClassVar[dict[IRGpuAccess, str]] = {
        IRGpuAccess.READ: "read",
        IRGpuAccess.WRITE: "write",
        IRGpuAccess.READ_WRITE: "readwrite",
    }
    _SHAPES: ClassVar[dict[IRGpuDispatchShape, str]] = {
        IRGpuDispatchShape.ELEMENTS: "elements",
        IRGpuDispatchShape.PIXELS: "pixels",
        IRGpuDispatchShape.GROUPS: "groups",
    }
    _OPENERS: ClassVar[frozenset[IRGpuOp]] = frozenset({IRGpuOp.IF, IRGpuOp.LOOP, IRGpuOp.SWITCH})
    _CLOSERS: ClassVar[frozenset[IRGpuOp]] = frozenset({IRGpuOp.END_IF, IRGpuOp.END_LOOP, IRGpuOp.END_SWITCH})
    _DIVIDERS: ClassVar[frozenset[IRGpuOp]] = frozenset({IRGpuOp.ELSE, IRGpuOp.CASE, IRGpuOp.DEFAULT})

    @classmethod
    def type_text(cls, gpu_type: IRGpuType | None) -> str:
        if gpu_type is None:
            return "-"
        kind = gpu_type.kind
        if kind == IRGpuTypeKind.VOID:
            return "void"
        if kind == IRGpuTypeKind.SCALAR:
            return gpu_type.scalar.value
        if kind == IRGpuTypeKind.VECTOR:
            return f"{gpu_type.scalar.value}x{gpu_type.rows}"
        if kind == IRGpuTypeKind.MATRIX:
            return f"{gpu_type.scalar.value}x{gpu_type.columns}x{gpu_type.rows}"
        if kind == IRGpuTypeKind.ARRAY:
            return f"[{cls.type_text(gpu_type.element)};{gpu_type.length}]"
        if kind == IRGpuTypeKind.STRUCT:
            return f"struct.{gpu_type.struct_name}"
        return f"atomic.{gpu_type.scalar.value}"

    @classmethod
    def struct_lines(cls, struct: IRGpuStruct) -> list[str]:
        head = f"struct {struct.name} size={struct.size} align={struct.align}"
        if struct.c_name:
            head += f" c={struct.c_name}"
        lines = [head]
        lines.extend(
            f"  field {member.name} {cls.type_text(member.type)} offset={member.offset} size={member.size} "
            f"align={member.align}"
            for member in struct.fields
        )
        return lines

    @classmethod
    def instruction_text(cls, instruction: IRGpuInstruction) -> str:
        text = f"%{instruction.result} = " if instruction.result else ""
        text += instruction.op.value
        if instruction.type is not None:
            text += " " + cls.type_text(instruction.type)
        text += "".join(f" %{operand}" for operand in instruction.operands)
        if instruction.index != -1:
            text += f" #{instruction.index}"
        if instruction.text:
            text += f' "{instruction.text}"'
        if instruction.labels:
            text += " ^" + ",".join(str(label) for label in instruction.labels)
        if instruction.line:
            text += f" @{instruction.line}"
        return text

    @classmethod
    def function_lines(cls, index: int, function: IRGpuFunction) -> list[str]:
        params = ", ".join(f"{cls.type_text(slot.type)} {slot.name}" for slot in function.params)
        lines = [
            f"function {index} {function.name}({params}) -> {cls.type_text(function.return_type)} "
            f"values={function.value_count} labels={function.label_count}"
        ]
        lines.extend(
            f"  local {number} {slot.name} {cls.type_text(slot.type)}" for number, slot in enumerate(function.locals)
        )
        depth = 0
        for instruction in function.instructions:
            if instruction.op in cls._CLOSERS:
                depth -= 1
            shift = depth - 1 if instruction.op in cls._DIVIDERS else depth
            lines.append("  " + "  " * shift + cls.instruction_text(instruction))
            if instruction.op in cls._OPENERS:
                depth += 1
        return lines

    @classmethod
    def interface_line(cls, direction: str, interface: IRGpuInterfaceField) -> str:
        line = (
            f"  {direction} {interface.name} {cls.type_text(interface.type)} {interface.role.value} "
            f"location={interface.location} field={interface.field_index}"
        )
        if direction == "input":
            line += f" buffer={interface.buffer} offset={interface.offset}"
        return line

    @classmethod
    def entry_lines(cls, index: int, entry: IRGpuEntry) -> list[str]:
        head = f"entry {index} {entry.stage.value} {entry.name}"
        if entry.c_name:
            head += f" c={entry.c_name}"
        head += f" symbol={entry.symbol} function={entry.function_index} features=0x{entry.required_features:x}"
        lines = [head]
        lines.extend(
            f"  specialize {n} {slot.name} {cls.type_text(slot.type)}" for n, slot in enumerate(entry.specializations)
        )
        if entry.functions:
            lines.append("  functions " + " ".join(str(number) for number in entry.functions))
        if entry.structs:
            lines.append("  structs " + " ".join(str(number) for number in entry.structs))
        if entry.uniform_struct:
            lines.append(f"  uniform {entry.uniform_struct}")
        if entry.dispatch_shape is not None:
            x, y, z = entry.workgroup_size
            lines.append(f"  workgroup {x} {y} {z} shape={cls._SHAPES[entry.dispatch_shape]}")
        lines.extend(
            f"  resource {resource.slot} {resource.name} {cls._RESOURCE_KINDS[resource.kind]} "
            f"{cls._ACCESSES[resource.access]} element={cls.type_text(resource.element)} "
            f"dimension={resource.dimension} "
            f"sample={resource.sample_type.value if resource.sample_type is not None else '-'} "
            f"format={resource.format} indexed={1 if resource.element_indexed else 0}"
            for resource in entry.resources
        )
        lines.extend(
            f"  shared {number} {shared.name} {cls.type_text(shared.element)} length={shared.length}"
            for number, shared in enumerate(entry.shared)
        )
        lines.extend(
            f"  vertexbuffer {number} {buffer.struct_name} stride={buffer.stride} "
            f"step={'instance' if buffer.per_instance else 'vertex'}"
            for number, buffer in enumerate(entry.vertex_buffers)
        )
        lines.extend(cls.interface_line("input", interface) for interface in entry.inputs)
        lines.extend(cls.interface_line("output", interface) for interface in entry.outputs)
        if entry.stage in (IRGpuStage.VERTEX, IRGpuStage.PIXEL):
            lines.append(f"  hash=0x{entry.interface_hash:x}")
        return lines

    @classmethod
    def lines(cls, module: IRGpuModule) -> list[str]:
        lines = ["gpu-module"]
        for struct in module.structs:
            lines.extend(cls.struct_lines(struct))
        for index, function in enumerate(module.functions):
            lines.extend(cls.function_lines(index, function))
        for index, entry in enumerate(module.entries):
            lines.extend(cls.entry_lines(index, entry))
        return lines

    @classmethod
    def render(cls, module: IRGpuModule) -> str:
        return "\n".join(cls.lines(module)) + "\n"

    @classmethod
    def interface_hash(cls, struct: IRGpuStruct, fields: list[IRGpuInterfaceField]) -> int:
        """64-bit FNV-1a over the interface struct's lines and the stage's interface lines.

        ``fields`` are a vertex entry's outputs or a pixel entry's inputs.
        Each is hashed in the output form with the word ``input``, so the two
        stages hash the same text; an input line's ``buffer`` and ``offset``
        do not exist on the vertex side and take no part.
        """
        lines = cls.struct_lines(struct)
        lines.extend("  input" + cls.interface_line("output", interface)[len("  output") :] for interface in fields)
        value = 0xCBF29CE484222325
        for byte in "".join(line + "\n" for line in lines).encode("utf-8"):
            value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
        return value


class IRStatementSequence:
    """A structured statement sequence and its conservative flow facts."""

    def __init__(self, statements: list[IRStmt]) -> None:
        self.statements = statements

    def lexical_block(self) -> IRBlock:
        """Keep each runtime array's storage from its declaration to block exit.

        A distinct block also gives C optimizers an explicit stack boundary
        after any preceding inlined call that allocated a VLA. GCC 15 can
        otherwise associate the array with that call's completed stack save.
        Cleanup statements must already be present, so they remain inside the
        array's lifetime. Nested scopes survive callers that splice the outer list.
        """
        block = IRBlock()
        current = block.stmts
        for statement in self.statements:
            if (
                isinstance(statement, IRVarDecl)
                and statement.array_size is not None
                and not isinstance(statement.array_size, IRLiteral)
            ):
                scope = IRBlock()
                current.append(scope)
                current = scope.stmts
            current.append(statement)
        return block

    def may_fall_through(self) -> bool:
        falls_through = True
        for statement in self.statements:
            if isinstance(statement, IRLabel):
                falls_through = True
            elif falls_through:
                falls_through = self._statement_may_fall_through(statement)
        return falls_through

    def references_variable(self, name: str) -> bool:
        return any(isinstance(node, IRVar) and node.name == name for node in IRNode.walk_value(self.statements))

    @classmethod
    def _expression_may_complete(cls, expression) -> bool:
        """Whether evaluating ``expression`` can finish.

        A never-returning call ends the statement that evaluates it as its
        whole expression, as a comma element, or as the result of a statement
        expression. btrcc's IRStatementSequence.expressionMayComplete is the
        same rule.
        """
        if isinstance(expression, IRCall):
            return not expression.never_returns
        if isinstance(expression, IRStmtExpr):
            return cls(expression.stmts).may_fall_through() and cls._expression_may_complete(expression.result)
        if isinstance(expression, IRCommaExpr):
            return all(cls._expression_may_complete(element) for element in expression.expressions)
        return True

    @classmethod
    def _statement_may_fall_through(cls, statement) -> bool:
        if isinstance(statement, (IRReturn, IRBreak, IRContinue, IRGoto)):
            return False
        if isinstance(statement, IRExprStmt):
            return cls._expression_may_complete(statement.expr)
        if isinstance(statement, IRVarDecl):
            return cls._expression_may_complete(statement.init)
        if isinstance(statement, IRBlock):
            return cls(statement.stmts).may_fall_through()
        if isinstance(statement, IRObjectiveCAutoreleasePool):
            return cls._statement_may_fall_through(statement.body)
        if isinstance(statement, IRObjectiveCExceptionBoundary):
            return cls._statement_may_fall_through(statement.body) or cls._statement_may_fall_through(statement.failure)
        if isinstance(statement, IRSwitch):
            return statement.can_fall_through
        if isinstance(statement, IRIf) and statement.else_block is not None:
            return cls._statement_may_fall_through(statement.then_block) or cls._statement_may_fall_through(
                statement.else_block
            )
        return True


@dataclass
class IRModule(IRNode):
    """One C-family translation unit; BTRC programs default to strict C11."""

    language: str = "c"
    native_units: dict[str, IRModule] = field(default_factory=dict, metadata={"ir_traverse": False})
    # Every compiler temporary lowering named in this unit; the optimizer
    # renumbers them per function. Bookkeeping only, so never traversed or
    # rendered in a canonical IR dump.
    temporary_names: set[str] = field(
        default_factory=set, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # Source files whose declarations' bodies or positions this unit copied:
    # an inherited `__del__`, a `#line`, `__LINE__` or `__FILE__` position. A
    # module unit reused across builds depends on those files' groups; a
    # native stamp keeps its type, so it maps to the program unit.
    # Bookkeeping only.
    consulted_sources: set[str] = field(
        default_factory=set, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # Program definitions visible to this Stage 4 unit through prototypes.
    error_definitions: frozenset[str] = field(
        default_factory=frozenset, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # Candidate external thunks this unit needs for a source function value.
    error_entries: dict[str, str] = field(
        default_factory=dict, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # An archive declares its unsolved rules. A consumer remembers references
    # folded by its narrower solve so it can bind an archived entry's address.
    archive_error_clauses: tuple[str, ...] = field(
        default=(), repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    archive_entry_refs: list[tuple[IRFunctionRef, str]] | None = field(
        default=None, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # What Stage 5 solved for --emit-error-effects: the true effect atoms,
    # sorted bytewise; None when the effects were not computed. Bookkeeping only.
    error_effects: tuple[str, ...] | None = field(
        default=None, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # Descriptor names of GPU entry points a consumed package archive
    # defines: this unit declares them extern instead of defining them.
    # Bookkeeping only.
    external_gpu_entries: set[str] = field(
        default_factory=set, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # The shader payloads Stage 6 embeds per entry (--gpu-target and
    # --gpu-metallib, gpu-native.md 4.2): the selected targets, the targets
    # `auto` adds for run-time backend choice, and whether MSL is embedded as
    # a compiled library. Bookkeeping only: they never change the IR.
    gpu_targets: tuple[str, ...] = field(
        default=(), repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    gpu_runtime_targets: tuple[str, ...] = field(
        default=(), repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    gpu_metallib: bool = field(
        default=False, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    # The includes Stage 4 added for GPU declarations; Stage 5 removes them
    # with the last entry, descriptor and driver type. Bookkeeping only.
    gpu_includes: list[IRInclude] = field(
        default_factory=list, repr=False, compare=False, metadata={"ir_traverse": False, "ir_render": False}
    )
    preprocessor_decls: list[IRInclude | IRMacroDef | IRMacroUndef] = field(default_factory=list)
    freestanding: bool = False
    runtime_roots: set[str] = field(default_factory=set)
    native_external_names: set[str] = field(default_factory=set, metadata={"ir_traverse": False})
    realtime_safe_externals: set[str] = field(default_factory=set)
    realtime_intrinsic_targets: dict[str, str] = field(default_factory=dict)
    needs_runtime: bool = False
    debug: bool = False
    debug_cfile: str = ""
    struct_forwards: list[IRStructForward] = field(default_factory=list)
    function_pointer_typedefs: list[IRFunctionPointerTypedef] = field(default_factory=list)
    function_decls: list[IRFunctionDecl] = field(default_factory=list)
    helper_decls: list[IRHelperDecl] = field(default_factory=list)
    enum_defs: list[IREnumDef] = field(default_factory=list)
    typedef_defs: list[IRTypedefDef] = field(default_factory=list)
    tagged_union_defs: list[IRTaggedUnionDef] = field(default_factory=list)
    struct_defs: list[IRStructDef] = field(default_factory=list)
    # Layout checks of the structs that cross the GPU boundary and of the
    # uniform blocks (gpu-native.md 2.6); empty in a unit without GPU code.
    static_asserts: list[IRStaticAssert] = field(default_factory=list)
    ordered_type_declarations: list[
        IREnumDef | IRFunctionPointerTypedef | IRTypedefDef | IRTaggedUnionDef | IRStructDef
    ] = field(default_factory=list, init=False, repr=False, compare=False)
    _type_declaration_snapshot: object = field(
        default=None,
        init=False,
        repr=False,
        compare=False,
        metadata={"ir_traverse": False},
    )
    _ordered_type_declaration_keys: tuple[tuple[str, int], ...] = field(
        default_factory=tuple,
        init=False,
        repr=False,
        compare=False,
        metadata={"ir_traverse": False},
    )
    global_decls: list[IRGlobalDecl] = field(default_factory=list)
    objective_c_classes: list[IRObjectiveCClass] = field(default_factory=list)
    function_defs: list[IRFunctionDef] = field(default_factory=list)
    # The unit's GPU entry points, helpers and structs; None when it has none.
    gpu_module: IRGpuModule | None = None
    # The C side of each entry point the unit defines; empty without GPU code.
    gpu_descriptors: list[IRGpuDescriptor] = field(default_factory=list)
    _generated_runtime_preprocessor: list[IRInclude | IRMacroDef] = field(
        default_factory=list,
        repr=False,
        compare=False,
    )
    _freestanding_system_includes_lowered: bool = field(
        default=False,
        repr=False,
        compare=False,
    )

    def type_declaration_groups(self) -> tuple[tuple[str, tuple[IRNode, ...]], ...]:
        """Return the typed declaration collections in canonical group order."""

        return (
            ("enum_defs", tuple(self.enum_defs)),
            ("function_pointer_typedefs", tuple(self.function_pointer_typedefs)),
            ("typedef_defs", tuple(self.typedef_defs)),
            ("tagged_union_defs", tuple(self.tagged_union_defs)),
            ("struct_defs", tuple(self.struct_defs)),
        )

    def record_type_declaration_plan(
        self,
        declarations: list[IREnumDef | IRFunctionPointerTypedef | IRTypedefDef | IRTaggedUnionDef | IRStructDef],
    ) -> None:
        """Install one declaration plan and snapshot the inputs that justify it."""

        groups = self.type_declaration_groups()
        keys_by_identity = {
            id(declaration): (field_name, index)
            for field_name, entries in groups
            for index, declaration in enumerate(entries)
        }
        self.ordered_type_declarations = list(declarations)
        self._ordered_type_declaration_keys = tuple(keys_by_identity[id(declaration)] for declaration in declarations)
        self._type_declaration_snapshot = copy.deepcopy(groups)

    def type_declaration_plan_is_current(self) -> bool:
        """Return whether the recorded declaration plan still matches its inputs."""

        groups = self.type_declaration_groups()
        if self._type_declaration_snapshot is None:
            return not any(entries for _, entries in groups) and not self.ordered_type_declarations
        if self._type_declaration_snapshot != groups:
            return False
        declarations_by_key = {
            (field_name, index): declaration
            for field_name, entries in groups
            for index, declaration in enumerate(entries)
        }
        try:
            expected = tuple(declarations_by_key[key] for key in self._ordered_type_declaration_keys)
        except KeyError:
            return False
        return len(self.ordered_type_declarations) == len(expected) and all(
            actual is planned for actual, planned in zip(self.ordered_type_declarations, expected)
        )

    def record_generated_runtime_preprocessor(
        self,
        declarations: list[IRInclude | IRMacroDef],
    ) -> None:
        """Remember runtime declarations installed by the current finalization."""

        self._generated_runtime_preprocessor.extend(declarations)

    def take_generated_runtime_preprocessor(self) -> tuple[IRInclude | IRMacroDef, ...]:
        """Transfer and forget runtime declarations installed by finalization."""

        declarations = tuple(self._generated_runtime_preprocessor)
        self._generated_runtime_preprocessor.clear()
        return declarations

    def needs_freestanding_system_include_lowering(self) -> bool:
        """Return whether hosted system includes still need the runtime seam."""

        return self.freestanding and not self._freestanding_system_includes_lowered

    def mark_freestanding_system_includes_lowered(self) -> None:
        """Record that hosted system includes have been replaced for this module."""

        self._freestanding_system_includes_lowered = True


class IRCanonicalRenderer:
    """Serialize one complete structured IR module without consulting a backend."""

    FORMAT = "btrc-ir-v1"
    _AST_MODULE = "src.compiler.python.syntax.ast.generated"

    def __init__(self) -> None:
        self._active_ids: set[int] = set()

    def render(self, module: IRModule) -> str:
        """Return deterministic, typed JSON for one IR stage boundary."""

        if not isinstance(module, IRModule):
            raise TypeError(f"IRCanonicalRenderer requires IRModule, got {type(module).__name__}")
        self._active_ids.clear()
        try:
            value = {
                "$format": self.FORMAT,
                "module": self._encode(module, "$.module"),
            }
        finally:
            self._active_ids.clear()
        return json.dumps(value, ensure_ascii=False, indent=2)

    def _encode(self, value: object, path: str) -> object:
        if value is None or isinstance(value, (bool, int, str)):
            return value
        if isinstance(value, float):
            return {"$float": value.hex()}
        if isinstance(value, Enum):
            return {"$enum": {"type": type(value).__name__, "name": value.name}}
        if isinstance(value, list):
            return self._encode_sequence(value, path, None)
        if isinstance(value, tuple):
            return self._encode_sequence(value, path, "$tuple")
        if isinstance(value, set):
            return self._encode_set(value, path, "$set")
        if isinstance(value, frozenset):
            return self._encode_set(value, path, "$frozenset")
        if isinstance(value, Mapping):
            return self._encode_mapping(value, path)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            value_type = type(value)
            if isinstance(value, IRNode) and value_type.__module__ == __name__:
                return self._encode_dataclass(value, path)
            if value_type.__module__ == self._AST_MODULE:
                return self._encode_dataclass(value, path)
        raise TypeError(f"unsupported canonical IR value at {path}: {type(value).__name__}")

    def _encode_sequence(self, value: list | tuple, path: str, tag: str | None) -> object:
        self._enter(value, path)
        try:
            items = [self._encode(item, f"{path}[{index}]") for index, item in enumerate(value)]
        finally:
            self._leave(value)
        return items if tag is None else {tag: items}

    def _encode_set(self, value: set | frozenset, path: str, tag: str) -> object:
        self._enter(value, path)
        try:
            items = [self._encode(item, f"{path}[*]") for item in value]
        finally:
            self._leave(value)
        items.sort(key=self._sort_token)
        return {tag: items}

    def _encode_mapping(self, value: Mapping, path: str) -> object:
        self._enter(value, path)
        try:
            entries = [
                (
                    self._encode(key, f"{path}.<key>"),
                    self._encode(item, f"{path}[{self._mapping_path_key(key)}]"),
                )
                for key, item in value.items()
            ]
        finally:
            self._leave(value)
        entries.sort(key=lambda entry: self._sort_token(entry[0]))
        tokens = [self._sort_token(key) for key, _ in entries]
        if len(tokens) != len(set(tokens)):
            raise ValueError(f"canonical IR mapping keys collide at {path}")
        return {"$map": [[key, item] for key, item in entries]}

    def _encode_dataclass(self, value: object, path: str) -> object:
        self._enter(value, path)
        try:
            encoded = {"$type": type(value).__name__}
            for node_field in dataclasses.fields(value):
                if not node_field.metadata.get("ir_render", True):
                    continue
                field_value = getattr(value, node_field.name)
                field_path = f"{path}.{node_field.name}"
                if isinstance(value, IRModule) and node_field.name == "ordered_type_declarations":
                    encoded[node_field.name] = self._ordered_type_references(value, field_value, field_path)
                elif isinstance(value, IRStructDef) and node_field.name == "is_gpu_uniform_block":
                    if field_value:
                        encoded[node_field.name] = True
                elif isinstance(value, IRModule) and node_field.name == "gpu_module":
                    # Absent from the dump of a unit without GPU code, so the
                    # frozen dumps of every other program keep their bytes.
                    if field_value is not None:
                        encoded[node_field.name] = {"$gpu": IRGpuModuleRenderer.lines(field_value)}
                elif isinstance(value, IRModule) and node_field.name in ("static_asserts", "gpu_descriptors"):
                    # Omitted when empty, for the same reason as gpu_module.
                    if field_value:
                        encoded[node_field.name] = self._encode(field_value, field_path)
                else:
                    encoded[node_field.name] = self._encode(field_value, field_path)
            return encoded
        finally:
            self._leave(value)

    def _ordered_type_references(self, module: IRModule, declarations: object, path: str) -> object:
        if not isinstance(declarations, list):
            raise TypeError(f"ordered type declarations must be a list at {path}")
        references: dict[int, tuple[str, int]] = {}
        for field_name, entries in module.type_declaration_groups():
            for index, declaration in enumerate(entries):
                identity = id(declaration)
                if identity in references:
                    raise ValueError(f"type declaration has multiple canonical locations at {path}")
                references[identity] = (field_name, index)
        encoded = []
        for index, declaration in enumerate(declarations):
            reference = references.get(id(declaration))
            if reference is None:
                raise ValueError(f"ordered type declaration at {path}[{index}] is not owned by IRModule")
            encoded.append({"$ref": {"field": reference[0], "index": reference[1]}})
        return encoded

    @staticmethod
    def _sort_token(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _mapping_path_key(value: object) -> str:
        if value is None or isinstance(value, (bool, int, float, str)):
            return str(value)
        return type(value).__name__

    def _enter(self, value: object, path: str) -> None:
        identity = id(value)
        if identity in self._active_ids:
            raise ValueError(f"canonical IR contains a cycle at {path}")
        self._active_ids.add(identity)

    def _leave(self, value: object) -> None:
        self._active_ids.remove(id(value))


__all__ = (
    "CType",
    "IRAddressOf",
    "IRAssign",
    "IRBinOp",
    "IRBlock",
    "IRBreak",
    "IRCall",
    "IRCanonicalRenderer",
    "IRCase",
    "IRCast",
    "IRCommaExpr",
    "IRCompoundLiteral",
    "IRContinue",
    "IRDeref",
    "IRDoWhile",
    "IREnumDef",
    "IREnumValue",
    "IRExpr",
    "IRExprStmt",
    "IRFieldAccess",
    "IRFor",
    "IRFunctionDecl",
    "IRFunctionDef",
    "IRFunctionPointerTypedef",
    "IRFunctionRef",
    "IRGlobalDecl",
    "IRGpuAccess",
    "IRGpuDescriptor",
    "IRGpuDispatchShape",
    "IRGpuEntry",
    "IRGpuField",
    "IRGpuFunction",
    "IRGpuInstruction",
    "IRGpuInterfaceField",
    "IRGpuInterfaceRole",
    "IRGpuModule",
    "IRGpuModuleRenderer",
    "IRGpuOp",
    "IRGpuResource",
    "IRGpuResourceKind",
    "IRGpuScalar",
    "IRGpuSharedMemory",
    "IRGpuSlot",
    "IRGpuStage",
    "IRGpuStruct",
    "IRGpuType",
    "IRGpuTypeKind",
    "IRGpuVertexBuffer",
    "IRHelperDecl",
    "IRIf",
    "IRInclude",
    "IRIndex",
    "IRInitializerList",
    "IRLineMarker",
    "IRLiteral",
    "IRMacroDef",
    "IRMacroUndef",
    "IRModule",
    "IRNode",
    "IRObjectiveCAutoreleasePool",
    "IRObjectiveCBlock",
    "IRObjectiveCClass",
    "IRObjectiveCExceptionBoundary",
    "IRObjectiveCMessage",
    "IRObjectiveCMethod",
    "IRParam",
    "IRReturn",
    "IRSizeof",
    "IRStatementSequence",
    "IRStaticAssert",
    "IRStmt",
    "IRStmtExpr",
    "IRStructDef",
    "IRStructField",
    "IRStructForward",
    "IRSwitch",
    "IRTaggedUnionDef",
    "IRTaggedUnionVariant",
    "IRTernary",
    "IRTypedefDef",
    "IRUnaryOp",
    "IRVar",
    "IRVarDecl",
    "IRWhile",
)
