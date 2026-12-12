"""Real process exclusion for native GUI pytest leases; no GUI/compiler is launched."""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

# Execution inventory: these bodies launch actual AppKit applications/windows.
# Compile-only imports, headless GPU devices and text rasters are intentionally absent.
APPKIT_TESTS = {
    "test_native_gui_appkit.py": {
        "test_macos_gpu_surface_owner_resize_and_close",
        "test_native_window_keyboard_monitor",
        "test_macos_panel_and_progress_controls",
        "test_portable_native_example_edit_apply_and_quit",
        "test_macos_view_capture_owns_native_pixels",
        "test_native_capture_composes_with_image_io",
        "test_macos_window_live_resize_sync_dispatch",
    },
    "test_native_app_runtime.py": {
        "test_btrc_directory_picker_appkit",
        "test_btrc_text_field_and_scroll_view_appkit",
    },
    "test_native_pointer_runtime.py": {"test_native_pointer_routing"},
    "test_native_control_sizing_runtime.py": {"test_native_control_sizing"},
    "test_native_tray_runtime.py": {"test_native_tray_lifecycle"},
    "test_native_gpu_child.py": {"test_native_gpu_child_renders_and_reads_pixels"},
    "test_native_gpu_view_configuration.py": {
        "test_configured_gpu_view_depth_tests_and_resolves_four_samples",
        "test_configured_gpu_view_presents_each_color_space_on_its_layer",
    },
    "test_native_objective_c_delegates.py": {
        "test_stored_objective_c_window_delegate",
        "test_stored_objective_c_button_action",
    },
    "test_native_ui_shell_macos.py": {"test_macos_native_shell"},
    "test_native_ui_menus_macos.py": {"test_native_menus"},
}


