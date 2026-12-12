"""Dual-compiler parity, module graph, reactive template and cache proofs for Library.UI.Declarative."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.python.native_import_fixtures import apple_environment

REPOSITORY = Path(__file__).resolve().parents[3]
DECLARATIVE_DIR = REPOSITORY / "src" / "stdlib" / "UI" / "Declarative"
# Dependency order: a module imports only modules listed before it.
MODULES = (
    "UIPresentation",
    "AdaptiveLayout",
    "UIBindings",
    "UINode",
    "AdaptivePresets",
    "UIWindow",
    "UI",
    "UIPrefab",
    "ThemedPrefabHost",
    "UIPrefabRegistry",
    "UITOMLTemplate",
    "UITemplate",
    "TOMLPrefab",
)
IMPORT_RE = re.compile(r"^import Library\.UI\.Declarative\.(\w+);$", re.MULTILINE)


def _reference(
    source: Path,
    output: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            *extra_args,
            "-o",
            str(output),
        ],
        cwd=REPOSITORY,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=180,
    )


def _selfhost(
    compiler: Path,
    source: Path,
    output: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(compiler), str(source), *extra_args, "-o", str(output)],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_HOME": str(REPOSITORY / "src")},
        capture_output=True,
        text=True,
        timeout=180,
    )


def _build_and_run_plan(
    plan_path: Path,
    c_path: Path,
    exe_path: Path,
    *,
    sanitize: bool = False,
) -> str:
    env = apple_environment() if sys.platform == "darwin" else dict(os.environ)
    cc = "/usr/bin/clang" if sys.platform == "darwin" else HOST_C_COMPILERS[0]
    cxx = "/usr/bin/clang++" if sys.platform == "darwin" else None

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++", "gcc", "g++", "cc", "c++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run([command[0], *flags, *command[1:]], env=env, **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan_path,
        generated_c=c_path,
        output=exe_path,
        cc=cc,
        cxx=cxx,
    )
    run = subprocess.run([str(exe_path)], env=env, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, f"program exited {run.returncode}:\nstdout={run.stdout}\nstderr={run.stderr}"
    return run.stdout


def _assert_dual_transpile_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    *,
    extra_args: tuple[str, ...] = (),
    emit_plan: bool = False,
) -> tuple[Path, Path, Path | None, Path | None]:
    source = tmp_path / "Case.btrc"
    source.write_text(source_text, encoding="utf-8")
    ref_c = tmp_path / "Ref.c"
    self_c = tmp_path / "Self.c"
    ref_plan = tmp_path / "Ref.link.json" if emit_plan else None
    self_plan = tmp_path / "Self.link.json" if emit_plan else None
    ref_extra = (*extra_args, "--emit-link-plan", str(ref_plan)) if ref_plan is not None else extra_args
    self_extra = (*extra_args, "--emit-link-plan", str(self_plan)) if self_plan is not None else extra_args
    ref = _reference(source, ref_c, extra_args=ref_extra)
    selfhost = _selfhost(semantic_btrcc, source, self_c, extra_args=self_extra)
    assert ref.returncode == 0, f"reference compiler failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted compiler failed:\n{selfhost.stderr}"
    assert ref_c.read_text(encoding="utf-8") == self_c.read_text(encoding="utf-8"), (
        "reference and self-hosted C output diverged"
    )
    return ref_c, self_c, ref_plan, self_plan


def test_declarative_module_graph_hygiene_and_facade() -> None:
    """Library.UI.Declarative is pure BTRC, acyclic, and re-exported by its facade."""
    layer = {module: index for index, module in enumerate(MODULES)}
    for source in sorted(DECLARATIVE_DIR.glob("*.btrc")):
        text = source.read_text(encoding="utf-8")
        assert "#include" not in text, f"raw #include in {source.name}"
        assert "extern " not in text, f"raw extern in {source.name}"
    for module in MODULES:
        imports = set(IMPORT_RE.findall((DECLARATIVE_DIR / f"{module}.btrc").read_text(encoding="utf-8")))
        for dependency in imports:
            assert layer[dependency] < layer[module], f"{module} imports {dependency}"
    facade_lines = [
        line
        for line in (DECLARATIVE_DIR / "Declarative.btrc").read_text(encoding="utf-8").splitlines()
        if line.startswith(("import", "class", "enum", "interface"))
    ]
    assert facade_lines == [f"import Library.UI.Declarative.{module};" for module in sorted(MODULES)]


def test_readme_mixer_and_full_widget_api_dual_compiler_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    """Mixer API, all retained widgets, UI.when, UI.forEach and UI.run compile byte-identically under --stdlib-strict."""
    source = """
