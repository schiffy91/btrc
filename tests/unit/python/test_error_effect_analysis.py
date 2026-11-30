"""Stage 5 error effects and guard deletion, on hand-built IR.

Step 7 of docs/design/error-return-exceptions.md (sections 4.4 and 4.5).
Lowering does not produce guards yet, so each case builds the IR Stage 4 will
produce and checks the solution and what deletion leaves. The self-hosted
compiler runs the same scenarios through tests/unit/btrc/fixtures/
ErrorEffectDriver.btrc, and both must print the same text.
"""

from __future__ import annotations

import random
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler
from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.backend.c_emitter import CEmitter
from src.compiler.python.cli.compiler import CompilerCommand
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRGoto,
    IRIf,
    IRLabel,
    IRLiteral,
    IRModule,
    IRReturn,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.ir.optimization.exceptions.effects import (
    ErrorClause,
    ErrorEffectAnalysis,
    ErrorEffectError,
)
from src.compiler.python.ir.optimization.exceptions.guards import ErrorGuardPruner
from src.compiler.python.ir.optimization.optimizer import IROptimizer
from src.compiler.python.ir.verifier import IRVerifier
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.process_limits import RUN_TIMEOUT

STATE = "__btrc_error_state_1"
EXIT = "__btrc_error_exit_9"
CATALOG = RuntimeHelperCatalog()
DRIVER = Path(__file__).resolve().parents[1] / "btrc/fixtures/ErrorEffectDriver.btrc"


def state_decl() -> IRVarDecl:
    return IRVarDecl(
        CType("__btrc_tls_record*"), STATE, IRAddressOf(IRVar("__btrc_tls"))
    )


def pending() -> IRFieldAccess:
    return IRFieldAccess(obj=IRVar(STATE), field="error_pending", arrow=True)


def guard(label: str) -> IRIf:
    return IRIf(condition=pending(), then_block=IRBlock(stmts=[IRGoto(label)]))


def call(callee, label: str = "", *arguments) -> IRExprStmt:
    return IRExprStmt(IRCall(callee, list(arguments), unwind=label))


def guarded(callee, label: str) -> list:
    return [call(callee, label), guard(label)]


def wait(operator: str) -> IRExprStmt:
    return IRExprStmt(
        IRUnaryOp(
            operator, IRFieldAccess(obj=IRVar(STATE), field="foreign_wait", arrow=True)
        )
    )


def bracketed(callee, label: str) -> list:
    return [wait("++"), call(callee, label), wait("--"), guard(label)]


def raise_to(label: str, message: str = '"failure"') -> list:
    return [
        IRExprStmt(IRCall("__btrc_error_raise", [IRLiteral(message)])),
        IRGoto(label),
    ]


def frame_exit(value: str | None = "0") -> list:
    return [IRLabel(EXIT), IRReturn(IRLiteral(value) if value is not None else None)]


def function(
    name: str, statements: list, *, result: str = "int", **fields: object
) -> IRFunctionDef:
    uses_state = any(
        isinstance(node, IRVar) and node.name == STATE
        for node in IRBlock(stmts=statements).walk()
    )
    has_exit = any(
        isinstance(node, IRLabel) and node.name == EXIT
        for node in IRBlock(stmts=statements).walk()
    )
    return IRFunctionDef(
        name=name,
        return_type=CType(result),
        body=IRBlock(stmts=([state_decl()] if uses_state else []) + statements),
        error_state=STATE if uses_state else "",
        error_exit=EXIT if has_exit else "",
        **fields,
    )


def clean(name: str = "quiet") -> IRFunctionDef:
    return function(name, [IRReturn(IRLiteral("1"))])


def thrower(name: str = "thrower") -> IRFunctionDef:
    return function(name, [*raise_to(EXIT), *frame_exit()])


def caller(callee: str, name: str = "caller") -> IRFunctionDef:
    return function(
        name, [*guarded(callee, EXIT), IRReturn(IRLiteral("1")), *frame_exit()]
    )


