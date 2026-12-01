"""Validated hosted-C ABI manifest and compiler catalog generation."""

from __future__ import annotations

import hashlib
import itertools
import json
import re
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from . import GeneratedArtifact, GeneratedSourceStyle
from .manifest_fields import ManifestFields
from .runtime import RuntimeManifest


class HostedAbiManifestError(ValueError):
    """The shared hosted-ABI specification is malformed or inconsistent."""


@dataclass(frozen=True, slots=True)
class HostedAbiTypeSpec:
    """One exact C type shape used at a hosted function boundary."""

    base: str
    pointer_depth: int
    is_const: bool
    generic_args: tuple[HostedAbiTypeSpec, ...] = ()

    def canonical(self) -> dict[str, object]:
        result: dict[str, object] = {
            "base": self.base,
            "pointer_depth": self.pointer_depth,
            "is_const": self.is_const,
        }
        if self.generic_args:
            result["generic_args"] = [argument.canonical() for argument in self.generic_args]
        return result


@dataclass(frozen=True, slots=True)
class HostedAbiParameterSpec:
    """One exact hosted parameter and its ownership effect."""

    type_shape: HostedAbiTypeSpec
    effect: str
    callback_lifetime: str | None = None

    def canonical(self) -> dict[str, object]:
        result = {**self.type_shape.canonical(), "effect": self.effect}
        if self.callback_lifetime is not None:
            result["callback_lifetime"] = self.callback_lifetime
        return result


@dataclass(frozen=True, slots=True)
class HostedAbiFunctionSpec:
    """One exact hosted function signature and lifetime contract."""

    name: str
    origin: str
    result: HostedAbiTypeSpec
    parameters_known: bool
    parameters: tuple[HostedAbiParameterSpec, ...]
    variadic: bool
    semantic_result: HostedAbiTypeSpec | None
    return_effect: str
    return_alias_parameter: int | None
    return_alias_null_effect: str | None
    raw_lifetime: bool
    return_deallocator: str | None
    return_alias_shape: str | None
    consume_deallocator: str | None
    return_alias_null_deallocator: str | None
    realtime_effect: str
    # The function can run btrc code before it returns: it calls a callback it
    # was passed, or it delivers a signal or forks into registered handlers
    # (docs/design/error-return-exceptions.md, section 4.3).
    callback_capable: bool = False

    def canonical(self) -> dict[str, object]:
        return {
            "name": self.name,
            "origin": self.origin,
            "result": self.result.canonical(),
            "parameters_known": self.parameters_known,
            "parameters": [parameter.canonical() for parameter in self.parameters],
            "variadic": self.variadic,
            "semantic_result": (self.semantic_result.canonical() if self.semantic_result is not None else None),
            "return_effect": self.return_effect,
            "return_alias_parameter": self.return_alias_parameter,
            "return_alias_null_effect": self.return_alias_null_effect,
            "raw_lifetime": self.raw_lifetime,
            "return_deallocator": self.return_deallocator,
            "return_alias_shape": self.return_alias_shape,
            "consume_deallocator": self.consume_deallocator,
            "return_alias_null_deallocator": self.return_alias_null_deallocator,
            "realtime_effect": self.realtime_effect,
            "callback_capable": self.callback_capable,
        }


@dataclass(frozen=True, slots=True)
class HostedAbiNameSets:
    """Complete compiler-owned hosted namespaces and native audit sets."""

    functions: tuple[str, ...]
    macros: tuple[str, ...]
    objects: tuple[str, ...]
    types: tuple[str, ...]
    typedefs: tuple[str, ...]
    native: tuple[str, ...]
    runtime_adopting_helpers: tuple[str, ...]
    noreturn: tuple[str, ...]

    @property
    def owned(self) -> tuple[str, ...]:
        """Every name the hosted ABI owns: its functions, macros, objects and types, sorted.

        The spec does not spell this union, and neither do the generated
        modules: each compiler's hosted-ABI owner takes it the same way.
        """

        return tuple(sorted({*self.functions, *self.macros, *self.objects, *self.types}))

    def canonical(self) -> dict[str, object]:
        return {
            "functions": list(self.functions),
            "macros": list(self.macros),
            "objects": list(self.objects),
            "types": list(self.types),
            "typedefs": list(self.typedefs),
            "native": list(self.native),
            "runtime_adopting_helpers": list(self.runtime_adopting_helpers),
            "noreturn": list(self.noreturn),
        }


@dataclass(frozen=True, slots=True)
class HostedAbiPlatformSets:
    """Names contributed by supported hosted platform headers."""

    functions: tuple[str, ...]
    macros: tuple[str, ...]
    objects: tuple[str, ...]
    types: tuple[str, ...]
    typedefs: tuple[str, ...]

    def canonical(self) -> dict[str, object]:
        return {
            "functions": list(self.functions),
            "macros": list(self.macros),
            "objects": list(self.objects),
            "types": list(self.types),
            "typedefs": list(self.typedefs),
        }


@dataclass(frozen=True, slots=True)
class HostedAbiPlatformFamilySpec:
    """The ``[platform]`` names every member of one family lacks, beyond what its parent lists.

    Schema 5's ``[[platform_families]]`` (hosted-abi-families.md): a factoring
    device only. Nothing selects on a family; a target's names are its own
    lists plus those of every family on its chain.
    """

    family: str
    parent: str | None
    functions: tuple[str, ...]
    macros: tuple[str, ...]
    objects: tuple[str, ...]
    types: tuple[str, ...]
    typedefs: tuple[str, ...]

    def canonical(self) -> dict[str, object]:
        return {
            "family": self.family,
            "parent": self.parent,
            **{f"unavailable_{kind}": list(getattr(self, kind)) for kind in HostedAbiPlatformTargetSpec.KINDS},
        }


@dataclass(frozen=True, slots=True)
class HostedAbiPlatformTargetSpec:
    """The ``[platform]`` names one target row's C compile does not declare, kind by kind.

    ``[[platform_targets]]`` (platform-target-contract.md §2.2): each list is a
    sorted subset of the matching ``[platform]`` list, and ``source`` says where
    the row was extracted. Since schema 5 the lists hold only what the row's
    ``family`` chain does not already list; a row with no family lists
    everything itself, as ``HostedAbiPlatformTree.expanded`` returns it.
    """

    target: str
    family: str | None
    functions: tuple[str, ...]
    macros: tuple[str, ...]
    objects: tuple[str, ...]
    types: tuple[str, ...]
    typedefs: tuple[str, ...]
    source: str

    KINDS = ("functions", "macros", "objects", "types", "typedefs")

    def canonical(self) -> dict[str, object]:
        return {
            "target": self.target,
            "family": self.family,
            **{f"unavailable_{kind}": list(getattr(self, kind)) for kind in self.KINDS},
            "source": self.source,
        }


class HostedAbiPlatformTree:
    """The family layer of the availability tables: expansion and canonical factoring.

    hosted-abi-families.md. Constructing one checks that the tables form a
    forest: unique names, known ``parent`` and ``family`` references, no cycle.
    """

    def __init__(
        self,
        families: tuple[HostedAbiPlatformFamilySpec, ...],
        targets: tuple[HostedAbiPlatformTargetSpec, ...],
    ) -> None:
        self._families: dict[str, HostedAbiPlatformFamilySpec] = {}
        for family in families:
            if family.family in self._families:
                raise HostedAbiManifestError(f"platform_families lists family {family.family!r} more than once")
            self._families[family.family] = family
        self._targets: dict[str, HostedAbiPlatformTargetSpec] = {}
        for target in targets:
            if target.target in self._targets:
                raise HostedAbiManifestError(f"platform_targets lists target {target.target!r} more than once")
            self._targets[target.target] = target
        for family in families:
            if family.parent is not None and family.parent not in self._families:
                raise HostedAbiManifestError(
                    f"platform_families[{family.family!r}].parent names unknown family {family.parent!r}"
                )
        for family in families:
            seen = {family.family}
            parent = family.parent
            while parent is not None:
                if parent in seen:
                    raise HostedAbiManifestError(f"platform_families[{parent!r}] is its own ancestor")
                seen.add(parent)
                parent = self._families[parent].parent
        for target in targets:
            if target.family is not None and target.family not in self._families:
                raise HostedAbiManifestError(
                    f"platform_targets[{target.target!r}].family names unknown family {target.family!r}"
                )

    @property
    def families(self) -> tuple[HostedAbiPlatformFamilySpec, ...]:
        return tuple(self._families.values())

    @property
    def targets(self) -> tuple[HostedAbiPlatformTargetSpec, ...]:
        return tuple(self._targets.values())

    def chain(self, family: str | None) -> tuple[HostedAbiPlatformFamilySpec, ...]:
        """The families a row inherits from, nearest first."""

        rows = []
        while family is not None:
            row = self._families[family]
            rows.append(row)
            family = row.parent
        return tuple(rows)

    def expanded(self) -> tuple[HostedAbiPlatformTargetSpec, ...]:
        """Every target as a complete row with no family: the expansion rule."""

        rows = []
        for target in self._targets.values():
            chain = self.chain(target.family)
            lists = {
                kind: tuple(
                    sorted({*getattr(target, kind), *(name for family in chain for name in getattr(family, kind))})
                )
                for kind in HostedAbiPlatformTargetSpec.KINDS
            }
            rows.append(replace(target, family=None, **lists))
        return tuple(rows)

    def factored(self) -> HostedAbiPlatformTree:
        """The same forest and meaning with canonical lists."""

        return self.factoring(
            {family.family: family.parent for family in self._families.values()},
            tuple(replace(row, family=self._targets[row.target].family) for row in self.expanded()),
        )

    @classmethod
    def factoring(
        cls, parents: dict[str, str | None], complete: tuple[HostedAbiPlatformTargetSpec, ...]
    ) -> HostedAbiPlatformTree:
        """The canonical tables for ``complete`` rows placed in a forest.

        ``parents`` maps every family to its parent. Each row lists everything
        itself and names the family it is placed in. A family then lists what
        every target under it lacks and its parent does not already list, and a
        target lists what remains.
        """

        empty = dict.fromkeys(HostedAbiPlatformTargetSpec.KINDS, ())
        shape = cls(
            tuple(HostedAbiPlatformFamilySpec(family=name, parent=parent, **empty) for name, parent in parents.items()),
            complete,
        )
        by_label = {row.target: row for row in complete}
        members: dict[str, list[str]] = {name: [] for name in parents}
        for row in complete:
            for family in shape.chain(row.family):
                members[family.family].append(row.target)
        common: dict[str, dict[str, frozenset[str]]] = {}
        for name, labels in members.items():
            if not labels:
                raise HostedAbiManifestError(f"platform_families[{name!r}] groups no target")
            common[name] = {
                kind: frozenset.intersection(*(frozenset(getattr(by_label[label], kind)) for label in labels))
                for kind in HostedAbiPlatformTargetSpec.KINDS
            }

        def inherited(family: str | None, kind: str) -> frozenset[str]:
            return common[family][kind] if family is not None else frozenset()

        families = tuple(
            replace(
                row,
                **{
                    kind: tuple(sorted(common[row.family][kind] - inherited(row.parent, kind)))
                    for kind in HostedAbiPlatformTargetSpec.KINDS
                },
            )
            for row in shape.families
        )
        targets = tuple(
            replace(
                row,
                **{
                    kind: tuple(sorted(frozenset(getattr(row, kind)) - inherited(row.family, kind)))
                    for kind in HostedAbiPlatformTargetSpec.KINDS
                },
            )
            for row in complete
        )
        return cls(families, targets)

    def validate_canonical(self) -> None:
        """Refuse a second spelling of the same tree and meaning (hosted-abi-families.md rules 6, 11, 12)."""

        children: dict[str, list[HostedAbiPlatformFamilySpec | HostedAbiPlatformTargetSpec]] = {
            name: [] for name in self._families
        }
        rows: list[tuple[str, HostedAbiPlatformFamilySpec | HostedAbiPlatformTargetSpec, str | None]] = []
        for family in self._families.values():
            rows.append((f"platform_families[{family.family!r}]", family, family.parent))
            if family.parent is not None:
                children[family.parent].append(family)
        for target in self._targets.values():
            rows.append((f"platform_targets[{target.target!r}]", target, target.family))
            if target.family is not None:
                children[target.family].append(target)
        for name, grouped in children.items():
            if len(grouped) < 2:
                raise HostedAbiManifestError(f"platform_families[{name!r}] groups fewer than two rows")
            if not any(getattr(self._families[name], kind) for kind in HostedAbiPlatformTargetSpec.KINDS):
                raise HostedAbiManifestError(f"platform_families[{name!r}] lists no name")
        for context, row, above in rows:
            for ancestor in self.chain(above):
                for kind in HostedAbiPlatformTargetSpec.KINDS:
                    repeated = sorted(set(getattr(row, kind)) & set(getattr(ancestor, kind)))
                    if repeated:
                        raise HostedAbiManifestError(
                            f"{context}.unavailable_{kind} repeats names family {ancestor.family!r} lists: "
                            f"{repeated[:5]!r}"
                        )
        for name, grouped in children.items():
            for kind in HostedAbiPlatformTargetSpec.KINDS:
                shared = sorted(set.intersection(*(set(getattr(row, kind)) for row in grouped)))
                if shared:
                    raise HostedAbiManifestError(
                        f"platform_families[{name!r}].unavailable_{kind} omits names every member lists: {shared[:5]!r}"
                    )


@dataclass(frozen=True, slots=True)
class HostedAbiProvenanceSpec:
    """Compiler-authenticated source markers used by trust decisions."""

    stdlib_source_marker: str
    user_source_marker: str

    def canonical(self) -> dict[str, object]:
        return {
            "stdlib_source_marker": self.stdlib_source_marker,
            "user_source_marker": self.user_source_marker,
        }


@dataclass(frozen=True, slots=True)
class HostedAbiLimitsSpec:
    """Translation limits both compilers enforce, like C11 5.2.4.1's."""

    generic_argument_nesting: int

    def canonical(self) -> dict[str, object]:
        return {"generic_argument_nesting": self.generic_argument_nesting}


