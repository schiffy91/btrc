"""The LSP catalog's documentation strings and the two files that hold them.

``btrcdoc catalog`` writes ``src/devex/lsp/catalog/docs.toml`` from the
stdlib's ``///`` comments and ``src/language/builtins_docs.toml`` documents the
keywords, intrinsic functions and members the language defines without stdlib
source. The catalog generator reads both; a stdlib member neither names keeps
its own name as a placeholder, and a language built-in must be documented.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.compiler.codegen.builtins import (
    INTRINSIC_FUNCTIONS,
    INTRINSIC_TYPE_MEMBERS,
    BuiltinCatalogGenerationError,
    BuiltinCatalogGenerator,
    BuiltinCatalogRenderer,
    BuiltinCatalogSpec,
    BuiltinClassSpec,
    BuiltinMemberDocumentation,
    BuiltinMethodSpec,
)
from src.compiler.codegen.vocabulary import LanguageVocabulary
from src.devex.lsp.catalog import generated

REPO = Path(__file__).resolve().parents[3]
SPAN = ("length", "isEmpty", "isValid", "tryGet", "trySet")
KEYWORDS = LanguageVocabulary.load(REPO).keywords
LANGUAGE = BuiltinMemberDocumentation._read(
    REPO / BuiltinMemberDocumentation.INTRINSIC_PATH, BuiltinMemberDocumentation._LANGUAGE_SCHEMA, required=True
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _members(*rows: tuple[str, str, str]) -> str:
    return "schema-version = 1\n" + "".join(
        f'\n[[members]]\ntype = "{type_name}"\nname = "{name}"\ndoc = "{doc}"\n' for type_name, name, doc in rows
    )


def _language(*rows: tuple[str, str, str], keywords: dict[str, str] | None = None) -> str:
    """A schema-2 language file: keyword, function and member tables."""

    text = "schema-version = 2\n"
    text += "".join(f'\n[[keywords]]\nname = "{name}"\ndoc = "{doc}"\n' for name, doc in (keywords or {}).items())
    text += "".join(f'\n[[functions]]\nname = "{name}"\ndoc = "about {name}"\n' for name in INTRINSIC_FUNCTIONS)
    return text + "".join(
        f'\n[[members]]\ntype = "{type_name}"\nname = "{name}"\ndoc = "{doc}"\n' for type_name, name, doc in rows
    )


def _span_rows() -> list[tuple[str, str, str]]:
    return [("Span", name, f"about {name}") for name in SPAN]


def _documentation(stdlib: dict[tuple[str, str], str], members: dict | None = None) -> BuiltinMemberDocumentation:
    """The repository's language documentation beside the given stdlib strings."""

    return BuiltinMemberDocumentation(
        stdlib,
        LANGUAGE["members"] if members is None else members,
        {name: doc for (name,), doc in LANGUAGE["keywords"].items()},
        {name: doc for (name,), doc in LANGUAGE["functions"].items()},
    )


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
    assert {member.name: member.doc for member in generated.ATOMIC_MEMBERS}["load"] == (
        "Load with explicit C11 ordering"
    )
    assert {member.name: member.doc for member in generated.STRING_MEMBERS}["zfill"] == (
        "Left-pad with zeros (preserves sign)"
    )
    assert {member.name: member.doc for member in generated.MAP_MEMBERS}["forEach"] == (
        "Call fn(key, value) for each entry"
    )
    # The Python tables hold signatures only; every text is in the language file.
    assert all(len(row) == 4 for rows in INTRINSIC_TYPE_MEMBERS.values() for row in rows)


def test_every_keyword_and_intrinsic_function_is_documented_with_its_role() -> None:
    keywords = {keyword.name: keyword for keyword in generated.KEYWORDS}

    assert set(keywords) == {word.text for word in KEYWORDS}
    assert keywords["int"].role == "type" and keywords["if"].role == "control"
    assert keywords["var"].doc == "Declares a variable whose type is inferred from its initializer."
    assert all(keyword.doc and keyword.doc != keyword.name for keyword in keywords.values())
    functions = {function.name: function for function in generated.BUILTIN_FUNCTIONS}
    assert set(functions) == set(INTRINSIC_FUNCTIONS)
    assert functions["print"].kind == "function" and functions["print"].params == (("string", "message"),)
    assert functions["print"].doc == "Writes the message and a newline to standard output."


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
    # methods `>`. The stdlib additions merged beside them add 14 undocumented
    # static members of Bits, Parallel, TOMLDocument and TOMLKeys.
    assert len(placeholders) == 124


