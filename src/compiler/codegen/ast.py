"""Deterministic Python and self-hosted AST catalog generation owners."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import ClassVar

from src.compiler.python.syntax.grammar import GrammarRepository

from . import GeneratedArtifact, GeneratedSourceError, GeneratedSourceStyle
from .asdl import (
    AsdlConstructor,
    AsdlField,
    AsdlModule,
    AsdlSchemaParser,
    AsdlType,
)


class PythonAstRenderer:
    """Render one immutable ASDL schema as Python dataclass declarations."""

    _BUILTIN_TYPES: ClassVar[dict[str, str]] = {
        "identifier": "str",
        "string": "str",
        "int": "int",
        "float": "float",
        "bool": "bool",
    }
    _POSITION_FIELDS = frozenset({"line", "col", "name_line", "name_col"})
    _PROVENANCE_FIELDS = frozenset({"source_file"})
    _SCALAR_DEFAULTS: ClassVar[dict[str, str]] = {
        "str": '""',
        "int": "0",
        "float": "0.0",
        "bool": "False",
    }

    def __init__(
        self,
        schema: AsdlModule,
        *,
        schema_path: str = "src/language/ast.asdl",
        description: str = "AST node definitions for the btrc language.",
    ):
        self._schema = schema
        self._schema_path = schema_path
        self._description = description
        self._type_names = self._build_type_name_map()

    def render(self) -> str:
        lines = [
            '"""' + self._description,
            "",
            f"Auto-generated from {self._schema_path} by tools/compiler_codegen/ast.py.",
            "DO NOT EDIT BY HAND.",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "from dataclasses import dataclass",
            "from dataclasses import field as _dc_field",
            "from typing import Optional, Union",
        ]

        constructors: list[tuple[AsdlConstructor, tuple[AsdlField, ...], AsdlType]] = []
        sum_types: list[AsdlType] = []
        product_types: list[AsdlType] = []
        simple_enums: list[AsdlType] = []
        for schema_type in self._schema.types:
            if schema_type.is_simple_enum:
                simple_enums.append(schema_type)
            elif schema_type.is_sum:
                sum_types.append(schema_type)
                for constructor in schema_type.constructors:
                    constructors.append((constructor, schema_type.attributes, schema_type))
            else:
                product_types.append(schema_type)
                constructors.append(
                    (
                        schema_type.constructors[0],
                        schema_type.attributes,
                        schema_type,
                    )
                )

        for schema_type in simple_enums:
            lines.extend(("", f"# --- {schema_type.name} (string constants) ---", ""))
            for constructor in schema_type.constructors:
                lines.append(f'{constructor.name} = "{constructor.name}"')

        for constructor, attributes, _schema_type in constructors:
            lines.extend(("", "", "@dataclass(kw_only=True)", f"class {constructor.name}:"))
            if not constructor.fields and not attributes:
                lines.append("    pass")
                continue
            for field in constructor.fields:
                lines.append(f"    {self._field_declaration(field)}")
            for attribute in attributes:
                lines.append(f"    {self._field_declaration(attribute)}")

        lines.extend(("", "", "# --- Union type aliases for sum types ---", ""))
        for schema_type in sum_types:
            names = ", ".join(constructor.name for constructor in schema_type.constructors)
            lines.append(f"{schema_type.name} = Union[{names}]")

        lines.extend(
            (
                "",
                "",
                "# --- Product type aliases ---",
                "# These alias lowercase ASDL names to the PascalCase class names",
                "",
            )
        )
        for schema_type in product_types:
            class_name = schema_type.constructors[0].name
            if schema_type.name != class_name:
                lines.append(f"{schema_type.name} = {class_name}")
        return "\n".join(lines) + "\n"

    def _build_type_name_map(self) -> dict[str, str]:
        names = dict(self._BUILTIN_TYPES)
        for schema_type in self._schema.types:
            if schema_type.is_simple_enum:
                names[schema_type.name] = "str"
            elif schema_type.is_sum:
                names[schema_type.name] = schema_type.name
            else:
                names[schema_type.name] = schema_type.constructors[0].name
        return names

    def _python_type(self, field: AsdlField) -> str:
        base = self._type_names.get(field.type_name, field.type_name)
        if field.is_sequence:
            return f"list[{base}]"
        if field.is_optional:
            return f"Optional[{base}]"
        return base

    def _field_declaration(self, field: AsdlField) -> str:
        declaration = f"{field.name}: {self._python_type(field)}"
        if field.name in self._POSITION_FIELDS:
            return f"{declaration} = _dc_field(default=0, compare=False)"
        if field.name in self._PROVENANCE_FIELDS:
            return f"{declaration} = _dc_field(default=None, compare=False)"
        if field.is_sequence:
            return f"{declaration} = _dc_field(default_factory=list)"
        if field.is_optional:
            return f"{declaration} = None"
        base = self._type_names.get(field.type_name, field.type_name)
        default = self._SCALAR_DEFAULTS.get(base)
        if default is not None:
            return f"{declaration} = {default}"
        return declaration


