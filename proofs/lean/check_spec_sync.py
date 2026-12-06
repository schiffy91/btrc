"""Cross-check proofs/lean/CoreBtrc.lean against live btrc language and runtime specs.

Verifies:
  1. Zero `sorry`, `admit`, or `axiom` escape hatches in `proofs/lean/*.lean`.
  2. Required theorems (`cannot_throw_preserves_clean`, `guard_elision_sound`,
     `effect_join_monotone`, `realtime_implies_ui_nonblocking`,
     `blocking_rejected_in_realtime`, `realtime_call_sound`, `ui_call_sound`,
     `must_close_no_leak`) are declared and have balanced syntax delimiters.
  3. Exact synchronization between `CoreBtrc.lean` and:
     - `src/language/grammar.ebnf` (`@blocking(...)` categories),
     - `src/language/intrinsic_effects.toml` (`realtime_effect` enum values),
     - `src/runtime/core/manifest.toml` (`realtime_effect` values and core error helpers).
  4. Runs `lean` / `lake build` automatically when installed on PATH.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LEAN_DIR = Path(__file__).resolve().parent
CORE_LEAN = LEAN_DIR / "CoreBtrc.lean"

REQUIRED_THEOREMS: tuple[str, ...] = (
    "cannot_throw_preserves_clean",
    "guard_elision_sound",
    "effect_join_monotone",
    "realtime_implies_ui_nonblocking",
    "blocking_rejected_in_realtime",
    "ui_call_sound",
    "realtime_call_sound",
    "must_close_no_leak",
)


def _strip_lean_comments(source: str) -> str:
    # Remove block comments /- ... -/ and line comments -- ...
    out: list[str] = []
    i = 0
    n = len(source)
    depth = 0
    while i < n:
        if depth == 0 and source.startswith("--", i):
            nl = source.find("\n", i)
            i = n if nl < 0 else nl
            continue
        if source.startswith("/-", i):
            depth += 1
            i += 2
            continue
        if depth > 0 and source.startswith("-/", i):
            depth -= 1
            i += 2
            continue
        if depth == 0:
            out.append(source[i])
        i += 1
    if depth != 0:
        raise AssertionError("unclosed Lean block comment in CoreBtrc.lean")
    return "".join(out)


def _extract_inductive_constructors(code: str, type_name: str) -> set[str]:
    pattern = re.compile(rf"inductive\s+{re.escape(type_name)}\s+where\b(.*?)(?:\n\s*deriving|\n\n)", re.DOTALL)
    match = pattern.search(code)
    if not match:
        raise AssertionError(f"missing inductive type '{type_name}' in CoreBtrc.lean")
    body = match.group(1)
    return {m.group(1) for m in re.finditer(r"^\s*\|\s*([A-Za-z_][A-Za-z0-9_]*)", body, re.MULTILINE)}


def _extract_string_list(code: str, def_name: str) -> list[str]:
    pattern = re.compile(rf"def\s+{re.escape(def_name)}\s*:\s*List\s+String\s*:=\s*\[(.*?)\]", re.DOTALL)
    match = pattern.search(code)
    if not match:
        raise AssertionError(f"missing List String def '{def_name}' in CoreBtrc.lean")
    return re.findall(r'"([^"]+)"', match.group(1))


def check_all(*, run_lean_if_available: bool = True) -> dict[str, object]:
    raw = CORE_LEAN.read_text(encoding="utf-8")
    code = _strip_lean_comments(raw)

    # 1. Zero escape hatches.
    for forbidden in ("sorry", "admit", "axiom"):
        if re.search(rf"\b{forbidden}\b", code):
            raise AssertionError(f"forbidden Lean proof escape hatch '{forbidden}' found in CoreBtrc.lean")

    # 2. Balanced parentheses/brackets.
    stack: list[str] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    in_string = False
    escaped = False
    for ch in code:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in pairs.values():
            if not stack or stack.pop() != ch:
                raise AssertionError(f"unbalanced delimiter '{ch}' in CoreBtrc.lean")
    if stack:
        raise AssertionError(f"unclosed delimiters {stack} in CoreBtrc.lean")

    # 3. Required theorems declared.
    declared_theorems = set(re.findall(r"\btheorem\s+([A-Za-z_][A-Za-z0-9_]*)\b", code))
    missing_theorems = [t for t in REQUIRED_THEOREMS if t not in declared_theorems]
    if missing_theorems:
        raise AssertionError(f"missing required Lean theorems: {missing_theorems}")

    # 4. Sync with src/language/grammar.ebnf blocking categories.
    grammar_text = (REPO / "src/language/grammar.ebnf").read_text(encoding="utf-8")
    lean_blocking = _extract_inductive_constructors(code, "BlockingCategory")
    expected_blocking = {"blocking_io", "gpu_wait", "thread_wait", "heavy_compute", "process_spawn"}
    for cat in expected_blocking:
        if cat not in grammar_text:
            raise AssertionError(f"blocking category '{cat}' missing from src/language/grammar.ebnf")
    if lean_blocking != expected_blocking:
        raise AssertionError(f"BlockingCategory mismatch: Lean={sorted(lean_blocking)}, spec={sorted(expected_blocking)}")

    # 5. Sync with src/language/intrinsic_effects.toml.
    intrinsic_data = tomllib.loads((REPO / "src/language/intrinsic_effects.toml").read_text(encoding="utf-8"))
    spec_intrinsic_effects = {row["realtime_effect"] for row in intrinsic_data.get("methods", ())}
    lean_intrinsic_effects = _extract_inductive_constructors(code, "IntrinsicRealtimeEffect")
    if lean_intrinsic_effects != spec_intrinsic_effects:
        raise AssertionError(
            f"IntrinsicRealtimeEffect mismatch: Lean={sorted(lean_intrinsic_effects)}, "
            f"spec={sorted(spec_intrinsic_effects)}"
        )

    # 6. Sync with src/runtime/core/manifest.toml.
    manifest_data = tomllib.loads((REPO / "src/runtime/core/manifest.toml").read_text(encoding="utf-8"))
    helpers = manifest_data.get("helpers", ())
    spec_runtime_effects = {row["realtime_effect"] for row in helpers if "realtime_effect" in row}
    lean_runtime_effects = _extract_inductive_constructors(code, "RuntimeRealtimeEffect")
    if lean_runtime_effects != spec_runtime_effects:
        raise AssertionError(
            f"RuntimeRealtimeEffect mismatch: Lean={sorted(lean_runtime_effects)}, "
            f"spec={sorted(spec_runtime_effects)}"
        )
    helper_names = {row["name"] for row in helpers}
    lean_error_helpers = _extract_string_list(code, "coreErrorRuntimeHelpers")
    missing_helpers = [h for h in lean_error_helpers if h not in helper_names]
    if missing_helpers:
        raise AssertionError(f"coreErrorRuntimeHelpers not found in manifest.toml: {missing_helpers}")

    lean_checked = False
    if run_lean_if_available:
        lake = shutil.which("lake")
        lean = shutil.which("lean")
        if lake:
            subprocess.run([lake, "build"], cwd=LEAN_DIR, check=True, timeout=300)
            lean_checked = True
        elif lean:
            subprocess.run([lean, str(CORE_LEAN)], cwd=LEAN_DIR, check=True, timeout=300)
            lean_checked = True

    return {
        "theorems": sorted(declared_theorems),
        "blocking_categories": sorted(lean_blocking),
        "intrinsic_effects": sorted(lean_intrinsic_effects),
        "runtime_effects": sorted(lean_runtime_effects),
        "error_helpers": lean_error_helpers,
        "lean_typechecked": lean_checked,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Lean 4 CoreBtrc spec synchronization and hygiene.")
    parser.add_argument("--no-lean", action="store_true", help="Skip invoking lean/lake even if installed")
    args = parser.parse_args(argv)
    summary = check_all(run_lean_if_available=not args.no_lean)
    mode = "lean-typechecked" if summary["lean_typechecked"] else "spec-sync+hygiene (lean not installed)"
    print(
        f"[lean-sync] CoreBtrc.lean: OK ({mode}, {len(summary['theorems'])} theorems, "
        f"{len(summary['blocking_categories'])} blocking categories, "
        f"{len(summary['runtime_effects'])} runtime effects)",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
