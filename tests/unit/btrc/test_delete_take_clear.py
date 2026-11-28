"""Terminal-delete ownership transfer and topology contracts."""

from __future__ import annotations

from pathlib import Path

from tests.unit.btrc.dual_frontend_harness import compile_snippet_pair, strict_c11_matrix

FIXTURE = Path(__file__).with_name("fixtures") / "DeleteTakeClearRuntime.btrc"


def test_delete_takes_and_clears_before_throwing_destructor(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    compiled = compile_snippet_pair(
        semantic_btrcc,
        tmp_path,
        FIXTURE.read_text(),
        "delete-take-clear",
    )
    for artifact in compiled:
        generated = artifact[1].read_text()
        main = generated[generated.rindex("int main(") :]
        assert main.count("selectedIndex()") == 1
        owner = main.index("selectedIndex()")
        destroy = main.index("__btrc_arc_destroy_edge(", owner)
        assert owner < destroy
        assert "__btrc_arc_slot_access_" in main[destroy : destroy + 300]
        assert "__btrc_arc_destroy(" not in generated
        strict_c11_matrix(artifact, tmp_path, fatal_error="destructor failed")


def test_raw_pointer_delete_compiles_without_releasing_uninitialized_ir(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        int main() {
            int* raw = null;
            delete raw;
            return 0;
        }
    """
    compiled = compile_snippet_pair(
        semantic_btrcc,
        tmp_path,
        source,
        "delete-null-raw-pointer",
    )
    for artifact in compiled:
        strict_c11_matrix(artifact, tmp_path)
