"""Wave F2 tests: demand-driven display-link, automated UI teardown, Web fixes, OS primitives, and mask provenance."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.compiler.python.frontend import sources as frontend_sources
from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanReader
from tests.harness.toolchains import RUN_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.dom_host_fixtures import keep_host_services

REPO = Path(__file__).resolve().parents[3]
GUI_LOCK = Path.home() / ".cache/btrc/tools/withlock.sh"


def _compile_and_link_host(source: str, tmp_path: Path, name: str) -> tuple[Path, Path]:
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
    cc = "/usr/bin/clang" if sys.platform == "darwin" else (shutil.which("clang") or shutil.which("cc") or "cc")
    cxx = "/usr/bin/clang++" if sys.platform == "darwin" else (shutil.which("clang++") or shutil.which("c++") or "c++")
    NativePlanBuilder().build(
        plan_path=plan_path,
        generated_c=c_path,
        output=executable,
        cc=cc,
        cxx=cxx,
    )
    return executable, plan_path


def test_platform_primitives_and_no_framework_leak(tmp_path: Path) -> None:
    """Verify Platform.hostname/cpuCount/totalMemoryBytes/openPath/revealPath and zero framework leakage."""
    program = """
import Library.System.Platform;

int main() {
	string host = Platform.hostname();
	if (host.isEmpty()) { return 1; }
	int cpus = Platform.cpuCount();
	if (cpus < 1) { return 2; }
	unsigned long long mem = Platform.totalMemoryBytes();
	if (mem < 67108864ULL) { return 3; }
	if (Platform.openPath("")) { return 4; }
	if (Platform.revealPath("")) { return 5; }
	if (Platform.openPath("/nonexistent/btrc-wave-f2-definitely-missing-path")) { return 6; }
	if (Platform.revealPath("/nonexistent/btrc-wave-f2-definitely-missing-path")) { return 7; }
	return 0;
}
"""
    exe, plan_path = _compile_and_link_host(program, tmp_path, "PlatformPrimitives")
    plan = NativePlanReader().read(plan_path)
    if sys.platform == "darwin":
        assert "CoreFoundation" not in plan.frameworks, plan.frameworks
        assert "Security" not in plan.frameworks, plan.frameworks
        assert "AppKit" not in plan.frameworks, plan.frameworks

    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert run.returncode == 0, f"rc={run.returncode}\nstdout={run.stdout}\nstderr={run.stderr}"


def test_image_codec_mask_provenance(tmp_path: Path) -> None:
    """Verify ImageCodec.segmentForegroundMaskWithProvenance reports engine provenance accurately."""
    program = """
import Library.Media.Image.ImageCodec;
import Library.Media.Image.Pixels;

int main() {
	Image empty = Image.empty();
	ForegroundMask emptyMask = ImageCodec.segmentForegroundMaskWithProvenance(empty, 8, 8);
	if (emptyMask.provenance != MASK_PROVENANCE_BORDER_HEURISTIC) { return 1; }
	if (emptyMask.isHardwareML()) { return 2; }

	Image scene = Image(64, 64);
	scene.fill(RGBA(240, 240, 240));
	for (int y = 16; y < 48; y++) {
		for (int x = 16; x < 48; x++) {
			scene.setPixel(x, y, RGBA(20, 40, 180));
		}
	}
	ForegroundMask mask = ImageCodec.segmentForegroundMaskWithProvenance(scene, 32, 32);
	if (mask.width != 32 || mask.height != 32 || mask.pixels.length != 1024) { return 3; }
	bool expectedMl = (mask.provenance == MASK_PROVENANCE_APPLE_VISION);
	if (mask.isHardwareML() != expectedMl) { return 4; }
	return 0;
}
"""
    exe, _ = _compile_and_link_host(program, tmp_path, "MaskProvenanceProbe")
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert run.returncode == 0, f"rc={run.returncode}\nstdout={run.stdout}\nstderr={run.stderr}"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS AppKit focus-ring preservation check")
def test_macos_text_field_preserves_focus_ring_none(tmp_path: Path) -> None:
    """Verify AppKitControls/AppKitDisplay preserve NSFocusRingTypeNone on borderless and bordered NSTextField."""
    driver = tmp_path / "focus_ring_probe.m"
    driver.write_text(
        """
