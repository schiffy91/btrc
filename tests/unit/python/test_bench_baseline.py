"""Contracts of the benchmark suite's baseline comparison."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.benchmarks.baseline import PEAK_FLOOR, Baseline, Finding
from tests.benchmarks.main import main
from tests.benchmarks.perf import TimingReport
from tests.benchmarks.suite import PROGRAMS, Peak, Program, Suite, Workload

ROOT = Path(__file__).resolve().parents[3]


def test_benchmark_rejects_even_a_line_ending_difference_in_emitted_c(tmp_path: Path, monkeypatch) -> None:
    reference = "int main(void) { return 0; }\n"
    emitted = reference.replace("\n", "\r\n").encode()
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, emitted, b""))
    monkeypatch.setattr(Suite, "_reference", lambda self, program: (1.0, reference))
    suite = Suite(Path("btrcc"), ["cc"], 1, tmp_path)
    with pytest.raises(RuntimeError, match="emitted different C"):
        suite._program(Program("Example", tmp_path / "Example.btrc"), {})
    assert (tmp_path / "Example.c").read_bytes() == emitted
    assert (tmp_path / "Example.reference.c").read_bytes() == reference.encode()


def test_metric_kinds_are_declared_by_the_name() -> None:
    assert Baseline.metric_kind("btrcc.compile.BenchHello_ms") == "ms"
    assert Baseline.metric_kind("run.RunArc_cpu_ms") == "ms"
    assert Baseline.metric_kind("c.BenchHello.bytes") == "bytes"
    assert Baseline.metric_kind("c.BenchHello.lines") == "lines"
    assert Baseline.metric_kind("c.BenchHello.parity") == "parity"
    assert Baseline.metric_kind("btrcc.phase.BenchHello.lower_ms") == "info"
    assert Baseline.metric_kind("btrcc.compile.BenchHello_peak") == "peak"
    assert Baseline.metric_kind("btrcc.workload.BTRSmith_peak") == "peak"
    with pytest.raises(ValueError):
        Baseline.metric_kind("btrcc.compile.BenchHello")


def test_platform_key_names_operating_system_and_architecture_family() -> None:
    key = Baseline.platform_key()
    system, _, machine = key.partition("-")
    assert system in {"darwin", "linux", "win32"}
    assert machine in {"arm64", "x86_64"} or machine


def test_compare_applies_kind_tolerances_and_flags_regressions() -> None:
    recorded = {"a.compile_ms": 100.0, "c.a.bytes": 1000, "c.a.parity": 1, "run.b_ms": 50.0, "btrcc.phase.a.x_ms": 1.0}
    current = {
        "a.compile_ms": 134.0,
        "c.a.bytes": 1040,
        "c.a.parity": 0,
        "run.b_ms": 30.0,
        "new.metric_ms": 1.0,
        "btrcc.phase.a.x_ms": 9.0,
    }
    findings = {finding.name: finding for finding in Baseline.compare(current, recorded)}
    assert findings["a.compile_ms"].status == "ok"  # inside the 35 % timing slack
    assert findings["c.a.bytes"].status == "regression"  # sizes only get 3 %
    assert findings["c.a.parity"].status == "regression"  # booleans must match exactly
    assert findings["run.b_ms"].status == "improvement"
    assert findings["new.metric_ms"].status == "new"
    assert findings["btrcc.phase.a.x_ms"].status == "ok"  # attribution only, never gates
    tightened = {finding.name: finding for finding in Baseline.compare(current, recorded, tolerance_ms=0.1)}
    assert tightened["a.compile_ms"].status == "regression"
    assert all(finding.status == "new" for finding in Baseline.compare(current, None))


def test_reported_timings_never_fail_but_sizes_parity_and_peaks_still_do() -> None:
    recorded = {"a.compile_ms": 100.0, "c.a.bytes": 1000, "c.a.parity": 1, "b.compile_peak": 50 << 20}
    current = {"a.compile_ms": 200.0, "c.a.bytes": 1000, "c.a.parity": 1, "b.compile_peak": 50 << 20}
    findings = {finding.name: finding for finding in Baseline.compare(current, recorded, gate_timings=False)}
    assert findings["a.compile_ms"].status == "slower"
    assert {finding.status for name, finding in findings.items() if name != "a.compile_ms"} == {"ok"}
    current.update({"c.a.bytes": 1100, "c.a.parity": 0, "b.compile_peak": 60 << 20})
    findings = {finding.name: finding for finding in Baseline.compare(current, recorded, gate_timings=False)}
    assert [findings[name].status for name in ("c.a.bytes", "c.a.parity", "b.compile_peak")] == ["regression"] * 3
    assert Baseline.render(list(findings.values())).splitlines()[4].endswith("slower")


def test_relative_timings_forgive_a_slow_machine_and_catch_one_timing_that_grew() -> None:
    recorded = {f"cc.P{index}.O0_ms": 100.0 + index for index in range(9)} | {"c.a.bytes": 1000}
    slow = {name: value * 1.8 if name.endswith("_ms") else value for name, value in recorded.items()}
    assert Baseline.machine_factor(slow, recorded) == pytest.approx(1.8)
    assert {finding.status for finding in Baseline.compare(slow, recorded, relative_timings=True)} == {"ok"}
    assert "regression" in {
        finding.status for finding in Baseline.compare(slow, recorded)
    }  # absolute: the runner fails
    grown = dict(slow) | {
        "cc.P4.O0_ms": slow["cc.P4.O0_ms"] * 1.6
    }  # one timing against the others, on that slow machine
    findings = {finding.name: finding.status for finding in Baseline.compare(grown, recorded, relative_timings=True)}
    assert findings.pop("cc.P4.O0_ms") == "regression" and set(findings.values()) == {"ok"}
    inside = dict(slow) | {"cc.P4.O0_ms": slow["cc.P4.O0_ms"] * 1.4}
    assert {finding.status for finding in Baseline.compare(inside, recorded, relative_timings=True)} == {"ok"}
    assert Baseline.machine_factor({"c.a.bytes": 1}, recorded) == 1.0 and Baseline.machine_factor(slow, None) == 1.0


def test_a_baseline_from_several_runs_is_their_median_with_the_newest_runs_exact_facts() -> None:
    runs = [
        {"a.compile_ms": 10.0, "a.compile_peak": 3 << 20, "c.a.bytes": 900, "c.a.parity": 0, "old.only_ms": 1.0},
        {"a.compile_ms": 30.0, "a.compile_peak": 5 << 20, "c.a.bytes": 950, "c.a.parity": 1},
        {"a.compile_ms": 12.0, "a.compile_peak": 4 << 20, "c.a.bytes": 1000, "c.a.parity": 1, "new.only_ms": 7.0},
    ]
    assert Baseline.median_of(runs) == {
        "a.compile_ms": 12.0,  # not the slow runner's 30
        "a.compile_peak": 4 << 20,
        "c.a.bytes": 1000,  # a fact of the newest tree, never an average
        "c.a.parity": 1,
        "new.only_ms": 7.0,  # and only what the newest run measures
    }
    assert Baseline.median_of(runs[:2])["a.compile_ms"] == 20.0


def test_a_baseline_recorded_from_several_results_names_the_runs(tmp_path: Path) -> None:
    paths = []
    for index, value in enumerate((10.0, 30.0, 12.0)):
        path = tmp_path / f"results-{index}.json"
        meta = {"platform": "linux-x86_64", "revision": f"rev{index}"}
        path.write_text(json.dumps({"meta": meta, "metrics": {"a.compile_ms": value}}), encoding="utf-8")
        paths += ["--results", str(path)]
    baseline = tmp_path / "baseline.json"
    assert main(["baseline", *paths, "--baseline", str(baseline)]) == 0
    entry = json.loads(baseline.read_text(encoding="utf-8"))["platforms"]["linux-x86_64"]
    assert entry["metrics"] == {"a.compile_ms": 12.0} and entry["recorded"]["median_of"] == ["rev0", "rev1", "rev2"]
    assert main(["check", paths[0], paths[1], "--baseline", str(baseline), "--timings", "relative"]) == 0


def test_check_from_saved_results_is_strict_about_a_missing_baseline(tmp_path: Path) -> None:
    """CI's transition: results recorded on the runner become its baseline, then --strict holds it."""
    key = Baseline.platform_key()
    results = tmp_path / "results.json"
    metrics = {"a.compile_ms": 100.0, "c.a.bytes": 1000, "c.a.parity": 1}
    results.write_text(json.dumps({"meta": {"platform": key, "revision": "abc"}, "metrics": metrics}))
    recorded = tmp_path / "baseline.json"
    check = ["check", "--results", str(results), "--baseline", str(recorded)]
    assert main(check) == 0
    assert main([*check, "--strict"]) == 1
    assert main(["baseline", "--results", str(results), "--baseline", str(recorded)]) == 0
    assert Baseline.platform_metrics(Baseline.load(recorded), key) == metrics
    assert main([*check, "--strict"]) == 0
    slower = tmp_path / "slower.json"
    slower.write_text(json.dumps({"meta": {"platform": key}, "metrics": {**metrics, "a.compile_ms": 300.0}}))
    reported = ["check", "--results", str(slower), "--baseline", str(recorded), "--strict"]
    assert main(reported) == 1
    assert main([*reported, "--timings", "report"]) == 0
    grown = tmp_path / "grown.json"
    grown.write_text(json.dumps({"meta": {"platform": key}, "metrics": {**metrics, "c.a.bytes": 1100}}))
    assert main(["check", "--results", str(grown), "--baseline", str(recorded), "--timings", "report"]) == 1


