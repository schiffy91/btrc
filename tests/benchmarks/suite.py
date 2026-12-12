"""Measurements: what the suite times and how it times it."""

from __future__ import annotations

import os
import platform
import re
import resource
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.benchmarks.perf import PHASES, CompilerRun, TimingReport

from .app_scale import AppScaleFixture

REPO = Path(__file__).resolve().parents[2]
PROGRAMS = REPO / "tests" / "benchmarks"
CFLAGS = shlex.split(os.environ.get("BTRC_CFLAGS", "-std=c11 -pedantic"))
LIBS = ["-lm", "-lpthread"]
# A timed command is one compile or one benchmark run; the limit bounds a hang.
COMMAND_TIMEOUT = 1800.0
TIME = Path("/usr/bin/time")
FOOTPRINT = re.compile(r"(\d+)\s+peak memory footprint")
TIMING_VARIABLE = "BTRC_TIMING"
# Runs argv[1:] with standard output discarded and prints the child's own
# maximum resident set and exit code. Peak.measure spawns workloads through it.
MAXRSS_REPORTER = (
    "import os, subprocess, sys\n"
    "child = subprocess.Popen(sys.argv[1:], stdout=subprocess.DEVNULL)\n"
    "_, status, usage = os.wait4(child.pid, 0)\n"
    "print(usage.ru_maxrss, os.waitstatus_to_exitcode(status))\n"
)


@dataclass(frozen=True)
class Program:
    name: str
    path: Path

    @property
    def runs(self) -> bool:
        """Workloads named Run* are executed and timed; the rest are compile-only."""

        return self.name.startswith("Run") or self.name == "BenchHello"

    @property
    def phases(self) -> bool:
        """Keep phase attribution for the floor and both stdlib workloads."""

        return self.name in {"BenchHello", "CompileStdlibHeavy", AppScaleFixture.NAME}

    @property
    def native(self) -> bool:
        return self.name == AppScaleFixture.NAME

    def check_output(self, stdout: str, frontend: str) -> None:
        if self.name == AppScaleFixture.NAME and stdout != AppScaleFixture.expected_stdout():
            raise RuntimeError(f"{self.name}: {frontend} output failed the workload contract: {stdout!r}")

    @classmethod
    def discover(cls, names: list[str] | None = None) -> list[Program]:
        """Every benchmark program, or the named ones, which must all exist."""

        programs = [cls(path.stem, path) for path in sorted(PROGRAMS.glob("*.btrc"))]
        if names:
            wanted = set(names)
            programs = [program for program in programs if program.name in wanted]
            missing = wanted - {program.name for program in programs}
            if missing:
                raise ValueError(f"unknown benchmark programs: {', '.join(sorted(missing))}")
        return programs


@dataclass
class Timing:
    wall_ms: float
    cpu_ms: float
    stdout: str = ""
    stderr: str = ""

    @staticmethod
    def children_cpu_seconds() -> float:
        """User plus system time of reaped children, at microsecond resolution.

        os.times() reports children in clock ticks (10 ms on Linux), which cannot
        resolve a 14 ms compile; getrusage carries the kernel's timeval.
        """

        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return usage.ru_utime + usage.ru_stime

    @classmethod
    def run(cls, command: list[str], env: dict[str, str], cwd: Path) -> Timing:
        """Time one run of `command`, which must succeed."""

        before = cls.children_cpu_seconds()
        started = time.perf_counter()
        completed = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=COMMAND_TIMEOUT)
        # Preserve line endings in generated C for the byte comparison.
        stdout = completed.stdout.decode("utf-8")
        stderr = completed.stderr.decode("utf-8", errors="replace")
        wall = time.perf_counter() - started
        cpu = cls.children_cpu_seconds() - before
        if completed.returncode != 0:
            raise RuntimeError(f"{' '.join(command)} failed ({completed.returncode}):\n{stderr[:2000]}")
        return cls(wall * 1000.0, cpu * 1000.0, stdout, stderr)

    @classmethod
    def best(cls, command: list[str], env: dict[str, str], cwd: Path, repeat: int) -> tuple[Timing, list[Timing]]:
        """Best-of-N wall and CPU time; the minimum is the stable estimator on a shared host."""

        samples = [cls.run(command, env, cwd) for _ in range(repeat)]
        fastest = min(samples, key=lambda sample: sample.wall_ms)
        return cls(fastest.wall_ms, min(sample.cpu_ms for sample in samples), fastest.stdout, fastest.stderr), samples


