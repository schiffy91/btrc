"""Completion ownership for grammar, snippets, types, and member access."""

from __future__ import annotations

import re

from lsprotocol import types as lsp

from src.compiler.python.analyzer.program import ClassInfo
from src.compiler.python.syntax.ast.generated import FieldDecl, MethodDecl, PropertyDecl
from src.compiler.python.syntax.tokens import Token, TokenKind
from src.devex.lsp.analysis.document import DocumentAnalysis
from src.devex.lsp.analysis.resolution import LexicalScopeIndex, SemanticResolver
from src.devex.lsp.catalog.builtins import BuiltinCatalog
from src.devex.lsp.catalog.generated import BuiltinMemberSpec
from src.devex.lsp.workspace.documentation import DocumentationIndex

_SNIPPETS = (
    (
        "class",
        "class ... { ... }",
        "Class with constructor",
        "class ${1:ClassName} {\n\tpublic ${2:int} ${3:field};\n\n\tpublic ${1:ClassName}(${2:int} ${3:field}) {\n\t\tself.${3:field} = ${3:field};\n\t}\n\n\t$0\n}",
    ),
    ("for in", "for ... in range(...) { ... }", "For-in loop with range", "for ${1:i} in range(${2:n}) {\n\t$0\n}"),
    (
        "for in collection",
        "for ... in collection { ... }",
        "For-in loop over a collection",
        "for ${1:item} in ${2:collection} {\n\t$0\n}",
    ),
    ("try", "try { ... } catch(e) { ... }", "Try/catch block", "try {\n\t$1\n} catch(${2:e}) {\n\t$0\n}"),
    ("if", "if (...) { ... }", "If statement", "if (${1:condition}) {\n\t$0\n}"),
    ("if else", "if (...) { ... } else { ... }", "If/else statement", "if (${1:condition}) {\n\t$2\n} else {\n\t$0\n}"),
    ("while", "while (...) { ... }", "While loop", "while (${1:condition}) {\n\t$0\n}"),
    (
        "public method",
        "public ... method(...) { ... }",
        "Public method declaration",
        "public ${1:void} ${2:methodName}(${3:}) {\n\t$0\n}",
    ),
)
_MEMBER_ACCESS_RE = re.compile(
    "([A-Za-z_]\\w*(?:\\s*(?:\\?\\.|->|\\.)\\s*[A-Za-z_]\\w*)*)\\s*(?:\\?\\.|->|\\.)\\s*(?:[A-Za-z_]\\w*)?\\s*$"
)


