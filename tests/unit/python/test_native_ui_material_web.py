"""The Web material's layers, composited live by headless Chrome.

tests/native/gui/material/web/MaterialWeb.btrc presents on a WebGPU canvas
with premultiplied alpha (GPUSurfaceRenderer.setTransparent). The page lays
red and blue stripes, then a <div> styled as WebDomMaterial.c styles a
material (CSS backdrop-filter) over their middle, then the canvas over all
of it. At each step the DevTools driver captures the page as the browser
composited it: with a transparent frame the stripes are sharp beside the
material and blurred beneath it; half-transparent green mixes with both;
opaque green covers the material too, so the canvas lies above it. The
page also reports the canvas's alphaMode.

The program does not go through Library.UI.Native: on web-wasm32 that
package does not compile here (its BackgroundDispatch imports
System.Concurrency's BackgroundJobExecutor and NativeWorker, whose
NativeThreads.h bindings name android, ios, linux and macos only), so the
page places the material itself.
"""

import base64
import struct
import sys
import time
import zlib
from pathlib import Path

import pytest

from tests.harness.webgpu_browser import DevTools, WebProgram, WebToolchain

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/material/web"
STEPS = ("clear", "half", "opaque")

MANIFEST = """manifest-version = 1
[package]
name = "materialWebProbe"
[[native.bindings]]
module = "Probe"
header = "MaterialWebProbe.h"
language = "c"
standard = "c11"
os = ["web"]
symbols = ["materialProbeWait"]
[[native.sources]]
path = "MaterialWebProbe.c"
language = "c"
standard = "c11"
os = ["web"]
"""

# Answers each BTRC_WEB_PROBE with the canvas's configuration and the
# material's place, and asks the driver for a capture.
PAGE_BODY = """<style>
#stage { position: absolute; left: 0; top: 0; width: 320px; height: 200px;
  background: repeating-linear-gradient(90deg, #ff0000 0 16px, #0000ff 16px 32px); }
#material { position: absolute; left: 80px; top: 40px; width: 160px; height: 120px; border-radius: 12px;
  backdrop-filter: blur(28px) saturate(180%); -webkit-backdrop-filter: blur(28px) saturate(180%);
  background-color: rgba(0, 0, 0, 0); pointer-events: none; }
#view { position: absolute; left: 0; top: 0; width: 320px; height: 200px; }
</style>
<div id="stage"><div id="material" data-btrc-material="1"></div><canvas id="view" width="320" height="200"></canvas></div>
<script>
window.btrcProbe = function (tag) {
  window.btrcAsked = tag;
  var canvas = document.getElementById("view");
  var material = document.getElementById("material");
  var style = getComputedStyle(material);
  var box = function (el) { var r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round).join(","); };
  return "alphaMode=" + canvas.getContext("webgpu").getConfiguration().alphaMode +
    " backdrop=" + String(style.backdropFilter || style.webkitBackdropFilter).replace(/ /g, "") +
    " beneath=" + ((material.compareDocumentPosition(canvas) & Node.DOCUMENT_POSITION_FOLLOWING) ? 1 : 0) +
    " siblings=" + (material.parentNode === canvas.parentNode ? 1 : 0) +
    " material=" + box(material) + " canvas=" + box(canvas) + " ratio=" + window.devicePixelRatio;
};
</script>"""


