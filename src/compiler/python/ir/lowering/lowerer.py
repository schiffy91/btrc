"""Composition root for the Python compiler's structured IR lowering."""

from __future__ import annotations

from src.compiler.python.analyzer.program import AnalyzedProgram
from src.compiler.python.analyzer.types import IndexedProtocolResolver, TypeIdentity, TypeShapeError
from src.compiler.python.frontend.sources import CompilationGroups, SourceMap
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog

from ..nodes import IRModule
from .calls import (
    CallableSignatureLowerer,
    CallableStorageBoundary,
    CallBoundaryLowerer,
    CallLowerer,
    DefaultArgumentLoweringContext,
)
from .classes import ClassLowerer
from .collections import CollectionLowerer
from .concurrency import ConcurrencyLowerer
from .control_flow import ControlFlowLowerer
from .declarations import DeclarationLowerer
from .exceptions import ExceptionLowerer
from .expressions import ExpressionLowerer
from .functions import FunctionLowerer
from .generics import GenericSpecializer
from .gpu import GpuLowerer
from .iteration import IterationLowerer
from .native.boundary import NativeBoundaryLowerer
from .native.c import CNativeLowerer
from .native.com import ComNativeLowerer
from .native.cpp import CppNativeLowerer
from .native.java import JavaNativeLowerer
from .native.objc import ObjcNativeLowerer
from .ownership import (
    CleanupScopeState,
    CleanupSlotRegistry,
    CycleMetadata,
    ManagedLifetimeLowerer,
    ManagedValueSemantics,
    OwnershipLowerer,
    OwnershipOperandOrder,
)
from .session import LoweringSession, ModuleLoweringFacts, ProgramLoweringFacts
from .statements import StatementLowerer
from .storage import StorageLowerer
from .translation_unit import TranslationUnitLowerer
from .types import CodegenError, CTypeLowerer


