"""The language's words and symbols, read from ``grammar.ebnf`` for the editor tools.

The lexer tables (keywords, operators, annotations) come from the compiler's
own grammar reader. Everything an editor additionally needs is derived here
from the ``@syntax`` productions and the ``@literals`` and ``@doc_comments``
patterns: the role of every keyword and operator, the contextual words a
production spells as terminals without reserving them (``get``, ``set``,
``Library``, the GPU stage words), the words an annotation takes, and the
literal patterns. Role tables name grammar productions, never words, so a word
the grammar adds or moves takes its role from where the grammar puts it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType

from src.compiler.python.syntax.grammar import EbnfGrammarParser, GrammarInfo

from . import GeneratedArtifact


class VocabularyError(ValueError):
    """The grammar cannot be read into an editor vocabulary."""


@dataclass(frozen=True, slots=True)
class Terminal:
    """A quoted terminal: a keyword, an operator, an annotation or a contextual word."""

    text: str


@dataclass(frozen=True, slots=True)
class Reference:
    """A production name or a lexical token such as ``IDENT``."""

    name: str


@dataclass(frozen=True, slots=True)
class Sequence:
    items: tuple


@dataclass(frozen=True, slots=True)
class Choice:
    alternatives: tuple


@dataclass(frozen=True, slots=True)
class Optional:
    """``[ ... ]`` or ``{ ... }``: a part that may be absent."""

    body: object
    repeated: bool


# What an occurrence may be followed by when the grammar says nothing more.
END = Reference("<end>")


class SyntaxRules:
    """The ``@syntax`` productions as trees, with the FIRST and FOLLOW sets editors need.

    Comments are ``-- ...`` to the end of a line and ``(* ... *)`` where the
    opening is followed and the closing preceded by whitespace; quoted text is
    never a comment. Sets are over terminals and references; a production name
    in a set is expanded to its own FIRST set.
    """

    _TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[A-Za-z_][A-Za-z0-9_]*|[\[\]{}()|=;]')

    def __init__(self, productions: dict[str, object]) -> None:
        self.productions = MappingProxyType(dict(productions))
        self._first: dict[str, frozenset] = {}
        self._nullable: dict[str, bool] = {}
        self._follow: dict[bool, dict[str, frozenset]] = {}

    @classmethod
    def parse(cls, body: str) -> SyntaxRules:
        tokens = cls._TOKEN.findall(cls.without_comments(body))
        productions: dict[str, object] = {}
        index = 0
        while index < len(tokens):
            name = tokens[index]
            if index + 1 >= len(tokens) or tokens[index + 1] != "=" or not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
                raise VocabularyError(f"@syntax: expected a production name before '=', found {name!r}")
            end = index + 2
            depth = 0
            while end < len(tokens) and not (depth == 0 and tokens[end] == ";"):
                depth += {"[": 1, "{": 1, "(": 1, "]": -1, "}": -1, ")": -1}.get(tokens[end], 0)
                end += 1
            if end >= len(tokens):
                raise VocabularyError(f"@syntax: production {name} has no closing ';'")
            if name in productions:
                raise VocabularyError(f"@syntax: production {name} is defined twice")
            productions[name] = cls._tree(tokens[index + 2 : end], name)
            index = end + 1
        return cls(productions)

    @staticmethod
    def without_comments(body: str) -> str:
        result: list[str] = []
        index = 0
        while index < len(body):
            character = body[index]
            if character == '"':
                close = index + 1
                while close < len(body) and body[close] != '"':
                    close += 2 if body[close] == "\\" else 1
                result.append(body[index : close + 1])
                index = close + 1
            elif body.startswith("--", index):
                newline = body.find("\n", index)
                index = len(body) if newline < 0 else newline
            elif body.startswith("(*", index) and index + 2 < len(body) and body[index + 2].isspace():
                close = re.compile(r"\s\*\)").search(body, index + 2)
                if close is None:
                    raise VocabularyError("@syntax: a (* comment is never closed")
                result.append(" ")
                index = close.end()
            else:
                result.append(character)
                index += 1
        return "".join(result)

    @classmethod
    def _tree(cls, tokens: list[str], name: str) -> object:
        node, position = cls._choice(tokens, 0, name)
        if position != len(tokens):
            raise VocabularyError(f"@syntax: production {name} has an unbalanced {tokens[position]!r}")
        return node

    @classmethod
    def _choice(cls, tokens: list[str], position: int, name: str) -> tuple[object, int]:
        alternatives = []
        items: list[object] = []
        while position < len(tokens) and tokens[position] not in {"]", "}", ")"}:
            token = tokens[position]
            if token == "|":
                alternatives.append(Sequence(tuple(items)))
                items = []
                position += 1
                continue
            if token in {"[", "{", "("}:
                inner, position = cls._choice(tokens, position + 1, name)
                closing = {"[": "]", "{": "}", "(": ")"}[token]
                if position >= len(tokens) or tokens[position] != closing:
                    raise VocabularyError(f"@syntax: production {name} does not close {token!r}")
                items.append(inner if token == "(" else Optional(inner, token == "{"))
                position += 1
                continue
            if token == "=":
                raise VocabularyError(f"@syntax: production {name} has a stray '='")
            items.append(Terminal(token[1:-1]) if token.startswith('"') else Reference(token))
            position += 1
        alternatives.append(Sequence(tuple(items)))
        return (alternatives[0] if len(alternatives) == 1 else Choice(tuple(alternatives))), position

    def require(self, names: Iterable[str]) -> None:
        missing = sorted(set(names) - set(self.productions))
        if missing:
            raise VocabularyError(f"the editor vocabulary names productions grammar.ebnf lacks: {', '.join(missing)}")

    def terminals(self, name: str) -> frozenset[str]:
        """Every quoted terminal in one production's own body."""

        return frozenset(item.text for item in self._walk(self.productions[name]) if isinstance(item, Terminal))

    def heads(self, name: str) -> frozenset[str]:
        """The first required terminal of each alternative, skipping optional parts and references."""

        node = self.productions[name]
        alternatives = node.alternatives if isinstance(node, Choice) else (node,)
        heads: set[str] = set()
        for alternative in alternatives:
            items = alternative.items if isinstance(alternative, Sequence) else (alternative,)
            head = next((item for item in items if isinstance(item, Terminal)), None)
            if head is not None:
                heads.add(head.text)
        return frozenset(heads)

    def reachable(self, roots: Iterable[str]) -> frozenset[str]:
        """The productions reachable from ``roots``, the roots included."""

        seen: set[str] = set()
        pending = list(roots)
        while pending:
            name = pending.pop()
            if name in seen or name not in self.productions:
                continue
            seen.add(name)
            pending.extend(item.name for item in self._walk(self.productions[name]) if isinstance(item, Reference))
        return frozenset(seen)

    def first(self, node: object, *, shallow: bool = False) -> tuple[frozenset, bool]:
        """FIRST of a node over terminals and tokens, and whether it can be empty.

        A shallow FIRST stops at a production reference instead of expanding
        it, so it says what the grammar writes next, not what may come next.
        """

        if isinstance(node, Terminal):
            return frozenset({node}), False
        if isinstance(node, Reference):
            if node.name not in self.productions or shallow:
                return frozenset({node}), False
            return self._production_first(node.name)
        if isinstance(node, Optional):
            return self.first(node.body, shallow=shallow)[0], True
        if isinstance(node, Choice):
            result: set = set()
            nullable = False
            for alternative in node.alternatives:
                first, empty = self.first(alternative, shallow=shallow)
                result |= first
                nullable = nullable or empty
            return frozenset(result), nullable
        return self._sequence_first(node.items, shallow=shallow)

    def _sequence_first(self, items: tuple, *, shallow: bool = False) -> tuple[frozenset, bool]:
        result: set = set()
        for item in items:
            first, empty = self.first(item, shallow=shallow)
            result |= first
            if not empty:
                return frozenset(result), False
        return frozenset(result), True

    def _production_first(self, name: str) -> tuple[frozenset, bool]:
        if name in self._first:
            return self._first[name], self._nullable[name]
        # A left-recursive reference contributes nothing while it is being computed.
        self._first[name], self._nullable[name] = frozenset(), False
        first, nullable = self.first(self.productions[name])
        self._first[name], self._nullable[name] = first, nullable
        return first, nullable

    def after_open_paren(self, terminal: str) -> frozenset:
        """What may directly follow ``terminal "("`` (including an optional ``[ "(" ... ]``)."""

        result: set = set()
        for node in self.productions.values():
            for target, after in self._tails(node, ()):
                if target != Terminal(terminal) or not after:
                    continue
                head = after[0]
                tail = after[1:]
                if isinstance(head, Optional):
                    inner = head.body.items if isinstance(head.body, Sequence) else (head.body,)
                    if inner and inner[0] == Terminal("("):
                        first, _ = self._sequence_first(inner[1:])
                        result |= first
                elif head == Terminal("("):
                    first, _ = self._sequence_first(tail)
                    result |= first
        return frozenset(result)

    def follow(self, terminal: str, *, shallow: bool = False) -> frozenset:
        """What may come directly after any occurrence of ``terminal``: terminals, tokens, or END."""

        result: set = set()
        for name, node in self.productions.items():
            for target, after in self._tails(node, ()):
                if target != Terminal(terminal):
                    continue
                first, empty = self._sequence_first(after, shallow=shallow)
                result |= first
                if empty:
                    result |= self.production_follow(name, shallow=shallow)
        return frozenset(result)

    def production_follow(self, name: str, *, shallow: bool = False) -> frozenset:
        """FOLLOW of one production, from every reference to it; END where nothing follows."""

        if shallow not in self._follow:
            self._follow[shallow] = self._compute_follow(shallow)
        return self._follow[shallow].get(name, frozenset({END}))

    def _compute_follow(self, shallow: bool) -> dict[str, frozenset]:
        references = [
            (owner, target.name, after)
            for owner, node in self.productions.items()
            for target, after in self._tails(node, ())
            if isinstance(target, Reference) and target.name in self.productions
        ]
        follow: dict[str, set] = {name: set() for name in self.productions}
        changed = True
        while changed:
            changed = False
            for owner, name, after in references:
                first, empty = self._sequence_first(after, shallow=shallow)
                update = set(first) | (follow[owner] if empty else set())
                if not update <= follow[name]:
                    follow[name] |= update
                    changed = True
        return {name: frozenset(values or {END}) for name, values in follow.items()}

    def _tails(self, node: object, tail: tuple) -> Iterator[tuple[object, tuple]]:
        """Each terminal and reference in ``node`` with the items that may follow it to the production's end."""

        if isinstance(node, Sequence):
            for index, item in enumerate(node.items):
                yield from self._tails(item, (*node.items[index + 1 :], *tail))
        elif isinstance(node, Choice):
            for alternative in node.alternatives:
                yield from self._tails(alternative, tail)
        elif isinstance(node, Optional):
            # A repeated part may be followed by itself again.
            yield from self._tails(node.body, (node, *tail) if node.repeated else tail)
        else:
            yield node, tail

    @classmethod
    def _walk(cls, node: object) -> Iterator[object]:
        if isinstance(node, Sequence):
            for item in node.items:
                yield from cls._walk(item)
        elif isinstance(node, Choice):
            for alternative in node.alternatives:
                yield from cls._walk(alternative)
        elif isinstance(node, Optional):
            yield from cls._walk(node.body)
        else:
            yield node