class GuiProcesses:
    def __init__(self, root, marker="macos_gui", platform="darwin"):
        self.root = root
        self.marker = marker
        self.platform = platform
        self.processes = {}
        (root / "conftest.py").write_text(
            "import hashlib, json, os, sys\nfrom pathlib import Path\nfrom types import SimpleNamespace\nimport pytest\n"
            "from tests import conftest as owner\n"
            "gui_lock_path = None\n"
            "owner_path = Path(owner.__file__).resolve()\n"
            "assert owner_path == Path(os.environ['LEASE_OWNER_PATH']), 'Wrong GUI fixture owner'\n"
            "owner_sha = hashlib.sha256(owner_path.read_bytes()).hexdigest()\n"
            "assert owner_sha == os.environ['LEASE_OWNER_SHA256'], 'Changed GUI fixture owner'\n"
            "Path(os.environ['LEASE_ROLE'] + '.owner.json').write_text(json.dumps({'path': str(owner_path), 'sha256': owner_sha}))\n"
            "pytest_plugins = ['tests.conftest']\n"
            # Replace only the fixture owner's view of the platform. The real
            # kernel lock is exercised on POSIX, including Linux CI; no AppKit claim.
            "owner.sys = SimpleNamespace(**(vars(sys) | {'platform': os.environ['LEASE_PLATFORM']}))\n"
            # Observe actual kernel contention. Setup readiness alone cannot
            # prove that a contender has reached the lease on a busy runner.
            "if os.name == 'posix':\n"
            "    import fcntl\n"
            "    original_flock = fcntl.flock\n"
            "    def observed_flock(*args, **kwargs):\n"
            "        try:\n"
            "            return original_flock(*args, **kwargs)\n"
            "        except BlockingIOError:\n"
            "            expected = gui_lock_path\n"
            "            if expected is not None and expected.exists() and os.path.samestat(os.fstat(args[0]), expected.stat()):\n"
            "                Path(os.environ['LEASE_ROLE'] + '.blocked').write_text(str(expected.resolve()))\n"
            "            elif expected is not None:\n"
            "                for ticket in expected.with_name(expected.name + '.queue').glob('*.ticket'):\n"
            "                    try: matches = os.path.samestat(os.fstat(args[0]), ticket.stat())\n"
            "                    except FileNotFoundError: continue\n"
            "                    if matches: Path(os.environ['LEASE_ROLE'] + '.blocked').write_text(str(expected.resolve()))\n"
            "            raise\n"
            "    fcntl.flock = observed_flock\n"
            "if os.environ.get('LEASE_TIMEOUT'):\n"
            "    original = owner._gui_exclusive\n"
            "    def bounded(path, **kwargs):\n"
            "        return original(path, **(kwargs | {'timeout': float(os.environ['LEASE_TIMEOUT'])}))\n"
            "    owner._gui_exclusive = bounded\n"
            "def pytest_configure(config):\n"
            "    global gui_lock_path\n"
            "    gui_lock_path = config.cache.mkdir('macos-gui' if os.environ['LEASE_PLATFORM'] == 'darwin' else 'linux-gui') / 'execution.lock'\n"
            "    assert config.inipath.resolve() == Path(os.environ['LEASE_CONFIG']), 'Wrong GUI pytest configuration'\n"
            "    assert Path(config.getini('cache_dir')).resolve() == Path(os.environ['LEASE_CACHE']), 'Wrong GUI pytest cache'\n"
            "    config.addinivalue_line('markers', 'macos_gui: shared AppKit session')\n"
            "    config.addinivalue_line('markers', 'linux_gui: shared Linux display session')\n"
            "@pytest.hookimpl(tryfirst=True)\n"
            "def pytest_runtest_setup(item):\n"
            "    Path(os.environ['LEASE_ROLE'] + '.ready').touch()\n"
        )
        (root / "test_process.py").write_text(
            "import os, time, subprocess, sys\nfrom pathlib import Path\nimport pytest\n"
            "def journey():\n"
            "    role = os.environ['LEASE_ROLE']\n"
            "    Path(role + '.entered').touch()\n"
            "    if role == 'holder':\n"
            "        deadline = time.monotonic() + 20\n"
            "        while not Path('release').exists():\n"
            "            assert time.monotonic() < deadline, 'parent did not release holder'\n"
            "            time.sleep(0.01)\n"
            "        assert os.environ.get('LEASE_FAIL') != '1', 'deliberate holder failure'\n"
            "@pytest.fixture\ndef journey_fixture():\n"
            "    role = os.environ['LEASE_ROLE']\n"
            "    Path(role + '.setup').touch()\n"
            "    yield\n"
            "    Path(role + '.teardown').touch()\n"
            "    if os.environ.get('LEASE_TEARDOWN') == '1':\n"
            "        deadline = time.monotonic() + 20\n"
            "        while not Path('teardown.release').exists():\n"
            "            assert time.monotonic() < deadline, 'parent did not release teardown'\n"
            "            time.sleep(0.01)\n"
            f"@pytest.mark.{marker}\ndef test_gui(journey_fixture):\n    journey()\n"
            "def test_ordinary(journey_fixture):\n    journey()\n"
            "def test_orchestrator(journey_fixture):\n"
            "    journey()\n"
            "    subprocess.run([sys.executable, '-m', 'pytest', '-q', '-c', os.environ['LEASE_CONFIG'],\n"
            "                    '--rootdir=' + str(Path.cwd()), '--confcutdir=' + str(Path.cwd()), '-o', 'cache_dir=' + os.environ['LEASE_CACHE'], '--skip-report=' + str(Path.cwd() / 'nested-skip-report.json'), 'test_process.py::test_gui'],\n"
            "                   env=os.environ | {'LEASE_ROLE': 'nested'}, check=True, timeout=15)\n"
        )

    def start(
        self,
        role,
        *,
        marked=True,
        fail=False,
        platform=None,
        timeout=None,
        teardown=False,
        node=None,
        selection=None,
        arguments=(),
    ):
        environment = os.environ | {
            "PYTHONPATH": str(REPO),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_ADDOPTS": "",
            "LEASE_PLATFORM": platform or self.platform,
            "LEASE_CONFIG": str((REPO / "src/compiler/python/pyproject.toml").resolve()),
            "LEASE_CACHE": str((self.root / ".pytest_cache").resolve()),
            "LEASE_OWNER_PATH": str((REPO / "tests/conftest.py").resolve()),
            "LEASE_OWNER_SHA256": hashlib.sha256((REPO / "tests/conftest.py").read_bytes()).hexdigest(),
            "LEASE_ROLE": role,
            "LEASE_FAIL": "1" if fail else "0",
            "LEASE_TIMEOUT": "" if timeout is None else str(timeout),
            "LEASE_TEARDOWN": "1" if teardown else "0",
        }
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-c",
                environment["LEASE_CONFIG"],
                "--rootdir=" + str(self.root),
                "--confcutdir=" + str(self.root),
                "-o",
                "cache_dir=" + environment["LEASE_CACHE"],
                f"--skip-report={self.root / (role + '-skip-report.json')}",
                *arguments,
                selection or "test_process.py::" + (node or ("test_gui" if marked else "test_ordinary")),
            ],
            cwd=self.root,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.processes[role] = process
        return process

    def wait(self, role, event):
        deadline = time.monotonic() + 15
        while not (self.root / f"{role}.{event}").exists():
            process = self.processes[role]
            assert process.poll() is None, process.communicate()[0]
            assert time.monotonic() < deadline, f"{role} did not reach {event}"
            time.sleep(0.01)

    def wait_for_contention_or_entry(self, role, *, parent=None):
        """Wait for real lock contention or the body, never just process setup."""
        deadline = time.monotonic() + 15
        while not any((self.root / f"{role}.{event}").exists() for event in ("blocked", "entered")):
            process = self.processes[parent or role]
            assert process.poll() is None, process.communicate()[0]
            assert time.monotonic() < deadline, f"{role} reached neither kernel contention nor its body"
            time.sleep(0.01)

    def finish(self, role, expected=0):
        process = self.processes[role]
        output = process.communicate(timeout=15)[0]
        assert process.returncode == expected, output
        return output

    def release(self):
        (self.root / "release").touch()

    def close(self):
        self.release()
        (self.root / "teardown.release").touch()
        for process in self.processes.values():
            if os.name == "posix":
                # The nested orchestration regression has a child pytest.
                # Kill its process group even if the outer leader has exited.
                # Reap an exited leader before signalling its remaining group.
                # Darwin may report EPERM for an unreaped zombie-only group.
                process.poll()
                with suppress(ProcessLookupError):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except PermissionError:
                        # A leader can exit between poll and killpg. Retry only
                        # after proving its exit; never ignore a live denial or
                        # assume that its descendants have also exited.
                        if process.poll() is None:
                            raise
                        os.killpg(process.pid, signal.SIGKILL)
            elif process.poll() is None:
                process.kill()
            process.communicate(timeout=15)


