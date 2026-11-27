"""Focused contracts for deterministic cycle-collector boundaries."""

from copy import deepcopy
from pathlib import Path

from src.compiler.python.ir.lowering.ownership import CycleReturnBoundaryLowerer
from src.compiler.python.ir.nodes import (
    CType,
    IRBlock,
    IRCall,
    IRCase,
    IRExprStmt,
    IRFunctionDef,
    IRHelperDecl,
    IRIf,
    IRLiteral,
    IRModule,
    IRReturn,
    IRSwitch,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.ir.optimization.optimizer import IROptimizer
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog

SELF_HOSTED_BOUNDARIES = Path("src/compiler/btrc/ir/lowering/ownership/CycleBoundaries.btrc")
EDGE_RELEASE_HELPERS = (
    "__btrc_arc_release_edge",
    "__btrc_arc_replace_edge",
)


def _call_statement(name: str) -> IRExprStmt:
    return IRExprStmt(
        expr=IRCall(
            callee=name,
            helper_ref=name,
            args=[],
        )
    )


def _called_name(statement) -> str | None:
    if isinstance(statement, IRExprStmt) and isinstance(statement.expr, IRCall):
        return statement.expr.callee
    return None


def test_return_value_is_evaluated_before_its_forced_cycle_flush() -> None:
    collision = "__btrc_cycle_return_1"
    function = IRFunctionDef(
        name="finish_boundary",
        return_type=CType(text="int"),
        body=IRBlock(
            stmts=[
                IRVarDecl(
                    c_type=CType(text="int"),
                    name=collision,
                    init=IRLiteral(text="17"),
                ),
                _call_statement("__btrc_arc_release"),
                _call_statement("__btrc_flush_cycles"),
                _call_statement("__btrc_discard_cleanups"),
                _call_statement("__btrc_discard_cleanups_to"),
                IRReturn(value=IRCall(callee="finish", args=[])),
            ]
        ),
    )

    assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function)

    statements = function.body.stmts
    result_index = next(
        index
        for index, statement in enumerate(statements)
        if isinstance(statement, IRVarDecl) and isinstance(statement.init, IRCall) and statement.init.callee == "finish"
    )
    result = statements[result_index]
    flush_indexes = [
        index for index, statement in enumerate(statements) if _called_name(statement) == "__btrc_flush_cycles"
    ]
    return_index = next(index for index, statement in enumerate(statements) if isinstance(statement, IRReturn))

    assert len(flush_indexes) == 2
    assert flush_indexes[0] < result_index < flush_indexes[1] < return_index
    calls = [_called_name(statement) for statement in statements]
    assert calls.index("__btrc_discard_cleanups") < result_index
    assert flush_indexes[1] < calls.index("__btrc_discard_cleanups_to") < return_index
    assert result.name != collision
    assert statements[return_index].value == IRVar(name=result.name)

    first_rewrite = deepcopy(statements)
    assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function)
    assert function.body.stmts == first_rewrite


def test_explicit_flush_before_local_return_is_not_mistaken_for_pass_output() -> None:
    local = "__btrc_cycle_return_1"
    function = IRFunctionDef(
        name="finish_boundary",
        return_type=CType(text="int"),
        body=IRBlock(
            stmts=[
                _call_statement("__btrc_arc_release"),
                IRVarDecl(
                    c_type=CType(text="int"),
                    name=local,
                    init=IRLiteral(text="17"),
                ),
                _call_statement("__btrc_flush_cycles"),
                IRReturn(value=IRVar(name=local)),
            ]
        ),
    )

    assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function)

    statements = function.body.stmts
    return_index = next(index for index, statement in enumerate(statements) if isinstance(statement, IRReturn))
    generated = statements[return_index - 2]
    assert isinstance(generated, IRVarDecl)
    assert generated.is_cycle_return_temp
    assert generated.name != local
    assert generated.init == IRVar(name=local)
    assert _called_name(statements[return_index - 1]) == "__btrc_flush_cycles"

    first_rewrite = deepcopy(statements)
    assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function)
    assert function.body.stmts == first_rewrite