@dataclass(frozen=True, slots=True)
class Word:
    """A keyword or contextual word and the role an editor gives it."""

    text: str
    role: str


@dataclass(frozen=True, slots=True)
class Symbol:
    """An operator or delimiter and its role."""

    text: str
    role: str
    token: str


@dataclass(frozen=True, slots=True)
class Annotation:
    """An annotation and the contextual words that may follow it directly or open its clause."""

    name: str
    words: tuple[str, ...]
    parenthesized_words: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ContextualWord:
    """A word that is a terminal only in context, with the punctuation around it there."""

    text: str
    before: tuple[str, ...]
    after: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class KeywordRole:
    """One row of the keyword table: the role, and the productions whose words take it."""

    role: str
    productions: tuple[str, ...]
    heads_only: bool = False
    reachable: bool = False


@dataclass(frozen=True, slots=True)
class OperatorRole:
    role: str
    productions: tuple[str, ...]


# Each keyword takes the first role whose productions quote it.
KEYWORD_ROLES = (
    KeywordRole("constant", ("primary",)),
    KeywordRole(
        "declaration",
        ("class_decl", "interface_decl", "record_keyword", "enum_decl", "typedef_decl", "verbose_lambda"),
        heads_only=True,
    ),
    KeywordRole("type", ("base_type",)),
    KeywordRole(
        "modifier",
        ("type_qualifier", "access_modifier", "member_body", "class_decl", "interface_decl", "var_decl_stmt"),
    ),
    KeywordRole("operator", ("unary", "new_expr", "spawn_expr", "delete_stmt")),
    KeywordRole("control", ("statement", "import_decl"), reachable=True),
)
# A keyword no row claims is a plain keyword.
DEFAULT_KEYWORD_ROLE = "keyword"

