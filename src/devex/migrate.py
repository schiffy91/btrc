"""Token-aware Wave 10 migration codemod (`btrc-migrate`) for BTRC sources and manifests."""

from __future__ import annotations

import argparse
import contextlib
import difflib
import os
import re
import stat
import sys
import tempfile
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from src.compiler.python.lexer.lexer import Lexer, LexerError
from src.compiler.python.syntax.tokens import Token, TokenKind, TokenVocabulary

# Prelude modules auto-imported via src/stdlib/Core/btrc.toml.
CORE_PRELUDE_MODULES: frozenset[str] = frozenset(
    {
        "Library.Array",
        "Library.Bytes",
        "Library.DateTime",
        "Library.Iterable",
        "Library.JSON",
        "Library.List",
        "Library.Map",
        "Library.Math",
        "Library.Set",
        "Library.StringBuilder",
        "Library.Timer",
        "Library.Vector",
        "Library.Core.Bytes",
        "Library.Core.Collections.Array",
        "Library.Core.Collections.Iterable",
        "Library.Core.Collections.List",
        "Library.Core.Collections.Map",
        "Library.Core.Collections.Set",
        "Library.Core.Collections.Vector",
        "Library.Core.Data.JSON",
        "Library.Core.Math",
        "Library.Core.Text.StringBuilder",
        "Library.Core.Time.DateTime",
        "Library.Core.Time.Timer",
    }
)

STRINGS_PRELUDE_PATHS: frozenset[str] = frozenset({"Library.Strings", "Library.Core.Text.Strings"})

REMOVED_MODULE_REASONS: dict[str, str] = {
    "Library.Steam": "Library.Steam was removed from stdlib (moved to standalone schiffy91/steam-cli)",
    "Library.Result": "Library.Result was removed from stdlib (migrate to T?, enum class, or throw)",
    "Library.Crypto.Sodium": "Library.Crypto.Sodium was retired (migrate to Library.Crypto.Keys or Library.Crypto.Channel)",
}

# Exact module-to-module rewrites (checked before prefix rewrites).
EXACT_IMPORT_REWRITES: dict[str, str] = {
    "Library.Strings": "Library.Core.Text.Strings",
    "Library.BitPattern": "Library.Core.Bytes.BitPattern",
    "Library.Crypto.Base64": "Library.Core.Bytes.Base64",
    "Library.Regex": "Library.Core.Text.Regex",
    "Library.Pattern": "Library.Core.Text.Glob",
    "Library.Random": "Library.Core.Math.Random",
    "Library.TOML": "Library.Core.Data.TOML",
    "Library.Platform": "Library.System.Platform",
    "Library.CLI": "Library.System.CLI",
    "Library.Console": "Library.System.Terminal.Console",
    "Library.IO": "Library.System.FileSystem.IO",
    "Library.Graph": "Library.System.Graph",
    "Library.FileSystem.FileSystem": "Library.System.FileSystem",
    "Library.Network.Sockets": "Library.Net.Sockets",
    "Library.Core.Bytes.Bytes": "Library.Core.Bytes",
    "Library.Core.Math.Math": "Library.Core.Math",
    "Library.Net.Sockets.Sockets": "Library.Net.Sockets",
    "Library.System.FileSystem.FileSystem": "Library.System.FileSystem",
    "Library.System.Platform.Platform": "Library.System.Platform",
    "Library.UI.Fonts.Fonts": "Library.UI.Fonts",
    "Library.FileSystem.IUserspaceFileSystem": "Library.System.FUSE.IUserspaceFileSystem",
    "Library.FileSystem.Userspace": "Library.System.FUSE.Userspace",
    "Library.FileSystem.UserspaceForwarding": "Library.System.FUSE.UserspaceForwarding",
    "Library.FileSystem.UserspaceMemory": "Library.System.FUSE.UserspaceMemory",
    "Library.FileSystem.UserspaceRequest": "Library.System.FUSE.UserspaceRequest",
    "Library.FileSystem.Linux.LinuxUserspace": "Library.System.FUSE.Linux.LinuxUserspace",
    "Library.Crypto.SigningKey": "Library.Crypto.Keys",
    "Library.Crypto.TrustedKeys": "Library.Crypto.Keys.TrustedKeys",
    "Library.Crypto.SecureChannel": "Library.Crypto.Channel",
    "Library.GUI.FreeType": "Library.UI.Fonts",
    "Library.GUI.Font": "Library.UI.Fonts.Font",
    "Library.GUI.IFontFace": "Library.UI.Fonts.IFontFace",
    "Library.GUI.TextRun": "Library.UI.Fonts.TextRun",
    "Library.GUI.Raster": "Library.UI.Fonts.Raster",
    "Library.OwnedBuffer": "Library.Media.Realtime.OwnedBuffer",
    "Library.SPSC": "Library.Media.Realtime.SPSC",
    "Library.Realtime.RealtimeClock": "Library.Media.Realtime.RealtimeClock",
    "Library.TLS.Linux.ClientStream": "Library.Net.TLS.ClientStream",
    "Library.Callback": "Library.Interop.Callback",
    "Library.COM": "Library.Interop.COM.COMApartment",
    "Library.Java": "Library.Interop.Java.JavaVirtualMachine",
}

# Ordered longest/most-specific prefix first.
PREFIX_IMPORT_REWRITES: tuple[tuple[str, str], ...] = (
    ("Library.GUI.OpenType.Brotli", "Library.Core.Compression.Brotli"),
    ("Library.GUI.Text", "Library.Core.Text"),
    ("Library.GUI.Bitmap", "Library.UI.Fonts.Bitmap"),
    ("Library.GUI.OpenType", "Library.UI.Fonts.OpenType"),
    ("Library.GUI.Linux.Fonts", "Library.UI.Fonts.Linux.Fonts"),
    ("Library.GUI", "Library.UI.Native"),
    ("Library.App", "Library.UI.Native"),
    ("Library.Tray", "Library.UI.Native.Tray"),
    ("Library.FileSystem.Userspace", "Library.System.FUSE.Userspace"),
    ("Library.FileSystem", "Library.System.FileSystem"),
    ("Library.Process", "Library.System.Process"),
    ("Library.Daemon", "Library.System.Daemon"),
    ("Library.Terminal", "Library.System.Terminal"),
    ("Library.BackgroundJobs", "Library.System.Concurrency"),
    ("Library.Compression", "Library.Core.Compression"),
    ("Library.Network", "Library.Net.Sockets"),
    ("Library.TLS", "Library.Net.TLS"),
    ("Library.HTTP", "Library.Net.HTTP"),
    ("Library.LocalApplicationChannel", "Library.Net.IPC"),
    ("Library.Digest", "Library.Crypto.Hash"),
    ("Library.Realtime", "Library.Media.Transport"),
    ("Library.Audio", "Library.Media.Audio"),
    ("Library.Image", "Library.Media.Image"),
    ("Library.HID", "Library.Hardware.HID"),
    ("Library.USB", "Library.Hardware.USB"),
    ("Library.Bluetooth", "Library.Hardware.Bluetooth"),
    ("Library.DBus", "Library.Interop.DBus"),
    ("Library.COM", "Library.Interop.COM"),
    ("Library.Java", "Library.Interop.Java"),
)

UI_DOMAIN_SUBMODULES: frozenset[str] = frozenset({"Native", "Canvas", "Fonts"})

COLLECTION_LENGTH_TYPES: frozenset[str] = frozenset(
    {
        "Vector",
        "Map",
        "Set",
        "Array",
        "List",
        "OwnedBuffer",
        "CLIArgs",
        "SPSC",
        "Bytes",
        "StringBuilder",
        # Stdlib classes whose zero-argument `count()` became the `length`
        # property when the stdlib adopted one spelling for an element count.
        "AudioChannelSelection",
        "AudioDeviceInventory",
        "CFFIndex",
        "GPUBindLayout",
        "ImagePreviewCache",
        "PollSet",
        "TrustedKeys",
        "UIStyleCache",
        "UIStyleDeclarations",
    }
)

# Stdlib accessors whose result is one of COLLECTION_LENGTH_TYPES. A call has
# no declared type in the file that makes it, so `.count()` on its result is
# resolved by the accessor's name.
LENGTH_ACCESSOR_CALLS: frozenset[str] = frozenset({"inputChannels", "outputChannels"})

FILE_OBJECT_TYPES: frozenset[str] = frozenset(
    {
        "File",
        "FileHandle",
        "FileSnapshot",
        "RegularFileSnapshot",
        "MappedFile",
        "PrivateFile",
        "AdvisoryFileLock",
    }
)

MODE_CALL_NAMES: frozenset[str] = frozenset(
    {
        "chmod",
        "fchmod",
        "fchmodat",
        "mkdir",
        "mkdirat",
        "mkfifo",
        "mknod",
        "open",
        "openat",
        "creat",
        "umask",
        "ensureDirectory",
        "createDirectory",
        "createDir",
        "writeFileWithMode",
        "ownedDirectory",
        "setPermissions",
        "setMode",
        "UserspaceMemoryNode",
    }
)

DECIMAL_MODE_OCTALS: dict[str, str] = {
    "493": "0o755",
    "420": "0o644",
    "384": "0o600",
    "448": "0o700",
}

ASSIGNMENT_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.EQ,
        TokenKind.PLUS_EQ,
        TokenKind.MINUS_EQ,
        TokenKind.STAR_EQ,
        TokenKind.SLASH_EQ,
        TokenKind.PERCENT_EQ,
        TokenKind.AMP_EQ,
        TokenKind.PIPE_EQ,
        TokenKind.CARET_EQ,
        TokenKind.LT_LT_EQ,
        TokenKind.GT_GT_EQ,
        TokenKind.PLUS_PLUS,
        TokenKind.MINUS_MINUS,
    }
)

LOW_PRECEDENCE_RHS_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.EQ,
        TokenKind.PLUS_EQ,
        TokenKind.MINUS_EQ,
        TokenKind.STAR_EQ,
        TokenKind.SLASH_EQ,
        TokenKind.PERCENT_EQ,
        TokenKind.AMP_EQ,
        TokenKind.PIPE_EQ,
        TokenKind.CARET_EQ,
        TokenKind.LT_LT_EQ,
        TokenKind.GT_GT_EQ,
        TokenKind.QUESTION,
        TokenKind.QUESTION_QUESTION,
        TokenKind.PIPE_PIPE,
        TokenKind.AMP_AMP,
        TokenKind.PIPE,
        TokenKind.CARET,
        TokenKind.AMP,
        TokenKind.EQ_EQ,
        TokenKind.BANG_EQ,
    }
)

