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
def test_ui_surface_draws_coalesces_and_places_native_views(native_project, native_compile, sanitize):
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
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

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
    # Unwind with a live surface and its textures still attached. Collection
    # must preserve the original exception and release GPU storage safely.
    failed = subprocess.run(
        [str(executable), "--fail-after-draw"],
        cwd=root,
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert failed.returncode == 1, (failed.stdout, failed.stderr)
    assert "PASS: ten state writes, one build" in failed.stdout
    assert "Unhandled exception: injected draw failure\n" in failed.stderr
    assert "Sanitizer" not in failed.stderr and "runtime error:" not in failed.stderr


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.macos_gui
def test_ui_surface_lifecycle_records_presents_and_closes_safely(native_project, native_compile, sanitize):
    """tests/native/gui/UISurfaceLifecycle.btrc: the renderer exists at the first record, a
    read-back frame is not presented twice, and a renderer kept past close is closed and safe
    to tear down with, under the address sanitizer too."""
    source, _sdk, _triple = native_project
    root = source.parent.parent
    source.write_text((REPO / "tests/native/gui/UISurfaceLifecycle.btrc").read_text())
    plan = root / "Lifecycle.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Lifecycle.c"
    generated.write_text(compiled.c_source)
    executable = root / "Lifecycle"

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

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
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1", "ASAN_OPTIONS": "detect_leaks=0"},
        capture_output=True,
        text=True,
        timeout=90,
    )
    if completed.returncode == 77:
        pytest.skip("requires a system font for UIFontSet")
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert completed.stdout.splitlines() == [
        "PASS: the first record sees the renderer",
        "PASS: presenting a frame a readback already presented does nothing",
        "PASS: the first frame draws the icon its record added",
        "PASS: a renderer kept past close is closed and refuses use",
        "PASS: the program tears down with the renderer still held",
    ], (completed.stdout, completed.stderr)
