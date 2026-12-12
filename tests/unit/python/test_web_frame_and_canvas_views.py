"""The Web provider's shared-frame view and canvas view (src/stdlib/UI/Native/Web).

No test here runs a browser. Three things are checked instead:

- the BTRC views and the bookkeeping of WebDomFrame.c and WebDomCanvas2D.c, compiled for the host
  through the same DomHost overlay the other Web provider tests use, with a test hook standing in
  for the page's message event;
- both C files compile under strict flags for the host, and with emcc when it is on PATH;
- when emcc and node are on PATH, the page's own JavaScript (the EM_JS bodies) runs under node
  against a recording stand-in for the DOM (tests/native/web_views/FakePage.js).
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
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import RUN_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.dom_host_fixtures import keep_host_services

REPO = Path(__file__).resolve().parents[3]
NATIVE = REPO / "src/stdlib/UI/Native"
PROGRAMS = REPO / "tests/native/web_views"
STRICT = ["-std=c11", "-Wall", "-Wextra", "-Werror"]

FRAME_HOOKS = """
/// Test hooks over the host build of WebDomFrame.c.
class WebFrameTest {
	/// One message event carrying a frame of one colour; returns the reply's `accepted`.
	class bool deliver(string address, bool sameOrigin, int width, int height, int red, int green, int blue) {
		unsigned int rgba = ((unsigned int)red << 24) | ((unsigned int)green << 16) | ((unsigned int)blue << 8) | (unsigned int)255;
		return btrcWebDomFrameTestDeliver(address, sameOrigin, width, height, rgba);
	}
	/// Frames delivered and not yet closed.
	class int openFrames() { return btrcWebDomFrameTestOpenFrames(); }
}
"""

CANVAS_HOOKS = """
/// Test hooks over the host build of WebDomCanvas2D.c.
class WebCanvasTest {
	/// The element behind a canvas view made by this provider.
	class int elementOf(ICanvas2DView view) { var web = (IWebDomView?)view; return web == null ? 0 : web.elementId(); }
	/// How many numbers the view's checked drawing holds.
	class int numberCount(int element) { return btrcWebDomCanvas2DTestNumberCount(element); }
	/// One number of the view's checked drawing.
	class double number(int element, int index) { return btrcWebDomCanvas2DTestNumber(element, index); }
	/// How many images the view's checked drawing holds.
	class int imageCount(int element) { return btrcWebDomCanvas2DTestImageCount(element); }
	/// How many drawings the view has shown; -1 once it is released.
	class int shownCount(int element) { return btrcWebDomCanvas2DTestShownCount(element); }
	/// Sends a fill-rectangle command with one operand missing; returns what End said.
	class bool setTruncated(int element) {
		btrcWebDomCanvas2DBegin(element);
		btrcWebDomCanvas2DNumber(element, 12.0);
		btrcWebDomCanvas2DNumber(element, 0.0);
		btrcWebDomCanvas2DNumber(element, 0.0);
		btrcWebDomCanvas2DNumber(element, 4.0);
		return btrcWebDomCanvas2DEnd(element);
	}
}
"""


def _host_cc() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang").is_file():
        return "/usr/bin/clang"
    return shutil.which("clang") or shutil.which("cc") or "cc"


def _host_cxx() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang++").is_file():
        return "/usr/bin/clang++"
    return shutil.which("clang++") or shutil.which("c++") or "c++"


def _replace(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"expected one {old!r}, found {text.count(old)}"
    return text.replace(old, new)


def _overlay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A copy of the standard library whose Web provider (as DomHost) serves the host, frame and canvas views included."""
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
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
    text = _replace(
        text,
        '"WebView", "ZoomGridInteraction"]',
        '"ApplicationSlot", "DomHost.WebCanvas2DView", "DomHost.WebSharedFrameView", "DomHost.WebView", "WebView", "ZoomGridInteraction"]',
    )
    text = _replace(
        text,
        '"btrcWebDomFrameWidth", "btrcWebDomFrameHeight"\n]\n',
        '"btrcWebDomFrameWidth", "btrcWebDomFrameHeight", "btrcWebDomFrameTestDeliver", "btrcWebDomFrameTestOpenFrames"\n]\n'
        'read-only-borrows = ["btrcWebDomFrameTestDeliver.address"]\n',
    )
    text = _replace(
        text,
        '"btrcWebDomCanvas2DNumber", "btrcWebDomCanvas2DImage", "btrcWebDomCanvas2DEnd"\n]\n',
        '"btrcWebDomCanvas2DNumber", "btrcWebDomCanvas2DImage", "btrcWebDomCanvas2DEnd",\n'
        '\t"btrcWebDomCanvas2DTestNumberCount", "btrcWebDomCanvas2DTestNumber", "btrcWebDomCanvas2DTestImageCount",\n'
        '\t"btrcWebDomCanvas2DTestShownCount"\n]\n',
    )
    text = text.replace('os = ["web"]', 'os = ["web", "macos", "linux", "windows"]')
    text = keep_host_services(ui_native, text)
    for duplicate in (
        '[[package.providers]]\nmodule = "Native"\nimplementation = "DomHost.WebApplication"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "WebView"\nimplementation = "DomHost.WebView"\nos = ["web", "macos", "linux", "windows"]\n',
    ):
        text = _replace(text, duplicate, "")
    # Here the Web provider's own frame and canvas views serve the host, so the native ones step aside.
    native_provider = re.compile(
        r'\[\[package\.providers\]\]\nmodule = "(?:SharedFrameView|Canvas2DView)"\nimplementation = "(?!DomHost\.)[^"]+"\nos = \[[^\]]*\]\n'
    )
    text, removed = native_provider.subn("", text)
    assert removed >= 4, removed
    manifest_path.write_text(text, encoding="utf-8")

    frame_view = ui_native / "DomHost/WebSharedFrameView.btrc"
    frame_view.write_text(frame_view.read_text(encoding="utf-8") + FRAME_HOOKS, encoding="utf-8")
    canvas_view = ui_native / "DomHost/WebCanvas2DView.btrc"
    canvas_view.write_text(canvas_view.read_text(encoding="utf-8") + CANVAS_HOOKS, encoding="utf-8")
    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))


