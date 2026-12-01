"""Generate C11 CLDR 46.1.0 cardinal and ordinal plural bytecode tables.

Reads ``cldr-core/supplemental/plurals.json`` and ``ordinals.json`` from a
CLDR JSON tree and emits ``src/stdlib/Core/Text/Unicode/PluralData.h`` (plus
optional conformance vectors). Normative data only; runtime evaluation lives
in ``src/stdlib/Core/Text/Unicode/Plurals.c``.
"""

from __future__ import annotations

import hashlib
import json
import lzma
import re
import sys
from pathlib import Path

CATEGORY_ORDER = ("zero", "one", "two", "few", "many", "other")
CATEGORY_INDEX = {name: idx for idx, name in enumerate(CATEGORY_ORDER)}
OPERAND_INDEX = {"n": 0, "i": 1, "v": 2, "w": 3, "f": 4, "t": 5, "c": 6, "e": 6}

RELATION_RE = re.compile(r"^(?P<op>[nivwftce])(?:\s*%\s*(?P<mod>\d+))?\s*(?P<cmp>=|!=)\s*(?P<ranges>.+)$")


def parse_range_token(tok: str) -> tuple[int, int]:
    tok = tok.strip()
    if ".." in tok:
        lo_s, hi_s = tok.split("..", 1)
        return int(lo_s), int(hi_s)
    v = int(tok)
    return v, v


def parse_rule(rule_text: str) -> list[list[tuple[int, int, int, tuple[tuple[int, int], ...]]]]:
    """Parse LDML plural rule condition (stripping @integer/@decimal samples)."""
    cond = rule_text.split("@", 1)[0].strip()
    if not cond:
        return []
    clauses = []
    for or_part in cond.split(" or "):
        or_part = or_part.strip()
        if not or_part:
            continue
        rels = []
        for and_part in or_part.split(" and "):
            and_part = and_part.strip()
            m = RELATION_RE.match(and_part)
            if not m:
                raise ValueError(f"Unrecognized CLDR plural relation: {and_part!r} in {rule_text!r}")
            op = OPERAND_INDEX[m.group("op")]
            mod = int(m.group("mod")) if m.group("mod") else 0
            neg = 1 if m.group("cmp") == "!=" else 0
            ranges = tuple(parse_range_token(t) for t in m.group("ranges").split(","))
            rels.append((op, neg, mod, ranges))
        clauses.append(rels)
    return clauses


def extract_samples(rule_text: str) -> list[str]:
    """Extract representative @integer and @decimal samples from a CLDR rule."""
    samples: list[str] = []
    for marker in ("@integer", "@decimal"):
        idx = rule_text.find(marker)
        if idx < 0:
            continue
        rest = rule_text[idx + len(marker) :]
        for next_m in ("@integer", "@decimal"):
            if next_m != marker and next_m in rest:
                rest = rest.split(next_m, 1)[0]
        for raw in rest.split(","):
            tok = raw.strip()
            if not tok or tok in ("…", "..."):
                continue
            if "~" in tok:
                lo, hi = tok.split("~", 1)
                samples.append(lo.strip())
                samples.append(hi.strip())
            else:
                samples.append(tok)
    return samples


