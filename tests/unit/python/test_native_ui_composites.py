"""Portable UI composite widgets: SymbolRasterizer, TextCache, SearchField, SplitView and Popover."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment, apple_native_target
from tests.unit.python.native_import_fixtures import native_compile as native_compile

COMPOSITES_PROGRAM = r"""import Library.Core.Math;
import Library.Interop.Callback;
import Library.Media.Image;
import Library.UI.Fonts.TextRun;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.BackgroundDispatch;
import Library.UI.Native.Popover;
import Library.UI.Native.SearchField;
import Library.UI.Native.SplitView;
import Library.UI.Native.SymbolRasterizer;
import Library.UI.Native.TextCache;

class StubTextRasterizer {
	class int calls = 0;

	class void render(TextRasterization request) {
		StubTextRasterizer.calls++;
		var run = request.run();
		int width = run.text().length * 8;
		if (width < 8) { width = 8; }
		var img = Image(width, run.lineHeight());
		img.fill(RGBA(255, 255, 255, 255));
		img.setRGBA(0, 0, 255, 255, 255, 128);
		request.complete(img);
	}
}

class SearchRecorder implements ISearchFieldHandler {
	public int changedCount = 0;
	public int submittedCount = 0;
	public string lastChanged = "";
	public string lastSubmitted = "";

	public @ui void searchChanged(string query) {
		self.changedCount++;
		self.lastChanged = query;
	}

	public @ui void searchSubmitted(string query) {
		self.submittedCount++;
		self.lastSubmitted = query;
	}
}

class SplitRecorder implements ISplitViewHandler {
	public int count = 0;
	public double lastSize = -1.0;

	public @ui void splitPositionChanged(double primarySize) {
		self.count++;
		self.lastSize = primarySize;
	}
}

class PopoverRecorder implements IPopoverHandler {
	public int dismissedCount = 0;

	public @ui void popoverDismissed() { self.dismissedCount++; }
}

class LiveHarness {
	public SearchField search;
	public SearchRecorder searchRec;
	public ICallbackRegistration searchReg;
	public CallbackScope scope;
	public bool bgCompleted = false;
	public bool failed = false;
	public string error = "";

	public LiveHarness(SearchField search, SearchRecorder searchRec, ICallbackRegistration searchReg, CallbackScope scope) {
		self.search = search;
		self.searchRec = searchRec;
		self.searchReg = searchReg;
		self.scope = scope;
	}

	public void fail(string message) {
		if (!self.failed) {
			self.failed = true;
			self.error = message;
		}
		GUI.requestQuit();
	}
}

class UiBackgroundWork implements IBackgroundWork {
	public int value = 0;

	public void run() { self.value = 42; }
}

class UiBackgroundDone implements IBackgroundCompletion {
	private LiveHarness _h;
	private UiBackgroundWork _work;

	public UiBackgroundDone(LiveHarness h, UiBackgroundWork work) {
		self._h = h;
		self._work = work;
	}

	@ui
	public void onComplete() {
		if (self._work.value != 42) {
			self._h.fail("background work result mismatch");
			return;
		}
		self._h.bgCompleted = true;
		GUI.requestQuit();
	}

	@ui
	public void onError(string error) { self._h.fail("background work failed: " + error); }
}

class VerifyClearStep implements IApplicationWork {
	private LiveHarness _h;

	public VerifyClearStep(LiveHarness h) { self._h = h; }

	@ui
	public void run() {
		if (self._h.search.query() != "") { self._h.fail("clear button did not empty query"); return; }
		if (self._h.search.isClearVisible()) { self._h.fail("clear button remained visible after clear"); return; }
		if (self._h.searchRec.lastChanged != "" || self._h.searchRec.changedCount != 3) {
			self._h.fail(f"clear did not notify empty query: count={self._h.searchRec.changedCount} last={self._h.searchRec.lastChanged}");
			return;
		}
		// Cancelling the search registration stops any further callbacks.
		self._h.searchReg.cancel();
		self._h.search.setQuery("ignored", true);
		self._h.search.submit();
		if (self._h.searchRec.changedCount != 3 || self._h.searchRec.submittedCount != 1) {
			self._h.fail("cancelled search registration still received callbacks");
			return;
		}
		// Calling GUI.dispatchBackground from @ui requires zero @ui(allowBlocking) waiver.
		var bgWork = UiBackgroundWork();
		GUI.dispatchBackground(bgWork, UiBackgroundDone(self._h, bgWork), self._h.scope);
	}
}

