"""Tests for the wasm32-web (web-wasm32) target, WGSL backend, Emscripten link plan, and UI.Native.Web."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.abi import generated as generated_abi
from src.compiler.python.abi.hosted import HostedAbiRepository, TargetRepository
from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.compiler.python.frontend import sources as frontend_sources
from src.compiler.python.frontend.packages import (
    NativeLinkPlan,
    PackageManifestReader,
    PackageManifestValidator,
    PackageTarget,
)
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.runtime.link_plan.native_plan import (
    NativePlanBuilder,
    NativePlanError,
    NativePlanReader,
    TargetToolchain,
)
from tests.harness.toolchains import RUN_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.dom_host_fixtures import keep_host_services

REPO = Path(__file__).resolve().parents[3]
WEB_DIR = REPO / "src/stdlib/UI/Native/Web"
WGSL_PAYLOAD = re.compile(r"static const char (\w+)__wgsl\[\] = \{([0-9,\s]*)\};")


def _canonical_json(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"


def _write_fake_emscripten(bin_dir: Path, log_path: Path) -> None:
    """Create mock emcc and em++ executables that record invocations and emit stub objects/WASM."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = f"""#!{sys.executable}
import json
import pathlib
import sys

log = pathlib.Path({str(log_path)!r})
args = sys.argv[1:]
with log.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"tool": pathlib.Path(sys.argv[0]).name, "args": args}}) + "\\n")

if "-o" in args:
    output = pathlib.Path(args[args.index("-o") + 1])
    output.parent.mkdir(parents=True, exist_ok=True)
    if "-c" in args:
        output.write_bytes(b"\\x00asm\\x01\\x00\\x00\\x00")
    else:
        output.write_text("// stub emscripten js loader\\n", encoding="utf-8")
        output.with_suffix(".wasm").write_bytes(b"\\x00asm\\x01\\x00\\x00\\x00")
"""
    for name in ("emcc", "em++"):
        tool = bin_dir / name
        tool.write_text(script, encoding="utf-8")
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_wasm32_web_target_and_aliases_resolve_identically() -> None:
    targets = TargetRepository()
    canonical = targets.parse("web-wasm32")
    alias = targets.parse("wasm32-web")

    assert canonical == alias
    assert canonical.label == "web-wasm32"
    assert canonical.operating_system == "web"
    assert canonical.architecture == "wasm32"
    assert canonical.triple == "wasm32-unknown-emscripten"
    assert "wasm32-emscripten" in canonical.triple_aliases
    assert canonical.sizeof_pointer == 4
    assert canonical.sizeof_long == 4
    assert canonical.sizeof_wchar_t == 4
    assert canonical.sizeof_long_double == 16
    assert canonical.char_signed is True
    assert canonical.wchar_signed is True
    assert canonical.sysroot_kind == "emscripten"
    assert canonical.compiler_host is False
    assert canonical.objective_c is False
    assert canonical.frameworks is False

    assert generated_abi.TARGET_LABEL_ALIASES["wasm32-web"] == "web-wasm32"
    assert PackageTarget.parse("wasm32-web") == PackageTarget.parse("web-wasm32")
    assert Compiler.select_target("wasm32-web") == "web-wasm32"
    assert Compiler.select_target("web-wasm32") == "web-wasm32"


def test_selfhost_compiler_tracks_wasm32_web_alias_and_wgsl_default() -> None:
    tables_btrc = (REPO / "src/compiler/btrc/generated/hosted_abi/Tables.btrc").read_text(encoding="utf-8")
    packages_btrc = (REPO / "src/compiler/btrc/frontend/Packages.btrc").read_text(encoding="utf-8")
    shaders_btrc = (REPO / "src/compiler/btrc/ir/gpu/Shaders.btrc").read_text(encoding="utf-8")

    assert '"wasm32-web"' in tables_btrc
    assert '"web-wasm32"' in tables_btrc
    assert "labelAliases()" in tables_btrc
    assert "labelAliases()" in packages_btrc
    assert 'platform == "web"' in shaders_btrc
    assert '"wgsl"' in shaders_btrc


def test_hosted_abi_for_web_wasm32_excludes_process_spawn_and_keeps_posix_musl() -> None:
    abi = HostedAbiRepository()
    unavailable = abi.platform_unavailable("web-wasm32")["functions"]
    assert "regcomp" not in unavailable
    assert "pthread_mutex_init" not in unavailable
    assert "clock_gettime" not in unavailable
    assert "fork" in unavailable
    assert "vfork" in unavailable
    assert "execve" in unavailable
    assert "execvp" in unavailable


@pytest.mark.parametrize("target_flag", ["wasm32-web", "web-wasm32"])
def test_predefined_macros_and_pointer_width_for_wasm32_web(tmp_path: Path, target_flag: str) -> None:
    source = """
