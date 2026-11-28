"""Cohesive exceptions IR lowering owner."""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Collection, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from src.compiler.python.abi.declarations import CONSUME, MUTATE, RETURN_ALIAS, RETURN_OPAQUE, UNKNOWN
from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.analyzer.flow import ControlFlowAnalyzer
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRBreak,
    IRCall,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRCxxNew,
    IRDeref,
    IRDesignation,
    IRDoWhile,
    IRExpr,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRGlobalDecl,
    IRGoto,
    IRIf,
    IRIndex,
    IRInitializerList,
    IRLabel,
    IRLiteral,
    IRModule,
    IRNode,
    IRObjectiveCMessage,
    IRParam,
    IRReturn,
    IRSizeof,
    IRStatementSequence,
    IRStmt,
    IRStmtExpr,
    IRSwitch,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from src.compiler.python.syntax.ast.generated import (
    Block,
    BreakStmt,
    CForStmt,
    ContinueStmt,
    DoWhileStmt,
    ElseBlock,
    ElseIf,
    ForInStmt,
    GotoStmt,
    IfStmt,
    ParallelForStmt,
    ReturnStmt,
    SwitchStmt,
    ThrowStmt,
    TryCatchStmt,
    TypeExpr,
    WhileStmt,
)

from .types import CodegenError, CTypeLowerer

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from .calls import (
        CallableFlowSnapshot,
        CallableMutationCapture,
        CallableProvenance,
        ExceptionalCallableCapture,
    )
    from .expressions import ExpressionLowerer
    from .ownership import CleanupScopeState, ManagedLifetimeLowerer, OwnershipLowerer, UnwindSlot
    from .session import LoweringSession, TryJumpFrame
# Every field name per dataclass type, or None for a type that is not one; the
# setjmp search reflects over each type once instead of once per node.
_SETJMP_SEARCH_FIELDS: dict[type, tuple[str, ...] | None] = {}
AliasState = dict["Storage", set["PointerOrigin"]]
_ASSIGNMENT_OPS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="})
_TYPE_QUALIFIERS = frozenset({"const", "volatile"})
_ARITHMETIC_TYPE_WORDS = frozenset(
    {"_Bool", "bool", "char", "double", "float", "int", "long", "short", "signed", "unsigned"}
)
OPAQUE_POINTER_DEPTH = -1


@dataclass(frozen=True)
class ExceptionBinding:
    """One catch-local value materialized by the statement owner."""

    name: str
    c_type: str
    type_expr: TypeExpr
    value: IRCall
    owned: bool


@dataclass(slots=True)
class TryCatchPlan:
    """Bounded transaction state for one structured try/catch lowering."""

    source: TryCatchStmt
    incoming: CallableFlowSnapshot
    finally_only: bool
    try_terminates: bool
    pending_name: str | None
    error_name: str
    statements: list[IRStmt] = field(default_factory=list)
    try_body: IRBlock | None = None
    try_flow: CallableFlowSnapshot | None = None
    exceptional_capture: ExceptionalCallableCapture | None = None
    exceptional_entry: CallableFlowSnapshot | None = None
    catch_body: IRBlock | None = None
    catch_flow: CallableFlowSnapshot | None = None
    catch_bindings: tuple[ExceptionBinding, ...] = ()
    continuation_flows: tuple[CallableFlowSnapshot, ...] = ()
    finally_body: IRBlock | None = None
    finally_capture: CallableMutationCapture | None = None
    finally_mutations: frozenset[str] = frozenset()
    finally_result: CallableFlowSnapshot | None = None
    jump_frame: TryJumpFrame | None = None
    user_try_falls_through: bool = True
    user_catch_falls_through: bool = True
    finally_falls_through: bool = True
    return_slot_managed: bool = False
    return_slot_is_thread: bool = False
    return_cleanup_exit: tuple[IRStmt, ...] = ()
    # Under error returns (section 2.7): the handler's entry label and the
    # label after it (``__btrc_catch``/``__btrc_try_end``, or for a
    # finally-only statement ``__btrc_finally_entry``/``__btrc_finally_body``),
    # and the jumps of the body that reach the handler.
    handler_label: str = ""
    resume_label: str = ""
    handler_jumps: tuple[IRGoto, ...] = ()


@dataclass(frozen=True)
class SetjmpCallEffects:
    catalog: FunctionEffectCatalog
    flow: PointerFlowResult


@dataclass(frozen=True)
class Storage:
    """One lexically resolved C object with exact or opaque pointer depth."""

    name: str
    identity: int
    kind: str
    pointer_depth: int = 0
    is_array: bool = False
    compiler_owned: bool = False

    @property
    def is_pointer(self) -> bool:
        return self.pointer_depth != 0

    @property
    def automatic(self) -> bool:
        return self.kind in {"automatic", "parameter"}


@dataclass(frozen=True)
class PointerOrigin:
    """A concrete object or relative pointee; negative depth is saturated."""

    storage: Storage
    depth: int = 0
    source_exposed: bool = False

    def deeper(self) -> PointerOrigin:
        if self.depth < 0 or self.storage.pointer_depth < 0:
            return self.saturated()
        return PointerOrigin(self.storage, self.depth + 1, self.source_exposed)

    def saturated(self) -> PointerOrigin:
        return PointerOrigin(self.storage, OPAQUE_POINTER_DEPTH, self.source_exposed)


@dataclass(frozen=True, order=True)
class ParameterEffect:
    index: int
    depth: int = 1


@dataclass(frozen=True)
class FunctionEffect:
    writes: frozenset[ParameterEffect] = frozenset()
    captures: frozenset[ParameterEffect] = frozenset()
    returns: frozenset[ParameterEffect] = frozenset()
    unknown_return: bool = False


class FunctionEffectCatalog:
    """Own fixed-point call effects for one structured IR module."""

    def __init__(
        self,
        function_names: set[str],
        external_effects: dict[str, FunctionEffect],
        tracked_external: set[str] | None = None,
    ) -> None:
        self._functions = {name: FunctionEffect() for name in function_names}
        self._external = dict(external_effects)
        # Externals whose summary another unit solves, and the ones consulted.
        self._tracked_external = tracked_external or set()
        self.consulted_external: set[str] | None = None
        # Definitions whose summary the flow being analyzed consulted.
        self.consulted: set[str] | None = None

    def resolve(self, callee: object, argument_count: int) -> FunctionEffect:
        """Resolve one call without exposing the catalog's mutable maps."""
        if isinstance(callee, str) and callee in self._functions:
            if self.consulted is not None:
                self.consulted.add(callee)
            return self._functions[callee]
        if isinstance(callee, str) and callee in self._external:
            if self.consulted_external is not None and callee in self._tracked_external:
                self.consulted_external.add(callee)
            return self._external[callee]
        if isinstance(callee, str):
            return self.hosted_effect(callee, argument_count) or self.unknown_effect(argument_count)
        return self.unknown_effect(argument_count)

    def summaries(self) -> dict[str, FunctionEffect]:
        """The current summary of every function this catalog defines."""
        return dict(self._functions)

    def external(self, name: str) -> FunctionEffect | None:
        """The summary this catalog assumes for a function defined elsewhere."""
        return self._external.get(name)

    def update_external(self, name: str, effect: FunctionEffect) -> None:
        """Adopt another unit's newer summary for a function defined there."""
        self._external[name] = effect

    def merge(self, name: str, effect: FunctionEffect) -> bool:
        """Join one inferred summary and report whether the fixed point moved."""
        current = self._functions[name]
        merged = FunctionEffect(
            writes=current.writes | effect.writes,
            captures=current.captures | effect.captures,
            returns=current.returns | effect.returns,
            unknown_return=current.unknown_return or effect.unknown_return,
        )
        if merged == current:
            return False
        self._functions[name] = merged
        return True

    @staticmethod
    def unknown_effect(argument_count: int) -> FunctionEffect:
        parameters = frozenset(ParameterEffect(index) for index in range(argument_count))
        return FunctionEffect(
            writes=parameters,
            captures=parameters,
            unknown_return=True,
        )

    @staticmethod
    def hosted_effect(name: str, argument_count: int) -> FunctionEffect | None:
        spec = HOSTED_ABI.function(name)
        if spec is None:
            return None
        if spec.parameters is None:
            return FunctionEffectCatalog.unknown_effect(argument_count)
        writes = set()
        captures = set()
        for index in range(argument_count):
            if index >= len(spec.parameters):
                writes.add(ParameterEffect(index))
                captures.add(ParameterEffect(index))
                continue
            parameter = spec.parameters[index]
            if parameter.pointer_depth == 0:
                continue
            effect = spec.effects[index]
            if effect in {MUTATE, CONSUME, UNKNOWN}:
                writes.add(ParameterEffect(index))
            if effect in {CONSUME, UNKNOWN}:
                captures.add(ParameterEffect(index))
        returns = set()
        if spec.return_effect == RETURN_ALIAS and spec.return_alias_parameter is not None:
            returns.add(ParameterEffect(spec.return_alias_parameter))
        return FunctionEffect(
            writes=frozenset(writes),
            captures=frozenset(captures),
            returns=frozenset(returns),
            unknown_return=spec.return_effect == RETURN_OPAQUE,
        )

    @staticmethod
    def external_effect(
        declaration: IRFunctionDecl,
        type_facts: PointerTypeFacts,
    ) -> FunctionEffect:
        hosted = FunctionEffectCatalog.hosted_effect(declaration.name, len(declaration.params))
        if hosted is not None:
            return hosted
        pointers = frozenset(
            ParameterEffect(index)
            for index, parameter in enumerate(declaration.params)
            if type_facts.is_pointer(parameter.c_type)
        )
        return FunctionEffect(
            writes=pointers,
            captures=pointers,
            returns=pointers if type_facts.is_pointer(declaration.return_type) else frozenset(),
            unknown_return=type_facts.is_pointer(declaration.return_type),
        )


@dataclass
class PointerFlowResult:
    writes: dict[int, set[PointerOrigin]] = field(default_factory=dict)
    origins: dict[int, set[PointerOrigin]] = field(default_factory=dict)
    storages: dict[int, Storage] = field(default_factory=dict)
    captures: set[PointerOrigin] = field(default_factory=set)
    returns: set[PointerOrigin] = field(default_factory=set)
    unknown_pointer_values: set[Storage] = field(default_factory=set)

    def record_origins(self, value: object, origins) -> set[PointerOrigin]:
        result = set(origins)
        if result:
            self.origins.setdefault(id(value), set()).update(result)
        return result

    def record_write(self, value: object, origins) -> None:
        self.writes.setdefault(id(value), set()).update(origins)


class _MutationCollector:
    def __init__(self, effects: SetjmpCallEffects) -> None:
        self.flow = effects.flow
        self.storages: set[Storage] = set()

    def block(self, block: IRBlock | None, bound=None) -> None:
        if block is None:
            return
        local = set(bound or ())
        for statement in block.stmts:
            self._statement(statement, local)

    def _record(self, value, bound) -> None:
        for origin in self.flow.writes.get(id(value), ()):
            if origin.depth == 0 and origin.storage.identity not in bound:
                self.storages.add(origin.storage)

    def _expression(self, value, bound) -> None:
        if value is None:
            return
        self._record(value, bound)
        if isinstance(value, IRSizeof):
            return
        if isinstance(value, IRStmtExpr):
            local = set(bound)
            for statement in value.stmts:
                self._statement(statement, local)
            self._expression(value.result, local)
            return
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                child = getattr(value, field.name)
                items = child if isinstance(child, (list, tuple)) else (child,)
                for item in items:
                    # IRCompoundLiteral entries are (name, value) pairs.
                    for element in item if isinstance(item, tuple) else (item,):
                        self._expression(element, bound)

    def _declaration(self, declaration, bound) -> None:
        self._expression(declaration.array_size, bound)
        storage = self.flow.storages.get(id(declaration))
        if storage is not None:
            bound.add(storage.identity)
        self._expression(declaration.init, bound)

    def _statement(self, statement, bound) -> None:
        if isinstance(statement, (IRGoto, IRLabel)):
            return
        self._record(statement, bound)
        if isinstance(statement, IRVarDecl):
            self._declaration(statement, bound)
        elif isinstance(statement, IRIf):
            self._expression(statement.condition, bound)
            self.block(statement.then_block, bound)
            self.block(statement.else_block, bound)
        elif isinstance(statement, (IRWhile, IRDoWhile)):
            self._expression(statement.condition, bound)
            self.block(statement.body, bound)
        elif isinstance(statement, IRFor):
            local = set(bound)
            if isinstance(statement.init, IRVarDecl):
                self._declaration(statement.init, local)
            else:
                self._expression(statement.init, local)
            self._expression(statement.condition, local)
            self._expression(statement.update, local)
            self.block(statement.body, local)
        elif isinstance(statement, IRSwitch):
            self._expression(statement.value, bound)
            for case in statement.cases:
                local = set(bound)
                self._expression(case.value, local)
                for child in case.body:
                    self._statement(child, local)
        elif isinstance(statement, IRBlock):
            self.block(statement, bound)
        else:
            self._expression(statement, bound)


class JumpContinuation:
    """Jump edges within one C statement list, excluding nested callables."""

    def __init__(self, statements: Sequence[IRStmt]) -> None:
        self.statements = statements

    @classmethod
    def _targets(cls, statement) -> set[str]:
        if isinstance(statement, IRGoto):
            return {statement.name}
        children = ()
        if isinstance(statement, IRBlock):
            children = statement.stmts
        elif isinstance(statement, IRIf):
            children = (statement.then_block, statement.else_block)
        elif isinstance(statement, (IRFor, IRWhile, IRDoWhile)):
            children = (statement.body,)
        elif isinstance(statement, IRSwitch):
            children = tuple(child for case in statement.cases for child in case.body)
        return set().union(*(cls._targets(child) for child in children))

    def backward(self, position: int) -> bool:
        name = self.statements[position].name
        return any(name in self._targets(statement) for statement in self.statements[position + 1 :])

    def start(self, position: int) -> int:
        labels = {
            statement.name: index
            for index, statement in enumerate(self.statements[: position + 1])
            if isinstance(statement, IRLabel)
        }
        if not labels:
            return position + 1
        start = position
        while start > 0:
            targets = set().union(*(self._targets(statement) for statement in self.statements[start:]))
            earlier = min((index for name, index in labels.items() if name in targets), default=start)
            if earlier >= start:
                break
            start = earlier
        return start if start < position else position + 1


