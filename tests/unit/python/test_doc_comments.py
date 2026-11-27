"""Documentation comments in the reference compiler: lexer, parser, renderer and emitted C.

The rules are docs/design/doc-comments.md: the lexer records ``///`` and
``//!`` blocks beside the token stream, the parser binds each ``///`` block to
the declaration whose first token it precedes and stores every block in
``Program.doc_comments``, and nothing after the parser reads them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.codec import AstCanonicalRenderer
from src.compiler.python.syntax.grammar import EbnfGrammarParser
from src.compiler.python.syntax.tokens import TokenKind
from tests.unit.python.reference_pipeline import emit_c

REPO = Path(__file__).resolve().parents[3]
CORPUS_PROGRAM = REPO / "tests/corpus/basics/DocComments.btrc"


def _blocks(source: str) -> list[tuple[TokenKind, str, int, int]]:
    lexer = Lexer(source)
    lexer.tokenize()
    return [(block.type, block.value, block.line, block.col) for block in lexer.doc_comments]


def _program(source: str):
    lexer = Lexer(source)
    return Parser(lexer.tokenize(), lexer.doc_comments).parse()


def _targets(source: str) -> list[tuple[str, int, int]]:
    return [(block.text, block.target_line, block.target_col) for block in _program(source).doc_comments]


class TestLexer:
    def test_a_doc_block_never_enters_the_token_stream(self):
        with_docs = Lexer("/// doc\n//! module\nint x;").tokenize()
        without = Lexer("// doc\n// module\nint x;").tokenize()
        assert [(token.type, token.value, token.line, token.col) for token in with_docs] == [
            (token.type, token.value, token.line, token.col) for token in without
        ]

    def test_three_slashes_document_and_bang_documents_the_module(self):
        assert _blocks("/// decl\n//! module\nint x;") == [
            (TokenKind.DOC_COMMENT, "decl", 1, 1),
            (TokenKind.MODULE_DOC_COMMENT, "module", 2, 1),
        ]

    @pytest.mark.parametrize("comment", ["// plain", "//// rule", "///// rule", "/* /// block */", '"/// string";'])
    def test_other_comments_and_literals_are_not_documentation(self, comment):
        assert _blocks(comment + "\nint x;") == []

    def test_text_drops_one_leading_space_and_all_trailing_whitespace(self):
        assert _blocks("///  two spaces \t\r\n///tight\n///\n/// \nint x;") == [
            (TokenKind.DOC_COMMENT, " two spaces\ntight\n\n", 1, 1)
        ]

    def test_lines_between_two_tokens_form_one_block_per_kind(self):
        source = "/// a\n\n// ordinary\n//! m1\n/// b\n//! m2\nint x; /// c\n/// d\nint y;"
        assert _blocks(source) == [
            (TokenKind.DOC_COMMENT, "a\nb", 1, 1),
            (TokenKind.MODULE_DOC_COMMENT, "m1\nm2", 4, 1),
            (TokenKind.DOC_COMMENT, "c\nd", 7, 8),
        ]

    def test_a_block_at_the_end_of_the_source_is_recorded(self):
        assert _blocks("int x;\n///") == [(TokenKind.DOC_COMMENT, "", 2, 1)]

    def test_a_directive_line_owns_its_comment(self):
        assert _blocks("#define LIMIT 1 /// not documentation\n") == []

    def test_a_failed_scan_exposes_no_blocks(self):
        lexer = Lexer('/// doc\nint x = "unterminated')
        with pytest.raises(Exception, match="Unterminated"):
            lexer.tokenize()
        assert lexer.doc_comments == []


class TestParser:
    def test_every_declaration_kind_takes_its_block(self):
        source = CORPUS_PROGRAM.read_text(encoding="utf-8")
        program = _program(source)
        by_position = {}

        def collect(node):
            by_position[(node.line, node.col)] = type(node).__name__ + ":" + (getattr(node, "name", "") or "")
            for field in ("members", "methods", "fields", "values", "variants"):
                for child in getattr(node, field, []):
                    collect(child)

        for declaration in program.declarations:
            collect(declaration)
        documented = [
            by_position[(block.target_line, block.target_col)]
            for block in program.doc_comments
            if block.target_line and not block.is_module
        ]
        assert documented == [
            "VarDeclStmt:TRIANGLE_SIDES",
            "TypedefDecl:",
            "StructDecl:Point",
            "FieldDef:x",
            "FieldDef:y",
            "EnumDecl:Colour",
            "EnumValue:RED",
            "EnumValue:GREEN",
            "RichEnumDecl:Lookup",
            "RichEnumVariant:Found",
            "RichEnumVariant:Missing",
            "InterfaceDecl:IMeasurable",
            "MethodSig:area",
            "ClassDecl:Rectangle",
            "FieldDecl:width",
            "FieldDecl:height",
            "PropertyDecl:longest",
            "MethodDecl:Rectangle",
            "MethodDecl:area",
            "MethodDecl:square",
            "FunctionDecl:scale",
            "FunctionDecl:valueOf",
        ]
        unbound = [block.text for block in program.doc_comments if not block.target_line and not block.is_module]
        assert unbound == ["A doc comment that precedes no declaration documents nothing."]
        modules = [block for block in program.doc_comments if block.is_module]
        assert len(modules) == 1 and modules[0].text.startswith("Documentation comments on every kind")

    def test_the_target_is_the_declaration_node_position_past_its_modifiers(self):
        assert _targets("/// a\nabstract class A {\n\t/// m\n\tpublic abstract keep string m();\n}") == [
            ("a", 2, 10),
            ("m", 4, 2),
        ]
        assert _targets('/// f\n@realtime keep string f() { return ""; }') == [("f", 2, 16)]

    def test_several_declarators_give_the_block_to_the_first(self):
        assert _targets("/// both\nint a = 1, b = 2;") == [("both", 2, 1)]
        assert _targets("/// record\ntypedef struct { int x; } Pair, *PairRef;") == [("record", 2, 9)]

    @pytest.mark.parametrize(
        "source",
        [
            "/// before import\nimport Library.Core.Text.Strings;\nint x;",
            "/// before directive\n#define LIMIT 1\nint x;",
            "int f() {\n\t/// in a body\n\tint x = 1;\n\treturn x;\n}",
            "int /// inside a declaration\nx;",
            "int f(/// before a parameter\nint a) { return a; }",
            "int x;\n/// at the end",
        ],
    )
    def test_a_block_before_anything_else_documents_nothing(self, source):
        assert [(line, col) for _, line, col in _targets(source)] == [(0, 0)]

    def test_a_block_separated_from_its_declaration_by_a_token_is_not_bound(self):
        assert _targets("class A {\n\tpublic /// late\n\tint x;\n\t/// next\n\tpublic int y;\n}") == [
            ("late", 0, 0),
            ("next", 5, 2),
        ]

    def test_a_module_block_never_has_a_target(self):
        program = _program("//! file\n/// decl\nint x;")
        assert [(block.is_module, block.target_line) for block in program.doc_comments] == [(True, 0), (False, 3)]

    def test_a_parse_without_the_side_list_has_no_documentation(self):
        assert Parser(Lexer("/// doc\nint x;").tokenize()).parse().doc_comments == []


class TestCanonicalDump:
    SOURCE = "/// doc\nint x;\n"

    def test_a_program_without_documentation_renders_as_before(self):
        plain = _program("// doc\nint x;\n")
        assert "doc_comments" not in AstCanonicalRenderer().render(plain)
        documented = AstCanonicalRenderer().render(_program(self.SOURCE))
        assert documented.startswith(AstCanonicalRenderer().render(plain)[:-1])

    def test_blocks_render_after_the_declarations(self):
        rendered = AstCanonicalRenderer().render(_program(self.SOURCE))
        assert rendered.endswith(
            "\n  doc_comments=[\n"
            "    (DocComment\n"
            '      text="doc"\n'
            "      is_module=false\n"
            "      target_line=2\n"
            "      target_col=1\n"
            "      line=1\n"
            "      col=1)\n"
            "  ])"
        )

    def test_an_identity_never_holds_documentation(self):
        identity = AstCanonicalRenderer.position_free_renderer()
        assert identity.render(_program(self.SOURCE)) == identity.render(_program("int x;\n"))


def test_documentation_never_reaches_the_emitted_c():
    source = CORPUS_PROGRAM.read_text(encoding="utf-8")
    plain = "\n".join(
        line.replace("///", "// ", 1).replace("//!", "// ", 1) if line.lstrip().startswith(("///", "//!")) else line
        for line in source.split("\n")
    )
    assert Lexer(plain).tokenize() and not _blocks(plain)
    assert emit_c(source) == emit_c(plain)


def test_the_grammar_specifies_both_markers():
    grammar = (REPO / "src/language/grammar.ebnf").read_text(encoding="utf-8")
    parser = EbnfGrammarParser()
    lexical = parser.extract_brace_block(grammar, "@lexical")
    body = parser.extract_brace_block(lexical, "@doc_comments")
    assert body is not None
    assert [line.split("=")[0].strip() for line in body.strip().splitlines()] == ["doc_comment", "module_doc_comment"]
    # The new block must not disturb the tables the lexers are built from.
    info = parser.parse(grammar)
    assert "import" in info.keywords and "gpu" in info.annotations and "<<=" in info.operators
