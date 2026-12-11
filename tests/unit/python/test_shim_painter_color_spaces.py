"""ShimPainter's pixel stage converts a quad's color into the frame's color space.

The program draws opaque solid quads of every color space into a float frame
of every color space through shimPainterVertex and shimPainterPixel, and
prints the centre pixel of each. It also runs the same conversion on the CPU,
where ShimPainter.frameColor uses it for the color a window is cleared to.

The reference is computed here from the CIE xy chromaticities of each
space's primaries and the D65 white point, not from the shader's constants:
decode with the sRGB transfer curve, go through XYZ to the frame's primaries,
encode again. A quad already in the frame's space must come out as it went
in, to the precision of the half-float frame: a GPU view's target reaches a
swapchain of its own space unconverted. The shaders' module is private to the UI
package, so the program compiles against the GUI provider data root.
"""

import math
import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

SRGB, DISPLAY_P3, REC2020, EXTENDED_LINEAR = range(4)
SPACES = (SRGB, DISPLAY_P3, REC2020, EXTENDED_LINEAR)
# Red, green, blue, white: the xy chromaticities that define each space.
D65 = (0.3127, 0.3290)
PRIMARIES = {
    SRGB: ((0.640, 0.330), (0.300, 0.600), (0.150, 0.060)),
    DISPLAY_P3: ((0.680, 0.320), (0.265, 0.690), (0.150, 0.060)),
    REC2020: ((0.708, 0.292), (0.170, 0.797), (0.131, 0.046)),
    EXTENDED_LINEAR: ((0.640, 0.330), (0.300, 0.600), (0.150, 0.060)),
}
# The primaries, white, a mid grey, a dark grey and two mixed colors. The last
# is drawn in the extended space only: above SDR white and outside sRGB.
COLORS = (
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
    (1.0, 1.0, 1.0),
    (0.5, 0.5, 0.5),
    (0.1, 0.1, 0.1),
    (0.8, 0.3, 0.55),
    (0.25, 0.75, 0.125),
)
EXTENDED_COLOR = (2.5, 0.5, -0.125)
BLOCK = 4
# The largest relative distance between a value and a neighbouring half float.
HALF_STEP = 2.0**-10
# A window's two backgrounds (ShimWindow.background), for the CPU conversion.
BACKGROUNDS = ((30, 30, 33), (238, 238, 240))