@pytest.mark.parametrize("explicit", [None, "joined", "separate"])
def test_gui_child_reports_are_isolated_and_explicit_paths_win(tmp_path, explicit):
    processes = GuiProcesses(tmp_path)
    # Give the child a sentinel default so the regression detects default-path
    # writes without racing unrelated pytest sessions in the real repository.
    default_report = tmp_path / "repository-default.json"
    default_report.write_bytes(b"parent session evidence\n")
    with (tmp_path / "conftest.py").open("a") as stream:
        stream.write(
            "\nfrom tests.harness import skips\nskips.DEFAULT_REPORT = Path('repository-default.json').resolve()\n"
        )
    selected = tmp_path / "explicit.json"
    arguments = (
        ()
        if explicit is None
        else (f"--skip-report={selected}",)
        if explicit == "joined"
        else ("--skip-report", str(selected))
    )
    try:
        processes.start("ordinary", marked=False, arguments=arguments)
        processes.finish("ordinary")
        default = tmp_path / "ordinary-skip-report.json"
        report = json.loads((default if explicit is None else selected).read_text())
        assert report["tests"] == {"test_process.py::test_ordinary": "passed"}
        if explicit is not None:
            assert not default.exists()
        assert default_report.read_bytes() == b"parent session evidence\n"
    finally:
        processes.close()


@pytest.fixture(params=[("macos_gui", "darwin"), ("linux_gui", "linux")], ids=["macos", "linux"])
def gui_processes(tmp_path, request):
    processes = GuiProcesses(tmp_path, *request.param)
    try:
        yield processes
    finally:
        processes.close()


def test_native_gui_lease_excludes_other_gui_workers_but_not_ordinary_work(gui_processes):
    processes = gui_processes
    processes.start("holder")
    processes.wait("holder", "entered")
    processes.start("contender")
    processes.wait("contender", "ready")
    processes.wait_for_contention_or_entry("contender")
    processes.start("ordinary", marked=False)
    processes.wait("ordinary", "entered")
    processes.finish("ordinary")
    if os.name == "nt":
        # The macOS-only fixture must leave Windows execution untouched.
        processes.wait("contender", "entered")
    else:
        assert not (processes.root / "contender.entered").exists(), "Native GUI workers overlapped"
        assert not (processes.root / "contender.setup").exists(), "Native GUI fixture setup overlapped"
    processes.release()
    processes.finish("holder")
    processes.wait("contender", "entered")
    processes.finish("contender")


@pytest.mark.parametrize("release", ["exception", "process-death"])
def test_native_gui_lease_releases_after_failed_or_dead_owner(gui_processes, release):
    processes = gui_processes
    holder = processes.start("holder", fail=True)
    processes.wait("holder", "entered")
    processes.start("contender")
    processes.wait("contender", "ready")
    processes.wait_for_contention_or_entry("contender")
    if release == "process-death":
        holder.kill()
        holder.communicate(timeout=15)
        assert holder.returncode != 0
    else:
        processes.release()
        assert "deliberate holder failure" in processes.finish("holder", expected=1)
    processes.wait("contender", "entered")
    processes.finish("contender")


def test_native_gui_marker_does_not_serialize_other_platform_workers(gui_processes):
    processes = gui_processes
    processes.start("holder", platform="darwin" if processes.platform == "linux" else "linux")
    processes.wait("holder", "entered")
    processes.start("contender", platform="darwin" if processes.platform == "linux" else "linux")
    processes.wait("contender", "entered")
    processes.finish("contender")
    processes.release()
    processes.finish("holder")


def test_all_known_appkit_execution_tests_claim_the_gui_session(tmp_path):
    records = tmp_path / "collection.json"
    (tmp_path / "gui_collection.py").write_text(
        "import json\nfrom pathlib import Path\n"
        "def pytest_collection_modifyitems(items):\n"
        "    records = [(item.path.name, item.originalname, "
        "item.get_closest_marker('macos_gui') is not None) for item in items]\n"
        f"    Path({str(records)!r}).write_text(json.dumps(records))\n"
    )
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join([str(tmp_path), str(REPO)]),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_ADDOPTS": "",
    }
    collected = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(REPO / "src/compiler/python/pyproject.toml"),
            "--collect-only",
            "-q",
            "-p",
            "gui_collection",
            *(str(REPO / "tests/unit/python" / filename) for filename in APPKIT_TESTS),
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    observed = json.loads(records.read_text())
    for filename, expected in APPKIT_TESTS.items():
        for name in expected:
            cases = [marked for file, function, marked in observed if file == filename and function == name]
            assert cases, f"review removed/renamed AppKit execution: {filename}::{name}"
            assert all(cases), f"uncoordinated AppKit execution: {filename}::{name}"