def module_of(*functions: IRFunctionDef) -> IRModule:
    return IRModule(function_defs=list(functions))


def run(module: IRModule):
    """Stage 5, step 3 alone: solve, delete, verify."""

    analysis = ErrorEffectAnalysis(module, CATALOG, HOSTED_ABI)
    flows = analysis.flows()
    solution = analysis.solve(flows)
    ErrorGuardPruner(module, analysis, solution).prune(flows)
    IRVerifier(module).validate()
    return solution


def body_of(module: IRModule, name: str) -> list:
    return next(
        definition for definition in module.function_defs if definition.name == name
    ).body.stmts


def text(module: IRModule, name: str) -> str:
    emitted = CEmitter().emit(module)
    start = emitted.index(f" {name}(")
    start = emitted.rindex("\n", 0, start) + 1
    return emitted[start : emitted.index("\n}\n", start) + 3]


def test_a_guard_after_a_clean_callee_leaves_no_check_and_no_label() -> None:
    """I10: rule 1 deletes the guard, rule 2 the frame exit, rule 4 its label."""

    module = module_of(caller("quiet"), clean())
    solution = run(module)

    assert solution.lines() == ()
    assert (
        text(module, "caller")
        == "int caller(void) {\n    (void)(quiet());\n    return 1;\n}\n"
    )
    survivor = module.function_defs[0]
    assert (survivor.error_exit, survivor.error_state, survivor.may_throw) == (
        "",
        "",
        False,
    )
    assert body_of(module, "caller")[0].expr.unwind == ""


def test_a_guard_after_a_throwing_callee_survives_whole() -> None:
    module = module_of(caller("thrower"), thrower())
    before = text(module, "caller")
    solution = run(module)

    assert solution.lines() == ("E", "T:caller", "T:thrower")
    assert text(module, "caller") == before
    assert [definition.may_throw for definition in module.function_defs] == [True, True]
    assert module.function_defs[0].error_exit == EXIT


def scope_with_pad(callee: str) -> IRFunctionDef:
    """One slot, one pad stage, the skip goto and the scope-end label (section 2.5)."""

    release = IRExprStmt(IRCall("release_slot", [IRVar("slot")]))
    return function(
        "scoped",
        [
            IRVarDecl(CType("void*"), "slot", IRLiteral("NULL")),
            *guarded(callee, "__btrc_unwind_3"),
            release,
            IRGoto("__btrc_scope_end_5"),
            IRLabel("__btrc_unwind_3"),
            IRExprStmt(IRCall("release_slot", [IRVar("slot")])),
            IRLabel("__btrc_unwind_2"),
            IRGoto(EXIT),
            IRLabel("__btrc_scope_end_5"),
            IRReturn(IRLiteral("1")),
            *frame_exit(),
        ],
    )


def test_dead_pads_go_with_their_skip_goto_and_scope_label() -> None:
    """Rules 2, 3 and 4 together: unreached stages, the goto to the next statement, unreferenced labels."""

    module = module_of(scope_with_pad("quiet"), clean(), clean("release_slot"))
    run(module)

    assert text(module, "scoped") == (
        "int scoped(void) {\n"
        "    void* slot = NULL;\n"
        "    (void)(quiet());\n"
        "    (void)(release_slot(slot));\n"
        "    return 1;\n"
        "}\n"
    )


