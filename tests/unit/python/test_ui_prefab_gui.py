"""One prefab mounted natively and themed in a real AppKit window.

tests/native/gui/PrefabThemedLive.btrc mounts the Toggle prefab twice, with
the platform's toggle button and drawn on a GPU view, and drives both
through the same command; a themed Toolbar draws a Button use from its slot
on its own surface. No input is injected.
"""

import subprocess

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

EXPECTED = [
    "PASS: the native toggle is a platform button and the themed toggle and toolbar draw on GPU views",
    "PASS: activating the native toggle runs the command and the themed toggle shows it checked",
    "PASS: pressing the themed toggle runs the same command and the native toggle shows it",
    "PASS: an assistive press on the themed toggle runs the command too",
    "PASS: a themed button in a themed toolbar's slot draws on the toolbar's surface and runs its command",
]


@pytest.mark.macos_gui
def test_one_prefab_renders_native_and_themed_and_runs_the_same_commands(native_project, native_compile):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    source.write_text((REPO / "tests/native/gui/PrefabThemedLive.btrc").read_text())
    plan = root / "Prefabs.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Prefabs.c"
    generated.write_text(compiled.c_source)
    executable = root / "Prefabs"

    def runner(command, **kwargs):
        return subprocess.run(command, env=apple_environment(), **kwargs)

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
    assert completed.stdout.splitlines() == EXPECTED
