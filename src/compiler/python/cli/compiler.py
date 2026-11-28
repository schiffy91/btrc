"""Compiler command, diagnostics, and durable user-facing file I/O."""

from __future__ import annotations

import argparse
import contextlib
import os
import secrets
import stat
import sys
from collections.abc import Sequence
from typing import TextIO

from ..application.compiler import Compiler, CompilerInputIdentity, CompilerOutputPublicationPort
from ..application.modules import ForkedModuleUnitWorkers
from ..application.results import (
    CompilerActionResult,
    CompilerDiagnostic,
    CompilerOptions,
    CompilerOutput,
    CompilerResult,
)
from ..backend.gpu_shaders import GpuShaderEmitters, GpuTargetError
from ..frontend.packages import PackageTarget


class CompilerCommand:
    """Adapt command-line process concerns to the reusable ``Compiler`` API."""

    def __init__(
        self,
        compiler: Compiler,
        *,
        file_io: CompilerFileIO | None = None,
        diagnostics: CompilerDiagnostics | None = None,
        error_return: str | None = None,
    ) -> None:
        self.compiler = compiler
        self._diagnostics = diagnostics or CompilerDiagnostics()
        self._file_io = file_io or CompilerFileIO()
        # The value of BTRC_ERROR_RETURN as the process entry read it.
        self._error_return = error_return

    def argument_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(description="btrc transpiler")
        parser.add_argument("input", nargs="?", help="Input .btrc file")
        parser.add_argument(
            "--stdlib-dir",
            action="store_true",
            help="Print the bundled stdlib directory and exit",
        )
        parser.add_argument(
            "--build-stdlib",
            metavar="DIR",
            help="Compile the stdlib into a linkable archive (btrc_stdlib.h/.c/.manifest) in DIR and exit",
        )
        parser.add_argument(
            "--stdlib",
            metavar="DIR",
            help="Reference a prebuilt stdlib archive in DIR and emit program-only C",
        )
        parser.add_argument(
            "--build-package",
            metavar="PKG_DIR",
            help="Compile the package in PKG_DIR into a linkable archive in -o DIR and exit",
        )
        parser.add_argument(
            "--package-archive",
            action="append",
            default=[],
            metavar="DIR",
            help="Reference a prebuilt package archive in DIR and emit consumer-only C (repeatable)",
        )
        parser.add_argument("-o", "--output", help="Output .c file (default: <input>.c)")
        parser.add_argument(
            "--emit-link-plan",
            metavar="PATH",
            help="Atomically write the canonical native link plan to PATH",
        )
        parser.add_argument(
            "--emit-units",
            metavar="PREFIX",
            help="Split the C into translation units; secondaries are written as PREFIX.unit-<k>.c",
        )
        parser.add_argument(
            "--module-units",
            action="store_true",
            help="With --emit-units, lower and emit one unit per source compilation group",
        )
        parser.add_argument(
            "--jobs",
            type=int,
            metavar="N",
            help="With --module-units, lower groups on N worker processes (1-64; default one per CPU, up to 2)",
        )
        parser.add_argument(
            "--target",
            action="append",
            metavar="OS-ARCH[-ENV]",
            help=f"Compile for one target: {', '.join(Compiler.target_labels())} "
            "(x64 and arm64 are accepted architecture aliases; default: this host)",
        )
        emit_group = parser.add_mutually_exclusive_group()
        emit_group.add_argument("--emit-c", action="store_true", help="Generate C source (default)")
        emit_group.add_argument("--emit-tokens", action="store_true", help="Print token stream")
        emit_group.add_argument("--emit-ast", action="store_true", help="Print AST")
        emit_group.add_argument("--emit-ir", action="store_true", help="Print IR before optimization")
        emit_group.add_argument(
            "--emit-optimized-ir",
            action="store_true",
            help="Print IR after optimization",
        )
        emit_group.add_argument(
            "--emit-error-effects",
            action="store_true",
            help="Print the solved error effects: may-throw functions (T:), interface atoms (I:), R and E",
        )
        emit_group.add_argument(
            "--emit-gpu-ir",
            action="store_true",
            help="Print the canonical GPU IR of the program's entry points and stop",
        )
        parser.add_argument(
            "--gpu-unchecked",
            action="store_true",
            help="Lower no bounds guards in GPU code; out-of-range access is then undefined",
        )
        parser.add_argument(
            "--gpu-target",
            action="append",
            metavar="LIST",
            help="Shader payloads to embed: a comma-separated subset of msl, spirv, ptx and wgsl, "
            "or auto (default: the target platform's backends)",
        )
        parser.add_argument(
            "--gpu-metallib",
            action="store_true",
            help="With msl: embed each MSL payload compiled by xcrun metal and metallib",
        )
        parser.add_argument(
            "--no-stdlib",
            action="store_true",
            help=(
                "Compose no stdlib implicitly: no Core prelude in strict mode, no stdlib auto-composition in "
                "relaxed mode; explicit imports still resolve"
            ),
        )
        parser.add_argument(
            "--freestanding",
            action="store_true",
            help="Route runtime symbols through btrc_rt.h for kernel/embedded targets",
        )
        import_group = parser.add_mutually_exclusive_group()
        import_group.add_argument(
            "--strict-imports",
            dest="strict_imports",
            action="store_true",
            help="Require every file to import the top-level symbols it references (default)",
        )
        import_group.add_argument(
            "--relaxed-imports",
            dest="strict_imports",
            action="store_false",
            help="Allow legacy implicit cross-file visibility and auto-compose the stdlib",
        )
        parser.set_defaults(strict_imports=True)
        parser.add_argument(
            "--stdlib-strict",
            action="store_true",
            help="Check all imported stdlib bodies, including unused functions and methods",
        )
        parser.add_argument("--debug", action="store_true", help="Emit #line directives for source debugging")
        parser.add_argument("--no-cache", action="store_true", help="Disable on-disk compilation caches")
        parser.add_argument(
            "--no-dce",
            action="store_true",
            help="Disable dead-code elimination for byte-identical output",
        )
        parser.add_argument(
            "--profile",
            action="store_true",
            default=bool(os.environ.get("BTRC_TIMING")),
            help="Print a per-phase timing breakdown (also enabled by BTRC_TIMING=1)",
        )
        parser.add_argument(
            "--fetch",
            action="store_true",
            help="Re-resolve package dependencies and rewrite btrc.lock",
        )
        return parser

    @staticmethod
    def _configure_process() -> None:
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                with contextlib.suppress(ValueError, OSError):
                    reconfigure(encoding="utf-8")
        sys.setrecursionlimit(40000)

    @staticmethod
    def _requested_output(args) -> CompilerOutput:
        if args.emit_tokens:
            return CompilerOutput.TOKENS
        if args.emit_ast:
            return CompilerOutput.AST
        if args.emit_ir:
            return CompilerOutput.IR
        if args.emit_optimized_ir:
            return CompilerOutput.OPTIMIZED_IR
        if args.emit_error_effects:
            return CompilerOutput.ERROR_EFFECTS
        if args.emit_gpu_ir:
            return CompilerOutput.GPU_IR
        return CompilerOutput.C

    @staticmethod
    def _emit_result_diagnostics(
        result: CompilerResult,
        printer: DiagnosticPrinter,
    ) -> bool:
        has_errors = False
        for diagnostic in result.diagnostics:
            printer.emit(
                diagnostic.message,
                diagnostic.line,
                diagnostic.col,
                severity=diagnostic.severity,
                diag_file=diagnostic.file,
            )
            has_errors = has_errors or diagnostic.severity == "error"
        return has_errors

    def _emit_failure(
        self,
        result: CompilerResult,
        printer: DiagnosticPrinter,
    ) -> None:
        failure = result.failure
        if failure is None:
            return
        if failure.diagnostics:
            for diagnostic in failure.diagnostics:
                printer.emit(
                    diagnostic.message,
                    diagnostic.line,
                    diagnostic.col,
                    severity=diagnostic.severity,
                    diag_file=diagnostic.file,
                    local=diagnostic.local,
                )
        else:
            print(f"error: {failure.message}", file=self._diagnostics.stderr)
        raise SystemExit(1)

    def _complete_action(self, result: CompilerActionResult) -> None:
        if result.failure is not None:
            for diagnostic in result.failure.diagnostics:
                print(f"{diagnostic.severity}: {diagnostic.message}", file=self._diagnostics.stderr)
            if not result.failure.diagnostics:
                print(f"error: {result.failure.message}", file=self._diagnostics.stderr)
            raise SystemExit(1)
        if result.message:
            print(result.message)

    def _selected_error_return(self, *, module_units: bool = False, archives: bool = False) -> bool:
        """Whether BTRC_ERROR_RETURN selects error-return exception lowering for this compile.

        The switch exists while the compiler carries two lowerings
        (docs/design/error-return-exceptions.md, sections 4.8 and 7.2); unset,
        empty and 0 keep the setjmp one. A module-unit program and a
        precompiled archive would link units of both lowerings against one
        runtime, so each is refused until it is lowered under the switch too.
        """

        setting = self._error_return or "0"
        if setting not in ("0", "1"):
            print("error: BTRC_ERROR_RETURN must be 0 or 1", file=self._diagnostics.stderr)
            raise SystemExit(1)
        if setting == "1" and module_units:
            print(f"error: {Compiler.ERROR_RETURN_MODULE_UNITS}", file=self._diagnostics.stderr)
            raise SystemExit(1)
        if setting == "1" and archives:
            print(f"error: {Compiler.ERROR_RETURN_ARCHIVES}", file=self._diagnostics.stderr)
            raise SystemExit(1)
        return setting == "1"

    def _selected_target(self, requested: list[str] | None) -> str:
        """The canonical target label, checked after arguments and before any input is read."""

        if requested is not None and len(requested) > 1:
            print("error: --target may be specified only once", file=self._diagnostics.stderr)
            raise SystemExit(1)
        selected = Compiler.select_target(requested[0] if requested else None)
        if not isinstance(selected, str):
            print(f"error: {selected.message}", file=self._diagnostics.stderr)
            raise SystemExit(1)
        return selected

    def _selected_gpu_target(self, requested: list[str] | None, target: str, freestanding: bool, metallib: bool) -> str:
        """The --gpu-target value, checked against the payload targets before any input is read."""
        if requested is not None and len(requested) > 1:
            print("error: --gpu-target may be specified only once", file=self._diagnostics.stderr)
            raise SystemExit(1)
        selected = requested[0] if requested else GpuShaderEmitters.AUTO
        platform = None if freestanding else PackageTarget.parse(target).operating_system
        try:
            GpuShaderEmitters.selection(selected, platform, metallib)
        except GpuTargetError as error:
            print(f"error: {error}", file=self._diagnostics.stderr)
            raise SystemExit(1) from None
        return selected

    def run(self, argv: Sequence[str] | None = None) -> int:
        self._configure_process()
        parser = self.argument_parser()
        args = parser.parse_args(argv)

        if args.stdlib_dir:
            print(self.compiler.stdlib_directory)
            return 0
        if args.build_stdlib is not None:
            if not self.compiler.stdlib_archive_available:
                parser.error("--build-stdlib requires a configured stdlib archive repository")
            target = self._selected_target(args.target)
            self._selected_error_return(archives=True)
            self._complete_action(self.compiler.build_stdlib_archive(args.build_stdlib, target))
            return 0
        if args.build_package is not None:
            if not self.compiler.package_archive_available:
                parser.error("--build-package requires a configured package archive repository")
            if not args.output:
                parser.error("--build-package requires -o/--output DIR")
            target = self._selected_target(args.target)
            self._selected_error_return(archives=True)
            self._complete_action(self.compiler.build_package_archive(args.build_package, args.output, target))
            return 0
        if not args.input:
            parser.error("the following arguments are required: input")
        if args.module_units and args.emit_units is None:
            parser.error("--module-units requires --emit-units")
        if args.jobs is not None and not args.module_units:
            parser.error("--jobs requires --module-units")
        if args.jobs is not None and not 1 <= args.jobs <= 64:
            parser.error("--jobs requires a worker count from 1 to 64")
        target = self._selected_target(args.target)
        error_return = self._selected_error_return(
            module_units=args.module_units, archives=args.stdlib is not None or bool(args.package_archive)
        )
        gpu_target = self._selected_gpu_target(args.gpu_target, target, args.freestanding, args.gpu_metallib)

        output = self._requested_output(args)
        out_path = None if output is not CompilerOutput.C else self._file_io.output_path(args.input, args.output)
        input_source = self._file_io.read_input(args.input)
        options = CompilerOptions(
            output=output,
            include_stdlib=not args.no_stdlib,
            strict_imports=args.strict_imports,
            stdlib_strict=args.stdlib_strict,
            use_ast_cache=not args.no_cache and not args.debug,
            use_cache=not args.no_cache,
            map_stdlib_positions=True,
            debug=args.debug,
            freestanding=args.freestanding,
            dce=not args.no_dce,
            profile=args.profile,
            refresh_packages=args.fetch,
            stdlib_archive=args.stdlib,
            package_archives=tuple(args.package_archive or ()),
            generated_c_path=out_path,
            units_prefix=args.emit_units,
            module_units=args.module_units,
            module_jobs=args.jobs or ForkedModuleUnitWorkers.suggested_count(),
            target=target,
            error_return=error_return,
            gpu_unchecked=args.gpu_unchecked,
            gpu_target=gpu_target,
            gpu_metallib=args.gpu_metallib,
        )

        result = self.compiler.compile(input_source, args.input, options)

        printer = self._diagnostics.printer(
            result,
            args.input,
            input_source,
        )
        self._emit_failure(result, printer)

        output_paths = []
        if out_path is not None:
            output_paths.append(out_path)
            output_paths.extend(f"{args.emit_units}.{name}.c" for name in result.unit_names)
            if args.freestanding:
                output_paths.append(os.path.join(os.path.dirname(out_path) or ".", "btrc_rt.h"))
        if args.emit_link_plan:
            output_paths.append(args.emit_link_plan)
        prepared = self._file_io.prepare_output_paths(
            output_paths, (args.input, *result.input_paths), identities=result.input_identities
        )

        if args.emit_link_plan and output is not CompilerOutput.C:
            self._file_io.write_outputs(
                ((args.emit_link_plan, result.native_plan.canonical_json()),), prepared=prepared
            )

        if output is CompilerOutput.TOKENS:
            for token in result.tokens:
                print(token)
            return 0
        if output is CompilerOutput.AST:
            for line in result.ast_dump_lines():
                print(line)
            return 0
        if self._emit_result_diagnostics(result, printer):
            raise SystemExit(1)
        if output in (CompilerOutput.IR, CompilerOutput.OPTIMIZED_IR):
            self._diagnostics.dump_ir(result)
            return 0
        if output is CompilerOutput.ERROR_EFFECTS:
            for line in result.error_effect_lines():
                print(line, file=self._diagnostics.stdout)
            return 0
        if output is CompilerOutput.GPU_IR:
            for line in result.gpu_ir_dump_lines():
                print(line, file=self._diagnostics.stdout)
            return 0

        if result.c_source is None or out_path is None:
            raise AssertionError("successful C compilation omitted its output")
        if args.profile:
            self._diagnostics.print_profile(
                dict(result.profile),
                result.source_length,
                result.worker_profiles,
            )
        outputs = [(out_path, result.c_source)]
        roles = ["primary", *("secondary" for _ in result.c_units)]
        outputs.extend(
            (f"{args.emit_units}.{name}.c", unit) for name, unit in zip(result.unit_names, result.c_units, strict=True)
        )
        if args.emit_link_plan:
            outputs.append((args.emit_link_plan, result.native_plan.canonical_json()))
            roles.append("link-plan")
        self._file_io.write_outputs(outputs, prepared=prepared, roles=roles)

        if args.freestanding:
            rt_path = os.path.join(os.path.dirname(out_path) or ".", "btrc_rt.h")
            if self._file_io.write_output_if_missing(
                rt_path,
                self.compiler.freestanding_header,
                prepared=prepared,
            ):
                print(f"Wrote freestanding runtime seam → {rt_path}")

        cached = " (cached)" if result.cache_hit else ""
        print(f"Transpiled {args.input} → {out_path}{cached}")
        return 0


