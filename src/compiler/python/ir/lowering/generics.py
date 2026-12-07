"""Immutable generic-specialization plans for the ordinary lowering stack."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from operator import attrgetter

from src.compiler.python.analyzer.program import AnalyzedProgram
from src.compiler.python.analyzer.types import TypeIdentity
from src.compiler.python.analyzer.value_generics import ValueGenericEvaluator
from src.compiler.python.syntax.ast.codec import AstJsonCodec
from src.compiler.python.syntax.ast.generated import ClassDecl, MethodDecl, TypeExpr

# One codec serves every freeze and thaw: building a codec per call was most of
# the cost of resolving a generic type (a hundred thousand times per compile).
_CODEC = AstJsonCodec()


class _CopyOnRead(Mapping[str, TypeExpr]):
    """A view of a cached type table whose lookups return deep copies."""

    def __init__(self, table: Mapping[str, TypeExpr]) -> None:
        self._table = table

    def __getitem__(self, name: str) -> TypeExpr:
        return copy.deepcopy(self._table[name])

    def __contains__(self, name: object) -> bool:
        return name in self._table

    def __iter__(self) -> Iterator[str]:
        return iter(self._table)

    def __len__(self) -> int:
        return len(self._table)


@dataclass(frozen=True, slots=True, init=False)
class TypeSubstitution:
    """Deeply immutable concrete bindings for one specialized declaration."""

    _argument_values: tuple[tuple[str, str], ...]
    _typedef_values: tuple[tuple[str, str], ...]
    identity: TypeIdentity
    # The frozen JSON is the identity; the decoded trees are a per-instance
    # cache, filled on first use instead of on every resolve (36 million
    # decodes per BTRSmith compile before this).
    _arguments_cache: dict[str, TypeExpr] | None = field(default=None, compare=False, hash=False, repr=False)
    _typedefs_cache: dict[str, TypeExpr] | None = field(default=None, compare=False, hash=False, repr=False)

    def __init__(
        self,
        arguments: Mapping[str, TypeExpr],
        typedefs: Mapping[str, TypeExpr],
        identity: TypeIdentity,
    ) -> None:
        self._assign(self.freeze(arguments), self.freeze(typedefs), identity)

    @classmethod
    def over_frozen_typedefs(
        cls,
        arguments: Mapping[str, TypeExpr],
        typedef_values: tuple[tuple[str, str], ...],
        identity: TypeIdentity,
    ) -> TypeSubstitution:
        """A substitution over a typedef table `freeze` already froze.

        A specializer shares one frozen table across every declaration it
        plans; freezing it per declaration encoded the whole table hundreds
        of times per lowering session.
        """
        substitution = object.__new__(cls)
        substitution._assign(cls.freeze(arguments), typedef_values, identity)
        return substitution

    def _assign(
        self,
        argument_values: tuple[tuple[str, str], ...],
        typedef_values: tuple[tuple[str, str], ...],
        identity: TypeIdentity,
    ) -> None:
        object.__setattr__(self, "_argument_values", argument_values)
        object.__setattr__(self, "_typedef_values", typedef_values)
        object.__setattr__(self, "identity", identity)
        object.__setattr__(self, "_arguments_cache", None)
        object.__setattr__(self, "_typedefs_cache", None)

    def _arguments(self) -> dict[str, TypeExpr]:
        cached = self._arguments_cache
        if cached is None:
            cached = self._thaw(self._argument_values)
            object.__setattr__(self, "_arguments_cache", cached)
        return cached

    def _typedefs(self) -> dict[str, TypeExpr]:
        cached = self._typedefs_cache
        if cached is None:
            cached = self._thaw(self._typedef_values)
            object.__setattr__(self, "_typedefs_cache", cached)
        return cached

    def lookup_value_literal(self, name: str) -> str | None:
        bound = self._arguments().get(name)
        if bound is None:
            return None
        return ValueGenericEvaluator.c_literal_for_const_generic(bound.base)

    def resolve(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        # Results may be mutated by callers; hand out copies of the cached
        # trees for the parameters this type actually names.
        return self.identity.substitute(
            type_expr, _CopyOnRead(self._arguments()), reference_resolver=self._resolve_typedef
        )

    def applies_to(self, type_expr: TypeExpr | None) -> bool:
        """Whether this substitution binds any parameter in one source type."""
        names = {name for name, _value in self._argument_values}
        typedefs = self._typedefs()

        def references_parameter(candidate: TypeExpr | None, aliases: frozenset[str]) -> bool:
            if candidate is None:
                return False
            if candidate.base in names:
                return True
            if any(references_parameter(argument, aliases) for argument in candidate.generic_args):
                return True
            if candidate.base in typedefs and candidate.base not in aliases:
                return references_parameter(typedefs[candidate.base], aliases | {candidate.base})
            return False

        return references_parameter(type_expr, frozenset())

    def _resolve_typedef(self, type_expr: TypeExpr) -> TypeExpr:
        typedefs = self._typedefs()
        seen: set[str] = set()
        resolved = type_expr
        while resolved.base in typedefs and resolved.base not in seen:
            seen.add(resolved.base)
            resolved = typedefs[resolved.base]
        return resolved if resolved is type_expr else copy.deepcopy(resolved)

    @staticmethod
    def freeze(values: Mapping[str, TypeExpr]) -> tuple[tuple[str, str], ...]:
        """Canonical JSON bindings, sorted by name: a substitution's identity."""
        return tuple(
            sorted(
                (
                    name,
                    json.dumps(_CODEC.encode(value), sort_keys=True, separators=(",", ":")),
                )
                for name, value in values.items()
            )
        )

    @staticmethod
    def _thaw(values: tuple[tuple[str, str], ...]) -> dict[str, TypeExpr]:
        return {name: _CODEC.decode(json.loads(value)) for name, value in values}


