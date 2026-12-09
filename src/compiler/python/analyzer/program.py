"""Semantic-analysis state, scopes, diagnostics, and result models."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, is_dataclass
from types import MappingProxyType
from typing import Literal

from src.compiler.python.lexer.lexer import LiteralDecoder
from src.compiler.python.syntax.ast.generated import (
    AnnotationDecl,
    ClassDecl,
    FieldDecl,
    FunctionDecl,
    Identifier,
    ImportDecl,
    MethodDecl,
    MethodSig,
    Program,
    PropertyDecl,
    RichEnumDecl,
    StringConcat,
    StringLiteral,
    StructDecl,
    TypeExpr,
)
from src.compiler.python.syntax.tokens import SourceSymbolDirective

# The string-constant expressions: one literal, or adjacent pieces that the C
# compiler concatenates. Every literal predicate tests membership here.
STRING_CONSTANT_NODES = (StringLiteral, StringConcat)


class AnalysisContext:
    """Own diagnostics and the source location active during analysis."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.diagnostics: list[Diag] = []
        self.current_source_file: str | None = None

    def declarations(self, program: Program) -> Iterator[object]:
        """Yield semantic declarations while tracking their source file."""
        for declaration in program.declarations:
            if isinstance(declaration, ImportDecl):
                continue
            with self.source(getattr(declaration, "source_file", None)):
                yield declaration

    @contextmanager
    def source(self, source_file: str | None) -> Iterator[None]:
        """Activate source provenance and restore any enclosing provenance."""
        previous = self.current_source_file
        self.current_source_file = source_file
        try:
            yield
        finally:
            self.current_source_file = previous

    def error(self, message: str, line: int = 0, col: int = 0) -> None:
        self.errors.append(f"{message} at {line}:{col}")
        self.diagnostics.append(Diag(message, line, col, "error", self.current_source_file))

    def warning(self, message: str, line: int = 0, col: int = 0) -> None:
        self.warnings.append(f"{message} at {line}:{col}")
        self.diagnostics.append(Diag(message, line, col, "warning", self.current_source_file))


class AnalyzerError(Exception):
    def __init__(self, message: str, line: int = 0, col: int = 0):
        self.line = line
        self.col = col
        super().__init__(f"{message} at {line}:{col}")


@dataclass
class Diag:
    """One semantic diagnostic with optional source-file provenance."""

    message: str
    line: int
    col: int
    severity: str = "error"
    file: str | None = None


@dataclass
class ClassInfo:
    name: str
    native_language: str = ""
    native_ancestors: tuple[str, ...] = ()
    native_query_type: str = ""
    native_invocation: str = ""
    # A COM interface's IID global, which QueryInterface casts to it ask for.
    native_iid: str = ""
    # An Objective-C protocol handle: casts to it ask conformsToProtocol: (M3).
    native_protocol: bool = False
    generic_params: list[str] = field(default_factory=list)
    generic_value_params: dict[str, TypeExpr] = field(default_factory=dict)
    fields: dict[str, FieldDecl] = field(default_factory=dict)
    static_fields: dict[str, FieldDecl] = field(default_factory=dict)
    methods: dict[str, MethodDecl] = field(default_factory=dict)
    properties: dict[str, PropertyDecl] = field(default_factory=dict)
    static_properties: dict[str, PropertyDecl] = field(default_factory=dict)
    field_owners: dict[str, str] = field(default_factory=dict)
    method_owners: dict[str, str] = field(default_factory=dict)
    native_method_contracts: dict[str, object] = field(default_factory=dict)
    property_owners: dict[str, str] = field(default_factory=dict)
    instance_storage: list[tuple[str, FieldDecl | PropertyDecl]] = field(default_factory=list)
    constructor: MethodDecl = None
    parent: str = None
    parent_generic_args: list[TypeExpr] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    is_abstract: bool = False
    is_aspect: bool = False
    is_ui: bool = False
    is_cyclable: bool = False


ClassCallableKind = Literal["method", "get", "set"]