def test_store_and_load_round_trip_one_platform_without_touching_others(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    document = Baseline.load(path)
    Baseline.store(document, "linux-x86_64", {"z_ms": 2.0, "a_ms": 1.0}, {"revision": "abc"}, path)
    document = Baseline.load(path)
    Baseline.store(document, "darwin-arm64", {"a_ms": 3.0}, {"revision": "def"}, path)
    document = json.loads(path.read_text())
    assert list(document["platforms"]) == ["darwin-arm64", "linux-x86_64"]
    assert list(document["platforms"]["linux-x86_64"]["metrics"]) == ["a_ms", "z_ms"]
    assert Baseline.platform_metrics(document, "darwin-arm64") == {"a_ms": 3.0}
    assert Baseline.platform_metrics(document, "win32-x86_64") is None


def test_render_lists_regressions_first() -> None:
    findings = [
        Finding("ok_ms", 1.0, 1.0, "ok"),
        Finding("bad_ms", 1.0, 2.0, "regression"),
    ]
    rendered = Baseline.render(findings).splitlines()
    assert rendered[1].startswith("bad_ms") and "2.00x" in rendered[1]


def test_phase_times_sum_repeated_marks() -> None:
    stderr = "btrcc timing: grammar=500us m-read=100us m-read=200us lower=1500us\nother line\n"
    assert TimingReport.phase_times(stderr, compilers=("btrcc",), per_second=1000) == pytest.approx(
        {"grammar": 0.5, "m-read": 0.3, "lower": 1.5}
    )


def test_phase_times_read_annotated_marks_and_skip_counters() -> None:
    stderr = (
        "btrcc timing: a-records-stored(replayed=2,journaled=1)=1000us module-units=lowered:3,reused:2 "
        "a-records-stored(replayed=0,journaled=4)=500us\n"
    )
    assert TimingReport.phase_times(stderr, compilers=("btrcc",), per_second=1000) == pytest.approx(
        {"a-records-stored": 1.5}
    )


def test_no_tracked_file_spells_the_retired_timing_variable() -> None:
    retired = "BTRC" + "C_TIMING"
    tracked = (
        subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=60)
        .stdout.decode()
        .split("\0")
    )
    spelled = [
        name for name in tracked if name and (ROOT / name).is_file() and retired.encode() in (ROOT / name).read_bytes()
    ]
    assert spelled == []


