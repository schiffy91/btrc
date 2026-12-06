"""Hover resolution and rendering."""

from __future__ import annotations

from lsprotocol import types as lsp

from src.compiler.python.analyzer.program import ClassInfo
from src.compiler.python.syntax.ast.generated import (
    CallExpr,
    FieldDecl,
    FunctionDecl,
    Identifier,
    MethodDecl,
    NewExpr,
    PropertyDecl,
    VarDeclStmt,
)
from src.compiler.python.syntax.tokens import Token, TokenKind
from src.devex.lsp.analysis.document import DocumentAnalysis
from src.devex.lsp.analysis.resolution import SemanticResolver
from src.devex.lsp.catalog.builtins import BuiltinCatalog


class HoverProvider:
    """Hover resolution and rendering.

    A declaration's hover is its signature, where it belongs, and its ``///``
    documentation with the platform caveats in force on it, read from the
    source the analysis parsed. Keywords and the members and functions the
    language defines without source take their text from the catalog.
    """

    def __init__(self, catalog: BuiltinCatalog, resolver: SemanticResolver, navigation) -> None:
        self.catalog = catalog
        self.resolver = resolver
        self.navigation = navigation
        self.keyword_docs = {keyword.name: keyword.doc for keyword in catalog.keywords}
        for type_name in catalog.type_names:
            if type_name in self.keyword_docs:
                continue
            members = catalog.members(type_name)
            methods = [member.name for member in members if member.kind == "method"]
            fields = [member.name for member in members if member.kind == "field"]
            parts = []
            if fields:
                parts.append("Fields: " + ", ".join(fields))
            if methods:
                preview = methods[:6]
                suffix = ", ..." if len(methods) > 6 else ""
                parts.append("Methods: " + ", ".join(f"{name}()" for name in preview) + suffix)
            self.keyword_docs[type_name] = f"Built-in type `{type_name}`. " + ". ".join(parts) + "."

    @staticmethod
    def _documented(result: DocumentAnalysis, text: str, node: object) -> str:
        """``text`` followed by the documentation of ``node``, when it has any."""

        documentation = result.documentation.markdown(node)
        return f"{text}\n\n{documentation}" if documentation else text

    def _format_class_info(
        self, name: str, info: ClassInfo, class_table: dict[str, ClassInfo], result: DocumentAnalysis | None = None
    ) -> str:
        """Format hover content for a class: its declaration, documentation and members."""
        lines = [f"```btrc\nclass {name}"]
        if info.generic_params:
            lines[0] += f"<{', '.join(info.generic_params)}>"
        if info.parent:
            lines[0] += f" extends {info.parent}"
        lines[0] += "\n```"
        if info.fields:
            lines.append("\n**Fields:**")
            for fname, fdecl in info.fields.items():
                access = fdecl.access if isinstance(fdecl, FieldDecl) else "public"
                ftype = self.resolver.type_repr(fdecl.type, class_table) if isinstance(fdecl, FieldDecl) else "?"
                lines.append(f"- `{access} {ftype} {fname}`")
        if info.methods:
            lines.append("\n**Methods:**")
            for mname, mdecl in info.methods.items():
                if isinstance(mdecl, MethodDecl):
                    params = ", ".join(f"{self.resolver.type_repr(p.type, class_table)} {p.name}" for p in mdecl.params)
                    ret = self.resolver.type_repr(mdecl.return_type, class_table)
                    access = mdecl.access
                    lines.append(f"- `{access} {ret} {mname}({params})`")
        if info.constructor and isinstance(info.constructor, MethodDecl):
            params = ", ".join(
                f"{self.resolver.type_repr(p.type, class_table)} {p.name}" for p in info.constructor.params
            )
            lines.append(f"\n**Constructor:** `{name}({params})`")
        if result is not None:
            documentation = result.documentation.markdown(result.documentation.declaration(name))
            if documentation:
                lines.insert(1, f"\n{documentation}\n")
        return "\n".join(lines)

    @staticmethod
    def _effect_summary(declaration: object, label: str, result: DocumentAnalysis | None) -> str:
        """Render declared and inferred blocking/effect metadata for hover."""
        badges: list[str] = []
        if getattr(declaration, "is_realtime", False):
            badges.append("`@realtime`")
        if getattr(declaration, "ui_blocking", False):
            badges.append("`@ui(blocking)`")
        elif getattr(declaration, "is_ui", False):
            badges.append("`@ui`")
        declared_blocking = getattr(declaration, "ui_effect", "")
        if declared_blocking:
            badges.append(f"`@blocking({declared_blocking})`")
        elif result is not None and result.analyzed is not None and not getattr(declaration, "ui_blocking", False):
            inferred = result.analyzed.inferred_blocking_effects.get(label, "")
            if inferred:
                badges.append(f"`@blocking({inferred})` (inferred)")
        if getattr(declaration, "is_nothrow", False):
            badges.append("`@nothrow`")
        if getattr(declaration, "is_noalloc", False):
            badges.append("`@noalloc`")
        if getattr(declaration, "is_alloc_arena", False):
            badges.append("`@alloc(arena)`")
        return f"\n\nEffects: {', '.join(badges)}" if badges else ""

    def _format_method_info(
        self,
        class_name: str,
        method_name: str,
        mdecl: MethodDecl,
        class_table: dict[str, ClassInfo],
        result: DocumentAnalysis | None = None,
    ) -> str:
        """Format hover content for a method."""
        params = ", ".join(f"{self.resolver.type_repr(p.type, class_table)} {p.name}" for p in mdecl.params)
        ret = self.resolver.type_repr(mdecl.return_type, class_table)
        access = mdecl.access
        static = " (static)" if access == "class" else ""
        effects = self._effect_summary(mdecl, f"{class_name}.{method_name}", result)
        text = f"```btrc\n{access} {ret} {method_name}({params})\n```\nMethod of `{class_name}`{static}{effects}"
        return self._documented(result, text, mdecl) if result is not None else text

    def _format_field_info(
        self,
        class_name: str,
        field_name: str,
        fdecl: FieldDecl,
        class_table: dict[str, ClassInfo],
        result: DocumentAnalysis | None = None,
    ) -> str:
        """Format hover content for a field."""
        ftype = self.resolver.type_repr(fdecl.type, class_table)
        text = f"```btrc\n{fdecl.access} {ftype} {field_name}\n```\nField of `{class_name}`"
        return self._documented(result, text, fdecl) if result is not None else text

    def _format_function_info(
        self, function: FunctionDecl, class_table: dict[str, ClassInfo], result: DocumentAnalysis
    ) -> str:
        params = ", ".join(f"{self.resolver.type_repr(p.type, class_table)} {p.name}" for p in function.params)
        ret = self.resolver.type_repr(function.return_type, class_table)
        effects = self._effect_summary(function, function.name, result)
        return self._documented(result, f"```btrc\n{ret} {function.name}({params})\n```\nFunction{effects}", function)

    def get_hover_info(self, result: DocumentAnalysis, position: lsp.Position) -> lsp.Hover | None:
        """Return hover information for the token at the given position."""
        if not result.tokens or not result.is_current_at(position.line):
            return None
        tokens = self.resolver.nav_tokens(result)
        token = self.resolver.find_token_at_position(tokens, position, result.source)
        if token is None:
            return None
        content: str | None = None
        class_table = result.analyzed.class_table if result.analyzed else {}
        function_table = result.analyzed.function_table if result.analyzed else {}
        if token.value in class_table:
            content = self._format_class_info(token.value, class_table[token.value], class_table, result)
        elif token.value in self.keyword_docs:
            content = f"**`{token.value}`** — {self.keyword_docs[token.value]}"
        elif token.type == TokenKind.IDENT:
            content = self._try_member_hover(result, tokens, token, class_table)
            if content is None:
                content = self._try_variable_hover(result, token, class_table, position)
            if content is None:
                content = self._try_function_hover(result, token, function_table, class_table)
        if content is None:
            return None
        return lsp.Hover(contents=lsp.MarkupContent(kind=lsp.MarkupKind.Markdown, value=content))

    def _try_member_hover(
        self, result: DocumentAnalysis, tokens: list[Token], token: Token, class_table: dict[str, ClassInfo]
    ) -> str | None:
        """Try to resolve hover for a member access (obj.field or obj.method)."""
        if not tokens:
            return None
        token_idx = self.resolver.find_token_index(tokens, token)
        if token_idx is None or token_idx < 2:
            return None
        prev = tokens[token_idx - 1]
        if prev.value not in (".", "->", "?."):
            return None
        member_name = token.value
        target_type = self.resolver.resolve_chain_type(result, tokens, token_idx - 2, class_table)
        if target_type is None:
            receiver = tokens[token_idx - 2]
            method = self.catalog.static_method(receiver.value, member_name)
            if method is None or receiver.value in class_table:
                return None
            return self._catalog_hover(method, f"Static method of `{receiver.value}`")
        declared = self._declared_member_hover(
            result, self.catalog.base_type_name(target_type), member_name, class_table
        )
        if declared is not None and result.documentation.block(declared[1]) is not None:
            return declared[0]
        builtin = self.catalog.member(target_type, member_name)
        if builtin is not None:
            return self._catalog_hover(builtin, f"Built-in member of `{target_type}`")
        if declared is not None:
            return declared[0]
        cname = self.catalog.base_type_name(target_type)
        while cname and cname in class_table:
            cinfo = class_table[cname]
            if (
                member_name == "length"
                and cname in {"Array", "List", "Map", "Set", "Vector", "Bytes", "StringBuilder"}
                and "len" in cinfo.fields
            ):
                return f"```btrc\nint length\n```\nLength of `{cname}`"
            cname = cinfo.parent
        return None

    def _declared_member_hover(
        self, result: DocumentAnalysis, class_name: str, member_name: str, class_table: dict[str, ClassInfo]
    ) -> tuple[str, object] | None:
        """The hover of a member declared in source, inherited ones included, with its node."""

        cname = class_name
        while cname and cname in class_table:
            cinfo = class_table[cname]
            method = cinfo.methods.get(member_name)
            if isinstance(method, MethodDecl):
                return self._format_method_info(cname, member_name, method, class_table, result), method
            field = cinfo.fields.get(member_name) or cinfo.static_fields.get(member_name)
            if isinstance(field, FieldDecl):
                return self._format_field_info(cname, member_name, field, class_table, result), field
            prop = cinfo.properties.get(member_name)
            if isinstance(prop, PropertyDecl):
                ptype = self.resolver.type_repr(prop.type, class_table)
                text = f"```btrc\n{prop.access} {ptype} {member_name}\n```\nProperty of `{cname}`"
                return self._documented(result, text, prop), prop
            cname = cinfo.parent
        return None

    def _catalog_hover(self, member, context: str) -> str:
        """A member or function the catalog describes: its signature, its text, and where it comes from."""

        documentation = self.catalog.documentation(member)
        text = f"```btrc\n{self.catalog.signature(member)}\n```"
        return f"{text}\n{documentation}\n{context}" if documentation else f"{text}\n{context}"

    def _try_function_hover(
        self,
        result: DocumentAnalysis,
        token: Token,
        function_table: dict[str, FunctionDecl],
        class_table: dict[str, ClassInfo],
    ) -> str | None:
        """Hover for a call to, or the declaration of, a free function."""

        function = function_table.get(token.value)
        if isinstance(function, FunctionDecl):
            return self._format_function_info(function, class_table, result)
        builtin = self.catalog.function(token.value)
        if builtin is not None:
            return self._catalog_hover(builtin, "Built-in function")
        return None

    def _try_variable_hover(
        self,
        result: DocumentAnalysis,
        token: Token,
        class_table: dict[str, ClassInfo],
        position: lsp.Position | None = None,
    ) -> str | None:
        """Hover for the innermost variable definition visible at the cursor.

        Scope resolution is shared with go-to-definition/references via
        DefinitionMap.find_var_def — block ends are real closing-brace lines, so
        a variable never hovers outside its function or after its block ends.

        The displayed type prefers the analyzer-inferred type for this exact
        identifier (so a ``var`` shows its real inferred type, e.g. ``Vector<int>``)
        and falls back to the syntactic guess when the analyzer recorded nothing.
        """
        if not result.ast:
            return None
        dmap = self.navigation.definition_map(result)
        vd = dmap.find_var_def(token.value, token.line, token.col)
        if vd is None:
            return None
        inferred = self.navigation.type_at(result, position) if position is not None else None
        name = vd.name
        if vd.kind == "param":
            type_str = (
                self.resolver.type_repr(inferred, class_table)
                if inferred is not None
                else self.resolver.type_repr(getattr(vd.node, "type", None), class_table)
            )
            return f"```btrc\n{type_str} {name}\n```\nParameter of `{vd.owner}`"
        if vd.kind in ("local", "cfor") and isinstance(vd.node, VarDeclStmt):
            type_str = (
                self.resolver.type_repr(inferred, class_table)
                if inferred is not None
                else self._infer_var_type(vd.node, class_table)
            )
            ctx = "Local variable" if vd.kind == "local" else "Loop variable"
            return f"```btrc\n{type_str} {name}\n```\n{ctx}"
        if vd.kind == "loop":
            return f"```btrc\nvar {name}\n```\nLoop variable"
        if vd.kind == "loop_key":
            return f"```btrc\nvar {name}\n```\nLoop variable (key)"
        if vd.kind == "parallel":
            return f"```btrc\nvar {name}\n```\nParallel loop variable"
        if vd.kind == "catch":
            return f"```btrc\nstring {name}\n```\nCatch variable"
        return None

    def _infer_var_type(self, stmt: VarDeclStmt, class_table: dict[str, ClassInfo]) -> str:
        """Infer a type string for a VarDeclStmt."""
        if stmt.type:
            return self.resolver.type_repr(stmt.type, class_table)
        if isinstance(stmt.initializer, CallExpr):
            callee = stmt.initializer.callee
            if isinstance(callee, Identifier):
                return callee.name
        if isinstance(stmt.initializer, NewExpr):
            if stmt.initializer.type:
                return self.resolver.type_repr(stmt.initializer.type, class_table)
        return "var"
