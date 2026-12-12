"""Stage 5 loop optimizations: element accessors and bounds-check versioning.

`ElementAccessors` recognizes a collection's checked element accessors: a
`get` or `set` that tests its index against a length field, raises on
failure, and otherwise reads or stores one element of a data field with no
ownership work. Such an accessor changes no field of any object, which the ARC
pass relies on to keep a borrowed field pinned across it.

`BoundsCheckVersioning` gives a counted innermost loop whose accessor calls
provably stay inside their collections a second copy with those calls replaced
by direct element accesses, and selects between the copies with one test
before the loop. The test is a sufficient condition for every replaced access
being in range; when it fails, the original loop runs unchanged, so an
out-of-range access raises the same error at the same iteration.

Mirrors src/compiler/btrc/ir/optimization/Loops.btrc; both compilers must
produce the same IR.
"""

from __future__ import annotations

import dataclasses
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Protocol

from ..nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRCxxDelete,
    IRCxxExceptionBoundary,
    IRCxxNew,
    IRDeref,
    IRDoWhile,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDef,
    IRGoto,
    IRIf,
    IRIndex,
    IRInitializerList,
    IRLabel,
    IRLiteral,
    IRModule,
    IRNode,
    IRObjectiveCAutoreleasePool,
    IRObjectiveCBlock,
    IRObjectiveCExceptionBoundary,
    IRObjectiveCMessage,
    IRReturn,
    IRStmtExpr,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from .exceptions.guards import ErrorGuardPruner

_RAISE_PATH_CALLEES = frozenset({"snprintf", "__btrc_string_alloc", "__btrc_error_raise", "__btrc_string_release"})
_RETAIN_HELPERS = frozenset(
    {"__btrc_arc_retain", "__btrc_arc_retain_nonnull", "__btrc_arc_retain_local", "__btrc_string_retain"}
)
_RELEASE_HELPERS = frozenset(
    {
        "__btrc_arc_release",
        "__btrc_arc_release_acyclic",
        "__btrc_arc_release_acyclic_local",
        "__btrc_arc_release_stack",
        "__btrc_arc_release_nonnull",
        "__btrc_arc_release_acyclic_nonnull",
        "__btrc_string_release",
    }
)
_ASSIGNMENT_OPS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="})
_INCDEC_OPS = frozenset({"++", "--"})
_HANDLER_PREFIXES = ("__btrc_catch_", "__btrc_finally_entry_")
_FINALLY_PREFIX = "__btrc_finally_"
_NATIVE_NODES = (
    IRObjectiveCAutoreleasePool,
    IRObjectiveCBlock,
    IRObjectiveCExceptionBoundary,
    IRObjectiveCMessage,
    IRCxxDelete,
    IRCxxExceptionBoundary,
    IRCxxNew,
)
_LOOP_NODES = (IRFor, IRWhile, IRDoWhile)
# Math functions that read only their scalar arguments and write nothing.
_PURE_MATH = frozenset(
    {
        "atan2",
        "atan2f",
        "ceil",
        "ceilf",
        "cos",
        "cosf",
        "exp",
        "expf",
        "fabs",
        "fabsf",
        "floor",
        "floorf",
        "fmax",
        "fmaxf",
        "fmin",
        "fminf",
        "fmod",
        "fmodf",
        "log",
        "log10",
        "log10f",
        "logf",
        "pow",
        "powf",
        "round",
        "roundf",
        "sin",
        "sinf",
        "sqrt",
        "sqrtf",
        "tan",
        "tanf",
        "tanh",
        "tanhf",
        "trunc",
        "truncf",
    }
)


class PureScalarCalls:
    """Calls that read only their value arguments and write no object."""

    @staticmethod
    def contains(name: str) -> bool:
        """A libm function or scalar GPU builtin helper."""

        return name in _PURE_MATH or (name.startswith("__btrc_gpu_") and name.endswith(("_float", "_int", "_uint")))


_ALLOCATORS = frozenset({"__btrc_safe_calloc", "__btrc_safe_malloc", "calloc", "malloc"})
_REALLOCATORS = frozenset({"__btrc_safe_realloc", "realloc"})


@dataclass(frozen=True)
class ElementAccessor:
    """One recognized checked element accessor."""

    name: str
    writes: bool
    data_field: str
    length_field: str