LEFT_TIGHTER_THAN_EQ_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.RPAREN,
        TokenKind.PLUS_PLUS,
        TokenKind.MINUS_MINUS,
        TokenKind.BANG,
        TokenKind.TILDE,
        TokenKind.STAR,
        TokenKind.SLASH,
        TokenKind.PERCENT,
        TokenKind.PLUS,
        TokenKind.MINUS,
        TokenKind.LT_LT,
        TokenKind.GT_GT,
        TokenKind.LT,
        TokenKind.LT_EQ,
        TokenKind.GT,
        TokenKind.GT_EQ,
        TokenKind.EQ_EQ,
        TokenKind.BANG_EQ,
        TokenKind.AMP,
        TokenKind.CARET,
        TokenKind.PIPE,
    }
)

RIGHT_TIGHTER_THAN_EQ_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.DOT,
        TokenKind.QUESTION_DOT,
        TokenKind.ARROW,
        TokenKind.LBRACKET,
        TokenKind.LPAREN,
        TokenKind.PLUS_PLUS,
        TokenKind.MINUS_MINUS,
        TokenKind.STAR,
        TokenKind.SLASH,
        TokenKind.PERCENT,
        TokenKind.PLUS,
        TokenKind.MINUS,
        TokenKind.LT_LT,
        TokenKind.GT_GT,
        TokenKind.LT,
        TokenKind.LT_EQ,
        TokenKind.GT,
        TokenKind.GT_EQ,
        TokenKind.EQ_EQ,
        TokenKind.BANG_EQ,
        TokenKind.AMP,
        TokenKind.CARET,
        TokenKind.PIPE,
    }
)

VALUE_END_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.IDENT,
        TokenKind.INT_LIT,
        TokenKind.FLOAT_LIT,
        TokenKind.STRING_LIT,
        TokenKind.CHAR_LIT,
        TokenKind.FSTRING_LIT,
        TokenKind.RPAREN,
        TokenKind.RBRACKET,
        TokenKind.PLUS_PLUS,
        TokenKind.MINUS_MINUS,
        TokenKind.SELF,
        TokenKind.SUPER,
        TokenKind.TRUE,
        TokenKind.FALSE,
        TokenKind.NULL,
    }
)

MANIFEST_STDLIB_PATH_REWRITES: tuple[tuple[str, str], ...] = (
    ("packages/embedded-web", "src/stdlib/UI/Native/WebView"),
    ("src/stdlib/GUI/OpenType/Brotli", "src/stdlib/Core/Compression/Brotli"),
    ("src/stdlib/GUI/Text", "src/stdlib/Core/Text"),
    ("src/stdlib/GUI/OpenType", "src/stdlib/UI/Fonts/OpenType"),
    ("src/stdlib/GUI/Bitmap", "src/stdlib/UI/Fonts/Bitmap"),
    ("src/stdlib/GUI/FreeType", "src/stdlib/UI/Fonts"),
    ("src/stdlib/BackgroundJobs", "src/stdlib/System/Concurrency"),
    ("src/stdlib/LocalApplicationChannel", "src/stdlib/Net/IPC"),
    ("src/stdlib/Compression", "src/stdlib/Core/Compression"),
    ("src/stdlib/Platform", "src/stdlib/System/Platform"),
    ("src/stdlib/CLI", "src/stdlib/System/CLI"),
    ("src/stdlib/Process", "src/stdlib/System/Process"),
    ("src/stdlib/FileSystem", "src/stdlib/System/FileSystem"),
    ("src/stdlib/Terminal", "src/stdlib/System/Terminal"),
    ("src/stdlib/Daemon", "src/stdlib/System/Daemon"),
    ("src/stdlib/Graph", "src/stdlib/System/Graph"),
    ("src/stdlib/Network", "src/stdlib/Net/Sockets"),
    ("src/stdlib/HTTP", "src/stdlib/Net/HTTP"),
    ("src/stdlib/TLS", "src/stdlib/Net/TLS"),
    ("src/stdlib/Digest", "src/stdlib/Crypto/Hash"),
    ("src/stdlib/Realtime", "src/stdlib/Media/Realtime"),
    ("src/stdlib/Audio", "src/stdlib/Media/Audio"),
    ("src/stdlib/Image", "src/stdlib/Media/Image"),
    ("src/stdlib/App", "src/stdlib/UI/Native"),
    ("src/stdlib/Tray", "src/stdlib/UI/Native/Tray"),
    ("src/stdlib/GUI", "src/stdlib/UI/Native"),
    ("src/stdlib/UI", "src/stdlib/UI/Canvas"),
    ("src/stdlib/HID", "src/stdlib/Hardware/HID"),
    ("src/stdlib/USB", "src/stdlib/Hardware/USB"),
    ("src/stdlib/Bluetooth", "src/stdlib/Hardware/Bluetooth"),
    ("src/stdlib/Callback", "src/stdlib/Interop/Callback"),
    ("src/stdlib/DBus", "src/stdlib/Interop/DBus"),
    ("src/stdlib/COM", "src/stdlib/Interop/COM"),
    ("src/stdlib/Java", "src/stdlib/Interop/Java"),
)

# docs/design/gpu-native.md section 2.11: bare `@gpu` kernels become `@gpu compute` entry points.
GPU_STAGE_WORDS: frozenset[str] = frozenset({"compute", "vertex", "pixel"})
GPU_ELEMENT_PARAMETER = "element"
GPU_RESULT_PARAMETER = "result"
GPU_INDEX_INTRINSIC = "gpu_id"
GPU_ARRAY_ELEMENT_TOKENS: frozenset[TokenKind] = frozenset({TokenKind.INT, TokenKind.FLOAT})
GPU_SCALAR_TYPE_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.IDENT,
        TokenKind.BOOL,
        TokenKind.CHAR,
        TokenKind.SHORT,
        TokenKind.INT,
        TokenKind.LONG,
        TokenKind.FLOAT,
        TokenKind.DOUBLE,
        TokenKind.SIGNED,
        TokenKind.UNSIGNED,
    }
)

MEMBER_ACCESS_TOKENS: frozenset[TokenKind] = frozenset({TokenKind.DOT, TokenKind.QUESTION_DOT, TokenKind.ARROW})

# Tokens a declarator's name follows, as in `float[] f(` or `Vector<int> f(`.
# A call's name follows an operator, a delimiter or a statement keyword.
DECLARATOR_PREFIX_TOKENS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.IDENT,
        TokenKind.RBRACKET,
        TokenKind.GT,
        TokenKind.GT_GT,
        TokenKind.QUESTION,
        TokenKind.VOID,
        TokenKind.BOOL,
        TokenKind.CHAR,
        TokenKind.SHORT,
        TokenKind.INT,
        TokenKind.LONG,
        TokenKind.FLOAT,
        TokenKind.DOUBLE,
        TokenKind.SIGNED,
        TokenKind.UNSIGNED,
        TokenKind.STRING,
    }
)

# Tokens a statement directly inside a block follows. After anything else
# (`if (c)`, `else`, `do`) the statement is an unbraced body.
BLOCK_STATEMENT_PREFIX_TOKENS: frozenset[TokenKind] = frozenset(
    {TokenKind.SEMICOLON, TokenKind.LBRACE, TokenKind.RBRACE, TokenKind.COLON}
)

_OCTAL_LITERAL_PATTERN = re.compile(r"^0([0-7]{2,})([uUlL]*)$")
_MANIFEST_DEP_KEY_PATTERN = re.compile(r"^(\s*)([A-Za-z0-9_.-]+)(\s*=\s*)(.+)$")


@dataclass(frozen=True, slots=True)
class TokenSpan:
    token: Token
    start: int
    end: int
    interpolations: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class TextEdit:
    start: int
    end: int
    replacement: str


@dataclass(frozen=True, slots=True)
class MigrationDiagnostic:
    path: str
    line: int
    col: int
    severity: str
    code: str
    message: str


@dataclass(slots=True)
class FileMigrationResult:
    path: Path
    original: str
    migrated: str
    skipped_c_compat: bool = False
    diagnostics: list[MigrationDiagnostic] = field(default_factory=list)
    unmigrated_issues: list[MigrationDiagnostic] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return self.original != self.migrated


@dataclass(slots=True)
class MigrationSummary:
    files_scanned: int = 0
    files_changed: int = 0
    files_skipped_c_compat: int = 0
    errors: int = 0
    removed_module_warnings: int = 0
    flagged_sites: int = 0
    results: list[FileMigrationResult] = field(default_factory=list)

    @property
    def has_unmigrated(self) -> bool:
        return any(result.changed or result.unmigrated_issues for result in self.results)


class SourceTokenizer:
    """Map BTRC compiler Lexer tokens back to exact character spans in source."""

    def __init__(self, vocabulary: TokenVocabulary | None = None) -> None:
        self._vocabulary = vocabulary or TokenVocabulary.canonical()

    def tokenize_with_spans(self, source: str, filename: str = "<input>") -> list[TokenSpan]:
        tokens = Lexer(source, filename, self._vocabulary).tokenize()
        line_starts = self._compute_line_starts(source)
        spans: list[TokenSpan] = []
        for token in tokens:
            if token.type is TokenKind.EOF:
                spans.append(TokenSpan(token, len(source), len(source)))
                continue
            start = line_starts[token.line - 1] + (token.col - 1)
            if token.type is TokenKind.STRING_LIT:
                end = self._scan_string_end(source, start)
                spans.append(TokenSpan(token, start, end))
            elif token.type is TokenKind.FSTRING_LIT:
                end, interpolations = self._scan_fstring(source, start)
                spans.append(TokenSpan(token, start, end, interpolations))
            else:
                end = start + len(token.value)
                spans.append(TokenSpan(token, start, end))
        return spans

    @staticmethod
    def _compute_line_starts(source: str) -> list[int]:
        starts = [0]
        for index, character in enumerate(source):
            if character == "\n":
                starts.append(index + 1)
        return starts

    @staticmethod
    def _scan_string_end(source: str, start: int) -> int:
        if source.startswith('"""', start):
            pos = start + 3
            while pos < len(source):
                if source.startswith('"""', pos):
                    return pos + 3
                if source[pos] == "\\":
                    pos += 2
                else:
                    pos += 1
            return len(source)
        pos = start + 1
        while pos < len(source):
            ch = source[pos]
            if ch == "\\":
                pos += 2
            elif ch == '"':
                return pos + 1
            else:
                pos += 1
        return len(source)

    @staticmethod
    def _scan_fstring(source: str, start: int) -> tuple[int, tuple[tuple[int, int], ...]]:
        pos = start + 2  # skip f"
        brace_depth = 0
        interp_start = -1
        interpolations: list[tuple[int, int]] = []
        while pos < len(source):
            ch = source[pos]
            if brace_depth == 0 and ch == '"':
                return pos + 1, tuple(interpolations)
            if ch == "\\":
                pos += 2
                continue
            if ch == "{":
                if brace_depth == 0 and source[pos : pos + 2] == "{{":
                    pos += 2
                    continue
                if brace_depth == 0:
                    interp_start = pos + 1
                brace_depth += 1
                pos += 1
                continue
            if ch == "}":
                if brace_depth == 0 and source[pos : pos + 2] == "}}":
                    pos += 2
                    continue
                brace_depth -= 1
                if brace_depth == 0 and interp_start >= 0:
                    interpolations.append((interp_start, pos))
                    interp_start = -1
                pos += 1
                continue
            if brace_depth > 0 and ch == '"':
                pos = SourceTokenizer._scan_string_end(source, pos)
                continue
            pos += 1
        return len(source), tuple(interpolations)


