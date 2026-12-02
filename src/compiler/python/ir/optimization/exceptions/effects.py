"""Error effects: the clauses of one program and their least solution.

Stage 5, step 3 (docs/design/error-return-exceptions.md, sections 4.3 and
4.4). Stage 4 placed a guard after every call it could not prove clean. This
owner reads those guards back as error edges, turns each function into Horn
clauses over boolean atoms, and solves them:

- ``T:f``    an error can leave function ``f``;
- ``L:f#k``  the ``k``-th handler of ``f`` is reached;
- ``I:d``    some implementation of the interface method whose dispatcher is
             ``d`` may throw;
- ``R``      some foreign-entry thunk's target may throw;
- ``E``      the program contains a raise source.

It changes nothing. ``ErrorGuardPruner`` deletes what the solution proves dead.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from ....abi.hosted import HostedAbiRepository
from ....runtime.catalog import RuntimeHelperCatalog
from ...nodes import (
    IRAssign,
    IRBlock,
    IRCall,
    IRCxxExceptionBoundary,
    IRDoWhile,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDef,
    IRFunctionRef,
    IRGoto,
    IRIf,
    IRLabel,
    IRLiteral,
    IRModule,
    IRNode,
    IRObjectiveCAutoreleasePool,
    IRObjectiveCExceptionBoundary,
    IRReturn,
    IRStatementSequence,
    IRStmt,
    IRSwitch,
    IRUnaryOp,
    IRVar,
    IRWhile,
)


class ErrorEffectError(ValueError):
    """A module broke the error-return protocol: an internal compiler error."""


@dataclass(frozen=True)
class ErrorClause:
    """``head`` holds when ``first`` and ``second`` hold; ``1`` always holds."""

    head: str
    first: str
    second: str = "1"

    @staticmethod
    def valid_atom(atom: str) -> bool:
        if atom in {"1", "E", "R"}:
            return True
        if any(char in atom for char in "\t\n\0") or len(atom) <= 2:
            return False
        if atom.startswith(("I:", "T:")):
            return True
        symbol, separator, ordinal = atom[2:].rpartition("#")
        return bool(
            atom.startswith("L:")
            and symbol
            and separator
            and ordinal.isascii()
            and ordinal.isdecimal()
            and not ordinal.startswith("0")
            and len(ordinal) <= 10
            and int(ordinal) <= 2147483647
        )

    def row(self) -> str:
        return "\t".join((self.head, self.first, self.second))

    @classmethod
    def from_row(cls, row: str) -> ErrorClause:
        atoms = row.split("\t")
        if len(atoms) != 3 or not all(map(cls.valid_atom, atoms)) or atoms[0] in {"1", "E"} or "E" in atoms[1:]:
            raise ValueError("invalid module effect clause")
        return cls(*atoms)


@dataclass
class ErrorEdge:
    """One way an error leaves a statement.

    A guard is the ``if (pending) goto label`` after a call's statement, with
    the foreign-wait bracket around a call whose callee may be foreign. A
    raise jump is the ``goto label`` after a raise. ``condition`` is the atom
    under which the callee can leave the flag set, ``region`` the atom under
    which the edge's own code runs, and ``target`` the atom the edge feeds:
    ``T:f`` at the frame exit, a handler's atom, or "" when the error is
    contained where the edge leads.
    """

    label: str
    condition: str
    region: str
    guard: IRIf | None = None
    call: IRCall | None = None
    enter: IRStmt | None = None
    leave: IRStmt | None = None
    target: str = ""
    # A raise whose jump deletion already removed, because its target was the
    # next statement: where the error goes on from, in place of a label.
    after: tuple[list[IRStmt], int] | None = None


@dataclass
class ErrorFunctionFlow:
    """The error edges and handlers of one function, read from its body."""

    function: IRFunctionDef
    edges: list[ErrorEdge] = field(default_factory=list)
    # Handler label to its atom, in body order.
    handlers: dict[str, str] = field(default_factory=dict)
    # The rethrow after a `finally`, with the atom of the handler that arms it.
    rethrows: list[tuple[IRIf, str]] = field(default_factory=list)
    # A program entry's checks before its normal returns.
    epilogues: list[IRIf] = field(default_factory=list)
    # The function holds a raise jump or calls a helper that raises.
    raises: bool = False
    # A foreign-entry thunk's target, the callee of its guarded call.
    thunk_target: str = ""

    @property
    def has_error_structure(self) -> bool:
        """Whether Stage 4 gave this function anything Stage 5 may delete."""

        function = self.function
        return bool(self.edges or self.rethrows or self.epilogues or function.error_exit or function.error_state)


class ErrorEffectSolution:
    """The least solution of a program's clauses."""

    def __init__(self, atoms: frozenset[str], *, unit: str = "", statics: frozenset[str] = frozenset()) -> None:
        self._atoms = atoms
        self._unit = unit
        self._statics = statics
        self.reads: dict[str, bool] = {}
        self.owned_entries: frozenset[str] = frozenset()

    def symbol(self, atom: str) -> str:
        if not self._unit or not atom.startswith(("L:", "T:")):
            return atom
        name = atom[2:].partition("#")[0] if atom.startswith("L:") else atom[2:]
        return atom[:2] + self._unit + "/" + atom[2:] if name in self._statics else atom

    def project(self, mentions: Iterable[str]) -> frozenset[str]:
        return self._atoms.intersection(mentions)

    def holds(self, atom: str) -> bool:
        if atom in {"0", "1"}:
            return atom == "1"
        name = self.symbol(atom)
        result = name in self._atoms
        if self._unit:
            self.reads[name] = result
        return result

    def may_throw(self, function: str) -> bool:
        return self.holds(f"T:{function}")

    def declaration_effect(self, function: str) -> bool:
        """IR metadata does not affect the emitted unit or its reuse."""
        return self.symbol("T:" + function) in self._atoms

    def lines(self) -> tuple[str, ...]:
        """What ``--emit-error-effects`` prints: the may-throw symbols, the true
        ``I`` atoms, ``R`` and ``E``, sorted bytewise. Handler atoms are local
        to one function and are left out."""

        return tuple(sorted((atom for atom in self._atoms if not atom.startswith("L:")), key=str.encode))


