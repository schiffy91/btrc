"""Dual-compiler and live AppKit proofs for Library.UI.Native.UIMonkey and Library.Testing.QA."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


def _build_and_run(
    native_project,
    native_compile,
    source_code: str,
    *,
    sanitize: bool = False,
    extra_env: dict[str, str] | None = None,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "uiMonkeyQaTests"\n', encoding="utf-8")
    source.write_text(source_code, encoding="utf-8")
    plan = root / "MonkeyTest.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "MonkeyTest.c"
    generated.write_text(compiled.c_source, encoding="utf-8")

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    executable = root / ("monkey_san" if sanitize else "monkey_plain")
    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    run_env = apple_environment()
    if extra_env:
        run_env.update(extra_env)
    completed = subprocess.run(
        [str(executable)],
        env=run_env,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    assert "ERROR: AddressSanitizer" not in completed.stderr, completed.stderr
    assert "runtime error:" not in completed.stderr, completed.stderr
    return completed


@pytest.mark.parametrize("sanitize", [False, True], ids=["plain", "sanitized"])
def test_ui_monkey_deterministic_stall_exception_and_gestures(native_project, native_compile, tmp_path, sanitize):
    """Prove deterministic seed replay, 60 ms stall catch, exception capture, view-switch check, playback FPS, and gesture drivers."""
    report_path = tmp_path / "monkey-headless.json"
    program = f"""import Library.Core.Collections.Vector;
import Library.Core.Data.JSON;
import Library.Core.Time.Timer;
import Library.System.FileSystem;
import Library.System.Terminal.Console;
import Library.UI.Native.App;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;
import Library.UI.Native.UIMonkey;
import Library.UI.Native.UIWatchdog;

class RecordingAction implements IMonkeyAction {{
	public Vector<string> log;
	public Vector<unsigned long long> bits;
	public RecordingAction(Vector<string> log, Vector<unsigned long long> bits) {{
		self.log = log;
		self.bits = bits;
	}}
	public void execute(UIMonkeyContext ctx) {{
		self.log.push(f"{{ctx.stepIndex}}:{{ctx.actionName}}");
		self.bits.push(ctx.randomBits ^ ctx.nextBits());
	}}
}}

class BusySpinAction implements IMonkeyAction {{
	private long long _targetNanos;
	public BusySpinAction(int millis) {{
		self._targetNanos = (long long)millis * 1000000LL;
	}}
	public void execute(UIMonkeyContext ctx) {{
		long long start = MonotonicClock.nanoseconds();
		while (MonotonicClock.nanoseconds() - start < self._targetNanos) {{
		}}
		if (ctx.stepIndex < -1) {{ return; }}
	}}
}}

class CrashingAction implements IMonkeyAction {{
	private bool _armed;
	public CrashingAction() {{ self._armed = true; }}
	public void execute(UIMonkeyContext ctx) {{
		if (self._armed) {{
			self._armed = false;
			throw f"simulated panel crash at step {{ctx.stepIndex}}";
		}}
	}}
}}

class FastFrameAction implements IMonkeyAction {{
	public int frames = 0;
	public FastFrameAction() {{}}
	public void execute(UIMonkeyContext ctx) {{
		self.frames = self.frames + 1 + (ctx.nextBool() ? 0 : 0);
	}}
}}

class GestureSink implements IViewPointerHandler, IViewScrollHandler, IViewMagnifyHandler, IWindowKeyHandler {{
	public int pointerCount = 0;
	public int doubleClickSeen = 0;
	public int scrollCount = 0;
	public int magnifyCount = 0;
	public int escapeCount = 0;
	public GestureSink() {{}}
	public bool pointer(AppPointerEvent ev) {{
		self.pointerCount = self.pointerCount + 1;
		if (ev.action == APP_POINTER_PRESSED && ev.clickCount == 2) {{
			self.doubleClickSeen = self.doubleClickSeen + 1;
		}}
		return true;
	}}
	public bool scroll(AppScrollEvent ev) {{
		self.scrollCount = self.scrollCount + 1;
		return ev.precise;
	}}
	public bool magnify(AppMagnifyEvent ev) {{
		self.magnifyCount = self.magnifyCount + 1;
		return ev.phase != APP_GESTURE_NONE;
	}}
	public bool key(AppKeyboardEvent ev) {{
		if (ev.key == APP_KEY_ESCAPE && ev.action == APP_KEY_PRESSED) {{
			self.escapeCount = self.escapeCount + 1;
			return true;
		}}
		return false;
	}}
}}

