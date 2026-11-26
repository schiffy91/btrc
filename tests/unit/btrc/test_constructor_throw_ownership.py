"""Runtime ownership parity for constructors that throw during init."""

from pathlib import Path

from tests.unit.btrc.runtime_ownership_harness import (
    compile_reference_source,
    require_sanitizers,
    sanitized_build_and_run,
)
from tests.unit.btrc.selfhost_snippet_harness import REPO, compile_source, strict_build_and_run

FIXTURE = REPO / "tests/unit/btrc/fixtures/ConstructorThrowOwnershipRuntime.btrc"


def _compile_both(semantic_btrcc: Path, tmp_path: Path):
    source = FIXTURE.read_text()
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, source)
    reference, reference_source = compile_reference_source(tmp_path, source, "constructor-throw")
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    return selfhost_source, reference_source


def test_throwing_constructors_release_partial_objects(semantic_btrcc: Path, tmp_path: Path) -> None:
    selfhost_source, reference_source = _compile_both(semantic_btrcc, tmp_path)
    strict_build_and_run(selfhost_source, tmp_path / "selfhost-constructor-throw")
    strict_build_and_run(reference_source, tmp_path / "reference-constructor-throw")


def test_throwing_constructor_ownership_is_sanitizer_clean(semantic_btrcc: Path, tmp_path: Path) -> None:
    require_sanitizers(tmp_path)
    selfhost_source, reference_source = _compile_both(semantic_btrcc, tmp_path)
    sanitized_build_and_run(selfhost_source, tmp_path / "selfhost-constructor-throw-san")
    sanitized_build_and_run(reference_source, tmp_path / "reference-constructor-throw-san")