#if defined(__EMSCRIPTEN__) && defined(__wasm32__) && defined(__wasm__) && defined(BTRC_PLATFORM_WEB)
int platformTag() { return 3201; }
#else
int platformTag() { return 6400; }
#endif

#if __SIZEOF_POINTER__ == 4 && __SIZEOF_LONG__ == 4 && __SIZEOF_SIZE_T__ == 4
int pointerTag() { return 444; }
#else
int pointerTag() { return 888; }
#endif

int main() { return platformTag() + pointerTag(); }
"""
    source_path = tmp_path / "PlatformProbe.btrc"
    source_path.write_text(source, encoding="utf-8")

    compiler = Compiler()
    web_result = compiler.compile(source, str(source_path), CompilerOptions(target=target_flag))
    assert web_result.successful, web_result.diagnostics
    assert web_result.c_source is not None
    assert "3201" in web_result.c_source
    assert "444" in web_result.c_source
    assert "6400" not in web_result.c_source
    assert "888" not in web_result.c_source

    host_result = compiler.compile(source, str(source_path), CompilerOptions())
    assert host_result.successful, host_result.diagnostics
    assert host_result.c_source is not None
    assert "6400" in host_result.c_source
    assert "888" in host_result.c_source
    assert "3201" not in host_result.c_source


def test_cli_accepts_wasm32_web_and_web_wasm32_targets(tmp_path: Path) -> None:
    source = tmp_path / "HelloWeb.btrc"
    source.write_text(
        """
#if defined(__EMSCRIPTEN__) && defined(__wasm32__) && defined(BTRC_PLATFORM_WEB)
int answer() { return 77; }
#else
int answer() { return 11; }
#endif
int main() { return answer() == 77 ? 0 : 1; }
""",
        encoding="utf-8",
    )
    for flag in ("wasm32-web", "web-wasm32"):
        out_c = tmp_path / f"{flag}.c"
        completed = subprocess.run(
            [sys.executable, "-m", "src.compiler.python.main", "--target", flag, str(source), "-o", str(out_c)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        generated = out_c.read_text(encoding="utf-8")
        assert "77" in generated and "11" not in generated


def test_gpu_compute_auto_selects_wgsl_for_wasm32_web_and_validates_with_naga(tmp_path: Path) -> None:
    assert Compiler.select_gpu_target("auto", "wasm32-web") == "wgsl"
    assert Compiler.select_gpu_target("auto", "web-wasm32") == "wgsl"
    assert Compiler.select_gpu_target("wgsl", "wasm32-web") == "wgsl"

    source = """
@gpu(compute) void scaleValues(ElementIndex element, ReadBuffer<float> input, ReadWriteBuffer<float> output) {
	int i = element.index;
	output[i] = input[i] * 2.0f;
}

