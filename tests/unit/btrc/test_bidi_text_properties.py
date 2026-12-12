"""Character properties and paragraph bidi in pure btrc, checked on both frontends and every host C compiler."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

from tests.harness.native import cross_target_environment
from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]
PROPERTIES = REPOSITORY / "src/stdlib/Core/Text/CharacterProperties.btrc"
BIDI_CLASSES = [
    "L",
    "R",
    "AL",
    "EN",
    "ES",
    "ET",
    "AN",
    "CS",
    "NSM",
    "BN",
    "B",
    "S",
    "WS",
    "ON",
    "LRE",
    "LRO",
    "RLE",
    "RLO",
    "PDF",
    "LRI",
    "RLI",
    "FSI",
    "PDI",
]
MARKS = {"Mn": 1, "Mc": 2, "Me": 3}


def _table_version() -> str:
    found = re.search(r"from Unicode (\d+\.\d+\.\d+)", PROPERTIES.read_text(encoding="utf-8"))
    assert found
    return found.group(1)


def _python_properties(output: Path) -> Path:
    """One byte of bidi class and one of mark kind per code point, as Python's own tables give them.

    Python has no bidi class for an unassigned code point, where the derived
    data gives its block's default, so those carry 255 and are skipped."""
    records = bytearray()
    for cp in range(0x110000):
        character = chr(cp)
        category = unicodedata.category(character)
        records.append(255 if category == "Cn" else BIDI_CLASSES.index(unicodedata.bidirectional(character)))
        records.append(MARKS.get(category, 0))
    output.write_bytes(bytes(records))
    return output


