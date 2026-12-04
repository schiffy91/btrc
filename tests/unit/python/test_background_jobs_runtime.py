import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import NativeBindingPackage
from tests.targets.windows.bundle import TARGETS
from tests.targets.windows.executor import ExecutionRequest, WindowsNativeExecutor
from tests.targets.windows_toolchain.process_runner import Result
from tests.targets.windows_toolchain.process_runner import run as run_process
from tests.unit.btrc.selfhost_snippet_harness import assert_runtime_exit

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = ROOT / "src" / "stdlib" / "System" / "Concurrency"
FIXTURE = ROOT / "tests" / "native" / "background_jobs"
CONFORMANCE = FIXTURE / "BackgroundJobsConformance.btrc"
FAILURES = FIXTURE / "BackgroundJobsFailures.btrc"
EXPECTED = FIXTURE / "background_jobs_conformance.expected"
WORKER_POOLS = FIXTURE / "HostWorkerPools.btrc"
WORKER_POOLS_EXPECTED = FIXTURE / "host_worker_pools.expected"
COMPILE_TIMEOUT = 180
RUN_TIMEOUT = 90
NATIVE_WORKER = FIXTURE / "NativeWorkerFailures.btrc"
COMPLETION_READY_RETRY = ROOT / "tests/native/gui/ui2/CompletionReadyRetry.btrc"
FAULT_CONTROLS = (
    FIXTURE / "NativeThreadFaultControl.h",
    (
        "job_fault_reset",
        "job_fault_at",
        "job_fault_calls",
        "job_fault_live_threads",
        "job_fault_disposals",
        "job_fault_dispose",
        "FAULT_MUTEX_INIT",
        "FAULT_COND_INIT",
        "FAULT_CREATE",
        "FAULT_JOIN",
        "FAULT_MUTEX_DESTROY",
        "FAULT_COND_DESTROY",
        "FAULT_MUTEX_TRYLOCK",
    ),
)
# Each probe program binds its fixture's header; it re-spells no prototype.
BINDINGS = {
    CONFORMANCE: (
        FIXTURE / "background_job_probe.h",
        (
            "job_probe_reset",
            "job_probe_release",
            "job_probe_released",
            "job_probe_mark_started",
            "job_probe_mark_finished",
            "job_probe_record_disposal",
            "job_probe_started",
            "job_probe_finished",
            "job_probe_runs",
            "job_probe_disposals",
            "job_probe_yield",
            "JobProbeBehavior",
            "JOB_PROBE_COMPLETE",
            "JOB_PROBE_HOLD",
            "JOB_PROBE_CANCEL",
            "JOB_PROBE_FAIL",
            "JOB_PROBE_THROW",
            "JOB_PROBE_CLEANUP_THROW",
        ),
    ),
    FAILURES: FAULT_CONTROLS,
    NATIVE_WORKER: FAULT_CONTROLS,
    COMPLETION_READY_RETRY: FAULT_CONTROLS,
}

PLANNED_CONSUMER = """\
#include <assert.h>

import Library.System.Concurrency;

int main() {
    BackgroundJobsOpen opened = BackgroundJobExecutor.open(1, 1);
    assert(opened.kind == BACKGROUND_JOBS_OPENED);
    BackgroundJobExecutor? maybeExecutor = opened.executor;
    assert(maybeExecutor != null);
    if (maybeExecutor == null) { return 1; }
    BackgroundJobExecutor executor = maybeExecutor;
    BackgroundJobsClose closed = executor.close(BACKGROUND_JOBS_DRAIN);
    assert(closed.kind == BACKGROUND_JOBS_CLOSED);
    print("PASS: planned background jobs runtime");
    return 0;
}
"""


