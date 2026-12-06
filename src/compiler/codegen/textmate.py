"""Generation of the VS Code TextMate grammar from ``grammar.ebnf``.

Every keyword, operator, annotation, contextual word and literal pattern in the
grammar comes from :class:`LanguageVocabulary`; this module owns only the
TextMate structure around them (begin/end rules, capture layout, rule order)
and the scope each role is shown with. ``src/devex/vscode/config/grammar.json``
is its output and is never edited by hand.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from types import MappingProxyType

from . import GeneratedArtifact
from .builtins import INTRINSIC_FUNCTIONS
from .vocabulary import LanguageVocabulary

KEYWORD_SCOPES = MappingProxyType(
    {
        "constant": "constant.language.btrc",
        "declaration": "storage.type.btrc",
        "type": "storage.type.builtin.btrc",
        "modifier": "storage.modifier.btrc",
        "operator": "keyword.operator.expression.btrc",
        "control": "keyword.control.btrc",
        "keyword": "keyword.other.btrc",
    }
)
OPERATOR_SCOPES = MappingProxyType(
    {
        "assignment": "keyword.operator.assignment.btrc",
        "comparison": "keyword.operator.comparison.btrc",
        "logical": "keyword.operator.logical.btrc",
        "null-coalescing": "keyword.operator.null-coalescing.btrc",
        "bitwise": "keyword.operator.bitwise.btrc",
        "arithmetic": "keyword.operator.arithmetic.btrc",
        "ternary": "keyword.operator.ternary.btrc",
        "arrow": "keyword.operator.arrow.btrc",
        "unary": "keyword.operator.unary.btrc",
        "accessor": "punctuation.accessor.btrc",
    }
)
# C escape sequences inside string and character literals.
ESCAPE = r"\\(?:[abfnrtv\\\"'?0]|[0-7]{1,3}|x[0-9a-fA-F]+|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})"
IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_]*"


class TextMateGrammarRenderer:
    """Render one vocabulary as a TextMate grammar document."""

    SCOPE_NAME = "source.btrc"

    def __init__(self, vocabulary: LanguageVocabulary) -> None:
        self.vocabulary = vocabulary

    def render(self) -> str:
        repository = {
            "import-statement": self._import_statement(),
            "comments": self._comments(),
            "preprocessor": self._preprocessor(),
            "annotations": self._annotations(),
            "declaration-names": self._declaration_names(),
            "function-definition": self._function_definition(),
            "fstrings": self._fstrings(),
            "strings": self._strings(),
            "characters": self._characters(),
            "numbers": self._numbers(),
            "keywords": self._keywords(),
            "contextual-words": self._contextual_words(),
            "dunder-method": {
                "comment": "Operator and lifecycle methods: __add__, __del__, __eq__",
                "match": r"\b(__[A-Za-z_][A-Za-z0-9_]*__)\b",
                "captures": {"1": {"name": "support.function.magic.btrc"}},
            },
            "builtin-functions": {
                "comment": "Free functions every program may call without an import",
                "match": rf"\b({self._alternation(sorted(INTRINSIC_FUNCTIONS))})\s*(?=\()",
                "captures": {"1": {"name": "support.function.builtin.btrc"}},
            },
            "member-access": self._member_access(),
            "operators": self._operators(),
            "function-call": {
                "match": rf"\b({IDENTIFIER})\s*(?=\()",
                "captures": {"1": {"name": "entity.name.function.call.btrc"}},
            },
            "constants": {
                "comment": "ALL_CAPS names of three or more characters are constants and macros",
                "match": r"\b[A-Z][A-Z0-9_]{2,}\b",
                "name": "constant.other.caps.btrc",
            },
            "user-type": {
                "comment": "Capitalized names are types: Counter, Node, Vector",
                "match": r"\b([A-Z][A-Za-z0-9_]*)\b",
                "captures": {"1": {"name": "entity.name.type.btrc"}},
            },
            "variables": {
                "match": rf"\b({IDENTIFIER})\b",
                "captures": {"1": {"name": "variable.other.readwrite.btrc"}},
            },
        }
        expression = [
            "comments",
            "fstrings",
            "strings",
            "characters",
            "numbers",
            "keywords",
            "contextual-words",
            "dunder-method",
            "builtin-functions",
            "member-access",
            "operators",
            "function-call",
            "constants",
            "user-type",
            "variables",
        ]
        repository["expression"] = {
            "comment": "Everything an expression may hold, for f-string interpolation",
            "patterns": [{"include": f"#{name}"} for name in expression],
        }
        document = {
            "comment": (
                "Generated from src/language/grammar.ebnf by src/compiler/codegen/textmate.py. "
                "Do not edit: change the grammar or the generator, then run "
                "`python3 -m src.compiler.codegen.main generate`."
            ),
            "name": "btrc",
            "scopeName": self.SCOPE_NAME,
            "fileTypes": ["btrc"],
            "patterns": [
                {"include": f"#{name}"}
                for name in (
                    "import-statement",
                    "comments",
                    "preprocessor",
                    "annotations",
                    "declaration-names",
                    "function-definition",
                    "fstrings",
                    "strings",
                    "characters",
                    "numbers",
                    "keywords",
                    "contextual-words",
                    "dunder-method",
                    "builtin-functions",
                    "member-access",
                    "operators",
                    "function-call",
                    "constants",
                    "user-type",
                    "variables",
                )
            ],
            "repository": repository,
        }
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"

    @staticmethod
    def literal(text: str) -> str:
        """``text`` as a regular expression that matches exactly it."""

        return "".join("\\" + character if character in "\\^$.|?*+()[]{}-/" else character for character in text)

    @classmethod
    def _alternation(cls, words) -> str:
        ordered = sorted(words, key=lambda word: (-len(word), word))
        return "|".join(cls.literal(word) for word in ordered)

    def _import_statement(self) -> dict:
        (keyword,) = sorted(self.vocabulary.rules.heads("import_decl"))
        return {
            "comment": ("A whole-line import, so glob paths (./dir/*, ./dir/**) never open a block comment"),
            "name": "meta.import.btrc",
            "match": rf"^\s*({self.literal(keyword)})\b(.*)$",
            "captures": {
                "1": {"name": "keyword.control.import.btrc"},
                "2": {
                    "patterns": [
                        {"match": r'"[^"]*"', "name": "string.quoted.double.import.btrc"},
                        {"match": r"\{", "name": "punctuation.definition.import-group.begin.btrc"},
                        {"match": r"\}", "name": "punctuation.definition.import-group.end.btrc"},
                        {"match": ",", "name": "punctuation.separator.comma.btrc"},
                        {"match": ";", "name": "punctuation.terminator.statement.btrc"},
                        {"match": r"\*{1,2}", "name": "keyword.operator.wildcard.import.btrc"},
                        {"match": r'[^\s;{},*"]+', "name": "string.unquoted.import.btrc"},
                    ]
                },
            },
        }

    def _comments(self) -> dict:
        doc = self.vocabulary.doc_comments
        return {
            "patterns": [
                {
                    "comment": "/// documents the declaration that follows (grammar @doc_comments)",
                    "match": f"(?:{'|'.join(doc['doc_comment'])})$",
                    "name": "comment.line.documentation.btrc",
                },
                {
                    "comment": "//! documents the enclosing file (grammar @doc_comments)",
                    "match": f"(?:{'|'.join(doc['module_doc_comment'])})$",
                    "name": "comment.line.documentation.module.btrc",
                },
                {"match": "//.*$", "name": "comment.line.double-slash.btrc"},
                {
                    "name": "comment.block.btrc",
                    "begin": r"/\*",
                    "end": r"\*/",
                    "beginCaptures": {"0": {"name": "punctuation.definition.comment.begin.btrc"}},
                    "endCaptures": {"0": {"name": "punctuation.definition.comment.end.btrc"}},
                },
            ]
        }

    @staticmethod
    def _preprocessor() -> dict:
        return {
            "patterns": [
                {
                    "name": "meta.preprocessor.include.btrc",
                    "match": r'^\s*(#\s*include)\s+("[^"]*"|<[^>]*>)',
                    "captures": {
                        "1": {"name": "keyword.control.directive.include.btrc"},
                        "2": {"name": "string.quoted.other.include.btrc"},
                    },
                },
                {
                    "name": "meta.preprocessor.btrc",
                    "match": r"^\s*(#\s*[A-Za-z_]+)\b(.*)$",
                    "captures": {
                        "1": {"name": "keyword.control.directive.btrc"},
                        "2": {"name": "meta.preprocessor.body.btrc"},
                    },
                },
            ]
        }

    def _annotations(self) -> dict:
        patterns = []
        for annotation in self.vocabulary.annotations:
            if annotation.words:
                patterns.append(
                    {
                        "comment": f"@{annotation.name} and the words the grammar lets follow it",
                        "match": rf"(@{self.literal(annotation.name)})\s+({self._alternation(annotation.words)})\b",
                        "captures": {
                            "1": {"name": "storage.modifier.annotation.btrc"},
                            "2": {"name": "storage.modifier.annotation.stage.btrc"},
                        },
                    }
                )
            if annotation.parenthesized_words:
                patterns.append(
                    {
                        "comment": f"@{annotation.name}(...) and the words the grammar lets open its clause",
                        "match": (
                            rf"(@{self.literal(annotation.name)})\s*(\()\s*"
                            rf"({self._alternation(annotation.parenthesized_words)})\b"
                        ),
                        "captures": {
                            "1": {"name": "storage.modifier.annotation.btrc"},
                            "2": {"name": self._operator_scope(self._symbol("("))},
                            "3": {"name": "storage.modifier.annotation.stage.btrc"},
                        },
                    }
                )
        names = [annotation.name for annotation in self.vocabulary.annotations]
        patterns.append(
            {
                "match": rf"@(?:{self._alternation(names)})\b",
                "name": "storage.modifier.annotation.btrc",
            }
        )
        return {"patterns": patterns}

    def _declaration_names(self) -> dict:
        keywords = self._alternation(self.vocabulary.declaration_names())
        reserved = self._alternation(word.text for word in self.vocabulary.keywords)
        return {
            "comment": "The name a declaration keyword introduces: class Name, struct Name",
            "match": rf"\b({keywords})\s+(?!(?:{reserved})\b)({IDENTIFIER})",
            "captures": {
                "1": {"name": KEYWORD_SCOPES["declaration"]},
                "2": {"name": "entity.name.type.btrc"},
            },
        }

    def _function_definition(self) -> dict:
        types = self._alternation(self.vocabulary.keywords_with_role("type"))
        return {
            "comment": "A return type, then the name being defined and its parameter list",
            "match": (
                rf"\b(?:({types})|([A-Z_][A-Za-z0-9_]*))(?:\s*<[^<>()]*(?:<[^<>()]*>[^<>()]*)*>)?"
                rf"[\s*?]+({IDENTIFIER})\s*(?=\()"
            ),
            "captures": {
                "1": {"name": KEYWORD_SCOPES["type"]},
                "2": {"name": "entity.name.type.btrc"},
                "3": {"name": "entity.name.function.definition.btrc"},
            },
        }

    @staticmethod
    def _fstrings() -> dict:
        return {
            "name": "string.interpolated.btrc",
            "begin": 'f"',
            "end": '"',
            "beginCaptures": {"0": {"name": "punctuation.definition.string.begin.btrc"}},
            "endCaptures": {"0": {"name": "punctuation.definition.string.end.btrc"}},
            "patterns": [
                {"name": "constant.character.escape.btrc", "match": ESCAPE},
                {"name": "constant.character.escape.btrc", "match": r"\{\{|\}\}"},
                {
                    "name": "meta.interpolation.btrc",
                    "begin": r"\{(?!\{)",
                    "end": r"(?<!\})\}",
                    "beginCaptures": {"0": {"name": "punctuation.section.interpolation.begin.btrc"}},
                    "endCaptures": {"0": {"name": "punctuation.section.interpolation.end.btrc"}},
                    "patterns": [{"include": "#expression"}],
                },
            ],
        }

    @staticmethod
    def _strings() -> dict:
        return {
            "name": "string.quoted.double.btrc",
            "begin": '"',
            "end": '"',
            "beginCaptures": {"0": {"name": "punctuation.definition.string.begin.btrc"}},
            "endCaptures": {"0": {"name": "punctuation.definition.string.end.btrc"}},
            "patterns": [{"name": "constant.character.escape.btrc", "match": ESCAPE}],
        }

    @staticmethod
    def _characters() -> dict:
        return {
            "name": "string.quoted.single.btrc",
            "match": rf"'(?:[^'\\]|{ESCAPE})'",
        }

    def _numbers(self) -> dict:
        literals = self.vocabulary.literals
        return {
            "comment": "INT_LIT and FLOAT_LIT from grammar @literals",
            "patterns": [
                {
                    "name": "constant.numeric.float.btrc",
                    "match": rf"(?<![\w.)\]])(?:{'|'.join(literals['FLOAT_LIT'])})(?![\w.])",
                },
                {
                    "name": "constant.numeric.integer.btrc",
                    "match": rf"(?<![\w.])(?:{'|'.join(literals['INT_LIT'])})(?![\w.])",
                },
            ],
        }

    def _keywords(self) -> dict:
        patterns = []
        for role, scope in KEYWORD_SCOPES.items():
            words = self.vocabulary.keywords_with_role(role)
            if words:
                patterns.append({"match": rf"\b(?:{self._alternation(words)})\b", "name": scope})
        return {"comment": "Every keyword of grammar @keywords, by the productions that use it", "patterns": patterns}

    def _contextual_words(self) -> dict:
        groups: dict[tuple, list[str]] = {}
        for word in self.vocabulary.contextual_words:
            groups.setdefault((word.before, word.after), []).append(word.text)
        patterns = []
        for (before, after), words in groups.items():
            ahead = rf"(?=\s*(?:{self._alternation(after)}))"
            if before:
                (opening,) = before
                patterns.append(
                    {
                        "match": rf"({self.literal(opening)})\s*\b({self._alternation(words)})\b{ahead}",
                        "captures": {
                            "1": {"name": self._operator_scope(self._symbol(opening))},
                            "2": {"name": "keyword.other.contextual.btrc"},
                        },
                    }
                )
            else:
                patterns.append(
                    {
                        "match": rf"\b({self._alternation(words)})\b{ahead}",
                        "captures": {"1": {"name": "keyword.other.contextual.btrc"}},
                    }
                )
        return {
            "comment": "Words the syntax spells without reserving them, where the punctuation around them decides",
            "patterns": patterns,
        }

    def _member_access(self) -> dict:
        accessors = self._alternation(symbol.text for symbol in self.vocabulary.operators_with_role("accessor"))
        return {
            "patterns": [
                {
                    "comment": "A method call on a member",
                    "match": rf"({accessors})\s*({IDENTIFIER})\s*(?=\()",
                    "captures": {
                        "1": {"name": OPERATOR_SCOPES["accessor"]},
                        "2": {"name": "entity.name.function.member.btrc"},
                    },
                },
                {
                    "comment": "A field access",
                    "match": rf"({accessors})\s*({IDENTIFIER})",
                    "captures": {
                        "1": {"name": OPERATOR_SCOPES["accessor"]},
                        "2": {"name": "variable.other.member.btrc"},
                    },
                },
            ]
        }

    def _operators(self) -> dict:
        symbols = sorted(self.vocabulary.operators, key=lambda symbol: (-len(symbol.text), symbol.text))
        return {
            "comment": "Every operator and delimiter of grammar @operators, longest first",
            "patterns": [
                {"match": self.literal(symbol.text), "name": self._operator_scope(symbol)} for symbol in symbols
            ],
        }

    def _symbol(self, text: str):
        return next(symbol for symbol in self.vocabulary.operators if symbol.text == text)

    @staticmethod
    def _operator_scope(symbol) -> str:
        if symbol.role in {"open", "close"}:
            group = symbol.token[1:].lower()
            return f"punctuation.section.{group}.{'begin' if symbol.role == 'open' else 'end'}.btrc"
        if symbol.role in OPERATOR_SCOPES:
            return OPERATOR_SCOPES[symbol.role]
        return f"punctuation.separator.{symbol.token.lower().replace('_', '-')}.btrc"


class TextMateGrammarGenerator:
    """Publish the VS Code grammar from the repository's ``grammar.ebnf``."""

    OUTPUT_PATH = PurePosixPath("src/devex/vscode/config/grammar.json")

    def __init__(self, repository_root: Path) -> None:
        self._vocabulary = LanguageVocabulary.load(repository_root)

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        content = TextMateGrammarRenderer(self._vocabulary).render().encode("utf-8")
        return (GeneratedArtifact(self.OUTPUT_PATH, content),)
