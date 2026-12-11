"""Immutable request and result models shared by compiler pipeline stages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

from src.compiler.python.syntax.ast.generated import Program

from ..analyzer.program import AnalyzedProgram
from ..frontend.packages import NativeLinkPlan
from ..frontend.sources import ResolvedSource, SourceDependencyGraph, SourceReadIdentity
from ..ir.nodes import IRCanonicalRenderer, IRGpuModule, IRGpuModuleRenderer, IRModule
from ..syntax.ast.codec import AstCanonicalRenderer
from ..syntax.tokens import Token


class CompilerOutput(Enum):
    """The pipeline stage whose representation a caller requested."""

    C = "c"
    TOKENS = "tokens"
    AST = "ast"
    IR = "ir"
    OPTIMIZED_IR = "optimized-ir"
    ERROR_EFFECTS = "error-effects"
    # The canonical dump of the optimized module's IRGpuModule alone.
    GPU_IR = "gpu-ir"


class CompilerFailureKind(Enum):
    """Stable application-level classification of expected compiler failures."""

    SYNTAX = "syntax"
    FRONTEND = "frontend"
    PACKAGE = "package"
    ANALYSIS = "analysis"
    CODEGEN = "codegen"
    ARCHIVE = "archive"
    INPUT = "input"


@dataclass(frozen=True)
class CompilerDiagnostic:
    """One user-facing diagnostic independent of stage implementation types."""

    message: str
    line: int = 0
    col: int = 0
    severity: str = "error"
    file: str | None = None
    # A file-local position in ``file`` itself (conditioning and the #if
    # program checks), never a parse-space line.
    local: bool = False


@dataclass(frozen=True)
class CompilerFailure:
    """Expected application failure exposed without leaking an internal exception."""

    kind: CompilerFailureKind
    message: str
    diagnostics: tuple[CompilerDiagnostic, ...] = ()


@dataclass(frozen=True)
class CompilerActionResult:
    """Outcome of a non-compilation compiler application workflow."""

    message: str = ""
    values: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    failure: CompilerFailure | None = None

    @property
    def successful(self) -> bool:
        return self.failure is None

    @classmethod
    def completed(cls, message: str, **values: str) -> CompilerActionResult:
        return cls(message=message, values=MappingProxyType(dict(values)))


@dataclass(frozen=True)
class CompilerOptions:
    """One explicit, reusable compiler invocation configuration."""

    output: CompilerOutput = CompilerOutput.C
    include_stdlib: bool = True
    strict_imports: bool = True
    # Validate all imported stdlib bodies, including callables the program does not use.
    stdlib_strict: bool = False
    # Report every reached @ui(blocking) escape hatch in non-stdlib code.
    report_ui_escapes: bool = False
    # Warn or error on unmarked blocking public package APIs and direct blocking-syscall wrappers.
    warn_unmarked_blocking: bool = False
    error_unmarked_blocking: bool = False
    # Downgrade strict nullable access/store errors back to legacy warnings.
    warn_nullable: bool = False
    # Validate Stage 5 optimization soundness (reachability, error-effect Horn clauses, ARC monotonicity).
    verify_opt: bool = False
    use_ast_cache: bool = True
    use_cache: bool = True
    map_stdlib_positions: bool = False
    debug: bool = False
    freestanding: bool = False
    dce: bool = True
    profile: bool = False
    refresh_packages: bool = False
    stdlib_archive: str | None = None
    package_archives: tuple[str, ...] = ()
    generated_c_path: str | None = None
    target: str | None = None
    # Split the emitted C into units written as <prefix>.unit-<k>.c; None means one unit.
    units_prefix: str | None = None
    # With units_prefix: lower and emit one unit per compilation group.
    module_units: bool = False
    # Worker processes: module units lower on them, and a one-unit compile
    # runs its read-only per-function analyses on them. One keeps the compile
    # in this process, which is what an embedding host with threads needs. For
    # module units the CLI, a process of its own, asks for one per online CPU,
    # at most four, as btrcc does; a one-unit compile forks only on --jobs.
    module_jobs: int = 1
    # --gpu-unchecked: Stage 4 lowers no bounds guards in GPU code (section 2.9).
    gpu_unchecked: bool = False
    # --gpu-target and --gpu-metallib: the shader payloads Stage 6 embeds (section 4.2).
    gpu_target: str = "auto"
    gpu_metallib: bool = False

    @property
    def parses_program(self) -> bool:
        return self.output is not CompilerOutput.TOKENS

    @property
    def cacheable(self) -> bool:
        return (
            self.use_cache
            and self.output is CompilerOutput.C
            and self.stdlib_archive is None
            and not self.package_archives
            and not self.freestanding
            and not self.report_ui_escapes
            and not self.warn_unmarked_blocking
            and not self.error_unmarked_blocking
            and not self.warn_nullable
            and not self.verify_opt
        )


@dataclass(frozen=True)
class FrontendResult:
    """Successful compilation through semantic analysis."""

    source: str
    user_source: str
    stdlib_source: str
    tokens: tuple[Token, ...]
    program: Program
    analyzed: AnalyzedProgram
    source_bundle: ResolvedSource
    user_program: Program | None = None
    provenance: tuple[str, ...] = ()
    source_positions: tuple[tuple[str, int], ...] = ()
    graph: SourceDependencyGraph = field(default_factory=SourceDependencyGraph)


@dataclass(frozen=True)
class CompilerResult:
    """Observable state produced by one application-level compile request."""

    options: CompilerOptions
    source_bundle: ResolvedSource | None
    tokens: tuple[Token, ...] = ()
    program: Program | None = None
    analyzed: AnalyzedProgram | None = None
    ir_module: IRModule | None = None
    c_source: str | None = None
    # Secondary translation units in order; empty for a single-unit program.
    c_units: tuple[str, ...] = ()
    # Each secondary unit is written as <units prefix>.<name>.c. Line-packed
    # units are numbered; module units are named for their compilation group.
    c_unit_names: tuple[str, ...] = ()
    # Module units: the compilation groups lowered by this compile and those
    # whose finished units were reused unchanged.
    module_units_lowered: tuple[str, ...] = ()
    module_units_reused: tuple[str, ...] = ()
    native_plan: NativeLinkPlan = field(default_factory=NativeLinkPlan.empty)
    failure: CompilerFailure | None = None
    diagnostics: tuple[CompilerDiagnostic, ...] = ()
    split_source_spaces: bool = False
    cache_hit: bool = False
    profile: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    # Under profiling, each forked module-unit worker's timing report, in
    # worker order; empty when no worker was forked.
    worker_profiles: tuple[str, ...] = ()

    @property
    def unit_names(self) -> tuple[str, ...]:
        """Output names of the secondary units, numbered unless named."""
        if self.c_unit_names:
            return self.c_unit_names
        return NativeLinkPlan.numbered_unit_names(len(self.c_units))

    @property
    def successful(self) -> bool:
        return self.failure is None and not any(diagnostic.severity == "error" for diagnostic in self.diagnostics)

    @property
    def source_length(self) -> int:
        return len(self.source_bundle.source) if self.source_bundle is not None else 0

    @property
    def input_identities(self) -> tuple[SourceReadIdentity, ...]:
        return self.source_bundle.input_identities if self.source_bundle is not None else ()

    @property
    def input_paths(self) -> tuple[str, ...]:
        """Expose resolved source/package inputs for output-path protection."""
        paths = set(self.native_plan.input_paths())
        if self.source_bundle is not None:
            paths.update(self.source_bundle.graph.source_paths())
            paths.update(path for path, _line in self.source_bundle.source_positions)
            paths.add(self.source_bundle.root_source_path)
        return tuple(sorted(path for path in paths if path))

    def map_diagnostic(self, diagnostic: CompilerDiagnostic) -> tuple[str, int] | None:
        if diagnostic.local and diagnostic.file:
            return diagnostic.file, diagnostic.line
        if self.source_bundle is None:
            return (diagnostic.file, diagnostic.line) if diagnostic.file else None
        return self.source_bundle.map_diag_line(
            diagnostic.line,
            diag_file=diagnostic.file,
            split_spaces=self.split_source_spaces,
        )

    def ast_dump_lines(self) -> tuple[str, ...]:
        return tuple(AstCanonicalRenderer().render(self.program).splitlines())

    def ir_dump_lines(self) -> tuple[str, ...]:
        module = self.ir_module
        if module is None:
            return ()
        return tuple(IRCanonicalRenderer().render(module).splitlines())

    def error_effect_lines(self) -> tuple[str, ...]:
        """What --emit-error-effects prints: Stage 5's true effect atoms, sorted bytewise."""

        module = self.ir_module
        if module is None or module.error_effects is None:
            return ()
        return module.error_effects

    def gpu_ir_dump_lines(self) -> tuple[str, ...]:
        """The canonical dump of the module's GPU entry points: just the heading when it has none."""
        module = self.ir_module
        if module is None:
            return ()
        return tuple(IRGpuModuleRenderer.lines(module.gpu_module or IRGpuModule()))

    @classmethod
    def profile_snapshot(cls, profile: dict[str, float] | None) -> Mapping[str, float]:
        return MappingProxyType(dict(profile or {}))