def test_native_gui_lease_covers_fixture_teardown(gui_processes):
    processes = gui_processes
    processes.start("holder", teardown=True)
    processes.wait("holder", "entered")
    processes.release()
    processes.wait("holder", "teardown")
    processes.start("contender")
    processes.wait("contender", "ready")
    processes.wait_for_contention_or_entry("contender")
    processes.start("ordinary", marked=False)
    processes.wait("ordinary", "entered")
    processes.finish("ordinary")
    if os.name != "nt":
        assert not (processes.root / "contender.setup").exists(), "Native GUI teardown overlaps next setup"
    (processes.root / "teardown.release").touch()
    processes.finish("holder")
    processes.wait("contender", "entered")
    processes.finish("contender")


def test_native_gui_lease_timeout_reports_holder_and_keeps_it_exclusive(gui_processes):
    processes = gui_processes
    holder = processes.start("holder")
    processes.wait("holder", "entered")
    processes.start("contender", timeout=0.2)
    if os.name == "nt":
        processes.wait("contender", "entered")
        processes.finish("contender")
    else:
        output = processes.finish("contender", expected=1)
        assert "Timed out after 0.2s waiting for" in output
        assert "execution.lock" in output
        assert '"pid": ' + str(holder.pid) in output
        assert "test_process.py::test_gui" in output
        assert not (processes.root / "contender.setup").exists()
    assert holder.poll() is None
    processes.release()
    processes.finish("holder")
    processes.start("successor")
    processes.wait("successor", "entered")
    processes.finish("successor")


def test_native_gui_unmarked_orchestrator_waits_without_owning_child_lease(gui_processes):
    processes = gui_processes
    processes.start("holder")
    processes.wait("holder", "entered")
    processes.start("orchestrator", node="test_orchestrator")
    processes.wait("orchestrator", "entered")
    # The unmarked parent reaches its body while another process holds the
    # lease. Its marked child waits on that same lock, with no inheritance
    # token that could let other workers overlap it.
    deadline = time.monotonic() + 10
    while not (processes.root / "nested.ready").exists():
        assert processes.processes["orchestrator"].poll() is None
        assert time.monotonic() < deadline, "nested pytest did not reach setup"
        time.sleep(0.01)
    processes.wait_for_contention_or_entry("nested", parent="orchestrator")
    if os.name != "nt":
        assert not (processes.root / "nested.setup").exists()
    processes.start("ordinary", marked=False)
    processes.wait("ordinary", "entered")
    processes.finish("ordinary")
    processes.release()
    processes.finish("holder")
    processes.finish("orchestrator")
    assert (processes.root / "nested.entered").exists()
    assert (processes.root / "nested.teardown").exists()
    for role, name in (("orchestrator", "test_orchestrator"), ("nested", "test_gui")):
        report = json.loads((processes.root / f"{role}-skip-report.json").read_text())
        assert report["tests"] == {f"test_process.py::{name}": "passed"}


LINUX_GUI_TESTS = {
    "test_native_linux_providers.py": [
        "test_linux_gui_shutdown_deadline",
        "test_linux_gui_gpu_view_reparent",
    ],
    "test_native_ui_linux_spike.py": ["test_linux_event_boundary", "test_linux_controls_are_placed_at_show"],
    "test_native_ui_shell_linux.py": ["test_linux_native_shell"],
    "test_native_ui_conformance.py": ["test_linux_conformance_case"],
}


def test_all_known_linux_display_tests_claim_the_gui_session(tmp_path):
    records = tmp_path / "collection.json"
    (tmp_path / "gui_collection.py").write_text(
        "import json\nfrom pathlib import Path\n"
        "def pytest_collection_modifyitems(items):\n"
        "    records = [(item.path.name, item.originalname, "
        "item.get_closest_marker('linux_gui') is not None) for item in items]\n"
        f"    Path({str(records)!r}).write_text(json.dumps(records))\n"
    )
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join([str(tmp_path), str(REPO)]),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_ADDOPTS": "",
    }
    collected = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(REPO / "src/compiler/python/pyproject.toml"),
            "--collect-only",
            "-q",
            "-p",
            "gui_collection",
            *(str(REPO / "tests/unit/python" / filename) for filename in LINUX_GUI_TESTS),
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    observed = json.loads(records.read_text())
    for filename, expected in LINUX_GUI_TESTS.items():
        for name in expected:
            cases = [marked for file, function, marked in observed if file == filename and function == name]
            assert cases, f"review removed/renamed Linux display execution: {filename}::{name}"
            assert all(cases), f"uncoordinated Linux display execution: {filename}::{name}"


