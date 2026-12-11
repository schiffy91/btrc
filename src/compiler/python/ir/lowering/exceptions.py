"""Cohesive exceptions IR lowering owner."""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from src.compiler.python.abi.hosted import HOSTED_ABI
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
    # Under error returns (section 2.7): the handler's entry label and the
    # label after it (``__btrc_catch``/``__btrc_try_end``, or for a
    # finally-only statement ``__btrc_finally_entry``/``__btrc_finally_body``),
    # and the jumps of the body that reach the handler.
    handler_label: str = ""
    resume_label: str = ""
    handler_jumps: tuple[IRGoto, ...] = ()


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
    _ORDER_PURE_HELPERS = frozenset({"__btrc_string_or_empty"})

    def __init__(self, session: LoweringSession, cleanup_scope: CleanupScopeState) -> None:
        self._session = session
        self._scope = cleanup_scope
        self._slots: list[str] = []
        self._declared = 0
        self._pending_slots: set[str] = set()
        self._nesting = 0
        self._holds_cache: dict[int, bool] = {}
        # The first refused statement's obligation and node, reported once the
        # function that holds it is known.
        self.refused: _PlacementRefused | None = None

    # -- entry ------------------------------------------------------------------

    def place(self, statements: list[IRStmt], start: int = 0, first_slot: int | None = None) -> None:
        """Place ``statements[start:]``, lowered when ``first_slot`` of the
        innermost scope's slots were declared (by default all of them)."""
        scope = self._scope
        if start >= len(statements):
            return
        tail = statements[start:]
        if not any(self._statement_holds(statement) for statement in tail):
            self._holds_cache.clear()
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
            self._holds_cache.clear()
            placed.extend(out)
        self._holds_cache.clear()
        statements[start:] = placed

    # -- what needs placing -----------------------------------------------------

    def holds(self, expression: object) -> bool:
        """Whether ``expression`` evaluates a guarded call with no guard yet."""
        if expression is None:
            return False
        root_key = id(expression)
        cached = self._holds_cache.get(root_key)
        if cached is not None:
            return cached
        pending: list[tuple[object, int]] = [(expression, 0)]
        while pending:
            node, stage = pending[-1]
            node_key = id(node)
            if node_key in self._holds_cache:
                pending.pop()
                continue
            if stage == 0:
                if self._scope.unplaced(node):
                    self._holds_cache[node_key] = True
                    pending.pop()
                    continue
                children = self._children(node)
                if not children:
                    self._holds_cache[node_key] = False
                    pending.pop()
                    continue
                pending[-1] = (node, 1)
                for child in reversed(children):
                    if child is not None and id(child) not in self._holds_cache:
                        pending.append((child, 0))
            else:
                pending.pop()
                self._holds_cache[node_key] = any(
                    child is not None and self._holds_cache.get(id(child), False) for child in self._children(node)
                )
        return self._holds_cache[root_key]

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
    def _evaluated(cls, expression: object) -> Iterator[object]:
        """Every node ``expression`` evaluates, pre-order; ``sizeof`` operands are not evaluated."""
        stack = [expression]
        while stack:
            node = stack.pop()
            if node is None:
                continue
            yield node
            stack.extend(reversed(cls._children(node)))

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
        self._holds_cache.clear()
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
                or (isinstance(statement.target, IRVar) and statement.target.name in self._slots[: self._declared])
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
            self._element(statement.update, update)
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
            if len(out) != before and any(self._effect(previous, self._scope) for previous in earlier):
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
    def _effect(cls, expression: object, scope: CleanupScopeState) -> bool:
        """Whether evaluating ``expression`` changes anything: a call, an assignment, ``++`` or ``--``.

        A checked division or remainder is not one: it changes nothing a later call sees.
        """
        for node in cls._evaluated(expression):
            if isinstance(node, IRCall) and (
                scope.order_pure(node)
                or node.callee in cls._ORDER_PURE_HELPERS
                or node.helper_ref in cls._ORDER_PURE_HELPERS
            ):
                continue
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

    def pending_native_handler_bodies(self) -> list[IRBlock]:
        """Guarded callback handler bodies awaiting placement in finish_error_frames."""
        return [body for _marker, body, _failure in self._native_handlers.values()]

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
        self.place(statements, 0, 0)
        statements.extend(self._lifetime.unwind_pad(IRStatementSequence(statements).may_fall_through()))

    def close_block_scope(self, statements: list[IRStmt], falls_through: bool) -> list[IRStmt]:
        """The pad that closes one lowered block's scope (section 2.5)."""
        return self._lifetime.unwind_pad(falls_through)

    def open_array_scopes(self, statements: Sequence[IRStmt]) -> int:
        """Under error returns, open one scope for each runtime-sized array that
        ``statements``, just lowered at a block's top level, declare: each nests
        the rest of its block in a C block of its own (section 2.5)."""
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

    ARITHMETIC_TYPE_WORDS = frozenset(
        {"_Bool", "bool", "char", "double", "float", "int", "long", "short", "signed", "unsigned"}
    )

    @classmethod
    def frame_zero(cls, return_type: CType) -> IRExpr | None:
        """What a function returns when an error leaves it (I2): nothing, NULL, 0 or ``(T){0}``."""
        text = return_type.text.strip()
        if text == "void":
            return None
        if text.endswith("*"):
            return IRLiteral(text="NULL")
        if all(word in cls.ARITHMETIC_TYPE_WORDS for word in text.split()):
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
                    self._lifetime.declare_managed_slot(declaration, value_type)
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

        finally_only = node.catch_block is None and node.finally_block is not None
        # Under error returns the rethrow after a `finally` always reads the
        # pending flag, the shape Stage 5 recognizes (section 4.5).
        pending_name = self._session.fresh_temp("__btrc_finally_pending") if (finally_only) else None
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
                if return_slot_managed:
                    # D13: the return slot holds its own reference, as a slot
                    # of the scope that holds the try statement (section 2.7).
                    self._lifetime.declare_managed_slot(return_decl, self._session.current_return_type)
                elif return_slot_is_thread:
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
                control_depth=len(self._session.control_context),
                callable_depth=provenance.scope_depth,
            )
        handler_label = resume_label = ""
        prefixes = (
            ("__btrc_finally_entry", "__btrc_finally_body") if finally_only else ("__btrc_catch", "__btrc_try_end")
        )
        handler_label = self._session.fresh_temp(prefixes[0])
        resume_label = self._session.fresh_temp(prefixes[1])
        return TryCatchPlan(
            source=node,
            incoming=provenance.snapshot(),
            finally_only=finally_only,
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
        self._session.in_try_depth += 1
        self._ownership.push_control_context("try")
        if plan.jump_frame is not None:
            plan.jump_frame.in_try_branch = True
            self._session.try_jump_stack.append(plan.jump_frame)
        plan.exceptional_capture = provenance.begin_exception_capture()
        self._cleanup_scope.push_handler()
        try:
            with provenance.isolated_flow() as try_isolation:
                yield
            assert try_isolation.outgoing is not None
            plan.try_flow = try_isolation.outgoing
        finally:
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
        self._finish_handled_body(plan, provenance, exceptional_flows)
        return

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
        return [self.caught()]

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
        """Join try and catch flows before lowering the finally body."""
        if plan.try_body is None or plan.try_flow is None:
            raise CodegenError("try branch was not completed")
        if plan.catch_body is None or plan.catch_flow is None:
            raise CodegenError("catch branch was not completed")
        plan.statements.extend(self._handled_layout(plan))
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
        return self._materialize_handled(plan, provenance, dispatch_stmts)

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
        return [*operand.statements, *self.raise_error(operand.value)]

    def native_callback_boundary(self, body: IRBlock, failure: IRBlock | None = None) -> IRBlock:
        """Contain BTRC failures before they can unwind a foreign stack frame.

        A BTRC exception reaching the boundary has already run its cleanups and
        popped the boundary's frame. It terminates, unless `failure` handles it
        (a Java natives thunk raising it in Java, failure = "throw"); the
        exception's message is then in __btrc_tls.error_msg.
        """
        if failure is None:
            failure = self._abort_native_failure()
        marker = IRBlock()
        self._native_handlers[id(marker)] = marker, body, failure
        return IRBlock([marker])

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
        return IRVar("__btrc_callback_failure")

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
        """View the saved message through the read-only runtime API."""
        return IRCast(target_type=CType(text="const char*"), expr=IRVar(name=error_name))