def test_workloads_are_discovered_and_run_kinds_are_named() -> None:
    programs = Program.discover()
    names = {program.name for program in programs}
    assert {
        "BenchHello",
        "RunStrings",
        "RunCollections",
        "RunArc",
        "RunExceptions",
        "RunDispatch",
        "CompileStdlibHeavy",
    } <= names
    assert {program.name for program in programs if program.runs} >= {"BenchHello", "RunArc"}
    assert not next(program for program in programs if program.name == "CompileStdlibHeavy").runs
    assert all(program.path.parent == PROGRAMS for program in programs)
    with pytest.raises(ValueError):
        Program.discover(["NoSuchProgram"])


def test_tracked_baseline_document_is_well_formed() -> None:
    document = Baseline.load()
    for key, entry in document["platforms"].items():
        assert key == f"{key.split('-')[0]}-{key.split('-', 1)[1]}"
        assert {"recorded", "metrics"} <= set(entry)
        for name in entry["metrics"]:
            Baseline.metric_kind(name)


def test_peaks_gate_at_two_percent_and_report_a_drop_so_the_baseline_is_retightened() -> None:
    gib = float(1 << 30)
    recorded = {"btrcc.workload.W_peak": 3 * gib, "btrcc.compile.A_peak": 3 * gib, "btrcc.compile.B_peak": 3 * gib}
    current = {
        "btrcc.workload.W_peak": 3.07 * gib,
        "btrcc.compile.A_peak": 3.05 * gib,
        "btrcc.compile.B_peak": 2.9 * gib,
    }
    findings = {finding.name: finding.status for finding in Baseline.compare(current, recorded)}
    assert findings == {
        "btrcc.workload.W_peak": "regression",  # +2.3%
        "btrcc.compile.A_peak": "ok",  # +1.7%
        "btrcc.compile.B_peak": "improvement",  # -3.3%
    }
    loose = Baseline.compare({"btrcc.workload.W_peak": 3.07 * gib}, recorded, tolerance_peak=0.05)
    assert loose[0].status == "ok"