@dataclass(frozen=True, slots=True)
class HostedAbiManifest:
    """Validated authoritative hosted ABI shared by both compilers."""

    _FIELDS = ManifestFields(HostedAbiManifestError)

    schema_version: int
    provenance: HostedAbiProvenanceSpec
    limits: HostedAbiLimitsSpec
    names: HostedAbiNameSets
    platform: HostedAbiPlatformSets
    functions: tuple[HostedAbiFunctionSpec, ...]
    platform_families: tuple[HostedAbiPlatformFamilySpec, ...]
    platform_targets: tuple[HostedAbiPlatformTargetSpec, ...]

    SCHEMA_VERSION = 6
    # btrc's own namespace: the runtime is ported to every row, never filtered.
    RUNTIME_PREFIXES = ("btrc_", "Btrc", "BTRC_", "__btrc_")
    _ROOT_KEYS = frozenset(
        {"schema_version", "provenance", "limits", "names", "platform", "functions", "platform_targets"}
    )
    _PLATFORM_LIST_KEYS = frozenset(f"unavailable_{kind}" for kind in HostedAbiPlatformTargetSpec.KINDS)
    _PLATFORM_FAMILY_REQUIRED_KEYS = _PLATFORM_LIST_KEYS | frozenset({"family"})
    _PLATFORM_FAMILY_KEYS = _PLATFORM_FAMILY_REQUIRED_KEYS | frozenset({"parent"})
    _PLATFORM_TARGET_REQUIRED_KEYS = _PLATFORM_LIST_KEYS | frozenset({"target", "source"})
    _PLATFORM_TARGET_KEYS = _PLATFORM_TARGET_REQUIRED_KEYS | frozenset({"family"})
    _FAMILY_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
    _PROVENANCE_KEYS = frozenset({"stdlib_source_marker", "user_source_marker"})
    _LIMIT_KEYS = frozenset({"generic_argument_nesting"})
    _NAME_KEYS = frozenset(
        {
            "functions",
            "macros",
            "objects",
            "types",
            "typedefs",
            "native",
            "runtime_adopting_helpers",
            "noreturn",
        }
    )
    _PLATFORM_KEYS = frozenset({"functions", "macros", "objects", "types", "typedefs"})
    _FUNCTION_REQUIRED_KEYS = frozenset({"name", "origin", "result", "parameters"})
    # What an omitted key means. A record never spells one of these values where
    # it is the default. return_effect has its default only for a scalar result,
    # and raw_lifetime only for a record that consumes no pointer or is a
    # runtime-adopting helper (hosted-abi-families.md).
    _FUNCTION_DEFAULTS = MappingProxyType(
        {
            "parameters_known": True,
            "variadic": False,
            "return_effect": "value",
            "raw_lifetime": False,
            "realtime_effect": "unknown",
            "callback_capable": False,
        }
    )
    _FUNCTION_OPTIONAL_KEYS = frozenset(
        {
            "parameters_known",
            "variadic",
            "return_effect",
            "raw_lifetime",
            "semantic_result",
            "return_alias_parameter",
            "return_alias_null_effect",
            "return_deallocator",
            "return_alias_shape",
            "consume_deallocator",
            "return_alias_null_deallocator",
            "realtime_effect",
            "callback_capable",
        }
    )
    _TYPE_REQUIRED_KEYS = frozenset({"base", "pointer_depth", "is_const"})
    _TYPE_KEYS = _TYPE_REQUIRED_KEYS | frozenset({"generic_args"})
    _PARAMETER_KEYS = _TYPE_KEYS | frozenset({"effect", "callback_lifetime"})
    _PARAMETER_REQUIRED_KEYS = _TYPE_REQUIRED_KEYS | frozenset({"effect"})
    _EFFECTS = frozenset({"value", "read", "mutate", "consume", "unknown"})
    _CALLBACK_LIFETIMES = frozenset({"during_call", "stored_until_unregister"})
    _RETURN_EFFECTS = frozenset({"value", "fresh", "alias", "independent", "opaque"})
    _ALIAS_SHAPES = frozenset({"exact", "interior", "dependent"})
    _NULL_ALIAS_EFFECTS = frozenset({"fresh", "independent", "opaque"})
    _REALTIME_EFFECTS = frozenset(
        {
            "safe",
            "allocation",
            "arc",
            "exceptions",
            "strings",
            "collections",
            "locks",
            "logging",
            "blocking",
            "io",
            "runtime",
            "unknown",
        }
    )
    _IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

    @classmethod
    def load(cls, manifest_path: Path, runtime: RuntimeManifest) -> HostedAbiManifest:
        try:
            raw = manifest_path.read_bytes()
            if b"\x00" in raw or b"\r" in raw:
                raise HostedAbiManifestError(
                    f"hosted ABI manifest must be NUL-free UTF-8 with LF endings: {manifest_path}"
                )
            document = tomllib.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise HostedAbiManifestError(f"cannot read hosted ABI manifest {manifest_path}: {error}") from error

        cls._FIELDS.require_keys(
            document, cls._ROOT_KEYS | {"platform_families"}, "hosted ABI manifest", required=cls._ROOT_KEYS
        )
        schema_version = cls._FIELDS.integer(document, "schema_version", "hosted ABI manifest")
        if schema_version != cls.SCHEMA_VERSION:
            raise HostedAbiManifestError(f"unsupported hosted ABI schema version: {schema_version}")

        provenance_table = cls._FIELDS.table(document, "provenance", "hosted ABI manifest")
        cls._FIELDS.require_keys(provenance_table, cls._PROVENANCE_KEYS, "provenance")
        provenance = HostedAbiProvenanceSpec(
            stdlib_source_marker=cls._FIELDS.string(provenance_table, "stdlib_source_marker", "provenance"),
            user_source_marker=cls._FIELDS.string(provenance_table, "user_source_marker", "provenance"),
        )

        limits_table = cls._FIELDS.table(document, "limits", "hosted ABI manifest")
        cls._FIELDS.require_keys(limits_table, cls._LIMIT_KEYS, "limits")
        limits = HostedAbiLimitsSpec(
            generic_argument_nesting=cls._FIELDS.integer(limits_table, "generic_argument_nesting", "limits"),
        )

        names_table = cls._FIELDS.table(document, "names", "hosted ABI manifest")
        cls._FIELDS.require_keys(names_table, cls._NAME_KEYS, "names")
        names = HostedAbiNameSets(
            functions=cls._name_tuple(names_table, "functions", "names"),
            macros=cls._name_tuple(names_table, "macros", "names"),
            objects=cls._name_tuple(names_table, "objects", "names"),
            types=cls._name_tuple(names_table, "types", "names"),
            typedefs=cls._name_tuple(names_table, "typedefs", "names"),
            native=cls._name_tuple(names_table, "native", "names"),
            runtime_adopting_helpers=cls._name_tuple(names_table, "runtime_adopting_helpers", "names"),
            noreturn=cls._name_tuple(names_table, "noreturn", "names"),
        )

        platform_table = cls._FIELDS.table(document, "platform", "hosted ABI manifest")
        cls._FIELDS.require_keys(platform_table, cls._PLATFORM_KEYS, "platform")
        platform = HostedAbiPlatformSets(
            functions=cls._name_tuple(platform_table, "functions", "platform"),
            macros=cls._name_tuple(platform_table, "macros", "platform"),
            objects=cls._name_tuple(platform_table, "objects", "platform"),
            types=cls._name_tuple(platform_table, "types", "platform"),
            typedefs=cls._name_tuple(platform_table, "typedefs", "platform"),
        )

        raw_functions = document.get("functions")
        if not isinstance(raw_functions, list) or not raw_functions:
            raise HostedAbiManifestError("functions must be a non-empty array of tables")
        adopting = frozenset(names.runtime_adopting_helpers)
        functions = tuple(
            cls._function(raw_function, index, adopting) for index, raw_function in enumerate(raw_functions)
        )
        platform_families, platform_targets = cls.platform_tables(document)
        manifest = cls(
            schema_version=schema_version,
            provenance=provenance,
            limits=limits,
            names=names,
            platform=platform,
            functions=functions,
            platform_families=platform_families,
            platform_targets=platform_targets,
        )
        manifest._validate(runtime)
        return manifest

    @property
    def fingerprint(self) -> str:
        payload = {
            "schema_version": self.schema_version,
            "provenance": self.provenance.canonical(),
            "limits": self.limits.canonical(),
            "names": self.names.canonical(),
            "platform": self.platform.canonical(),
            "functions": [function.canonical() for function in self.functions],
            "platform_families": [family.canonical() for family in self.platform_families],
            "platform_targets": [target.canonical() for target in self.platform_targets],
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def platform_tree(self) -> HostedAbiPlatformTree:
        """The availability tables as a family forest, for expansion and factoring."""

        return HostedAbiPlatformTree(self.platform_families, self.platform_targets)

    @classmethod
    def platform_tables(
        cls, document: dict[str, Any]
    ) -> tuple[tuple[HostedAbiPlatformFamilySpec, ...], tuple[HostedAbiPlatformTargetSpec, ...]]:
        """The ``[[platform_families]]`` and ``[[platform_targets]]`` rows of one parsed document."""

        raw_families = document.get("platform_families", ())
        if "platform_families" in document and (not isinstance(raw_families, list) or not raw_families):
            raise HostedAbiManifestError("platform_families must be a non-empty array of tables")
        raw_targets = document.get("platform_targets")
        if not isinstance(raw_targets, list) or not raw_targets:
            raise HostedAbiManifestError("platform_targets must be a non-empty array of tables")
        return (
            tuple(cls._platform_family(raw_family, index) for index, raw_family in enumerate(raw_families)),
            tuple(cls._platform_target(raw_target, index) for index, raw_target in enumerate(raw_targets)),
        )

    @classmethod
    def _platform_family(cls, value: Any, index: int) -> HostedAbiPlatformFamilySpec:
        context = f"platform_families[{index}]"
        if not isinstance(value, dict):
            raise HostedAbiManifestError(f"{context} must be a table")
        cls._FIELDS.require_keys(value, cls._PLATFORM_FAMILY_KEYS, context, required=cls._PLATFORM_FAMILY_REQUIRED_KEYS)
        return HostedAbiPlatformFamilySpec(
            family=cls._family_name(value, "family", context),
            parent=cls._family_name(value, "parent", context) if "parent" in value else None,
            **{
                kind: cls._name_tuple(value, f"unavailable_{kind}", context)
                for kind in HostedAbiPlatformTargetSpec.KINDS
            },
        )

    @classmethod
    def _platform_target(cls, value: Any, index: int) -> HostedAbiPlatformTargetSpec:
        context = f"platform_targets[{index}]"
        if not isinstance(value, dict):
            raise HostedAbiManifestError(f"{context} must be a table")
        cls._FIELDS.require_keys(value, cls._PLATFORM_TARGET_KEYS, context, required=cls._PLATFORM_TARGET_REQUIRED_KEYS)
        return HostedAbiPlatformTargetSpec(
            target=cls._FIELDS.string(value, "target", context),
            family=cls._family_name(value, "family", context) if "family" in value else None,
            source=cls._FIELDS.string(value, "source", context),
            **{
                kind: cls._name_tuple(value, f"unavailable_{kind}", context)
                for kind in HostedAbiPlatformTargetSpec.KINDS
            },
        )

    @classmethod
    def family_name(cls, name: str) -> bool:
        """Whether ``name`` is spelled as a family is: lowercase words joined by hyphens."""

        return cls._FAMILY_NAME.fullmatch(name) is not None

    @classmethod
    def _family_name(cls, table: dict[str, Any], key: str, context: str) -> str:
        value = cls._FIELDS.string(table, key, context)
        if not cls.family_name(value):
            raise HostedAbiManifestError(f"{context}.{key} is not a family name: {value!r}")
        return value

    @classmethod
    def _function(cls, value: Any, index: int, adopting: frozenset[str] = frozenset()) -> HostedAbiFunctionSpec:
        """One ``[[functions]]`` record; ``adopting`` is ``names.runtime_adopting_helpers``."""

        context = f"functions[{index}]"
        if not isinstance(value, dict):
            raise HostedAbiManifestError(f"{context} must be a table")
        cls._FIELDS.require_keys(
            value,
            cls._FUNCTION_REQUIRED_KEYS | cls._FUNCTION_OPTIONAL_KEYS,
            context,
            required=cls._FUNCTION_REQUIRED_KEYS,
        )
        raw_parameters = value.get("parameters")
        if not isinstance(raw_parameters, list):
            raise HostedAbiManifestError(f"{context}.parameters must be an array of tables")
        parameters = tuple(
            cls._parameter(parameter, parameter_index, context)
            for parameter_index, parameter in enumerate(raw_parameters)
        )
        result = cls._type_shape(value.get("result"), f"{context}.result")
        if result.pointer_depth == 0:
            return_effect = cls._defaulted(value, "return_effect", context, cls._FIELDS.string)
        elif "return_effect" in value:
            return_effect = cls._FIELDS.string(value, "return_effect", context)
        else:
            raise HostedAbiManifestError(f"{context} has a pointer result and must spell return_effect")
        name = cls._identifier(value, "name", context)
        # raw_lifetime turns on the raw-lifetime call checks, so a record that takes a
        # pointer away from its caller says whether they apply. An adopting helper
        # cannot have a raw lifetime, so for it the key has only its default.
        consumes = any(
            parameter.effect == "consume" and parameter.type_shape.pointer_depth > 0 for parameter in parameters
        )
        if not consumes or name in adopting:
            raw_lifetime = cls._defaulted(value, "raw_lifetime", context, cls._FIELDS.boolean)
        elif "raw_lifetime" in value:
            raw_lifetime = cls._FIELDS.boolean(value, "raw_lifetime", context)
        else:
            raise HostedAbiManifestError(f"{context} consumes a pointer and must spell raw_lifetime")
        return HostedAbiFunctionSpec(
            name=name,
            origin=cls._identifier(value, "origin", context),
            result=result,
            parameters_known=cls._defaulted(value, "parameters_known", context, cls._FIELDS.boolean),
            parameters=parameters,
            variadic=cls._defaulted(value, "variadic", context, cls._FIELDS.boolean),
            semantic_result=(
                cls._type_shape(value["semantic_result"], f"{context}.semantic_result")
                if "semantic_result" in value
                else None
            ),
            return_effect=return_effect,
            return_alias_parameter=cls._optional_integer(value, "return_alias_parameter", context),
            return_alias_null_effect=cls._optional_string(value, "return_alias_null_effect", context),
            raw_lifetime=raw_lifetime,
            return_deallocator=cls._optional_string(value, "return_deallocator", context),
            return_alias_shape=cls._optional_string(value, "return_alias_shape", context),
            consume_deallocator=cls._optional_string(value, "consume_deallocator", context),
            return_alias_null_deallocator=cls._optional_string(value, "return_alias_null_deallocator", context),
            realtime_effect=cls._defaulted(value, "realtime_effect", context, cls._FIELDS.string),
            callback_capable=cls._defaulted(value, "callback_capable", context, cls._FIELDS.boolean),
        )

    @classmethod
    def _defaulted(cls, table: dict[str, Any], key: str, context: str, read: Any) -> Any:
        """One optional function key: its default when omitted, and never a spelled default."""

        default = cls._FUNCTION_DEFAULTS[key]
        if key not in table:
            return default
        value = read(table, key, context)
        if value == default:
            raise HostedAbiManifestError(f"{context}.{key} repeats its default; omit it")
        return value

    @classmethod
    def _parameter(cls, value: Any, index: int, function_context: str) -> HostedAbiParameterSpec:
        context = f"{function_context}.parameters[{index}]"
        if not isinstance(value, dict):
            raise HostedAbiManifestError(f"{context} must be a table")
        cls._FIELDS.require_keys(
            value,
            cls._PARAMETER_KEYS,
            context,
            required=cls._PARAMETER_REQUIRED_KEYS,
        )
        shape = cls._type_shape({key: value[key] for key in cls._TYPE_KEYS if key in value}, context)
        return HostedAbiParameterSpec(
            type_shape=shape,
            effect=cls._FIELDS.string(value, "effect", context),
            callback_lifetime=cls._optional_string(value, "callback_lifetime", context),
        )

    @classmethod
    def _type_shape(cls, value: Any, context: str) -> HostedAbiTypeSpec:
        if not isinstance(value, dict):
            raise HostedAbiManifestError(f"{context} must be a table")
        cls._FIELDS.require_keys(value, cls._TYPE_KEYS, context, required=cls._TYPE_REQUIRED_KEYS)
        base = cls._FIELDS.string(value, "base", context)
        pointer_depth = cls._FIELDS.integer(value, "pointer_depth", context)
        if pointer_depth < 0:
            raise HostedAbiManifestError(f"{context}.pointer_depth must be non-negative")
        raw_generic_args = value.get("generic_args", [])
        if not isinstance(raw_generic_args, list):
            raise HostedAbiManifestError(f"{context}.generic_args must be an array of tables")
        generic_args = tuple(
            cls._type_shape(argument, f"{context}.generic_args[{index}]")
            for index, argument in enumerate(raw_generic_args)
        )
        return HostedAbiTypeSpec(
            base=base,
            pointer_depth=pointer_depth,
            is_const=cls._FIELDS.boolean(value, "is_const", context),
            generic_args=generic_args,
        )

    def _validate(self, runtime: RuntimeManifest) -> None:
        if self.limits.generic_argument_nesting < 1:
            raise HostedAbiManifestError("limits.generic_argument_nesting must be at least 1")
        if self.provenance.stdlib_source_marker == self.provenance.user_source_marker:
            raise HostedAbiManifestError("hosted ABI provenance markers must be distinct")
        for marker in (
            self.provenance.stdlib_source_marker,
            self.provenance.user_source_marker,
        ):
            if not marker.startswith("compiler:"):
                raise HostedAbiManifestError(f"hosted ABI provenance marker is not compiler-authenticated: {marker!r}")

        function_names = tuple(function.name for function in self.functions)
        self._sorted(function_names, "exact hosted functions, by name,")
        self._unique(function_names, "exact hosted function names")
        exact = set(function_names)
        declared_functions = set(self.names.functions)
        if not exact <= declared_functions:
            missing = sorted(exact - declared_functions)
            raise HostedAbiManifestError(f"exact hosted functions missing from owned function names: {missing!r}")
        if not set(self.names.typedefs) <= set(self.names.types):
            raise HostedAbiManifestError("hosted typedef names must be included in type names")
        if not set(self.names.native) <= exact:
            raise HostedAbiManifestError("hosted native names must have exact function specs")
        if not set(self.names.noreturn) <= declared_functions:
            raise HostedAbiManifestError("hosted noreturn names must be hosted function names")

        final_sets = {
            "functions": set(self.names.functions),
            "macros": set(self.names.macros),
            "objects": set(self.names.objects),
            "types": set(self.names.types),
            "typedefs": set(self.names.typedefs),
        }
        for field in final_sets:
            platform_values = set(getattr(self.platform, field))
            if not platform_values <= final_sets[field]:
                raise HostedAbiManifestError(f"platform.{field} contains names outside names.{field}")

        index = {function.name: function for function in self.functions}
        for function in self.functions:
            self._validate_function(function)

        source_visible = {helper.name for helper in runtime.helpers if helper.source_visible}
        runtime_specs = {function.name for function in self.functions if function.origin == "runtime"}
        if runtime_specs != source_visible:
            missing = sorted(source_visible - runtime_specs)
            extra = sorted(runtime_specs - source_visible)
            raise HostedAbiManifestError(
                "runtime hosted functions differ from source-visible runtime helpers: "
                f"missing={missing!r}, extra={extra!r}"
            )
        self._validate_platform_targets(runtime_specs)
        adopting = set(self.names.runtime_adopting_helpers)
        if not adopting <= source_visible:
            raise HostedAbiManifestError("runtime-adopting helpers must be source-visible runtime helpers")
        for name in adopting:
            function = index[name]
            semantic = function.semantic_result or function.result
            if (
                not function.parameters_known
                or not function.parameters
                or function.parameters[0].effect != "consume"
                or semantic.base != "string"
                or semantic.pointer_depth != 0
                or function.raw_lifetime
            ):
                raise HostedAbiManifestError(
                    f"runtime-adopting helper {name!r} lacks the required string-adoption contract"
                )

    def _validate_platform_targets(self, runtime_names: set[str]) -> None:
        """Each table lists only ``[platform]`` names, never ISO C or btrc's own runtime.

        A name in ``[names]`` but not in ``[platform]`` (ISO C, runtime and
        native names) is available everywhere, so the subset rule refuses it.
        ``TargetManifest`` checks that the target rows are exactly its labels.
        The family tables obey the same list rules, form a forest, and are
        factored canonically (hosted-abi-families.md).
        """

        tree = self.platform_tree()
        labels = [target.target for target in self.platform_targets]
        if labels != sorted(labels):
            raise HostedAbiManifestError("platform_targets must be listed in target order")
        names = [family.family for family in self.platform_families]
        if names != sorted(names):
            raise HostedAbiManifestError("platform_families must be listed in family order")
        for name in names:
            if name in labels:
                raise HostedAbiManifestError(f"platform_families[{name!r}] has the name of a target")
        tables = [(f"platform_families[{family.family!r}]", family) for family in self.platform_families]
        tables += [(f"platform_targets[{target.target!r}]", target) for target in self.platform_targets]
        for context, table in tables:
            for kind in HostedAbiPlatformTargetSpec.KINDS:
                listed = getattr(table, kind)
                outside = sorted(set(listed) - set(getattr(self.platform, kind)))
                if outside:
                    raise HostedAbiManifestError(
                        f"{context}.unavailable_{kind} lists names outside platform.{kind}: {outside[:5]!r}"
                    )
                # [platform] can carry btrc's own BTRC_ header guards, so the prefixes
                # do the work; runtime_names guards a future [platform] overlap. The
                # extractor, not this rule, excludes unprefixed src/runtime/gpu names.
                runtime = sorted(
                    name for name in listed if name in runtime_names or name.startswith(self.RUNTIME_PREFIXES)
                )
                if runtime:
                    raise HostedAbiManifestError(
                        f"{context}.unavailable_{kind} lists btrc runtime names, which are ported, not filtered: "
                        f"{runtime[:5]!r}"
                    )
        tree.validate_canonical()

    @classmethod
    def _validate_function(cls, function: HostedAbiFunctionSpec) -> None:
        context = f"hosted function {function.name!r}"
        if not function.parameters_known:
            if function.parameters:
                raise HostedAbiManifestError(f"{context} has parameters despite an opaque signature")
            if function.variadic:
                raise HostedAbiManifestError(f"{context} is variadic without a fixed prefix")
        if any(parameter.effect not in cls._EFFECTS for parameter in function.parameters):
            raise HostedAbiManifestError(f"{context} contains an unknown parameter effect")
        for parameter in function.parameters:
            cls._validate_type_shape(parameter.type_shape, context)
            if parameter.type_shape.base == "CFunction" and parameter.callback_lifetime is None:
                raise HostedAbiManifestError(f"{context} callback parameter lacks explicit lifetime metadata")
            if parameter.callback_lifetime is not None:
                if parameter.callback_lifetime not in cls._CALLBACK_LIFETIMES:
                    raise HostedAbiManifestError(f"{context} contains an unknown callback lifetime")
                if parameter.type_shape.base != "CFunction":
                    raise HostedAbiManifestError(
                        f"{context} attaches callback lifetime metadata to a non-callback parameter"
                    )
        cls._validate_type_shape(function.result, context)
        if function.semantic_result is not None:
            cls._validate_type_shape(function.semantic_result, context)
        if function.return_effect not in cls._RETURN_EFFECTS:
            raise HostedAbiManifestError(f"{context} contains an unknown return effect")
        if function.realtime_effect not in cls._REALTIME_EFFECTS:
            raise HostedAbiManifestError(f"{context} contains an unknown realtime effect")
        if function.realtime_effect == "safe" and any(
            parameter.type_shape.base == "CFunction" for parameter in function.parameters
        ):
            raise HostedAbiManifestError(
                f"{context} cannot be realtime-safe while callback call-graph proof is unavailable"
            )
        if function.callback_capable and function.realtime_effect == "safe":
            raise HostedAbiManifestError(f"{context} cannot be realtime-safe and callback-capable")
        if function.callback_capable and function.origin == "runtime":
            raise HostedAbiManifestError(
                f"{context} is a runtime helper: its runtime manifest row states its error effect"
            )
        if function.return_effect != "value" and function.result.pointer_depth == 0:
            raise HostedAbiManifestError(f"{context} has a pointer-lifetime scalar result")
        aliasing = function.return_effect == "alias"
        if aliasing != (function.return_alias_parameter is not None):
            raise HostedAbiManifestError(f"{context} has inconsistent alias metadata")
        if aliasing != (function.return_alias_shape is not None):
            raise HostedAbiManifestError(f"{context} lacks an explicit alias shape")
        if function.return_alias_shape not in cls._ALIAS_SHAPES | {None}:
            raise HostedAbiManifestError(f"{context} contains an invalid alias shape")
        if function.return_alias_parameter is not None:
            parameter_index = function.return_alias_parameter
            if not 0 <= parameter_index < len(function.parameters):
                raise HostedAbiManifestError(f"{context} alias parameter is out of range")
            parameter = function.parameters[parameter_index]
            if parameter.effect not in {"read", "mutate"} or parameter.type_shape.pointer_depth == 0:
                raise HostedAbiManifestError(f"{context} alias parameter is not a pointer borrow")
        if function.return_alias_null_effect is not None:
            if not aliasing or function.return_alias_null_effect not in cls._NULL_ALIAS_EFFECTS:
                raise HostedAbiManifestError(f"{context} contains invalid null-alias metadata")
        if function.return_alias_null_deallocator is not None:
            if function.return_alias_null_effect is None:
                raise HostedAbiManifestError(f"{context} null deallocator lacks a null effect")
        if function.return_deallocator is not None:
            if function.result.pointer_depth == 0 or aliasing:
                raise HostedAbiManifestError(f"{context} has an invalid return deallocator")
        consumed = [parameter for parameter in function.parameters if parameter.effect == "consume"]
        if function.raw_lifetime:
            if (
                not function.parameters
                or function.parameters[0].effect != "consume"
                or len(consumed) != 1
                or consumed[0].type_shape.pointer_depth == 0
                or function.consume_deallocator is None
            ):
                raise HostedAbiManifestError(f"{context} has an invalid raw-lifetime contract")
        elif function.consume_deallocator is not None:
            raise HostedAbiManifestError(f"{context} has a deallocator without raw-lifetime consumption")

    @classmethod
    def _validate_type_shape(cls, shape: HostedAbiTypeSpec, context: str) -> None:
        if shape.generic_args and shape.base not in {"CFunction", "Span"}:
            raise HostedAbiManifestError(f"{context} contains unsupported generic hosted type {shape.base!r}")
        if shape.base == "CFunction":
            if shape.pointer_depth != 0 or shape.is_const or not shape.generic_args:
                raise HostedAbiManifestError(f"{context} contains an invalid CFunction shape")
        if shape.base == "Span":
            if shape.pointer_depth != 0 or shape.is_const or len(shape.generic_args) != 1:
                raise HostedAbiManifestError(f"{context} contains an invalid Span shape")
        for argument in shape.generic_args:
            cls._validate_type_shape(argument, context)

    @classmethod
    def _identifier(cls, table: dict[str, Any], key: str, context: str) -> str:
        value = cls._FIELDS.string(table, key, context)
        if not cls._IDENTIFIER.fullmatch(value):
            raise HostedAbiManifestError(f"{context}.{key} is not an identifier: {value!r}")
        return value

    @classmethod
    def _optional_integer(cls, table: dict[str, Any], key: str, context: str) -> int | None:
        return cls._FIELDS.integer(table, key, context) if key in table else None

    @classmethod
    def _optional_string(cls, table: dict[str, Any], key: str, context: str) -> str | None:
        return cls._FIELDS.string(table, key, context) if key in table else None

    @classmethod
    def _name_tuple(cls, table: dict[str, Any], key: str, context: str) -> tuple[str, ...]:
        value = table.get(key)
        if not isinstance(value, list):
            raise HostedAbiManifestError(f"{context}.{key} must be an array")
        names = tuple(value)
        invalid = [name for name in names if not isinstance(name, str) or not cls._IDENTIFIER.fullmatch(name)]
        if invalid:
            raise HostedAbiManifestError(f"{context}.{key} contains an invalid identifier: {invalid[:5]!r}")
        cls._sorted(names, f"{context}.{key}")
        cls._unique(names, f"{context}.{key}")
        return names

    @staticmethod
    def _sorted(values: tuple[str, ...], context: str) -> None:
        """Refuse an unsorted list, naming the first name that sorts before its predecessor."""

        for before, after in itertools.pairwise(values):
            if after < before:
                raise HostedAbiManifestError(f"{context} must be sorted: {after!r} follows {before!r}")

    @staticmethod
    def _unique(values: tuple[str, ...], context: str) -> None:
        repeated = sorted({value for index, value in enumerate(values) if value in values[:index]})
        if repeated:
            raise HostedAbiManifestError(f"{context} must not contain duplicates: {repeated[:5]!r}")


class HostedAbiPlatformSection:
    """The availability section of the hosted spec's text, and its canonical rewrite.

    hosted-abi-families.md, "Landing an extraction". The section runs from its
    header comment to the end of the file and holds every
    ``[[platform_families]]`` and ``[[platform_targets]]`` table, canonical and
    in the form this class writes. ``folded`` never changes what a target lacks
    except where an extractor fragment says so: it expands every row under the
    spec's own forest, takes the rows the fragments name, and factors the
    result under the requested forest. The text before the section is returned
    as it is, and each table keeps the comment lines directly above it.
    """

    HEADER = (
        "# Per-target availability (schema 5, docs/design/hosted-abi-families.md). The C compile of a",
        "# target row does not declare the [platform] names the row lists, kind by kind, nor the names",
        "# its family chain lists: its family, that family's parent, and so on. A family lists what every",
        "# member lacks, so no list repeats a name an ancestor lists. `python3 -m src.compiler.codegen.main",
        "# fold-platform` writes this section: it merges the rows src/runtime/link_plan/hosted_platform.py",
        "# extracts and moves rows between families, and it keeps the comments directly above a table.",
    )
    _ARRAYS = MappingProxyType(
        {"[[platform_families]]": "platform_families", "[[platform_targets]]": "platform_targets"}
    )
    _FAILED_SPOT_CHECK = "# spot check failed"

    def __init__(self, text: str) -> None:
        lines = text.split("\n")
        first = next((index for index, line in enumerate(lines) if line in self._ARRAYS), None)
        if first is None:
            raise HostedAbiManifestError("hosted ABI manifest has no availability tables")
        start = first
        while start > 0 and (lines[start - 1].startswith("#") or not lines[start - 1].strip()):
            start -= 1
        self._prefix = "\n".join(lines[:start])
        section = lines[start:]
        families, targets, notes = self._tables(section, "the availability section")
        self._tree = HostedAbiPlatformTree(families, targets)
        self._notes = notes
        # A fold reads the forest and the lists as one statement of what each target
        # lacks. Hand-edited `family` or `parent` keys over lists written for another
        # forest are a different statement; the canonical rules refuse most such edits.
        self._tree.validate_canonical()
        # Whatever this class would not write back, it would drop: a comment that
        # is not directly above a table, a header that shares its line, a key out of
        # place. So the section must already be this class's rendering of itself.
        header = 0
        while header < len(section) and not section[header].strip():
            header += 1
        while header < len(section) and section[header].startswith("#"):
            header += 1
        written = self._render(self._tree, notes, sort=False).split("\n")
        read = [*self.HEADER, *section[header:]]
        for offset, (expected, found) in enumerate(zip(written, read)):
            if expected != found:
                line = start + header + offset - len(self.HEADER) + 1
                raise HostedAbiManifestError(
                    f"the availability section is not in the form fold-platform writes, at line {line}: "
                    f"found {found!r} where it writes {expected!r}"
                )
        if len(written) != len(read):
            raise HostedAbiManifestError(
                "the availability section is not in the form fold-platform writes: "
                f"it ends with {len(read) - len(written)} more lines than fold-platform writes"
            )

    def folded(
        self,
        fragments: tuple[str, ...] = (),
        families: dict[str, str | None] | None = None,
        parents: dict[str, str | None] | None = None,
        removed: tuple[str, ...] = (),
    ) -> str:
        """The spec text with the section factored canonically under the requested forest.

        ``fragments`` are complete rows the extractor wrote; each replaces or
        adds its target's row. ``removed`` names target rows to take out.
        ``families`` places targets (``None`` for no family) and ``parents``
        places families, adding the ones the spec lacks. A family of the spec
        that is left with no target is dropped. A row that no fragment names
        expands to exactly what it expanded to before, whatever moved.
        """

        complete = {row.target: row for row in self._tree.expanded()}
        notes = dict(self._notes)
        for label in removed:
            if label not in complete:
                raise HostedAbiManifestError(f"--remove {label}: the spec has no row for target {label!r}")
            del complete[label]
        named: set[str] = set(removed)
        for fragment in fragments:
            rows, fragment_notes = self._fragment(fragment)
            for row in rows:
                if row.target in named:
                    raise HostedAbiManifestError(
                        f"target {row.target!r} is named more than once by the fragments and --remove"
                    )
                named.add(row.target)
                complete[row.target] = row
                notes["platform_targets", row.target] = fragment_notes["platform_targets", row.target]

        parent_of = {family.family: family.parent for family in self._tree.families}
        known = set(parent_of)
        for name, parent in (parents or {}).items():
            if not HostedAbiManifest.family_name(name):
                raise HostedAbiManifestError(f"--parent {name}={parent or ''}: {name!r} is not a family name")
            parent_of[name] = parent
        for name, parent in (parents or {}).items():
            if parent is not None and parent not in parent_of:
                raise HostedAbiManifestError(
                    f"--parent {name}={parent}: the spec has no family {parent!r}; add it with --parent {parent}="
                )
        family_of: dict[str, str | None] = dict.fromkeys(complete)
        family_of.update((row.target, row.family) for row in self._tree.targets if row.target in complete)
        for label, family in (families or {}).items():
            if label not in complete:
                raise HostedAbiManifestError(
                    f"--family {label}={family or ''}: no row or fragment for target {label!r}"
                )
            if family is not None and family not in parent_of:
                raise HostedAbiManifestError(
                    f"--family {label}={family}: the spec has no family {family!r}; add it with --parent {family}="
                )
            family_of[label] = family
        # A family of the spec that the request leaves without a target goes with
        # its rows. One the request adds is kept, and refused if it groups nothing.
        kept: set[str] = set()
        for family in (*family_of.values(), *(name for name in parent_of if name not in known)):
            while family is not None and family not in kept:
                kept.add(family)
                family = parent_of[family]
        placed = tuple(replace(complete[label], family=family_of[label]) for label in sorted(complete))
        folded = HostedAbiPlatformTree.factoring(
            {name: parent for name, parent in parent_of.items() if name in kept}, placed
        )
        text = f"{self._prefix}\n\n{self._render(folded, notes)}"

        # The result, read back as the generator reads it, must mean what went in.
        after = {row.target: row for row in HostedAbiPlatformSection(text)._tree.expanded()}
        changed = sorted(label for label in {*complete, *after} if complete.get(label) != after.get(label))
        if changed:
            raise HostedAbiManifestError(f"fold-platform would change what these targets lack: {changed!r}")
        return text

    def _fragment(
        self, fragment: str
    ) -> tuple[tuple[HostedAbiPlatformTargetSpec, ...], dict[tuple[str, str], tuple[str, ...]]]:
        """The complete rows of one extractor fragment and the notes above each."""

        what = "an availability fragment"
        lines = fragment.split("\n")
        families, rows, notes = self._tables(lines, what)
        if families:
            raise HostedAbiManifestError(f"{what} holds only platform_targets tables")
        for row in rows:
            if row.family is not None:
                raise HostedAbiManifestError(f"{what} row lists everything itself and names no family: {row.target!r}")
            failed = [
                note for note in notes["platform_targets", row.target] if note.startswith(self._FAILED_SPOT_CHECK)
            ]
            if failed:
                raise HostedAbiManifestError(
                    f"the availability fragment for {row.target!r} carries a failed spot check: {failed[0][2:]}"
                )
        written = self._render(HostedAbiPlatformTree((), rows), notes, sort=False, header=False)
        if written != fragment:
            raise HostedAbiManifestError(
                f"{what} is not in the form the extractor writes; comments and keys it holds elsewhere would be lost"
            )
        return rows, notes

    @classmethod
    def _tables(
        cls, lines: list[str], what: str
    ) -> tuple[
        tuple[HostedAbiPlatformFamilySpec, ...],
        tuple[HostedAbiPlatformTargetSpec, ...],
        dict[tuple[str, str], tuple[str, ...]],
    ]:
        """The rows of some availability text and the comment lines directly above each table."""

        try:
            document = tomllib.loads("\n".join(lines))
        except tomllib.TOMLDecodeError as error:
            raise HostedAbiManifestError(f"cannot read {what}: {error}") from error
        other = sorted(set(document) - set(cls._ARRAYS.values()))
        if other:
            raise HostedAbiManifestError(
                f"{what} holds more than platform_families and platform_targets tables: {other!r}"
            )
        families, targets = HostedAbiManifest.platform_tables(document)
        names = {
            "platform_families": [family.family for family in families],
            "platform_targets": [target.target for target in targets],
        }
        headers: dict[str, list[int]] = {array: [] for array in cls._ARRAYS.values()}
        for index, line in enumerate(lines):
            if line in cls._ARRAYS:
                headers[cls._ARRAYS[line]].append(index)
        notes: dict[tuple[str, str], tuple[str, ...]] = {}
        for array, positions in headers.items():
            # A header that shares its line with a comment is a table the scan above
            # does not see, and every later table would get its neighbour's notes.
            if len(positions) != len(names[array]):
                raise HostedAbiManifestError(
                    f"{what} holds {len(names[array])} {array} tables but {len(positions)} [[{array}]] lines; "
                    "write each table header alone on its line"
                )
            for name, index in zip(names[array], positions):
                above = index
                while above > 0 and lines[above - 1].startswith("#"):
                    above -= 1
                notes[array, name] = tuple(lines[above:index])
        return families, targets, notes

    @classmethod
    def _render(
        cls,
        tree: HostedAbiPlatformTree,
        notes: dict[tuple[str, str], tuple[str, ...]],
        *,
        sort: bool = True,
        header: bool = True,
    ) -> str:
        """The section text: the header comment, then each family table and each target table."""

        tables: list[list[str]] = []
        families, targets = tree.families, tree.targets
        if sort:
            families = tuple(sorted(families, key=lambda row: row.family))
            targets = tuple(sorted(targets, key=lambda row: row.target))
        for family in families:
            lines = [*notes.get(("platform_families", family.family), ())]
            lines += ["[[platform_families]]", f"family = {json.dumps(family.family)}"]
            if family.parent is not None:
                lines.append(f"parent = {json.dumps(family.parent)}")
            tables.append(lines + cls._render_lists(family))
        for target in targets:
            lines = [*notes.get(("platform_targets", target.target), ())]
            lines += ["[[platform_targets]]", f"target = {json.dumps(target.target)}"]
            if target.family is not None:
                lines.append(f"family = {json.dumps(target.family)}")
            tables.append([*lines, *cls._render_lists(target), f"source = {json.dumps(target.source)}"])
        blocks = ([list(cls.HEADER)] if header else []) + tables
        return "\n\n".join("\n".join(block) for block in blocks) + "\n"

    @staticmethod
    def _render_lists(table: HostedAbiPlatformFamilySpec | HostedAbiPlatformTargetSpec) -> list[str]:
        lines = []
        for kind in HostedAbiPlatformTargetSpec.KINDS:
            names = getattr(table, kind)
            if not names:
                lines.append(f"unavailable_{kind} = []")
                continue
            lines.append(f"unavailable_{kind} = [")
            lines += [f'  "{name}",' for name in names]
            lines.append("]")
        return lines


@dataclass(frozen=True, slots=True)
class TargetRowSpec:
    """One compilation target row: the unit every consumer selects, keys and reports.

    It joins operating system, architecture, environment, deployment minimum,
    clang triple, data model and sysroot rule
    (docs/design/platform-target-contract.md §1.1). Fields are the spec's
    columns, in its order.
    """

    label: str
    operating_system: str
    architecture: str
    environment: str
    minimum_version: str
    triple: str
    triple_aliases: tuple[str, ...]
    zig_target: str
    target_arguments: tuple[str, ...]
    sizeof_pointer: int
    sizeof_long: int
    sizeof_wchar_t: int
    sizeof_long_double: int
    char_signed: bool
    wchar_signed: bool
    sysroot_kind: str
    sysroot_name: str
    compiler_host: bool
    objective_c: bool
    frameworks: bool

    def canonical(self) -> dict[str, object]:
        return {
            field.name: list(value) if isinstance(value, tuple) else value
            for field in fields(self)
            for value in (getattr(self, field.name),)
        }


@dataclass(frozen=True, slots=True)
class PredefinedMacroSpec:
    """One target predefined macro and the targets whose C compilers define it.

    An empty selector selects every value of its axis; ``""`` in
    ``environments`` names the empty environment.
    """

    name: str
    value: int
    operating_systems: tuple[str, ...]
    architectures: tuple[str, ...]
    environments: tuple[str, ...]

    def selects(self, target: TargetRowSpec) -> bool:
        return (
            (not self.operating_systems or target.operating_system in self.operating_systems)
            and (not self.architectures or target.architecture in self.architectures)
            and (not self.environments or target.environment in self.environments)
        )

    def selects_every_value(self) -> bool:
        return not (self.operating_systems or self.architectures or self.environments)

    def canonical(self) -> dict[str, object]:
        return {
            "name": self.name,
            "value": self.value,
            "operating_systems": list(self.operating_systems),
            "architectures": list(self.architectures),
            "environments": list(self.environments),
        }


@dataclass(frozen=True, slots=True)
class TargetManifest:
    """Validated compilation-target spec (``src/language/targets.toml``, PLAN.md D21).

    It holds the target rows, the architecture aliases and default
    environments that labels use, the predefined-macro table that ``#if``
    reads (the hand-written rows and the rows derived from the row columns),
    and the reserved and foreign macro name lists
    (docs/design/c-preprocessor-conditionals.md,
    docs/design/platform-target-contract.md §1.1-§1.3). It is rendered into
    the hosted-ABI catalogs; parsing, selection and classification belong to
    each compiler's target and conditional-environment owners, never to
    generated data.
    """

    _FIELDS = ManifestFields(HostedAbiManifestError)
    _ROW_FIELDS = ManifestFields(HostedAbiManifestError, empty_strings=True)

    schema_version: int
    architecture_aliases: tuple[tuple[str, str], ...]
    default_environments: tuple[tuple[str, str], ...]
    targets: tuple[TargetRowSpec, ...]
    predefined_macros: tuple[PredefinedMacroSpec, ...]
    derived_macros: tuple[PredefinedMacroSpec, ...]
    undefined_macro_names: tuple[str, ...]
    foreign_macro_names: tuple[str, ...]
    label_aliases: tuple[tuple[str, str], ...] = ()

    SCHEMA_VERSION = 2
    OPERATING_SYSTEMS = ("android", "ios", "linux", "macos", "web", "windows")
    ARCHITECTURES = ("aarch64", "wasm32", "x86_64")
    ENVIRONMENTS = ("", "gnu", "msvc", "simulator")
    SYSROOT_KINDS = ("emscripten", "ndk", "none", "windows-sdk", "xcrun", "zig-mingw")
    # The environments each operating system takes.
    _OS_ENVIRONMENTS = MappingProxyType(
        {
            "android": ("",),
            "ios": ("", "simulator"),
            "linux": ("gnu",),
            "macos": ("",),
            "web": ("",),
            "windows": ("gnu", "msvc"),
        }
    )
    # The sysroot kind and xcrun SDK name each (operating system, environment) takes.
    _SYSROOTS = MappingProxyType(
        {
            ("android", ""): ("ndk", ""),
            ("ios", ""): ("xcrun", "iphoneos"),
            ("ios", "simulator"): ("xcrun", "iphonesimulator"),
            ("linux", "gnu"): ("none", ""),
            ("macos", ""): ("xcrun", "macosx"),
            ("web", ""): ("emscripten", ""),
            ("windows", "gnu"): ("zig-mingw", ""),
            ("windows", "msvc"): ("windows-sdk", ""),
        }
    )
    _DESKTOP_OPERATING_SYSTEMS = ("linux", "macos", "windows")
    _APPLE_OPERATING_SYSTEMS = ("ios", "macos")
    # cc1's spelling of each architecture on Apple triples.
    _APPLE_ARCHITECTURES = MappingProxyType({"aarch64": "arm64", "x86_64": "x86_64"})
    # The MSVC compatibility version an msvc triple pins (Visual Studio 2022
    # 17.10), so cc1's triple and _MSC_VER do not vary with the host.
    MSVC_COMPATIBILITY_VERSION = "19.40.0"
    # char, short, int and long long have one width on every row.
    _PINNED_SIZES = (("__CHAR_BIT__", 8), ("__SIZEOF_SHORT__", 2), ("__SIZEOF_INT__", 4), ("__SIZEOF_LONG_LONG__", 8))
    # Generated from the row columns; a hand-written row may not name one.
    DERIVED_MACRO_NAMES = (
        "_LP64",
        "__ANDROID_API__",
        "__ANDROID_MIN_SDK_VERSION__",
        "__CHAR_UNSIGNED__",
        "__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__",
        "__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__",
        "__ENVIRONMENT_OS_VERSION_MIN_REQUIRED__",
        "__LP64__",
        "__SIZEOF_LONG_DOUBLE__",
        "__SIZEOF_LONG__",
        "__SIZEOF_WCHAR_T__",
        "__WCHAR_UNSIGNED__",
    )

    _ROOT_KEYS = frozenset({"schema_version", "aliases", "targets", "predefined_macros", "conditionals"})
    _ALIAS_KEYS = frozenset({"architectures", "default_environments"})
    _ALIAS_ALLOWED_KEYS = _ALIAS_KEYS | frozenset({"labels"})
    _TARGET_KEYS = frozenset(field.name for field in fields(TargetRowSpec))
    _MACRO_REQUIRED_KEYS = frozenset({"name", "value"})
    _MACRO_KEYS = _MACRO_REQUIRED_KEYS | frozenset({"operating_systems", "architectures", "environments"})
    _CONDITIONAL_KEYS = frozenset({"undefined_macro_names", "foreign_macro_names"})
    _IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
    _LABEL_ALIAS = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9_]+)+\Z")
    _APPLE_MINIMUM = re.compile(r"[1-9][0-9]?\.[0-9]{1,2}\Z")
    _ANDROID_MINIMUM = re.compile(r"[1-9][0-9]*\Z")
    _MAXIMUM_VALUE = 2**63 - 1

    @classmethod
    def load(cls, manifest_path: Path, hosted_abi: HostedAbiManifest) -> TargetManifest:
        try:
            raw = manifest_path.read_bytes()
            if b"\x00" in raw or b"\r" in raw:
                raise HostedAbiManifestError(f"target spec must be NUL-free UTF-8 with LF endings: {manifest_path}")
            document = tomllib.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise HostedAbiManifestError(f"cannot read target spec {manifest_path}: {error}") from error
        return cls.from_document(document, hosted_abi)

    @classmethod
    def load_repository(cls, repository_root: Path) -> TargetManifest:
        """The repository's target spec, validated against its hosted ABI."""

        runtime = RuntimeManifest.load(repository_root / "src/runtime/core/manifest.toml")
        hosted_abi = HostedAbiManifest.load(repository_root / "src/language/hosted_abi.toml", runtime)
        return cls.load(repository_root / "src/language/targets.toml", hosted_abi)

    @classmethod
    def from_document(cls, document: dict[str, Any], hosted_abi: HostedAbiManifest) -> TargetManifest:
        cls._FIELDS.require_keys(document, cls._ROOT_KEYS, "target spec")
        schema_version = cls._FIELDS.integer(document, "schema_version", "target spec")
        if schema_version != cls.SCHEMA_VERSION:
            raise HostedAbiManifestError(f"unsupported target spec schema version: {schema_version}")
        aliases = cls._FIELDS.table(document, "aliases", "target spec")
        cls._FIELDS.require_keys(aliases, cls._ALIAS_ALLOWED_KEYS, "aliases", required=cls._ALIAS_KEYS)
        targets = tuple(
            cls._target(value, index) for index, value in enumerate(cls._tables(document, "targets", "target spec"))
        )
        macros = tuple(
            cls._macro(value, index)
            for index, value in enumerate(cls._tables(document, "predefined_macros", "target spec"))
        )
        conditionals = cls._FIELDS.table(document, "conditionals", "target spec")
        cls._FIELDS.require_keys(conditionals, cls._CONDITIONAL_KEYS, "conditionals")
        manifest = cls(
            schema_version=schema_version,
            architecture_aliases=cls._string_table(aliases, "architectures", "aliases"),
            default_environments=cls._string_table(aliases, "default_environments", "aliases"),
            targets=targets,
            predefined_macros=macros,
            derived_macros=cls._derived_macros(targets),
            undefined_macro_names=cls._names(conditionals, "undefined_macro_names", "conditionals"),
            foreign_macro_names=cls._names(conditionals, "foreign_macro_names", "conditionals"),
            label_aliases=cls._label_alias_table(aliases, "labels", "aliases") if "labels" in aliases else (),
        )
        manifest._validate(hosted_abi)
        return manifest

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(target.label for target in self.targets)

    @property
    def macro_rows(self) -> tuple[PredefinedMacroSpec, ...]:
        """The hand-written rows, then the derived rows sorted by name and label."""

        return self.predefined_macros + self.derived_macros

    @property
    def predefined_macro_names(self) -> tuple[str, ...]:
        """Every predefined and derived name, on any row, sorted: the names M3 refuses."""

        return tuple(sorted({macro.name for macro in self.macro_rows}))

    @property
    def fingerprint(self) -> str:
        payload = {
            "schema_version": self.schema_version,
            "architecture_aliases": dict(self.architecture_aliases),
            "default_environments": dict(self.default_environments),
            "label_aliases": dict(self.label_aliases),
            "targets": [target.canonical() for target in self.targets],
            "predefined_macros": [macro.canonical() for macro in self.predefined_macros],
            "undefined_macro_names": list(self.undefined_macro_names),
            "foreign_macro_names": list(self.foreign_macro_names),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @classmethod
    def reserved(cls, name: str) -> bool:
        """C11 7.1.3: a name starting with ``__``, or with ``_`` and an uppercase letter."""

        return name.startswith("__") or (len(name) > 1 and name[0] == "_" and name[1].isupper())

    @classmethod
    def _tables(cls, document: dict[str, Any], key: str, context: str) -> list[dict[str, Any]]:
        value = document.get(key)
        if not isinstance(value, list) or not value or not all(isinstance(item, dict) for item in value):
            raise HostedAbiManifestError(f"{context}.{key} must be a non-empty array of tables")
        return value

    @classmethod
    def _string_table(cls, table: dict[str, Any], key: str, context: str) -> tuple[tuple[str, str], ...]:
        """A table of identifier keys and string values, in key order."""

        value = cls._FIELDS.table(table, key, context)
        for name, item in value.items():
            if not cls._IDENTIFIER.fullmatch(name) or not isinstance(item, str) or not item:
                raise HostedAbiManifestError(f"{context}.{key} must map identifiers to non-empty strings")
        return tuple(sorted(value.items()))

    @classmethod
    def _label_alias_table(cls, table: dict[str, Any], key: str, context: str) -> tuple[tuple[str, str], ...]:
        """A table of target-label alias keys and canonical target labels, in key order."""

        value = cls._FIELDS.table(table, key, context)
        for name, item in value.items():
            if not cls._LABEL_ALIAS.fullmatch(name) or not isinstance(item, str) or not item:
                raise HostedAbiManifestError(f"{context}.{key} must map target-label aliases to non-empty strings")
        return tuple(sorted(value.items()))

    @classmethod
    def _target(cls, value: dict[str, Any], index: int) -> TargetRowSpec:
        context = f"targets[{index}]"
        cls._FIELDS.require_keys(value, cls._TARGET_KEYS, context)
        strings = {
            field.name: cls._ROW_FIELDS.string(value, field.name, context)
            for field in fields(TargetRowSpec)
            if field.type == "str"
        }
        integers = {
            field.name: cls._FIELDS.integer(value, field.name, context)
            for field in fields(TargetRowSpec)
            if field.type == "int"
        }
        booleans = {
            field.name: cls._FIELDS.boolean(value, field.name, context)
            for field in fields(TargetRowSpec)
            if field.type == "bool"
        }
        return TargetRowSpec(
            **strings,
            **integers,
            **booleans,
            triple_aliases=cls._strings(value, "triple_aliases", context),
            target_arguments=cls._strings(value, "target_arguments", context),
        )

    @classmethod
    def _strings(cls, table: dict[str, Any], key: str, context: str) -> tuple[str, ...]:
        value = table.get(key)
        if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
            raise HostedAbiManifestError(f"{context}.{key} must be an array of non-empty strings")
        return tuple(value)

    @classmethod
    def _macro(cls, value: dict[str, Any], index: int) -> PredefinedMacroSpec:
        context = f"predefined_macros[{index}]"
        cls._FIELDS.require_keys(value, cls._MACRO_KEYS, context, required=cls._MACRO_REQUIRED_KEYS)
        return PredefinedMacroSpec(
            name=cls._identifier(value, "name", context),
            value=cls._FIELDS.integer(value, "value", context),
            operating_systems=cls._selector(value, "operating_systems", context),
            architectures=cls._selector(value, "architectures", context),
            environments=cls._selector(value, "environments", context),
        )

    @classmethod
    def _identifier(cls, table: dict[str, Any], key: str, context: str) -> str:
        value = cls._FIELDS.string(table, key, context)
        if not cls._IDENTIFIER.fullmatch(value):
            raise HostedAbiManifestError(f"{context}.{key} is not an identifier: {value!r}")
        return value

    @classmethod
    def _selector(cls, table: dict[str, Any], key: str, context: str) -> tuple[str, ...]:
        """An omitted selector selects every value; an explicit one names at least one.

        Only ``environments`` may name ``""``, the empty environment.
        """

        if key not in table:
            return ()
        values = cls._names(table, key, context, empty_name=key == "environments")
        if not values:
            raise HostedAbiManifestError(f"{context}.{key} must name a value; omit it to select every value")
        return values

    @classmethod
    def _names(cls, table: dict[str, Any], key: str, context: str, *, empty_name: bool = False) -> tuple[str, ...]:
        value = table.get(key)
        if not isinstance(value, list):
            raise HostedAbiManifestError(f"{context}.{key} must be an array")
        names = tuple(value)
        if any(
            not isinstance(name, str) or not (cls._IDENTIFIER.fullmatch(name) or (empty_name and name == ""))
            for name in names
        ):
            raise HostedAbiManifestError(f"{context}.{key} contains an invalid identifier")
        if names != tuple(sorted(set(names))):
            raise HostedAbiManifestError(f"{context}.{key} must be sorted and unique")
        return names

    @classmethod
    def _derived_macros(cls, targets: tuple[TargetRowSpec, ...]) -> tuple[PredefinedMacroSpec, ...]:
        """One row per derived macro a target defines, selecting exactly that target, by name then label."""

        rows = [
            (
                name,
                target.label,
                PredefinedMacroSpec(
                    name, value, (target.operating_system,), (target.architecture,), (target.environment,)
                ),
            )
            for target in targets
            for name, value in cls._derived_values(target)
        ]
        return tuple(row for _, _, row in sorted(rows, key=lambda item: (item[0], item[1])))

    @classmethod
    def _derived_values(cls, target: TargetRowSpec) -> tuple[tuple[str, int], ...]:
        """The data-model and deployment macros clang derives from a row (§1.3)."""

        values = [
            ("__SIZEOF_LONG__", target.sizeof_long),
            ("__SIZEOF_WCHAR_T__", target.sizeof_wchar_t),
            ("__SIZEOF_LONG_DOUBLE__", target.sizeof_long_double),
        ]
        if target.sizeof_long == 8 and target.sizeof_pointer == 8:
            values.extend([("__LP64__", 1), ("_LP64", 1)])
        if not target.char_signed:
            values.append(("__CHAR_UNSIGNED__", 1))
        if not target.wchar_signed:
            values.append(("__WCHAR_UNSIGNED__", 1))
        if target.operating_system == "android" and cls._ANDROID_MINIMUM.fullmatch(target.minimum_version):
            level = int(target.minimum_version)
            values.extend([("__ANDROID_API__", level), ("__ANDROID_MIN_SDK_VERSION__", level)])
        if target.operating_system in cls._APPLE_OPERATING_SYSTEMS and cls._APPLE_MINIMUM.fullmatch(
            target.minimum_version
        ):
            major, minor = (int(part) for part in target.minimum_version.split("."))
            version = major * 10000 + minor * 100
            values.append(("__ENVIRONMENT_OS_VERSION_MIN_REQUIRED__", version))
            platform = "MAC_OS_X" if target.operating_system == "macos" else "IPHONE_OS"
            values.append((f"__ENVIRONMENT_{platform}_VERSION_MIN_REQUIRED__", version))
        return tuple(values)

    def _validate(self, hosted_abi: HostedAbiManifest) -> None:
        self._validate_aliases()
        self._validate_targets()
        self._validate_macros(hosted_abi)
        self._validate_platform_targets(hosted_abi)

    def _validate_platform_targets(self, hosted_abi: HostedAbiManifest) -> None:
        """Every row has exactly one hosted availability table, so no row ships without one."""

        listed = {target.target for target in hosted_abi.platform_targets}
        unknown = sorted(listed - set(self.labels))
        if unknown:
            raise HostedAbiManifestError(f"hosted platform_targets name unknown targets {unknown!r}")
        missing = sorted(set(self.labels) - listed)
        if missing:
            raise HostedAbiManifestError(f"hosted platform_targets lack a table for targets {missing!r}")

    def _validate_aliases(self) -> None:
        for alias, architecture in self.architecture_aliases:
            if alias in self.ARCHITECTURES:
                raise HostedAbiManifestError(f"architecture alias {alias!r} is a canonical architecture")
            if architecture not in self.ARCHITECTURES:
                raise HostedAbiManifestError(
                    f"architecture alias {alias!r} names {architecture!r}, which is not a canonical architecture"
                )
        rows = {target.operating_system for target in self.targets}
        for operating_system, environment in self.default_environments:
            if operating_system not in rows:
                raise HostedAbiManifestError(
                    f"default environment of {operating_system!r} names an operating system with no row"
                )
            if environment not in self._OS_ENVIRONMENTS.get(operating_system, ()):
                raise HostedAbiManifestError(
                    f"default environment {environment!r} does not fit operating system {operating_system!r}"
                )
            for architecture in sorted(
                {t.architecture for t in self.targets if t.operating_system == operating_system}
            ):
                count = sum(
                    1
                    for target in self.targets
                    if (target.operating_system, target.architecture, target.environment)
                    == (operating_system, architecture, environment)
                )
                if count != 1:
                    raise HostedAbiManifestError(
                        f"{operating_system}-{architecture} must have exactly one row in its default "
                        f"environment {environment!r}"
                    )
        known_labels = set(self.labels)
        for alias, target_label in self.label_aliases:
            if alias in known_labels:
                raise HostedAbiManifestError(f"label alias {alias!r} is a canonical target label")
            if target_label not in known_labels:
                raise HostedAbiManifestError(
                    f"label alias {alias!r} names {target_label!r}, which is not a canonical target label"
                )

    def _validate_targets(self) -> None:
        labels = [target.label for target in self.targets]
        if len(labels) != len(set(labels)):
            duplicate = next(label for label in labels if labels.count(label) > 1)
            raise HostedAbiManifestError(f"target {duplicate!r} appears more than once")
        if labels != sorted(labels):
            raise HostedAbiManifestError("targets must be listed in label order")
        defaults = dict(self.default_environments)
        aliases: dict[str, str] = {}
        triples = {target.triple: target.label for target in self.targets}
        for target in self.targets:
            context = f"target {target.label!r}"
            if target.operating_system not in self.OPERATING_SYSTEMS:
                raise HostedAbiManifestError(f"{context} has unknown operating system {target.operating_system!r}")
            if target.architecture not in self.ARCHITECTURES:
                raise HostedAbiManifestError(f"{context} has unknown architecture {target.architecture!r}")
            if target.environment not in self._OS_ENVIRONMENTS[target.operating_system]:
                raise HostedAbiManifestError(
                    f"{context} has environment {target.environment!r}, which {target.operating_system} does not take"
                )
            default = defaults.get(target.operating_system, "")
            suffix = f"-{target.environment}" if target.environment and target.environment != default else ""
            label = f"{target.operating_system}-{target.architecture}{suffix}"
            if target.label != label:
                raise HostedAbiManifestError(f"{context} must be labelled {label!r}")
            self._validate_minimum(target, context)
            triple = self._cc1_triple(target)
            if target.triple != triple:
                raise HostedAbiManifestError(f"{context} triple {target.triple!r} is not clang's cc1 form {triple!r}")
            if list(target.triple_aliases) != sorted(set(target.triple_aliases)):
                raise HostedAbiManifestError(f"{context} triple_aliases must be sorted and unique")
            for alias in target.triple_aliases:
                if alias in triples:
                    raise HostedAbiManifestError(
                        f"{context} triple alias {alias!r} is the triple of {triples[alias]!r}"
                    )
                if alias in aliases:
                    raise HostedAbiManifestError(
                        f"{context} triple alias {alias!r} is also an alias of {aliases[alias]!r}"
                    )
                aliases[alias] = target.label
            zig = (
                f"{target.architecture}-{target.operating_system}-{target.environment}"
                if target.operating_system in ("linux", "windows")
                else ""
            )
            if target.zig_target != zig:
                raise HostedAbiManifestError(f"{context} zig_target must be {zig!r}")
            if target.target_arguments != (f"--target={target.triple}",):
                raise HostedAbiManifestError(f"{context} target_arguments must be exactly ['--target={target.triple}']")
            self._validate_data_model(target, context)
            if target.sysroot_kind not in self.SYSROOT_KINDS:
                raise HostedAbiManifestError(f"{context} has unknown sysroot_kind {target.sysroot_kind!r}")
            if bool(target.sysroot_name) != (target.sysroot_kind == "xcrun"):
                raise HostedAbiManifestError(f"{context} must name a sysroot_name exactly when sysroot_kind is xcrun")
            sysroot = self._SYSROOTS[(target.operating_system, target.environment)]
            if (target.sysroot_kind, target.sysroot_name) != sysroot:
                raise HostedAbiManifestError(
                    f"{context} must have sysroot_kind {sysroot[0]!r} and sysroot_name {sysroot[1]!r}"
                )
            host = target.operating_system in self._DESKTOP_OPERATING_SYSTEMS and target.environment == default
            if target.compiler_host != host:
                raise HostedAbiManifestError(
                    f"{context} compiler_host must be {str(host).lower()}: compiler hosts are exactly the desktop "
                    "rows in their default environment"
                )
            apple = target.operating_system in self._APPLE_OPERATING_SYSTEMS
            if target.objective_c != apple or target.frameworks != apple:
                raise HostedAbiManifestError(f"{context} objective_c and frameworks must be {str(apple).lower()}")

    def _validate_minimum(self, target: TargetRowSpec, context: str) -> None:
        if target.operating_system in self._APPLE_OPERATING_SYSTEMS:
            pattern, form = self._APPLE_MINIMUM, "MAJOR.MINOR"
        elif target.operating_system == "android":
            pattern, form = self._ANDROID_MINIMUM, "an API level"
        else:
            if target.minimum_version:
                raise HostedAbiManifestError(f"{context} minimum_version must be empty: its triple carries none")
            return
        if not pattern.fullmatch(target.minimum_version):
            raise HostedAbiManifestError(f"{context} minimum_version must be {form}")

    @classmethod
    def _cc1_triple(cls, target: TargetRowSpec) -> str:
        """The triple clang's cc1 uses for a row (``-###``)."""

        architecture = target.architecture
        if target.operating_system in cls._APPLE_OPERATING_SYSTEMS:
            system = "macosx" if target.operating_system == "macos" else "ios"
            suffix = "-simulator" if target.environment == "simulator" else ""
            return f"{cls._APPLE_ARCHITECTURES[architecture]}-apple-{system}{target.minimum_version}.0{suffix}"
        if target.operating_system == "linux":
            return f"{architecture}-unknown-linux-gnu"
        if target.operating_system == "android":
            return f"{architecture}-unknown-linux-android{target.minimum_version}"
        if target.operating_system == "web":
            return f"{architecture}-unknown-emscripten"
        if target.environment == "msvc":
            return f"{architecture}-pc-windows-msvc{cls.MSVC_COMPATIBILITY_VERSION}"
        return f"{architecture}-w64-windows-gnu"

    def _validate_data_model(self, target: TargetRowSpec, context: str) -> None:
        windows = target.operating_system == "windows"
        wasm32 = target.architecture == "wasm32"
        expected_pointer = 4 if wasm32 else 8
        if target.sizeof_pointer != expected_pointer:
            if wasm32:
                raise HostedAbiManifestError(f"{context} sizeof_pointer must be 4 on wasm32")
            raise HostedAbiManifestError(f"{context} sizeof_pointer must be 8: there is no 32-bit row")
        expected_long = 4 if (windows or wasm32) else 8
        if target.sizeof_long != expected_long:
            raise HostedAbiManifestError(f"{context} sizeof_long must be {expected_long}")
        if target.sizeof_wchar_t != (2 if windows else 4):
            raise HostedAbiManifestError(f"{context} sizeof_wchar_t must be {2 if windows else 4}")
        if target.sizeof_long_double not in (8, 16):
            raise HostedAbiManifestError(f"{context} sizeof_long_double must be 8 or 16")

    def _validate_macros(self, hosted_abi: HostedAbiManifest) -> None:
        operating_systems = {target.operating_system for target in self.targets}
        architectures = {target.architecture for target in self.targets}
        environments = {target.environment for target in self.targets}
        for macro in self.predefined_macros:
            context = f"predefined macro {macro.name!r}"
            unknown = sorted(set(macro.operating_systems) - operating_systems)
            if unknown:
                raise HostedAbiManifestError(f"{context} selects unknown operating systems {unknown!r}")
            unknown = sorted(set(macro.architectures) - architectures)
            if unknown:
                raise HostedAbiManifestError(f"{context} selects unknown architectures {unknown!r}")
            unknown = sorted(set(macro.environments) - environments)
            if unknown:
                raise HostedAbiManifestError(f"{context} selects unknown environments {unknown!r}")
            if macro.name in self.DERIVED_MACRO_NAMES:
                raise HostedAbiManifestError(f"{context} is derived from the target columns and cannot be a row")
            apple_only = bool(macro.operating_systems) and set(macro.operating_systems) <= set(
                self._APPLE_OPERATING_SYSTEMS
            )
            web_only = bool(macro.operating_systems) and set(macro.operating_systems) <= {"web"}
            if (
                not self.reserved(macro.name)
                and not (macro.name.startswith("TARGET_") and apple_only)
                and not (macro.name == "BTRC_PLATFORM_WEB" and web_only)
            ):
                raise HostedAbiManifestError(
                    f"{context} is not a reserved name (a TARGET_ name may select only macos and ios)"
                )
            if not any(macro.selects(target) for target in self.targets):
                raise HostedAbiManifestError(f"{context} has a row that selects no target")
            if not 0 <= macro.value <= self._MAXIMUM_VALUE:
                raise HostedAbiManifestError(f"{context} has value {macro.value} outside [0, 2**63 - 1]")
        for name, value in self._PINNED_SIZES:
            rows = [macro for macro in self.predefined_macros if macro.name == name]
            if len(rows) != 1 or rows[0].value != value or not rows[0].selects_every_value():
                raise HostedAbiManifestError(
                    f"predefined macro {name!r} must be one row of value {value} on every target: "
                    "char, short, int and long long are pinned across rows"
                )
        selections: dict[str, list[PredefinedMacroSpec]] = {}
        for macro in self.macro_rows:
            for other in selections.get(macro.name, ()):
                shared = [target.label for target in self.targets if macro.selects(target) and other.selects(target)]
                if shared:
                    raise HostedAbiManifestError(
                        f"predefined macro {macro.name!r} has rows that both select {shared[0]!r}"
                    )
            selections.setdefault(macro.name, []).append(macro)
        for name in self.undefined_macro_names:
            if not self.reserved(name):
                raise HostedAbiManifestError(f"undefined macro name {name!r} is not a reserved name")
            if name in selections:
                raise HostedAbiManifestError(f"undefined macro name {name!r} is also a predefined macro")
        hosted = set(hosted_abi.names.owned) | set(hosted_abi.names.typedefs)
        for name in self.foreign_macro_names:
            if self.reserved(name):
                raise HostedAbiManifestError(f"foreign macro name {name!r} is a reserved name")
            if name in hosted:
                raise HostedAbiManifestError(f"foreign macro name {name!r} is already a hosted-ABI name")
            # A predefined name is refused by M3, and #if reads its row; listing
            # it as foreign too would let the two classifications drift.
            if name in selections:
                raise HostedAbiManifestError(f"foreign macro name {name!r} is also a predefined macro")


class TargetUnion:
    """Merge a generator's per-target results into one target-independent result.

    ``btrc.symbols`` and the LSP builtin catalog do not depend on the target:
    an owner is the union, over every spec target, of a file's live
    declarations (c-preprocessor-conditionals.md, "Stdlib symbol index"). A
    name that two targets declare differently in one file has no union, so
    the generator fails, naming the file and the two targets.

    The union is keyed by the identities the compilers' conditional
    environments distinguish: since PLAN.md Stage 24 commit 1c they select by
    environment too (platform-target-contract.md §1.3), so every row label is
    its own key.
    """

    def __init__(self, targets: TargetManifest) -> None:
        self._labels = tuple(target.label for target in targets.targets)

    @property
    def labels(self) -> tuple[str, ...]:
        return self._labels

    def owners(self, per_target: dict[str, dict[str, set[str]]]) -> dict[str, set[str]]:
        """Union every target's ``symbol -> owning files`` map."""

        self._require_every_target(per_target)
        merged: dict[str, set[str]] = {}
        for label in self._labels:
            for name, files in per_target[label].items():
                merged.setdefault(name, set()).update(files)
        return merged

    def merge[V](self, path: str, per_target: dict[str, dict[str, V]]) -> dict[str, V]:
        """Union one file's per-target declarations, which must agree wherever two targets share a name."""

        self._require_every_target(per_target)
        merged: dict[str, V] = {}
        first_label: dict[str, str] = {}
        for label in self._labels:
            for name, value in per_target[label].items():
                if name not in merged:
                    merged[name] = value
                    first_label[name] = label
                elif merged[name] != value:
                    raise HostedAbiManifestError(
                        f"{path}: {name!r} differs between targets {first_label[name]!r} and {label!r}"
                    )
        return merged

    def _require_every_target(self, per_target: dict[str, object]) -> None:
        if set(per_target) != set(self._labels):
            raise HostedAbiManifestError(f"per-target results must cover exactly the spec targets {self._labels!r}")


class HostedAbiCatalogGenerator:
    """Render data-only Python and btrc hosted-ABI catalogs."""

    _PYTHON_PATH = PurePosixPath("src/compiler/python/abi/generated.py")
    _BTRC_PATH = PurePosixPath("src/compiler/btrc/generated/hosted_abi/Tables.btrc")

    def __init__(self, manifest: HostedAbiManifest, targets: TargetManifest):
        self._manifest = manifest
        self._targets = targets

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        return (
            GeneratedArtifact(self._PYTHON_PATH, self._render_python().encode("utf-8")),
            GeneratedArtifact(self._BTRC_PATH, GeneratedSourceStyle.format_btrc(self._render_btrc(), self._BTRC_PATH)),
        )

    def _render_python(self) -> str:
        lines = [
            '"""Generated hosted-ABI data. Do not edit by hand."""',
            "",
            "from types import MappingProxyType",
            "from typing import NamedTuple",
            "",
            "",
            "class GeneratedAbiTypeRow(NamedTuple):",
            "    base: str",
            "    pointer_depth: int",
            "    is_const: bool",
            "    generic_args: tuple['GeneratedAbiTypeRow', ...]",
            "",
            "",
            "class GeneratedHostedParameterRow(NamedTuple):",
            "    type_shape: GeneratedAbiTypeRow",
            "    effect: str",
            "    callback_lifetime: str | None",
            "",
            "",
            "class GeneratedHostedFunctionRow(NamedTuple):",
            "    name: str",
            "    origin: str",
            "    result: GeneratedAbiTypeRow",
            "    parameters: tuple[GeneratedHostedParameterRow, ...] | None",
            *(f"    {name}: {kind} = {default!r}" for name, kind, default in self._FUNCTION_ROW_DEFAULTS),
            "",
            "",
            "class GeneratedTargetRow(NamedTuple):",
            *(f"    {field.name}: {field.type}" for field in fields(TargetRowSpec)),
            "",
            "",
            "class GeneratedPlatformFamilyRow(NamedTuple):",
            "    family: str",
            "    parent: str | None",
            *(f"    {kind}: frozenset[str]" for kind in HostedAbiPlatformTargetSpec.KINDS),
            "",
            "",
            "class GeneratedPlatformTargetRow(NamedTuple):",
            "    target: str",
            "    family: str | None",
            *(f"    {kind}: frozenset[str]" for kind in HostedAbiPlatformTargetSpec.KINDS),
            "    source: str",
            "",
            "",
            "class GeneratedPredefinedMacroRow(NamedTuple):",
            "    name: str",
            "    value: int",
            "    operating_systems: tuple[str, ...]",
            "    architectures: tuple[str, ...]",
            "    environments: tuple[str, ...]",
            "",
            "",
            "HOSTED_FUNCTION_ROWS: tuple[GeneratedHostedFunctionRow, ...] = (",
        ]
        for function in self._manifest.functions:
            lines.extend(self._python_function(function))
        lines.extend([")", ""])
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_FUNCTION_NAMES", self._manifest.names.functions)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_MACRO_NAMES", self._manifest.names.macros)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_OBJECT_NAMES", self._manifest.names.objects)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_TYPE_NAMES", self._manifest.names.types)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_TYPEDEF_NAMES", self._manifest.names.typedefs)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_NATIVE_NAMES", self._manifest.names.native)
        GeneratedSourceStyle.append_python_tuple(
            lines,
            "HOSTED_RUNTIME_ADOPTING_HELPERS",
            self._manifest.names.runtime_adopting_helpers,
        )
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_NORETURN_FUNCTIONS", self._manifest.names.noreturn)
        GeneratedSourceStyle.append_python_tuple(
            lines, "HOSTED_PLATFORM_FUNCTION_NAMES", self._manifest.platform.functions
        )
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_PLATFORM_MACRO_NAMES", self._manifest.platform.macros)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_PLATFORM_OBJECT_NAMES", self._manifest.platform.objects)
        GeneratedSourceStyle.append_python_tuple(lines, "HOSTED_PLATFORM_TYPE_NAMES", self._manifest.platform.types)
        GeneratedSourceStyle.append_python_tuple(
            lines, "HOSTED_PLATFORM_TYPEDEF_NAMES", self._manifest.platform.typedefs
        )
        lines.extend(self._python_platform_targets())
        lines.extend(
            [
                f"HOSTED_STDLIB_SOURCE_MARKER = {self._manifest.provenance.stdlib_source_marker!r}",
                f"HOSTED_USER_SOURCE_MARKER = {self._manifest.provenance.user_source_marker!r}",
                f"HOSTED_GENERIC_ARGUMENT_NESTING_LIMIT = {self._manifest.limits.generic_argument_nesting}",
                f"HOSTED_ABI_FINGERPRINT = {self._manifest.fingerprint!r}",
                "",
            ]
        )
        lines.extend(self._python_targets())
        return "\n".join(lines)

    def _python_targets(self) -> list[str]:
        lines = ["TARGET_ROWS: tuple[GeneratedTargetRow, ...] = ("]
        for target in self._targets.targets:
            lines.append("    GeneratedTargetRow(")
            for field in fields(TargetRowSpec):
                value = getattr(target, field.name)
                rendered = self._python_names(value) if isinstance(value, tuple) else repr(value)
                lines.append(f"        {field.name}={rendered},")
            lines.append("    ),")
        lines.extend([")", ""])
        for name, table in (
            ("TARGET_ARCHITECTURE_ALIASES", self._targets.architecture_aliases),
            ("TARGET_DEFAULT_ENVIRONMENTS", self._targets.default_environments),
            ("TARGET_LABEL_ALIASES", self._targets.label_aliases),
        ):
            lines.append(f"{name}: MappingProxyType[str, str] = MappingProxyType(")
            lines.append("    {")
            lines.extend(f"        {key!r}: {value!r}," for key, value in table)
            lines.extend(["    }", ")", ""])
        GeneratedSourceStyle.append_python_tuple(lines, "TARGET_ENVIRONMENTS", self._targets.ENVIRONMENTS)
        lines.append("TARGET_PREDEFINED_MACRO_ROWS: tuple[GeneratedPredefinedMacroRow, ...] = (")
        for macro in self._targets.macro_rows:
            lines.extend(
                [
                    "    GeneratedPredefinedMacroRow(",
                    f"        name={macro.name!r},",
                    f"        value={macro.value},",
                    f"        operating_systems={self._python_names(macro.operating_systems)},",
                    f"        architectures={self._python_names(macro.architectures)},",
                    f"        environments={self._python_names(macro.environments)},",
                    "    ),",
                ]
            )
        lines.extend([")", ""])
        GeneratedSourceStyle.append_python_tuple(
            lines, "TARGET_UNDEFINED_MACRO_NAMES", self._targets.undefined_macro_names
        )
        GeneratedSourceStyle.append_python_tuple(lines, "TARGET_FOREIGN_MACRO_NAMES", self._targets.foreign_macro_names)
        GeneratedSourceStyle.append_python_tuple(
            lines, "TARGET_PREDEFINED_MACRO_NAMES", self._targets.predefined_macro_names
        )
        lines.extend([f"TARGET_SPEC_FINGERPRINT = {self._targets.fingerprint!r}", ""])
        return lines

    def _python_platform_targets(self) -> list[str]:
        """``HOSTED_PLATFORM_FAMILIES`` and ``HOSTED_PLATFORM_TARGETS``, as the spec factors them.

        A row's sets hold its own names only; ``HostedAbiRepository`` adds the
        family chain's (hosted-abi-families.md).
        """

        lines = [
            "HOSTED_PLATFORM_FAMILIES: MappingProxyType[str, GeneratedPlatformFamilyRow] = MappingProxyType(",
            "    {",
        ]
        for family in self._manifest.platform_families:
            lines.extend(
                [
                    f"        {family.family!r}: GeneratedPlatformFamilyRow(",
                    f"            family={family.family!r},",
                    f"            parent={family.parent!r},",
                    *self._python_platform_kinds(family),
                    "        ),",
                ]
            )
        lines.extend(
            [
                "    }",
                ")",
                "",
                "HOSTED_PLATFORM_TARGETS: MappingProxyType[str, GeneratedPlatformTargetRow] = MappingProxyType(",
                "    {",
            ]
        )
        for target in self._manifest.platform_targets:
            lines.extend(
                [
                    f"        {target.target!r}: GeneratedPlatformTargetRow(",
                    f"            target={target.target!r},",
                    f"            family={target.family!r},",
                    *self._python_platform_kinds(target),
                    f"            source={target.source!r},",
                    "        ),",
                ]
            )
        lines.extend(["    }", ")", ""])
        return lines

    @staticmethod
    def _python_platform_kinds(table: HostedAbiPlatformFamilySpec | HostedAbiPlatformTargetSpec) -> list[str]:
        lines = []
        for kind in HostedAbiPlatformTargetSpec.KINDS:
            values = getattr(table, kind)
            if not values:
                lines.append(f"            {kind}=frozenset(),")
                continue
            lines.append(f"            {kind}=frozenset(")
            lines.append("                {")
            lines.extend(f"                    {value!r}," for value in values)
            lines.extend(["                }", "            ),"])
        return lines

    @staticmethod
    def _python_names(values: tuple[str, ...]) -> str:
        trailing = "," if len(values) == 1 else ""
        return f"({', '.join(repr(value) for value in values)}{trailing})"

    # The row fields after ``parameters`` with the value a row does not spell
    # (hosted-abi-families.md). Both renderings declare these defaults.
    _FUNCTION_ROW_DEFAULTS = (
        ("variadic", "bool", False),
        ("semantic_result", "GeneratedAbiTypeRow | None", None),
        ("return_effect", "str", "value"),
        ("return_alias_parameter", "int | None", None),
        ("return_alias_null_effect", "str | None", None),
        ("raw_lifetime", "bool", False),
        ("return_deallocator", "str | None", None),
        ("return_alias_shape", "str | None", None),
        ("consume_deallocator", "str | None", None),
        ("return_alias_null_deallocator", "str | None", None),
        ("realtime_effect", "str", "unknown"),
        ("callback_capable", "bool", False),
    )

    def _python_function(self, function: HostedAbiFunctionSpec) -> list[str]:
        parameters = "None"
        if function.parameters_known:
            if not function.parameters:
                parameters = "()"
            else:
                parameter_rows = ", ".join(
                    "GeneratedHostedParameterRow("
                    f"{self._python_type(parameter.type_shape)}, {parameter.effect!r}, "
                    f"{parameter.callback_lifetime!r})"
                    for parameter in function.parameters
                )
                parameters = f"({parameter_rows},)"
        lines = [
            "    GeneratedHostedFunctionRow(",
            f"        name={function.name!r},",
            f"        origin={function.origin!r},",
            f"        result={self._python_type(function.result)},",
            f"        parameters={parameters},",
        ]
        for name, _, default in self._FUNCTION_ROW_DEFAULTS:
            value = getattr(function, name)
            if value == default:
                continue
            rendered = self._python_type(value) if isinstance(value, HostedAbiTypeSpec) else repr(value)
            lines.append(f"        {name}={rendered},")
        lines.append("    ),")
        return lines

    @classmethod
    def _python_type(cls, shape: HostedAbiTypeSpec) -> str:
        arguments = ", ".join(cls._python_type(argument) for argument in shape.generic_args)
        generic_args = f"({arguments},)" if arguments else "()"
        return f"GeneratedAbiTypeRow({shape.base!r}, {shape.pointer_depth}, {shape.is_const!r}, {generic_args})"

    def _render_btrc(self) -> str:
        lines = [
            "/* Generated hosted-ABI data. Do not edit by hand. */",
            "",
            "import Library.Core.Collections.Map;",
            "import Library.Core.Collections.Vector;",
            "",
            "class GeneratedAbiTypeRow {",
            "    public string base;",
            "    public int pointerDepth;",
            "    public bool isConst;",
            "    public Vector<GeneratedAbiTypeRow> genericArgs;",
            "",
            "    public GeneratedAbiTypeRow(string base, int pointerDepth, bool isConst,",
            "            Vector<GeneratedAbiTypeRow> genericArgs) {",
            "        self.base = base;",
            "        self.pointerDepth = pointerDepth;",
            "        self.isConst = isConst;",
            "        self.genericArgs = genericArgs;",
            "    }",
            "}",
            "",
            "class GeneratedHostedParameterRow {",
            "    public GeneratedAbiTypeRow typeShape;",
            "    public string effect;",
            "    public string callbackLifetime;",
            "",
            "    public GeneratedHostedParameterRow(GeneratedAbiTypeRow typeShape, string effect,",
            "            string callbackLifetime) {",
            "        self.typeShape = typeShape;",
            "        self.effect = effect;",
            "        self.callbackLifetime = callbackLifetime;",
            "    }",
            "}",
            "",
            "class GeneratedHostedFunctionRow {",
            "    public string name;",
            "    public string origin;",
            "    public GeneratedAbiTypeRow result;",
            "    public bool parametersKnown;",
            "    public Vector<GeneratedHostedParameterRow> parameters;",
            "    public bool variadic;",
            "    public bool hasSemanticResult;",
            "    public GeneratedAbiTypeRow semanticResult;",
            "    public string returnEffect;",
            "    public int returnAliasParameter;",
            "    public string returnAliasNullEffect;",
            "    public bool rawLifetime;",
            "    public string returnDeallocator;",
            "    public string returnAliasShape;",
            "    public string consumeDeallocator;",
            "    public string returnAliasNullDeallocator;",
            "    public string realtimeEffect;",
            "    public bool callbackCapable;",
            "",
            "    /* A row is built from its four leading columns; every other column",
            "     * starts at the value most rows have, and a row that differs assigns it. */",
            "    public GeneratedHostedFunctionRow(string name, string origin, GeneratedAbiTypeRow result,",
            "            Vector<GeneratedHostedParameterRow> parameters) {",
            "        self.name = name;",
            "        self.origin = origin;",
            "        self.result = result;",
            "        self.parametersKnown = true;",
            "        self.parameters = parameters;",
            "        self.variadic = false;",
            "        self.hasSemanticResult = false;",
            "        self.semanticResult = result;",
            '        self.returnEffect = "value";',
            "        self.returnAliasParameter = -1;",
            '        self.returnAliasNullEffect = "";',
            "        self.rawLifetime = false;",
            '        self.returnDeallocator = "";',
            '        self.returnAliasShape = "";',
            '        self.consumeDeallocator = "";',
            '        self.returnAliasNullDeallocator = "";',
            '        self.realtimeEffect = "unknown";',
            "        self.callbackCapable = false;",
            "    }",
            "}",
            "",
            *self._btrc_target_row_class(),
            "class GeneratedPredefinedMacroRow {",
            "    public string name;",
            "    public long long value;",
            "    public Vector<string> operatingSystems;",
            "    public Vector<string> architectures;",
            "    public Vector<string> environments;",
            "",
            "    public GeneratedPredefinedMacroRow(string name, long long value,",
            "            Vector<string> operatingSystems, Vector<string> architectures,",
            "            Vector<string> environments) {",
            "        self.name = name;",
            "        self.value = value;",
            "        self.operatingSystems = operatingSystems;",
            "        self.architectures = architectures;",
            "        self.environments = environments;",
            "    }",
            "}",
            "",
            "/* The [platform] names every member of one family lacks beyond what its",
            " * parent family lists, one membership table per kind (hosted_abi.toml",
            ' * [[platform_families]]). `parent` is "" for a family without one. */',
            "class GeneratedPlatformFamilyRow {",
            "    public string family;",
            "    public string parent;",
            *(f"    public Map<string, bool> {kind};" for kind in HostedAbiPlatformTargetSpec.KINDS),
            "",
            "    public GeneratedPlatformFamilyRow(string family, string parent) {",
            "        self.family = family;",
            "        self.parent = parent;",
            *self._btrc_platform_kind_fields(),
            "    }",
            "}",
            "",
            "/* The [platform] names one target row's C compile does not declare beyond",
            " * what its family chain lists, one membership table per kind (hosted_abi.toml",
            ' * [[platform_targets]]). `family` is "" for a row without one. */',
            "class GeneratedPlatformTargetRow {",
            "    public string target;",
            "    public string family;",
            "    public string source;",
            *(f"    public Map<string, bool> {kind};" for kind in HostedAbiPlatformTargetSpec.KINDS),
            "",
            "    public GeneratedPlatformTargetRow(string target, string family, string source) {",
            "        self.target = target;",
            "        self.family = family;",
            "        self.source = source;",
            *self._btrc_platform_kind_fields(),
            "    }",
            "}",
            "",
            "class GeneratedHostedAbiData {",
            "    public string stdlibSourceMarker;",
            "    public string userSourceMarker;",
            "    public int genericArgumentNestingLimit;",
            "    public string fingerprint;",
            "    public string targetSpecFingerprint;",
            "    private Vector<GeneratedTargetRow>? targetRowsMemo = null;",
            "    private Map<string, string>? architectureAliasesMemo = null;",
            "    private Map<string, string>? defaultEnvironmentsMemo = null;",
            "    private Map<string, string>? labelAliasesMemo = null;",
            "    private Vector<GeneratedPredefinedMacroRow>? predefinedMacroRowsMemo = null;",
            "    private Map<string, int>? functionSlots = null;",
            "    private Map<string, GeneratedHostedFunctionRow>? functionMemo = null;",
            "    private Map<string, GeneratedPlatformFamilyRow>? platformFamilyMemo = null;",
            "    private Map<string, GeneratedPlatformTargetRow>? platformTargetMemo = null;",
        ]
        name_fields = (
            *self._btrc_name_fields(),
            ("undefinedMacroNames", self._targets.undefined_macro_names),
            ("foreignMacroNames", self._targets.foreign_macro_names),
            ("predefinedMacroNames", self._targets.predefined_macro_names),
        )
        lines.extend(f"    private Vector<string>? {field}Memo = null;" for field, _ in name_fields)
        lines.extend(
            [
                "",
                "    private Vector<GeneratedHostedParameterRow> emptyParameters() {",
                "        Vector<GeneratedHostedParameterRow> values = [];",
                "        return values;",
                "    }",
                "",
                "    private Vector<GeneratedAbiTypeRow> emptyTypes() {",
                "        Vector<GeneratedAbiTypeRow> values = [];",
                "        return values;",
                "    }",
                "",
                "    private Vector<string> emptyNames() {",
                "        Vector<string> values = [];",
                "        return values;",
                "    }",
                "",
                "    public GeneratedHostedAbiData() {",
                "        self.stdlibSourceMarker = "
                f"{GeneratedSourceStyle.btrc_string(self._manifest.provenance.stdlib_source_marker)};",
                f"        self.userSourceMarker = {GeneratedSourceStyle.btrc_string(self._manifest.provenance.user_source_marker)};",
                f"        self.genericArgumentNestingLimit = {self._manifest.limits.generic_argument_nesting};",
                f"        self.fingerprint = {GeneratedSourceStyle.btrc_string(self._manifest.fingerprint)};",
                f"        self.targetSpecFingerprint = {GeneratedSourceStyle.btrc_string(self._targets.fingerprint)};",
                "    }",
                "",
                "    /* Every table builds on first use. A compile that never asks for a",
                "     * name set or a function row never pays for it; building all of them",
                "     * eagerly cost twelve thousand string pushes and map inserts on every",
                "     * start of the compiler. Rows keep their manifest order. */",
                "    private Map<string, GeneratedHostedFunctionRow> memoTable() {",
                "        Map<string, GeneratedHostedFunctionRow>? existing = self.functionMemo;",
                "        if (existing != null) { return existing; }",
                "        Map<string, GeneratedHostedFunctionRow> fresh = {};",
                "        self.functionMemo = fresh;",
                "        return fresh;",
                "    }",
                "",
                "    private Map<string, int> slotTable() {",
                "        Map<string, int>? existing = self.functionSlots;",
                "        if (existing != null) { return existing; }",
                "        Map<string, int> indexed = {};",
                "        self.indexFunctions(indexed);",
                "        self.functionSlots = indexed;",
                "        return indexed;",
                "    }",
                "",
                "    public GeneratedHostedFunctionRow? functionNamed(string name) {",
                "        Map<string, GeneratedHostedFunctionRow> memo = self.memoTable();",
                "        if (memo.has(name)) { return memo.get(name); }",
                "        Map<string, int> slots = self.slotTable();",
                "        if (!slots.has(name)) { return null; }",
                "        GeneratedHostedFunctionRow row = self.functionAt(slots.get(name));",
                "        memo.put(name, row);",
                "        return row;",
                "    }",
                "",
            ]
        )
        # Populating every table from one method produced a single C function of
        # 114,000 lines, and a C optimizer's cost grows superlinearly with
        # function size: that one function accounted for roughly 90% of the time
        # to compile the whole self-hosted compiler. Rows and names therefore
        # spread over many small methods, in manifest order.
        functions = list(self._manifest.functions)
        chunks = range(0, len(functions), self.BTRC_ROWS_PER_METHOD)
        lines.append("    private GeneratedHostedFunctionRow functionAt(int index) {")
        for chunk, start_index in enumerate(chunks):
            bound = start_index + self.BTRC_ROWS_PER_METHOD
            lines.append(f"        if (index < {bound}) {{ return self.functionRow{chunk}(index); }}")
        lines.extend(['        throw "hosted ABI function row index out of range";', "    }", ""])
        for chunk, start_index in enumerate(chunks):
            lines.append(f"    private GeneratedHostedFunctionRow functionRow{chunk}(int index) {{")
            for offset, function in enumerate(functions[start_index : start_index + self.BTRC_ROWS_PER_METHOD]):
                lines.append(f"        if (index == {start_index + offset}) {{")
                lines.extend(self._btrc_function(function))
                lines.append("        }")
            lines.extend(['        throw "hosted ABI function row index out of range";', "    }", ""])
        lines.append("    private void indexFunctions(Map<string, int> slots) {")
        index_chunks = range(0, len(functions), self.BTRC_NAMES_PER_METHOD)
        lines.extend(f"        self.indexFunctions{chunk}(slots);" for chunk, _ in enumerate(index_chunks))
        lines.extend(["    }", ""])
        for chunk, start_index in enumerate(index_chunks):
            lines.append(f"    private void indexFunctions{chunk}(Map<string, int> slots) {{")
            for offset, function in enumerate(functions[start_index : start_index + self.BTRC_NAMES_PER_METHOD]):
                lines.append(
                    f"        slots.put({GeneratedSourceStyle.btrc_string(function.name)}, {start_index + offset});"
                )
            lines.extend(["    }", ""])
        for field, values in name_fields:
            method = f"push{field[:1].upper()}{field[1:]}"
            value_chunks = range(0, len(values), self.BTRC_NAMES_PER_METHOD)
            lines.extend(
                [
                    f"    public Vector<string> {field}() {{",
                    f"        Vector<string>? memo = self.{field}Memo;",
                    "        if (memo != null) { return memo; }",
                    "        Vector<string> built = [];",
                ]
            )
            lines.extend(f"        self.{method}{chunk}(built);" for chunk, _ in enumerate(value_chunks))
            lines.extend([f"        self.{field}Memo = built;", "        return built;", "    }", ""])
            for chunk, start_index in enumerate(value_chunks):
                lines.append(f"    private void {method}{chunk}(Vector<string> values) {{")
                lines.extend(
                    f"        values.push({GeneratedSourceStyle.btrc_string(value)});"
                    for value in values[start_index : start_index + self.BTRC_NAMES_PER_METHOD]
                )
                lines.extend(["    }", ""])
        lines.extend(self._btrc_platform_targets())
        lines.extend(self._btrc_targets())
        lines.extend(["}", ""])
        return "\n".join(lines)

    @staticmethod
    def _btrc_platform_kind_fields() -> list[str]:
        """One empty membership table per kind, in a platform row's constructor."""

        return [
            line
            for index, kind in enumerate(HostedAbiPlatformTargetSpec.KINDS)
            for line in (f"        Map<string, bool> names{index} = {{}};", f"        self.{kind} = names{index};")
        ]

    def _btrc_platform_targets(self) -> list[str]:
        """``platformFamily(name)`` and ``platformTarget(label)``, as the spec factors them.

        Each builds one row's tables on first use and for that row only, so a
        compile pays for its target's row and that row's family chain. A row's
        tables hold its own names; ``HostedAbiRepository`` adds the chain's
        (hosted-abi-families.md). Each kind's names spread over small methods,
        like the hosted tables.
        """

        lines: list[str] = []
        for stem, parameter, tables in (
            (
                "Family",
                "name",
                tuple(
                    (family.family, (family.family, family.parent or ""), family)
                    for family in self._manifest.platform_families
                ),
            ),
            (
                "Target",
                "label",
                tuple(
                    (target.target, (target.target, target.family or "", target.source), target)
                    for target in self._manifest.platform_targets
                ),
            ),
        ):
            row_class = f"GeneratedPlatform{stem}Row"
            lines.extend(
                [
                    f"    private Map<string, {row_class}> platform{stem}Table() {{",
                    f"        Map<string, {row_class}>? existing = self.platform{stem}Memo;",
                    "        if (existing != null) { return existing; }",
                    f"        Map<string, {row_class}> fresh = {{}};",
                    f"        self.platform{stem}Memo = fresh;",
                    "        return fresh;",
                    "    }",
                    "",
                    f"    public {row_class}? platform{stem}(string {parameter}) {{",
                    f"        Map<string, {row_class}> memo = self.platform{stem}Table();",
                    f"        if (memo.has({parameter})) {{ return memo.get({parameter}); }}",
                    f"        {row_class}? built = self.platform{stem}Named({parameter});",
                    f"        if (built != null) {{ memo.put({parameter}, built); }}",
                    "        return built;",
                    "    }",
                    "",
                    f"    private {row_class}? platform{stem}Named(string {parameter}) {{",
                ]
            )
            lines.extend(
                f"        if ({parameter} == {GeneratedSourceStyle.btrc_string(key)}) "
                f"{{ return self.platform{stem}{index}(); }}"
                for index, (key, _, _) in enumerate(tables)
            )
            lines.extend(["        return null;", "    }", ""])
            for index, (_, columns, table) in enumerate(tables):
                arguments = ", ".join(GeneratedSourceStyle.btrc_string(column) for column in columns)
                body = [
                    f"    private {row_class} platform{stem}{index}() {{",
                    f"        {row_class} row = {row_class}({arguments});",
                ]
                methods: list[str] = []
                for kind in HostedAbiPlatformTargetSpec.KINDS:
                    values = getattr(table, kind)
                    for chunk, start_index in enumerate(range(0, len(values), self.BTRC_NAMES_PER_METHOD)):
                        method = f"putPlatform{stem}{index}{kind[:1].upper()}{kind[1:]}{chunk}"
                        body.append(f"        self.{method}(row.{kind});")
                        methods.append(f"    private void {method}(Map<string, bool> names) {{")
                        methods.extend(
                            f"        names.put({GeneratedSourceStyle.btrc_string(value)}, true);"
                            for value in values[start_index : start_index + self.BTRC_NAMES_PER_METHOD]
                        )
                        methods.extend(["    }", ""])
                lines.extend([*body, "        return row;", "    }", "", *methods])
        return lines

    def _btrc_targets(self) -> list[str]:
        """The target spec's rows and tables, built on first use like the hosted tables."""

        lines = [
            "    public Vector<GeneratedTargetRow> targetRows() {",
            "        Vector<GeneratedTargetRow>? memo = self.targetRowsMemo;",
            "        if (memo != null) { return memo; }",
            "        Vector<GeneratedTargetRow> built = [];",
        ]
        for target in self._targets.targets:
            arguments = ", ".join(self._btrc_value(getattr(target, field.name)) for field in fields(TargetRowSpec))
            lines.append(f"        built.push(GeneratedTargetRow({arguments}));")
        lines.extend(["        self.targetRowsMemo = built;", "        return built;", "    }", ""])
        for method, table in (
            ("architectureAliases", self._targets.architecture_aliases),
            ("defaultEnvironments", self._targets.default_environments),
            ("labelAliases", self._targets.label_aliases),
        ):
            lines.extend(
                [
                    f"    public Map<string, string> {method}() {{",
                    f"        Map<string, string>? memo = self.{method}Memo;",
                    "        if (memo != null) { return memo; }",
                    "        Map<string, string> built = {};",
                ]
            )
            lines.extend(
                f"        built.put({GeneratedSourceStyle.btrc_string(key)}, {GeneratedSourceStyle.btrc_string(value)});"
                for key, value in table
            )
            lines.extend([f"        self.{method}Memo = built;", "        return built;", "    }", ""])
        # The hand-written rows, then the derived ones, spread over small
        # methods like the hosted tables.
        macros = list(self._targets.macro_rows)
        chunks = range(0, len(macros), self.BTRC_ROWS_PER_METHOD)
        lines.extend(
            [
                "    public Vector<GeneratedPredefinedMacroRow> predefinedMacroRows() {",
                "        Vector<GeneratedPredefinedMacroRow>? memo = self.predefinedMacroRowsMemo;",
                "        if (memo != null) { return memo; }",
                "        Vector<GeneratedPredefinedMacroRow> built = [];",
            ]
        )
        lines.extend(f"        self.pushPredefinedMacroRows{chunk}(built);" for chunk, _ in enumerate(chunks))
        lines.extend(["        self.predefinedMacroRowsMemo = built;", "        return built;", "    }", ""])
        for chunk, start_index in enumerate(chunks):
            lines.append(
                f"    private void pushPredefinedMacroRows{chunk}(Vector<GeneratedPredefinedMacroRow> built) {{"
            )
            lines.extend(
                "        built.push(GeneratedPredefinedMacroRow("
                f"{GeneratedSourceStyle.btrc_string(macro.name)}, {macro.value}LL, "
                f"{self._btrc_names(macro.operating_systems)}, {self._btrc_names(macro.architectures)}, "
                f"{self._btrc_names(macro.environments)}));"
                for macro in macros[start_index : start_index + self.BTRC_ROWS_PER_METHOD]
            )
            lines.extend(["    }", ""])
        return lines

    @classmethod
    def _btrc_target_row_class(cls) -> list[str]:
        """``GeneratedTargetRow`` with the spec's columns respelled in camelCase, in spec order."""

        columns = [(cls._btrc_field(field.name), cls._BTRC_COLUMN_TYPES[field.type]) for field in fields(TargetRowSpec)]
        parameters = ", ".join(f"{kind} {name}" for name, kind in columns)
        return [
            "class GeneratedTargetRow {",
            *(f"    public {kind} {name};" for name, kind in columns),
            "",
            f"    public GeneratedTargetRow({parameters}) {{",
            *(f"        self.{name} = {name};" for name, _ in columns),
            "    }",
            "}",
            "",
        ]

    _BTRC_COLUMN_TYPES = MappingProxyType(
        {"str": "string", "int": "int", "bool": "bool", "tuple[str, ...]": "Vector<string>"}
    )

    @staticmethod
    def _btrc_field(name: str) -> str:
        """Respell one snake_case spec field the way btrc source spells names."""

        head, *rest = name.split("_")
        return head + "".join(part[:1].upper() + part[1:] for part in rest)

    def _btrc_value(self, value: object) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, tuple):
            return self._btrc_names(value)
        return GeneratedSourceStyle.btrc_string(str(value))

    @staticmethod
    def _btrc_names(values: tuple[str, ...]) -> str:
        if not values:
            return "self.emptyNames()"
        return f"[{', '.join(GeneratedSourceStyle.btrc_string(value) for value in values)}]"

    BTRC_ROWS_PER_METHOD = 40
    BTRC_NAMES_PER_METHOD = 250

    def _btrc_function(self, function: HostedAbiFunctionSpec) -> list[str]:
        """One row: its four leading columns, then an assignment per column that is not the default."""

        constructor = [
            "GeneratedHostedFunctionRow(",
            f"            {GeneratedSourceStyle.btrc_string(function.name)},",
            f"            {GeneratedSourceStyle.btrc_string(function.origin)},",
            f"            {self._btrc_type(function.result)},",
        ]
        if function.parameters:
            constructor.append("            [")
            constructor.extend(
                "                GeneratedHostedParameterRow("
                f"{self._btrc_type(parameter.type_shape)}, "
                f"{GeneratedSourceStyle.btrc_string(parameter.effect)}, "
                f"{self._btrc_optional(parameter.callback_lifetime)}),"
                for parameter in function.parameters
            )
            constructor.append("            ]);")
        else:
            constructor.append("            self.emptyParameters());")
        assignments = []
        if not function.parameters_known:
            assignments.append("row.parametersKnown = false;")
        if function.variadic:
            assignments.append("row.variadic = true;")
        if function.semantic_result is not None:
            assignments.append("row.hasSemanticResult = true;")
            assignments.append(f"row.semanticResult = {self._btrc_type(function.semantic_result)};")
        if function.return_effect != "value":
            assignments.append(f"row.returnEffect = {GeneratedSourceStyle.btrc_string(function.return_effect)};")
        if function.return_alias_parameter is not None:
            assignments.append(f"row.returnAliasParameter = {function.return_alias_parameter};")
        if function.raw_lifetime:
            assignments.append("row.rawLifetime = true;")
        if function.realtime_effect != "unknown":
            assignments.append(f"row.realtimeEffect = {GeneratedSourceStyle.btrc_string(function.realtime_effect)};")
        if function.callback_capable:
            assignments.append("row.callbackCapable = true;")
        for field, value in (
            ("returnAliasNullEffect", function.return_alias_null_effect),
            ("returnDeallocator", function.return_deallocator),
            ("returnAliasShape", function.return_alias_shape),
            ("consumeDeallocator", function.consume_deallocator),
            ("returnAliasNullDeallocator", function.return_alias_null_deallocator),
        ):
            if value is not None:
                assignments.append(f"row.{field} = {GeneratedSourceStyle.btrc_string(value)};")
        if not assignments:
            return [f"            return {constructor[0]}", *constructor[1:]]
        return [
            f"            GeneratedHostedFunctionRow row = {constructor[0]}",
            *constructor[1:],
            *(f"            {assignment}" for assignment in assignments),
            "            return row;",
        ]

    def _btrc_name_fields(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """The name sets the self-hosted analyzer consults (HostedAbiRepository).

        The reference tables carry every set; the self-host only ever asks
        whether a name is a hosted function, macro, object, type, typedef,
        adopting helper, non-returning or realtime-safe function, and its
        structure contract rejects accessors nothing calls, so the other sets
        are not emitted for it. Neither rendering spells the owned names: each
        owner takes the union of the functions, macros, objects and types.
        """

        return (
            ("functionNames", self._manifest.names.functions),
            ("macroNames", self._manifest.names.macros),
            ("objectNames", self._manifest.names.objects),
            ("typeNames", self._manifest.names.types),
            ("typedefNames", self._manifest.names.typedefs),
            ("runtimeAdoptingHelpers", self._manifest.names.runtime_adopting_helpers),
            ("noreturnFunctions", self._manifest.names.noreturn),
            (
                "realtimeSafeFunctionNames",
                tuple(function.name for function in self._manifest.functions if function.realtime_effect == "safe"),
            ),
        )

    def _btrc_type(self, shape: HostedAbiTypeSpec) -> str:
        arguments = ", ".join(self._btrc_type(argument) for argument in shape.generic_args)
        generic_args = f"[{arguments}]" if arguments else "self.emptyTypes()"
        return (
            "GeneratedAbiTypeRow("
            f"{GeneratedSourceStyle.btrc_string(shape.base)}, {shape.pointer_depth}, "
            f"{'true' if shape.is_const else 'false'}, {generic_args})"
        )

    def _btrc_optional(self, value: str | None) -> str:
        return GeneratedSourceStyle.btrc_string(value or "")