# Delimiters whose token names pair (LPAREN and RPAREN, ...) open and close a
# group. Every other operator takes the first role whose productions quote it;
# what no row claims separates.
OPERATOR_ROLES = (
    OperatorRole("assignment", ("assign_op",)),
    OperatorRole("comparison", ("equality", "relational")),
    OperatorRole("logical", ("logical_or", "logical_and")),
    OperatorRole("null-coalescing", ("null_coalesce",)),
    OperatorRole("bitwise", ("bitwise_or", "bitwise_xor", "bitwise_and", "shift")),
    OperatorRole("arithmetic", ("additive", "multiplicative")),
    OperatorRole("ternary", ("ternary",)),
    OperatorRole("arrow", ("arrow_lambda",)),
)
LATE_OPERATOR_ROLES = (
    OperatorRole("unary", ("unary",)),
    OperatorRole("accessor", ("postfix_op",)),
)
DEFAULT_OPERATOR_ROLE = "separator"


class LanguageVocabulary:
    """Every word and symbol of the language with its editor role."""

    GRAMMAR_PATH = Path("src/language/grammar.ebnf")

    def __init__(self, text: str) -> None:
        reader = EbnfGrammarParser()
        self.grammar: GrammarInfo = reader.parse(text)
        lexical = reader.extract_brace_block(text, "@lexical") or ""
        syntax = reader.extract_brace_block(text, "@syntax")
        if syntax is None:
            raise VocabularyError("grammar.ebnf has no @syntax section")
        self.rules = SyntaxRules.parse(syntax)
        self.rules.require(
            name for row in (*KEYWORD_ROLES, *OPERATOR_ROLES, *LATE_OPERATOR_ROLES) for name in row.productions
        )
        self.keywords = self._keywords()
        self.operators = self._operators(reader)
        self.annotations = self._annotations()
        self.contextual_words = self._contextual_words()
        self.literals = self._patterns(reader.extract_brace_block(lexical, "@literals") or "")
        self.doc_comments = self._patterns(reader.extract_brace_block(lexical, "@doc_comments") or "")
        for name in ("INT_LIT", "FLOAT_LIT"):
            if name not in self.literals:
                raise VocabularyError(f"grammar.ebnf @literals has no {name} pattern")
        if set(self.doc_comments) != {"doc_comment", "module_doc_comment"}:
            raise VocabularyError("grammar.ebnf @doc_comments must define doc_comment and module_doc_comment")

    @classmethod
    def load(cls, repository_root: Path) -> LanguageVocabulary:
        return cls((repository_root / cls.GRAMMAR_PATH).read_text(encoding="utf-8"))

    def keywords_with_role(self, *roles: str) -> tuple[str, ...]:
        return tuple(word.text for word in self.keywords if word.role in roles)

    def operators_with_role(self, *roles: str) -> tuple[Symbol, ...]:
        return tuple(symbol for symbol in self.operators if symbol.role in roles)

    def declaration_names(self) -> tuple[str, ...]:
        """Declaration keywords followed by the name they declare (``class Name``)."""

        identifier = Reference("IDENT")
        return tuple(
            keyword
            for keyword in self.keywords_with_role("declaration")
            if identifier in self.rules.follow(keyword, shallow=True)
        )

    def _keywords(self) -> tuple[Word, ...]:
        roles: dict[str, str] = {}
        for row in KEYWORD_ROLES:
            productions = self.rules.reachable(row.productions) if row.reachable else row.productions
            for name in sorted(productions):
                words = self.rules.heads(name) if row.heads_only else self.rules.terminals(name)
                for word in words & self.grammar.keywords:
                    roles.setdefault(word, row.role)
        return tuple(
            Word(keyword, roles.get(keyword, DEFAULT_KEYWORD_ROLE)) for keyword in sorted(self.grammar.keywords)
        )

    def _operators(self, reader: EbnfGrammarParser) -> tuple[Symbol, ...]:
        operators = self.grammar.operators
        names = {operator: reader.operator_token_name(operator) for operator in operators}
        by_name = {name: operator for operator, name in names.items()}
        roles: dict[str, str] = {}
        # A delimiter whose token name pairs with another (LPAREN, RPAREN) opens or closes a group.
        for operator, name in names.items():
            if name.startswith("L") and "R" + name[1:] in by_name:
                roles[operator] = "open"
            elif name.startswith("R") and "L" + name[1:] in by_name:
                roles[operator] = "close"
        for row in (*OPERATOR_ROLES, *LATE_OPERATOR_ROLES):
            for production in row.productions:
                for operator in sorted(self.rules.terminals(production) & set(operators)):
                    roles.setdefault(operator, row.role)
        return tuple(
            Symbol(operator, roles.get(operator, DEFAULT_OPERATOR_ROLE), names[operator]) for operator in operators
        )

    def _is_word(self, text: str) -> bool:
        return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text)) and text not in self.grammar.keywords

    def _annotations(self) -> tuple[Annotation, ...]:
        annotations = []
        for name in sorted(self.grammar.annotations):
            follow = self.rules.follow("@" + name)
            words = sorted(item.text for item in follow if isinstance(item, Terminal) and self._is_word(item.text))
            paren_follow = self.rules.after_open_paren("@" + name)
            parenthesized = sorted(
                item.text for item in paren_follow if isinstance(item, Terminal) and self._is_word(item.text)
            )
            annotations.append(Annotation(name, tuple(words), tuple(parenthesized)))
        return tuple(annotations)

    def _contextual_words(self) -> tuple[ContextualWord, ...]:
        """Words the syntax spells as terminals, where the punctuation around them pins them down.

        A word that follows an annotation is the annotation's; a word that
        may be followed by anything but punctuation cannot be told from a
        name and is left to the identifier rules.
        """

        operators = set(self.grammar.operators)
        annotation_words = {
            word for annotation in self.annotations for word in (*annotation.words, *annotation.parenthesized_words)
        }
        words = sorted(
            {
                item.text
                for node in self.rules.productions.values()
                for item in SyntaxRules._walk(node)
                if isinstance(item, Terminal) and self._is_word(item.text)
            }
            - annotation_words
        )
        result = []
        for word in words:
            after = self.rules.follow(word)
            if not after or not all(isinstance(item, Terminal) and item.text in operators for item in after):
                continue
            before = self._preceding_punctuation(word, operators)
            result.append(ContextualWord(word, before, tuple(sorted(item.text for item in after))))
        return tuple(result)

    def _preceding_punctuation(self, word: str, operators: set[str]) -> tuple[str, ...]:
        """The single punctuation terminal before every occurrence of ``word``, if there is one."""

        found: set[str | None] = set()
        for node in self.rules.productions.values():
            found |= self._before(node, word, operators)
        return (found.pop(),) if len(found) == 1 and None not in found else ()

    def _before(self, node: object, word: str, operators: set[str]) -> set[str | None]:
        found: set[str | None] = set()
        if isinstance(node, Sequence):
            for index, item in enumerate(node.items):
                if item == Terminal(word):
                    previous = node.items[index - 1] if index else None
                    found.add(previous.text if isinstance(previous, Terminal) and previous.text in operators else None)
                else:
                    found |= self._before(item, word, operators)
        elif isinstance(node, Choice):
            for alternative in node.alternatives:
                found |= self._before(alternative, word, operators)
        elif isinstance(node, Optional):
            found |= self._before(node.body, word, operators)
        elif node == Terminal(word):
            found.add(None)
        return found

    @staticmethod
    def _patterns(block: str) -> dict[str, tuple[str, ...]]:
        """``NAME = /regex/ | /regex/ ...`` entries, each regex body as written."""

        entries: dict[str, list[str]] = {}
        current: str | None = None
        for line in block.splitlines():
            code = line.split("--", 1)[0] if not line.lstrip().startswith("/") else line
            match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", code)
            if match:
                current = match.group(1)
                entries[current] = []
                code = match.group(2)
            if current is None:
                continue
            entries[current].extend(re.findall(r"/((?:\\.|[^/\\\n])+)/", code))
        return {name: tuple(patterns) for name, patterns in entries.items() if patterns}