class ImportMigrator:
    """Rewrite `Library.*` import declarations and strip redundant Core prelude imports."""

    @classmethod
    def collect_non_import_identifiers(
        cls,
        spans: list[TokenSpan],
        source: str,
        tokenizer: SourceTokenizer,
        filename: str,
    ) -> set[str]:
        import_token_indices = cls._import_token_indices(spans)
        identifiers: set[str] = set()
        for index, span in enumerate(spans):
            if index in import_token_indices:
                continue
            if span.token.type is TokenKind.IDENT:
                identifiers.add(span.token.value)
            elif span.token.type is TokenKind.FSTRING_LIT:
                for interp_start, interp_end in span.interpolations:
                    sub_source = source[interp_start:interp_end]
                    try:
                        sub_spans = tokenizer.tokenize_with_spans(sub_source, filename)
                    except LexerError:
                        continue
                    for sub_span in sub_spans:
                        if sub_span.token.type is TokenKind.IDENT:
                            identifiers.add(sub_span.token.value)
        return identifiers

    @classmethod
    def plan_import_edits(
        cls,
        spans: list[TokenSpan],
        source: str,
        non_import_idents: set[str],
        filename: str,
        *,
        ensure_filesystem_import: bool = False,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic], list[MigrationDiagnostic]]:
        edits: list[TextEdit] = []
        diagnostics: list[MigrationDiagnostic] = []
        unmigrated: list[MigrationDiagnostic] = []
        keep_strings = "Strings" in non_import_idents or "UTF8" in non_import_idents

        seen_modules: set[str] = set()
        last_import_end = 0
        has_filesystem_import = False

        index = 0
        while index < len(spans):
            span = spans[index]
            if span.token.type is not TokenKind.IMPORT:
                index += 1
                continue

            stmt_end = cls._find_statement_end(spans, index)
            if stmt_end is None:
                index += 1
                continue

            parsed = cls._parse_library_import(spans, index, stmt_end)
            if parsed is None:
                index = stmt_end + 1
                continue

            last_import_end = max(last_import_end, spans[stmt_end].end)
            new_items: list[str] = []
            changed_stmt = False

            for module_path in parsed:
                if module_path in {"Library.FileSystem", "Library.System.FileSystem"}:
                    has_filesystem_import = True
                removed_reason = cls._removed_reason(module_path)
                if removed_reason is not None:
                    diag = MigrationDiagnostic(
                        path=filename,
                        line=span.token.line,
                        col=span.token.col,
                        severity="warning",
                        code="BTRC-MIG001",
                        message=removed_reason,
                    )
                    diagnostics.append(diag)
                    unmigrated.append(diag)
                    if module_path not in seen_modules:
                        seen_modules.add(module_path)
                        new_items.append(module_path)
                    continue

                if cls._is_stripped_prelude(module_path, keep_strings=keep_strings):
                    changed_stmt = True
                    continue

                rewritten = cls.rewrite_module_path(module_path)
                if rewritten in {"Library.FileSystem", "Library.System.FileSystem"}:
                    has_filesystem_import = True
                if rewritten != module_path:
                    changed_stmt = True
                if rewritten not in seen_modules:
                    seen_modules.add(rewritten)
                    new_items.append(rewritten)
                else:
                    changed_stmt = True

            if changed_stmt:
                stmt_start = spans[index].start
                stmt_stop = spans[stmt_end].end
                if not new_items:
                    edit = cls._delete_statement_edit(source, stmt_start, stmt_stop)
                    edits.append(edit)
                else:
                    rendered = cls._render_import(new_items)
                    edits.append(TextEdit(stmt_start, stmt_stop, rendered))

            index = stmt_end + 1

        if ensure_filesystem_import and not has_filesystem_import and "Library.System.FileSystem" not in seen_modules:
            insert_pos = cls._filesystem_import_insertion_point(source, spans, last_import_end)
            for existing in edits:
                if existing.start <= insert_pos < existing.end:
                    insert_pos = existing.end
            prefix = "\n" if insert_pos > 0 and source[insert_pos - 1] != "\n" else ""
            suffix = "\n" if insert_pos == 0 or source[insert_pos : insert_pos + 1] != "\n" else ""
            edits.append(
                TextEdit(
                    insert_pos,
                    insert_pos,
                    f"{prefix}import Library.System.FileSystem;{suffix}",
                )
            )

        return edits, diagnostics, unmigrated

    @classmethod
    def rewrite_module_path(cls, module_path: str) -> str:
        if module_path in EXACT_IMPORT_REWRITES:
            return EXACT_IMPORT_REWRITES[module_path]

        if module_path.startswith("Library.UI."):
            rest = module_path[len("Library.UI.") :]
            first_segment = rest.split(".", 1)[0]
            if first_segment not in UI_DOMAIN_SUBMODULES:
                return f"Library.UI.Canvas.{rest}"
            return module_path
        if module_path == "Library.UI":
            return "Library.UI.Canvas"

        for old_prefix, new_prefix in PREFIX_IMPORT_REWRITES:
            if module_path == old_prefix:
                return new_prefix
            if module_path.startswith(old_prefix + "."):
                suffix = module_path[len(old_prefix) :]
                return new_prefix + suffix

        return module_path

    @classmethod
    def _is_stripped_prelude(cls, module_path: str, *, keep_strings: bool) -> bool:
        if module_path in CORE_PRELUDE_MODULES:
            return True
        if module_path in STRINGS_PRELUDE_PATHS:
            return not keep_strings
        return False

    @staticmethod
    def _removed_reason(module_path: str) -> str | None:
        if module_path == "Library.Steam" or module_path.startswith("Library.Steam."):
            return REMOVED_MODULE_REASONS["Library.Steam"]
        if module_path in REMOVED_MODULE_REASONS:
            return REMOVED_MODULE_REASONS[module_path]
        return None

    @classmethod
    def _import_token_indices(cls, spans: list[TokenSpan]) -> set[int]:
        indices: set[int] = set()
        index = 0
        while index < len(spans):
            if spans[index].token.type is TokenKind.IMPORT:
                end = cls._find_statement_end(spans, index)
                if end is not None:
                    indices.update(range(index, end + 1))
                    index = end + 1
                    continue
            index += 1
        return indices

    @staticmethod
    def _find_statement_end(spans: list[TokenSpan], start: int) -> int | None:
        index = start + 1
        while index < len(spans):
            kind = spans[index].token.type
            if kind is TokenKind.SEMICOLON:
                return index
            if kind is TokenKind.EOF:
                return None
            index += 1
        return None

    @classmethod
    def _parse_library_import(cls, spans: list[TokenSpan], start: int, end: int) -> list[str] | None:
        pos = start + 1
        if pos + 1 >= end:
            return None
        if spans[pos].token.type is not TokenKind.IDENT or spans[pos].token.value != "Library":
            return None
        if spans[pos + 1].token.type is not TokenKind.DOT:
            return None
        pos += 2
        if pos >= end:
            return None

        if spans[pos].token.type is TokenKind.LBRACE:
            close = end - 1
            if spans[close].token.type is not TokenKind.RBRACE:
                return None
            items: list[str] = []
            cur = pos + 1
            while cur < close:
                segments, next_pos = cls._read_dotted_ident(spans, cur, close)
                if not segments:
                    return None
                items.append("Library." + ".".join(segments))
                cur = next_pos
                if cur < close:
                    if spans[cur].token.type is not TokenKind.COMMA:
                        return None
                    cur += 1
            return items or None

        segments, next_pos = cls._read_dotted_ident(spans, pos, end)
        if not segments or next_pos != end:
            return None
        return ["Library." + ".".join(segments)]

    @staticmethod
    def _read_dotted_ident(spans: list[TokenSpan], pos: int, limit: int) -> tuple[list[str], int]:
        segments: list[str] = []
        while pos < limit:
            tok = spans[pos].token
            if tok.type is not TokenKind.IDENT:
                return [], pos
            segments.append(tok.value)
            pos += 1
            if pos < limit and spans[pos].token.type is TokenKind.DOT:
                pos += 1
                continue
            break
        return segments, pos

    @staticmethod
    def _render_import(modules: list[str]) -> str:
        if len(modules) == 1:
            return f"import {modules[0]};"
        suffixes = [module[len("Library.") :] for module in modules if module.startswith("Library.")]
        if len(suffixes) == len(modules):
            return f"import Library.{{{', '.join(suffixes)}}};"
        return "\n".join(f"import {module};" for module in modules)

    @staticmethod
    def _delete_statement_edit(source: str, start: int, end: int) -> TextEdit:
        line_start = source.rfind("\n", 0, start) + 1
        line_end = source.find("\n", end)
        if line_end == -1:
            line_end = len(source)
        before_on_line = source[line_start:start]
        after_on_line = source[end:line_end]
        if not before_on_line.strip() and not after_on_line.strip():
            delete_end = line_end + 1 if line_end < len(source) and source[line_end] == "\n" else line_end
            # Collapse duplicate blank line left behind when an import block disappears.
            if line_start >= 2 and source[line_start - 2 : line_start] == "\n\n":
                if delete_end < len(source) and source[delete_end] == "\n":
                    delete_end += 1
            return TextEdit(line_start, delete_end, "")
        delete_end = end + 1 if end < len(source) and source[end] == " " else end
        return TextEdit(start, delete_end, "")

    @staticmethod
    def _filesystem_import_insertion_point(source: str, spans: list[TokenSpan], last_import_end: int) -> int:
        if last_import_end > 0:
            return last_import_end
        if spans and spans[0].token.type is not TokenKind.EOF:
            first_start = spans[0].start
            line_start = source.rfind("\n", 0, first_start) + 1
            return line_start
        return 0


