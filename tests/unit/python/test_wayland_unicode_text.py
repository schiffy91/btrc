"""Labels and a text field with symbols, emoji, CJK, Arabic, combining marks and a missing glyph, checked pixel by pixel on a headless compositor."""

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import DependencyAudit
from tests.harness.toolchains import C_COMPILE_TIMEOUT
from tests.unit.python.linux_provider_fixtures import require_linux_reader, transpile_provider_program
from tests.unit.python.synthetic_fonts import color_font, outline_font
from tests.unit.python.test_first_party_wayland_window import (
    NATIVE,
    PROVIDER,
    ROOT,
    SESSION,
    client,  # noqa: F401
    input_device,  # noqa: F401
    native_wayland_root,  # noqa: F401
    wayland_session_env,
)
from tests.unit.python.test_wayland_button_titles import compare


def _dejavu() -> Path | None:
    """DejaVu Sans covers the symbols, Arabic and combining marks; the dev shell's font configuration names it."""
    configuration = os.environ.get("BTRC_FONTS_CONFIG", "")
    if configuration and Path(configuration).is_file():
        for directory in re.findall(r"<dir>([^<]+)</dir>", Path(configuration).read_text(encoding="utf-8")):
            for found in Path(directory).glob("**/DejaVuSans.ttf"):
                return found
    return None


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_unicode_text_on_the_compositor(frontend, native_wayland_root, input_device, tmp_path, request):  # noqa: F811
    require_linux_reader()
    dejavu = _dejavu()
    if dejavu is None:
        pytest.skip("needs DejaVu Sans from the dev shell's BTRC_FONTS_CONFIG")
    generated, plan, program = (tmp_path / name for name in ("unicode.c", "unicode.json", "unicode"))
    transpile_provider_program(
        NATIVE / "WaylandUnicodeText.btrc", generated, plan, frontend, request, native_wayland_root
    )
    native = json.loads(plan.read_text())
    assert not native["pkg-config"]
    linked = {unit["path"] for unit in native["units"]}
    sources = [PROVIDER / name for name in ("ControlText.c", "TextLines.c", "Label.c", "TextField.c", "EditBuffer.c")]
    if not any(path.endswith("/UnicodeBridge.c") for path in linked):
        sources.append(ROOT / "src/stdlib/Core/Text/Unicode/LineBreak.c")
    objects = []
    for source in [
        NATIVE / "WaylandUnicodeText.c",
        *(s for s in sources if not any(path.endswith("/" + s.name) for path in linked)),
    ]:
        obj = tmp_path / (source.stem + ".o")
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic-errors",
                f"-I{PROVIDER}",
                "-c",
                source,
                "-o",
                obj,
            ],
            check=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        objects.append(str(obj))
    NativePlanBuilder().build(
        plan_path=plan,
        generated_c=generated,
        output=program,
        optimization=0,
        compile_flags=["-ffunction-sections", "-fdata-sections"],
        link_flags=[*objects, "-Wl,--gc-sections", "-lm"],
    )
    assert not DependencyAudit().binary_problems(program, f"linux-{platform.machine()}")
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    shutil.copyfile(dejavu, fonts / "DejaVuSans.ttf")
    # Fallback faces the desktop font lacks: blocks for two ideographs, and
    # a color strike whose emoji is a red square.
    outline_font(
        fonts / "ideographs.ttf", "Test Ideographs", {0x4E2D: (100, -100, 900, 700), 0x6587: (200, 0, 800, 600)}
    )
    color_font(fonts / "emoji.ttf", "Test Emoji", {0x1F600: (230, 30, 30, 255)})
    config = tmp_path / "fonts.conf"
    config.write_text(
        f"<fontconfig><dir>{escape(str(fonts))}</dir>"
        "<alias><family>sans-serif</family><prefer><family>DejaVu Sans</family><family>Test Ideographs</family></prefer></alias>"
        "<alias><family>emoji</family><prefer><family>Test Emoji</family></prefer></alias></fontconfig>"
    )
    subprocess.run(
        [SESSION, "--wayland", "--", sys.executable, __file__, program, input_device, config],
        env=wayland_session_env(),
        check=True,
        timeout=60,
    )


if __name__ == "__main__":
    compare(*sys.argv[1:], size=(200, 168))