class VerifyDebounceStep implements IApplicationWork {
	private LiveHarness _h;

	public VerifyDebounceStep(LiveHarness h) { self._h = h; }

	public @ui void run() {
		if (self._h.searchRec.changedCount != 1 || self._h.searchRec.lastChanged != "abc") {
			self._h.fail(f"debounce did not coalesce rapid edits: count={self._h.searchRec.changedCount} last={self._h.searchRec.lastChanged}");
			return;
		}
		if (!self._h.search.isClearVisible()) {
			self._h.fail("clear button not visible for non-empty query");
			return;
		}
		// Switch to immediate mode and verify immediate change + submit.
		self._h.search.setDebounceSeconds(0.0);
		self._h.search.setQuery("synth", true);
		if (self._h.searchRec.changedCount != 2 || self._h.searchRec.lastChanged != "synth") {
			self._h.fail("immediate mode searchChanged did not fire");
			return;
		}
		self._h.search.submit();
		if (self._h.searchRec.submittedCount != 1 || self._h.searchRec.lastSubmitted != "synth") {
			self._h.fail("submit callback did not fire");
			return;
		}
		// Activate the real native clear button on the visible window and check on a subsequent turn.
		if (!self._h.search.clearButton().activate()) {
			self._h.fail("native clear button activate() returned false");
			return;
		}
		GUI.postAfter(0.04, VerifyClearStep(self._h));
	}
}

class StartDebounceStep implements IApplicationWork {
	private LiveHarness _h;

	public StartDebounceStep(LiveHarness h) { self._h = h; }

	public @ui void run() {
		// Three rapid edits within the 50ms debounce window must coalesce into one "abc" delivery.
		self._h.search.setQuery("a", true);
		self._h.search.setQuery("ab", true);
		self._h.search.setQuery("abc", true);
		if (self._h.searchRec.changedCount != 0) {
			self._h.fail("debounced edits fired prematurely");
			return;
		}
		if (!self._h.search.isClearVisible()) {
			self._h.fail("clear button should become visible immediately on draft");
			return;
		}
		GUI.postAfter(0.14, VerifyDebounceStep(self._h));
	}
}

class CompositeSuite {
	class int runHeadless() {
		// 1. SymbolRasterizer: all 30 SymbolKind variants, AA pixels, stroke widths, circular & rounded-rect badges.
		Vector<SymbolKind> allKinds = [
			SYMBOL_SEARCH, SYMBOL_CLOSE, SYMBOL_PLUS, SYMBOL_MINUS, SYMBOL_CHECK,
			SYMBOL_PLAY, SYMBOL_PAUSE, SYMBOL_STOP, SYMBOL_RECORD,
			SYMBOL_CHEVRON_LEFT, SYMBOL_CHEVRON_RIGHT, SYMBOL_CHEVRON_UP, SYMBOL_CHEVRON_DOWN,
			SYMBOL_FOLDER, SYMBOL_FILE, SYMBOL_GEAR, SYMBOL_LOCK, SYMBOL_SHIELD, SYMBOL_GLOBE,
			SYMBOL_REFRESH, SYMBOL_VOLUME, SYMBOL_MUTE, SYMBOL_SLIDERS,
			SYMBOL_SUN, SYMBOL_MOON, SYMBOL_INFO, SYMBOL_WARNING,
			SYMBOL_TERMINAL, SYMBOL_DISPLAY, SYMBOL_ELLIPSIS
		];
		if (allKinds.length != 30) { return 10; }
		var fg = RGBA(230, 240, 250, 255);
		int prevSignature = -1;
		int distinctCount = 0;
		for kind in allKinds {
			var img = SymbolRasterizer.rasterize(kind, 32, fg);
			if (img.width != 32 || img.height != 32) { return 11; }
			int opaqueCount = 0;
			int aaCount = 0;
			int transparentCount = 0;
			int signature = 0;
			for (int y = 0; y < img.height; y++) {
				for (int x = 0; x < img.width; x++) {
					var px = img.pixel(x, y);
					if (px.alpha == 0) {
						transparentCount++;
					} else if (px.alpha == 255) {
						opaqueCount++;
						if (px.red != 230 || px.green != 240 || px.blue != 250) { return 12; }
					} else {
						aaCount++;
					}
					signature = (signature * 31 + px.alpha + x * 7 + y * 13) % 1000003;
				}
			}
			if (opaqueCount == 0 || aaCount == 0 || transparentCount == 0) { return 13; }
			if (signature != prevSignature) { distinctCount++; prevSignature = signature; }
		}
		if (distinctCount < 20) { return 14; }