class PointerFlow:
    """Interpret pointer values while retaining structured storage identity."""

    def __init__(
        self,
        function: IRFunctionDef,
        globals_by_name: Mapping[str, Storage],
        type_facts: PointerTypeFacts,
        effect_catalog: FunctionEffectCatalog,
    ) -> None:
        self.function = function
        self.type_facts = type_facts
        self._effect_catalog = effect_catalog
        self.result = PointerFlowResult()
        self.bindings = dict(globals_by_name)
        self.parameters: list[Storage] = []
        self.state: AliasState = {}
        self._pending_jumps: dict[str, AliasState] = {}
        self._binding_scopes: list[Mapping[str, Storage]] = []
        for parameter in function.params:
            storage = Storage(
                name=parameter.name,
                identity=id(parameter),
                kind="parameter",
                pointer_depth=self.type_facts.pointer_depth(parameter.c_type),
                compiler_owned=ExceptionLowerer.compiler_storage_name(parameter.name),
            )
            self.bindings[parameter.name] = storage
            self.parameters.append(storage)
            self.result.storages[id(parameter)] = storage
            if storage.is_pointer:
                self.state[storage] = {PointerOrigin(storage, depth=1)}

    def run(self) -> PointerFlowResult:
        self.state = self._block(self.function.body, self.state, scoped=False)
        return self.result

    def _resolve(self, name: str) -> Storage | None:
        return self.bindings.get(name)

    def _declare(self, declaration: IRVarDecl) -> Storage:
        kind = "static" if declaration.is_static else "extern" if declaration.is_extern else "automatic"
        storage = Storage(
            name=declaration.name,
            identity=id(declaration),
            kind=kind,
            pointer_depth=self.type_facts.pointer_depth(declaration.c_type),
            is_array=declaration.array_size is not None or declaration.is_unsized_array,
            compiler_owned=ExceptionLowerer.compiler_storage_name(declaration.name),
        )
        self.bindings[declaration.name] = storage
        self.result.storages[id(declaration)] = storage
        return storage

    def _block(self, block: IRBlock | None, state: AliasState, *, scoped: bool = True) -> AliasState:
        if block is None:
            return state
        saved_bindings = dict(self.bindings)
        current = ExceptionLowerer._copy_state(state)
        self._binding_scopes.append(saved_bindings)
        try:
            current = self._sequence(block.stmts, current)
        finally:
            self._binding_scopes.pop()
        if not scoped:
            return current
        self.bindings = saved_bindings
        visible = set(saved_bindings.values())
        return {storage: origins for storage, origins in current.items() if storage in visible}

    def _pending_at(self, name: str, bindings: Mapping[str, Storage]) -> AliasState:
        bound = set(bindings.values()).union(*(scope.values() for scope in self._binding_scopes))
        return {
            storage: set(origins) for storage, origins in self._pending_jumps.get(name, {}).items() if storage in bound
        }

    def _sequence(self, statements: Sequence[IRStmt], state: AliasState, start: int = 0) -> AliasState:
        current = state
        for position in range(start, len(statements)):
            statement = statements[position]
            entry = ExceptionLowerer._copy_state(current) if isinstance(statement, IRLabel) else None
            current = self._statement(statement, current)
            if not isinstance(statement, IRLabel) or not JumpContinuation(statements).backward(position):
                continue
            bindings = dict(self.bindings)
            header = ExceptionLowerer._copy_state(current)
            for _ in range(16):
                self.bindings = dict(bindings)
                current = self._sequence(statements, ExceptionLowerer._copy_state(header), position + 1)
                updated = ExceptionLowerer._join_states(entry, self._pending_at(statement.name, bindings))
                if updated == header:
                    return current
                header = updated
            self.bindings = dict(bindings)
            return self._sequence(statements, self._widen(header), position + 1)
        return current

    def _statement(self, statement, state: AliasState) -> AliasState:
        self.state = state
        if isinstance(statement, IRGoto):
            self._pending_jumps[statement.name] = ExceptionLowerer._join_states(
                self._pending_jumps.get(statement.name, {}), state
            )
            return {}
        if isinstance(statement, IRLabel):
            return ExceptionLowerer._join_states(state, self._pending_at(statement.name, self.bindings))
        if isinstance(statement, IRVarDecl):
            current = self._expression(statement.array_size, state)[1]
            storage = self._declare(statement)
            origins, current = self._expression(statement.init, current)
            if storage.is_pointer and (not storage.is_array):
                current[storage] = set(origins)
                if origins and (not storage.automatic):
                    self.result.captures.update(origins)
            elif origins:
                self.result.captures.update(origins)
            return current
        if isinstance(statement, IRAssign):
            return self._assignment(statement, statement.target, statement.value, state)
        if isinstance(statement, IRReturn):
            origins, current = self._expression(statement.value, state)
            self.result.returns.update(origins)
            return current
        if isinstance(statement, IRExprStmt):
            return self._expression(statement.expr, state)[1]
        if isinstance(statement, IRIf):
            _, current = self._expression(statement.condition, state)
            left = self._block(statement.then_block, ExceptionLowerer._copy_state(current))
            right = self._block(statement.else_block, ExceptionLowerer._copy_state(current))
            return ExceptionLowerer._join_states(left, right)
        if isinstance(statement, (IRWhile, IRDoWhile)):
            return self._loop(statement, state)
        if isinstance(statement, IRFor):
            return self._for(statement, state)
        if isinstance(statement, IRSwitch):
            return self._switch(statement, state)
        if isinstance(statement, IRBlock):
            return self._block(statement, state)
        return state

    def _loop(self, statement, state: AliasState) -> AliasState:
        entry = ExceptionLowerer._copy_state(state)
        header = ExceptionLowerer._copy_state(state)
        for _ in range(16):
            _, conditioned = self._expression(statement.condition, ExceptionLowerer._copy_state(header))
            body = self._block(statement.body, conditioned)
            updated = ExceptionLowerer._join_states(entry, body)
            if updated == header:
                return updated
            header = updated
        return self._widen(header)

    def _for(self, statement: IRFor, state: AliasState) -> AliasState:
        saved_bindings = dict(self.bindings)
        self._binding_scopes.append(saved_bindings)
        current = (
            self._statement(statement.init, state)
            if statement.init is not None
            else ExceptionLowerer._copy_state(state)
        )
        entry = ExceptionLowerer._copy_state(current)
        header = ExceptionLowerer._copy_state(current)
        for _ in range(16):
            _, conditioned = self._expression(statement.condition, ExceptionLowerer._copy_state(header))
            body = self._block(statement.body, conditioned)
            _, back = self._expression(statement.update, body)
            updated = ExceptionLowerer._join_states(entry, back)
            if updated == header:
                break
            header = updated
        else:
            header = self._widen(header)
        self.bindings = saved_bindings
        self._binding_scopes.pop()
        visible = set(saved_bindings.values())
        return {storage: origins for storage, origins in header.items() if storage in visible}

    def _switch(self, statement: IRSwitch, state: AliasState) -> AliasState:
        _, entry = self._expression(statement.value, state)
        exits = [ExceptionLowerer._copy_state(entry)]
        fallthrough = None
        for case in statement.cases:
            start = ExceptionLowerer._join_states(entry, fallthrough or {})
            _, start = self._expression(case.value, start)
            output = self._block(IRBlock(case.body), start)
            if case.falls_through:
                fallthrough = output
            else:
                exits.append(output)
                fallthrough = None
        if fallthrough is not None:
            exits.append(fallthrough)
        return ExceptionLowerer._join_states(*exits)

    @staticmethod
    def _widen(state: AliasState) -> AliasState:
        all_origins = set().union(*state.values()) if state else set()
        return {storage: set(all_origins if storage.is_pointer else origins) for storage, origins in state.items()}

    def _expression(self, value, state):
        if value is None or isinstance(value, (IRLiteral, IRFunctionRef)):
            return (set(), state)
        if isinstance(value, IRVar):
            storage = self._resolve(value.name)
            if value.array_storage_known and value.array_storage_root:
                storage = self._resolve(value.array_storage_root)
                origins = {PointerOrigin(storage, source_exposed=True)} if storage else set()
            elif storage is not None and storage.is_array:
                origins = {PointerOrigin(storage, source_exposed=True)}
            else:
                origins = set(state.get(storage, ())) if storage is not None and storage.is_pointer else set()
            return (self.result.record_origins(value, origins), state)
        if isinstance(value, IRAddressOf):
            _, current = self._expression(value.expr, state)
            origins = {
                PointerOrigin(origin.storage, origin.depth, origin.source_exposed or value.source_expression)
                for origin in self._locations(value.expr, current)
            }
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRDeref):
            child, current = self._expression(value.expr, state)
            return (self.result.record_origins(value, self._load(child, current)), current)
        if isinstance(value, IRCast):
            origins, current = self._expression(value.expr, state)
            target_depth = self.type_facts.pointer_depth(value.target_type)
            if target_depth == 0:
                if origins and (not self._is_void_cast(value.target_type)):
                    self.result.captures.update(origins)
                origins = set()
            else:
                origins = {
                    origin.saturated() if self._cast_widens(origin, target_depth) else origin for origin in origins
                }
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRCommaExpr):
            origins: set[PointerOrigin] = set()
            current = state
            for expression in value.expressions:
                origins, current = self._expression(expression, current)
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRStmtExpr):
            current = state
            for statement in value.stmts:
                current = self._statement(statement, current)
            origins, current = self._expression(value.result, current)
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRTernary):
            _, current = self._expression(value.condition, state)
            left, left_state = self._expression(value.true_expr, self._copy(current))
            right, right_state = self._expression(value.false_expr, self._copy(current))
            return (self.result.record_origins(value, left | right), self._join(left_state, right_state))
        if isinstance(value, IRCall):
            return self._call(value, state)
        if isinstance(value, IRBinOp):
            if value.op in _ASSIGNMENT_OPS:
                current = self._assignment(value, value.left, value.right, state, op=value.op)
                origins = self.result.origins.get(id(value.right), set()) if value.op == "=" else set()
                return (self.result.record_origins(value, origins), current)
            if value.op in {"&&", "||", "??"}:
                left, current = self._expression(value.left, state)
                right, right_state = self._expression(value.right, self._copy(current))
                origins = left | right if value.op == "??" else set()
                return (self.result.record_origins(value, origins), self._join(current, right_state))
            left, current = self._expression(value.left, state)
            right, current = self._expression(value.right, current)
            origins = left | right if value.op in {"+", "-"} else set()
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRUnaryOp):
            origins, current = self._expression(value.operand, state)
            if value.op in {"++", "--"}:
                self.result.record_write(value, self._locations(value.operand, current))
            if value.op == "!":
                origins = set()
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRSizeof):
            return (self.result.record_origins(value, ()), state)
        if isinstance(value, IRFieldAccess):
            _, current = self._expression(value.obj, state)
            if value.array_storage_known and value.array_storage_root:
                storage = self._resolve(value.array_storage_root)
                origins = {PointerOrigin(storage, source_exposed=True)} if storage else set()
            else:
                origins = set()
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, IRIndex):
            _, current = self._expression(value.obj, state)
            _, current = self._expression(value.index, current)
            return (self.result.record_origins(value, ()), current)
        if isinstance(value, IRDesignation):
            # A designator's index is a folded literal; the value carries the origins.
            _, current = self._expression(value.index, state)
            origins, current = self._expression(value.value, current)
            return (self.result.record_origins(value, origins), current)
        if isinstance(value, (IRInitializerList, IRCompoundLiteral)):
            origins: set[PointerOrigin] = set()
            current = state
            children = value.elements if isinstance(value, IRInitializerList) else [item for _, item in value.fields]
            for child in children:
                child_origins, current = self._expression(child, current)
                origins.update(child_origins)
            return (self.result.record_origins(value, origins), current)
        current = state
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                child = getattr(value, field.name)
                items = child if isinstance(child, (list, tuple)) else (child,)
                for item in items:
                    _, current = self._expression(item, current)
        return (self.result.record_origins(value, ()), current)

    def _assignment(self, node, target, value, state, *, op="="):
        _, current = self._expression(target, state)
        origins, current = self._expression(value, current)
        locations = self._locations(target, current)
        self.result.record_write(node, locations)
        if op != "=":
            return current
        local_pointers = {
            origin.storage
            for origin in locations
            if origin.depth == 0 and origin.storage.is_pointer and (not origin.storage.is_array)
        }
        exact_local = len(locations) == 1 and len(local_pointers) == 1
        if exact_local:
            destination = next(iter(local_pointers))
            current[destination] = set(origins)
            if not destination.automatic:
                self.result.captures.update(origins)
        elif local_pointers and len(local_pointers) == len(locations):
            for storage in local_pointers:
                current.setdefault(storage, set()).update(origins)
        elif origins:
            self.result.captures.update(origins)
        return current

    def _call(self, call: IRCall, state):
        current = state
        if not isinstance(call.callee, str):
            _, current = self._expression(call.callee, current)
        for argument in call.args:
            _, current = self._expression(argument, current)
        effect = self._effect_catalog.resolve(call.callee, len(call.args))
        writes = set()
        for item in effect.writes:
            if item.index < len(call.args):
                writes.update(self._argument_targets(call.args[item.index], item.depth, current))
        self.result.record_write(call, writes)
        for origin in writes:
            storage = origin.storage
            if origin.depth == 0 and storage.is_pointer and (not storage.is_array):
                current[storage] = set()
                if origin.source_exposed and (not storage.compiler_owned):
                    self.result.unknown_pointer_values.add(storage)
        for item in effect.captures:
            if item.index < len(call.args):
                self.result.captures.update(self._argument_targets(call.args[item.index], item.depth, current))
        origins = set()
        for item in effect.returns:
            if item.index < len(call.args):
                origins.update(self._argument_targets(call.args[item.index], item.depth, current))
        if effect.unknown_return:
            for argument in call.args:
                origins.update(self.result.origins.get(id(argument), ()))
        return (self.result.record_origins(call, origins), current)

    def _argument_targets(self, argument, depth, state):
        origins = set(self.result.origins.get(id(argument), ()))
        if depth < 0:
            saturated = set()
            frontier = origins
            while frontier:
                expandable = set()
                for origin in frontier:
                    concrete = origin.saturated() if origin.depth > 0 else origin
                    if concrete not in saturated:
                        saturated.add(concrete)
                        expandable.add(origin)
                frontier = self._load(expandable, state)
            return saturated
        for _ in range(max(0, depth - 1)):
            origins = self._load(origins, state)
        return origins

    def _locations(self, value, state):
        if isinstance(value, IRVar):
            storage = self._resolve(value.name)
            return {PointerOrigin(storage)} if storage else set()
        if isinstance(value, IRFieldAccess) and value.arrow:
            return set(self.result.origins.get(id(value.obj), ()))
        if isinstance(value, (IRIndex, IRDeref)):
            if value.storage_root_known and value.storage_root:
                storage = self._resolve(value.storage_root)
                return {PointerOrigin(storage)} if storage else set()
            if value.storage_root_known or isinstance(value, IRDeref):
                child = value.obj if isinstance(value, IRIndex) else value.expr
                return set(self.result.origins.get(id(child), ()))
        root = value.direct_storage_root()
        storage = self._resolve(root) if root else None
        return {PointerOrigin(storage)} if storage else set()

    @staticmethod
    def _copy(state):
        return {storage: set(origins) for storage, origins in state.items()}

    @staticmethod
    def _join(*states):
        result = {}
        for state in states:
            for storage, origins in state.items():
                result.setdefault(storage, set()).update(origins)
        return result

    @staticmethod
    def _load(origins, state):
        loaded = set()
        for origin in origins:
            if origin.depth < 0:
                loaded.add(origin)
            elif origin.depth > 0 and origin.storage.pointer_depth < 0:
                loaded.add(origin.saturated())
            elif 0 < origin.depth < origin.storage.pointer_depth:
                loaded.add(origin.deeper())
            elif origin.depth == 0 and origin.storage.is_pointer:
                loaded.update(state.get(origin.storage, ()))
        return loaded

    @staticmethod
    def _cast_widens(origin, target_depth):
        """Whether a cast invents pointee levels beyond an abstract origin."""
        if origin.depth <= 0:
            return False
        declared_depth = origin.storage.pointer_depth
        if target_depth < 0 or declared_depth < 0:
            return True
        remaining_depth = max(0, declared_depth - origin.depth + 1)
        return target_depth > remaining_depth

    def _is_void_cast(self, target_type):
        return self.type_facts.is_void(target_type)


@dataclass(frozen=True)
class PointerTypeFacts:
    aliases: frozenset[str]
    read_only_pointee_aliases: frozenset[str]
    alias_depths: dict[str, int]
    void_aliases: frozenset[str]

    def is_pointer(self, c_type: object) -> bool:
        return self.pointer_depth(c_type) != 0

    def pointer_depth(self, c_type: object) -> int:
        stars = ExceptionLowerer._pointer_stars(c_type)
        alias = ExceptionLowerer._alias_name(c_type, self.aliases)
        if stars == 0 and alias is not None and (alias in self.alias_depths):
            return self.alias_depths[alias]
        pointer_base = ExceptionLowerer._pointer_base_alias(c_type, self.aliases)
        if pointer_base is not None and pointer_base in self.alias_depths:
            stars += self.alias_depths[pointer_base]
        if stars == 0 and alias is not None:
            return OPAQUE_POINTER_DEPTH
        return stars

    def is_void(self, c_type: object) -> bool:
        text = str(c_type).strip()
        if "*" in text or any(character in text for character in "[]()"):
            return False
        words = [word for word in text.split() if word not in _TYPE_QUALIFIERS]
        return words == ["void"] or (len(words) == 1 and words[0] in self.void_aliases)


class _QualifierSafety:
    def __init__(
        self,
        parameters: Sequence[IRParam],
        inferred: set[int],
        globals_by_name: Mapping[str, IRGlobalDecl],
    ) -> None:
        self._parameters = parameters
        self._inferred = inferred
        self._globals = globals_by_name

    def block(self, block: IRBlock | None, inherited=()) -> None:
        if block is None:
            return
        visible = list(inherited)
        for statement in block.stmts:
            self._statement(statement, visible)

    def _resolve(self, name: str, visible):
        for declaration in reversed(visible):
            if declaration.name == name:
                return declaration
        for parameter in self._parameters:
            if parameter.name == name:
                return parameter
        return self._globals.get(name)

    def _reject(self, name: str, declaration) -> None:
        if id(declaration) not in self._inferred:
            return
        raise CodegenError(
            f"storage object '{name}' is modified across try/throw and requires volatile storage; its address or array decay requires unsupported layered pointer qualifiers"
        )

    def _expression(self, value: object, visible, *, parent=None, field_name="") -> None:
        if value is None:
            return
        if isinstance(value, IRStmtExpr):
            local = list(visible)
            for statement in value.stmts:
                self._statement(statement, local)
            self._expression(value.result, local)
            return
        if isinstance(value, IRAddressOf) and value.source_expression and (not isinstance(parent, IRSizeof)):
            root = value.expr.direct_storage_root()
            declaration = self._resolve(root, visible) if root else None
            if (
                declaration is not None
                and declaration.is_volatile
                and (not ExceptionLowerer.compiler_storage_name(root))
            ):
                self._reject(root, declaration)
        if isinstance(value, IRVar):
            declaration = self._resolve(value.name, visible)
            array_root = value.array_storage_root if value.array_storage_known else value.name
            array_declaration = self._resolve(array_root, visible)
            if (
                isinstance(array_declaration, (IRVarDecl, IRGlobalDecl))
                and array_declaration.is_volatile
                and (not ExceptionLowerer.compiler_storage_name(value.name))
                and (
                    value.array_storage_known
                    or array_declaration.array_size is not None
                    or array_declaration.is_unsized_array
                )
                and (not isinstance(parent, IRSizeof))
                and (not (isinstance(parent, IRIndex) and field_name == "obj"))
            ):
                self._reject(array_root, array_declaration)
            return
        if (
            isinstance(value, IRFieldAccess)
            and value.array_storage_known
            and value.array_storage_root
            and (not isinstance(parent, IRSizeof))
            and (not (isinstance(parent, IRIndex) and field_name == "obj"))
        ):
            declaration = self._resolve(value.array_storage_root, visible)
            if (
                declaration is not None
                and declaration.is_volatile
                and (not ExceptionLowerer.compiler_storage_name(value.array_storage_root))
            ):
                self._reject(value.array_storage_root, declaration)
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                child = getattr(value, field.name)
                if isinstance(child, (list, tuple)):
                    for item in child:
                        # IRCompoundLiteral entries are (name, value) pairs.
                        for element in item if isinstance(item, tuple) else (item,):
                            self._expression(element, visible, parent=value, field_name=field.name)
                else:
                    self._expression(child, visible, parent=value, field_name=field.name)

    def _declaration(self, declaration: IRVarDecl, visible) -> None:
        self._expression(declaration.array_size, visible)
        visible.append(declaration)
        self._expression(declaration.init, visible)

    def _statement(self, statement, visible) -> None:
        if isinstance(statement, (IRGoto, IRLabel)):
            return
        if isinstance(statement, IRVarDecl):
            self._declaration(statement, visible)
        elif isinstance(statement, IRIf):
            self._expression(statement.condition, visible)
            self.block(statement.then_block, visible)
            self.block(statement.else_block, visible)
        elif isinstance(statement, (IRWhile, IRDoWhile)):
            self._expression(statement.condition, visible)
            self.block(statement.body, visible)
        elif isinstance(statement, IRFor):
            local = list(visible)
            if isinstance(statement.init, IRVarDecl):
                self._declaration(statement.init, local)
            else:
                self._expression(statement.init, local)
            self._expression(statement.condition, local)
            self._expression(statement.update, local)
            self.block(statement.body, local)
        elif isinstance(statement, IRSwitch):
            self._expression(statement.value, visible)
            for case in statement.cases:
                local = list(visible)
                self._expression(case.value, local)
                for child in case.body:
                    self._statement(child, local)
        elif isinstance(statement, IRBlock):
            self.block(statement, visible)
        else:
            self._expression(statement, visible)


