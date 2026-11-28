"""Hover, completion and signature help from /// and //! documentation."""

import ast
from pathlib import Path

from lsprotocol import types as lsp

from src.compiler.python.syntax.grammar import GrammarRepository
from src.devex.lsp.catalog.builtins import BuiltinCatalog
from src.devex.lsp.catalog.generated import KEYWORDS, OPERATORS
from src.devex.lsp.workspace.cache import FileUnitCacheCodec
from src.devex.lsp.workspace.documentation import DocBlock, PlatformNote
from src.devex.lsp.workspace.units import FileUnit
from tests.unit.lsp.lsphelp import (
    analyze,
    get_completions,
    get_hover_info,
    get_signature_help,
    hover_text,
    pos_of,
)

REPO = Path(__file__).resolve().parents[3]

DOCUMENTED = """\
//! Geometry helpers.
//!
//! @platform web unsupported Nothing here runs in a browser yet.

/// Adds two numbers.
///
/// Both may be negative.
///
/// @param a the first addend
/// @param b the second addend
/// @returns the sum
/// @throws never
int add(int a, int b) { return a + b; }

/// A point on the plane.
///
/// @platform windows partial Coordinates are rounded to whole pixels.
class Point {
    /// The horizontal coordinate.
    public int x;

    public Point(int x) { self.x = x; }

    /// Moves the point right.
    ///
    /// @param by how far to move
    /// @platform android unsupported Not on Android.
    public void shift(int by) { self.x = self.x + by; }

    public int plain() { return self.x; }
}

int main() {
    Point p = Point(1);
    p.shift(add(1, 2));
    int v = p.x;
    return p.plain() + v;
}
"""


def _hover(source, needle, occurrence=1, offset=0):
    return hover_text(get_hover_info(analyze(source), pos_of(source, needle, occurrence, offset)))


def _value(documentation):
    return getattr(documentation, "value", documentation) or ""


def test_a_block_splits_into_description_and_tags():
    block = DocBlock.parse(
        "Reads a file.\n\nThe whole file.\n\n@param path where it is\n  on disk\n@returns its text\n"
        "@throws when it cannot be read\n@platform windows partial Paths use\nbackslashes.\n@see Path\n"
        '@platform plan9 full ignored\n@example Reading\n    string text = read("a");'
    )

    assert block.summary == "Reads a file."
    assert block.description == "Reads a file.\n\nThe whole file."
    assert block.params == (("path", "where it is on disk"),)
    assert block.returns == "its text"
    assert block.throws == ("when it cannot be read",)
    assert block.platforms == (PlatformNote("windows", "partial", "Paths use backslashes."),)
    assert block.see == ("Path",)
    assert block.examples == (("Reading", 'string text = read("a");'),)


def test_a_fenced_example_keeps_its_code_and_hides_tag_lines():
    block = DocBlock.parse("Runs.\n\n@example\n```btrc\n@param not a tag\nint x = 1;\n```")

    assert block.params == ()
    assert block.examples == (("", "@param not a tag\nint x = 1;"),)


def test_markdown_lists_tags_and_caveats():
    block = DocBlock.parse("Adds.\n\n@param a first\n@returns the sum")
    text = block.markdown((PlatformNote("web", "unsupported", "No web target."),))

    assert text.startswith("Adds.")
    assert "**Parameters**\n- `a`: first" in text
    assert "**Returns** the sum" in text
    assert "**Platforms**\n- Web: unsupported. No web target." in text


def test_hover_on_a_function_shows_its_documentation():
    text = _hover(DOCUMENTED, "add(1, 2)")

    assert "int add(int a, int b)" in text
    assert "Adds two numbers." in text and "Both may be negative." in text
    assert "- `a`: the first addend" in text
    assert "**Returns** the sum" in text
    # The module's annotation is in force on everything it declares.
    assert "- Web: unsupported. Nothing here runs in a browser yet." in text


def test_hover_on_a_class_shows_its_documentation_and_caveats():
    text = _hover(DOCUMENTED, "Point p", offset=1)

    assert "class Point" in text
    assert "A point on the plane." in text
    assert "- Windows: partial. Coordinates are rounded to whole pixels." in text


def test_a_member_inherits_the_caveats_of_its_type_and_module():
    text = _hover(DOCUMENTED, "p.shift", offset=2)

    assert "Moves the point right." in text
    assert "Method of `Point`" in text
    assert "- Windows: partial. Coordinates are rounded to whole pixels." in text
    assert "- Android: unsupported. Not on Android." in text
    assert "- Web: unsupported." in text


def test_an_undocumented_member_still_shows_the_caveats_in_force():
    text = _hover(DOCUMENTED, "p.plain", offset=2)

    assert "Method of `Point`" in text
    assert "- Windows: partial." in text and "Android" not in text


def test_hover_on_a_field_shows_its_documentation():
    assert "The horizontal coordinate." in _hover(DOCUMENTED, "p.x;", offset=2)


def test_stdlib_hover_reads_the_stdlib_sources():
    source = "import Library.System.Platform;\nint main() { return Platform.uid(); }\n"
    text = _hover(source, "Platform.uid", offset=9)

    assert "The real user id of the process." in text
    assert "**Returns** the id of the user who started the process" in text
    assert "- Windows: partial. Always 0: Windows has no POSIX user ids." in text
    # Package.btrc's annotation reaches every module of the package.
    assert "- Web: unsupported. A browser gives a program no process id" in text