		var thin = SymbolRasterizer.rasterize(SYMBOL_PLUS, 32, fg, 1.5);
		var thick = SymbolRasterizer.rasterize(SYMBOL_PLUS, 32, fg, 5.0);
		int thinOpaque = 0;
		int thickOpaque = 0;
		for (int y = 0; y < 32; y++) {
			for (int x = 0; x < 32; x++) {
				if (thin.pixel(x, y).alpha > 128) { thinOpaque++; }
				if (thick.pixel(x, y).alpha > 128) { thickOpaque++; }
			}
		}
		if (thickOpaque <= thinOpaque) { return 15; }

		var bg = RGBA(30, 90, 200, 255);
		var white = RGBA(255, 255, 255, 255);
		var circleBadge = SymbolRasterizer.badge(SYMBOL_MOON, 40, bg, white, -1.0);
		if (circleBadge.width != 40 || circleBadge.height != 40) { return 16; }
		if (circleBadge.pixel(0, 0).alpha != 0 || circleBadge.pixel(39, 39).alpha != 0) { return 17; }
		int sawBg = 0;
		int sawFg = 0;
		for (int y = 0; y < 40; y++) {
			for (int x = 0; x < 40; x++) {
				var px = circleBadge.pixel(x, y);
				if (px == bg) { sawBg++; }
				if (px == white) { sawFg++; }
			}
		}
		if (sawBg == 0 || sawFg == 0) { return 18; }

		var rectBadge = SymbolRasterizer.badge(SYMBOL_SHIELD, 40, RGBA(24, 150, 90, 255), white, 8.0);
		if (rectBadge.pixel(0, 0).alpha != 0 || rectBadge.pixel(20, 4).alpha != 255) { return 19; }

		bool threwBadSize = false;
		try { SymbolRasterizer.rasterize(SYMBOL_SEARCH, 0, fg); } catch (string err) { threwBadSize = true; }
		if (!threwBadSize) { return 20; }

		// 2. TextCache: hit/miss counters, tinting, LRU eviction at capacity, adversarial keys, clear.
		StubTextRasterizer.calls = 0;
		var cache = TextCache(3);
		cache.setRasterizer(StubTextRasterizer.render);
		if (cache.capacity() != 3 || cache.length() != 0 || cache.hits() != 0 || cache.misses() != 0) { return 30; }

		var tint = RGBA(80, 160, 240, 200);
		var a1 = cache.get("Alpha", 13.0, tint, false, 1.0);
		if (a1.width <= 0 || a1.height <= 0 || cache.misses() != 1 || cache.hits() != 0 || StubTextRasterizer.calls != 1) { return 31; }
		var centerPx = a1.image.pixel(2, 2);
		if (centerPx.red != 80 || centerPx.green != 160 || centerPx.blue != 240 || centerPx.alpha != 200) { return 32; }
		var edgePx = a1.image.pixel(0, 0);
		if (edgePx.alpha <= 0 || edgePx.alpha >= 200) { return 33; }

		var a2 = cache.get("Alpha", 13.0, tint, false, 1.0);
		if (a2 != a1 || cache.hits() != 1 || cache.misses() != 1 || StubTextRasterizer.calls != 1) { return 34; }

