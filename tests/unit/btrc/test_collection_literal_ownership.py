"""Runtime ownership parity for managed values stored by literals."""

from __future__ import annotations

from pathlib import Path

from tests.unit.btrc.runtime_ownership_harness import (
    require_sanitizers,
    sanitized_build_and_run,
)
from tests.unit.btrc.selfhost_snippet_harness import (
    REPO,
    compile_reference_source,
    compile_source,
    strict_build_and_run,
)

FIXTURE = REPO / "tests/unit/btrc/fixtures/CollectionLiteralOwnershipRuntime.btrc"


def _compile_both(semantic_btrcc: Path, tmp_path: Path):
    source = FIXTURE.read_text()
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, source, no_stdlib=False)
    reference, reference_source = compile_reference_source(tmp_path, source, no_stdlib=False)
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    return selfhost_source, reference_source


def test_collection_literals_consume_fresh_managed_values(semantic_btrcc: Path, tmp_path: Path) -> None:
    selfhost_source, reference_source = _compile_both(semantic_btrcc, tmp_path)
    strict_build_and_run(selfhost_source, tmp_path / "selfhost-collection-literals")
    strict_build_and_run(reference_source, tmp_path / "reference-collection-literals")


def test_collection_literal_ownership_is_sanitizer_clean(semantic_btrcc: Path, tmp_path: Path) -> None:
    require_sanitizers(tmp_path)
    selfhost_source, reference_source = _compile_both(semantic_btrcc, tmp_path)
    sanitized_build_and_run(selfhost_source, tmp_path / "selfhost-collection-literals-san")
    sanitized_build_and_run(reference_source, tmp_path / "reference-collection-literals-san")