class _LexicalVisibilityPass:
    def __init__(
        self,
        parameters: Sequence[IRParam],
        effects: SetjmpCallEffects,
        *,
        body: IRBlock | None = None,
        scalar_aliases: frozenset[str] = frozenset(),
    ) -> None:
        self._parameters = parameters
        self._effects = effects
        self._scalar_aliases = scalar_aliases
        # Register candidates are judged only in a function that calls setjmp.
        self._addressed: set[str] | None = None
        if body is not None:
            self._addressed = set()
            self._addressed_names(body, self._addressed)
        self.inferred_volatile: set[int] = set()

    def _register_candidate(self, declaration) -> bool:
        """Whether GCC may hold this object in a register pseudo across setjmp.

        GCC's -Wclobbered judges pseudos after inlining, out-of-SSA coalescing
        and PHI copies, so a scalar initialized once (from a conditional, or a
        call that inlines into branches) or a never-assigned parameter can be
        reported when it shares a pseudo with another value. Every scalar or
        pointer object visible at the setjmp is therefore kept in memory. An
        addressed object already lives in memory and keeps its declared
        pointee type for the API that receives the address; arrays are memory,
        and aggregates keep the C11 modified-storage rule.
        """
        if self._addressed is None or declaration.name in self._addressed:
            return False
        storage = self._effects.flow.storages.get(id(declaration))
        if storage is None or (not storage.automatic) or storage.is_array:
            return False
        if isinstance(declaration, IRVarDecl) and (
            (not ExceptionLowerer._automatic(declaration))
            or declaration.array_size is not None
            or declaration.is_unsized_array
        ):
            return False
        return storage.is_pointer or ExceptionLowerer.arithmetic_type(declaration.c_type, self._scalar_aliases)

    def _qualify(self, declaration) -> None:
        if not declaration.is_volatile:
            self.inferred_volatile.add(id(declaration))
        declaration.is_volatile = True
        declaration.effective_is_volatile = True

    def qualify_generated_locals(self, value: object) -> None:
        """Qualify the generated temporaries GCC can report as clobbered.

        GCC's -Wclobbered judges register pseudos after -O2 coalescing, which
        may merge a generated temporary declared after a setjmp with a value
        live across it; large functions then warn about storage that is never
        live there. Qualify return temporaries of a setjmp function, generated
        pointer storage inside a try or handler, and every generated local
        inside a try that encloses another try. Volatile storage is never
        coalesced. Arrays are memory already, and a local whose address is
        taken lives in memory and keeps
        its declared pointee type for the API that receives the address.
        """
        addressed: set[str] = set()
        self._addressed_names(value, addressed)
        self._qualify_generated(value, addressed, nested=False, protected=False)

    def _addressed_names(self, value: object, addressed: set[str]) -> None:
        if isinstance(value, IRAddressOf) and isinstance(value.expr, IRExpr):
            root = value.expr.direct_storage_root()
            if root:
                addressed.add(root)
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                self._addressed_names(getattr(value, field.name), addressed)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._addressed_names(item, addressed)

    def _qualify_generated(self, value: object, addressed: set[str], *, nested: bool, protected: bool) -> None:
        if isinstance(value, IRVarDecl):
            storage = self._effects.flow.storages.get(id(value))
            pointer_in_region = protected and storage is not None and storage.is_pointer
            if (
                ExceptionLowerer.compiler_storage_name(value.name)
                and (nested or pointer_in_region or value.name.startswith("__btrc_ret_"))
                and ExceptionLowerer._automatic(value)
                and value.array_size is None
                and not value.is_unsized_array
                and value.name not in addressed
            ):
                self._qualify(value)
        if (
            isinstance(value, IRIf)
            and ExceptionLowerer.contains_setjmp(value.condition)
            and (
                ExceptionLowerer.contains_setjmp(value.then_block) or ExceptionLowerer.contains_setjmp(value.else_block)
            )
        ):
            # A try whose protected or handler region holds another try.
            nested = True
        if isinstance(value, IRIf) and ExceptionLowerer.contains_setjmp(value.condition):
            protected = True
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                self._qualify_generated(getattr(value, field.name), addressed, nested=nested, protected=protected)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._qualify_generated(item, addressed, nested=nested, protected=protected)

    def block(self, block: IRBlock | None, inherited=()) -> None:
        if block is None:
            return
        visible = list(inherited)
        for index, statement in enumerate(block.stmts):
            if ExceptionLowerer.contains_setjmp(statement):
                continuation = IRBlock(stmts=block.stmts[JumpContinuation(block.stmts).start(index) :])
                self._mark_visible(visible, ExceptionLowerer.mutated_names(continuation, effects=self._effects))
            self._statement(statement, visible)

    @staticmethod
    def _append_visible(visible, declaration, hoist_sink=None) -> None:
        if all(existing is not declaration for existing in visible):
            visible.append(declaration)
        if hoist_sink is not None and all(existing is not declaration for existing in hoist_sink):
            hoist_sink.append(declaration)

    def _mark_visible(self, visible, modified=None) -> None:
        if modified is None:
            remaining = {
                *(id(parameter) for parameter in self._parameters),
                *(id(declaration) for declaration in visible),
            }
        else:
            remaining = {storage.identity for storage in modified}
        remaining.update(
            id(declaration) for declaration in visible if ExceptionLowerer.compiler_storage_name(declaration.name)
        )
        remaining.update(id(declaration) for declaration in visible if self._register_candidate(declaration))
        remaining.update(id(parameter) for parameter in self._parameters if self._register_candidate(parameter))
        for declaration in reversed(visible):
            if id(declaration) in remaining:
                if ExceptionLowerer._automatic(declaration):
                    self._qualify(declaration)
                remaining.remove(id(declaration))
        for parameter in self._parameters:
            if id(parameter) in remaining:
                self._qualify(parameter)

    def _prepare_hoists(self, value: object, visible, modified=None, hoist_sink=None) -> None:
        """Model declarations emitted while the emitter pre-renders an expression."""
        if isinstance(value, IRStmtExpr):
            for statement in value.stmts:
                if isinstance(statement, IRVarDecl):
                    self._prepare_declaration(statement, visible, modified, hoist_sink)
            self._prepare_hoists(value.result, visible, modified, hoist_sink)
            return
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                self._prepare_hoists(getattr(value, field.name), visible, modified, hoist_sink)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._prepare_hoists(item, visible, modified, hoist_sink)

    def _scan_expression(self, value: object, visible, modified=None, *, parent=None, field_name="") -> None:
        if isinstance(value, IRCall) and value.callee == "setjmp":
            self._mark_visible(visible, modified)
            return
        if isinstance(value, IRStmtExpr):
            self._scan_expression(value.result, visible, modified, parent=parent, field_name=field_name)
            return
        if dataclasses.is_dataclass(value):
            for field in dataclasses.fields(value):
                child = getattr(value, field.name)
                if isinstance(child, (list, tuple)):
                    for item in child:
                        self._scan_expression(item, visible, modified, parent=value, field_name=field.name)
                else:
                    self._scan_expression(child, visible, modified, parent=value, field_name=field.name)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._scan_expression(item, visible, modified, parent=parent, field_name=field_name)

    def _prepare_declaration(self, declaration, visible, modified=None, hoist_sink=None) -> None:
        self._prepare_hoists(declaration.array_size, visible, modified, hoist_sink)
        self._prepare_hoists(declaration.init, visible, modified, hoist_sink)
        self._scan_expression(declaration.array_size, visible, modified)
        self._append_visible(visible, declaration, hoist_sink)
        self._scan_expression(declaration.init, visible, modified)

    def _process_expression(self, value, visible, modified=None, hoist_sink=None) -> None:
        self._prepare_hoists(value, visible, modified, hoist_sink)
        self._scan_expression(value, visible, modified)

    def _simple(self, visible, *expressions) -> None:
        for expression in expressions:
            self._prepare_hoists(expression, visible)
        for expression in expressions:
            self._scan_expression(expression, visible)

    def _statement(self, statement, visible) -> None:
        if isinstance(statement, IRVarDecl):
            self._prepare_declaration(statement, visible)
        elif isinstance(statement, (IRGoto, IRLabel)):
            return
        elif isinstance(statement, IRAssign):
            self._simple(visible, statement.target, statement.value)
        elif isinstance(statement, IRReturn):
            self._simple(visible, statement.value)
        elif isinstance(statement, IRExprStmt):
            self._simple(visible, statement.expr)
        elif isinstance(statement, IRIf):
            modified = (
                ExceptionLowerer.mutated_names(statement.then_block, effects=self._effects)
                | ExceptionLowerer.mutated_names(statement.else_block, effects=self._effects)
                if ExceptionLowerer.contains_setjmp(statement.condition)
                else None
            )
            self._process_expression(statement.condition, visible, modified)
            self.block(statement.then_block, visible)
            self.block(statement.else_block, visible)
        elif isinstance(statement, IRWhile):
            if ExceptionLowerer.contains_setjmp(statement):
                self._mark_visible(visible, ExceptionLowerer.loop_mutated_names(statement, effects=self._effects))
            self._simple(visible, statement.condition)
            self.block(statement.body, visible)
        elif isinstance(statement, IRDoWhile):
            if ExceptionLowerer.contains_setjmp(statement):
                self._mark_visible(visible, ExceptionLowerer.loop_mutated_names(statement, effects=self._effects))
            self._process_expression(statement.condition, visible)
            self.block(statement.body, visible)
        elif isinstance(statement, IRFor):
            self._for(statement, visible)
        elif isinstance(statement, IRSwitch):
            self._simple(visible, statement.value)
            for index, case in enumerate(statement.cases):
                case_visible = list(visible)
                self._simple(case_visible, case.value)
                case_block = IRBlock(stmts=case.body)
                if ExceptionLowerer.contains_setjmp(case_block) and case.falls_through:
                    self._mark_visible(
                        case_visible,
                        ExceptionLowerer.switch_fallthrough_mutated_names(statement, index, effects=self._effects),
                    )
                self.block(case_block, case_visible)
        elif isinstance(statement, IRBlock):
            self.block(statement, visible)

    def _for(self, statement, visible) -> None:
        if isinstance(statement.init, IRVarDecl):
            self._prepare_hoists(statement.init.array_size, visible, hoist_sink=visible)
            self._prepare_hoists(statement.init.init, visible, hoist_sink=visible)
        else:
            for expression in ExceptionLowerer._statement_expressions(statement.init):
                self._prepare_hoists(expression, visible, hoist_sink=visible)
        self._prepare_hoists(statement.condition, visible, hoist_sink=visible)
        self._prepare_hoists(statement.update, visible, hoist_sink=visible)
        loop_visible = list(visible)
        if isinstance(statement.init, IRVarDecl):
            self._scan_expression(statement.init.array_size, visible)
            self._append_visible(loop_visible, statement.init)
            self._scan_expression(statement.init.init, loop_visible)
        else:
            for expression in ExceptionLowerer._statement_expressions(statement.init):
                self._scan_expression(expression, loop_visible)
        if ExceptionLowerer.contains_setjmp(statement):
            self._mark_visible(loop_visible, ExceptionLowerer.loop_mutated_names(statement, effects=self._effects))
        self._scan_expression(statement.condition, loop_visible)
        self._scan_expression(statement.update, loop_visible)
        self.block(statement.body, loop_visible)


class _PlacementRefused(Exception):
    """A statement breaks an obligation of section 2.6; reported with its function."""

    def __init__(self, template: str, node: IRNode) -> None:
        super().__init__(template)
        self.template = template
        self.node = node