def test_a_small_peak_gets_the_absolute_floor_of_slack() -> None:
    small = 4 << 20  # a 4 MiB compile: 2% is 84 KiB, below page and allocator noise
    floor = PEAK_FLOOR
    statuses = [
        Baseline.compare({"btrcc.compile.H_peak": small + delta}, {"btrcc.compile.H_peak": small})[0].status
        for delta in (floor - 1, floor + 1, -(floor + 1))
    ]
    assert statuses == ["ok", "regression", "improvement"]


def test_a_workload_peak_over_its_absolute_budget_fails_whatever_its_baseline() -> None:
    current = {"btrcc.workload.W_peak": 3.01 * 2**30, "btrcc.workload.V_peak": 2.99 * 2**30}
    current["btrcc.compile.Huge_peak"] = 4.0 * 2**30  # a program compile is not the budgeted workload
    assert Baseline.over_budget(current, 3.0) == ["btrcc.workload.W_peak"]
    assert Baseline.over_budget(current, None) == []


def test_merge_keeps_the_platform_metrics_a_peak_only_run_did_not_measure(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    Baseline.store(Baseline.load(path), "darwin-arm64", {"a_ms": 1.0, "b.p_peak": 100}, {"revision": "abc"}, path)
    Baseline.store(
        Baseline.load(path), "darwin-arm64", {"b.p_peak": 90, "w_peak": 7}, {"revision": "def"}, path, merge=True
    )
    entry = Baseline.load(path)["platforms"]["darwin-arm64"]
    assert entry["metrics"] == {"a_ms": 1.0, "b.p_peak": 90, "w_peak": 7}
    assert entry["recorded"] == {"revision": "abc"}
    assert entry["updates"] == [{"revision": "def", "metrics": ["b.p_peak", "w_peak"]}]
    Baseline.store(Baseline.load(path), "darwin-arm64", {"c_ms": 2.0}, {"revision": "ghi"}, path)
    assert Baseline.load(path)["platforms"]["darwin-arm64"] == {
        "recorded": {"revision": "ghi"},
        "metrics": {"c_ms": 2.0},
    }


def _allocating(megabytes: int) -> list[str]:
    """A child that writes `megabytes` MiB and keeps it until it exits."""

    return [sys.executable, "-c", f"block = b'x' * ({megabytes} << 20)"]


def test_measure_peak_sees_an_allocation_and_rejects_a_failed_command(tmp_path: Path) -> None:
    small = Peak.measure(_allocating(16), {}, tmp_path)
    large = Peak.measure(_allocating(80), {}, tmp_path)
    assert small.source == large.source == Peak.counter()
    assert large.bytes - small.bytes > 60 << 20
    with pytest.raises(RuntimeError, match="failed"):
        Peak.measure([sys.executable, "-c", "raise SystemExit(3)"], {}, tmp_path)


def test_workload_command_is_the_cold_jobs_1_module_unit_compile(tmp_path: Path) -> None:
    workload = Workload(tmp_path, target="macos-arm64")
    assert workload.name == "BTRSmith" and workload.metric == "btrcc.workload.BTRSmith_peak"
    command = workload.command(Path("/b/btrcc"), tmp_path / "build")
    assert command[:6] == ["/b/btrcc", "--jobs", "1", "--strict-imports", "--target", "macos-arm64"]
    assert {"--debug", "--module-units", "--emit-units", "--emit-link-plan"} <= set(command)
    assert command[-3:] == ["src/BTRSmith.btrc", "-o", str(tmp_path / "build" / "p.c")]
    assert "--target" not in Workload(tmp_path, "src/App.btrc").command(Path("btrcc"), tmp_path)
    assert Workload.host_target() in {None, "macos-arm64", "macos-x64", "linux-arm64", "linux-x64"}


def _stand_in_compiler(directory: Path) -> Path:
    """A compiler with a fixed 48 MiB working set that logs how it was run.

    BENCH_INJECT_MIB adds an allocation on top, the way a regression would.
    """

    compiler = directory / "btrcc"
    compiler.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "with open(os.environ['BENCH_LOG'], 'a') as log:\n"
        "    run = {'argv': sys.argv[1:], 'cwd': os.getcwd(), 'cache': os.environ.get('BTRC_CACHE_DIR'),\n"
        "           'timing': 'BTRC_TIMING' in os.environ}\n"
        "    log.write(json.dumps(run) + '\\n')\n"
        "block = b'x' * ((48 + int(os.environ.get('BENCH_INJECT_MIB', '0'))) << 20)\n"
    )
    compiler.chmod(0o755)
    return compiler


