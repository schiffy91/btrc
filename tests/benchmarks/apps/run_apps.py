"""Run 3-app real-world benchmark scenarios across Photo Editor, BTRSmith, and SVM workloads."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
APPS_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(REPO))
from tests.benchmarks.pools.run_pools import (
    ALLOC_COUNTER,
    CYCLES_RE,
    FOOTPRINT_RE,
    INSTRUCTIONS_RE,
    MAXRSS_RE,
    cc_version,
    detect_host_provenance,
    git_sha,
    parse_alloc_stats,
    resolve_btrcc,
    summarize_numbers,
    transpile,
)


def compile_c(src_c: Path, output: Path, cc: str, with_alloc_counter: bool) -> None:
    cmd = [cc, "-std=c11", "-O2", "-DNDEBUG", str(src_c)]
    if with_alloc_counter:
        cmd.append(str(ALLOC_COUNTER))
        if platform.system() == "Linux":
            cmd.extend(
                [
                    "-Wl,--wrap=malloc",
                    "-Wl,--wrap=calloc",
                    "-Wl,--wrap=realloc",
                    "-Wl,--wrap=free",
                ]
            )
    cmd.extend(["-lm", "-lpthread", "-o", str(output)])
    subprocess.run(cmd, cwd=REPO, check=True, timeout=300)


def parse_app_line(stdout: str) -> dict[str, object]:
    for line in stdout.splitlines():
        if not line.startswith("APP_BENCH|"):
            continue
        p = line.split("|")
        if p[1] == "photo_jpeg_decode":
            return {
                "workload": p[1],
                "dimensions": p[2],
                "encoded_bytes": int(p[3]),
                "iterations": int(p[4]),
                "total_ms": float(p[5]),
                "p50_ms": float(p[6]),
                "p99_ms": float(p[7]),
                "max_ms": float(p[8]),
                "mpix_per_sec": float(p[9]),
                "checksum": p[10],
            }
        if p[1] == "svm_frame_pacing":
            return {
                "workload": p[1],
                "frames": int(p[2]),
                "total_ms": float(p[3]),
                "p50_us": float(p[4]),
                "p99_us": float(p[5]),
                "low1_us": float(p[6]),
                "low01_us": float(p[7]),
                "max_us": float(p[8]),
                "stdev_us": float(p[9]),
                "stalls_over_8_33ms": int(p[10]),
                "skipped_refreshes": int(p[11]),
                "applied_refreshes": int(p[12]),
                "checksum": p[13],
            }
    raise RuntimeError(f"missing APP_BENCH line in stdout: {stdout!r}")


def run_once(binary: Path) -> tuple[dict[str, object], dict[str, int | float | None]]:
    system = platform.system()
    if system == "Darwin" and Path("/usr/bin/time").exists():
        t0 = time.perf_counter()
        proc = subprocess.run(
            ["/usr/bin/time", "-l", str(binary)],
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0
        parsed = parse_app_line(proc.stdout)
        err = proc.stderr
        footprint = int(m.group(1)) if (m := FOOTPRINT_RE.search(err)) else None
        maxrss = int(m.group(1)) if (m := MAXRSS_RE.search(err)) else None
        instr = int(m.group(1)) if (m := INSTRUCTIONS_RE.search(err)) else None
        cycles = int(m.group(1)) if (m := CYCLES_RE.search(err)) else None
        return parsed, {
            "wall_ms": wall_ms,
            "peak_memory_bytes": footprint if footprint is not None else maxrss,
            "instructions": instr,
            "cycles": cycles,
        }
    perf = shutil.which("perf")
    if system == "Linux" and perf:
        t0 = time.perf_counter()
        proc = subprocess.run(
            [
                perf,
                "stat",
                "-x,",
                "-e",
                "instructions:u,cycles:u,branch-misses:u,cache-misses:u",
                str(binary),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0
        parsed = parse_app_line(proc.stdout)
        counters: dict[str, int | None] = {"instructions": None, "cycles": None}
        for line in proc.stderr.splitlines():
            cols = [c.strip() for c in line.split(",")]
            if len(cols) >= 3 and cols[0].isdigit():
                ev = cols[2].split(":")[0]
                if ev in counters:
                    counters[ev] = int(cols[0])
        child = subprocess.Popen([str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _, status, usage = os.wait4(child.pid, 0)
        if os.waitstatus_to_exitcode(status) != 0:
            raise RuntimeError(f"RSS probe failed for {binary}")
        return parsed, {
            "wall_ms": wall_ms,
            "peak_memory_bytes": usage.ru_maxrss * 1024,
            **counters,
        }
    t0 = time.perf_counter()
    proc = subprocess.run([str(binary)], capture_output=True, text=True, check=True, timeout=300)
    return parse_app_line(proc.stdout), {
        "wall_ms": (time.perf_counter() - t0) * 1000.0,
        "peak_memory_bytes": None,
        "instructions": None,
        "cycles": None,
    }


def measure_btrc_app(
    name: str, source: Path, work_dir: Path, btrcc: Path | None, cc: str, runs: int
) -> dict[str, object]:
    out_c = work_dir / f"{name}.c"
    bin_perf = work_dir / f"{name}_perf"
    bin_alloc = work_dir / f"{name}_alloc"
    transpile(source, out_c, btrcc)
    compile_c(out_c, bin_perf, cc, with_alloc_counter=False)
    compile_c(out_c, bin_alloc, cc, with_alloc_counter=True)

    warm, _ = run_once(bin_perf)
    checksum = str(warm["checksum"])

    totals: list[float] = []
    mems: list[int | None] = []
    instrs: list[int | None] = []
    cycles: list[int | None] = []
    extra_series: dict[str, list[float]] = {}
    for _ in range(runs):
        parsed, counters = run_once(bin_perf)
        if str(parsed["checksum"]) != checksum:
            raise RuntimeError(f"{name}: checksum drift")
        totals.append(float(parsed["total_ms"]))
        mems.append(counters["peak_memory_bytes"] if isinstance(counters["peak_memory_bytes"], int) else None)
        instrs.append(counters["instructions"] if isinstance(counters["instructions"], int) else None)
        cycles.append(counters["cycles"] if isinstance(counters["cycles"], int) else None)
        for k, v in parsed.items():
            if isinstance(v, float) and k != "total_ms":
                extra_series.setdefault(k, []).append(v)

    alloc_proc = subprocess.run([str(bin_alloc)], capture_output=True, text=True, check=True, timeout=300)
    alloc_stats = parse_alloc_stats(alloc_proc.stderr)
    out: dict[str, object] = {
        "source": str(source.relative_to(REPO)),
        "checksum": checksum,
        "total_ms": summarize_numbers(totals),
        "peak_memory_bytes": summarize_numbers(mems),
        "instructions": summarize_numbers(instrs),
        "cycles": summarize_numbers(cycles),
        "allocations": alloc_stats,
        "metrics": {k: summarize_numbers(v) for k, v in extra_series.items()},
    }
    for static_key in (
        "dimensions",
        "encoded_bytes",
        "iterations",
        "frames",
        "stalls_over_8_33ms",
        "skipped_refreshes",
        "applied_refreshes",
    ):
        if static_key in warm:
            out[static_key] = warm[static_key]
    return out


def measure_btrsmith_fixture_scan() -> dict[str, object] | None:
    """Measure compiled BTRSmith parallel scanner test binary if present on macOS host."""
    btrsmith_test = Path("/Users/alexanderschiffhauer/.cache/btrsmith/build/tests/TestLibraryScanner")
    if not btrsmith_test.is_file():
        return None
    times: list[float] = []
    for _ in range(5):
        t0 = time.perf_counter()
        subprocess.run([str(btrsmith_test)], capture_output=True, check=True, timeout=300)
        times.append((time.perf_counter() - t0) * 1000.0)
    return {
        "binary": str(btrsmith_test),
        "wall_ms": {
            "median": round(statistics.median(times), 3),
            "min": round(min(times), 3),
            "max": round(max(times), 3),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 3-app real-world btrc benchmark scenarios.")
    parser.add_argument("--runs", type=int, default=5, help="Measured runs per workload after 1 warmup")
    parser.add_argument("--cc", default=os.environ.get("CC", "cc"), help="C11 compiler")
    parser.add_argument("--btrcc", default=None, help="Path to self-hosted btrcc")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args()

    btrcc = resolve_btrcc(args.btrcc)
    scenarios: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="btrc-app-bench-") as tmp:
        work_dir = Path(tmp)
        scenarios["photo_jpeg_decode"] = measure_btrc_app(
            "photo_jpeg_decode",
            APPS_DIR / "PhotoJpegDecodeBench.btrc",
            work_dir,
            btrcc,
            args.cc,
            args.runs,
        )
        scenarios["svm_frame_pacing"] = measure_btrc_app(
            "svm_frame_pacing",
            APPS_DIR / "SvmFramePacingBench.btrc",
            work_dir,
            btrcc,
            args.cc,
            args.runs,
        )

    btrsmith_local = measure_btrsmith_fixture_scan()
    if btrsmith_local is not None:
        scenarios["btrsmith_local_scanner_smoke"] = btrsmith_local

    payload = {
        "schema": "btrc.app-benchmarks.v1",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "host_provenance": detect_host_provenance(),
        "git_sha": git_sha(),
        "platform": f"{platform.system().lower()}-{platform.machine().lower()}",
        "frontend": str(btrcc) if btrcc else "python",
        "cc": cc_version(args.cc),
        "runs": args.runs,
        "scenarios": scenarios,
    }
    text = json.dumps(payload, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
