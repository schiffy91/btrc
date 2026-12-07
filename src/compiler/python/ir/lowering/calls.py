"""Cohesive calls IR lowering owner."""

from __future__ import annotations

import json
from collections.abc import Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, NamedTuple, Protocol

from src.compiler.python.abi.declarations import DEALLOC_FREE, RETURN_ALIAS, RETURN_FRESH, RETURN_INDEPENDENT
from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.analyzer.gpu import GpuTypedCallPlan
from src.compiler.python.analyzer.ownership import OwnershipAnalyzer
from src.compiler.python.analyzer.program import AnalyzedProgram
from src.compiler.python.analyzer.types import (
    STRING_CONVERSIONS,
    STRING_METHODS,
    TypeIdentity,
    TypeSystem,
)
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.ir.nodes import (
    CType,
    IRBinOp,
    IRCall,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRExpr,
    IRFieldAccess,
    IRFunctionDecl,
    IRIndex,
    IRLiteral,
    IRParam,
    IRStmtExpr,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.syntax.ast.generated import (
    AssignExpr,
    BinaryExpr,
    BoolLiteral,
    BraceInitializer,
    CallExpr,
    CastExpr,
    FieldAccessExpr,
    FStringExpr,
    FStringLiteral,
    FunctionDecl,
    GenericTypeRef,
    Identifier,
    IndexExpr,
    IntLiteral,
    LambdaExpr,
    ListLiteral,
    MapLiteral,
    MethodDecl,
    NewExpr,
    NullLiteral,
    RichEnumVariant,
    SpawnExpr,
    SuperExpr,
    TernaryExpr,
    TupleLiteral,
    TypeExpr,
    UnaryExpr,
    expr,
)

from .types import CodegenError, CTypeLowerer, DefaultArgumentTypeState

if TYPE_CHECKING:
    from src.compiler.python.frontend.sources import SourceMap
    from src.compiler.python.ir.lowering.gpu import GpuLowerer

    from .ownership import (
        CleanupScopeState,
        ManagedLifetimeLowerer,
        ManagedValueSemantics,
        OwnershipLowerer,
        OwnershipOperandOrder,
    )
    from .session import LoweringSession

ADOPT = "adopt"
COPY = "copy"
REJECT = "reject"
# These are dispatch views over the analyzer-owned string-method specification.
_STRING_METHODS = {name: spec.helper for name, spec in STRING_METHODS.items() if spec.helper}
_STRING_TRACK_METHODS = {name for name, spec in STRING_METHODS.items() if spec.tracked}
_STRING_CONVERSION_METHODS = STRING_CONVERSIONS


@dataclass(frozen=True)
class _DeclarationScope:
    function_name: str
    source_file: str
    source_map: SourceMap | None


@dataclass(frozen=True)
class _DefaultArgumentState:
    declaration: _DeclarationScope | None = None


_EMPTY_DEFAULT_ARGUMENT_STATE = _DefaultArgumentState()


class DefaultArgumentLoweringContext:
    """Own call-default substitutions and declaration provenance for one run."""

    def __init__(self, type_identity: TypeIdentity | None = None) -> None:
        self._type_state = DefaultArgumentTypeState(type_identity if type_identity is not None else TypeIdentity())
        self._state = ContextVar(
            f"btrc_default_arguments_{id(self)}",
            default=_EMPTY_DEFAULT_ARGUMENT_STATE,
        )

    @property
    def type_state(self) -> DefaultArgumentTypeState:
        """Expose the invocation-owned substitution state to type lowering."""
        return self._type_state

    @contextmanager
    def scope(
        self,
        param,
        is_default: bool = True,
        *,
        function_name: str | None = None,
        source_file: str = "",
        source_map: SourceMap | None = None,
    ) -> Iterator[None]:
        """Activate one nested argument or declaration lowering scope."""
        current = self._state.get()
        default_type_map = getattr(param, "default_type_map", None) if is_default and param is not None else None
        declaration = current.declaration
        if function_name is not None:
            declaration = _DeclarationScope(
                function_name=function_name,
                source_file=source_file,
                source_map=source_map,
            )
        token = self._state.set(
            _DefaultArgumentState(
                declaration=declaration,
            )
        )
        try:
            with self._type_state.scope(default_type_map):
                yield
        finally:
            self._state.reset(token)

    def resolve_type(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        """Apply the active default parameter's concrete type substitutions."""
        return self._type_state.resolve(type_expr)

    def _declaration_position(self, node) -> tuple[str, int]:
        """The file and line a predefined identifier freezes, at its declaration site."""
        declaration = self._state.get().declaration
        source_file = declaration.source_file
        source_line = node.line or 0
        if declaration.source_map is not None:
            mapped = declaration.source_map.declaration(
                declaration.source_file,
                source_line,
            )
            if mapped is not None:
                mapped_file, source_line = mapped
                source_file = source_file or mapped_file
        return source_file, source_line

    def predefined_identifier(self, node) -> str | None:
        """Freeze a predefined identifier at its declaration site."""
        declaration = self._state.get().declaration
        if declaration is None:
            return None
        source_file, source_line = self._declaration_position(node)
        if node.name == "__func__":
            return json.dumps(declaration.function_name)
        if node.name == "__LINE__":
            return str(source_line)
        if node.name == "__FILE__" and source_file:
            return json.dumps(source_file)
        return None

    def positioned_source(self, node) -> str | None:
        """The file whose positions a predefined identifier copies, or None."""
        if self._state.get().declaration is None or node.name not in {"__LINE__", "__FILE__"}:
            return None
        return self._declaration_position(node)[0] or None


@dataclass(frozen=True)
class CallOperand:
    """One source operand evaluated before invoking a managed call."""

    node: object
    type_expr: object
    c_type: str
    lowered: IRExpr
    keep: bool = False
    pin: bool = False
    owned: bool = False
    transferred: bool = False


@dataclass(frozen=True, slots=True)
class CallResultPlan:
    """Result lifetime contract applied after a call is materialized."""

    c_type: str | None
    type_expr: TypeExpr | None = None
    opaque: bool = False
    source_site: object | None = None
    promote: bool = False
    owned: bool = False


@dataclass(frozen=True)
class OperandEvaluation:
    """A source-ordered operand prefix reusable by calls and declarations."""

    declarations: list
    prefix: list
    handoffs: list
    suffix: list
    values: dict[int, object]
    ownership: dict[int, bool]

    @property
    def before_value(self) -> list:
        """Runtime expressions that must run before constructing the value."""
        return [*self.prefix, *self.handoffs]


class CallBoundaryLowerer:
    """Sequence call operands and their ARC lifetime transitions."""

    def __init__(
        self,
        context: LoweringSession,
        lifetime: ManagedLifetimeLowerer,
        values: ManagedValueSemantics,
    ) -> None:
        self._session = context
        self._lifetime = lifetime
        self._values = values

    def materialize(
        self,
        evaluation: OperandEvaluation,
        call: IRExpr,
        result: CallResultPlan,
    ) -> IRExpr:
        """Apply one result contract to an already materialized call."""
        if self._session.is_unevaluated:
            return call
        declarations = evaluation.declarations
        suffix = evaluation.suffix
        sequence = evaluation.before_value
        if result.opaque:
            self._append_opaque_result(sequence, suffix, call, result)
        elif result.c_type is not None and result.c_type != "void":
            self._append_typed_result(sequence, suffix, declarations, call, result)
        else:
            sequence.append(call)
            sequence.extend(suffix)
            sequence.append(IRCast(target_type=CType(text="void"), expr=IRLiteral(text="0")))
        return IRStmtExpr(stmts=declarations, result=IRCommaExpr(expressions=sequence))

    @staticmethod
    def start() -> OperandEvaluation:
        """Create an empty source-ordered operand transaction."""
        return OperandEvaluation([], [], [], [], {}, {})

    def evaluate(self, operands: list[CallOperand]) -> OperandEvaluation:
        """Prepare already lowered operands in source order."""
        evaluation = self.start()
        for operand in operands:
            self.append(evaluation, operand)
        return evaluation

    def append(
        self,
        evaluation: OperandEvaluation,
        operand: CallOperand,
    ) -> None:
        """Append one explicitly lowered operand to a typed transaction."""
        if self._session.is_unevaluated:
            evaluation.values[id(operand.node)] = operand.lowered
            evaluation.ownership[id(operand.node)] = False
            return
        declarations = evaluation.declarations
        prefix = evaluation.prefix
        handoffs = evaluation.handoffs
        suffix = evaluation.suffix
        overrides = evaluation.values
        declaration = self._temporary("__btrc_call_operand", operand.c_type)
        declarations.append(declaration)
        value = IRVar(name=declaration.name)
        lowered = operand.lowered
        value.record_array_stabilization(lowered, operand.type_expr)
        prefix.append(IRBinOp(left=value, op="=", right=lowered))
        if operand.owned:
            self._lifetime.declare_managed_slot(declaration, operand.type_expr)
        if operand.keep or operand.pin:
            retained_decl = self._temporary("__btrc_kept_operand", operand.c_type)
            declarations.append(retained_decl)
            retained = IRVar(name=retained_decl.name)
            prefix.extend(
                [self._lifetime.retain_value(value, operand.type_expr), IRBinOp(left=retained, op="=", right=value)]
            )
            self._lifetime.declare_managed_slot(retained_decl, operand.type_expr)
            suffix.extend(self._lifetime.release_and_clear(retained, operand.type_expr, declarations, operand.c_type))
        call_value = value
        if operand.owned:
            if operand.transferred:
                handoff_decl = self._temporary("__btrc_transferred_operand", operand.c_type)
                declarations.append(handoff_decl)
                call_value = IRVar(name=handoff_decl.name)
                handoffs.extend(
                    [
                        IRBinOp(left=call_value, op="=", right=value),
                        IRBinOp(left=value, op="=", right=IRLiteral(text="NULL")),
                    ]
                )
            else:
                suffix.extend(self._lifetime.release_and_clear(value, operand.type_expr, declarations, operand.c_type))
        overrides[id(operand.node)] = call_value
        evaluation.ownership[id(operand.node)] = bool(operand.owned and operand.transferred)

    def _append_opaque_result(self, sequence, suffix, call, result: CallResultPlan) -> None:
        if result.c_type is not None or result.type_expr is not None:
            raise ValueError("opaque call result cannot also have a concrete type")
        if result.source_site is None:
            raise ValueError("opaque call result requires a source site")
        if suffix:
            CallLowerer.reject_opaque_result_cleanup(result.source_site)
        self._lifetime.contain_untyped_call(call)
        sequence.append(call)

    def _append_typed_result(self, sequence, suffix, declarations, call, plan: CallResultPlan) -> None:
        assert plan.c_type is not None
        result_decl = self._temporary("__btrc_call_result", plan.c_type)
        declarations.append(result_decl)
        result = IRVar(name=result_decl.name)
        sequence.append(IRBinOp(left=result, op="=", right=call))
        if plan.promote:
            if plan.type_expr is None:
                raise ValueError("managed result promotion requires its semantic type")
            sequence.append(self._lifetime.retain_value(result, plan.type_expr))
        protect_result = bool(
            (plan.type_expr is not None) and (plan.owned or plan.promote) and (self._values.is_managed(plan.type_expr))
        )
        if protect_result:
            self._lifetime.declare_managed_slot(result_decl, plan.type_expr)
            handoff_decl = self._temporary("__btrc_call_result_handoff", plan.c_type)
            declarations.append(handoff_decl)
            handoff = IRVar(name=handoff_decl.name)
        sequence.extend(suffix)
        if protect_result:
            sequence.extend(
                [
                    IRBinOp(left=handoff, op="=", right=result),
                    IRBinOp(left=result, op="=", right=IRLiteral(text="NULL")),
                    handoff,
                ]
            )
        else:
            sequence.append(result)

    def _temporary(self, prefix: str, c_type: str, init=None) -> IRVarDecl:
        declaration = IRVarDecl(c_type=CType(text=c_type), name=self._session.fresh_temp(prefix), init=init)
        self._session.record_declaration(declaration)
        return declaration


class CallableStorageBoundary:
    """Validate callable representation and ownership across storage boundaries."""

    def __init__(
        self,
        analyzed: AnalyzedProgram,
        values: ManagedValueSemantics,
        type_identity: TypeIdentity,
    ) -> None:
        self._analyzed = analyzed
        self._values = values
        self._type_identity = type_identity

    def is_managed_callable(self, type_expr: TypeExpr | None) -> bool:
        """Whether a bare function pointer returns an ARC-managed value."""
        resolved = self._values.canonical(type_expr)
        return bool(
            self.is_callable(resolved) and resolved.generic_args and self._values.is_managed(resolved.generic_args[0])
        )

    def is_callable(self, type_expr: TypeExpr | None) -> bool:
        """Whether a type is one scalar bare function-pointer value."""
        resolved = self._values.canonical(type_expr)
        return bool(
            resolved is not None
            and resolved.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and (resolved.pointer_depth == 0)
            and (not resolved.is_array)
        )

    def reject_persistent_escape(
        self,
        expected_type: TypeExpr | None,
        value: object | None,
        boundary: str,
        provenance: CallableProvenance,
    ) -> None:
        """Reject a callback whose ownership tag cannot survive storage."""
        self._reject_environment_callable(expected_type, value, boundary, provenance)
        if not self._contains_unsafe_managed_callback(expected_type, value, provenance):
            return
        raise CodegenError(
            f"Managed-return callback cannot cross {boundary}; bare __fn_ptr storage erases its return ABI"
        )

    def reject_local_declaration(
        self,
        expected_type: TypeExpr | None,
        value: object | None,
        provenance: CallableProvenance,
    ) -> None:
        """Keep direct local callables typed while validating aggregate slots."""
        resolved = expected_type or provenance.type_of(value)
        if self.is_callable(resolved):
            self._reject_environment_callable(
                resolved,
                value,
                "local callable storage",
                provenance,
                allow_direct_lambda=True,
            )
            return
        self.reject_persistent_escape(
            resolved,
            value,
            "aggregate storage",
            provenance,
        )

    def reject_assignment(self, assignment: AssignExpr, provenance: CallableProvenance) -> None:
        """Reject an assignment that erases a callback's return ABI."""
        if assignment.op != "=":
            return
        target = assignment.target
        target_type = provenance.type_of(target)
        if (
            isinstance(target, Identifier)
            and self.is_managed_callable(target_type)
            and provenance.is_local(target.name)
        ):
            return
        if isinstance(target, Identifier):
            boundary = "aggregate storage" if provenance.is_local(target.name) else "global storage"
        elif isinstance(target, FieldAccessExpr):
            boundary = "field storage"
        elif isinstance(target, IndexExpr):
            boundary = "indexed storage"
        else:
            boundary = "persistent storage"

        evaluation = provenance.plan_evaluation((assignment,))
        value_entry = evaluation.entries.get(id(assignment.value), evaluation.incoming)
        with provenance.at_flow(value_entry):
            self.reject_persistent_escape(
                target_type,
                assignment.value,
                boundary,
                provenance,
            )

    def reject_call_argument(
        self,
        parameter,
        value: object | None,
        provenance: CallableProvenance,
    ) -> None:
        """Keep an untagged callable parameter on the borrowed-return ABI."""
        self._reject_environment_callable(
            parameter.type,
            value,
            f"parameter '{parameter.name}'",
            provenance,
        )
        if not self._contains_unsafe_managed_callback(parameter.type, value, provenance):
            return
        if not self.is_managed_callable(parameter.type):
            raise CodegenError(
                f"Managed-return callback cannot cross parameter '{parameter.name}'; "
                "an erased or opaque value cannot preserve its return ownership ABI"
            )
        raise CodegenError(
            f"Managed-return callback for parameter {parameter.name} erases "
            "its source-owned return ABI; bare __fn_ptr parameters accept only "
            "borrowed C callbacks"
        )

    def reject_address_escape(self, operand: object | None, provenance: CallableProvenance) -> None:
        """Reject aliases that can mutate a tracked callable slot indirectly."""
        if not (
            operand is not None
            and self._is_storage_expression(operand, provenance)
            and self.is_managed_callable(provenance.type_of(operand))
        ):
            return
        raise CodegenError(
            "Managed-return callable storage cannot be addressed; an alias cannot preserve flow-sensitive return ownership ABI"
        )

    def reject_nonportable_callable_cast(self, expression: CastExpr, provenance: CallableProvenance) -> None:
        """Reject strict-C-invalid casts between function and data domains."""
        target = self._values.canonical(expression.target_type)
        target_callable = self.is_callable(target)
        source = self._values.canonical(provenance.type_of(expression.expr))
        source_callable = self.is_callable(source)
        carries_callable = self._contains_callable_value(expression.expr, provenance, managed=False)
        if target_callable and (not source_callable):
            if isinstance(expression.expr, NullLiteral) or (
                isinstance(expression.expr, IntLiteral) and expression.expr.value == 0
            ):
                return
            raise CodegenError("Function pointers cannot be cast from object pointers or integer values in strict C11")
        if carries_callable and (not target_callable):
            if target is not None and target.base == "bool" and (target.pointer_depth == 0):
                return
            raise CodegenError("Function pointers cannot be cast to object pointers or integer values in strict C11")

    def _reject_environment_callable(
        self,
        expected_type: TypeExpr | None,
        value: object | None,
        boundary: str,
        provenance: CallableProvenance,
        *,
        allow_direct_lambda: bool = False,
    ) -> None:
        if allow_direct_lambda and isinstance(value, LambdaExpr):
            return
        if not self._contains_environment_callable(expected_type, value, provenance):
            return
        raise CodegenError(
            f"Environment-requiring callable value cannot cross {boundary}; bare __fn_ptr has no tagged receiver or closure environment"
        )

    def _contains_environment_callable(
        self, expected_type: TypeExpr | None, value: object | None, provenance: CallableProvenance
    ) -> bool:
        if value is None:
            return False
        expected = self._values.canonical(expected_type)
        if expected is None:
            return provenance.requires_environment(value)
        if self.is_callable(expected):
            return provenance.requires_environment(value)
        slots = provenance.literal_slots(expected, value)
        if slots is not None:
            return self._environment_slots_contain(slots, provenance)
        return provenance.requires_environment(value)

    def _environment_slots_contain(self, slots, provenance: CallableProvenance) -> bool:
        """Check aggregate closure environments in persistent source flow."""
        flow = provenance.snapshot()
        for slot_type, element in slots:
            with provenance.at_flow(flow):
                if self._contains_environment_callable(slot_type, element, provenance):
                    return True
                flow = provenance.plan_evaluation((element,)).outgoing
        return False

    def _unsafe_slots_contain(self, slots, provenance: CallableProvenance) -> bool:
        """Check aggregate managed callbacks in persistent source flow."""
        flow = provenance.snapshot()
        for slot_type, element in slots:
            with provenance.at_flow(flow):
                if self._contains_unsafe_managed_callback(slot_type, element, provenance):
                    return True
                flow = provenance.plan_evaluation((element,)).outgoing
        return False

    def _contains_unsafe_managed_callback(
        self, expected_type: TypeExpr | None, value: object | None, provenance: CallableProvenance
    ) -> bool:
        if value is None:
            return False
        expected = self._values.canonical(expected_type)
        if expected is None:
            return self._contains_callable_value(value, provenance, managed=True)
        if expected.base == "bool" and expected.pointer_depth == 0:
            return False
        if self.is_managed_callable(expected):
            return provenance.evaluated_return_abi(value) is not CallableReturnABI.BORROWED
        slots = provenance.literal_slots(expected, value)
        if slots is not None:
            return self._unsafe_slots_contain(slots, provenance)
        if self._erases_managed_callable_value(expected, value, provenance):
            return True
        if self._is_validated_reference_owner(expected):
            return False
        return self._type_contains_managed_callback(expected, provenance)

    def _contains_callable_value(
        self, expression: object | None, provenance: CallableProvenance, *, managed: bool
    ) -> bool:
        if expression is None:
            return False
        type_expr = self._values.canonical(provenance.type_of(expression))
        if self.is_managed_callable(type_expr) if managed else self.is_callable(type_expr):
            return True
        if isinstance(expression, CastExpr):
            return self._contains_callable_value(expression.expr, provenance, managed=managed)
        if isinstance(expression, UnaryExpr) and expression.op in {"&", "*"}:
            return self._contains_callable_value(expression.operand, provenance, managed=managed)
        if isinstance(expression, AssignExpr):
            return self._contains_callable_value(expression.value, provenance, managed=managed)
        if isinstance(expression, TernaryExpr):
            return self._contains_callable_value(
                expression.true_expr, provenance, managed=managed
            ) or self._contains_callable_value(expression.false_expr, provenance, managed=managed)
        if isinstance(expression, BinaryExpr) and expression.op == "??":
            return self._contains_callable_value(
                expression.left, provenance, managed=managed
            ) or self._contains_callable_value(expression.right, provenance, managed=managed)
        if isinstance(expression, (BraceInitializer, ListLiteral, TupleLiteral)):
            return any(
                self._contains_callable_value(element, provenance, managed=managed) for element in expression.elements
            )
        if isinstance(expression, MapLiteral):
            return any(
                self._contains_callable_value(entry.key, provenance, managed=managed)
                or self._contains_callable_value(entry.value, provenance, managed=managed)
                for entry in expression.entries
            )
        return False

    def _erases_managed_callable_value(
        self, expected_type: object | None, value: object | None, provenance: CallableProvenance
    ) -> bool:
        if value is None:
            return False
        expected = self._values.canonical(expected_type)
        if expected is not None and expected.base == "bool" and expected.pointer_depth == 0 and not expected.is_array:
            return False
        if expected is not None and self.is_managed_callable(expected):
            return False
        slots = provenance.literal_slots(expected, value) if expected is not None else None
        if slots is not None:
            return any(
                self._erases_managed_callable_value(slot_type, element, provenance) for slot_type, element in slots
            )
        return self._contains_callable_value(value, provenance, managed=True)

    def _is_storage_expression(self, expression: object, provenance: CallableProvenance) -> bool:
        if isinstance(expression, Identifier):
            return bool(provenance.is_local(expression.name) or expression.name in self._analyzed.global_var_types)
        if isinstance(expression, (FieldAccessExpr, IndexExpr)):
            return True
        return bool(isinstance(expression, UnaryExpr) and expression.op == "*")

    def _is_validated_reference_owner(self, expected_type: TypeExpr | None) -> bool:
        expected = self._values.canonical(expected_type)
        return bool(
            expected is not None and (expected.pointer_depth > 0 or expected.base in self._analyzed.class_table)
        )

    def _type_contains_managed_callback(
        self,
        expected_type: TypeExpr | None,
        provenance: CallableProvenance,
        seen: frozenset[tuple] = frozenset(),
    ) -> bool:
        expected = self._values.canonical(expected_type)
        if expected is None:
            return False
        if self.is_managed_callable(expected):
            return True
        if self._is_validated_reference_owner(expected):
            return False
        key = self._type_identity.shape_key(expected)
        if key in seen:
            return False
        seen = seen | {key}
        if expected.is_array:
            return self._type_contains_managed_callback(
                TypeSystem.strip_outer_storage(expected, array=True), provenance, seen
            )
        if expected.pointer_depth > 0:
            return False
        if expected.base in {"Array", "List", "Set", "Vector"}:
            return bool(
                len(expected.generic_args) == 1
                and self._type_contains_managed_callback(expected.generic_args[0], provenance, seen)
            )
        if expected.base in {"Map", "Tuple"}:
            return any(
                self._type_contains_managed_callback(argument, provenance, seen) for argument in expected.generic_args
            )
        declaration = provenance.struct_declaration(expected)
        return bool(
            declaration is not None
            and any(
                self._type_contains_managed_callback(field.type, provenance, seen)
                for field in TypeSystem.record_fields(declaration)
            )
        )


class CallableReturnABI(StrEnum):
    """Ownership convention used by a managed-return function pointer."""

    BORROWED = "borrowed"
    OWNED = "owned"
    AMBIGUOUS = "ambiguous"

    @classmethod
    def join(cls, left: CallableReturnABI, right: CallableReturnABI) -> CallableReturnABI:
        return left if left is right else cls.AMBIGUOUS


@dataclass(frozen=True, slots=True)
class CallableEnvironment:
    """The lifted function and stack environment behind a closure binding."""

    function_name: str
    variable_name: str


@dataclass(frozen=True, slots=True)
class CallableBinding:
    """Flow-sensitive metadata for one lexical callable binding."""

    type_expr: TypeExpr
    return_abi: CallableReturnABI
    environment: CallableEnvironment | None = None


@dataclass(frozen=True, slots=True)
class CallableFlowSnapshot:
    """One immutable-by-contract callable dataflow state."""

    bindings: dict[str, CallableBinding]


@dataclass(slots=True)
class CallableFlowIsolation:
    """One explicit branch flow isolated from its incoming state."""

    incoming: CallableFlowSnapshot
    outgoing: CallableFlowSnapshot | None = None


@dataclass(frozen=True, slots=True)
class CallableCallEffect:
    """The exact managed-result ABI observed before lowering call operands."""

    call_id: int
    return_abi: CallableReturnABI
    returns_owned: bool


@dataclass(frozen=True, slots=True)
class CallableEvaluationPlan:
    """Entry state per evaluated AST node and the sequence's outgoing state."""

    incoming: CallableFlowSnapshot
    entries: dict[int, CallableFlowSnapshot]
    outgoing: CallableFlowSnapshot


@dataclass(slots=True)
class CallableLexicalScope:
    """Declarations and displaced bindings owned by one lexical block."""

    declared: set[str]
    shadowed: dict[str, CallableBinding | None]


@dataclass(slots=True)
class ExceptionalCallableCapture:
    """Callable states visible to exceptional exits from one try region."""

    entry_bindings: dict[str, CallableBinding]
    scope_depth: int
    states: list[CallableFlowSnapshot]


@dataclass(slots=True)
class LoopCallableCapture:
    """Callable states reaching the active loop's structured exits."""

    entry_bindings: dict[str, CallableBinding]
    scope_depth: int
    break_states: list[CallableFlowSnapshot]
    continue_states: list[CallableFlowSnapshot]


@dataclass(slots=True)
class SwitchCallableCapture:
    """Callable states that leave one switch through a structured break."""

    entry_bindings: dict[str, CallableBinding]
    scope_depth: int
    break_states: list[CallableFlowSnapshot]


@dataclass(slots=True)
class CallableMutationCapture:
    """Callable bindings that a lowered region may explicitly rebind."""

    names: set[str]


@dataclass(frozen=True, slots=True)
class CallableLoopFlow:
    """Edge-specific callable states produced by one lowered loop body."""

    head: CallableFlowSnapshot
    break_states: tuple[CallableFlowSnapshot, ...]
    backedge_states: tuple[CallableFlowSnapshot, ...]


@dataclass(frozen=True, slots=True)
class LoopConditionReachability:
    """The statically reachable exits from one loop condition."""

    can_exit: bool
    can_repeat: bool


class CallableSignatureLowerer:
    """Own immutable source-callable naming and C parameter representation."""

    def __init__(self, analyzed: AnalyzedProgram, types: CTypeLowerer) -> None:
        self._analyzed = analyzed
        self._types = types
        self._generic_parameter_names: frozenset[str] | None = None

    def source_binding_c_name(self, name: str) -> str:
        """Return a C binding name that cannot collide with a source type."""
        if name in HOSTED_ABI.macros or self._binding_conflicts_with_type(name):
            return f"__btrc_source_{name}"
        return name

    @staticmethod
    def payload_field_c_name(name: str) -> str:
        """Return the generated member name for one rich-enum payload slot.

        A member lives in C's own member namespace, so shadowing a source type
        needs no rename; a hosted macro does, because the preprocessor would
        rewrite the member itself.
        """

        return f"__btrc_source_{name}" if name in HOSTED_ABI.macros else name

    def _binding_conflicts_with_type(self, name: str) -> bool:
        if name in HOSTED_ABI.typedefs:
            return True
        tables = (
            self._analyzed.class_table,
            self._analyzed.interface_table,
            self._analyzed.struct_table,
            self._analyzed.typedef_table,
            self._analyzed.enum_table,
            self._analyzed.rich_enum_table,
        )
        if any(name in table for table in tables):
            return True
        return name in self._generic_parameters()

    def _generic_parameters(self) -> frozenset[str]:
        """Every class, interface and method type-parameter name, indexed once.

        Lowering never mutates the analyzed declaration tables, so one index
        answers every binding for this program instead of rescanning them.
        """
        if self._generic_parameter_names is None:
            names: set[str] = set()
            for table in (self._analyzed.class_table, self._analyzed.interface_table):
                for info in table.values():
                    names.update(info.generic_params)
            for info in self._analyzed.class_table.values():
                for method in info.methods.values():
                    names.update(method.generic_params)
            self._generic_parameter_names = frozenset(names)
        return self._generic_parameter_names

    def source_function_c_name(self, name: str, call=None) -> str:
        """Return the isolated C symbol for a concrete source function."""
        declaration = self._analyzed.function_table.get(name)
        origin = getattr(declaration, "source_file", None)
        if isinstance(origin, NativeHeaderSource) and origin.call_contract is not None:
            return origin.call_contract.adapter_symbol(name)
        if declaration is None or declaration.body is None or (declaration.gpu is not None):
            return name
        if call is not None and id(call) in self._analyzed.hosted_call_ids:
            return name
        return HOSTED_ABI.source_function_symbol(name)

    def lower_source_param(self, parameter, *, resolved_type=None) -> IRParam:
        return self.lower_named_source_type_param(
            parameter.type,
            self._types.render_parameter(parameter.type),
            parameter.name,
            resolved_type=resolved_type,
        )

    def lower_named_source_type_param(
        self,
        type_expr,
        c_type,
        name,
        *,
        resolved_type=None,
    ) -> IRParam:
        represented_type = resolved_type or type_expr
        return IRParam(
            c_type=c_type if isinstance(c_type, CType) else CType(text=c_type),
            name=self.source_binding_c_name(name),
            is_volatile=self._types.volatile_qualifies_object(represented_type),
            is_register=bool(type_expr and type_expr.is_register),
            effective_is_volatile=self._types.effective_outer_volatile(represented_type),
        )


class LoweredExpressionTypes(Protocol):
    """Exact expression types supplied by the expression lowering owner."""

    def resolved_expression_type(self, expression: object) -> TypeExpr | None: ...


class CallableProvenance:
    """Own callable bindings and their abstract flow for one emitted function."""

    def __init__(
        self,
        analyzed: AnalyzedProgram,
        session: LoweringSession,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        expression_types: LoweredExpressionTypes,
    ) -> None:
        self._analyzed = analyzed
        self._session = session
        self._types = types
        self._signatures = signatures
        self._expression_types = expression_types
        self._bindings: dict[str, CallableBinding] = {}
        self._scopes: list[CallableLexicalScope] = []
        self._exception_captures: list[ExceptionalCallableCapture] = []
        self._loop_captures: list[LoopCallableCapture] = []
        self._switch_captures: list[SwitchCallableCapture] = []
        self._mutation_captures: list[CallableMutationCapture] = []
        self._observer_suppression_depth = 0
        self._declaration_scope_bases: list[int] = []

    def type_of(self, expression: object) -> TypeExpr | None:
        return self._session.type_of(expression)

    def resolved_type(self, expression: object) -> TypeExpr | None:
        return self._expression_types.resolved_expression_type(expression)

    def is_local(self, name: str) -> bool:
        if self._declaration_scope_bases:
            scopes = self._scopes[self._declaration_scope_bases[-1] :]
            external = False
        else:
            scopes = self._scopes
            external = self._session.local_is_declared(name)
        return bool(external or any(name in scope.declared for scope in reversed(scopes)))

    def source_binding_c_name(self, name: str) -> str:
        return self._signatures.source_binding_c_name(name)

    def payload_field_c_name(self, name: str) -> str:
        return self._signatures.payload_field_c_name(name)

    def source_field_c_name(self, receiver, name: str) -> str:
        """Return the generated field name for a rich-enum payload slot."""
        if name not in HOSTED_ABI.macros:
            return name
        if not isinstance(receiver, FieldAccessExpr):
            return name
        data_access = receiver.obj
        if not isinstance(data_access, FieldAccessExpr) or data_access.field != "data":
            return name
        root = data_access.obj
        root_type = self.type_of(root)
        declaration = self._analyzed.rich_enum_table.get(root_type.base) if root_type is not None else None
        if declaration is None:
            return name
        variant = next(
            (item for item in declaration.variants if item.name == receiver.field),
            None,
        )
        if variant is None or all(parameter.name != name for parameter in variant.params):
            return name
        return self.payload_field_c_name(name)

    def source_function_c_name(self, name: str, call=None) -> str:
        return self._signatures.source_function_c_name(name, call)

    def lower_source_param(self, parameter, *, resolved_type=None) -> IRParam:
        return self._signatures.lower_source_param(parameter, resolved_type=resolved_type)

    def lower_named_source_type_param(
        self,
        type_expr,
        c_type,
        name,
        *,
        resolved_type=None,
    ) -> IRParam:
        return self._signatures.lower_named_source_type_param(
            type_expr,
            c_type,
            name,
            resolved_type=resolved_type,
        )

    def environment(self, name: str) -> CallableEnvironment | None:
        binding = self._bindings.get(name)
        return binding.environment if binding is not None else None

    def return_abi_for_name(self, name: str) -> CallableReturnABI:
        binding = self._bindings.get(name)
        return binding.return_abi if binding is not None else CallableReturnABI.BORROWED

    def begin_scope(self) -> CallableLexicalScope:
        scope = CallableLexicalScope(declared=set(), shadowed={})
        self._scopes.append(scope)
        return scope

    @property
    def scope_depth(self) -> int:
        return len(self._scopes)

    def declared_names(self, depth: int) -> frozenset[str]:
        return frozenset(self._scopes[depth - 1].declared)

    def project_goto(
        self, depth: int, *, declared: frozenset[str] | None = None, entered: set[str] = frozenset()
    ) -> CallableFlowSnapshot:
        bindings = self._bindings.copy()
        for scope in reversed(self._scopes[depth:]):
            for name in scope.declared:
                displaced = scope.shadowed[name]
                if displaced is None:
                    bindings.pop(name, None)
                else:
                    bindings[name] = displaced
        if declared is not None:
            scope = self._scopes[depth - 1]
            for name in scope.declared - declared:
                displaced = scope.shadowed[name]
                if displaced is None:
                    bindings.pop(name, None)
                else:
                    bindings[name] = displaced
        for name in entered:
            bindings.pop(name, None)
        return CallableFlowSnapshot(bindings)

    def enter_label(self, pending: list[CallableFlowSnapshot], *, falls_in: bool) -> CallableFlowSnapshot:
        states = [*([self.snapshot()] if falls_in else []), *pending]
        if states:
            self.join_flows(*states)
        return self.snapshot()

    def require_goto_back_edge(self, name: str, entry: CallableFlowSnapshot, incoming: CallableFlowSnapshot) -> None:
        self.require_loop_edge_invariant(entry, incoming, edge=f"back-edge from goto '{name}'")

    def finish_scope(self, scope: CallableLexicalScope) -> None:
        if not self._scopes or self._scopes[-1] is not scope:
            raise RuntimeError("callable lexical scopes must be properly nested")
        self._scopes.pop()
        result = self._bindings.copy()
        for name in scope.declared:
            displaced = scope.shadowed[name]
            if displaced is None:
                result.pop(name, None)
            else:
                result[name] = displaced
        self._bindings = result

    def bind_local(
        self,
        name: str,
        type_expr: TypeExpr | None,
        initializer: object | None,
        *,
        environment: CallableEnvironment | None = None,
    ) -> None:
        self._declare(name)
        resolved = self._canonical(type_expr)
        if not self._is_callable_type(resolved):
            self._bindings.pop(name, None)
            return
        self._bindings[name] = CallableBinding(
            type_expr=resolved,
            return_abi=self.return_abi(initializer) if initializer is not None else CallableReturnABI.BORROWED,
            environment=environment,
        )

    def bind_captured_local(
        self,
        name: str,
        type_expr: TypeExpr | None,
        initializer: object,
        *,
        function_name: str,
        variable_name: str,
    ) -> None:
        """Bind one stack closure to its lifted function and environment."""
        self.bind_local(
            name,
            type_expr,
            initializer,
            environment=CallableEnvironment(function_name, variable_name),
        )

    def bind_borrowed(self, name: str, type_expr: TypeExpr | None) -> None:
        self.bind_local(name, type_expr, None)

    def bind_with_abi(self, name: str, type_expr: TypeExpr | None, return_abi: CallableReturnABI) -> None:
        if not isinstance(return_abi, CallableReturnABI):
            raise ValueError(f"invalid callable return ABI: {return_abi!r}")
        self.bind_local(name, type_expr, None)
        binding = self._bindings.get(name)
        if binding is not None:
            self._bindings[name] = replace(binding, return_abi=return_abi)

    def shadow(self, name: str) -> None:
        self._declare(name)
        self._bindings.pop(name, None)

    def rebind_assignment(self, assignment: AssignExpr) -> None:
        if assignment.op != "=" or not isinstance(assignment.target, Identifier):
            return
        name = assignment.target.name
        binding = self._bindings.get(name)
        if binding is None:
            return
        resolved = self._canonical(self.type_of(assignment.target))
        if resolved is None:
            resolved = binding.type_expr
        if not self._is_callable_type(resolved):
            return
        self._bindings[name] = CallableBinding(
            type_expr=resolved,
            return_abi=self.return_abi(assignment.value),
            environment=self._expression_environment(assignment.value),
        )
        self._record_mutation(name)
        self.record_exceptional_flow()

    def is_callable(self, type_expr: TypeExpr | None) -> bool:
        """Return whether a type is one scalar bare function-pointer value."""
        resolved = self._canonical(type_expr)
        return bool(
            resolved is not None
            and resolved.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and resolved.pointer_depth == 0
            and not resolved.is_array
        )

    @staticmethod
    def _callable_sources(expression: object | None) -> Iterator[object | None]:
        """Values a projection or conditional can select, in source order."""
        pending = [expression]
        while pending:
            value = pending.pop()
            if isinstance(value, CastExpr):
                pending.append(value.expr)
            elif isinstance(value, UnaryExpr) and value.op in {"&", "*"}:
                pending.append(value.operand)
            elif isinstance(value, AssignExpr):
                pending.append(value.value)
            elif isinstance(value, TernaryExpr):
                pending.extend((value.false_expr, value.true_expr))
            elif isinstance(value, BinaryExpr) and value.op == "??":
                pending.extend((value.right, value.left))
            else:
                yield value

    def requires_environment(self, expression: object | None) -> bool:
        """Return whether a callable expression needs state beyond a bare pointer."""
        for value in self._callable_sources(expression):
            if isinstance(value, LambdaExpr) and value.captures:
                return True
            if isinstance(value, Identifier) and self.environment(value.name) is not None:
                return True
            if isinstance(value, FieldAccessExpr) and self._is_bound_instance_method(value):
                return True
        return False

    def literal_slots(self, expected_type: object, value: object):
        """Return contextual aggregate slots, or ``None`` for a scalar value."""
        expected = self._canonical(expected_type)
        if expected is None:
            return None
        if isinstance(value, (BraceInitializer, ListLiteral)):
            if expected.is_array and TypeSystem.has_designators(value):
                plan = TypeSystem.initializer_slots(
                    self._analyzed.initializer_slot_plans, self._analyzed, expected, value
                )
                return tuple((slot.type, slot.element) for slot in plan.slots)
            if expected.is_array:
                element_type = TypeSystem.strip_outer_storage(expected, array=True)
                return tuple((element_type, element) for element in value.elements)
            if expected.base in {"Array", "List", "Set", "Vector"} and len(expected.generic_args) == 1:
                return tuple((expected.generic_args[0], element) for element in value.elements)
            if expected.base == "Tuple":
                return tuple(zip(expected.generic_args, value.elements))
            declaration = self.struct_declaration(expected)
            if declaration is not None:
                slots = TypeSystem.initializer_leaf_slots(
                    self._analyzed.initializer_slot_plans, self._analyzed, declaration, value
                )
                return tuple((slot.type, slot.element) for slot in slots)
        if isinstance(value, TupleLiteral) and expected.base == "Tuple":
            return tuple(zip(expected.generic_args, value.elements))
        if isinstance(value, MapLiteral) and expected.base == "Map" and len(expected.generic_args) == 2:
            key_type, value_type = expected.generic_args
            return tuple(slot for entry in value.entries for slot in ((key_type, entry.key), (value_type, entry.value)))
        return None

    def struct_declaration(self, expected_type: object):
        """Return a complete by-value struct declaration for a source type."""
        expected = self._canonical(expected_type)
        if expected is None or expected.pointer_depth > 0:
            return None
        declaration = self._analyzed.struct_table.get(TypeSystem.record_tag_name(expected.base))
        if declaration is None or declaration.is_forward:
            return None
        return declaration

    def _canonical(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        return self._types.canonical_type(type_expr)

    def _is_bound_instance_method(self, expression: FieldAccessExpr) -> bool:
        receiver = expression.obj
        if isinstance(receiver, Identifier) and not self.is_local(receiver.name):
            static_owner = self._analyzed.class_table.get(receiver.name)
            if static_owner is not None:
                method = static_owner.methods.get(expression.field)
                return bool(method is not None and method.access != "class")
        receiver_type = self._canonical(self.type_of(receiver))
        if receiver_type is None:
            return False
        class_info = self._analyzed.class_table.get(receiver_type.base)
        if class_info is not None:
            if expression.field in class_info.fields or expression.field in class_info.properties:
                return False
            if (
                not receiver_type.is_array
                and receiver_type.pointer_depth <= 1
                and class_info.fields.get("len") is not None
                and (
                    (
                        receiver_type.base in {"Array", "List", "Map", "Set", "Vector"}
                        and receiver_type.generic_args
                        and expression.field in {"length", "size"}
                    )
                    or (
                        receiver_type.base in {"Bytes", "StringBuilder"}
                        and not receiver_type.generic_args
                        and expression.field == "length"
                    )
                )
            ):
                return False
            method = class_info.methods.get(expression.field)
            if method is not None:
                return method.access != "class"
        interface_info = self._analyzed.interface_table.get(receiver_type.base)
        if interface_info is not None and expression.field in interface_info.methods:
            return True
        return bool(
            (receiver_type.base == "Thread" and expression.field == "join")
            or (receiver_type.base == "Mutex" and expression.field in {"get", "set", "destroy"})
            or (receiver_type.base == "string" and expression.field != "length")
        )

    def return_abi(self, expression: object | None) -> CallableReturnABI:
        sources = self._callable_sources(expression)
        abi = self._source_return_abi(next(sources))
        for source in sources:
            if abi is not self._source_return_abi(source):
                return CallableReturnABI.AMBIGUOUS
        return abi

    def _source_return_abi(self, expression: object | None) -> CallableReturnABI:
        if isinstance(expression, LambdaExpr):
            return CallableReturnABI.OWNED
        if isinstance(expression, Identifier):
            binding = self._bindings.get(expression.name)
            if binding is not None:
                return binding.return_abi
            if self.is_local(expression.name):
                return CallableReturnABI.BORROWED
            declaration = self._analyzed.function_table.get(expression.name)
            origin = declaration.source_file if declaration is not None else None
            if declaration is not None and (
                declaration.body is not None
                or (
                    isinstance(origin, NativeHeaderSource)
                    and origin.call_contract is not None
                    and origin.call_contract.returns_owned
                )
            ):
                return CallableReturnABI.OWNED
            return CallableReturnABI.BORROWED
        if isinstance(expression, FieldAccessExpr):
            declaration = self._source_static_method(expression)
            if declaration is not None and declaration.body is not None:
                return CallableReturnABI.OWNED
        return CallableReturnABI.BORROWED

    def evaluated_return_abi(self, expression: object | None) -> CallableReturnABI:
        """Classify a value after its own source-ordered side effects.

        The transaction is provenance-only: real lowering still emits and
        applies the expression exactly once. This lets pre-lowering ownership
        boundaries inspect the value at the semantic point where it exists.
        """
        incoming = self.snapshot()
        try:
            with self._without_flow_observers():
                return self._evaluate_expression(expression)
        finally:
            self.restore(incoming)

    def plan_evaluation(self, expressions: Iterable[object]) -> CallableEvaluationPlan:
        """Model one source-ordered operand sequence without emitting it."""
        incoming = self.snapshot()
        entries: dict[int, CallableFlowSnapshot] = {}
        try:
            with self._without_flow_observers():
                for expression in expressions:
                    self._evaluate_expression(expression, entries)
                outgoing = self.snapshot()
        finally:
            self.restore(incoming)
        return CallableEvaluationPlan(incoming, entries, outgoing)

    @contextmanager
    def at_flow(self, state: CallableFlowSnapshot):
        """Run nested planning in an explicit abstract-flow entry state."""
        current = self.snapshot()
        self.restore(state)
        try:
            yield
        finally:
            self.restore(current)

    @contextmanager
    def declaration_default_callable_scope(
        self,
        parameters,
        parameter_index: int,
        bound_nodes,
        flow_entries: Mapping[int, CallableFlowSnapshot] | None = None,
    ):
        """Resolve a default in its declaration scope with prior argument ABIs."""
        prior_abis = []
        for index in range(parameter_index):
            node = bound_nodes[index]
            parameter = parameters[index]
            if node is parameter.default:
                prior_abis.append(None)
                continue
            if node is None:
                prior_abis.append(CallableReturnABI.BORROWED)
                continue
            entry = flow_entries.get(id(node)) if flow_entries is not None else None
            if entry is None:
                prior_abis.append(self.evaluated_return_abi(node))
            else:
                with self.at_flow(entry):
                    prior_abis.append(self.evaluated_return_abi(node))
        caller_bindings = self._bindings
        self._bindings = {}
        base = len(self._scopes)
        scope = self.begin_scope()
        self._declaration_scope_bases.append(base)
        try:
            for index in range(parameter_index):
                parameter = parameters[index]
                abi = prior_abis[index]
                if abi is None:
                    abi = self.evaluated_return_abi(bound_nodes[index])
                self.bind_with_abi(parameter.name, parameter.type, abi)
            yield
        finally:
            self._declaration_scope_bases.pop()
            self.finish_scope(scope)
            self._bindings = caller_bindings

    def conditional_branch_entries(
        self, expression: object
    ) -> tuple[
        tuple[object, CallableFlowSnapshot],
        tuple[object, CallableFlowSnapshot],
    ]:
        """Return each conditional branch with its abstract entry flow."""
        incoming = self.snapshot()
        try:
            with self._without_flow_observers():
                if isinstance(expression, TernaryExpr):
                    self._evaluate_expression(expression.condition)
                    branch_entry = self.snapshot()
                    return (
                        (expression.true_expr, branch_entry),
                        (expression.false_expr, branch_entry),
                    )
                if isinstance(expression, BinaryExpr) and expression.op == "??":
                    left_entry = self.snapshot()
                    self._evaluate_expression(expression.left)
                    right_entry = self.snapshot()
                    return (
                        (expression.left, left_entry),
                        (expression.right, right_entry),
                    )
                raise TypeError("conditional callable facts require ternary or null-coalescing expression")
        finally:
            self.restore(incoming)

    def capture_call_effect(
        self,
        expression: CallExpr,
        planned_receiver_type: TypeExpr | None = None,
    ) -> CallableCallEffect:
        """Freeze the callee ABI before any argument can mutate its binding.

        ``planned_receiver_type`` is the receiver type the call plan resolved.
        It stands in only where analysis has no type for the receiver: a
        call-valued receiver in a generic body, whose method is known to the
        plan alone.
        """
        return_abi = self.evaluated_return_abi(expression.callee)
        return CallableCallEffect(
            call_id=id(expression),
            return_abi=return_abi,
            returns_owned=self._call_returns_owned(expression, return_abi, planned_receiver_type),
        )

    def call_returns_owned(self, expression: CallExpr, effect: CallableCallEffect | None = None) -> bool:
        """Whether a call uses btrc's caller-owned managed-result ABI."""
        if effect is None:
            effect = self.capture_call_effect(expression)
        if effect.call_id != id(expression):
            raise ValueError("callable call effect does not belong to this call")
        return effect.returns_owned

    def _binary_evaluation(
        self, root: BinaryExpr, entries: dict[int, CallableFlowSnapshot] | None
    ) -> Generator[object, CallableReturnABI, CallableReturnABI]:
        """Evaluate the two operands in order and join the skipped short-circuit path."""
        pending = [(root, 0)]
        skipped: list[tuple[CallableFlowSnapshot, CallableReturnABI]] = []
        abi = CallableReturnABI.BORROWED
        while pending:
            node, phase = pending.pop()
            conditional = node.op in {"??", "&&", "||"}
            if phase == 2:
                if conditional:
                    skipped_right, left_abi = skipped.pop()
                    self.join_flows(skipped_right, self.snapshot())
                    abi = CallableReturnABI.join(left_abi, abi) if node.op == "??" else CallableReturnABI.BORROWED
                else:
                    abi = CallableReturnABI.BORROWED
                continue
            pending.append((node, phase + 1))
            if phase == 0:
                if entries is not None:
                    entries.setdefault(id(node), self.snapshot())
                child = node.left
            else:
                if conditional:
                    skipped.append((self.snapshot(), abi))
                child = node.right
            if isinstance(child, BinaryExpr):
                pending.append((child, 0))
            else:
                abi = yield child
        return abi

    def _evaluate_expression(
        self, expression: object | None, entries: dict[int, CallableFlowSnapshot] | None = None
    ) -> CallableReturnABI:
        """Apply only callable-binding effects in language evaluation order.

        Each expression kind is a coroutine that yields the operand it needs
        next and receives that operand's ABI, so nesting depth costs heap, not
        stack.
        """
        stack = [self._evaluation(expression, entries)]
        result: CallableReturnABI | None = None
        while True:
            try:
                operand = stack[-1].send(result)
            except StopIteration as finished:
                stack.pop()
                result = finished.value
                if not stack:
                    return result
                continue
            stack.append(self._evaluation(operand, entries))
            result = None

    def _evaluation(
        self, expression: object | None, entries: dict[int, CallableFlowSnapshot] | None
    ) -> Generator[object, CallableReturnABI, CallableReturnABI]:
        if expression is None:
            return CallableReturnABI.BORROWED
        if isinstance(expression, BinaryExpr):
            return (yield from self._binary_evaluation(expression, entries))
        if entries is not None:
            entries.setdefault(id(expression), self.snapshot())
        if isinstance(expression, AssignExpr):
            yield from self._assignment_target_evaluation(expression.target, entries)
            value_abi = yield expression.value
            if expression.op == "=" and isinstance(expression.target, Identifier):
                binding = self._bindings.get(expression.target.name)
                if binding is not None:
                    resolved = self._canonical(self.type_of(expression.target))
                    self._bindings[expression.target.name] = CallableBinding(
                        type_expr=resolved or binding.type_expr,
                        return_abi=value_abi,
                        environment=self._expression_environment(expression.value),
                    )
                    self._record_mutation(expression.target.name)
                    self.record_exceptional_flow()
            return value_abi
        if isinstance(expression, TernaryExpr):
            (yield expression.condition)
            branch_entry = self.snapshot()
            true_abi = yield expression.true_expr
            true_flow = self.snapshot()
            self.restore(branch_entry)
            false_abi = yield expression.false_expr
            false_flow = self.snapshot()
            self.join_flows(true_flow, false_flow)
            return CallableReturnABI.join(true_abi, false_abi)
        if isinstance(expression, CastExpr):
            return (yield expression.expr)
        if isinstance(expression, UnaryExpr):
            return (yield expression.operand)
        if isinstance(expression, CallExpr):
            (yield expression.callee)
            if isinstance(expression.callee, FieldAccessExpr) and expression.callee.optional:
                skipped = self.snapshot()
                for argument in expression.args:
                    (yield argument)
                executed = self.snapshot()
                self.join_flows(skipped, executed)
                return self.return_abi(expression)
            for argument in expression.args:
                (yield argument)
            return self.return_abi(expression)
        if isinstance(expression, NewExpr):
            for argument in expression.args:
                (yield argument)
            return self.return_abi(expression)
        if isinstance(expression, SpawnExpr):
            (yield expression.fn)
            return CallableReturnABI.BORROWED
        if isinstance(expression, FieldAccessExpr):
            (yield expression.obj)
            return self.return_abi(expression)
        if isinstance(expression, IndexExpr):
            (yield expression.obj)
            (yield expression.index)
            return self.return_abi(expression)
        if isinstance(expression, (BraceInitializer, ListLiteral, TupleLiteral)):
            for element in expression.elements:  # noqa: UP028 - the driver sends each operand's ABI back, which a plain iterator cannot take
                (yield element)
            return CallableReturnABI.BORROWED
        if isinstance(expression, MapLiteral):
            for entry in expression.entries:
                (yield entry.key)
                (yield entry.value)
            return CallableReturnABI.BORROWED
        if isinstance(expression, FStringLiteral):
            for part in expression.parts:
                if isinstance(part, FStringExpr):
                    (yield part.expression)
            return CallableReturnABI.BORROWED
        return self.return_abi(expression)

    def _assignment_target_evaluation(
        self, target: object, entries: dict[int, CallableFlowSnapshot] | None
    ) -> Generator[object, CallableReturnABI]:
        if isinstance(target, FieldAccessExpr):
            (yield target.obj)
        elif isinstance(target, IndexExpr):
            (yield target.obj)
            (yield target.index)
        elif isinstance(target, UnaryExpr) and target.op == "*":
            (yield target.operand)

    def _call_returns_owned(
        self,
        expression: CallExpr,
        return_abi: CallableReturnABI,
        planned_receiver_type: TypeExpr | None = None,
    ) -> bool:
        callee = expression.callee
        if isinstance(callee, Identifier) and id(expression) in self._analyzed.hosted_call_ids:
            return False
        if return_abi is CallableReturnABI.AMBIGUOUS:
            raise CodegenError(
                "Managed-return __fn_ptr call has ambiguous ownership ABI after control flow; keep source and foreign callbacks in separate bindings"
            )
        if return_abi is CallableReturnABI.OWNED:
            return True
        if isinstance(callee, Identifier):
            if self.is_local(callee.name):
                return False
            declaration = self._analyzed.function_table.get(callee.name)
            return bool(
                (callee.name == "Mutex" and declaration is None)
                or callee.name in self._analyzed.class_table
                or (declaration is not None and declaration.body is not None)
            )
        if not isinstance(callee, FieldAccessExpr):
            return False
        receiver = callee.obj
        if isinstance(receiver, Identifier) and (not self.is_local(receiver.name)):
            static_info = self._analyzed.class_table.get(receiver.name)
            if static_info is not None:
                static_method = static_info.methods.get(callee.field)
                if static_method is not None:
                    return bool(static_method.body is not None or static_info.native_language)
        receiver_type = self._canonical(self.type_of(receiver))
        if receiver_type is None:
            receiver_type = self._canonical(planned_receiver_type)
        if receiver_type is None:
            return False
        if receiver_type.base == "Thread" and callee.field == "join":
            return True
        if receiver_type.base == "Mutex" and callee.field == "get":
            return True
        class_info = self._analyzed.class_table.get(receiver_type.base)
        if class_info is not None and callee.field in class_info.methods:
            return True
        interface_info = self._analyzed.interface_table.get(receiver_type.base)
        return bool(interface_info is not None and callee.field in interface_info.methods)

    def snapshot(self) -> CallableFlowSnapshot:
        return CallableFlowSnapshot(self._bindings.copy())

    def restore(self, state: CallableFlowSnapshot) -> None:
        self._bindings = state.bindings.copy()

    def join_flows(self, *states: CallableFlowSnapshot) -> None:
        if not states:
            return
        keys = set().union(*(state.bindings.keys() for state in states))
        joined: dict[str, CallableBinding] = {}
        for name in keys:
            if any(name not in state.bindings for state in states):
                raise RuntimeError("callable flow join received mismatched lexical bindings")
            present = [state.bindings[name] for state in states]
            abis = {state.bindings[name].return_abi for state in states}
            environments = {state.bindings[name].environment for state in states}
            joined[name] = replace(
                present[0],
                return_abi=next(iter(abis)) if len(abis) == 1 else CallableReturnABI.AMBIGUOUS,
                environment=next(iter(environments)) if len(environments) == 1 else None,
            )
        self._bindings = joined

    def merge_flows(self, *states: CallableFlowSnapshot) -> CallableFlowSnapshot:
        """Return a joined state without changing the current owner state."""
        if not states:
            return self.snapshot()
        current = self.snapshot()
        try:
            self.join_flows(*states)
            return self.snapshot()
        finally:
            self.restore(current)

    def begin_mutation_capture(self) -> CallableMutationCapture:
        capture = CallableMutationCapture(names=set())
        self._mutation_captures.append(capture)
        return capture

    def finish_mutation_capture(self, capture: CallableMutationCapture) -> frozenset[str]:
        if not self._mutation_captures or self._mutation_captures[-1] is not capture:
            raise RuntimeError("callable mutation captures must be properly nested")
        self._mutation_captures.pop()
        return frozenset(capture.names)

    def project_mutations(
        self, *, all_result: CallableFlowSnapshot, continuation_entry: CallableFlowSnapshot, mutated: Iterable[str]
    ) -> CallableFlowSnapshot:
        """Apply one lowered region's conservative transfer to live entries."""
        bindings = continuation_entry.bindings.copy()
        for name in mutated:
            if name in all_result.bindings:
                bindings[name] = all_result.bindings[name]
            else:
                bindings.pop(name, None)
        return CallableFlowSnapshot(bindings)

    def complete_loop(
        self,
        flow: CallableLoopFlow,
        *,
        backedge_states: Iterable[CallableFlowSnapshot] | None = None,
        condition_can_exit: bool,
        condition_can_repeat: bool = True,
    ) -> None:
        """Prove loop-head invariance and install only reachable loop edges.

        A pre-test loop whose condition is the direct literal ``false`` (or
        zero) still has its body lowered, but none of that body's abstract
        callable-flow edges are reachable.  Dynamic and true conditions keep
        the conservative repeated-edge proof.
        """
        backedges = (
            tuple(flow.backedge_states if backedge_states is None else backedge_states) if condition_can_repeat else ()
        )
        for state in backedges:
            self.require_loop_edge_invariant(flow.head, state, edge="back-edge")
        exits = [*flow.break_states] if condition_can_repeat else []
        if condition_can_exit:
            exits.append(flow.head)
        if exits:
            self.join_flows(*exits)
        else:
            self.restore(flow.head)

    def complete_do_while(
        self,
        flow: CallableLoopFlow,
        *,
        condition_flow: CallableFlowSnapshot | None,
        condition_reachability: LoopConditionReachability,
    ) -> None:
        """Complete a loop whose body has one guaranteed first execution.

        ``condition_flow`` exists only when a reachable fallthrough or
        ``continue`` edge evaluates the condition.  A literal-false condition
        cannot return to the body, so that first iteration may establish a new
        callable ABI.  Conditions that may repeat remain fail-closed because
        the emitted body must be valid for both its first and later entries.
        """
        if condition_flow is not None and condition_reachability.can_repeat:
            self.require_loop_edge_invariant(flow.head, condition_flow, edge="condition edge")
        exits = [*flow.break_states]
        if condition_flow is not None and condition_reachability.can_exit:
            exits.append(condition_flow)
        if exits:
            self.join_flows(*exits)
        else:
            self.restore(flow.head)

    @classmethod
    def condition_reachability(cls, expression: object) -> LoopConditionReachability:
        """Return the condition edges reachable from a direct literal."""
        if isinstance(expression, BoolLiteral):
            return LoopConditionReachability(can_exit=not expression.value, can_repeat=expression.value)
        if isinstance(expression, IntLiteral):
            can_repeat = expression.value != 0
            return LoopConditionReachability(can_exit=not can_repeat, can_repeat=can_repeat)
        return LoopConditionReachability(can_exit=True, can_repeat=True)

    def require_loop_edge_invariant(
        self, expected: CallableFlowSnapshot, actual: CallableFlowSnapshot, *, edge: str
    ) -> None:
        """Reject an edge whose callable representation changes the loop head."""
        if actual.bindings == expected.bindings:
            return
        changed = sorted(
            name
            for name in expected.bindings.keys() | actual.bindings.keys()
            if expected.bindings.get(name) != actual.bindings.get(name)
        )
        names = ", ".join(changed) or "<unknown>"
        raise CodegenError(
            f"Callable ownership ABI must be invariant across a repeated loop {edge}; changed binding(s): {names}"
        )

    @contextmanager
    def isolated_flow(self):
        """Isolate one explicitly traversed branch and expose its exit flow."""
        isolation = CallableFlowIsolation(incoming=self.snapshot())
        try:
            yield isolation
        finally:
            isolation.outgoing = self.snapshot()
            self.restore(isolation.incoming)

    def begin_exception_capture(self) -> ExceptionalCallableCapture:
        capture = ExceptionalCallableCapture(
            entry_bindings=self._bindings.copy(), scope_depth=len(self._scopes), states=[]
        )
        self._exception_captures.append(capture)
        self.record_exceptional_flow()
        return capture

    def finish_exception_capture(self, capture: ExceptionalCallableCapture) -> list[CallableFlowSnapshot]:
        if not self._exception_captures or self._exception_captures[-1] is not capture:
            raise RuntimeError("callable exceptional-flow captures must be properly nested")
        self._exception_captures.pop()
        return capture.states

    def record_exceptional_flow(self) -> None:
        if self._observer_suppression_depth:
            return
        for capture in self._exception_captures:
            state = self._restricted_snapshot(capture.entry_bindings, capture.scope_depth)
            if not capture.states or capture.states[-1] != state:
                capture.states.append(state)

    def begin_loop_capture(self) -> LoopCallableCapture:
        capture = LoopCallableCapture(
            entry_bindings=self._bindings.copy(), scope_depth=len(self._scopes), break_states=[], continue_states=[]
        )
        self._loop_captures.append(capture)
        return capture

    def finish_loop_capture(
        self, capture: LoopCallableCapture
    ) -> tuple[list[CallableFlowSnapshot], list[CallableFlowSnapshot]]:
        if not self._loop_captures or self._loop_captures[-1] is not capture:
            raise RuntimeError("callable loop captures must be properly nested")
        self._loop_captures.pop()
        return (capture.break_states, capture.continue_states)

    def begin_switch_capture(self) -> SwitchCallableCapture:
        capture = SwitchCallableCapture(
            entry_bindings=self._bindings.copy(), scope_depth=len(self._scopes), break_states=[]
        )
        self._switch_captures.append(capture)
        return capture

    def finish_switch_capture(self, capture: SwitchCallableCapture) -> list[CallableFlowSnapshot]:
        if not self._switch_captures or self._switch_captures[-1] is not capture:
            raise RuntimeError("callable switch captures must be properly nested")
        self._switch_captures.pop()
        return capture.break_states

    def record_control_exit(self, kind: str, control_context: Iterable[str]) -> None:
        targets = {"loop", "switch"} if kind == "break" else {"loop"}
        target = next((candidate for candidate in reversed(tuple(control_context)) if candidate in targets), None)
        if target == "switch":
            if not self._switch_captures:
                return
            capture = self._switch_captures[-1]
            state = self._restricted_snapshot(capture.entry_bindings, capture.scope_depth)
            if not capture.break_states or capture.break_states[-1] != state:
                capture.break_states.append(state)
            return
        if target != "loop" or not self._loop_captures:
            return
        capture = self._loop_captures[-1]
        state = self._restricted_snapshot(capture.entry_bindings, capture.scope_depth)
        states = capture.break_states if kind == "break" else capture.continue_states
        if not states or states[-1] != state:
            states.append(state)

    def _declare(self, name: str) -> None:
        if not self._scopes:
            return
        scope = self._scopes[-1]
        if name in scope.declared:
            return
        scope.declared.add(name)
        scope.shadowed[name] = self._bindings.get(name)

    def _record_mutation(self, name: str) -> None:
        if self._observer_suppression_depth:
            return
        for capture in self._mutation_captures:
            capture.names.add(name)

    @contextmanager
    def _without_flow_observers(self):
        """Keep abstract queries from publishing phantom control-flow facts."""
        self._observer_suppression_depth += 1
        try:
            yield
        finally:
            self._observer_suppression_depth -= 1

    def _source_static_method(self, expression: FieldAccessExpr):
        receiver = expression.obj
        if isinstance(receiver, GenericTypeRef):
            class_info = self._analyzed.class_table.get(receiver.type.base)
            if class_info is None:
                return None
            declaration = class_info.methods.get(expression.field)
            if declaration is None or declaration.access != "class":
                return None
            return declaration
        if not isinstance(receiver, Identifier) or self.is_local(receiver.name):
            return None
        class_info = self._analyzed.class_table.get(receiver.name)
        if class_info is None:
            return None
        declaration = class_info.methods.get(expression.field)
        if declaration is None or declaration.access != "class":
            return None
        return declaration

    def _is_callable_type(self, type_expr: TypeExpr | None) -> bool:
        return self.is_callable(type_expr)

    def _expression_environment(self, expression: object) -> CallableEnvironment | None:
        if isinstance(expression, Identifier):
            return self.environment(expression.name)
        if isinstance(expression, CastExpr):
            return self._expression_environment(expression.expr)
        if isinstance(expression, UnaryExpr) and expression.op in {"&", "*"}:
            return self._expression_environment(expression.operand)
        if isinstance(expression, AssignExpr):
            return self._expression_environment(expression.value)
        return None

    def _restricted_snapshot(
        self, entry_bindings: dict[str, CallableBinding], scope_depth: int
    ) -> CallableFlowSnapshot:
        bindings: dict[str, CallableBinding] = {}
        active_scopes = self._scopes[scope_depth:]
        for name, entry in entry_bindings.items():
            binding = self._bindings.get(name, entry)
            for scope in reversed(active_scopes):
                if name in scope.declared:
                    binding = scope.shadowed[name]
            bindings[name] = binding if binding is not None else entry
        return CallableFlowSnapshot(bindings)


@dataclass(frozen=True)
class DefaultTarget:
    declaration: object
    c_name: str
    owner_name: str = ""
    class_prefix: str = ""
    self_type: TypeExpr | None = None
    substitutions: dict | None = None


@dataclass(frozen=True, slots=True)
class GenericDefaultHelperPlan:
    """A specialized default body awaiting ordinary function lowering."""

    target: DefaultTarget
    symbol: str
    parameters: tuple[object, ...]
    parameter_index: int
    helper_parameters: tuple[IRParam, ...]


@dataclass(frozen=True)
class PreparedValue:
    """A lowered value after target-directed conversion."""

    value: IRExpr
    effective_type: object
    owned: bool
    converted: bool = False


@dataclass(frozen=True, slots=True)
class ValuePreparationPlan:
    """Target-directed value facts resolved before expression traversal."""

    source: object
    source_type: TypeExpr | None
    target_type: TypeExpr | None
    hosted_mode: str | None
    source_owned: bool
    lowered_owned: bool
    string_conversion: bool

    @property
    def effective_type(self) -> TypeExpr | None:
        if self.string_conversion:
            return TypeExpr(base="string")
        if self.hosted_mode in {ADOPT, COPY}:
            return self.target_type
        return self.source_type or self.target_type

    @property
    def owned(self) -> bool:
        return bool(self.lowered_owned or self.string_conversion or self.hosted_mode in {ADOPT, COPY})


@dataclass(frozen=True)
class PrintfArg:
    """A format fragment and the exact C expression it accepts."""

    format_spec: str
    value: IRExpr


class CallDispatch(StrEnum):
    """The lowering owner selected for one analyzed source call."""

    DIRECT = "direct"
    CALLABLE = "callable"
    STRING_HELPER = "string_helper"
    STRING_SPECIAL = "string_special"
    STRING_CONVERSION = "string_conversion"
    BUILTIN_TO_STRING = "builtin_to_string"
    BUILTIN_LEN = "builtin_len"
    BUILTIN_PRINT = "builtin_print"
    MUTEX_CONSTRUCTOR = "mutex_constructor"
    ATOMIC_CONSTRUCTOR = "atomic_constructor"
    SPAN_CONSTRUCTOR = "span_constructor"
    SPAN_METHOD = "span_method"
    IMMEDIATE_LAMBDA = "immediate_lambda"
    GPU_VALUE = "gpu_value"


@dataclass(frozen=True, slots=True)
class CallPlan:
    source: CallExpr | NewExpr
    dispatch: CallDispatch
    callee: expr | str | None
    receiver: expr | None
    parameters: tuple[ResolvedCallParameter, ...]
    bindings: tuple[CallArgumentBinding, ...]
    declaration: FunctionDecl | MethodDecl | RichEnumVariant | None
    result_type: TypeExpr | None
    variadic: bool = False
    receiver_type: TypeExpr | None = None
    member_name: str = ""
    rich_enum_constructor: RichEnumConstructorPlan | None = None
    # A typed GPU call: its binding arguments are packed into the last one.
    gpu_call: GpuTypedCallPlan | None = None


@dataclass(frozen=True, slots=True)
class RichEnumConstructorPlan:
    """The shallow payload boundary selected by a rich-enum variant call."""

    enum_name: str
    variant_name: str


@dataclass(frozen=True, slots=True)
class ResolvedCallParameter:
    """One call parameter after target-specific generic substitution."""

    name: str
    type: TypeExpr
    default: expr | None
    keep: bool
    transferred: bool
    default_type_map: Mapping[str, TypeExpr]


class CallArgumentBinding(NamedTuple):
    """One source-ordered explicit or parameter-ordered default binding."""

    parameter_index: int | None
    source: expr
    is_default: bool


class MutexConstructorLowerer(Protocol):
    """Narrow concurrency port for the language-level Mutex constructor."""

    def create_mutex_value(self, value: IRExpr, value_type: TypeExpr) -> IRExpr:
        """Materialize one typed Mutex owner."""
        ...


class CallLowerer:
    """Own calls lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        default_context: DefaultArgumentLoweringContext,
        type_identity: TypeIdentity,
        ownership: OwnershipLowerer,
        values: ManagedValueSemantics,
        operand_order: OwnershipOperandOrder,
        mutex_constructor: MutexConstructorLowerer,
        cleanup_scope: CleanupScopeState,
        gpu: GpuLowerer | None = None,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._default_arguments = default_context
        self._type_identity = type_identity
        self._ownership = ownership
        self._values = values
        self._operand_order = operand_order
        self._mutex_constructor = mutex_constructor
        self._cleanup_scope = cleanup_scope
        self._gpu = gpu
        self._default_argument_helpers: set[str] = set()
        # Unique owners and COM interfaces publish their methods as generated adapters.
        self._native_unique_methods = {
            (declaration.name, method.name): (
                f"__btrc_{declaration.source_file.resource.ownership}_{declaration.name}_{method.name}_public"
            )
            for declaration in analyzed.program.declarations
            if isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            and declaration.source_file.resource is not None
            and declaration.source_file.resource.ownership in ("unique", "com")
            for method in declaration.members
            if isinstance(method, MethodDecl)
        }

    def _method_symbol(self, owner: str, method: str, prefix: str) -> str:
        return self._native_unique_methods.get((owner, method), f"{prefix}_{method}")

    def _temporary(self, prefix: str, c_type: str, init=None) -> IRVarDecl:
        declaration = IRVarDecl(c_type=CType(text=c_type), name=self._session.fresh_temp(prefix), init=init)
        self._session.record_declaration(declaration)
        return declaration

    def plan(self, node: CallExpr) -> CallPlan:
        analyzed_result_type = self._types.resolve_active_type(self._session.type_of(node))
        dispatch = CallDispatch.DIRECT
        receiver = None
        receiver_type = None
        member_name = ""
        rich_enum_constructor = None
        variant = self.rich_enum_variant_target(node)
        if variant is not None:
            enum_name, declaration = variant
            callee = f"{enum_name}_{declaration.name}"
            rich_enum_constructor = RichEnumConstructorPlan(
                enum_name=enum_name,
                variant_name=declaration.name,
            )
        elif isinstance(node.callee, Identifier) and id(node) in self._analyzed.gpu_value_call_ids:
            # A built-in value constructor or built-in function (gpu-native.md 2.3, 2.4).
            dispatch = CallDispatch.GPU_VALUE
            callee = None
            declaration = None
        elif isinstance(node.callee, Identifier) and not self._session.local_is_declared(node.callee.name):
            class_info = self._analyzed.class_table.get(node.callee.name)
            constructor_instance = self._types.canonical_type(analyzed_result_type)
            if (
                class_info is None
                and node.callee.name in self._analyzed.typedef_table
                and constructor_instance is not None
            ):
                class_info = self._analyzed.class_table.get(constructor_instance.base)
            if class_info is not None:
                if (
                    constructor_instance is None
                    or constructor_instance.base != class_info.name
                    or len(constructor_instance.generic_args) != len(class_info.generic_params)
                ):
                    raise CodegenError(f"generic constructor '{node.callee.name}()' has no concrete analyzed call type")
                analyzed_result_type = constructor_instance
                callee = self.constructor_symbol(constructor_instance)
                declaration = class_info.constructor
            else:
                callee = node.callee
                declaration = self._analyzed.function_table.get(node.callee.name)
                if declaration is None and self._callable_signature(node.callee) is not None:
                    dispatch = CallDispatch.CALLABLE
                elif declaration is None and node.callee.name == "Mutex":
                    dispatch = CallDispatch.MUTEX_CONSTRUCTOR
                    callee = None
                elif declaration is None and node.callee.name == "Atomic":
                    dispatch = CallDispatch.ATOMIC_CONSTRUCTOR
                    callee = None
                    receiver_type = analyzed_result_type
                elif declaration is None and node.callee.name == "Span":
                    dispatch = CallDispatch.SPAN_CONSTRUCTOR
                    callee = None
                    receiver_type = analyzed_result_type
                elif declaration is None and node.callee.name == "len" and node.args:
                    dispatch = CallDispatch.BUILTIN_LEN
                    callee = None
                    receiver_type = self._types.canonical_type(self._session.type_of(node.args[0]))
                elif declaration is None and node.callee.name == "print":
                    dispatch = CallDispatch.BUILTIN_PRINT
                    callee = None
        elif isinstance(node.callee, SuperExpr):
            current_class = self._session.current_class
            parent_name = current_class.parent if current_class is not None else None
            parent_info = self._analyzed.class_table.get(parent_name) if parent_name else None
            if parent_info is None:
                raise CodegenError("super(...) constructor call has no resolved parent class")
            parent_type = self._types.resolve_active_type(self._session.type_of(node.callee))
            if parent_type is not None and parent_info.generic_params and parent_type.generic_args:
                parent_symbol = self._type_identity.specialization_symbol(parent_info.name, parent_type.generic_args)
            else:
                parent_symbol = parent_info.name
            callee = f"{parent_symbol}_init"
            declaration = parent_info.constructor
            receiver = node.callee
            receiver_type = parent_type
            dispatch = CallDispatch.DIRECT
        elif isinstance(node.callee, FieldAccessExpr):
            receiver_type = self._resolved_receiver_type(node.callee.obj)
            member_name = node.callee.field
            dispatch = self._builtin_method_dispatch(receiver_type, member_name)
            if dispatch is not None:
                callee = None
                declaration = None
                receiver = node.callee.obj
            else:
                method = self._method_target(node, receiver_type)
                if method is not None:
                    callee, declaration, receiver = method
                    dispatch = CallDispatch.DIRECT
                else:
                    callee = node.callee
                    declaration = None
                    dispatch = CallDispatch.CALLABLE
        else:
            callee = node.callee
            callee_name = getattr(callee, "name", None)
            declaration = self._analyzed.function_table.get(callee_name) if callee_name is not None else None
            dispatch = CallDispatch.IMMEDIATE_LAMBDA if isinstance(callee, LambdaExpr) else CallDispatch.CALLABLE
        result_type = self._resolved_result_type(
            node,
            declaration,
            dispatch,
            analyzed_result_type,
            receiver_type,
        )
        variadic = self._hosted_call_is_variadic(node)
        parameters = self._resolved_parameters(
            node,
            declaration,
            dispatch,
            result_type=result_type,
            receiver_type=receiver_type,
        )
        gpu_program = self._analyzed.gpu_program
        gpu_call = gpu_program.typed_calls.get(self._session.source_node_id(node)) if gpu_program is not None else None
        if gpu_call is not None:
            # The binding arguments are evaluated as arguments of the types
            # they bind, then packed (gpu-native.md 4.3).
            parameters = (
                *parameters[: len(declaration.params) - 1],
                *(
                    self._synthetic_parameter(binding.targets[0][1].name, binding.parameter_type)
                    for binding in gpu_call.bindings
                ),
            )
        bindings = tuple(
            self.bind_arg_nodes_to_params(
                list(parameters),
                list(node.args),
                self.arg_names_for(node, len(node.args)),
                variadic=variadic,
            )
        )
        return CallPlan(
            source=node,
            dispatch=dispatch,
            callee=callee,
            receiver=receiver,
            parameters=parameters,
            bindings=bindings,
            declaration=declaration,
            result_type=result_type,
            variadic=variadic,
            receiver_type=receiver_type,
            member_name=member_name,
            rich_enum_constructor=rich_enum_constructor,
            gpu_call=gpu_call,
        )

    def _resolved_result_type(
        self,
        node: CallExpr,
        declaration,
        dispatch: CallDispatch,
        analyzed_result_type: TypeExpr | None,
        receiver_type: TypeExpr | None,
    ) -> TypeExpr | None:
        """Resolve a call result from the selected target when analysis is contextual.

        Generic bodies can share one source call across specializations, so the
        analyzer intentionally has no single memoized type for some calls.  The
        call target and active specialization still provide one exact result
        type for this lowering invocation.
        """
        type_expr = analyzed_result_type
        if type_expr is None and declaration is not None:
            declared = getattr(declaration, "return_type", None)
            if declared is not None:
                substitutions = self._call_substitutions(node, analyzed_result_type, receiver_type)
                type_expr = self._types.substitute_concrete_type(declared, substitutions)
            else:
                type_expr = TypeExpr(base="void")
        if type_expr is None and dispatch is CallDispatch.BUILTIN_PRINT:
            type_expr = TypeExpr(base="void")
        if type_expr is None and dispatch is CallDispatch.CALLABLE:
            signature = self._callable_signature(node.callee)
            if signature:
                type_expr = signature[0]
        return self._types.resolve_active_type(self._default_arguments.resolve_type(type_expr))

    def reject_owned_rich_enum_arguments(
        self,
        plan: CallPlan,
        provenance: CallableProvenance,
        flow_entries: Mapping[int, CallableFlowSnapshot] | None = None,
    ) -> None:
        """Reject +1 values that a shallow variant payload cannot retain."""
        constructor = plan.rich_enum_constructor
        if constructor is None:
            return
        for binding in plan.bindings:
            if binding.is_default or binding.parameter_index is None:
                continue
            parameter = plan.parameters[binding.parameter_index]
            entry = flow_entries.get(id(binding.source)) if flow_entries is not None else None
            if entry is None:
                preparation = self.plan_value(binding.source, parameter.type, provenance)
            else:
                with provenance.at_flow(entry):
                    preparation = self.plan_value(binding.source, parameter.type, provenance)
            if not (
                preparation.source_owned or preparation.string_conversion or preparation.hosted_mode in {ADOPT, COPY}
            ):
                continue
            payload = f"{constructor.enum_name}.{constructor.variant_name}"
            raise CodegenError(
                "caller-owned temporary cannot be embedded in rich-enum "
                f"payload '{payload}'; aggregate class elements are shallow "
                "borrowed references, so bind the owner to a local first"
            )

    def _resolved_parameters(
        self,
        node,
        declaration,
        dispatch: CallDispatch,
        *,
        result_type: TypeExpr | None,
        receiver_type: TypeExpr | None,
    ) -> tuple[ResolvedCallParameter, ...]:
        """Resolve the exact parameter contract without traversing expressions."""
        builtin = self._builtin_parameters(node, dispatch, result_type, receiver_type)
        if builtin is not None:
            return builtin
        hosted = self._hosted_parameters(node)
        if hosted is not None:
            return hosted
        if isinstance(node.callee, LambdaExpr):
            return self._resolved_declared_parameters(node.callee.params, {})
        if declaration is not None:
            substitutions = self._call_substitutions(node, result_type, receiver_type)
            return self._resolved_declared_parameters(declaration.params, substitutions, declaration)
        signature = self._callable_signature(node.callee)
        if signature is None:
            return ()
        return tuple(
            ResolvedCallParameter(
                name=str(index + 1),
                type=self._types.resolve_active_type(parameter_type) or parameter_type,
                default=None,
                keep=False,
                transferred=False,
                default_type_map=MappingProxyType({}),
            )
            for index, parameter_type in enumerate(signature[1:])
        )

    def _builtin_parameters(
        self,
        node,
        dispatch: CallDispatch,
        result_type: TypeExpr | None,
        receiver_type: TypeExpr | None,
    ) -> tuple[ResolvedCallParameter, ...] | None:
        if dispatch is CallDispatch.MUTEX_CONSTRUCTOR:
            if result_type is None or result_type.base != "Mutex" or len(result_type.generic_args) != 1:
                raise CodegenError("Mutex constructor has no concrete analyzed payload type")
            return (self._synthetic_parameter("value", result_type.generic_args[0]),)
        if dispatch is CallDispatch.ATOMIC_CONSTRUCTOR:
            if result_type is None or result_type.base != "Atomic" or len(result_type.generic_args) != 1:
                raise CodegenError("Atomic constructor has no concrete analyzed payload type")
            return (self._synthetic_parameter("value", result_type.generic_args[0]),)
        if dispatch is CallDispatch.SPAN_CONSTRUCTOR:
            if result_type is None or result_type.base != "Span" or len(result_type.generic_args) != 1:
                raise CodegenError("Span constructor has no concrete analyzed element type")
            parameters = [self._synthetic_parameter("data", TypeSystem.add_outer_pointer(result_type.generic_args[0]))]
            if len(node.args) == 2:
                parameters.append(self._synthetic_parameter("length", TypeExpr(base="size_t")))
            return tuple(parameters)
        if dispatch is CallDispatch.SPAN_METHOD:
            if receiver_type is None or receiver_type.base != "Span" or len(receiver_type.generic_args) != 1:
                raise CodegenError("Span method has no concrete analyzed receiver type")
            element = receiver_type.generic_args[0]
            signatures = {
                "length": (),
                "isEmpty": (),
                "isValid": (),
                "tryGet": (
                    self._synthetic_parameter("index", TypeExpr(base="size_t")),
                    self._synthetic_parameter("output", TypeSystem.add_outer_pointer(element)),
                ),
                "trySet": (
                    self._synthetic_parameter("index", TypeExpr(base="size_t")),
                    self._synthetic_parameter("value", element),
                ),
            }
            return signatures.get(getattr(node.callee, "field", ""), ())
        if dispatch is CallDispatch.BUILTIN_PRINT:
            return tuple(
                self._synthetic_parameter(
                    str(index),
                    TypeExpr(base="string")
                    if self._types.has_to_string(self._session.type_of(argument))
                    else self._session.type_of(argument) or TypeExpr(base="int"),
                )
                for index, argument in enumerate(node.args)
            )
        if dispatch is CallDispatch.BUILTIN_LEN:
            return tuple(self._synthetic_parameter("value", self._session.type_of(node.args[0])) for _ in node.args[:1])
        if dispatch in {
            CallDispatch.STRING_HELPER,
            CallDispatch.STRING_SPECIAL,
            CallDispatch.STRING_CONVERSION,
        }:
            spec = STRING_METHODS.get(getattr(node.callee, "field", ""))
            argument_types = spec.argument_types if spec is not None else ()
            return tuple(
                self._synthetic_parameter(str(index), TypeExpr(base=argument_type))
                for index, argument_type in enumerate(argument_types)
            )
        if dispatch is CallDispatch.BUILTIN_TO_STRING:
            return ()
        if dispatch is CallDispatch.GPU_VALUE:
            parameter_types = self._types.gpu_values.parameter_types(
                [self._session.type_of(argument) for argument in node.args]
            )
            return tuple(
                self._synthetic_parameter(str(index), parameter_type)
                for index, parameter_type in enumerate(parameter_types)
            )
        return None

    def _hosted_parameters(self, node) -> tuple[ResolvedCallParameter, ...] | None:
        callee = getattr(node, "callee", None)
        if not isinstance(callee, Identifier) or id(node) not in self._analyzed.hosted_call_ids:
            return None
        spec = HOSTED_ABI.function(callee.name)
        if spec is None or spec.parameters is None:
            return None
        return tuple(
            self._synthetic_parameter(str(index), parameter.as_type_expr())
            for index, parameter in enumerate(spec.parameters)
        )

    def _hosted_call_is_variadic(self, node) -> bool:
        """Return the analyzed hosted signature's variable-tail contract."""
        callee = getattr(node, "callee", None)
        if not isinstance(callee, Identifier) or id(node) not in self._analyzed.hosted_call_ids:
            return False
        spec = HOSTED_ABI.function(callee.name)
        return bool(spec is not None and spec.variadic)

    def _resolved_declared_parameters(
        self,
        parameters,
        substitutions: Mapping[str, TypeExpr],
        declaration=None,
    ) -> tuple[ResolvedCallParameter, ...]:
        transferred = (
            OwnershipAnalyzer.owned_transfer_param_indices(declaration) if declaration is not None else frozenset()
        )
        resolved = []
        for index, parameter in enumerate(parameters):
            type_expr = self._types.substitute_concrete_type(parameter.type, dict(substitutions))
            type_expr = self._types.resolve_active_type(type_expr)
            if type_expr is None:
                raise CodegenError(f"cannot resolve call parameter type for '{parameter.name}'")
            resolved.append(
                ResolvedCallParameter(
                    name=parameter.name,
                    type=type_expr,
                    default=parameter.default,
                    keep=parameter.keep,
                    transferred=index in transferred,
                    default_type_map=MappingProxyType(dict(substitutions)),
                )
            )
        return tuple(resolved)

    def _synthetic_parameter(self, name: str, type_expr: TypeExpr | None) -> ResolvedCallParameter:
        resolved = self._types.resolve_active_type(type_expr)
        if resolved is None:
            raise CodegenError(f"cannot resolve call parameter type for '{name}'")
        return ResolvedCallParameter(
            name=name,
            type=resolved,
            default=None,
            keep=False,
            transferred=False,
            default_type_map=MappingProxyType({}),
        )

    def _call_substitutions(
        self,
        node,
        result_type: TypeExpr | None,
        receiver_type: TypeExpr | None,
    ) -> dict[str, TypeExpr]:
        substitutions: dict[str, TypeExpr] = {}
        callee = getattr(node, "callee", None)
        if isinstance(node, NewExpr):
            class_info = self._analyzed.class_table.get(node.type.base)
            if class_info is not None and result_type is not None:
                substitutions.update(zip(class_info.generic_params, result_type.generic_args))
            return substitutions
        if isinstance(callee, Identifier):
            class_info = self._analyzed.class_table.get(callee.name)
            if class_info is not None and result_type is not None:
                substitutions.update(zip(class_info.generic_params, result_type.generic_args))
            return substitutions
        if isinstance(callee, SuperExpr):
            parent_type = self._types.resolve_active_type(self._session.type_of(callee))
            if parent_type is not None:
                parent_info = self._analyzed.class_table.get(parent_type.base)
                if parent_info is not None and parent_info.generic_params and parent_type.generic_args:
                    substitutions.update(zip(parent_info.generic_params, parent_type.generic_args))
            return substitutions
        if isinstance(callee, FieldAccessExpr) and isinstance(callee.obj, GenericTypeRef):
            owner_type = self._types.resolve_active_type(callee.obj.type)
            class_info = self._analyzed.class_table.get(owner_type.base) if owner_type is not None else None
            if class_info is not None:
                if class_info.generic_params and owner_type.generic_args:
                    substitutions.update(zip(class_info.generic_params, owner_type.generic_args))
                method = class_info.methods.get(callee.field)
                if method is not None and method.generic_params:
                    substitutions.update(
                        zip(
                            method.generic_params,
                            self._analyzed.generic_method_call_args.get(self._session.source_node_id(node), ()),
                        )
                    )
            return substitutions
        if (
            isinstance(callee, FieldAccessExpr)
            and isinstance(callee.obj, Identifier)
            and not self._session.local_is_declared(callee.obj.name)
            and callee.obj.name in self._analyzed.class_table
        ):
            # ClassName.method(...): only a generic static method has arguments to bind.
            method = self._analyzed.class_table[callee.obj.name].methods.get(callee.field)
            if method is not None and method.generic_params:
                substitutions.update(
                    zip(
                        method.generic_params,
                        self._analyzed.generic_method_call_args.get(self._session.source_node_id(node), ()),
                    )
                )
                return substitutions
        if not isinstance(callee, FieldAccessExpr) or receiver_type is None:
            return substitutions
        class_info = self._analyzed.class_table.get(receiver_type.base)
        if class_info is None:
            return substitutions
        definition_owner = class_info.method_owners.get(callee.field, class_info.name)
        definition_cls = self._analyzed.class_table.get(definition_owner) or class_info
        method = definition_cls.methods.get(callee.field) or class_info.methods.get(callee.field)
        class_args = tuple(receiver_type.generic_args) if class_info.generic_params else ()
        substitutions.update(
            self._type_identity.ancestor_substitution(
                class_info.name, class_args, definition_owner, self._analyzed.class_table
            )
        )
        method_args = self._analyzed.generic_method_call_args.get(self._session.source_node_id(node), ())
        if method is not None:
            substitutions.update(zip(method.generic_params, method_args))
        return substitutions

    def _callable_signature(self, callee) -> tuple[TypeExpr, ...] | None:
        callee_type = self._session.type_of(callee)
        if callee_type is None and isinstance(callee, Identifier):
            callee_type = self._analyzed.global_var_types.get(callee.name)
        signature = self._types.callable_signature(callee_type)
        return tuple(signature) if signature is not None else None

    def _builtin_method_dispatch(
        self,
        receiver_type: TypeExpr | None,
        member_name: str,
    ) -> CallDispatch | None:
        """Classify calls owned by the language rather than a source declaration."""
        if (
            receiver_type is not None
            and receiver_type.base == "Span"
            and member_name
            in {
                "length",
                "isEmpty",
                "isValid",
                "tryGet",
                "trySet",
            }
        ):
            return CallDispatch.SPAN_METHOD
        if self._type_identity.is_scalar_string(receiver_type):
            if member_name in _STRING_METHODS:
                return CallDispatch.STRING_HELPER
            if member_name in {"equals", "byteLen", "len", "length"}:
                return CallDispatch.STRING_SPECIAL
            if member_name in _STRING_CONVERSION_METHODS:
                return CallDispatch.STRING_CONVERSION
            return None
        if member_name != "toString" or receiver_type is None:
            return None
        if receiver_type.pointer_depth or receiver_type.is_array or receiver_type.generic_args:
            return None
        if (
            receiver_type.base == "bool"
            or receiver_type.base in TypeSystem.NUMERIC_TYPES
            or receiver_type.base in self._analyzed.enum_table
            or receiver_type.base in self._analyzed.rich_enum_table
        ):
            return CallDispatch.BUILTIN_TO_STRING
        return None

    def _method_target(
        self,
        node: CallExpr,
        receiver_type: TypeExpr | None = None,
    ):
        """Resolve a declared class method to its concrete free-function symbol."""
        callee = node.callee
        receiver = callee.obj
        if isinstance(receiver, GenericTypeRef):
            owner_type = self._types.resolve_active_type(receiver.type)
            class_info = self._analyzed.class_table.get(owner_type.base) if owner_type is not None else None
            if (
                class_info is not None
                and callee.field not in class_info.static_fields
                and callee.field not in class_info.static_properties
            ):
                method = class_info.methods.get(callee.field)
                if method is None:
                    return None
                class_args = tuple(owner_type.generic_args) if class_info.generic_params else ()
                prefix = (
                    self._type_identity.specialization_symbol(owner_type.base, class_args)
                    if class_args
                    else owner_type.base
                )
                method_args = (
                    self._analyzed.generic_method_call_args.get(self._session.source_node_id(node))
                    if method.generic_params
                    else None
                )
                if method_args is not None:
                    symbol = self._type_identity.method_instance_symbol(
                        owner_type.base,
                        class_args,
                        method.name,
                        tuple(self._types.resolve_active_type(argument) or argument for argument in method_args),
                    )
                    return (symbol, method, None)
                return (self._method_symbol(owner_type.base, callee.field, prefix), method, None)
            return None
        if isinstance(receiver, Identifier) and not self._session.local_is_declared(receiver.name):
            class_info = self._analyzed.class_table.get(receiver.name)
            if (
                class_info is not None
                and callee.field not in class_info.static_fields
                and callee.field not in class_info.static_properties
            ):
                method = class_info.methods.get(callee.field)
                if method is None:
                    return None
                method_args = (
                    self._analyzed.generic_method_call_args.get(self._session.source_node_id(node))
                    if method.generic_params
                    else None
                )
                if method_args is not None:
                    symbol = self._type_identity.method_instance_symbol(
                        receiver.name,
                        (),
                        method.name,
                        tuple(self._types.resolve_active_type(argument) or argument for argument in method_args),
                    )
                    return (symbol, method, None)
                return (self._method_symbol(receiver.name, callee.field, receiver.name), method, None)
        if self._types.callable_signature(self._session.type_of(callee)) is not None:
            return None
        if receiver_type is None:
            receiver_type = self._resolved_receiver_type(receiver)
        class_info = self._analyzed.class_table.get(receiver_type.base) if receiver_type is not None else None
        interface = self._analyzed.interface_table.get(receiver_type.base) if receiver_type is not None else None
        if interface is not None and callee.field in interface.methods:
            signature = interface.methods[callee.field]
            method = MethodDecl(
                access="public",
                name=signature.name,
                return_type=signature.return_type,
                params=signature.params,
                keep_return=signature.keep_return,
            )
            return (f"{receiver_type.base}_{signature.name}", method, receiver)
        method = class_info.methods.get(callee.field) if class_info is not None else None
        if method is None:
            return None
        definition_owner = class_info.method_owners.get(callee.field, class_info.name)
        definition_cls = self._analyzed.class_table.get(definition_owner) or class_info
        def_method = definition_cls.methods.get(callee.field) or method
        prefix = receiver_type.base
        if receiver_type.generic_args and class_info.generic_params:
            prefix = self._type_identity.specialization_symbol(receiver_type.base, receiver_type.generic_args)
        if def_method.generic_params:
            method_args = self._analyzed.generic_method_call_args.get(self._session.source_node_id(node))
            if method_args is not None:
                method_args = tuple(self._types.resolve_active_type(argument) or argument for argument in method_args)
                prefix = self._type_identity.method_instance_symbol(
                    receiver_type.base,
                    tuple(receiver_type.generic_args if class_info.generic_params else ()),
                    def_method.name,
                    method_args,
                )
                return (prefix, def_method, receiver if def_method.access != "class" else None)
        return (
            self._method_symbol(receiver_type.base, def_method.name, prefix),
            def_method,
            receiver if def_method.access != "class" else None,
        )

    def _resolved_receiver_type(self, receiver) -> TypeExpr | None:
        """Recover the concrete type of a call-valued receiver in a generic body."""
        receiver_type = self._types.resolve_active_type(self._types.canonical_type(self._session.type_of(receiver)))
        if receiver_type is None and isinstance(receiver, CallExpr):
            receiver_type = self._types.resolve_active_type(self._types.canonical_type(self.plan(receiver).result_type))
        return receiver_type

    def plan_new(self, node: NewExpr, instance_type: TypeExpr) -> CallPlan:
        """Plan a constructor call without lowering any source operand."""
        dispatch = CallDispatch.MUTEX_CONSTRUCTOR if instance_type.base == "Mutex" else CallDispatch.DIRECT
        if dispatch is CallDispatch.MUTEX_CONSTRUCTOR:
            declaration = None
            parameters = self._resolved_parameters(
                node,
                declaration,
                dispatch,
                result_type=instance_type,
                receiver_type=None,
            )
            callee = None
        else:
            class_info = self._analyzed.class_table.get(instance_type.base)
            declaration = class_info.constructor if class_info is not None else None
            parameters = (
                self._resolved_declared_parameters(
                    declaration.params,
                    self._call_substitutions(node, instance_type, None),
                    declaration,
                )
                if declaration is not None
                else ()
            )
            callee = self.constructor_symbol(instance_type)
        return CallPlan(
            source=node,
            dispatch=dispatch,
            callee=callee,
            receiver=None,
            parameters=parameters,
            bindings=tuple(
                self.bind_arg_nodes_to_params(
                    list(parameters),
                    list(node.args),
                    self.arg_names_for(node, len(node.args)),
                )
            ),
            declaration=declaration,
            result_type=instance_type,
        )

    def constructor_symbol(self, instance_type: TypeExpr) -> str:
        """Return the concrete constructor symbol for a resolved source type."""
        type_name = instance_type.base
        if instance_type.generic_args:
            type_name = self._type_identity.specialization_symbol(instance_type.base, instance_type.generic_args)
        return f"{type_name}_new"

    def materialize(
        self,
        plan: CallPlan,
        lowered_callee: str | IRExpr | None,
        lowered_receiver: IRExpr | None,
        lowered_arguments: Sequence[IRExpr],
    ) -> IRExpr:
        source_callee = getattr(plan.source, "callee", None)
        if isinstance(source_callee, Identifier) and plan.declaration is None:
            intrinsic = self._types.lower_generic_intrinsic(
                source_callee.name,
                list(lowered_arguments),
                [self._session.type_of(binding.source) for binding in plan.bindings if not binding.is_default],
            )
            if intrinsic is not None:
                return intrinsic
        arguments = list(lowered_arguments)
        operands = [*(() if lowered_receiver is None else (lowered_receiver,)), *arguments]
        if plan.dispatch is CallDispatch.STRING_HELPER:
            return self._materialize_string_helper(plan.member_name, operands)
        if plan.dispatch is CallDispatch.STRING_SPECIAL:
            return self._materialize_string_special(plan.member_name, operands)
        if plan.dispatch is CallDispatch.STRING_CONVERSION:
            return self._materialize_string_conversion(plan.member_name, operands)
        if plan.dispatch is CallDispatch.BUILTIN_TO_STRING:
            return self._materialize_builtin_to_string(plan.receiver_type, operands)
        if plan.dispatch is CallDispatch.BUILTIN_LEN:
            return self._materialize_builtin_len(plan.receiver_type, operands)
        if plan.dispatch is CallDispatch.BUILTIN_PRINT:
            return self._materialize_builtin_print(plan, arguments)
        if plan.dispatch is CallDispatch.MUTEX_CONSTRUCTOR:
            if len(arguments) != 1 or len(plan.parameters) != 1:
                raise CodegenError("Mutex construction requires one typed value")
            return self._mutex_constructor.create_mutex_value(
                arguments[0],
                plan.parameters[0].type,
            )
        if plan.dispatch is CallDispatch.ATOMIC_CONSTRUCTOR:
            if len(arguments) != 1:
                raise CodegenError("Atomic construction requires one typed value")
            return arguments[0]
        if plan.dispatch is CallDispatch.SPAN_CONSTRUCTOR:
            return self._materialize_span_constructor(plan, arguments)
        if plan.dispatch is CallDispatch.GPU_VALUE:
            return self._types.gpu_values.call(
                plan.source.callee.name, arguments, [parameter.type for parameter in plan.parameters]
            )
        if plan.dispatch is CallDispatch.SPAN_METHOD:
            if lowered_receiver is None:
                raise CodegenError("Span method requires a receiver")
            return self._materialize_span_method(plan, lowered_receiver, arguments)
        if lowered_callee is None:
            raise ValueError("direct or callable dispatch requires a lowered callee")
        if plan.gpu_call is not None:
            operands = self._gpu_packed_operands(plan.gpu_call, operands)
        call = IRCall(callee=lowered_callee, args=operands)
        if plan.dispatch is CallDispatch.CALLABLE and self._types.is_realtime_function_type(
            self._session.type_of(source_callee)
        ):
            call.realtime_provenance = "typed-realtime-function"
        return call

    def _gpu_packed_operands(self, gpu_call: GpuTypedCallPlan, operands: list[IRExpr]) -> list[IRExpr]:
        """Replace a typed GPU call's trailing binding values by its argument pack.

        A value the pack reads more than once (a sampled texture, an
        IGPUBuffer's size check, an argument both draw stages bind) is read
        from a temporary unless it is a plain local or field.
        """
        count = len(gpu_call.bindings)
        values = list(operands[len(operands) - count :])
        prefix: list[IRExpr] = []
        for index, binding in enumerate(gpu_call.bindings):
            repeated = binding.form in ("sampled", "erased") or len(binding.targets) > 1
            if repeated and not self._gpu_plain_value(values[index]):
                temporary = self._temporary("__btrc_gpu_argument", self._types.render(binding.parameter_type))
                prefix.append(IRBinOp(left=IRVar(name=temporary.name), op="=", right=values[index]))
                values[index] = IRVar(name=temporary.name)
        pack = self._gpu.pack(gpu_call, values, self.gpu_handle_call)
        if prefix:
            pack = IRCommaExpr(expressions=[*prefix, pack])
        return [*operands[: len(operands) - count], pack]

    @classmethod
    def _gpu_plain_value(cls, value: IRExpr) -> bool:
        if isinstance(value, (IRVar, IRLiteral)):
            return True
        if isinstance(value, IRFieldAccess):
            return isinstance(value.obj, IRExpr) and cls._gpu_plain_value(value.obj)
        if isinstance(value, IRCast):
            return cls._gpu_plain_value(value.expr)
        return False

    def gpu_handle_call(self, receiver_type: TypeExpr, method: str, value: IRExpr) -> IRExpr:
        """Call one driver* method (or elementSize) of a typed call's binding argument."""
        receiver = self._types.resolve_active_type(self._types.canonical_type(receiver_type))
        interface = self._analyzed.interface_table.get(receiver.base)
        if interface is not None:
            call = IRCall(callee=f"{receiver.base}_{method}", args=[value])
            declaration = interface.methods[method]
        else:
            class_info = self._analyzed.class_table[receiver.base]
            prefix = receiver.base
            if receiver.generic_args and class_info.generic_params:
                prefix = self._type_identity.specialization_symbol(receiver.base, receiver.generic_args)
            call = IRCall(callee=self._method_symbol(receiver.base, method, prefix), args=[value])
            declaration = class_info.methods[method]
        # The method can throw (`requireOpen`), so its guard places a temporary of this type.
        self._cleanup_scope.record_value_type(call, self._types.render(declaration.return_type))
        return call

    def _materialize_span_constructor(self, plan: CallPlan, arguments: list[IRExpr]) -> IRExpr:
        span_type = plan.receiver_type
        if span_type is None or span_type.base != "Span" or len(span_type.generic_args) != 1:
            raise CodegenError("Span construction has no concrete analyzed element type")
        # A fixed array's extent arrives lowered from its constant bound.
        if len(arguments) != 2:
            raise CodegenError("Span construction requires a backing pointer and an extent")
        data, length = arguments
        return IRCompoundLiteral(
            c_type=CType(text=self._types.render(span_type)),
            fields=[("data", data), ("length", length)],
        )

    def _materialize_span_method(self, plan: CallPlan, receiver: IRExpr, arguments: list[IRExpr]) -> IRExpr:
        receiver_type = plan.receiver_type
        if receiver_type is None or receiver_type.base != "Span" or len(receiver_type.generic_args) != 1:
            raise CodegenError("Span method has no concrete analyzed receiver type")
        method = plan.member_name
        span_decl = self._temporary("__btrc_span", self._types.render(receiver_type))
        span = IRVar(name=span_decl.name)
        declarations = [span_decl]
        sequence: list[IRExpr] = [IRBinOp(left=span, op="=", right=receiver)]
        data = IRFieldAccess(obj=span, field="data", arrow=False)
        length = IRFieldAccess(obj=span, field="length", arrow=False)
        if method == "length":
            result = length
        elif method == "isEmpty":
            result = IRBinOp(left=length, op="==", right=IRLiteral(text="0"))
        elif method == "isValid":
            result = IRBinOp(
                left=IRBinOp(left=data, op="!=", right=IRLiteral(text="NULL")),
                op="||",
                right=IRBinOp(left=length, op="==", right=IRLiteral(text="0")),
            )
        else:
            if method not in {"tryGet", "trySet"} or len(arguments) != 2:
                raise CodegenError(f"unsupported Span<T> method '{method}'")
            index_decl = self._temporary("__btrc_span_index", "size_t")
            declarations.append(index_decl)
            index = IRVar(name=index_decl.name)
            sequence.append(IRBinOp(left=index, op="=", right=arguments[0]))
            condition = IRBinOp(
                left=IRBinOp(left=data, op="!=", right=IRLiteral(text="NULL")),
                op="&&",
                right=IRBinOp(left=index, op="<", right=length),
            )
            target = IRIndex(obj=data, index=index)
            if method == "tryGet":
                element_type = replace(
                    receiver_type.generic_args[0],
                    is_const=False,
                    is_volatile=False,
                )
                output_decl = self._temporary(
                    "__btrc_span_output",
                    f"{self._types.render(element_type)}*",
                )
                declarations.append(output_decl)
                output = IRVar(name=output_decl.name)
                sequence.append(IRBinOp(left=output, op="=", right=arguments[1]))
                condition = IRBinOp(
                    left=condition,
                    op="&&",
                    right=IRBinOp(left=output, op="!=", right=IRLiteral(text="NULL")),
                )
                target = IRUnaryOp(op="*", operand=output)
                assigned = IRBinOp(
                    left=target,
                    op="=",
                    right=IRIndex(obj=data, index=index),
                )
            else:
                assigned = IRBinOp(left=target, op="=", right=arguments[1])
            result = IRTernary(
                condition=condition,
                true_expr=IRCommaExpr(expressions=[assigned, IRLiteral(text="true")]),
                false_expr=IRLiteral(text="false"),
            )
        sequence.append(result)
        return IRStmtExpr(stmts=declarations, result=IRCommaExpr(expressions=sequence))

    def _materialize_builtin_len(
        self,
        receiver_type: TypeExpr | None,
        operands: list[IRExpr],
    ) -> IRExpr:
        if not operands:
            raise ValueError("len dispatch requires one operand")
        receiver = operands[0]
        if self._type_identity.is_scalar_string(receiver_type):
            helper = "__btrc_string_length"
            self._session.require_helper(helper)
            return IRCall(callee=helper, args=[receiver], helper_ref=helper)
        return IRFieldAccess(obj=receiver, field="len", arrow=True)

    def _materialize_builtin_print(self, plan: CallPlan, operands: list[IRExpr]) -> IRExpr:
        if not operands:
            return IRCall(callee="printf", args=[IRLiteral(text='"\\n"')])
        formats = []
        arguments = []
        explicit_sources = [binding.source for binding in plan.bindings if not binding.is_default]
        for source, value in zip(explicit_sources, operands):
            source_type = self._types.canonical_type(self._session.type_of(source))
            if self._types.has_to_string(source_type):
                source_type = TypeExpr(base="string")
            adapted = self.adapt_printf_arg(
                value,
                source_type,
                self._types.format_spec(source_type),
            )
            formats.append(adapted.format_spec)
            arguments.append(adapted.value)
        return IRCall(
            callee="printf",
            args=[IRLiteral(text=f'"{" ".join(formats)}\\n"'), *arguments],
        )

    def _materialize_string_helper(self, method: str, operands: list[IRExpr]) -> IRExpr:
        helper = _STRING_METHODS[method]
        self._session.require_helper(helper)
        call = IRCall(callee=helper, args=operands, helper_ref=helper)
        if method not in _STRING_TRACK_METHODS:
            return call
        self._session.require_helper("__btrc_string_adopt")
        return IRCall(callee="__btrc_string_adopt", args=[call], helper_ref="__btrc_string_adopt")

    @staticmethod
    def _materialize_string_special(method: str, operands: list[IRExpr]) -> IRExpr:
        receiver, *arguments = operands
        if method == "equals":
            compared = IRCall(callee="strcmp", args=[receiver, *arguments])
            return IRBinOp(left=compared, op="==", right=IRLiteral(text="0"))
        if method in {"byteLen", "len", "length"}:
            return IRCast(
                target_type=CType(text="int"),
                expr=IRCall(callee="strlen", args=[receiver]),
            )
        raise ValueError(f"unsupported string special method: {method}")

    def _materialize_string_conversion(self, method: str, operands: list[IRExpr]) -> IRExpr:
        receiver = operands[0]
        c_function, cast_to = _STRING_CONVERSION_METHODS[method]
        arguments = [receiver]
        if c_function in {"strtof", "strtod"}:
            arguments.append(IRLiteral(text="NULL"))
        helper_ref = ""
        if c_function.startswith("__btrc_"):
            helper_ref = c_function
            self._session.require_helper(c_function)
        call = IRCall(callee=c_function, args=arguments, helper_ref=helper_ref)
        if cast_to:
            return IRCast(target_type=CType(text=cast_to), expr=call)
        return call

    def _enum_to_string(self, base: str, value: IRExpr) -> IRCall:
        call = IRCall(callee=f"{base}_toString", args=[value])
        self._cleanup_scope.record_value_type(call, "const char*")
        return call

    def _materialize_builtin_to_string(
        self,
        receiver_type: TypeExpr | None,
        operands: list[IRExpr],
    ) -> IRExpr:
        if receiver_type is None or not operands:
            raise ValueError("built-in toString dispatch requires a typed receiver")
        receiver = operands[0]
        base = receiver_type.base
        if base == "bool":
            return IRTernary(
                condition=receiver,
                true_expr=IRLiteral(text='"true"'),
                false_expr=IRLiteral(text='"false"'),
            )
        if base in self._analyzed.enum_table or base in self._analyzed.rich_enum_table:
            return IRCast(
                target_type=CType(text="char*"),
                expr=self._enum_to_string(base, receiver),
            )
        helper = self._to_string_helper(base)
        self._session.require_helper(helper)
        self._session.require_helper("__btrc_string_adopt")
        converted = IRCall(callee=helper, args=[receiver], helper_ref=helper)
        return IRCall(callee="__btrc_string_adopt", args=[converted], helper_ref="__btrc_string_adopt")

    @staticmethod
    def _to_string_helper(base: str) -> str:
        if base in {"unsigned long long", "unsigned long long int", "size_t"}:
            return "__btrc_ulongLongToString"
        if base in {"long long", "long long int", "signed long long", "signed long long int"}:
            return "__btrc_longLongToString"
        if base in {"unsigned long", "unsigned long int"}:
            return "__btrc_ulongToString"
        if base in {"long", "long int", "signed long", "signed long int"}:
            return "__btrc_longToString"
        if base in {
            "uint",
            "byte",
            "unsigned",
            "unsigned int",
            "unsigned short",
            "unsigned short int",
            "unsigned char",
        }:
            return "__btrc_uintToString"
        return {
            "float": "__btrc_floatToString",
            "double": "__btrc_doubleToString",
            "long double": "__btrc_longDoubleToString",
            "char": "__btrc_charToString",
        }.get(base, "__btrc_intToString")

    @staticmethod
    def arg_names_for(node, count: int) -> list[str]:
        names = list(getattr(node, "arg_names", []) or [])
        while len(names) < count:
            names.append("")
        return names

    @staticmethod
    def bind_arg_nodes_to_params(
        params: list,
        ast_args: list,
        arg_names: list[str],
        *,
        variadic: bool = False,
    ) -> list[CallArgumentBinding]:
        """Bind explicit arguments, then omitted defaults, without lowering.

        Explicit nodes stay in source evaluation order. Omitted defaults follow in
        parameter order. The boolean marks synthesized default arguments.
        """
        if not params:
            return [CallArgumentBinding(None, argument, False) for argument in ast_args]
        names = list(arg_names or [])
        names.extend([""] * (len(ast_args) - len(names)))
        param_indices = {param.name: index for index, param in enumerate(params)}
        positional_index = 0
        bound: set[int] = set()
        result: list[CallArgumentBinding] = []
        for index, argument in enumerate(ast_args):
            name = names[index]
            if name:
                param_index = param_indices.get(name)
            else:
                param_index = positional_index
                positional_index += 1
                if variadic and param_index >= len(params):
                    param_index = None
            if param_index is not None and param_index < len(params):
                bound.add(param_index)
            result.append(CallArgumentBinding(param_index, argument, False))
        for index, param in enumerate(params):
            if index not in bound and param.default is not None:
                result.append(CallArgumentBinding(index, param.default, True))
        return result

    @staticmethod
    def reject_opaque_result_cleanup(call):
        raise CodegenError(
            f"opaque C call result at {call.line}:{call.col} cannot cross an ownership cleanup boundary; provide a typed declaration or exact hosted ABI contract"
        )

    @staticmethod
    def bound_nodes_by_parameter(params, bindings):
        """Return the explicit or default AST node supplying each parameter."""
        result = [None] * len(params)
        for param_index, node, _is_default in bindings:
            if param_index is not None and 0 <= param_index < len(result):
                result[param_index] = node
        return result

    def materialize_default_call(
        self,
        call,
        params,
        param_index,
        bound_nodes,
        overrides,
        provenance: CallableProvenance,
        *,
        receiver_node=None,
        receiver_value=None,
    ) -> IRCall:
        """Build a default helper call from explicit stabilized operands."""
        target, symbol = self.ensure_default_helper(
            call,
            params,
            param_index,
            provenance,
        )
        args = []
        if target.self_type is not None:
            value = receiver_value
            if value is None and receiver_node is not None:
                value = overrides.get(id(receiver_node))
            if value is None:
                CallLowerer._missing_dependency("method receiver")
            args.append(IRCast(target_type=CType(text=self._types.render(target.self_type)), expr=value))
        for prior_index in range(param_index):
            prior = bound_nodes[prior_index]
            value = overrides.get(id(prior)) if prior is not None else None
            if value is None:
                CallLowerer._missing_dependency(params[prior_index].name)
            prior_param = params[prior_index]
            source_type = (
                prior_param.type
                if prior is prior_param.default
                else self._default_arguments.resolve_type(self._session.type_of(prior))
            )
            args.append(self._types.upcast_class_pointer(prior_param.type, source_type, value))
        return IRCall(callee=symbol, args=args)

    @staticmethod
    def _missing_dependency(name):
        raise CodegenError(f"default argument dependency '{name}' was not evaluated before use")

    def ensure_default_helper(
        self, call, params, param_index: int, provenance: CallableProvenance
    ) -> tuple[DefaultTarget, str]:
        """Emit one typed evaluator and return its target metadata and symbol."""
        target = self._resolve_target(call, params, param_index, provenance)
        symbol = f"__btrc_default_{target.c_name}_{param_index + 1}"
        if symbol in self._default_argument_helpers:
            return (target, symbol)
        self._default_argument_helpers.add(symbol)
        param = params[param_index]
        helper_params = self._helper_params(
            target,
            params,
            param_index,
            provenance,
        )
        self._session.module.function_decls.append(
            IRFunctionDecl(
                name=symbol,
                return_type=CType(text=self._types.render(param.type)),
                params=list(helper_params),
                is_static=True,
            )
        )
        self._session.deferred_specializations.append(
            GenericDefaultHelperPlan(
                target=target,
                symbol=symbol,
                parameters=tuple(params),
                parameter_index=param_index,
                helper_parameters=tuple(helper_params),
            )
        )
        return (target, symbol)

    def _resolve_target(self, call, params, param_index: int, provenance: CallableProvenance) -> DefaultTarget:
        substitutions = dict(getattr(params[param_index], "default_type_map", None) or {})
        if isinstance(call, NewExpr):
            return self._constructor_target(call.type.base, substitutions)
        callee = call.callee if isinstance(call, CallExpr) else None
        if isinstance(callee, Identifier):
            class_info = self._analyzed.class_table.get(callee.name)
            if class_info is not None:
                return self._constructor_target(callee.name, substitutions)
            declaration = self._analyzed.function_table.get(callee.name)
            if declaration is not None:
                return DefaultTarget(
                    declaration=declaration,
                    c_name=provenance.source_function_c_name(declaration.name),
                    substitutions=substitutions,
                )
        if isinstance(callee, SuperExpr):
            parent_type = self._types.resolve_active_type(self._session.type_of(callee))
            if parent_type is not None and parent_type.base in self._analyzed.class_table:
                return self._constructor_target(parent_type.base, substitutions)
        if isinstance(callee, FieldAccessExpr):
            variant = self.rich_enum_variant_target(call)
            if variant is not None:
                enum_name, declaration = variant
                return DefaultTarget(
                    declaration=declaration, c_name=f"{enum_name}_{declaration.name}", substitutions=substitutions
                )
            receiver_type = self._types.canonical_type(self._session.type_of(callee.obj))
            interface = self._analyzed.interface_table.get(receiver_type.base) if receiver_type else None
            if interface is not None and callee.field in interface.methods:
                method = interface.methods[callee.field]
                return DefaultTarget(
                    declaration=method,
                    c_name=f"{interface.name}_{method.name}",
                    owner_name=interface.name,
                    class_prefix=interface.name,
                    self_type=TypeExpr(base=interface.name, pointer_depth=1),
                    substitutions=substitutions,
                )
            class_info = self._receiver_class(callee)
            method = class_info.methods.get(callee.field) if class_info else None
            if method is not None:
                owner_name = class_info.method_owners.get(callee.field, class_info.name)
                owner = self._analyzed.class_table[owner_name]
                if owner_name != class_info.name and owner.generic_params:
                    receiver_args = [substitutions[name] for name in class_info.generic_params if name in substitutions]
                    owner_subs = self._type_identity.ancestor_substitution(
                        class_info.name, receiver_args, owner_name, self._analyzed.class_table
                    )
                    class_args = [owner_subs[name] for name in owner.generic_params if name in owner_subs]
                    substitutions = {
                        **owner_subs,
                        **{k: v for k, v in substitutions.items() if k in method.generic_params},
                    }
                else:
                    class_args = [substitutions[name] for name in owner.generic_params if name in substitutions]
                class_prefix = (
                    self._type_identity.specialization_symbol(owner_name, class_args) if class_args else owner_name
                )
                c_name = self._method_symbol(owner_name, method.name, class_prefix)
                if method.generic_params:
                    method_args = tuple(substitutions[name] for name in method.generic_params)
                    c_name = self._type_identity.method_instance_symbol(
                        owner_name, tuple(class_args), method.name, method_args
                    )
                self_type = None
                if method.access != "class":
                    self_type = TypeExpr(base=owner_name, generic_args=class_args, pointer_depth=1)
                return DefaultTarget(
                    declaration=method,
                    c_name=c_name,
                    owner_name=owner_name,
                    class_prefix=class_prefix,
                    self_type=self_type,
                    substitutions=substitutions,
                )
        raise CodegenError("cannot resolve declaration scope for a default argument")

    def _constructor_target(self, class_name: str, substitutions: dict) -> DefaultTarget:
        owner = self._analyzed.class_table[class_name]
        class_args = [substitutions[name] for name in owner.generic_params if name in substitutions]
        prefix = self._type_identity.specialization_symbol(class_name, class_args) if class_args else class_name
        return DefaultTarget(
            declaration=owner.constructor,
            c_name=f"{prefix}_new",
            owner_name=class_name,
            class_prefix=prefix,
            substitutions=substitutions,
        )

    def _receiver_class(self, callee):
        receiver = callee.obj
        if isinstance(receiver, GenericTypeRef):
            return self._analyzed.class_table.get(receiver.type.base)
        if isinstance(receiver, Identifier) and (not self._session.local_is_declared(receiver.name)):
            direct = self._analyzed.class_table.get(receiver.name)
            if direct is not None:
                return direct
        receiver_type = self._types.canonical_type(self._session.type_of(receiver))
        return self._analyzed.class_table.get(receiver_type.base) if receiver_type else None

    def _helper_params(self, target, params, param_index, provenance: CallableProvenance):
        result = []
        if target.self_type is not None:
            result.append(IRParam(c_type=CType(text=self._types.render(target.self_type)), name="self"))
        result.extend(provenance.lower_source_param(param) for param in params[:param_index])
        return result

    def hosted_string_conversion_mode(self, expression, target_type, source_type) -> str | None:
        """Classify raw-char-pointer to managed-string conversion."""
        return self._conversion_mode(expression, target_type, source_type)

    def argument_target_type(
        self,
        parameter: ResolvedCallParameter,
        argument,
    ) -> TypeExpr:
        """Select the ownership-safe preparation target for one bound argument."""
        source_type = self._types.canonical_type(self._session.type_of(argument))
        target_type = self._types.canonical_type(parameter.type)
        if (
            not parameter.keep
            and not parameter.transferred
            and self._managed_string(target_type)
            and self._raw_c_string(source_type)
        ):
            # A borrowed string parameter reads the ABI-compatible char pointer;
            # only keep/transfer boundaries require an owned managed conversion.
            assert source_type is not None
            return source_type
        return parameter.type

    def _conversion_mode(self, expression, target_type, source_type) -> str | None:
        target = self._types.canonical_type(target_type)
        source = self._types.canonical_type(source_type)
        if not CallLowerer._managed_string(target) or not CallLowerer._raw_c_string(source):
            return None
        if not isinstance(expression, CallExpr) or not isinstance(expression.callee, Identifier):
            return REJECT
        if id(expression) not in self._analyzed.hosted_call_ids:
            return REJECT
        name = expression.callee.name
        spec = HOSTED_ABI.function(name)
        if spec is None:
            return REJECT
        alias_is_null = HOSTED_ABI.alias_argument_is_provably_null(name, expression.args)
        effect = HOSTED_ABI.return_effect(name, alias_argument_is_null=alias_is_null)
        if (
            effect == RETURN_FRESH
            and HOSTED_ABI.return_deallocator(name, alias_argument_is_null=alias_is_null) == DEALLOC_FREE
        ):
            return ADOPT
        if effect in {RETURN_ALIAS, RETURN_INDEPENDENT}:
            return COPY
        return REJECT

    @staticmethod
    def _managed_string(type_expr) -> bool:
        return bool(
            type_expr and type_expr.base == "string" and (type_expr.pointer_depth == 0) and (not type_expr.is_array)
        )

    @staticmethod
    def _raw_c_string(type_expr) -> bool:
        return bool(
            type_expr and type_expr.base == "char" and (type_expr.pointer_depth == 1) and (not type_expr.is_array)
        )

    def plan_value(self, node, target_type, provenance: CallableProvenance) -> ValuePreparationPlan:
        """Resolve target-directed conversion facts without lowering source IR."""
        source_type = self._types.canonical_type(self._session.type_of(node))
        if isinstance(node, CallExpr):
            source_type = self._types.canonical_type(self.plan(node).result_type)
        resolved_target = self._types.canonical_type(target_type)
        hosted_mode = self.hosted_string_conversion_mode(node, resolved_target, source_type)
        overridden = id(node) in self._session.owning_overrides
        source_owned = bool(
            not overridden
            and self._ownership.owns_result(
                node,
                provenance=provenance,
                result_type=source_type,
            )
        )
        lowered_owned = self._ownership.lowered_result_is_owned(
            node,
            provenance=provenance,
            result_type=source_type,
        )
        if hosted_mode == REJECT:
            raise CodegenError(
                "raw char* to managed string conversion reached IR without a proven hosted ownership effect"
            )
        return ValuePreparationPlan(
            source=node,
            source_type=source_type,
            target_type=resolved_target,
            hosted_mode=hosted_mode,
            source_owned=source_owned,
            lowered_owned=lowered_owned,
            string_conversion=self.requires_string_conversion(resolved_target, source_type),
        )

    def materialize_hosted_string_result(self, lowered: IRExpr, mode: str) -> IRExpr:
        """Turn a hosted ``char*`` result into a tracked managed string.

        An ``adopt`` effect hands over an allocation the runtime may free, so it
        only needs tracking. An ``alias`` or ``independent`` effect points into
        storage this expression does not own -- often an operand released at the
        end of the same boundary -- so it is copied before it is tracked.
        """

        value = lowered
        if mode == COPY:
            self._session.require_helper("__btrc_strdup")
            value = IRCall(callee="__btrc_strdup", args=[value], helper_ref="__btrc_strdup")
        self._session.require_helper("__btrc_string_adopt")
        return IRCall(callee="__btrc_string_adopt", args=[value], helper_ref="__btrc_string_adopt")

    def materialize_requested_hosted_result(self, source, call: IRExpr) -> IRExpr:
        """Apply one recorded hosted result conversion to its own call IR."""

        request = self._session.hosted_result_conversion_requests.get(id(source))
        if request is None or request[0] not in {ADOPT, COPY}:
            return call
        return self.materialize_hosted_string_result(call, request[0])

    def materialize_value(
        self,
        plan: ValuePreparationPlan,
        lowered: IRExpr,
        *,
        converted: IRExpr | None = None,
    ) -> PreparedValue:
        """Materialize resolved value facts from explicitly lowered IR."""
        stored = self._types.gpu_values.convert(lowered, plan.source_type, plan.target_type)
        if stored is not None:
            # Float16 and BFloat16 convert to and from float where stored or read.
            return PreparedValue(value=stored, effective_type=plan.target_type, owned=False, converted=True)
        if plan.hosted_mode in {ADOPT, COPY}:
            # The conversion is applied to the call result inside its own
            # operand boundary, before any owned operand it points into is
            # released; by this point the value is already tracked.
            return PreparedValue(
                value=lowered,
                effective_type=plan.effective_type,
                owned=plan.owned,
                converted=True,
            )
        if plan.string_conversion:
            if converted is None:
                raise ValueError("string conversion requires materialized call IR")
            return PreparedValue(
                value=converted,
                effective_type=plan.effective_type,
                owned=plan.owned,
                converted=True,
            )
        return PreparedValue(
            value=lowered,
            effective_type=plan.effective_type,
            owned=plan.owned,
        )

    def materialize_string_conversion(self, plan: ValuePreparationPlan, receiver: IRExpr) -> IRExpr:
        """Build one null-safe class-to-string conversion from stable input."""
        call = self._types.to_string_call(plan.source_type, receiver)
        self._cleanup_scope.record_value_type(call, "char*")
        converted = IRTernary(
            condition=IRBinOp(left=receiver, op="!=", right=IRLiteral(text="NULL")),
            true_expr=call,
            false_expr=IRLiteral(text='""'),
        )
        self._cleanup_scope.record_value_type(converted, "char*")
        return converted

    def requires_string_conversion(self, target_type, source_type) -> bool:
        target = self._types.canonical_type(target_type)
        source = self._types.canonical_type(source_type)
        return bool(self._type_identity.is_scalar_string(target) and self._types.has_to_string(source))

    def prepared_value_pin_flags(self, prepared_values) -> list[bool]:
        """Mark borrowed managed values invalidatable by later evaluation."""
        return self._operand_order.source_order_pin_flags(
            [node for node, _prepared in prepared_values],
            [prepared.effective_type for _node, prepared in prepared_values],
            [prepared.owned for _node, prepared in prepared_values],
            effects=[
                bool(self._operand_order.has_effect(node) or prepared.converted) for node, prepared in prepared_values
            ],
        )

    def adapt_printf_arg(self, value: IRExpr, value_type: TypeExpr | None, format_spec: str) -> PrintfArg:
        """Make one printf argument match its format without duplicating effects.

        Function pointers cannot be converted to ``void*`` portably.  They render as
        an opaque token.  A direct print expression remains in a comma expression
        so it is evaluated exactly once.  F-string values have already been
        assigned to a temporary by their caller; reading that temporary in each
        formatting pass both preserves the evaluation contract and avoids an
        unused-but-set strict-C diagnostic.
        """
        resolved_type = self._types.canonical_type(value_type) if value_type is not None else None
        format_spec = self._types.format_spec(resolved_type) if resolved_type is not None else format_spec
        if self._types.gpu_values.is_storage(resolved_type):
            # A Float16 or BFloat16 value prints as the float it reads as.
            return PrintfArg(format_spec="%f", value=self._types.gpu_values.read(value, resolved_type))
        if (
            resolved_type is not None
            and resolved_type.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and (resolved_type.pointer_depth == 0)
            and (not resolved_type.is_array)
        ):
            token = IRLiteral(text='"<function>"')
            discarded = IRCast(target_type=CType(text="void"), expr=value)
            return PrintfArg(format_spec="%s", value=IRCommaExpr(expressions=[discarded, token]))
        if (
            resolved_type is not None
            and resolved_type.base == "bool"
            and (resolved_type.pointer_depth == 0)
            and (not resolved_type.is_array)
        ):
            return PrintfArg(
                format_spec="%s",
                value=IRTernary(
                    condition=value, true_expr=IRLiteral(text='"true"'), false_expr=IRLiteral(text='"false"')
                ),
            )
        if resolved_type is not None and resolved_type.base in {"__fn_ptr", "__realtime_fn_ptr"}:
            return PrintfArg(format_spec="%p", value=IRCast(target_type=CType(text="void*"), expr=value))
        if (
            resolved_type is not None
            and resolved_type.pointer_depth == 0
            and (not resolved_type.is_array)
            and (resolved_type.base in self._analyzed.enum_table)
        ):
            return PrintfArg(format_spec="%d", value=IRCast(target_type=CType(text="int"), expr=value))
        if (
            resolved_type is not None
            and resolved_type.pointer_depth == 0
            and (not resolved_type.is_array)
            and (resolved_type.base in self._analyzed.rich_enum_table)
        ):
            return PrintfArg(format_spec="%s", value=self._enum_to_string(resolved_type.base, value))
        if self._is_by_value_aggregate(resolved_type):
            is_tuple = resolved_type.base == "Tuple" or resolved_type.base.startswith("(")
            token = '"<tuple>"' if is_tuple else '"<struct>"'
            return PrintfArg(
                format_spec="%s",
                value=IRCommaExpr(
                    expressions=[IRCast(target_type=CType(text="void"), expr=value), IRLiteral(text=token)]
                ),
            )
        if format_spec == "%s":
            self._session.require_helper("__btrc_string_or_empty")
            return PrintfArg(
                format_spec=format_spec,
                value=IRCall(callee="__btrc_string_or_empty", args=[value], helper_ref="__btrc_string_or_empty"),
            )
        if format_spec == "%p":
            return PrintfArg(format_spec=format_spec, value=IRCast(target_type=CType(text="void*"), expr=value))
        if format_spec == "%u":
            return PrintfArg(format_spec=format_spec, value=IRCast(target_type=CType(text="unsigned int"), expr=value))
        return PrintfArg(format_spec=format_spec, value=value)

    def promote_variadic_argument(
        self,
        type_expr: TypeExpr | None,
        value: IRExpr,
    ) -> IRExpr:
        """Apply C's default argument promotions at a typed variadic tail."""
        resolved = self._types.canonical_type(type_expr)
        if resolved is None or resolved.pointer_depth or resolved.is_array:
            return value
        if resolved.base == "float":
            return IRCast(target_type=CType(text="double"), expr=value)
        if (
            resolved.base
            in {
                "bool",
                "byte",
                "char",
                "signed char",
                "unsigned char",
                "short",
                "short int",
                "signed short",
                "signed short int",
                "unsigned short",
                "unsigned short int",
            }
            or resolved.base in self._analyzed.enum_table
        ):
            return IRCast(target_type=CType(text="int"), expr=value)
        return value

    def _is_by_value_aggregate(self, value_type: TypeExpr | None) -> bool:
        if value_type is None or value_type.pointer_depth > 0 or value_type.is_array:
            return False
        if value_type.base == "Tuple" or value_type.base.startswith("("):
            return True
        if self._types.gpu_values.value_type(value_type) is not None:
            return True
        struct_name = TypeSystem.record_tag_name(value_type.base)
        return struct_name in self._analyzed.struct_table

    def rich_enum_variant_target(self, node, *, identifier_is_local=None):
        """Return ``(enum_name, variant)`` for a lexical type-qualified call."""
        callee = getattr(node, "callee", None)
        if not isinstance(callee, FieldAccessExpr) or not isinstance(callee.obj, Identifier):
            return None
        owner = callee.obj.name
        is_local = identifier_is_local or self._session.local_is_declared
        if is_local(owner):
            return None
        declaration = self._analyzed.rich_enum_table.get(owner)
        if declaration is None:
            return None
        variant = next((candidate for candidate in declaration.variants if candidate.name == callee.field), None)
        return (owner, variant) if variant is not None else None
