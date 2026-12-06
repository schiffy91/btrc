"""Token-aware Wave 10 migration codemod (`btrc-migrate`) for BTRC sources and manifests.

Receivers are typed from the declarations of every file a run migrates and,
through `src/stdlib/btrc.symbols`, of the stdlib classes they name. Diagnostics:

    BTRC-MIG000  the file does not lex
    BTRC-MIG001  a removed stdlib module (a rewrite still needs a manifest change)
    BTRC-MIG002  direct `.data` access to storage a stdlib class keeps private, or on an untyped receiver
    BTRC-MIG003  a legacy `*Outcome` bag type the codemod does not rename
    BTRC-MIG004  `exit(...)` / `abort(...)` in library code
    BTRC-MIG005  `.count()` / `.size()` whose receiver could not be typed
    BTRC-MIG006  a `wgpu-native` pkg-config entry
    BTRC-MIG007  a rewrite whose old meaning a reader should confirm
    BTRC-MIG008  a removed name with no automatic rewrite, and the text to write
    BTRC-MIG009  rewritten text that another file of the tree quotes verbatim
    BTRC-MIG010  an invalid `btrc.toml`
"""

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
    # The old root prelude, kept only under --keep-prelude-imports.
    "Library.Array": "Library.Core.Collections.Array",
    "Library.Bytes": "Library.Core.Bytes",
    "Library.DateTime": "Library.Core.Time.DateTime",
    "Library.Iterable": "Library.Core.Collections.Iterable",
    "Library.JSON": "Library.Core.Data.JSON",
    "Library.List": "Library.Core.Collections.List",
    "Library.Map": "Library.Core.Collections.Map",
    "Library.Math": "Library.Core.Math",
    "Library.Set": "Library.Core.Collections.Set",
    "Library.StringBuilder": "Library.Core.Text.StringBuilder",
    "Library.Timer": "Library.Core.Time.Timer",
    "Library.Vector": "Library.Core.Collections.Vector",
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

# Bare identifiers (types and enumerators) the restructured stdlib renamed.
RENAMED_IDENTIFIERS: dict[str, str] = {
    "PrivateFileReadOutcome": "PrivateFileRead",
    "PRIVATE_FILE_READ_FAILED": "PRIVATE_FILE_FAILED",
    "DurableReplaceOutcome": "DurableReplaceResult",
    "FileReadOutcome": "FileReadResult",
    "FILE_READ_DATA": "FS_READ_DATA",
    "FILE_READ_END": "FS_READ_END",
    "FILE_READ_FAILED": "FS_READ_FAILED",
    "BACKGROUND_JOBS_ALREADY_CLOSED": "BACKGROUND_JOBS_CLOSE_ALREADY_CLOSED",
}

# `Class.member` spellings the restructured stdlib renamed, rewritten as a whole.
RENAMED_STATIC_MEMBERS: dict[tuple[str, str], str] = {
    ("PrivateFileReadOutcome", "data"): "PrivateFileRead.Data",
    ("PrivateFileReadOutcome", "missing"): "PrivateFileRead.Missing",
    ("PrivateFileReadOutcome", "failed"): "PrivateFileRead.Failed",
    ("DurableReplaceOutcome", "succeeded"): "DurableReplaceResult.Committed",
    ("DurableReplaceOutcome", "failed"): "DurableReplaceResult.Failed",
    ("DurableReplaceOutcome", "durabilityUncertain"): "DurableReplaceResult.DurabilityUncertain",
    ("ChildProcessEnvironment", "assignmentHasName"): "ChildProcess.assignmentHasName",
    ("FileSystemError", "fromNative"): "FileSystem.nativeError",
    ("FileSystem", "removeRecursivePath"): "FileSystem.removeRecursive",
}

# `Class.member` spellings renamed only in a file that imported the named old module.
RENAMED_IMPORTED_MEMBERS: dict[tuple[str, str], tuple[str, str]] = {
    ("Pattern", "matches"): ("Library.Pattern", "Glob.matches"),
    ("Pattern", "anyMatches"): ("Library.Pattern", "Glob.anyMatches"),
}

# Removed stdlib members with no automatic rewrite, and the text to write instead.
REMOVED_MEMBER_REPLACEMENTS: dict[tuple[str, str], str] = {
    ("TemporaryDirectory", "reservePath"): (
        "`TemporaryDirectory.reservePath(template)` was removed; write "
        "`TemporaryDirectory.reserveDirIn(parent, prefix)`, which creates `<prefix>.XXXXXX` inside `parent` "
        'and throws with the reason instead of returning ""'
    ),
}
REMOVED_IDENTIFIER_REPLACEMENTS: dict[str, str] = {
    name: (
        f"`{name}` was removed: `GUI.chooseDirectory(...)` now returns `string?`; test `picked != null` "
        "and use `picked` as the directory. A picker failure throws."
    )
    for name in ("DIRECTORY_PICKER_SELECTED", "DIRECTORY_PICKER_CANCELLED", "DIRECTORY_PICKER_FAILED")
}

# Zero-argument predicates renamed on a receiver of a known type: (type, old) -> new.
RENAMED_PREDICATES: dict[tuple[str, str], str] = {
    ("PrivateFileReadOutcome", "found"): "isRead",
    ("PrivateFileRead", "found"): "isRead",
    ("DurableReplaceOutcome", "committed"): "ok",
    ("DurableReplaceResult", "committed"): "ok",
}

# Zero-argument predicates removed because their meaning would change, rewritten
# negation-aware as `!x.<failed>()`: (type, old) -> failure predicate. Before the
# restructure each meant "did not fail".
NEGATED_PREDICATES: dict[tuple[str, str], str] = {
    ("PrivateFileReadOutcome", "ok"): "isFailed",
    ("PrivateFileRead", "ok"): "isFailed",
    ("FileReadOutcome", "ok"): "isFailed",
    ("FileReadResult", "ok"): "isFailed",
    ("DurableReplaceOutcome", "mayHaveCommitted"): "isFailed",
    ("DurableReplaceResult", "mayHaveCommitted"): "isFailed",
}
# A receiver the file itself declares with the restructured type name was written
# against the restructured stdlib, where `PrivateFileRead.ok()` meant data was read.
# So was every receiver of that type in a project that already spells the new name
# and none of the old API (DeclarationIndex.restructured_private_reads).
RESTRUCTURED_OK_PREDICATES: dict[str, str] = {
    "PrivateFileRead": "isRead",
}

# Predicates only one pre-restructure stdlib class declared. With no class of the
# project declaring the name either, an untyped receiver is that class.
UNIQUE_OLD_PREDICATES: dict[str, tuple[str, str]] = {
    "found": ("PrivateFileReadOutcome", "isRead"),
    "committed": ("DurableReplaceOutcome", "ok"),
    "mayHaveCommitted": ("DurableReplaceOutcome", "!isFailed"),
}

# Stdlib calls whose result type is unique to the method name, typed under the
# pre-restructure name so a `var` initialized from one is migrated from the old API.
KNOWN_CALL_RESULT_TYPES: dict[str, str] = {
    "readRegularChild": "PrivateFileReadOutcome",
    "readRegularChildForLease": "PrivateFileReadOutcome",
}

# `import Library.Crypto;` was one package; it is now a domain of packages. The
# identifiers a file uses choose the imports that replace it.
CRYPTO_DOMAIN_IMPORTS: tuple[tuple[frozenset[str], str], ...] = (
    (frozenset({"SigningKey", "PublicKey", "TrustedKeys", "TrustedKey"}), "Library.Crypto.Keys"),
    (frozenset({"SecureChannel"}), "Library.Crypto.Channel"),
    (frozenset({"Base64"}), "Library.Core.Bytes.Base64"),
    (frozenset({"SystemRandom"}), "Library.Crypto.Primitives.SystemRandom"),
)

# The stdlib classes that keep a zero-argument size(): file objects and worker pools.
SIZED_NON_COLLECTION_TYPES: frozenset[str] = frozenset(
    {"FileSnapshot", "RegularFileSnapshot", "MappedFile", "IWorkerPool", "WorkerPool"}
)

STDLIB_ROOT = Path(__file__).resolve().parents[2] / "src" / "stdlib"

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

# docs/design/gpu-native.md section 2.11: bare `@gpu` kernels and legacy space-separated
# `@gpu <stage>` annotations become `@gpu(<stage>)` call syntax.
GPU_STAGE_WORDS: frozenset[str] = frozenset({"compute", "vertex", "pixel", "stage"})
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
    prelude_imports_removed: int = 0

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
    prelude_imports_removed: int = 0
    quoted_line_warnings: int = 0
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
        required_imports: set[str] | None = None,
        keep_prelude_imports: bool = False,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic], list[MigrationDiagnostic], int]:
        """Rewrite the file's `Library.*` imports. Returns the edits, the diagnostics, the
        unmigrated issues among them, and how many prelude imports were removed."""
        edits: list[TextEdit] = []
        diagnostics: list[MigrationDiagnostic] = []
        unmigrated: list[MigrationDiagnostic] = []
        required = set(required_imports or ())
        if ensure_filesystem_import:
            required.add("Library.System.FileSystem")
        prelude_removed = 0

        seen_modules: set[str] = set()
        last_import_end = 0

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
                if module_path == "Library.Crypto":
                    # One package before the restructure, a domain of packages after it.
                    changed_stmt = True
                    for replacement in cls._crypto_domain_imports(non_import_idents):
                        if replacement not in seen_modules:
                            seen_modules.add(replacement)
                            new_items.append(replacement)
                    if "Sodium" in non_import_idents:
                        diag = MigrationDiagnostic(
                            path=filename,
                            line=span.token.line,
                            col=span.token.col,
                            severity="warning",
                            code="BTRC-MIG001",
                            message=REMOVED_MODULE_REASONS["Library.Crypto.Sodium"],
                        )
                        diagnostics.append(diag)
                        unmigrated.append(diag)
                    continue
                if module_path == "Library.Steam" or module_path.startswith("Library.Steam."):
                    # schiffy91/steam-cli's package is named Steam and keeps the module names.
                    diag = MigrationDiagnostic(
                        path=filename,
                        line=span.token.line,
                        col=span.token.col,
                        severity="warning",
                        code="BTRC-MIG001",
                        message="Library.Steam moved to the standalone package schiffy91/steam-cli; the import now "
                        "names its `Steam` package, which btrc.toml must declare as a dependency",
                    )
                    diagnostics.append(diag)
                    unmigrated.append(diag)
                    changed_stmt = True
                    package_module = "Steam" + module_path[len("Library.Steam") :]
                    if package_module not in seen_modules:
                        seen_modules.add(package_module)
                        new_items.append(package_module)
                    continue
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

                if not keep_prelude_imports and cls._is_stripped_prelude(module_path):
                    changed_stmt = True
                    prelude_removed += 1
                    continue

                rewritten = cls.rewrite_module_path(module_path)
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

        # A FileSystem import also brings Path and the IO helpers into scope.
        if "Library.System.FileSystem" in required and seen_modules & {
            "Library.System.FileSystem",
            "Library.FileSystem",
        }:
            required.discard("Library.System.FileSystem")
        missing = sorted(module for module in required if module not in seen_modules)
        if missing:
            insert_pos = cls._filesystem_import_insertion_point(source, spans, last_import_end)
            for existing in edits:
                if existing.start <= insert_pos < existing.end:
                    insert_pos = existing.end
            prefix = "\n" if insert_pos > 0 and source[insert_pos - 1] != "\n" else ""
            suffix = "\n" if insert_pos == 0 or source[insert_pos : insert_pos + 1] != "\n" else ""
            lines = "\n".join(f"import {module};" for module in missing)
            edits.append(TextEdit(insert_pos, insert_pos, f"{prefix}{lines}{suffix}"))

        return edits, diagnostics, unmigrated, prelude_removed

    @classmethod
    def imported_modules(cls, spans: list[TokenSpan]) -> frozenset[str]:
        modules: set[str] = set()
        for index, span in enumerate(spans):
            if span.token.type is not TokenKind.IMPORT:
                continue
            end = cls._find_statement_end(spans, index)
            if end is not None:
                modules.update(cls._parse_library_import(spans, index, end) or ())
        return frozenset(modules)

    @staticmethod
    def _crypto_domain_imports(identifiers: set[str]) -> list[str]:
        return [module for names, module in CRYPTO_DOMAIN_IMPORTS if names & identifiers]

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
    def _is_stripped_prelude(cls, module_path: str) -> bool:
        # Strings and UTF8 resolve through the Core prelude with no import.
        return module_path in CORE_PRELUDE_MODULES or module_path in STRINGS_PRELUDE_PATHS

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


class DeclarationScopes:
    """The block of one file each declaration is visible in.

    A declaration inside braces is visible to the end of the innermost pair;
    a parameter, or a `for`/`catch` header variable, to the end of the block
    that follows its parentheses; one outside any braces, to the end of the
    file.
    """

    def __init__(self, spans: list[TokenSpan]) -> None:
        self.spans = spans
        self._enclosing: list[int] = []
        self._close: dict[int, int] = {}
        stack: list[int] = []
        for position, span in enumerate(spans):
            self._enclosing.append(stack[-1] if stack else -1)
            kind = span.token.type
            if kind in {TokenKind.LBRACE, TokenKind.LPAREN}:
                stack.append(position)
            elif kind in {TokenKind.RBRACE, TokenKind.RPAREN} and stack:
                self._close[stack.pop()] = position
        for unclosed in stack:
            self._close[unclosed] = len(spans) - 1

    def block_after(self, position: int) -> tuple[int, int] | None:
        """The brace pair that starts at `position`, if one does."""
        if position < len(self.spans) and self.spans[position].token.type is TokenKind.LBRACE:
            return position, self._close[position]
        return None

    def scope(self, position: int) -> tuple[int, int]:
        """The first and last token of the block a declaration at `position` is visible in."""
        opener = self._enclosing[position] if position < len(self._enclosing) else -1
        while opener >= 0 and self.spans[opener].token.type is TokenKind.LPAREN:
            body = self.block_after(self._close[opener] + 1)
            if body is not None:
                return body
            opener = self._enclosing[opener]
        if opener < 0:
            return 0, max(len(self.spans) - 1, 0)
        return opener, self._close[opener]


@dataclass(slots=True)
class ScopedTypeHints:
    """Variable types a file declares, each visible only inside its block.

    A name looked up at a position takes the latest declaration of it whose
    block holds that position, so two functions' `result`s never mix. A view
    for an f-string interpolation looks every name up as of the f-string.
    """

    entries: dict[str, list[tuple[int, int, int, str | None]]] = field(default_factory=dict)
    at: int | None = None

    def declare(self, name: str, position: int, scope: tuple[int, int], type_text: str | None) -> None:
        self.entries.setdefault(name, []).append((position, scope[0], scope[1], type_text))

    def get(self, name: str, position: int) -> str | None:
        where = position if self.at is None else self.at
        found: str | None = None
        for declared, first, last, type_text in self.entries.get(name, ()):
            if declared < where and first <= where <= last:
                found = type_text
        return found

    def nested(self, position: int) -> ScopedTypeHints:
        return ScopedTypeHints(self.entries, position if self.at is None else self.at)