PROGRAM = """import Library.Core.Collections.Array;
import Library.GPU.GPUBuffer;
import Library.GPU.GPUCommandBatch;
import Library.GPU.GPUDevice;
import Library.GPU.GPURenderPass;
import Library.GPU.GPURenderPipeline;
import Library.GPU.GPUSampler;
import Library.GPU.GPUTexture;
import Library.Media.Image;
import Library.UI.Native.Shim.ShimPainterShaders;

class SpaceQuads {
	public Array<ShimPainterVertex> vertices;
	public int count = 0;

	public SpaceQuads() {
		Array<ShimPainterVertex> vertices = Array(@VERTICES@);
		self.vertices = vertices;
	}

	public void corner(float x, float y, Float4 tint, Float4 rect, int space) {
		ShimPainterVertex point;
		point.position = Float2(x, y);
		point.uv = Float2(0.0f, 0.0f);
		point.color = tint;
		point.rect = rect;
		point.radius = 0.0f;
		point.inset = 0.0f;
		point.mode = SHIM_PAINT_SOLID;
		point.space = space;
		self.vertices.set(self.count, point);
		self.count++;
	}

	/* One opaque block of BLOCK pixels a side at column `index`, row `space`. */
	public void block(int index, int space, float red, float green, float blue) {
		float x = (float)(index * @BLOCK@);
		float y = (float)(space * @BLOCK@);
		float side = (float)@BLOCK@;
		var tint = Float4(red, green, blue, 1.0f);
		var rect = Float4(x, y, side, side);
		self.corner(x, y, tint, rect, space);
		self.corner(x + side, y, tint, rect, space);
		self.corner(x + side, y + side, tint, rect, space);
		self.corner(x, y, tint, rect, space);
		self.corner(x + side, y + side, tint, rect, space);
		self.corner(x, y + side, tint, rect, space);
	}
}

int main() {
	/* The conversion on the CPU, as ShimPainter.frameColor runs it. */
@CPU@
	if (!GPUDevice.isAvailable()) {
		print("SKIP: requires a GPU device");
		return 77;
	}
	var device = GPUDevice.open();
	var quads = SpaceQuads();
@QUADS@
	var vertices = new GPUBuffer<ShimPainterVertex>(device, quads.count, GPU_BUFFER_SHARED, GPU_BUFFER_USE_VERTEX);
	vertices.write(quads.vertices);
	var image = Image(2, 2);
	image.fill(RGBA(255, 255, 255, 255));
	var texture = GPUTexture2D.fromImage(device, image);
	var sampler = GPUSampler.create(device, GPU_FILTER_LINEAR, GPU_ADDRESS_CLAMP_TO_EDGE, GPU_FILTER_NEAREST, 1);
	var pipeline = GPURenderPipeline.create(device, shimPainterVertex, shimPainterPixel, GPURenderState().colorTarget(GPU_FORMAT_RGBA16_FLOAT, GPU_BLEND_ALPHA).cull(GPU_CULL_NONE));
	for (int frameSpace = 0; frameSpace < 4; frameSpace++) {
		var target = GPUTexture2D.create(device, @WIDTH@, @HEIGHT@, GPU_FORMAT_RGBA16_FLOAT, GPU_TEXTURE_USE_SAMPLED + GPU_TEXTURE_USE_RENDER_TARGET + GPU_TEXTURE_USE_COPY_SOURCE);
		var batch = GPUCommandBatch.begin(device);
		var pass = batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, 0.0, 0.0, 0.0, 1.0));
		pass.setVertexBuffer(0, vertices);
		pass.draw(pipeline, quads.count, 1, Float2((float)@WIDTH@, (float)@HEIGHT@), texture, sampler, frameSpace);
		pass.end();
		batch.submitAndWait();
		var texels = target.readbackFloats();
		for (int space = 0; space < 4; space++) {
			for (int index = 0; index < @COLUMNS@; index++) {
				int at = ((space * @BLOCK@ + @BLOCK@ / 2) * @WIDTH@ + index * @BLOCK@ + @BLOCK@ / 2) * 4;
				print(f"GPU {frameSpace} {space} {index} {texels.get(at)} {texels.get(at + 1)} {texels.get(at + 2)} {texels.get(at + 3)}");
			}
		}
		target.close();
	}
	pipeline.close();
	sampler.close();
	texture.close();
	vertices.close();
	device.close();
	return 0;
}
"""


class ColorSpaces:
    """The reference conversion, from each space's defining chromaticities."""

    @staticmethod
    def _solve(matrix, vector):
        """Cramer's rule for a 3x3 system."""

        def determinant(m):
            return (
                m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
            )

        whole = determinant(matrix)
        solved = []
        for column in range(3):
            replaced = [[vector[row] if at == column else matrix[row][at] for at in range(3)] for row in range(3)]
            solved.append(determinant(replaced) / whole)
        return solved

    @classmethod
    def to_xyz(cls, space):
        """The matrix from linear RGB of `space` to CIE XYZ, white at Y = 1."""
        columns = [(x / y, 1.0, (1.0 - x - y) / y) for x, y in PRIMARIES[space]]
        unscaled = [[columns[column][row] for column in range(3)] for row in range(3)]
        white = (D65[0] / D65[1], 1.0, (1.0 - D65[0] - D65[1]) / D65[1])
        scale = cls._solve(unscaled, white)
        return [[unscaled[row][column] * scale[column] for column in range(3)] for row in range(3)]

    @staticmethod
    def decode(value):
        magnitude = abs(value)
        light = magnitude / 12.92 if magnitude <= 0.04045 else ((magnitude + 0.055) / 1.055) ** 2.4
        return math.copysign(light, value)

    @staticmethod
    def encode(light):
        magnitude = abs(light)
        encoded = magnitude * 12.92 if magnitude <= 0.0031308 else 1.055 * magnitude ** (1 / 2.4) - 0.055
        return math.copysign(encoded, light)

    @classmethod
    def convert(cls, color, source, frame):
        if source == frame:
            return tuple(color)
        light = color if source == EXTENDED_LINEAR else [cls.decode(channel) for channel in color]
        matrix = cls.to_xyz(source)
        xyz = [sum(matrix[row][column] * light[column] for column in range(3)) for row in range(3)]
        primaries = cls._solve(cls.to_xyz(frame), xyz)
        return tuple(primaries if frame == EXTENDED_LINEAR else [cls.encode(channel) for channel in primaries])