class TypeHintCollector:
    """Collect lightweight intra-file variable/parameter/field type hints."""

    @classmethod
    def collect(cls, spans: list[TokenSpan]) -> tuple[dict[str, str], dict[str, str]]:
        var_types: dict[str, str] = {}
        field_types: dict[str, str] = {}

        brace_depth = 0
        index = 0
        while index < len(spans) - 1:
            kind = spans[index].token.type
            if kind is TokenKind.LBRACE:
                brace_depth += 1
                index += 1
                continue
            if kind is TokenKind.RBRACE:
                brace_depth = max(0, brace_depth - 1)
                index += 1
                continue

            if kind is TokenKind.IDENT:
                type_name = spans[index].token.value
                after_type = cls._skip_type_args(spans, index + 1)
                if after_type is not None and after_type < len(spans):
                    if spans[after_type].token.type is TokenKind.IDENT:
                        name = spans[after_type].token.value
                        if after_type + 1 < len(spans) and spans[after_type + 1].token.type in {
                            TokenKind.EQ,
                            TokenKind.SEMICOLON,
                            TokenKind.COMMA,
                            TokenKind.RPAREN,
                        }:
                            var_types.setdefault(name, type_name)
                            if brace_depth == 1:
                                field_types.setdefault(name, type_name)
            elif kind is TokenKind.VAR and index + 2 < len(spans):
                name_tok = spans[index + 1].token
                eq_tok = spans[index + 2].token
                if name_tok.type is TokenKind.IDENT and eq_tok.type is TokenKind.EQ:
                    inferred = cls._infer_initializer_type(spans, index + 3)
                    if inferred is not None:
                        var_types.setdefault(name_tok.value, inferred)
            index += 1

        return var_types, field_types

    @staticmethod
    def _skip_type_args(spans: list[TokenSpan], pos: int) -> int | None:
        if pos >= len(spans):
            return None
        if spans[pos].token.type is TokenKind.LT:
            depth = 0
            cur = pos
            while cur < len(spans):
                kind = spans[cur].token.type
                if kind is TokenKind.LT:
                    depth += 1
                elif kind is TokenKind.GT:
                    depth -= 1
                elif kind is TokenKind.GT_GT:
                    depth -= 2
                elif kind in {TokenKind.SEMICOLON, TokenKind.LBRACE, TokenKind.EOF}:
                    return None
                cur += 1
                if depth <= 0:
                    pos = cur
                    break
            else:
                return None
        if pos < len(spans) and spans[pos].token.type is TokenKind.QUESTION:
            pos += 1
        return pos

    @staticmethod
    def _infer_initializer_type(spans: list[TokenSpan], pos: int) -> str | None:
        if pos >= len(spans):
            return None
        tok = spans[pos].token
        if tok.type is TokenKind.LBRACKET:
            return "Vector"
        if tok.type is TokenKind.LBRACE:
            return "Map"
        if tok.type is TokenKind.NEW and pos + 1 < len(spans) and spans[pos + 1].token.type is TokenKind.IDENT:
            return spans[pos + 1].token.value
        if tok.type is TokenKind.IDENT:
            if tok.value in COLLECTION_LENGTH_TYPES or tok.value in FILE_OBJECT_TYPES:
                return tok.value
            if (
                tok.value == "CLI"
                and pos + 2 < len(spans)
                and spans[pos + 1].token.type is TokenKind.DOT
                and spans[pos + 2].token.value == "args"
            ):
                return "CLIArgs"
        return None