class TypeHintCollector:
    """Collect lightweight intra-file variable/parameter/field type hints."""

    @classmethod
    def collect(cls, spans: list[TokenSpan]) -> tuple[ScopedTypeHints, dict[str, str]]:
        var_types = ScopedTypeHints()
        field_types: dict[str, str] = {}
        scopes = DeclarationScopes(spans)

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
                            var_types.declare(name, after_type, scopes.scope(after_type), type_name)
                            if brace_depth == 1:
                                field_types.setdefault(name, type_name)
            elif kind is TokenKind.VAR and index + 2 < len(spans):
                name_tok = spans[index + 1].token
                eq_tok = spans[index + 2].token
                if name_tok.type is TokenKind.IDENT and eq_tok.type is TokenKind.EQ:
                    # Recorded even when untyped, so it hides an outer name it shadows.
                    inferred = cls._infer_initializer_type(spans, index + 3)
                    var_types.declare(name_tok.value, index + 1, scopes.scope(index + 1), inferred)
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
        if tok.type in {TokenKind.IDENT, TokenKind.SELF}:
            return TypeHintCollector._known_call_result(spans, pos)
        return None

    @staticmethod
    def _known_call_result(spans: list[TokenSpan], pos: int) -> str | None:
        """The type of a `receiver.chain.knownCall(...)` initializer ending its statement."""
        cur = pos
        last_call: str | None = None
        while cur + 1 < len(spans) and spans[cur].token.type in {TokenKind.IDENT, TokenKind.SELF}:
            name = spans[cur].token.value
            cur += 1
            if spans[cur].token.type is TokenKind.LPAREN:
                close = ExpressionMigrator._find_matching_close(spans, cur, TokenKind.LPAREN, TokenKind.RPAREN)
                if close is None:
                    return None
                last_call = name
                cur = close + 1
            else:
                last_call = None
            if cur < len(spans) and spans[cur].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}:
                cur += 1
                continue
            break
        if last_call is None or cur >= len(spans) or spans[cur].token.type is not TokenKind.SEMICOLON:
            return None
        return KNOWN_CALL_RESULT_TYPES.get(last_call)


class ExpressionMigrator:
    """Perform token-safe rewrites on BTRC expressions and statements."""

    @classmethod
    def plan_edits(
        cls,
        spans: list[TokenSpan],
        source: str,
        filename: str,
        var_types: ScopedTypeHints,
        field_types: dict[str, str],
        *,
        offset: int = 0,
        collect_flags: bool = True,
        context: MigrationContext | None = None,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic], bool]:
        edits: list[TextEdit] = []
        flags: list[MigrationDiagnostic] = []
        added_filesystem_usage = False
        context = context or MigrationContext()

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
                        var_types.nested(index),
                        field_types,
                        offset=offset + interp_start,
                        collect_flags=collect_flags,
                        context=context.nested(sub_spans, sub_source, index),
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
                cls._collect_manual_flags(spans, index, filename, flags, context)

            # 2. .len / .len() / .length() / .count() / .size() -> .length
            length_edit = cls._match_length_rewrite(
                spans, index, var_types, field_types, filename, flags, collect_flags, context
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

            # 6. JSONValue.readFile(p) and JSONValue.parse(Path.readAll(p)) -> Path.readJSON(p)
            json_edit = cls._match_json_read_file(spans, index, source)
            if json_edit is not None:
                edits.append(
                    TextEdit(
                        json_edit.start + offset,
                        json_edit.end + offset,
                        json_edit.replacement,
                    )
                )
                # JSONValue.readFile is the form that brings Path into the file.
                added_filesystem_usage = added_filesystem_usage or spans[index + 2].token.value == "readFile"
                continue

            # 7. Renamed stdlib types, enumerators, members and predicates.
            api_edit = ApiMigrator.match(
                spans, index, source, var_types, field_types, filename, flags, collect_flags, context
            )
            if api_edit is not None:
                edits.append(TextEdit(api_edit.start + offset, api_edit.end + offset, api_edit.replacement))
                continue

            # 8. C-octal and decimal file mode literals -> 0o...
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
    def _is_open_data_member(spans: list[TokenSpan], index: int, context: MigrationContext) -> bool:
        """Whether `.data` at `index` is a method call, or a field the receiver's class lets it reach.

        A collection's storage is a field, and private now; a method named `data`,
        or the project's own `data` field, is neither.
        """
        if index + 1 < len(spans) and spans[index + 1].token.type is TokenKind.LPAREN:
            return True
        resolver = context.resolver
        if resolver is None or resolver.index is None:
            return False
        receiver = resolver.receiver_type(index - 1)
        return receiver is not None and resolver.index.declares_open_field(receiver, "data")

    @classmethod
    def _collect_manual_flags(
        cls,
        spans: list[TokenSpan],
        index: int,
        filename: str,
        flags: list[MigrationDiagnostic],
        context: MigrationContext,
    ) -> None:
        span = spans[index]
        tok = span.token
        if (
            index > 0
            and spans[index - 1].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}
            and tok.type is TokenKind.IDENT
            and tok.value == "data"
        ):
            if cls._is_open_data_member(spans, index, context):
                return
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
        elif (
            tok.type is TokenKind.IDENT
            and tok.value.endswith("Outcome")
            and len(tok.value) > len("Outcome")
            and tok.value not in RENAMED_IDENTIFIERS
        ):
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
            close = ExpressionMigrator._find_matching_close(spans, index + 3, TokenKind.LPAREN, TokenKind.RPAREN)
            if close is None or not ApiMigrator._is_statement(spans, index, close):
                flags.append(
                    MigrationDiagnostic(
                        path=filename,
                        line=tok.line,
                        col=tok.col,
                        severity="warning",
                        code="BTRC-MIG008",
                        message="`Console.fatal(...)` was removed; write `throw message;` in its place",
                    )
                )

    @classmethod
    def _match_length_rewrite(
        cls,
        spans: list[TokenSpan],
        index: int,
        var_types: ScopedTypeHints,
        field_types: dict[str, str],
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
        context: MigrationContext | None = None,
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
            resolver = context.resolver if context is not None else None
            if resolver is not None and resolver.index is not None:
                receiver = resolver.receiver_type(index - 1)
                if receiver is not None:
                    is_call = next_span is not None and next_span.token.type is TokenKind.LPAREN
                    if is_call and resolver.index.declares(receiver, "len"):
                        return None
                    if not is_call and resolver.index.declares_open_field(receiver, "len"):
                        return None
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
            if receiver_kind == "unknown" and context is not None:
                receiver_kind = cls._classify_resolved(spans, index - 1, tok.value, context)
            if receiver_kind == "collection":
                return TextEdit(span.start, after_next.end, "length")
            if (
                receiver_kind == "unknown"
                and tok.value == "size"
                and context is not None
                and context.index is not None
                and not context.index.project_declares_zero_arg("size")
            ):
                # No stdlib collection keeps size(); the stdlib's size() methods are on
                # file objects and worker pools, which a typed receiver shows.
                if collect_flags:
                    flags.append(
                        MigrationDiagnostic(
                            path=filename,
                            line=tok.line,
                            col=tok.col,
                            severity="info",
                            code="BTRC-MIG005",
                            message="untyped `.size()` rewritten as `.length`: no class of this project declares "
                            "size(), and no stdlib collection keeps it",
                        )
                    )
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
    def _classify_resolved(spans: list[TokenSpan], dot_index: int, member: str, context: MigrationContext) -> str:
        """Classify a receiver the declaration index types, for `.count()` and `.size()`."""
        resolver = context.resolver
        if resolver is None or resolver.index is None:
            return "unknown"
        resolved = resolver.receiver_type(dot_index)
        if resolved is None:
            return "unknown"
        base = TypeText.split(resolved)[0]
        if base in COLLECTION_LENGTH_TYPES or base == "JSONValue":
            return "collection"
        if base in FILE_OBJECT_TYPES or base in SIZED_NON_COLLECTION_TYPES or resolver.index.declares(resolved, member):
            return "non_collection"
        if resolver.index.member(resolved, "length", call=False) is not None:
            return "collection"
        return "unknown"

    @staticmethod
    def _classify_receiver(
        spans: list[TokenSpan],
        dot_index: int,
        var_types: ScopedTypeHints,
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
            vtype = var_types.get(name, dot_index - 1)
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
        if prev_kind in {TokenKind.LPAREN, TokenKind.COMMA} and cls._is_call_argument(spans, prev_index):
            return True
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

    @classmethod
    def _is_call_argument(cls, spans: list[TokenSpan], index: int) -> bool:
        """Whether `spans[index]` (an open paren or a comma) separates a method or function call's arguments.

        The parameter's declared type fills the literal. A constructor call is left
        alone: a generic class's parameter is a type variable, not a collection.
        """
        open_index = index
        if spans[index].token.type is TokenKind.COMMA:
            depth = 0
            probe = index - 1
            while probe >= 0:
                kind = spans[probe].token.type
                if kind in {TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE}:
                    depth += 1
                elif kind in {TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE}:
                    if depth == 0:
                        break
                    depth -= 1
                elif kind is TokenKind.SEMICOLON:
                    return False
                probe -= 1
            if probe < 0 or spans[probe].token.type is not TokenKind.LPAREN:
                return False
            open_index = probe
        if open_index < 2 or spans[open_index - 1].token.type is not TokenKind.IDENT:
            return False
        callee = spans[open_index - 1].token.value
        is_method = spans[open_index - 2].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}
        return is_method or not callee[:1].isupper()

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
            return TextEdit(spans[index].start, spans[close_paren].end, f"Path.readJSON({arg_text})")
        if (
            spans[index].token.type is TokenKind.IDENT
            and spans[index].token.value == "JSONValue"
            and spans[index + 2].token.value == "parse"
            and index + 8 < len(spans)
            and spans[index + 1].token.type is TokenKind.DOT
            and spans[index + 3].token.type is TokenKind.LPAREN
            and spans[index + 4].token.value == "Path"
            and spans[index + 5].token.type is TokenKind.DOT
            and spans[index + 6].token.value == "readAll"
            and spans[index + 7].token.type is TokenKind.LPAREN
        ):
            inner_close = cls._find_matching_close(spans, index + 7, TokenKind.LPAREN, TokenKind.RPAREN)
            if (
                inner_close is None
                or inner_close + 1 >= len(spans)
                or spans[inner_close + 1].token.type is not TokenKind.RPAREN
            ):
                return None
            if inner_close == index + 8 or cls._has_top_level_comma(spans, index + 8, inner_close):
                return None
            arg_text = source[spans[index + 8].start : spans[inner_close].start].strip()
            return TextEdit(spans[index].start, spans[inner_close + 1].end, f"Path.readJSON({arg_text})")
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


_TYPE_KEYWORDS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.INT,
        TokenKind.LONG,
        TokenKind.SHORT,
        TokenKind.CHAR,
        TokenKind.DOUBLE,
        TokenKind.FLOAT,
        TokenKind.BOOL,
        TokenKind.STRING,
        TokenKind.VOID,
        TokenKind.UNSIGNED,
        TokenKind.SIGNED,
    }
)
_MEMBER_MODIFIERS: frozenset[TokenKind] = frozenset(
    {
        TokenKind.PUBLIC,
        TokenKind.PRIVATE,
        TokenKind.STATIC,
        TokenKind.CLASS,
        TokenKind.ABSTRACT,
        TokenKind.OVERRIDE,
        TokenKind.CONST,
        TokenKind.EXTERN,
        TokenKind.AT_GPU,
        TokenKind.AT_REALTIME,
        TokenKind.AT_UI,
        TokenKind.AT_BLOCKING,
        TokenKind.AT_NOTHROW,
        TokenKind.AT_NOALLOC,
        TokenKind.AT_ALLOC,
        TokenKind.AT_MUST_CLOSE,
    }
)
_COLLECTION_ELEMENT_ARGUMENT: dict[str, int] = {"Vector": 0, "Array": 0, "List": 0, "Set": 0, "Map": 1}


@dataclass(slots=True)
class ClassShape:
    """The members one class or interface declares, as their source spells their types."""

    name: str
    type_params: tuple[str, ...] = ()
    bases: tuple[str, ...] = ()
    fields: dict[str, str] = field(default_factory=dict)
    methods: dict[str, str] = field(default_factory=dict)
    zero_arg_methods: set[str] = field(default_factory=set)
    private_members: set[str] = field(default_factory=set)


class TypeText:
    """Split and substitute the type spellings a declaration scan records."""

    @staticmethod
    def normalize(text: str) -> str:
        text = re.sub(r"\s+", " ", text.strip())
        text = re.sub(r"\s*([<>,*])\s*", r"\1", text)
        return text.rstrip("?").replace("?", "")

    @staticmethod
    def split(text: str) -> tuple[str, tuple[str, ...]]:
        """`Map<string,Vector<int>>` -> ("Map", ("string", "Vector<int>"))."""
        if "<" not in text or not text.endswith(">"):
            return text, ()
        base, inner = text[: text.index("<")], text[text.index("<") + 1 : -1]
        arguments: list[str] = []
        depth = 0
        current = ""
        for character in inner:
            if character == "<":
                depth += 1
            elif character == ">":
                depth -= 1
            if character == "," and depth == 0:
                arguments.append(current)
                current = ""
                continue
            current += character
        if current:
            arguments.append(current)
        return base, tuple(arguments)

    @staticmethod
    def substitute(text: str, parameters: tuple[str, ...], arguments: tuple[str, ...]) -> str:
        if not parameters or len(parameters) != len(arguments):
            return text
        mapping = dict(zip(parameters, arguments, strict=True))
        return re.sub(r"\b[A-Za-z_][A-Za-z0-9_]*\b", lambda match: mapping.get(match.group(0), match.group(0)), text)