#import <AppKit/AppKit.h>
#include <assert.h>
#include "AppKit.h"

int main(void) {
	@autoreleasepool {
		NSTextField *borderless = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 120, 24)];
		[borderless setFocusRingType:NSFocusRingTypeNone];
		[borderless btrcSetBorderless:YES height:24.0];
		assert([borderless focusRingType] == NSFocusRingTypeNone);
		assert(![borderless isBordered]);
		[borderless btrcApplySingleBezelForHeight:24.0];
		assert([borderless focusRingType] == NSFocusRingTypeNone);
		assert(![borderless isBordered]);

		NSTextField *bordered = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 120, 24)];
		[bordered setFocusRingType:NSFocusRingTypeNone];
		[bordered btrcApplySingleBezelForHeight:24.0];
		assert([bordered focusRingType] == NSFocusRingTypeNone);
		assert([bordered isBezeled]);

		NSTextField *restored = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 120, 24)];
		[restored setFocusRingType:NSFocusRingTypeNone];
		[restored btrcSetBorderless:YES height:24.0];
		[restored btrcSetBorderless:NO height:24.0];
		assert([restored focusRingType] == NSFocusRingTypeNone);
		assert([restored isBezeled]);

		NSButton *b1 = [[NSButton alloc] initWithFrame:NSMakeRect(0, 0, 80, 24)];
		NSButton *b2 = [[NSButton alloc] initWithFrame:NSMakeRect(0, 0, 80, 24)];
		assert([b1 btrcObjectIdentity] != 0);
		assert([b1 btrcObjectIdentity] != [b2 btrcObjectIdentity]);

		NSPopUpButton *popup = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(0, 0, 140, 60) pullsDown:NO];
		[popup setControlSize:NSControlSizeRegular];
		[popup setFont:[NSFont systemFontOfSize:13.0]];
		double regularH = [popup btrcIntrinsicHeight];
		assert(regularH > 0.0 && regularH < 60.0);
		if ([popup respondsToSelector:NSSelectorFromString(@"_layoutEngine")]) {
			assert([popup performSelector:NSSelectorFromString(@"_layoutEngine")] == nil);
		}
		[popup setControlSize:NSControlSizeLarge];
		[popup setFont:[NSFont systemFontOfSize:20.0]];
		double largeH = [popup btrcIntrinsicHeight];
		assert(largeH > regularH);
		[popup setControlSize:NSControlSizeRegular];
		[popup setFont:[NSFont systemFontOfSize:13.0]];
		assert([popup btrcIntrinsicHeight] == regularH);
		if ([popup respondsToSelector:NSSelectorFromString(@"_layoutEngine")]) {
			assert([popup performSelector:NSSelectorFromString(@"_layoutEngine")] == nil);
		}
	}
	return 0;
}
""",
        encoding="utf-8",
    )
    mac_dir = REPO / "src/stdlib/UI/Native/MacOS"
    binary = tmp_path / "focus_ring_probe"
    compiled = subprocess.run(
        [
            "/usr/bin/clang",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(mac_dir),
            str(mac_dir / "AppKitControls.m"),
            str(mac_dir / "AppKitDisplay.m"),
            str(driver),
            "-framework",
            "AppKit",
            "-framework",
            "QuartzCore",
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    executed = subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert executed.returncode == 0, executed.stdout + executed.stderr


@pytest.mark.skipif(
    sys.platform != "darwin",
    reason="Live AppKit display-link, scope retirement, and clipboard check",
)
def test_macos_live_display_link_retire_scope_clipboard_and_panel(
    tmp_path: Path,
) -> None:
    """Verify live macOS AppKit display-link (0 Hz idle -> active -> 0 Hz idle), retireScope, window.scope(), Clipboard, and Panel."""
    program = """
import Library.Core.Collections.Vector;
import Library.Core.Time.Timer;
import Library.Interop.Callback;
import Library.Media.Image;
import Library.UI.Native;
import Library.UI.Native.Clipboard;
import Library.UI.Native.IApplication;
import Library.UI.Native.IButton;
import Library.UI.Native.IClipboard;
import Library.UI.Native.IPanel;
import Library.UI.Native.ISelect;
import Library.UI.Native.IWindow;