def test_macos_gui_loadgroup_keeps_one_worker_and_cross_session_exclusion(tmp_path):
    processes = GuiProcesses(tmp_path)
    (tmp_path / "test_grouped.py").write_text(
        "import json, os, time\nfrom pathlib import Path\nimport pytest\n"
        "@pytest.fixture\ndef lifecycle(request):\n"
        "    name = request.node.originalname + '-' + str(request.node.callspec.params['number'])\n"
        "    Path(name + '.setup').touch()\n"
        "    yield\n"
        "    Path(name + '.teardown').touch()\n"
        "def record(name, number):\n"
        "    Path(name + '-' + str(number) + '.entered').touch()\n"
        "    Path(name + '-' + str(number) + '.json').write_text(json.dumps({\n"
        "        'worker': os.environ['PYTEST_XDIST_WORKER'],\n"
        "        'workers': int(os.environ['PYTEST_XDIST_WORKER_COUNT'])}))\n"
        "@pytest.mark.parametrize('number', range(2))\n"
        "def test_ordinary(number, lifecycle):\n"
        "    record('ordinary', number)\n"
        "@pytest.mark.macos_gui\n@pytest.mark.parametrize('number', range(6))\n"
        "def test_grouped(number, lifecycle):\n"
        "    record('gui', number)\n"
        "    deadline = time.monotonic() + 20\n"
        "    while not Path('group.release').exists():\n"
        "        assert time.monotonic() < deadline, 'parent did not release grouped journey'\n"
        "        time.sleep(0.01)\n"
    )
    try:
        processes.start("holder")
        processes.wait("holder", "entered")
        processes.start(
            "grouped",
            selection="test_grouped.py",
            arguments=("-p", "xdist.plugin", "--dist=loadgroup", "-n", "3"),
        )
        if os.name != "nt":
            processes.wait("grouped", "blocked")
        # Ordinary workers progress while another pytest session owns AppKit.
        for number in range(2):
            deadline = time.monotonic() + 15
            while not (tmp_path / f"ordinary-{number}.entered").exists():
                assert processes.processes["grouped"].poll() is None
                assert time.monotonic() < deadline, "Ordinary worker blocked by grouped AppKit work"
                time.sleep(0.01)
        if os.name != "nt":
            assert not list(tmp_path.glob("test_grouped-*.setup")), "Grouped worker bypassed external GUI lease"
        processes.release()
        processes.finish("holder")
        (tmp_path / "group.release").touch()
        processes.finish("grouped")
        gui = [json.loads((tmp_path / f"gui-{number}.json").read_text()) for number in range(6)]
        ordinary = [json.loads((tmp_path / f"ordinary-{number}.json").read_text()) for number in range(2)]
        assert all(row["workers"] == 3 for row in gui + ordinary)
        assert len({row["worker"] for row in gui + ordinary}) == 3
        assert len({row["worker"] for row in gui}) == 1, "AppKit cases were scheduled onto competing workers"
        for name, count in (("test_ordinary", 2), ("test_grouped", 6)):
            for number in range(count):
                assert (tmp_path / f"{name}-{number}.setup").exists()
                assert (tmp_path / f"{name}-{number}.teardown").exists()
    finally:
        (tmp_path / "group.release").touch()
        processes.close()


def test_cross_platform_gui_journey_uses_the_host_group(tmp_path):
    platform = "darwin" if sys.platform == "darwin" else "linux"
    group = "macos_gui" if platform == "darwin" else "linux_gui"
    processes = GuiProcesses(tmp_path, marker=group, platform=platform)
    (tmp_path / "test_journey.py").write_text(
        "import pytest\n"
        "@pytest.mark.macos_gui\n"
        "@pytest.mark.linux_gui\n"
        "def test_journey(request):\n"
        f"    assert request.node.nodeid.endswith('@{group}')\n"
    )
    try:
        processes.start(
            "journey", selection="test_journey.py", arguments=("-p", "xdist.plugin", "-n", "2", "--dist=loadgroup")
        )
        processes.finish("journey")
        report = json.loads((tmp_path / "journey-skip-report.json").read_text())
        assert report["tests"] == {"test_journey.py::test_journey": "passed"}
    finally:
        processes.close()


def test_macos_gui_loadgroup_rejects_a_combined_resource_group(tmp_path):
    processes = GuiProcesses(tmp_path)
    (tmp_path / "test_conflict.py").write_text(
        "from pathlib import Path\nimport pytest\n"
        "@pytest.mark.macos_gui\n@pytest.mark.xdist_group(name='another-resource')\n"
        "def test_conflict():\n    Path('unexpected-entry').touch()\n"
    )
    try:
        processes.start(
            "conflict",
            selection="test_conflict.py",
            arguments=("-p", "xdist.plugin", "--dist=loadgroup", "--collect-only"),
        )
        output = processes.finish("conflict", expected=4)
        assert "macos_gui cannot combine with another xdist_group" in output
        assert not (tmp_path / "unexpected-entry").exists()
    finally:
        processes.close()