def test_live_pads_keep_every_stage() -> None:
    module = module_of(scope_with_pad("thrower"), thrower(), clean("release_slot"))
    solution = run(module)

    assert solution.may_throw("scoped")
    # The stage no guard names has no incoming goto, so its label goes; its statements stay.
    assert text(module, "scoped") == (
        "int scoped(void) {\n"
        "    __btrc_tls_record* __btrc_error_state_1 = (&__btrc_tls);\n"
        "    void* slot = NULL;\n"
        "    (void)(thrower());\n"
        "    if (__btrc_error_state_1->error_pending) {\n"
        "        goto __btrc_unwind_3;\n"
        "    }\n"
        "    (void)(release_slot(slot));\n"
        "    goto __btrc_scope_end_5;\n"
        "    __btrc_unwind_3: ;\n"
        "    (void)(release_slot(slot));\n"
        "    goto __btrc_error_exit_9;\n"
        "    __btrc_scope_end_5: ;\n"
        "    return 1;\n"
        "    __btrc_error_exit_9: ;\n"
        "    return 0;\n"
        "}\n"
    )


def try_catch(callee: str, *, catch_throws: bool = False) -> IRFunctionDef:
    handler = [IRExprStmt(IRCall("__btrc_error_caught", []))]
    if catch_throws:
        handler += raise_to(EXIT)
    return function(
        "trying",
        [
            *guarded(callee, "__btrc_catch_2"),
            IRGoto("__btrc_try_end_3"),
            IRLabel("__btrc_catch_2"),
            IRBlock(stmts=handler),
            IRLabel("__btrc_try_end_3"),
            IRReturn(IRLiteral("1")),
            *(frame_exit() if catch_throws else []),
        ],
    )


def test_a_handler_no_error_reaches_is_deleted_with_its_body() -> None:
    """A throw inside a dead catch body does not make its function may-throw."""

    module = module_of(try_catch("quiet", catch_throws=True), clean())
    solution = run(module)

    # The raise in the dead handler is still a raise source of the program.
    assert solution.lines() == ("E",)
    assert (
        text(module, "trying")
        == "int trying(void) {\n    (void)(quiet());\n    return 1;\n}\n"
    )


def test_a_reached_handler_contains_the_error_unless_it_throws() -> None:
    contained = module_of(try_catch("thrower"), thrower())
    before = text(contained, "trying")
    assert run(contained).lines() == ("E", "T:thrower")
    assert text(contained, "trying") == before

    escaping = module_of(try_catch("thrower", catch_throws=True), thrower())
    assert run(escaping).lines() == ("E", "T:thrower", "T:trying")


def falling_into_handler() -> IRFunctionDef:
    """A handler label that the statement before it can fall into."""

    return function(
        "falling",
        [
            *guarded("quiet", "__btrc_catch_2"),
            IRLabel("__btrc_catch_2"),
            *guarded("thrower", EXIT),
            IRReturn(IRLiteral("1")),
            *frame_exit(),
        ],
    )


def test_code_that_can_fall_into_a_handler_label_keeps_its_guards() -> None:
    """Only code after a label nothing falls into is the handler's alone; this guard runs either way."""

    module = module_of(falling_into_handler(), clean(), thrower())
    solution = run(module)

    assert solution.lines() == ("E", "T:falling", "T:thrower")
    assert "goto __btrc_error_exit_9;" in text(module, "falling")
    assert "__btrc_catch_2" not in text(module, "falling")


def try_finally(callee: str) -> IRFunctionDef:
    flag, message = "__btrc_finally_pending_4", "__btrc_finally_error_5"
    return function(
        "finishing",
        [
            IRVarDecl(CType("bool"), flag, IRLiteral("false")),
            IRVarDecl(
                CType("char"), message, IRLiteral('""'), array_size=IRLiteral("1024")
            ),
            *guarded(callee, "__btrc_finally_entry_6"),
            IRGoto("__btrc_finally_body_7"),
            IRLabel("__btrc_finally_entry_6"),
            IRAssign(target=IRVar(flag), value=IRLiteral("true")),
            IRExprStmt(
                IRCall(
                    "__btrc_copy_error_message",
                    [IRVar(message), IRLiteral("1024"), IRLiteral('""')],
                )
            ),
            IRExprStmt(IRCall("__btrc_error_caught", [])),
            IRLabel("__btrc_finally_body_7"),
            IRExprStmt(IRCall("quiet", [])),
            IRIf(
                condition=IRVar(flag),
                then_block=IRBlock(
                    stmts=[
                        IRExprStmt(IRCall("__btrc_error_raise", [IRVar(message)])),
                        IRGoto(EXIT),
                    ]
                ),
            ),
            IRReturn(IRLiteral("1")),
            *frame_exit(),
        ],
    )


