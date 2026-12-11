"""The suite's one cache of self-hosted compilers and the helper drivers built with them.

Every gate takes its self-hosted compiler from here: the `immutable_btrcc`
fixture, the helper drivers of `selfhost_driver`, and the Makefile's shard
and strict-C11 targets, which run ``python3 -m tests.harness.cache
ensure`` first (``make btrcc-test``) and hand the result to pytest through
``BTRC_TEST_BTRCC``. One build therefore serves `make test`, `make test-c11`
and every shard of a tree, instead of one in ``bin/`` for the shards and a
second under ``build/`` for the fixture.

The cache is content-addressed. A compiler lives at ``<root>/<fingerprint>/btrcc``,
a driver's C at ``<root>/drivers/<key>/driver.c`` and each build of that C at
``<root>/drivers/<key and flags>/driver``; an entry whose key does not
match the tree is never used, so the root can be shared between checkouts:
``BTRC_TEST_COMPILER_CACHE`` names it, and the default is this checkout's
``build/test-btrcc``. The fingerprint includes the C compiler's resolved path
and version, so a shared root never hands one toolchain's binary to another.

Of the standard library the compiler's key covers only what building the
compiler reads (`ReferenceCompilerInputs`): the modules its sources import,
their packages' manifests and native inputs, and which root module owns each
stdlib symbol. An edit to any other stdlib module leaves the compiler in
place. A driver may import any stdlib module, so its key keeps the whole
stdlib; the cached compiler rebuilds one in about a minute.

The compiler is built the way the bootstrap gate builds its first stage: the
reference compiler transpiles the entry point under `REFERENCE_COMPILER_FLAGS`
and the C is compiled as the product is. `test_bootstrap.py` therefore takes
its stage 1 from here instead of spending the same minutes again, and the
frozen-boundary check runs this binary where it used to build one of its own.

A helper driver is a btrc program that imports compiler modules. It is
transpiled by the cached self-hosted compiler, which takes a third to a half
of the reference compiler's time on the same source. `REFERENCE` builds one
through the reference compiler instead; `test_reference_built_drivers.py`
does that for a small sample and compares the pair on real input, so the
path that builds the compiler itself stays covered on other programs.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import inspect
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from tests.harness.toolchains import C_COMPILE_TIMEOUT, configured_c_compiler

REPO = Path(__file__).resolve().parents[2]
SELFHOST = "selfhost"
REFERENCE = "reference"
# The entry point the suite's compiler is generated from: the portable one, or Windows' host composition.
ENTRY = "src/compiler/btrc/cli/WindowsMain.btrc" if os.name == "nt" else "src/compiler/btrc/BtrccMain.btrc"
STDLIB = Path("src") / "stdlib"
# What a driver that must be warning-clean is compiled with, as the compiler itself is.
STRICT_DRIVER_FLAGS = ("-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2")
_HOST_ENV_KEYS = (
    "BTRC_NATIVE_TARGET",
    "BTRC_NATIVE_SYSROOT",
    "BTRC_NATIVE_PROVIDER_CC",
    "BTRC_NATIVE_PROVIDER_CXX",
    "PKG_CONFIG_PATH",
)
_INITIAL_HOST_ENV = {name: os.environ.get(name) for name in _HOST_ENV_KEYS}


@contextlib.contextmanager
def _host_native_env():
    saved = {name: os.environ.get(name) for name in _HOST_ENV_KEYS}
    for name, value in _INITIAL_HOST_ENV.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def reference_compiler_flags() -> tuple[str, ...]:
    """How the reference compiler is asked for the self-hosted compiler's C: by the cache and by the bootstrap."""

    from src.compiler.python.artifacts.archive import TargetCatalog

    return ("--strict-imports", "--target", TargetCatalog().host_target(), "--no-cache")


