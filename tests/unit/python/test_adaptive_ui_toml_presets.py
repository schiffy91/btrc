"""Comprehensive verification for Library.UI.Declarative adaptive layouts, .ui.toml templates, 6 presets, and btrc-ui-preview.

Covers:
1. Pure-BTRC hygiene & btrc-format check compliance across `src/stdlib/UI/Declarative` and `src/devex/ui_preview`.
2. Zero-warning (`-Wall -Wextra`) native build of `btrc-ui-preview` CLI.
3. Backward compatibility of JSON `UITemplate.parse`, `UITemplate.loadFile`, and `UITemplateCache` alongside `.ui.toml`.
4. `.ui.toml` parser validation, precise diagnostics on malformed TOML / schema / presets / breakpoints, and mtime hot-reload.
5. All 6 adaptive presets (`workspace_shell`, `grid` uniform + 12-col spans, `flow_bar` priority overflow & non-truncation,
   `gallery` + `ContinuousTransformSolver` pinch density hook, `stage_hud` safe-area floating HUD, `inspector_form`
   2-col desktop vs 1-col >=44 pt touch) swept across all 7 canonical `ResponsiveLayoutMatrix` screen geometries and
   touch/hybrid/pointer modalities.
6. Real prototype `.ui.toml` layouts for ALL FIVE fleet apps (`btrdaw`, `btrsmith`, `photo-editor`, `semu`, `svm`)
   audited through `btrc-ui-preview --audit --json` across all 7 screen sizes with ZERO overlaps, ZERO clipping,
   valid hit-target sizes, preserved canvas shares, and passing `[modals.*]` audits.
7. `btrc-ui-preview --watch` live mtime hot-reload and `--sizes` filtering.
8. 6-platform BTRC compile proof (`macos-arm64`, `linux-x86_64`, `windows-x86_64`, `ios-arm64`, `android-arm64`,
   `web-wasm32`) proving zero platform-specific leaks in `Library.UI.Declarative`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.compiler.python.frontend import sources as frontend_sources
from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import stub_sysroot

REPO = Path(__file__).resolve().parents[3]
DECL_DIR = REPO / "src" / "stdlib" / "UI" / "Declarative"
PREVIEW_DIR = REPO / "src" / "devex" / "ui_preview"
PREVIEW_MAIN = PREVIEW_DIR / "Main.btrc"


def _repo_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    env["BTRC_HOME"] = str(REPO / "src")
    env["NO_COLOR"] = "1"
    if extra:
        env.update(extra)
    return env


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


@pytest.fixture(scope="module")
def preview_build(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, subprocess.CompletedProcess[str]]:
    """Build `btrc-ui-preview` once with `-Wall -Wextra` and verify zero compiler warnings."""
    out_dir = tmp_path_factory.mktemp("btrc-ui-preview-bin")
    generated_c = out_dir / "ui_preview.c"
    link_plan = out_dir / "ui_preview.plan.json"
    binary = out_dir / ("btrc-ui-preview.exe" if os.name == "nt" else "btrc-ui-preview")
    env = _repo_env()

    transpile = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--strict-imports",
            "--no-cache",
            "--emit-link-plan",
            str(link_plan),
            str(PREVIEW_MAIN),
            "-o",
            str(generated_c),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert transpile.returncode == 0, f"btrcpy failed:\n{transpile.stdout}\n{transpile.stderr}"

    link = subprocess.run(
        [
            sys.executable,
            "-P",
            "-m",
            "src.runtime.link_plan.native_plan",
            "--plan",
            str(link_plan),
            "--generated-c",
            str(generated_c),
            "--output",
            str(binary),
            "--compile-flag",
            "-Wall",
            "--compile-flag",
            "-Wextra",
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert link.returncode == 0, f"btrc-native-plan failed:\n{link.stdout}\n{link.stderr}"
    assert binary.is_file()
    return binary, link


@pytest.fixture(scope="module")
def preview_bin(preview_build: tuple[Path, subprocess.CompletedProcess[str]]) -> Path:
    return preview_build[0]


# ---------------------------------------------------------------------------
# Fleet App Prototype `.ui.toml` Layouts (Pillar 3 — All 5 Apps)
# ---------------------------------------------------------------------------

BTRDAW_UI_TOML = """
schema = 1

[window]
title = "{app.title}"
theme = "studio-dark"
gestures = "continuous_n_finger"

[layout]
preset = "workspace_shell"
canvas_min_share = { regular = 0.65, wide = 0.70, compact = 1.0 }

[slots.top_bar]
preset = "flow_bar"
height = { pointer = 44, touch = 52 }
items = [
  { preset = "button", icon = "play.fill", action = "transport.toggle", priority = 1 },
  { preset = "label", text = "00:01:12.400", mono_digits = true, priority = 1 },
  { preset = "label", text = "Grid: 1/16", priority = 2 },
  { preset = "segmented", items = ["Auto", "Off", "On"], bind = "daw.low_latency", priority = 2 },
  { preset = "slider", label = "Zoom", bind = "timeline.zoom", min = 0.25, max = 4.0, priority = 3 },
  { preset = "button", icon = "slider.horizontal.3", action = "settings.open", priority = 3 },
]

[slots.leading_drawer]
title = "Library"
width = { regular = 240, wide = 280 }
mode = { compact = "sheet", medium = "overlay", regular = "docked" }
child = { preset = "scrollable", item_preset = "list_row", bind = "library.items", search = true }

[slots.primary_canvas]
preset = "gpu_canvas"
bind = "timeline.surface"
gestures = ["pan_2d", "pinch_zoom", "context_action"]

[slots.bottom_dock]
preset = "tabbed_dock"
title = "Mixer"
tabs = ["Mixer", "Plugin FX", "Piano Roll", "BetterTune"]
height = { compact = "sheet_60pct", regular = 280, tall = "45pct" }

[modals.settings]
preset = "inspector_form"
title = "Audio & Workspace Settings"
sections = [
  { title = "Audio Engine", fields = [
    { kind = "select", label = "Output", bind = "audio.output", items = ["Quad Cortex", "Built-in"] },
    { kind = "select", label = "Buffer", bind = "audio.buffer_size", items = ["64", "128", "256"] },
    { kind = "toggle", label = "Low-Latency Mode", bind = "audio.low_latency" },
  ]},
]

[modals.bounce]
preset = "inspector_form"
title = "Offline Bounce"
sections = [
  { title = "Export Format", fields = [
    { kind = "select", label = "Format", bind = "bounce.format", items = ["WAV 24-bit", "FLAC", "MP3"] },
    { kind = "toggle", label = "Normalize -14 LUFS", bind = "bounce.normalize" },
  ]},
]
"""

BTRSMITH_PLAYER_UI_TOML = """
schema = 1