class DeclarationIndex:
    """Classes, fields, methods and functions the migrated project and the stdlib declare.

    The project's own files are scanned once per run. A stdlib class is scanned
    on first use, from the file `src/stdlib/btrc.symbols` names for it, so a
    receiver typed in another module or by a stdlib accessor can be resolved.
    """

    def __init__(self, tokenizer: SourceTokenizer | None = None, *, stdlib_root: Path | None = STDLIB_ROOT) -> None:
        self._tokenizer = tokenizer or SourceTokenizer()
        self.classes: dict[str, ClassShape] = {}
        self.functions: dict[str, str] = {}
        self._stdlib_root = stdlib_root
        self._stdlib_files: dict[str, Path] | None = None
        self._stdlib_scanned: set[Path] = set()
        self._stdlib_classes: dict[str, ClassShape] = {}
        self._stdlib_functions: dict[str, str] = {}
        # Which PrivateFileRead the project's sources spell, before migration.
        self._spells_private_read = False
        self._spells_old_private_read = False
        self._calls_found = False

    def add_source(self, source: str, filename: str) -> None:
        try:
            spans = self._tokenizer.tokenize_with_spans(source, filename)
        except LexerError:
            return
        DeclarationScanner(spans, source).scan(self.classes, self.functions)
        for position, span in enumerate(spans):
            if span.token.type is not TokenKind.IDENT:
                continue
            self._spells_private_read = self._spells_private_read or span.token.value == "PrivateFileRead"
            self._spells_old_private_read = (
                self._spells_old_private_read or span.token.value == "PrivateFileReadOutcome"
            )
            self._calls_found = self._calls_found or (
                span.token.value == "found"
                and 0 < position < len(spans) - 2
                and spans[position - 1].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}
                and spans[position + 1].token.type is TokenKind.LPAREN
                and spans[position + 2].token.type is TokenKind.RPAREN
            )

    def restructured_private_reads(self) -> bool:
        """Whether the project already reads private files through the restructured `PrivateFileRead`.

        It spells `PrivateFileRead` and never the old `PrivateFileReadOutcome`, nor calls a
        `found()` that only the old class declared. Its `ok()` on such a read was written when
        `ok()` meant data was read, however the receiver is typed: a declaration, a project
        method's return type, or `readRegularChild`.
        """
        old_found = self._calls_found and not self.project_declares_zero_arg("found")
        return self._spells_private_read and not self._spells_old_private_read and not old_found

    def project_declares_zero_arg(self, method: str) -> bool:
        return any(method in shape.zero_arg_methods for shape in self.classes.values())

    def class_shape(self, name: str) -> ClassShape | None:
        shape = self.classes.get(name)
        if shape is not None:
            return shape
        self._load_stdlib(name)
        return self._stdlib_classes.get(name)

    def is_class(self, name: str) -> bool:
        return self.class_shape(name) is not None

    def function(self, name: str) -> str | None:
        if name in self.functions:
            return self.functions[name]
        self._load_stdlib(name)
        return self._stdlib_functions.get(name)

    def member(self, type_text: str, member: str, *, call: bool) -> str | None:
        """The type of `<value of type_text>.member`, or of the call when `call`."""
        base, arguments = TypeText.split(type_text)
        pending = [(base, arguments)]
        seen: set[str] = set()
        while pending:
            name, args = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            shape = self.class_shape(name)
            if shape is None:
                continue
            table = shape.methods if call else shape.fields
            found = table.get(member)
            if found is None and not call:
                found = shape.methods.get(member) if member in shape.zero_arg_methods else None
            if found is not None:
                return TypeText.substitute(found, shape.type_params, args)
            pending.extend((TypeText.split(parent)[0], ()) for parent in shape.bases)
        return None

    def declares_open_field(self, type_text: str, name: str) -> bool:
        """Whether a value of the type has a field `name` its user may reach.

        A project class's own fields count whatever their access, since its code
        reaches them; a stdlib class's count only when public.
        """
        pending = [TypeText.split(type_text)[0]]
        seen: set[str] = set()
        while pending:
            class_name = pending.pop()
            if class_name in seen:
                continue
            seen.add(class_name)
            shape = self.class_shape(class_name)
            if shape is None:
                continue
            if name in shape.fields:
                return class_name in self.classes or name not in shape.private_members
            pending.extend(TypeText.split(parent)[0] for parent in shape.bases)
        return False

    def declares(self, type_text: str, member: str) -> bool:
        """Whether the type, or a base it names, declares a zero-argument method `member`."""
        pending = [TypeText.split(type_text)[0]]
        seen: set[str] = set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            shape = self.class_shape(name)
            if shape is None:
                continue
            if member in shape.zero_arg_methods:
                return True
            pending.extend(TypeText.split(parent)[0] for parent in shape.bases)
        return False

    def _load_stdlib(self, name: str) -> None:
        if self._stdlib_root is None:
            return
        if self._stdlib_files is None:
            self._stdlib_files = {}
            symbols = self._stdlib_root / "btrc.symbols"
            with contextlib.suppress(OSError):
                for line in symbols.read_text(encoding="utf-8").splitlines()[1:]:
                    symbol, _, relative = line.partition("\t")
                    if relative:
                        self._stdlib_files[symbol] = self._stdlib_root / relative
        path = self._stdlib_files.get(name)
        if path is None or path in self._stdlib_scanned:
            return
        self._stdlib_scanned.add(path)
        try:
            source = path.read_text(encoding="utf-8")
            spans = self._tokenizer.tokenize_with_spans(source, os.fspath(path))
        except OSError, LexerError:
            return
        DeclarationScanner(spans, source).scan(self._stdlib_classes, self._stdlib_functions)


class DeclarationScanner:
    """Read class members and top-level functions from one file's tokens."""

    def __init__(self, spans: list[TokenSpan], source: str) -> None:
        self.spans = spans
        self.source = source

    def scan(self, classes: dict[str, ClassShape], functions: dict[str, str]) -> None:
        spans = self.spans
        index = 0
        while index < len(spans) - 1:
            kind = spans[index].token.type
            if kind in {TokenKind.CLASS, TokenKind.INTERFACE} and self._is_type_declaration(index):
                index = self._scan_class(index, classes)
                continue
            if kind is TokenKind.LBRACE:
                close = ExpressionMigrator._find_matching_close(spans, index, TokenKind.LBRACE, TokenKind.RBRACE)
                index = len(spans) if close is None else close + 1
                continue
            member = self._member(index)
            if member is not None:
                name, type_text, is_call, _, _, end = member
                if is_call:
                    functions.setdefault(name, type_text)
                index = end
                continue
            index += 1

    def _is_type_declaration(self, index: int) -> bool:
        spans = self.spans
        if index + 1 >= len(spans) or spans[index + 1].token.type is not TokenKind.IDENT:
            return False
        after = index + 2
        if after < len(spans) and spans[after].token.type is TokenKind.LT:
            close = ExpressionMigrator._find_matching_angles_end(spans, after)
            if close is None:
                return False
            after = close + 1
        return after < len(spans) and spans[after].token.type in {
            TokenKind.LBRACE,
            TokenKind.EXTENDS,
            TokenKind.IMPLEMENTS,
            TokenKind.COLON,
        }

    def _scan_class(self, index: int, classes: dict[str, ClassShape]) -> int:
        spans = self.spans
        name = spans[index + 1].token.value
        cursor = index + 2
        type_params: tuple[str, ...] = ()
        if spans[cursor].token.type is TokenKind.LT:
            close = ExpressionMigrator._find_matching_angles_end(spans, cursor)
            if close is None:
                return cursor
            type_params = tuple(
                span.token.value for span in spans[cursor + 1 : close] if span.token.type is TokenKind.IDENT
            )
            cursor = close + 1
        bases: list[str] = []
        while cursor < len(spans) and spans[cursor].token.type is not TokenKind.LBRACE:
            if spans[cursor].token.type is TokenKind.IDENT:
                bases.append(spans[cursor].token.value)
            if spans[cursor].token.type in {TokenKind.SEMICOLON, TokenKind.EOF}:
                return cursor + 1
            cursor += 1
        close = ExpressionMigrator._find_matching_close(spans, cursor, TokenKind.LBRACE, TokenKind.RBRACE)
        if close is None:
            return len(spans)
        shape = classes.setdefault(name, ClassShape(name, type_params, tuple(bases)))
        member_index = cursor + 1
        while member_index < close:
            if spans[member_index].token.type is TokenKind.LBRACE:
                inner = ExpressionMigrator._find_matching_close(spans, member_index, TokenKind.LBRACE, TokenKind.RBRACE)
                member_index = close if inner is None else inner + 1
                continue
            member = self._member(member_index, limit=close)
            if member is None:
                member_index += 1
                continue
            member_name, type_text, is_call, zero_arg, private, end = member
            if is_call:
                shape.methods.setdefault(member_name, type_text)
                if zero_arg:
                    shape.zero_arg_methods.add(member_name)
            else:
                if member_name not in shape.fields and private:
                    shape.private_members.add(member_name)
                shape.fields.setdefault(member_name, type_text)
            member_index = end
        return close + 1

    def _member(self, index: int, limit: int | None = None) -> tuple[str, str, bool, bool, bool, int] | None:
        """`[modifiers] Type name (...)|=|;|{` at `index`: name, type, call, zero-arg, private, next index."""
        spans = self.spans
        stop = len(spans) - 1 if limit is None else limit
        if (
            index > 0
            and spans[index - 1].token.type
            not in {
                TokenKind.SEMICOLON,
                TokenKind.LBRACE,
                TokenKind.RBRACE,
                TokenKind.PREPROCESSOR,
            }
            | _MEMBER_MODIFIERS
        ):
            return None
        cursor = index
        while cursor < stop and spans[cursor].token.type in _MEMBER_MODIFIERS:
            cursor += 1
        private = any(spans[modifier].token.type is TokenKind.PRIVATE for modifier in range(index, cursor))
        type_start = cursor
        if cursor >= stop or (
            spans[cursor].token.type is not TokenKind.IDENT and spans[cursor].token.type not in _TYPE_KEYWORDS
        ):
            return None
        while cursor < stop and spans[cursor].token.type in _TYPE_KEYWORDS:
            cursor += 1
        if cursor == type_start:
            cursor += 1
        if cursor < stop and spans[cursor].token.type is TokenKind.LT:
            close = ExpressionMigrator._find_matching_angles_end(spans, cursor)
            if close is None:
                return None
            cursor = close + 1
        while cursor < stop and spans[cursor].token.type in {TokenKind.QUESTION, TokenKind.STAR}:
            cursor += 1
        if cursor >= stop or spans[cursor].token.type is not TokenKind.IDENT:
            return None
        type_text = TypeText.normalize(self.source[spans[type_start].start : spans[cursor - 1].end])
        name = spans[cursor].token.value
        after = cursor + 1
        if after > stop:
            return None
        follower = spans[after].token.type
        if follower is TokenKind.LPAREN:
            close = ExpressionMigrator._find_matching_close(spans, after, TokenKind.LPAREN, TokenKind.RPAREN)
            if close is None:
                return None
            zero_arg = close == after + 1
            end = close + 1
            if end < len(spans) and spans[end].token.type is TokenKind.LBRACE:
                body = ExpressionMigrator._find_matching_close(spans, end, TokenKind.LBRACE, TokenKind.RBRACE)
                end = len(spans) if body is None else body + 1
            return name, type_text, True, zero_arg, private, end
        if follower in {TokenKind.EQ, TokenKind.SEMICOLON}:
            end = after
            while end < len(spans) and spans[end].token.type not in {TokenKind.SEMICOLON, TokenKind.EOF}:
                if spans[end].token.type in {TokenKind.LBRACE, TokenKind.LBRACKET, TokenKind.LPAREN}:
                    open_kind = spans[end].token.type
                    close_kind = {
                        TokenKind.LBRACE: TokenKind.RBRACE,
                        TokenKind.LBRACKET: TokenKind.RBRACKET,
                        TokenKind.LPAREN: TokenKind.RPAREN,
                    }[open_kind]
                    matched = ExpressionMigrator._find_matching_close(spans, end, open_kind, close_kind)
                    end = len(spans) if matched is None else matched
                end += 1
            return name, type_text, False, False, private, end + 1
        if follower is TokenKind.LBRACE:
            body = ExpressionMigrator._find_matching_close(spans, after, TokenKind.LBRACE, TokenKind.RBRACE)
            return name, type_text, False, False, private, len(spans) if body is None else body + 1
        return None


