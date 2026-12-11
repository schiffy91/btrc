"""Immutable hosted-C ABI repository and semantic query policy."""

from __future__ import annotations

import platform
from collections.abc import Mapping, Sequence
from types import MappingProxyType

from src.compiler.python.syntax.ast.generated import CallExpr, CastExpr, Identifier, NullLiteral, TypeExpr

from .declarations import (
    CONSUME,
    MUTATE,
    READ,
    RETURN_ALIAS,
    RETURN_OPAQUE,
    UNKNOWN,
    VALUE,
    HostedFunction,
)
from .generated import (
    HOSTED_ABI_FINGERPRINT,
    HOSTED_FUNCTION_NAMES,
    HOSTED_FUNCTION_ROWS,
    HOSTED_MACRO_NAMES,
    HOSTED_NATIVE_NAMES,
    HOSTED_NORETURN_FUNCTIONS,
    HOSTED_OBJECT_NAMES,
    HOSTED_PLATFORM_FAMILIES,
    HOSTED_PLATFORM_FUNCTION_NAMES,
    HOSTED_PLATFORM_MACRO_NAMES,
    HOSTED_PLATFORM_OBJECT_NAMES,
    HOSTED_PLATFORM_TARGETS,
    HOSTED_PLATFORM_TYPE_NAMES,
    HOSTED_PLATFORM_TYPEDEF_NAMES,
    HOSTED_RUNTIME_ADOPTING_HELPERS,
    HOSTED_STDLIB_SOURCE_MARKER,
    HOSTED_TYPE_NAMES,
    HOSTED_TYPEDEF_NAMES,
    HOSTED_USER_SOURCE_MARKER,
    TARGET_ARCHITECTURE_ALIASES,
    TARGET_DEFAULT_ENVIRONMENTS,
    TARGET_LABEL_ALIASES,
    TARGET_ROWS,
    GeneratedTargetRow,
)


