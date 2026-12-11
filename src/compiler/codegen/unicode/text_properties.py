"""Build the character properties text layout needs from a Unicode Character Database directory.

The output, ``src/stdlib/Core/Text/CharacterProperties.btrc``, carries the
bidirectional class, Arabic joining type, combining-mark category, default
ignorable and emoji presentation flags and script of every code point, plus
the bidi mirroring and paired-bracket tables. The Unicode version is read from
the input files' headers and written into the output.
"""

import argparse
import re
from itertools import groupby
from pathlib import Path

from src.compiler.codegen.unicode.properties import interval, records

OUTPUT = Path(__file__).resolve().parents[4] / "src/stdlib/Core/Text/CharacterProperties.btrc"
BIDI = (
    "L", "R", "AL", "EN", "ES", "ET", "AN", "CS", "NSM", "BN", "B", "S", "WS", "ON",
    "LRE", "LRO", "RLE", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI",
)  # fmt: skip
JOINING = ("U", "D", "R", "L", "C", "T")
MARKS = {"Mn": 1, "Mc": 2, "Me": 3}
# ISO 15924 codes whose OpenType tag is not the lowercased code. The Indic
# scripts list their version 2 tag first and the original tag second.
TAGS = {
    "Zyyy": ("DFLT",), "Zinh": ("DFLT",), "Zzzz": ("DFLT",),
    "Hira": ("kana",), "Hrkt": ("kana",), "Laoo": ("lao ",), "Yiii": ("yi  ",), "Nkoo": ("nko ",),
    "Vaii": ("vai ",), "Beng": ("bng2", "beng"), "Deva": ("dev2", "deva"), "Gujr": ("gjr2", "gujr"),
    "Guru": ("gur2", "guru"), "Knda": ("knd2", "knda"), "Mlym": ("mlm2", "mlym"), "Orya": ("ory2", "orya"),
    "Taml": ("tml2", "taml"), "Telu": ("tel2", "telu"), "Mymr": ("mym2", "mymr"),
}  # fmt: skip


def version(path):
    found = re.search(r"-(\d+\.\d+\.\d+)\.txt", path.read_text().splitlines()[0])
    assert found, f"{path} has no version header"
    return found[1]


def fill(table, path, value):
    for row in records(path):
        start, end = interval(row[0])
        table[start:end] = [value(row)] * (end - start)


def generate(root):
    versions = {version(root / name) for name in ("extracted/DerivedBidiClass.txt", "Scripts.txt", "BidiMirroring.txt")}
    assert len(versions) == 1, versions
    (unicode,) = versions
    size = 0x110000
    bidi = [BIDI.index("L")] * size
    fill(bidi, root / "extracted/DerivedBidiClass.txt", lambda row: BIDI.index(row[1]))
    joining = [0] * size
    fill(joining, root / "extracted/DerivedJoiningType.txt", lambda row: JOINING.index(row[1]))
    marks = [0] * size
    fill(marks, root / "extracted/DerivedGeneralCategory.txt", lambda row: MARKS.get(row[1], 0))
    flags = [0] * size
    for row in records(root / "DerivedCoreProperties.txt"):
        if row[1] == "Default_Ignorable_Code_Point":
            start, end = interval(row[0])
            for cp in range(start, end):
                flags[cp] |= 1
    for row in records(root / "emoji/emoji-data.txt"):
        bit = {"Emoji_Presentation": 2, "Extended_Pictographic": 4}.get(row[1], 0)
        start, end = interval(row[0])
        for cp in range(start, end):
            flags[cp] |= bit
    codes = {row[2]: row[1] for row in records(root / "PropertyValueAliases.txt") if row[0] == "sc"}
    order = ["Zyyy", "Zinh", "Zzzz", *sorted(set(codes.values()) - {"Zyyy", "Zinh", "Zzzz"})]
    scripts = [order.index("Zzzz")] * size
    fill(scripts, root / "Scripts.txt", lambda row: order.index(codes[row[1]]))
    assert len(order) < 256
    packed = [
        bidi[cp] | joining[cp] << 5 | marks[cp] << 8 | flags[cp] << 10 | scripts[cp] << 13 for cp in range(size)
    ]
    ranges = []
    first = 0
    for value, items in groupby(packed):
        ranges.append(f"0x{first << 24 | value:x}LL")
        first += sum(1 for _ in items)
    mirrors = []
    for row in records(root / "BidiMirroring.txt"):
        mirrors += [int(row[0], 16), int(row[1], 16)]
    brackets = []
    for row in records(root / "BidiBrackets.txt"):
        brackets += [int(row[0], 16) << 1 | (row[2] == "o"), int(row[1], 16)]
    names = [TAGS.get(code, (code.lower(),)) for code in order]
    tags = [tag(choices[0]) for choices in names]
    fallback = [tag(choices[1]) if len(choices) > 1 else "0LL" for choices in names]
    return TEMPLATE.format(
        unicode=unicode,
        count=len(ranges),
        ranges=rows(ranges),
        mirrorCount=len(mirrors),
        mirrors=rows(f"0x{value:x}" for value in mirrors),
        bracketCount=len(brackets),
        brackets=rows(f"0x{value:x}" for value in brackets),
        scriptCount=len(order),
        tags=rows(tags),
        fallbacks=rows(fallback),
    )