PROGRAM_SOURCE = """\
import Library.Core.Bytes;
import Library.Core.Collections.Vector;
import Library.Core.Text.Bidi;
import Library.Core.Text.CharacterProperties;
import Library.System.FileSystem;

string runs(string text, TextDirection direction) {
\tvar bidi = Bidi.analyze(text, direction);
\tVector<string> parts = [f"p{bidi.paragraphLevel}"];
\tfor run in bidi.visualRuns() { parts.push(f"{run.start}-{run.end}@{run.level}"); }
\treturn parts.join(" ");
}

int verifyTables(string path) {
\tBytes expected = FileSystem.readBytes(path);
\tif (expected.length != 0x110000 * 2) { return 1; }
\tfor (int cp = 0; cp < 0x110000; cp++) {
\t\tint bidi = expected.get(cp * 2);
\t\tif (bidi != 255 && bidi != (int)CharacterProperties.bidiClass(cp)) {
\t\t\tprint(f"bidi class of {cp}: {(int)CharacterProperties.bidiClass(cp)}, expected {bidi}");
\t\t\treturn 2;
\t\t}
\t\tif (expected.get(cp * 2 + 1) != (int)CharacterProperties.markKind(cp)) { return 3; }
\t}
\t// Unassigned code points take their block's default class.
\tif (CharacterProperties.bidiClass(0x05ff) != BIDI_R || CharacterProperties.bidiClass(0x07bf) != BIDI_AL) { return 4; }
\tif (CharacterProperties.bidiClass(0xfdd0) != BIDI_BN || CharacterProperties.bidiClass(0x20cf) != BIDI_ET) { return 5; }
\treturn 0;
}

int verifyCases() {
\tif (CharacterProperties.bidiClass(0x05d0) != BIDI_R || CharacterProperties.bidiClass(0x0627) != BIDI_AL) { return 10; }
\tif (CharacterProperties.joiningType(0x0628) != JOINING_DUAL || CharacterProperties.joiningType(0x0627) != JOINING_RIGHT) { return 11; }
\tif (CharacterProperties.joiningType(0x064e) != JOINING_TRANSPARENT || CharacterProperties.joiningType(0x200d) != JOINING_CAUSING) { return 12; }
\tif (!CharacterProperties.isDefaultIgnorable(0x200d) || CharacterProperties.isDefaultIgnorable(0x41)) { return 13; }
\tif (!CharacterProperties.isEmojiPresentation(0x1f600) || CharacterProperties.isEmojiPresentation(0x2605)) { return 14; }
\tif (!CharacterProperties.isExtendedPictographic(0x2605) || CharacterProperties.isExtendedPictographic(0x25b6) == false) { return 15; }
\tif (CharacterProperties.mirror(0x28) != 0x29 || CharacterProperties.mirror(0x41) != 0x41) { return 16; }
\tif (CharacterProperties.bracketPair(0x5b) != 0x5d || !CharacterProperties.isOpeningBracket(0x5b) || CharacterProperties.isOpeningBracket(0x5d)) { return 17; }
\tlong long arab = CharacterProperties.openTypeScript(CharacterProperties.script(0x0627));
\tlong long hani = CharacterProperties.openTypeScript(CharacterProperties.script(0x4e2d));
\tif (arab != 0x61726162LL || hani != 0x68616e69LL) { return 18; }
\tif (CharacterProperties.script(0x41) == CharacterProperties.script(0x0627) || CharacterProperties.script(0x0301) != 1) { return 19; }
\t// Values outside the code space read as the noncharacter U+10FFFF.
\tif (CharacterProperties.bidiClass(-1) != BIDI_BN || CharacterProperties.markKind(0x110000) != MARK_NONE) { return 20; }
\treturn 0;
}

int main(Vector<string> args) {
\tif (args.length != 1) { return 99; }
\tint tables = verifyTables(args.get(0));
\tif (tables != 0) { return tables; }
\tint cases = verifyCases();
\tif (cases != 0) { return cases; }
\tprint(runs("abc \\u05d0\\u05d1", TEXT_DIRECTION_AUTO));
\tprint(runs("\\u05d0\\u05d1 abc", TEXT_DIRECTION_AUTO));
\tprint(runs("\\u05e9\\u05dc\\u05d5\\u05dd 123", TEXT_DIRECTION_AUTO));
\tprint(runs("abc \\u05e9\\u05dc\\u05d5\\u05dd 123", TEXT_DIRECTION_AUTO));
\tprint(runs("\\u0645\\u0631\\u062d\\u0628\\u0627 (\\u0623)", TEXT_DIRECTION_AUTO));
\tprint(runs("a (\\u05d0) b", TEXT_DIRECTION_RIGHT_TO_LEFT));
\tprint(runs("a\\u2067\\u05d0\\u2069b", TEXT_DIRECTION_AUTO));
\t// Isolating run sequences: the text around an isolate resolves as one sequence.
\tprint(runs("\\u05d0 \\u2066x\\u2069 \\u05d1", TEXT_DIRECTION_LEFT_TO_RIGHT));
\tprint(runs("\\u05d0 \\u2066x\\u2069 \\u05d1", TEXT_DIRECTION_AUTO));
\tprint(runs("a \\u2067b\\u2069 c", TEXT_DIRECTION_AUTO));
\tprint(runs("\\u2068\\u05d0\\u2069 abc", TEXT_DIRECTION_AUTO));
\tprint(runs("a\\u2067(\\u05d0\\u2069)", TEXT_DIRECTION_AUTO));
\tprint(runs("\\u202bab\\u202c c", TEXT_DIRECTION_AUTO));
\tprint(runs("", TEXT_DIRECTION_AUTO));
\tprint(runs("\\u25b6  Start VM", TEXT_DIRECTION_AUTO));
\tvar mixed = Bidi.analyze("abc \\u05d0", TEXT_DIRECTION_AUTO);
\tif (!mixed.hasRightToLeft() || mixed.levelAt(0) != 0 || mixed.levelAt(4) != 1 || Bidi.analyze("abc", TEXT_DIRECTION_AUTO).hasRightToLeft()) { return 30; }
\treturn 0;
}
"""

