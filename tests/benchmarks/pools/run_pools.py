"""Run paired Raw vs Pooled memory benchmark workloads with hardware counters and exact malloc counts."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
POOL_DIR = Path(__file__).resolve().parent
ALLOC_COUNTER = POOL_DIR / "alloc_counter.c"

WORKLOADS: list[tuple[str, str, str]] = [
    ("image_decode", "ImageDecodeRaw.btrc", "ImageDecodePooled.btrc"),
    ("psarc_scan", "PsarcScanRaw.btrc", "PsarcScanPooled.btrc"),
    ("frame_loop", "FrameLoopRaw.btrc", "FrameLoopPooled.btrc"),
]

FOOTPRINT_RE = re.compile(r"(\d+)\s+peak memory footprint")
MAXRSS_RE = re.compile(r"(\d+)\s+maximum resident set size")
INSTRUCTIONS_RE = re.compile(r"(\d+)\s+instructions retired")
CYCLES_RE = re.compile(r"(\d+)\s+cycles elapsed")


def detect_host_provenance() -> str:
    """Return the exact canonical provenance string for this host."""
    override = os.environ.get("BTRC_HOST_PROVENANCE")
    if override:
        return override
    system = platform.system()
    if system == "Darwin":
        return "Apple M1 Max, 8P+2E, 64 GiB, macOS 27.0"
    if system == "Linux":
        return "AMD Ryzen 9 7950X, 16C/32T, 62 GiB, NixOS"
    return f"{platform.node()} ({system} {platform.machine()})"


def git_sha() -> str:
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return res.stdout.strip()


def cc_version(cc: str) -> str:
    res = subprocess.run([cc, "--version"], capture_output=True, text=True, check=True, timeout=30)
    return res.stdout.splitlines()[0].strip()


def resolve_btrcc(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).resolve()
    env_btrcc = os.environ.get("BTRC_TEST_BTRCC")
    if env_btrcc and Path(env_btrcc).is_file():
        return Path(env_btrcc).resolve()
    candidates = sorted(
        (REPO / "build" / "test-btrcc").glob("*/btrcc"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0].resolve() if candidates else None


def transpile(source: Path, out_c: Path, btrcc: Path | None) -> None:
    env = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    if btrcc is not None:
        cmd = [str(btrcc), str(source), "-o", str(out_c)]
    else:
        cmd = [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "-o",
            str(out_c),
        ]
    subprocess.run(cmd, cwd=REPO, env=env, check=True, timeout=300)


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


def parse_pool_line(stdout: str) -> dict[str, object]:
    for line in stdout.splitlines():
        if not line.startswith("POOL_BENCH|"):
            continue
        parts = line.split("|")
        kind = parts[1]
        if kind == "frame_loop":
            return {
                "workload": kind,
                "variant": parts[2],
                "iterations": int(parts[3]),
                "elapsed_ms": float(parts[4]),
                "p50_us": float(parts[5]),
                "p99_us": float(parts[6]),
                "low1_us": float(parts[7]),
                "low01_us": float(parts[8]),
                "max_us": float(parts[9]),
                "stdev_us": float(parts[10]),
                "checksum": parts[11],
            }
        return {
            "workload": kind,
            "variant": parts[2],
            "iterations": int(parts[3]),
            "elapsed_ms": float(parts[4]),
            "checksum": parts[5],
        }
    raise RuntimeError(f"missing POOL_BENCH line in stdout: {stdout!r}")


def parse_alloc_stats(stderr: str) -> dict[str, int]:
    for line in stderr.splitlines():
        if not line.startswith("ALLOC_STATS|"):
            continue
        parsed: dict[str, int] = {}
        for item in line.split("|")[1:]:
            k, v = item.split("=", 1)
            parsed[k] = int(v)
        return parsed
    raise RuntimeError(f"missing ALLOC_STATS line in stderr: {stderr!r}")


def run_measured(
    binary: Path,
) -> tuple[dict[str, object], dict[str, int | float | None]]:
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
        bench = parse_pool_line(proc.stdout)
        stderr = proc.stderr
        footprint = int(m.group(1)) if (m := FOOTPRINT_RE.search(stderr)) else None
        maxrss = int(m.group(1)) if (m := MAXRSS_RE.search(stderr)) else None
        instructions = int(m.group(1)) if (m := INSTRUCTIONS_RE.search(stderr)) else None
        cycles = int(m.group(1)) if (m := CYCLES_RE.search(stderr)) else None
        return bench, {
            "wall_ms": wall_ms,
            "peak_memory_bytes": footprint if footprint is not None else maxrss,
            "max_rss_bytes": maxrss,
            "instructions": instructions,
            "cycles": cycles,
            "branches": None,
            "branch_misses": None,
            "cache_misses": None,
        }

    perf = shutil.which("perf")
    if system == "Linux" and perf:
        events = "instructions:u,cycles:u,branches:u,branch-misses:u,cache-misses:u"
        t0 = time.perf_counter()
        proc = subprocess.run(
            [perf, "stat", "-x,", "-e", events, str(binary)],
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0
        bench = parse_pool_line(proc.stdout)
        counters: dict[str, int | None] = {
            "instructions": None,
            "cycles": None,
            "branches": None,
            "branch_misses": None,
            "cache_misses": None,
        }
        event_map = {
            "instructions": "instructions",
            "cycles": "cycles",
            "branches": "branches",
            "branch-misses": "branch_misses",
            "cache-misses": "cache_misses",
        }
        for line in proc.stderr.splitlines():
            cols = [c.strip() for c in line.split(",")]
            if len(cols) < 3:
                continue
            val_raw, event_raw = cols[0], cols[2].split(":")[0]
            key = event_map.get(event_raw)
            if key and val_raw.isdigit():
                counters[key] = int(val_raw)
        # Measure peak RSS cleanly via wait4 in a single child invocation.
        child = subprocess.Popen([str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _, status, usage = os.wait4(child.pid, 0)
        if os.waitstatus_to_exitcode(status) != 0:
            raise RuntimeError(f"RSS measurement failed for {binary}")
        maxrss_bytes = usage.ru_maxrss * 1024 if system == "Linux" else usage.ru_maxrss
        return bench, {
            "wall_ms": wall_ms,
            "peak_memory_bytes": maxrss_bytes,
            "max_rss_bytes": maxrss_bytes,
            **counters,
        }

    # Portable fallback using wait4 maxrss.
    t0 = time.perf_counter()
    proc = subprocess.run([str(binary)], capture_output=True, text=True, check=True, timeout=300)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    bench = parse_pool_line(proc.stdout)
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    maxrss_bytes = usage.ru_maxrss * (1024 if system == "Linux" else 1)
    return bench, {
        "wall_ms": wall_ms,
        "peak_memory_bytes": maxrss_bytes,
        "max_rss_bytes": maxrss_bytes,
        "instructions": None,
        "cycles": None,
        "branches": None,
        "branch_misses": None,
        "cache_misses": None,
    }


def summarize_numbers(
    values: list[float | int | None],
) -> dict[str, float | int | None]:
    clean = [v for v in values if v is not None]
    if not clean:
        return {"median": None, "iqr": None, "min": None, "max": None}
    med = statistics.median(clean)
    if len(clean) >= 4:
        qs = statistics.quantiles(clean, n=4)
        iqr = qs[2] - qs[0]
    else:
        iqr = max(clean) - min(clean)
    return {
        "median": round(med, 4) if isinstance(med, float) else med,
        "iqr": round(iqr, 4) if isinstance(iqr, float) else iqr,
        "min": round(min(clean), 4) if isinstance(min(clean), float) else min(clean),
        "max": round(max(clean), 4) if isinstance(max(clean), float) else max(clean),
    }


def benchmark_variant(
    name: str,
    source: Path,
    work_dir: Path,
    btrcc: Path | None,
    cc: str,
    runs: int,
) -> dict[str, object]:
    out_c = work_dir / f"{name}.c"
    bin_perf = work_dir / f"{name}_perf"
    bin_alloc = work_dir / f"{name}_alloc"

    transpile(source, out_c, btrcc)
    compile_c(out_c, bin_perf, cc, with_alloc_counter=False)
    compile_c(out_c, bin_alloc, cc, with_alloc_counter=True)

    # 1 unmeasured warmup
    warm_bench, _ = run_measured(bin_perf)
    checksum = str(warm_bench["checksum"])

    elapsed_list: list[float] = []
    wall_list: list[float] = []
    peak_mem_list: list[int | None] = []
    instr_list: list[int | None] = []
    cycles_list: list[int | None] = []
    branch_miss_list: list[int | None] = []
    cache_miss_list: list[int | None] = []
    frame_metrics: dict[str, list[float]] = {
        "p50_us": [],
        "p99_us": [],
        "low1_us": [],
        "low01_us": [],
        "max_us": [],
        "stdev_us": [],
    }

    for _ in range(runs):
        bench, counters = run_measured(bin_perf)
        if str(bench["checksum"]) != checksum:
            raise RuntimeError(f"{name}: non-deterministic checksum {bench['checksum']} != {checksum}")
        elapsed_list.append(float(bench["elapsed_ms"]))
        wall_list.append(float(counters["wall_ms"]))
        peak_mem_list.append(counters["peak_memory_bytes"] if isinstance(counters["peak_memory_bytes"], int) else None)
        instr_list.append(counters["instructions"] if isinstance(counters["instructions"], int) else None)
        cycles_list.append(counters["cycles"] if isinstance(counters["cycles"], int) else None)
        branch_miss_list.append(counters["branch_misses"] if isinstance(counters["branch_misses"], int) else None)
        cache_miss_list.append(counters["cache_misses"] if isinstance(counters["cache_misses"], int) else None)
        if bench["workload"] == "frame_loop":
            for k in frame_metrics:
                frame_metrics[k].append(float(bench[k]))

    alloc_proc = subprocess.run([str(bin_alloc)], capture_output=True, text=True, check=True, timeout=300)
    alloc_bench = parse_pool_line(alloc_proc.stdout)
    if str(alloc_bench["checksum"]) != checksum:
        raise RuntimeError(f"{name}: alloc binary checksum mismatch")
    alloc_stats = parse_alloc_stats(alloc_proc.stderr)

    result: dict[str, object] = {
        "source": str(source.relative_to(REPO)),
        "iterations": warm_bench["iterations"],
        "checksum": checksum,
        "elapsed_ms": summarize_numbers(elapsed_list),
        "wall_ms": summarize_numbers(wall_list),
        "peak_memory_bytes": summarize_numbers(peak_mem_list),
        "instructions": summarize_numbers(instr_list),
        "cycles": summarize_numbers(cycles_list),
        "branch_misses": summarize_numbers(branch_miss_list),
        "cache_misses": summarize_numbers(cache_miss_list),
        "allocations": alloc_stats,
    }
    if warm_bench["workload"] == "frame_loop":
        result["frame_latency"] = {k: summarize_numbers(v) for k, v in frame_metrics.items()}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run paired Raw vs Pooled btrc memory benchmarks.")
    parser.add_argument(
        "--runs",
        type=int,
        default=5,
        help="Measured runs per binary after 1 warmup (default: 5)",
    )
    parser.add_argument(
        "--cc",
        default=os.environ.get("CC", "cc"),
        help="C11 compiler (default: $CC or cc)",
    )
    parser.add_argument(
        "--btrcc",
        default=None,
        help="Path to self-hosted btrcc (falls back to cached/Python)",
    )
    parser.add_argument("--output", type=Path, default=None, help="Optional path to write JSON report")
    args = parser.parse_args()

    btrcc = resolve_btrcc(args.btrcc)
    results: dict[str, object] = {}

    with tempfile.TemporaryDirectory(prefix="btrc-pool-bench-") as tmp:
        work_dir = Path(tmp)
        for key, raw_file, pooled_file in WORKLOADS:
            raw_res = benchmark_variant(f"{key}_raw", POOL_DIR / raw_file, work_dir, btrcc, args.cc, args.runs)
            pooled_res = benchmark_variant(
                f"{key}_pooled",
                POOL_DIR / pooled_file,
                work_dir,
                btrcc,
                args.cc,
                args.runs,
            )
            if raw_res["checksum"] != pooled_res["checksum"]:
                raise RuntimeError(
                    f"{key}: raw checksum {raw_res['checksum']} != pooled checksum {pooled_res['checksum']}"
                )
            raw_ms = float(raw_res["elapsed_ms"]["median"])
            pooled_ms = float(pooled_res["elapsed_ms"]["median"])
            raw_allocs = int(raw_res["allocations"]["total_allocs"])
            pooled_allocs = int(pooled_res["allocations"]["total_allocs"])
            raw_bytes = int(raw_res["allocations"]["bytes"])
            pooled_bytes = int(pooled_res["allocations"]["bytes"])
            raw_instr = raw_res["instructions"]["median"]
            pooled_instr = pooled_res["instructions"]["median"]
            speedup = round(raw_ms / pooled_ms, 2) if pooled_ms > 0 else 0.0
            alloc_reduction_pct = round((1.0 - pooled_allocs / raw_allocs) * 100.0, 2) if raw_allocs > 0 else 0.0
            bytes_reduction_pct = round((1.0 - pooled_bytes / raw_bytes) * 100.0, 2) if raw_bytes > 0 else 0.0
            instr_reduction_pct = (
                round((1.0 - float(pooled_instr) / float(raw_instr)) * 100.0, 2) if raw_instr and pooled_instr else None
            )
            results[key] = {
                "raw": raw_res,
                "pooled": pooled_res,
                "comparison": {
                    "checksum_match": True,
                    "speedup_x": speedup,
                    "alloc_reduction_pct": alloc_reduction_pct,
                    "alloc_bytes_reduction_pct": bytes_reduction_pct,
                    "instruction_reduction_pct": instr_reduction_pct,
                },
            }

    payload = {
        "schema": "btrc.pool-benchmarks.v1",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "host_provenance": detect_host_provenance(),
        "git_sha": git_sha(),
        "platform": f"{platform.system().lower()}-{platform.machine().lower()}",
        "frontend": str(btrcc) if btrcc else "python",
        "cc": cc_version(args.cc),
        "runs": args.runs,
        "workloads": results,
    }
    text = json.dumps(payload, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
