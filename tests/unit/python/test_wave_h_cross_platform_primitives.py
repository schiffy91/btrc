"""Wave H cross-platform 6-backend primitive verification tests.

Covers:
- Executor delayed-timer wakeup fix (zero spurious immediate wakeups) across macOS, Shim, and Web
- WindowState.liveResizing & nested beginBatchUpdates/endBatchUpdates/batchUpdates
- AppKeyModifiers.primary(), AppPointerEvent.isContextTrigger(), AppPointerEvent.timestampNs
- Expanded ViewCursorKind (COPY, MOVE, NOT_ALLOWED) across all 6 backends
- Platform metadata (primaryModifierIsCommand, primaryModifierLabel, altModifierLabel, osName, hostSummary, appConfigDirectory)
- Web 3-button <dialog> confirm() fix, portable IWindow.prompt(), expanded DAW/editor symbols & supportsSystemSymbol
- Portable Audio hardware latency getters & audioBackendName across all 6 backends
"""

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
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import RUN_TIMEOUT
from tests.unit.python.dom_host_fixtures import keep_host_services

REPO = Path(__file__).resolve().parents[3]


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


def test_web_dom_delayed_timer_batch_dialog_confirm_prompt_cursors_and_live_resize_c11(tmp_path: Path) -> None:
    """Verify WebDom.c delayed-timer scheduling, batching, 3-button confirm, prompt, cursors, and live resize."""
    cc = _host_cc()
    harness = tmp_path / "web_dom_wave_h.c"
    harness.write_text(
        r"""
#include "WebDom.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    assert(btrcWebDomInit());

    /* 1. Delayed timer scheduling must NOT emit spurious immediate wakeups. */
    btrcWebDomTestResetWakeMetrics();
    btrcWebDomScheduleWakeAt(250.0);
    assert(btrcWebDomTestWakeCount() == 0);
    assert(fabs(btrcWebDomTestScheduledWakeDelayMs() - 250.0) < 0.01);

    /* Earlier deadline replaces pending delay; later deadline keeps earlier one. */
    btrcWebDomScheduleWakeAt(45.0);
    assert(btrcWebDomTestWakeCount() == 0);
    assert(fabs(btrcWebDomTestScheduledWakeDelayMs() - 45.0) < 0.01);
    btrcWebDomScheduleWakeAt(500.0);
    assert(fabs(btrcWebDomTestScheduledWakeDelayMs() - 45.0) < 0.01);

    /* Negative delay clears scheduled timer without waking. */
    btrcWebDomScheduleWakeAt(-1.0);
    assert(btrcWebDomTestWakeCount() == 0);
    assert(btrcWebDomTestScheduledWakeDelayMs() < 0.0);

    /* Immediate wake increments wake counter and queues a WAKE event. */
    btrcWebDomRequestWake();
    assert(btrcWebDomTestWakeCount() == 1);
    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_WAKE);

    /* 2. Nested window batch updates track depth safely. */
    int win = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_WINDOW, "WaveH");
    assert(win > 0);
    assert(btrcWebDomWindowBatchDepth(win) == 0);
    btrcWebDomWindowBeginBatchUpdates(win);
    assert(btrcWebDomWindowBatchDepth(win) == 1);
    btrcWebDomWindowBeginBatchUpdates(win);
    assert(btrcWebDomWindowBatchDepth(win) == 2);
    btrcWebDomWindowEndBatchUpdates(win);
    assert(btrcWebDomWindowBatchDepth(win) == 1);
    btrcWebDomWindowEndBatchUpdates(win);
    assert(btrcWebDomWindowBatchDepth(win) == 0);
    btrcWebDomWindowEndBatchUpdates(win);
    assert(btrcWebDomWindowBatchDepth(win) == 0);

    /* 3. Multi-button confirm() returns exact index 0..N-1 or -1 on Cancel/Escape (zero data-loss). */
    const char* packed = "Save\x1f" "Don't Save\x1f" "Cancel";
    int expectedIndices[4] = {0, 1, 2, -1};
    for (int i = 0; i < 4; i++) {
        btrcWebDomTestSetDialogMock(expectedIndices[i], false, NULL);
        int chosen = btrcWebDomConfirmButtons("Unsaved Changes", "Save edits?", packed, 3);
        assert(chosen == expectedIndices[i]);
        assert(btrcWebDomTestLastConfirmButtonCount() == 3);
        assert(strcmp(btrcWebDomTestLastConfirmButtons(), packed) == 0);
    }

    /* 4. Portable prompt() returns entered text on confirm and NULL on cancel. */
    btrcWebDomTestSetDialogMock(0, true, "Synth Lead");
    char* entered = btrcWebDomPrompt("Rename Track", "Enter track name:", "Track 1", "Name", "Rename", "Cancel");
    assert(entered != NULL);
    assert(strcmp(entered, "Synth Lead") == 0);
    assert(strcmp(btrcWebDomTestLastPromptDefault(), "Track 1") == 0);
    btrcWebDomFreeString(entered);

    btrcWebDomTestSetDialogMock(-1, false, NULL);
    char* cancelled = btrcWebDomPrompt("Rename Track", "Enter track name:", "Track 1", "Name", "Rename", "Cancel");
    assert(cancelled == NULL);
    btrcWebDomTestResetDialogMock();

    /* 5. Expanded cursor kinds apply cleanly. */
    btrcWebDomElementSetCursor(win, BTRC_WEB_DOM_CURSOR_COPY);
    btrcWebDomElementSetCursor(win, BTRC_WEB_DOM_CURSOR_MOVE);
    btrcWebDomElementSetCursor(win, BTRC_WEB_DOM_CURSOR_NOT_ALLOWED);

    /* 6. Event timestamps & live-resize events. */
    assert(btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_LIVE_RESIZE_START, win, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, NULL));
    assert(btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_LIVE_RESIZE_END, win, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, NULL));

    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_LIVE_RESIZE_START);
    assert(btrcWebDomEventTarget() == win);
    assert(btrcWebDomEventTimestampNs() > 0ULL);
    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_LIVE_RESIZE_END);
    assert(btrcWebDomEventTarget() == win);
    assert(btrcWebDomEventTimestampNs() > 0ULL);

    btrcWebDomElementDestroy(win);
    btrcWebDomShutdown();
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "web_dom_wave_h"
    cmd = [
        cc,
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(REPO / "src/stdlib/UI/Native/Web"),
        str(harness),
        str(REPO / "src/stdlib/UI/Native/Web/WebDom.c"),
        "-lm",
        "-o",
        str(exe),
    ]
    built = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr


def test_web_platform_and_web_audio_c11_host_contract(tmp_path: Path) -> None:
    """Verify WebPlatform.c and WebAudio.c compile strict C11 and expose UA & latency getters."""
    cc = _host_cc()
    harness = tmp_path / "web_platform_audio.c"
    harness.write_text(
        r"""
#include "WebPlatform.h"
#include "WebAudio.h"
#include <assert.h>
#include <math.h>
#include <stdlib.h>

int main(void) {
    assert(btrcWebAudioSampleRate() == 48000);
    assert(btrcWebAudioBaseLatencySeconds() > 0.0);
    assert(btrcWebAudioOutputLatencySeconds() >= 0.0);

    btrcWebAudioTestSetLatency(0.005, 0.012);
    assert(fabs(btrcWebAudioBaseLatencySeconds() - 0.005) < 1e-9);
    assert(fabs(btrcWebAudioOutputLatencySeconds() - 0.012) < 1e-9);
    btrcWebAudioTestResetLatency();
    assert(fabs(btrcWebAudioOutputLatencySeconds()) < 1e-9);

    int apple = btrcWebPlatformIsAppleUserAgent();
    const char* envVal = getenv("BTRC_WEB_APPLE_UA");
    if (envVal != NULL && envVal[0] == '1') {
        assert(apple == 1);
    } else {
        assert(apple == 0);
    }
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "web_platform_audio"
    cmd = [
        cc,
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(REPO / "src/stdlib/System/Platform/Web"),
        "-I",
        str(REPO / "src/stdlib/Media/Audio/Web"),
        str(harness),
        str(REPO / "src/stdlib/System/Platform/Web/WebPlatform.c"),
        str(REPO / "src/stdlib/Media/Audio/Web/WebAudio.c"),
        "-o",
        str(exe),
    ]
    built = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr

    for env_val in ("0", "1"):
        env = {**os.environ, "BTRC_WEB_APPLE_UA": env_val}
        ran = subprocess.run([str(exe)], env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT)
        assert ran.returncode == 0, f"BTRC_WEB_APPLE_UA={env_val}: {ran.stderr}"


def test_platform_input_audio_latency_and_symbols_host_runtime(tmp_path: Path) -> None:
    """Verify Platform.*, AppKeyModifiers.primary, isContextTrigger, timestampNs, Audio latency, and symbols on host."""
    program = """
import Library.Media.Audio;
import Library.Media.Audio.AudioDevice;
import Library.Media.Audio.RealtimeAudio;
import Library.System.Platform;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;

int main() {
	// 1. Platform metadata
	string os = Platform.osName();
	string summary = Platform.hostSummary();
	if (os.isEmpty() || summary.isEmpty()) { return 1; }
	if (!summary.contains(os)) { return 2; }
	bool isApple = Platform.isMacOS() || Platform.isIOS();
	if (Platform.primaryModifierIsCommand() != isApple) { return 3; }
	if (Platform.primaryModifierLabel() != (isApple ? "Cmd" : "Ctrl")) { return 4; }
	if (Platform.altModifierLabel() != (isApple ? "Option" : "Alt")) { return 5; }
	string cfg = Platform.appConfigDirectory("btrdaw");
	if (cfg.isEmpty() || !cfg.endsWith("btrdaw")) { return 6; }

	// 2. AppKeyModifiers.primary()
	var cmdOnly = AppKeyModifiers(false, false, false, true);
	var ctrlOnly = AppKeyModifiers(false, true, false, false);
	if (cmdOnly.primary() != Platform.primaryModifierIsCommand()) { return 10; }
	if (ctrlOnly.primary() == Platform.primaryModifierIsCommand()) { return 11; }

	// 3. AppPointerEvent.isContextTrigger() & timestampNs
	var secClick = AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_SECONDARY, 10.0, 20.0, AppKeyModifiers(false, false, false, false), 1, 123456789ULL);
	if (!secClick.isContextTrigger()) { return 12; }
	if (secClick.timestampNs != 123456789ULL) { return 13; }

	var ctrlLeftClick = AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 10.0, 20.0, ctrlOnly, 1);
	if (ctrlLeftClick.timestampNs != 0ULL) { return 14; }
	if (ctrlLeftClick.isContextTrigger() != Platform.isMacOS()) { return 15; }

	var plainLeft = AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 10.0, 20.0, AppKeyModifiers(false, false, false, false));
	if (plainLeft.isContextTrigger()) { return 16; }

	// 4. WindowState.liveResizing default and explicit field
	var stateDefault = WindowState();
	if (stateDefault.liveResizing) { return 20; }
	stateDefault.liveResizing = true;
	if (!stateDefault.liveResizing) { return 21; }

	// 5. Audio latency & backend name
	string backend = Audio.audioBackendName();
	if (backend.isEmpty()) { return 30; }
	if (Platform.isMacOS() && backend != "CoreAudio") { return 31; }
	if (Platform.isLinux() && backend != "ALSA" && backend != "PipeWire / PulseAudio") { return 32; }

	var outOnlyFmt = DuplexAudioNegotiatedFormat(1ULL, "", null, "out", RealtimeAudioFormat(48000, 2), 128, 0, 256, 32, backend);
	if (outOnlyFmt.inputLatencyFrames() != 0 || outOnlyFmt.outputLatencyFrames() != 256 || outOnlyFmt.safetyOffsetFrames() != 32) { return 33; }
	if (outOnlyFmt.audioBackendName() != backend) { return 34; }
	// Output-only total = 256 + 32 + 128 = 416 frames @ 48000 Hz = 8.6666... ms
	double outMs = outOnlyFmt.roundTripLatencyMs();
	if (outMs < 8.6 || outMs > 8.75) { return 35; }

	var duplexFmt = DuplexAudioNegotiatedFormat(1ULL, "in", RealtimeAudioFormat(48000, 2), "out", RealtimeAudioFormat(48000, 2), 128, 64, 192, 32, backend);
	if (duplexFmt.inputLatencyFrames() != 64) { return 36; }
	// Duplex total = 64 + 192 + 32 + 256 = 544 frames @ 48000 Hz = 11.3333... ms
	double rtMs = duplexFmt.roundTripLatencyMs();
	if (rtMs < 11.3 || rtMs > 11.4) { return 37; }

	// 6. Expanded DAW/editor portable symbols
	Vector<string> requiredSymbols = [
		"pianokeys", "scissors", "slider.horizontal.3", "music.note", "plus",
		"trash", "arrow.uturn.backward", "arrow.uturn.forward",
		"square.and.arrow.up", "waveform.path.ecg"
	];
	for name in requiredSymbols {
		if (!GUI.supportsSystemSymbol(name)) { return 40; }
	}
	if (GUI.supportsSystemSymbol("nonexistent.symbol.wave.h.xyz")) { return 41; }

	// 7. New ViewCursorKind enum values exist and are distinct
	if (VIEW_CURSOR_COPY == VIEW_CURSOR_MOVE || VIEW_CURSOR_MOVE == VIEW_CURSOR_NOT_ALLOWED) { return 50; }

	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "WaveHHostContract")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


def test_web_provider_btrc_delayed_timer_batch_confirm_prompt_cursors_symbols(tmp_path: Path) -> None:
    """Compile and execute the real Web UI provider on host verifying delayed timer, batch updates, prompt, confirm, cursors, and symbols."""
    web_home = tmp_path / "web_home"
    web_stdlib = web_home / "stdlib"
    shutil.copytree(REPO / "src/stdlib", web_stdlib)
    os.symlink(REPO / "src/runtime", web_home / "runtime")
    ui_native = web_stdlib / "UI/Native"
    shutil.move(ui_native / "Web", ui_native / "DomHost")
    for btrc_path in (ui_native / "DomHost").glob("*.btrc"):
        btrc_path.write_text(
            btrc_path.read_text(encoding="utf-8").replace("Library.UI.Native.Web.", "Library.UI.Native.DomHost."),
            encoding="utf-8",
        )
    manifest_path = ui_native / "btrc.toml"
    text = manifest_path.read_text(encoding="utf-8")
    text = text.replace('implementation = "MacOS.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "Shim.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "MacOS.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace('implementation = "Shim.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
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

    program_btrc = tmp_path / "WebProviderWaveH.btrc"
    program_btrc.write_text(
        """
import Library.Interop.Callback;
import Library.UI.Native;
import Library.UI.Native.IApplication;
import Library.UI.Native.IButton;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;

class CountingHost implements IApplicationHost {
	public int requestTurnCount = 0;
	public int scheduleTurnCount = 0;
	public unsigned long long lastDeadlineNs = 0ULL;

	public bool requestTurn() {
		self.requestTurnCount++;
		return true;
	}

	public void scheduleTurn(unsigned long long monotonicDeadlineNs) {
		self.scheduleTurnCount++;
		self.lastDeadlineNs = monotonicDeadlineNs;
	}
}

class NoopWork implements IApplicationWork {
	public int ran = 0;
	public void run() { self.ran++; }
}

class BatchWork implements IWindowBatchWork {
	public IButton button;
	public bool shouldThrow;
	public BatchWork(IButton button, bool shouldThrow) { self.button = button; self.shouldThrow = shouldThrow; }
	public void run() {
		self.button.setTitle("Batched");
		if (self.shouldThrow) { throw "simulated batch failure"; }
	}
}

int main() {
	GUI.initialize(64);
	var scope = CallbackScope();
	var host = CountingHost();
	var attach = GUI.attachHost(host, scope);

	// 1. Delayed timer MUST NOT trigger immediate requestTurn(), only scheduleTurn().
	var delayed = NoopWork();
	var reg = GUI.postAfter(0.25, delayed);
	if (host.requestTurnCount != 0) { return 10; }
	if (host.scheduleTurnCount < 1 || host.lastDeadlineNs == 0ULL) { return 11; }
	reg.cancel();

	// 2. Immediate post() MUST trigger requestTurn().
	var immediate = NoopWork();
	GUI.post(immediate);
	if (host.requestTurnCount != 1) { return 12; }

	// 3. Window liveResizing & nested batchUpdates + exception safety + unbalanced check
	var win = GUI.createWindow("Web Wave H", 640.0, 480.0);
	var btn = GUI.createButton("Play");
	win.attachRoot(btn);
	if (win.state().liveResizing) { return 20; }

	win.beginBatchUpdates();
	win.beginBatchUpdates();
	btn.setTitle("Nested");
	win.endBatchUpdates();
	win.endBatchUpdates();

	win.batchUpdates(BatchWork(btn, false));
	bool caughtBatch = false;
	try { win.batchUpdates(BatchWork(btn, true)); } catch (string err) { caughtBatch = true; }
	if (!caughtBatch) { return 21; }

	bool caughtUnbalanced = false;
	try { win.endBatchUpdates(); } catch (string err) { caughtUnbalanced = true; }
	if (!caughtUnbalanced) { return 22; }

	// 4. Expanded cursors & DAW/editor symbols on WebButton + GUI.supportsSystemSymbol
	btn.setCursor(VIEW_CURSOR_COPY);
	btn.setCursor(VIEW_CURSOR_MOVE);
	btn.setCursor(VIEW_CURSOR_NOT_ALLOWED);

	Vector<string> syms = [
		"pianokeys", "scissors", "slider.horizontal.3", "music.note", "plus",
		"trash", "arrow.uturn.backward", "arrow.uturn.forward",
		"square.and.arrow.up", "waveform.path.ecg"
	];
	for name in syms {
		if (!btn.supportsSystemSymbol(name)) { return 30; }
		if (!GUI.supportsSystemSymbol(name)) { return 31; }
		btn.setSystemSymbol(name);
	}
	if (btn.supportsSystemSymbol("nonexistent.web.symbol")) { return 32; }

	// 5. Default host WebDom confirm/prompt paths execute cleanly without crashing
	int choice = win.confirm("Title", "Message", ["Save", "Don't Save", "Cancel"]);
	if (choice != 0) { return 40; }
	string? prompted = win.prompt("Rename", "Name:", "DefaultName", "Enter", "OK", "Cancel");
	if (prompted == null || (string)prompted != "DefaultName") { return 41; }

	win.close();
	attach.cancel();
	scope.cancel();
	GUI.close();
	return 0;
}
""",
        encoding="utf-8",
    )

    c_path = tmp_path / "WebProviderWaveH.c"
    plan_path = tmp_path / "WebProviderWaveH.plan.json"
    old_stdlib = frontend_sources._DEFAULT_STDLIB_DIRECTORY
    old_home = os.environ.get("BTRC_HOME")
    try:
        frontend_sources._DEFAULT_STDLIB_DIRECTORY = str(web_stdlib)
        os.environ["BTRC_HOME"] = str(web_home)
        result = Compiler().compile(
            program_btrc.read_text(encoding="utf-8"),
            str(program_btrc),
            CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False),
        )
    finally:
        frontend_sources._DEFAULT_STDLIB_DIRECTORY = old_stdlib
        if old_home is None:
            os.environ.pop("BTRC_HOME", None)
        else:
            os.environ["BTRC_HOME"] = old_home

    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None and result.native_plan is not None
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
    exe = tmp_path / "WebProviderWaveH"
    NativePlanBuilder().build(
        plan_path=plan_path,
        generated_c=c_path,
        output=exe,
        cc=_host_cc(),
        cxx=_host_cxx(),
    )
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS AppKit and CoreAudio Wave H runtime check")
def test_macos_delayed_timer_batch_updates_cursors_symbols_and_coreaudio_latency(tmp_path: Path) -> None:
    """Verify live macOS AppKit executor timer wakeups, CATransaction batching, cursors, SF Symbols, and CoreAudio latency."""
    program = """
import Library.Interop.Callback;
import Library.Media.Audio;
import Library.Media.Audio.AudioDevice;
import Library.Media.Audio.RealtimeAudio;
import Library.UI.Native;
import Library.UI.Native.IApplication;
import Library.UI.Native.IButton;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;

class MacCountingHost implements IApplicationHost {
	public int requestTurnCount = 0;
	public int scheduleTurnCount = 0;
	public unsigned long long lastDeadlineNs = 0ULL;

	public bool requestTurn() {
		self.requestTurnCount++;
		return true;
	}

	public void scheduleTurn(unsigned long long monotonicDeadlineNs) {
		self.scheduleTurnCount++;
		self.lastDeadlineNs = monotonicDeadlineNs;
	}
}

class MacNoopWork implements IApplicationWork {
	public void run() {}
}

class MacBatchWork implements IWindowBatchWork {
	public IButton button;
	public bool fail;
	public MacBatchWork(IButton button, bool fail) { self.button = button; self.fail = fail; }
	public void run() {
		self.button.setTitle("Updated");
		if (self.fail) { throw "batch error"; }
	}
}

@realtime void silentAudio(void* ctx, struct AudioBlockView block, Span<const float> inputs, Span<float> outputs) {
	RealtimeAudioSamples.silence(outputs);
}

int main() {
	// 1. Live macOS AppKit delayed-timer wakeup count via IApplicationHost
	GUI.initialize(64);
	int status = 0;
	var scope = CallbackScope();
	try {
		var host = MacCountingHost();
		var attach = GUI.attachHost(host, scope);
		int turnsBefore = host.requestTurnCount;
		int schedBefore = host.scheduleTurnCount;

		var reg = GUI.postAfter(0.25, MacNoopWork());
		if (host.requestTurnCount != turnsBefore) { status = 10; }
		else if (host.scheduleTurnCount <= schedBefore || host.lastDeadlineNs == 0ULL) { status = 11; }
		reg.cancel();

		if (status == 0) {
			GUI.post(MacNoopWork());
			if (host.requestTurnCount != turnsBefore + 1) { status = 12; }
		}

		// 2. Window liveResizing, nested CATransaction batch updates, cursors & symbols
		if (status == 0) {
			var win = GUI.createWindow("Mac Wave H", 420.0, 280.0);
			var btn = GUI.createButton("Play");
			win.attachRoot(btn);
			if (win.state().liveResizing) { status = 20; }
			else {
				win.beginBatchUpdates();
				win.beginBatchUpdates();
				btn.setTitle("Nested");
				win.endBatchUpdates();
				win.endBatchUpdates();

				win.batchUpdates(MacBatchWork(btn, false));
				bool caught = false;
				try { win.batchUpdates(MacBatchWork(btn, true)); } catch (string err) { caught = true; }
				if (!caught) { status = 21; }

				bool caughtUnbalanced = false;
				try { win.endBatchUpdates(); } catch (string err) { caughtUnbalanced = true; }
				if (status == 0 && !caughtUnbalanced) { status = 22; }

				btn.setCursor(VIEW_CURSOR_COPY);
				btn.setCursor(VIEW_CURSOR_MOVE);
				btn.setCursor(VIEW_CURSOR_NOT_ALLOWED);

				Vector<string> syms = [
					"pianokeys", "scissors", "slider.horizontal.3", "music.note", "plus",
					"trash", "arrow.uturn.backward", "arrow.uturn.forward",
					"square.and.arrow.up", "waveform.path.ecg"
				];
				for name in syms {
					if (!btn.supportsSystemSymbol(name)) { status = 30; break; }
					btn.setSystemSymbol(name);
				}
				if (status == 0 && btn.supportsSystemSymbol("nonexistent.sf.symbol.wave.h")) { status = 31; }
			}
			win.close();
		}
		attach.cancel();
	} finally {
		scope.cancel();
		GUI.close();
	}
	if (status != 0) { return status; }

	// 3. CoreAudio backend name & real hardware latency query (if output device exists)
	if (Audio.audioBackendName() != "CoreAudio") { return 40; }
	var opened = Audio.createDevice();
	if (opened.succeeded()) {
		var provider = opened.provider();
		var listed = provider.inventory();
		if (listed.succeeded()) {
			var inv = listed.inventory();
			var outDev = inv.defaultOutput();
			if (outDev != null && outDev.outputChannels() >= 1) {
				var cap = outDev.streamCapability();
				int rate = cap.isKnown() ? cap.currentSampleRate() : 48000;
				int frames = cap.isKnown() ? cap.currentBufferFrames() : 256;
				if (frames < 16) { frames = 256; }
				if (frames > 4096) { frames = 512; }
				int ch = outDev.outputChannels() >= 2 ? 2 : 1;
				var req = DuplexAudioOpenRequest.outputOnly(inv.generation(), outDev.id(), AudioChannelSelection.leading(ch), AudioStreamRequest(rate, frames));
				var sessRes = provider.openDuplex(req, RealtimeAudioProgram(silentAudio, null));
				if (sessRes.succeeded()) {
					var sess = sessRes.session();
					if (sess.audioBackendName() != "CoreAudio") { sess.close(); provider.close(); return 42; }
					if (sess.outputLatencyFrames() < 0 || sess.safetyOffsetFrames() < 0) { sess.close(); provider.close(); return 43; }
					if (!(sess.roundTripLatencyMs() > 0.0)) { sess.close(); provider.close(); return 44; }
					sess.close();
				}
			}
		}
		provider.close();
	}
	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "WaveHMacOSLive")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