class HostedAbiRepository:
    """Own exact declarations, hosted namespaces, and all ABI queries."""

    # The five kinds of [platform] name a target row can lack.
    PLATFORM_KINDS = ("functions", "macros", "objects", "types", "typedefs")

    def __init__(self) -> None:
        functions = {row.name: HostedFunction.from_generated(row) for row in HOSTED_FUNCTION_ROWS}
        if len(functions) != len(HOSTED_FUNCTION_ROWS):
            raise ValueError("generated hosted ABI contains duplicate exact functions")
        self._functions = MappingProxyType(functions)
        self._function_names = frozenset(HOSTED_FUNCTION_NAMES)
        self._macros = frozenset(HOSTED_MACRO_NAMES)
        self._objects = frozenset(HOSTED_OBJECT_NAMES)
        self._types = frozenset(HOSTED_TYPE_NAMES)
        self._typedefs = frozenset(HOSTED_TYPEDEF_NAMES)
        # The spec spells the four namespaces and not their union (hosted-abi-families.md).
        self._owned = self._function_names | self._macros | self._objects | self._types
        self._native = frozenset(HOSTED_NATIVE_NAMES)
        self._runtime_adopting = frozenset(HOSTED_RUNTIME_ADOPTING_HELPERS)
        self._noreturn = frozenset(HOSTED_NORETURN_FUNCTIONS)
        self._platform_functions = frozenset(HOSTED_PLATFORM_FUNCTION_NAMES)
        self._platform_macros = frozenset(HOSTED_PLATFORM_MACRO_NAMES)
        self._platform_objects = frozenset(HOSTED_PLATFORM_OBJECT_NAMES)
        self._platform_types = frozenset(HOSTED_PLATFORM_TYPE_NAMES)
        self._platform_typedefs = frozenset(HOSTED_PLATFORM_TYPEDEF_NAMES)
        self._platform_unavailable: dict[str, Mapping[str, frozenset[str]]] = {}
        self._platform_unavailable_names: dict[str, frozenset[str]] = {}

    @property
    def functions(self) -> Mapping[str, HostedFunction]:
        return self._functions

    @property
    def function_names(self) -> frozenset[str]:
        return self._function_names

    @property
    def macros(self) -> frozenset[str]:
        return self._macros

    @property
    def objects(self) -> frozenset[str]:
        return self._objects

    @property
    def types(self) -> frozenset[str]:
        return self._types

    @property
    def typedefs(self) -> frozenset[str]:
        return self._typedefs

    @property
    def owned_names(self) -> frozenset[str]:
        return self._owned

    @property
    def native_names(self) -> frozenset[str]:
        return self._native

    @property
    def noreturn_function_names(self) -> frozenset[str]:
        """Hosted functions that never return to their caller."""
        return self._noreturn

    @property
    def platform_function_names(self) -> frozenset[str]:
        return self._platform_functions

    @property
    def platform_macro_names(self) -> frozenset[str]:
        return self._platform_macros

    @property
    def platform_object_names(self) -> frozenset[str]:
        return self._platform_objects

    @property
    def platform_type_names(self) -> frozenset[str]:
        return self._platform_types

    @property
    def platform_typedef_names(self) -> frozenset[str]:
        return self._platform_typedefs

    def platform_unavailable(self, label: str) -> Mapping[str, frozenset[str]]:
        """The ``[platform]`` names the row ``label`` does not declare, by kind.

        The generated tables are factored by family (hosted-abi-families.md):
        a row's names are its own plus those of its family, that family's
        parent, and so on to a family without one. A label without a table (no
        known target) has none.
        """
        expanded = self._platform_unavailable.get(label)
        if expanded is None:
            names: dict[str, frozenset[str]] = dict.fromkeys(self.PLATFORM_KINDS, frozenset())
            row = HOSTED_PLATFORM_TARGETS.get(label)
            if row is not None:
                for kind in self.PLATFORM_KINDS:
                    names[kind] |= getattr(row, kind)
                family = row.family
                while family is not None:
                    shared = HOSTED_PLATFORM_FAMILIES.get(family)
                    if shared is None:
                        raise ValueError(f"generated hosted ABI names unknown platform family {family!r}")
                    for kind in self.PLATFORM_KINDS:
                        names[kind] |= getattr(shared, kind)
                    family = shared.parent
            expanded = MappingProxyType(names)
            self._platform_unavailable[label] = expanded
        return expanded

    def platform_unavailable_names(self, label: str) -> frozenset[str]:
        """Every ``[platform]`` name the row ``label`` does not declare, of any kind.

        One identifier set serves all five kinds (platform-target-contract.md
        §2.3), so a name is unavailable in every kind it has or in none; a
        label without a table (no known target) has none.
        """
        names = self._platform_unavailable_names.get(label)
        if names is None:
            names = frozenset().union(*self.platform_unavailable(label).values())
            self._platform_unavailable_names[label] = names
        return names

    @property
    def stdlib_source_marker(self) -> str:
        return HOSTED_STDLIB_SOURCE_MARKER

    @property
    def user_source_marker(self) -> str:
        return HOSTED_USER_SOURCE_MARKER

    @property
    def fingerprint(self) -> str:
        return HOSTED_ABI_FINGERPRINT

    def function(self, name: str) -> HostedFunction | None:
        return self._functions.get(name)

    _REALTIME_SAFE_MATH_FUNCTIONS = frozenset(
        {
            "tanhf",
            "sinf",
            "cosf",
            "tanf",
            "asinf",
            "acosf",
            "atanf",
            "atan2f",
            "sinhf",
            "coshf",
            "expf",
            "exp2f",
            "logf",
            "log2f",
            "log10f",
            "sqrtf",
            "fabsf",
            "fmaxf",
            "fminf",
            "floorf",
            "ceilf",
            "truncf",
            "roundf",
            "powf",
            "fmaf",
            "copysignf",
            "hypotf",
            "cbrtf",
            "tanh",
            "sin",
            "cos",
            "tan",
            "asin",
            "acos",
            "atan",
            "atan2",
            "sinh",
            "cosh",
            "exp",
            "exp2",
            "log",
            "log2",
            "log10",
            "sqrt",
            "fabs",
            "fmax",
            "fmin",
            "floor",
            "ceil",
            "trunc",
            "round",
            "pow",
            "fma",
            "copysign",
            "hypot",
            "cbrt",
        }
    )

    def realtime_effect(self, name: str) -> str:
        if name in self._REALTIME_SAFE_MATH_FUNCTIONS:
            return "safe"
        spec = self.function(name)
        return spec.realtime_effect if spec is not None else "unknown"

    @property
    def realtime_safe_names(self) -> frozenset[str]:
        return (
            frozenset(name for name, spec in self._functions.items() if spec.realtime_effect == "safe")
            | self._REALTIME_SAFE_MATH_FUNCTIONS
        )

    def callback_capable(self, name: str) -> bool:
        """Whether hosted function ``name`` can run btrc code before it returns.

        A call to one can come back with the thread's error pending, so lowering
        guards it. A hosted function with no such row cannot.
        """

        spec = self.function(name)
        return spec is not None and spec.callback_capable

    def owned_name(self, name: str) -> bool:
        return name in self._owned

    def macro_name(self, name: str) -> bool:
        return name in self._macros

    def function_owned_name(self, name: str) -> bool:
        return name in self._function_names

    def macro_reference_requires_semantic_call(self, name: str) -> bool:
        if not self.function_owned_name(name):
            return False
        spec = self.function(name)
        if spec is None or spec.parameters is None or spec.variadic:
            return True
        semantic_result = spec.semantic_result or spec.result
        if semantic_result.pointer_depth > 0:
            return True
        return any(
            effect != (READ if parameter.pointer_depth > 0 else VALUE)
            for parameter, effect in zip(spec.parameters, spec.effects)
        )

    def semantic_result(self, name: str) -> TypeExpr | None:
        spec = self.function(name)
        if spec is None:
            return None
        return (spec.semantic_result or spec.result).as_type_expr()

    def raw_lifetime_arity(self, name: str) -> int | None:
        spec = self.function(name)
        return spec.raw_lifetime_arity if spec is not None else None

    def parameter_effect(self, name: str, index: int) -> str:
        spec = self.function(name)
        if spec is None or not 0 <= index < len(spec.effects):
            return UNKNOWN
        return spec.effects[index]

    def parameter_is_nonescaping(self, name: str, index: int) -> bool:
        return self.parameter_effect(name, index) in {READ, MUTATE, VALUE}

    def parameter_is_read_only_borrow(self, name: str, index: int) -> bool:
        spec = self.function(name)
        if spec is None or spec.parameters is None or not 0 <= index < len(spec.parameters):
            return False
        effect = self.parameter_effect(name, index)
        return effect == READ or (effect == VALUE and spec.parameters[index].pointer_depth == 0)

    def return_alias_parameter(self, name: str) -> int | None:
        spec = self.function(name)
        if spec is None or spec.return_effect != RETURN_ALIAS:
            return None
        return spec.return_alias_parameter

    def return_effect(self, name: str, *, alias_argument_is_null: bool = False) -> str:
        spec = self.function(name)
        if spec is None:
            return RETURN_OPAQUE
        if alias_argument_is_null and spec.return_alias_null_effect is not None:
            return spec.return_alias_null_effect
        return spec.return_effect

    def return_deallocator(self, name: str, *, alias_argument_is_null: bool = False) -> str | None:
        spec = self.function(name)
        if spec is None:
            return None
        if alias_argument_is_null and spec.return_alias_null_effect is not None:
            return spec.return_alias_null_deallocator
        return spec.return_deallocator

    def return_alias_shape(self, name: str) -> str | None:
        spec = self.function(name)
        return spec.return_alias_shape if spec is not None else None

    def consume_deallocator(self, name: str) -> str | None:
        spec = self.function(name)
        return spec.consume_deallocator if spec is not None else None

    def source_helper_adopts_raw_string(self, name: str, index: int) -> bool:
        return name in self._runtime_adopting and index == 0 and self.parameter_effect(name, index) == CONSUME

    def alias_argument_is_provably_null(self, name: str, arguments: Sequence[object]) -> bool:
        spec = self.function(name)
        if spec is None or spec.return_alias_parameter is None:
            return False
        index = spec.return_alias_parameter
        if not 0 <= index < len(arguments):
            return False
        expression = arguments[index]
        while isinstance(expression, CastExpr):
            expression = expression.expr
        return isinstance(expression, NullLiteral) or (isinstance(expression, Identifier) and expression.name == "NULL")

    def source_function_symbol(self, name: str) -> str:
        return f"__btrc_source_{name}" if self.owned_name(name) else name

    def resolved_alias_argument(self, expression: object, hosted_call_ids: set[int]) -> object | None:
        """Return the aliased operand only for an analyzer-resolved hosted call."""

        if (
            not isinstance(expression, CallExpr)
            or not isinstance(expression.callee, Identifier)
            or id(expression) not in hosted_call_ids
        ):
            return None
        index = self.return_alias_parameter(expression.callee.name)
        if index is None or not 0 <= index < len(expression.args):
            return None
        return expression.args[index]


