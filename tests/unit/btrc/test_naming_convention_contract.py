"""btrc source spells the names it owns in camelCase.

btrc's convention is camelCase members, parameters and locals over PascalCase
types. The Python reference compiler keeps Python's snake_case; neither
language borrows the other's spelling. Every `.btrc` file in the repository is
held to this, not just the self-hosted compiler.

The exceptions are all foreign names, which must keep the spelling C gave
them, and each has a source rather than a hand-written list that would drift:
the hosted-ABI repository covers `size_t` and its neighbours, the
repository's own C and Objective-C sources cover the stdlib shims, native
fixtures and example packages that btrc links against, the native-binding
manifests cover the symbols a package imports from a system header, and a
small tuple below covers system-header struct members, which have no
declaration site to consult because btrc passes `entry->d_name` straight
through to C.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

from src.compiler.python.abi.hosted import HostedAbiRepository
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.syntax.tokens import TokenKind
from tests.harness.toolchains import TOOL_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
SELFHOST = REPO / "src/compiler/btrc"

_SNAKE_CASE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")

# Members of structures the system headers declare. btrc has no declaration
# for these -- a member access on a foreign pointer is emitted verbatim -- so
# unlike every other foreign name there is nothing in the tree to read them
# from. Each is grouped by the structure that owns it.
_PLATFORM_STRUCT_MEMBERS = frozenset(
    {
        "ai_addr",
        "ai_family",
        "ai_socktype",  # struct addrinfo
        "d_name",  # struct dirent
        "decimal_point",  # struct lconv
        "c_lflag",
        "c_oflag",  # struct termios
        "it_interval",
        "it_value",  # struct itimerval
        "pti_threadnum",  # struct proc_taskinfo
        "pw_dir",
        "pw_name",
        "pw_uid",  # struct passwd
        "rlim_cur",
        "rlim_max",  # struct rlimit
        "rm_eo",
        "rm_so",  # regmatch_t
        "ru_maxrss",
        "ru_stime",
        "ru_utime",  # struct rusage
        "s_addr",  # struct in_addr
        "sin_addr",
        "sin_family",
        "sin_port",  # struct sockaddr_in
        "st_dev",
        "st_ino",
        "st_nlink",
        "st_size",
        "st_uid",  # struct stat
        "sun_family",
        "sun_path",  # struct sockaddr_un
        "tm_hour",
        "tm_mday",
        "tm_min",
        "tm_mon",
        "tm_sec",
        "tm_year",  # struct tm
        "tv_usec",  # struct timeval
        "ws_col",
        "ws_row",  # struct winsize
    }
)

_C_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])([A-Z])")


def _tracked(pattern: str) -> list[str]:
    # A container mounts the checkout under another uid; git refuses such a
    # repository unless told the directory is safe.
    listing = subprocess.run(
        ["git", "-c", "safe.directory=*", "ls-files", pattern],
        capture_output=True,
        check=True,
        cwd=REPO,
        text=True,
        timeout=TOOL_TIMEOUT,
    ).stdout.split()
    assert listing, f"no tracked files match {pattern}"
    return listing


def _snake_case_of(name: str) -> str:
    return _CAMEL_BOUNDARY.sub(r"_\1", name).lower()


def _foreign_names() -> frozenset[str]:
    """Every C name the hosted ABI lets btrc source spell verbatim."""

    abi = HostedAbiRepository()
    return frozenset(
        abi.function_names
        | abi.macros
        | abi.objects
        | abi.types
        | abi.typedefs
        | abi.owned_names
        | abi.native_names
        | abi.platform_function_names
        | abi.platform_macro_names
        | abi.platform_object_names
        | abi.platform_type_names
        | abi.platform_typedef_names
    )


# Compute intrinsics and contextual annotation words the language itself spells
# in snake_case (`gpu_id()`, `@blocking(...)` effect categories).
_LANGUAGE_INTRINSICS = frozenset(
    {
        "gpu_id",
        "blocking_io",
        "gpu_wait",
        "thread_wait",
        "heavy_compute",
        "process_spawn",
    }
)

_FSTRING = re.compile(r'f"(?:[^"\\\n]|\\.)*"')
_INTERPOLATION = re.compile(r"\{[^{}]*\}")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _interpolated_names(text: str) -> set[str]:
    """Identifiers an f-string interpolates.

    The lexer hands back one token for the whole f-string, so a field named
    inside {...} never appears as an IDENT even though the analyzer resolves
    it like any other member access.
    """

    names: set[str] = set()
    for literal in _FSTRING.findall(text):
        for span in _INTERPOLATION.findall(literal):
            names.update(_WORD.findall(span))
    return names


def test_self_hosted_compiler_owns_only_camel_case_names() -> None:
    """The compiler is held to the narrowest allowlist.

    It links against no fixture and no example package, so only hosted ABI
    names and members of system-header structures are foreign spellings.
    """

    foreign = _foreign_names() | _PLATFORM_STRUCT_MEMBERS
    sources = sorted(SELFHOST.rglob("*.btrc"))
    assert sources, "no self-hosted compiler sources found"
    offenders: dict[str, set[str]] = {}
    for source in sources:
        owned = _owned_snake_case_names(source, foreign)
        if owned:
            offenders[str(source.relative_to(REPO))] = owned

    assert not offenders, "btrc sources must spell owned names in camelCase: " + _report(offenders)


def _repository_c_names() -> frozenset[str]:
    """Identifiers the repository's own C and Objective-C sources spell.

    A stdlib shim, a native test fixture and an example package all expose C
    functions that btrc reaches by their C name, and C names them in
    snake_case. Respelling only the btrc side leaves the C definition behind
    and the program fails to link, so those spellings are read from the C
    sources rather than assumed.
    """

    names: set[str] = set()
    for pattern in ("*.c", "*.h", "*.m", "*.mm"):
        for relative in _tracked(pattern):
            source = _C_COMMENT.sub(" ", (REPO / relative).read_text(errors="ignore"))
            names.update(_WORD.findall(source))
    return frozenset(names)


def _native_binding_names() -> frozenset[str]:
    """Identifiers a package imports from a foreign header.

    A `[[native.bindings]]` entry names a header and the symbols btrc takes
    from it. When that header is the system's rather than the repository's --
    ALSA, AppKit, FreeType -- there is no C source in the tree spelling
    those names, so the manifest is their declaration site. Entries are not
    always bare identifiers (an Objective-C selector reads
    `-[NSMenuItem setTitle:]`), so words are pulled out of each entry rather
    than matched whole.
    """

    names: set[str] = set()
    for relative in _tracked("*btrc.toml"):
        manifest = tomllib.loads((REPO / relative).read_text())
        native = manifest.get("native")
        if not isinstance(native, dict):
            continue
        for binding in native.get("bindings", ()):
            for entry in binding.get("symbols", ()):
                names.update(_WORD.findall(entry))
    return frozenset(names)


def _owned_snake_case_names(source: Path, foreign: frozenset[str]) -> set[str]:
    """Snake_case identifiers a btrc source spells that no foreign name explains."""

    text = source.read_text()
    spelled = {
        token.value for token in Lexer(text, str(source)).tokenize() if token.type is TokenKind.IDENT
    } | _interpolated_names(text)
    return {name for name in spelled if _SNAKE_CASE.match(name) and name not in foreign}


def _report(offenders: dict[str, set[str]]) -> str:
    return "; ".join(f"{path}: {', '.join(sorted(names))}" for path, names in sorted(offenders.items()))


def test_every_btrc_source_owns_only_camel_case_names() -> None:
    """The convention covers the stdlib, the corpus and the examples too."""

    foreign = (
        _foreign_names()
        | _repository_c_names()
        | _native_binding_names()
        | _PLATFORM_STRUCT_MEMBERS
        | _LANGUAGE_INTRINSICS
    )
    offenders: dict[str, set[str]] = {}
    for relative in _tracked("*.btrc"):
        owned = _owned_snake_case_names(REPO / relative, foreign)
        if owned:
            offenders[relative] = owned

    assert not offenders, "btrc sources must spell owned names in camelCase: " + _report(offenders)


def test_no_extern_was_respelled_away_from_its_c_definition() -> None:
    """An `extern` names a C symbol, so respelling it strands the definition.

    This is the failure mode the camelCase migration hit: an example package's
    btrc started declaring `leafValue` while its header still defined
    `leaf_value`, and the link failed with an undefined symbol. That example
    now imports both symbols through `[[native.bindings]]`, which read the
    header's own spelling, so it declares no extern at all; handwritten
    externs elsewhere still need this check. Rather than
    keep a list of the symbols C owns -- libc's are declared in headers this
    repository cannot read -- the check looks for the fingerprint of a
    half-finished rename: an extern the C sources do not spell, whose
    snake_case form they do.
    """

    declaration = re.compile(r"^\s*extern\b[^;{]*?\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
    native = _repository_c_names()
    offenders: dict[str, set[str]] = {}
    for relative in _tracked("*.btrc"):
        for line in (REPO / relative).read_text(errors="ignore").splitlines():
            match = declaration.match(line)
            if not match:
                continue
            name = match.group(1)
            if name not in native and _snake_case_of(name) in native:
                offenders.setdefault(relative, set()).add(name)

    assert not offenders, "externs respelled away from the C definition beside them: " + _report(offenders)


def test_every_btrc_file_is_named_in_pascal_case() -> None:
    """A btrc file is named for what it declares, so the name is PascalCase.

    No underscore and no leading lowercase letter, anywhere in the tree. The
    corpus runner keys golden output to the stem and the stdlib resolves
    `import Library.X` to `X.btrc`, so a name is API, not decoration.
    """

    offenders = sorted(
        relative
        for relative in _tracked("*.btrc")
        if "_" in Path(relative).stem or not Path(relative).stem[:1].isupper()
    )

    assert not offenders, "btrc file names must be PascalCase: " + ", ".join(offenders)


def test_every_golden_belongs_to_a_corpus_source() -> None:
    """`expected/<Stem>.stdout` and `<Stem>.btrc` are renamed together."""

    orphans: list[str] = []
    for relative in _tracked("*.stdout"):
        golden = Path(relative)
        if golden.parent.name != "expected":
            continue
        if not (REPO / golden.parent.parent / (golden.stem + ".btrc")).is_file():
            orphans.append(relative)

    assert not orphans, "golden output with no source: " + ", ".join(sorted(orphans))


# The Khronos Vulkan headers are vendored unchanged (docs/design/gpu-native.md,
# decision 24). Their directory names are the headers' own include paths:
# vulkan_core.h includes "vk_video/...", so they keep the upstream spelling.
_VENDORED_HEADER_TREES = (Path("GPU/Vulkan/khronos"),)


def test_stdlib_package_directories_and_modules_use_pascal_case_acronyms() -> None:
    """Owned packages use exact case; the Windows POSIX overlays live in src/runtime/windows-posix."""
    library = REPO / "src/stdlib"
    acronyms = re.compile(r"(?:MacOs|Gui|Gpu|Ui|Http|Html|Jsonx?|Toml|Cli|Io|Dds|Spsc|Sha)(?=[A-Z0-9]|$)")
    offenders = []
    package_directories: set[Path] = set()
    for relative in _tracked("src/stdlib/*"):
        source = Path(relative).relative_to("src/stdlib")
        for directory in source.parents:
            if directory == Path("."):
                continue
            package_directories.add(directory)
            if any(directory == tree or tree in directory.parents for tree in _VENDORED_HEADER_TREES):
                continue
            if not re.fullmatch(r"[A-Z][A-Za-z0-9]*", directory.name) or acronyms.search(directory.name):
                offenders.append(str(directory))
        if source.suffix == ".btrc" and acronyms.search(source.stem):
            offenders.append(str(source))
        if source.suffix == ".btrc":
            # A declaration, not a static method (`class BtrcGpuBatch* beginBatch(`)
            # whose return type is a foreign C spelling.
            declarations = re.findall(
                r"^\s*(?:abstract\s+)?(?:class|struct|enum|interface)\s+([A-Z][A-Za-z0-9]*)"
                r"\s*(?:<[^<>{}()]*>)?\s*(?:extends\b|implements\b|\{|$)",
                (library / source).read_text(),
                re.MULTILINE,
            )
            offenders.extend(f"{source}: {name}" for name in declarations if acronyms.search(name))
        assert (library / source).is_file(), f"missing stdlib file: {source}"
    # Only tracked files define packages. Inspect each expected directory's
    # actual entry name: APFS lookup alone hides a case-only rename.
    disk_directories: dict[Path, set[str]] = {}
    for directory in sorted(package_directories):
        parent = library / directory.parent
        if parent not in disk_directories:
            disk_directories[parent] = {entry.name for entry in parent.iterdir() if entry.is_dir()}
        assert directory.name in disk_directories[parent], f"missing exact-case stdlib directory: {directory}"
    assert not offenders, "stdlib package/module spelling: " + ", ".join(sorted(set(offenders)))


def test_a_package_facade_is_imported_by_its_package_name() -> None:
    """`Library.GUI` names the GUI facade; `Library.GUI.GUI` is the same file twice.

    A package whose facade module shares its name resolves `import Library.<G>;`
    to `<G>/<G>.btrc`, so the doubled spelling is a second name for one module.
    """

    doubled = re.compile(r"\bLibrary(?:\.[A-Z][A-Za-z0-9]*)*\.([A-Z][A-Za-z0-9]*)\.\1\b")
    records: set[str] = set()
    offenders = sorted(
        f"{relative}: {match.group(0)}"
        for pattern in ("*.btrc", "*.md", "*.toml")
        for relative in _tracked(pattern)
        if relative not in records
        for match in doubled.finditer((REPO / relative).read_text())
    )

    assert not offenders, "import the package facade as Library.<G>: " + ", ".join(offenders)