import Library.Media.Image.Pixels;
import Library.UI.Declarative;
import Library.UI.Native;

@state double volume = 0.8;

void runMixerExample() {
	UI.run(UI.window("Mixer", 360, 180).dark().body(
		UI.column([
			UI.label(() => f"Volume: {(int)(volume * 100)}%").font(20, bold=true),
			UI.slider(0.0, 1.0, value=volume),
			UI.button("Reset", onClick=() => { volume = 0.8; }),
		], gap=12, pad=20)
	));
}

int main() {
	@state double localVolume = 0.8;
	@state string query = "hello";
	@state bool busy = true;
	@state bool showDetails = false;
	@state int quality = 1;
	@state Vector<string> tags = ["Alpha", "Beta"];

	var mixerSpec = UI.window("Mixer", 360, 180).dark().minSize(240, 140).onClose(() => { localVolume = 0.0; }).body(
		UI.column(gap=12, pad=20, children=[
			UI.label(() => f"Volume: {(int)(localVolume * 100)}%").font(20, bold=true).align(TEXT_ALIGN_CENTER),
			UI.slider(0.0, 1.0, value=localVolume, step=0.05).accent(RGBA(64, 156, 255)).track(RGBA(48, 48, 54)),
			UI.button("Reset", onClick=() => { localVolume = 0.8; }).primary().enabled(() => localVolume != 0.8),
			UI.row([
				UI.textField(query, placeholder="Filter").borderless().align(TEXT_ALIGN_LEADING),
				UI.progress(() => busy).color(RGBA(80, 200, 120)),
				UI.select(["Low", "Medium", "High"], selected=quality),
			], gap=8, pad=4),
			UI.panel(UI.text("Card").secondary(), fill=RGBA(28, 30, 36), cornerRadius=8, pad=10).border(RGBA(70, 76, 88), 1.0),
			UI.scrollView(UI.spacer(120, 40), contentWidth=120, contentHeight=240).autoHideScrollBars(true),
			UI.imageView(image=Image(4, 4)),
			UI.when(() => showDetails, UI.text("Extra details").id("details")),
			UI.forEach(tags, (tag, i) => UI.text(f"{i}:{tag}"), gap=4),
		])
	);
	if (mixerSpec.title() != "Mixer" || mixerSpec.width() != 360.0 || mixerSpec.height() != 180.0 || !mixerSpec.isDark()) {
		return 1;
	}
	return 0;
}
"""
    _assert_dual_transpile_parity(semantic_btrcc, tmp_path, source, extra_args=("--stdlib-strict",))


def test_ui_template_parse_reactive_interpolation_and_errors_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    """UITemplate parses all widget kinds, evaluates reactive {name} bindings in ReactiveScope and rejects bad JSON."""
    source = """
import Library.Core.Reactive.StateCell;
import Library.UI.Declarative.UITemplate;
import Library.UI.Declarative.UIBindings;
import Library.UI.Declarative.UIWindow;

class CountingObserver implements IReactiveObserver {
	public int hits = 0;
	public CountingObserver() {}
	public void onStateChanged() { self.hits++; }
}

