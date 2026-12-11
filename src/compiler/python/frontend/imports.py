"""Import resolution and strict per-file visibility."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any

import src.compiler.python.syntax.ast.generated as ast
from src.compiler.python.syntax.ast.generated import (
    LibraryGlob,
    LibraryModules,
    PackagePath,
    QuotedPath,
    RelativePath,
)
from src.compiler.python.syntax.tokens import SourceSymbolDirective

from ..abi.hosted import HOSTED_ABI
from .native.models import NativeHeaderSource
from .packages import IncludeResolutionError, PackageImportPolicy, ResolvedPackages
from .sources import (
    CompilerStdlibSource,
    ConditionalEnvironment,
    SourceConditionals,
    SourceDependencyGraph,
    SourceDirective,
    SourceDirectiveScanner,
    SourceDirectoryScanner,
    SourceFileReader,
    SourceReadError,
    StdlibRepository,
)


@dataclass(slots=True)
class ResolutionFrame:
    """One source file in progress during iterative import resolution."""

    absolute: str
    source_dir: str
    lines: list[str]
    by_start: dict[int, SourceDirective]
    covered: set[int]
    cursor: int = 0
    pending: list[tuple[str, int, str]] = field(default_factory=list)
    pending_cursor: int = 0

    def next_dependency(self) -> tuple[str, int, str] | None:
        """Take the next dependency spliced in by the current directive."""

        if self.pending_cursor >= len(self.pending):
            return None
        dependency = self.pending[self.pending_cursor]
        self.pending_cursor += 1
        return dependency

    def next_line(self) -> tuple[int, str] | None:
        """Advance one source line, or report that this frame is finished."""

        if self.cursor >= len(self.lines):
            return None
        line = self.lines[self.cursor]
        self.cursor += 1
        return self.cursor, line

    def directive_at(self, line_number: int) -> SourceDirective | None:
        return self.by_start.get(line_number)

    def emits(self, line_number: int) -> bool:
        return line_number not in self.covered


class ImportResolver:
    """Resolve one source graph against packages and a stdlib repository."""

    def __init__(
        self,
        stdlib: StdlibRepository | None = None,
        *,
        source_reader: SourceFileReader | None = None,
        directive_scanner: SourceDirectiveScanner | None = None,
        directory_scanner: SourceDirectoryScanner | None = None,
    ) -> None:
        self.stdlib = stdlib or StdlibRepository()
        self._source_reader = source_reader or SourceFileReader()
        self._directives = directive_scanner or SourceDirectiveScanner()
        self._directories = directory_scanner or SourceDirectoryScanner()

    def import_paths(
        self,
        spec,
        source_dir: str,
        packages: ResolvedPackages,
    ) -> list[str]:
        """Resolve a parsed import specification to filesystem paths."""
        if isinstance(spec, LibraryGlob):
            files = self.stdlib.discover_files() if spec.recursive else self.stdlib.relaxed_files()
            return [os.path.join(self.stdlib.directory(), filename) for filename in files]
        if isinstance(spec, LibraryModules):
            return [self._stdlib_module_path(name) for name in spec.names]
        if isinstance(spec, PackagePath):
            dotted = ".".join(spec.segments)
            return list(packages.paths_for_import(dotted, source_dir)) or self._relative_paths(
                dotted,
                source_dir,
            )
        if isinstance(spec, (RelativePath, QuotedPath)):
            return list(packages.paths_for_import(spec.path, source_dir)) or self._relative_paths(
                spec.path,
                source_dir,
            )
        raise IncludeResolutionError(f"unsupported import spec: {spec!r}")

    def resolve_mapped(
        self,
        source: str,
        source_path: str,
        packages: ResolvedPackages,
        included: set[str] | None = None,
        *,
        exit_on_error: bool = True,
        use_cache: bool = True,
        environment: ConditionalEnvironment | None = None,
        include_prelude: bool = False,
    ) -> tuple[str, list[str], list[tuple[str, int]], SourceDependencyGraph]:
        """Resolve a source graph with file and original-line provenance.

        Every file is conditioned for ``environment`` (by default the packages'
        target) before its directives are scanned; the graph keeps the files'
        ``#if`` test records in resolution order.
        """
        graph = SourceDependencyGraph()
        conditionals = SourceConditionals(environment or ConditionalEnvironment.for_packages(packages))
        try:
            active_included = set() if included is None else included
            traced: list[tuple[str, str, int]] = []
            if include_prelude:
                traced.extend(
                    self._resolve_prelude(
                        source,
                        source_path,
                        packages,
                        active_included,
                        graph,
                        conditionals,
                        use_cache=use_cache,
                    )
                )
            traced.extend(
                self._resolve_traced(
                    source,
                    source_path,
                    packages,
                    active_included,
                    graph,
                    source_path if use_cache else None,
                    conditionals,
                )
            )
        except IncludeResolutionError as error:
            if not exit_on_error:
                raise
            print(f"error: {error}", file=sys.stderr)
            raise SystemExit(1) from error

        resolved = "\n".join(text for text, _, _ in traced)
        provenance = [path for _, path, _ in traced]
        source_positions = [(path, line) for _, path, line in traced]
        return resolved, provenance, source_positions, graph

    def resolve(
        self,
        source: str,
        source_path: str,
        packages: ResolvedPackages,
        included: set[str] | None = None,
        *,
        exit_on_error: bool = True,
    ) -> str:
        """Resolve a source graph to its textually composed source."""
        resolved, _, _, _ = self.resolve_mapped(
            source,
            source_path,
            packages,
            included,
            exit_on_error=exit_on_error,
        )
        return resolved

    def resolve_with_graph(
        self,
        source: str,
        source_path: str,
        packages: ResolvedPackages,
        *,
        exit_on_error: bool = True,
    ) -> tuple[str, list[str], SourceDependencyGraph]:
        """Resolve source with file provenance and its dependency graph."""
        resolved, provenance, _, graph = self.resolve_mapped(
            source,
            source_path,
            packages,
            exit_on_error=exit_on_error,
        )
        return resolved, provenance, graph

    def _resolve_include_path(self, include_path: str, source_dir: str) -> str:
        local = os.path.join(source_dir, include_path)
        if os.path.exists(local):
            return local
        stdlib_path = self.stdlib.find_file(include_path)
        if stdlib_path is not None:
            return stdlib_path
        raise IncludeResolutionError(
            f"include file '{include_path}' not found\n  searched: {source_dir}\n  searched: {self.stdlib.directory()}"
        )

    def _stdlib_module_path(self, name: str) -> str:
        path = self.stdlib.resolve_module_path(name)
        if path is None:
            raise IncludeResolutionError(
                f"stdlib import 'Library.{name}' not found\n  searched: {self.stdlib.directory()}"
            )
        return path

    def _is_stdlib_path(self, path: str) -> bool:
        stdlib_root = os.path.realpath(self.stdlib.directory())
        real = os.path.realpath(path)
        try:
            return os.path.commonpath((stdlib_root, real)) == stdlib_root
        except ValueError:
            return False

    def _collect_user_files_and_names(
        self,
        source: str,
        source_path: str,
        packages: ResolvedPackages,
        conditionals: SourceConditionals,
        *,
        use_cache: bool = True,
    ) -> tuple[tuple[str, ...], set[str]]:
        if self._is_stdlib_path(source_path):
            return (), set()
        seen: set[str] = set()
        user_files: list[str] = []
        user_names: set[str] = set()
        pending: list[tuple[str, str | None]] = [(os.path.abspath(source_path), source)]
        while pending:
            path, explicit_text = pending.pop()
            identity = os.path.normcase(os.path.realpath(path))
            if identity in seen or path.endswith(".c") or self._is_stdlib_path(path):
                continue
            seen.add(identity)
            user_files.append(path)
            if explicit_text is not None:
                raw = explicit_text
            else:
                try:
                    raw = self._source_reader.read(path)
                except SourceReadError:
                    continue
            conditioned = conditionals.condition(raw, path).text
            user_names.update(self.stdlib.defined_names(conditioned))
            for directive in self._directives.scan(
                conditioned, cache_input=path if (use_cache and explicit_text is None) else None
            ):
                try:
                    if directive.kind == "btrc_include":
                        targets = [self._resolve_include_path(directive.payload, os.path.dirname(path))]
                    else:
                        targets = self.import_paths(directive.payload, os.path.dirname(path), packages)
                except IncludeResolutionError:
                    continue
                for target in targets:
                    if not target.endswith(".c") and not self._is_stdlib_path(target):
                        pending.append((os.path.abspath(target), None))
        return tuple(user_files), user_names

    def _prelude_closure_shadowed(
        self,
        prelude_path: str,
        packages: ResolvedPackages,
        included: set[str],
        user_names: set[str],
        access: PackageImportPolicy,
        conditionals: SourceConditionals,
    ) -> bool:
        if not user_names:
            return False
        seen = set(included)
        pending = [prelude_path]
        while pending:
            path = pending.pop()
            identity = os.path.normcase(os.path.realpath(path))
            if identity in seen or path.endswith(".c"):
                continue
            seen.add(identity)
            try:
                raw = self._source_reader.read(path)
            except SourceReadError:
                continue
            conditioned = conditionals.condition(raw, path).text
            if self.stdlib.defined_names(conditioned) & user_names:
                return True
            pending.extend(access.provider_for(path))
            for directive in self._directives.scan(conditioned):
                try:
                    if directive.kind == "btrc_include":
                        pending.append(self._resolve_include_path(directive.payload, os.path.dirname(path)))
                    else:
                        pending.extend(self.import_paths(directive.payload, os.path.dirname(path), packages))
                except IncludeResolutionError:
                    continue
        return False

    def _resolve_prelude(
        self,
        source: str,
        source_path: str,
        packages: ResolvedPackages,
        included: set[str],
        graph: SourceDependencyGraph,
        conditionals: SourceConditionals,
        *,
        use_cache: bool = True,
    ) -> list[tuple[str, str, int]]:
        prelude_paths = self.stdlib.prelude_files()
        if not prelude_paths:
            return []
        user_files, user_names = self._collect_user_files_and_names(
            source, source_path, packages, conditionals, use_cache=use_cache
        )
        if not user_files:
            return []
        access = PackageImportPolicy(packages.native_plan.target)
        traced: list[tuple[str, str, int]] = []
        for prelude_path in prelude_paths:
            if self._prelude_closure_shadowed(prelude_path, packages, included, user_names, access, conditionals):
                continue
            canonical_prelude = os.path.abspath(prelude_path)
            for user_file in user_files:
                graph.add_import(user_file, canonical_prelude)
            identity = os.path.normcase(os.path.realpath(prelude_path))
            if identity not in included:
                prelude_source = self._read_source(prelude_path, graph)
                traced.extend(
                    self._resolve_traced(
                        prelude_source,
                        prelude_path,
                        packages,
                        included,
                        graph,
                        None,
                        conditionals,
                    )
                )
        return traced

    def _relative_paths(self, spec: str, source_dir: str) -> list[str]:
        recursive = spec.endswith("/**")
        direct_glob = spec.endswith("/*")
        if recursive or direct_glob:
            base = spec[:-3] if recursive else spec[:-2]
            root = base if os.path.isabs(base) else os.path.join(source_dir, base)
            if not os.path.isdir(root):
                raise IncludeResolutionError(f"import directory '{spec}' not found\n  searched: {root}")
            return self._directories.scan(root, recursive=recursive)

        candidate = spec if os.path.isabs(spec) else os.path.join(source_dir, spec)
        if os.path.isdir(candidate):
            return self._directories.scan(candidate, recursive=False)
        if os.path.exists(candidate):
            return [candidate]
        return [self._resolve_include_path(spec, source_dir)]

    def _read_source(self, path: str, graph: SourceDependencyGraph) -> str:
        try:
            loaded = self._source_reader.read_source(path)
            graph.record_read(loaded.identity)
            return loaded.text
        except SourceReadError as error:
            raise IncludeResolutionError(str(error)) from error

    def render_c_include(self, path: str) -> str:
        """Return a safe quoted C include directive for one imported C file."""
        return SourceDirective.render_c_include(path)

    def _open_frame(
        self,
        source: str,
        source_path: str,
        included: set[str],
        graph: SourceDependencyGraph,
        access: PackageImportPolicy,
        cache_input: str | None,
        conditionals: SourceConditionals,
    ) -> ResolutionFrame | None:
        """Register one source in the graph, condition it, and start traversing it once."""

        absolute = os.path.abspath(source_path)
        identity = os.path.normcase(os.path.realpath(absolute))
        graph.ensure_source(absolute)
        if identity in included:
            return None
        included.add(identity)
        conditioned = conditionals.condition(source, absolute)
        graph.record_tests(conditioned.tests)
        source = conditioned.text
        directives = self._directives.scan(source, cache_input=cache_input)
        return ResolutionFrame(
            absolute=absolute,
            source_dir=os.path.dirname(absolute),
            lines=source.split("\n"),
            by_start={directive.start: directive for directive in directives},
            covered={line for directive in directives for line in range(directive.start, directive.end + 1)},
            pending=[(path, 1, "import") for path in access.provider_for(absolute)],
        )

    def _splice_dependencies(
        self,
        frame: ResolutionFrame,
        directive: SourceDirective,
        line_number: int,
        packages: ResolvedPackages,
        graph: SourceDependencyGraph,
    ) -> None:
        """Queue the sources one directive contributes, in resolution order."""

        frame.pending.clear()
        frame.pending_cursor = 0
        if directive.kind == "btrc_include":
            target = self._resolve_include_path(
                directive.payload,
                frame.source_dir,
            )
            graph.add_include(frame.absolute, target)
            frame.pending.append((target, line_number, "include"))
            return
        if isinstance(directive.payload, LibraryModules):
            dsp_pkg = packages.dsp_only_package_for(frame.absolute)
            if dsp_pkg:
                for mod_name in directive.payload.names:
                    rel_dot = mod_name.replace(".", "/")
                    if any(
                        rel_dot == p.removesuffix("/").removesuffix(".btrc") or rel_dot.startswith(p)
                        for p in self._DSP_ONLY_FORBIDDEN_STDLIB_PREFIXES
                    ):
                        raise IncludeResolutionError(
                            f"E_DSP_PACKAGE_IMPORT: dsp_only package '{dsp_pkg}' cannot import forbidden module "
                            f"'Library.{mod_name}'"
                        )
        frame.pending.extend(
            (path, line_number, "import")
            for path in self.import_paths(
                directive.payload,
                frame.source_dir,
                packages,
            )
        )

    _DSP_ONLY_FORBIDDEN_STDLIB_PREFIXES = (
        "UI/",
        "System/FileSystem/",
        "System/FileSystem.btrc",
        "System/Process/",
        "System/Process.btrc",
        "Net/",
        "Hardware/",
    )

    def _check_dsp_only_dependency(
        self,
        importer_path: str,
        target_path: str,
        packages: ResolvedPackages,
    ) -> None:
        dsp_pkg = packages.dsp_only_package_for(importer_path)
        if not dsp_pkg:
            return
        if target_path.endswith(".c"):
            raise IncludeResolutionError(
                f"E_DSP_PACKAGE_NATIVE: dsp_only package '{dsp_pkg}' cannot import raw C source '{target_path}'"
            )
        stdlib_root = os.path.realpath(self.stdlib.directory())
        target_real = os.path.realpath(target_path)
        try:
            if os.path.commonpath((stdlib_root, target_real)) == stdlib_root:
                rel = os.path.relpath(target_real, stdlib_root).replace("\\", "/")
                if any(rel == p or rel.startswith(p) for p in self._DSP_ONLY_FORBIDDEN_STDLIB_PREFIXES):
                    module_name = "Library." + rel[:-5].replace("/", ".") if rel.endswith(".btrc") else rel
                    raise IncludeResolutionError(
                        f"E_DSP_PACKAGE_IMPORT: dsp_only package '{dsp_pkg}' cannot import forbidden module '{module_name}'"
                    )
        except ValueError:
            pass

    def _enter_dependency(
        self,
        frame: ResolutionFrame,
        dependency: tuple[str, int, str],
        packages: ResolvedPackages,
        included: set[str],
        graph: SourceDependencyGraph,
        output: list[tuple[str, str, int]],
        access: PackageImportPolicy,
        cache_input: str | None,
        conditionals: SourceConditionals,
    ) -> ResolutionFrame | None:
        """Inline one dependency, returning a child frame for btrc sources."""

        path, line_number, kind = dependency
        absolute = os.path.abspath(path)
        access.check(frame.absolute, path)
        self._check_dsp_only_dependency(frame.absolute, absolute, packages)
        if kind == "import":
            graph.add_import(frame.absolute, absolute)
        if path.endswith(".c"):
            identity = os.path.normcase(os.path.realpath(absolute))
            if identity in included:
                return None
            included.add(identity)
            output.append((self.render_c_include(absolute), frame.absolute, line_number))
            return None
        return self._open_frame(
            self._read_source(path, graph),
            path,
            included,
            graph,
            access,
            cache_input,
            conditionals,
        )

    def _resolve_traced(
        self,
        source: str,
        source_path: str,
        packages: ResolvedPackages,
        included: set[str],
        graph: SourceDependencyGraph,
        cache_input: str | None,
        conditionals: SourceConditionals,
    ) -> list[tuple[str, str, int]]:
        """Compose one source graph depth-first without host recursion.

        An explicit frame stack replaces recursive descent so import nesting is
        limited only by available memory rather than by a compiler-defined depth
        ceiling or the interpreter's call stack.
        """

        output: list[tuple[str, str, int]] = []
        access = PackageImportPolicy(packages.native_plan.target)
        root = self._open_frame(source, source_path, included, graph, access, cache_input, conditionals)
        stack: list[ResolutionFrame] = [] if root is None else [root]
        while stack:
            frame = stack[-1]
            dependency = frame.next_dependency()
            if dependency is not None:
                child = self._enter_dependency(
                    frame,
                    dependency,
                    packages,
                    included,
                    graph,
                    output,
                    access,
                    cache_input,
                    conditionals,
                )
                if child is not None:
                    stack.append(child)
                continue
            advanced = frame.next_line()
            if advanced is None:
                stack.pop()
                continue
            line_number, line = advanced
            directive = frame.directive_at(line_number)
            if directive is not None:
                self._splice_dependencies(frame, directive, line_number, packages, graph)
            elif frame.emits(line_number):
                output.append((line, frame.absolute, line_number))
        return output


_NAMED_DECLS = (
    ast.AnnotationDecl,
    ast.ClassDecl,
    ast.InterfaceDecl,
    ast.FunctionDecl,
    ast.StructDecl,
    ast.EnumDecl,
    ast.RichEnumDecl,
    ast.TypedefDecl,
    ast.VarDeclStmt,
)
_REFERENCE_DECLS = _NAMED_DECLS + (ast.PreprocessorDirective,)
_C_TAG_KEYWORDS = frozenset(("struct", "union", "enum"))
_TYPE_DECLS = (
    ast.ClassDecl,
    ast.InterfaceDecl,
    ast.StructDecl,
    ast.EnumDecl,
    ast.RichEnumDecl,
    ast.TypedefDecl,
)


class FrontendVisibilityError(Exception):
    """Strict-import visibility failures."""

    def __init__(self, errors: list[tuple[str, int, int]]):
        self.errors = errors
        super().__init__("strict import visibility failed")


@dataclass(frozen=True)
class ImportReference:
    name: str
    line: int
    col: int
    # A C tag (`struct X`) names only a type: C keeps tags in their own namespace.
    tag: bool = False


# Appended when the name's module is in the Core prelude that --no-stdlib turned off.
PRELUDE_DISABLED_HINT = " (the Core prelude supplies it, but --no-stdlib turns the prelude off)"


@dataclass(frozen=True)
class ImportVisibilityFailure:
    """One reference whose defining source is not reachable."""

    name: str
    source_file: str
    owner_file: str
    line: int
    col: int
    # The Core prelude would supply the name, but --no-stdlib turned it off.
    prelude_disabled: bool = False

    @property
    def message(self) -> str:
        message = (
            f"'{self.name}' is defined in {os.path.basename(self.owner_file)} but "
            f"{os.path.basename(self.source_file)} does not import it"
        )
        if self.prelude_disabled:
            message += PRELUDE_DISABLED_HINT
        return message

    def as_diagnostic(self) -> tuple[str, int, int]:
        return self.message, self.line, self.col


@dataclass(frozen=True, slots=True)
class RenameSite:
    """Where the syntax tree writes a name that a collector recorded."""

    reference: ImportReference
    node: Any
    # The position in a class's interface list, or -1 for the node's own
    # name: an identifier, a type's base, a declaration's parent.
    slot: int

    def rename(self, name: str) -> None:
        if self.slot >= 0:
            self.node.interfaces[self.slot] = name
        elif isinstance(self.node, ast.Identifier):
            self.node.name = name
        elif isinstance(self.node, ast.TypeExpr):
            self.node.base = name
        else:
            self.node.parent = name


class ImportReferenceCollector:
    """Collect top-level references while respecting lexical scopes."""

    def __init__(
        self,
        generic_params: set[str],
        known_types: frozenset[str] = frozenset(),
        top_level_values: frozenset[str] = frozenset(),
    ):
        self.refs: list[ImportReference] = []
        # Filled only when `record_sites` is set: every reference a rename can
        # reach, with the place in the syntax tree where its name is written.
        self.record_sites = False
        self.sites: list[RenameSite] = []
        self.generic_params = generic_params
        self.known_types = known_types
        self.top_level_values = top_level_values
        self.scope: list[set[str]] = [set()]

    def _is_known_type_name(self, name: str) -> bool:
        if not name or self._bound(name) or name in self.top_level_values:
            return False
        return (
            name in self.generic_params
            or name in self.known_types
            or name in HOSTED_ABI.types
            or name in HOSTED_ABI.typedefs
            or name.endswith("_t")
        )

    @staticmethod
    def _extract_ambiguous_fn_ptr(expr: Any) -> tuple[ast.Identifier, str, Any, list[Any]] | None:
        if isinstance(expr, ast.CallExpr):
            if any(expr.arg_names) or not isinstance(expr.callee, ast.CallExpr):
                return None
            inner = expr.callee
            if any(inner.arg_names) or not isinstance(inner.callee, ast.Identifier) or len(inner.args) != 1:
                return None
            head = inner.args[0]
            if not (isinstance(head, ast.UnaryExpr) and head.op == "*" and head.prefix):
                return None
            ret_ident = inner.callee
            declarator = head.operand
            param_args = expr.args
        elif isinstance(expr, ast.BinaryExpr) and expr.op == "*" and isinstance(expr.left, ast.Identifier):
            ret_ident = expr.left
            cur = expr.right
            while isinstance(cur, ast.UnaryExpr) and cur.op == "*" and cur.prefix:
                cur = cur.operand
            if not isinstance(cur, ast.CallExpr) or any(cur.arg_names):
                return None
            if not (isinstance(cur.callee, ast.UnaryExpr) and cur.callee.op == "*" and cur.callee.prefix):
                return None
            declarator = cur.callee.operand
            param_args = cur.args
        else:
            return None
        if isinstance(declarator, ast.Identifier):
            return (ret_ident, declarator.name, None, param_args)
        if isinstance(declarator, ast.IndexExpr) and isinstance(declarator.obj, ast.Identifier):
            return (ret_ident, declarator.obj.name, declarator.index, param_args)
        return None

    def _extract_ambiguous_param_types(self, arg: Any, out: list[ast.Identifier]) -> bool:
        if isinstance(arg, ast.Identifier):
            out.append(arg)
            return True
        if isinstance(arg, ast.IndexExpr) and isinstance(arg.obj, ast.Identifier):
            out.append(arg.obj)
            return True
        if isinstance(arg, ast.BinaryExpr) and arg.op == "*" and isinstance(arg.left, ast.Identifier):
            cur = arg.right
            while isinstance(cur, ast.UnaryExpr) and cur.op == "*" and cur.prefix:
                cur = cur.operand
            if isinstance(cur, ast.Identifier) or (
                isinstance(cur, ast.IndexExpr) and isinstance(cur.obj, ast.Identifier)
            ):
                out.append(arg.left)
                return True
            return False
        nested = self._extract_ambiguous_fn_ptr(arg)
        if nested is None:
            return False
        nested_ret, _, _, nested_args = nested
        out.append(nested_ret)
        return all(self._extract_ambiguous_param_types(child, out) for child in nested_args)

    def _visit_ambiguous_fn_ptr_expr(self, expr: Any) -> bool:
        extracted = self._extract_ambiguous_fn_ptr(expr)
        if extracted is None:
            return False
        ret_ident, decl_name, array_size, param_args = extracted
        if not self._is_known_type_name(ret_ident.name):
            return False
        param_type_idents: list[ast.Identifier] = []
        if not all(self._extract_ambiguous_param_types(arg, param_type_idents) for arg in param_args):
            return False
        self.add(ret_ident.name, ret_ident.line, ret_ident.col, typename=True)
        for ident in param_type_idents:
            self.add(ident.name, ident.line, ident.col, typename=True)
        if array_size is not None:
            self.visit(array_size)
        self.scope[-1].add(decl_name)
        return True

    def _bound(self, name: str) -> bool:
        return any(name in frame for frame in self.scope)

    def add(
        self,
        name: str,
        line: int,
        col: int,
        *,
        typename: bool = False,
        tag: bool = False,
        site: Any = None,
        slot: int = -1,
    ) -> None:
        if not name or name in self.generic_params:
            return
        if not typename and self._bound(name):
            return
        reference = ImportReference(name, line or 1, col or 1, tag)
        self.refs.append(reference)
        if self.record_sites and site is not None:
            self.sites.append(RenameSite(reference, site, slot))

    def _in_frame(self, names: Iterable[str], *nodes) -> None:
        self.scope.append(set(names))
        for node in nodes:
            self.visit(node)
        self.scope.pop()

    def _visit_callable(self, node, *, implicit: Iterable[str] = ()) -> None:
        """Visit defaults left-to-right, binding each parameter afterwards."""

        outer = self.generic_params
        self.generic_params = outer | set(getattr(node, "generic_params", ()))
        self.visit(node.return_type)
        self.scope.append(set(implicit))
        for parameter in node.params:
            self.visit(parameter.type)
            self.visit(parameter.default)
            self.scope[-1].add(parameter.name)
        self.visit(getattr(node, "body", None))
        self.scope.pop()
        self.generic_params = outer

    def visit(self, node: Any) -> None:
        pending = [node]
        while pending:
            node = pending.pop()
            if node is not None:
                self._visit_node(node, pending)

    def _visit_node(self, node: Any, pending: list) -> None:
        if isinstance(node, ast.TypeExpr):
            # `struct X`, `union X` and `enum X` name the declaration `X`
            # (its C tag alias), so they need X's import like `X` does.
            keyword, _, tag = node.base.partition(" ")
            tagged = keyword in _C_TAG_KEYWORDS and bool(tag) and " " not in tag
            self.add(
                tag if tagged else node.base,
                node.line,
                node.col,
                typename=True,
                tag=tagged,
                site=None if tagged else node,
            )
            for argument in node.generic_args:
                self.visit(argument)
            self.visit(node.array_size)
            return
        if isinstance(node, ast.Identifier):
            self.add(node.name, node.line, node.col, site=node)
            return
        if isinstance(node, ast.SizeofType):
            # `sizeof(x)` parses `x` as a type name; C11 reads it as the object
            # when a binding `x` is in scope, and that binding hides any
            # top-level symbol of the same name.
            from src.compiler.python.analyzer.types import TypeIdentity

            name = TypeIdentity.ordinary_identifier(node.type)
            if name is not None and self._bound(name):
                return
        if isinstance(node, ast.Decorator):
            if node.name != "skip":
                self.add(node.name, node.line, node.col, typename=False)
            self.visit(node.args)
            return
        if isinstance(node, ast.AnnotationDecl):
            return
        if isinstance(node, ast.ClassDecl):
            self.visit(node.decorators)
            outer = self.generic_params
            self.generic_params = outer | set(node.generic_params)
            self.add(node.parent or "", node.line, node.col, typename=True, site=node)
            for argument in node.parent_generic_args:
                self.visit(argument)
            for index, interface in enumerate(node.interfaces):
                self.add(interface, node.line, node.col, typename=True, site=node, slot=index)
            self.visit(node.members)
            self.generic_params = outer
            return
        if isinstance(node, ast.InterfaceDecl):
            self.visit(node.decorators)
            outer = self.generic_params
            self.generic_params = outer | set(node.generic_params)
            self.add(node.parent or "", node.line, node.col, typename=True, site=node)
            self.visit(node.methods)
            self.generic_params = outer
            return
        if isinstance(node, ast.FunctionDecl):
            self.visit(node.decorators)
            self._visit_callable(node)
            return
        if isinstance(node, ast.MethodDecl):
            self.visit(node.decorators)
            implicit = () if node.access == "class" else ("self",)
            self._visit_callable(node, implicit=implicit)
            return
        if isinstance(node, ast.MethodSig):
            self.visit(node.decorators)
            self._visit_callable(node)
            return
        if isinstance(node, ast.PropertyDecl):
            self.visit(node.decorators)
            self.visit(node.type)
            implicit = () if node.access == "class" else ("self",)
            self._in_frame(implicit, node.getter_body)
            self._in_frame((*implicit, "value"), node.setter_body)
            return
        if isinstance(node, ast.RichEnumDecl):
            self.visit(node.decorators)
            for variant in node.variants:
                self.scope.append(set())
                for parameter in variant.params:
                    self.visit(parameter.type)
                    self.visit(parameter.default)
                    self.scope[-1].add(parameter.name)
                self.scope.pop()
            return
        if isinstance(node, ast.LambdaExpr):
            self.visit(node.captures)
            self._visit_callable(node)
            return
        if isinstance(node, ast.Block):
            self._in_frame((), node.statements)
            return
        if isinstance(node, ast.VarDeclStmt):
            self.visit(node.type)
            self.visit(node.initializer)
            self.scope[-1].add(node.name)
            return
        if isinstance(node, ast.ExprStmt) and self._visit_ambiguous_fn_ptr_expr(node.expr):
            return
        if isinstance(node, ast.ForInitExpr) and self._visit_ambiguous_fn_ptr_expr(node.expression):
            return
        if isinstance(node, (ast.ForInStmt, ast.ParallelForStmt)):
            self.visit(node.iterable)
            names = {node.var_name, getattr(node, "var_name2", None)} - {None}
            self._in_frame(names, node.body)
            return
        if isinstance(node, ast.CForStmt):
            self._in_frame((), node.init, node.condition, node.update, node.body)
            return
        if isinstance(node, ast.SwitchStmt):
            self.visit(node.value)
            for case in node.cases:
                self.visit(case.value)
                self._in_frame((), case.body)
            return
        if isinstance(node, ast.TryCatchStmt):
            self.visit(node.try_block)
            self.visit(node.catch_type)
            self._in_frame({node.catch_var}, node.catch_block)
            self.visit(node.finally_block)
            return
        if isinstance(node, list):
            pending.extend(reversed(node))
        elif is_dataclass(node):
            pending.extend(getattr(node, member.name) for member in reversed(fields(node)))


class ImportVisibilityChecker:
    """Validate AST references against resolved dependency reachability."""

    def __init__(
        self,
        program: ast.Program,
        provenance: tuple[str, ...] | list[str],
        graph: SourceDependencyGraph,
        *,
        external_symbol_files: Mapping[str, Iterable[str]] | None = None,
        tag_owner_files: Iterable[str] | None = None,
        disabled_prelude_files: Iterable[str] = (),
    ) -> None:
        self.program = program
        self.provenance = provenance
        self.graph = graph
        self.external_symbol_files = external_symbol_files or {}
        # The prelude modules --no-stdlib left out, for the failure message.
        self.disabled_prelude_files = frozenset(
            SourceDependencyGraph.canonical_file(path) for path in disabled_prelude_files
        )
        # The files whose types can own a C tag. A compiler's program is
        # exactly its sources; an editor composes the whole stdlib for
        # completion and names the files the active program really contains.
        self.tag_owner_files = (
            None
            if tag_owner_files is None
            else frozenset(SourceDependencyGraph.canonical_file(path) for path in tag_owner_files)
        )
        self.package_access = PackageImportPolicy()
        # Set by failures(): a program file wrote a name that nothing declares
        # and that has the shape of a qualified type name.
        self.saw_qualified_spelling = False

    @staticmethod
    def _decl_name(declaration: Any) -> str:
        if isinstance(declaration, ast.TypedefDecl):
            return declaration.alias
        return getattr(declaration, "name", "")

    def _line_file(self, line: int) -> str | None:
        if 1 <= line <= len(self.provenance):
            return self.provenance[line - 1]
        return None

    def _declaration_file(self, declaration: Any) -> str | None:
        """Resolve provenance, falling back to native per-file AST metadata."""

        return self._line_file(getattr(declaration, "line", 0)) or getattr(
            declaration,
            "source_file",
            None,
        )

    def _symbol_files(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """Map each name to its declaring files: every symbol, and separately
        the types this program declares. A C tag (`struct X`) resolves only
        among the latter: the external symbol index may name a stdlib module
        that is not in the program, and a header's own `struct Timer` is not
        the stdlib's Timer. A generic class or interface owns no C tag (its C
        names are mangled per instance), so it is never a tag's owner."""
        types: dict[str, set[str]] = {}
        symbols = {
            name: {SourceDependencyGraph.canonical_file(path) for path in paths}
            for name, paths in self.external_symbol_files.items()
        }
        for declaration in self.program.declarations:
            # SDK typedefs refine the target ABI, but must not privatize an
            # existing hosted name such as size_t to the importing module.
            # Ordinary source declarations and new SDK aliases remain scoped.
            if (
                isinstance(declaration, ast.TypedefDecl)
                and isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
                and HOSTED_ABI.owned_name(declaration.alias)
            ):
                continue
            if isinstance(declaration, ast.PreprocessorDirective):
                directive = SourceSymbolDirective.parse(declaration.text)
                name = directive.name if directive is not None and directive.operation == "define" else ""
            elif isinstance(declaration, _NAMED_DECLS):
                name = self._decl_name(declaration)
            else:
                continue
            source_file = self._declaration_file(declaration)
            if not source_file:
                continue
            canonical_file = SourceDependencyGraph.canonical_file(source_file)
            if name:
                symbols.setdefault(name, set()).add(canonical_file)
                if isinstance(declaration, ast.FunctionDecl) and declaration.dsp_mode in {"elementwise", "per_track"}:
                    symbols.setdefault(f"{name}__dsp_gpu", set()).add(canonical_file)
                if (
                    isinstance(declaration, _TYPE_DECLS)
                    and not getattr(declaration, "generic_params", None)
                    and (self.tag_owner_files is None or canonical_file in self.tag_owner_files)
                ):
                    types.setdefault(name, set()).add(canonical_file)
            if isinstance(declaration, ast.EnumDecl):
                for value in declaration.values:
                    if value.name:
                        symbols.setdefault(value.name, set()).add(canonical_file)
            elif isinstance(declaration, ast.RichEnumDecl):
                for variant in declaration.variants:
                    if variant.name:
                        symbols.setdefault(variant.name, set()).add(canonical_file)
        return symbols, types

    @staticmethod
    def _macro_references(declaration: ast.PreprocessorDirective) -> list[ImportReference]:
        directive = SourceSymbolDirective.parse(declaration.text)
        if directive is None:
            return []
        members = set(directive.replacement_member_identifiers())
        return [
            ImportReference(name, declaration.line or 1, declaration.col or 1)
            for name in directive.replacement_identifiers()
            if name not in members
        ]

    def _top_level_value_names(self) -> frozenset[str]:
        names: set[str] = set()
        for declaration in self.program.declarations:
            if isinstance(declaration, (ast.FunctionDecl, ast.VarDeclStmt)) and declaration.name:
                names.add(declaration.name)
            elif isinstance(declaration, ast.EnumDecl):
                for value in declaration.values:
                    if value.name:
                        names.add(value.name)
        return frozenset(names)

    def _references(
        self,
        declaration,
        known_types: frozenset[str] = frozenset(),
        top_level_values: frozenset[str] = frozenset(),
    ) -> list[ImportReference]:
        if isinstance(declaration, ast.PreprocessorDirective):
            return self._macro_references(declaration)
        collector = ImportReferenceCollector(
            set(getattr(declaration, "generic_params", ())),
            known_types=known_types,
            top_level_values=top_level_values,
        )
        collector.visit(declaration)
        return collector.refs

    @staticmethod
    def _binds_to_compiler_owned_hosted_symbol(
        declaration: Any,
        reference: ImportReference,
    ) -> bool:
        """Keep authenticated stdlib references bound to the hosted ABI.

        Source functions may intentionally shadow hosted names, but compiler
        stdlib internals retain their canonical hosted binding.  Visibility
        must make the same provenance-sensitive decision as semantic analysis
        instead of treating the user shadow as the referenced declaration.
        """

        return CompilerStdlibSource.authenticated(
            getattr(declaration, "source_file", None),
        ) and HOSTED_ABI.owned_name(reference.name)

    def failures(
        self,
        *,
        active_file: str | None = None,
    ) -> list[ImportVisibilityFailure]:
        """Return structured references hidden by missing imports."""

        symbol_files, type_files = self._symbol_files()
        known_types = frozenset(type_files)
        top_level_values = self._top_level_value_names()
        reachable_cache: dict[str, set[str]] = {}
        failures: list[ImportVisibilityFailure] = []
        canonical_active = SourceDependencyGraph.canonical_file(active_file) if active_file is not None else None

        for declaration in self.program.declarations:
            if not isinstance(declaration, _REFERENCE_DECLS):
                continue
            # SDK declaration types are checked by the native reader. Method
            # unions may contribute types from several native module owners;
            # that does not create missing imports in the first class owner.
            # Generated ordinary Input classes still undergo normal visibility.
            if isinstance(getattr(declaration, "source_file", None), NativeHeaderSource):
                continue
            source_file = self._declaration_file(declaration)
            if source_file is None:
                continue
            display_file = os.path.abspath(source_file)
            canonical_file = SourceDependencyGraph.canonical_file(source_file)
            # Every generic's marks, not only the active file's: the analyzer
            # checks the whole program, so an editor check must see them too.
            self._record_visible_type_parameters(
                declaration, symbol_files, lambda file=canonical_file: self._reachable(file, reachable_cache)
            )
            if canonical_active is not None and canonical_file != canonical_active:
                continue
            reachable = self._reachable(canonical_file, reachable_cache)

            seen_refs: set[ImportReference] = set()
            for reference in self._references(declaration, known_types, top_level_values):
                if reference in seen_refs:
                    continue
                seen_refs.add(reference)
                if self._binds_to_compiler_owned_hosted_symbol(
                    declaration,
                    reference,
                ):
                    continue
                declaring = (type_files if reference.tag else symbol_files).get(reference.name)
                if not declaring:
                    # A name nothing declares that reads like a qualified type
                    # (`audio__Thing`): the naming pass resolves it afterwards.
                    if reference.name.rfind("__") > 0 and not CompilerStdlibSource.authenticated(
                        getattr(declaration, "source_file", None)
                    ):
                        self.saw_qualified_spelling = True
                    continue
                if declaring & reachable:
                    continue
                failures.append(
                    ImportVisibilityFailure(
                        name=reference.name,
                        source_file=display_file,
                        owner_file=sorted(declaring)[0],
                        line=reference.line,
                        col=reference.col,
                        prelude_disabled=bool(declaring & self.disabled_prelude_files),
                    )
                )
        return failures

    def _reachable(self, canonical_file: str, cache: dict[str, set[str]]) -> set[str]:
        """The files `canonical_file` may reference, computed once per file."""
        if canonical_file not in cache:
            cache[canonical_file] = {
                owner
                for owner in self.graph.visibility_reachable(canonical_file)
                if self.package_access.permits_reference(canonical_file, owner)
            }
        return cache[canonical_file]

    @staticmethod
    def _record_visible_type_parameters(declaration, symbol_files, reachable_from) -> None:
        """Mark which type-parameter names of a generic also name a top-level
        symbol its file can see. Inside the generic such a name means the
        parameter, so the analyzer refuses one that would hide a struct the
        generic could otherwise reach (r13); a symbol the file cannot see is
        never hidden. Unmarked generics (no strict visibility) are treated as
        seeing every symbol."""
        owners = [declaration]
        if isinstance(declaration, ast.ClassDecl):
            owners.extend(member for member in declaration.members if isinstance(member, ast.MethodDecl))
        for owner in owners:
            if not isinstance(owner, (ast.ClassDecl, ast.InterfaceDecl, ast.MethodDecl)):
                continue
            # Reachability is computed only for a parameter named like a symbol.
            named = [name for name in owner.generic_params or () if name in symbol_files]
            owner.visible_type_parameters = frozenset(name for name in named if symbol_files[name] & reachable_from())

    def check(self, *, active_file: str | None = None) -> list[tuple[str, int, int]]:
        """Return visibility failures as ``(message, line, col)`` tuples."""

        return [failure.as_diagnostic() for failure in self.failures(active_file=active_file)]


