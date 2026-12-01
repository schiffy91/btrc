"""Managed ownership across exception unwinds that cross C function frames."""

import re
from pathlib import Path

from tests.unit.btrc.runtime_ownership_harness import (
    compile_reference_source,
    require_sanitizers,
    sanitized_build_and_run,
)
from tests.unit.btrc.selfhost_snippet_harness import REPO, compile_source, strict_build_and_run

FIXTURE = REPO / "tests/unit/btrc/fixtures/ExceptionCrossFunctionCleanupRuntime.btrc"


def _compile_both(semantic_btrcc: Path, tmp_path: Path):
    source = FIXTURE.read_text()
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, source)
    reference, reference_source = compile_reference_source(tmp_path, source, "exception-cross-function-cleanup")
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    for generated in (selfhost_source, reference_source):
        emitted = generated.read_text()
        start = emitted.index("directThrowLeaf(void) {")
        leaf = emitted[start : emitted.index("\n}", start)]
        raise_at = leaf.index('__btrc_error_raise("direct leaf")')
        jump = re.search(r"goto (__btrc_unwind_\d+);", leaf[raise_at:])
        assert jump is not None
        inner = leaf[raise_at : raise_at + jump.start()]
        outer = leaf[leaf.index(jump[1] + ":") :]
        for cleanup, slot in ((inner, "nested"), (outer, "outer")):
            release = re.search(rf"struct Token\* (\w+) = {slot};", cleanup)
            assert release is not None
            release_call = re.search(
                rf"__btrc_arc_release_(?:acyclic(?:_local)?|stack)\({re.escape(release[1])},",
                cleanup,
            )
            assert release_call is not None
            assert cleanup.index(f"{slot} = NULL;") < release_call.start()
    return selfhost_source, reference_source


def test_cross_function_exception_cleanup_is_exact_once(semantic_btrcc: Path, tmp_path: Path) -> None:
    selfhost_source, reference_source = _compile_both(semantic_btrcc, tmp_path)
    strict_build_and_run(selfhost_source, tmp_path / "selfhost-cross-function-cleanup")
    strict_build_and_run(reference_source, tmp_path / "reference-cross-function-cleanup")


def test_cross_function_exception_cleanup_is_sanitizer_clean(semantic_btrcc: Path, tmp_path: Path) -> None:
    require_sanitizers(tmp_path)
    selfhost_source, reference_source = _compile_both(semantic_btrcc, tmp_path)
    sanitized_build_and_run(
        selfhost_source,
        tmp_path / "selfhost-cross-function-cleanup-san",
    )
    sanitized_build_and_run(
        reference_source,
        tmp_path / "reference-cross-function-cleanup-san",
    )