[window]
title = "BTRSmith — {song.title}"
theme = "studio-dark"
gestures = "continuous_n_finger"

[layout]
preset = "stage_hud"
stage_min_share = 0.92
hud_inset = 12

[slots.primary_canvas]
preset = "gpu_canvas"
bind = "highway.surface"
gestures = ["pan_2d", "pinch_zoom"]

[slots.top_hud]
preset = "flow_bar"
height = { pointer = 44, touch = 52 }
items = [
  { preset = "button", icon = "play.fill", action = "player.toggle", priority = 1 },
  { preset = "label", text = "100%", mono_digits = true, priority = 1 },
  { preset = "label", text = " Riff Repeater ", priority = 2 },
  { preset = "slider", label = "Speed", bind = "player.speed", min = 0.25, max = 1.0, priority = 2 },
  { preset = "button", title = "Tone Studio", action = "studio.toggle", priority = 3 },
  { preset = "button", title = "Tab View", action = "tab.toggle", priority = 3 },
]

[slots.corner_hud]
label = "Combo 42x"
width = 140
height = 44

[slots.overlay_drawer]
title = "Tone Studio"
open = false
width = { compact = 280, regular = 320, wide = 360 }

[modals.settings]
preset = "inspector_form"
title = "Guitar Rig & Audio Settings"
sections = [
  { title = "Input & Calibration", fields = [
    { kind = "select", label = "Audio Interface", bind = "audio.input", items = ["Quad Cortex", "Scarlett"] },
    { kind = "slider", label = "Video Offset ms", bind = "sync.offset_ms", min = -100.0, max = 100.0 },
    { kind = "toggle", label = "Inverted Strings", bind = "highway.invert" },
  ]},
]
"""

PHOTO_EDITOR_DEVELOP_UI_TOML = """
schema = 1

[window]
title = "Photo Studio — {photo.name}"
theme = "studio-dark"
gestures = "continuous_n_finger"

[layout]
preset = "workspace_shell"
canvas_min_share = { regular = 0.65, wide = 0.70, compact = 1.0 }

[slots.top_bar]
preset = "flow_bar"
height = { pointer = 44, touch = 52 }
items = [
  { preset = "button", title = "Library", action = "mode.library", priority = 1 },
  { preset = "label", text = "100%", mono_digits = true, priority = 1 },
  { preset = "toggle", label = "Before/After", bind = "develop.compare", priority = 2 },
  { preset = "button", title = "Crop", action = "tool.crop", priority = 2 },
  { preset = "button", title = "Export", primary = true, action = "photo.export", priority = 3 },
]

[slots.primary_canvas]
preset = "gpu_canvas"
bind = "develop.canvas"
gestures = ["pan_2d", "pinch_zoom", "rotate", "context_action"]

[slots.trailing_inspector]
title = "Develop"
preset = "inspector_form"
width = { regular = 260, wide = 300 }
mode = { compact = "sheet", medium = "overlay", regular = "docked", wide = "docked" }
sections = [
  { title = "Light", fields = [
    { kind = "slider", label = "Exposure", bind = "dev.exposure", min = -5.0, max = 5.0 },
    { kind = "slider", label = "Contrast", bind = "dev.contrast", min = -1.0, max = 1.0 },
    { kind = "slider", label = "Highlights", bind = "dev.highlights", min = -1.0, max = 1.0 },
  ]},
  { title = "Color", fields = [
    { kind = "slider", label = "Temperature", bind = "dev.temp", min = 2000.0, max = 12000.0 },
    { kind = "toggle", label = "Display P3 HDR", bind = "dev.hdr" },
  ]},
]

[slots.bottom_dock]
preset = "tabbed_dock"
title = "Filmstrip"
tabs = ["Filmstrip", "Histogram"]
height = { compact = "sheet_45pct", regular = 140, tall = "30pct" }
"""

SEMU_GAMEPLAY_UI_TOML = """
schema = 1

[window]
title = "SEMU — {game.title}"
theme = "studio-dark"
gestures = "continuous_n_finger"

[layout]
preset = "stage_hud"
stage_min_share = 0.95
hud_inset = 10

[slots.primary_canvas]
preset = "gpu_canvas"
bind = "emulator.framebuffer"
gestures = ["context_action"]

[slots.top_hud]
preset = "flow_bar"
height = { pointer = 44, touch = 52 }
items = [
  { preset = "button", title = "Menu", action = "quick_menu.toggle", priority = 1 },
  { preset = "label", text = "60.0 FPS", mono_digits = true, priority = 1 },
  { preset = "button", title = "Save State", action = "state.save", priority = 2 },
  { preset = "button", title = "Load State", action = "state.load", priority = 2 },
  { preset = "toggle", label = "Fast Forward", bind = "emu.ffwd", priority = 3 },
]

[slots.overlay_drawer]
title = "Quick Menu"
open = false
width = { compact = 280, regular = 320, wide = 360 }

[modals.controls]
preset = "inspector_form"
title = "Controller & Video"
sections = [
  { title = "Display", fields = [
    { kind = "select", label = "Shader", bind = "video.shader", items = ["CRT-Royale", "Sharp Bilinear", "None"] },
    { kind = "toggle", label = "Integer Scale", bind = "video.integer_scale" },
  ]},
]
"""

SVM_LIBRARY_UI_TOML = """
schema = 1

[window]
title = "SVM Virtual Machines"
theme = "studio-dark"

[layout]
preset = "grid"
gap = 12
pad = 16
row_height = 148
items = [
  { id = "vm_nixos", title = "NixOS Dev", span = { compact = 12, medium = 6, regular = 6, wide = 4, ultrawide = 3 } },
  { id = "vm_ubuntu", title = "Ubuntu 24.04", span = { compact = 12, medium = 6, regular = 6, wide = 4, ultrawide = 3 } },
  { id = "vm_win11", title = "Windows 11 Lab", span = { compact = 12, medium = 6, regular = 6, wide = 4, ultrawide = 3 } },
  { id = "vm_freebsd", title = "FreeBSD Router", span = { compact = 12, medium = 6, regular = 6, wide = 4, ultrawide = 3 } },
]

