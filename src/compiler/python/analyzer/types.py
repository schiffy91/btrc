"""Canonical semantic types, inference, conversions, and operators."""

from __future__ import annotations

import math
import struct
from collections import ChainMap
from collections.abc import Callable, Container, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, replace
from decimal import Decimal
from types import MappingProxyType
from typing import ClassVar

from src.compiler.python.abi.generated import GeneratedTargetRow
from src.compiler.python.abi.hosted import HOSTED_ABI, TargetRepository, TargetSelectionError
from src.compiler.python.analyzer.gpu import GpuCallTypes
from src.compiler.python.analyzer.program import (
    AnalysisSession,
    DeclarationIndex,
    InitializerSlot,
    InitializerSlotPlan,
)
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.gpu.catalog import GpuCatalog
from src.compiler.python.lexer.lexer import LiteralDecoder
from src.compiler.python.syntax.ast.generated import (
    AnonymousMember,
    BraceInitializer,
    ClassDecl,
    FieldDecl,
    FieldDef,
    FieldDesignator,
    FunctionDecl,
    IndexDesignator,
    InterfaceDecl,
    IntLiteral,
    ListLiteral,
    MapLiteral,
    MethodDecl,
    PropertyDecl,
    RichEnumDecl,
    StructDecl,
    TupleLiteral,
    TypedefDecl,
    TypeExpr,
    VarDeclStmt,
)

from .value_generics import ValueGenericEvaluator


@dataclass(frozen=True)
class IndexedProtocol:
    """Declared protocol names plus the signatures proven safe to lower."""

    class_info: object
    declared_getter: object | None
    declared_setter: object | None
    getter: object | None
    setter: object | None

    def substitutions(self, object_type) -> dict:
        return dict(zip(self.class_info.generic_params, object_type.generic_args))


class IndexedProtocolResolver:
    """Resolve indexed access against one compiler's analyzed class universe."""

    def __init__(self, type_identity: TypeIdentity, class_table: Mapping[str, object]) -> None:
        self._type_identity = type_identity
        self._class_table = class_table

    def resolve(self, type_expr, *, active_type_params=None) -> IndexedProtocol | None:
        """Describe a direct class value that declares ``get`` or ``set``."""
        if type_expr is None or type_expr.is_array:
            return None
        if active_type_params and type_expr.base in active_type_params:
            return None
        info = self._class_table.get(type_expr.base)
        if info is None or type_expr.pointer_depth > 1:
            return None
        getter = info.methods.get("get")
        setter = info.methods.get("set")
        if getter is None and setter is None:
            return None
        return IndexedProtocol(
            class_info=info,
            declared_getter=getter,
            declared_setter=setter,
            getter=getter if self._valid_getter(getter) else None,
            setter=setter if self._valid_setter(setter) else None,
        )

    def class_info(self, type_expr, *, method: str | None = None, active_type_params=None):
        """Return the owning class for a proven indexed method."""
        protocol = self.resolve(type_expr, active_type_params=active_type_params)
        if protocol is None:
            return None
        if method is None:
            return protocol.class_info
        if method not in {"get", "set"} or getattr(protocol, method + "ter") is None:
            return None
        return protocol.class_info

    def _valid_getter(self, method) -> bool:
        return bool(
            method
            and method.access != "class"
            and (not method.generic_params)
            and (len(method.params) == 1)
            and (not method.params[0].keep)
            and (method.return_type is not None)
            and (not self._type_identity.is_scalar_void(method.return_type))
        )

    def _valid_setter(self, method) -> bool:
        return bool(
            method
            and method.access != "class"
            and (not method.generic_params)
            and (len(method.params) == 2)
            and (not method.params[0].keep)
            and self._type_identity.is_scalar_void(method.return_type)
        )


@dataclass(frozen=True)
class CIntegerWidths:
    """Bit widths of the C integer ranks used by generated code."""

    char: int
    short: int
    int_: int
    long: int
    long_long: int

    @classmethod
    def for_target(cls, row: GeneratedTargetRow | None = None) -> CIntegerWidths:
        """The widths of one target row; ``None`` is the host's row.

        Only ``long`` varies: char, short, int and long long are pinned
        across every row (platform-target-contract.md §1.8), and no width
        depends on the Python process.
        """
        if row is None:
            row = TargetRepository.host()
            if row is None:
                raise TargetSelectionError(TargetRepository.UNKNOWN_HOST_MESSAGE)
        return cls(char=8, short=16, int_=32, long=row.sizeof_long * 8, long_long=64)


class NumericLiteralSemantics:
    """Own target-dependent literal typing and integral conversion."""

    _SIGNED_ALIASES = MappingProxyType(
        {
            "byte": "signed char",
            "short int": "short",
            "signed short": "short",
            "signed short int": "short",
            "signed": "int",
            "signed int": "int",
            "long int": "long",
            "signed long": "long",
            "signed long int": "long",
            "long long int": "long long",
            "signed long long": "long long",
            "signed long long int": "long long",
        }
    )
    _UNSIGNED_ALIASES = MappingProxyType(
        {
            "uint": "unsigned int",
            "unsigned": "unsigned int",
            "unsigned short int": "unsigned short",
            "unsigned long int": "unsigned long",
            "unsigned long long int": "unsigned long long",
        }
    )

    def __init__(self, widths: CIntegerWidths | None = None) -> None:
        self.widths = widths if widths is not None else CIntegerWidths.for_target()
        self._signed_limits = MappingProxyType(
            {
                "signed char": self._signed_range(self.widths.char),
                "short": self._signed_range(self.widths.short),
                "int": self._signed_range(self.widths.int_),
                "long": self._signed_range(self.widths.long),
                "long long": self._signed_range(self.widths.long_long),
            }
        )
        self._unsigned_limits = MappingProxyType(
            {
                "unsigned char": self._unsigned_range(self.widths.char),
                "unsigned short": self._unsigned_range(self.widths.short),
                "unsigned int": self._unsigned_range(self.widths.int_),
                "unsigned long": self._unsigned_range(self.widths.long),
                "unsigned long long": self._unsigned_range(self.widths.long_long),
            }
        )

    @classmethod
    def for_target(cls, row: GeneratedTargetRow | None = None) -> NumericLiteralSemantics:
        """The literal semantics of one target row; ``None`` is the host's row."""
        return cls(CIntegerWidths.for_target(row))

    def integer_type(self, raw: str, value: int) -> str:
        """Return the first C11 candidate type that can represent ``value``."""
        body, suffix = LiteralDecoder.integer_parts(raw)
        decimal = not (
            body.startswith(("0x", "0X", "0b", "0B", "0o", "0O")) or (len(body) > 1 and body.startswith("0"))
        )
        for candidate in self._integer_candidates(suffix, decimal):
            limits = self._type_limits(candidate)
            if limits is not None and limits[0] <= value <= limits[1]:
                return candidate
        raise ValueError(f"Integer literal '{raw}' is out of range for its C suffix")

    @staticmethod
    def float_type(raw: str) -> str:
        return "float" if raw.endswith(("f", "F")) else "double"

    @staticmethod
    def float_value(raw: str) -> float:
        """Return a floating literal's value at its C type (C11 6.4.4.2p4).

        A float literal rounds once, from its decimal spelling, to binary32.
        Rounding through the double differs only when the double lands exactly
        on a binary32 midpoint; then the exact decimal decides the side.
        """
        body = raw.rstrip("fF")
        value = float(body)
        if body == raw:
            return value
        try:
            narrowed = struct.unpack("=f", struct.pack("=f", value))[0]
        except OverflowError:
            # The double reached the overflow midpoint; the exact decimal
            # decides whether the binary32 rounding does.
            if LiteralDecoder.exact_value(raw) < LiteralDecoder.FLOAT32_OVERFLOW_MIDPOINT:
                return struct.unpack("=f", struct.pack("=I", 0x7F7FFFFF))[0]
            return math.inf
        if narrowed == value:
            return value
        bits = struct.unpack("=I", struct.pack("=f", narrowed))[0]
        neighbour = struct.unpack("=f", struct.pack("=I", bits + 1 if narrowed < value else bits - 1))[0]
        if not math.isfinite(neighbour) or value != (narrowed + neighbour) / 2:
            return narrowed
        # Decimal compares the spelling exactly without building its integer.
        exact = Decimal(body)
        if exact == Decimal(value):
            return narrowed
        return max(narrowed, neighbour) if exact > Decimal(value) else min(narrowed, neighbour)

    def has_integral_range(self, target_base: str) -> bool:
        """Whether constant conversion to ``target_base`` has known bounds."""
        return target_base == "bool" or self._type_limits(target_base) is not None

    def convert_integral(self, value: int | float, target_base: str) -> int | None:
        """Apply a defined C scalar-to-integer constant conversion."""
        if target_base == "bool":
            return int(value != 0)
        limits = self._type_limits(target_base)
        if limits is None:
            return None
        minimum, maximum = limits
        converted = math.trunc(value) if isinstance(value, float) else value
        if isinstance(value, float):
            return converted if minimum <= converted <= maximum else None
        if minimum == 0:
            return converted % (maximum + 1)
        return converted if minimum <= converted <= maximum else None

    @staticmethod
    def _signed_range(bits: int) -> tuple[int, int]:
        return (-(1 << bits - 1), (1 << bits - 1) - 1)

    @staticmethod
    def _unsigned_range(bits: int) -> tuple[int, int]:
        return (0, (1 << bits) - 1)

    @staticmethod
    def _integer_candidates(suffix: str, decimal: bool) -> tuple[str, ...]:
        if suffix == "":
            return (
                ("int", "long", "long long")
                if decimal
                else ("int", "unsigned int", "long", "unsigned long", "long long", "unsigned long long")
            )
        if suffix == "u":
            return ("unsigned int", "unsigned long", "unsigned long long")
        if suffix == "l":
            return ("long", "long long") if decimal else ("long", "unsigned long", "long long", "unsigned long long")
        if suffix in {"ul", "lu"}:
            return ("unsigned long", "unsigned long long")
        if suffix == "ll":
            return ("long long",) if decimal else ("long long", "unsigned long long")
        if suffix in {"ull", "llu"}:
            return ("unsigned long long",)
        raise ValueError(f"invalid integer suffix '{suffix}'")

    def _type_limits(self, base: str) -> tuple[int, int] | None:
        base = self._SIGNED_ALIASES.get(base, self._UNSIGNED_ALIASES.get(base, base))
        if base == "char":
            return None
        if base in self._signed_limits:
            return self._signed_limits[base]
        if base in self._unsigned_limits:
            return self._unsigned_limits[base]
        if base.startswith(("int", "uint")) and base.endswith("_t"):
            unsigned = base.startswith("uint")
            digits = "".join(character for character in base if character.isdigit())
            if digits and "least" not in base and ("fast" not in base):
                bits = int(digits)
                return self._unsigned_range(bits) if unsigned else self._signed_range(bits)
        return None


class OperatorTypeError(ValueError):
    """A typed operator has no portable meaning for its concrete operands."""


class OperatorSemantics:
    """Own portable operator domains for one compiler composition."""

    def __init__(
        self,
        type_identity: TypeIdentity,
        *,
        class_table: Mapping[str, object] | None = None,
        interface_table: Mapping[str, object] | None = None,
        enum_names: Set[str] | Mapping[str, object] | None = None,
    ) -> None:
        self.type_identity = type_identity
        self.class_table = class_table if class_table is not None else {}
        self.interface_table = interface_table if interface_table is not None else {}
        self.enum_names = enum_names if enum_names is not None else frozenset()

    def comparison_domain(self, operator: str, left: TypeExpr | None, right: TypeExpr | None) -> str:
        """Return ``string``, ``numeric``, or ``reference`` after validation."""
        if operator not in COMPARISON_OPERATORS:
            raise OperatorTypeError(f"unsupported comparison operator '{operator}'")
        if left is None or right is None:
            raise OperatorTypeError(f"cannot resolve operand types for operator '{operator}'")
        identity = self.type_identity
        left_string = identity.is_scalar_string(left)
        right_string = identity.is_scalar_string(right)
        if left_string or right_string:
            if (left_string or identity.is_c_string_pointer(left) or identity.is_null(left)) and (
                right_string or identity.is_c_string_pointer(right) or identity.is_null(right)
            ):
                return "string"
            raise OperatorTypeError(
                f"cannot compare string and non-string operands ('{self.type_label(left)}' and '{self.type_label(right)}')"
            )
        if TypeSystem.is_numeric_type(left, self.enum_names) and TypeSystem.is_numeric_type(right, self.enum_names):
            return "numeric"
        left_shader = GpuCallTypes.shader_stage(left)
        right_shader = GpuCallTypes.shader_stage(right)
        if (left_shader or right_shader) and operator in EQUALITY_OPERATORS:
            # Shader values compare as the descriptor pointers they are (gpu-native.md 2.10).
            if (left_shader and left.base == right.base) or identity.is_null(left) or identity.is_null(right):
                return "reference"
        left_reference = identity.is_reference(left, self.class_table, self.interface_table)
        right_reference = identity.is_reference(right, self.class_table, self.interface_table)
        if left_reference or right_reference:
            if operator not in EQUALITY_OPERATORS:
                raise OperatorTypeError(
                    f"operator '{operator}' is not defined for reference operands; only == and != are portable"
                )
            if identity.references_compatible(left, right, self.class_table, self.interface_table):
                return "reference"
            # Two function-pointer signatures are not an inheritance relation.
            if (
                (left.generic_args or right.generic_args)
                and left.base not in _FUNCTION_POINTER_BASES
                and identity.nominally_related(left.base, right.base, self.class_table, self.interface_table)
            ):
                raise OperatorTypeError(
                    "cannot compare generic inheritance references with mismatched positional specialization arguments or arities"
                )
            raise OperatorTypeError(
                f"cannot compare incompatible reference operands ('{self.type_label(left)}' and '{self.type_label(right)}')"
            )
        raise OperatorTypeError(
            f"operator '{operator}' is not defined for aggregate operands '{self.type_label(left)}' and '{self.type_label(right)}'"
        )

    def hash_domain(self, operand: TypeExpr | None) -> str:
        """Return the runtime hashing domain for one concrete operand."""
        if operand is None:
            raise OperatorTypeError("cannot resolve operand type for __btrc_hash")
        if self.type_identity.is_scalar_string(operand):
            return "string"
        if TypeSystem.is_floating_type(operand):
            return "floating"
        if TypeSystem.is_numeric_type(operand, self.enum_names):
            return "integral"
        if operand.base in _FUNCTION_POINTER_BASES:
            raise OperatorTypeError("__btrc_hash does not support function-pointer operands portably")
        if self.type_identity.is_reference(operand, self.class_table, self.interface_table):
            return "reference"
        raise OperatorTypeError(f"__btrc_hash is not defined for aggregate operand '{self.type_label(operand)}'")

    def coalesce_domain(
        self, left: TypeExpr | None, right: TypeExpr | None, *, left_is_optional_value: bool = False
    ) -> str:
        """Validate ``??`` and identify reference or optional-value lowering."""
        if left is None or right is None:
            raise OperatorTypeError("cannot resolve null-coalescing operand types")
        identity = self.type_identity
        if left_is_optional_value and (not identity.is_reference(left, self.class_table, self.interface_table)):
            if TypeSystem.is_numeric_type(left, self.enum_names) and TypeSystem.is_numeric_type(right, self.enum_names):
                return "optional_value"
            raise OperatorTypeError(
                f"null-coalescing optional value and fallback are incompatible: '{self.type_label(left)}' and '{self.type_label(right)}'"
            )
        if identity.is_scalar_string(left):
            compatible = (
                identity.is_scalar_string(right) or identity.is_c_string_pointer(right) or identity.is_null(right)
            )
        else:
            compatible = identity.references_compatible(left, right, self.class_table, self.interface_table)
        if compatible:
            return "reference"
        raise OperatorTypeError(
            f"left operand of '??' must be a reference or optional-chain value; got '{self.type_label(left)}' and '{self.type_label(right)}'"
        )

    def type_label(self, type_expr: TypeExpr) -> str:
        """Format a recursive source type for operator diagnostics."""
        label = {"__fn_ptr": "CFunction", "__realtime_fn_ptr": "RealtimeFunction"}.get(type_expr.base, type_expr.base)
        if type_expr.generic_args:
            arguments = ", ".join(self.type_label(item) for item in type_expr.generic_args)
            label += f"<{arguments}>"
        label += "[]" if type_expr.is_array else ""
        label += "*" * type_expr.pointer_depth
        return label


@dataclass(frozen=True)
class StringMethod:
    return_type: str
    helper: str | None = None
    tracked: bool = False
    argument_types: tuple[str, ...] = ()


class TypeShapeError(ValueError):
    """A type shape cannot be represented as a coherent specialization."""

    def __init__(self, message: str, type_expr: TypeExpr | None = None):
        self.type_expr = type_expr
        super().__init__(message)


