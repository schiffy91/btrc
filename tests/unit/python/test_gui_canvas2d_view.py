"""ICanvas2DView on the live macOS provider (tests/native/gui/canvas2d_view).

The program records one scene that uses every drawing command, reads the
window back through GUI.capture and checks the pixels itself. It then moves
the view without setting the drawing again, replaces the drawing and empties
the view, checking the picture each time.
"""

import subprocess

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


@pytest.mark.macos_gui
def test_canvas_view_draws_keeps_and_replaces_its_drawing(native_project, native_compile, gui_provider_root):
    root = native_project[0].parent.parent / "canvas-view"
    root.mkdir()
    plan = root / "Program.link.json"
    compiled = native_compile(REPO / "tests/native/gui/canvas2d_view/Main.btrc", plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(map(str, compiled.diagnostics))
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    env = {**apple_environment(), "BTRC_GUI_BACKGROUND": "1"}

    def run(command, **kwargs):
        return subprocess.run(command, env=env, **kwargs)

    viewer = root / "viewer"
    NativePlanBuilder(runner=run).build(
        plan_path=plan, generated_c=generated, output=viewer, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    result = subprocess.run([viewer], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "ok", result.stdout + result.stderr
