"""A macOS GPU view configured for depth, 4x multisampling and each color space (tests/native/gui/gpu_view_configuration).

``Scene`` draws a near shape before a far one and reads the frame back: the
near one stays on top only with a depth attachment, and the slanted edges hold
quarter, half and three-quarter blends only with four samples. ``ColorSpaces``
configures the view for sRGB, Display P3, BT.2020 and extended linear float16
in turn and compares the view's answer with the CAMetalLayer's own pixel
format, color space and extended-range flag, read by an Objective-C probe that
does not go through the GPU driver, and with the frame's pixels.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

# MTLPixelFormatBGRA8Unorm, RGB10A2Unorm and RGBA16Float, with LayerProbe's color space code.
LAYERS = {
    "srgb": ("pixelFormat=80", "colorSpace=2"),
    "display-p3": ("pixelFormat=80", "colorSpace=3"),
    "rec2020": ("pixelFormat=90", "colorSpace=4"),
    "extended-linear-float16": ("pixelFormat=115", "colorSpace=5"),
}


def _run(native_project, native_compile, consumer: str, sanitize: bool) -> str:
    source, _sdk, _triple = native_project
    root = source.parent.parent / "configured"
    shutil.copytree(REPO / "tests/native/gui/gpu_view_configuration", root)
    plan = root / "Program.link.json"
    compiled = native_compile(root / f"{consumer}.btrc", plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(str(item) for item in compiled.diagnostics)
    assert not compiled.failure and not compiled.diagnostics, "the GPU view consumer must compile without warnings"
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    executable = root / "Program"

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    completed = subprocess.run(
        [str(executable)], cwd=root, env=apple_environment(), capture_output=True, text=True, timeout=60
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return completed.stdout


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.macos_gui
def test_configured_gpu_view_depth_tests_and_resolves_four_samples(native_project, native_compile, sanitize):
    output = _run(native_project, native_compile, "Scene", sanitize)
    lines = [line for line in output.splitlines() if line.startswith("view=")]
    # The first view: unconfigured, depth with 4 samples, depth and stencil with 1, 4 samples alone, then
    # depth with 4 samples in Display P3 or its fallback. The second view was configured before its first poll.
    assert [re.sub(r" space=\S+", "", line.split(" mixed=")[0]) for line in lines] == [
        "view=1 phase=0 depth=false samples=1 nearWins=false",
        "view=1 phase=1 depth=true samples=4 nearWins=true",
        "view=1 phase=2 depth=true samples=1 nearWins=true",
        "view=1 phase=3 depth=false samples=4 nearWins=false",
        "view=1 phase=4 depth=true samples=4 nearWins=true",
        "view=2 phase=0 depth=true samples=4 nearWins=true",
    ]
    assert "PASS: a configured GPU view depth-tests and resolves 4x multisampled frames" in output


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.macos_gui
def test_configured_gpu_view_presents_each_color_space_on_its_layer(native_project, native_compile, sanitize):
    output = _run(native_project, native_compile, "ColorSpaces", sanitize)
    lines = output.splitlines()
    wanted = [index for index, line in enumerate(lines) if line.startswith("wanted=")]
    assert [lines[index].split()[0] for index in wanted] == [
        "wanted=srgb",
        "wanted=display-p3",
        "wanted=rec2020",
        "wanted=extended-linear-float16",
    ]
    for index in wanted:
        fields = dict(field.split("=", 1) for field in lines[index].split())
        # A supported space is the active one; an unsupported one fell back, which the program checked.
        assert (fields["supported"] == "true") == (fields["active"] == fields["wanted"]), lines[index]
        layer = lines[index + 1]
        pixel_format, color_space = LAYERS[fields["active"]]
        assert pixel_format in layer and color_space in layer, layer
        extended = fields["active"] == "extended-linear-float16"
        assert f"wantsExtendedRange={'true' if extended else 'false'}" in layer, layer
        if extended:
            assert float(dict(field.split("=", 1) for field in layer.split()[1:])["potential"]) > 1.0, layer
            assert "readback red=2.000000 in a float16 frame" in lines[index + 2]
    assert "PASS: a GPU view presents in each color space its display supports and falls back in order" in output