def test_macos_gui_grouped_reports_keep_source_identity_and_capability_coverage(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    from tests.harness.skips import SkipCoverage

    monkeypatch.setenv("BTRC_TEST_RUNNER", "macos-hosted")
    # A nested controller inherits the outer worker environment in hosted -n runs.
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "outer-worker")
    processes = GuiProcesses(tmp_path)
    with (tmp_path / "conftest.py").open("a") as stream:
        stream.write(
            "\ndef pytest_sessionstart(session):\n"
            "    global report_role\n"
            "    report_role = 'raw' if hasattr(session.config, 'workerinput') else 'controller'\n"
            "def pytest_runtest_logreport(report):\n"
            "    key = hashlib.sha256((report.nodeid + report.when).encode()).hexdigest()\n"
            "    Path(report_role + '-' + key + '.json').write_text(json.dumps({\n"
            "        'nodeid': report.nodeid, 'phase': report.when,\n"
            "        'properties': report.user_properties}))\n"
        )
    source = tmp_path / "tests/unit/python/test_native_ui_shell_linux.py"
    source.parent.mkdir(parents=True)
    source.write_text("""
import os
import pytest
from tests.harness.skips import CapabilityGateLog

pytestmark = [pytest.mark.macos_gui, pytest.mark.xdist_group(name="macos_gui")]

@pytest.fixture
def lifecycle(request):
    action = request.node.callspec.params["action"]
    assert action != "setup-error", "deliberate setup error"
    yield
    assert action != "teardown-error", "deliberate teardown error"

@pytest.mark.xdist_group(name="macos_gui")
@pytest.mark.parametrize("action", ["pass", "skip", "call-error", "setup-error", "teardown-error"],
                         ids=lambda action: action + "@macos_gui")
def test_linux_native_shell(action, lifecycle):
    reason = "requires the Linux native shell" if action == "skip" else None
    CapabilityGateLog.record("grouped-fixture", reason)
    original = os.environ["PYTEST_CURRENT_TEST"]
    try:
        os.environ["PYTEST_CURRENT_TEST"] = "other::test[literal@macos_gui] (call)"
        CapabilityGateLog.record("unrelated-fixture", None)
    finally:
        os.environ["PYTEST_CURRENT_TEST"] = original
    if reason:
        pytest.skip(reason)
    assert action != "call-error", "deliberate call error"
""")
    try:
        processes.start(
            "reports",
            selection=str(source.relative_to(tmp_path)),
            arguments=(
                "-p",
                "xdist.plugin",
                "--dist=loadgroup",
                "-n",
                "3",
                "--skip-report=reports.json",
                "--junitxml=reports.xml",
            ),
        )
        processes.finish("reports", expected=1)
        report = json.loads((tmp_path / "reports.json").read_text())
        prefix = "tests/unit/python/test_native_ui_shell_linux.py::test_linux_native_shell"
        expected = {
            f"{prefix}[{action}@macos_gui]": outcome
            for action, outcome in (
                ("pass", "passed"),
                ("skip", "skipped"),
                ("call-error", "failed"),
                ("setup-error", "error"),
                ("teardown-error", "error"),
            )
        }
        assert report["tests"] == expected
        assert report["counts"] == {
            "passed": 1,
            "skipped": 1,
            "failed": 1,
            "error": 2,
            "xfailed": 0,
            "xpassed": 0,
        }
        assert len(report["skips"]) == 1
        skip = report["skips"][0]
        assert skip["nodeid"] == f"{prefix}[skip@macos_gui]"
        assert skip["expected"] is True and skip["covered_by"] == ["linux-devcontainer"]
        assert skip["capability"] == "grouped-fixture"
        gates = report["capability_gates"]
        assert {gate["nodeid"] for gate in gates if gate["capability"] == "grouped-fixture"} == {
            f"{prefix}[{action}@macos_gui]" for action in ("pass", "skip", "call-error", "teardown-error")
        }
        assert [gate["nodeid"] for gate in gates if gate["capability"] == "unrelated-fixture"] == [
            "other::test[literal@macos_gui]"
        ]
        cases = list(ET.parse(tmp_path / "reports.xml").iter("testcase"))
        ids = {case.get("classname").replace(".", "/") + ".py::" + case.get("name") for case in cases}
        assert ids == set(expected) and len(cases) == len(expected)
        for case in cases:
            identity = [
                prop.get("value") for prop in case.iter("property") if prop.get("name") == "btrc.gui-report-identity"
            ]
            assert identity
            for value in identity:
                mapping = json.loads(value)
                assert mapping["original"] in expected
                assert mapping["scheduled"] == mapping["original"] + "@macos_gui"
        raw = [json.loads(path.read_text()) for path in tmp_path.glob("raw-*.json")]
        assert {row["nodeid"] for row in raw} == {node + "@macos_gui" for node in expected}
        controller = [json.loads(path.read_text()) for path in tmp_path.glob("controller-*.json")]
        assert {row["nodeid"] for row in controller} == set(expected)
        assert {(row["nodeid"] + "@macos_gui", row["phase"]) for row in controller} == {
            (row["nodeid"], row["phase"]) for row in raw
        }
        for row in raw:
            for name, value in row["properties"]:
                assert name != "btrc.gui-report-identity", "Serializer mutated the live worker report"
                if name == "btrc.capability-gates":
                    for gate in json.loads(value):
                        if gate["capability"] == "grouped-fixture":
                            assert gate["nodeid"] == row["nodeid"], "Serializer mutated the live capability payload"
        counterpart = {
            "runner": "linux-devcontainer",
            "tests": {skip["nodeid"]: "passed"},
            "skips": [{"nodeid": f"{prefix}[pass@macos_gui]", "covered_by": ["macos-hosted"]}],
        }
        assert SkipCoverage.claims([report, counterpart]) == ([], [], 2)
    finally:
        processes.close()