@dataclass(frozen=True, slots=True)
class SpecializedDeclarationView[DeclarationT: ClassDecl | MethodDecl]:
    """One declaration plus its immutable concrete type and symbol view."""

    declaration: DeclarationT
    substitution: TypeSubstitution
    symbol: str
    base_name: str
    type_arguments: tuple[TypeExpr, ...]
    selected_callables: frozenset[tuple[str, str]]
    owner_name: str
    owner_symbol: str


type SpecializationView = SpecializedDeclarationView[ClassDecl] | SpecializedDeclarationView[MethodDecl]


class GenericSpecializer:
    """Plan specializations without owning or invoking a second emitter."""

    def __init__(self, analyzed: AnalyzedProgram, type_identity: TypeIdentity) -> None:
        self._analyzed = analyzed
        self._type_identity = type_identity
        self._typedef_values: tuple[tuple[str, str], ...] | None = None

    def class_views(self) -> Iterator[SpecializedDeclarationView[ClassDecl]]:
        declarations = {
            declaration.name: declaration
            for declaration in self._analyzed.program.declarations
            if isinstance(declaration, ClassDecl) and declaration.generic_params
        }
        views = []
        for base_name, instances in self._analyzed.generic_instances.items():
            declaration = declarations.get(base_name)
            info = self._analyzed.class_table.get(base_name)
            if declaration is None or info is None:
                continue
            for arguments in instances:
                views.append(self._view(declaration, base_name, info.generic_params, arguments))
        # Emission order must not depend on the order bodies discovered demand.
        # Leave the analyzer's lists intact: replay and closure use that order.
        return iter(sorted(views, key=attrgetter("symbol")))

    def method_views(self) -> Iterator[SpecializedDeclarationView[MethodDecl]]:
        views = []
        for (class_name, method_name), instances in self._analyzed.generic_method_instances.items():
            info = self._analyzed.class_table.get(class_name)
            if info is None:
                continue
            method_owners = getattr(info, "method_owners", {})
            definition_owner = method_owners.get(method_name, class_name)
            definition_info = self._analyzed.class_table.get(definition_owner) or info
            method = definition_info.methods.get(method_name) or info.methods.get(method_name)
            if method is None:
                continue
            for class_arguments, method_arguments in instances:
                class_subs = self._type_identity.ancestor_substitution(
                    class_name, class_arguments, definition_owner, self._analyzed.class_table
                )
                mapping = {**class_subs, **dict(zip(method.generic_params, method_arguments, strict=True))}
                if self._typedef_values is None:
                    self._typedef_values = TypeSubstitution.freeze(self._analyzed.typedef_table)
                substitution = TypeSubstitution.over_frozen_typedefs(mapping, self._typedef_values, self._type_identity)
                symbol = self._type_identity.method_instance_symbol(
                    class_name, class_arguments, method_name, method_arguments
                )
                views.append(
                    SpecializedDeclarationView(
                        declaration=method,
                        substitution=substitution,
                        symbol=symbol,
                        base_name=f"{class_name}.{method_name}",
                        type_arguments=tuple([*class_arguments, *method_arguments]),
                        selected_callables=frozenset(),
                        owner_name=class_name,
                        owner_symbol=(
                            self._type_identity.specialization_symbol(class_name, class_arguments)
                            if class_arguments
                            else class_name
                        ),
                    )
                )
        return iter(sorted(views, key=attrgetter("symbol")))

    def _view(
        self,
        declaration: ClassDecl,
        base_name: str,
        parameters: Sequence[str],
        arguments: Sequence[TypeExpr],
    ) -> SpecializedDeclarationView[ClassDecl]:
        concrete = tuple(arguments)
        self._type_identity.ensure_supported_generic_arguments(concrete)
        return SpecializedDeclarationView(
            declaration=declaration,
            substitution=self._substitution(parameters, concrete),
            symbol=self._type_identity.specialization_symbol(base_name, concrete),
            base_name=base_name,
            type_arguments=concrete,
            selected_callables=self._selected_class_callables(base_name, concrete),
            owner_name=base_name,
            owner_symbol=self._type_identity.specialization_symbol(base_name, concrete),
        )

    def _selected_class_callables(
        self,
        base_name: str,
        arguments: tuple[TypeExpr, ...],
    ) -> frozenset[tuple[str, str]]:
        expected = self._type_identity.generic_instance_key(base_name, arguments)
        return frozenset(
            (callable_identity.kind, callable_identity.name)
            for callable_identity, instances in self._analyzed.generic_class_callable_instances.items()
            if callable_identity.owner == base_name
            and any(
                self._type_identity.generic_instance_key(callable_identity.owner, instance) == expected
                for instance in instances
            )
        )

    def _substitution(self, parameters: Sequence[str], arguments: Sequence[TypeExpr]) -> TypeSubstitution:
        if self._typedef_values is None:
            self._typedef_values = TypeSubstitution.freeze(self._analyzed.typedef_table)
        return TypeSubstitution.over_frozen_typedefs(
            dict(zip(parameters, arguments, strict=True)), self._typedef_values, self._type_identity
        )