class ElementAccessors:
    """Recognize the checked element accessors of a module by their shape."""

    @classmethod
    def collect(cls, module: IRModule) -> dict[str, ElementAccessor]:
        accessors: dict[str, ElementAccessor] = {}
        for function in module.function_defs:
            accessor = cls.recognize(function)
            if accessor is not None:
                accessors[function.name] = accessor
        return accessors

    @classmethod
    def recognize(cls, function: IRFunctionDef) -> ElementAccessor | None:
        """The accessor ``function`` is, or None.

        A get is ``if (i < 0 || i >= self->LEN) { raise; goto exit; }
        return self->DATA[i]; exit: return 0;``. A set stores
        ``self->DATA[i] = value`` in place of the return, directly or through
        two storage temporaries, then returns.
        """

        body = function.body
        params = function.params
        if body is None or not function.error_exit or len(params) not in (2, 3):
            return None
        if params[1].c_type.text != "int" or not params[0].c_type.text.endswith("*"):
            return None
        receiver = params[0].name
        index = params[1].name
        writes = len(params) == 3
        stmts = body.stmts
        if len(stmts) != (5 if writes else 4):
            return None
        length_field = cls._bounds_check(stmts[0], receiver, index, function.error_exit)
        if not length_field:
            return None
        exit_label = stmts[-2]
        if not isinstance(exit_label, IRLabel) or exit_label.name != function.error_exit:
            return None
        if not isinstance(stmts[-1], IRReturn):
            return None
        if writes:
            data_field = cls._store(stmts[1], receiver, index, params[2].name)
            tail = stmts[2]
            if not isinstance(tail, IRReturn) or tail.value is not None or stmts[-1].value is not None:
                return None
        else:
            read = stmts[1]
            data_field = cls._element(read.value, receiver, index) if isinstance(read, IRReturn) else ""
        if not data_field or data_field == length_field:
            return None
        return ElementAccessor(function.name, writes, data_field, length_field)

    @classmethod
    def _bounds_check(cls, statement: IRNode, receiver: str, index: str, exit_label: str) -> str:
        """The length field of ``if (index < 0 || index >= receiver->LEN) { raise }``, or ""."""

        if not isinstance(statement, IRIf) or statement.else_block is not None or statement.then_block is None:
            return ""
        condition = statement.condition
        if not (isinstance(condition, IRBinOp) and condition.op == "||"):
            return ""
        low, high = condition.left, condition.right
        if not (
            isinstance(low, IRBinOp)
            and low.op == "<"
            and cls._is_var(low.left, index)
            and isinstance(low.right, IRLiteral)
            and low.right.text == "0"
        ):
            return ""
        if not (isinstance(high, IRBinOp) and high.op == ">=" and cls._is_var(high.left, index)):
            return ""
        length = high.right
        if not (isinstance(length, IRFieldAccess) and length.arrow and cls._is_var(length.obj, receiver)):
            return ""
        raise_path = statement.then_block.stmts
        if not raise_path or not isinstance(raise_path[-1], IRGoto) or raise_path[-1].name != exit_label:
            return ""
        raises = False
        for node in IRNode.walk_value(statement.then_block):
            if isinstance(node, IRCall):
                if not isinstance(node.callee, str) or node.callee not in _RAISE_PATH_CALLEES:
                    return ""
                raises = raises or node.callee == "__btrc_error_raise"
            elif isinstance(node, IRGoto):
                if node.name != exit_label:
                    return ""
            elif isinstance(node, (IRLabel, *_NATIVE_NODES, *_LOOP_NODES)) or not cls._stores_only_locals(node):
                return ""
        return length.field if raises else ""

    @staticmethod
    def _stores_only_locals(node: IRNode) -> bool:
        if isinstance(node, IRAssign):
            target = node.target
        elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
            target = node.left
        elif isinstance(node, IRUnaryOp) and node.op in _INCDEC_OPS:
            target = node.operand
        elif isinstance(node, IRAddressOf):
            target = node.expr
        else:
            return True
        while isinstance(target, IRCast):
            target = target.expr
        return isinstance(target, IRVar)

    @classmethod
    def _element(cls, node: IRNode | None, receiver: str, index: str) -> str:
        """The data field of ``receiver->DATA[index]``, or ""."""

        if not isinstance(node, IRIndex) or not cls._is_var(node.index, index):
            return ""
        data = node.obj
        if isinstance(data, IRFieldAccess) and data.arrow and cls._is_var(data.obj, receiver):
            return data.field
        return ""

    @classmethod
    def _store(cls, statement: IRNode, receiver: str, index: str, value: str) -> str:
        """The data field a set's store writes, or ""."""

        if not isinstance(statement, IRExprStmt):
            return ""
        expression = statement.expr
        if isinstance(expression, IRBinOp):
            if expression.op == "=" and cls._is_var(expression.right, value):
                return cls._element(expression.left, receiver, index)
            return ""
        if not isinstance(expression, IRStmtExpr) or not isinstance(expression.result, IRCommaExpr):
            return ""
        decls = expression.stmts
        steps = expression.result.expressions
        if len(decls) != 2 or len(steps) != 3:
            return ""
        if not all(isinstance(decl, IRVarDecl) and decl.init is None for decl in decls):
            return ""
        pointer, offset = decls[0].name, decls[1].name
        if decls[1].c_type.text != "int" or not all(isinstance(step, IRBinOp) and step.op == "=" for step in steps):
            return ""
        load, position, store = steps
        if not (cls._is_var(load.left, pointer) and cls._is_var(position.left, offset)):
            return ""
        if not cls._is_var(position.right, index) or not cls._is_var(store.right, value):
            return ""
        data = load.right
        if not (isinstance(data, IRFieldAccess) and data.arrow and cls._is_var(data.obj, receiver)):
            return ""
        target = store.left
        if not (isinstance(target, IRIndex) and cls._is_var(target.obj, pointer) and cls._is_var(target.index, offset)):
            return ""
        return data.field

    @staticmethod
    def _is_var(node: IRNode | None, name: str) -> bool:
        return isinstance(node, IRVar) and node.name == name


@dataclass
class _Access:
    """One accessor call the versioned loop replaces."""

    call: IRCall
    accessor: ElementAccessor
    path: list[IRNode]
    fields: list[str]
    terms: list[tuple[str, IRNode]]
    guard: IRIf | None
    guard_list: list[IRNode] | None


@dataclass
class _FunctionFacts:
    """Name facts of one function that every loop in it reads."""

    escaped: set[str] = field(default_factory=set)
    types: dict[str, set[str]] = field(default_factory=dict)
    assignments: dict[str, int] = field(default_factory=dict)
    gotos: dict[str, int] = field(default_factory=dict)
    next_number: int = 1

    def is_int(self, name: str) -> bool:
        return self.types.get(name) == {"int"}

    def type_of(self, name: str) -> str:
        types = self.types.get(name, set())
        return next(iter(types)) if len(types) == 1 else ""