def _transpile(
    frontend: str,
    output: Path,
    request: pytest.FixtureRequest,
    source: Path = CONFORMANCE,
    *,
    threads: bool = True,
) -> None:
    if source in BINDINGS:
        NativeBindingPackage.require_reader()
        source = NativeBindingPackage.write(source, output.parent / f"{output.stem}-package", *BINDINGS[source])
    target = PackageTarget.parse(None)
    target_text = f"{target.operating_system}-{target.architecture}"
    environment = {
        **os.environ,
        "BTRC_CACHE_DIR": str(output.parent / f"cache-{frontend}"),
        "BTRC_HOME": str(ROOT / "src"),
    }
    if frontend == "python":
        command = [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--strict-imports",
            "--target",
            target_text,
            "--no-cache",
            "-o",
            str(output),
        ]
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=COMPILE_TIMEOUT,
        )
    else:
        btrcc = request.getfixturevalue("immutable_btrcc")
        result = subprocess.run(
            [str(btrcc), "--strict-imports", "--target", target_text, str(source)],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=COMPILE_TIMEOUT,
        )
        if result.returncode == 0:
            output.write_text(result.stdout)
    assert result.returncode == 0 and output.is_file(), result.stderr
    if threads:
        assert str(RUNTIME / "NativeThreads.h") in output.read_text()


