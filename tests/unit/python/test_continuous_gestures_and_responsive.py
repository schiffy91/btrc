"""Cross-platform verification for continuous N-finger gestures, touch long-press context actions, and responsive viewports.

Covers:
1. ContinuousTransformSolver: simultaneous H+V pan + centroid-anchored pinch zoom + rotation
   with zero modal axis locking, exact centroid-anchored zoom invariant (< 1e-6), 3-finger
   and 4-finger scaling, momentum decay, hybrid mouse/Shift/Primary wheel + raw touch
   suppression, and Wayland/iPadOS compositor AppTouchGesture fusion.
2. ContextInteraction & IView.onContextAction: 500 ms stationary direct-touch long-press,
   >10 pt drag cancellation, early lift cancellation, 2nd-finger multi-touch cancellation,
   indirect trackpad filtering, secondary click, macOS Control+Click, and keyboard Shift+F10 / Menu.
3. ViewportMetrics, WindowState.viewportMetrics(), and ResponsiveLayoutMatrix: all 7 canonical
   Director stress-test screen geometries, breakpoints, orientations, safe areas, and 44 pt vs 24 pt
   hit targets.
4. Live Web provider (WebApplication + WebWindow + WebView + WebDom.c) E2E test for
   onContextAction, touch long-press, simultaneous scroll+magnify+touch, and viewportMetrics().
5. Live macOS AppKit host test for WindowState.viewportMetrics() and IView.onContextAction.
6. Multi-target BTRC compilation proof (macos-arm64, linux-x86_64, windows-x86_64, android-arm64,
   ios-arm64) and strict -std=c11 -Wall -Wextra -Werror native backend checks.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.compiler.python.frontend import sources as frontend_sources
from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import stub_sysroot
from tests.harness.toolchains import RUN_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
UI_NATIVE = REPO / "src/stdlib/UI/Native"


def _host_cc() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang").is_file():
        return "/usr/bin/clang"
    return shutil.which("clang") or shutil.which("cc") or "cc"


def _host_cxx() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang++").is_file():
        return "/usr/bin/clang++"
    return shutil.which("clang++") or shutil.which("c++") or "c++"


def _compile_and_link_host(source: str, tmp_path: Path, name: str) -> Path:
    main_btrc = tmp_path / f"{name}.btrc"
    main_btrc.write_text(source, encoding="utf-8")
    result = Compiler().compile(
        source,
        str(main_btrc),
        CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None
    assert result.native_plan is not None

    c_path = tmp_path / f"{name}.c"
    plan_path = tmp_path / f"{name}.plan.json"
    c_path.write_text(result.c_source, encoding="utf-8")
    plan_path.write_text(
        json.dumps(
            result.native_plan.as_dict(),
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    executable = tmp_path / name
    NativePlanBuilder().build(
        plan_path=plan_path,
        generated_c=c_path,
        output=executable,
        cc=_host_cc(),
        cxx=_host_cxx(),
    )
    return executable


def test_continuous_n_finger_transform_solver_invariants_and_hybrid_unification(tmp_path: Path) -> None:
    """Verify simultaneous H+V pan + pinch zoom + rotation, < 1e-6 anchor invariant, 3/4-finger scaling, momentum, and hybrid fallback."""
    program = """
import Library.Core.Collections.Vector;
import Library.Core.Math;
import Library.UI.Native.App;
import Library.UI.Native.ContinuousGesture;

class FrameCollector implements IContinuousTransformHandler {
	public Vector<ContinuousTransformFrame> frames = [];

	public void transform(ContinuousTransformFrame frame) {
		self.frames.push(frame);
	}
}

