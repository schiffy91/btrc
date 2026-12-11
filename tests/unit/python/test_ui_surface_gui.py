"""UISurface hosts the drawn UI engine in a real AppKit window and GPU view."""

import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.macos_gui
def test_ui_surface_draws_coalesces_and_places_native_views(
    native_project, native_compile, sanitize
):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    source.write_text((REPO / "tests/native/gui/UISurfaceLive.btrc").read_text())
    plan = root / "Surface.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Surface.c"
    generated.write_text(compiled.c_source)
    executable = root / "Surface"

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run(
            [command[0], *flags, *command[1:]], env=apple_environment(), **kwargs
        )

    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    completed = subprocess.run(
        [str(executable)],
        cwd=root,
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert completed.stdout.splitlines() == [
        "PASS: ten state writes, one build",
        "PASS: the window shows the drawn frame",
        "PASS: the native field was arranged once and never again for an unchanged box",
    ]
