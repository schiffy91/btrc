"""Shared corpus discovery, diagnostics and runtime expectations."""

from __future__ import annotations

import hashlib
import io
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tests.harness.target_runner import CorpusProgram, ExecutionResult


_REPO_ROOT = Path(__file__).resolve().parents[2]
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
