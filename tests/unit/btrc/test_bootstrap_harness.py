"""Process-boundary contracts for the bootstrap fixed-point harness."""

import gc
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import weakref
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import NativeLinkPlan
from tests.harness.toolchains import TOOL_TIMEOUT
from tests.unit.btrc import bootstrap_harness as bootstrap


@pytest.mark.parametrize(
    "entrypoint", ["BtrccMain.btrc", os.path.join("cli", "WindowsMain.btrc"), os.path.join("cli", "MacOSMain.btrc")]
)
def test_snapshot_preserves_host_entrypoint(tmp_path, monkeypatch, entrypoint) -> None:
    monkeypatch.setattr(bootstrap, "COMPILER_ENTRYPOINT", entrypoint)
    project, source_root, compiler = bootstrap.snapshot_compiler_inputs(str(tmp_path))
    assert compiler == os.path.join(source_root, "compiler", "btrc", entrypoint)
    assert os.path.isfile(compiler)
    assert os.path.commonpath([project, compiler]) == project
    with open(compiler, encoding="utf-8") as source:
        text = source.read()
    assert ("FeNativeHeaderProcess.read" in text) == (entrypoint != os.path.join("cli", "WindowsMain.btrc"))
    assert ("NativeSHA256()" in text) == (entrypoint == os.path.join("cli", "MacOSMain.btrc"))


def test_stage_one_is_the_suites_cached_compiler_unless_the_run_builds_it_differently(tmp_path, monkeypatch) -> None:
    """The cache holds the first stage, so the gate does not spend the reference build a second time."""

    built = []

    class Cache:
        def compiler_binary(self):
            return tmp_path / "cache" / "btrcc"

    def fake_transpile(project_root, data_root, in_btrc, out_prefix, **options):
        built.append(("transpile", (project_root, data_root, in_btrc, out_prefix), options))
        return f"{out_prefix}.c", f"{out_prefix}.link.json"

    def fake_compile(primary_c, link_plan, out_bin, **options):
        built.append(("compile", (primary_c, link_plan, out_bin), options))

    monkeypatch.setattr(bootstrap.SelfhostCompilerCache, "configured", classmethod(lambda cls: Cache()))
    monkeypatch.setattr(bootstrap, "transpile_with_python_units", fake_transpile)
    monkeypatch.setattr(bootstrap, "compile_units", fake_compile)
    monkeypatch.setattr(bootstrap, "COMPILER_ENTRYPOINT", os.path.relpath(bootstrap.ENTRY, "src/compiler/btrc"))
    for name in bootstrap.STAGE_ONE_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    stage1_prefix = str(tmp_path / "stage1" / "btrcc1")
    own = str(tmp_path / "stage1" / f"btrcc1{bootstrap.EXE_SUFFIX}")

    assert bootstrap.reference_built_compiler("project", "data", "source", str(tmp_path)) == str(
        tmp_path / "cache" / "btrcc"
    )
    assert built == []
    # The cache transpiles with the flags the gate's own first stage uses.
    assert bootstrap.reference_compiler_flags() == bootstrap.REFERENCE_FLAGS
    assert (
        bootstrap.REFERENCE_FLAGS[:2] == ("--strict-imports", "--target") and "--no-cache" in bootstrap.REFERENCE_FLAGS
    )

    # Other C flags, libraries or another interpreter are another build: the gate makes its own.
    for name in bootstrap.STAGE_ONE_OVERRIDES:
        built.clear()
        monkeypatch.setenv(name, "changed")
        assert bootstrap.reference_built_compiler("project", "data", "source", str(tmp_path)) == own
        assert [step for step, _, _ in built] == ["transpile", "compile"]
        assert built[0][1] == ("project", "data", "source", stage1_prefix)
        assert built[1][1] == (f"{stage1_prefix}.c", f"{stage1_prefix}.link.json", own)
        assert built[1][2] == {}
        monkeypatch.delenv(name)
    # So is a host composition the cache does not build.
    built.clear()
    monkeypatch.setattr(bootstrap, "COMPILER_ENTRYPOINT", os.path.join("cli", "MacOSMain.btrc"))
    assert bootstrap.reference_built_compiler("project", "data", "source", str(tmp_path)) == own
    assert [step for step, _, _ in built] == ["transpile", "compile"]