class CompletionProvider:
    """Completion ownership for grammar, snippets, types, and member access."""

    def __init__(self, catalog: BuiltinCatalog, resolver: SemanticResolver) -> None:
        self.catalog = catalog
        self.resolver = resolver
        self._accessors = catalog.operators("accessor")

    def keyword_completions(self) -> list[lsp.CompletionItem]:
        """The grammar's keywords that are not type names, each with its catalog text."""
        return [
            lsp.CompletionItem(
                label=keyword.name,
                kind=lsp.CompletionItemKind.Keyword,
                detail=keyword.doc,
                insert_text=keyword.name,
            )
            for keyword in sorted(self.catalog.keywords, key=lambda keyword: keyword.name)
            if keyword.role != "type"
        ]

    def type_completions(self) -> list[lsp.CompletionItem]:
        """The type keywords, then the built-in types the catalog describes."""
        types = [
            (keyword.name, keyword.doc)
            for keyword in sorted(self.catalog.keywords, key=lambda keyword: keyword.name)
            if keyword.role == "type"
        ]
        keywords = {name for name, _doc in types}
        types.extend(
            (name, f"Built-in type: {name}") for name in sorted(self.catalog.type_names) if name not in keywords
        )
        return [
            lsp.CompletionItem(label=name, kind=lsp.CompletionItemKind.Class, detail=doc, insert_text=name)
            for name, doc in types
        ]

    def snippet_completions(self) -> list[lsp.CompletionItem]:
        return [
            lsp.CompletionItem(
                label=label,
                kind=lsp.CompletionItemKind.Snippet,
                detail=doc,
                insert_text=body,
                insert_text_format=lsp.InsertTextFormat.Snippet,
                filter_text=filter_text,
            )
            for label, filter_text, doc, body in _SNIPPETS
        ]

    def class_name_completions(self, class_table: dict[str, ClassInfo]) -> list[lsp.CompletionItem]:
        items: list[lsp.CompletionItem] = []
        for name, info in class_table.items():
            detail = f"class {name}"
            if info.generic_params:
                detail += f"<{', '.join(info.generic_params)}>"
            if info.parent:
                detail += f" extends {info.parent}"
            items.append(
                lsp.CompletionItem(label=name, kind=lsp.CompletionItemKind.Class, detail=detail, insert_text=name)
            )
        return items

    def general_completions(self, class_table: dict[str, ClassInfo]) -> list[lsp.CompletionItem]:
        items = self.keyword_completions() + self.type_completions() + self.snippet_completions()
        items.extend(self.class_name_completions(class_table))
        for name in self.catalog.static_class_names:
            if name not in class_table:
                items.append(
                    lsp.CompletionItem(
                        label=name, kind=lsp.CompletionItemKind.Class, detail=f"stdlib class {name}", insert_text=name
                    )
                )
        return items

    @staticmethod
    def _markdown(text: str) -> lsp.MarkupContent | None:
        return lsp.MarkupContent(kind=lsp.MarkupKind.Markdown, value=text) if text else None

    def _builtin_member_items(self, members: tuple[BuiltinMemberSpec, ...]) -> list[lsp.CompletionItem]:
        items: list[lsp.CompletionItem] = []
        for member in members:
            documentation = self.catalog.documentation(member) or None
            if member.kind == "field":
                items.append(
                    lsp.CompletionItem(
                        label=member.name,
                        kind=lsp.CompletionItemKind.Field,
                        detail=f"{member.return_type} (field)",
                        documentation=documentation,
                        insert_text=member.name,
                    )
                )
                continue
            items.append(
                lsp.CompletionItem(
                    label=member.name,
                    kind=lsp.CompletionItemKind.Method,
                    detail=self.catalog.signature(member),
                    documentation=documentation,
                    insert_text=f"{member.name}($1)$0",
                    insert_text_format=lsp.InsertTextFormat.Snippet,
                )
            )
        return items

    def _documentation(
        self, documentation: DocumentationIndex | None, node: object, context: str
    ) -> str | lsp.MarkupContent:
        """A member's ``///`` documentation and caveats, then where it belongs."""

        text = documentation.markdown(node, examples=False) if documentation is not None else ""
        return self._markdown(f"{text}\n\n{context}") if text else context

    def _field_item(
        self, class_name: str, name: str, field: FieldDecl, documentation: DocumentationIndex | None = None
    ) -> lsp.CompletionItem:
        return lsp.CompletionItem(
            label=name,
            kind=lsp.CompletionItemKind.Field,
            detail=f"{field.access} {self.resolver.type_repr(field.type)} {name}",
            documentation=self._documentation(documentation, field, f"Field of {class_name}"),
            insert_text=name,
        )

    def _method_item(
        self, class_name: str, name: str, method: MethodDecl, documentation: DocumentationIndex | None = None
    ) -> lsp.CompletionItem:
        params = ", ".join(f"{self.resolver.type_repr(param.type)} {param.name}" for param in method.params)
        static = " (static)" if method.access == "class" else ""
        return lsp.CompletionItem(
            label=name,
            kind=lsp.CompletionItemKind.Method,
            detail=f"{method.access} {self.resolver.type_repr(method.return_type)} {name}({params}){static}",
            documentation=self._documentation(documentation, method, f"Method of {class_name}"),
            insert_text=f"{name}($1)$0",
            insert_text_format=lsp.InsertTextFormat.Snippet,
        )

    def _property_item(
        self, class_name: str, name: str, prop: PropertyDecl, documentation: DocumentationIndex | None = None
    ) -> lsp.CompletionItem:
        accessors = ", ".join(
            (accessor for accessor, present in (("get", prop.has_getter), ("set", prop.has_setter)) if present)
        )
        return lsp.CompletionItem(
            label=name,
            kind=lsp.CompletionItemKind.Property,
            detail=f"{prop.access} {self.resolver.type_repr(prop.type)} {name} ({accessors})",
            documentation=self._documentation(documentation, prop, f"Property of {class_name}"),
            insert_text=name,
        )

    def class_member_items(
        self,
        class_name: str,
        class_table: dict[str, ClassInfo],
        *,
        static_only: bool,
        documentation: DocumentationIndex | None = None,
    ) -> list[lsp.CompletionItem]:
        """Build inherited live-class members for one access mode."""
        items: list[lsp.CompletionItem] = []
        seen: set[str] = set()
        current = class_name
        while current and current in class_table:
            info = class_table[current]
            fields = info.static_fields if static_only else info.fields
            for name, field in fields.items():
                if name in seen or not isinstance(field, FieldDecl):
                    continue
                items.append(self._field_item(current, name, field, documentation))
                seen.add(name)
            for name, prop in info.properties.items():
                if name in seen or not isinstance(prop, PropertyDecl):
                    continue
                if (prop.access == "class") != static_only:
                    continue
                items.append(self._property_item(current, name, prop, documentation))
                seen.add(name)
            for name, method in info.methods.items():
                if name in seen or not isinstance(method, MethodDecl) or method is info.constructor:
                    continue
                is_static = method.access == "class"
                if is_static != static_only:
                    continue
                items.append(self._method_item(current, name, method, documentation))
                seen.add(name)
            current = info.parent
        return items

    def _static_method_items(self, class_name: str, methods: tuple[BuiltinMemberSpec, ...]) -> list[lsp.CompletionItem]:
        items: list[lsp.CompletionItem] = []
        for method in methods:
            text = self.catalog.documentation(method)
            context = f"Static method of {class_name}"
            items.append(
                lsp.CompletionItem(
                    label=method.name,
                    kind=lsp.CompletionItemKind.Method,
                    detail=self.catalog.signature(method),
                    documentation=f"{text}\n\n{context}" if text else context,
                    insert_text=f"{method.name}($1)$0",
                    insert_text_format=lsp.InsertTextFormat.Snippet,
                )
            )
        return items

    def static_completions(
        self, class_name: str, class_table: dict[str, ClassInfo], documentation: DocumentationIndex | None = None
    ) -> list[lsp.CompletionItem]:
        """Return static members; a live class shadows generated stdlib metadata."""
        if class_name in class_table:
            return self.class_member_items(class_name, class_table, static_only=True, documentation=documentation)
        methods = self.catalog.static_methods(class_name) or ()
        return self._static_method_items(class_name, methods)

    def members_for_type(
        self, type_name: str, class_table: dict[str, ClassInfo], documentation: DocumentationIndex | None = None
    ) -> list[lsp.CompletionItem]:
        """Return instance members, merging compiler intrinsics without duplicates."""
        items = (
            self.class_member_items(type_name, class_table, static_only=False, documentation=documentation)
            if type_name in class_table
            else []
        )
        seen = {item.label for item in items}
        base_name = self.catalog.base_type_name(type_name)
        if (
            base_name in {"Array", "List", "Map", "Set", "Vector", "Bytes", "StringBuilder"}
            and "length" not in seen
            and base_name in class_table
            and "len" in class_table[base_name].fields
        ):
            items.append(
                lsp.CompletionItem(
                    label="length",
                    kind=lsp.CompletionItemKind.Property,
                    detail="int length (get)",
                    documentation=f"Length of {base_name}",
                    insert_text="length",
                )
            )
            seen.add("length")
        for item in self._builtin_member_items(self.catalog.members(type_name)):
            if item.label not in seen:
                items.append(item)
                seen.add(item.label)
        return items

    def get_completions(self, result: DocumentAnalysis, position: lsp.Position) -> list[lsp.CompletionItem]:
        """Compute completion items at a document position."""
        position = result.text.source_position(position)
        class_table = result.analyzed.class_table if result.analyzed else {}
        token_items = self._dot_completions_from_tokens(result, position, class_table)
        if token_items is not None:
            return token_items
        match = _MEMBER_ACCESS_RE.search(self.resolver.get_text_before_cursor(result.source, position))
        if match:
            return self._dot_completions(result, match.group(1), position, class_table)
        return self.general_completions(class_table)

    def _dot_completions_from_tokens(
        self, result: DocumentAnalysis, position: lsp.Position, class_table: dict[str, ClassInfo]
    ) -> list[lsp.CompletionItem] | None:
        if not result.tokens or result.line_changed_since_snapshot(position.line):
            return None
        tokens = self.resolver.nav_tokens(result)
        access_idx = self._access_token_before_cursor(tokens, position)
        if access_idx is None or access_idx < 1:
            return None
        owner_idx = access_idx - 1
        resolved = self.resolver.resolve_chain(result, tokens, owner_idx, class_table)
        documentation = result.documentation
        if resolved is not None:
            if resolved.direct_type_reference:
                return self.static_completions(resolved.type_name, class_table, documentation)
            return self.members_for_type(resolved.type_name, class_table, documentation)
        owner = tokens[owner_idx]
        if self._is_simple_receiver(tokens, owner_idx) and self.catalog.static_methods(owner.value) is not None:
            return self.static_completions(owner.value, class_table, documentation)
        return []

    def _access_token_before_cursor(self, tokens: list[Token], position: lsp.Position) -> int | None:
        """Find access punctuation immediately before an optional partial member."""
        line = position.line + 1
        caret_col = position.character + 1
        for index, token in enumerate(tokens):
            if token.line != line or token.type not in (TokenKind.IDENT, TokenKind.SELF):
                continue
            token_end = token.col + len(token.value)
            if token.col <= caret_col <= token_end and index > 0:
                if tokens[index - 1].value in self._accessors:
                    return index - 1
        latest: tuple[int, int] | None = None
        for index, token in enumerate(tokens):
            if token.line != line or token.value not in self._accessors:
                continue
            token_end = token.col + len(token.value)
            if token_end <= caret_col and (latest is None or token_end > latest[1]):
                latest = (index, token_end)
        if latest is None:
            return None
        access_idx, access_end = latest
        for token in tokens[access_idx + 1 :]:
            if token.line != line:
                continue
            if token.col < caret_col and token.col >= access_end:
                return None
        return access_idx

    def _is_simple_receiver(self, tokens: list[Token], index: int) -> bool:
        if index < 0 or index >= len(tokens) or tokens[index].value == ")":
            return False
        return index < 1 or tokens[index - 1].value not in self._accessors

    def _dot_completions(
        self, result: DocumentAnalysis, receiver: str, position: lsp.Position, class_table: dict[str, ClassInfo]
    ) -> list[lsp.CompletionItem]:
        """Resolve a live-text receiver during the analysis debounce window."""
        parts = re.split("\\s*(?:\\?\\.|->|\\.)\\s*", receiver.strip())
        head, hops = (parts[0], parts[1:])
        current_type = self._resolve_var_type(result, head, position)
        receiver_is_type = False
        if not hops and current_type is None:
            if head in class_table or self.catalog.static_methods(head) is not None:
                return self.static_completions(head, class_table, result.documentation)
        if current_type is None and head in class_table:
            current_type = head
            receiver_is_type = True
        for hop in hops:
            if current_type is None:
                return []
            current_type = self.resolver.resolve_member_type(
                current_type, hop, class_table, static_access=receiver_is_type
            )
            receiver_is_type = False
        return self.members_for_type(current_type, class_table, result.documentation) if current_type else []

    def _resolve_var_type(self, result: DocumentAnalysis, var_name: str, position: lsp.Position) -> str | None:
        if not result.ast:
            return None
        line = position.line + 1
        if var_name == "self":
            decls = self.resolver.active_decls(result)
            return LexicalScopeIndex.find_enclosing_class_from_source(
                decls, self.resolver.structural_source(result), position.line
            ) or LexicalScopeIndex.find_enclosing_class(decls, line)
        class_table = result.analyzed.class_table if result.analyzed else {}
        return self.resolver.resolve_variable_type(
            var_name,
            self.resolver.active_decls(result),
            class_table,
            line,
            result=result,
            cursor_col=position.character + 1,
        )

    def _class_member_items(self, class_name: str, info: ClassInfo) -> list[lsp.CompletionItem]:
        return self.class_member_items(class_name, {class_name: info}, static_only=False)

    def _static_completions(self, class_name: str, class_table: dict[str, ClassInfo]) -> list[lsp.CompletionItem]:
        return self.static_completions(class_name, class_table)

    def _members_for_type(self, type_base: str, class_table: dict[str, ClassInfo]) -> list[lsp.CompletionItem]:
        return self.members_for_type(type_base, class_table)
