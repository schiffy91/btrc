"""Delete what the error effects prove dead, and verify what is left.

Stage 5, step 3 (docs/design/error-return-exceptions.md, section 4.5). Stage 4
placed every guard, pad, handler and frame exit. Given the solved effects this
owner only deletes: it rewrites no expression and creates no name. A function
that cannot observe an error ends with no guard and no label Stage 4
introduced.
"""

from __future__ import annotations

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


class ErrorGuardPruner:
    """Apply the deletion rules to one module and its native units."""

    def __init__(self, module: IRModule, analysis: ErrorEffectAnalysis, solution: ErrorEffectSolution) -> None:
        self._module = module
        self._analysis = analysis
        self._solution = solution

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
        referenced = self._goto_names(function)
        if dead:
            self._delete(function.body.stmts, dead)
        while self._sweep(function.body.stmts, self._goto_names(function), referenced):
            pass
        self._delete_unread_error_locals(function)
        if function.error_exit and function.error_exit not in self._label_names(function):
            function.error_exit = ""

    def _delete(self, statements: list[IRStmt], dead: set[int]) -> None:
        statements[:] = [statement for statement in statements if id(statement) not in dead]
        for statement in statements:
            for nested, _barrier in self._analysis.nested_lists(statement):
                self._delete(nested, dead)

    @staticmethod
    def _goto_names(function: IRFunctionDef) -> set[str]:
        return {node.name for node in function.walk() if isinstance(node, IRGoto)}

    @staticmethod
    def _label_names(function: IRFunctionDef) -> set[str]:
        return {node.name for node in function.walk() if isinstance(node, IRLabel)}

    def _sweep(self, statements: list[IRStmt], referenced: set[str], once_referenced: set[str]) -> bool:
        """One pass of rules 2 to 4 over a statement list and the lists inside it.

        Rule 2: after a statement that cannot fall through, statements up to
        the next label with an incoming edge are deleted. Rule 3: a goto whose
        label is the next statement is deleted. Rule 4: a generated label, or
        one whose gotos this pass deleted, with no incoming goto is deleted.
        ``referenced`` is the labels some goto names now; ``once_referenced``
        the labels a goto named before any deletion.
        """

        changed = False
        kept: list[IRStmt] = []
        reachable = True
        for index, statement in enumerate(statements):
            if isinstance(statement, IRLabel):
                if statement.name in referenced:
                    if kept and isinstance(kept[-1], IRGoto) and kept[-1].name == statement.name:
                        kept.pop()
                        changed = True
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
                if isinstance(statement, IRVarDecl) and self._names_variable(statements[index + 1 :], statement.name):
                    kept.append(statement)
                else:
                    changed = True
                continue
            kept.append(statement)
            for nested, _barrier in self._analysis.nested_lists(statement):
                changed = self._sweep(nested, referenced, once_referenced) or changed
            if not IRStatementSequence([statement]).may_fall_through():
                reachable = False
        if changed:
            statements[:] = kept
        return changed

    @staticmethod
    def _names_variable(statements: list[IRStmt], name: str) -> bool:
        return any(isinstance(node, IRVar) and node.name == name for node in IRNode.walk_value(statements))

    def _delete_unread_error_locals(self, function: IRFunctionDef) -> None:
        """Drop the locals only deleted error code read: the thread record's
        address, and a `finally`'s pending flag and message buffer."""

        analysis = self._analysis
        read = {node.name for node in function.walk() if isinstance(node, IRVar)}
        unread: set[int] = set()
        for node in function.walk():
            if not isinstance(node, IRVarDecl) or node.name in read:
                continue
            if node.name == function.error_state:
                function.error_state = ""
                unread.add(id(node))
            elif node.name.startswith((analysis.FINALLY_PENDING_PREFIX, analysis.FINALLY_ERROR_PREFIX)):
                unread.add(id(node))
        if unread:
            self._delete(function.body.stmts, unread)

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
        """Check the error-return protocol on the pruned module (section 4.5)."""

        analysis = self._analysis
        # D15: an Objective-C message or C++ `new` runs only in a native unit,
        # which the C11 module enters through a guarded foreign call.
        c11_functions = {id(function) for function in self._module.function_defs}
        for function in analysis.functions():
            # Reading the flow again pairs every unwind with its guard.
            flow = analysis.flow(function)
            labels = self._label_names(function)
            gotos = self._goto_names(function)
            for name in sorted(labels - gotos):
                if name.startswith("__btrc_"):
                    raise ErrorEffectError(
                        f"internal compiler error: unreferenced error label '{name}' in '{function.name}'"
                    )
            if function.is_realtime and (flow.edges or flow.raises):
                raise ErrorEffectError(
                    f"internal compiler error: realtime function '{function.name}' has an error edge"
                )
            if function.role == "visit" and flow.edges:
                raise ErrorEffectError(f"internal compiler error: visit function '{function.name}' has an error edge")
            c11 = id(function) in c11_functions
            for node in function.walk():
                if c11 and isinstance(node, (IRObjectiveCMessage, IRCxxNew)):
                    raise ErrorEffectError(
                        f"internal compiler error: native operation outside a native unit in '{function.name}'"
                    )
                if not (
                    isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in analysis.TRY_RETAINS
                ):
                    continue
                if not node.unwind:
                    raise ErrorEffectError(
                        f"internal compiler error: unpaired error guard '{node.callee}' in '{function.name}'"
                    )
                if function.role not in ("destructor_hook", "destroy"):
                    raise ErrorEffectError(
                        f"internal compiler error: try retain '{node.callee}' outside a destructor in '{function.name}'"
                    )
            if (
                function.role == "foreign_entry"
                and flow.thunk_target
                and not self._solution.may_throw(flow.thunk_target)
                and not self._solution.holds(self._analysis.entry_handler(function.name))
                and flow.thunk_target not in self._observers()
            ):
                raise ErrorEffectError(
                    f"internal compiler error: foreign-entry thunk '{function.name}' has a clean target"
                )
