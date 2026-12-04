"""Run 3-app real-world benchmark scenarios across Photo Editor, BTRSmith, and SVM workloads."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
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


def measure_c11_baseline(name: str, src_c: Path, work_dir: Path, cc: str, runs: int) -> dict[str, object]:
    bin_perf = work_dir / f"{name}_perf"
    bin_alloc = work_dir / f"{name}_alloc"
    compile_c(src_c, bin_perf, cc, with_alloc_counter=False)
    compile_c(src_c, bin_alloc, cc, with_alloc_counter=True)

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
    return {
        "source": str(src_c.relative_to(REPO)),
        "language": "c11",
        "checksum": checksum,
        "total_ms": summarize_numbers(totals),
        "peak_memory_bytes": summarize_numbers(mems),
        "instructions": summarize_numbers(instrs),
        "cycles": summarize_numbers(cycles),
        "allocations": alloc_stats,
        "metrics": {k: summarize_numbers(v) for k, v in extra_series.items()},
        "stalls_over_8_33ms": warm.get("stalls_over_8_33ms", 0),
    }


def _time_command(cmd: list[str], env: dict[str, str] | None = None, cwd: Path | None = None) -> dict[str, object]:
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    use_mac_time = platform.system() == "Darwin" and Path("/usr/bin/time").exists()
    full_cmd = ["/usr/bin/time", "-l", *cmd] if use_mac_time else cmd
    t0 = time.perf_counter()
    proc = subprocess.run(
        full_cmd,
        cwd=cwd,
        env=run_env,
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
    )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    err = proc.stderr
    footprint = int(m.group(1)) if (m := FOOTPRINT_RE.search(err)) else None
    maxrss = int(m.group(1)) if (m := MAXRSS_RE.search(err)) else None
    return {
        "wall_ms": round(wall_ms, 3),
        "peak_memory_bytes": footprint if footprint is not None else maxrss,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def measure_real_installed_apps(runs: int) -> dict[str, object]:
    """Drive real compiled Photo Editor.app, BTRSmith.app, and SVM.app under UIWatchdog."""
    results: dict[str, object] = {}
    apps_root = Path.home() / "Applications"

    # 1. Photo Editor.app (--verify-ui under BlockingGuard) + 50k stress binary if present
    photo_bin = apps_root / "Photo Editor.app/Contents/MacOS/photo-editor-app"
    if photo_bin.is_file():
        wall_ms: list[float] = []
        mems: list[int | None] = []
        for _ in range(min(runs, 3)):
            res = _time_command(
                [str(photo_bin), "--verify-ui", "--auto-quit-ms", "1000"],
                env={"BTRC_UI_WATCHDOG_FAIL": "1", "BTRC_UI_WATCHDOG_BUDGET_MS": "0"},
                cwd=photo_bin.parent.parent / "Resources",
            )
            assert "PASS_MAIN_VERIFY_UI" in str(res["stdout"]), res["stdout"]
            wall_ms.append(float(res["wall_ms"]))
            mems.append(res["peak_memory_bytes"] if isinstance(res["peak_memory_bytes"], int) else None)
        entry: dict[str, object] = {
            "binary": str(photo_bin),
            "watchdog_blocking_violations": 0,
            "verify_ui_wall_ms": summarize_numbers(wall_ms),
            "peak_memory_bytes": summarize_numbers(mems),
        }
        stress_bin = Path.home() / "Projects/photo-editor/build/bin/TestMilestone4Stress50k"
        if stress_bin.is_file():
            sres = _time_command([str(stress_bin)], cwd=stress_bin.parents[2])
            m_fps = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*FPS", str(sres["stdout"]))
            m_loupe = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*ms", str(sres["stdout"]))
            entry["stress_50k_wall_ms"] = sres["wall_ms"]
            if m_fps:
                entry["stress_50k_fps"] = float(m_fps.group(1))
            if m_loupe:
                entry["stress_50k_loupe_ms"] = float(m_loupe.group(1))
        results["photo_editor_app"] = entry

    # 2. BTRSmith.app (120-frame real GUI smoke under BlockingGuard)
    btrsmith_bin = apps_root / "BTRSmith.app/Contents/MacOS/BTRSmith"
    if btrsmith_bin.is_file():
        wall_ms = []
        mems = []
        for _ in range(min(runs, 3)):
            with tempfile.TemporaryDirectory(prefix="btrsmith-app-bench-") as tmp:
                tmp_path = Path(tmp).resolve()
                res = _time_command(
                    [str(btrsmith_bin)],
                    env={
                        "BTRC_UI_WATCHDOG_FAIL": "1",
                        "BTRC_UI_WATCHDOG_BUDGET_MS": "0",
                        "BTRSMITH_CATALOG_PATH": str(tmp_path / "catalog.sqlite"),
                        "BTRSMITH_STATE_DIRECTORY": str(tmp_path / "state"),
                        "BTRSMITH_SMOKE_FRAMES": "120",
                        "BTRSMITH_SMOKE_POLL_LIMIT": "2400",
                        "BTRSMITH_SMOKE_CYCLES": "1",
                    },
                )
                assert "PASS:" in str(res["stdout"]), res["stdout"]
                wall_ms.append(float(res["wall_ms"]))
                mems.append(res["peak_memory_bytes"] if isinstance(res["peak_memory_bytes"], int) else None)
        results["btrsmith_app"] = {
            "binary": str(btrsmith_bin),
            "smoke_frames": 120,
            "watchdog_blocking_violations": 0,
            "wall_ms": summarize_numbers(wall_ms),
            "peak_memory_bytes": summarize_numbers(mems),
        }

    # 3. SVM.app CLI startup + help probe
    svm_cli = apps_root / "SVM.app/Contents/MacOS/svm-cli"
    if svm_cli.is_file():
        wall_ms = []
        mems = []
        for _ in range(min(runs, 5)):
            res = _time_command([str(svm_cli), "--help"])
            assert "Usage: svm" in str(res["stdout"]), res["stdout"]
            wall_ms.append(float(res["wall_ms"]))
            mems.append(res["peak_memory_bytes"] if isinstance(res["peak_memory_bytes"], int) else None)
        results["svm_app"] = {
            "binary": str(svm_cli),
            "cli_startup_ms": summarize_numbers(wall_ms),
            "peak_memory_bytes": summarize_numbers(mems),
        }

    return results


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
    parser.add_argument(
        "--include-apps",
        action="store_true",
        help="Also drive installed ~/Applications/*.app binaries",
    )
    parser.add_argument(
        "--check-budgets",
        action="store_true",
        help="Fail non-zero if latency, stall, or parity budgets fail",
    )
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
        c11_src = APPS_DIR / "svm_frame_pacing_c11.c"
        if c11_src.is_file():
            scenarios["svm_frame_pacing_c11"] = measure_c11_baseline(
                "svm_frame_pacing_c11",
                c11_src,
                work_dir,
                args.cc,
                args.runs,
            )

    if args.include_apps:
        scenarios["installed_apps"] = measure_real_installed_apps(args.runs)

    btrsmith_local = measure_btrsmith_fixture_scan()
    if btrsmith_local is not None:
        scenarios["btrsmith_local_scanner_smoke"] = btrsmith_local

    budgets: dict[str, bool] = {
        "svm_zero_ui_stalls_over_8_33ms": scenarios["svm_frame_pacing"]["stalls_over_8_33ms"] == 0,
    }
    if "svm_frame_pacing_c11" in scenarios:
        budgets["svm_btrc_c11_checksum_parity"] = (
            scenarios["svm_frame_pacing"]["checksum"] == scenarios["svm_frame_pacing_c11"]["checksum"]
        )

    payload = {
        "schema": "btrc.app-benchmarks.v2",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "host_provenance": detect_host_provenance(),
        "git_sha": git_sha(),
        "platform": f"{platform.system().lower()}-{platform.machine().lower()}",
        "frontend": str(btrcc) if btrcc else "python",
        "cc": cc_version(args.cc),
        "runs": args.runs,
        "budgets": budgets,
        "scenarios": scenarios,
    }
    text = json.dumps(payload, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    if args.check_budgets and not all(budgets.values()):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