@dataclass(frozen=True, slots=True)
class _BtrcConstructorPlan:
    constructor: AsdlConstructor
    fields: tuple[AsdlField, ...]


@dataclass(frozen=True, slots=True)
class _BtrcFieldDeclaration:
    name: str
    declared_type: str
    initializer: str


class BtrcAstRenderer:
    """Render a schema as the self-hosted compiler's fat AST node.

    The node is data/schema declarations plus one generated storage concern:
    the list fields named in ``_LAZY_LIST_FIELDS`` keep nullable storage with a
    generated reader (``name()``) and, unless read-only, a mutator
    (``nameMut()``). Those accessors own allocation of that storage only; the
    node owns no lookup, validation, selection or canonical formatting.
    """

    _BUILTIN_TYPES: ClassVar[dict[str, str]] = {
        "identifier": "string",
        "string": "string",
        "int": "int",
        # An ASDL float is a C double, as Python's float is: a literal keeps
        # every value its spelling denotes, including those below FLT_MIN.
        "float": "double",
        "bool": "bool",
    }
    _SCALAR_TYPES = frozenset({"int", "bool", "string", "double"})

    def __init__(
        self,
        schema: AsdlModule,
        keywords: frozenset[str],
        *,
        node_name: str = "Node",
        kind_prefix: str = "NK_",
        schema_path: str = "src/language/ast.asdl",
    ):
        self._schema = schema
        self._keywords = keywords
        self._node_name = node_name
        self._kind_prefix = kind_prefix
        self._schema_path = schema_path
        self._type_names = self._build_type_name_map()

    def render(self) -> str:
        lines = [
            "/* Self-hosted btrc AST — fat tagged node.",
            " *",
            f" * Auto-generated from {self._schema_path} by tools/compiler_codegen/ast.py.",
            " * DO NOT EDIT BY HAND. btrc lacks dynamic dispatch/downcast, so the AST",
            " * is one Node with a `kind` tag + the union of all fields.",
            " * This file contains data/schema declarations plus the generated",
            " * accessors of its lazily allocated list fields, which own that storage",
            " * only; canonical formatting belongs to the handwritten owner in",
            " * syntax/Identity.btrc.",
            " */",
            "",
            "import Library.Core.Collections.Vector;",
            "",
        ]
        if self._node_name != "Node":
            lines = [
                "/* ASDL semantic data. No lookup, parsing, lowering or ownership policy.",
                f" * Generated from {self._schema_path} by tools/compiler_codegen/ast.py.",
                " * DO NOT EDIT BY HAND. */",
                "",
                "import Library.Core.Collections.Vector;",
                "",
            ]
        self._emit_node_kind_enum(lines)
        self._emit_simple_enums(lines)
        declarations = self._build_declarations()

        lazy = self._lazy_list_names()
        self._validate_lazy_list_fields(declarations, lazy)

        # Pack fields by alignment (8-byte pointers/strings/doubles first, then
        # 4-byte ints, then 1-byte bools) with a stable sort so every Node? and
        # Vector<Node>? stays in declaration order while removing struct padding.
        def _field_alignment(declaration: _BtrcFieldDeclaration) -> int:
            if declaration.name in lazy:
                return 8
            if declaration.declared_type == "bool":
                return 1
            if declaration.declared_type == "int":
                return 4
            return 8

        packed_declarations = sorted(declarations, key=_field_alignment, reverse=True)
        lines.append(f"class {self._node_name} {{")
        kind_emitted = False
        for declaration in packed_declarations:
            if not kind_emitted and _field_alignment(declaration) <= 4:
                lines.append("    public int kind;")
                kind_emitted = True
            if declaration.name in lazy:
                lines.append("    /* Null until written: a node pays neither a list allocation nor a")
                lines.append(f"     * managed edge for a `{declaration.name}` it never fills. Read it")
                lines.append(f"     * through {declaration.name}(), write it through {declaration.name}Mut(). */")
                lines.append(f"    public {declaration.declared_type}? {self._storage_name(declaration.name)};")
            else:
                lines.append(f"    public {declaration.declared_type} {declaration.name};")
        if not kind_emitted:
            lines.append("    public int kind;")
        shared = self._lazy_shared_statics(declarations, lazy)
        for declared_type, static_name in sorted(shared.items()):
            lines.append("")
            lines.append(f"    /* One empty {declared_type} answered for every unwritten field.")
            lines.append("     * A reference held by a local is a reference count, not a managed")
            lines.append("     * edge, so answering it costs no allocation. A static takes no")
            lines.append("     * literal initializer, so it is created on first need; that first")
            lines.append("     * read happens while parsing, on one thread, and the static is never")
            lines.append("     * written again. Nothing may store it in a field or mutate it: the")
            lines.append("     * readers check it is still empty each time they answer it. */")
            lines.append(f"    class {declared_type}? {static_name} = null;")
        lines.extend(("", f"    public {self._node_name}() {{", f"        self.kind = {self._kind_prefix}NONE;"))
        # A new node's storage is zeroed, so a field whose initial value is
        # null needs no store: each one cost a managed-edge replacement.
        for declaration in declarations:
            if declaration.name not in lazy and declaration.initializer != "null":
                lines.append(f"        self.{declaration.name} = {declaration.initializer};")
        lines.append("    }")
        for declaration in declarations:
            if declaration.name not in lazy:
                continue
            name = declaration.name
            storage = self._storage_name(name)
            static_name = shared[declaration.declared_type]
            lines.extend(
                (
                    "",
                    f"    /* `{name}` for reading: the shared empty while unwritten. */",
                    f"    public {declaration.declared_type} {name}() {{",
                    # Reading the field and the static in place, not through a
                    # local copy, answers each with one retain: a local was a
                    # retain, a cleanup registration and its discard per read.
                    f"        if (self.{storage} != null) {{ return self.{storage}; }}",
                    f"        if ({self._node_name}.{static_name} == null) {{ {declaration.declared_type} fresh = [];"
                    f" {self._node_name}.{static_name} = fresh; return fresh; }}",
                    # A caller that mutates what a reader answered -- directly,
                    # through an alias, or through a callee -- would fill the
                    # one shared empty for every unwritten field in the program.
                    # One comparison on the unwritten path turns that into an
                    # immediate failure instead of a silently corrupted AST.
                    f"        if (({self._node_name}.{static_name}?.length ?? 0) != 0) {{"
                    f' fprintf(stderr, "internal compiler error:'
                    f" {self._node_name}.{static_name} is no longer empty; a list answered by a"
                    f' lazy field reader was mutated instead of written through its Mut()\\n"); exit(1); }}',
                    f"        return {self._node_name}.{static_name};",
                    "    }",
                )
            )
            if name in self._LAZY_READ_ONLY_FIELDS:
                continue
            lines.extend(
                (
                    "",
                    f"    /* `{name}` for mutation: allocated on first write. */",
                    f"    public {declaration.declared_type} {name}Mut() {{",
                    f"        if (self.{storage} != null) {{ return self.{storage}; }}",
                    f"        {declaration.declared_type} fresh = [];",
                    f"        self.{storage} = fresh;",
                    "        return fresh;",
                    "    }",
                )
            )
        lines.append("}")
        return "\n".join(lines) + "\n"

    # List fields converted to lazy storage. Renaming the backing field makes
    # the compiler name every site that still reads it directly, so a field is
    # added here only together with its call sites. Each name is the btrc
    # spelling of an ASDL sequence field; generation fails on any other name.
    _LAZY_LIST_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "segments",
            "captures",
            "cases",
            "bodyNodeList",
            "variants",
            "args",
            "entries",
            "parts",
            "values",
            "argNames",
            "interfaces",
            "names",
            "genericParams",
            "elements",
            "statements",
            "methods",
            "params",
            "genericArgs",
            "fields",
            "declarations",
            "members",
            "parentGenericArgs",
            "docComments",
            "workgroup",
            "requiresClauses",
            "ensuresClauses",
            "decorators",
            "forbids",
            "requiresCaller",
        }
    )

    # Lazy fields this compiler only ever reads. `Node.captures` is one: lambda
    # capture names are recomputed by CallableValueSemantics rather than stored
    # on the node, so emitting a mutator for it would be dead code. Move a name
    # out of here the moment a site needs to write it. `Node.docComments` is
    # another: the parser builds the whole side table and stores it once.
    _LAZY_READ_ONLY_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {"captures", "docComments", "requiresClauses", "ensuresClauses"}
    )

    def _lazy_list_names(self) -> frozenset[str]:
        """Lazy list fields, which only the source AST node carries."""

        return self._LAZY_LIST_FIELDS if self._node_name == "Node" else frozenset()

    def _validate_lazy_list_fields(self, declarations: tuple[_BtrcFieldDeclaration, ...], lazy: frozenset[str]) -> None:
        """Reject a lazy name that is not a generated ASDL list field."""

        if not lazy:
            return
        list_fields = frozenset(
            declaration.name for declaration in declarations if declaration.declared_type.startswith("Vector<")
        )
        unknown = sorted(lazy - list_fields)
        if unknown:
            raise GeneratedSourceError(
                f"{type(self).__name__}._LAZY_LIST_FIELDS names fields that are not ASDL list fields of "
                f"{self._node_name} in {self._schema_path}: " + ", ".join(unknown)
            )
        stray = sorted(self._LAZY_READ_ONLY_FIELDS - lazy)
        if stray:
            raise GeneratedSourceError(
                f"{type(self).__name__}._LAZY_READ_ONLY_FIELDS names fields missing from _LAZY_LIST_FIELDS: "
                + ", ".join(stray)
            )

    @staticmethod
    def _storage_name(name: str) -> str:
        return name + "Storage"

    def _lazy_shared_statics(
        self, declarations: tuple[_BtrcFieldDeclaration, ...], lazy: frozenset[str]
    ) -> dict[str, str]:
        names: dict[str, str] = {}
        for declaration in declarations:
            if declaration.name not in lazy or declaration.declared_type in names:
                continue
            suffix = "Nodes" if self._node_name in declaration.declared_type else "Strings"
            names[declaration.declared_type] = f"sharedEmpty{suffix}"
        return names

    def _to_pascal(self, name: str) -> str:
        return "".join(part[:1].upper() + part[1:] for part in name.split("_"))

    def _to_screaming_snake(self, name: str) -> str:
        result: list[str] = []
        for index, character in enumerate(name):
            if character.isupper() and index > 0:
                previous = name[index - 1]
                next_is_lower = index + 1 < len(name) and name[index + 1].islower()
                if previous.islower() or previous.isdigit() or (next_is_lower and previous.isupper()):
                    result.append("_")
            result.append(character.upper())
        return "".join(result)

    # The fat node's own tag. An ASDL field of this name takes the keyword
    # escape, so GpuStage.kind is `kind_` beside the node's `int kind`.
    _TAG_FIELD: ClassVar[str] = "kind"

    def _safe_name(self, name: str) -> str:
        return f"{name}_" if name in self._keywords or name == self._TAG_FIELD else name

    @staticmethod
    def _to_camel(name: str) -> str:
        """Respell one shared-spec name the way btrc source spells names."""

        # A trailing underscore is the keyword escape _safe_name added, not a
        # word separator: dropping it would spell a btrc keyword.
        escape = "_" * (len(name) - len(name.rstrip("_")))
        head, *rest = name.rstrip("_").split("_")
        body = head + "".join(part[:1].upper() + part[1:] for part in rest)
        return body + escape

    def _build_type_name_map(self) -> dict[str, str]:
        names = dict(self._BUILTIN_TYPES)
        for schema_type in self._schema.types:
            if schema_type.is_simple_enum:
                names[schema_type.name] = "int"
            elif schema_type.is_sum:
                names[schema_type.name] = self._to_pascal(schema_type.name)
            else:
                names[schema_type.name] = schema_type.constructors[0].name
        return names

    def _btrc_type(self, field: AsdlField) -> str:
        base = self._type_names.get(field.type_name, field.type_name)
        if field.is_sequence:
            return f"List<{base}>"
        return base

    def _fat_type(self, btrc_type: str) -> tuple[str, str]:
        if btrc_type in self._SCALAR_TYPES:
            return "scalar", btrc_type
        if btrc_type.startswith("List<"):
            inner = btrc_type[len("List<") : -1]
            if inner == "string":
                return "strlist", "Vector<string>"
            return "nodelist", f"Vector<{self._node_name}>"
        return "node", self._node_name

    def _variant_suffix(self, category: str, declared_type: str) -> str:
        if category == "scalar":
            return declared_type
        return {
            "node": "node",
            "nodelist": "node_list",
            "strlist": "string_list",
        }[category]

    def _backing_name(
        self,
        name: str,
        category: str,
        declared_type: str,
        conflicted: frozenset[str],
    ) -> str:
        if name not in conflicted:
            return name
        return f"{name}_{self._variant_suffix(category, declared_type)}"

    def _emit_node_kind_enum(self, lines: list[str]) -> None:
        lines.extend((f"enum {self._node_name}Kind {{", f"    {self._kind_prefix}NONE = 0,"))
        for schema_type in self._schema.types:
            if schema_type.is_simple_enum:
                continue
            for constructor in schema_type.constructors:
                lines.append(f"    {self._kind_prefix}{self._to_screaming_snake(constructor.name)},")
        lines.extend(("};", ""))

    def _emit_simple_enums(self, lines: list[str]) -> None:
        for schema_type in self._schema.types:
            if not schema_type.is_simple_enum:
                continue
            lines.append(f"enum {self._to_pascal(schema_type.name)} {{")
            last_index = len(schema_type.constructors) - 1
            for index, constructor in enumerate(schema_type.constructors):
                comma = "," if index < last_index else ""
                lines.append(f"    {self._to_screaming_snake(constructor.name)} = {index}{comma}")
            lines.extend(("};", ""))

    def _build_declarations(self) -> tuple[_BtrcFieldDeclaration, ...]:
        constructors: list[_BtrcConstructorPlan] = []
        for schema_type in self._schema.types:
            if schema_type.is_simple_enum:
                continue
            for constructor in schema_type.constructors:
                constructors.append(
                    _BtrcConstructorPlan(
                        constructor,
                        constructor.fields + schema_type.attributes,
                    )
                )

        seen: dict[str, set[tuple[str, str]]] = {}
        for plan in constructors:
            for field in plan.fields:
                category, declared_type = self._fat_type(self._btrc_type(field))
                seen.setdefault(self._safe_name(field.name), set()).add((category, declared_type))
        conflicted = frozenset(name for name, uses in seen.items() if len(uses) > 1)

        optional_strings: dict[str, list[bool]] = {}
        for plan in constructors:
            for field in plan.fields:
                category, declared_type = self._fat_type(self._btrc_type(field))
                if category == "scalar" and declared_type == "string":
                    optional_strings.setdefault(self._safe_name(field.name), []).append(field.is_optional)
        nullable_strings = frozenset(
            name for name, flags in optional_strings.items() if all(flags) and name not in conflicted
        )

        declarations: dict[str, tuple[str, str]] = {}
        declaration_order: list[str] = []
        initializers = {
            "int": "0",
            "bool": "false",
            "string": '""',
            "double": "0.0",
            f"Vector<{self._node_name}>": "[]",
            "Vector<string>": "[]",
            self._node_name: "null",
        }
        for plan in constructors:
            for field in plan.fields:
                name = self._safe_name(field.name)
                category, declared_type = self._fat_type(self._btrc_type(field))
                backing_name = self._backing_name(name, category, declared_type, conflicted)
                is_optional_string = backing_name in nullable_strings
                if backing_name not in declarations:
                    if is_optional_string:
                        declarations[backing_name] = ("string?", "null")
                    else:
                        declarations[backing_name] = (
                            declared_type,
                            initializers[declared_type],
                        )
                    declaration_order.append(backing_name)
        # Disambiguation above runs on the spec's own names; the btrc
        # spelling is applied once at the end so the two never diverge.
        spelled = {name: self._to_camel(name) for name in declaration_order}
        collisions = sorted({name for name in spelled.values() if list(spelled.values()).count(name) > 1})
        if collisions:
            raise GeneratedSourceError("ASDL field names collide when spelled for btrc: " + ", ".join(collisions))
        return tuple(_BtrcFieldDeclaration(spelled[name], *declarations[name]) for name in declaration_order)


