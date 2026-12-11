"""Cohesive types IR lowering owner."""

from __future__ import annotations

from collections import ChainMap
from collections.abc import Container, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from src.compiler.python.analyzer.gpu import GpuCallTypes
from src.compiler.python.analyzer.storage import StorageModel
from src.compiler.python.analyzer.types import (
    GENERIC_COMPARISON_INTRINSICS,
    GENERIC_INTRINSICS,
    OperatorSemantics,
    OperatorTypeError,
    TypeIdentity,
    TypeSystem,
)
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.gpu.catalog import GpuCatalog, GpuCpuOperation, GpuType
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRBinOp,
    IRCall,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRDeref,
    IREnumDef,
    IREnumValue,
    IRExpr,
    IRFieldAccess,
    IRFunctionPointerTypedef,
    IRIndex,
    IRLiteral,
    IRSizeof,
    IRStmtExpr,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.syntax.ast.generated import IntLiteral, TypeExpr

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from .session import LoweringSession
_PRIMITIVE_MAP = {
    "int": "int",
    "float": "float",
    "double": "double",
    "bool": "bool",
    "char": "char",
    "string": "char*",
    "void": "void",
    "null": "void",
    "long": "long",
    "short": "short",
    "byte": "unsigned char",
    "uint": "unsigned int",
    "size_t": "size_t",
}
_RUNTIME_GENERIC_TYPES = {
    "Thread": ("__btrc_thread_t*", "__btrc_thread_types"),
    "Mutex": ("__btrc_mutex_val_t*", "__btrc_mutex_val_types"),
}
_FnPtrSignature = tuple[str, tuple[str, ...]]


class CodegenError(RuntimeError):
    """Raised when analyzed source cannot be represented by structured IR."""


class TypedOperatorError(CodegenError):
    """A concrete operator specialization has no portable lowering."""