		cache.get("Beta", 13.0, tint, false, 1.0);
		cache.get("Gamma", 13.0, tint, true, 2.0);
		if (cache.length() != 3 || cache.misses() != 3) { return 35; }

		// Promote Alpha to MRU so Beta becomes the LRU victim.
		cache.get("Alpha", 13.0, tint, false, 1.0);
		if (cache.hits() != 2 || StubTextRasterizer.calls != 3) { return 36; }

		// Inserting Delta evicts Beta while keeping Alpha, Gamma, Delta resident.
		cache.get("Delta", 14.0, tint, false, 1.0);
		if (cache.length() != 3 || cache.misses() != 4 || StubTextRasterizer.calls != 4) { return 37; }
		cache.get("Alpha", 13.0, tint, false, 1.0);
		cache.get("Gamma", 13.0, tint, true, 2.0);
		cache.get("Delta", 14.0, tint, false, 1.0);
		if (cache.hits() != 5 || StubTextRasterizer.calls != 4) { return 38; }

		cache.get("Beta", 13.0, tint, false, 1.0);
		if (cache.misses() != 5 || StubTextRasterizer.calls != 5) { return 39; }

		cache.clear();
		if (cache.length() != 0 || cache.hits() != 5 || cache.misses() != 5) { return 40; }
		cache.get("1|2:3", 13.0, tint);
		cache.get("2:3", 13.0, tint);
		if (cache.length() != 2 || cache.misses() != 7) { return 41; }

		var emptyEntry = cache.get("", 13.0, tint);
		if (!emptyEntry.image.isEmpty() || emptyEntry.width != 0 || emptyEntry.height != 0) { return 42; }

		bool threwBadCap = false;
		try { TextCache(0); } catch (string err) { threwBadCap = true; }
		if (!threwBadCap) { return 43; }

		print("PASS: headless SymbolRasterizer (30 symbols + badges) and TextCache LRU");
		return 0;
	}

	class int runLive() {
		GUI.initialize();
		var window = GUI.createWindow("UI Composites Verification", 800.0, 600.0);
		var host = GUI.createContainer();
		window.attachRoot(host);
		var scope = CallbackScope();

		// 1. SymbolRasterizer native IImageHandle creation & presentation.
		var symView = GUI.createImageView();
		host.attach(symView);
		symView.arrange(20.0, 12.0, 24.0, 24.0);
		var gearHandle = SymbolRasterizer.rasterizeHandle(SYMBOL_GEAR, 32, RGBA(220, 226, 236, 255));
		if (!gearHandle.isOpen() || gearHandle.width() != 32 || gearHandle.height() != 32) { return 101; }
		symView.setImageHandle(gearHandle);
		gearHandle.close();

		// 2. TextCache live CoreText rasterization, tinting, handle reuse and LRU eviction.
		var textCache = TextCache(2);
		var textColor = RGBA(235, 240, 248, 255);
		var entry1 = textCache.get("Master Bus", 14.0, textColor, false, 2.0);
		if (entry1.width <= 0 || entry1.height <= 0 || textCache.misses() != 1 || textCache.hits() != 0) { return 102; }
		var h1 = textCache.getHandle("Master Bus", 14.0, textColor, false, 2.0);
		var h2 = textCache.getHandle("Master Bus", 14.0, textColor, false, 2.0);
		if (h1 != h2 || !h1.isOpen() || textCache.hits() != 2 || textCache.misses() != 1) { return 103; }
		var textView = GUI.createImageView();
		host.attach(textView);
		textView.arrange(56.0, 12.0, 120.0, 24.0);
		textView.setImageHandle(h1);
		textCache.get("Track 2", 14.0, textColor, true, 2.0);
		textCache.get("Track 3", 14.0, textColor, false, 2.0);
		if (textCache.length() != 2 || textCache.misses() != 3) { return 104; }