int main() {{
	/* 1. Deterministic seed replay produces identical action and PRNG sequences. */
	Vector<string> logA = [];
	Vector<unsigned long long> bitsA = [];
	var recA = RecordingAction(logA, bitsA);
	var runA = UIMonkeyRunner(20261208ULL);
	runA.addScriptedFlow("boot_gallery", MONKEY_ACTION_VIEW_SWITCH, recA);
	runA.addScriptedFlow("open_photo", MONKEY_ACTION_DOUBLE_CLICK, recA);
	runA.addAction("tap_next", MONKEY_ACTION_CLICK, recA, 4);
	runA.addAction("scrub_timeline", MONKEY_ACTION_DRAG, recA, 2);
	runA.addAction("switch_library", MONKEY_ACTION_VIEW_SWITCH, recA, 3);
	runA.addAction("press_escape", MONKEY_ACTION_ESCAPE, recA, 1);

	Vector<string> logB = [];
	Vector<unsigned long long> bitsB = [];
	var recB = RecordingAction(logB, bitsB);
	var runB = UIMonkeyRunner(20261208ULL);
	runB.addScriptedFlow("boot_gallery", MONKEY_ACTION_VIEW_SWITCH, recB);
	runB.addScriptedFlow("open_photo", MONKEY_ACTION_DOUBLE_CLICK, recB);
	runB.addAction("tap_next", MONKEY_ACTION_CLICK, recB, 4);
	runB.addAction("scrub_timeline", MONKEY_ACTION_DRAG, recB, 2);
	runB.addAction("switch_library", MONKEY_ACTION_VIEW_SWITCH, recB, 3);
	runB.addAction("press_escape", MONKEY_ACTION_ESCAPE, recB, 1);

	var budget = UIMonkeyBudget();
	var repA = runA.run(budget, 60);
	var repB = runB.run(budget, 60);
	repA.assertPassed();
	repB.assertPassed();
	if (repA.totalSteps != 62 || logA.length != 62 || logA.length != logB.length) {{ return 10; }}
	for (int i = 0; i < logA.length; i++) {{
		if (logA.get(i) != logB.get(i) || bitsA.get(i) != bitsB.get(i)) {{ return 11; }}
	}}
	if (repA.recentTrace.length != 25) {{ return 12; }}

	/* 2. Fast 120-frame playback benchmark passes and writes clean JSON. */
	var frameStep = FastFrameAction();
	runA.benchmarkPlayback(repA, budget, 120, frameStep);
	repA.assertPassed();
	if (frameStep.frames != 120 || repA.playbackFrames != 120 || repA.sustainedFps < 60.0) {{ return 13; }}
	if (!FileSystem.writeText("{report_path.as_posix()}", repA.toJson())) {{ return 14; }}
	var parsed = JSONValue.parse(repA.toJson());
	if (parsed.isError() || !parsed.get("passed").asBool() || parsed.get("totalSteps").asInt() != 62) {{ return 15; }}

	/* 3. Intentional 60 ms stall is caught loudly by maxActionStallMs = 33.0. */
	var stallRunner = UIMonkeyRunner(99ULL);
	Vector<string> stallLog = [];
	Vector<unsigned long long> stallBits = [];
	var fastAct = RecordingAction(stallLog, stallBits);
	stallRunner.addScriptedFlow("fast_warmup", MONKEY_ACTION_CLICK, fastAct);
	stallRunner.addScriptedFlow("slow_zoom_decode", MONKEY_ACTION_DOUBLE_CLICK, BusySpinAction(60));
	stallRunner.addAction("fast_scroll", MONKEY_ACTION_SCROLL, fastAct, 1);
	var stallBudget = UIMonkeyBudget();
	stallBudget.maxActionStallMs = 33.0;
	var stallReport = stallRunner.run(stallBudget, 10);
	if (stallReport.passed) {{ return 20; }}
	if (stallReport.worstAction != "slow_zoom_decode") {{ return 21; }}
	if (stallReport.maxStallMs < 55.0) {{ return 22; }}
	if (stallReport.watchdogTrips < 1) {{ return 23; }}
	bool caughtStallAssert = false;
	try {{
		stallReport.assertPassed();
	}} catch (string diag) {{
		caughtStallAssert = diag.contains("slow_zoom_decode") && diag.contains("seed=99") && diag.contains("Reproduction trace");
	}}
	if (!caughtStallAssert) {{ return 24; }}

	/* 4. Intentional thrown exception is caught cleanly with trace. */
	var crashRunner = UIMonkeyRunner(77ULL);
	crashRunner.addScriptedFlow("trigger_crash", MONKEY_ACTION_CLICK, CrashingAction());
	crashRunner.addAction("steady_click", MONKEY_ACTION_CLICK, fastAct, 1);
	var crashReport = crashRunner.run(UIMonkeyBudget(), 8);
	if (crashReport.passed || crashReport.exceptions != 1) {{ return 30; }}
	bool traceHasCrash = false;
	for rec in crashReport.recentTrace {{
		if (rec.threw && rec.actionName == "trigger_crash" && rec.errorMessage.contains("simulated panel crash")) {{
			traceHasCrash = true;
		}}
	}}
	if (!traceHasCrash) {{ return 31; }}
	bool caughtCrashAssert = false;
	try {{
		crashReport.assertPassed();
	}} catch (string diag) {{
		caughtCrashAssert = diag.contains("simulated panel crash") && diag.contains("seed=77");
	}}
	if (!caughtCrashAssert) {{ return 32; }}

	/* 5. Slow view-switch is caught by maxViewSwitchMs even when under maxActionStallMs. */
	var vsRunner = UIMonkeyRunner(55ULL);
	vsRunner.addScriptedFlow("slow_tab_switch", MONKEY_ACTION_VIEW_SWITCH, BusySpinAction(22));
	var vsBudget = UIMonkeyBudget();
	vsBudget.maxActionStallMs = 100.0;
	vsBudget.maxP95Ms = 100.0;
	vsBudget.maxViewSwitchMs = 12.0;
	var vsReport = vsRunner.run(vsBudget, 0);
	if (vsReport.passed || vsReport.worstViewSwitch != "slow_tab_switch" || vsReport.maxViewSwitchMs < 18.0) {{ return 35; }}

	/* 6. Gesture driver, pointer burst, and UIWatchdogProbe work cleanly in-process. */
	var sink = GestureSink();
	var driver = UIGestureDriver(800.0, 600.0, 1234ULL);
	if (!driver.click(sink, 100.0, 120.0)) {{ return 40; }}
	if (!driver.doubleTap(sink, 200.0, 220.0)) {{ return 41; }}
	if (driver.drag(sink, 50.0, 50.0, 300.0, 200.0, 6) != 8) {{ return 42; }}
	if (driver.scroll(sink, 0.0, 120.0, 5) != 5) {{ return 43; }}
	if (driver.magnify(sink, 0.5, 400.0, 300.0, 4) != 4) {{ return 44; }}
	if (!driver.pressEscape(sink)) {{ return 45; }}
	if (sink.doubleClickSeen != 1 || sink.scrollCount != 5 || sink.magnifyCount != 4 || sink.escapeCount != 1) {{ return 46; }}

	var probe = UIWatchdogProbe(5.0, false);
	long long wStart = UIWatchdog.enter("probe_stall");
	long long spin0 = MonotonicClock.nanoseconds();
	while (MonotonicClock.nanoseconds() - spin0 < 12000000LL) {{}}
	UIWatchdog.leave("probe_stall", wStart);
	int probeTrips = probe.tripCount();
	probe.restore();
	if (probeTrips < 1) {{ return 47; }}

	Console.log("PASS: UIMonkey headless deterministic replay, stalls, exceptions, and gestures");
	return 0;
}}
"""
    completed = _build_and_run(native_project, native_compile, program, sanitize=sanitize)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PASS: UIMonkey headless deterministic replay, stalls, exceptions, and gestures" in completed.stdout
    data = json.loads(report_path.read_text(encoding="utf-8"))
    assert data["passed"] is True
    assert data["seed"] == 20261208
    assert data["totalSteps"] == 62
    assert data["playbackFrames"] == 120
    assert data["sustainedFps"] >= 60.0
    assert len(data["recentTrace"]) == 25


@pytest.mark.parametrize("sanitize", [False, True], ids=["plain", "sanitized"])
def test_qa_suite_graph_coverage_journeys_lambdas_and_budgets(native_project, native_compile, tmp_path, sanitize):
    """Prove Library.Testing.QA BFS 100% coverage, arrow lambdas, broken edge/orphan catch, stalls, invariants, exceptions, and idle CPU spin."""
    qa_json_path = tmp_path / "qa-report.json"
    program = f"""import Library.Core.Data.JSON;