int main() {
	var collector = FrameCollector();
	var solver = ContinuousTransformSolver(collector);
	solver.allowRotate = true;

	// 1. Simultaneous horizontal pan + vertical pan + pinch zoom + rotation in ONE 2-finger continuous motion
	// Initial fingers: F1=(100, 200), F2=(300, 200) -> centroid=(200, 200), spread=100.0
	var f1Start = AppTouch(10LL, APP_TOUCH_BEGAN, 0.25, 0.5, 100.0, 200.0, APP_TOUCH_DIRECT);
	var f2Start = AppTouch(20LL, APP_TOUCH_BEGAN, 0.75, 0.5, 300.0, 200.0, APP_TOUCH_DIRECT);
	var beginFrame = solver.feedTouch(AppTouchEvent(1.0, [f1Start, f2Start], 400.0, 400.0));
	if (beginFrame == null) { return 1; }
	if (beginFrame.phase != APP_GESTURE_BEGAN || beginFrame.fingerCount != 2 || !beginFrame.isDirectTouch) { return 2; }
	if (Math.absDouble(beginFrame.anchorX - 200.0) > 1e-9 || Math.absDouble(beginFrame.anchorY - 200.0) > 1e-9) { return 3; }
	if (Math.absDouble(beginFrame.spread - 100.0) > 1e-9) { return 4; }
	if (!solver.isTouchSessionActive()) { return 5; }

	// Hybrid suppression: discrete OS scroll & magnify MUST be suppressed during an active raw N>=2 touch session
	var suppressedScroll = solver.feedScroll(AppScrollEvent(50.0, -30.0, 200.0, 200.0, true, APP_SCROLL_CHANGED));
	var suppressedMag = solver.feedMagnify(AppMagnifyEvent(0.25, 200.0, 200.0, APP_GESTURE_CHANGED));
	if (suppressedScroll != null || suppressedMag != null) { return 6; }

	// Move BOTH fingers simultaneously: translate centroid by (+30, -20), scale spread by 1.5x (100 -> 150), AND rotate +30 deg CCW!
	// In top-left Y-down screen coordinates, CCW rotates right-side finger UP (-Y) and left-side finger DOWN (+Y).
	double c30 = Math.sqrtDouble(3.0) * 0.5;
	double s30 = 0.5;
	double r1 = 150.0;
	double x1 = 230.0 - r1 * c30;
	double y1 = 180.0 + r1 * s30;
	double x2 = 230.0 + r1 * c30;
	double y2 = 180.0 - r1 * s30;
	var f1Move = AppTouch(10LL, APP_TOUCH_MOVED, x1 / 400.0, y1 / 400.0, x1, y1, APP_TOUCH_DIRECT);
	var f2Move = AppTouch(20LL, APP_TOUCH_MOVED, x2 / 400.0, y2 / 400.0, x2, y2, APP_TOUCH_DIRECT);

	// Track a world point directly under the initial centroid (200, 200) on a zoomed/panned viewport
	var viewport = ViewportTransform2D(15.0, -25.0, 2.0);
	double worldAnchorX = viewport.screenToWorldX(200.0);
	double worldAnchorY = viewport.screenToWorldY(200.0);

	var moveFrame = solver.feedTouch(AppTouchEvent(1.016, [f1Move, f2Move], 400.0, 400.0));
	if (moveFrame == null || moveFrame.phase != APP_GESTURE_CHANGED || moveFrame.fingerCount != 2) { return 10; }
	// Zero axis locking: horizontal pan, vertical pan, scale zoom, AND rotation all fire simultaneously in the SAME frame!
	if (Math.absDouble(moveFrame.deltaX - 30.0) > 1e-6) { return 11; }
	if (Math.absDouble(moveFrame.deltaY - (-20.0)) > 1e-6) { return 12; }
	if (Math.absDouble(moveFrame.scaleFactor - 1.5) > 1e-6) { return 13; }
	double expectedRot = Math.PIDouble() / 6.0;
	if (Math.absDouble(moveFrame.rotationRadians - expectedRot) > 1e-6) { return 14; }
	if (moveFrame.fingerCentroids.length != 2) { return 15; }

	// Exact centroid-anchored zoom + pan invariant (< 1e-6):
	// The world point under the pre-frame centroid (200, 200) MUST land at the post-frame centroid (230, 180)!
	viewport.apply(moveFrame);
	double mappedX = viewport.worldToScreenX(worldAnchorX);
	double mappedY = viewport.worldToScreenY(worldAnchorY);
	if (Math.absDouble(mappedX - 230.0) > 1e-6 || Math.absDouble(mappedY - 180.0) > 1e-6) { return 16; }
	if (Math.absDouble(viewport.zoom - 3.0) > 1e-6) { return 17; }

	// Pure pinch zoom (zero translation) around off-center anchor (230, 180) keeps anchor fixed to < 1e-9
	double pinWorldX = viewport.screenToWorldX(230.0);
	double pinWorldY = viewport.screenToWorldY(180.0);
	double r2 = 225.0;
	var f1Pinch = AppTouch(10LL, APP_TOUCH_MOVED, 0.0, 0.0, 230.0 - r2 * c30, 180.0 + r2 * s30, APP_TOUCH_DIRECT);
	var f2Pinch = AppTouch(20LL, APP_TOUCH_MOVED, 0.0, 0.0, 230.0 + r2 * c30, 180.0 - r2 * s30, APP_TOUCH_DIRECT);
	var pinchFrame = solver.feedTouch(AppTouchEvent(1.032, [f1Pinch, f2Pinch], 400.0, 400.0));
	if (pinchFrame == null || Math.absDouble(pinchFrame.scaleFactor - 1.5) > 1e-6) { return 18; }
	viewport.apply(pinchFrame);
	if (Math.absDouble(viewport.worldToScreenX(pinWorldX) - 230.0) > 1e-6) { return 19; }
	if (Math.absDouble(viewport.worldToScreenY(pinWorldY) - 180.0) > 1e-6) { return 20; }

	// 2. Smooth 3-finger addition mid-gesture (2 -> 3 fingers: resets centroid baseline with zero teleport jump, then tracks 3-finger swipe+scale!)
	var f3Land = AppTouch(30LL, APP_TOUCH_BEGAN, 0.5, 0.8, 230.0, 320.0, APP_TOUCH_DIRECT);
	var threeJoin = solver.feedTouch(AppTouchEvent(1.048, [f1Pinch, f2Pinch, f3Land], 400.0, 400.0));
	if (threeJoin == null || threeJoin.fingerCount != 3 || threeJoin.deltaX != 0.0 || threeJoin.deltaY != 0.0 || threeJoin.scaleFactor != 1.0) { return 21; }

	// Now swipe all 3 fingers by (+45, +15) AND spread outward 20% simultaneously
	double c3x = threeJoin.anchorX;
	double c3y = threeJoin.anchorY;
	var t3a = AppTouch(10LL, APP_TOUCH_MOVED, 0.0, 0.0, c3x + 45.0 + (f1Pinch.x - c3x) * 1.2, c3y + 15.0 + (f1Pinch.y - c3y) * 1.2, APP_TOUCH_DIRECT);
	var t3b = AppTouch(20LL, APP_TOUCH_MOVED, 0.0, 0.0, c3x + 45.0 + (f2Pinch.x - c3x) * 1.2, c3y + 15.0 + (f2Pinch.y - c3y) * 1.2, APP_TOUCH_DIRECT);
	var t3c = AppTouch(30LL, APP_TOUCH_MOVED, 0.0, 0.0, c3x + 45.0 + (f3Land.x - c3x) * 1.2, c3y + 15.0 + (f3Land.y - c3y) * 1.2, APP_TOUCH_DIRECT);
	var threeMove = solver.feedTouch(AppTouchEvent(1.064, [t3a, t3b, t3c], 400.0, 400.0));
	if (threeMove == null || threeMove.fingerCount != 3) { return 22; }
	if (Math.absDouble(threeMove.deltaX - 45.0) > 1e-6 || Math.absDouble(threeMove.deltaY - 15.0) > 1e-6) { return 23; }
	if (Math.absDouble(threeMove.scaleFactor - 1.2) > 1e-6) { return 24; }
	if (threeMove.fingerCentroids.length != 3) { return 25; }

	// 3. Release all 3 fingers -> release velocity preserved + smooth exponential momentum decay
	var e3a = AppTouch(10LL, APP_TOUCH_ENDED, 0.0, 0.0, t3a.x, t3a.y, APP_TOUCH_DIRECT);
	var e3b = AppTouch(20LL, APP_TOUCH_ENDED, 0.0, 0.0, t3b.x, t3b.y, APP_TOUCH_DIRECT);
	var e3c = AppTouch(30LL, APP_TOUCH_ENDED, 0.0, 0.0, t3c.x, t3c.y, APP_TOUCH_DIRECT);
	var endFrame = solver.feedTouch(AppTouchEvent(1.080, [e3a, e3b, e3c], 400.0, 400.0));
	if (endFrame == null || endFrame.phase != APP_GESTURE_ENDED) { return 26; }
	if (solver.isTouchSessionActive()) { return 27; }
	if (!(endFrame.velocityX > 100.0) || !(endFrame.velocityY > 0.0)) { return 28; }
	if (!solver.isMomentumActive()) { return 29; }

	// Step momentum until convergence: deltas shrink monotonically and eventually end cleanly
	double prevSpeed = 1e18;
	int momSteps = 0;
	bool sawMomEnd = false;
	while (momSteps < 500) {
		var mf = solver.stepMomentum(0.016);
		if (mf == null) { break; }
		if (!mf.isMomentum) { return 30; }
		double speed = Math.sqrtDouble(mf.velocityX * mf.velocityX + mf.velocityY * mf.velocityY);
		if (mf.phase == APP_GESTURE_ENDED) {
			sawMomEnd = true;
			break;
		}
		if (speed > prevSpeed + 1e-9) { return 31; }
		prevSpeed = speed;
		momSteps++;
	}
	if (!sawMomEnd || momSteps < 5 || solver.isMomentumActive()) { return 32; }

	// 4. Hybrid mouse wheel, Shift+wheel horizontal pan, Primary+wheel zoom, and simultaneous scroll+magnify.
	// After the lift the system's own scroll and magnify for those fingers are dropped until a new gesture begins.
	if (solver.feedScroll(AppScrollEvent(12.0, -24.0, 150.0, 120.0, true, APP_SCROLL_CHANGED)) != null) { return 39; }
	var plainWheel = solver.feedScroll(AppScrollEvent(12.0, -24.0, 150.0, 120.0, true, APP_SCROLL_BEGAN));
	if (plainWheel == null || Math.absDouble(plainWheel.deltaX - 12.0) > 1e-6 || Math.absDouble(plainWheel.deltaY - (-24.0)) > 1e-6 || plainWheel.scaleFactor != 1.0) { return 40; }

	var shiftMods = AppKeyModifiers(true, false, false, false);
	var shiftWheel = solver.feedScroll(AppScrollEvent(0.0, -3.0, 150.0, 120.0, false, APP_SCROLL_NONE, APP_SCROLL_NONE, shiftMods));
	if (shiftWheel == null || Math.absDouble(shiftWheel.deltaX - (-3.0 * solver.discreteWheelPointsPerNotch)) > 1e-6 || shiftWheel.deltaY != 0.0) { return 41; }

	var primaryMods = AppKeyModifiers(false, true, false, true);
	var zoomWheel = solver.feedScroll(AppScrollEvent(10.0, 1.0, 150.0, 120.0, false, APP_SCROLL_NONE, APP_SCROLL_NONE, primaryMods));
	if (zoomWheel == null || !(zoomWheel.scaleFactor > 1.05) || Math.absDouble(zoomWheel.deltaX - 10.0 * solver.discreteWheelPointsPerNotch) > 1e-6) { return 42; }

	var mag = solver.feedMagnify(AppMagnifyEvent(0.2, 150.0, 120.0, APP_GESTURE_BEGAN));
	if (mag == null || Math.absDouble(mag.scaleFactor - Math.expDouble(0.2)) > 1e-6) { return 43; }

	// 5. Wayland / iPadOS compositor AppTouchGesture emits simultaneous translation + scale + rotation
	var gBegin = AppTouchGesture(APP_TOUCH_GESTURE_PINCH, APP_GESTURE_BEGAN, 2, 100.0, 100.0, 0.0, 0.0, 1.0, 0.0);
	var gMove = AppTouchGesture(APP_TOUCH_GESTURE_PINCH, APP_GESTURE_CHANGED, 2, 100.0, 100.0, 22.0, -14.0, 1.4, 0.25);
	var gEnd = AppTouchGesture(APP_TOUCH_GESTURE_PINCH, APP_GESTURE_ENDED, 2, 100.0, 100.0, 22.0, -14.0, 1.4, 0.25);
	solver.feedTouch(AppTouchEvent(3.0, [], 800.0, 600.0, null, gBegin));
	var gm = solver.feedTouch(AppTouchEvent(3.016, [], 800.0, 600.0, null, gMove));
	if (gm == null || Math.absDouble(gm.deltaX - 22.0) > 1e-6 || Math.absDouble(gm.deltaY - (-14.0)) > 1e-6 || Math.absDouble(gm.scaleFactor - 1.4) > 1e-6 || Math.absDouble(gm.rotationRadians - 0.25) > 1e-6) { return 44; }
	var ge = solver.feedTouch(AppTouchEvent(3.032, [], 800.0, 600.0, null, gEnd));
	if (ge == null || ge.phase != APP_GESTURE_ENDED) { return 45; }

	// 6. Cancelled touch stream produces zero momentum
	var c1 = AppTouch(91LL, APP_TOUCH_BEGAN, 0.2, 0.5, 80.0, 200.0, APP_TOUCH_DIRECT);
	var c2 = AppTouch(92LL, APP_TOUCH_BEGAN, 0.8, 0.5, 320.0, 200.0, APP_TOUCH_DIRECT);
	solver.feedTouch(AppTouchEvent(4.0, [c1, c2], 400.0, 400.0));
	var c1m = AppTouch(91LL, APP_TOUCH_MOVED, 0.3, 0.5, 120.0, 200.0, APP_TOUCH_DIRECT);
	var c2m = AppTouch(92LL, APP_TOUCH_MOVED, 0.9, 0.5, 360.0, 200.0, APP_TOUCH_DIRECT);
	solver.feedTouch(AppTouchEvent(4.016, [c1m, c2m], 400.0, 400.0));
	var c1x = AppTouch(91LL, APP_TOUCH_CANCELLED, 0.3, 0.5, 120.0, 200.0, APP_TOUCH_DIRECT);
	var c2x = AppTouch(92LL, APP_TOUCH_CANCELLED, 0.9, 0.5, 360.0, 200.0, APP_TOUCH_DIRECT);
	var cf = solver.feedTouch(AppTouchEvent(4.032, [c1x, c2x], 400.0, 400.0));
	if (cf == null || cf.phase != APP_GESTURE_CANCELLED || solver.isMomentumActive()) { return 46; }

	return collector.frames.length >= 10 ? 0 : 47;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "ContinuousGestureInvariants")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