def generate(cldr_dir: Path, header_out: Path, vectors_out: Path | None = None) -> tuple[str, int, int]:
    supp = cldr_dir / "cldr-core" / "supplemental"
    cardinal_raw = json.loads((supp / "plurals.json").read_text(encoding="utf-8"))
    ordinal_raw = json.loads((supp / "ordinals.json").read_text(encoding="utf-8"))
    cardinal_map: dict[str, dict[str, str]] = cardinal_raw["supplemental"]["plurals-type-cardinal"]
    ordinal_map: dict[str, dict[str, str]] = ordinal_raw["supplemental"]["plurals-type-ordinal"]

    ranges_pool: list[tuple[int, int]] = []
    ranges_dedup: dict[tuple[tuple[int, int], ...], tuple[int, int]] = {}
    rels_pool: list[tuple[int, int, int, int, int]] = []
    rels_dedup: dict[tuple[tuple[int, int, int, int, int], ...], tuple[int, int]] = {}
    clauses_pool: list[tuple[int, int]] = []
    clauses_dedup: dict[tuple[tuple[int, int], ...], tuple[int, int]] = {}
    cat_rules_pool: list[tuple[int, int, int]] = []
    cat_rules_dedup: dict[tuple[tuple[int, int, int], ...], tuple[int, int]] = {}

    def intern_ranges(rlist: tuple[tuple[int, int], ...]) -> tuple[int, int]:
        if rlist not in ranges_dedup:
            start = len(ranges_pool)
            ranges_pool.extend(rlist)
            ranges_dedup[rlist] = (start, len(rlist))
        return ranges_dedup[rlist]

    def intern_rels(rel_entries: tuple[tuple[int, int, int, int, int], ...]) -> tuple[int, int]:
        if rel_entries not in rels_dedup:
            start = len(rels_pool)
            rels_pool.extend(rel_entries)
            rels_dedup[rel_entries] = (start, len(rel_entries))
        return rels_dedup[rel_entries]

    def intern_clauses(cl_entries: tuple[tuple[int, int], ...]) -> tuple[int, int]:
        if cl_entries not in clauses_dedup:
            start = len(clauses_pool)
            clauses_pool.extend(cl_entries)
            clauses_dedup[cl_entries] = (start, len(cl_entries))
        return clauses_dedup[cl_entries]

    def compile_locale_rules(rules: dict[str, str] | None) -> tuple[int, int]:
        if not rules:
            return (0, 0)
        cat_entries: list[tuple[int, int, int]] = []
        for cat in CATEGORY_ORDER:
            if cat == "other":
                continue
            key = f"pluralRule-count-{cat}"
            if key not in rules:
                continue
            parsed_clauses = parse_rule(rules[key])
            if not parsed_clauses:
                continue
            cl_list: list[tuple[int, int]] = []
            for rels in parsed_clauses:
                rel_entries = []
                for op, neg, mod, rlist in rels:
                    rstart, rcount = intern_ranges(rlist)
                    rel_entries.append((op, neg, mod, rstart, rcount))
                rl_start, rl_count = intern_rels(tuple(rel_entries))
                cl_list.append((rl_start, rl_count))
            cl_start, cl_count = intern_clauses(tuple(cl_list))
            cat_entries.append((CATEGORY_INDEX[cat], cl_start, cl_count))
        key_tuple = tuple(cat_entries)
        if not key_tuple:
            return (0, 0)
        if key_tuple not in cat_rules_dedup:
            start = len(cat_rules_pool)
            cat_rules_pool.extend(key_tuple)
            cat_rules_dedup[key_tuple] = (start, len(key_tuple))
        return cat_rules_dedup[key_tuple]

    all_tags = sorted(set(cardinal_map.keys()) | set(ordinal_map.keys()))
    locale_entries: list[tuple[str, int, int, int, int]] = []
    for tag in all_tags:
        c_start, c_count = compile_locale_rules(cardinal_map.get(tag))
        o_start, o_count = compile_locale_rules(ordinal_map.get(tag))
        locale_entries.append((tag, c_start, c_count, o_start, o_count))

    lines: list[str] = [
        "/* Generated by src/compiler/codegen/unicode/cldr_plurals.py from Unicode CLDR 46.1.0.",
        " * Source unicode-org/cldr-json@46.1.0 (plurals.json, ordinals.json). Normative rule data only.",
        " * Copyright © 2024 Unicode, Inc. See UNICODE-LICENSE.txt. */",
        "#ifndef BTRC_CORE_TEXT_UNICODE_PLURAL_DATA_H",
        "#define BTRC_CORE_TEXT_UNICODE_PLURAL_DATA_H",
        "",
        "#include <stdint.h>",
        "",
        "typedef struct { uint32_t lo; uint32_t hi; } BtrcPluralRange;",
        "typedef struct { uint8_t operand; uint8_t neg; uint32_t mod; uint16_t rangeStart; uint8_t rangeCount; } BtrcPluralRelation;",
        "typedef struct { uint16_t relStart; uint8_t relCount; } BtrcPluralClause;",
        "typedef struct { uint8_t category; uint16_t clauseStart; uint16_t clauseCount; } BtrcPluralCategoryRule;",
        "typedef struct { char tag[12]; uint16_t cardinalStart; uint8_t cardinalCount; uint16_t ordinalStart; uint8_t ordinalCount; } BtrcPluralLocaleEntry;",
        "",
        f"static const BtrcPluralRange btrcPluralRanges[{len(ranges_pool)}] = {{",
    ]
    for lo, hi in ranges_pool:
        lines.append(f"    {{{lo}u, {hi}u}},")
    lines.append("};")
    lines.append("")
    lines.append(f"static const BtrcPluralRelation btrcPluralRelations[{len(rels_pool)}] = {{")
    for op, neg, mod, rs, rc in rels_pool:
        lines.append(f"    {{{op}u, {neg}u, {mod}u, {rs}u, {rc}u}},")
    lines.append("};")
    lines.append("")
    lines.append(f"static const BtrcPluralClause btrcPluralClauses[{len(clauses_pool)}] = {{")
    for rs, rc in clauses_pool:
        lines.append(f"    {{{rs}u, {rc}u}},")
    lines.append("};")
    lines.append("")
    lines.append(f"static const BtrcPluralCategoryRule btrcPluralCategoryRules[{len(cat_rules_pool)}] = {{")
    for cat, cs, cc in cat_rules_pool:
        lines.append(f"    {{{cat}u, {cs}u, {cc}u}},")
    lines.append("};")
    lines.append("")
    lines.append(f"static const BtrcPluralLocaleEntry btrcPluralLocales[{len(locale_entries)}] = {{")
    for tag, cs, cc, os_, oc in locale_entries:
        if len(tag) >= 12:
            raise ValueError(f"Locale tag too long for char[12]: {tag!r}")
        lines.append(f'    {{"{tag}", {cs}u, {cc}u, {os_}u, {oc}u}},')
    lines.append("};")
    lines.append(f"static const uint16_t btrcPluralLocaleCount = {len(locale_entries)}u;")
    lines.append("")
    lines.append("#endif")
    lines.append("")

    content = "\n".join(lines)
    header_out.parent.mkdir(parents=True, exist_ok=True)
    header_out.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()

    if vectors_out is not None:
        vec_lines: list[str] = []
        for kind_name, table in (("cardinal", cardinal_map), ("ordinal", ordinal_map)):
            for tag in sorted(table.keys()):
                rules = table[tag]
                for cat in CATEGORY_ORDER:
                    key = f"pluralRule-count-{cat}"
                    if key not in rules:
                        continue
                    for sample in extract_samples(rules[key]):
                        vec_lines.append(f"{kind_name}\t{tag}\t{sample}\t{cat}")
        vectors_out.parent.mkdir(parents=True, exist_ok=True)
        vectors_out.write_bytes(lzma.compress(("\n".join(vec_lines) + "\n").encode("utf-8")))

    return digest, len(locale_entries), len(cat_rules_pool)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print(
            "Usage: python3 -m src.compiler.codegen.unicode.cldr_plurals <cldr-json-dir> [header_out] [vectors_out]",
            file=sys.stderr,
        )
        return 2
    cldr_dir = Path(args[0])
    header_out = Path(args[1]) if len(args) > 1 else Path("src/stdlib/Core/Text/Unicode/PluralData.h")
    vectors_out = Path(args[2]) if len(args) > 2 else None
    digest, locales, rules = generate(cldr_dir, header_out, vectors_out)
    print(f"Generated {header_out}: {locales} locales, {rules} category rules, sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