class Png:
    """An 8-bit RGB or RGBA PNG, as Page.captureScreenshot writes one."""

    def __init__(self, data: bytes):
        assert data[:8] == b"\x89PNG\r\n\x1a\n", "the capture is not a PNG"
        at, chunks, compressed = 8, {}, b""
        while at < len(data):
            length, kind = struct.unpack(">I4s", data[at : at + 8])
            body = data[at + 8 : at + 8 + length]
            if kind == b"IDAT":
                compressed += body
            else:
                chunks[kind] = body
            at += 12 + length
        self.width, self.height, depth, color = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
        assert depth == 8 and color in (2, 6), f"an unexpected PNG: depth {depth}, color type {color}"
        self.step = 3 if color == 2 else 4
        raw = zlib.decompress(compressed)
        stride = self.width * self.step
        rows, previous = [], bytearray(stride)
        for line in range(self.height):
            start = line * (stride + 1)
            kind, row = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
            for x in range(stride):
                left = row[x - self.step] if x >= self.step else 0
                up = previous[x]
                corner = previous[x - self.step] if x >= self.step else 0
                if kind == 1:
                    row[x] = (row[x] + left) & 0xFF
                elif kind == 2:
                    row[x] = (row[x] + up) & 0xFF
                elif kind == 3:
                    row[x] = (row[x] + (left + up) // 2) & 0xFF
                elif kind == 4:
                    guess = left + up - corner
                    near = min((abs(guess - left), 0, left), (abs(guess - up), 1, up), (abs(guess - corner), 2, corner))
                    row[x] = (row[x] + near[2]) & 0xFF
            rows.append(bytes(row))
            previous = row
        self.rows = rows

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        at = x * self.step
        return tuple(self.rows[y][at : at + 3])


def _driver(directory: Path):
    def drive(devtools: DevTools, url: str) -> None:
        """Opens the page and captures it once for each step the program announces."""
        devtools.open(url)
        captured: set[str] = set()
        deadline = time.monotonic() + 120
        while len(captured) < len(STEPS) and time.monotonic() < deadline:
            asked = devtools.evaluate("window.btrcAsked || ''")
            if asked in STEPS and asked not in captured:
                shot = devtools.send("Page.captureScreenshot", {"format": "png"})
                (directory / f"{asked}.png").write_bytes(base64.b64decode(shot["data"]))
                captured.add(asked)
            time.sleep(0.05)

    return drive


def _box(text: str) -> tuple[int, int, int, int]:
    left, top, width, height = (int(value) for value in text.split(","))
    return left, top, width, height


def test_a_backdrop_filter_material_shows_through_a_premultiplied_canvas(tmp_path):
    toolchain = WebToolchain.require()
    (tmp_path / "btrc.toml").write_text(MANIFEST)
    for name in ("MaterialWebProbe.h", "MaterialWebProbe.c"):
        (tmp_path / name).write_text((PROBE / name).read_text())
    directory = tmp_path / "src"
    directory.mkdir()
    (directory / "Probe.btrc").write_text("")
    program = WebProgram(
        toolchain,
        directory,
        body=PAGE_BODY,
        link_arguments=("--link-flag", "-sASYNCIFY", "--link-flag", "-sASYNCIFY_STACK_SIZE=262144"),
    )
    generated, plan = program.compile((PROBE / "MaterialWeb.btrc").read_text(), "material")
    program.link(generated, plan, "material")
    report = program.run(devtools=_driver(directory))
    print(*report.output, sep="\n", file=sys.stderr)
    assert report.error is None, report
    if report.status == 77:
        pytest.skip("; ".join(report.output))
    assert report.status == 0, report
    assert report.line("supports transparency") == "true", report
    assert report.line("set transparent") == "true", report
    fields = dict(part.split("=", 1) for part in report.line("probe clear:").split())
    assert fields["alphaMode"] == "premultiplied", fields
    assert fields["backdrop"].startswith("blur("), fields
    assert fields["beneath"] == "1" and fields["siblings"] == "1", fields
    ratio = float(fields["ratio"])
    left, top, width, height = _box(fields["material"])
    canvas = _box(fields["canvas"])
    assert (width, height) == (160, 120) and canvas[2:] == (320, 200), fields

    def at(picture: Png, x: float, y: float) -> tuple[int, int, int]:
        return picture.pixel(round(x * ratio), round(y * ratio))

    middle = (left + width / 2, top + height / 2)
    # The first stripe's middle, well away from the material and its blur.
    beside = (canvas[0] + 8, canvas[1] + canvas[3] / 2)

    clear = Png((directory / "clear.png").read_bytes())
    red, green, blue = at(clear, *beside)
    assert red > 200 and green < 40 and blue < 40, f"the stripe beside the material is sharp red: {(red, green, blue)}"
    red, green, blue = at(clear, *middle)
    assert red > 40 and blue > 40, f"the stripes beneath the material are blurred together: {(red, green, blue)}"

    half = Png((directory / "half.png").read_bytes())
    red, green, blue = at(half, *beside)
    assert 90 < red < 170 and 90 < green < 170 and blue < 40, f"half green over red: {(red, green, blue)}"
    red, green, blue = at(half, *middle)
    assert green > 90 and red > 20 and blue > 20, f"half green over the material: {(red, green, blue)}"

    opaque = Png((directory / "opaque.png").read_bytes())
    for point in (beside, middle):
        red, green, blue = at(opaque, *point)
        assert red < 30 and green > 220 and blue < 30, f"opaque green covers everything: {(red, green, blue)}"