def _compile(
    c_compiler: str,
    generated: Path,
    executable: Path,
    *,
    sanitized: bool = False,
    faults: bool = False,
) -> None:
    environment = dict(os.environ)
    sanitizer_flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if sanitized else []
    if sanitized and sys.platform == "darwin":
        environment.pop("DEVELOPER_DIR", None)
        environment.pop("SDKROOT", None)
    sdk_flags = []
    if sanitized and sys.platform == "darwin":
        sdk_flags = ["-isysroot", environment["BTRC_NATIVE_SYSROOT"], "-target", environment["BTRC_NATIVE_TARGET"]]
    flags = [
        *sanitizer_flags,
        *sdk_flags,
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic-errors",
        "-pthread",
        f"-I{FIXTURE}",
    ]
    objects = []
    for name, source in (
        ("generated", generated),
        ("probe", FIXTURE / ("NativeThreadFaults.c" if faults else "background_job_probe.c")),
    ):
        object_path = executable.with_suffix(f".{name}.o")
        hooks = ["-include", str(FIXTURE / "NativeThreadFaults.h")] if faults and name == "generated" else []
        result = subprocess.run(
            [c_compiler, *flags, *hooks, "-c", str(source), "-o", str(object_path)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=COMPILE_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        objects.append(object_path)
    result = subprocess.run(
        [
            c_compiler,
            *sanitizer_flags,
            *sdk_flags,
            *(str(object_path) for object_path in objects),
            "-pthread",
            "-o",
            str(executable),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("c_compiler", ["gcc", "clang"])
def test_bounded_background_jobs_on_both_frontends_and_c_compilers(
    compiler: str,
    c_compiler: str,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    if not shutil.which(c_compiler):
        pytest.skip(f"{c_compiler} is unavailable")
    generated = tmp_path / f"background-jobs-{compiler}-{c_compiler}.c"
    executable = tmp_path / f"background-jobs-{compiler}-{c_compiler}"
    _transpile(compiler, generated, request)
    _compile(c_compiler, generated, executable)
    result = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == EXPECTED.read_text()
    assert result.stderr == ""


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="HostWorkerPools forks only on linux and macOS")
def test_host_worker_pools_on_both_frontends(compiler, tmp_path, request):
    """HostWorkerPools selects its provider by target, so this program needs
    --target and cannot run in the target-less corpus runner."""
    generated = tmp_path / f"host-worker-pools-{compiler}.c"
    executable = tmp_path / f"host-worker-pools-{compiler}"
    _transpile(compiler, generated, request, WORKER_POOLS, threads=False)
    flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic-errors", "-O2"]
    built = subprocess.run(
        ["cc", *flags, str(generated), "-o", str(executable), "-lm", "-pthread"],
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == WORKER_POOLS_EXPECTED.read_text()
    assert result.stderr == ""


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="requires a supported POSIX sanitizer toolchain")
def test_background_jobs_managed_callbacks_with_sanitizers(compiler, tmp_path, request):
    generated = tmp_path / f"background-jobs-{compiler}.c"
    executable = tmp_path / f"background-jobs-{compiler}"
    _transpile(compiler, generated, request)
    _compile("/usr/bin/clang" if sys.platform == "darwin" else "clang", generated, executable, sanitized=True)
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == EXPECTED.read_text()
    assert result.stderr == ""


@pytest.mark.parametrize("sanitized", [False, True])
def test_background_jobs_sdk_failures_and_retry(compiler, tmp_path, request, sanitized):
    if sanitized and sys.platform not in {"darwin", "linux"}:
        pytest.skip("requires a supported POSIX sanitizer toolchain")
    generated = tmp_path / f"background-jobs-failures-{compiler}.c"
    executable = tmp_path / f"background-jobs-failures-{compiler}"
    _transpile(compiler, generated, request, FAILURES)
    _compile(
        "/usr/bin/clang" if sanitized and sys.platform == "darwin" else "clang",
        generated,
        executable,
        sanitized=sanitized,
        faults=True,
    )
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: background jobs failure recovery\n"
    assert result.stderr == ""


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize(
    "fixture, message",
    [
        ("BackgroundJobTemporaryFailure", "temporary cleanup failed"),
        ("BackgroundJobDisposalFailure", "work disposal failed"),
    ],
)
def test_background_job_destructor_is_fatal(compiler, tmp_path, request, sanitized, fixture, message):
    if sanitized and sys.platform not in {"darwin", "linux"}:
        pytest.skip("requires a supported POSIX sanitizer toolchain")
    generated = tmp_path / f"{fixture}.c"
    executable = tmp_path / fixture
    _transpile(compiler, generated, request, FIXTURE / f"{fixture}.btrc")
    _compile(
        "/usr/bin/clang" if sanitized and sys.platform == "darwin" else "clang",
        generated,
        executable,
        sanitized=sanitized,
    )
    ran = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )
    assert_runtime_exit(ran, message)


@pytest.mark.parametrize("sanitized", [False, True])
def test_native_worker_retains_its_body_until_join(compiler, tmp_path, request, sanitized):
    """NativeWorker owns the start/join envelope BackgroundJobExecutor and the
    ALSA stream share: it retains the body only while the thread lives and
    survives SDK create and join failures."""
    if sanitized and sys.platform not in {"darwin", "linux"}:
        pytest.skip("requires a supported POSIX sanitizer toolchain")
    generated = tmp_path / f"native-worker-{compiler}.c"
    executable = tmp_path / f"native-worker-{compiler}"
    _transpile(compiler, generated, request, NATIVE_WORKER)
    _compile(
        "/usr/bin/clang" if sanitized and sys.platform == "darwin" else "clang",
        generated,
        executable,
        sanitized=sanitized,
        faults=True,
    )
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: native worker failure recovery\n"
    assert result.stderr == ""


def test_import_emits_and_links_sdk_declarations_without_native_executor(
    compiler: str,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    target = PackageTarget.parse(None)
    if target.operating_system == "windows":
        pytest.skip("Library.BackgroundJobs currently owns a POSIX runtime")
    target_text = f"{target.operating_system}-{target.architecture}"
    project = tmp_path / "project"
    project.mkdir()
    source = project / "Main.btrc"
    source.write_text(PLANNED_CONSUMER)
    (project / "btrc.toml").write_text('manifest-version = 1\n\n[package]\nname = "planned_jobs"\n')
    generated = tmp_path / f"planned-{compiler}.c"
    plan = tmp_path / f"planned-{compiler}.json"
    environment = {
        **os.environ,
        "BTRC_CACHE_DIR": str(tmp_path / f"cache-{compiler}"),
        "BTRC_HOME": str(ROOT / "src"),
    }
    if compiler == "python":
        command = [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--strict-imports",
            "--no-cache",
            "--target",
            target_text,
            "--emit-link-plan",
            str(plan),
            str(source),
            "-o",
            str(generated),
        ]
        completed = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=COMPILE_TIMEOUT,
        )
    else:
        btrcc = request.getfixturevalue("immutable_btrcc")
        command = [
            str(btrcc),
            "--strict-imports",
            "--target",
            target_text,
            "--emit-link-plan",
            str(plan),
            str(source),
        ]
        completed = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=COMPILE_TIMEOUT,
        )
        if completed.returncode == 0:
            generated.write_text(completed.stdout)
    assert completed.returncode == 0, completed.stderr
    if compiler == "btrc":
        reference_generated = tmp_path / "planned-reference.c"
        reference_plan = tmp_path / "planned-reference.json"
        reference = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                "--strict-imports",
                "--no-cache",
                "--target",
                target_text,
                "--emit-link-plan",
                str(reference_plan),
                str(source),
                "-o",
                str(reference_generated),
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=COMPILE_TIMEOUT,
        )
        assert reference.returncode == 0, reference.stderr
        assert plan.read_bytes() == reference_plan.read_bytes()
    payload = json.loads(plan.read_text())
    runtime_units = [unit for unit in payload["units"] if unit["package"] == "btrc_stdlib_backgroundjobs"]
    assert runtime_units == []
    assert "std_background_jobs_" not in generated.read_text()
    assert str(RUNTIME / "NativeThreads.h") in generated.read_text()
    executable = tmp_path / f"planned-{compiler}"
    NativePlanBuilder().build(
        plan_path=plan,
        generated_c=generated,
        output=executable,
    )
    ran = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "PASS: planned background jobs runtime\n"
    assert ran.stderr == ""


class WindowsProcessThreadsFixture:
    """Two-stage native proof: SDK projection on a reader-capable host, then
    strict C11 execution on the corresponding real Windows architecture.

    The allocated Windows qualifier calls these methods explicitly. This does
    not add platform-skipped default-suite rows or pretend WindowsMain owns a
    native SDK reader. A Clang VFS maps authenticated relocated headers without
    changing the emitted C or any SDK declarations.
    """

    SYMBOLS = (
        "PROCESS_THREADS_REAL",
        "PROCESS_THREADS_SNAPSHOT_FAILURE",
        "PROCESS_THREADS_FIRST_FAILURE",
        "PROCESS_THREADS_NEXT_FAILURE",
        "PROCESS_THREADS_SHORT_FIRST",
        "PROCESS_THREADS_SHORT_NEXT",
        "PROCESS_THREADS_SHORT_VALID",
        "PROCESS_THREADS_CLOSE_FAILURE",
        "PROCESS_THREADS_EMPTY",
        "PROCESS_THREADS_FOREIGN_ONLY",
        "process_threads_child_mode",
        "process_threads_start_held",
        "process_threads_stop_held",
        "process_threads_start_foreign",
        "process_threads_stop_foreign",
        "process_threads_reset",
        "process_threads_snapshots",
        "process_threads_closes",
        "process_threads_next_calls",
        "process_threads_bad_sizes",
        "process_threads_live_snapshots",
        "process_threads_foreign_seen",
    )

    @staticmethod
    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def command(argv: list[str], directory: Path, label: str, timeout: int, *, env=None) -> Result:
        result = run_process(argv, cwd=ROOT, env=env, timeout=timeout)
        (directory / f"{label}.stdout").write_bytes(result.stdout)
        (directory / f"{label}.stderr").write_bytes(result.stderr)
        (directory / f"{label}.result.json").write_text(
            json.dumps(
                {"argv": argv, "returncode": result.returncode, "timed_out": result.timed_out, "error": result.error},
                indent=2,
            )
            + "\n"
        )
        assert not result.timed_out and result.error is None, result
        assert result.returncode == 0, (argv, result.stderr)
        assert not result.stderr, result.stderr
        return result

    @classmethod
    def project(cls, frontend: str, target: str, directory: Path, *, btrcc: Path | None = None) -> Path:
        assert frontend in {"python", "btrc"}
        assert target in {"windows-x64", "windows-arm64"}
        assert os.environ.get("BTRC_NATIVE_HEADER_READER"), "explicit SDK reader required"
        assert directory.is_absolute(), "projection paths must be absolute"
        directory.mkdir(parents=True, exist_ok=False)
        source = NativeBindingPackage.write(
            FIXTURE / "WindowsProcessThreads.btrc",
            directory / "project",
            FIXTURE / "WindowsProcessThreadsProbe.h",
            cls.SYMBOLS,
        )
        generated, plan = directory / "Program.c", directory / "plan.json"
        if frontend == "python":
            compiler = [sys.executable, "-B", "-m", "src.compiler.python.main"]
        else:
            assert btrcc is not None and btrcc.is_file(), "allocated immutable compiler required"
            compiler = [str(btrcc)]
        flags = [
            "--strict-imports",
            "--no-cache",
            "--target",
            target,
            "--emit-link-plan",
            str(plan),
            str(source),
            "-o",
            str(generated),
        ]
        environment = {**os.environ, "BTRC_HOME": str(ROOT / "src"), "BTRC_CACHE_DIR": str(directory / "cache")}
        cls.command([*compiler, *flags], directory, "project", 120, env=environment)
        text = generated.read_text()
        includes = [RUNTIME / "Windows/ProcessThreads.h", directory / "project/WindowsProcessThreadsProbe.h"]
        mappings = {}
        for header in includes:
            assert f'#include "{header}"' in text, header
            destination = directory / "headers" / header.name
            destination.parent.mkdir(exist_ok=True)
            shutil.copyfile(header, destination)
            mappings[str(header)] = str(destination.relative_to(directory))
        for name in ("WindowsProcessThreadsProbe.c", "WindowsProcessThreadsFaults.h"):
            shutil.copyfile(FIXTURE / name, directory / name)
        files = [
            "Program.c",
            "plan.json",
            "WindowsProcessThreadsProbe.c",
            "WindowsProcessThreadsFaults.h",
            *mappings.values(),
        ]
        proof = {
            "frontend": frontend,
            "target": target,
            "compiler": compiler,
            "compiler_sha256": cls.digest(btrcc) if btrcc is not None and frontend == "btrc" else None,
            "files": {name: cls.digest(directory / name) for name in files},
            "header_mappings": mappings,
            "source": {
                str(path.relative_to(ROOT)): cls.digest(path)
                for path in (
                    RUNTIME / "ProcessThreads.btrc",
                    RUNTIME / "Windows/ProcessThreadsProvider.btrc",
                    RUNTIME / "btrc.toml",
                    FIXTURE / "WindowsProcessThreads.btrc",
                )
            },
        }
        receipt = directory / "projection.json"
        receipt.write_text(json.dumps(proof, indent=2) + "\n")
        return receipt

    @classmethod
    def run_native(
        cls,
        projection: Path,
        output: Path,
        *,
        projection_sha256: str,
        cc: tuple[str, ...],
        toolchain: dict,
        label: str,
    ) -> None:
        assert sys.platform == "win32", "requires actual Windows native execution"
        assert cls.digest(projection) == projection_sha256, "projection receipt differs from allocated proof"
        proof = json.loads(projection.read_text())
        target = {"windows-x64": "windows-x86_64", "windows-arm64": "windows-aarch64"}[proof["target"]]
        directory = projection.parent
        for name, digest in proof["files"].items():
            path = directory / name
            assert path.resolve().is_relative_to(directory.resolve()) and cls.digest(path) == digest
        output.mkdir(parents=True, exist_ok=False)
        program = directory / "Program.c"
        assert program.is_absolute(), "native caller path must be absolute"
        generated = program.read_text()
        for original, relative in proof["header_mappings"].items():
            path = PurePosixPath(original)
            assert original.startswith("/") and not original.startswith("//")
            assert "\\" not in original and ":" not in original and ".." not in path.parts
            assert path.as_posix() == original and relative in proof["files"]
            assert generated.count(f'#include "{original}"') == 1
        # Windows Clang treats a drive-less /Users/... include as relative:
        # HeaderSearch appends it to the actual includer's directory.
        overlay = {
            "version": 0,
            "roots": [
                {
                    "type": "file",
                    "name": (program.parent / original[1:]).as_posix(),
                    "external-contents": str((directory / relative).resolve()),
                }
                for original, relative in proof["header_mappings"].items()
            ],
        }
        overlay_path = output / "headers.json"
        overlay_path.write_text(json.dumps(overlay, indent=2) + "\n")
        flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic-errors", "-O2", "-I", str(directory / "headers")]
        generated_object, probe_object = output / "Program.o", output / "Probe.o"
        cls.command(
            [
                *cc,
                *flags,
                "-ivfsoverlay",
                str(overlay_path),
                "-include",
                str(directory / "WindowsProcessThreadsFaults.h"),
                "-c",
                str(directory / "Program.c"),
                "-o",
                str(generated_object),
            ],
            output,
            "generated-build",
            COMPILE_TIMEOUT,
        )
        cls.command(
            [*cc, *flags, "-c", str(directory / "WindowsProcessThreadsProbe.c"), "-o", str(probe_object)],
            output,
            "probe-build",
            COMPILE_TIMEOUT,
        )
        executable = output / "WindowsProcessThreads.exe"
        cls.command(
            [*cc, str(generated_object), str(probe_object), "-o", str(executable)], output, "link", COMPILE_TIMEOUT
        )
        # The executor admits a btrc.target-bundle/1 index for its own targets.toml row,
        # and checks the program's digest and PE machine on its private staged copy.
        bundle = {
            "schema": "btrc.target-bundle/1",
            "protocol": 1,
            "target": {
                "label": target,
                "triple": TARGETS[target][0],
                "operating_system": "windows",
                "architecture": target.split("-", 1)[1],
            },
            "runner": label,
            "toolchain": {"command": list(cc), "facts": toolchain},
            "projection_sha256": projection_sha256,
            "programs": {
                "WindowsProcessThreads": {
                    "source": "tests/native/background_jobs/WindowsProcessThreads",
                    "frontend": proof.get("frontend", "selfhost"),
                    "status": "built",
                    "artifact": executable.name,
                    "sha256": cls.digest(executable),
                }
            },
        }
        (output / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n")
        executor = WindowsNativeExecutor()
        try:
            executor.prepare(output, target)
            ran = executor.run(ExecutionRequest("WindowsProcessThreads", timeout_s=RUN_TIMEOUT))
            (output / "native.stdout").write_bytes(ran.stdout)
            (output / "native.stderr").write_bytes(ran.stderr)
            (output / "native.result.json").write_text(
                json.dumps(
                    {
                        "exit_status": ran.exit_status,
                        "signal": ran.signal,
                        "timed_out": ran.timed_out,
                        "duration_s": ran.duration_s,
                        "provenance": ran.provenance,
                    },
                    indent=2,
                )
                + "\n"
            )
            assert not ran.timed_out and ran.signal is None and ran.exit_status == 0, ran
            assert not ran.provenance["cleanup_warnings"], ran.provenance
            assert not ran.stderr, ran.stderr
            # Preserve the prior text=True universal-newline comparison; raw
            # captured bytes above remain the native evidence.
            with (output / "native.stdout").open(encoding="utf-8", newline=None) as stdout:
                assert stdout.read() == "PASS: Windows process thread count\n", ran.stdout
        finally:
            executor.close()
        for name, digest in proof["files"].items():
            assert cls.digest(directory / name) == digest, name
        assert cls.digest(projection) == projection_sha256, "projection receipt changed during native proof"


@pytest.mark.parametrize("sanitized", [False, True])
def test_completion_ready_subscription(compiler, tmp_path, request, sanitized):
    """Real worker/owner retirement, late readiness and stale-token isolation."""
    if sanitized and sys.platform not in {"darwin", "linux"}:
        pytest.skip("requires a supported POSIX sanitizer toolchain")
    source = ROOT / "tests/native/gui/ui2/BackgroundCompletionReady.btrc"
    generated = tmp_path / f"completion-ready-{compiler}.c"
    executable = tmp_path / f"completion-ready-{compiler}"
    _transpile(compiler, generated, request, source)
    _compile(
        "/usr/bin/clang" if sanitized and sys.platform == "darwin" else "clang",
        generated,
        executable,
        sanitized=sanitized,
    )
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: completion-ready subscription\n"
    assert result.stderr == ""


@pytest.mark.parametrize("sanitized", [False, True])
def test_completion_ready_explicit_retry(compiler, tmp_path, request, sanitized):
    """An injected native retirement error is sticky until explicit cancel."""
    if sanitized and sys.platform not in {"darwin", "linux"}:
        pytest.skip("requires a supported POSIX sanitizer toolchain")
    generated = tmp_path / f"completion-ready-retry-{compiler}.c"
    executable = tmp_path / f"completion-ready-retry-{compiler}"
    _transpile(compiler, generated, request, COMPLETION_READY_RETRY)
    _compile(
        "/usr/bin/clang" if sanitized and sys.platform == "darwin" else "clang",
        generated,
        executable,
        sanitized=sanitized,
        faults=True,
    )
    result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: completion-ready explicit retry\n"
    assert result.stderr == ""