class LoopAnalysis(Protocol):
    """The traversal and mutation facts the bounds proof needs from its caller."""

    def statement_lists(self, root: IRNode | None) -> list[list[IRNode]]: ...

    def nodes_modify_field(self, nodes: list[IRNode], field_name: str) -> bool: ...


class BoundsCheckVersioning:
    """Version counted innermost loops whose element accesses provably stay in range."""

    def __init__(
        self,
        module: IRModule,
        accessors: dict[str, ElementAccessor],
        arc: LoopAnalysis,
        *,
        restrict_allowed: bool = True,
    ) -> None:
        self._module = module
        self._accessors = accessors
        self._arc = arc
        # `restrict` needs every method of a receiver class in view, which a
        # module unit or an archive does not give.
        self._restrict_allowed = restrict_allowed
        self._struct_fields: dict[str, dict[str, str]] = {}
        self._defined: set[str] = set()
        self._owned: dict[str, bool] = {}
        self.versioned = 0
        self.restricted = 0

    def run(self) -> IRModule:
        if not self._accessors:
            return self._module
        for struct in self._module.struct_defs:
            self._struct_fields.setdefault(struct.name, {f.name: f.c_type.text for f in struct.fields})
        self._defined = {function.name for function in self._module.function_defs if function.body is not None}
        for function in self._module.function_defs:
            if function.body is not None and function.error_state:
                self._version_function(function)
        return self._module

    # -- discovery -------------------------------------------------------------

    def _version_function(self, function: IRFunctionDef) -> None:
        candidates: list[tuple[list[IRNode], IRFor]] = []
        for stmts in self._arc.statement_lists(function.body):
            for statement in stmts:
                if isinstance(statement, IRFor) and self._is_candidate(statement):
                    candidates.append((stmts, statement))
        if not candidates:
            return
        facts = self._function_facts(function)
        for stmts, loop in candidates:
            accesses = self._plan(function, facts, loop)
            if accesses:
                self._apply(function, facts, stmts, loop, accesses)

    def _is_candidate(self, loop: IRFor) -> bool:
        if loop.init is not None or not isinstance(loop.body, IRBlock):
            return False
        names_accessor = False
        for node in IRNode.walk_value(loop.body):
            if isinstance(node, _LOOP_NODES):
                return False
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in self._accessors:
                names_accessor = True
        return names_accessor

    def _function_facts(self, function: IRFunctionDef) -> _FunctionFacts:
        facts = _FunctionFacts()
        generated = self._module.temporary_names
        highest = 0

        def note(name: str) -> None:
            nonlocal highest
            if name in generated:
                prefix, _, number = name.rpartition("_")
                if prefix and number.isdigit():
                    highest = max(highest, int(number))

        for param in function.params:
            facts.types.setdefault(param.name, set()).add(param.c_type.text)
        note(function.error_exit)
        note(function.error_state)
        for node in IRNode.walk_value(function.body):
            if isinstance(node, IRVarDecl):
                facts.types.setdefault(node.name, set()).add(node.c_type.text)
                if node.init is not None:
                    facts.assignments[node.name] = facts.assignments.get(node.name, 0) + 1
                note(node.name)
            elif isinstance(node, IRAddressOf):
                target = self._unwrap(node.expr)
                if isinstance(target, IRVar):
                    facts.escaped.add(target.name)
            elif isinstance(node, (IRVar, IRLabel)):
                note(node.name)
            elif isinstance(node, IRGoto):
                facts.gotos[node.name] = facts.gotos.get(node.name, 0) + 1
                note(node.name)
            elif isinstance(node, IRCall):
                note(node.unwind)
            target = self._assigned_var(node)
            if target:
                facts.assignments[target] = facts.assignments.get(target, 0) + 1
        facts.next_number = highest + 1
        return facts

    # -- planning --------------------------------------------------------------

    def _plan(self, function: IRFunctionDef, facts: _FunctionFacts, loop: IRFor) -> list[_Access]:
        induction = self._induction(loop)
        if not induction or induction in facts.escaped or not facts.is_int(induction):
            return []
        body = loop.body
        assigned: set[str] = set()
        declared: set[str] = set()
        body_gotos: dict[str, int] = {}
        labels: list[str] = []
        for node in IRNode.walk_value([loop.condition, body]):
            target = self._assigned_var(node)
            if target:
                assigned.add(target)
            if isinstance(node, IRVarDecl):
                declared.add(node.name)
                if node.name.startswith(_FINALLY_PREFIX):
                    return []
            elif isinstance(node, IRLabel):
                if not node.name.startswith("__btrc_") or node.name.startswith(_HANDLER_PREFIXES):
                    return []
                labels.append(node.name)
            elif isinstance(node, IRGoto):
                body_gotos[node.name] = body_gotos.get(node.name, 0) + 1
            elif isinstance(node, _NATIVE_NODES) or (
                isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in _RETAIN_HELPERS
            ):
                return []
        if induction in assigned or induction in declared:
            return []
        # A label in the body that code outside it jumps to cannot be copied.
        if any(facts.gotos.get(label, 0) != body_gotos.get(label, 0) for label in labels):
            return []
        for node in IRNode.walk_value([loop.condition, loop.update]):
            if isinstance(node, IRCall):
                return []
        invariant = _Invariance(facts, assigned, declared)
        if not self._invariant_bound(loop.condition.right, invariant, loop):
            return []
        temps = self._single_assignments(body, facts)
        guards = self._guards(function, body)
        accesses: list[_Access] = []
        roots: set[str] = set()
        for node in IRNode.walk_value(body):
            if not (isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in self._accessors):
                continue
            accessor = self._accessors[node.callee]
            if len(node.args) != (3 if accessor.writes else 2):
                continue
            guard = guards.get(id(node))
            if node.unwind and guard is None:
                continue
            path = self._receiver(node.args[0], temps, invariant)
            terms = self._offset(node.args[1], temps, invariant, induction)
            if path is None or terms is None:
                continue
            fields = [step.field for step in path if isinstance(step, IRFieldAccess)]
            fields.extend((accessor.data_field, accessor.length_field))
            roots.add(path[0].name)
            accesses.append(
                _Access(node, accessor, path, fields, terms, guard[0] if guard else None, guard[1] if guard else None)
            )
        if not accesses:
            return []
        region = [loop.condition, loop.update, body]
        checked: set[str] = set()
        for access in accesses:
            for name in access.fields:
                if name not in checked:
                    checked.add(name)
                    if self._arc.nodes_modify_field(region, name):
                        return []
        for node in IRNode.walk_value(region):
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in _RELEASE_HELPERS:
                released = self._unwrap(node.args[0]) if node.args else None
                if isinstance(released, IRVar) and released.name in roots:
                    return []
        return accesses

    @classmethod
    def _induction(cls, loop: IRFor) -> str:
        """``I`` of ``for (; I < BOUND; I++)``, or ""."""

        condition = loop.condition
        if not (isinstance(condition, IRBinOp) and condition.op == "<" and isinstance(condition.left, IRVar)):
            return ""
        name = condition.left.name
        update = cls._unwrap(loop.update)
        if isinstance(update, IRUnaryOp) and update.op == "++" and cls._is_var(update.operand, name):
            return name
        if (
            isinstance(update, IRBinOp)
            and update.op == "+="
            and cls._is_var(update.left, name)
            and isinstance(update.right, IRLiteral)
            and update.right.text == "1"
        ):
            return name
        return ""

    def _invariant_bound(self, bound: IRNode, invariant: _Invariance, loop: IRFor) -> bool:
        if self._int_literal(bound):
            return True
        if isinstance(bound, IRVar):
            return invariant.holds(bound.name) and invariant.facts.is_int(bound.name)
        if isinstance(bound, IRFieldAccess) and bound.arrow and isinstance(bound.obj, IRVar):
            owner = bound.obj.name
            if not invariant.holds(owner):
                return False
            struct = invariant.facts.type_of(owner).removesuffix("*")
            if self._struct_fields.get(struct, {}).get(bound.field) != "int":
                return False
            return not self._arc.nodes_modify_field([loop.condition, loop.update, loop.body], bound.field)
        return False

    @classmethod
    def _single_assignments(cls, body: IRBlock, facts: _FunctionFacts) -> dict[str, IRNode]:
        """Each compiler temporary the body declares and assigns exactly once, to its value."""

        declared = {
            node.name
            for node in IRNode.walk_value(body)
            if isinstance(node, IRVarDecl) and node.name.startswith("__btrc_") and node.array_size is None
        }
        values: dict[str, IRNode] = {}
        for node in IRNode.walk_value(body):
            if isinstance(node, IRVarDecl) and node.init is not None:
                name, value = node.name, node.init
            elif isinstance(node, IRAssign) and isinstance(node.target, IRVar):
                name, value = node.target.name, node.value
            elif isinstance(node, IRBinOp) and node.op == "=" and isinstance(node.left, IRVar):
                name, value = node.left.name, node.right
            else:
                continue
            if name in declared and facts.assignments.get(name, 0) == 1:
                values[name] = value
        return values

    def _guards(self, function: IRFunctionDef, body: IRBlock) -> dict[int, tuple[IRIf, list[IRNode]]]:
        """Each guarded call in ``body`` to its guard and the list holding it.

        Stage 4 places a call's guard right after the statement that holds the
        call; the guard reads the function's error state and jumps to the
        call's unwind label.
        """

        guards: dict[int, tuple[IRIf, list[IRNode]]] = {}
        for stmts in self._arc.statement_lists(body):
            for index, statement in enumerate(stmts):
                label = self._guard_label(function, statement)
                if not label or index == 0:
                    continue
                calls = [
                    node
                    for node in IRNode.walk_value(stmts[index - 1])
                    if isinstance(node, IRCall) and node.unwind == label
                ]
                if len(calls) == 1:
                    guards[id(calls[0])] = (statement, stmts)
        return guards

    @staticmethod
    def _guard_label(function: IRFunctionDef, statement: IRNode) -> str:
        if not (
            isinstance(statement, IRIf)
            and statement.else_block is None
            and statement.then_block is not None
            and len(statement.then_block.stmts) == 1
            and isinstance(statement.then_block.stmts[0], IRGoto)
        ):
            return ""
        condition = statement.condition
        if (
            isinstance(condition, IRFieldAccess)
            and condition.arrow
            and condition.field == "error_pending"
            and isinstance(condition.obj, IRVar)
            and condition.obj.name == function.error_state
        ):
            return statement.then_block.stmts[0].name
        return ""

    def _receiver(self, node: IRNode, temps: dict[str, IRNode], invariant: _Invariance) -> list[IRNode] | None:
        """The receiver as an invariant variable followed by invariant field loads, or None."""

        value = self._resolve(node, temps)
        steps: list[IRNode] = []
        while isinstance(value, IRFieldAccess) and value.arrow:
            steps.append(value)
            value = self._resolve(value.obj, temps)
        if not isinstance(value, IRVar) or not invariant.holds(value.name):
            return None
        path: list[IRNode] = [IRVar(name=value.name)]
        for step in reversed(steps):
            path.append(IRFieldAccess(obj=path[-1], field=step.field, arrow=True))
        return path

    def _offset(
        self, node: IRNode, temps: dict[str, IRNode], invariant: _Invariance, induction: str
    ) -> list[tuple[str, IRNode]] | None:
        """The invariant terms ``C`` of an index ``induction + C``, or None."""

        terms: list[tuple[str, IRNode]] = []
        count = self._affine(self._resolve(node, temps), temps, invariant, induction, "+", terms, 0)
        return terms if count == 1 else None

    def _affine(
        self,
        node: IRNode | None,
        temps: dict[str, IRNode],
        invariant: _Invariance,
        induction: str,
        sign: str,
        terms: list[tuple[str, IRNode]],
        depth: int,
    ) -> int:
        """How many times ``induction`` occurs with sign ``+``; -1 when ``node`` is not affine."""

        if depth > 8:
            return -1
        if isinstance(node, IRVar):
            if node.name == induction:
                return 1 if sign == "+" else -1
            if invariant.holds(node.name) and invariant.facts.is_int(node.name):
                terms.append((sign, IRVar(name=node.name)))
                return 0
            return -1
        if self._int_literal(node):
            terms.append((sign, IRLiteral(text=node.text)))
            return 0
        if isinstance(node, IRBinOp) and node.op in ("+", "-"):
            left = self._affine(self._resolve(node.left, temps), temps, invariant, induction, sign, terms, depth + 1)
            right_sign = sign if node.op == "+" else ("-" if sign == "+" else "+")
            right = self._affine(
                self._resolve(node.right, temps), temps, invariant, induction, right_sign, terms, depth + 1
            )
            if left < 0 or right < 0:
                return -1
            return left + right
        return -1

    @staticmethod
    def _resolve(node: IRNode | None, temps: dict[str, IRNode]) -> IRNode | None:
        """Follow single-assignment temporaries to the value they copy."""

        steps = 0
        while isinstance(node, IRVar) and node.name in temps and steps < 16:
            node = temps[node.name]
            steps += 1
        return node

    @staticmethod
    def _int_literal(node: IRNode | None) -> bool:
        """A decimal ``int`` literal: no suffix, no leading zero (octal), at most INT_MAX."""

        if not isinstance(node, IRLiteral):
            return False
        text = node.text
        if not text or not text.isascii() or not text.isdigit() or (len(text) > 1 and text[0] == "0"):
            return False
        return len(text) < 10 or (len(text) == 10 and text <= "2147483647")

    # -- rewriting -------------------------------------------------------------

    def _apply(
        self,
        function: IRFunctionDef,
        facts: _FunctionFacts,
        stmts: list[IRNode],
        loop: IRFor,
        accesses: list[_Access],
    ) -> None:
        memo: dict[int, object] = {}
        fast = deepcopy(loop, memo)
        self._rename_labels(fast, facts)
        pointers = self._hoisted_pointers(accesses, facts)
        for access in accesses:
            call = memo[id(access.call)]
            pointer = pointers.get(self._path_key(access.path))
            if pointer is None:
                data = IRFieldAccess(obj=call.args[0], field=access.accessor.data_field, arrow=True)
            else:
                data = IRVar(name=pointer.name)
            element = IRIndex(obj=data, index=call.args[1])
            replacement = IRBinOp(left=element, op="=", right=call.args[2]) if access.accessor.writes else element
            self._replace(fast.body, call, replacement)
            if access.guard is not None:
                guard = memo[id(access.guard)]
                holder = memo[id(access.guard_list)]
                holder[:] = [statement for statement in holder if statement is not guard]
        if pointers:
            self._drop_dead_temporaries(fast.body)
        distinct = self._restrict_pairs(fast, accesses, pointers, facts)
        if distinct is not None:
            for pointer in pointers.values():
                pointer.c_type = CType(text=f"{pointer.c_type.text} restrict")
        condition = self._precheck(loop, accesses, distinct or [])
        position = next(index for index, statement in enumerate(stmts) if statement is loop)
        then_block = IRBlock(stmts=[*pointers.values(), fast])
        stmts[position] = IRIf(condition=condition, then_block=then_block, else_block=IRBlock(stmts=[loop]))
        # The copy's pads that only the replaced calls' guards reached go now.
        ErrorGuardPruner.sweep(function, fast.body.stmts)
        self.versioned += 1
        if distinct is not None:
            self.restricted += 1

    def _hoisted_pointers(self, accesses: list[_Access], facts: _FunctionFacts) -> dict[str, IRVarDecl]:
        """One local per receiver holding its data pointer, loaded once before the loop.

        The receiver and its data field are invariant across the loop, so the
        local equals the field at every access. A receiver whose data field
        type is unknown keeps its field load.
        """

        pointers: dict[str, IRVarDecl] = {}
        for access in accesses:
            key = self._path_key(access.path)
            if key in pointers:
                continue
            struct = self._path_struct(access.path, facts)
            data_type = self._struct_fields.get(struct, {}).get(access.accessor.data_field, "")
            if not data_type.endswith("*"):
                continue
            name = f"__btrc_loop_data_{facts.next_number}"
            facts.next_number += 1
            self._module.temporary_names.add(name)
            source = IRFieldAccess(obj=deepcopy(access.path[-1]), field=access.accessor.data_field, arrow=True)
            pointers[key] = IRVarDecl(c_type=CType(text=data_type), name=name, init=source)
        return pointers

    def _path_struct(self, path: list[IRNode], facts: _FunctionFacts) -> str:
        """The struct a receiver path points to, or ""."""

        current = facts.type_of(path[0].name)
        for step in path[1:]:
            current = self._struct_fields.get(current.removesuffix("*"), {}).get(step.field, "")
        return current.removesuffix("*") if current.endswith("*") else ""

    @classmethod
    def _drop_dead_temporaries(cls, body: IRBlock) -> None:
        """Remove the copy's temporaries that only fed a replaced receiver.

        Only a temporary the body declares, so no code after the loop reads it.
        """

        while True:
            uses: dict[str, int] = {}
            declared: set[str] = set()
            for node in IRNode.walk_value(body):
                if isinstance(node, IRVar):
                    uses[node.name] = uses.get(node.name, 0) + 1
                elif isinstance(node, IRVarDecl):
                    declared.add(node.name)
            dead: set[int] = set()
            lists = list(cls._statement_lists(body))
            for stmts in lists:
                for statement in stmts:
                    expression = statement.expr if isinstance(statement, IRExprStmt) else None
                    if (
                        isinstance(expression, IRBinOp)
                        and expression.op == "="
                        and isinstance(expression.left, IRVar)
                        and expression.left.name.startswith("__btrc_")
                        and expression.left.name in declared
                        and uses.get(expression.left.name, 0) == 1
                        and cls._pure_load(expression.right)
                    ) or (
                        isinstance(statement, IRVarDecl)
                        and statement.name.startswith("__btrc_")
                        and statement.init is None
                        and statement.array_size is None
                        and uses.get(statement.name, 0) == 0
                    ):
                        dead.add(id(statement))
            if not dead:
                return
            for stmts in lists:
                stmts[:] = [statement for statement in stmts if id(statement) not in dead]

    @staticmethod
    def _statement_lists(root: IRNode) -> list[list[IRNode]]:
        lists: list[list[IRNode]] = []
        for node in IRNode.walk_value(root):
            if isinstance(node, (IRBlock, IRStmtExpr)):
                lists.append(node.stmts)
        return lists

    @classmethod
    def _pure_load(cls, node: IRNode | None) -> bool:
        node = cls._unwrap(node)
        while isinstance(node, IRFieldAccess) and node.arrow:
            node = cls._unwrap(node.obj)
        return isinstance(node, (IRVar, IRLiteral))

    # -- restrict ----------------------------------------------------------------

    def _restrict_pairs(
        self,
        fast: IRFor,
        accesses: list[_Access],
        pointers: dict[str, IRVarDecl],
        facts: _FunctionFacts,
    ) -> list[IRNode] | None:
        """Tests that the receiver pairs are distinct objects, which makes every
        hoisted pointer ``restrict``, or None when that cannot be proven.

        Within the loop every access to a receiver's elements must go through
        its pointer: the copy holds no call but a pure math function, no
        index or dereference but through those pointers, and no field access
        but on a managed object. Each receiver class must own its data buffer
        alone, so distinct objects have disjoint buffers; the precheck tests
        that each written receiver differs from every other receiver.
        """

        if not self._restrict_allowed or not pointers:
            return None
        keys = {self._path_key(access.path) for access in accesses}
        if keys != set(pointers):
            return None
        names = {pointer.name for pointer in pointers.values()}
        types = {name: set(found) for name, found in facts.types.items()}
        for node in IRNode.walk_value(fast.body):
            if isinstance(node, IRVarDecl):
                types.setdefault(node.name, set()).add(node.c_type.text)
        for node in IRNode.walk_value(fast):
            if isinstance(node, IRCall):
                if not (isinstance(node.callee, str) and PureScalarCalls.contains(node.callee)):
                    return None
            elif isinstance(node, IRIndex):
                if not (isinstance(node.obj, IRVar) and node.obj.name in names):
                    return None
            elif isinstance(node, IRDeref) or (isinstance(node, IRUnaryOp) and node.op == "*"):
                return None
            elif isinstance(node, IRFieldAccess) and node.arrow:
                struct = self._expression_type(node.obj, types).removesuffix("*")
                if "__arc" not in self._struct_fields.get(struct, {}):
                    return None
        receivers: dict[str, _Access] = {}
        written: set[str] = set()
        for access in accesses:
            key = self._path_key(access.path)
            receivers.setdefault(key, access)
            if access.accessor.writes:
                written.add(key)
            struct = self._path_struct(access.path, facts)
            if not self._owns_buffer(struct, access.accessor.data_field):
                return None
        tests: list[IRNode] = []
        ordered = list(receivers)
        for first_index, first in enumerate(ordered):
            for second in ordered[first_index + 1 :]:
                if first in written or second in written:
                    tests.append(self._distinct(receivers[first].path, receivers[second].path, facts))
        return tests

    def _distinct(self, first: list[IRNode], second: list[IRNode], facts: _FunctionFacts) -> IRNode:
        """``first != second``, compared as ``const void*`` when their types differ."""

        left: IRNode = deepcopy(first[-1])
        right: IRNode = deepcopy(second[-1])
        if self._path_struct(first, facts) != self._path_struct(second, facts):
            left = IRCast(target_type=CType(text="const void*"), expr=left)
            right = IRCast(target_type=CType(text="const void*"), expr=right)
        return IRBinOp(left=left, op="!=", right=right)

    def _expression_type(self, node: IRNode | None, types: dict[str, set[str]]) -> str:
        node = self._unwrap(node)
        if isinstance(node, IRVar):
            found = types.get(node.name, set())
            return next(iter(found)) if len(found) == 1 else ""
        if isinstance(node, IRFieldAccess) and node.arrow:
            owner = self._expression_type(node.obj, types).removesuffix("*")
            return self._struct_fields.get(owner, {}).get(node.field, "")
        return ""

    def _owns_buffer(self, struct: str, data_field: str) -> bool:
        """Whether each object of ``struct`` owns its ``data_field`` buffer alone.

        Every function whose first parameter is ``struct*`` is defined here,
        and every store to that field through a ``struct*`` (or through a
        pointer of unknown type) stores null or a fresh allocation, or
        reallocates the same field. Nothing takes the field's address.
        """

        key = f"{struct}.{data_field}"
        if key in self._owned:
            return self._owned[key]
        owned = bool(struct) and self._prove_owned(struct, data_field)
        self._owned[key] = owned
        return owned

    def _prove_owned(self, struct: str, data_field: str) -> bool:
        pointer = f"{struct}*"
        for declaration in self._module.function_decls:
            if declaration.name not in self._defined and any(
                param.c_type.text in (pointer, struct) for param in declaration.params
            ):
                return False
        for function in self._module.function_defs:
            if function.body is None:
                continue
            types: dict[str, set[str]] = {}
            for param in function.params:
                types.setdefault(param.name, set()).add(param.c_type.text)
            counts: dict[str, int] = {}
            copies: dict[str, IRNode] = {}
            for node in IRNode.walk_value(function.body):
                if isinstance(node, IRVarDecl):
                    types.setdefault(node.name, set()).add(node.c_type.text)
                    if node.init is not None:
                        counts[node.name] = counts.get(node.name, 0) + 1
                        copies[node.name] = node.init
                else:
                    target = self._assigned_var(node)
                    if target:
                        counts[target] = counts.get(target, 0) + 1
                        if isinstance(node, IRBinOp) and node.op == "=":
                            copies[target] = node.right
                        elif isinstance(node, IRAssign):
                            copies[target] = node.value
            temps = {
                name: value for name, value in copies.items() if name.startswith("__btrc_") and counts.get(name, 0) == 1
            }
            if not self._no_object_copies(function, struct, types):
                return False
            for node in IRNode.walk_value(function.body):
                if isinstance(node, IRAssign):
                    target, value, op = node.target, node.value, "="
                elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
                    target, value, op = node.left, node.right, node.op
                elif isinstance(node, IRUnaryOp) and node.op in (*_INCDEC_OPS, "&"):
                    target, value, op = node.operand, None, node.op
                elif isinstance(node, IRAddressOf):
                    target, value, op = node.expr, None, "&"
                else:
                    continue
                target = self._unwrap(target)
                if not (isinstance(target, IRFieldAccess) and target.arrow and target.field == data_field):
                    continue
                owner = self._expression_type(target.obj, types)
                if owner and owner != pointer:
                    continue
                if op != "=" or not self._fresh_buffer(value, target, temps):
                    return False
        return True

    def _no_object_copies(self, function: IRFunctionDef, struct: str, types: dict[str, set[str]]) -> bool:
        """Whether ``function`` cannot give a second object the buffer of an existing one.

        That would take copying an object's bytes: reading ``*p`` of the struct,
        storing into a struct value, or handing the object to code this module
        does not define (a runtime helper names ``__btrc_`` and copies no
        object fields; ``free`` ends the object).
        """

        pointer = f"{struct}*"
        for node in IRNode.walk_value(function.body):
            if isinstance(node, IRDeref) or (isinstance(node, IRUnaryOp) and node.op == "*"):
                operand = node.expr if isinstance(node, IRDeref) else node.operand
                if self._expression_type(operand, types) in ("", pointer):
                    return False
            elif isinstance(node, IRVarDecl) and node.c_type.text == struct:
                if node.init is not None and not isinstance(node.init, (IRCompoundLiteral, IRInitializerList)):
                    return False
            elif isinstance(node, IRCall):
                callee = node.callee
                if isinstance(callee, str) and (
                    callee in self._defined or callee.startswith("__btrc_") or callee == "free"
                ):
                    continue
                if any(self._expression_type(argument, types) in (pointer, struct) for argument in node.args):
                    return False
            else:
                target = self._assigned_var(node)
                if target and struct in types.get(target, set()):
                    return False
        return True

    def _fresh_buffer(self, value: IRNode | None, target: IRFieldAccess, temps: dict[str, IRNode]) -> bool:
        """Null, a fresh allocation, or a reallocation of the same object's field."""

        value = self._unwrap(value)
        if isinstance(value, IRLiteral):
            return value.text == "NULL"
        if not (isinstance(value, IRCall) and isinstance(value.callee, str)):
            return False
        if value.callee in _ALLOCATORS:
            return True
        if value.callee not in _REALLOCATORS or not value.args:
            return False
        moved = self._unwrap(value.args[0])
        if not (isinstance(moved, IRFieldAccess) and moved.arrow and moved.field == target.field):
            return False
        owner = self._unwrap(self._resolve(self._unwrap(target.obj), temps))
        source = self._unwrap(self._resolve(self._unwrap(moved.obj), temps))
        return isinstance(owner, IRVar) and isinstance(source, IRVar) and owner.name == source.name

    def _rename_labels(self, loop: IRFor, facts: _FunctionFacts) -> None:
        renamed: dict[str, str] = {}
        for node in IRNode.walk_value(loop.body):
            if isinstance(node, IRLabel) and node.name not in renamed:
                prefix = node.name.rpartition("_")[0]
                fresh = f"{prefix}_{facts.next_number}"
                facts.next_number += 1
                renamed[node.name] = fresh
                self._module.temporary_names.add(fresh)
        if not renamed:
            return
        for node in IRNode.walk_value(loop.body):
            if isinstance(node, (IRLabel, IRGoto)) and node.name in renamed:
                node.name = renamed[node.name]
            elif isinstance(node, IRCall) and node.unwind in renamed:
                node.unwind = renamed[node.unwind]

    @classmethod
    def _replace(cls, root: IRNode, old: IRNode, new: IRNode) -> bool:
        """Put ``new`` in the one place under ``root`` that holds ``old``."""

        for item in dataclasses.fields(root):
            value = getattr(root, item.name)
            if value is old:
                setattr(root, item.name, new)
                return True
            if isinstance(value, IRNode):
                if cls._replace(value, old, new):
                    return True
            elif isinstance(value, list):
                for index, element in enumerate(value):
                    if element is old:
                        value[index] = new
                        return True
                    if isinstance(element, IRNode) and cls._replace(element, old, new):
                        return True
        return False

    def _precheck(self, loop: IRFor, accesses: list[_Access], distinct: list[IRNode]) -> IRNode:
        """Null receivers, then for each access ``I + C >= 0`` and ``BOUND + C <= LEN``,
        then each receiver pair a ``restrict`` copy needs to be distinct."""

        induction = loop.condition.left.name
        bound = loop.condition.right
        seen: set[str] = set()
        nonnull: list[IRNode] = []
        ranges: list[IRNode] = []
        for access in accesses:
            for depth in range(1, len(access.path) + 1):
                key = "nonnull:" + self._path_key(access.path[:depth])
                if key not in seen:
                    seen.add(key)
                    nonnull.append(
                        IRBinOp(left=deepcopy(access.path[depth - 1]), op="!=", right=IRLiteral(text="NULL"))
                    )
            terms_key = "".join(f"{sign}{self._term_key(term)}" for sign, term in access.terms)
            lower_key = "lower:" + terms_key
            if lower_key not in seen:
                seen.add(lower_key)
                if access.terms:
                    lower = self._sum(IRVar(name=induction), access.terms)
                    ranges.append(IRBinOp(left=lower, op=">=", right=IRLiteral(text="0")))
                else:
                    ranges.append(IRBinOp(left=IRVar(name=induction), op=">=", right=IRLiteral(text="0")))
            upper_key = f"upper:{self._path_key(access.path)}.{access.accessor.length_field}:{terms_key}"
            if upper_key not in seen:
                seen.add(upper_key)
                length = IRFieldAccess(obj=deepcopy(access.path[-1]), field=access.accessor.length_field, arrow=True)
                ranges.append(
                    IRBinOp(left=self._sum(deepcopy(bound), access.terms), op="<=", right=self._widen(length))
                )
        ranges.extend(distinct)
        condition: IRNode | None = None
        for test in [*nonnull, *ranges]:
            condition = test if condition is None else IRBinOp(left=condition, op="&&", right=test)
        return condition

    @classmethod
    def _sum(cls, start: IRNode, terms: list[tuple[str, IRNode]]) -> IRNode:
        total = cls._widen(start)
        for sign, term in terms:
            total = IRBinOp(left=total, op=sign, right=cls._widen(deepcopy(term)))
        return total

    @staticmethod
    def _widen(node: IRNode) -> IRNode:
        return IRCast(target_type=CType(text="long long"), expr=node)

    @staticmethod
    def _path_key(path: list[IRNode]) -> str:
        first = path[0]
        return ".".join([first.name, *(step.field for step in path[1:])])

    @staticmethod
    def _term_key(term: IRNode) -> str:
        return term.name if isinstance(term, IRVar) else f"#{term.text}"

    # -- small helpers ----------------------------------------------------------

    @staticmethod
    def _unwrap(node: IRNode | None) -> IRNode | None:
        while isinstance(node, IRCast):
            node = node.expr
        return node

    @classmethod
    def _assigned_var(cls, node: IRNode) -> str:
        if isinstance(node, IRAssign):
            target = cls._unwrap(node.target)
        elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
            target = cls._unwrap(node.left)
        elif isinstance(node, IRUnaryOp) and node.op in _INCDEC_OPS:
            target = cls._unwrap(node.operand)
        else:
            return ""
        return target.name if isinstance(target, IRVar) else ""

    @staticmethod
    def _is_var(node: IRNode | None, name: str) -> bool:
        return isinstance(node, IRVar) and node.name == name


@dataclass
class _Invariance:
    """Whether a name keeps its value across every iteration of one loop."""

    facts: _FunctionFacts
    assigned: set[str]
    declared: set[str]

    def holds(self, name: str) -> bool:
        """A parameter or local of the function (a call may change a global) that
        the loop neither assigns, declares again, nor lets anything address."""

        return (
            name in self.facts.types
            and name not in self.assigned
            and name not in self.declared
            and name not in self.facts.escaped
        )
