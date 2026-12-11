"""The compiled formatter prints what the Python reference prints.

``src/devex/format`` is a port of ``src/devex/formatter``, and
``btrc-format`` is the compiled program. These tests run both over the same
input and fail on any byte that differs: exit status, standard output,
standard error and, in write mode, every file.

The corpus is every ``.btrc`` file under this repository's ``src`` and
``tests``. ``BTRC_FORMAT_PARITY_ROOTS`` adds more trees to it, separated like
``PATH``; each is read and never written.

The two disagree where the two compilers do. The compiled formatter reads a
source with the self-hosted compiler's parser, and the reference with the
Python one, so a source neither parses can be refused in different words,
and a few sources are refused by one parser only.
`test_the_known_differences_are_the_parsers` records those.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.devex.formatter import cli
from tests.harness.cache import REPO
from tests.unit.formatter.compiled import RUN_TIMEOUT, compiled_environment

SHARDS = 16
ROOTS_VARIABLE = "BTRC_FORMAT_PARITY_ROOTS"

Outcome = tuple[int, str, str]


def corpus_roots() -> list[Path]:
    extra = [Path(raw) for raw in os.environ.get(ROOTS_VARIABLE, "").split(os.pathsep) if raw]
    return [REPO / "src", REPO / "tests", *extra]


def corpus() -> list[tuple[int, Path]]:
    """Every source of every root as (root index, path below the root), in a fixed order."""

    found: list[tuple[int, Path]] = []
    for index, root in enumerate(corpus_roots()):
        for candidate in sorted(root.rglob("*.btrc")):
            relative = candidate.relative_to(root)
            if ".git" not in relative.parts and candidate.is_file():
                found.append((index, relative))
    return found


CORPUS = corpus()


def reference(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    cwd: Path,
    stdin: bytes = b"",
    columns: str = "80",
) -> Outcome:
    """The reference command line in this process, as a UTF-8 terminal 80 columns wide would see it."""

    monkeypatch.chdir(cwd)
    monkeypatch.setenv("COLUMNS", columns)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8", newline="\n"))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exit_:
            code = exit_.code if isinstance(exit_.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def compiled(binary: Path, argv: list[str], *, cwd: Path, stdin: bytes = b"", columns: str = "80") -> Outcome:
    result = subprocess.run(
        [str(binary), *argv],
        cwd=cwd,
        input=stdin,
        env=compiled_environment({"COLUMNS": columns}),
        capture_output=True,
        timeout=RUN_TIMEOUT,
    )
    return result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")


def test_the_corpus_is_this_repository() -> None:
    names = {relative.as_posix() for index, relative in CORPUS if index == 0}
    fixtures = {relative.as_posix() for index, relative in CORPUS if index == 1}

    assert "devex/format/Main.btrc" in names
    # The one file `make format-check` excludes: it is unformatted on purpose, so the diff is compared too.
    assert "unit/formatter/fixtures/ImportGroups.btrc" in fixtures


@pytest.mark.parametrize("shard", range(SHARDS))
def test_corpus_parity(shard: int, compiled_formatter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    roots = corpus_roots()
    snapshot, compiled_tree, reference_tree = tmp_path / "corpus", tmp_path / "compiled", tmp_path / "reference"
    names: list[str] = []
    for index, relative in CORPUS[shard::SHARDS]:
        name = (Path(str(index)) / relative).as_posix()
        for tree in (snapshot, compiled_tree):
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(roots[index] / relative, tree / name)
        names.append(name)
    assert names

    expected = reference(monkeypatch, ["check", "--diff", *names], cwd=snapshot)
    assert compiled(compiled_formatter, ["check", "--diff", *names], cwd=snapshot) == expected

    # Write mode: a file the reference does not name stays as it was, and one it names becomes what the reference
    # writes. The reference formats each file once more for this, so it runs on the files it named alone.
    reported = sorted(set(re.findall(r"^(.+?):\d+:\d+: BTRC-FMT00\d: ", expected[2], re.M)), key=names.index)
    written: Outcome = (0, "", "")
    if reported:
        for name in reported:
            (reference_tree / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(snapshot / name, reference_tree / name)
        written = reference(monkeypatch, ["write", *reported], cwd=reference_tree)
    assert compiled(compiled_formatter, ["write", *names], cwd=compiled_tree) == written
    for name in names:
        source = reference_tree if name in reported else snapshot
        assert (compiled_tree / name).read_bytes() == (source / name).read_bytes(), name


FORMATTED = "int main() { return 0; }\n"
UNFORMATTED = "class Demo {\n    public int value;\n\n\n    public int get( ) {\n        return self.value;\n    }\n}\n"
BROKEN = "class Broken {\n"


def command_line_tree(root: Path) -> None:
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "a.btrc").write_text(FORMATTED, encoding="utf-8")
    (root / "b.btrc").write_text(UNFORMATTED, encoding="utf-8")
    (root / "sub" / "c.btrc").write_text(UNFORMATTED, encoding="utf-8")
    (root / "sub" / "deep" / "d.btrc").write_text(FORMATTED, encoding="utf-8")
    (root / "sub" / "broken.btrc").write_text(BROKEN, encoding="utf-8")
    (root / "notes.txt").write_text("not a source\n", encoding="utf-8")
    (root / "badutf.btrc").write_bytes(b"int value = 1; // \xff\n")
    (root / "truncated.btrc").write_bytes(b"int value = 1; // \xe2\x82")
    (root / "nul.btrc").write_bytes(b"int value = 1;\n\x00\n")
    (root / "crlf.btrc").write_bytes(b"int main() {\r\n        return 0;\r\n}\r\n")
    (root / "unicode.btrc").write_text('string name() {\n    return "hé\u2028llo";   // café\n}\n', encoding="utf-8")
    os.symlink("b.btrc", root / "link.btrc")
    os.symlink("sub", root / "linked")
    os.symlink("missing.btrc", root / "dangling.btrc")


# Each case is a command line, or a command line and what standard input holds.
COMMAND_LINES: list[list[str] | tuple[list[str], bytes]] = [
    # Help and usage, which `test_help_is_laid_out_alike_at_every_width` repeats at other widths.
    [],
    ["-h"],
    ["--help"],
    ["--he"],
    ["check", "-h"],
    ["write", "--help"],
    ["check", "-hx", "a.btrc"],
    ["check", "--help=1"],
    ["check", "-h-x"],
    ["-h", "check"],
    ["check", "--bogus", "-h"],
    # The mode.
    ["bogus"],
    ["chec", "a.btrc"],
    ["-"],
    ["--nope"],
    ["--nope", "check", "a.btrc"],
    ["--", "check", "a.btrc"],
    ["check"],
    ["write"],
    # Paths, `--` and what is left over.
    ["check", "a.btrc"],
    ["check", "b.btrc"],
    ["check", "--diff", "b.btrc"],
    ["check", "a.btrc", "--diff", "b.btrc"],
    ["check", "a.btrc", "b.btrc", "--diff", "c", "d", "--nope"],
    ["check", "a.btrc", "--", "b.btrc"],
    ["check", "a.btrc", "--nope=1", "-z", "--", "x"],
    ["check", "--", "--diff"],
    ["check", "--"],
    ["check", "--", "-x"],
    ["check", "-x", "a.btrc"],
    ["check", "a.btrc", "-5"],
    ["check", "a b"],
    ["check", "-a b"],
    ["check", ""],
    ["check", "a.btrc", "check"],
    ["write", "--diff", "a.btrc"],
    # Abbreviations.
    ["check", "--d", "b.btrc"],
    ["write", "--d", "a.btrc"],
    ["check", "--single", "a.btrc"],
    ["check", "--no-single-line-d", "a.btrc"],
    ["check", "--no", "a.btrc"],
    ["check", "--no-group", "a.btrc"],
    ["check", "--blank-lines-between", "1", "a.btrc"],
    ["check", "--blank-lines-between-f", "1", "a.btrc"],
    ["check", "--opening", "next-line", "a.btrc"],
    ["check", "--j", "2", "a.btrc"],
    # Values.
    ["check", "--diff=1", "a.btrc"],
    ["check", "--group-imports=1", "a.btrc"],
    ["check", "--exclude"],
    ["check", "a.btrc", "--exclude"],
    ["check", "--indent-width", "--diff", "a.btrc"],
    ["check", "--indent-width", "--", "4", "a.btrc"],
    ["check", "--indent-width", " 8 ", "a.btrc"],
    ["check", "--indent-width", "1_0", "a.btrc"],
    ["check", "--indent-width", "1__0", "a.btrc"],
    ["check", "--indent-width", "+3", "a.btrc"],
    ["check", "--indent-width", "3.0", "a.btrc"],
    ["check", "--indent-width", "0", "a.btrc"],
    ["check", "--indent-width", "-5", "a.btrc"],
    ["check", "--indent-width=-5", "a.btrc"],
    ["check", "--indent-width=", "a.btrc"],
    ["check", "--line-width", "5", "--line-width", "x", "a.btrc"],
    ["check", "--blank-lines-between-functions=-1", "a.btrc"],
    ["check", "--indent-style", "wide", "a.btrc"],
    ["check", "--indent-style", "ta'bs", "a.btrc"],
    ["check", "--indent-style", "ta\"b's\n", "a.btrc"],
    ["check", "--indent-style=spaces", "--indent-style", "tabs", "b.btrc"],
    ["check", "--opening-paren", "own-line", "a.btrc"],
    ["check", "--multiline-closing-paren", "next-line", "a.btrc"],
    ["check", "--single-line-data", "--no-single-line-data", "a.btrc"],
    ["check", "--jobs", "0", "a.btrc"],
    ["check", "--jobs", "x", "a.btrc"],
    ["check", "--jobs", "3", "a.btrc", "b.btrc"],
    ["check", "--jobs=64", "--diff", "."],
    ["write", "--jobs"],
    # Every style option at once.
    [
        "check",
        "--diff",
        "--indent-style",
        "spaces",
        "--indent-width",
        "2",
        "--line-width",
        "60",
        "--no-single-line-signatures",
        "--no-single-line-conditions",
        "--no-single-line-statements",
        "--single-line-data",
        "--opening-paren",
        "next-line",
        "--multiline-closing-paren",
        "same-line",
        "--no-compact-trivial-functions",
        "--blank-lines-between-functions",
        "2",
        "--blank-lines-between-fields",
        "1",
        "--blank-lines-after-class-opening",
        "1",
        "--blank-lines-before-class-closing",
        "1",
        "--no-group-imports",
        "--blank-lines-between-import-groups",
        "2",
        "--blank-lines-within-import-groups",
        "1",
        "b.btrc",
        "sub",
    ],
    # Discovery and exclusions.
    ["check", "--diff", "."],
    ["check", "sub", "sub/deep", "sub/c.btrc"],
    ["check", "./a.btrc", ".//b.btrc", "a.btrc", "sub/../b.btrc"],
    ["check", "sub/", "sub//deep/"],
    ["check", "link.btrc"],
    ["check", "linked"],
    ["check", "dangling.btrc"],
    ["check", "notes.txt"],
    ["check", "nothere.btrc"],
    ["check", "a.btrc/"],
    ["check", "--exclude", "sub/c.btrc", "--exclude", "sub/broken.btrc", "sub"],
    ["check", "--exclude", "a.btrc", "a.btrc"],
    ["check", "--exclude", "zzz.btrc", "--exclude", "yyy.btrc", "a.btrc"],
    ["check", "--exclude=", "a.btrc"],
    ["check", "--exclude", "./b.btrc", "--exclude", "b.btrc", "a.btrc", "b.btrc"],
    # Sources that cannot be read or formatted.
    ["check", "badutf.btrc", "truncated.btrc", "nul.btrc", "sub/broken.btrc"],
    ["check", "--diff", "crlf.btrc", "unicode.btrc"],
    # Standard input.
    ["write", "-"],
    ["check", "-", "a.btrc"],
    ["check", "-", "--exclude", "x"],
    (["check", "-"], FORMATTED.encode()),
    (["check", "-"], b""),
    (["check", "--diff", "-"], UNFORMATTED.encode()),
    (["check", "--diff", "--indent-style", "spaces", "--indent-width", "2", "-"], UNFORMATTED.encode()),
    (["check", "--diff", "-"], b"int main() {\r\n  return 0;\r\n}\r\n"),
    (["check", "-"], b"int value = 1;\xff\n"),
    (["check", "-"], b"int value = 1;\n\x00"),
    (["check", "-"], "int café = 1;\n".encode()),
]


@pytest.mark.parametrize("case", range(len(COMMAND_LINES)))
def test_command_line_parity(
    case: int,
    compiled_formatter: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = COMMAND_LINES[case]
    argv, stdin = entry if isinstance(entry, tuple) else (entry, b"")
    command_line_tree(tmp_path)

    expected = reference(monkeypatch, argv, cwd=tmp_path, stdin=stdin)

    assert compiled(compiled_formatter, argv, cwd=tmp_path, stdin=stdin) == expected, argv


@pytest.mark.parametrize("columns", ["20", "40", "79", "120", "200"])
@pytest.mark.parametrize("argv", [["-h"], ["check", "-h"], ["write", "-h"], ["check"], ["check", "x", "--nope"]])
def test_help_is_laid_out_alike_at_every_width(
    argv: list[str],
    columns: str,
    compiled_formatter: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = reference(monkeypatch, argv, cwd=tmp_path, columns=columns)

    assert compiled(compiled_formatter, argv, cwd=tmp_path, columns=columns) == expected


def test_write_mode_parity_keeps_links_and_modes(
    compiled_formatter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trees = [tmp_path / "reference", tmp_path / "compiled"]
    for tree in trees:
        tree.mkdir()
        command_line_tree(tree)
        os.chmod(tree / "b.btrc", 0o640)
        os.chmod(tree / "sub" / "c.btrc", 0o755)

    expected = reference(monkeypatch, ["write", "."], cwd=trees[0])

    assert compiled(compiled_formatter, ["write", "."], cwd=trees[1]) == expected
    for path in sorted(trees[0].rglob("*")):
        twin = trees[1] / path.relative_to(trees[0])
        assert path.is_symlink() == twin.is_symlink(), path
        if path.is_symlink():
            assert os.readlink(path) == os.readlink(twin), path
        elif path.is_file():
            assert path.read_bytes() == twin.read_bytes(), path
            assert path.stat().st_mode == twin.stat().st_mode, path
    assert (trees[1] / "b.btrc").read_text(encoding="utf-8") != UNFORMATTED


def test_output_does_not_depend_on_the_worker_count(
    compiled_formatter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = (FORMATTED, UNFORMATTED, BROKEN, UNFORMATTED.replace("Demo", "Other"))
    for index in range(150):
        directory = tmp_path / f"package{index % 7}"
        directory.mkdir(exist_ok=True)
        # A broken source stays one line long: repeated, the two parsers refuse it in different words.
        copies = 1 if sources[index % 4] == BROKEN else 1 + index % 5
        (directory / f"Source{index:03d}.btrc").write_text(sources[index % 4] * copies, encoding="utf-8")

    expected = reference(monkeypatch, ["check", "--diff", "."], cwd=tmp_path)

    assert expected[0] == 2 and expected[1].count("--- ") >= 70 and expected[2].count("BTRC-FMT002") >= 30
    for jobs in ("1", "2", "3", "7", "16", "64"):
        assert compiled(compiled_formatter, ["check", "--diff", "--jobs", jobs, "."], cwd=tmp_path) == expected, jobs
    assert compiled(compiled_formatter, ["check", "--diff", "."], cwd=tmp_path) == expected


def test_a_large_tree_is_discovered_alike(
    compiled_formatter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past a few thousand entries the compiled formatter reads a tree in several processes."""

    tree = tmp_path / "tree"
    sources = 0
    for branch in range(12):
        for twig in range(10):
            directory = tree / f"branch{branch:02d}" / f"twig{twig}" / "leaf"
            directory.mkdir(parents=True)
            for index in range(60):
                (directory / f"note{index:02d}.txt").write_bytes(b"")
            for index in range(3):
                (directory / f"Source{index}.btrc").write_text(UNFORMATTED, encoding="utf-8")
                sources += 1
    hidden = tree / "branch03" / ".hidden"
    hidden.mkdir()
    (hidden / "Hidden.btrc").write_text(UNFORMATTED, encoding="utf-8")
    (tree / "branch04" / "Directory.btrc").mkdir()
    (tree / "branch04" / "Directory.btrc" / "Inside.btrc").write_text(UNFORMATTED, encoding="utf-8")
    (tree / "branch05" / ".btrc").write_text(UNFORMATTED, encoding="utf-8")
    os.symlink(tree / "branch00", tree / "branch06" / "linked")
    os.symlink(tree / "branch00" / "twig0" / "leaf" / "Source0.btrc", tree / "branch07" / "Linked.btrc")
    os.symlink("nowhere.btrc", tree / "branch08" / "Dangling.btrc")
    closed = tree / "branch09" / "closed"
    closed.mkdir()
    (closed / "Unseen.btrc").write_text(UNFORMATTED, encoding="utf-8")
    os.chmod(closed, 0)
    try:
        expected = reference(monkeypatch, ["check", "tree"], cwd=tmp_path)

        assert expected[0] == 1 and expected[2].count("BTRC-FMT001") >= sources + 3
        for jobs in ([], ["--jobs", "1"], ["--jobs", "3"], ["--jobs", "64"]):
            assert compiled(compiled_formatter, ["check", *jobs, "tree"], cwd=tmp_path) == expected, jobs
    finally:
        os.chmod(closed, 0o755)


