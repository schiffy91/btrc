"""Prefabs mounted in a real window, on Wayland in a private headless session.

tests/native/gui/PrefabLive.btrc mounts a file prefab from `.ui.toml`,
patches a bound prop, runs its command through a toggle, registers the
prefab again (hot reload), mounts a prefab whose body uses itself, and
reloads a version that cannot mount.
"""

import os
import subprocess
import sys

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.test_first_party_wayland_window import wayland_session_env
from tests.unit.python.test_headless_session import ROOT, SESSION, _require_session_tools

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="requires Linux Wayland client and compositor")

PROGRAM = ROOT / "tests/native/gui/PrefabLive.btrc"
EXPECTED = [
    "PASS: a .ui.toml use mounts the prefab with its props and slot",
    "PASS: a bound prop patches its label in place",
    "PASS: registering the prefab again swaps in new views and releases the old bindings",
    "PASS: a prefab whose body uses itself fails as it mounts",
    "PASS: a reload that cannot mount keeps the old views and says why",
    "PASS: the toggle runs its command and shows it checked",
    "PASS: unmounted uses stop following the registry",
]


def build(work):
    """PrefabLive built with the reference compiler through its link plan."""
    _require_session_tools("labwc")
    work.mkdir(parents=True, exist_ok=True)
    generated, plan, program = work / "program.c", work / "program.json", work / "program"
    environment = {**os.environ, "BTRC_HOME": str(ROOT / "src")}
    command = [sys.executable, "-m", "src.compiler.python.main", str(PROGRAM), "--emit-link-plan", str(plan), "-o", str(generated)]
    result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=900)
    assert result.returncode == 0, result.stdout + result.stderr
    NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=program)
    return program


def test_prefabs_mount_patch_run_commands_and_reload_in_a_wayland_window(tmp_path):
    program = build(tmp_path / "prefab")
    result = subprocess.run(
        [str(SESSION), "--wayland", "--", str(program)],
        env=wayland_session_env() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == EXPECTED
