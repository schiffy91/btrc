"""Live macOS AppKit tests for Library.UI.Declarative: Mixer O(1) patching, full widget set, UI.forEach and UITemplate."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


def _build_and_run_declarative_appkit(
    native_project,
    native_compile,
    source_text: str,
    *,
    expected_stdout: str,
) -> None:
    """Compile once per frontend, then build and execute both plain and ASan/UBSan live AppKit binaries."""
    source, _sdk, _triple = native_project
    root = source.parent.parent
    source.write_text(source_text, encoding="utf-8")
    plan = root / "DeclarativeAppKit.link.json"
    compiled = native_compile(source, data_root=None, plan_path=plan, use_cache=True)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "DeclarativeAppKit.c"
    generated.write_text(compiled.c_source, encoding="utf-8")

    for label, sanitize in (("plain", False), ("sanitized", True)):
        executable = root / f"DeclarativeAppKit-{label}"

        def runner(command, _sanitize=sanitize, **kwargs):
            flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
            if flags and _sanitize:
                flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

        NativePlanBuilder(runner=runner).build(
            plan_path=plan,
            generated_c=generated,
            output=executable,
            cc="/usr/bin/clang",
            cxx="/usr/bin/clang++",
        )
        completed = subprocess.run(
            [str(executable)],
            env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert completed.returncode == 0, (
            f"AppKit binary ({label}) failed ({completed.returncode}):\n"
            f"stdout={completed.stdout}\nstderr={completed.stderr}"
        )
        assert completed.stdout == expected_stdout


@pytest.mark.macos_gui
def test_declarative_mixer_live_appkit_o1_and_reset_click(native_project, native_compile) -> None:
    """Mount Mixer on real AppKit: verify initial 80%, O(1) mutation to 25%, live Reset button click back to 80%, zero rebuilds."""
    source = """
import Library.Core.Reactive.StateCell;
import Library.Media.Image.Pixels;
import Library.UI.Declarative;
import Library.UI.Native;

@state double volume = 0.8;

class VerifyAfterReset implements IApplicationWork {
	private MountedWindow _mounted;
	public bool passed = false;

	public VerifyAfterReset(MountedWindow mounted) { self._mounted = mounted; }

	public void run() {
		ILabel lbl = self._mounted.labels().get(0);
		ISlider sld = self._mounted.sliders().get(0);
		if (volume == 0.8 && lbl.text() == "Volume: 80%" && sld.value() == 0.8 && self._mounted.mountCount() == 1) {
			self.passed = true;
		}
		GUI.requestQuit();
	}
}

class TriggerResetClick implements IApplicationWork {
	private MountedWindow _mounted;
	private VerifyAfterReset _verify;

	public TriggerResetClick(MountedWindow mounted, VerifyAfterReset verify) {
		self._mounted = mounted;
		self._verify = verify;
	}

	public void run() {
		IButton resetBtn = self._mounted.buttons().get(0);
		if (!resetBtn.activate()) {
			GUI.requestQuit();
			return;
		}
		GUI.post(self._verify);
	}
}

int main() {
	var mounted = UI.mount(UI.window("Mixer", 360, 180).dark().body(
		UI.column([
			UI.label(() => f"Volume: {(int)(volume * 100)}%").font(20, bold=true),
			UI.slider(0.0, 1.0, value=volume).accent(RGBA(64, 156, 255)),
			UI.button("Reset", onClick=() => { volume = 0.8; }).primary(),
		], gap=12, pad=20)
	), true);

	if (mounted.mountCount() != 1 || mounted.patchCount() != 0) { mounted.close(); return 1; }
	ILabel label = mounted.labels().get(0);
	ISlider slider = mounted.sliders().get(0);
	IButton button = mounted.buttons().get(0);
	if (label.text() != "Volume: 80%" || slider.value() != 0.8 || button.title() != "Reset") {
		mounted.close();
		return 2;
	}

	// Mutate @state -> patches native ILabel and ISlider in O(1) with zero view rebuilds.
	volume = 0.25;
	if (label.text() != "Volume: 25%" || slider.value() != 0.25) {
		mounted.close();
		return 3;
	}
	if (mounted.mountCount() != 1 || mounted.patchCount() != 2) {
		mounted.close();
		return 4;
	}

	// Trigger native Reset button inside GUI.run() and verify volume/label/slider return to 0.8 / 80%.
	var verify = VerifyAfterReset(mounted);
	GUI.post(TriggerResetClick(mounted, verify));
	try {
		GUI.run();
	} finally {
		mounted.disposeBindings();
	}
	if (!verify.passed) { return 5; }
	print("MIXER_APPKIT_OK");
	return 0;
}
"""
    _build_and_run_declarative_appkit(
        native_project,
        native_compile,
        source,
        expected_stdout="MIXER_APPKIT_OK\n",
    )


@pytest.mark.macos_gui
def test_declarative_1000_mutations_and_full_widget_toolkit_appkit(native_project, native_compile) -> None:
    """Prove 1,000 state mutations execute mountCount==1 and patchCount==1000, and exercise all widgets + UI.when + UI.forEach live."""
    source = """
