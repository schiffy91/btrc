"""Official Unicode 17.0.0 UAX #29 + UAX #14 conformance tests for pure-BTRC Grapheme and LineBreak."""

from __future__ import annotations

import lzma
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]
FIXTURE = REPOSITORY / "tests/native/gui/text"


def _build_grapheme_cases(output: Path) -> Path:
    with (
        lzma.open(FIXTURE / "GraphemeBreakTest.txt.xz", "rt", encoding="utf-8") as official,
        output.open("wb") as records,
    ):
        records.write(b"\x00\x00\x01")
        count = 0
        for line in official:
            words = line.partition("#")[0].split()
            if not words:
                continue
            data = bytearray()
            boundaries = []
            for word in words:
                if word == "÷":
                    boundaries.append(len(data))
                elif word != "\N{MULTIPLICATION SIGN}":
                    data.extend(chr(int(word, 16)).encode())
            marks = bytearray(len(data) + 1)
            for at in boundaries:
                marks[at] = 1
            records.write(len(data).to_bytes(2, "big") + data + marks)
            count += 1
        assert count == 766
    return output


def _build_line_break_cases(output: Path) -> Path:
    mandatory = {0xA, 0xB, 0xC, 0xD, 0x85, 0x2028, 0x2029}
    with lzma.open(FIXTURE / "LineBreakTest.txt.xz", "rt", encoding="utf-8") as official, output.open("wb") as records:
        records.write(b"\x00\x00\x02")
        count = 0
        for line in official:
            words = line.partition("#")[0].split()
            if not words:
                continue
            data = bytearray()
            decisions = {}
            previous = None
            for word in words:
                if word == "÷":
                    decisions[len(data)] = 2 if previous in mandatory else 1
                elif word != "\N{MULTIPLICATION SIGN}":
                    previous = int(word, 16)
                    data.extend(chr(previous).encode())
            assert len(data) in decisions
            decisions[len(data)] = 2
            marks = bytearray(len(data) + 1)
            for at, decision in decisions.items():
                marks[at] = decision
            records.write(len(data).to_bytes(2, "big") + data + marks)
            count += 1
        assert count == 19338
    return output