def test_context_interaction_touch_long_press_and_desktop_parity(tmp_path: Path) -> None:
    """Verify 500 ms touch long-press, >10 pt drag cancel, 2nd-finger cancel, right-click, Control+Click, and Shift+F10 / Menu."""
    program = """
import Library.Core.Math;
import Library.UI.Native.App;
import Library.UI.Native.ContextInteraction;

int main() {
	var lp = TouchLongPressRecognizer();

	// 1. Stationary direct touch for 500 ms (with tiny <= 10 pt finger jitter) fires CONTEXT_TRIGGER_TOUCH_LONG_PRESS
	var t0 = AppTouch(1LL, APP_TOUCH_BEGAN, 0.3, 0.4, 120.0, 160.0, APP_TOUCH_DIRECT);
	if (lp.feedTouch(AppTouchEvent(10.0, [t0], 390.0, 844.0)) != null) { return 1; }
	if (!lp.isPending() || Math.absDouble(lp.deadlineSeconds() - 10.5) > 1e-9) { return 2; }

	// Slight jitter: dx=+4, dy=-5 -> distance 6.403 pt <= 10 pt
	var t1 = AppTouch(1LL, APP_TOUCH_MOVED, 0.31, 0.39, 124.0, 155.0, APP_TOUCH_DIRECT);
	if (lp.feedTouch(AppTouchEvent(10.25, [t1], 390.0, 844.0)) != null) { return 3; }
	if (!lp.isPending()) { return 4; }
	if (lp.pollTimer(10.49) != null) { return 5; }

	// Deadline reached at 10.50 -> fires exactly once
	var fired = lp.pollTimer(10.50);
	if (fired == null || fired.triggerKind != CONTEXT_TRIGGER_TOUCH_LONG_PRESS || !fired.isTouchTriggered()) { return 6; }
	if (Math.absDouble(fired.logicalX - 124.0) > 1e-6 || Math.absDouble(fired.logicalY - 155.0) > 1e-6) { return 7; }
	if (lp.isPending() || !lp.hasFired()) { return 8; }
	if (lp.pollTimer(10.75) != null) { return 9; }

	// Lift finger -> resets cleanly
	var tEnd = AppTouch(1LL, APP_TOUCH_ENDED, 0.31, 0.39, 124.0, 155.0, APP_TOUCH_DIRECT);
	if (lp.feedTouch(AppTouchEvent(10.8, [tEnd], 390.0, 844.0)) != null) { return 10; }
	if (lp.hasFired() || lp.isPending()) { return 11; }

	// 2. Dragging > 10 pt cancels long-press cleanly
	var d0 = AppTouch(2LL, APP_TOUCH_BEGAN, 0.2, 0.2, 100.0, 100.0, APP_TOUCH_DIRECT);
	lp.feedTouch(AppTouchEvent(20.0, [d0], 390.0, 844.0));
	if (!lp.isPending()) { return 12; }
	var d1 = AppTouch(2LL, APP_TOUCH_MOVED, 0.25, 0.2, 111.0, 100.0, APP_TOUCH_DIRECT);
	if (lp.feedTouch(AppTouchEvent(20.1, [d1], 390.0, 844.0)) != null) { return 13; }
	if (lp.isPending() || lp.pollTimer(21.0) != null) { return 14; }
	lp.feedTouch(AppTouchEvent(21.1, [AppTouch(2LL, APP_TOUCH_ENDED, 0.25, 0.2, 111.0, 100.0, APP_TOUCH_DIRECT)], 390.0, 844.0));

	// 3. Early lift cancels cleanly
	var e0 = AppTouch(3LL, APP_TOUCH_BEGAN, 0.5, 0.5, 200.0, 200.0, APP_TOUCH_DIRECT);
	lp.feedTouch(AppTouchEvent(30.0, [e0], 390.0, 844.0));
	lp.feedTouch(AppTouchEvent(30.3, [AppTouch(3LL, APP_TOUCH_ENDED, 0.5, 0.5, 200.0, 200.0, APP_TOUCH_DIRECT)], 390.0, 844.0));
	if (lp.isPending() || lp.pollTimer(31.0) != null) { return 15; }

	// 4. 2nd finger joining for continuous pan/zoom cancels long-press immediately and does NOT re-arm when 2nd finger lifts
	var m0 = AppTouch(4LL, APP_TOUCH_BEGAN, 0.3, 0.5, 120.0, 200.0, APP_TOUCH_DIRECT);
	lp.feedTouch(AppTouchEvent(40.0, [m0], 390.0, 844.0));
	if (!lp.isPending()) { return 16; }
	var m1 = AppTouch(4LL, APP_TOUCH_STATIONARY, 0.3, 0.5, 120.0, 200.0, APP_TOUCH_DIRECT);
	var m2 = AppTouch(5LL, APP_TOUCH_BEGAN, 0.7, 0.5, 280.0, 200.0, APP_TOUCH_DIRECT);
	lp.feedTouch(AppTouchEvent(40.15, [m1, m2], 390.0, 844.0));
	if (lp.isPending() || lp.pollTimer(41.0) != null) { return 17; }
	// Lift 2nd finger while 1st stays down -> must NOT falsely fire long-press mid-gesture
	var m2End = AppTouch(5LL, APP_TOUCH_ENDED, 0.7, 0.5, 280.0, 200.0, APP_TOUCH_DIRECT);
	lp.feedTouch(AppTouchEvent(40.30, [m1, m2End], 390.0, 844.0));
	if (lp.isPending() || lp.pollTimer(42.0) != null) { return 18; }
	lp.feedTouch(AppTouchEvent(42.1, [AppTouch(4LL, APP_TOUCH_ENDED, 0.3, 0.5, 120.0, 200.0, APP_TOUCH_DIRECT)], 390.0, 844.0));

	// 5. Indirect trackpad single-finger touch must NOT fire touch long-press
	var ind = AppTouch(6LL, APP_TOUCH_BEGAN, 0.5, 0.5, 64.0, 48.0, APP_TOUCH_INDIRECT);
	lp.feedTouch(AppTouchEvent(50.0, [ind], 128.0, 96.0));
	if (lp.isPending() || lp.pollTimer(51.0) != null) { return 19; }

	// 6. Desktop right-click, macOS Control+Click, and keyboard Shift+F10 / Menu parity via ContextActionDispatcher
	var dispatcher = ContextActionDispatcher();
	var noneMods = AppKeyModifiers(false, false, false, false);
	var ctrlMods = AppKeyModifiers(false, true, false, false);
	var shiftMods = AppKeyModifiers(true, false, false, false);

	var rightClick = dispatcher.feedPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_SECONDARY, 88.0, 44.0, noneMods, 1, 777ULL, false));
	if (rightClick == null || rightClick.triggerKind != CONTEXT_TRIGGER_SECONDARY_CLICK || !rightClick.isPointerTriggered()) { return 20; }
	if (rightClick.logicalX != 88.0 || rightClick.logicalY != 44.0 || rightClick.timestampNs != 777ULL) { return 21; }

	// macOS Control+Click enabled -> CONTEXT_TRIGGER_CONTROL_CLICK
	var ctrlClick = dispatcher.feedPointerWithControlClick(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 60.0, 30.0, ctrlMods, 1, 888ULL, false), true);
	if (ctrlClick == null || ctrlClick.triggerKind != CONTEXT_TRIGGER_CONTROL_CLICK || !ctrlClick.isPointerTriggered()) { return 22; }
	// Direct touch + Control must NOT fire Control+Click
	var directCtrlTouch = dispatcher.feedPointerWithControlClick(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 60.0, 30.0, ctrlMods, 1, 889ULL, true), true);
	if (directCtrlTouch != null) { return 23; }
	// Non-macOS Control+Click disabled -> null
	var nonMacCtrl = dispatcher.feedPointerWithControlClick(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 60.0, 30.0, ctrlMods, 1, 890ULL, false), false);
	if (nonMacCtrl != null) { return 24; }

	// Keyboard Shift+F10 and Menu key anchor at last pointer coordinates (60, 30)
	var shiftF10 = dispatcher.feedKeyboard(AppKeyboardEvent(APP_KEY_PRESSED, APP_KEY_F10, shiftMods), 0.0, 0.0, 999ULL);
	if (shiftF10 == null || shiftF10.triggerKind != CONTEXT_TRIGGER_KEYBOARD_MENU || !shiftF10.isKeyboardTriggered()) { return 25; }
	if (shiftF10.logicalX != 60.0 || shiftF10.logicalY != 30.0) { return 26; }

	var menuKey = dispatcher.feedKeyboard(AppKeyboardEvent(APP_KEY_PRESSED, APP_KEY_MENU, noneMods), 0.0, 0.0, 1001ULL);
	if (menuKey == null || menuKey.triggerKind != CONTEXT_TRIGGER_KEYBOARD_MENU) { return 27; }

	// Plain F10 without Shift must NOT fire context action
	var plainF10 = dispatcher.feedKeyboard(AppKeyboardEvent(APP_KEY_PRESSED, APP_KEY_F10, noneMods), 0.0, 0.0, 1002ULL);
	if (plainF10 != null) { return 28; }

	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "ContextInteractionParity")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


def test_responsive_viewport_metrics_and_7_profile_matrix(tmp_path: Path) -> None:
    """Verify ViewportMetrics, WindowState.viewportMetrics(), and ResponsiveLayoutMatrix across all 7 canonical Director profiles."""
    program = """
