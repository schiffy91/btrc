"""PipeProcess.killOnDrop ends the child when its parent dies without cleaning up."""

import os
import signal
import subprocess
import time

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project

PARENT = """import Library.System.FileSystem;
import Library.System.Process;

int main(Vector<string> args) {
	var child = PipeProcess("/bin/sh", ["-c", "exec sleep 120"], killOnDrop=args.get(0) == "owned");
	FileSystem.writeText(args.get(1), f"{child.pid()}");
	Timer.sleepMillis(120000);
	return 0;
}
"""


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _gone_within(pid, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("owned", [True, False])
def test_pipe_child_follows_a_killed_parent_only_with_kill_on_drop(native_project, native_compile, tmp_path, owned):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "pipeParentDeath"\n')
    source.write_text(PARENT)
    plan = root / "Parent.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Parent.c"
    generated.write_text(compiled.c_source)

    def runner(command, **kwargs):
        return subprocess.run(command, env=apple_environment(), **kwargs)

    binary = root / "parent"
    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=binary, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )

    report = tmp_path / "child.pid"
    parent = subprocess.Popen([binary, "owned" if owned else "left", report])
    child = None
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not (report.exists() and report.read_text().strip()):
            time.sleep(0.05)
        child = int(report.read_text())
        assert _alive(child) and parent.poll() is None

        # SIGKILL runs no destructor, so only the operating system can end the child.
        parent.send_signal(signal.SIGKILL)
        parent.wait(timeout=30)
        if owned:
            assert _gone_within(child, 10), "the child outlived its killed parent"
        else:
            assert not _gone_within(child, 1.5), "a child without killOnDrop should be left running"
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=30)
        if child is not None and _alive(child):
            os.kill(child, signal.SIGKILL)