class InfixOperatorGenerator:
    """Render the precedence of the repeated binary productions in grammar.ebnf."""

    def __init__(self, root: Path):
        reader = EbnfGrammarParser()
        grammar = (root / LanguageVocabulary.GRAMMAR_PATH).read_text(encoding="utf-8")
        syntax = reader.extract_brace_block(grammar, "@syntax")
        if syntax is None:
            raise VocabularyError("grammar.ebnf has no @syntax section")
        rules = SyntaxRules.parse(syntax)
        self.levels: dict[str, int] = {}
        production = "null_coalesce"
        visited = set()
        while production != "unary":
            if production in visited:
                raise VocabularyError(f"cycle in expression precedence at {production}")
            visited.add(production)
            match rules.productions.get(production):
                case Sequence((Reference(child), Optional(Sequence((operator, Reference(tail))), True))) if (
                    child == tail
                ):
                    choices = operator.alternatives if isinstance(operator, Choice) else (Sequence((operator,)),)
                case _:
                    raise VocabularyError(f"{production} must repeat an operator and its next operand")
            for choice in choices:
                match choice:
                    case Sequence((Terminal(spelling),)):
                        token = reader.operator_token_name(spelling)
                    case _:
                        raise VocabularyError(f"{production} has a nonterminal binary operator")
                if token in self.levels:
                    raise VocabularyError(f"{spelling} occurs at two binary precedence levels")
                self.levels[token] = len(visited)
            production = child

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        rows = tuple(self.levels.items())
        python = [
            '"""Binary operator precedence generated from src/language/grammar.ebnf."""',
            "",
            "from types import MappingProxyType",
            "",
            "from .tokens import TokenKind",
            "",
            "BINARY_PRECEDENCE = MappingProxyType(",
            "    {",
            *(f"        TokenKind.{token}: {level}," for token, level in rows),
            "    }",
            ")",
        ]
        btrc = [
            "/* Binary operator precedence generated from src/language/grammar.ebnf. */",
            "",
            "class GeneratedInfixOperators {",
            "	class Map<string, int> precedence() {",
            "		return {",
            *(
                f'			"{token}": {level}' + ("," if i + 1 < len(rows) else "")
                for i, (token, level) in enumerate(rows)
            ),
            "		};",
            "	}",
            "}",
        ]
        return (
            GeneratedArtifact(
                PurePosixPath("src/compiler/python/syntax/operators.py"), ("\n".join(python) + "\n").encode()
            ),
            GeneratedArtifact(
                PurePosixPath("src/compiler/btrc/generated/syntax/Operators.btrc"), ("\n".join(btrc) + "\n").encode()
            ),
        )