def test_peak_guard_trips_on_an_injected_allocation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = tmp_path / "runs.jsonl"
    monkeypatch.setenv("BENCH_LOG", str(log))
    monkeypatch.setenv("BTRC_TIMING", "1")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    common = ["--btrcc", str(_stand_in_compiler(tmp_path)), "--peak-only", "--programs", "BenchHello"]
    common += ["--repeat", "1", "--peak-workload", str(workspace), "--out-dir", str(tmp_path / "out")]
    recorded = tmp_path / "baseline.json"
    results = tmp_path / "results.json"
    assert main(["baseline", *common, "--baseline", str(recorded), "--json", str(results)]) == 0
    assert set(json.loads(results.read_text())["metrics"]) == {
        "btrcc.compile.BenchHello_peak",
        "btrcc.workload.BTRSmith_peak",
    }
    runs = [json.loads(line) for line in log.read_text().splitlines()]
    workload = next(run for run in runs if "--module-units" in run["argv"])
    assert workload["cwd"] == str(workspace.resolve()) and workload["argv"][:2] == ["--jobs", "1"]
    assert Path(workload["cache"]).parent == tmp_path / "out" / "workloads" / "BTRSmith"
    assert not any(run["timing"] for run in runs)  # peaks are taken without the phase report
    assert main(["check", *common, "--baseline", str(recorded)]) == 0
    monkeypatch.setenv("BENCH_INJECT_MIB", "6")  # about 10% of a ~60 MiB peak
    injected = tmp_path / "injected.json"
    assert main(["check", *common, "--baseline", str(recorded), "--json", str(injected)]) == 1
    metrics = json.loads(injected.read_text())["metrics"]
    recorded_metrics = Baseline.platform_metrics(Baseline.load(recorded), Baseline.platform_key())
    statuses = {finding.name: finding.status for finding in Baseline.compare(metrics, recorded_metrics)}
    assert statuses == {"btrcc.compile.BenchHello_peak": "regression", "btrcc.workload.BTRSmith_peak": "regression"}
    assert main(["check", *common, "--baseline", str(recorded), "--peak-tolerance", "0.5"]) == 0
    # The M11 guard alone: the workload, no program compiles and no timings.
    alone = tmp_path / "alone.json"
    assert main(["check", *common, "--no-peaks", "--baseline", str(recorded), "--json", str(alone)]) == 1
    assert set(json.loads(alone.read_text())["metrics"]) == {"btrcc.workload.BTRSmith_peak"}
    # An absolute budget fails even with the baseline's slack to spare.
    monkeypatch.delenv("BENCH_INJECT_MIB")
    workload_only = [*common, "--no-peaks", "--baseline", str(recorded)]
    assert main(["check", *workload_only, "--peak-budget-gib", "1"]) == 0
    assert main(["check", *workload_only, "--peak-budget-gib", "0.01"]) == 1
    assert main(["check", *workload_only, "--peak-budget-gib", "0.01", "--baseline", str(tmp_path / "none.json")]) == 1
