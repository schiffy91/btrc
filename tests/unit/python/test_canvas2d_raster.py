"""The portable canvas rasterizer draws the canvas view's test scene to the same pixels."""

import subprocess
from pathlib import Path

from tests.harness.toolchains import C_COMPILE_TIMEOUT
from tests.unit.python.asan_toolchain import asan_environment, find_asan_compiler

REPO = Path(__file__).resolve().parents[3]
NATIVE = REPO / "src/stdlib/UI/Native"


def test_canvas_rasterizer_draws_the_scene_under_sanitizers(tmp_path):
    """tests/native/canvas2d/RasterTest.c holds the pixels and prints the first one that is wrong."""
    compiler = find_asan_compiler(tmp_path)
    environment = asan_environment(compiler)
    program = tmp_path / "RasterTest"
    subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            REPO / "tests/native/canvas2d/RasterTest.c",
            NATIVE / "Canvas2DRaster.c",
            NATIVE / "Canvas2DList.c",
            "-lm",
            "-o",
            program,
        ],
        check=True,
        env=environment,
        timeout=C_COMPILE_TIMEOUT,
    )
    result = subprocess.run([program], capture_output=True, text=True, env=environment, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "ok\n"