@dataclass(frozen=True, slots=True, init=False)
class TypeIdentity:
    """Own type-shape validity and generated-symbol identity for one compiler.

    The policy is immutable after construction.  Compiler composition roots
    share one instance across semantic analysis and IR lowering, while direct
    stage construction receives an isolated default instance.
    """

    _reserved_prefix: str
    _forbidden_generic_flags: tuple[tuple[str, str], ...]

    def __init__(
        self, *, reserved_prefix: str = "ZQ", forbidden_generic_flags: Iterable[tuple[str, str]] | None = None
    ) -> None:
        if not self._is_ascii_identifier(reserved_prefix):
            raise ValueError("reserved type-symbol prefix must be a non-empty ASCII identifier")
        object.__setattr__(self, "_reserved_prefix", reserved_prefix)
        object.__setattr__(
            self,
            "_forbidden_generic_flags",
            tuple(
                forbidden_generic_flags
                if forbidden_generic_flags is not None
                else (
                    ("is_const", "const"),
                    ("is_static", "static"),
                    ("is_extern", "extern"),
                    ("is_volatile", "volatile"),
                    ("is_register", "register"),
                    ("is_auto", "auto"),
                )
            ),
        )

    @property
    def reserved_prefix(self) -> str:
        return self._reserved_prefix

    @staticmethod
    def type_nesting_depth(type_expr: TypeExpr) -> int:
        """Levels a type spells: 1 for ``int``, 2 for ``Vector<int>`` or ``int*``.

        Each generic argument level, pointer level and array level counts."""
        arguments = type_expr.generic_args or ()
        deepest = max((TypeIdentity.type_nesting_depth(argument) for argument in arguments), default=0)
        return 1 + type_expr.pointer_depth + int(type_expr.is_array) + deepest

    @staticmethod
    def ordinary_identifier(type_expr: TypeExpr | None) -> str | None:
        """The name a parsed type spells when it is one bare identifier.

        ``sizeof(x)`` parses ``x`` as a type name; C11 6.5.3.4 reads it as the
        object when an ordinary identifier ``x`` is in scope, so the caller
        checks the name against its own bindings."""
        if (
            type_expr is None
            or type_expr.generic_args
            or type_expr.pointer_depth
            or type_expr.is_array
            or type_expr.array_size is not None
            or type_expr.elements
            or type_expr.is_const
            or type_expr.is_nullable
            or type_expr.is_static
            or type_expr.is_extern
            or type_expr.is_volatile
            or type_expr.is_register
            or type_expr.is_auto
            or type_expr.array_pointer_depth
        ):
            return None
        return type_expr.base

    @property
    def forbidden_generic_flags(self) -> tuple[tuple[str, str], ...]:
        return self._forbidden_generic_flags

    def shape_key(self, type_expr: TypeExpr) -> tuple:
        """Return the position-independent semantic identity of ``type_expr``."""
        return (
            type_expr.base,
            tuple(self.shape_key(argument) for argument in type_expr.generic_args or []),
            type_expr.pointer_depth,
            bool(type_expr.is_nullable),
            type_expr.nullable_outer_depth,
            bool(type_expr.is_array),
            bool(type_expr.is_const),
            bool(type_expr.is_static),
            bool(type_expr.is_extern),
            bool(type_expr.is_volatile),
            bool(type_expr.is_register),
            bool(type_expr.is_auto),
        )

    def generic_instance_key(self, base: str, arguments: Iterable[TypeExpr]) -> tuple:
        """Canonical analyzer/IR key for one generic class specialization."""
        return (base, tuple(self.shape_key(argument) for argument in arguments))

    def references_names(self, type_expr: TypeExpr, names: Iterable[str]) -> bool:
        """Return whether a recursive type shape still names a parameter."""
        parameter_names = frozenset(names)
        return self._references_names(type_expr, parameter_names)

    def generic_argument_problem(self, type_expr: TypeExpr) -> tuple[str, TypeExpr] | None:
        """Return the first unsupported generic-argument modifier."""
        return self._generic_argument_problem(type_expr, qualified_component=False)

    def _generic_argument_problem(
        self,
        type_expr: TypeExpr,
        *,
        qualified_component: bool,
    ) -> tuple[str, TypeExpr] | None:
        for attribute, spelling in self._forbidden_generic_flags:
            if not qualified_component and getattr(type_expr, attribute, False):
                return (f"generic arguments cannot be {spelling}-qualified", type_expr)
        # A Tuple, callback or Span spells its components' qualifiers itself.
        child_is_structural_component = type_expr.base in {"Tuple", "Span"} or type_expr.base in _FUNCTION_POINTER_BASES
        for argument in type_expr.generic_args or []:
            problem = self._generic_argument_problem(
                argument,
                qualified_component=child_is_structural_component,
            )
            if problem is not None:
                return problem
        return None

    def ensure_supported_generic_arguments(self, arguments: Iterable[TypeExpr]) -> None:
        """Fail closed when codegen sees an analyzer-rejected argument."""
        for argument in arguments:
            problem = self.generic_argument_problem(argument)
            if problem is not None:
                message, bad_type = problem
                raise TypeShapeError(message, bad_type)

    def substitute(
        self,
        type_expr: TypeExpr | None,
        substitutions: Mapping[str, TypeExpr],
        *,
        reference_resolver: Callable[[TypeExpr], TypeExpr | None] | None = None,
    ) -> TypeExpr | None:
        """Substitute recursively, composing every representable modifier.

        ``reference_resolver`` makes typedefs transparent only for shape
        decisions.  The returned value keeps the substitution's source
        spelling so generated specialization identities remain stable.
        """
        if type_expr is None:
            return None
        if type_expr.base in substitutions and (not type_expr.generic_args):
            resolved = substitutions[type_expr.base]
            reference_shape = reference_resolver(resolved) if reference_resolver else resolved
            reference_shape = reference_shape or resolved
            if type_expr.is_array and reference_shape.is_array:
                raise TypeShapeError(
                    f"nested array composition for type parameter '{type_expr.base}' is not supported", type_expr
                )
            return TypeSystem.compose_type_expr(type_expr, resolved, reference_shape=reference_shape)
        if type_expr.generic_value is not None:
            val_env: dict[str, int] = {}
            for pname, pval in substitutions.items():
                decoded = ValueGenericEvaluator.decode_const_generic_base(pval.base)
                if decoded is not None:
                    val_env[pname] = decoded[1]
            if val_env:
                return replace(
                    type_expr,
                    generic_value=ValueGenericEvaluator.substitute_const_generic_expr(type_expr.generic_value, val_env),
                )
            return type_expr
        if type_expr.generic_args:
            return replace(
                type_expr,
                generic_args=[
                    self.substitute(argument, substitutions, reference_resolver=reference_resolver)
                    for argument in type_expr.generic_args
                ],
            )
        return type_expr

    def is_scalar_string(self, type_expr: TypeExpr | None) -> bool:
        """True only for a string represented by one collapsed ``char*``."""
        if type_expr is None or type_expr.base != "string" or type_expr.generic_args or type_expr.is_array:
            return False
        depth = type_expr.pointer_depth
        if TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=True):
            depth -= 1
        return depth == 0

    def is_scalar_void(self, type_expr: TypeExpr | None) -> bool:
        """True only for scalar ``void``, never ``void*``."""
        return bool(
            type_expr
            and type_expr.base == "void"
            and (type_expr.pointer_depth == 0)
            and (not type_expr.is_array)
            and (not type_expr.generic_args)
        )

    def is_null(self, type_expr: TypeExpr | None) -> bool:
        """Whether a type is the nullable null-literal domain."""
        return bool(type_expr and type_expr.base == "null" and type_expr.pointer_depth == 1 and type_expr.is_nullable)

    def is_c_string_pointer(self, type_expr: TypeExpr | None) -> bool:
        """Whether a C interop type is exactly one ``char`` pointer/array."""
        return bool(
            type_expr
            and type_expr.base == "char"
            and (type_expr.pointer_depth + int(type_expr.is_array) == 1)
            and (not type_expr.generic_args)
        )

    def is_reference(
        self,
        type_expr: TypeExpr | None,
        class_table: Mapping[str, object] | None = None,
        interface_table: Mapping[str, object] | None = None,
    ) -> bool:
        """Whether a concrete source value belongs to a reference domain."""
        if type_expr is None:
            return False
        if self.is_null(type_expr) or self.is_scalar_string(type_expr):
            return True
        classes = class_table or {}
        interfaces = interface_table or {}
        return bool(
            type_expr.pointer_depth > 0
            or type_expr.is_array
            or type_expr.base in classes
            or (type_expr.base in interfaces)
            or (type_expr.base in {"Thread", "Mutex"} or type_expr.base in _FUNCTION_POINTER_BASES)
        )

    def references_compatible(
        self,
        left: TypeExpr | None,
        right: TypeExpr | None,
        class_table: Mapping[str, object] | None = None,
        interface_table: Mapping[str, object] | None = None,
    ) -> bool:
        """Whether two concrete reference domains have a portable C relation."""
        classes = class_table or {}
        interfaces = interface_table or {}
        if self.is_null(left):
            return self.is_reference(right, classes, interfaces)
        if self.is_null(right):
            return self.is_reference(left, classes, interfaces)
        if not (self.is_reference(left, classes, interfaces) and self.is_reference(right, classes, interfaces)):
            return False
        assert left is not None and right is not None
        if left.base in _FUNCTION_POINTER_BASES or right.base in _FUNCTION_POINTER_BASES:
            return (
                left.base in _FUNCTION_POINTER_BASES
                and right.base in _FUNCTION_POINTER_BASES
                and left.generic_args == right.generic_args
            )
        if self._is_void_pointer(left) or self._is_void_pointer(right):
            return True
        if (self.is_scalar_string(left) and self.is_c_string_pointer(right)) or (
            self.is_scalar_string(right) and self.is_c_string_pointer(left)
        ):
            return True
        if self._reference_depth(left) != self._reference_depth(right):
            return False
        if left.base == right.base:
            return left.generic_args == right.generic_args
        if (left.base not in classes and left.base not in interfaces) or (
            right.base not in classes and right.base not in interfaces
        ):
            return False
        return self._specialization_is_subtype(left, right, classes, interfaces) or self._specialization_is_subtype(
            right, left, classes, interfaces
        )

    def specialization_is_subtype(
        self,
        child: TypeExpr,
        parent: TypeExpr,
        class_table: Mapping[str, object],
        interface_table: Mapping[str, object],
    ) -> bool:
        """Whether one concrete class/interface specialization derives from another."""
        return self._specialization_is_subtype(child, parent, class_table, interface_table)

    def nominally_related(
        self, left: str, right: str, class_table: Mapping[str, object], interface_table: Mapping[str, object]
    ) -> bool:
        """Whether either nominal type is an ancestor of the other."""
        return self._is_nominal_subtype(left, right, class_table, interface_table) or self._is_nominal_subtype(
            right, left, class_table, interface_table
        )

    def symbol_component(self, type_expr: TypeExpr) -> str:
        """Return an injective C-identifier component for one type."""
        legacy = self._legacy_component(type_expr)
        return legacy if legacy is not None else self._reserved_prefix + "t" + self._encode_type(type_expr)

    def generic_symbol(self, base: str, arguments: Iterable[TypeExpr]) -> str:
        """Return an injective C symbol for a parameterized type."""
        arguments = tuple(arguments)
        legacy_arguments = self._legacy_sequence(arguments)
        if self._safe_base(base) and legacy_arguments is not None:
            suffix = f"_{legacy_arguments}" if legacy_arguments else ""
            return f"btrc_{base}{suffix}"
        return "btrc_" + self._reserved_prefix + "g" + self._encode_name_and_types(base, arguments)

    def specialization_symbol(self, base: str, arguments: Iterable[TypeExpr]) -> str:
        """Validate and spell one concrete generic class specialization."""
        arguments = tuple(arguments)
        self.ensure_supported_generic_arguments(arguments)
        return self.generic_symbol(base, arguments)

    def method_instance_symbol(
        self,
        class_base: str,
        class_arguments: Iterable[TypeExpr],
        method_name: str,
        method_arguments: Iterable[TypeExpr],
    ) -> str:
        """Return a symbol for class- and method-level substitutions."""
        class_arguments = tuple(class_arguments)
        method_arguments = tuple(method_arguments)
        self.ensure_supported_generic_arguments((*class_arguments, *method_arguments))
        class_legacy = self._legacy_sequence(class_arguments)
        method_legacy = self._legacy_sequence(method_arguments)
        if (
            self._safe_base(class_base)
            and self._safe_base(method_name)
            and (class_legacy is not None)
            and (method_legacy is not None)
        ):
            class_part = class_base
            if class_arguments:
                class_part = f"btrc_{class_base}_{class_legacy}"
            method_part = f"_{method_name}"
            if method_legacy:
                method_part += f"_{method_legacy}"
            return class_part + method_part
        payload = self._encode_name_and_types(class_base, class_arguments)
        payload += self._field("m", method_name.encode("utf-8").hex())
        payload += self._encode_types(method_arguments)
        return "btrc_" + self._reserved_prefix + "m" + payload

    def function_pointer_symbol(self, arguments: Iterable[TypeExpr]) -> str:
        """Return an injective typedef name for a function-pointer signature."""
        arguments = tuple(arguments)
        legacy = self._legacy_sequence(arguments)
        if legacy is not None:
            return f"__btrc_fn_{legacy}"
        return f"__btrc_fn_{self._reserved_prefix}f{self._encode_types(arguments)}"

    def _references_names(self, type_expr: TypeExpr, names: frozenset[str]) -> bool:
        if type_expr.base in names:
            return True
        if type_expr.generic_value is not None and ValueGenericEvaluator.expr_references_names(
            type_expr.generic_value, names
        ):
            return True
        return any(self._references_names(argument, names) for argument in type_expr.generic_args or [])

    def _reference_depth(self, type_expr: TypeExpr) -> int:
        depth = type_expr.pointer_depth + int(type_expr.is_array)
        intrinsic_base = type_expr.base in {"string", "Thread", "Mutex"} or type_expr.base in _FUNCTION_POINTER_BASES
        collapse = TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=intrinsic_base)
        return depth - int(collapse) + int(intrinsic_base)

    def _is_void_pointer(self, type_expr: TypeExpr) -> bool:
        return type_expr.base == "void" and self._reference_depth(type_expr) == 1

    def parent_arguments_of(
        self,
        class_info: object,
        arguments: Sequence[TypeExpr],
        *,
        reference_resolver: Callable[[TypeExpr], TypeExpr] | None = None,
    ) -> tuple[TypeExpr, ...]:
        """Compute direct parent generic arguments for one specialization of ``class_info``."""
        parent_args = tuple(getattr(class_info, "parent_generic_args", ()) or ())
        if not parent_args:
            return ()
        params = tuple(getattr(class_info, "generic_params", ()) or ())
        if not params:
            return parent_args
        if len(params) != len(arguments):
            return ()
        substitutions = dict(zip(params, arguments, strict=True))
        resolved: list[TypeExpr] = []
        for argument in parent_args:
            substituted = self.substitute(argument, substitutions, reference_resolver=reference_resolver)
            resolved.append(substituted if substituted is not None else argument)
        return tuple(resolved)

    def ancestor_substitution(
        self,
        class_name: str,
        class_arguments: Sequence[TypeExpr],
        ancestor_name: str,
        class_table: Mapping[str, object],
        *,
        reference_resolver: Callable[[TypeExpr], TypeExpr] | None = None,
    ) -> dict[str, TypeExpr]:
        """Map ``ancestor_name``'s generic parameters from ``class_name<class_arguments>``."""
        current_name = class_name
        current_args = tuple(class_arguments)
        seen: set[str] = set()
        while current_name and current_name not in seen:
            seen.add(current_name)
            info = class_table.get(current_name)
            if info is None:
                break
            params = tuple(getattr(info, "generic_params", ()) or ())
            if current_name == ancestor_name:
                return dict(zip(params, current_args, strict=True)) if len(params) == len(current_args) else {}
            parent_name = getattr(info, "parent", None)
            if not parent_name:
                break
            current_args = self.parent_arguments_of(info, current_args, reference_resolver=reference_resolver)
            current_name = parent_name
        return {}

    def _specialization_is_subtype(
        self,
        child: TypeExpr,
        parent: TypeExpr,
        class_table: Mapping[str, object],
        interface_table: Mapping[str, object],
    ) -> bool:
        pending = [(child.base, tuple(child.generic_args))]
        seen = set()
        while pending:
            name, arguments = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            if name == parent.base:
                if len(arguments) != len(parent.generic_args):
                    return False
                return all(
                    self.shape_key(actual) == self.shape_key(expected)
                    for actual, expected in zip(arguments, parent.generic_args, strict=True)
                )
            info = class_table.get(name) or interface_table.get(name)
            if info is None:
                continue
            direct_parent = getattr(info, "parent", None)
            if direct_parent:
                parent_info = class_table.get(direct_parent) or interface_table.get(direct_parent)
                if parent_info is not None:
                    parent_arity = len(getattr(parent_info, "generic_params", ()))
                    if parent_arity == 0:
                        pending.append((direct_parent, ()))
                    elif direct_parent in class_table:
                        parent_arguments = self.parent_arguments_of(info, arguments)
                        if len(parent_arguments) == parent_arity:
                            pending.append((direct_parent, parent_arguments))
                    elif parent_arity == len(getattr(info, "generic_params", ())) == len(arguments):
                        pending.append((direct_parent, arguments))
            for ancestor in getattr(info, "interfaces", ()) or ():
                if not ancestor:
                    continue
                ancestor_info = class_table.get(ancestor) or interface_table.get(ancestor)
                if ancestor_info is None:
                    continue
                ancestor_arity = len(getattr(ancestor_info, "generic_params", ()))
                current_arity = len(getattr(info, "generic_params", ()))
                if ancestor_arity == 0:
                    ancestor_arguments = ()
                elif ancestor_arity == current_arity == len(arguments):
                    ancestor_arguments = arguments
                else:
                    continue
                pending.append((ancestor, ancestor_arguments))
        return False

    def _is_nominal_subtype(
        self, child: str, parent: str, class_table: Mapping[str, object], interface_table: Mapping[str, object]
    ) -> bool:
        pending = [child]
        seen = set()
        while pending:
            name = pending.pop()
            if name == parent:
                return True
            if name in seen:
                continue
            seen.add(name)
            info = class_table.get(name) or interface_table.get(name)
            if info is None:
                continue
            candidate_parent = getattr(info, "parent", None)
            if candidate_parent:
                pending.append(candidate_parent)
            pending.extend(getattr(info, "interfaces", ()) or ())
        return False

    def _safe_base(self, base: str) -> bool:
        # A readable specialization is spelled btrc_<base>_<arguments>, so the base
        # "gpu" would enter the GPU driver ABI's btrc_gpu_ namespace, which native
        # bindings declare (SourceMacroRules.gpu_driver_name). It takes the encoded
        # spelling instead; a base has no underscore, so no other base can enter it.
        return self._is_ascii_identifier(base) and (not base.startswith(self._reserved_prefix)) and base != "gpu"

    @staticmethod
    def _is_ascii_identifier(value: str) -> bool:
        return bool(
            value
            and value[0].isascii()
            and value[0].isalpha()
            and all(character.isascii() and character.isalnum() for character in value[1:])
        )

    def _legacy_component(self, type_expr: TypeExpr) -> str | None:
        if ValueGenericEvaluator.is_const_generic_encoded(type_expr.base):
            return ValueGenericEvaluator.legacy_const_generic_component(type_expr.base)
        if (
            type_expr.generic_args
            or not self._safe_base(type_expr.base)
            or type_expr.nullable_outer_depth
            or any((getattr(type_expr, flag, False) for flag, _spelling in self._forbidden_generic_flags))
        ):
            return None
        suffix = f"_p{type_expr.pointer_depth}" if type_expr.pointer_depth else ""
        if type_expr.is_nullable:
            suffix += "_n"
        if type_expr.is_array:
            suffix += "_a"
        return type_expr.base + suffix

    def _legacy_sequence(self, arguments: tuple[TypeExpr, ...]) -> str | None:
        components = [self._legacy_component(argument) for argument in arguments]
        if any(component is None for component in components):
            return None
        if len(arguments) > 1 and any(
            argument.pointer_depth or argument.is_nullable or argument.is_array for argument in arguments
        ):
            return None
        return "_".join(component for component in components if component is not None)

    @staticmethod
    def _field(tag: str, text: str) -> str:
        return f"{tag}{len(text)}_{text}"

    def _encode_type(self, type_expr: TypeExpr) -> str:
        base = type_expr.base.encode("utf-8").hex()
        qualifiers = sum(
            (
                1 << index if getattr(type_expr, attribute, False) else 0
                for index, (attribute, _spelling) in enumerate(self._forbidden_generic_flags)
            )
        )
        shape = f"p{type_expr.pointer_depth}n{int(type_expr.is_nullable)}o{type_expr.nullable_outer_depth}a{int(type_expr.is_array)}q{qualifiers}"
        return self._field("b", base) + shape + self._encode_types(type_expr.generic_args or [])

    def _encode_types(self, arguments: Iterable[TypeExpr]) -> str:
        encoded = [self._encode_type(argument) for argument in arguments]
        return f"k{len(encoded)}" + "".join(self._field("t", item) for item in encoded)

    def _encode_name_and_types(self, base: str, arguments: Iterable[TypeExpr]) -> str:
        return self._field("b", base.encode("utf-8").hex()) + self._encode_types(arguments)