@dataclass(frozen=True)
class Peak:
    """One process's peak memory in bytes, and which counter reported it."""

    bytes: int
    source: str  # "footprint" or "maxrss"

    @classmethod
    def measure(
        cls,
        command: list[str],
        env: dict[str, str],
        cwd: Path,
        *,
        observation: Callable[[int, int], None] | None = None,
    ) -> Peak:
        """The peak memory of one run of `command`, which must succeed.

        On macOS it is the peak footprint `/usr/bin/time -l` reports, the number the
        M11 budget is written in. Elsewhere it is the child's own maximum resident
        set from wait4 (KiB on Linux), which a reaped sibling cannot inflate the way
        RUSAGE_CHILDREN's running maximum would.
        An optional observer receives raw wait4 usage and child status before
        failure checking, so diagnostics retain failed samples too.
        The child is spawned by a reporter process rather than by this one:
        Linux folds the address space a process execs from into its maximum
        resident set, and a forked or vforked
        child execs from its parent's, so a child of a 180 MiB pytest worker would
        report at least 180 MiB. Standard output is discarded.
        """

        if cls.counter() == "footprint":
            completed = subprocess.run(
                [str(TIME), "-l", *command],
                cwd=cwd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                timeout=COMMAND_TIMEOUT,
            )
            if completed.returncode != 0:
                raise RuntimeError(f"{' '.join(command)} failed ({completed.returncode}):\n{completed.stderr[-2000:]}")
            found = FOOTPRINT.search(completed.stderr)
            if found is None:
                raise RuntimeError(f"{TIME} -l reported no peak memory footprint:\n{completed.stderr[-2000:]}")
            return cls(int(found.group(1)), "footprint")
        with tempfile.TemporaryFile() as errors:
            reporter = subprocess.run(
                [sys.executable, "-c", MAXRSS_REPORTER, *command],
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                timeout=COMMAND_TIMEOUT,
            )
            fields = reporter.stdout.split()
            if observation is not None and reporter.returncode == 0 and len(fields) == 2:
                observation(int(fields[0]), int(fields[1]))
            returncode = int(fields[1]) if reporter.returncode == 0 and len(fields) == 2 else reporter.returncode
            if returncode != 0:
                errors.seek(0)
                detail = errors.read().decode(errors="replace")[-2000:]
                raise RuntimeError(f"{' '.join(command)} failed ({returncode}):\n{detail}")
        return cls(int(fields[0]) * (1 if sys.platform == "darwin" else 1024), "maxrss")

    @staticmethod
    def counter() -> str:
        """Which counter `measure` reads on this host."""

        return "footprint" if sys.platform == "darwin" and TIME.is_file() else "maxrss"


@dataclass(frozen=True)
class Workload:
    """A pinned whole program whose cold `--jobs 1` compile peak is guarded.

    The command is tests/benchmarks/budget_bench.py's memory scenario, the compile the M11
    peak budget is written for: module units with debug info and one worker,
    into empty artifact caches. The workspace is read, never written; caches
    and outputs go under the suite's scratch directory.
    """

    workspace: Path
    entry: str = "src/BTRSmith.btrc"
    target: str | None = None

    @property
    def name(self) -> str:
        return Path(self.entry).stem

    @staticmethod
    def host_target() -> str | None:
        """btrcc's `--target` name for this host, when it has one."""

        system = {"darwin": "macos", "linux": "linux"}.get(sys.platform)
        machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(
            platform.machine().lower()
        )
        return f"{system}-{machine}" if system and machine else None

    @property
    def metric(self) -> str:
        return f"btrcc.workload.{self.name}_peak"

    def command(self, btrcc: Path, build: Path) -> list[str]:
        command = [str(btrcc), "--jobs", "1", "--strict-imports"]
        if self.target:
            command += ["--target", self.target]
        return [
            *command,
            "--debug",
            "--emit-link-plan",
            str(build / "p.json"),
            "--emit-units",
            str(build / "p"),
            "--module-units",
            self.entry,
            "-o",
            str(build / "p.c"),
        ]


