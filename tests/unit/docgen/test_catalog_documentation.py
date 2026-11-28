"""The LSP catalog's documentation strings and the two files that hold them.

``btrcdoc catalog`` writes ``src/devex/lsp/catalog/docs.toml`` from the
stdlib's ``///`` comments and ``src/language/builtins_docs.toml`` documents the
members the language defines without stdlib source. The catalog generator
reads both; a member neither names keeps its own name as a placeholder.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.compiler.codegen.builtins import (
    INTRINSIC_TYPE_MEMBERS,
    BuiltinCatalogGenerationError,
    BuiltinCatalogGenerator,
    BuiltinCatalogRenderer,
    BuiltinCatalogSpec,
    BuiltinClassSpec,
    BuiltinMemberDocumentation,
    BuiltinMethodSpec,
)
from src.devex.lsp.catalog import generated

REPO = Path(__file__).resolve().parents[3]
SPAN = ("length", "isEmpty", "isValid", "tryGet", "trySet")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _members(*rows: tuple[str, str, str]) -> str:
    return "schema-version = 1\n" + "".join(
        f'\n[[members]]\ntype = "{type_name}"\nname = "{name}"\ndoc = "{doc}"\n' for type_name, name, doc in rows
    )


def _span_rows() -> list[tuple[str, str, str]]:
    return [("Span", name, f"about {name}") for name in SPAN]


def _span_text() -> dict[tuple[str, str], str]:
    return {("Span", name): f"about {name}" for name in SPAN}


def test_the_committed_catalog_is_generated_from_both_documentation_files() -> None:
    artifact = BuiltinCatalogGenerator(REPO).artifacts()[0]

    assert artifact.content.decode("utf-8") == (REPO / artifact.path).read_text(encoding="utf-8")


def test_a_documented_stdlib_member_carries_its_comment_summary() -> None:
    members = dict(generated.STDLIB_STATIC_METHODS)["Platform"]

    assert {member.name: member.doc for member in members}["isRoot"] == (
        "Whether the process runs with POSIX root privileges."
    )
    assert all(member.doc != member.name for member in members)


def test_intrinsic_members_take_their_text_from_the_language_file() -> None:
    assert {member.name: member.doc for member in generated.SPAN_MEMBERS} == {
        "length": "Borrowed element count",
        "isEmpty": "Whether the borrowed extent is empty",
        "isValid": "Whether pointer and extent form a valid view",
        "tryGet": "Copy an in-range element without changing output on failure",
        "trySet": "Replace an in-range element",
    }
    assert all(documentation == "" for _n, _r, _k, _p, documentation in INTRINSIC_TYPE_MEMBERS["Span"])


def test_the_placeholders_left_are_the_members_still_to_document() -> None:
    source = (REPO / "src/devex/lsp/catalog/generated.py").read_text(encoding="utf-8")
    rows = re.findall(r'BuiltinMemberSpec\("(\w+)", [^\n]*?(?:, "|doc=")([^"\n]*)"\),\n', source)
    placeholders = [name for name, doc in rows if doc == name]

    # 871 members echoed their own name before System/Platform was documented,
    # 847 before Core was, 577 before Crypto, 495 before Hardware and 475
    # before Testing. The stdlib fix pass's six new System members made it 479
    # before the rest of System was documented, 301 before Net, 237 before
    # Media and 158 before Interop. The 110 left are UI members and
    # Vector.mapTo, whose summary btrcdoc misses because it names generic
    # methods `>`.
    assert len(placeholders) == 110


def test_a_member_neither_file_names_keeps_its_name() -> None:
    documentation = BuiltinMemberDocumentation({("Box", "size"): "How many it holds."}, _span_text())
    catalog = BuiltinCatalogSpec(
        collections=(),
        static_classes=(
            BuiltinClassSpec(
                "Box",
                (),
                (BuiltinMethodSpec("size", "int", (), True), BuiltinMethodSpec("clear", "void", (), True)),
            ),
        ),
    )

    rendered = BuiltinCatalogRenderer(documentation).render(catalog)

    assert documentation.member("Box", "size") == "How many it holds."
    assert documentation.member("Box", "clear") == "clear"
    assert 'BuiltinMemberSpec("size", "int", "method", (), "How many it holds."),' in rendered
    assert 'BuiltinMemberSpec("clear", "void", "method", (), "clear"),' in rendered


def test_the_two_files_are_read_from_the_repository(tmp_path: Path) -> None:
    _write(tmp_path / BuiltinMemberDocumentation.STDLIB_PATH, _members(("Box", "size", 'Says \\"hi\\".')))
    _write(tmp_path / BuiltinMemberDocumentation.INTRINSIC_PATH, _members(*_span_rows()))

    documentation = BuiltinMemberDocumentation.load(tmp_path)

    assert documentation.member("Box", "size") == 'Says "hi".'
    assert documentation.intrinsic("Span", "length") == "about length"


def test_the_generated_strings_file_may_be_absent_but_the_language_file_may_not(tmp_path: Path) -> None:
    with pytest.raises(BuiltinCatalogGenerationError, match="cannot read member documentation"):
        BuiltinMemberDocumentation.load(tmp_path)
    _write(tmp_path / BuiltinMemberDocumentation.INTRINSIC_PATH, _members(*_span_rows()))

    assert BuiltinMemberDocumentation.load(tmp_path).member("Box", "size") == "size"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("schema-version = 2\n", "schema-version = 1"),
        ('schema-version = 1\nextra = "x"\n', "schema-version = 1"),
        ('schema-version = 1\n\n[[members]]\ntype = "Span"\nname = "length"\n', "type, name and doc"),
        (_members(("Span", "length", "a"), ("Span", "length", "b")), "documented twice"),
        (_members(("Span", "length", " ")), "no text"),
        ("schema-version = [\n", "cannot read member documentation"),
    ],
)
def test_a_malformed_documentation_file_is_refused(tmp_path: Path, text: str, message: str) -> None:
    _write(tmp_path / BuiltinMemberDocumentation.INTRINSIC_PATH, text)

    with pytest.raises(BuiltinCatalogGenerationError, match=message):
        BuiltinMemberDocumentation.load(tmp_path)


def test_the_language_file_documents_exactly_the_intrinsics_that_ask_for_it() -> None:
    empty = BuiltinCatalogSpec(collections=(), static_classes=())
    missing = {key: text for key, text in _span_text().items() if key != ("Span", "trySet")}
    extra = _span_text() | {("Vector", "push"): "Appends a value."}

    with pytest.raises(BuiltinCatalogGenerationError, match=r"does not document the intrinsic member Span\.trySet"):
        BuiltinCatalogRenderer(BuiltinMemberDocumentation({}, missing)).render(empty)
    with pytest.raises(BuiltinCatalogGenerationError, match=r"documents Vector\.push: not an intrinsic member"):
        BuiltinCatalogRenderer(BuiltinMemberDocumentation({}, extra)).render(empty)