@pytest.mark.parametrize("defect", ["mapping", "report", "serialized", "duplicate"])
def test_macos_gui_report_identity_rejects_inconsistent_serialization(defect):
    from tests.harness.skips import TestReportForwarder

    original = "case.py::test_case[literal@macos_gui]"
    scheduled = original + "@macos_gui"
    report = pytest.TestReport(
        nodeid=scheduled,
        location=("case.py", 0, "test_case"),
        keywords={},
        outcome="passed",
        longrepr=None,
        when="call",
        user_properties=[],
    )
    report.btrc_gui_identity = (original, scheduled, "@macos_gui")
    data = {"nodeid": scheduled, "user_properties": []}
    if defect == "mapping":
        report.btrc_gui_identity = (original, original + "@other", "@macos_gui")
    elif defect == "report":
        report.nodeid = original
    elif defect == "serialized":
        data["nodeid"] = original
    else:
        data["user_properties"] = [("btrc.gui-report-identity", "{}")]
    serializer = TestReportForwarder().pytest_report_to_serializable(report)
    next(serializer)
    with pytest.raises(ValueError, match="grouped report identity"):
        serializer.send(data)


class FIFOProcesses:
    """Independent lease clients with parent-controlled entry/release barriers."""

    def __init__(self, root):
        self.root = root
        self.processes = {}
        (root / "actor.py").write_text(
            "import sys, time\nfrom pathlib import Path\n"
            "from tests.conftest import _gui_exclusive\n"
            "name, turns, timeout = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])\n"
            "for turn in range(turns):\n"
            "    try:\n"
            "        with _gui_exclusive(Path('execution.lock'), timeout=timeout, owner=name):\n"
            "            Path(f'{name}.{turn}.entered').touch()\n"
            "            deadline = time.monotonic() + 15\n"
            "            while not Path(f'{name}.{turn}.release').exists():\n"
            "                assert time.monotonic() < deadline, 'parent did not release lease'\n"
            "                time.sleep(0.01)\n"
            "    except TimeoutError as error:\n"
            "        Path(f'{name}.timeout').write_text(str(error))\n"
            "        break\n"
        )

    def start(self, name, *, turns=1, timeout=10):
        self.processes[name] = subprocess.Popen(
            [sys.executable, "actor.py", name, str(turns), str(timeout)],
            cwd=self.root,
            env=os.environ | {"PYTHONPATH": str(REPO)},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return self.processes[name]

    def wait(self, name, *, queued=False, turn=0):
        deadline = time.monotonic() + 15
        while True:
            if queued:
                for ticket in (self.root / "execution.lock.queue").glob("*.ticket"):
                    try:
                        record = json.loads(ticket.read_text())
                    except FileNotFoundError, json.JSONDecodeError:
                        continue
                    if record["owner"] == name:
                        return
            elif (self.root / f"{name}.{turn}.entered").exists():
                return
            process = self.processes[name]
            assert process.poll() is None, process.communicate(timeout=15)[0]
            assert time.monotonic() < deadline, f"{name} did not reach its barrier"
            time.sleep(0.01)

    def release(self, name, turn=0):
        (self.root / f"{name}.{turn}.release").touch()

    def finish(self, name):
        process = self.processes[name]
        output = process.communicate(timeout=15)[0]
        assert process.returncode == 0, output

    def close(self):
        for process in self.processes.values():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=15)


@pytest.fixture
def fifo_processes(tmp_path):
    if os.name != "posix":
        pytest.skip("requires POSIX kernel file locks")
    processes = FIFOProcesses(tmp_path)
    try:
        yield processes
    finally:
        processes.close()


def test_gui_fifo_prevents_holder_reacquisition_ahead_of_existing_waiter(fifo_processes):
    processes = fifo_processes
    processes.start("first", turns=2)
    processes.wait("first")
    processes.start("second")
    processes.wait("second", queued=True)
    processes.release("first")
    processes.wait("second")
    assert not (processes.root / "first.1.entered").exists()
    processes.release("second")
    processes.finish("second")
    processes.wait("first", turn=1)
    processes.release("first", turn=1)
    processes.finish("first")
    assert not list((processes.root / "execution.lock.queue").glob("*.ticket"))


@pytest.mark.parametrize("departure", ["timeout", "process-death"])
def test_gui_fifo_removes_departed_waiters_without_blocking_successors(fifo_processes, departure):
    processes = fifo_processes
    holder = processes.start("holder")
    processes.wait("holder")
    waiter = processes.start("waiter", timeout=0.3 if departure == "timeout" else 10)
    processes.wait("waiter", queued=True)
    if departure == "timeout":
        processes.finish("waiter")
        diagnostic = (processes.root / "waiter.timeout").read_text()
        assert "Timed out after 0.3s waiting for execution.lock" in diagnostic
        assert f'"pid": {holder.pid}' in diagnostic
        assert '"owner": "holder"' in diagnostic
        tickets = list((processes.root / "execution.lock.queue").glob("*.ticket"))
        assert [json.loads(path.read_text())["owner"] for path in tickets] == ["holder"]
    else:
        waiter.kill()
        waiter.communicate(timeout=15)
    processes.start("successor")
    processes.wait("successor", queued=True)
    assert not (processes.root / "successor.0.entered").exists()
    processes.release("holder")
    processes.finish("holder")
    processes.wait("successor")
    processes.release("successor")
    processes.finish("successor")
    assert not list((processes.root / "execution.lock.queue").glob("*.ticket"))


