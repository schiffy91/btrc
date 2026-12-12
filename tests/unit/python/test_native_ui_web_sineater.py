"""Comprehensive Sin-Eater tests for Library.UI.Native.Web and web-wasm32 Asyncify link planning."""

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

from src.compiler.python.abi.hosted import TargetRepository
from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.compiler.python.frontend import sources as frontend_sources
from src.compiler.python.frontend.packages import NativeLinkPlan, PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder, TargetToolchain
from tests.harness.toolchains import RUN_TIMEOUT, TOOL_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
WEB_DIR = REPO / "src/stdlib/UI/Native/Web"


def _canonical_json(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"


def _write_fake_emscripten(bin_dir: Path, log_path: Path) -> None:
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


def test_native_plan_wires_asyncify_for_web_dom_and_skips_side_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "embin"
    log_path = tmp_path / "emcc.log"
    _write_fake_emscripten(bin_dir, log_path)
    environment = {"PATH": str(bin_dir)}

    row = TargetRepository().parse("web-wasm32")
    toolchain = TargetToolchain(row, environment=environment)
    assert toolchain.link_arguments(gpu_linked=False, asyncify=False) == ["-sWASM=1", "-sALLOW_MEMORY_GROWTH=1"]
    assert toolchain.link_arguments(gpu_linked=False, asyncify=True) == [
        "-sWASM=1",
        "-sALLOW_MEMORY_GROWTH=1",
        "-sASYNCIFY",
        "-sASYNCIFY_STACK_SIZE=262144",
    ]
    assert toolchain.link_arguments(gpu_linked=True, asyncify=True) == [
        "-sWASM=1",
        "-sALLOW_MEMORY_GROWTH=1",
        "-sASYNCIFY",
        "-sASYNCIFY_STACK_SIZE=262144",
    ]
    assert toolchain.link_arguments(gpu_linked=True, asyncify=False) == [
        "-sWASM=1",
        "-sALLOW_MEMORY_GROWTH=1",
        "-sASYNCIFY",
        "-sASYNCIFY_STACK_SIZE=262144",
    ]

    pkg_root = tmp_path / "ui_pkg"
    pkg_root.mkdir()
    webdom_unit = pkg_root / "WebDom.c"
    webdom_unit.write_text("int btrc_web_dom_stub(void) { return 1; }\n", encoding="utf-8")
    gpu_pkg = tmp_path / "gpu_pkg"
    gpu_pkg.mkdir()
    gpu_unit = gpu_pkg / "WebGPU.c"
    gpu_unit.write_text("int btrc_gpu_stub(void) { return 1; }\n", encoding="utf-8")
    primary_c = tmp_path / "main.c"
    primary_c.write_text("int main(void) { return 0; }\n", encoding="utf-8")

    # Web UI plan linking WebDom.c gets -sASYNCIFY automatically.
    ui_plan = NativeLinkPlan.empty(PackageTarget.parse("web-wasm32")).as_dict()
    ui_plan["packages"] = [{"dependencies": {}, "name": "btrc_stdlib_ui_native", "root": str(pkg_root)}]
    ui_plan["units"] = [
        {"language": "c", "package": "btrc_stdlib_ui_native", "path": str(webdom_unit), "standard": "c11"}
    ]
    ui_plan_path = tmp_path / "ui_plan.json"
    ui_plan_path.write_text(_canonical_json(ui_plan), encoding="utf-8")

    # Combined Web UI + GPU plan gets -sASYNCIFY once and never the removed -sUSE_WEBGPU=1.
    combo_plan = NativeLinkPlan.empty(PackageTarget.parse("web-wasm32")).as_dict()
    combo_plan["packages"] = [
        {"dependencies": {}, "name": "btrc_stdlib_gpu", "root": str(gpu_pkg)},
        {"dependencies": {}, "name": "btrc_stdlib_ui_native", "root": str(pkg_root)},
    ]
    combo_plan["units"] = [
        {"language": "c", "package": "btrc_stdlib_gpu", "path": str(gpu_unit), "standard": "c11"},
        {"language": "c", "package": "btrc_stdlib_ui_native", "path": str(webdom_unit), "standard": "c11"},
    ]
    combo_plan_path = tmp_path / "combo_plan.json"
    combo_plan_path.write_text(_canonical_json(combo_plan), encoding="utf-8")

    with monkeypatch.context() as scoped:
        for env_key in ("EMSDK", "EM_CONFIG"):
            scoped.delenv(env_key, raising=False)
        scoped.setenv("PATH", str(bin_dir))
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        builder = NativePlanBuilder()

        ui_report = builder.build(plan_path=ui_plan_path, generated_c=primary_c, output=out_dir / "ui.js")
        assert "-sASYNCIFY" in ui_report.link_command
        assert "-sUSE_WEBGPU=1" not in ui_report.link_command

        combo_report = builder.build(plan_path=combo_plan_path, generated_c=primary_c, output=out_dir / "combo.js")
        assert combo_report.link_command.count("-sASYNCIFY") == 1
        assert "-sUSE_WEBGPU=1" not in combo_report.link_command

        # Side modules keep -sSIDE_MODULE=1 and omit -sASYNCIFY.
        side_report = builder.build_library(
            plan_path=ui_plan_path, generated_c=primary_c, output=out_dir / "side.wasm", shared=True
        )
        assert "-sSIDE_MODULE=1" in side_report.link_command
        assert "-sASYNCIFY" not in side_report.link_command


def test_web_dom_c11_emscripten_branch_and_js_helpers_verify_strictly(tmp_path: Path) -> None:
    cc = shutil.which("clang") or shutil.which("cc")
    assert cc is not None
    source = (WEB_DIR / "WebDom.c").read_text(encoding="utf-8")

    # 1. Verify __EMSCRIPTEN__ C11 branch compiles cleanly with -pedantic-errors and real stringified EM_JS.
    stub_inc = tmp_path / "em_inc"
    (stub_inc / "emscripten").mkdir(parents=True)
    (stub_inc / "emscripten.h").write_text(
        "#define EMSCRIPTEN_KEEPALIVE\n"
        "#define EM_JS(ret, name, params, ...) static const char* const name##__js = #__VA_ARGS__; extern ret name params\n"
        "#define EM_ASYNC_JS(ret, name, params, ...) static const char* const name##__js = #__VA_ARGS__; extern ret name params\n"
        "double emscripten_get_now(void);\n",
        encoding="utf-8",
    )
    (stub_inc / "emscripten/html5.h").write_text("/* stub */\n", encoding="utf-8")
    compiled = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-Wno-unused-const-variable",
            "-D__EMSCRIPTEN__",
            "-I",
            str(stub_inc),
            "-I",
            str(WEB_DIR),
            "-c",
            str(WEB_DIR / "WebDom.c"),
            "-o",
            str(tmp_path / "WebDom.em.o"),
        ],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr

    # 2. Validate every EM_JS / EM_ASYNC_JS block is <= 4095 bytes (ISO C11 limit) and valid JS.
    pattern = re.compile(r"EM(?:_ASYNC)?_JS\([^,]+,\s*(\w+),\s*\(([^)]*)\),\s*\{(.*?)\n\}\);", re.S)
    blocks = list(pattern.finditer(source))
    assert len(blocks) >= 50
    js_defs: dict[str, tuple[bool, list[str], str]] = {}
    for match in blocks:
        name, params, body = match.group(1), match.group(2), match.group(3)
        assert len(body.encode("utf-8")) < 4095, f"{name} exceeds ISO C11 string literal limit"
        is_async = "EM_ASYNC_JS" in match.group(0)
        pnames = [p.strip().split()[-1].lstrip("*") for p in params.split(",") if p.strip() and p.strip() != "void"]
        js_defs[name] = (is_async, pnames, body)

    node = shutil.which("node")
    if node is None:
        return

    # 3. Execute live EM_JS menu, picker, sheet, and appearance helpers inside a lightweight Node DOM/FS harness.
    harness = tmp_path / "web_dom_js_harness.mjs"
    bundle = "\n".join(
        f"{'async ' if is_async else ''}function {name}({', '.join(pnames)}) {{\n{body}\n}}"
        for name, (is_async, pnames, body) in js_defs.items()
    )
    harness.write_text(
        f"""
import assert from "node:assert/strict";

const strings = new Map();
let nextPtr = 100;
function ptrFor(s) {{ const p = nextPtr++; strings.set(p, s); return p; }}
function UTF8ToString(p) {{ return strings.get(p) || ""; }}

class FakeStyle {{
  constructor() {{ this._props = new Map(); }}
  setProperty(k, v) {{ this._props.set(k, v); }}
  removeProperty(k) {{ this._props.delete(k); }}
  getPropertyValue(k) {{ return this._props.get(k) || ""; }}
}}

class FakeClassList {{
  constructor() {{ this._set = new Set(); }}
  add(c) {{ this._set.add(c); }}
  remove(c) {{ this._set.delete(c); }}
  contains(c) {{ return this._set.has(c); }}
}}

class FakeElement {{
  constructor(tag) {{
    this.tagName = tag.toUpperCase();
    this.nodeType = 1;
    this.children = [];
    this.parentNode = null;
    this.dataset = {{}};
    this.style = new FakeStyle();
    this.classList = new FakeClassList();
    this.attrs = new Map();
    this.listeners = new Map();
    this.textContent = "";
    this.value = "";
    this.className = "";
    this.open = false;
    this.isConnected = false;
  }}
  setAttribute(k, v) {{ this.attrs.set(k, String(v)); }}
  getAttribute(k) {{ return this.attrs.get(k) ?? null; }}
  removeAttribute(k) {{ this.attrs.delete(k); }}
  appendChild(ch) {{
    if (ch.parentNode) ch.parentNode.removeChild(ch);
    ch.parentNode = this;
    ch.isConnected = true;
    this.children.push(ch);
    return ch;
  }}
  insertBefore(ch, ref) {{
    if (ch.parentNode) ch.parentNode.removeChild(ch);
    ch.parentNode = this;
    ch.isConnected = true;
    const idx = ref ? this.children.indexOf(ref) : -1;
    if (idx < 0) this.children.push(ch);
    else this.children.splice(idx, 0, ch);
    return ch;
  }}
  removeChild(ch) {{
    const idx = this.children.indexOf(ch);
    if (idx >= 0) this.children.splice(idx, 1);
    ch.parentNode = null;
    ch.isConnected = false;
    return ch;
  }}
  addEventListener(ev, fn) {{
    if (!this.listeners.has(ev)) this.listeners.set(ev, []);
    this.listeners.get(ev).push(fn);
  }}
  dispatch(ev, payload = {{}}) {{
    for (const fn of (this.listeners.get(ev) || [])) fn({{ stopPropagation() {{}}, preventDefault() {{}}, ...payload }});
  }}
  getBoundingClientRect() {{ return {{ left: 20, top: 30, right: 200, bottom: 58, width: 180, height: 28 }}; }}
  showModal() {{ this.open = true; }}
  close() {{ this.open = false; }}
  click() {{ this._clicked = true; }}
}}

const body = new FakeElement("body");
const head = new FakeElement("head");
const docEl = new FakeElement("html");
const createdById = new Map();
const winListeners = new Map();
const memfs = new Map();
const downloads = [];

globalThis.FS = {{
  mkdirTree(d) {{}},
  writeFile(p, bytes) {{ memfs.set(p, new Uint8Array(bytes)); }},
  readFile(p) {{
    if (!memfs.has(p)) throw new Error("ENOENT " + p);
    return memfs.get(p);
  }},
  trackingDelegate: {{}}
}};

globalThis.document = {{
  body, head, documentElement: docEl,
  createElement(tag) {{ return new FakeElement(tag); }},
  getElementById(id) {{ return createdById.get(id) || null; }},
  querySelectorAll(sel) {{
    const cls = sel.startsWith(".") ? sel.slice(1) : sel;
    return body.children.filter(c => c.className === cls);
  }},
}};

const activatedMenus = [];
const dismissedMenus = [];
globalThis.Module = {{
  _btrcWebDomMenuActivatedFromJs(menuId, rowIndex) {{ activatedMenus.push([menuId, rowIndex]); }},
  _btrcWebDomMenuDismissedFromJs(menuId) {{ dismissedMenus.push(menuId); }},
  _btrcWebDomPushEventFromJs() {{}},
  _btrcWebDomHandleKeyDown() {{ return 0; }},
}};

globalThis.window = {{
  innerWidth: 800,
  innerHeight: 600,
  devicePixelRatio: 2,
  addEventListener(ev, fn) {{
    if (!winListeners.has(ev)) winListeners.set(ev, []);
    winListeners.get(ev).push(fn);
  }},
  async showOpenFilePicker(opts) {{
    assert.equal(opts.multiple, true);
    assert.equal(opts.types.length, 1);
    return [
      {{ async getFile() {{ return {{ name: "photo.png", async arrayBuffer() {{ return new Uint8Array([1, 2, 3, 4]).buffer; }} }}; }} }},
      {{ async getFile() {{ return {{ name: "notes.txt", async arrayBuffer() {{ return new TextEncoder().encode("hi").buffer; }} }}; }} }},
    ];
  }},
  async showDirectoryPicker() {{
    return {{
      name: "project",
      async *values() {{
        yield {{ kind: "file", name: "readme.md", async getFile() {{ return {{ async arrayBuffer() {{ return new TextEncoder().encode("# Demo").buffer; }} }}; }} }};
      }}
    }};
  }},
  async showSaveFilePicker(opts) {{
    assert.equal(opts.suggestedName, "export.png");
    return {{
      name: "export.png",
      async createWritable() {{
        return {{
          async write(bytes) {{ downloads.push(new Uint8Array(bytes)); }},
          async close() {{}}
        }};
      }}
    }};
  }}
}};

{bundle}

// Initialize JS helpers
btrcJsInstallStyles();
btrcJsDomInitState();
btrcJsDomInitListeners();
btrcJsInstallPickerFsHelpers();
btrcJsInstallPickerFileApis();
btrcJsInstallPickerDownloadHelper();
btrcJsInstallMenuPopupBuilder();
btrcJsInstallMenuPresenters();
btrcJsInstallElementBindings();
btrcJsInstallCapturePrimitives();
btrcJsInstallCaptureTreeWalker();

// 1. Verify File, Directory, and Save pickers project into Emscripten MEMFS & writable handles.
const picked = await window.__btrcWebDom.pickFiles(2, "", "Images\\tpng,jpg");
assert.equal(picked.state, 1);
assert.equal(picked.paths.length, 2);
assert.ok(picked.paths[0].startsWith("/tmp/btrc-uploads/"));
assert.deepEqual([...memfs.get(picked.paths[0])], [1, 2, 3, 4]);

const dirPicked = await window.__btrcWebDom.pickDirectory();
assert.equal(dirPicked.state, 1);
assert.equal(dirPicked.paths.length, 1);
assert.ok(memfs.has(dirPicked.paths[0] + "/readme.md"));

const savePicked = await window.__btrcWebDom.pickFiles(6, "export.png", "PNG\\tpng");
assert.equal(savePicked.state, 1);
assert.ok(savePicked.paths[0].startsWith("/tmp/btrc-downloads/"));
FS.writeFile(savePicked.paths[0], new Uint8Array([9, 8, 7]));
assert.equal(window.__btrcWebDom.flushDownload(savePicked.paths[0]), true);
await new Promise(r => setTimeout(r, 10));
assert.equal(downloads.length, 1);
assert.deepEqual([...downloads[0]], [9, 8, 7]);

// 2. Verify DOM MenuBar & ContextMenu rendering, checkmarks, disabled state, click dispatch & Escape dismissal.
btrcJsMenuCreate(1, 1);
btrcJsMenuAddItem(1, 0, 2, 0, ptrFor("File"), 1, 0, ptrFor(""), 0);
btrcJsMenuAddItem(1, 1, 0, 10, ptrFor("Save"), 1, 1, ptrFor("Ctrl+S"), 0);
btrcJsMenuAddItem(1, 1, 0, 11, ptrFor("Disabled"), 0, 0, ptrFor(""), 0);
btrcJsMenuInstallBar(1);
assert.equal(window.__btrcWebDom.menuBarEl.tagName, "NAV");
assert.equal(window.__btrcWebDom.menuBarEl.getAttribute("role"), "menubar");
assert.equal(window.__btrcWebDom.menuBarEl.className, "btrc-menubar");
window.__btrcWebDom.menuBarEl.children[0].dispatch("click");
const popups = document.querySelectorAll(".btrc-menu-popup");
assert.equal(popups.length, 1);
assert.equal(popups[0].children[0].getAttribute("aria-checked"), "true");
assert.equal(popups[0].children[1].getAttribute("aria-disabled"), "true");
popups[0].children[0].dispatch("click");
assert.deepEqual(activatedMenus, [[1, 1]]);

btrcJsMenuCreate(2, 0);
btrcJsMenuAddItem(2, 0, 0, 42, ptrFor("Inspect"), 1, 0, ptrFor(""), 0);
btrcJsMenuShowContext(2, 0, 9999, 9999);
assert.equal(window.__btrcWebDom.contextMenuEl.className, "btrc-context-menu");
assert.ok(parseFloat(window.__btrcWebDom.contextMenuEl.style.left) <= 800);
for (const fn of (winListeners.get("keydown") || [])) fn({{ key: "Escape", preventDefault() {{}} }});
assert.deepEqual(dismissedMenus, [2]);

// 3. Verify <dialog> modal sheet, theme appearance, and control styling CSS attributes.
btrcJsElementCreate(10, 1, ptrFor("Main"), ptrFor(""));
btrcJsElementMountRoot(10, 1);
btrcJsElementCreate(11, 1, ptrFor("Sheet"), ptrFor(""));
btrcJsWindowSetAppearance(10, 2);
assert.equal(window.__btrcWebDom.nodes[10].dataset.btrcTheme, "dark");
assert.equal(window.__btrcWebDom.nodes[10].style.colorScheme, "dark");
btrcJsWindowPresentSheet(11, 10);
assert.equal(window.__btrcWebDom.dialogs[11].tagName, "DIALOG");
assert.equal(window.__btrcWebDom.dialogs[11].open, true);
btrcJsWindowDismissSheet(11);
assert.equal(window.__btrcWebDom.dialogs[11].open, false);

btrcJsElementCreate(12, 8, ptrFor(""), ptrFor(""));
btrcJsElementSetProgressColor(12, 1, 255, 128, 0, 255);
assert.ok(window.__btrcWebDom.nodes[12].style.getPropertyValue("--btrc-spinner-color").includes("255,128,0"));
btrcJsElementCreate(13, 5, ptrFor("hi"), ptrFor(""));
btrcJsElementSetAlignment(13, 2);
btrcJsElementSetBordered(13, 0);
assert.equal(window.__btrcWebDom.nodes[13].style.textAlign, "right");
assert.equal(window.__btrcWebDom.nodes[13].classList.contains("btrc-borderless"), true);
btrcJsElementCreate(14, 10, ptrFor(""), ptrFor(""));
btrcJsElementSetRange(14, 0, 100, 1);
btrcJsElementSetValue(14, 50);
btrcJsElementSetSliderAccentColor(14, 1, 10, 200, 90, 255);
btrcJsElementSetSliderTrackColor(14, 1, 40, 40, 45, 255);
assert.ok(window.__btrcWebDom.nodes[14].style.getPropertyValue("--btrc-slider-bg").includes("50%"));
console.log("NODE_JS_HARNESS_PASS");
""",
        encoding="utf-8",
    )
    executed = subprocess.run([node, str(harness)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert executed.returncode == 0, executed.stdout + executed.stderr
    assert "NODE_JS_HARNESS_PASS" in executed.stdout


def test_web_dom_c11_runtime_pickers_menus_raster_capture_and_styling(tmp_path: Path) -> None:
    cc = shutil.which("clang") or shutil.which("cc")
    assert cc is not None

    driver_c = tmp_path / "web_dom_sineater_driver.c"
    driver_c.write_text(
        """
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "WebDom.h"

int main(void) {
    assert(btrcWebDomInit());

    /* 1. File & directory picker sync/async marshalling, cancel, multi-file, download flush. */
    btrcWebDomTestResetPickerMock();
    int cancelledId = btrcWebDomChooseFileSync(1, "Open Doc", "/docs", "", "Docs\\ttxt,md", false);
    assert(cancelledId > 0);
    assert(btrcWebDomPickerState(cancelledId) == BTRC_WEB_DOM_PICKER_CANCELLED);
    assert(btrcWebDomPickerPathCount(cancelledId) == 0);
    assert(btrcWebDomTestLastPickerMode() == 1);
    assert(strcmp(btrcWebDomTestLastPickerTitle(), "Open Doc") == 0);
    assert(strcmp(btrcWebDomTestLastPickerInitialDir(), "/docs") == 0);
    assert(strcmp(btrcWebDomTestLastPickerFilters(), "Docs\\ttxt,md") == 0);
    assert(!btrcWebDomTestLastPickerCanCreateDirs());
    btrcWebDomPickerRelease(cancelledId);

    btrcWebDomTestSetPickerMockResult(
        BTRC_WEB_DOM_PICKER_SELECTED,
        "/tmp/btrc-uploads/1/alpha.png\\n/tmp/btrc-uploads/1/beta.jpg",
        ""
    );
    int multiId = btrcWebDomChooseFileSync(2, "Pick Photos", "", "", "Images\\tpng,jpg", false);
    assert(btrcWebDomPickerState(multiId) == BTRC_WEB_DOM_PICKER_SELECTED);
    assert(btrcWebDomPickerPathCount(multiId) == 2);
    assert(strcmp(btrcWebDomPickerPathAt(multiId, 0), "/tmp/btrc-uploads/1/alpha.png") == 0);
    assert(strcmp(btrcWebDomPickerPathAt(multiId, 1), "/tmp/btrc-uploads/1/beta.jpg") == 0);
    btrcWebDomPickerRelease(multiId);

    btrcWebDomTestSetPickerMockResult(BTRC_WEB_DOM_PICKER_SELECTED, "/tmp/btrc-uploads/2/workspace", "");
    int asyncDirId = btrcWebDomChooseDirectoryAsync("Pick Workspace", "/");
    assert(asyncDirId > 0);
    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_DIRECTORY_PICKER_DONE);
    assert(btrcWebDomEventTarget() == asyncDirId);
    assert(btrcWebDomEventIntData() == BTRC_WEB_DOM_PICKER_SELECTED);
    assert(strcmp(btrcWebDomPickerPathAt(asyncDirId, 0), "/tmp/btrc-uploads/2/workspace") == 0);
    btrcWebDomPickerRelease(asyncDirId);

    assert(btrcWebDomDownloadFile("/tmp/btrc-downloads/1/out.png"));
    assert(strcmp(btrcWebDomTestLastDownloadedPath(), "/tmp/btrc-downloads/1/out.png") == 0);

    /* 2. Menu bar, nested submenus, disabled ancestors, shortcuts, context menu & standard edit. */
    int bar = btrcWebDomMenuCreate(100, true);
    int fileSub = btrcWebDomMenuAddItem(bar, 0, BTRC_WEB_DOM_MENU_ITEM_SUBMENU, 0, "File", true, false, "", 0, "", 0);
    int saveRow = btrcWebDomMenuAddItem(bar, fileSub, BTRC_WEB_DOM_MENU_ITEM_ACTION, 7, "Save", true, true, "S", BTRC_WEB_DOM_MOD_CTRL, "Ctrl+S", 0);
    int disabledSub = btrcWebDomMenuAddItem(bar, fileSub, BTRC_WEB_DOM_MENU_ITEM_SUBMENU, 0, "Locked", false, false, "", 0, "", 0);
    int hiddenAction = btrcWebDomMenuAddItem(bar, disabledSub, BTRC_WEB_DOM_MENU_ITEM_ACTION, 8, "Hidden", true, false, "H", BTRC_WEB_DOM_MOD_CTRL, "Ctrl+H", 0);
    int editSub = btrcWebDomMenuAddItem(bar, 0, BTRC_WEB_DOM_MENU_ITEM_SUBMENU, 0, "Edit", true, false, "", 0, "", 0);
    int copyRow = btrcWebDomMenuAddItem(bar, editSub, BTRC_WEB_DOM_MENU_ITEM_STANDARD_EDIT, 0, "Copy", true, false, "C", BTRC_WEB_DOM_MOD_CTRL, "Ctrl+C", BTRC_WEB_DOM_STANDARD_EDIT_COPY);
    assert(fileSub > 0 && saveRow > 0 && hiddenAction > 0 && copyRow > 0);
    assert(btrcWebDomMenuItemCount(bar) == 6);
    assert(btrcWebDomMenuInstallBar(bar));
    assert(btrcWebDomMenuActiveBarId() == bar);
    assert(btrcWebDomMenuIsActive(bar));

    assert(btrcWebDomMenuTriggerShortcut('S', BTRC_WEB_DOM_MOD_CTRL));
    assert(btrcWebDomPollEvent() == BTRC_WEB_DOM_EVENT_MENU_CHOSEN);
    assert(btrcWebDomEventTarget() == 100);
    assert(btrcWebDomEventIntData() == 7);
    assert(!btrcWebDomMenuTriggerShortcut('H', BTRC_WEB_DOM_MOD_CTRL));

    int field = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_TEXT_INPUT, "secret-copy");
    btrcWebDomElementFocus(field);
    assert(btrcWebDomMenuTriggerShortcut('C', BTRC_WEB_DOM_MOD_CTRL));
    assert(btrcWebDomTestLastStandardEditAction() == BTRC_WEB_DOM_STANDARD_EDIT_COPY);
    assert(strcmp(btrcWebDomClipboardRead(), "secret-copy") == 0);
    assert(btrcWebDomPerformStandardEdit(BTRC_WEB_DOM_STANDARD_EDIT_CUT));
    assert(strcmp(btrcWebDomElementText(field), "") == 0);
    assert(btrcWebDomPerformStandardEdit(BTRC_WEB_DOM_STANDARD_EDIT_PASTE));
    assert(strcmp(btrcWebDomElementText(field), "secret-copy") == 0);

    int ctx = btrcWebDomMenuCreate(200, false);
    assert(btrcWebDomMenuAddItem(ctx, 0, BTRC_WEB_DOM_MENU_ITEM_ACTION, 99, "Delete", true, false, "", 0, "", 0) == 1);
    assert(btrcWebDomMenuShowContext(ctx, field, 16.0, 24.0));
    assert(btrcWebDomMenuActiveContextId() == ctx);
    btrcWebDomMenuDestroy(ctx);
    assert(btrcWebDomMenuActiveContextId() == 0);
    btrcWebDomMenuDestroy(bar);
    assert(btrcWebDomMenuActiveBarId() == 0);

    /* 3. Text rasterizer: non-empty white straight-alpha glyph coverage, bold >= regular, spaces transparent. */
    int w1 = 0, h1 = 0, w2 = 0, h2 = 0, ws = 0, hs = 0;
    unsigned char* pShort = btrcWebDomRasterizeText("Hi", 16.0, 400, 22, &w1, &h1);
    unsigned char* pLong = btrcWebDomRasterizeText("Hello World", 16.0, 700, 22, &w2, &h2);
    unsigned char* pSpaces = btrcWebDomRasterizeText("   ", 16.0, 400, 22, &ws, &hs);
    assert(pShort != NULL && pLong != NULL && pSpaces != NULL);
    assert(w1 > 0 && h1 >= 22 && w2 > w1 && h2 >= 22 && ws > 0 && hs >= 22);
    int litShort = 0;
    for (int i = 0; i < w1 * h1; i++) {
        assert(pShort[i * 4] == 255 && pShort[i * 4 + 1] == 255 && pShort[i * 4 + 2] == 255);
        if (pShort[i * 4 + 3] > 0) litShort++;
    }
    assert(litShort > 0);
    int litSpaces = 0;
    for (int i = 0; i < ws * hs; i++) {
        if (pSpaces[i * 4 + 3] > 0) litSpaces++;
    }
    assert(litSpaces == 0);
    btrcWebDomFreePixels(pShort);
    btrcWebDomFreePixels(pLong);
    btrcWebDomFreePixels(pSpaces);

    /* 4. Modal sheet, appearance, control styling & composed RGBA capture. */
    int win = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_WINDOW, "Studio");
    btrcWebDomElementSetRect(win, 0.0, 0.0, 200.0, 120.0);
    btrcWebDomWindowSetAppearance(win, BTRC_WEB_DOM_APPEARANCE_DARK);
    assert(btrcWebDomWindowAppearance(win) == BTRC_WEB_DOM_APPEARANCE_DARK);

    int sheet = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_WINDOW, "Prefs");
    assert(btrcWebDomWindowPresentSheet(sheet, win));
    assert(btrcWebDomWindowIsSheet(sheet));
    assert(btrcWebDomWindowSheetParent(sheet) == win);
    btrcWebDomWindowDismissSheet(sheet);
    assert(!btrcWebDomWindowIsSheet(sheet));

    int panel = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_CONTAINER, "");
    btrcWebDomElementSetRect(panel, 0.0, 0.0, 200.0, 120.0);
    btrcWebDomElementSetPanelStyle(panel, 20, 40, 80, 255, 0.0, 0);
    btrcWebDomElementAppendChild(win, panel);

    int imgView = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_IMAGE, "");
    btrcWebDomElementSetRect(imgView, 10.0, 10.0, 20.0, 20.0);
    unsigned char redPx[16] = {
        220, 10, 20, 255,  220, 10, 20, 255,
        220, 10, 20, 255,  220, 10, 20, 255
    };
    btrcWebDomElementSetImageRGBA(imgView, 2, 2, redPx);
    btrcWebDomElementAppendChild(panel, imgView);

    int gpu = btrcWebDomCanvasCreate(40.0, 30.0, true);
    btrcWebDomElementSetRect(gpu, 50.0, 10.0, 40.0, 30.0);
    btrcWebDomElementAppendChild(panel, gpu);
    unsigned char greenPx[4] = { 15, 210, 60, 255 };
    assert(btrcWebDomCaptureSetLayerRGBA(gpu, 1, 1, greenPx));

    int prog = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_PROGRESS, "");
    btrcWebDomElementSetProgressColor(prog, true, 250, 180, 30, 255);
    assert(btrcWebDomElementHasProgressColor(prog));
    btrcWebDomElementSetProgressColor(prog, false, 0, 0, 0, 0);
    assert(!btrcWebDomElementHasProgressColor(prog));

    btrcWebDomElementSetAlignment(field, 2);
    btrcWebDomElementSetBordered(field, false);
    assert(btrcWebDomElementAlignment(field) == 2);
    assert(!btrcWebDomElementIsBordered(field));

    int slider = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_SLIDER, "");
    btrcWebDomElementSetRect(slider, 10.0, 60.0, 100.0, 20.0);
    btrcWebDomElementSetRange(slider, 0.0, 100.0, 1.0);
    btrcWebDomElementSetValue(slider, 50.0);
    btrcWebDomElementSetSliderAccentColor(slider, true, 240, 80, 120, 255);
    btrcWebDomElementSetSliderTrackColor(slider, true, 60, 65, 70, 255);
    assert(btrcWebDomElementHasSliderAccentColor(slider));
    assert(btrcWebDomElementHasSliderTrackColor(slider));
    btrcWebDomElementAppendChild(panel, slider);

    int capW = 0, capH = 0;
    unsigned char* cap = btrcWebDomCaptureElement(panel, &capW, &capH);
    assert(cap != NULL && capW == 200 && capH == 120);
    /* Background panel pixel at (5, 5) */
    size_t bgIdx = (5U * 200U + 5U) * 4U;
    assert(cap[bgIdx] == 20 && cap[bgIdx + 1U] == 40 && cap[bgIdx + 2U] == 80 && cap[bgIdx + 3U] == 255);
    /* Image view pixel at (15, 15) */
    size_t imIdx = (15U * 200U + 15U) * 4U;
    assert(cap[imIdx] == 220 && cap[imIdx + 1U] == 10 && cap[imIdx + 2U] == 20 && cap[imIdx + 3U] == 255);
    /* GPU capture layer pixel at (60, 20) */
    size_t gpuIdx = (20U * 200U + 60U) * 4U;
    assert(cap[gpuIdx] == 15 && cap[gpuIdx + 1U] == 210 && cap[gpuIdx + 2U] == 60 && cap[gpuIdx + 3U] == 255);
    /* Slider accent pixel at (25, 70) and inactive track pixel at (90, 70) */
    size_t accIdx = (70U * 200U + 25U) * 4U;
    assert(cap[accIdx] == 240 && cap[accIdx + 1U] == 80 && cap[accIdx + 2U] == 120);
    size_t trkIdx = (70U * 200U + 90U) * 4U;
    assert(cap[trkIdx] == 60 && cap[trkIdx + 1U] == 65 && cap[trkIdx + 2U] == 70);
    btrcWebDomFreePixels(cap);
    btrcWebDomCaptureClearLayers();

    btrcWebDomShutdown();
    return 0;
}
""",
        encoding="utf-8",
    )

    binary = tmp_path / "web_dom_sineater_driver"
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


def test_web_wasm32_transpiles_web_fixture_verifies_bindings_and_links_asyncify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify web-wasm32 transpilation, WebDom.h/btrc.toml binding alignment, doc comments, and Asyncify link plan."""
    from src.compiler.python.frontend.packages import PackageManifestReader, PackageManifestValidator

    # 1. Every symbol and read-only-borrows entry in Web.* stanzas matches the header its stanza names.
    ui_root = REPO / "src/stdlib/UI/Native"
    manifest, _ = PackageManifestReader().read_document(str(ui_root / "btrc.toml"))
    validator = PackageManifestValidator()
    web_bindings = [
        b
        for b in validator.bindings(manifest, str(ui_root), "btrc_stdlib_ui_native", str(ui_root / "btrc.toml"))
        if b.operating_systems == ("web",)
    ]
    assert sorted({Path(binding.header).name for binding in web_bindings}) == [
        "WebAccessibility.h",
        "WebDom.h",
        "WebDomCanvas2D.h",
        "WebDomFrame.h",
        "WebDomMaterial.h",
    ]
    assert len(web_bindings) == 8
    for binding in web_bindings:
        header_text = (ui_root / binding.header).read_text(encoding="utf-8")
        for sym in binding.symbols:
            assert re.search(rf"\b{re.escape(sym)}\b", header_text), f"missing symbol {sym} in {binding.header}"
        for borrow in binding.read_only_borrows:
            fn_name, param_name = borrow.split(".", 1)
            fn_match = re.search(rf"\b{re.escape(fn_name)}\s*\(([^)]*)\)", header_text, re.S)
            assert fn_match is not None, f"missing function {fn_name} in {binding.header}"
            assert re.search(rf"\b{re.escape(param_name)}\b", fn_match.group(1)), (
                f"borrow param {borrow} not found in {fn_name} signature"
            )

    # 2. Every Web/*.btrc top-level type and public declaration carries a /// doc comment.
    for btrc_path in sorted(WEB_DIR.glob("*.btrc")):
        lines = btrc_path.read_text(encoding="utf-8").splitlines()
        assert lines[0].startswith("//! "), f"{btrc_path.name} missing //! module doc"
        for idx, line in enumerate(lines):
            stripped = line.strip()
            is_top_type = line.startswith(("class ", "interface ", "enum "))
            is_public_member = stripped.startswith("public ")
            is_public_static = stripped.startswith("class ") and not is_top_type and " _" not in stripped
            if is_top_type or is_public_member or is_public_static:
                prev_idx = idx - 1
                while prev_idx >= 0 and lines[prev_idx].strip().startswith("@"):
                    prev_idx -= 1
                prev = lines[prev_idx].strip() if prev_idx >= 0 else ""
                assert prev.startswith("///"), f"{btrc_path.name}:{idx + 1} missing /// doc: {stripped}"

    # 3. Transpile a web-wasm32 program and build its schema-5 plan linking real WebDom.c -> verify -sASYNCIFY.
    source = """
#if defined(__EMSCRIPTEN__) && defined(__wasm32__) && defined(BTRC_PLATFORM_WEB)
int webActive() { return 1; }
#else
int webActive() { return 0; }
#endif

int main() { return webActive() == 1 ? 0 : 1; }
"""
    main_btrc = tmp_path / "WebTargetFixture.btrc"
    main_btrc.write_text(source, encoding="utf-8")
    result = Compiler().compile(
        source,
        str(main_btrc),
        CompilerOptions(target="web-wasm32", strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None

    c_path = tmp_path / "web_app.c"
    c_path.write_text(result.c_source, encoding="utf-8")
    plan_dict = NativeLinkPlan.empty(PackageTarget.parse("web-wasm32")).as_dict()
    plan_dict["packages"] = [{"dependencies": {}, "name": "btrc_stdlib_ui_native", "root": str(ui_root)}]
    plan_dict["units"] = [
        {"language": "c", "package": "btrc_stdlib_ui_native", "path": str(WEB_DIR / "WebDom.c"), "standard": "c11"}
    ]
    plan_path = tmp_path / "web_app.plan.json"
    plan_path.write_text(_canonical_json(plan_dict), encoding="utf-8")

    bin_dir = tmp_path / "embin"
    log_path = tmp_path / "emcc.log"
    _write_fake_emscripten(bin_dir, log_path)
    with monkeypatch.context() as scoped:
        for env_key in ("EMSDK", "EM_CONFIG"):
            scoped.delenv(env_key, raising=False)
        scoped.setenv("PATH", str(bin_dir))
        report = NativePlanBuilder().build(plan_path=plan_path, generated_c=c_path, output=tmp_path / "web_app.js")
        assert "-sASYNCIFY" in report.link_command
        assert "-sWASM=1" in report.link_command
        assert "-sALLOW_MEMORY_GROWTH=1" in report.link_command
        assert (tmp_path / "web_app.js").is_file()
        assert (tmp_path / "web_app.wasm").is_file()


def test_ui_native_web_sineater_end_to_end_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Link and execute every Sin-Eater Web UI feature end-to-end against WebDom.c."""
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
    text = text.replace('implementation = "MacOS.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "Shim.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "MacOS.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace('implementation = "Shim.WebViewProvider"', 'implementation = "DomHost.WebView"')
    # The overlay's DOM host also answers the accessibility and text input bridges on every host.
    for bridge in ("AccessibilityProvider", "TextInputProvider"):
        for host in ("MacOS", "Shim"):
            text = text.replace(f'implementation = "{host}.{bridge}"', f'implementation = "DomHost.Web{bridge}"')
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
    text = text.replace("Web/WebAccessibility", "DomHost/WebAccessibility")
    # Also expose host test/mock helpers inside the overlay test package so BTRC test code can drive events/mocks.
    text = text.replace(
        '"btrcWebDomDownloadFile",',
        '"btrcWebDomDownloadFile", "btrcWebDomTestSetPickerMockResult", "btrcWebDomTestResetPickerMock", "btrcWebDomPushEvent",',
    )
    text = text.replace(
        '"btrcWebDomDownloadFile.path",',
        '"btrcWebDomDownloadFile.path", "btrcWebDomTestSetPickerMockResult.packedPaths", "btrcWebDomTestSetPickerMockResult.errorMessage", "btrcWebDomPushEvent.text",',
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
        '[[package.providers]]\nmodule = "MaterialView"\nimplementation = "DomHost.WebMaterialView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "AccessibilityBridge"\nimplementation = "DomHost.WebAccessibilityProvider"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "TextInputBridge"\nimplementation = "DomHost.WebTextInputProvider"\nos = ["web", "macos", "linux", "windows"]\n',
    ):
        text = text.replace(duplicate, "", 1)
    manifest_path.write_text(text, encoding="utf-8")

    # Add tiny static test hooks on WebFilePicker in the temporary overlay so pure BTRC test code can drive mocks/events.
    app_btrc = ui_native / "DomHost/WebApplication.btrc"
    app_btrc.write_text(
        app_btrc.read_text(encoding="utf-8").replace(
            "class bool flushDownload(string path) {",
            "class void testSetMockPicker(int state, string packed, string err) { btrcWebDomTestSetPickerMockResult(state, packed, err); }\n"
            "\tclass void testResetMockPicker() { btrcWebDomTestResetPickerMock(); }\n"
            '\tclass bool testPushKeyDown(int keyCode, int mods) { return btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_KEY_DOWN, 0, 0.0, 0.0, 0.0, 0.0, 0, keyCode, mods, 0.0, 0, ""); }\n'
            "\tclass bool flushDownload(string path) {",
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))

    main_source = """
import Library.Core.Collections.Vector;
import Library.Interop.Callback;
import Library.Media.Image;
import Library.UI.Fonts.TextRun;
import Library.UI.Native;
import Library.UI.Native.GUICaptureLayer;
import Library.UI.Native.IDirectoryPicker;
import Library.UI.Native.IFilePicker;
import Library.UI.Native.ILabel;
import Library.UI.Native.KeyChords;
import Library.UI.Native.Menu;
import Library.UI.Native.DomHost.WebApplication;
import Library.UI.Native.DomHost.WebView;
import Library.UI.Native.DomHost.WebWindow;

class RecordedMenus implements IMenuHandler {
	public Vector<int> ids = [];
	public @ui void menuItemChosen(int id) { self.ids.push(id); }
}

class AsyncFileSink implements IFilePickerHandler {
	public Vector<string>? received = null;
	public bool called = false;
	public @ui void filePickerCompleted(Vector<string>? paths) {
		self.called = true;
		self.received = paths;
	}
}

class AsyncDirSink implements IDirectoryPickerHandler {
	public string? received = null;
	public bool called = false;
	public @ui void directoryPickerCompleted(string? path) {
		self.called = true;
		self.received = path;
	}
}

int main() {
	// Part A: Exercise the full GUI facade (menus, pickers, rasterizeText, capture, sheets, styling).
	GUI.initialize(64);
	if (!GUI.hasSystemMenuBar() || !GUI.hasNativeContextMenus()) { return 2; }

	var win = GUI.createWindow("Sin-Eater Web", 240.0, 160.0);
	win.setDarkAppearance(true);
	win.setDarkAppearance(false);
	win.inheritAppearance();
	var sheet = GUI.createWindow("Modal Sheet", 140.0, 100.0);
	var panel = GUI.createPanel(RGBA(30, 50, 90), 4.0);
	panel.arrange(0.0, 0.0, 240.0, 160.0);
	var gpu = GUI.createGPUView(true);
	gpu.arrange(20.0, 20.0, 40.0, 40.0);
	var slider = GUI.createSlider(0.0, 100.0, 0);
	slider.setValue(50.0);
	slider.arrange(10.0, 80.0, 100.0, 20.0);
	slider.setAccentColor(RGBA(220, 40, 90));
	slider.setTrackColor(RGBA(70, 75, 80));
	var field = GUI.createTextField("alpha", "Type");
	field.setAlignment(TEXT_ALIGN_CENTER);
	field.setBorderless(true);
	var spinner = GUI.createProgressIndicator();
	spinner.setColor(RGBA(255, 160, 0));
	spinner.setColor(null);

	panel.attach(gpu);
	panel.attach(field);
	panel.attach(spinner);
	panel.attach(slider);
	win.attachRoot(panel);
	win.show();

	sheet.presentSheet(win);
	if (!sheet.isVisible()) { return 5; }
	sheet.hide();
	if (sheet.isVisible()) { return 6; }

	// File & Directory pickers via GUI facade (sync cancel, multi-select, directory, download flush).
	WebFilePicker.testResetMockPicker();
	var cancelled = GUI.chooseFile(FilePickerRequest.openFile("Open"));
	if (cancelled != null) { return 10; }

	WebFilePicker.testSetMockPicker(1, "/tmp/btrc-uploads/1/a.png\\n/tmp/btrc-uploads/1/b.png", "");
	var picked = GUI.chooseFile(FilePickerRequest.openFiles("Open Photos", "", [FilePickerFilter("PNG", ["png"])]));
	if (picked == null || picked.length != 2 || picked.get(0) != "/tmp/btrc-uploads/1/a.png" || picked.get(1) != "/tmp/btrc-uploads/1/b.png") {
		return 11;
	}

	WebFilePicker.testSetMockPicker(1, "/tmp/btrc-uploads/2/folder", "");
	var dirPath = GUI.chooseDirectory(DirectoryPickerRequest("Folder"));
	if (dirPath == null || dirPath != "/tmp/btrc-uploads/2/folder") { return 12; }
	if (!WebFilePicker.flushDownload("/tmp/btrc-downloads/1/export.bin")) { return 15; }

	// Rasterize text via GUI facade (empty + non-empty white straight-alpha with glyph coverage).
	var emptyReq = TextRasterization(TextRun("", 16, 20, 400));
	GUI.rasterizeText(emptyReq);
	if (!emptyReq.image().isEmpty()) { return 16; }

	var textReq = TextRasterization(TextRun("Studio 2026", 16, 24, 600));
	GUI.rasterizeText(textReq);
	var textImg = textReq.image();
	if (textImg.width <= 0 || textImg.height < 24) { return 17; }
	int lit = 0;
	for (int y = 0; y < textImg.height; y++) {
		for (int x = 0; x < textImg.width; x++) {
			var px = textImg.pixel(x, y);
			if (px.red != 255 || px.green != 255 || px.blue != 255) { return 18; }
			if (px.alpha > 0) { lit++; }
		}
	}
	if (lit == 0) { return 19; }

	// Composed capture via GUI facade (panel fill + GPU layer + slider accent/track).
	var gpuFrame = Image(2, 2);
	gpuFrame.fill(RGBA(12, 234, 56));
	var shot = GUI.capture(panel, [GUICaptureLayer(gpu, gpuFrame)]);
	if (shot.width != 240 || shot.height != 160) { return 20; }
	if (shot.pixel(5, 5) != RGBA(30, 50, 90, 255)) { return 21; }
	if (shot.pixel(30, 30) != RGBA(12, 234, 56, 255)) { return 22; }
	if (shot.pixel(25, 90) != RGBA(220, 40, 90, 255)) { return 23; }
	if (shot.pixel(90, 90) != RGBA(70, 75, 80, 255)) { return 24; }
	GUI.close();

	// Part B: Exercise WebApplication / WebWindow concrete methods (menus + shortcuts, standard edit,
	// async pickers, appearance, modal sheet state, and window.capture()).
	var webApp = WebApplication(64);
	var directWin = WebWindow("Direct", 200.0, 120.0);
	var directSheet = WebWindow("Direct Sheet", 120.0, 80.0);
	directWin.setDarkAppearance(true);
	directWin.setDarkAppearance(false);
	directWin.inheritAppearance();
	var directField = WebTextField("beta", "Edit");
	directWin.attachRoot(directField);
	directWin.show();
	directSheet.presentSheet(directWin);
	if (!directSheet.isSheet()) { return 25; }
	directSheet.hide();
	if (directSheet.isSheet()) { return 26; }

	var menuScope = CallbackScope();
	var menuSink = RecordedMenus();
	var fileMenu = Menu("File")
		.add(11, "Save", true, true, KeyChord(APP_KEY_S, AppKeyModifiers(false, true, false, false)))
		.add(12, "Disabled", false, false, KeyChord(APP_KEY_D, AppKeyModifiers(false, true, false, false)));
	var editMenu = Menu("Edit")
		.addStandardEdit(STANDARD_EDIT_CUT)
		.addStandardEdit(STANDARD_EDIT_COPY)
		.addStandardEdit(STANDARD_EDIT_PASTE)
		.addStandardEdit(STANDARD_EDIT_SELECT_ALL);
	webApp.setMenuBar(MenuBar("WebStudio", 10).add(fileMenu).add(editMenu), menuSink, menuScope);
	webApp.showContextMenu(directField, 8.0, 12.0, Menu().add(21, "Inspect").addStandardEdit(STANDARD_EDIT_COPY), menuSink, menuScope);
	WebFilePicker.testPushKeyDown(83, 2);
	WebFilePicker.testPushKeyDown(68, 2);
	webApp.serviceTurn();
	webApp.serviceTurn();
	if (menuSink.ids.length != 1 || menuSink.ids.get(0) != 11) { return 27; }

	// Trigger standard edit Copy via menu shortcut (verifies item.standardAction wiring in WebMenuSession).
	directField.focus();
	int primaryMod = KeyChord.primaryIsCommand() ? 8 : 2;
	WebFilePicker.testPushKeyDown(67, primaryMod);
	webApp.serviceTurn();
	if (webApp.clipboardRead() != "beta") { return 28; }
	if (!webApp.performStandardEdit((int)STANDARD_EDIT_CUT)) { return 29; }
	if (webApp.clipboardRead() != "beta") { return 33; }

	var asyncScope = CallbackScope();
	var asyncFileSink = AsyncFileSink();
	var asyncDirSink = AsyncDirSink();
	WebFilePicker.testSetMockPicker(1, "/tmp/btrc-uploads/3/doc.txt", "");
	webApp.chooseFileAsync(FilePickerRequest.openFile("Async Open"), asyncFileSink, asyncScope);
	WebFilePicker.testSetMockPicker(1, "/tmp/btrc-uploads/4/proj", "");
	webApp.chooseDirectoryAsync(DirectoryPickerRequest("Async Dir"), asyncDirSink, asyncScope);
	webApp.serviceTurn();
	if (!asyncFileSink.called || asyncFileSink.received == null || asyncFileSink.received.get(0) != "/tmp/btrc-uploads/3/doc.txt") { return 30; }
	if (!asyncDirSink.called || asyncDirSink.received == null || asyncDirSink.received != "/tmp/btrc-uploads/4/proj") { return 31; }

	// Also verify WebFilePicker / WebDirectoryPicker interface async delegation.
	var pickerFileSink = AsyncFileSink();
	var pickerDirSink = AsyncDirSink();
	IFilePicker webFilePicker = WebFilePicker(webApp);
	IDirectoryPicker webDirPicker = WebDirectoryPicker(webApp);
	WebFilePicker.testSetMockPicker(1, "/tmp/btrc-uploads/5/via_iface.txt", "");
	webFilePicker.chooseFileAsync(FilePickerRequest.openFile("Iface Open"), pickerFileSink, asyncScope);
	WebFilePicker.testSetMockPicker(1, "/tmp/btrc-uploads/6/via_dir", "");
	webDirPicker.chooseDirectoryAsync(DirectoryPickerRequest("Iface Dir"), pickerDirSink, asyncScope);
	webApp.serviceTurn();
	if (!pickerFileSink.called || pickerFileSink.received == null || pickerFileSink.received.get(0) != "/tmp/btrc-uploads/5/via_iface.txt") { return 34; }
	if (!pickerDirSink.called || pickerDirSink.received == null || pickerDirSink.received != "/tmp/btrc-uploads/6/via_dir") { return 35; }

	var winShot = directWin.capture();
	if (winShot.width != 200 || winShot.height != 120) { return 32; }

	asyncScope.cancel();
	menuScope.cancel();
	directSheet.close();
	directWin.close();
	webApp.close();
	return 0;
}
"""
    main_btrc = tmp_path / "SinEaterMain.btrc"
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

    exe = tmp_path / "web_ui_sineater_host_test"
    NativePlanBuilder().build(plan_path=plan_path, generated_c=c_path, output=exe)
    executed = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert executed.returncode == 0, f"rc={executed.returncode}\n{executed.stdout}\n{executed.stderr}"