class ErrorGuardPlacement:
    """Put the guarded calls of lowered statements in statement position (section 2.6).

    Stage 4 lowers a statement first. Then, only if the statement holds a call
    the callee table guards, this owner rewrites it into a statement list in C
    evaluation order as the emitter prints it (post-order, children left to
    right), and follows each such call's statement with its guard: a jump to
    the pad stage covering the innermost scope's slots declared before it. A
    rewritten statement's statement-expression declarations come first, as the
    emitter hoists them. Nested statement bodies are not entered: each was
    placed when its own scope lowered it.

    A guarded call whose value a larger expression uses is held in a temporary
    of the C type its typed lowerer recorded (G1); ``&&`` and ``||`` hold their
    value in a ``bool`` and a conditional in the type recorded for it (G2).
    """

    CALL_RESULT = "__btrc_call_result"
    COND_VALUE = "__btrc_cond_value"
    LOOP_FIRST = "__btrc_loop_first"
    RETAIN_SCRATCH = "__btrc_retain_scratch"
    REORDER = "internal compiler error: guard placement would reorder evaluation in '{function}'"
    CONDITIONAL = "internal compiler error: conditional operand in '{function}' needs statement position"
    UNTYPED = "internal compiler error: the value of guarded call '{callee}' in '{function}' has no recorded type"
    SLOT_ORDER = "internal compiler error: error-return slots declared out of order in '{function}'"
    _ASSIGNMENTS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="})

    def __init__(self, session: LoweringSession, cleanup_scope: CleanupScopeState) -> None:
        self._session = session
        self._scope = cleanup_scope
        self._slots: list[str] = []
        self._declared = 0
        self._pending_slots: set[str] = set()
        self._nesting = 0
        # The first refused statement's obligation and node, reported once the
        # function that holds it is known.
        self.refused: _PlacementRefused | None = None

    # -- entry ------------------------------------------------------------------

    def place(self, statements: list[IRStmt], start: int = 0, first_slot: int | None = None) -> None:
        """Place ``statements[start:]``, lowered when ``first_slot`` of the
        innermost scope's slots were declared (by default all of them)."""
        scope = self._scope
        if not scope.error_return or start >= len(statements):
            return
        tail = statements[start:]
        if not any(self._statement_holds(statement) for statement in tail):
            return
        self._slots = scope.slot_names()
        self._declared = len(self._slots) if first_slot is None else first_slot
        self._pending_slots = set()
        placed: list[IRStmt] = []
        for statement in tail:
            if not self._statement_holds(statement):
                self._note_statement(statement)
                placed.append(statement)
                continue
            out: list[IRStmt] = []
            try:
                self._statement(statement, out)
            except _PlacementRefused as refused:
                if self.refused is None:
                    self.refused = refused
                out = [statement]
            placed.extend(out)
        statements[start:] = placed

    # -- what needs placing -----------------------------------------------------

    def holds(self, expression: object) -> bool:
        """Whether ``expression`` evaluates a guarded call with no guard yet."""
        return any(self._scope.unplaced(node) for node in self._evaluated(expression))

    def _statement_holds(self, statement: object) -> bool:
        """Whether ``statement`` evaluates an unplaced guarded call, itself or in
        a nested statement list outside the pads there."""
        if any(self.holds(expression) for expression in self._shallow(statement)):
            return True
        return any(
            self._statement_holds(nested)
            for statements in self.nested_lists(statement)
            for nested in self.outside_pads(statements)
        )

    @staticmethod
    def nested_lists(statement: object) -> list[list[IRStmt]]:
        """The statement lists directly inside ``statement``."""
        if isinstance(statement, IRBlock):
            return [statement.stmts]
        if isinstance(statement, IRIf):
            return [block.stmts for block in (statement.then_block, statement.else_block) if block is not None]
        if isinstance(statement, (IRWhile, IRDoWhile, IRFor)):
            return [statement.body.stmts] if statement.body is not None else []
        if isinstance(statement, IRSwitch):
            return [case.body for case in statement.cases]
        return []

    @staticmethod
    def outside_pads(statements: list[IRStmt]) -> list[IRStmt]:
        """The statements of a list that are not in a pad: a pad runs from a
        stage label to the label after the pad region, or to the list's end."""
        kept: list[IRStmt] = []
        pad = False
        for statement in statements:
            if isinstance(statement, IRLabel):
                if statement.name.startswith("__btrc_unwind_"):
                    pad = True
                elif statement.name.startswith("__btrc_scope_end_"):
                    pad = False
            if not pad:
                kept.append(statement)
        return kept

    @classmethod
    def _shallow(cls, statement: object) -> list[object]:
        """The expressions a statement evaluates itself, outside nested bodies."""
        if isinstance(statement, IRVarDecl):
            return [statement.array_size, statement.init]
        if isinstance(statement, IRExprStmt):
            return [statement.expr]
        if isinstance(statement, IRAssign):
            return [statement.target, statement.value]
        if isinstance(statement, IRReturn):
            return [statement.value]
        if isinstance(statement, (IRIf, IRWhile, IRDoWhile)):
            return [statement.condition]
        if isinstance(statement, IRSwitch):
            return [statement.value]
        if isinstance(statement, IRFor):
            return [*cls._shallow(statement.init), statement.condition, statement.update]
        return []

    @classmethod
    def _evaluated(cls, expression: object) -> list[object]:
        """Every node ``expression`` evaluates, pre-order; ``sizeof`` operands are not evaluated."""
        found: list[object] = []
        stack = [expression]
        while stack:
            node = stack.pop()
            if node is None:
                continue
            found.append(node)
            stack.extend(reversed(cls._children(node)))
        return found

    @staticmethod
    def _children(node: object) -> list[object]:
        """``node``'s evaluated children in print order."""
        if isinstance(node, IRBinOp):
            return [node.left, node.right]
        if isinstance(node, IRCommaExpr):
            return list(node.expressions)
        if isinstance(node, IRUnaryOp):
            return [node.operand]
        if isinstance(node, IRCall):
            return [*([] if isinstance(node.callee, str) else [node.callee]), *node.args]
        if isinstance(node, IRFieldAccess):
            return [node.obj]
        if isinstance(node, (IRCast, IRAddressOf, IRDeref)):
            return [node.expr]
        if isinstance(node, IRTernary):
            return [node.condition, node.true_expr, node.false_expr]
        if isinstance(node, IRInitializerList):
            return list(node.elements)
        if isinstance(node, IRCompoundLiteral):
            return [value for _name, value in node.fields]
        if isinstance(node, IRDesignation):
            return [node.index, node.value]
        if isinstance(node, IRIndex):
            return [node.obj, node.index]
        if isinstance(node, IRStmtExpr):
            return [*(statement.init for statement in node.stmts if isinstance(statement, IRVarDecl)), node.result]
        return []

    # -- slots ------------------------------------------------------------------

    def _note_slot(self, declaration: IRVarDecl) -> None:
        """Note ``declaration`` if it is one of the innermost scope's slots not
        yet declared. A declaration in a nested statement list is another scope's.

        The declarations a statement hoists come in print order, which can
        differ from the order lowering made the slots; only the slots declared
        before a guard as a whole must be a first part of the scope's list.
        """
        if self._nesting:
            return
        if declaration.name in self._slots[self._declared :]:
            self._pending_slots.add(declaration.name)
            while self._declared < len(self._slots) and self._slots[self._declared] in self._pending_slots:
                self._pending_slots.discard(self._slots[self._declared])
                self._declared += 1

    def _stage(self, node: object) -> int:
        """The pad stage a guard placed now names: the slots declared before it."""
        if self._pending_slots:
            raise _PlacementRefused(self.SLOT_ORDER, node)
        return self._declared

    def _note_statement(self, statement: object) -> None:
        for declaration in self._hoisted(statement, strip=False):
            self._note_slot(declaration)
        if isinstance(statement, IRVarDecl):
            self._note_slot(statement)

    def _hoisted(self, statement: object, *, strip: bool) -> list[IRVarDecl]:
        """The statement-expression declarations ``statement`` evaluates, in print
        order; with ``strip`` each statement expression is replaced by its result."""
        declarations: list[IRVarDecl] = []
        for owner, key in self._shallow_slots(statement):
            self._hoist(owner, key, declarations, strip)
        return declarations

    @staticmethod
    def _shallow_slots(statement: object) -> list[tuple[object, object]]:
        if isinstance(statement, IRVarDecl):
            return [(statement, "array_size"), (statement, "init")]
        if isinstance(statement, IRExprStmt):
            return [(statement, "expr")]
        if isinstance(statement, IRAssign):
            return [(statement, "target"), (statement, "value")]
        if isinstance(statement, IRReturn):
            return [(statement, "value")]
        if isinstance(statement, (IRIf, IRWhile, IRDoWhile)):
            return [(statement, "condition")]
        if isinstance(statement, IRSwitch):
            return [(statement, "value")]
        if isinstance(statement, IRFor):
            init = statement.init
            return [
                *ErrorGuardPlacement._shallow_slots(init),
                (statement, "condition"),
                (statement, "update"),
            ]
        return []

    @staticmethod
    def _get(owner: object, key: object) -> object:
        return owner[key] if isinstance(key, int) else getattr(owner, key)

    @staticmethod
    def _set(owner: object, key: object, value: object) -> None:
        if isinstance(key, int):
            owner[key] = value
        else:
            setattr(owner, key, value)

    @staticmethod
    def _child_slots(node: object) -> list[tuple[object, object]]:
        """``_children`` as assignable places."""
        if isinstance(node, IRBinOp):
            return [(node, "left"), (node, "right")]
        if isinstance(node, IRCommaExpr):
            return [(node.expressions, index) for index in range(len(node.expressions))]
        if isinstance(node, IRUnaryOp):
            return [(node, "operand")]
        if isinstance(node, IRCall):
            callee = [] if isinstance(node.callee, str) else [(node, "callee")]
            return [*callee, *((node.args, index) for index in range(len(node.args)))]
        if isinstance(node, IRFieldAccess):
            return [(node, "obj")]
        if isinstance(node, (IRCast, IRAddressOf, IRDeref)):
            return [(node, "expr")]
        if isinstance(node, IRTernary):
            return [(node, "condition"), (node, "true_expr"), (node, "false_expr")]
        if isinstance(node, IRInitializerList):
            return [(node.elements, index) for index in range(len(node.elements))]
        if isinstance(node, IRCompoundLiteral):
            return [(node, ("field", index)) for index in range(len(node.fields))]
        if isinstance(node, IRDesignation):
            return [(node, "index"), (node, "value")]
        if isinstance(node, IRIndex):
            return [(node, "obj"), (node, "index")]
        if isinstance(node, IRStmtExpr):
            return [(node, "result")]
        return []

    def _child(self, owner: object, key: object) -> object:
        if isinstance(key, tuple):
            return owner.fields[key[1]][1]
        return self._get(owner, key)

    def _replace(self, owner: object, key: object, value: object) -> None:
        if isinstance(key, tuple):
            name, _old = owner.fields[key[1]]
            owner.fields[key[1]] = (name, value)
        else:
            self._set(owner, key, value)

    def _hoist(self, owner: object, key: object, declarations: list[IRVarDecl], strip: bool) -> None:
        node = self._child(owner, key)
        if node is None:
            return
        if isinstance(node, IRStmtExpr):
            declarations.extend(statement for statement in node.stmts if isinstance(statement, IRVarDecl))
            if strip:
                self._replace(owner, key, node.result)
                self._hoist(owner, key, declarations, strip)
            else:
                self._hoist(node, "result", declarations, strip)
            return
        for child_owner, child_key in self._child_slots(node):
            self._hoist(child_owner, child_key, declarations, strip)

    # -- statements -------------------------------------------------------------

    def _statement(self, statement: IRStmt, out: list[IRStmt]) -> None:
        """Place one statement's own expressions, then the statements nested in it
        that lowering generated without placing them; their guards name the
        stage of the scope placing them."""
        first = len(out)
        self._own_statement(statement, out)
        self._nesting += 1
        try:
            for placed in out[first:]:
                for nested in self.nested_lists(placed):
                    self._nested(nested)
        finally:
            self._nesting -= 1

    def _nested(self, statements: list[IRStmt]) -> None:
        placed: list[IRStmt] = []
        pad = False
        for statement in statements:
            if isinstance(statement, IRLabel):
                if statement.name.startswith("__btrc_unwind_"):
                    pad = True
                elif statement.name.startswith("__btrc_scope_end_"):
                    pad = False
            if pad or not self._statement_holds(statement):
                placed.append(statement)
                continue
            self._statement(statement, placed)
        statements[:] = placed

    def _assigned_call(self, value):
        """A call whose converted value stores into its destination before its guard."""
        while isinstance(value, IRCast) and not value.bridge:
            value = value.expr
        return value if self._scope.unplaced(value) else None

    def _own_statement(self, statement: IRStmt, out: list[IRStmt]) -> None:
        for declaration in self._hoisted(statement, strip=True):
            out.append(declaration)
            self._note_slot(declaration)
        if isinstance(statement, IRVarDecl):
            if statement.array_size is not None:
                statement.array_size = self._value(statement.array_size, out)
            init = statement.init
            if (call := self._assigned_call(init)) is not None:
                self._operands(call, out)
                out.append(statement)
                self._note_slot(statement)
                out.append(self._scope.guard(call, self._stage(call)))
                return
            statement.init = self._value(init, out) if init is not None else None
            out.append(statement)
            self._note_slot(statement)
            return
        if isinstance(statement, IRExprStmt):
            # The statement discards its value: it is placed as one comma element.
            self._element(statement.expr, out)
            return
        if isinstance(statement, IRAssign):
            statement.target = self._value(statement.target, out)
            value = statement.value
            if (call := self._assigned_call(value)) is not None and (
                self._temporary(statement.target)
                or isinstance(statement.target, IRVar)
                and statement.target.name in self._slots[: self._declared]
            ):
                self._operands(call, out)
                out.append(statement)
                out.append(self._scope.guard(call, self._stage(call)))
                return
            statement.value = self._value(value, out)
            out.append(statement)
            return
        if isinstance(statement, IRReturn):
            statement.value = self._value(statement.value, out)
            out.append(statement)
            return
        if isinstance(statement, IRIf):
            statement.condition = self._value(statement.condition, out)
            out.append(statement)
            return
        if isinstance(statement, IRSwitch):
            statement.value = self._value(statement.value, out)
            out.append(statement)
            return
        if isinstance(statement, (IRWhile, IRDoWhile)) and not self.holds(statement.condition):
            out.append(statement)
            return
        if isinstance(statement, IRWhile):
            body: list[IRStmt] = []
            self._exit_unless(self._value(statement.condition, body), body)
            body.append(statement.body)
            out.append(IRWhile(condition=IRLiteral(text="1"), body=IRBlock(stmts=body)))
            return
        if isinstance(statement, IRDoWhile):
            first = self._first_flag(out)
            check: list[IRStmt] = []
            self._exit_unless(self._value(statement.condition, check), check)
            body = [self._unless_first(first, check), self._clear_first(first), statement.body]
            out.append(IRFor(body=IRBlock(stmts=body)))
            return
        if isinstance(statement, IRFor):
            self._for(statement, out)
            return
        out.append(statement)

    def _for(self, statement: IRFor, out: list[IRStmt]) -> None:
        """The two loop rows of the table: a guarded condition, a guarded update."""
        init = statement.init
        target = out
        if init is not None and self._statement_holds(init):
            target = []
            self._statement(init, target)
            init = None
        elif init is not None:
            self._note_statement(init)
        condition = statement.condition
        if self.holds(statement.update):
            first = self._first_flag(target)
            update: list[IRStmt] = []
            residue = self._value(statement.update, update)
            if not self._inert(residue):
                update.append(IRExprStmt(expr=residue))
            body = [self._unless_first(first, update), self._clear_first(first)]
            if condition is not None:
                self._exit_unless(self._value(condition, body), body)
            body.append(statement.body)
            target.append(IRFor(init=init, body=IRBlock(stmts=body), realtime_bounded=statement.realtime_bounded))
        elif self.holds(condition):
            body = []
            self._exit_unless(self._value(condition, body), body)
            body.append(statement.body)
            target.append(
                IRFor(
                    init=init,
                    update=statement.update,
                    body=IRBlock(stmts=body),
                    realtime_bounded=statement.realtime_bounded,
                )
            )
        else:
            statement.init = init
            target.append(statement)
        if target is not out:
            out.append(IRBlock(stmts=target))

    def _first_flag(self, out: list[IRStmt]) -> str:
        """``bool __btrc_loop_first_N = true;``, declared before the loop."""
        name = self._session.fresh_temp(self.LOOP_FIRST)
        declaration = IRVarDecl(c_type=CType(text="bool"), name=name, init=IRLiteral(text="true"))
        self._session.record_declaration(declaration)
        out.append(declaration)
        return name

    @staticmethod
    def _unless_first(first: str, statements: list[IRStmt]) -> IRIf:
        return IRIf(condition=IRUnaryOp(op="!", operand=IRVar(name=first)), then_block=IRBlock(stmts=statements))

    @staticmethod
    def _clear_first(first: str) -> IRAssign:
        return IRAssign(target=IRVar(name=first), value=IRLiteral(text="false"))

    @staticmethod
    def _exit_unless(condition: IRExpr, out: list[IRStmt]) -> None:
        out.append(IRIf(condition=IRUnaryOp(op="!", operand=condition), then_block=IRBlock(stmts=[IRBreak()])))

    # -- expressions ------------------------------------------------------------

    def _held(self, expression: object) -> bool:
        """A comma element the table places whole: a guarded call, or ``t = call``."""
        if self._scope.unplaced(expression):
            return True
        return (
            isinstance(expression, IRBinOp)
            and expression.op == "="
            and self._scope.unplaced(expression.right)
            and self._temporary(expression.left)
        )

    @staticmethod
    def _temporary(target: object) -> bool:
        """A compiler temporary: only lowering declares names that start with ``__``."""
        return isinstance(target, IRVar) and target.name.startswith("__")

    def _element(self, expression: object, out: list[IRStmt]) -> None:
        """Place one comma element whose value is unused."""
        if expression is None or not self.holds(expression):
            if expression is not None and not self._inert(expression):
                out.append(IRExprStmt(expr=expression))
            return
        if isinstance(expression, IRCast) and expression.target_type.text.strip() == "void":
            self._element(expression.expr, out)
            return
        if self._scope.unplaced(expression):
            self._operands(expression, out)
            slot = self._scope.retained_slot(expression)
            if slot is not None:
                self._retain_through_scratch(expression, slot, out)
                return
            out.append(IRExprStmt(expr=expression))
            out.append(self._scope.guard(expression, self._stage(expression)))
            return
        if self._held(expression):
            call = expression.right
            self._operands(call, out)
            out.append(IRExprStmt(expr=expression))
            out.append(self._scope.guard(call, self._stage(call)))
            return
        if isinstance(expression, IRTernary) and (
            self.holds(expression.true_expr) or self.holds(expression.false_expr)
        ):
            condition = self._value(expression.condition, out)
            then_statements: list[IRStmt] = []
            self._element(expression.true_expr, then_statements)
            else_statements: list[IRStmt] = []
            self._element(expression.false_expr, else_statements)
            out.append(
                IRIf(
                    condition=condition,
                    then_block=IRBlock(stmts=then_statements),
                    else_block=IRBlock(stmts=else_statements) if else_statements else None,
                )
            )
            return
        if isinstance(expression, IRCommaExpr):
            for element in expression.expressions:
                self._element(element, out)
            return
        residue = self._value(expression, out)
        if not self._inert(residue):
            out.append(IRExprStmt(expr=residue))

    def _retain_through_scratch(self, call: IRCall, slot: UnwindSlot, out: list[IRStmt]) -> None:
        """Slot rule 2 at a try retain (sections 2.5 and 2.8): the borrowed value
        is out of its slot while the retain can fail, so a pad the failure
        reaches never releases a reference nobody counted.

        ``s`` holds the value: ``scratch = s; s = NULL; try_retain(scratch);
        <guard>; s = scratch;``. After a failure the slot stays ``NULL``.
        """
        held = IRVar(name=slot.name)
        scratch = self._declare(self.RETAIN_SCRATCH, slot.c_type, out)
        out.append(IRAssign(target=IRVar(name=scratch), value=held))
        out.append(IRAssign(target=IRVar(name=slot.name), value=IRLiteral(text="NULL")))
        call.args[0] = IRVar(name=scratch)
        out.append(IRExprStmt(expr=call))
        out.append(self._scope.guard(call, self._stage(call)))
        out.append(IRAssign(target=IRVar(name=slot.name), value=IRVar(name=scratch)))

    def _value(self, expression: object, out: list[IRStmt]) -> object:
        """Place ``expression`` whose value is used; return what is left of it."""
        if expression is None or not self.holds(expression):
            return expression
        if isinstance(expression, IRCommaExpr):
            for element in expression.expressions[:-1]:
                self._element(element, out)
            return self._value(expression.expressions[-1], out)
        if self._scope.unplaced(expression):
            c_type = self._scope.value_type(expression)
            if not c_type:
                raise _PlacementRefused(self.UNTYPED, expression)
            self._operands(expression, out)
            result = self._declare(self.CALL_RESULT, c_type, out)
            out.append(IRExprStmt(expr=IRBinOp(left=IRVar(name=result), op="=", right=expression)))
            out.append(self._scope.guard(expression, self._stage(expression)))
            return IRVar(name=result)
        if self._held(expression):
            self._element(expression, out)
            return expression.left
        if isinstance(expression, IRBinOp) and expression.op in {"&&", "||"} and self.holds(expression.right):
            return self._logical(expression, out)
        if isinstance(expression, IRTernary) and (
            self.holds(expression.true_expr) or self.holds(expression.false_expr)
        ):
            return self._conditional(expression, out)
        self._operands(expression, out)
        return expression

    def _operands(self, node: object, out: list[IRStmt]) -> None:
        """Place ``node``'s children left to right; an earlier child left with a
        side effect cannot run after a later child's statements (G3)."""
        earlier: list[object] = []
        for owner, key in self._child_slots(node):
            child = self._child(owner, key)
            before = len(out)
            residue = self._value(child, out)
            if len(out) != before and any(self._effect(previous) for previous in earlier):
                raise _PlacementRefused(self.REORDER, node)
            self._replace(owner, key, residue)
            earlier.append(residue)

    def _logical(self, expression: IRBinOp, out: list[IRStmt]) -> IRVar:
        """``a && b`` with a guarded call in ``b``: ``v = !!(a); if (v) { b; v = !!(b'); }`` (G2)."""
        value = self._declare(self.COND_VALUE, "bool", out)
        left = self._value(expression.left, out)
        out.append(IRAssign(target=IRVar(name=value), value=self._truth(left)))
        right: list[IRStmt] = []
        residue = self._value(expression.right, right)
        right.append(IRAssign(target=IRVar(name=value), value=self._truth(residue)))
        condition = IRVar(name=value) if expression.op == "&&" else IRUnaryOp(op="!", operand=IRVar(name=value))
        out.append(IRIf(condition=condition, then_block=IRBlock(stmts=right)))
        return IRVar(name=value)

    def _conditional(self, expression: IRTernary, out: list[IRStmt]) -> IRVar:
        """``c ? x : y`` with a guarded call in an arm, held in the type its lowerer recorded (G2)."""
        c_type = self._scope.value_type(expression)
        if not c_type:
            raise _PlacementRefused(self.CONDITIONAL, expression)
        value = self._declare(self.COND_VALUE, c_type, out)
        condition = self._value(expression.condition, out)
        arms: list[IRBlock] = []
        for arm in (expression.true_expr, expression.false_expr):
            statements: list[IRStmt] = []
            residue = self._value(arm, statements)
            statements.append(IRAssign(target=IRVar(name=value), value=residue))
            arms.append(IRBlock(stmts=statements))
        out.append(IRIf(condition=condition, then_block=arms[0], else_block=arms[1]))
        return IRVar(name=value)

    @staticmethod
    def _truth(value: object) -> IRExpr:
        return IRUnaryOp(op="!", operand=IRUnaryOp(op="!", operand=value))

    def _declare(self, prefix: str, c_type: str, out: list[IRStmt]) -> str:
        declaration = IRVarDecl(c_type=CType(text=c_type), name=self._session.fresh_temp(prefix))
        self._session.record_declaration(declaration)
        out.append(declaration)
        return declaration.name

    @staticmethod
    def _inert(expression: object) -> bool:
        """A residue with nothing left to evaluate: a literal, or a cast of one."""
        while isinstance(expression, IRCast):
            expression = expression.expr
        return expression is None or isinstance(expression, IRLiteral)

    @classmethod
    def _effect(cls, expression: object) -> bool:
        """Whether evaluating ``expression`` changes anything: a call, an assignment, ``++`` or ``--``."""
        for node in cls._evaluated(expression):
            if isinstance(node, (IRCall, IRObjectiveCMessage, IRCxxNew)):
                return True
            if isinstance(node, IRBinOp) and node.op in cls._ASSIGNMENTS:
                return True
            if isinstance(node, IRUnaryOp) and node.op in {"++", "--"}:
                return True
        return False