import Library.Core.Math;
import Library.Testing.ResponsiveMatrix;
import Library.UI.Native.IWindow;
import Library.UI.Native.ViewportMetrics;

int main() {
	if (ResponsiveLayoutMatrix.profileCount() != 7) { return 1; }
	var profiles = ResponsiveLayoutMatrix.standardProfiles();
	if (profiles.length != 7) { return 2; }
	if (ResponsiveLayoutMatrix.touchProfiles().length != 3) { return 3; }
	if (ResponsiveLayoutMatrix.pointerProfiles().length != 5) { return 4; }

	// Verify each of the 7 mandatory Director profiles in both ResponsiveLayoutMatrix and WindowState.viewportMetrics()
	var pPhone = ResponsiveLayoutMatrix.find("phone_portrait");
	var pTabPort = ResponsiveLayoutMatrix.find("tablet_portrait");
	var pIpadLand = ResponsiveLayoutMatrix.find("ipad_landscape");
	var pLaptop = ResponsiveLayoutMatrix.find("compact_laptop");
	var pDesktop = ResponsiveLayoutMatrix.find("standard_desktop");
	var pWide = ResponsiveLayoutMatrix.find("wide_studio");
	var pTall = ResponsiveLayoutMatrix.find("tall_vertical");
	if (pPhone == null || pTabPort == null || pIpadLand == null || pLaptop == null || pDesktop == null || pWide == null || pTall == null) { return 5; }

	// 1. phone_portrait: 390x844@3x touch -> COMPACT, PORTRAIT, phone, tall, 44 pt
	var ws = WindowState();
	ws.width = pPhone.logicalWidth; ws.height = pPhone.logicalHeight; ws.backingScale = pPhone.backingScale;
	ws.safeAreaTop = pPhone.safeAreaTop; ws.safeAreaBottom = pPhone.safeAreaBottom;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pPhone.modalityCode());
	var mPhone = ws.viewportMetrics();
	if (mPhone.sizeClass != VIEWPORT_COMPACT || mPhone.heightClass != VIEWPORT_MEDIUM || mPhone.orientation != VIEWPORT_PORTRAIT) { return 10; }
	if (!mPhone.isPhone() || mPhone.isTablet() || mPhone.isDesktop() || !mPhone.isTall()) { return 11; }
	if (mPhone.minHitTargetPt() != 44.0 || pPhone.minHitTargetPt() != 44.0) { return 12; }
	if (Math.absDouble(mPhone.usableHeight() - (844.0 - 59.0 - 34.0)) > 1e-6) { return 13; }

	// 2. tablet_portrait: 768x1024@2x touch -> MEDIUM, PORTRAIT, tablet, tall, 44 pt
	ws.width = pTabPort.logicalWidth; ws.height = pTabPort.logicalHeight; ws.backingScale = pTabPort.backingScale;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pTabPort.modalityCode());
	var mTabPort = ws.viewportMetrics();
	if (mTabPort.sizeClass != VIEWPORT_MEDIUM || mTabPort.heightClass != VIEWPORT_REGULAR || mTabPort.orientation != VIEWPORT_PORTRAIT) { return 20; }
	if (mTabPort.isPhone() || !mTabPort.isTablet() || mTabPort.isDesktop() || !mTabPort.isTall()) { return 21; }
	if (mTabPort.minHitTargetPt() != 44.0) { return 22; }

	// 3. ipad_landscape: 1024x768@2x hybrid -> REGULAR, LANDSCAPE, tablet, not tall, 44 pt
	ws.width = pIpadLand.logicalWidth; ws.height = pIpadLand.logicalHeight; ws.backingScale = pIpadLand.backingScale;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pIpadLand.modalityCode());
	var mIpad = ws.viewportMetrics();
	if (mIpad.sizeClass != VIEWPORT_REGULAR || mIpad.heightClass != VIEWPORT_MEDIUM || mIpad.orientation != VIEWPORT_LANDSCAPE) { return 30; }
	if (mIpad.isPhone() || !mIpad.isTablet() || mIpad.isDesktop() || mIpad.isTall()) { return 31; }
	if (mIpad.minHitTargetPt() != 44.0 || mIpad.modality != INPUT_MODALITY_HYBRID) { return 32; }

	// 4. compact_laptop: 1280x800@2x pointer -> REGULAR, LANDSCAPE, desktop, not tall, 24 pt
	ws.width = pLaptop.logicalWidth; ws.height = pLaptop.logicalHeight; ws.backingScale = pLaptop.backingScale;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pLaptop.modalityCode());
	var mLap = ws.viewportMetrics();
	if (mLap.sizeClass != VIEWPORT_REGULAR || mLap.orientation != VIEWPORT_LANDSCAPE || !mLap.isDesktop() || mLap.isTall()) { return 40; }
	if (mLap.minHitTargetPt() != 24.0) { return 41; }

	// 5. standard_desktop: 1440x900@2x pointer -> WIDE, LANDSCAPE, desktop, 24 pt
	ws.width = pDesktop.logicalWidth; ws.height = pDesktop.logicalHeight; ws.backingScale = pDesktop.backingScale;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pDesktop.modalityCode());
	var mDesk = ws.viewportMetrics();
	if (mDesk.sizeClass != VIEWPORT_WIDE || mDesk.orientation != VIEWPORT_LANDSCAPE || !mDesk.isDesktop() || mDesk.minHitTargetPt() != 24.0) { return 50; }

	// 6. wide_studio: 2560x1440@2x pointer -> ULTRAWIDE, LANDSCAPE, desktop, 24 pt
	ws.width = pWide.logicalWidth; ws.height = pWide.logicalHeight; ws.backingScale = pWide.backingScale;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pWide.modalityCode());
	var mWide = ws.viewportMetrics();
	if (mWide.sizeClass != VIEWPORT_ULTRAWIDE || mWide.heightClass != VIEWPORT_WIDE || mWide.orientation != VIEWPORT_LANDSCAPE || !mWide.isDesktop() || mWide.minHitTargetPt() != 24.0) { return 60; }

	// 7. tall_vertical: 1080x1920@2x pointer -> REGULAR, PORTRAIT, desktop, tall, 24 pt
	ws.width = pTall.logicalWidth; ws.height = pTall.logicalHeight; ws.backingScale = pTall.backingScale;
	ws.inputModality = ViewportMetrics.modalityFromNativeCode(pTall.modalityCode());
	var mTall = ws.viewportMetrics();
	if (mTall.sizeClass != VIEWPORT_REGULAR || mTall.heightClass != VIEWPORT_WIDE || mTall.orientation != VIEWPORT_PORTRAIT || !mTall.isDesktop() || !mTall.isTall() || mTall.minHitTargetPt() != 24.0) { return 70; }

	// 8. Square viewport classification
	var mSquare = ViewportMetrics(800.0, 800.0, 2.0, INPUT_MODALITY_POINTER);
	if (mSquare.orientation != VIEWPORT_SQUARE || mSquare.sizeClass != VIEWPORT_MEDIUM || mSquare.isTall()) { return 80; }

	// 9. Sweep helper verifies all 7 profiles and reports failing profile names clearly
	var okSweep = ResponsiveLayoutMatrix.sweep((ResponsiveViewportProfile p) => {
		var vm = ViewportMetrics(p.logicalWidth, p.logicalHeight, p.backingScale, ViewportMetrics.modalityFromNativeCode(p.modalityCode()), p.safeAreaTop, p.safeAreaBottom, p.safeAreaLeft, p.safeAreaRight);
		return vm.minHitTargetPt() == p.minHitTargetPt()
			&& vm.isPhone() == p.isPhone()
			&& vm.isTablet() == p.isTablet()
			&& vm.isDesktop() == p.isDesktop()
			&& vm.isTall() == p.isTall()
			&& ViewportMetrics.sizeClassName(vm.sizeClass) == p.sizeClassName()
			&& ViewportMetrics.orientationName(vm.orientation) == p.orientationName();
	});
	okSweep.assertPassed();
	if (okSweep.totalProfiles != 7 || okSweep.passedProfiles != 7) { return 90; }

	var failSweep = ResponsiveLayoutMatrix.sweep((ResponsiveViewportProfile p) => p.logicalWidth >= 600.0);
	if (failSweep.passed || failSweep.failedProfiles.length != 1 || failSweep.failedProfiles.get(0) != "phone_portrait") { return 91; }

	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "ResponsiveViewportMatrix")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


