"""Unit tests for the statistical benchmark regression gate (tests/benchmarks/regression.py)."""

from __future__ import annotations

from tests.benchmarks.regression import (
    RegressionThresholds,
    evaluate_regression,
    mann_whitney_u,
    parse_btrc_timing,
    render_markdown_table,
)


def test_mann_whitney_u_separates_shifted_vs_overlapping_samples() -> None:
    base = [100.0, 101.0, 99.5, 100.5, 100.2, 99.8, 100.1, 100.3]
    shifted = [106.0, 107.0, 105.5, 106.5, 106.2, 105.8, 106.1, 106.3]
    same = [100.1, 99.9, 100.4, 99.6, 100.2, 100.0, 99.8, 100.3]

    sig = mann_whitney_u(base, shifted, alpha=0.01)
    assert sig.significant
    assert sig.p_value < 0.01

    nosig = mann_whitney_u(base, same, alpha=0.01)
    assert not nosig.significant
    assert nosig.p_value > 0.1


def test_mann_whitney_u_handles_ties_and_large_samples() -> None:
    base = [10.0] * 12 + [11.0] * 12
    shifted = [13.0] * 12 + [14.0] * 12
    res = mann_whitney_u(base, shifted, alpha=0.01)
    assert res.significant
    assert res.p_value < 1e-6


def test_evaluate_regression_catches_all_gate_violations() -> None:
    baseline = {
        "benchmarks": {
            "codec": {
                "instructions": [100000, 100100, 99900, 100050, 99950, 100020, 99980, 100010],
                "peak_rss_kb": [20000, 20050, 19950],
                "wall_ms": [20.0, 20.1, 19.9, 20.0, 20.2, 19.8, 20.0, 20.1],
            },
            "audio_rt": {
                "realtime": True,
                "realtime_mallocs": 0,
                "realtime_max_jitter_us": 10.0,
            },
            "editor_app": {
                "fps_1pct_low": 60.0,
                "fps_0_1pct_low": 58.0,
                "main_thread_stalls": 0,
                "gpu_sync_waits": 0,
            },
            "pooled_decode": {
                "pool_mallocs": 2,
                "pool_malloc_budget": 2,
                "arc_cycle_flushes": 0,
                "arc_cycle_flush_budget": 0,
            },
        },
        "stages_ms": {"lex": [1.0, 1.1, 0.9], "parse": [2.0, 2.1, 1.9]},
    }
    regressed = {
        "benchmarks": {
            "codec": {
                "instructions": [103500, 103600, 103400, 103550, 103450, 103520, 103480, 103510],
                "peak_rss_kb": [21500, 21550, 21450],
                "wall_ms": [22.0, 22.1, 21.9, 22.0, 22.2, 21.8, 22.0, 22.1],
            },
            "audio_rt": {
                "realtime": True,
                "realtime_mallocs": 1,
                "realtime_max_jitter_us": 75.0,
            },
            "editor_app": {
                "fps_1pct_low": 55.0,
                "fps_0_1pct_low": 52.0,
                "main_thread_stalls": 2,
                "gpu_sync_waits": 1,
            },
            "pooled_decode": {
                "pool_mallocs": 5,
                "pool_malloc_budget": 2,
                "arc_cycle_flushes": 1,
                "arc_cycle_flush_budget": 0,
            },
        },
        "stages_ms": {"lex": [1.2, 1.3, 1.1], "parse": [2.1, 2.2, 2.0]},
    }

    report = evaluate_regression(baseline, regressed, RegressionThresholds())
    assert not report.passed
    failed = {(c.benchmark, c.metric) for c in report.failures}
    expected = {
        ("codec", "instructions"),
        ("codec", "peak_rss_kb"),
        ("codec", "wall_ms"),
        ("audio_rt", "realtime_mallocs"),
        ("audio_rt", "realtime_max_jitter_us"),
        ("editor_app", "fps_1pct_low"),
        ("editor_app", "fps_0_1pct_low"),
        ("editor_app", "main_thread_stalls"),
        ("editor_app", "gpu_sync_waits"),
        ("pooled_decode", "pool_mallocs"),
        ("pooled_decode", "arc_cycle_flushes"),
    }
    assert expected <= failed

    markdown = render_markdown_table(report)
    assert "| Benchmark | Metric | Baseline | Current | Delta | p-value | Status |" in markdown
    assert "`codec`" in markdown
    assert "### Compiler Stage Timings" in markdown


def test_parse_btrc_timing_extracts_stage_durations() -> None:
    sample = "btrc timing: lex=1.25ms parse=3.50ms analyze=12.40ms lower=5.10ms optimize=4.20ms emit=2.05ms\n"
    parsed = parse_btrc_timing(sample)
    assert parsed == {
        "lex": 1.25,
        "parse": 3.5,
        "analyze": 12.4,
        "lower": 5.1,
        "optimize": 4.2,
        "emit": 2.05,
    }