int main() {
	GPUComputeShader shader = scaleValues;
	return shader == scaleValues ? 0 : 1;
}
"""
    source_path = tmp_path / "WebCompute.btrc"
    source_path.write_text(source, encoding="utf-8")

    result = Compiler().compile(source, str(source_path), CompilerOptions(target="wasm32-web", gpu_target="auto"))
    assert result.successful, result.diagnostics
    assert result.c_source is not None
    assert "__msl[]" not in result.c_source
    assert "__spirv[]" not in result.c_source
    assert "__ptx[]" not in result.c_source

    matches = WGSL_PAYLOAD.findall(result.c_source)
    assert len(matches) == 1, f"expected one WGSL payload, got {len(matches)}"
    name, body = matches[0]
    values = [int(value) for value in body.replace("\n", " ").split(",") if value.strip()]
    assert values and values[-1] == 0
    wgsl = bytes(values[:-1]).decode("utf-8")
    assert "@compute" in wgsl
    assert "@workgroup_size" in wgsl
    assert "fn btrc_scaleValues" in wgsl

    naga = shutil.which("naga")
    if naga is not None:
        wgsl_path = tmp_path / f"{name}.wgsl"
        wgsl_path.write_text(wgsl, encoding="utf-8")
        validated = subprocess.run([naga, str(wgsl_path)], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
        assert validated.returncode == 0, f"naga rejected WGSL:\n{validated.stdout}{validated.stderr}\n{wgsl}"

    # Metal binary archives are disallowed on web targets.
    metallib_result = Compiler().compile(
        source, str(source_path), CompilerOptions(target="wasm32-web", gpu_metallib=True)
    )
    assert not metallib_result.successful
    assert metallib_result.failure is not None
    assert "--gpu-metallib" in metallib_result.failure.message


def test_emscripten_toolchain_missing_emcc_raises_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for env_key in ("EMSDK", "EM_CONFIG"):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setenv("PATH", "")

    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(_canonical_json(NativeLinkPlan.empty(PackageTarget.parse("wasm32-web")).as_dict()))

    with pytest.raises(NativePlanError, match=r"no toolchain for web-wasm32: emcc is not on PATH"):
        NativePlanBuilder().build(plan_path=plan_path, generated_c=primary, output=tmp_path / "app.js")


def test_emscripten_toolchain_mocked_build_and_webgpu_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_emcc = shutil.which("emcc")
    real_node = shutil.which("node")
    bin_dir = tmp_path / "embin"
    log_path = tmp_path / "emcc.log"
    _write_fake_emscripten(bin_dir, log_path)
    environment = {"PATH": str(bin_dir)}

    row = TargetRepository().parse("wasm32-web")
    toolchain = TargetToolchain(row, environment=environment)
    assert toolchain.host is False
    assert toolchain.drivers == {"cc": [str(bin_dir / "emcc")], "cxx": [str(bin_dir / "em++")]}
    assert toolchain.runtime_libraries() == ["-lm"]
    assert toolchain.link_arguments(gpu_linked=False) == ["-sWASM=1", "-sALLOW_MEMORY_GROWTH=1"]
    # Emscripten 5 has no -sUSE_WEBGPU: Library.GPU binds navigator.gpu itself and waits through Asyncify.
    assert toolchain.link_arguments(gpu_linked=True) == [
        "-sWASM=1",
        "-sALLOW_MEMORY_GROWTH=1",
        "-sASYNCIFY",
        "-sASYNCIFY_STACK_SIZE=262144",
    ]

    # Non-GPU link plan build publishes both .js and .wasm sidecar without -sASYNCIFY.
    pkg_root = tmp_path / "pkg"
    pkg_root.mkdir()
    unit_c = pkg_root / "helper.c"
    unit_c.write_text("int btrc_web_helper(void) { return 7; }\n", encoding="utf-8")
    primary_c = tmp_path / "main.c"
    primary_c.write_text("int btrc_web_helper(void); int main(void) { return btrc_web_helper() - 7; }\n")

    plan_dict = NativeLinkPlan.empty(PackageTarget.parse("wasm32-web")).as_dict()
    plan_dict["packages"] = [{"dependencies": {}, "name": "app", "root": str(pkg_root)}]
    plan_dict["units"] = [
        {"language": "c", "package": "app", "path": str(unit_c), "standard": "c11"},
    ]
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(_canonical_json(plan_dict), encoding="utf-8")

    with monkeypatch.context() as scoped:
        for env_key in ("EMSDK", "EM_CONFIG"):
            scoped.delenv(env_key, raising=False)
        scoped.setenv("PATH", str(bin_dir))
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        output_js = out_dir / "app.js"
        builder = NativePlanBuilder()
        report = builder.build(plan_path=plan_path, generated_c=primary_c, output=output_js)
        assert report.target == "web-wasm32"
        assert output_js.is_file()
        assert output_js.with_suffix(".wasm").is_file()
        assert "-sWASM=1" in report.link_command
        assert "-sALLOW_MEMORY_GROWTH=1" in report.link_command
        assert "-sUSE_WEBGPU=1" not in report.link_command
        assert "-sASYNCIFY" not in report.link_command
        assert "-lm" in report.link_command
        assert "-pthread" not in report.link_command

        # Shared module build uses Emscripten's -sSIDE_MODULE=1 flag.
        shared_out = out_dir / "app_side.wasm"
        shared_report = builder.build_library(
            plan_path=plan_path, generated_c=primary_c, output=shared_out, shared=True
        )
        assert "-sSIDE_MODULE=1" in shared_report.link_command

        # GPU-linked plan automatically adds -sASYNCIFY and never the removed -sUSE_WEBGPU=1.
        gpu_pkg = tmp_path / "gpu_pkg"
        gpu_pkg.mkdir()
        gpu_unit = gpu_pkg / "WebGPUCanvas.c"
        gpu_unit.write_text("int btrc_webgpu_stub(void) { return 1; }\n", encoding="utf-8")
        gpu_plan = NativeLinkPlan.empty(PackageTarget.parse("wasm32-web")).as_dict()
        gpu_plan["packages"] = [{"dependencies": {}, "name": "btrc_stdlib_gpu", "root": str(gpu_pkg)}]
        gpu_plan["units"] = [{"language": "c", "package": "btrc_stdlib_gpu", "path": str(gpu_unit), "standard": "c11"}]
        gpu_plan_path = tmp_path / "gpu_plan.json"
        gpu_plan_path.write_text(_canonical_json(gpu_plan), encoding="utf-8")

        gpu_out = tmp_path / "out/gpu_app.js"
        gpu_report = builder.build(plan_path=gpu_plan_path, generated_c=primary_c, output=gpu_out)
        assert "-sASYNCIFY" in gpu_report.link_command
        assert "-sUSE_WEBGPU=1" not in gpu_report.link_command
        assert gpu_out.is_file() and gpu_out.with_suffix(".wasm").is_file()

    # pkg-config is refused for web-wasm32.
    pkg_cfg_plan = NativeLinkPlan.empty(PackageTarget.parse("wasm32-web")).as_dict()
    pkg_cfg_plan["packages"] = [{"dependencies": {}, "name": "app", "root": str(pkg_root)}]
    pkg_cfg_plan["pkg-config"] = [{"name": "zlib", "package": "app"}]
    pkg_cfg_path = tmp_path / "pkgcfg.json"
    pkg_cfg_path.write_text(_canonical_json(pkg_cfg_plan), encoding="utf-8")
    with pytest.raises(NativePlanError, match="pkg-config is unavailable for web-wasm32"):
        NativePlanReader().read(pkg_cfg_path)

    # When a real emcc + node toolchain is installed on PATH, also verify live WASM execution.
    if real_emcc and real_node:
        real_source = tmp_path / "LiveWasm.btrc"
        real_source.write_text('int main() { print("PASS_WASM32_WEB"); return 0; }\n', encoding="utf-8")
        compiled = Compiler().compile(
            real_source.read_text(encoding="utf-8"),
            str(real_source),
            CompilerOptions(target="wasm32-web"),
        )
        assert compiled.successful, compiled.diagnostics
        real_c = tmp_path / "live.c"
        real_c.write_text(compiled.c_source, encoding="utf-8")
        real_plan = tmp_path / "live.plan.json"
        real_plan.write_text(_canonical_json(compiled.native_plan.as_dict()), encoding="utf-8")
        live_js = tmp_path / "live.js"
        NativePlanBuilder().build(plan_path=real_plan, generated_c=real_c, output=live_js)
        executed = subprocess.run(["node", str(live_js)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
        assert executed.returncode == 0, executed.stdout + executed.stderr
        assert "PASS_WASM32_WEB" in executed.stdout


def test_ui_native_web_manifest_and_sources_are_clean_and_isolated() -> None:
    ui_root = REPO / "src/stdlib/UI/Native"
    manifest, _ = PackageManifestReader().read_document(str(ui_root / "btrc.toml"))
    validator = PackageManifestValidator()
    target = PackageTarget.parse("wasm32-web")

    matched_providers = {
        Path(p.module).name: Path(p.implementation).relative_to(ui_root).as_posix()
        for p in validator.providers(manifest, str(ui_root / "btrc.toml"))
        if not p.operating_systems or target.operating_system in p.operating_systems
    }
    assert matched_providers == {
        "AccessibilityBridge.btrc": "Web/WebAccessibilityProvider.btrc",
        "MaterialView.btrc": "Web/WebMaterialView.btrc",
        "Native.btrc": "Web/WebApplication.btrc",
        "TextInputBridge.btrc": "Web/WebTextInputProvider.btrc",
        "WebView.btrc": "Web/WebView.btrc",
        "SharedFrameView.btrc": "Web/WebSharedFrameView.btrc",
        "Canvas2DView.btrc": "Web/WebCanvas2DView.btrc",
    }

    matched_bindings = {
        Path(b.module).relative_to(ui_root).as_posix(): Path(b.header).relative_to(ui_root).as_posix()
        for b in validator.bindings(manifest, str(ui_root), "btrc_stdlib_ui_native", str(ui_root / "btrc.toml"))
        if not b.operating_systems or target.operating_system in b.operating_systems
    }
    assert matched_bindings == {
        "UIWatchdog.btrc": "UIThreadIdentity.h",
        "Web/WebAccessibility.btrc": "Web/WebAccessibility.h",
        "Web/WebApplication.btrc": "Web/WebDom.h",
        "Web/WebCanvas2DView.btrc": "Web/WebDomCanvas2D.h",
        "Web/WebGPUCanvas.btrc": "Web/WebDom.h",
        "Web/WebMaterialView.btrc": "Web/WebDomMaterial.h",
        "Web/WebSharedFrameView.btrc": "Web/WebDomFrame.h",
        "Web/WebView.btrc": "Web/WebDom.h",
        "Web/WebWindow.btrc": "Web/WebDom.h",
    }

    matched_native = [
        (d.kind, Path(d.value).relative_to(ui_root).as_posix())
        for d in validator.native(manifest, str(ui_root), "btrc_stdlib_ui_native", str(ui_root / "btrc.toml"))
        if not d.operating_systems or target.operating_system in d.operating_systems
    ]
    assert matched_native == [
        ("source", "Canvas2DList.c"),
        *(("source", path.relative_to(ui_root).as_posix()) for path in sorted(WEB_DIR.glob("*.c"))),
    ]

    # Every Web/*.btrc module parses cleanly and starts with a //! module doc comment.
    btrc_files = sorted(WEB_DIR.glob("*.btrc"))
    assert [path.name for path in btrc_files] == [
        "WebAccessibility.btrc",
        "WebAccessibilityProvider.btrc",
        "WebApplication.btrc",
        "WebCanvas2DView.btrc",
        "WebGPUCanvas.btrc",
        "WebMaterialView.btrc",
        "WebSharedFrameView.btrc",
        "WebTextInputProvider.btrc",
        "WebView.btrc",
        "WebWindow.btrc",
    ]
    for btrc_path in btrc_files:
        text = btrc_path.read_text(encoding="utf-8")
        assert text.startswith("//! "), f"{btrc_path.name} must begin with a //! doc comment"
        tokens = Lexer(text, str(btrc_path)).tokenize()
        program = Parser(tokens).parse()
        if btrc_path.name == "WebAccessibility.btrc":
            # This module exposes the ARIA mirror and text input through its C header.
            binding = next(row for row in manifest["native"]["bindings"] if row["module"] == "Web.WebAccessibility")
            assert {"btrcWebAccessibilityOpen", "btrcWebAccessibilityClose"} <= set(binding["symbols"])
            assert not program.declarations
        else:
            assert program.declarations, f"{btrc_path.name} parsed no declarations"


def test_web_dom_c11_compiles_strictly_and_passes_runtime_contract(tmp_path: Path) -> None:
    cc = shutil.which("clang") or shutil.which("cc")
    assert cc is not None, "C11 compiler required for WebDom.c verification"

    driver_c = tmp_path / "web_dom_driver.c"
    driver_c.write_text(
        """