class DisplayLinkProbe implements IWindowDisplayFrameHandler {
	public IWindow window;
	public int tickCount = 0;
	public unsigned long long lastSequence = 0ULL;
	public bool invalidEvent = false;
	public int stopAfter = 4;

	public DisplayLinkProbe(IWindow window) { self.window = window; }

	public void displayFrame(DisplayFrameEvent event) {
		self.tickCount++;
		if (event.timestampNs == 0ULL || event.targetTimestampNs <= event.timestampNs) { self.invalidEvent = true; }
		if (event.refreshRateMillihertz < 20000 || event.refreshRateMillihertz > 500000) { self.invalidEvent = true; }
		if (!(event.displayScale > 0.0)) { self.invalidEvent = true; }
		if (event.sequence <= self.lastSequence) { self.invalidEvent = true; }
		self.lastSequence = event.sequence;
		if (self.tickCount >= self.stopAfter) {
			self.window.setDisplayFrameActive(false);
		}
	}
}

class ReentrantCloseProbe implements IWindowDisplayFrameHandler {
	public IWindow window;
	public CallbackScope extraScope;
	public bool closedInsideTick = false;

	public ReentrantCloseProbe(IWindow window, CallbackScope extraScope) {
		self.window = window;
		self.extraScope = extraScope;
	}

	public void displayFrame(DisplayFrameEvent event) {
		if (!self.closedInsideTick) {
			self.closedInsideTick = true;
			GUI.retireScope(self.extraScope);
			self.window.close();
		}
	}
}

class PhaseDriver implements IApplicationWork {
	public IWindow win1;
	public IWindow win2;
	public DisplayLinkProbe probe1;
	public ReentrantCloseProbe probe2;
	public int phase = 0;
	public int ticksBeforeActivate = -1;
	public int ticksAtDeactivate = -1;
	public int ticksAfterIdle = -1;
	public int failureCode = 0;

	public PhaseDriver(IWindow win1, IWindow win2, DisplayLinkProbe probe1, ReentrantCloseProbe probe2) {
		self.win1 = win1;
		self.win2 = win2;
		self.probe1 = probe1;
		self.probe2 = probe2;
	}

	public void run() {
		if (self.phase == 0) {
			// Idle check: display-link must be 0 Hz before activation.
			self.ticksBeforeActivate = self.probe1.tickCount;
			if (self.ticksBeforeActivate != 0) {
				self.failureCode = 10;
				GUI.requestQuit();
				return;
			}
			self.win1.setDisplayFrameActive(true);
			if (!self.win1.isDisplayFrameActive()) {
				self.failureCode = 11;
				GUI.requestQuit();
				return;
			}
			self.win2.setDisplayFrameActive(true);
			self.phase = 1;
			GUI.postAfter(0.5, self);
			return;
		}
		if (self.phase == 1) {
			if (self.probe1.invalidEvent) { self.failureCode = 12; GUI.requestQuit(); return; }
			if (self.probe1.tickCount < 4) { self.failureCode = 13; GUI.requestQuit(); return; }
			if (self.win1.isDisplayFrameActive()) { self.failureCode = 14; GUI.requestQuit(); return; }
			if (!self.probe2.closedInsideTick || self.win2.isOpen()) { self.failureCode = 15; GUI.requestQuit(); return; }
			self.ticksAtDeactivate = self.probe1.tickCount;
			self.phase = 2;
			GUI.postAfter(0.15, self);
			return;
		}
		// Post-deactivation idle check: 0 ticks while inactive.
		self.ticksAfterIdle = self.probe1.tickCount;
		if (self.ticksAfterIdle != self.ticksAtDeactivate) {
			self.failureCode = 16;
		}
		GUI.requestQuit();
	}
}

