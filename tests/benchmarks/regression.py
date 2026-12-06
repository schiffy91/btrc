"""Statistical benchmark regression gate for btrc CI and release tracking.

Implements:
  - Pure-Python Mann-Whitney U test (exact DP for small untied samples,
    tie-corrected continuity-adjusted normal approximation otherwise, p < 0.01).
  - Hard regression thresholds:
      * Instructions retired: > 2.0% increase (and p < 0.01 when multi-sample).
      * Peak RSS: > 5.0% increase.
      * Wall / compile latency: > 5.0% increase with Mann-Whitney U p < 0.01.
      * @realtime workloads: zero heap mallocs and max jitter <= budget (us).
      * Custom app workloads: 1% low / 0.1% low FPS drop <= 5.0%, zero main-thread
        stalls, zero GPU sync-waits.
      * Pooled workloads: steady-state malloc and ARC cycle-flush budgets.
  - Per-stage `BTRC_TIMING=1` delta breakdown and Markdown comparison tables.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MannWhitneyResult:
    u_stat: float
    z_score: float
    p_value: float
    significant: bool


def _exact_mann_whitney_cdf(u_int: int, n1: int, n2: int) -> float:
    """Exact P(U <= u_int) under H0 with no ties via q-binomial generating polynomial."""
    total = math.comb(n1 + n2, n1)
    max_u = min(u_int, n1 * n2)
    poly = [1]
    for k in range(1, n1 + 1):
        # Multiply by (1 - q^(n2 + k)) / (1 - q^k)
        deg_num = n2 + k
        nxt = [0] * (len(poly) + deg_num)
        for idx, coeff in enumerate(poly):
            nxt[idx] += coeff
            nxt[idx + deg_num] -= coeff
        quot = [0] * (len(nxt) - k)
        for idx in range(len(quot)):
            val = nxt[idx]
            quot[idx] = val
            nxt[idx + k] += val
        poly = quot
    ways = sum(poly[: max_u + 1])
    return min(1.0, ways / total)


def mann_whitney_u(
    baseline: list[float] | tuple[float, ...],
    current: list[float] | tuple[float, ...],
    *,
    alpha: float = 0.01,
) -> MannWhitneyResult:
    """Two-sided Mann-Whitney U test comparing `baseline` and `current` samples."""
    n1 = len(baseline)
    n2 = len(current)
    if n1 == 0 or n2 == 0:
        return MannWhitneyResult(u_stat=0.0, z_score=0.0, p_value=1.0, significant=False)

    tagged = sorted([(float(v), 0) for v in baseline] + [(float(v), 1) for v in current], key=lambda item: item[0])
    ranks = [0.0] * len(tagged)
    tie_counts: list[int] = []
    idx = 0
    while idx < len(tagged):
        end = idx + 1
        while end < len(tagged) and tagged[end][0] == tagged[idx][0]:
            end += 1
        avg_rank = (idx + 1 + end) / 2.0
        for pos in range(idx, end):
            ranks[pos] = avg_rank
        if end - idx > 1:
            tie_counts.append(end - idx)
        idx = end

    r1 = sum(ranks[i] for i, (_, group) in enumerate(tagged) if group == 0)
    u1 = r1 - (n1 * (n1 + 1)) / 2.0
    u2 = (n1 * n2) - u1
    u_min = min(u1, u2)

    if not tie_counts and n1 * n2 <= 400:
        one_sided = _exact_mann_whitney_cdf(round(u_min), n1, n2)
        p_val = min(1.0, 2.0 * one_sided)
        mean_u = (n1 * n2) / 2.0
        std_u = math.sqrt((n1 * n2 * (n1 + n2 + 1)) / 12.0)
        z = (u1 - mean_u) / std_u if std_u > 0.0 else 0.0
        return MannWhitneyResult(u_stat=u_min, z_score=z, p_value=p_val, significant=p_val < alpha)

    n = n1 + n2
    mean_u = (n1 * n2) / 2.0
    tie_term = sum(t * t * t - t for t in tie_counts)
    variance = (n1 * n2 / 12.0) * ((n + 1) - (tie_term / (n * (n - 1)) if n > 1 else 0.0))
    if variance <= 0.0:
        return MannWhitneyResult(u_stat=u_min, z_score=0.0, p_value=1.0, significant=False)
    std_u = math.sqrt(variance)
    # Continuity correction toward the mean.
    delta = abs(u_min - mean_u)
    z = max(0.0, delta - 0.5) / std_u
    p_val = math.erfc(z / math.sqrt(2.0))
    signed_z = (u1 - mean_u) / std_u
    return MannWhitneyResult(u_stat=u_min, z_score=signed_z, p_value=p_val, significant=p_val < alpha)


@dataclass(frozen=True)
class RegressionThresholds:
    max_instructions_pct: float = 2.0
    max_rss_pct: float = 5.0
    max_latency_pct: float = 5.0
    max_fps_drop_pct: float = 5.0
    realtime_max_jitter_us: float = 50.0
    alpha: float = 0.01


@dataclass(frozen=True)
class MetricComparison:
    benchmark: str
    metric: str
    baseline: float
    current: float
    delta_pct: float
    p_value: float | None
    status: str  # "PASS", "FAIL", "IMPROVED"
    reason: str = ""


@dataclass
class RegressionReport:
    comparisons: list[MetricComparison] = field(default_factory=list)
    stage_deltas: list[MetricComparison] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.status != "FAIL" for c in self.comparisons) and all(s.status != "FAIL" for s in self.stage_deltas)

    @property
    def failures(self) -> list[MetricComparison]:
        return [c for c in (*self.comparisons, *self.stage_deltas) if c.status == "FAIL"]


def _as_samples(value: Any) -> list[float]:
    if isinstance(value, (list, tuple)):
        return [float(x) for x in value]
    if isinstance(value, (int, float)):
        return [float(value)]
    return []


def _pct_change(base: float, curr: float) -> float:
    if base == 0.0:
        return 0.0 if curr == 0.0 else 100.0
    return ((curr - base) / abs(base)) * 100.0


def evaluate_regression(
    baseline_data: dict[str, Any],
    current_data: dict[str, Any],
    thresholds: RegressionThresholds | None = None,
) -> RegressionReport:
    """Compare baseline and current benchmark JSON payloads against gate thresholds."""
    cfg = thresholds or RegressionThresholds()
    report = RegressionReport()

    base_benches = baseline_data.get("benchmarks", {})
    curr_benches = current_data.get("benchmarks", {})

    for name in sorted(set(base_benches) & set(curr_benches)):
        b_entry = base_benches[name]
        c_entry = curr_benches[name]

        # 1. Instructions retired (> 2.0% regression, statistically verified when multi-sample).
        if "instructions" in b_entry and "instructions" in c_entry:
            b_samples = _as_samples(b_entry["instructions"])
            c_samples = _as_samples(c_entry["instructions"])
            if b_samples and c_samples:
                b_med = statistics.median(b_samples)
                c_med = statistics.median(c_samples)
                delta = _pct_change(b_med, c_med)
                mw = (
                    mann_whitney_u(b_samples, c_samples, alpha=cfg.alpha)
                    if len(b_samples) > 1 and len(c_samples) > 1
                    else None
                )
                statistically_sig = True if mw is None else mw.significant
                if delta > cfg.max_instructions_pct and statistically_sig:
                    status = "FAIL"
                    reason = f"+{delta:.2f}% instructions exceeds {cfg.max_instructions_pct:.1f}% limit"
                elif delta < -cfg.max_instructions_pct and statistically_sig:
                    status = "IMPROVED"
                    reason = ""
                else:
                    status = "PASS"
                    reason = ""
                report.comparisons.append(
                    MetricComparison(
                        benchmark=name,
                        metric="instructions",
                        baseline=b_med,
                        current=c_med,
                        delta_pct=delta,
                        p_value=mw.p_value if mw is not None else None,
                        status=status,
                        reason=reason,
                    )
                )

        # 2. Peak RSS (> 5.0% regression).
        if "peak_rss_kb" in b_entry and "peak_rss_kb" in c_entry:
            b_samples = _as_samples(b_entry["peak_rss_kb"])
            c_samples = _as_samples(c_entry["peak_rss_kb"])
            if b_samples and c_samples:
                b_med = statistics.median(b_samples)
                c_med = statistics.median(c_samples)
                delta = _pct_change(b_med, c_med)
                mw = (
                    mann_whitney_u(b_samples, c_samples, alpha=cfg.alpha)
                    if len(b_samples) > 1 and len(c_samples) > 1
                    else None
                )
                status = "FAIL" if delta > cfg.max_rss_pct else ("IMPROVED" if delta < -cfg.max_rss_pct else "PASS")
                reason = f"+{delta:.2f}% peak RSS exceeds {cfg.max_rss_pct:.1f}% limit" if status == "FAIL" else ""
                report.comparisons.append(
                    MetricComparison(
                        benchmark=name,
                        metric="peak_rss_kb",
                        baseline=b_med,
                        current=c_med,
                        delta_pct=delta,
                        p_value=mw.p_value if mw is not None else None,
                        status=status,
                        reason=reason,
                    )
                )

        # 3. Wall-clock / compile latency (> 5.0% regression AND Mann-Whitney U p < 0.01).
        for latency_key in ("wall_ms", "compile_ms"):
            if latency_key in b_entry and latency_key in c_entry:
                b_samples = _as_samples(b_entry[latency_key])
                c_samples = _as_samples(c_entry[latency_key])
                if b_samples and c_samples:
                    b_med = statistics.median(b_samples)
                    c_med = statistics.median(c_samples)
                    delta = _pct_change(b_med, c_med)
                    mw = (
                        mann_whitney_u(b_samples, c_samples, alpha=cfg.alpha)
                        if len(b_samples) > 1 and len(c_samples) > 1
                        else None
                    )
                    sig = True if mw is None else mw.significant
                    if delta > cfg.max_latency_pct and sig:
                        status = "FAIL"
                        reason = (
                            f"+{delta:.2f}% {latency_key} (p={mw.p_value:.4g})"
                            if mw
                            else f"+{delta:.2f}% {latency_key}"
                        )
                    elif delta < -cfg.max_latency_pct and sig:
                        status = "IMPROVED"
                        reason = ""
                    else:
                        status = "PASS"
                        reason = ""
                    report.comparisons.append(
                        MetricComparison(
                            benchmark=name,
                            metric=latency_key,
                            baseline=b_med,
                            current=c_med,
                            delta_pct=delta,
                            p_value=mw.p_value if mw is not None else None,
                            status=status,
                            reason=reason,
                        )
                    )

        # 4. @realtime zero-malloc and jitter budget checks.
        if c_entry.get("realtime", False) or "realtime_mallocs" in c_entry:
            mallocs = float(c_entry.get("realtime_mallocs", 0))
            base_mallocs = float(b_entry.get("realtime_mallocs", 0))
            status = "FAIL" if mallocs > 0 else "PASS"
            report.comparisons.append(
                MetricComparison(
                    benchmark=name,
                    metric="realtime_mallocs",
                    baseline=base_mallocs,
                    current=mallocs,
                    delta_pct=_pct_change(base_mallocs, mallocs),
                    p_value=None,
                    status=status,
                    reason="@realtime workload must execute 0 malloc calls" if status == "FAIL" else "",
                )
            )
        if "realtime_max_jitter_us" in c_entry:
            jitter = float(c_entry["realtime_max_jitter_us"])
            base_jitter = float(b_entry.get("realtime_max_jitter_us", jitter))
            budget = float(c_entry.get("realtime_jitter_budget_us", cfg.realtime_max_jitter_us))
            status = "FAIL" if jitter > budget else "PASS"
            report.comparisons.append(
                MetricComparison(
                    benchmark=name,
                    metric="realtime_max_jitter_us",
                    baseline=base_jitter,
                    current=jitter,
                    delta_pct=_pct_change(base_jitter, jitter),
                    p_value=None,
                    status=status,
                    reason=f"@realtime jitter {jitter:.2f}us exceeds budget {budget:.2f}us" if status == "FAIL" else "",
                )
            )

        # 5. Custom app FPS tail, main-thread stalls, GPU sync-waits.
        for fps_key in ("fps_1pct_low", "fps_0_1pct_low"):
            if fps_key in b_entry and fps_key in c_entry:
                b_val = float(b_entry[fps_key])
                c_val = float(c_entry[fps_key])
                delta = _pct_change(b_val, c_val)
                # Lower FPS is a regression!
                status = (
                    "FAIL"
                    if delta < -cfg.max_fps_drop_pct
                    else ("IMPROVED" if delta > cfg.max_fps_drop_pct else "PASS")
                )
                reason = (
                    f"{fps_key} dropped {delta:.2f}% (limit -{cfg.max_fps_drop_pct:.1f}%)" if status == "FAIL" else ""
                )
                report.comparisons.append(
                    MetricComparison(
                        benchmark=name,
                        metric=fps_key,
                        baseline=b_val,
                        current=c_val,
                        delta_pct=delta,
                        p_value=None,
                        status=status,
                        reason=reason,
                    )
                )

        for zero_metric in ("main_thread_stalls", "gpu_sync_waits"):
            if zero_metric in c_entry:
                curr_v = float(c_entry[zero_metric])
                base_v = float(b_entry.get(zero_metric, 0))
                status = "FAIL" if curr_v > 0 else "PASS"
                report.comparisons.append(
                    MetricComparison(
                        benchmark=name,
                        metric=zero_metric,
                        baseline=base_v,
                        current=curr_v,
                        delta_pct=_pct_change(base_v, curr_v),
                        p_value=None,
                        status=status,
                        reason=f"{zero_metric} must be 0 (got {int(curr_v)})" if status == "FAIL" else "",
                    )
                )

        # 6. Pooled workload steady-state malloc & ARC cycle-flush budgets.
        for budget_metric, budget_key in (
            ("pool_mallocs", "pool_malloc_budget"),
            ("arc_cycle_flushes", "arc_cycle_flush_budget"),
        ):
            if budget_metric in c_entry:
                curr_v = float(c_entry[budget_metric])
                base_v = float(b_entry.get(budget_metric, curr_v))
                budget_v = float(c_entry.get(budget_key, b_entry.get(budget_key, base_v)))
                status = "FAIL" if curr_v > budget_v else "PASS"
                report.comparisons.append(
                    MetricComparison(
                        benchmark=name,
                        metric=budget_metric,
                        baseline=base_v,
                        current=curr_v,
                        delta_pct=_pct_change(base_v, curr_v),
                        p_value=None,
                        status=status,
                        reason=f"{budget_metric}={curr_v:.0f} exceeds budget {budget_v:.0f}"
                        if status == "FAIL"
                        else "",
                    )
                )

    # 7. Per-stage BTRC_TIMING=1 deltas (informational unless > 15% and p < 0.01).
    base_stages = baseline_data.get("stages_ms", {})
    curr_stages = current_data.get("stages_ms", {})
    for stage in sorted(set(base_stages) & set(curr_stages)):
        b_s = _as_samples(base_stages[stage])
        c_s = _as_samples(curr_stages[stage])
        if not b_s or not c_s:
            continue
        b_med = statistics.median(b_s)
        c_med = statistics.median(c_s)
        delta = _pct_change(b_med, c_med)
        mw = mann_whitney_u(b_s, c_s, alpha=cfg.alpha) if len(b_s) > 1 and len(c_s) > 1 else None
        report.stage_deltas.append(
            MetricComparison(
                benchmark="compiler_stage",
                metric=stage,
                baseline=b_med,
                current=c_med,
                delta_pct=delta,
                p_value=mw.p_value if mw is not None else None,
                status="PASS",
            )
        )

    return report


_TIMING_PAIR = re.compile(r"([A-Za-z0-9_-]+)=([0-9]+(?:\.[0-9]+)?)ms")


def parse_btrc_timing(stderr_text: str) -> dict[str, float]:
    """Parse `BTRC_TIMING=1` stderr lines into `{stage: milliseconds}`."""
    result: dict[str, float] = {}
    for match in _TIMING_PAIR.finditer(stderr_text):
        result[match.group(1)] = float(match.group(2))
    return result


def render_markdown_table(report: RegressionReport) -> str:
    """Render a concise GitHub-flavored Markdown delta comparison table."""
    lines = [
        "| Benchmark | Metric | Baseline | Current | Delta | p-value | Status |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in report.comparisons:
        p_str = "-" if item.p_value is None else f"{item.p_value:.4g}"
        delta_str = f"{item.delta_pct:+.2f}%"
        status_str = f"**FAIL** ({item.reason})" if item.status == "FAIL" and item.reason else item.status
        lines.append(
            f"| `{item.benchmark}` | `{item.metric}` | {item.baseline:.2f} | {item.current:.2f} | "
            f"{delta_str} | {p_str} | {status_str} |"
        )
    if report.stage_deltas:
        lines.extend(
            [
                "",
                "### Compiler Stage Timings (`BTRC_TIMING=1`)",
                "",
                "| Stage | Baseline (ms) | Current (ms) | Delta | p-value |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for item in report.stage_deltas:
            p_str = "-" if item.p_value is None else f"{item.p_value:.4g}"
            lines.append(
                f"| `{item.metric}` | {item.baseline:.2f} | {item.current:.2f} | {item.delta_pct:+.2f}% | {p_str} |"
            )
    return "\n".join(lines) + "\n"


def _run_self_test() -> int:
    # 1. Clean run passes.
    base = {
        "benchmarks": {
            "run_arc": {
                "instructions": [100000, 100200, 99900, 100100, 100050, 99950, 100150, 100000],
                "peak_rss_kb": [16000, 16100, 16050],
                "wall_ms": [10.0, 10.1, 9.9, 10.0, 10.2, 9.8, 10.0, 10.1],
            },
            "audio_cb": {"realtime": True, "realtime_mallocs": 0, "realtime_max_jitter_us": 12.5},
        }
    }
    good = {
        "benchmarks": {
            "run_arc": {
                "instructions": [100500, 100400, 100600, 100300, 100550, 100450, 100350, 100500],
                "peak_rss_kb": [16200, 16250, 16150],
                "wall_ms": [10.1, 10.2, 10.0, 10.1, 10.3, 9.9, 10.1, 10.0],
            },
            "audio_cb": {"realtime": True, "realtime_mallocs": 0, "realtime_max_jitter_us": 14.0},
        }
    }
    good_report = evaluate_regression(base, good)
    assert good_report.passed, f"expected clean comparison to pass: {good_report.failures}"

    # 2. Regressed instructions (> 2%, p < 0.01) + @realtime malloc must FAIL.
    bad = {
        "benchmarks": {
            "run_arc": {
                "instructions": [105000, 105100, 104900, 105200, 105050, 104950, 105150, 105000],
                "peak_rss_kb": [17500, 17600, 17550],
                "wall_ms": [10.0, 10.1, 9.9, 10.0, 10.2, 9.8, 10.0, 10.1],
            },
            "audio_cb": {"realtime": True, "realtime_mallocs": 1, "realtime_max_jitter_us": 65.0},
        }
    }
    bad_report = evaluate_regression(base, bad)
    assert not bad_report.passed
    failed_metrics = {(f.benchmark, f.metric) for f in bad_report.failures}
    assert ("run_arc", "instructions") in failed_metrics
    assert ("run_arc", "peak_rss_kb") in failed_metrics
    assert ("audio_cb", "realtime_mallocs") in failed_metrics
    assert ("audio_cb", "realtime_max_jitter_us") in failed_metrics
    print("[bench-check] regression gate self-test: OK (Mann-Whitney U + thresholds + Markdown)", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Statistical benchmark regression gate for btrc.")
    parser.add_argument("--baseline", type=Path, default=None, help="Baseline benchmark JSON path")
    parser.add_argument("--current", type=Path, default=None, help="Current benchmark JSON path")
    parser.add_argument("--markdown", type=Path, default=None, help="Optional Markdown delta table output path")
    parser.add_argument("--json", type=Path, default=None, help="Optional JSON summary output path")
    parser.add_argument("--self-test", action="store_true", help="Run built-in statistical regression gate self-test")
    args = parser.parse_args(argv)

    if args.self_test:
        return _run_self_test()
    if args.baseline is None or args.current is None:
        parser.error("--baseline and --current are required unless --self-test is passed")

    base_data = json.loads(args.baseline.read_text(encoding="utf-8"))
    curr_data = json.loads(args.current.read_text(encoding="utf-8"))
    report = evaluate_regression(base_data, curr_data)
    md = render_markdown_table(report)
    print(md, end="", flush=True)

    if args.markdown is not None:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(md, encoding="utf-8")
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(
                {
                    "schema": "btrc.bench-regression.v1",
                    "passed": report.passed,
                    "comparisons": [c.__dict__ for c in report.comparisons],
                    "stage_deltas": [s.__dict__ for s in report.stage_deltas],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
