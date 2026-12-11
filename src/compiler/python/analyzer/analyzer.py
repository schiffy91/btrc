"""Semantic-analysis composition root."""

from __future__ import annotations

from collections.abc import Mapping

from src.compiler.python.abi.generated import GeneratedTargetRow
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from src.compiler.python.syntax.ast.generated import Program, RichEnumDecl, TypedefDecl

from .aggregates import AggregateAnalyzer
from .calls import CallAnalyzer
from .declarations import (
    AspectWeaver,
    DeclarationRegistry,
    HierarchyValidator,
    SignatureTypePolicy,
    StateAndLambdaLowerer,
)
from .dsp import DspAnalyzer, DspLowerer
from .expressions import ExpressionAnalyzer
from .flow import ControlFlowAnalyzer
from .generated_symbols import GeneratedSymbolRegistry
from .generics import GenericAnalyzer
from .gpu import GpuAnalyzer
from .macros import SourceMacroAnalyzer
from .ownership import CallableValueSemantics, OwnershipAnalyzer
from .program import AnalysisSession, AnalyzedProgram, DeclarationIndex
from .reachability import StdlibReachability
from .realtime import RealtimeAnalyzer, UiEffectAnalyzer, VerifiabilityAnalyzer
from .statements import StatementAnalyzer
from .storage import StorageModel
from .types import NumericLiteralSemantics, TypeIdentity, TypeSystem


