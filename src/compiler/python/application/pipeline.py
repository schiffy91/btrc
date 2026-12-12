"""The ordered six-stage compiler pipeline."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from src.compiler.python.analyzer.types import NumericLiteralSemantics, TypeIdentity
from src.compiler.python.backend.gpu_shaders import GpuShaderEmitters, GpuTargetError
from src.compiler.python.backend.runtime_state import RuntimeUnitState
from src.compiler.python.ir.lowering.lowerer import IRLowerer
from src.compiler.python.ir.lowering.session import ModuleLoweringFacts
from src.compiler.python.ir.lowering.types import CodegenError

from ..abi.freestanding import FreestandingRuntime
from ..abi.hosted import HOSTED_ABI
from ..analyzer.analyzer import SemanticAnalyzer
from ..backend.c_emitter import CEmitter
from ..frontend.imports import FrontendVisibilityError
from ..frontend.native.models import NativeHeaderSource
from ..frontend.packages import (
    IncludeResolutionError,
    NativeGeneratedUnit,
    NativeLinkPlan,
    PackageManifestReader,
    PackageManifestValidator,
    PackageTarget,
)
from ..frontend.sources import (
    CompilerStdlibSource,
    ConditionalEnvironment,
    PreprocessorConditionalError,
    ResolvedSource,
    SourceResolver,
    StdlibRepository,
)
from ..frontend.stage import FrontendParseResult, FrontendStage
from ..ir.nodes import IRHelperDecl, IRInclude, IRMacroDef
from ..ir.optimization.optimizer import HostedAvailabilityError, IROptimizer, Stage5TranslationValidator
from ..ir.verifier import IRVerifier
from ..lexer.lexer import Lexer, LexerError
from ..parser.parser import ParseError, Parser
from ..runtime.catalog import RuntimeHelperCatalog
from ..syntax.ast.generated import Program
from .modules import (
    ForkedModuleUnitWorkers,
    ModuleUnitCompiler,
    ModuleUnitStore,
    ProgramInterface,
    StdlibArchivePartition,
)
from .results import (
    CompilerActionResult,
    CompilerDiagnostic,
    CompilerFailure,
    CompilerFailureKind,
    CompilerOptions,
    CompilerOutput,
    CompilerResult,
    FrontendResult,
)


class StdlibArchivePort(Protocol):
    """Persistence boundary required by the application archive workflow."""

    available: bool
    header_name: str

    def publish(
        self,
        out_dir: str,
        stdlib_source: str,
        header: str,
        implementation: str,
        metadata: dict,
        target: str,
    ) -> dict: ...

    def load(self, stdlib_dir: str, stdlib_source: str, target: str) -> dict: ...


class StdlibArchiveError(ValueError):
    """An archive port rejected or could not persist an application payload."""


class DisabledStdlibArchive:
    """Explicit non-persistent archive port used by an unconfigured library compiler."""

    available = False
    header_name = "btrc_stdlib.h"

    @staticmethod
    def publish(
        out_dir: str,
        stdlib_source: str,
        header: str,
        implementation: str,
        metadata: dict,
        target: str,
    ) -> dict:
        del out_dir, stdlib_source, header, implementation, metadata, target
        raise StdlibArchiveError("stdlib archive persistence is not configured")

    @staticmethod
    def load(stdlib_dir: str, stdlib_source: str, target: str) -> dict:
        del stdlib_dir, stdlib_source, target
        raise StdlibArchiveError("stdlib archive persistence is not configured")


class StdlibArchiveAdapter:
    """Adapt compiler IR to and from plain persisted stdlib archive values."""

    HELPER_GROUPS = MappingProxyType(
        {
            "error_state": frozenset({"__btrc_tls_state"}),
            "arc_runtime": frozenset(
                {
                    "__btrc_arc_lock_state",
                    "__btrc_arc_shutdown_state",
                    "__btrc_arc_snapshot_state",
                    "__btrc_arc_snapshot_gate_state",
                    "__btrc_arc_topology_state",
                    "__btrc_suspect_state",
                    "__btrc_suspect_capacity",
                    "__btrc_arc_reverse_state",
                    "__btrc_cycle_collector_state",
                    "__btrc_weak_state",
                    "__btrc_ui_destroy_state",
                }
            ),
            "string_registry": frozenset(
                {
                    "__btrc_string_registry",
                    "__btrc_string_registry_lock_state",
                    "__btrc_string_registry_lock",
                    "__btrc_string_registry_hash",
                    "__btrc_string_registry_slot",
                    "__btrc_string_registry_count",
                    "__btrc_string_registry_resize",
                    "__btrc_string_live_count",
                }
            ),
        }
    )
    HELPER_NAMES = frozenset().union(*HELPER_GROUPS.values())
    API_ROOTS = MappingProxyType(
        {
            "error_state": frozenset(
                {
                    "__btrc_error_raise",
                    "__btrc_error_caught",
                    "__btrc_error_unhandled",
                    "__btrc_error_guard",
                    "__btrc_arc_hook_guard",
                    "__btrc_error_reraise",
                }
            ),
            "arc_runtime": frozenset(
                {
                    "__btrc_arc_retain",
                    "__btrc_arc_retain_local",
                    "__btrc_arc_retain_edge",
                    "__btrc_arc_adopt_edge",
                    "__btrc_arc_unlink_edge",
                    "__btrc_arc_replace_edge",
                    "__btrc_arc_release",
                    "__btrc_arc_release_edge",
                    "__btrc_arc_release_acyclic",
                    "__btrc_arc_release_acyclic_local",
                    "__btrc_arc_release_stack",
                    "__btrc_arc_destroy_slot",
                    "__btrc_arc_destroy_edge",
                    "__btrc_arc_abandon",
                    "__btrc_arc_invalidate",
                    "__btrc_suspect",
                    "__btrc_collect_cycles",
                    "__btrc_poll_cycles",
                    "__btrc_flush_cycles",
                    "__btrc_arc_thread_state_cleanup",
                    "__btrc_cycle_state_cleanup",
                    "__btrc_arc_topology_begin",
                    "__btrc_arc_topology_complete",
                    "__btrc_arc_topology_cleanup",
                    "btrc_weak_retain",
                    "btrc_weak_release",
                    "btrc_weak_load",
                    "__btrc_weak_load_slot",
                    "btrc_weak_store",
                    "__btrc_weak_detach",
                    "btrc_current_thread_token",
                    "btrc_register_ui_destructor_dispatcher",
                    "btrc_clear_ui_destructor_dispatcher",
                    "btrc_destroy_on_ui_thread",
                }
            ),
            "string_registry": frozenset({"__btrc_string_retain", "__btrc_string_release", "__btrc_string_live_count"}),
        }
    )
    ARCHIVE_API_GROUPS = MappingProxyType(
        {"thread_handle": frozenset({"__btrc_thread_spawn", "__btrc_thread_join", "__btrc_thread_free"})}
    )
    ARCHIVE_API_NAMES = frozenset().union(*ARCHIVE_API_GROUPS.values())

    def __init__(
        self,
        repository: StdlibArchivePort,
        runtime_catalog: RuntimeHelperCatalog,
        emitter: CEmitter,
    ) -> None:
        self.repository = repository
        self.runtime_catalog = runtime_catalog
        self.emitter = emitter

    def publish(self, out_dir: str, module, stdlib_source: str, target: str) -> dict:
        """Publish the archive of one target row, by its canonical label."""
        shared, declarations = self.transform_module(module)
        header = self.emitter.emit_header(module, declarations)
        implementation = self.emitter.emit_impl(module, self.repository.header_name, set(shared))
        try:
            return self.repository.publish(
                out_dir,
                stdlib_source,
                header,
                implementation,
                self.metadata(module, shared),
                target,
            )
        except StdlibArchiveError:
            raise
        except (OSError, ValueError) as error:
            raise StdlibArchiveError(str(error)) from error

    def load_partition(self, program, archive_dir: str, stdlib_source: str, target: str) -> StdlibArchivePartition:
        """Load and validate a precompiled stdlib archive for module-unit partitioning."""
        try:
            manifest = self.repository.load(archive_dir, stdlib_source, target)
        except StdlibArchiveError:
            raise
        except (OSError, ValueError) as error:
            raise StdlibArchiveError(str(error)) from error
        self.reject_user_overrides(program, manifest)
        return StdlibArchivePartition.from_manifest(manifest, self.repository.header_name)

    def consume(self, module, program, archive_dir: str, stdlib_source: str, target: str) -> None:
        """Link an archive built for ``target``, the compile's canonical row label."""
        try:
            manifest = self.repository.load(archive_dir, stdlib_source, target)
        except StdlibArchiveError:
            raise
        except (OSError, ValueError) as error:
            raise StdlibArchiveError(str(error)) from error
        self.reject_user_overrides(program, manifest)
        self.partition(module, manifest)

    def reject_user_overrides(self, program, manifest: dict) -> None:
        provided = set(manifest["types"]) | set(manifest["functions"]) | set(manifest["global_decl_names"])
        conflicts = set()
        for declaration in program.declarations:
            name = getattr(declaration, "name", None)
            if not name or name not in provided:
                continue
            source_file = getattr(declaration, "source_file", None)
            if CompilerStdlibSource.authenticated(source_file):
                continue
            conflicts.add(name)
        if conflicts:
            names = ", ".join(sorted(conflicts))
            raise StdlibArchiveError(
                f"program overrides archive-provided stdlib declarations ({names}); compile without --stdlib"
            )

    def transform_module(self, module) -> tuple[list[str], dict[str, str]]:
        module.helper_decls, archive_helpers = self.complete_helpers(module.helper_decls)
        for header in sorted({h for helper in module.helper_decls for h in helper.required_headers}):
            declaration = IRInclude(header=header)
            if declaration not in module.preprocessor_decls:
                module.preprocessor_decls.append(declaration)
        exports = {
            function.name
            for function in module.function_defs
            if function.name.startswith("btrc_") or function.archive_export
        }
        for function in module.function_defs:
            if function.is_static and function.name in exports:
                function.is_static = False
        for declaration in module.function_decls:
            if declaration.is_static and declaration.name in exports:
                declaration.is_static = False

        shared = []
        declarations = {}
        for helper in module.helper_decls:
            if helper.name in archive_helpers:
                if helper.name in self.ARCHIVE_API_NAMES:
                    declarations[helper.name] = self.derive_archive_api_declarations(helper.c_source, helper.name)
                    helper.c_source = self.derive_archive_api_implementation(helper.c_source, helper.name)
                else:
                    declarations[helper.name] = self.derive_shared_declarations(helper.c_source)
                    helper.c_source = self.derive_shared_implementation(helper.c_source)
                shared.append(helper.name)
            else:
                declarations[helper.name] = self.inline_toplevel_functions(helper.c_source)
        return shared, declarations

    def partition(
        self,
        module,
        manifest: dict,
        header_include: str | None = None,
        *,
        include_index: int | None = None,
    ) -> int:
        if manifest["error_return"] is not True:
            raise StdlibArchiveError(
                "precompiled archive uses a different exception ABI; rebuild it for this compilation"
            )
        types = set(manifest["types"])
        functions = set(manifest["functions"])
        for ref, entry in module.archive_entry_refs or ():
            if entry in functions:
                ref.name = entry
        drop_named = types | functions
        function_declarations = set(manifest["function_declarations"])
        archive_macros = {self._macro_record_key(record) for record in manifest["macros"]}
        helpers = set(manifest.get("helpers", [])) | set(manifest["shared_helpers"])
        module.enum_defs = [
            entry
            for entry in module.enum_defs
            if (entry.name not in types)
            and not (entry.name is None and entry.values and all(value.name in types for value in entry.values))
        ]
        module.typedef_defs = [entry for entry in module.typedef_defs if entry.name not in types]
        module.tagged_union_defs = [entry for entry in module.tagged_union_defs if entry.name not in types]
        module.struct_defs = [entry for entry in module.struct_defs if entry.name not in types]
        module.function_defs = [entry for entry in module.function_defs if entry.name not in functions]
        module.struct_forwards = [entry for entry in module.struct_forwards if entry.name not in types]
        module.function_pointer_typedefs = [
            entry for entry in module.function_pointer_typedefs if entry.name not in types
        ]
        module.function_decls = [
            entry
            for entry in module.function_decls
            if entry.name not in drop_named and entry.name not in function_declarations
        ]
        module.preprocessor_decls = [
            declaration
            for declaration in module.preprocessor_decls
            if not (isinstance(declaration, IRMacroDef) and self._macro_key(declaration) in archive_macros)
        ]
        global_names = set(manifest["global_decl_names"])
        module.global_decls = [entry for entry in module.global_decls if entry.name not in global_names]
        module.helper_decls = [helper for helper in module.helper_decls if helper.name not in helpers]
        archive_include = IRInclude(
            header=header_include or self.repository.header_name,
            is_system=False,
        )
        if include_index is None:
            insert_at = next(
                (
                    index
                    for index, declaration in enumerate(module.preprocessor_decls)
                    if isinstance(declaration, IRInclude)
                ),
                len(module.preprocessor_decls),
            )
        else:
            insert_at = min(include_index, len(module.preprocessor_decls))
        module.preprocessor_decls.insert(insert_at, archive_include)
        return insert_at + 1

    def metadata(self, module, shared_helpers: list[str]) -> dict:
        return {
            "error_return": True,
            "effect_clauses": list(module.archive_error_clauses),
            "types": sorted(
                {entry.name for entry in module.enum_defs if entry.name is not None}
                | {value.name for entry in module.enum_defs if entry.name is None for value in entry.values}
                | {entry.name for entry in module.struct_forwards}
                | {entry.name for entry in module.function_pointer_typedefs}
                | {entry.name for entry in module.struct_defs}
                | {entry.name for entry in module.typedef_defs}
                | {entry.name for entry in module.tagged_union_defs}
            ),
            "functions": sorted(function.name for function in module.function_defs if not function.is_static),
            "function_declarations": sorted(
                declaration.name for declaration in module.function_decls if not declaration.is_static
            ),
            "macros": [
                self._macro_record(declaration)
                for declaration in module.preprocessor_decls
                if isinstance(declaration, IRMacroDef)
            ],
            "helpers": sorted(helper.name for helper in module.helper_decls),
            "global_decl_names": sorted(
                declaration.name for declaration in module.global_decls if not declaration.is_static
            ),
            "shared_helpers": sorted(shared_helpers),
        }

    def complete_helpers(self, helper_decls: list) -> tuple[list, frozenset[str]]:
        roots = {helper.name for helper in helper_decls}
        if not any(roots & group for group in self.HELPER_GROUPS.values()):
            return helper_decls, frozenset()
        completed = set(roots)
        while True:
            declarations = [
                IRHelperDecl.from_runtime(definition) for definition in self.runtime_catalog.definitions_for(completed)
            ]
            reachable = {helper.name for helper in declarations}
            active = {name for name, group in self.HELPER_GROUPS.items() if reachable & group}
            # The archive's thread API is part of its public runtime surface
            # whenever the ARC runtime ships, even when no stdlib module spawns
            # a thread itself: consumers link workers against it.
            active_apis = set(self.ARCHIVE_API_GROUPS) if active else set()
            required: set[str] = set()
            for name in active:
                required.update(self.HELPER_GROUPS[name])
                required.update(self.API_ROOTS[name])
            for name in active_apis:
                required.update(self.ARCHIVE_API_GROUPS[name])
            if required <= completed:
                return declarations, frozenset(required & reachable)
            completed.update(required)

    def split_toplevel_units(self, source: str) -> list[str]:
        return RuntimeUnitState.split_toplevel_units(source)

    def function_definition_prototype(self, unit: str) -> str | None:
        return RuntimeUnitState.function_definition_prototype(unit)

    def externize_toplevel(self, text: str) -> str:
        output = []
        for line in text.split("\n"):
            if line.startswith("static inline "):
                output.append(line[len("static inline ") :])
            elif line.startswith("static "):
                output.append(line[len("static ") :])
            else:
                output.append(line)
        return "\n".join(output)

    def inline_toplevel_functions(self, source: str) -> str:
        output = []
        for unit in self.split_toplevel_units(source):
            if self.function_definition_prototype(unit) is not None:
                lines = unit.split("\n")
                for index, line in enumerate(lines):
                    if line.startswith("static inline "):
                        break
                    signature = line.split("{", 1)[0]
                    if line.startswith("static ") and "(" in signature and "=" not in signature:
                        lines[index] = "static inline " + line[len("static ") :]
                        break
                unit = "\n".join(lines)
            output.append(unit)
        return "\n".join(output)

    def derive_shared_declarations(self, source: str) -> str:
        output = []
        for unit in self.split_toplevel_units(source):
            if unit.lstrip().startswith(("typedef", "#")):
                output.append(unit)
                continue
            prototype = self.function_definition_prototype(unit)
            if prototype is not None:
                output.append(self.externize_toplevel(prototype))
                continue
            declaration = self.externize_toplevel(unit).rstrip().rstrip(";")
            initializer = RuntimeUnitState.code_index(declaration, "=")
            if initializer != -1:
                declaration = declaration[:initializer].rstrip()
            if declaration.lstrip().startswith(("extern ", "extern\t")):
                output.append(f"{declaration};")
            else:
                output.append(f"extern {declaration};")
        return "\n".join(output)

    def derive_shared_implementation(self, source: str) -> str:
        return "\n".join(
            self.externize_toplevel(unit)
            for unit in self.split_toplevel_units(source)
            if not unit.lstrip().startswith("typedef")
        )

    def derive_archive_api_declarations(self, source: str, public_name: str) -> str:
        output = []
        for unit in self.split_toplevel_units(source):
            if unit.lstrip().startswith(("typedef", "#")):
                output.append(unit)
            elif self._defines_function(unit, public_name):
                prototype = self.function_definition_prototype(unit)
                assert prototype is not None
                output.append(self.externize_toplevel(prototype))
        return "\n".join(output)

    def derive_archive_api_implementation(self, source: str, public_name: str) -> str:
        output = []
        for unit in self.split_toplevel_units(source):
            if unit.lstrip().startswith("typedef"):
                continue
            output.append(self.externize_toplevel(unit) if self._defines_function(unit, public_name) else unit)
        return "\n".join(output)

    def _defines_function(self, unit: str, name: str) -> bool:
        prototype = self.function_definition_prototype(unit)
        return prototype is not None and f"{name}(" in "".join(prototype.split())

    @staticmethod
    def _macro_record(macro) -> dict:
        return {
            "name": macro.name,
            "params": None if macro.params is None else list(macro.params),
            "replacement": macro.replacement,
        }

    @staticmethod
    def _macro_key(macro) -> tuple:
        return macro.name, None if macro.params is None else tuple(macro.params), macro.replacement

    @staticmethod
    def _macro_record_key(record: dict) -> tuple:
        return record["name"], None if record["params"] is None else tuple(record["params"]), record["replacement"]