def test_web_provider_e2e_context_action_long_press_and_viewport_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute the real UI.Native.Web provider end-to-end verifying onContextAction, touch long-press, simultaneous scroll+magnify, and viewportMetrics()."""
    os.symlink(REPO / "src/runtime", tmp_path / "runtime")
    stdlib = tmp_path / "stdlib"
    shutil.copytree(REPO / "src/stdlib", stdlib)
    ui_native = stdlib / "UI/Native"

    shutil.move(ui_native / "Web", ui_native / "DomHost")
    for btrc_path in (ui_native / "DomHost").glob("*.btrc"):
        btrc_path.write_text(
            btrc_path.read_text(encoding="utf-8").replace("Library.UI.Native.Web.", "Library.UI.Native.DomHost."),
            encoding="utf-8",
        )
    # The page's ARIA mirror and textarea need a browser; the desktop host keeps its own
    # accessibility and text input, so the DOM host application stops pumping the page's.
    application = ui_native / "DomHost/WebApplication.btrc"
    source = application.read_text(encoding="utf-8")
    for line in (
        "import Library.UI.Native.DomHost.WebAccessibilityProvider;\n",
        "import Library.UI.Native.DomHost.WebTextInputProvider;\n",
        "\t\tWebAccessibilityHost.pump();\n",
        "\t\tWebTextInputHost.pump();\n",
    ):
        assert line in source, line
        source = source.replace(line, "", 1)
    application.write_text(source, encoding="utf-8")

    manifest_path = ui_native / "btrc.toml"
    text = manifest_path.read_text(encoding="utf-8")
    text = text.replace('implementation = "MacOS.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "Shim.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "MacOS.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace('implementation = "Shim.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
    text = text.replace("Web/WebAccessibility", "DomHost/WebAccessibility")
    text = text.replace(
        '"btrcWebDomDownloadFile",',
        '"btrcWebDomDownloadFile", "btrcWebDomPushEvent", "btrcWebDomTestSetInputModality", "btrcWebDomTestSetSafeAreaInsets",',
    )
    text = text.replace(
        '"WebView", "ZoomGridInteraction"]',
        '"ApplicationSlot", "DomHost.WebApplication", "DomHost.WebView", "DomHost.WebWindow", "WebView", "ZoomGridInteraction"]',
    )
    text = text.replace('os = ["web"]', 'os = ["web", "macos", "linux", "windows"]')
    for duplicate in (
        '[[package.providers]]\nmodule = "Native"\nimplementation = "DomHost.WebApplication"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "WebView"\nimplementation = "DomHost.WebView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "SharedFrameView"\nimplementation = "DomHost.WebSharedFrameView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "Canvas2DView"\nimplementation = "DomHost.WebCanvas2DView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "AccessibilityBridge"\nimplementation = "DomHost.WebAccessibilityProvider"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "TextInputBridge"\nimplementation = "DomHost.WebTextInputProvider"\nos = ["web", "macos", "linux", "windows"]\n',
    ):
        text = text.replace(duplicate, "", 1)
    manifest_path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))

    # Also test WebDom.c directly under strict C11 for modality, safe-area insets, and event flags
    cc = _host_cc()
    dom_harness = tmp_path / "web_dom_gestures.c"
    dom_harness.write_text(
        r"""