def quads():
    """(column, space, color) of every block drawn."""
    drawn = [(index, space, color) for space in SPACES for index, color in enumerate(COLORS)]
    drawn.append((len(COLORS), EXTENDED_LINEAR, EXTENDED_COLOR))
    return drawn


def program_text() -> str:
    columns = len(COLORS) + 1
    blocks = "\n".join(
        f"\tquads.block({index}, {space}, {color[0]!r}f, {color[1]!r}f, {color[2]!r}f);"
        for index, space, color in quads()
    )
    cpu = "\n".join(
        f"\t{{ var converted = shimPainterColor(shimPainterLight(Float3({red}.0f / 255.0f, {green}.0f / 255.0f, "
        f"{blue}.0f / 255.0f), SHIM_SPACE_SRGB), {frame}); "
        f'print(f"CPU {frame} {at} {{converted.x}} {{converted.y}} {{converted.z}}"); }}'
        for frame in SPACES
        for at, (red, green, blue) in enumerate(BACKGROUNDS)
    )
    return (
        PROGRAM.replace("@VERTICES@", str(6 * len(quads())))
        .replace("@QUADS@", blocks)
        .replace("@CPU@", cpu)
        .replace("@COLUMNS@", str(columns))
        .replace("@WIDTH@", str(columns * BLOCK))
        .replace("@HEIGHT@", str(len(SPACES) * BLOCK))
        .replace("@BLOCK@", str(BLOCK))
    )


def test_the_reference_matrices_are_the_published_ones():
    """The chromaticity derivation reproduces the well-known sRGB to XYZ matrix
    and maps each space's white to the same XYZ."""
    srgb = ColorSpaces.to_xyz(SRGB)
    assert srgb[0] == pytest.approx([0.4124, 0.3576, 0.1805], abs=2e-4)
    assert srgb[1] == pytest.approx([0.2126, 0.7152, 0.0722], abs=2e-4)
    for space in SPACES:
        assert ColorSpaces.convert((1.0, 1.0, 1.0), SRGB, space) == pytest.approx((1.0, 1.0, 1.0), abs=1e-9)


def test_shim_painter_converts_between_color_spaces(native_project, native_compile, gui_provider_root):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "shimPainterColorSpaces"\n')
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
    lines = completed.stdout.splitlines()

    # The CPU conversion runs before a device is asked for, so it is checked on every host.
    cpu = {}
    for line in lines:
        if line.startswith("CPU "):
            frame, at, *channels = line.split()[1:]
            cpu[int(frame), int(at)] = tuple(float(channel) for channel in channels)
    assert len(cpu) == len(SPACES) * len(BACKGROUNDS), completed.stdout + completed.stderr
    for (frame, at), converted in cpu.items():
        background = tuple(channel / 255.0 for channel in BACKGROUNDS[at])
        assert converted == pytest.approx(ColorSpaces.convert(background, SRGB, frame), abs=2e-5), (frame, at)

    if completed.returncode == 77:
        pytest.skip("requires a GPU device")
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    drawn = {}
    for line in lines:
        if line.startswith("GPU "):
            frame, space, index, *channels = line.split()[1:]
            drawn[int(frame), int(space), int(index)] = tuple(float(channel) for channel in channels)
    mismatches = []
    for frame in SPACES:
        for index, space, color in quads():
            pixel = drawn[frame, space, index]
            expected = ColorSpaces.convert(color, space, frame)
            if space == frame:
                # Unconverted: one of the two half floats next to the color.
                # A GPU may round to the nearest or toward zero when it
                # stores a float in 16 bits.
                matches = all(abs(a - b) <= HALF_STEP * abs(b) + 1e-6 for a, b in zip(pixel[:3], color, strict=True))
            else:
                # Half-float storage and the shader's seven-digit matrices.
                matches = all(abs(a - b) <= 1.5e-3 + 1.5e-3 * abs(b) for a, b in zip(pixel[:3], expected, strict=True))
            if not matches or pixel[3] != 1.0:
                mismatches.append((frame, space, color, pixel, expected))
    assert not mismatches, f"{len(mismatches)} blocks differ, first {mismatches[:6]}"
    # The conversions are not the identity: P3 red is outside sRGB, and
    # extended white above 1.0 survives into an extended frame only as itself.
    assert drawn[EXTENDED_LINEAR, DISPLAY_P3, 0][1] < -0.01
    assert drawn[DISPLAY_P3, SRGB, 0][0] < 0.93
    assert drawn[EXTENDED_LINEAR, EXTENDED_LINEAR, len(COLORS)][0] == 2.5