PROGRAM_SOURCE = """\
import Library.Core.Bytes;
import Library.Core.Collections.Vector;
import Library.Core.Text.Grapheme;
import Library.Core.Text.LineBreak;
import Library.System.FileSystem;

int verifyGraphemes(string path) {
\tBytes raw = FileSystem.readBytes(path);
\tif (raw.length == 0) { return 1; }
\tint pos = 0;
\tint cases = 0;
\twhile (pos + 2 <= raw.length) {
\t\tint len = (raw.get(pos) << 8) | raw.get(pos + 1);
\t\tpos = pos + 2;
\t\tif (pos + len + len + 1 > raw.length) { return 2; }
\t\tBytes text = raw.slice(pos, pos + len);
\t\tpos = pos + len;
\t\tGrapheme g = Grapheme.analyzeBytes(text);
\t\tVector<int> edges = g.boundaries();
\t\tif (edges.length != g.length + 1) { return 3; }
\t\tint expectedCount = 0;
\t\tfor (int i = 0; i <= len; i++) {
\t\t\tif (raw.get(pos + i) != 0) { expectedCount++; }
\t\t}
\t\tif (edges.length != expectedCount) { return 4; }
\t\tint edgeIdx = 0;
\t\tfor (int i = 0; i <= len; i++) {
\t\t\tbool isEdge = raw.get(pos + i) != 0;
\t\t\tif (isEdge) {
\t\t\t\tif (edges.get(edgeIdx) != i) { return 5; }
\t\t\t\tif (g.floor(i) != i || g.ceil(i) != i) { return 6; }
\t\t\t\tedgeIdx++;
\t\t\t} else {
\t\t\t\tint prevEdge = edges.get(edgeIdx - 1);
\t\t\t\tint nextEdge = edges.get(edgeIdx);
\t\t\t\tif (g.floor(i) != prevEdge || g.ceil(i) != nextEdge) { return 7; }
\t\t\t}
\t\t}
\t\tif (g.floor(-5) != 0 || g.ceil(-5) != 0) { return 8; }
\t\tif (g.floor(len + 99) != len || g.ceil(len + 99) != len) { return 9; }
\t\tpos = pos + len + 1;
\t\tcases++;
\t}
\tif (cases != 767) { return 10; }
\tGrapheme strCase = Grapheme.analyze("e\\xcc\\x81x");
\tif (strCase.length != 2 || strCase.floor(2) != 0 || strCase.ceil(2) != 3) { return 11; }
\tbool rejected = false;
\tBytes bad = Bytes();
\tbad.push(0xc0);
\tbad.push(0xaf);
\ttry { Grapheme.analyzeBytes(bad); } catch (string err) { rejected = !err.isEmpty(); }
\tif (!rejected) { return 12; }
\treturn 0;
}

int verifyLineBreaks(string path) {
\tBytes raw = FileSystem.readBytes(path);
\tif (raw.length == 0) { return 21; }
\tint pos = 0;
\tint cases = 0;
\twhile (pos + 2 <= raw.length) {
\t\tint len = (raw.get(pos) << 8) | raw.get(pos + 1);
\t\tpos = pos + 2;
\t\tif (pos + len + len + 1 > raw.length) { return 22; }
\t\tBytes text = raw.slice(pos, pos + len);
\t\tpos = pos + len;
\t\tVector<LineBreakOpportunity> ops = LineBreak.opportunitiesBytes(text);
\t\tint expectedCount = 0;
\t\tfor (int i = 0; i <= len; i++) {
\t\t\tif (raw.get(pos + i) != 0) { expectedCount++; }
\t\t}
\t\tif (ops.length != expectedCount) { return 23; }
\t\tint opIdx = 0;
\t\tfor (int i = 0; i <= len; i++) {
\t\t\tint kind = raw.get(pos + i);
\t\t\tif (kind != 0) {
\t\t\t\tLineBreakOpportunity op = ops.get(opIdx);
\t\t\t\tif (op.byteOffset != i || op.mandatory != (kind == 2)) { return 24; }
\t\t\t\topIdx++;
\t\t\t}
\t\t}
\t\tpos = pos + len + 1;
\t\tcases++;
\t}
\tif (cases != 19339) { return 25; }
\tVector<LineBreakOpportunity> strOps = LineBreak.opportunities("hello world");
\tif (strOps.length != 2 || strOps.get(0).byteOffset != 6 || strOps.get(0).mandatory) { return 26; }
\tif (strOps.get(1).byteOffset != 11 || !strOps.get(1).mandatory) { return 27; }
\tbool rejected = false;
\tBytes bad = Bytes();
\tbad.push(0xed);
\tbad.push(0xa0);
\tbad.push(0x80);
\ttry { LineBreak.opportunitiesBytes(bad); } catch (string err) { rejected = !err.isEmpty(); }
\tif (!rejected) { return 28; }
\treturn 0;
}

int main(Vector<string> args) {
\tif (args.length != 2) { return 99; }
\tint g = verifyGraphemes(args.get(0));
\tif (g != 0) { return g; }
\tint l = verifyLineBreaks(args.get(1));
\tif (l != 0) { return l; }
\tprint("PASS UnicodePureBtrc 767+19339");
\treturn 0;
}
"""


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a strict C11 compiler")
def test_pure_btrc_unicode_conformance_matches_unicode_17_on_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    grapheme_bin = _build_grapheme_cases(tmp_path / "graphemes.bin")
    linebreak_bin = _build_line_break_cases(tmp_path / "linebreaks.bin")
    source = tmp_path / "UnicodePureConformance.btrc"
    source.write_text(PROGRAM_SOURCE)

    ref_c = tmp_path / "UnicodeRef.c"
    self_c = tmp_path / "UnicodeSelf.c"

    ref = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", str(source), "--no-cache", "-o", str(ref_c)],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "ref-cache")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ref.returncode == 0, ref.stderr

    selfhost = subprocess.run(
        [str(semantic_btrcc), str(source)],
        cwd=REPOSITORY,
        env=os.environ,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    self_c.write_text(selfhost.stdout)

    for frontend, c_path in (("reference", ref_c), ("selfhost", self_c)):
        for compiler in HOST_C_COMPILERS:
            binary = tmp_path / f"unicode-{frontend}-{Path(compiler).name}"
            built = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(c_path),
                    "-pthread",
                    "-lm",
                    "-o",
                    str(binary),
                ],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert built.returncode == 0, built.stderr
            ran = subprocess.run(
                [str(binary), str(grapheme_bin), str(linebreak_bin)],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert ran.returncode == 0, f"{frontend}/{compiler} rc={ran.returncode} stderr={ran.stderr}"
            assert ran.stdout == "PASS UnicodePureBtrc 767+19339\n"


def test_core_unicode_compiles_without_native_header_reader(tmp_path: Path) -> None:
    source = tmp_path / "PureCoreUnicode.btrc"
    source.write_text(
        "import Library.Core.Text.Grapheme;\n"
        "import Library.Core.Text.LineBreak;\n"
        "int main() {\n"
        '\tGrapheme g = Grapheme.analyze("e\\xcc\\x81x");\n'
        '\tvar ops = LineBreak.opportunities("hello world");\n'
        "\treturn (g.length == 2 && ops.length == 2) ? 0 : 1;\n"
        "}\n"
    )
    clean_env = {k: v for k, v in os.environ.items() if k != "BTRC_NATIVE_HEADER_READER"}
    ref = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", str(source), "--no-cache", "-o", str(tmp_path / "Out.c")],
        cwd=REPOSITORY,
        env={**clean_env, "BTRC_CACHE_DIR": str(tmp_path / "cache")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ref.returncode == 0, ref.stderr
