"""Cohesive expressions IR lowering owner."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, fields, is_dataclass, replace
from typing import TYPE_CHECKING

from src.compiler.python.analyzer.program import STRING_CONSTANT_NODES
from src.compiler.python.analyzer.types import IndexedProtocolResolver, TypeIdentity, TypeSystem
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRBinOp,
    IRCall,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRDeref,
    IRExpr,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDecl,
    IRFunctionRef,
    IRLiteral,
    IRParam,
    IRSizeof,
    IRStmt,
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
    CharLiteral,
    CommaExpr,
    CompoundLiteral,
    FieldAccessExpr,
    FloatLiteral,
    FStringExpr,
    FStringLiteral,
    FStringText,
    GenericTypeRef,
    Identifier,
    IndexExpr,
    IntLiteral,
    LambdaExpr,
    ListLiteral,
    MapLiteral,
    NewExpr,
    NullLiteral,
    SelfExpr,
    SizeofExpr,
    SizeofExprOp,
    SizeofType,
    SpawnExpr,
    StringConcat,
    StringLiteral,
    SuperExpr,
    TernaryExpr,
    TupleLiteral,
    TypeExpr,
    UnaryExpr,
    VarDeclStmt,
)

from .calls import CallableReturnABI, CallDispatch, CallOperand, CallResultPlan, ValuePreparationPlan
from .ownership import ManagedSlotTarget, ProjectionStorageOperand
from .storage import StorageKind
from .types import CodegenError, CTypeLowerer

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from .calls import (
        CallableEnvironment,
        CallableProvenance,
        CallableStorageBoundary,
        CallBoundaryLowerer,
        CallLowerer,
        DefaultArgumentLoweringContext,
    )
    from .collections import CollectionLowerer
    from .concurrency import ConcurrencyLowerer, SyncMethodPlan
    from .gpu import GpuLowerer
    from .ownership import (
        CleanupScopeState,
        ManagedLifetimeLowerer,
        ManagedValueSemantics,
        OwnershipLowerer,
        OwnershipOperandOrder,
        TypedSlotAdapters,
    )
    from .session import LoweringSession
    from .storage import StorageLowerer
_FLAT_CHAIN_MIN_TERMS = 32


@dataclass(frozen=True)
class LambdaPlan:
    """Deferred lambda declaration consumed by the function owner."""

    node: object
    function_name: str
    capture_abis: tuple[tuple[object, CallableReturnABI], ...]
    captured_array_names: frozenset[str] = frozenset()
    specialization: object | None = None
    current_class: object | None = None
    current_class_name: str = ""


@dataclass(frozen=True, slots=True)
class FieldAccessMaterialization:
    node: FieldAccessExpr


@dataclass(frozen=True, slots=True)
class IndexMaterialization:
    node: IndexExpr


@dataclass(frozen=True, slots=True)
class AggregateMaterialization:
    plan: object
    elements: tuple[StaticInitializerMaterialization, ...]
    leaf_targets: tuple[TypeExpr | None, ...]


@dataclass(frozen=True, slots=True)
class StaticInitializerMaterialization:
    """One recursive C-initializer shape whose scalar leaves may be stabilized."""

    source: object
    plan: object | None
    elements: tuple[StaticInitializerMaterialization, ...] = ()
    target_type: TypeExpr | None = None


@dataclass(frozen=True, slots=True)
class PreparedStaticInitializer:
    """Ordered statement work surrounding one declaration-only initializer."""

    before: tuple[IRStmt, ...]
    value: IRExpr
    after: tuple[IRStmt, ...]


@dataclass(frozen=True, slots=True)
class CollectionLiteralMaterialization:
    """A collection literal whose leaves are stabilized by the boundary.

    ``leaf_targets`` carries the collection's declared element (and, for a map,
    key/value) types so each leaf is prepared against its storage target rather
    than being pushed with its own source type.
    """

    plan: object
    leaf_targets: tuple[TypeExpr | None, ...] = ()


@dataclass(frozen=True, slots=True)
class BinaryMaterialization:
    node: BinaryExpr


@dataclass(frozen=True, slots=True)
class UnaryMaterialization:
    node: UnaryExpr


@dataclass(frozen=True, slots=True)
class AssignmentMaterialization:
    """An assignment whose target operands are stabilized by the boundary.

    ``operand_targets`` names the storage type each operand is prepared
    against, so an indexed setter's key converts to the collection's declared
    key type and the boundary owns the converted value's lifetime.
    """

    node: AssignExpr
    operand_targets: tuple[TypeExpr | None, ...] = ()


@dataclass(frozen=True, slots=True)
class OptionalMethodCallMaterialization:
    node: CallExpr


@dataclass(frozen=True, slots=True)
class SyncMethodMaterialization:
    """A Mutex call whose operands are stabilized by the call boundary."""

    plan: SyncMethodPlan
    receiver: object
    arguments: tuple[object, ...]
    argument_targets: tuple[TypeExpr | None, ...]


@dataclass(frozen=True, slots=True)
class ProjectionDependencyKey:
    """Identity for one hidden backing-storage call operand."""

    index: int


@dataclass(frozen=True, slots=True)
class ProjectionStorageRequest:
    """One projected source and its surrounding call-lifetime context."""

    source: object
    parameter_index: int | None = None
    has_later_effects: bool = True


@dataclass(frozen=True, slots=True)
class StabilizedProjectionStorage:
    """One projection root materialized by the shared operand transaction."""

    operand: ProjectionStorageOperand
    type_expr: TypeExpr
    value: IRVar


@dataclass(frozen=True, slots=True)
class PreparedProjectionStorage:
    """Stable physical projection and the ordered work that establishes it."""

    declarations: tuple[IRVarDecl, ...]
    assignments: tuple[IRExpr, ...]
    value: IRExpr
    storage: tuple[StabilizedProjectionStorage, ...]


@dataclass(frozen=True, slots=True)
class OptionalAccessPlan:
    field: str | None = None
    callee: str | None = None
    is_weak_field: bool = False


class ExpressionLowerer:
    """Own expressions lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        default_context: DefaultArgumentLoweringContext,
        type_identity: TypeIdentity,
        index_protocols: IndexedProtocolResolver,
        ownership: OwnershipLowerer,
        values: ManagedValueSemantics,
        lifetime: ManagedLifetimeLowerer,
        slot_adapters: TypedSlotAdapters,
        cleanup_scope: CleanupScopeState,
        operand_order: OwnershipOperandOrder,
        call_boundary: CallBoundaryLowerer,
        callable_boundaries: CallableStorageBoundary,
        storage: StorageLowerer,
        calls: CallLowerer,
        collections: CollectionLowerer,
        concurrency: ConcurrencyLowerer,
        gpu: GpuLowerer,
        *,
        source_visible_helpers: frozenset[str] | set[str],
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._objective_c_globals = frozenset(
            declaration.name
            for declaration in analyzed.program.declarations
            if isinstance(declaration, VarDeclStmt)
            and isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            and declaration.source_file.language == "objective-c"
            and declaration.initializer is None
        )
        # An Objective-C or C++ binding's C11 unit never sees the SDK header, and
        # the macros it does see through other SDK headers may share a constant's
        # name. A reference therefore folds to the constant's value, cast to its
        # projected type; the C unit declares nothing under the SDK name.
        self._folded_native_constants = {}
        for declaration in analyzed.program.declarations:
            if (
                isinstance(declaration, VarDeclStmt)
                and isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
                and declaration.source_file.language in ("objective-c", "c++")
                and declaration.initializer is not None
            ):
                self._folded_native_constants.setdefault(declaration.name, declaration)
        self._prelowered_calls: dict[int, IRExpr] = {}
        self._types = types
        self._default_arguments = default_context
        self._type_identity = type_identity
        self._index_protocols = index_protocols
        self._ownership = ownership
        self._values = values
        self._lifetime = lifetime
        self._slot_adapters = slot_adapters
        self._cleanup_scope = cleanup_scope
        self._operand_order = operand_order
        self._call_boundary = call_boundary
        self._callable_boundaries = callable_boundaries
        self._storage = storage
        self._calls = calls
        self._collections = collections
        self._concurrency = concurrency
        self._gpu = gpu
        self._source_visible_helpers = frozenset(source_visible_helpers)

    def lower_expression(self, node, provenance: CallableProvenance):
        return self.lower_expr(
            node,
            provenance,
        )

    def prepare_projection_storage(
        self,
        source,
        provenance: CallableProvenance,
    ) -> PreparedProjectionStorage | None:
        """Evaluate backing storage once before exposing a raw projection.

        The returned transaction deliberately leaves managed-root ownership to
        the consuming domain.  Calls release at the call boundary; iteration
        instead adopts or keeps the stabilized root for the whole loop.
        """
        operands = self._ownership.projection_storage_operands(source, provenance)
        if not operands:
            return None

        evaluation = self._call_boundary.start()
        fact_types: dict[int, TypeExpr] = {}
        stabilized: list[StabilizedProjectionStorage] = []
        for operand in operands:
            type_expr = self._types.resolve_active_type(self._session.type_of(operand.expression))
            if type_expr is None:
                self._ownership.reject_opaque_ordering(operand.expression, "projection storage")
            fact_types[id(operand.expression)] = type_expr
            with self._session.operand_scope(evaluation.values, fact_types, evaluation.ownership):
                lowered = self.lower_expr(operand.expression, provenance)
            self._call_boundary.append(
                evaluation,
                CallOperand(
                    node=operand.expression,
                    type_expr=type_expr,
                    c_type=self._operand_order.operand_c_type(operand.expression, type_expr),
                    lowered=lowered,
                ),
            )
            stable = evaluation.values[id(operand.expression)]
            if not isinstance(stable, IRVar):
                raise CodegenError("projection storage did not materialize an addressable operand")
            stabilized.append(
                StabilizedProjectionStorage(
                    operand=operand,
                    type_expr=type_expr,
                    value=stable,
                )
            )

        with self._session.operand_scope(evaluation.values, fact_types, evaluation.ownership):
            value = self.lower_expr(source, provenance)
        return PreparedProjectionStorage(
            declarations=tuple(evaluation.declarations),
            assignments=tuple(evaluation.before_value),
            value=value,
            storage=tuple(stabilized),
        )

    def _sequence_operands(
        self,
        nodes,
        provenance: CallableProvenance,
        *,
        materialization,
        result_type,
        promote_result: bool = False,
        result_owned: bool = False,
        keep_nodes=(),
        pin_nodes=(),
        force: bool = False,
        allow_trailing_opaque: bool = False,
        opaque_context: str = "expression",
    ):
        """Materialize an expression's eager operands through one boundary."""
        if isinstance(materialization, SyncMethodMaterialization):
            operand_targets = (None, *materialization.argument_targets)
        elif (
            isinstance(materialization, (AggregateMaterialization, CollectionLiteralMaterialization))
            and materialization.leaf_targets
        ):
            operand_targets = materialization.leaf_targets
        elif isinstance(materialization, AssignmentMaterialization) and materialization.operand_targets:
            operand_targets = materialization.operand_targets
        else:
            operand_targets = (None,) * len(nodes)
        prepared = self._prepare_operand_evaluation(
            nodes,
            provenance,
            operand_targets=operand_targets,
            keep_nodes=keep_nodes,
            pin_nodes=pin_nodes,
            force=force,
            allow_trailing_opaque=allow_trailing_opaque,
            opaque_context=opaque_context,
        )
        if prepared is None:
            return None
        evaluation, fact_types = prepared
        with self._session.operand_scope(evaluation.values, fact_types, evaluation.ownership):
            call = self._materialize_sequenced(materialization, provenance)
        return self._call_boundary.materialize(
            evaluation,
            call,
            CallResultPlan(
                c_type=(self._types.render(result_type) if result_type is not None else None),
                type_expr=result_type,
                promote=promote_result,
                owned=bool(result_owned or promote_result),
            ),
        )

    def _prepare_operand_evaluation(
        self,
        nodes,
        provenance: CallableProvenance,
        *,
        operand_targets,
        keep_nodes=(),
        pin_nodes=(),
        force: bool = False,
        allow_trailing_opaque: bool = False,
        opaque_context: str = "expression",
    ):
        """Build the shared typed source-order transaction for eager operands."""
        if self._session.is_unevaluated:
            return None
        keep_ids = {id(node) for node in keep_nodes}
        pin_ids = {id(node) for node in pin_nodes}
        if len(operand_targets) != len(nodes):
            raise ValueError("sequenced operand targets do not match source operands")
        source_flow = provenance.plan_evaluation(nodes)
        facts = []
        for node, target_type in zip(nodes, operand_targets):
            contextual_type = target_type if target_type is not None and self._session.type_of(node) is None else None
            entry = source_flow.entries.get(id(node), source_flow.incoming)
            with (
                provenance.at_flow(entry),
                self._session.operand_scope(
                    {},
                    {id(node): contextual_type} if contextual_type is not None else None,
                ),
            ):
                if target_type is not None:
                    preparation = self._calls.plan_value(node, target_type, provenance)
                    type_expr = preparation.effective_type
                    owned = preparation.owned
                else:
                    type_expr = self._session.type_of(node)
                    owned = self._ownership.lowered_result_is_owned(node, provenance=provenance)
            facts.append(
                (
                    node,
                    type_expr,
                    target_type,
                    contextual_type,
                    owned,
                    id(node) in keep_ids,
                    id(node) in pin_ids and not owned and self._ownership.borrowed_value_can_be_pinned(node),
                )
            )
        effects = [
            bool(
                self._operand_order.has_effect(node)
                or (
                    target_type is not None
                    and self._calls.requires_string_conversion(target_type, self._session.type_of(node))
                )
            )
            for node, _type_expr, target_type, *_rest in facts
        ]
        automatic_pins = self._operand_order.source_order_pin_flags(
            nodes,
            [type_expr for _node, type_expr, *_rest in facts],
            [owned for _node, _type_expr, _target, _contextual, owned, *_rest in facts],
            effects=effects,
        )
        facts = [
            (node, type_expr, target_type, contextual_type, owned, keep, pin or automatic_pins[index])
            for index, (node, type_expr, target_type, contextual_type, owned, keep, pin) in enumerate(facts)
        ]
        lifetime_required = any(
            owned or keep or pin for _node, _type_expr, _target, _contextual, owned, keep, pin in facts
        )
        if not (force or lifetime_required):
            return None
        missing = [index for index, (_node, type_expr, *_rest) in enumerate(facts) if type_expr is None]
        if missing:
            trailing = len(facts) - 1
            if allow_trailing_opaque and missing == [trailing]:
                node, _type_expr, _target, _contextual, owned, keep, pin = facts.pop()
                if owned or keep or pin:
                    self._ownership.reject_opaque_ordering(node, opaque_context)
            else:
                self._ownership.reject_opaque_ordering(facts[missing[0]][0], opaque_context)
        fact_types = {id(node): type_expr for node, type_expr, *_rest in facts}

        evaluation = self._call_boundary.start()
        for node, type_expr, target_type, contextual_type, owned, keep, pin in facts:
            override_types = {key: fact_types[key] for key in evaluation.values if key in fact_types}
            if contextual_type is not None:
                override_types[id(node)] = contextual_type
            with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                if target_type is not None:
                    prepared = self.prepare_value(node, target_type, provenance)
                    lowered = prepared.value
                    operand_type = prepared.effective_type if prepared.converted else type_expr
                    fact_types[id(node)] = operand_type
                else:
                    lowered = self.lower_expression(node, provenance)
                    operand_type = type_expr
            self._call_boundary.append(
                evaluation,
                CallOperand(
                    node=node,
                    type_expr=operand_type,
                    c_type=self._operand_order.operand_c_type(node, operand_type),
                    keep=keep,
                    pin=pin,
                    owned=owned,
                    lowered=lowered,
                ),
            )
        return evaluation, fact_types

    def _materialize_sequenced(self, materialization, provenance: CallableProvenance) -> IRExpr:
        """Materialize one inert expression plan after operand stabilization."""
        if isinstance(materialization, FieldAccessMaterialization):
            return self._lower_field_access_plain(materialization.node, provenance)
        if isinstance(materialization, IndexMaterialization):
            return self._lower_index_plain(materialization.node, provenance)
        if isinstance(materialization, AggregateMaterialization):
            return self._collections.materialize_aggregate(
                materialization.plan,
                [
                    self._materialize_static_initializer(element, provenance, constant_expression=False)
                    for element in materialization.elements
                ],
            )
        if isinstance(materialization, CollectionLiteralMaterialization):
            # A leaf of a subclass or an implementation is stored as the
            # collection's declared class or interface element.
            leaves = materialization.plan.leaves
            targets = materialization.leaf_targets or (None,) * len(leaves)
            return self._collections.materialize_literal(
                materialization.plan,
                [
                    self._types.upcast_class_pointer(
                        target, self._session.type_of(leaf), self.lower_expr(leaf, provenance)
                    )
                    for leaf, target in zip(leaves, targets)
                ],
            )
        if isinstance(materialization, BinaryMaterialization):
            return self._lower_binary_plain(materialization.node, provenance)
        if isinstance(materialization, UnaryMaterialization):
            return self._lower_unary_plain(materialization.node, provenance)
        if isinstance(materialization, AssignmentMaterialization):
            return self._lower_assignment_plain(materialization.node, provenance)
        if isinstance(materialization, OptionalMethodCallMaterialization):
            return self._lower_optional_method_call_plain(materialization.node, provenance)
        if isinstance(materialization, SyncMethodMaterialization):
            return self._concurrency.materialize_sync_method(
                materialization.plan,
                self.lower_expr(materialization.receiver, provenance),
                [self.lower_expr(argument, provenance) for argument in materialization.arguments],
            )
        raise TypeError(f"unsupported sequenced expression plan: {type(materialization).__name__}")

    @staticmethod
    def _names_read(node: object) -> set[str]:
        """Collect every identifier this source expression reads."""

        names: set[str] = set()
        pending = [node]
        visited: set[int] = set()
        while pending:
            current = pending.pop()
            if isinstance(current, Identifier):
                names.add(current.name)
                continue
            if isinstance(current, (list, tuple)):
                pending.extend(current)
                continue
            if not is_dataclass(current) or id(current) in visited:
                continue
            visited.add(id(current))
            pending.extend(getattr(current, field.name) for field in fields(current))
        return names

    def _store_assignments_read_by_arms(self, node: TernaryExpr, condition: IRExpr) -> IRExpr:
        """Perform a test's assignment through a typed store when the arms read it.

        C11 6.5.15p4 sequences a conditional's test before either arm, so a test
        that assigns what the arms read is defined. GCC reports
        -Wsequence-point for it anyway -- for the equivalent hand-written C too
        -- and generated C has to satisfy GCC and Clang alike. Moving the store
        into a call leaves only reads in the expression and keeps the store
        where the source put it, which both compilers accept. Only a plain
        assignment to a simple variable is rewritten; anything else, including
        the transactional sequences that managed slots lower to, is left alone.
        """

        assigned = {target.name for candidate in (node.condition,) for target in self._assignment_targets(candidate)}
        if not assigned:
            return condition
        read = self._names_read(node.true_expr) | self._names_read(node.false_expr)
        shared = assigned & read
        if not shared:
            return condition
        return self._rewrite_stores(condition, shared, node)

    @staticmethod
    def _assignment_targets(node: object) -> list[Identifier]:
        targets: list[Identifier] = []
        pending = [node]
        visited: set[int] = set()
        while pending:
            current = pending.pop()
            if isinstance(current, AssignExpr) and isinstance(current.target, Identifier):
                targets.append(current.target)
            if isinstance(current, (list, tuple)):
                pending.extend(current)
                continue
            if not is_dataclass(current) or id(current) in visited:
                continue
            visited.add(id(current))
            pending.extend(getattr(current, field.name) for field in fields(current))
        return targets

    def _rewrite_stores(self, expression: IRExpr, shared: set[str], node: TernaryExpr) -> IRExpr:
        if isinstance(expression, IRBinOp) and expression.op == "=" and isinstance(expression.left, IRVar):
            if self._ownership.is_register_c_name(expression.left.name):
                return expression
            declared = self._session.type_of(node.condition)
            for target in self._assignment_targets(node.condition):
                if target.name in shared:
                    declared = self._session.type_of(target) or declared
                    break
            rendered = self._types.render(declared)
            if rendered:
                adapter = self._slot_adapters.ensure_store_adapter(CType(text=rendered))
                store = IRCall(
                    callee=adapter,
                    args=[IRAddressOf(expr=expression.left), expression.right],
                )
                # The adapter is a program definition, so Stage 4 guards it and
                # placement holds its value in a temporary of this type (G1).
                self._cleanup_scope.record_value_type(store, rendered)
                return store
            return expression
        if isinstance(expression, IRCast):
            return replace(expression, expr=self._rewrite_stores(expression.expr, shared, node))
        return expression

    def lower_call_plan(
        self,
        plan,
        provenance: CallableProvenance,
    ):
        if plan.dispatch is CallDispatch.IMMEDIATE_LAMBDA:
            return self._lower_immediate_lambda_call(plan, provenance)
        return self._lower_bound_call_plan(plan, provenance)

    def _lower_bound_call_plan(
        self,
        plan,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Traverse a call once in language order, then form its ABI order."""
        if plan.dispatch is CallDispatch.SPAN_CONSTRUCTOR and len(plan.source.args) == 1:
            array_span = self._array_span(plan.source.args[0], plan.receiver_type, provenance)
            if array_span is not None:
                return array_span
        callable_environment = (
            provenance.environment(plan.callee.name)
            if plan.dispatch is CallDispatch.CALLABLE and isinstance(plan.callee, Identifier)
            else None
        )
        dynamic_callee = bool(
            plan.dispatch is CallDispatch.CALLABLE and plan.callee is not None and callable_environment is None
        )
        binding_effects = [self._call_binding_has_effect(plan, binding) for binding in plan.bindings]
        projected_sources = [
            *([ProjectionStorageRequest(plan.callee)] if dynamic_callee else []),
            *([ProjectionStorageRequest(plan.receiver)] if plan.receiver is not None else []),
            *(
                ProjectionStorageRequest(
                    binding.source,
                    parameter_index=binding.parameter_index,
                    has_later_effects=any(binding_effects[index + 1 :]),
                )
                for index, binding in enumerate(plan.bindings)
                if not binding.is_default
            ),
        ]
        source_flow = provenance.plan_evaluation(request.source for request in projected_sources)
        self._calls.reject_owned_rich_enum_arguments(plan, provenance, source_flow.entries)
        projection_storage = self._projection_storage_by_source(
            projected_sources,
            provenance,
            call=plan.source if isinstance(plan.source, CallExpr) else None,
            flow_entries=source_flow.entries,
        )
        deferred_ids = frozenset(projection_storage)
        if callable_environment is not None:
            callee = callable_environment.function_name
        elif plan.callee is None:
            callee = None
        elif plan.dispatch is CallDispatch.CALLABLE and id(plan.callee) not in deferred_ids:
            callee = self.lower_expr(plan.callee, provenance)
        elif isinstance(plan.callee, str):
            callee = plan.callee
        elif isinstance(plan.callee, Identifier):
            callee = provenance.source_function_c_name(plan.callee.name, plan.source)
        elif id(plan.callee) in deferred_ids:
            callee = None
        else:
            callee = self.lower_expr(plan.callee, provenance)

        call_effect = (
            provenance.capture_call_effect(plan.source, plan.receiver_type)
            if isinstance(plan.source, CallExpr)
            else None
        )

        receiver = (
            self.lower_expr(plan.receiver, provenance)
            if plan.receiver is not None and id(plan.receiver) not in deferred_ids
            else None
        )
        explicit = []
        for binding_index, binding in enumerate(plan.bindings):
            if binding.is_default:
                continue
            parameter = self._bound_parameter(plan, binding.parameter_index)
            entry = source_flow.entries.get(id(binding.source), source_flow.incoming)
            with provenance.at_flow(entry):
                if parameter is None:
                    type_expr = self._types.resolve_active_type(
                        self._default_arguments.resolve_type(self._session.type_of(binding.source))
                    )
                    owned = self._ownership.lowered_result_is_owned(binding.source, provenance=provenance)
                else:
                    self._callable_boundaries.reject_call_argument(
                        parameter,
                        binding.source,
                        provenance,
                    )
                    target_type = self._calls.argument_target_type(parameter, binding.source)
                    preparation = self._calls.plan_value(
                        binding.source,
                        target_type,
                        provenance,
                    )
                    type_expr = preparation.effective_type
                    owned = preparation.owned
            explicit.append((binding_index, binding, parameter, None, type_expr, owned))

        leading = []
        if plan.dispatch is CallDispatch.CALLABLE and plan.callee is not None and callable_environment is None:
            callee_type = self._types.resolve_active_type(self._session.type_of(plan.callee))
            if callee_type is None and isinstance(plan.callee, Identifier):
                callee_type = self._types.resolve_active_type(self._analyzed.global_var_types.get(plan.callee.name))
            leading.append(("callee", plan.callee, callee, callee_type, False, False, False))
        if plan.receiver is not None:
            receiver_type = self._types.resolve_active_type(self._session.type_of(plan.receiver))
            if receiver_type is None:
                receiver_type = plan.receiver_type
            receiver_entry = source_flow.entries.get(id(plan.receiver), source_flow.incoming)
            with provenance.at_flow(receiver_entry):
                receiver_owned = self._ownership.lowered_result_is_owned(
                    plan.receiver,
                    provenance=provenance,
                    result_type=receiver_type,
                )
            leading.append(("receiver", plan.receiver, receiver, receiver_type, receiver_owned, False, False))

        rows = list(leading)
        for binding_index, binding, parameter, value, type_expr, owned in explicit:
            rows.append(
                (
                    binding_index,
                    binding.source,
                    value,
                    type_expr,
                    owned,
                    bool(parameter is not None and parameter.keep and self._values.is_managed(type_expr)),
                    bool(parameter is not None and parameter.transferred and owned),
                )
            )
        for binding_index, binding in enumerate(plan.bindings):
            if not binding.is_default:
                continue
            parameter = self._bound_parameter(plan, binding.parameter_index)
            if parameter is None:
                raise CodegenError("default call binding has no resolved parameter")
            managed = self._values.is_managed(parameter.type)
            rows.append(
                (
                    binding_index,
                    binding.source,
                    None,
                    parameter.type,
                    managed,
                    bool(managed and parameter.keep),
                    bool(managed and parameter.transferred),
                )
            )

        rows = self._expand_projection_rows(rows, projection_storage)

        nodes = [row[1] for row in rows]
        types = [row[3] for row in rows]
        owned = [row[4] for row in rows]
        effects = [
            binding_effects[key] if isinstance(key, int) else self._operand_order.has_effect(source)
            for key, source, *_rest in rows
        ]
        pins = self._operand_order.source_order_pin_flags(nodes, types, owned, effects=effects)
        first_default = next(
            (index for index, row in enumerate(rows) if isinstance(row[0], int) and plan.bindings[row[0]].is_default),
            None,
        )
        if first_default is not None:
            for index in range(first_default):
                pins[index] = bool(
                    pins[index]
                    or (
                        not owned[index]
                        and self._values.is_managed(types[index])
                        and self._ownership.borrowed_value_can_be_pinned(nodes[index])
                    )
                )

        result_type = plan.result_type
        result_owned = (
            self._ownership.source_call_owns_result(
                plan.source,
                provenance,
                call_effect,
                result_type=result_type,
            )
            if isinstance(plan.source, CallExpr)
            else self._ownership.owns_result(plan.source, provenance=provenance)
        )
        promote_result = bool(self._values.is_managed(result_type) and not result_owned)
        needs_boundary = bool(
            projection_storage
            or first_default is not None
            or promote_result
            # A typed GPU call's pack calls driver* methods that can raise, so its
            # operands are evaluated into temporaries before them (G3).
            or (plan.gpu_call is not None and plan.gpu_call.binds_resources)
            or self._operand_order.operands_require_order(nodes)
            or any(row[4] or row[5] or row[6] or pins[index] for index, row in enumerate(rows))
        )
        if not needs_boundary:
            values = {}
            source_types = {}
            for binding_index, binding, parameter, _value, type_expr, _owned in explicit:
                if parameter is None:
                    value = self.lower_expr(binding.source, provenance)
                else:
                    prepared = self.prepare_value(
                        binding.source,
                        self._calls.argument_target_type(parameter, binding.source),
                        provenance,
                    )
                    value = prepared.value
                    type_expr = prepared.effective_type
                values[binding_index] = value
                source_types[binding_index] = type_expr
            arguments = self._abi_call_arguments(plan, values, source_types)
            if callable_environment is not None:
                arguments.append(self._callable_environment_argument(callable_environment))
            if plan.dispatch is CallDispatch.SPAN_CONSTRUCTOR and len(arguments) == 1:
                arguments.append(self._span_extent(plan.source.args[0], provenance))
            call = self._calls.materialize(plan, callee, receiver, arguments)
            if plan.result_type is not None:
                # Placement holds a guarded call's value in a temporary of this type (G1).
                self._cleanup_scope.record_value_type(call, self._types.render(plan.result_type))
            else:
                self._cleanup_scope.contain_untyped_call(call)
            return self._calls.materialize_requested_hosted_result(plan.source, call)

        evaluation = self._call_boundary.start()
        row_values: dict[object, IRExpr] = {}
        source_types: dict[int, TypeExpr] = {}
        bound_nodes = self._calls.bound_nodes_by_parameter(list(plan.parameters), list(plan.bindings))
        explicit_by_index = {row[0]: row for row in explicit}
        fact_types = {id(source): type_expr for _key, source, _value, type_expr, *_rest in rows}
        for row_index, row in enumerate(rows):
            key, source, value, type_expr, row_owned, keep, transferred = row
            override_types = {entry: fact_types[entry] for entry in evaluation.values if entry in fact_types}
            if type_expr is None:
                # A trailing borrowed operand has nothing sequenced after it, so
                # its unknown type never has to be spelled; every other position
                # would need a C type to stage it.
                trailing = bool(
                    row_index + 1 == len(rows)
                    and (row_index > 0 or plan.receiver is not None)
                    and not row_owned
                    and not keep
                )
                if not trailing:
                    self._ownership.reject_opaque_ordering(source, "call arguments", typed_declaration=True)
                if value is None:
                    with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                        value = self.lower_expr(source, provenance)
                row_values[key] = value
                if isinstance(key, int) and key in explicit_by_index:
                    source_types[key] = explicit_by_index[key][4]
                continue
            if isinstance(key, ProjectionDependencyKey):
                with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                    value = self.lower_expr(source, provenance)
            elif isinstance(key, int) and plan.bindings[key].is_default:
                parameter_index = plan.bindings[key].parameter_index
                if parameter_index is None:
                    raise CodegenError("default call binding has no parameter slot")
                parameter = plan.parameters[parameter_index]
                with provenance.declaration_default_callable_scope(
                    plan.parameters,
                    parameter_index,
                    bound_nodes,
                    source_flow.entries,
                ):
                    self._callable_boundaries.reject_call_argument(
                        parameter,
                        source,
                        provenance,
                    )
                receiver_value = evaluation.values.get(id(plan.receiver)) if plan.receiver is not None else None
                with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                    value = self._calls.materialize_default_call(
                        plan.source,
                        list(plan.parameters),
                        parameter_index,
                        bound_nodes,
                        evaluation.values,
                        provenance,
                        receiver_node=plan.receiver,
                        receiver_value=receiver_value,
                    )
                source_types[key] = type_expr
            elif isinstance(key, int):
                binding = plan.bindings[key]
                parameter = self._bound_parameter(plan, binding.parameter_index)
                if value is None:
                    with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                        if parameter is None:
                            value = self.lower_expr(source, provenance)
                        else:
                            target_type = self._types.canonical_type(
                                self._calls.argument_target_type(parameter, source)
                            )
                            prepared = self.prepare_value(source, target_type, provenance)
                            value = prepared.value
                            prepared_for_target = self._types.upcast_class_pointer(
                                target_type,
                                prepared.effective_type,
                                value,
                            )
                            if prepared_for_target is not value:
                                value = prepared_for_target
                                type_expr = target_type
                source_types[key] = type_expr
            elif value is None:
                with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                    value = self.lower_expr(source, provenance)
            assert value is not None
            self._call_boundary.append(
                evaluation,
                CallOperand(
                    node=source,
                    type_expr=type_expr,
                    c_type=self._operand_order.operand_c_type(source, type_expr),
                    keep=keep,
                    pin=pins[row_index],
                    owned=row_owned,
                    transferred=transferred,
                    lowered=value,
                ),
            )
            row_values[key] = evaluation.values[id(source)]
            fact_types[id(source)] = type_expr

        lowered_callee = row_values.get("callee", callee)
        lowered_receiver = row_values.get("receiver", receiver)
        argument_values = {index: value for index, value in row_values.items() if isinstance(index, int)}
        arguments = self._abi_call_arguments(plan, argument_values, source_types)
        if callable_environment is not None:
            arguments.append(self._callable_environment_argument(callable_environment))
        if plan.dispatch is CallDispatch.SPAN_CONSTRUCTOR and len(arguments) == 1:
            arguments.append(self._span_extent(plan.source.args[0], provenance))
        call = self._calls.materialize(plan, lowered_callee, lowered_receiver, arguments)
        call = self._calls.materialize_requested_hosted_result(plan.source, call)
        return self._call_boundary.materialize(
            evaluation,
            call,
            CallResultPlan(
                c_type=self._types.render(result_type) if result_type is not None else None,
                type_expr=result_type,
                opaque=result_type is None,
                source_site=plan.source,
                promote=promote_result,
                owned=bool(result_owned or promote_result),
            ),
        )

    @staticmethod
    def _callable_environment_argument(environment: CallableEnvironment) -> IRExpr:
        return IRCast(
            target_type=CType(text="void*"),
            expr=IRAddressOf(expr=IRVar(name=environment.variable_name)),
        )

    @staticmethod
    def _bound_parameter(plan, parameter_index):
        if parameter_index is None or not 0 <= parameter_index < len(plan.parameters):
            return None
        return plan.parameters[parameter_index]

    def _call_binding_has_effect(self, plan, binding) -> bool:
        if binding.is_default or self._ownership.has_observable_effect(binding.source):
            return True
        parameter = self._bound_parameter(plan, binding.parameter_index)
        if parameter is None:
            return False
        return self._calls.requires_string_conversion(
            self._calls.argument_target_type(parameter, binding.source),
            self._session.type_of(binding.source),
        )

    def _projection_storage_by_source(
        self,
        requests,
        provenance: CallableProvenance,
        *,
        call: CallExpr | None = None,
        flow_entries=None,
    ):
        storage = {}
        for request in requests:
            entry = flow_entries.get(id(request.source)) if flow_entries is not None else None
            if entry is None:
                operands = self._ownership.projection_storage_operands(
                    request.source,
                    provenance,
                    call=call,
                    parameter_index=request.parameter_index,
                    has_later_effects=request.has_later_effects,
                )
            else:
                with provenance.at_flow(entry):
                    operands = self._ownership.projection_storage_operands(
                        request.source,
                        provenance,
                        call=call,
                        parameter_index=request.parameter_index,
                        has_later_effects=request.has_later_effects,
                    )
            if operands:
                storage[id(request.source)] = operands
        return storage

    def _expand_projection_rows(self, rows, projection_storage):
        expanded = []
        dependency_index = 0
        for row in rows:
            for dependency in projection_storage.get(id(row[1]), ()):
                dependency_index += 1
                dependency_type = self._types.resolve_active_type(self._session.type_of(dependency.expression))
                expanded.append(
                    (
                        ProjectionDependencyKey(dependency_index),
                        dependency.expression,
                        None,
                        dependency_type,
                        dependency.owned,
                        dependency.keep,
                        False,
                    )
                )
            expanded.append(row)
        return expanded

    def _array_span(self, source, span_type, provenance) -> IRExpr | None:
        """`Span(values)` over a named Array<T>: its slots and length, read without a retain."""
        if self._types.canonical_type(self._session.type_of(source)).base != "Array":
            return None
        if span_type is None or span_type.base != "Span" or len(span_type.generic_args) != 1:
            raise CodegenError("Span construction has no concrete analyzed element type")
        owner = self.lower_expr(source, provenance)
        length = IRFieldAccess(obj=self.lower_expr(source, provenance), field="len", arrow=True)
        return IRCompoundLiteral(
            c_type=CType(text=self._types.render(span_type)),
            fields=[
                ("data", IRFieldAccess(obj=owner, field="data", arrow=True)),
                ("length", IRCast(target_type=CType(text="size_t"), expr=length)),
            ],
        )

    def _span_extent(self, source, provenance) -> IRExpr:
        """A fixed array's element count, lowered from its constant bound.

        The sequenced operand may be a decayed pointer temporary, which
        `sizeof` measures as a pointer rather than as the array.
        """
        source_type = self._types.canonical_type(self._session.type_of(source))
        if (
            source_type is None
            or not source_type.is_array
            or source_type.array_size is None
            or id(source_type.array_size) not in self._analyzed.constant_array_bound_ids
        ):
            raise CodegenError("Span construction without an extent requires fixed-array storage")
        return IRCast(target_type=CType(text="size_t"), expr=self.lower_expr(source_type.array_size, provenance))

    _HOSTED_PRINTF_FUNCTIONS = frozenset({"printf", "fprintf", "sprintf", "snprintf", "dprintf"})

    def _should_null_guard_hosted_printf_string(
        self,
        plan,
        source,
        source_type: TypeExpr | None,
    ) -> bool:
        if (
            plan.dispatch is not CallDispatch.DIRECT
            or plan.declaration is not None
            or id(plan.source) not in self._analyzed.hosted_call_ids
            or not isinstance(plan.callee, Identifier)
            or plan.callee.name not in self._HOSTED_PRINTF_FUNCTIONS
            or isinstance(source, StringLiteral)
        ):
            return False
        resolved = self._types.canonical_type(source_type)
        return (
            resolved is not None and resolved.base == "string" and resolved.pointer_depth == 0 and not resolved.is_array
        )

    def _abi_call_arguments(self, plan, values, source_types) -> list[IRExpr]:
        ordered: dict[int, IRExpr] = {}
        unbound: list[IRExpr] = []
        for binding_index, binding in enumerate(plan.bindings):
            value = values[binding_index]
            parameter = self._bound_parameter(plan, binding.parameter_index)
            if parameter is not None:
                value = self._types.upcast_class_pointer(
                    parameter.type,
                    source_types[binding_index],
                    value,
                )
            elif plan.variadic:
                value = self._calls.promote_variadic_argument(
                    source_types[binding_index],
                    value,
                )
                if self._should_null_guard_hosted_printf_string(
                    plan,
                    binding.source,
                    source_types[binding_index],
                ):
                    self._session.require_helper("__btrc_string_or_empty")
                    value = IRCall(
                        callee="__btrc_string_or_empty",
                        args=[value],
                        helper_ref="__btrc_string_or_empty",
                    )
            if parameter is None:
                unbound.append(value)
            else:
                ordered[binding.parameter_index] = value
        return [ordered[index] for index in range(len(plan.parameters)) if index in ordered] + unbound

    def _lower_immediate_lambda_call(
        self,
        plan,
        provenance: CallableProvenance,
    ) -> IRExpr:
        node = plan.callee
        if not isinstance(node, LambdaExpr):
            raise TypeError("immediate lambda dispatch requires a LambdaExpr")
        call_effect = provenance.capture_call_effect(plan.source)
        function = self.lower_expr(node, provenance)
        if not isinstance(function, IRFunctionRef):
            raise TypeError("lambda lowering must produce a function reference")
        evaluation = self._call_boundary.start()
        environment = None
        capture_values = []
        if node.captures:
            lambda_id = function.name.rsplit("_", 1)[-1]
            environment_name = f"__btrc_lambda_{lambda_id}_call_env"
            environment = IRVar(name=environment_name)
            environment_declaration = IRVarDecl(
                c_type=CType(text=f"struct __btrc_lambda_{lambda_id}_env"),
                name=environment_name,
            )
            self._session.record_declaration(environment_declaration)
            evaluation.declarations.append(environment_declaration)
            for capture in node.captures:
                capture_type = self._types.resolve_active_type(capture.type)
                if capture_type is None:
                    raise CodegenError(f"cannot resolve lambda capture type for '{capture.name}'")
                self._call_boundary.append(
                    evaluation,
                    CallOperand(
                        node=capture,
                        type_expr=capture_type,
                        c_type=self._types.render(capture_type),
                        pin=self._values.is_managed(capture_type),
                        lowered=IRVar(name=provenance.source_binding_c_name(capture.name)),
                    ),
                )
                capture_values.append((capture, provenance.source_binding_c_name(capture.name)))
            for capture, field_name in capture_values:
                evaluation.prefix.append(
                    IRBinOp(
                        left=IRFieldAccess(obj=environment, field=field_name, arrow=False),
                        op="=",
                        right=evaluation.values[id(capture)],
                    )
                )
                binding_name = self._ownership.source_binding_c_name(capture.name, provenance)
                array_length = self._storage.captured_array_length(capture.name, capture.type, binding_name)
                if array_length is not None:
                    evaluation.prefix.append(
                        IRBinOp(
                            left=IRFieldAccess(obj=environment, field=f"__btrc_cap_len_{field_name}", arrow=False),
                            op="=",
                            right=array_length,
                        )
                    )
        explicit_bindings = [(index, binding) for index, binding in enumerate(plan.bindings) if not binding.is_default]
        if any(binding.is_default for binding in plan.bindings):
            raise CodegenError("immediate lambda defaults require a declaration-owned helper")
        binding_effects = [self._call_binding_has_effect(plan, binding) for binding in plan.bindings]
        projection_requests = [ProjectionStorageRequest(binding.source) for _index, binding in explicit_bindings]
        source_flow = provenance.plan_evaluation(request.source for request in projection_requests)
        projection_storage = self._projection_storage_by_source(
            projection_requests,
            provenance,
            call=plan.source,
            flow_entries=source_flow.entries,
        )
        prepared_arguments = []
        for binding_index, binding in explicit_bindings:
            parameter = self._bound_parameter(plan, binding.parameter_index)
            entry = source_flow.entries.get(id(binding.source), source_flow.incoming)
            with provenance.at_flow(entry):
                if parameter is None:
                    argument_type = self._types.resolve_active_type(self._session.type_of(binding.source))
                    owned = self._ownership.lowered_result_is_owned(binding.source, provenance=provenance)
                else:
                    preparation = self._calls.plan_value(binding.source, parameter.type, provenance)
                    argument_type = preparation.effective_type
                    owned = preparation.owned
            prepared_arguments.append(
                (
                    binding_index,
                    binding.source,
                    None,
                    argument_type,
                    owned,
                    bool(parameter is not None and parameter.keep and self._values.is_managed(argument_type)),
                    bool(parameter is not None and parameter.transferred and owned),
                )
            )
        rows = self._expand_projection_rows(prepared_arguments, projection_storage)
        argument_nodes = [row[1] for row in rows]
        argument_types = [row[3] for row in rows]
        argument_owned = [row[4] for row in rows]
        argument_effects = [
            binding_effects[key] if isinstance(key, int) else self._operand_order.has_effect(argument)
            for key, argument, *_rest in rows
        ]
        argument_pins = self._operand_order.source_order_pin_flags(
            argument_nodes,
            argument_types,
            argument_owned,
            effects=argument_effects,
        )
        argument_values = {}
        source_types = {}
        fact_types = {id(source): type_expr for _key, source, _value, type_expr, *_rest in rows}
        for index, row in enumerate(rows):
            key, argument, value, argument_type, owned, keep, transferred = row
            override_types = {entry: fact_types[entry] for entry in evaluation.values if entry in fact_types}
            if argument_type is None:
                self._ownership.reject_opaque_ordering(argument, "immediate lambda call")
            if isinstance(key, ProjectionDependencyKey):
                with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                    value = self.lower_expr(argument, provenance)
            elif value is None:
                binding = plan.bindings[key]
                parameter = self._bound_parameter(plan, binding.parameter_index)
                with self._session.operand_scope(evaluation.values, override_types, evaluation.ownership):
                    if parameter is None:
                        value = self.lower_expr(argument, provenance)
                    else:
                        prepared = self.prepare_value(argument, parameter.type, provenance)
                        value = prepared.value
                        argument_type = prepared.effective_type
                        owned = prepared.owned
            assert value is not None
            self._call_boundary.append(
                evaluation,
                CallOperand(
                    node=argument,
                    type_expr=argument_type,
                    c_type=self._operand_order.operand_c_type(argument, argument_type),
                    keep=keep,
                    pin=argument_pins[index],
                    owned=owned,
                    transferred=transferred,
                    lowered=value,
                ),
            )
            if isinstance(key, int):
                argument_values[key] = evaluation.values[id(argument)]
                source_types[key] = argument_type
        arguments = self._abi_call_arguments(plan, argument_values, source_types)
        if environment is not None:
            arguments.append(
                IRCast(
                    target_type=CType(text="void*"),
                    expr=IRAddressOf(expr=environment),
                )
            )
        call = IRCall(callee=function.name, args=arguments)
        result_type = plan.result_type
        result_owned = self._ownership.source_call_owns_result(
            plan.source,
            provenance,
            call_effect,
            result_type=result_type,
        )
        return self._call_boundary.materialize(
            evaluation,
            call,
            CallResultPlan(
                c_type=self._types.render(result_type) if result_type is not None else None,
                type_expr=result_type,
                opaque=result_type is None,
                source_site=plan.source,
                promote=bool(self._values.is_managed(result_type) and not result_owned),
                owned=result_owned,
            ),
        )

    def _declare_deferred_lambda(
        self,
        node: LambdaExpr,
        function_name: str,
        provenance: CallableProvenance,
    ) -> None:
        if any(declaration.name == function_name for declaration in self._session.module.function_decls):
            return
        parameters = [provenance.lower_source_param(parameter) for parameter in node.params]
        if node.captures:
            parameters.append(IRParam(c_type=CType(text="void*"), name="__btrc_env"))
        function_type = self._session.type_of(node)
        return_type = (
            function_type.generic_args[0]
            if function_type is not None
            and function_type.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and function_type.generic_args
            else node.return_type
        )
        self._session.module.function_decls.append(
            IRFunctionDecl(
                name=function_name,
                return_type=CType(text=self._types.render(return_type) if return_type is not None else "void"),
                params=parameters,
                is_static=True,
            )
        )

    def string_array_extent(self, initializer) -> IRLiteral | None:
        """The extent of an unsized char array a string constant initializes.

        It is the decoded bytes plus the terminator, so every unit that
        declares the array sees a complete type (C11 6.7.9p22).
        """
        if not isinstance(initializer, STRING_CONSTANT_NODES):
            return None
        decoded = self._analyzed.source_macros.string_constant(initializer)
        return None if decoded is None else IRLiteral(text=str(len(decoded) + 1))

    def lower_static_initializer(
        self,
        node,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Recursively lower a static initializer through typed plans."""
        materialization, _ = self._plan_static_initializer(node, provenance)
        return self._materialize_static_initializer(
            materialization,
            provenance,
            constant_expression=True,
        )

    def prepare_static_initializer(
        self,
        node,
        target_type: TypeExpr,
        provenance: CallableProvenance,
    ) -> PreparedStaticInitializer:
        """Stabilize side-effectful scalar leaves before a C array declaration."""
        materialization, leaf_plans = self._plan_static_initializer(
            node,
            provenance,
            target_type=target_type,
        )
        leaves = tuple(leaf for leaf, _target in leaf_plans)
        prepared = self._prepare_operand_evaluation(
            leaves,
            provenance,
            operand_targets=tuple(target for _leaf, target in leaf_plans),
            force=self._operand_order.operands_require_order(leaves),
            opaque_context="aggregate initializer",
        )
        canonical_target = self._types.canonical_type(target_type)
        constant_expression = bool(canonical_target and canonical_target.is_static)
        if prepared is None:
            return PreparedStaticInitializer(
                before=(),
                value=self._materialize_static_initializer(
                    materialization,
                    provenance,
                    constant_expression=constant_expression,
                ),
                after=(),
            )
        evaluation, fact_types = prepared
        with self._session.operand_scope(evaluation.values, fact_types, evaluation.ownership):
            value = self._materialize_static_initializer(
                materialization,
                provenance,
                constant_expression=constant_expression,
            )
        before = (
            *evaluation.declarations,
            *(IRExprStmt(expr=expression) for expression in evaluation.before_value),
        )
        after = tuple(IRExprStmt(expr=expression) for expression in evaluation.suffix)
        return PreparedStaticInitializer(before=before, value=value, after=after)

    def _plan_static_initializer(
        self,
        node,
        provenance: CallableProvenance,
        *,
        target_type: TypeExpr | None = None,
    ) -> tuple[StaticInitializerMaterialization, tuple[tuple[object, TypeExpr | None], ...]]:
        """Resolve one recursive initializer tree and its ordered scalar leaves."""
        plan = self._collections.plan_static(node, provenance, target_type)
        if plan is None:
            return StaticInitializerMaterialization(source=node, plan=None, target_type=target_type), (
                (node, target_type),
            )
        source_elements = plan.elements if plan.elements is not None else node.elements
        child_targets: tuple[TypeExpr | None, ...]
        if plan.element_types is not None:
            child_targets = plan.element_types
        else:
            canonical_target = self._types.canonical_type(target_type)
            if canonical_target is not None and canonical_target.is_array:
                element_target = TypeSystem.strip_outer_storage(canonical_target, array=True)
                child_targets = (element_target,) * len(source_elements)
            elif self._types.gpu_values.value_type(canonical_target) is not None:
                child_targets = tuple(
                    self._types.gpu_values.element_expected_type(canonical_target, index)
                    for index in range(len(source_elements))
                )
            else:
                child_targets = (None,) * len(source_elements)
        child_flow = provenance.plan_evaluation(source_elements)
        children = []
        for index, element in enumerate(source_elements):
            entry = child_flow.entries.get(id(element), child_flow.incoming)
            with provenance.at_flow(entry):
                children.append(
                    self._plan_static_initializer(
                        element,
                        provenance,
                        target_type=child_targets[index],
                    )
                )
        return (
            StaticInitializerMaterialization(
                source=node,
                plan=plan,
                elements=tuple(child for child, _leaf_plans in children),
            ),
            tuple(leaf_plan for _child, leaf_plans in children for leaf_plan in leaf_plans),
        )

    def _materialize_static_initializer(
        self,
        materialization: StaticInitializerMaterialization,
        provenance: CallableProvenance,
        *,
        constant_expression: bool,
    ) -> IRExpr:
        """Build declaration-only initializer IR from stabilized scalar leaves."""
        if materialization.plan is None:
            if constant_expression:
                return self._materialize_static_scalar(materialization.source, provenance)
            if (
                materialization.target_type is not None
                and id(materialization.source) not in self._session.owning_overrides
            ):
                return self.prepare_value(materialization.source, materialization.target_type, provenance).value
            return self.lower_expr(materialization.source, provenance)
        return self._collections.materialize_static(
            materialization.plan,
            [
                self._materialize_static_initializer(
                    element,
                    provenance,
                    constant_expression=constant_expression,
                )
                for element in materialization.elements
            ],
        )

    def _materialize_static_scalar(
        self,
        node,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Preserve analyzer-approved C constant expressions as structured IR."""
        if isinstance(node, BinaryExpr):
            left = self._materialize_static_scalar(node.left, provenance)
            right = self._materialize_static_scalar(node.right, provenance)
            left_type = self._types.canonical_type(self._session.type_of(node.left))
            right_type = self._types.canonical_type(self._session.type_of(node.right))
            numeric = bool(
                TypeSystem.is_numeric_type(left_type, self._analyzed.enum_table)
                and TypeSystem.is_numeric_type(right_type, self._analyzed.enum_table)
            )
            if numeric and node.op in {"==", "!=", "<", ">", "<=", ">="}:
                return self._types.lower_numeric_comparison(
                    node.op,
                    left,
                    right,
                    left_type,
                    right_type,
                )
            if numeric and node.op in {"+", "-", "*", "/", "%"}:
                return self._types.lower_numeric_operation(
                    node.op,
                    left,
                    right,
                    left_type,
                    right_type,
                )
            return IRBinOp(left=left, op=node.op, right=right)
        if isinstance(node, UnaryExpr):
            operand = self._materialize_static_scalar(node.operand, provenance)
            if node.op == "&":
                return IRAddressOf(expr=operand, source_expression=True)
            if node.op == "*":
                return IRDeref(expr=operand)
            return IRUnaryOp(op=node.op, operand=operand, prefix=node.prefix)
        if isinstance(node, CastExpr):
            checked = self._native_checked_cast(node)
            if checked is not None:
                return self._lower_native_checked_cast(node, provenance, checked)
            if self._is_interface_query(node):
                return self._lower_interface_query(node, provenance)
            return IRCast(
                target_type=CType(text=self._cast_target_type(node.target_type)),
                expr=self._materialize_static_scalar(node.expr, provenance),
            )
        if isinstance(node, TernaryExpr):
            return self._types.lower_typed_ternary(
                self._materialize_static_scalar(node.condition, provenance),
                self._materialize_static_scalar(node.true_expr, provenance),
                self._materialize_static_scalar(node.false_expr, provenance),
                self._session.type_of(node.true_expr),
                self._session.type_of(node.false_expr),
                self._session.type_of(node),
            )
        if isinstance(node, SizeofExpr):
            return self._materialize_static_sizeof(node, provenance)
        if isinstance(node, IndexExpr):
            return self._storage.materialize_index_target(
                self._materialize_static_scalar(node.obj, provenance),
                self._materialize_static_scalar(node.index, provenance),
                self._session.type_of(node.obj),
            )
        if isinstance(node, FieldAccessExpr):
            return self._materialize_static_field_access(node, provenance)
        return self.lower_expr(node, provenance)

    def _materialize_static_sizeof(
        self,
        node: SizeofExpr,
        provenance: CallableProvenance,
    ) -> IRExpr:
        value = self._sizeof_value_operand(node)
        if value is not None:
            measured = self._sizeof_global(value.name, provenance)
            if measured is not None:
                return measured
            self._session.unevaluated_depth += 1
            try:
                return IRSizeof(operand=self._materialize_static_scalar(value, provenance))
            finally:
                self._session.unevaluated_depth -= 1
        if isinstance(node.operand, SizeofType):
            return IRSizeof(operand=CType(text=self._types.render(node.operand.type)))
        if isinstance(node.operand, SizeofExprOp):
            expression = node.operand.expr
            expression_type = self._session.type_of(expression)
            canonical_type = self._types.canonical_type(expression_type) if expression_type is not None else None
            if (
                expression_type is not None
                and (not expression_type.is_array)
                and not (canonical_type is not None and canonical_type.is_array)
                and (not isinstance(expression, STRING_CONSTANT_NODES))
            ):
                return self._sizeof_type_with_locals(self._types.render(expression_type), expression, provenance)
            return IRSizeof(operand=self._materialize_static_scalar(expression, provenance))
        return IRSizeof(operand=CType(text="void"))

    def _materialize_static_field_access(
        self,
        node: FieldAccessExpr,
        provenance: CallableProvenance,
    ) -> IRExpr:
        if isinstance(node.obj, GenericTypeRef):
            owner_type = self._types.resolve_active_type(node.obj.type)
            class_info = self._analyzed.class_table.get(owner_type.base) if owner_type is not None else None
            if class_info is not None and node.field in class_info.static_fields:
                prefix = (
                    self._type_identity.specialization_symbol(owner_type.base, owner_type.generic_args)
                    if owner_type.generic_args and class_info.generic_params
                    else owner_type.base
                )
                return IRVar(name=f"{prefix}_{node.field}")
        if isinstance(node.obj, Identifier) and not self._session.local_is_declared(node.obj.name):
            if node.obj.name in self._analyzed.enum_table and node.field in self._analyzed.enum_table[node.obj.name]:
                return IRVar(name=f"{node.obj.name}_{node.field}")
            if node.obj.name in self._analyzed.rich_enum_table:
                return IRVar(name=f"{node.obj.name}_{node.field}_TAG")
            class_info = self._analyzed.class_table.get(node.obj.name)
            if class_info is not None and node.field in class_info.static_fields:
                return IRVar(name=f"{node.obj.name}_{node.field}")
        obj = self._materialize_static_scalar(node.obj, provenance)
        field = IRFieldAccess(
            obj=obj,
            field=provenance.source_field_c_name(node.obj, node.field),
            arrow=self.receiver_uses_arrow(self._session.type_of(node.obj), explicit=node.arrow),
        )
        return field.record_array_projection(self._session.type_of(node))

    def _cast_target_type(self, target) -> str:
        target_type = self._types.render(target)
        reference_types = {*self._analyzed.class_table, *self._analyzed.interface_table}
        if target.base in reference_types and not target_type.endswith("*"):
            target_type += "*"
        return target_type

    def _is_interface_query(self, node: CastExpr) -> bool:
        source = self._types.canonical_type(self._session.type_of(node.expr))
        target = self._types.canonical_type(node.target_type)
        return bool(
            source
            and target
            and source.base in self._analyzed.interface_table
            and target.base in self._analyzed.interface_table
            and target.is_nullable
        )

    def _native_checked_cast(self, node: CastExpr) -> tuple[str, TypeExpr, tuple[IRExpr, ...]] | None:
        """The generated helper, its argument type and extra arguments when `node` is an M3 checked conversion.

        A Core Foundation resource passes its declared query type; an
        Objective-C object passes through the target's opaque pointer, whose
        retain and release adapters are class-agnostic ARC bridges. A COM
        interface asks its own table's QueryInterface for the target's IID.
        """
        target = self._types.canonical_type(node.target_type)
        source = self._types.canonical_type(self._session.type_of(node.expr))
        query = TypeSystem.native_resource_query_type(self._analyzed.class_table, target, source)
        if query and self._analyzed.class_table[target.base].native_iid:
            return (
                f"__btrc_com_{source.base}_query",
                TypeExpr(base=source.base, is_nullable=True, pointer_depth=1),
                (IRAddressOf(IRVar(self._analyzed.class_table[target.base].native_iid)),),
            )
        if query:
            return f"__btrc_native_{target.base}_try_cast", TypeExpr(base=query, is_nullable=True, pointer_depth=1), ()
        if TypeSystem.native_objective_c_downcast(self._analyzed.class_table, target, source):
            return (
                f"__btrc_objc_{target.base}_try_cast",
                TypeExpr(base=target.base, is_nullable=True, pointer_depth=1),
                (),
            )
        return None

    def _lower_native_checked_cast(
        self, node: CastExpr, provenance: CallableProvenance, checked: tuple[str, TypeExpr, tuple[IRExpr, ...]]
    ) -> IRExpr:
        target = self._types.canonical_type(node.target_type)
        helper, argument_type, extra = checked
        prepared = self._prepare_operand_evaluation((node.expr,), provenance, operand_targets=(None,), force=True)
        if prepared is None:
            return IRCast(CType(self._cast_target_type(target)), self.lower_expr(node.expr, provenance))
        evaluation, fact_types = prepared
        with self._session.operand_scope(evaluation.values, fact_types, evaluation.ownership):
            receiver = self.lower_expr(node.expr, provenance)
        argument = IRCast(CType(self._types.render(argument_type)), receiver)
        result = IRCall(helper, [argument, *extra])
        if extra:
            # A COM query answers the target's IID with an untyped interface pointer.
            self._cleanup_scope.record_value_type(result, "void*")
            result = IRCast(CType(self._cast_target_type(target)), result)
        return self._call_boundary.materialize(
            evaluation, result, CallResultPlan(c_type=self._cast_target_type(target), type_expr=target, owned=True)
        )

    def _lower_interface_query(self, node: CastExpr, provenance: CallableProvenance) -> IRExpr:
        target = self._types.canonical_type(node.target_type)
        prepared = self._prepare_operand_evaluation((node.expr,), provenance, operand_targets=(None,), force=True)
        if prepared is None:
            return IRCast(
                target_type=CType(text=self._cast_target_type(target)), expr=self.lower_expr(node.expr, provenance)
            )
        evaluation, fact_types = prepared
        with self._session.operand_scope(evaluation.values, fact_types, evaluation.ownership):
            receiver = self.lower_expr(node.expr, provenance)
        lookup = IRCall(
            callee="__btrc_interface_try_methods",
            args=[receiver, IRLiteral(text=f'"{target.base}"')],
            helper_ref="__btrc_interface_try_methods",
        )
        result = IRCast(
            target_type=CType(text=self._cast_target_type(target)),
            expr=IRTernary(condition=lookup, true_expr=receiver, false_expr=IRLiteral(text="NULL")),
        )
        owned = self._ownership.owns_result(node.expr, provenance=provenance)
        return self._call_boundary.materialize(
            evaluation,
            result,
            CallResultPlan(c_type=self._cast_target_type(target), type_expr=target, promote=owned, owned=owned),
        )

    def prepare_value(
        self,
        node,
        target_type,
        provenance: CallableProvenance,
    ):
        """Lower and materialize one target-directed value plan."""
        with self.hosted_result_request(node, target_type, provenance) as plan:
            contextual_type = (
                plan.target_type
                if plan.source_type is None
                and plan.target_type is not None
                and isinstance(node, (BraceInitializer, ListLiteral, MapLiteral, TupleLiteral))
                else None
            )
            with self._session.operand_scope(
                {},
                {id(node): contextual_type} if contextual_type is not None else None,
            ):
                lowered = self.lower_expr(
                    node,
                    provenance,
                )
        return self.materialize_prepared_value(
            plan,
            lowered,
        )

    def resolved_expression_type(self, node) -> TypeExpr | None:
        """Return the exact lowering-time type for one expression.

        Call targets own the fallback for generic-body calls whose AST node has
        no globally memoizable analyzer type.
        """
        if isinstance(node, CallExpr):
            return self._calls.plan(node).result_type
        type_expr = self._session.type_of(node)
        if isinstance(node, NewExpr):
            type_expr = type_expr or node.type
        if isinstance(node, TernaryExpr) and (type_expr is None or type_expr.base == "null"):
            type_expr = self._types.conditional_result_type(
                self.resolved_expression_type(node.true_expr),
                self.resolved_expression_type(node.false_expr),
            )
        if isinstance(node, BinaryExpr) and node.op == "??" and (type_expr is None or type_expr.base == "null"):
            left_type = self.resolved_expression_type(node.left)
            right_type = self.resolved_expression_type(node.right)
            type_expr = right_type if left_type is not None and left_type.base == "null" else left_type or right_type
        return self._types.resolve_active_type(self._default_arguments.resolve_type(type_expr))

    def prepare_lowered_value(
        self,
        node,
        target_type,
        lowered: IRExpr,
        provenance: CallableProvenance,
    ):
        """Materialize a value whose ordinary expression traversal is complete."""
        plan = self._calls.plan_value(node, target_type, provenance)
        return self.materialize_prepared_value(
            plan,
            lowered,
        )

    @contextmanager
    def hosted_result_request(self, node, target_type, provenance: CallableProvenance):
        """Record one target-directed hosted conversion while ``node`` lowers.

        A hosted ``char*`` result must be adopted or copied inside the call's own
        operand boundary, before any owned operand it aliases is released. The
        request tells that boundary which conversion the consumer needs.
        """

        plan = self._calls.plan_value(node, target_type, provenance)
        requests = self._session.hosted_result_conversion_requests
        key = id(node)
        missing = object()
        previous = requests.get(key, missing)
        if plan.hosted_mode is not None:
            requests[key] = (plan.hosted_mode, plan.target_type)
        try:
            yield plan
        finally:
            if plan.hosted_mode is not None:
                if previous is missing:
                    requests.pop(key, None)
                else:
                    requests[key] = previous

    def materialize_prepared_value(
        self,
        plan: ValuePreparationPlan,
        lowered: IRExpr,
    ):
        """Apply a resolved conversion plan to explicit source IR."""
        if not plan.string_conversion:
            return self._calls.materialize_value(plan, lowered)
        operand = CallOperand(
            node=plan.source,
            type_expr=plan.source_type,
            c_type=self._types.render(plan.source_type),
            owned=plan.lowered_owned,
            lowered=lowered,
        )
        evaluation = self._call_boundary.evaluate([operand])
        converted_call = self._calls.materialize_string_conversion(plan, evaluation.values[id(plan.source)])
        string_type = TypeExpr(base="string")
        converted = self._call_boundary.materialize(
            evaluation,
            converted_call,
            CallResultPlan(
                c_type=self._types.render(string_type),
                type_expr=string_type,
                owned=True,
            ),
        )
        return self._calls.materialize_value(plan, lowered, converted=converted)

    def constructor_cleanup_guard(self, self_declaration: IRVarDecl):
        """Return registration/discard statements around a throwing init call.

        Under error returns the partially constructed object is a slot of the
        allocating function instead, released by the pad of the guard after
        the init call, so nothing is registered.
        """
        return ([], [])

    @staticmethod
    def unsupported_node(phase: str, node) -> CodegenError:
        return CodegenError(f"unsupported {phase} node: {type(node).__name__}")

    CALL_NESTING_LIMIT = 128
    # Nested call depth past which operands lower deepest first, one level at a time.

    def _lower_call_with_depth_guard(self, node: CallExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower a call; a deeply nested one lowers its operand calls iteratively first.

        Each operand call is lowered before the call that consumes it, in the
        order the recursive descent would reach them, and parked for that
        consumer to take. The consumer then runs its ordinary path, so the C is
        the same as the recursive path's while stack use stays flat.
        """
        parked = self._prelowered_calls.pop(id(node), None)
        if parked is not None:
            return parked
        nested = self._deep_call_operands(node)
        if not nested:
            return self._lower_call_expression(node, provenance)
        try:
            for operand in nested:
                self._prelowered_calls[id(operand)] = self.lower_expr(operand, provenance)
            return self._lower_call_expression(node, provenance)
        finally:
            for operand in nested:
                self._prelowered_calls.pop(id(operand), None)

    def _deep_call_operands(self, root: CallExpr) -> list[CallExpr]:
        """The calls below ``root`` along first operands, deepest first, when nesting is deep.

        The first operand is the only one whose lowering precedes every
        temporary its consumer allocates, so lowering it ahead of time keeps
        the temporaries' numbering. Later operands still lower in place.
        """
        chain: list[CallExpr] = []
        current = self._first_operand_call(root)
        while current is not None and id(current) not in self._prelowered_calls:
            chain.append(current)
            current = self._first_operand_call(current)
        if len(chain) <= self.CALL_NESTING_LIMIT:
            return []
        chain.reverse()
        return chain

    def _first_operand_call(self, call: CallExpr) -> CallExpr | None:
        callee = call.callee
        if isinstance(callee, FieldAccessExpr):
            if callee.optional or self._concurrency.plan_sync_method(self._session.type_of(callee.obj), callee.field):
                return None
            if not isinstance(callee.obj, CallExpr):
                return None
        elif not call.args or not isinstance(call.args[0], CallExpr):
            return None
        plan = self._calls.plan(call)
        if plan.dispatch not in {CallDispatch.DIRECT, CallDispatch.STRING_HELPER}:
            return None
        if plan.receiver is not None:
            first = plan.receiver
        elif plan.bindings and not plan.bindings[0].is_default:
            first = plan.bindings[0].source
        else:
            return None
        return first if isinstance(first, CallExpr) else None

    def _lower_call_expression(self, node: CallExpr, provenance: CallableProvenance) -> IRExpr:
        if isinstance(node.callee, FieldAccessExpr):
            receiver_type = self._session.type_of(node.callee.obj)
            synchronization = self._concurrency.plan_sync_method(
                receiver_type,
                node.callee.field,
            )
            if synchronization is not None:
                if synchronization.receiver_type.base == "Mutex" and synchronization.method_name in {"get", "set"}:
                    sequenced = self._sequence_operands(
                        [node.callee.obj, *node.args],
                        provenance,
                        materialization=SyncMethodMaterialization(
                            plan=synchronization,
                            receiver=node.callee.obj,
                            arguments=tuple(node.args),
                            argument_targets=tuple(
                                synchronization.receiver_type.generic_args[0] if index == 0 else None
                                for index, _argument in enumerate(node.args)
                            )
                            if synchronization.method_name == "set"
                            else tuple(None for _argument in node.args),
                        ),
                        result_type=self._session.type_of(node),
                        result_owned=self._ownership.owns_result(
                            node,
                            provenance=provenance,
                        ),
                        force=True,
                    )
                    if sequenced is not None:
                        return sequenced
                receiver = self.lower_expr(
                    node.callee.obj,
                    provenance,
                )
                arguments = [
                    self.lower_expr(
                        argument,
                        provenance,
                    )
                    for argument in node.args
                ]
                return self._concurrency.materialize_sync_method(
                    synchronization,
                    receiver,
                    arguments,
                )
        if isinstance(node.callee, FieldAccessExpr) and node.callee.optional:
            return self.lower_optional_method_call(
                node,
                provenance,
            )
        return self.lower_call_plan(
            self._calls.plan(node),
            provenance,
        )

    def lower_expr(self, node, provenance: CallableProvenance) -> IRExpr:
        """Lower an AST expression node to an IRExpr."""
        if node is None:
            return IRLiteral(text="0")
        if self is not None:
            override = self._session.owning_overrides.get(id(node))
            if override is not None:
                return override
        if isinstance(node, IntLiteral):
            return IRLiteral(text=self._types.format_c_integer_literal(node.raw, node.value))
        if isinstance(node, FloatLiteral):
            return IRLiteral(text=node.raw or str(node.value))
        if isinstance(node, StringLiteral):
            return IRLiteral(text=node.value)
        if isinstance(node, StringConcat):
            # The C compiler concatenates the pieces itself (translation phase
            # 6), so each keeps its own spelling; a name piece is the source
            # macro, emitted beside its #define.
            return IRLiteral(
                text=" ".join(part.value if isinstance(part, StringLiteral) else part.name for part in node.parts)
            )
        if isinstance(node, CharLiteral):
            return IRLiteral(text=node.value)
        if isinstance(node, BoolLiteral):
            return IRLiteral(text="true" if node.value else "false")
        if isinstance(node, NullLiteral):
            return IRLiteral(text="NULL")
        if isinstance(node, Identifier):
            return self._lower_identifier(
                node,
                provenance,
            )
        if isinstance(node, SelfExpr):
            return IRVar(name="self")
        if isinstance(node, SuperExpr):
            parent_type = self._session.type_of(node)
            if parent_type is None:
                raise CodegenError("unresolved super expression")
            return IRCast(target_type=CType(text=self._types.render(parent_type)), expr=IRVar(name="self"))
        if isinstance(node, BinaryExpr):
            return self._lower_binary(
                node,
                provenance,
            )
        if isinstance(node, UnaryExpr):
            return self._lower_unary(
                node,
                provenance,
            )
        if isinstance(node, CallExpr):
            return self._lower_call_with_depth_guard(node, provenance)
        if isinstance(node, FieldAccessExpr):
            return self._lower_field_access(
                node,
                provenance,
            )
        if isinstance(node, IndexExpr):
            return self._lower_index(
                node,
                provenance,
            )
        if isinstance(node, AssignExpr):
            result = self._lower_assignment(node, provenance)
            provenance.rebind_assignment(node)
            return result
        if isinstance(node, CastExpr):
            self._callable_boundaries.reject_nonportable_callable_cast(node, provenance)
            checked = self._native_checked_cast(node)
            if checked is not None:
                return self._lower_native_checked_cast(node, provenance, checked)
            if self._is_interface_query(node):
                return self._lower_interface_query(node, provenance)
            operand = self.lower_expr(
                node.expr,
                provenance,
            )
            source_type = self._session.type_of(node.expr)
            if self._types.gpu_values.is_storage(node.target_type):
                stored = self._types.gpu_values.convert(operand, source_type, node.target_type)
                return stored if stored is not None else operand
            return IRCast(
                target_type=CType(text=self._cast_target_type(node.target_type)),
                expr=self._types.gpu_values.read(operand, source_type),
            )
        if isinstance(node, SizeofExpr):
            return self._lower_sizeof(
                node,
                provenance,
            )
        if isinstance(node, CommaExpr):
            # C's comma operator in a for header: each operand in order,
            # lowered exactly as that header position lowers one expression.
            # Both header positions discard the value, so every operand is
            # cast to void.
            return IRCommaExpr(
                expressions=[
                    IRCast(target_type=CType(text="void"), expr=self.lower_expr(element, provenance))
                    for element in node.elements
                ]
            )
        if isinstance(node, TernaryExpr):
            owns_result = self._ownership.owns_result(node, provenance=provenance)
            branch_ownership = self._ownership.conditional_branch_ownership(node, provenance) if owns_result else ()
            condition = self._store_assignments_read_by_arms(
                node,
                self.lower_expr(
                    node.condition,
                    provenance,
                ),
            )
            with provenance.isolated_flow() as true_isolation:
                true_expr = self.lower_expr(
                    node.true_expr,
                    provenance,
                )
            with provenance.isolated_flow() as false_isolation:
                false_expr = self.lower_expr(
                    node.false_expr,
                    provenance,
                )
            assert true_isolation.outgoing is not None
            assert false_isolation.outgoing is not None
            provenance.join_flows(true_isolation.outgoing, false_isolation.outgoing)
            if owns_result:
                true_expr = self._ownership.normalize_branch(
                    node.true_expr,
                    true_expr,
                    provenance,
                    source_owned=branch_ownership[0],
                )
                false_expr = self._ownership.normalize_branch(
                    node.false_expr,
                    false_expr,
                    provenance,
                    source_owned=branch_ownership[1],
                )
            result_type = self.resolved_expression_type(node)
            ternary = self._types.lower_typed_ternary(
                condition,
                true_expr,
                false_expr,
                self._session.type_of(node.true_expr),
                self._session.type_of(node.false_expr),
                result_type,
            )
            self._record_value_type(ternary, result_type)
            return ternary
        if isinstance(node, NewExpr):
            instance_type = self._types.resolve_active_type(self._default_arguments.resolve_type(node.type))
            if instance_type is None:
                raise CodegenError("unresolved constructor type")
            return self.lower_call_plan(
                self._calls.plan_new(node, instance_type),
                provenance,
            )
        if isinstance(node, ListLiteral):
            return self._lower_collection_literal(node, provenance)
        if isinstance(node, MapLiteral):
            return self._lower_collection_literal(node, provenance)
        if isinstance(node, FStringLiteral):
            return self.lower_fstring(
                node,
                provenance,
            )
        if isinstance(node, LambdaExpr):
            lambda_id = self._session.fresh_lambda_id()
            function_name = f"__btrc_lambda_{lambda_id}"
            capture_abis = tuple((capture, provenance.return_abi_for_name(capture.name)) for capture in node.captures)
            captured_array_names = frozenset(
                capture.name
                for capture in node.captures
                if self._storage.captured_array_length(
                    capture.name,
                    capture.type,
                    self._ownership.source_binding_c_name(capture.name, provenance),
                )
                is not None
            )
            self._session.pending_lambdas.append(
                LambdaPlan(
                    node,
                    function_name,
                    capture_abis,
                    captured_array_names,
                    self._session.active_specialization,
                    self._session.current_class,
                    self._session.current_class_name,
                )
            )
            self._declare_deferred_lambda(node, function_name, provenance)
            # A capturing lambda has an environment and is no bare function
            # pointer; only one without captures can reach foreign code.
            if node.captures:
                return IRFunctionRef(name=function_name)
            return IRFunctionRef(name=self._cleanup_scope.foreign_entry(function_name))
        if isinstance(node, TupleLiteral):
            return self._lower_aggregate(
                self._collections.plan_tuple(node, provenance),
                node.elements,
                provenance,
            )
        if isinstance(node, SpawnExpr):
            lowered_function = (
                None
                if isinstance(node.fn, LambdaExpr)
                else self.lower_expr(
                    node.fn,
                    provenance,
                )
            )
            return self._concurrency.lower_spawn(
                node,
                lowered_function=lowered_function,
                provenance=provenance,
            )
        if isinstance(node, BraceInitializer):
            return self._lower_aggregate(
                self._collections.plan_brace(node, provenance),
                node.elements,
                provenance,
            )
        raise ExpressionLowerer.unsupported_node("expression", node)

    def _lower_identifier(self, node: Identifier, provenance: CallableProvenance) -> IRExpr:
        """Lower an identifier, handling enum values."""
        name = node.name
        specialization = self._session.active_specialization
        if specialization is not None:
            vg_literal = specialization.substitution.lookup_value_literal(name)
            if vg_literal is not None:
                return IRLiteral(text=vg_literal)
        predefined = self._default_arguments.predefined_identifier(node)
        if predefined is not None:
            self._session.consult_source(self._default_arguments.positioned_source(node))
            return IRLiteral(text=predefined)
        if self._session.local_is_declared(name):
            c_name = self._ownership.source_binding_c_name(name, provenance)
            if self._ownership.is_weak_binding(name, provenance):
                return self._lower_weak_slot_load(IRVar(name=c_name), self.resolved_expression_type(node))
            return self._source_identifier_var(node, c_name)
        if name in self._analyzed.weak_globals:
            return self._lower_weak_slot_load(IRVar(name=name), self.resolved_expression_type(node))
        if name in self._analyzed.native_owned_globals:
            prefix = "__btrc_objc_read_" if name in self._objective_c_globals else "__btrc_native_read_"
            call = IRCall(callee=prefix + name, args=[])
            self._cleanup_scope.record_value_type(call, self._types.render(self._analyzed.global_var_types[name]))
            return call
        if name in self._objective_c_globals:
            address = IRCall(callee=f"__btrc_objc_address_{name}", args=[])
            self._cleanup_scope.record_value_type(
                address, self._types.render(self._analyzed.global_var_types[name]) + "*"
            )
            return IRDeref(expr=address)
        if name in self._source_visible_helpers and (not self._session.local_is_declared(name)):
            self._session.require_helper(name)
            return IRFunctionRef(name=name)
        enum_members = self._session.enum_lowering_members
        if name in enum_members:
            owner = self._session.enum_lowering_owner
            prefix = f"{owner}_" if owner else ""
            return IRVar(name=f"{prefix}{name}")
        for enum_name, values in self._analyzed.enum_table.items():
            if name in values:
                prefix = f"{enum_name}_" if enum_name else ""
                return IRVar(name=f"{prefix}{name}")
        shader = self._gpu.entry_value(node)
        if shader is not None:
            return shader
        if name in self._analyzed.function_table and (not self._session.local_is_declared(name)):
            return IRFunctionRef(name=self._cleanup_scope.foreign_entry(provenance.source_function_c_name(name)))
        constant = self._folded_native_constants.get(name)
        if constant is not None:
            return IRCast(
                target_type=CType(text=self._types.render(replace(constant.type, is_const=False))),
                expr=IRLiteral(text=constant.initializer.raw),
            )
        return self._source_identifier_var(node, name)

    def _source_identifier_var(self, node, c_name):
        return IRVar(name=c_name).record_array_value(self._session.type_of(node))

    def _sizeof_value_operand(self, node: SizeofExpr) -> Identifier | None:
        """The object ``sizeof(name)`` measures when ``name`` is a binding, not a type."""
        if not isinstance(node.operand, SizeofType):
            return None
        name = TypeIdentity.ordinary_identifier(node.operand.type)
        if name is None:
            return None
        if not self._session.local_is_declared(name):
            # A global or enum constant hides neither a type parameter of the
            # specialization being lowered nor a declared type, as the analyzer decides.
            active = self._types.resolve_active_type(node.operand.type)
            parameter = active is not None and (active.base != name or active.pointer_depth or active.generic_args)
            is_enum_member = (
                name in self._session.enum_lowering_members
                or sum(1 for values in self._analyzed.enum_table.values() if name in values) == 1
            )
            if (
                (name not in self._analyzed.global_var_types and not is_enum_member)
                or parameter
                or self._analyzed.declares_type_name(name)
            ):
                return None
        return Identifier(name=name, line=node.operand.type.line, col=node.operand.type.col)

    def array_initializer_extent(self, target, initializer) -> IRLiteral:
        return self._collections.array_initializer_extent(target, initializer)

    def _sizeof_global(self, name: str, provenance: CallableProvenance) -> IRExpr | None:
        """Measure a global through its type, an array as element size times extent.

        A global used only inside ``sizeof`` stays unreferenced, as C sees it,
        so it is not an unneeded internal declaration; an array's extent is
        lowered as the declaration lowers it, never copied from source text."""
        binding = None if self._session.local_is_declared(name) else self._analyzed.global_var_types.get(name)
        if binding is None or binding.array_pointer_depth or binding.elements:
            return None
        if not binding.is_array:
            return IRSizeof(operand=CType(text=self._types.render(replace(binding, is_static=False, is_extern=False))))
        if binding.array_size is not None:
            extent = self.lower_expr(binding.array_size, provenance)
        else:
            initializer = self._analyzed.global_initializers.get(name)
            if isinstance(initializer, (BraceInitializer, ListLiteral)):
                extent = self.array_initializer_extent(binding, initializer)
            else:
                extent = self.string_array_extent(initializer)
            if extent is None:
                return None
        element = self._types.render(
            replace(binding, is_array=False, array_size=None, is_static=False, is_extern=False)
        )
        return IRBinOp(
            left=IRSizeof(operand=CType(text=element)),
            op="*",
            right=IRCast(target_type=CType(text="size_t"), expr=extent),
        )

    def _collect_sizeof_local_c_names(
        self,
        node,
        provenance: CallableProvenance,
        shadowed: frozenset[str],
        seen: set[str],
        out: list[str],
    ) -> None:
        """Collect referenced lexical local/parameter C names inside ``sizeof(expr)``
        in source preorder so type-based lowering never triggers ``-Wunused-variable``."""
        if node is None:
            return
        if isinstance(node, Identifier):
            if node.name not in shadowed and self._session.local_is_declared(node.name):
                c_name = self._ownership.source_binding_c_name(node.name, provenance)
                if c_name not in seen:
                    seen.add(c_name)
                    out.append(c_name)
            return
        if isinstance(node, BinaryExpr):
            self._collect_sizeof_local_c_names(node.left, provenance, shadowed, seen, out)
            self._collect_sizeof_local_c_names(node.right, provenance, shadowed, seen, out)
            return
        if isinstance(node, UnaryExpr):
            self._collect_sizeof_local_c_names(node.operand, provenance, shadowed, seen, out)
            return
        if isinstance(node, CallExpr):
            self._collect_sizeof_local_c_names(node.callee, provenance, shadowed, seen, out)
            for arg in node.args:
                self._collect_sizeof_local_c_names(arg, provenance, shadowed, seen, out)
            return
        if isinstance(node, IndexExpr):
            self._collect_sizeof_local_c_names(node.obj, provenance, shadowed, seen, out)
            self._collect_sizeof_local_c_names(node.index, provenance, shadowed, seen, out)
            return
        if isinstance(node, FieldAccessExpr):
            self._collect_sizeof_local_c_names(node.obj, provenance, shadowed, seen, out)
            return
        if isinstance(node, CastExpr):
            self._collect_sizeof_local_c_names(node.expr, provenance, shadowed, seen, out)
            return
        if isinstance(node, SizeofExpr):
            if isinstance(node.operand, SizeofExprOp):
                self._collect_sizeof_local_c_names(node.operand.expr, provenance, shadowed, seen, out)
            elif isinstance(node.operand, SizeofType):
                name = TypeIdentity.ordinary_identifier(node.operand.type)
                if name is not None and name not in shadowed and self._session.local_is_declared(name):
                    c_name = self._ownership.source_binding_c_name(name, provenance)
                    if c_name not in seen:
                        seen.add(c_name)
                        out.append(c_name)
            return
        if isinstance(node, TernaryExpr):
            self._collect_sizeof_local_c_names(node.condition, provenance, shadowed, seen, out)
            self._collect_sizeof_local_c_names(node.true_expr, provenance, shadowed, seen, out)
            self._collect_sizeof_local_c_names(node.false_expr, provenance, shadowed, seen, out)
            return
        if isinstance(node, AssignExpr):
            self._collect_sizeof_local_c_names(node.target, provenance, shadowed, seen, out)
            self._collect_sizeof_local_c_names(node.value, provenance, shadowed, seen, out)
            return
        if isinstance(node, (ListLiteral, BraceInitializer, TupleLiteral, CommaExpr)):
            for element in node.elements:
                self._collect_sizeof_local_c_names(element, provenance, shadowed, seen, out)
            return
        if isinstance(node, MapLiteral):
            for entry in node.entries:
                self._collect_sizeof_local_c_names(entry.key, provenance, shadowed, seen, out)
                self._collect_sizeof_local_c_names(entry.value, provenance, shadowed, seen, out)
            return
        if isinstance(node, FStringLiteral):
            for part in node.parts:
                if isinstance(part, FStringExpr):
                    self._collect_sizeof_local_c_names(part.expression, provenance, shadowed, seen, out)
            return
        if isinstance(node, NewExpr):
            for arg in node.args:
                self._collect_sizeof_local_c_names(arg, provenance, shadowed, seen, out)
            return
        if isinstance(node, SpawnExpr):
            self._collect_sizeof_local_c_names(node.fn, provenance, shadowed, seen, out)
            return
        if isinstance(node, StringConcat):
            for part in node.parts:
                self._collect_sizeof_local_c_names(part, provenance, shadowed, seen, out)
            return
        if isinstance(node, CompoundLiteral):
            self._collect_sizeof_local_c_names(node.initializer, provenance, shadowed, seen, out)
            return

    def _sizeof_type_with_locals(
        self,
        c_type: str,
        expression,
        provenance: CallableProvenance,
    ) -> IRSizeof:
        local_names: list[str] = []
        self._collect_sizeof_local_c_names(expression, provenance, frozenset(), set(), local_names)
        if local_names and c_type != "void":
            items: list[IRExpr] = [
                IRCast(target_type=CType(text="void"), expr=IRVar(name=name)) for name in local_names
            ]
            items.append(IRDeref(expr=IRCast(target_type=CType(text=f"{c_type}*"), expr=IRLiteral(text="0"))))
            return IRSizeof(operand=IRCommaExpr(expressions=items))
        return IRSizeof(operand=CType(text=c_type))

    def _lower_sizeof(self, node: SizeofExpr, provenance: CallableProvenance) -> IRExpr:
        value = self._sizeof_value_operand(node)
        if value is not None:
            measured = self._sizeof_global(value.name, provenance)
            if measured is not None:
                return measured
            self._session.unevaluated_depth += 1
            try:
                return IRSizeof(operand=self.lower_expr(value, provenance))
            finally:
                self._session.unevaluated_depth -= 1
        if isinstance(node.operand, SizeofType):
            return IRSizeof(operand=CType(text=self._types.render(node.operand.type)))
        elif isinstance(node.operand, SizeofExprOp):
            expression = node.operand.expr
            expression_type = self._session.type_of(expression)
            canonical_type = self._types.canonical_type(expression_type) if expression_type is not None else None
            if (
                expression_type is not None
                and (not expression_type.is_array)
                and not (canonical_type is not None and canonical_type.is_array)
                and (not isinstance(expression, STRING_CONSTANT_NODES))
            ):
                return self._sizeof_type_with_locals(self._types.render(expression_type), expression, provenance)
            self._session.unevaluated_depth += 1
            try:
                return IRSizeof(
                    operand=self.lower_expr(
                        expression,
                        provenance,
                    )
                )
            finally:
                self._session.unevaluated_depth -= 1
        return IRSizeof(operand=CType(text="void"))

    def _lower_field_access(self, node: FieldAccessExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower field access, handling optional chaining and special types."""
        shader = self._gpu.entry_value(node)
        if shader is not None:
            return shader
        if isinstance(node.obj, GenericTypeRef):
            return self._lower_field_access_plain(node, provenance)
        if (
            isinstance(node.obj, Identifier)
            and not self._session.local_is_declared(node.obj.name)
            and node.obj.name in self._analyzed.class_table
        ):
            return self._lower_field_access_plain(node, provenance)
        result_type = self._session.type_of(node)
        from src.compiler.python.analyzer.storage import StorageModel

        custom_getter = StorageModel.custom_property_getter(
            self._analyzed.class_table, self._session.type_of(node.obj), node.field
        )
        dependencies = self._ownership.borrowed_projection_owner_operands(node.obj, provenance)
        owned_projection = self._ownership.projection_is_owned_call(node) or self._ownership.is_weak_field_access(node)
        sequenced = self._sequence_operands(
            [*dependencies, node.obj],
            provenance,
            materialization=FieldAccessMaterialization(node),
            result_type=result_type,
            pin_nodes=[node.obj] if custom_getter else [],
            promote_result=bool(self._values.is_managed(result_type) and (not owned_projection)),
            result_owned=bool(self._values.is_managed(result_type) and owned_projection),
        )
        if sequenced is not None:
            return sequenced
        return self._lower_field_access_plain(
            node,
            provenance,
        )

    def _lower_assignment(self, node: AssignExpr, provenance: CallableProvenance) -> IRExpr:
        """Stabilize target owners while preserving the final assignable projection."""
        self._callable_boundaries.reject_assignment(node, provenance)
        storage_plan = self._storage.plan_store(
            node.target,
            node.value,
            operator=node.op,
            provenance=provenance,
        )
        target_nodes = (
            []
            if storage_plan.kind in {StorageKind.STATIC_FIELD, StorageKind.STATIC_PROPERTY}
            else self._ownership.assignment_target_operands(node.target, provenance)
        )
        if target_nodes:
            result_type = self._session.type_of(node)
            rhs_supplies_result = self._ownership.assignment_rhs_supplies_owned_result(node, provenance)
            result_is_owned = self._ownership.owns_result(node, provenance=provenance)
            sequenced = self._sequence_operands(
                target_nodes,
                provenance,
                materialization=AssignmentMaterialization(
                    node,
                    self._assignment_operand_targets(storage_plan, target_nodes),
                ),
                result_type=result_type,
                keep_nodes=self._ownership.kept_target_operands(node.target, target_nodes, provenance),
                result_owned=rhs_supplies_result,
                promote_result=bool(
                    self._values.is_managed(result_type) and result_is_owned and not rhs_supplies_result
                ),
                force=bool(
                    isinstance(node.target, (FieldAccessExpr, IndexExpr))
                    and self._operand_order.operands_require_order([*target_nodes, node.value])
                ),
                opaque_context="assignment target",
            )
            if sequenced is not None:
                return sequenced
        return self._lower_assignment_plain(node, provenance)

    @staticmethod
    def _assignment_operand_targets(storage_plan, target_nodes) -> tuple[TypeExpr | None, ...]:
        """Name the storage type each staged assignment-target operand needs."""

        if storage_plan.kind is not StorageKind.INDEXED or storage_plan.index_type is None:
            return ()
        index_node = storage_plan.target.index
        return tuple(storage_plan.index_type if operand is index_node else None for operand in target_nodes)

    def _lower_assignment_plain(self, node: AssignExpr, provenance: CallableProvenance) -> IRExpr:
        """Materialize an assignment after target-owner stabilization."""
        plan = self._storage.plan_store(
            node.target,
            node.value,
            operator=node.op,
            provenance=provenance,
        )
        operation_type = plan.managed_value_type or plan.target_type
        value_type = self._session.type_of(node.value)
        method = self.overloaded_binary_method(operation_type, node.op[:-1], value_type) if node.op != "=" else None
        operator_result_type = self.resolved_operator_result_type(operation_type, method)
        if method is not None and not self._types.concrete_value_compatible(
            operation_type,
            operator_result_type,
        ):
            raise CodegenError(
                f"operator '{node.op[:-1]}' returns '{self._types.render(operator_result_type)}', "
                f"which cannot be stored in compound target '{self._types.render(operation_type)}'"
            )
        rhs_target_type = self.resolved_operator_param_type(operation_type, method) or plan.target_type
        if node.op != "=" and self._types.gpu_values.is_storage(operation_type):
            # A compound update computes in float; only its result is rounded.
            rhs_target_type = TypeExpr(base="float")
        target = self._materialize_storage_target(plan, provenance)
        prepared = self.prepare_value(node.value, rhs_target_type, provenance)
        if node.op == "=":
            value = self._types.upcast_class_pointer(
                rhs_target_type,
                prepared.effective_type,
                prepared.value,
            )
            return self._storage.materialize_store(
                target,
                value,
                value_owned=prepared.owned,
            )
        if operation_type is None and plan.kind is StorageKind.DIRECT:
            # Opaque C storage (a member of a record a C header declares) has
            # no type to read into a temporary: C updates it in place, once,
            # as btrcc's materializePhysicalUpdate does.
            return self._storage.wrap_physical_operation(
                target, IRBinOp(left=target.target, op=node.op, right=prepared.value)
            )
        if method is not None and not self._types.concrete_value_compatible(
            rhs_target_type,
            prepared.effective_type,
        ):
            raise CodegenError(
                f"operator '{node.op[:-1]}' parameter '{self._types.render(rhs_target_type)}' "
                f"cannot accept concrete '{self._types.render(prepared.effective_type)}'"
            )
        right_keep = bool(
            method is not None
            and method.params
            and method.params[0].keep
            and self._values.is_managed(prepared.effective_type)
        )
        update = self._storage.prepare_update(
            target,
            prepared.value,
            prepared.effective_type,
            right_owned=prepared.owned,
            right_keep=right_keep,
        )
        computed, computed_owned = self._compute_storage_update(
            node.op[:-1],
            operation_type,
            prepared.effective_type,
            update.old,
            update.right,
        )
        if operator_result_type is not None:
            computed = self._types.upcast_class_pointer(
                self._types.canonical_type(operation_type),
                operator_result_type,
                computed,
            )
        return self._storage.materialize_update(
            update,
            computed,
            computed_owned=computed_owned,
        )

    def _materialize_storage_target(self, plan, provenance: CallableProvenance, *, ownership_operation: bool = False):
        """Lower target operands while leaving stabilization and storage shape to StorageLowerer."""
        target = plan.target
        if plan.kind is StorageKind.STATIC_FIELD:
            return self._storage.materialize_target(plan)
        if plan.owner_expr is not None:
            lowered_receiver = self.lower_expr(plan.owner_expr, provenance)
            lowered_index = self.lower_expr(plan.index_expr, provenance) if plan.index_expr is not None else None
            return self._storage.materialize_target(
                plan,
                lowered_receiver=lowered_receiver,
                lowered_index=lowered_index,
                ownership_operation=ownership_operation,
            )
        if isinstance(target, IndexExpr):
            receiver, index = self._lower_index_operands(target, provenance)
            return self._storage.materialize_target(
                plan,
                lowered_receiver=receiver,
                lowered_index=index,
            )
        if self._storage.target_requires_receiver(plan):
            assert isinstance(target, FieldAccessExpr)
            return self._storage.materialize_target(
                plan,
                lowered_receiver=self.lower_expr(target.obj, provenance),
                ownership_operation=ownership_operation,
            )
        if plan.is_weak and isinstance(target, Identifier):
            c_name = (
                self._ownership.source_binding_c_name(target.name, provenance)
                if self._session.local_is_declared(target.name)
                else target.name
            )
            return self._storage.materialize_target(plan, lowered_target=IRVar(name=c_name))
        return self._storage.materialize_target(
            plan,
            lowered_target=self.lower_expr(target, provenance),
        )

    def lower_managed_slot_target(
        self,
        source,
        provenance: CallableProvenance,
    ) -> ManagedSlotTarget:
        """Stabilize one physical slot for an ownership-consuming statement."""
        plan = self._storage.plan_store(source, provenance=provenance)
        materialized = self._materialize_storage_target(plan, provenance, ownership_operation=True)
        if plan.kind in {StorageKind.PROPERTY, StorageKind.INDEXED} or materialized.target is None:
            raise CodegenError("ownership operation requires a physical storage target")
        return ManagedSlotTarget(
            source=source,
            type_expr=plan.managed_value_type or plan.target_type,
            slot=materialized.target,
            edge_owner=materialized.receiver if plan.kind is StorageKind.INSTANCE_FIELD else None,
            declarations=tuple(materialized.declarations),
            setup=tuple(materialized.setup),
        )

    def _compute_storage_update(
        self,
        operator: str,
        left_type,
        right_type,
        left: IRExpr,
        right: IRExpr,
    ) -> tuple[IRExpr, bool]:
        """Compute a typed replacement from already-materialized update values."""
        overloaded = self.lower_overloaded_values(left_type, right_type, operator, left, right)
        if overloaded is not None:
            return overloaded, self._values.is_managed(left_type)
        lowered = self._types.lower_typed_binary(
            operator,
            left,
            right,
            left_type,
            right_type,
            allow_unresolved_c_operands=True,
        )
        if lowered is None:
            lowered = IRBinOp(left=left, op=operator, right=right)
        if self._types.gpu_values.is_storage(left_type):
            # The float result is stored back, rounded to the 16-bit type.
            lowered = self._types.gpu_values.convert(lowered, TypeExpr(base="float"), left_type)
        return lowered, bool(operator == "+" and self._values.is_string(left_type))

    def _lower_field_access_plain(self, node: FieldAccessExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower one field access after any owning receiver is stabilized."""
        if isinstance(node.obj, GenericTypeRef):
            owner_type = self._types.resolve_active_type(node.obj.type)
            if owner_type is None:
                raise CodegenError("unresolved generic type reference")
            class_info = self._analyzed.class_table.get(owner_type.base)
            if class_info is None:
                raise CodegenError(f"unknown class '{owner_type.base}' in generic type reference")
            prefix = (
                self._type_identity.specialization_symbol(owner_type.base, owner_type.generic_args)
                if owner_type.generic_args and class_info.generic_params
                else owner_type.base
            )
            if node.field in class_info.static_properties:
                if (
                    self._session.current_property_backing == node.field
                    and self._session.current_class_name == class_info.name
                ):
                    return IRVar(name=f"{prefix}__prop_{node.field}")
                getter = IRCall(callee=f"{prefix}_get_{node.field}", args=[])
                self._record_value_type(getter, self.resolved_expression_type(node))
                return getter
            method = class_info.methods.get(node.field)
            symbol = f"{prefix}_{node.field}"
            if method is not None and method.access == "class":
                return IRFunctionRef(name=self._cleanup_scope.foreign_entry(symbol))
            static_field = class_info.static_fields.get(node.field)
            if static_field is not None and getattr(static_field, "is_weak", False):
                return self._lower_weak_slot_load(IRVar(name=symbol), self.resolved_expression_type(node))
            return IRVar(name=symbol)
        if isinstance(node.obj, Identifier) and node.obj.name == "MemoryOrder":
            names = {
                "RELAXED": "memory_order_relaxed",
                "ACQUIRE": "memory_order_acquire",
                "RELEASE": "memory_order_release",
                "ACQ_REL": "memory_order_acq_rel",
                "SEQ_CST": "memory_order_seq_cst",
            }
            member = names.get(node.field)
            if member is None:
                raise CodegenError(f"unsupported MemoryOrder member '{node.field}'")
            self._session.require_runtime_header("stdatomic.h")
            return IRVar(name=member)
        obj = self.lower_expr(
            node.obj,
            provenance,
        )
        obj_type = self._session.type_of(node.obj)
        gpu_member = self._types.gpu_values.member(obj, obj_type, node.field)
        if gpu_member is not None:
            return gpu_member
        field_name = provenance.source_field_c_name(node.obj, node.field)
        if isinstance(node.obj, SelfExpr) and self._session.current_property_backing == node.field:
            return IRFieldAccess(obj=obj, field=f"_prop_{node.field}", arrow=True)
        resolved_obj_type = self._types.resolve_active_type(obj_type) if obj_type is not None else None
        canonical_obj_type = self._types.canonical_type(resolved_obj_type) if resolved_obj_type is not None else None
        if canonical_obj_type and self._values.is_string(canonical_obj_type) and node.field == "length":
            self._session.require_helper("__btrc_string_length")
            if node.optional:
                return self._lower_optional_access(
                    obj,
                    obj_type,
                    self._session.type_of(node),
                    OptionalAccessPlan(callee="__btrc_string_length"),
                )
            return IRCall(callee="__btrc_string_length", args=[obj], helper_ref="__btrc_string_length")
        if (
            canonical_obj_type
            and canonical_obj_type.base in {"Array", "List", "Map", "Set", "Vector"}
            and self._types.is_direct_generic_instance_reference(canonical_obj_type)
            and (node.field in ("len", "length", "size"))
            and self._analyzed.class_table[canonical_obj_type.base].fields.get("len") is not None
        ) or (
            canonical_obj_type
            and canonical_obj_type.base in {"Bytes", "StringBuilder"}
            and not canonical_obj_type.is_array
            and canonical_obj_type.pointer_depth <= 1
            and not canonical_obj_type.generic_args
            and node.field == "length"
            and canonical_obj_type.base in self._analyzed.class_table
            and self._analyzed.class_table[canonical_obj_type.base].fields.get("len") is not None
        ):
            if node.optional:
                return self._lower_optional_access(
                    obj,
                    obj_type,
                    self._session.type_of(node),
                    OptionalAccessPlan(field="len"),
                )
            return IRFieldAccess(obj=obj, field="len", arrow=True)
        if (
            isinstance(node.obj, Identifier)
            and node.obj.name in self._analyzed.enum_table
            and (not self._session.local_is_declared(node.obj.name))
            and (node.field in self._analyzed.enum_table[node.obj.name])
        ):
            return IRVar(name=f"{node.obj.name}_{node.field}")
        if (
            isinstance(node.obj, Identifier)
            and node.obj.name in self._analyzed.rich_enum_table
            and (not self._session.local_is_declared(node.obj.name))
        ):
            return IRVar(name=f"{node.obj.name}_{node.field}_TAG")
        if (
            isinstance(node.obj, Identifier)
            and node.obj.name in self._analyzed.class_table
            and (not self._session.local_is_declared(node.obj.name))
        ):
            class_info = self._analyzed.class_table[node.obj.name]
            if node.field in class_info.static_properties:
                if (
                    self._session.current_property_backing == node.field
                    and self._session.current_class_name == class_info.name
                ):
                    return IRVar(name=f"{node.obj.name}__prop_{node.field}")
                getter = IRCall(callee=f"{node.obj.name}_get_{node.field}", args=[])
                self._record_value_type(getter, self.resolved_expression_type(node))
                return getter
            method = class_info.methods.get(node.field)
            symbol = f"{node.obj.name}_{node.field}"
            if method is not None and method.access == "class":
                return IRFunctionRef(name=self._cleanup_scope.foreign_entry(symbol))
            static_field = class_info.static_fields.get(node.field)
            if static_field is not None and getattr(static_field, "is_weak", False):
                return self._lower_weak_slot_load(IRVar(name=symbol), self.resolved_expression_type(node))
            return IRVar(name=symbol)
        if obj_type and obj_type.base in self._analyzed.class_table:
            cls_info = self._analyzed.class_table[obj_type.base]
            if obj_type.generic_args and cls_info.generic_params:
                callee_prefix = self._type_identity.specialization_symbol(obj_type.base, obj_type.generic_args)
            else:
                callee_prefix = obj_type.base
            if node.field in cls_info.properties:
                result_type = self.resolved_expression_type(node)
                if node.optional:
                    return self._lower_optional_access(
                        obj,
                        obj_type,
                        result_type,
                        OptionalAccessPlan(callee=f"{callee_prefix}_get_{node.field}"),
                    )
                getter = IRCall(callee=f"{callee_prefix}_get_{node.field}", args=[obj])
                self._record_value_type(getter, result_type)
                return getter
        is_weak_instance = self._ownership.is_weak_field_access(node)
        if node.optional:
            return self._lower_optional_access(
                obj,
                obj_type,
                self.resolved_expression_type(node),
                OptionalAccessPlan(field=field_name, is_weak_field=is_weak_instance),
            )
        field = IRFieldAccess(obj=obj, field=field_name, arrow=self.receiver_uses_arrow(obj_type, explicit=node.arrow))
        if is_weak_instance:
            return self._lower_weak_slot_load(field, self.resolved_expression_type(node))
        return field.record_array_projection(self._session.type_of(node))

    def _lower_weak_slot_load(self, slot: IRExpr, result_type: TypeExpr | None) -> IRExpr:
        self._session.require_helper("__btrc_weak_load_slot")
        c_type = self._types.render(result_type) if result_type is not None else "void*"
        call = IRCall(
            callee="__btrc_weak_load_slot",
            args=[IRAddressOf(expr=slot)],
            helper_ref="__btrc_weak_load_slot",
        )
        cast = IRCast(target_type=CType(text=c_type), expr=call)
        self._record_value_type(cast, result_type)
        return cast

    def receiver_uses_arrow(self, receiver_type, *, explicit: bool = False) -> bool:
        """Choose C member syntax from the receiver's concrete storage shape."""
        if explicit:
            return True
        resolved = self._types.canonical_type(receiver_type)
        return bool(resolved and (resolved.pointer_depth > 0 or resolved.base in self._analyzed.class_table))

    def _lower_optional_access(
        self,
        receiver,
        receiver_type,
        result_type,
        plan: OptionalAccessPlan,
    ) -> IRExpr:
        """Evaluate one nullable receiver once, then conditionally read its value."""
        name = self._session.fresh_temp("__btrc_optional")
        temporary = IRVar(name=name)
        c_type = self._types.render(receiver_type) if receiver_type is not None else "void*"
        if plan.callee is not None:
            access = IRCall(callee=plan.callee, args=[temporary])
        elif plan.field is not None:
            field_expr = IRFieldAccess(obj=temporary, field=plan.field, arrow=True)
            access = self._lower_weak_slot_load(field_expr, result_type) if plan.is_weak_field else field_expr
        else:
            raise ValueError("optional access plan requires a field or callee")
        conditional = IRTernary(
            condition=IRBinOp(left=temporary, op="!=", right=IRLiteral(text="NULL")),
            true_expr=access,
            false_expr=self._optional_zero(
                result_type,
            ),
        )
        self._record_value_type(access, result_type)
        self._record_value_type(conditional, result_type)
        return IRStmtExpr(
            stmts=[IRVarDecl(c_type=CType(text=c_type), name=name)],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(left=temporary, op="=", right=receiver),
                    conditional,
                ]
            ),
        )

    def _optional_zero(self, result_type):
        return self._types.optional_zero_value(result_type)

    def _lower_index(self, node: IndexExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower index expression: list[i] → List_get(list, i), map[k] → Map_get(map, k)."""
        result_type = self._session.type_of(node)
        projection_call = self._ownership.projection_is_owned_call(node)
        receiver_type = self._session.type_of(node.obj)
        protocol_getter = self._index_protocols.class_info(receiver_type, method="get")
        dependencies = self._ownership.borrowed_projection_owner_operands(node.obj, provenance)
        sequenced = self._sequence_operands(
            [*dependencies, node.obj, node.index],
            provenance,
            materialization=IndexMaterialization(node),
            result_type=result_type,
            pin_nodes=[node.obj] if protocol_getter is not None else [],
            promote_result=bool(self._values.is_managed(result_type) and (not projection_call)),
            result_owned=bool(self._values.is_managed(result_type) and projection_call),
            force=self._operand_order.operands_require_order([*dependencies, node.obj, node.index]),
        )
        if sequenced is not None:
            return sequenced
        return self._lower_index_plain(
            node,
            provenance,
        )

    def _lower_aggregate(
        self,
        plan,
        elements,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Lower aggregate leaves, then materialize their resolved shape."""

        if plan.elements is not None:
            elements = plan.elements
        children = []
        leaf_plans = []
        source_type = self._session.type_of(plan.source)
        for index, element in enumerate(elements):
            target = (
                plan.path_slots[index].type
                if plan.path_slots is not None
                else self._types.gpu_values.element_expected_type(source_type, index)
            )
            element_type = self._types.canonical_type(target or self._session.type_of(element))
            if isinstance(element, BraceInitializer) and element_type is not None and element_type.is_array:
                child, leaves = self._plan_static_initializer(element, provenance, target_type=element_type)
                children.append(child)
                leaf_plans.extend(leaves)
            else:
                children.append(StaticInitializerMaterialization(source=element, plan=None, target_type=target))
                leaf_plans.append((element, target))
        leaves = tuple(leaf for leaf, _target in leaf_plans)
        materialization = AggregateMaterialization(plan, tuple(children), tuple(target for _leaf, target in leaf_plans))
        sequenced = self._sequence_operands(
            leaves,
            provenance,
            materialization=materialization,
            result_type=self._session.type_of(plan.source),
            force=self._operand_order.operands_require_order(leaves),
        )
        return sequenced if sequenced is not None else self._materialize_sequenced(materialization, provenance)

    def _lower_collection_literal(
        self,
        node: ListLiteral | MapLiteral,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Sequence dynamic collection leaves before retaining them in storage."""
        plan = self._collections.plan_literal(node)
        materialization = CollectionLiteralMaterialization(
            plan,
            self._collections.literal_leaf_targets(plan),
        )
        leaves = list(plan.leaves)
        result_type = self._session.type_of(node)
        sequenced = self._sequence_operands(
            leaves,
            provenance,
            materialization=materialization,
            result_type=result_type,
            result_owned=self._ownership.owns_result(node, provenance=provenance),
            force=self._operand_order.operands_require_order(leaves),
        )
        return sequenced if sequenced is not None else self._materialize_sequenced(materialization, provenance)

    def _lower_index_plain(self, node: IndexExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower one index projection after its receiver is stabilized."""
        obj, index = self._lower_index_operands(node, provenance)
        obj_type = self._session.type_of(node.obj)
        protocol = self._index_protocols.class_info(obj_type, method="get")
        if protocol is not None:
            prefix = (
                self._type_identity.specialization_symbol(obj_type.base, obj_type.generic_args)
                if obj_type.generic_args and protocol.generic_params
                else obj_type.base
            )
            return IRCall(callee=f"{prefix}_get", args=[obj, index])
        return self._storage.materialize_index_target(obj, index, obj_type)

    def _lower_index_operands(
        self,
        node: IndexExpr,
        provenance: CallableProvenance,
    ) -> tuple[IRExpr, IRExpr]:
        """Lower one index receiver and key after any outer stabilization."""
        obj = self.lower_expr(
            node.obj,
            provenance,
        )
        index = self.lower_expr(
            node.index,
            provenance,
        )
        return obj, index

    def lower_fstring(self, node: FStringLiteral, provenance: CallableProvenance):
        """Lower a normal f-string through the shared typed implementation."""
        return self.lower_typed_fstring(
            node,
            provenance,
        )

    def lower_typed_fstring(
        self,
        node,
        provenance: CallableProvenance,
    ):
        """Format interpolations once and consume any caller-owned arguments."""
        format_parts = []
        prepared_items = []
        argument_specs = []
        for part in node.parts:
            if isinstance(part, FStringText):
                format_parts.append(part.text.replace("%", "%%"))
                continue
            if not isinstance(part, FStringExpr):
                continue
            expression = part.expression
            source_type = self._types.canonical_type(self._session.type_of(expression))
            target_type = TypeExpr(base="string") if self._types.has_to_string(source_type) else source_type
            prepared = self.prepare_value(
                expression,
                target_type,
                provenance,
            )
            spec = "%s" if prepared.converted else self._types.format_spec(source_type)
            if source_type is None:
                spec = ExpressionLowerer._untracked_format(expression, spec)
            c_type = (
                self._operand_order.operand_c_type(expression, prepared.effective_type)
                if prepared.effective_type is not None
                else "char*"
                if spec == "%s"
                else "int"
            )
            prepared_items.append((expression, prepared, c_type))
            argument_specs.append((expression, prepared.effective_type, spec, len(format_parts)))
            format_parts.append(spec)
        format_text = "".join(format_parts)
        if not prepared_items:
            return IRLiteral(text=f'"{format_text}"')
        prepared_pairs = [(expression, prepared) for expression, prepared, _c_type in prepared_items]
        pins = self._calls.prepared_value_pin_flags(prepared_pairs)
        operands = [
            CallOperand(
                node=expression,
                type_expr=prepared.effective_type,
                c_type=c_type,
                pin=pins[index],
                owned=prepared.owned,
                lowered=prepared.value,
            )
            for index, (expression, prepared, c_type) in enumerate(prepared_items)
        ]
        self._session.require_helper("__btrc_string_alloc")
        string_type = TypeExpr(base="string")

        def build(overrides):
            measure_arguments = []
            write_arguments = []
            formats = list(format_parts)
            for expression, value_type, spec, part_index in argument_specs:
                operand = overrides[id(expression)]
                measured = self._calls.adapt_printf_arg(
                    operand,
                    value_type,
                    spec,
                )
                written = self._calls.adapt_printf_arg(
                    operand,
                    value_type,
                    spec,
                )
                formats[part_index] = measured.format_spec
                measure_arguments.append(measured.value)
                write_arguments.append(written.value)
            fmt = IRLiteral(text=f'''"{"".join(formats)}"''')
            length = self._session.fresh_temp("__fstr_len")
            buffer = self._session.fresh_temp("__fstr_buf")
            declarations = [
                IRVarDecl(c_type=CType(text="int"), name=length),
                IRVarDecl(c_type=CType(text="char*"), name=buffer),
            ]
            for declaration in declarations:
                self._session.record_declaration(declaration)
            size = IRBinOp(
                left=IRCast(target_type=CType(text="size_t"), expr=IRVar(name=length)),
                op="+",
                right=IRLiteral(text="1"),
            )
            sequence = [
                IRBinOp(
                    left=IRVar(name=length),
                    op="=",
                    right=IRCall(
                        callee="snprintf", args=[IRLiteral(text="NULL"), IRLiteral(text="0"), fmt, *measure_arguments]
                    ),
                ),
                IRBinOp(
                    left=IRVar(name=buffer),
                    op="=",
                    right=IRCall(
                        callee="__btrc_string_alloc", args=[IRVar(name=length)], helper_ref="__btrc_string_alloc"
                    ),
                ),
                IRCall(callee="snprintf", args=[IRVar(name=buffer), size, fmt, *write_arguments]),
                IRVar(name=buffer),
            ]
            return IRStmtExpr(stmts=declarations, result=IRCommaExpr(expressions=sequence))

        evaluation = self._call_boundary.evaluate(operands)
        call = build(evaluation.values)
        return self._call_boundary.materialize(
            evaluation,
            call,
            CallResultPlan(c_type="char*", type_expr=string_type, owned=True),
        )

    @staticmethod
    def _untracked_format(expression, fallback):
        if isinstance(expression, (FStringLiteral, *STRING_CONSTANT_NODES)):
            return "%s"
        if isinstance(expression, CallExpr) and isinstance(expression.callee, FieldAccessExpr):
            if expression.callee.field in {
                "capitalize",
                "join",
                "repeat",
                "replace",
                "reverse",
                "split",
                "str",
                "substring",
                "toLower",
                "toString",
                "toUpper",
                "trim",
            }:
                return "%s"
        return fallback or "%d"

    def operator_rhs_keep(self, left_type, operator: str, right_type) -> bool:
        """Whether an overloaded operator's RHS needs a call-duration keep."""
        left_type = self._types.canonical_type(left_type)
        if not self._values.is_managed(right_type) or left_type is None:
            return False
        method = self.overloaded_binary_method(left_type, operator, right_type)
        return bool(method is not None and method.params and method.params[0].keep)

    def _lower_numeric_tree(self, root: BinaryExpr, provenance: CallableProvenance) -> IRExpr | None:
        """Lower a tree of primitive reads in postorder, leaving each source grouping intact."""
        if self._session.owning_overrides or (
            not isinstance(root.left, BinaryExpr) and not isinstance(root.right, BinaryExpr)
        ):
            return None
        pending = [root]
        reverse_order = []
        while pending:
            node = pending.pop()
            reverse_order.append(node)
            if isinstance(node, BinaryExpr):
                if node.op == "??":
                    return None
                pending.extend((node.left, node.right))
            elif isinstance(node, Identifier) and self._session.local_is_declared(node.name):
                value_type = self._types.canonical_type(self._session.type_of(node))
                if not TypeSystem.is_numeric_type(value_type, self._analyzed.enum_table) or value_type.is_volatile:
                    return None
            elif not isinstance(node, (IntLiteral, FloatLiteral, BoolLiteral, CharLiteral)):
                return None

        values = []
        for node in reversed(reverse_order):
            if not isinstance(node, BinaryExpr):
                values.append(self.lower_expr(node, provenance))
                continue
            right = values.pop()
            left = values.pop()
            typed = self._types.lower_typed_binary(
                node.op,
                left,
                right,
                self._session.type_of(node.left),
                self._session.type_of(node.right),
                allow_unresolved_c_operands=True,
            )
            values.append(typed if typed is not None else IRBinOp(left=left, op=node.op, right=right))
        return values.pop()

    def _lower_binary(self, node: BinaryExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower a binary expression, handling special operators."""
        numeric = self._lower_numeric_tree(node, provenance)
        if numeric is not None:
            return numeric
        if node.op == "+":
            flattened = self.lower_long_string_concat(
                node,
                provenance,
            )
            if flattened is not None:
                return flattened
        prepared_overload = self._lower_prepared_overload(
            node,
            provenance,
        )
        if prepared_overload is not None:
            return prepared_overload
        if node.op not in {"??", "&&", "||"}:
            left_type = self._session.type_of(node.left)
            right_type = self._session.type_of(node.right)
            keep_nodes = [node.right] if self.operator_rhs_keep(left_type, node.op, right_type) else []
            pin_nodes = []
            if self.overloaded_binary_method(left_type, node.op, right_type) is not None and self._values.is_managed(
                left_type
            ):
                pin_nodes = [node.left]
            elif self.reverse_overloaded_binary_method(
                left_type, node.op, right_type
            ) is not None and self._values.is_managed(right_type):
                pin_nodes = [node.right]
            sequenced = self._sequence_operands(
                [node.left, node.right],
                provenance,
                materialization=BinaryMaterialization(node),
                result_type=self._session.type_of(node),
                result_owned=self._ownership.owns_result(node, provenance=provenance),
                keep_nodes=keep_nodes,
                pin_nodes=pin_nodes,
                force=self._operand_order.operands_require_order([node.left, node.right]),
                allow_trailing_opaque=True,
                opaque_context=f"operator '{node.op}'",
            )
            if sequenced is not None:
                return sequenced
        return self._lower_binary_plain(
            node,
            provenance,
        )

    @staticmethod
    def _is_optional_value_expression(expression) -> bool:
        if isinstance(expression, FieldAccessExpr):
            return expression.optional
        return (
            isinstance(expression, CallExpr)
            and isinstance(expression.callee, FieldAccessExpr)
            and expression.callee.optional
        )

    def _lower_binary_plain(self, node: BinaryExpr, provenance: CallableProvenance) -> IRExpr:
        """Lower one binary operation after owned operands are stabilized."""
        owns_result = bool(node.op == "??" and self._ownership.owns_result(node, provenance=provenance))
        branch_ownership = self._ownership.conditional_branch_ownership(node, provenance) if owns_result else ()
        if node.op in {"??", "&&", "||"}:
            left = self.lower_expr(
                node.left,
                provenance,
            )
            skipped_flow = provenance.snapshot()
            with provenance.isolated_flow() as right_isolation:
                right = self.lower_expr(
                    node.right,
                    provenance,
                )
            assert right_isolation.outgoing is not None
            provenance.join_flows(skipped_flow, right_isolation.outgoing)
        else:
            left = self.lower_expr(
                node.left,
                provenance,
            )
            right = self.lower_expr(
                node.right,
                provenance,
            )
        if owns_result:
            left = self._ownership.normalize_branch(
                node.left,
                left,
                provenance,
                source_owned=branch_ownership[0],
            )
            right = self._ownership.normalize_branch(
                node.right,
                right,
                provenance,
                source_owned=branch_ownership[1],
            )
        left_type = self.resolved_expression_type(node.left) if node.op == "??" else self._session.type_of(node.left)
        right_type = self.resolved_expression_type(node.right) if node.op == "??" else self._session.type_of(node.right)
        op = node.op
        overloaded = self.lower_overloaded_values(
            left_type,
            right_type,
            op,
            left,
            right,
        )
        if overloaded is not None:
            self._record_value_type(overloaded, self.resolved_expression_type(node))
            return overloaded
        lowered = self._types.lower_typed_binary(
            op,
            left,
            right,
            left_type,
            right_type,
            allow_unresolved_c_operands=True,
            left_is_optional_value=self._is_optional_value_expression(node.left),
        )
        if lowered is not None:
            if op == "??":
                self._record_value_type(lowered, self.resolved_expression_type(node))
            return lowered
        return IRBinOp(left=left, op=op, right=right)

    def _record_value_type(self, lowered: IRExpr, type_expr: TypeExpr | None) -> None:
        """Note the C type of a call or conditional value, for guard placement (G1, G2).

        The note lands on the value itself, or on the last value of a sequence
        or statement expression around it.
        """
        if type_expr is None:
            return
        value = lowered
        while isinstance(value, (IRStmtExpr, IRCommaExpr)):
            value = value.result if isinstance(value, IRStmtExpr) else value.expressions[-1]
        if isinstance(value, (IRCall, IRTernary)):
            self._cleanup_scope.record_value_type(value, self._types.render(type_expr))

    def lower_overloaded_values(self, left_type, right_type, op: str, left: IRExpr, right: IRExpr) -> IRExpr | None:
        """Lower one class operation from already-resolved operand types."""
        left_type = self._types.canonical_type(left_type)
        right_type = self._types.canonical_type(right_type)
        method = self.overloaded_binary_method(left_type, op, right_type)
        if method is not None:
            if method.params:
                parameter_type = self.resolved_operator_param_type(left_type, method)
                right = self._types.upcast_class_pointer(parameter_type, right_type, right)
            class_name = (
                self._type_identity.specialization_symbol(left_type.base, left_type.generic_args)
                if left_type.generic_args
                else left_type.base
            )
            call = IRCall(callee=f"{class_name}_{method.name}", args=[left, right])
            self._record_value_type(call, self.resolved_operator_result_type(left_type, method))
            return call
        reverse = self.reverse_overloaded_binary_method(left_type, op, right_type)
        if reverse is not None:
            rev_method, is_static = reverse
            class_name = (
                self._type_identity.specialization_symbol(right_type.base, right_type.generic_args)
                if right_type.generic_args
                else right_type.base
            )
            args = [left, right] if is_static else [right, left]
            call = IRCall(callee=f"{class_name}_{rev_method.name}", args=args)
            self._record_value_type(call, self.resolved_operator_result_type(right_type, rev_method))
            return call
        return None

    def _operator_param_score(self, expected, actual) -> int | None:
        canonical_expected = self._types.canonical_type(expected)
        canonical_actual = self._types.canonical_type(actual)
        if canonical_expected is None or canonical_actual is None:
            return None
        if (
            canonical_expected.base == canonical_actual.base
            and canonical_expected.pointer_depth == canonical_actual.pointer_depth
            and canonical_expected.is_array == canonical_actual.is_array
            and canonical_expected.is_nullable == canonical_actual.is_nullable
            and len(canonical_expected.generic_args) == len(canonical_actual.generic_args)
            and all(
                self._operator_param_score(ea, aa) == 0
                for ea, aa in zip(canonical_expected.generic_args, canonical_actual.generic_args)
            )
        ):
            return 0
        if not self._types.concrete_value_compatible(canonical_expected, canonical_actual):
            return None
        float_names = {"float", "double", "long double"}
        if (canonical_expected.base in float_names) == (canonical_actual.base in float_names):
            return 1
        return 2

    def overloaded_binary_method(self, left_type, op: str, right_type=None):
        """Return the source method implementing an overloaded binary operator."""
        left_type = self._types.canonical_type(left_type)
        right_type = self._types.canonical_type(right_type) if right_type is not None else None
        if op in {"==", "!="} and (
            (left_type is not None and left_type.base == "null")
            or (right_type is not None and right_type.base == "null")
        ):
            return None
        if not left_type:
            return None
        cls_info = self._analyzed.class_table.get(left_type.base)
        if cls_info is None:
            return None
        alg_base = {"+": "op_add", "-": "op_sub", "*": "op_mul", "/": "op_div"}.get(op)
        if alg_base is not None:
            candidates = [
                m
                for m in cls_info.methods.values()
                if m.access != "class"
                and (
                    m.name == alg_base
                    or (m.name.startswith(f"{alg_base}__") and not m.name.startswith(f"{alg_base}__static__"))
                )
                and len(m.params) == 1
            ]
            if candidates:
                if right_type is None or len(candidates) == 1:
                    return candidates[0]
                best = None
                best_score = 999
                for candidate in candidates:
                    expected = self.resolved_operator_param_type(left_type, candidate)
                    score = self._operator_param_score(expected, right_type)
                    if score is not None and score < best_score:
                        best = candidate
                        best_score = score
                return best
        magic = ExpressionLowerer._operator_method_name(op)
        if not magic:
            return None
        return cls_info.methods.get(magic)

    def reverse_overloaded_binary_method(self, left_type, op: str, right_type):
        """Return ``(method, is_static)`` when ``right_type`` handles ``left_type <op> right_type``."""
        alg_base = {"+": "op_add", "-": "op_sub", "*": "op_mul", "/": "op_div"}.get(op)
        if alg_base is None:
            return None
        left_type = self._types.canonical_type(left_type)
        right_type = self._types.canonical_type(right_type)
        if left_type is None or right_type is None:
            return None
        cls_info = self._analyzed.class_table.get(right_type.base)
        if cls_info is None:
            return None
        static_prefix = f"{alg_base}__static__"
        static_candidates = [
            m
            for m in cls_info.methods.values()
            if m.access == "class" and m.name.startswith(static_prefix) and len(m.params) == 2
        ]
        if static_candidates:
            best = None
            best_score = 999
            for candidate in static_candidates:
                p0 = self._resolved_operator_signature_type(right_type, candidate, candidate.params[0].type)
                p1 = self._resolved_operator_signature_type(right_type, candidate, candidate.params[1].type)
                s0 = self._operator_param_score(p0, left_type)
                s1 = self._operator_param_score(p1, right_type)
                if s0 is not None and s1 is not None and (s0 + s1) < best_score:
                    best = candidate
                    best_score = s0 + s1
            if best is not None:
                return (best, True)
        if op in {"+", "*"} and left_type.base not in self._analyzed.class_table:
            forward = self.overloaded_binary_method(right_type, op, left_type)
            if forward is not None and forward.params:
                expected = self.resolved_operator_param_type(right_type, forward)
                if self._operator_param_score(expected, left_type) is not None:
                    return (forward, False)
        return None

    def resolved_operator_param_type(self, left_type, method):
        """Resolve an overload RHS type against its concrete receiver."""
        if method is None or not method.params:
            return None
        return self._resolved_operator_signature_type(left_type, method, method.params[0].type)

    def resolved_operator_result_type(self, left_type, method):
        """Resolve an overload result type against its concrete receiver."""
        if method is None:
            return None
        return self._resolved_operator_signature_type(left_type, method, method.return_type)

    def _resolved_operator_signature_type(self, left_type, method, declared_type):
        """Apply receiver substitutions to one declared overload signature type."""
        left_type = self._types.canonical_type(left_type)
        if left_type is None or declared_type is None:
            return None
        resolved = declared_type
        cls = self._analyzed.class_table.get(left_type.base) if left_type else None
        if cls and cls.generic_params and left_type.generic_args:
            resolved = self._types.substitute_concrete_type(
                resolved,
                dict(zip(cls.generic_params, left_type.generic_args)),
            )
        return self._types.canonical_type(resolved)

    def _lower_prepared_overload(self, node, provenance: CallableProvenance):
        """Lower an overload whose RHS needs target-directed conversion."""
        left_type = self._session.type_of(node.left)
        right_type = self._session.type_of(node.right)
        method = self.overloaded_binary_method(left_type, node.op, right_type)
        expected = self.resolved_operator_param_type(left_type, method)
        if expected is None:
            return None
        if not self._calls.requires_string_conversion(expected, right_type):
            return None
        left = self.prepare_value(
            node.left,
            left_type,
            provenance,
        )
        right = self.prepare_value(
            node.right,
            expected,
            provenance,
        )
        operands = [
            CallOperand(
                node=node.left,
                type_expr=left.effective_type,
                c_type=self._types.render(left.effective_type),
                pin=bool(
                    self._ownership.borrowed_value_can_be_pinned(node.left)
                    and self._values.is_managed(left.effective_type)
                    and (not left.owned)
                ),
                owned=left.owned,
                lowered=left.value,
            ),
            CallOperand(
                node=node.right,
                type_expr=right.effective_type,
                c_type=self._types.render(right.effective_type),
                keep=bool(method.params[0].keep),
                owned=right.owned,
                lowered=right.value,
            ),
        ]
        evaluation = self._call_boundary.evaluate(operands)
        result_type = self._session.type_of(node)
        call = self.lower_overloaded_values(
            left.effective_type,
            right.effective_type,
            node.op,
            evaluation.values[id(node.left)],
            evaluation.values[id(node.right)],
        )
        return self._call_boundary.materialize(
            evaluation,
            call,
            CallResultPlan(
                c_type=self._types.render(result_type),
                type_expr=result_type,
                owned=self._ownership.owns_result(node, provenance=provenance),
            ),
        )

    @staticmethod
    def _operator_method_name(op: str) -> str | None:
        return {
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
        }.get(op)

    def _lower_unary(self, node: UnaryExpr, provenance: CallableProvenance) -> IRExpr:
        if node.op == "&":
            self._callable_boundaries.reject_address_escape(node.operand, provenance)
        if node.op in {"++", "--"} and isinstance(node.operand, (FieldAccessExpr, IndexExpr)):
            target_nodes = self._ownership.assignment_target_operands(node.operand, provenance)
            if target_nodes:
                result_type = self._session.type_of(node)
                sequenced = self._sequence_operands(
                    target_nodes,
                    provenance,
                    materialization=UnaryMaterialization(node),
                    result_type=result_type,
                    promote_result=bool(self._values.is_managed(result_type)),
                )
                if sequenced is not None:
                    return sequenced
        if node.op not in {"++", "--", "&", "*"}:
            sequenced = self._sequence_operands(
                [node.operand],
                provenance,
                materialization=UnaryMaterialization(node),
                result_type=self._session.type_of(node),
            )
            if sequenced is not None:
                return sequenced
        return self._lower_unary_plain(
            node,
            provenance,
        )

    def _lower_unary_plain(self, node: UnaryExpr, provenance: CallableProvenance) -> IRExpr:
        op = node.op
        if op in {"++", "--"}:
            plan = self._storage.plan_store(node.operand, operator=op, provenance=provenance)
            target = self._materialize_storage_target(plan, provenance)
            if (
                plan.kind in {StorageKind.DIRECT, StorageKind.STATIC_FIELD}
                and plan.managed_value_type is None
                and not self._types.gpu_values.is_storage(plan.target_type)
            ):
                # Physical unmanaged storage increments in place once its
                # receiver and index are stabilized, exactly as C spells it;
                # btrcc lowers the same operand the same way.
                assert target.target is not None
                return self._storage.wrap_physical_operation(
                    target, IRUnaryOp(op=op, operand=target.target, prefix=node.prefix)
                )
            operation_type = plan.managed_value_type or plan.target_type
            one_type = (
                operation_type
                if operation_type is not None and TypeSystem.is_known_integer_typedef_name(operation_type.base)
                else TypeExpr(base="int")
            )
            operator = "+" if op == "++" else "-"
            update = self._storage.prepare_update(
                target,
                IRLiteral(text="1"),
                one_type,
                right_owned=False,
            )
            computed, computed_owned = self._compute_storage_update(
                operator,
                operation_type,
                one_type,
                update.old,
                update.right,
            )
            return self._storage.materialize_update(
                update,
                computed,
                computed_owned=computed_owned,
                yield_old=not node.prefix,
            )
        operand = self.lower_expr(
            node.operand,
            provenance,
        )
        if op in ("-", "+", "~", "!"):
            gpu_value = self._types.gpu_values.unary(op, operand, self._session.type_of(node.operand))
            if gpu_value is not None:
                return gpu_value
        if op == "&":
            return IRAddressOf(expr=operand, source_expression=True)
        if op == "*":
            return IRDeref(expr=operand)
        if op == "-" and node.prefix:
            operand_type = self._types.canonical_type(self._session.type_of(node.operand))
            if operand_type and operand_type.base in self._analyzed.class_table:
                cls_info = self._analyzed.class_table[operand_type.base]
                neg_method = cls_info.methods.get("op_neg") or cls_info.methods.get("__neg__")
                if neg_method is not None:
                    if operand_type.generic_args:
                        cls_c_name = self._type_identity.specialization_symbol(
                            operand_type.base, operand_type.generic_args
                        )
                    else:
                        cls_c_name = operand_type.base
                    call = IRCall(callee=f"{cls_c_name}_{neg_method.name}", args=[operand])
                    self._record_value_type(call, self.resolved_operator_result_type(operand_type, neg_method))
                    return call
        return IRUnaryOp(op=op, operand=operand, prefix=node.prefix)

    def lower_optional_method_call(
        self,
        node: CallExpr,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Sequence one optional receiver before lazily lowering its guarded call."""
        if not isinstance(node.callee, FieldAccessExpr) or not node.callee.optional:
            raise ValueError("optional-call lowering requires an optional field callee")
        result_type = self.resolved_expression_type(node)
        sequenced = self._sequence_operands(
            [node.callee.obj],
            provenance,
            materialization=OptionalMethodCallMaterialization(node),
            result_type=result_type,
            result_owned=self._values.is_managed(result_type),
            force=True,
        )
        if sequenced is not None:
            return sequenced
        return self._lower_optional_method_call_plain(node, provenance)

    def _lower_optional_method_call_plain(
        self,
        node: CallExpr,
        provenance: CallableProvenance,
    ) -> IRExpr:
        """Materialize a guarded call whose receiver lifetime is already bounded."""
        assert isinstance(node.callee, FieldAccessExpr) and node.callee.optional
        receiver_node = node.callee.obj
        receiver_type = self.resolved_expression_type(receiver_node)
        declaration = IRVarDecl(
            c_type=CType(text=self._types.render(receiver_type) if receiver_type is not None else "void*"),
            name=self._session.fresh_temp("__btrc_optional_receiver"),
        )
        self._session.record_declaration(declaration)
        receiver = IRVar(name=declaration.name)
        plain_callee = replace(node.callee, optional=False)
        plain_call = replace(node, callee=plain_callee)
        result_type = self.resolved_expression_type(node)
        plain_types = {
            id(plain_callee): self._session.type_of(node.callee),
            id(plain_call): result_type,
        }
        receiver_value = self.lower_expr(
            receiver_node,
            provenance,
        )
        skipped_flow = provenance.snapshot()
        with (
            provenance.isolated_flow() as executed,
            self._session.operand_scope(
                {id(receiver_node): receiver},
                plain_types,
                {id(receiver_node): False},
                source_aliases={id(plain_call): id(node), id(plain_callee): id(node.callee)},
            ),
        ):
            guarded = self.lower_call_plan(
                self._calls.plan(plain_call),
                provenance,
            )
        assert executed.outgoing is not None
        provenance.join_flows(skipped_flow, executed.outgoing)
        conditional = IRTernary(
            condition=IRBinOp(
                left=receiver,
                op="!=",
                right=IRLiteral(text="NULL"),
            ),
            true_expr=guarded,
            false_expr=self._types.optional_zero_value(result_type),
        )
        self._record_value_type(conditional, result_type)
        return IRStmtExpr(
            stmts=[declaration],
            result=IRCommaExpr(
                expressions=[
                    IRBinOp(
                        left=receiver,
                        op="=",
                        right=receiver_value,
                    ),
                    conditional,
                ]
            ),
        )

    def lower_long_string_concat(self, node, provenance: CallableProvenance):
        """Lower a long left-associated chain as one flat comma sequence."""
        leaves = self._left_chain_leaves(node)
        if len(leaves) < _FLAT_CHAIN_MIN_TERMS:
            return None
        result_type = self._session.type_of(node)
        c_type = self._types.render(result_type)
        declarations: list[IRVarDecl] = []
        sequence = []
        values = []
        leaf_types = []
        owned = []
        source_flow = provenance.plan_evaluation(leaves)
        for leaf in leaves:
            leaf_type = self._session.type_of(leaf) or result_type
            declaration = self._temporary("__btrc_concat_part", c_type)
            declarations.append(declaration)
            value = IRVar(name=declaration.name)
            values.append(value)
            leaf_types.append(leaf_type)
            entry = source_flow.entries.get(id(leaf), source_flow.incoming)
            with provenance.at_flow(entry):
                owned.append(self._ownership.lowered_result_is_owned(leaf, provenance=provenance))
        initial_pins = self._operand_order.source_order_pin_flags(leaves[:2], leaf_types[:2], owned[:2])
        accumulator_decl = self._temporary("__btrc_concat_acc", c_type)
        next_decl = self._temporary("__btrc_concat_next", c_type)
        result_decl = self._temporary("__btrc_concat_result", c_type)
        declarations.extend([accumulator_decl, next_decl, result_decl])
        accumulator = IRVar(name=accumulator_decl.name)
        next_value = IRVar(name=next_decl.name)
        result = IRVar(name=result_decl.name)
        self._evaluate_leaf(
            leaves[0],
            leaf_types[0],
            declarations[0],
            values[0],
            owned[0],
            initial_pins[0],
            declarations,
            sequence,
            provenance,
        )
        self._evaluate_leaf(
            leaves[1],
            leaf_types[1],
            declarations[1],
            values[1],
            owned[1],
            False,
            declarations,
            sequence,
            provenance,
        )
        sequence.append(IRBinOp(left=accumulator, op="=", right=self._concat_call(values[0], values[1])))
        self._register_cleanup(accumulator_decl, result_type, declarations, sequence, "__btrc_concat_acc_cleanup")
        self._release_leaf(values[0], leaf_types[0], bool(owned[0] or initial_pins[0]), sequence)
        self._release_leaf(values[1], leaf_types[1], owned[1], sequence)
        for index in range(2, len(values)):
            leaf = values[index]
            leaf_type = leaf_types[index]
            self._evaluate_leaf(
                leaves[index],
                leaf_type,
                declarations[index],
                leaf,
                owned[index],
                False,
                declarations,
                sequence,
                provenance,
            )
            sequence.append(IRBinOp(left=next_value, op="=", right=self._concat_call(accumulator, leaf)))
            sequence.extend(
                [
                    self._lifetime.release_value(accumulator, result_type),
                    IRBinOp(left=accumulator, op="=", right=IRLiteral(text="NULL")),
                ]
            )
            self._release_leaf(leaf, leaf_type, owned[index], sequence)
            sequence.extend(
                [
                    IRBinOp(left=accumulator, op="=", right=next_value),
                    IRBinOp(left=next_value, op="=", right=IRLiteral(text="NULL")),
                ]
            )
        sequence.extend(
            [
                IRBinOp(left=result, op="=", right=accumulator),
                IRBinOp(left=accumulator, op="=", right=IRLiteral(text="NULL")),
                result,
            ]
        )
        return IRStmtExpr(stmts=declarations, result=IRCommaExpr(expressions=sequence))

    def _left_chain_leaves(self, node):
        rights = []
        cursor = node
        while self._is_scalar_concat(cursor):
            rights.append(cursor.right)
            cursor = cursor.left
        rights.reverse()
        return [cursor, *rights]

    def _is_scalar_concat(self, node) -> bool:
        if not isinstance(node, BinaryExpr) or node.op != "+":
            return False
        types = self._analyzed.node_types
        return all(self._values.is_string(types.get(id(value))) for value in (node, node.left, node.right))

    def _temporary(self, prefix: str, c_type: str) -> IRVarDecl:
        declaration = IRVarDecl(
            c_type=CType(text=c_type), name=self._session.fresh_temp(prefix), init=IRLiteral(text="NULL")
        )
        self._session.function_declarations.append(declaration)
        return declaration

    def _register_cleanup(self, declaration, type_expr, declarations, sequence, prefix):
        self._lifetime.declare_managed_slot(declaration, type_expr)

    def _evaluate_leaf(
        self,
        node,
        type_expr,
        declaration,
        value,
        owned,
        pinned,
        declarations,
        sequence,
        provenance: CallableProvenance,
    ) -> None:
        sequence.append(
            IRBinOp(
                left=value,
                op="=",
                right=self.lower_expr(
                    node,
                    provenance,
                ),
            )
        )
        if pinned:
            sequence.append(self._lifetime.retain_value(value, type_expr))
        if owned or pinned:
            self._register_cleanup(declaration, type_expr, declarations, sequence, "__btrc_concat_part_cleanup")

    def _release_leaf(self, value, type_expr, owned: bool, sequence) -> None:
        if not owned:
            return
        sequence.extend(
            [self._lifetime.release_value(value, type_expr), IRBinOp(left=value, op="=", right=IRLiteral(text="NULL"))]
        )

    def _concat_call(self, left, right):
        self._session.require_helper("__btrc_strcat")
        self._session.require_helper("__btrc_string_adopt")
        return IRCall(
            callee="__btrc_string_adopt",
            args=[IRCall(callee="__btrc_strcat", args=[left, right], helper_ref="__btrc_strcat")],
            helper_ref="__btrc_string_adopt",
        )
