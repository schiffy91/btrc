"""Validated builtin declarations used by language-server features."""

from __future__ import annotations

from src.devex.lsp.catalog.generated import (
    BUILTIN_FUNCTIONS,
    KEYWORDS,
    MEMBER_TABLES,
    OPERATORS,
    STDLIB_STATIC_METHODS,
    BuiltinMemberSpec,
    KeywordSpec,
)


class BuiltinCatalog:
    """Own immutable indexes over the generated builtin declaration data."""

    def __init__(self) -> None:
        self._members = {name: tuple(members) for name, members in MEMBER_TABLES}
        self._static_methods = {name: tuple(methods) for name, methods in STDLIB_STATIC_METHODS}
        self._functions = {function.name: function for function in BUILTIN_FUNCTIONS}
        self._keywords = {keyword.name: keyword for keyword in KEYWORDS}
        self._operators: dict[str, frozenset[str]] = {}
        for operator, role in OPERATORS:
            self._operators[role] = self._operators.get(role, frozenset()) | {operator}

    @property
    def type_names(self) -> frozenset[str]:
        return frozenset(self._members)

    @property
    def static_class_names(self) -> tuple[str, ...]:
        return tuple(self._static_methods)

    @property
    def keywords(self) -> tuple[KeywordSpec, ...]:
        """Every keyword of the grammar, with its editor role and documentation."""

        return tuple(self._keywords.values())

    @property
    def type_keywords(self) -> frozenset[str]:
        """The keywords that name a type (``int``, ``string``, ...)."""

        return frozenset(name for name, keyword in self._keywords.items() if keyword.role == "type")

    def keyword(self, name: str) -> KeywordSpec | None:
        return self._keywords.get(name)

    def operators(self, role: str) -> frozenset[str]:
        """The grammar's operators with one editor role: "assignment", "accessor", ..."""

        return self._operators.get(role, frozenset())

    @staticmethod
    def base_type_name(type_name: str) -> str:
        raw = type_name.strip()
        while raw.endswith(("?", "*")):
            raw = raw[:-1].strip()
        depth = 0
        for index, char in enumerate(raw):
            if char == "<":
                if depth == 0:
                    return raw[:index].strip()
                depth += 1
            elif char == ">":
                depth -= 1
        return raw

    def members(self, type_name: str) -> tuple[BuiltinMemberSpec, ...]:
        return self._members.get(self.base_type_name(type_name), ())

    def member(self, type_name: str, member_name: str) -> BuiltinMemberSpec | None:
        return next((member for member in self.members(type_name) if member.name == member_name), None)

    def hover_markdown(self, type_name: str, member_name: str) -> str | None:
        member = self.member(type_name, member_name)
        if member is None:
            return None
        documentation = self.documentation(member)
        return f"```btrc\n{self.signature(member)}\n```" + (f"\n{documentation}" if documentation else "")

    @staticmethod
    def documentation(member: BuiltinMemberSpec) -> str:
        """A member's text; "" for a stdlib member still undocumented, whose text is its own name."""

        return "" if member.doc == member.name else member.doc

    @staticmethod
    def signature(member: BuiltinMemberSpec) -> str:
        """The declaration of one member or function, as btrc spells it."""

        if member.kind == "field":
            return f"{member.return_type} {member.name}"
        parameters = ", ".join(f"{type_name} {name}" for type_name, name in member.params)
        return f"{member.return_type} {member.name}({parameters})"

    def signature_parameters(self, type_name: str, method_name: str) -> tuple[tuple[str, str], ...] | None:
        member = self.member(type_name, method_name)
        return None if member is None or member.kind == "field" else member.params

    def static_methods(self, class_name: str) -> tuple[BuiltinMemberSpec, ...] | None:
        return self._static_methods.get(class_name)

    def static_method(self, class_name: str, method_name: str) -> BuiltinMemberSpec | None:
        return next((method for method in self._static_methods.get(class_name, ()) if method.name == method_name), None)

    def static_signature(self, class_name: str, method_name: str) -> tuple[tuple[str, str], ...] | None:
        method = self.static_method(class_name, method_name)
        return None if method is None else method.params

    def function(self, name: str) -> BuiltinMemberSpec | None:
        return self._functions.get(name)

    def function_signature(self, name: str) -> tuple[str, tuple[tuple[str, str], ...]] | None:
        function = self._functions.get(name)
        return None if function is None else (function.return_type, function.params)
