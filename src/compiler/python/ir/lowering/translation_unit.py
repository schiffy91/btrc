"""Cohesive translation unit IR lowering owner."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import fields, is_dataclass
from typing import TYPE_CHECKING

from src.compiler.python.analyzer.reachability import StdlibReachability
from src.compiler.python.analyzer.types import TypeIdentity, TypeSystem
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.frontend.sources import CompilationGroups, SourceConditionals, SourceMacroRules
from src.compiler.python.ir.nodes import (
    CType,
    IRCall,
    IRFunctionDecl,
    IRFunctionRef,
    IRGlobalDecl,
    IRHelperDecl,
    IRInclude,
    IRLiteral,
    IRMacroDef,
    IRMacroUndef,
    IRParam,
    IRStructDef,
    IRStructField,
    IRStructForward,
    IRTypedefDef,
)
from src.compiler.python.syntax.ast.generated import (
    BraceInitializer,
    ClassDecl,
    EnumDecl,
    FieldDecl,
    FunctionDecl,
    ImportDecl,
    InterfaceDecl,
    ListLiteral,
    MethodDecl,
    PreprocessorDirective,
    PropertyDecl,
    RichEnumDecl,
    StringConcat,
    StringLiteral,
    StructDecl,
    TypedefDecl,
    TypeExpr,
    VarDeclStmt,
)

from .calls import CallableProvenance, CallableSignatureLowerer
from .types import CodegenError, CTypeLowerer

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from .calls import CallableStorageBoundary
    from .classes import ClassLowerer
    from .collections import CollectionLowerer
    from .declarations import DeclarationLowerer
    from .exceptions import ExceptionLowerer
    from .expressions import ExpressionLowerer
    from .functions import FunctionLowerer
    from .generics import GenericSpecializer, SpecializedDeclarationView
    from .gpu import GpuLowerer
    from .native.c import CNativeLowerer
    from .native.cpp import CppNativeLowerer
    from .native.java import JavaNativeLowerer
    from .native.objc import ObjcNativeLowerer
    from .ownership import TypedSlotAdapters
    from .session import LoweringSession, ProgramLoweringFacts
_STANDARD_FEATURE_MACROS = ("_DEFAULT_SOURCE", "_DARWIN_C_SOURCE")
_STANDARD_INCLUDES = [
    "stdio.h",
    "stdlib.h",
    "string.h",
    "stdbool.h",
    "stdint.h",
    "ctype.h",
    "math.h",
    "assert.h",
    "limits.h",
]
_PUSH = re.compile("^#pragma\\s+pack\\s*\\(\\s*push\\s*(?:,\\s*(\\d+)\\s*)?\\)\\s*$")
_POP = re.compile("^#pragma\\s+pack\\s*\\(\\s*pop\\s*\\)\\s*$")
_DIRECTIVE = re.compile("^#\\s*([A-Za-z_][A-Za-z0-9_]*)(.*)$")
_DEFINE_NAME = re.compile("^\\s+([A-Za-z_][A-Za-z0-9_]*)(.*)$")
_IDENTIFIER = re.compile("^[A-Za-z_][A-Za-z0-9_]*$")
_INCLUDE = re.compile('^\\s*(?:<([^>\\r\\n]+)>|"([^"\\r\\n]+)")\\s*$')
_C11_TRIGRAPH = re.compile("\\?\\?[=/'()!<>-]")
_UNDEF = re.compile("[ \\t]+([A-Za-z_][A-Za-z0-9_]*)[ \\t]*")


class TranslationUnitLowerer:
    """Own translation unit lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        type_identity: TypeIdentity,
        expressions: ExpressionLowerer,
        collections: CollectionLowerer,
        declarations: DeclarationLowerer,
        classes: ClassLowerer,
        functions: FunctionLowerer,
        native_c: CNativeLowerer,
        native_cpp: CppNativeLowerer,
        native_java: JavaNativeLowerer,
        native_objc: ObjcNativeLowerer,
        specializer: GenericSpecializer,
        gpu: GpuLowerer,
        exceptions: ExceptionLowerer,
        callable_boundaries: CallableStorageBoundary,
        slot_adapters: TypedSlotAdapters,
        prune_stdlib: bool = False,
        groups: CompilationGroups | None = None,
        program_facts: ProgramLoweringFacts | None = None,
        native_defines: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self._session = session
        self._native_defines = native_defines
        self._groups = groups
        self._facts = program_facts if program_facts is not None else ProgramLoweringFacts()
        self._analyzed = analyzed
        self._prune_stdlib = prune_stdlib
        self._types = types
        self._signatures = signatures
        self._type_identity = type_identity
        self._expressions = expressions
        self._collections = collections
        self._declarations = declarations
        self._classes = classes
        self._functions = functions
        self._native_c = native_c
        self._native_cpp = native_cpp
        self._native_java = native_java
        self._native_objc = native_objc
        self._specializer = specializer
        self._gpu = gpu
        self._exceptions = exceptions
        self._callable_boundaries = callable_boundaries
        self._slot_adapters = slot_adapters
        self._preprocessor_prefix_end = 0
        self._span_types: dict[str, TypeExpr] = {}

    def lower(self):
        """Run the ordered translation-unit phase cascade."""
        # With dead-code elimination on, stdlib callables no program name reaches
        # never enter the lowerer; the IR-level elimination stays the check.
        if self._facts.class_views is None or self._facts.method_views is None:
            self._facts.class_views = tuple(self._specializer.class_views())
            self._facts.method_views = tuple(self._specializer.method_views())
        class_views: tuple[SpecializedDeclarationView[ClassDecl], ...] = self._facts.class_views
        method_views: tuple[SpecializedDeclarationView[MethodDecl], ...] = self._facts.method_views
        if not self._facts.stdlib_reachability_computed:
            self._facts.stdlib_reachability = (
                StdlibReachability(
                    self._analyzed.program.declarations,
                    [view.declaration for view in (*class_views, *method_views)],
                    [view.owner_name for view in method_views],
                    [argument for view in (*class_views, *method_views) for argument in view.type_arguments],
                ).plan
                if self._prune_stdlib
                else None
            )
            if self._analyzed.unreached_stdlib_bodies:
                plan = self._facts.stdlib_reachability
                if plan is None or not self._analyzed.unreached_stdlib_bodies.issubset(
                    plan.unreached_bodies(self._analyzed.program.declarations)
                ):
                    raise CodegenError("Stdlib lowering selected a body that semantic analysis did not check")
            self._facts.stdlib_reachability_computed = True
        self._session.stdlib_reachability = self._facts.stdlib_reachability
        self._classes.configure_pack_alignments(self.declaration_pack_alignments(self._analyzed.program))
        # A module unit whose declarations come from the shared program
        # declarations lowers only what its own group defines, plus every
        # group's directives.
        shared = self._session.declarations_elsewhere
        if shared:
            class_views = tuple(view for view in class_views if not self._foreign(view.declaration))
            method_views = tuple(view for view in method_views if not self._foreign(view.declaration))
            if self._session.shard_count > 1:
                shard_idx = self._session.shard_index
                shard_cnt = self._session.shard_count
                class_views = tuple(v for i, v in enumerate(class_views) if i % shard_cnt == shard_idx)
                method_views = tuple(v for i, v in enumerate(method_views) if i % shard_cnt == shard_idx)
        self._emit_includes()
        if not shared:
            self._emit_forward_decls()
            self._emit_tuple_structs(class_views, method_views)
        self._emit_span_types()
        self._emit_fn_ptr_typedefs()
        if not shared:
            self._emit_structs()
        self._session.module.gpu_module = self._gpu.lower_module(groups=self._groups)
        for view in class_views:
            with self._session.specialization(view):
                self._classes.declare_specialization(view)
        for view in method_views:
            with self._session.specialization(view):
                self._functions.declare_specialization(view)
        for view in class_views:
            with self._session.specialization(view), self._stamping_sources(view.declaration):
                self._classes.lower_specialization(view)
        for view in method_views:
            with self._session.specialization(view), self._stamping_sources(view.declaration):
                self._functions.lower_specialization(view)
        self._emit_enums()
        self._emit_declarations()
        self._functions.materialize_deferred_closure(
            self._session.deferred_specializations,
        )
        if self._session.declarations_elsewhere:
            self._emit_referenced_interfaces()
        self._emit_fn_ptr_typedefs()
        self._session.module.enum_defs = self._types.atomic_lock_free_proofs() + self._session.module.enum_defs
        self._slot_adapters.finalize()
        if self._session.owned_group is not None:
            if not self._session.declarations_elsewhere:
                self._facts.error_definitions = {
                    f.name: f for f in self._session.module.function_defs if f.name in self._session.definition_owners
                }
            self._session.module.error_definitions = frozenset(self._facts.error_definitions)
        self._exceptions.finish_error_frames(self._session.module, self._facts.error_definitions)
        if self._session.owned_group is not None:
            self._partition_module_unit()
        self._gpu.finish_module()
        self._emit_helpers()
        self._materialize_runtime_headers()
        return self._session.module

    def _partition_module_unit(self) -> None:
        """Keep this group's definitions and declare every other group's.

        A definition created while lowering a declaration has a program-wide
        name, so its owner defines it with external linkage and every other
        unit sees a prototype or an extern global. Anything created outside a
        declaration (lambdas, cleanup adapters, default helpers, interface
        dispatchers) is session-local and stays `static`.
        """
        module = self._session.module
        owners = self._session.definition_owners
        owned = self._session.owned_group
        definitions = []
        foreign: list[IRFunctionDecl] = []
        for function in module.function_defs:
            owner = owners.get(function.name)
            if owner is None:
                definitions.append(function)
                continue
            if owner == owned:
                function.is_static = False
                definitions.append(function)
                continue
            foreign.append(
                IRFunctionDecl(
                    name=function.name,
                    return_type=function.return_type,
                    params=function.params,
                    is_static=False,
                    c_linkage=function.c_linkage,
                )
            )
        declared = {declaration.name for declaration in module.function_decls}
        for declaration in module.function_decls:
            if declaration.name in owners:
                declaration.is_static = False
        module.function_decls.extend(declaration for declaration in foreign if declaration.name not in declared)
        module.function_defs = definitions
        for declaration in module.global_decls:
            owner = owners.get(declaration.name)
            if owner is None or declaration.is_extern:
                continue
            declaration.is_static = False
            if owner != owned:
                declaration.is_extern = True
                declaration.init = None

    def require_runtime_include(self, header: str) -> IRInclude | None:
        """Record a dependency on a hosted-libc header or runtime seam."""
        if self._session.freestanding:
            return None
        else:
            include = IRInclude(header=header)
            if include not in self._session.module.preprocessor_decls:
                self._session.module.preprocessor_decls.insert(self._preprocessor_prefix_end, include)
                self._preprocessor_prefix_end += 1
                return include
        return None

    def _materialize_runtime_headers(self) -> None:
        """Install domain-declared headers as tracked structured IR."""
        generated = [
            include
            for header in self._session.consume_runtime_headers()
            if (include := self.require_runtime_include(header)) is not None
        ]
        self._session.module.record_generated_runtime_preprocessor(generated)

    def _emit_includes(self):
        native_names = {name for name, _value in self._native_defines}
        if not self._session.freestanding:
            self._session.module.preprocessor_decls.extend(
                IRMacroDef(name=name) for name in _STANDARD_FEATURE_MACROS if name not in native_names
            )
        # Package feature macros must precede system headers, just as they do
        # in the native reader and the link plan's compiler arguments.
        for name, value in self._native_defines:
            if any(character in value for character in "\r\n\0") or value.rstrip().endswith("\\"):
                raise CodegenError(f"native define {name!r} must fit one preprocessor line")
            self._session.module.preprocessor_decls.append(IRMacroDef(name=name, replacement=value))
        if not self._session.freestanding:
            self._session.module.preprocessor_decls.extend(IRInclude(header=header) for header in _STANDARD_INCLUDES)
        self._preprocessor_prefix_end = len(self._session.module.preprocessor_decls)
        headers = dict.fromkeys(
            declaration.source_file.header
            for declaration in self._analyzed.program.declarations
            if isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            # A Java class's adapters call JNI through Library.Java's JNI.h.
            and declaration.source_file.language in ("c", "java")
        )
        self._session.module.preprocessor_decls.extend(IRInclude(header=header, is_system=False) for header in headers)

    def _emit_forward_decls(self):
        """Collect typed type and callable declarations."""
        function_decls: list[IRFunctionDecl] = []
        reachability = self._session.stdlib_reachability
        if self._session.declarations_elsewhere and self._session.shard_index != 0:
            return
        for decl in self._analyzed.program.declarations:
            if isinstance(getattr(decl, "source_file", None), NativeHeaderSource) and not isinstance(
                decl, InterfaceDecl
            ):
                continue
            if reachability is not None and not reachability.reaches(decl):
                # An unreached stdlib declaration gets no forward or prototype either.
                continue
            if isinstance(decl, EnumDecl) and decl.name:
                function_decls.append(TranslationUnitLowerer._enum_to_string_decl(decl.name))
            elif (isinstance(decl, ClassDecl) and (not decl.generic_params) and (not decl.is_aspect)) or isinstance(
                decl, StructDecl
            ):
                forward = IRStructForward(name=decl.name, is_union=isinstance(decl, StructDecl) and decl.is_union)
                if forward not in self._session.module.struct_forwards:
                    self._session.module.struct_forwards.append(forward)
                if isinstance(decl, ClassDecl) and (not decl.generic_params):
                    class_info = self._analyzed.class_table[decl.name]
                    function_decls.append(
                        IRFunctionDecl(
                            name=f"{decl.name}_destroy",
                            return_type=CType(text="void"),
                            params=[IRParam(c_type=CType(text="void*"), name="object")],
                        )
                    )
                    function_decls.extend(
                        self._classes.class_callable_declarations(
                            decl,
                            class_info,
                        )
                    )
            elif isinstance(decl, InterfaceDecl) and not decl.generic_params:
                self._session.module.struct_forwards.append(IRStructForward(name=decl.name))
            elif isinstance(decl, RichEnumDecl):
                self._session.module.struct_forwards.append(IRStructForward(name=decl.name))
                for variant in decl.variants:
                    function_decls.append(
                        IRFunctionDecl(
                            name=f"{decl.name}_{variant.name}",
                            return_type=CType(text=decl.name),
                            params=[self._signatures.lower_source_param(param) for param in variant.params],
                            is_static=True,
                        )
                    )
                function_decls.append(TranslationUnitLowerer._enum_to_string_decl(decl.name))
            elif (
                isinstance(decl, FunctionDecl) and decl.body and (not (decl.gpu is not None)) and (decl.name != "main")
            ):
                function_decls.append(
                    IRFunctionDecl(
                        name=self._signatures.source_function_c_name(decl.name),
                        return_type=CType(text=self._types.render(decl.return_type)),
                        params=[self._signatures.lower_source_param(param) for param in decl.params],
                        is_static=bool(decl.return_type.is_static),
                    )
                )
        builtin_generics = {"Atomic", "Mutex", "Span", "Thread"}
        seen = set()
        for base_name, instances in self._analyzed.generic_instances.items():
            if base_name in builtin_generics:
                continue
            for args in instances:
                mangled = self._type_identity.specialization_symbol(base_name, args)
                seen.add(mangled)
        for mangled in sorted(seen):
            self._session.module.struct_forwards.append(IRStructForward(name=mangled))
        self._session.module.function_decls.extend(function_decls)

    def _emit_structs(self):
        for decl in self._analyzed.program.declarations:
            if isinstance(decl, StructDecl) and not isinstance(decl.source_file, NativeHeaderSource):
                self._classes.emit_struct_decl(
                    decl,
                )

    def _emit_enums(self):
        """Emit this group's enums; the shared unit supplies foreign declarations.

        The owning group defines `_toString` and rich-enum functions once
        with external linkage because their names are program-wide.
        """
        reachability = self._session.stdlib_reachability
        if self._session.declarations_elsewhere and self._session.shard_index != 0:
            return
        for decl in self._analyzed.program.declarations:
            if isinstance(decl, EnumDecl | RichEnumDecl):
                if reachability is not None and not reachability.reaches(decl):
                    continue
                if self._session.declarations_elsewhere and self._foreign(decl):
                    continue
                with self._owning(decl):
                    self._declarations.emit_enum_decl(decl)

    def _group_of_declaration(self, declaration) -> str:
        source_file = getattr(declaration, "source_file", None)
        if isinstance(source_file, NativeHeaderSource):
            module = str(source_file)
            return self._groups.group_of(module) if module else CompilationGroups.PROGRAM
        return self._groups.group_of(source_file)

    def _foreign(self, declaration) -> bool:
        """Whether module-unit lowering assigns `declaration` to another group."""
        return (
            self._groups is not None
            and self._session.owned_group is not None
            and self._group_of_declaration(declaration) != self._session.owned_group
        )

    @contextmanager
    def _owning(self, declaration) -> Iterator[None]:
        """In module-unit lowering, functions and globals appended while
        lowering `declaration` belong to its group, and a declaration another
        group owns is lowered without bodies. Elsewhere it does nothing."""
        functions = self._session.module.function_defs
        globals_ = self._session.module.global_decls
        before = len(functions)
        globals_before = len(globals_)
        owner = None
        previous_foreign = self._session.foreign_body
        if self._groups is not None and self._session.owned_group is not None:
            owner = self._group_of_declaration(declaration)
            self._session.foreign_body = owner != self._session.owned_group
        try:
            yield
        finally:
            self._session.foreign_body = previous_foreign
            if owner is not None:
                for function in functions[before:]:
                    self._session.definition_owners.setdefault(function.name, owner)
                    if self._session.active_specialization is not None and self._session.unit_facts is not None:
                        self._session.unit_facts.instance_functions.add(function.name)
                for global_declaration in globals_[globals_before:]:
                    self._session.definition_owners.setdefault(global_declaration.name, owner)

    @contextmanager
    def _stamping_sources(self, declaration) -> Iterator[None]:
        """Functions appended while lowering `declaration` came from its .btrc
        module; the emitter packs translation units along those boundaries.
        In module-unit lowering they also belong to the declaration's group
        (`_owning`)."""
        functions = self._session.module.function_defs
        before = len(functions)
        try:
            with self._owning(declaration):
                yield
        finally:
            line = getattr(declaration, "line", 0)
            mapped = self._session.source_map.combined(line) if self._session.source_map and line else None
            if mapped is not None:
                for function in functions[before:]:
                    if not function.source_file:
                        function.source_file = mapped[0]

    def _emit_referenced_interfaces(self) -> None:
        """Emit the dispatchers of every interface this module unit calls."""
        module = self._session.module
        callees = set()
        for root in (
            *module.function_defs,
            *module.global_decls,
            *module.objective_c_classes,
            *self._exceptions.pending_native_handler_bodies(),
        ):
            for node in root.walk():
                if isinstance(node, IRCall) and isinstance(node.callee, str):
                    callees.add(node.callee)
                elif isinstance(node, IRFunctionRef):
                    callees.add(node.name)
        # Native callback adapters defer their guarded bodies into
        # `self._exceptions` until `finish_error_frames`; emit native-declared
        # interfaces in the program unit before `finish_error_frames` so their
        # dispatchers receive error frames too. Stage 5 DCE prunes unused ones.
        native_interfaces = (
            {
                decl.name
                for decl in self._analyzed.program.declarations
                if isinstance(decl, InterfaceDecl)
                and isinstance(getattr(decl, "source_file", None), NativeHeaderSource)
            }
            if self._session.owned_group == CompilationGroups.PROGRAM and self._session.shard_index == 0
            else set()
        )
        reachability = self._session.stdlib_reachability
        for name, info in self._analyzed.interface_table.items():
            if reachability is not None and not reachability.reaches_name(name):
                continue
            if name in native_interfaces or any(f"{name}_{method}" in callees for method in info.methods):
                self._classes.emit_interface(name)

    def _emit_declarations(self):
        """Emit executable and non-executable top-level declarations."""
        self._classes.reset_shard_loads()
        emitted_globals = set()
        native_adapters = set()
        declarations = self._analyzed.program.declarations
        reachability = self._session.stdlib_reachability
        shared = self._session.declarations_elsewhere
        owned_func_ordinal = 0
        # A module unit emits the dispatchers its own IR calls once its bodies
        # are lowered (_emit_referenced_interfaces); the tables come with the
        # shared declarations.
        if not shared:
            for name in self._analyzed.interface_table:
                if reachability is None or reachability.reaches_name(name):
                    self._classes.emit_interface(name)
        for decl in declarations:
            # Every unit lowers the whole directive list in source order; an
            # imported C source is still included only by its own group.
            if shared and self._foreign(decl) and not isinstance(decl, PreprocessorDirective):
                continue
            if (
                shared
                and self._session.shard_index != 0
                and not isinstance(decl, (ClassDecl, FunctionDecl, PreprocessorDirective))
            ):
                continue
            if (
                shared
                and isinstance(decl, FunctionDecl)
                and not isinstance(getattr(decl, "source_file", None), NativeHeaderSource)
            ):
                if decl.body is not None and decl.gpu is None and self._session.shard_count > 1:
                    emit_fn = (owned_func_ordinal % self._session.shard_count) == self._session.shard_index
                    owned_func_ordinal += 1
                    if not emit_fn:
                        continue
                elif self._session.shard_index != 0:
                    continue
            if (
                shared
                and self._session.shard_index != 0
                and isinstance(getattr(decl, "source_file", None), NativeHeaderSource)
            ):
                continue
            with self._stamping_sources(decl):
                if (
                    reachability is not None
                    and isinstance(decl, (ClassDecl, FunctionDecl, StructDecl, RichEnumDecl, TypedefDecl))
                    and not reachability.reaches(decl)
                ):
                    continue
                if isinstance(getattr(decl, "source_file", None), NativeHeaderSource):
                    before = len(self._session.module.function_defs)
                    if (
                        isinstance(decl, VarDeclStmt)
                        and (
                            decl.source_file.language in {"objective-c", "c++"}
                            or decl.name in self._analyzed.native_owned_globals
                        )
                        and decl.name not in emitted_globals
                    ):
                        # An integer constant carries an initializer; its references
                        # fold to the value, so nothing is declared under its name.
                        if decl.initializer is None:
                            self._native_objc.emit_native_global(decl)
                        emitted_globals.add(decl.name)
                    if isinstance(decl, ClassDecl):
                        if decl.source_file.invocation:
                            continue
                        elif decl.source_file.language == "c++":
                            self._native_cpp.emit_cxx_class(decl)
                        elif decl.source_file.language == "java":
                            self._native_java.emit_java_class(decl)
                        elif decl.source_file.resource is not None:
                            self._native_c.emit_resource_lifetime(decl)
                        else:
                            self._native_objc.emit_objective_c_adapters(decl)
                    if isinstance(decl, FunctionDecl) and decl.name not in native_adapters:
                        self._session.module.native_external_names.add(decl.name)
                        self._native_c.emit_native_adapter(decl)
                        native_adapters.add(decl.name)
                    for adapter in self._session.module.function_defs[before:]:
                        adapter.role = "native_adapter"
                    continue
                if isinstance(decl, ImportDecl):
                    continue
                if isinstance(decl, ClassDecl):
                    if not decl.generic_params and not decl.is_aspect:
                        self._classes.emit_class_decl(
                            decl,
                        )
                elif isinstance(decl, FunctionDecl):
                    self._functions.emit_function_decl(
                        decl,
                    )
                elif isinstance(decl, TypedefDecl):
                    if TypeSystem.is_identity_typedef(decl, self._analyzed.struct_table, self._analyzed.enum_table):
                        continue
                    if decl.original.is_array and decl.original.array_size is not None:
                        provenance = CallableProvenance(
                            self._analyzed, self._session, self._types, self._signatures, self._expressions
                        )
                        element_type = TypeSystem.strip_outer_storage(decl.original, array=True)
                        self._session.module.typedef_defs.append(
                            IRTypedefDef(
                                target_type=CType(text=self._types.render(element_type)),
                                name=decl.alias,
                                is_volatile=self._types.volatile_qualifies_object(decl.original),
                                array_size=self._expressions.lower_expr(decl.original.array_size, provenance),
                            )
                        )
                    else:
                        self._session.module.typedef_defs.append(
                            IRTypedefDef(
                                target_type=CType(text=self._types.render(decl.original)),
                                name=decl.alias,
                                is_volatile=self._types.volatile_qualifies_object(decl.original),
                            )
                        )
                elif isinstance(decl, VarDeclStmt):
                    if decl.name in emitted_globals:
                        continue
                    emitted_globals.add(decl.name)
                    group = [
                        candidate
                        for candidate in declarations
                        if isinstance(candidate, VarDeclStmt) and candidate.name == decl.name
                    ]
                    definition = next(
                        (
                            candidate
                            for candidate in group
                            if not (candidate.type and candidate.type.is_extern and (candidate.initializer is None))
                        ),
                        None,
                    )
                    chosen = definition or group[0]
                    paired_extern = definition is not None and any(
                        candidate.type and candidate.type.is_extern for candidate in group
                    )
                    self._emit_global_var(chosen, force_external=paired_extern)
                elif isinstance(decl, PreprocessorDirective):
                    self.lower_preprocessor(decl)

    def _emit_global_var(self, decl: VarDeclStmt, *, force_external=False):
        self.emit_global_var(decl, force_external=force_external)

    def _emit_fn_ptr_typedefs(self):
        """Emit function-pointer typedefs accumulated during lowering."""
        self._session.module.function_pointer_typedefs.extend(self._types.consume_function_pointer_typedefs())

    def _emit_helpers(self):
        for definition in self._session.runtime_helpers.definitions():
            declaration = IRHelperDecl.from_runtime(definition)
            for header in declaration.required_headers:
                self._session.require_runtime_header(header)
            self._session.module.helper_decls.append(declaration)

    def _emit_tuple_structs(
        self,
        class_views: Sequence[SpecializedDeclarationView[ClassDecl]],
        method_views: Sequence[SpecializedDeclarationView[MethodDecl]],
    ) -> None:
        """Declare every concrete tuple shape before specialized bodies lower."""
        seen = self._facts.tuple_types
        if seen is None:
            seen = self._facts.tuple_types = self._collect_program_tuple_types(class_views, method_views)
        for mangled, arguments in seen.items():
            self._session.module.struct_defs.append(
                IRStructDef(
                    name=mangled,
                    fields=[
                        IRStructField(
                            c_type=CType(text=self._types.render(argument)),
                            name=f"_{index}",
                            is_volatile=self._types.volatile_qualifies_object(argument),
                            effective_is_volatile=self._types.effective_outer_volatile(argument),
                        )
                        for index, argument in enumerate(arguments)
                    ],
                )
            )
            forward = IRStructForward(name=mangled)
            if forward not in self._session.module.struct_forwards:
                self._session.module.struct_forwards.append(forward)

    def _collect_program_tuple_types(
        self,
        class_views: Sequence[SpecializedDeclarationView[ClassDecl]],
        method_views: Sequence[SpecializedDeclarationView[MethodDecl]],
    ) -> dict[str, list[TypeExpr]]:
        """Walk every declaration and specialization for its tuple shapes."""
        seen: dict[str, list[TypeExpr]] = {}
        reachability = self._session.stdlib_reachability
        for declaration in self._analyzed.program.declarations:
            if isinstance(declaration, ClassDecl) and declaration.generic_params:
                continue
            if reachability is not None and not reachability.reaches(declaration):
                continue
            self._collect_declaration_tuple_types(
                declaration,
                seen,
                skip_generic_methods=isinstance(declaration, ClassDecl),
            )
        for view in class_views:
            with self._session.specialization(view):
                self._collect_declaration_tuple_types(
                    view.declaration,
                    seen,
                    skip_generic_methods=True,
                )
        for view in method_views:
            with self._session.specialization(view):
                self._collect_declaration_tuple_types(
                    view.declaration,
                    seen,
                    skip_generic_methods=False,
                )
        ordered: dict[str, list[TypeExpr]] = {}
        for symbol in sorted(seen):
            self._order_tuple_shape(symbol, seen, ordered)
        return ordered

    def _order_tuple_shape(
        self,
        symbol: str,
        shapes: dict[str, list[TypeExpr]],
        ordered: dict[str, list[TypeExpr]],
    ) -> None:
        """Canonical roots with concrete nested dependencies before their owner.

        Discovery is complete: this view does not re-resolve types or change the
        span/atomic catalogs populated by the original collection walk.
        """
        if symbol in ordered:
            return
        pending = list(reversed(shapes[symbol]))
        while pending:
            argument = pending.pop()
            if argument.base == "Tuple" and argument.generic_args:
                dependency = self._type_identity.generic_symbol("Tuple", argument.generic_args)
                self._order_tuple_shape(dependency, shapes, ordered)
            else:
                pending.extend(reversed(argument.generic_args))
        ordered[symbol] = shapes[symbol]

    def _collect_declaration_tuple_types(
        self,
        declaration,
        seen: dict[str, list[TypeExpr]],
        *,
        skip_generic_methods: bool,
    ) -> None:
        """Collect explicit and inferred types owned by one declaration view.

        A generic interface's parameters, and a generic method's own parameters
        outside its specialization, stay unbound: a shape naming one is never a
        concrete tuple, so it is not recorded.
        """
        unbound = frozenset(declaration.generic_params) if isinstance(declaration, InterfaceDecl) else frozenset()
        for type_expr, parameters in TranslationUnitLowerer._declaration_types(declaration):
            self._collect_tuple_types(type_expr, seen, unbound | parameters)
        self._collect_ast_tuple_types(
            declaration,
            seen,
            set(),
            skip_generic_methods=skip_generic_methods,
            unbound=unbound,
        )

    def _collect_ast_tuple_types(
        self,
        value,
        seen: dict[str, list[TypeExpr]],
        visited: set[int],
        *,
        skip_generic_methods: bool,
        unbound: frozenset[str] = frozenset(),
    ) -> None:
        """Walk one AST-owned value without crossing into another generic view."""
        pending = [value]
        while pending:
            current = pending.pop()
            if current is None or isinstance(current, (str, bytes, int, float, bool)):
                continue
            if skip_generic_methods and isinstance(current, MethodDecl) and current.generic_params:
                continue
            identity = id(current)
            if identity in visited:
                continue
            visited.add(identity)
            if isinstance(current, TypeExpr):
                self._collect_tuple_types(current, seen, unbound)
                if current.array_size is not None:
                    pending.append(current.array_size)
            elif is_dataclass(current):
                self._collect_tuple_types(self._session.type_of(current), seen, unbound)
                pending.extend(getattr(current, field.name) for field in reversed(fields(current)))
            elif isinstance(current, dict):
                pending.extend(reversed(current.values()))
                pending.extend(reversed(current.keys()))
            elif isinstance(current, (list, tuple, set, frozenset)):
                pending.extend(reversed(tuple(current)))

    @staticmethod
    def _enum_to_string_decl(name: str) -> IRFunctionDecl:
        """Typed declaration shared by plain and rich enum stringification."""
        return IRFunctionDecl(
            name=f"{name}_toString",
            return_type=CType(text="const char*"),
            params=[IRParam(c_type=CType(text=name), name="val")],
            is_static=True,
        )

    def emit_global_var(self, declaration, *, force_external=False) -> None:
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        if declaration.initializer is not None:
            self._callable_boundaries.reject_persistent_escape(
                declaration.type,
                declaration.initializer,
                "global storage",
                provenance,
            )
        if getattr(declaration, "is_weak", False):
            self._session.module.global_decls.append(
                IRGlobalDecl(
                    c_type=CType(text="void*"),
                    name=declaration.name,
                    init=IRLiteral(text="NULL"),
                    is_static=not force_external,
                )
            )
            return
        if TranslationUnitLowerer._materialized_array(declaration):
            self._emit_array_global(declaration, force_external, provenance)
            return
        type_expr = declaration.type
        is_extern = bool(type_expr and type_expr.is_extern and (not force_external))
        self._session.module.global_decls.append(
            IRGlobalDecl(
                c_type=CType(text=self._types.render(type_expr) if type_expr else "int"),
                name=declaration.name,
                init=self._expressions.lower_static_initializer(
                    declaration.initializer,
                    provenance,
                )
                if declaration.initializer and (not is_extern)
                else None,
                is_static=not (is_extern or force_external),
                is_extern=is_extern,
                is_volatile=self._types.volatile_qualifies_object(type_expr),
                effective_is_volatile=self._types.effective_outer_volatile(type_expr),
            )
        )

    @staticmethod
    def _materialized_array(declaration) -> bool:
        type_expr = declaration.type
        return bool(
            type_expr
            and type_expr.is_array
            and (
                type_expr.array_size is not None
                or isinstance(declaration.initializer, (BraceInitializer, ListLiteral, StringLiteral, StringConcat))
                or type_expr.is_extern
            )
        )

    def _emit_array_global(
        self,
        declaration,
        force_external,
        provenance: CallableProvenance,
    ) -> None:
        from src.compiler.python.analyzer.types import TypeSystem

        type_expr = declaration.type
        element_type = TypeSystem.strip_outer_storage(type_expr, array=True)
        is_extern = bool(type_expr.is_extern and (not force_external))
        initializer = declaration.initializer
        init = self._expressions.lower_static_initializer(initializer, provenance) if initializer else None
        if type_expr.array_size is not None:
            array_size = self._expressions.lower_expr(type_expr.array_size, provenance)
        elif isinstance(initializer, (BraceInitializer, ListLiteral)):
            array_size = self._expressions.array_initializer_extent(type_expr, initializer)
        else:
            array_size = self._expressions.string_array_extent(initializer)
        self._session.module.global_decls.append(
            IRGlobalDecl(
                c_type=CType(text=self._types.render(element_type)),
                name=declaration.name,
                init=init,
                array_size=array_size,
                # Only an extern declaration without an initializer keeps an
                # empty bound; every other array has a complete type.
                is_unsized_array=array_size is None,
                is_static=not (is_extern or force_external),
                is_extern=is_extern,
                is_volatile=self._types.volatile_qualifies_object(type_expr),
                effective_is_volatile=self._types.effective_outer_volatile(type_expr),
            )
        )

    @staticmethod
    def declaration_pack_alignments(program) -> dict[int, int]:
        """Map packed class/struct declarations to their active alignment."""
        stack: list[int | None] = []
        current: int | None = None
        result: dict[int, int] = {}
        for declaration in program.declarations:
            if isinstance(declaration, PreprocessorDirective):
                text = declaration.text.strip()
                push = _PUSH.fullmatch(text)
                if push:
                    stack.append(current)
                    if push.group(1) is not None:
                        alignment = int(push.group(1))
                        if alignment not in {1, 2, 4, 8, 16}:
                            raise CodegenError(f"unsupported #pragma pack alignment {alignment}")
                        current = alignment
                    continue
                if _POP.fullmatch(text):
                    if not stack:
                        raise CodegenError("#pragma pack(pop) has no matching push")
                    current = stack.pop()
                    continue
            if current is not None and isinstance(declaration, (ClassDecl, StructDecl)):
                result[id(declaration)] = current
        if stack:
            raise CodegenError("#pragma pack(push) has no matching pop")
        return result

    @staticmethod
    def is_pack_pragma(text: str) -> bool:
        """Whether a source directive is represented by struct IR metadata."""
        stripped = text.strip()
        return bool(_PUSH.fullmatch(stripped) or _POP.fullmatch(stripped))

    def lower_preprocessor(self, declaration: PreprocessorDirective) -> None:
        """Lower one directive or reject it before C emission."""
        if _C11_TRIGRAPH.search(declaration.text):
            raise CodegenError("C11 trigraphs in preprocessor directives are unsupported")
        if "\n" in declaration.text or "\r" in declaration.text:
            raise CodegenError("multi-line preprocessor directives are unsupported")
        text = declaration.text.strip()
        if text.endswith("\\"):
            raise CodegenError("multi-line preprocessor directives are unsupported")
        if SourceConditionals.directive_whitespace(text) is not None:
            raise CodegenError("only spaces and tabs may separate tokens in a preprocessor directive (C11 6.10p5)")
        if SourceConditionals.unclosed_comment(text) is not None:
            raise CodegenError("a comment in a preprocessor directive must close on the same line")
        if self.is_pack_pragma(text):
            return
        match = _DIRECTIVE.fullmatch(text)
        if match is None:
            raise CodegenError(f"malformed preprocessor directive: {text!r}")
        directive, payload = match.groups()
        if directive == "include":
            include = self._parse_include(payload, text)
            if (
                self._session.foreign_body or (self._session.declarations_elsewhere and self._session.shard_index > 0)
            ) and include.header.endswith(".c"):
                # An imported C source defines symbols: only its importing
                # group's unit includes it, and others call its declarations.
                return
            # Includes are deduplicated at production, as in the self-hosted
            # lowerer, so a source include of a standard header is not repeated.
            if include not in self._session.module.preprocessor_decls:
                self._session.module.preprocessor_decls.append(include)
        elif directive == "define":
            self._session.module.preprocessor_decls.append(self._parse_define(payload, text))
        elif directive == "undef":
            match = _UNDEF.fullmatch(SourceMacroRules.without_comments(payload))
            if match is None:
                raise CodegenError(f"malformed #undef directive: {text}")
            self._session.module.preprocessor_decls.append(IRMacroUndef(name=match.group(1)))
        elif directive == "pragma":
            raise CodegenError(f"unsupported #pragma directive: {text}")
        else:
            raise CodegenError(f"unsupported preprocessor directive '#{directive}'")

    @staticmethod
    def _parse_include(payload: str, source: str) -> IRInclude:
        match = _INCLUDE.fullmatch(payload)
        if match is None:
            raise CodegenError(f"malformed #include directive: {source}")
        system_header, local_header = match.groups()
        header = system_header or local_header
        if not header:
            raise CodegenError(f"malformed #include directive: {source}")
        try:
            return IRInclude(header=header, is_system=system_header is not None)
        except (TypeError, ValueError) as error:
            raise CodegenError(f"malformed #include directive: {source}") from error

    @staticmethod
    def _parse_define(payload: str, source: str) -> IRMacroDef:
        match = _DEFINE_NAME.fullmatch(payload)
        if match is None:
            raise CodegenError(f"malformed #define directive: {source}")
        name, suffix = match.groups()
        if not suffix.startswith("("):
            try:
                return IRMacroDef(name=name, replacement=suffix.lstrip())
            except (TypeError, ValueError) as error:
                raise CodegenError(f"malformed #define directive: {source}") from error
        close = suffix.find(")")
        if close < 0:
            raise CodegenError(f"malformed function-like #define: {source}")
        parameter_text = suffix[1:close].strip()
        params = [] if not parameter_text else [parameter.strip() for parameter in parameter_text.split(",")]
        if any(
            (
                not _IDENTIFIER.fullmatch(parameter) and (not (parameter == "..." and index == len(params) - 1))
                for index, parameter in enumerate(params)
            )
        ):
            raise CodegenError(f"invalid function-like macro parameters: {source}")
        if len(params) != len(set(params)):
            raise CodegenError(f"duplicate function-like macro parameter: {source}")
        try:
            return IRMacroDef(name=name, params=params, replacement=suffix[close + 1 :].lstrip())
        except (TypeError, ValueError) as error:
            raise CodegenError(f"malformed #define directive: {source}") from error

    @staticmethod
    def _declaration_types(declaration):
        """Yield each signature type with the method type parameters it may name."""
        unbound: frozenset[str] = frozenset()
        if isinstance(declaration, FunctionDecl):
            yield declaration.return_type, unbound
            yield from ((parameter.type, unbound) for parameter in declaration.params)
        elif isinstance(declaration, ClassDecl) and not declaration.is_aspect:
            for member in declaration.members:
                if isinstance(member, (FieldDecl, PropertyDecl)):
                    yield member.type, unbound
                elif isinstance(member, MethodDecl):
                    parameters = frozenset(member.generic_params)
                    yield member.return_type, parameters
                    yield from ((parameter.type, parameters) for parameter in member.params)
        elif isinstance(declaration, InterfaceDecl):
            for method in declaration.methods:
                yield method.return_type, unbound
                yield from ((parameter.type, unbound) for parameter in method.params)
        elif isinstance(declaration, StructDecl):
            yield from ((field.type, unbound) for field in TypeSystem.record_fields(declaration))
        elif isinstance(declaration, RichEnumDecl):
            for variant in declaration.variants:
                yield from ((parameter.type, unbound) for parameter in variant.params)
        elif isinstance(declaration, TypedefDecl):
            yield declaration.original, unbound
        elif isinstance(declaration, VarDeclStmt) and declaration.type is not None:
            yield declaration.type, unbound

    @staticmethod
    def _names_type_parameter(type_expr: TypeExpr, parameters: frozenset[str]) -> bool:
        if type_expr.base in parameters:
            return True
        return any(
            TranslationUnitLowerer._names_type_parameter(argument, parameters) for argument in type_expr.generic_args
        )

    def _collect_tuple_types(
        self,
        type_expr,
        seen: dict[str, list[TypeExpr]],
        unbound: frozenset[str] = frozenset(),
    ) -> None:
        if type_expr is None:
            return
        type_expr = self._types.resolve_active_type(type_expr)
        if type_expr is None:
            return
        for argument in type_expr.generic_args:
            self._collect_tuple_types(argument, seen, unbound)
        if type_expr.base == "Span" and len(type_expr.generic_args) == 1:
            symbol = self._type_identity.generic_symbol("Span", type_expr.generic_args)
            self._span_types.setdefault(symbol, type_expr.generic_args[0])
        if (
            type_expr.base == "Tuple"
            and type_expr.generic_args
            and not (unbound and TranslationUnitLowerer._names_type_parameter(type_expr, unbound))
        ):
            seen.setdefault(
                self._type_identity.generic_symbol("Tuple", type_expr.generic_args), list(type_expr.generic_args)
            )

    def _emit_span_types(self) -> None:
        """Emit concrete borrowed-view layouts."""
        for symbol in sorted(self._span_types):
            element = self._span_types[symbol]
            definition = IRStructDef(
                name=symbol,
                fields=[
                    IRStructField(
                        c_type=CType(text=self._types.render(TypeSystem.add_outer_pointer(element))),
                        name="data",
                    ),
                    IRStructField(c_type=CType(text="size_t"), name="length"),
                ],
            )
            self._session.module.struct_defs.append(definition)
            forward = IRStructForward(name=symbol)
            if forward not in self._session.module.struct_forwards:
                self._session.module.struct_forwards.append(forward)