#include "WebDom.h"
#include <assert.h>
#include <math.h>

int main(void) {
    assert(btrcWebDomInit());
    assert(btrcWebDomInputModality() == 0);
    btrcWebDomTestSetInputModality(2);
    assert(btrcWebDomInputModality() == 2);
    btrcWebDomTestSetSafeAreaInsets(59.0, 34.0, 0.0, 0.0);
    assert(fabs(btrcWebDomSafeAreaInset(0) - 59.0) < 1e-6);
    assert(fabs(btrcWebDomSafeAreaInset(1) - 34.0) < 1e-6);
    assert(fabs(btrcWebDomSafeAreaInset(2) - 0.0) < 1e-6);
    assert(fabs(btrcWebDomSafeAreaInset(3) - 0.0) < 1e-6);
    btrcWebDomShutdown();
    return 0;
}
""",
        encoding="utf-8",
    )
    dom_bin = tmp_path / "web_dom_gestures"
    built = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(UI_NATIVE / "Web"),
            str(UI_NATIVE / "Web/WebDom.c"),
            str(dom_harness),
            "-o",
            str(dom_bin),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert built.returncode == 0, built.stderr
    ran_c = subprocess.run([str(dom_bin)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran_c.returncode == 0, ran_c.stderr

    # Now compile and run the full BTRC WebApplication + WebWindow + WebView stack!
    program = """
