"""Time one frame of a virtual list and a virtual grid at 100,000 and 1,000,000 rows.

Each frame scrolls 37 points, builds the visible rows, solves the layout and
records commands. Reports p50, p95 and p99 frame time in microseconds, the
rows and elements built per frame, and heap allocations per steady-state
frame, counted as in run_ui_frame.py: the same program runs twice with
different frame counts and the difference in allocations is divided by the
difference in frames.

Usage: python3 tests/benchmarks/ui/run_ui_virtual.py [--btrcc PATH] [--cc CC] [--json PATH]

Exits 1 when a steady-state frame allocates.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
UI_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(REPO))
from tests.benchmarks.pools.run_pools import (  # noqa: E402
    cc_version,
    compile_c,
    detect_host_provenance,
    git_sha,
    parse_alloc_stats,
    resolve_btrcc,
    transpile,
)

CASES = (("list", 100000), ("list", 1000000), ("grid", 100000), ("grid", 1000000))
TIMED_FRAMES = 2000
ALLOC_FRAMES = (100, 600)


def parse_frame_line(stdout: str) -> dict[str, float | int]:
    for line in stdout.splitlines():
        if line.startswith("UI_VIRTUAL|"):
            parts = line.split("|")
            return {
                "kind": parts[1],
                "rows": int(parts[2]),
                "frames": int(parts[3]),
                "p50_us": float(parts[4]),
                "p95_us": float(parts[5]),
                "p99_us": float(parts[6]),
                "max_us": float(parts[7]),
                "built_rows": int(parts[8]),
                "elements": int(parts[9]),
                "commands": int(parts[10]),
            }
    raise RuntimeError(f"missing UI_VIRTUAL line in stdout: {stdout!r}")


def run(binary: Path, kind: str, rows: int, frames: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), kind, str(rows), str(frames)],
        capture_output=True,
        text=True,
        check=True,
        timeout=600,
    )


def allocations_per_frame(binary: Path, kind: str, rows: int) -> float:
    low, high = ALLOC_FRAMES
    first = parse_alloc_stats(run(binary, kind, rows, low).stderr)["total_allocs"]
    second = parse_alloc_stats(run(binary, kind, rows, high).stderr)["total_allocs"]
    return (second - first) / (high - low)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--btrcc",
        help="btrcc binary (default: BTRC_TEST_BTRCC, build/test-btrcc, then btrcpy)",
    )
    parser.add_argument("--cc", default=os.environ.get("CC", "cc"))
    parser.add_argument("--json", type=Path, help="write the results here")
    args = parser.parse_args()
    cc = shutil.which(args.cc) or args.cc
    btrcc = resolve_btrcc(args.btrcc)

    with tempfile.TemporaryDirectory(prefix="btrc-ui-virtual-") as scratch:
        work = Path(scratch)
        generated = work / "UIVirtual.c"
        transpile(UI_DIR / "UIVirtual.btrc", generated, btrcc)
        timed = work / "UIVirtual"
        counted = work / "UIVirtualCounted"
        compile_c(generated, timed, cc, with_alloc_counter=False)
        compile_c(generated, counted, cc, with_alloc_counter=True)

        results = []
        for kind, rows in CASES:
            measured = parse_frame_line(run(timed, kind, rows, TIMED_FRAMES).stdout)
            measured["allocations_per_frame"] = allocations_per_frame(counted, kind, rows)
            results.append(measured)

    load = os.getloadavg()
    report = {
        "benchmark": "ui_virtual",
        "host": detect_host_provenance(),
        "load_average": [round(value, 2) for value in load],
        "commit": git_sha(),
        "compiler": str(btrcc) if btrcc else "btrcpy",
        "cc": cc_version(cc),
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "results": results,
    }
    print(f"host: {report['host']}; load average {load[0]:.2f} {load[1]:.2f} {load[2]:.2f}")
    print("kind        rows  frames   p50 us   p95 us   p99 us   max us  rows built  elements  allocs/frame")
    for row in results:
        print(
            f"{row['kind']:<4}  {row['rows']:>8}  {row['frames']:>6}  {row['p50_us']:>7.0f}  {row['p95_us']:>7.0f}"
            f"  {row['p99_us']:>7.0f}  {row['max_us']:>7.0f}  {row['built_rows']:>10}  {row['elements']:>8}"
            f"  {row['allocations_per_frame']:>12.2f}"
        )
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")

    failed = False
    for row in results:
        if row["allocations_per_frame"] > 0:
            print(
                f"FAIL: a {row['kind']} of {row['rows']} rows allocates {row['allocations_per_frame']} times per frame"
            )
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