@dataclass
class IncrementalBuild:
    """Rebuild one scratch app module through the production caches and linker."""

    btrcc: Path
    cc: list[str]
    directory: Path
    env: dict[str, str]
    original: str

    def prepare(self, revision: int) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "CompileAppScale.btrc").write_text(
            AppScaleFixture.edited_source(self.original, revision), encoding="utf-8"
        )

    def run(self, revision: int) -> None:
        env = {name: value for name, value in self.env.items() if name != TIMING_VARIABLE}
        env["BTRC_CACHE_DIR"] = str(self.directory / "cache")
        source = self.directory / "CompileAppScale.btrc"
        generated = self.directory / "app.c"
        plan = self.directory / "app.link.json"
        binary = self.directory / "app"
        runner = partial(subprocess.run, env=env, cwd=self.directory, timeout=COMMAND_TIMEOUT)
        compiled = runner(
            [
                str(self.btrcc),
                "--strict-imports",
                "--debug",
                "--emit-link-plan",
                str(plan),
                "--emit-units",
                str(self.directory / "app"),
                "--module-units",
                "--jobs",
                "1",
                str(source),
                "-o",
                str(generated),
            ],
            capture_output=True,
            text=True,
        )
        if compiled.returncode:
            raise RuntimeError(f"app-scale edit {revision}: compile failed:\n{compiled.stderr[:2000]}")
        NativePlanBuilder(runner=partial(subprocess.run, env=env, timeout=COMMAND_TIMEOUT)).build(
            plan_path=plan,
            generated_c=generated,
            output=binary,
            cc=self.cc,
            optimization=1,
            jobs=1,
            object_cache=self.directory / "objects",
            report_path=self.directory / f"native-{revision}.json",
            compile_flags=CFLAGS,
            link_flags=LIBS,
        )
        executed = runner([str(binary)], capture_output=True, text=True)
        if executed.returncode or executed.stdout != AppScaleFixture.expected_stdout(revision):
            raise RuntimeError(
                f"app-scale edit {revision}: output failed the workload contract "
                f"(exit {executed.returncode}): {executed.stdout!r}\n{executed.stderr[:2000]}"
            )