class ErrorEffectAnalysis:
    """Build the clauses of one module and its native units, and solve them."""

    # The generated names Stage 4 and Stage 5 share (section 2.4).
    PAD_PREFIX = "__btrc_unwind_"
    HANDLER_PREFIXES = ("__btrc_catch_", "__btrc_finally_entry_")
    FINALLY_PENDING_PREFIX = "__btrc_finally_pending_"
    FINALLY_ERROR_PREFIX = "__btrc_finally_error_"
    RAISE = "__btrc_error_raise"
    UNHANDLED = "__btrc_error_unhandled"
    TRY_RETAINS = frozenset(
        {
            "__btrc_arc_try_retain",
            "__btrc_arc_try_retain_edge",
            "__btrc_arc_try_adopt_edge",
            "__btrc_arc_try_replace_edge",
        }
    )
    PLAIN_RETAINS = frozenset(
        {
            "__btrc_arc_retain",
            "__btrc_arc_retain_edge",
            "__btrc_arc_adopt_edge",
            "__btrc_arc_replace_edge",
            "__btrc_arc_unlink_edge",
        }
    )
    # The atom an edge feeds when it reaches the frame exit of the function it
    # sits in; a clause names the function.
    EXIT = "T"

    def __init__(
        self,
        module: IRModule,
        runtime_catalog: RuntimeHelperCatalog,
        hosted_abi: HostedAbiRepository,
    ) -> None:
        self._module = module
        self._runtime_catalog = runtime_catalog
        self._hosted_abi = hosted_abi
        # C++ and Objective-C adapter translation units execute foreign code.
        # Their strict-C callers need the same bracket as an imported function.
        self._defined = module.error_definitions | {
            function.name for function in module.function_defs if function.body is not None
        }

    def functions(self) -> tuple[IRFunctionDef, ...]:
        """Every definition of the module and of its native adapter units."""

        definitions = list(self._module.function_defs)
        for name in sorted(self._module.native_units):
            definitions.extend(self._module.native_units[name].function_defs)
        return tuple(definitions)

    def flows(self) -> tuple[ErrorFunctionFlow, ...]:
        return tuple(self.flow(function) for function in self.functions())

    def _has_direct_foreign_call(self, flows: tuple[ErrorFunctionFlow, ...]) -> bool:
        """Whether any surviving function can enter opaque foreign C/C++/ObjC code.

        C headers and native adapters can call non-static BTRC functions directly
        by C symbol without going through a ``foreign_entry`` thunk. When such a
        foreign call exists, any non-static BTRC definition with a body can feed
        ``R``.
        """
        has_r_edge = False
        for flow in flows:
            for edge in flow.edges:
                if edge.condition != "R":
                    continue
                has_r_edge = True
                if edge.call is not None and isinstance(edge.call.callee, str):
                    callee = edge.call.callee
                    if callee and self._hosted_abi.function(callee) is None:
                        return True
        if not has_r_edge:
            return False
        for flow in flows:
            body = flow.function.body
            if body is None:
                continue
            for node in IRNode.walk_value(body):
                if (
                    isinstance(node, IRFunctionRef)
                    and node.name not in self._defined
                    and not self._runtime_catalog.contains(node.name)
                    and self._hosted_abi.function(node.name) is None
                ):
                    return True
        return False

    def clauses(self, flows: tuple[ErrorFunctionFlow, ...] | None = None) -> tuple[ErrorClause, ...]:
        """The program's clauses, in function order and then edge order."""

        resolved_flows = self.flows() if flows is None else flows
        thunk_targets = {flow.thunk_target for flow in resolved_flows if flow.thunk_target}
        has_foreign_call = self._has_direct_foreign_call(resolved_flows)
        clauses: list[ErrorClause] = []
        for flow in resolved_flows:
            function = flow.function
            for edge in flow.edges:
                if edge.target == self.EXIT:
                    # A program entry reports an error at its frame exit: none leaves it.
                    if function.role != "program_entry":
                        clauses.append(ErrorClause(f"T:{function.name}", edge.condition, edge.region))
                elif edge.target:
                    clauses.append(ErrorClause(edge.target, edge.condition, edge.region))
            if flow.thunk_target:
                clauses.append(ErrorClause("R", f"T:{flow.thunk_target}"))
            if (
                has_foreign_call
                and not function.is_static
                and function.body is not None
                and function.role == ""
                and function.name not in thunk_targets
            ):
                clauses.append(ErrorClause("R", f"T:{function.name}"))
            if function.implements:
                clauses.append(ErrorClause(f"I:{function.implements}", f"T:{function.name}"))
            if flow.raises:
                clauses.append(ErrorClause("E", "1"))
        return tuple(clauses)

    def unit_inputs(self, group: str) -> tuple[tuple[ErrorClause, ...], bool, frozenset[str]]:
        """The unsolved rules and potential Stage 5 reads for one worker."""
        flows = self.flows()
        scope = self.unit_solution(group, frozenset())
        rules = set()
        raises = False
        for clause in self.clauses(flows):
            if clause.head == "E":
                raises = True
            elif "0" not in (clause.first, clause.second):
                rules.add(ErrorClause(*(scope.symbol(atom) for atom in (clause.head, clause.first, clause.second))))
        mentions = {"E"}
        for flow in flows:
            for edge in flow.edges:
                mentions.update(scope.symbol(atom) for atom in (edge.condition, edge.region))
            mentions.update(scope.symbol(armed) for _, armed in flow.rethrows)
            if flow.thunk_target:
                mentions.add(scope.symbol("T:" + flow.thunk_target))
                mentions.add(scope.symbol(self.entry_handler(flow.function.name)))
        for unit in (self._module, *self._module.native_units.values()):
            mentions.update(scope.symbol("T:" + f.name) for f in (*unit.function_defs, *unit.function_decls))
        mentions.update(self.entry_handler(thunk) for thunk in self._module.error_entries)
        return tuple(sorted(rules, key=ErrorClause.row)), raises, frozenset(mentions - {"1", "0"})

    def unit_solution(self, group: str, true: frozenset[str]) -> ErrorEffectSolution:
        statics = frozenset(f.name for f in self.functions() if f.is_static)
        return ErrorEffectSolution(true, unit=group, statics=statics)

    @staticmethod
    def entry_handler(thunk: str) -> str:
        """The incoming-error check in a foreign entry (section 3.2 A)."""
        return "L:" + thunk + "#1"

    @classmethod
    def solve_units(cls, clauses: list[ErrorClause]) -> ErrorEffectSolution:
        """A clean target may still reach a catch through direct calls. Its entry
        handles an incoming error before that catch can consume it. Reconstruct
        this transitive predicate from the typed edges, including cached units."""
        # T and L heads belong to the function that contains the call or
        # handler. The left body atom of a direct call names its callee.
        callers: dict[str, set[str]] = {}
        handlers: dict[str, str] = {}
        entries: set[str] = set()
        for clause in clauses:
            if clause.head == "R" and clause.first.startswith("T:"):
                entries.add(clause.first[2:])
            if clause.head.startswith("I:") and clause.first.startswith("T:"):
                callers.setdefault(clause.first[2:], set()).add(clause.head)
            if not clause.head.startswith(("T:", "L:")):
                continue
            owner = clause.head[2:]
            if clause.head.startswith("L:"):
                owner = owner.rpartition("#")[0]
                handlers[clause.head] = owner
            if clause.first.startswith(("I:", "T:")):
                callee = clause.first if clause.first.startswith("I:") else clause.first[2:]
                callers.setdefault(callee, set()).add(owner)
        base = cls.solve_clauses(tuple(clauses))
        observing = {owner for atom, owner in handlers.items() if base.holds(atom)}
        pending = list(observing)
        while pending:
            for caller in callers.get(pending.pop(), ()):
                if caller not in observing:
                    observing.add(caller)
                    pending.append(caller)
        true = set(base._atoms)
        for target in entries & observing:
            unit, separator, name = target.rpartition("/")
            true.add(cls.entry_handler(unit + separator + "__btrc_entry_" + name))
        return ErrorEffectSolution(frozenset(true))

    def solve_archive(self, flows: tuple[ErrorFunctionFlow, ...]) -> ErrorEffectSolution:
        rules = tuple(rule for rule in self.clauses(flows) if "0" not in (rule.first, rule.second))
        self._module.archive_error_clauses = tuple(sorted({rule.row() for rule in rules}))
        # A consumer can supply an implementation of every public interface
        # and a callback for any foreign call into the archive.
        external = [ErrorClause("R", "1"), ErrorClause("E", "1")]
        external.extend(ErrorClause("I:" + f.name, "1") for f in self.functions() if f.role == "interface_dispatch")
        return self.solve_clauses((*rules, *external))

    def solve(self, flows: tuple[ErrorFunctionFlow, ...] | None = None) -> ErrorEffectSolution:
        return self.solve_clauses(self.clauses(flows))

    @staticmethod
    def solve_clauses(clauses: tuple[ErrorClause, ...]) -> ErrorEffectSolution:
        """Unit propagation to the least fixed point, which no clause order changes."""

        waiting: dict[str, list[int]] = {}
        missing: list[int] = []
        ready: list[str] = []
        true: set[str] = set()
        for index, clause in enumerate(clauses):
            body = {atom for atom in (clause.first, clause.second) if atom != "1"}
            missing.append(len(body))
            for atom in body:
                waiting.setdefault(atom, []).append(index)
            if not body:
                ready.append(clause.head)
        while ready:
            atom = ready.pop()
            if atom in true:
                continue
            true.add(atom)
            for index in waiting.get(atom, ()):
                missing[index] -= 1
                if missing[index] == 0:
                    ready.append(clauses[index].head)
        return ErrorEffectSolution(frozenset(true))

    # -- one function ------------------------------------------------------

    def flow(self, function: IRFunctionDef) -> ErrorFunctionFlow:
        """Read ``function``'s error edges, handlers and raise sources from its body."""

        flow = ErrorFunctionFlow(function)
        if function.body is None:
            return flow
        labels: dict[str, tuple[list[IRStmt], int]] = {}
        landings: list[str] = []
        self._collect_labels(function, function.body.stmts, False, labels, landings)
        for number, name in enumerate(landings, start=1):
            flow.handlers[name] = f"L:{function.name}#{number}"
        unwinds: dict[int, IRCall] = {}
        for node in function.walk():
            if not isinstance(node, IRCall):
                continue
            if node.unwind:
                unwinds[id(node)] = node
            if isinstance(node.callee, str) and self._runtime_catalog.raises(node.callee):
                flow.raises = True
        pending: dict[str, str] = {}
        self._walk(flow, function.body.stmts, "1", pending, unwinds)
        if unwinds:
            call = next(iter(unwinds.values()))
            raise self._unpaired(call.unwind, function)
        for edge in flow.edges:
            if edge.after is not None:
                edge.target = self._landing(flow, labels, edge.after[0], edge.after[1], self.RAISE)
            else:
                edge.target = self._target(flow, labels, edge.label)
        return flow

    @classmethod
    def nested_lists(cls, statement: object) -> tuple[tuple[list[IRStmt], bool], ...]:
        """The statement lists directly inside ``statement``, each with whether it
        is the body of a barrier no jump may leave."""

        if isinstance(statement, IRBlock):
            return ((statement.stmts, False),)
        if isinstance(statement, IRIf):
            blocks = [statement.then_block, statement.else_block]
            return tuple((block.stmts, False) for block in blocks if block is not None)
        if isinstance(statement, (IRWhile, IRDoWhile, IRFor)):
            return ((statement.body.stmts, False),) if statement.body is not None else ()
        if isinstance(statement, IRSwitch):
            return tuple((case.body, False) for case in statement.cases)
        if isinstance(statement, IRObjectiveCAutoreleasePool):
            return ((statement.body.stmts, True),)
        if isinstance(statement, (IRObjectiveCExceptionBoundary, IRCxxExceptionBoundary)):
            blocks = [statement.body, statement.failure, getattr(statement, "allocation_failure", None)]
            return tuple((block.stmts, True) for block in blocks if block is not None)
        return ()

    def _collect_labels(
        self,
        function: IRFunctionDef,
        statements: list[IRStmt],
        barrier: bool,
        labels: dict[str, tuple[list[IRStmt], int]],
        landings: list[str],
    ) -> None:
        """Index every label, and list in body order the ones an error lands on:
        a handler entry, or the pad end that closes a barrier body."""

        for index, statement in enumerate(statements):
            if isinstance(statement, IRLabel):
                labels[statement.name] = (statements, index)
                closes_barrier = barrier and index == len(statements) - 1 and statement.name != function.error_exit
                if statement.name.startswith(self.HANDLER_PREFIXES) or closes_barrier:
                    landings.append(statement.name)
                continue
            for nested, nested_barrier in self.nested_lists(statement):
                self._collect_labels(function, nested, nested_barrier, labels, landings)

    def pending_read(self, function: IRFunctionDef, expression: object) -> bool:
        """``state->error_pending`` through the function's own error-state local."""

        return (
            bool(function.error_state)
            and isinstance(expression, IRFieldAccess)
            and expression.field == "error_pending"
            and expression.arrow
            and isinstance(expression.obj, IRVar)
            and expression.obj.name == function.error_state
        )

    def guard_label(self, function: IRFunctionDef, statement: object) -> str:
        """The label a guard jumps to, or "" when ``statement`` is not a guard."""

        if (
            isinstance(statement, IRIf)
            and statement.else_block is None
            and statement.then_block is not None
            and len(statement.then_block.stmts) == 1
            and isinstance(statement.then_block.stmts[0], IRGoto)
            and self.pending_read(function, statement.condition)
        ):
            return statement.then_block.stmts[0].name
        return ""

    def epilogue_check(self, function: IRFunctionDef, statement: object) -> bool:
        """A program entry's ``if (pending) __btrc_error_unhandled();`` before a normal return."""

        return (
            isinstance(statement, IRIf)
            and statement.else_block is None
            and statement.then_block is not None
            and len(statement.then_block.stmts) == 1
            and self._calls(statement.then_block.stmts[0], self.UNHANDLED)
            and self.pending_read(function, statement.condition)
        )

    def _wait_step(self, function: IRFunctionDef, statement: object, operator: str) -> bool:
        """One half of the foreign-wait bracket: ``++state->foreign_wait`` or its ``--``."""

        expression = statement.expr if isinstance(statement, IRExprStmt) else None
        operand = expression.operand if isinstance(expression, IRUnaryOp) and expression.op == operator else None
        return (
            isinstance(operand, IRFieldAccess)
            and operand.field == "foreign_wait"
            and operand.arrow
            and isinstance(operand.obj, IRVar)
            and operand.obj.name == function.error_state
        )

    @staticmethod
    def _calls(statement: object, callee: str) -> bool:
        return (
            isinstance(statement, IRExprStmt) and isinstance(statement.expr, IRCall) and statement.expr.callee == callee
        )

    @staticmethod
    def _unpaired(label: str, function: IRFunctionDef) -> ErrorEffectError:
        return ErrorEffectError(f"internal compiler error: unpaired error guard '{label}' in '{function.name}'")

    def _walk(
        self,
        flow: ErrorFunctionFlow,
        statements: list[IRStmt],
        region: str,
        pending: dict[str, str],
        unwinds: dict[int, IRCall],
    ) -> None:
        function = flow.function
        current = region
        for index, statement in enumerate(statements):
            if isinstance(statement, IRLabel):
                # A handler's own code runs only when the handler is reached,
                # up to the next label of its list. Code that can fall into the
                # label runs either way, so it keeps the enclosing region.
                entered = index > 0 and not IRStatementSequence._statement_may_fall_through(statements[index - 1])
                current = flow.handlers.get(statement.name, region) if entered else region
                continue
            label = self.guard_label(function, statement)
            if label:
                flow.edges.append(self._guard_edge(flow, statements, index, label, current, unwinds))
                continue
            if self._calls(statement, self.RAISE):
                jump = statements[index + 1] if index + 1 < len(statements) else None
                if isinstance(jump, IRGoto):
                    flow.edges.append(ErrorEdge(label=jump.name, condition="1", region=current))
                else:
                    # Deletion removed a jump to the next statement: the error goes on from there.
                    flow.edges.append(ErrorEdge(label="", condition="1", region=current, after=(statements, index + 1)))
                flow.raises = True
                continue
            if self.epilogue_check(function, statement):
                flow.epilogues.append(statement)
                continue
            if (
                isinstance(statement, IRAssign)
                and isinstance(statement.target, IRVar)
                and statement.target.name.startswith(self.FINALLY_PENDING_PREFIX)
                and isinstance(statement.value, IRLiteral)
                and statement.value.text == "true"
                and current != "1"
            ):
                # The error entry of a `finally` arms the rethrow that follows its body.
                pending[statement.target.name] = current
                continue
            if (
                isinstance(statement, IRIf)
                and isinstance(statement.condition, IRVar)
                and statement.condition.name in pending
            ):
                armed = pending[statement.condition.name]
                flow.rethrows.append((statement, armed))
                self._walk(flow, statement.then_block.stmts, armed, pending, unwinds)
                if statement.else_block is not None:
                    self._walk(flow, statement.else_block.stmts, current, pending, unwinds)
                continue
            for nested, _barrier in self.nested_lists(statement):
                self._walk(flow, nested, current, pending, unwinds)

    def _guard_edge(
        self,
        flow: ErrorFunctionFlow,
        statements: list[IRStmt],
        index: int,
        label: str,
        region: str,
        unwinds: dict[int, IRCall],
    ) -> ErrorEdge:
        """Pair the guard at ``index`` with the call, or the barrier, before it."""

        function = flow.function
        guard = statements[index]
        position = index - 1
        enter = leave = None
        if position >= 0 and self._wait_step(function, statements[position], "--"):
            leave = statements[position]
            position -= 1
            if position < 1 or not self._wait_step(function, statements[position - 1], "++"):
                raise self._unpaired(label, function)
            enter = statements[position - 1]
        if position < 0:
            raise self._unpaired(label, function)
        owner = statements[position]
        if isinstance(owner, (IRObjectiveCAutoreleasePool, IRObjectiveCExceptionBoundary, IRCxxExceptionBoundary)):
            # An error cannot jump out of a barrier body: its pad ends inside,
            # and this guard carries the error on when that end was reached.
            atoms = [
                flow.handlers[nested[-1].name]
                for nested, _barrier in self.nested_lists(owner)
                if nested and isinstance(nested[-1], IRLabel) and nested[-1].name in flow.handlers
            ]
            if len(atoms) != 1 or enter is not None:
                raise self._unpaired(label, function)
            return ErrorEdge(label=label, condition=atoms[0], region=region, guard=guard)
        calls = [
            node
            for node in IRNode.walk_value(owner)
            if isinstance(node, IRCall) and node.unwind == label and id(node) in unwinds
        ]
        if len(calls) != 1:
            raise self._unpaired(label, function)
        call = calls[0]
        del unwinds[id(call)]
        if function.role == "foreign_entry" and isinstance(call.callee, str):
            flow.thunk_target = call.callee
        return ErrorEdge(
            label=label,
            condition=self.condition(function, call, label),
            region=region,
            guard=guard,
            call=call,
            enter=enter,
            leave=leave,
        )

    def condition(self, function: IRFunctionDef, call: IRCall, label: str) -> str:
        """The atom under which ``call`` can return with the flag set (section 4.3)."""

        callee = call.callee
        if not isinstance(callee, str):
            if function.role == "interface_dispatch":
                return f"I:{function.name}"
            if function.role == "visit":
                raise ErrorEffectError(f"internal compiler error: visit function '{function.name}' has an error edge")
            return "0" if call.realtime_provenance == "typed-realtime-function" else "R"
        if self._runtime_catalog.contains(callee) or (
            call.helper_ref and self._runtime_catalog.contains(call.helper_ref)
        ):
            if self._runtime_catalog.raises(callee) or self._runtime_catalog.raises(call.helper_ref):
                return "1"
            # A helper that cannot raise has no guard: a plain retain is fatal where it fails.
            raise self._unpaired(label, function)
        if self._hosted_abi.function(callee) is not None:
            return "R" if self._hosted_abi.callback_capable(callee) else "0"
        if callee in self._module.realtime_safe_externals:
            return "0"
        if callee in self._defined:
            return f"T:{callee}"
        return "R"

    def _target(
        self,
        flow: ErrorFunctionFlow,
        labels: dict[str, tuple[list[IRStmt], int]],
        label: str,
    ) -> str:
        """Where an error that jumps to ``label`` lands."""

        function = flow.function
        if label == function.error_exit:
            return self.EXIT
        if label in flow.handlers:
            return flow.handlers[label]
        if label not in labels:
            raise self._unpaired(label, function)
        statements, index = labels[label]
        return self._landing(flow, labels, statements, index + 1, label)

    def _landing(
        self,
        flow: ErrorFunctionFlow,
        labels: dict[str, tuple[list[IRStmt], int]],
        statements: list[IRStmt],
        start: int,
        origin: str,
    ) -> str:
        """Follow a pad from ``statements[start]`` to where the error lands: the
        frame exit, a handler, or nowhere when the pad contains it."""

        function = flow.function
        seen: set[str] = set()
        while True:
            successor = ""
            for index in range(start, len(statements)):
                statement = statements[index]
                if isinstance(statement, (IRLabel, IRGoto)):
                    successor = statement.name
                    break
                if isinstance(statement, IRReturn):
                    # A pad that returns hands the error to the caller.
                    return self.EXIT
                if not IRStatementSequence._statement_may_fall_through(statement):
                    return ""
            if not successor:
                return ""
            if successor == function.error_exit:
                return self.EXIT
            if successor in flow.handlers:
                return flow.handlers[successor]
            if successor in seen or successor not in labels:
                raise self._unpaired(origin, function)
            seen.add(successor)
            statements, index = labels[successor]
            start = index + 1