@dataclass(slots=True)
class DefaultArgumentTypeState:
    """Task-local concrete substitutions active while lowering one default."""

    identity: TypeIdentity
    _state: ContextVar[Mapping[str, TypeExpr] | None] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._state = ContextVar(
            f"btrc_default_argument_types_{id(self)}",
            default=None,
        )

    @contextmanager
    def scope(self, substitutions: Mapping[str, TypeExpr] | None) -> Iterator[None]:
        active = self._state.get()
        if substitutions:
            active = MappingProxyType(dict(substitutions))
        token = self._state.set(active)
        try:
            yield
        finally:
            self._state.reset(token)

    def resolve(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        substitutions = self._state.get()
        if not substitutions or type_expr is None:
            return type_expr
        return self.identity.substitute(type_expr, substitutions)


class FunctionPointerTypedefRegistry:
    """Own ordered callback declarations for one C translation unit."""

    def __init__(self, type_identity: TypeIdentity) -> None:
        self._type_identity = type_identity
        self._definitions: dict[str, _FnPtrSignature] = {}
        self._emitted: set[str] = set()

    def register(self, type_expr: TypeExpr, *, return_type: str, parameter_types: list[str]) -> str:
        name = self._type_identity.function_pointer_symbol(type_expr.generic_args)
        self._definitions.setdefault(name, (return_type, tuple(parameter_types)))
        return name

    def consume_pending(self) -> list[IRFunctionPointerTypedef]:
        pending = [
            IRFunctionPointerTypedef(
                name=name,
                return_type=CType(text=return_type),
                param_types=[CType(text=parameter) for parameter in parameters],
            )
            for name, (return_type, parameters) in self._definitions.items()
            if name not in self._emitted
        ]
        self._emitted.update(self._definitions)
        return pending


class GpuValueLowering:
    """The built-in GPU value types and functions lowered for the CPU (gpu-native.md 2.3, 2.4).

    Each operation calls one runtime helper of src/runtime/core/gpu.c. The
    operation is recomputed from the analyzed operand types through
    GpuCatalog, exactly as GpuValueSemantics computed it in Stage 3.
    """

    def __init__(self, types: CTypeLowerer) -> None:
        self._types = types
        self._catalog = GpuCatalog.shared()

    def _plain_base(self, type_expr) -> str | None:
        canonical = self._types.canonical_type(self._types.resolve_active_type(type_expr)) if type_expr else None
        if (
            canonical is None
            or canonical.pointer_depth
            or canonical.is_array
            or canonical.is_nullable
            or canonical.generic_args
        ):
            return None
        return canonical.base

    def value_type(self, type_expr) -> GpuType | None:
        """The built-in vector or matrix type of a plain value, or None."""
        base = self._plain_base(type_expr)
        return self._catalog.value_type(base) if base and self._catalog.is_vector_or_matrix_name(base) else None

    def element_expected_type(self, type_expr, index: int) -> TypeExpr | None:
        """Contextual element or columns-array type for a GPU vector or matrix brace element."""
        gpu_value = self.value_type(type_expr)
        if gpu_value is None:
            return None
        if gpu_value.is_matrix:
            if index != 0:
                return None
            return TypeExpr(
                base=self._catalog.cpu_type_name(gpu_value.column),
                is_array=True,
                array_size=IntLiteral(raw=str(gpu_value.columns), value=gpu_value.columns),
            )
        return TypeExpr(base=self._catalog.cpu_type_name(gpu_value.component))

    def is_storage(self, type_expr) -> bool:
        return self._plain_base(type_expr) in GpuCatalog.STORAGE_NAMES

    def involves_value(self, *type_exprs) -> bool:
        return any(self.value_type(type_expr) is not None for type_expr in type_exprs)

    def _operand(self, type_expr, call_name: str = "") -> GpuType | None:
        base = self._plain_base(type_expr)
        # Analysis admitted the operation; a double operand there is a literal.
        return self._catalog.cpu_operand(base, converting=True, call_name=call_name) if base else None

    def _call(self, helper: str, args: list[IRExpr]) -> IRCall:
        self._types.require_runtime_helper(helper)
        return IRCall(callee=helper, args=args, helper_ref=helper)

    def read(self, value: IRExpr, type_expr) -> IRExpr:
        """A Float16 or BFloat16 value read as float; any other value unchanged."""
        base = self._plain_base(type_expr)
        if base not in GpuCatalog.STORAGE_NAMES:
            return value
        return self._call(self._catalog.cpu_storage_helper(base, to_float=True), [value])

    def convert(self, value: IRExpr, source_type, target_type) -> IRExpr | None:
        """The implicit conversion of a value stored to, or read from, a 16-bit storage type.

        A ``Span<T>`` passed where ``Span<const T>`` is expected is rebuilt
        as the read-only span over the same elements.
        """
        span = self._read_only_span(value, source_type, target_type)
        if span is not None:
            return span
        source = self._plain_base(source_type)
        target = self._plain_base(target_type)
        if source == target or (source not in GpuCatalog.STORAGE_NAMES and target not in GpuCatalog.STORAGE_NAMES):
            return None
        if target in GpuCatalog.STORAGE_NAMES:
            if source not in GpuCatalog.STORAGE_NAMES and source not in TypeSystem.NUMERIC_TYPES:
                return None
            return self._call(self._catalog.cpu_storage_helper(target, to_float=False), [self.read(value, source_type)])
        if target not in TypeSystem.NUMERIC_TYPES:
            return None
        return self.read(value, source_type)

    def _span(self, type_expr):
        canonical = self._types.canonical_type(self._types.resolve_active_type(type_expr)) if type_expr else None
        if (
            canonical is None
            or canonical.base != "Span"
            or canonical.pointer_depth
            or canonical.is_array
            or canonical.is_nullable
            or len(canonical.generic_args or []) != 1
        ):
            return None
        return canonical

    def _read_only_span(self, value: IRExpr, source_type, target_type) -> IRExpr | None:
        source = self._span(source_type)
        target = self._span(target_type)
        if source is None or target is None:
            return None
        element = target.generic_args[0]
        if not element.is_const or source.generic_args[0].is_const:
            return None
        if self._types.render(replace(element, is_const=False)) != self._types.render(source.generic_args[0]):
            return None
        return self._retarget_span(value, CType(text=self._types.render(target)))

    def _retarget_span(self, value: IRExpr, c_type: CType) -> IRExpr:
        if isinstance(value, IRCompoundLiteral):
            return IRCompoundLiteral(c_type=c_type, fields=list(value.fields))
        if isinstance(value, IRTernary):
            return IRTernary(
                condition=value.condition,
                true_expr=self._retarget_span(value.true_expr, c_type),
                false_expr=self._retarget_span(value.false_expr, c_type),
            )
        if isinstance(value, IRVar):
            return IRCompoundLiteral(
                c_type=c_type,
                fields=[
                    ("data", IRFieldAccess(obj=IRVar(name=value.name), field="data", arrow=False)),
                    ("length", IRFieldAccess(obj=IRVar(name=value.name), field="length", arrow=False)),
                ],
            )
        raise CodegenError("a Span<T> converts to Span<const T> only from a named or constructed span")

    def apply(self, operation: GpuCpuOperation, values: list[IRExpr], source_types) -> IRExpr:
        """Call an operation's helper on lowered operands in source order."""
        args = []
        for value, source_type, argument in zip(values, source_types, operation.arguments, strict=True):
            value = self.read(value, source_type)
            if argument.splat:
                value = self._call(argument.splat, [value])
            args.append(value)
        if not operation.helper:
            return args[0]
        result = self._call(operation.helper, list(reversed(args)) if operation.swap else args)
        return IRUnaryOp(op="!", operand=result) if operation.negate else result

    def binary(self, op: str, left: IRExpr, right: IRExpr, left_type, right_type) -> IRExpr | None:
        if not self.involves_value(left_type, right_type):
            return None
        left_operand = self._operand(left_type)
        right_operand = self._operand(right_type)
        operation = (
            self._catalog.cpu_binary(op, left_operand, right_operand)
            if left_operand is not None and right_operand is not None
            else None
        )
        if operation is None:
            raise CodegenError(f"operator '{op}' has no built-in GPU value form for its operands")
        return self.apply(operation, [left, right], [left_type, right_type])

    def unary(self, op: str, operand: IRExpr, operand_type) -> IRExpr | None:
        vector = self.value_type(operand_type)
        if vector is not None:
            operation = self._catalog.cpu_unary(op, vector)
            if operation is None:
                raise CodegenError(f"unary operator '{op}' has no built-in GPU value form")
            return self.apply(operation, [operand], [operand_type])
        if self.is_storage(operand_type):
            return IRUnaryOp(op=op, operand=self.read(operand, operand_type))
        return None

    def call(self, name: str, values: list[IRExpr], source_types) -> IRExpr:
        """A constructor or built-in function call Stage 3 recorded."""
        operands = [self._operand(type_expr, name) for type_expr in source_types]
        operation = None
        if None not in operands:
            if self._catalog.is_cpu_value_name(name):
                operation = self._catalog.cpu_construct(name, operands)
            else:
                operation = self._catalog.cpu_builtin(name, operands)
        if operation is None:
            raise CodegenError(f"call to '{name}' has no built-in GPU value form for its arguments")
        return self.apply(operation, values, source_types)

    def parameter_types(self, source_types) -> list:
        """The type each argument of a recorded call is prepared as: a storage value reads as float."""
        return [TypeExpr(base="float") if self.is_storage(type_expr) else type_expr for type_expr in source_types]

    def member(self, obj: IRExpr, obj_type, field: str) -> IRExpr | None:
        """A component (``.x``, ``.r``) or a swizzle of a vector."""
        vector = self.value_type(obj_type)
        if vector is None or not vector.is_vector:
            return None
        found = self._catalog.swizzle(vector, field)
        if found is None:
            raise CodegenError(f"'{self._catalog.type_name(vector)}' has no member '{field}'")
        letters = found[0]
        if len(letters) == 1:
            return IRFieldAccess(obj=obj, field=letters, arrow=False)
        return self._call(
            self._catalog.cpu_swizzle_helper(vector, len(letters)),
            [obj, *(IRLiteral(text=str("xyzw".index(letter))) for letter in letters)],
        )

    def index(self, obj: IRExpr, index: IRExpr, receiver_type) -> IRExpr | None:
        """``v[i]`` and ``m[c]``: storage through a pointer when the receiver is storage, else a value."""
        value = self.value_type(receiver_type)
        if value is None:
            return None
        if self.is_storage_ir(obj):
            helper = self._catalog.cpu_component_helper(value, storage=True)
            return IRDeref(expr=self._call(helper, [IRAddressOf(expr=obj), index]))
        return self._call(self._catalog.cpu_component_helper(value, storage=False), [obj, index])

    def component_storage(self, pointer: IRExpr, index: IRExpr, receiver_type) -> IRExpr:
        """A component or column written through a pointer to its vector or matrix."""
        value = self.value_type(receiver_type)
        return IRDeref(expr=self._call(self._catalog.cpu_component_helper(value, storage=True), [pointer, index]))

    @classmethod
    def is_storage_ir(cls, expr: IRExpr) -> bool:
        """Whether lowered C denotes an object whose address can be taken."""
        if isinstance(expr, (IRVar, IRIndex, IRDeref)):
            return True
        if isinstance(expr, IRFieldAccess):
            return expr.arrow or cls.is_storage_ir(expr.obj)
        return False


class CTypeLowerer:
    """Own types lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        type_identity: TypeIdentity | None = None,
        default_type_state: DefaultArgumentTypeState | None = None,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._identity = type_identity if type_identity is not None else TypeIdentity()
        self._default_type_state = default_type_state
        self._typedefs = MappingProxyType(dict(analyzed.typedef_table))
        self._operator_types = OperatorSemantics(
            self._identity,
            class_table=analyzed.class_table,
            interface_table=analyzed.interface_table,
            enum_names=analyzed.enum_table,
        )
        self._function_pointers = FunctionPointerTypedefRegistry(self._identity)
        self._atomic_types: dict[str, TypeExpr] = {}
        self.gpu_values = GpuValueLowering(self)
        self._reference_classes: Container[str] = ChainMap(analyzed.class_table, analyzed.interface_table)

    def volatile_qualifies_object(self, type_expr: TypeExpr | None) -> bool:
        """Whether a source ``volatile`` qualifies the declared object (or array element) itself.

        Spelled behind pointer layers it qualifies the pointee instead, and
        ``render`` spells it in the type.
        """
        return bool(
            type_expr is not None
            and type_expr.is_volatile
            and TypeSystem.volatile_pointer_layers(type_expr, self._typedefs, self._reference_classes) == 0
        )

    def effective_outer_volatile(self, type_expr: TypeExpr | None) -> bool:
        """Whether the declared object is volatile, explicitly or through a typedef."""
        return StorageModel.effective_outer_volatile(type_expr, self._typedefs, self._reference_classes)

    def require_runtime_helper(self, name: str) -> None:
        self._session.require_helper(name)

    def substitute_concrete_type(
        self, type_expr: TypeExpr | None, substitutions: dict[str, TypeExpr]
    ) -> TypeExpr | None:
        """Substitute generics while resolving typedefs only for shape."""
        return self._identity.substitute(
            type_expr,
            substitutions,
            reference_resolver=self.canonical_type,
        )

    def render(self, type_expr: TypeExpr | None) -> str:
        """Convert one btrc type to its source-preserving C spelling."""
        type_expr = self.resolve_active_type(type_expr)
        if type_expr is None:
            return "void"

        base = type_expr.base
        prefix = "const " if getattr(type_expr, "is_const", False) else ""
        if base in {"__fn_ptr", "__realtime_fn_ptr"} and type_expr.generic_args:
            c_type = self._function_pointer_name(type_expr)
        elif base == "Atomic" and len(type_expr.generic_args) == 1:
            self._session.require_runtime_header("stdatomic.h")
            symbol = self._identity.generic_symbol(base, type_expr.generic_args)
            self._atomic_types.setdefault(symbol, type_expr.generic_args[0])
            c_type = f"_Atomic({self.render(type_expr.generic_args[0])})"
        elif base == "MemoryOrder" and not type_expr.generic_args:
            self._session.require_runtime_header("stdatomic.h")
            c_type = "memory_order"
        elif base == "Span" and len(type_expr.generic_args) == 1:
            c_type = self._identity.generic_symbol("Span", type_expr.generic_args)
        elif base in _RUNTIME_GENERIC_TYPES and type_expr.generic_args:
            c_type, provider = _RUNTIME_GENERIC_TYPES[base]
            self._session.require_helper(provider)
        elif base in _PRIMITIVE_MAP and (not type_expr.generic_args):
            c_type = _PRIMITIVE_MAP[base]
        elif GpuCatalog.shared().is_cpu_value_name(base) and not type_expr.generic_args:
            self._session.require_helper("__btrc_gpu_value_types")
            c_type = GpuCatalog.shared().cpu_c_type(base)
        elif GpuCatalog.shared().call_type(base) is not None and not type_expr.generic_args:
            # GPUComputeShader and its siblings, and GPUArguments (gpu-native.md 2.10).
            self._session.uses_gpu_driver = True
            c_type = GpuCatalog.shared().call_type(base).c
        elif GpuCallTypes.is_refinement(type_expr, self._analyzed.class_table):
            # A shader refinement lowers to the one C type of its class.
            return self.render(GpuCallTypes.erased(type_expr))
        elif base == "Tuple" or base.startswith("("):
            c_type = (
                self._identity.generic_symbol("Tuple", type_expr.generic_args)
                if type_expr.generic_args
                else "btrc_Tuple"
            )
        elif type_expr.generic_args:
            self._identity.ensure_supported_generic_arguments(type_expr.generic_args)
            c_type = self._identity.generic_symbol(base, type_expr.generic_args)
        else:
            c_type = self._analyzed.native_type_spellings.get(base, base)
            native_class = self._analyzed.class_table.get(base)
            if native_class is not None and native_class.native_language:
                c_type = f"struct __btrc_native_{base}"
            declaration = self._analyzed.struct_table.get(base)
            origin = getattr(declaration, "source_file", None)
            if isinstance(origin, NativeHeaderSource) and origin.type_spelling:
                c_type = f"struct __btrc_value_{base}" if origin.language == "objective-c" else origin.type_spelling
        depth = type_expr.pointer_depth
        base_is_reference = (
            c_type.endswith("*") or base in {"__fn_ptr", "__realtime_fn_ptr"} or self._typedef_base_is_reference(base)
        )
        if type_expr.is_volatile and not self.volatile_qualifies_object(type_expr):
            # `volatile T* p` qualifies the pointee, as C does; an object qualifier is the declarator's.
            c_type = CType.qualify_volatile_object(c_type, True)
        if TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=base_is_reference):
            depth -= 1
        c_type += "*" * depth
        if type_expr.is_array:
            c_type += "*"
        return prefix + c_type

    def resolve_active_type(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        """Apply every active lowering substitution to one semantic type."""
        specialization = self._session.active_specialization
        if specialization is not None:
            type_expr = specialization.substitution.resolve(type_expr)
        if self._default_type_state is not None:
            type_expr = self._default_type_state.resolve(type_expr)
        return type_expr

    def is_realtime_function_type(self, type_expr: TypeExpr | None) -> bool:
        """Whether lowering received a compiler-proven realtime callable type."""
        canonical = self.canonical_type(self.resolve_active_type(type_expr))
        return bool(
            canonical is not None
            and canonical.base == "__realtime_fn_ptr"
            and canonical.pointer_depth == 0
            and not canonical.is_array
            and canonical.generic_args
        )

    def element_type(self, type_expr: TypeExpr) -> str:
        """Render a collection's element C type."""
        if type_expr.generic_args:
            return self.render(type_expr.generic_args[0])
        return "void*"

    def format_spec(self, type_expr: TypeExpr | None) -> str:
        """Return the portable printf format for one source type."""
        if type_expr is None:
            return "%d"
        base = type_expr.base
        if base in {"__fn_ptr", "__realtime_fn_ptr"}:
            return "%s"
        if self._identity.is_scalar_string(type_expr) or self._identity.is_c_string_pointer(type_expr):
            return "%s"
        if self.render(type_expr).rstrip().endswith("*") or type_expr.is_array:
            return "%p"
        if base in ("int", "short", "short int", "signed int", "signed short", "signed short int"):
            return "%d"
        if base in ("byte", "uint", "unsigned int", "unsigned short", "unsigned short int", "unsigned char"):
            return "%u"
        if base in ("long", "long int", "signed long", "signed long int"):
            return "%ld"
        if base in ("unsigned long", "unsigned long int"):
            return "%lu"
        if base in ("long long", "long long int", "signed long long", "signed long long int"):
            return "%lld"
        if base in ("unsigned long long", "unsigned long long int"):
            return "%llu"
        if base == "size_t":
            return "%zu"
        if base in ("float", "double"):
            return "%f"
        if base == "long double":
            return "%Lf"
        if base == "char":
            return "%c"
        if base == "bool":
            return "%s"
        return "%d"

    def atomic_lock_free_proofs(self) -> list[IREnumDef]:
        """Prove every concrete atomic type rendered by this translation unit."""
        proofs: list[IREnumDef] = []
        for symbol, payload in self._atomic_types.items():
            macro = self._atomic_lock_free_macro(payload)
            if macro is None:
                raise CodegenError(f"Atomic payload '{self.render(payload)}' has no lock-free proof")
            self._session.require_runtime_header("stdatomic.h")
            proofs.append(
                IREnumDef(
                    name=None,
                    values=[
                        IREnumValue(
                            name=f"__btrc_atomic_lock_free_{symbol}",
                            value=IRBinOp(
                                left=IRLiteral(text="1"),
                                op="/",
                                right=IRBinOp(
                                    left=IRVar(name=macro),
                                    op="==",
                                    right=IRLiteral(text="2"),
                                ),
                            ),
                        )
                    ],
                )
            )
        return proofs

    def _atomic_lock_free_macro(self, payload: TypeExpr) -> str | None:
        payload = self.canonical_type(payload)
        if payload is None:
            return None
        if payload.pointer_depth > 0:
            return "ATOMIC_POINTER_LOCK_FREE"
        if payload.base == "bool":
            return "ATOMIC_BOOL_LOCK_FREE"
        if payload.base in {"int", "signed", "signed int", "uint", "unsigned", "unsigned int"}:
            return "ATOMIC_INT_LOCK_FREE"
        return None

    def consume_function_pointer_typedefs(self) -> list[IRFunctionPointerTypedef]:
        """Drain callback declarations registered since the previous phase."""
        return self._function_pointers.consume_pending()

    def render_parameter(self, type_expr: TypeExpr | None) -> str:
        """Render a parameter type, decaying fixed-size array typedefs to pointers (C11 6.7.6.3p7)."""
        if type_expr is not None and not type_expr.is_array:
            canonical = self.canonical_type(type_expr)
            if canonical is not None and canonical.is_array and canonical.array_size is not None:
                element = TypeSystem.strip_outer_storage(canonical, array=True)
                return f"{self.render(element)}*"
        return self.render(type_expr)

    def _function_pointer_name(self, type_expr: TypeExpr) -> str:
        return_type = self.render(type_expr.generic_args[0])
        parameter_types = [self.render_parameter(argument) for argument in type_expr.generic_args[1:]]
        return self._function_pointers.register(type_expr, return_type=return_type, parameter_types=parameter_types)

    def _typedef_base_is_reference(self, base: str) -> bool:
        if base not in self._typedefs:
            return False
        resolved = self.canonical_type(TypeExpr(base=base))
        return bool(resolved and TypeSystem.resolved_reference_shape(resolved))

    @staticmethod
    def format_c_integer_literal(raw: str | None, value: int) -> str:
        """Return a strict-C11 spelling for one parsed integer literal.

        Binary literals are a btrc source feature, not a C11 feature.  Hexadecimal
        is the equivalent C11 spelling that retains the non-decimal integer-type
        selection rules.  Integer suffix spelling is preserved verbatim.
        """
        if not raw:
            return str(value)
        body_end = len(raw)
        while body_end and raw[body_end - 1] in "uUlL":
            body_end -= 1
        body = raw[:body_end]
        suffix = raw[body_end:]
        if body.startswith(("0b", "0B")):
            return f"0x{int(body[2:], 2):x}{suffix}"
        if body.startswith(("0o", "0O")):
            return f"0{body[2:]}{suffix}"
        return raw

    def optional_zero_value(self, type_expr):
        """Return the strict-C zero/null value for an analyzed expression type."""
        canonical = self.canonical_type(type_expr)
        if canonical is None:
            return IRLiteral(text="0")
        if canonical.base == "void":
            return IRCast(target_type=CType(text="void"), expr=IRLiteral(text="0"))
        c_type = self.render(type_expr)
        if (
            canonical.pointer_depth > 0
            or canonical.is_array
            or canonical.base == "string"
            or (canonical.base in self._analyzed.class_table)
            or c_type.endswith("*")
        ):
            return IRLiteral(text="NULL")
        if (
            canonical.base == "Tuple"
            or TypeSystem.record_tag_name(canonical.base) in self._analyzed.struct_table
            or canonical.base in self._analyzed.rich_enum_table
        ):
            return IRCompoundLiteral(c_type=CType(text=c_type), fields=[])
        return IRLiteral(text="0")

    def has_to_string(self, source_type) -> bool:
        source_type = self.canonical_type(source_type)
        if (
            source_type is None
            or source_type.base not in self._analyzed.class_table
            or source_type.pointer_depth != 1
            or source_type.is_array
        ):
            return False
        method = self._analyzed.class_table[source_type.base].methods.get("toString")
        return_type = self.canonical_type(method.return_type if method is not None else None)
        return bool(method and not method.params and self._identity.is_scalar_string(return_type))

    def to_string_call(self, source_type, value: IRExpr) -> IRExpr:
        cls = self._analyzed.class_table[source_type.base]
        if source_type.generic_args and cls.generic_params:
            prefix = self._identity.specialization_symbol(source_type.base, source_type.generic_args)
        else:
            prefix = source_type.base
        return IRCall(callee=f"{prefix}_toString", args=[value])

    def canonical_type(
        self,
        type_expr: TypeExpr | None,
    ) -> TypeExpr | None:
        """Resolve typedef aliases while composing every use-site modifier."""
        return self._resolve_typedef(self.resolve_active_type(type_expr), frozenset())

    def same_canonical_shape(self, left: TypeExpr | None, right: TypeExpr | None) -> bool:
        """Compare resolved semantic storage without registering C declarations."""
        return bool(
            left is not None and right is not None and self._identity.shape_key(left) == self._identity.shape_key(right)
        )

    def concrete_value_compatible(
        self,
        target_type: TypeExpr | None,
        source_type: TypeExpr | None,
    ) -> bool:
        """Whether one fully specialized value has a portable implicit C conversion."""
        target = self.canonical_type(target_type)
        source = self.canonical_type(source_type)
        if target is None or source is None:
            return False
        if self.render(target) == self.render(source):
            return True
        if TypeSystem.is_numeric_type(target, self._analyzed.enum_table) and TypeSystem.is_numeric_type(
            source,
            self._analyzed.enum_table,
        ):
            return True

        classes = self._analyzed.class_table
        interfaces = self._analyzed.interface_table
        target_is_reference = self._identity.is_reference(target, classes, interfaces)
        source_is_reference = self._identity.is_reference(source, classes, interfaces)
        if source_is_reference and target_is_reference and source.is_const and (not target.is_const):
            return False
        if not self._identity.references_compatible(target, source, classes, interfaces):
            return False

        nominal_types = {*classes, *interfaces}
        if target.base in nominal_types and source.base in nominal_types:
            return self._identity.specialization_is_subtype(source, target, classes, interfaces)
        return True

    def conditional_result_type(
        self,
        true_type: TypeExpr | None,
        false_type: TypeExpr | None,
    ) -> TypeExpr | None:
        """Resolve deferred conditional branches after concrete specialization."""
        if true_type is None or false_type is None:
            return None
        if true_type.base == "null":
            return replace(false_type, is_nullable=True)
        if false_type.base == "null":
            return replace(true_type, is_nullable=True)
        numeric = TypeSystem.numeric_result_type(
            self.canonical_type(true_type), self.canonical_type(false_type), self._analyzed.enum_table
        )
        if numeric is not None:
            return numeric
        if self.concrete_value_compatible(true_type, false_type):
            return true_type
        if self.concrete_value_compatible(false_type, true_type):
            return false_type
        raise CodegenError("Incompatible concrete conditional branches")

    def _resolve_typedef(
        self,
        type_expr: TypeExpr | None,
        seen: frozenset[str],
    ) -> TypeExpr | None:
        if type_expr is None or type_expr.base not in self._typedefs or type_expr.base in seen:
            return type_expr
        if type_expr.pointer_depth > 0 or type_expr.is_array:
            stopped = TypeSystem._fixed_array_alias_base(type_expr, self._typedefs, seen)
            if stopped is not None:
                return TypeSystem.compose_type_expr(type_expr, stopped, reference_shape=stopped)
        resolved = self._resolve_typedef(self._typedefs[type_expr.base], seen | {type_expr.base})
        assert resolved is not None
        return TypeSystem.compose_type_expr(type_expr, resolved, reference_shape=resolved)

    def function_pointer_signature(self, type_expr):
        """Return ``(return, params...)`` only for a directly callable value."""
        resolved = self.canonical_type(type_expr)
        if (
            resolved is None
            or resolved.base not in {"__fn_ptr", "__realtime_fn_ptr"}
            or resolved.pointer_depth != 0
            or resolved.is_array
            or (not resolved.generic_args)
        ):
            return None
        return resolved.generic_args

    def callable_signature(self, type_expr):
        """``(return, params...)`` of a call target: a function pointer, or the
        nullable ``CFunction<...>?``, the same one C word, which analysis
        proved non-null at the call."""
        signature = self.function_pointer_signature(type_expr)
        resolved = self.canonical_type(type_expr)
        if (
            signature is None
            and resolved is not None
            and resolved.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and resolved.pointer_depth == 1
            and not resolved.is_array
            and resolved.generic_args
            and TypeSystem.nullable_collapses_reference_layer(resolved, base_is_reference=True)
        ):
            return resolved.generic_args
        return signature

    def lower_numeric_operation(
        self, operator: str, left: IRExpr, right: IRExpr, left_type: TypeExpr | None, right_type: TypeExpr | None
    ) -> IRExpr:
        result_type = TypeSystem.numeric_result_type(left_type, right_type, self._analyzed.enum_table)
        if result_type is None:
            raise TypedOperatorError(f"cannot resolve numeric result type for operator '{operator}'")
        target = CType(text=self.render(result_type))
        if (
            left_type is not None
            and right_type is not None
            and (not TypeSystem.numeric_operands_need_cast(left_type, right_type, self._analyzed.enum_table))
        ):
            return IRBinOp(left=left, op=operator, right=right)
        return IRBinOp(
            left=IRCast(target_type=target, expr=left), op=operator, right=IRCast(target_type=target, expr=right)
        )

    def lower_numeric_comparison(
        self, operator: str, left: IRExpr, right: IRExpr, left_type: TypeExpr | None, right_type: TypeExpr | None
    ) -> IRExpr:
        """Compare mixed numeric types in their explicit language-level domain."""
        result_type = TypeSystem.numeric_result_type(left_type, right_type, self._analyzed.enum_table)
        if result_type is None:
            raise TypedOperatorError(f"cannot resolve numeric result type for operator '{operator}'")
        if left_type is not None and right_type is not None and (left_type.base == right_type.base):
            return IRBinOp(left=left, op=operator, right=right)
        target = CType(text=self.render(result_type))
        return IRBinOp(
            left=IRCast(target_type=target, expr=left), op=operator, right=IRCast(target_type=target, expr=right)
        )

    def lower_checked_divmod(
        self, operator: str, left: IRExpr, right: IRExpr, left_type: TypeExpr | None, right_type: TypeExpr | None
    ) -> IRExpr:
        if not (
            TypeSystem.is_numeric_type(left_type, self._analyzed.enum_table)
            and TypeSystem.is_numeric_type(right_type, self._analyzed.enum_table)
        ):
            raise TypedOperatorError(f"operator '{operator}' requires numeric operands")
        result_type = TypeSystem.numeric_result_type(left_type, right_type, self._analyzed.enum_table)
        if result_type is None:
            raise TypedOperatorError("cannot resolve divmod result type")
        target = CType(text=self.render(result_type))
        helper = "__btrc_mod" if operator == "%" else "__btrc_div"
        self._session.require_helper(helper)
        call = IRCall(
            callee=helper,
            args=[IRCast(target_type=target, expr=left), IRCast(target_type=target, expr=right)],
            helper_ref=helper,
        )
        return IRCast(target_type=target, expr=call)

    def lower_typed_ternary(
        self,
        condition: IRExpr,
        true_expr: IRExpr,
        false_expr: IRExpr,
        true_type: TypeExpr | None,
        false_type: TypeExpr | None,
        conditional_type: TypeExpr | None = None,
    ) -> IRExpr:
        if self.gpu_values.is_storage(true_type) != self.gpu_values.is_storage(false_type):
            # A 16-bit storage arm meets another type: both arms read as float (gpu-native.md 2.3).
            float_type = TypeExpr(base="float")
            true_expr = self.gpu_values.read(true_expr, true_type)
            false_expr = self.gpu_values.read(false_expr, false_type)
            true_type = float_type if self.gpu_values.is_storage(true_type) else true_type
            false_type = float_type if self.gpu_values.is_storage(false_type) else false_type
        # C has no common type for two different class pointers: an arm that
        # is a subclass or implementer of the conditional's type converts to it.
        true_expr = self.upcast_class_pointer(conditional_type, true_type, true_expr)
        false_expr = self.upcast_class_pointer(conditional_type, false_type, false_expr)
        true_type = self.canonical_type(true_type)
        false_type = self.canonical_type(false_type)
        result_type = TypeSystem.numeric_result_type(true_type, false_type, self._analyzed.enum_table)
        if (
            result_type is not None
            and true_type is not None
            and (false_type is not None)
            and TypeSystem.numeric_operands_need_cast(true_type, false_type, self._analyzed.enum_table)
        ):
            target = CType(text=self.render(result_type))
            true_expr = IRCast(target_type=target, expr=true_expr)
            false_expr = IRCast(target_type=target, expr=false_expr)
        return IRTernary(condition=condition, true_expr=true_expr, false_expr=false_expr)

    def lower_typed_binary(
        self,
        operator: str,
        left: IRExpr,
        right: IRExpr,
        left_type: TypeExpr | None,
        right_type: TypeExpr | None,
        *,
        allow_unresolved_c_operands: bool = False,
        left_is_optional_value: bool = False,
    ) -> IRExpr | None:
        """Lower an operation owned by the shared portable type contract."""
        gpu_value = self.gpu_values.binary(operator, left, right, left_type, right_type)
        if gpu_value is not None:
            return gpu_value
        if self.gpu_values.is_storage(left_type) or self.gpu_values.is_storage(right_type):
            # Float16 and BFloat16 operands are read as float (gpu-native.md 2.3).
            float_type = TypeExpr(base="float")
            left = self.gpu_values.read(left, left_type)
            right = self.gpu_values.read(right, right_type)
            left_type = float_type if self.gpu_values.is_storage(left_type) else left_type
            right_type = float_type if self.gpu_values.is_storage(right_type) else right_type
            lowered = self.lower_typed_binary(
                operator,
                left,
                right,
                left_type,
                right_type,
                allow_unresolved_c_operands=allow_unresolved_c_operands,
                left_is_optional_value=left_is_optional_value,
            )
            return lowered if lowered is not None else IRBinOp(left=left, op=operator, right=right)
        left_type = self.canonical_type(left_type)
        right_type = self.canonical_type(right_type)
        if allow_unresolved_c_operands and operator != "??" and (left_type is None or right_type is None):
            return IRBinOp(left=left, op=operator, right=right)
        if (
            operator == "+"
            and (self._identity.is_scalar_string(left_type) or self._identity.is_c_string_pointer(left_type))
            and (self._identity.is_scalar_string(right_type) or self._identity.is_c_string_pointer(right_type))
            and (self._identity.is_scalar_string(left_type) or self._identity.is_scalar_string(right_type))
        ):
            self._session.require_helper("__btrc_strcat")
            self._session.require_helper("__btrc_string_adopt")
            joined = IRCall(callee="__btrc_strcat", args=[left, right], helper_ref="__btrc_strcat")
            return IRCall(callee="__btrc_string_adopt", args=[joined], helper_ref="__btrc_string_adopt")
        if operator in {"==", "!=", "<", ">", "<=", ">="}:
            return self.lower_typed_comparison(operator, left, right, left_type, right_type)
        if (
            operator in {"+", "-", "*", "&", "|", "^"}
            and TypeSystem.is_numeric_type(left_type, self._analyzed.enum_table)
            and TypeSystem.is_numeric_type(right_type, self._analyzed.enum_table)
        ):
            return self.lower_numeric_operation(operator, left, right, left_type, right_type)
        if operator in {"/", "%"}:
            # IEEE division by zero is defined (an infinity or NaN), so a
            # floating quotient is plain C division with no zero check.
            if operator == "/" and (TypeSystem.is_floating_type(left_type) or TypeSystem.is_floating_type(right_type)):
                return self.lower_numeric_operation(operator, left, right, left_type, right_type)
            return self.lower_checked_divmod(operator, left, right, left_type, right_type)
        if operator == "??":
            return self._lower_null_coalesce(
                left, right, left_type, right_type, left_is_optional_value=left_is_optional_value
            )
        return None

    def lower_typed_comparison(
        self, operator: str, left: IRExpr, right: IRExpr, left_type: TypeExpr | None, right_type: TypeExpr | None
    ) -> IRExpr:
        left_type = self.canonical_type(left_type)
        right_type = self.canonical_type(right_type)
        try:
            domain = self._operator_types.comparison_domain(operator, left_type, right_type)
        except OperatorTypeError as error:
            raise TypedOperatorError(str(error)) from error
        if domain == "string":
            return self._lower_string_comparison(operator, left, right)
        if domain == "reference":
            return self._lower_reference_equality(operator, left, right, left_type, right_type)
        return self.lower_numeric_comparison(operator, left, right, left_type, right_type)

    def lower_generic_intrinsic(
        self,
        name: str,
        operands: list[IRExpr],
        operand_types: list[TypeExpr | None],
    ) -> IRExpr | None:
        """Lower one compiler-owned generic operation through concrete type policy."""
        if name not in GENERIC_INTRINSICS:
            return None
        expected = 1 if name == "__btrc_hash" else 2
        if len(operands) != expected:
            raise CodegenError(f"{name} expects {expected} operand(s), got {len(operands)}")
        if len(operand_types) != expected or any(type_expr is None for type_expr in operand_types):
            raise CodegenError(f"cannot resolve all operand types for {name}")
        if name in GENERIC_COMPARISON_INTRINSICS:
            return self.lower_typed_comparison(
                GENERIC_COMPARISON_INTRINSICS[name],
                operands[0],
                operands[1],
                operand_types[0],
                operand_types[1],
            )
        return self.lower_typed_hash(operands[0], operand_types[0])

    def lower_typed_hash(self, operand: IRExpr, operand_type: TypeExpr | None) -> IRExpr:
        """Lower portable hashing for one concrete analyzed operand type."""
        operand_type = self.canonical_type(operand_type)
        try:
            domain = self._operator_types.hash_domain(operand_type)
        except OperatorTypeError as error:
            raise TypedOperatorError(str(error)) from error
        if domain == "string":
            helper = "__btrc_hash_str"
            self._session.require_helper(helper)
            return IRCall(callee=helper, args=[operand], helper_ref=helper)
        if domain == "integral":
            return IRCast(target_type=CType(text="unsigned int"), expr=operand)
        if domain == "floating":
            helper = "__btrc_hash_real"
            self._session.require_helper(helper)
            return IRCall(callee=helper, args=[operand], helper_ref=helper)
        # Allocations share their low address bits, and a power-of-two table
        # keeps only those, so references crowd a few buckets. A Fibonacci
        # multiply carries every address bit into the result.
        address = IRCast(
            target_type=CType(text="unsigned long long"),
            expr=IRCast(target_type=CType(text="uintptr_t"), expr=operand),
        )
        mixed = IRBinOp(left=address, op="*", right=IRLiteral(text="0x9E3779B97F4A7C15ULL"))
        return IRCast(
            target_type=CType(text="unsigned int"),
            expr=IRBinOp(left=mixed, op=">>", right=IRLiteral(text="32")),
        )

    def _lower_string_comparison(self, operator: str, left: IRExpr, right: IRExpr) -> IRExpr:
        left_name = self._session.fresh_temp("__btrc_cmp_left")
        right_name = self._session.fresh_temp("__btrc_cmp_right")
        left_var = IRVar(name=left_name)
        right_var = IRVar(name=right_name)
        zero = IRLiteral(text="0")
        null = IRLiteral(text="NULL")
        compare_value = IRTernary(
            condition=IRBinOp(left=left_var, op="==", right=right_var),
            true_expr=zero,
            false_expr=IRTernary(
                condition=IRBinOp(left=left_var, op="==", right=null),
                true_expr=IRLiteral(text="-1"),
                false_expr=IRTernary(
                    condition=IRBinOp(left=right_var, op="==", right=null),
                    true_expr=IRLiteral(text="1"),
                    false_expr=IRCall(callee="strcmp", args=[left_var, right_var]),
                ),
            ),
        )
        return IRStmtExpr(
            stmts=[
                IRVarDecl(c_type=CType(text="const char*"), name=left_name),
                IRVarDecl(c_type=CType(text="const char*"), name=right_name),
            ],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=left_var, op="=", right=left),
                    IRBinOp(left=right_var, op="=", right=right),
                    IRBinOp(left=compare_value, op=operator, right=zero),
                ]
            ),
        )

    def _lower_reference_equality(
        self, operator: str, left: IRExpr, right: IRExpr, left_type: TypeExpr | None, right_type: TypeExpr | None
    ) -> IRExpr:
        identity = self._identity
        if identity.is_null(left_type) or identity.is_null(right_type):
            function_type = next(
                (
                    item
                    for item in (left_type, right_type)
                    if item is not None and item.base in {"__fn_ptr", "__realtime_fn_ptr"}
                ),
                None,
            )
            if function_type is not None:
                null_value = IRCast(target_type=CType(text=self.render(function_type)), expr=IRLiteral(text="0"))
                if identity.is_null(left_type):
                    left = null_value
                else:
                    right = null_value
            return IRBinOp(left=left, op=operator, right=right)
        if (
            left_type
            and right_type
            and left_type.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and right_type.base in {"__fn_ptr", "__realtime_fn_ptr"}
        ):
            left_name = self._session.fresh_temp("__btrc_fn_left")
            right_name = self._session.fresh_temp("__btrc_fn_right")
            left_var = IRVar(name=left_name)
            right_var = IRVar(name=right_name)
            pointer_type = CType(text=self.render(left_type))
            return IRStmtExpr(
                stmts=[IRVarDecl(c_type=pointer_type, name=left_name), IRVarDecl(c_type=pointer_type, name=right_name)],
                result=IRCommaExpr(
                    expressions=[
                        IRBinOp(left=left_var, op="=", right=left),
                        IRBinOp(left=right_var, op="=", right=right),
                        IRBinOp(left=left_var, op=operator, right=right_var),
                    ]
                ),
            )
        void_ptr = CType(text="const void*")
        return IRBinOp(
            left=IRCast(target_type=void_ptr, expr=left), op=operator, right=IRCast(target_type=void_ptr, expr=right)
        )

    def _lower_null_coalesce(
        self,
        left: IRExpr,
        right: IRExpr,
        left_type: TypeExpr | None,
        right_type: TypeExpr | None,
        *,
        left_is_optional_value: bool,
    ) -> IRExpr:
        try:
            domain = self._operator_types.coalesce_domain(
                left_type, right_type, left_is_optional_value=left_is_optional_value
            )
        except OperatorTypeError as error:
            raise TypedOperatorError(str(error)) from error
        if domain == "optional_value":
            optional = CTypeLowerer.replace_optional_fallback(left, right)
            if optional is None:
                raise TypedOperatorError("optional-chain coalescing requires structured ternary IR")
            return optional
        result_type = right_type if self._identity.is_null(left_type) else left_type
        if result_type is None:
            raise TypedOperatorError("cannot resolve null-coalescing result type")
        temp_name = self._session.fresh_temp("__nc")
        temp = IRVar(name=temp_name)
        return IRStmtExpr(
            stmts=[IRVarDecl(c_type=CType(text=self.render(result_type)), name=temp_name)],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=temp, op="=", right=left),
                    IRTernary(
                        condition=IRBinOp(left=temp, op="!=", right=IRLiteral(text="NULL")),
                        true_expr=temp,
                        false_expr=right,
                    ),
                ]
            ),
        )

    @staticmethod
    def replace_optional_fallback(left: IRExpr, fallback: IRExpr) -> IRExpr | None:
        """Fuse ``??`` into an optional chain's value-producing IR path."""
        return CTypeLowerer._replace_value_fallback(left, fallback)

    @staticmethod
    def _replace_value_fallback(expr: IRExpr, fallback: IRExpr) -> IRExpr | None:
        if isinstance(expr, IRTernary):
            # In place, as btrcc does: the conditional keeps the value type its
            # lowerer recorded for guard placement (G2).
            expr.false_expr = fallback
            return expr
        if isinstance(expr, IRStmtExpr):
            result = CTypeLowerer._replace_value_fallback(expr.result, fallback)
            return replace(expr, result=result) if result is not None else None
        if isinstance(expr, IRCommaExpr) and expr.expressions:
            expressions = list(expr.expressions)
            rewritten = CTypeLowerer._replace_value_fallback(expressions[-1], fallback)
            if rewritten is not None:
                expressions[-1] = rewritten
                return replace(expr, expressions=expressions)
            result_name = CTypeLowerer._result_var_name(expressions[-1])
            if result_name is None:
                return None
            for index in range(len(expressions) - 2, -1, -1):
                definition = expressions[index]
                if not CTypeLowerer._assigns_var(definition, result_name):
                    continue
                rewritten = CTypeLowerer._replace_value_fallback(definition.right, fallback)
                if rewritten is None:
                    return None
                expressions[index] = replace(definition, right=rewritten)
                return replace(expr, expressions=expressions)
            return None
        if isinstance(expr, IRBinOp) and expr.op == "=":
            right = CTypeLowerer._replace_value_fallback(expr.right, fallback)
            return replace(expr, right=right) if right is not None else None
        if isinstance(expr, IRCast):
            inner = CTypeLowerer._replace_value_fallback(expr.expr, fallback)
            return replace(expr, expr=inner) if inner is not None else None
        return None

    @staticmethod
    def _result_var_name(expr: IRExpr) -> str | None:
        return expr.name if isinstance(expr, IRVar) else None

    @staticmethod
    def _assigns_var(expr: IRExpr, name: str) -> bool:
        return bool(
            isinstance(expr, IRBinOp) and expr.op == "=" and isinstance(expr.left, IRVar) and expr.left.name == name
        )

    @staticmethod
    def is_numeric_type(t: TypeExpr | None) -> bool:
        """Check if a type is numeric."""
        if t is None:
            return False
        return t.base in {"int", "float", "double", "long", "short", "byte", "uint"}

    def is_generic_class_type(self, t: TypeExpr | None) -> bool:
        """Check if a type is a generic class (registered with generic_params)."""
        if t is None or not t.generic_args:
            return False
        info = self._analyzed.class_table.get(t.base)
        return info is not None and bool(info.generic_params)

    def is_direct_generic_instance_reference(self, t: TypeExpr | None) -> bool:
        """Whether ``t`` is one generic heap reference, not storage around it."""
        if not self.is_generic_class_type(t) or t.is_array:
            return False
        depth = t.pointer_depth - int(TypeSystem.nullable_collapses_reference_layer(t))
        return depth <= 1

    def is_subclass(self, sub: str | None, base: str | None) -> bool:
        """True if `base` is a (transitive) parent class of `sub`."""
        if not sub or not base:
            return False
        ct = self._analyzed.class_table
        native = ct.get(sub)
        if native and native.native_language in ("objective-c", "c"):
            target = ct.get(base)
            return bool(
                target
                and target.native_language == native.native_language
                and (sub == base or base in native.native_ancestors)
            )
        seen: set[str] = set()
        pending = [sub]
        while pending:
            cur = pending.pop()
            if cur in seen:
                continue
            if cur == base:
                return True
            seen.add(cur)
            info = ct.get(cur)
            if info is not None:
                pending.extend(info.interfaces)
            else:
                info = self._analyzed.interface_table.get(cur)
            if info is not None and info.parent:
                pending.append(info.parent)
        return False

    def upcast_class_pointer(
        self,
        target_type: TypeExpr | None,
        source_type: TypeExpr | None,
        value: IRExpr,
    ) -> IRExpr:
        """Preserve receiver identity through a checked class/interface upcast."""
        target_type = self.canonical_type(target_type)
        source_type = self.canonical_type(source_type)
        if target_type is None or source_type is None:
            return value
        ct = self._analyzed.class_table
        if target_type.base not in ct and target_type.base not in self._analyzed.interface_table:
            return value
        if source_type.base == target_type.base:
            return value
        if target_type.generic_args:
            if not self._identity.specialization_is_subtype(
                source_type, target_type, ct, self._analyzed.interface_table
            ):
                return value
        elif not self.is_subclass(source_type.base, target_type.base):
            return value
        return IRCast(target_type=CType(text=self.render(target_type)), expr=value)

    def box_exact_value(self, expr, type_expr: TypeExpr | None, *, prefix: str):
        """Evaluate ``expr`` once and copy its exact C representation to a box."""
        canonical = self.canonical_value_type(type_expr)
        if canonical is None or CTypeLowerer.is_scalar_void(canonical):
            return IRLiteral(text="NULL")
        self._session.require_helper("__btrc_safe_realloc")
        storage_c = self.value_storage_c_type(canonical)
        box_name = self._session.fresh_temp(f"{prefix}_box")
        value_name = self._session.fresh_temp(f"{prefix}_value")
        box = IRVar(name=box_name)
        value = IRVar(name=value_name)
        return IRStmtExpr(
            stmts=[
                IRVarDecl(c_type=CType(text=f"{storage_c}*"), name=box_name),
                IRVarDecl(c_type=CType(text=storage_c), name=value_name),
            ],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=value, op="=", right=expr),
                    IRBinOp(
                        left=box,
                        op="=",
                        right=IRCast(
                            target_type=CType(text=f"{storage_c}*"),
                            expr=IRCall(
                                callee="__btrc_safe_realloc",
                                args=[IRLiteral(text="NULL"), IRSizeof(operand=IRDeref(expr=box))],
                                helper_ref="__btrc_safe_realloc",
                            ),
                        ),
                    ),
                    IRBinOp(left=IRDeref(expr=box), op="=", right=value),
                    IRCast(target_type=CType(text="void*"), expr=box),
                ]
            ),
        )

    def unbox_exact_value(self, payload_call, type_expr: TypeExpr | None, *, prefix: str):
        """Copy a boxed value, free its transport, and yield the typed copy."""
        canonical = self.canonical_value_type(type_expr)
        if canonical is None or CTypeLowerer.is_scalar_void(canonical):
            return payload_call
        storage_c = self.value_storage_c_type(canonical)
        payload_name = self._session.fresh_temp(f"{prefix}_payload")
        value_name = self._session.fresh_temp(f"{prefix}_value")
        payload = IRVar(name=payload_name)
        value = IRVar(name=value_name)
        return IRStmtExpr(
            stmts=[
                IRVarDecl(c_type=CType(text="void*"), name=payload_name),
                IRVarDecl(c_type=CType(text=storage_c), name=value_name),
            ],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=payload, op="=", right=payload_call),
                    IRBinOp(
                        left=value,
                        op="=",
                        right=IRDeref(expr=IRCast(target_type=CType(text=f"{storage_c}*"), expr=payload)),
                    ),
                    IRCall(callee="free", args=[payload]),
                    value,
                ]
            ),
        )

    def canonical_value_type(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        """Resolve typedefs while preserving use-site pointer and qualifiers."""
        return self.canonical_type(type_expr)

    def value_storage_c_type(self, type_expr: TypeExpr) -> str:
        """Return one assignable local-storage spelling for ``type_expr``."""
        return self.render(replace(type_expr, is_const=False, is_static=False, is_extern=False, is_volatile=False))

    @staticmethod
    def is_scalar_void(type_expr: TypeExpr) -> bool:
        return type_expr.base == "void" and type_expr.pointer_depth == 0