def tag(name):
    return f"0x{int.from_bytes(name.encode(), 'big'):x}LL"


def rows(values, width=8):
    values = list(values)
    lines = [", ".join(values[i : i + width]) for i in range(0, len(values), width)]
    return ",\n".join("\t\t\t" + line for line in lines)


TEMPLATE = """\
//! Unicode character properties for text layout: the bidirectional class,
//! Arabic joining type, combining-mark kind, default-ignorable and emoji
//! flags and script of a code point, and the bidi mirroring and bracket pairs.
//!
//! Generated by `python -m src.compiler.codegen.unicode.text_properties UCD`
//! from Unicode {unicode} property data. Do not edit. The Unicode Data
//! License applies to the tables (Unicode/UNICODE-LICENSE.txt).
//!
//! @example
//!     import Library.Core.Text.CharacterProperties;
//!
//!     if (CharacterProperties.bidiClass(0x05d0) != BIDI_R) {{ return 1; }}
//!     if (CharacterProperties.joiningType(0x0628) != JOINING_DUAL) {{ return 1; }}
//!     if (CharacterProperties.mirror(0x28) != 0x29) {{ return 1; }}
//!     if (CharacterProperties.openTypeScript(CharacterProperties.script(0x4e2d)) != 0x68616e69LL) {{ return 1; }} // hani

/// Bidirectional character types (UAX #9, Table 4).
enum BidiClass {{
\tBIDI_L, BIDI_R, BIDI_AL, BIDI_EN, BIDI_ES, BIDI_ET, BIDI_AN, BIDI_CS, BIDI_NSM, BIDI_BN, BIDI_B, BIDI_S,
\tBIDI_WS, BIDI_ON, BIDI_LRE, BIDI_LRO, BIDI_RLE, BIDI_RLO, BIDI_PDF, BIDI_LRI, BIDI_RLI, BIDI_FSI, BIDI_PDI
}};

/// Cursive joining behavior of Arabic, Syriac, N'Ko, Mongolian and similar scripts.
enum JoiningType {{ JOINING_NONE, JOINING_DUAL, JOINING_RIGHT, JOINING_LEFT, JOINING_CAUSING, JOINING_TRANSPARENT }};

/// Combining-mark kind from the General_Category property.
enum MarkKind {{ MARK_NONE, MARK_NONSPACING, MARK_SPACING, MARK_ENCLOSING }};

/// Property lookups for one code point. Values outside U+0000..U+10FFFF
/// read as an unassigned code point.
class CharacterProperties {{
\tprivate class long long packed(int cp) {{
\t\tif (cp < 0 || cp > 0x10ffff) {{ cp = 0x10ffff; }}
\t\tstatic const long long table[{count}] = {{
{ranges}
\t\t}};
\t\tint lo = 0;
\t\tint hi = {count};
\t\twhile (lo + 1 < hi) {{
\t\t\tint mid = lo + (hi - lo) / 2;
\t\t\tif ((table[mid] >> 24) <= (long long)cp) {{ lo = mid; }}
\t\t\telse {{ hi = mid; }}
\t\t}}
\t\treturn table[lo] & 0xffffffLL;
\t}}

\t/// The bidirectional class of a code point.
\tclass BidiClass bidiClass(int cp) {{ return (BidiClass)(int)(CharacterProperties.packed(cp) & 31LL); }}

\t/// The joining type of a code point; most characters do not join.
\tclass JoiningType joiningType(int cp) {{ return (JoiningType)(int)((CharacterProperties.packed(cp) >> 5) & 7LL); }}

\t/// Whether a code point is a combining mark (General_Category Mn, Mc or Me), and which kind.
\tclass MarkKind markKind(int cp) {{ return (MarkKind)(int)((CharacterProperties.packed(cp) >> 8) & 3LL); }}

\t/// Whether a code point is Default_Ignorable_Code_Point: drawn with no ink and no advance when a font has no glyph for it.
\tclass bool isDefaultIgnorable(int cp) {{ return (CharacterProperties.packed(cp) & 1024LL) != 0LL; }}

\t/// Whether a code point has Emoji_Presentation, so it prefers a color emoji face.
\tclass bool isEmojiPresentation(int cp) {{ return (CharacterProperties.packed(cp) & 2048LL) != 0LL; }}

\t/// Whether a code point is Extended_Pictographic.
\tclass bool isExtendedPictographic(int cp) {{ return (CharacterProperties.packed(cp) & 4096LL) != 0LL; }}

\t/// The script of a code point as an index: 0 is Common, 1 is Inherited and 2 is Unknown.
\tclass int script(int cp) {{ return (int)((CharacterProperties.packed(cp) >> 13) & 255LL); }}

\t/// The OpenType script tag of a script index; DFLT for Common, Inherited and Unknown.
\tclass long long openTypeScript(int script) {{
\t\tstatic const long long tags[{scriptCount}] = {{
{tags}
\t\t}};
\t\treturn script >= 0 && script < {scriptCount} ? tags[script] : 0x44464c54LL;
\t}}

\t/// The older OpenType script tag a font may use instead, or 0 when the script has one tag.
\tclass long long legacyOpenTypeScript(int script) {{
\t\tstatic const long long tags[{scriptCount}] = {{
{fallbacks}
\t\t}};
\t\treturn script >= 0 && script < {scriptCount} ? tags[script] : 0LL;
\t}}

\t/// The Bidi_Mirroring_Glyph of a code point, or the code point itself.
\tclass int mirror(int cp) {{
\t\tstatic const int pairs[{mirrorCount}] = {{
{mirrors}
\t\t}};
\t\tint lo = 0;
\t\tint hi = {mirrorCount} / 2;
\t\twhile (lo < hi) {{
\t\t\tint mid = lo + (hi - lo) / 2;
\t\t\tif (pairs[mid * 2] < cp) {{ lo = mid + 1; }}
\t\t\telse {{ hi = mid; }}
\t\t}}
\t\treturn lo < {mirrorCount} / 2 && pairs[lo * 2] == cp ? pairs[lo * 2 + 1] : cp;
\t}}

\t/* Each entry is (bracket << 1 | opening), then the paired bracket. */
\tprivate class int bracketEntry(int cp, int field) {{
\t\tstatic const int pairs[{bracketCount}] = {{
{brackets}
\t\t}};
\t\tfor (int i = 0; i < {bracketCount}; i += 2) {{
\t\t\tif ((pairs[i] >> 1) == cp) {{ return field == 0 ? pairs[i + 1] : pairs[i] & 1; }}
\t\t}}
\t\treturn -1;
\t}}

\t/// The Bidi_Paired_Bracket of a code point, or -1 when it is not a paired bracket.
\tclass int bracketPair(int cp) {{ return CharacterProperties.bracketEntry(cp, 0); }}

\t/// Whether a code point is an opening paired bracket (Bidi_Paired_Bracket_Type Open).
\tclass bool isOpeningBracket(int cp) {{ return CharacterProperties.bracketEntry(cp, 1) == 1; }}
}}
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ucd", type=Path)
    OUTPUT.write_text(generate(parser.parse_args().ucd))