def test_protected_return_slot_is_reused_across_completion_and_final_flush() -> None:
    owner = IRVarDecl(
        c_type=CType(text="Node*"),
        name="prepared_owner",
        init=IRCall(callee="take", args=[]),
        is_cycle_return_temp=True,
    )
    function = IRFunctionDef(
        name="finish_collection",
        return_type=owner.c_type,
        body=IRBlock(
            stmts=[
                owner,
                _call_statement("__btrc_register_cleanup"),
                _call_statement("__btrc_arc_topology_complete"),
                _call_statement("__btrc_discard_cleanups_to"),
                IRReturn(value=IRVar(name=owner.name)),
            ]
        ),
    )
    assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function)
    assert [node for node in function.body.stmts if isinstance(node, IRVarDecl)] == [owner]
    assert [_called_name(node) for node in function.body.stmts] == [
        None,
        "__btrc_register_cleanup",
        "__btrc_arc_topology_complete",
        "__btrc_flush_cycles",
        "__btrc_discard_cleanups_to",
        None,
    ]
    first_rewrite = deepcopy(function.body.stmts)
    assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function)
    assert function.body.stmts == first_rewrite


def test_edge_only_releases_receive_forced_cycle_boundaries() -> None:
    for helper in EDGE_RELEASE_HELPERS:
        function = IRFunctionDef(
            name=f"boundary_for_{helper}",
            return_type=CType(text="void"),
            body=IRBlock(
                stmts=[
                    _call_statement(helper),
                    IRReturn(),
                ]
            ),
        )

        assert CycleReturnBoundaryLowerer.install_batched_release_boundary(function), helper
        assert [_called_name(statement) for statement in function.body.stmts] == [
            helper,
            "__btrc_flush_cycles",
            None,
        ]


def _program_entry(statements: list) -> IRFunctionDef:
    """A program entry as lowering leaves it: every exit drains cycles."""
    function = IRFunctionDef(name="main", return_type=CType(text="int"), body=IRBlock(stmts=statements))
    assert CycleReturnBoundaryLowerer.install_program_boundary(function)
    return function


def test_program_entry_drains_at_every_exit_through_its_own_helper() -> None:
    function = _program_entry(
        [
            IRIf(
                condition=IRVar(name="early"),
                then_block=IRBlock(stmts=[IRReturn(value=IRLiteral(text="1"))]),
            ),
            IRReturn(value=IRLiteral(text="0")),
        ]
    )

    early = function.body.stmts[0].then_block.stmts
    assert [type(statement) for statement in early] == [IRVarDecl, IRExprStmt, IRReturn]
    assert early[0].name == "__btrc_cycle_return_1" and early[0].is_cycle_return_temp
    assert _called_name(early[1]) == "__btrc_program_cycle_boundary"
    assert early[1].expr.helper_ref == "__btrc_program_cycle_boundary"
    assert early[2].value == IRVar(name="__btrc_cycle_return_1")
    last = function.body.stmts[1:]
    assert last[0].name == "__btrc_cycle_return_2"
    assert _called_name(last[1]) == "__btrc_program_cycle_boundary"
    assert last[2].value == IRVar(name="__btrc_cycle_return_2")


def test_optimizer_keeps_the_program_boundary_of_an_edge_only_program() -> None:
    edge_helper = "__btrc_arc_replace_edge"
    main = _program_entry([_call_statement(edge_helper)])
    module = IRModule(
        helper_decls=[
            IRHelperDecl.from_runtime(definition)
            for definition in RuntimeHelperCatalog().definitions_for({edge_helper})
        ],
        function_defs=[main],
    )

    IROptimizer(module).optimize()

    assert _called_name(main.body.stmts[-1]) == "__btrc_program_cycle_boundary"
    positions = {declaration.name: index for index, declaration in enumerate(module.helper_decls)}
    assert positions["__btrc_flush_cycles"] < positions["__btrc_program_cycle_boundary"]
    for declaration in module.helper_decls:
        for dependency in declaration.depends_on:
            if dependency in positions:
                assert positions[dependency] < positions[declaration.name]