int main() {
	GUI.initialize(64);
	int status = 0;
	bool ranLoop = false;
	try {
		// 1. Clipboard roundtrip through static Clipboard and GUI.clipboard()
		string? savedClipboard = Clipboard.getText();
		try {
			string token = "btrc-wave-f2-live-clipboard-ok";
			if (!Clipboard.setText(token)) { status = 1; }
			else if (!Clipboard.hasText()) { status = 2; }
			else if (Clipboard.getText() != token) { status = 3; }
			else if (GUI.clipboard().getText() != token) { status = 4; }
		} finally {
			if (savedClipboard != null) { Clipboard.setText((string)savedClipboard); }
		}

		// 2. Panel darkAppearance / hasCustomAppearance
		if (status == 0) {
			var panel = GUI.createPanel(RGBA(24, 24, 28), 6.0);
			if (panel.hasCustomAppearance()) { status = 5; }
			panel.setDarkAppearance(true);
			if (!panel.darkAppearance() || !panel.hasCustomAppearance()) { status = 6; }
			panel.setDarkAppearance(false);
			if (panel.darkAppearance() || !panel.hasCustomAppearance()) { status = 7; }
			panel.inheritAppearance();
			if (panel.hasCustomAppearance()) { status = 8; }
			panel.close();
		}

		// 2b. O(1) MacOSButton/ActionQueue cancelPendingActions + swap-remove unbind, and MacOSSelect arrange/sizing
		if (status == 0) {
			Vector<IButton> buttons = [];
			for (int i = 0; i < 64; i++) {
				var btn = GUI.createButton(f"B{i}");
				buttons.push(btn);
			}
			for (int i = 0; i < buttons.length; i++) { buttons.get(i).cancelPendingActions(); }
			// Close middle/even indices first to exercise swap-remove in MacOSActionQueue._bindingIndex
			for (int i = 0; i < buttons.length; i += 2) { buttons.get(i).close(); }
			for (int i = 1; i < buttons.length; i += 2) {
				buttons.get(i).cancelPendingActions();
				buttons.get(i).close();
			}
			var selHost = GUI.createPanel(RGBA(24, 24, 28), 0.0);
			var select = GUI.createSelect();
			selHost.attach(select);
			select.setItems(["One", "Two"], 0);
			select.setFont(13.0);
			double regularSel = select.fittingHeight();
			select.arrange(0.0, 0.0, 180.0, 60.0);
			select.setFont(20.0);
			double largeSel = select.fittingHeight();
			select.setFont(13.0);
			if (!(regularSel > 0.0) || !(largeSel > regularSel) || select.fittingHeight() != regularSel) { status = 9; }
			selHost.detach(select);
			select.close();
			selHost.close();
		}

		// 3. Demand-driven display-link + window.scope() + re-entrant retireScope/close
		if (status == 0) {
			var win1 = GUI.createWindow("Wave F2 DisplayLink", 320.0, 200.0);
			var win2 = GUI.createWindow("Wave F2 Teardown", 240.0, 160.0);
			var probe1 = DisplayLinkProbe(win1);
			var extraScope = CallbackScope();
			var probe2 = ReentrantCloseProbe(win2, extraScope);
			// Register on window-owned scopes (no manual CallbackScope or retiringScopes needed!)
			win1.onDisplayFrame(probe1, win1.scope());
			win2.onDisplayFrame(probe2, win2.scope());
			win2.onDisplayFrame(probe2, extraScope);
			win1.show();
			win2.show();
			var driver = PhaseDriver(win1, win2, probe1, probe2);
			GUI.postAfter(0.12, driver);
			ranLoop = true;
			GUI.run();
			status = driver.failureCode;
		}
	} finally {
		if (!ranLoop) { GUI.close(); }
	}
	return status;
}
"""
    exe, _ = _compile_and_link_host(program, tmp_path, "MacOSWaveF2Live")
    env = dict(os.environ)
    env["BTRC_GUI_BACKGROUND"] = "1"
    cmd = ["perl", "-e", "alarm 90; exec @ARGV", str(exe)]
    if GUI_LOCK.is_file():
        cmd = [str(GUI_LOCK), "gui-capture", *cmd]
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)
    assert run.returncode == 0, f"rc={run.returncode}\nstdout={run.stdout}\nstderr={run.stderr}"


def test_web_wave_f2_displaylink_scope_noops_and_webgpu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify every Wave F2 Web fix end-to-end: display-link, refreshRate, precise wheel, magnify, touch, grid, SVG symbol, slider reset, allowOrigin, WebGPUCanvas."""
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

    manifest_path = ui_native / "btrc.toml"
    text = manifest_path.read_text(encoding="utf-8")
    text = text.replace(
        'implementation = "MacOS.GUIProvider"',
        'implementation = "DomHost.WebApplication"',
    )
    text = text.replace(
        'implementation = "Shim.GUIProvider"',
        'implementation = "DomHost.WebApplication"',
    )
    text = text.replace('implementation = "MacOS.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace('implementation = "Shim.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
    text = text.replace(
        '"btrcWebDomDownloadFile",',
        '"btrcWebDomDownloadFile", "btrcWebDomPushEvent", "btrcWebDomPushDisplayFrame", "btrcWebDomWindowIsDisplayFrameActive", "btrcWebDomElementGridColumns", "btrcWebDomElementGridRows", "btrcWebDomElementGridHidden", "btrcWebDomElementButtonSymbol", "btrcWebDomElementButtonSvg", "btrcWebDomElementText", "btrcWebDomElementIframeAllowedOrigins",',
    )
    text = text.replace(
        '"btrcWebDomDownloadFile.path",',
        '"btrcWebDomDownloadFile.path", "btrcWebDomPushEvent.text",',
    )
    text = text.replace(
        '"WebView", "ZoomGridInteraction"]',
        '"ApplicationSlot", "DomHost.WebApplication", "DomHost.WebGPUCanvas", "DomHost.WebView", "DomHost.WebWindow", "WebView", "ZoomGridInteraction"]',
    )
    text = text.replace('os = ["web"]', 'os = ["web", "macos", "linux", "windows"]')
    text = keep_host_services(ui_native, text)
    for duplicate in (
        '[[package.providers]]\nmodule = "Native"\nimplementation = "DomHost.WebApplication"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "WebView"\nimplementation = "DomHost.WebView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "SharedFrameView"\nimplementation = "DomHost.WebSharedFrameView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "Canvas2DView"\nimplementation = "DomHost.WebCanvas2DView"\nos = ["web", "macos", "linux", "windows"]\n',
    ):
        text = text.replace(duplicate, "", 1)
    manifest_path.write_text(text, encoding="utf-8")

    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))

    program = """
import Library.Core.Bytes;
import Library.Core.Collections.Map;
import Library.Core.Text.Strings;
import Library.GPU.GPUSurfaceRenderer;
import Library.Interop.Callback;
import Library.Media.Image;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.ApplicationSlot;
import Library.UI.Native.Clipboard;
import Library.UI.Native.ControlEvents;
import Library.UI.Native.DomHost.WebApplication;
import Library.UI.Native.DomHost.WebGPUCanvas;
import Library.UI.Native.DomHost.WebView;
import Library.UI.Native.DomHost.WebWindow;
import Library.UI.Native.IWindow;
import Library.UI.Native.WebView;

class FrameRec implements IWindowDisplayFrameHandler {
	public int count = 0;
	public int lastMhz = 0;
	public unsigned long long lastSeq = 0ULL;
	public void displayFrame(DisplayFrameEvent ev) {
		self.count++;
		self.lastMhz = ev.refreshRateMillihertz;
		self.lastSeq = ev.sequence;
	}
}

class ScrollRec implements IViewScrollHandler {
	public int count = 0;
	public bool lastPrecise = true;
	public bool scroll(AppScrollEvent ev) {
		self.count++;
		self.lastPrecise = ev.precise;
		return true;
	}
}

class MagnifyRec implements IViewMagnifyHandler {
	public int count = 0;
	public double lastMag = 0.0;
	public bool magnify(AppMagnifyEvent ev) {
		self.count++;
		self.lastMag = ev.magnification;
		return true;
	}
}

class TouchRec implements IViewTouchHandler {
	public int count = 0;
	public int lastTouches = 0;
	public bool touches(AppTouchEvent ev) {
		self.count++;
		self.lastTouches = ev.touches.length;
		return true;
	}
}

class SliderRec implements ISliderControlEventHandler {
	public int commits = 0;
	public double lastVal = -1.0;
	public void sliderEvent(SliderControlEvent ev) {
		self.commits++;
		self.lastVal = ev.value;
	}
}

class NavRec implements IWebNavigationHandler {
	public int allowed = 0;
	public int refused = 0;
	public void webNavigation(WebNavigationEvent ev) {
		if (ev.outcome == WEB_NAVIGATION_ALLOWED) { self.allowed++; }
		else if (ev.outcome == WEB_NAVIGATION_REFUSED) { self.refused++; }
	}
}

int main() {
	var app = WebApplication(32);
	GUIApplicationSlot.active = app;
	var win = (IWebWindow?)app.createWindow("Web Wave F2", 800.0, 600.0);
	if (win == null) { return 90; }

	// 1. Display-link + measured refresh rate + window.scope() + retireScope
	var frameRec = FrameRec();
	win.onDisplayFrame(frameRec, win.scope());
	if (win.isDisplayFrameActive()) { return 1; }
	btrcWebDomPushDisplayFrame(win.elementId(), 1000000ULL, 9333333ULL, 120000, 2.0, 1ULL);
	app.serviceTurn();
	if (frameRec.count != 0) { return 2; } // inactive -> 0 ticks!

	win.setDisplayFrameActive(true);
	if (!btrcWebDomWindowIsDisplayFrameActive(win.elementId())) { return 3; }
	btrcWebDomPushDisplayFrame(win.elementId(), 10000000ULL, 18333333ULL, 120000, 2.0, 2ULL);
	app.serviceTurn();
	if (frameRec.count != 1 || frameRec.lastMhz != 120000 || frameRec.lastSeq != 2ULL) { return 4; }
	if (win.state().refreshRateMillihertz != 120000) { return 5; }
	win.setDisplayFrameActive(false);
	if (btrcWebDomWindowIsDisplayFrameActive(win.elementId())) { return 6; }

	// 2. Clipboard
	if (!Clipboard.setText("web-clip-ok") || !Clipboard.hasText() || Clipboard.getText() != "web-clip-ok") { return 7; }

	// 3. Wheel precise flag (deltaMode !== 0 -> false; deltaMode === 0 -> true), onMagnify, onTouch
	var panel = WebPanel(RGBA(16, 16, 20), 4.0);
	panel.setDarkAppearance(true);
	if (!panel.darkAppearance() || !panel.hasCustomAppearance()) { return 8; }
	var scrollRec = ScrollRec();
	var magRec = MagnifyRec();
	var touchRec = TouchRec();
	panel.onScroll(scrollRec, win.scope());
	panel.onMagnify(magRec, win.scope());
	panel.onTouch(touchRec, win.scope());

	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_WHEEL, panel.elementId(), 10.0, 20.0, 0.0, 12.0, 0, 0, 0, 0.0, 0, "");
	app.serviceTurn();
	if (scrollRec.count != 1 || scrollRec.lastPrecise) { return 9; }
	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_WHEEL, panel.elementId(), 10.0, 20.0, 0.0, 12.0, 0, 0, 0, 0.0, 1, "");
	app.serviceTurn();
	if (scrollRec.count != 2 || !scrollRec.lastPrecise) { return 10; }

	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_MAGNIFY, panel.elementId(), 50.0, 60.0, 0.0, 0.0, 0, 0, 0, 0.25, 2, "");
	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_TOUCH, panel.elementId(), 200.0, 100.0, 0.0, 0.0, 0, 0, 0, 1.5, 0, "1,0,40,50;2,1,120,60");
	app.serviceTurn();
	if (magRec.count != 1 || magRec.lastMag < 0.2) { return 11; }
	if (touchRec.count != 1 || touchRec.lastTouches != 2) { return 12; }

	// 4. WebGrid sizing & hidden rows/cols
	var grid = WebGrid(3, 2, 8.0, 4.0);
	var cellBtn = WebButton("");
	grid.setChild(2, 0, cellBtn);
	grid.setColumnWidth(0, 120.0);
	grid.setColumnHidden(2, true);
	grid.setRowHeight(1, 44.0);
	grid.layout();
	string cols = Strings.copy((char*)btrcWebDomElementGridColumns(grid.elementId()));
	string rows = Strings.copy((char*)btrcWebDomElementGridRows(grid.elementId()));
	if (cols != "120px auto 0px" && !cols.startsWith("120")) { return 13; }
	if (!rows.contains("44")) { return 14; }
	if (!btrcWebDomElementGridHidden(cellBtn.elementId())) { return 15; }

	// 5. WebButton.setSystemSymbol renders real SVG instead of dumping raw symbol text
	cellBtn.setSystemSymbol("terminal");
	string sym = Strings.copy((char*)btrcWebDomElementButtonSymbol(cellBtn.elementId()));
	string svg = Strings.copy((char*)btrcWebDomElementButtonSvg(cellBtn.elementId()));
	string rawTxt = Strings.copy((char*)btrcWebDomElementText(cellBtn.elementId()));
	if (sym != "terminal" || !svg.startsWith("<svg ") || rawTxt == "terminal") { return 16; }

	// 6. WebSlider double-click default reset
	var slider = WebSlider(0.0, 100.0, 0);
	slider.setValue(75.0);
	slider.setDefaultValue(25.0);
	var sliderRec = SliderRec();
	slider.onCommit(sliderRec, win.scope());
	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_SLIDER_RESET, slider.elementId(), 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 25.0, 0, "");
	app.serviceTurn();
	if (sliderRec.commits != 1 || slider.value() != 25.0 || sliderRec.lastVal != 25.0) { return 17; }

	// 7. WebEmbeddedView.allowOrigin validation & enforcement
	var web = WebEmbeddedView();
	bool badOriginThrew = false;
	try { web.allowOrigin("outside.invalid"); } catch (string err) { badOriginThrew = true; }
	if (!badOriginThrew) { return 18; }
	web.allowOrigin("https://allowed.example");
	var navRec = NavRec();
	web.onNavigation(navRec, win.scope());
	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_WEB_NAVIGATION, web.elementId(), 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "https://blocked.example/secret");
	btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_WEB_NAVIGATION, web.elementId(), 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "https://allowed.example/ok");
	app.serviceTurn();
	if (navRec.refused != 1 || navRec.allowed != 1) { return 19; }

	// 8. WebGPUCanvas initializes cleanly and begins frames without null throw
	var gpu = WebGPUCanvas(true);
	gpu.arrange(0.0, 0.0, 64.0, 64.0);
	if (!gpu.poll()) { return 20; }
	var frameAvail = gpu.beginFrame(0.2, 0.4, 0.6, 1.0);
	if (frameAvail != GPU_SURFACE_FRAME_READY) { return 21; }
	gpu.frameRenderer().discardFrame();

	panel.attach(grid);
	panel.attach(slider);
	panel.attach(web);
	panel.attach(gpu);
	win.attachRoot(panel);
	var extra = CallbackScope();
	GUI.retireScope(extra);
	win.close();
	app.serviceTurn();
	GUIApplicationSlot.active = null;
	app.close();
	return 0;
}
"""
    exe, _ = _compile_and_link_host(program, tmp_path, "WebWaveF2EndToEnd")
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert run.returncode == 0, f"rc={run.returncode}\nstdout={run.stdout}\nstderr={run.stderr}"