		// 3. SplitView horizontal + vertical layout, drag clamping, resize clamping, collapse/expand.
		var hSplit = SplitView(SPLIT_HORIZONTAL, scope, 240.0, 120.0, 160.0, 6.0);
		var hRec = SplitRecorder();
		var hReg = hSplit.onPositionChanged(hRec, scope);
		var leftPane = GUI.createPanel(RGBA(30, 32, 38, 255), 0.0);
		var rightPane = GUI.createPanel(RGBA(22, 24, 28, 255), 0.0);
		hSplit.setPrimary(leftPane);
		hSplit.setSecondary(rightPane);
		hSplit.setDividerColor(RGBA(70, 74, 84, 255), RGBA(100, 150, 240, 255));
		host.attach(hSplit.root());
		hSplit.setFrame(0.0, 60.0, 800.0, 540.0);
		if (Math.absDouble(hSplit.primarySize() - 240.0) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 554.0) > 1e-6) { return 105; }
		var noMods = AppKeyModifiers(false, false, false, false);
		if (hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_ENTERED, APP_POINTER_BUTTON_NONE, 3.0, 50.0, noMods))) { return 106; }
		if (!hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 3.0, 50.0, noMods))) { return 107; }
		if (!hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, 103.0, 50.0, noMods))) { return 108; }
		if (Math.absDouble(hSplit.primarySize() - 340.0) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 454.0) > 1e-6 || Math.absDouble(hRec.lastSize - 340.0) > 1e-6) { return 109; }
		hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, 900.0, 50.0, noMods));
		if (Math.absDouble(hSplit.primarySize() - 634.0) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 160.0) > 1e-6) { return 110; }
		hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, -900.0, 50.0, noMods));
		if (Math.absDouble(hSplit.primarySize() - 120.0) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 674.0) > 1e-6) { return 111; }
		hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_RELEASED, APP_POINTER_BUTTON_PRIMARY, 3.0, 50.0, noMods));
		hSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_EXITED, APP_POINTER_BUTTON_NONE, 3.0, 50.0, noMods));
		hSplit.setPrimarySize(300.0);
		hSplit.layout(360.0, 540.0);
		if (Math.absDouble(hSplit.primarySize() - 194.0) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 160.0) > 1e-6) { return 112; }
		hSplit.setPrimaryCollapsed(true);
		if (!hSplit.isPrimaryCollapsed() || Math.absDouble(hSplit.primarySize()) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 360.0) > 1e-6) { return 113; }
		hSplit.setPrimaryCollapsed(false);
		if (hSplit.isPrimaryCollapsed() || Math.absDouble(hSplit.primarySize() - 194.0) > 1e-6 || Math.absDouble(hSplit.secondarySize() - 160.0) > 1e-6) { return 114; }
		int splitCountBeforeCancel = hRec.count;
		hReg.cancel();
		hSplit.setPrimarySize(150.0);
		if (hRec.count != splitCountBeforeCancel) { return 115; }

		var vSplit = SplitView(SPLIT_VERTICAL, scope, 180.0, 100.0, 120.0, 8.0);
		vSplit.setPrimary(GUI.createPanel(RGBA(40, 42, 48, 255), 0.0));
		vSplit.setSecondary(GUI.createPanel(RGBA(28, 30, 34, 255), 0.0));
		host.attach(vSplit.root());
		vSplit.setFrame(400.0, 60.0, 380.0, 400.0);
		if (Math.absDouble(vSplit.primarySize() - 180.0) > 1e-6 || Math.absDouble(vSplit.secondarySize() - 212.0) > 1e-6) { return 116; }
		vSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 20.0, 4.0, noMods));
		vSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, 20.0, 504.0, noMods));
		if (Math.absDouble(vSplit.primarySize() - 272.0) > 1e-6 || Math.absDouble(vSplit.secondarySize() - 120.0) > 1e-6) { return 117; }
		vSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, 20.0, -504.0, noMods));
		if (Math.absDouble(vSplit.primarySize() - 100.0) > 1e-6 || Math.absDouble(vSplit.secondarySize() - 292.0) > 1e-6) { return 118; }
		vSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_RELEASED, APP_POINTER_BUTTON_PRIMARY, 20.0, 4.0, noMods));

		// Hairline 1 px visual divider with decoupled >= 8 px invisible hit strip + setMaxPrimarySize cap.
		var hairlineSplit = SplitView(SPLIT_HORIZONTAL, scope, 200.0, 100.0, 120.0, 1.0);
		hairlineSplit.setPrimary(GUI.createPanel(RGBA(30, 32, 38, 255), 0.0));
		hairlineSplit.setSecondary(GUI.createPanel(RGBA(22, 24, 28, 255), 0.0));
		host.attach(hairlineSplit.root());
		hairlineSplit.setFrame(0.0, 60.0, 800.0, 540.0);
		if (Math.absDouble(hairlineSplit.dividerThickness() - 1.0) > 1e-6 || Math.absDouble(hairlineSplit.dividerHitThickness() - 8.0) > 1e-6) { return 141; }
		if (Math.absDouble(hairlineSplit.primarySize() - 200.0) > 1e-6 || Math.absDouble(hairlineSplit.secondarySize() - 599.0) > 1e-6) { return 142; }
		hairlineSplit.setMaxPrimarySize(300.0);
		if (Math.absDouble(hairlineSplit.maxPrimarySize() - 300.0) > 1e-6) { return 143; }
		hairlineSplit.setPrimarySize(450.0);
		if (Math.absDouble(hairlineSplit.primarySize() - 300.0) > 1e-6 || Math.absDouble(hairlineSplit.secondarySize() - 499.0) > 1e-6) { return 144; }
		hairlineSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 4.0, 50.0, noMods));
		hairlineSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, 204.0, 50.0, noMods));
		if (Math.absDouble(hairlineSplit.primarySize() - 300.0) > 1e-6) { return 145; }
		hairlineSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, -46.0, 50.0, noMods));
		if (Math.absDouble(hairlineSplit.primarySize() - 250.0) > 1e-6) { return 146; }
		hairlineSplit.handleDividerPointer(AppPointerEvent(APP_POINTER_RELEASED, APP_POINTER_BUTTON_PRIMARY, 4.0, 50.0, noMods));
		hairlineSplit.setMaxPrimarySize(0.0);
		hairlineSplit.setPrimarySize(420.0);
		if (Math.absDouble(hairlineSplit.primarySize() - 420.0) > 1e-6) { return 147; }

		// 4. SearchField attached to host with borderless text field, appearance icon caching, and setVisible.
		var search = SearchField("Search tracks", scope, 0.05);
		var searchRec = SearchRecorder();
		var searchReg = search.onSearch(searchRec, scope);
		int revAfterInit = search.iconRevision();
		search.setAppearance(RGBA(36, 38, 46, 255), RGBA(76, 80, 92, 255), RGBA(242, 244, 248, 255), RGBA(156, 162, 176, 255), 8.0);
		int revAfterFirstColor = search.iconRevision();
		if (revAfterFirstColor != revAfterInit + 1) { return 148; }
		// Repeated call with identical iconColor skips icon re-rasterization even if background changes.
		search.setAppearance(RGBA(40, 42, 50, 255), RGBA(76, 80, 92, 255), RGBA(242, 244, 248, 255), RGBA(156, 162, 176, 255), 8.0);
		if (search.iconRevision() != revAfterFirstColor) { return 149; }
		// Changing iconColor triggers re-rasterization.
		search.setAppearance(RGBA(36, 38, 46, 255), RGBA(76, 80, 92, 255), RGBA(242, 244, 248, 255), RGBA(180, 186, 200, 255), 8.0);
		if (search.iconRevision() != revAfterFirstColor + 1) { return 150; }
		host.attach(search.root());
		search.setFrame(200.0, 10.0, 320.0, 32.0);
		search.setVisible(false);
		if (search.root().isVisible()) { return 151; }
		search.setVisible(true);
		if (!search.root().isVisible() || search.isClearVisible() || !search.textField().isOpen()) { return 119; }

		// 5. Popover placement, auto-flip & viewport clamping on all 4 edges, inside vs outside click, Escape, toggle.
		var popover = Popover(scope, 260.0, 180.0);
		var popRec = PopoverRecorder();
		var popReg = popover.onDismissed(popRec, scope);
		popover.setStyle(RGBA(40, 42, 50, 255), RGBA(92, 96, 110, 255), 10.0);
		popover.setContent(GUI.createLabel("Inspector Options"), 12.0);
		host.attach(popover.overlay());
		popover.bindEscapeKey(window);
		popover.setHostSize(800.0, 600.0);
		if (popover.isVisible() || popover.overlay().isVisible()) { return 120; }

		popover.showAt(360.0, 100.0, 80.0, 32.0, POPOVER_BOTTOM, 8.0);
		if (!popover.isVisible() || popover.resolvedEdge() != POPOVER_BOTTOM || Math.absDouble(popover.cardX() - 270.0) > 1e-6 || Math.absDouble(popover.cardY() - 140.0) > 1e-6) { return 121; }
		popover.showAt(360.0, 540.0, 80.0, 32.0, POPOVER_BOTTOM, 8.0);
		if (popover.resolvedEdge() != POPOVER_TOP || Math.absDouble(popover.cardY() - 352.0) > 1e-6) { return 122; }
		popover.showAt(360.0, 20.0, 80.0, 32.0, POPOVER_TOP, 8.0);
		if (popover.resolvedEdge() != POPOVER_BOTTOM || Math.absDouble(popover.cardY() - 60.0) > 1e-6) { return 123; }
		popover.showAt(720.0, 260.0, 60.0, 32.0, POPOVER_TRAILING, 8.0);
		if (popover.resolvedEdge() != POPOVER_LEADING || Math.absDouble(popover.cardX() - 452.0) > 1e-6) { return 124; }
		popover.showAt(16.0, 260.0, 60.0, 32.0, POPOVER_LEADING, 8.0);
		if (popover.resolvedEdge() != POPOVER_TRAILING || Math.absDouble(popover.cardX() - 84.0) > 1e-6) { return 125; }
		popover.showAt(750.0, 12.0, 40.0, 24.0, POPOVER_BOTTOM, 8.0);
		if (Math.absDouble(popover.cardX() - 532.0) > 1e-6 || Math.absDouble(popover.cardY() - 44.0) > 1e-6) { return 126; }
		// Popover.setSize while visible updates dimensions and re-clamps inside host bounds (800 x 600).
		popover.setSize(320.0, 220.0);
		if (Math.absDouble(popover.cardWidth() - 320.0) > 1e-6 || Math.absDouble(popover.cardHeight() - 220.0) > 1e-6 || Math.absDouble(popover.cardX() - 472.0) > 1e-6) { return 152; }
		popover.setSize(260.0, 180.0);
		if (Math.absDouble(popover.cardX() - 532.0) > 1e-6) { return 153; }

		if (popover.handleOverlayPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, popover.cardX() + 20.0, popover.cardY() + 20.0, noMods))) { return 127; }
		if (!popover.isVisible() || popRec.dismissedCount != 0) { return 128; }
		if (!popover.handleOverlayPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 10.0, 10.0, noMods))) { return 129; }
		if (popover.isVisible() || popover.overlay().isVisible() || popRec.dismissedCount != 1) { return 130; }
		popover.toggleAt(360.0, 100.0, 80.0, 32.0);
		if (!popover.isVisible()) { return 131; }
		if (!popover.handleKey(AppKeyboardEvent(APP_KEY_PRESSED, APP_KEY_ESCAPE, noMods))) { return 132; }
		if (popover.isVisible() || popRec.dismissedCount != 2) { return 133; }
		popover.dismiss();
		if (popRec.dismissedCount != 2) { return 134; }
		popover.toggleAt(360.0, 100.0, 80.0, 32.0);
		popover.toggleAt(360.0, 100.0, 80.0, 32.0);
		if (popover.isVisible() || popRec.dismissedCount != 3) { return 135; }
		popReg.cancel();
		popover.toggleAt(360.0, 100.0, 80.0, 32.0);
		popover.dismiss();
		if (popRec.dismissedCount != 3) { return 136; }

		// 6. Verify closed MacOSWindow / MacOSView close & finalize safely off the main thread (no main-thread abort)
		// and creating 300 views exercises amortized O(1) rememberView compaction.
		var transientWin = GUI.createWindow("Transient", 200.0, 120.0);
		var transientPanel = GUI.createPanel(RGBA(20, 20, 24, 255), 0.0);
		transientWin.attachRoot(transientPanel);
		transientWin.close();
		Thread<int> dropWorker = spawn(() => {
			if (transientWin.close() != CALLBACK_CANCELLATION_COMPLETE) { return 0; }
			if (transientPanel.close() != CALLBACK_CANCELLATION_COMPLETE) { return 0; }
			return 1;
		});
		if (dropWorker.join() != 1) { return 154; }
		for (int i = 0; i < 300; i++) {
			var lbl = GUI.createLabel("Item");
			lbl.close();
		}

		// Show window in background mode (BTRC_GUI_BACKGROUND=1) so native controls are eligible for activation.
		window.show();
		var harness = LiveHarness(search, searchRec, searchReg, scope);
		GUI.post(StartDebounceStep(harness));
		GUI.run();
		scope.cancel();
		if (harness.failed) {
			print(f"FAIL: {harness.error}");
			return 140;
		}
		if (!harness.bgCompleted) {
			print("FAIL: @ui GUI.dispatchBackground did not complete");
			return 155;
		}
		print("PASS: live AppKit SymbolRasterizer, TextCache, SearchField, SplitView, and Popover");
		return 0;
	}
}

