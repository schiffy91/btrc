"""Delete what the error effects prove dead, and verify what is left.

Stage 5, step 3 (docs/design/error-return-exceptions.md, section 4.5). Stage 4
placed every guard, pad, handler and frame exit. Given the solved effects this
owner only deletes: it rewrites no expression and creates no name. A function
that cannot observe an error ends with no guard and no label Stage 4
introduced.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...nodes import (
    IRCall,
    IRCxxNew,
    IRFunctionDef,
    IRFunctionRef,
    IRGoto,
    IRLabel,
    IRModule,
    IRNode,
    IRObjectiveCMessage,
    IRStatementSequence,
    IRStmt,
    IRVar,
    IRVarDecl,
)
from .effects import ErrorEffectAnalysis, ErrorEffectError, ErrorEffectSolution, ErrorFunctionFlow

if TYPE_CHECKING:
    from ..arc_elision import FunctionMap


class ErrorGuardPruner:
    """Apply the deletion rules to one module and its native units."""

    def __init__(
        self,
        module: IRModule,
        analysis: ErrorEffectAnalysis,
        solution: ErrorEffectSolution,
        *,
        function_map: FunctionMap | None = None,
    ) -> None:
        self._module = module
        self._analysis = analysis
        self._solution = solution
        # Where verification checks the functions; the default checks them here.
        self._function_map: FunctionMap = function_map or (
            lambda functions, check: [check(function) for function in functions]
        )
        self._observer_names: set[str] | None = None

    def prune(self, flows: tuple[ErrorFunctionFlow, ...]) -> None:
        """Delete dead error structure from every function, then the forwarder
        thunks, record each function's solved effect, and verify the result."""

        for flow in flows:
            if flow.has_error_structure:
                self._prune_function(flow)
        self._delete_forwarder_thunks(flows)
        self.record_effects()
        self.verify()

    def record_effects(self) -> None:
        """Set ``may_throw`` on every definition and prototype."""

        for module in (self._module, *self._module.native_units.values()):
            for function in module.function_defs:
                function.may_throw = self._solution.declaration_effect(function.name)
            for declaration in module.function_decls:
                declaration.may_throw = self._solution.declaration_effect(declaration.name)

    # -- deletion ----------------------------------------------------------

    def _prune_function(self, flow: ErrorFunctionFlow) -> None:
        function = flow.function
        holds = self._solution.holds
        dead: set[int] = set()
        for edge in flow.edges:
            if edge.guard is None or (holds(edge.condition) and holds(edge.region)):
                continue
            # Rule 1: a guard whose callee cannot raise, or whose code no error
            # reaches, goes with its bracket, and the call is a plain call.
            dead.update(id(statement) for statement in (edge.guard, edge.enter, edge.leave) if statement is not None)
            if edge.call is not None:
                edge.call.unwind = ""
        # The rethrow after a `finally` no error enters is dead with its handler.
        dead.update(id(statement) for statement, armed in flow.rethrows if not holds(armed))
        if flow.epilogues and not holds("E"):
            # Rule 7: nothing in the program can set the flag.
            dead.update(id(statement) for statement in flow.epilogues)
        goto_counts = self._goto_counts(function)
        referenced = set(goto_counts)
        if dead:
            self._delete(function.body.stmts, dead)
            goto_counts = self._goto_counts(function)
        while self._sweep(function.body.stmts, goto_counts, referenced):
            pass
        labels = self._delete_unread_error_locals(function)
        if function.error_exit and function.error_exit not in labels:
            function.error_exit = ""

    def _delete(self, statements: list[IRStmt], dead: set[int]) -> None:
        statements[:] = [statement for statement in statements if id(statement) not in dead]
        for statement in statements:
            for nested, _barrier in self._analysis.nested_lists(statement):
                self._delete(nested, dead)

    @staticmethod
    def _goto_counts(function: IRFunctionDef) -> dict[str, int]:
        counts: dict[str, int] = {}
        for node in function.walk():
            if isinstance(node, IRGoto):
                counts[node.name] = counts.get(node.name, 0) + 1
        return counts

    @staticmethod
    def _drop_gotos(statement: IRStmt, goto_counts: dict[str, int]) -> None:
        if isinstance(statement, IRGoto):
            remaining = goto_counts.get(statement.name, 0) - 1
            if remaining <= 0:
                goto_counts.pop(statement.name, None)
            else:
                goto_counts[statement.name] = remaining
            return
        if isinstance(statement, IRLabel):
            return
        for node in IRNode.walk_value(statement):
            if isinstance(node, IRGoto):
                remaining = goto_counts.get(node.name, 0) - 1
                if remaining <= 0:
                    goto_counts.pop(node.name, None)
                else:
                    goto_counts[node.name] = remaining

    @staticmethod
    def _goto_names(function: IRFunctionDef) -> set[str]:
        return {node.name for node in function.walk() if isinstance(node, IRGoto)}

    @staticmethod
    def _label_names(function: IRFunctionDef) -> set[str]:
        return {node.name for node in function.walk() if isinstance(node, IRLabel)}

    @classmethod
    def sweep(cls, function: IRFunctionDef, statements: list[IRStmt]) -> None:
        """Apply rules 2 to 4 to ``statements`` of ``function`` until nothing changes.

        For a statement list another Stage 5 owner rewrote after the effects
        were applied; the rest of the function is left as it is.
        """

        goto_counts = cls._goto_counts(function)
        referenced = set(goto_counts)
        while cls._sweep(statements, goto_counts, referenced):
            pass

    @classmethod
    def _sweep(cls, statements: list[IRStmt], goto_counts: dict[str, int], once_referenced: set[str]) -> bool:
        """One pass of rules 2 to 4 over a statement list and the lists inside it.

        Rule 2: after a statement that cannot fall through, statements up to
        the next label with an incoming edge are deleted. Rule 3: a goto whose
        label is the next statement is deleted. Rule 4: a generated label, or
        one whose gotos this pass deleted, with no incoming goto is deleted.
        ``goto_counts`` tracks live incoming gotos per label and is updated in
        place so forward unwind chains collapse in one pass; ``once_referenced``
        is the labels a goto named before any deletion.
        """

        changed = False
        kept: list[IRStmt] = []
        reachable = True
        for index, statement in enumerate(statements):
            if isinstance(statement, IRLabel):
                if goto_counts.get(statement.name, 0) > 0:
                    if kept and isinstance(kept[-1], IRGoto) and kept[-1].name == statement.name:
                        cls._drop_gotos(kept.pop(), goto_counts)
                        changed = True
                        reachable = True
                        if goto_counts.get(statement.name, 0) > 0 or not (
                            statement.name.startswith("__btrc_") or statement.name in once_referenced
                        ):
                            kept.append(statement)
                    else:
                        kept.append(statement)
                        reachable = True
                elif statement.name.startswith("__btrc_") or statement.name in once_referenced:
                    changed = True
                else:
                    kept.append(statement)
                    reachable = True
                continue
            if not reachable:
                # A local a later label's code still names keeps its declaration.
                if isinstance(statement, IRVarDecl) and cls._names_variable(statements[index + 1 :], statement.name):
                    kept.append(statement)
                else:
                    cls._drop_gotos(statement, goto_counts)
                    changed = True
                continue
            kept.append(statement)
            for nested, _barrier in ErrorEffectAnalysis.nested_lists(statement):
                changed = cls._sweep(nested, goto_counts, once_referenced) or changed
            if not IRStatementSequence._statement_may_fall_through(statement):
                reachable = False
        if changed:
            statements[:] = kept
        return changed

    @staticmethod
    def _names_variable(statements: list[IRStmt], name: str) -> bool:
        return any(isinstance(node, IRVar) and node.name == name for node in IRNode.walk_value(statements))

    def _delete_unread_error_locals(self, function: IRFunctionDef) -> set[str]:
        """Drop the locals only deleted error code read: the thread record's
        address, and a `finally`'s pending flag and message buffer. Returns the
        function's remaining label names."""

        analysis = self._analysis
        read: set[str] = set()
        candidate_decls: list[IRVarDecl] = []
        labels: set[str] = set()
        error_state = function.error_state
        prefixes = (analysis.FINALLY_PENDING_PREFIX, analysis.FINALLY_ERROR_PREFIX)
        for node in function.walk():
            if isinstance(node, IRVar):
                read.add(node.name)
            elif isinstance(node, IRVarDecl):
                if node.name == error_state or node.name.startswith(prefixes):
                    candidate_decls.append(node)
            elif isinstance(node, IRLabel):
                labels.add(node.name)
        unread: set[int] = set()
        for decl in candidate_decls:
            if decl.name in read:
                continue
            if decl.name == function.error_state:
                function.error_state = ""
                unread.add(id(decl))
            elif decl.name.startswith(prefixes):
                unread.add(id(decl))
        if unread:
            self._delete(function.body.stmts, unread)
        return labels

    def _observers(self) -> set[str]:
        """The functions that still read the flag after deletion, and every
        function that calls one of them directly.

        A clean target among them would act on an error an earlier callback
        left pending, a catch in it taking that error over, so its thunk keeps
        the entry check (A) of section 3.2.
        """

        functions = {
            function.name: function
            for module in (self._module, *self._module.native_units.values())
            for function in module.function_defs
            if function.body is not None
        }
        callers: dict[str, set[str]] = {}
        for function in functions.values():
            for node in function.walk():
                if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in functions:
                    callers.setdefault(node.callee, set()).add(function.name)
        observing = {
            name for name, function in functions.items() if function.error_state and function.role != "foreign_entry"
        }
        pending = list(observing)
        while pending:
            for caller in callers.get(pending.pop(), ()):
                if caller not in observing:
                    observing.add(caller)
                    pending.append(caller)
        return observing

    def _delete_forwarder_thunks(self, flows: tuple[ErrorFunctionFlow, ...]) -> None:
        """Rule 5: a foreign-entry thunk whose target cannot throw and reads no
        flag only forwards. It is deleted and every reference to it names the
        target."""

        observing = self._observers()
        aliases = {
            flow.function.name: flow.thunk_target
            for flow in flows
            if flow.function.role == "foreign_entry"
            and flow.thunk_target
            and not self._solution.may_throw(flow.thunk_target)
            and flow.thunk_target not in observing
            and not self._solution.holds(self._analysis.entry_handler(flow.function.name))
        }
        # All units taking an external function's address use the same
        # symbol. One referring unit owns the thunk, even when it only sees
        # the target through a prototype. The other units keep its declaration.
        nonowners = set()
        for thunk, target in self._module.error_entries.items():
            if self._solution.may_throw(target) or self._solution.holds(self._analysis.entry_handler(thunk)):
                aliases.pop(thunk, None)
                if thunk not in self._solution.owned_entries:
                    nonowners.add(thunk)
            else:
                aliases[thunk] = target
        if not aliases and not nonowners:
            return
        for module in (self._module, *self._module.native_units.values()):
            module.function_defs[:] = [
                function
                for function in module.function_defs
                if function.name not in aliases and function.name not in nonowners
            ]
            module.function_decls[:] = [
                declaration for declaration in module.function_decls if declaration.name not in aliases
            ]
            for node in module.walk():
                if isinstance(node, IRFunctionRef) and node.name in aliases:
                    if self._module.archive_entry_refs is not None:
                        self._module.archive_entry_refs.append((node, node.name))
                    node.name = aliases[node.name]
                elif isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in aliases:
                    node.callee = aliases[node.callee]

    # -- verification ------------------------------------------------------

    def verify(self) -> None:
        """Check the error-return protocol on the pruned module (section 4.5).

        Each function is checked on its own, possibly on a forked worker; the
        first violation in function order is the one raised.
        """

        functions = self._analysis.functions()
        c11_functions = {id(function) for function in self._module.function_defs}
        for violation in self._function_map(
            functions, lambda function: self._violation(function, id(function) in c11_functions)
        ):
            if violation is not None:
                raise ErrorEffectError(violation)

    def _violation(self, function: IRFunctionDef, c11: bool) -> str | None:
        """The first way ``function`` breaks the protocol, or None."""

        analysis = self._analysis
        # Reading the flow again pairs every unwind with its guard.
        flow = analysis.flow(function)
        labels: set[str] = set()
        gotos: set[str] = set()
        native_bad = False
        try_retains: list[IRCall] = []
        for node in function.walk():
            if isinstance(node, IRLabel):
                labels.add(node.name)
            elif isinstance(node, IRGoto):
                gotos.add(node.name)
            # D15: an Objective-C message or C++ `new` runs only in a native
            # unit, which the C11 module enters through a guarded foreign call.
            elif c11 and isinstance(node, (IRObjectiveCMessage, IRCxxNew)):
                native_bad = True
            elif isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in analysis.TRY_RETAINS:
                try_retains.append(node)
        for name in sorted(labels - gotos):
            if name.startswith("__btrc_"):
                return f"internal compiler error: unreferenced error label '{name}' in '{function.name}'"
        if function.is_realtime and (flow.edges or flow.raises):
            return f"internal compiler error: realtime function '{function.name}' has an error edge"
        if function.role == "visit" and flow.edges:
            return f"internal compiler error: visit function '{function.name}' has an error edge"
        if native_bad:
            return f"internal compiler error: native operation outside a native unit in '{function.name}'"
        for node in try_retains:
            if not node.unwind:
                return f"internal compiler error: unpaired error guard '{node.callee}' in '{function.name}'"
            if function.role not in ("destructor_hook", "destroy"):
                return f"internal compiler error: try retain '{node.callee}' outside a destructor in '{function.name}'"
        if (
            function.role == "foreign_entry"
            and flow.thunk_target
            and not self._solution.may_throw(flow.thunk_target)
            and not self._solution.holds(self._analysis.entry_handler(function.name))
        ):
            if self._observer_names is None:
                self._observer_names = self._observers()
            if flow.thunk_target not in self._observer_names:
                return f"internal compiler error: foreign-entry thunk '{function.name}' has a clean target"
        return None