def test_optimizer_deletes_the_program_boundary_of_a_program_with_no_cyclable_release() -> None:
    main = _program_entry(
        [
            IRSwitch(
                value=IRVar(name="choice"),
                cases=[IRCase(value=IRLiteral(text="1"), body=[IRIf(IRVar(name="early"), IRBlock([IRReturn()]))])],
            ),
            IRReturn(value=IRLiteral(text="0")),
        ]
    )
    drains = [node for node in IRBlock.walk_value(main.body) if CycleReturnBoundaryLowerer.is_program_drain(node)]
    assert len(drains) == 2
    module = IRModule(function_defs=[main])

    IROptimizer(module).optimize()

    assert not [node for node in IRBlock.walk_value(main.body) if CycleReturnBoundaryLowerer.is_program_drain(node)]
    assert "__btrc_program_cycle_boundary" not in {helper.name for helper in module.helper_decls}
    # Only the calls go: the return keeps the temporary lowering gave it.
    assert [type(statement) for statement in main.body.stmts[-2:]] == [IRVarDecl, IRReturn]
    assert main.body.stmts[-1].value == IRVar(name=main.body.stmts[-2].name)


def test_module_unit_is_told_whether_the_program_releases_cyclable_values() -> None:
    kept = _program_entry([IRReturn(value=IRLiteral(text="0"))])
    IROptimizer(IRModule(function_defs=[kept]), module_unit=True, program_cyclable_release=True).optimize()
    assert [_called_name(statement) for statement in kept.body.stmts] == [None, "__btrc_program_cycle_boundary", None]

    dropped = _program_entry([_call_statement("__btrc_arc_release"), IRReturn(value=IRLiteral(text="0"))])
    IROptimizer(IRModule(function_defs=[dropped]), module_unit=True, program_cyclable_release=False).optimize()
    assert [_called_name(statement) for statement in dropped.body.stmts] == ["__btrc_arc_release", None, None]


def test_self_hosted_cycle_boundary_mirrors_edge_and_return_contracts() -> None:
    source = SELF_HOSTED_BOUNDARIES.read_text()
    detector = source[source.index("private bool containsCyclableRelease") : source.index("private IRNode forcedFlush")]
    rewriter = source[source.index("private void rewriteReturns") : source.index("private void forceBoundary")]

    for helper in EDGE_RELEASE_HELPERS:
        assert f'((IRCallPayload)node.payload).callee : "") == "{helper}"' in detector
    # Return temporaries come from the per-function, collision-free allocator
    # that mirrors CycleReturnBoundaryLowerer._next_return_name.
    assert "self.nextReturnName()" in rewriter
    boundary = source[
        source.index("private void forceBoundary") : source.index("public bool installBatchedReleaseBoundary")
    ]
    assert "self.collectDeclaredNames(definition.body)" in boundary
    assert "self.isMaterializedReturn" in rewriter
    assert "isCycleReturnTemp = true" in rewriter
    assert rewriter.index("((IRValuePayload)statement.payload).value != null") < rewriter.index("self.forcedFlush()")
    assert rewriter.index("IRNode.variableDeclaration(") < rewriter.index("self.forcedFlush()")
    # A program entry's drain is its own helper, placed by the same rewrite.
    assert 'self.forceBoundary(definition, "__btrc_flush_cycles");' in source
    assert 'self.forceBoundary(definition, "__btrc_program_cycle_boundary");' in source
    assert "IRNode.call(self.drain, arguments)" in source