class ExceptionLowerer:
    """Own exceptions lowering for one run."""

    # The error-return runtime (docs/design/error-return-exceptions.md, 2.2).
    RAISE = "__btrc_error_raise"
    UNHANDLED = "__btrc_error_unhandled"
    CAUGHT = "__btrc_error_caught"
    TLS_RECORD = "__btrc_tls_state"

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        expressions: ExpressionLowerer,
        ownership: OwnershipLowerer,
        cleanup_scope: CleanupScopeState,
        lifetime: ManagedLifetimeLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._expressions = expressions
        self._ownership = ownership
        self._cleanup_scope = cleanup_scope
        self._lifetime = lifetime
        self._placement = ErrorGuardPlacement(session, cleanup_scope)
        self._native_declarations: dict[int, IRVarDecl] = {}
        self._native_types: dict[int, tuple[IRExpr, str]] = {}
        self._native_slots: dict[int, tuple[IRBlock, IRVarDecl, TypeExpr | None, str]] = {}
        self._native_handlers: dict[int, tuple[IRBlock, IRBlock, IRBlock]] = {}

    # -- error returns: scopes, frames, program entries ----------------------

    def place(self, statements: list[IRStmt], start: int = 0, first_slot: int | None = None) -> None:
        """Guard the calls of ``statements[start:]``, just lowered in the innermost scope (section 2.6)."""
        self._placement.place(statements, start, first_slot)

    @contextmanager
    def generated_frame(self):
        """Build one function the compiler writes itself as a scope of its own.

        Under error returns, yields the scope state: the builder declares its
        slots while the scope is open and ends with ``close_generated``.
        Otherwise yields ``None``.
        """
        if not self._cleanup_scope.error_return:
            yield None
            return
        with self._cleanup_scope.isolated():
            self._cleanup_scope.push()
            try:
                yield self._cleanup_scope
            finally:
                self._cleanup_scope.pop()

    def forward(self, call: IRCall, result: str, prefix: Sequence[IRStmt] = ()) -> list[IRStmt]:
        """The body of a generated forwarder: ``prefix``, then ``return call;``
        or, for ``void``, ``call;``. Under error returns it is a scope of its
        own and the call is guarded."""
        statements = [*prefix, IRExprStmt(expr=call) if result.strip() == "void" else IRReturn(value=call)]
        with self.generated_frame() as frame:
            if frame is not None:
                frame.record_value_type(call, result)
                self.close_generated(statements)
        return statements

    def close_generated(self, statements: list[IRStmt]) -> None:
        """Guard a generated body's calls and close its scope's pad (section 2.5)."""
        if not self._cleanup_scope.error_return:
            return
        self.place(statements, 0, 0)
        statements.extend(self._lifetime.unwind_pad(IRStatementSequence(statements).may_fall_through()))

    def close_block_scope(self, statements: list[IRStmt], falls_through: bool) -> list[IRStmt]:
        """The pad that closes one lowered block's scope (section 2.5)."""
        return self._lifetime.unwind_pad(falls_through)

    def open_array_scopes(self, statements: Sequence[IRStmt]) -> int:
        """Under error returns, open one scope for each runtime-sized array that
        ``statements``, just lowered at a block's top level, declare: each nests
        the rest of its block in a C block of its own (section 2.5)."""
        if not self._cleanup_scope.error_return:
            return 0
        arrays = sum(
            1
            for statement in statements
            if isinstance(statement, IRVarDecl)
            and statement.array_size is not None
            and not isinstance(statement.array_size, IRLiteral)
        )
        for _ in range(arrays):
            self._cleanup_scope.push_array_scope()
        return arrays

    def close_array_scopes(self, statements: list[IRStmt], falls_through: bool, arrays: int) -> list[list[IRStmt]]:
        """Close the scopes the block's runtime-sized arrays opened, innermost
        first (section 2.5). The innermost pad ends ``statements``, inside the
        last array's block; each other pad, the block's own last, follows the
        array block it encloses, as ``place_array_pads`` puts it."""
        pads: list[list[IRStmt]] = []
        for _ in range(arrays):
            pads.append(self._lifetime.unwind_pad(falls_through))
            self._cleanup_scope.pop_array_scope()
        pads.append(self._lifetime.unwind_pad(falls_through))
        statements.extend(pads[0])
        return pads[1:]

    @staticmethod
    def place_array_pads(block: IRBlock, pads: list[list[IRStmt]]) -> IRBlock:
        """Put each enclosing scope's pad after the array block it encloses:
        the last statement of its own block, as ``lexical_block`` nests them."""
        holders = [block]
        for _ in pads:
            nested = holders[-1].stmts[-1] if holders[-1].stmts else None
            if not isinstance(nested, IRBlock):
                raise CodegenError("internal compiler error: a runtime-sized array's block is not where its pad goes")
            holders.append(nested)
        for pad, holder in zip(pads, reversed(holders[:-1]), strict=True):
            holder.stmts.extend(pad)
        return block

    def raise_error(self, message: IRExpr) -> list[IRStmt]:
        """``__btrc_error_raise(message)`` and the jump to the pad stage covering this point."""
        self._session.require_helper(self.RAISE)
        return [
            IRExprStmt(expr=IRCall(callee=self.RAISE, args=[message], helper_ref=self.RAISE)),
            self._cleanup_scope.unwind_jump(),
        ]

    def unhandled(self) -> IRExprStmt:
        self._session.require_helper(self.UNHANDLED)
        return IRExprStmt(expr=IRCall(callee=self.UNHANDLED, args=[], helper_ref=self.UNHANDLED, never_returns=True))

    @classmethod
    def frame_zero(cls, return_type: CType) -> IRExpr | None:
        """What a function returns when an error leaves it (I2): nothing, NULL, 0 or ``(T){0}``."""
        text = return_type.text.strip()
        if text == "void":
            return None
        if text.endswith("*"):
            return IRLiteral(text="NULL")
        if all(word in _ARITHMETIC_TYPE_WORDS for word in text.split()):
            return IRLiteral(text="0")
        return IRCompoundLiteral(c_type=CType(text=text), fields=[])

    def finish_error_frames(self, module: IRModule, external: Mapping[str, IRFunctionDef] | None = None) -> None:
        """Give each function its frame exit and error-state local (sections 2.5 and 3.3).

        Lowering left the jumps that reach a function's frame exit naming the
        label its body allocated when it closed. Here, once every rewrite of
        the body is done, the label, the releases of the slots a rewrite added
        to the whole body, and the zero return follow the body. A program
        entry's frame exit reports the error, and each of its normal returns
        is preceded by a check of the flag no guard observed.
        """
        if not module.error_return:
            return
        self._finish_native_frames(module)
        self._emit_foreign_entries(module, external or {})
        self._finish_guards(module)
        scope = self._cleanup_scope
        by_exit = {frame.exit: frame for frame in scope.closed_frames if frame.exit}
        by_state = {frame.state: frame for frame in scope.closed_frames if frame.state}
        for function in module.function_defs:
            if function.body is None:
                continue
            frame = next(
                (
                    by_exit.get(node.name) if isinstance(node, IRGoto) else by_state.get(node.name)
                    for node in function.walk()
                    if (isinstance(node, IRGoto) and node.name in by_exit)
                    or (isinstance(node, IRVar) and node.name in by_state)
                ),
                None,
            )
            entry = function.role == "program_entry"
            if frame is None and not entry:
                continue
            state = frame.state if frame is not None else ""
            if entry:
                if not state:
                    state = self._session.fresh_temp("__btrc_error_state")
                self._check_before_returns(function.body.stmts, state)
                if IRStatementSequence(function.body.stmts).may_fall_through():
                    function.body.stmts.append(self._epilogue_check(state))
            body = function.body.stmts
            if frame is not None and frame.exit:
                if IRStatementSequence(body).may_fall_through():
                    body.append(IRReturn(value=self.frame_zero(function.return_type)))
                body.append(IRLabel(name=frame.exit))
                for slot in scope.frame_slots.get(function.name, ()):
                    body.extend(self._lifetime.release_slot(slot))
                body.append(self.unhandled() if entry else IRReturn(value=self.frame_zero(function.return_type)))
                function.error_exit = frame.exit
            if state:
                self._session.require_helper(self.TLS_RECORD)
                body.insert(
                    0,
                    IRVarDecl(
                        c_type=CType(text="__btrc_tls_record*"),
                        name=state,
                        init=IRAddressOf(expr=IRVar(name="__btrc_tls")),
                    ),
                )
                function.error_state = state

    def native_leaf(self, call: IRCall) -> None:
        """The selected native operation cannot reenter the language."""
        self._cleanup_scope.contain(call)

    def native_value(self, expression: IRExpr, c_type: str) -> IRExpr:
        """Keep a native ABI result type until the generated function is placed."""
        if self._cleanup_scope.error_return:
            self._native_types[id(expression)] = expression, c_type
        return expression

    def native_slot(self, declaration: IRVarDecl, value_type: TypeExpr | None, release: str) -> IRBlock:
        """A slot starts when the adapter acquires its claim, which may follow its declaration."""
        marker = IRBlock()
        if declaration.init is None:
            declaration.init = IRLiteral("NULL")
        self._native_slots[id(marker)] = marker, declaration, value_type, release
        return marker

    def _finish_native_frames(self, module: IRModule) -> None:
        adapters = [function for function in module.function_defs if function.role == "native_adapter"]
        if not adapters:
            return
        signatures = {item.name: item.return_type.text for item in (*module.function_decls, *module.function_defs)}
        for function in adapters:
            if function.is_realtime or function.body is None:
                continue
            with self.generated_frame():
                function.body = self._native_copy(function.body)
                # Pinning a context and setting up JNI can call out before the receiver's
                # policy starts. Park the incoming error before those operations too.
                if any(id(node) in self._native_handlers for node in function.body.walk()):
                    function.body = self._native_handler(
                        function.body, self._abort_native_failure(), signatures, function.return_type, []
                    )
                else:
                    self._native_sequence(function.body.stmts, signatures, function.return_type, [])

    def _native_copy(self, value):
        """A native template can be used on several paths, each with its own unwind edge."""
        if isinstance(value, list):
            return [self._native_copy(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self._native_copy(item) for item in value)
        if not isinstance(value, (IRStmt, IRExpr)):
            return value
        if id(value) in self._native_slots or id(value) in self._native_handlers:
            return value
        result = copy.copy(value)
        for item in dataclasses.fields(value):
            if item.metadata.get("ir_traverse", True):
                setattr(result, item.name, self._native_copy(getattr(value, item.name)))
        if isinstance(value, IRVarDecl):
            self._native_declarations[id(result)] = value
        if id(value) in self._native_types:
            self._native_types[id(result)] = result, self._native_types[id(value)][1]
        if isinstance(value, IRCall) and self._cleanup_scope.contained(value):
            self._cleanup_scope.contain(result)
        return result

    def _native_sequence(self, statements, signatures, return_type, ambient):
        """Place one generated lexical block in source order, activating each slot at its acquisition."""
        scope = self._cleanup_scope
        output = []
        for index, statement in enumerate(statements):
            # When an initializer returns an owned claim, the storage must be
            # live before evaluating it. A raw callback can raise even though
            # the foreign callee returns a non-null, owned result.
            if isinstance(statement, IRVarDecl) and statement.init is not None and index + 1 < len(statements):
                following = self._native_slots.get(id(statements[index + 1]))
                if following is not None and following[1] is self._native_declarations.get(id(statement)):
                    statement.native_slot = True
                    if self._placement.holds(statement.init):
                        value, statement.init = statement.init, IRLiteral("NULL")
                        output.append(statement)
                        statements[index + 1] = IRAssign(IRVar(statement.name), value)
                        statement = following[0]
            slot = self._native_slots.get(id(statement))
            if slot is not None:
                _, declaration, value_type, release = slot
                if release:
                    scope.declare_slot(declaration, release_function=release)
                else:
                    self._lifetime.cleanup_slot_expressions(declaration, value_type)
                continue
            handler = self._native_handlers.get(id(statement))
            if handler is not None:
                output.append(
                    self._native_handler(
                        self._native_copy(handler[1]), self._native_copy(handler[2]), signatures, return_type, ambient
                    )
                )
                continue
            if isinstance(statement, IRBlock) and not statement.stmts:
                continue
            for nested in self._nested_statement_lists(statement):
                scope.push()
                try:
                    self._native_sequence(nested, signatures, return_type, ambient)
                finally:
                    scope.pop()
            for expression in ErrorGuardPlacement._shallow(statement):
                for node in ErrorGuardPlacement._evaluated(expression):
                    if id(node) in self._native_types:
                        scope.record_value_type(node, self._native_types[id(node)][1])
                    elif isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in signatures:
                        scope.record_value_type(node, signatures[node.callee])
            first = len(output)
            if isinstance(statement, IRReturn) and (ambient or self._placement.holds(statement.value)):
                value = statement.value
                if value is not None:
                    name = self._session.fresh_temp("__btrc_callback_result" if ambient else "__btrc_call_result")
                    output.append(IRVarDecl(return_type, name, init=value))
                    value = IRVar(name)
                self._placement.place(output, first)
                for pending, message in reversed(ambient):
                    output.append(self._restore_native_error(pending, message))
                output.append(IRReturn(value))
                continue
            output.append(statement)
            self._placement.place(output, first)
            if (
                isinstance(statement, IRExprStmt)
                and isinstance(statement.expr, IRCall)
                and statement.expr.callee == self.RAISE
            ):
                output.append(scope.unwind_jump())
        output.extend(self._lifetime.unwind_pad(IRStatementSequence(output).may_fall_through()))
        statements[:] = output

    def _restore_native_error(self, pending, message):
        """Restore an error present on entry, including its text if the callback caught another one."""
        state = self._cleanup_scope.error_state()
        target = IRFieldAccess(state, "error_msg", arrow=True)
        copy = IRCall(
            "__btrc_copy_error_message",
            [target, IRSizeof(target), IRVar(message)],
            helper_ref="__btrc_copy_error_message",
        )
        return IRIf(
            IRVar(pending), IRBlock([IRExprStmt(copy), IRAssign(self._cleanup_scope.pending(), IRVar(pending))])
        )

    def _native_handler(self, body, failure, signatures, return_type, ambient):
        scope = self._cleanup_scope
        self._session.require_helper("__btrc_copy_error_message")
        result = []
        local_ambient = ambient
        if not ambient:
            pending = self._session.fresh_temp("__btrc_callback_pending")
            message = self._session.fresh_temp("__btrc_callback_error")
            result = [
                IRVarDecl(CType("bool"), pending, init=scope.pending()),
                IRVarDecl(
                    CType("char"),
                    message,
                    array_size=IRSizeof(IRFieldAccess(scope.error_state(), "error_msg", arrow=True)),
                ),
                IRIf(
                    IRVar(pending),
                    IRBlock([*self.capture_finally_error(message), IRAssign(scope.pending(), IRLiteral("0"))]),
                ),
            ]
            local_ambient = [(pending, message)]
        scope.push_handler()
        scope.push()
        try:
            self._native_sequence(body.stmts, signatures, return_type, local_ambient)
        finally:
            scope.pop()
        exits = scope.pop_handler()
        result.append(body)
        if exits:
            caught = self._session.fresh_temp("__btrc_catch")
            end = self._session.fresh_temp("__btrc_try_end")
            for jump in exits:
                jump.name = caught
            fallthrough = IRStatementSequence(body.stmts).may_fall_through()
            if fallthrough:
                result.append(IRGoto(end))
            result.append(IRLabel(caught))
            # A JNI leave operation can reenter BTRC before the policy reads the message.
            result.extend(
                [
                    IRVarDecl(
                        CType("char"),
                        "__btrc_callback_failure",
                        array_size=IRSizeof(IRFieldAccess(scope.error_state(), "error_msg", arrow=True)),
                    ),
                    *self.capture_finally_error("__btrc_callback_failure"),
                    self.caught(),
                ]
            )
            scope.push()
            try:
                self._native_sequence(failure.stmts, signatures, return_type, local_ambient)
            finally:
                scope.pop()
            result.append(failure)
            if fallthrough:
                result.append(IRLabel(end))
        if not ambient and IRStatementSequence(result).may_fall_through():
            result.append(self._restore_native_error(*local_ambient[0]))
        return IRBlock(result)

    def _emit_foreign_entries(self, module: IRModule, external: Mapping[str, IRFunctionDef]) -> None:
        """Build the foreign-entry thunk of each function a source function value
        names (section 3.2), now that every target's signature is lowered.

        A thunk entered with the flag set returns zero without running its
        target (A). One that leaves with the flag set and no btrc frame
        waiting on a foreign call reports the error (B); with a frame waiting
        it returns zero and leaves the flag to that frame's guard. A realtime
        target cannot throw (I12), so its references keep its own name.
        """
        definitions = {function.name: function for function in module.function_defs}
        renamed: dict[str, str] = {}
        for target, thunk in self._cleanup_scope.foreign_entries.items():
            definition = definitions.get(target) or external.get(target)
            if definition is None or definition.is_realtime:
                renamed[thunk] = target
                continue
            params = [IRParam(c_type=CType(text=param.c_type.text), name=param.name) for param in definition.params]
            module.function_decls.append(
                IRFunctionDecl(
                    name=thunk,
                    return_type=CType(text=definition.return_type.text),
                    params=params,
                    is_static=target not in external,
                )
            )
            entry = self._foreign_entry(thunk, definition)
            if target in external:
                entry.is_static = False
                module.error_entries[thunk] = target
            module.function_defs.append(entry)
        if renamed:
            for node in module.walk():
                if isinstance(node, IRFunctionRef) and node.name in renamed:
                    node.name = renamed[node.name]

    def _foreign_entry(self, thunk: str, target: IRFunctionDef) -> IRFunctionDef:
        """``__btrc_entry_F``: F's signature, role ``foreign_entry`` (section 3.2)."""
        self._session.require_helper(self.TLS_RECORD)
        state = self._session.fresh_temp("__btrc_error_state")
        exit_label = self._session.fresh_temp("__btrc_error_exit")

        def record(field: str) -> IRFieldAccess:
            return IRFieldAccess(obj=IRVar(name=state), field=field, arrow=True)

        def zero() -> IRReturn:
            return IRReturn(value=self.frame_zero(target.return_type))

        call = IRCall(callee=target.name, args=[IRVar(name=param.name) for param in target.params])
        call.unwind = self._cleanup_scope.GUARDED
        guard = IRIf(condition=record("error_pending"), then_block=IRBlock(stmts=[IRGoto(name=exit_label)]))
        body: list[IRStmt] = [
            IRVarDecl(
                c_type=CType(text="__btrc_tls_record*"), name=state, init=IRAddressOf(expr=IRVar(name="__btrc_tls"))
            ),
            IRIf(condition=record("error_pending"), then_block=IRBlock(stmts=[zero()])),
        ]
        if target.return_type.text.strip() == "void":
            body.extend([IRExprStmt(expr=call), guard, IRReturn(value=None)])
        else:
            result = self._session.fresh_temp(ErrorGuardPlacement.CALL_RESULT)
            body.extend(
                [
                    IRVarDecl(c_type=CType(text=target.return_type.text), name=result, init=call),
                    guard,
                    IRReturn(value=IRVar(name=result)),
                ]
            )
        waiting = IRBinOp(left=record("foreign_wait"), op="==", right=IRLiteral(text="0"))
        body.extend(
            [
                IRLabel(name=exit_label),
                IRIf(condition=waiting, then_block=IRBlock(stmts=[self.unhandled()])),
                zero(),
            ]
        )
        return IRFunctionDef(
            name=thunk,
            return_type=CType(text=target.return_type.text),
            params=[IRParam(c_type=CType(text=param.c_type.text), name=param.name) for param in target.params],
            body=IRBlock(stmts=body),
            is_static=True,
            role="foreign_entry",
            error_exit=exit_label,
            error_state=state,
        )

    def _finish_guards(self, module: IRModule) -> None:
        """Name each placed call's ``unwind`` after its guard's label and bracket
        the calls that may enter foreign code (sections 2.3 and 3.2).

        The guards' labels are named when their scopes close, so this runs once
        every function is lowered. It also refuses what placement refused and a
        guarded call that no placement reached, naming the function.
        """
        refused = self._placement.refused
        if refused is not None:
            node = refused.node
            callee = node.callee if isinstance(node, IRCall) and isinstance(node.callee, str) else "<indirect>"
            raise CodegenError(refused.template.format(function=self._function_holding(module, node), callee=callee))
        defined = set(module.error_definitions) | {
            function.name for function in module.function_defs if function.body is not None
        }
        for function in module.function_defs:
            if function.body is None:
                continue
            self._pair_guards(function, function.body.stmts, defined)
            if function.is_realtime:
                continue
            unguarded = self._unguarded_call(function.body.stmts, function.role == "visit")
            if unguarded is not None:
                callee = unguarded.callee if isinstance(unguarded.callee, str) else "<indirect>"
                raise CodegenError(
                    f"internal compiler error: guarded call '{callee}' in '{function.name}' has no guard"
                )

    @staticmethod
    def _function_holding(module: IRModule, node: object) -> str:
        for function in module.function_defs:
            if function.body is not None and any(candidate is node for candidate in function.walk()):
                return function.name
        return "<unknown>"

    def _guard_target(self, statement: object) -> str:
        """The label of a guard Stage 4 placed, or ""."""
        if (
            isinstance(statement, IRIf)
            and statement.else_block is None
            and statement.then_block is not None
            and len(statement.then_block.stmts) == 1
            and isinstance(statement.then_block.stmts[0], IRGoto)
            and isinstance(statement.condition, IRFieldAccess)
            and statement.condition.field == "error_pending"
            and statement.condition.arrow
            and isinstance(statement.condition.obj, IRVar)
        ):
            return statement.then_block.stmts[0].name
        return ""

    def _pair_guards(self, function: IRFunctionDef, statements: list[IRStmt], defined: set[str]) -> None:
        index = 0
        while index < len(statements):
            statement = statements[index]
            label = self._guard_target(statement)
            if not label:
                for nested in self._nested_statement_lists(statement):
                    self._pair_guards(function, nested, defined)
                index += 1
                continue
            owner = statements[index - 1] if index > 0 else None
            calls = [
                node
                for node in IRNode.walk_value(owner)
                if isinstance(node, IRCall) and node.unwind == self._cleanup_scope.GUARDED
            ]
            if len(calls) != 1:
                raise CodegenError(f"internal compiler error: unpaired error guard '{label}' in '{function.name}'")
            call = calls[0]
            call.unwind = label
            if self._enters_foreign_code(call, defined):
                wait = IRFieldAccess(obj=statement.condition.obj, field="foreign_wait", arrow=True)
                statements.insert(index, IRExprStmt(expr=IRUnaryOp(op="--", operand=wait)))
                statements.insert(index - 1, IRExprStmt(expr=IRUnaryOp(op="++", operand=wait)))
                index += 2
            index += 1

    def _enters_foreign_code(self, call: IRCall, defined: set[str]) -> bool:
        """An indirect call, a callback-capable hosted function, or a callee with
        no definition in the program (sections 2.6 and 4.3)."""
        callee = call.callee
        if not isinstance(callee, str):
            return True
        if HOSTED_ABI.function(callee) is not None:
            return True
        return callee not in defined and not self._cleanup_scope.runtime_helper(callee)

    def _unguarded_call(self, statements: list[IRStmt], visit: bool) -> IRCall | None:
        """A call Stage 4 guards with no guard, outside the pads. In a visit
        function the traversal callback is clean (D12)."""
        pad = False
        for statement in statements:
            if isinstance(statement, IRLabel):
                if statement.name.startswith("__btrc_unwind_"):
                    pad = True
                elif statement.name.startswith("__btrc_scope_end_"):
                    pad = False
                continue
            if pad:
                continue
            nested_lists = self._nested_statement_lists(statement)
            for nested in nested_lists:
                found = self._unguarded_call(nested, visit)
                if found is not None:
                    return found
            for expression in ErrorGuardPlacement._shallow(statement):
                for node in ErrorGuardPlacement._evaluated(expression):
                    if visit and isinstance(node, IRCall) and not isinstance(node.callee, str):
                        continue
                    if isinstance(node, IRCall) and not node.unwind and self._cleanup_scope.guards(node):
                        return node
        return None

    def _epilogue_check(self, state: str) -> IRIf:
        """``if (state->error_pending) __btrc_error_unhandled();``"""
        return IRIf(
            condition=IRFieldAccess(obj=IRVar(name=state), field="error_pending", arrow=True),
            then_block=IRBlock(stmts=[self.unhandled()]),
        )

    def _check_before_returns(self, statements: list[IRStmt], state: str) -> None:
        """Put a program entry's epilogue check before each of its returns."""
        index = 0
        while index < len(statements):
            statement = statements[index]
            if isinstance(statement, IRReturn):
                statements.insert(index, self._epilogue_check(state))
                index += 2
                continue
            for nested in self._nested_statement_lists(statement):
                self._check_before_returns(nested, state)
            index += 1

    @staticmethod
    def _nested_statement_lists(statement: IRStmt) -> list[list[IRStmt]]:
        if isinstance(statement, IRBlock):
            return [statement.stmts]
        if isinstance(statement, IRIf):
            return [block.stmts for block in (statement.then_block, statement.else_block) if block is not None]
        if isinstance(statement, (IRWhile, IRDoWhile, IRFor)):
            return [statement.body.stmts] if statement.body is not None else []
        if isinstance(statement, IRSwitch):
            return [case.body for case in statement.cases]
        return []

    @staticmethod
    def _global_storages(module, type_facts) -> dict[str, Storage]:
        return {
            declaration.name: Storage(
                name=declaration.name,
                identity=id(declaration),
                kind="global",
                pointer_depth=type_facts.pointer_depth(declaration.c_type),
                is_array=declaration.array_size is not None or declaration.is_unsized_array,
                compiler_owned=ExceptionLowerer.compiler_storage_name(declaration.name),
            )
            for declaration in module.global_decls
        }

    @staticmethod
    def _parameter_effects(origins, parameters) -> frozenset[ParameterEffect]:
        indices = {storage.identity: index for index, storage in enumerate(parameters)}
        effects = set()
        for origin in origins:
            if origin.depth == 0 or origin.storage.identity not in indices:
                continue
            depth = origin.depth
            declared_depth = origin.storage.pointer_depth
            if depth < 0 or declared_depth < 0 or depth > declared_depth:
                depth = OPAQUE_POINTER_DEPTH
            effects.add(ParameterEffect(indices[origin.storage.identity], depth))
        return frozenset(effects)

    @staticmethod
    def _flow_effect(flow: PointerFlowResult, parameters) -> FunctionEffect:
        writes = set()
        for origins in flow.writes.values():
            writes.update(origins)
        return FunctionEffect(
            writes=ExceptionLowerer._parameter_effects(writes, parameters),
            captures=ExceptionLowerer._parameter_effects(flow.captures, parameters),
            returns=ExceptionLowerer._parameter_effects(flow.returns, parameters),
        )

    @staticmethod
    def build_setjmp_call_effects(
        module: IRModule,
        solved_effects: Mapping[str, FunctionEffect] | None = None,
        consulted_solved: set[str] | None = None,
        *,
        roots: Collection[str] | None = None,
    ) -> dict[str, SetjmpCallEffects]:
        """Compute write, return-alias, and capture summaries to a fixed point.

        `solved_effects` supplies the program's least fixed point for functions
        another module unit defines. With those fixed, this unit's own least
        fixed point is the program's restricted to its functions.

        With `roots`, only those functions and the definitions their flows
        consult, transitively, are solved and returned. A flow depends on no
        summary it does not consult, so each returned flow is the one the
        whole-module solve gives.
        """
        type_facts = ExceptionLowerer.pointer_type_facts(module)
        definitions = {function.name: function for function in module.function_defs}
        solved = solved_effects or {}
        external = {
            declaration.name: solved[declaration.name]
            if declaration.name in solved
            else FunctionEffectCatalog.external_effect(declaration, type_facts)
            for declaration in module.function_decls
            if declaration.name not in definitions
        }
        globals_by_name = ExceptionLowerer._global_storages(module, type_facts)
        catalog = FunctionEffectCatalog(
            set(definitions), external, set(solved) if consulted_solved is not None else None
        )
        catalog.consulted_external = consulted_solved
        flows: dict[str, PointerFlowResult] = {}
        consulted_by: dict[str, set[str]] = {}

        # The summaries form a monotone join lattice, so the least fixed point
        # is the same whichever functions each round revisits: after the first
        # round only a function that consulted a summary that just moved can
        # move. A flow computed once no consulted summary moves afterwards is
        # the flow the final catalog would give, so it is kept as the result.
        # A function first reached through a consulted summary is analyzed in
        # the round that reaches it, as every function is in the first round.
        active = set(definitions) if roots is None else {name for name in roots if name in definitions}
        moved: set[str] = set()
        while True:
            moved_now: set[str] = set()
            pending = False
            for name, function in definitions.items():
                if name not in active or (name in consulted_by and not (consulted_by[name] & moved)):
                    continue
                catalog.consulted = set()
                flow = ExceptionLowerer.analyze_pointer_flow(function, globals_by_name, type_facts, catalog)
                consulted_by[name] = catalog.consulted
                catalog.consulted = None
                parameters = [flow.storages[id(parameter)] for parameter in function.params]
                flows[name] = flow
                if catalog.merge(name, ExceptionLowerer._flow_effect(flow, parameters)):
                    moved_now.add(name)
                reached = consulted_by[name] - active
                if reached:
                    active |= reached
                    pending = True
            if not moved_now and not pending:
                break
            moved = moved_now
        return {name: SetjmpCallEffects(catalog=catalog, flow=flows[name]) for name in definitions if name in flows}

    @staticmethod
    def reject_unmodelled_setjmp_captures(function, effects) -> None:
        if not ExceptionLowerer.contains_setjmp(function.body):
            return
        for storage in effects.flow.unknown_pointer_values:
            raise CodegenError(
                f"pointer storage object '{storage.name}' receives an unmodelled pointer value in a function containing try/setjmp"
            )
        escaped = effects.flow.captures | {origin for origin in effects.flow.returns if origin.depth == 0}
        for origin in escaped:
            storage = origin.storage
            if origin.depth == 0 and origin.source_exposed and storage.automatic and (not storage.compiler_owned):
                raise CodegenError(
                    f"automatic storage object '{storage.name}' escapes into unmodelled storage in a function containing try/setjmp"
                )

    @staticmethod
    def contains_setjmp(value: object) -> bool:
        """Whether `value` makes a `setjmp` call that is not another call's argument."""
        pending = [value]
        while pending:
            value = pending.pop()
            if isinstance(value, IRCall):
                if value.callee == "setjmp":
                    return True
                continue
            if isinstance(value, (list, tuple)):
                pending.extend(value)
                continue
            value_type = type(value)
            if value_type not in _SETJMP_SEARCH_FIELDS:
                _SETJMP_SEARCH_FIELDS[value_type] = (
                    tuple(node_field.name for node_field in dataclasses.fields(value))
                    if dataclasses.is_dataclass(value)
                    else None
                )
            names = _SETJMP_SEARCH_FIELDS[value_type]
            if names:
                pending.extend(getattr(value, name) for name in names)
        return False

    @staticmethod
    def mentions_setjmp(value: object) -> bool:
        """Whether `value` calls `setjmp` anywhere, including inside another call."""
        pending = [value]
        while pending:
            value = pending.pop()
            if isinstance(value, IRCall) and value.callee == "setjmp":
                return True
            if isinstance(value, (list, tuple)):
                pending.extend(value)
                continue
            value_type = type(value)
            if value_type not in _SETJMP_SEARCH_FIELDS:
                _SETJMP_SEARCH_FIELDS[value_type] = (
                    tuple(node_field.name for node_field in dataclasses.fields(value))
                    if dataclasses.is_dataclass(value)
                    else None
                )
            names = _SETJMP_SEARCH_FIELDS[value_type]
            if names:
                pending.extend(getattr(value, name) for name in names)
        return False

    @staticmethod
    def mutated_names(block: IRBlock | None, *, effects, summarize: bool = False):
        """Return exact storage identities modified outside ``block`` declarations."""
        del summarize
        collector = _MutationCollector(effects)
        collector.block(block)
        return collector.storages

    @staticmethod
    def loop_mutated_names(statement: IRFor | IRWhile | IRDoWhile, *, effects):
        statements = []
        if statement.condition is not None:
            from ..nodes import IRExprStmt

            statements.append(IRExprStmt(expr=statement.condition))
        update = getattr(statement, "update", None)
        if update is not None:
            from ..nodes import IRExprStmt

            statements.append(IRExprStmt(expr=update))
        if statement.body is not None:
            statements.append(statement.body)
        return ExceptionLowerer.mutated_names(IRBlock(stmts=statements), effects=effects)

    @staticmethod
    def switch_fallthrough_mutated_names(statement: IRSwitch, index: int, *, effects):
        modified = set()
        while index + 1 < len(statement.cases) and statement.cases[index].falls_through:
            index += 1
            modified.update(ExceptionLowerer.mutated_names(IRBlock(stmts=statement.cases[index].body), effects=effects))
        return modified

    @staticmethod
    def _copy_state(state: AliasState) -> AliasState:
        return {storage: set(origins) for storage, origins in state.items()}

    @staticmethod
    def _join_states(*states: AliasState) -> AliasState:
        joined: AliasState = {}
        for state in states:
            for storage, origins in state.items():
                joined.setdefault(storage, set()).update(origins)
        return joined

    @staticmethod
    def analyze_pointer_flow(
        function: IRFunctionDef,
        globals_by_name: Mapping[str, Storage],
        type_facts: PointerTypeFacts,
        effect_catalog: FunctionEffectCatalog,
    ) -> PointerFlowResult:
        return PointerFlow(function, globals_by_name, type_facts, effect_catalog).run()

    @staticmethod
    def _alias_name(c_type: object, aliases: set[str] | frozenset[str]) -> str | None:
        """Return an unadorned typedef name from one rendered C type."""
        text = str(c_type).strip()
        if "*" in text or any(character in text for character in "[]()"):
            return None
        words = [word for word in text.split() if word not in _TYPE_QUALIFIERS]
        return words[0] if len(words) == 1 and words[0] in aliases else None

    @staticmethod
    def _pointer_base_alias(c_type: object, aliases: set[str] | frozenset[str]) -> str | None:
        text = str(c_type).replace("*", " ")
        words = [word for word in text.split() if word not in _TYPE_QUALIFIERS]
        return words[0] if len(words) == 1 and words[0] in aliases else None

    @staticmethod
    def _pointer_stars(c_type: object) -> int:
        return str(c_type).count("*")

    @staticmethod
    def arithmetic_type(c_type: object, aliases: frozenset[str] | set[str]) -> bool:
        """Whether a rendered C type names an arithmetic or enumeration object."""
        words = [word for word in str(c_type).split() if word not in _TYPE_QUALIFIERS]
        if not words or any(character in "".join(words) for character in "*[]()"):
            return False
        return all(word in _ARITHMETIC_TYPE_WORDS for word in words) or (len(words) == 1 and words[0] in aliases)

    @staticmethod
    def scalar_type_aliases(module) -> frozenset[str]:
        """Resolve hosted arithmetic types, module enums and local typedef chains."""
        targets = {definition.name: definition.target_type for definition in module.typedef_defs}
        aliases = set(HOSTED_ABI.arithmetic_types) - targets.keys()
        aliases.update(definition.name for definition in module.enum_defs if definition.name)
        changed = True
        while changed:
            changed = False
            for name, target in targets.items():
                if name not in aliases and ExceptionLowerer.arithmetic_type(target, aliases):
                    aliases.add(name)
                    changed = True
        return frozenset(aliases)

    @staticmethod
    def pointer_type_facts(module) -> PointerTypeFacts:
        """Resolve pointer shape and pointee constness through typedef chains."""
        definitions = {declaration.name: declaration for declaration in module.typedef_defs}
        aliases: set[str] = set()
        changed = True
        while changed:
            changed = False
            for name, declaration in definitions.items():
                target = str(declaration.target_type).strip()
                inherited = ExceptionLowerer._alias_name(target, set(definitions))
                is_pointer = "*" in target or inherited in aliases
                if is_pointer and name not in aliases:
                    aliases.add(name)
                    changed = True
        depths: dict[str, int] = {}
        changed = True
        while changed:
            changed = False
            for name, declaration in definitions.items():
                target = str(declaration.target_type).strip()
                stars = ExceptionLowerer._pointer_stars(target)
                inherited = ExceptionLowerer._alias_name(target, set(definitions))
                pointer_base = ExceptionLowerer._pointer_base_alias(target, set(definitions))
                ready = stars > 0
                depth = stars
                if stars == 0 and inherited is not None and (inherited in depths):
                    ready = True
                    depth = depths[inherited]
                elif stars > 0 and pointer_base in aliases:
                    ready = pointer_base in depths
                    if ready:
                        depth += depths[pointer_base]
                if ready and name not in depths:
                    depths[name] = depth
                    changed = True
        read_only: set[str] = set()
        changed = True
        while changed:
            changed = False
            for name, declaration in definitions.items():
                target = str(declaration.target_type).strip()
                inherited = ExceptionLowerer._alias_name(target, set(definitions))
                pointer_base = ExceptionLowerer._pointer_base_alias(target, set(definitions))
                is_read_only = (
                    inherited in read_only
                    if "*" not in target
                    else target.startswith("const ") and target.count("*") == 1 and (pointer_base not in aliases)
                )
                if is_read_only and name not in read_only:
                    read_only.add(name)
                    changed = True
        void_aliases: set[str] = set()
        changed = True
        while changed:
            changed = False
            for name, declaration in definitions.items():
                target = str(declaration.target_type).strip()
                inherited = ExceptionLowerer._alias_name(target, set(definitions))
                words = [word for word in target.split() if word not in _TYPE_QUALIFIERS]
                if (words == ["void"] or inherited in void_aliases) and name not in void_aliases:
                    void_aliases.add(name)
                    changed = True
        return PointerTypeFacts(
            aliases=frozenset(aliases),
            read_only_pointee_aliases=frozenset(read_only),
            alias_depths=depths,
            void_aliases=frozenset(void_aliases),
        )

    @staticmethod
    def reject_inferred_volatile_aliases(function, inferred: set[int], globals_by_name) -> None:
        """Fail before C emission when an implicit qualifier cannot be preserved."""
        _QualifierSafety(function.params, inferred, globals_by_name).block(function.body)

    @staticmethod
    def reject_volatile_global_aliases(module) -> dict[str, IRGlobalDecl]:
        """Validate global initializers and return their C-name lookup."""
        globals_by_name = {declaration.name: declaration for declaration in module.global_decls}
        safety = _QualifierSafety((), set(), globals_by_name)
        for declaration in module.global_decls:
            safety._expression(declaration.array_size, ())
            safety._expression(declaration.init, ())
        return globals_by_name

    @staticmethod
    def compiler_storage_name(name: str) -> bool:
        """Whether a C binding is compiler-authored rather than source-renamed."""
        return name.startswith("__btrc_") and (not name.startswith("__btrc_source_"))

    @staticmethod
    def _statement_expressions(statement):
        if isinstance(statement, IRVarDecl):
            return (statement.array_size, statement.init)
        if isinstance(statement, IRAssign):
            return (statement.target, statement.value)
        if isinstance(statement, IRExprStmt):
            return (statement.expr,)
        return ()

    @staticmethod
    def _automatic(declaration: IRVarDecl) -> bool:
        return not declaration.is_static and (not declaration.is_extern)

    @staticmethod
    def solve_program_setjmp_effects(
        units: Sequence[IRModule],
        *,
        fixed: Mapping[str, FunctionEffect] | None = None,
        force: bool = False,
    ) -> tuple[dict[str, FunctionEffect], list[set[str]], list[dict[str, SetjmpCallEffects]]]:
        """Solve setjmp call effects for the functions units export to each other.

        Each unit defines its exported functions once and declares the others.
        Starting every exported summary at bottom, a unit is re-solved against
        the current summaries whenever one it consulted moves. The system is a
        monotone join, so this chaotic iteration reaches the same least fixed
        point as analyzing the whole program at once; unit-local functions
        (which may share names across units) stay inside their unit's solve.
        `fixed` supplies summaries of functions whose units are not being
        solved. Returns the summaries and, per unit, the exported summaries it
        consulted and its last call effects: a unit is solved again whenever a
        summary it consulted moves, so its last effects are exact for the final
        summaries. Unless `force`d, returns empty when no unit calls `setjmp`,
        as whole-program lowering then skips the analysis.
        """
        consulted: list[set[str]] = [set() for _ in units]
        unit_effects: list[dict[str, SetjmpCallEffects]] = [{} for _ in units]
        if not force and not any(
            ExceptionLowerer.contains_setjmp(function.body) for unit in units for function in unit.function_defs
        ):
            return {}, consulted, unit_effects
        solved: dict[str, FunctionEffect] = dict(fixed or {})
        for unit in units:
            for function in unit.function_defs:
                if not function.is_static:
                    solved[function.name] = FunctionEffect()
        # A unit is solved again only when a summary it consulted moved after
        # its last solve; units arrive dependencies first, so re-solving is
        # limited to the cross-group back edges.
        moved_at: dict[str, int] = {}
        solved_at = [-1] * len(units)
        step = 0
        changed = True
        while changed:
            changed = False
            for position, unit in enumerate(units):
                if solved_at[position] >= 0 and not any(
                    moved_at.get(name, -1) > solved_at[position] for name in consulted[position]
                ):
                    continue
                step += 1
                solved_at[position] = step
                external: set[str] = set()
                effects = ExceptionLowerer.build_setjmp_call_effects(unit, solved, external)
                consulted[position] = external
                unit_effects[position] = effects
                if not effects:
                    continue
                summaries = next(iter(effects.values())).catalog.summaries()
                for function in unit.function_defs:
                    if function.is_static:
                        continue
                    if summaries[function.name] != solved[function.name]:
                        solved[function.name] = summaries[function.name]
                        moved_at[function.name] = step
                        changed = True
        return solved, consulted, unit_effects

    @staticmethod
    def apply_setjmp_volatility(
        module: IRModule,
        solved_effects: Mapping[str, FunctionEffect] | None = None,
        *,
        call_effects: Mapping[str, SetjmpCallEffects] | None = None,
        setjmp_functions: frozenset[str] | None = None,
    ) -> None:
        """Qualify automatics directly modified after a generated ``setjmp``.

        Declarations created in a try/catch branch occur after its setjmp, while
        declarations in completed sibling blocks are out of scope. Unmodified
        visible aggregates also retain their pre-setjmp value under C11 and must
        not be needlessly qualified: doing so can make an otherwise valid pointer
        to an aggregate incompatible with its declared C API. Visible scalars and
        pointers whose address is never taken are qualified regardless, because
        strict GCC builds diagnose register pseudos that C11 itself would leave
        determinate (see ``_LexicalVisibilityPass._register_candidate``). Source address/array
        aliases visible across setjmp are treated conservatively and rejected by
        the qualifier-safety pass because layered pointee qualifiers are not yet
        representable in the source type model. A module unit passes the
        effects and `setjmp`-containing functions its program solve found.
        """
        globals_by_name = ExceptionLowerer.reject_volatile_global_aliases(module)
        # Only a function that calls setjmp somewhere can qualify storage: the
        # visibility pass marks nothing elsewhere, and qualifier safety only
        # rejects what was marked. Effects are solved for those roots alone.
        mentions = {id(function): ExceptionLowerer.mentions_setjmp(function.body) for function in module.function_defs}
        with_setjmp = {
            id(function): function.name in setjmp_functions
            if setjmp_functions is not None
            else mentions[id(function)] and ExceptionLowerer.contains_setjmp(function.body)
            for function in module.function_defs
        }
        if not any(with_setjmp.values()):
            return
        roots = {
            function.name for function in module.function_defs if with_setjmp[id(function)] or mentions[id(function)]
        }
        if not call_effects:
            call_effects = ExceptionLowerer.build_setjmp_call_effects(module, solved_effects, roots=roots)
        scalar_aliases = ExceptionLowerer.scalar_type_aliases(module)
        for function in module.function_defs:
            if function.name not in roots:
                continue
            if with_setjmp[id(function)]:
                ExceptionLowerer.reject_unmodelled_setjmp_captures(function, call_effects[function.name])
            visibility = _LexicalVisibilityPass(
                function.params,
                call_effects[function.name],
                body=function.body if with_setjmp[id(function)] else None,
                scalar_aliases=scalar_aliases,
            )
            visibility.block(function.body)
            if with_setjmp[id(function)]:
                visibility.qualify_generated_locals(function.body)
            ExceptionLowerer.reject_inferred_volatile_aliases(function, visibility.inferred_volatile, globals_by_name)
            if with_setjmp[id(function)]:
                ExceptionLowerer.materialize_setjmp_parameters(function, call_effects[function.name])

    @staticmethod
    def materialize_setjmp_parameters(function: IRFunctionDef, effects: SetjmpCallEffects) -> None:
        """Give mutable volatile parameters local storage before entering setjmp.

        GCC 15 IPA constant propagation can replace a volatile parameter's
        post-longjmp value with its incoming constant. A volatile local keeps
        the writes, including in static generic specializations. Use the
        resolved mutation identities so writes to a shadowing local do not
        change a parameter. Qualifier safety has already checked source aliases.
        """
        modified = {storage.identity for storage in ExceptionLowerer.mutated_names(function.body, effects=effects)}
        declarations = []
        for parameter in function.params:
            if not parameter.is_volatile or id(parameter) not in modified:
                continue
            name = parameter.name
            parameter.name = f"__btrc_setjmp_parameter_{name}"
            declarations.append(
                IRVarDecl(
                    c_type=parameter.c_type,
                    name=name,
                    init=IRVar(parameter.name),
                    is_volatile=True,
                    effective_is_volatile=True,
                )
            )
        function.body.stmts[:0] = declarations

    def _require_setjmp(self):
        """Register the header even for try/throw nested inside lifted bodies."""
        self._session.require_runtime_header("setjmp.h")

    @staticmethod
    def _escapes_return(node: object) -> bool:
        if node is None:
            return False
        if isinstance(node, ReturnStmt):
            return True
        if isinstance(node, GotoStmt):
            return False
        if isinstance(node, Block):
            return any(ExceptionLowerer._escapes_return(stmt) for stmt in node.statements)
        if isinstance(node, IfStmt):
            if ExceptionLowerer._escapes_return(node.then_block):
                return True
            if isinstance(node.else_block, ElseBlock):
                return ExceptionLowerer._escapes_return(node.else_block.body)
            if isinstance(node.else_block, ElseIf):
                return ExceptionLowerer._escapes_return(node.else_block.if_stmt)
            return False
        if isinstance(node, (WhileStmt, DoWhileStmt, CForStmt, ForInStmt, ParallelForStmt)):
            return ExceptionLowerer._escapes_return(node.body)
        if isinstance(node, SwitchStmt):
            return any(ExceptionLowerer._escapes_return(stmt) for case in node.cases for stmt in case.body)
        if isinstance(node, TryCatchStmt):
            return (
                ExceptionLowerer._escapes_return(node.try_block)
                or ExceptionLowerer._escapes_return(node.catch_block)
                or ExceptionLowerer._escapes_return(node.finally_block)
            )
        return False

    @staticmethod
    def _escapes_break(node: object) -> bool:
        if node is None:
            return False
        if isinstance(node, BreakStmt):
            return True
        if isinstance(node, GotoStmt):
            return False
        if isinstance(node, (WhileStmt, DoWhileStmt, CForStmt, ForInStmt, ParallelForStmt, SwitchStmt)):
            return False
        if isinstance(node, Block):
            return any(ExceptionLowerer._escapes_break(stmt) for stmt in node.statements)
        if isinstance(node, IfStmt):
            if ExceptionLowerer._escapes_break(node.then_block):
                return True
            if isinstance(node.else_block, ElseBlock):
                return ExceptionLowerer._escapes_break(node.else_block.body)
            if isinstance(node.else_block, ElseIf):
                return ExceptionLowerer._escapes_break(node.else_block.if_stmt)
            return False
        if isinstance(node, TryCatchStmt):
            return (
                ExceptionLowerer._escapes_break(node.try_block)
                or ExceptionLowerer._escapes_break(node.catch_block)
                or ExceptionLowerer._escapes_break(node.finally_block)
            )
        return False

    @staticmethod
    def _escapes_continue(node: object) -> bool:
        if node is None:
            return False
        if isinstance(node, ContinueStmt):
            return True
        if isinstance(node, (WhileStmt, DoWhileStmt, CForStmt, ForInStmt, ParallelForStmt)):
            return False
        if isinstance(node, SwitchStmt):
            return any(ExceptionLowerer._escapes_continue(stmt) for case in node.cases for stmt in case.body)
        if isinstance(node, Block):
            return any(ExceptionLowerer._escapes_continue(stmt) for stmt in node.statements)
        if isinstance(node, IfStmt):
            if ExceptionLowerer._escapes_continue(node.then_block):
                return True
            if isinstance(node.else_block, ElseBlock):
                return ExceptionLowerer._escapes_continue(node.else_block.body)
            if isinstance(node.else_block, ElseIf):
                return ExceptionLowerer._escapes_continue(node.else_block.if_stmt)
            return False
        if isinstance(node, TryCatchStmt):
            return (
                ExceptionLowerer._escapes_continue(node.try_block)
                or ExceptionLowerer._escapes_continue(node.catch_block)
                or ExceptionLowerer._escapes_continue(node.finally_block)
            )
        return False

    def active_return_frame(self) -> TryJumpFrame | None:
        if not self._session.try_jump_stack:
            return None
        frame = self._session.try_jump_stack[-1]
        return frame if frame.intercept_return else None

    def active_break_frame(self) -> TryJumpFrame | None:
        if not self._session.try_jump_stack:
            return None
        frame = self._session.try_jump_stack[-1]
        if not frame.intercept_break:
            return None
        target = self._ownership.nearest_control_index({"loop", "switch"})
        return frame if 0 <= target < frame.control_depth else None

    def active_continue_frame(self) -> TryJumpFrame | None:
        if not self._session.try_jump_stack:
            return None
        frame = self._session.try_jump_stack[-1]
        if not frame.intercept_continue:
            return None
        target = self._ownership.nearest_control_index({"loop"})
        return frame if 0 <= target < frame.control_depth else None

    @contextmanager
    def try_catch_scope(self, node: TryCatchStmt, provenance: CallableProvenance):
        """Own the lifetime of one structured try/catch lowering transaction."""
        self._session.in_trycatch_depth += 1
        try:
            yield self._create_try_catch_plan(node, provenance)
        finally:
            self._session.in_trycatch_depth -= 1

    def _create_try_catch_plan(self, node: TryCatchStmt, provenance: CallableProvenance) -> TryCatchPlan:
        from .session import TryJumpFrame

        error_return = self._cleanup_scope.error_return
        if not error_return:
            self._require_setjmp()
            self._session.require_helper("__btrc_trycatch_globals")
            self._session.require_helper("__btrc_push_try")
            self._session.require_helper("__btrc_throw")
        finally_only = node.catch_block is None and node.finally_block is not None
        targeted = self._session.jump_index.targeted_names if self._session.jump_index is not None else frozenset()
        try_terminates = finally_only and ControlFlowAnalyzer.block_must_terminate(node.try_block, targeted)
        # Under error returns the rethrow after a `finally` always reads the
        # pending flag, the shape Stage 5 recognizes (section 4.5).
        pending_name = (
            self._session.fresh_temp("__btrc_finally_pending")
            if finally_only and (error_return or not try_terminates)
            else None
        )
        error_name = self._session.fresh_temp("__btrc_finally_error") if finally_only else ""
        raw_return = self._escapes_return(node.try_block) or self._escapes_return(node.catch_block)
        raw_break = self._escapes_break(node.try_block) or self._escapes_break(node.catch_block)
        raw_continue = self._escapes_continue(node.try_block) or self._escapes_continue(node.catch_block)
        intercept_return = False
        intercept_break = False
        intercept_continue = False
        if node.finally_block is not None:
            intercept_return = raw_return
            intercept_break = raw_break and self._ownership.nearest_control_index({"loop", "switch"}) >= 0
            intercept_continue = raw_continue and self._ownership.nearest_control_index({"loop"}) >= 0
        elif self._session.try_jump_stack:
            enclosing = self._session.try_jump_stack[-1]
            break_target = self._ownership.nearest_control_index({"loop", "switch"})
            continue_target = self._ownership.nearest_control_index({"loop"})
            intercept_return = enclosing.intercept_return and raw_return
            intercept_break = enclosing.intercept_break and raw_break and (0 <= break_target < enclosing.control_depth)
            intercept_continue = (
                enclosing.intercept_continue and raw_continue and (0 <= continue_target < enclosing.control_depth)
            )
        statements: list[IRStmt] = []
        jump_frame: TryJumpFrame | None = None
        return_slot_managed = False
        return_slot_is_thread = False
        if intercept_return or intercept_break or intercept_continue:
            action_name = self._session.fresh_temp("__btrc_finally_action")
            return_type = self._types.canonical_type(self._session.current_return_type)
            return_c_type = self._session.current_return_c_type
            has_return_slot = bool(
                intercept_return
                and return_type is not None
                and not (return_type.base == "void" and return_type.pointer_depth == 0)
                and return_c_type != "void"
            )
            return_name = self._session.fresh_temp("__btrc_finally_return") if has_return_slot else ""
            try_exit_label = self._session.fresh_temp("__btrc_try_exit")
            catch_exit_label = self._session.fresh_temp("__btrc_catch_exit")
            action_decl = IRVarDecl(c_type=CType(text="int"), name=action_name, init=IRLiteral(text="0"))
            self._session.record_declaration(action_decl)
            statements.append(action_decl)
            return_decl: IRVarDecl | None = None
            if has_return_slot:
                return_slot_managed = bool(
                    self._ownership.is_managed_type(self._session.current_return_type)
                    and self._session.current_return_owned
                )
                return_slot_is_thread = bool(
                    return_type is not None
                    and return_type.base == "Thread"
                    and return_type.pointer_depth == 0
                    and not return_type.is_array
                )
                return_init = IRLiteral(text="NULL") if (return_slot_managed or return_slot_is_thread) else None
                return_decl = IRVarDecl(c_type=CType(text=return_c_type), name=return_name, init=return_init)
                self._session.record_declaration(return_decl)
                statements.append(return_decl)
                if error_return and return_slot_managed:
                    # D13: the return slot holds its own reference, as a slot
                    # of the scope that holds the try statement (section 2.7).
                    self._lifetime.cleanup_slot_expressions(return_decl, self._session.current_return_type)
                elif error_return and return_slot_is_thread:
                    self._lifetime.declare_direct_slot(return_decl, "__btrc_thread_free")
            jump_frame = TryJumpFrame(
                intercept_return=intercept_return,
                intercept_break=intercept_break,
                intercept_continue=intercept_continue,
                has_return_slot=has_return_slot,
                action_name=action_name,
                return_name=return_name,
                return_decl=return_decl,
                try_exit_label=try_exit_label,
                catch_exit_label=catch_exit_label,
                managed_depth=self._ownership.managed_scope_depth,
                cleanup_depth=self._ownership.cleanup_scope_depth,
                control_depth=len(self._session.control_context),
                callable_depth=provenance.scope_depth,
            )
        handler_label = resume_label = ""
        if error_return:
            prefixes = (
                ("__btrc_finally_entry", "__btrc_finally_body") if finally_only else ("__btrc_catch", "__btrc_try_end")
            )
            handler_label = self._session.fresh_temp(prefixes[0])
            resume_label = self._session.fresh_temp(prefixes[1])
        else:
            statements.append(IRExprStmt(expr=IRCall(callee="__btrc_push_try", args=[], helper_ref="__btrc_push_try")))
        return TryCatchPlan(
            source=node,
            incoming=provenance.snapshot(),
            finally_only=finally_only,
            try_terminates=try_terminates,
            pending_name=pending_name,
            error_name=error_name,
            statements=statements,
            jump_frame=jump_frame,
            return_slot_managed=return_slot_managed,
            return_slot_is_thread=return_slot_is_thread,
            handler_label=handler_label,
            resume_label=resume_label,
        )

    @contextmanager
    def try_body_scope(self, plan: TryCatchPlan, provenance: CallableProvenance):
        """Isolate the ordinary statement traversal for a try branch.

        Under error returns the body's outermost scope continues at the
        statement's handler (section 2.7), whose jumps the plan keeps.
        """
        error_return = self._cleanup_scope.error_return
        self._session.in_try_depth += 1
        self._ownership.push_control_context("try")
        if plan.jump_frame is not None:
            plan.jump_frame.in_try_branch = True
            self._session.try_jump_stack.append(plan.jump_frame)
        plan.exceptional_capture = provenance.begin_exception_capture()
        if error_return:
            self._cleanup_scope.push_handler()
        try:
            with provenance.isolated_flow() as try_isolation:
                yield
            assert try_isolation.outgoing is not None
            plan.try_flow = try_isolation.outgoing
        finally:
            if error_return:
                plan.handler_jumps = tuple(self._cleanup_scope.pop_handler())
            if plan.jump_frame is not None:
                self._session.try_jump_stack.pop()
            if plan.exceptional_capture is None:
                exceptional_flows = []
            else:
                exceptional_flows = provenance.finish_exception_capture(plan.exceptional_capture)
            self._ownership.pop_control_context()
            self._session.in_try_depth -= 1
        if plan.try_body is None or plan.try_flow is None:
            raise CodegenError("try branch was not materialized")
        plan.user_try_falls_through = IRStatementSequence(plan.try_body.stmts).may_fall_through()
        if error_return:
            self._finish_handled_body(plan, provenance, exceptional_flows)
            return
        try_tail: list[IRStmt] = []
        if self._session.uses_any_helper({"__btrc_register_cleanup", "__btrc_register_direct_cleanup"}):
            self._session.require_helper("__btrc_discard_cleanups")
            try_tail.append(
                IRExprStmt(
                    expr=IRCall(
                        callee="__btrc_discard_cleanups",
                        args=[IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="try_top")],
                        helper_ref="__btrc_discard_cleanups",
                    )
                )
            )
        try_tail.extend(ExceptionLowerer.pop_try_frames(1))
        if plan.jump_frame is not None and plan.jump_frame.try_exit_used:
            plan.try_body = IRBlock(stmts=[plan.try_body, IRLabel(name=plan.jump_frame.try_exit_label), *try_tail])
        else:
            plan.try_body.stmts.extend(try_tail)
        provenance.join_flows(*exceptional_flows, plan.try_flow)
        plan.exceptional_entry = provenance.snapshot()
        if plan.finally_only:
            plan.statements.extend(ExceptionLowerer.finally_state_declarations(plan.error_name, plan.pending_name))
            plan.catch_body = IRBlock(stmts=ExceptionLowerer.capture_finally_error(plan.error_name, plan.pending_name))
            plan.catch_flow = plan.exceptional_entry
            plan.user_catch_falls_through = True
        else:
            plan.catch_bindings = tuple(self._catch_bindings(plan.source))

    def _finish_handled_body(
        self, plan: TryCatchPlan, provenance: CallableProvenance, exceptional_flows: Sequence[CallableFlowSnapshot]
    ) -> None:
        """The end of a try branch under error returns: no frame to pop, and a
        finally-only statement's error entry exists only when an error reaches it."""
        if plan.jump_frame is not None and plan.jump_frame.try_exit_used:
            plan.try_body = IRBlock(stmts=[plan.try_body, IRLabel(name=plan.jump_frame.try_exit_label)])
        provenance.join_flows(*exceptional_flows, plan.try_flow)
        plan.exceptional_entry = provenance.snapshot()
        if plan.finally_only:
            entry: list[IRStmt] = []
            if plan.handler_jumps:
                plan.statements.extend(ExceptionLowerer.finally_state_declarations(plan.error_name, plan.pending_name))
                entry = [*ExceptionLowerer.capture_finally_error(plan.error_name, plan.pending_name), self.caught()]
            plan.catch_body = IRBlock(stmts=entry)
            plan.catch_flow = plan.exceptional_entry
            plan.user_catch_falls_through = True
        else:
            plan.catch_bindings = tuple(self._catch_bindings(plan.source))

    def caught(self) -> IRExprStmt:
        """``__btrc_error_caught();``: a handler's entry, after it copied the message (section 2.7)."""
        self._session.require_helper(self.CAUGHT)
        self._session.require_helper(self.TLS_RECORD)
        return IRExprStmt(expr=IRCall(callee=self.CAUGHT, args=[], helper_ref=self.CAUGHT))

    def catch_prologue(self) -> list[IRStmt]:
        """What a catch body runs after its binding: under error returns the
        handler entry, before the source statements."""
        return [self.caught()] if self._cleanup_scope.error_return else []

    @contextmanager
    def catch_body_scope(self, plan: TryCatchPlan, provenance: CallableProvenance):
        """Isolate ordinary statement traversal for an explicit catch branch."""
        if plan.finally_only:
            raise CodegenError("finally-only transaction has no source catch block")
        if plan.jump_frame is not None:
            plan.jump_frame.in_try_branch = False
            self._session.try_jump_stack.append(plan.jump_frame)
        try:
            with provenance.isolated_flow() as catch_isolation:
                yield plan.catch_bindings
            assert catch_isolation.outgoing is not None
            plan.catch_flow = catch_isolation.outgoing
        finally:
            if plan.jump_frame is not None:
                self._session.try_jump_stack.pop()
        if plan.catch_body is None:
            raise CodegenError("catch branch was not materialized")
        plan.user_catch_falls_through = IRStatementSequence(plan.catch_body.stmts).may_fall_through()
        if plan.jump_frame is not None and plan.jump_frame.catch_exit_used:
            plan.catch_body = IRBlock(stmts=[plan.catch_body, IRLabel(name=plan.jump_frame.catch_exit_label)])

    def prepare_finally(self, plan: TryCatchPlan, provenance: CallableProvenance) -> None:
        """Join try/catch flows and emit the setjmp conditional before finally."""
        if plan.try_body is None or plan.try_flow is None:
            raise CodegenError("try branch was not completed")
        if plan.catch_body is None or plan.catch_flow is None:
            raise CodegenError("catch branch was not completed")
        if self._cleanup_scope.error_return:
            plan.statements.extend(self._handled_layout(plan))
        else:
            plan.statements.append(
                IRIf(
                    condition=ExceptionLowerer.setjmp_success_condition(),
                    then_block=plan.try_body,
                    else_block=plan.catch_body,
                )
            )
        continuation_flows: list[CallableFlowSnapshot] = []
        if plan.user_try_falls_through:
            continuation_flows.append(plan.try_flow)
        if not plan.finally_only and plan.user_catch_falls_through:
            continuation_flows.append(plan.catch_flow)
        plan.continuation_flows = tuple(continuation_flows)
        escape_flows = plan.jump_frame.escape_flows if plan.jump_frame is not None else ()
        if plan.source.finally_block:
            finally_entries: list[CallableFlowSnapshot] = []
            if plan.user_try_falls_through:
                finally_entries.append(plan.try_flow)
            if plan.finally_only or plan.user_catch_falls_through:
                finally_entries.append(plan.catch_flow)
            finally_entries.extend(escape_flows)
            if finally_entries:
                provenance.join_flows(*finally_entries)
            else:
                provenance.join_flows(plan.try_flow, plan.catch_flow)
        elif continuation_flows:
            provenance.join_flows(*continuation_flows)
        else:
            provenance.restore(plan.incoming)

    @staticmethod
    def _handled_layout(plan: TryCatchPlan) -> list[IRStmt]:
        """The body and its handler under error returns (section 2.7).

        ``B; goto R; H: <handler>; R:`` where ``H`` is the catch block or a
        finally-only statement's error entry. The jumps that leave the body's
        outermost scope name ``H``. A body that cannot fall through needs no
        ``goto R`` and no ``R``; a handler no error reaches is not emitted.
        """
        statements: list[IRStmt] = [plan.try_body]
        if not plan.handler_jumps:
            return statements
        for jump in plan.handler_jumps:
            jump.name = plan.handler_label
        falls_through = IRStatementSequence(statements).may_fall_through()
        if falls_through:
            statements.append(IRGoto(name=plan.resume_label))
        statements.append(IRLabel(name=plan.handler_label))
        if plan.finally_only:
            statements.extend(plan.catch_body.stmts)
        else:
            statements.append(plan.catch_body)
        if falls_through:
            statements.append(IRLabel(name=plan.resume_label))
        return statements

    @contextmanager
    def finally_body_scope(self, plan: TryCatchPlan, provenance: CallableProvenance):
        """Capture mutations made by an ordinary lowered finally block."""
        with self._ownership.finally_return_slot_guard(plan):
            plan.finally_capture = provenance.begin_mutation_capture()
            try:
                yield
            finally:
                plan.finally_mutations = provenance.finish_mutation_capture(plan.finally_capture)
        plan.finally_result = provenance.snapshot()

    def materialize_try_catch(
        self,
        plan: TryCatchPlan,
        provenance: CallableProvenance,
        dispatch_stmts: Sequence[IRStmt] = (),
    ) -> list[IRStmt]:
        """Materialize a completed try/catch/finally transaction."""
        if plan.try_body is None or plan.catch_body is None:
            raise CodegenError("try/catch branches were not materialized")
        if self._cleanup_scope.error_return:
            return self._materialize_handled(plan, provenance, dispatch_stmts)
        frame = plan.jump_frame
        any_escape = bool(frame is not None and (frame.return_flows or frame.break_flows or frame.continue_flows))
        if plan.source.finally_block:
            if plan.finally_body is None or plan.finally_result is None:
                raise CodegenError("finally branch was not materialized")
            if frame is not None and (not plan.finally_falls_through or not any_escape):
                plan.statements.append(
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.action_name)))
                )
                if frame.has_return_slot and not (plan.return_slot_managed or plan.return_slot_is_thread):
                    plan.statements.append(
                        IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.return_name)))
                    )
            plan.statements.extend(plan.finally_body.stmts)
            plan.statements.extend(plan.return_cleanup_exit)
            if plan.finally_falls_through:
                if plan.finally_only and plan.try_terminates:
                    plan.statements.extend(dispatch_stmts)
                    plan.statements.append(ExceptionLowerer.rethrow_finally_error(plan.error_name, plan.pending_name))
                else:
                    if plan.finally_only:
                        plan.statements.append(
                            ExceptionLowerer.rethrow_finally_error(plan.error_name, plan.pending_name)
                        )
                    plan.statements.extend(dispatch_stmts)
                    if not plan.continuation_flows:
                        plan.statements.append(IRExprStmt(expr=IRCall(callee="abort", args=[], never_returns=True)))
            elif plan.finally_only and plan.pending_name is not None:
                plan.statements.append(
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=plan.pending_name)))
                )
            if plan.continuation_flows and IRStatementSequence(plan.statements).may_fall_through():
                continuation_entry = provenance.merge_flows(*plan.continuation_flows)
                provenance.restore(
                    provenance.project_mutations(
                        all_result=plan.finally_result,
                        continuation_entry=continuation_entry,
                        mutated=plan.finally_mutations,
                    )
                )
            else:
                provenance.restore(plan.incoming)
            return plan.statements
        if frame is not None:
            if not any_escape:
                plan.statements.append(
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.action_name)))
                )
                if frame.has_return_slot and not (plan.return_slot_managed or plan.return_slot_is_thread):
                    plan.statements.append(
                        IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.return_name)))
                    )
            else:
                plan.statements.extend(dispatch_stmts)
        if not plan.continuation_flows:
            # Both structured branches terminate, but GCC 15 with ASan can
            # conservatively treat a setjmp-backed conditional containing a
            # VLA as falling through. Keep the impossible edge explicit in C
            # without changing the source-level control-flow contract.
            plan.statements.append(
                IRExprStmt(
                    expr=IRCall(
                        callee="abort",
                        args=[],
                        never_returns=True,
                    )
                )
            )
        return plan.statements

    def _materialize_handled(
        self,
        plan: TryCatchPlan,
        provenance: CallableProvenance,
        dispatch_stmts: Sequence[IRStmt],
    ) -> list[IRStmt]:
        """``materialize_try_catch`` under error returns (section 2.7).

        The `finally` body follows the layout. After it, a finally-only
        statement whose error entry exists raises the parked message again
        when the flag was pending, and jumps to the stage covering the
        statement; then the return, break and continue dispatch. A throw in a
        `catch` leaves through its own scope and skips the sibling `finally`.
        """
        frame = plan.jump_frame
        any_escape = bool(frame is not None and (frame.return_flows or frame.break_flows or frame.continue_flows))
        statements = plan.statements
        if plan.source.finally_block:
            if plan.finally_body is None or plan.finally_result is None:
                raise CodegenError("finally branch was not materialized")
            if frame is not None and (not plan.finally_falls_through or not any_escape):
                statements.append(
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.action_name)))
                )
                if frame.has_return_slot and not (plan.return_slot_managed or plan.return_slot_is_thread):
                    statements.append(
                        IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.return_name)))
                    )
            statements.extend(plan.finally_body.stmts)
            parked = plan.finally_only and bool(plan.handler_jumps)
            if plan.finally_falls_through:
                if parked:
                    statements.append(
                        IRIf(
                            condition=IRVar(name=plan.pending_name),
                            then_block=IRBlock(stmts=self.raise_error(self.finally_error_message(plan.error_name))),
                        )
                    )
                statements.extend(dispatch_stmts)
            elif parked:
                # Nothing reads the flag after a finally body that cannot fall
                # through; the read goes beside its declaration, which code after
                # that body could not keep reachable.
                position = next(
                    index
                    for index, statement in enumerate(statements)
                    if isinstance(statement, IRVarDecl) and statement.name == plan.pending_name
                )
                statements.insert(
                    position + 1,
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=plan.pending_name))),
                )
            self._close_unreachable_end(plan, statements)
            if plan.continuation_flows and IRStatementSequence(statements).may_fall_through():
                continuation_entry = provenance.merge_flows(*plan.continuation_flows)
                provenance.restore(
                    provenance.project_mutations(
                        all_result=plan.finally_result,
                        continuation_entry=continuation_entry,
                        mutated=plan.finally_mutations,
                    )
                )
            else:
                provenance.restore(plan.incoming)
            return statements
        if frame is not None:
            if not any_escape:
                statements.append(
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.action_name)))
                )
                if frame.has_return_slot and not (plan.return_slot_managed or plan.return_slot_is_thread):
                    statements.append(
                        IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name=frame.return_name)))
                    )
            else:
                statements.extend(dispatch_stmts)
        self._close_unreachable_end(plan, statements)
        return statements

    @staticmethod
    def _close_unreachable_end(plan: TryCatchPlan, statements: list[IRStmt]) -> None:
        """End with ``abort()`` a statement no source path leaves normally but
        whose C may still fall through, after a return, break or continue
        dispatch or a parked error's rethrow, so strict C sees no fall-through."""
        if not plan.continuation_flows and IRStatementSequence(statements).may_fall_through():
            statements.append(IRExprStmt(expr=IRCall(callee="abort", args=[], never_returns=True)))

    def _catch_bindings(self, node):
        if not node.catch_var:
            return []
        from src.compiler.python.syntax.ast.generated import TypeExpr

        self._session.require_helper("__btrc_strdup")
        self._session.require_helper("__btrc_string_adopt")
        return [
            ExceptionBinding(
                name=node.catch_var,
                c_type="char*",
                type_expr=TypeExpr(base="string"),
                value=IRCall(
                    callee="__btrc_string_adopt",
                    args=[
                        IRCall(
                            callee="__btrc_strdup",
                            args=[IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="error_msg")],
                            helper_ref="__btrc_strdup",
                        )
                    ],
                    helper_ref="__btrc_string_adopt",
                ),
                owned=True,
            )
        ]

    def lower_throw(self, node: ThrowStmt, provenance: CallableProvenance) -> list[IRStmt]:
        """A throw raises its message. Under error returns it then jumps to the
        pad covering it, which releases an owned message after the runtime
        copied it (section 2.7)."""
        if not self._cleanup_scope.error_return:
            self._require_setjmp()
            self._session.require_helper("__btrc_throw")
        prepared = self._expressions.prepare_value(
            node.expr,
            TypeExpr(base="string"),
            provenance,
        )
        operand = self._ownership.materialize_terminal_operand(
            prepared.value,
            prepared.effective_type,
            owned=prepared.owned,
        )
        if self._cleanup_scope.error_return:
            return [*operand.statements, *self.raise_error(operand.value)]
        return [
            *operand.statements,
            IRExprStmt(
                expr=IRCall(
                    callee="__btrc_throw",
                    args=[operand.value],
                    helper_ref="__btrc_throw",
                    never_returns=True,
                )
            ),
        ]

    @staticmethod
    def setjmp_success_condition():
        """Build ``setjmp(current_frame.env) == 0`` without rendered C."""
        frame = IRIndex(
            obj=IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="try_stack"),
            index=IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="try_top"),
        )
        return IRBinOp(
            left=IRCall(callee="setjmp", args=[IRFieldAccess(obj=frame, field="env", arrow=True)]),
            op="==",
            right=IRLiteral(text="0"),
        )

    def native_callback_boundary(self, body: IRBlock, failure: IRBlock | None = None) -> IRBlock:
        """Contain BTRC failures before they can unwind a foreign stack frame.

        A BTRC exception reaching the boundary has already run its cleanups and
        popped the boundary's frame. It terminates, unless `failure` handles it
        (a Java natives thunk raising it in Java, failure = "throw"); the
        exception's message is then in __btrc_tls.error_msg.
        """
        if failure is None:
            failure = self._abort_native_failure()
        if self._cleanup_scope.error_return:
            marker = IRBlock()
            self._native_handlers[id(marker)] = marker, body, failure
            return IRBlock([marker])
        self._require_setjmp()
        self._session.require_helper("__btrc_push_try")
        return IRBlock(
            [
                IRExprStmt(IRCall("__btrc_push_try", [], helper_ref="__btrc_push_try")),
                IRIf(self.setjmp_success_condition(), body, failure),
            ]
        )

    def _abort_native_failure(self) -> IRBlock:
        return IRBlock(
            stmts=[
                IRExprStmt(
                    expr=IRCall(
                        callee="fputs",
                        args=[IRLiteral(text='"BTRC native callback failed: "'), IRVar(name="stderr")],
                    )
                ),
                IRExprStmt(
                    expr=IRCall(
                        callee="fputs",
                        args=[
                            self.native_failure_message(),
                            IRVar(name="stderr"),
                        ],
                    )
                ),
                IRExprStmt(expr=IRCall(callee="abort", args=[], never_returns=True)),
            ]
        )

    def native_failure_message(self):
        if self._cleanup_scope.error_return:
            return IRVar("__btrc_callback_failure")
        return IRFieldAccess(IRVar("__btrc_tls"), "error_msg")

    def leave_callback(self):
        return [] if self._cleanup_scope.error_return else self.pop_try_frames(1)

    @staticmethod
    def pop_try_frames(depth: int) -> list[IRExprStmt]:
        """Discard ``depth`` active generated try frames."""
        if depth <= 0:
            return []
        top = IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="try_top")
        if depth == 1:
            expression = IRUnaryOp(op="--", operand=top, prefix=False)
        else:
            expression = IRBinOp(left=top, op="-=", right=IRLiteral(text=str(depth)))
        return [IRExprStmt(expr=expression)]

    @staticmethod
    def finally_state_declarations(error_name, pending_name=None):
        """Declare stable state for an exception crossing a finally body."""
        declarations = []
        if pending_name is not None:
            declarations.append(IRVarDecl(c_type=CType(text="bool"), name=pending_name, init=IRLiteral(text="false")))
        declarations.append(
            IRVarDecl(
                c_type=CType(text="char"), name=error_name, array_size=IRLiteral(text="1024"), init=IRLiteral(text='""')
            )
        )
        return declarations

    @staticmethod
    def capture_finally_error(error_name, pending_name=None):
        """Copy the active runtime error into a finally-only handler's state."""
        statements = []
        if pending_name is not None:
            statements.append(IRAssign(target=IRVar(name=pending_name), value=IRLiteral(text="true")))
        statements.append(
            IRExprStmt(
                expr=IRCall(
                    callee="__btrc_copy_error_message",
                    args=[
                        IRCast(target_type=CType(text="char*"), expr=IRVar(name=error_name)),
                        IRSizeof(operand=IRVar(name=error_name)),
                        IRFieldAccess(obj=IRVar(name="__btrc_tls"), field="error_msg"),
                    ],
                    helper_ref="__btrc_copy_error_message",
                )
            )
        )
        return statements

    @staticmethod
    def finally_error_message(error_name):
        """View volatile setjmp-preserved storage through a read-only C API."""
        return IRCast(target_type=CType(text="const char*"), expr=IRVar(name=error_name))

    @staticmethod
    def rethrow_finally_error(error_name, pending_name=None):
        """Build the structured rethrow after a single shared finally body."""
        rethrow = IRExprStmt(
            expr=IRCall(
                callee="__btrc_throw",
                args=[ExceptionLowerer.finally_error_message(error_name)],
                helper_ref="__btrc_throw",
                never_returns=True,
            )
        )
        if pending_name is None:
            return rethrow
        return IRIf(condition=IRVar(name=pending_name), then_block=IRBlock(stmts=[rethrow]))