def test_a_finally_no_error_enters_loses_its_rethrow_and_its_state() -> None:
    module = module_of(try_finally("quiet"), clean())
    solution = run(module)

    assert not solution.may_throw("finishing")
    assert text(module, "finishing") == (
        "int finishing(void) {\n    (void)(quiet());\n    (void)(quiet());\n    return 1;\n}\n"
    )


def test_a_finally_an_error_enters_rethrows_it() -> None:
    module = module_of(try_finally("thrower"), thrower(), clean())
    before = text(module, "finishing")
    solution = run(module)

    assert solution.may_throw("finishing")
    assert text(module, "finishing") == before


def thunk(target: str) -> IRFunctionDef:
    """`__btrc_entry_F` of section 3.2."""

    waiting = IRBinOp(
        IRFieldAccess(obj=IRVar(STATE), field="foreign_wait", arrow=True),
        "==",
        IRLiteral("0"),
    )
    return function(
        f"__btrc_entry_{target}",
        [
            IRIf(
                condition=pending(),
                then_block=IRBlock(stmts=[IRReturn(IRLiteral("0"))]),
            ),
            IRVarDecl(CType("int"), "result", IRCall(target, [], unwind=EXIT)),
            guard(EXIT),
            IRReturn(IRVar("result")),
            IRLabel(EXIT),
            IRIf(
                condition=waiting,
                then_block=IRBlock(stmts=[call("__btrc_error_unhandled")]),
            ),
            IRReturn(IRLiteral("0")),
        ],
        role="foreign_entry",
        is_static=True,
    )


def registering(target: str, *, indirect: bool = True) -> IRFunctionDef:
    statements = [
        call("register_callback", "", IRFunctionRef(f"__btrc_entry_{target}"))
    ]
    if indirect:
        statements += bracketed(IRVar("callback"), EXIT)
    statements += [IRReturn(IRLiteral("1"))]
    if indirect:
        statements += frame_exit()
    return function("registering", statements)


def test_a_thunk_for_a_clean_target_is_deleted_and_its_references_name_the_target() -> (
    None
):
    """Rule 5. With no thunk left, R is false and the indirect call's guard and bracket go too."""

    module = module_of(registering("quiet"), thunk("quiet"), clean())
    module.function_decls.append(
        IRFunctionDecl("__btrc_entry_quiet", CType("int"), is_static=True)
    )
    solution = run(module)

    assert solution.lines() == ()
    assert [definition.name for definition in module.function_defs] == [
        "registering",
        "quiet",
    ]
    assert module.function_decls == []
    assert text(module, "registering") == (
        "int registering(void) {\n    (void)(register_callback(quiet));\n    (void)(callback());\n    return 1;\n}\n"
    )


def test_a_thunk_for_a_throwing_target_stays_and_keeps_indirect_guards_live() -> None:
    module = module_of(registering("thrower"), thunk("thrower"), thrower())
    before = text(module, "registering") + text(module, "__btrc_entry_thrower")
    solution = run(module)

    assert solution.lines() == (
        "E",
        "R",
        "T:__btrc_entry_thrower",
        "T:registering",
        "T:thrower",
    )
    assert text(module, "registering") + text(module, "__btrc_entry_thrower") == before


def dispatcher() -> IRFunctionDef:
    return function(
        "Shape_area",
        [
            *bracketed(
                IRFieldAccess(obj=IRVar("methods"), field="area", arrow=True), EXIT
            ),
            IRReturn(IRLiteral("1")),
            *frame_exit(),
        ],
        role="interface_dispatch",
    )