import Library.Core.Collections.Vector;
import Library.Core.Reactive.StateCell;
import Library.Media.Image.Pixels;
import Library.UI.Declarative;
import Library.UI.Native;

int main() {
	// Part 1: Mathematical O(1) proof across 1,000 reactive mutations.
	@state int tick = 0;
	var bench = UI.mount(UI.window("O1Proof", 300, 120).dark().body(
		UI.label(() => f"Tick: {tick}").font(18, bold=true, mono=true)
	), false);
	if (bench.mountCount() != 1 || bench.patchCount() != 0) { bench.close(); return 1; }
	ILabel tickLabel = bench.labels().get(0);
	if (tickLabel.text() != "Tick: 0") { bench.close(); return 2; }
	for (int i = 1; i <= 1000; i++) {
		tick = i;
	}
	if (bench.mountCount() != 1 || bench.patchCount() != 1000 || tickLabel.text() != "Tick: 1000") {
		bench.close();
		return 3;
	}
	bench.close();
	// Mutating @state after unmount must be a safe no-op.
	tick = 2000;
	if (bench.patchCount() != 1000) { return 4; }

	// Part 2: Full widget set (row, panel, scrollView, spacer, textField, progress, select, imageView, when, forEach).
	@state string note = "Initial";
	@state bool loading = true;
	@state int quality = 1;
	@state bool showDetails = false;
	@state Vector<string> items = ["Alpha", "Beta", "Gamma"];

	var mounted = UI.mount(UI.window("Toolkit", 520, 400).dark().body(
		UI.column([
			UI.row([
				UI.textField(note, placeholder="Note").borderless().align(TEXT_ALIGN_CENTER).font(14),
				UI.progress(() => loading).color(RGBA(80, 200, 120)),
				UI.select(["Low", "Medium", "High"], selected=quality).font(14),
			], gap=8, pad=8),
			UI.panel(
				UI.column([
					UI.text("Panel Header").secondary(),
					UI.imageView(image=Image(8, 8)),
				], gap=6),
				fill=RGBA(30, 34, 42),
				cornerRadius=8,
				pad=10
			).border(RGBA(70, 80, 96), 1.0),
			UI.scrollView(UI.spacer(200, 60), contentWidth=200, contentHeight=400).autoHideScrollBars(true),
			UI.when(() => showDetails, UI.text("Details Body").id("details")),
			UI.forEach(items, (item, idx) => UI.text(item), gap=4).id("list"),
		], gap=10, pad=12)
	), false);

	if (mounted.mountCount() != 1) { mounted.close(); return 10; }
	ITextField field = mounted.textFields().get(0);
	IProgressIndicator prog = mounted.progressIndicators().get(0);
	ISelect sel = mounted.selects().get(0);
	IView? details = mounted.viewById("details");
	if (details == null) { mounted.close(); return 11; }

	if (field.text() != "Initial" || !prog.isRunning() || sel.selectedIndex() != 1 || details.isVisible()) {
		mounted.close();
		return 12;
	}
	if (mounted.forEachCreatedCount() != 3 || mounted.forEachRecycledCount() != 0) {
		mounted.close();
		return 13;
	}

	// Patch every reactive control in O(1).
	note = "Updated";
	loading = false;
	quality = 2;
	showDetails = true;
	if (field.text() != "Updated" || prog.isRunning() || sel.selectedIndex() != 2 || sel.selectedTitle() != "High" || !details.isVisible()) {
		mounted.close();
		return 14;
	}
	showDetails = false;
	if (details.isVisible()) { mounted.close(); return 15; }

	// Keyed UI.forEach update: reuse "Gamma" and "Alpha", remove "Beta", create ONLY "Delta".
	items = ["Gamma", "Alpha", "Delta"];
	if (mounted.forEachCreatedCount() != 4 || mounted.forEachRecycledCount() != 2) {
		mounted.close();
		return 16;
	}
	if (mounted.mountCount() != 1) { mounted.close(); return 17; }
	mounted.close();
	print("TOOLKIT_APPKIT_OK");
	return 0;
}
"""
    _build_and_run_declarative_appkit(
        native_project,
        native_compile,
        source,
        expected_stdout="TOOLKIT_APPKIT_OK\n",
    )


@pytest.mark.macos_gui
def test_declarative_ui_template_live_appkit_and_cache(native_project, native_compile) -> None:
    """Load JSON template through UITemplateCache, bind @state, mount on real AppKit and verify O(1) patching + cache invalidation."""
    source = """
