"""Compiler-owned generation of the data-only LSP builtin catalog."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath
from types import MappingProxyType

from src.compiler.python.analyzer.types import STRING_METHODS
from src.compiler.python.frontend.packages import PackageImportPolicy, PackageManifestReader, PackageManifestValidator
from src.compiler.python.frontend.sources import (
    ConditionalEnvironment,
    PreprocessorConditionalError,
    SourceConditionals,
)
from src.compiler.python.lexer.lexer import Lexer, LexerError
from src.compiler.python.parser.parser import ParseError, Parser
from src.compiler.python.syntax.ast.generated import ClassDecl, FieldDecl, MethodDecl, PropertyDecl, TypeExpr

from . import GeneratedArtifact
from .hosted_abi import TargetManifest, TargetUnion
from .vocabulary import LanguageVocabulary, Symbol, Word

# Parameter names of the string intrinsics. Names, return types and parameter
# types come from the analyzer's STRING_METHODS table; the generator fails when
# the two disagree on which members exist or on arity. Documentation for these
# and every other language-defined built-in is src/language/builtins_docs.toml.
STRING_MEMBER_PARAMETERS = MappingProxyType(
    {
        "len": ("field", ()),
        "byteLen": ("method", ()),
        "length": ("method", ()),
        "charLen": ("method", ()),
        "equals": ("method", ("other",)),
        "contains": ("method", ("sub",)),
        "startsWith": ("method", ("prefix",)),
        "endsWith": ("method", ("suffix",)),
        "indexOf": ("method", ("sub",)),
        "lastIndexOf": ("method", ("sub",)),
        "find": ("method", ("sub", "start")),
        "count": ("method", ("sub",)),
        "charAt": ("method", ("index",)),
        "isEmpty": ("method", ()),
        "isBlank": ("method", ()),
        "isUpper": ("method", ()),
        "isLower": ("method", ()),
        "isAlnum": ("method", ()),
        "isDigit": ("method", ()),
        "isAlpha": ("method", ()),
        "trim": ("method", ()),
        "lstrip": ("method", ()),
        "rstrip": ("method", ()),
        "toUpper": ("method", ()),
        "toLower": ("method", ()),
        "substring": ("method", ("start", "end")),
        "replace": ("method", ("old", "replacement")),
        "repeat": ("method", ("count",)),
        "reverse": ("method", ()),
        "capitalize": ("method", ()),
        "title": ("method", ()),
        "swapCase": ("method", ()),
        "padLeft": ("method", ("width", "fill")),
        "padRight": ("method", ("width", "fill")),
        "center": ("method", ("width", "fill")),
        "zfill": ("method", ("width",)),
        "removePrefix": ("method", ("prefix",)),
        "removeSuffix": ("method", ("suffix",)),
        "split": ("method", ("delim",)),
        "toInt": ("method", ()),
        "toFloat": ("method", ()),
        "toDouble": ("method", ()),
        "toLong": ("method", ()),
        "toBool": ("method", ()),
    }
)


INTRINSIC_COLLECTION_MEMBERS = MappingProxyType(
    {
        # Vector and Set higher-order methods live in stdlib source. Map.forEach is
        # an IR-generation intrinsic and therefore has no stdlib declaration.
        "Map": (("forEach", "void", "method", (("fn", "callback"),)),),
    }
)


INTRINSIC_TYPE_MEMBERS = MappingProxyType(
    {
        "Atomic": (
            ("init", "void", "method", (("T", "value"),)),
            ("load", "T", "method", (("MemoryOrder", "order"),)),
            ("store", "void", "method", (("T", "value"), ("MemoryOrder", "order"))),
            ("exchange", "T", "method", (("T", "value"), ("MemoryOrder", "order"))),
            ("fetchAdd", "T", "method", (("T", "value"), ("MemoryOrder", "order"))),
            ("fetchSub", "T", "method", (("T", "value"), ("MemoryOrder", "order"))),
            ("fetchAnd", "T", "method", (("T", "value"), ("MemoryOrder", "order"))),
            ("fetchOr", "T", "method", (("T", "value"), ("MemoryOrder", "order"))),
            ("fetchXor", "T", "method", (("T", "value"), ("MemoryOrder", "order"))),
            (
                "compareExchangeStrong",
                "bool",
                "method",
                (
                    ("T*", "expected"),
                    ("T", "desired"),
                    ("MemoryOrder", "successOrder"),
                    ("MemoryOrder", "failureOrder"),
                ),
            ),
        ),
        "Span": (
            ("length", "size_t", "method", ()),
            ("isEmpty", "bool", "method", ()),
            ("isValid", "bool", "method", ()),
            ("tryGet", "bool", "method", (("size_t", "index"), ("T*", "output"))),
            ("trySet", "bool", "method", (("size_t", "index"), ("T", "value"))),
        ),
    }
)


# The free functions every program may call without an import: the analyzer's
# print/len/range intrinsics and the hosted-ABI exit.
INTRINSIC_FUNCTIONS = MappingProxyType(
    {
        "print": ("void", (("string", "message"),)),
        "len": ("int", (("string", "s"),)),
        "range": ("Vector<int>", (("int", "n"),)),
        "exit": ("void", (("int", "code"),)),
    }
)


class BuiltinCatalogGenerationError(ValueError):
    """The stdlib cannot be represented as a deterministic builtin catalog."""


@dataclass(frozen=True, slots=True)
class BuiltinFieldSpec:
    """One public field exposed by a builtin collection type."""

    name: str
    type_name: str


@dataclass(frozen=True, slots=True)
class BuiltinMethodSpec:
    """One public or class method exposed by a builtin type."""

    name: str
    return_type: str
    parameters: tuple[tuple[str, str], ...]
    is_static: bool


@dataclass(frozen=True, slots=True)
class BuiltinClassSpec:
    """The generated API surface of one stdlib class."""

    name: str
    fields: tuple[BuiltinFieldSpec, ...]
    methods: tuple[BuiltinMethodSpec, ...]


@dataclass(frozen=True, slots=True)
class BuiltinCatalogSpec:
    """Deterministically ordered builtin collection and static class APIs."""

    collections: tuple[BuiltinClassSpec, ...]
    static_classes: tuple[BuiltinClassSpec, ...]


class BuiltinMemberDocumentation:
    """Documentation text for the catalog, from the two files that hold it.

    ``src/devex/lsp/catalog/docs.toml`` is written by ``btrcdoc catalog`` from
    the stdlib's ``///`` comments: ``[[members]]`` tables with ``type``,
    ``name`` and ``doc`` (schema 1). ``src/language/builtins_docs.toml`` is
    written by hand for what the language defines without stdlib source:
    ``[[keywords]]`` and ``[[functions]]`` tables with ``name`` and ``doc``,
    and ``[[members]]`` tables (schema 2). Both are described in
    docs/design/doc-comments.md. A stdlib member neither file names keeps its
    own name as its text, which is what an undocumented member looks like; a
    language built-in must be documented.
    """

    STDLIB_PATH = PurePosixPath("src/devex/lsp/catalog/docs.toml")
    INTRINSIC_PATH = PurePosixPath("src/language/builtins_docs.toml")
    _STDLIB_SCHEMA = (1, {"members": ("type", "name", "doc")})
    _LANGUAGE_SCHEMA = (
        2,
        {"keywords": ("name", "doc"), "functions": ("name", "doc"), "members": ("type", "name", "doc")},
    )

    def __init__(
        self,
        stdlib: Mapping[tuple[str, str], str] | None = None,
        intrinsic: Mapping[tuple[str, str], str] | None = None,
        keywords: Mapping[str, str] | None = None,
        functions: Mapping[str, str] | None = None,
    ) -> None:
        self._stdlib = MappingProxyType(dict(stdlib or {}))
        self._intrinsic = MappingProxyType(dict(intrinsic or {}))
        self._keywords = MappingProxyType(dict(keywords or {}))
        self._functions = MappingProxyType(dict(functions or {}))

    @classmethod
    def load(cls, repository_root: Path) -> BuiltinMemberDocumentation:
        stdlib = cls._read(repository_root / cls.STDLIB_PATH, cls._STDLIB_SCHEMA, required=False)
        language = cls._read(repository_root / cls.INTRINSIC_PATH, cls._LANGUAGE_SCHEMA, required=True)
        return cls(
            stdlib.get("members", {}),
            language.get("members", {}),
            {name: doc for (name,), doc in language.get("keywords", {}).items()},
            {name: doc for (name,), doc in language.get("functions", {}).items()},
        )

    @staticmethod
    def _read(path: Path, schema: tuple, *, required: bool) -> dict[str, dict[tuple[str, ...], str]]:
        version, tables = schema
        if not path.exists() and not required:
            return {}
        try:
            document = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
            raise BuiltinCatalogGenerationError(f"cannot read member documentation {path}: {error}") from error
        if document.get("schema-version") != version or set(document) - {"schema-version", *tables}:
            names = " and ".join(f"[[{table}]]" for table in tables)
            raise BuiltinCatalogGenerationError(f"{path} must hold schema-version = {version} and {names} tables only")
        result: dict[str, dict[tuple[str, ...], str]] = {}
        for table, keys in tables.items():
            entries: dict[tuple[str, ...], str] = {}
            for row in document.get(table, ()):
                if set(row) != set(keys) or not all(isinstance(value, str) for value in row.values()):
                    raise BuiltinCatalogGenerationError(
                        f"{path}: a [[{table}]] table holds the strings {', '.join(keys[:-1])} and {keys[-1]}"
                    )
                key = tuple(row[name] for name in keys[:-1])
                if key in entries or not row["doc"].strip():
                    raise BuiltinCatalogGenerationError(f"{path}: {'.'.join(key)} is documented twice or with no text")
                entries[key] = row["doc"]
            result[table] = entries
        return result

    def member(self, type_name: str, member_name: str) -> str:
        """The text of a member declared in stdlib source; its name when it has none."""

        return self._stdlib.get((type_name, member_name), member_name)

    def intrinsic(self, type_name: str, member_name: str) -> str:
        """The text of a member with no stdlib source, which must be documented."""

        try:
            return self._intrinsic[(type_name, member_name)]
        except KeyError:
            raise BuiltinCatalogGenerationError(
                f"{self.INTRINSIC_PATH} does not document the intrinsic member {type_name}.{member_name}"
            ) from None

    def keyword(self, name: str) -> str:
        try:
            return self._keywords[name]
        except KeyError:
            raise BuiltinCatalogGenerationError(f"{self.INTRINSIC_PATH} does not document the keyword {name}") from None

    def function(self, name: str) -> str:
        try:
            return self._functions[name]
        except KeyError:
            raise BuiltinCatalogGenerationError(
                f"{self.INTRINSIC_PATH} does not document the intrinsic function {name}"
            ) from None

    def verify_intrinsic(
        self,
        members: frozenset[tuple[str, str]],
        keywords: frozenset[str] | None = None,
        functions: frozenset[str] | None = None,
    ) -> None:
        """Reject a hand-written entry that names no built-in awaiting its text."""

        stale = [f"{type_name}.{member_name}" for type_name, member_name in sorted(set(self._intrinsic) - members)]
        if keywords is not None:
            stale.extend(f"keyword {name}" for name in sorted(set(self._keywords) - keywords))
        if functions is not None:
            stale.extend(f"function {name}" for name in sorted(set(self._functions) - functions))
        if stale:
            raise BuiltinCatalogGenerationError(
                f"{self.INTRINSIC_PATH} documents {', '.join(stale)}: not a built-in whose text this file owns"
            )


class BuiltinStdlibScanner:
    """Parse stdlib declarations and select the API visible to LSP features.

    The catalog does not depend on the target: each file contributes the
    union, over every spec target, of its selected classes.
    """

    _ALWAYS_HIDDEN_FIELDS = frozenset({"cap", "occupied"})
    _ALWAYS_HIDDEN_METHODS = frozenset({"resize"})

    def __init__(self, stdlib_directory: Path, targets: TargetManifest):
        self._stdlib_directory = stdlib_directory
        self._union = TargetUnion(targets)

    def scan(self) -> BuiltinCatalogSpec:
        if not self._stdlib_directory.is_dir():
            raise BuiltinCatalogGenerationError(f"stdlib directory is missing: {self._stdlib_directory}")

        collections: dict[str, BuiltinClassSpec] = {}
        static_classes: dict[str, BuiltinClassSpec] = {}
        environments = ConditionalEnvironment.every_target()
        for source_path in sorted(self._exported_modules(), key=self._source_order_key):
            # Each file is conditioned for every target; one parse serves the
            # targets that see the same text.
            parsed: dict[str, dict] = {}
            per_target = {}
            for environment in environments:
                text = self._conditioned(source_path, environment)
                if text not in parsed:
                    parsed[text] = self._selected_classes(self._parse_file(source_path, text))
                per_target[environment.label] = parsed[text]
            merged = self._union.merge(str(source_path), per_target)
            for class_name, (static, class_spec) in merged.items():
                (static_classes if static else collections)[class_name] = class_spec

        return BuiltinCatalogSpec(
            collections=tuple(collections.values()),
            static_classes=tuple(static_classes.values()),
        )

    def _selected_classes(self, declarations: dict[str, ClassDecl]) -> dict[str, tuple[bool, BuiltinClassSpec]]:
        """The file's collection classes and static-only classes, keyed by name; True marks a static class."""

        selected: dict[str, tuple[bool, BuiltinClassSpec]] = {}
        for class_name, declaration in declarations.items():
            declared_methods = [
                member for member in declaration.members if isinstance(member, MethodDecl) and member.name != class_name
            ]
            static_methods = [member for member in declared_methods if member.access == "class"]
            instance_methods = [member for member in declared_methods if member.access in {"public", "private"}]
            if declaration.generic_params and instance_methods:
                fields, methods = self._extract_members(declaration)
                selected[class_name] = (
                    False,
                    BuiltinClassSpec(
                        name=class_name,
                        fields=fields,
                        methods=tuple(method for method in methods if not method.is_static),
                    ),
                )
            elif static_methods and not instance_methods:
                _fields, methods = self._extract_members(declaration)
                selected[class_name] = (True, BuiltinClassSpec(name=class_name, fields=(), methods=methods))
        return selected

    def _exported_modules(self) -> list[Path]:
        """The catalog is the stdlib's public API: every module its manifests export.

        The root manifest exports the prelude and names each group folder as a
        path dependency (src/stdlib/README.md); group manifests export their own
        public modules and keep private providers beside them, so the manifest
        graph, not the directory listing, decides visibility.
        """
        root_manifest = self._stdlib_directory / "btrc.toml"
        policy = PackageImportPolicy()
        if not root_manifest.is_file():
            return [
                path
                for path in sorted(self._stdlib_directory.rglob("*.btrc"))
                if not policy.executable_entry(str(path))
            ]
        reader = PackageManifestReader()
        validator = PackageManifestValidator()
        exported: list[Path] = []
        pending = [root_manifest]
        seen: set[Path] = set()
        while pending:
            manifest_path = pending.pop(0)
            if manifest_path in seen:
                continue
            seen.add(manifest_path)
            try:
                manifest = reader.read(str(manifest_path))
                modules = validator.exported_modules(manifest, str(manifest_path))
                dependencies = validator.dependencies(manifest, str(manifest_path))
            except (OSError, ValueError) as error:
                raise BuiltinCatalogGenerationError(f"cannot read stdlib manifest {manifest_path}: {error}") from error
            if modules is None:
                exported.extend(sorted(manifest_path.parent.rglob("*.btrc")))
            else:
                exported.extend(Path(path) for path in modules)
            for specification in dependencies.values():
                if "path" in specification:
                    pending.append((manifest_path.parent / specification["path"] / "btrc.toml").resolve())
        return [path for path in exported if not policy.executable_entry(str(path))]

    @staticmethod
    def _source_order_key(source_path: PurePath) -> str:
        """Use one case-sensitive, flavor-independent order: path parts joined by '/'."""
        return "/".join(PurePath(source_path).parts)

    @staticmethod
    def _conditioned(source_path: Path, environment: ConditionalEnvironment) -> str:
        try:
            source = source_path.read_text(encoding="utf-8")
            return SourceConditionals(environment).condition(source, str(source_path)).text
        except (OSError, UnicodeError, PreprocessorConditionalError) as error:
            raise BuiltinCatalogGenerationError(f"cannot scan stdlib source {source_path}: {error}") from error

    def _parse_file(self, source_path: Path, source: str) -> dict[str, ClassDecl]:
        try:
            source = "\n".join("" if line.strip().startswith("import ") else line for line in source.splitlines())
            program = Parser(Lexer(source, source_path.name).tokenize()).parse()
        except (LexerError, ParseError) as error:
            raise BuiltinCatalogGenerationError(f"cannot scan stdlib source {source_path}: {error}") from error
        return {
            declaration.name: declaration for declaration in program.declarations if isinstance(declaration, ClassDecl)
        }

    def _extract_members(
        self,
        declaration: ClassDecl,
    ) -> tuple[tuple[BuiltinFieldSpec, ...], tuple[BuiltinMethodSpec, ...]]:
        fields: list[BuiltinFieldSpec] = []
        methods: list[BuiltinMethodSpec] = []
        for member in declaration.members:
            if isinstance(member, FieldDecl) and member.access == "public":
                if not self._is_hidden_field(member):
                    fields.append(BuiltinFieldSpec(member.name, self._type_name(member.type)))
                continue
            if isinstance(member, MethodDecl):
                if (
                    member.is_constructor
                    or member.name.startswith("__")
                    or member.access not in {"public", "class"}
                    or member.is_private_static
                    or member.name in self._ALWAYS_HIDDEN_METHODS
                ):
                    continue
                methods.append(
                    BuiltinMethodSpec(
                        name=member.name,
                        return_type=self._type_name(member.return_type),
                        parameters=tuple(
                            (self._type_name(parameter.type), parameter.name) for parameter in member.params
                        ),
                        is_static=member.access == "class",
                    )
                )
                continue
            if (
                isinstance(member, PropertyDecl)
                and member.access == "public"
                and member.name not in self._ALWAYS_HIDDEN_FIELDS
            ):
                fields.append(BuiltinFieldSpec(member.name, self._type_name(member.type)))
        return tuple(fields), tuple(methods)

    def _is_hidden_field(self, member: FieldDecl) -> bool:
        return member.name in self._ALWAYS_HIDDEN_FIELDS or bool(member.type and self._raw_depth(member.type) > 0)

    @staticmethod
    def _raw_depth(type_expression: TypeExpr) -> int:
        """Raw pointer levels: a nullable reference (`T?`) spends one level on its nullability."""
        nullable = 1 if type_expression.is_nullable and type_expression.pointer_depth > 0 else 0
        return type_expression.pointer_depth - nullable

    def _type_name(self, type_expression: TypeExpr | None) -> str:
        if type_expression is None:
            return "void"
        result = type_expression.base
        if type_expression.generic_args:
            arguments = ", ".join(self._type_name(argument) for argument in type_expression.generic_args)
            result += f"<{arguments}>"
        result += "*" * self._raw_depth(type_expression)
        if type_expression.is_nullable:
            result += "?"
        return result


