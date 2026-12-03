"""The suite's shared cache of self-hosted compilers and helper drivers (tests/harness/cache.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.cache import (
    ENTRY,
    REFERENCE,
    REPO,
    SELFHOST,
    ReferenceCompilerInputs,
    SelfhostCompilerCache,
    reference_compiler_flags,
)
from tests.harness.toolchains import TRANSPILE_TIMEOUT

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the stand-in compilers are shell scripts")


@pytest.fixture(autouse=True)
def _no_shared_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cache made without a root is its stand-in checkout's own, as `configured_root` reads it.

    A gate that shares one root between checkouts sets ``BTRC_TEST_COMPILER_CACHE``
    for the whole session. Left in place, it would point these caches at that
    real root and fill it with stand-in compilers and drivers.
    """

    monkeypatch.delenv(SelfhostCompilerCache.ROOT_VARIABLE, raising=False)


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


def _toolchain(directory: Path, version: str = "stand-in cc 1.0") -> Path:
    """A C compiler that reports `version` and writes its output argument."""

    return _script(
        directory / "cc",
        f'if [ "$1" = --version ]; then echo "{version}"; exit 0; fi\n'
        'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then shift; echo built > "$1"; fi; shift; done\n',
    )


def _transpiler(directory: Path, log: Path) -> Path:
    """A self-hosted compiler that records each source it is given and writes its `-o` argument."""

    return _script(
        directory / "btrcc",
        f'echo "$1" >> "{log}"\nwhile [ $# -gt 0 ]; do if [ "$1" = -o ]; then shift; echo c > "$1"; fi; shift; done\n',
    )


