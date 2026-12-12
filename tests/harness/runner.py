"""Unified host and cross-target corpus runner, parity survey, golden generator, and line coverage.

Build and run the shared language corpus for one compilation target (Stage 25, CL-P1-17).

For each corpus program (``corpus.language_test_files``) and frontend
(``reference``: the Python compiler's API; ``selfhost``: the ``btrcc`` named by
``--btrcc`` or ``BTRC_TEST_BTRCC``), the runner transpiles with ``--target
<label>``, compiles the C through ``src.runtime.link_plan.native_plan.TargetToolchain`` with
strict C11 flags (the Windows compatibility overlay on the gnu rows), and
writes the executable into a bundle. An executor then runs the bundle on the
target, serially, and each program's output is compared with its
``expected/<Stem>.stdout``, ``.stderr`` and ``.warnings`` goldens exactly as
``tests/harness/runner.py`` compares them. Like ``runner.py``, every compile is
uncached and uses no prebuilt stdlib archive, so each program's result
stands alone; since CL-P1-15 keys every cache by the row's label, a cached
mode would be sound.

    python -m tests.harness.runner --target macos-aarch64 --frontend both --executor local
    python -m tests.harness.runner --target windows-x86_64 --frontend both --compile-only --bundle out/x64
    python -m tests.harness.runner --execute-bundle out/x64 --executor windows-native

Applicability. A program a target cannot build or run is *restricted*
(deliberately excluded there) or *missing* (not yet implemented there), with
the reason and a citation, never silently dropped. The verdict comes from
``BTRC_TEST_REQUIRES`` directives and ``.github/ci/target-applicability.toml``.

Outputs, under ``build/target-runs/<label>/`` unless ``--output`` says otherwise:
``<frontend>/<program>.{stdout,stderr,json}`` per program, ``junit.xml``, and
``target-run.json`` (schema ``btrc.target-run/1``: per-frontend
passed/failed/restricted/missing counts and every program's result).

Executor protocol, version 1 (frozen 2026-10-17)
------------------------------------------------
The Windows (``CX-P1-07``), iOS (``CX-P1-08``) and Android (``CX-P1-09``) lanes
build against this contract; changing it needs their agreement.

An executor is a class with three methods. The runner calls them from one
thread, in the order prepare, run (once per program, serially), close:

``prepare(bundle_dir, label) -> None``
    Admit one bundle (``bundle.json``, below) for the ``targets.toml`` row
    ``label``. Refuse a bundle for another row, or for an architecture this
    executor would only emulate: emulation is not native evidence. Verify every
    artifact's SHA-256 against ``bundle.json``. Admission is atomic: it commits
    every program or raises and leaves the executor as it was -- never a
    partial set.
    *Digest to launch:* stage the admitted bytes where the target cannot replace
    them (a private copy, an installed package) and launch only those bytes,
    verifying the digest of the staged copy, not only of the bundle path.

``run(request: ExecutionRequest) -> ExecutionResult``
    Execute one admitted program once and return its outcome. An
    infrastructure failure -- a transport, launch, cleanup or protocol error --
    raises; it is never encoded as a program outcome.

``close() -> None``
    Release staged artifacts, guests and devices this executor acquired.
    Idempotent.

Optional members: ``granted_capabilities() -> frozenset[str]``, called after
``prepare``, names the ``BTRC_TEST_REQUIRES`` host facilities the prepared
target provides (``loopback-listener``); without it the applicability
manifest's ``[[capabilities]]`` grants for the executor's name apply.
``CWD_POLICIES`` and ``LAUNCH_MODES`` (frozensets; default ``{"isolated"}`` and
``{"process"}``) declare what ``run`` accepts; the runner never sends a policy
or mode an executor does not declare. A ``from_options(options)`` classmethod
receives the ``--executor-option NAME=VALUE`` pairs; without one the class is
constructed as ``Class(**options)``.

``ExecutionRequest`` (``program_id, argv, stdin, env, timeout_s, cwd_policy,
launch_mode, app_roots``):

- ``program_id`` keys ``bundle.json``'s ``programs`` (``[A-Za-z0-9][A-Za-z0-9_-]*``).
- ``argv`` is the arguments after ``argv[0]``; ``argv[0]`` is the executor's.
- ``stdin`` is bytes, delivered unmodified, then end of file.
- ``env`` holds overrides merged onto the target's ordinary process
  environment. Names match ``[A-Za-z_][A-Za-z0-9_]*``; values are NUL-free. An
  executor refuses names it reserves for itself.
- ``timeout_s`` (positive, finite) bounds the program's execution. Launch,
  installation and cleanup are bounded separately, never unbounded.
- ``cwd_policy``: ``isolated`` (a fresh, empty, writable directory used by this
  run alone and removed afterwards) or ``bundle`` (the staged artifact's
  directory).
- ``launch_mode``: ``process`` (an ordinary process, a simulator spawn, an adb
  shell) or ``app`` (the target's application model: an installed app on a
  fresh container).
- ``app_roots``: app mode only; names from ``{files, cache}``, no duplicates.
  The executor resolves each inside the launched app's own context, checks
  that it belongs to that app, and hands every root to the program as one
  structured value at the host entry, never through ambient environment; the
  host-side encoding is the mobile host owners' (CX-P2-41). The result's
  ``provenance["app_roots"]`` maps each requested name, and no other, to a
  distinct absolute path; the runner refuses a result that does not.

``ExecutionResult`` (``exit_status, signal, stdout, stderr, timed_out,
duration_s, provenance``). The runner accepts any object with these
attributes (the host spikes return their own dataclasses) and validates it:

- ``exit_status``: the exit code of a normal exit (0-255 on POSIX, the full
  unsigned 32-bit status on Windows), else ``None``.
- ``signal``: the terminating signal of an abnormal exit (Windows maps known
  crash NTSTATUS values to the POSIX number), else ``None``.
- ``timed_out``: only when the executor's deadline expired. Then
  ``exit_status`` is ``None``; ``signal`` may name how the executor stopped
  the program. An ordinary exit 124 or 137 is never a timeout. Otherwise
  exactly one of ``exit_status`` and ``signal`` is set.
- ``stdout``/``stderr``: the raw bytes, never decoded, newline-translated or
  truncated (an executor that bounds memory raises instead).
- ``duration_s``: wall time, finite and non-negative.
- ``provenance``: JSON-serializable, with at least ``executor``, ``device``,
  ``os_build`` and ``toolchain``. It names device classes or emulator serials,
  never host names, user names or hardware serial numbers.

The outcome comes from the operating system -- a wait status, a process or
Job Object exit code, a supervisor out of the program's reach -- never from a
file the program can write. Requests, staged stdin, ready/start handshakes and
status markers live outside the target's cwd; a marker the program could
write may corroborate the observed status, never decide it.

Registry. ``--executor`` takes ``local`` (`LocalExecutor`), a ``module:Class``
spec, or a ``TARGET_CAPABILITIES`` name (``windows-native``, ``ios-simulator``,
``android-emulator``, ...). A name is resolved by importing
``tests.targets.<platform>.executor``, where ``<platform>`` is the name's
first word: its ``TARGET_EXECUTORS`` mapping (name to ``Class`` or
``module:Class``) if it has one, else the one class named for the capability
(``windows-native`` -> ``WindowsNativeExecutor``, case-insensitively). Adding
an executor therefore needs no edit here, and the executor module imports
nothing from this one unless it wants to.

Bundle (``bundle.json``, schema ``btrc.target-bundle/1``): ``target`` (label,
triple, operating_system, architecture), ``source_revision``,
``source_dirty``, ``toolchain`` and ``compilers`` provenance, and
``programs``: program id to ``{source, frontend, status}`` -- ``built`` with
``artifact`` (a file name in the bundle directory: ``<program_id>``, plus
``.exe`` on Windows), ``sha256``, ``requires``, the pinned ``request``
(``argv``, ``stdin_base64``, ``env``, ``timeout_s``, ``cwd_policy``,
``launch_mode``, ``app_roots``) and ``expected`` outcome (exit status 0, the
golden files' SHA-256, ``PASS`` in stdout, universal-newline comparison); or
``failed``, ``restricted`` or ``missing`` with ``phase``, ``reason`` and
``cites``. ``--execute-bundle`` admits a bundle only when its revision is this
checkout's and every pin, recomputed from this checkout's goldens, is equal;
executors then receive only requests built from those pins. A Windows program
may also record `companion`, with exactly `artifact` and `sha256`; its file is
`<artifact>.btrc-supervisor.exe`. The Windows executor stages, verifies and holds
both images before accepting the program. Other targets reject this field.

"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import contextlib
import datetime
import fnmatch
import functools
import hashlib
import importlib
import io
import json
import math
import os
import platform
import re
import shlex
import shutil
import signal as process_signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import xml.etree.ElementTree as ElementTree
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, Protocol

try:
    import pytest
except ImportError:  # pragma: no cover - bare Python CLI runs without pytest
    pytest = None

from src.compiler.build import HostCCompiler
from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.abi.generated import TARGET_ROWS, GeneratedTargetRow
from src.compiler.python.abi.hosted import TargetRepository
from src.runtime.link_plan.native_plan import NativePlanError, RuntimeObjects, TargetToolchain
from tests.harness.cache import ENTRY, CorpusCCache
from tests.harness.native import NativeCorpusBuild
from tests.harness.skips import (
    HOST_CAPABILITIES,
    TARGET_CAPABILITIES,
    declared_capabilities,
    loopback_listener_error,
    program_skip_reason,
    target_capability_error,
)
from tests.harness.toolchains import (
    C_COMPILE_TIMEOUT,
    RUN_TIMEOUT,
    TOOL_TIMEOUT,
    TRANSPILE_TIMEOUT,
    HostProvenance,
    configured_c_compiler,
)
from tests.harness.toolchains import default_c_compiler as default_c_compiler  # re-exported for CI steps

REPO = Path(__file__).resolve().parents[2]
_REPO_ROOT = str(REPO)
CORPUS = REPO / "tests" / "corpus"
BTRC_TEST_DIR = str(CORPUS)
TEST_DIRECTORY = CORPUS

Lines = dict[int, int]
COVERAGE_SCHEMA = "btrc.line-coverage/1"
_COVERAGE_STDLIB = "src/stdlib"
_COVERAGE_PRIVATE = "private to its package"
_COVERAGE_SELFHOST = "src/compiler/btrc"
_COVERAGE_REFERENCE = "src/compiler/python"

# ---------------------------------------------------------------------------
# Shared corpus discovery, goldens, and warning diagnostics
# ---------------------------------------------------------------------------

PASS_MARKER = "PASS"

NON_CORPUS_DIRECTORIES = frozenset(
    {
        "python",
        "btrc",
        "native",
        "formatter",
        "__pycache__",
        "expected",
        # Benchmarks are programs, but tools/bench compiles, runs and times
        # them; the corpus runner would only duplicate that far more slowly.
        "benchmarks",
        # Relocated example and boundary fixtures live under fixtures/; they are
        # driven by dedicated unit/native tests, not the language corpus runner.
        "fixtures",
    }
)

# A corpus source that another corpus source textually includes
# (`#include "x.btrc"`, `#include <x.btrc>`) or imports by path
# (`import ./dir/X.btrc`, `import "dir/X.btrc"`, `import ./dir/*`,
# `import ./dir/**`) is a fixture, not a program. The set is derived from those
# references, so a runnable test named for a helper (GPU helper-function and
# Math helper coverage) stays runnable.
_INCLUDE_REFERENCE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^>"]+\.btrc)[>"]', re.M)
_IMPORT_REFERENCE = re.compile(r'^[ \t]*import[ \t]+"?((?:\.{1,2}/)?[^"\s;]+)"?[ \t]*;?[ \t]*$', re.M)


def include_fixtures(test_directory: str | Path) -> frozenset[str]:
    """Corpus-relative paths of the sources other corpus sources include or import by path."""
    root = Path(test_directory).resolve()
    fixtures: set[str] = set()
    for source in root.rglob("*.btrc"):
        if source.relative_to(root).parts[0] in NON_CORPUS_DIRECTORIES:
            continue
        text = source.read_text(encoding="utf-8")
        targets = [source.parent / name for name in _INCLUDE_REFERENCE.findall(text)]
        for name in _IMPORT_REFERENCE.findall(text):
            if "/" not in name and not name.endswith(".btrc"):
                continue  # a module import such as Library.Vector
            directory, _, leaf = name.rpartition("/")
            if leaf == "*":
                targets.extend((source.parent / directory).glob("*.btrc"))
            elif leaf == "**":
                targets.extend((source.parent / directory).rglob("*.btrc"))
            else:
                targets.append(source.parent / name)
        for target in targets:
            resolved = target.resolve()
            if resolved.suffix == ".btrc" and resolved.is_file() and resolved.is_relative_to(root):
                fixtures.add(resolved.relative_to(root).as_posix())
    return frozenset(fixtures)


def language_test_files(test_directory: str | Path) -> list[str]:
    """Return convention-named runnable paths relative to ``test_directory``.

    Corpus programs use PascalCase filenames matching their primary contract.
    Native programs have dedicated harnesses that provide their required ABI
    units.
    """
    root = Path(test_directory)
    fixtures = include_fixtures(root)
    # Package workspaces have their own manifest-driven build and archive tests.
    package_roots = {manifest.parent for manifest in root.rglob("btrc.toml")}
    tests = []
    for path in root.rglob("*.btrc"):
        relative = path.relative_to(root)
        relative_posix = relative.as_posix()
        if relative.parts[0] in NON_CORPUS_DIRECTORIES:
            continue
        if not path.name[0].isupper():
            continue
        if relative_posix in fixtures or any(parent in package_roots for parent in path.parents):
            continue
        tests.append(str(relative))
    return sorted(tests)


@dataclass(frozen=True)
class GoldenExpectation:
    """The byte expectations shared by native and cross-target corpus runs."""

    stdout: bytes
    stderr: bytes

    @classmethod
    def of(cls, program: CorpusProgram) -> GoldenExpectation:
        return cls.for_source(program.path)

    @staticmethod
    def path(source: str | Path, extension: str) -> Path:
        source = Path(source)
        return source.parent / "expected" / (source.stem + extension)

    @classmethod
    def for_source(cls, source: str | Path) -> GoldenExpectation:
        stdout = cls.path(source, ".stdout")
        stderr = cls.path(source, ".stderr")
        return cls(stdout.read_bytes(), stderr.read_bytes() if stderr.is_file() else b"")

    def pins(self) -> dict[str, Any]:
        return {
            "exit_status": 0,
            "signal": None,
            "timed_out": False,
            "stdout_sha256": hashlib.sha256(self.stdout).hexdigest(),
            "stderr_sha256": hashlib.sha256(self.stderr).hexdigest(),
            "stdout_contains": PASS_MARKER,
            "newlines": "universal",
        }

    @staticmethod
    def text(data: bytes) -> str:
        """Bytes as runner.py sees them: UTF-8 text with universal newlines."""

        return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline=None).read()

    @staticmethod
    def first_difference(expected: str, actual: str) -> str:
        expected_lines, actual_lines = expected.splitlines(), actual.splitlines()
        for number, (want, got) in enumerate(zip(expected_lines, actual_lines), start=1):
            if want != got:
                return f"line {number}: expected {want!r}, got {got!r}"
        number = min(len(expected_lines), len(actual_lines)) + 1
        return f"line {number}: expected {len(expected_lines)} lines, got {len(actual_lines)}"

    def mismatch(self, result: ExecutionResult) -> str | None:
        """Why `result` is not a pass, in runner.py's order, or None."""

        if result.timed_out:
            return f"timed out after {result.duration_s:.1f}s"
        if result.signal is not None:
            return f"terminated by signal {result.signal}"
        if result.exit_status != 0:
            return f"exited with status {result.exit_status}"
        try:
            stdout, stderr = self.text(result.stdout), self.text(result.stderr)
        except UnicodeDecodeError as error:
            return f"the program's output is not UTF-8: {error}"
        return self.output_mismatch(stdout, stderr)

    def output_mismatch(self, stdout: str, stderr: str) -> str | None:
        if PASS_MARKER not in stdout:
            return f"no {PASS_MARKER} in stdout"
        golden = self.text(self.stdout)
        if stdout != golden:
            return f"stdout differs from the golden at {self.first_difference(golden, stdout)}"
        golden = self.text(self.stderr)
        if stderr != golden:
            return f"stderr differs from the golden at {self.first_difference(golden, stderr)}"
        return None