def test_gui_fifo_queue_guard_wait_uses_the_same_deadline(fifo_processes):
    import fcntl

    processes = fifo_processes
    queue = processes.root / "execution.lock.queue"
    queue.mkdir()
    with (queue / "guard").open("a+") as guard:
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX)
        processes.start("guarded", timeout=0.2)
        processes.finish("guarded")
        assert "Timed out after 0.2s waiting for execution.lock" in (processes.root / "guarded.timeout").read_text()
        assert not list(queue.glob("*.ticket"))


def test_linux_module_provider_builds_share_runtime_admission(fifo_processes):
    """Real four-worker preparation, including failure, leaves the runtime lease usable."""
    root = fifo_processes.root
    (root / "pytest.ini").write_text("[pytest]\nmarkers =\n    linux_gui: native GUI fixture\n")
    (root / "conftest.py").write_text(
        "import sys\nfrom types import SimpleNamespace\n"
        "from tests import conftest as owner\n"
        "pytest_plugins = ['tests.conftest']\n"
        "owner.sys = SimpleNamespace(**(vars(sys) | {'platform': 'linux'}))\n"
    )
    (root / "test_admission.py").write_text(
        """import fcntl
import json
import os
import time
from pathlib import Path
import pytest
from tests.unit.python import linux_provider_fixtures as helpers
from tests.unit.python import test_native_ui_linux_spike as provider

frontend = provider.frontend
sanitized = provider.sanitized
boundary = provider.event_boundary_program
repair = provider.placement_program
worker = os.environ['PYTEST_XDIST_WORKER']
original_flock = fcntl.flock

def flock(*args):
    try:
        return original_flock(*args)
    except BlockingIOError:
        Path(f'{worker}.blocked').touch()
        raise
fcntl.flock = flock

def ready():
    Path(f'{worker}.ready').touch()
    deadline = time.monotonic() + 15
    while len(list(Path('.').glob('*.ready'))) < 4:
        assert time.monotonic() < deadline, 'four workers did not reach preparation'
        time.sleep(0.01)
helpers.require_linux_reader = ready
helpers.linux_display_error = lambda: None

def build(tmp_path_factory, request, frontend, sanitized, program, *unused):
    family = 'boundary' if 'LinuxEventBoundary' in program else 'repair'
    key = f'{family}-{frontend}-{sanitized}'
    # Exclusive file creation detects any build/build or build/runtime overlap.
    descriptor = os.open('active', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with Path(f'{worker}.builds').open('a') as output:
            output.write(key + '\\n')
        deadline = time.monotonic() + 15
        while len(list(Path('.').glob('*.blocked'))) < 3:
            assert time.monotonic() < deadline, 'no actual competing lease attempts'
            time.sleep(0.01)
        if family == 'boundary' and frontend == 'python' and not sanitized:
            raise RuntimeError('injected module preparation failure')
        return key
    finally:
        os.close(descriptor)
        Path('active').unlink()
helpers._build_observed_provider_program = build

def runtime(request, key):
    lock = request.config.cache.mkdir('linux-gui') / 'execution.lock'
    assert json.loads(lock.read_text())['owner'] == request.node.nodeid
    with lock.open('a+') as probe:
        with pytest.raises(BlockingIOError):
            original_flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    descriptor = os.open('active', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with Path(f'{worker}.runtime').open('a') as output:
            output.write(key + '\\n')
    finally:
        os.close(descriptor)
        Path('active').unlink()

@pytest.mark.linux_gui
@pytest.mark.parametrize('repeat', range(2))
def test_boundary(boundary, repeat, request):
    runtime(request, boundary)

@pytest.mark.linux_gui
@pytest.mark.parametrize('repeat', range(2))
def test_repair(repair, repeat, request):
    runtime(request, repair)

test_boundary.pytestmark += [m for m in provider.test_linux_event_boundary.pytestmark if m.name == 'xdist_group']
test_repair.pytestmark += [m for m in provider.test_linux_controls_are_placed_at_show.pytestmark if m.name == 'xdist_group']
"""
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            "pytest.ini",
            "-n",
            "4",
            "--dist=loadgroup",
            "--skip-report=skip-report.json",
            "test_admission.py",
        ],
        cwd=root,
        env=os.environ | {"PYTHONPATH": str(REPO), "PYTEST_ADDOPTS": "", "BTRC_TEST_RUNNER": "macos"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads((root / "skip-report.json").read_text())
    assert report["counts"] == {"passed": 14, "failed": 0, "error": 2, "skipped": 0, "xfailed": 0, "xpassed": 0}
    assert "injected module preparation failure" in result.stdout
    assert len(list(root.glob("*.blocked"))) >= 3
    builds = [line for path in root.glob("*.builds") for line in path.read_text().splitlines()]
    expected = [
        f"{family}-{frontend}-{sanitized}"
        for family in ("boundary", "repair")
        for frontend in ("python", "selfhost")
        for sanitized in (False, True)
    ]
    assert sorted(builds) == sorted(expected)
    runtime = [line for path in root.glob("*.runtime") for line in path.read_text().splitlines()]
    assert sorted(runtime) == sorted(key for key in expected if key != "boundary-python-False" for _ in range(2))
    assert not (root / "active").exists()
    assert not list(root.glob(".pytest_cache/d/linux-gui/execution.lock.queue/*.ticket"))