int main(Vector<string> args) {
	if (args.length > 0 && args.get(0) == "live") {
		return CompositeSuite.runLive();
	}
	return CompositeSuite.runHeadless();
}
"""


@pytest.fixture(scope="module")
def built_composites_binaries(tmp_path_factory):
    """Cache built executables per (frontend, sanitized) so headless and live tests share one native build."""
    return {"base": tmp_path_factory.mktemp("ui-composites"), "binaries": {}}


def _get_executable(
    built_composites_binaries, monkeypatch, native_compile, gui_provider_root, frontend_label, sanitized
):
    apple_native_target(monkeypatch)
    key = (frontend_label, sanitized)
    binaries = built_composites_binaries["binaries"]
    if key in binaries:
        return binaries[key]
    package = built_composites_binaries["base"] / f"{frontend_label}-{'sanitized' if sanitized else 'plain'}"
    (package / "src").mkdir(parents=True)
    (package / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "compositesSuite"\n', encoding="utf-8")
    source = package / "src/Main.btrc"
    source.write_text(COMPOSITES_PROGRAM, encoding="utf-8")
    plan = package / "Composites.link.json"
    result = native_compile(source, data_root=gui_provider_root, plan_path=plan)
    assert result.successful, str(result.failure) + str(result.diagnostics)
    generated = package / "Composites.c"
    generated.write_text(result.c_source, encoding="utf-8")
    executable = package / "Composites"

    def runner(command, **kwargs):
        flags = ["-O1"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitized:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    binaries[key] = executable
    return executable


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
def test_ui_composites_headless_symbol_rasterizer_and_text_cache(
    built_composites_binaries, monkeypatch, native_compile, gui_provider_root, request, sanitized
):
    frontend = request.node.callspec.params["native_compile"]
    executable = _get_executable(
        built_composites_binaries, monkeypatch, native_compile, gui_provider_root, frontend, sanitized
    )
    ran = subprocess.run(
        [str(executable), "headless"], env=apple_environment(), capture_output=True, text=True, timeout=30
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS: headless SymbolRasterizer (30 symbols + badges) and TextCache LRU" in ran.stdout


@pytest.mark.macos_gui
@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
def test_ui_composites_live_appkit(
    built_composites_binaries, monkeypatch, native_compile, gui_provider_root, request, sanitized
):
    frontend = request.node.callspec.params["native_compile"]
    executable = _get_executable(
        built_composites_binaries, monkeypatch, native_compile, gui_provider_root, frontend, sanitized
    )
    ran = subprocess.run(
        [str(executable), "live"],
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "PASS: live AppKit SymbolRasterizer, TextCache, SearchField, SplitView, and Popover" in ran.stdout