@dataclass
class Suite:
    btrcc: Path
    cc: list[str]
    repeat: int
    out_dir: Path
    reference: bool = True
    peaks: bool = True
    peak_only: bool = False
    workloads: list[Workload] = field(default_factory=list)
    workload_samples: int = 1
    metrics: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def environment(self) -> dict[str, str]:
        env = dict(os.environ)
        env["BTRC_HOME"] = str(REPO / "src")
        env[TIMING_VARIABLE] = "1"
        return env

    def peak_environment(self) -> dict[str, str]:
        """As a developer compiles: no phase timing report held in memory."""

        env = {name: value for name, value in os.environ.items() if name != TIMING_VARIABLE}
        env["BTRC_HOME"] = str(REPO / "src")
        return env

    def run(self, programs: list[Program]) -> dict[str, float]:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        env = self.environment()
        if not self.peak_only:
            startup, _ = Timing.best([str(self.btrcc), "--stdlib-dir"], env, REPO, max(self.repeat, 10))
            self.metrics["btrcc.startup_ms"] = round(startup.wall_ms, 3)
        for program in programs:
            if not self.peak_only:
                self._program(program, env)
                if program.name == AppScaleFixture.NAME:
                    self._incremental(program)
            if self.peaks:
                self._program_peak(program)
        for workload in self.workloads:
            self._workload_peak(workload)
        return self.metrics

    def _incremental(self, program: Program) -> None:
        directory = self.out_dir / "incremental"
        shutil.rmtree(directory, ignore_errors=True)
        build = IncrementalBuild(
            self.btrcc, self.cc, directory, self.peak_environment(), program.path.read_text(encoding="utf-8")
        )
        build.prepare(0)
        build.run(0)
        build.run(0)
        samples = []
        for revision in range(1, max(1, self.repeat) + 1):
            build.prepare(revision)
            started = time.perf_counter()
            build.run(revision)
            samples.append((time.perf_counter() - started) * 1000)
        self.metrics["incremental.edit_ms"] = round(min(samples), 3)

    def _program_peak(self, program: Program) -> None:
        """The compile's peak memory, the lowest of up to three samples."""

        command = [str(self.btrcc), str(program.path)]
        if program.native:
            command.insert(1, "--no-cache")
        samples = [Peak.measure(command, self.peak_environment(), REPO) for _ in range(max(1, min(self.repeat, 3)))]
        self.metrics[f"btrcc.compile.{program.name}_peak"] = min(sample.bytes for sample in samples)

    def _workload_peak(self, workload: Workload) -> None:
        """The workload's cold compile peak, the lowest of its samples."""

        scratch = self.out_dir / "workloads" / workload.name
        samples: list[Peak] = []
        for _ in range(max(1, self.workload_samples)):
            shutil.rmtree(scratch, ignore_errors=True)
            (scratch / "cache").mkdir(parents=True)
            (scratch / "build").mkdir()
            env = {**self.peak_environment(), "BTRC_CACHE_DIR": str(scratch / "cache")}
            samples.append(Peak.measure(workload.command(self.btrcc, scratch / "build"), env, workload.workspace))
        shutil.rmtree(scratch, ignore_errors=True)
        lowest = min(samples, key=lambda sample: sample.bytes)
        self.metrics[workload.metric] = lowest.bytes
        self.notes.append(
            f"{workload.name}: cold --jobs 1 peak {lowest.source} {lowest.bytes} bytes ({lowest.bytes / 2**30:.3f} GiB)"
        )

    def _program(self, program: Program, env: dict[str, str]) -> None:
        name = program.name
        command = [str(self.btrcc), str(program.path)]
        plan = self.out_dir / f"{name}.link.json"
        if program.native:
            command[1:1] = ["--no-cache", "--emit-link-plan", str(plan)]
        compiled, _ = Timing.best(command, env, REPO, self.repeat)
        self.metrics[f"btrcc.compile.{name}_ms"] = round(compiled.wall_ms, 3)
        self.metrics[f"btrcc.compile.{name}_cpu_ms"] = round(compiled.cpu_ms, 3)
        if program.phases:
            phases = TimingReport.phase_times(compiled.stderr, compilers=("btrcc",), per_second=1000)
            if name == AppScaleFixture.NAME:
                if not set(PHASES) <= phases.keys():
                    raise RuntimeError(f"{name}: compiler timing report is missing stage marks")
                for phase, millis in phases.items():
                    self.metrics[f"btrcc.phase.{name}.marks.{phase}_ms"] = round(millis, 3)
                seconds = {phase: millis / 1000 for phase, millis in phases.items()}
                totals = CompilerRun(
                    "btrcc", compiled.wall_ms / 1000, compiled.cpu_ms / 1000, 0, seconds, "", ""
                ).phase_totals()
                phases = {phase: totals[phase] * 1000 for phase in PHASES}
            for phase, millis in phases.items():
                self.metrics[f"btrcc.phase.{name}.{phase}_ms"] = round(millis, 3)
        c_source = compiled.stdout
        c_path = self.out_dir / f"{name}.c"
        c_path.write_bytes(c_source.encode("utf-8"))
        self.metrics[f"c.{name}.bytes"] = len(c_source.encode("utf-8"))
        self.metrics[f"c.{name}.lines"] = c_source.count("\n")
        reference_c = None
        if self.reference:
            reference_ms, reference_c = self._reference(program)
            self.metrics[f"reference.compile.{name}_ms"] = round(reference_ms, 3)
            reference_path = self.out_dir / f"{name}.reference.c"
            reference_path.write_bytes(reference_c.encode("utf-8"))
            if c_source != reference_c:
                raise RuntimeError(f"{name}: reference and self-host emitted different C in {self.out_dir}")
        for level in ("O0", "O2"):
            binary = self.out_dir / f"{name}.{level}"
            timing = self._build(program, c_path, plan, binary, int(level[1]), env, self.repeat if level == "O0" else 1)
            self.metrics[f"cc.{name}.{level}_ms"] = round(timing.wall_ms, 3)
            if level == "O2":
                self.metrics[f"binary.{name}.bytes"] = binary.stat().st_size
        ran, _ = Timing.best(
            [str(self.out_dir / f"{name}.O2")], env, self.out_dir, max(self.repeat, 5) if program.runs else 1
        )
        program.check_output(ran.stdout, "self-host")
        if program.runs:
            self.metrics[f"run.{name}_ms"] = round(ran.wall_ms, 3)
            self.metrics[f"run.{name}_cpu_ms"] = round(ran.cpu_ms, 3)
        if reference_c is not None:
            # Exercise both native link plans even when the generated C agrees.
            reference_binary = self.out_dir / f"{name}.reference"
            self._build(
                program, reference_path, self.out_dir / f"{name}.reference.link.json", reference_binary, 2, env, 1
            )
            reference_run = Timing.run([str(reference_binary)], env, self.out_dir)
            program.check_output(reference_run.stdout, "reference")
            parity = 1 if reference_run.stdout == ran.stdout else 0
            self.metrics[f"c.{name}.parity"] = parity
            if not parity:
                self.notes.append(
                    f"{name}: reference and self-host programs print different output; see {self.out_dir}"
                )

    def _build(
        self, program: Program, source: Path, plan: Path, binary: Path, level: int, env: dict[str, str], repeat: int
    ) -> Timing:
        if not program.native:
            command = [*self.cc, *CFLAGS, f"-O{level}", str(source), "-o", str(binary), *LIBS]
            return Timing.best(command, env, REPO, repeat)[0]
        samples = []
        builder = NativePlanBuilder(runner=partial(subprocess.run, env=env, timeout=COMMAND_TIMEOUT))
        for _ in range(repeat):
            before = Timing.children_cpu_seconds()
            started = time.perf_counter()
            builder.build(
                plan_path=plan,
                generated_c=source,
                output=binary,
                cc=self.cc,
                optimization=level,
                jobs=1,
                compile_flags=CFLAGS,
                link_flags=LIBS,
            )
            samples.append(
                Timing((time.perf_counter() - started) * 1000, (Timing.children_cpu_seconds() - before) * 1000)
            )
        return min(samples, key=lambda sample: sample.wall_ms)

    def _reference(self, program: Program) -> tuple[float, str]:
        """In-process reference transpile, best of N after one warm-up."""

        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        from src.compiler.python import Compiler, CompilerOptions

        compiler = Compiler()
        source = program.path.read_text(encoding="utf-8")

        def transpile() -> tuple[str, str]:
            # The production pipeline, uncached so every repetition does the work.
            result = compiler.compile(
                source, str(program.path), CompilerOptions(map_stdlib_positions=True, use_cache=False)
            )
            if result.failure is not None or result.c_source is None:
                raise RuntimeError(f"{program.name}: reference compile failed: {result.failure}")
            if result.analyzed is not None and result.analyzed.errors:
                raise RuntimeError(f"{program.name}: reference analyzer errors: {result.analyzed.errors}")
            return result.c_source, result.native_plan.canonical_json() if program.native else ""

        emitted, plan = transpile()
        if program.native:
            (self.out_dir / f"{program.name}.reference.link.json").write_text(plan)
        fastest = float("inf")
        for _ in range(self.repeat):
            started = time.perf_counter()
            transpile()
            fastest = min(fastest, (time.perf_counter() - started) * 1000.0)
        return fastest, emitted