class TargetSelectionError(ValueError):
    """A target spelling, or a host, that names no target row."""


class TargetRepository:
    """Own target selection: label parsing, canonical labels and host inference.

    Every accepted spelling and every message comes from the generated
    ``targets.toml`` rows (platform-target-contract.md §1.4-§1.7); the
    self-hosted ``FePackageTarget`` reads the same rows.
    """

    UNKNOWN_HOST_MESSAGE = "cannot infer a supported target from this host; pass --target"

    # The host seam: lowercase ``platform.system()``/``platform.machine()``
    # spellings and the normalized tokens they name. Anything else, Python
    # 3.13's ``ios`` and ``android`` included, is no compiler host.
    _HOST_SYSTEMS = MappingProxyType({"darwin": "macos", "linux": "linux", "windows": "windows"})
    _HOST_MACHINES = MappingProxyType({"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"})

    @classmethod
    def labels(cls) -> tuple[str, ...]:
        """Every canonical label, sorted."""

        return tuple(sorted(row.label for row in TARGET_ROWS))

    @classmethod
    def compiler_host_rows(cls) -> tuple[GeneratedTargetRow, ...]:
        """The rows a compiler may run on, in label order."""

        return tuple(row for row in TARGET_ROWS if row.compiler_host)

    @classmethod
    def default_environment(cls, operating_system: str) -> str:
        return TARGET_DEFAULT_ENVIRONMENTS.get(operating_system, "")

    @classmethod
    def unsupported_message(cls, raw: str) -> str:
        return f"unsupported target '{raw}'; expected one of {', '.join(cls.labels())}"

    @classmethod
    def row(cls, operating_system: str, architecture: str, environment: str) -> GeneratedTargetRow | None:
        """The row for one normalized triple of axes, if there is one."""

        for row in TARGET_ROWS:
            if (row.operating_system, row.architecture, row.environment) == (
                operating_system,
                architecture,
                environment,
            ):
                return row
        return None

    @classmethod
    def parse(cls, value: str) -> GeneratedTargetRow:
        """The row ``OS-ARCH[-ENV]`` names, through the aliases and default environment."""

        raw = value if isinstance(value, str) else ""
        normalized = TARGET_LABEL_ALIASES.get(raw, raw)
        parts = normalized.split("-")
        if len(parts) in (2, 3) and all(parts):
            operating_system = parts[0]
            architecture = TARGET_ARCHITECTURE_ALIASES.get(parts[1], parts[1])
            environment = parts[2] if len(parts) == 3 else cls.default_environment(operating_system)
            row = cls.row(operating_system, architecture, environment)
            if row is not None:
                return row
        raise TargetSelectionError(cls.unsupported_message(raw))

    @classmethod
    def host(cls, system: str | None = None, machine: str | None = None) -> GeneratedTargetRow | None:
        """The compiler-host row of this interpreter (or of the given seam values), else none."""

        operating_system = cls._HOST_SYSTEMS.get((platform.system() if system is None else system).lower())
        architecture = cls._HOST_MACHINES.get((platform.machine() if machine is None else machine).lower())
        if operating_system is None or architecture is None:
            return None
        row = cls.row(operating_system, architecture, cls.default_environment(operating_system))
        return row if row is not None and row.compiler_host else None


HOSTED_ABI = HostedAbiRepository()