def _write_fake_stage(prefix: Path, *, primary: str, units: dict[str, str], extra_define: str = "1") -> None:
    prefix.parent.mkdir(parents=True, exist_ok=True)
    (prefix.parent / f"{prefix.name}.c").write_text(primary, encoding="utf-8")
    resolved_prefix = NativeLinkPlan.output_prefix(str(prefix))
    emitted_paths: list[str] = []
    digests: list[str] = []
    for name, body in units.items():
        unit_path = Path(f"{resolved_prefix}.{name}.c")
        unit_path.write_text(body, encoding="utf-8")
        emitted_paths.append(str(unit_path))
        digests.append(hashlib.sha256(body.encode("utf-8")).hexdigest())
    plan = {
        "defines": [{"name": "STAGE_CHECK", "package": "test", "value": extra_define}],
        "emitted-unit-digests": digests,
        "emitted-units": emitted_paths,
        "frameworks": [],
        "headers": [],
        "include-directories": [],
        "linker-language": "c",
        "packages": [],
        "pkg-config": [],
        "schema": 5,
        "target": {
            "arch": "aarch64",
            "environment": "",
            "label": "macos-aarch64",
            "minimum": "15.0",
            "os": "macos",
            "triple": "arm64-apple-macos15.0",
        },
        "toolchain": {"sysroot": {"identity": "", "kind": "xcrun", "name": "macosx"}, "target-arguments": []},
        "units": [],
    }
    encoded = json.dumps(plan, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    (prefix.parent / f"{prefix.name}.link.json").write_text(encoded, encoding="utf-8")


def test_assert_units_identical_verifies_primary_manifest_and_every_unit(tmp_path: Path) -> None:
    units = {"unit-runtime": "int rt(void) { return 0; }\n", "unit-Vector-abc": "int vec(void) { return 1; }\n"}
    p2 = tmp_path / "stage2" / "btrcc"
    p3 = tmp_path / "stage3" / "btrcc"
    _write_fake_stage(p2, primary="int main(void) { return 0; }\n", units=units)
    _write_fake_stage(p3, primary="int main(void) { return 0; }\n", units=units)

    assert bootstrap.assert_units_identical(str(p2), str(p3)) == 2

    # Changing a secondary unit fails even if primary C matches.
    _write_fake_stage(
        p3,
        primary="int main(void) { return 0; }\n",
        units={**units, "unit-Vector-abc": "int vec(void) { return 2; }\n"},
    )
    with pytest.raises(AssertionError):
        bootstrap.assert_units_identical(str(p2), str(p3))

    # Changing another link-plan field fails even if all C files and digests match.
    _write_fake_stage(p3, primary="int main(void) { return 0; }\n", units=units, extra_define="2")
    with pytest.raises(AssertionError):
        bootstrap.assert_units_identical(str(p2), str(p3))


@pytest.mark.skipif(os.name == "nt", reason="POSIX 0700 mode contract")
def test_private_state_dir_enforces_0700_permissions(tmp_path: Path) -> None:
    stage_dir = tmp_path / "stage2"
    stage_dir.mkdir(mode=0o755)
    preexisting = stage_dir / ".btrc-state"
    preexisting.mkdir(mode=0o755)

    state_dir = bootstrap.private_state_dir(str(stage_dir))
    assert state_dir == str(preexisting.resolve())
    assert stat.S_IMODE(os.stat(state_dir).st_mode) == 0o700


def test_private_state_dir_leaves_leaf_uncreated_on_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stage_dir = tmp_path / "stage-win"
    monkeypatch.setattr(bootstrap.os, "name", "nt")

    state_dir = bootstrap.private_state_dir(str(stage_dir))
    assert stage_dir.is_dir()
    assert state_dir == os.path.join(os.path.realpath(str(stage_dir)), ".btrc-state")
    assert not os.path.exists(state_dir)


def test_cflags_and_cxx_adaptation_preserves_windows_overlay_flags() -> None:
    windows_cflags = [
        "-std=c11",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-I",
        "/repo/src/runtime/windows-posix",
        "-include",
        "/repo/src/runtime/windows-posix/btrc_win_compat.h",
    ]
    optimization, extra = bootstrap._split_cflags_for_native_builder(windows_cflags)
    assert optimization == 2
    assert extra == (
        "-I",
        "/repo/src/runtime/windows-posix",
        "-include",
        "/repo/src/runtime/windows-posix/btrc_win_compat.h",
    )
    assert bootstrap._paired_cxx_compiler(["zig", "cc", "-target", "x86_64-windows-gnu"]) == [
        "zig",
        "c++",
        "-target",
        "x86_64-windows-gnu",
    ]
    assert bootstrap._extra_link_flags(["-lm", "-lpthread", "-lws2_32"]) == ("-lws2_32",)


@pytest.mark.parametrize("target", ["x86_64-windows-gnu", "aarch64-windows-gnu"])
def test_snapshot_windows_filesystem_has_its_native_dependency_closure(tmp_path, target) -> None:
    project, source_root, _ = bootstrap.snapshot_compiler_inputs(str(tmp_path))
    result = subprocess.run(
        [
            shutil.which("zig"),
            "cc",
            "-target",
            target,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-c",
            str(Path(source_root) / "stdlib/System/FileSystem/Windows/Win32FileSystem.c"),
            "-o",
            str(tmp_path / "filesystem.o"),
        ],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group contract")
def test_stage_timeout_kills_spawned_descendants(tmp_path) -> None:
    marker = tmp_path / "escaped-child"
    child = "import pathlib,sys,time; time.sleep(1); pathlib.Path(sys.argv[1]).write_text('escaped')"
    parent = (
        "import subprocess,sys,time; "
        "subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]); "
        "print('spawned', flush=True); "
        "time.sleep(30)"
    )

    with pytest.raises(subprocess.TimeoutExpired) as timeout:
        bootstrap.run_process(
            [sys.executable, "-c", parent, child, str(marker)],
            timeout=0.2,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    assert timeout.value.stdout == "spawned\n"
    time.sleep(1.1)
    assert not marker.exists()


def test_stage_timeout_releases_process_before_propagating(monkeypatch) -> None:
    processes = []

    class TimedOutProcess:
        pid = 1
        returncode = -1

        def __init__(self, args) -> None:
            self.args = args

        def communicate(self, timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return b"", b""

    def process_factory(args, **_kwargs):
        process = TimedOutProcess(args)
        processes.append(weakref.ref(process))
        return process

    monkeypatch.setattr(bootstrap.subprocess, "Popen", process_factory)
    monkeypatch.setattr(bootstrap, "terminate_process_tree", lambda _process: None)

    with pytest.raises(subprocess.TimeoutExpired):
        bootstrap.run_process(["timed-out"], timeout=0.01)

    gc.collect()
    assert processes[0]() is None


@pytest.mark.skipif(os.name != "nt", reason="native Windows executable-release contract")
def test_stage_timeout_releases_native_windows_executable(tmp_path) -> None:
    executable = tmp_path / "timed-out-python.exe"
    shutil.copy2(sys.executable, executable)

    with pytest.raises(subprocess.TimeoutExpired):
        bootstrap.run_process(
            [str(executable), "-c", "import time; time.sleep(30)"],
            timeout=0.2,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    executable.unlink()