def test_member_completions_carry_the_documentation():
    source = DOCUMENTED.replace("    p.shift(add(1, 2));\n", "    p.\n")
    result = analyze(DOCUMENTED)
    position = pos_of(DOCUMENTED, "p.shift", offset=2)
    items = {item.label: item for item in get_completions(result.with_live_source(source), position)}

    assert "Moves the point right." in _value(items["shift"].documentation)
    assert "Method of Point" in _value(items["shift"].documentation)
    assert "The horizontal coordinate." in _value(items["x"].documentation)
    assert _value(items["plain"].documentation).endswith("Method of Point")


def test_signature_help_documents_the_callee_and_its_parameters():
    source = DOCUMENTED
    help_ = get_signature_help(analyze(source), pos_of(source, "add(1, 2)", offset=4))
    signature = help_.signatures[0]

    assert "Adds two numbers." in _value(signature.documentation)
    assert [parameter.documentation for parameter in signature.parameters] == [
        "the first addend",
        "the second addend",
    ]
    method = get_signature_help(analyze(source), pos_of(source, "shift(add", offset=6)).signatures[0]
    assert "Moves the point right." in _value(method.documentation)
    assert method.parameters[0].documentation == "how far to move"


def test_keywords_and_built_in_functions_take_their_catalog_text():
    source = 'int main() { while (false) { print("x"); } return 0; }\n'

    assert "Runs its body for as long as the condition is true." in _hover(source, "while")
    printed = _hover(source, "print")
    assert "void print(string message)" in printed
    assert "Writes the message and a newline to standard output." in printed
    signature = get_signature_help(analyze(source), pos_of(source, 'print("', offset=6)).signatures[0]
    assert "Writes the message and a newline" in _value(signature.documentation)


def test_completion_offers_every_keyword_once_with_its_text():
    items = get_completions(analyze("int main() { return 0; }\n"), lsp.Position(line=0, character=13))
    by_label = {}
    for item in items:
        if item.kind in (lsp.CompletionItemKind.Keyword, lsp.CompletionItemKind.Class):
            by_label.setdefault(item.label, []).append(item)

    for keyword in KEYWORDS:
        assert len(by_label[keyword.name]) == 1, keyword.name
        assert by_label[keyword.name][0].detail == keyword.doc
    assert by_label["int"][0].kind == lsp.CompletionItemKind.Class
    assert by_label["while"][0].kind == lsp.CompletionItemKind.Keyword


def test_the_unit_cache_keeps_doc_comments():
    unit = FileUnit.parse("/probe/Doc.btrc", DOCUMENTED)
    codec = FileUnitCacheCodec()

    restored = codec.decode(codec.encode(unit), "/probe/Doc.btrc", unit.content_hash)

    assert restored is not None
    assert [block.text for block in restored.doc_comments] == [block.text for block in unit.doc_comments]
    function = next(node for node in restored.decls if getattr(node, "name", "") == "add")
    assert restored.documentation().entry(function)[0].summary == "Adds two numbers."


def test_the_features_hold_no_keyword_or_type_tables():
    """Keyword text and roles come from the generated catalog (AGENTS.md Hard Rule 3)."""

    for relative in ("hover.py", "completion.py", "code_actions.py", "semantic_tokens.py", "navigation.py"):
        tree = ast.parse((REPO / "src/devex/lsp/features" / relative).read_text(encoding="utf-8"))
        names = {
            target.id
            for node in tree.body
            if isinstance(node, (ast.Assign, ast.AnnAssign))
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            if isinstance(target, ast.Name)
        }
        assert not names & {"_KEYWORD_DOCS", "_PRIMITIVE_TYPES", "_PRIMITIVE_NAMES", "_ASSIGN_OPS", "_ACCESS_VALUES"}


def test_operator_and_type_sets_come_from_the_grammar():
    catalog = BuiltinCatalog()
    operators = set().union(*(catalog.operators(role) for role in {role for _operator, role in OPERATORS}))

    assert operators == set(GrammarRepository.canonical().load().operators)
    assert catalog.operators("accessor") == {".", "?.", "->"}
    assert {"=", "+=", "<<="} <= catalog.operators("assignment") and "==" not in catalog.operators("assignment")
    assert {"int", "string", "void", "unsigned"} <= catalog.type_keywords
    assert "struct" not in catalog.type_keywords


def test_a_package_block_is_read_once_per_analysis(tmp_path):
    from src.devex.lsp.workspace.documentation import PackageDocumentation

    (tmp_path / "btrc.toml").write_text("")
    (tmp_path / "Package.btrc").write_text("//! The package.\n//!\n//! @platform ios partial Not on iPad.\n")
    nested = tmp_path / "Sub"
    nested.mkdir()
    reads = []

    def read_unit(path):
        reads.append(path)
        return FileUnit.parse(path, Path(path).read_text())

    packages = PackageDocumentation(read_unit)
    first = packages(str(nested / "A.btrc"))
    second = packages(str(tmp_path / "B.btrc"))

    assert first is second
    assert first.platform("ios") == PlatformNote("ios", "partial", "Not on iPad.")
    assert reads == [str(tmp_path / "Package.btrc")]
    assert PackageDocumentation(read_unit)("/") is None