#include <assert.h>
#include <string.h>
#include "WebDom.h"

int main(void) {
    assert(btrcWebDomInit());
    assert(btrcWebDomIsInitialized());
    assert(btrcWebDomViewportWidth() > 0.0);
    assert(btrcWebDomViewportHeight() > 0.0);
    assert(btrcWebDomDevicePixelRatio() >= 1.0);

    btrcWebDomSetDocumentTitle("BTRC Web Demo");
    assert(strcmp(btrcWebDomDocumentTitle(), "BTRC Web Demo") == 0);

    int win = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_WINDOW, "BTRC Web Demo");
    int row = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_CONTAINER, "");
    int btn = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_BUTTON, "Run");
    int lbl = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_LABEL, "Ready");
    int inp = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_TEXT_INPUT, "hello");
    int canvas = btrcWebDomCanvasCreate(640.0, 360.0, true);
    assert(win > 0 && row > 0 && btn > 0 && lbl > 0 && inp > 0 && canvas > 0);
    assert(btrcWebDomElementExists(canvas));

    btrcWebDomElementMountRoot(win, true);
    btrcWebDomElementAppendChild(win, row);
    btrcWebDomElementAppendChild(row, btn);
    btrcWebDomElementAppendChild(row, lbl);
    btrcWebDomElementInsertBefore(row, inp, 1);
    btrcWebDomElementAppendChild(row, canvas);
    assert(btrcWebDomElementChildCount(row) == 4);

    btrcWebDomElementSetRect(btn, 4.0, 8.0, 120.0, 32.0);
    btrcWebDomElementSetText(btn, "Launch");
    assert(strcmp(btrcWebDomElementText(btn), "Launch") == 0);
    btrcWebDomElementSetCursor(btn, BTRC_WEB_DOM_CURSOR_POINTER);
    btrcWebDomElementSetFlexLayout(row, false, 8.0, 1);
    btrcWebDomElementSetPadding(row, 4.0, 4.0, 4.0, 4.0);

    const char* selector = btrcWebDomCanvasSelector(canvas);
    assert(strncmp(selector, "#btrc-gpu-canvas-", 17) == 0);
    assert(btrcWebDomCanvasConfigureWebGPU(canvas, 1280, 720, false));
    assert(btrcWebDomCanvasIsWebGPUReady(canvas));
    assert(btrcWebDomCanvasPixelWidth(canvas) == 1280);
    assert(btrcWebDomCanvasPixelHeight(canvas) == 720);
    assert(!btrcWebDomCanvasSupportsHDR(canvas));

    assert(btrcWebDomClipboardWrite("copied-from-btrc"));
    assert(strcmp(btrcWebDomClipboardRead(), "copied-from-btrc") == 0);
    btrcWebDomAlert("Notice", "Browser alert");
    assert(btrcWebDomConfirm("Proceed", "Continue?") == 0);

    assert(btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_CLICK, btn, 12.0, 16.0, 0.0, 0.0, 0, 0, BTRC_WEB_DOM_MOD_SHIFT, 0.0, 0, ""));
    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_CLICK);
    assert(btrcWebDomEventTarget() == btn);
    assert(btrcWebDomEventModifiers() == BTRC_WEB_DOM_MOD_SHIFT);
    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_NONE);

    btrcWebDomElementRemoveChild(row, inp);
    assert(btrcWebDomElementChildCount(row) == 3);
    btrcWebDomElementDestroy(inp);
    assert(!btrcWebDomElementExists(inp));

    btrcWebDomRequestQuit();
    assert(btrcWebDomQuitRequested());
    btrcWebDomShutdown();
    assert(!btrcWebDomIsInitialized());
    return 0;
}
""",
        encoding="utf-8",
    )

    binary = tmp_path / "web_dom_driver"
    compiled = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-I",
            str(WEB_DIR),
            str(WEB_DIR / "WebDom.c"),
            str(driver_c),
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


def test_ui_native_web_btrc_provider_typechecks_links_and_runs_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Type-check, lower to C11, link against WebDom.c, and run the UI.Native.Web provider end-to-end."""
    os.symlink(REPO / "src/runtime", tmp_path / "runtime")
    stdlib = tmp_path / "stdlib"
    shutil.copytree(REPO / "src/stdlib", stdlib)
    ui_native = stdlib / "UI/Native"

    # Relocate Web/ -> DomHost/ inside the temporary overlay so the host compiler can exercise every
    # UI.Native.Web .btrc module and WebDom.c end-to-end without relaxing real manifest OS isolation.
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

    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))

    main_source = """
import Library.UI.Native;
import Library.UI.Native.IButton;
import Library.UI.Native.ILabel;
import Library.UI.Native.IView;
import Library.UI.Native.WebView;
import Library.UI.Native.IWebView;
import Library.Media.Image;
import Library.Core.Bytes;
import Library.Core.Collections.Map;

int main() {
	GUI.setAppName("BrowserStudio");
	GUI.initialize(16);
	var window = GUI.createWindow("Browser App", 800.0, 600.0);
	var sheet = GUI.createWindow("Sheet", 300.0, 200.0);
	var panel = GUI.createPanel(RGBA(24, 24, 28), 6.0);
	panel.setBorder(RGBA(120, 140, 180), 1.5);
	panel.setAccessibilityLabel("Root panel");
	panel.setToolTip("Panel tip");
	panel.setCursor(VIEW_CURSOR_OPEN_HAND);
	panel.setCursor(VIEW_CURSOR_CLOSED_HAND);
	panel.setCursor(VIEW_CURSOR_RESIZE_NWSE);
	panel.setCursor(VIEW_CURSOR_RESIZE_NESW);
	var row = GUI.createRow(8.0);
	var button = GUI.createButton("Click");
	button.setRole(BUTTON_ROLE_PRIMARY);
	button.setSystemSymbol("terminal");
	button.setAccessibilityLabel("Open terminal");
	var label = GUI.createLabel("Hello");
	label.setMonospacedDigits(true);
	label.setTextColor(RGBA(240, 200, 80));
	label.setAlignment(TEXT_ALIGN_TRAILING);
	label.setToolTip("Readout");
	var field = GUI.createTextField("init", "placeholder");
	field.setToolTip("Search");
	field.setAccessibilityLabel("Search box");
	field.focus();
	var canvas = GUI.createGPUView(false);
	var slider = GUI.createSlider(0.0, 1.0, 4);
	slider.setValue(0.5);
	slider.setDefaultValue(0.25);
	var select = GUI.createSelect();
	select.setItems(["One", "Two"], 1);
	select.setToolTip("Choice");
	var scroll = GUI.createScrollView();
	scroll.setScrollBarsVisible(false, true);
	scroll.setAutoHideScrollBars(false);
	scroll.flashScrollBars();
	var web = WebView.create();
	Map<string, Bytes> files = {};
	files.put("index.html", Bytes.fromString("<h1>Hi</h1>"));
	web.load(WebBundle.fromFiles(files), "index.html");
	row.attach(button);
	row.attach(label);
	row.attach(field);
	row.attach(canvas);
	row.attach(slider);
	row.attach(select);
	row.attach(scroll);
	row.attach(web);
	panel.attach(row);
	window.attachRoot(panel);
	window.show();
	sheet.presentSheet(window);
	bool sheetShown = sheet.isVisible();
	sheet.hide();
	bool ready = canvas.poll();
	string chosen = select.selectedTitle();
	double sliderVal = slider.value();
	bool ok = ready && sheetShown && chosen == "Two" && sliderVal == 0.5
		&& slider.hasDefaultValue() && slider.defaultValue() == 0.25
		&& button.role() == BUTTON_ROLE_PRIMARY
		&& button.accessibilityLabel() == "Open terminal"
		&& field.toolTip() == "Search" && select.toolTip() == "Choice";
	GUI.close();
	return ok ? 0 : 1;
}
"""
    main_btrc = tmp_path / "Main.btrc"
    main_btrc.write_text(main_source, encoding="utf-8")

    result = Compiler().compile(
        main_source,
        str(main_btrc),
        CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None and result.native_plan is not None

    c_path = tmp_path / "main.c"
    plan_path = tmp_path / "plan.json"
    c_path.write_text(result.c_source, encoding="utf-8")
    plan_path.write_text(_canonical_json(result.native_plan.as_dict()), encoding="utf-8")

    exe = tmp_path / "web_ui_host_test"
    NativePlanBuilder().build(plan_path=plan_path, generated_c=c_path, output=exe)
    executed = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert executed.returncode == 0, executed.stdout + executed.stderr
