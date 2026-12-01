"""The VS Code TextMate grammar is generated from src/language/grammar.ebnf."""

import json
import re
from pathlib import Path

import pytest

from src.compiler.codegen.textmate import TextMateGrammarGenerator, TextMateGrammarRenderer
from src.compiler.codegen.vocabulary import LanguageVocabulary, SyntaxRules, VocabularyError
from src.compiler.python.syntax.grammar import GrammarRepository

REPO_ROOT = Path(__file__).resolve().parents[3]
GRAMMAR_TEXT = (REPO_ROOT / "src/language/grammar.ebnf").read_text(encoding="utf-8")
CHECKED_IN = REPO_ROOT / "src/devex/vscode/config/grammar.json"
VOCABULARY = LanguageVocabulary(GRAMMAR_TEXT)


def gpu_stage_grammar() -> str:
    """The grammar with the GPU entry productions of gpu-native.md section 2.1."""

    text = GRAMMAR_TEXT
    annotations = re.search(r"  @annotations \{.*?\n  \}", text, re.S)
    assert annotations
    text = text.replace(
        annotations.group(0),
        "  @annotations {\n"
        "    gpu           -- followed by a stage word: a GPU entry point\n"
        "    realtime      -- requires a transitively realtime-safe function body\n"
        "    position      -- struct field: clip-space position\n"
        "    flat          -- struct field: not interpolated\n"
        "    vertex_input  -- vertex entry parameter: read from a vertex buffer\n"
        "  }",
    )
    text = text.replace(
        '  member_body = [ "abstract" ] [ "override" ] [ "@gpu" ]',
        '  gpu_annotation = "@gpu" gpu_stage ;\n\n'
        '  gpu_stage   = "compute" [ "(" "workgroup" "=" "[" expr { "," expr } "]" ")" ]\n'
        '              | "vertex"\n'
        '              | "pixel"\n'
        "                (* contextual words: IDENT tokens read as stage words only here *) ;\n\n"
        '  param_annotation = "@vertex_input" [ "(" "instance" ")" ] ;\n\n'
        '  field_annotation = "@position" | "@flat" ;\n\n'
        '  member_body = [ "abstract" ] [ "override" ] [ gpu_annotation ]',
    )
    text = text.replace('  function_decl = [ "@gpu" ]', "  function_decl = [ gpu_annotation ]")
    text = text.replace('  param = [ "keep" ]', '  param = [ param_annotation ] [ "keep" ]')
    assert text.count("gpu_annotation") == 3 and "param_annotation ]" in text
    return text


def test_checked_in_grammar_is_the_generator_output():
    (artifact,) = TextMateGrammarGenerator(REPO_ROOT).artifacts()

    assert REPO_ROOT.joinpath(*artifact.path.parts) == CHECKED_IN
    assert artifact.content == CHECKED_IN.read_bytes(), (
        "src/devex/vscode/config/grammar.json is stale; run `python3 -m src.compiler.codegen.main generate`"
    )
    assert "Do not edit" in json.loads(artifact.content)["comment"]


def test_every_keyword_of_the_grammar_has_exactly_one_scope():
    grammar = json.loads(TextMateGrammarRenderer(VOCABULARY).render())
    keywords = GrammarRepository.canonical().load().keywords
    spelled: list[str] = []
    for pattern in grammar["repository"]["keywords"]["patterns"]:
        spelled.extend(re.fullmatch(r"\\b\(\?:(.*)\)\\b", pattern["match"]).group(1).split("|"))

    assert sorted(spelled) == sorted(keywords)


def test_every_operator_of_the_grammar_is_matched_longest_first():
    grammar = json.loads(TextMateGrammarRenderer(VOCABULARY).render())
    patterns = [pattern["match"] for pattern in grammar["repository"]["operators"]["patterns"]]
    operators = [re.sub(r"\\(.)", r"\1", pattern) for pattern in patterns]

    assert sorted(operators) == sorted(GrammarRepository.canonical().load().operators)
    assert [len(operator) for operator in operators] == sorted((len(operator) for operator in operators), reverse=True)