C_SCALAR_CALL_RESULTS = {
    "S_ISDIR": "bool",
    "S_ISLNK": "bool",
    "S_ISREG": "bool",
    "WEXITSTATUS": "int",
    "WIFEXITED": "bool",
    "WIFSIGNALED": "bool",
    "WTERMSIG": "int",
}
C_POINTER_CALL_RESULTS = {}
_C_PREDEFINED_STRING_IDENTIFIERS = frozenset({"__DATE__", "__FILE__", "__TIME__"})
_C_PREDEFINED_INT_IDENTIFIERS = frozenset({"__LINE__", "__STDC__", "__STDC_HOSTED__"})
_PRIMITIVE_TYPE_NAMES = frozenset(
    ("void", "bool", "byte", "char", "short", "int", "long", "float", "double", "string", "uint", "unsigned", "signed")
)
_BUILTIN_CAST_BASES = frozenset(("Vector", "List", "Map", "Set", "Array", "Atomic", "Span", "Thread", "Mutex", "Tuple"))
_FUNCTION_POINTER_BASES = frozenset({"__fn_ptr", "__realtime_fn_ptr"})
NONESCAPING_RICH_ENUM_REASON = "its managed payloads are borrowed references that it never retains"
NONESCAPING_STRUCT_REASON = "its managed fields are borrowed references that it never retains"
THREAD_AGGREGATE_RESULT_MESSAGE = (
    "Thread<T> aggregate result type cannot contain string or class references; "
    "return the managed value directly or use a scalar-only aggregate"
)
_RUNTIME_AGGREGATE_BASES = frozenset(("Vector", "List", "Map", "Set", "Array", "Tuple"))
_RUNTIME_TYPE_BASES = frozenset(
    {
        "Array",
        "Atomic",
        "List",
        "Map",
        "MemoryOrder",
        "Mutex",
        "Set",
        "Span",
        "Thread",
        "Tuple",
        "Vector",
        "__fn_ptr",
        "__realtime_fn_ptr",
    }
)
_EXPLICIT_C_TAG_PREFIXES = ("struct ", "enum ", "union ")
_FLOATING_BASES = frozenset(("float", "double", "long double"))
_INTEGRAL_KINDS = {
    "bool": (3, False),
    "byte": (3, False),
    "char": (3, False),
    "signed char": (3, False),
    "unsigned char": (3, False),
    "short": (3, False),
    "short int": (3, False),
    "signed short": (3, False),
    "signed short int": (3, False),
    "unsigned short": (3, False),
    "unsigned short int": (3, False),
    "int": (3, False),
    "signed": (3, False),
    "signed int": (3, False),
    "uint": (3, True),
    "unsigned": (3, True),
    "unsigned int": (3, True),
    "long": (4, False),
    "long int": (4, False),
    "signed long": (4, False),
    "signed long int": (4, False),
    "unsigned long": (4, True),
    "unsigned long int": (4, True),
    "long long": (5, False),
    "long long int": (5, False),
    "signed long long": (5, False),
    "signed long long int": (5, False),
    "unsigned long long": (5, True),
    "unsigned long long int": (5, True),
}
_STANDARD_INTEGER_TYPEDEFS = frozenset(
    (
        "int8_t",
        "uint8_t",
        "int16_t",
        "uint16_t",
        "int32_t",
        "uint32_t",
        "int64_t",
        "uint64_t",
        "int_least8_t",
        "uint_least8_t",
        "int_least16_t",
        "uint_least16_t",
        "int_least32_t",
        "uint_least32_t",
        "int_least64_t",
        "uint_least64_t",
        "int_fast8_t",
        "uint_fast8_t",
        "int_fast16_t",
        "uint_fast16_t",
        "int_fast32_t",
        "uint_fast32_t",
        "int_fast64_t",
        "uint_fast64_t",
        "intptr_t",
        "uintptr_t",
        "intmax_t",
        "uintmax_t",
        "ptrdiff_t",
        "size_t",
        "wchar_t",
        "char16_t",
        "char32_t",
        "wint_t",
        "sig_atomic_t",
        "ssize_t",
        "pid_t",
        "uid_t",
        "gid_t",
        "off_t",
        "mode_t",
        "dev_t",
        "ino_t",
        "nlink_t",
        "blksize_t",
        "blkcnt_t",
        "time_t",
        "clock_t",
        "suseconds_t",
        "useconds_t",
        "socklen_t",
        "tcflag_t",
    )
)
_PORTABLE_WIDTH_TYPEDEFS = frozenset(
    {
        "int8_t",
        "uint8_t",
        "int16_t",
        "uint16_t",
        "int32_t",
        "uint32_t",
        "int64_t",
        "uint64_t",
        "int_least8_t",
        "uint_least8_t",
        "int_least16_t",
        "uint_least16_t",
        "int_least32_t",
        "uint_least32_t",
        "int_least64_t",
        "uint_least64_t",
    }
)
_ABI_DEPENDENT_INTEGER_TYPEDEFS = _STANDARD_INTEGER_TYPEDEFS - _PORTABLE_WIDTH_TYPEDEFS
_UNSIGNED_TYPEDEFS = frozenset(
    (
        "uint8_t",
        "uint16_t",
        "uint32_t",
        "uint64_t",
        "uint_least8_t",
        "uint_least16_t",
        "uint_least32_t",
        "uint_least64_t",
        "uint_fast8_t",
        "uint_fast16_t",
        "uint_fast32_t",
        "uint_fast64_t",
        "uintptr_t",
        "uintmax_t",
        "size_t",
        "uid_t",
        "gid_t",
        "mode_t",
        "dev_t",
        "ino_t",
        "nlink_t",
        "useconds_t",
        "socklen_t",
        "tcflag_t",
    )
)
_RESULT_BASE = {
    (3, False): "int",
    (3, True): "uint",
    (4, False): "long",
    (4, True): "unsigned long",
    (5, False): "long long",
    (5, True): "unsigned long long",
}
COMPARISON_OPERATORS = frozenset(("==", "!=", "<", ">", "<=", ">="))
EQUALITY_OPERATORS = frozenset(("==", "!="))
GENERIC_COMPARISON_INTRINSICS = {"__btrc_eq": "==", "__btrc_lt": "<", "__btrc_gt": ">"}
GENERIC_INTRINSICS = frozenset((*GENERIC_COMPARISON_INTRINSICS, "__btrc_hash"))
STRING_METHODS: dict[str, StringMethod] = {
    "len": StringMethod("int"),
    "byteLen": StringMethod("int"),
    "length": StringMethod("int"),
    "charLen": StringMethod("int", "__btrc_charLen"),
    "equals": StringMethod("bool", argument_types=("string",)),
    "contains": StringMethod("bool", "__btrc_strContains", argument_types=("string",)),
    "startsWith": StringMethod("bool", "__btrc_startsWith", argument_types=("string",)),
    "endsWith": StringMethod("bool", "__btrc_endsWith", argument_types=("string",)),
    "indexOf": StringMethod("int", "__btrc_indexOf", argument_types=("string",)),
    "lastIndexOf": StringMethod("int", "__btrc_lastIndexOf", argument_types=("string",)),
    "find": StringMethod("int", "__btrc_find", argument_types=("string", "int")),
    "count": StringMethod("int", "__btrc_count", argument_types=("string",)),
    "charAt": StringMethod("char", "__btrc_charAt", argument_types=("int",)),
    "isEmpty": StringMethod("bool", "__btrc_isEmpty"),
    "isBlank": StringMethod("bool", "__btrc_isBlank"),
    "isUpper": StringMethod("bool", "__btrc_isUpper"),
    "isLower": StringMethod("bool", "__btrc_isLower"),
    "isAlnum": StringMethod("bool", "__btrc_isAlnumStr"),
    "isDigit": StringMethod("bool", "__btrc_isDigitStr"),
    "isAlpha": StringMethod("bool", "__btrc_isAlphaStr"),
    "trim": StringMethod("string", "__btrc_trim", tracked=True),
    "lstrip": StringMethod("string", "__btrc_lstrip", tracked=True),
    "rstrip": StringMethod("string", "__btrc_rstrip", tracked=True),
    "toUpper": StringMethod("string", "__btrc_toUpper", tracked=True),
    "toLower": StringMethod("string", "__btrc_toLower", tracked=True),
    "substring": StringMethod("string", "__btrc_substring", tracked=True, argument_types=("int", "int")),
    "replace": StringMethod("string", "__btrc_replace", tracked=True, argument_types=("string", "string")),
    "repeat": StringMethod("string", "__btrc_repeat", tracked=True, argument_types=("int",)),
    "reverse": StringMethod("string", "__btrc_reverse", tracked=True),
    "capitalize": StringMethod("string", "__btrc_capitalize", tracked=True),
    "title": StringMethod("string", "__btrc_title", tracked=True),
    "swapCase": StringMethod("string", "__btrc_swapCase", tracked=True),
    "padLeft": StringMethod("string", "__btrc_padLeft", tracked=True, argument_types=("int", "char")),
    "padRight": StringMethod("string", "__btrc_padRight", tracked=True, argument_types=("int", "char")),
    "center": StringMethod("string", "__btrc_center", tracked=True, argument_types=("int", "char")),
    "zfill": StringMethod("string", "__btrc_zfill", tracked=True, argument_types=("int",)),
    "removePrefix": StringMethod("string", "__btrc_removePrefix", tracked=True, argument_types=("string",)),
    "removeSuffix": StringMethod("string", "__btrc_removeSuffix", tracked=True, argument_types=("string",)),
    "split": StringMethod("string*", "__btrc_split", argument_types=("string",)),
    "toInt": StringMethod("int"),
    "toFloat": StringMethod("float"),
    "toDouble": StringMethod("double"),
    "toLong": StringMethod("long"),
    "toBool": StringMethod("bool"),
}
STRING_CONVERSIONS: dict[str, tuple[str, str | None]] = {
    "toInt": ("__btrc_parseInt", None),
    "toFloat": ("strtof", None),
    "toDouble": ("strtod", None),
    "toLong": ("__btrc_parseLong", None),
    "toBool": ("__btrc_parseBool", None),
}
_INTRINSIC_REFERENCE_BASES = frozenset(
    {"Array", "List", "Map", "Mutex", "Set", "Thread", "Vector", "__fn_ptr", "__realtime_fn_ptr", "string"}
)