int main() {
	@state double volume = 0.8;
	@state string user = "Alex";
	@state bool busy = true;
	@state int choice = 2;

	var bindings = UITemplateBindings()
		.bindDouble("volume", volume)
		.bindString("user", user)
		.bindBool("busy", busy)
		.bindInt("choice", choice)
		.onAction("reset", () => {
			volume = 0.5;
		});

	string json = "{\\"type\\":\\"window\\",\\"title\\":\\"Mixer\\",\\"width\\":360,\\"height\\":180,\\"dark\\":true,\\"minWidth\\":280,\\"minHeight\\":140,\\"body\\":{\\"type\\":\\"column\\",\\"gap\\":12,\\"pad\\":20,\\"children\\":[{\\"type\\":\\"label\\",\\"text\\":\\"Volume: {volume:%} ({user}, {choice}, {busy})\\",\\"fontSize\\":20,\\"bold\\":true,\\"color\\":\\"#ff8800\\"},{\\"type\\":\\"slider\\",\\"min\\":0,\\"max\\":1,\\"bind\\":\\"volume\\",\\"accent\\":[64,156,255]},{\\"type\\":\\"textField\\",\\"bind\\":\\"user\\",\\"placeholder\\":\\"Name\\",\\"borderless\\":true,\\"align\\":\\"center\\"},{\\"type\\":\\"progress\\",\\"bind\\":\\"busy\\",\\"color\\":\\"#33cc66ff\\"},{\\"type\\":\\"select\\",\\"items\\":[\\"A\\",\\"B\\",\\"C\\"],\\"bind\\":\\"choice\\"},{\\"type\\":\\"panel\\",\\"fill\\":\\"#1c1e24\\",\\"cornerRadius\\":8,\\"pad\\":6,\\"children\\":[{\\"type\\":\\"spacer\\",\\"width\\":10,\\"height\\":10}]},{\\"type\\":\\"button\\",\\"title\\":\\"Reset\\",\\"primary\\":true,\\"onClick\\":\\"reset\\"}]}}";

	UITemplate tpl = UITemplate.parse(json);
	if (!tpl.isWindow()) { return 1; }
	UIWindowSpec spec = tpl.buildWindow(bindings);
	if (spec.title() != "Mixer" || !spec.isDark() || spec.width() != 360.0 || spec.minWidth() != 280.0) { return 2; }

	// Verify pre-parsed template text segments track @state cells inside ReactiveScope.
	UITemplateNode? body = tpl.root().child;
	if (body == null || body.children.length != 7) { return 3; }
	UITemplateNode lbl = body.children.get(0);
	if (!lbl.hasTextBindings) { return 4; }

	var provider = UITemplateTextProvider(lbl.textSegments, bindings);
	var obs = CountingObserver();
	int obsId = ReactiveScope.nextObserverId();
	ReactiveScope.pushWithId(obsId, obs);
	string before = provider.get();
	ReactiveScope.pop();
	if (before != "Volume: 80% (Alex, 2, true)") { return 5; }

	volume = 0.25;
	user = "Sam";
	busy = false;
	choice = 0;
	if (obs.hits != 4) { return 6; }
	string after = provider.get();
	if (after != "Volume: 25% (Sam, 0, false)") { return 7; }

	// Action lookup invokes bound lambda.
	IUIAction? act = bindings.action("reset");
	if (act == null) { return 8; }
	act.invoke();
	if (volume != 0.5) { return 9; }

	// Inverted boolean provider tracks cell negation.
	var neg = UITemplateBoolCellProvider(busy, true);
	if (!neg.get()) { return 10; }

	// Malformed JSON and unknown node types throw cleanly.
	bool badJsonThrew = false;
	try { UITemplate.parse("{not json"); } catch (string err) { badJsonThrew = !err.isEmpty(); }
	bool badTypeThrew = false;
	try { UITemplate.parse("{\\"type\\":\\"unknownWidget\\"}"); } catch (string err) { badTypeThrew = !err.isEmpty(); }
	bool nonWindowThrew = false;
	try {
		UITemplate.parse("{\\"type\\":\\"label\\",\\"text\\":\\"Hi\\"}").buildWindow(bindings);
	} catch (string err) {
		nonWindowThrew = !err.isEmpty();
	}
	if (!badJsonThrew || !badTypeThrew || !nonWindowThrew) { return 11; }

	print(f"{before}|{after}|hits={obs.hits}");
	return 0;
}
"""
    ref_c, self_c, ref_plan, self_plan = _assert_dual_transpile_parity(
        semantic_btrcc,
        tmp_path,
        source,
        emit_plan=True,
    )
    assert ref_plan is not None and self_plan is not None
    expected = "Volume: 80% (Alex, 2, true)|Volume: 25% (Sam, 0, false)|hits=5\n"
    assert _build_and_run_plan(ref_plan, ref_c, tmp_path / "ref_bin", sanitize=False) == expected
    assert _build_and_run_plan(self_plan, self_c, tmp_path / "self_bin", sanitize=True) == expected


def test_ui_template_cache_hits_auto_invalidation_and_clear_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    """UITemplateCache caches by file snapshot/mtimeNs, invalidates on disk updates and clears cleanly (plain + ASan/UBSan)."""
    source = """