class SetjmpUnitSolver:
    """One module unit's setjmp call effects, re-solved as other units' summaries move.

    The first solve analyzes every function. A later one re-analyzes only the
    functions whose flow consulted an external summary that moved, then any
    function that consulted one of theirs that moved in turn. Summaries only
    grow, so continuing from the previous fixed point reaches the least fixed
    point for the new external summaries.
    """

    def __init__(self, module: IRModule, *, flow_roots: Collection[str] | None = None) -> None:
        self._type_facts = ExceptionLowerer.pointer_type_facts(module)
        self._definitions = {function.name: function for function in module.function_defs}
        # Snapshot the safety consumers once. An empty set retains no flows;
        # None keeps the full-flow API for callers that inspect every body.
        self._flow_roots = frozenset(self._definitions if flow_roots is None else flow_roots)
        self._globals = ExceptionLowerer._global_storages(module, self._type_facts)
        self._declared = {
            declaration.name: declaration
            for declaration in module.function_decls
            if declaration.name not in self._definitions
        }
        self._catalog: FunctionEffectCatalog | None = None
        self._flows: dict[str, PointerFlowResult] = {}
        self._consulted_by: dict[str, set[str]] = {}
        self._externals_of: dict[str, set[str]] = {}
        self._users: dict[str, set[str]] = {}

    def solve(self, solved: Mapping[str, FunctionEffect]) -> tuple[dict[str, SetjmpCallEffects], set[str]]:
        """Solve every summary; return root flows and all consulted summaries."""
        if self._catalog is None:
            external = {
                name: solved[name]
                if name in solved
                else FunctionEffectCatalog.external_effect(declaration, self._type_facts)
                for name, declaration in self._declared.items()
            }
            self._catalog = FunctionEffectCatalog(set(self._definitions), external, set(solved))
            pending = set(self._definitions)
        else:
            pending = set()
            for name in self._declared:
                if name in solved and self._catalog.external(name) != solved[name]:
                    self._catalog.update_external(name, solved[name])
                    pending |= self._users.get(name, set())
        catalog = self._catalog
        while pending:
            moved: set[str] = set()
            for name, function in self._definitions.items():
                if name not in pending:
                    continue
                catalog.consulted = set()
                catalog.consulted_external = set()
                flow = ExceptionLowerer.analyze_pointer_flow(function, self._globals, self._type_facts, catalog)
                self._consulted_by[name] = catalog.consulted
                for previous in self._externals_of.get(name, ()):
                    self._users[previous].discard(name)
                self._externals_of[name] = catalog.consulted_external
                for external_name in catalog.consulted_external:
                    self._users.setdefault(external_name, set()).add(name)
                catalog.consulted = None
                catalog.consulted_external = None
                if name in self._flow_roots:
                    self._flows[name] = flow
                parameters = [flow.storages[id(parameter)] for parameter in function.params]
                if catalog.merge(name, ExceptionLowerer._flow_effect(flow, parameters)):
                    moved.add(name)
            pending = {name for name, consulted in self._consulted_by.items() if consulted & moved}
        consulted_external = set().union(*self._externals_of.values()) if self._externals_of else set()
        effects = {name: SetjmpCallEffects(catalog=catalog, flow=flow) for name, flow in self._flows.items()}
        return effects, consulted_external

    def summaries(self) -> dict[str, FunctionEffect]:
        """Every definition's summary, including functions with no retained flow."""
        return self._catalog.summaries() if self._catalog is not None else {}