class TypeResolver:
    """Type the receiver of a member access from the file's declarations and a declaration index."""

    def __init__(
        self,
        spans: list[TokenSpan],
        source: str,
        index: DeclarationIndex | None,
        *,
        outer: tuple[TypeResolver, int] | None = None,
    ) -> None:
        self.spans = spans
        self.source = source
        self.index = index
        # An f-string interpolation's resolver: names it does not declare are the
        # enclosing file's, as of the f-string's position there.
        self.outer = outer
        # (token index, name, declared type or None, initializer start or None, element-of start or None)
        self._declarations: list[tuple[int, str, str | None, int | None, tuple[int, int] | None]] = []
        # The block each declaration is visible in, by its token index.
        self._visible: dict[int, tuple[int, int]] = {}
        self._classes: list[tuple[int, int, str]] = []
        self._resolving: set[int] = set()
        if index is not None:
            self._collect()

    def _collect(self) -> None:
        spans = self.spans
        scopes = DeclarationScopes(spans)
        for position in range(len(spans) - 1):
            kind = spans[position].token.type
            if kind in {TokenKind.CLASS, TokenKind.INTERFACE} and position + 1 < len(spans):
                scanner = DeclarationScanner(spans, self.source)
                if scanner._is_type_declaration(position):
                    brace = position + 2
                    while brace < len(spans) and spans[brace].token.type is not TokenKind.LBRACE:
                        brace += 1
                    close = ExpressionMigrator._find_matching_close(spans, brace, TokenKind.LBRACE, TokenKind.RBRACE)
                    if close is not None:
                        self._classes.append((brace, close, spans[position + 1].token.value))
                    continue
            if kind is TokenKind.VAR and position + 2 < len(spans):
                if spans[position + 1].token.type is TokenKind.IDENT and spans[position + 2].token.type is TokenKind.EQ:
                    self._declarations.append((position + 1, spans[position + 1].token.value, None, position + 3, None))
                    self._visible[position + 1] = scopes.scope(position + 1)
                continue
            if kind is TokenKind.FOR and position + 3 < len(spans):
                if spans[position + 1].token.type is TokenKind.IDENT and spans[position + 2].token.type is TokenKind.IN:
                    end = position + 3
                    while end < len(spans) and spans[end].token.type not in {TokenKind.LBRACE, TokenKind.EOF}:
                        end += 1
                    self._declarations.append(
                        (position + 1, spans[position + 1].token.value, None, None, (position + 3, end))
                    )
                    self._visible[position + 1] = scopes.block_after(end) or scopes.scope(position + 1)
                continue
            if kind is TokenKind.IDENT or kind in _TYPE_KEYWORDS:
                declared = self._typed_declaration(position)
                if declared is not None:
                    name_index, type_text = declared
                    self._declarations.append((name_index, spans[name_index].token.value, type_text, None, None))
                    self._visible[name_index] = scopes.scope(name_index)

    def _typed_declaration(self, position: int) -> tuple[int, str] | None:
        spans = self.spans
        if (
            position > 0
            and spans[position - 1].token.type
            in {
                TokenKind.DOT,
                TokenKind.QUESTION_DOT,
                TokenKind.ARROW,
                TokenKind.IDENT,
                TokenKind.RPAREN,
                TokenKind.RBRACKET,
            }
            | _TYPE_KEYWORDS
        ):
            return None
        cursor = position
        while cursor < len(spans) and spans[cursor].token.type in _TYPE_KEYWORDS:
            cursor += 1
        if cursor == position:
            cursor += 1
        if cursor < len(spans) and spans[cursor].token.type is TokenKind.LT:
            close = ExpressionMigrator._find_matching_angles_end(spans, cursor)
            if close is None:
                return None
            cursor = close + 1
        while cursor < len(spans) and spans[cursor].token.type in {TokenKind.QUESTION, TokenKind.STAR}:
            cursor += 1
        if cursor + 1 >= len(spans) or spans[cursor].token.type is not TokenKind.IDENT:
            return None
        if spans[cursor + 1].token.type not in {TokenKind.EQ, TokenKind.SEMICOLON, TokenKind.COMMA, TokenKind.RPAREN}:
            return None
        return cursor, TypeText.normalize(self.source[spans[position].start : spans[cursor - 1].end])

    def declared_type(self, name: str, before: int) -> str | None:
        """The type the file spells for the latest declaration of `name` before `before`."""
        latest = self._latest(name, before)
        if latest is None:
            return None if self.outer is None else self.outer[0].declared_type(name, self.outer[1])
        return latest[2]

    def _latest(self, name: str, before: int) -> tuple[int, str, str | None, int | None, tuple[int, int] | None] | None:
        """The latest declaration of `name` before `before` whose block holds `before`."""
        found = None
        for declaration in self._declarations:
            if declaration[0] >= before:
                break
            first, last = self._visible.get(declaration[0], (0, len(self.spans)))
            if declaration[1] == name and first <= before <= last:
                found = declaration
        return found

    def enclosing_class(self, position: int) -> str | None:
        if self.outer is not None:
            return self.outer[0].enclosing_class(self.outer[1])
        inside = [entry for entry in self._classes if entry[0] < position < entry[1]]
        return max(inside, key=lambda entry: entry[0])[2] if inside else None

    def nested(self, spans: list[TokenSpan], source: str, position: int) -> TypeResolver:
        return TypeResolver(spans, source, self.index, outer=(self, position))

    def receiver_type(self, dot_index: int) -> str | None:
        """The type of the expression that ends just before `spans[dot_index]`."""
        if self.index is None or dot_index <= 0:
            return None
        start = ExpressionMigrator._find_postfix_start(self.spans, dot_index - 1)
        if start is None:
            return None
        if start > 0 and self.spans[start - 1].token.type is TokenKind.NEW:
            start -= 1
        return self.expression_type(start, dot_index)

    def expression_type(self, start: int, end: int) -> str | None:
        spans = self.spans
        index = self.index
        if index is None or start >= end:
            return None
        tok = spans[start].token
        cursor = start + 1
        current: str | None
        static: str | None = None
        if tok.type is TokenKind.SELF:
            current = self.enclosing_class(start)
        elif tok.type is TokenKind.NEW:
            if start + 1 >= end:
                return None
            type_start = start + 1
            cursor = type_start + 1
            if cursor < end and spans[cursor].token.type is TokenKind.LT:
                close = ExpressionMigrator._find_matching_angles_end(spans, cursor)
                if close is None:
                    return None
                cursor = close + 1
            current = TypeText.normalize(self.source[spans[type_start].start : spans[cursor - 1].end])
            if cursor < end and spans[cursor].token.type is TokenKind.LPAREN:
                close = ExpressionMigrator._find_matching_close(spans, cursor, TokenKind.LPAREN, TokenKind.RPAREN)
                if close is None:
                    return None
                cursor = close + 1
        elif tok.type in {TokenKind.STRING_LIT, TokenKind.FSTRING_LIT}:
            current = "string"
        elif tok.type is TokenKind.LBRACKET:
            current = "Vector"
            close = ExpressionMigrator._find_matching_close(spans, start, TokenKind.LBRACKET, TokenKind.RBRACKET)
            if close is None:
                return None
            cursor = close + 1
        elif tok.type is TokenKind.IDENT:
            name = tok.value
            if cursor < end and spans[cursor].token.type is TokenKind.LPAREN:
                close = ExpressionMigrator._find_matching_close(spans, cursor, TokenKind.LPAREN, TokenKind.RPAREN)
                if close is None:
                    return None
                current = name if index.is_class(name) else index.function(name)
                cursor = close + 1
            elif cursor < end and spans[cursor].token.type is TokenKind.LT and index.is_class(name):
                close = ExpressionMigrator._find_matching_angles_end(spans, cursor)
                if close is None:
                    return None
                current = TypeText.normalize(self.source[spans[start].start : spans[close].end])
                cursor = close + 1
                if cursor < end and spans[cursor].token.type is TokenKind.LPAREN:
                    paren = ExpressionMigrator._find_matching_close(spans, cursor, TokenKind.LPAREN, TokenKind.RPAREN)
                    if paren is None:
                        return None
                    cursor = paren + 1
            else:
                current = self.variable_type(name, start)
                if current is None and name[:1].isupper() and index.is_class(name):
                    static = name
        else:
            return None
        while cursor < end:
            kind = spans[cursor].token.type
            if kind in {TokenKind.DOT, TokenKind.QUESTION_DOT} and cursor + 1 < end:
                member = spans[cursor + 1].token.value
                cursor += 2
                call = cursor < end and spans[cursor].token.type is TokenKind.LPAREN
                if call:
                    close = ExpressionMigrator._find_matching_close(spans, cursor, TokenKind.LPAREN, TokenKind.RPAREN)
                    if close is None:
                        return None
                    cursor = close + 1
                owner = static if static is not None else current
                static = None
                current = None if owner is None else index.member(owner, member, call=call)
            elif kind is TokenKind.LBRACKET:
                close = ExpressionMigrator._find_matching_close(spans, cursor, TokenKind.LBRACKET, TokenKind.RBRACKET)
                if close is None:
                    return None
                cursor = close + 1
                current = None if current is None else self.element_type(current)
            else:
                return None
            if current is None:
                return None
        return current if static is None else None

    def variable_type(self, name: str, before: int) -> str | None:
        latest = self._latest(name, before)
        if latest is None:
            return None if self.outer is None else self.outer[0].variable_type(name, self.outer[1])
        position, _, declared, initializer, element_of = latest
        if declared is not None:
            return declared
        if position in self._resolving:
            return None
        self._resolving.add(position)
        try:
            if initializer is not None:
                end = initializer
                depth = 0
                while end < len(self.spans):
                    kind = self.spans[end].token.type
                    if kind in {TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE}:
                        depth += 1
                    elif kind in {TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE}:
                        depth -= 1
                    elif kind in {TokenKind.SEMICOLON, TokenKind.EOF} and depth <= 0:
                        break
                    end += 1
                return self.expression_type(initializer, end)
            if element_of is not None:
                collection = self.expression_type(*element_of)
                return None if collection is None else self.element_type(collection)
        finally:
            self._resolving.discard(position)
        return None

    @staticmethod
    def element_type(type_text: str) -> str | None:
        base, arguments = TypeText.split(type_text)
        if base == "JSONValue":
            return "JSONValue"
        if base == "string":
            return "char"
        position = _COLLECTION_ELEMENT_ARGUMENT.get(base)
        if position is None or position >= len(arguments):
            return None
        return arguments[position]


@dataclass(slots=True)
class MigrationContext:
    """What one file's rewrites know beyond its tokens, and what they ask the import pass for."""

    resolver: TypeResolver | None = None
    index: DeclarationIndex | None = None
    # Module paths the file imported before migration.
    imports: frozenset[str] = frozenset()
    # Imports a rewrite introduced a need for.
    required_imports: set[str] = field(default_factory=set)

    def nested(self, spans: list[TokenSpan], source: str, position: int) -> MigrationContext:
        resolver = None if self.resolver is None else self.resolver.nested(spans, source, position)
        return MigrationContext(resolver, self.index, self.imports, self.required_imports)


class ApiMigrator:
    """Rewrite stdlib names the restructure renamed or removed, keeping each call's old meaning."""

    @classmethod
    def match(
        cls,
        spans: list[TokenSpan],
        index: int,
        source: str,
        var_types: ScopedTypeHints,
        field_types: dict[str, str],
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
        context: MigrationContext | None = None,
    ) -> TextEdit | None:
        context = context or MigrationContext()
        tok = spans[index].token
        if tok.type is not TokenKind.IDENT:
            return None
        previous = spans[index - 1].token.type if index > 0 else None
        if previous is TokenKind.ARROW:
            return None
        if previous not in {TokenKind.DOT, TokenKind.QUESTION_DOT}:
            for matcher in (cls._match_static_member, cls._match_imported_member):
                edit = matcher(spans, index, context)
                if edit is not None:
                    return edit
            statement_edit = cls._match_statement_call(spans, index, source, filename, flags, collect_flags, context)
            if statement_edit is not None:
                return statement_edit
            renamed = RENAMED_IDENTIFIERS.get(tok.value)
            if renamed is not None:
                return TextEdit(spans[index].start, spans[index].end, renamed)
            if collect_flags:
                cls._flag_removed(spans, index, filename, flags)
            return None
        member_edit = cls._match_field(spans, index, source, var_types, field_types, context)
        if member_edit is not None:
            return member_edit
        return cls._match_predicate(
            spans, index, source, var_types, field_types, filename, flags, collect_flags, context
        )

    @staticmethod
    def _match_static_member(spans: list[TokenSpan], index: int, context: MigrationContext) -> TextEdit | None:
        if index + 2 >= len(spans) or spans[index + 1].token.type is not TokenKind.DOT:
            return None
        member = spans[index + 2].token
        if member.type is not TokenKind.IDENT:
            return None
        owner = spans[index].token.value
        replacement = RENAMED_STATIC_MEMBERS.get((owner, member.value))
        if replacement is None:
            return None
        if replacement.startswith("FileSystem.") and owner != "FileSystem":
            context.required_imports.add("Library.System.FileSystem")
        return TextEdit(spans[index].start, spans[index + 2].end, replacement)

    @staticmethod
    def _match_imported_member(spans: list[TokenSpan], index: int, context: MigrationContext) -> TextEdit | None:
        if index + 2 >= len(spans) or spans[index + 1].token.type is not TokenKind.DOT:
            return None
        rule = RENAMED_IMPORTED_MEMBERS.get((spans[index].token.value, spans[index + 2].token.value))
        if rule is None or rule[0] not in context.imports:
            return None
        return TextEdit(spans[index].start, spans[index + 2].end, rule[1])

    @classmethod
    def _match_statement_call(
        cls,
        spans: list[TokenSpan],
        index: int,
        source: str,
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
        context: MigrationContext,
    ) -> TextEdit | None:
        """Whole-call rewrites: `Class.member(arguments)` spans the edit."""
        if index + 3 >= len(spans) or spans[index + 1].token.type is not TokenKind.DOT:
            return None
        owner = spans[index].token.value
        member = spans[index + 2].token.value
        if spans[index + 3].token.type is not TokenKind.LPAREN:
            return None
        close = ExpressionMigrator._find_matching_close(spans, index + 3, TokenKind.LPAREN, TokenKind.RPAREN)
        if close is None:
            return None
        arguments = source[spans[index + 3].end : spans[close].start].strip()
        statement = cls._is_statement(spans, index, close)
        tok = spans[index].token
        if (owner, member) == ("ChildProcessExecutable", "resolve"):
            return TextEdit(spans[index].start, spans[close].end, f'(ChildProcess.findExecutable({arguments}) ?? "")')
        if (owner, member) == ("Console", "fatal") and statement and arguments:
            if collect_flags:
                cls._flag(
                    flags,
                    filename,
                    tok,
                    f"`Console.fatal(...)` was removed; rewritten as `throw {arguments};`, which a caller can catch "
                    "and which runs destructors and `finally` blocks",
                )
            return TextEdit(spans[index].start, spans[close + 1].end, f"throw {arguments};")
        if owner == "Sodium":
            if member == "require" and statement and not arguments:
                edit = ImportMigrator._delete_statement_edit(source, spans[index].start, spans[close + 1].end)
                if collect_flags:
                    cls._flag(
                        flags,
                        filename,
                        tok,
                        "`Sodium.require()` was removed with libsodium; the restructured primitives need no setup",
                        severity="info",
                    )
                return edit
            if member == "randomBytes" and arguments:
                context.required_imports.add("Library.Crypto.Primitives.SystemRandom")
                return TextEdit(spans[index].start, spans[close].end, f"SystemRandom.bytes({arguments})")
        return None

    @staticmethod
    def _is_statement(spans: list[TokenSpan], index: int, close: int) -> bool:
        if close + 1 >= len(spans) or spans[close + 1].token.type is not TokenKind.SEMICOLON:
            return False
        return index == 0 or spans[index - 1].token.type in {
            TokenKind.SEMICOLON,
            TokenKind.LBRACE,
            TokenKind.RBRACE,
            TokenKind.RPAREN,
            TokenKind.ELSE,
            TokenKind.COLON,
        }

    @classmethod
    def _flag_removed(cls, spans: list[TokenSpan], index: int, filename: str, flags: list[MigrationDiagnostic]) -> None:
        tok = spans[index].token
        message = REMOVED_IDENTIFIER_REPLACEMENTS.get(tok.value)
        if message is None and index + 2 < len(spans) and spans[index + 1].token.type is TokenKind.DOT:
            message = REMOVED_MEMBER_REPLACEMENTS.get((tok.value, spans[index + 2].token.value))
            if (
                message is None
                and tok.value == "Sodium"
                and spans[index + 2].token.value not in {"require", "randomBytes"}
            ):
                message = (
                    f"`Sodium.{spans[index + 2].token.value}` was retired with libsodium; use Library.Crypto.Keys "
                    "(SigningKey, TrustedKeys), Library.Crypto.Channel (SecureChannel) or "
                    "Library.Crypto.Primitives (SystemRandom.bytes(n))"
                )
        if message is not None:
            cls._flag(flags, filename, tok, message, code="BTRC-MIG008")

    @classmethod
    def _match_field(
        cls,
        spans: list[TokenSpan],
        index: int,
        source: str,
        var_types: ScopedTypeHints,
        field_types: dict[str, str],
        context: MigrationContext,
    ) -> TextEdit | None:
        """`<HTTPServer>.fd` is private; its listening test and descriptor are methods."""
        if spans[index].token.value != "fd" or index + 1 >= len(spans):
            return None
        if spans[index + 1].token.type in {TokenKind.LPAREN} | ASSIGNMENT_TOKENS:
            return None
        if cls.receiver_type(spans, index - 1, var_types, field_types, context) != "HTTPServer":
            return None
        start = ExpressionMigrator._find_postfix_start(spans, index - 2)
        if start is None:
            return None
        receiver = source[spans[start].start : spans[index - 1].start]
        if (
            index + 2 < len(spans)
            and spans[index + 2].token.type is TokenKind.INT_LIT
            and spans[index + 2].token.value == "0"
        ):
            comparison = spans[index + 1].token.type
            if comparison is TokenKind.GT_EQ:
                return TextEdit(spans[start].start, spans[index + 2].end, f"{receiver}.isListening()")
            if comparison is TokenKind.LT:
                return TextEdit(spans[start].start, spans[index + 2].end, f"!{receiver}.isListening()")
        return TextEdit(spans[index].start, spans[index].end, "handle()")

    @classmethod
    def _match_predicate(
        cls,
        spans: list[TokenSpan],
        index: int,
        source: str,
        var_types: ScopedTypeHints,
        field_types: dict[str, str],
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
        context: MigrationContext,
    ) -> TextEdit | None:
        tok = spans[index].token
        if not (
            index + 2 < len(spans)
            and spans[index + 1].token.type is TokenKind.LPAREN
            and spans[index + 2].token.type is TokenKind.RPAREN
        ):
            return None
        receiver_type = cls.receiver_type(spans, index - 1, var_types, field_types, context)
        if receiver_type is None:
            return cls._match_unique_predicate(spans, index, source, filename, flags, collect_flags, context)
        renamed = RENAMED_PREDICATES.get((receiver_type, tok.value))
        if renamed is not None:
            return TextEdit(spans[index].start, spans[index + 2].end, f"{renamed}()")
        # A receiver typed under the old name (by `readRegularChild`) is the new type in a
        # project that only spells the new one.
        current_type = RENAMED_IDENTIFIERS.get(receiver_type, receiver_type)
        restructured = RESTRUCTURED_OK_PREDICATES.get(current_type)
        if (
            tok.value == "ok"
            and restructured is not None
            and (
                (current_type == receiver_type and cls._declared_as(spans, index - 1, receiver_type, context))
                or (context.index is not None and context.index.restructured_private_reads())
            )
        ):
            if collect_flags:
                cls._flag(
                    flags,
                    filename,
                    tok,
                    f"`{current_type}.ok()` was removed; on the restructured stdlib it meant `{restructured}()`, "
                    "which replaces it here. Before the restructure it meant the read did not fail.",
                )
            return TextEdit(spans[index].start, spans[index + 2].end, f"{restructured}()")
        failed = NEGATED_PREDICATES.get((receiver_type, tok.value))
        if failed is None:
            return None
        return cls._negated(spans, index, source, receiver_type, failed, filename, flags, collect_flags)

    @classmethod
    def _match_unique_predicate(
        cls,
        spans: list[TokenSpan],
        index: int,
        source: str,
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
        context: MigrationContext,
    ) -> TextEdit | None:
        tok = spans[index].token
        unique = UNIQUE_OLD_PREDICATES.get(tok.value)
        if unique is None or context.index is None or context.index.project_declares_zero_arg(tok.value):
            return None
        owner, replacement = unique
        if replacement.startswith("!"):
            return cls._negated(spans, index, source, owner, replacement[1:], filename, flags, collect_flags)
        if collect_flags:
            cls._flag(
                flags,
                filename,
                tok,
                f"`.{tok.value}()` is rewritten as `.{replacement}()`: only `{owner}` declared it, and no class "
                "of this project does",
                severity="info",
            )
        return TextEdit(spans[index].start, spans[index + 2].end, f"{replacement}()")

    @classmethod
    def _negated(
        cls,
        spans: list[TokenSpan],
        index: int,
        source: str,
        receiver_type: str,
        failed: str,
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
    ) -> TextEdit | None:
        tok = spans[index].token
        start = ExpressionMigrator._find_postfix_start(spans, index - 2)
        if start is None:
            return None
        receiver = source[spans[start].start : spans[index - 1].start]
        negated = (
            start > 0
            and spans[start - 1].token.type is TokenKind.BANG
            and ExpressionMigrator._is_unary_prefix(spans, start - 1)
        )
        if collect_flags:
            cls._flag(
                flags,
                filename,
                tok,
                f"`{receiver_type}.{tok.value}()` meant the operation did not fail and was removed; rewritten as "
                f"`{'' if negated else '!'}{receiver}.{failed}()`",
            )
        if negated:
            return TextEdit(spans[start - 1].start, spans[index + 2].end, f"{receiver}.{failed}()")
        return TextEdit(spans[start].start, spans[index + 2].end, f"!{receiver}.{failed}()")

    @staticmethod
    def _declared_as(spans: list[TokenSpan], dot_index: int, type_name: str, context: MigrationContext) -> bool:
        """Whether the receiver is a local the file itself declares as `type_name`."""
        if dot_index <= 0 or spans[dot_index - 1].token.type is not TokenKind.IDENT:
            return False
        if dot_index >= 2 and spans[dot_index - 2].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}:
            return False
        resolver = context.resolver
        if resolver is None:
            return False
        return resolver.declared_type(spans[dot_index - 1].token.value, dot_index - 1) == type_name

    @staticmethod
    def receiver_type(
        spans: list[TokenSpan],
        dot_index: int,
        var_types: ScopedTypeHints,
        field_types: dict[str, str],
        context: MigrationContext | None = None,
    ) -> str | None:
        """The type of the receiver that ends just before `spans[dot_index]`, as far as it can be known.

        A receiver whose declaration names a pre-restructure type keeps that name, so
        the rewrite keeps the old meaning; otherwise the declaration index types it.
        """
        if dot_index <= 0:
            return None
        recv = spans[dot_index - 1].token
        declared: str | None = None
        if recv.type is TokenKind.IDENT:
            if dot_index >= 2 and spans[dot_index - 2].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}:
                if dot_index >= 3 and spans[dot_index - 3].token.type is TokenKind.SELF:
                    declared = field_types.get(recv.value)
            elif context is not None and context.resolver is not None and context.resolver.index is not None:
                declared = context.resolver.declared_type(recv.value, dot_index - 1)
                if declared is None:
                    hinted = var_types.get(recv.value, dot_index - 1)
                    declared = hinted if hinted in RENAMED_IDENTIFIERS else None
            else:
                declared = var_types.get(recv.value, dot_index - 1)
        elif recv.type is TokenKind.RPAREN:
            open_paren = ExpressionMigrator._find_matching_open(
                spans, dot_index - 1, TokenKind.LPAREN, TokenKind.RPAREN
            )
            if open_paren is not None and open_paren >= 2:
                callee = spans[open_paren - 1].token
                if callee.type is TokenKind.IDENT and spans[open_paren - 2].token.type in {
                    TokenKind.DOT,
                    TokenKind.QUESTION_DOT,
                }:
                    declared = KNOWN_CALL_RESULT_TYPES.get(callee.value)
        if declared is not None:
            return TypeText.split(declared)[0]
        if context is not None and context.resolver is not None:
            resolved = context.resolver.receiver_type(dot_index)
            if resolved is not None:
                return TypeText.split(resolved)[0]
        return None

    @staticmethod
    def _flag(
        flags: list[MigrationDiagnostic],
        filename: str,
        tok: Token,
        message: str,
        *,
        code: str = "BTRC-MIG007",
        severity: str = "warning",
    ) -> None:
        flags.append(
            MigrationDiagnostic(
                path=filename,
                line=tok.line,
                col=tok.col,
                severity=severity,
                code=code,
                message=message,
            )
        )


