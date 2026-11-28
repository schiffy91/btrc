"""Documentation comments in the self-hosted lexer and parser.

The parser tool prints the canonical AST, which holds ``Program.doc_comments``
whenever a source has a ``///`` or ``//!`` block. Each case must print exactly
what the reference compiler renders, so the two lexers split blocks alike and
the two parsers bind them to the same declarations.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.codec import AstCanonicalRenderer

REPO = Path(__file__).resolve().parents[3]
PARSER_TOOL = REPO / "src/compiler/btrc/tools/ParseMain.btrc"
CORPUS_PROGRAM = REPO / "tests/corpus/basics/DocComments.btrc"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires the POSIX self-host driver")

ADVERSARIAL = (
    "/// a\n//! m1\n/// b\r\n//!m2 \t\n////not\n///\n///tight\n"
    "int /// mid\n x /// after name\n = 1; /// trailing\n"
    "/// for g\nint g(int a, /// param\n int b) { /// body\n return a; }\n"
    "struct S { /// f1\n int a; struct { /// inner\n int b; }; };\n"
    "enum E { /// v\n A, /// w\n B };\n"
    "/// before import\nimport Library.Core.Text.Strings;\n"
    "#define X 1 /// in directive\n/// after directive\n"
    "class C { /// m\n public int a; }\n///eof"
)

CASES = {
    "corpus": None,
    "adversarial": ADVERSARIAL,
    "members": (
        "/// a\nabstract class A<T> {\n\t/// x and y\n\tpublic int x = 1, y;\n"
        "\t/// m\n\tpublic abstract keep string m(int a);\n\t/// p\n\tpublic int p { get; set; }\n}\n"
        "/// i\ninterface I {\n\t/// s\n\tkeep string s(int a);\n}\n"
        "/// r\nenum class R {\n\t/// one\n\tOne(int a),\n\tTwo\n}\n"
        "/// t\ntypedef struct { /// x\n int x; } Pair, *PairRef;\n"
        '/// k\n@realtime keep string k() { return ""; }\n'
    ),
    "undocumented": "// plain\n//// rule\nint x = 1;\nint main() { return x; }\n",
    "only-module": "//! Nothing but a file description.\n",
}


@pytest.fixture(scope="module")
def parser_tool(selfhost_driver) -> Path:
    return selfhost_driver(PARSER_TOOL, compile_flags=("-pedantic-errors",))


def _reference(source: str) -> str:
    lexer = Lexer(source)
    return AstCanonicalRenderer().render(Parser(lexer.tokenize(), lexer.doc_comments).parse()) + "\n"


@pytest.mark.parametrize("name", sorted(CASES))
def test_self_hosted_ast_holds_the_reference_doc_comments(parser_tool: Path, tmp_path: Path, name: str) -> None:
    source = CASES[name] if CASES[name] is not None else CORPUS_PROGRAM.read_text(encoding="utf-8")
    path = tmp_path / "Case.btrc"
    path.write_bytes(source.encode("utf-8"))

    result = subprocess.run([str(parser_tool), str(path)], cwd=REPO, capture_output=True, text=True, timeout=60)

    assert result.returncode == 0, result.stderr
    assert result.stdout == _reference(source)
    assert ("doc_comments=" in result.stdout) == (name != "undocumented")