class ExpressionMigrator:
    """Perform token-safe rewrites on BTRC expressions and statements."""

    @classmethod
    def plan_edits(
        cls,
        spans: list[TokenSpan],
        source: str,
        filename: str,
        var_types: dict[str, str],
        field_types: dict[str, str],
        *,
        offset: int = 0,
        collect_flags: bool = True,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic], bool]:
        edits: list[TextEdit] = []
        flags: list[MigrationDiagnostic] = []
        added_filesystem_usage = False

        for index in range(len(spans) - 1):
            span = spans[index]
            tok = span.token

            # 0. Recurse into f-string {expr} interpolations without touching literal text.
            if tok.type is TokenKind.FSTRING_LIT:
                for interp_start, interp_end in span.interpolations:
                    sub_source = source[interp_start:interp_end]
                    try:
                        sub_spans = SourceTokenizer().tokenize_with_spans(sub_source, filename)
                    except LexerError:
                        continue
                    sub_edits, sub_flags, sub_fs = cls.plan_edits(
                        sub_spans,
                        sub_source,
                        filename,
                        var_types,
                        field_types,
                        offset=offset + interp_start,
                        collect_flags=collect_flags,
                    )
                    edits.extend(sub_edits)
                    for sub_flag in sub_flags:
                        flags.append(
                            MigrationDiagnostic(
                                path=sub_flag.path,
                                line=span.token.line + sub_flag.line - 1,
                                col=sub_flag.col,
                                severity=sub_flag.severity,
                                code=sub_flag.code,
                                message=sub_flag.message,
                            )
                        )
                    added_filesystem_usage = added_filesystem_usage or sub_fs
                continue

            # 1. Manual-review flags: .data, *Outcome, exit()/abort()/Console.fatal()
            if collect_flags:
                cls._collect_manual_flags(spans, index, filename, flags)

            # 2. .len / .len() / .length() / .count() / .size() -> .length
            length_edit = cls._match_length_rewrite(
                spans, index, var_types, field_types, filename, flags, collect_flags
            )
            if length_edit is not None:
                edits.append(
                    TextEdit(
                        length_edit.start + offset,
                        length_edit.end + offset,
                        length_edit.replacement,
                    )
                )
                continue

            # 3. <lhs>.equals(<rhs>) / !<lhs>.equals(<rhs>)
            equals_edit = cls._match_equals_rewrite(spans, index, source)
            if equals_edit is not None:
                edits.append(
                    TextEdit(
                        equals_edit.start + offset,
                        equals_edit.end + offset,
                        equals_edit.replacement,
                    )
                )
                continue

            # 4. new Vector<...>() -> [] / new Map<...>() -> {}
            collection_edit = cls._match_new_collection_rewrite(spans, index)
            if collection_edit is not None:
                edits.append(
                    TextEdit(
                        collection_edit.start + offset,
                        collection_edit.end + offset,
                        collection_edit.replacement,
                    )
                )
                continue

            # 5. Platform.isMac() -> Platform.isMacOS()
            platform_edit = cls._match_platform_is_mac(spans, index)
            if platform_edit is not None:
                edits.append(
                    TextEdit(
                        platform_edit.start + offset,
                        platform_edit.end + offset,
                        platform_edit.replacement,
                    )
                )
                continue

            # 6. JSONValue.readFile(p) -> JSONValue.parse(Path.readAll(p))
            json_edit = cls._match_json_read_file(spans, index, source)
            if json_edit is not None:
                edits.append(
                    TextEdit(
                        json_edit.start + offset,
                        json_edit.end + offset,
                        json_edit.replacement,
                    )
                )
                added_filesystem_usage = True
                continue

            # 7. C-octal and decimal file mode literals -> 0o...
            mode_edit = cls._match_mode_literal(spans, index)
            if mode_edit is not None:
                edits.append(
                    TextEdit(
                        mode_edit.start + offset,
                        mode_edit.end + offset,
                        mode_edit.replacement,
                    )
                )

        return cls._filter_non_overlapping(edits), flags, added_filesystem_usage

    @staticmethod
    def _collect_manual_flags(
        spans: list[TokenSpan],
        index: int,
        filename: str,
        flags: list[MigrationDiagnostic],
    ) -> None:
        span = spans[index]
        tok = span.token
        if (
            index > 0
            and spans[index - 1].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}
            and tok.type is TokenKind.IDENT
            and tok.value == "data"
        ):
            flags.append(
                MigrationDiagnostic(
                    path=filename,
                    line=tok.line,
                    col=tok.col,
                    severity="info",
                    code="BTRC-MIG002",
                    message="direct `.data` access (collection `.data` is now private; verify if refactor is needed)",
                )
            )
        elif tok.type is TokenKind.IDENT and tok.value.endswith("Outcome") and len(tok.value) > len("Outcome"):
            flags.append(
                MigrationDiagnostic(
                    path=filename,
                    line=tok.line,
                    col=tok.col,
                    severity="info",
                    code="BTRC-MIG003",
                    message=f"legacy `{tok.value}` bag type (consider migrating to T?, enum class, or throw)",
                )
            )
        elif (
            tok.type is TokenKind.IDENT
            and tok.value in {"exit", "abort"}
            and index + 1 < len(spans)
            and spans[index + 1].token.type is TokenKind.LPAREN
            and (index == 0 or spans[index - 1].token.type not in {TokenKind.DOT, TokenKind.ARROW})
        ):
            flags.append(
                MigrationDiagnostic(
                    path=filename,
                    line=tok.line,
                    col=tok.col,
                    severity="info",
                    code="BTRC-MIG004",
                    message=f"`{tok.value}(...)` call (consider migrating library errors to `throw`)",
                )
            )
        elif (
            tok.type is TokenKind.IDENT
            and tok.value == "Console"
            and index + 3 < len(spans)
            and spans[index + 1].token.type is TokenKind.DOT
            and spans[index + 2].token.value == "fatal"
            and spans[index + 3].token.type is TokenKind.LPAREN
        ):
            flags.append(
                MigrationDiagnostic(
                    path=filename,
                    line=tok.line,
                    col=tok.col,
                    severity="info",
                    code="BTRC-MIG004",
                    message="`Console.fatal(...)` call (consider migrating to `throw`)",
                )
            )

    @classmethod
    def _match_length_rewrite(
        cls,
        spans: list[TokenSpan],
        index: int,
        var_types: dict[str, str],
        field_types: dict[str, str],
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
    ) -> TextEdit | None:
        if index == 0:
            return None
        prev_tok = spans[index - 1].token
        if prev_tok.type not in {TokenKind.DOT, TokenKind.QUESTION_DOT}:
            return None
        span = spans[index]
        tok = span.token
        if tok.type is not TokenKind.IDENT:
            return None

        next_span = spans[index + 1] if index + 1 < len(spans) else None
        after_next = spans[index + 2] if index + 2 < len(spans) else None

        if tok.value == "len":
            if next_span and next_span.token.type is TokenKind.LPAREN:
                if after_next and after_next.token.type is TokenKind.RPAREN:
                    return TextEdit(span.start, after_next.end, "length")
                return None
            if next_span and next_span.token.type in ASSIGNMENT_TOKENS:
                return None
            return TextEdit(span.start, span.end, "length")

        if tok.value == "length":
            if (
                next_span
                and next_span.token.type is TokenKind.LPAREN
                and after_next
                and after_next.token.type is TokenKind.RPAREN
            ):
                return TextEdit(span.start, after_next.end, "length")
            return None

        if tok.value in {"count", "size"}:
            if not (
                next_span
                and next_span.token.type is TokenKind.LPAREN
                and after_next
                and after_next.token.type is TokenKind.RPAREN
            ):
                return None
            receiver_kind = cls._classify_receiver(spans, index - 1, var_types, field_types)
            if receiver_kind == "collection":
                return TextEdit(span.start, after_next.end, "length")
            if receiver_kind == "unknown" and collect_flags:
                flags.append(
                    MigrationDiagnostic(
                        path=filename,
                        line=tok.line,
                        col=tok.col,
                        severity="info",
                        code="BTRC-MIG005",
                        message=f"unresolved `.{tok.value}()` call (verify whether receiver is a collection/buffer -> `.length`)",
                    )
                )
        return None

    @staticmethod
    def _classify_receiver(
        spans: list[TokenSpan],
        dot_index: int,
        var_types: dict[str, str],
        field_types: dict[str, str],
    ) -> str:
        if dot_index <= 0:
            return "unknown"
        recv = spans[dot_index - 1].token
        if recv.type is TokenKind.RBRACKET:
            return "collection"
        if recv.type is TokenKind.RPAREN and dot_index >= 2:
            # Handle `new Vector<...>()` or `(expr as Vector<...>)`
            open_paren = ExpressionMigrator._find_matching_open(
                spans, dot_index - 1, TokenKind.LPAREN, TokenKind.RPAREN
            )
            if open_paren is not None and open_paren >= 2:
                before = spans[open_paren - 1].token
                if (
                    before.type is TokenKind.IDENT
                    and before.value in LENGTH_ACCESSOR_CALLS
                    and spans[open_paren - 2].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}
                ):
                    return "collection"
                if before.type in {TokenKind.GT, TokenKind.GT_GT} and open_paren >= 5:
                    for probe in range(open_paren - 2, max(-1, open_paren - 16), -1):
                        if (
                            spans[probe].token.type is TokenKind.IDENT
                            and spans[probe].token.value in COLLECTION_LENGTH_TYPES
                        ):
                            if probe > 0 and spans[probe - 1].token.type is TokenKind.NEW:
                                return "collection"
        if recv.type is TokenKind.IDENT:
            name = recv.value
            if dot_index >= 2 and spans[dot_index - 2].token.type in {
                TokenKind.DOT,
                TokenKind.QUESTION_DOT,
            }:
                ftype = field_types.get(name)
                if ftype in COLLECTION_LENGTH_TYPES:
                    return "collection"
                if ftype in FILE_OBJECT_TYPES:
                    return "non_collection"
                return "unknown"
            if name[:1].isupper():
                return "non_collection"
            vtype = var_types.get(name)
            if vtype in COLLECTION_LENGTH_TYPES:
                return "collection"
            if vtype in FILE_OBJECT_TYPES:
                return "non_collection"
        return "unknown"

    @classmethod
    def _match_equals_rewrite(cls, spans: list[TokenSpan], index: int, source: str) -> TextEdit | None:
        if index < 2:
            return None
        if spans[index - 1].token.type is not TokenKind.DOT:
            return None
        if spans[index].token.type is not TokenKind.IDENT or spans[index].token.value != "equals":
            return None
        if index + 1 >= len(spans) or spans[index + 1].token.type is not TokenKind.LPAREN:
            return None

        close_paren = cls._find_matching_close(spans, index + 1, TokenKind.LPAREN, TokenKind.RPAREN)
        if close_paren is None or close_paren == index + 2:
            return None

        # Reject multi-argument .equals(a, b)
        if cls._has_top_level_comma(spans, index + 2, close_paren):
            return None

        # Skip method declarations like `bool equals(Foo other)` (already avoided by requiring DOT).
        lhs_start = cls._find_postfix_start(spans, index - 2)
        if lhs_start is None:
            return None

        negated = False
        edit_start_index = lhs_start
        if (
            lhs_start > 0
            and spans[lhs_start - 1].token.type is TokenKind.BANG
            and cls._is_unary_prefix(spans, lhs_start - 1)
        ):
            negated = True
            edit_start_index = lhs_start - 1

        lhs_text = source[spans[lhs_start].start : spans[index - 1].start].strip()
        rhs_text = source[spans[index + 2].start : spans[close_paren].start].strip()
        if not lhs_text or not rhs_text:
            return None

        if cls._needs_rhs_parens(spans, index + 2, close_paren):
            rhs_text = f"({rhs_text})"

        op = "!=" if negated else "=="
        expr_text = f"{lhs_text} {op} {rhs_text}"
        if cls._needs_outer_parens(spans, edit_start_index, close_paren):
            expr_text = f"({expr_text})"

        return TextEdit(spans[edit_start_index].start, spans[close_paren].end, expr_text)

    @classmethod
    def _match_new_collection_rewrite(cls, spans: list[TokenSpan], index: int) -> TextEdit | None:
        if spans[index].token.type is not TokenKind.NEW:
            return None
        if index + 3 >= len(spans):
            return None
        type_tok = spans[index + 1].token
        if type_tok.type is not TokenKind.IDENT or type_tok.value not in {
            "Vector",
            "Map",
        }:
            return None
        if spans[index + 2].token.type is not TokenKind.LT:
            return None

        close_angle = cls._find_matching_angles_end(spans, index + 2)
        if close_angle is None:
            return None
        if close_angle + 2 >= len(spans):
            return None
        if (
            spans[close_angle + 1].token.type is not TokenKind.LPAREN
            or spans[close_angle + 2].token.type is not TokenKind.RPAREN
        ):
            return None
        if close_angle + 3 < len(spans) and spans[close_angle + 3].token.type in {
            TokenKind.DOT,
            TokenKind.QUESTION_DOT,
            TokenKind.LBRACKET,
        }:
            return None

        if not cls._is_target_typed_context(spans, index):
            return None

        literal = "[]" if type_tok.value == "Vector" else "{}"
        return TextEdit(spans[index].start, spans[close_angle + 2].end, literal)

    @classmethod
    def _is_target_typed_context(cls, spans: list[TokenSpan], new_index: int) -> bool:
        if new_index == 0:
            return False
        prev_index = new_index - 1
        prev_kind = spans[prev_index].token.type

        if prev_kind is TokenKind.RETURN:
            return True
        if prev_kind is TokenKind.EQ:
            return not cls._is_var_declaration_eq(spans, prev_index)
        if prev_kind in {TokenKind.COLON, TokenKind.QUESTION}:
            # Allow ternary branches directly inside `return` or non-`var` assignment.
            probe = prev_index - 1
            paren_depth = 0
            while probe >= 0:
                kind = spans[probe].token.type
                if kind is TokenKind.RPAREN:
                    paren_depth += 1
                elif kind is TokenKind.LPAREN:
                    if paren_depth == 0:
                        return False
                    paren_depth -= 1
                elif paren_depth == 0:
                    if kind is TokenKind.RETURN:
                        return True
                    if kind is TokenKind.EQ:
                        return not cls._is_var_declaration_eq(spans, probe)
                    if kind in {
                        TokenKind.SEMICOLON,
                        TokenKind.LBRACE,
                        TokenKind.RBRACE,
                        TokenKind.COMMA,
                    }:
                        return False
                probe -= 1
        return False

    @staticmethod
    def _is_var_declaration_eq(spans: list[TokenSpan], eq_index: int) -> bool:
        return eq_index >= 2 and spans[eq_index - 2].token.type is TokenKind.VAR

    @staticmethod
    def _match_platform_is_mac(spans: list[TokenSpan], index: int) -> TextEdit | None:
        if index + 4 >= len(spans):
            return None
        if (
            spans[index].token.type is TokenKind.IDENT
            and spans[index].token.value == "Platform"
            and spans[index + 1].token.type is TokenKind.DOT
            and spans[index + 2].token.type is TokenKind.IDENT
            and spans[index + 2].token.value == "isMac"
            and spans[index + 3].token.type is TokenKind.LPAREN
            and spans[index + 4].token.type is TokenKind.RPAREN
        ):
            if index > 0 and spans[index - 1].token.type in {
                TokenKind.DOT,
                TokenKind.QUESTION_DOT,
                TokenKind.ARROW,
            }:
                return None
            return TextEdit(spans[index + 2].start, spans[index + 2].end, "isMacOS")
        return None

    @classmethod
    def _match_json_read_file(cls, spans: list[TokenSpan], index: int, source: str) -> TextEdit | None:
        if index + 4 >= len(spans):
            return None
        if (
            spans[index].token.type is TokenKind.IDENT
            and spans[index].token.value == "JSONValue"
            and spans[index + 1].token.type is TokenKind.DOT
            and spans[index + 2].token.type is TokenKind.IDENT
            and spans[index + 2].token.value == "readFile"
            and spans[index + 3].token.type is TokenKind.LPAREN
        ):
            if index > 0 and spans[index - 1].token.type in {
                TokenKind.DOT,
                TokenKind.QUESTION_DOT,
                TokenKind.ARROW,
            }:
                return None
            close_paren = cls._find_matching_close(spans, index + 3, TokenKind.LPAREN, TokenKind.RPAREN)
            if close_paren is None or close_paren == index + 4:
                return None
            if cls._has_top_level_comma(spans, index + 4, close_paren):
                return None
            arg_text = source[spans[index + 4].start : spans[close_paren].start].strip()
            if not arg_text:
                return None
            return TextEdit(
                spans[index].start,
                spans[close_paren].end,
                f"JSONValue.parse(Path.readAll({arg_text}))",
            )
        return None

    @classmethod
    def _match_mode_literal(cls, spans: list[TokenSpan], index: int) -> TextEdit | None:
        span = spans[index]
        tok = span.token
        if tok.type is not TokenKind.INT_LIT:
            return None

        octal_match = _OCTAL_LITERAL_PATTERN.fullmatch(tok.value)
        if octal_match is not None:
            digits, suffix = octal_match.groups()
            if any(ch != "0" for ch in digits):
                return TextEdit(span.start, span.end, f"0o{digits}{suffix}")
            return None

        if tok.value in DECIMAL_MODE_OCTALS and cls._is_file_mode_context(spans, index):
            return TextEdit(span.start, span.end, DECIMAL_MODE_OCTALS[tok.value])
        return None

    @classmethod
    def _is_file_mode_context(cls, spans: list[TokenSpan], index: int) -> bool:
        # 1. Cast `(mode_t)493`
        if (
            index >= 3
            and spans[index - 1].token.type is TokenKind.RPAREN
            and spans[index - 2].token.type is TokenKind.IDENT
            and spans[index - 2].token.value == "mode_t"
            and spans[index - 3].token.type is TokenKind.LPAREN
        ):
            return True

        # 2. Assignment/declaration `mode = 493` or `filePermissions = 384`
        if (
            index >= 2
            and spans[index - 1].token.type is TokenKind.EQ
            and spans[index - 2].token.type is TokenKind.IDENT
        ):
            lhs_name = spans[index - 2].token.value.lower()
            if "mode" in lhs_name or "perm" in lhs_name:
                return True

        # 3. Call argument to known file-mode functions
        depth = 0
        probe = index - 1
        while probe >= 0:
            kind = spans[probe].token.type
            if kind is TokenKind.RPAREN:
                depth += 1
            elif kind is TokenKind.LPAREN:
                if depth == 0:
                    if probe > 0 and spans[probe - 1].token.type is TokenKind.IDENT:
                        return spans[probe - 1].token.value in MODE_CALL_NAMES
                    return False
                depth -= 1
            elif kind in {TokenKind.SEMICOLON, TokenKind.LBRACE, TokenKind.RBRACE}:
                return False
            probe -= 1
        return False

    @staticmethod
    def _find_matching_close(
        spans: list[TokenSpan],
        open_index: int,
        open_kind: TokenKind,
        close_kind: TokenKind,
    ) -> int | None:
        depth = 0
        for index in range(open_index, len(spans)):
            kind = spans[index].token.type
            if kind is open_kind:
                depth += 1
            elif kind is close_kind:
                depth -= 1
                if depth == 0:
                    return index
        return None

    @staticmethod
    def _find_matching_open(
        spans: list[TokenSpan],
        close_index: int,
        open_kind: TokenKind,
        close_kind: TokenKind,
    ) -> int | None:
        depth = 0
        for index in range(close_index, -1, -1):
            kind = spans[index].token.type
            if kind is close_kind:
                depth += 1
            elif kind is open_kind:
                depth -= 1
                if depth == 0:
                    return index
        return None

    @staticmethod
    def _find_matching_angles_end(spans: list[TokenSpan], open_index: int) -> int | None:
        angle_depth = 0
        paren_depth = 0
        for index in range(open_index, len(spans)):
            kind = spans[index].token.type
            if kind is TokenKind.LPAREN:
                paren_depth += 1
            elif kind is TokenKind.RPAREN:
                if paren_depth == 0:
                    return None
                paren_depth -= 1
            elif paren_depth == 0:
                if kind is TokenKind.LT:
                    angle_depth += 1
                elif kind is TokenKind.GT:
                    angle_depth -= 1
                    if angle_depth <= 0:
                        return index
                elif kind is TokenKind.GT_GT:
                    angle_depth -= 2
                    if angle_depth <= 0:
                        return index
                elif kind in {
                    TokenKind.SEMICOLON,
                    TokenKind.LBRACE,
                    TokenKind.RBRACE,
                    TokenKind.EOF,
                }:
                    return None
        return None

    @staticmethod
    def _has_top_level_comma(spans: list[TokenSpan], start: int, end: int) -> bool:
        depth = 0
        for index in range(start, end):
            kind = spans[index].token.type
            if kind in {TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE}:
                depth += 1
            elif kind in {TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE}:
                depth -= 1
            elif kind is TokenKind.COMMA and depth == 0:
                return True
        return False

    @classmethod
    def _find_postfix_start(cls, spans: list[TokenSpan], end_index: int) -> int | None:
        cur = end_index
        while cur >= 0:
            kind = spans[cur].token.type
            if kind in {TokenKind.RPAREN, TokenKind.RBRACKET}:
                open_kind = TokenKind.LPAREN if kind is TokenKind.RPAREN else TokenKind.LBRACKET
                open_idx = cls._find_matching_open(spans, cur, open_kind, kind)
                if open_idx is None:
                    return None
                cur = open_idx - 1
                if cur >= 0 and spans[cur].token.type in {
                    TokenKind.IDENT,
                    TokenKind.SELF,
                    TokenKind.SUPER,
                    TokenKind.RPAREN,
                    TokenKind.RBRACKET,
                }:
                    continue
                return open_idx
            if kind in {
                TokenKind.IDENT,
                TokenKind.SELF,
                TokenKind.SUPER,
                TokenKind.STRING_LIT,
                TokenKind.CHAR_LIT,
                TokenKind.FSTRING_LIT,
                TokenKind.INT_LIT,
                TokenKind.FLOAT_LIT,
                TokenKind.TRUE,
                TokenKind.FALSE,
                TokenKind.NULL,
            }:
                if cur >= 2 and spans[cur - 1].token.type in {
                    TokenKind.DOT,
                    TokenKind.QUESTION_DOT,
                    TokenKind.ARROW,
                }:
                    cur -= 2
                    continue
                return cur
            return None
        return None

    @staticmethod
    def _is_unary_prefix(spans: list[TokenSpan], bang_index: int) -> bool:
        if bang_index == 0:
            return True
        return spans[bang_index - 1].token.type not in VALUE_END_TOKENS

    @staticmethod
    def _needs_rhs_parens(spans: list[TokenSpan], start: int, end: int) -> bool:
        depth = 0
        for index in range(start, end):
            kind = spans[index].token.type
            if kind in {TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE}:
                depth += 1
            elif kind in {TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE}:
                depth -= 1
            elif depth == 0 and kind in LOW_PRECEDENCE_RHS_TOKENS:
                return True
        return False

    @staticmethod
    def _needs_outer_parens(spans: list[TokenSpan], start_index: int, end_index: int) -> bool:
        if start_index > 0 and spans[start_index - 1].token.type in LEFT_TIGHTER_THAN_EQ_TOKENS:
            return True
        return end_index + 1 < len(spans) and spans[end_index + 1].token.type in RIGHT_TIGHTER_THAN_EQ_TOKENS

    @staticmethod
    def _filter_non_overlapping(edits: list[TextEdit]) -> list[TextEdit]:
        ordered = sorted(edits, key=lambda item: (item.start, item.end))
        accepted: list[TextEdit] = []
        last_end = -1
        for edit in ordered:
            if edit.start >= last_end:
                accepted.append(edit)
                last_end = edit.end
        return accepted


