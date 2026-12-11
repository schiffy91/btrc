"""Workspace: unit caches, program composition, and seeded analysis.

Owns the per-file unit caches (a keystroke re-parses only the edited file),
composes the stdlib + imported + active declaration lists into one Program,
and runs semantic analysis seeded with a once-per-session stdlib base so
stdlib bodies never re-analyze.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass

from src.compiler.python.abi.generated import GeneratedTargetRow
from src.compiler.python.abi.hosted import TargetSelectionError
from src.compiler.python.frontend.imports import ImportResolver
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.frontend.native_imports import NativeDeclarationImporter
from src.compiler.python.frontend.packages import IncludeResolutionError, PackageTarget, ResolvedPackages
from src.compiler.python.frontend.sources import (
    CompilerStdlibSource,
    ConditionalEnvironment,
    SourceConditionals,
    SourceDependencyGraph,
    SourceDirectiveScanner,
    SourceFileReader,
    SourceReadError,
    StdlibRepository,
)
from src.compiler.python.syntax.ast.generated import Program
from src.devex.lsp.workspace.cache import PackageResolutionCache, UnitCache, WorkspaceCache
from src.devex.lsp.workspace.units import FileUnit

# The row the editor analyses with on a host btrc does not target and no
# ``btrc.target`` setting (platform-target-contract.md §1.7). Compiles never
# use it, and conditioning keeps no target there, so D13 still reports a
# file's first conditional.
LSP_FALLBACK_TARGET = "linux-x86_64"


@dataclass(frozen=True)
class TargetSelection:
    """The editor's target: what conditions files, what analyses, and why.

    ``conditioning`` is ``None`` only on an unrecognized host with no valid
    setting; ``analysis`` is then the fallback row. ``problems`` are the
    workspace diagnostics: an invalid label, then an unknown host.
    """

    setting: str
    conditioning: PackageTarget | None
    analysis: GeneratedTargetRow
    problems: tuple[str, ...]

    @property
    def resolution(self) -> PackageTarget:
        """The target packages resolve for: the analysis row."""

        return PackageTarget.from_row(self.analysis)

    @classmethod
    def resolve(cls, setting: object) -> TargetSelection:
        """Select from a ``btrc.target`` value; empty (or unset) is the host."""

        raw = "" if setting is None else str(setting)
        problems: list[str] = []
        target: PackageTarget | None = None
        if raw:
            try:
                target = PackageTarget.parse(raw)
            except TargetSelectionError as error:
                problems.append(str(error))
        if target is None:
            try:
                target = PackageTarget.parse(None)
            except TargetSelectionError as error:
                problems.append(str(error))
        analysis = target.row if target is not None else PackageTarget.parse(LSP_FALLBACK_TARGET).row
        return cls(
            setting=raw,
            conditioning=target,
            analysis=analysis,
            problems=tuple(problems),
        )


@dataclass
class Composition:
    """A composed program for one active file."""

    active: FileUnit
    imported: list[FileUnit]
    stdlib: list[FileUnit]
    program: Program
    import_errors: list[tuple[int, str]]  # (active-file 1-based line, message)
    graph: SourceDependencyGraph
    native_declarations: tuple = ()
    native_identity: str | None = None

    def units_with_tokens(self) -> list[FileUnit]:
        return [self.active] + [u for u in self.imported if u.tokens]

    def snapshot_fingerprint(self, uri: str) -> tuple:
        """Return every composition input that can change LSP diagnostics."""

        return (
            uri,
            self.active.content_hash,
            tuple((unit.path, unit.content_hash) for unit in self.imported),
            tuple(unit.path for unit in self.stdlib),
            tuple(self.import_errors),
            self.graph.cache_records(),
            self.native_identity,
        )


class Workspace:
    """Owns the unit caches and composes programs for analysis.

    ``overlay_provider`` lets the server supply unsaved editor buffers for
    imported files; otherwise units are read from disk.
    """

    # One full stdlib AnalyzedProgram per distinct user-shadowed-name set is
    # multi-MB; typing `class Strings {` mid-edit mints throwaway entries. A
    # session flips between at most a couple of stable shadow sets (none + one
    # per open file), so 4 covers real reuse while bounding memory.
    _STDLIB_BASE_CACHE_MAX = 4

    def __init__(
        self,
        *,
        package_cache: PackageResolutionCache | None = None,
        stdlib: StdlibRepository | None = None,
        unit_cache: UnitCache | None = None,
        workspace_cache: WorkspaceCache | None = None,
        source_reader: SourceFileReader | None = None,
        directive_scanner: SourceDirectiveScanner | None = None,
        target: object = None,
    ):
        self._cache = workspace_cache or WorkspaceCache()
        self._package_cache = package_cache or PackageResolutionCache()
        self._source_reader = source_reader or SourceFileReader()
        self._directives = directive_scanner or SourceDirectiveScanner()
        self._stdlib = stdlib or StdlibRepository(
            source_reader=self._source_reader,
            directive_scanner=self._directives,
        )
        # Files are conditioned for the selected target (``btrc.target``, else
        # the host). The environment is completed lazily, so with no target
        # only a file with conditionals fails (D13), at its first conditional.
        self._target = TargetSelection.resolve(target)
        self._conditionals = SourceConditionals(ConditionalEnvironment(self._target.conditioning))
        self._unit_cache = (unit_cache or UnitCache.from_environment()).retargeted(self._conditionals.environment)
        self._imports = ImportResolver(
            self._stdlib,
            source_reader=self._source_reader,
            directive_scanner=self._directives,
        )
        self._stdlib_units: list[FileUnit] | None = None
        self._stdlib_lock = threading.Lock()  # one stdlib build/analysis at a time
        # included paths -> AnalyzedProgram, LRU-capped (see _STDLIB_BASE_CACHE_MAX)
        self._stdlib_base_cache: OrderedDict[frozenset, object] = OrderedDict()
        self.overlay_provider = None  # Callable[[str], str | None]

    @property
    def target(self) -> TargetSelection:
        return self._target

    def set_target(self, setting: object) -> bool:
        """Apply a ``btrc.target`` value; return whether analysis inputs changed.

        A changed target rebuilds the lazy conditional environment, keys the
        persistent unit cache for it, and drops every in-memory unit, stdlib
        unit, stdlib base and snapshot conditioned or analysed for the old one.
        The caller holds off analysis while this runs.
        """

        selection = TargetSelection.resolve(setting)
        previous = self._target
        self._target = selection
        if (selection.conditioning, selection.analysis) == (previous.conditioning, previous.analysis):
            return False
        with self._stdlib_lock:
            self._conditionals = SourceConditionals(ConditionalEnvironment(selection.conditioning))
            self._unit_cache = self._unit_cache.retargeted(self._conditionals.environment)
            self._stdlib_units = None
            self._stdlib_base_cache.clear()
            self._cache.clear()
        return True

    def cached_units(self, root: str | None = None) -> list[FileUnit]:
        return self._cache.cached_units(root)

    def get_snapshot(self, path: str):
        return self._cache.get_snapshot(path)

    def store_snapshot(self, path: str, fingerprint: tuple, result) -> None:
        self._cache.store_snapshot(path, fingerprint, result)

    def close_document(self, path: str) -> None:
        self._cache.close_document(path)

    def parse_active(self, path: str, source: str) -> FileUnit:
        """Parse the active document's live buffer (cached by content hash)."""
        path = os.path.abspath(path)
        sig = ("active", self._live_source_digest(source))
        key = WorkspaceCache.path_identity(path)
        cached = self._cache.lookup_file(key)
        if cached and cached[0] == sig:
            return cached[1]
        unit = FileUnit.parse(
            path,
            source,
            stdlib=self._stdlib,
            directive_scanner=self._directives,
            conditionals=self._conditionals,
        )
        self._cache.store_file(key, sig, unit)
        return unit

    def get_file_unit(self, path: str) -> FileUnit | None:
        path = os.path.abspath(path)
        key = WorkspaceCache.path_identity(path)
        overlay = self.overlay_provider(path) if self.overlay_provider else None
        if overlay is not None:
            try:
                sig = ("overlay", self._live_source_digest(overlay))
            except ValueError:
                return None
            cached = self._cache.lookup_file(key)
            if cached and cached[0] == sig:
                return cached[1]
            unit = FileUnit.parse(
                path,
                overlay,
                stdlib=self._stdlib,
                directive_scanner=self._directives,
                conditionals=self._conditionals,
            )
            self._cache.store_file(key, sig, unit)
            return unit
        try:
            text = self._source_reader.read(path)
        except SourceReadError:
            return None
        sig = ("disk", hashlib.sha256(text.encode()).hexdigest())
        cached = self._cache.lookup_file(key)
        if cached and cached[0] == sig:
            return cached[1]
        unit = FileUnit.parse(
            path,
            text,
            stdlib=self._stdlib,
            directive_scanner=self._directives,
            conditionals=self._conditionals,
        )
        self._cache.store_file(key, sig, unit)
        return unit

    def stdlib_units(self) -> list[FileUnit]:
        # Fast path without the lock: assignment below is atomic and final.
        units = self._stdlib_units
        if units is not None:
            return units
        with self._stdlib_lock:
            if self._stdlib_units is None:  # warmup + first didOpen race: build once
                loaded = [
                    self._load_stdlib_unit(os.path.join(self._stdlib.directory(), filename))
                    for filename in self._stdlib.discover_files()
                ]
                # Single atomic assignment of the filtered list: a concurrent
                # reader never observes None placeholders.
                self._stdlib_units = [u for u in loaded if u is not None]
            return self._stdlib_units

    def _load_stdlib_unit(self, path: str) -> FileUnit | None:
        try:
            source = self._source_reader.read(path)
        except SourceReadError:
            return None
        cached = self._unit_cache.load(path, source)
        if cached is not None:
            return cached
        unit = FileUnit.parse(
            path,
            source,
            stdlib=self._stdlib,
            directive_scanner=self._directives,
            conditionals=self._conditionals,
        )
        if unit.error is None:
            self._unit_cache.store(source, unit)
        unit.source = ""
        unit.tokens = []
        return unit

    def _composition_targets(
        self,
        unit: FileUnit,
        attribute_line: int,
        active: FileUnit,
        packages: ResolvedPackages,
        import_errors: list[tuple[int, str]],
    ) -> Iterator[tuple[str, object, int, str]]:
        """Stream one unit's resolved dependency paths in declaration order."""

        for dependency in unit.dependencies:
            attribute = dependency.line if unit is active else attribute_line
            try:
                paths = self._imports.import_paths(
                    dependency.spec,
                    os.path.dirname(unit.path),
                    packages,
                )
            except IncludeResolutionError as error:
                import_errors.append((attribute, str(error)))
                continue
            for path in paths:
                yield unit.path, dependency, attribute, path

    def compose(self, active: FileUnit) -> Composition:
        imported: list[FileUnit] = []
        import_errors: list[tuple[int, str]] = []
        included = {WorkspaceCache.path_identity(active.path)}
        graph = SourceDependencyGraph()
        graph.ensure_source(active.path)

        try:
            packages = self._package_cache.resolve_for(active.path, self._target.resolution)
        except IncludeResolutionError as error:
            packages = ResolvedPackages.empty(self._target.resolution)
            import_errors.append((1, str(error)))

        # An explicit stack keeps composition depth-first without host
        # recursion, so import nesting is bounded only by available memory.
        stack = [self._composition_targets(active, 1, active, packages, import_errors)]
        while stack:
            target = next(stack[-1], None)
            if target is None:
                stack.pop()
                continue
            parent_path, dependency, attribute, path = target
            absolute = os.path.abspath(path)
            graph.add(parent_path, absolute, dependency.kind)
            identity = WorkspaceCache.path_identity(absolute)
            if identity in included or absolute.endswith(".c"):
                continue
            included.add(identity)
            unit = self.get_file_unit(absolute)
            if unit is None:
                import_errors.append((attribute, f"cannot read import '{dependency.spec}'"))
                continue
            if unit.error:
                import_errors.append((attribute, f"imported file '{os.path.basename(absolute)}': {unit.error}"))
            imported.append(unit)
            stack.append(self._composition_targets(unit, attribute, active, packages, import_errors))

        user_names = set(active.defined_names)
        for unit in imported:
            user_names |= unit.defined_names
        relaxed_paths = {
            os.path.abspath(os.path.join(self._stdlib.directory(), relative))
            for relative in self._stdlib.relaxed_files()
        }
        stdlib = [
            unit
            for unit in self.stdlib_units()
            if os.path.abspath(unit.path) in relaxed_paths
            and WorkspaceCache.path_identity(unit.path) not in included
            and not (unit.defined_names & user_names)
        ]

        # Match compiler strict-import mode: every non-stdlib file in the
        # composition automatically imports each unshadowed Core prelude module.
        prelude_paths = {os.path.abspath(path) for path in self._stdlib.prelude_files()}
        if prelude_paths and not self._is_stdlib_path(active.path):
            user_units = [unit for unit in (active, *imported) if not self._is_stdlib_path(unit.path)]
            user_defined_names: set[str] = set()
            for unit in user_units:
                user_defined_names |= unit.defined_names
            for unit in self.stdlib_units():
                prelude_path = os.path.abspath(unit.path)
                if prelude_path not in prelude_paths or (unit.defined_names & user_defined_names):
                    continue
                for user_unit in user_units:
                    graph.add_import(user_unit.path, prelude_path)

        # Use the compiler's native import plan, including typed declarations,
        # ownership effects, and SDK identity. Symbol-name suppression hides real
        # errors and cannot supply return types or read-only borrow contracts.
        sources = graph.source_paths()
        native_plan = packages.native_plan.for_sources(sources).with_stdlib(self._stdlib.directory(), sources)
        native = NativeDeclarationImporter().resolve(native_plan, use_cache=True)
        decls: list = list(native.declarations)
        for unit in stdlib:
            decls.extend(unit.decls)
        for unit in imported:
            decls.extend(unit.decls)
        decls.extend(active.decls)

        return Composition(
            active=active,
            imported=imported,
            stdlib=stdlib,
            program=Program(declarations=decls),
            import_errors=import_errors,
            graph=graph,
            native_declarations=native.declarations,
            native_identity=native.cache_identity,
        )

    def _is_stdlib_path(self, path: str) -> bool:
        stdlib_root = os.path.realpath(self._stdlib.directory())
        canonical = os.path.realpath(path)
        try:
            return os.path.commonpath((canonical, stdlib_root)) == stdlib_root
        except ValueError:
            return False

    def project_manifest(self, path: str) -> str | None:
        """Return the package-project boundary governing ``path``."""

        return self._package_cache.manifest_for(path)

    def stdlib_symbol_files(self) -> dict[str, frozenset[str]]:
        """Return canonical symbol ownership from this workspace's stdlib."""

        return self._stdlib.symbol_files()

    def stdlib_directory(self) -> str:
        """Return the root owned by this workspace's stdlib repository."""

        return self._stdlib.directory()

    def shares_project_manifest(
        self,
        path: str,
        active_manifest: str | None,
    ) -> bool:
        return self._package_cache.shares_manifest(path, active_manifest)

    def authenticate_stdlib(self, comp: Composition) -> None:
        """Mark the composition's compiler-owned standard library declarations as such.

        Matches frontend.stage, nested methods included: a class is never
        trusted as the standard library's because of its name. Cached
        FileUnits carry plain-text paths, so this runs on every composition.
        """

        stdlib_root = os.path.realpath(self._stdlib.directory())
        for unit in (*comp.stdlib, *comp.imported):
            canonical = os.path.realpath(unit.path)
            if canonical == os.path.realpath(comp.active.path):
                continue
            if os.path.commonpath((canonical, stdlib_root)) != stdlib_root:
                continue
            for declaration in unit.decls:
                declaration.source_file = CompilerStdlibSource(unit.path)
                CompilerStdlibSource.stamp_nested(declaration)

    def analyze(self, comp: Composition):
        """Semantic analysis over the composed program.

        The stdlib portion is analyzed once per exclusion set and its symbol
        tables are used to seed a fresh analyzer that only processes the
        user's declarations — the stdlib method bodies never re-analyze.
        """
        from src.compiler.python.analyzer.analyzer import SemanticAnalyzer

        self.authenticate_stdlib(comp)
        target = self._target.analysis
        base = self._stdlib_base(comp.stdlib)
        if base is None:
            return SemanticAnalyzer(record_occurrences=True, target=target).analyze(
                comp.program, collect_blocking_effects=True
            )

        # Record identifier resolutions for the user program only — the stdlib
        # base is analyzed separately (and cheaply) without recording.
        analyzer = SemanticAnalyzer(record_occurrences=True, seed=base, target=target)

        user_decls: list = [
            declaration
            for declaration in comp.native_declarations
            if not (
                isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
                and declaration.source_file.coalesced
            )
        ]
        for u in comp.imported:
            user_decls.extend(u.decls)
        user_decls.extend(comp.active.decls)
        analyzed = analyzer.analyze(
            Program(declarations=user_decls),
            collect_blocking_effects=True,
            external_blocking_effects=base.inferred_blocking_effects,
        )
        merged_blocking = dict(base.inferred_blocking_effects)
        merged_blocking.update(analyzed.inferred_blocking_effects)
        analyzed.inferred_blocking_effects = merged_blocking
        return analyzed

    def _stdlib_base(self, stdlib: list[FileUnit]):
        """Analyze the (possibly user-filtered) stdlib once and cache the result.

        The cache is a small LRU: each entry is a full stdlib AnalyzedProgram,
        so unbounded growth (one entry per transient shadow set while typing)
        would leak multi-MB objects.
        """
        from src.compiler.python.analyzer.analyzer import SemanticAnalyzer

        key = frozenset(u.path for u in stdlib)
        # The whole build runs under the lock: the analyzer mutates the shared
        # stdlib decls in place, so two concurrent builds would corrupt them.
        with self._stdlib_lock:
            base = self._stdlib_base_cache.get(key)
            if base is not None:
                self._stdlib_base_cache.move_to_end(key)
                return base
            decls: list = []
            for u in stdlib:
                decls.extend(u.decls)
            try:
                base = SemanticAnalyzer(target=self._target.analysis).analyze(
                    Program(declarations=decls), collect_blocking_effects=True
                )
            except Exception:
                return None
            self._stdlib_base_cache[key] = base
            while len(self._stdlib_base_cache) > self._STDLIB_BASE_CACHE_MAX:
                self._stdlib_base_cache.popitem(last=False)
            return base

    def _live_source_digest(self, source: str) -> str:
        """Hash one editor buffer without imposing a document size ceiling."""

        try:
            encoded = source.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ValueError("document contains invalid Unicode") from error
        return hashlib.sha256(encoded).hexdigest()