class TypeSystem:
    """Canonical semantic types, inference, conversions, and operators."""

    def __init__(
        self,
        session: AnalysisSession,
        index: DeclarationIndex,
        *,
        numeric_literals: NumericLiteralSemantics | None = None,
        type_identity: TypeIdentity | None = None,
    ) -> None:
        self.session = session
        self.index = index
        self._numeric_literals = numeric_literals if numeric_literals is not None else NumericLiteralSemantics()
        self._type_identity = type_identity if type_identity is not None else TypeIdentity()
        self._operator_types = OperatorSemantics(
            self._type_identity,
            class_table=index.class_table,
            interface_table=index.interface_table,
            enum_names=index.enum_table,
        )
        self._index_protocols = IndexedProtocolResolver(self._type_identity, index.class_table)
        # One report per wrong tag site: declared types are walked more than once.
        self._reported_tags: set[tuple[str, int, int]] = set()
        # GpuTypedCalls, which checks a written GPURenderPipeline<V, P>; set
        # by SemanticAnalyzer once GpuAnalyzer exists.
        self.gpu_typed_calls = None

    # Record members (C11 6.7.2.1). Every walk over a struct's or union's
    # members goes through these class methods; the record-member contract
    # test refuses a raw ``StructDecl.fields`` walk anywhere else.

    @staticmethod
    def record_keyword(record) -> str:
        """The C keyword that declares ``record``: ``struct`` or ``union``."""
        return "union" if record.is_union else "struct"

    @staticmethod
    def record_tag_name(base: str) -> str:
        """The record a by-value base names: ``struct S`` and ``union U`` name
        ``S`` and ``U``. A canonical base already went through the tag alias
        rows; this reads one that may not have."""
        for prefix in ("struct ", "union "):
            if base.startswith(prefix):
                return base[len(prefix) :]
        return base

    @classmethod
    def is_identity_typedef(cls, declaration, records, enums) -> bool:
        """A plain source alias of its own declared C tag is a redeclaration."""
        if not isinstance(declaration, TypedefDecl) or isinstance(declaration.source_file, NativeHeaderSource):
            return False
        original = declaration.original
        if original != TypeExpr(base=original.base):
            return False
        record = records.get(declaration.alias)
        if record is not None and not isinstance(record.source_file, NativeHeaderSource):
            return original.base == f"{cls.record_keyword(record)} {declaration.alias}"
        return declaration.alias in enums and original.base == f"enum {declaration.alias}"

    @classmethod
    def record_declarators(cls, record) -> tuple:
        """Every member declarator of a record or anonymous member, in source
        order: named fields, unnamed bit-fields and anonymous members. Only
        layout (emission and its type dependencies) reads unnamed bit-fields;
        semantic walks read ``record_members`` or ``record_fields``."""
        return tuple(record.fields)

    @classmethod
    def record_members(cls, record) -> tuple:
        """The direct members, which are also the positional initializer slots:
        named ``FieldDef``s and ``AnonymousMember``s. An unnamed bit-field is
        not a member (C11 6.7.2.1p12)."""
        return tuple(member for member in record.fields if isinstance(member, AnonymousMember) or member.name)

    @classmethod
    def record_named_members(cls, record) -> tuple[tuple, ...]:
        """Every named member as its member path, flattened through anonymous
        members (C11 6.7.2.1p13): the anonymous members it is reached through,
        then the ``FieldDef`` itself."""
        paths: list[tuple] = []
        for member in cls.record_members(record):
            if isinstance(member, AnonymousMember):
                paths.extend((member, *path) for path in cls.record_named_members(member))
            else:
                paths.append((member,))
        return tuple(paths)

    @classmethod
    def record_fields(cls, record) -> tuple[FieldDef, ...]:
        """Every named member's ``FieldDef``, flattened, in declaration order."""
        return tuple(path[-1] for path in cls.record_named_members(record))

    @classmethod
    def record_member_path(cls, record, name: str) -> tuple | None:
        """The member path of the named member ``name``, or ``None``."""
        if not name:
            return None
        return next((path for path in cls.record_named_members(record) if path[-1].name == name), None)

    @classmethod
    def record_member(cls, record, name: str) -> FieldDef | None:
        """The named member ``name``, found through anonymous members too."""
        path = cls.record_member_path(record, name)
        return path[-1] if path is not None else None

    @classmethod
    def is_flexible_array_member(cls, member) -> bool:
        """Whether a record member is declared ``T name[]`` (C11 6.7.2.1p18).

        P1 refuses the ``T[] name`` spelling in record bodies, so an unsized
        array on a ``FieldDef``'s own type is always this declarator; a
        typedef never makes one. Placement is validated separately."""
        return (
            isinstance(member, FieldDef)
            and member.type is not None
            and member.type.is_array
            and member.type.array_size is None
        )

    def flexible_array_value_struct(self, type_expr, excluded=frozenset()) -> str | None:
        """The struct with a flexible array member that ``type_expr`` holds by
        value, directly or through a generic argument, or ``None``. Names in
        ``excluded`` are type parameters, never the structs they are named like."""
        if type_expr is None or type_expr.base in excluded:
            return None
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return None
        if canonical.pointer_depth == 0:
            name = canonical.base.removeprefix("struct ")
            if self.flexible_array_member(self.index.struct_table.get(name)) is not None:
                return name
        for argument in canonical.generic_args:
            found = self.flexible_array_value_struct(argument, excluded)
            if found is not None:
                return found
        return None

    @classmethod
    def flexible_array_member(cls, record) -> FieldDef | None:
        """The flexible array member of a complete record, or ``None``."""
        if record is None or record.is_forward:
            return None
        return next((field for field in cls.record_fields(record) if cls.is_flexible_array_member(field)), None)

    @classmethod
    def complete_member_record(cls, member_type, tables):
        """The complete record a by-value member type names, for designator
        chains; ``tables`` carries ``struct_table`` and ``typedef_table``."""
        canonical = cls.canonical_declaration_type(member_type, tables.typedef_table)
        if canonical is None or canonical.pointer_depth > 0 or canonical.is_array:
            return None
        declaration = tables.struct_table.get(TypeSystem.record_tag_name(canonical.base))
        return declaration if declaration is not None and not declaration.is_forward else None

    @staticmethod
    def has_designators(initializer) -> bool:
        return isinstance(initializer, BraceInitializer) and any(entry.parts for entry in initializer.entries)

    @classmethod
    def plan_initializer_slots(
        cls, record, initializer, tables, index_values=None, bound_values=None
    ) -> InitializerSlotPlan:
        """Map each brace element to a member path of ``record`` (C11 6.7.9p17).

        Positional elements fill the direct members in order (only the first
        member of a union); an anonymous member is one slot that takes its own
        braces, and unnamed bit-fields take none. A designated element names
        a flattened member, and its chain continues through nested records
        (resolved through ``tables``) and array elements (the
        ``IndexDesignator`` itself is the step). A positional element after a
        designated one continues within that subobject before advancing to
        the enclosing record's next member. Only a brace
        initializer carries designations.
        """
        if isinstance(record, TypeExpr) and record.is_array:
            return cls._plan_array_initializer_slots(record, initializer, tables, index_values, bound_values)
        members = cls.record_members(record)
        capacity = min(len(members), 1) if record.is_union else len(members)
        designations = initializer.entries if isinstance(initializer, BraceInitializer) else []
        slots: list[InitializerSlot] = []
        excess = 0
        cursor = 0
        continuation = None
        anonymous_continuation = False
        problems = []
        if index_values is None:
            index_values = getattr(tables, "designator_index_values", {})
        if bound_values is None:
            bound_values = getattr(tables, "array_bound_values", {})
        for position, element in enumerate(initializer.elements):
            parts = designations[position].parts if position < len(designations) else []
            if parts:
                before = len(problems)
                slot = cls._designated_slot(record, element, parts, tables, problems, index_values, bound_values)
                if slot is None:
                    if len(problems) == before:
                        excess += 1
                    continue
                for previous in slots:
                    conflict = cls._initializer_path_conflict(
                        record, previous, slot, tables, index_values, bound_values
                    )
                    if conflict is not None:
                        problems.append((conflict, slot.site))
                        break
                slots.append(slot)
                cursor = cls.member_position(members, slot.path[0]) + 1
                continuation = cls._next_nested_initializer_slot(record, slot, tables, index_values, bound_values)
                anonymous_continuation = any(isinstance(step, AnonymousMember) for step in slot.path)
                continue
            if anonymous_continuation:
                problems.append(
                    (
                        "A positional initializer cannot follow a designator into an anonymous member; designate the next member",
                        element,
                    )
                )
                continue
            if continuation is None and cursor >= capacity:
                excess += 1
                continue
            if continuation is not None:
                slot = InitializerSlot(element, continuation.path, continuation.type, element)
            else:
                member = members[cursor]
                cursor += 1
                slot = InitializerSlot(
                    element, (member,), None if isinstance(member, AnonymousMember) else member.type, element
                )
            continuation = cls._next_nested_initializer_slot(record, slot, tables, index_values, bound_values)
            for previous in slots:
                conflict = cls._initializer_path_conflict(record, previous, slot, tables, index_values, bound_values)
                if conflict is not None:
                    problems.append((conflict, element))
                    break
            slots.append(slot)
        return InitializerSlotPlan(initializer, tuple(slots), capacity, excess, record, tuple(problems))

    @classmethod
    def _plan_array_initializer_slots(cls, target, initializer, tables, index_values, bound_values):
        if index_values is None:
            index_values = getattr(tables, "designator_index_values", {})
        if bound_values is None:
            bound_values = getattr(tables, "array_bound_values", {})
        canonical = cls.canonical_declaration_type(target, tables.typedef_table)
        bound = cls.initializer_array_bound(canonical, bound_values)
        slots, problems = [], []
        cursor = extent = 0
        continuation = None
        entries = initializer.entries if isinstance(initializer, BraceInitializer) else []
        for position, element in enumerate(initializer.elements):
            parts = entries[position].parts if position < len(entries) else []
            if parts:
                slot = cls._designated_slot(target, element, parts, tables, problems, index_values, bound_values)
                if slot is None:
                    continue
                cursor = cls.initializer_index_value(slot.path[0], index_values) + 1
            elif continuation is not None:
                slot = InitializerSlot(element, continuation.path, continuation.type, element)
            else:
                if cursor > 2**63 - 1 or (bound is not None and cursor >= bound):
                    name = cls.initializer_storage_name(canonical, bound_values)
                    problems.append((f"Initializer element for index {cursor} is outside '{name}'", element))
                    cursor += 1
                    continue
                step = IndexDesignator(index=IntLiteral(value=cursor), line=element.line, col=element.col)
                slot = InitializerSlot(element, (step,), cls.strip_outer_storage(canonical, array=True), element)
                cursor += 1
            for previous in slots:
                conflict = cls._initializer_path_conflict(target, previous, slot, tables, index_values, bound_values)
                if conflict is not None:
                    problems.append((conflict, slot.site))
                    break
            slots.append(slot)
            extent = max(extent, cursor)
            continuation = cls._next_nested_initializer_slot(target, slot, tables, index_values, bound_values)
        return InitializerSlotPlan(initializer, tuple(slots), bound or 0, 0, target, tuple(problems), extent)

    @classmethod
    def _next_nested_initializer_slot(cls, target, slot, tables, index_values, bound_values):
        """Resume a nested designation, climbing exhausted arrays and records.

        The caller owns the outer cursor. A union has no following member,
        and an aggregate sibling remains one slot requiring its own braces.
        """
        if len(slot.path) < 2:
            return None
        parents = []
        for step in slot.path:
            parents.append(target)
            if isinstance(step, IndexDesignator):
                target = cls.strip_outer_storage(
                    cls.canonical_declaration_type(target, tables.typedef_table), array=True
                )
            else:
                target = step if isinstance(step, AnonymousMember) else step.type
        for depth in range(len(slot.path) - 1, 0, -1):
            parent = parents[depth]
            step = slot.path[depth]
            if isinstance(step, IndexDesignator):
                canonical = cls.canonical_declaration_type(parent, tables.typedef_table)
                index = cls.initializer_index_value(step, index_values) + 1
                bound = cls.initializer_array_bound(canonical, bound_values)
                if index > 2**63 - 1 or (bound is not None and index >= bound):
                    continue
                member = IndexDesignator(index=IntLiteral(value=index), line=step.line, col=step.col)
                member_type = cls.strip_outer_storage(canonical, array=True)
            else:
                record = cls.complete_member_record(parent, tables) if isinstance(parent, TypeExpr) else parent
                if record is None or record.is_union:
                    continue
                members = cls.record_members(record)
                index = cls.member_position(members, step) + 1
                if index >= len(members):
                    continue
                member = members[index]
                member_type = None if isinstance(member, AnonymousMember) else member.type
            return InitializerSlot(slot.element, (*slot.path[:depth], member), member_type, slot.site)
        return None

    @staticmethod
    def initializer_index_value(step, index_values):
        if id(step) in index_values:
            return index_values[id(step)]
        return step.index.value if isinstance(step.index, IntLiteral) else None

    @classmethod
    def _initializer_path_conflict(
        cls, record, previous, current, tables, index_values, bound_values=None
    ) -> str | None:
        array_target = isinstance(record, TypeExpr) and record.is_array
        parent_record = None if array_target else record
        parent_type = record if array_target else None
        for depth, (left, right) in enumerate(zip(previous.path, current.path)):
            same = left is right
            if isinstance(left, IndexDesignator) and isinstance(right, IndexDesignator):
                left_value = cls.initializer_index_value(left, index_values)
                same = left_value is not None and left_value == cls.initializer_index_value(right, index_values)
            if not same:
                if parent_record is None or not parent_record.is_union:
                    return None
                left_name = cls.initializer_member_name(previous, depth)
                right_name = cls.initializer_member_name(current, depth)
                return (
                    f"Union '{getattr(parent_record, 'name', '') or getattr(record, 'name', '')}' initializer sets both '{left_name}' and '{right_name}'; "
                    "a union initializer sets one member"
                )
            if isinstance(left, AnonymousMember):
                parent_record, parent_type = left, None
            elif isinstance(left, IndexDesignator):
                parent_type = cls.strip_outer_storage(parent_type, array=True)
                parent_record = cls.complete_member_record(parent_type, tables)
            else:
                parent_type = cls.canonical_declaration_type(left.type, tables.typedef_table)
                parent_record = cls.complete_member_record(parent_type, tables)
        if array_target:
            first = previous.site or previous.element
            value = cls.initializer_index_value(current.path[0], index_values)
            name = cls.initializer_storage_name(
                record, bound_values if bound_values is not None else getattr(tables, "array_bound_values", {})
            )
            return (
                f"Index {value} of '{name}' is initialized more than once "
                f"(first at {first.line}:{first.col}); each element may be initialized once"
            )
        member = next(step for step in (*previous.path, *current.path) if isinstance(step, FieldDef))
        first = previous.site or previous.element
        return (
            f"Field '{member.name}' of {cls.record_keyword(record)} '{getattr(record, 'name', '')}' is initialized more than once "
            f"(first at {first.line}:{first.col}); each member may be initialized once"
        )

    @classmethod
    def initializer_member_name(cls, slot, depth):
        step = slot.path[depth]
        if not isinstance(step, AnonymousMember):
            return step.name
        for nested in slot.path[depth + 1 :]:
            if isinstance(nested, FieldDef):
                return nested.name
        return "anonymous " + cls.record_keyword(step)

    @classmethod
    def zero_filled_members(cls, record, plan: InitializerSlotPlan) -> tuple:
        """The direct members a static initializer list zero-fills: those after
        the plan's last initialized slot. A union's initializer names exactly
        one member, so it fills none (a second element would be excess)."""
        if record.is_union:
            return ()
        members = cls.record_members(record)
        last = max((cls.member_position(members, slot.path[0]) for slot in plan.slots), default=-1)
        return members[last + 1 :]

    @staticmethod
    def member_position(members, member) -> int:
        """The position of ``member`` (by identity) among ``members``, or -1."""
        return next((index for index, candidate in enumerate(members) if candidate is member), -1)

    @classmethod
    def _designated_slot(
        cls, record, element, parts, tables, problems, index_values, bound_values
    ) -> InitializerSlot | None:
        current_record = None if isinstance(record, TypeExpr) else record
        slot_type = record if isinstance(record, TypeExpr) else TypeExpr(base=getattr(record, "name", ""))
        steps = []
        for part in parts:
            if isinstance(part, FieldDesignator):
                nested = current_record or cls.complete_member_record(slot_type, tables)
                if nested is None:
                    name = cls.initializer_storage_name(slot_type, bound_values)
                    problems.append(
                        (
                            f"Designator '.{part.field}' needs a struct or union, but the initialized type is '{name}'",
                            part,
                        )
                    )
                    return None
                nested_path = cls.record_member_path(nested, part.field)
                if nested_path is None:
                    problems.append(
                        (
                            f"{cls.record_keyword(nested).capitalize()} '{getattr(nested, 'name', '')}' has no field '{part.field}'",
                            part,
                        )
                    )
                    return None
                steps.extend(nested_path)
                slot_type = nested_path[-1].type
            else:
                value = cls.initializer_index_value(part, index_values)
                if value is None:
                    return None
                if slot_type is None or not slot_type.is_array:
                    name = cls.initializer_storage_name(slot_type, bound_values)
                    problems.append(
                        (f"Designator '[{value}]' needs an array, but the initialized type is '{name}'", part)
                    )
                    return None
                canonical = cls.canonical_declaration_type(slot_type, tables.typedef_table)
                if canonical is None or not canonical.is_array:
                    return None
                bound = cls.initializer_array_bound(canonical, bound_values)
                if value < 0 or (bound is not None and value >= bound):
                    name = cls.initializer_storage_name(canonical, bound_values)
                    problems.append((f"Array designator index {value} is outside '{name}'", part))
                    return None
                steps.append(part)
                slot_type = cls.strip_outer_storage(canonical, array=True)
            current_record = None
        return InitializerSlot(element, tuple(steps), slot_type, parts[0])

    @staticmethod
    def initializer_array_bound(type_expr, bound_values) -> int | None:
        """Read an analyzed bound, including a native declaration's literal."""
        bound = type_expr.array_size
        return bound.value if isinstance(bound, IntLiteral) else bound_values.get(id(bound))

    @classmethod
    def initializer_storage_name(cls, type_expr, bound_values) -> str:
        """Describe the current subobject, retaining its known array extent."""
        if type_expr is None:
            return "<unknown>"
        name = cls.record_tag_name(type_expr.base)
        if type_expr.generic_args:
            name += (
                "<" + ", ".join(cls.initializer_storage_name(arg, bound_values) for arg in type_expr.generic_args) + ">"
            )
        name += "*" * type_expr.pointer_depth
        if type_expr.is_array:
            bound = cls.initializer_array_bound(type_expr, bound_values)
            name += f"[{bound if bound is not None else ''}]"
        return name

    @classmethod
    def initializer_slots(
        cls, plans: Mapping[int, InitializerSlotPlan], tables, record, initializer
    ) -> InitializerSlotPlan:
        """The analyzer's recorded plan for ``initializer``; an initializer the
        analyzer never typed as this record (a generic body's ``T x = {...}``)
        is planned again here, identically."""
        plan = plans.get(id(initializer))
        if (
            plan is not None
            and plan.initializer is initializer
            and (plan.target is record or (isinstance(record, TypeExpr) and plan.target == record))
        ):
            return plan
        return cls.plan_initializer_slots(record, initializer, tables)

    @classmethod
    def initializer_leaf_slots(cls, plans, tables, record, initializer, problems=None) -> tuple[InitializerSlot, ...]:
        """Typed leaves in evaluation order, with anonymous brace slots expanded."""
        result = []
        plan = cls.initializer_slots(plans, tables, record, initializer)
        if problems is not None:
            problems.extend(plan.problems)
            if plan.excess:
                problems.append(("Initializer has more elements than the concrete target has fields", initializer))
        for slot in plan.slots:
            if isinstance(slot.member, AnonymousMember) and isinstance(slot.element, BraceInitializer):
                for nested in cls.initializer_leaf_slots(plans, tables, slot.member, slot.element, problems):
                    result.append(InitializerSlot(nested.element, (*slot.path, *nested.path), nested.type))
            else:
                result.append(slot)
        return tuple(result)

    @classmethod
    def record_has_anonymous_members(cls, record) -> bool:
        return any(isinstance(member, AnonymousMember) for member in cls.record_members(record))

    def function_pointer_signature(self, type_expr):
        """Return the canonical callable shape: return type followed by parameters."""
        canonical = self.canonical_type(type_expr)
        if (
            canonical is None
            or canonical.base not in _FUNCTION_POINTER_BASES
            or canonical.pointer_depth != 0
            or canonical.is_array
            or (not canonical.generic_args)
        ):
            return None
        return canonical.generic_args

    def is_function_pointer_word(self, type_expr) -> bool:
        """Whether a value is one C function-pointer word.

        That is a ``CFunction`` or ``RealtimeFunction``, or the nullable
        ``CFunction<...>?``, whose ``?`` collapses into the same word. A
        pointer to one, or an array of them, is an object pointer.
        """
        canonical = self.canonical_type(type_expr)
        return bool(
            canonical is not None
            and canonical.base in _FUNCTION_POINTER_BASES
            and canonical.generic_args
            and not canonical.is_array
            and self.semantic_pointer_depth(canonical) == 1
        )

    def is_nullable_function_pointer(self, type_expr) -> bool:
        """Whether a value is the nullable function pointer ``CFunction<...>?``."""
        canonical = self.canonical_type(type_expr)
        return bool(self.is_function_pointer_word(canonical) and canonical.pointer_depth == 1)

    def callable_signature(self, type_expr):
        """The ``(return, params...)`` a call through this value uses.

        A ``CFunction<...>?`` is callable once the flow proves it non-null; the
        call site, not this shape, checks that.
        """
        return self.declaration_callable_signature(type_expr, self.index.typedef_table)

    @classmethod
    def declaration_callable_signature(cls, type_expr, typedefs):
        """Resolve a declared callable without mutable analysis state."""
        canonical = cls.canonical_declaration_type(type_expr, typedefs)
        if (
            canonical is None
            or canonical.base not in _FUNCTION_POINTER_BASES
            or canonical.is_array
            or not canonical.generic_args
        ):
            return None
        depth = canonical.pointer_depth - int(cls.nullable_collapses_reference_layer(canonical, base_is_reference=True))
        return canonical.generic_args if depth == 0 else None

    def function_object_pointer_hint(self, target, source) -> str:
        """Explain a refused conversion between a function pointer and ``void*``.

        C11 converts a function pointer to no object pointer and back, neither
        implicitly nor, in strict C11, by a cast (6.3.2.3).
        """

        def void_pointer(type_expr) -> bool:
            canonical = self.canonical_type(type_expr)
            return bool(
                canonical is not None
                and canonical.base == "void"
                and canonical.pointer_depth > 0
                and not canonical.is_array
            )

        if (self.is_function_pointer_word(target) and void_pointer(source)) or (
            self.is_function_pointer_word(source) and void_pointer(target)
        ):
            return "; C11 has no conversion between a function pointer and an object pointer"
        return ""

    def is_realtime_function_type(self, type_expr) -> bool:
        """Whether a value retains compiler-proven realtime call provenance."""
        canonical = self.canonical_type(type_expr)
        return bool(
            canonical is not None
            and canonical.base == "__realtime_fn_ptr"
            and canonical.pointer_depth == 0
            and not canonical.is_array
            and canonical.generic_args
        )

    @staticmethod
    def function_value_type(declaration) -> TypeExpr:
        """Represent a function value without declaration storage flags."""
        return TypeExpr(
            base="__fn_ptr",
            generic_args=[
                TypeSystem.function_signature_component(declaration.return_type),
                *(TypeSystem.function_signature_component(parameter.type) for parameter in declaration.params),
            ],
        )

    @staticmethod
    def value_type(type_expr: TypeExpr) -> TypeExpr:
        """Copy a value's type without the declaration's storage classes."""
        return replace(type_expr, is_extern=False, is_static=False, is_register=False, is_auto=False)

    @staticmethod
    def function_signature_component(type_expr: TypeExpr) -> TypeExpr:
        return TypeSystem.value_type(type_expr)

    def current_self_type(self) -> TypeExpr | None:
        """Return the specialized receiver type for the active class body."""
        current = self.session.current_class
        if current is None:
            return None
        generic_args = [TypeExpr(base=name) for name in current.generic_params]
        return TypeExpr(base=current.name, generic_args=generic_args, pointer_depth=1)

    def type_shape_key(self, type_expr: TypeExpr) -> tuple:
        """Return the canonical structural identity for a semantic type."""
        return self._type_identity.shape_key(type_expr)

    def generic_instance_key(self, base: str, arguments: Iterable[TypeExpr]) -> tuple:
        """Return the canonical identity of one generic specialization."""
        return self._type_identity.generic_instance_key(base, arguments)

    def type_references_names(self, type_expr: TypeExpr, names: Iterable[str]) -> bool:
        """Whether a recursive type shape still references any given names."""
        return self._type_identity.references_names(type_expr, names)

    def generic_argument_problem(self, type_expr: TypeExpr) -> tuple[str, TypeExpr] | None:
        """Return the first unsupported generic-argument modifier."""
        return self._type_identity.generic_argument_problem(type_expr)

    def is_scalar_string_value(self, type_expr: TypeExpr | None) -> bool:
        """Whether a type is exactly one language string value."""
        return self._type_identity.is_scalar_string(self.canonical_type(type_expr))

    def generic_symbol(self, base: str, arguments: Iterable[TypeExpr]) -> str:
        """Spell the generated C symbol for a parameterized type."""
        return self._type_identity.generic_symbol(base, arguments)

    def method_instance_symbol(
        self,
        class_base: str,
        class_arguments: Iterable[TypeExpr],
        method_name: str,
        method_arguments: Iterable[TypeExpr],
    ) -> str:
        """Spell one concrete generic-method C symbol."""
        return self._type_identity.method_instance_symbol(class_base, class_arguments, method_name, method_arguments)

    def resolve_index_protocol(self, type_expr, *, active_type_params=None) -> IndexedProtocol | None:
        """Resolve a type's indexed-access protocol."""
        return self._index_protocols.resolve(type_expr, active_type_params=active_type_params)

    def has_index_protocol(self, type_expr, *, method: str | None = None, active_type_params=None) -> bool:
        """Whether a type declares an indexed-access protocol of the requested shape."""
        return (
            self._index_protocols.class_info(type_expr, method=method, active_type_params=active_type_params)
            is not None
        )

    def float_literal_type(self, raw: str) -> TypeExpr:
        """Decode a floating literal suffix into its semantic type."""
        return TypeExpr(base=self._numeric_literals.float_type(raw))

    def float_literal_value(self, raw: str) -> float:
        """Decode a floating literal at its C type."""
        return self._numeric_literals.float_value(raw)

    def has_integral_range(self, target_base: str) -> bool:
        """Whether constant conversion to ``target_base`` has known bounds."""
        return self._numeric_literals.has_integral_range(target_base)

    def convert_integral_literal(self, value: int | float, target_base: str) -> int | None:
        """Convert an integral constant under the target type's portable bounds."""
        return self._numeric_literals.convert_integral(value, target_base)

    def comparison_domain(self, operator: str, left: TypeExpr | None, right: TypeExpr | None) -> str:
        """Validate and classify a comparison's operand domain."""
        return self._operator_types.comparison_domain(operator, left, right)

    def hash_domain(self, operand: TypeExpr | None) -> str:
        """Validate and classify one hash operand."""
        return self._operator_types.hash_domain(operand)

    def coalesce_domain(
        self, left: TypeExpr | None, right: TypeExpr | None, *, left_is_optional_value: bool = False
    ) -> str:
        """Validate and classify a null-coalescing expression."""
        return self._operator_types.coalesce_domain(left, right, left_is_optional_value=left_is_optional_value)

    @staticmethod
    def c_predefined_identifier_type(name: str) -> str | None:
        """Return the strict-C11 scalar type of a guaranteed predefined macro."""
        if name in _C_PREDEFINED_STRING_IDENTIFIERS:
            return "const char*"
        if name == "__STDC_VERSION__":
            return "long"
        if name in _C_PREDEFINED_INT_IDENTIFIERS:
            return "int"
        return None

    @staticmethod
    def c_integer_identifier(name: str) -> bool:
        """Whether an identifier is accepted by the C integer-constant seam."""
        return name == "errno" or (name.isupper() and name != "NULL")

    @staticmethod
    def c_opaque_value_identifier(name: str) -> bool:
        """Whether C, rather than btrc, determines an identifier's value type."""
        return name != "errno" and TypeSystem.c_integer_identifier(name)

    def validate_formatted_value(self, type_expr, line, col) -> None:
        """A union cannot be printed or formatted: nothing records which member
        is live (C row 9)."""
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.pointer_depth or canonical.is_array:
            return
        declaration = self.index.struct_table.get(self.record_tag_name(canonical.base))
        if declaration is not None and declaration.is_union:
            self.session.error(
                f"Union '{declaration.name}' cannot be printed or formatted; a union cannot tell which member is "
                "live, so print one of its members",
                line,
                col,
            )

    def tag_keyword_mismatch(self, base: str) -> str | None:
        """The refusal for a C tag that names a declaration of another kind.

        ``union P`` for a btrc or native ``struct P`` (or an enum, class,
        interface, rich enum or typedef ``P``) would compile to a C type that
        is not ``P``. A tag naming nothing, or a generic class or interface
        (whose C names are mangled per instance), stays a trusted foreign C tag.
        """
        keyword, _, name = base.partition(" ")
        if keyword not in ("struct", "union", "enum") or not name or " " in name:
            return None
        declaration = self.index.struct_table.get(name)
        if declaration is not None:
            kind = self.record_keyword(declaration)
        elif name in self.index.enum_table:
            kind = "enum"
        elif name in self.index.rich_enum_table:
            kind = "rich enum"
        elif name in self.index.class_table:
            if self.index.class_table[name].generic_params:
                # A generic class's C names are mangled per instance; it owns
                # no C tag, so a header's `struct ListNode` is its own.
                return None
            kind = "class"
        elif name in self.index.interface_table:
            if self.index.interface_table[name].generic_params:
                return None
            kind = "interface"
        elif name in self.index.typedef_table:
            original = self.index.typedef_table[name]
            if (
                original.base == base
                and not original.pointer_depth
                and not original.is_array
                and not original.generic_args
            ):
                # `typedef struct X X;` for a foreign tag: both spell one type.
                return None
            kind = "typedef"
        else:
            return None
        if kind == keyword:
            return None

        def article(word: str) -> str:
            return f"an {word}" if word in ("enum", "interface") else f"a {word}"

        return f"'{base}' does not name {article(keyword)}: '{name}' is {article(kind)}"

    def validate_tag_keyword(self, type_expr, line=0, col=0) -> bool:
        """Report ``tag_keyword_mismatch`` or unknown enum tag without C source
        evidence for a written type and its generic arguments."""
        if type_expr is None:
            return True
        message = self.tag_keyword_mismatch(type_expr.base)
        if message is not None:
            site = (message, type_expr.line or line, type_expr.col or col)
            if site not in self._reported_tags:
                self._reported_tags.add(site)
                self.session.error(*site)
            return False
        if type_expr.base.startswith("enum ") and not isinstance(self.session.current_source_file, NativeHeaderSource):
            tag_name = type_expr.base[5:]
            if (
                tag_name
                and " " not in tag_name
                and tag_name not in self.index.enum_table
                and type_expr.base not in self.index.typedef_table
                and self.session.current_source_file not in self.session.unmodeled_include_files
            ):
                site = (
                    f"Unknown enum '{tag_name}'; declare it, or import the C source that declares it",
                    type_expr.line or line,
                    type_expr.col or col,
                )
                if site not in self._reported_tags:
                    self._reported_tags.add(site)
                    self.session.error(*site)
                return False
        return all(
            self.validate_tag_keyword(argument, type_expr.line or line, type_expr.col or col)
            for argument in type_expr.generic_args or []
        )

    def validate_cast_target_name(self, expression) -> bool:
        """Reject unknown bare names while preserving explicit C type syntax."""
        target = expression.target_type
        if target is None:
            return False
        if not self.validate_tag_keyword(target, expression.line, expression.col):
            return False
        if target.pointer_depth or target.generic_args or target.is_array or target.is_nullable:
            return True
        base = target.base
        if not base.isidentifier():
            return True
        if base in _PRIMITIVE_TYPE_NAMES or base in _BUILTIN_CAST_BASES:
            return True
        if (
            base in self.index.class_table
            or base in self.index.interface_table
            or base in self.index.enum_table
            or (base in self.index.rich_enum_table)
            or (base in self.index.declared_type_names)
        ):
            return True
        if base in self._jump_type_parameters():
            return True
        if base.endswith("_t"):
            return True
        self.session.error(f"Unknown type '{base}' in cast", expression.line, expression.col)
        return False

    def is_void_value(self, type_expr) -> bool:
        return self._type_identity.is_scalar_void(type_expr)

    def requires_string_conversion(self, target, source) -> bool:
        """Whether assignment compatibility implies a runtime toString call."""
        target = self.canonical_type(target)
        source = self.canonical_type(source)
        return self.requires_class_to_string(target, source)

    @staticmethod
    def is_empty_contextual_literal(expression) -> bool:
        return (
            (isinstance(expression, BraceInitializer) and (not expression.elements))
            or (isinstance(expression, ListLiteral) and (not expression.elements))
            or (isinstance(expression, MapLiteral) and (not expression.entries))
        )

    def element_type(self, iter_type, line, col):
        """Get the element type for for-in iteration."""
        if iter_type is None:
            return None
        if iter_type.base == "string" or (iter_type.base == "char" and iter_type.pointer_depth >= 1):
            return TypeExpr(base="char")
        if iter_type.is_array:
            return self.strip_outer_storage(iter_type, array=True)
        if iter_type.base in {"Array", "List", "Set", "Span", "Vector"} and len(iter_type.generic_args) == 1:
            return iter_type.generic_args[0]
        if iter_type.base == "Map" and len(iter_type.generic_args) == 2:
            return iter_type.generic_args[0]
        if iter_type.base in self.index.class_table:
            cls = self.index.class_table[iter_type.base]
            if "iterGet" in cls.methods:
                result = cls.methods["iterGet"].return_type
                if cls.generic_params and iter_type.generic_args:
                    substitutions = dict(zip(cls.generic_params, iter_type.generic_args))
                    return self.substitute_type(result, substitutions)
                return result
            self.session.error(f"Type '{iter_type.base}' is not iterable", line, col)
            return None
        if iter_type.base in ("int", "float", "double", "bool"):
            self.session.error(f"Type '{iter_type.base}' is not iterable", line, col)
            return None
        return None

    def iterable_value_type(self, iter_type, line, col):
        """Resolve the second binding type for key/value iteration."""
        if iter_type is None:
            return None
        if iter_type.base == "Map" and len(iter_type.generic_args) == 2:
            return iter_type.generic_args[1]
        cls = self.index.class_table.get(iter_type.base)
        method = cls.methods.get("iterValueAt") if cls else None
        if method is None:
            self.session.error(f"Type '{iter_type.base}' does not support key/value iteration", line, col)
            return None
        result = method.return_type
        if cls.generic_params and iter_type.generic_args:
            substitutions = dict(zip(cls.generic_params, iter_type.generic_args))
            result = self.substitute_type(result, substitutions)
        return result

    _ALGEBRAIC_BINARY_BASES: ClassVar[dict[str, str]] = {
        "+": "op_add",
        "-": "op_sub",
        "*": "op_mul",
        "/": "op_div",
    }
    _BINARY_OVERLOADS: ClassVar[dict[str, str]] = {
        "+": "__add__",
        "-": "__sub__",
        "*": "__mul__",
        "/": "__div__",
        "%": "__mod__",
        "==": "__eq__",
        "!=": "__ne__",
        "<": "__lt__",
        ">": "__gt__",
        "<=": "__le__",
        ">=": "__ge__",
    }
    _UNARY_OVERLOADS: ClassVar[dict[str, str]] = {"-": "__neg__"}

    def _operator_match_score(self, expected, actual) -> int | None:
        canonical_expected = self.canonical_type(expected)
        canonical_actual = self.canonical_type(actual)
        if canonical_expected is None or canonical_actual is None:
            return None
        if (
            canonical_expected.base == canonical_actual.base
            and canonical_expected.pointer_depth == canonical_actual.pointer_depth
            and canonical_expected.is_array == canonical_actual.is_array
            and canonical_expected.is_nullable == canonical_actual.is_nullable
            and len(canonical_expected.generic_args) == len(canonical_actual.generic_args)
            and all(
                self._operator_match_score(ea, aa) == 0
                for ea, aa in zip(canonical_expected.generic_args, canonical_actual.generic_args)
            )
        ):
            return 0
        if not self.types_compatible(canonical_expected, canonical_actual):
            return None
        if self.is_floating_type(canonical_expected) and self.is_floating_type(canonical_actual):
            return 1
        if self.is_integral_value(canonical_expected) and self.is_integral_value(canonical_actual):
            return 1
        return 2

    def operator_method(self, receiver_type, operator, *, unary=False, right_type=None):
        """Return an overload and its class substitutions, if one exists."""
        receiver_type = self.canonical_type(receiver_type)
        if receiver_type is None:
            return None
        cls = self.index.class_table.get(receiver_type.base)
        if cls is None:
            return None
        substitutions = {}
        if cls.generic_params and len(receiver_type.generic_args) == len(cls.generic_params):
            substitutions.update(zip(cls.generic_params, receiver_type.generic_args))
        if unary:
            if operator == "-":
                method = cls.methods.get("op_neg") or cls.methods.get("__neg__")
                return (method, substitutions) if method is not None else None
            return None
        base = self._ALGEBRAIC_BINARY_BASES.get(operator)
        if base is not None:
            candidates = [
                m
                for m in cls.methods.values()
                if m.access != "class"
                and (m.name == base or (m.name.startswith(f"{base}__") and not m.name.startswith(f"{base}__static__")))
                and len(m.params) == 1
            ]
            if candidates:
                if right_type is None or len(candidates) == 1:
                    return (candidates[0], substitutions)
                best = None
                best_score = 999
                for candidate in candidates:
                    expected = (
                        self.substitute_type(candidate.params[0].type, substitutions)
                        if substitutions
                        else candidate.params[0].type
                    )
                    score = self._operator_match_score(expected, right_type)
                    if score is not None and score < best_score:
                        best = candidate
                        best_score = score
                return (best, substitutions) if best is not None else None
        method = cls.methods.get(self._BINARY_OVERLOADS.get(operator, ""))
        if method is None:
            return None
        return (method, substitutions)

    def reverse_operator_method(self, left_type, right_type, operator):
        """Return ``(method, substitutions, is_static)`` when ``right_type`` handles ``left_type <op> right_type``."""
        base = self._ALGEBRAIC_BINARY_BASES.get(operator)
        if base is None:
            return None
        canonical_left = self.canonical_type(left_type)
        canonical_right = self.canonical_type(right_type)
        if canonical_left is None or canonical_right is None:
            return None
        cls = self.index.class_table.get(canonical_right.base)
        if cls is None:
            return None
        substitutions = {}
        if cls.generic_params and len(canonical_right.generic_args) == len(cls.generic_params):
            substitutions.update(zip(cls.generic_params, canonical_right.generic_args))
        static_prefix = f"{base}__static__"
        static_candidates = [
            m
            for m in cls.methods.values()
            if m.access == "class" and m.name.startswith(static_prefix) and len(m.params) == 2
        ]
        if static_candidates:
            best = None
            best_score = 999
            for candidate in static_candidates:
                p0 = (
                    self.substitute_type(candidate.params[0].type, substitutions)
                    if substitutions
                    else candidate.params[0].type
                )
                p1 = (
                    self.substitute_type(candidate.params[1].type, substitutions)
                    if substitutions
                    else candidate.params[1].type
                )
                s0 = self._operator_match_score(p0, canonical_left)
                s1 = self._operator_match_score(p1, canonical_right)
                if s0 is not None and s1 is not None and (s0 + s1) < best_score:
                    best = candidate
                    best_score = s0 + s1
            if best is not None:
                return (best, substitutions, True)
        if (
            operator in {"+", "*"}
            and canonical_left.base not in self.index.class_table
            and self.is_numeric_value(canonical_left)
        ):
            forward = self.operator_method(canonical_right, operator, right_type=canonical_left)
            if forward is not None:
                method, subs = forward
                if method.params:
                    expected = self.substitute_type(method.params[0].type, subs) if subs else method.params[0].type
                    if self._operator_match_score(expected, canonical_left) is not None:
                        return (method, subs, False)
        return None

    def operator_return_type(self, receiver_type, operator, *, unary=False, right_type=None):
        resolved = self.operator_method(receiver_type, operator, unary=unary, right_type=right_type)
        if resolved is None and not unary and right_type is not None:
            rev = self.reverse_operator_method(receiver_type, right_type, operator)
            if rev is not None:
                resolved = (rev[0], rev[1])
        if resolved is None:
            return None
        method, substitutions = resolved
        if substitutions:
            return self.substitute_type(method.return_type, substitutions)
        return method.return_type

    def infer_integer_literal_type(self, raw: str, value: int) -> TypeExpr:
        return TypeExpr(base=self._numeric_literals.integer_type(raw, value))

    def collection_literal_type(self, base, generic_args):
        cleaned = [
            replace(arg, is_const=False) if (arg.is_const and arg.pointer_depth == 0 and not arg.is_array) else arg
            for arg in generic_args
        ]
        return TypeExpr(base=base, generic_args=cleaned, pointer_depth=1 if base in self.index.class_table else 0)

    def _contains_mutex_storage(self, type_expr, visiting=frozenset()) -> bool:
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.base == "Mutex":
            return True
        arguments = canonical.generic_args or []
        if canonical.base in _FUNCTION_POINTER_BASES:
            arguments = arguments[1:]
        if any(self._contains_mutex_storage(argument, visiting) for argument in arguments):
            return True
        if canonical.pointer_depth > 0:
            return False
        return any(
            self._contains_mutex_storage(field, nested)
            for field, nested in self._aggregate_field_types(canonical, visiting)
        )

    def contains_span_storage(self, type_expr, visiting=frozenset()) -> bool:
        """Return whether storage transitively contains a borrowed Span owner."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.base == "Span":
            return True
        # A function pointer stores only executable code, not the values passed
        # through its parameter slots. Each slot is still validated below in
        # its own parameter/return domain.
        if canonical.base in _FUNCTION_POINTER_BASES:
            return False
        arguments = canonical.generic_args or []
        if any(self.contains_span_storage(argument, visiting) for argument in arguments):
            return True
        if canonical.pointer_depth > 0:
            return False
        return any(
            self.contains_span_storage(field, nested)
            for field, nested in self._aggregate_field_types(canonical, visiting)
        )

    def nonescaping_rich_enum(self, type_expr) -> str | None:
        """Name the rich enum this type is, if its payloads borrow managed references.

        A rich-enum value never retains its payloads, so one that carries a
        string, class, interface or collection is a lexical borrow like Span<T>.
        """
        canonical = self.canonical_type(type_expr)
        declaration = self.index.rich_enum_table.get(canonical.base) if canonical is not None else None
        if declaration is None:
            return None
        visiting = frozenset({f"rich-enum:{declaration.name}"})
        borrows = any(
            self._payload_borrows_managed_reference(parameter.type, visiting)
            for variant in declaration.variants
            for parameter in variant.params
        )
        return declaration.name if borrows else None

    def _payload_borrows_managed_reference(self, type_expr, visiting) -> bool:
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.is_array:
            return self._payload_borrows_managed_reference(self.strip_outer_storage(canonical, array=True), visiting)
        if self._type_identity.is_scalar_string(canonical):
            return True
        if canonical.pointer_depth <= 1 and (
            canonical.base in self.index.class_table or canonical.base in self.index.interface_table
        ):
            return True
        if canonical.pointer_depth > 0 or canonical.base in _FUNCTION_POINTER_BASES:
            return False
        if canonical.base == "Tuple":
            return any(
                self._payload_borrows_managed_reference(argument, visiting) for argument in canonical.generic_args
            )
        return any(
            self._payload_borrows_managed_reference(field, nested)
            for field, nested in self._aggregate_field_types(canonical, visiting)
        )

    def contains_nonescaping_rich_enum(self, type_expr, visiting=frozenset()) -> str | None:
        """Name a nonescaping rich enum that this storage transitively contains."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return None
        direct = self.nonescaping_rich_enum(canonical)
        if direct is not None:
            return direct
        # Thread<T> results have their own refusal: an aggregate result with a
        # string or class reference, which every nonescaping rich enum carries.
        if canonical.base in _FUNCTION_POINTER_BASES or canonical.base == "Thread":
            return None
        for argument in canonical.generic_args or []:
            contained = self.contains_nonescaping_rich_enum(argument, visiting)
            if contained is not None:
                return contained
        if canonical.pointer_depth > 0:
            return None
        for field, nested in self._aggregate_field_types(canonical, visiting):
            contained = self.contains_nonescaping_rich_enum(field, nested)
            if contained is not None:
                return contained
        return None

    def nonescaping_struct(self, type_expr) -> str | None:
        """Name the struct this by-value type is, if its fields borrow managed references."""
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.pointer_depth > 0 or self.is_active_type_parameter(canonical):
            return None
        name = TypeSystem.record_tag_name(canonical.base)
        declaration = self.index.struct_table.get(name)
        if declaration is None or declaration.is_forward or declaration.is_union:
            return None
        visiting = frozenset({f"struct:{declaration.name}"})
        borrows = any(
            self._payload_borrows_managed_reference(field.type, visiting) for field in self.record_fields(declaration)
        )
        return declaration.name if borrows else None

    def type_borrows_managed_reference(self, type_expr) -> bool:
        """Whether a value expression of this type carries a managed reference without retaining it."""
        return self._payload_borrows_managed_reference(type_expr, frozenset())

    def contains_nonescaping_struct(self, type_expr, visiting=frozenset()) -> str | None:
        """Name a nonescaping struct that this storage transitively contains."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return None
        direct = self.nonescaping_struct(canonical)
        if direct is not None:
            return direct
        if self.nonescaping_rich_enum(canonical) is not None:
            return None
        if canonical.base in _FUNCTION_POINTER_BASES or canonical.base in {
            "Thread",
            "Mutex",
            "SPSCQueue",
            "MPSCQueue",
            "SlabPool",
            "ArenaSlice",
            "OwnedBuffer",
            "AtomicBuffer",
            "Span",
        }:
            return None
        for argument in canonical.generic_args or []:
            contained = self.contains_nonescaping_struct(argument, visiting)
            if contained is not None:
                return contained
        if canonical.pointer_depth > 0:
            return None
        for field, nested in self._aggregate_field_types(canonical, visiting):
            contained = self.contains_nonescaping_struct(field, nested)
            if contained is not None:
                return contained
        return None

    def contains_atomic_storage(self, type_expr, visiting=frozenset()) -> bool:
        """Return whether storage transitively contains a direct Atomic owner."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.base == "Atomic" and canonical.pointer_depth == 0:
            return True
        arguments = canonical.generic_args or []
        if canonical.base in _FUNCTION_POINTER_BASES:
            arguments = arguments[1:]
        if any(self.contains_atomic_storage(argument, visiting) for argument in arguments):
            return True
        if canonical.pointer_depth > 0:
            return False
        return any(
            self.contains_atomic_storage(field, nested)
            for field, nested in self._aggregate_field_types(canonical, visiting)
        )

    def thread_result_contains_unsized_array(self, type_expr, visiting=frozenset()) -> bool:
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.is_array:
            if canonical.array_size is None:
                return True
            canonical = self.strip_outer_storage(canonical, array=True)
        if canonical.pointer_depth > 0:
            return False
        if canonical.base == "Tuple":
            return any(
                self.thread_result_contains_unsized_array(argument, visiting) for argument in canonical.generic_args
            )
        return any(
            self.thread_result_contains_unsized_array(field, nested)
            for field, nested in self._aggregate_field_types(canonical, visiting)
        )

    def is_direct_managed_thread_result(self, type_expr) -> bool:
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.is_array:
            return False
        scalar_string = self._type_identity.is_scalar_string(canonical)
        class_reference = canonical.base in self.index.class_table and canonical.pointer_depth <= 1
        return scalar_string or class_reference

    def thread_result_aggregate_contains_managed_reference(self, type_expr, visiting=frozenset()) -> bool:
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.is_array:
            return self.thread_result_aggregate_contains_managed_reference(
                self.strip_outer_storage(canonical, array=True), visiting
            )
        if self.is_direct_managed_thread_result(canonical):
            return True
        if canonical.pointer_depth > 0:
            return False
        if canonical.base == "Tuple":
            return any(
                self.thread_result_aggregate_contains_managed_reference(argument, visiting)
                for argument in canonical.generic_args
            )
        return any(
            self.thread_result_aggregate_contains_managed_reference(field, nested)
            for field, nested in self._aggregate_field_types(canonical, visiting)
        )

    def _aggregate_field_types(self, canonical, visiting):
        name = TypeSystem.record_tag_name(canonical.base)
        kind = "struct" if name in self.index.struct_table else "rich-enum"
        visit_key = f"{kind}:{name}"
        if visit_key in visiting:
            return ()
        nested_visiting = visiting | {visit_key}
        declaration = self.index.struct_table.get(name)
        if declaration and (not declaration.is_forward):
            return tuple((field.type, nested_visiting) for field in self.record_fields(declaration))
        rich_enum = self.index.rich_enum_table.get(name)
        if rich_enum:
            return tuple(
                (parameter.type, nested_visiting) for variant in rich_enum.variants for parameter in variant.params
            )
        return ()

    def validate_declared_type(
        self, type_expr, subject, line=0, col=0, *, role="object", active_type_params=()
    ) -> None:
        if type_expr is None:
            return
        type_line = type_expr.line or line
        type_col = type_expr.col or col
        self.validate_tag_keyword(type_expr, type_line, type_col)
        self.validate_declaration_specifiers(type_expr, subject, role, type_line, type_col)
        if role == "return" and self._return_type_has_outer_cv_qualifier(type_expr):
            self.session.error(
                f"{subject} cannot carry an outer const/volatile qualifier; C discards qualifiers on returned values",
                type_line,
                type_col,
            )
        self._validate_generic_arity(type_expr, type_expr.base in set(active_type_params))
        if type_expr.is_array and type_expr.base in self.index.typedef_table:
            alias_target = self.canonical_type(self.index.typedef_table[type_expr.base])
            if alias_target is not None and alias_target.is_array and alias_target.array_size is None:
                self.report_type_shape_error(
                    "Nested array composition through typedef is not supported", type_expr, type_line, type_col
                )
        if (
            type_expr.base in self.index.interface_table
            and self.index.interface_table[type_expr.base].generic_params
            and type_expr.base not in set(active_type_params)
        ):
            self.report_type_shape_error(
                f"Generic interface type '{type_expr.base}' cannot be used as a runtime value yet",
                type_expr,
                type_line,
                type_col,
            )
        canonical = self.canonical_type(type_expr)
        if (
            canonical
            and canonical.base == "__realtime_fn_ptr"
            and (
                canonical.pointer_depth != 0
                or canonical.is_array
                or canonical.is_nullable
                or canonical.is_const
                or canonical.is_volatile
            )
        ):
            self.session.error(
                "RealtimeFunction must be one direct, unqualified proof-carrying function pointer",
                type_line,
                type_col,
            )
        if not self.owned_closure_invoke_is_admissible(type_expr, active_type_params):
            self.report_type_shape_error(
                "OwnedClosure<Invoke> requires an exact CFunction<Signature> invoke type",
                type_expr,
                type_line,
                type_col,
            )
        if (
            canonical
            and canonical.base in ("SPSCQueue", "MPSCQueue", "SlabPool", "ArenaSlice")
            and canonical.generic_args
            and canonical.generic_args[0].base not in set(active_type_params)
            and not self.is_realtime_pod(canonical.generic_args[0])
        ):
            self.session.error(
                f"{canonical.base}<T> payload must be realtime POD without managed ownership",
                type_line,
                type_col,
            )
        if (
            canonical
            and canonical.base == "OwnedBuffer"
            and canonical.generic_args
            and canonical.generic_args[0].base not in set(active_type_params)
        ):
            payload = canonical.generic_args[0]
            if not self.is_realtime_pod(payload):
                self.session.error(
                    "OwnedBuffer<T> payload must be realtime POD without managed or atomic ownership",
                    type_line,
                    type_col,
                )
        if (
            canonical
            and canonical.base == "AtomicBuffer"
            and canonical.generic_args
            and canonical.generic_args[0].base not in set(active_type_params)
            and not self.is_atomic_payload(canonical.generic_args[0])
        ):
            self.session.error(
                "AtomicBuffer<T> payload must be bool, int, uint, or a raw pointer",
                type_line,
                type_col,
            )
        if canonical and canonical.base == "Span":
            direct_span = canonical.pointer_depth == 0 and not canonical.is_array
            if not direct_span or canonical.is_const or canonical.is_nullable:
                self.session.error(
                    "Span<T> must be one direct, nonnullable borrowed view",
                    type_line,
                    type_col,
                )
            if direct_span and role in {"field", "stable_field"}:
                self.session.error(f"{subject} cannot store nonescaping Span<T>", type_line, type_col)
            if direct_span and role == "return":
                self.session.error(f"{subject} cannot be nonescaping Span<T>", type_line, type_col)
            if (
                direct_span
                and canonical.generic_args
                and canonical.generic_args[0].base not in set(active_type_params)
                and not self.is_realtime_pod(canonical.generic_args[0])
            ):
                self.session.error(
                    "Span<T> element type must be realtime POD without managed ownership",
                    type_line,
                    type_col,
                )
        if canonical and canonical.base == "Atomic":
            direct_atomic = canonical.pointer_depth == 0 and not canonical.is_array
            if canonical.is_array or canonical.is_const or canonical.is_nullable:
                self.session.error(
                    "Atomic<T> owner type must be direct mutable stable storage",
                    type_line,
                    type_col,
                )
            if direct_atomic and role == "parameter":
                self.session.error("Atomic<T> owner cannot be passed by value; pass Atomic<T>*", type_line, type_col)
            if direct_atomic and role == "return":
                self.session.error("Atomic<T> owner cannot be returned by value", type_line, type_col)
            if direct_atomic and role == "field":
                self.session.error(
                    f"{subject} cannot embed an Atomic<T> owner in shallow copyable storage; "
                    "keep Atomic<T> as a direct class field or local owner",
                    type_line,
                    type_col,
                )
            if (
                canonical.generic_args
                and canonical.generic_args[0].base not in set(active_type_params)
                and not self.is_atomic_payload(canonical.generic_args[0])
            ):
                self.session.error(
                    "Atomic<T> payload must be bool, int, uint, or a raw pointer",
                    type_line,
                    type_col,
                )
        if canonical and canonical.base != "Span" and self.contains_span_storage(canonical):
            self.session.error(
                f"{subject} cannot contain nonescaping Span<T> in aggregate or managed storage",
                type_line,
                type_col,
            )
        if not (canonical and canonical.base in set(active_type_params)):
            self.validate_nonescaping_rich_enum_role(canonical, subject, role, type_line, type_col)
            self.validate_nonescaping_struct_role(canonical, subject, role, type_line, type_col)
        if canonical and canonical.base != "Atomic" and self.contains_atomic_storage(canonical):
            self.session.error(
                f"{subject} cannot embed an Atomic<T> owner in shallow copyable storage; "
                "keep Atomic<T> as a direct class field or local owner",
                type_line,
                type_col,
            )
        if (
            canonical
            and canonical.base == "Mutex"
            and (canonical.pointer_depth > 0 or canonical.is_array or canonical.is_const)
        ):
            self.session.error(
                "Mutex<T> owner type must be one direct mutable handle; pointer, array, and const Mutex shapes are not supported",
                type_line,
                type_col,
            )
        if (
            canonical
            and canonical.base not in {"Mutex", "Thread", "__fn_ptr", "__realtime_fn_ptr"}
            and (canonical.base not in self.index.class_table)
            and self._contains_mutex_storage(canonical)
        ):
            self.session.error(
                f"{subject} cannot embed a Mutex handle in shallow by-value storage; keep Mutex<T> as a direct managed value",
                type_line,
                type_col,
            )
        if (
            canonical
            and canonical.base == "Thread"
            and (canonical.pointer_depth > 0 or canonical.is_array or canonical.is_const or canonical.is_nullable)
        ):
            self.session.error(
                "Thread<T> owner type must be one direct mutable handle; pointer, array, const, and nullable Thread shapes are not supported",
                type_line,
                type_col,
            )
        if role in {"field", "stable_field", "parameter"} and self.contains_thread_storage(type_expr):
            self.session.error(
                f"{subject} cannot own a Thread handle; keep each Thread<T> in one initialized local variable or return it",
                type_line,
                type_col,
            )
        if canonical and canonical.base == "Thread" and canonical.generic_args:
            result_type = canonical.generic_args[0]
            if self.thread_result_contains_unsized_array(result_type):
                self.session.error(
                    "Thread<T> result type cannot contain an unsized array; return a managed collection or another explicitly owned value",
                    type_line,
                    type_col,
                )
            if self.contains_thread_storage(result_type):
                self.session.error("Thread<T> result type cannot contain another Thread handle", type_line, type_col)
            if self._contains_mutex_storage(result_type):
                self.session.error("Thread<T> result type cannot contain a Mutex handle", type_line, type_col)
            if not self.is_direct_managed_thread_result(
                result_type
            ) and self.thread_result_aggregate_contains_managed_reference(result_type):
                self.session.error(
                    THREAD_AGGREGATE_RESULT_MESSAGE,
                    type_line,
                    type_col,
                )
        if role not in {"alias", "return"} and self.is_nonpointer_void_object(canonical):
            self.session.error(f"{subject} cannot have scalar/non-pointer void type", type_line, type_col)
        if not self.is_known_declaration_type(type_expr, active_type_params):
            self.session.error(
                f"{subject} uses unknown by-value type '{self.format_type(type_expr)}'", type_line, type_col
            )
        arguments = type_expr.generic_args or []
        if GpuCallTypes.is_refinement(type_expr, self.index.class_table):
            # GPURenderPipeline<V, P> names two entry points (gpu-native.md 2.10).
            if self.gpu_typed_calls is not None:
                self.gpu_typed_calls.record_refinement(type_expr)
            arguments = []
        for index, argument in enumerate(arguments):
            result_slot = (type_expr.base in _FUNCTION_POINTER_BASES or type_expr.base == "Thread") and index == 0
            parameter_slot = type_expr.base in _FUNCTION_POINTER_BASES and index > 0
            argument_role = "return" if result_slot else "parameter" if parameter_slot else "type-name"
            self.validate_declared_type(
                argument,
                f"Generic argument {index + 1} of {subject}",
                type_line,
                type_col,
                role=argument_role,
                active_type_params=active_type_params,
            )

    def validate_nonescaping_rich_enum_role(self, type_expr, subject, role, line, col) -> None:
        """A borrowing rich enum is a direct lexical local or parameter only.

        Each site reports once: a variable's declared type is checked before its
        initializer, as btrcc does, and again with the rest of its storage rules.
        """
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return
        rich_enum = self.nonescaping_rich_enum(canonical)
        message = None
        if rich_enum is None:
            contained = self.contains_nonescaping_rich_enum(canonical)
            if contained is not None:
                message = (
                    f"{subject} cannot contain nonescaping rich enum '{contained}' in aggregate or managed storage"
                )
        elif canonical.pointer_depth > 0 or canonical.is_array or canonical.is_nullable:
            message = (
                f"Rich enum '{rich_enum}' borrows its managed payloads and must be one direct value; "
                "pointer, nullable and array shapes are not supported"
            )
        elif role in {"field", "stable_field"}:
            message = f"{subject} cannot store nonescaping rich enum '{rich_enum}'; {NONESCAPING_RICH_ENUM_REASON}"
        elif role == "return":
            message = f"{subject} cannot be nonescaping rich enum '{rich_enum}'; {NONESCAPING_RICH_ENUM_REASON}"
        if message is not None:
            self.report_type_shape_error(message, None, line, col)

    def validate_nonescaping_struct_role(self, type_expr, subject, role, line, col) -> None:
        """A shallow struct holding managed fields is a lexical borrow only."""
        canonical = self.canonical_type(type_expr)
        if canonical is None or self.nonescaping_rich_enum(canonical) is not None:
            return
        struct_name = self.nonescaping_struct(canonical)
        message = None
        if struct_name is None:
            contained = self.contains_nonescaping_struct(canonical)
            if contained is not None:
                message = f"{subject} cannot contain nonescaping struct '{contained}' in aggregate or managed storage"
        elif canonical.is_nullable:
            message = f"Struct '{struct_name}' borrows its managed fields and cannot be nullable"
        elif role == "stable_field" or (
            role == "field"
            and not subject.startswith("Struct field ")
            and not subject.startswith("Union field ")
            and not subject.startswith("Rich-enum payload ")
        ):
            message = f"{subject} cannot store nonescaping struct '{struct_name}'; {NONESCAPING_STRUCT_REASON}"
        elif role == "return":
            message = f"{subject} cannot be nonescaping struct '{struct_name}'; {NONESCAPING_STRUCT_REASON}"
        if message is not None:
            self.report_type_shape_error(message, None, line, col)

    def owned_closure_invoke_is_admissible(self, type_expr, active_type_params=()) -> bool:
        """Whether an owned callback's invoke slot is exact or still unresolved."""
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.base != "OwnedClosure" or not canonical.generic_args:
            return True
        invoke_type = self.canonical_type(canonical.generic_args[0])
        if invoke_type is None or invoke_type.base in set(active_type_params):
            return True
        return invoke_type.base == "__fn_ptr" and invoke_type.pointer_depth == 0 and not invoke_type.is_array

    def _validate_generic_arity(self, type_expr, is_active_type_parameter=False) -> None:
        if type_expr is None or GpuCallTypes.is_refinement(type_expr, self.index.class_table):
            return
        expected = None
        if type_expr.base in self.index.class_table:
            expected = len(self.index.class_table[type_expr.base].generic_params)
        elif type_expr.base in self.index.interface_table:
            expected = len(self.index.interface_table[type_expr.base].generic_params)
        elif type_expr.base in {"Array", "Atomic", "List", "Mutex", "Set", "Span", "Thread", "Vector"}:
            expected = 1
        elif type_expr.base == "Map":
            expected = 2
        elif type_expr.base in _FUNCTION_POINTER_BASES:
            expected = None
        if expected is not None and (not is_active_type_parameter) and len(type_expr.generic_args or []) != expected:
            self.report_type_shape_error(
                f"Type '{type_expr.base}' expects {expected} generic argument(s) but got {len(type_expr.generic_args or [])}",
                type_expr,
                type_expr.line,
                type_expr.col,
            )

    def report_type_shape_error(self, message, type_expr, line=0, col=0) -> None:
        error_line = getattr(type_expr, "line", 0) or line
        error_col = getattr(type_expr, "col", 0) or col
        marker = (message, error_line, error_col)
        reported = self.session.reported_type_shape_errors
        if marker in reported:
            return
        reported.add(marker)
        self.session.error(message, error_line, error_col)

    def _return_type_has_outer_cv_qualifier(self, type_expr) -> bool:
        """Whether C would discard a qualifier on the returned value itself.

        Canonicalizing first is insufficient here: flattening a typedef keeps
        the qualifier bit but loses the declarator layer that says whether it
        belongs to the value or to a pointee.  ``const T*`` and ``volatile T*``
        both qualify ``T``, as in C; typedef-inherited qualifiers remain below
        any pointer shell applied at the use site.
        """
        return self._declarator_has_outer_const(type_expr) or self._declarator_has_outer_volatile(type_expr)

    def _declarator_has_outer_const(self, type_expr, seen=frozenset()) -> bool:
        if type_expr is None:
            return False
        target = self._qualifier_typedef_target(type_expr, seen)
        applied_layers = self._qualifier_applied_storage_layers(type_expr, target)
        implicit_pointee = target is None and type_expr.base in {"Mutex", "Thread", "string"}
        if type_expr.is_const and (applied_layers + int(implicit_pointee) == 0):
            return True
        if target is None or applied_layers > 0:
            return False
        return self._declarator_has_outer_const(target, seen | {type_expr.base})

    def _declarator_has_outer_volatile(self, type_expr, seen=frozenset()) -> bool:
        if type_expr is None:
            return False
        classes = ChainMap(self.index.class_table, self.index.interface_table)
        if type_expr.is_volatile and self.volatile_pointer_layers(type_expr, self.index.typedef_table, classes) == 0:
            return True
        target = self._qualifier_typedef_target(type_expr, seen)
        if target is None or self._qualifier_applied_pointer_layers(type_expr, target) > 0:
            return False
        return self._declarator_has_outer_volatile(target, seen | {type_expr.base})

    def _qualifier_typedef_target(self, type_expr, seen):
        if type_expr.generic_args or type_expr.base in seen:
            return None
        return self.index.typedef_table.get(type_expr.base)

    @staticmethod
    def volatile_pointer_layers(type_expr: TypeExpr, typedefs: Mapping[str, TypeExpr], classes: Container[str]) -> int:
        """The pointer layers spelled between an explicit ``volatile`` and the declared object.

        btrc's ``volatile`` qualifies the type spelled before the ``*``s, as C's
        does: ``volatile T* p`` points to a volatile ``T``. A reference base
        (string, a class or interface, a pointer typedef) is that reference
        itself, as C qualifies a typedef'd pointer, and ``?`` on it adds no
        layer. A class reference's pointer is never spelled (``Foo*`` is
        refused), so ``classes`` names the bases whose one layer is implicit.
        """
        if type_expr.base in classes:
            return 0
        target = None if type_expr.generic_args else typedefs.get(type_expr.base)
        reference = type_expr.base in {"string", "Thread", "Mutex", "__fn_ptr", "__realtime_fn_ptr"} or bool(
            target is not None and TypeSystem.resolved_reference_shape(target)
        )
        return type_expr.pointer_depth - int(
            TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=reference)
        )

    @staticmethod
    def _qualifier_applied_storage_layers(type_expr, target) -> int:
        return TypeSystem._qualifier_applied_pointer_layers(type_expr, target) + int(type_expr.is_array)

    @staticmethod
    def _qualifier_applied_pointer_layers(type_expr, target) -> int:
        reference_shape = TypeSystem.resolved_reference_shape(target) if target is not None else False
        return type_expr.pointer_depth - int(
            TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=reference_shape)
        )

    def type_contains_params(self, type_expr, active_type_params) -> bool:
        """Whether ``type_expr`` references any active generic type parameter."""
        if type_expr is None or not active_type_params:
            return False
        if type_expr.base in active_type_params:
            return True
        return any(self.type_contains_params(arg, active_type_params) for arg in type_expr.generic_args)

    def is_scalar_condition_type(self, type_expr) -> bool:
        """Whether ``type_expr`` is a scalar value allowed in boolean conditions."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if self.is_numeric_type(canonical, self.index.enum_table):
            return True
        if canonical.base == "null" or self.is_scalar_string_value(canonical):
            return True
        return bool(
            canonical.pointer_depth > 0
            or canonical.is_array
            or canonical.base in self.index.class_table
            or canonical.base in self.index.interface_table
            or canonical.base in ("Thread", "Mutex", "__fn_ptr", "__realtime_fn_ptr")
        )

    def is_known_declaration_type(self, type_expr, active_type_params=()) -> bool:
        base = type_expr.base
        if (
            ValueGenericEvaluator.is_const_generic_encoded(base)
            or base == "__const_expr"
            or base.isdigit()
            or base in ("true", "false")
        ):
            return True
        if type_expr.pointer_depth > 0 and (not type_expr.generic_args):
            return True
        if base in active_type_params:
            return True
        if base in self.NUMERIC_TYPES or base in {"bool", "string", "void"}:
            return True
        if GpuCatalog.shared().is_cpu_value_name(base) or GpuCatalog.shared().call_type(base) is not None:
            return True
        if base in _RUNTIME_TYPE_BASES or base in HOSTED_ABI.types:
            return True
        if base in self.index.class_table or base in self.index.interface_table:
            return True
        if base in self.index.enum_table or base in self.index.rich_enum_table:
            return True
        if base in self.index.struct_table or base in self.index.typedef_table:
            return True
        if base in self.index.declared_type_names:
            return True
        if base.endswith("_t") or self.is_known_integer_typedef_name(base):
            return True
        return base.startswith(_EXPLICIT_C_TAG_PREFIXES)

    def is_atomic_payload(self, type_expr) -> bool:
        """Whether a value has an exact lock-free C11 atomic representation."""
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.is_array or canonical.is_nullable or canonical.generic_args:
            return False
        if canonical.pointer_depth > 0:
            return (
                canonical.base not in {"string", "Atomic", "Span"}
                and canonical.base not in self.index.class_table
                and canonical.base not in self.index.interface_table
            )
        if canonical.is_const or canonical.is_volatile:
            return False
        return canonical.base in {"bool", "int", "signed", "signed int", "uint", "unsigned", "unsigned int"}

    def is_realtime_pod(self, type_expr, visiting=frozenset()) -> bool:
        """Classify shallow-copyable values usable by borrowed/realtime storage."""
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.is_array or canonical.is_nullable:
            return False
        if canonical.pointer_depth > 0:
            return (
                canonical.base != "string"
                and canonical.base not in self.index.class_table
                and canonical.base not in self.index.interface_table
            )
        if canonical.base == "__realtime_fn_ptr":
            return True
        if canonical.generic_args:
            return False
        if canonical.base == "bool" or canonical.base in self.NUMERIC_TYPES or canonical.base in self.index.enum_table:
            return True
        name = TypeSystem.record_tag_name(canonical.base)
        if name in visiting:
            return False
        declaration = self.index.struct_table.get(name)
        if declaration is None or declaration.is_forward:
            return False
        if declaration.is_union:
            # Every union member is a plain C value (union_member_blocker).
            return True
        for field in self.record_fields(declaration):
            payload = self.canonical_type(field.type)
            if payload is not None and payload.is_array:
                if payload.array_size is None or payload.is_nullable:
                    return False
                payload = self.strip_outer_storage(payload, array=True)
            if not self.is_realtime_pod(payload, visiting | {name}):
                return False
        return True

    def union_member_blocker(self, type_expr, visiting=frozenset()) -> tuple[str, ...] | None:
        """Why a union cannot hold ``type_expr``, or ``None`` for a plain C value.

        A union cannot tell which member is live, so its members are plain C
        values, transitively (``is_realtime_pod`` with C's foreign tags and
        managed-free ``CFunction`` pointers admitted, and ``RealtimeFunction``
        refused). The answer is ``("realtime",)``, ``("managed", type)`` or
        ``("contains", record, field)``. A direct ``Atomic<T>`` is left to the
        existing shallow-storage refusal.
        """
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return None
        while (
            canonical is not None
            and canonical.is_array
            and not canonical.is_nullable
            and canonical.array_size is not None
        ):
            canonical = self.canonical_type(self.strip_outer_storage(canonical, array=True))
        if canonical is None:
            return None
        managed = ("managed", self.format_written_type(type_expr))
        if canonical.base == "__realtime_fn_ptr":
            return ("realtime",)
        if canonical.base == "__fn_ptr":
            if canonical.pointer_depth or canonical.is_array or canonical.is_nullable:
                return managed
            for argument in canonical.generic_args or []:
                argument_type = self.canonical_type(argument)
                if argument_type is not None and argument_type.base == "void" and not argument_type.pointer_depth:
                    continue
                if self.union_member_blocker(argument, visiting) is not None:
                    return managed
            return None
        if canonical.is_array or canonical.is_nullable:
            return managed
        if canonical.base == "Atomic" or self.contains_atomic_storage(canonical):
            return None
        if canonical.pointer_depth > 0:
            if (
                canonical.base == "string"
                or canonical.base in self.index.class_table
                or canonical.base in self.index.interface_table
            ):
                return managed
            return None
        if canonical.generic_args or (canonical.base in _RUNTIME_TYPE_BASES and canonical.base != "MemoryOrder"):
            return managed
        if (
            canonical.base == "string"
            or canonical.base in self.index.class_table
            or canonical.base in self.index.interface_table
            or canonical.base in self.index.rich_enum_table
        ):
            return managed
        name = self.record_tag_name(canonical.base)
        declaration = self.index.struct_table.get(name)
        if declaration is None or declaration.is_forward or name in visiting:
            return None
        for field in self.record_fields(declaration):
            reason = self.union_member_blocker(field.type, visiting | {name})
            if reason is None:
                continue
            if reason[0] == "realtime":
                return reason
            return ("contains", name, field.name if reason[0] == "managed" else reason[2])
        return None

    def is_nonpointer_void_object(self, type_expr) -> bool:
        return self._type_identity.is_scalar_void(type_expr)

    def contains_thread_storage(self, type_expr) -> bool:
        """Whether a concrete value shape contains a uniquely owned handle."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.base == "Thread":
            return True
        arguments = canonical.generic_args or []
        if canonical.base in _FUNCTION_POINTER_BASES:
            arguments = arguments[1:]
        return any(self.contains_thread_storage(argument) for argument in arguments)

    def contains_realtime_function_storage(self, type_expr, visiting=frozenset()) -> bool:
        """Whether a value shape exposes a proof-carrying callback to native code."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        if canonical.base == "__realtime_fn_ptr":
            return True
        if any(
            self.contains_realtime_function_storage(argument, visiting) for argument in canonical.generic_args or []
        ):
            return True
        if canonical.pointer_depth > 0:
            return False
        name = TypeSystem.record_tag_name(canonical.base)
        if name in visiting:
            return False
        declaration = self.index.struct_table.get(name)
        if declaration is None or declaration.is_forward:
            return False
        nested = visiting | {name}
        return any(
            self.contains_realtime_function_storage(field.type, nested) for field in self.record_fields(declaration)
        )

    def validate_declaration_specifiers(self, type_expr, subject, role, line, col) -> None:
        if type_expr is None:
            return
        if type_expr.is_static and type_expr.is_extern:
            self.session.error(f"{subject} cannot be both static and extern", line, col)
        if role in {"parameter", "field", "stable_field"} and (type_expr.is_static or type_expr.is_extern):
            self.session.error(f"{subject} cannot carry static/extern storage qualifiers", line, col)
        if type_expr.is_register:
            if type_expr.is_static or type_expr.is_extern or type_expr.is_auto:
                self.session.error(f"{subject} has more than one storage class", line, col)
            if role not in {"object", "parameter"}:
                self.session.error("'register' is allowed only on block-scope objects and parameters", line, col)
            if not self.register_storage_type(type_expr):
                self.session.error("'register' requires a scalar plain C value or raw pointer", line, col)
        if type_expr.is_auto and (type_expr.is_static or type_expr.is_extern or type_expr.is_register):
            self.session.error(f"{subject} has more than one storage class", line, col)
        if type_expr.is_auto and role != "object":
            if role == "type-name":
                message = "'auto' is a storage class; it cannot appear in a type name"
            else:
                position = (
                    "at file scope"
                    if role == "global"
                    else "in a typedef"
                    if role == "alias"
                    else f"on {subject[0].lower()}{subject[1:]}"
                )
                message = f"'auto' is not allowed {position}; C11 auto declares a block-scope object"
            self.session.error(message, line, col)

    def is_variably_modified(self, type_expr) -> bool:
        canonical = self.canonical_type(type_expr)
        return bool(
            canonical
            and canonical.array_size is not None
            and id(canonical.array_size) not in self.session.constant_array_bound_ids
        )

    def _jump_type_parameters(self) -> set[str]:
        active = set(self.session.declaration_type_parameters)
        if self.session.current_class:
            active.update(self.session.current_class.generic_params)
        if self.session.current_method:
            active.update(self.session.current_method.generic_params)
        return active

    def is_plain_c_object(self, type_expr, visiting=frozenset()) -> bool:
        """Whether skipping this storage needs no language-managed initialization."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return False
        base = canonical.base
        if canonical.is_nullable or base in self._jump_type_parameters() or canonical.generic_args:
            return False
        if base in {"string", "Mutex", "Thread", "Tuple", "Span", "Atomic", "__fn_ptr", "__realtime_fn_ptr"}:
            return False
        if base in self.index.class_table or base in self.index.interface_table or base in self.index.rich_enum_table:
            return False
        if canonical.is_array:
            bounds = [canonical.array_size, *(extent.array_size for extent in canonical.elements)]
            if any(bound is None or id(bound) not in self.session.constant_array_bound_ids for bound in bounds):
                return False
            return self.is_plain_c_object(replace(canonical, is_array=False, array_size=None, elements=[]), visiting)
        if canonical.pointer_depth > 0:
            return True
        if base == "bool" or self.is_numeric_value(canonical):
            return True
        name = self.record_tag_name(base)
        record = self.index.struct_table.get(name)
        if record is not None:
            if name in visiting:
                return False
            return all(self.is_plain_c_object(field.type, visiting | {name}) for field in self.record_fields(record))
        return base in HOSTED_ABI.types or base in HOSTED_ABI.typedefs or base.startswith(("struct ", "union "))

    def declaration_is_plain(self, type_expr, initializer_type, *, initializer_managed: bool) -> bool:
        initializer = self.canonical_type(initializer_type)
        return (
            self.is_plain_c_object(type_expr)
            and not initializer_managed
            and (initializer is None or initializer.base not in self._jump_type_parameters())
        )

    def register_storage_type(self, type_expr) -> bool:
        canonical = self.canonical_type(type_expr)
        if canonical is None or canonical.is_array:
            return False
        managed = canonical.pointer_depth <= 1 and (
            canonical.base in {"string", "Mutex"}
            or canonical.base in self.index.class_table
            or canonical.base in self.index.interface_table
        )
        return not managed and (
            canonical.pointer_depth > 0 or self.is_numeric_value(canonical) or canonical.base == "__fn_ptr"
        )

    def validate_type_name_storage(self, type_expr) -> None:
        if type_expr is None:
            return
        self.validate_declaration_specifiers(type_expr, "Type name", "type-name", type_expr.line, type_expr.col)
        for argument in type_expr.generic_args:
            self.validate_type_name_storage(argument)

    def normalize_value_generic_args(
        self,
        type_expr: TypeExpr,
        active_names: Iterable[str] = (),
        *,
        report_errors: bool = False,
    ) -> TypeExpr:
        if not type_expr.generic_args:
            return type_expr
        owner = self.index.class_table.get(type_expr.base) or self.index.interface_table.get(type_expr.base)
        if owner is None or not owner.generic_params:
            return type_expr
        if len(type_expr.generic_args) != len(owner.generic_params):
            return type_expr
        value_params = getattr(owner, "generic_value_params", {})
        if not value_params:
            if report_errors:
                for idx, arg in enumerate(type_expr.generic_args):
                    if arg.base == "__const_expr" or arg.generic_value is not None or arg.base.isdigit():
                        self.session.error(
                            f"Generic argument {idx + 1} for '{type_expr.base}' must be a type",
                            arg.line or type_expr.line,
                            arg.col or type_expr.col,
                        )
            return type_expr
        active = frozenset(active_names)
        new_args = list(type_expr.generic_args)
        changed = False
        for idx, pname in enumerate(owner.generic_params):
            arg = new_args[idx]
            vtype = value_params.get(pname)
            if vtype is None:
                if report_errors and (
                    arg.base == "__const_expr"
                    or arg.generic_value is not None
                    or arg.base.isdigit()
                    or ValueGenericEvaluator.is_const_generic_encoded(arg.base)
                ):
                    self.session.error(
                        f"Generic argument {idx + 1} for '{type_expr.base}' must be a type",
                        arg.line or type_expr.line,
                        arg.col or type_expr.col,
                    )
                continue
            if ValueGenericEvaluator.is_const_generic_encoded(arg.base):
                continue
            if arg.pointer_depth > 0 or arg.is_array or arg.is_nullable or arg.generic_args:
                if report_errors:
                    self.session.error(
                        f"Generic argument {idx + 1} for '{type_expr.base}' must be a constant value",
                        arg.line or type_expr.line,
                        arg.col or type_expr.col,
                    )
                continue
            # Keep symbolic if it still references an active template parameter
            if (arg.base in active and arg.generic_value is None) or (
                arg.generic_value is not None and ValueGenericEvaluator.expr_references_names(arg.generic_value, active)
            ):
                continue
            canonical_vtype = self.canonical_type(vtype) or vtype
            val: int | None = None
            err: str | None = None
            if arg.generic_value is not None:
                ok, val, err = ValueGenericEvaluator.evaluate_const_generic_from_index(arg.generic_value, self.index)
                if not ok and err is None:
                    err = (
                        f"Generic argument {idx + 1} for '{type_expr.base}' must be a compile-time constant expression"
                    )
            elif arg.base.isdigit():
                val = int(arg.base)
            elif arg.base == "true":
                val = 1
            elif arg.base == "false":
                val = 0
            else:
                from ..syntax.ast.generated import Identifier as _Ident

                ok, val, err = ValueGenericEvaluator.evaluate_const_generic_from_index(
                    _Ident(name=arg.base, line=arg.line, col=arg.col), self.index
                )
                if not ok and err is None:
                    err = f"Generic argument {idx + 1} for '{type_expr.base}' must be a compile-time constant value"
            if err is not None or val is None:
                if report_errors:
                    self.session.error(
                        err or f"Generic argument {idx + 1} for '{type_expr.base}' is not a compile-time constant",
                        arg.line or type_expr.line,
                        arg.col or type_expr.col,
                    )
                continue
            bounds = ValueGenericEvaluator.integral_range_for(canonical_vtype, self.index.enum_table)
            if bounds is not None and not (bounds[0] <= val <= bounds[1]):
                if report_errors:
                    self.session.error(
                        f"Constant generic value {val} is out of range for '{canonical_vtype.base}'",
                        arg.line or type_expr.line,
                        arg.col or type_expr.col,
                    )
                continue
            encoded = ValueGenericEvaluator.encode_const_generic_base(canonical_vtype, val, self.index.enum_table)
            new_args[idx] = TypeExpr(base=encoded, line=arg.line, col=arg.col)
            changed = True
        if changed:
            return replace(type_expr, generic_args=new_args)
        return type_expr

    def upgrade_class_type(self, type_expr, shadowed_names=None):
        """Auto-upgrade class references without capturing type parameters.

        A lexical generic parameter shadows a top-level declaration with the
        same spelling. This matters in composed programs: a user ``class T``
        must not turn every stdlib ``Vector<T>`` template parameter into a
        pointer to that unrelated class.
        """
        if type_expr is None:
            return type_expr
        if shadowed_names is None:
            shadowed_names = self._jump_type_parameters()
        else:
            shadowed_names = set(shadowed_names)
        auto_upgraded = getattr(type_expr, "auto_upgraded", False)
        upgraded_args = type_expr.generic_args
        if type_expr.generic_args:
            type_expr = self.normalize_value_generic_args(type_expr, shadowed_names, report_errors=False)
            upgraded_args = [self.upgrade_class_type(argument, shadowed_names) for argument in type_expr.generic_args]
            if upgraded_args != type_expr.generic_args:
                type_expr = replace(type_expr, generic_args=upgraded_args)
        if (
            type_expr.base not in self.index.class_table and type_expr.base not in self.index.interface_table
        ) or type_expr.base in shadowed_names:
            return type_expr
        if type_expr.pointer_depth > 1:
            return replace(type_expr, generic_args=upgraded_args)
        if type_expr.pointer_depth == 1 and (not type_expr.is_nullable) and (not auto_upgraded):
            self.session.error(
                f"Redundant pointer for class type '{type_expr.base}' — classes are always heap-allocated. Use '{type_expr.base}' instead of '{type_expr.base}*'",
                type_expr.line,
                type_expr.col,
            )
        upgraded = replace(type_expr, generic_args=upgraded_args, pointer_depth=1)
        upgraded.auto_upgraded = True
        return upgraded

    def normalize_declarations(self, program):
        """Resolve class reference types on every declaration signature.

        Method bodies may legally precede the class whose fields they read.
        Type inference consults the registered declaration table, so those
        fields and signatures must already have the same normalized types that
        later monomorphization sees.  Normalizing opportunistically while each
        owning declaration was analyzed made code generation depend on import
        and declaration order: an early ``Vector<Item>`` field access mangled
        calls without ``Item``'s synthesized pointer suffix, while the field's
        eventual generic instance was emitted as ``Vector<Item*>``.

        The normal per-declaration analysis remains idempotent and still owns
        generic-instance collection and body validation; this pass establishes
        only the order-independent type context they consume.
        """
        self._reported_tags.clear()
        for decl in self.session.declarations(program):
            if isinstance(decl, FunctionDecl):
                for param in decl.params:
                    param.type = self.upgrade_class_type(param.type)
                decl.return_type = self.upgrade_class_type(decl.return_type)
            elif isinstance(decl, ClassDecl):
                class_params = set(decl.generic_params)
                if decl.parent_generic_args:
                    decl.parent_generic_args = [
                        self.upgrade_class_type(argument, class_params) for argument in decl.parent_generic_args
                    ]
                class_info = self.index.class_table.get(decl.name)
                if class_info is not None:
                    class_info.parent_generic_args = list(decl.parent_generic_args)
                for member in decl.members:
                    if isinstance(member, (FieldDecl, PropertyDecl)):
                        member.type = self.upgrade_class_type(member.type, class_params)
                    elif isinstance(member, MethodDecl):
                        shadowed = class_params | set(member.generic_params)
                        for param in member.params:
                            param.type = self.upgrade_class_type(param.type, shadowed)
                        member.return_type = self.upgrade_class_type(member.return_type, shadowed)
                if class_info is not None and class_info.parent:
                    parent_info = self.index.class_table.get(class_info.parent)
                    for field_name, field in class_info.fields.items():
                        if class_info.field_owners.get(field_name, decl.name) != decl.name and (
                            parent_info is None or parent_info.fields.get(field_name) is not field
                        ):
                            field.type = self.upgrade_class_type(field.type, class_params)
                    for prop_name, prop in class_info.properties.items():
                        if class_info.property_owners.get(prop_name, decl.name) != decl.name and (
                            parent_info is None or parent_info.properties.get(prop_name) is not prop
                        ):
                            prop.type = self.upgrade_class_type(prop.type, class_params)
                    for method_name, method in class_info.methods.items():
                        if class_info.method_owners.get(method_name, decl.name) != decl.name and (
                            parent_info is None or parent_info.methods.get(method_name) is not method
                        ):
                            shadowed = class_params | set(method.generic_params)
                            for param in method.params:
                                param.type = self.upgrade_class_type(param.type, shadowed)
                            method.return_type = self.upgrade_class_type(method.return_type, shadowed)
            elif isinstance(decl, InterfaceDecl):
                interface_params = set(decl.generic_params)
                for method in decl.methods:
                    for param in method.params:
                        param.type = self.upgrade_class_type(param.type, interface_params)
                    method.return_type = self.upgrade_class_type(method.return_type, interface_params)
            elif isinstance(decl, TypedefDecl):
                decl.original = self.upgrade_class_type(decl.original)
                self.index.typedef_table[decl.alias] = decl.original
            elif isinstance(decl, StructDecl):
                for field in self.record_fields(decl):
                    field.type = self.upgrade_class_type(field.type)
            elif isinstance(decl, RichEnumDecl):
                for variant in decl.variants:
                    for parameter in variant.params:
                        parameter.type = self.upgrade_class_type(parameter.type)
            elif isinstance(decl, VarDeclStmt) and decl.type is not None:
                decl.type = self.upgrade_class_type(decl.type)
                symbol = self.session.global_scope.symbols.get(decl.name)
                if symbol is not None:
                    symbol.type = decl.type

    NUMERIC_TYPES = frozenset(
        (
            "byte",
            "char",
            "short",
            "short int",
            "int",
            "long",
            "long int",
            "long long",
            "long long int",
            "float",
            "double",
            "long double",
            "uint",
            "unsigned int",
            "signed",
            "unsigned",
            "unsigned char",
            "unsigned short",
            "unsigned short int",
            "unsigned long",
            "unsigned long int",
            "unsigned long long",
            "unsigned long long int",
            "signed char",
            "signed short",
            "signed short int",
            "signed int",
            "signed long",
            "signed long int",
            "signed long long",
            "signed long long int",
        )
    )

    _INTEGRAL_TYPES = frozenset(
        {
            "bool",
            "byte",
            "char",
            "short",
            "short int",
            "int",
            "long",
            "long int",
            "long long",
            "long long int",
            "signed",
            "unsigned",
            "unsigned char",
            "uint",
            "unsigned int",
            "unsigned short",
            "unsigned short int",
            "unsigned long",
            "unsigned long int",
            "unsigned long long",
            "unsigned long long int",
            "signed char",
            "signed short",
            "signed short int",
            "signed int",
            "signed long",
            "signed long int",
            "signed long long",
            "signed long long int",
        }
    )

    def is_numeric_value(self, type_expr) -> bool:
        """Whether a canonical value participates in numeric operators."""
        type_expr = self.canonical_type(type_expr)
        return (
            bool(
                type_expr
                and type_expr.base in self.NUMERIC_TYPES
                and (type_expr.pointer_depth == 0)
                and (not type_expr.is_array)
                and (not type_expr.generic_args)
            )
            or self.is_opaque_c_scalar(type_expr)
            or self.is_native_enum_scalar(type_expr)
        )

    def is_integral_value(self, type_expr) -> bool:
        """Whether a canonical value participates in integral operators."""
        type_expr = self.canonical_type(type_expr)
        return (
            bool(
                type_expr
                and type_expr.base in self._INTEGRAL_TYPES
                and (type_expr.pointer_depth == 0)
                and (not type_expr.is_array)
                and (not type_expr.generic_args)
            )
            or self.is_opaque_c_scalar(type_expr)
            or self.is_native_enum_scalar(type_expr)
        )

    def is_pointer_value(self, type_expr) -> bool:
        """Whether a value uses pointer-like source representation."""
        type_expr = self.canonical_type(type_expr)
        return bool(type_expr and (type_expr.pointer_depth > 0 or type_expr.is_array or type_expr.base == "string"))

    def string_method_return_type(self, method_name: str) -> TypeExpr | None:
        """Return the type of a string method call (shared spec table)."""
        spec = STRING_METHODS.get(method_name)
        if spec is None:
            return None
        if spec.return_type == "string*":
            return TypeExpr(base="string", pointer_depth=1)
        return TypeExpr(base=spec.return_type)

    @staticmethod
    def comma_tuple_hint(value, target) -> str:
        """Explain a tuple literal flowing into a non-tuple (D19 row 19).

        btrc reads a parenthesized comma list as a tuple; C's comma operator
        exists only in for headers.
        """
        if isinstance(value, TupleLiteral) and target is not None and target.base != "Tuple":
            return "; btrc reads a parenthesized comma list as a tuple, not C's comma operator"
        return ""

    def format_source_type(self, t) -> str:
        """Format a type as source spells it, without a class or interface's implicit pointer."""
        if t.pointer_depth and (t.base in self.index.class_table or t.base in self.index.interface_table):
            t = replace(t, pointer_depth=t.pointer_depth - 1)
        return self.format_type(t)

    def format_written_type(self, t) -> str:
        """Format a type as its source spells it: a class or collection without
        the reference ``*`` it is upgraded with, a nullable reference as
        ``T?``, generic arguments likewise."""
        result = "const " if t.is_const else ""
        result += {"__fn_ptr": "CFunction", "__realtime_fn_ptr": "RealtimeFunction"}.get(t.base, t.base)
        if t.generic_args:
            result += "<" + ", ".join(self.format_written_type(a) for a in t.generic_args) + ">"
        upgraded = t.is_nullable or getattr(t, "auto_upgraded", False)
        result += "*" * max(t.pointer_depth - int(upgraded), 0)
        if t.is_nullable:
            result += "?"
        if t.is_array:
            result += "[]"
        return result

    def format_type(self, t) -> str:
        """Format a TypeExpr for error messages."""
        result = "const " if t.is_const else ""
        if t.base == "__fn_ptr":
            result += "CFunction"
        elif t.base == "__realtime_fn_ptr":
            result += "RealtimeFunction"
        else:
            result += t.base
        if t.generic_args:
            args = ", ".join(self.format_type(a) for a in t.generic_args)
            result += f"<{args}>"
        # `CFunction<...>?` is one function-pointer word, and
        # `CFunction<...>*` a pointer to one, so its `?` stays a `?`.
        collapsed = t.base in _FUNCTION_POINTER_BASES and self.nullable_collapses_reference_layer(
            t, base_is_reference=True
        )
        result += "*" * (t.pointer_depth - int(collapsed)) + ("?" if collapsed else "")
        if t.is_array:
            result += "[]"
        return result

    def is_hosted_or_foreign_c_value(self, element) -> bool:
        """Whether a non-array, non-nullable, non-pointer type is an unmanaged
        hosted-ABI type, C `_t` typedef, or foreign C tag."""
        if (
            element is None
            or element.is_array
            or element.is_nullable
            or element.pointer_depth != 0
            or element.generic_args
        ):
            return False
        base = element.base
        if (
            base == "string"
            or base in self.index.class_table
            or base in self.index.interface_table
            or base in self.index.rich_enum_table
            or (base in _RUNTIME_TYPE_BASES and base != "MemoryOrder")
        ):
            return False
        return (
            base in HOSTED_ABI.types
            or base in HOSTED_ABI.typedefs
            or base.endswith("_t")
            or base.startswith(("struct ", "union ", "enum "))
        )

    def is_opaque_c_scalar(self, type_expr) -> bool:
        """Whether a type is an unresolved C/POSIX scalar typedef.

        Imported headers do not expose typedef definitions to the btrc parser,
        so only the shared, explicit C/POSIX integer registry is admitted.
        """
        return bool(
            type_expr
            and (self.is_known_integer_typedef_name(type_expr.base) or type_expr.base.startswith("enum "))
            and (type_expr.pointer_depth == 0)
            and (not type_expr.is_array)
            and (not type_expr.generic_args)
        )

    def is_native_enum_scalar(self, type_expr) -> bool:
        """Whether ``type_expr`` is an int-backed btrc enum value."""
        return bool(
            type_expr
            and type_expr.base in self.index.enum_table
            and (type_expr.pointer_depth == 0)
            and (not type_expr.is_array)
            and (not type_expr.generic_args)
        )

    def types_compatible(self, target, source) -> bool:
        """Check if source type can be assigned to target type."""
        if target is None or source is None:
            return False
        target = self.array_value_type(target)
        source = self.array_value_type(source)
        const_allowed = self._const_conversion_allowed(target, source)
        target = self.canonical_type(target)
        source = self.canonical_type(source)
        if target.base == "null":
            return source.base == "null"
        refinement = GpuCallTypes.refinement_compatible(target, source, self.index.class_table)
        if refinement is not None:
            return refinement and const_allowed
        if GpuCallTypes.c_record_compatible(target, source):
            return True
        if (
            target.base in self.index.interface_table
            and source.base != "null"
            and source.base not in self.index.class_table
            and source.base not in self.index.interface_table
        ):
            return False
        if source.base == "void" and source.pointer_depth > 0 and self.is_function_pointer_word(target):
            # C11 converts no object pointer to a function pointer (6.3.2.3).
            return False
        if source.base == "null" or (source.base == "void" and source.pointer_depth > 0):
            return target.pointer_depth > 0 or target.is_array or target.base == "string"
        if (
            target.base in _FUNCTION_POINTER_BASES
            and source.base in _FUNCTION_POINTER_BASES
            and not (source.is_array and not target.is_array)
        ):
            # A function pointer is compatible with another of the same shape,
            # and taking its address or putting it in an array does not change
            # that. Demanding a bare value on both sides reported a type error
            # naming the same type twice -- one alias resolved, one not -- and
            # pre-empted the managed-return check in lowering, which is what
            # actually has something to say about bare __fn_ptr storage. The
            # nullable spelling `CFunction<...>?` is the same one C word, so
            # depths compare after its `?` collapses.
            return bool(
                self.semantic_pointer_depth(target) == self.semantic_pointer_depth(source)
                and target.is_array == source.is_array
                and self.generic_args_equal(target, source)
            )
        if (
            target.base == source.base
            and self.is_active_type_parameter(target)
            and target.is_nullable
            and (target.pointer_depth == source.pointer_depth + 1)
        ):
            return self.generic_args_equal(target, source)
        if (
            source.is_array
            and (not target.is_array)
            and (target.base == source.base)
            and (self._decayed_pointer_depth(target) == source.pointer_depth + 1)
        ):
            # C array-to-pointer decay, for an array of function pointers as
            # for any other: the array becomes a pointer to its first element.
            return const_allowed and self.generic_args_equal(target, source)
        if self.read_only_span_view(target, source):
            return True
        if target.base == source.base:
            if self.semantic_pointer_depth(target) != self.semantic_pointer_depth(source):
                return False
            if target.is_array != source.is_array:
                return False
            return const_allowed and self.generic_args_equal(target, source)
        if self._storage_conversion_compatible(target, source):
            return True
        if (
            target.base in self.NUMERIC_TYPES
            and source.base in self.NUMERIC_TYPES
            and (target.pointer_depth == source.pointer_depth == 0)
            and (not target.is_array)
            and (not source.is_array)
            and (not target.generic_args)
            and (not source.generic_args)
        ):
            return True
        if (
            (self.is_opaque_c_scalar(target) and source.base in self.NUMERIC_TYPES)
            or (self.is_opaque_c_scalar(source) and target.base in self.NUMERIC_TYPES)
            or (self.is_opaque_c_scalar(target) and self.is_opaque_c_scalar(source))
        ):
            return True
        if (self.is_native_enum_scalar(target) and source.base in self.NUMERIC_TYPES) or (
            self.is_native_enum_scalar(source) and target.base in self.NUMERIC_TYPES
        ):
            return True
        if target.base == "string" and source.base == "char" and (source.pointer_depth >= 1 or source.is_array):
            return const_allowed
        if source.base == "string" and target.base == "char" and (target.pointer_depth >= 1 or target.is_array):
            return const_allowed
        if self.requires_class_to_string(target, source):
            return True
        if (
            target.base == "void"
            and target.pointer_depth == 1
            and (self.semantic_pointer_depth(source) > 0 or source.is_array)
        ):
            # C11 converts no function pointer to an object pointer, void*
            # included; a pointer to one, or an array of them, is an object.
            return const_allowed and not self.is_function_pointer_word(source)
        if (
            source.base == "void"
            and source.pointer_depth == 1
            and (self.semantic_pointer_depth(target) > 0 or target.is_array)
        ):
            return const_allowed
        if target.base in self.index.class_table and source.base in self.index.class_table:
            source_info = self.index.class_table[source.base]
            if source_info.native_language in ("objective-c", "c"):
                return self._reference_shapes_compatible(target, source) and self.is_subclass(source.base, target.base)
            return (
                self.semantic_pointer_depth(target) == self.semantic_pointer_depth(source)
                and target.is_array == source.is_array
                and self._const_conversion_allowed(target, source)
                and self._type_identity.specialization_is_subtype(
                    source, target, self.index.class_table, self.index.interface_table
                )
            )
        if target.base in self.index.interface_table and source.base in self.index.class_table:
            return (
                const_allowed
                and self._type_identity.references_compatible(
                    target, source, self.index.class_table, self.index.interface_table
                )
                and self._type_identity.specialization_is_subtype(
                    source, target, self.index.class_table, self.index.interface_table
                )
            )
        if target.base in self.index.interface_table and source.base in self.index.interface_table:
            return self._reference_shapes_compatible(target, source) and self._is_interface_subtype(
                source.base, target.base
            )
        return False

    def _storage_conversion_compatible(self, target, source) -> bool:
        """Float16 and BFloat16 read as float and store from any arithmetic scalar (gpu-native.md 2.3)."""
        storage = GpuCatalog.STORAGE_NAMES

        def plain(type_expr) -> bool:
            return not (
                type_expr.pointer_depth or type_expr.is_array or type_expr.generic_args or type_expr.is_nullable
            )

        if not (plain(target) and plain(source)) or (target.base not in storage and source.base not in storage):
            return False
        return all(
            base in storage or (base in self.NUMERIC_TYPES and base != "bool") for base in (target.base, source.base)
        )

    @staticmethod
    def _decayed_pointer_depth(target) -> int:
        """A decay target's C pointer depth: an intrinsic reference's ``?`` adds none.

        ``string? s = names`` would store a ``char**`` in a ``char*``, and
        ``CFunction<...>? f = ops`` a pointer to a function pointer in one.
        """
        intrinsic = target.base in {"string", "Thread", "Mutex"} or target.base in _FUNCTION_POINTER_BASES
        return target.pointer_depth - int(
            TypeSystem.nullable_collapses_reference_layer(target, base_is_reference=intrinsic)
        )

    def array_value_type(self, type_expr):
        canonical = self.canonical_type(type_expr)
        if (
            type_expr is None
            or canonical is None
            or type_expr.is_array
            or (not canonical.is_array)
            or canonical.array_size is not None
        ):
            return type_expr
        return self.add_outer_pointer(canonical, clear_array=True)

    def _reference_shapes_compatible(self, target, source) -> bool:
        return bool(
            self.semantic_pointer_depth(target) == self.semantic_pointer_depth(source)
            and target.is_array == source.is_array
            and self._const_conversion_allowed(target, source)
            and self.generic_args_equal(target, source)
        )

    def _const_conversion_allowed(self, target, source) -> bool:
        target_depth = self._qualifier_indirection_depth(self.canonical_type(target))
        source_depth = self._qualifier_indirection_depth(self.canonical_type(source))
        if target_depth == 0 or source_depth == 0:
            return True
        available = self.declaration_const_depths(target, self.index.typedef_table) - {0}
        required = self.declaration_const_depths(source, self.index.typedef_table) - {0}
        # Value const is discarded when copied. Below it, qualifiers cannot be
        # dropped; adding const is safe only on the immediately pointed-at slot.
        return required <= available and not ((available - required) - {1})

    @staticmethod
    def declaration_const_depths(type_expr, typedefs, seen=frozenset()) -> frozenset[int]:
        """Const layers of the source declarator, before flattening aliases."""
        if type_expr is None:
            return frozenset()
        target = typedefs.get(type_expr.base) if not type_expr.generic_args and type_expr.base not in seen else None
        reference = target is not None and TypeSystem.resolved_reference_shape(target)
        shift = (
            type_expr.pointer_depth
            + int(type_expr.is_array)
            - int(TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=reference))
        )
        depths = (
            {shift + int(target is None and type_expr.base in {"Mutex", "Thread", "string"})}
            if type_expr.is_const
            else set()
        )
        if target is not None:
            depths.update(
                depth + shift
                for depth in TypeSystem.declaration_const_depths(target, typedefs, seen | {type_expr.base})
            )
        return frozenset(depths)

    def _qualifier_indirection_depth(self, type_expr) -> int:
        depth = self.semantic_pointer_depth(type_expr) + int(type_expr.is_array)
        if type_expr.base == "string" and depth == 0:
            return 1
        return depth

    def is_active_type_parameter(self, type_expr) -> bool:
        if type_expr is None or type_expr.generic_args:
            return False
        return type_expr.base in self._jump_type_parameters()

    def array_object_element(self, type_expr):
        """The element type of an Array<T> object reference, or None."""
        if (
            type_expr is None
            or type_expr.base != "Array"
            or type_expr.pointer_depth > 1
            or type_expr.is_array
            or len(type_expr.generic_args or []) != 1
        ):
            return None
        return type_expr.generic_args[0]

    def read_only_span_view(self, target, source) -> bool:
        """Whether ``source`` is a ``Span<T>`` that converts to the read-only ``Span<const T>`` ``target``."""

        target = self.canonical_type(target)
        source = self.canonical_type(source)
        if target is None or source is None:
            return False
        for span in (target, source):
            if span.base != "Span" or span.pointer_depth or span.is_array or span.is_nullable:
                return False
            if len(span.generic_args or []) != 1:
                return False
        element = target.generic_args[0]
        if not element.is_const or source.generic_args[0].is_const:
            return False
        return self.types_equal(replace(element, is_const=False), source.generic_args[0])

    def generic_args_equal(self, left, right) -> bool:
        left_args = left.generic_args or []
        right_args = right.generic_args or []
        return len(left_args) == len(right_args) and all(
            (self.types_equal(a, b) for a, b in zip(left_args, right_args))
        )

    def types_equal(self, left, right) -> bool:
        """Position-independent structural equality for signature types."""
        if left is None or right is None:
            return left is right
        if self.declaration_const_depths(left, self.index.typedef_table) != self.declaration_const_depths(
            right, self.index.typedef_table
        ):
            return False
        left = self.canonical_type(left)
        right = self.canonical_type(right)
        if (
            left.base != right.base
            or self.semantic_pointer_depth(left) != self.semantic_pointer_depth(right)
            or left.is_array != right.is_array
            or (left.is_nullable != right.is_nullable)
            or (left.is_const != right.is_const)
            or (left.is_volatile != right.is_volatile)
        ):
            return False
        left_args = left.generic_args or []
        right_args = right.generic_args or []
        return len(left_args) == len(right_args) and all(
            (self.types_equal(a, b) for a, b in zip(left_args, right_args))
        )

    def semantic_pointer_depth(self, type_expr) -> int:
        """Pointer depth after intrinsic-reference nullable sugar collapses."""
        depth = type_expr.pointer_depth
        intrinsic_base = type_expr.base in {"string", "Thread", "Mutex"} or type_expr.base in _FUNCTION_POINTER_BASES
        if self.nullable_collapses_reference_layer(type_expr, base_is_reference=intrinsic_base):
            depth -= 1
        if intrinsic_base:
            depth += 1
        elif type_expr.base in {"Vector", "List", "Map", "Set", "Array"} and type_expr.generic_args and (depth == 0):
            depth = 1
        return depth

    def canonical_type(self, type_expr, seen=None):
        """Resolve typedef aliases while preserving use-site modifiers."""
        return self.canonical_declaration_type(type_expr, self.index.typedef_table, seen)

    @staticmethod
    def _fixed_array_alias_base(type_expr: TypeExpr, typedefs, seen) -> TypeExpr | None:
        """If ``type_expr``'s base chains through plain aliases to a fixed-size C
        array typedef, return the canonical alias name (with any accumulated
        qualifiers) so an outer ``*`` or ``[N]`` stops before expanding into the
        array dimensions."""
        current = TypeExpr(base=type_expr.base)
        visited = set(seen)
        while current.base in typedefs and current.base not in visited:
            visited.add(current.base)
            target = typedefs[current.base]
            if target.is_array:
                return current if target.array_size is not None else None
            if target.pointer_depth > 0 or target.generic_args:
                return None
            current = replace(
                target,
                is_const=current.is_const or target.is_const,
                is_volatile=current.is_volatile or target.is_volatile,
            )
        return None

    @staticmethod
    def canonical_declaration_type(type_expr, typedefs, seen=None):
        """Resolve declaration aliases while preserving use-site modifiers."""
        if type_expr is None or type_expr.base not in typedefs:
            return type_expr
        seen = set() if seen is None else seen
        if type_expr.base in seen:
            return type_expr
        if type_expr.pointer_depth > 0 or type_expr.is_array:
            stopped = TypeSystem._fixed_array_alias_base(type_expr, typedefs, seen)
            if stopped is not None:
                return TypeSystem.compose_type_expr(type_expr, stopped, reference_shape=stopped)
        seen.add(type_expr.base)
        resolved = TypeSystem.canonical_declaration_type(typedefs[type_expr.base], typedefs, seen)
        return TypeSystem.compose_type_expr(type_expr, resolved, reference_shape=resolved)

    def _is_interface_subtype(self, child: str, parent: str) -> bool:
        """Whether an interface is the same as or transitively extends another."""
        current = child
        visited: set[str] = set()
        while current and current not in visited:
            if current == parent:
                return True
            visited.add(current)
            info = self.index.interface_table.get(current)
            current = info.parent if info else None
        return False

    @staticmethod
    def native_resource_query_type(classes, target, source) -> str:
        if target is None or source is None or not target.is_nullable or target.is_array or source.is_array:
            return ""
        target_info, source_info = classes.get(target.base), classes.get(source.base)
        if (
            target_info is None
            or source_info is None
            or target_info.native_language != "c"
            or source_info.native_language != "c"
            or target.base == source.base
            or target.base in source_info.native_ancestors
            or target.pointer_depth - int(target.is_nullable) != 0
            or source.pointer_depth - int(source.is_nullable) != 0
        ):
            return ""
        if target_info.native_iid and source_info.native_iid:
            # A COM cast asks the source's own table for the target's IID (M3).
            return source.base
        query = target_info.native_query_type
        return query if query and (query == source.base or query in source_info.native_ancestors) else ""

    @staticmethod
    def native_objective_c_downcast(classes, target, source) -> bool:
        """Whether `(T?)value` checks a managed Objective-C object at run time (M3).

        T is nullable. A class T asks isKindOfClass: and requires a superclass
        chain, read from the SDK interface graph, that contains the source's
        static class, unless the source is a protocol handle, which any class
        may implement. A protocol handle T asks conformsToProtocol: of any
        other Objective-C object: the reader reports no class conformance.
        """
        if target is None or source is None or not target.is_nullable or target.is_array or source.is_array:
            return False
        target_info, source_info = classes.get(target.base), classes.get(source.base)
        return bool(
            target_info is not None
            and source_info is not None
            and target_info.native_language == "objective-c"
            and source_info.native_language == "objective-c"
            and target.base not in {source.base, "id"}
            and (
                source.base in target_info.native_ancestors
                or target_info.native_protocol
                or source_info.native_protocol
            )
            and target.pointer_depth == 1
            and source.pointer_depth <= 1
        )

    def parent_arguments_of(self, class_name: str, arguments: Sequence[TypeExpr]) -> tuple[TypeExpr, ...]:
        """Compute direct parent generic arguments for one specialization of ``class_name``."""
        class_info = self.index.class_table.get(class_name)
        if class_info is None:
            return ()
        return self._type_identity.parent_arguments_of(
            class_info, arguments, reference_resolver=self.upgrade_class_type
        )

    def ancestor_substitution(
        self, class_name: str, class_arguments: Sequence[TypeExpr], ancestor_name: str
    ) -> dict[str, TypeExpr]:
        """Map ``ancestor_name``'s generic parameters from ``class_name<class_arguments>``."""
        return self._type_identity.ancestor_substitution(
            class_name,
            class_arguments,
            ancestor_name,
            self.index.class_table,
            reference_resolver=self.upgrade_class_type,
        )

    def is_subclass(self, child: str, parent: str) -> bool:
        """Check if child class extends parent (directly or transitively)."""
        if child == parent:
            return True
        info = self.index.class_table.get(child)
        if not info:
            return False
        if info.native_language in ("objective-c", "c"):
            base = self.index.class_table.get(parent)
            return bool(base and base.native_language == info.native_language and parent in info.native_ancestors)
        if parent in self.index.interface_table:
            cur = info
            visited = set()
            while cur and cur.name not in visited:
                visited.add(cur.name)
                if any(self._is_interface_subtype(interface, parent) for interface in cur.interfaces):
                    return True
                cur = self.index.class_table.get(cur.parent) if cur.parent else None
            return False
        visited = set()
        while info and info.parent and (info.parent not in visited):
            visited.add(info.parent)
            if info.parent == parent:
                return True
            info = self.index.class_table.get(info.parent)
        return False

    def substitute_type(self, t: TypeExpr | None, subs: dict) -> TypeExpr | None:
        """Recursively substitute type parameters in a TypeExpr."""
        try:
            return self._type_identity.substitute(t, subs, reference_resolver=self.canonical_type)
        except TypeShapeError as error:
            self.report_type_shape_error(str(error), error.type_expr or t, getattr(t, "line", 0), getattr(t, "col", 0))
            return t

    def substitute_type_quietly(self, t: TypeExpr | None, subs: dict) -> TypeExpr | None:
        """Substitute type parameters, or ``None`` when the shape is invalid.

        The owner of an invalid shape reports it; a query must not report it twice.
        """
        try:
            return self._type_identity.substitute(t, subs, reference_resolver=self.canonical_type)
        except TypeShapeError:
            return None

    @staticmethod
    def is_floating_type(type_expr: TypeExpr | None) -> bool:
        return bool(TypeSystem._is_scalar(type_expr) and type_expr.base in _FLOATING_BASES)

    @staticmethod
    def is_numeric_type(type_expr: TypeExpr | None, enum_names: Set[str] = frozenset()) -> bool:
        if not TypeSystem._is_scalar(type_expr):
            return False
        assert type_expr is not None
        return (
            type_expr.base in _INTEGRAL_KINDS
            or type_expr.base in _FLOATING_BASES
            or type_expr.base in _STANDARD_INTEGER_TYPEDEFS
            or (type_expr.base in enum_names)
            or type_expr.base.startswith("enum ")
        )

    @staticmethod
    def is_known_integer_typedef_name(name: str) -> bool:
        """Whether an undeclared C/POSIX typedef has a known integer contract."""
        return name in _STANDARD_INTEGER_TYPEDEFS

    @staticmethod
    def integer_mix_is_portable(left: TypeExpr | None, right: TypeExpr | None) -> bool:
        """Whether integer conversions have one result on every supported ABI."""
        if left is None or right is None:
            return True
        if TypeSystem.is_floating_type(left) or TypeSystem.is_floating_type(right):
            return True
        if left.base == right.base:
            return True
        return not (left.base in _ABI_DEPENDENT_INTEGER_TYPEDEFS or right.base in _ABI_DEPENDENT_INTEGER_TYPEDEFS)

    @staticmethod
    def numeric_result_type(
        left: TypeExpr | None, right: TypeExpr | None, enum_names: Set[str] = frozenset()
    ) -> TypeExpr | None:
        """Return an operand-order-independent btrc arithmetic result type."""
        if not (TypeSystem.is_numeric_type(left, enum_names) and TypeSystem.is_numeric_type(right, enum_names)):
            return None
        assert left is not None and right is not None
        floating = [base for base in (left.base, right.base) if base in _FLOATING_BASES]
        if floating:
            rank = {"float": 1, "double": 2, "long double": 3}
            return TypeExpr(base=max(floating, key=rank.__getitem__))
        if not TypeSystem.integer_mix_is_portable(left, right):
            return None
        if left.base == right.base and left.base in _STANDARD_INTEGER_TYPEDEFS:
            return TypeExpr(base=left.base)
        left_rank, left_unsigned = TypeSystem._integral_kind(left.base, enum_names)
        right_rank, right_unsigned = TypeSystem._integral_kind(right.base, enum_names)
        rank = max(left_rank, right_rank)
        unsigned = left_unsigned or right_unsigned
        return TypeExpr(base=_RESULT_BASE[rank, unsigned])

    @staticmethod
    def numeric_operands_need_cast(left: TypeExpr, right: TypeExpr, enum_names: Set[str] = frozenset()) -> bool:
        """Whether host C usual conversions can differ from btrc's result rule."""
        if left.base == right.base:
            return False
        if not TypeSystem.integer_mix_is_portable(left, right):
            return False
        if left.base in _STANDARD_INTEGER_TYPEDEFS or right.base in _STANDARD_INTEGER_TYPEDEFS:
            return True
        if TypeSystem.is_floating_type(left) or TypeSystem.is_floating_type(right):
            return False
        left_rank, left_unsigned = TypeSystem._integral_kind(left.base, enum_names)
        right_rank, right_unsigned = TypeSystem._integral_kind(right.base, enum_names)
        if left_unsigned == right_unsigned:
            return False
        signed_rank = left_rank if not left_unsigned else right_rank
        unsigned_rank = left_rank if left_unsigned else right_rank
        return signed_rank > unsigned_rank

    @staticmethod
    def _integral_kind(base: str, enum_names: Set[str]) -> tuple[int, bool]:
        if base in _INTEGRAL_KINDS:
            return _INTEGRAL_KINDS[base]
        if base in enum_names or base.startswith("enum "):
            return (3, False)
        if base in _PORTABLE_WIDTH_TYPEDEFS:
            digits = next((item for item in (64, 32, 16, 8) if str(item) in base), 64)
            rank = 5 if digits >= 64 else 3
            return (rank, base in _UNSIGNED_TYPEDEFS)
        if base in _ABI_DEPENDENT_INTEGER_TYPEDEFS:
            raise ValueError(f"ABI-dependent integer typedef has no portable rank: {base}")
        raise ValueError(f"not an integral type: {base}")

    @staticmethod
    def _is_scalar(type_expr: TypeExpr | None) -> bool:
        return bool(
            type_expr and type_expr.pointer_depth == 0 and (not type_expr.is_array) and (not type_expr.generic_args)
        )

    @staticmethod
    def is_scalar_string(type_expr) -> bool:
        """Whether a type is exactly the language's scalar string value."""
        return bool(
            type_expr
            and type_expr.base == "string"
            and (type_expr.pointer_depth == 0)
            and (not type_expr.is_array)
            and (not type_expr.generic_args)
        )

    def has_scalar_to_string(self, source_type) -> bool:
        """Whether a semantic class reference provides scalar toString()."""
        source_type = self.canonical_type(source_type)
        if (
            source_type is None
            or source_type.base not in self.index.class_table
            or source_type.pointer_depth != 1
            or source_type.is_array
        ):
            return False
        method = self.index.class_table[source_type.base].methods.get("toString")
        return_type = method.return_type if method is not None else None
        return_type = self.canonical_type(return_type)
        return bool(method and (not method.params) and TypeSystem.is_scalar_string(return_type))

    def requires_class_to_string(self, target_type, source_type) -> bool:
        """Whether these exact source/target shapes require runtime conversion."""
        target_type = self.canonical_type(target_type)
        return TypeSystem.is_scalar_string(target_type) and self.has_scalar_to_string(source_type)

    @staticmethod
    def resolved_reference_shape(type_expr: TypeExpr) -> bool:
        return bool(type_expr.pointer_depth > 0 or type_expr.is_array or type_expr.base in _INTRINSIC_REFERENCE_BASES)

    @staticmethod
    def nullable_collapses_reference_layer(type_expr: TypeExpr, *, base_is_reference: bool = False) -> bool:
        """Whether ``?`` annotates an inner reference instead of adding C storage."""
        if not type_expr.is_nullable or type_expr.pointer_depth <= 0:
            return False
        inner_storage = type_expr.pointer_depth + int(type_expr.is_array) - type_expr.nullable_outer_depth
        return inner_storage > 1 or (base_is_reference and inner_storage > 0)

    @staticmethod
    def compose_type_expr(
        applied: TypeExpr, resolved: TypeExpr, *, reference_shape: TypeExpr | None = None
    ) -> TypeExpr:
        """Apply one source type shell without losing a resolved nullable boundary."""
        reference_shape = reference_shape or resolved
        collapse_applied = TypeSystem.nullable_collapses_reference_layer(
            applied, base_is_reference=TypeSystem.resolved_reference_shape(reference_shape)
        )
        applied_pointer_depth = applied.pointer_depth - int(collapse_applied)
        surviving_shell_storage = applied_pointer_depth + int(applied.is_array)
        if resolved.is_nullable:
            nullable_outer_depth = resolved.nullable_outer_depth + surviving_shell_storage
        elif applied.is_nullable:
            nullable_outer_depth = surviving_shell_storage if collapse_applied else applied.nullable_outer_depth
        else:
            nullable_outer_depth = 0
        return replace(
            resolved,
            pointer_depth=resolved.pointer_depth + applied_pointer_depth,
            is_array=applied.is_array or resolved.is_array,
            array_size=applied.array_size if applied.array_size is not None else resolved.array_size,
            elements=applied.elements if applied.array_size is not None else resolved.elements,
            is_const=applied.is_const or resolved.is_const,
            is_nullable=applied.is_nullable or resolved.is_nullable,
            nullable_outer_depth=nullable_outer_depth,
            is_static=applied.is_static or resolved.is_static,
            is_extern=applied.is_extern or resolved.is_extern,
            is_register=applied.is_register or resolved.is_register,
            is_auto=applied.is_auto or resolved.is_auto,
            is_volatile=applied.is_volatile or resolved.is_volatile,
            line=applied.line or resolved.line,
            col=applied.col or resolved.col,
        )

    @staticmethod
    def strip_outer_storage(type_expr: TypeExpr, *, array: bool = False) -> TypeExpr:
        """Remove one outer pointer/array layer and its nullable provenance."""
        changes = {}
        if array:
            changes.update(is_array=False, array_size=None)
        else:
            changes["pointer_depth"] = type_expr.pointer_depth - 1
        if type_expr.nullable_outer_depth > 0:
            changes["nullable_outer_depth"] = type_expr.nullable_outer_depth - 1
        elif type_expr.is_nullable:
            inner_storage = type_expr.pointer_depth + int(type_expr.is_array) - type_expr.nullable_outer_depth
            changes.update(is_nullable=False, nullable_outer_depth=0)
            if inner_storage > 1:
                changes["pointer_depth"] = changes.get("pointer_depth", type_expr.pointer_depth) - 1
        result = replace(type_expr, **changes)
        if (
            result.is_nullable
            and result.nullable_outer_depth == 0
            and (result.pointer_depth + int(result.is_array) == 0)
        ):
            result = replace(result, is_nullable=False)
        return result

    @staticmethod
    def without_nullable(type_expr: TypeExpr) -> TypeExpr:
        """The non-null form of a ``T?`` reference, dropping the layer its ``?`` sugar added."""
        if not type_expr.is_nullable or type_expr.nullable_outer_depth:
            return type_expr
        intrinsic = type_expr.base in {"string", "Thread", "Mutex"} or type_expr.base in _FUNCTION_POINTER_BASES
        collapsed = TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=intrinsic)
        return replace(type_expr, is_nullable=False, pointer_depth=type_expr.pointer_depth - int(collapsed))

    @staticmethod
    def add_outer_pointer(type_expr: TypeExpr, *, clear_array: bool = False) -> TypeExpr:
        """Add address-of storage outside any preserved nullable marker."""
        result = (
            TypeSystem.strip_outer_storage(type_expr, array=True) if clear_array and type_expr.is_array else type_expr
        )
        return replace(
            result,
            pointer_depth=result.pointer_depth + 1,
            nullable_outer_depth=result.nullable_outer_depth + int(result.is_nullable),
        )


__all__ = [
    "CIntegerWidths",
    "IndexedProtocol",
    "IndexedProtocolResolver",
    "NumericLiteralSemantics",
    "OperatorSemantics",
    "OperatorTypeError",
    "StringMethod",
    "TypeIdentity",
    "TypeShapeError",
    "TypeSystem",
]