class MainSignatureMigrator:
    """Move `main(int argc, char** argv)` programs to `main(Vector<string> args)` and `CLIArgs.from(args)`."""

    _MESSAGE = (
        "the `CLIArgs(argc, argv)` constructor is private; declare `main(Vector<string> args)` and write "
        "`CLIArgs.from(args)`"
    )
    # The parameter's name: the first the body does not already use.
    _PARAMETER_NAMES = ("args", "arguments", "given", "commandLine")

    @classmethod
    def plan(
        cls,
        spans: list[TokenSpan],
        source: str,
        filename: str,
        flags: list[MigrationDiagnostic],
        collect_flags: bool,
    ) -> list[TextEdit]:
        calls = cls._cli_args_calls(spans)
        if not calls:
            return []
        edits: list[TextEdit] = []
        handled: set[int] = set()
        signature = cls._main_signature(spans)
        if signature is not None:
            params_start, params_end, argc, argv, body_start, body_end = signature
            inside = [call for call in calls if body_start < call[0] < body_end and call[2:] == (argc, argv)]
            covered = {position for call in inside for position in range(call[0], call[1] + 1)}
            used = {
                spans[position].token.value
                for position in range(body_start, body_end)
                if spans[position].token.type is TokenKind.IDENT and position not in covered
            }
            interpolated = " ".join(
                spans[position].token.value
                for position in range(body_start, body_end)
                if spans[position].token.type is TokenKind.FSTRING_LIT
            )
            name = next(
                (
                    candidate
                    for candidate in cls._PARAMETER_NAMES
                    if candidate not in used and not re.search(rf"\b{candidate}\b", interpolated)
                ),
                None,
            )
            other_uses = bool({argc, argv} & used) or re.search(
                rf"\b({re.escape(argc)}|{re.escape(argv)})\b", interpolated
            )
            if inside and not other_uses and name is not None:
                edits.append(TextEdit(spans[params_start].start, spans[params_end].end, f"Vector<string> {name}"))
                for start, end, _, _ in inside:
                    edits.append(TextEdit(spans[start].start, spans[end].end, f"CLIArgs.from({name})"))
                    handled.add(start)
        if collect_flags:
            for start, _, _, _ in calls:
                if start in handled:
                    continue
                tok = spans[start].token
                flags.append(
                    MigrationDiagnostic(
                        path=filename,
                        line=tok.line,
                        col=tok.col,
                        severity="warning",
                        code="BTRC-MIG008",
                        message=cls._MESSAGE,
                    )
                )
        return edits

    @staticmethod
    def _cli_args_calls(spans: list[TokenSpan]) -> list[tuple[int, int, str, str]]:
        """Each `[new] CLIArgs(a, b)`: first token, closing paren, and the two argument names."""
        calls = []
        for index in range(len(spans) - 6):
            if spans[index].token.type is not TokenKind.IDENT or spans[index].token.value != "CLIArgs":
                continue
            if index > 0 and spans[index - 1].token.type in {TokenKind.DOT, TokenKind.QUESTION_DOT}:
                continue
            kinds = [spans[index + offset].token.type for offset in range(1, 6)]
            if kinds != [TokenKind.LPAREN, TokenKind.IDENT, TokenKind.COMMA, TokenKind.IDENT, TokenKind.RPAREN]:
                continue
            start = index - 1 if index > 0 and spans[index - 1].token.type is TokenKind.NEW else index
            calls.append((start, index + 5, spans[index + 2].token.value, spans[index + 4].token.value))
        return calls

    @staticmethod
    def _main_signature(spans: list[TokenSpan]) -> tuple[int, int, str, str, int, int] | None:
        """`int main(int argc, char** argv)` or `char* argv[]`: its parameter span, names and body."""
        for index in range(1, len(spans) - 10):
            if spans[index].token.value != "main" or spans[index - 1].token.type not in {TokenKind.INT, TokenKind.VOID}:
                continue
            if spans[index + 1].token.type is not TokenKind.LPAREN:
                continue
            cursor = index + 2
            if spans[cursor].token.type is not TokenKind.INT or spans[cursor + 1].token.type is not TokenKind.IDENT:
                continue
            argc = spans[cursor + 1].token.value
            cursor += 2
            if spans[cursor].token.type is not TokenKind.COMMA or spans[cursor + 1].token.type is not TokenKind.CHAR:
                continue
            cursor += 2
            stars = 0
            while spans[cursor].token.type is TokenKind.STAR:
                stars += 1
                cursor += 1
            if spans[cursor].token.type is not TokenKind.IDENT:
                continue
            argv = spans[cursor].token.value
            cursor += 1
            if (
                stars == 1
                and spans[cursor].token.type is TokenKind.LBRACKET
                and spans[cursor + 1].token.type is TokenKind.RBRACKET
            ):
                cursor += 2
            elif stars != 2:
                continue
            if spans[cursor].token.type is not TokenKind.RPAREN or spans[cursor + 1].token.type is not TokenKind.LBRACE:
                continue
            body_end = ExpressionMigrator._find_matching_close(spans, cursor + 1, TokenKind.LBRACE, TokenKind.RBRACE)
            if body_end is None:
                return None
            return index + 2, cursor - 1, argc, argv, cursor + 1, body_end
        return None


