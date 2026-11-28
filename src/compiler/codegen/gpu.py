"""Validated GPU language specification and its generated compiler tables."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

from . import GeneratedArtifact, GeneratedSourceStyle
from .manifest_fields import ManifestFields


class GpuManifestError(ValueError):
    """The shared GPU language specification is malformed."""


@dataclass(frozen=True, slots=True)
class GpuTargetSpec:
    name: str
    format: int
    backend: str
    backend_value: int


@dataclass(frozen=True, slots=True)
class GpuPlatformBackendSpec:
    platform: str
    backend: str
    target: str
    runtime_targets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GpuScalarSpec:
    ir: str
    names: tuple[str, ...]
    c: str
    size: int
    align: int
    features: int
    storage_features: int
    wgsl: str
    msl: str
    spirv: str
    ptx: str


@dataclass(frozen=True, slots=True)
class GpuValueTypeSpec:
    name: str
    c: str
    scalar: str
    rows: int
    columns: int
    size: int
    align: int
    wgsl: str
    msl: str


@dataclass(frozen=True, slots=True)
class GpuContextSpec:
    name: str
    stage: str
    shape: str
    workgroup: tuple[int, ...]
    members: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class GpuMethodSpec:
    name: str
    params: tuple[str, ...]
    returns: str
    stages: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GpuResourceSpec:
    name: str
    kind: str
    access: str
    stages: tuple[str, ...]
    slots: int
    dimension: int
    argument: str
    binds: str
    handle: str
    members: tuple[tuple[str, str], ...]
    methods: tuple[GpuMethodSpec, ...]


@dataclass(frozen=True, slots=True)
class GpuCallTypeSpec:
    name: str
    stage: str
    c: str


@dataclass(frozen=True, slots=True)
class GpuFormatSpec:
    name: str
    value: int
    sample: str
    wgsl: str
    msl: str
    spirv: str


@dataclass(frozen=True, slots=True)
class GpuSignatureSpec:
    returns: str
    params: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GpuFunctionSpec:
    name: str
    signatures: tuple[GpuSignatureSpec, ...]
    stage: str
    op: str
    wgsl: tuple[tuple[str, str], ...]
    msl: tuple[tuple[str, str], ...]
    spirv: tuple[tuple[str, str], ...]
    ptx: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class GpuManifest:
    """The GPU surface both compilers and every shader emitter share."""

    _FIELDS = ManifestFields(GpuManifestError, empty_strings=True)

    limits: tuple[tuple[str, int], ...]
    targets: tuple[GpuTargetSpec, ...]
    platform_backends: tuple[GpuPlatformBackendSpec, ...]
    signed_wrapping_ops: tuple[str, ...]
    signed_wrapping: tuple[tuple[str, str], ...]
    features: tuple[tuple[str, int], ...]
    scalars: tuple[GpuScalarSpec, ...]
    value_types: tuple[GpuValueTypeSpec, ...]
    context_types: tuple[GpuContextSpec, ...]
    resource_types: tuple[GpuResourceSpec, ...]
    call_types: tuple[GpuCallTypeSpec, ...]
    typed_calls: tuple[tuple[str, str], ...]
    formats: tuple[GpuFormatSpec, ...]
    functions: tuple[GpuFunctionSpec, ...]
    bfloat16_to_float: tuple[str, ...]
    bfloat16_from_float: tuple[str, ...]
    reserved_words: tuple[str, ...]

    _ROOT_KEYS = frozenset(
        {
            "schema_version",
            "limits",
            "targets",
            "platform_backends",
            "signed_wrapping",
            "features",
            "scalars",
            "value_types",
            "context_types",
            "resource_types",
            "call_types",
            "typed_calls",
            "formats",
            "functions",
            "bfloat16",
            "reserved",
        }
    )
    _LIMIT_KEYS = (
        "binding_slots",
        "color_targets",
        "vertex_buffers",
        "vertex_attributes",
        "workgroup_extents",
        "uniform_block_alignment",
    )
    # The order of IRGpuScalar in both IR models.
    _SCALAR_ORDER = ("bool", "u8", "i32", "u32", "i64", "u64", "f32", "f16", "bf16")
    _STAGES = frozenset({"compute", "vertex", "pixel"})
    _SHAPES = frozenset({"", "elements", "pixels", "groups"})
    _RESOURCE_KINDS = frozenset(
        {"buffer", "texture", "storage", "sampled", "sampler", "shared"}
    )
    _ACCESSES = frozenset({"read", "write", "readwrite"})
    _ARGUMENTS = frozenset({"", "element", "texel", "format", "element_length"})
    _FUNCTION_OPS = frozenset({"builtin", "barrier", "discard"})
    _TYPE_CLASSES = frozenset({"F", "I", "N", "G", "M"})
    _OPERAND_CLASSES = frozenset({"default", "f", "fv", "i", "iv", "u", "uv", "m"})
    _MEMBER_PLACEHOLDERS = frozenset({"T", "C"})
    _IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
    _WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    _SIGNATURE = re.compile(
        r"(?P<returns>[A-Za-z_][A-Za-z0-9_]*)\((?P<params>[^()]*)\)\Z"
    )
    _STEP = re.compile(r"[a-z_]+ = [a-z_]+( [a-z_0-9]+)+\Z")
    _BACKENDS = ("wgsl", "msl", "spirv", "ptx")
    # The order an entry's payloads are embedded in (section 4.2).
    _TARGET_ORDER = ("msl", "spirv", "ptx", "wgsl")
    _PLATFORMS = ("macos", "ios", "linux", "windows", "android")

    @classmethod
    def load(cls, path: Path) -> GpuManifest:
        try:
            data = path.read_bytes()
            if b"\x00" in data or b"\r" in data:
                raise GpuManifestError(
                    f"GPU manifest must be NUL-free UTF-8 with LF endings: {path}"
                )
            document = tomllib.loads(data.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise GpuManifestError(
                f"cannot read GPU manifest {path}: {error}"
            ) from error
        cls._FIELDS.require_keys(document, cls._ROOT_KEYS, "GPU manifest")
        if (
            document["schema_version"] != 1
            or type(document["schema_version"]) is not int
        ):
            raise GpuManifestError(
                f"unsupported GPU manifest schema version: {document['schema_version']!r}"
            )
        limits_table = cls._FIELDS.table(document, "limits", "GPU manifest")
        cls._FIELDS.require_keys(limits_table, frozenset(cls._LIMIT_KEYS), "limits")
        limits = tuple(
            (key, cls._positive(limits_table, key, "limits")) for key in cls._LIMIT_KEYS
        )

        targets = tuple(
            cls._target(value, index)
            for index, value in enumerate(cls._rows(document, "targets"))
        )
        if tuple(target.name for target in targets) != cls._TARGET_ORDER:
            raise GpuManifestError(
                "targets must be listed in payload order: "
                + ", ".join(cls._TARGET_ORDER)
            )
        platform_backends = tuple(
            cls._platform_backend(value, index, targets)
            for index, value in enumerate(cls._rows(document, "platform_backends"))
        )
        if tuple(row.platform for row in platform_backends) != cls._PLATFORMS:
            raise GpuManifestError(
                "platform_backends must list exactly: " + ", ".join(cls._PLATFORMS)
            )
        wrapping = cls._FIELDS.table(document, "signed_wrapping", "GPU manifest")
        cls._FIELDS.require_keys(
            wrapping, frozenset({"ops", *cls._BACKENDS}), "signed_wrapping"
        )
        signed_wrapping_ops = cls._strings(wrapping, "ops", "signed_wrapping")
        signed_wrapping = tuple(
            (
                backend,
                cls._choice(
                    wrapping,
                    backend,
                    "signed_wrapping",
                    frozenset({"native", "unsigned"}),
                ),
            )
            for backend in cls._BACKENDS
        )
        features = tuple(
            cls._feature(value, index)
            for index, value in enumerate(cls._rows(document, "features"))
        )
        if tuple(bit for _, bit in features) != tuple(range(len(features))):
            raise GpuManifestError("features must be listed in bit order from 0")
        cls._unique(tuple(name for name, _ in features), "feature")
        feature_bits = dict(features)

        scalars = tuple(
            cls._scalar(value, index, feature_bits)
            for index, value in enumerate(cls._rows(document, "scalars"))
        )
        if tuple(scalar.ir for scalar in scalars) != cls._SCALAR_ORDER:
            raise GpuManifestError(
                "scalars must be listed in IRGpuScalar order: "
                + ", ".join(cls._SCALAR_ORDER)
            )
        scalar_names = tuple(name for scalar in scalars for name in scalar.names)
        cls._unique(scalar_names, "scalar")

        value_types = tuple(
            cls._value_type(value, index, scalars)
            for index, value in enumerate(cls._rows(document, "value_types"))
        )
        value_names = scalar_names + tuple(value.name for value in value_types)
        known = frozenset(value_names) | frozenset({"void"})

        context_types = tuple(
            cls._context(value, index, known)
            for index, value in enumerate(cls._rows(document, "context_types"))
        )
        resource_types = tuple(
            cls._resource(value, index, known)
            for index, value in enumerate(cls._rows(document, "resource_types"))
        )
        call_types = tuple(
            cls._call_type(value, index)
            for index, value in enumerate(cls._rows(document, "call_types"))
        )
        typed_calls_table = cls._FIELDS.table(document, "typed_calls", "GPU manifest")
        typed_call_keys = ("render_pipeline", "erased_buffer", "erased_buffer_handle")
        cls._FIELDS.require_keys(
            typed_calls_table, frozenset(typed_call_keys), "typed_calls"
        )
        typed_calls = tuple(
            (key, cls._identifier(typed_calls_table, key, "typed_calls"))
            for key in typed_call_keys
        )
        formats = tuple(
            cls._format(value, index, scalars)
            for index, value in enumerate(cls._rows(document, "formats"))
        )
        if tuple(sorted(spec.value for spec in formats)) != tuple(
            spec.value for spec in formats
        ):
            raise GpuManifestError("formats must be listed in BtrcGpuFormat order")
        functions = tuple(
            cls._function(value, index, known)
            for index, value in enumerate(cls._rows(document, "functions"))
        )
        cls._unique(
            value_names
            + tuple(spec.name for spec in context_types)
            + tuple(spec.name for spec in resource_types)
            + tuple(spec.name for spec in call_types)
            + tuple(spec.name for spec in formats),
            "built-in type",
        )
        cls._unique(tuple(spec.name for spec in functions), "function")

        bfloat = cls._FIELDS.table(document, "bfloat16", "GPU manifest")
        cls._FIELDS.require_keys(
            bfloat, frozenset({"to_float", "from_float"}), "bfloat16"
        )
        reserved = cls._FIELDS.table(document, "reserved", "GPU manifest")
        cls._FIELDS.require_keys(reserved, frozenset({"words"}), "reserved")
        words = cls._strings(reserved, "words", "reserved")
        cls._unique(words, "reserved word")
        for word in words:
            if not cls._IDENTIFIER.fullmatch(word):
                raise GpuManifestError(f"reserved word is not an identifier: {word!r}")
        return cls(
            limits=limits,
            targets=targets,
            platform_backends=platform_backends,
            signed_wrapping_ops=signed_wrapping_ops,
            signed_wrapping=signed_wrapping,
            features=features,
            scalars=scalars,
            value_types=value_types,
            context_types=context_types,
            resource_types=resource_types,
            call_types=call_types,
            typed_calls=typed_calls,
            formats=formats,
            functions=functions,
            bfloat16_to_float=cls._steps(bfloat, "to_float"),
            bfloat16_from_float=cls._steps(bfloat, "from_float"),
            reserved_words=cls._reserved(
                words, scalars, value_types, formats, functions
            ),
        )

    @classmethod
    def _reserved(
        cls,
        words: tuple[str, ...],
        scalars: tuple[GpuScalarSpec, ...],
        value_types: tuple[GpuValueTypeSpec, ...],
        formats: tuple[GpuFormatSpec, ...],
        functions: tuple[GpuFunctionSpec, ...],
    ) -> tuple[str, ...]:
        """The listed words plus every WGSL and MSL spelling this spec uses."""

        spellings: list[str] = []
        for scalar in scalars:
            spellings.extend((scalar.wgsl, scalar.msl))
        for value in value_types:
            spellings.extend((value.wgsl, value.msl))
        spellings.extend(spec.wgsl for spec in formats)
        for function in functions:
            spellings.extend(text for _, text in function.wgsl + function.msl)
        derived = {
            word for spelling in spellings for word in cls._WORD.findall(spelling)
        }
        return tuple(sorted(set(words) | derived))

    @classmethod
    def _rows(cls, document: dict[str, Any], key: str) -> list[dict[str, Any]]:
        rows = document.get(key)
        if (
            not isinstance(rows, list)
            or not rows
            or not all(isinstance(row, dict) for row in rows)
        ):
            raise GpuManifestError(f"{key} must be a non-empty array of tables")
        return rows

    @classmethod
    def _target(cls, value: dict[str, Any], index: int) -> GpuTargetSpec:
        context = f"targets[{index}]"
        cls._FIELDS.require_keys(
            value, frozenset({"name", "format", "backend", "backend_value"}), context
        )
        return GpuTargetSpec(
            cls._identifier(value, "name", context),
            cls._positive(value, "format", context),
            cls._identifier(value, "backend", context),
            cls._positive(value, "backend_value", context),
        )

    @classmethod
    def _platform_backend(
        cls, value: dict[str, Any], index: int, targets: tuple[GpuTargetSpec, ...]
    ) -> GpuPlatformBackendSpec:
        context = f"platform_backends[{index}]"
        cls._FIELDS.require_keys(
            value, frozenset({"platform", "backend", "runtime_targets"}), context
        )
        backend = cls._identifier(value, "backend", context)
        target = next((spec.name for spec in targets if spec.backend == backend), None)
        if target is None:
            raise GpuManifestError(
                f"{context}.backend names no target's backend: {backend}"
            )
        runtime_targets = cls._strings(value, "runtime_targets", context)
        names = tuple(spec.name for spec in targets)
        if any(name not in names or name == target for name in runtime_targets):
            raise GpuManifestError(f"{context}.runtime_targets must name other targets")
        return GpuPlatformBackendSpec(
            cls._identifier(value, "platform", context),
            backend,
            target,
            runtime_targets,
        )

    @classmethod
    def _feature(cls, value: dict[str, Any], index: int) -> tuple[str, int]:
        context = f"features[{index}]"
        cls._FIELDS.require_keys(value, frozenset({"name", "bit"}), context)
        return cls._identifier(value, "name", context), cls._FIELDS.integer(
            value, "bit", context
        )

    @classmethod
    def _scalar(
        cls, value: dict[str, Any], index: int, feature_bits: dict[str, int]
    ) -> GpuScalarSpec:
        context = f"scalars[{index}]"
        keys = frozenset(
            {
                "ir",
                "names",
                "c",
                "size",
                "align",
                "features",
                "storage_features",
                "wgsl",
                "msl",
                "spirv",
                "ptx",
            }
        )
        cls._FIELDS.require_keys(value, keys, context)
        names = cls._strings(value, "names", context)
        if not names:
            raise GpuManifestError(f"{context}.names must not be empty")
        return GpuScalarSpec(
            ir=cls._identifier(value, "ir", context),
            names=names,
            c=cls._nonempty(value, "c", context),
            size=cls._positive(value, "size", context),
            align=cls._positive(value, "align", context),
            features=cls._feature_mask(value, "features", context, feature_bits),
            storage_features=cls._feature_mask(
                value, "storage_features", context, feature_bits
            ),
            wgsl=cls._FIELDS.string(value, "wgsl", context),
            msl=cls._nonempty(value, "msl", context),
            spirv=cls._nonempty(value, "spirv", context),
            ptx=cls._nonempty(value, "ptx", context),
        )

    @classmethod
    def _value_type(
        cls, value: dict[str, Any], index: int, scalars: tuple[GpuScalarSpec, ...]
    ) -> GpuValueTypeSpec:
        context = f"value_types[{index}]"
        keys = frozenset(
            {"name", "c", "scalar", "rows", "columns", "size", "align", "wgsl", "msl"}
        )
        cls._FIELDS.require_keys(value, keys, context)
        scalar = cls._identifier(value, "scalar", context)
        component = next((spec for spec in scalars if spec.ir == scalar), None)
        if component is None:
            raise GpuManifestError(f"{context}.scalar names no scalar: {scalar}")
        rows = cls._FIELDS.integer(value, "rows", context)
        columns = cls._FIELDS.integer(value, "columns", context)
        if rows not in (2, 3, 4) or columns not in (0, rows):
            raise GpuManifestError(
                f"{context} must be a vector of 2 to 4 rows or a square matrix"
            )
        # The C11 layout of the definitions in btrc_rt.h: a vector is aligned
        # to its size and a three-component vector occupies four components.
        padded = 4 if rows == 3 else rows
        size = padded * component.size * (columns or 1)
        spec = GpuValueTypeSpec(
            name=cls._identifier(value, "name", context),
            c=cls._identifier(value, "c", context),
            scalar=scalar,
            rows=rows,
            columns=columns,
            size=cls._positive(value, "size", context),
            align=cls._positive(value, "align", context),
            wgsl=cls._nonempty(value, "wgsl", context),
            msl=cls._nonempty(value, "msl", context),
        )
        if spec.size != size or spec.align != padded * component.size:
            raise GpuManifestError(
                f"{context}: size and align must be those of the C definition ({size})"
            )
        return spec

    @classmethod
    def _context(
        cls, value: dict[str, Any], index: int, known: frozenset[str]
    ) -> GpuContextSpec:
        context = f"context_types[{index}]"
        cls._FIELDS.require_keys(
            value,
            frozenset({"name", "stage", "shape", "workgroup", "members"}),
            context,
        )
        workgroup = value["workgroup"]
        if (
            not isinstance(workgroup, list)
            or len(workgroup) not in (0, 3)
            or not all(type(extent) is int and extent > 0 for extent in workgroup)
        ):
            raise GpuManifestError(
                f"{context}.workgroup must be empty or three positive integers"
            )
        return GpuContextSpec(
            name=cls._identifier(value, "name", context),
            stage=cls._choice(value, "stage", context, cls._STAGES),
            shape=cls._choice(value, "shape", context, cls._SHAPES),
            workgroup=tuple(workgroup),
            members=cls._members(value, context, known),
        )

    @classmethod
    def _resource(
        cls, value: dict[str, Any], index: int, known: frozenset[str]
    ) -> GpuResourceSpec:
        context = f"resource_types[{index}]"
        keys = frozenset(
            {
                "name",
                "kind",
                "access",
                "stages",
                "slots",
                "dimension",
                "argument",
                "binds",
                "handle",
                "members",
                "methods",
            }
        )
        cls._FIELDS.require_keys(value, keys, context)
        raw_methods = value["methods"]
        if not isinstance(raw_methods, list) or not all(
            isinstance(method, dict) for method in raw_methods
        ):
            raise GpuManifestError(f"{context}.methods must be an array of tables")
        member_types = known | cls._MEMBER_PLACEHOLDERS | {"Sampler"}
        methods = []
        for number, method in enumerate(raw_methods):
            method_context = f"{context}.methods[{number}]"
            cls._FIELDS.require_keys(
                method,
                frozenset({"name", "params", "returns", "stages"}),
                method_context,
            )
            params = cls._strings(method, "params", method_context)
            returns = cls._nonempty(method, "returns", method_context)
            for type_name in (*params, returns):
                if type_name not in member_types:
                    raise GpuManifestError(
                        f"{method_context} names an unknown type: {type_name}"
                    )
            methods.append(
                GpuMethodSpec(
                    cls._identifier(method, "name", method_context),
                    params,
                    returns,
                    cls._stages(method, method_context),
                )
            )
        slots = cls._FIELDS.integer(value, "slots", context)
        dimension = cls._FIELDS.integer(value, "dimension", context)
        if slots not in (0, 1, 2) or dimension not in (0, 1, 2, 3):
            raise GpuManifestError(
                f"{context}: slots must be 0 to 2 and dimension 0 to 3"
            )
        stages = cls._stages(value, context)
        if not stages:
            raise GpuManifestError(f"{context}.stages must not be empty")
        return GpuResourceSpec(
            name=cls._identifier(value, "name", context),
            kind=cls._choice(value, "kind", context, cls._RESOURCE_KINDS),
            access=cls._choice(value, "access", context, cls._ACCESSES),
            stages=stages,
            slots=slots,
            dimension=dimension,
            argument=cls._choice(value, "argument", context, cls._ARGUMENTS),
            binds=cls._FIELDS.string(value, "binds", context),
            handle=cls._FIELDS.string(value, "handle", context),
            members=cls._members(value, context, known),
            methods=tuple(methods),
        )

    @classmethod
    def _call_type(cls, value: dict[str, Any], index: int) -> GpuCallTypeSpec:
        context = f"call_types[{index}]"
        cls._FIELDS.require_keys(value, frozenset({"name", "stage", "c"}), context)
        return GpuCallTypeSpec(
            cls._identifier(value, "name", context),
            cls._choice(value, "stage", context, cls._STAGES | {""}),
            cls._nonempty(value, "c", context),
        )

    @classmethod
    def _format(
        cls, value: dict[str, Any], index: int, scalars: tuple[GpuScalarSpec, ...]
    ) -> GpuFormatSpec:
        context = f"formats[{index}]"
        cls._FIELDS.require_keys(
            value,
            frozenset({"name", "value", "sample", "wgsl", "msl", "spirv"}),
            context,
        )
        sample = cls._choice(value, "sample", context, frozenset({"f32", "i32", "u32"}))
        return GpuFormatSpec(
            cls._identifier(value, "name", context),
            cls._positive(value, "value", context),
            sample,
            cls._nonempty(value, "wgsl", context),
            cls._nonempty(value, "msl", context),
            cls._nonempty(value, "spirv", context),
        )

    @classmethod
    def _function(
        cls, value: dict[str, Any], index: int, known: frozenset[str]
    ) -> GpuFunctionSpec:
        context = f"functions[{index}]"
        keys = frozenset({"name", "signatures", "stage", "op", *cls._BACKENDS})
        cls._FIELDS.require_keys(value, keys, context)
        signatures = []
        for text in cls._strings(value, "signatures", context):
            match = cls._SIGNATURE.fullmatch(text)
            if match is None:
                raise GpuManifestError(f"{context}: malformed signature {text!r}")
            params = tuple(
                part.strip()
                for part in match.group("params").split(",")
                if part.strip()
            )
            for type_name in (match.group("returns"), *params):
                if type_name not in known and type_name not in cls._TYPE_CLASSES:
                    raise GpuManifestError(
                        f"{context}: signature {text!r} names an unknown type {type_name}"
                    )
            returns = match.group("returns")
            if returns in cls._TYPE_CLASSES and returns not in params:
                raise GpuManifestError(
                    f"{context}: signature {text!r} returns a class no parameter binds"
                )
            signatures.append(GpuSignatureSpec(returns, params))
        if not signatures:
            raise GpuManifestError(f"{context}.signatures must not be empty")
        return GpuFunctionSpec(
            name=cls._identifier(value, "name", context),
            signatures=tuple(signatures),
            stage=cls._choice(value, "stage", context, cls._STAGES | {""}),
            op=cls._choice(value, "op", context, cls._FUNCTION_OPS),
            **{
                backend: cls._spelling(value, backend, context)
                for backend in cls._BACKENDS
            },
        )

    @classmethod
    def _spelling(
        cls, table: dict[str, Any], key: str, context: str
    ) -> tuple[tuple[str, str], ...]:
        value = table[key]
        if isinstance(value, str):
            return (("default", value),)
        if not isinstance(value, dict) or "default" not in value:
            raise GpuManifestError(
                f"{context}.{key} must be a string or a table with a default"
            )
        pairs = []
        for operand_class, text in value.items():
            if operand_class not in cls._OPERAND_CLASSES or not isinstance(text, str):
                raise GpuManifestError(
                    f"{context}.{key}.{operand_class} is not an operand class spelling"
                )
            pairs.append((operand_class, text))
        return tuple(sorted(pairs, key=lambda pair: (pair[0] != "default", pair[0])))

    @classmethod
    def _members(
        cls, table: dict[str, Any], context: str, known: frozenset[str]
    ) -> tuple[tuple[str, str], ...]:
        raw = table["members"]
        if not isinstance(raw, list) or not all(
            isinstance(member, dict) for member in raw
        ):
            raise GpuManifestError(f"{context}.members must be an array of tables")
        members = []
        for number, member in enumerate(raw):
            member_context = f"{context}.members[{number}]"
            cls._FIELDS.require_keys(
                member, frozenset({"name", "type"}), member_context
            )
            type_name = cls._nonempty(member, "type", member_context)
            if type_name not in known:
                raise GpuManifestError(
                    f"{member_context} names an unknown type: {type_name}"
                )
            members.append((cls._identifier(member, "name", member_context), type_name))
        return tuple(members)

    @classmethod
    def _steps(cls, table: dict[str, Any], key: str) -> tuple[str, ...]:
        steps = cls._strings(table, key, "bfloat16")
        if (
            not steps
            or not all(cls._STEP.fullmatch(step) for step in steps)
            or not steps[-1].startswith("result = ")
        ):
            raise GpuManifestError(
                f"bfloat16.{key} must be 'name = operation operands' steps ending in result"
            )
        return steps

    @classmethod
    def _stages(cls, table: dict[str, Any], context: str) -> tuple[str, ...]:
        stages = cls._strings(table, "stages", context)
        if any(stage not in cls._STAGES for stage in stages):
            raise GpuManifestError(f"{context}.stages names an unknown stage")
        return stages

    @classmethod
    def _feature_mask(
        cls, table: dict[str, Any], key: str, context: str, feature_bits: dict[str, int]
    ) -> int:
        mask = 0
        for name in cls._strings(table, key, context):
            if name not in feature_bits:
                raise GpuManifestError(
                    f"{context}.{key} names an unknown feature: {name}"
                )
            mask |= 1 << feature_bits[name]
        return mask

    @classmethod
    def _strings(cls, table: dict[str, Any], key: str, context: str) -> tuple[str, ...]:
        value = table.get(key)
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item for item in value
        ):
            raise GpuManifestError(
                f"{context}.{key} must be an array of non-empty strings"
            )
        return tuple(value)

    @classmethod
    def _identifier(cls, table: dict[str, Any], key: str, context: str) -> str:
        value = table.get(key)
        if not isinstance(value, str) or not cls._IDENTIFIER.fullmatch(value):
            raise GpuManifestError(f"{context}.{key} must be an identifier")
        return value

    @classmethod
    def _nonempty(cls, table: dict[str, Any], key: str, context: str) -> str:
        value = table.get(key)
        if not isinstance(value, str) or not value:
            raise GpuManifestError(f"{context}.{key} must be a non-empty string")
        return value

    @classmethod
    def _positive(cls, table: dict[str, Any], key: str, context: str) -> int:
        value = cls._FIELDS.integer(table, key, context)
        if value <= 0:
            raise GpuManifestError(f"{context}.{key} must be positive")
        return value

    @classmethod
    def _choice(
        cls, table: dict[str, Any], key: str, context: str, choices: frozenset[str]
    ) -> str:
        value = table.get(key)
        if not isinstance(value, str) or value not in choices:
            raise GpuManifestError(
                f"{context}.{key} must be one of: {', '.join(sorted(choices))}"
            )
        return value

    @staticmethod
    def _unique(values: tuple[str, ...], what: str) -> None:
        duplicates = sorted({value for value in values if values.count(value) > 1})
        if duplicates:
            raise GpuManifestError(f"duplicate {what} names: {', '.join(duplicates)}")


class GpuCatalogGenerator:
    """Render the GPU specification as immutable data for each compiler."""

    _PYTHON_PATH = PurePosixPath("src/compiler/python/gpu/generated.py")
    _BTRC_PATH = PurePosixPath("src/compiler/btrc/generated/gpu/Tables.btrc")
    _C_PATH = PurePosixPath("src/runtime/core/btrc_gpu_backend_defaults.h")
    # The predefined macros that select each platform's row, tested in this
    # order: Android defines __linux__ too, and iOS defines __APPLE__.
    _C_PLATFORM_TESTS = (
        ("android", "defined(__ANDROID__)"),
        ("ios", "defined(__APPLE__) && defined(BTRC_GPU_TARGET_IOS)"),
        ("macos", "defined(__APPLE__)"),
        ("windows", "defined(_WIN32)"),
        ("linux", "defined(__linux__)"),
    )
    _C_BACKENDS: ClassVar[dict[str, str]] = {
        "metal": "METAL",
        "vulkan": "VULKAN",
        "cuda": "CUDA",
        "wgpu": "WEBGPU",
    }
    _BTRC_ROWS_PER_METHOD = 8

    def __init__(self, manifest: GpuManifest):
        self._manifest = manifest

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        return (
            GeneratedArtifact(self._PYTHON_PATH, self._render_python().encode("utf-8")),
            GeneratedArtifact(
                self._BTRC_PATH,
                GeneratedSourceStyle.format_btrc(self._render_btrc(), self._BTRC_PATH),
            ),
            GeneratedArtifact(self._C_PATH, self._render_c().encode("utf-8")),
        )

    def _render_c(self) -> str:
        """The default-backend table for the driver front, as strict C11."""

        rows = {row.platform: row for row in self._manifest.platform_backends}
        lines = [
            "/* Generated from src/language/gpu.toml by src/compiler/codegen/gpu.py.",
            " * Do not edit by hand.",
            " *",
            " * The backend the driver front opens on each platform when neither the",
            " * device descriptor nor BTRC_GPU_BACKEND names one. Include after",
            " * btrc_gpu_driver.h, which defines the BtrcGpuBackend values. iOS is told",
            " * apart from macOS by <TargetConditionals.h>. */",
            "#ifndef BTRC_GPU_BACKEND_DEFAULTS_H",
            "#define BTRC_GPU_BACKEND_DEFAULTS_H",
            "",
            "#if defined(__APPLE__)",
            "#include <TargetConditionals.h>",
            "#if TARGET_OS_IPHONE",
            "#define BTRC_GPU_TARGET_IOS 1",
            "#endif",
            "#endif",
            "",
        ]
        for row in self._manifest.platform_backends:
            lines.append(
                f"#define BTRC_GPU_DEFAULT_BACKEND_{row.platform.upper()} "
                f"BTRC_GPU_BACKEND_{self._C_BACKENDS[row.backend]}"
            )
        lines.append("")
        keyword = "#if"
        for platform, test in self._C_PLATFORM_TESTS:
            lines.append(f"{keyword} {test}")
            lines.append(
                f"#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_DEFAULT_BACKEND_{platform.upper()}"
            )
            lines.append(
                f'#define BTRC_GPU_DEFAULT_BACKEND_NAME "{rows[platform].backend}"'
            )
            keyword = "#elif"
        lines.extend(
            [
                "#else",
                "#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_BACKEND_AUTO",
                '#define BTRC_GPU_DEFAULT_BACKEND_NAME ""',
                "#endif",
                "",
                "#endif /* BTRC_GPU_BACKEND_DEFAULTS_H */",
                "",
            ]
        )
        return "\n".join(lines)

    def _render_python(self) -> str:
        manifest = self._manifest
        lines = [
            '"""Generated shared GPU language data. Do not edit by hand."""',
            "",
            "from typing import NamedTuple",
            "",
            "",
            "class GeneratedGpuTargetRow(NamedTuple):",
            "    name: str",
            "    format: int",
            "    backend: str",
            "    backend_value: int",
            "",
            "",
            "class GeneratedGpuPlatformBackendRow(NamedTuple):",
            "    platform: str",
            "    backend: str",
            "    target: str",
            "    runtime_targets: tuple[str, ...]",
            "",
            "",
            "class GeneratedGpuScalarRow(NamedTuple):",
            "    ir: str",
            "    names: tuple[str, ...]",
            "    c: str",
            "    size: int",
            "    align: int",
            "    features: int",
            "    storage_features: int",
            "    wgsl: str",
            "    msl: str",
            "    spirv: str",
            "    ptx: str",
            "",
            "",
            "class GeneratedGpuValueTypeRow(NamedTuple):",
            "    name: str",
            "    c: str",
            "    scalar: str",
            "    rows: int",
            "    columns: int",
            "    size: int",
            "    align: int",
            "    wgsl: str",
            "    msl: str",
            "",
            "",
            "class GeneratedGpuContextRow(NamedTuple):",
            "    name: str",
            "    stage: str",
            "    shape: str",
            "    workgroup: tuple[int, ...]",
            "    members: tuple[tuple[str, str], ...]",
            "",
            "",
            "class GeneratedGpuMethodRow(NamedTuple):",
            "    name: str",
            "    params: tuple[str, ...]",
            "    returns: str",
            "    stages: tuple[str, ...]",
            "",
            "",
            "class GeneratedGpuResourceRow(NamedTuple):",
            "    name: str",
            "    kind: str",
            "    access: str",
            "    stages: tuple[str, ...]",
            "    slots: int",
            "    dimension: int",
            "    argument: str",
            "    binds: str",
            "    handle: str",
            "    members: tuple[tuple[str, str], ...]",
            "    methods: tuple[GeneratedGpuMethodRow, ...]",
            "",
            "",
            "class GeneratedGpuCallTypeRow(NamedTuple):",
            "    name: str",
            "    stage: str",
            "    c: str",
            "",
            "",
            "class GeneratedGpuFormatRow(NamedTuple):",
            "    name: str",
            "    value: int",
            "    sample: str",
            "    wgsl: str",
            "    msl: str",
            "    spirv: str",
            "",
            "",
            "class GeneratedGpuSignatureRow(NamedTuple):",
            "    returns: str",
            "    params: tuple[str, ...]",
            "",
            "",
            "class GeneratedGpuFunctionRow(NamedTuple):",
            "    name: str",
            "    signatures: tuple[GeneratedGpuSignatureRow, ...]",
            "    stage: str",
            "    op: str",
            "    wgsl: tuple[tuple[str, str], ...]",
            "    msl: tuple[tuple[str, str], ...]",
            "    spirv: tuple[tuple[str, str], ...]",
            "    ptx: tuple[tuple[str, str], ...]",
            "",
            "",
            f"GPU_LIMITS: tuple[tuple[str, int], ...] = {manifest.limits!r}",
            "",
            f"GPU_FEATURE_ROWS: tuple[tuple[str, int], ...] = {manifest.features!r}",
            "",
            "GPU_TARGET_ROWS: tuple[GeneratedGpuTargetRow, ...] = (",
            *(
                f"    GeneratedGpuTargetRow({row.name!r}, {row.format}, {row.backend!r}, {row.backend_value}),"
                for row in manifest.targets
            ),
            ")",
            "",
            "GPU_PLATFORM_BACKEND_ROWS: tuple[GeneratedGpuPlatformBackendRow, ...] = (",
            *(
                f"    GeneratedGpuPlatformBackendRow({row.platform!r}, {row.backend!r}, {row.target!r}, "
                f"{row.runtime_targets!r}),"
                for row in manifest.platform_backends
            ),
            ")",
            "",
            f"GPU_SIGNED_WRAPPING_OPS: tuple[str, ...] = {manifest.signed_wrapping_ops!r}",
            "",
            f"GPU_SIGNED_WRAPPING: tuple[tuple[str, str], ...] = {manifest.signed_wrapping!r}",
            "",
            "GPU_SCALAR_ROWS: tuple[GeneratedGpuScalarRow, ...] = (",
        ]
        for scalar in manifest.scalars:
            lines.append(
                f"    GeneratedGpuScalarRow({scalar.ir!r}, {scalar.names!r}, {scalar.c!r}, {scalar.size}, "
                f"{scalar.align}, {scalar.features}, {scalar.storage_features}, {scalar.wgsl!r}, {scalar.msl!r}, "
                f"{scalar.spirv!r}, {scalar.ptx!r}),"
            )
        lines.extend(
            [")", "", "GPU_VALUE_TYPE_ROWS: tuple[GeneratedGpuValueTypeRow, ...] = ("]
        )
        for value in manifest.value_types:
            lines.append(
                f"    GeneratedGpuValueTypeRow({value.name!r}, {value.c!r}, {value.scalar!r}, {value.rows}, "
                f"{value.columns}, {value.size}, {value.align}, {value.wgsl!r}, {value.msl!r}),"
            )
        lines.extend(
            [")", "", "GPU_CONTEXT_ROWS: tuple[GeneratedGpuContextRow, ...] = ("]
        )
        for context in manifest.context_types:
            lines.append(
                f"    GeneratedGpuContextRow({context.name!r}, {context.stage!r}, {context.shape!r}, "
                f"{context.workgroup!r}, {context.members!r}),"
            )
        lines.extend(
            [")", "", "GPU_RESOURCE_ROWS: tuple[GeneratedGpuResourceRow, ...] = ("]
        )
        for resource in manifest.resource_types:
            lines.extend(
                [
                    "    GeneratedGpuResourceRow(",
                    f"        {resource.name!r},",
                    f"        {resource.kind!r},",
                    f"        {resource.access!r},",
                    f"        {resource.stages!r},",
                    f"        {resource.slots},",
                    f"        {resource.dimension},",
                    f"        {resource.argument!r},",
                    f"        {resource.binds!r},",
                    f"        {resource.handle!r},",
                    f"        {resource.members!r},",
                    "        (",
                ]
            )
            for method in resource.methods:
                lines.append(
                    f"            GeneratedGpuMethodRow({method.name!r}, {method.params!r}, {method.returns!r}, "
                    f"{method.stages!r}),"
                )
            lines.extend(["        ),", "    ),"])
        lines.extend(
            [")", "", "GPU_CALL_TYPE_ROWS: tuple[GeneratedGpuCallTypeRow, ...] = ("]
        )
        for call_type in manifest.call_types:
            lines.append(
                f"    GeneratedGpuCallTypeRow({call_type.name!r}, {call_type.stage!r}, {call_type.c!r}),"
            )
        lines.extend(
            [
                ")",
                "",
                f"GPU_TYPED_CALL_NAMES: tuple[tuple[str, str], ...] = {manifest.typed_calls!r}",
                "",
            ]
        )
        lines.append("GPU_FORMAT_ROWS: tuple[GeneratedGpuFormatRow, ...] = (")
        for spec in manifest.formats:
            lines.append(
                f"    GeneratedGpuFormatRow({spec.name!r}, {spec.value}, {spec.sample!r}, {spec.wgsl!r}, "
                f"{spec.msl!r}, {spec.spirv!r}),"
            )
        lines.extend(
            [")", "", "GPU_FUNCTION_ROWS: tuple[GeneratedGpuFunctionRow, ...] = ("]
        )
        for function in manifest.functions:
            lines.extend(
                [
                    "    GeneratedGpuFunctionRow(",
                    f"        {function.name!r},",
                    "        (",
                ]
            )
            for signature in function.signatures:
                lines.append(
                    f"            GeneratedGpuSignatureRow({signature.returns!r}, {signature.params!r}),"
                )
            lines.extend(
                [
                    "        ),",
                    f"        {function.stage!r},",
                    f"        {function.op!r},",
                    f"        {function.wgsl!r},",
                    f"        {function.msl!r},",
                    f"        {function.spirv!r},",
                    f"        {function.ptx!r},",
                    "    ),",
                ]
            )
        lines.extend([")", ""])
        GeneratedSourceStyle.append_python_tuple(
            lines, "GPU_BFLOAT16_TO_FLOAT", manifest.bfloat16_to_float
        )
        GeneratedSourceStyle.append_python_tuple(
            lines, "GPU_BFLOAT16_FROM_FLOAT", manifest.bfloat16_from_float
        )
        GeneratedSourceStyle.append_python_tuple(
            lines, "GPU_RESERVED_WORDS", manifest.reserved_words
        )
        return "\n".join(lines)

    def _render_btrc(self) -> str:
        manifest = self._manifest
        text = GeneratedSourceStyle.btrc_string
        lines = [
            "/* Generated shared GPU language data. Do not edit by hand. */",
            "",
            "import Library.Core.Collections.Vector;",
            "",
        ]
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuTargetRow",
                (
                    ("string", "name"),
                    ("int", "format"),
                    ("string", "backend"),
                    ("int", "backendValue"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuPlatformBackendRow",
                (
                    ("string", "platform"),
                    ("string", "backend"),
                    ("string", "target"),
                    ("Vector<string>", "runtimeTargets"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuScalarRow",
                (
                    ("string", "ir"),
                    ("Vector<string>", "names"),
                    ("string", "c"),
                    ("int", "size"),
                    ("int", "align"),
                    ("int", "features"),
                    ("int", "storageFeatures"),
                    ("string", "wgsl"),
                    ("string", "msl"),
                    ("string", "spirv"),
                    ("string", "ptx"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuValueTypeRow",
                (
                    ("string", "name"),
                    ("string", "c"),
                    ("string", "scalar"),
                    ("int", "rows"),
                    ("int", "columns"),
                    ("int", "size"),
                    ("int", "align"),
                    ("string", "wgsl"),
                    ("string", "msl"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuContextRow",
                (
                    ("string", "name"),
                    ("string", "stage"),
                    ("string", "shape"),
                    ("Vector<int>", "workgroup"),
                    ("Vector<string>", "memberNames"),
                    ("Vector<string>", "memberTypes"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuMethodRow",
                (
                    ("string", "name"),
                    ("Vector<string>", "params"),
                    ("string", "returns"),
                    ("Vector<string>", "stages"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuResourceRow",
                (
                    ("string", "name"),
                    ("string", "kind"),
                    ("string", "access"),
                    ("Vector<string>", "stages"),
                    ("int", "slots"),
                    ("int", "dimension"),
                    ("string", "argument"),
                    ("string", "binds"),
                    ("string", "handle"),
                    ("Vector<string>", "memberNames"),
                    ("Vector<string>", "memberTypes"),
                    ("Vector<GeneratedGpuMethodRow>", "methods"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuCallTypeRow",
                (("string", "name"), ("string", "stage"), ("string", "c")),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuFormatRow",
                (
                    ("string", "name"),
                    ("int", "value"),
                    ("string", "sample"),
                    ("string", "wgsl"),
                    ("string", "msl"),
                    ("string", "spirv"),
                ),
            )
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuSignatureRow",
                (("string", "returns"), ("Vector<string>", "params")),
            )
        )
        lines.extend(
            [
                "/* Each backend column alternates an operand class and its spelling,",
                ' * starting with "default". */',
            ]
        )
        lines.extend(
            self._btrc_row_class(
                "GeneratedGpuFunctionRow",
                (
                    ("string", "name"),
                    ("Vector<GeneratedGpuSignatureRow>", "signatures"),
                    ("string", "stage"),
                    ("string", "op"),
                    ("Vector<string>", "wgsl"),
                    ("Vector<string>", "msl"),
                    ("Vector<string>", "spirv"),
                    ("Vector<string>", "ptx"),
                ),
            )
        )
        lines.extend(
            [
                "class GeneratedGpuData {",
                "    public Vector<string> limitNames;",
                "    public Vector<int> limitValues;",
                "    public Vector<string> featureNames;",
                "    public Vector<GeneratedGpuTargetRow> targets;",
                "    public Vector<GeneratedGpuPlatformBackendRow> platformBackends;",
                "    /* The operations of [signed_wrapping], then alternating backend and rule. */",
                "    public Vector<string> signedWrappingOps;",
                "    public Vector<string> signedWrapping;",
                "    public Vector<GeneratedGpuScalarRow> scalars;",
                "    public Vector<GeneratedGpuValueTypeRow> valueTypes;",
                "    public Vector<GeneratedGpuContextRow> contextTypes;",
                "    public Vector<GeneratedGpuResourceRow> resourceTypes;",
                "    public Vector<GeneratedGpuCallTypeRow> callTypes;",
                "    public string renderPipeline;",
                "    public string erasedBuffer;",
                "    public string erasedBufferHandle;",
                "    public Vector<GeneratedGpuFormatRow> formats;",
                "    public Vector<GeneratedGpuFunctionRow> functions;",
                "    public Vector<string> bfloat16ToFloat;",
                "    public Vector<string> bfloat16FromFloat;",
                "    public Vector<string> reservedWords;",
                "",
                "    public GeneratedGpuData() {",
                f"        self.limitNames = {self._btrc_strings(tuple(name for name, _ in manifest.limits))};",
                f"        self.limitValues = {self._btrc_ints(tuple(value for _, value in manifest.limits))};",
                f"        self.featureNames = {self._btrc_strings(tuple(name for name, _ in manifest.features))};",
                "        self.targets = [];",
                *(
                    "        self.targets.push(GeneratedGpuTargetRow("
                    f"{text(row.name)}, {row.format}, {text(row.backend)}, {row.backend_value}));"
                    for row in manifest.targets
                ),
                "        self.platformBackends = [];",
                *(
                    "        self.platformBackends.push(GeneratedGpuPlatformBackendRow("
                    f"{text(row.platform)}, {text(row.backend)}, {text(row.target)}, "
                    f"{self._btrc_strings(row.runtime_targets)}));"
                    for row in manifest.platform_backends
                ),
                f"        self.signedWrappingOps = {self._btrc_strings(manifest.signed_wrapping_ops)};",
                f"        self.signedWrapping = {self._btrc_pairs(manifest.signed_wrapping)};",
                "        self.scalars = [];",
            ]
        )
        for scalar in manifest.scalars:
            lines.append(
                "        self.scalars.push(GeneratedGpuScalarRow("
                f"{text(scalar.ir)}, {self._btrc_strings(scalar.names)}, {text(scalar.c)}, {scalar.size}, "
                f"{scalar.align}, {scalar.features}, {scalar.storage_features}, {text(scalar.wgsl)}, "
                f"{text(scalar.msl)}, {text(scalar.spirv)}, {text(scalar.ptx)}));"
            )
        lines.append("        self.valueTypes = [];")
        for value in manifest.value_types:
            lines.append(
                "        self.valueTypes.push(GeneratedGpuValueTypeRow("
                f"{text(value.name)}, {text(value.c)}, {text(value.scalar)}, {value.rows}, {value.columns}, "
                f"{value.size}, {value.align}, {text(value.wgsl)}, {text(value.msl)}));"
            )
        lines.append("        self.contextTypes = [];")
        for context in manifest.context_types:
            lines.append(
                "        self.contextTypes.push(GeneratedGpuContextRow("
                f"{text(context.name)}, {text(context.stage)}, {text(context.shape)}, "
                f"{self._btrc_ints(context.workgroup)}, "
                f"{self._btrc_strings(tuple(name for name, _ in context.members))}, "
                f"{self._btrc_strings(tuple(type_name for _, type_name in context.members))}));"
            )
        lines.extend(
            [
                "        self.resourceTypes = [];",
                "        self.pushResources();",
                "        self.callTypes = [];",
            ]
        )
        for call_type in manifest.call_types:
            lines.append(
                "        self.callTypes.push(GeneratedGpuCallTypeRow("
                f"{text(call_type.name)}, {text(call_type.stage)}, {text(call_type.c)}));"
            )
        typed_calls = dict(manifest.typed_calls)
        lines.extend(
            [
                f"        self.renderPipeline = {text(typed_calls['render_pipeline'])};",
                f"        self.erasedBuffer = {text(typed_calls['erased_buffer'])};",
                f"        self.erasedBufferHandle = {text(typed_calls['erased_buffer_handle'])};",
                "        self.formats = [];",
            ]
        )
        for spec in manifest.formats:
            lines.append(
                "        self.formats.push(GeneratedGpuFormatRow("
                f"{text(spec.name)}, {spec.value}, {text(spec.sample)}, {text(spec.wgsl)}, {text(spec.msl)}, "
                f"{text(spec.spirv)}));"
            )
        lines.append("        self.functions = [];")
        # One constructor holding every row compiles into a single large C
        # function; the rows are spread across methods, in order, as the
        # runtime catalog's are.
        blocks = [
            self._btrc_function_block(function) for function in manifest.functions
        ]
        methods: list[str] = []
        for start in range(0, len(blocks), self._BTRC_ROWS_PER_METHOD):
            name = f"pushFunctions{start // self._BTRC_ROWS_PER_METHOD}"
            lines.append(f"        self.{name}();")
            methods.append(f"    private void {name}() {{")
            for block in blocks[start : start + self._BTRC_ROWS_PER_METHOD]:
                methods.extend(block)
            methods.extend(["    }", ""])
        lines.extend(
            [
                f"        self.bfloat16ToFloat = {self._btrc_strings(manifest.bfloat16_to_float)};",
                f"        self.bfloat16FromFloat = {self._btrc_strings(manifest.bfloat16_from_float)};",
                "        self.reservedWords = [];",
                "        self.pushReservedWords();",
                "    }",
                "",
                "    private void pushResources() {",
            ]
        )
        for resource in manifest.resource_types:
            lines.append("        {")
            lines.append("            Vector<GeneratedGpuMethodRow> methods = [];")
            for method in resource.methods:
                lines.append(
                    "            methods.push(GeneratedGpuMethodRow("
                    f"{text(method.name)}, {self._btrc_strings(method.params)}, {text(method.returns)}, "
                    f"{self._btrc_strings(method.stages)}));"
                )
            lines.append(
                "            self.resourceTypes.push(GeneratedGpuResourceRow("
                f"{text(resource.name)}, {text(resource.kind)}, {text(resource.access)}, "
                f"{self._btrc_strings(resource.stages)}, {resource.slots}, {resource.dimension}, "
                f"{text(resource.argument)}, {text(resource.binds)}, {text(resource.handle)}, "
                f"{self._btrc_strings(tuple(name for name, _ in resource.members))}, "
                f"{self._btrc_strings(tuple(type_name for _, type_name in resource.members))}, methods));"
            )
            lines.append("        }")
        lines.extend(["    }", ""])
        lines.extend(methods)
        lines.append("    private void pushReservedWords() {")
        words = manifest.reserved_words
        for start in range(0, len(words), 8):
            for word in words[start : start + 8]:
                lines.append(f"        self.reservedWords.push({text(word)});")
        lines.extend(["    }", "}", ""])
        return "\n".join(lines)

    def _btrc_function_block(self, function: GpuFunctionSpec) -> list[str]:
        text = GeneratedSourceStyle.btrc_string
        block = [
            "        {",
            "            Vector<GeneratedGpuSignatureRow> signatures = [];",
        ]
        for signature in function.signatures:
            block.append(
                "            signatures.push(GeneratedGpuSignatureRow("
                f"{text(signature.returns)}, {self._btrc_strings(signature.params)}));"
            )
        block.append(
            "            self.functions.push(GeneratedGpuFunctionRow("
            f"{text(function.name)}, signatures, {text(function.stage)}, {text(function.op)}, "
            f"{self._btrc_pairs(function.wgsl)}, {self._btrc_pairs(function.msl)}, "
            f"{self._btrc_pairs(function.spirv)}, {self._btrc_pairs(function.ptx)}));"
        )
        block.append("        }")
        return block

    @staticmethod
    def _btrc_row_class(name: str, fields: tuple[tuple[str, str], ...]) -> list[str]:
        lines = [f"class {name} {{"]
        lines.extend(
            f"    public {field_type} {field_name};"
            for field_type, field_name in fields
        )
        lines.append("")
        parameters = ", ".join(
            f"{field_type} {field_name}" for field_type, field_name in fields
        )
        lines.append(f"    public {name}({parameters}) {{")
        lines.extend(
            f"        self.{field_name} = {field_name};" for _, field_name in fields
        )
        lines.extend(["    }", "}", ""])
        return lines

    @staticmethod
    def _btrc_strings(values: tuple[str, ...]) -> str:
        return (
            "["
            + ", ".join(GeneratedSourceStyle.btrc_string(value) for value in values)
            + "]"
        )

    @staticmethod
    def _btrc_ints(values: tuple[int, ...]) -> str:
        return "[" + ", ".join(str(value) for value in values) + "]"

    @classmethod
    def _btrc_pairs(cls, pairs: tuple[tuple[str, str], ...]) -> str:
        return cls._btrc_strings(tuple(item for pair in pairs for item in pair))
