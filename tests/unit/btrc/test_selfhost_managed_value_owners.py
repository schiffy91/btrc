"""Owner and lifecycle contracts for self-hosted managed-value lowering."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SELFHOST = REPO / "src/compiler/btrc"


def _source(name: str) -> str:
    return (SELFHOST / name).read_text()


def test_managed_domains_are_real_injected_compilation_owners() -> None:
    analyzer = _source("analyzer/Analyzer.btrc")
    pipeline = _source("pipeline/Pipeline.btrc")
    lowerer = _source("ir/lowering/Lowerer.btrc")
    stage = _source("analyzer/Stage.btrc")

    assert "import ./ownership/Values.btrc;" in stage
    assert "import ./ownership/Cycles.btrc;" in stage
    assert "private ManagedValueSemantics managedValues;" in analyzer
    assert "private CycleSemantics cycles;" in analyzer
    assert "self.managedValues = ManagedValueSemantics(self.analysis);" in analyzer
    assert "self.cycles = CycleSemantics(" in analyzer
    assert "analyzer.managedValueSemantics(), analyzer.cycleSemantics()," in pipeline
    assert "ManagedValueSemantics managedValues," in lowerer
    assert "CycleSemantics cycles," in lowerer
    assert "ManagedLifetimeLowerer(" in lowerer
    assert "analyzed, managedValues, cycles," in lowerer
    assert "SemanticAnalyzer" not in lowerer


def test_managed_owner_modules_have_no_loose_behavior() -> None:
    for name in (
        "analyzer/ownership/Values.btrc",
        "analyzer/ownership/Cycles.btrc",
        "ir/lowering/ownership/Lifetime.btrc",
        "ir/optimization/exceptions/Guards.btrc",
    ):
        source = _source(name)
        loose = re.findall(
            r"^(?:bool|void|string|Node\??|IRNode|IRFunction\??|UnwindSlot)\s+[A-Za-z_]\w*\s*\(",
            source,
            flags=re.MULTILINE,
        )
        assert loose == [], f"{name} has unowned behavior: {loose}"


def test_typed_access_adapters_are_owned_by_one_lowering_run() -> None:
    lifetime = _source("ir/lowering/ownership/Lifetime.btrc")
    lowerer = _source("ir/lowering/Lowerer.btrc")
    adapters = lifetime[lifetime.index("class TypedSlotAdapters {") : lifetime.index("class ManagedLifetimeLowerer {")]
    lower = lowerer[lowerer.index("public IRModule lower(") :]

    assert "private TypedSlotAdapters slotAdapters;" in lowerer
    assert "self.slotAdapters = TypedSlotAdapters();" in lowerer
    assert lower.index("self.slotAdapters.reset();") < lower.index("self.slotAdapters.finalize(module);")
    reset = adapters[adapters.index("public void reset()") : adapters.index("private void fail(")]
    assert "self.arcSlotAdapters = {};" in reset
    assert "self.mutexValueAdapters = {};" in reset
    assert "self.adapterDefinitions = [];" in reset
    assert "self.finalized = false;" in reset
    finalize = adapters[adapters.index("public void finalize(IRModule module)") :]
    assert finalize.index("if (self.finalized)") < finalize.index("module.functions = definitions;")
    assert (
        "self.unwindScope().slots.push(UnwindSlot(declaration.name, payload.cType, emittedName, releaseFunction));"
        in lifetime
    )


def test_isolated_scope_preserves_the_outer_unwind_frame_and_slots() -> None:
    functions = _source("ir/lowering/Functions.btrc")
    lifetime = _source("ir/lowering/ownership/Lifetime.btrc")
    isolate = lifetime[
        lifetime.index("public ManagedLifetimeSnapshot isolate()") : lifetime.index("public void restore(")
    ]
    restore = lifetime[
        lifetime.index("public void restore(ManagedLifetimeSnapshot") : lifetime.index("private void clearState()")
    ]

    assert "public ManagedLifetimeSnapshot lifetime;" in functions
    assert "snap.lifetime = self.managedLifetime.isolate();" in functions
    assert "self.managedLifetime.restore(snap.lifetime);" in functions
    assert isolate.index("snapshot.unwindScopes.push(scope)") < isolate.index("self.clearState();")
    assert isolate.index("snapshot.frame = self.frame;") < isolate.index("self.frame = UnwindFrame();")
    assert restore.index("self.clearState();") < restore.index("self.unwindScopes.push(scope)")
    assert "self.frame = snapshot.frame;" in restore


def test_old_global_managed_and_cycle_query_apis_are_absent() -> None:
    source = "\n".join(path.read_text() for path in SELFHOST.rglob("*.btrc"))
    for obsolete in (
        "irManagedType(",
        "irManagedArcType(",
        "irManagedStringType(",
        "irManagedMutexType(",
        "irManagedRuntimeType(",
        "irManagedRuntimeCanCycle(",
        "genericCycleAppendRefs(",
        "bool genericInstanceNeedsVisitor(Analyzed",
        "cycleVisitorName(",
        "managedVisitorSymbol(",
        "validateCleanupSlots(",
    ):
        assert obsolete not in source


def test_aggregate_ordering_uses_bounded_owners_and_typed_plans() -> None:
    aggregate = _source("ir/lowering/Aggregates.btrc")
    ordering = _source("ir/lowering/ownership/Operands.btrc")
    boundary = _source("ir/lowering/ownership/Calls.btrc")
    releases = _source("ir/lowering/ownership/ManagedTypes.btrc")
    lowerer = _source("ir/lowering/Lowerer.btrc")
    release_slot = releases[releases.index("class ManagedReleaseSlot {") : releases.index("class ManagedTypeLowerer {")]

    assert "class OwnershipOperandEnvironment {" in ordering
    assert "private Map<string, Node> variableTypes;" in ordering
    assert "private Map<string, Node> typeParameters;" in ordering
    assert "class OwnershipOperandPlanner {" in ordering
    assert "private Analyzed analyzed;" in ordering
    assert "private OperatorSemantics operators;" in ordering
    assert "public bool requiresOrder(" in ordering
    assert "public bool hasEffect(" in ordering
    assert "public bool reorderInert(" in ordering
    assert "public Node requireType(" in ordering

    assert "class AggregateEvaluationPlan {" in aggregate
    assert "class AggregateOperandPlan {" in aggregate
    assert "private ManagedValueSemantics managedValues;" in aggregate
    assert "private OwnershipOperandPlanner operandPlanner;" in aggregate
    assert "public bool requiresOrder(" not in aggregate

    for obsolete_loose_behavior in (
        "ownershipExpressionHasEffect(",
        "ownershipExpressionReorderInert(",
        "ownershipRequireType(",
        "ownershipOperandCType(",
    ):
        assert obsolete_loose_behavior not in boundary
        assert obsolete_loose_behavior not in lowerer

    assert "class ManagedReleaseSlotPlan {" in releases
    assert "class ManagedReleaseSlotPlanner {" in releases
    assert "private OwnershipOperandPlanner operandPlanner;" in releases
    assert "operandPlanner" not in release_slot
    assert "resolvedExpressionType" not in release_slot
    assert "generator.aggregateValues" not in releases
    assert "self.operandPlanner.requiresOrder(" in releases
    assert "private ManagedReleaseSlotPlanner releaseSlots;" in releases
    assert "self.releaseSlots = ManagedReleaseSlotPlanner(" in releases
    assert "OwnershipOperandPlanner operandPlanner = OwnershipOperandPlanner(" in lowerer
    assert "AggregateValueLowerer aggregateValues = AggregateValueLowerer(" in lowerer
    assert "analyzed, managedValues, operandPlanner);" in lowerer