@dataclass(frozen=True, slots=True)
class GpuKernelParameter:
    """One parameter of a bare `@gpu` kernel; `array_close` is the `]` of `T[] name`."""

    name: str
    type_start: int
    array_close: int | None


@dataclass(frozen=True, slots=True)
class GpuKernel:
    """The token extent of one bare `@gpu` kernel declaration."""

    at_index: int
    return_start: int
    return_end: int
    return_element: str | None
    name_index: int
    open_paren: int
    close_paren: int
    body_open: int
    body_close: int
    parameters: tuple[GpuKernelParameter, ...]


class GpuKernelMigrator:
    """Port bare `@gpu` kernels to `@gpu compute` entry points.

    The three mechanical rows of docs/design/gpu-native.md section 2.11 are
    rewritten: the kernel takes `ElementIndex element` first, an array
    parameter becomes a `ReadBuffer` or, when the body writes it, a
    `ReadWriteBuffer`, an array return becomes a trailing `result` buffer
    that each `return expr;` stores into, and `gpu_id()` becomes
    `element.index`. The fourth row, a call that dispatched the kernel
    implicitly, needs a decision about buffer reuse and is reported.
    """

    @classmethod
    def plan_edits(
        cls,
        spans: list[TokenSpan],
        source: str,
        filename: str,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic]]:
        edits: list[TextEdit] = []
        reports: list[MigrationDiagnostic] = []
        declared: dict[str, int] = {}
        bodies: list[tuple[int, int]] = []

        for index, span in enumerate(spans):
            if span.token.type is not TokenKind.AT_GPU:
                continue
            stage = spans[index + 1].token
            if stage.type is TokenKind.IDENT and stage.value in GPU_STAGE_WORDS:
                name_index = cls._entry_name_index(spans, index + 2) if stage.value == "compute" else None
                if name_index is not None:
                    declared.setdefault(spans[name_index].token.value, name_index)
                continue
            kernel = cls._parse_kernel(spans, index)
            if isinstance(kernel, str):
                name_index = cls._entry_name_index(spans, index + 1)
                if name_index is not None:
                    declared.setdefault(spans[name_index].token.value, name_index)
                    close = cls._body_close(spans, name_index + 1)
                    if close is not None:
                        bodies.append((index, close))
                subject = f"`@gpu` kernel `{spans[name_index].token.value}`" if name_index is not None else "`@gpu`"
                reports.append(
                    cls._report(filename, span.token, "BTRC-MIG008", f"{subject} needs a hand port ({kernel})")
                )
                continue
            declared.setdefault(spans[kernel.name_index].token.value, kernel.name_index)
            bodies.append((kernel.at_index, kernel.body_close))
            collision = cls._name_collision(spans, kernel)
            if collision is not None:
                name = spans[kernel.name_index].token.value
                reports.append(
                    cls._report(
                        filename,
                        span.token,
                        "BTRC-MIG008",
                        f"`@gpu` kernel `{name}` needs a hand port (it already uses the name `{collision}`)",
                    )
                )
                continue
            edits.extend(cls._kernel_edits(spans, source, kernel))

        for index, span in enumerate(spans[:-1]):
            tok = span.token
            if tok.type is not TokenKind.IDENT or spans[index + 1].token.type is not TokenKind.LPAREN:
                continue
            previous = spans[index - 1].token.type if index > 0 else None
            if previous in MEMBER_ACCESS_TOKENS:
                continue
            if tok.value == GPU_INDEX_INTRINSIC:
                if not any(start < index < close for start, close in bodies):
                    reports.append(
                        cls._report(
                            filename,
                            tok,
                            "BTRC-MIG008",
                            "`gpu_id()` outside an `@gpu` kernel needs a hand port "
                            "(pass the kernel's `element.index` to this code)",
                        )
                    )
            elif tok.value in declared and index != declared[tok.value] and previous not in DECLARATOR_PREFIX_TOKENS:
                reports.append(
                    cls._report(
                        filename,
                        tok,
                        "BTRC-MIG007",
                        f"implicit dispatch of `@gpu` kernel `{tok.value}` needs a hand port "
                        f"(create `new GPUBuffer<T>(device, count)` objects, `write` the inputs, "
                        f"`batch.dispatch({tok.value}, count, ...)`, `batch.submitAndWait()`, then `result.toArray()`)",
                    )
                )
        reports.sort(key=lambda report: (report.line, report.col))
        return edits, reports

    @staticmethod
    def _report(filename: str, token: Token, code: str, message: str) -> MigrationDiagnostic:
        return MigrationDiagnostic(
            path=filename,
            line=token.line,
            col=token.col,
            severity="warning",
            code=code,
            message=message,
        )

    @staticmethod
    def _entry_name_index(spans: list[TokenSpan], start: int) -> int | None:
        """The name of the function declared from `start`: the first identifier a `(` follows."""
        index = start
        if (
            index + 2 < len(spans)
            and spans[index].token.type is TokenKind.LPAREN
            and spans[index + 1].token.value == "workgroup"
            and spans[index + 2].token.type is TokenKind.EQ
        ):
            close = ExpressionMigrator._find_matching_close(spans, index, TokenKind.LPAREN, TokenKind.RPAREN)
            if close is None:
                return None
            index = close + 1
        while index + 1 < len(spans):
            kind = spans[index].token.type
            if kind in {TokenKind.LBRACE, TokenKind.RBRACE, TokenKind.SEMICOLON, TokenKind.EOF}:
                return None
            if kind is TokenKind.IDENT and spans[index + 1].token.type is TokenKind.LPAREN:
                return index
            index += 1
        return None

    @staticmethod
    def _body_close(spans: list[TokenSpan], open_paren: int) -> int | None:
        close_paren = ExpressionMigrator._find_matching_close(spans, open_paren, TokenKind.LPAREN, TokenKind.RPAREN)
        if close_paren is None or spans[close_paren + 1].token.type is not TokenKind.LBRACE:
            return None
        return ExpressionMigrator._find_matching_close(spans, close_paren + 1, TokenKind.LBRACE, TokenKind.RBRACE)

    @classmethod
    def _parse_kernel(cls, spans: list[TokenSpan], at_index: int) -> GpuKernel | str:
        """The kernel declared at a bare `@gpu`, or why its shape is not a mechanical port."""
        pos = at_index + 1
        return_start = pos
        return_element: str | None = None
        if spans[pos].token.type is TokenKind.VOID:
            pos += 1
        elif (
            pos + 2 < len(spans)
            and spans[pos].token.type in GPU_ARRAY_ELEMENT_TOKENS
            and spans[pos + 1].token.type is TokenKind.LBRACKET
            and spans[pos + 2].token.type is TokenKind.RBRACKET
        ):
            return_element = spans[pos].token.value
            pos += 3
        else:
            return "its return type is not `void`, `int[]` or `float[]`"
        return_end = pos - 1
        if (
            pos + 1 >= len(spans)
            or spans[pos].token.type is not TokenKind.IDENT
            or spans[pos + 1].token.type is not TokenKind.LPAREN
        ):
            return "its declaration is not `type name(parameters)`"
        open_paren = pos + 1
        close_paren = ExpressionMigrator._find_matching_close(spans, open_paren, TokenKind.LPAREN, TokenKind.RPAREN)
        if close_paren is None:
            return "its parameter list is not closed"
        body_close = cls._body_close(spans, open_paren)
        if body_close is None:
            return "it has no body"
        parameters = cls._parse_parameters(spans, open_paren, close_paren)
        if isinstance(parameters, str):
            return parameters
        return GpuKernel(
            at_index=at_index,
            return_start=return_start,
            return_end=return_end,
            return_element=return_element,
            name_index=pos,
            open_paren=open_paren,
            close_paren=close_paren,
            body_open=close_paren + 1,
            body_close=body_close,
            parameters=parameters,
        )

    @staticmethod
    def _parse_parameters(
        spans: list[TokenSpan], open_paren: int, close_paren: int
    ) -> tuple[GpuKernelParameter, ...] | str:
        parameters: list[GpuKernelParameter] = []
        start = open_paren + 1
        while start < close_paren:
            end = start
            while end < close_paren and spans[end].token.type is not TokenKind.COMMA:
                end += 1
            name = spans[end - 1].token
            kinds = [spans[index].token.type for index in range(start, end - 1)]
            if TokenKind.EQ in kinds:
                return "a parameter has a default value"
            if name.type is not TokenKind.IDENT or not kinds:
                return "a parameter is not `type name` or `type[] name`"
            array_close: int | None = None
            if kinds[-2:] == [TokenKind.LBRACKET, TokenKind.RBRACKET]:
                array_close = end - 2
                kinds = kinds[:-2]
                if len(kinds) != 1 or kinds[0] not in GPU_ARRAY_ELEMENT_TOKENS:
                    return f"array parameter `{name.value}` is not `int[]` or `float[]`"
            elif any(kind not in GPU_SCALAR_TYPE_TOKENS for kind in kinds):
                return f"parameter `{name.value}` is not `type name` or `type[] name`"
            parameters.append(GpuKernelParameter(name.value, start, array_close))
            start = end + 1
        return tuple(parameters)

    @staticmethod
    def _name_collision(spans: list[TokenSpan], kernel: GpuKernel) -> str | None:
        """The parameter name the port adds that the kernel already uses, if any."""
        added = {GPU_ELEMENT_PARAMETER}
        if kernel.return_element is not None:
            added.add(GPU_RESULT_PARAMETER)
        for index in range(kernel.at_index, kernel.body_close):
            tok = spans[index].token
            if (
                tok.type is TokenKind.IDENT
                and tok.value in added
                and spans[index - 1].token.type not in MEMBER_ACCESS_TOKENS
            ):
                return tok.value
        return None

    @classmethod
    def _kernel_edits(cls, spans: list[TokenSpan], source: str, kernel: GpuKernel) -> list[TextEdit]:
        at = spans[kernel.at_index]
        edits = [TextEdit(at.end, at.end, " compute")]
        if kernel.return_element is not None:
            edits.append(TextEdit(spans[kernel.return_start].start, spans[kernel.return_end].end, "void"))

        written = cls._written_arrays(spans, kernel)
        leading = f"ElementIndex {GPU_ELEMENT_PARAMETER}"
        trailing = ""
        if kernel.return_element is not None:
            trailing = f", ReadWriteBuffer<{kernel.return_element}> {GPU_RESULT_PARAMETER}"
        open_end = spans[kernel.open_paren].end
        close_start = spans[kernel.close_paren].start
        if not kernel.parameters:
            edits.append(TextEdit(open_end, close_start, leading + trailing))
        else:
            edits.append(TextEdit(open_end, open_end, leading + ", "))
            if trailing:
                edits.append(TextEdit(close_start, close_start, trailing))
        for parameter in kernel.parameters:
            if parameter.array_close is None:
                continue
            buffer = "ReadWriteBuffer" if parameter.name in written else "ReadBuffer"
            element = spans[parameter.type_start].token.value
            edits.append(
                TextEdit(
                    spans[parameter.type_start].start,
                    spans[parameter.array_close].end,
                    f"{buffer}<{element}>",
                )
            )

        for index in range(kernel.body_open + 1, kernel.body_close):
            tok = spans[index].token
            if (
                tok.type is TokenKind.IDENT
                and tok.value == GPU_INDEX_INTRINSIC
                and spans[index + 1].token.type is TokenKind.LPAREN
                and spans[index + 2].token.type is TokenKind.RPAREN
                and spans[index - 1].token.type not in MEMBER_ACCESS_TOKENS
            ):
                edits.append(TextEdit(spans[index].start, spans[index + 2].end, f"{GPU_ELEMENT_PARAMETER}.index"))
            elif tok.type is TokenKind.RETURN and kernel.return_element is not None:
                edits.extend(cls._return_edits(spans, source, index, kernel.body_close))
        return edits

    @staticmethod
    def _written_arrays(spans: list[TokenSpan], kernel: GpuKernel) -> set[str]:
        """Array parameters the body stores into, or uses in a way this pass cannot read."""
        arrays = {parameter.name for parameter in kernel.parameters if parameter.array_close is not None}
        written: set[str] = set()
        for index in range(kernel.body_open + 1, kernel.body_close):
            tok = spans[index].token
            if tok.type is not TokenKind.IDENT or tok.value not in arrays:
                continue
            if spans[index - 1].token.type in MEMBER_ACCESS_TOKENS:
                continue
            following = spans[index + 1].token.type
            if following in MEMBER_ACCESS_TOKENS:
                continue
            if following is not TokenKind.LBRACKET:
                written.add(tok.value)
                continue
            close = ExpressionMigrator._find_matching_close(spans, index + 1, TokenKind.LBRACKET, TokenKind.RBRACKET)
            if close is None or close >= kernel.body_close:
                written.add(tok.value)
                continue
            after = spans[close + 1].token.type
            if (
                after in ASSIGNMENT_TOKENS
                or after in MEMBER_ACCESS_TOKENS
                or after is TokenKind.LBRACKET
                or spans[index - 1].token.type in {TokenKind.PLUS_PLUS, TokenKind.MINUS_MINUS, TokenKind.AMP}
            ):
                written.add(tok.value)
        return written

    @staticmethod
    def _return_edits(spans: list[TokenSpan], source: str, return_index: int, body_close: int) -> list[TextEdit]:
        """`return expr;` stores `expr` into the result buffer, then returns."""
        if spans[return_index + 1].token.type is TokenKind.SEMICOLON:
            return []
        depth = 0
        end = return_index + 1
        while end < body_close:
            kind = spans[end].token.type
            if kind in {TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE}:
                depth += 1
            elif kind in {TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE}:
                depth -= 1
            elif kind is TokenKind.SEMICOLON and depth == 0:
                break
            end += 1
        else:
            return []
        keyword = spans[return_index]
        braced = spans[return_index - 1].token.type not in BLOCK_STATEMENT_PREFIX_TOKENS
        store = f"{GPU_RESULT_PARAMETER}[{GPU_ELEMENT_PARAMETER}.index] ="
        if not source[keyword.end : keyword.end + 1].isspace():
            store += " "
        return [
            TextEdit(keyword.start, keyword.end, ("{ " if braced else "") + store),
            TextEdit(spans[end].end, spans[end].end, " return;" + (" }" if braced else "")),
        ]