import Library.Core.Reactive.StateCell;
import Library.Core.Time.Timer;
import Library.System.Terminal.Console;
import Library.Testing.QA;

int main() {{
	/* 1. Healthy graph: declarative @state + untyped arrow lambdas achieve 100% state & edge coverage. */
	@state string screen = "grid";
	@state double zoom = 1.0;
	@state bool playing = false;
	@state int ticks = 0;

	var okReport = QASuite("MediaPlayerQA")
		.budget(
			QABudget()
				.maxStallMs(33.0)
				.maxP95Ms(16.0)
				.maxViewSwitchMs(16.0)
				.minSustainedFps(60.0)
				.maxFrameP95Ms(8.0)
				.maxIdleCpuPct(25.0)
				.maxRssGrowthMb(64.0)
				.requireFullEdgeCoverage(true)
				.maxExceptions(0)
		)
		.state("grid", () => screen == "grid")
		.state("viewer", () => screen == "viewer")
		.state("settings", () => screen == "settings")
		.transition("grid", "viewer", "open_item", () => {{ screen = "viewer"; zoom = 1.0; playing = false; }}, QA_ACTION_VIEW_SWITCH, 3)
		.transition("viewer", "*", "toggle_zoom", () => {{ zoom = zoom > 1.5 ? 1.0 : 2.5; }}, QA_ACTION_INTERACTION, 3)
		.transition("viewer", "*", "toggle_play", () => {{ playing = !playing; }}, QA_ACTION_INTERACTION, 2)
		.transition("viewer", "grid", "close_viewer", () => {{ screen = "grid"; zoom = 1.0; playing = false; }}, QA_ACTION_VIEW_SWITCH, 2)
		.transition("grid", "settings", "open_settings", () => {{ screen = "settings"; }}, QA_ACTION_VIEW_SWITCH, 1)
		.transition("settings", "grid", "close_settings", () => {{ screen = "grid"; }}, QA_ACTION_VIEW_SWITCH, 2)
		.transition("*", "*", "noop_hover", () => {{ ticks = ticks + 1; }}, QA_ACTION_INTERACTION, 1)
		.invariant("zoom_clamped", () => zoom >= 1.0 && zoom <= 4.0)
		.invariant("grid_not_playing", () => screen != "grid" || !playing)
		.journey("inspect_media", ["open_item", "toggle_zoom", "toggle_play", "close_viewer"], 4)
		.journey("visit_settings", ["open_settings", "close_settings"], 2)
		.benchmarkLoop("playback_loop", 120, () => {{ ticks = ticks + 1; }})
		.idleCheck("quiet_idle", 120)
		.monkey(1337ULL, 80)
		.exploreAllEdges(true)
		.run();

	okReport.assertPassed();
	if (okReport.statesCovered != 3 || okReport.totalStates != 3 || okReport.stateCoveragePct < 100.0) {{ return 10; }}
	if (okReport.edgesCovered != 7 || okReport.totalEdges != 7 || okReport.edgeCoveragePct < 100.0) {{ return 11; }}
	if (okReport.journeysPassed != 2 || okReport.totalJourneys != 2) {{ return 12; }}
	if (okReport.monkeySteps != 80 || okReport.benchmarkFrames != 120 || okReport.benchmarkFps < 60.0) {{ return 13; }}
	if (!okReport.idleChecked || okReport.startRssMb <= 0.0) {{ return 14; }}
	if (okReport.slowestSteps.length != 5) {{ return 15; }}
	for (int si = 1; si < okReport.slowestSteps.length; si++) {{
		if (okReport.slowestSteps.get(si - 1).durationMs < okReport.slowestSteps.get(si).durationMs) {{ return 16; }}
	}}
	if (okReport.slowestSteps.get(0).durationMs < okReport.maxStallMs - 1e-6) {{ return 17; }}
	okReport.writeJson("{qa_json_path.as_posix()}");

	/* 1b. Per-benchmarkLoop minFps and maxP95Ms overrides take precedence over suite defaults. */
	@state int overrideTicks = 0;
	var overridePass = QASuite("LoopBudgetOverridePass")
		.budget(QABudget().minSustainedFps(1000000000.0).maxFrameP95Ms(0.000001).requireFullEdgeCoverage(false))
		.benchmarkLoop("relaxed_loop", 20, () => {{ overrideTicks = overrideTicks + 1; }}, 10.0, 50.0)
		.runNonBlocking();
	if (!overridePass.passed || overrideTicks != 20) {{ return 18; }}

	var overrideFailFps = QASuite("LoopBudgetOverrideFailFps")
		.budget(QABudget().minSustainedFps(0.0).maxFrameP95Ms(0.0).maxStallMs(0.0).requireFullEdgeCoverage(false))
		.benchmarkLoop("strict_fps_loop", 4, () => {{
			long long s0 = MonotonicClock.nanoseconds();
			while (MonotonicClock.nanoseconds() - s0 < 10000000LL) {{}}
		}}, 200.0, 0.0)
		.runNonBlocking();
	if (overrideFailFps.passed) {{ return 19; }}

	var overrideFailP95 = QASuite("LoopBudgetOverrideFailP95")
		.budget(QABudget().minSustainedFps(0.0).maxFrameP95Ms(100.0).maxStallMs(0.0).requireFullEdgeCoverage(false))
		.benchmarkLoop("strict_p95_loop", 4, () => {{
			long long s0 = MonotonicClock.nanoseconds();
			while (MonotonicClock.nanoseconds() - s0 < 10000000LL) {{}}
		}}, 0.0, 4.0)
		.runNonBlocking();
	if (overrideFailP95.passed) {{ return 51; }}

	/* 2. Unreachable state + broken transition edge are caught cleanly without infinite loops. */
	@state string brokenState = "home";
	var brokenReport = QASuite("BrokenGraphQA")
		.budget(QABudget().requireFullEdgeCoverage(true))
		.state("home", () => brokenState == "home")
		.state("detail", () => brokenState == "detail")
		.state("orphan_dialog", () => brokenState == "orphan_dialog")
		.transition("home", "detail", "broken_nav", () => {{ /* intentionally fails to update brokenState */ }})
		.exploreAllEdges(true)
		.run();

	if (brokenReport.passed) {{ return 20; }}
	if (brokenReport.statesCovered != 1 || brokenReport.stateCoveragePct >= 100.0) {{ return 21; }}
	if (brokenReport.edgesCovered != 0 || brokenReport.edgeCoveragePct >= 100.0) {{ return 22; }}
	if (brokenReport.uncoveredStates.length != 2 || brokenReport.uncoveredEdges.length != 1) {{ return 23; }}
	if (brokenReport.minimalRepro.length == 0 || brokenReport.minimalRepro.get(0) != "broken_nav") {{ return 24; }}

	/* 3. Intentional 60 ms stall caught by maxStallMs(33.0) with worstAction & repro trace. */
	@state string stallScreen = "idle";
	var stallReport = QASuite("StallCatchQA")
		.budget(QABudget().maxStallMs(33.0).maxP95Ms(100.0).requireFullEdgeCoverage(true))
		.state("idle", () => stallScreen == "idle")
		.transition("idle", "*", "blocking_decode", () => {{
			long long t0 = MonotonicClock.nanoseconds();
			while (MonotonicClock.nanoseconds() - t0 < 60000000LL) {{}}
		}})
		.exploreAllEdges(true)
		.run();

	if (stallReport.passed || stallReport.worstAction != "blocking_decode" || stallReport.maxStallMs < 55.0) {{ return 30; }}
	bool caughtStall = false;
	try {{ stallReport.assertPassed(); }} catch (string err) {{
		caughtStall = err.contains("blocking_decode") && err.contains("Minimal reproduction sequence");
	}}
	if (!caughtStall) {{ return 31; }}

	/* 4. Invariant violation and thrown exception are caught loudly with minimal reproduction trace. */
	@state int balance = 10;
	var invReport = QASuite("InvariantCatchQA")
		.budget(QABudget().requireFullEdgeCoverage(false))
		.state("ready")
		.transition("ready", "*", "overdraw", () => {{ balance = -5; }})
		.invariant("non_negative_balance", () => balance >= 0)
		.exploreAllEdges(true)
		.run();
	if (invReport.passed || invReport.invariantFailures < 1 || invReport.minimalRepro.length == 0) {{ return 40; }}

	var excReport = QASuite("ExceptionCatchQA")
		.budget(QABudget().requireFullEdgeCoverage(false).maxExceptions(0))
		.state("ready")
		.transition("ready", "*", "explode", () => {{ throw "unexpected engine panic"; }})
		.exploreAllEdges(true)
		.run();
	if (excReport.passed || excReport.exceptions != 1 || excReport.minimalRepro.length == 0) {{ return 41; }}

	/* 5. Real background CPU spin is caught loudly by idleCheck + maxIdleCpuPct(5.0). */
	Thread<int> spinner = spawn(() => {{
		long long s0 = MonotonicClock.nanoseconds();
		unsigned long long acc = 1ULL;
		while (MonotonicClock.nanoseconds() - s0 < 220000000LL) {{
			acc = acc * 6364136223846793005ULL + 1ULL;
		}}
		return (int)(acc & 1ULL);
	}});
	var cpuReport = QASuite("IdleSpinCatchQA")
		.budget(QABudget().maxIdleCpuPct(5.0).requireFullEdgeCoverage(false))
		.idleCheck("spinner_window", 140)
		.exploreAllEdges(false)
		.run();
	int spinResult = spinner.join();
	if (spinResult < 0) {{ return 49; }}
	if (cpuReport.passed || !cpuReport.idleChecked || cpuReport.idleCpuPct <= 15.0) {{ return 50; }}

	Console.log("PASS: QASuite graph coverage, journeys, arrow lambdas, stalls, invariants, exceptions, and idle CPU spin");
	return 0;
}}
"""
    completed = _build_and_run(native_project, native_compile, program, sanitize=sanitize)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (
        "PASS: QASuite graph coverage, journeys, arrow lambdas, stalls, invariants, exceptions, and idle CPU spin"
        in completed.stdout
    )
    data = json.loads(qa_json_path.read_text(encoding="utf-8"))
    assert data["suiteName"] == "MediaPlayerQA"
    assert data["passed"] is True
    assert data["statesCovered"] == 3
    assert data["totalStates"] == 3
    assert data["stateCoveragePct"] == 100.0
    assert data["edgesCovered"] == 7
    assert data["totalEdges"] == 7
    assert data["edgeCoveragePct"] == 100.0
    assert data["journeysPassed"] == 2
    assert data["monkeySteps"] == 80
    assert data["seed"] == 1337
    assert data["benchmarkFrames"] == 120
    assert data["benchmarkFps"] >= 60.0
    assert data["idleChecked"] is True
    assert data["startRssMb"] > 0.0
    assert data["exceptions"] == 0
    assert data["invariantFailures"] == 0
    assert len(data["slowestSteps"]) == 5
    durations = [step["durationMs"] for step in data["slowestSteps"]]
    assert durations == sorted(durations, reverse=True)
    assert durations[0] == pytest.approx(data["maxStallMs"], abs=1e-6)


@pytest.mark.macos_gui
@pytest.mark.parametrize("sanitize", [False, True], ids=["plain", "sanitized"])
def test_ui_monkey_and_qa_live_appkit_window(native_project, native_compile, tmp_path, sanitize):
    """Run live AppKit window + 100-step monkey + 60-step live resize sweep + 120-frame playback + QASuite."""
    monkey_json = tmp_path / "monkey-benchmark.json"
    qa_json = tmp_path / "qa-appkit-benchmark.json"
    program = f"""import Library.Core.Data.JSON;
