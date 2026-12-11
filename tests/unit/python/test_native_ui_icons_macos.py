"""Library.UI.Icons draws every logical icon from SF Symbols on macOS.

The program renders each logical name through AppKit and through the bundled
drawing, checks both cover a plausible share of the square, and writes the
pairs as a PNG contact sheet. Drawing an NSImage into a bitmap needs no window
or display connection, so this runs on hosted runners too.
"""

import subprocess
from pathlib import Path

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = ROOT / "tests/native/gui/icons/IconSymbolsSheet.btrc"


def test_every_logical_icon_has_an_sf_symbol(native_project, native_compile):
    source, _, _ = native_project
    package = source.parent.parent
    source.write_text(PROGRAM.read_text())
    plan = package / "Sheet.link.json"
    result = native_compile(source, plan_path=plan)
    assert result.successful, str(result.failure) + str(result.diagnostics)
    generated = package / "Sheet.c"
    generated.write_text(result.c_source)
    executable = package / "Sheet"

    def runner(command, **kwargs):
        flags = ["-O1"] if Path(command[0]).name in {"clang", "clang++"} else []
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    sheet = package / "symbols.png"
    ran = subprocess.run(
        [str(executable), str(sheet)],
        env=apple_environment(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "source: SF Symbols" in ran.stdout
    assert "drawn: 61 of 61" in ran.stdout
    assert sheet.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