class ManifestMigrator:
    """Update `btrc.toml` dependency paths and flag/remove retired stdlib packages."""

    _REMOVED_EXPORT_NAMES: frozenset[str] = frozenset({"Result", "Steam", "Sodium"})

    @classmethod
    def migrate(cls, source: str, path: Path) -> FileMigrationResult:
        result = FileMigrationResult(path=path, original=source, migrated=source)
        try:
            data = tomllib.loads(source)
        except tomllib.TOMLDecodeError as error:
            result.diagnostics.append(
                MigrationDiagnostic(
                    path=os.fspath(path),
                    line=getattr(error, "lineno", 1),
                    col=getattr(error, "colno", 1),
                    severity="error",
                    code="BTRC-MIG010",
                    message=f"invalid TOML manifest: {error}",
                )
            )
            return result

        deps = data.get("dependencies")
        if isinstance(deps, dict) and "Steam" in deps:
            result.diagnostics.append(
                MigrationDiagnostic(
                    path=os.fspath(path),
                    line=1,
                    col=1,
                    severity="warning",
                    code="BTRC-MIG001",
                    message=REMOVED_MODULE_REASONS["Library.Steam"],
                )
            )

        package = data.get("package")
        if isinstance(package, dict):
            exports = package.get("exports")
            if isinstance(exports, list):
                for item in exports:
                    if item in cls._REMOVED_EXPORT_NAMES:
                        result.diagnostics.append(
                            MigrationDiagnostic(
                                path=os.fspath(path),
                                line=1,
                                col=1,
                                severity="warning",
                                code="BTRC-MIG001",
                                message=f"removed stdlib export `{item}` in btrc.toml",
                            )
                        )

        native = data.get("native")
        if isinstance(native, dict):
            for entry in native.get("pkg-config", []):
                if isinstance(entry, dict) and entry.get("name") == "wgpu-native":
                    result.diagnostics.append(
                        MigrationDiagnostic(
                            path=os.fspath(path),
                            line=1,
                            col=1,
                            severity="info",
                            code="BTRC-MIG006",
                            message="`wgpu-native` pkg-config entry (scheduled for removal in Checkpoint 3)",
                        )
                    )

        lines = source.splitlines(keepends=True)
        new_lines: list[str] = []
        section = ""
        for line_number, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if stripped.startswith("[") and not stripped.startswith("[["):
                section = stripped.strip("[]").strip()
                new_lines.append(raw_line)
                continue
            if stripped.startswith("[["):
                section = stripped.strip("[]").strip()
                new_lines.append(raw_line)
                continue

            if section == "dependencies" and not stripped.startswith("#"):
                match = _MANIFEST_DEP_KEY_PATTERN.match(raw_line.rstrip("\r\n"))
                if match and match.group(2) == "Steam":
                    continue
                updated_line = cls._rewrite_manifest_paths(raw_line)
                new_lines.append(updated_line)
                continue

            if section == "package" and stripped.startswith("exports"):
                updated_line = cls._strip_removed_exports(raw_line)
                new_lines.append(updated_line)
                continue

            new_lines.append(cls._rewrite_library_strings(raw_line, line_number, os.fspath(path), result))

        result.migrated = "".join(new_lines)
        return result

    @staticmethod
    def _rewrite_manifest_paths(line: str) -> str:
        # Match longest prefix first in one pass; do not double-rewrite already-migrated src/stdlib/UI/{Native,Canvas,Fonts}.
        ordered = sorted(MANIFEST_STDLIB_PATH_REWRITES, key=lambda pair: len(pair[0]), reverse=True)
        mapping = dict(ordered)
        pattern = re.compile("|".join(re.escape(old_path) for old_path, _ in ordered) + r"(?![A-Za-z0-9_])")

        def _replace(match: re.Match[str]) -> str:
            matched = match.group(0)
            if matched == "src/stdlib/UI":
                tail = line[match.end() :]
                if tail.startswith(("/Native", "/Canvas", "/Fonts")):
                    return matched
            return mapping[matched]

        return pattern.sub(_replace, line)

    @classmethod
    def _strip_removed_exports(cls, line: str) -> str:
        updated = line
        for name in cls._REMOVED_EXPORT_NAMES:
            updated = re.sub(rf'"{name}"\s*,\s*', "", updated)
            updated = re.sub(rf',\s*"{name}"', "", updated)
            updated = re.sub(rf'"{name}"', "", updated)
        return updated

    @staticmethod
    def _rewrite_library_strings(
        line: str,
        line_number: int,
        filename: str,
        result: FileMigrationResult,
    ) -> str:
        def replace_match(match: re.Match[str]) -> str:
            module_path = match.group(0)
            if module_path == "Library.Steam" or module_path.startswith("Library.Steam."):
                diag = MigrationDiagnostic(
                    path=filename,
                    line=line_number,
                    col=match.start() + 1,
                    severity="warning",
                    code="BTRC-MIG001",
                    message=REMOVED_MODULE_REASONS["Library.Steam"],
                )
                result.diagnostics.append(diag)
                result.unmigrated_issues.append(diag)
                return module_path
            if module_path in REMOVED_MODULE_REASONS:
                diag = MigrationDiagnostic(
                    path=filename,
                    line=line_number,
                    col=match.start() + 1,
                    severity="warning",
                    code="BTRC-MIG001",
                    message=REMOVED_MODULE_REASONS[module_path],
                )
                result.diagnostics.append(diag)
                result.unmigrated_issues.append(diag)
                return module_path
            return ImportMigrator.rewrite_module_path(module_path)

        return re.sub(r"\bLibrary\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*", replace_match, line)