class QuotedSourceCheck:
    """Find text a migration rewrote that other files of the tree quote verbatim.

    A Nix mutation test or a document that cuts an exact line out of a `.btrc`
    file stops matching once the line is rewritten; the codemod cannot edit
    those copies, so it names them.
    """

    _SKIPPED_DIRECTORIES = frozenset({".git", "build", "result", "node_modules", ".direnv", "target", "__pycache__"})
    _MAXIMUM_BYTES = 2 * 1024 * 1024
    _LITERALS = (
        re.compile(r"''(.{8,}?)''"),
        re.compile(r'"((?:[^"\\\n]|\\.){8,})"'),
        re.compile(r"'((?:[^'\\\n]|\\.){8,})'"),
        re.compile(r"`([^`\n]{8,})`"),
    )

    @classmethod
    def check(cls, roots: Sequence[Path], results: list[FileMigrationResult]) -> list[MigrationDiagnostic]:
        changed = [result for result in results if result.changed and result.path.suffix == ".btrc"]
        if not changed:
            return []
        removed: list[tuple[FileMigrationResult, int, str]] = []
        for result in changed:
            migrated_lines = set(result.migrated.splitlines())
            for number, line in enumerate(result.original.splitlines(), start=1):
                if line not in migrated_lines:
                    removed.append((result, number, line))
        corpus = "\n".join(line for _, _, line in removed)
        found: list[MigrationDiagnostic] = []
        for path in cls._text_files(roots):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError, UnicodeDecodeError:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                for literal in cls._literals(line):
                    if literal not in corpus:
                        continue
                    # One report per quoted copy, at the first source line it came from.
                    sources = [
                        (result, btrc_line)
                        for result, btrc_line, original in removed
                        if literal in original and literal not in result.migrated
                    ]
                    if not sources:
                        continue
                    result, btrc_line = sources[0]
                    more = f", and {len(sources) - 1} more rewritten line(s) held it" if len(sources) > 1 else ""
                    found.append(
                        MigrationDiagnostic(
                            path=os.fspath(result.path),
                            line=btrc_line,
                            col=1,
                            severity="warning",
                            code="BTRC-MIG009",
                            message=f"{path}:{number} quotes this line's old text verbatim (`{literal}`){more}; "
                            "update that copy to the migrated text",
                        )
                    )
        return found

    @classmethod
    def _literals(cls, line: str) -> list[str]:
        literals = []
        for pattern in cls._LITERALS:
            for match in pattern.finditer(line):
                value = match.group(1).replace('\\"', '"').replace("\\'", "'").replace("\\\\", "\\").strip()
                # A source fragment, not a bare name such as `Library.FileSystem` in prose.
                if len(value) >= 8 and re.fullmatch(r"[A-Za-z0-9_.]+", value) is None and value not in literals:
                    literals.append(value)
        return literals

    @classmethod
    def _text_files(cls, roots: Sequence[Path]) -> list[Path]:
        files: dict[str, Path] = {}
        for root in roots:
            if not root.is_dir():
                continue
            for directory, subdirectories, names in os.walk(root):
                subdirectories[:] = [name for name in subdirectories if name not in cls._SKIPPED_DIRECTORIES]
                for name in names:
                    if name.endswith(".btrc"):
                        continue
                    candidate = Path(directory) / name
                    with contextlib.suppress(OSError):
                        if candidate.stat().st_size <= cls._MAXIMUM_BYTES:
                            files[os.path.normcase(os.path.abspath(candidate))] = candidate
        return [files[key] for key in sorted(files)]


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
    """Port bare `@gpu` kernels and legacy `@gpu <stage>` annotations to `@gpu(<stage>)`.

    Legacy space-separated `@gpu pixel`, `@gpu vertex`, `@gpu stage`,
    `@gpu compute`, and `@gpu compute(workgroup = [...])` annotations are
    rewritten to call syntax (`@gpu(pixel)`, `@gpu(compute, workgroup = [...])`).

    For bare `@gpu` kernels, the three mechanical rows of
    docs/design/gpu-native.md section 2.11 are rewritten: the kernel takes
    `ElementIndex element` first, an array parameter becomes a `ReadBuffer` or,
    when the body writes it, a `ReadWriteBuffer`, an array return becomes a
    trailing `result` buffer that each `return expr;` stores into, and `gpu_id()`
    becomes `element.index`. The fourth row, a call that dispatched the kernel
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
            if (
                stage.type is TokenKind.LPAREN
                and index + 2 < len(spans)
                and spans[index + 2].token.type is TokenKind.IDENT
                and spans[index + 2].token.value in GPU_STAGE_WORDS
            ):
                close = ExpressionMigrator._find_matching_close(spans, index + 1, TokenKind.LPAREN, TokenKind.RPAREN)
                if close is not None and spans[index + 2].token.value == "compute":
                    name_index = cls._entry_name_index(spans, close + 1)
                    if name_index is not None:
                        declared.setdefault(spans[name_index].token.value, name_index)
                continue
            if stage.type is TokenKind.IDENT and stage.value in GPU_STAGE_WORDS:
                if (
                    stage.value == "compute"
                    and index + 4 < len(spans)
                    and spans[index + 2].token.type is TokenKind.LPAREN
                    and spans[index + 3].token.type is TokenKind.IDENT
                    and spans[index + 3].token.value == "workgroup"
                    and spans[index + 4].token.type is TokenKind.EQ
                ):
                    close = ExpressionMigrator._find_matching_close(
                        spans, index + 2, TokenKind.LPAREN, TokenKind.RPAREN
                    )
                    if close is not None:
                        clause = source[spans[index + 3].start : spans[close].start].strip()
                        edits.append(TextEdit(span.start, spans[close].end, f"@gpu(compute, {clause})"))
                        name_index = cls._entry_name_index(spans, close + 1)
                        if name_index is not None:
                            declared.setdefault(spans[name_index].token.value, name_index)
                        continue
                edits.append(TextEdit(span.start, spans[index + 1].end, f"@gpu({stage.value})"))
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
        edits = [TextEdit(at.end, at.end, "(compute)")]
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
        retired_steam = isinstance(deps, dict) and cls._is_retired_stdlib_steam(deps.get("Steam"))
        if retired_steam:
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
        # Only the stdlib's own manifests exported the retired modules. Any other
        # package exporting `Steam`, `Result` or `Sodium` exports a module of its own.
        stdlib_manifest = isinstance(package, dict) and str(package.get("name", "")).startswith("btrc_stdlib")
        if stdlib_manifest:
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
                            message="`wgpu-native` pkg-config entry was removed; port the consumer to Library.GPU and remove this entry",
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
                if match and match.group(2) == "Steam" and retired_steam:
                    continue
                updated_line = cls._rewrite_manifest_paths(raw_line)
                new_lines.append(updated_line)
                continue

            if section == "package" and stripped.startswith("exports") and stdlib_manifest:
                updated_line = cls._strip_removed_exports(raw_line)
                new_lines.append(updated_line)
                continue

            new_lines.append(cls._rewrite_library_strings(raw_line, line_number, os.fspath(path), result))

        result.migrated = "".join(new_lines)
        return result

    @staticmethod
    def _is_retired_stdlib_steam(specification: object) -> bool:
        """A `Steam` dependency on the retired stdlib module; schiffy91/steam-cli's package keeps the name."""
        if not isinstance(specification, dict) or "path" not in specification:
            return False
        return re.search(r"(^|/)(src/)?stdlib/Steam/?$", str(specification["path"])) is not None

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

    def __init__(
        self,
        vocabulary: TokenVocabulary | None = None,
        *,
        keep_prelude_imports: bool = False,
        stdlib_root: Path | None = STDLIB_ROOT,
    ) -> None:
        self._tokenizer = SourceTokenizer(vocabulary)
        self._keep_prelude_imports = keep_prelude_imports
        self._stdlib_root = stdlib_root
        # The project's declarations, once run() has scanned every file it migrates.
        self._index: DeclarationIndex | None = None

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
        needs_render_pass_import = False
        all_diagnostics: list[MigrationDiagnostic] = []
        all_unmigrated: list[MigrationDiagnostic] = []
        index = self._index
        if index is None:
            index = DeclarationIndex(self._tokenizer, stdlib_root=self._stdlib_root)
            index.add_source(source, filename)
        imports: frozenset[str] = frozenset()
        required_imports: set[str] = set()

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

            if pass_index == 0:
                imports = ImportMigrator.imported_modules(spans)
            var_types, field_types = TypeHintCollector.collect(spans)
            context = MigrationContext(TypeResolver(spans, current, index), index, imports, required_imports)
            expr_edits, flags, pass_added_fs = ExpressionMigrator.plan_edits(
                spans,
                current,
                filename,
                var_types,
                field_types,
                collect_flags=(pass_index == 0),
                context=context,
            )
            if pass_index == 0:
                expr_edits = ExpressionMigrator._filter_non_overlapping(
                    expr_edits + MainSignatureMigrator.plan(spans, current, filename, flags, True)
                )
            added_filesystem_usage = added_filesystem_usage or pass_added_fs
            stdlib_edits, stdlib_flags, pass_needs_render_pass = GpuStdlibMigrator.plan_edits(
                spans, current, filename, collect_flags=(pass_index == 0)
            )
            needs_render_pass_import = needs_render_pass_import or pass_needs_render_pass
            if stdlib_edits:
                expr_edits = ExpressionMigrator._filter_non_overlapping([*expr_edits, *stdlib_edits])
            if pass_index == 0:
                all_diagnostics.extend(flags)
                all_diagnostics.extend(stdlib_flags)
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
        import_edits, import_diags, import_unmigrated, prelude_removed = ImportMigrator.plan_import_edits(
            spans,
            current,
            non_import_idents,
            filename,
            ensure_filesystem_import=added_filesystem_usage,
            required_imports=required_imports,
            keep_prelude_imports=self._keep_prelude_imports,
        )
        all_diagnostics.extend(import_diags)
        all_unmigrated.extend(import_unmigrated)
        if import_edits:
            current = self._apply_edits(current, import_edits)

        # The Library.GPU import rows run on the settled text: they depend on what the file still names.
        try:
            spans = self._tokenizer.tokenize_with_spans(current, filename)
        except LexerError:
            spans = []
        if spans:
            stdlib_import_edits, stdlib_import_flags = GpuStdlibMigrator.plan_import_edits(
                spans,
                current,
                ImportMigrator.collect_non_import_identifiers(spans, current, self._tokenizer, filename),
                filename,
                ensure_render_pass_import=needs_render_pass_import,
            )
            all_diagnostics.extend(stdlib_import_flags)
            if stdlib_import_edits:
                current = self._apply_edits(current, stdlib_import_edits)

        result.prelude_imports_removed = prelude_removed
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
        # Every file's declarations type the receivers of every other, as the compiler sees them.
        self._index = DeclarationIndex(self._tokenizer, stdlib_root=self._stdlib_root)
        for path in discovered:
            if path.suffix == ".btrc" and not self.is_c_compat_path(path):
                with contextlib.suppress(OSError, UnicodeDecodeError):
                    self._index.add_source(path.read_text(encoding="utf-8"), os.fspath(path))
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
            summary.prelude_imports_removed += result.prelude_imports_removed
        roots = [Path(raw) if Path(raw).is_dir() else Path(raw).parent for raw in raw_paths]
        for diag in QuotedSourceCheck.check(roots, summary.results):
            for result in summary.results:
                if os.fspath(result.path) == diag.path:
                    result.diagnostics.append(diag)
                    result.unmigrated_issues.append(diag)
            summary.quoted_line_warnings += 1
        for result in summary.results:
            for diag in result.diagnostics:
                if diag.severity == "error":
                    summary.errors += 1
                elif diag.code == "BTRC-MIG001":
                    summary.removed_module_warnings += 1
                elif diag.code != "BTRC-MIG009":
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


# --- GPU stdlib migration (docs/design/gpu-native.md, section 6.5) -------------------------------
# Everything for the `Library.GPU` rows marked "codemod" lives in this block: the tables, the
# declaration model and `GpuStdlibMigrator`. The bare `@gpu` kernel rows of section 2.11 are a
# separate codemod.

GPU_HAND_PORT_CODE = "BTRC-MIG020"

GPU_BUFFER_WRITE_ELEMENTS: dict[str, frozenset[str]] = {
    "writeFloats": frozenset({"float"}),
    "writeInts": frozenset({"int"}),
    "writeUints": frozenset({"uint", "unsigned int", "unsigned"}),
}
GPU_BUFFER_READBACK_CALLS: frozenset[str] = frozenset({"readbackFloats", "readbackInts", "readbackUints"})
GPU_BATCH_NOOP_CALLS: frozenset[str] = frozenset({"computeBarrier", "endComputePass"})
GPU_SURFACE_RENAMES: dict[str, str] = {
    "nativeFormat": "format",
    "nativePass": "pass",
    "nativeEncoder": "batch",
    "nativeTexture": "frameTexture",
}
GPU_TEXTURE_STATIC_RENAMES: dict[str, str] = {
    "bytesPerPixel": "bytesPerPixel",
    "isFilterableFormat": "isFilterable",
    "halfToFloat": "halfToFloat",
}
# Old factory -> (new class, arguments before the flags, the usage constant of each flag in order).
GPU_TEXTURE_FACTORIES: dict[str, tuple[str, int, tuple[str, ...]]] = {
    "create2D": (
        "GPUTexture2D",
        4,
        (
            "GPU_TEXTURE_USE_STORAGE",
            "GPU_TEXTURE_USE_RENDER_TARGET",
            "GPU_TEXTURE_USE_COPY_SOURCE",
        ),
    ),
    "createArray": (
        "GPUTexture2DArray",
        5,
        ("GPU_TEXTURE_USE_STORAGE", "GPU_TEXTURE_USE_COPY_SOURCE"),
    ),
    "create3D": ("GPUTexture3D", 5, ("GPU_TEXTURE_USE_COPY_SOURCE",)),
}
GPU_TEXTURE_CLASSES: frozenset[str] = frozenset({"GPUTexture2D", "GPUTexture2DArray", "GPUTexture3D"})
# What a static call on a GPU class returns, for `var` declarations and for texture kinds.
GPU_FACTORY_RESULTS: dict[tuple[str, str], str] = {
    ("GPUCommandBatch", "begin"): "GPUCommandBatch",
    ("GPUSurfaceRenderer", "offscreen"): "GPUSurfaceRenderer",
    ("GPUSurfaceRenderer", "forSurface"): "GPUSurfaceRenderer",
    ("GPUTexture", "create2D"): "GPUTexture2D",
    ("GPUTexture", "createArray"): "GPUTexture2DArray",
    ("GPUTexture", "create3D"): "GPUTexture3D",
    ("GPUTexture2D", "create"): "GPUTexture2D",
    ("GPUTexture2D", "fromImage"): "GPUTexture2D",
    ("GPUTexture2DArray", "create"): "GPUTexture2DArray",
    ("GPUTexture3D", "create"): "GPUTexture3D",
}
GPU_CONSTRUCTED_TYPES: frozenset[str] = frozenset({"GPUImageTexture", "GPUSurfaceRenderer", "GPURenderTargets"})
# A file that declares one of these is the stdlib's own definition, not a caller to port.
GPU_STDLIB_CLASSES: frozenset[str] = frozenset(
    {
        "GPUBuffer",
        "GPUCommandBatch",
        "GPUImageTexture",
        "GPUStorageBuffer",
        "GPUSurfaceRenderer",
        "GPUTexture",
        "GPUTexture2D",
        "GPUTexture2DArray",
        "GPUTexture3D",
        "GPUTextureFormats",
    }
)
GPU_IMPORT_REWRITES: dict[str, tuple[str, str]] = {
    # old module -> (new module, the identifier whose remaining uses keep the old import)
    "Library.GPU.GPUStorageBuffer": ("Library.GPU.GPUBuffer", "GPUStorageBuffer"),
    "Library.GPU.GPUImageTexture": ("Library.GPU.GPUTexture", "GPUImageTexture"),
}
GPU_WEBGPU_MODULE = "Library.GPU.WebGPU"
GPU_RENDER_PASS_MODULE = "Library.GPU.GPURenderPass"


@dataclass(frozen=True, slots=True)
class GpuDeclaration:
    """One `Type name` (or `var name = ...`) the file declares, and where it is visible."""

    name: str
    type_name: str
    type_args: str
    type_index: int  # token index of the type identifier; -1 for a `var` or a `for`-`in` name
    name_index: int
    # ("function", id) for a parameter or local, ("class", id) for a field (id -1: a global),
    # ("signature", n) for a parameter of a signature with no body.
    scope: tuple[str, int]


@dataclass(slots=True)
class GpuTextureFlow:
    """What a `GPUTexture` entity is assigned from, for choosing its specific class."""

    kinds: set[str] = field(default_factory=set)
    sources: set[tuple[tuple[str, int], str]] = field(default_factory=set)
    unknown: bool = False