class BtrcCanonicalRendererContract:
    """Verify that the handwritten canonical renderer exhausts the ASDL data."""

    _NODE_KIND = re.compile(r"^    (NK_[A-Z0-9_]+)(?: = 0)?,?$", re.MULTILINE)
    _NODE_FIELD = re.compile(
        r"^    public (?P<type>[^;]+) (?P<name>[A-Za-z_][A-Za-z0-9_]*);$",
        re.MULTILINE,
    )
    _RENDER_BRANCH = re.compile(r"(?:if|else if) \(node\.kind == (?P<kind>NK_[A-Z0-9_]+)\) \{")
    _RENDERED_NAME = re.compile(r'string out = "\((?P<name>[A-Za-z0-9_]+)";')
    _RENDERED_FIELD = re.compile(
        r'"(?P<label>[A-Za-z_][A-Za-z0-9_]*)=" \+ '
        r"self\.(?P<formatter>canon[A-Za-z0-9_]+)\("
        r"node\.(?P<backing>[A-Za-z_][A-Za-z0-9_]*)"
    )
    _FORMATTER_BY_TYPE: ClassVar[dict[str, str]] = {
        "int": "canonInt",
        "bool": "canonBool",
        "string": "canonStr",
        "string?": "canonOptStr",
        "double": "canonFloat",
        "Node": "canonNode",
        "Vector<Node>": "canonNodeList",
        "Vector<string>": "canonStrList",
    }

    def __init__(self, schema: AsdlModule, generated_node: str):
        self._schema = schema
        self._generated_node = generated_node

    def verify(self, renderer_source: str) -> None:
        """Reject missing constructors, fields, or type-incompatible formatters."""

        renderer = self._renderer_class(renderer_source)
        constructors = self._rendered_constructors()
        expected_kinds = tuple(kind for kind in self._NODE_KIND.findall(self._generated_node) if kind != "NK_NONE")
        branches = tuple(self._RENDER_BRANCH.finditer(renderer))
        actual_kinds = tuple(branch.group("kind") for branch in branches)
        if actual_kinds != expected_kinds:
            self._mismatch("constructor branches", expected_kinds, actual_kinds)
        if len(branches) != len(constructors):
            raise GeneratedSourceError("AstCanonicalRenderer constructor count differs from ast.asdl")

        node_fields = {
            match.group("name"): match.group("type") for match in self._NODE_FIELD.finditer(self._generated_node)
        }
        # A lazy list field keeps nullable storage and is read through an
        # accessor named for the field, which is what the renderer calls.
        for name, declared in list(node_fields.items()):
            if name.endswith("Storage") and declared.endswith("?"):
                node_fields.setdefault(name[: -len("Storage")], declared[:-1])
        for index, (constructor, fields) in enumerate(constructors):
            start = branches[index].end()
            end = branches[index + 1].start() if index + 1 < len(branches) else len(renderer)
            body = renderer[start:end]
            rendered_name = self._RENDERED_NAME.search(body)
            if rendered_name is None or rendered_name.group("name") != constructor.name:
                actual = None if rendered_name is None else rendered_name.group("name")
                self._mismatch(
                    f"{branches[index].group('kind')} display name",
                    (constructor.name,),
                    (() if actual is None else (actual,)),
                )

            rendered_fields = tuple(self._RENDERED_FIELD.finditer(body))
            expected_labels = tuple(field.name for field in fields)
            actual_labels = tuple(field.group("label") for field in rendered_fields)
            if actual_labels != expected_labels:
                self._mismatch(
                    f"{constructor.name} rendered fields",
                    expected_labels,
                    actual_labels,
                )
            for rendered_field in rendered_fields:
                backing = rendered_field.group("backing")
                declared_type = node_fields.get(backing)
                expected_formatter = self._FORMATTER_BY_TYPE.get(declared_type or "")
                actual_formatter = rendered_field.group("formatter")
                if expected_formatter != actual_formatter:
                    raise GeneratedSourceError(
                        "AstCanonicalRenderer field formatter mismatch: "
                        f"{constructor.name}.{rendered_field.group('label')} uses "
                        f"{actual_formatter} for Node.{backing} ({declared_type!r}); "
                        f"expected {expected_formatter!r}"
                    )

    def _renderer_class(self, source: str) -> str:
        marker = "class AstCanonicalRenderer {"
        _, found, remainder = source.partition(marker)
        if not found:
            raise GeneratedSourceError("missing handwritten AstCanonicalRenderer")
        renderer, separator, _ = remainder.partition("\nclass TypeIdentity {")
        if not separator:
            raise GeneratedSourceError("AstCanonicalRenderer must remain a cohesive owner before TypeIdentity")
        if "public string render(Node node)" not in renderer:
            raise GeneratedSourceError("AstCanonicalRenderer must expose render(Node)")
        return renderer

    def _rendered_constructors(
        self,
    ) -> tuple[tuple[AsdlConstructor, tuple[AsdlField, ...]], ...]:
        constructors: list[tuple[AsdlConstructor, tuple[AsdlField, ...]]] = []
        for schema_type in self._schema.types:
            is_simple_enum = len(schema_type.constructors) > 1 and all(
                not constructor.fields for constructor in schema_type.constructors
            )
            if is_simple_enum:
                continue
            for constructor in schema_type.constructors:
                constructors.append((constructor, constructor.fields + schema_type.attributes))
        return tuple(constructors)

    def _mismatch(
        self,
        subject: str,
        expected: tuple[str, ...],
        actual: tuple[str, ...],
    ) -> None:
        raise GeneratedSourceError(
            f"AstCanonicalRenderer {subject} differ from ast.asdl: expected {expected!r}, got {actual!r}"
        )