def _compile_and_link_host(source_path: Path, tmp_path: Path, name: str) -> Path:
    # A program names the Web provider's modules as the standard library does;
    # the overlay serves them as DomHost.
    source = source_path.read_text(encoding="utf-8").replace("Library.UI.Native.Web.", "Library.UI.Native.DomHost.")
    main_btrc = tmp_path / f"{name}.btrc"
    main_btrc.write_text(source, encoding="utf-8")
    result = Compiler().compile(
        source, str(main_btrc), CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False)
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None and result.native_plan is not None
    c_path = tmp_path / f"{name}.c"
    plan_path = tmp_path / f"{name}.plan.json"
    c_path.write_text(result.c_source, encoding="utf-8")
    plan_path.write_text(
        json.dumps(
            result.native_plan.as_dict(), allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        )
        + "\n",
        encoding="utf-8",
    )
    executable = tmp_path / name
    NativePlanBuilder().build(
        plan_path=plan_path, generated_c=c_path, output=executable, cc=_host_cc(), cxx=_host_cxx()
    )
    return executable


def test_web_shared_frame_view_announces_each_accepted_frame_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forty frames delivered faster than the consumer runs: forty frameAvailable calls in order, refusals
    beyond two waiting frames, a working polling path, and no frame left open after disconnect or close."""
    _overlay(tmp_path, monkeypatch)
    exe = _compile_and_link_host(PROGRAMS / "FrameHost.btrc", tmp_path, "WebFrameHost")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
    assert ran.stdout.strip() == "WEB_FRAME_HOST_OK"


def test_web_canvas2d_view_hands_the_page_a_checked_drawing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded numbers and images reach WebDomCanvas2D.c whole, a later change waits for the next
    setDrawing, null empties the view and a truncated list is refused."""
    _overlay(tmp_path, monkeypatch)
    exe = _compile_and_link_host(PROGRAMS / "CanvasHost.btrc", tmp_path, "WebCanvasHost")
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
    assert ran.stdout.strip() == "WEB_CANVAS_HOST_OK"


def test_web_frame_and_canvas_sources_compile_strictly(tmp_path: Path) -> None:
    sources = [NATIVE / "Web/WebDomFrame.c", NATIVE / "Web/WebDomCanvas2D.c", NATIVE / "Canvas2DList.c"]
    for source in sources:
        subprocess.run(
            [_host_cc(), *STRICT, "-pedantic", "-c", str(source), "-o", str(tmp_path / (source.stem + ".o"))],
            check=True,
            timeout=TOOL_TIMEOUT,
        )
    emcc = shutil.which("emcc")
    if emcc:
        for source in sources:
            subprocess.run(
                [emcc, *STRICT, "-c", str(source), "-o", str(tmp_path / (source.stem + ".wasm.o"))],
                check=True,
                timeout=TOOL_TIMEOUT,
            )


def test_web_frame_and_canvas_page_code_runs_under_node(tmp_path: Path) -> None:
    """With a real emcc and node on PATH: the EM_JS bodies of both views, linked with WebDom.c, run under
    node against FakePage.js. PageDriver.c drives them and checks what the stand-in recorded."""
    emcc, node = shutil.which("emcc"), shutil.which("node")
    if not (emcc and node):
        return
    output = tmp_path / "page.js"
    subprocess.run(
        [
            emcc,
            *STRICT,
            "-I",
            str(NATIVE / "Web"),
            str(PROGRAMS / "PageDriver.c"),
            str(NATIVE / "Web/WebDom.c"),
            str(NATIVE / "Web/WebDomFrame.c"),
            str(NATIVE / "Web/WebDomCanvas2D.c"),
            str(NATIVE / "Canvas2DList.c"),
            "--pre-js",
            str(PROGRAMS / "FakePage.js"),
            "-sENVIRONMENT=node",
            "-sASYNCIFY",
            "-sALLOW_MEMORY_GROWTH=1",
            "-o",
            str(output),
        ],
        check=True,
        timeout=TOOL_TIMEOUT,
    )
    ran = subprocess.run([node, str(output)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, f"rc={ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
    assert ran.stdout.strip().splitlines()[-1] == "WEB_PAGE_OK", ran.stdout + ran.stderr