class PackageArchivePort(Protocol):
    """Persistence boundary required by the precompiled package archive workflow."""

    available: bool

    def publish(
        self,
        out_dir: str,
        package_name: str,
        package_root: str,
        source_entries: dict[str, str],
        header: str,
        implementation: str,
        link_plan_json: str,
        metadata: dict,
        target: str,
    ) -> dict: ...

    def load(self, archive_dir: str, target: str) -> dict: ...


class DisabledPackageArchive:
    """Explicit non-persistent package archive port used by an unconfigured library compiler."""

    available = False

    @staticmethod
    def publish(
        out_dir: str,
        package_name: str,
        package_root: str,
        source_entries: dict[str, str],
        header: str,
        implementation: str,
        link_plan_json: str,
        metadata: dict,
        target: str,
    ) -> dict:
        del out_dir, package_name, package_root, source_entries, header, implementation, link_plan_json, metadata
        del target
        raise StdlibArchiveError("package archive persistence is not configured")

    @staticmethod
    def load(archive_dir: str, target: str) -> dict:
        del archive_dir, target
        raise StdlibArchiveError("package archive persistence is not configured")


class PackageArchiveAdapter:
    """Adapt compiler IR to and from persisted user-package archive payloads."""

    def __init__(
        self,
        repository: PackageArchivePort,
        stdlib_adapter: StdlibArchiveAdapter,
        freestanding_runtime: FreestandingRuntime,
        emitter: CEmitter,
    ) -> None:
        self.repository = repository
        self.stdlib_adapter = stdlib_adapter
        self.freestanding_runtime = freestanding_runtime
        self.emitter = emitter

    def publish(
        self,
        out_dir: str,
        package_name: str,
        package_root: str,
        exports: list[str],
        source_entries: dict[str, str],
        module,
        native_plan: NativeLinkPlan,
        target: str,
        *,
        blocking_effects: Mapping[str, str] | None = None,
    ) -> dict:
        """Transform, emit, and publish one precompiled user-package archive."""
        shared, declarations = self.transform_module(module)
        header_name = f"{package_name}.h"
        guard_name = f"BTRC_PKG_{package_name.upper()}_H"
        header = self.emitter.emit_header(
            module,
            declarations,
            guard_name=guard_name,
            export_all_globals=True,
            include_def_prototypes=True,
        )
        implementation = self.emitter.emit_impl(
            module,
            header_name,
            set(shared),
            export_kernels=True,
        )
        plan_dict = native_plan.as_dict()
        metadata = {
            **self.stdlib_adapter.metadata(module, shared),
            "blocking_effects": sorted(f"{label}\t{category}" for label, category in (blocking_effects or {}).items()),
            "exports": sorted(exports),
            "gpu_kernels": sorted(entry.c_name for entry in module.gpu_module.entries) if module.gpu_module else [],
            "native_units": sorted({os.path.realpath(unit["path"]) for unit in plan_dict["units"]}),
            "generated_units": sorted(unit.name for unit in native_plan.generated_units),
        }
        try:
            return self.repository.publish(
                out_dir,
                package_name,
                package_root,
                source_entries,
                header,
                implementation,
                native_plan.canonical_json(),
                metadata,
                target,
            )
        except StdlibArchiveError:
            raise
        except (OSError, ValueError) as error:
            raise StdlibArchiveError(str(error)) from error

    def consume(
        self,
        module,
        program,
        archive_dir: str,
        target: str,
        *,
        include_index: int | None = None,
    ) -> int:
        """Partition ``module`` against one verified precompiled package archive."""
        try:
            manifest = self.repository.load(archive_dir, target)
        except StdlibArchiveError:
            raise
        except (OSError, ValueError) as error:
            raise StdlibArchiveError(str(error)) from error
        self.reject_user_overrides(program, manifest)
        next_index = self.stdlib_adapter.partition(
            module,
            manifest,
            header_include=manifest["header_name"],
            include_index=include_index,
        )
        # The archive defines the descriptors of its own entry points; this
        # unit declares them.
        module.external_gpu_entries.update(manifest["gpu_kernels"])
        return next_index

    def load_blocking_effects(self, archive_dirs: tuple[str, ...], target: str) -> dict[str, str]:
        """Collect inferred blocking effect summaries exported by precompiled package archives."""
        effects: dict[str, str] = {}
        for archive_dir in archive_dirs:
            try:
                manifest = self.repository.load(archive_dir, target)
            except StdlibArchiveError, OSError, ValueError:
                continue
            for entry in manifest.get("blocking_effects", ()):
                label, sep, category = entry.partition("\t")
                if sep and label and category:
                    effects[label] = category
        return effects

    def reject_user_overrides(self, program, manifest: dict) -> None:
        provided = set(manifest["types"]) | set(manifest["functions"]) | set(manifest["global_decl_names"])
        package_root = os.path.realpath(manifest["package_root"])
        archive_sources = {os.path.normcase(os.path.realpath(path)) for path in manifest["source_files"]}
        conflicts = set()
        for declaration in program.declarations:
            name = getattr(declaration, "name", None)
            if not name or name not in provided:
                continue
            source_file = getattr(declaration, "source_file", None)
            if CompilerStdlibSource.authenticated(source_file) or isinstance(source_file, NativeHeaderSource):
                continue
            if isinstance(source_file, str):
                canonical = os.path.realpath(source_file)
                if os.path.normcase(canonical) in archive_sources:
                    continue
                try:
                    if os.path.commonpath((package_root, canonical)) == package_root:
                        continue
                except ValueError:
                    pass
            conflicts.add(name)
        if conflicts:
            names = ", ".join(sorted(conflicts))
            package_name = manifest["package"]
            raise StdlibArchiveError(
                f"program overrides archive-provided '{package_name}' declarations ({names}); "
                "compile without --package-archive or rename the conflicting symbols"
            )

    def transform_module(self, module) -> tuple[list[str], dict[str, str]]:
        if any(function.name == "main" for function in module.function_defs):
            raise StdlibArchiveError(
                "package archive cannot define 'main'; exclude executable entrypoints from package.exports"
            )
        module.helper_decls, archive_helpers = self.stdlib_adapter.complete_helpers(module.helper_decls)
        IROptimizer.materialize_runtime_dependencies(module, self.freestanding_runtime)
        exports = {
            function.name
            for function in module.function_defs
            if function.archive_export or not IROptimizer.is_unit_local_adapter(function.name)
        }
        for function in module.function_defs:
            if function.is_static and function.name in exports:
                function.is_static = False
        for declaration in module.function_decls:
            if declaration.is_static and declaration.name in exports:
                declaration.is_static = False
        for declaration in module.global_decls:
            if declaration.is_static and not declaration.is_extern and not declaration.name.endswith("_arc_type_stack"):
                declaration.is_static = False

        shared = []
        declarations = {}
        for helper in module.helper_decls:
            if helper.name in archive_helpers:
                if helper.name in self.stdlib_adapter.ARCHIVE_API_NAMES:
                    declarations[helper.name] = self.stdlib_adapter.derive_archive_api_declarations(
                        helper.c_source, helper.name
                    )
                    helper.c_source = self.stdlib_adapter.derive_archive_api_implementation(
                        helper.c_source, helper.name
                    )
                else:
                    declarations[helper.name] = self.stdlib_adapter.derive_shared_declarations(helper.c_source)
                    helper.c_source = self.stdlib_adapter.derive_shared_implementation(helper.c_source)
                shared.append(helper.name)
            else:
                declarations[helper.name] = self.stdlib_adapter.inline_toplevel_functions(helper.c_source)
        return shared, declarations