class IRLowerer:
    """Construct the lowering DAG and expose its single stage operation."""

    def __init__(
        self,
        analyzed: AnalyzedProgram,
        *,
        debug: bool = False,
        source_file: str = "",
        freestanding: bool = False,
        source_map: SourceMap | None = None,
        type_identity: TypeIdentity | None = None,
        runtime_catalog: RuntimeHelperCatalog | None = None,
        realtime_safe_externals: frozenset[str] = frozenset(),
        prune_stdlib: bool = False,
        groups: CompilationGroups | None = None,
        owned_group: str | None = None,
        program_facts: ProgramLoweringFacts | None = None,
        unit_facts: ModuleLoweringFacts | None = None,
        declarations_elsewhere: bool = False,
        native_defines: tuple[tuple[str, str], ...] = (),
        error_return: bool = True,
        gpu_unchecked: bool = False,
        gpu_payloads: tuple[tuple[str, ...], tuple[str, ...], bool] = ((), (), False),
    ) -> None:
        if (groups is None) != (owned_group is None):
            raise ValueError("module-unit lowering needs both the groups and the owned group")
        identity = type_identity or TypeIdentity()
        catalog = runtime_catalog or RuntimeHelperCatalog()
        module = IRModule(
            freestanding=freestanding,
            error_return=error_return,
            debug=debug,
            gpu_targets=gpu_payloads[0],
            gpu_runtime_targets=gpu_payloads[1],
            gpu_metallib=gpu_payloads[2],
            realtime_safe_externals=set(realtime_safe_externals),
            realtime_intrinsic_targets=catalog.realtime_intrinsic_targets,
        )
        session = LoweringSession(
            module=module,
            node_types=analyzed.node_types,
            debug=debug,
            source_file=source_file,
            freestanding=freestanding,
            source_map=source_map,
            runtime_helpers=catalog.selection(),
            owned_group=owned_group,
            unit_facts=unit_facts,
            declarations_elsewhere=declarations_elsewhere,
        )
        facts = program_facts if program_facts is not None else ProgramLoweringFacts()
        if facts.uses_trycatch is None:
            facts.uses_trycatch = TranslationUnitLowerer.program_uses_trycatch(analyzed.program)
        # Under error returns the exception bit's readers take their "on" branch
        # unconditionally (docs/design/error-return-exceptions.md, section 2.5).
        program_has_exceptions = facts.uses_trycatch or error_return

        default_context = DefaultArgumentLoweringContext(identity)
        types = CTypeLowerer(
            session,
            analyzed,
            type_identity=identity,
            default_type_state=default_context.type_state,
        )
        signatures = CallableSignatureLowerer(analyzed, types)
        index_protocols = IndexedProtocolResolver(identity, analyzed.class_table)
        values = ManagedValueSemantics(analyzed, identity, types)
        cycles = CycleMetadata(analyzed, values, identity)
        cleanup_slots = CleanupSlotRegistry(session)
        cleanup_scope = CleanupScopeState(
            session,
            cross_function_enabled=program_has_exceptions,
            error_return=error_return,
            runtime_catalog=catalog,
        )
        lifetime = ManagedLifetimeLowerer(
            context=session,
            analyzed=analyzed,
            values=values,
            cycles=cycles,
            cleanup_slots=cleanup_slots,
            cleanup_scope=cleanup_scope,
            types=types,
        )
        ownership = OwnershipLowerer(
            session,
            analyzed,
            types,
            index_protocols,
            values,
            cycles,
            lifetime,
            cleanup_scope,
            program_has_exceptions=program_has_exceptions,
        )
        operand_order = OwnershipOperandOrder(
            session,
            analyzed,
            values,
            types,
            ownership,
        )
        call_boundary = CallBoundaryLowerer(
            session,
            lifetime,
            cleanup_scope,
            values,
        )
        callable_boundaries = CallableStorageBoundary(analyzed, values, identity)
        collections = CollectionLowerer(
            session,
            analyzed,
            types,
            identity,
            ownership,
            values,
            lifetime,
            cycles,
            cleanup_slots,
            cleanup_scope,
        )
        storage = StorageLowerer(
            session,
            analyzed,
            types,
            ownership,
            values,
            lifetime,
        )
        concurrency = ConcurrencyLowerer(
            session,
            analyzed,
            types,
            identity,
            ownership,
            values,
            lifetime,
            cleanup_slots,
            storage,
            catalog,
        )
        gpu = GpuLowerer(session, analyzed, types, unchecked=gpu_unchecked)
        calls = CallLowerer(
            session,
            analyzed,
            types,
            default_context,
            identity,
            ownership,
            values,
            operand_order,
            concurrency,
            cleanup_scope,
            gpu,
        )
        expressions = ExpressionLowerer(
            session,
            analyzed,
            types,
            default_context,
            identity,
            index_protocols,
            ownership,
            values,
            lifetime,
            cleanup_slots,
            cleanup_scope,
            operand_order,
            call_boundary,
            callable_boundaries,
            storage,
            calls,
            collections,
            concurrency,
            gpu,
            program_has_exceptions=program_has_exceptions,
            source_visible_helpers=catalog.source_visible_names,
        )
        exceptions = ExceptionLowerer(
            session,
            analyzed,
            types,
            expressions,
            ownership,
            cleanup_scope,
            lifetime,
        )
        control_flow = ControlFlowLowerer(
            session,
            analyzed,
            types,
            expressions,
            ownership,
            lifetime,
            cleanup_scope,
            exceptions,
        )
        iteration = IterationLowerer(
            session,
            analyzed,
            types,
            identity,
            storage,
            ownership,
            values,
            lifetime,
            cleanup_scope,
            exceptions,
        )
        statements = StatementLowerer(
            session,
            analyzed,
            types,
            expressions,
            storage,
            ownership,
            callable_boundaries,
            values,
            lifetime,
            cleanup_scope,
            control_flow,
            exceptions,
            iteration,
            gpu,
        )
        functions = FunctionLowerer(
            session,
            analyzed,
            types,
            signatures,
            default_context,
            expressions,
            statements,
            ownership,
            concurrency,
            gpu,
            calls,
            control_flow,
            collections,
        )
        native_boundary = NativeBoundaryLowerer(session, analyzed, types, ownership, exceptions, lifetime)
        native_com = ComNativeLowerer(session, types, signatures, exceptions, lifetime, native_boundary)
        native_cpp = CppNativeLowerer(session, types, signatures, ownership, lifetime, native_boundary)
        native_java = JavaNativeLowerer(session, analyzed, types, signatures, exceptions, lifetime, native_boundary)
        native_objc = ObjcNativeLowerer(session, analyzed, types, signatures, exceptions, lifetime, native_boundary)
        native_c = CNativeLowerer(
            session,
            analyzed,
            types,
            signatures,
            exceptions,
            lifetime,
            native_boundary,
            native_com,
            native_java,
            native_objc,
        )
        classes = ClassLowerer(
            session,
            analyzed,
            types,
            signatures,
            identity,
            expressions,
            statements,
            collections,
            ownership,
            values,
            lifetime,
            cycles,
            calls,
            callable_boundaries,
            exceptions,
        )
        declarations = DeclarationLowerer(session, analyzed, types, signatures, expressions)
        specializer = GenericSpecializer(analyzed, identity)
        self._translation_unit = TranslationUnitLowerer(
            session,
            analyzed,
            types,
            signatures,
            identity,
            expressions,
            collections,
            declarations,
            classes,
            functions,
            native_c,
            native_cpp,
            native_java,
            native_objc,
            specializer,
            gpu,
            exceptions,
            callable_boundaries,
            cleanup_slots,
            prune_stdlib=prune_stdlib,
            groups=groups,
            program_facts=facts,
            native_defines=native_defines,
        )

    def lower(self) -> IRModule:
        try:
            return self._translation_unit.lower()
        except TypeShapeError as error:
            raise CodegenError(str(error)) from error
