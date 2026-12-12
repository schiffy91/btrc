"""Owned optimization, reachability, ordering, and boundary passes for structured IR."""

from __future__ import annotations

import dataclasses
import functools
import re
from collections.abc import Iterable

from ...abi.freestanding import FreestandingRuntime
from ...abi.hosted import HOSTED_ABI
from ...runtime.catalog import RuntimeHelperCatalog
from ..lowering.ownership import CycleReturnBoundaryLowerer
from ..lowering.types import CodegenError
from ..nodes import (
    CType,
    IRAddressOf,
    IRBlock,
    IRCall,
    IRCast,
    IRCompoundLiteral,
    IRCxxNew,
    IRDoWhile,
    IREnumDef,
    IRExprStmt,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionPointerTypedef,
    IRFunctionRef,
    IRGlobalDecl,
    IRGoto,
    IRGpuEntry,
    IRGpuModule,
    IRGpuOp,
    IRHelperDecl,
    IRIf,
    IRInclude,
    IRInitializerList,
    IRLabel,
    IRLiteral,
    IRMacroDef,
    IRModule,
    IRNode,
    IRObjectiveCBlock,
    IRObjectiveCMessage,
    IRParam,
    IRStmtExpr,
    IRStructDef,
    IRStructForward,
    IRSwitch,
    IRTaggedUnionDef,
    IRTypedefDef,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from . import FunctionMap
from .arc_elision import ArcElisionPass
from .exceptions.effects import ErrorEffectAnalysis, ErrorEffectSolution
from .exceptions.guards import ErrorGuardPruner
from .loops import BoundsCheckVersioning, ElementAccessors

PUBLIC_COLLECTION_BASES = frozenset({"Array", "List", "Map", "Set", "Vector"})
_ENTRY_POINTS = frozenset({"main", "btrc_main"})
_CYCLABLE_RELEASE_HELPERS = frozenset(
    {"__btrc_arc_release", "__btrc_arc_release_edge", "__btrc_arc_replace_edge", "__btrc_arc_try_replace_edge"}
)
_MUTATING_UNARY_OPERATORS = frozenset({"++", "--"})
_ASSIGNMENT_OPERATORS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="})
_MUTATING_CALL_SLOT = {
    "__btrc_arc_replace_edge": 0,
    "__btrc_safe_realloc": 0,
    "free": 0,
    "memcpy": 0,
    "memmove": 0,
    "memset": 0,
    "qsort": 0,
    "realloc": 0,
}
# Generated file-scope adapter families, each numbered from 1 by its owner.
_ADAPTER_FAMILIES = (
    "__btrc_arc_slot_access_",
    "__btrc_mutex_value_access_",
    "__btrc_store_",
)
_DECLARATION_GROUPS = (
    ("enum", "enum_defs"),
    ("forward", "struct_forwards"),
    ("fnptr", "function_pointer_typedefs"),
    ("typedef", "typedef_defs"),
    ("tagged", "tagged_union_defs"),
    ("struct", "struct_defs"),
)
_AGGREGATE_TYPES = (IRStructDef, IRTaggedUnionDef)
_COMPLETE_TYPE_CONTEXTS = (*_AGGREGATE_TYPES, IREnumDef)
TypeDeclaration = IREnumDef | IRFunctionPointerTypedef | IRTypedefDef | IRTaggedUnionDef | IRStructDef
# The nodes whose name takes part in per-function renumbering: variables and
# their declarations, parameters, and labels with the gotos that name them.
_RENUMBERED_NAME_NODES = (IRVar, IRVarDecl, IRParam, IRLabel, IRGoto)
DeclarationKey = tuple[str, int]


class HostedAvailabilityError(CodegenError):
    """Surviving code names a hosted name the target row does not declare."""


class IROptimizer:
    """Own the complete ordered optimization cascade for one mutable IR module."""

    _C_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    _IDENTIFIER_TOKEN = re.compile(r"\b[A-Za-z_]\w*")
    _C_NON_CODE = re.compile(
        r"/\*.*?\*/|//(?:\\\n|[^\n])*(?:\n|$)|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'",
        re.DOTALL,
    )

    def __init__(
        self,
        module: IRModule,
        *,
        dce: bool = True,
        runtime_catalog: RuntimeHelperCatalog | None = None,
        freestanding_runtime: FreestandingRuntime | None = None,
        module_unit: bool = False,
        program_cyclable_release: bool | None = None,
        unneeded_instances: frozenset[str] = frozenset(),
        preserve_error_guards: bool = False,
        error_solution: ErrorEffectSolution | None = None,
        for_archive: bool = False,
        function_map: FunctionMap | None = None,
    ) -> None:
        self._module = module
        # Where ARC elision runs its read-only per-function analyses.
        self._function_map = function_map
        self._dce = dce
        self._preserve_error_guards = preserve_error_guards
        self._error_solution = error_solution
        self._for_archive = for_archive
        # A module unit's external definitions are reachable from other units,
        # and whether any unit releases a cyclable value is a program fact.
        self._module_unit = module_unit
        self._unneeded_instances = unneeded_instances
        self._program_cyclable_release = program_cyclable_release
        self._runtime_catalog = runtime_catalog or RuntimeHelperCatalog()
        self._freestanding_runtime = freestanding_runtime or FreestandingRuntime()

    def optimize(self) -> IRModule:
        """Apply optimization mutations and return the transformed module.

        The order is normative and btrcc's IROptimizer.optimize runs the same
        one (error-return-exceptions.md section 4.6); realtime verification,
        its first step, is IRVerifier.validate_schema, which the pipeline runs
        before this method:

        2. function and global reachability, including GPU kernels;
        3. error effects (build clauses, solve, delete, verify), ARC elision,
           bounds-check versioning of counted loops, then the other program
           fact that deletes statements from surviving bodies, the program
           entries' cycle drains;
        4. extern and type-declaration pruning;
        5. unused parameters, prototype order, adapter numbering and the
           renumbering of temporaries and labels;
        6. runtime helper materialization and headers.

        Steps 2 and 4 are skipped without dead-code elimination; step 3 always
        runs. Externs and types are pruned after step 3, so a declaration only
        a removed statement named does not survive. Step 4 reads the C of the helpers
        the module would be emitted with, because a helper's source is text
        that can name a prototype or a type; step 6 installs the helpers the
        declarations that are left still need.
        """

        helpers: list[IRHelperDecl] | None = None
        if self._dce:
            if self._module_unit:
                # A module unit declares the whole program; drop the prototypes
                # its own definitions never reference before any full walk.
                # Step 4 prunes again once the bodies are final.
                self._prune_externs(self._module.helper_decls)
            self._prune_program_reachability()
            self._prune_gpu_entries()
        elif self._for_archive:
            self._prune_program_reachability()
        self._apply_error_effects()
        accessors = ElementAccessors.collect(self._module)
        arc = ArcElisionPass(self._module, accessors, function_map=self._function_map)
        arc.run()
        BoundsCheckVersioning(
            self._module, accessors, arc, restrict_allowed=not (self._module_unit or self._for_archive)
        ).run()
        self._delete_unneeded_program_boundaries()
        if self._dce:
            helpers = self._live_helpers(self._rematerialized_helpers())
            self._prune_declarations(helpers)
        self._normalize_unused_parameters()
        self._order_prototypes()
        self._renumber_adapters()
        self._renumber_temporaries()
        self._hoist_arc_descriptors()
        self._materialize_runtime_support(helpers)
        if not self._module.freestanding:
            # Keep the standalone Stage-5 API complete; the application
            # finalizer repeats this idempotently while deriving the remaining
            # hosted/freestanding runtime state.
            self._remove_generated_preprocessor()
            self._refresh_hosted_runtime_headers()
        return self._module

    _UNIT_LOCAL_PREFIXES = (
        *_ADAPTER_FAMILIES,
        "__btrc_lambda_",
        "__btrc_spawn_wrapper_",
    )

    @classmethod
    def is_unit_local_adapter(cls, name: str) -> bool:
        """Whether ``name`` is a TU-numbered private helper that must keep internal linkage."""
        if name.endswith(("__btrc_destroy_stack", "__btrc_borrowed")):
            return True
        for prefix in cls._UNIT_LOCAL_PREFIXES:
            if name.startswith(prefix):
                suffix = name[len(prefix) :]
                if suffix.isdigit() or suffix.split("_", 1)[0].isdigit():
                    return True
        return False

    def prune_post_archive(self) -> None:
        """Drop unreachable definitions left behind after archive partitioning."""
        self._prune_program_reachability()
        helpers = self._live_helpers(self._module.helper_decls)
        self._prune_declarations(helpers)
        self._renumber_adapters()
        self._module.helper_decls = self._live_helpers(helpers)

    def refuse_unavailable_hosted(self, target: str) -> None:
        """Refuse surviving code that names a hosted name ``target``'s row does not declare.

        platform-target-contract.md §2.4. It runs once the reachability graph
        is final, so a stdlib function DCE removed is never refused, and with
        DCE off every function survives and every reference counts, as in C.
        btrcc's IROptimizer applies the same rule with the same message.
        """
        references = self.unavailable_hosted_references(self._module, HOSTED_ABI.platform_unavailable_names(target))
        self.refuse_unavailable_references(references, target)

    @classmethod
    def unavailable_hosted_references(cls, module: IRModule, unavailable: frozenset[str]) -> list[tuple[str, str]]:
        """Each ``(owner, name)`` where ``module``'s code names a name in ``unavailable``, sorted.

        The owner is the function, global or prototype that names it. A
        function counts its calls and identifiers unless one of its parameters
        or locals binds the name, as C scoping does, and always counts its
        function references and the identifiers of every C type it spells. A
        global counts the same in its type, initializer and array size; an
        extern global or a prototype without a definition also counts its own
        name. Under --module-units each worker reports its unit's references
        and only the owner process refuses.
        """
        if not unavailable:
            return []
        references: set[tuple[str, str]] = set()
        for function in module.function_defs:
            named, referenced, declared = cls._hosted_names(function, unavailable)
            declared.update(parameter.name for parameter in function.params)
            references.update((function.name, name) for name in referenced | (named - declared))
        for declaration in module.global_decls:
            named, referenced, declared = cls._hosted_names(declaration, unavailable)
            references.update((declaration.name, name) for name in referenced | (named - declared))
            if declaration.is_extern and declaration.name in unavailable:
                references.add((declaration.name, declaration.name))
        defined = {function.name for function in module.function_defs}
        for declaration in module.function_decls:
            if declaration.name in unavailable and declaration.name not in defined:
                references.add((declaration.name, declaration.name))
        return sorted(references)

    @classmethod
    def refuse_unavailable_references(cls, references: Iterable[tuple[str, str]], target: str) -> None:
        """Raise for the reference that sorts first by ``(owner, name)``, if any.

        Emission order differs between whole-program and module-unit builds,
        so the sort keeps one message for one program in both.
        """
        first = min(references, default=None)
        if first is not None:
            owner, name = first
            raise HostedAvailabilityError(
                f"'{name}' is not available on target {target} (hosted ABI); referenced from {owner}"
            )

    @classmethod
    def _hosted_names(cls, root: object, unavailable: frozenset[str]) -> tuple[set[str], set[str], set[str]]:
        """Names in ``unavailable`` that ``root`` spells: bindable, always counted, and declared locally."""
        named: set[str] = set()
        referenced: set[str] = set()
        declared: set[str] = set()
        for node in IRNode.walk_value(root):
            if isinstance(node, IRVar):
                if node.name in unavailable:
                    named.add(node.name)
            elif isinstance(node, IRCall):
                if isinstance(node.callee, str) and node.callee in unavailable:
                    named.add(node.callee)
            elif isinstance(node, IRFunctionRef):
                if node.name in unavailable:
                    referenced.add(node.name)
            elif isinstance(node, IRVarDecl):
                if node.name in unavailable:
                    declared.add(node.name)
            elif isinstance(node, CType):
                referenced.update(cls._code_identifiers(node.text) & unavailable)
        return named, referenced, declared

    @staticmethod
    def _identifier_pattern(names: Iterable[str]) -> frozenset[str] | None:
        """The identifier names one scan looks for, or None when there are none."""
        return frozenset(names) or None

    @staticmethod
    @functools.lru_cache(maxsize=8192)
    def _code_identifiers(text: str) -> frozenset[str]:
        """Every identifier token of C code, outside comments and literals.

        A name occurs as a whole identifier exactly when it is one of these
        tokens, so scanning for a set of names is one tokenization per text.
        """
        return frozenset(IROptimizer._IDENTIFIER_TOKEN.findall(IROptimizer._C_NON_CODE.sub(" ", text)))

    @classmethod
    def identifier_tokens(cls, text: str) -> frozenset[str]:
        """Identifier tokens of C text outside comments and literals."""
        return cls._code_identifiers(text)

    @staticmethod
    def _scan_identifiers(
        names: frozenset[str] | None,
        text: str,
        out: set[str],
    ) -> None:
        if names:
            # Runtime helpers and macro replacements are C source, not bags of
            # words.  A helper name in prose or literal data is not a semantic
            # dependency and must not keep an otherwise dead helper alive.
            out.update(IROptimizer._code_identifiers(text) & names)

    @classmethod
    def _scan_macro_replacements(
        cls,
        pattern: frozenset[str] | None,
        macros,
        out: set[str],
    ) -> None:
        for declaration in macros:
            replacement = getattr(declaration, "replacement", None)
            if isinstance(replacement, str):
                cls._scan_identifiers(pattern, replacement, out)

    @staticmethod
    def _collect_value_references(root: object, names: set[str], out: set[str]) -> None:
        for node in IRNode.walk_value(root):
            if isinstance(node, IRVar) and node.name in names:
                out.add(node.name)

    @staticmethod
    def _collect_callable_references(root: object, names: set[str], out: set[str]) -> None:
        for node in IRNode.walk_value(root):
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in names:
                out.add(node.callee)
            elif isinstance(node, IRFunctionRef) and node.name in names:
                out.add(node.name)

    @classmethod
    def _collect_c_type_references(
        cls,
        root: object,
        pattern: frozenset[str] | None,
        out: set[str],
    ) -> None:
        for node in IRNode.walk_value(root):
            if isinstance(node, CType):
                cls._scan_identifiers(pattern, node.text, out)

    @classmethod
    def plan_type_declarations(cls, module: IRModule, *, canonical: bool = False) -> list[TypeDeclaration]:
        """Return the stable strict-C dependency order for typed declarations."""

        if canonical:
            enums = [
                *(d for d in module.enum_defs if not d.name),
                *sorted((d for d in module.enum_defs if d.name), key=lambda declaration: declaration.name),
            ]
            typedefs = sorted(module.typedef_defs, key=lambda declaration: declaration.name)
            tagged = sorted(module.tagged_union_defs, key=lambda declaration: declaration.name)
            structs = sorted(module.struct_defs, key=lambda declaration: declaration.name)
        else:
            enums = module.enum_defs
            typedefs = module.typedef_defs
            tagged = module.tagged_union_defs
            structs = module.struct_defs
        declarations: tuple[TypeDeclaration, ...] = (
            *enums,
            *sorted(module.function_pointer_typedefs, key=lambda declaration: declaration.name),
            *typedefs,
            *tagged,
            *structs,
        )
        if not declarations:
            return []
        providers = cls._type_providers(declarations)
        value_providers = cls._enum_value_providers(declarations)
        pattern = cls._identifier_pattern(providers)
        alias_targets = cls._alias_complete_targets(declarations, providers, pattern)
        dependencies = [
            cls._type_dependencies(
                index,
                declaration,
                declarations,
                providers,
                value_providers,
                pattern,
                alias_targets,
            )
            for index, declaration in enumerate(declarations)
        ]
        return cls._stable_type_order(declarations, dependencies)

    @classmethod
    def refresh_type_declarations(cls, module: IRModule, *, canonical: bool = False) -> None:
        """Refresh the module's derived strict-C declaration order."""

        planned = cls.plan_type_declarations(module, canonical=canonical)
        module.record_type_declaration_plan(planned)
        for unit in module.native_units.values():
            cls.refresh_type_declarations(unit, canonical=canonical)

    @staticmethod
    def _provided_type_names_for_order(declaration: TypeDeclaration) -> Iterable[str]:
        if isinstance(declaration, IREnumDef):
            if declaration.name is not None:
                yield declaration.name
            return
        yield declaration.name
        if isinstance(declaration, IRTaggedUnionDef):
            for variant in declaration.variants:
                if variant.fields:
                    yield f"{declaration.name}_{variant.name}_Data"

    @classmethod
    def _type_providers(cls, declarations: tuple[TypeDeclaration, ...]) -> dict[str, int]:
        providers: dict[str, int] = {}
        for index, declaration in enumerate(declarations):
            for name in cls._provided_type_names_for_order(declaration):
                previous = providers.get(name)
                if previous is not None and previous != index:
                    raise ValueError(f"duplicate typed C declaration provider '{name}'")
                providers[name] = index
        return providers

    @staticmethod
    def _enum_value_providers(declarations: tuple[TypeDeclaration, ...]) -> dict[str, int]:
        providers: dict[str, int] = {}
        for index, declaration in enumerate(declarations):
            if not isinstance(declaration, IREnumDef):
                continue
            for value in declaration.values:
                previous = providers.get(value.name)
                if previous is not None and previous != index:
                    raise ValueError(f"duplicate typed C enum-value provider '{value.name}'")
                providers[value.name] = index
        return providers

    @classmethod
    def _ctype_references(
        cls,
        c_type: CType,
        pattern: frozenset[str] | None,
    ) -> set[str]:
        references: set[str] = set()
        cls._scan_identifiers(pattern, c_type.text, references)
        return references

    @classmethod
    def _alias_complete_targets(
        cls,
        declarations: tuple[TypeDeclaration, ...],
        providers: dict[str, int],
        pattern: frozenset[str] | None,
    ) -> dict[int, set[int]]:
        memo: dict[int, set[int]] = {}
        for index in range(len(declarations)):
            cls._resolve_alias_targets(index, declarations, providers, pattern, memo, set())
        return memo

    @classmethod
    def _resolve_alias_targets(
        cls,
        index: int,
        declarations: tuple[TypeDeclaration, ...],
        providers: dict[str, int],
        pattern: frozenset[str] | None,
        memo: dict[int, set[int]],
        visiting: set[int],
    ) -> set[int]:
        if index in memo:
            return memo[index]
        if index in visiting:
            return set()
        declaration = declarations[index]
        if not isinstance(declaration, IRTypedefDef):
            return set()
        if "*" in declaration.target_type.text:
            memo[index] = set()
            return set()
        visiting.add(index)
        targets: set[int] = set()
        for name in cls._ctype_references(declaration.target_type, pattern):
            provider = providers[name]
            provided = declarations[provider]
            if isinstance(provided, _AGGREGATE_TYPES):
                targets.add(provider)
            elif isinstance(provided, IRTypedefDef):
                targets.update(
                    cls._resolve_alias_targets(
                        provider,
                        declarations,
                        providers,
                        pattern,
                        memo,
                        visiting,
                    )
                )
        visiting.remove(index)
        memo[index] = targets
        return targets

    @classmethod
    def _type_dependencies(
        cls,
        declaration_index: int,
        declaration: TypeDeclaration,
        declarations: tuple[TypeDeclaration, ...],
        providers: dict[str, int],
        value_providers: dict[str, int],
        pattern: frozenset[str] | None,
        alias_targets: dict[int, set[int]],
    ) -> set[int]:
        dependencies: set[int] = set()
        complete_type_context = isinstance(declaration, _COMPLETE_TYPE_CONTEXTS) or (
            isinstance(declaration, IRTypedefDef) and declaration.array_size is not None
        )
        for node in IRNode.walk_value(declaration):
            if not isinstance(node, CType):
                continue
            requires_complete = complete_type_context and "*" not in node.text
            for name in cls._ctype_references(node, pattern):
                provider = providers[name]
                provided = declarations[provider]
                if (
                    provider == declaration_index
                    and isinstance(declaration, IRTypedefDef)
                    and node.text in (f"struct {name}", f"union {name}")
                ):
                    # The foreign tag belongs to C's tag namespace; this
                    # declaration introduces the separate typedef name.
                    continue
                if not isinstance(provided, _AGGREGATE_TYPES) or requires_complete:
                    dependencies.add(provider)
                if requires_complete and isinstance(provided, IRTypedefDef):
                    dependencies.update(alias_targets.get(provider, ()))
        if (
            isinstance(declaration, IREnumDef)
            or (isinstance(declaration, IRTypedefDef) and declaration.array_size is not None)
        ) and value_providers:
            references: set[str] = set()
            cls._collect_value_references(declaration, set(value_providers), references)
            dependencies.update(
                value_providers[name] for name in references if value_providers[name] != declaration_index
            )
        return dependencies

    @staticmethod
    def _stable_type_order(
        declarations: tuple[TypeDeclaration, ...],
        dependencies: list[set[int]],
    ) -> list[TypeDeclaration]:
        completed: set[int] = set()
        ordered: list[TypeDeclaration] = []
        while len(ordered) < len(declarations):
            progressed = False
            for index, declaration in enumerate(declarations):
                if index in completed or not dependencies[index] <= completed:
                    continue
                completed.add(index)
                ordered.append(declaration)
                progressed = True
            if progressed:
                continue
            names = ", ".join(
                declaration.name or "<anonymous enum>"
                for index, declaration in enumerate(declarations)
                if index not in completed
            )
            raise ValueError(f"cyclic typed C declaration dependency involving {names}")
        return ordered

    def _prune_program_reachability(self) -> None:
        self._functions = {function.name: function for function in self._module.function_defs}
        self._globals_by_name: dict[str, list[IRGlobalDecl]] = {}
        for declaration in self._module.global_decls:
            self._globals_by_name.setdefault(declaration.name, []).append(declaration)
        self._function_names = set(self._functions)
        self._global_names = set(self._globals_by_name)
        live_functions = self._function_names & _ENTRY_POINTS
        if self._module_unit:
            live_functions |= {
                function.name
                for function in self._module.function_defs
                if not function.is_static and function.name not in self._unneeded_instances
            }
        elif self._for_archive:
            live_functions |= {
                function.name
                for function in self._module.function_defs
                if (not function.is_static or function.name.startswith("btrc_") or function.archive_export)
                and function.name not in self._unneeded_instances
            }
        live_globals = {
            name
            for name, declarations in self._globals_by_name.items()
            if any(
                self._is_global_root(declaration) or (self._for_archive and not declaration.is_static)
                for declaration in declarations
            )
        }
        self._scan_macro_replacements(
            self._identifier_pattern(self._function_names),
            self._module.preprocessor_decls,
            live_functions,
        )
        self._scan_macro_replacements(
            self._identifier_pattern(self._global_names),
            self._module.preprocessor_decls,
            live_globals,
        )
        for declaration in self._module.objective_c_classes:
            self._collect_program_references(declaration, live_functions, live_globals)
        worklist = [("function", name) for name in live_functions]
        worklist.extend(("global", name) for name in live_globals)
        while worklist:
            kind, name = worklist.pop()
            function_references: set[str] = set()
            global_references: set[str] = set()
            roots = [self._functions[name].body] if kind == "function" else self._globals_by_name[name]
            for root in roots:
                self._collect_program_references(root, function_references, global_references)
            self._extend_worklist(worklist, "function", function_references, live_functions)
            self._extend_worklist(worklist, "global", global_references, live_globals)
        removed_functions = self._function_names - live_functions
        self._module.function_defs = [
            function for function in self._module.function_defs if function.name in live_functions
        ]
        self._module.global_decls = [
            declaration for declaration in self._module.global_decls if declaration.name in live_globals
        ]
        if removed_functions:
            self._module.function_decls = [
                declaration for declaration in self._module.function_decls if declaration.name not in removed_functions
            ]

    def _prune_gpu_entries(self) -> None:
        """Drop the entry points no live code names, with what only they reach (gpu-native.md 1).

        An entry is named by the address of its descriptor. A module unit
        keeps every entry, because another unit may name it; so does a run
        without DCE, which includes package-archive builds.
        """
        module = self._module
        gpu = module.gpu_module
        if self._module_unit or gpu is None:
            return
        names = {entry.c_name for entry in gpu.entries}
        named: set[str] = set()
        for root in (*module.function_defs, *module.global_decls, *module.objective_c_classes):
            for node in IRNode.walk_value(root):
                if isinstance(node, IRVar) and node.name in names:
                    named.add(node.name)
        if named != names:
            kept = [entry for entry in gpu.entries if entry.c_name in named]
            module.gpu_module = self.renumbered_gpu_module(gpu, kept) if kept else None
            module.gpu_descriptors = [descriptor for descriptor in module.gpu_descriptors if descriptor.entry in named]
            dropped_blocks = {f"{name}__GpuUniforms" for name in names - named}
            reached = {struct.c_name for struct in module.gpu_module.structs} if module.gpu_module else set()
            module.static_asserts = [
                check
                for check in module.static_asserts
                if check.record_name not in dropped_blocks
                and (check.record.text.startswith("struct ") or check.record_name in reached)
            ]
        self._prune_unused_gpu_includes()

    def _prune_unused_gpu_includes(self) -> None:
        """Drop GPU driver includes once no live code defines or names a GPU record."""
        module = self._module
        if self._module_unit or not module.gpu_includes:
            return
        if module.gpu_module is None and not module.gpu_descriptors and not module.external_gpu_entries:
            if not self._names_gpu_driver_records():
                removed = module.gpu_includes
                module.preprocessor_decls = [
                    declaration
                    for declaration in module.preprocessor_decls
                    if not any(declaration is include for include in removed)
                ]
                module.gpu_includes = []

    _GPU_DRIVER_RECORDS = (
        "BtrcGpuShaderDescriptor",
        "BtrcGpuArguments",
        "BtrcGpuBoundResource",
        "BtrcGpuShaderPayload",
        "BtrcGpuBindingDescriptor",
        "BTRC_GPU_STAGE_",
    )

    @classmethod
    def _spells_gpu_driver_record(cls, text: str) -> bool:
        return any(name in text for name in cls._GPU_DRIVER_RECORDS)

    def _names_gpu_driver_records(self) -> bool:
        """Whether surviving code still spells a compiler-owned record of btrc_gpu_driver.h."""
        module = self._module
        for root in (
            *module.function_defs,
            *module.global_decls,
            *module.function_decls,
            *module.struct_defs,
            *module.typedef_defs,
            *module.function_pointer_typedefs,
            *module.static_asserts,
            *module.objective_c_classes,
        ):
            for node in IRNode.walk_value(root):
                if isinstance(node, CType) and self._spells_gpu_driver_record(node.text):
                    return True
                if isinstance(node, IRLiteral) and "BTRC_GPU_STAGE_" in node.text:
                    return True
        return any(self._spells_gpu_driver_record(helper.c_source) for helper in module.helper_decls)

    @staticmethod
    def renumbered_gpu_module(gpu: IRGpuModule, entries: list[IRGpuEntry]) -> IRGpuModule:
        """The module of ``entries`` alone: the functions and structs they reach, in module order."""
        functions = sorted({index for entry in entries for index in (entry.function_index, *entry.functions)})
        structs = sorted({index for entry in entries for index in entry.structs})
        function_map = {old: new for new, old in enumerate(functions)}
        struct_map = {old: new for new, old in enumerate(structs)}
        kept_functions = [gpu.functions[index] for index in functions]
        for function in kept_functions:
            for instruction in function.instructions:
                if instruction.op == IRGpuOp.CALL:
                    instruction.index = function_map[instruction.index]
        for entry in entries:
            entry.function_index = function_map[entry.function_index]
            entry.functions = [function_map[index] for index in entry.functions]
            entry.structs = [struct_map[index] for index in entry.structs]
        return IRGpuModule(
            structs=[gpu.structs[index] for index in structs], functions=kept_functions, entries=list(entries)
        )

    def _collect_program_references(
        self,
        value: object,
        function_references: set[str],
        global_references: set[str],
    ) -> None:
        function_names = self._function_names
        global_names = self._global_names
        for node in IRNode.walk_value(value):
            if isinstance(node, IRCall):
                callee = node.callee
                if isinstance(callee, str):
                    if callee in function_names:
                        function_references.add(callee)
                    if callee in global_names:
                        global_references.add(callee)
            elif isinstance(node, IRVar):
                if node.name in global_names:
                    global_references.add(node.name)
            elif isinstance(node, IRFunctionRef):
                if node.name in function_names:
                    function_references.add(node.name)

    @classmethod
    def _is_global_root(cls, declaration: IRGlobalDecl) -> bool:
        # Module partitioning exports ARC descriptors, but their linkage does
        # not make them roots. Live constructors and other references do.
        return bool(
            (
                (not declaration.is_static or declaration.is_extern)
                and declaration.c_type.text != "const __btrc_arc_type"
            )
            or cls._initializer_has_side_effects(declaration.init)
            or cls._initializer_has_side_effects(declaration.array_size)
        )

    @staticmethod
    def _initializer_has_side_effects(value: object) -> bool:
        for node in IRNode.walk_value(value):
            if isinstance(node, (IRCall, IRStmtExpr, IRObjectiveCMessage, IRObjectiveCBlock, IRCxxNew)) or (
                isinstance(node, IRCast) and node.bridge in ("retain", "transfer")
            ):
                return True
            if isinstance(node, IRUnaryOp) and node.op in _MUTATING_UNARY_OPERATORS:
                return True
        return False

    @staticmethod
    def _extend_worklist(
        worklist: list[tuple[str, str]],
        kind: str,
        references: set[str],
        live: set[str],
    ) -> None:
        for reference in references - live:
            live.add(reference)
            worklist.append((kind, reference))

    def _materialize_runtime_support(self, candidates: list[IRHelperDecl] | None) -> None:
        """Step 6: the catalog helpers the surviving module references, and no others.

        ``candidates`` is the list step 4 read, or None without dead-code
        elimination, when every helper a structured reference reaches stays.
        Helper liveness reads the type declarations as well as the code, so it
        is settled after declaration pruning: a provider only a dead struct or
        typedef named is not kept.
        """
        if candidates is None:
            self._module.helper_decls = self._rematerialized_helpers()
        else:
            self._module.helper_decls = self._live_helpers(candidates)

    def _live_helpers(self, helpers: list[IRHelperDecl]) -> list[IRHelperDecl]:
        """The members of ``helpers`` the module references, closed over their dependencies."""
        if not helpers:
            return helpers
        helpers_by_name = {helper.name: helper for helper in helpers}
        names = set(helpers_by_name)
        pattern = self._identifier_pattern(names)
        used = set(self._module.runtime_roots) & names
        provider_helpers: set[str] = set()
        self._collect_module_references(names, used, provider_helpers)
        used.update(provider_helpers & names)
        self._scan_macro_replacements(pattern, self._module.preprocessor_decls, used)
        keep = self._helper_dependency_closure(used, helpers_by_name)
        return [helper for helper in helpers if helper.name in keep]

    # The module fields whose code can name a helper directly.
    _HELPER_REFERENCE_FIELDS = ("function_defs", "global_decls", "objective_c_classes")

    def _collect_module_references(self, names: set[str], helpers: set[str], providers: set[str]) -> None:
        """In one walk of the module: add to ``helpers`` the members of ``names``
        the definitions, globals and Objective-C classes call or take the
        address of, and to ``providers`` the root catalog helpers that provide
        a type or object any structured declaration of the module names."""
        type_names: set[str] = set()
        object_names: set[str] = set()
        findall = self._C_IDENTIFIER.findall
        module = self._module
        for field_name in self._HELPER_REFERENCE_FIELDS:
            for node in IRNode.walk_value(getattr(module, field_name)):
                if isinstance(node, IRCall):
                    if node.helper_ref in names:
                        helpers.add(node.helper_ref)
                    if isinstance(node.callee, str) and node.callee in names:
                        helpers.add(node.callee)
                elif isinstance(node, IRFunctionRef):
                    if node.name in names:
                        helpers.add(node.name)
                elif isinstance(node, CType):
                    type_names.update(findall(node.text))
                elif isinstance(node, IRVar):
                    object_names.add(node.name)
        for module_field in dataclasses.fields(module):
            if module_field.name in self._HELPER_REFERENCE_FIELDS or not module_field.metadata.get("ir_traverse", True):
                continue
            for node in IRNode.walk_value(getattr(module, module_field.name)):
                if isinstance(node, CType):
                    type_names.update(findall(node.text))
                elif isinstance(node, IRVar):
                    object_names.add(node.name)
        providers.update(self._runtime_catalog.helper_names_providing_types(type_names))
        providers.update(self._runtime_catalog.helper_names_providing_objects(object_names))

    @staticmethod
    def _helper_dependency_closure(
        roots: set[str],
        helpers_by_name: dict[str, IRHelperDecl],
    ) -> set[str]:
        keep = set(roots)
        worklist = list(roots)
        while worklist:
            helper = helpers_by_name[worklist.pop()]
            dependencies = {dependency for dependency in helper.depends_on if dependency in helpers_by_name}
            for dependency in dependencies - keep:
                keep.add(dependency)
                worklist.append(dependency)
        return keep

    def _prune_declarations(self, helpers: list[IRHelperDecl]) -> None:
        """Step 4: definitions, prototypes, and type declarations surviving code no longer names.

        ``helpers`` are the helpers whose C would be emitted for the module as
        it stands; a dead helper's source roots nothing. Re-running reachability
        here drops functions, globals, and GPU entries left unreferenced by
        step 3 (error-guard pruning and ARC elision).
        """
        before_defs = len(self._module.function_defs)
        before_globals = len(self._module.global_decls)
        before_gpu = len(self._module.gpu_descriptors)
        self._prune_program_reachability()
        self._prune_gpu_entries()
        if (
            len(self._module.function_defs) != before_defs
            or len(self._module.global_decls) != before_globals
            or len(self._module.gpu_descriptors) != before_gpu
        ):
            helpers = self._live_helpers(helpers)
        self._prune_externs(helpers)
        self._prune_types(helpers)

    def _prune_externs(self, helpers: list[IRHelperDecl]) -> None:
        defined = {function.name for function in self._module.function_defs}
        declarations_by_name = {
            declaration.name: declaration
            for declaration in self._module.function_decls
            if declaration.name not in defined
        }
        if not declarations_by_name:
            return
        names = set(declarations_by_name)
        pattern = self._identifier_pattern(names)
        referenced: set[str] = set()
        for root in (*self._module.function_defs, *self._module.global_decls, *self._module.objective_c_classes):
            self._collect_callable_references(root, names, referenced)
        self._scan_macro_replacements(pattern, self._module.preprocessor_decls, referenced)
        for helper in helpers:
            # Canonical runtime assets own their dependencies in the catalog;
            # their local names do not reference application declarations.
            if self._runtime_catalog.contains(helper.name):
                definition = self._runtime_catalog.definition(helper.name)
                if helper.c_source == definition.c_source:
                    continue
            self._scan_identifiers(pattern, helper.c_source, referenced)
        dead = names - referenced
        self._module.function_decls = [
            declaration for declaration in self._module.function_decls if declaration.name not in dead
        ]

    def _prune_types(self, helpers: list[IRHelperDecl]) -> None:
        declarations = self._reachable_type_declarations()
        if not declarations:
            self._prune_unused_gpu_includes()
            return
        type_providers: dict[str, set[DeclarationKey]] = {}
        value_providers: dict[str, set[DeclarationKey]] = {}
        for key, declaration in declarations.items():
            for name in self._provided_type_names(declaration):
                type_providers.setdefault(name, set()).add(key)
            for name in self._provided_value_names(declaration):
                value_providers.setdefault(name, set()).add(key)
        type_names = set(type_providers)
        value_names = set(value_providers)
        type_pattern = self._identifier_pattern(type_names)
        value_pattern = self._identifier_pattern(value_names)
        referenced_types: set[str] = set()
        referenced_values: set[str] = set()
        for root in (
            *self._module.function_defs,
            *self._module.global_decls,
            *self._module.function_decls,
            *self._module.objective_c_classes,
            *self._module.static_asserts,
        ):
            for node in IRNode.walk_value(root):
                if isinstance(node, CType):
                    self._scan_identifiers(type_pattern, node.text, referenced_types)
                elif isinstance(node, IRVar) and node.name in value_names:
                    referenced_values.add(node.name)
        for helper in helpers:
            self._scan_identifiers(type_pattern, helper.c_source, referenced_types)
            self._scan_identifiers(value_pattern, helper.c_source, referenced_values)
        self._scan_macro_replacements(type_pattern, self._module.preprocessor_decls, referenced_types)
        self._scan_macro_replacements(value_pattern, self._module.preprocessor_decls, referenced_values)
        keep = self._provider_keys(referenced_types, type_providers)
        keep.update(self._provider_keys(referenced_values, value_providers))
        proofs = [
            key
            for key, declaration in declarations.items()
            if isinstance(declaration, IREnumDef)
            and any(value.name.startswith("__btrc_atomic_lock_free_") for value in declaration.values)
        ]
        worklist = list(keep)
        while worklist:
            declaration = declarations[worklist.pop()]
            dependencies: set[str] = set()
            value_dependencies: set[str] = set()
            for node in IRNode.walk_value(declaration):
                if isinstance(node, CType):
                    self._scan_identifiers(type_pattern, node.text, dependencies)
                elif isinstance(node, IRVar) and node.name in value_names:
                    value_dependencies.add(node.name)
            required = self._provider_keys(dependencies, type_providers)
            required.update(self._provider_keys(value_dependencies, value_providers))
            for key in required - keep:
                keep.add(key)
                worklist.append(key)
        # The lock-free proofs guard `_Atomic` types the output still spells;
        # an Atomic<T> that only a pruned declaration used needs none.
        atomic_payloads = self._surviving_atomic_payloads(declarations, keep) if proofs else set()
        surviving_proofs = [key for key in proofs if self._atomic_proof_needed(declarations[key], atomic_payloads)]
        surviving_proof_set = set(surviving_proofs)
        surviving_proof_names = {declarations[key].values[0].name: declarations[key] for key in surviving_proofs}
        for kind, field_name in _DECLARATION_GROUPS:
            values = getattr(self._module, field_name)
            if field_name == "enum_defs":
                sorted_proofs = [surviving_proof_names[name] for name in sorted(surviving_proof_names)]
                others = [
                    value
                    for index, value in enumerate(values)
                    if (kind, index) in keep and (kind, index) not in surviving_proof_set
                ]
                setattr(self._module, field_name, [*sorted_proofs, *others])
            else:
                setattr(
                    self._module,
                    field_name,
                    [value for index, value in enumerate(values) if (kind, index) in keep],
                )
        self._prune_unused_gpu_includes()

    @staticmethod
    def _extract_atomic_payloads(text: str, out: set[str]) -> None:
        start = 0
        marker = "_Atomic("
        while True:
            pos = text.find(marker, start)
            if pos < 0:
                return
            pos += len(marker)
            depth = 1
            end = pos
            while end < len(text) and depth > 0:
                ch = text[end]
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                end += 1
            if depth == 0:
                out.add(text[pos : end - 1].strip())
            start = end

    def _surviving_atomic_payloads(
        self,
        declarations: dict[DeclarationKey, object],
        keep: set[DeclarationKey],
    ) -> set[str]:
        payloads: set[str] = set()
        for root in (
            *self._module.function_defs,
            *self._module.global_decls,
            *self._module.function_decls,
            *self._module.objective_c_classes,
            *(declarations[key] for key in keep),
        ):
            for node in IRNode.walk_value(root):
                if isinstance(node, CType):
                    self._extract_atomic_payloads(node.text, payloads)
        return payloads

    @staticmethod
    def _atomic_proof_needed(declaration: IREnumDef, payloads: set[str]) -> bool:
        if not payloads or not declaration.values:
            return False
        value = declaration.values[0]
        symbol = value.name.removeprefix("__btrc_atomic_lock_free_")
        macro = ""
        if isinstance(value.value, IRNode):
            for node in IRNode.walk_value(value.value):
                if isinstance(node, IRVar) and node.name.startswith("ATOMIC_"):
                    macro = node.name
                    break
        if macro == "ATOMIC_BOOL_LOCK_FREE":
            return "bool" in payloads
        if macro == "ATOMIC_INT_LOCK_FREE":
            if symbol in {"btrc_Atomic_uint", "btrc_Atomic_unsigned"} or (
                symbol.startswith("btrc_ZQg") and "756e7369676e6564" in symbol
            ):
                return bool(payloads & {"unsigned int", "unsigned", "uint"})
            if symbol in {"btrc_Atomic_int", "btrc_Atomic_signed"} or (
                symbol.startswith("btrc_ZQg") and ("696e74" in symbol or "7369676e6564" in symbol)
            ):
                return bool(payloads & {"int", "signed", "signed int"})
            alias = symbol.removeprefix("btrc_Atomic_")
            return alias in payloads or bool(payloads & {"int", "unsigned int", "signed", "unsigned", "signed int"})
        if macro == "ATOMIC_POINTER_LOCK_FREE":
            pointer_payloads = [item for item in payloads if item.endswith("*")]
            if not pointer_payloads:
                return False
            if symbol.startswith("btrc_Atomic_"):
                base = symbol.removeprefix("btrc_Atomic_").split("_", 1)[0]
                return any(base in item or (base == "uint" and "unsigned int" in item) for item in pointer_payloads)
            return True
        return bool(payloads)

    def _reachable_type_declarations(self) -> dict[DeclarationKey, object]:
        return {
            (kind, index): declaration
            for kind, field_name in _DECLARATION_GROUPS
            for index, declaration in enumerate(getattr(self._module, field_name))
        }

    @staticmethod
    def _provided_type_names(declaration: object) -> set[str]:
        names = {declaration.name} if declaration.name is not None else set()
        if isinstance(declaration, IRTaggedUnionDef):
            names.update(
                f"{declaration.name}_{variant.name}_Data" for variant in declaration.variants if variant.fields
            )
        return names

    @staticmethod
    def _provided_value_names(declaration: object) -> set[str]:
        if not isinstance(declaration, IREnumDef):
            return set()
        return {value.name for value in declaration.values}

    @staticmethod
    def _provider_keys(
        names: set[str],
        providers: dict[str, set[DeclarationKey]],
    ) -> set[DeclarationKey]:
        return {key for name in names for key in providers.get(name, ())}

    def _renumber_adapters(self) -> None:
        """Order and number each generated adapter family by first use.

        Adapters are created when lowering first needs them, so creation
        order followed the order functions were lowered in, and a family's
        names depended on adapters that only dead functions used. After
        dead-code elimination each family is ordered by its first structured
        reference in surviving non-adapter function bodies and numbered from 1.
        This also removes creation-order ties within one surviving function.
        The adapters' positions are filled family by family; btrcc's optimizer
        applies the same rule.
        """
        definitions = self._module.function_defs
        families = {
            prefix: [
                index
                for index, function in enumerate(definitions)
                if function.name.startswith(prefix) and function.name[len(prefix) :].isdigit()
            ]
            for prefix in _ADAPTER_FAMILIES
        }
        members = {definitions[index].name for indexes in families.values() for index in indexes}
        if not members:
            return
        first_use: dict[str, int] = {}
        for function in definitions:
            if function.name in members:
                continue
            for node in IRNode.walk_value(function):
                for name in IROptimizer._adapter_references(node):
                    if name in members:
                        first_use.setdefault(name, len(first_use))
        placeholders: dict[str, str] = {}
        finals: dict[str, str] = {}
        ordered: list[int] = []
        for prefix, indexes in families.items():
            ranked = sorted(
                indexes, key=lambda index: (first_use.get(definitions[index].name, len(definitions)), index)
            )
            for number, source in enumerate(ranked, start=1):
                placeholder = f"#{prefix}{number}"
                placeholders[definitions[source].name] = placeholder
                finals[placeholder] = f"{prefix}{number}"
            ordered.extend(ranked)
        # The adapters keep the positions they occupy, filled family by family.
        reordered = list(definitions)
        for position, source in zip(sorted(ordered), ordered, strict=True):
            reordered[position] = definitions[source]
        self._module.function_defs[:] = reordered
        if not any(name != finals[placeholder] for name, placeholder in placeholders.items()):
            return
        nodes = tuple(IRNode.walk_value(self._module))
        self._rename_symbols(nodes, placeholders)
        self._rename_symbols(nodes, finals)

    @staticmethod
    def _adapter_references(node) -> tuple[str, ...]:
        """Symbols one IR node names that could be a generated adapter."""
        names: list[str] = []
        if isinstance(node, IRFunctionRef):
            names.append(node.name)
        elif isinstance(node, IRCall) and isinstance(node.callee, str):
            names.append(node.callee)
        return tuple(names)

    @staticmethod
    def _rename_symbols(nodes: tuple[object, ...], renamed: dict[str, str]) -> None:
        for node in nodes:
            if isinstance(node, (IRFunctionDef, IRFunctionDecl, IRFunctionRef)) and node.name in renamed:
                node.name = renamed[node.name]
            elif isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in renamed:
                node.callee = renamed[node.callee]
                if node.helper_ref in renamed:
                    node.helper_ref = renamed[node.helper_ref]

    def _renumber_temporaries(self) -> None:
        """Number each function's compiler temporaries and labels from 1, in allocation order.

        Lowering draws every temporary and every generated label from one
        counter, so a function's names depended on how much else was lowered
        before it, including functions dead-code elimination later removed.
        Renumbering per function keeps each prefix and the allocation order
        and skips any number a non-generated name in the function already
        spells. A label and the gotos that name it are one name in the same
        sequence as the variables; a label the source wrote is not generated
        and keeps its spelling. btrcc's optimizer applies the same rule.
        """
        generated = self._module.temporary_names
        if not generated:
            return
        bodies = [*self._module.function_defs]
        for declaration in self._module.objective_c_classes:
            bodies.extend(declaration.methods)
        for function in bodies:
            nodes = tuple(IRNode.walk_value(function))
            temporaries: dict[str, int] = {}
            occupied: set[str] = set()
            for node in nodes:
                name = getattr(node, "name", None) if isinstance(node, _RENUMBERED_NAME_NODES) else None
                if not isinstance(name, str):
                    continue
                if name in generated:
                    prefix, _, number = name.rpartition("_")
                    temporaries[name] = int(number) if number.isdigit() and prefix else 0
                else:
                    occupied.add(name)
            if not temporaries:
                continue
            # Two phases through placeholders no identifier can spell, so a
            # node the IR shares between two places is never renamed twice.
            placeholders: dict[str, str] = {}
            finals: dict[str, str] = {}
            counter = 0
            for name in sorted(temporaries, key=lambda item: temporaries[item]):
                if not temporaries[name]:
                    continue
                prefix = name.rpartition("_")[0]
                while True:
                    counter += 1
                    candidate = f"{prefix}_{counter}"
                    if candidate not in occupied:
                        break
                placeholders[name] = f"#{counter}"
                finals[f"#{counter}"] = candidate
            self._rename_temporaries(nodes, placeholders)
            self._rename_temporaries(nodes, finals)

    @staticmethod
    def _rename_temporaries(nodes: tuple[object, ...], renamed: dict[str, str]) -> None:
        for node in nodes:
            if isinstance(node, (IRVar, IRVarDecl, IRLabel, IRGoto)) and node.name in renamed:
                node.name = renamed[node.name]
            # A call's unwind and a function's error exit name labels, and its
            # error state names a local: each follows the name it refers to.
            if isinstance(node, IRCall) and node.unwind in renamed:
                node.unwind = renamed[node.unwind]
            elif isinstance(node, IRFunctionDef):
                if node.error_exit in renamed:
                    node.error_exit = renamed[node.error_exit]
                if node.error_state in renamed:
                    node.error_state = renamed[node.error_state]
            for root_field in ("storage_root", "array_storage_root"):
                root = getattr(node, root_field, None)
                if isinstance(root, str) and root in renamed:
                    setattr(node, root_field, renamed[root])

    def _order_prototypes(self) -> None:
        """Order prototypes independently of the lowering phase that declared them.

        Prototypes with no definition in this module come first, ordered by
        name; the rest follow their definitions' order. btrcc's
        optimizer applies the same rule, so both compilers emit one prototype
        block for one set of definitions.
        """
        positions = {function.name: index for index, function in enumerate(self._module.function_defs)}
        external = sorted(
            (declaration for declaration in self._module.function_decls if declaration.name not in positions),
            key=lambda declaration: declaration.name,
        )
        defined = sorted(
            (declaration for declaration in self._module.function_decls if declaration.name in positions),
            key=lambda declaration: positions[declaration.name],
        )
        self._module.function_decls = [*external, *defined]
        if self._module_unit and len(self._module.struct_forwards) > 1:
            by_name: dict[str, IRStructForward] = {}
            for forward in self._module.struct_forwards:
                if forward.name not in by_name:
                    by_name[forward.name] = forward
            self._module.struct_forwards = [by_name[name] for name in sorted(by_name)]

    def _hoist_arc_descriptors(self) -> None:
        """Hoist inline fallback ARC descriptor compound literals into file-scope
        ``static const __btrc_arc_type __btrc_fb_N`` globals (mirrors Optimizer.btrc)."""
        by_key: dict[str, str] = {}
        added: list[IRGlobalDecl] = []

        def _visit(root: object) -> None:
            for node in IRNode.walk_value(root):
                if isinstance(node, IRAddressOf) and isinstance(node.expr, IRCompoundLiteral):
                    lit = node.expr
                    if (
                        lit.c_type is not None
                        and lit.c_type.text == "__btrc_arc_type"
                        and len(lit.fields) == 5
                        and [name for name, _ in lit.fields] == ["visit", "destroy", "hook", "guard", "raise"]
                    ):
                        v0, v1, v2, v3, v4 = (value for _, value in lit.fields)
                        ok0 = (isinstance(v0, IRLiteral) and v0.text == "NULL") or isinstance(v0, IRFunctionRef)
                        ok1 = isinstance(v1, IRFunctionRef)
                        ok_rest = all(isinstance(v, IRLiteral) and v.text == "NULL" for v in (v2, v3, v4))
                        if ok0 and ok1 and ok_rest:
                            visit_key = v0.name if isinstance(v0, IRFunctionRef) else "NULL"
                            key = f"{visit_key}|{v1.name}"
                            global_name = by_key.get(key)
                            if global_name is None:
                                global_name = f"__btrc_fb_{len(added)}"
                                by_key[key] = global_name
                                added.append(
                                    IRGlobalDecl(
                                        c_type=CType(text="const __btrc_arc_type"),
                                        name=global_name,
                                        init=IRInitializerList(
                                            elements=[
                                                v0,
                                                v1,
                                                IRLiteral(text="NULL"),
                                                IRLiteral(text="NULL"),
                                                IRLiteral(text="NULL"),
                                                IRLiteral(text="NULL"),
                                                IRLiteral(text="0"),
                                            ]
                                        ),
                                        is_static=True,
                                        is_extern=False,
                                    )
                                )
                            node.expr = IRVar(name=global_name)

        for function in self._module.function_defs:
            if function.body is not None:
                _visit(function.body)
        for declaration in self._module.objective_c_classes:
            for method in declaration.methods:
                if method.body is not None:
                    _visit(method.body)
        self._module.global_decls.extend(added)

    def _normalize_unused_parameters(self) -> None:
        for function in self._module.function_defs:
            if function.body is None or not function.params:
                continue
            nodes = tuple(IRNode.walk_value(function.body))
            references = {node.name for node in nodes if isinstance(node, IRVar)}
            declarations = {node.name for node in nodes if isinstance(node, IRVarDecl)}
            existing_discards = {
                statement.expr.name
                for statement in function.body.stmts
                if isinstance(statement, IRExprStmt) and isinstance(statement.expr, IRVar)
            }
            unused = [
                parameter.name
                for parameter in function.params
                if parameter.name not in existing_discards
                and (parameter.name not in references or parameter.name in declarations)
            ]
            function.body.stmts[0:0] = [IRExprStmt(expr=IRVar(name=name)) for name in unused]

    @classmethod
    def materialize_runtime_dependencies(
        cls,
        module: IRModule,
        runtime: FreestandingRuntime | None = None,
    ) -> None:
        """Refresh only the derived native-runtime seam for ``module``."""

        cls(module, dce=False, freestanding_runtime=runtime).refresh_runtime_dependencies()

    def refresh_runtime_dependencies(self) -> None:
        self._remove_generated_preprocessor()
        self._lower_freestanding_system_includes()
        self._module.needs_runtime = bool(
            self._module.runtime_roots or self._module.helper_decls or self._has_structured_runtime_use()
        )
        if not self._module.freestanding:
            self._refresh_hosted_runtime_headers()
            return
        generated_features: list[IRMacroDef] = []
        required_headers = {header for helper in self._module.helper_decls for header in helper.required_headers}
        required_features = self._structured_runtime_features()
        for header in required_headers:
            feature = self._freestanding_runtime.feature_for_header(header)
            if feature is not None:
                required_features.add(feature)
        for feature in sorted(required_features):
            if not any(
                isinstance(declaration, IRMacroDef) and declaration.name == feature
                for declaration in self._module.preprocessor_decls
            ):
                generated_features.append(IRMacroDef(name=feature, replacement="1"))
        has_runtime_seam = any(
            isinstance(declaration, IRInclude) and not declaration.is_system and declaration.header == "btrc_rt.h"
            for declaration in self._module.preprocessor_decls
        )
        generated: list[IRInclude | IRMacroDef] = list(generated_features)
        if has_runtime_seam:
            seam_index = next(
                index
                for index, declaration in enumerate(self._module.preprocessor_decls)
                if isinstance(declaration, IRInclude)
                and not declaration.is_system
                and declaration.header == "btrc_rt.h"
            )
            self._module.preprocessor_decls[seam_index:seam_index] = generated_features
        elif self._module.needs_runtime:
            seam = IRInclude(header="btrc_rt.h", is_system=False)
            generated.append(seam)
            self._module.preprocessor_decls.extend(generated)
        self._module.record_generated_runtime_preprocessor(generated)

    def _refresh_hosted_runtime_headers(self) -> None:
        """Rematerialize native headers from the surviving typed dependencies."""
        required_headers = {header for helper in self._module.helper_decls for header in helper.required_headers}
        required_headers.update(self._structured_runtime_headers())
        generated: list[IRInclude] = []
        for header in sorted(required_headers):
            declaration = IRInclude(header=header)
            if declaration in self._module.preprocessor_decls:
                continue
            self._module.preprocessor_decls.append(declaration)
            generated.append(declaration)
        self._module.record_generated_runtime_preprocessor(generated)

    def _structured_runtime_headers(self) -> set[str]:
        """Return hosted headers required directly by live structured IR."""
        headers = set()
        for node in IRNode.walk_value(self._module):
            if isinstance(node, CType):
                if "_Atomic(" in node.text or node.text == "memory_order":
                    headers.add("stdatomic.h")
                if "struct termios" in node.text:
                    headers.add("termios.h")
            elif (isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee.startswith("atomic_")) or (
                isinstance(node, IRVar) and node.name.startswith(("memory_order_", "ATOMIC_"))
            ):
                headers.add("stdatomic.h")
        return headers

    def _remove_generated_preprocessor(self) -> tuple[IRInclude | IRMacroDef, ...]:
        generated = self._module.take_generated_runtime_preprocessor()
        if not generated:
            return ()
        generated_ids = {id(declaration) for declaration in generated}
        self._module.preprocessor_decls = [
            declaration for declaration in self._module.preprocessor_decls if id(declaration) not in generated_ids
        ]
        return generated

    def _lower_freestanding_system_includes(self) -> None:
        if not self._module.needs_freestanding_system_include_lowering():
            return
        lowered = []
        emitted_seam = False
        for declaration in self._module.preprocessor_decls:
            if not isinstance(declaration, IRInclude) or not declaration.is_system:
                lowered.append(declaration)
            elif not emitted_seam:
                lowered.append(IRInclude(header="btrc_rt.h", is_system=False))
                emitted_seam = True
        self._module.preprocessor_decls = lowered
        self._module.mark_freestanding_system_includes_lowered()

    def _has_structured_runtime_use(self) -> bool:
        defined_functions = {function.name for function in self._module.function_defs}
        defined_globals = {declaration.name for declaration in self._module.global_decls}
        for node in IRNode.walk_value(self._module):
            if isinstance(node, IRCall) and isinstance(node.callee, str):
                if node.callee not in defined_functions and self._freestanding_runtime.recognizes_call(node.callee):
                    return True
            elif isinstance(node, CType):
                if any(
                    self._freestanding_runtime.recognizes_type(identifier)
                    for identifier in self._C_IDENTIFIER.findall(node.text)
                ):
                    return True
            elif isinstance(node, IRLiteral):
                if self._freestanding_runtime.recognizes_literal(node.text):
                    return True
            elif isinstance(node, IRVar):
                if node.name not in defined_globals and self._freestanding_runtime.recognizes_object(node.name):
                    return True
        return False

    def _structured_runtime_features(self) -> set[str]:
        # Typed imports carry their own header/link dependencies. Their spelling
        # must not opt into an unrelated legacy runtime header family.
        provided_functions = {
            function.name for function in self._module.function_defs
        } | self._module.native_external_names
        features: set[str] = set()
        for node in IRNode.walk_value(self._module):
            if not isinstance(node, IRCall) or not isinstance(node.callee, str) or node.callee in provided_functions:
                continue
            feature = self._freestanding_runtime.feature_for_call(node.callee)
            if feature is not None:
                features.add(feature)
        return features

    @staticmethod
    def _contains_cyclable_release(value: object) -> bool:
        return any(
            isinstance(node, IRCall)
            and (
                node.helper_ref in _CYCLABLE_RELEASE_HELPERS
                or (isinstance(node.callee, str) and node.callee in _CYCLABLE_RELEASE_HELPERS)
            )
            for node in IRNode.walk_value(value)
        )

    @classmethod
    def releases_cyclable_values(cls, module: IRModule) -> bool:
        """Whether any function of `module` may release a cyclable value."""
        return any(cls._contains_cyclable_release(function.body) for function in module.function_defs)

    def _apply_error_effects(self) -> None:
        """Solve error effects and remove the guards no error can reach."""

        module = self._module
        module.error_effects = None
        analysis = ErrorEffectAnalysis(module, self._runtime_catalog, HOSTED_ABI)
        flows = analysis.flows()
        solution = self._error_solution or (
            analysis.solve_archive(flows) if self._for_archive else analysis.solve(flows)
        )
        guards = ErrorGuardPruner(module, analysis, solution, function_map=self._function_map)
        if self._preserve_error_guards:
            guards.record_effects()
        else:
            guards.prune(flows)
        module.error_effects = solution.lines()

    def _delete_unneeded_program_boundaries(self) -> None:
        """Step 3: drop the program entries' cycle drains from a program that needs none.

        Lowering drains cycles at every exit of a program entry. A program in
        which no surviving function releases a cyclable value has nothing to
        drain there, which is known only after reachability; a module unit is
        told the program's answer. The calls go and nothing else moves: a
        return keeps the temporary lowering gave it.
        """
        releases = self._program_cyclable_release
        if releases is None:
            releases = self.releases_cyclable_values(self._module)
        if releases:
            return
        for function in self._module.function_defs:
            if function.name in CycleReturnBoundaryLowerer.PROGRAM_ENTRIES and function.body is not None:
                self._delete_program_drains(function.body)

    @classmethod
    def _delete_program_drains(cls, block: IRBlock) -> None:
        """Remove the drains from each statement list the boundary lowerer rewrites."""
        block.stmts = [
            statement for statement in block.stmts if not CycleReturnBoundaryLowerer.is_program_drain(statement)
        ]
        for statement in block.stmts:
            if isinstance(statement, IRBlock):
                cls._delete_program_drains(statement)
            elif isinstance(statement, IRIf):
                cls._delete_program_drains(statement.then_block)
                if statement.else_block is not None:
                    cls._delete_program_drains(statement.else_block)
            elif isinstance(statement, (IRWhile, IRDoWhile, IRFor)):
                cls._delete_program_drains(statement.body)
            elif isinstance(statement, IRSwitch):
                for case in statement.cases:
                    body = IRBlock(stmts=case.body)
                    cls._delete_program_drains(body)
                    case.body = body.stmts

    def _rematerialized_helpers(self) -> list[IRHelperDecl]:
        """The module's helpers closed over every structured live reference to the catalog."""

        known_names = {definition.name for definition in self._runtime_catalog.definitions}
        roots = set(self._module.runtime_roots & known_names)
        self._collect_module_references(known_names, roots, roots)
        self._scan_macro_replacements(
            self._identifier_pattern(known_names),
            self._module.preprocessor_decls,
            roots,
        )

        existing = {helper.name: helper for helper in self._module.helper_decls}
        materialized = [
            existing[definition.name] if definition.name in existing else IRHelperDecl.from_runtime(definition)
            for definition in self._runtime_catalog.definitions_for(roots)
        ]
        materialized_names = {helper.name for helper in materialized}
        return [
            *materialized,
            *(
                helper
                for helper in self._module.helper_decls
                if helper.name not in known_names and helper.name not in materialized_names
            ),
        ]


class Stage5TranslationValidator:
    """Opt-in Stage 5 translation validator enabled by ``--verify-opt``.

    Snapshots pre-optimization definitions, entry points, and per-function ARC
    retain counts, then checks post-optimization invariants:
    1. Entry points (``main``/``btrc_main``) are preserved.
    2. No surviving function or global references a DCE-deleted definition.
    3. Post-optimization error-effect Horn clauses and solved atoms are sound
       relative to ``module.error_effects`` (no unsound guard elision).
    4. ARC elision never synthesizes net-new retains and keeps ``@realtime``
       functions retain-free.
    """

    _RETAIN_HELPERS = frozenset(
        {
            "__btrc_arc_retain",
            "__btrc_arc_retain_nonnull",
            "__btrc_arc_retain_local",
            "__btrc_arc_try_retain",
            "__btrc_string_retain",
        }
    )

    def __init__(self) -> None:
        self._defined_before: set[str] = set()
        self._entries_before: set[str] = set()
        self._retains_before: dict[str, int] = {}

    def capture_before(self, module: IRModule) -> None:
        self._defined_before = {fn.name for fn in module.function_defs if fn.body is not None}
        self._entries_before = {name for name in self._defined_before if name in _ENTRY_POINTS}
        self._retains_before = {
            fn.name: self._count_retains(fn.body) for fn in module.function_defs if fn.body is not None
        }

    def verify_after(
        self,
        module: IRModule,
        runtime_catalog: RuntimeHelperCatalog,
        *,
        for_archive: bool = False,
    ) -> None:
        surviving_defs = {fn.name for fn in module.function_defs if fn.body is not None}
        for entry in sorted(self._entries_before):
            if entry not in surviving_defs:
                raise CodegenError(f"Stage 5 optimization validation failed: entry point '{entry}' was deleted")

        deleted_defs = self._defined_before - surviving_defs
        if deleted_defs:
            for fn in module.function_defs:
                if fn.body is None:
                    continue
                dangling = self._first_deleted_reference(fn.body, deleted_defs)
                if dangling is not None:
                    raise CodegenError(
                        f"Stage 5 optimization validation failed: surviving function '{fn.name}' "
                        f"references deleted definition '{dangling}'"
                    )
            for global_decl in module.global_decls:
                dangling = self._first_deleted_reference(global_decl.init, deleted_defs)
                if dangling is not None:
                    raise CodegenError(
                        f"Stage 5 optimization validation failed: surviving global '{global_decl.name}' "
                        f"references deleted definition '{dangling}'"
                    )

        # Verify ARC elision monotonicity and @realtime zero-retain invariant.
        for fn in module.function_defs:
            if fn.body is None:
                continue
            after_retains = self._count_retains(fn.body)
            before_retains = self._retains_before.get(fn.name)
            if before_retains is not None and after_retains > before_retains:
                raise CodegenError(
                    f"Stage 5 optimization validation failed: function '{fn.name}' "
                    f"increased ARC retains from {before_retains} to {after_retains}"
                )
            if fn.is_realtime and after_retains > 0:
                raise CodegenError(
                    f"Stage 5 optimization validation failed: @realtime function '{fn.name}' "
                    f"retains {after_retains} ARC call(s) after optimization"
                )

        # Verify may-throw Horn-clause soundness on the post-optimization module.
        solved = set(module.error_effects or ())
        analysis = ErrorEffectAnalysis(module, runtime_catalog, HOSTED_ABI)
        post_flows = analysis.flows()
        post_solution = analysis.solve_archive(post_flows) if for_archive else analysis.solve(post_flows)
        for atom in post_solution.lines():
            if atom not in solved:
                raise CodegenError(
                    f"Stage 5 optimization validation failed: post-optimization error effect '{atom}' "
                    "missing from solved error_effects"
                )

    @classmethod
    def _count_retains(cls, root: IRNode | None) -> int:
        if root is None:
            return 0
        count = 0
        for node in root.walk():
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in cls._RETAIN_HELPERS:
                count += 1
        return count

    @staticmethod
    def _first_deleted_reference(root: IRNode | None, deleted: set[str]) -> str | None:
        if root is None:
            return None
        for node in root.walk():
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in deleted:
                return node.callee
            if isinstance(node, IRFunctionRef) and node.name in deleted:
                return node.name
        return None


__all__ = ("PUBLIC_COLLECTION_BASES", "HostedAvailabilityError", "IROptimizer", "Stage5TranslationValidator")
