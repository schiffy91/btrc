"""Run Tier 1 CBMC bounded model checking harnesses against src/runtime/ C11 modules."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CBMC_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(REPO))
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog


@dataclass(frozen=True)
class ProofCase:
    name: str
    source: str
    target: str
    unwind: int
    extra_flags: tuple[str, ...] = ()
    bundle: str | None = None
    prefer_bitwuzla: bool = False


STRINGS_HELPER_ROOTS: frozenset[str] = frozenset(
    {
        "__btrc_string_adopt",
        "__btrc_string_retain",
        "__btrc_string_release",
        "__btrc_string_live_count",
        "__btrc_string_length",
    }
)

CYCLES_HELPER_ROOTS: frozenset[str] = frozenset(
    {
        "__btrc_arc_retain_local",
        "__btrc_arc_release_acyclic_local",
        "__btrc_arc_release_stack",
        "__btrc_suspect_locked",
        "__btrc_forget_suspect",
    }
)

CYCLES_FULL_HELPER_ROOTS: frozenset[str] = frozenset(
    {
        "__btrc_arc_retain",
        "__btrc_arc_release",
        "__btrc_arc_replace_edge",
        "__btrc_arc_release_edge",
        "__btrc_arc_adopt_edge",
        "__btrc_flush_cycles",
        "__btrc_cycle_state_cleanup",
        "__btrc_error_guard",
        "__btrc_error_raise",
    }
)

CASES: tuple[ProofCase, ...] = (
    ProofCase(
        name="errors",
        source="errors_harness.c",
        target="src/runtime/core/errors.c",
        unwind=36,
    ),
    ProofCase(
        name="errors_proof",
        source="errors_proof.c",
        target="src/runtime/core/errors.c (exhaustive bounds + nested guard)",
        unwind=36,
    ),
    ProofCase(
        name="utf8",
        source="utf8_harness.c",
        target="src/runtime/windows-win32/windows_utf.h",
        unwind=8,
    ),
    ProofCase(
        name="utf8_proof",
        source="utf8_proof.c",
        target="src/runtime/core/os.c + windows_utf.h (strict UTF-8 soundness/completeness)",
        unwind=8,
        bundle="os_utf8",
    ),
    ProofCase(
        name="strings",
        source="strings_harness.c",
        target="src/runtime/core/strings.c",
        unwind=4,
        extra_flags=(
            "--slice-formula",
            "--object-bits",
            "10",
            "--unwindset",
            "__btrc_string_shard_acquire.0:1,__btrc_string_shard_acquire.1:2,"
            "__btrc_string_slot.0:2,__btrc_string_shard_resize.0:2,__btrc_string_shard_resize.1:3,"
            "__btrc_string_length.0:4,__btrc_string_live_count.0:2",
        ),
        bundle="strings",
        prefer_bitwuzla=True,
    ),
    ProofCase(
        name="strings_proof",
        source="strings_proof.c",
        target="src/runtime/core/strings.c (multi-string probe, resize, retirement)",
        unwind=5,
        extra_flags=("--slice-formula", "--object-bits", "10"),
        bundle="strings",
        prefer_bitwuzla=True,
    ),
    ProofCase(
        name="cycles_arc",
        source="cycles_arc_harness.c",
        target="src/runtime/core/cycles.c (ARC fast paths + stack release)",
        unwind=10,
        extra_flags=("--slice-formula", "--object-bits", "10"),
        bundle="cycles",
    ),
    ProofCase(
        name="cycles_suspects",
        source="cycles_suspects_harness.c",
        target="src/runtime/core/cycles.c (suspect hash table + rehash + forget)",
        unwind=4,
        extra_flags=("--slice-formula", "--object-bits", "10"),
        bundle="cycles",
        prefer_bitwuzla=True,
    ),
    ProofCase(
        name="cycles_proof",
        source="cycles_proof.c",
        target="src/runtime/core/cycles.c (N<=6 cyclic graphs + reentrant drain)",
        unwind=12,
        extra_flags=("--slice-formula", "--object-bits", "10"),
        bundle="cycles_full",
        prefer_bitwuzla=True,
    ),
)

BASE_FLAGS = (
    "--c11",
    "--bounds-check",
    "--pointer-check",
    "--div-by-zero-check",
    "--signed-overflow-check",
    "--memory-leak-check",
    "--unwinding-assertions",
)


def write_strings_bundle(include_dir: Path) -> Path:
    """Materialize dependency-ordered string registry helpers with bounded shard dimensions."""
    catalog = RuntimeHelperCatalog()
    rows = catalog.definitions_for(STRINGS_HELPER_ROOTS)
    parts = ["/* Auto-materialized from src/runtime/core/strings.c for bounded CBMC verification. */\n"]
    for row in rows:
        src = row.c_source
        src = src.replace(
            "#define __BTRC_STRING_SHARD_COUNT 256",
            "#define __BTRC_STRING_SHARD_COUNT 1",
        )
        src = src.replace(
            "#define __BTRC_STRING_INLINE_BUCKETS 8",
            "#define __BTRC_STRING_INLINE_BUCKETS 2",
        )
        src = src.replace(
            "void* result = realloc(ptr, size);",
            "void* result = ptr ? realloc(ptr, size) : malloc(size);",
        )
        src = src.replace(
            "return (size_t)((bits >> 14) % (uintptr_t)buckets);",
            "assert(buckets != 0 && (buckets & (buckets - 1)) == 0); "
            "return (size_t)((bits >> 14) & ((uintptr_t)buckets - 1));",
        )
        parts.append(f"/* helper: {row.name} */\n{src}\n")
    bundle = include_dir / "strings_runtime_bundle.h"
    bundle.write_text("".join(parts), encoding="utf-8")
    return bundle


def write_cycles_bundle(include_dir: Path) -> Path:
    """Materialize dependency-ordered ARC/cycle runtime helpers with bounded table dimensions."""
    catalog = RuntimeHelperCatalog()
    rows = catalog.definitions_for(CYCLES_HELPER_ROOTS)
    parts = ["/* Auto-materialized from src/runtime/core/cycles.c for bounded CBMC verification. */\n"]
    for row in rows:
        src = row.c_source
        src = src.replace("#define __BTRC_ARC_STRIPE_COUNT 64", "#define __BTRC_ARC_STRIPE_COUNT 2")
        src = src.replace(
            "#define __BTRC_ARC_SLOT_LOCK_STRIPES 512",
            "#define __BTRC_ARC_SLOT_LOCK_STRIPES 4",
        )
        src = src.replace(
            "return capacity ? capacity * 2 : 256;",
            "return capacity ? capacity * 2 : 4;",
        )
        src = src.replace(
            "return capacity ? capacity * 2 : 64;",
            "return capacity ? capacity * 2 : 4;",
        )
        src = src.replace("int cap = 256;", "int cap = 4;")
        parts.append(f"/* helper: {row.name} */\n{src}\n")
    bundle = include_dir / "cycles_runtime_bundle.h"
    bundle.write_text("".join(parts), encoding="utf-8")
    return bundle


def write_cycles_full_bundle(include_dir: Path) -> Path:
    """Materialize full cycle-collector runtime helpers with bounded table dimensions."""
    catalog = RuntimeHelperCatalog()
    rows = catalog.definitions_for(CYCLES_FULL_HELPER_ROOTS)
    parts = ["/* Auto-materialized from src/runtime/core/cycles.c + errors.c for cycle proofs. */\n"]
    for row in rows:
        src = row.c_source
        src = src.replace("#define __BTRC_ARC_STRIPE_COUNT 64", "#define __BTRC_ARC_STRIPE_COUNT 2")
        src = src.replace(
            "#define __BTRC_ARC_SLOT_LOCK_STRIPES 512",
            "#define __BTRC_ARC_SLOT_LOCK_STRIPES 4",
        )
        src = src.replace(
            "return capacity ? capacity * 2 : 256;",
            "return capacity ? capacity * 2 : 4;",
        )
        src = src.replace(
            "return capacity ? capacity * 2 : 64;",
            "return capacity ? capacity * 2 : 4;",
        )
        src = src.replace("int cap = 256;", "int cap = 4;")
        parts.append(f"/* helper: {row.name} */\n{src}\n")
    bundle = include_dir / "cycles_full_runtime_bundle.h"
    bundle.write_text("".join(parts), encoding="utf-8")
    return bundle


def write_os_utf8_bundle(include_dir: Path) -> Path:
    """Extract __btrc_utf8_to_wide_strict verbatim from src/runtime/core/os.c for portable proof."""
    os_c = (REPO / "src/runtime/core/os.c").read_text(encoding="utf-8")
    start_marker = "static wchar_t* __btrc_utf8_to_wide_strict(const char* text) {"
    end_marker = "#endif\nstatic FILE* __btrc_fopen_utf8"
    start = os_c.index(start_marker)
    end = os_c.index(end_marker, start)
    fn_source = os_c[start:end].rstrip() + "\n"
    bundle = include_dir / "os_utf8_runtime_bundle.h"
    bundle.write_text(
        "/* Auto-extracted verbatim from src/runtime/core/os.c for UTF-8 proof. */\n" + fn_source,
        encoding="utf-8",
    )
    return bundle


def run_case(cbmc: str, case: ProofCase, include_dir: Path, has_bitwuzla: bool) -> dict[str, object]:
    src = CBMC_DIR / case.source
    cmd = [cbmc, *BASE_FLAGS]
    if case.prefer_bitwuzla:
        if not has_bitwuzla:
            raise SystemExit(
                f"proof '{case.name}' requires bitwuzla on PATH (run inside `nix shell nixpkgs#cbmc nixpkgs#bitwuzla`)"
            )
        cmd.append("--bitwuzla")
    cmd.extend(["--unwind", str(case.unwind)])
    if case.bundle is not None:
        cmd.append(f"-I{include_dir}")
    cmd.extend(case.extra_flags)
    cmd.append(str(src))
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=120)
        returncode = proc.returncode
        combined = proc.stdout + "\n" + proc.stderr
    except subprocess.TimeoutExpired as exc:
        returncode = 124
        out_s = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_s = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        combined = f"TIMEOUT after 120s\n{out_s}\n{err_s}"
    elapsed_s = round(time.perf_counter() - t0, 3)
    verified = returncode == 0 and "VERIFICATION SUCCESSFUL" in combined
    summary_line = next(
        (line.strip() for line in reversed(combined.splitlines()) if line.startswith("** ")),
        "",
    )
    tail = "\n".join(line for line in combined.splitlines()[-25:] if line.strip())
    return {
        "name": case.name,
        "source": str(src.relative_to(REPO)),
        "target": case.target,
        "solver": "bitwuzla" if case.prefer_bitwuzla else "minisat",
        "unwind": case.unwind,
        "returncode": returncode,
        "verified": verified,
        "properties": summary_line,
        "elapsed_s": elapsed_s,
        "summary_tail": tail,
    }


def smoke_c11(cc: str, selected: list[ProofCase], include_dir: Path) -> int:
    for case in selected:
        src = CBMC_DIR / case.source
        out = include_dir / f"{case.name}_smoke"
        cmd = [cc, "-std=c11", "-Wall", "-Wextra", "-Wno-unused-function", "-Werror"]
        if case.bundle is not None:
            cmd.append(f"-I{include_dir}")
        cmd.extend([str(src), "-o", str(out)])
        subprocess.run(cmd, cwd=REPO, check=True, timeout=120)
        subprocess.run([str(out)], cwd=REPO, check=True, timeout=60)
        print(f"[c11-smoke] {case.name} ({case.target}): OK", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Tier 1 CBMC proofs for btrc runtime C11 code.")
    parser.add_argument("--only", nargs="*", help="Subset of proof names to run")
    parser.add_argument(
        "--c11-smoke",
        action="store_true",
        help="Compile and run harnesses natively with strict C11",
    )
    parser.add_argument("--cc", default="cc", help="C11 compiler for --c11-smoke")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args()

    selected = [c for c in CASES if not args.only or c.name in args.only]

    with tempfile.TemporaryDirectory(prefix="btrc-cbmc-") as tmp:
        include_dir = Path(tmp)
        bundles = {c.bundle for c in selected}
        if "strings" in bundles:
            write_strings_bundle(include_dir)
        if "cycles" in bundles:
            write_cycles_bundle(include_dir)
        if "cycles_full" in bundles:
            write_cycles_full_bundle(include_dir)
        if "os_utf8" in bundles:
            write_os_utf8_bundle(include_dir)

        if args.c11_smoke:
            return smoke_c11(args.cc, selected, include_dir)

        cbmc = shutil.which("cbmc")
        if not cbmc:
            raise SystemExit("cbmc not found on PATH (run inside `nix shell nixpkgs#cbmc nixpkgs#bitwuzla`)")
        has_bitwuzla = shutil.which("bitwuzla") is not None
        version_proc = subprocess.run([cbmc, "--version"], capture_output=True, text=True, check=True, timeout=30)
        cbmc_version = version_proc.stdout.strip()

        results = []
        all_ok = True
        for case in selected:
            res = run_case(cbmc, case, include_dir, has_bitwuzla)
            results.append(res)
            status = "VERIFIED" if res["verified"] else "FAILED"
            props = f" ({res['properties']})" if res["properties"] else ""
            print(
                f"[cbmc] {case.name} ({case.target}): {status} in {res['elapsed_s']}s{props}",
                flush=True,
            )
            if not res["verified"]:
                all_ok = False
                print(res["summary_tail"], flush=True)

        payload = {
            "schema": "btrc.cbmc-proofs.v1",
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "cbmc_version": cbmc_version,
            "platform": f"{platform.system().lower()}-{platform.machine().lower()}",
            "all_verified": all_ok,
            "proofs": [{k: v for k, v in r.items() if k != "summary_tail"} for r in results],
        }
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