def implementation(name: str, target: IRFunctionDef) -> list[IRFunctionDef]:
    target.name = f"{name}_area"
    thunk_body = function(
        f"__btrc_interface_impl_{name}_area",
        [*guarded(target.name, EXIT), IRReturn(IRLiteral("1")), *frame_exit()],
        implements="Shape_area",
    )
    return [thunk_body, target]


def test_interface_dispatch_follows_its_implementations_and_not_R() -> None:
    """D11: one atom per interface method, fed by every implementation, with no thunk in the program."""

    throwing = module_of(
        caller("Shape_area"),
        dispatcher(),
        *implementation("Square", clean()),
        *implementation("Circle", thrower()),
    )
    before = text(throwing, "Shape_area")
    solution = run(throwing)
    assert solution.lines() == (
        "E",
        "I:Shape_area",
        "T:Circle_area",
        "T:Shape_area",
        "T:__btrc_interface_impl_Circle_area",
        "T:caller",
    )
    assert text(throwing, "Shape_area") == before
    assert "error_pending" not in text(throwing, "__btrc_interface_impl_Square_area")

    quiet = module_of(
        caller("Shape_area"), dispatcher(), *implementation("Square", clean())
    )
    assert run(quiet).lines() == ()
    assert (
        text(quiet, "Shape_area")
        == "int Shape_area(void) {\n    (void)((methods->area)());\n    return 1;\n}\n"
    )
    assert (
        text(quiet, "caller")
        == "int caller(void) {\n    (void)(Shape_area());\n    return 1;\n}\n"
    )


def program_entry(callee: str) -> IRFunctionDef:
    unhandled = IRIf(
        condition=pending(), then_block=IRBlock(stmts=[call("__btrc_error_unhandled")])
    )
    return function(
        "main",
        [
            *guarded(callee, EXIT),
            unhandled,
            IRReturn(IRLiteral("0")),
            IRLabel(EXIT),
            call("__btrc_error_unhandled"),
        ],
        role="program_entry",
    )


def test_a_program_with_no_raise_source_keeps_no_epilogue_check() -> None:
    """Rule 7, and a main with no thread-local access (section 3.3)."""

    module = module_of(program_entry("quiet"), clean())
    assert run(module).lines() == ()
    assert (
        text(module, "main")
        == "int main(void) {\n    (void)(quiet());\n    return 0;\n}\n"
    )


def test_a_program_entry_reports_at_its_frame_exit_and_no_error_leaves_it() -> None:
    module = module_of(program_entry("thrower"), thrower())
    before = text(module, "main")
    solution = run(module)

    assert solution.lines() == ("E", "T:thrower")
    assert text(module, "main") == before


def test_callee_classification_is_data() -> None:
    """Section 4.3: a raising helper is always live, a foreign call follows R, a hosted row its column."""

    def one(statements: list) -> IRFunctionDef:
        return function("probe", [*statements, IRReturn(IRLiteral("1")), *frame_exit()])

    raising_helper = module_of(one(guarded("__btrc_thread_join", EXIT)))
    assert run(raising_helper).lines() == ("E", "T:probe")

    foreign = module_of(one(bracketed("some_c_function", EXIT)))
    assert run(foreign).lines() == ()
    assert "foreign_wait" not in text(foreign, "probe") and "error_pending" not in text(
        foreign, "probe"
    )

    with_thunk = module_of(
        one(bracketed("qsort", EXIT)),
        thunk("thrower"),
        thrower(),
        function(
            "keep",
            [call("use", "", IRFunctionRef("__btrc_entry_thrower"))],
            result="void",
        ),
    )
    assert "T:probe" in run(with_thunk).lines()
    assert "foreign_wait" in text(with_thunk, "probe")

    hosted_clean = module_of(
        one(guarded("strlen", EXIT)),
        thunk("thrower"),
        thrower(),
        function(
            "keep",
            [call("use", "", IRFunctionRef("__btrc_entry_thrower"))],
            result="void",
        ),
    )
    assert "T:probe" not in run(hosted_clean).lines()


