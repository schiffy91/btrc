"""Time one drawn-UI frame (build, solve, record) at 1,000 and 10,000 elements.

Reports p50, p95 and p99 frame time in microseconds and heap allocations per
steady-state frame. Allocations come from the pools benchmark's counter: the
same program runs twice with different frame counts, and the difference in
allocation calls divided by the difference in frames is the per-frame count,
so start-up and warm-up allocations cancel out.

Usage: python3 tests/benchmarks/ui/run_ui_frame.py [--btrcc PATH] [--cc CC] [--json PATH]

Exits 1 when a steady-state frame allocates, and prints a note when the
1,000-element p95 is above the 500 microsecond target.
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

SIZES = (1000, 10000)
TIMED_FRAMES = {1000: 2000, 10000: 400}
ALLOC_FRAMES = (100, 600)
P95_TARGET_US = 500.0


def parse_frame_line(stdout: str) -> dict[str, float | int]:
    for line in stdout.splitlines():
        if line.startswith("UI_FRAME|"):
            parts = line.split("|")
            return {
                "elements": int(parts[1]),
                "frames": int(parts[2]),
                "p50_us": float(parts[3]),
                "p95_us": float(parts[4]),
                "p99_us": float(parts[5]),
                "max_us": float(parts[6]),
                "commands": int(parts[7]),
            }
    raise RuntimeError(f"missing UI_FRAME line in stdout: {stdout!r}")


def run(binary: Path, elements: int, frames: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), str(elements), str(frames)],
        capture_output=True,
        text=True,
        check=True,
        timeout=600,
    )


def allocations_per_frame(binary: Path, elements: int) -> float:
    low, high = ALLOC_FRAMES
    first = parse_alloc_stats(run(binary, elements, low).stderr)["total_allocs"]
    second = parse_alloc_stats(run(binary, elements, high).stderr)["total_allocs"]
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

    with tempfile.TemporaryDirectory(prefix="btrc-ui-frame-") as scratch:
        work = Path(scratch)
        generated = work / "UIFrame.c"
        transpile(UI_DIR / "UIFrame.btrc", generated, btrcc)
        timed = work / "UIFrame"
        counted = work / "UIFrameCounted"
        compile_c(generated, timed, cc, with_alloc_counter=False)
        compile_c(generated, counted, cc, with_alloc_counter=True)

        results = []
        for size in SIZES:
            measured = parse_frame_line(run(timed, size, TIMED_FRAMES[size]).stdout)
            measured["allocations_per_frame"] = allocations_per_frame(counted, size)
            results.append(measured)

    load = os.getloadavg()
    report = {
        "benchmark": "ui_frame",
        "host": detect_host_provenance(),
        "load_average": [round(value, 2) for value in load],
        "commit": git_sha(),
        "compiler": str(btrcc) if btrcc else "btrcpy",
        "cc": cc_version(cc),
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "results": results,
    }
    print(
        f"host: {report['host']}; load average {load[0]:.2f} {load[1]:.2f} {load[2]:.2f}"
    )
    print("elements  frames   p50 us   p95 us   p99 us   max us  allocs/frame")
    for row in results:
        print(
            f"{row['elements']:>8}  {row['frames']:>6}  {row['p50_us']:>7.0f}  {row['p95_us']:>7.0f}"
            f"  {row['p99_us']:>7.0f}  {row['max_us']:>7.0f}  {row['allocations_per_frame']:>12.2f}"
        )
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")

    failed = False
    for row in results:
        if row["allocations_per_frame"] > 0:
            print(
                f"FAIL: {row['elements']} elements allocate {row['allocations_per_frame']} times per frame"
            )
            failed = True
    small = results[0]
    if small["p95_us"] > P95_TARGET_US:
        print(
            f"NOTE: p95 {small['p95_us']:.0f} us at {small['elements']} elements is above {P95_TARGET_US:.0f} us"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