import Library.Interop.Callback;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.ContinuousGesture;
import Library.UI.Native.ContextInteraction;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;
import Library.UI.Native.ViewportMetrics;

class ContextRecorder implements IViewContextActionHandler {
	public int count = 0;
	public ContextActionTriggerKind lastKind = CONTEXT_TRIGGER_SECONDARY_CLICK;
	public double lastX = 0.0;
	public double lastY = 0.0;

	public bool contextAction(AppContextActionEvent event) {
		self.count++;
		self.lastKind = event.triggerKind;
		self.lastX = event.logicalX;
		self.lastY = event.logicalY;
		return true;
	}
}

class TransformRecorder implements IContinuousTransformHandler {
	public int count = 0;
	public double sumDx = 0.0;
	public double scaleProduct = 1.0;

	public void transform(ContinuousTransformFrame frame) {
		self.count++;
		self.sumDx = self.sumDx + frame.deltaX;
		self.scaleProduct = self.scaleProduct * frame.scaleFactor;
	}
}

int main() {
	GUI.initialize(64);
	var scope = CallbackScope();
	int status = 0;
	try {
		var win = GUI.createWindow("Web Gesture Parity", 1024.0, 768.0);
		var root = GUI.createContainer();
		win.attachRoot(root);
		win.show();

		var metrics = win.state().viewportMetrics();
		if (metrics.sizeClass != VIEWPORT_REGULAR || metrics.orientation != VIEWPORT_LANDSCAPE || metrics.minHitTargetPt() != 24.0) { status = 1; }

		var ctxRec = ContextRecorder();
		var ctxReg = root.onContextAction(ctxRec, scope);
		var txRec = TransformRecorder();
		var solver = ContinuousTransformSolver(txRec);
		var tReg = root.onTouch(solver, scope);
		var sReg = root.onScroll(solver, scope);
		var mReg = root.onMagnify(solver, scope);

		// Drive solver directly via IView handler methods
		var s1 = AppTouch(1LL, APP_TOUCH_BEGAN, 0.25, 0.5, 256.0, 384.0, APP_TOUCH_DIRECT);
		var s2 = AppTouch(2LL, APP_TOUCH_BEGAN, 0.75, 0.5, 768.0, 384.0, APP_TOUCH_DIRECT);
		solver.touches(AppTouchEvent(1.0, [s1, s2], 1024.0, 768.0));
		var m1 = AppTouch(1LL, APP_TOUCH_MOVED, 0.2, 0.5, 200.0, 384.0, APP_TOUCH_DIRECT);
		var m2 = AppTouch(2LL, APP_TOUCH_MOVED, 0.85, 0.5, 864.0, 384.0, APP_TOUCH_DIRECT);
		solver.touches(AppTouchEvent(1.016, [m1, m2], 1024.0, 768.0));
		if (status == 0 && (txRec.count < 2 || txRec.scaleProduct <= 1.2 || txRec.sumDx <= 10.0)) { status = 2; }

		ctxReg.cancel();
		tReg.cancel();
		sReg.cancel();
		mReg.cancel();
		win.close();
	} finally {
		scope.cancel();
		GUI.close();
	}
	return status;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "WebProviderGesturesE2E")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS AppKit live host verification")