class BuiltinCatalogRenderer:
    """Render a scanned builtin catalog as one immutable Python data module."""

    def __init__(
        self,
        documentation: BuiltinMemberDocumentation | None = None,
        keywords: tuple[Word, ...] = (),
        operators: tuple[Symbol, ...] = (),
    ) -> None:
        self._documentation = documentation or BuiltinMemberDocumentation()
        self._keywords = keywords
        self._operators = operators

    def render(self, catalog: BuiltinCatalogSpec) -> str:
        self._documentation.verify_intrinsic(
            frozenset(
                {("string", name) for name in STRING_METHODS}
                | {
                    (type_name, member[0])
                    for table in (INTRINSIC_TYPE_MEMBERS, INTRINSIC_COLLECTION_MEMBERS)
                    for type_name, members in table.items()
                    for member in members
                }
            ),
            frozenset(word.text for word in self._keywords),
            frozenset(INTRINSIC_FUNCTIONS),
        )
        lines = [
            '"""Generated immutable builtin declarations for the btrc LSP.',
            "",
            "Auto-generated by src/compiler/codegen/builtins.py from the stdlib sources,",
            "src/language/grammar.ebnf, src/language/builtins_docs.toml and",
            "src/devex/lsp/catalog/docs.toml. DO NOT EDIT BY HAND — edit those or the",
            "generator instead.",
            "",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "from dataclasses import dataclass",
            "",
            "",
            "@dataclass(frozen=True)",
            "class BuiltinMemberSpec:",
            '    """Generated schema for one builtin field or method."""',
            "",
            "    name: str",
            "    return_type: str",
            '    kind: str  # "field", "method" or "function"',
            "    params: tuple[tuple[str, str], ...] = ()",
            '    doc: str = ""',
            "",
            "",
            "@dataclass(frozen=True)",
            "class KeywordSpec:",
            '    """Generated schema for one keyword of src/language/grammar.ebnf."""',
            "",
            "    name: str",
            '    role: str  # the editor role (src/compiler/codegen/vocabulary.py): "type", "control", ...',
            "    doc: str",
            "",
            "",
            "# " + "-" * 75,
            "# Keywords",
            "# " + "-" * 75,
            "",
            "KEYWORDS: tuple[KeywordSpec, ...] = (",
            *(
                f'    KeywordSpec("{word.text}", "{word.role}", "{self._escape(self._documentation.keyword(word.text))}"),'
                for word in self._keywords
            ),
            ")",
            "",
            "# Every operator of src/language/grammar.ebnf and its editor role: (operator, role)",
            "OPERATORS: tuple[tuple[str, str], ...] = (",
            *(f'    ("{self._escape(symbol.text)}", "{symbol.role}"),' for symbol in self._operators),
            ")",
            "",
            "",
            "# " + "-" * 75,
            "# Built-in type member tables",
            "# " + "-" * 75,
            "",
            "# String methods are language intrinsics (not defined in any .btrc file)",
            self._intrinsic_members("STRING_MEMBERS", self._string_members()),
            "",
        ]
        for type_name, members in INTRINSIC_TYPE_MEMBERS.items():
            lines.extend(
                (
                    f"# {type_name} is a compiler intrinsic (not defined in stdlib source)",
                    self._intrinsic_members(f"{type_name.upper()}_MEMBERS", members, type_name),
                    "",
                )
            )
        for collection in catalog.collections:
            variable_name = f"{collection.name.upper()}_MEMBERS"
            lines.extend(
                (
                    f"# Generated from src/stdlib/{collection.name.lower()}.btrc",
                    self._collection_members(
                        variable_name,
                        collection,
                        INTRINSIC_COLLECTION_MEMBERS.get(collection.name, ()),
                    ),
                    "",
                )
            )

        lines.extend(
            (
                "MEMBER_TABLES: tuple[tuple[str, tuple[BuiltinMemberSpec, ...]], ...] = (",
                '    ("string", STRING_MEMBERS),',
            )
        )
        lines.extend(f'    ("{type_name}", {type_name.upper()}_MEMBERS),' for type_name in INTRINSIC_TYPE_MEMBERS)
        lines.extend(
            f'    ("{collection.name}", {collection.name.upper()}_MEMBERS),' for collection in catalog.collections
        )
        lines.extend(
            (
                ")",
                "",
                "",
                "# " + "-" * 75,
                "# Stdlib static method tables",
                "# " + "-" * 75,
                "",
                "# Generated from stdlib .btrc files",
                "STDLIB_STATIC_METHODS: tuple[tuple[str, tuple[BuiltinMemberSpec, ...]], ...] = (",
            )
        )
        lines.extend(self._static_methods(class_spec) for class_spec in catalog.static_classes)
        lines.extend(
            (
                ")",
                "",
                "# Built-in free functions every program may call without an import",
                "BUILTIN_FUNCTIONS: tuple[BuiltinMemberSpec, ...] = (",
            )
        )
        lines.extend(
            f'    BuiltinMemberSpec("{name}", "{return_type}", "function", {self._format_parameters(parameters)}, '
            f'"{self._escape(self._documentation.function(name))}"),'
            for name, (return_type, parameters) in INTRINSIC_FUNCTIONS.items()
        )
        lines.append(")")
        return "\n".join(lines)

    def _collection_members(
        self,
        variable_name: str,
        collection: BuiltinClassSpec,
        intrinsics: tuple,
    ) -> str:
        lines = [f"{variable_name}: tuple[BuiltinMemberSpec, ...] = ("]
        lines.extend(
            f'    BuiltinMemberSpec("{field.name}", "{field.type_name}", "field", '
            f'doc="{self._escape(self._documentation.member(collection.name, field.name))}"),'
            for field in collection.fields
        )
        lines.extend(self._method_row(collection.name, method, indent="    ") for method in collection.methods)
        for name, return_type, _kind, parameters in intrinsics:
            lines.append(
                self._raw_method_row(
                    name,
                    return_type,
                    parameters,
                    self._documentation.intrinsic(collection.name, name),
                    indent="    ",
                )
            )
        lines.append(")")
        return "\n".join(lines)

    @staticmethod
    def _string_members() -> tuple:
        """The analyzer's string intrinsics with their parameter names; a mismatch is a generation error."""

        methods = STRING_METHODS
        unnamed = sorted(set(methods) - set(STRING_MEMBER_PARAMETERS))
        stale = sorted(set(STRING_MEMBER_PARAMETERS) - set(methods))
        if unnamed or stale:
            raise BuiltinCatalogGenerationError(
                f"string member parameters differ from the analyzer (unnamed: {unnamed}; stale: {stale})"
            )
        entries = []
        for name, method in methods.items():
            kind, parameter_names = STRING_MEMBER_PARAMETERS[name]
            if len(parameter_names) != len(method.argument_types):
                raise BuiltinCatalogGenerationError(f"string member {name} names the wrong parameter count")
            parameters = tuple(zip(method.argument_types, parameter_names, strict=True))
            entries.append((name, method.return_type, kind, parameters))
        return tuple(entries)

    def _intrinsic_members(self, variable_name: str, entries: tuple, type_name: str = "string") -> str:
        lines = [f"{variable_name}: tuple[BuiltinMemberSpec, ...] = ("]
        for name, return_type, kind, parameters in entries:
            escaped = self._escape(self._documentation.intrinsic(type_name, name))
            lines.append(
                f'    BuiltinMemberSpec("{name}", "{return_type}", "{kind}", '
                f'{self._format_parameters(parameters)}, "{escaped}"),'
            )
        lines.append(")")
        return "\n".join(lines)

    def _static_methods(self, class_spec: BuiltinClassSpec) -> str:
        lines = [f'    ("{class_spec.name}", (']
        lines.extend(self._method_row(class_spec.name, method, indent="        ") for method in class_spec.methods)
        lines.append("    )),")
        return "\n".join(lines)

    def _method_row(self, type_name: str, method: BuiltinMethodSpec, *, indent: str) -> str:
        return self._raw_method_row(
            method.name,
            method.return_type,
            method.parameters,
            self._documentation.member(type_name, method.name),
            indent=indent,
        )

    def _raw_method_row(
        self,
        name: str,
        return_type: str,
        parameters: tuple[tuple[str, str], ...],
        documentation: str,
        *,
        indent: str,
    ) -> str:
        escaped = self._escape(documentation)
        return (
            f'{indent}BuiltinMemberSpec("{name}", "{return_type}", "method", '
            f'{self._format_parameters(parameters)}, "{escaped}"),'
        )

    @staticmethod
    def _format_parameters(parameters: tuple[tuple[str, str], ...]) -> str:
        if not parameters:
            return "()"
        items = ", ".join(f'("{type_name}", "{name}")' for type_name, name in parameters)
        return f"({items},)"

    @staticmethod
    def _escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')


class BuiltinCatalogGenerator:
    """Generate the LSP builtin catalog artifact from stdlib declarations, the grammar and the docs files."""

    _OUTPUT_PATH = PurePosixPath("src/devex/lsp/catalog/generated.py")

    def __init__(self, repository_root: Path, targets: TargetManifest | None = None):
        if targets is None:
            targets = TargetManifest.load_repository(repository_root)
        self._scanner = BuiltinStdlibScanner(repository_root / "src/stdlib", targets)
        vocabulary = LanguageVocabulary.load(repository_root)
        self._renderer = BuiltinCatalogRenderer(
            BuiltinMemberDocumentation.load(repository_root), vocabulary.keywords, vocabulary.operators
        )

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        catalog = self._scanner.scan()
        content = self._renderer.render(catalog).encode("utf-8")
        return (GeneratedArtifact(self._OUTPUT_PATH, content),)