def _checkout(root: Path) -> Path:
    """The smallest tree the fingerprint reads: one file of each input category it covers."""

    for relative in (
        "src/compiler/python/main.py",
        "src/compiler/btrc/BtrccMain.btrc",
        "src/stdlib/Core/Collections/Vector.btrc",
        "src/stdlib/UI/Native/IWindow.btrc",
        "src/stdlib/btrc.toml",
        "src/language/grammar.ebnf",
        "src/runtime/core/core.c",
        "src/compiler/codegen/main.py",
        "tests/Driver.btrc",
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{relative}\n")
    return root


class _Inputs:
    """What building the stand-in compiler reads from its checkout's stdlib."""

    def __init__(
        self,
        repo: Path,
        modules=("Core/Collections/Vector.btrc",),
        owners=(("Vector", ("Core/Collections/Vector.btrc",)),),
    ) -> None:
        self.repo, self.modules, self.owners = repo, modules, owners

    def files(self) -> tuple[Path, ...]:
        return tuple(sorted((self.repo / "src/stdlib" / name).resolve() for name in (*self.modules, "btrc.toml")))

    def symbol_owners(self):
        return self.owners


def _cache(compiler: Path, repo: Path, root: Path | None = None, **inputs) -> SelfhostCompilerCache:
    return SelfhostCompilerCache([str(compiler)], repo=repo, root=root, compiler_inputs=_Inputs(repo, **inputs))


def test_fingerprint_follows_the_sources_and_the_toolchain(tmp_path: Path) -> None:
    repo, cc = _checkout(tmp_path / "checkout"), _toolchain(tmp_path / "tools")
    key = _cache(cc, repo).fingerprint()

    assert _cache(cc, repo).fingerprint() == key
    # A second checkout of the same tree, somewhere else, is the same compiler.
    assert _cache(cc, _checkout(tmp_path / "clone")).fingerprint() == key
    # Another toolchain is not, even when it reports the same version.
    assert _cache(_toolchain(tmp_path / "other"), repo).fingerprint() != key
    assert _cache(_toolchain(tmp_path / "newer", "stand-in cc 2.0"), repo).fingerprint() != key
    (repo / "src/compiler/btrc/BtrccMain.btrc").write_text("edited\n")
    assert _cache(cc, repo).fingerprint() != key


def test_cache_root_is_the_checkouts_unless_one_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert SelfhostCompilerCache.configured_root(tmp_path) == tmp_path / "build" / "test-btrcc"
    monkeypatch.setenv(SelfhostCompilerCache.ROOT_VARIABLE, str(tmp_path / "shared"))
    assert SelfhostCompilerCache.configured_root(tmp_path) == tmp_path / "shared"
    for invalid in ("", "relative/cache"):
        monkeypatch.setenv(SelfhostCompilerCache.ROOT_VARIABLE, invalid)
        with pytest.raises(ValueError, match="absolute directory"):
            SelfhostCompilerCache.configured_root(tmp_path)


def test_checkouts_sharing_a_root_build_each_compiler_and_driver_once(tmp_path: Path) -> None:
    cc, log, shared = _toolchain(tmp_path / "tools"), tmp_path / "transpiled", tmp_path / "shared"
    btrcc = _transpiler(tmp_path / "tools", log)
    first = _cache(cc, _checkout(tmp_path / "checkout"), shared)
    second = _cache(cc, _checkout(tmp_path / "clone"), shared)

    built = first.driver(first.repo / "tests/Driver.btrc", compile_flags=("-pedantic-errors",), selfhost_compiler=btrcc)
    assert built == shared / "drivers" / built.parent.name / "driver" and built.read_text() == "built\n"
    # The other checkout's copy of the same tracked source is the same driver: nothing is transpiled again.
    again = second.driver(
        second.repo / "tests/Driver.btrc", compile_flags=("-pedantic-errors",), selfhost_compiler=btrcc
    )
    assert again == built
    assert log.read_text().splitlines() == [str(first.repo / "tests/Driver.btrc")]
    # Other flags are another driver compiled from the same C: nothing is transpiled for them.
    other = first.driver(first.repo / "tests/Driver.btrc", selfhost_compiler=btrcc)
    assert other != built and other.read_text() == "built\n"
    assert len(log.read_text().splitlines()) == 1
    # An edited source is another driver.
    (second.repo / "tests/Driver.btrc").write_text("edited\n")
    edited = second.driver(
        second.repo / "tests/Driver.btrc", compile_flags=("-pedantic-errors",), selfhost_compiler=btrcc
    )
    assert edited != built and len(log.read_text().splitlines()) == 2


def test_each_flag_set_compiles_the_one_transpiled_c(tmp_path: Path) -> None:
    """A driver is transpiled once; every flag set it is asked for compiles that C."""

    log, compiled = tmp_path / "transpiled", tmp_path / "compiled"
    cc = _script(
        tmp_path / "tools" / "cc",
        'if [ "$1" = --version ]; then echo "stand-in cc 1.0"; exit 0; fi\n'
        f'echo "$*" >> "{compiled}"\n'
        'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then shift; echo built > "$1"; fi; shift; done\n',
    )
    btrcc = _transpiler(tmp_path / "tools", log)
    cache = _cache(cc, _checkout(tmp_path / "checkout"), tmp_path / "cache")
    source = cache.repo / "tests/Driver.btrc"

    plain = cache.driver(source, selfhost_compiler=btrcc)
    strict = cache.driver(source, compile_flags=("-pedantic-errors",), selfhost_compiler=btrcc)

    assert plain != strict and len(log.read_text().splitlines()) == 1
    generated = {line.split()[-5] for line in compiled.read_text().splitlines()}
    assert len(generated) == 1 and Path(generated.pop()).read_text() == "c\n"
    assert [line.split()[:-5] for line in compiled.read_text().splitlines()] == [
        ["-std=c11"],
        ["-std=c11", "-pedantic-errors"],
    ]
    # Each binary is built once.
    assert cache.driver(source, compile_flags=("-pedantic-errors",), selfhost_compiler=btrcc) == strict
    assert len(compiled.read_text().splitlines()) == 2


def test_a_compiler_variant_compiles_the_cached_compiler_c_again(tmp_path: Path) -> None:
    """A `-D` seam costs a C compile of the cached compiler, not a transpile of its entry point."""

    log, compiled = tmp_path / "transpiled", tmp_path / "compiled"
    cc = _script(
        tmp_path / "tools" / "cc",
        'if [ "$1" = --version ]; then echo "stand-in cc 1.0"; exit 0; fi\n'
        f'echo "$*" >> "{compiled}"\n'
        'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then shift; echo built > "$1"; fi; shift; done\n',
    )
    btrcc = _transpiler(tmp_path / "tools", log)
    cache = _cache(cc, _checkout(tmp_path / "checkout"), tmp_path / "cache")
    output = cache.root / cache.fingerprint()
    output.mkdir(parents=True)
    (output / "btrcc.c").write_text("compiler c\n")
    session = _script(output / "btrcc", "exit 0\n")

    variant = cache.compiler_variant(("-DSEAM=0",), selfhost_compiler=session)

    assert variant.read_text() == "built\n" and not log.exists()
    assert compiled.read_text().split()[:3] == ["-std=c11", "-DSEAM=0", str(output / "btrcc.c")]
    assert cache.compiler_variant(("-DSEAM=0",), selfhost_compiler=session) == variant
    assert cache.compiler_variant(("-DSEAM=1",), selfhost_compiler=session) != variant
    # A session compiler from outside the cache has no C beside it here: its entry point is transpiled with it.
    outside = cache.compiler_variant(("-DSEAM=0",), selfhost_compiler=btrcc)
    assert outside != variant and log.read_text().splitlines() == [str(cache.repo / ENTRY)]


def test_a_compiler_variant_transpiles_when_cached_compiler_lacks_c(tmp_path: Path) -> None:
    """A prepared cache binary shipped without btrcc.c falls back to transpiling the entry point."""

    log, compiled = tmp_path / "transpiled", tmp_path / "compiled"
    cc = _script(
        tmp_path / "tools" / "cc",
        'if [ "$1" = --version ]; then echo "stand-in cc 1.0"; exit 0; fi\n'
        f'echo "$*" >> "{compiled}"\n'
        'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then shift; echo built > "$1"; fi; shift; done\n',
    )
    cache = _cache(cc, _checkout(tmp_path / "checkout"), tmp_path / "cache")
    output = cache.root / cache.fingerprint()
    output.mkdir(parents=True)
    session = _script(
        output / "btrcc",
        f'echo "$1" >> "{log}"\n'
        'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then shift; echo "prepared c" > "$1"; fi; shift; done\n',
    )

    variant = cache.compiler_variant(("-DSEAM=0",), selfhost_compiler=session)

    assert variant.read_text() == "built\n"
    assert log.read_text().splitlines() == [str(cache.repo / ENTRY)]
    assert compiled.read_text().split()[:2] == ["-std=c11", "-DSEAM=0"]


def test_helper_drivers_are_transpiled_by_the_selfhost_compiler_unless_the_reference_is_asked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cc, log = _toolchain(tmp_path / "tools"), tmp_path / "transpiled"
    btrcc = _transpiler(tmp_path / "tools", log)
    cache = _cache(cc, _checkout(tmp_path / "checkout"))
    source = cache.repo / "tests/Driver.btrc"
    # The reference compiler is this interpreter running src.compiler.python.main in the checkout.
    package = cache.repo / "src/compiler/python"
    for directory in (cache.repo / "src", cache.repo / "src/compiler", package):
        (directory / "__init__.py").write_text("")
    (package / "main.py").write_text(
        "import sys\n"
        f"open({str(log)!r}, 'a').write('reference ' + sys.argv[1] + '\\n')\n"
        "open(sys.argv[sys.argv.index('-o') + 1], 'w').write('c\\n')\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(cache.repo))

    selfhost = cache.driver(source, selfhost_compiler=btrcc)
    reference = cache.driver(source, frontend=REFERENCE)

    assert selfhost != reference
    assert log.read_text().splitlines() == [str(source), f"reference {source}"]
    assert cache.driver(source, frontend=SELFHOST, selfhost_compiler=btrcc) == selfhost
    with pytest.raises(ValueError, match="unknown driver frontend"):
        cache.driver(source, frontend="python")


def test_a_failed_driver_build_is_reported_to_the_whole_run_and_tried_again_by_the_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cc, log = _toolchain(tmp_path / "tools"), tmp_path / "transpiled"
    broken = _script(tmp_path / "tools" / "broken", f'echo "$1" >> "{log}"\necho "no such module" >&2\nexit 1\n')
    cache = _cache(cc, _checkout(tmp_path / "checkout"))
    source = cache.repo / "tests/Driver.btrc"

    monkeypatch.setenv("PYTEST_XDIST_TESTRUNUID", "first-run")
    with pytest.raises(AssertionError, match="no such module"):
        cache.driver(source, selfhost_compiler=broken)
    # Another worker of the same run is told, without spending the build again.
    with pytest.raises(AssertionError, match="no such module"):
        _cache(cc, cache.repo).driver(source, selfhost_compiler=broken)
    assert len(log.read_text().splitlines()) == 1

    monkeypatch.setenv("PYTEST_XDIST_TESTRUNUID", "second-run")
    built = cache.driver(source, selfhost_compiler=_transpiler(tmp_path / "tools", log))
    assert built.read_text() == "built\n" and len(log.read_text().splitlines()) == 2
    assert not list((cache.root / "drivers").glob("*/failure-*"))


def test_ensure_points_the_checkout_at_the_compiler_it_resolved(tmp_path: Path) -> None:
    cc = _toolchain(tmp_path / "tools")
    repo = _checkout(tmp_path / "checkout")
    for root in (None, tmp_path / "shared"):
        cache = _cache(cc, repo, root)
        # A compiler already in the cache is reused, never rebuilt.
        binary = _script(cache.root / cache.fingerprint() / "btrcc", "exit 0\n")
        current = cache.ensure()
        link = repo / "build" / "btrcc-test"
        assert current == link / "btrcc" and current.resolve() == binary.resolve()
        # Inside the checkout the link is relative, so it holds where the checkout is mounted elsewhere.
        assert os.path.isabs(os.readlink(link)) == (root is not None)


def test_the_compiler_is_built_as_the_bootstraps_first_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One reference build serves the suite, the boundary check and stage 1 of the fixed point."""

    cc, log = _toolchain(tmp_path / "tools"), tmp_path / "transpiled"
    cache = _cache(cc, _checkout(tmp_path / "checkout"))
    package = cache.repo / "src/compiler/python"
    for directory in (cache.repo / "src", cache.repo / "src/compiler", package):
        (directory / "__init__.py").write_text("")
    (package / "main.py").write_text(
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "open(sys.argv[sys.argv.index('-o') + 1], 'w').write('c\\n')\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(cache.repo))
    before = cache.fingerprint()

    binary = cache.compiler_binary()

    assert binary == cache.root / before / "btrcc" and binary.read_text() == "built\n"
    flags = reference_compiler_flags()
    assert flags[0] == "--strict-imports" and flags[1] == "--target" and flags[3] == "--no-cache"
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        [ENTRY, *flags, "-o", str(binary.with_name("btrcc.c"))]
    ]
    # Built once: a second request, and the flags it was keyed with, find it.
    assert cache.compiler_binary() == binary and len(log.read_text().splitlines()) == 1
    monkeypatch.setattr("tests.harness.cache.reference_compiler_flags", lambda: ("--no-cache",))
    assert _cache(cc, cache.repo).fingerprint() != before


def test_compiler_key_covers_only_the_stdlib_the_compiler_reads(tmp_path: Path) -> None:
    cc, log = _toolchain(tmp_path / "tools"), tmp_path / "transpiled"
    btrcc = _transpiler(tmp_path / "tools", log)
    repo = _checkout(tmp_path / "checkout")
    driver = repo / "tests/Driver.btrc"
    compiler = _cache(cc, repo).fingerprint()
    built = _cache(cc, repo).driver(driver, selfhost_compiler=btrcc)

    # A module the compiler does not import: its compiler stays, while a driver, which may import it, is rebuilt.
    (repo / "src/stdlib/UI/Native/IWindow.btrc").write_text("edited\n")
    assert _cache(cc, repo).fingerprint() == compiler
    assert _cache(cc, repo).driver(driver, selfhost_compiler=btrcc) != built
    # The same module once the compiler imports it, and a symbol that changes hands.
    assert (
        _cache(cc, repo, modules=("Core/Collections/Vector.btrc", "UI/Native/IWindow.btrc")).fingerprint() != compiler
    )
    assert (
        _cache(
            cc, repo, owners=(("Vector", ("Core/Collections/Vector.btrc", "Core/Collections/List.btrc")),)
        ).fingerprint()
        != compiler
    )
    # A module the compiler does import.
    (repo / "src/stdlib/Core/Collections/Vector.btrc").write_text("edited\n")
    assert _cache(cc, repo).fingerprint() != compiler


def test_another_checkouts_compiler_inputs_must_be_named(tmp_path: Path) -> None:
    # The reference compiler reads the stdlib beside it, so it cannot answer for another tree.
    with pytest.raises(ValueError, match="another checkout's compiler inputs must be named"):
        SelfhostCompilerCache([str(_toolchain(tmp_path / "tools"))], repo=_checkout(tmp_path / "checkout"))


def test_the_compiler_reads_a_small_part_of_this_trees_stdlib() -> None:
    stdlib = REPO / "src" / "stdlib"
    inputs = ReferenceCompilerInputs()
    files = {path.relative_to(stdlib).as_posix() for path in inputs.files()}
    modules = {name for name in files if name.endswith(".btrc")}

    assert {
        "Core/Collections/Vector.btrc",
        "System/Process/Process.btrc",
        "System/FileSystem/FileSystem.btrc",
        "Crypto/Hash/SHA256.btrc",
    } <= modules
    assert 20 <= len(modules) < len(list(stdlib.rglob("*.btrc"))) // 4
    # Whole packages the compiler never imports contribute their manifest and nothing else.
    for package in (
        "UI/Native",
        "UI/Canvas",
        "Media/Audio",
        "Net/HTTP",
        "UI/Native/Tray",
        "Hardware/Bluetooth",
        "Hardware/USB",
    ):
        allowed = {f"{package}/btrc.toml"}
        if package == "UI/Native":
            allowed |= {"UI/Native/Tray/btrc.toml", "UI/Native/WebView/btrc.toml", "UI/Native/WebView/btrc.lock"}
        assert {name for name in files if name.startswith(f"{package}/")} <= allowed, package
    assert {path.relative_to(stdlib).as_posix() for path in stdlib.rglob("btrc.toml")} <= files
    owners = dict(inputs.symbol_owners())
    assert owners["Vector"] == ("Core/Collections/Vector.btrc",) and "Regex" in owners


_OPENED_BY_THE_FRONTEND = """
import json, os, sys
stdlib = os.path.realpath(sys.argv[1])
opened = set()
def record(event, arguments):
    if event == "open" and arguments and isinstance(arguments[0], (str, bytes)):
        path = os.path.realpath(os.fsdecode(arguments[0]))
        if path.startswith(stdlib + os.sep):
            opened.add(os.path.relpath(path, stdlib))
sys.addaudithook(record)
from src.compiler.python import Compiler, CompilerOptions
with open(sys.argv[2], encoding="utf-8") as source:
    Compiler().compile_frontend(source.read(), sys.argv[2], CompilerOptions(use_cache=False))
print(json.dumps(sorted(opened)))
"""


def test_every_stdlib_file_the_frontend_opens_for_the_compiler_is_in_its_key() -> None:
    """Ground truth for the narrowed key: what the reference compiler opens while it parses and analyzes the compiler."""

    stdlib = REPO / "src" / "stdlib"
    result = subprocess.run(
        [sys.executable, "-c", _OPENED_BY_THE_FRONTEND, str(stdlib), ENTRY],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    opened = set(json.loads(result.stdout.splitlines()[-1]))
    inputs = ReferenceCompilerInputs()
    keyed = {path.relative_to(stdlib).as_posix() for path in inputs.files()}
    # Beyond the keyed files, strict visibility reads the root modules to learn which one owns each
    # symbol (and the generated index of that); the key holds the owners themselves.
    owners = {name for _symbol, names in inputs.symbol_owners() for name in names}
    all_modules = {path.relative_to(stdlib).as_posix() for path in stdlib.rglob("*.btrc")}
    assert owners <= all_modules
    assert opened - keyed <= all_modules | {"btrc.symbols"}, sorted(opened - keyed - all_modules)
    assert opened & keyed >= {name for name in keyed if name.endswith(".btrc")}