# One rendered warning: the message, then the location line the reference
# CLI and btrcc both print.
_RENDERED_WARNING = re.compile(r"^warning: (.*)\n\s*--> (.*?):(\d+):(\d+)$", re.MULTILINE)


def _warning_line(path, line, col, message):
    """A warning as a golden line, `<repository-relative file>:<line>:<col>: <message>`."""
    relative = os.path.relpath(os.path.join(_REPO_ROOT, path), _REPO_ROOT).replace(os.sep, "/")
    return f"{relative}:{line}:{col}: {message}"


def python_warnings(result, btrc_path):
    """The reference compiler's warnings, located exactly as its CLI renders them."""
    lines = []
    for diagnostic in result.diagnostics:
        if diagnostic.severity != "warning":
            continue
        location = result.map_diagnostic(diagnostic)
        path, line = location if location is not None else (btrc_path, diagnostic.line)
        lines.append(_warning_line(path, line, diagnostic.col, diagnostic.message))
    return sorted(lines)


def selfhost_warnings(stderr):
    """btrcc's warnings, parsed from the rendering it shares with the reference CLI."""
    return sorted(
        _warning_line(match.group(2), int(match.group(3)), int(match.group(4)), match.group(1))
        for match in _RENDERED_WARNING.finditer(stderr)
    )


def expected_warnings(btrc_path):
    """The program's warning golden, or none when it has no `.warnings` file."""
    golden = GoldenExpectation.path(btrc_path, ".warnings")
    if not os.path.isfile(golden):
        return []
    with open(golden) as handle:
        return [line for line in handle.read().splitlines() if line]


# ---------------------------------------------------------------------------
# Line coverage of the standard library and both compilers
# ---------------------------------------------------------------------------