class BtrcMigrator:
    """Coordinate token-aware BTRC source and `btrc.toml` migration."""

    def __init__(self, vocabulary: TokenVocabulary | None = None) -> None:
        self._tokenizer = SourceTokenizer(vocabulary)

    @staticmethod
    def is_c_compat_path(path: Path) -> bool:
        return "c_compat" in path.parts

    def migrate_source(self, source: str, filename: str = "<input>", path: Path | None = None) -> FileMigrationResult:
        target_path = path or Path(filename)
        result = FileMigrationResult(path=target_path, original=source, migrated=source)
        if self.is_c_compat_path(target_path):
            result.skipped_c_compat = True
            return result

        current = source
        added_filesystem_usage = False
        all_diagnostics: list[MigrationDiagnostic] = []
        all_unmigrated: list[MigrationDiagnostic] = []

        # Bare `@gpu` kernels are ported first, so their reports carry the positions of the file as written.
        try:
            spans = self._tokenizer.tokenize_with_spans(current, filename)
        except LexerError as error:
            result.diagnostics.append(
                MigrationDiagnostic(
                    path=filename,
                    line=error.line,
                    col=error.col,
                    severity="error",
                    code="BTRC-MIG000",
                    message=str(error),
                )
            )
            return result
        gpu_edits, gpu_reports = GpuKernelMigrator.plan_edits(spans, current, filename)
        all_diagnostics.extend(gpu_reports)
        all_unmigrated.extend(gpu_reports)
        current = self._apply_edits(current, gpu_edits)

        # Fixed-point passes resolve nested rewrites (e.g. a.get(b.len()).equals(c)) idempotently.
        for pass_index in range(5):
            try:
                spans = self._tokenizer.tokenize_with_spans(current, filename)
            except LexerError as error:
                result.diagnostics.append(
                    MigrationDiagnostic(
                        path=filename,
                        line=error.line,
                        col=error.col,
                        severity="error",
                        code="BTRC-MIG000",
                        message=str(error),
                    )
                )
                return result

            var_types, field_types = TypeHintCollector.collect(spans)
            expr_edits, flags, pass_added_fs = ExpressionMigrator.plan_edits(
                spans,
                current,
                filename,
                var_types,
                field_types,
                collect_flags=(pass_index == 0),
            )
            added_filesystem_usage = added_filesystem_usage or pass_added_fs
            if pass_index == 0:
                all_diagnostics.extend(flags)
            if not expr_edits:
                break
            current = self._apply_edits(current, expr_edits)

        # Final import rewrite pass after expression rewrites settle (so new Path usage is reflected).
        try:
            spans = self._tokenizer.tokenize_with_spans(current, filename)
        except LexerError as error:
            result.diagnostics.append(
                MigrationDiagnostic(
                    path=filename,
                    line=error.line,
                    col=error.col,
                    severity="error",
                    code="BTRC-MIG000",
                    message=str(error),
                )
            )
            return result

        non_import_idents = ImportMigrator.collect_non_import_identifiers(spans, current, self._tokenizer, filename)
        import_edits, import_diags, import_unmigrated = ImportMigrator.plan_import_edits(
            spans,
            current,
            non_import_idents,
            filename,
            ensure_filesystem_import=added_filesystem_usage,
        )
        all_diagnostics.extend(import_diags)
        all_unmigrated.extend(import_unmigrated)
        if import_edits:
            current = self._apply_edits(current, import_edits)

        result.migrated = current
        result.diagnostics = all_diagnostics
        result.unmigrated_issues = all_unmigrated
        return result

    def migrate_file(self, path: Path) -> FileMigrationResult:
        if self.is_c_compat_path(path):
            return FileMigrationResult(path=path, original="", migrated="", skipped_c_compat=True)

        source = path.read_text(encoding="utf-8")
        if path.name == "btrc.toml":
            return ManifestMigrator.migrate(source, path)
        return self.migrate_source(source, os.fspath(path), path=path)

    def run(self, raw_paths: Sequence[str], *, in_place: bool = False) -> MigrationSummary:
        summary = MigrationSummary()
        discovered = self.discover_targets(raw_paths)
        for path in discovered:
            if self.is_c_compat_path(path):
                summary.files_skipped_c_compat += 1
                continue
            summary.files_scanned += 1
            result = self.migrate_file(path)
            summary.results.append(result)
            if result.changed:
                summary.files_changed += 1
                if in_place:
                    self._atomic_write(path, result.migrated)
            for diag in result.diagnostics:
                if diag.severity == "error":
                    summary.errors += 1
                elif diag.code == "BTRC-MIG001":
                    summary.removed_module_warnings += 1
                else:
                    summary.flagged_sites += 1
        return summary

    @staticmethod
    def discover_targets(raw_paths: Sequence[str]) -> tuple[Path, ...]:
        found: dict[str, Path] = {}
        for raw in raw_paths:
            path = Path(raw)
            if not path.exists():
                raise FileNotFoundError(f"path does not exist: {path}")
            if path.is_dir():
                for candidate in path.rglob("*"):
                    if candidate.is_file() and (candidate.suffix == ".btrc" or candidate.name == "btrc.toml"):
                        found[os.path.normcase(os.path.abspath(candidate))] = candidate
            elif path.is_file() and (path.suffix == ".btrc" or path.name == "btrc.toml"):
                found[os.path.normcase(os.path.abspath(path))] = path
        return tuple(found[key] for key in sorted(found))

    @staticmethod
    def _apply_edits(source: str, edits: list[TextEdit]) -> str:
        if not edits:
            return source
        parts: list[str] = []
        cursor = 0
        for edit in sorted(edits, key=lambda item: (item.start, item.end)):
            if edit.start < cursor:
                continue
            parts.append(source[cursor : edit.start])
            parts.append(edit.replacement)
            cursor = edit.end
        parts.append(source[cursor:])
        return "".join(parts)

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        target = path.resolve(strict=True)
        mode = stat.S_IMODE(target.stat().st_mode)
        descriptor, temp_path = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp_path, mode)
            os.replace(temp_path, target)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp_path)
            raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="btrc-migrate",
        description="Token-aware Wave 10 migration codemod for BTRC sources and btrc.toml manifests.",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help=".btrc files, btrc.toml manifests, or directories",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="analyze files without writing changes (default)",
    )
    mode.add_argument(
        "--in-place",
        "-i",
        action="store_true",
        help="rewrite changed files atomically on disk",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="do not modify files; exit non-zero if unmigrated patterns or removed modules remain",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="print unified diffs for modified files to stdout",
    )
    return parser


def _print_diff(result: FileMigrationResult) -> None:
    sys.stdout.writelines(
        difflib.unified_diff(
            result.original.splitlines(keepends=True),
            result.migrated.splitlines(keepends=True),
            fromfile=os.fspath(result.path),
            tofile=os.fspath(result.path),
        )
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    migrator = BtrcMigrator()
    try:
        summary = migrator.run(args.paths, in_place=args.in_place)
    except OSError as error:
        print(f"btrc-migrate: {error}", file=sys.stderr)
        return 2

    if summary.files_scanned == 0 and summary.files_skipped_c_compat == 0:
        print("btrc-migrate: no .btrc or btrc.toml files found", file=sys.stderr)
        return 2

    for result in summary.results:
        if args.diff and result.changed:
            _print_diff(result)
        for diag in result.diagnostics:
            print(
                f"{diag.path}:{diag.line}:{diag.col}: {diag.severity}: {diag.code}: {diag.message}",
                file=sys.stderr,
            )

    action = "updated" if args.in_place else "would update"
    print(
        f"btrc-migrate: scanned {summary.files_scanned} file(s), "
        f"{action} {summary.files_changed}, "
        f"skipped {summary.files_skipped_c_compat} c_compat file(s), "
        f"{summary.removed_module_warnings} removed-module warning(s), "
        f"{summary.flagged_sites} manual-review flag(s), "
        f"{summary.errors} error(s)",
        file=sys.stderr,
    )

    if summary.errors > 0:
        return 2
    if args.check and summary.has_unmigrated:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