@dataclass(frozen=True, slots=True)
class ClassCallableIdentity:
    """Stable semantic identity for one class method or property accessor."""

    owner: str
    kind: ClassCallableKind
    name: str

    def __post_init__(self) -> None:
        if not self.owner or not self.name:
            raise ValueError("class callable identities require an owner and name")
        if self.kind not in {"method", "get", "set"}:
            raise ValueError(f"unknown class callable kind: {self.kind}")

    @classmethod
    def method(cls, owner: str, name: str) -> ClassCallableIdentity:
        return cls(owner, "method", name)

    @classmethod
    def getter(cls, owner: str, name: str) -> ClassCallableIdentity:
        return cls(owner, "get", name)

    @classmethod
    def setter(cls, owner: str, name: str) -> ClassCallableIdentity:
        return cls(owner, "set", name)


@dataclass(frozen=True, slots=True)
class GenericClassCallableDependency:
    """One deferred generic receiver call made by a template callable body."""

    receiver: TypeExpr
    callable: ClassCallableIdentity


@dataclass(frozen=True, slots=True)
class GenericMethodInstanceDependency:
    """One deferred generic-method instance demanded by a template body."""

    owner: str
    method_name: str
    class_arguments: tuple[TypeExpr, ...]
    method_arguments: tuple[TypeExpr, ...]
    line: int = 0
    col: int = 0

    def __post_init__(self) -> None:
        if not self.owner or not self.method_name:
            raise ValueError("generic-method dependencies require an owner and method name")


GenericTemplateDependency = GenericClassCallableDependency | GenericMethodInstanceDependency


@dataclass
class SymbolInfo:
    name: str
    type: TypeExpr
    kind: str = "variable"
    decl_line: int = 0
    decl_col: int = 0
    decl_file: str | None = None
    captures_environment: bool = False
    owned_storage: bool = False
    const_generic: bool = False
    is_weak: bool = False


@dataclass
class Occurrence:
    """An identifier use resolved to its recorded definition site."""

    kind: str
    name: str
    def_file: str | None = None
    def_line: int = 0
    def_col: int = 0


@dataclass
class Scope:
    symbols: dict[str, SymbolInfo] = field(default_factory=dict)
    parent: Scope = None

    def lookup(self, name: str) -> SymbolInfo | None:
        if name in self.symbols:
            return self.symbols[name]
        if self.parent:
            return self.parent.lookup(name)
        return None

    def define(self, name: str, info: SymbolInfo):
        self.symbols[name] = info


@dataclass
class InterfaceInfo:
    name: str
    methods: dict[str, MethodSig] = field(default_factory=dict)
    parent: str = None
    generic_params: list[str] = field(default_factory=list)
    generic_value_params: dict[str, TypeExpr] = field(default_factory=dict)