def test_win32_wayland_and_linux_audio_source_contracts() -> None:
    """Verify Win32 CSP/PostWebMessageAsJson, Wayland fractional-scale/double-click/frame-callback, and Linux audio latency parsing."""
    win32_web = (REPO / "src/stdlib/UI/Native/Windows/Win32Web.c").read_text(encoding="utf-8")
    assert "'unsafe-eval'" not in win32_web
    assert "PostWebMessageAsJson" in win32_web
    assert "window.chrome.webview.addEventListener('message'" in win32_web

    wl_input = (REPO / "src/stdlib/UI/Native/Linux/Wayland/Input.c").read_text(encoding="utf-8")
    assert "BTRC_DOUBLE_CLICK_MS" in wl_input
    assert "400" in wl_input

    wl_win = (REPO / "src/stdlib/UI/Native/Linux/Wayland/Window.c").read_text(encoding="utf-8")
    assert "wp_fractional_scale_manager_v1" in wl_win
    assert "btrcWaylandWindowSetDisplayFrameActive" in wl_win

    linux_audio = (REPO / "src/stdlib/Media/Audio/Linux/LinuxAudioDevice.btrc").read_text(encoding="utf-8")
    pulse_wire = (REPO / "src/stdlib/Media/Audio/Linux/PulseWire.btrc").read_text(encoding="utf-8")
    assert "readProcHwParams" in linux_audio
    assert "probeNegotiated" in linux_audio
    assert "node.latency" in pulse_wire
    assert "clock.quantum" in pulse_wire
    assert "takeUsec" in pulse_wire

    shim_panel = (REPO / "src/stdlib/UI/Native/Shim/ShimPanel.btrc").read_text(encoding="utf-8")
    assert "public bool darkAppearance()" in shim_panel
    assert "public bool hasCustomAppearance()" in shim_panel
