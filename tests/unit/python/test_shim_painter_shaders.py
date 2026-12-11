"""ShimPainter's @gpu shaders draw its primitive set as the WGSL painter did.

The program renders one quad of every painter mode through shimPainterVertex
and shimPainterPixel into an offscreen texture and prints the pixels. The
reference is a model of the pre-port WGSL painter (07e5f46c1, Shim/ShimPainter
shaderSource): the same coverage function, straight-alpha source-over blending
and 8-bit rounding, evaluated at each pixel centre. Every channel must be within
1/255 of it. The quads and the frame are sRGB, the painter's only space before
color spaces existed, so the comparison also holds the pixel stage to writing
such a frame as it always did; tests/unit/python/test_shim_painter_color_spaces.py
covers the conversions. The shaders' module is private to the UI package, so the
program compiles against the GUI provider data root.
"""

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

WIDTH, HEIGHT = 128, 48
CLEAR = (0.1, 0.2, 0.3, 1.0)
TEXEL = (200, 100, 50, 255)
SOLID, TEXTURE, MASK, ROUNDED, BORDER, ROUNDED_TEXTURE = range(6)
# x, y, width, height, radius, inset, mode, tint (8-bit RGBA): one quad per mode.
QUADS = (
    (4, 4, 24, 16, 0.0, 0.0, TEXTURE, (255, 255, 255, 255)),
    (32, 4, 24, 16, 0.0, 0.0, MASK, (255, 255, 255, 200)),
    (4, 24, 24, 20, 6.0, 0.0, ROUNDED, (255, 0, 0, 255)),
    (32, 24, 28, 20, 6.0, 2.0, BORDER, (0, 255, 0, 255)),
    (64, 4, 28, 40, 8.0, 0.0, ROUNDED_TEXTURE, (255, 255, 255, 255)),
    (96, 4, 28, 40, 0.0, 0.0, SOLID, (40, 80, 160, 128)),
)

PROGRAM = """import Library.Core.Collections.Array;
import Library.GPU.GPUBuffer;
import Library.GPU.GPUCommandBatch;
import Library.GPU.GPUDevice;
import Library.GPU.GPURenderPass;
import Library.GPU.GPURenderPipeline;
import Library.GPU.GPUSampler;
import Library.GPU.GPUTexture;
import Library.Core.Text.StringBuilder;
import Library.Media.Image;
import Library.UI.Native.Shim.ShimPainterShaders;

class PainterQuads {
	public Array<ShimPainterVertex> vertices;
	public int count = 0;

	public PainterQuads() {
		Array<ShimPainterVertex> vertices = Array(@COUNT@);
		self.vertices = vertices;
	}

	public void corner(float x, float y, float u, float v, Float4 tint, Float4 rect, float radius, float inset, int mode) {
		ShimPainterVertex point;
		point.position = Float2(x, y);
		point.uv = Float2(u, v);
		point.color = tint;
		point.rect = rect;
		point.radius = radius;
		point.inset = inset;
		point.mode = mode;
		point.space = SHIM_SPACE_SRGB;
		self.vertices.set(self.count, point);
		self.count++;
	}

	/* Two triangles in the painter's order: top-left, top-right, bottom-right, then top-left, bottom-right, bottom-left. */
	public void quad(float x, float y, float w, float h, float radius, float inset, int mode, int red, int green, int blue, int alpha) {
		var tint = Float4((float)red / 255.0f, (float)green / 255.0f, (float)blue / 255.0f, (float)alpha / 255.0f);
		var rect = Float4(x, y, w, h);
		self.corner(x, y, 0.0f, 0.0f, tint, rect, radius, inset, mode);
		self.corner(x + w, y, 1.0f, 0.0f, tint, rect, radius, inset, mode);
		self.corner(x + w, y + h, 1.0f, 1.0f, tint, rect, radius, inset, mode);
		self.corner(x, y, 0.0f, 0.0f, tint, rect, radius, inset, mode);
		self.corner(x + w, y + h, 1.0f, 1.0f, tint, rect, radius, inset, mode);
		self.corner(x, y + h, 0.0f, 1.0f, tint, rect, radius, inset, mode);
	}
}

int main() {
	if (!GPUDevice.isAvailable()) {
		print("SKIP: requires a GPU device");
		return 77;
	}
	var device = GPUDevice.open();
	var quads = PainterQuads();
@QUADS@
	var vertices = new GPUBuffer<ShimPainterVertex>(device, quads.count, GPU_BUFFER_SHARED, GPU_BUFFER_USE_VERTEX);
	vertices.write(quads.vertices);
	var image = Image(2, 2);
	image.fill(RGBA(@TEXEL@));
	var texture = GPUTexture2D.fromImage(device, image);
	var sampler = GPUSampler.create(device, GPU_FILTER_LINEAR, GPU_ADDRESS_CLAMP_TO_EDGE, GPU_FILTER_NEAREST, 1);
	var target = GPUTexture2D.create(device, @WIDTH@, @HEIGHT@, GPU_FORMAT_RGBA8_UNORM, GPU_TEXTURE_USE_SAMPLED + GPU_TEXTURE_USE_RENDER_TARGET + GPU_TEXTURE_USE_COPY_SOURCE);
	var pipeline = GPURenderPipeline.create(device, shimPainterVertex, shimPainterPixel, GPURenderState().colorTarget(GPU_FORMAT_RGBA8_UNORM, GPU_BLEND_ALPHA).cull(GPU_CULL_NONE));
	var batch = GPUCommandBatch.begin(device);
	var pass = batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, @CLEAR@));
	pass.setVertexBuffer(0, vertices);
	pass.draw(pipeline, quads.count, 1, Float2((float)@WIDTH@, (float)@HEIGHT@), texture, sampler, SHIM_SPACE_SRGB);
	pass.end();
	batch.submitAndWait();
	var pixels = target.readbackImage();
	for (int y = 0; y < pixels.height; y++) {
		var row = StringBuilder();
		for (int x = 0; x < pixels.width; x++) {
			var pixel = pixels.pixel(x, y);
			row.append(f"{pixel.red},{pixel.green},{pixel.blue},{pixel.alpha} ");
		}
		print(f"ROW {row.toString()}");
	}
	pipeline.close();
	sampler.close();
	texture.close();
	target.close();
	vertices.close();
	device.close();
	return 0;
}
"""