class SourceMacroNamespace:
    """Immutable declared-name and final-active-definition namespace."""

    def __init__(
        self,
        declared_names: Iterable[str] = (),
        definitions: Mapping[str, SourceSymbolDirective] | None = None,
        undefined_names: Iterable[str] = (),
    ) -> None:
        self._declared_names = frozenset(declared_names)
        self._definitions = MappingProxyType(dict(definitions or {}))
        self._undefined_names = frozenset(undefined_names)

    @classmethod
    def empty(cls) -> SourceMacroNamespace:
        return cls()

    @property
    def declared_names(self) -> frozenset[str]:
        return self._declared_names

    @property
    def definitions(self) -> Mapping[str, SourceSymbolDirective]:
        return self._definitions

    def declared(self, name: str) -> bool:
        return name in self._declared_names

    def active(self, name: str) -> SourceSymbolDirective | None:
        return self._definitions.get(name)

    def undefined(self, name: str) -> bool:
        """Whether some live ``#undef`` names the macro."""

        return name in self._undefined_names

    def code_use_violation(self, name: str) -> str | None:
        """Why code may not use a declared source macro (U1, U2), if it may not.

        Every directive is emitted before the program, so code sees each
        macro's final state, never the one at its own position.
        """

        if not self._undefined_names or name not in self._declared_names:
            return None
        suffix = "btrc emits every #define and #undef before the program"
        if name in self._undefined_names:
            return f"Source macro '{name}' cannot be used in code because it is #undef'd; {suffix}"
        directive = self.active(name)
        if directive is None:
            return None
        reached = next(
            (identifier for identifier in self._reached_identifiers(name) if identifier in self._undefined_names),
            None,
        )
        if reached is None:
            return None
        return (
            f"Source macro '{name}' cannot be used in code because it expands to #undef'd macro '{reached}'; {suffix}"
        )

    def _reached_identifiers(self, name: str) -> list[str]:
        """Replacement identifiers reachable from an active macro, in discovery order."""

        reached: list[str] = []
        pending = [name]
        visiting: set[str] = set()
        while pending:
            current = pending.pop(0)
            if current in visiting:
                continue
            visiting.add(current)
            directive = self.active(current)
            if directive is None:
                continue
            for identifier in directive.replacement_identifiers():
                if identifier not in reached:
                    reached.append(identifier)
                if identifier not in visiting and self.active(identifier) is not None:
                    pending.append(identifier)
        return reached

    def string_spellings(self, name: str, visiting: frozenset[str] = frozenset()) -> tuple[str, ...] | None:
        """The ``"..."`` spellings an object-like macro expands to, or ``None``."""
        directive = self.active(name)
        if directive is None or directive.function_like or name in visiting:
            return None
        pieces = LiteralDecoder.string_pieces(directive.replacement)
        if pieces is None:
            return None
        spellings: list[str] = []
        for piece in pieces:
            if piece.startswith('"'):
                spellings.append(piece)
                continue
            nested = self.string_spellings(piece, visiting | {name})
            if nested is None:
                return None
            spellings.extend(nested)
        return tuple(spellings)

    def unresolved_string_piece(self, expression) -> Identifier | None:
        """The first piece of an adjacent-literal sequence that is no string literal."""
        if not isinstance(expression, StringConcat):
            return None
        for part in expression.parts:
            if isinstance(part, Identifier) and self.string_spellings(part.name) is None:
                return part
        return None

    def string_constant(self, expression) -> bytes | None:
        """Decode a string-constant expression; ``None`` for anything else.

        Every piece decodes separately (translation phase 5 before phase 6),
        so the bytes are exactly those of the C literal, without terminator.
        """
        if isinstance(expression, StringLiteral):
            return LiteralDecoder.decode_string(expression.value)
        if not isinstance(expression, StringConcat):
            return None
        decoded = bytearray()
        for part in expression.parts:
            if isinstance(part, StringLiteral):
                decoded += LiteralDecoder.decode_string(part.value)
                continue
            spellings = self.string_spellings(part.name) if isinstance(part, Identifier) else None
            if spellings is None:
                return None
            for spelling in spellings:
                decoded += LiteralDecoder.decode_string(spelling)
        return bytes(decoded)

    def expands_to_any(self, name: str, identifiers: frozenset[str]) -> bool:
        """Whether an active macro transitively references a target identifier."""
        pending = [name]
        visiting: set[str] = set()
        while pending:
            current = pending.pop()
            if current in visiting:
                continue
            visiting.add(current)
            directive = self.active(current)
            if directive is None:
                continue
            for identifier in directive.replacement_identifiers():
                if identifier in identifiers:
                    return True
                if identifier not in visiting and self.active(identifier) is not None:
                    pending.append(identifier)
        return False


@dataclass
class DeclarationIndex:
    """Mutable declaration facts shared by semantic owners for one run."""

    class_table: dict[str, ClassInfo] = field(default_factory=dict)
    annotation_table: dict[str, AnnotationDecl] = field(default_factory=dict)
    aspect_table: dict[str, ClassDecl] = field(default_factory=dict)
    # Synthetic SAM adapter class name -> enclosing owner class name.
    synthetic_class_owners: dict[str, str] = field(default_factory=dict)
    native_lifetime_operations: set[str] = field(default_factory=set)
    # Lifetime operations a program may call directly, each with its declared
    # unmanaged handle typedefs (package-manifest.md, unmanaged-handles).
    native_unmanaged_releases: dict[str, set[str]] = field(default_factory=dict)
    function_table: dict[str, FunctionDecl] = field(default_factory=dict)
    typedef_table: dict[str, TypeExpr] = field(default_factory=dict)
    struct_table: dict[str, StructDecl] = field(default_factory=dict)
    enum_table: dict[str, list[str]] = field(default_factory=dict)
    interface_table: dict[str, InterfaceInfo] = field(default_factory=dict)
    rich_enum_table: dict[str, RichEnumDecl] = field(default_factory=dict)
    declared_type_names: set[str] = field(default_factory=set)
    top_level_kinds: dict[str, str] = field(default_factory=dict)
    source_macros: SourceMacroNamespace = field(default_factory=SourceMacroNamespace.empty)
    enum_member_owners: dict[str, set[str]] = field(default_factory=dict)
    enum_constant_values: dict[tuple[str, str], int | None] = field(default_factory=dict)
    global_declarations: dict[str, object] = field(default_factory=dict)
    global_definitions: dict[str, object] = field(default_factory=dict)
    struct_definitions: dict[str, object] = field(default_factory=dict)
    definition_index: dict[str, tuple[object, str]] = field(default_factory=dict)

    def declares_type_name(self, name: str) -> bool:
        """Whether a class, struct, enum, interface or typedef is named ``name``."""
        return any(
            name in table
            for table in (
                self.class_table,
                self.struct_table,
                self.enum_table,
                self.rich_enum_table,
                self.interface_table,
                self.typedef_table,
            )
        )

    def can_access_private(self, current_class_name: str | None, owner: str) -> bool:
        """Whether ``current_class_name`` may access private members declared on ``owner``."""
        if not current_class_name or not owner:
            return False
        current: str | None = current_class_name
        seen: set[str] = set()
        while current is not None and current not in seen:
            if current == owner:
                return True
            seen.add(current)
            current = self.synthetic_class_owners.get(current)
        return False