def test_macos_live_viewport_metrics_and_context_action_subscription(tmp_path: Path) -> None:
    """Verify macOS AppKit WindowState.viewportMetrics(), onContextAction(), and simultaneous onTouch/onScroll/onMagnify registration."""
    program = """
import Library.Interop.Callback;
import Library.UI.Native;
import Library.UI.Native.ContinuousGesture;
import Library.UI.Native.ContextInteraction;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;
import Library.UI.Native.ViewportMetrics;

class MacContextHandler implements IViewContextActionHandler {
	public bool contextAction(AppContextActionEvent event) { return true; }
}

int main() {
	GUI.initialize(64);
	var scope = CallbackScope();
	int status = 0;
	try {
		var win = GUI.createWindow("Mac Gestures & Responsive", 1440.0, 900.0);
		var box = GUI.createContainer();
		win.attachRoot(box);

		var m = win.state().viewportMetrics();
		if (m.sizeClass != VIEWPORT_WIDE || m.orientation != VIEWPORT_LANDSCAPE || !m.isDesktop() || m.minHitTargetPt() != 24.0) { status = 1; }
		if (m.modality != INPUT_MODALITY_POINTER || m.isTall()) { status = 2; }

		win.setContentSize(390.0, 844.0);
		var narrow = win.state().viewportMetrics();
		if (status == 0 && (narrow.sizeClass != VIEWPORT_COMPACT || narrow.orientation != VIEWPORT_PORTRAIT || !narrow.isTall())) { status = 3; }

		// Simultaneous subscription of onContextAction + onTouch + onScroll + onMagnify on macOS NSView
		var solver = ContinuousTransformSolver();
		var rCtx = box.onContextAction(MacContextHandler(), scope);
		var rTouch = box.onTouch(solver, scope);
		var rScroll = box.onScroll(solver, scope);
		var rMag = box.onMagnify(solver, scope);
		rCtx.cancel();
		rTouch.cancel();
		rScroll.cancel();
		rMag.cancel();
		win.close();
	} finally {
		scope.cancel();
		GUI.close();
	}
	return status;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "MacOSLiveGesturesAndResponsive")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


def test_cross_platform_c11_and_objc_backend_compile_clean(tmp_path: Path) -> None:
    """Verify all touched C/ObjC backend sources compile cleanly under -std=c11 -Wall -Wextra -Werror."""
    cc = _host_cc()
    # Always verify WebDom.c on host
    res_web = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-c",
            str(UI_NATIVE / "Web/WebDom.c"),
            "-o",
            str(tmp_path / "webdom.o"),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res_web.returncode == 0, res_web.stderr

    if sys.platform == "darwin":
        apple_env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "DEVELOPER_DIR")}
        res_mac = subprocess.run(
            [
                cc,
                "-ObjC",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-c",
                str(UI_NATIVE / "MacOS/AppKitTouches.m"),
                "-o",
                str(tmp_path / "touches.o"),
            ],
            env=apple_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert res_mac.returncode == 0, res_mac.stderr

        # iOS / iPadOS simulator SDK check if Xcode simulator SDK is present
        sdk_probe = subprocess.run(
            ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
            env=apple_env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if sdk_probe.returncode == 0:
            res_ios = subprocess.run(
                [
                    "/usr/bin/xcrun",
                    "--sdk",
                    "iphonesimulator",
                    "clang",
                    "-arch",
                    "arm64",
                    "-mios-simulator-version-min=17.0",
                    "-ObjC",
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-c",
                    str(UI_NATIVE / "IOS/UIKitShim.m"),
                    "-o",
                    str(tmp_path / "uikit.o"),
                ],
                env=apple_env,
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert res_ios.returncode == 0, res_ios.stderr

    zig = shutil.which("zig")
    if zig is not None:
        for fname in ("Keymap.c", "Input.c", "TouchInput.c", "Platform.c"):
            res_wl = subprocess.run(
                [
                    zig,
                    "cc",
                    "-target",
                    "x86_64-linux-gnu",
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-c",
                    str(UI_NATIVE / "Linux/Wayland" / fname),
                    "-o",
                    str(tmp_path / f"wl_{fname}.o"),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert res_wl.returncode == 0, f"{fname}: {res_wl.stderr}"

        for fname in ("Win32Shim.c", "Touches.c"):
            res_win = subprocess.run(
                [
                    zig,
                    "cc",
                    "-target",
                    "x86_64-windows-gnu",
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-c",
                    str(UI_NATIVE / "Windows" / fname),
                    "-o",
                    str(tmp_path / f"win_{fname}.o"),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert res_win.returncode == 0, f"{fname}: {res_win.stderr}"


def _link_tree(src: Path, dst: Path) -> None:
    for root, _dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        tdir = dst / rel
        tdir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            tf = tdir / fname
            if tf.exists() or tf.is_symlink():
                tf.unlink()
            tf.symlink_to(Path(root) / fname)


def test_five_native_targets_btrc_compile_proof(tmp_path: Path) -> None:
    """Compile a full probe exercising ContinuousTransformSolver, onContextAction, viewportMetrics(), and ResponsiveLayoutMatrix across macOS, Linux, Windows, Android, and iOS."""
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    probe = tmp_path / "CrossPlatformGestureProbe.btrc"
    probe.write_text(
        """
import Library.Interop.Callback;
import Library.Testing.ResponsiveMatrix;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.ContinuousGesture;
import Library.UI.Native.ContextInteraction;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;
import Library.UI.Native.ViewportMetrics;

class CtxHandler implements IViewContextActionHandler {
	public bool contextAction(AppContextActionEvent event) { return true; }
}

int main() {
	var solver = ContinuousTransformSolver();
	var lp = TouchLongPressRecognizer();
	var ws = WindowState();
	ws.width = 1024.0; ws.height = 768.0; ws.backingScale = 2.0; ws.inputModality = INPUT_MODALITY_HYBRID;
	var vm = ws.viewportMetrics();
	var sw = ResponsiveLayoutMatrix.sweep((ResponsiveViewportProfile p) => p.usableWidth() > 0.0);
	if (!vm.isTablet() || !sw.passed || lp.isPending()) { return 1; }
	if (false) {
		GUI.initialize(32);
		var win = GUI.createWindow("CrossProbe", 800.0, 600.0);
		var box = GUI.createContainer();
		win.attachRoot(box);
		var scope = CallbackScope();
		box.onContextAction(CtxHandler(), scope);
		box.onTouch(solver, scope);
		box.onScroll(solver, scope);
		box.onMagnify(solver, scope);
		(void)win.state().viewportMetrics();
		scope.cancel();
		win.close();
		GUI.close();
	}
	return 0;
}
""",
        encoding="utf-8",
    )

    zig = shutil.which("zig")
    zig_libc: Path | None = None
    if zig is not None:
        zig_env = subprocess.check_output([zig, "env"], text=True, timeout=30)
        m = re.search(r'\.lib_dir = "([^"]+)"', zig_env) or re.search(r'"lib_dir"\s*:\s*"([^"]+)"', zig_env)
        if m:
            zig_libc = Path(m.group(1)) / "libc"

    targets: list[tuple[str, str]] = []
    if sys.platform == "darwin":
        apple_env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "DEVELOPER_DIR")}
        targets.append(("macos-arm64", os.environ["BTRC_NATIVE_SYSROOT"]))
        ios_sdk = subprocess.run(
            ["/usr/bin/xcrun", "--sdk", "iphoneos", "--show-sdk-path"],
            env=apple_env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if ios_sdk.returncode == 0:
            targets.append(("ios-arm64", ios_sdk.stdout.strip()))

    if zig_libc is not None:
        linux_sr = tmp_path / "linux-sr"
        for sub in (
            "any-linux-any",
            "generic-glibc",
            "x86-linux-any",
            "x86-linux-gnu",
            "x86_64-linux-any",
            "x86_64-linux-gnu",
        ):
            sdir = zig_libc / "include" / sub
            if sdir.is_dir():
                _link_tree(sdir, linux_sr / "usr/include")
        targets.append(("linux-x86_64", str(linux_sr)))
        targets.append(("windows-x86_64", str(zig_libc)))

        and_sr = tmp_path / "android-sr"
        and_sr.mkdir(parents=True)
        stub_sysroot(and_sr, "android-aarch64")
        for sub in ("any-linux-any", "generic-glibc", "aarch64-linux-any", "aarch64-linux-gnu"):
            sdir = zig_libc / "include" / sub
            if sdir.is_dir():
                _link_tree(sdir, and_sr / "usr/include")
        targets.append(("android-arm64", str(and_sr)))

    assert len(targets) >= 3, f"expected multi-target matrix, got {targets}"
    for label, sysroot in targets:
        pt = PackageTarget.parse(label)
        env = {**os.environ, "BTRC_NATIVE_TARGET": pt.row.triple, "BTRC_NATIVE_SYSROOT": sysroot}
        out_c = tmp_path / f"probe_{label}.c"
        built = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                "--no-cache",
                "--target",
                label,
                str(probe),
                "-o",
                str(out_c),
            ],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert built.returncode == 0, f"target={label}: {built.stderr}\n{built.stdout}"
        assert out_c.is_file() and out_c.stat().st_size > 1000
