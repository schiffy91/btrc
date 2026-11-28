"""Debug launch configuration and native executable build ownership.

``ProgramBuilder`` owns one configured btrc-to-native toolchain. The compiler
(``btrcc`` or the reference compiler: both take the same arguments)
transpiles with ``--debug`` so generated C carries btrc source locations and
writes the program's native link plan beside it; the link-plan builder
(``src/runtime/link_plan``) then compiles and links exactly what the plan
names, unoptimized and with debug information, so LLDB can resolve btrc
breakpoints and stack frames. The adapter never links a program itself.

The link-plan builder runs as its own process, under the Python that runs the
reference compiler or as the packaged ``btrc-native-plan``: the adapter runs
under whichever interpreter can import LLDB's module, which need not be one the
builder supports.
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass, field

REFERENCE_COMPILER_MODULE = "src.compiler.python.main"
NATIVE_PLAN_MODULE = "src.runtime.link_plan.native_plan"
SELF_HOSTED_COMPILER = "btrcc"
NATIVE_PLAN_COMMAND = "btrc-native-plan"


@dataclass(frozen=True)
class LaunchConfig:
    """Validated, normalized state for one DAP ``launch`` request."""

    program: str
    compiler_command: tuple[str, ...]
    native_plan_command: tuple[str, ...]
    compiler_cwd: str
    runtime_cwd: str
    argv: tuple[str, ...]
    cc: str
    stop_on_entry: bool

    @classmethod
    def from_arguments(
        cls,
        arguments: dict,
        *,
        current_directory=None,
        python_executable=None,
        command_lookup=shutil.which,
    ) -> LaunchConfig:
        """Validate and normalize request arguments at launch time.

        ``compiler`` (``btrcpy`` is its earlier name) defaults to ``btrcc``
        on PATH, else the reference compiler. ``nativePlan`` defaults to the
        reference compiler's own interpreter running the link-plan module, else
        ``btrc-native-plan`` on PATH.
        """
        if not isinstance(arguments, dict):
            raise ValueError("launch: 'arguments' must be an object")
        if "cflags" in arguments:
            raise ValueError(
                "launch: 'cflags' is not supported: the native link plan decides the compile and link "
                "flags (declare native settings in btrc.toml)"
            )

        program = cls._required_string(arguments, "program")
        requested_cwd = cls._optional_string(arguments, "cwd")
        if current_directory is None:
            current_directory = os.getcwd()
        runtime_cwd = cls._absolute_path(requested_cwd or current_directory)
        if not os.path.isabs(os.path.expanduser(program)):
            program = os.path.join(runtime_cwd, program)
        program = cls._absolute_path(program)
        if requested_cwd is None:
            runtime_cwd = os.path.dirname(program)

        compiler_key = cls._one_of(arguments, "compiler", "btrcpy")
        compiler_cwd = cls._optional_string(arguments, f"{compiler_key}Cwd")
        compiler_cwd = cls._absolute_path(compiler_cwd or runtime_cwd)
        python = python_executable or sys.executable
        compiler = arguments.get(compiler_key)
        if compiler is None:
            self_hosted = command_lookup(SELF_HOSTED_COMPILER)
            compiler = [self_hosted] if self_hosted else [python, "-m", REFERENCE_COMPILER_MODULE]
        compiler_command = cls._command_argv(compiler, compiler_key)

        native_plan = arguments.get("nativePlan")
        if native_plan is None:
            interpreter = cls._reference_interpreter(compiler_command)
            packaged = command_lookup(NATIVE_PLAN_COMMAND)
            if interpreter is None and packaged:
                native_plan = [packaged]
            else:
                native_plan = [interpreter or python, "-m", NATIVE_PLAN_MODULE]

        stop_on_entry = arguments.get("stopOnEntry", False)
        if not isinstance(stop_on_entry, bool):
            raise ValueError("launch: 'stopOnEntry' must be a boolean")

        return cls(
            program=program,
            compiler_command=compiler_command,
            native_plan_command=cls._command_argv(native_plan, "nativePlan"),
            compiler_cwd=compiler_cwd,
            runtime_cwd=runtime_cwd,
            argv=cls._string_tuple(arguments.get("args", []), "args"),
            cc=cls._optional_string(arguments, "cc") or "cc",
            stop_on_entry=stop_on_entry,
        )

    @staticmethod
    def _one_of(arguments, name: str, former: str) -> str:
        if name in arguments and former in arguments:
            raise ValueError(f"launch: give '{name}' or its earlier name '{former}', not both")
        return former if former in arguments else name

    @staticmethod
    def _reference_interpreter(compiler: tuple[str, ...]) -> str | None:
        """The Python that runs the reference compiler, when ``compiler`` is that module."""

        if len(compiler) >= 3 and compiler[1:3] == ("-m", REFERENCE_COMPILER_MODULE):
            return compiler[0]
        return None

    @classmethod
    def _required_string(cls, arguments, name) -> str:
        value = cls._optional_string(arguments, name)
        if value is None:
            raise ValueError(f"launch: missing '{name}' (.btrc file)")
        return value

    @staticmethod
    def _optional_string(arguments, name):
        value = arguments.get(name)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"launch: '{name}' must be a non-empty string")
        return value

    @staticmethod
    def _absolute_path(path) -> str:
        return os.path.abspath(os.path.expanduser(path))

    @classmethod
    def _command_argv(cls, value, name, *, allow_empty=False) -> tuple[str, ...]:
        if isinstance(value, str):
            try:
                value = shlex.split(value)
            except ValueError as error:
                raise ValueError(f"launch: invalid '{name}' command: {error}") from error
        result = cls._string_tuple(value, name)
        if not result and not allow_empty:
            raise ValueError(f"launch: '{name}' command cannot be empty")
        if any(not item for item in result):
            raise ValueError(f"launch: '{name}' command must contain only non-empty strings")
        return result

    @staticmethod
    def _string_tuple(value, name) -> tuple[str, ...]:
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"launch: '{name}' must be a list of strings")
        return tuple(value)


class BuildError(RuntimeError):
    pass


@dataclass
class BuildArtifact:
    """One debug executable and the directory that owns its generated files."""

    executable: str
    directory: str
    _temporary_directory: tempfile.TemporaryDirectory | None = field(default=None, repr=False)

    def cleanup(self) -> None:
        """Remove owned temporary files; caller-provided output dirs are kept."""
        if self._temporary_directory is None:
            return
        self._temporary_directory.cleanup()
        self._temporary_directory = None


class ProgramBuilder:
    """Own the toolchain and process lifecycle for debug builds."""

    DEFAULT_BUILD_TIMEOUT_SECONDS = 300
    DEFAULT_TERMINATION_TIMEOUT_SECONDS = 2

    def __init__(
        self,
        compiler_command,
        *,
        native_plan_command,
        c_compiler="cc",
        output_directory=None,
        cwd=None,
        build_timeout_seconds=DEFAULT_BUILD_TIMEOUT_SECONDS,
        termination_timeout_seconds=DEFAULT_TERMINATION_TIMEOUT_SECONDS,
        process_factory=subprocess.Popen,
        command_runner=subprocess.run,
        temporary_directory_factory=tempfile.TemporaryDirectory,
        process_group_killer=None,
        platform_name=os.name,
    ):
        self.compiler_command = self._command_tuple(compiler_command, "compiler_command")
        self.native_plan_command = self._command_tuple(native_plan_command, "native_plan_command")
        self.c_compiler = self._required_string(c_compiler, "c_compiler")
        self.output_directory = self._absolute_path(output_directory) if output_directory is not None else None
        self.cwd = self._absolute_path(cwd) if cwd is not None else None
        self.build_timeout_seconds = self._positive_timeout(build_timeout_seconds, "build_timeout_seconds")
        self.termination_timeout_seconds = self._positive_timeout(
            termination_timeout_seconds,
            "termination_timeout_seconds",
        )
        self._process_factory = process_factory
        self._command_runner = command_runner
        self._temporary_directory_factory = temporary_directory_factory
        self._process_group_killer = (
            getattr(os, "killpg", None) if process_group_killer is None else process_group_killer
        )
        self._platform_name = platform_name

    @classmethod
    def for_launch(cls, configuration: LaunchConfig, **options) -> ProgramBuilder:
        return cls(
            configuration.compiler_command,
            native_plan_command=configuration.native_plan_command,
            c_compiler=configuration.cc,
            cwd=configuration.compiler_cwd,
            **options,
        )

    def build(self, program) -> BuildArtifact:
        """Build *program* and return the artifact that owns generated files."""
        program = self._absolute_path(program)
        if not os.path.isfile(program):
            raise BuildError(f"program not found: {program}")

        temporary_directory = None
        artifact = None
        try:
            output_directory = self.output_directory
            if output_directory is None:
                temporary_directory = self._temporary_directory_factory(prefix="btrc-debug-")
                output_directory = temporary_directory.name
            os.makedirs(output_directory, exist_ok=True)

            stem = os.path.splitext(os.path.basename(program))[0]
            c_path = os.path.join(output_directory, stem + ".c")
            plan_path = os.path.join(output_directory, stem + ".plan.json")
            executable_path = os.path.join(output_directory, stem)
            artifact = BuildArtifact(executable_path, output_directory, temporary_directory)

            self._run(
                [
                    *self.compiler_command,
                    program,
                    "--debug",
                    "--no-cache",
                    "--emit-link-plan",
                    plan_path,
                    "-o",
                    c_path,
                ],
                "transpile",
            )
            self._run(
                [
                    *self.native_plan_command,
                    "--plan",
                    plan_path,
                    "--generated-c",
                    c_path,
                    "--output",
                    executable_path,
                    "--cc",
                    self.c_compiler,
                    "--optimization",
                    "0",
                    "--debug-info",
                ],
                "native build",
            )
            return artifact
        except Exception:
            if artifact is not None:
                artifact.cleanup()
            elif temporary_directory is not None:
                temporary_directory.cleanup()
            raise

    def _run(self, command, phase) -> None:
        process = None
        try:
            process = self._process_factory(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                cwd=self.cwd,
                **self._process_group_options(),
            )
            stdout, stderr = process.communicate(timeout=self.build_timeout_seconds)
        except subprocess.TimeoutExpired as error:
            if process is not None:
                self._terminate_process_group(process)
                self._reap_process(process)
            raise BuildError(f"{phase} timed out after {self.build_timeout_seconds} seconds") from error
        except OSError as error:
            if process is not None:
                self._terminate_process_group(process)
                self._reap_process(process)
            raise BuildError(f"{phase} failed: {error}") from error
        if process.returncode != 0:
            output = (stderr or "") + (stdout or "")
            raise BuildError(f"{phase} failed:\n{output.strip()}")

    def _process_group_options(self) -> dict:
        if self._platform_name == "nt":
            return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        return {"start_new_session": True}

    def _terminate_process_group(self, process) -> None:
        if self._platform_name == "nt":
            with suppress(OSError, subprocess.SubprocessError):
                self._command_runner(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=self.termination_timeout_seconds,
                )
        else:
            if self._process_group_killer is not None:
                with suppress(OSError):
                    self._process_group_killer(process.pid, signal.SIGKILL)
        if process.poll() is None:
            with suppress(OSError):
                process.kill()

    def _reap_process(self, process) -> None:
        with suppress(OSError, subprocess.TimeoutExpired):
            process.communicate(timeout=self.termination_timeout_seconds)
            return
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                with suppress(OSError):
                    stream.close()
        with suppress(OSError, subprocess.TimeoutExpired):
            process.wait(timeout=self.termination_timeout_seconds)

    @staticmethod
    def _absolute_path(path) -> str:
        return os.path.abspath(os.path.expanduser(os.fspath(path)))

    @staticmethod
    def _required_string(value, name) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string")
        return value

    @classmethod
    def _command_tuple(cls, value, name, *, allow_empty=False) -> tuple[str, ...]:
        if isinstance(value, str) or not isinstance(value, (list, tuple)):
            raise ValueError(f"{name} must be a sequence of strings")
        if any(not isinstance(item, str) or not item for item in value):
            raise ValueError(f"{name} must contain only non-empty strings")
        result = tuple(value)
        if not result and not allow_empty:
            raise ValueError(f"{name} cannot be empty")
        return result

    @staticmethod
    def _positive_timeout(value, name):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"{name} must be a positive number")
        return value