@dataclass(frozen=True)
class InitializerSlot:
    """Where one brace element of an aggregate initializer lands (C11 6.7.9p17).

    ``path`` is the member path from a direct member of the current record,
    through any anonymous members, to the initialized member; a designator
    chain may continue it through nested records' members and through array
    elements, whose step is the ``IndexDesignator`` itself. ``type`` is the
    declared type of the initialized object, or ``None`` for an anonymous
    member, which takes its own braces.
    """

    element: object
    path: tuple
    type: TypeExpr | None
    site: object | None = None

    @property
    def member(self):
        """The leaf storage step: a field, anonymous member or array index."""
        return self.path[-1]


@dataclass(frozen=True)
class InitializerSlotPlan:
    """Every brace element of one record or array initializer mapped to its slot.

    ``slots`` follow source order. ``capacity`` is the number of positional
    slots the record offers, and ``excess`` counts elements that found no
    slot (positional elements past the last member, or a designator that
    names no member).
    """

    initializer: object
    slots: tuple[InitializerSlot, ...]
    capacity: int
    excess: int
    target: object | None = None
    problems: tuple[tuple[str, object], ...] = ()
    extent: int = 0


@dataclass
class AnalyzedProgram:
    program: Program
    generic_instances: dict[str, list[tuple[TypeExpr, ...]]]
    class_table: dict[str, ClassInfo]
    unreached_stdlib_bodies: frozenset[int] = frozenset()
    generic_class_callable_instances: dict[ClassCallableIdentity, list[tuple[TypeExpr, ...]]] = field(
        default_factory=dict
    )
    generic_class_callable_dependencies: dict[ClassCallableIdentity, list[GenericTemplateDependency]] = field(
        default_factory=dict
    )
    generic_class_lifecycle_dependencies: dict[str, list[GenericTemplateDependency]] = field(default_factory=dict)
    generic_method_callable_dependencies: dict[tuple[str, str], list[GenericTemplateDependency]] = field(
        default_factory=dict
    )
    generic_method_instances: dict[tuple[str, str], list[tuple[tuple, tuple]]] = field(default_factory=dict)
    generic_method_call_args: dict[int, tuple] = field(default_factory=dict)
    function_table: dict[str, FunctionDecl] = field(default_factory=dict)
    global_var_types: dict[str, TypeExpr] = field(default_factory=dict)
    # Each global's initializer, which completes an unsized array's extent.
    global_initializers: dict[str, object] = field(default_factory=dict)
    defined_global_names: frozenset[str] = frozenset()
    weak_globals: frozenset[str] = frozenset()
    weak_target_bases: frozenset[str] = frozenset()
    native_owned_globals: frozenset[str] = frozenset()
    native_type_spellings: dict[str, str] = field(default_factory=dict)
    hosted_call_ids: set[int] = field(default_factory=set)
    # Calls of a built-in value constructor or built-in function (gpu-native.md 2.3, 2.4).
    gpu_value_call_ids: set[int] = field(default_factory=set)
    realtime_safe_callables: frozenset[str] = frozenset()
    realtime_bounded_loop_ids: set[int] = field(default_factory=set)
    inferred_blocking_effects: dict[str, str] = field(default_factory=dict)
    typedef_table: dict[str, TypeExpr] = field(default_factory=dict)
    struct_table: dict[str, StructDecl] = field(default_factory=dict)
    node_types: dict[int, TypeExpr] = field(default_factory=dict)
    enum_table: dict[str, list[str]] = field(default_factory=dict)
    interface_table: dict[str, InterfaceInfo] = field(default_factory=dict)
    rich_enum_table: dict[str, RichEnumDecl] = field(default_factory=dict)
    rich_enum_unsafe_default_ids: set[int] = field(default_factory=set)
    array_iteration_capacity_ids: set[int] = field(default_factory=set)
    constant_array_bound_ids: set[int] = field(default_factory=set)
    jump_body_ids: set[int] = field(default_factory=set)
    array_bound_values: dict[int, int] = field(default_factory=dict)
    initializer_slot_plans: dict[int, InitializerSlotPlan] = field(default_factory=dict)
    designator_index_values: dict[int, int] = field(default_factory=dict)
    source_macros: SourceMacroNamespace = field(default_factory=SourceMacroNamespace.empty)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    diags: list[Diag] = field(default_factory=list)
    occurrences: dict[int, Occurrence] = field(default_factory=dict)
    # The typed GPU entry points and call graphs (analyzer/gpu.py), or None
    # for an analysis that ran no GPU pass.
    gpu_program: object | None = None

    def declares_type_name(self, name: str) -> bool:
        """Whether a class, struct, enum, interface or typedef is named ``name``."""
        return any(
            name in table
            for table in (
                self.class_table,
                self.struct_table,
                self.enum_table,
                self.rich_enum_table,
                self.interface_table,
                self.typedef_table,
            )
        )