import Library.Core.Reactive.StateCell;
import Library.System.FileSystem;
import Library.UI.Declarative;
import Library.UI.Native;

int main() {
	string dir = FileSystem.tempDir("btrc-ui-tpl-appkit-");
	if (dir.isEmpty()) { return 1; }
	string path = PathTools.join(dir, "mixer.json");
	try {
		string tplV1 = "{\\"type\\":\\"window\\",\\"title\\":\\"TemplateMixer\\",\\"width\\":360,\\"height\\":220,\\"dark\\":true,\\"body\\":{\\"type\\":\\"column\\",\\"gap\\":10,\\"pad\\":16,\\"children\\":[{\\"type\\":\\"label\\",\\"text\\":\\"Volume: {volume:%}\\",\\"fontSize\\":20,\\"bold\\":true},{\\"type\\":\\"slider\\",\\"min\\":0,\\"max\\":1,\\"bind\\":\\"volume\\",\\"accent\\":\\"#409cff\\"},{\\"type\\":\\"textField\\",\\"bind\\":\\"note\\",\\"placeholder\\":\\"Note\\"},{\\"type\\":\\"progress\\",\\"bind\\":\\"busy\\"},{\\"type\\":\\"button\\",\\"title\\":\\"Reset\\",\\"primary\\":true,\\"onClick\\":\\"reset\\"}]}}";
		if (!FileSystem.writeAtomic(path, tplV1, 0o600)) { return 2; }

		var cache = UITemplateCache();
		UITemplate first = cache.load(path);
		UITemplate second = cache.load(path);
		if (cache.parseCount() != 1 || cache.hitCount() != 1) { return 3; }

		@state double volume = 0.8;
		@state string note = "Initial";
		@state bool busy = true;

		var bindings = UITemplateBindings()
			.bindDouble("volume", volume)
			.bindString("note", note)
			.bindBool("busy", busy)
			.onAction("reset", () => { volume = 0.8; });

		var mounted = UI.mount(second.build(bindings), false);
		ILabel lbl = mounted.labels().get(0);
		ISlider sld = mounted.sliders().get(0);
		ITextField fld = mounted.textFields().get(0);
		IProgressIndicator prog = mounted.progressIndicators().get(0);

		if (lbl.text() != "Volume: 80%" || sld.value() != 0.8 || fld.text() != "Initial" || !prog.isRunning()) {
			mounted.close();
			return 4;
		}
		if (mounted.mountCount() != 1 || mounted.patchCount() != 0) {
			mounted.close();
			return 5;
		}

		volume = 0.35;
		note = "Patched";
		busy = false;
		if (lbl.text() != "Volume: 35%" || sld.value() != 0.35 || fld.text() != "Patched" || prog.isRunning()) {
			mounted.close();
			return 6;
		}
		if (mounted.mountCount() != 1 || mounted.patchCount() != 4) {
			mounted.close();
			return 7;
		}
		mounted.close();

		// Rewrite template file on disk -> cache auto-invalidates and reflects updated title.
		string tplV2 = "{\\"type\\":\\"window\\",\\"title\\":\\"TemplateMixerV2\\",\\"width\\":400,\\"height\\":240,\\"body\\":{\\"type\\":\\"label\\",\\"text\\":\\"Updated\\"}}";
		if (!FileSystem.writeAtomic(path, tplV2, 0o600)) { return 8; }
		UITemplate reloaded = cache.load(path);
		if (cache.parseCount() != 2 || reloaded.build(bindings).title() != "TemplateMixerV2") { return 9; }

		print("TEMPLATE_APPKIT_OK");
	} finally {
		FileSystem.removeRecursive(dir);
	}
	return 0;
}
"""
    _build_and_run_declarative_appkit(
        native_project,
        native_compile,
        source,
        expected_stdout="TEMPLATE_APPKIT_OK\n",
    )