@dataclass(slots=True)
class _QualifiedOwner:
    """One declaration of a type name that a qualified name can reach."""

    declaration: Any
    file: str
    stdlib: bool
    # The name the declaration has in the program: its own, unless renamed.
    name: str
    manifest: str | None = None
    qualifier: str = ""


class PackageQualifiedTypes:
    """Give same-named types from different packages distinct program names.

    A program compiles into one C namespace, so two packages that each
    declare `class Thing` used to be a duplicate. Each such declaration
    outside the standard library is renamed `<package>__Thing`, and every
    reference is rewritten to the declaration its file means: the one in its
    own file, else the one it imports directly, else the one in its own
    package, else the only one it can reach. A reference that still fits two
    declarations is an error, and the qualified name written out
    (`audio__Thing`, or `Library__Thing` for the standard library's) says
    which one is meant. Standard library declarations keep their plain
    names, because their syntax trees and archives are shared between
    programs. A name declared once is never renamed, so a program without a
    collision compiles to the same C as before.
    """

    _DECLARATIONS = (ast.ClassDecl, ast.InterfaceDecl, ast.RichEnumDecl)
    # How a qualified name spells the standard library.
    STDLIB_QUALIFIER = "Library"

    def __init__(self, checker: ImportVisibilityChecker) -> None:
        self._checker = checker
        self._program = checker.program
        self._packages = checker.package_access
        self._names: dict[str, str] = {}
        self._direct: dict[str, set[str]] = {}
        self._declared: dict[str, list[_QualifiedOwner]] = {}
        self._colliding: dict[str, list[_QualifiedOwner]] = {}
        # Every rename apply() made, as text: one line per declaration and
        # one per file and name it bound. "" when nothing was renamed.
        self.summary = ""
        # The file each error apply() returned belongs to, in the same order,
        # so an editor can show only the active file's.
        self.error_files: list[str] = []

    @staticmethod
    def identifier(text: str) -> str:
        """`text` with every character a C identifier cannot hold replaced by `_`."""

        safe = "".join(char if char.isascii() and (char.isalnum() or char == "_") else "_" for char in text)
        return f"_{safe}" if not safe or safe[0].isdigit() else safe

    def _index(self) -> None:
        """Find every type declaration by name, and the names several files declare."""

        for declaration in self._program.declarations:
            if not isinstance(declaration, self._DECLARATIONS) or not declaration.name:
                continue
            origin = getattr(declaration, "source_file", None)
            if isinstance(origin, NativeHeaderSource):
                continue
            source_file = self._checker._declaration_file(declaration)
            if not source_file:
                continue
            self._declared.setdefault(declaration.name, []).append(
                _QualifiedOwner(
                    declaration=declaration,
                    file=SourceDependencyGraph.canonical_file(source_file),
                    stdlib=CompilerStdlibSource.authenticated(origin),
                    name=declaration.name,
                )
            )
        for name, owners in self._declared.items():
            # Two declarations in one file, or two in the standard library,
            # stay the duplicate the analyzer reports.
            if len({owner.file for owner in owners}) == len(owners) > 1 and sum(owner.stdlib for owner in owners) <= 1:
                self._colliding[name] = owners

    def _package_name(self, manifest: str | None) -> str:
        if manifest is None:
            return ""
        if manifest not in self._names:
            self._names[manifest] = self._packages.manifest_name(manifest)
        return self._names[manifest]

    def _qualify(self, owner: _QualifiedOwner) -> None:
        """Work out the qualifier a declaration's package gives it."""

        if owner.stdlib or owner.qualifier:
            return
        owner.manifest = self._packages.manifest_of(owner.file)
        package = self._package_name(owner.manifest)
        owner.qualifier = self.identifier(package or os.path.basename(os.path.dirname(owner.file)))

    def _with_module(self, owner: _QualifiedOwner) -> str:
        stem = os.path.splitext(os.path.basename(owner.file))[0]
        return self.identifier(f"{owner.qualifier}_{stem}")

    def _name_owners(self, name: str, owners: list[_QualifiedOwner], taken: set[str]) -> str | None:
        """Choose each renamed declaration's program name, or say why none fits."""

        renamed = [owner for owner in owners if not owner.stdlib]
        for owner in renamed:
            self._qualify(owner)
        qualifiers = [owner.qualifier for owner in renamed]
        for owner in renamed:
            if qualifiers.count(owner.qualifier) > 1:
                # Two modules of one package: the module tells them apart.
                owner.qualifier = self._with_module(owner)
            owner.name = f"{owner.qualifier}__{name}"
        chosen = [owner.name for owner in renamed]
        for candidate in chosen:
            if chosen.count(candidate) > 1 or candidate in taken:
                return (
                    f"'{name}' is declared in several modules and the name '{candidate}' "
                    "cannot tell them apart; rename one of the declarations"
                )
        return None

    def _described(self, owner: _QualifiedOwner) -> str:
        if owner.stdlib:
            return "the standard library"
        package = self._package_name(owner.manifest)
        if package:
            return f"package '{package}'"
        return f"'{os.path.basename(os.path.dirname(owner.file))}/{os.path.basename(owner.file)}'"

    def _candidates(
        self, owners: list[_QualifiedOwner], source_file: str, reachable: set[str]
    ) -> list[_QualifiedOwner]:
        """The declarations of one name a reference in `source_file` could mean.

        Narrowed to the closest tier that holds any: one entry is the answer,
        several are the rivals of an ambiguity, none is no match.
        """

        visible = [owner for owner in owners if owner.file in reachable]
        manifest = self._packages.manifest_of(source_file)
        direct = self._direct.get(source_file, set())
        tiers = (
            [owner for owner in visible if owner.file == source_file],
            [owner for owner in visible if owner.file in direct],
            [owner for owner in visible if not owner.stdlib and manifest is not None and owner.manifest == manifest],
        )
        for tier in tiers:
            if tier:
                return tier
        return visible

    def _spelled(self, written: str) -> list[_QualifiedOwner]:
        """The declarations a written qualified name (`audio__Thing`) names."""

        cut = written.rfind("__")
        qualifier, name = written[:cut], written[cut + 2 :]
        owners = self._declared.get(name, [])
        if not qualifier or not name or (len(owners) > 1 and name not in self._colliding):
            return []
        named = []
        for owner in owners:
            if owner.stdlib:
                if qualifier == self.STDLIB_QUALIFIER:
                    named.append(owner)
                continue
            if name in self._colliding:
                if owner.name == written:
                    named.append(owner)
                continue
            self._qualify(owner)
            if qualifier in (owner.qualifier, self._with_module(owner)):
                named.append(owner)
        return named

    def _ambiguous(self, name: str, rivals: list[_QualifiedOwner]) -> str:
        described = sorted({self._described(owner) for owner in rivals})
        return (
            f"'{name}' is ambiguous here: {' and '.join(described)} each declare it and this file can use "
            "both; write the qualified name, such as '" + self._qualified_spelling(rivals[0]) + "'"
        )

    def _qualified_spelling(self, owner: _QualifiedOwner) -> str:
        if owner.stdlib:
            return f"{self.STDLIB_QUALIFIER}__{owner.declaration.name}"
        return owner.name

    def needed(self) -> bool:
        """Whether apply() has anything to rename or check in this program."""

        self._index()
        return bool(self._colliding) or self._checker.saw_qualified_spelling

    def apply(self) -> list[tuple[str, int, int]]:
        """Rename colliding declarations and their references; return any failures."""

        self.error_files = []
        self._index()
        if not self._colliding and not self._checker.saw_qualified_spelling:
            return []
        errors: list[tuple[str, int, int]] = []
        taken = {
            self._checker._decl_name(declaration)
            for declaration in self._program.declarations
            if isinstance(declaration, _NAMED_DECLS)
        }
        for name in sorted(self._colliding):
            failure = self._name_owners(name, self._colliding[name], taken)
            if failure is not None:
                first = self._colliding[name][0]
                errors.append((failure, first.declaration.line, first.declaration.col))
                self.error_files.append(first.file)
        if errors:
            return errors
        for source, dependency in self._checker.graph.iter_edges():
            self._direct.setdefault(SourceDependencyGraph.canonical_file(source), set()).add(
                SourceDependencyGraph.canonical_file(dependency.target)
            )

        _symbol_files, type_files = self._checker._symbol_files()
        known_types = frozenset(type_files)
        top_level_values = self._checker._top_level_value_names()
        reachable_cache: dict[str, set[str]] = {}
        renames: list[tuple[RenameSite, str]] = []
        bound: set[str] = set()
        for declaration in self._program.declarations:
            if not isinstance(declaration, _NAMED_DECLS):
                continue
            origin = getattr(declaration, "source_file", None)
            # Standard library and SDK declarations never name a program's own types.
            if isinstance(origin, NativeHeaderSource) or CompilerStdlibSource.authenticated(origin):
                continue
            source_file = self._checker._declaration_file(declaration)
            if not source_file:
                continue
            canonical_file = SourceDependencyGraph.canonical_file(source_file)
            reachable = self._checker._reachable(canonical_file, reachable_cache)
            collector = ImportReferenceCollector(
                set(getattr(declaration, "generic_params", ())),
                known_types=known_types,
                top_level_values=top_level_values,
            )
            collector.record_sites = True
            collector.visit(declaration)
            # The first place this declaration writes each name it cannot resolve.
            failed: dict[str, tuple[int, int, str]] = {}
            for site in collector.sites:
                reference = site.reference
                written = reference.name
                message = ""
                meant: list[_QualifiedOwner] = []
                if written in self._colliding:
                    meant = self._candidates(self._colliding[written], canonical_file, reachable)
                    if len(meant) > 1:
                        message = self._ambiguous(written, meant)
                elif written.rfind("__") > 0 and written not in taken:
                    meant = self._spelled(written)
                    if len(meant) > 1:
                        message = self._ambiguous(written, meant)
                    elif meant and meant[0].file not in reachable:
                        message = (
                            f"'{meant[0].declaration.name}' is defined in {os.path.basename(meant[0].file)} but "
                            f"{os.path.basename(canonical_file)} does not import it"
                        )
                if message:
                    earlier = failed.get(written)
                    if earlier is None or (reference.line, reference.col) < earlier[:2]:
                        failed[written] = (reference.line, reference.col, message)
                elif len(meant) == 1 and meant[0].name != written:
                    renames.append((site, meant[0].name))
                    bound.add(f"{canonical_file}\t{written}\t{meant[0].name}")
            for line, col, message in sorted(failed.values()):
                errors.append((message, line, col))
                self.error_files.append(canonical_file)
        if errors:
            return errors
        for site, name in renames:
            site.rename(name)
        for name, owners in self._colliding.items():
            for owner in owners:
                if owner.stdlib:
                    continue
                for member in getattr(owner.declaration, "members", ()) or ():
                    if isinstance(member, ast.MethodDecl) and member.is_constructor and member.name == name:
                        member.name = owner.name
                owner.declaration.name = owner.name
                bound.add(f"{owner.file}\t{name}\t{owner.name}")
        self.summary = "".join(f"{line}\n" for line in sorted(bound))
        return []


__all__ = (
    "FrontendVisibilityError",
    "ImportReference",
    "ImportReferenceCollector",
    "ImportResolver",
    "ImportVisibilityChecker",
    "ImportVisibilityFailure",
    "PackageQualifiedTypes",
    "ResolutionFrame",
)
