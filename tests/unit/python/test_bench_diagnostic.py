"""Attribution must preserve the measured command, provenance and failures."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.benchmarks import suite
from tests.benchmarks.diagnostic import MAIN_REVISION, PROGRAMS, AllocationTrace, MemoryDiagnostic
from tests.benchmarks.suite import MAXRSS_REPORTER, Peak


def diagnostic(tmp_path: Path) -> MemoryDiagnostic:
    return MemoryDiagnostic(tmp_path, tmp_path / "evidence", tmp_path / "trees", "a" * 40, ["cc"])


def test_direct_container_entry_loads_native_tools_once_without_interpreting_arguments(tmp_path, monkeypatch):
    shell = tmp_path / "shell environment.sh"
    shell.write_text('export BTRC_NATIVE_HEADER_READER="/image/reader"\nexport PKG_CONFIG_PATH="/image/packages"\n')
    monkeypatch.setenv("DEVCONTAINER", "true")
    monkeypatch.setenv("BASH_ENV", str(shell))
    monkeypatch.delenv("BTRC_BENCH_DIAGNOSTIC_SHELL", raising=False)
    arguments = ["--candidate", "literal $(exit 9); value", "--output", "directory with spaces"]
    command = MemoryDiagnostic.container_command(arguments)
    assert command[4:] == [sys.executable, "-m", "tests.benchmarks.diagnostic", *arguments]
    # Exercise the actual bootstrap shell with a harmless observer replacing
    # the benchmark module. The image environment must reach direct Python.
    observed = subprocess.run(
        [
            *command[:4],
            sys.executable,
            "-c",
            "import json,os,sys; print(json.dumps([os.environ['BTRC_NATIVE_HEADER_READER'], "
            "os.environ['PKG_CONFIG_PATH'], os.environ['BTRC_BENCH_DIAGNOSTIC_SHELL'], sys.argv[1:]]))",
            *arguments,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
        env=dict(os.environ),
    )
    assert json.loads(observed.stdout) == ["/image/reader", "/image/packages", "1", arguments]
    monkeypatch.setenv("BTRC_BENCH_DIAGNOSTIC_SHELL", "1")
    assert MemoryDiagnostic.container_command(arguments) is None
    monkeypatch.delenv("BTRC_BENCH_DIAGNOSTIC_SHELL")
    monkeypatch.setenv("DEVCONTAINER", "false")
    assert MemoryDiagnostic.container_command(arguments) is None


def test_environment_is_per_tree_and_receipt_does_not_dump_secrets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BTRC_HOME", "/wrong/home")
    monkeypatch.setenv("BTRC_TIMING", "1")
    monkeypatch.setenv("PYTHONPATH", "/wrong/tools")
    monkeypatch.setenv("LD_PRELOAD", "/wrong/tracer")
    monkeypatch.setenv("MALLOC_TRACE", "/wrong/trace")
    monkeypatch.setenv("GH_TOKEN", "must-not-appear")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("LC_CTYPE", "C.UTF-8")
    monkeypatch.setenv("BTRC_NATIVE_HEADER_READER", "/image/reader")
    monkeypatch.setenv("PKG_CONFIG_PATH", "/image/packages")
    env = MemoryDiagnostic.environment(tmp_path)
    assert env["BTRC_HOME"] == str(tmp_path / "src")
    assert "BTRC_TIMING" not in env and "PYTHONPATH" not in env
    assert "LD_PRELOAD" not in env and "MALLOC_TRACE" not in env
    recorded = MemoryDiagnostic.recorded_environment(env)
    assert {key: recorded[key] for key in ("LANG", "LC_ALL", "LC_CTYPE")} == {
        "LANG": "C.UTF-8",
        "LC_ALL": "C",
        "LC_CTYPE": "C.UTF-8",
    }
    assert "GH_TOKEN" not in recorded
    assert "must-not-appear" not in json.dumps(recorded)
    assert recorded["BTRC_NATIVE_HEADER_READER"] == "/image/reader"
    assert recorded["PKG_CONFIG_PATH"] == "/image/packages"


def test_missing_native_reader_fails_before_starting_expensive_builds(monkeypatch, capsys):
    monkeypatch.setenv("BTRC_BENCH_DIAGNOSTIC_SHELL", "1")
    monkeypatch.delenv("BTRC_NATIVE_HEADER_READER", raising=False)
    monkeypatch.setattr(MemoryDiagnostic, "execute", lambda self: pytest.fail("must not start compiler builds"))
    with pytest.raises(SystemExit) as failure:
        MemoryDiagnostic.main(["--candidate", "a" * 40])
    assert failure.value.code == 2
    assert "native header reader is unavailable" in capsys.readouterr().err


@pytest.mark.parametrize("status", [0, 3])
def test_peak_observer_preserves_reporter_and_failure_behavior(tmp_path: Path, monkeypatch, status: int) -> None:
    argv = ["/compiler", "/tree/BenchArc.btrc"]
    env = {"BTRC_HOME": "/tree/src"}
    observed = []

    def run(command, **kwargs):
        assert command == [suite.sys.executable, "-c", MAXRSS_REPORTER, *argv]
        assert kwargs["cwd"] == tmp_path and kwargs["env"] is env
        return subprocess.CompletedProcess(command, 0, f"1234 {status}\n")

    monkeypatch.setattr(suite.subprocess, "run", run)
    monkeypatch.setattr(Peak, "counter", staticmethod(lambda: "maxrss"))
    monkeypatch.setattr(suite.sys, "platform", "linux")
    if status:
        with pytest.raises(RuntimeError, match=r"failed \(3\)"):
            Peak.measure(argv, env, tmp_path, observation=lambda raw, code: observed.append((raw, code)))
    else:
        result = Peak.measure(argv, env, tmp_path, observation=lambda raw, code: observed.append((raw, code)))
        assert result == Peak(1234 * 1024, "maxrss")
    assert observed == [(1234, status)]


def test_three_raw_samples_keep_failure_status_and_do_not_report_a_minimum(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)
    argv = ["/main/bin/btrcc", str(tmp_path / "candidate/tests/benchmarks/BenchArc.btrc")]
    tree = tmp_path / "candidate"
    statuses = iter((0, 7, 0))

    def measure(command, env, cwd, *, observation):
        assert command == argv  # No output, cache, worker or timing flags.
        assert cwd == tree and env["BTRC_HOME"] == str(tree / "src")
        assert "BTRC_TIMING" not in env
        status = next(statuses)
        observation(456, status)
        if status:
            raise RuntimeError("compiler failed (7): incompatible data root")
        return Peak(456 * 1024, "maxrss")

    monkeypatch.setattr(Peak, "measure", measure)
    owner.samples("cross", argv, tree, matched=False)
    saved = json.loads((owner.output / "receipt.json").read_text())
    assert [row["returncode"] for row in saved["samples"]] == [0, 7, 0]
    assert [row["raw_ru_maxrss"] for row in saved["samples"]] == [456] * 3
    assert all(row["composition"] == "unsupported cross data-root" for row in saved["samples"])
    assert saved["sample_groups"]["cross"] == {"complete": False, "samples": 3, "minimum_bytes": None}
    assert "incompatible" in saved["samples"][1]["error"]


def test_successful_samples_keep_original_minimum_without_floor_subtraction(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)
    usages = iter((700, 500, 600))

    def measure(command, env, cwd, *, observation):
        raw = next(usages)
        observation(raw, 0)
        return Peak(raw * 1024, "maxrss")

    monkeypatch.setattr(Peak, "measure", measure)
    owner.samples("matched", ["/btrcc", "/BenchArc.btrc"], tmp_path, matched=True)
    assert owner.receipt["sample_groups"]["matched"]["minimum_bytes"] == 500 * 1024
    assert [row["raw_ru_maxrss"] for row in owner.receipt["samples"]] == [700, 500, 600]


def test_command_timeout_preserves_partial_output_and_receipt(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)

    def run(argv, **kwargs):
        kwargs["stdout"].write(b"partial build output\n")
        kwargs["stderr"].write(b"partial diagnostic\n")
        raise subprocess.TimeoutExpired(argv, 1800)

    monkeypatch.setattr(subprocess, "run", run)
    result = owner.command("failed-build", ["make", "btrcc"], tmp_path, {})
    assert result["returncode"] is None and "timed out" in result["error"]
    assert (owner.output / result["stdout"]).read_text() == "partial build output\n"
    assert (owner.output / result["stderr"]).read_text() == "partial diagnostic\n"
    assert json.loads((owner.output / "receipt.json").read_text())["commands"] == [result]


def test_matched_guard_uses_own_tools_and_original_strict_three_sample_check(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)
    tree = tmp_path / "main"
    calls = []

    def command(label, argv, cwd, env):
        calls.append((argv, cwd, env))
        return {"returncode": 1}

    monkeypatch.setattr(owner, "command", command)
    owner.guard("main", tree)
    argv, cwd, env = calls[0]
    assert argv[:4] == [suite.sys.executable, "-m", "tests.benchmarks", "check"]
    assert argv[argv.index("--repeat") + 1] == "3"
    assert "--strict" in argv and argv[argv.index("--timings") + 1] == "report"
    assert "--programs" not in argv and "--no-peaks" not in argv and "--no-reference" not in argv
    assert not any("tolerance" in argument or "budget" in argument for argument in argv)
    scratch = Path(argv[argv.index("--out-dir") + 1])
    assert scratch.is_relative_to(owner.scratch) and not scratch.is_relative_to(owner.output)
    assert Path(argv[argv.index("--json") + 1]).is_relative_to(owner.output)
    assert cwd == tree and env["BTRC_HOME"] == str(tree / "src")
    assert owner.receipt["guards"]["main"] == 1


def test_failed_diagnostic_keeps_bounded_evidence_in_logs_without_environment(tmp_path, capsys):
    owner = diagnostic(tmp_path)
    owner.output.mkdir()
    owner.receipt.update(status="diagnostic completed with failures", guards={"main": 0, "candidate": 1})
    owner.receipt["commands"].append(
        {"label": "guard-candidate", "returncode": 1, "stderr": "guard.stderr", "environment": {"SECRET": "hidden"}}
    )
    (owner.output / "guard.stderr").write_bytes(b"discarded-prefix" + b"x" * 15000 + b"budget failure\n")
    owner.print_summary()
    output = capsys.readouterr().out
    assert '"candidate": 1' in output and "budget failure" in output
    assert "discarded-prefix" not in output and "hidden" not in output and len(output) < 13000


def test_fresh_builds_use_matching_home_and_retain_partial_failed_build(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)
    builds = []
    cc = tmp_path / "fixture-cc"
    cc.write_bytes(b"fixture compiler identity\n")
    monkeypatch.setattr("tests.benchmarks.diagnostic.shutil.which", lambda name: str(cc))

    def git(*args):
        if args == ("rev-parse", "HEAD"):
            return owner.candidate
        if args[0] == "status":
            return ""
        if args[0] == "worktree":
            tree = Path(args[-2])
            (tree / "dist").mkdir(parents=True)
            (tree / "dist/btrcc.c").write_text("partial C")
            (tree / "tests/benchmarks").mkdir(parents=True)
            for program in PROGRAMS:
                (tree / f"tests/benchmarks/{program}.btrc").write_text(f"// {program} from {tree.name}\n")
            return ""
        return "tree-identity"

    def command(label, argv, cwd, env):
        if label.startswith("build-"):
            assert env["BTRC_HOME"] == str(cwd / "src")
            assert "BTRC_TIMING" not in env
            assert argv == ["make", "NIX=", "HOST_CC=cc", "btrcc"]
            builds.append(cwd.name)
        return {"returncode": 1}

    monkeypatch.setattr(owner, "git", git)
    monkeypatch.setattr(owner, "command", command)
    monkeypatch.setattr(suite.sys, "platform", "linux")
    trees = owner.prepare()
    assert builds == ["main", "candidate"]
    assert owner.receipt["builds"]["main"]["revision"] == MAIN_REVISION
    assert owner.receipt["builds"]["candidate"]["revision"] == owner.candidate
    assert (owner.output / "builds/main/dist/btrcc.c").read_text() == "partial C"
    assert trees["main"] != trees["candidate"]
    assert owner.receipt["host"]["cc_sha256"] == owner.digest(Path(owner.receipt["host"]["cc_realpath"]))
    assert owner.receipt["host"]["page_size_bytes"] > 0
    assert (owner.output / "maxrss-reporter.py").read_text() == MAXRSS_REPORTER
    assert "tools/measurement-suite.py" in owner.receipt["artifacts"]
    for name in trees:
        for program in PROGRAMS:
            path = f"builds/{name}/tests/benchmarks/{program}.btrc"
            assert (owner.output / path).read_text() == f"// {program} from {name}\n"
            assert owner.receipt["artifacts"][path]["sha256"] == owner.digest(owner.output / path)
    with pytest.raises(ValueError, match="scratch must be new"):
        owner.prepare()


def test_block_order_and_guard_failure_do_not_lose_later_evidence(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)
    trees = {name: tmp_path / name for name in ("main", "candidate")}
    for tree in trees.values():
        tree.mkdir()
    owner.receipt["builds"] = {name: {"returncode": 0} for name in trees}
    calls = []
    emitted = []
    monkeypatch.setattr(owner, "prepare", lambda: trees)
    monkeypatch.setattr(owner, "prepare_allocation_trace", lambda: None)
    monkeypatch.setattr(owner, "command", lambda *args: {"returncode": 0})
    monkeypatch.setattr(owner, "retain", lambda *args: None)
    monkeypatch.setattr(owner, "samples", lambda label, *args, **kwargs: calls.append(label))
    monkeypatch.setattr(owner, "emitted", lambda compiler, tree, *args: emitted.append((compiler, tree)))
    monkeypatch.setattr(owner, "guard", lambda name, tree: owner.receipt["guards"].update({name: 1}))
    assert owner.execute() == 1
    assert calls == [
        "floor-before-main",
        "main-main-BenchArc",
        "main-main-BenchStrings",
        "main-main-RunStrings",
        "candidate-main-BenchArc",
        "candidate-main-BenchStrings",
        "candidate-main-RunStrings",
        "floor-after-main",
        "floor-before-candidate",
        "candidate-candidate-BenchArc",
        "candidate-candidate-BenchStrings",
        "candidate-candidate-RunStrings",
        "main-candidate-BenchArc",
        "main-candidate-BenchStrings",
        "main-candidate-RunStrings",
        "floor-after-candidate",
    ]
    assert (
        emitted
        == [("main", "main")] * 3
        + [("candidate", "main")] * 3
        + [("candidate", "candidate")] * 3
        + [("main", "candidate")] * 3
    )
    assert owner.receipt["guards"] == {"main": 1, "candidate": 1}
    assert json.loads((owner.output / "receipt.json").read_text())["status"] == "diagnostic completed with failures"


def test_emitted_c_capture_is_unmeasured_and_keeps_the_same_compiler_argv(tmp_path: Path, monkeypatch) -> None:
    owner = diagnostic(tmp_path)
    tree = tmp_path / "main"
    compiler = tree / "bin/btrcc"
    calls = []

    def command(label, argv, cwd, env, *, residency=False):
        assert cwd == tree and env["BTRC_HOME"] == str(tree / "src")
        assert residency == (label == "emitted-main-main-BenchArc")
        calls.append(argv)
        owner.output.mkdir(exist_ok=True)
        output = owner.output / f"{label}.stdout"
        output.write_text("int main(void) { return 0; }\n")
        if "-o" in argv:
            Path(argv[argv.index("-o") + 1]).write_bytes(b"native binary")
        return {"returncode": 0, "stdout": output.name}

    def unexpected_measure(*args, **kwargs):
        pytest.fail("retaining C must not become another peak sample")

    monkeypatch.setattr(owner, "command", command)
    monkeypatch.setattr(Peak, "measure", unexpected_measure)
    traced = []
    monkeypatch.setattr(owner, "trace_allocations", lambda *args: traced.append(args))
    owner.emitted("main", "main", tree, compiler, "BenchArc")
    assert calls[0] == [str(compiler), str(tree / "tests/benchmarks/BenchArc.btrc")]
    assert len(calls) == 3 and "-O0" in calls[1] and "-O2" in calls[2]
    assert traced == [("heap-main-BenchArc", calls[0], tree, owner.output / "emitted-main-main-BenchArc.c")]
    assert len(owner.receipt["artifacts"]) == 3
    assert owner.receipt["emissions"]["emitted-main-main-BenchArc"]["cc_returncodes"] == {"-O0": 0, "-O2": 0}


def test_existing_evidence_is_not_overwritten(tmp_path: Path) -> None:
    owner = diagnostic(tmp_path)
    owner.save()
    original = (owner.output / "receipt.json").read_bytes()
    with pytest.raises(ValueError, match="evidence already exists"):
        owner.execute()
    assert (owner.output / "receipt.json").read_bytes() == original


SMAPS = """00400000-00404000 r-xp 00000000 08:01 42 /tree with spaces/bin/btrcc
Size:                 16 kB
Rss:                   8 kB
Pss:                   4 kB
Shared_Clean:          4 kB
Shared_Dirty:          0 kB
Private_Clean:         4 kB
Private_Dirty:         0 kB
Anonymous:             0 kB
00600000-00601000 rw-p 00000000 00:00 0 [heap]
Size:                  4 kB
Rss:                   4 kB
Pss:                   4 kB
Shared_Clean:          0 kB
Shared_Dirty:          0 kB
Private_Clean:         0 kB
Private_Dirty:         4 kB
Anonymous:             4 kB
VmFlags: rd wr mr mw me ac sd
"""


def test_resident_maps_preserve_accounting_and_file_paths():
    rows = MemoryDiagnostic.resident_maps(SMAPS)
    assert [row["path"] for row in rows] == ["/tree with spaces/bin/btrcc", "[heap]"]
    assert sum(row["Rss"] for row in rows) == 12 * 1024
    assert sum(row["Pss"] for row in rows) == 8 * 1024
    assert sum(row["Anonymous"] for row in rows) == 4 * 1024
    assert rows[0]["permissions"] == "r-xp" and rows[1]["Private_Dirty"] == 4096
    assert MemoryDiagnostic.resident_maps("") == []  # A process that has exited.
    with pytest.raises(ValueError, match="incomplete smaps accounting"):
        MemoryDiagnostic.resident_maps(SMAPS.replace("Rss:                   8 kB\n", ""))
    with pytest.raises(ValueError, match="invalid smaps counter"):
        MemoryDiagnostic.resident_maps(SMAPS.replace("8 kB", "8 MB"))


@pytest.mark.parametrize("status,available", [(0, True), (7, True), (7, False)])
def test_residency_observation_keeps_child_output_and_failure(tmp_path, monkeypatch, status, available):
    owner = diagnostic(tmp_path)
    release = tmp_path / "release"
    original = Path.read_text

    def read(path, *args, **kwargs):
        if str(path).startswith("/proc/") and path.name == "smaps":
            release.touch()
            if not available:
                raise PermissionError("procfs unavailable")
            return SMAPS
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    # The observer releases this actual process. Its exit status and output
    # must remain authoritative even when procfs access is unavailable.
    command = [
        sys.executable,
        "-c",
        "import pathlib,sys,time; print('emitted C'); "
        "p=pathlib.Path(sys.argv[1]); deadline=time.monotonic()+5\n"
        "while not p.exists() and time.monotonic()<deadline: time.sleep(.01)\n"
        "sys.exit(int(sys.argv[2]) if p.exists() else 99)",
        str(release),
        str(status),
    ]
    result = owner.command("mapped", command, tmp_path, dict(os.environ), residency=True)
    assert result["returncode"] == status
    assert (owner.output / result["stdout"]).read_text() == "emitted C\n"
    observed = result["residency"]
    if available:
        assert observed["samples"] >= 1 and observed["maximum_sampled_rss_bytes"] == 12 * 1024
        assert (owner.output / observed["snapshot"]).read_text() == SMAPS
    else:
        assert observed["samples"] == 0 and "maximum_sampled_rss_bytes" not in observed
        assert "procfs unavailable" in observed["last_observation_error"]


def test_residency_timeout_reaps_the_observed_process(tmp_path, monkeypatch):
    owner = diagnostic(tmp_path)
    processes = []
    original = subprocess.Popen

    def launch(*args, **kwargs):
        process = original(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr("tests.benchmarks.diagnostic.COMMAND_TIMEOUT", 0.05)
    result = owner.command(
        "timeout", [sys.executable, "-c", "import time; time.sleep(10)"], tmp_path, dict(os.environ), residency=True
    )
    assert result["returncode"] is None and "timed out" in result["error"]
    assert len(processes) == 1 and processes[0].poll() is not None


def test_allocation_trace_replays_realloc_failures_and_peak_ownership(tmp_path):
    trace = tmp_path / "allocations"
    trace.write_text(
        "= Start\n"
        "@ /compiler with spaces:(first)[0x10] + 0xa 0x10\n"
        "@ /compiler:(second)[0x20] + 0xb 0x20\n"
        "! 0xa 0x1000\n"  # Failed realloc leaves the original allocation live.
        "+ (nil) 0x1000\n"  # Failed malloc adds no bytes.
        "< 0xa\n"
        "@ /compiler:(grown)[0x30] > 0xa 0x40\n"  # In-place growth.
        "- 0xb\n"
        "< 0xa\n"
        "@ /compiler:(moved)[0x40] > 0xc 0x8\n"  # Moved and shrunk.
        "- 0xc\n"
        "- 0xd\n"  # Allocated before tracing began.
        "= End\n"
    )
    summary = AllocationTrace.summarize(trace)
    assert summary["peak_requested_bytes"] == 96
    assert summary["peak_event"] == 6 and summary["events"] == 11
    assert summary["final_requested_bytes"] == 0 and summary["untracked_releases"] == 1
    assert summary["peak_sites"] == {
        "/compiler:(second)[0x20]": {"bytes": 32, "allocations": 1},
        "/compiler:(grown)[0x30]": {"bytes": 64, "allocations": 1},
    }
    assert next(AllocationTrace.events(trace))[3] == "/compiler with spaces:(first)[0x10]"


@pytest.mark.parametrize(
    "contents",
    [
        "+ 0xa 0x10\n= End\n",
        "= Start\n+ 0xa 0x10\n",
        "= Start\n= End\n- 0xa\n",
        "= Start\n- 0xa 0x10\n= End\n",
        "= Start\n+ 0xa\n= End\n",
        "= Start\n+ 0xa 0x10\n+ 0xa 0x20\n= End\n",
        "= Start\ncorrupt\n= End\n",
    ],
)
def test_allocation_trace_rejects_incomplete_or_inconsistent_evidence(tmp_path, contents):
    trace = tmp_path / "allocations"
    trace.write_text(contents)
    with pytest.raises(ValueError):
        AllocationTrace.summarize(trace)


@pytest.mark.parametrize(
    "status,complete,same_output", [(0, True, True), (3, False, True), (0, False, True), (0, True, False)]
)
def test_allocation_trace_is_separate_and_preserves_failures(tmp_path, monkeypatch, status, complete, same_output):
    owner = diagnostic(tmp_path)
    owner.output.mkdir()
    owner.trace_preload = "/lib/debug.so:/trace.so"
    source = owner.output / "original.c"
    source.write_text("original C\n")
    argv = ["/compiler", "/BenchStrings.btrc"]

    def command(label, command, cwd, env):
        assert command == argv and cwd == tmp_path
        assert env["LD_PRELOAD"] == owner.trace_preload
        assert env["MALLOC_TRACE"] == str(owner.output / "heap.mtrace")
        Path(env["MALLOC_TRACE"]).write_text("= Start\n+ 0xa 0x10\n" + ("= End\n" if complete else ""))
        (owner.output / "heap.stdout").write_text("original C\n" if same_output else "changed C\n")
        return {"returncode": status, "stdout": "heap.stdout"}

    monkeypatch.setattr(owner, "command", command)
    monkeypatch.setattr(Peak, "measure", lambda *args, **kwargs: pytest.fail("trace must never be a peak sample"))
    owner.trace_allocations("heap", argv, tmp_path, source)
    evidence = owner.receipt["allocation_traces"]["heap"]
    assert evidence["returncode"] == status
    assert evidence["complete"] == (status == 0 and complete and same_output)
    assert evidence["sha256"] == owner.digest(owner.output / "heap.mtrace")
    assert "LD_PRELOAD" not in owner.environment(tmp_path)
    assert "MALLOC_TRACE" not in owner.environment(tmp_path)


def test_trace_capability_failure_precedes_compiler_builds(tmp_path, monkeypatch):
    owner = diagnostic(tmp_path)

    def fail():
        raise RuntimeError("no glibc tracer")

    monkeypatch.setattr(owner, "prepare_allocation_trace", fail)
    monkeypatch.setattr(owner, "prepare", lambda: pytest.fail("must not build compilers"))
    assert owner.execute() == 1
    assert owner.receipt["error"] == "RuntimeError: no glibc tracer"


@pytest.mark.skipif(sys.platform != "linux", reason="glibc allocation tracing requires native Linux")
def test_native_glibc_trace_control(tmp_path):
    owner = diagnostic(tmp_path)
    owner.output.mkdir()
    owner.prepare_allocation_trace()
    assert owner.receipt["allocation_trace_control"]["summary"]["peak_requested_bytes"] >= 131072
