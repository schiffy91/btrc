"""Run Tier 2 GenMC weak-memory concurrency proofs and C11 pthread stress checks."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENMC_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class ConcurrencyCase:
    name: str
    source: str
    target: str
    genmc_flags: tuple[str, ...] = ("--rc11",)


CASES: tuple[ConcurrencyCase, ...] = (
    ConcurrencyCase(
        name="spsc",
        source="spsc_proof.c",
        target="src/stdlib/Media/Realtime/SPSC.btrc (C11 acquire/release SPSC ring)",
    ),
    ConcurrencyCase(
        name="mpsc",
        source="mpsc_proof.c",
        target="src/stdlib/Media/Realtime/MPSC.btrc (single sequence ring + 32-bit wraparound)",
    ),
    ConcurrencyCase(
        name="concurrent_queue",
        source="concurrent_queue_proof.c",
        target="src/stdlib/System/Concurrency/ConcurrentQueue.btrc (MPMC + retiring/activeOps teardown)",
    ),
)


def run_host_stress(cc: str, selected: list[ConcurrencyCase], *, tsan: bool = False) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="btrc-genmc-") as tmp:
        out_dir = Path(tmp)
        for case in selected:
            src = GENMC_DIR / case.source
            exe = out_dir / f"{case.name}_stress"
            cmd = [cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread"]
            if tsan:
                cmd.append("-fsanitize=thread")
            cmd.extend([str(src), "-o", str(exe)])
            t0 = time.perf_counter()
            subprocess.run(cmd, cwd=REPO, check=True, timeout=120)
            subprocess.run([str(exe)], cwd=REPO, check=True, timeout=120)
            elapsed = round(time.perf_counter() - t0, 3)
            print(f"[c11-concurrency] {case.name} ({case.target}): OK in {elapsed}s", flush=True)
            results.append(
                {
                    "name": case.name,
                    "source": str(src.relative_to(REPO)),
                    "target": case.target,
                    "mode": "tsan-stress" if tsan else "c11-stress",
                    "verified": True,
                    "elapsed_s": elapsed,
                }
            )
    return results


def run_genmc(genmc: str, selected: list[ConcurrencyCase]) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for case in selected:
        src = GENMC_DIR / case.source
        cmd = [genmc, *case.genmc_flags, "-DGENMC=1", "--", str(src)]
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=300)
        elapsed = round(time.perf_counter() - t0, 3)
        combined = proc.stdout + "\n" + proc.stderr
        ok = proc.returncode == 0 and "No errors were detected" in combined
        status = "VERIFIED" if ok else "FAILED"
        print(f"[genmc] {case.name} ({case.target}): {status} in {elapsed}s", flush=True)
        if not ok:
            print(combined, flush=True)
        results.append(
            {
                "name": case.name,
                "source": str(src.relative_to(REPO)),
                "target": case.target,
                "mode": "genmc-rc11",
                "verified": ok,
                "returncode": proc.returncode,
                "elapsed_s": elapsed,
            }
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Tier 2 GenMC / C11 concurrency proofs.")
    parser.add_argument("--only", nargs="*", help="Subset of proof names to run")
    parser.add_argument(
        "--host-stress",
        action="store_true",
        help="Compile and run multi-threaded C11 atomics stress tests on this host",
    )
    parser.add_argument("--tsan", action="store_true", help="Enable -fsanitize=thread with --host-stress")
    parser.add_argument("--cc", default=shutil.which("clang") or "cc", help="C11 compiler for --host-stress")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args()

    selected = [c for c in CASES if not args.only or c.name in args.only]
    genmc = None if args.host_stress else shutil.which("genmc")
    if genmc:
        results = run_genmc(genmc, selected)
    else:
        if not args.host_stress:
            print("[genmc] genmc not on PATH; running native C11 multi-threaded stress verification", flush=True)
        results = run_host_stress(args.cc, selected, tsan=args.tsan)

    all_ok = all(bool(r["verified"]) for r in results)
    payload = {
        "schema": "btrc.concurrency-proofs.v1",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "platform": f"{platform.system().lower()}-{platform.machine().lower()}",
        "all_verified": all_ok,
        "proofs": results,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