[modals.create_vm]
preset = "inspector_form"
title = "Create Virtual Machine"
sections = [
  { title = "Hardware", fields = [
    { kind = "text_field", label = "Name", bind = "vm.name" },
    { kind = "select", label = "vCPUs", bind = "vm.cpus", items = ["2", "4", "8", "16"] },
    { kind = "select", label = "Memory", bind = "vm.memory", items = ["4 GiB", "8 GiB", "16 GiB"] },
    { kind = "toggle", label = "VirtIO GPU 3D", bind = "vm.gpu3d" },
  ]},
]
"""


def test_btrc_format_and_zero_raw_c_hygiene() -> None:
    """Ensure every touched BTRC file passes `btrc-format check` and contains zero raw C leakage."""
    fmt = shutil.which("btrc-format")
    cmd = (
        [fmt, "check", str(DECL_DIR), str(PREVIEW_DIR)]
        if fmt
        else [sys.executable, "-m", "src.devex.formatter", "check", str(DECL_DIR), str(PREVIEW_DIR)]
    )
    res = subprocess.run(cmd, cwd=REPO, env=_repo_env(), capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"btrc-format check failed:\n{res.stdout}\n{res.stderr}"

    banned = re.compile(r"^\s*#\s*include\b|\bextern\b|\bmalloc\s*\(|\bfree\s*\(|\bassert\s*\(", re.MULTILINE)
    btrc_files = sorted(list(DECL_DIR.glob("*.btrc")) + list(PREVIEW_DIR.glob("*.btrc")))
    assert len(btrc_files) >= 10
    for path in btrc_files:
        text = path.read_text(encoding="utf-8")
        assert banned.search(text) is None, f"raw C construct leaked into {path}"


def test_btrc_ui_preview_zero_warnings_build(preview_build: tuple[Path, subprocess.CompletedProcess[str]]) -> None:
    """Confirm `btrc-ui-preview` compiles and links cleanly under `-Wall -Wextra` with zero warnings."""
    binary, link_proc = preview_build
    assert binary.is_file()
    combined = (link_proc.stdout + "\n" + link_proc.stderr).lower()
    assert "warning:" not in combined, f"unexpected -Wall/-Wextra warning:\n{link_proc.stderr}"


def test_six_adaptive_presets_tokens_toml_and_json_compat_in_btrc(tmp_path: Path) -> None:
    """Execute a comprehensive native BTRC verification program testing tokens, all 6 presets across all 7 geometries, JSON compat, TOML diagnostics, and hot-reload."""
    program = """
import Library.Core.Collections.Vector;
import Library.Core.Math;
import Library.Core.Reactive.StateCell;
import Library.System.FileSystem;
import Library.Testing.ResponsiveMatrix;
import Library.UI.Declarative;
import Library.UI.Native.App;
import Library.UI.Native.ContinuousGesture;
import Library.UI.Native.ViewportMetrics;

ViewportMetrics profileToMetrics(ResponsiveViewportProfile p) {
	return ViewportMetrics(
		p.logicalWidth,
		p.logicalHeight,
		p.backingScale,
		ViewportMetrics.modalityFromNativeCode(p.modalityCode()),
		p.safeAreaTop,
		p.safeAreaBottom,
		p.safeAreaLeft,
		p.safeAreaRight
	);
}