class PreparedCompilerOutputs:
    """Freeze validated output resolution and protect captured source identities."""

    def __init__(
        self,
        file_io: CompilerFileIO,
        outputs: Sequence[str],
        inputs: Sequence[str],
        identities: Sequence[CompilerInputIdentity] = (),
    ) -> None:
        self._file_io = file_io
        self._read_identities = tuple(identities)
        self._inputs = tuple(inputs)
        self._protected = tuple(file_io._path_identity(path) for path in inputs)
        self.targets = {path: os.path.realpath(path) for path in outputs}
        # Joining preserves symlink/../ traversal; abspath would normalize it
        # before resolving the symlink and could select a different directory.
        self._requested = {path: os.path.join(os.getcwd(), path) for path in outputs}
        self._parents = {
            os.path.dirname(target): self._directory_identity(os.path.dirname(target))
            for target in self.targets.values()
        }
        self.validate(tuple(self.targets[path] for path in outputs))

    def _directory_identity(self, path: str) -> tuple[int, int] | None:
        try:
            metadata = os.stat(path)
        except OSError:
            return None
        return metadata.st_dev, metadata.st_ino

    def validate(self, destinations: Sequence[str]) -> None:
        for identity in self._read_identities:
            identity.validate()
        for path in self._requested:
            self.validate_resolution(path)
        protected = (*self._protected, *(self._file_io._path_identity(path) for path in self._inputs))
        paths = {path for path, _identity in protected}
        files = {identity for _path, identity in protected if identity is not None}
        for destination in destinations:
            canonical, identity = self._file_io._path_identity(destination)
            if canonical in paths or (identity is not None and identity in files):
                raise ValueError(f"output path {destination!r} refers to the same file as a source or another output")
            paths.add(canonical)
            if identity is not None:
                files.add(identity)

    def validate_resolution(self, path: str) -> None:
        if os.path.realpath(self._requested[path]) != self.targets[path]:
            raise ValueError(f"output path changed after validation: {path}")
        parent = os.path.dirname(self.targets[path])
        if os.path.realpath(parent) != parent or self._directory_identity(parent) != self._parents[parent]:
            raise ValueError(f"output directory changed after validation: {parent}")

    def validate_publication(self, destinations: Sequence[str], written: Sequence[str]) -> None:
        # A separately preserved output (currently the create-if-absent seam)
        # is still reserved by this invocation. Recovery or retirement cannot
        # delete it just because an earlier generation owned that same path.
        writing = set(written)
        reserved = tuple(target for path, target in self.targets.items() if path not in writing)
        self.validate((*destinations, *reserved))