class ForkedFunctionMap:
    """Run a read-only per-function analysis on forked worker processes.

    The workers are forked from the owner as the program stands, copy-on-write,
    as the module-unit workers are. Worker ``k`` of ``n`` answers functions
    ``k, k + n, k + 2n, ...`` and sends the answers back; they are returned in
    function order, so the result is the same for every worker count. A
    worker stops at its first function that raises, and the owner raises the
    error of the first such function in function order, as one process would.
    With fewer than two workers' worth of functions, or where no worker can
    be forked, the analysis runs in this process.
    """

    # Below this many functions per worker, a fork costs more than it saves.
    MINIMUM_FUNCTIONS_PER_WORKER = 64

    def __init__(self, jobs: int) -> None:
        self.jobs = jobs

    def __call__(self, functions: Sequence[object], analyze: Callable[[object], object]) -> list[object]:
        count = min(self.jobs, len(functions) // self.MINIMUM_FUNCTIONS_PER_WORKER)
        workers = (
            ForkedModuleUnitWorkers.start(count, lambda request: self._answer(functions, analyze, request["indices"]))
            if count > 1
            else None
        )
        if workers is None:
            return [analyze(function) for function in functions]
        answers: list[object] = [None] * len(functions)
        failures: dict[int, Exception] = {}
        try:
            for worker in range(count):
                workers.send(worker, {"indices": range(worker, len(functions), count)})
            for _ in range(count):
                worker, reply = workers.await_reply()
                for index, answer in zip(range(worker, len(functions), count), reply["answers"], strict=False):
                    answers[index] = answer
                if reply["failed"] is not None:
                    failures[reply["failed"]] = reply["error"]
            workers.close()
        except BaseException:
            workers.terminate()
            raise
        if failures:
            raise failures[min(failures)]
        return answers

    @staticmethod
    def _answer(functions: Sequence[object], analyze: Callable[[object], object], indices: range) -> dict:
        """A worker's answers for ``indices``, up to the first that raises."""
        answers: list[object] = []
        for index in indices:
            try:
                answers.append(analyze(functions[index]))
            except Exception as error:  # raised by the owner, in function order
                return {"answers": answers, "failed": index, "error": error}
        return {"answers": answers, "failed": None, "error": None}


class CompilationPipeline:
    """Compose and orchestrate source, syntax, semantic, IR, and C stages."""

    def __init__(
        self,
        *,
        frontend: FrontendStage | None = None,
        resolver: SourceResolver | None = None,
        archive_repository: StdlibArchivePort | None = None,
        package_archive_repository: PackageArchivePort | None = None,
        numeric_literals: NumericLiteralSemantics | None = None,
        type_identity: TypeIdentity | None = None,
        runtime_catalog: RuntimeHelperCatalog | None = None,
        freestanding_runtime: FreestandingRuntime | None = None,
    ) -> None:
        if frontend is not None and resolver is not None and frontend.resolver is not resolver:
            raise ValueError("CompilationPipeline frontend and resolver must share one owner")
        stdlib = (
            frontend.stdlib
            if frontend is not None
            else (resolver.stdlib if resolver is not None else StdlibRepository())
        )
        self.type_identity = type_identity if type_identity is not None else TypeIdentity()
        self.runtime_catalog = runtime_catalog or RuntimeHelperCatalog()
        self.freestanding_runtime = freestanding_runtime or FreestandingRuntime()
        self.frontend = frontend or FrontendStage(
            stdlib,
            resolver=resolver,
        )
        # An injected semantics types every compile; otherwise each compile's
        # selected target row does (platform-target-contract.md §1.8).
        self.numeric_literals = numeric_literals
        self._target_literals: dict[str, NumericLiteralSemantics] = {}
        repository = archive_repository if archive_repository is not None else DisabledStdlibArchive()
        self.stdlib_archive = StdlibArchiveAdapter(
            repository,
            self.runtime_catalog,
            CEmitter(),
        )
        pkg_repository = (
            package_archive_repository if package_archive_repository is not None else DisabledPackageArchive()
        )
        self.package_archive = PackageArchiveAdapter(
            pkg_repository,
            self.stdlib_archive,
            self.freestanding_runtime,
            CEmitter(),
        )

    @staticmethod
    def _timed(profile: dict[str, float] | None, label: str, start: float) -> None:
        if profile is not None:
            profile[label] = time.perf_counter() - start

    def _literal_semantics(self, target: PackageTarget | None) -> NumericLiteralSemantics:
        if self.numeric_literals is not None:
            return self.numeric_literals
        row = target.row if target is not None else None
        key = row.label if row is not None else ""
        semantics = self._target_literals.get(key)
        if semantics is None:
            semantics = NumericLiteralSemantics.for_target(row)
            self._target_literals[key] = semantics
        return semantics

    def _new_analyzer(self, target: PackageTarget | None = None) -> SemanticAnalyzer:
        return SemanticAnalyzer(
            numeric_literals=self._literal_semantics(target),
            type_identity=self.type_identity,
            runtime_catalog=self.runtime_catalog,
        )

    @staticmethod
    def _analyzer_diagnostics(analyzed) -> tuple[CompilerDiagnostic, ...]:
        diagnostics = [
            CompilerDiagnostic(
                diagnostic.message,
                diagnostic.line,
                diagnostic.col,
                diagnostic.severity,
                diagnostic.file,
            )
            for diagnostic in analyzed.diags
        ]
        diagnosed_errors = sum(diagnostic.severity == "error" for diagnostic in analyzed.diags)
        diagnosed_warnings = sum(diagnostic.severity == "warning" for diagnostic in analyzed.diags)
        diagnostics.extend(CompilerDiagnostic(message) for message in analyzed.errors[diagnosed_errors:])
        diagnostics.extend(
            CompilerDiagnostic(message, severity="warning") for message in analyzed.warnings[diagnosed_warnings:]
        )
        return tuple(diagnostics)

    @staticmethod
    def failure_for(error: Exception) -> CompilerFailure:
        if isinstance(error, (LexerError, ParseError)):
            message = str(error).removesuffix(f" at {error.line}:{error.col}")
            diagnostic = CompilerDiagnostic(message, error.line, error.col)
            return CompilerFailure(CompilerFailureKind.SYNTAX, message, (diagnostic,))
        if isinstance(error, PreprocessorConditionalError):
            diagnostic = CompilerDiagnostic(error.message, error.line, error.col, file=error.file, local=True)
            return CompilerFailure(CompilerFailureKind.SYNTAX, error.message, (diagnostic,))
        if isinstance(error, FrontendVisibilityError):
            diagnostics = tuple(CompilerDiagnostic(message, line, col) for message, line, col in error.errors)
            return CompilerFailure(CompilerFailureKind.FRONTEND, "import visibility validation failed", diagnostics)
        if isinstance(error, RecursionError):
            message = "expression or declaration nested too deeply to compile"
            return CompilerFailure(CompilerFailureKind.FRONTEND, message)
        if isinstance(error, IncludeResolutionError):
            return CompilerFailure(CompilerFailureKind.PACKAGE, str(error))
        if isinstance(error, StdlibArchiveError):
            return CompilerFailure(CompilerFailureKind.ARCHIVE, str(error))
        if isinstance(error, HostedAvailabilityError):
            return CompilerFailure(CompilerFailureKind.ANALYSIS, str(error))
        return CompilerFailure(CompilerFailureKind.CODEGEN, str(error))

    def resolve(
        self,
        source: str,
        source_path: str,
        options: CompilerOptions,
        profile: dict[str, float] | None = None,
    ) -> ResolvedSource:
        return self.frontend.resolve(
            source,
            source_path,
            include_stdlib=options.include_stdlib,
            strict_imports=options.strict_imports,
            map_stdlib_positions=options.map_stdlib_positions,
            refresh_packages=options.refresh_packages,
            use_cache=options.use_cache,
            resolve_natives=options.parses_program,
            target=options.target,
            profile=profile,
        )

    def parse(
        self,
        source: ResolvedSource,
        filename: str,
        options: CompilerOptions,
        profile: dict[str, float] | None = None,
    ) -> FrontendParseResult:
        return self.frontend.parse(
            source,
            filename,
            use_ast_cache=options.use_ast_cache,
            emit_tokens=options.output is CompilerOutput.TOKENS,
            emit_ast=options.output is CompilerOutput.AST,
            debug=options.debug,
            parse=options.parses_program,
            profile=profile,
        )

    def analyze(
        self,
        program: Program,
        profile: dict[str, float] | None = None,
        target: PackageTarget | None = None,
        *,
        prune_stdlib: bool = False,
        report_ui_escapes: bool = False,
        warn_unmarked_blocking: bool = False,
        error_unmarked_blocking: bool = False,
        exported_package_files: frozenset[str] = frozenset(),
        dsp_only_roots: tuple[tuple[str, str], ...] = (),
        collect_blocking_effects: bool = False,
        external_blocking_effects: dict[str, str] | None = None,
        warn_nullable: bool = False,
    ):
        """Analyze for ``target``'s data model, the host's when unset."""
        start = time.perf_counter()
        analyzed = self._new_analyzer(target).analyze(
            program,
            prune_stdlib=prune_stdlib,
            report_ui_escapes=report_ui_escapes,
            warn_unmarked_blocking=warn_unmarked_blocking,
            error_unmarked_blocking=error_unmarked_blocking,
            exported_package_files=exported_package_files,
            dsp_only_roots=dsp_only_roots,
            collect_blocking_effects=collect_blocking_effects,
            external_blocking_effects=external_blocking_effects,
            warn_nullable=warn_nullable,
        )
        self._timed(profile, "analyze", start)
        return analyzed

    def lower(
        self,
        analyzed,
        source: ResolvedSource,
        filename: str,
        options: CompilerOptions,
        *,
        split_source_spaces: bool,
        profile: dict[str, float] | None = None,
    ):
        source_map = source.source_map(
            split_spaces=split_source_spaces,
        )
        start = time.perf_counter()
        module = self._lower_session(
            analyzed, filename, options, source_map, native_defines=source.native_plan.preprocessor_definitions()
        )
        self._timed(profile, "lower", start)
        return module

    def _lower_session(self, analyzed, filename, options, source_map, *args, **kwargs):
        """Lower one session and record the native calls realtime code may make."""
        module = self._lowerer(analyzed, filename, options, source_map, *args, **kwargs).lower()
        self._add_native_realtime_externals(module, analyzed)
        return module

    def _lowerer(
        self,
        analyzed,
        filename,
        options,
        source_map,
        groups=None,
        owned_group=None,
        program_facts=None,
        unit_facts: ModuleLoweringFacts | None = None,
        declarations_elsewhere=False,
        shard_index=0,
        shard_count=1,
        native_defines=(),
    ) -> IRLowerer:
        return IRLowerer(
            analyzed,
            debug=options.debug,
            source_file=filename,
            freestanding=options.freestanding,
            source_map=source_map,
            type_identity=self.type_identity,
            runtime_catalog=self.runtime_catalog,
            realtime_safe_externals=(
                HOSTED_ABI.realtime_safe_names | self.runtime_catalog.realtime_safe_names
                if analyzed.realtime_safe_callables
                else frozenset()
            ),
            prune_stdlib=options.dce and options.stdlib_archive is None and not options.package_archives,
            groups=groups,
            owned_group=owned_group,
            program_facts=program_facts,
            unit_facts=unit_facts,
            declarations_elsewhere=declarations_elsewhere,
            shard_index=shard_index,
            shard_count=shard_count,
            native_defines=native_defines,
            gpu_unchecked=options.gpu_unchecked,
            gpu_payloads=self.gpu_payloads(options),
        )

    @staticmethod
    def gpu_payloads(options: CompilerOptions) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
        """(targets, runtime targets, metallib) of --gpu-target and --gpu-metallib for this compile."""
        platform = None if options.freestanding else PackageTarget.parse(options.target).operating_system
        try:
            targets, runtime = GpuShaderEmitters.selection(options.gpu_target, platform, options.gpu_metallib)
        except GpuTargetError as error:
            raise CodegenError(str(error)) from error
        return targets, runtime, options.gpu_metallib

    @staticmethod
    def _add_native_realtime_externals(module, analyzed) -> None:
        for declaration in analyzed.program.declarations:
            source = getattr(declaration, "source_file", None)
            contract = source.call_contract if isinstance(source, NativeHeaderSource) else None
            if contract is not None and contract.realtime_safe:
                module.realtime_safe_externals.add(declaration.name)
                if contract.adapter_symbol(declaration.name) != declaration.name:
                    module.realtime_safe_externals.add("__builtin_trap")

    def optimize(
        self,
        module,
        options: CompilerOptions,
        profile: dict[str, float] | None = None,
        target: str | None = None,
        *,
        for_archive: bool = False,
    ):
        """Stage five; with ``target``, the surviving code must use only names its row declares."""
        start = time.perf_counter()
        run_dce = options.dce and options.stdlib_archive is None and not options.package_archives
        if options.stdlib_archive is not None or options.package_archives:
            module.archive_entry_refs = []
        IRVerifier(module).validate_schema()
        validator = Stage5TranslationValidator() if options.verify_opt else None
        if validator is not None:
            validator.capture_before(module)
        optimizer = IROptimizer(
            module,
            dce=run_dce,
            runtime_catalog=self.runtime_catalog,
            freestanding_runtime=self.freestanding_runtime,
            for_archive=for_archive,
            function_map=ForkedFunctionMap(options.module_jobs) if options.module_jobs > 1 else None,
        )
        optimized = optimizer.optimize()
        if validator is not None:
            validator.verify_after(optimized, self.runtime_catalog, for_archive=for_archive)
        self._finalize_optimized_ir(optimized)
        if target is not None:
            optimizer.refuse_unavailable_hosted(target)
        self._timed(profile, "optimize", start)
        return optimized

    def _finalize_optimized_ir(self, module, *, canonical: bool = False) -> None:
        """Materialize optimizer-derived state and validate the stage-5 result."""

        IROptimizer.refresh_type_declarations(module, canonical=canonical)
        IROptimizer.materialize_runtime_dependencies(module, self.freestanding_runtime)
        IRVerifier(module).validate()

    def _finalize_module_unit_ir(self, module) -> None:
        self._finalize_optimized_ir(module, canonical=True)

    def emit(self, module, profile: dict[str, float] | None = None, *, validated: bool = False) -> str:
        start = time.perf_counter()
        c_source = CEmitter().emit(module, validated=validated)
        self._timed(profile, "emit", start)
        return c_source

    @staticmethod
    def _enriched_native_plan(
        source: ResolvedSource,
        module,
        options: CompilerOptions,
        *,
        c_units: tuple[str, ...] = (),
        c_unit_names=None,
    ) -> NativeLinkPlan:
        native_plan = source.native_plan
        if module is not None and any(item.auxiliary is not None for item in native_plan.declarations):
            native_plan = replace(
                native_plan, retained_runtime_helpers=tuple(helper.name for helper in module.helper_decls)
            )
        if options.stdlib_archive is not None:
            native_plan = replace(native_plan, stdlib_archive=os.path.abspath(options.stdlib_archive))
        if c_units:
            native_plan = native_plan.with_emitted_units(options.units_prefix, c_unit_names or len(c_units), c_units)
        if module is not None and module.native_units:
            native_plan = replace(
                native_plan,
                generated_units=tuple(
                    NativeGeneratedUnit(
                        name,
                        unit.language,
                        "c++17" if unit.language == "c++" else "c11",
                        "raii" if unit.language == "c++" else "arc",
                        CEmitter().emit(unit),
                    )
                    for name, unit in sorted(module.native_units.items())
                ),
            )
        return native_plan

    @classmethod
    def _result(
        cls,
        source: ResolvedSource,
        options: CompilerOptions,
        profile: dict[str, float] | None,
        **values,
    ) -> CompilerResult:
        native_plan = cls._enriched_native_plan(
            source,
            values.get("ir_module"),
            options,
            c_units=values.get("c_units", ()),
            c_unit_names=values.get("c_unit_names"),
        )
        return CompilerResult(
            options=options,
            source_bundle=source,
            native_plan=native_plan,
            profile=CompilerResult.profile_snapshot(profile),
            **values,
        )

    def compile_resolved(
        self,
        source: ResolvedSource,
        filename: str,
        options: CompilerOptions,
        profile: dict[str, float] | None = None,
        *,
        module_store: ModuleUnitStore | None = None,
        input_path: str | None = None,
    ) -> CompilerResult:
        """Run a resolved source bundle through the requested terminal stage."""

        split_source_spaces = self.frontend.uses_stdlib_ast_cache(
            source,
            use_ast_cache=options.use_ast_cache,
            emit_tokens=options.output is CompilerOutput.TOKENS,
            emit_ast=options.output is CompilerOutput.AST,
            debug=options.debug,
            parse=options.parses_program,
        )
        try:
            parsed = self.parse(source, filename, options, profile)
        except (
            LexerError,
            ParseError,
            FrontendVisibilityError,
            PreprocessorConditionalError,
            RecursionError,
        ) as error:
            return self._result(
                source,
                options,
                profile,
                failure=self.failure_for(error),
                split_source_spaces=split_source_spaces,
            )

        if options.output is CompilerOutput.TOKENS:
            return self._result(source, options, profile, tokens=parsed.tokens)
        program = parsed.program
        if program is None:
            raise AssertionError("front-end parse result unexpectedly omitted program")
        if parsed.qualified_names:
            source = replace(source, qualified_names=parsed.qualified_names)
        if options.output is CompilerOutput.AST:
            return self._result(source, options, profile, tokens=parsed.tokens, program=program)

        uses_package_archive = bool(options.package_archives)
        uses_archive = options.stdlib_archive is not None or uses_package_archive
        module_units_active = (
            options.module_units
            and options.units_prefix is not None
            and options.output is CompilerOutput.C
            and not uses_package_archive
        )
        interface_digest = None
        interfaces = ProgramInterface()
        try:
            if module_units_active and source.strict_imports:
                interface_digest = interfaces.capture(
                    program.declarations,
                    source,
                    options,
                    inline_stdlib_declarations=parsed.inline_stdlib_declarations,
                    store=module_store,
                    input_path=input_path,
                )
            archive_blocking_effects = (
                self.package_archive.load_blocking_effects(options.package_archives, source.native_plan.target.label)
                if options.package_archives
                else {}
            )
            analyzed = self.analyze(
                program,
                profile,
                source.native_plan.target,
                prune_stdlib=options.dce and not options.stdlib_strict and not uses_archive,
                report_ui_escapes=options.report_ui_escapes,
                warn_unmarked_blocking=options.warn_unmarked_blocking,
                error_unmarked_blocking=options.error_unmarked_blocking,
                exported_package_files=source.exported_package_files,
                dsp_only_roots=source.dsp_only_roots,
                external_blocking_effects=archive_blocking_effects,
                warn_nullable=options.warn_nullable,
            )
        except RecursionError as error:
            return self._result(
                source,
                options,
                profile,
                failure=self.failure_for(error),
                split_source_spaces=split_source_spaces,
            )
        common = {
            "tokens": parsed.tokens,
            "program": program,
            "analyzed": analyzed,
            "diagnostics": self._analyzer_diagnostics(analyzed),
            "split_source_spaces": split_source_spaces,
        }
        if analyzed.errors or any(diagnostic.severity == "error" for diagnostic in analyzed.diags):
            return self._result(source, options, profile, **common)

        if module_units_active:
            if not source.strict_imports:
                failure = CompilerFailure(CompilerFailureKind.INPUT, "module units require strict imports")
                return self._result(source, options, profile, failure=failure, **common)
            try:
                stdlib_partition = (
                    self.stdlib_archive.load_partition(
                        program,
                        options.stdlib_archive,
                        self.frontend.stdlib.source("", ConditionalEnvironment(source.native_plan.target)),
                        source.native_plan.target.label,
                    )
                    if options.stdlib_archive is not None
                    else None
                )
                build = ModuleUnitCompiler(
                    self._lower_session,
                    self._finalize_module_unit_ir,
                    self.runtime_catalog,
                    self.freestanding_runtime,
                ).compile(
                    analyzed,
                    source,
                    filename,
                    options,
                    split_source_spaces=split_source_spaces,
                    stdlib_archive=stdlib_partition,
                    store=module_store,
                    input_path=input_path,
                    interface_digest=interface_digest,
                    interfaces=interfaces,
                    profile=profile,
                    timed=self._timed,
                )
            except (CodegenError, IncludeResolutionError, StdlibArchiveError, RecursionError) as error:
                return self._result(source, options, profile, failure=self.failure_for(error), **common)
            return self._result(
                source,
                options,
                profile,
                ir_module=build.program,
                c_source=build.primary,
                c_units=build.units,
                c_unit_names=build.unit_names,
                module_units_lowered=build.lowered,
                module_units_reused=build.reused,
                worker_profiles=build.worker_profiles,
                **common,
            )

        try:
            module = self.lower(
                analyzed,
                source,
                filename,
                options,
                split_source_spaces=split_source_spaces,
                profile=profile,
            )
            if options.output is CompilerOutput.IR:
                return self._result(source, options, profile, ir_module=module, **common)
            # An archive build keeps every archive-owned function until the archive
            # takes its own, so its program is checked after the partition.
            label = source.native_plan.target.label
            module = self.optimize(module, options, profile, None if uses_archive else label)
            if options.output in (CompilerOutput.OPTIMIZED_IR, CompilerOutput.ERROR_EFFECTS, CompilerOutput.GPU_IR):
                return self._result(source, options, profile, ir_module=module, **common)
            if uses_archive:
                start = time.perf_counter()
                include_index: int | None = None
                if options.stdlib_archive is not None:
                    self.stdlib_archive.consume(
                        module,
                        program,
                        options.stdlib_archive,
                        self.frontend.stdlib.source("", ConditionalEnvironment(source.native_plan.target)),
                        label,
                    )
                    include_index = next(
                        (
                            index + 1
                            for index, declaration in enumerate(module.preprocessor_decls)
                            if isinstance(declaration, IRInclude)
                            and declaration.header == self.stdlib_archive.repository.header_name
                        ),
                        None,
                    )
                for archive_dir in options.package_archives:
                    include_index = self.package_archive.consume(
                        module,
                        program,
                        archive_dir,
                        label,
                        include_index=include_index,
                    )
                if options.package_archives:
                    has_entry = any(fn.name in {"main", "btrc_main"} for fn in module.function_defs)
                    IROptimizer(
                        module,
                        dce=True,
                        runtime_catalog=self.runtime_catalog,
                        freestanding_runtime=self.freestanding_runtime,
                        module_unit=not (options.dce and has_entry),
                    ).prune_post_archive()
                self._finalize_optimized_ir(module)
                IROptimizer(module, dce=False).refuse_unavailable_hosted(label)
                self._timed(profile, "archive", start)
            if options.debug and options.generated_c_path:
                module.debug_cfile = os.path.abspath(options.generated_c_path)
            c_units: tuple[str, ...] = ()
            if options.units_prefix is not None:
                start = time.perf_counter()
                units = CEmitter().emit_units(
                    module,
                    int(os.environ.get("BTRC_UNIT_LINES", "40000")),
                    NativeLinkPlan.output_prefix(options.units_prefix),
                    validated=True,
                )
                self._timed(profile, "emit", start)
                c_source, c_units = units[0], tuple(units[1:])
            else:
                # Both routes here end in _finalize_optimized_ir, which ran the
                # complete verification the emitter would repeat.
                c_source = self.emit(module, profile, validated=True)
        except (CodegenError, IncludeResolutionError, StdlibArchiveError, RecursionError) as error:
            return self._result(source, options, profile, failure=self.failure_for(error), **common)
        return self._result(
            source,
            options,
            profile,
            ir_module=module,
            c_source=c_source,
            c_units=c_units,
            **common,
        )

    def compile_frontend(
        self,
        source: str,
        source_path: str,
        options: CompilerOptions,
        *,
        filename: str | None = None,
        profile: dict[str, float] | None = None,
    ) -> FrontendResult:
        """Run source through semantic analysis, propagating domain failures."""

        resolved = self.resolve(source, source_path, options, profile)
        parsed = self.parse(resolved, filename or os.path.basename(source_path), options, profile)
        if parsed.program is None:
            raise AssertionError("front-end parse result unexpectedly omitted program")
        analyzed = self.analyze(
            parsed.program,
            profile,
            resolved.native_plan.target,
            exported_package_files=resolved.exported_package_files,
            dsp_only_roots=resolved.dsp_only_roots,
            collect_blocking_effects=True,
        )
        return FrontendResult(
            source=resolved.source,
            user_source=resolved.user_source,
            stdlib_source=resolved.stdlib_source,
            tokens=parsed.tokens,
            program=parsed.program,
            analyzed=analyzed,
            source_bundle=resolved,
            user_program=parsed.user_program,
            provenance=resolved.provenance,
            source_positions=resolved.source_positions,
            graph=resolved.graph,
        )

    def build_stdlib_archive(self, out_dir: str, target: str | None = None) -> CompilerActionResult:
        """Compile and publish the canonical standard library through owned stages.

        Each stdlib file is conditioned for ``target``, the host when unset.
        """

        try:
            environment = ConditionalEnvironment(PackageTarget.coerce(target))
        except ValueError as error:
            return CompilerActionResult(failure=CompilerFailure(CompilerFailureKind.INPUT, str(error)))
        try:
            stdlib_source = self.frontend.stdlib.source("", environment)
        except PreprocessorConditionalError as error:
            return CompilerActionResult(failure=self.failure_for(error))
        if not stdlib_source.strip():
            failure = CompilerFailure(CompilerFailureKind.INPUT, "no stdlib sources found")
            return CompilerActionResult(failure=failure)
        try:
            program = Parser(Lexer(stdlib_source, "<stdlib>").tokenize()).parse()
        except (LexerError, ParseError) as error:
            return CompilerActionResult(failure=self.failure_for(error))
        for declaration in program.declarations:
            declaration.source_file = CompilerStdlibSource()
            CompilerStdlibSource.stamp_nested(declaration)
        analyzed = self.analyze(program, target=environment.target)
        diagnostics = self._analyzer_diagnostics(analyzed)
        if any(diagnostic.severity == "error" for diagnostic in diagnostics):
            return CompilerActionResult(
                failure=CompilerFailure(CompilerFailureKind.ANALYSIS, "stdlib semantic analysis failed", diagnostics)
            )
        source = ResolvedSource(
            user_source=stdlib_source,
            source=stdlib_source,
            strict_imports=False,
            root_source_path="<stdlib>",
        )
        options = CompilerOptions(
            include_stdlib=False,
            strict_imports=False,
            use_ast_cache=False,
            use_cache=False,
            dce=False,
        )
        try:
            module = self.lower(
                analyzed,
                source,
                "<stdlib>",
                options,
                split_source_spaces=False,
            )
            module = self.optimize(module, options, for_archive=True)
            self.stdlib_archive.publish(out_dir, module, stdlib_source, environment.target.label)
        except (CodegenError, StdlibArchiveError) as error:
            failure = self.failure_for(error)
            return CompilerActionResult(failure=failure)
        return CompilerActionResult.completed(f"Built stdlib archive → {out_dir}", directory=out_dir)

    @staticmethod
    def _discover_package_modules(package_root: str, excluded: set[str]) -> tuple[str, ...]:
        src_dir = os.path.join(package_root, "src")
        scan_root = src_dir if os.path.isdir(src_dir) else package_root
        discovered: list[str] = []
        for current, dirs, files in os.walk(scan_root):
            dirs[:] = sorted(
                name
                for name in dirs
                if not name.startswith(".") and not os.path.isfile(os.path.join(current, name, "btrc.toml"))
            )
            for filename in sorted(files):
                if not filename.endswith(".btrc") or filename.startswith("."):
                    continue
                canonical = os.path.realpath(os.path.join(current, filename))
                if canonical not in excluded:
                    discovered.append(canonical)
        return tuple(sorted(discovered))

    @staticmethod
    def _module_name_for_path(package_root: str, file_path: str) -> str:
        rel = os.path.relpath(file_path, package_root).replace(os.sep, "/")
        if rel.startswith("src/"):
            rel = rel[len("src/") :]
        return rel.removesuffix(".btrc").replace("/", ".")

    def build_package_archive(
        self,
        package_dir: str,
        out_dir: str,
        target: str | None = None,
    ) -> CompilerActionResult:
        """Compile and publish one BTRC package into a linkable archive."""

        try:
            target_obj = PackageTarget.coerce(target)
        except ValueError as error:
            return CompilerActionResult(failure=CompilerFailure(CompilerFailureKind.INPUT, str(error)))

        package_root = os.path.realpath(package_dir)
        manifest_path = os.path.join(package_root, "btrc.toml")
        if not os.path.isfile(manifest_path):
            return CompilerActionResult(
                failure=CompilerFailure(
                    CompilerFailureKind.PACKAGE,
                    f"package directory '{package_dir}' does not contain btrc.toml",
                )
            )
        try:
            manifest = PackageManifestReader().read(manifest_path)
            validator = PackageManifestValidator()
            package_name = validator.validate_identity(manifest, manifest_path)
            export_paths = validator.exported_modules(manifest, manifest_path)
            auxiliary = {os.path.realpath(item.value) for item in validator.auxiliary_entries(manifest, manifest_path)}
        except (OSError, ValueError) as error:
            return CompilerActionResult(failure=CompilerFailure(CompilerFailureKind.PACKAGE, str(error)))

        if export_paths is None:
            export_paths = self._discover_package_modules(package_root, auxiliary)
        if not export_paths:
            return CompilerActionResult(
                failure=CompilerFailure(
                    CompilerFailureKind.PACKAGE,
                    f"package '{package_name}' exports no modules",
                )
            )

        exports = [self._module_name_for_path(package_root, path) for path in export_paths]
        entry_lines = [
            f'import "./{os.path.relpath(path, package_root).replace(os.sep, "/")}";' for path in export_paths
        ]
        entry_source = "\n".join(entry_lines) + "\n"
        entry_path = os.path.join(package_root, ".btrc_package_entry.btrc")
        # The Core prelude applies as it does to a program build, so a package
        # module names Vector or Strings without importing it.
        options = CompilerOptions(
            include_stdlib=True,
            strict_imports=True,
            use_ast_cache=False,
            use_cache=False,
            dce=False,
            target=target_obj.label,
        )
        try:
            resolved = self.resolve(entry_source, entry_path, options)
            parsed = self.parse(resolved, os.path.basename(entry_path), options)
        except (
            IncludeResolutionError,
            LexerError,
            ParseError,
            FrontendVisibilityError,
            PreprocessorConditionalError,
            RecursionError,
        ) as error:
            return CompilerActionResult(failure=self.failure_for(error))

        program = parsed.program
        if program is None:
            raise AssertionError("front-end parse result unexpectedly omitted program")
        try:
            analyzed = self.analyze(
                program,
                target=resolved.native_plan.target,
                exported_package_files=resolved.exported_package_files,
                dsp_only_roots=resolved.dsp_only_roots,
                collect_blocking_effects=True,
            )
        except RecursionError as error:
            return CompilerActionResult(failure=self.failure_for(error))
        diagnostics = self._analyzer_diagnostics(analyzed)
        if analyzed.errors or any(diagnostic.severity == "error" for diagnostic in diagnostics):
            return CompilerActionResult(
                failure=CompilerFailure(
                    CompilerFailureKind.ANALYSIS,
                    f"package '{package_name}' semantic analysis failed",
                    diagnostics,
                )
            )
        try:
            module = self.lower(
                analyzed,
                resolved,
                os.path.basename(entry_path),
                options,
                split_source_spaces=False,
            )
            module = self.optimize(module, options, target=target_obj.label, for_archive=True)
            native_plan = self._enriched_native_plan(resolved, module, options)
            source_paths = sorted(
                {
                    os.path.realpath(path)
                    for path in (manifest_path, *resolved.provenance)
                    if path and os.path.isfile(path)
                }
            )
            source_entries = {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in source_paths}
            self.package_archive.publish(
                out_dir,
                package_name,
                package_root,
                exports,
                source_entries,
                module,
                native_plan,
                target_obj.label,
                blocking_effects=analyzed.inferred_blocking_effects,
            )
        except (CodegenError, IncludeResolutionError, StdlibArchiveError, HostedAvailabilityError, OSError) as error:
            return CompilerActionResult(failure=self.failure_for(error))
        return CompilerActionResult.completed(
            f"Built package archive '{package_name}' → {out_dir}",
            package=package_name,
            directory=out_dir,
        )