class GpuStdlibMigrator:
    """Rewrite the `Library.GPU` call shapes that section 6.5 marks as mechanical.

    Every rule that depends on a receiver's class resolves the receiver from a declaration in the
    same file (`name` in its function, else a field of its class, else a global; `self.name` as a
    field). A receiver the file does not declare, or declares with two types, is left alone. The
    stdlib's own GPU sources are never rewritten.
    """

    def __init__(self, spans: list[TokenSpan], source: str, filename: str) -> None:
        self._spans = spans
        self._source = source
        self._filename = filename
        self._function_of, self._parameter_ends = self._function_extents(spans)
        self._class_of = self._class_extents(spans)
        self._declarations = self._collect_declarations()
        self._by_name: dict[str, list[GpuDeclaration]] = {}
        for declaration in self._declarations:
            self._by_name.setdefault(declaration.name, []).append(declaration)

    @classmethod
    def plan_edits(
        cls,
        spans: list[TokenSpan],
        source: str,
        filename: str,
        *,
        collect_flags: bool = True,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic], bool]:
        """Edits, hand-port flags, and whether a rewrite now needs `Library.GPU.GPURenderPass`."""
        if cls._is_stdlib_source(spans, filename):
            return [], [], False
        migrator = cls(spans, source, filename)
        edits: list[TextEdit] = []
        flags: list[MigrationDiagnostic] = []
        needs_render_pass = False
        for index in range(len(spans) - 1):
            token = spans[index].token
            if token.type is not TokenKind.IDENT:
                continue
            if migrator._is_member_call(index):
                edit, render_pass = migrator._match_member_call(index, flags)
                if edit is not None:
                    edits.append(edit)
                    needs_render_pass = needs_render_pass or render_pass
                continue
            if token.value == "GPUTexture":
                edit = migrator._match_texture_static(index)
                if edit is not None:
                    edits.append(edit)
            elif token.value == "GPUImageTexture":
                edit = migrator._match_image_texture(index)
                if edit is not None:
                    edits.append(edit)
        edits.extend(migrator._texture_type_edits(flags))
        return edits, (flags if collect_flags else []), needs_render_pass

    @classmethod
    def plan_import_edits(
        cls,
        spans: list[TokenSpan],
        source: str,
        non_import_idents: set[str],
        filename: str,
        *,
        ensure_render_pass_import: bool = False,
    ) -> tuple[list[TextEdit], list[MigrationDiagnostic]]:
        if cls._is_stdlib_source(spans, filename):
            return [], []
        statements: list[tuple[int, int, list[str]]] = []
        index = 0
        while index < len(spans):
            if spans[index].token.type is TokenKind.IMPORT:
                end = ImportMigrator._find_statement_end(spans, index)
                if end is not None:
                    parsed = ImportMigrator._parse_library_import(spans, index, end)
                    if parsed is not None:
                        statements.append((index, end, parsed))
                    index = end + 1
                    continue
            index += 1

        imported = {module for _, _, modules in statements for module in modules}
        uses_webgpu = any(name.startswith(("WGPU", "wgpu")) for name in non_import_idents)
        edits: list[TextEdit] = []
        flags: list[MigrationDiagnostic] = []
        last_import_end = 0
        last_gpu_import_end = 0
        for start, end, modules in statements:
            token = spans[start].token
            last_import_end = spans[end].end
            kept: list[str] = []
            for module in modules:
                replacement = module
                if module == GPU_WEBGPU_MODULE:
                    if uses_webgpu:
                        flags.append(
                            cls._flag(
                                filename,
                                token,
                                f"`import {module};` stays while the file calls WebGPU directly: port those calls by hand, then delete it",
                            )
                        )
                    else:
                        continue
                elif module in GPU_IMPORT_REWRITES:
                    target, blocker = GPU_IMPORT_REWRITES[module]
                    if blocker in non_import_idents:
                        flags.append(
                            cls._flag(
                                filename,
                                token,
                                f"`import {module};` stays while the file names `{blocker}`: port those uses by hand, then import `{target}`",
                            )
                        )
                    elif target in imported or target in kept:
                        continue
                    else:
                        replacement = target
                        imported.add(target)
                kept.append(replacement)
            if any(module.startswith("Library.GPU.") for module in kept):
                last_gpu_import_end = spans[end].end
            if kept == modules:
                continue
            if kept:
                edits.append(
                    TextEdit(
                        spans[start].start,
                        spans[end].end,
                        ImportMigrator._render_import(kept),
                    )
                )
            else:
                edits.append(ImportMigrator._delete_statement_edit(source, spans[start].start, spans[end].end))

        if ensure_render_pass_import and GPU_RENDER_PASS_MODULE not in imported:
            anchor = last_gpu_import_end or last_import_end
            if anchor == 0:
                edits.append(TextEdit(0, 0, f"import {GPU_RENDER_PASS_MODULE};\n"))
            else:
                for existing in edits:
                    if existing.start <= anchor < existing.end:
                        anchor = existing.end
                edits.append(TextEdit(anchor, anchor, f"\nimport {GPU_RENDER_PASS_MODULE};"))
        return edits, flags

    # -- scopes and declarations ------------------------------------------------------------------

    @staticmethod
    def _is_stdlib_source(spans: list[TokenSpan], filename: str) -> bool:
        """Whether the file is part of `Library.GPU` itself: under `stdlib/GPU`, or the declaration
        of one of its classes. Those are replaced by hand, not ported."""
        parts = Path(filename).parts
        if any(parts[index : index + 2] == ("stdlib", "GPU") for index in range(len(parts) - 1)):
            return True
        for index in range(len(spans) - 2):
            if spans[index].token.type is not TokenKind.CLASS:
                continue
            name = spans[index + 1].token
            if name.type is not TokenKind.IDENT or name.value not in GPU_STDLIB_CLASSES:
                continue
            # `class Type name(` is a static method that returns Type, not a declaration of Type.
            after = TypeHintCollector._skip_type_args(spans, index + 2)
            if after is None or spans[after].token.type is not TokenKind.IDENT:
                return True
        return False

    @staticmethod
    def _function_extents(spans: list[TokenSpan]) -> tuple[list[int], list[int]]:
        """Per token: the id of the function whose parameter list or body holds it, else -1; and
        per function id, the token that closes its parameter list.

        Outside a function a `{` that follows `)` opens a function body (a class, interface, enum
        or struct header never ends in a parenthesis), and everything inside it belongs to it."""
        function_of = [-1] * len(spans)
        parameter_ends: list[int] = []
        index = 0
        while index < len(spans):
            if (
                spans[index].token.type is TokenKind.LBRACE
                and index > 0
                and spans[index - 1].token.type is TokenKind.RPAREN
            ):
                close = ExpressionMigrator._find_matching_close(spans, index, TokenKind.LBRACE, TokenKind.RBRACE)
                opening = ExpressionMigrator._find_matching_open(spans, index - 1, TokenKind.LPAREN, TokenKind.RPAREN)
                if close is not None and opening is not None:
                    for inner in range(opening, close + 1):
                        function_of[inner] = len(parameter_ends)
                    parameter_ends.append(index - 1)
                    index = close + 1
                    continue
            index += 1
        return function_of, parameter_ends

    @staticmethod
    def _class_extents(spans: list[TokenSpan]) -> list[int]:
        """Per token: the id of the innermost class or interface body that holds it, else -1."""
        class_of = [-1] * len(spans)
        next_id = 0
        for index, span in enumerate(spans):
            if span.token.type not in {TokenKind.CLASS, TokenKind.INTERFACE}:
                continue
            # `class Type name(...)` is a static method: its header reaches `(` before any `{`.
            for probe in range(index + 1, len(spans)):
                kind = spans[probe].token.type
                if kind in {TokenKind.LPAREN, TokenKind.SEMICOLON, TokenKind.EOF}:
                    break
                if kind is TokenKind.LBRACE:
                    close = ExpressionMigrator._find_matching_close(spans, probe, TokenKind.LBRACE, TokenKind.RBRACE)
                    if close is not None:
                        for inner in range(probe, close + 1):
                            class_of[inner] = next_id
                        next_id += 1
                    break
        return class_of

    def _collect_declarations(self) -> list[GpuDeclaration]:
        spans = self._spans
        declarations: list[GpuDeclaration] = []
        paren_depth = 0
        signature = 0
        for index in range(len(spans) - 2):
            token = spans[index].token
            if token.type is TokenKind.LPAREN:
                if paren_depth == 0:
                    signature += 1
                paren_depth += 1
            elif token.type is TokenKind.RPAREN:
                paren_depth = max(0, paren_depth - 1)
            if self._function_of[index] != -1:
                scope = ("function", self._function_of[index])
            elif paren_depth > 0:
                scope = (
                    "signature",
                    signature,
                )  # no body: nothing else can name this parameter
            else:
                scope = ("class", self._class_of[index])
            if token.type is TokenKind.VAR:
                name = spans[index + 1].token
                if name.type is TokenKind.IDENT and spans[index + 2].token.type is TokenKind.EQ:
                    # A `var` of no evident GPU class still shadows a field of the same name.
                    inferred = self._expression_type(index + 3) or ("", "")
                    declarations.append(GpuDeclaration(name.value, inferred[0], inferred[1], -1, index + 1, scope))
                continue
            if token.type is TokenKind.FOR:
                # `for item in items` and `for key, value in map` declare untyped names.
                position = index + 1
                while spans[position].token.type is TokenKind.IDENT and position + 1 < len(spans):
                    following = spans[position + 1].token.type
                    if following is not TokenKind.IN and following is not TokenKind.COMMA:
                        break
                    declarations.append(GpuDeclaration(spans[position].token.value, "", "", -1, position, scope))
                    position += 2
                continue
            if token.type is not TokenKind.IDENT:
                continue
            if index > 0 and spans[index - 1].token.type in {
                TokenKind.DOT,
                TokenKind.QUESTION_DOT,
                TokenKind.NEW,
            }:
                continue
            after_type = TypeHintCollector._skip_type_args(spans, index + 1)
            if after_type is None or after_type + 1 >= len(spans):
                continue
            if spans[after_type].token.type is not TokenKind.IDENT:
                continue
            if spans[after_type + 1].token.type not in {
                TokenKind.EQ,
                TokenKind.SEMICOLON,
                TokenKind.COMMA,
                TokenKind.RPAREN,
            }:
                continue
            declarations.append(
                GpuDeclaration(
                    spans[after_type].token.value,
                    token.value,
                    self._type_arguments(index + 1),
                    index,
                    after_type,
                    scope,
                )
            )
        return declarations

    def _type_arguments(self, position: int) -> str:
        spans = self._spans
        if spans[position].token.type is not TokenKind.LT:
            return ""
        end = ExpressionMigrator._find_matching_angles_end(spans, position)
        if end is None:
            return ""
        return " ".join(spans[inner].token.value for inner in range(position + 1, end))

    def _expression_type(self, position: int) -> tuple[str, str] | None:
        """The GPU class an expression starting at `position` constructs, when that is evident."""
        spans = self._spans
        if position + 2 >= len(spans):
            return None
        if spans[position].token.type is TokenKind.NEW:
            position += 1
        head = spans[position].token
        if head.type is not TokenKind.IDENT:
            return None
        following = spans[position + 1].token.type
        if following is TokenKind.LT and head.value == "GPUBuffer":
            return head.value, self._type_arguments(position + 1)
        if following is TokenKind.LPAREN and head.value in GPU_CONSTRUCTED_TYPES:
            return head.value, ""
        if following is TokenKind.DOT and position + 3 < len(spans):
            method = spans[position + 2].token
            if method.type is TokenKind.IDENT and spans[position + 3].token.type is TokenKind.LPAREN:
                result = GPU_FACTORY_RESULTS.get((head.value, method.value))
                if result is not None:
                    # An old `GPUTexture` factory still yields the old class until it is rewritten.
                    return ("GPUTexture" if head.value == "GPUTexture" else result), ""
        return None

    def _visible(self, name: str, index: int, *, field_only: bool) -> list[GpuDeclaration]:
        """The declarations a use of `name` at token `index` can mean, innermost scope first."""
        candidates = self._by_name.get(name, [])
        scopes: list[tuple[str, int]] = []
        if not field_only and self._function_of[index] != -1:
            scopes.append(("function", self._function_of[index]))
        if self._class_of[index] != -1:
            scopes.append(("class", self._class_of[index]))
        if not field_only:
            scopes.append(("class", -1))
        for scope in scopes:
            found = [declaration for declaration in candidates if declaration.scope == scope]
            if found:
                return found
        return []

    def _receiver(self, method_index: int) -> tuple[int, GpuDeclaration] | None:
        """For `name.method(` or `self.name.method(`: the receiver's first token and declaration."""
        spans = self._spans
        name_index = method_index - 2
        if name_index < 0 or spans[name_index].token.type is not TokenKind.IDENT:
            return None
        start = name_index
        field_only = False
        if name_index >= 1 and spans[name_index - 1].token.type in {
            TokenKind.DOT,
            TokenKind.QUESTION_DOT,
            TokenKind.ARROW,
        }:
            if (
                name_index < 2
                or spans[name_index - 1].token.type is not TokenKind.DOT
                or spans[name_index - 2].token.type is not TokenKind.SELF
            ):
                return None
            start = name_index - 2
            field_only = True
        if start >= 1 and spans[start - 1].token.type in {
            TokenKind.DOT,
            TokenKind.QUESTION_DOT,
            TokenKind.ARROW,
        }:
            return None
        visible = self._visible(spans[name_index].token.value, name_index, field_only=field_only)
        if not visible or len({(declaration.type_name, declaration.type_args) for declaration in visible}) != 1:
            return None
        return start, visible[0]

    # -- call rewrites ----------------------------------------------------------------------------

    def _is_member_call(self, index: int) -> bool:
        spans = self._spans
        return (
            index >= 2
            and spans[index - 1].token.type is TokenKind.DOT
            and spans[index + 1].token.type is TokenKind.LPAREN
            and spans[index - 2].token.type is TokenKind.IDENT
            and spans[index - 2].token.value not in GPU_STDLIB_CLASSES
        )

    def _arguments(self, open_index: int) -> tuple[int, list[tuple[int, int]]] | None:
        """The closing parenthesis and the token range of each top-level argument."""
        spans = self._spans
        close = ExpressionMigrator._find_matching_close(spans, open_index, TokenKind.LPAREN, TokenKind.RPAREN)
        if close is None:
            return None
        arguments: list[tuple[int, int]] = []
        depth = 0
        start = open_index + 1
        for index in range(open_index + 1, close):
            kind = spans[index].token.type
            if kind in {TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE}:
                depth += 1
            elif kind in {TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE}:
                depth -= 1
            elif kind is TokenKind.COMMA and depth == 0:
                arguments.append((start, index))
                start = index + 1
        if start < close:
            arguments.append((start, close))
        if any(first >= last for first, last in arguments):
            return None
        return close, arguments

    def _text(self, tokens: tuple[int, int]) -> str:
        return self._source[self._spans[tokens[0]].start : self._spans[tokens[1] - 1].end]

    def _is_literal(self, tokens: tuple[int, int], kind: TokenKind, value: str | None = None) -> bool:
        token = self._spans[tokens[0]].token
        return tokens[1] - tokens[0] == 1 and token.type is kind and (value is None or token.value == value)

    def _match_member_call(self, index: int, flags: list[MigrationDiagnostic]) -> tuple[TextEdit | None, bool]:
        spans = self._spans
        method = spans[index].token
        name = method.value
        if not (
            name in GPU_BUFFER_WRITE_ELEMENTS
            or name in GPU_BUFFER_READBACK_CALLS
            or name in GPU_BATCH_NOOP_CALLS
            or name in GPU_SURFACE_RENAMES
            or name in {"beginRenderPass", "update", "updateRegion"}
        ):
            return None, False
        receiver = self._receiver(index)
        if receiver is None:
            return None, False
        start, declaration = receiver
        parsed = self._arguments(index + 1)
        if parsed is None:
            return None, False
        close, arguments = parsed
        owner = declaration.type_name

        if name in GPU_BUFFER_WRITE_ELEMENTS or name in GPU_BUFFER_READBACK_CALLS:
            if owner == "GPUStorageBuffer":
                flags.append(
                    self._flag(
                        self._filename,
                        method,
                        f"`{name}` on a GPUStorageBuffer: retype `{declaration.name}` as GPUBuffer<T> by hand, then rerun",
                    )
                )
                return None, False
            if owner != "GPUBuffer":
                return None, False
            if name in GPU_BUFFER_READBACK_CALLS:
                if arguments:
                    return None, False
                return TextEdit(spans[index].start, spans[index].end, "toArray"), False
            if declaration.type_args not in GPU_BUFFER_WRITE_ELEMENTS[name] or not 1 <= len(arguments) <= 2:
                return None, False
            data = self._text(arguments[0])
            if len(arguments) == 1 or self._is_literal(arguments[1], TokenKind.INT_LIT, "0"):
                rendered = f"write({data})"
            else:
                rendered = f"write({data}, 0, {self._text(arguments[1])})"
            return TextEdit(spans[index].start, spans[close].end, rendered), False

        if name in GPU_BATCH_NOOP_CALLS:
            if owner != "GPUCommandBatch" or arguments or spans[close + 1].token.type is not TokenKind.SEMICOLON:
                return None, False
            if start > 0 and spans[start - 1].token.type not in {
                TokenKind.SEMICOLON,
                TokenKind.LBRACE,
                TokenKind.RBRACE,
            }:
                return None, False
            return ImportMigrator._delete_statement_edit(self._source, spans[start].start, spans[close + 1].end), False

        if name in GPU_SURFACE_RENAMES:
            if owner != "GPUSurfaceRenderer" or arguments:
                return None, False
            return TextEdit(spans[index].start, spans[index].end, GPU_SURFACE_RENAMES[name]), False

        if name == "beginRenderPass":
            if owner != "GPUCommandBatch":
                return None, False
            return self._match_begin_render_pass(index, close, arguments, flags)

        if owner != "GPUImageTexture":
            return None, False
        if name == "updateRegion":
            flags.append(
                self._flag(
                    self._filename,
                    method,
                    "`updateRegion` has no mechanical port: crop the region into an Image and call `uploadImageRegion(regionImage, x, y)`",
                )
            )
            return None, False
        if len(arguments) != 1:
            return None, False
        return TextEdit(spans[index].start, spans[index].end, "uploadImage"), False

    def _match_begin_render_pass(
        self,
        index: int,
        close: int,
        arguments: list[tuple[int, int]],
        flags: list[MigrationDiagnostic],
    ) -> tuple[TextEdit | None, bool]:
        spans = self._spans
        if not 1 <= len(arguments) <= 6:
            return None, False
        if len(arguments) == 6 and not self._is_literal(arguments[5], TokenKind.INT_LIT, "0"):
            flags.append(
                self._flag(
                    self._filename,
                    spans[index].token,
                    "`beginRenderPass` into an array layer: pass `GPURenderTargets().colorLayer(target, layer, ...)` by hand",
                )
            )
            return None, False
        if len(arguments) == 1:
            # One argument is also the new call shape: port it only when it is evidently a texture.
            first, last = arguments[0]
            target = spans[first].token
            field_only = (
                last - first == 3 and target.type is TokenKind.SELF and spans[first + 1].token.type is TokenKind.DOT
            )
            if field_only:
                target = spans[first + 2].token
            elif last - first != 1:
                return None, False
            if target.type is not TokenKind.IDENT:
                return None, False
            visible = self._visible(target.value, first, field_only=field_only)
            types = {declaration.type_name for declaration in visible}
            if len(types) != 1 or not types <= GPU_TEXTURE_CLASSES | {"GPUTexture"}:
                return None, False
        colors = [self._text(argument) for argument in arguments[1:5]]
        colors.extend(("0.0", "0.0", "0.0", "1.0")[len(colors) :])
        rendered = f"GPURenderTargets().color({self._text(arguments[0])}, GPU_LOAD_CLEAR, {', '.join(colors)})"
        return TextEdit(spans[index + 2].start, spans[close].start, rendered), True

    def _match_texture_static(self, index: int) -> TextEdit | None:
        """`GPUTexture.create2D(...)` and friends, and the three format helpers."""
        spans = self._spans
        if index + 3 >= len(spans) or spans[index + 1].token.type is not TokenKind.DOT:
            return None
        if index > 0 and spans[index - 1].token.type in {
            TokenKind.DOT,
            TokenKind.QUESTION_DOT,
            TokenKind.ARROW,
        }:
            return None
        method = spans[index + 2].token
        if method.type is not TokenKind.IDENT or spans[index + 3].token.type is not TokenKind.LPAREN:
            return None
        if method.value in GPU_TEXTURE_STATIC_RENAMES:
            renamed = GPU_TEXTURE_STATIC_RENAMES[method.value]
            return TextEdit(spans[index].start, spans[index + 2].end, f"GPUTextureFormats.{renamed}")
        if method.value not in GPU_TEXTURE_FACTORIES:
            return None
        new_class, fixed, flag_constants = GPU_TEXTURE_FACTORIES[method.value]
        parsed = self._arguments(index + 3)
        if parsed is None:
            return None
        close, arguments = parsed
        if not fixed <= len(arguments) <= fixed + len(flag_constants) + 1:
            return None
        usage = ["GPU_TEXTURE_USE_SAMPLED"]
        for constant, argument in zip(flag_constants, arguments[fixed:], strict=False):
            if self._is_literal(argument, TokenKind.TRUE):
                usage.append(constant)
            elif not self._is_literal(argument, TokenKind.FALSE):
                usage.append(f"({self._text(argument)} ? {constant} : 0)")
        linear = arguments[fixed + len(flag_constants) :]
        tail = ""
        if linear:
            tail = f", {' | '.join(usage)}, {self._text(linear[0])}"
        elif len(usage) > 1:
            tail = f", {' | '.join(usage)}"
        last_fixed_end = spans[arguments[fixed - 1][1] - 1].end
        return TextEdit(
            spans[index].start,
            spans[close].start,
            f"{new_class}.create{self._source[spans[index + 3].start : last_fixed_end]}{tail}",
        )

    def _match_image_texture(self, index: int) -> TextEdit | None:
        """`GPUImageTexture(device, image)` and a declaration's `GPUImageTexture` type."""
        spans = self._spans
        previous = spans[index - 1].token.type if index > 0 else None
        if previous in {TokenKind.DOT, TokenKind.QUESTION_DOT, TokenKind.ARROW}:
            return None
        following = spans[index + 1].token.type
        if following is TokenKind.LPAREN:
            parsed = self._arguments(index + 1)
            if parsed is None or len(parsed[1]) != 2 or spans[parsed[0] + 1].token.type is TokenKind.LBRACE:
                return None
            start = index - 1 if previous is TokenKind.NEW else index
            return TextEdit(spans[start].start, spans[index].end, "GPUTexture2D.fromImage")
        if following is TokenKind.QUESTION:
            following = spans[index + 2].token.type
        if following is TokenKind.IDENT and previous is not TokenKind.NEW:
            return TextEdit(spans[index].start, spans[index].end, "GPUTexture2D")
        return None

    # -- GPUTexture -> GPUTexture2D / GPUTexture2DArray / GPUTexture3D ------------------------------

    def _texture_type_edits(self, flags: list[MigrationDiagnostic]) -> list[TextEdit]:
        spans = self._spans
        flows: dict[tuple[tuple[str, int], str], GpuTextureFlow] = {}
        for declaration in self._declarations:
            flow = flows.setdefault(self._entity(declaration), GpuTextureFlow())
            if declaration.type_name in GPU_TEXTURE_CLASSES:
                flow.kinds.add(declaration.type_name)
            elif declaration.type_name != "GPUTexture" or self._is_parameter(declaration):
                flow.unknown = True  # a parameter's first value comes from callers this file may not hold
            if spans[declaration.name_index + 1].token.type is TokenKind.EQ:
                self._record_flow(flow, declaration.name_index + 2)

        declared_names = {declaration.name_index for declaration in self._declarations}
        for index in range(len(spans) - 1):
            if spans[index].token.type is not TokenKind.IDENT or spans[index + 1].token.type is not TokenKind.EQ:
                continue
            if index in declared_names:
                continue
            field_only = False
            if index > 0 and spans[index - 1].token.type in {
                TokenKind.DOT,
                TokenKind.QUESTION_DOT,
                TokenKind.ARROW,
            }:
                if index < 2 or spans[index - 2].token.type is not TokenKind.SELF:
                    continue
                if index >= 3 and spans[index - 3].token.type is TokenKind.DOT:
                    continue
                field_only = True
            visible = self._visible(spans[index].token.value, index, field_only=field_only)
            if visible:
                self._record_flow(flows[self._entity(visible[0])], index + 2)

        resolved = self._resolve_flows(flows)
        edits: list[TextEdit] = []
        for declaration in self._declarations:
            if declaration.type_name != "GPUTexture" or declaration.type_index < 0:
                continue
            kind = resolved.get(self._entity(declaration))
            if kind is None:
                flags.append(
                    self._flag(
                        self._filename,
                        spans[declaration.type_index].token,
                        f"`GPUTexture {declaration.name}`: choose GPUTexture2D, GPUTexture2DArray or GPUTexture3D by hand (no single factory assigns it in this file)",
                    )
                )
                continue
            edits.append(
                TextEdit(
                    spans[declaration.type_index].start,
                    spans[declaration.type_index].end,
                    kind,
                )
            )
        edits.extend(self._return_type_edits(resolved, flags))
        return edits

    @staticmethod
    def _entity(declaration: GpuDeclaration) -> tuple[tuple[str, int], str]:
        return declaration.scope, declaration.name

    def _is_parameter(self, declaration: GpuDeclaration) -> bool:
        kind, scope = declaration.scope
        return kind == "signature" or (kind == "function" and declaration.name_index < self._parameter_ends[scope])

    def _value_kind(self, position: int, terminator: TokenKind) -> tuple[str, tuple[tuple[str, int], str] | None]:
        """Classify the expression at `position` that must run to `terminator`: ("kind", (_, class))
        for a texture factory call, ("entity", key) for a declared name, ("none", None) for `null`,
        else ("unknown", None)."""
        spans = self._spans
        head = spans[position].token
        if head.type is TokenKind.NULL and spans[position + 1].token.type is terminator:
            return "none", None
        field_only = False
        name_index = position
        if head.type is TokenKind.SELF and spans[position + 1].token.type is TokenKind.DOT:
            field_only = True
            name_index = position + 2
        if name_index + 1 < len(spans) and spans[name_index].token.type is TokenKind.IDENT:
            if spans[name_index + 1].token.type is terminator:
                visible = self._visible(spans[name_index].token.value, name_index, field_only=field_only)
                return ("entity", self._entity(visible[0])) if visible else ("unknown", None)
        if field_only:
            return "unknown", None
        if head.type is TokenKind.NEW:
            position += 1
            head = spans[position].token
        if head.type is not TokenKind.IDENT or position + 3 >= len(spans):
            return "unknown", None
        kind: str | None = None
        open_index = position + 1
        if spans[position + 1].token.type is TokenKind.LPAREN and head.value == "GPUImageTexture":
            kind = "GPUTexture2D"
        elif spans[position + 1].token.type is TokenKind.DOT and spans[position + 2].token.type is TokenKind.IDENT:
            kind = GPU_FACTORY_RESULTS.get((head.value, spans[position + 2].token.value))
            open_index = position + 3
        if kind not in GPU_TEXTURE_CLASSES or spans[open_index].token.type is not TokenKind.LPAREN:
            return "unknown", None
        close = ExpressionMigrator._find_matching_close(spans, open_index, TokenKind.LPAREN, TokenKind.RPAREN)
        if close is None or spans[close + 1].token.type is not terminator:
            return "unknown", None
        return "kind", (("kind", 0), kind)

    def _record_flow(self, flow: GpuTextureFlow, position: int) -> None:
        category, value = self._value_kind(position, TokenKind.SEMICOLON)
        if category == "kind" and value is not None:
            flow.kinds.add(value[1])
        elif category == "entity" and value is not None:
            flow.sources.add(value)
        elif category == "unknown":
            flow.unknown = True

    @staticmethod
    def _resolve_flows(
        flows: dict[tuple[tuple[str, int], str], GpuTextureFlow],
    ) -> dict[tuple[tuple[str, int], str], str]:
        """An entity resolves when every value assigned to it, directly or through another
        resolved entity, comes from one kind of factory."""
        kinds = {key: set(flow.kinds) for key, flow in flows.items()}
        unknown = {key for key, flow in flows.items() if flow.unknown}
        changed = True
        while changed:
            changed = False
            for key, flow in flows.items():
                for source in flow.sources:
                    if source == key:
                        continue
                    if source not in flows or source in unknown or not (kinds[source] or flows[source].sources):
                        if key not in unknown:
                            unknown.add(key)
                            changed = True
                    elif not kinds[source] <= kinds[key]:
                        kinds[key] |= kinds[source]
                        changed = True
        return {key: next(iter(found)) for key, found in kinds.items() if key not in unknown and len(found) == 1}

    def _return_type_edits(
        self,
        resolved: dict[tuple[tuple[str, int], str], str],
        flags: list[MigrationDiagnostic],
    ) -> list[TextEdit]:
        spans = self._spans
        edits: list[TextEdit] = []
        for index in range(len(spans) - 3):
            token = spans[index].token
            if token.type is not TokenKind.IDENT or token.value != "GPUTexture":
                continue
            if index > 0 and spans[index - 1].token.type in {
                TokenKind.DOT,
                TokenKind.NEW,
            }:
                continue
            name_index = index + 2 if spans[index + 1].token.type is TokenKind.QUESTION else index + 1
            if (
                spans[name_index].token.type is not TokenKind.IDENT
                or spans[name_index + 1].token.type is not TokenKind.LPAREN
            ):
                continue
            function = self._function_of[name_index + 1]
            found: set[str] = set()
            sound = function != -1
            position = name_index + 1
            while sound and position < len(spans) and self._function_of[position] == function:
                if spans[position].token.type is TokenKind.RETURN:
                    category, value = self._value_kind(position + 1, TokenKind.SEMICOLON)
                    if category == "kind" and value is not None:
                        found.add(value[1])
                    elif category == "entity" and value in resolved:
                        found.add(resolved[value])
                    elif category != "none":
                        sound = False
                position += 1
            if sound and len(found) == 1:
                edits.append(TextEdit(spans[index].start, spans[index].end, next(iter(found))))
            else:
                flags.append(
                    self._flag(
                        self._filename,
                        token,
                        f"`GPUTexture {spans[name_index].token.value}(...)`: choose the returned texture class by hand",
                    )
                )
        return edits

    @staticmethod
    def _flag(filename: str, token: Token, message: str) -> MigrationDiagnostic:
        return MigrationDiagnostic(
            path=filename,
            line=token.line,
            col=token.col,
            severity="info",
            code=GPU_HAND_PORT_CODE,
            message=message,
        )


# --- end of the GPU stdlib migration -------------------------------------------------------------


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
    parser.add_argument(
        "--keep-prelude-imports",
        action="store_true",
        help="keep imports the Core prelude supplies, for trees transpiled with --no-stdlib",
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
    migrator = BtrcMigrator(keep_prelude_imports=args.keep_prelude_imports)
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
    if summary.prelude_imports_removed:
        print(
            f"btrc-migrate: removed {summary.prelude_imports_removed} import(s) the Core prelude supplies; "
            "transpile these programs without --no-stdlib, or rerun with --keep-prelude-imports for trees that keep it",
            file=sys.stderr,
        )
    if summary.quoted_line_warnings:
        print(
            f"btrc-migrate: {summary.quoted_line_warnings} rewritten line(s) are quoted verbatim in other files "
            "(BTRC-MIG009); update those copies by hand",
            file=sys.stderr,
        )

    if summary.errors > 0:
        return 2
    if args.check and summary.has_unmigrated:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