class CompilerFileIO:
    """Own source reads and transactional artifact writes for one CLI.

    The entry-point read imposes no size ceiling of its own: the file is read to
    end of file and only real filesystem, allocation, and encoding failures are
    reported.
    """

    def __init__(self, *, publication: CompilerOutputPublicationPort | None = None) -> None:
        self._publication = publication
        self._input_identity: CompilerInputIdentity | None = None

    def prepare_output_paths(
        self, outputs: Sequence[str], inputs: Sequence[str], *, identities: Sequence[CompilerInputIdentity] = ()
    ) -> PreparedCompilerOutputs:
        captured = tuple(identities)
        if self._input_identity is not None:
            captured = (self._input_identity, *captured)
        try:
            return PreparedCompilerOutputs(self, outputs, inputs, captured)
        except (OSError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            raise SystemExit(1) from error

    def read_input(self, path: str) -> str:
        self._input_identity = None
        try:
            loaded = Compiler.read_source(path)
        except OSError as error:
            print(f"error: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        self._input_identity = loaded.identity
        return loaded.text

    def output_path(self, input_path: str, requested_path: str | None) -> str:
        """Return the requested/default output path, rejecting source aliases."""

        path = requested_path if requested_path is not None else os.path.splitext(input_path)[0] + ".c"
        self.validate_output_paths((path,), (input_path,))
        return path

    def _path_identity(self, path: str) -> tuple[str, tuple[int, int] | None]:
        canonical = os.path.normcase(os.path.realpath(path))
        try:
            metadata = os.stat(path)
        except OSError:
            return canonical, None
        return canonical, (metadata.st_dev, metadata.st_ino) if stat.S_ISREG(metadata.st_mode) else None

    def validate_output_paths(self, outputs: Sequence[str], inputs: Sequence[str]) -> None:
        """Reject whole-generation/source aliases before publishing any output."""
        paths: set[str] = set()
        files: set[tuple[int, int]] = set()
        for path in set(inputs):
            canonical, identity = self._path_identity(path)
            paths.add(canonical)
            if identity is not None:
                files.add(identity)
        for path in outputs:
            canonical, identity = self._path_identity(path)
            if canonical in paths or (identity is not None and identity in files):
                print(
                    f"error: output path {path!r} refers to the same file as a source or another output",
                    file=sys.stderr,
                )
                raise SystemExit(1)
            paths.add(canonical)
            if identity is not None:
                files.add(identity)

    def _stage_output(self, target: str, content: str) -> str:
        """Durably write content to a same-directory, umask-respecting temp file."""

        directory = os.path.dirname(target) or "."
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = -1
        temporary_path = ""
        try:
            for _attempt in range(128):
                temporary_path = os.path.join(
                    directory,
                    f".btrc-output-{secrets.token_hex(12)}",
                )
                try:
                    descriptor = os.open(temporary_path, flags, 0o666)
                    break
                except FileExistsError:
                    continue
            else:
                raise FileExistsError("could not allocate a unique temporary output file")
            fchmod = getattr(os, "fchmod", None)
            if fchmod is not None:
                with contextlib.suppress(OSError):
                    fchmod(descriptor, stat.S_IMODE(os.stat(target).st_mode))
            output_file = os.fdopen(
                descriptor,
                "w",
                encoding="utf-8",
                newline="\n",
            )
            descriptor = -1
            with output_file:
                output_file.write(content)
                output_file.flush()
                os.fsync(output_file.fileno())
            return temporary_path
        except BaseException:
            if descriptor >= 0:
                with contextlib.suppress(OSError):
                    os.close(descriptor)
            if temporary_path:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(temporary_path)
            raise

    def _regular_output(self, path: str) -> bool:
        try:
            return stat.S_ISREG(os.stat(path).st_mode)
        except FileNotFoundError:
            return True

    def write_output(self, path: str, content: str) -> None:
        """Write deterministic UTF-8/LF output, atomically replacing files."""

        self.write_outputs(((path, content),))

    def write_outputs(
        self,
        outputs: Sequence[tuple[str, str]],
        *,
        prepared: PreparedCompilerOutputs | None = None,
        roles: Sequence[str] | None = None,
    ) -> None:
        """Stage every regular payload before publishing destinations in order.

        Staging failures leave all prior outputs intact. Configured regular
        compiler outputs use generation publication. Unconfigured writes and
        requests containing devices retain per-file publication semantics.
        """

        staged: list[tuple[str, str, str | None, str]] = []
        path = outputs[0][0] if outputs else ""
        try:
            prepared = prepared or PreparedCompilerOutputs(self, tuple(path for path, _content in outputs), ())
            prepared.validate(tuple(prepared.targets.values()))
            if (
                self._publication is not None
                and roles is not None
                and all(self._regular_output(prepared.targets[path]) for path, _content in outputs)
            ):
                if len(roles) != len(outputs):
                    raise ValueError("compiler output roles do not match requested files")
                if self._publication.retain_unchanged(
                    tuple(
                        (prepared.targets[path], content, role)
                        for (path, content), role in zip(outputs, roles, strict=True)
                    ),
                    validate=lambda destinations: prepared.validate_publication(
                        destinations, tuple(path for path, _content in outputs)
                    ),
                ):
                    return
            for path, content in outputs:
                prepared.validate_resolution(path)
                target = prepared.targets[path]
                try:
                    target_mode = os.stat(target).st_mode
                except FileNotFoundError:
                    target_mode = None
                if target_mode is not None and stat.S_ISDIR(target_mode):
                    raise IsADirectoryError(f"output destination is a directory: {target}")
                temporary = (
                    self._stage_output(target, content) if target_mode is None or stat.S_ISREG(target_mode) else None
                )
                staged.append((path, target, temporary, content))
            if (
                self._publication is not None
                and roles is not None
                and all(temporary is not None for _, _, temporary, _ in staged)
            ):
                if len(roles) != len(staged):
                    raise ValueError("compiler output roles do not match staged files")
                self._publication.publish_staged(
                    tuple(
                        (temporary, target, role) for (_, target, temporary, _), role in zip(staged, roles, strict=True)
                    ),
                    validate=lambda destinations: prepared.validate_publication(
                        destinations, tuple(path for path, _content in outputs)
                    ),
                )
                return
            for path, target, temporary, content in staged:  # noqa: B007 - path identifies publication failures below
                prepared.validate(tuple(prepared.targets.values()))
                if temporary is None:
                    with open(target, "w", encoding="utf-8", newline="\n") as output_file:
                        output_file.write(content)
                        output_file.flush()
                else:
                    os.replace(temporary, target)
                    self._sync_parent(target)
        except (OSError, UnicodeError, ValueError) as error:
            print(
                f"error: cannot write output file {path!r}: {error}",
                file=sys.stderr,
            )
            raise SystemExit(1) from error
        finally:
            for _path, _target, temporary, _content in staged:
                if temporary is not None:
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(temporary)

    def write_output_if_missing(
        self,
        path: str,
        content: str,
        *,
        prepared: PreparedCompilerOutputs | None = None,
    ) -> bool:
        """Atomically create output without clobbering a concurrent user file."""

        temporary_path = None
        published = False
        try:
            if prepared is not None:
                prepared.validate(tuple(prepared.targets.values()))
            # Keep create-if-absent on the requested directory entry: an
            # existing symlink is an existing seam, not permission to follow it.
            target = os.path.join(os.path.realpath(os.path.dirname(path) or "."), os.path.basename(path))
            temporary_path = self._stage_output(target, content)
            if prepared is not None:
                prepared.validate(tuple(prepared.targets.values()))
            if os.name == "nt":
                os.rename(temporary_path, target)
            else:
                os.link(temporary_path, target)
            published = True
        except FileExistsError:
            return False
        except (OSError, UnicodeError, ValueError) as error:
            print(
                f"error: cannot write output file {path!r}: {error}",
                file=sys.stderr,
            )
            raise SystemExit(1) from error
        finally:
            if temporary_path is not None:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(temporary_path)
        if published:
            self._sync_parent(path)
        return True

    @staticmethod
    def _sync_parent(path: str) -> None:
        directory = os.path.dirname(os.path.abspath(path))
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            descriptor = os.open(directory, flags)
        except OSError:
            return
        try:
            with contextlib.suppress(OSError):
                os.fsync(descriptor)
        finally:
            with contextlib.suppress(OSError):
                os.close(descriptor)


class CompilerDiagnostics:
    """Own process diagnostic formatting, reporting, and debug dumps."""

    def __init__(
        self,
        *,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
    ) -> None:
        self._stdout = stdout
        self._stderr = stderr

    @property
    def stdout(self) -> TextIO:
        return self._stdout or sys.stdout

    @property
    def stderr(self) -> TextIO:
        return self._stderr or sys.stderr

    def format_error(
        self,
        source: str,
        filename: str,
        message: str,
        line: int,
        col: int,
    ) -> str:
        """Format an error with source context and a caret."""
        lines = source.split("\n")
        if line < 1 or line > len(lines):
            return f"error: {message}\n --> {filename}:{line}:{col}"
        source_line = lines[line - 1]
        width = len(str(line))
        pad = " " * width
        caret = " " * max(col - 1, 0) + "^"
        return (
            f"error: {message}\n {pad}--> {filename}:{line}:{col}\n {pad} |\n {line} | {source_line}\n {pad} | {caret}"
        )

    def printer(
        self,
        result: CompilerResult,
        input_path: str,
        input_source: str,
    ) -> DiagnosticPrinter:
        return DiagnosticPrinter(
            self,
            result,
            input_path,
            input_source,
        )

    def print_profile(self, profile: dict[str, float], source_len: int, worker_profiles: Sequence[str] = ()) -> None:
        """Print a per-phase timing breakdown, with a one-line form shaped like btrcc's.

        Each forked module-unit worker's report follows the owner's line on a
        line of its own, whose prefix keeps it out of the owner's phase sums.
        """
        total = sum(profile.values()) or 1e-9
        marks = " ".join(f"{label}={int(seconds * 1_000_000)}us" for label, seconds in profile.items())
        print(f"btrcpy timing: {marks}", file=self.stderr)
        for index, report in enumerate(worker_profiles):
            print(f"btrcpy worker timing: worker={index} {report}", file=self.stderr)
        print("--- btrc profile ---", file=self.stderr)
        for label, seconds in profile.items():
            pct = 100.0 * seconds / total
            print(
                f"  {label:<18} {seconds * 1000:8.2f} ms  {pct:5.1f}%",
                file=self.stderr,
            )
        print(
            f"  {'total':<18} {total * 1000:8.2f} ms  ({source_len} chars resolved)",
            file=self.stderr,
        )

    def dump_ir(self, result: CompilerResult) -> None:
        """Print a canonical IR dump for debugging."""
        for line in result.ir_dump_lines():
            print(line, file=self.stdout)


class DiagnosticPrinter:
    """Render diagnostics at native per-file positions."""

    def __init__(
        self,
        diagnostics: CompilerDiagnostics,
        result: CompilerResult,
        input_path: str,
        input_source: str,
    ) -> None:
        self.diagnostics = diagnostics
        self.result = result
        self.input_path = input_path
        self._sources = {os.path.abspath(input_path): input_source}

    def _source_for(self, path: str) -> str:
        key = os.path.abspath(path)
        if key not in self._sources:
            try:
                with open(key) as source_file:
                    self._sources[key] = source_file.read()
            except OSError:
                self._sources[key] = ""
        return self._sources[key]

    def emit(
        self,
        message: str,
        line: int,
        col: int,
        *,
        severity: str = "error",
        diag_file: str | None = None,
        local: bool = False,
    ) -> None:
        loc = self.result.map_diagnostic(CompilerDiagnostic(message, line, col, severity, diag_file, local))
        if loc is None:
            display, native_line, source = (
                os.path.basename(self.input_path),
                line,
                "",
            )
        else:
            path, native_line = loc
            source = self._source_for(path)
            display = (
                self.input_path if os.path.abspath(path) == os.path.abspath(self.input_path) else os.path.normpath(path)
            )
        rendered = self.diagnostics.format_error(
            source,
            display,
            message,
            native_line,
            col,
        )
        if severity != "error":
            rendered = rendered.replace("error:", f"{severity}:", 1)
        print(rendered, file=self.diagnostics.stderr)


__all__ = ("CompilerCommand", "CompilerDiagnostics", "CompilerFileIO")