class NativeAbiCatalogGenerator:
    """Generate the same native semantic model for both compiler frontends."""

    def __init__(self, repository_root: Path):
        self._repository_root = repository_root

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        schema_path = "src/language/native_abi.asdl"
        schema = AsdlSchemaParser((self._repository_root / schema_path).read_text(encoding="utf-8")).parse()
        grammar = GrammarRepository(str(self._repository_root / "src/language/grammar.ebnf")).load()
        python_path = PurePosixPath("src/compiler/python/abi/native_generated.py")
        btrc_path = PurePosixPath("src/compiler/btrc/generated/native_abi/Models.btrc")
        python = PythonAstRenderer(
            schema, schema_path=schema_path, description="Native header semantic data for BTRC."
        ).render()
        btrc = BtrcAstRenderer(
            schema, grammar.keywords, node_name="NativeNode", kind_prefix="NNK_", schema_path=schema_path
        ).render()
        return (
            GeneratedArtifact(python_path, python.encode("utf-8")),
            GeneratedArtifact(btrc_path, GeneratedSourceStyle.format_btrc(btrc, btrc_path)),
        )


class AstCatalogGenerator:
    """Own the ASDL input and both generated compiler AST artifacts."""

    _PYTHON_OUTPUT = PurePosixPath("src/compiler/python/syntax/ast/generated.py")
    _SELFHOST_OUTPUT = PurePosixPath("src/compiler/btrc/generated/ast/Node.btrc")
    _SELFHOST_RENDERER = PurePosixPath("src/compiler/btrc/syntax/Identity.btrc")

    def __init__(self, repository_root: Path):
        self._repository_root = repository_root

    def artifacts(self) -> tuple[GeneratedArtifact, ...]:
        schema_path = self._repository_root / "src/language/ast.asdl"
        schema = AsdlSchemaParser(schema_path.read_text(encoding="utf-8")).parse()
        grammar = GrammarRepository(str(self._repository_root / "src/language/grammar.ebnf")).load()
        selfhost = BtrcAstRenderer(schema, grammar.keywords).render()
        renderer_path = self._repository_root.joinpath(*self._SELFHOST_RENDERER.parts)
        BtrcCanonicalRendererContract(schema, selfhost).verify(renderer_path.read_text(encoding="utf-8"))
        return (
            GeneratedArtifact(
                path=self._PYTHON_OUTPUT,
                content=PythonAstRenderer(schema).render().encode("utf-8"),
            ),
            GeneratedArtifact(
                path=self._SELFHOST_OUTPUT,
                content=GeneratedSourceStyle.format_btrc(selfhost, self._SELFHOST_OUTPUT),
            ),
        )