@contextlib.contextmanager
def exclusive(lock_path: Path, *, timeout: float | None = None, owner: str = ""):
    """Serialize shared resources across workers; bounded leases identify their holder."""

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":  # pragma: no cover - POSIX advisory locks only
        yield
        return
    import fcntl

    # Do not truncate before acquiring: waiting processes need the holder's
    # diagnostic record. The file stays in place; the kernel owns the lease.
    with lock_path.open("a+") as handle:
        if timeout is None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        handle.seek(0)
                        holder = handle.read().strip() or "not yet recorded"
                        raise TimeoutError(
                            f"Timed out after {timeout:g}s waiting for {lock_path}; last recorded holder: {holder}"
                        ) from None
                    time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        try:
            if owner:
                handle.seek(0)
                handle.truncate()
                json.dump({"pid": os.getpid(), "owner": owner}, handle)
                handle.flush()
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class ReferenceCompilerInputs:
    """What the reference compiler reads from this checkout's stdlib to build the self-hosted compiler.

    The answer is the reference compiler's own: its resolve stage walks the
    entry point's imports and packages exactly as a build does, and reports
    every source, manifest, lock and native input it settled on. Two things a
    build consults beyond those are added: every package manifest, because the
    package universe is assembled from all of them, and the owner of each
    stdlib symbol, which strict visibility checks against even for modules the
    program never imports. Nothing else of the stdlib can change the compiler.
    """

    MANIFESTS = ("btrc.toml", "btrc.lock")

    def __init__(self) -> None:
        self._resolved: tuple[tuple[Path, ...], tuple[tuple[str, tuple[str, ...]], ...]] | None = None

    def _resolve(self) -> tuple[tuple[Path, ...], tuple[tuple[str, tuple[str, ...]], ...]]:
        if self._resolved is None:
            from src.compiler.python import Compiler, CompilerOptions

            with _host_native_env():
                compiler = Compiler()
                stdlib = Path(os.path.realpath(compiler.stdlib_directory))
                if stdlib != (REPO / STDLIB).resolve():
                    raise ValueError(f"the reference compiler reads {stdlib}, not this checkout's stdlib")
                entry = REPO / ENTRY
                resolved = compiler.pipeline.resolve(
                    entry.read_text(encoding="utf-8"), str(entry), CompilerOptions(use_cache=False)
                )
            read = {
                *resolved.graph.source_paths(),
                *resolved.native_plan.input_paths(),
                *(path for path, _line in resolved.source_positions),
            }
            files = {Path(os.path.realpath(path)) for path in read if path}
            files.update(path.resolve() for name in self.MANIFESTS for path in stdlib.rglob(name))
            owners = compiler.pipeline.frontend.stdlib.symbol_files()
            self._resolved = (
                tuple(sorted(path for path in files if path.is_relative_to(stdlib) and path.is_file())),
                tuple(
                    (name, tuple(sorted(os.path.relpath(path, stdlib) for path in paths)))
                    for name, paths in sorted(owners.items())
                ),
            )
        return self._resolved

    def files(self) -> tuple[Path, ...]:
        """Every stdlib file whose bytes a build of the compiler depends on."""

        return self._resolve()[0]

    def symbol_owners(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Each stdlib symbol and the root modules that define it."""

        return self._resolve()[1]


class SelfhostCompilerCache:
    """Content-addressed self-hosted compilers and helper drivers for one tree and one C toolchain."""

    ROOT_VARIABLE = "BTRC_TEST_COMPILER_CACHE"
    # The checkout's pointer at the compiler `ensure` last resolved, for the Makefile to name.
    CURRENT = Path("build") / "btrcc-test"
    # Every input category the self-hosted compiler is generated from, the
    # stdlib apart: the fingerprint must cover exactly what can change btrcc.c,
    # or a cached compiler would silently answer for sources it was not built
    # from. BTRCC_INPUTS in the Makefile names the same categories with the
    # whole stdlib; here the stdlib is narrowed to what a build reads.
    INPUT_GLOBS = (
        ("src/compiler/python", "*.py"),
        ("src/compiler/btrc", "*.btrc"),
        ("src/language", "*.ebnf"),
        ("src/language", "*.asdl"),
        ("src/language", "*.toml"),
        ("src/runtime/core", "*.c"),
        ("src/runtime/core", "*.h"),
        ("src/runtime/core", "*.toml"),
        ("src/runtime/windows-win32", "*.c"),
        ("src/runtime/windows-win32", "*.h"),
        ("src/compiler/codegen", "*.py"),
    )
    # What a helper driver may read of the stdlib: any of it.
    STDLIB_GLOBS = ("*.btrc", "*.toml", "*.h")
    BUILD_TIMEOUT = 900

    def __init__(
        self,
        compiler: Sequence[str],
        *,
        repo: Path = REPO,
        root: Path | None = None,
        compiler_inputs: ReferenceCompilerInputs | None = None,
    ) -> None:
        if not compiler:
            raise ValueError("BTRC_CC must name a C compiler")
        if compiler_inputs is None and repo != REPO:
            raise ValueError("another checkout's compiler inputs must be named: the reference compiler reads its own")
        self.compiler = list(compiler)
        self.repo = repo
        self.root = root if root is not None else self.configured_root(repo)
        self.compiler_inputs = compiler_inputs if compiler_inputs is not None else ReferenceCompilerInputs()
        self._fingerprint: str | None = None
        self._stdlib_digest: bytes | None = None

    @classmethod
    def configured(cls) -> SelfhostCompilerCache:
        """The cache for this checkout and the C compiler the suite is configured with."""

        return cls(configured_c_compiler())

    @classmethod
    def configured_root(cls, repo: Path = REPO) -> Path:
        raw = os.environ.get(cls.ROOT_VARIABLE)
        if raw is None:
            return repo / "build" / "test-btrcc"
        if not raw.strip() or not Path(raw).is_absolute():
            raise ValueError(f"{cls.ROOT_VARIABLE} must be an absolute directory path")
        return Path(raw)

    def fingerprint(self) -> str:
        """Identify one self-host compiler by everything that can change it.

        The artifact is a pure function of the compiler sources, the stdlib
        they read, the shared specifications, the runtime C, the generators,
        the C toolchain that links it, and the recipe that drives them. Hashing
        all of them lets one build serve every worker, every gate and every
        later run, while a single edited byte in any of them produces a
        different key. The recipe is included because changing a build flag
        changes the artifact without touching any input file, and the
        toolchain's resolved path because two environments can report one
        version for compilers that link against different libraries.
        """

        if self._fingerprint is None:
            digest = hashlib.sha256()
            digest.update(b"btrcc-test-fixture-v3")
            digest.update(b"\0".join(flag.encode() for flag in reference_compiler_flags()))
            for relative, pattern in self.INPUT_GLOBS:
                for source in sorted((self.repo / relative).rglob(pattern)):
                    if "__pycache__" in source.parts:
                        continue
                    digest.update(str(source.relative_to(self.repo)).encode())
                    digest.update(source.read_bytes())
            stdlib = (self.repo / STDLIB).resolve()
            for source in self.compiler_inputs.files():
                digest.update(source.relative_to(stdlib).as_posix().encode())
                digest.update(source.read_bytes())
            digest.update(json.dumps(self.compiler_inputs.symbol_owners()).encode())
            digest.update(self._toolchain_identity())
            digest.update(inspect.getsource(SelfhostCompilerCache._build_compiler).encode())
            self._fingerprint = digest.hexdigest()[:32]
        return self._fingerprint

    def _toolchain_identity(self) -> bytes:
        executable = shutil.which(self.compiler[0])
        version = subprocess.run(
            [self.compiler[0], "--version"], capture_output=True, text=True, check=False, timeout=C_COMPILE_TIMEOUT
        )
        resolved = os.path.realpath(executable) if executable else ""
        host = f"{sys.platform} {platform.machine()}"
        return b"\0".join(
            [*(part.encode() for part in self.compiler), resolved.encode(), version.stdout.encode(), host.encode()]
        )

    def stdlib_digest(self) -> bytes:
        """The whole stdlib, for a driver's key: a driver may import what the compiler does not."""

        if self._stdlib_digest is None:
            digest = hashlib.sha256()
            stdlib = self.repo / STDLIB
            for source in sorted({path for pattern in self.STDLIB_GLOBS for path in stdlib.rglob(pattern)}):
                digest.update(source.relative_to(stdlib).as_posix().encode())
                digest.update(source.read_bytes())
            self._stdlib_digest = digest.digest()
        return self._stdlib_digest

    def compiler_binary(self) -> Path:
        """The tree's self-hosted compiler, built here at most once per fingerprint."""

        with _host_native_env():
            output = self.root / self.fingerprint()
            binary = output / "btrcc"
            with exclusive(output.parent / f"{output.name}.lock"):
                if not binary.is_file():
                    self._build_compiler(output, binary)
            return binary

    def _build_compiler(self, output: Path, binary: Path) -> None:
        """Transpile and link one self-host compiler, publishing it atomically."""

        output.mkdir(parents=True, exist_ok=True)
        generated = output / "btrcc.c"
        staged = output / "btrcc.partial"
        transpile = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                ENTRY,
                *reference_compiler_flags(),
                "-o",
                str(generated),
            ],
            cwd=self.repo,
            env=self._environment(output),
            capture_output=True,
            text=True,
            timeout=self.BUILD_TIMEOUT,
        )
        assert transpile.returncode == 0 and generated.is_file(), transpile.stderr
        # The compiler's own sources analyze clean, as its C builds with -Werror.
        assert "warning:" not in transpile.stderr, transpile.stderr
        runtime_objects, runtime_libs = self._compile_runtime_objects(generated, output, ("-O2",))
        build = subprocess.run(
            [
                *self.compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DBTRC_SINGLE_THREADED=1",
                "-DBTRC_BATCH_FAST_RUNTIME=1",
                "-O2",
                str(generated),
                *runtime_objects,
                "-o",
                str(staged),
                "-lm",
                "-lpthread",
                *runtime_libs,
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=self.BUILD_TIMEOUT,
        )
        assert build.returncode == 0 and staged.is_file(), build.stderr
        if os.name != "nt":
            generated.chmod(0o444)
            staged.chmod(0o555)
        # Publish only a complete binary: a crashed build must not leave a partial
        # artifact that the next worker trusts because the path exists.
        staged.replace(binary)

    def _environment(self, output: Path) -> dict[str, str]:
        """A build's environment: this tree's data root and a cache of its own."""

        return {**os.environ, "BTRC_HOME": str(self.repo / "src"), "BTRC_CACHE_DIR": str(output / "cache")}

    def driver(
        self,
        source: Path | str,
        *,
        compile_flags: Sequence[str] = (),
        frontend: str = SELFHOST,
        selfhost_compiler: Path | None = None,
    ) -> Path:
        """One helper driver per source, flags and frontend, built at most once per fingerprint.

        `selfhost_compiler` is the compiler a `SELFHOST` build transpiles
        with; it defaults to this cache's own, and a session that was handed
        one through ``BTRC_TEST_BTRCC`` passes that.

        A driver's C does not depend on the flags it is compiled with, so a
        source is transpiled once and each flag set only compiles that C: the
        transpile is minutes of work and the compile seconds.
        """

        if frontend not in (SELFHOST, REFERENCE):
            raise ValueError(f"unknown driver frontend: {frontend!r}")
        origin = Path(source).resolve()
        key = hashlib.sha256()
        key.update(b"driver-source")
        key.update(self.fingerprint().encode())
        key.update(self.stdlib_digest())
        key.update(frontend.encode())
        # A checkout's path is not part of a tracked driver's identity, so checkouts can share one root.
        key.update(
            (origin.relative_to(self.repo).as_posix() if origin.is_relative_to(self.repo) else str(origin)).encode()
        )
        key.update(origin.read_bytes())
        source_key = key.hexdigest()[:32]
        generated = self._published(
            source_key,
            "driver.c",
            lambda output, product: self._transpile_driver(origin, output, product, frontend, selfhost_compiler),
        )
        return self._compiled(source_key, generated, compile_flags)

    def compiler_variant(self, compile_flags: Sequence[str], *, selfhost_compiler: Path | None = None) -> Path:
        """The tree's compiler compiled again from its cached C, with `compile_flags` added.

        A test that needs the compiler with one preprocessor seam set (a
        ``-D``) gets it from a C compile instead of a second transpile of the
        whole compiler. `selfhost_compiler` is the session's compiler: when it
        is not this cache's own, whose C sits beside it, its entry point is
        transpiled with it as any driver is.
        """

        cached = self.root / self.fingerprint() / "btrcc"
        if selfhost_compiler is None:
            cached = self.compiler_binary()
        elif not cached.is_file() or selfhost_compiler.resolve() != cached.resolve():
            return self.driver(self.repo / ENTRY, compile_flags=compile_flags, selfhost_compiler=selfhost_compiler)
        generated = cached.with_name("btrcc.c")
        if not generated.is_file():
            return self.driver(self.repo / ENTRY, compile_flags=compile_flags, selfhost_compiler=cached)
        source_key = hashlib.sha256(b"compiler-source" + self.fingerprint().encode()).hexdigest()[:32]
        return self._compiled(source_key, generated, compile_flags)

    def _compiled(self, source_key: str, generated: Path, compile_flags: Sequence[str]) -> Path:
        """`generated` compiled with `compile_flags`, once per source key and flags."""

        key = hashlib.sha256()
        key.update(b"driver-binary")
        key.update(source_key.encode())
        key.update(b"\0".join(flag.encode() for flag in compile_flags))
        return self._published(
            key.hexdigest()[:32],
            "driver",
            lambda output, product: self._compile_driver(generated, output, product, compile_flags),
        )

    def _published(self, digest: str, name: str, build) -> Path:
        """``<root>/drivers/<digest>/<name>``, which `build(output, product)` makes when it is absent."""

        output = self.root / "drivers" / digest
        product = output / name
        # A build that failed in this run is reported to every worker that asks, not repeated by each:
        # the largest drivers are minutes of work. Another run tries again.
        failure = output / f"failure-{os.environ.get('PYTEST_XDIST_TESTRUNUID', os.getpid())}"
        with exclusive(output.parent / f"{digest}.lock"):
            if product.is_file():
                return product
            assert not failure.is_file(), failure.read_text()
            output.mkdir(parents=True, exist_ok=True)
            for stale in output.glob("failure-*"):
                stale.unlink()
            try:
                with _host_native_env():
                    build(output, product)
            except Exception as error:
                failure.write_text(f"{type(error).__name__}: {error}")
                raise
        return product

    def _transpile_driver(
        self,
        origin: Path,
        output: Path,
        generated: Path,
        frontend: str,
        selfhost_compiler: Path | None,
    ) -> None:
        """Transpile one driver, publishing its C atomically."""

        # The C is written under its final file name in a staging directory and
        # moved into place only whole: a transpile killed by its timeout must
        # not leave a partial C that the next worker trusts because it exists.
        staging = output / "staging"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        staged = staging / generated.name
        if frontend == SELFHOST:
            transpiler = [str(selfhost_compiler if selfhost_compiler is not None else self.compiler_binary())]
        else:
            transpiler = [sys.executable, "-m", "src.compiler.python.main"]
        transpile = subprocess.run(
            [*transpiler, str(origin), "--no-cache", "-o", str(staged)],
            cwd=self.repo,
            env=self._environment(output),
            capture_output=True,
            text=True,
            timeout=self.BUILD_TIMEOUT,
        )
        assert transpile.returncode == 0 and staged.is_file(), transpile.stderr
        staged.replace(generated)
        shutil.rmtree(staging, ignore_errors=True)

    def _compile_runtime_objects(
        self, generated: Path, output: Path, extra_flags: Sequence[str] = ()
    ) -> tuple[list[str], list[str]]:
        from src.runtime.link_plan.native_plan import RuntimeObjects

        rows = RuntimeObjects.selected([generated.read_text(encoding="utf-8", errors="replace")])
        if not rows:
            return [], []
        operating_system = "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux")
        objects: list[str] = []
        for idx, source in enumerate(RuntimeObjects.sources(rows)):
            obj = output / f"runtime_{idx}.o"
            compiled = subprocess.run(
                [
                    *self.compiler,
                    "-std=c11",
                    *extra_flags,
                    "-I",
                    str(RuntimeObjects.DIRECTORY),
                    "-I",
                    str(RuntimeObjects.WIN32_DIRECTORY),
                    "-c",
                    str(source),
                    "-o",
                    str(obj),
                ],
                cwd=self.repo,
                capture_output=True,
                text=True,
                timeout=self.BUILD_TIMEOUT,
            )
            assert compiled.returncode == 0 and obj.is_file(), compiled.stderr
            objects.append(str(obj))
        return objects, RuntimeObjects.library_flags(rows, operating_system)

    def _compile_driver(self, generated: Path, output: Path, binary: Path, compile_flags: Sequence[str]) -> None:
        """Compile and link one driver's C, publishing the binary atomically."""

        staged = output / f"{binary.name}.partial"
        runtime_objects, runtime_libs = self._compile_runtime_objects(generated, output)
        built = subprocess.run(
            [
                *self.compiler,
                "-std=c11",
                *compile_flags,
                str(generated),
                *runtime_objects,
                "-o",
                str(staged),
                "-lm",
                "-lpthread",
                *runtime_libs,
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=self.BUILD_TIMEOUT,
        )
        assert built.returncode == 0 and staged.is_file(), built.stderr
        # Publish only a complete binary, as the compiler cache does.
        staged.replace(binary)

    def ensure(self) -> Path:
        """Build or reuse the compiler and point the checkout's `CURRENT` link at it."""

        binary = self.compiler_binary()
        link = self.repo / self.CURRENT
        link.parent.mkdir(parents=True, exist_ok=True)
        target = binary.parent
        # A link inside the checkout stays valid where the checkout is mounted at another path.
        destination = os.path.relpath(target, link.parent) if target.is_relative_to(self.repo) else str(target)
        staged = link.with_name(f"{link.name}.{os.getpid()}")
        staged.unlink(missing_ok=True)
        staged.symlink_to(destination, target_is_directory=True)
        staged.replace(link)
        return link / binary.name


class CorpusCCache:
    """One directory of generated C, by frontend generation and program."""

    VARIABLE = "BTRC_TEST_CORPUS_C"
    # What either frontend may read while it transpiles a corpus program.
    SHARED_INPUTS = ("src/stdlib", "src/language", "src/runtime")
    CORPUS = "tests/corpus"
    REFERENCE_INPUTS = ("src/compiler/python",)

    def __init__(self, root: Path, *, repo: Path = REPO) -> None:
        self.root = root
        self.repo = repo
        self._generations: dict[tuple[str, str | None], str] = {}
        self._retired: set[str] = set()

    @classmethod
    def configured(cls) -> CorpusCCache | None:
        """The cache ``BTRC_TEST_CORPUS_C`` names, or None when the gate shares nothing."""

        raw = os.environ.get(cls.VARIABLE)
        if raw is None:
            return None
        if not raw.strip() or not Path(raw).is_absolute():
            raise ValueError(f"{cls.VARIABLE} must be an absolute directory path")
        return cls(Path(raw))

    def _update(self, digest, relative: str, *, sources_only: bool = False) -> None:
        for path in sorted((self.repo / relative).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            # The corpus tree also holds the Python suites and each program's goldens; a transpile reads neither.
            if sources_only and (path.suffix in {".py", ".pyc"} or path.parent.name == "expected"):
                continue
            digest.update(path.relative_to(self.repo).as_posix().encode())
            digest.update(path.read_bytes())

    def generation(self, frontend: str, selfhost_compiler: str | None = None) -> str:
        """The key of everything `frontend` can read; `selfhost_compiler` is the btrcc binary it runs."""

        identity = (frontend, selfhost_compiler)
        if identity not in self._generations:
            digest = hashlib.sha256()
            digest.update(f"corpus-c-v1\0{frontend}\0{self.repo}".encode())
            if selfhost_compiler is None:
                for relative in self.REFERENCE_INPUTS:
                    self._update(digest, relative)
            else:
                digest.update(Path(selfhost_compiler).read_bytes())
            for relative in self.SHARED_INPUTS:
                self._update(digest, relative)
            self._update(digest, self.CORPUS, sources_only=True)
            self._generations[identity] = f"{frontend}-{digest.hexdigest()[:32]}"
        return self._generations[identity]

    def _entry(self, frontend: str, program: str, selfhost_compiler: str | None) -> Path:
        name = hashlib.sha256(program.encode()).hexdigest()[:32]
        return self.root / self.generation(frontend, selfhost_compiler) / f"{name}.json"

    def load(self, frontend: str, program: str, selfhost_compiler: str | None = None) -> tuple[str, list[str]] | None:
        """The C and warning lines kept for `program`, or None when this generation has not transpiled it."""

        try:
            record = json.loads(self._entry(frontend, program, selfhost_compiler).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if record["program"] != program:
            return None
        return record["c"], list(record["warnings"])

    def store(
        self, frontend: str, program: str, c_source: str, warnings: list[str], selfhost_compiler: str | None = None
    ) -> None:
        entry = self._entry(frontend, program, selfhost_compiler)
        entry.parent.mkdir(parents=True, exist_ok=True)
        if frontend not in self._retired:
            # Generated C runs to megabytes a program: an edited tree's generation is of no further use.
            self._retired.add(frontend)
            for stale in self.root.glob(f"{frontend}-*"):
                if stale != entry.parent:
                    shutil.rmtree(stale, ignore_errors=True)
        staged = entry.with_name(f"{entry.name}.{os.getpid()}")
        staged.write_text(json.dumps({"program": program, "c": c_source, "warnings": warnings}), encoding="utf-8")
        # Published by rename: another worker reads a whole record or none.
        staged.replace(entry)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The suite's cache of self-hosted compilers.")
    parser.add_argument(
        "action",
        choices=("ensure", "fingerprint"),
        help="ensure: build or reuse this tree's compiler and print its path; fingerprint: print its cache key",
    )
    action = parser.parse_args(arguments).action
    cache = SelfhostCompilerCache.configured()
    print(cache.ensure() if action == "ensure" else cache.fingerprint())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