@pytest.mark.parametrize(
    ("keyword", "role"),
    [
        ("int", "type"),
        ("string", "type"),
        ("void", "type"),
        ("class", "declaration"),
        ("struct", "declaration"),
        ("function", "declaration"),
        ("public", "modifier"),
        ("keep", "modifier"),
        ("extends", "modifier"),
        ("var", "modifier"),
        ("true", "constant"),
        ("self", "constant"),
        ("new", "operator"),
        ("sizeof", "operator"),
        ("if", "control"),
        ("in", "control"),
        ("catch", "control"),
        ("import", "control"),
    ],
)
def test_keyword_roles_follow_the_productions_that_use_them(keyword, role):
    assert {word.text: word.role for word in VOCABULARY.keywords}[keyword] == role


def test_operator_roles_follow_the_productions_that_use_them():
    roles = {symbol.text: symbol.role for symbol in VOCABULARY.operators}

    assert roles["<<="] == roles["="] == "assignment"
    assert roles["<"] == roles["=="] == "comparison"
    assert roles["??"] == "null-coalescing"
    assert roles["("] == roles["{"] == "open" and roles[")"] == roles["}"] == "close"
    assert roles["."] == roles["?."] == roles["->"] == "accessor"
    assert roles[";"] == roles[","] == "separator"


def test_contextual_words_take_the_punctuation_the_syntax_puts_around_them():
    words = {word.text: (word.before, word.after) for word in VOCABULARY.contextual_words}

    assert words["get"] == ((), (";", "{"))
    assert words["set"] == ((), (";", "{"))
    assert words["Library"] == ((), (".",))


def test_gpu_stage_words_appear_when_the_grammar_declares_them():
    vocabulary = LanguageVocabulary(gpu_stage_grammar())
    annotations = {annotation.name: annotation.words for annotation in vocabulary.annotations}
    words = {word.text: (word.before, word.after) for word in vocabulary.contextual_words}

    assert annotations["gpu"] == ("compute", "pixel", "stage", "vertex")
    assert annotations["vertex_input"] == annotations["position"] == annotations["flat"] == ()
    assert words["workgroup"] == (("(",), ("=",))
    assert words["instance"] == (("(",), (")",))
    # Stage words are contextual: they never become keywords.
    assert {"compute", "vertex", "pixel", "stage"}.isdisjoint(word.text for word in vocabulary.keywords)

    grammar = json.loads(TextMateGrammarRenderer(vocabulary).render())
    stage = grammar["repository"]["annotations"]["patterns"][0]
    assert stage["match"] == r"(@gpu)\s+(compute|vertex|pixel|stage)\b"
    assert re.search(r"@\(\?:.*vertex_input", grammar["repository"]["annotations"]["patterns"][-1]["match"])


def test_doc_comment_patterns_come_from_the_grammar():
    grammar = json.loads(TextMateGrammarRenderer(VOCABULARY).render())
    doc, module, line, _block = grammar["repository"]["comments"]["patterns"]

    assert doc["name"] == "comment.line.documentation.btrc"
    assert re.match(doc["match"], "/// Adds numbers.")
    assert re.match(doc["match"], "///")
    assert not re.match(doc["match"], "//// banner")
    assert re.match(module["match"], "//! The module.")
    assert line["name"] == "comment.line.double-slash.btrc"


def test_number_patterns_come_from_the_grammar_literals():
    grammar = json.loads(TextMateGrammarRenderer(VOCABULARY).render())
    floats, integers = grammar["repository"]["numbers"]["patterns"]

    for text in ("1.5", ".5f", "1.e5f", "2e10"):
        assert re.fullmatch(floats["match"], text), text
    for text in ("0x1Fu", "0b101", "0o17", "017", "42", "7ULL"):
        assert re.fullmatch(integers["match"], text), text
    assert not re.search(integers["match"], "t.0")


def test_syntax_comments_may_hold_parentheses_and_stars():
    body = 'a = "x" (* has ( *) ;\nb = "y" (* casts (Foo*)x and (Box<int>)x *) "z" ;\n'

    rules = SyntaxRules.parse(body)

    assert rules.terminals("a") == {"x"}
    assert rules.terminals("b") == {"y", "z"}


def test_a_role_production_the_grammar_lacks_is_an_error():
    with pytest.raises(VocabularyError, match="assign_op"):
        LanguageVocabulary(GRAMMAR_TEXT.replace("  assign_op      =", "  assignment_op  ="))