@pytest.mark.parametrize(
    "build, message",
    [
        (
            lambda: module_of(function("lonely", [guard(EXIT), *frame_exit()])),
            "unpaired error guard '__btrc_error_exit_9' in 'lonely'",
        ),
        (
            lambda: module_of(
                function(
                    "unchecked",
                    [call("thrower", EXIT), IRReturn(IRLiteral("1")), *frame_exit()],
                ),
                thrower(),
            ),
            "unpaired error guard '__btrc_error_exit_9' in 'unchecked'",
        ),
        (
            lambda: module_of(
                function("plain", [*guarded("__btrc_arc_retain", EXIT), *frame_exit()])
            ),
            "unpaired error guard '__btrc_error_exit_9' in 'plain'",
        ),
        (
            lambda: module_of(
                function("audio", [*raise_to(EXIT), *frame_exit()], is_realtime=True)
            ),
            "realtime function 'audio' has an error edge",
        ),
        (
            lambda: module_of(
                function(
                    "helper", [*guarded("__btrc_arc_try_retain", EXIT), *frame_exit()]
                )
            ),
            "try retain '__btrc_arc_try_retain' outside a destructor in 'helper'",
        ),
        (
            lambda: module_of(
                function(
                    "Node_destroy",
                    [call("__btrc_arc_try_retain"), IRReturn()],
                    result="void",
                    role="destroy",
                )
            ),
            "unpaired error guard '__btrc_arc_try_retain' in 'Node_destroy'",
        ),
        (
            lambda: module_of(
                function(
                    "Node_visit",
                    [*bracketed(IRVar("fn"), EXIT), *frame_exit(None)],
                    result="void",
                    role="visit",
                )
            ),
            "visit function 'Node_visit' has an error edge",
        ),
    ],
)
def test_verification_failures_are_internal_compiler_errors(
    build, message: str
) -> None:
    with pytest.raises(ErrorEffectError, match=f"internal compiler error: {message}"):
        run(build())


def test_a_try_retain_in_a_destructor_keeps_its_guard() -> None:
    hook = function(
        "Node___del__",
        [*guarded("__btrc_arc_try_retain", EXIT), IRReturn(), *frame_exit(None)],
        result="void",
        role="destructor_hook",
    )
    module = module_of(hook)
    before = text(module, "Node___del__")

    assert run(module).lines() == ("E", "T:Node___del__")
    assert text(module, "Node___del__") == before


def test_the_solution_does_not_depend_on_clause_order() -> None:
    """Z4: the least fixed point is unique."""

    module = module_of(
        caller("Shape_area"),
        dispatcher(),
        *implementation("Circle", thrower()),
        try_catch("thrower", catch_throws=True),
        thrower(),
        registering("thrower"),
        thunk("thrower"),
    )
    analysis = ErrorEffectAnalysis(module, CATALOG, HOSTED_ABI)
    clauses = list(analysis.clauses())
    expected = analysis.solve_clauses(tuple(clauses)).lines()
    assert {"E", "R", "I:Shape_area", "T:caller", "T:trying"} <= set(expected)

    shuffler = random.Random(20261127)
    for _ in range(25):
        shuffler.shuffle(clauses)
        assert analysis.solve_clauses(tuple(clauses)).lines() == expected
    assert (
        ErrorEffectAnalysis.solve_clauses(
            (ErrorClause("T:a", "T:b"), ErrorClause("T:b", "T:a"))
        ).lines()
        == ()
    )