# A source, what the reference says about it and what the compiled formatter says. Both exit with status 2
# unless the third text is empty, where the compiled formatter accepts the source.
KNOWN_DIFFERENCES = [
    # The same refusal at the same place in each parser's own words
    # (tests/unit/btrc/fixtures/c_compat_probe records the pair as "diagnostic wording").
    (
        "int main( {\n",
        "wording.btrc:2:1: BTRC-FMT002: Expected parameter name, got EOF '' at 2:1\n",
        "wording.btrc:2:1: BTRC-FMT002: Expected IDENT, got EOF '' at 2:1\n",
    ),
    (
        "int main() {\n\tint value = ;\n}\n",
        "wording.btrc:2:14: BTRC-FMT002: Unexpected token ';' in expression at 2:14\n",
        "wording.btrc:2:14: BTRC-FMT002: Expected expression, got SEMICOLON ';' at 2:14\n",
    ),
    # A rule one parser has and the other lacks: the self-hosted compiler takes a try block alone.
    (
        "void f() {\n\ttry { g(); }\n\th();\n}\n",
        "wording.btrc:3:2: BTRC-FMT002: Expected 'catch' or 'finally' after try block at 3:2\n",
        "",
    ),
]


@pytest.mark.parametrize("source, reference_error, compiled_error", KNOWN_DIFFERENCES)
def test_the_known_differences_are_the_parsers(
    source: str,
    reference_error: str,
    compiled_error: str,
    compiled_formatter: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "wording.btrc").write_text(source, encoding="utf-8")

    assert reference(monkeypatch, ["check", "wording.btrc"], cwd=tmp_path) == (2, "", reference_error)
    status = 2 if compiled_error else 0
    assert compiled(compiled_formatter, ["check", "wording.btrc"], cwd=tmp_path) == (status, "", compiled_error)
