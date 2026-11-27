"""Shared C-runtime manifest, source marker, and catalog generation."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from . import GeneratedArtifact, GeneratedSourceStyle
from .intrinsic_effects import IntrinsicEffectManifest
from .manifest_fields import ManifestFields


class RuntimeManifestError(ValueError):
    """The shared runtime manifest or one of its source assets is invalid."""


@dataclass(frozen=True, slots=True)
class RuntimeSourceSection:
    """One byte-preserved helper body extracted from a cohesive C asset."""

    name: str
    source: str


class RuntimeSourceMarker:
    """Parse the version-one runtime-helper section format."""

    _BEGIN = "/* btrc-runtime-helper:begin "
    _END = "/* btrc-runtime-helper:end "
    _COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*(?:\n|$)", re.DOTALL)
    _IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

    def parse(self, asset: Path) -> tuple[RuntimeSourceSection, ...]:
        data = asset.read_bytes()
        if b"\x00" in data or b"\r" in data:
            raise RuntimeManifestError(f"runtime asset must be NUL-free UTF-8 with LF endings: {asset}")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise RuntimeManifestError(f"runtime asset is not UTF-8: {asset}") from error

        sections: list[RuntimeSourceSection] = []
        cursor = 0
        while True:
            begin = text.find(self._BEGIN, cursor)
            if begin < 0:
                self._validate_outside(text[cursor:], asset)
                break
            self._validate_outside(text[cursor:begin], asset)
            begin_line_end = text.find("\n", begin)
            if begin_line_end < 0:
                raise RuntimeManifestError(f"unterminated begin marker in {asset}")
            begin_line = text[begin:begin_line_end]
            if not begin_line.endswith(" */"):
                raise RuntimeManifestError(f"malformed begin marker in {asset}: {begin_line!r}")
            name = begin_line[len(self._BEGIN) : -3]
            if not self._IDENTIFIER.fullmatch(name):
                raise RuntimeManifestError(f"invalid helper marker name in {asset}: {name!r}")

            payload_start = begin_line_end + 1
            end_marker = f"{self._END}{name} */"
            end = text.find(end_marker, payload_start)
            if end < 0:
                raise RuntimeManifestError(f"missing end marker for {name} in {asset}")
            nested = text.find(self._BEGIN, payload_start, end)
            if nested >= 0:
                raise RuntimeManifestError(f"nested helper marker before {name} ends in {asset}")
            delimited_payload = text[payload_start:end]
            if not delimited_payload.endswith("\n"):
                raise RuntimeManifestError(f"helper {name} lacks its separator LF in {asset}")
            sections.append(RuntimeSourceSection(name=name, source=delimited_payload[:-1]))

            marker_end = end + len(end_marker)
            if marker_end < len(text) and text[marker_end] != "\n":
                raise RuntimeManifestError(f"end marker for {name} is not line-delimited in {asset}")
            cursor = marker_end + (1 if marker_end < len(text) else 0)

        names = [section.name for section in sections]
        if len(names) != len(set(names)):
            raise RuntimeManifestError(f"duplicate helper marker in {asset}")
        return tuple(sections)

    def _validate_outside(self, text: str, asset: Path) -> None:
        if self._COMMENT.sub("", text).strip():
            raise RuntimeManifestError(f"C behavior outside helper sections in {asset}")


@dataclass(frozen=True, slots=True)
class RuntimeCallFeatureSpec:
    prefix: str
    macro: str


@dataclass(frozen=True, slots=True)
class RuntimeHeaderFeatureSpec:
    header: str
    macro: str


@dataclass(frozen=True, slots=True)
class FreestandingRuntimeSpec:
    header: str
    header_source: str
    calls: tuple[str, ...]
    objects: tuple[str, ...]
    types: tuple[str, ...]
    literals: tuple[str, ...]
    call_features: tuple[RuntimeCallFeatureSpec, ...]
    header_features: tuple[RuntimeHeaderFeatureSpec, ...]


@dataclass(frozen=True, slots=True)
class RuntimeHelperSpec:
    name: str
    category: str
    asset: str
    source: str
    dependencies: tuple[str, ...]
    headers: tuple[str, ...]
    provided_types: tuple[str, ...]
    provided_objects: tuple[str, ...]
    source_visible: bool
    python_order: int | None
    btrc_order: int | None
    realtime_effect: str
    # None when the row does not spell the key: the helper reaches no raise.
    # An empty tuple reaches one and contains it.
    error_effect: tuple[str, ...] | None = None

    def order_for(self, catalog: str) -> int | None:
        if catalog == "python":
            return self.python_order
        if catalog == "btrc":
            return self.btrc_order
        raise RuntimeManifestError(f"unknown runtime catalog: {catalog}")


@dataclass(frozen=True, slots=True)
class RuntimeObjectLibrariesSpec:
    """The system libraries one external object needs on some operating systems."""

    operating_systems: tuple[str, ...]
    names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RuntimeExternalObjectSpec:
    """A runtime C source compiled as its own translation unit and linked whole.

    Its declarations asset holds SDK-free helper sections that emitted units
    paste; a unit that retains any of them selects this object
    (docs/design/windows-os-services.md, "Selection unit"). The compilers never
    read this row: the build drivers do, through ``RuntimeObjects``.
    """

    source: str
    declarations: str
    helpers: tuple[str, ...]
    libraries: tuple[RuntimeObjectLibrariesSpec, ...]
    dependencies: tuple[str, ...] = ()

    def libraries_for(self, operating_system: str) -> tuple[str, ...]:
        return tuple(
            name
            for libraries in self.libraries
            if operating_system in libraries.operating_systems
            for name in libraries.names
        )


@dataclass(frozen=True, slots=True)
class RuntimeManifest:
    """Validated authoritative runtime specification and extracted payloads."""

    _FIELDS = ManifestFields(RuntimeManifestError)

    schema_version: int
    marker_version: int
    freestanding: FreestandingRuntimeSpec
    helpers: tuple[RuntimeHelperSpec, ...]
    external_objects: tuple[RuntimeExternalObjectSpec, ...] = ()

    _ROOT_KEYS = frozenset(
        {
            "schema_version",
            "marker_version",
            "freestanding_header",
            "freestanding",
            "runtime_call_features",
            "header_features",
            "helpers",
            "external_objects",
        }
    )
    _EXTERNAL_OBJECT_KEYS = frozenset({"source", "declarations", "libraries", "dependencies"})
    _OBJECT_LIBRARY_KEYS = frozenset({"os", "names"})
    _OPERATING_SYSTEMS = frozenset({"android", "ios", "linux", "macos", "windows"})
    # Declaration assets: their sections are pasted like helpers, but they only
    # declare what one external object defines.
    _DECLARATION_ASSETS = ("windows_os.h", "windows_daemon_image.h")
    _FREESTANDING_KEYS = frozenset({"calls", "objects", "types", "literals"})
    _CALL_FEATURE_KEYS = frozenset({"prefix", "macro"})
    _HEADER_FEATURE_KEYS = frozenset({"header", "macro"})
    _HELPER_KEYS = frozenset(
        {
            "name",
            "category",
            "asset",
            "dependencies",
            "headers",
            "provided_types",
            "provided_objects",
            "source_visible",
            "realtime_effect",
            "error_effect",
            "order",
        }
    )
    _OPTIONAL_HELPER_KEYS = frozenset({"provided_types", "provided_objects", "realtime_effect", "error_effect"})
    # What a helper can do to the calling thread's pending error
    # (docs/design/error-return-exceptions.md, section 2.2). "raise": it can
    # return with the flag set, so a call to it is followed by a guard.
    _ERROR_EFFECTS = frozenset({"raise"})
    _ERROR_RAISE = "__btrc_error_raise"
    _ARC_DRAIN = "__btrc_arc_drain"
    # The macro one runtime tests while it serves both exception lowerings, and
    # the row whose section gives it its default.
    _ERROR_SWITCH = "BTRC_ERROR_RETURN"
    _THREAD_RECORD = "__btrc_tls_state"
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
    _CATALOGS = ("python", "btrc")
    _ASSETS = (
        "core.c",
        "cycles.c",
        "mutex.c",
        "process.c",
        "strings.c",
        "threads.c",
        "trycatch.c",
        "errors.c",
        "gpu.c",
        "windows_os.h",
        "windows_daemon_image.h",
    )
    _IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
    # A function definition: a parameter list followed by a body.
    _DEFINITION = re.compile(r"\)\s*\{")
    _C_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    _C_NON_CODE = re.compile(
        r"/\*.*?\*/|//(?:\\\n|[^\n])*(?:\n|$)|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'",
        re.DOTALL,
    )

    @classmethod
    def load(cls, manifest_path: Path) -> RuntimeManifest:
        try:
            manifest_data = manifest_path.read_bytes()
            if b"\x00" in manifest_data or b"\r" in manifest_data:
                raise RuntimeManifestError(f"runtime manifest must be NUL-free UTF-8 with LF endings: {manifest_path}")
            document = tomllib.loads(manifest_data.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise RuntimeManifestError(f"cannot read runtime manifest {manifest_path}: {error}") from error
        cls._FIELDS.require_keys(document, cls._ROOT_KEYS, "runtime manifest")
        schema_version = cls._FIELDS.integer(document, "schema_version", "runtime manifest")
        marker_version = cls._FIELDS.integer(document, "marker_version", "runtime manifest")
        if schema_version != 3 or marker_version != 1:
            raise RuntimeManifestError(
                f"unsupported runtime manifest versions: schema={schema_version}, marker={marker_version}"
            )

        asset_root = manifest_path.parent
        freestanding_table = cls._FIELDS.table(document, "freestanding", "runtime manifest")
        cls._FIELDS.require_keys(freestanding_table, cls._FREESTANDING_KEYS, "freestanding")
        header = cls._FIELDS.string(document, "freestanding_header", "runtime manifest")
        if Path(header).name != header or not header.endswith(".h"):
            raise RuntimeManifestError(f"invalid freestanding header path: {header!r}")
        header_path = asset_root / header
        try:
            header_data = header_path.read_bytes()
            if b"\x00" in header_data or b"\r" in header_data:
                raise RuntimeManifestError(f"freestanding header must be NUL-free UTF-8 with LF endings: {header_path}")
            header_source = header_data.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise RuntimeManifestError(f"cannot read freestanding header {header_path}: {error}") from error

        call_features = cls._call_features(document.get("runtime_call_features", []))
        header_features = cls._header_features(document.get("header_features", []))
        freestanding = FreestandingRuntimeSpec(
            header=header,
            header_source=header_source,
            calls=cls._string_tuple(freestanding_table, "calls", "freestanding"),
            objects=cls._string_tuple(freestanding_table, "objects", "freestanding"),
            types=cls._string_tuple(freestanding_table, "types", "freestanding"),
            literals=cls._string_tuple(freestanding_table, "literals", "freestanding"),
            call_features=call_features,
            header_features=header_features,
        )

        helper_tables = document.get("helpers")
        if not isinstance(helper_tables, list) or not helper_tables:
            raise RuntimeManifestError("runtime manifest helpers must be a non-empty array of tables")
        marker = RuntimeSourceMarker()
        sections_by_asset: dict[str, tuple[RuntimeSourceSection, ...]] = {}
        sources: dict[str, tuple[str, str]] = {}
        for asset_name in cls._ASSETS:
            asset_path = cls._resolve_asset_path(asset_root, asset_name)
            if not asset_path.is_file():
                raise RuntimeManifestError(f"missing runtime asset: {asset_path}")
            sections = marker.parse(asset_path)
            sections_by_asset[asset_name] = sections
            for section in sections:
                if section.name in sources:
                    previous_asset = sources[section.name][0]
                    raise RuntimeManifestError(
                        f"helper {section.name} appears in both {previous_asset} and {asset_name}"
                    )
                sources[section.name] = (asset_name, section.source)

        helpers: list[RuntimeHelperSpec] = []
        expected_asset_order: dict[str, list[str]] = {asset: [] for asset in cls._ASSETS}
        for index, raw_helper in enumerate(helper_tables):
            context = f"helpers[{index}]"
            if not isinstance(raw_helper, dict):
                raise RuntimeManifestError(f"{context} must be a table")
            cls._FIELDS.require_keys(
                raw_helper,
                cls._HELPER_KEYS,
                context,
                required=cls._HELPER_KEYS - cls._OPTIONAL_HELPER_KEYS,
            )
            name = cls._FIELDS.string(raw_helper, "name", context)
            category = cls._FIELDS.string(raw_helper, "category", context)
            asset = cls._FIELDS.string(raw_helper, "asset", context)
            if not cls._IDENTIFIER.fullmatch(name):
                raise RuntimeManifestError(f"{context}.name is not a C identifier: {name!r}")
            if not cls._IDENTIFIER.fullmatch(category):
                raise RuntimeManifestError(f"{context}.category is not an identifier: {category!r}")
            if asset not in cls._ASSETS:
                raise RuntimeManifestError(f"{context}.asset is not a supported runtime asset: {asset!r}")
            source_entry = sources.get(name)
            if source_entry is None:
                raise RuntimeManifestError(f"missing source marker for helper {name}")
            if source_entry[0] != asset:
                raise RuntimeManifestError(
                    f"helper {name} declares asset {asset}, but its marker is in {source_entry[0]}"
                )
            order = cls._FIELDS.table(raw_helper, "order", context)
            cls._FIELDS.require_keys(order, frozenset(cls._CATALOGS), f"{context}.order", required=frozenset())
            if not order:
                raise RuntimeManifestError(f"{context}.order must name at least one compiler catalog")
            python_order = cls._optional_order(order, "python", context)
            btrc_order = cls._optional_order(order, "btrc", context)
            source_visible = raw_helper.get("source_visible")
            if type(source_visible) is not bool:
                raise RuntimeManifestError(f"{context}.source_visible must be a boolean")
            realtime_effect = raw_helper.get("realtime_effect", "unknown")
            if not isinstance(realtime_effect, str) or realtime_effect not in cls._REALTIME_EFFECTS:
                raise RuntimeManifestError(f"{context}.realtime_effect is invalid")
            error_effect = None
            if "error_effect" in raw_helper:
                error_effect = cls._string_tuple(raw_helper, "error_effect", context)
                unknown_effects = sorted(set(error_effect) - cls._ERROR_EFFECTS)
                if unknown_effects:
                    raise RuntimeManifestError(f"{context}.error_effect is invalid: {', '.join(unknown_effects)}")
            dependencies = cls._string_tuple(raw_helper, "dependencies", context)
            headers = cls._string_tuple(raw_helper, "headers", context)
            provided_types = cls._provided_identifiers(
                raw_helper,
                "provided_types",
                source_entry[1],
                context,
            )
            provided_objects = cls._provided_identifiers(
                raw_helper,
                "provided_objects",
                source_entry[1],
                context,
            )
            helpers.append(
                RuntimeHelperSpec(
                    name=name,
                    category=category,
                    asset=asset,
                    source=source_entry[1],
                    dependencies=dependencies,
                    headers=headers,
                    provided_types=provided_types,
                    provided_objects=provided_objects,
                    source_visible=source_visible,
                    python_order=python_order,
                    btrc_order=btrc_order,
                    realtime_effect=realtime_effect,
                    error_effect=error_effect,
                )
            )
            expected_asset_order[asset].append(name)

        manifest = cls(
            schema_version=schema_version,
            marker_version=marker_version,
            freestanding=freestanding,
            helpers=tuple(helpers),
            external_objects=cls._external_objects(document.get("external_objects", []), asset_root, helpers),
        )
        manifest._validate(sections_by_asset, expected_asset_order)
        return manifest

    @staticmethod
    def _resolve_asset_path(asset_root: Path, asset_name: str) -> Path:
        direct = asset_root / asset_name
        if direct.is_file():
            return direct
        if asset_root.name == "core":
            win32 = asset_root.parent / "windows-win32" / asset_name
            if win32.is_file():
                return win32
        return direct

    @classmethod
    def _external_objects(
        cls, value: Any, asset_root: Path, helpers: list[RuntimeHelperSpec]
    ) -> tuple[RuntimeExternalObjectSpec, ...]:
        if not isinstance(value, list):
            raise RuntimeManifestError("external_objects must be an array of tables")
        objects: list[RuntimeExternalObjectSpec] = []
        for index, table in enumerate(value):
            context = f"external_objects[{index}]"
            if not isinstance(table, dict):
                raise RuntimeManifestError(f"{context} must be a table")
            cls._FIELDS.require_keys(
                table, cls._EXTERNAL_OBJECT_KEYS, context, required=cls._EXTERNAL_OBJECT_KEYS - {"dependencies"}
            )
            source = cls._FIELDS.string(table, "source", context)
            declarations = cls._FIELDS.string(table, "declarations", context)
            if Path(source).name != source or not source.endswith(".c") or source in cls._ASSETS:
                raise RuntimeManifestError(f"{context}.source must name a separate runtime C file: {source!r}")
            if declarations not in cls._DECLARATION_ASSETS:
                raise RuntimeManifestError(f"{context}.declarations is not a declaration asset: {declarations!r}")
            try:
                text = cls._resolve_asset_path(asset_root, source).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as error:
                raise RuntimeManifestError(f"cannot read external runtime object {source}: {error}") from error
            if f'#include "{declarations}"' not in text:
                raise RuntimeManifestError(f"{source} must include its declarations {declarations}")
            members = tuple(helper.name for helper in helpers if helper.asset == declarations)
            if not members:
                raise RuntimeManifestError(f"{context}.declarations declares no helper")
            for helper in helpers:
                if helper.asset == declarations and cls._DEFINITION.search(cls._C_NON_CODE.sub(" ", helper.source)):
                    raise RuntimeManifestError(f"declaration section {helper.name} defines a function")
            raw_libraries = table.get("libraries")
            if not isinstance(raw_libraries, list):
                raise RuntimeManifestError(f"{context}.libraries must be an array of tables")
            libraries: list[RuntimeObjectLibrariesSpec] = []
            for library_index, entry in enumerate(raw_libraries):
                library_context = f"{context}.libraries[{library_index}]"
                if not isinstance(entry, dict):
                    raise RuntimeManifestError(f"{library_context} must be a table")
                cls._FIELDS.require_keys(entry, cls._OBJECT_LIBRARY_KEYS, library_context)
                systems = cls._string_tuple(entry, "os", library_context)
                unknown = sorted(set(systems) - cls._OPERATING_SYSTEMS)
                if unknown:
                    raise RuntimeManifestError(f"{library_context}.os names unknown systems: {unknown!r}")
                names = cls._string_tuple(entry, "names", library_context)
                invalid = [name for name in names if not cls._IDENTIFIER.fullmatch(name)]
                if invalid:
                    raise RuntimeManifestError(f"{library_context}.names are not library names: {invalid!r}")
                libraries.append(RuntimeObjectLibrariesSpec(operating_systems=systems, names=names))
            objects.append(
                RuntimeExternalObjectSpec(
                    source=source,
                    declarations=declarations,
                    helpers=members,
                    libraries=tuple(libraries),
                    dependencies=cls._optional_string_tuple(table, "dependencies", context),
                )
            )
        sources = [external.source for external in objects]
        cls._unique(tuple(sources), "external object sources")
        for external in objects:
            unknown = sorted(set(external.dependencies) - set(sources))
            if unknown:
                raise RuntimeManifestError(f"external object {external.source} names unknown dependencies: {unknown!r}")
        declared = [external.declarations for external in objects]
        if sorted(declared) != sorted(set(declared)) or set(declared) != set(cls._DECLARATION_ASSETS):
            raise RuntimeManifestError("every declaration asset belongs to exactly one external object")
        return tuple(objects)

    def helpers_for(self, catalog: str) -> tuple[RuntimeHelperSpec, ...]:
        if catalog not in self._CATALOGS:
            raise RuntimeManifestError(f"unknown runtime catalog: {catalog}")
        members = [helper for helper in self.helpers if helper.order_for(catalog) is not None]
        return tuple(sorted(members, key=lambda helper: helper.order_for(catalog)))

    def _validate(
        self,
        sections_by_asset: dict[str, tuple[RuntimeSourceSection, ...]],
        expected_asset_order: dict[str, list[str]],
    ) -> None:
        names = [helper.name for helper in self.helpers]
        if len(names) != len(set(names)):
            raise RuntimeManifestError("runtime helper names must be unique")
        type_providers = {
            provided_type: helper.name for helper in self.helpers for provided_type in helper.provided_types
        }
        provided_type_count = sum(len(helper.provided_types) for helper in self.helpers)
        if len(type_providers) != provided_type_count:
            raise RuntimeManifestError("runtime provided types must have exactly one provider")
        object_providers = {
            provided_object: helper.name for helper in self.helpers for provided_object in helper.provided_objects
        }
        provided_object_count = sum(len(helper.provided_objects) for helper in self.helpers)
        if len(object_providers) != provided_object_count:
            raise RuntimeManifestError("runtime provided objects must have exactly one provider")
        known = set(names)
        helpers_by_name = {helper.name: helper for helper in self.helpers}
        for helper in self.helpers:
            self._unique(helper.dependencies, f"helper {helper.name} dependencies")
            self._unique(helper.headers, f"helper {helper.name} headers")
            unknown = set(helper.dependencies) - known
            if unknown:
                raise RuntimeManifestError(
                    f"helper {helper.name} has unknown dependencies: {', '.join(sorted(unknown))}"
                )
        for helper in self.helpers:
            code = self._C_NON_CODE.sub(" ", helper.source)
            tokens = set(self._C_IDENTIFIER.findall(code))
            references = tokens & known
            references.update(type_providers[token] for token in tokens if token in type_providers)
            references.update(object_providers[token] for token in tokens if token in object_providers)
            references.discard(helper.name)
            reachable: set[str] = set()
            worklist = list(helper.dependencies)
            while worklist:
                dependency = worklist.pop()
                if dependency in reachable:
                    continue
                reachable.add(dependency)
                worklist.extend(helpers_by_name[dependency].dependencies)
            missing = references - reachable
            if missing:
                raise RuntimeManifestError(
                    f"helper {helper.name} source references helpers outside its declared dependency closure: "
                    f"{', '.join(sorted(missing))}"
                )
        self._validate_error_effects(helpers_by_name)
        for asset, sections in sections_by_asset.items():
            actual = [section.name for section in sections]
            expected = expected_asset_order[asset]
            if actual != expected:
                raise RuntimeManifestError(
                    f"helper marker order for {asset} differs from manifest: expected {expected!r}, got {actual!r}"
                )
        for catalog in self._CATALOGS:
            helpers = self.helpers_for(catalog)
            orders = [helper.order_for(catalog) for helper in helpers]
            if orders != list(range(len(helpers))):
                raise RuntimeManifestError(f"{catalog} helper order must be unique and dense from zero")
            members = {helper.name for helper in helpers}
            for helper in helpers:
                unavailable = set(helper.dependencies) - members
                if unavailable:
                    raise RuntimeManifestError(
                        f"{catalog} helper {helper.name} depends on unavailable helpers: "
                        f"{', '.join(sorted(unavailable))}"
                    )
            self._validate_acyclic(catalog, helpers)
            # Each compiler materializes a selection in catalog order, so that
            # order must define every dependency before its dependents.
            defined: set[str] = set()
            for helper in helpers:
                later = [dependency for dependency in helper.dependencies if dependency not in defined]
                defined.add(helper.name)
                if later:
                    raise RuntimeManifestError(
                        f"{catalog} helper {helper.name} is ordered before its dependencies: {', '.join(later)}"
                    )
        # One canonical order: the btrc catalog is the Python catalog restricted
        # to its members, so both compilers emit a shared selection identically.
        btrc_members = {helper.name for helper in self.helpers_for("btrc")}
        restricted = [helper.name for helper in self.helpers_for("python") if helper.name in btrc_members]
        if restricted != [helper.name for helper in self.helpers_for("btrc")]:
            raise RuntimeManifestError("btrc helper order must be the python helper order restricted to its members")
        self._unique(self.freestanding.calls, "freestanding calls")
        self._unique(self.freestanding.objects, "freestanding objects")
        self._unique(self.freestanding.types, "freestanding types")
        self._unique(self.freestanding.literals, "freestanding literals")
        self._unique(tuple(feature.prefix for feature in self.freestanding.call_features), "runtime call prefixes")
        self._unique(tuple(feature.header for feature in self.freestanding.header_features), "runtime feature headers")

    @classmethod
    def _validate_error_effects(cls, helpers_by_name: dict[str, RuntimeHelperSpec]) -> None:
        """``error_effect`` is spelled by exactly the rows that reach the raise.

        A row reaches the raise when it is ``__btrc_error_raise`` or the raise is
        in its dependency closure. The drain reaches none: a release, a flush and
        a poll cannot raise, so no row in the drain's closure spells an effect.
        """

        def closure(name: str) -> set[str]:
            reachable: set[str] = set()
            worklist = list(helpers_by_name[name].dependencies)
            while worklist:
                dependency = worklist.pop()
                if dependency in reachable:
                    continue
                reachable.add(dependency)
                worklist.extend(helpers_by_name[dependency].dependencies)
            return reachable

        if cls._ARC_DRAIN in helpers_by_name:
            for name in sorted({cls._ARC_DRAIN} | closure(cls._ARC_DRAIN)):
                if name == cls._ERROR_RAISE or helpers_by_name[name].error_effect is not None:
                    raise RuntimeManifestError(
                        f"{cls._ARC_DRAIN} reaches {cls._ERROR_RAISE} through {name}: a release cannot raise"
                    )
        for helper in helpers_by_name.values():
            reaches = helper.name == cls._ERROR_RAISE or cls._ERROR_RAISE in closure(helper.name)
            if reaches and helper.error_effect is None:
                raise RuntimeManifestError(
                    f"helper {helper.name} reaches {cls._ERROR_RAISE} and declares no error_effect"
                )
            if helper.error_effect is not None and not reaches:
                raise RuntimeManifestError(
                    f"helper {helper.name} declares an error_effect and does not reach {cls._ERROR_RAISE}"
                )
            # The record's row defines the lowering switch's default, so a helper
            # that tests the switch is materialized after it.
            if (
                cls._ERROR_SWITCH in cls._C_IDENTIFIER.findall(cls._C_NON_CODE.sub(" ", helper.source))
                and helper.name != cls._THREAD_RECORD
                and cls._THREAD_RECORD not in closure(helper.name)
            ):
                raise RuntimeManifestError(
                    f"helper {helper.name} tests {cls._ERROR_SWITCH} and does not depend on {cls._THREAD_RECORD}"
                )

    @classmethod
    def _validate_acyclic(cls, catalog: str, helpers: tuple[RuntimeHelperSpec, ...]) -> None:
        index = {helper.name: helper for helper in helpers}
        state: dict[str, int] = {}

        def visit(name: str, path: tuple[str, ...]) -> None:
            current = state.get(name, 0)
            if current == 2:
                return
            if current == 1:
                raise RuntimeManifestError(f"{catalog} runtime dependency cycle: {' -> '.join((*path, name))}")
            state[name] = 1
            for dependency in index[name].dependencies:
                visit(dependency, (*path, name))
            state[name] = 2

        for helper in helpers:
            visit(helper.name, ())

    @classmethod
    def _call_features(cls, value: Any) -> tuple[RuntimeCallFeatureSpec, ...]:
        if not isinstance(value, list):
            raise RuntimeManifestError("runtime_call_features must be an array of tables")
        features: list[RuntimeCallFeatureSpec] = []
        for index, item in enumerate(value):
            context = f"runtime_call_features[{index}]"
            if not isinstance(item, dict):
                raise RuntimeManifestError(f"{context} must be a table")
            cls._FIELDS.require_keys(item, cls._CALL_FEATURE_KEYS, context)
            features.append(
                RuntimeCallFeatureSpec(
                    prefix=cls._FIELDS.string(item, "prefix", context),
                    macro=cls._FIELDS.string(item, "macro", context),
                )
            )
        return tuple(features)

    @classmethod
    def _header_features(cls, value: Any) -> tuple[RuntimeHeaderFeatureSpec, ...]:
        if not isinstance(value, list):
            raise RuntimeManifestError("header_features must be an array of tables")
        features: list[RuntimeHeaderFeatureSpec] = []
        for index, item in enumerate(value):
            context = f"header_features[{index}]"
            if not isinstance(item, dict):
                raise RuntimeManifestError(f"{context} must be a table")
            cls._FIELDS.require_keys(item, cls._HEADER_FEATURE_KEYS, context)
            features.append(
                RuntimeHeaderFeatureSpec(
                    header=cls._FIELDS.string(item, "header", context),
                    macro=cls._FIELDS.string(item, "macro", context),
                )
            )
        return tuple(features)

    @classmethod
    def _optional_order(cls, order: dict[str, Any], catalog: str, context: str) -> int | None:
        if catalog not in order:
            return None
        value = order[catalog]
        if type(value) is not int or value < 0:
            raise RuntimeManifestError(f"{context}.order.{catalog} must be a non-negative integer")
        return value

    @classmethod
    def _string_tuple(cls, table: dict[str, Any], key: str, context: str) -> tuple[str, ...]:
        value = table.get(key)
        if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
            raise RuntimeManifestError(f"{context}.{key} must be an array of non-empty strings")
        result = tuple(value)
        cls._unique(result, f"{context}.{key}")
        return result

    @classmethod
    def _optional_string_tuple(cls, table: dict[str, Any], key: str, context: str) -> tuple[str, ...]:
        if key not in table:
            return ()
        return cls._string_tuple(table, key, context)

    @classmethod
    def _provided_identifiers(
        cls,
        table: dict[str, Any],
        key: str,
        source: str,
        context: str,
    ) -> tuple[str, ...]:
        identifiers = cls._optional_string_tuple(table, key, context)
        invalid = [identifier for identifier in identifiers if not cls._IDENTIFIER.fullmatch(identifier)]
        if invalid:
            raise RuntimeManifestError(f"{context}.{key} contains non-C identifiers: {', '.join(invalid)}")
        absent = [identifier for identifier in identifiers if not re.search(rf"\b{re.escape(identifier)}\b", source)]
        if absent:
            raise RuntimeManifestError(f"{context}.{key} are absent from helper source: {', '.join(absent)}")
        return identifiers

    @staticmethod
    def _unique(values: tuple[str, ...], context: str) -> None:
        if len(values) != len(set(values)):
            raise RuntimeManifestError(f"{context} must not contain duplicates")


class RuntimeCatalogGenerator:
    """Render compiler-specific immutable runtime catalog data."""

    _PYTHON_PATH = PurePosixPath("src/compiler/python/runtime/generated.py")
    _BTRC_PATH = PurePosixPath("src/compiler/btrc/generated/runtime/Catalog.btrc")
    _PYTHON_STRING_CHUNK = 72
    _BTRC_STRING_CHUNK_BYTES = 1024

    def __init__(
        self,
        manifest: RuntimeManifest,
        intrinsic_effects: IntrinsicEffectManifest,
    ):
        self._manifest = manifest
        self._intrinsic_effects = intrinsic_effects

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        return (
            GeneratedArtifact(self._PYTHON_PATH, self._render_python().encode("utf-8")),
            GeneratedArtifact(self._BTRC_PATH, GeneratedSourceStyle.format_btrc(self._render_btrc(), self._BTRC_PATH)),
        )

    def _render_python(self) -> str:
        lines = [
            '"""Generated shared runtime data. Do not edit by hand."""',
            "",
            "from typing import NamedTuple",
            "",
            "",
            "class GeneratedRuntimeHelperRow(NamedTuple):",
            "    category: str",
            "    name: str",
            "    c_source: str",
            "    depends_on: tuple[str, ...]",
            "    required_headers: tuple[str, ...]",
            "    provided_types: tuple[str, ...]",
            "    provided_objects: tuple[str, ...]",
            "    source_visible: bool",
            "    realtime_effect: str",
            "    error_effect: tuple[str, ...] = ()",
            "",
            "",
            "class GeneratedIntrinsicEffectRow(NamedTuple):",
            "    receiver: str",
            "    method: str",
            "    realtime_effect: str",
            "    c_callee: str | None",
            "    provenance: str",
            "",
            "",
            "RUNTIME_HELPER_ROWS: tuple[GeneratedRuntimeHelperRow, ...] = (",
        ]
        for helper in self._manifest.helpers_for("python"):
            lines.extend(
                [
                    "    GeneratedRuntimeHelperRow(",
                    f"        category={helper.category!r},",
                    f"        name={helper.name!r},",
                    "        c_source=(",
                ]
            )
            lines.extend(self._python_string_lines(helper.source, 12))
            lines.extend(
                [
                    "        ),",
                    f"        depends_on={helper.dependencies!r},",
                    f"        required_headers={helper.headers!r},",
                    f"        provided_types={helper.provided_types!r},",
                    f"        provided_objects={helper.provided_objects!r},",
                    f"        source_visible={helper.source_visible!r},",
                    f"        realtime_effect={helper.realtime_effect!r},",
                    *([f"        error_effect={helper.error_effect!r},"] if helper.error_effect else []),
                    "    ),",
                ]
            )
        lines.extend([")", ""])
        lines.append("INTRINSIC_EFFECT_ROWS: tuple[GeneratedIntrinsicEffectRow, ...] = (")
        for method in self._intrinsic_effects.methods:
            lines.append(
                "    GeneratedIntrinsicEffectRow("
                f"{method.receiver!r}, {method.method!r}, {method.realtime_effect!r}, "
                f"{method.c_callee!r}, {method.provenance!r}),"
            )
        lines.extend([")", ""])
        GeneratedSourceStyle.append_python_tuple(lines, "C_RUNTIME_CALLS", self._manifest.freestanding.calls)
        GeneratedSourceStyle.append_python_tuple(lines, "C_RUNTIME_OBJECTS", self._manifest.freestanding.objects)
        GeneratedSourceStyle.append_python_tuple(lines, "C_RUNTIME_TYPES", self._manifest.freestanding.types)
        GeneratedSourceStyle.append_python_tuple(lines, "C_RUNTIME_LITERALS", self._manifest.freestanding.literals)
        self._append_python_pairs(
            lines,
            "RUNTIME_CALL_FEATURES",
            tuple((feature.prefix, feature.macro) for feature in self._manifest.freestanding.call_features),
        )
        self._append_python_pairs(
            lines,
            "HEADER_FEATURES",
            tuple((feature.header, feature.macro) for feature in self._manifest.freestanding.header_features),
        )
        lines.extend(
            [
                "RUNTIME_HEADER = (",
                *self._python_string_lines(self._manifest.freestanding.header_source, 4),
                ")",
                "",
            ]
        )
        return "\n".join(lines)

    def _render_btrc(self) -> str:
        lines = [
            "/* Generated shared runtime data. Do not edit by hand. */",
            "",
            "import Library.Core.Collections.Vector;",
            "",
            "class GeneratedRuntimeHelperRow {",
            "    public string category;",
            "    public string name;",
            "    public Vector<string> sourceChunks;",
            "    public Vector<string>? dependencies;",
            "    public Vector<string>? headers;",
            "    public Vector<string>? providedTypes;",
            "    public Vector<string>? providedObjects;",
            "    public bool sourceVisible;",
            "    public string realtimeEffect;",
            "    public Vector<string>? errorEffect;",
            "",
            "    public GeneratedRuntimeHelperRow(",
            "            string category,",
            "            string name,",
            "            Vector<string> sourceChunks,",
            "            Vector<string>? dependencies,",
            "            Vector<string>? headers,",
            "            Vector<string>? providedTypes,",
            "            Vector<string>? providedObjects,",
            "            bool sourceVisible,",
            "            string realtimeEffect,",
            "            Vector<string>? errorEffect) {",
            "        self.category = category;",
            "        self.name = name;",
            "        self.sourceChunks = sourceChunks;",
            "        self.dependencies = dependencies;",
            "        self.headers = headers;",
            "        self.providedTypes = providedTypes;",
            "        self.providedObjects = providedObjects;",
            "        self.sourceVisible = sourceVisible;",
            "        self.realtimeEffect = realtimeEffect;",
            "        self.errorEffect = errorEffect;",
            "    }",
            "}",
            "",
            "class GeneratedIntrinsicEffectRow {",
            "    public string receiver;",
            "    public string method;",
            "    public string realtimeEffect;",
            "    public string cCallee;",
            "    public string provenance;",
            "",
            "    public GeneratedIntrinsicEffectRow(",
            "            string receiver, string method, string realtimeEffect,",
            "            string cCallee, string provenance) {",
            "        self.receiver = receiver;",
            "        self.method = method;",
            "        self.realtimeEffect = realtimeEffect;",
            "        self.cCallee = cCallee;",
            "        self.provenance = provenance;",
            "    }",
            "}",
            "",
            "class GeneratedRuntimeCatalogData {",
            "    public Vector<GeneratedRuntimeHelperRow> rows;",
            "    public Vector<GeneratedIntrinsicEffectRow> intrinsicEffects;",
            "",
            "    public GeneratedRuntimeCatalogData() {",
            "        self.rows = [];",
        ]
        # One constructor holding every row compiled into a single C function of
        # tens of thousands of lines, and a C optimizer's cost grows superlinearly
        # with function size. The rows and their order are unchanged; they are just
        # spread across methods small enough to stay in the linear regime.
        blocks: list[list[str]] = []
        for helper in self._manifest.helpers_for("btrc"):
            block = [
                "        self.rows.push(GeneratedRuntimeHelperRow(",
                f"            {GeneratedSourceStyle.btrc_string(helper.category)},",
                f"            {GeneratedSourceStyle.btrc_string(helper.name)},",
                "            [",
            ]
            for chunk in self._btrc_chunks(helper.source):
                block.append(f"                {GeneratedSourceStyle.btrc_string(chunk)},")
            block.extend(
                [
                    "            ],",
                    f"            {self._btrc_vector(helper.dependencies)},",
                    f"            {self._btrc_vector(helper.headers)},",
                    f"            {self._btrc_vector(helper.provided_types)},",
                    f"            {self._btrc_vector(helper.provided_objects)},",
                    f"            {'true' if helper.source_visible else 'false'},",
                    f"            {GeneratedSourceStyle.btrc_string(helper.realtime_effect)},",
                    f"            {self._btrc_vector(helper.error_effect or ())}));",
                ]
            )
            blocks.append(block)
        methods: list[str] = []
        for start in range(0, len(blocks), self.BTRC_ROWS_PER_METHOD):
            name = f"pushRows{start // self.BTRC_ROWS_PER_METHOD}"
            lines.append(f"        self.{name}();")
            methods.append(f"    private void {name}() {{")
            for block in blocks[start : start + self.BTRC_ROWS_PER_METHOD]:
                methods.extend(block)
            methods.extend(["    }", ""])
        lines.append("        self.intrinsicEffects = [];")
        for method in self._intrinsic_effects.methods:
            lines.append(
                "        self.intrinsicEffects.push(GeneratedIntrinsicEffectRow("
                f"{GeneratedSourceStyle.btrc_string(method.receiver)}, {GeneratedSourceStyle.btrc_string(method.method)}, "
                f"{GeneratedSourceStyle.btrc_string(method.realtime_effect)}, "
                f"{GeneratedSourceStyle.btrc_string(method.c_callee or '')}, "
                f"{GeneratedSourceStyle.btrc_string(method.provenance)}));"
            )
        lines.extend(["    }", ""])
        lines.extend(methods)
        lines.extend(["}", ""])
        return "\n".join(lines)

    BTRC_ROWS_PER_METHOD = 8

    def _python_string_lines(self, value: str, indent: int) -> list[str]:
        prefix = " " * indent
        if not value:
            return [f'{prefix}""']
        return [
            f"{prefix}{value[index : index + self._PYTHON_STRING_CHUNK]!r}"
            for index in range(0, len(value), self._PYTHON_STRING_CHUNK)
        ]

    @staticmethod
    def _append_python_pairs(lines: list[str], name: str, values: tuple[tuple[str, str], ...]) -> None:
        lines.append(f"{name}: tuple[tuple[str, str], ...] = (")
        lines.extend(f"    ({left!r}, {right!r})," for left, right in values)
        lines.extend([")", ""])

    def _btrc_chunks(self, value: str) -> tuple[str, ...]:
        chunks: list[str] = []
        current: list[str] = []
        current_bytes = 0
        for character in value:
            width = len(character.encode("utf-8"))
            if current and current_bytes + width > self._BTRC_STRING_CHUNK_BYTES:
                chunks.append("".join(current))
                current = []
                current_bytes = 0
            current.append(character)
            current_bytes += width
        if current or not chunks:
            chunks.append("".join(current))
        return tuple(chunks)

    @classmethod
    def _btrc_vector(cls, values: tuple[str, ...]) -> str:
        if not values:
            return "null"
        return "[" + ", ".join(GeneratedSourceStyle.btrc_string(value) for value in values) + "]"