import Library.System.FileSystem;
import Library.UI.Declarative.UITemplate;

int main() {
	string dir = FileSystem.tempDir("btrc-ui-tpl-cache-");
	if (dir.isEmpty()) { return 1; }
	string path = PathTools.join(dir, "mixer.json");
	try {
		if (!FileSystem.writeAtomic(path, "{\\"type\\":\\"label\\",\\"text\\":\\"Version 1\\"}", 0o600)) { return 2; }
		var cache = UITemplateCache();
		UITemplate t1 = cache.load(path);
		if (t1.root().text != "Version 1") { return 3; }
		if (cache.parseCount() != 1 || cache.missCount() != 1 || cache.hitCount() != 0 || cache.size() != 1) { return 4; }

		// Repeated loads hit the cache with zero reparsing.
		UITemplate t2 = cache.load(path);
		UITemplate t3 = cache.load(path);
		if (t2.root().text != "Version 1" || t3.root().text != "Version 1") { return 5; }
		if (cache.parseCount() != 1 || cache.hitCount() != 2) { return 6; }

		// Updating the file on disk automatically invalidates the cache entry.
		if (!FileSystem.writeAtomic(path, "{\\"type\\":\\"label\\",\\"text\\":\\"Version 2 (updated)\\"}", 0o600)) { return 7; }
		UITemplate t4 = cache.load(path);
		if (t4.root().text != "Version 2 (updated)") { return 8; }
		if (cache.parseCount() != 2 || cache.missCount() != 2 || cache.hitCount() != 2) { return 9; }

		// Explicit invalidate forces a reparse on next load.
		cache.invalidate(path);
		if (cache.contains(path)) { return 10; }
		UITemplate t5 = cache.load(path);
		if (t5.root().text != "Version 2 (updated)" || cache.parseCount() != 3) { return 11; }

		// Clear empties the cache; missing file throws.
		cache.clear();
		if (cache.size() != 0) { return 12; }
		bool missingThrew = false;
		try { cache.load(PathTools.join(dir, "missing.json")); } catch (string err) { missingThrew = !err.isEmpty(); }
		if (!missingThrew) { return 13; }
		print(f"parses={cache.parseCount()},hits={cache.hitCount()}");
	} finally {
		FileSystem.removeRecursive(dir);
	}
	return 0;
}
"""
    ref_c, self_c, ref_plan, self_plan = _assert_dual_transpile_parity(
        semantic_btrcc,
        tmp_path,
        source,
        emit_plan=True,
    )
    assert ref_plan is not None and self_plan is not None
    assert _build_and_run_plan(ref_plan, ref_c, tmp_path / "ref_cache_plain", sanitize=False) == "parses=3,hits=2\n"
    assert _build_and_run_plan(self_plan, self_c, tmp_path / "self_cache_asan", sanitize=True) == "parses=3,hits=2\n"