class SemanticAnalyzer:
    """Compose and run one isolated semantic-analysis session."""

    def __init__(
        self,
        *,
        record_occurrences: bool = False,
        seed: AnalyzedProgram | None = None,
        numeric_literals: NumericLiteralSemantics | None = None,
        type_identity: TypeIdentity | None = None,
        runtime_catalog: RuntimeHelperCatalog | None = None,
        target: GeneratedTargetRow | None = None,
    ) -> None:
        """``target`` is the selected row whose data model types literals; the host's when unset."""
        session = AnalysisSession()
        identity = type_identity if type_identity is not None else TypeIdentity()
        literal_semantics = (
            numeric_literals if numeric_literals is not None else NumericLiteralSemantics.for_target(target)
        )
        runtime_helpers = runtime_catalog if runtime_catalog is not None else RuntimeHelperCatalog()
        session.source_visible_runtime_names = runtime_helpers.source_visible_names
        index = DeclarationIndex()
        declarations = DeclarationRegistry(session, index, identity, seed=seed)
        types = TypeSystem(session, index, numeric_literals=literal_semantics, type_identity=identity)
        aggregates = AggregateAnalyzer(session, index, types)
        storage = StorageModel(session, index, types, aggregates)
        callable_values = CallableValueSemantics(session, index, types)
        ownership = OwnershipAnalyzer(session, index, types, storage, callable_values)
        gpu = GpuAnalyzer(session, index, types)
        types.gpu_typed_calls = gpu.typed_calls
        macros = SourceMacroAnalyzer(session, index, types)
        generics = GenericAnalyzer(session, index, types)
        generated_symbols = GeneratedSymbolRegistry(session, index, types, storage, macros, runtime_helpers)
        calls = CallAnalyzer(
            session,
            index,
            types,
            aggregates,
            storage,
            ownership,
            gpu,
            macros,
            generics,
            generated_symbols,
        )
        expressions = ExpressionAnalyzer(
            session, declarations, index, types, aggregates, storage, ownership, calls, gpu, generics
        )
        flow = ControlFlowAnalyzer(session, types, index)
        realtime = RealtimeAnalyzer(session, index, runtime_helpers)
        ui_effects = UiEffectAnalyzer(session, index)
        verifiability = VerifiabilityAnalyzer(session, index)
        statements = StatementAnalyzer(
            session,
            declarations,
            index,
            types,
            aggregates,
            storage,
            ownership,
            expressions,
            flow,
            gpu,
            generics,
            generated_symbols,
        )
        signature_types = SignatureTypePolicy(session, index, identity)
        hierarchy = HierarchyValidator(session, index, signature_types)
        session.record_occurrences = record_occurrences
        if seed is not None:
            session.generic_instances = {name: list(instances) for name, instances in seed.generic_instances.items()}
            session.generic_class_callable_instances = {
                callable_identity: list(instances)
                for callable_identity, instances in seed.generic_class_callable_instances.items()
            }
            session.generic_class_callable_dependencies = {
                callable_identity: list(dependencies)
                for callable_identity, dependencies in seed.generic_class_callable_dependencies.items()
            }
            session.generic_class_lifecycle_dependencies = {
                owner: list(dependencies) for owner, dependencies in seed.generic_class_lifecycle_dependencies.items()
            }
            session.generic_method_callable_dependencies = {
                callable_identity: list(dependencies)
                for callable_identity, dependencies in seed.generic_method_callable_dependencies.items()
            }
        self.session = session
        self.index = index
        self.declarations = declarations
        self.types = types
        self.aggregates = aggregates
        self.expressions = expressions
        self.calls = calls
        self.statements = statements
        self.flow = flow
        self.storage = storage
        self.callable_values = callable_values
        self.ownership = ownership
        self.generics = generics
        self.gpu = gpu
        self.macros = macros
        self.generated_symbols = generated_symbols
        self.realtime = realtime
        self.ui_effects = ui_effects
        self.verifiability = verifiability
        self.signature_types = signature_types
        self.hierarchy = hierarchy

    def analyze(
        self,
        program: Program,
        *,
        prune_stdlib: bool = False,
        report_ui_escapes: bool = False,
        warn_unmarked_blocking: bool = False,
        error_unmarked_blocking: bool = False,
        exported_package_files: frozenset[str] = frozenset(),
        dsp_only_roots: tuple[tuple[str, str], ...] = (),
        collect_blocking_effects: bool = False,
        external_blocking_effects: Mapping[str, str] | None = None,
        warn_nullable: bool = False,
    ) -> AnalyzedProgram:
        """Register declarations, analyze bodies, and freeze the result."""
        state = self.session
        state.begin(program)
        state.warn_nullable = warn_nullable
        self.ownership.begin()
        self.statements.begin()
        self.declarations.register(program)
        self.declarations.validate_void_and_unnamed_parameters(program)
        AspectWeaver(self.session, self.index).weave_program(program)
        StateAndLambdaLowerer(self.session, self.index, self.declarations).lower_program(program)
        dsp_lowerer = DspLowerer(self.session, self.index, self.declarations)
        dsp_lowerer.lower_program(program)
        self.generated_symbols.configure_unmodeled_includes(program)
        self.types.normalize_declarations(program)
        self.statements.validate_declarations(program)
        self.declarations.resolve_interface_parents(program)
        self.hierarchy.validate(program)
        self.ownership.compute_cyclable_flags()
        self.aggregates.validate_declarations(program)
        self.flow.compute_nonreturning_callables(program)
        if prune_stdlib:
            self._update_stdlib_reachability(program, initial=True)
        for declaration in state.declarations(program):
            if isinstance(declaration, RichEnumDecl):
                self.statements.analyze_rich_enum_defaults(declaration)
        for declaration in state.declarations(program):
            self.statements.analyze_declaration(declaration)
        # Borrow-only proofs need the type facts of every selected callee body.
        if not prune_stdlib:
            self.ownership.settle_raw_borrow_obligations()
        self.generics.collect_native_callback_instances(program)
        if prune_stdlib:
            self._close_reached_bodies(program)
            self.ownership.settle_raw_borrow_obligations()
        else:
            self.generics.close_generic_instance_graph()
        self.ownership.validate_native_invocations(program)
        DspAnalyzer(self.session, self.index, dsp_lowerer).analyze(program, dsp_only_roots=dsp_only_roots)
        realtime_safe_callables = self.realtime.analyze(
            program,
            external_blocking_effects=external_blocking_effects,
        )
        inferred_blocking_effects = self.ui_effects.analyze(
            program,
            report_escapes=report_ui_escapes,
            warn_unmarked_blocking=warn_unmarked_blocking,
            error_unmarked_blocking=error_unmarked_blocking,
            exported_package_files=exported_package_files,
            collect_blocking_effects=collect_blocking_effects,
            external_blocking_effects=external_blocking_effects,
        )
        self.verifiability.analyze(program)
        self.ownership.validate_generic_type_facts()
        self.generated_symbols.validate_program_symbols(program)
        self.ownership.settle_raw_borrow_obligations()
        gpu_program = self.gpu.analyze_program(program)
        return AnalyzedProgram(
            program=program,
            gpu_program=gpu_program,
            unreached_stdlib_bodies=state.unreached_stdlib_bodies,
            generic_instances=state.generic_instances,
            class_table=self.index.class_table,
            generic_class_callable_instances=state.generic_class_callable_instances,
            generic_class_callable_dependencies=state.generic_class_callable_dependencies,
            generic_class_lifecycle_dependencies=state.generic_class_lifecycle_dependencies,
            generic_method_callable_dependencies=state.generic_method_callable_dependencies,
            generic_method_instances=state.generic_method_instances,
            generic_method_call_args=state.generic_method_call_args,
            function_table=self.index.function_table,
            global_var_types={
                name: declaration.type
                for name, declaration in self.index.global_declarations.items()
                if declaration.type is not None
            },
            global_initializers={
                name: declaration.initializer
                for name, declaration in self.index.global_declarations.items()
                if getattr(declaration, "initializer", None) is not None
            },
            defined_global_names=frozenset(self.index.global_definitions),
            weak_globals=frozenset(
                name
                for name, declaration in self.index.global_declarations.items()
                if getattr(declaration, "is_weak", False)
            ),
            weak_target_bases=frozenset(state.weak_target_bases),
            native_type_spellings={
                declaration.alias: declaration.source_file.type_spelling
                for declaration in program.declarations
                if isinstance(declaration, TypedefDecl)
                and isinstance(declaration.source_file, NativeHeaderSource)
                and declaration.source_file.type_spelling
            },
            native_owned_globals=frozenset(
                name
                for name, declaration in self.index.global_declarations.items()
                if isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
                and declaration.type is not None
                and declaration.type.base in self.index.class_table
                and (
                    self.index.class_table[declaration.type.base].native_language == "objective-c"
                    or (
                        declaration.source_file.call_contract is not None
                        and declaration.source_file.call_contract.resource_result
                    )
                )
            ),
            hosted_call_ids=set(state.hosted_call_ids),
            gpu_value_call_ids=set(state.gpu_value_call_ids),
            realtime_safe_callables=realtime_safe_callables,
            realtime_bounded_loop_ids=set(state.realtime_bounded_loop_ids),
            inferred_blocking_effects=inferred_blocking_effects,
            typedef_table=self.index.typedef_table,
            struct_table=self.index.struct_table,
            node_types=state.node_types,
            enum_table=self.index.enum_table,
            interface_table=self.index.interface_table,
            rich_enum_table=self.index.rich_enum_table,
            rich_enum_unsafe_default_ids=set(state.rich_enum_unsafe_default_ids),
            array_iteration_capacity_ids=set(state.array_iteration_capacity_ids),
            constant_array_bound_ids=set(state.constant_array_bound_ids),
            jump_body_ids=set(state.jump_body_ids),
            array_bound_values=dict(state.array_bound_values),
            initializer_slot_plans=dict(state.initializer_slot_plans),
            designator_index_values=dict(state.designator_index_values),
            source_macros=self.index.source_macros,
            errors=state.errors,
            warnings=state.warnings,
            diags=state.diagnostics,
            occurrences=state.occurrences,
        )

    def _stdlib_reachability_plan(self, program: Program):
        state = self.session
        owners = set(state.generic_instances) | state.callable_owner_demands
        arguments = [
            argument for instances in state.generic_instances.values() for args in instances for argument in args
        ]
        for (owner, method), instances in state.generic_method_instances.items():
            owners.update((owner, method))
            arguments.extend(
                argument for class_args, method_args in instances for argument in (*class_args, *method_args)
            )
        return StdlibReachability(program.declarations, instantiated_owners=owners, instantiated_types=arguments).plan

    def _update_stdlib_reachability(self, program: Program, *, initial: bool = False) -> tuple[bool, frozenset[int]]:
        state = self.session
        plan = self._stdlib_reachability_plan(program)
        proposed_bodies = plan.unreached_bodies(program.declarations)
        proposed_decls = plan.unreached_declarations(program.declarations)
        if initial:
            state.unreached_stdlib_bodies = proposed_bodies
            state.unreached_stdlib_declarations = proposed_decls
            return True, frozenset()
        selected_bodies = state.unreached_stdlib_bodies & proposed_bodies
        selected_decls = state.unreached_stdlib_declarations & proposed_decls
        newly_reached = state.unreached_stdlib_declarations - selected_decls
        changed = (
            selected_bodies != state.unreached_stdlib_bodies or selected_decls != state.unreached_stdlib_declarations
        )
        state.unreached_stdlib_bodies = selected_bodies
        state.unreached_stdlib_declarations = selected_decls
        return changed, newly_reached

    def _close_reached_bodies(self, program: Program) -> None:
        """Alternate body checking and specialization until neither discovers another body."""
        state = self.session
        while not state.errors:
            changed, newly_reached = self._update_stdlib_reachability(program)
            if changed:
                self.statements.analyze_pending_bodies(program, newly_reached)
                continue
            self.generics.close_generic_instance_graph()
            changed, newly_reached = self._update_stdlib_reachability(program)
            if not changed:
                return
            self.statements.analyze_pending_bodies(program, newly_reached)


__all__ = ["SemanticAnalyzer"]