int main() {
	var phone = profileToMetrics(ResponsiveLayoutMatrix.phonePortrait());
	var tablet = profileToMetrics(ResponsiveLayoutMatrix.tabletPortrait());
	var ipad = profileToMetrics(ResponsiveLayoutMatrix.ipadLandscape());
	var laptop = profileToMetrics(ResponsiveLayoutMatrix.compactLaptop());
	var desktop = profileToMetrics(ResponsiveLayoutMatrix.standardDesktop());
	var studio = profileToMetrics(ResponsiveLayoutMatrix.wideStudio());
	var tall = profileToMetrics(ResponsiveLayoutMatrix.tallVertical());

	// 1. Adaptive value tokens & cascading fallback compact <- medium <- regular <- wide <- ultrawide + tall/touch/pointer
	var share = AdaptiveDouble().compact(1.0).regular(0.65).wide(0.70);
	if (Math.absDouble(share.resolve(phone) - 1.0) > 1e-9) { return 1; }
	if (Math.absDouble(share.resolve(tablet) - 1.0) > 1e-9) { return 2; }
	if (Math.absDouble(share.resolve(laptop) - 0.65) > 1e-9) { return 3; }
	if (Math.absDouble(share.resolve(desktop) - 0.70) > 1e-9) { return 4; }
	if (Math.absDouble(share.resolve(studio) - 0.70) > 1e-9) { return 5; }

	var barH = AdaptiveDouble().pointer(44.0).touch(52.0);
	if (barH.resolve(phone) != 52.0 || barH.resolve(ipad) != 52.0 || barH.resolve(laptop) != 44.0) { return 6; }

	var cols = AdaptiveInt().compact(1).medium(2).regular(3).wide(4).ultrawide(6);
	if (cols.resolve(phone) != 1 || cols.resolve(tablet) != 2 || cols.resolve(laptop) != 3 || cols.resolve(desktop) != 4 || cols.resolve(studio) != 6) { return 7; }

	var mode = AdaptiveString().compact("sheet").medium("overlay").regular("docked").tall("overlay");
	if (mode.resolve(phone) != "sheet" || mode.resolve(tablet) != "overlay" || mode.resolve(laptop) != "docked" || mode.resolve(studio) != "docked" || mode.resolve(tall) != "overlay") { return 8; }

	var compactOnly = AdaptiveBool().compact(true).regular(false);
	if (!compactOnly.resolve(phone) || !compactOnly.resolve(tablet) || compactOnly.resolve(laptop) || compactOnly.resolve(studio)) { return 9; }

	// 2. UIThemeTokens & hitTargetPt
	var dark = UIThemeTokens.studioDark();
	var light = UIThemeTokens.studioLight();
	if (!dark.isDark || light.isDark || dark.hitTargetPt(phone) < 44.0 || dark.hitTargetPt(ipad) < 44.0 || dark.hitTargetPt(laptop) != 24.0) { return 10; }

	// 3. Preset 1: workspace_shell across ALL 7 canonical screen sizes
	var transport = UI.flowBar()
		.item(UIFlowBarItem("play", "button", "", 1, 0.0, true, null, "play.fill"))
		.item(UIFlowBarItem("clock", "label", "00:01:12.400", 1, 0.0, false))
		.item(UIFlowBarItem("grid", "label", "Grid: 1/16", 2, 0.0, false))
		.item(UIFlowBarItem("zoom", "slider", "Zoom", 3, 0.0, true))
		.item(UIFlowBarItem("settings", "button", "Settings", 3, 0.0, true));

	var shell = UI.workspaceShell()
		.topBarFlow(transport)
		.primaryCanvas(UI.gpuCanvas())
		.leadingDrawer(UI.text("Library"), "Library")
		.trailingInspector(UI.text("Inspector"), "Inspector")
		.bottomDock(UI.text("Mixer"), "Mixer", ["Mixer", "Plugin FX", "Piano Roll", "BetterTune"])
		.canvasMinShare(AdaptiveDouble().compact(1.0).regular(0.65).wide(0.70));

	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var m = profileToMetrics(p);
		var s = shell.solve(m);
		var a = s.audit();
		if (!a.passed) { return 20; }
	}
	// Verify distinct adaptive behaviors per breakpoint
	var phoneShell = shell.solve(phone);
	if (phoneShell.requireRect("leading_drawer").presentationMode != ADAPTIVE_PRESENTATION_SHEET) { return 21; }
	if (phoneShell.findRect("compact_tab_bar") == null || phoneShell.requireRect("primary_canvas").y < phone.safeAreaTop) { return 22; }
	if (phoneShell.canvasShare < 0.999) { return 23; }

	var tabletShell = shell.solve(tablet);
	if (tabletShell.requireRect("leading_drawer").presentationMode != ADAPTIVE_PRESENTATION_OVERLAY) { return 24; }
	if (tabletShell.requireRect("bottom_dock").presentationMode != ADAPTIVE_PRESENTATION_SHEET) { return 25; }

	var laptopShell = shell.solve(laptop);
	if (laptopShell.requireRect("leading_drawer").presentationMode != ADAPTIVE_PRESENTATION_DOCKED) { return 26; }
	if (laptopShell.requireRect("trailing_inspector").presentationMode != ADAPTIVE_PRESENTATION_OVERLAY) { return 27; }
	if (laptopShell.canvasShare < 0.65) { return 28; }

	var studioShell = shell.solve(studio);
	if (studioShell.requireRect("leading_drawer").presentationMode != ADAPTIVE_PRESENTATION_DOCKED) { return 29; }
	if (studioShell.requireRect("trailing_inspector").presentationMode != ADAPTIVE_PRESENTATION_DOCKED) { return 30; }
	if (studioShell.requireRect("bottom_dock").presentationMode != ADAPTIVE_PRESENTATION_DOCKED) { return 31; }
	if (studioShell.canvasShare < 0.70) { return 32; }

	var tallShell = shell.solve(tall);
	if (tallShell.requireRect("leading_drawer").presentationMode != ADAPTIVE_PRESENTATION_OVERLAY) { return 33; }
	if (tallShell.requireRect("bottom_dock").presentationMode != ADAPTIVE_PRESENTATION_DOCKED) { return 34; }
	if (tallShell.requireRect("bottom_dock").y < tallShell.requireRect("primary_canvas").bottom() - 0.1) { return 35; }

	// 4. Preset 2: grid (uniform cols + 12-col Skeleton spans) across all 7 profiles
	var uniformGrid = UI.grid()
		.cols(AdaptiveInt().compact(1).medium(2).regular(3).wide(4).ultrawide(6))
		.item(UIGridItem("c1", "One"))
		.item(UIGridItem("c2", "Two"))
		.item(UIGridItem("c3", "Three"))
		.item(UIGridItem("c4", "Four"))
		.item(UIGridItem("c5", "Five"))
		.item(UIGridItem("c6", "Six"));
	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var gs = uniformGrid.solve(profileToMetrics(p));
		if (!gs.audit().passed) { return 40; }
	}
	if (uniformGrid.solve(phone).resolvedColumns != 1 || uniformGrid.solve(studio).resolvedColumns != 6) { return 41; }

	var spanGrid = UI.grid()
		.item(UIGridItem("s1", "A", AdaptiveInt().compact(12).regular(6).wide(4)))
		.item(UIGridItem("s2", "B", AdaptiveInt().compact(12).regular(6).wide(4)))
		.item(UIGridItem("s3", "C", AdaptiveInt().compact(12).regular(6).wide(4)));
	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var sgs = spanGrid.solve(profileToMetrics(p));
		if (!sgs.audit().passed) { return 42; }
	}
	// On compact (span=12), s2 stacks below s1; on wide (span=4), s1/s2/s3 share the same row!
	var sgPhone = spanGrid.solve(phone);
	var sgDesktop = spanGrid.solve(desktop);
	if (sgPhone.requireRect("s2").y <= sgPhone.requireRect("s1").y) { return 43; }
	if (Math.absDouble(sgDesktop.requireRect("s1").y - sgDesktop.requireRect("s3").y) > 0.1) { return 44; }

	// 5. Preset 3: flow_bar priority overflow & zero truncation of "100%" and "Grid: 1/16"
	var bar = UI.flowBar()
		.item(UIFlowBarItem("pct", "label", "100%", 1, 0.0, false))
		.item(UIFlowBarItem("grid", "label", "Grid: 1/16", 1, 0.0, false))
		.item(UIFlowBarItem("mode", "segmented", "Mode", 2, 160.0, true))
		.item(UIFlowBarItem("zoom", "slider", "Zoom", 3, 180.0, true))
		.item(UIFlowBarItem("cfg", "button", "Preferences", 3, 120.0, true));
	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var bs = bar.solve(profileToMetrics(p));
		if (!bs.audit().passed) { return 50; }
	}
	var phoneBar = bar.solve(phone);
	if (phoneBar.overflowItems.length == 0 || phoneBar.findRect("flow_bar_overflow") == null) { return 51; }
	if (!phoneBar.requireRect("pct").visible || !phoneBar.requireRect("grid").visible) { return 52; }
	var studioBar = bar.solve(studio);
	if (studioBar.overflowItems.length != 0) { return 53; }

	// 6. Preset 4: gallery responsive columns + aspect preservation + ContinuousTransformSolver pinch density hook
	var gallery = UI.gallery(160.0, 1.5)
		.minColumns(AdaptiveInt().compact(2).ultrawide(6))
		.itemTitles(["A", "B", "C", "D", "E", "F", "G", "H"]);
	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var galSnap = gallery.solve(profileToMetrics(p));
		if (!galSnap.audit().passed) { return 60; }
	}
	int colsBefore = gallery.solve(desktop).resolvedColumns;
	var cardBefore = gallery.solve(desktop).requireRect("gallery_card_0");
	if (Math.absDouble((cardBefore.width / cardBefore.height) - 1.5) > 0.05) { return 61; }
	// Pinch outward 2.0x -> larger cards -> fewer columns!
	var pinchFrame = ContinuousTransformFrame(APP_GESTURE_CHANGED, 2, 400.0, 300.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 0.0, false, true, 0ULL);
	gallery.applyTransform(pinchFrame);
	int colsAfter = gallery.solve(desktop).resolvedColumns;
	if (colsAfter >= colsBefore) { return 62; }

	// 7. Preset 5: stage_hud 85-100% stage + safe-area floating HUD
	var stageHud = UI.stageHud(UI.gpuCanvas())
		.topHudFlow(bar, false)
		.cornerHud(UI.text("60 FPS"), "60 FPS", 120.0, 44.0)
		.overlayDrawer(UI.text("Quick Menu"), "Quick Menu", false)
		.stageMinShare(0.90);
	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var m = profileToMetrics(p);
		var ss = stageHud.solve(m);
		if (!ss.audit().passed) { return 70; }
		if (ss.canvasShare < 0.90) { return 71; }
		var topHud = ss.requireRect("top_hud");
		if (topHud.y < m.safeAreaTop - 0.1) { return 72; }
	}

	// 8. Preset 6: inspector_form 2-col desktop vs 1-col >=44 pt touch
	var form = UI.inspectorForm("Settings").section(
		UIFormSection("Audio")
			.field(UIFormField("out", "select", "Output", "audio.output"))
			.field(UIFormField("buf", "select", "Buffer Size", "audio.buffer"))
			.field(UIFormField("ll", "toggle", "Low Latency", "audio.ll"))
	);
	for p in ResponsiveLayoutMatrix.standardProfiles() {
		var fs = form.solve(profileToMetrics(p));
		if (!fs.audit().passed) { return 80; }
	}
	var phoneForm = form.solve(phone);
	var tabletForm = form.solve(tablet);
	var laptopForm = form.solve(laptop);
	if (phoneForm.resolvedColumns != 1 || phoneForm.requireRect("out").height < 44.0) { return 81; }
	if (tabletForm.resolvedColumns != 1 || tabletForm.requireRect("out").height < 44.0) { return 82; }
	if (laptopForm.resolvedColumns != 2 || laptopForm.requireRect("out").x <= laptopForm.requireRect("out_label").right()) { return 83; }

	// 9. Backward compatibility: JSON UITemplate + UITemplateCache + .ui.toml auto-detect & mtime hot-reload
	string dir = FileSystem.tempDir("btrc-ui-toml-test-");
	if (dir.isEmpty()) { return 90; }
	try {
		string jsonPath = PathTools.join(dir, "legacy.json");
		string tomlPath = PathTools.join(dir, "app.ui.toml");
		FileSystem.writeAtomic(jsonPath, "{\\"type\\":\\"window\\",\\"title\\":\\"LegacyJSON\\",\\"width\\":400,\\"height\\":260,\\"dark\\":true,\\"body\\":{\\"type\\":\\"label\\",\\"text\\":\\"Hello {name}\\"}}", 0o600);
		FileSystem.writeAtomic(tomlPath, "schema = 1\\n[window]\\ntitle = \\"Studio {name}\\"\\ntheme = \\"studio-dark\\"\\n[layout]\\npreset = \\"workspace_shell\\"\\n[slots.primary_canvas]\\npreset = \\"gpu_canvas\\"\\n", 0o600);

		var cache = UITemplateCache();
		var j1 = cache.load(jsonPath);
		var j2 = cache.load(jsonPath);
		if (j1.isToml() || cache.parseCount() != 1 || cache.hitCount() != 1) { return 91; }

		@state string name = "Mix";
		var bindings = UITemplateBindings().bindString("name", name);
		if (j2.build(bindings).title() != "LegacyJSON") { return 92; }

		var t1 = cache.load(tomlPath);
		var t2 = cache.load(tomlPath);
		if (!t1.isToml() || t1.presetName() != "workspace_shell" || cache.parseCount() != 2 || cache.hitCount() != 2) { return 93; }
		if (t2.build(bindings).title() != "Studio Mix") { return 94; }

		// Modify .ui.toml on disk -> cache auto-invalidates via FileSnapshot mtime/inode/size!
		FileSystem.writeAtomic(tomlPath, "schema = 1\\n[window]\\ntitle = \\"Studio V2 {name}\\"\\ntheme = \\"studio-light\\"\\n[layout]\\npreset = \\"gallery\\"\\nmin_card_width = 180\\n", 0o600);
		var t3 = cache.load(tomlPath);
		if (cache.parseCount() != 3 || t3.presetName() != "gallery" || t3.build(bindings).title() != "Studio V2 Mix" || !t3.build(bindings).isLight()) { return 95; }

		// Direct UITemplate.loadFile auto-detect
		var autoJson = UITemplate.loadFile(jsonPath);
		var autoToml = UITemplate.loadFile(tomlPath);
		if (autoJson.isToml() || !autoToml.isToml()) { return 96; }

		// 10. Malformed .ui.toml diagnostics
		bool caughtSyntax = false;
		try { UITemplate.parseToml("schema = [unclosed", "bad.ui.toml"); } catch (string err) { caughtSyntax = err.indexOf("bad.ui.toml") >= 0; }
		if (!caughtSyntax) { return 97; }

		bool caughtSchema = false;
		try { UITemplate.parseToml("schema = 99\\n[layout]\\npreset = \\"grid\\"\\n", "ver.ui.toml"); } catch (string err) { caughtSchema = err.indexOf("99") >= 0; }
		if (!caughtSchema) { return 98; }

		bool caughtPreset = false;
		try { UITemplate.parseToml("schema = 1\\n[layout]\\npreset = \\"unknown_widget\\"\\n", "pre.ui.toml"); } catch (string err) { caughtPreset = err.indexOf("unknown_widget") >= 0; }
		if (!caughtPreset) { return 99; }

		bool caughtBreakpoint = false;
		try { UITemplate.parseToml("schema = 1\\n[layout]\\npreset = \\"grid\\"\\ncols = { gigantic = 10 }\\n", "bp.ui.toml"); } catch (string err) { caughtBreakpoint = err.indexOf("gigantic") >= 0; }
		if (!caughtBreakpoint) { return 100; }
	} finally {
		FileSystem.removeRecursive(dir);
	}

	print("ADAPTIVE_UI_ALL_OK");
	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "AdaptiveUISuite")
    proc = subprocess.run([str(exe)], cwd=REPO, env=_repo_env(), capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, (
        f"AdaptiveUISuite failed ({proc.returncode}):\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    assert proc.stdout.strip() == "ADAPTIVE_UI_ALL_OK"


@pytest.mark.parametrize(
    ("app_name", "toml_text", "expected_preset", "expected_modals"),
    [
        ("btrdaw", BTRDAW_UI_TOML, "workspace_shell", ["settings", "bounce"]),
        ("btrsmith", BTRSMITH_PLAYER_UI_TOML, "stage_hud", ["settings"]),
        ("photo-editor", PHOTO_EDITOR_DEVELOP_UI_TOML, "workspace_shell", []),
        ("semu", SEMU_GAMEPLAY_UI_TOML, "stage_hud", ["controls"]),
        ("svm", SVM_LIBRARY_UI_TOML, "grid", ["create_vm"]),
    ],
)
def test_all_five_fleet_apps_audit_clean_across_all_seven_screens(
    preview_bin: Path,
    tmp_path: Path,
    app_name: str,
    toml_text: str,
    expected_preset: str,
    expected_modals: list[str],
) -> None:
    """Audit real prototype `.ui.toml` layouts for btrdaw, btrsmith, photo-editor, semu, and svm across all 7 screen geometries."""
    ui_file = tmp_path / f"{app_name}.ui.toml"
    ui_file.write_text(toml_text.strip() + "\n", encoding="utf-8")

    # 1. Human audit output
    human = subprocess.run(
        [str(preview_bin), str(ui_file), "--audit"],
        cwd=REPO,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert human.returncode == 0, f"{app_name} human audit failed:\n{human.stdout}\n{human.stderr}"
    assert "btrc-ui-preview [PASS]" in human.stdout

    # 2. Structured JSON audit output verifying every invariant across all 7 canonical screens
    res = subprocess.run(
        [str(preview_bin), str(ui_file), "--audit", "--json"],
        cwd=REPO,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, f"{app_name} json audit failed:\n{res.stdout}\n{res.stderr}"
    payload = json.loads(res.stdout)
    assert payload["passed"] is True
    assert payload["schema"] == 1
    assert payload["preset"] == expected_preset
    assert len(payload["profiles"]) == 7

    names = [p["name"] for p in payload["profiles"]]
    assert names == [
        "phone_portrait",
        "tablet_portrait",
        "ipad_landscape",
        "compact_laptop",
        "standard_desktop",
        "wide_studio",
        "tall_vertical",
    ]
    for profile in payload["profiles"]:
        assert profile["passed"] is True, f"{app_name} failed on {profile['name']}: {profile['violations']}"
        assert profile["overlapCount"] == 0
        assert profile["outOfBoundsCount"] == 0
        assert profile["hitTargetViolationCount"] == 0
        assert profile["truncationViolationCount"] == 0
        assert profile["canvasShareOk"] is True

    # Verify phone overflow behavior on toolbar-equipped apps (zero truncation!)
    if app_name in ("btrdaw", "btrsmith", "photo-editor", "semu"):
        phone_prof = payload["profiles"][0]
        studio_prof = payload["profiles"][5]
        assert studio_prof["overflowCount"] == 0
        if app_name == "btrdaw":
            assert phone_prof["overflowCount"] >= 1

    # Verify every declared modal also passed across all 7 screen geometries
    modal_names = [m["name"] for m in payload["modals"]]
    assert modal_names == expected_modals
    for modal in payload["modals"]:
        assert modal["passed"] is True
        assert len(modal["profiles"]) == 7
        for mp in modal["profiles"]:
            assert mp["passed"] is True
            assert mp["overlapCount"] == 0
            assert mp["hitTargetViolationCount"] == 0


def test_btrc_ui_preview_sizes_filter_error_codes_and_watch_hot_reload(preview_bin: Path, tmp_path: Path) -> None:
    """Verify `--sizes` filtering, error exit codes on invalid TOML/sizes, and `--watch` live mtime hot-reload."""
    ui_file = tmp_path / "live.ui.toml"
    ui_file.write_text(BTRDAW_UI_TOML.strip() + "\n", encoding="utf-8")

    # --sizes subset
    subset = subprocess.run(
        [str(preview_bin), str(ui_file), "--audit", "--sizes", "phone,tall", "--json"],
        cwd=REPO,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert subset.returncode == 0, subset.stderr
    data = json.loads(subset.stdout)
    assert [p["name"] for p in data["profiles"]] == ["phone_portrait", "tall_vertical"]

    # Unknown size profile -> exit 2
    bad_size = subprocess.run(
        [str(preview_bin), str(ui_file), "--audit", "--sizes", "smartwatch"],
        cwd=REPO,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert bad_size.returncode == 2
    assert "smartwatch" in bad_size.stderr

    # Malformed .ui.toml -> exit 2
    broken = tmp_path / "broken.ui.toml"
    broken.write_text('schema = 1\n[layout]\npreset = "nope"\n', encoding="utf-8")
    bad_toml = subprocess.run(
        [str(preview_bin), str(broken), "--audit"],
        cwd=REPO,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert bad_toml.returncode == 2
    assert "nope" in bad_toml.stderr

    # --watch mtime hot-reload: edit file mid-watch and assert 2 JSON snapshots emitted with updated preset!
    def _mutate_file() -> None:
        time.sleep(0.25)
        tmp_new = tmp_path / "live.ui.toml.next"
        tmp_new.write_text(SVM_LIBRARY_UI_TOML.strip() + "\n", encoding="utf-8")
        os.replace(tmp_new, ui_file)

    mutator = threading.Thread(target=_mutate_file, daemon=True)
    mutator.start()
    watched = subprocess.run(
        [
            str(preview_bin),
            str(ui_file),
            "--audit",
            "--watch",
            "--json",
            "--sizes",
            "phone,desktop",
            "--interval-ms",
            "50",
            "--max-ticks",
            "18",
        ],
        cwd=REPO,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    mutator.join(timeout=5)
    assert watched.returncode == 0, f"watch failed:\n{watched.stdout}\n{watched.stderr}"
    lines = [ln for ln in watched.stdout.splitlines() if ln.strip().startswith("{")]
    assert len(lines) >= 2, f"expected initial + hot-reloaded JSON output, got:\n{watched.stdout}"
    first_doc = json.loads(lines[0])
    last_doc = json.loads(lines[-1])
    assert first_doc["preset"] == "workspace_shell"
    assert last_doc["preset"] == "grid"
    assert last_doc["passed"] is True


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


def test_six_platform_compile_proof_zero_platform_leaks(tmp_path: Path) -> None:
    """Compile a full adaptive UI + .ui.toml probe across all 6 target platforms via `btrcpy`."""
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    probe = tmp_path / "CrossPlatformAdaptiveUIProbe.btrc"
    probe.write_text(
        """
import Library.Core.Reactive.StateCell;
import Library.UI.Declarative;
import Library.UI.Native.ViewportMetrics;

int main() {
	@state string title = "Studio";
	@state double zoom = 1.0;
	var bindings = UITemplateBindings().bindString("app.title", title).bindDouble("timeline.zoom", zoom);
	string src = "schema = 1\\n[window]\\ntitle = \\"{app.title}\\"\\ntheme = \\"studio-dark\\"\\n[layout]\\npreset = \\"workspace_shell\\"\\n[slots.top_bar]\\npreset = \\"flow_bar\\"\\nitems = [{ preset = \\"button\\", title = \\"Play\\", priority = 1 }, { preset = \\"slider\\", label = \\"Zoom\\", bind = \\"timeline.zoom\\", priority = 2 }]\\n[slots.primary_canvas]\\npreset = \\"gpu_canvas\\"\\ngestures = [\\"pan_2d\\", \\"pinch_zoom\\", \\"context_action\\"]\\n[modals.settings]\\npreset = \\"inspector_form\\"\\ntitle = \\"Settings\\"\\nsections = [{ title = \\"Audio\\", fields = [{ kind = \\"toggle\\", label = \\"Low Latency\\" }] }]\\n";
	var tpl = UITemplate.parseToml(src, "probe.ui.toml");
	var vm = ViewportMetrics(1280.0, 800.0, 2.0, INPUT_MODALITY_POINTER);
	var snap = tpl.solveLayout(vm);
	var modalSnap = tpl.solveModal("settings", vm);
	if (!snap.audit().passed || !modalSnap.audit().passed) { return 1; }
	var spec = tpl.build(bindings);
	if (spec.title() != "Studio") { return 2; }
	if (false) {
		var mounted = UI.mount(spec, false);
		mounted.applyViewport(ViewportMetrics(390.0, 844.0, 3.0, INPUT_MODALITY_TOUCH, 59.0, 34.0, 0.0, 0.0));
		mounted.close();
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

    targets: list[tuple[str, str | None]] = []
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

    def _compile_target(item: tuple[str, str]) -> str:
        label, sysroot = item
        pt = PackageTarget.parse(label)
        env = _repo_env({"BTRC_NATIVE_TARGET": pt.row.triple, "BTRC_NATIVE_SYSROOT": sysroot})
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
            timeout=300,
        )
        assert built.returncode == 0, f"target={label}: {built.stderr}\n{built.stdout}"
        assert out_c.is_file() and out_c.stat().st_size > 1000
        return label

    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        compiled_labels = list(pool.map(_compile_target, targets))

    for required in ("macos-arm64", "linux-x86_64", "windows-x86_64", "ios-arm64", "android-arm64"):
        # The Apple sysroots come from the macOS SDKs, which only a Mac has;
        # the target list above adds them only there.
        if required in ("macos-arm64", "ios-arm64") and sys.platform != "darwin":
            continue
        assert required in compiled_labels, f"missing required target {required}, got {compiled_labels}"

    # 6th platform (web-wasm32): verify Declarative's UITemplateLoaderWeb provider + TOMLDocument compile directly for web-wasm32!
    web_loader_src = (
        (DECL_DIR / "UITemplateLoaderWeb.btrc").read_text(encoding="utf-8")
        + '\nint main() {\n\tvar doc = TOMLDocument.parse("schema = 1\\n[layout]\\npreset = \\"workspace_shell\\"\\n", "web.ui.toml");\n\tif (false) { (void)UITemplateFileProvider.versionToken("web.ui.toml"); (void)UITemplateFileProvider.readText("web.ui.toml"); }\n\treturn doc.requireInt("schema") == 1 ? 0 : 1;\n}\n'
    )
    web_probe = tmp_path / "web_loader_probe.btrc"
    web_probe.write_text(web_loader_src, encoding="utf-8")
    web_out = tmp_path / "probe_web-wasm32.c"
    web_env = _repo_env({"BTRC_NATIVE_TARGET": PackageTarget.parse("web-wasm32").row.triple})
    web_built = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            "--target",
            "web-wasm32",
            str(web_probe),
            "-o",
            str(web_out),
        ],
        cwd=REPO,
        env=web_env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert web_built.returncode == 0, f"target=web-wasm32: {web_built.stderr}\n{web_built.stdout}"
    assert web_out.is_file() and web_out.stat().st_size > 1000


def test_web_provider_live_declarative_toml_mount_and_resize_e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compile, link, and run Library.UI.Declarative (.ui.toml + UITemplateLoaderWeb + workspace_shell) live on UI.Native.Web (WebDom.c)."""
    os.symlink(REPO / "src/runtime", tmp_path / "runtime")
    stdlib = tmp_path / "stdlib"
    shutil.copytree(REPO / "src/stdlib", stdlib)
    ui_native = stdlib / "UI/Native"
    ui_decl = stdlib / "UI/Declarative"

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

    # Also route Declarative's UITemplate file provider to UITemplateLoaderWeb in the web overlay!
    decl_manifest = ui_decl / "btrc.toml"
    decl_text = decl_manifest.read_text(encoding="utf-8")
    decl_text = decl_text.replace('implementation = "UITemplateLoaderNative"', 'implementation = "UITemplateLoaderWeb"')
    decl_manifest.write_text(decl_text, encoding="utf-8")

    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))

    program = """
import Library.Core.Reactive.StateCell;
import Library.UI.Declarative;
import Library.UI.Native;
import Library.UI.Native.ViewportMetrics;

int main() {
	@state string clock = "00:00:00.000";
	@state double zoom = 1.0;
	var bindings = UITemplateBindings().bindString("transport.clock", clock).bindDouble("timeline.zoom", zoom);
	string toml = "schema = 1\\n[window]\\ntitle = \\"WebDAW\\"\\nwidth = 1280\\nheight = 800\\ntheme = \\"studio-dark\\"\\n[layout]\\npreset = \\"workspace_shell\\"\\ncanvas_min_share = { regular = 0.65, wide = 0.70, compact = 1.0 }\\n[slots.top_bar]\\npreset = \\"flow_bar\\"\\nitems = [{ preset = \\"button\\", title = \\"Play\\", priority = 1 }, { preset = \\"label\\", text = \\"{transport.clock}\\", mono_digits = true, priority = 1 }, { preset = \\"slider\\", label = \\"Zoom\\", bind = \\"timeline.zoom\\", min = 0.25, max = 4.0, priority = 3 }]\\n[slots.leading_drawer]\\ntitle = \\"Library\\"\\n[slots.primary_canvas]\\npreset = \\"gpu_canvas\\"\\n";
	var tpl = UITemplate.parseToml(toml, "web_daw.ui.toml");
	var mounted = UI.mount(tpl.build(bindings), false);
	if (mounted.mountCount() != 1) { mounted.close(); return 1; }
	ILabel lbl = mounted.labels().get(0);
	if (lbl.text() != "00:00:00.000") { mounted.close(); return 2; }
	clock = "00:02:10.000";
	zoom = 2.0;
	if (lbl.text() != "00:02:10.000" || mounted.patchCount() != 2 || mounted.mountCount() != 1) { mounted.close(); return 3; }
	mounted.applyViewport(ViewportMetrics(390.0, 844.0, 3.0, INPUT_MODALITY_TOUCH, 59.0, 34.0, 0.0, 0.0));
	IView? leading = mounted.viewById("leading_drawer");
	if (leading == null || leading.isVisible()) { mounted.close(); return 4; }
	mounted.applyViewport(ViewportMetrics(2560.0, 1440.0, 2.0, INPUT_MODALITY_POINTER));
	if (!leading.isVisible() || mounted.mountCount() != 1) { mounted.close(); return 5; }
	mounted.close();
	print("WEB_DECLARATIVE_E2E_OK");
	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "WebDeclarativeE2E")
    proc = subprocess.run([str(exe)], cwd=REPO, env=_repo_env(), capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"rc={proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert proc.stdout.strip() == "WEB_DECLARATIVE_E2E_OK"


@pytest.mark.macos_gui
def test_toml_template_live_mount_reactive_and_resize_appkit(tmp_path: Path) -> None:
    """Mount a .ui.toml workspace_shell on real macOS AppKit, verify reactive {key} O(1) patching and live viewport resize without rebuilds."""
    if sys.platform != "darwin":
        pytest.skip("macOS AppKit live mount test runs on macOS")

    program = """
import Library.Core.Reactive.StateCell;
import Library.UI.Declarative;
import Library.UI.Native;
import Library.UI.Native.ViewportMetrics;

int main() {
	@state string title = "BTRDAW";
	@state string clock = "00:00:00.000";
	@state double zoom = 1.0;
	@state int clicks = 0;

	var bindings = UITemplateBindings()
		.bindString("app.title", title)
		.bindString("transport.clock", clock)
		.bindDouble("timeline.zoom", zoom)
		.onAction("transport.toggle", () => { clicks = clicks + 1; });

	string toml = "schema = 1\\n[window]\\ntitle = \\"{app.title}\\"\\nwidth = 1280\\nheight = 800\\ntheme = \\"studio-dark\\"\\ngestures = \\"continuous_n_finger\\"\\n[layout]\\npreset = \\"workspace_shell\\"\\ncanvas_min_share = { regular = 0.65, wide = 0.70, compact = 1.0 }\\n[slots.top_bar]\\npreset = \\"flow_bar\\"\\nheight = { pointer = 44, touch = 52 }\\nitems = [{ preset = \\"button\\", id = \\"play_btn\\", title = \\"Play\\", action = \\"transport.toggle\\", priority = 1 }, { preset = \\"label\\", id = \\"clock_lbl\\", text = \\"{transport.clock}\\", mono_digits = true, priority = 1 }, { preset = \\"slider\\", id = \\"zoom_sld\\", label = \\"Zoom\\", bind = \\"timeline.zoom\\", min = 0.25, max = 4.0, priority = 3 }]\\n[slots.leading_drawer]\\ntitle = \\"Library\\"\\nwidth = { regular = 240, wide = 280 }\\nmode = { compact = \\"sheet\\", medium = \\"overlay\\", regular = \\"docked\\" }\\n[slots.primary_canvas]\\npreset = \\"gpu_canvas\\"\\nbind = \\"timeline.surface\\"\\ngestures = [\\"pan_2d\\", \\"pinch_zoom\\", \\"context_action\\"]\\n[slots.bottom_dock]\\npreset = \\"tabbed_dock\\"\\ntabs = [\\"Mixer\\", \\"Plugin FX\\"]\\nheight = { compact = \\"sheet_60pct\\", regular = 260, tall = \\"45pct\\" }\\n";

	var tpl = UITemplate.parseToml(toml, "live_daw.ui.toml");
	var spec = tpl.build(bindings);
	if (spec.title() != "BTRDAW" || !spec.isDark() || spec.gestureMode() != "continuous_n_finger") { return 1; }

	var mounted = UI.mount(spec, false);
	if (mounted.mountCount() != 1 || mounted.patchCount() != 0) { mounted.close(); return 2; }
	if (mounted.lastViewportMetrics() == null) { mounted.close(); return 3; }

	// O(1) reactive label + slider patch on live mounted .ui.toml controls
	ILabel clockLabel = mounted.labels().get(0);
	ISlider zoomSlider = mounted.sliders().get(0);
	if (clockLabel.text() != "00:00:00.000" || zoomSlider.value() != 1.0) { mounted.close(); return 4; }

	clock = "00:01:24.500";
	zoom = 2.5;
	if (clockLabel.text() != "00:01:24.500" || zoomSlider.value() != 2.5) { mounted.close(); return 5; }
	if (mounted.mountCount() != 1 || mounted.patchCount() != 2) { mounted.close(); return 6; }

	// Live responsive resize: 1280x800 regular -> 390x844 phone compact -> 2560x1440 ultrawide with ZERO view rebuilds!
	mounted.applyViewport(ViewportMetrics(390.0, 844.0, 3.0, INPUT_MODALITY_TOUCH, 59.0, 34.0, 0.0, 0.0));
	ViewportMetrics? vmPhone = mounted.lastViewportMetrics();
	if (vmPhone == null || vmPhone.sizeClass != VIEWPORT_COMPACT || mounted.mountCount() != 1) { mounted.close(); return 7; }
	IView? leadingOnPhone = mounted.viewById("leading_drawer");
	if (leadingOnPhone == null || leadingOnPhone.isVisible()) { mounted.close(); return 8; }

	mounted.applyViewport(ViewportMetrics(2560.0, 1440.0, 2.0, INPUT_MODALITY_POINTER));
	ViewportMetrics? vmWide = mounted.lastViewportMetrics();
	if (vmWide == null || vmWide.sizeClass != VIEWPORT_ULTRAWIDE || mounted.mountCount() != 1) { mounted.close(); return 9; }
	if (!leadingOnPhone.isVisible()) { mounted.close(); return 10; }

	mounted.close();
	print("TOML_LIVE_APPKIT_OK");
	return 0;
}
"""
    exe = _compile_and_link_host(program, tmp_path, "TomlLiveAppKit")
    env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "DEVELOPER_DIR")}
    env["BTRC_GUI_BACKGROUND"] = "1"
    proc = subprocess.run([str(exe)], cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, (
        f"TomlLiveAppKit failed ({proc.returncode}):\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    assert proc.stdout.strip() == "TOML_LIVE_APPKIT_OK"