class LineCoverage:
    """Record, per corpus program, the BTRC lines gcov saw it execute."""

    VARIABLE = "BTRC_TEST_LINE_COVERAGE"
    # Unoptimised, so a statement stays on its line, and instrumented for gcov. A lambda's body is emitted
    # after the function it is written in, so its lines run backwards for GCC, which says so and carries on.
    FLAGS = ("-O0", "--coverage", "-Wno-error=coverage-invalid-line-number")
    # The BTRC trees a report covers.
    ROOTS = ("src/stdlib", "src/compiler/btrc")

    def __init__(self, directory: Path, *, repo: Path = REPO, gcov: str = "gcov") -> None:
        self.directory = directory
        self.repo = repo.resolve()
        self.gcov = gcov

    @classmethod
    def configured(cls) -> LineCoverage | None:
        raw = os.environ.get(cls.VARIABLE)
        if raw is None:
            return None
        if not raw.strip() or not Path(raw).is_absolute():
            raise ValueError(f"{cls.VARIABLE} must be an absolute directory path")
        return cls(Path(raw))

    def record(self, binary: Path, *directories: Path) -> bool:
        """Add up what the program at `binary` executed; False when it left no data.

        gcov's data lies beside the binary, named after it, and under each of
        `directories` (the objects of a program built from a native plan). The
        data and its notes are removed: the record is what is kept.
        """

        data = sorted(
            {
                *binary.parent.glob(f"{binary.name}*.gcda"),
                *(path for root in directories for path in root.rglob("*.gcda")),
            }
        )
        lines: dict[str, Lines] = {}
        for path in data:
            self.add(lines, self.lines_of(self.read(path)))
        for path in data:
            path.unlink(missing_ok=True)
            path.with_suffix(".gcno").unlink(missing_ok=True)
        if lines:
            self.directory.mkdir(parents=True, exist_ok=True)
            with (self.directory / f"{os.getpid()}.jsonl").open("a", encoding="utf-8") as records:
                records.write(json.dumps(lines, sort_keys=True) + "\n")
        return bool(data)

    @staticmethod
    def keeping_notes(directory: Path, run):
        """A tool runner that keeps gcov's notes of every object it compiles.

        A native plan's objects are built in a directory that is removed once
        the program is linked, and the notes beside them with it. Each is
        copied under `directory` at its own absolute path, which is where a
        program run with ``GCOV_PREFIX=directory`` then writes its data.
        """

        def watched(command, **options):
            result = run(command, **options)
            command = [str(argument) for argument in command]
            if result.returncode == 0 and "-c" in command and "-o" in command:
                produced = Path(options.get("cwd") or ".", command[command.index("-o") + 1]).resolve()
                notes = produced.with_suffix(".gcno")
                if notes.is_file():
                    kept = directory / notes.relative_to(notes.anchor)
                    kept.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(notes, kept)
            return result

        return watched

    def unrecorded(self, program: str) -> None:
        """Name a program that ran and left no data, so the report can say what it does not count."""

        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / f"{os.getpid()}.unrecorded").open("a", encoding="utf-8") as names:
            names.write(program + "\n")

    @classmethod
    def unrecorded_programs(cls, directory: Path) -> list[str]:
        return sorted(
            {name for names in directory.glob("*.unrecorded") for name in names.read_text().split("\n") if name}
        )

    def read(self, data: Path) -> Mapping:
        """gcov's JSON for one data or notes file; a notes file alone lists every line as not executed."""

        result = subprocess.run(
            [self.gcov, "--json-format", "--stdout", data.name],
            cwd=data.parent,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise RuntimeError(f"gcov could not read {data}: {result.stderr.strip()}")
        return json.loads(result.stdout)

    def lines_of(self, document: Mapping) -> dict[str, Lines]:
        """The lines of tracked BTRC files in one gcov document, by path relative to the repository."""

        base = Path(document.get("current_working_directory") or ".")
        found: dict[str, Lines] = {}
        for entry in document.get("files", []):
            path = Path(os.path.realpath(base / entry["file"]))
            if path.suffix != ".btrc" or not path.is_relative_to(self.repo):
                continue
            relative = path.relative_to(self.repo).as_posix()
            if not relative.startswith(tuple(f"{root}/" for root in self.ROOTS)):
                continue
            counts = found.setdefault(relative, {})
            # A line shared by several functions (a generic's instances) is listed once for each.
            for line in entry.get("lines", []):
                number = int(line["line_number"])
                counts[number] = counts.get(number, 0) + int(line["count"])
        return found

    @staticmethod
    def add(total: dict[str, Lines], more: Mapping[str, Mapping[int, int]]) -> None:
        for file, lines in more.items():
            counts = total.setdefault(file, {})
            for number, count in lines.items():
                counts[int(number)] = counts.get(int(number), 0) + int(count)

    @classmethod
    def total(cls, directory: Path) -> dict[str, Lines]:
        """Every record under `directory`, added up."""

        total: dict[str, Lines] = {}
        for records in sorted(directory.glob("*.jsonl")):
            with records.open(encoding="utf-8") as lines:
                for line in lines:
                    if line.strip():
                        cls.add(total, json.loads(line))
        return total


class StdlibCensus:
    """Every line of the standard library that carries code, whether or not a test reaches it."""

    def __init__(self, repo: Path, directory: Path) -> None:
        self.repo = repo
        self.directory = directory

    def modules(self) -> list[str]:
        """Each module by the name a program imports it with; a package's facade goes by the package's name."""

        root = self.repo / _COVERAGE_STDLIB
        names = set()
        for source in root.rglob("*.btrc"):
            parts = source.relative_to(root).with_suffix("").parts
            if len(parts) > 1 and parts[-1] == parts[-2]:
                parts = parts[:-1]
            names.add(".".join(parts))
        return sorted(names)

    def take(self, workers: int) -> dict[str, object]:
        """Compile every module alone, side by side; modules that cannot be are named with the reason."""

        work = self.directory / "census"
        work.mkdir(parents=True, exist_ok=True)
        lines: dict[str, Lines] = {}
        failed: dict[str, str] = {}
        private = 0
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            for module, found, reason in pool.map(
                _census_module, [(module, str(self.repo), str(work)) for module in self.modules()]
            ):
                if found is None and reason == _COVERAGE_PRIVATE:
                    private += 1  # an implementation behind a facade: its lines are taken with the facade's
                elif found is None:
                    failed[module] = reason
                else:
                    LineCoverage.add(lines, found)
        shutil.rmtree(work)
        return {
            "lines": {file: sorted(counts) for file, counts in sorted(lines.items())},
            "failed": failed,
            "private": private,
        }


def _census_module(arguments: tuple[str, str, str]) -> tuple[str, dict[str, Lines] | None, str]:
    """One module's executable lines: compiled alone with nothing removed, never run."""

    module, repo, work = arguments
    from src.compiler.python import Compiler, CompilerOptions

    stem = module.replace(".", "-")
    entry = Path(work) / f"{stem}.btrc"
    source = f"import Library.{module};\n\nint main() {{\n\treturn 0;\n}}\n"
    entry.write_text(source, encoding="utf-8")
    try:
        result = Compiler().compile(
            source,
            str(entry),
            CompilerOptions(debug=True, dce=False, map_stdlib_positions=True, use_cache=False),
        )
    except Exception as error:  # a module that cannot be compiled alone is reported, not fatal
        return module, None, f"{type(error).__name__}: {error}".splitlines()[0]
    if result.failure is not None:
        message = str(getattr(result.failure, "message", result.failure))
        return module, None, _COVERAGE_PRIVATE if "is private to package" in message else message.splitlines()[0]
    if result.c_source is None:
        return module, None, "no C for this host"
    generated = entry.with_suffix(".c")
    generated.write_text(result.c_source, encoding="utf-8")
    # The headers of what the module binds, where the host's pkg-config knows them.
    libraries = sorted({entry["name"] for entry in result.native_plan.as_dict().get("pkg-config", [])})
    headers = subprocess.run(
        ["pkg-config", "--cflags", *libraries], capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT, check=False
    )
    include = headers.stdout.split() if libraries and headers.returncode == 0 else []
    built = subprocess.run(
        [*configured_c_compiler(), "-std=c11", "-w", *LineCoverage.FLAGS, *include]
        + ["-c", generated.name, "-o", f"{stem}.o"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    if built.returncode != 0:
        errors = [line for line in built.stderr.splitlines() if "error" in line]
        return module, None, (errors or ["the C does not compile alone"])[0].strip()
    coverage = LineCoverage(Path(work), repo=Path(repo))
    return module, coverage.lines_of(coverage.read(entry.with_suffix(".gcno"))), ""


class InstrumentedCompiler:
    """The self-hosted compiler built so that gcov sees which of its BTRC lines run."""

    def __init__(self, repo: Path, directory: Path) -> None:
        self.repo = repo
        self.directory = directory / "btrcc"
        self.binary = self.directory / "btrcc"

    def build(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        generated = self.directory / "btrcc.c"
        environment = {
            **os.environ,
            "BTRC_HOME": str(self.repo / "src"),
            "BTRC_CACHE_DIR": str(self.directory / "cache"),
        }
        transpiled = subprocess.run(
            [sys.executable, "-m", "src.compiler.python.main", ENTRY, "--debug", "--no-cache", "-o", str(generated)],
            cwd=self.repo,
            env=environment,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if transpiled.returncode != 0 or not generated.is_file():
            raise RuntimeError(f"the reference compiler could not transpile {ENTRY}:\n{transpiled.stderr[-4000:]}")
        built = subprocess.run(
            [*configured_c_compiler(), "-std=c11", "-w", *LineCoverage.FLAGS, generated.name, "-o", self.binary.name]
            + ["-lm", "-lpthread"],
            cwd=self.directory,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if built.returncode != 0 or not self.binary.is_file():
            raise RuntimeError(f"the instrumented compiler does not build:\n{built.stderr[-4000:]}")
        return self.binary

    def lines(self) -> dict[str, Lines]:
        """What the compiler executed so far; empty when it never ran."""

        coverage = LineCoverage(self.directory, repo=self.repo)
        found: dict[str, Lines] = {}
        for data in sorted(self.directory.glob("*.gcda")):
            LineCoverage.add(found, coverage.lines_of(coverage.read(data)))
        return found


class CoverageReport:
    """One report from the census, the corpus records, the instrumented compiler and coverage.py."""

    def __init__(self, repo: Path, directory: Path) -> None:
        self.repo = repo
        self.directory = directory

    @staticmethod
    def group(path: str, root: str) -> str:
        """The package a file belongs to: its first directory under `root`, or its own name at the top."""

        parts = Path(path).relative_to(root).parts
        return parts[0] if len(parts) > 1 else Path(parts[0]).stem

    @staticmethod
    def summary(lines: int, executed: int) -> dict[str, object]:
        return {"lines": lines, "executed": executed, "percent": round(100.0 * executed / lines, 1) if lines else None}

    def btrc_section(
        self, root: str, executable: Mapping[str, set[int]], executed: Mapping[str, set[int]], tracked: list[str]
    ) -> dict[str, object]:
        """Totals, packages and files of one BTRC tree; a tracked file with no executable line seen is listed too."""

        files: dict[str, dict[str, object]] = {}
        for path in sorted({*tracked, *executable}):
            if not path.startswith(f"{root}/"):
                continue
            lines = executable.get(path, set())
            ran = executed.get(path, set()) & lines
            files[path] = {**self.summary(len(lines), len(ran)), "missed": sorted(lines - ran)}
        groups: dict[str, list[int]] = {}
        for path, entry in files.items():
            totals = groups.setdefault(self.group(path, root), [0, 0])
            totals[0] += int(entry["lines"])
            totals[1] += int(entry["executed"])
        return {
            **self.summary(sum(lines for lines, _ in groups.values()), sum(ran for _, ran in groups.values())),
            "packages": {name: self.summary(*totals) for name, totals in sorted(groups.items())},
            "files": files,
        }

    def reference_section(self, document: Mapping) -> dict[str, object]:
        groups: dict[str, list[int]] = {}
        files: dict[str, dict[str, object]] = {}
        for path, entry in sorted(document.get("files", {}).items()):
            relative = Path(path).as_posix()
            if not relative.startswith(f"{_COVERAGE_REFERENCE}/"):
                continue
            statements, covered = int(entry["summary"]["num_statements"]), int(entry["summary"]["covered_lines"])
            files[relative] = {**self.summary(statements, covered), "missed": entry.get("missing_lines", [])}
            totals = groups.setdefault(self.group(relative, _COVERAGE_REFERENCE), [0, 0])
            totals[0] += statements
            totals[1] += covered
        return {
            **self.summary(sum(lines for lines, _ in groups.values()), sum(ran for _, ran in groups.values())),
            "packages": {name: self.summary(*totals) for name, totals in sorted(groups.items())},
            "files": files,
        }

    def build(self) -> dict[str, object]:
        census = json.loads((self.directory / "census.json").read_text(encoding="utf-8"))
        programs = LineCoverage.total(self.directory / "lines")
        compiler = InstrumentedCompiler(self.repo, self.directory).lines()
        executable: dict[str, set[int]] = {file: set(lines) for file, lines in census["lines"].items()}
        executed: dict[str, set[int]] = {}
        for source in (programs, compiler):
            for file, lines in source.items():
                executable.setdefault(file, set()).update(lines)
                executed.setdefault(file, set()).update(number for number, count in lines.items() if count > 0)
        tracked = [path.relative_to(self.repo).as_posix() for path in sorted(self.repo.glob("src/**/*.btrc"))]
        reference = self.directory / "reference.json"
        return {
            "schema": COVERAGE_SCHEMA,
            "stdlib": self.btrc_section(_COVERAGE_STDLIB, executable, executed, tracked),
            "selfhost_compiler": self.btrc_section(_COVERAGE_SELFHOST, executable, executed, tracked),
            "reference_compiler": self.reference_section(
                json.loads(reference.read_text(encoding="utf-8")) if reference.is_file() else {}
            ),
            "census_failed": census["failed"],
            "unrecorded_programs": LineCoverage.unrecorded_programs(self.directory / "lines"),
            "corpus_programs": sum(
                1 for records in (self.directory / "lines").glob("*.jsonl") for line in records.open() if line.strip()
            ),
        }

    @staticmethod
    def markdown(report: Mapping) -> str:
        def row(name: str, entry: Mapping) -> str:
            percent = "n/a" if entry["percent"] is None else f"{entry['percent']:.1f}%"
            return f"| {name} | {entry['lines']} | {entry['executed']} | {percent} |"

        sections = (
            ("Standard library (`src/stdlib`)", "stdlib"),
            ("Self-hosted compiler (`src/compiler/btrc`)", "selfhost_compiler"),
            ("Reference compiler (`src/compiler/python`)", "reference_compiler"),
        )
        text = ["# Line coverage", "", "| Tree | Lines | Executed | Covered |", "|---|---:|---:|---:|"]
        text += [row(title, report[key]) for title, key in sections]
        text += ["", f"Corpus programs recorded: {report['corpus_programs']}."]
        if report["census_failed"]:
            text += [
                "",
                f"{len(report['census_failed'])} stdlib modules could not be compiled alone for the census, so only "
                "the lines a test program reaches count for them: " + ", ".join(sorted(report["census_failed"])) + ".",
            ]
        if report["unrecorded_programs"]:
            text += [
                "",
                f"{len(report['unrecorded_programs'])} corpus programs ran and left no gcov data, so what they "
                "execute is not counted (gcov writes at exit, and these end another way): "
                + ", ".join(report["unrecorded_programs"])
                + ".",
            ]
        for title, key in sections:
            text += ["", f"## {title}", "", "| Package | Lines | Executed | Covered |", "|---|---:|---:|---:|"]
            text += [row(name, entry) for name, entry in report[key]["packages"].items()]
            unreached = [
                path for path, entry in report[key]["files"].items() if entry["lines"] and not entry["executed"]
            ]
            if unreached:
                text += ["", f"Files with code that no test executes ({len(unreached)}): " + ", ".join(unreached) + "."]
        return "\n".join(text) + "\n"

    def write(self) -> dict[str, object]:
        report = self.build()
        (self.directory / "report.json").write_text(
            json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )
        (self.directory / "report.md").write_text(self.markdown(report), encoding="utf-8")
        return report


def _coverage_main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tests.harness.runner coverage",
        description="Line coverage of the standard library and both compilers.",
    )
    parser.add_argument("action", choices=("census", "selfhost-build", "report"))
    parser.add_argument("--output", type=Path, default=Path("build/coverage"))
    parser.add_argument("--workers", default="8")
    options = parser.parse_args(arguments)
    directory = (REPO / options.output).resolve()
    if not directory.is_relative_to(REPO / "build"):
        parser.error("the coverage directory stays beneath build/")
    if options.action == "census":
        # A census starts a run: nothing of an earlier one may be counted again.
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)
        workers = os.cpu_count() or 1 if options.workers == "auto" else int(options.workers)
        census = StdlibCensus(REPO, directory).take(workers)
        (directory / "census.json").write_text(json.dumps(census, sort_keys=True) + "\n", encoding="utf-8")
        print(
            f"census: {len(census['lines'])} stdlib files carry code; {census['private']} modules are private to "
            f"their package; {len(census['failed'])} could not be compiled alone"
        )
    elif options.action == "selfhost-build":
        print(InstrumentedCompiler(REPO, directory).build())
    else:
        report = CoverageReport(REPO, directory).write()
        for name in ("stdlib", "selfhost_compiler", "reference_compiler"):
            entry = report[name]
            print(f"{name}: {entry['executed']} of {entry['lines']} lines ({entry['percent']}%)")
        print(directory / "report.md")
    return 0


# ---------------------------------------------------------------------------
# Cross-target corpus runner, bundles, and executor protocol v1
# ---------------------------------------------------------------------------

APPLICABILITY = REPO / ".github" / "ci" / "target-applicability.toml"
OUTPUT_ROOT = REPO / "build" / "target-runs"

PROTOCOL_VERSION = 1
BUNDLE_SCHEMA = "btrc.target-bundle/1"
REPORT_SCHEMA = "btrc.target-run/1"
APPLICABILITY_SCHEMA = "btrc.target-applicability/1"
FRONTENDS = ("reference", "selfhost")
STATUSES = ("passed", "failed", "restricted", "missing")
# The flags the strict-C11 matrix and the Windows lane hold every generated unit to.
# zig cc treats -O2 as a release mode and defines NDEBUG, which compiles out every
# assert a corpus program checks with; -UNDEBUG keeps them live on every toolchain.
STRICT_CFLAGS = ("-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2", "-UNDEBUG")
# Retained per stream by the local executor; more is an infrastructure error.
OUTPUT_LIMIT_BYTES = 16 * 1024 * 1024
PROGRAM_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
ENVIRONMENT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
CWD_POLICIES = frozenset({"isolated", "bundle"})
LAUNCH_MODES = frozenset({"process", "app"})
APP_ROOTS = frozenset({"files", "cache"})


class ExecutorProtocolError(RuntimeError):
    """An executor broke the frozen protocol, or a bundle failed admission."""


@dataclass(frozen=True)
class ExecutionRequest:
    """One execution of one admitted program (protocol version 1)."""

    program_id: str
    argv: tuple[str, ...] = ()
    stdin: bytes = b""
    env: dict[str, str] = field(default_factory=dict)
    timeout_s: float = RUN_TIMEOUT
    cwd_policy: str = "isolated"
    launch_mode: str = "process"
    app_roots: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.program_id, str) or not PROGRAM_ID.fullmatch(self.program_id):
            raise ValueError(f"program_id must match {PROGRAM_ID.pattern}: {self.program_id!r}")
        if not isinstance(self.argv, tuple) or not all(
            isinstance(value, str) and "\0" not in value for value in self.argv
        ):
            raise ValueError("argv must be a tuple of NUL-free strings")
        if not isinstance(self.stdin, bytes):
            raise ValueError("stdin must be bytes")
        if not isinstance(self.env, Mapping) or not all(
            isinstance(name, str) and ENVIRONMENT_NAME.fullmatch(name) and isinstance(value, str) and "\0" not in value
            for name, value in self.env.items()
        ):
            raise ValueError("env must map names matching [A-Za-z_][A-Za-z0-9_]* to NUL-free strings")
        # A plain dict: executors serialize it (the Windows gate writes it as JSON).
        object.__setattr__(self, "env", dict(self.env))
        timeout = self.timeout_s
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, int | float)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("timeout_s must be a positive finite number of seconds")
        if self.cwd_policy not in CWD_POLICIES:
            raise ValueError(f"cwd_policy must be one of {sorted(CWD_POLICIES)}: {self.cwd_policy!r}")
        if self.launch_mode not in LAUNCH_MODES:
            raise ValueError(f"launch_mode must be one of {sorted(LAUNCH_MODES)}: {self.launch_mode!r}")
        if not isinstance(self.app_roots, tuple) or not set(self.app_roots) <= APP_ROOTS:
            raise ValueError(f"app_roots must be a tuple of names from {sorted(APP_ROOTS)}")
        if len(set(self.app_roots)) != len(self.app_roots):
            raise ValueError(f"app_roots names a root twice: {self.app_roots}")
        if self.app_roots and self.launch_mode != "app":
            raise ValueError("app_roots exist only in the app launch mode")

    def pins(self) -> dict[str, Any]:
        """The request as a bundle pins it."""

        return {
            "argv": list(self.argv),
            "stdin_base64": base64.b64encode(self.stdin).decode("ascii"),
            "env": dict(sorted(self.env.items())),
            "timeout_s": self.timeout_s,
            "cwd_policy": self.cwd_policy,
            "launch_mode": self.launch_mode,
            "app_roots": list(self.app_roots),
        }

    @classmethod
    def from_pins(cls, program_id: str, pins: Mapping[str, Any]) -> ExecutionRequest:
        return cls(
            program_id=program_id,
            argv=tuple(pins["argv"]),
            stdin=base64.b64decode(pins["stdin_base64"], validate=True),
            env=dict(pins["env"]),
            timeout_s=pins["timeout_s"],
            cwd_policy=pins["cwd_policy"],
            launch_mode=pins["launch_mode"],
            app_roots=tuple(pins["app_roots"]),
        )


@dataclass(frozen=True)
class ExecutionResult:
    """What one execution observed (protocol version 1)."""

    exit_status: int | None
    signal: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool
    duration_s: float
    provenance: dict[str, Any]

    FIELDS: ClassVar[tuple[str, ...]] = (
        "exit_status",
        "signal",
        "stdout",
        "stderr",
        "timed_out",
        "duration_s",
        "provenance",
    )
    PROVENANCE: ClassVar[tuple[str, ...]] = ("executor", "device", "os_build", "toolchain")

    @classmethod
    def adopt(cls, value: object, request: ExecutionRequest) -> ExecutionResult:
        """Validate any executor's result object and return it as this type."""

        missing = [name for name in cls.FIELDS if not hasattr(value, name)]
        if missing:
            raise ExecutorProtocolError(f"the executor's result lacks {', '.join(missing)}")
        fields = {name: getattr(value, name) for name in cls.FIELDS}
        for name in ("exit_status", "signal"):
            number = fields[name]
            if number is not None and (isinstance(number, bool) or not isinstance(number, int) or number < 0):
                raise ExecutorProtocolError(f"{name} must be a non-negative integer or None, not {number!r}")
        if fields["signal"] == 0:
            raise ExecutorProtocolError("signal 0 is not a terminating signal")
        for name in ("stdout", "stderr"):
            if not isinstance(fields[name], bytes):
                raise ExecutorProtocolError(f"{name} must be the raw bytes, not {type(fields[name]).__name__}")
        if not isinstance(fields["timed_out"], bool):
            raise ExecutorProtocolError("timed_out must be a bool")
        duration = fields["duration_s"]
        if isinstance(duration, bool) or not isinstance(duration, int | float) or not math.isfinite(duration):
            raise ExecutorProtocolError("duration_s must be a finite number")
        if duration < 0:
            raise ExecutorProtocolError("duration_s must not be negative")
        if fields["timed_out"]:
            if fields["exit_status"] is not None:
                raise ExecutorProtocolError("a timed-out execution has no exit status")
        elif (fields["exit_status"] is None) == (fields["signal"] is None):
            raise ExecutorProtocolError("an execution that did not time out has exactly one of exit_status and signal")
        provenance = fields["provenance"]
        if not isinstance(provenance, Mapping):
            raise ExecutorProtocolError("provenance must be a mapping")
        lacking = [name for name in cls.PROVENANCE if name not in provenance]
        if lacking:
            raise ExecutorProtocolError(f"provenance lacks {', '.join(lacking)}")
        try:
            provenance = json.loads(json.dumps(dict(provenance)))
        except (TypeError, ValueError) as error:
            raise ExecutorProtocolError(f"provenance is not JSON-serializable: {error}") from None
        cls.check_app_roots(provenance, request)
        fields["provenance"] = provenance
        return cls(**fields)

    @staticmethod
    def check_app_roots(provenance: Mapping[str, Any], request: ExecutionRequest) -> None:
        roots = provenance.get("app_roots")
        if not request.app_roots:
            if roots:
                raise ExecutorProtocolError("the executor reported app roots the request did not ask for")
            return
        if not isinstance(roots, Mapping) or set(roots) != set(request.app_roots):
            raise ExecutorProtocolError(f"provenance.app_roots must name exactly {sorted(request.app_roots)}")
        paths = list(roots.values())
        if not all(isinstance(path, str) and os.path.isabs(path) for path in paths):
            raise ExecutorProtocolError("every app root must be an absolute path")
        if len(set(paths)) != len(paths):
            raise ExecutorProtocolError("two app roots name the same path")

    def summary(self) -> dict[str, Any]:
        """The result without its streams, for a program's JSON log."""

        return {
            "exit_status": self.exit_status,
            "signal": self.signal,
            "timed_out": self.timed_out,
            "duration_s": round(self.duration_s, 6),
            "stdout_bytes": len(self.stdout),
            "stderr_bytes": len(self.stderr),
            "stdout_sha256": hashlib.sha256(self.stdout).hexdigest(),
            "stderr_sha256": hashlib.sha256(self.stderr).hexdigest(),
            "provenance": self.provenance,
        }


class TargetExecutor(Protocol):
    """The executor shape the module docstring freezes."""

    def prepare(self, bundle_dir: Path, label: str) -> None: ...

    def run(self, request: ExecutionRequest) -> ExecutionResult: ...

    def close(self) -> None: ...


class ExecutorRegistry:
    """Executor names to ``module:Class`` specs, discovered by importing the host packages."""

    BUILTIN: ClassVar[Mapping[str, str]] = MappingProxyType({"local": "tests.harness.runner:LocalExecutor"})
    PACKAGE = "tests.targets"
    ROOT = REPO / "tests" / "targets"
    METHODS = ("prepare", "run", "close")

    def __init__(self, root: Path = ROOT, package: str = PACKAGE) -> None:
        self.root = root
        self.package = package

    @staticmethod
    def platform_of(name: str) -> str:
        return name.split("-", 1)[0]

    def names(self) -> tuple[str, ...]:
        """``local`` and every capability name whose host package has an executor module."""

        discovered = sorted(
            name for name in TARGET_CAPABILITIES if (self.root / self.platform_of(name) / "executor.py").is_file()
        )
        return (*self.BUILTIN, *discovered)

    def spec(self, name: str) -> str:
        """The ``module:Class`` an executor name resolves to."""

        if ":" in name:
            return name
        if name in self.BUILTIN:
            return self.BUILTIN[name]
        if name not in TARGET_CAPABILITIES:
            known = ", ".join(sorted({*self.BUILTIN, *TARGET_CAPABILITIES}))
            raise LookupError(f"unknown executor {name!r}: expected a module:Class spec or one of {known}")
        module_name = f"{self.package}.{self.platform_of(name)}.executor"
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as error:
            raise LookupError(f"no executor module for {name!r}: {module_name} ({error})") from error
        declared = getattr(module, "TARGET_EXECUTORS", None)
        if declared is not None:
            if not isinstance(declared, Mapping) or name not in declared:
                raise LookupError(f"{module_name}.TARGET_EXECUTORS does not register {name!r}")
            target = declared[name]
            return target if ":" in target else f"{module_name}:{target}"
        wanted = name.replace("-", "") + "executor"
        matches = sorted(
            attribute
            for attribute, value in vars(module).items()
            if isinstance(value, type) and value.__module__ == module.__name__ and attribute.lower() == wanted
        )
        if len(matches) != 1:
            raise LookupError(f"{module_name} defines no single executor class for {name!r} (looked for {wanted})")
        return f"{module_name}:{matches[0]}"

    def load(self, name: str) -> type:
        spec = self.spec(name)
        module_name, _, class_name = spec.partition(":")
        try:
            value = getattr(importlib.import_module(module_name), class_name, None)
        except ModuleNotFoundError as error:
            raise LookupError(f"executor {spec} cannot be imported: {error}") from error
        if not isinstance(value, type) or not all(callable(getattr(value, method, None)) for method in self.METHODS):
            raise LookupError(f"executor {spec} is not a class with prepare, run and close")
        return value

    def create(self, name: str, options: Mapping[str, str] | None = None) -> TargetExecutor:
        executor_class = self.load(name)
        factory = getattr(executor_class, "from_options", None)
        if callable(factory):
            return factory(dict(options or {}))
        return executor_class(**dict(options or {}))


class BoundedCapture:
    """Drain a child's stdout and stderr concurrently, retaining at most a fixed number of bytes each."""

    STREAMS = ("stdout", "stderr")
    LIMIT = OUTPUT_LIMIT_BYTES

    def __init__(self, process: subprocess.Popen[bytes], limit: int | None = None) -> None:
        self.limit = self.LIMIT if limit is None else limit
        self.buffers = (bytearray(), bytearray())
        self.overflowed: list[str] = []
        self.errors: list[BaseException] = []
        self.threads = [
            threading.Thread(target=self.drain, args=(index, stream), daemon=True)
            for index, stream in enumerate((process.stdout, process.stderr))
        ]
        for thread in self.threads:
            thread.start()

    def drain(self, index: int, stream: io.BufferedReader) -> None:
        # Keep reading past the limit, so the child never blocks on a full pipe.
        try:
            with stream:
                while chunk := stream.read1(65536):
                    room = self.limit - len(self.buffers[index])
                    if len(chunk) > room and self.STREAMS[index] not in self.overflowed:
                        self.overflowed.append(self.STREAMS[index])
                    self.buffers[index].extend(chunk[: max(room, 0)])
        except BaseException as error:
            self.errors.append(error)

    def join(self, timeout: float) -> tuple[bytes, bytes]:
        deadline = time.monotonic() + timeout
        for thread in self.threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        if any(thread.is_alive() for thread in self.threads):
            raise RuntimeError("the program's output pipes stayed open after its process group was killed")
        if self.errors:
            raise RuntimeError(f"reading the program's output failed: {self.errors[0]}")
        if self.overflowed:
            raise RuntimeError(f"the program's {' and '.join(self.overflowed)} exceeded {self.limit} bytes")
        return bytes(self.buffers[0]), bytes(self.buffers[1])


class LocalExecutor:
    """Run a bundle built for this host's own row as ordinary child processes.

    Each program runs in a new session (its own process group), from an empty
    cwd, with stdin staged in a separate private directory. Its exit, signal or
    the deadline comes from the wait status; the whole process group is killed
    when the program returns or times out, so no descendant outlives a run.
    """

    NAME = "local"
    CWD_POLICIES: ClassVar[frozenset[str]] = frozenset({"isolated", "bundle"})
    LAUNCH_MODES: ClassVar[frozenset[str]] = frozenset({"process"})

    def __init__(self) -> None:
        self.label: str | None = None
        self.programs: dict[str, Path] = {}
        self.staging: Path | None = None
        self.toolchain: dict[str, Any] = {}

    def prepare(self, bundle_dir: Path | str, label: str) -> None:
        host = TargetRepository.host()
        if host is None or label != host.label:
            raise ValueError(
                f"the local executor runs only this host's row ({host.label if host else 'none'}), not {label}"
            )
        bundle = TargetBundle.load(Path(bundle_dir))
        if bundle.label != label:
            raise ValueError(f"the bundle was built for {bundle.label}, not {label}")
        staging = Path(tempfile.mkdtemp(prefix="btrc-local-executor-"))
        programs: dict[str, Path] = {}
        try:
            for program_id, entry in bundle.built():
                if bundle.companion(program_id) is not None:
                    raise ValueError("Windows companion bundles require the windows-native executor")
                source = bundle.artifact_path(program_id)
                staged = staging / source.name
                shutil.copyfile(source, staged)
                staged.chmod(0o500)
                if TargetBundle.digest(staged) != entry["sha256"]:
                    raise ValueError(f"{program_id}: the staged artifact does not match its bundle digest")
                programs[program_id] = staged
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        self.close()
        self.label, self.programs, self.staging, self.toolchain = label, programs, staging, bundle.toolchain

    def granted_capabilities(self) -> frozenset[str]:
        return frozenset() if loopback_listener_error() else frozenset({"loopback-listener"})

    def provenance(self) -> dict[str, Any]:
        return {
            "executor": self.NAME,
            "device": platform.machine() or "unknown",
            "os_build": f"{platform.system()} {platform.release()}",
            "toolchain": self.toolchain,
            "label": self.label,
        }

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        if self.staging is None:
            raise RuntimeError("prepare a bundle before running")
        if request.program_id not in self.programs:
            raise ValueError(f"unknown program_id: {request.program_id}")
        if request.cwd_policy not in self.CWD_POLICIES or request.launch_mode not in self.LAUNCH_MODES:
            raise ValueError(f"the local executor runs {sorted(self.LAUNCH_MODES)} in {sorted(self.CWD_POLICIES)} cwds")
        executable = self.programs[request.program_id]
        started = time.monotonic()
        with (
            tempfile.TemporaryDirectory(prefix="btrc-local-run-") as workspace,
            tempfile.TemporaryDirectory(prefix="btrc-local-control-") as control,
        ):
            stdin_path = Path(control) / "stdin"
            stdin_path.write_bytes(request.stdin)
            with stdin_path.open("rb") as stdin:
                process = subprocess.Popen(
                    [str(executable), *request.argv],
                    cwd=workspace if request.cwd_policy == "isolated" else str(executable.parent),
                    env={**os.environ, **request.env},
                    stdin=stdin,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=os.name == "posix",
                )
            capture = BoundedCapture(process)
            timed_out = False
            try:
                try:
                    process.wait(timeout=request.timeout_s)
                except subprocess.TimeoutExpired:
                    timed_out = True
            finally:
                self.kill(process)
                process.wait(timeout=10)
                stdout, stderr = capture.join(timeout=10)
        returncode = process.returncode
        if timed_out:
            exit_status, signal = None, None
        elif returncode < 0:
            exit_status, signal = None, -returncode
        else:
            exit_status, signal = returncode, None
        return ExecutionResult(
            exit_status, signal, stdout, stderr, timed_out, time.monotonic() - started, self.provenance()
        )

    @staticmethod
    def kill(process: subprocess.Popen[bytes]) -> None:
        """Kill the program's whole process group, so no descendant outlives the run."""

        if os.name == "posix":
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, process_signal.SIGKILL)
        elif process.poll() is None:
            process.kill()

    def close(self) -> None:
        if self.staging is not None:
            shutil.rmtree(self.staging, ignore_errors=True)
        self.label, self.programs, self.staging = None, {}, None


class TargetRows:
    """The targets.toml rows the runner builds for, and their toolchains."""

    BY_LABEL: ClassVar[Mapping[str, GeneratedTargetRow]] = MappingProxyType({row.label: row for row in TARGET_ROWS})

    @classmethod
    def row(cls, label: str) -> GeneratedTargetRow:
        if label not in cls.BY_LABEL:
            raise ValueError(f"unknown target {label!r}: expected one of {', '.join(sorted(cls.BY_LABEL))}")
        return cls.BY_LABEL[label]

    @staticmethod
    def is_host(row: GeneratedTargetRow) -> bool:
        return row == TargetRepository.host()

    @staticmethod
    def suffix(row: GeneratedTargetRow) -> str:
        return ".exe" if row.operating_system == "windows" else ""

    @classmethod
    def toolchain(cls, row: GeneratedTargetRow) -> TargetToolchain:
        """The row's toolchain; the host row keeps the corpus runner's configured C compiler."""

        if not cls.is_host(row):
            return TargetToolchain(row)
        command = HostCCompiler.configured()
        if len(command) != 1:
            raise NativePlanError(f"the target runner needs BTRC_CC to name one executable, not {command}")
        return TargetToolchain(row, cc=command[0], cxx=HostCCompiler.default_cxx())

    @staticmethod
    def describe(toolchain: TargetToolchain, cflags: Sequence[str]) -> dict[str, Any]:
        """The toolchain a bundle records: drivers, arguments, flags and the driver's version line."""

        try:
            completed = subprocess.run(
                [*toolchain.drivers["cc"], "--version"],
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
                check=False,
            )
            version = completed.stdout.splitlines()[0] if completed.returncode == 0 and completed.stdout else None
        except OSError, subprocess.TimeoutExpired:
            version = None
        return {
            "cc": list(toolchain.drivers["cc"]),
            "arguments": list(toolchain.arguments),
            "generated_arguments": list(toolchain.generated_arguments),
            "cflags": list(cflags),
            "libraries": toolchain.runtime_libraries(),
            "version": version,
        }


@dataclass(frozen=True)
class CorpusProgram:
    """One runnable corpus program, by its corpus-relative path."""

    source: str

    @property
    def path(self) -> Path:
        if self.source.startswith("native/"):
            return REPO / "tests" / self.source
        return CORPUS / self.source

    @property
    def topic(self) -> str:
        return self.source.split("/", 1)[0]

    @property
    def stem(self) -> str:
        return Path(self.source).stem

    @property
    def log_name(self) -> str:
        return self.source.removesuffix(".btrc")

    def program_id(self, frontend: str) -> str:
        identifier = f"{frontend}-{self.log_name.replace('/', '-')}"
        if not PROGRAM_ID.fullmatch(identifier):
            raise ValueError(f"{self.source} has no valid program id")
        return identifier

    @property
    def stdout_golden(self) -> Path:
        return GoldenExpectation.path(self.path, ".stdout")

    @property
    def stderr_golden(self) -> Path:
        return GoldenExpectation.path(self.path, ".stderr")

    def requires(self) -> frozenset[str]:
        return declared_capabilities(self.path)

    @classmethod
    def select(cls, patterns: Sequence[str] = ()) -> list[CorpusProgram]:
        """Every corpus program, or those whose corpus path matches one of `patterns`."""

        programs = [cls(path.replace(os.sep, "/")) for path in language_test_files(CORPUS)]
        if not patterns:
            return programs
        chosen = [program for program in programs if any(fnmatch.fnmatchcase(program.source, p) for p in patterns)]
        if not chosen:
            raise ValueError(f"no corpus program matches {list(patterns)}")
        return chosen


@dataclass(frozen=True)
class Verdict:
    """Why a program is not built or not run on a target."""

    status: str  # restricted | missing
    scope: str  # build: never compiled; run: compiled, never executed
    reason: str
    cites: str


@dataclass(frozen=True)
class Facility:
    """A runtime library some programs' emitted C needs, and the rows that have it."""

    name: str
    header: str
    targets: frozenset[str]
    status: str
    reason: str
    cites: str


class ApplicabilityManifest:
    """``target-applicability.toml``: which corpus programs each target builds and runs, and why not."""

    SCHEMA = APPLICABILITY_SCHEMA
    STATUSES = ("restricted", "missing")
    SCOPES = ("build", "run")
    CONTRACT_CITE = re.compile(r"(?P<path>[A-Za-z0-9_./-]+)#(?P<anchor>[A-Za-z0-9_.-]+)")
    INVENTORY_CITE = re.compile(r"corpus\.(?P<topic>[a-z_]+)@(?P<slice>[A-Za-z0-9_-]+)")
    SLICES = frozenset(
        {"windows-x64", "windows-arm64", "ios-device", "ios-simulator", "android-arm64", "android-x86_64"}
    )

    def __init__(self, document: Mapping[str, Any], corpus: Sequence[str]) -> None:
        self._topics = frozenset(source.split("/", 1)[0] for source in corpus)
        if document.get("schema") != self.SCHEMA:
            raise ValueError(f"the applicability manifest's schema is not {self.SCHEMA}")
        unknown = set(document) - {"schema", "programs", "capabilities", "facilities"}
        if unknown:
            raise ValueError(f"unknown applicability field(s): {', '.join(sorted(unknown))}")
        self.programs = [
            self.program_entry(entry, index, corpus) for index, entry in enumerate(document.get("programs", ()))
        ]
        self.check_overlaps(corpus)
        self.capabilities: dict[str, dict[str, Any]] = {}
        for index, entry in enumerate(document.get("capabilities", ())):
            where = f"capabilities[{index}]"
            self.fields(entry, where, {"name", "executors", "reason", "cites"})
            if entry["name"] not in HOST_CAPABILITIES:
                raise ValueError(f"{where}: {entry['name']!r} is not a BTRC_TEST_REQUIRES host capability")
            self.cite(entry["cites"], where)
            self.capabilities[entry["name"]] = {**entry, "executors": frozenset(entry["executors"])}
        self.facilities: list[Facility] = []
        for index, entry in enumerate(document.get("facilities", ())):
            where = f"facilities[{index}]"
            self.fields(entry, where, {"name", "header", "targets", "status", "reason", "cites"})
            self.check_status(entry["status"], where)
            self.check_targets(entry["targets"], where)
            self.cite(entry["cites"], where)
            self.facilities.append(
                Facility(
                    entry["name"],
                    entry["header"],
                    frozenset(entry["targets"]),
                    entry["status"],
                    entry["reason"],
                    entry["cites"],
                )
            )

    @classmethod
    def load(cls, path: Path = APPLICABILITY) -> ApplicabilityManifest:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
        return cls(document, [program.source for program in CorpusProgram.select()])

    @staticmethod
    def fields(entry: object, where: str, allowed: set[str], optional: frozenset[str] = frozenset()) -> None:
        if not isinstance(entry, Mapping):
            raise ValueError(f"{where}: expected a table")
        unknown, lacking = set(entry) - allowed, allowed - optional - set(entry)
        if unknown or lacking:
            raise ValueError(f"{where}: unknown {sorted(unknown)}, lacking {sorted(lacking)}")
        if "reason" in entry and (not isinstance(entry["reason"], str) or not entry["reason"].strip()):
            raise ValueError(f"{where}: every exclusion states its reason")

    def check_status(self, status: object, where: str) -> None:
        if status not in self.STATUSES:
            raise ValueError(f"{where}: status must be one of {self.STATUSES}, not {status!r}")

    @staticmethod
    def check_targets(targets: object, where: str) -> None:
        if not isinstance(targets, list) or not all(target in TargetRows.BY_LABEL for target in targets):
            raise ValueError(f"{where}: targets must be targets.toml labels")

    def cite(self, cites: object, where: str) -> None:
        """A citation names a corpus topic/slice (``corpus.strings@windows-x64``) or a contract (``path#anchor``)."""

        if not isinstance(cites, str):
            raise ValueError(f"{where}: cites must be text")
        if match := self.INVENTORY_CITE.fullmatch(cites):
            if match["topic"] not in self._topics or match["slice"] not in self.SLICES:
                raise ValueError(f"{where}: {cites} names no corpus topic or target slice")
            return
        if match := self.CONTRACT_CITE.fullmatch(cites):
            if not (REPO / match["path"]).is_file():
                raise ValueError(f"{where}: {match['path']} does not exist")
            return
        raise ValueError(f"{where}: cite a topic/slice (corpus.topic@slice) or a contract (path#anchor), not {cites!r}")

    def program_entry(self, entry: object, index: int, corpus: Sequence[str]) -> dict[str, Any]:
        where = f"programs[{index}]"
        allowed = {"paths", "targets", "frontends", "status", "scope", "reason", "cites"}
        self.fields(entry, where, allowed, optional=frozenset({"frontends"}))
        paths = entry["paths"]
        if not isinstance(paths, list) or not paths or not all(isinstance(path, str) for path in paths):
            raise ValueError(f"{where}: paths must list corpus paths or globs")
        for path in paths:
            if not any(fnmatch.fnmatchcase(source, path) for source in corpus):
                raise ValueError(f"{where}: {path!r} matches no corpus program")
        self.check_status(entry["status"], where)
        self.check_targets(entry["targets"], where)
        if entry["scope"] not in self.SCOPES:
            raise ValueError(f"{where}: scope must be one of {self.SCOPES}")
        frontends = entry.get("frontends", list(FRONTENDS))
        if not frontends or not set(frontends) <= set(FRONTENDS):
            raise ValueError(f"{where}: frontends must name {FRONTENDS}")
        self.cite(entry["cites"], where)
        return {**entry, "targets": frozenset(entry["targets"]), "frontends": frozenset(frontends)}

    @staticmethod
    def matches(entry: Mapping[str, Any], source: str) -> bool:
        return any(fnmatch.fnmatchcase(source, path) for path in entry["paths"])

    def check_overlaps(self, corpus: Sequence[str]) -> None:
        """Refuse two entries that would both decide one program, target and frontend."""

        for source in corpus:
            claimed: dict[tuple[str, str], int] = {}
            for index, entry in enumerate(self.programs):
                if not self.matches(entry, source):
                    continue
                for slot in ((target, frontend) for target in entry["targets"] for frontend in entry["frontends"]):
                    if slot in claimed:
                        raise ValueError(
                            f"programs[{claimed[slot]}] and programs[{index}] both decide {source} on {slot}"
                        )
                    claimed[slot] = index

    def program_verdict(self, program: CorpusProgram, label: str, frontend: str) -> Verdict | None:
        """The manifest's verdict on one program, target and frontend."""

        for entry in self.programs:
            if label in entry["targets"] and frontend in entry["frontends"] and self.matches(entry, program.source):
                return Verdict(entry["status"], entry["scope"], entry["reason"], entry["cites"])
        return None

    def capability_verdict(self, capability: str, executor: str, granted: frozenset[str] | None) -> Verdict | None:
        """Why `executor` cannot run a program that declares `capability`, or None."""

        if capability in TARGET_CAPABILITIES:
            if capability == executor or (granted is not None and capability in granted):
                return None
            return Verdict(
                "restricted",
                "run",
                f"requires {capability}, which only the {capability} executor provides",
                "tests/harness/skips.py#TARGET_CAPABILITIES",
            )
        entry = self.capabilities.get(capability)
        # A prepared executor that reports its facilities is authoritative; otherwise the manifest grants.
        if granted is not None:
            allowed = capability in granted
        else:
            allowed = entry is not None and executor in entry["executors"]
        if allowed:
            return None
        reason = f"requires {capability}, which the {executor} executor does not grant"
        if entry is not None:
            return Verdict("restricted", "run", f"{reason}: {entry['reason']}", entry["cites"])
        return Verdict("restricted", "run", reason, "tests/harness/skips.py#HOST_CAPABILITIES")

    def facility(self, name: str) -> Facility | None:
        return next((facility for facility in self.facilities if facility.name == name), None)


class BuildFailure(Exception):
    """One phase of a program's build failed."""

    def __init__(self, phase: str, reason: str) -> None:
        super().__init__(reason)
        self.phase = phase


@dataclass
class BuildResult:
    """One program, built (or not) through one frontend for one target."""

    program: str
    frontend: str
    program_id: str
    status: str  # built | failed | restricted | missing
    phase: str | None = None
    reason: str | None = None
    cites: str | None = None
    artifact: str | None = None
    sha256: str | None = None
    duration_s: float = 0.0
    companion: dict[str, str] | None = None

    def entry(
        self, request: ExecutionRequest | None, expected: Mapping[str, Any] | None, requires: Sequence[str]
    ) -> dict:
        """This result as a bundle.json program entry."""

        entry: dict[str, Any] = {"source": self.program, "frontend": self.frontend, "status": self.status}
        if self.status == "built":
            entry.update(
                artifact=self.artifact,
                sha256=self.sha256,
                requires=sorted(requires),
                request=request.pins() if request else None,
                expected=dict(expected or {}),
            )
            if self.companion is not None:
                entry["companion"] = dict(self.companion)
        else:
            entry.update(phase=self.phase, reason=self.reason, cites=self.cites)
        return entry

    @classmethod
    def from_entry(cls, program_id: str, entry: Mapping[str, Any]) -> BuildResult:
        return cls(
            program=entry["source"],
            frontend=entry["frontend"],
            program_id=program_id,
            status=entry["status"],
            phase=entry.get("phase"),
            reason=entry.get("reason"),
            cites=entry.get("cites"),
            artifact=entry.get("artifact"),
            sha256=entry.get("sha256"),
            companion=entry.get("companion"),
        )


@dataclass(frozen=True)
class BuildConfiguration:
    """Everything one target build needs that is the same for every program."""

    label: str
    work: Path
    bundle: Path
    btrcc: Path | None
    cflags: tuple[str, ...]


class ProgramBuilder:
    """Turn corpus programs into target executables through either frontend."""

    def __init__(self, configuration: BuildConfiguration, toolchain: TargetToolchain) -> None:
        self.configuration = configuration
        self.row = TargetRows.row(configuration.label)
        self.toolchain = toolchain
        self.compiler = Compiler()
        # The reference compiler is one in-process object: compiles take turns.
        self.reference_lock = threading.Lock()

    def build(self, program: CorpusProgram, frontend: str) -> BuildResult:
        started = time.monotonic()
        program_id = program.program_id(frontend)
        try:
            result = self.build_steps(program, frontend, program_id)
        except BuildFailure as failure:
            result = BuildResult(program.source, frontend, program_id, "failed", failure.phase, str(failure)[-8000:])
        result.duration_s = time.monotonic() - started
        return result

    def build_steps(self, program: CorpusProgram, frontend: str, program_id: str) -> BuildResult:
        if frontend == "reference":
            c_source, warnings = self.transpile_reference(program)
        else:
            c_source, warnings = self.transpile_selfhost(program)
        native = c_source if isinstance(c_source, NativeCorpusBuild) else None
        if native is not None:
            c_source = "\n".join(native.sources())
        golden = expected_warnings(str(program.path))
        if warnings != golden:
            raise BuildFailure(
                "warnings", f"{frontend} warnings differ from the warning golden: expected {golden}, got {warnings}"
            )
        work = self.configuration.work / frontend
        work.mkdir(parents=True, exist_ok=True)
        c_path = work / f"{program_id}.c"
        object_path = c_path.with_suffix(".o")
        c_path.write_text(c_source, encoding="utf-8")
        artifact = self.configuration.bundle / f"{program_id}{TargetRows.suffix(self.row)}"
        if native is not None:
            try:
                report = native.build(
                    artifact,
                    cc=self.toolchain.drivers["cc"],
                    compile_flags=[*self.configuration.cflags],
                    link_flags=[*self.configuration.cflags],
                    report=work / f"{program_id}.native-build.json",
                )
            except (NativePlanError, OSError, subprocess.TimeoutExpired) as error:
                raise BuildFailure("native-build", str(error)) from error
            c_path.unlink()
            return BuildResult(
                program.source,
                frontend,
                program_id,
                "built",
                artifact=artifact.name,
                sha256=TargetBundle.digest(artifact),
                companion={"artifact": Path(report.auxiliary["path"]).name, "sha256": report.auxiliary["sha256"]}
                if report.auxiliary is not None
                else None,
            )
        gpu_includes = [f"-I{path}" for path in RuntimeObjects.gpu_include_directories([c_source])]
        self.run_tool(
            self.toolchain.compile_command(
                c_path, object_path, generated=True, flags=[*self.configuration.cflags, *gpu_includes]
            ),
            "compile",
        )
        # A separately compiled runtime object the program retains is its own
        # unit, built without the generated-unit overlay and linked whole.
        runtime_objects = RuntimeObjects.selected([c_source])
        runtime_paths = []
        for index, source in enumerate(RuntimeObjects.sources(runtime_objects)):
            runtime_path = work / f"{program_id}.runtime-{index}.o"
            self.run_tool(
                self.toolchain.compile_command(source, runtime_path, generated=False, flags=self.configuration.cflags),
                "compile",
            )
            runtime_paths.append(runtime_path)
        self.run_tool(
            [
                *self.toolchain.drivers["cc"],
                *self.toolchain.arguments,
                str(object_path),
                *(str(path) for path in runtime_paths),
                *RuntimeObjects.library_flags(runtime_objects, self.row.operating_system),
                *self.toolchain.runtime_libraries(),
                "-o",
                str(artifact),
            ],
            "link",
        )
        c_path.unlink()
        object_path.unlink()
        for path in runtime_paths:
            path.unlink()
        return BuildResult(
            program.source, frontend, program_id, "built", artifact=artifact.name, sha256=TargetBundle.digest(artifact)
        )

    def transpile_reference(self, program: CorpusProgram) -> tuple[str | NativeCorpusBuild, list[str]]:
        options = CompilerOptions(
            map_stdlib_positions=True,
            use_cache=False,
            use_ast_cache=False,
            target=self.row.label,
            gpu_target=runnable_gpu_target(self.row.operating_system),
        )
        native_dir = self.configuration.work / "reference" / program.program_id("reference")
        try:
            return CorpusTranspiler.reference(
                self.compiler,
                program.path,
                options,
                native_directory=native_dir,
                lock=self.reference_lock,
            )
        except BuildFailure:
            raise
        except Exception as error:
            raise BuildFailure("transpile", f"the reference compiler raised {error!r}") from error

    def transpile_selfhost(self, program: CorpusProgram) -> tuple[str | NativeCorpusBuild, list[str]]:
        btrcc = self.configuration.btrcc
        if btrcc is None:
            raise BuildFailure("transpile", "no self-hosted compiler: pass --btrcc or set BTRC_TEST_BTRCC")
        directory = self.configuration.work / "selfhost" / program.program_id("selfhost")
        return CorpusTranspiler.selfhost(
            btrcc,
            program.path,
            native_directory=directory,
            target=self.row.label,
            no_cache=True,
            timeout=TRANSPILE_TIMEOUT,
            gpu_target=runnable_gpu_target(self.row.operating_system),
        )

    @staticmethod
    def run_tool(command: list[str], phase: str) -> None:
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=C_COMPILE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise BuildFailure(phase, f"{command[0]} did not finish: {error}") from error
        if completed.returncode != 0:
            # The first diagnostics name the cause; later ones mostly follow from it.
            output = (completed.stderr or completed.stdout).strip()
            raise BuildFailure(phase, f"{phase} exited {completed.returncode}: {output[:4000]}")


class TargetBundle:
    """``bundle.json`` and the artifacts beside it."""

    SCHEMA = BUNDLE_SCHEMA
    MANIFEST = "bundle.json"
    PROGRAM_STATUSES = ("built", "failed", "restricted", "missing")

    def __init__(self, directory: Path, document: dict[str, Any]) -> None:
        self.directory = directory
        self.document = document

    @property
    def label(self) -> str:
        return self.document["target"]["label"]

    @property
    def programs(self) -> dict[str, dict[str, Any]]:
        return self.document["programs"]

    @property
    def toolchain(self) -> dict[str, Any]:
        return self.document.get("toolchain", {})

    @staticmethod
    def digest(path: Path) -> str:
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    def built(self) -> Iterator[tuple[str, dict[str, Any]]]:
        for program_id, entry in sorted(self.programs.items()):
            if entry["status"] == "built":
                yield program_id, entry

    def artifact_path(self, program_id: str) -> Path:
        name = self.programs[program_id]["artifact"]
        if not isinstance(name, str) or Path(name).name != name or name in {"", ".", ".."}:
            raise ValueError(f"{program_id}: an artifact is a file name in the bundle directory, not {name!r}")
        path = self.directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{program_id}: {name} is not a regular file in the bundle")
        return path

    def companion(self, program_id: str):
        from tests.targets.windows.bundle import CompanionArtifact

        return CompanionArtifact.read(self.directory, program_id, self.programs[program_id], self.label)

    @classmethod
    def load(cls, directory: Path) -> TargetBundle:
        directory = directory.resolve(strict=True)
        document = json.loads((directory / cls.MANIFEST).read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document.get("schema") != cls.SCHEMA:
            raise ValueError(f"{directory} holds no {cls.SCHEMA} bundle")
        if document.get("target", {}).get("label") not in TargetRows.BY_LABEL:
            raise ValueError("the bundle names no targets.toml row")
        programs = document.get("programs")
        if not isinstance(programs, dict):
            raise ValueError("the bundle's programs must be a table")
        bundle = cls(directory, document)
        for program_id, entry in programs.items():
            if (
                not PROGRAM_ID.fullmatch(program_id)
                or not isinstance(entry, dict)
                or entry.get("status") not in cls.PROGRAM_STATUSES
            ):
                raise ValueError(f"invalid bundle program {program_id!r}")
            if entry["status"] == "built":
                bundle.artifact_path(program_id)
                bundle.companion(program_id)
                if not SHA256.fullmatch(entry.get("sha256") or ""):
                    raise ValueError(f"{program_id}: no SHA-256")
        return bundle

    @classmethod
    def prepare_directory(cls, directory: Path) -> None:
        """Empty a bundle directory this runner wrote before, never anything else."""

        if directory.exists():
            if any(directory.iterdir()) and not (directory / cls.MANIFEST).is_file():
                raise ValueError(f"{directory} is not empty and holds no bundle; refusing to replace it")
            shutil.rmtree(directory)
        directory.mkdir(parents=True)

    def write(self) -> None:
        staged = self.directory / f"{self.MANIFEST}.partial"
        staged.write_text(json.dumps(self.document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        staged.replace(self.directory / self.MANIFEST)


class SourceRevision:
    """The checkout a bundle is built from and executed against."""

    @staticmethod
    def git(*arguments: str) -> str:
        completed = subprocess.run(
            ["git", *arguments], cwd=REPO, capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False
        )
        if completed.returncode != 0:
            raise RuntimeError(f"git {' '.join(arguments)} failed: {completed.stderr.strip()}")
        return completed.stdout.strip()

    @classmethod
    def current(cls) -> str:
        return cls.git("rev-parse", "HEAD")

    @classmethod
    def dirty(cls) -> bool:
        return bool(cls.git("status", "--porcelain", "--untracked-files=no"))


class TargetEnvironment:
    """The process environment one target build runs in.

    Caches and compiler state live in run-private directories (one target per
    directory, so nothing reads another target's artifacts), btrcc finds its
    data root explicitly, and a cross row names its triple and sysroot for the
    native reader as the ABI fixture does.
    """

    PRIVATE = ("cache", "state", "zig")

    def __init__(self, row: GeneratedTargetRow, toolchain: TargetToolchain, scratch: Path) -> None:
        self.row = row
        self.toolchain = toolchain
        self.scratch = scratch

    def discard(self) -> None:
        """Remove the run-private caches and state, keeping anything else under the scratch directory."""

        for name in self.PRIVATE:
            shutil.rmtree(self.scratch / name, ignore_errors=True)

    def variables(self) -> dict[str, str]:
        state = self.scratch / "state"
        state.mkdir(parents=True, exist_ok=True)
        state.chmod(0o700)
        variables = {
            "BTRC_HOME": str(REPO / "src"),
            "BTRC_CACHE_DIR": str(self.scratch / "cache"),
            "BTRC_STATE_DIR": str(state),
            "ZIG_LOCAL_CACHE_DIR": str(self.scratch / "zig"),
        }
        if not TargetRows.is_host(self.row):
            variables["BTRC_NATIVE_TARGET"] = self.row.triple
            with contextlib.suppress(NativePlanError):
                variables["BTRC_NATIVE_SYSROOT"] = str(self.toolchain.sysroot())
        return variables

    @contextlib.contextmanager
    def applied(self) -> Iterator[None]:
        variables = self.variables()
        saved = {name: os.environ.get(name) for name in variables}
        os.environ.update(variables)
        try:
            yield
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


@dataclass
class ProgramOutcome:
    """One program's final result on the target through one frontend."""

    program: str
    frontend: str
    program_id: str
    status: str  # passed | failed | restricted | missing
    observed: str  # passed | built | failed | error | restricted | missing
    phase: str | None = None
    reason: str | None = None
    cites: str | None = None
    duration_s: float = 0.0
    result: ExecutionResult | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def log_name(self) -> str:
        return CorpusProgram(self.program).log_name

    @property
    def artifact(self) -> str:
        return f"{self.frontend}/{self.log_name}.json"

    def as_dict(self) -> dict[str, Any]:
        record = {
            "program": self.program,
            "frontend": self.frontend,
            "program_id": self.program_id,
            "status": self.status,
            "observed": self.observed,
            "phase": self.phase,
            "reason": self.reason,
            "cites": self.cites,
            "duration_s": round(self.duration_s, 6),
            "artifact": self.artifact,
        }
        if self.notes:
            record["notes"] = list(self.notes)
        if self.result is not None:
            record["result"] = self.result.summary()
        return {key: value for key, value in record.items() if value is not None}


class TargetCorpusRunner:
    """Build the corpus for one target, run it on one executor, and report every program."""

    def __init__(
        self,
        label: str,
        frontends: Sequence[str],
        *,
        output: Path | None = None,
        bundle: Path | None = None,
        btrcc: Path | None = None,
        jobs: int = 1,
        programs: Sequence[str] = (),
        cflags: Sequence[str] = STRICT_CFLAGS,
        executor: str = LocalExecutor.NAME,
        executor_options: Mapping[str, str] | None = None,
        manifest: ApplicabilityManifest | None = None,
        registry: ExecutorRegistry | None = None,
    ) -> None:
        self.row = TargetRows.row(label)
        if not frontends or not set(frontends) <= set(FRONTENDS):
            raise ValueError(f"frontends must be drawn from {FRONTENDS}")
        self.frontends = tuple(frontend for frontend in FRONTENDS if frontend in frontends)
        self.output = (output or OUTPUT_ROOT / label).resolve()
        self.bundle_dir = (bundle or self.output / "bundle").resolve()
        self.btrcc = btrcc
        if jobs < 1:
            raise ValueError("jobs must be at least 1")
        self.jobs = jobs
        self.selection = tuple(programs)
        self.programs = CorpusProgram.select(programs)
        self.cflags = tuple(cflags)
        self.executor_name = executor
        self.executor_options = dict(executor_options or {})
        self.manifest = manifest or ApplicabilityManifest.load()
        self.registry = registry or ExecutorRegistry()
        self.started_at = datetime.datetime.now(datetime.UTC)

    @staticmethod
    def request_for(program_id: str) -> ExecutionRequest:
        """Every corpus program runs with no arguments, empty stdin and the corpus deadline, in an isolated cwd."""

        return ExecutionRequest(program_id, timeout_s=RUN_TIMEOUT)

    # Building --------------------------------------------------------------

    def build(self) -> tuple[TargetBundle, list[BuildResult]]:
        """Build every applicable program through every frontend into a fresh bundle."""

        if "selfhost" in self.frontends and self.btrcc is None:
            raise ValueError("the selfhost frontend needs a compiler: pass --btrcc or set BTRC_TEST_BTRCC")
        toolchain = TargetRows.toolchain(self.row)
        TargetBundle.prepare_directory(self.bundle_dir)
        # The C and objects of programs that failed to build stay in <output>/work for triage.
        scratch = self.output / "work"
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir(parents=True)
        environment = TargetEnvironment(self.row, toolchain, scratch)
        try:
            with environment.applied():
                configuration = BuildConfiguration(
                    label=self.row.label,
                    work=scratch,
                    bundle=self.bundle_dir,
                    btrcc=self.btrcc,
                    cflags=self.cflags,
                )
                results = self.build_programs(ProgramBuilder(configuration, toolchain))
                described = TargetRows.describe(toolchain, self.cflags)
        finally:
            environment.discard()
        document = {
            "schema": TargetBundle.SCHEMA,
            "protocol": PROTOCOL_VERSION,
            "target": {
                "label": self.row.label,
                "triple": self.row.triple,
                "operating_system": self.row.operating_system,
                "architecture": self.row.architecture,
            },
            "source_revision": SourceRevision.current(),
            "source_dirty": SourceRevision.dirty(),
            "frontends": list(self.frontends),
            "selection": list(self.selection),
            "toolchain": described,
            "compilers": self.compilers(),
            "programs": {},
        }
        for result in results:
            program = CorpusProgram(result.program)
            request = self.request_for(result.program_id) if result.status == "built" else None
            expected = GoldenExpectation.of(program).pins() if result.status == "built" else None
            document["programs"][result.program_id] = result.entry(request, expected, program.requires())
        bundle = TargetBundle(self.bundle_dir.resolve(), document)
        bundle.write()
        return bundle, results

    def compilers(self) -> dict[str, Any]:
        compilers: dict[str, Any] = {}
        if "reference" in self.frontends:
            compilers["reference"] = {"python": platform.python_version()}
        if "selfhost" in self.frontends and self.btrcc is not None:
            compilers["selfhost"] = {"btrcc_sha256": TargetBundle.digest(self.btrcc)}
        return compilers

    def build_programs(self, builder: ProgramBuilder) -> list[BuildResult]:
        results: list[BuildResult] = []
        tasks: list[tuple[CorpusProgram, str]] = []
        for program in self.programs:
            for frontend in self.frontends:
                program_id = program.program_id(frontend)
                verdict = self.manifest.program_verdict(program, self.row.label, frontend)
                if verdict is not None and verdict.scope == "build":
                    results.append(
                        BuildResult(
                            program.source,
                            frontend,
                            program_id,
                            verdict.status,
                            "applicability",
                            verdict.reason,
                            verdict.cites,
                        )
                    )
                elif not program.stdout_golden.is_file():
                    reason = f"Runnable corpus case is missing its stdout golden: {program.stdout_golden}"
                    results.append(BuildResult(program.source, frontend, program_id, "failed", "golden", reason))
                else:
                    tasks.append((program, frontend))
        if self.jobs == 1:
            results.extend(builder.build(program, frontend) for program, frontend in tasks)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.jobs) as pool:
                results.extend(pool.map(lambda task: builder.build(*task), tasks))
        return sorted(results, key=lambda result: (FRONTENDS.index(result.frontend), result.program))

    # Admission and execution ----------------------------------------------

    def admit(self, bundle: TargetBundle) -> list[BuildResult]:
        """The bundle's build results, after checking every pin against this checkout."""

        if bundle.label != self.row.label:
            raise ExecutorProtocolError(f"the bundle was built for {bundle.label}, not {self.row.label}")
        revision = SourceRevision.current()
        if bundle.document.get("source_revision") != revision:
            raise ExecutorProtocolError(
                f"the bundle was built at {bundle.document.get('source_revision')}, this checkout is {revision}"
            )
        results = []
        for program in self.programs:
            for frontend in self.frontends:
                program_id = program.program_id(frontend)
                entry = bundle.programs.get(program_id)
                if entry is None:
                    raise ExecutorProtocolError(f"the bundle has no {program_id}")
                if entry["source"] != program.source or entry["frontend"] != frontend:
                    raise ExecutorProtocolError(f"{program_id} names {entry['source']} through {entry['frontend']}")
                verdict = self.manifest.program_verdict(program, self.row.label, frontend)
                build_verdict = verdict if verdict is not None and verdict.scope == "build" else None
                excluded = entry["status"] in ("restricted", "missing") and entry.get("phase") == "applicability"
                if (build_verdict is not None) != excluded or (
                    build_verdict is not None
                    and (build_verdict.status, build_verdict.reason) != (entry["status"], entry["reason"])
                ):
                    raise ExecutorProtocolError(
                        f"{program_id}: the applicability manifest changed since the bundle was built"
                    )
                if entry["status"] == "built":
                    if entry.get("request") != self.request_for(program_id).pins():
                        raise ExecutorProtocolError(f"{program_id}: the bundle pins a different request")
                    if (
                        not program.stdout_golden.is_file()
                        or entry.get("expected") != GoldenExpectation.of(program).pins()
                    ):
                        raise ExecutorProtocolError(f"{program_id}: the bundle pins a different expected outcome")
                    if entry.get("requires") != sorted(program.requires()):
                        raise ExecutorProtocolError(f"{program_id}: the bundle pins different requirements")
                    if TargetBundle.digest(bundle.artifact_path(program_id)) != entry["sha256"]:
                        raise ExecutorProtocolError(f"{program_id}: the artifact does not match its digest")
                    companion = bundle.companion(program_id)
                    if companion is not None and TargetBundle.digest(companion.path) != companion.sha256:
                        raise ExecutorProtocolError(f"{program_id}: the companion does not match its digest")
                results.append(BuildResult.from_entry(program_id, entry))
        return results

    def execute(self, bundle: TargetBundle, builds: Sequence[BuildResult]) -> list[ProgramOutcome]:
        outcomes = [outcome for build in builds if (outcome := self.unbuilt(build)) is not None]
        runnable = [build for build in builds if build.status == "built"]
        if not runnable:
            return outcomes
        executor = self.registry.create(self.executor_name, self.executor_options)
        try:
            try:
                executor.prepare(bundle.directory, self.row.label)
            except Exception as error:
                raise ExecutorProtocolError(
                    f"the {self.executor_name} executor refused the bundle: {error!r}"
                ) from error
            granted_capabilities = getattr(executor, "granted_capabilities", None)
            granted = frozenset(granted_capabilities()) if callable(granted_capabilities) else None
            policies = getattr(executor, "CWD_POLICIES", frozenset({"isolated"}))
            modes = getattr(executor, "LAUNCH_MODES", frozenset({"process"}))
            for build in runnable:
                outcomes.append(self.execute_one(executor, bundle, build, granted, policies, modes))
        finally:
            executor.close()
        return outcomes

    def execute_one(
        self,
        executor: TargetExecutor,
        bundle: TargetBundle,
        build: BuildResult,
        granted: frozenset[str] | None,
        policies: frozenset[str],
        modes: frozenset[str],
    ) -> ProgramOutcome:
        program = CorpusProgram(build.program)
        entry = bundle.programs[build.program_id]
        verdict = self.manifest.program_verdict(program, self.row.label, build.frontend)
        if verdict is None or verdict.scope != "run":
            verdict = next(
                (
                    found
                    for capability in entry["requires"]
                    if (found := self.manifest.capability_verdict(capability, self.executor_name, granted)) is not None
                ),
                None,
            )
        if verdict is not None:
            return ProgramOutcome(
                build.program,
                build.frontend,
                build.program_id,
                verdict.status,
                verdict.status,
                "run",
                verdict.reason,
                verdict.cites,
            )
        request = ExecutionRequest.from_pins(build.program_id, entry["request"])
        if request.cwd_policy not in policies or request.launch_mode not in modes:
            return ProgramOutcome(
                build.program,
                build.frontend,
                build.program_id,
                "failed",
                "error",
                "execute",
                f"the {self.executor_name} executor declares no {request.launch_mode} launch in a {request.cwd_policy} cwd",
            )
        started = time.monotonic()
        try:
            result = ExecutionResult.adopt(executor.run(request), request)
        except Exception as error:
            return ProgramOutcome(
                build.program,
                build.frontend,
                build.program_id,
                "failed",
                "error",
                "execute",
                f"the executor failed: {error!r}",
                duration_s=time.monotonic() - started,
            )
        mismatch = GoldenExpectation.of(program).mismatch(result)
        return ProgramOutcome(
            build.program,
            build.frontend,
            build.program_id,
            "failed" if mismatch else "passed",
            "failed" if mismatch else "passed",
            "compare" if mismatch else None,
            mismatch,
            duration_s=result.duration_s,
            result=result,
        )

    @staticmethod
    def unbuilt(build: BuildResult) -> ProgramOutcome | None:
        """The final outcome of a program that was never built, or None for a built one."""

        if build.status == "built":
            return None
        observed = build.status if build.status in ("restricted", "missing") else "failed"
        return ProgramOutcome(
            build.program,
            build.frontend,
            build.program_id,
            build.status,
            observed,
            build.phase,
            build.reason,
            build.cites,
            build.duration_s,
        )

    def compile_only(self, builds: Sequence[BuildResult]) -> list[ProgramOutcome]:
        outcomes = []
        for build in builds:
            outcome = self.unbuilt(build)
            if outcome is None:
                outcome = ProgramOutcome(
                    build.program, build.frontend, build.program_id, "passed", "built", duration_s=build.duration_s
                )
                program = CorpusProgram(build.program)
                verdict = self.manifest.program_verdict(program, self.row.label, build.frontend)
                if verdict is not None and verdict.scope == "run":
                    outcome.notes.append(f"built; never run here ({verdict.status}): {verdict.reason}")
                outcome.notes.extend(f"running it requires {capability}" for capability in sorted(program.requires()))
            outcomes.append(outcome)
        return outcomes

    # The whole run ---------------------------------------------------------

    def run(self, *, compile_only: bool = False, execute_bundle: Path | None = None) -> TargetRunReport:
        if execute_bundle is not None:
            bundle = TargetBundle.load(execute_bundle)
            if not self.selection and bundle.document.get("selection"):
                # A bundle built from a subset is executed as that subset unless asked otherwise.
                self.selection = tuple(bundle.document["selection"])
                self.programs = CorpusProgram.select(self.selection)
            builds = self.admit(bundle)
        else:
            bundle, builds = self.build()
        if compile_only:
            outcomes = self.compile_only(builds)
        else:
            outcomes = self.execute(bundle, builds)
        outcomes.sort(key=lambda outcome: (FRONTENDS.index(outcome.frontend), outcome.program))
        report = TargetRunReport(self, bundle, outcomes, "compile-only" if compile_only else "execute")
        report.write()
        return report


class TargetRunReport:
    """Everything a run wrote: per-program logs, the summary and the JUnit file."""

    SUMMARY = "target-run.json"
    JUNIT = "junit.xml"

    def __init__(
        self, runner: TargetCorpusRunner, bundle: TargetBundle, outcomes: list[ProgramOutcome], mode: str
    ) -> None:
        self.runner = runner
        self.bundle = bundle
        self.outcomes = outcomes
        self.mode = mode
        self.finished_at = datetime.datetime.now(datetime.UTC)

    def counts(self) -> dict[str, dict[str, int]]:
        counts = {frontend: dict.fromkeys(STATUSES, 0) for frontend in self.runner.frontends}
        for outcome in self.outcomes:
            counts[outcome.frontend][outcome.status] += 1
        return counts

    @property
    def failed(self) -> bool:
        return any(outcome.status == "failed" for outcome in self.outcomes)

    def executor_provenance(self) -> dict[str, Any] | None:
        return next((outcome.result.provenance for outcome in self.outcomes if outcome.result is not None), None)

    def summary(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "protocol": PROTOCOL_VERSION,
            "target": self.bundle.document["target"],
            "mode": self.mode,
            "executor": self.runner.executor_name if self.mode == "execute" else None,
            "executor_provenance": self.executor_provenance(),
            "frontends": list(self.runner.frontends),
            "selection": list(self.runner.selection),
            "source_revision": self.bundle.document["source_revision"],
            "source_dirty": self.bundle.document["source_dirty"],
            "toolchain": self.bundle.toolchain,
            "compilers": self.bundle.document.get("compilers", {}),
            "started_at": self.runner.started_at.isoformat(timespec="seconds"),
            "finished_at": self.finished_at.isoformat(timespec="seconds"),
            "host": HostProvenance().summary(),
            "counts": self.counts(),
            "results": [outcome.as_dict() for outcome in self.outcomes],
        }

    def write(self) -> None:
        output = self.runner.output
        output.mkdir(parents=True, exist_ok=True)
        for frontend in self.runner.frontends:
            shutil.rmtree(output / frontend, ignore_errors=True)
        for outcome in self.outcomes:
            stem = output / outcome.frontend / outcome.log_name
            stem.parent.mkdir(parents=True, exist_ok=True)
            if outcome.result is not None:
                stem.with_name(f"{stem.name}.stdout").write_bytes(outcome.result.stdout)
                stem.with_name(f"{stem.name}.stderr").write_bytes(outcome.result.stderr)
            stem.with_name(f"{stem.name}.json").write_text(
                json.dumps(outcome.as_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        summary = self.summary()
        (output / self.SUMMARY).write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.write_junit(output / self.JUNIT)

    def write_junit(self, path: Path) -> None:
        label = self.runner.row.label
        suite = ElementTree.Element(
            "testsuite",
            name=f"target-runner {label}",
            tests=str(len(self.outcomes)),
            failures=str(sum(outcome.status == "failed" for outcome in self.outcomes)),
            skipped=str(sum(outcome.status in ("restricted", "missing") for outcome in self.outcomes)),
            timestamp=self.finished_at.isoformat(timespec="seconds"),
        )
        for outcome in self.outcomes:
            case = ElementTree.SubElement(
                suite,
                "testcase",
                classname=f"tests.harness.runner.{label}",
                name=f"{outcome.frontend}-{outcome.program}",
                time=f"{outcome.duration_s:.3f}",
            )
            if outcome.status == "failed":
                failure = ElementTree.SubElement(case, "failure", message=f"{outcome.phase}: {outcome.reason}")
                failure.text = outcome.reason
            elif outcome.status in ("restricted", "missing"):
                ElementTree.SubElement(case, "skipped", message=f"{outcome.status}: {outcome.reason} [{outcome.cites}]")
        ElementTree.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)

    def lines(self) -> list[str]:
        where = self.runner.executor_name if self.mode == "execute" else "compile-only"
        lines = [f"target-runner {self.runner.row.label} ({where}) -> {self.runner.output}"]
        for frontend, counts in self.counts().items():
            lines.append(f"  {frontend}: " + ", ".join(f"{counts[status]} {status}" for status in STATUSES))
        for outcome in self.outcomes:
            if outcome.status == "failed":
                reason = (outcome.reason or "").splitlines() or [""]
                first = next((line for line in reason if "error" in line), reason[0])
                lines.append(f"  FAILED {outcome.frontend} {outcome.program} [{outcome.phase}]: {first.strip()[:300]}")
        return lines


class TargetRunnerCommand:
    """The command line: ``python -m tests.harness.runner``."""

    @staticmethod
    def parser() -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(prog="python -m tests.harness.runner", description=__doc__.split("\n\n")[0])
        parser.add_argument("--target", help="the targets.toml label to build for (default: the bundle's)")
        parser.add_argument("--frontend", choices=(*FRONTENDS, "both"), default="both")
        parser.add_argument("--executor", default=LocalExecutor.NAME, help="local, a capability name, or module:Class")
        parser.add_argument("--executor-option", action="append", default=[], metavar="NAME=VALUE")
        parser.add_argument("--compile-only", action="store_true", help="build the bundle without executing it")
        parser.add_argument("--bundle", type=Path, help="where to write the bundle (default: <output>/bundle)")
        parser.add_argument("--execute-bundle", type=Path, help="admit and run a bundle built earlier")
        parser.add_argument("--output", type=Path, help="the run directory (default: build/target-runs/<label>)")
        parser.add_argument("--btrcc", type=Path, help="the self-hosted compiler (default: $BTRC_TEST_BTRCC)")
        parser.add_argument("--jobs", type=int, default=1, help="programs built at once (execution is serial)")
        parser.add_argument("--program", action="append", default=[], metavar="GLOB", help="corpus paths to select")
        parser.add_argument("--cflags", help=f"flags for every generated unit (default: {' '.join(STRICT_CFLAGS)})")
        parser.add_argument("--list-executors", action="store_true", help="print the discoverable executor names")
        return parser

    @classmethod
    def main(cls, argv: Sequence[str] | None = None) -> int:
        parser = cls.parser()
        arguments = parser.parse_args(argv)
        registry = ExecutorRegistry()
        if arguments.list_executors:
            for name in registry.names():
                print(f"{name}\t{registry.spec(name)}")
            return 0
        if arguments.execute_bundle and (arguments.compile_only or arguments.bundle):
            parser.error("--execute-bundle runs an existing bundle; it takes neither --compile-only nor --bundle")
        label = arguments.target
        if arguments.execute_bundle:
            bundle_label = TargetBundle.load(arguments.execute_bundle).label
            if label not in (None, bundle_label):
                parser.error(f"the bundle was built for {bundle_label}, not {label}")
            label = bundle_label
        if label is None:
            parser.error("--target is required")
        options = {}
        for option in arguments.executor_option:
            name, separator, value = option.partition("=")
            if not separator or not name:
                parser.error(f"--executor-option takes NAME=VALUE, not {option!r}")
            options[name] = value
        btrcc = arguments.btrcc or (Path(os.environ["BTRC_TEST_BTRCC"]) if os.environ.get("BTRC_TEST_BTRCC") else None)
        frontends = FRONTENDS if arguments.frontend == "both" else (arguments.frontend,)
        try:
            runner = TargetCorpusRunner(
                label,
                frontends,
                output=arguments.output,
                bundle=arguments.bundle,
                btrcc=btrcc.resolve() if btrcc else None,
                jobs=arguments.jobs,
                programs=arguments.program,
                cflags=shlex.split(arguments.cflags) if arguments.cflags is not None else STRICT_CFLAGS,
                executor=arguments.executor,
                executor_options=options,
                registry=registry,
            )
            report = runner.run(compile_only=arguments.compile_only, execute_bundle=arguments.execute_bundle)
        except (ValueError, LookupError, NativePlanError, ExecutorProtocolError) as error:
            print(f"target-runner: {error}", file=sys.stderr)
            return 2
        print("\n".join(report.lines()))
        return 1 if report.failed else 0


# ---------------------------------------------------------------------------
# Shared transpilation and unified host pytest corpus runner
# ---------------------------------------------------------------------------


class CorpusTranspiler:
    """Shared reference and self-hosted transpilation for host and cross-target corpus runs."""

    @staticmethod
    def reference(
        compiler: Compiler,
        btrc_path: str | Path,
        options: CompilerOptions,
        *,
        native_directory: str | Path | None = None,
        lock: threading.Lock | None = None,
    ) -> tuple[str | NativeCorpusBuild, list[str]]:
        path_str = str(btrc_path)
        source_text = Path(path_str).read_text(encoding="utf-8")
        if lock is not None:
            with lock:
                result = compiler.compile(source_text, path_str, options)
        else:
            result = compiler.compile(source_text, path_str, options)
        if result.failure is not None:
            raise BuildFailure("transpile", f"compile failed: {result.failure.kind.value}: {result.failure.message}")
        if result.analyzed is not None and result.analyzed.errors:
            raise BuildFailure("transpile", f"analyzer errors: {result.analyzed.errors}")
        if result.c_source is None:
            raise BuildFailure("transpile", "the compiler emitted no C")
        output = (
            result.c_source
            if native_directory is None
            else NativeCorpusBuild.from_result(result, Path(native_directory))
        )
        return output, python_warnings(result, path_str)

    @staticmethod
    def selfhost(
        btrcc: str | Path,
        btrc_path: str | Path,
        *,
        native_directory: str | Path | None = None,
        target: str | None = None,
        no_cache: bool = False,
        timeout: float | None = None,
        gpu_target: str | None = None,
    ) -> tuple[str | NativeCorpusBuild, list[str]]:
        artifact = None
        command: list[str] = [str(btrcc)]
        if no_cache:
            command.append("--no-cache")
        if target is not None:
            command.extend(["--target", target])
        if gpu_target is not None and gpu_target != "auto":
            command.extend(["--gpu-target", gpu_target])
        command.append(str(btrc_path))
        if native_directory is not None:
            directory = Path(native_directory)
            directory.mkdir(parents=True, exist_ok=True)
            artifact = NativeCorpusBuild(directory / "program.c", directory / "program.json", (str(btrcc),))
            command.extend(["-o", str(artifact.primary), "--emit-link-plan", str(artifact.plan)])
        try:
            completed = subprocess.run(
                command,
                cwd=REPO,
                capture_output=True,
                timeout=BTRC_TRANSPILE_TIMEOUT if timeout is None else timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise BuildFailure("transpile", f"btrcc did not finish: {error}") from error
        diagnostics = completed.stderr.decode("utf-8", errors="replace")
        if completed.returncode != 0 or (artifact is not None and not artifact.primary.is_file()):
            raise BuildFailure("transpile", f"btrcc exited {completed.returncode}: {diagnostics[:4000]}")
        # Decode the emitted bytes without universal newline translation.
        output = (
            artifact
            if artifact is not None and artifact.required()
            else (artifact.primary.read_bytes() if artifact is not None else completed.stdout).decode("utf-8")
        )
        if not output:
            raise BuildFailure("transpile", "btrcc emitted no C")
        return output, selfhost_warnings(diagnostics)


# Compiler and flags configurable via environment; the compiler defaults to
# default_c_compiler() from tests/harness/toolchains.py.
BTRC_CC = configured_c_compiler()
BTRC_CFLAGS = shlex.split(os.environ.get("BTRC_CFLAGS", "-std=c11 -pedantic"))

_PYTHON_COMPILER = Compiler()

# Module-unit mode compiles every corpus program as one C unit per source
# compilation group (each stdlib module is its own group), linked together.
MODULE_UNITS = os.environ.get("BTRC_TEST_MODULE_UNITS") == "1"

# Generated C does not depend on the C compiler or its flags, so gates that
# differ only in those (the strict-C11 cells) share it: BTRC_TEST_CORPUS_C
# names the directory, and without it every run transpiles for itself.
CORPUS_C = CorpusCCache.configured()

# `make coverage` asks every reference-compiler program which BTRC lines it ran.
LINE_COVERAGE = LineCoverage.configured()

# The corpus limits are the shared test-process limits; the names stay here
# because test modules and the runner's own tests patch them on this module.
BTRC_TRANSPILE_TIMEOUT = TRANSPILE_TIMEOUT
BTRC_RUN_TIMEOUT = RUN_TIMEOUT


def runnable_gpu_target(operating_system: str | None = None) -> str:
    """Shader payloads for tests that let the host choose a compute device.

    Linux and Windows hosts may open CUDA at run time (for example through
    ``GPUDevice.openForCompute()``), while ``--gpu-target auto`` embeds only
    the platform's own targets. Embed PTX alongside SPIR-V on Linux, and
    DXBC (Direct3D 12, Windows' default backend), SPIR-V and PTX on Windows;
    leave other targets on ``auto`` so Metal-only hosts and C-output parity
    stay unchanged.
    """
    if operating_system is None:
        operating_system = {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")
    if operating_system == "linux":
        return "spirv,ptx"
    if operating_system == "windows":
        return "dxbc,spirv,ptx"
    return "auto"


def _python_options(gpu_target: str = "auto") -> CompilerOptions:
    """How the corpus asks the reference compiler for C: with line directives when lines are being counted."""

    return CompilerOptions(
        map_stdlib_positions=True,
        use_cache=False,
        debug=LINE_COVERAGE is not None,
        gpu_target=gpu_target,
    )


def get_btrc_test_files():
    """Recursively find every runnable program in the shared language corpus."""
    return language_test_files(BTRC_TEST_DIR)


def _require_test_capabilities(btrc_path):
    """Skip corpus cases whose explicitly declared host facility is absent."""
    required = declared_capabilities(btrc_path)
    if "loopback-listener" in required:
        if error := loopback_listener_error():
            pytest.skip(error)
    for capability in sorted(required & TARGET_CAPABILITIES):
        if error := target_capability_error(capability):
            pytest.skip(error)


def _transpile_python(btrc_path, btrc_file):
    """Transpile a .btrc file to C through the reference compiler's public API."""
    return _transpile_python_with_warnings(btrc_path, btrc_file)[0]


def _transpile_python_with_warnings(btrc_path, btrc_file, native_directory=None, *, gpu_target="auto"):
    """The reference compiler's C for a .btrc file, and its sorted warning lines."""
    try:
        return CorpusTranspiler.reference(
            _PYTHON_COMPILER,
            btrc_path,
            _python_options(gpu_target=gpu_target),
            native_directory=native_directory,
        )
    except BuildFailure as failure:
        raise AssertionError(f"{btrc_file}: {failure}") from failure


def _transpile_python_module_units(btrc_path, directory, *, gpu_target="auto"):
    """Transpile through the public compiler API into module units, with the sorted warning lines."""
    with open(btrc_path) as f:
        source = f.read()
    prefix = os.path.join(directory, "program")
    options = CompilerOptions(
        map_stdlib_positions=True,
        use_cache=False,
        units_prefix=prefix,
        module_units=True,
        gpu_target=gpu_target,
    )
    result = _PYTHON_COMPILER.compile(source, btrc_path, options)
    assert result.failure is None, f"module-unit compile failed: {result.failure}"
    artifact = NativeCorpusBuild.from_result(result, Path(directory))
    return (
        artifact if isinstance(artifact, NativeCorpusBuild) else (result.c_source, *result.c_units)
    ), python_warnings(result, btrc_path)


def _transpile_btrc(btrcc, btrc_path):
    """Transpile a .btrc file to C by running the self-hosted compiler binary."""
    return _transpile_btrc_with_warnings(btrcc, btrc_path)[0]


def _transpile_btrc_with_warnings(btrcc, btrc_path, native_directory=None, *, gpu_target=None):
    """btrcc's C for a .btrc file, and its sorted warning lines.

    btrcc composes the stdlib + resolves includes itself (default mode) and
    writes the C to stdout. The shared fixture supplies an explicit runtime data
    root; the repository cwd keeps test paths and diagnostics deterministic.
    """
    try:
        return CorpusTranspiler.selfhost(
            btrcc,
            btrc_path,
            native_directory=native_directory,
            gpu_target=gpu_target,
        )
    except BuildFailure as failure:
        raise AssertionError(f"btrcc failed to transpile: {failure}") from failure


def _transpile_btrc_module_units(btrcc, btrc_path, directory, *, gpu_target=None):
    """Transpile with the self-hosted compiler into module units."""
    primary = os.path.join(directory, "program.c")
    plan = os.path.join(directory, "program.json")
    gpu_flags = ["--gpu-target", gpu_target] if gpu_target is not None and gpu_target != "auto" else []
    r = subprocess.run(
        [
            btrcc,
            "--no-cache",
            *gpu_flags,
            btrc_path,
            "-o",
            primary,
            "--emit-units",
            os.path.join(directory, "program"),
            "--module-units",
            # Forked workers, but few: the corpus already runs in parallel.
            "--jobs",
            "2",
            "--emit-link-plan",
            plan,
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert r.returncode == 0, f"btrcc failed to transpile module units:\nstderr: {r.stderr[:2000]}"
    with open(plan) as plan_file:
        units = json.load(plan_file).get("emitted-units", [])
    texts = []
    for path in (primary, *units):
        with open(path) as unit_file:
            texts.append(unit_file.read())
    artifact = NativeCorpusBuild(Path(primary), Path(plan), (str(btrcc),))
    return (artifact if artifact.required() else tuple(texts)), selfhost_warnings(r.stderr)


def _gcc_flags(c_source, c_path, bin_path, *, native=False):
    """Build the emitted-C command, including any separately compiled runtime
    object the emitted C retains. A native build takes only the C flags: its
    link plan supplies the rest."""
    runtime_objects = RuntimeObjects.selected([c_source])
    host = {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")
    # Counting lines takes an unoptimised, instrumented build, whatever the gate's own flags ask for.
    c_flags = [*BTRC_CFLAGS, *(LineCoverage.FLAGS if LINE_COVERAGE is not None else ())]
    if native:
        return [*c_flags], [*c_flags]
    gcc_flags = [
        *BTRC_CC,
        *c_flags,
        c_path,
        *(str(source) for source in RuntimeObjects.sources(runtime_objects)),
        "-o",
        bin_path,
        "-lm",
        *RuntimeObjects.library_flags(runtime_objects, host),
    ]
    if "pthread.h" in c_source:
        gcc_flags.append("-lpthread")
    return gcc_flags


def _compile_run_check(c_source, btrc_path, btrc_file):
    """Compile emitted C, run it, assert PASS + exit 0, and match the golden.

    `c_source` is one translation unit, or a tuple whose first unit is the
    primary and whose others are linked with it."""
    native = c_source if isinstance(c_source, NativeCorpusBuild) else None
    units = native.sources() if native is not None else (c_source if isinstance(c_source, tuple) else (c_source,))
    c_source = "\n".join(units)
    with tempfile.NamedTemporaryFile(suffix=".c", delete=False, mode="w") as f:
        f.write(units[0])
        c_path = f.name
    unit_paths = []
    for index, unit in enumerate(units[1:], start=1):
        unit_paths.append(f"{c_path}.unit-{index}.c")
        with open(unit_paths[-1], "w") as unit_file:
            unit_file.write(unit)
    bin_path = c_path.removesuffix(".c")
    try:
        gcc_flags = _gcc_flags(c_source, c_path, bin_path)
        if unit_paths:
            gcc_flags[gcc_flags.index(c_path) + 1 : gcc_flags.index(c_path) + 1] = unit_paths
        # A native plan's objects are gone once it is linked: counting lines keeps gcov's notes, and has the
        # program write its data beside them.
        native_lines = native.primary.parent / "gcov" if native is not None and LINE_COVERAGE is not None else None
        if native is not None:
            compile_flags, link_flags = _gcc_flags(c_source, c_path, bin_path, native=True)
            native.build(
                Path(bin_path),
                cc=BTRC_CC,
                compile_flags=compile_flags,
                link_flags=link_flags,
                runner=LineCoverage.keeping_notes(native_lines, NativeCorpusBuild.run_tool) if native_lines else None,
            )
        else:
            compile_result = subprocess.run(gcc_flags, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT)
            assert compile_result.returncode == 0, (
                f"gcc failed:\nstdout: {compile_result.stdout}\nstderr: {compile_result.stderr}"
            )
        _require_test_capabilities(btrc_path)
        run_result = subprocess.run(
            [bin_path],
            capture_output=True,
            text=True,
            timeout=BTRC_RUN_TIMEOUT,
            env={**os.environ, "GCOV_PREFIX": str(native_lines)} if native_lines else None,
        )
        if LINE_COVERAGE is not None and not LINE_COVERAGE.record(
            Path(bin_path), *((native_lines,) if native_lines else ())
        ):
            LINE_COVERAGE.unrecorded(btrc_file)  # it ended without exiting, so gcov wrote nothing
        if reason := program_skip_reason(run_result.returncode, run_result.stdout, run_result.stderr):
            pytest.skip(reason)
        assert run_result.returncode == 0, (
            f"Program exited with {run_result.returncode}:\nstdout: {run_result.stdout}\nstderr: {run_result.stderr}"
        )
        golden_path = GoldenExpectation.path(btrc_path, ".stdout")
        assert golden_path.is_file(), f"Runnable corpus case is missing its stdout golden: {golden_path}"
        golden = GoldenExpectation.for_source(btrc_path)
        reason = golden.output_mismatch(run_result.stdout, run_result.stderr)
        assert reason is None, f"{btrc_file}: {reason}\nstdout: {run_result.stdout}\nstderr: {run_result.stderr}"
    finally:
        for p in [c_path, bin_path, *unit_paths]:
            if os.path.exists(p):
                os.unlink(p)


def _corpus_c(compiler, btrc_file, request, tmp_path):
    """One program's generated C and warning lines through `compiler`.

    A single translation unit comes from the shared generation when
    BTRC_TEST_CORPUS_C names one that holds it, and is kept there otherwise.
    """
    btrc_path = os.path.join(BTRC_TEST_DIR, btrc_file)
    btrcc = request.getfixturevalue("btrcc_bin") if compiler == "btrc" else None
    shared = None if MODULE_UNITS else CORPUS_C
    if shared is not None:
        kept = shared.load(compiler, btrc_file, btrcc)
        if kept is not None:
            return kept
    gpu_target = runnable_gpu_target()
    if compiler == "python" and MODULE_UNITS:
        c_source, warnings = _transpile_python_module_units(btrc_path, str(tmp_path), gpu_target=gpu_target)
    elif compiler == "python":
        c_source, warnings = _transpile_python_with_warnings(btrc_path, btrc_file, tmp_path, gpu_target=gpu_target)
    elif MODULE_UNITS:
        c_source, warnings = _transpile_btrc_module_units(btrcc, btrc_path, str(tmp_path), gpu_target=gpu_target)
    else:
        c_source, warnings = _transpile_btrc_with_warnings(btrcc, btrc_path, tmp_path, gpu_target=gpu_target)
    if shared is not None and isinstance(c_source, str):
        shared.store(compiler, btrc_file, c_source, warnings, btrcc)
    return c_source, warnings


if pytest is not None:

    @pytest.mark.parametrize("btrc_file", get_btrc_test_files())
    def test_btrc_file(compiler, btrc_file, request, tmp_path):
        """Run one language test through the selected compiler."""
        btrc_path = os.path.join(BTRC_TEST_DIR, btrc_file)
        c_source, warnings = _corpus_c(compiler, btrc_file, request, tmp_path)
        assert warnings == expected_warnings(btrc_path), f"{compiler} warnings differ from the program's warning golden"
        _compile_run_check(c_source, btrc_path, btrc_file)


# ---------------------------------------------------------------------------
# Golden regeneration
# ---------------------------------------------------------------------------


class GoldenGenerator:
    """Writes the goldens for corpus programs that pass under the runner's build."""

    def __init__(self, corpus: str | Path = CORPUS) -> None:
        self.corpus = os.path.abspath(str(corpus))

    def generate(self, selected: list[str]) -> int:
        cases = selected or get_btrc_test_files()
        written = skipped = failed = 0
        for relative in cases:
            try:
                self.generate_one(relative)
            except BaseException as error:
                if pytest is not None and isinstance(error, pytest.skip.Exception):
                    print(f"  SKIP {relative}: {error.msg}")
                    skipped += 1
                    continue
                if isinstance(error, Exception):
                    print(f"  FAIL {relative}: {error}")
                    failed += 1
                    continue
                raise
            else:
                print(f"  OK   {relative}")
                written += 1
        print(f"\nGenerated {written} golden files ({skipped} skipped, {failed} failed)")
        return 1 if failed else 0

    def generate_one(self, relative: str) -> None:
        btrc_path = os.path.join(self.corpus, relative)
        c_source, warnings = _transpile_python_with_warnings(btrc_path, relative, gpu_target=runnable_gpu_target())
        with tempfile.TemporaryDirectory(prefix="btrc-golden-") as directory:
            c_path = os.path.join(directory, "program.c")
            binary = os.path.join(directory, "program")
            with open(c_path, "w") as c_file:
                c_file.write(c_source)
            built = subprocess.run(
                _gcc_flags(c_source, c_path, binary),
                capture_output=True,
                text=True,
                timeout=C_COMPILE_TIMEOUT,
            )
            if built.returncode != 0:
                raise RuntimeError(f"C compile failed:\n{built.stderr[:2000]}")
            _require_test_capabilities(btrc_path)
            ran = subprocess.run([binary], capture_output=True, text=True, timeout=BTRC_RUN_TIMEOUT)
        if ran.returncode != 0:
            raise RuntimeError(f"program exited with {ran.returncode}:\n{ran.stderr[:2000]}")
        if PASS_MARKER not in ran.stdout:
            raise RuntimeError("program did not print PASS")
        expected = os.path.join(os.path.dirname(btrc_path), "expected")
        stem = os.path.join(expected, os.path.basename(relative).removesuffix(".btrc"))
        os.makedirs(expected, exist_ok=True)
        with open(stem + ".stdout", "w") as golden:
            golden.write(ran.stdout)
        if ran.stderr:
            with open(stem + ".stderr", "w") as golden:
                golden.write(ran.stderr)
        elif os.path.exists(stem + ".stderr"):
            os.unlink(stem + ".stderr")
        if warnings:
            with open(stem + ".warnings", "w") as golden:
                golden.write("".join(line + "\n" for line in warnings))
        elif os.path.exists(stem + ".warnings"):
            os.unlink(stem + ".warnings")


# ---------------------------------------------------------------------------
# Whole-program C output parity survey
# ---------------------------------------------------------------------------

IDENTICAL_MANIFEST = REPO / "tests" / "fixtures" / "c_output_parity" / "identical.txt"
CHECKOUT_TOKEN = "<checkout>"
UNITS_TOKEN = "<units>"

# A compiler-generated temporary: `__btrc_<role>_<counter>`.
_TEMPORARY = re.compile(r"\b__btrc_[A-Za-z_]*?_\d+\b")
_FUNCTION_POINTER_TYPEDEF = re.compile(r"^typedef\b.*\(\s*\*")
# Lines only the pre-authored runtime assets emit at file scope: their
# comments, their preprocessor conditionals, and their `__btrc_` definitions.
_RUNTIME_LINE = re.compile(r"^(/\*| \*|#(if|elif|else|endif|define|undef)\b|static\b.*\b__btrc_\w+\s*[(=;\[])")
_BLANK_RUNS = re.compile(r"\n{3,}")


@functools.cache
def _runtime_helper_texts() -> tuple[str, ...]:
    from src.compiler.python.runtime.generated import RUNTIME_HELPER_ROWS

    # Longest first, so a helper that contains another is removed whole.
    return tuple(sorted({row.c_source for row in RUNTIME_HELPER_ROWS if row.c_source}, key=len, reverse=True))


@dataclass(frozen=True)
class ParityResult:
    """One program's comparison: identical, a classified difference, or a failure."""

    program: str
    category: str
    python_line: str = ""
    btrcc_line: str = ""
    line_number: int = 0
    user_identical: bool = False

    @property
    def identical(self) -> bool:
        return self.category == "identical"


class COutputParitySurvey:
    """Transpiles corpus programs through both compilers and compares the C."""

    def __init__(self, btrcc: Path, *, timeout: float = 300.0) -> None:
        self.btrcc = Path(btrcc)
        self.timeout = timeout
        self._compiler = None

    @staticmethod
    def corpus_programs() -> list[str]:
        return [Path(program).as_posix() for program in language_test_files(TEST_DIRECTORY)]

    @staticmethod
    def manifest_programs() -> list[str]:
        lines = IDENTICAL_MANIFEST.read_text(encoding="utf-8").splitlines()
        return [line.strip() for line in lines if line.strip() and not line.startswith("#")]

    @staticmethod
    def normalize(c_source: str) -> str:
        return c_source.replace(str(REPO), CHECKOUT_TOKEN)

    def python_c(self, program: str) -> str:
        if self._compiler is None:
            self._compiler = Compiler()
        try:
            source, _ = CorpusTranspiler.reference(
                self._compiler,
                TEST_DIRECTORY / program,
                CompilerOptions(map_stdlib_positions=True, use_cache=False),
            )
        except BuildFailure as error:
            raise RuntimeError(f"python: {error}") from error
        assert isinstance(source, str)
        return source

    def btrcc_c(self, program: str) -> str:
        try:
            source, _ = CorpusTranspiler.selfhost(self.btrcc, TEST_DIRECTORY / program, timeout=self.timeout)
        except BuildFailure as error:
            raise RuntimeError(f"btrcc: {error}") from error
        assert isinstance(source, str)
        return source

    def compare(self, program: str) -> ParityResult:
        try:
            python_source = self.python_c(program)
            btrcc_source = self.btrcc_c(program)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            return ParityResult(program, "failure", python_line=str(error))
        return self.classify(program, python_source, btrcc_source)

    @staticmethod
    def user_declarations(c_source: str) -> str:
        """The translation unit without the runtime catalog's helper definitions."""
        for helper in _runtime_helper_texts():
            c_source = c_source.replace(helper, "")
        return _BLANK_RUNS.sub("\n\n", c_source)

    def module_units(self, program: str, command: list[str]) -> dict[str, str]:
        """Build one program as module units; return each unit's normalized text."""
        with tempfile.TemporaryDirectory(prefix="btrc-units-") as scratch:
            output = Path(scratch) / "out"
            output.mkdir()
            completed = subprocess.run(
                [
                    *command,
                    str(TEST_DIRECTORY / program),
                    "-o",
                    str(output / "program.c"),
                    "--emit-units",
                    str(output / "program"),
                    "--module-units",
                    "--jobs",
                    "1",
                ],
                cwd=REPO,
                env={**os.environ, "BTRC_CACHE_DIR": str(Path(scratch).resolve() / "cache")},
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
            if completed.returncode != 0:
                raise RuntimeError(f"{command[-1]}: {completed.stderr[:500]}")
            return {
                path.name: self.normalize(path.read_text(encoding="utf-8")).replace(str(output), UNITS_TOKEN)
                for path in sorted(output.glob("program*.c"))
            }

    def compare_units(self, program: str) -> tuple[int, int]:
        """Identical and total module units of one program, failures counting as different."""
        try:
            python_units = self.module_units(program, [sys.executable, "-m", "src.compiler.python.main"])
            btrcc_units = self.module_units(program, [str(self.btrcc)])
        except RuntimeError, subprocess.TimeoutExpired:
            return 0, 1
        names = sorted(set(python_units) | set(btrcc_units))
        identical = sum(1 for name in names if python_units.get(name) == btrcc_units.get(name))
        return identical, len(names)

    @classmethod
    def classify(cls, program: str, python_source: str, btrcc_source: str) -> ParityResult:
        if python_source == btrcc_source:
            return ParityResult(program, "identical", user_identical=True)
        user_identical = cls.user_declarations(python_source) == cls.user_declarations(btrcc_source)
        python_lines = python_source.split("\n")
        btrcc_lines = btrcc_source.split("\n")
        index = 0
        while index < min(len(python_lines), len(btrcc_lines)) and python_lines[index] == btrcc_lines[index]:
            index += 1
        python_line = python_lines[index] if index < len(python_lines) else "<end>"
        btrcc_line = btrcc_lines[index] if index < len(btrcc_lines) else "<end>"
        return ParityResult(
            program,
            cls.category(python_line, btrcc_line),
            python_line=python_line,
            btrcc_line=btrcc_line,
            line_number=index + 1,
            user_identical=user_identical,
        )

    @staticmethod
    def category(python_line: str, btrcc_line: str) -> str:
        pair = (python_line, btrcc_line)
        if any(line.startswith("#include") for line in pair):
            return "include"
        if any(line.startswith("#line") for line in pair):
            return "line-marker"
        if any(_RUNTIME_LINE.match(line) for line in pair):
            return "runtime-helper"
        if any(_FUNCTION_POINTER_TYPEDEF.match(line) for line in pair):
            return "function-pointer-typedef"
        if _TEMPORARY.search(python_line) or _TEMPORARY.search(btrcc_line):
            if _TEMPORARY.sub("__btrc_T", python_line) == _TEMPORARY.sub("__btrc_T", btrcc_line):
                return "temporary-name"
            return "temporary-lowering"
        if any(line.startswith(("typedef", "struct")) for line in pair):
            return "type-declaration"
        if any(line.startswith(("static", "void", "int")) and line.endswith(";") for line in pair):
            return "prototype"
        return "other"


class COutputParityCommand:
    """``survey``: measure the corpus, optionally recording the identical set."""

    # One survey per worker process, so each keeps its Python compiler warm.
    _worker_surveys: ClassVar[dict[str, COutputParitySurvey]] = {}

    @classmethod
    def compare_in_worker(cls, arguments: tuple[str, str]) -> ParityResult:
        btrcc, program = arguments
        survey = cls._worker_surveys.setdefault(btrcc, COutputParitySurvey(Path(btrcc)))
        return survey.compare(program)

    @classmethod
    def compare_units_in_worker(cls, arguments: tuple[str, str]) -> tuple[int, int]:
        btrcc, program = arguments
        survey = cls._worker_surveys.setdefault(btrcc, COutputParitySurvey(Path(btrcc)))
        return survey.compare_units(program)

    def run(self, argv: list[str]) -> int:
        parser = argparse.ArgumentParser(prog="python3 -m tests.harness.runner parity")
        parser.add_argument("operation", choices=["survey"])
        parser.add_argument("--btrcc", required=True, type=Path)
        parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
        parser.add_argument("--filter", default="", help="only programs whose path contains this text")
        parser.add_argument("--details", type=Path, help="write every difference to this file")
        parser.add_argument("--write-manifest", action="store_true")
        parser.add_argument("--module-units", action="store_true", help="also compare every emitted module unit")
        arguments = parser.parse_args(argv)
        os.environ.setdefault("BTRC_HOME", str(REPO / "src"))
        programs = [program for program in COutputParitySurvey.corpus_programs() if arguments.filter in program]
        btrcc = str(arguments.btrcc.resolve())
        with ProcessPoolExecutor(max_workers=max(1, arguments.jobs)) as pool:
            results = list(
                pool.map(
                    COutputParityCommand.compare_in_worker, [(btrcc, program) for program in programs], chunksize=4
                )
            )
        histogram = Counter(result.category for result in results)
        identical = sorted(result.program for result in results if result.identical)
        print(f"byte-identical: {len(identical)} of {len(results)}")
        print(f"user declarations identical: {sum(result.user_identical for result in results)} of {len(results)}")
        for category, count in histogram.most_common():
            print(f"  {category:28} {count}")
        if arguments.module_units:
            with ProcessPoolExecutor(max_workers=max(1, arguments.jobs)) as pool:
                units = list(
                    pool.map(
                        COutputParityCommand.compare_units_in_worker,
                        [(btrcc, program) for program in programs],
                        chunksize=4,
                    )
                )
            identical_units = sum(identical for identical, _total in units)
            total_units = sum(total for _identical, total in units)
            whole = sum(1 for identical, total in units if identical == total)
            print(f"module units identical: {identical_units} of {total_units}")
            print(f"programs with every module unit identical: {whole} of {len(units)}")
        if arguments.details:
            with arguments.details.open("w", encoding="utf-8") as details:
                for result in sorted(results, key=lambda item: (item.category, item.program)):
                    if result.identical:
                        continue
                    details.write(f"[{result.category}] {result.program}:{result.line_number}\n")
                    details.write(f"  python: {result.python_line}\n  btrcc:  {result.btrcc_line}\n")
        if arguments.write_manifest:
            if arguments.filter:
                parser.error("--write-manifest measures the whole corpus; drop --filter")
            IDENTICAL_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
            header = (
                "# Corpus programs whose C is byte-identical through both compilers.\n"
                "# Regenerate: python3 -m tests.harness.runner parity survey --btrcc <btrcc> --write-manifest\n"
            )
            IDENTICAL_MANIFEST.write_text(header + "".join(f"{program}\n" for program in identical), encoding="utf-8")
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["coverage"]:
        return _coverage_main(raw[1:])
    if raw[:1] == ["parity"]:
        return COutputParityCommand().run(raw[1:])
    if raw[:1] == ["generate-expected"]:
        return GoldenGenerator().generate(raw[1:])
    if raw[:1] == ["target"]:
        return TargetRunnerCommand.main(raw[1:])
    return TargetRunnerCommand.main(raw)


if __name__ == "__main__":
    raise SystemExit(main())