@dataclass(frozen=True)
class LambdaBodyFacts:
    """Immutable result of StatementAnalyzer's nested-lambda body prewalk."""

    terminates: bool


class AnalysisSession(AnalysisContext):
    """Mutable facts, diagnostics, and provenance for one analysis run.

    The session is deliberately data-only: semantic owners mutate/query these
    facts directly instead of discovering an ``AnalysisContext`` collaborator
    through the session.
    """

    def __init__(self) -> None:
        super().__init__()
        # Only stdlib callable roots are excluded. Nested lambdas follow their enclosing body.
        self.unreached_stdlib_bodies: frozenset[int] = frozenset()
        self.unreached_stdlib_declarations: frozenset[int] = frozenset()
        self.callable_owner_demands: set[str] = set()
        self.generic_instances: dict[str, list[tuple[TypeExpr, ...]]] = {}
        self.generic_class_callable_instances: dict[ClassCallableIdentity, list[tuple[TypeExpr, ...]]] = {}
        self.generic_class_callable_dependencies: dict[ClassCallableIdentity, list[GenericTemplateDependency]] = {}
        self.generic_class_lifecycle_dependencies: dict[str, list[GenericTemplateDependency]] = {}
        self.generic_method_callable_dependencies: dict[tuple[str, str], list[GenericTemplateDependency]] = {}
        self.generic_method_instances: dict[tuple[str, str], list[tuple[tuple, tuple]]] = {}
        self.generic_method_call_args: dict[int, tuple] = {}
        self.generic_resolved_type_facts: list[tuple[TypeExpr, int, int]] = []
        self._hosted_call_ids: set[int] = set()
        self._gpu_value_call_ids: set[int] = set()
        self.scope: Scope = Scope()
        self.global_scope: Scope = self.scope
        self.current_class: ClassInfo | None = None
        self.current_method: MethodDecl | None = None
        self._declaration_type_parameters: frozenset[str] = frozenset()
        self._initializing_variable: str | None = None
        self.current_class_callable: ClassCallableIdentity | None = None
        self.current_callable = None
        self._analyzing_parameter_default = False
        self._analyzing_constructor_default = False
        self._previous_statement = None
        self._standalone_expression_root = None
        self.in_virtual_setter: bool = False
        self.current_return_type: TypeExpr | None = None
        self.node_types: dict[int, TypeExpr] = {}
        self.loop_depth: int = 0
        self.break_depth: int = 0
        self._assignment_target_depth: int = 0
        self._analyzed_array_bounds: set[int] = set()
        self._array_bound_values: dict[int, int] = {}
        self.constant_array_bound_ids: set[int] = set()
        self.jump_body_ids: set[int] = set()
        self.initializer_slot_plans: dict[int, InitializerSlotPlan] = {}
        self.designator_index_values: dict[int, int] = {}
        self.array_iteration_capacity_ids: set[int] = set()
        self.realtime_bounded_loop_ids: set[int] = set()
        self._nonnull_paths: set = set()
        self._flow_unreachable: bool = False
        self._address_escaped_symbols: dict[int, SymbolInfo] = {}
        self.rich_enum_unsafe_default_ids: set[int] = set()
        # Lambda literals spawned directly: their results are Thread<T> results.
        self.spawned_lambda_ids: set[int] = set()
        self.record_occurrences: bool = False
        self.occurrences: dict[int, Occurrence] = {}
        self._lambda_contexts: list[tuple[dict[str, SymbolInfo], dict[str, TypeExpr]]] = []
        self.lambda_body_facts: dict[int, LambdaBodyFacts] = {}
        self.expression_flow_seeds: dict[int, frozenset] = {}
        self.known_nonnull_expression_ids: set[int] = set()
        self.source_visible_runtime_names: frozenset[str] = frozenset()
        self.reported_type_shape_errors: set[tuple[str, int, int]] = set()
        # An inferred collection literal's first mismatch (literal, message,
        # line, col) waits for the end of its statement, where it is reported
        # unless a typed position claimed the literal (contextual_literal_ids).
        self.inferred_literal_mismatches: list[tuple[object, str, int, int]] = []
        self.contextual_literal_ids: set[int] = set()
        self.active_borrows: dict[str, str] = {}
        self.borrower_targets: dict[str, list[str]] = {}
        self.binding_orders: dict[str, int] = {}
        self.next_binding_order: int = 2
        self.unmodeled_include_files: set[object] = set()
        self.weak_target_bases: set[str] = set()

    def declaration_reached(self, declaration) -> bool:
        """Whether a top-level declaration or class is reached by stdlib pruning."""
        return id(declaration) not in self.unreached_stdlib_declarations

    def begin(self, program: Program) -> None:
        """Reset all mutable facts whose lifetime is one analysis run."""
        self.errors = []
        self.warnings = []
        self.diagnostics = []
        self.current_source_file = None
        self.warn_nullable = False
        self.unreached_stdlib_bodies = frozenset()
        self.unreached_stdlib_declarations = frozenset()
        self.callable_owner_demands = set()
        self._hosted_call_ids = set()
        self._gpu_value_call_ids = set()
        self._unresolved_direct_callee_ids = set()
        self._unresolved_c_symbol_reference_ids = set()
        self.array_iteration_capacity_ids = set()
        self.realtime_bounded_loop_ids = set()
        self._analyzed_array_bounds = set()
        self._array_bound_values = {}
        self.constant_array_bound_ids = set()
        self.jump_body_ids = set()
        self.initializer_slot_plans = {}
        self.designator_index_values = {}
        self.rich_enum_unsafe_default_ids = set()
        self.spawned_lambda_ids = set()
        self.generic_resolved_type_facts = []
        self.lambda_body_facts = {}
        self.expression_flow_seeds = {}
        self.known_nonnull_expression_ids = set()
        self._address_escaped_symbols = {}
        self.reported_type_shape_errors = set()
        self.inferred_literal_mismatches = []
        self.contextual_literal_ids = set()
        self.active_borrows = {}
        self.borrower_targets = {}
        self.binding_orders = {}
        self.next_binding_order = 2
        self.unmodeled_include_files = set()
        self.weak_target_bases = set()
        self._declaration_type_parameters = frozenset()
        self._initializing_variable = None

    @contextmanager
    def scope_frame(self, *, isolate_borrows: bool = False) -> Iterator[Scope]:
        """Install and reliably restore one lexical child scope."""
        previous = self.scope
        previous_borrows = dict(self.active_borrows)
        previous_targets = {name: list(targets) for name, targets in self.borrower_targets.items()}
        previous_orders = dict(self.binding_orders)
        self.scope = Scope(parent=previous)
        if isolate_borrows:
            self.active_borrows = {}
            self.borrower_targets = {}
            self.binding_orders = {}
        try:
            yield self.scope
        finally:
            self.scope = previous
            self.active_borrows = previous_borrows
            self.borrower_targets = previous_targets
            self.binding_orders = previous_orders

    @property
    def declaration_type_parameters(self) -> frozenset[str]:
        return self._declaration_type_parameters

    @contextmanager
    def type_parameter_frame(self, names: Iterable[str]) -> Iterator[None]:
        """Expose generic type parameters during declaration-level validation."""
        previous = self._declaration_type_parameters
        self._declaration_type_parameters = previous | frozenset(names)
        try:
            yield
        finally:
            self._declaration_type_parameters = previous

    @property
    def initializing_variable(self) -> str | None:
        return self._initializing_variable

    @contextmanager
    def initializing_variable_frame(self, name: str | None) -> Iterator[None]:
        """Track the explicitly typed variable whose initializer is being analyzed (C11 6.2.1p7)."""
        previous = self._initializing_variable
        self._initializing_variable = name
        try:
            yield
        finally:
            self._initializing_variable = previous

    def local_symbol(
        self,
        name: str,
        type_: TypeExpr,
        kind: str,
        line: int = 0,
        col: int = 0,
        *,
        owned_storage: bool = False,
        is_weak: bool = False,
    ) -> SymbolInfo:
        """SymbolInfo for a locally-defined symbol, stamped with its def site.

        The def site is the (line, col) of the name in the current source file,
        so a later occurrence lookup can point exactly at the declaration.
        """
        return SymbolInfo(
            name,
            type_,
            kind,
            decl_line=line,
            decl_col=col,
            decl_file=self.current_source_file,
            owned_storage=owned_storage,
            is_weak=is_weak,
        )

    @property
    def analyzing_parameter_default(self) -> bool:
        return self._analyzing_parameter_default

    @property
    def analyzing_constructor_default(self) -> bool:
        return self._analyzing_constructor_default

    @contextmanager
    def default_analysis(self, *, constructor: bool = False) -> Iterator[None]:
        previous_parameter = self._analyzing_parameter_default
        previous_constructor = self._analyzing_constructor_default
        self._analyzing_parameter_default = True
        self._analyzing_constructor_default = constructor
        try:
            yield
        finally:
            self._analyzing_parameter_default = previous_parameter
            self._analyzing_constructor_default = previous_constructor

    @property
    def nonnull_paths(self) -> frozenset:
        return frozenset(self._nonnull_paths)

    def replace_nonnull_paths(self, facts) -> None:
        self._nonnull_paths = set(facts)

    @property
    def flow_unreachable(self) -> bool:
        """Whether no execution reaches the code being analyzed (after a throw or an exit)."""
        return self._flow_unreachable

    @property
    def nonnull_flow(self) -> frozenset | None:
        """The current flow: its non-null facts, or None where no execution reaches."""
        return None if self._flow_unreachable else frozenset(self._nonnull_paths)

    def replace_nonnull_flow(self, flow) -> None:
        """Install a joined flow; None marks the code that follows as unreachable."""
        self._flow_unreachable = flow is None
        self._nonnull_paths = set() if flow is None else set(flow)

    def mark_flow_unreachable(self) -> None:
        self.replace_nonnull_flow(None)

    @contextmanager
    def nonnull_frame(self, facts=None, *, reachable: bool = False) -> Iterator[None]:
        """Analyze within a branch; ``reachable`` starts a fresh body (a lambda) that is always reached."""
        previous = self._nonnull_paths
        previous_unreachable = self._flow_unreachable
        self._nonnull_paths = set(previous if facts is None else facts)
        if reachable:
            self._flow_unreachable = False
        try:
            yield
        finally:
            self._nonnull_paths = previous
            self._flow_unreachable = previous_unreachable

    @contextmanager
    def assignment_target(self) -> Iterator[None]:
        self._assignment_target_depth += 1
        try:
            yield
        finally:
            self._assignment_target_depth -= 1

    @property
    def analyzing_assignment_target(self) -> bool:
        return self._assignment_target_depth > 0

    @contextmanager
    def lambda_capture_frame(self, outer_symbols, captures) -> Iterator[None]:
        self._lambda_contexts.append((outer_symbols, captures))
        try:
            yield
        finally:
            self._lambda_contexts.pop()

    @property
    def lambda_capture_contexts(self) -> tuple:
        return tuple(self._lambda_contexts)

    @contextmanager
    def standalone_expression(self, expression) -> Iterator[None]:
        previous = self._standalone_expression_root
        self._standalone_expression_root = expression
        try:
            yield
        finally:
            self._standalone_expression_root = previous

    @property
    def standalone_expression_root(self):
        return self._standalone_expression_root

    @contextmanager
    def statement_sequence(self) -> Iterator[None]:
        previous = self._previous_statement
        self._previous_statement = None
        try:
            yield
        finally:
            self._previous_statement = previous

    def advance_statement(self, statement) -> None:
        self._previous_statement = statement

    @property
    def previous_statement(self):
        return self._previous_statement

    def mark_array_bound(self, bound) -> bool:
        marker = id(bound)
        if marker in self._analyzed_array_bounds:
            return False
        self._analyzed_array_bounds.add(marker)
        return True

    def record_array_bound_value(self, bound, value: int) -> None:
        """Remember the value of a constant declaration bound once it is analyzed."""
        self._array_bound_values[id(bound)] = value

    def array_bound_value(self, bound) -> int | None:
        return self._array_bound_values.get(id(bound))

    @property
    def array_bound_values(self) -> Mapping[int, int]:
        return MappingProxyType(self._array_bound_values)

    def record_hosted_call(self, call) -> None:
        self._hosted_call_ids.add(id(call))

    @property
    def hosted_call_ids(self) -> frozenset[int]:
        return frozenset(self._hosted_call_ids)

    def record_gpu_value_call(self, call) -> None:
        self._gpu_value_call_ids.add(id(call))

    @property
    def gpu_value_call_ids(self) -> frozenset[int]:
        return frozenset(self._gpu_value_call_ids)

    def record_unresolved_symbol(self, expression, *, direct_callee: bool = False) -> None:
        self._unresolved_c_symbol_reference_ids.add(id(expression))
        if direct_callee:
            self._unresolved_direct_callee_ids.add(id(expression))

    @property
    def unresolved_c_symbol_reference_ids(self) -> frozenset[int]:
        return frozenset(self._unresolved_c_symbol_reference_ids)

    @property
    def unresolved_direct_callee_ids(self) -> frozenset[int]:
        return frozenset(self._unresolved_direct_callee_ids)

    def mark_address_escaped(self, symbol) -> None:
        # The symbol itself is kept, not only its id: a symbol whose scope has
        # ended is freed, and a later binding allocated at the same address
        # would otherwise inherit the escape and lose its non-null facts.
        self._address_escaped_symbols[id(symbol)] = symbol

    def address_escaped(self, symbol) -> bool:
        return self._address_escaped_symbols.get(id(symbol)) is symbol

    def forget_address_escaped(self, symbols) -> None:
        for symbol in symbols:
            if self.address_escaped(symbol):
                del self._address_escaped_symbols[id(symbol)]

    def record_node_type(self, node, type_: TypeExpr) -> TypeExpr:
        """Record and return a type fact produced by an analysis owner."""
        self.node_types[id(node)] = type_
        return type_

    @staticmethod
    def semantic_ast_key(value):
        """Return a recursive key containing only semantically comparable fields.

        Generated AST dataclasses mark source locations with ``compare=False``.
        Honouring that schema metadata explicitly keeps declaration contracts
        independent of where equivalent syntax appeared in the source.
        """
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, (list, tuple)):
            return tuple(AnalysisSession.semantic_ast_key(item) for item in value)
        if not is_dataclass(value):
            raise TypeError(f"unsupported semantic AST value: {type(value).__name__}")
        return (
            type(value).__name__,
            tuple(
                (field.name, AnalysisSession.semantic_ast_key(getattr(value, field.name)))
                for field in fields(value)
                if field.compare
            ),
        )


__all__ = [
    "AnalysisContext",
    "AnalysisSession",
    "AnalyzedProgram",
    "AnalyzerError",
    "ClassCallableIdentity",
    "ClassCallableKind",
    "ClassInfo",
    "DeclarationIndex",
    "Diag",
    "GenericClassCallableDependency",
    "GenericMethodInstanceDependency",
    "GenericTemplateDependency",
    "InterfaceInfo",
    "LambdaBodyFacts",
    "Occurrence",
    "Scope",
    "SourceMacroNamespace",
    "SymbolInfo",
]
