"""Per-file compilation units for the btrc LSP.

Every file is lexed and parsed in its own coordinate space — in native editor
coordinates — so token and AST positions match the editor exactly. The only
preprocessing is conditioning (c-preprocessor-conditionals.md): dead groups and
conditional directives become empty lines, so a dead line has no tokens,
declarations or diagnostics, and every live line keeps its position. ``import`` is a real keyword now, so each file's ImportDecl
nodes carry true line/col and are read directly. Caching and composition live
in workspace.py.

Name positions are no longer reconstructed here: every named decl/member
carries its own ``name_line``/``name_col`` (populated by the parser), read
directly by the definition and symbol providers. The old token-rescan
side-table has been retired.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from dataclasses import dataclass, field

from src.compiler.python.frontend.sources import (
    ConditionalEnvironment,
    FrontendFingerprint,
    PreprocessorConditionalError,
    SourceConditionals,
    SourceDependencyKind,
    SourceDirectiveScanner,
    SourceFileReader,
    StdlibRepository,
)
from src.compiler.python.lexer.lexer import Lexer, LexerError
from src.compiler.python.parser.parser import ParseError, Parser
from src.compiler.python.syntax.ast.generated import (
    ImportDecl,
    PreprocessorDirective,
    RelativePath,
    import_spec,
)
from src.compiler.python.syntax.tokens import Token, TokenKind
from src.devex.lsp.workspace.documentation import UnitDocumentation


class FileUnitCacheSchema:
    """Own the derived identity of serialized per-file parse results."""

    _SOURCE_FILES = ("cache.py", "units.py")

    def __init__(
        self,
        fingerprint: FrontendFingerprint | None = None,
        *,
        source_directory: str | None = None,
    ) -> None:
        self._fingerprint = fingerprint or FrontendFingerprint()
        self._source_directory = source_directory or os.path.dirname(__file__)

    def current_version(self) -> str:
        """Hash every source contract that shapes a serialized ``FileUnit``."""

        digest = hashlib.sha256(self._fingerprint.digest().encode())
        for name in self._SOURCE_FILES:
            encoded_name = name.encode()
            digest.update(len(encoded_name).to_bytes(8, "big"))
            digest.update(encoded_name)
            try:
                with open(os.path.join(self._source_directory, name), "rb") as source_file:
                    content = source_file.read()
            except OSError:
                content = b"<missing>"
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
        return digest.hexdigest()[:16]


_UNIT_CACHE_VERSION = FileUnitCacheSchema().current_version()


@dataclass(frozen=True)
class FileDependency:
    """One parsed source dependency in its native file coordinates."""

    line: int
    spec: import_spec
    kind: SourceDependencyKind


@dataclass(frozen=True)
class FileDependencies:
    """Typed dependencies extracted from one file's declarations."""

    entries: tuple[FileDependency, ...] = ()

    @classmethod
    def from_declarations(
        cls,
        declarations: list,
        directive_scanner: SourceDirectiveScanner,
    ) -> FileDependencies:
        dependencies: list[FileDependency] = []
        for declaration in declarations:
            if isinstance(declaration, ImportDecl):
                dependencies.append(
                    FileDependency(
                        line=declaration.line,
                        spec=declaration.spec,
                        kind=SourceDependencyKind.IMPORT,
                    )
                )
                continue
            if not isinstance(declaration, PreprocessorDirective):
                continue
            include_path = directive_scanner.btrc_include_path(declaration.text)
            if include_path is not None:
                dependencies.append(
                    FileDependency(
                        line=declaration.line,
                        spec=RelativePath(path=include_path),
                        kind=SourceDependencyKind.INCLUDE,
                    )
                )
        return cls(tuple(dependencies))

    def __iter__(self) -> Iterator[FileDependency]:
        return iter(self.entries)


@dataclass
class FileUnit:
    """One file's lex/parse output, positions native to that file."""

    path: str  # absolute path
    source: str
    content_hash: str
    # The LF-normalized source with dead groups and conditional directives
    # blanked; structural queries read it, text-before-cursor helpers ``source``.
    conditioned_source: str = ""
    tokens: list[Token] = field(default_factory=list)
    decls: list = field(default_factory=list)
    dependencies: FileDependencies = field(default_factory=FileDependencies)
    defined_names: frozenset[str] = frozenset()
    # The parse's Program.doc_comments: every /// and //! block with its target.
    doc_comments: tuple = ()
    lex_error: LexerError | None = None
    parse_error: ParseError | None = None
    # Lazy line -> tokens index, excluded from equality so cached units compare
    # by content.
    _line_index: dict[int, list[Token]] | None = field(default=None, repr=False, compare=False)
    # Lazy binding of the doc blocks to this unit's declaration nodes.
    _documentation: UnitDocumentation | None = field(default=None, repr=False, compare=False)

    @property
    def error(self) -> Exception | None:
        return self.lex_error or self.parse_error

    @classmethod
    def parse(
        cls,
        path: str,
        source: str,
        *,
        stdlib: StdlibRepository | None = None,
        directive_scanner: SourceDirectiveScanner | None = None,
        conditionals: SourceConditionals | None = None,
    ) -> FileUnit:
        """LF-normalize, condition, lex and parse one file in its own coordinate space.

        A conditioning failure is kept as a lexical error at its file position.
        ``conditionals`` carries the workspace's target; there is no host default.
        """

        source = SourceFileReader.normalize_newlines(source)
        unit = cls(
            path=os.path.abspath(path),
            source=source,
            content_hash=hashlib.sha256(source.encode()).hexdigest(),
            conditioned_source=source,
        )
        # The workspace owns the target (platform-target-contract.md §1.10);
        # without one, the first evaluated conditional fails (D13).
        conditionals = conditionals or SourceConditionals(ConditionalEnvironment(None))
        try:
            unit.conditioned_source = conditionals.condition(source, unit.path).text
        except PreprocessorConditionalError as error:
            unit.lex_error = LexerError(error.message, error.line, error.col)
            return unit
        unit.defined_names = frozenset((stdlib or StdlibRepository()).defined_names(unit.conditioned_source))
        lexer = Lexer(unit.conditioned_source, os.path.basename(path))
        try:
            unit.tokens = lexer.tokenize()
        except LexerError as error:
            unit.lex_error = error
            return unit
        try:
            program = Parser(unit.tokens, lexer.doc_comments).parse()
        except ParseError as error:
            unit.parse_error = error
            return unit
        unit.decls = program.declarations
        unit.doc_comments = tuple(program.doc_comments)
        unit.dependencies = FileDependencies.from_declarations(
            unit.decls,
            directive_scanner or SourceDirectiveScanner(),
        )
        for declaration in unit.decls:
            declaration.source_file = unit.path
        return unit

    def documentation(self) -> UnitDocumentation:
        """This unit's doc blocks bound to its declaration nodes, built once."""

        if self._documentation is None:
            self._documentation = UnitDocumentation(self.path, self.decls, self.doc_comments)
        return self._documentation

    def token_index(self) -> dict[int, list[Token]]:
        """Return this unit's cached 1-based line-to-token index."""

        if self._line_index is None:
            index: dict[int, list[Token]] = {}
            for token in self.tokens:
                if token.type != TokenKind.EOF:
                    index.setdefault(token.line, []).append(token)
            self._line_index = index
        return self._line_index