def test_the_optimizer_records_effects_and_prunes_clean_calls() -> None:
    raising = IRModule(
        function_defs=[
            function("main", [call("__btrc_thread_join"), IRReturn(IRLiteral("0"))])
        ]
    )
    assert IROptimizer(raising, dce=False).optimize().error_effects == ("E",)

    guarded = module_of(caller("quiet", "main"), clean())
    assert (
        IROptimizer(guarded, dce=False, preserve_error_guards=True)
        .optimize()
        .error_effects
        == ()
    )
    assert "error_pending" in text(guarded, "main")

    pruned = module_of(caller("quiet", "main"), clean())
    assert IROptimizer(pruned, dce=False).optimize().error_effects == ()
    assert "error_pending" not in text(pruned, "main")


def test_emit_error_effects_prints_the_solved_facts(capsys) -> None:
    """Print solved effect atoms in their canonical order."""

    corpus = Path(__file__).resolve().parents[2] / "corpus"
    for program, expected in (
        ("classes/NewDelete.btrc", "E\n"),
        ("basics/BoolToString.btrc", ""),
    ):
        assert (
            CompilerCommand(Compiler()).run(
                [str(corpus / program), "--emit-error-effects", "--no-cache"]
            )
            == 0
        )
        facts = capsys.readouterr().out.splitlines()
        assert ("E" in facts) == bool(expected)
        assert facts == sorted(set(facts))


SCENARIOS = {
    "dead-guard": lambda: module_of(caller("quiet"), clean()),
    "live-guard": lambda: module_of(caller("thrower"), thrower()),
    "dead-pads": lambda: module_of(
        scope_with_pad("quiet"), clean(), clean("release_slot")
    ),
    "live-pads": lambda: module_of(
        scope_with_pad("thrower"), thrower(), clean("release_slot")
    ),
    "dead-handler": lambda: module_of(try_catch("quiet", catch_throws=True), clean()),
    "live-handler": lambda: module_of(
        try_catch("thrower", catch_throws=True), thrower()
    ),
    "fall-into-handler": lambda: module_of(falling_into_handler(), clean(), thrower()),
    "dead-finally": lambda: module_of(try_finally("quiet"), clean()),
    "live-finally": lambda: module_of(try_finally("thrower"), thrower(), clean()),
    "dead-thunk": lambda: module_of(registering("quiet"), thunk("quiet"), clean()),
    "live-thunk": lambda: module_of(
        registering("thrower"), thunk("thrower"), thrower()
    ),
    "interface": lambda: module_of(
        caller("Shape_area"),
        dispatcher(),
        *implementation("Square", clean()),
        *implementation("Circle", thrower()),
    ),
    "dead-entry": lambda: module_of(program_entry("quiet"), clean()),
    "live-entry": lambda: module_of(program_entry("thrower"), thrower()),
}


def reference_report() -> str:
    """What ErrorEffectDriver.btrc prints: per scenario the effect lines, then the pruned module's C."""

    report = []
    for name, build in SCENARIOS.items():
        module = build()
        solution = run(module)
        report.append(f"== {name}\n")
        report.extend(f"{line}\n" for line in solution.lines())
        report.append("--\n")
        report.append(CEmitter().emit(module))
    # Z4: the driver shuffles the same program's clauses itself and prints
    # whether every order gave this solution.
    module = module_of(
        caller("Shape_area"),
        dispatcher(),
        *implementation("Circle", thrower()),
        try_catch("thrower", catch_throws=True),
        thrower(),
        registering("thrower"),
        thunk("thrower"),
    )
    analysis = ErrorEffectAnalysis(module, CATALOG, HOSTED_ABI)
    report.append("== shuffled-clauses\n")
    report.extend(
        f"{line}\n" for line in analysis.solve_clauses(analysis.clauses()).lines()
    )
    report.append("order independent\ncycle 0\n")
    return "".join(report)


def test_both_compilers_print_the_same_effects_and_c(selfhost_driver) -> None:
    """tests/unit/btrc/fixtures/ErrorEffectDriver.btrc builds the same IR in the self-hosted model."""

    driver = selfhost_driver(DRIVER)
    result = subprocess.run(
        [str(driver)], capture_output=True, text=True, timeout=RUN_TIMEOUT
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == reference_report()
