"""UISurface live in headless Chrome: tests/native/gui/web_surface/UISurfaceWeb.btrc.

The program is built for web-wasm32 through the reference compiler and the
link plan (tests/harness/webgpu_browser.py) and runs on a page whose device
pixel ratio the test sets to 2 over the DevTools protocol. The page serves a
font as ``fonts/system-ui.ttf``, the asset the Web's UIFontSet asks for when
the browser does not hand out local fonts, which headless Chrome does not.

The test waits for the lines the program prints at each step and sends the
input with ``Input.dispatchMouseEvent`` and ``Input.dispatchKeyEvent``. The
program checks its own pixels, input and frame pacing and prints ``PASS`` or
``FAIL`` lines; the test checks those and the measured numbers.

Headless Chrome refuses full screen and the pointer lock, so the program
checks that both requests are answered with a refusal there, and checks the
movement under the lock only when a browser grants it.

Skips when emcc with a built sysroot, Chrome or a system font is missing,
and when the browser has no WebGPU adapter (headless Chrome on Linux). A
Linux dev shell names DejaVu Sans's directory in ``BTRC_FONTS_CONFIG``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from tests.harness.webgpu_browser import DevTools, WebProgram, WebReport, WebToolchain

REPO = Path(__file__).resolve().parents[3]
PROGRAM = REPO / "tests/native/gui/web_surface/UISurfaceWeb.btrc"
FONTS = (
    "/System/Library/Fonts/SFNS.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/run/current-system/sw/share/X11/fonts/DejaVuSans.ttf",
)
STEP_TIMEOUT = 40.0
# The pad's center in surface points; the canvas sits at the page's margin.
PAD = (96.0, 56.0)


class PageDriver:
    """Sends the page its input once the program asks for it."""

    def __init__(self, tools: DevTools) -> None:
        self.tools = tools

    def lines(self) -> list[str]:
        return json.loads(self.tools.evaluate("JSON.stringify(window.btrcLines || [])") or "[]")

    def wait(self, line: str) -> list[str]:
        """The program's lines once one starts with `line`."""
        deadline = time.monotonic() + STEP_TIMEOUT
        while time.monotonic() < deadline:
            printed = self.lines()
            if any(text.startswith(line) for text in printed):
                return printed
            if any(text.startswith("SKIP:") for text in printed):
                raise RuntimeError("the program skipped; nothing to drive")
            if any(text.startswith("stderr:") for text in printed):
                raise AssertionError(f"the program failed before {line!r}: {printed}")
            time.sleep(0.05)
        raise TimeoutError(f"the program never printed {line!r}: {self.lines()}")

    def mouse(self, kind: str, x: float, y: float, **extra: object) -> None:
        self.tools.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, **extra})

    def key(self, kind: str, **extra: object) -> None:
        self.tools.send(
            "Input.dispatchKeyEvent",
            {
                "type": kind,
                "key": "b",
                "code": "KeyB",
                "windowsVirtualKeyCode": 66,
                **extra,
            },
        )

    def drive(self, url: str) -> None:
        self.tools.attach()
        metrics = {"width": 800, "height": 600, "deviceScaleFactor": 2, "mobile": False}
        self.tools.send("Emulation.setDeviceMetricsOverride", metrics)
        self.tools.navigate(url)
        self.wait("ready for pointer")
        rect = json.loads(
            self.tools.evaluate("JSON.stringify(document.querySelector('canvas').getBoundingClientRect())")
        )
        x, y = rect["left"] + PAD[0], rect["top"] + PAD[1]
        self.mouse("mouseMoved", x - 20, y)
        self.mouse("mouseMoved", x, y)
        self.mouse("mousePressed", x, y, button="left", clickCount=1)
        self.mouse("mouseReleased", x, y, button="left", clickCount=1)
        self.wait("ready for wheel and key")
        self.mouse("mouseWheel", x, y, deltaX=0, deltaY=120)
        self.key("keyDown", text="b")
        self.key("keyUp")
        if "ready for motion" in self.wait("modes:"):
            self.mouse("mouseMoved", x + 15, y - 5)
            self.mouse("mouseMoved", x + 30, y - 10)


def _number(report: WebReport, prefix: str, label: str) -> float:
    match = re.search(rf"{label} (-?[0-9.]+)", report.line(prefix))
    assert match is not None, report.line(prefix)
    return float(match.group(1))


def _font_candidates() -> list[Path]:
    """The usual system font files, then DejaVu Sans in the dev shell's font configuration."""
    candidates = [Path(path) for path in FONTS]
    configuration = os.environ.get("BTRC_FONTS_CONFIG", "")
    if configuration and Path(configuration).is_file():
        for directory in re.findall(r"<dir>([^<]+)</dir>", Path(configuration).read_text(encoding="utf-8")):
            candidates.extend(Path(directory).glob("**/DejaVuSans.ttf"))
    return candidates


def test_ui_surface_draws_and_takes_input_in_headless_chrome(tmp_path: Path) -> None:
    toolchain = WebToolchain.require()
    font = next((path for path in _font_candidates() if path.is_file()), None)
    if font is None:
        pytest.skip("the page needs a system font to serve as fonts/system-ui.ttf")
    program = WebProgram(toolchain, tmp_path / "surface", timeout=150.0)
    generated, plan = program.compile(PROGRAM.read_text(encoding="utf-8"), "surface")
    program.link(generated, plan, "surface")
    (program.directory / "fonts").mkdir()
    shutil.copyfile(font, program.directory / "fonts/system-ui.ttf")

    report = program.run(devtools=lambda tools, url: PageDriver(tools).drive(url))
    if report.status == 77:
        pytest.skip("; ".join(report.output))

    failures = [line for line in report.output if line.startswith("FAIL") or line.startswith("stderr:")]
    assert report.status == 0 and not failures, (report.error, list(report.output))
    assert report.line("font:") == "system-ui"
    assert report.line("canvas") == "640x400 at scale 2.000000"
    assert report.line("pixel pad at first:").startswith("10 132 255")
    assert report.line("pixel pad after the press:").startswith("48 209 88")
    assert report.line("pixel pad after the key:").startswith("255 69 58")
    assert report.line("pointer:") == "2 moves, 1 press at 96.000000 56.000000, 1 release"
    assert "refused" in report.line("modes:") or "on (requested)" in report.line("modes:")
    median = _number(report, "frames:", "median")
    assert 4.0 < median < 40.0, report.line("frames:")