import Library.Core.Reactive.StateCell;
import Library.System.FileSystem;
import Library.System.Terminal.Console;
import Library.Testing.QA;
import Library.UI.Native;
import Library.UI.Native.ILabel;
import Library.UI.Native.IButton;
import Library.UI.Native.IWindow;
import Library.UI.Native.UIMonkey;

class LabelUpdateAction implements IMonkeyAction {{
	private ILabel _label;
	private string _prefix;
	public int runs = 0;
	public LabelUpdateAction(ILabel label, string prefix) {{
		self._label = label;
		self._prefix = prefix;
	}}
	public void execute(UIMonkeyContext ctx) {{
		self.runs = self.runs + 1;
		self._label.setText(f"{{self._prefix}} #{{ctx.stepIndex}}");
	}}
}}

class PlaybackTickAction implements IMonkeyAction {{
	private ILabel _status;
	public int ticks = 0;
	public PlaybackTickAction(ILabel status) {{ self._status = status; }}
	public void execute(UIMonkeyContext ctx) {{
		self.ticks = self.ticks + 1;
		if ((ctx.stepIndex & 15) == 0) {{
			self._status.setText(f"Frame {{self.ticks}}");
		}}
	}}
}}

int main() {{
	GUI.initialize();
	var window = GUI.createWindow("UIMonkey Live Bench", 640.0, 420.0);
	var root = GUI.createColumn(8.0);
	var titleLabel = GUI.createLabel("Gallery");
	var statusLabel = GUI.createLabel("Ready");
	var actionButton = GUI.createButton("Inspect");
	root.attach(titleLabel);
	root.attach(statusLabel);
	root.attach(actionButton);
	window.attachRoot(root);
	window.show();

	/* 1. Run 100-step UIMonkeyRunner + 60-step live resize sweep + 120-frame playback benchmark. */
	var runner = UIMonkeyRunner(2026ULL, window);
	var tabAction = LabelUpdateAction(titleLabel, "View");
	var clickAction = LabelUpdateAction(statusLabel, "Tap");
	runner.addScriptedFlow("initial_gallery", MONKEY_ACTION_VIEW_SWITCH, tabAction);
	runner.addAction("click_item", MONKEY_ACTION_CLICK, clickAction, 4);
	runner.addAction("double_tap_zoom", MONKEY_ACTION_DOUBLE_CLICK, clickAction, 2);
	runner.addAction("switch_view", MONKEY_ACTION_VIEW_SWITCH, tabAction, 2);
	runner.addAction("escape_back", MONKEY_ACTION_ESCAPE, tabAction, 1);

	var budget = UIMonkeyBudget();
	budget.maxActionStallMs = 50.0;
	budget.maxP95Ms = 20.0;
	budget.maxViewSwitchMs = 20.0;
	budget.minSustainedFps = 60.0;
	budget.maxPlaybackFrameP95Ms = 8.0;

	var monkeyReport = runner.run(budget, 100);
	runner.benchmarkResizeSweep(monkeyReport, budget, window, 60);
	var playback = PlaybackTickAction(statusLabel);
	runner.benchmarkPlayback(monkeyReport, budget, 120, playback);
	monkeyReport.assertPassed();
	if (monkeyReport.totalSteps != 101 || monkeyReport.resizeSteps != 60 || monkeyReport.playbackFrames != 120) {{
		window.close();
		GUI.close();
		return 10;
	}}
	if (!FileSystem.writeText("{monkey_json.as_posix()}", monkeyReport.toJson())) {{
		window.close();
		GUI.close();
		return 11;
	}}

	/* 2. Compose declarative QASuite with UIWatchdogProbe and UIWindowResizeSweep on the live window. */
	@state string mode = "grid";
	var wdProbe = UIWatchdogProbe(50.0, false);
	var resizeSweep = UIWindowResizeSweep(window, 12, 420.0, 760.0, 300.0, 520.0);
	var qaReport = QASuite("LiveAppKitQA")
		.budget(QABudget().maxStallMs(50.0).maxP95Ms(20.0).maxViewSwitchMs(20.0).minSustainedFps(60.0).maxRssGrowthMb(64.0))
		.watchdog(() => wdProbe.tripCount())
		.state("grid", () => mode == "grid")
		.state("viewer", () => mode == "viewer")
		.transition("grid", "viewer", "open_viewer", () => {{ mode = "viewer"; titleLabel.setText("Viewer"); }}, QA_ACTION_VIEW_SWITCH, 2)
		.transition("viewer", "*", "live_resize_step", () => {{ resizeSweep.step(); }}, QA_ACTION_INTERACTION, 2)
		.transition("viewer", "grid", "return_grid", () => {{ mode = "grid"; titleLabel.setText("Gallery"); }}, QA_ACTION_VIEW_SWITCH, 2)
		.invariant("window_open", () => window.isOpen())
		.journey("viewer_resize_cycle", ["open_viewer", "live_resize_step", "return_grid"], 3)
		.monkey(42ULL, 24)
		.exploreAllEdges(true)
		.runNonBlocking();
	resizeSweep.restoreSize();
	wdProbe.restore();
	qaReport.assertPassed();
	qaReport.writeJson("{qa_json.as_posix()}");

	window.close();
	GUI.close();
	Console.log("PASS: live AppKit UIMonkey + QASuite benchmark");
	return 0;
}}
"""
    completed = _build_and_run(
        native_project,
        native_compile,
        program,
        sanitize=sanitize,
        extra_env={"BTRC_GUI_BACKGROUND": "1"},
        timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PASS: live AppKit UIMonkey + QASuite benchmark" in completed.stdout

    monkey_data = json.loads(monkey_json.read_text(encoding="utf-8"))
    assert monkey_data["passed"] is True
    assert monkey_data["seed"] == 2026
    assert monkey_data["totalSteps"] == 101
    assert monkey_data["resizeSteps"] == 60
    assert monkey_data["playbackFrames"] == 120
    assert monkey_data["sustainedFps"] >= 60.0
    assert monkey_data["exceptions"] == 0
    assert monkey_data["watchdogTrips"] == 0

    qa_data = json.loads(qa_json.read_text(encoding="utf-8"))
    assert qa_data["passed"] is True
    assert qa_data["stateCoveragePct"] == 100.0
    assert qa_data["edgeCoveragePct"] == 100.0
    assert qa_data["journeysPassed"] == 1
    assert qa_data["monkeySteps"] == 24
    assert qa_data["exceptions"] == 0
    assert qa_data["watchdogTrips"] == 0