def test_a_member_neither_file_names_keeps_its_name() -> None:
    documentation = _documentation({("Box", "size"): "How many it holds."})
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

    rendered = BuiltinCatalogRenderer(documentation, KEYWORDS).render(catalog)

    assert documentation.member("Box", "size") == "How many it holds."
    assert documentation.member("Box", "clear") == "clear"
    assert 'BuiltinMemberSpec("size", "int", "method", (), "How many it holds."),' in rendered
    assert 'BuiltinMemberSpec("clear", "void", "method", (), "clear"),' in rendered


def test_the_two_files_are_read_from_the_repository(tmp_path: Path) -> None:
    _write(tmp_path / BuiltinMemberDocumentation.STDLIB_PATH, _members(("Box", "size", 'Says \\"hi\\".')))
    _write(
        tmp_path / BuiltinMemberDocumentation.INTRINSIC_PATH,
        _language(*_span_rows(), keywords={"while": "Loops."}),
    )

    documentation = BuiltinMemberDocumentation.load(tmp_path)

    assert documentation.member("Box", "size") == 'Says "hi".'
    assert documentation.intrinsic("Span", "length") == "about length"
    assert documentation.keyword("while") == "Loops."
    assert documentation.function("print") == "about print"


def test_the_generated_strings_file_may_be_absent_but_the_language_file_may_not(tmp_path: Path) -> None:
    with pytest.raises(BuiltinCatalogGenerationError, match="cannot read member documentation"):
        BuiltinMemberDocumentation.load(tmp_path)
    _write(tmp_path / BuiltinMemberDocumentation.INTRINSIC_PATH, _language(*_span_rows()))

    assert BuiltinMemberDocumentation.load(tmp_path).member("Box", "size") == "size"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("schema-version = 1\n", "schema-version = 2"),
        ('schema-version = 2\nextra = "x"\n', "schema-version = 2"),
        ('schema-version = 2\n\n[[members]]\ntype = "Span"\nname = "length"\n', "type, name and doc"),
        ('schema-version = 2\n\n[[keywords]]\nname = "if"\n', "name and doc"),
        (_language(("Span", "length", "a"), ("Span", "length", "b")), "documented twice"),
        (_language(("Span", "length", " ")), "no text"),
        ("schema-version = [\n", "cannot read member documentation"),
    ],
)
def test_a_malformed_documentation_file_is_refused(tmp_path: Path, text: str, message: str) -> None:
    _write(tmp_path / BuiltinMemberDocumentation.INTRINSIC_PATH, text)

    with pytest.raises(BuiltinCatalogGenerationError, match=message):
        BuiltinMemberDocumentation.load(tmp_path)


def test_the_language_file_documents_exactly_the_built_ins_that_ask_for_it() -> None:
    empty = BuiltinCatalogSpec(collections=(), static_classes=())
    missing = {key: text for key, text in LANGUAGE["members"].items() if key != ("Span", "trySet")}
    extra = LANGUAGE["members"] | {("Vector", "push"): "Appends a value."}

    with pytest.raises(BuiltinCatalogGenerationError, match=r"does not document the intrinsic member Span\.trySet"):
        BuiltinCatalogRenderer(_documentation({}, missing), KEYWORDS).render(empty)
    with pytest.raises(BuiltinCatalogGenerationError, match=r"documents Vector\.push: not a built-in"):
        BuiltinCatalogRenderer(_documentation({}, extra), KEYWORDS).render(empty)


def test_every_grammar_keyword_must_be_documented_and_no_other() -> None:
    empty = BuiltinCatalogSpec(collections=(), static_classes=())
    keywords = KEYWORDS

    assert 'KeywordSpec("while", "control",' in BuiltinCatalogRenderer(_documentation({}), keywords).render(empty)
    with pytest.raises(
        BuiltinCatalogGenerationError, match=r"documents keyword abstract, .*keyword while: not a built-in"
    ):
        BuiltinCatalogRenderer(_documentation({}), ()).render(empty)
    undocumented = BuiltinMemberDocumentation({}, LANGUAGE["members"], {}, {"print": "x"})
    with pytest.raises(BuiltinCatalogGenerationError, match="does not document the keyword abstract"):
        BuiltinCatalogRenderer(undocumented, keywords).render(empty)
