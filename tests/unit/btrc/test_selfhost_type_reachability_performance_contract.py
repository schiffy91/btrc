"""Correctness and complexity contracts for self-hosted type reachability."""

from pathlib import Path

from tests.unit.btrc.selfhost_snippet_harness import compile_source

REPO = Path(__file__).resolve().parents[3]
SELFHOST = REPO / "src/compiler/btrc"


def test_type_reachability_scans_each_type_field_once() -> None:
    source = (SELFHOST / "ir/optimization/Optimizer.btrc").read_text().expandtabs(4)
    scanner_start = source.index("private void scanTextForKnownNames(")
    scanner_end = source.index("\n    }\n", scanner_start)
    scanner = source[scanner_start:scanner_end]
    cached_start = source.index("private void scanTypeCached(")
    cached_end = source.index("\n    }\n", cached_start)
    cached = source[cached_start:cached_end]
    collector_start = source.index("private void collectTypeAndEnumRefsNode(")
    collector_end = source.index("\n    }\n\n    private void collectStructRefsNode(", collector_start)
    collector = source[collector_start:collector_end]
    struct_start = collector_end
    struct_end = source.index("\n    }\n", source.index("private void collectStructRefsNode(", struct_start))
    struct_collector = source[struct_start:struct_end]

    assert "while (index < length)" in scanner
    assert "names.has(identifier)" in scanner
    assert "names.keys()" not in scanner
    # Each distinct type text is scanned once per pass, however many nodes spell it.
    assert "if (text.isEmpty() || scanned.has(text)) { return; }" in cached
    assert "scanned.put(text, true);" in cached
    assert "self.scanTextForKnownNames(text, names, out);" in cached
    for field in (
        "((IRDeclarationPayload)cur.payload).cType",
        "((IRConversionPayload)cur.payload).targetType",
        "nat.targetType",
    ):
        assert collector.count(f"self.scanTypeCached({field}, typeNames, types, scannedTypes);") == 1
    assert "scanTextForKnownNames" not in collector
    assert "cur.text" not in collector
    assert ".callee" not in collector
    assert "self.collectTypeAndEnumRefsNode(root, names, empty, out, empty, scanned);" in struct_collector


def test_literal_type_name_does_not_root_an_unreferenced_struct(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        struct DeadType { int value; };
        int main() {
            return "DeadType"[0] == 'D' ? 0 : 1;
        }
    """
    result, generated = compile_source(semantic_btrcc, tmp_path, source)

    assert result.returncode == 0, result.stderr
    emitted = generated.read_text()
    assert "typedef struct DeadType" not in emitted
    assert "struct DeadType {" not in emitted
