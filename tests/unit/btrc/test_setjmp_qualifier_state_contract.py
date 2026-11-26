"""Structural ownership contract for selfhost setjmp analysis and safety."""

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ANALYSIS = REPO / "src/compiler/btrc/ir/optimization/setjmp/Analysis.btrc"
SAFETY = REPO / "src/compiler/btrc/ir/optimization/setjmp/Safety.btrc"

_TOP_LEVEL_MUTABLE_DECLARATION = re.compile(
    r"^(?!\s)(?!import\b)(?!typedef\b)"
    r"[A-Za-z_][A-Za-z0-9_<>,? *]*\s+"
    r"[A-Za-z_][A-Za-z0-9_]*\s*(?:=[^;]*)?;$",
    re.MULTILINE,
)
_TOP_LEVEL_BEHAVIOR = re.compile(
    r"^(?!\s)[A-Za-z_][A-Za-z0-9_<>,? *]*\s+"
    r"[A-Za-z_][A-Za-z0-9_]*\s*\(",
    re.MULTILINE,
)


def test_setjmp_qualifier_validation_has_no_mutable_ambient_state() -> None:
    source = SAFETY.read_text()

    assert "setjmpQualifierGlobals" not in source
    assert "setjmpVisibleGlobal" not in source
    assert _TOP_LEVEL_MUTABLE_DECLARATION.findall(source) == []


def test_setjmp_effect_analysis_has_one_retained_owner() -> None:
    source = ANALYSIS.read_text()

    assert "class SetjmpEffectAnalysis {" in source
    assert "private IRModule module;" in source
    assert "public Map<string, SetjmpCallEffects> analyze(IRModule module, Map<string, bool> roots)" in source
    assert _TOP_LEVEL_BEHAVIOR.findall(source) == []


def test_setjmp_safety_has_one_explicit_module_operation() -> None:
    source = SAFETY.read_text()
    apply = source[source.index("public void apply(IRModule module)") :]

    assert "class SetjmpSafetyPlanner {" in source
    assert "private void validateGlobals(IRModule module)" in source
    assert "private void validateFunction(IRFunction definition)" in source
    assert _TOP_LEVEL_BEHAVIOR.findall(source) == []

    assert apply.count("self.validateGlobals(module);") == 1
    assert apply.count("self.effectAnalysis.analyze(module, roots)") == 1
    assert apply.count("self.validateFunction(definition);") == 1
    assert apply.index("self.validateGlobals(module);") < apply.index("bool hasSetjmp")
    assert apply.index("self.effectAnalysis.analyze(module, roots)") < apply.index("self.scanBlock(")
    assert apply.index("self.scanBlock(") < apply.index("self.validateFunction(")


def test_retained_flow_roots_preserve_all_summaries_across_incremental_rounds(selfhost_driver) -> None:
    driver = REPO / "tests/unit/btrc/fixtures/SetjmpFlowRootsDriver.btrc"
    result = subprocess.run([str(selfhost_driver(driver))], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


def test_setjmp_flow_fixture_analyzes_without_building():
    from src.compiler.python.application.pipeline import CompilationPipeline
    from src.compiler.python.application.results import CompilerOptions

    source = REPO / "tests/unit/btrc/fixtures/SetjmpFlowRootsDriver.btrc"
    pipeline = CompilationPipeline()
    options = CompilerOptions(use_cache=False, use_ast_cache=False)
    resolved = pipeline.resolve(source.read_text(), str(source), options)
    parsed = pipeline.parse(resolved, str(source), options)
    analyzed = pipeline.analyze(parsed.program, prune_stdlib=True)
    assert analyzed.errors == []