def coverage(px: float, py: float, rect: tuple[float, float, float, float], radius: float) -> float:
    """shimPainterCoverage as the WGSL painter computed it."""
    x, y, w, h = rect
    half_w, half_h = w * 0.5, h * 0.5
    corner = min(radius, min(half_w, half_h))
    qx = abs(px - (x + half_w)) - half_w + corner
    qy = abs(py - (y + half_h)) - half_h + corner
    outside = (max(qx, 0.0) ** 2 + max(qy, 0.0) ** 2) ** 0.5
    edge = outside + min(max(qx, qy), 0.0) - corner
    return min(max(0.5 - edge, 0.0), 1.0)


def expected_pixel(px: int, py: int) -> tuple[int, int, int, int]:
    destination = list(CLEAR)
    cx, cy = px + 0.5, py + 0.5
    for x, y, w, h, radius, inset, mode, tint in QUADS:
        if not (x <= cx < x + w and y <= cy < y + h):
            continue
        color = [channel / 255.0 for channel in tint]
        sampled = [channel / 255.0 for channel in TEXEL]
        rect = (x, y, w, h)
        if mode in (TEXTURE, ROUNDED_TEXTURE):
            color = [a * b for a, b in zip(color, sampled, strict=True)]
        if mode == MASK:
            color[3] *= sampled[0]
        if mode in (ROUNDED, ROUNDED_TEXTURE):
            color[3] *= coverage(cx, cy, rect, radius)
        if mode == BORDER:
            inner = (x + inset, y + inset, w - 2 * inset, h - 2 * inset)
            ring = coverage(cx, cy, rect, radius) - coverage(cx, cy, inner, max(radius - inset, 0.0))
            color[3] *= min(max(ring, 0.0), 1.0)
        alpha = color[3]
        destination = [
            color[0] * alpha + destination[0] * (1 - alpha),
            color[1] * alpha + destination[1] * (1 - alpha),
            color[2] * alpha + destination[2] * (1 - alpha),
            alpha + destination[3] * (1 - alpha),
        ]
    return tuple(round(min(max(channel, 0.0), 1.0) * 255) for channel in destination)


def program_text() -> str:
    quads = "\n".join(
        f"\tquads.quad({x:.1f}f, {y:.1f}f, {w:.1f}f, {h:.1f}f, {radius:.1f}f, {inset:.1f}f, {mode}, {', '.join(map(str, tint))});"
        for x, y, w, h, radius, inset, mode, tint in QUADS
    )
    return (
        PROGRAM.replace("@COUNT@", str(6 * len(QUADS)))
        .replace("@QUADS@", quads)
        .replace("@TEXEL@", ", ".join(map(str, TEXEL)))
        .replace("@WIDTH@", str(WIDTH))
        .replace("@HEIGHT@", str(HEIGHT))
        .replace("@CLEAR@", ", ".join(str(channel) for channel in CLEAR))
    )


def test_shim_painter_shaders_match_the_wgsl_painter(native_project, native_compile, gui_provider_root):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "shimPainterShaders"\n')
    source.write_text(program_text())
    plan = root / "Probe.link.json"
    compiled = native_compile(source, data_root=gui_provider_root, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Probe.c"
    generated.write_text(compiled.c_source)

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    binary = root / "probe"
    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=binary, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    completed = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=60)
    if completed.returncode == 77:
        pytest.skip("requires a GPU device")
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    rows = [line[len("ROW ") :].split() for line in completed.stdout.splitlines() if line.startswith("ROW ")]
    assert len(rows) == HEIGHT and all(len(row) == WIDTH for row in rows)
    mismatches = []
    for y, row in enumerate(rows):
        for x, text in enumerate(row):
            drawn = tuple(int(channel) for channel in text.split(","))
            expected = expected_pixel(x, y)
            if any(abs(a - b) > 1 for a, b in zip(drawn, expected, strict=True)):
                mismatches.append((x, y, drawn, expected))
    assert not mismatches, f"{len(mismatches)} pixels differ by more than 1/255, first {mismatches[:8]}"
