"""Frozen runtime contracts for terminal ARC lifecycle state and draining."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.btrc.dual_frontend_harness import compile_snippet_pair, strict_c11_matrix
from tests.unit.btrc.runtime_ownership_harness import (
    require_sanitizers,
    sanitized_build_and_run,
)

FIXTURES = Path(__file__).with_name("fixtures")
RUNTIME_CASES = (
    "LifecycleCycleDependentsRuntime.btrc",
    "LifecycleThrowingOwnerRuntime.btrc",
    "LifecycleThrowingCycleRuntime.btrc",
    "LifecycleFifoErrorsRuntime.btrc",
    "LifecycleEmptyErrorRuntime.btrc",
    "LifecycleConstructorAbandonRuntime.btrc",
    "LifecycleSharedDeleteRuntime.btrc",
    "LifecycleResurrectionRuntime.btrc",
)
FATAL_ERRORS = {
    "LifecycleThrowingOwnerRuntime.btrc": "owner hook failure",
    "LifecycleThrowingCycleRuntime.btrc": "owner cycle failure",
    "LifecycleFifoErrorsRuntime.btrc": "first child failure",
    "LifecycleEmptyErrorRuntime.btrc": "",
    "LifecycleConstructorAbandonRuntime.btrc": "child teardown failure",
    "LifecycleResurrectionRuntime.btrc": "cannot retain destroying managed object",
}
SANITIZER_CASES = (
    "LifecycleCycleDependentsRuntime.btrc",
    "LifecycleThrowingOwnerRuntime.btrc",
    "LifecycleThrowingCycleRuntime.btrc",
    "LifecycleEmptyErrorRuntime.btrc",
    "LifecycleConstructorAbandonRuntime.btrc",
    "LifecycleResurrectionRuntime.btrc",
)


def _compile_case(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
) -> tuple[tuple[str, Path], ...]:
    fixture = FIXTURES / fixture_name
    return compile_snippet_pair(
        semantic_btrcc,
        tmp_path,
        fixture.read_text(),
        fixture.stem,
    )


@pytest.mark.parametrize("fixture_name", RUNTIME_CASES)
def test_arc_lifecycle_state_has_strict_dual_compiler_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
) -> None:
    for artifact in _compile_case(semantic_btrcc, tmp_path, fixture_name):
        strict_c11_matrix(artifact, tmp_path, fatal_error=FATAL_ERRORS.get(fixture_name))


@pytest.mark.parametrize("fixture_name", SANITIZER_CASES)
def test_arc_lifecycle_teardown_is_sanitizer_clean(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
) -> None:
    toolchain = require_sanitizers(tmp_path)
    for compiler_name, generated in _compile_case(
        semantic_btrcc,
        tmp_path,
        fixture_name,
    ):
        sanitized_build_and_run(
            generated,
            tmp_path / f"{compiler_name}-{Path(fixture_name).stem}-san",
            toolchain,
            fatal_error=FATAL_ERRORS.get(fixture_name),
        )