EXPECTED = """\
p0 0-4@0 4-8@1
p1 5-8@2 0-5@1
p1 9-12@2 0-9@1
p0 0-4@0 13-16@2 4-13@1
p1 0-15@1
p1 7-8@2 1-7@1 0-1@2
p0 0-4@0 4-6@1 6-10@0
p0 7-13@1 6-7@2 0-6@1
p1 7-13@1 6-7@2 0-6@1
p0 0-5@0 5-6@2 6-11@0
p0 0-3@0 3-5@1 5-12@0
p0 0-4@0 4-7@1 7-11@0
p0 0-3@0 3-8@2 8-10@0
p0
p0 0-13@0
"""


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a strict C11 compiler")
@pytest.mark.skipif(
    unicodedata.unidata_version != _table_version(),
    reason="Python's Unicode tables are a different version from the generated ones",
)
def test_character_properties_and_bidi_match_on_both_frontends(semantic_btrcc: Path, tmp_path: Path) -> None:
    expected_properties = _python_properties(tmp_path / "properties.bin")
    source = tmp_path / "BidiProperties.btrc"
    source.write_text(PROGRAM_SOURCE)
    ref_c = tmp_path / "BidiRef.c"
    self_c = tmp_path / "BidiSelf.c"
    ref = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", str(source), "--no-cache", "-o", str(ref_c)],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "ref-cache")},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert ref.returncode == 0, ref.stderr
    selfhost = subprocess.run(
        [str(semantic_btrcc), str(source)], cwd=REPOSITORY, env=os.environ, capture_output=True, text=True, timeout=180
    )
    assert selfhost.returncode == 0, selfhost.stderr
    self_c.write_text(selfhost.stdout)
    assert ref_c.read_text() == self_c.read_text()

    for compiler in HOST_C_COMPILERS:
        binary = tmp_path / f"bidi-{Path(compiler).name}"
        built = subprocess.run(
            [
                compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                str(ref_c),
                "-pthread",
                "-lm",
                "-o",
                str(binary),
            ],
            cwd=REPOSITORY,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert built.returncode == 0, built.stderr
        ran = subprocess.run(
            [str(binary), str(expected_properties)], cwd=REPOSITORY, capture_output=True, text=True, timeout=60
        )
        assert ran.returncode == 0, f"{compiler} rc={ran.returncode} stderr={ran.stderr}"
        assert ran.stdout == EXPECTED


SHAPING_SOURCE = """\
import Library.UI.Fonts.Linux.Fonts.SystemTextFont;

int main(Vector<string> args) {
\tvar font = SystemTextFont(args.get(0), 13.0, 1.0, true);
\tvar run = font.shape(args.get(1), 0.0, 0);
\tprint(f"{run.advance} {run.format} {run.caretBytes.length}");
\treturn 0;
}
"""


def test_both_frontends_emit_the_same_c_for_the_linux_text_engine(semantic_btrcc: Path, tmp_path: Path) -> None:
    """The shaper, bidi, fallback and raster code that labels use, through the public Linux text font."""
    source = tmp_path / "Shaping.btrc"
    source.write_text(SHAPING_SOURCE)
    ref_c = tmp_path / "ShapingRef.c"
    # Another host reads the Linux row's native headers from a stub sysroot.
    on_linux_x86_64 = sys.platform == "linux" and platform.machine() in ("x86_64", "AMD64")
    native = dict(os.environ) if on_linux_x86_64 else cross_target_environment(tmp_path, "linux-x86_64")
    ref = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--strict-imports",
            "--target",
            "linux-x86_64",
            str(source),
            "--no-cache",
            "-o",
            str(ref_c),
        ],
        cwd=REPOSITORY,
        env={**native, "BTRC_CACHE_DIR": str(tmp_path / "ref-cache")},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert ref.returncode == 0, ref.stderr
    selfhost = subprocess.run(
        [str(semantic_btrcc), "--strict-imports", "--target", "linux-x86_64", str(source)],
        cwd=REPOSITORY,
        env=native,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    assert ref_c.read_text() == selfhost.stdout
