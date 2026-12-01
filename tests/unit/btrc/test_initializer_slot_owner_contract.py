"""Every brace element reaches its record member through the initializer-slot owner (C2).

Anonymous members are one positional slot, unnamed bit-fields take none and
designators choose a member out of order, so pairing ``elements[i]`` with the
record's ``fields[i]`` is wrong once those forms parse (docs/design/
c-compatibility.md, "Shared owners"). Python ``TypeSystem.plan_initializer_slots``
and btrc ``SemanticTypeSystem.planInitializerSlots`` map each element to a
member path; the analyzer owners (``InitializerAnalyzer.plan_aggregate``,
``ExpressionValidator.validateStructInitializer``) record the plan, and every
other site reads it through ``initializer_slots``/``initializerSlots``.

The scan refuses a function or method that reads both an initializer's
elements and a record's member list, outside the owners listed below.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[3]
BTRC = REPO / "src/compiler/btrc"
PYTHON = REPO / "src/compiler/python"
LSP = REPO / "src/devex/lsp"

OWNER = "the initializer-slot owner itself"

BTRC_ALLOWED = {
    "analyzer/Types.btrc::planInitializerSlots": OWNER,
    "analyzer/validation/Types.btrc::plainCObjectVisiting": "walks type array extents and record field types independently; no initializer elements",
}
PYTHON_ALLOWED = {
    "analyzer/types.py::TypeSystem.plan_initializer_slots": OWNER,
    "analyzer/types.py::TypeSystem.is_plain_c_object": "walks type array extents and record field types independently; no initializer elements",
    "ir/lowering/exceptions.py::ErrorGuardPlacement._children": "walks IRInitializerList.elements and IRCompoundLiteral.fields, lowered IR",
    "ir/lowering/exceptions.py::ErrorGuardPlacement._child_slots": "walks IRInitializerList.elements and IRCompoundLiteral.fields, lowered IR",
    "analyzer/gpu.py::GpuAnalyzer.struct_is_legal": "walks member array extents and the member list independently; no initializer elements",
    "analyzer/gpu.py::GpuBodyTyper.braces": (
        "pairs a GPU initializer with the layout record of a struct the GPU struct gate admitted, which has "
        "only plain fields, and resolves its own designators"
    ),
}

_BTRC_ELEMENTS = re.compile(r"\belements\(\)|\belementsStorage\b")
_BTRC_MEMBERS = re.compile(r"\brecord(?:Fields|Members|Declarators)\(|\bfields\(\)\.get\(")
_BTRC_METHOD = re.compile(r"^\t(?:(?:public|private|class|static)\s+)*[\w<>?, ]+?\b(\w+)\([^;]*\)\s*\{")
_PYTHON_MEMBERS = re.compile(r"\brecord_(?:fields|members|declarators|named_members)\(|(?<!dataclasses)\.fields\b")
_PYTHON_ELEMENTS = re.compile(r"\.elements\b")
_BTRC_INDEXED_MEMBERS = re.compile(r"\brecord(?:Fields|Members|Declarators)\([^()]*\)\.get\(")
_PYTHON_INDEXED_MEMBERS = re.compile(r"\brecord_(?:fields|members|declarators|named_members)\([^()]*\)\[")


def btrc_pairing_methods(source: str) -> list[str]:
    """Methods that read both brace elements and a record's member list."""
    found = []
    method = None
    body: list[str] = []

    def flush() -> None:
        if method is not None and any(_BTRC_ELEMENTS.search(line) for line in body):
            if any(_BTRC_MEMBERS.search(line) for line in body):
                found.append(method)

    for line in source.split("\n"):
        header = _BTRC_METHOD.match(line)
        if header:
            flush()
            method = header.group(1)
            body = []
        body.append(line)
    flush()
    return found


def python_pairing_functions(source: str) -> list[str]:
    """Functions that read both brace elements and a record's member list."""
    found = []

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, (*scope, child.name))
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                text = ast.get_source_segment(source, child) or ""
                if _PYTHON_ELEMENTS.search(text) and _PYTHON_MEMBERS.search(text):
                    found.append(".".join((*scope, child.name)))
                visit(child, (*scope, child.name))

    visit(ast.parse(source), ())
    return found


def test_btrc_pairs_elements_with_members_only_in_the_owner() -> None:
    found = set()
    for path in sorted(BTRC.rglob("*.btrc")):
        relative = path.relative_to(BTRC).as_posix()
        if relative.startswith("generated/"):
            continue
        found.update(f"{relative}::{method}" for method in btrc_pairing_methods(path.read_text()))
    assert found - set(BTRC_ALLOWED) == set(), "element/field pairing outside SemanticTypeSystem.initializerSlots"
    assert set(BTRC_ALLOWED) - found == set(), "stale allow-list entries"


def test_python_pairs_elements_with_members_only_in_the_owner() -> None:
    found = set()
    for path in sorted([*PYTHON.rglob("*.py"), *LSP.rglob("*.py")]):
        if path.name == "generated.py" or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(PYTHON if path.is_relative_to(PYTHON) else REPO).as_posix()
        if relative.startswith("backend/") or relative in {
            "ir/nodes.py",
            "ir/verifier.py",
            "ir/optimization/arc_elision.py",
            "ir/optimization/optimizer.py",
        }:
            continue
        found.update(f"{relative}::{name}" for name in python_pairing_functions(path.read_text()))
    assert found - set(PYTHON_ALLOWED) == set(), "element/field pairing outside TypeSystem.initializer_slots"
    assert set(PYTHON_ALLOWED) - found == set(), "stale allow-list entries"


def test_no_site_indexes_a_member_list_directly() -> None:
    """A helper that indexes the owner's member list by an element position
    (the old ``shallowElementType`` shape) pairs elements with members too."""
    btrc_hits = [
        f"{path.relative_to(BTRC).as_posix()}:{number}"
        for path in sorted(BTRC.rglob("*.btrc"))
        if not path.relative_to(BTRC).as_posix().startswith("generated/")
        for number, line in enumerate(path.read_text().split("\n"), 1)
        if _BTRC_INDEXED_MEMBERS.search(line)
    ]
    python_hits = [
        f"{path.relative_to(REPO).as_posix()}:{number}"
        for path in sorted([*PYTHON.rglob("*.py"), *LSP.rglob("*.py")])
        if "__pycache__" not in path.parts
        for number, line in enumerate(path.read_text().split("\n"), 1)
        if _PYTHON_INDEXED_MEMBERS.search(line)
    ]
    assert btrc_hits == []
    assert python_hits == []
    assert _BTRC_INDEXED_MEMBERS.search("return SemanticTypeSystem.recordFields(declaration).get(index).type;")
    assert _PYTHON_INDEXED_MEMBERS.search("return TypeSystem.record_fields(declaration)[index].type")


_RECORD_OWNER_CALLS = frozenset({"record_fields", "record_members", "record_declarators", "record_named_members"})
# Helpers that hand a record's member list out of the owner, so a caller
# could index it by an element position (the old _aggregate_field_types +
# plan_static split shape).
PYTHON_MEMBER_LIST_RETURNS = {
    "analyzer/types.py::TypeSystem.record_fields": OWNER,
    "analyzer/types.py::TypeSystem.zero_filled_members": OWNER,
    "analyzer/types.py::TypeSystem._aggregate_field_types": (
        "pairs each member type with its visiting set for any() walks; no element is ever paired with it"
    ),
}
_BTRC_MEMBER_LIST_RETURN = re.compile(r"\breturn\s+SemanticTypeSystem\.record(?:Fields|Members|Declarators)\(")


def _owner_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute | ast.Name)
        and getattr(node.func, "attr", getattr(node.func, "id", "")) in _RECORD_OWNER_CALLS
    )


def _member_list_value(node: ast.AST, locals_from_owner: set[str]) -> bool:
    """A record owner's list, a slice of one, a sequence built from one, or a
    local bound to any of those."""
    if isinstance(node, ast.Name):
        return node.id in locals_from_owner
    if _owner_call(node):
        return True
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        return _member_list_value(node.value, locals_from_owner)
    if isinstance(node, ast.ListComp | ast.GeneratorExp | ast.SetComp):
        return any(_member_list_value(generator.iter, locals_from_owner) for generator in node.generators)
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"list", "tuple"}
        and any(_member_list_value(argument, locals_from_owner) for argument in node.args)
    )


def _returns_member_list(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    locals_from_owner: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and _member_list_value(node.value, locals_from_owner):
            locals_from_owner.update(target.id for target in node.targets if isinstance(target, ast.Name))
    return any(
        isinstance(node, ast.Return) and node.value is not None and _member_list_value(node.value, locals_from_owner)
        for node in ast.walk(function)
    )


def python_member_list_returns(source: str) -> list[str]:
    found = []

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, (*scope, child.name))
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                if _returns_member_list(child):
                    found.append(".".join((*scope, child.name)))
                visit(child, (*scope, child.name))

    visit(ast.parse(source), ())
    return found


def test_no_helper_hands_a_member_list_out_for_index_pairing() -> None:
    btrc_hits = [
        f"{path.relative_to(BTRC).as_posix()}:{number}"
        for path in sorted(BTRC.rglob("*.btrc"))
        if path.relative_to(BTRC).as_posix() not in {"analyzer/Types.btrc"}
        and not path.relative_to(BTRC).as_posix().startswith("generated/")
        for number, line in enumerate(path.read_text().split("\n"), 1)
        if _BTRC_MEMBER_LIST_RETURN.search(line)
    ]
    assert btrc_hits == []
    found = set()
    for path in sorted([*PYTHON.rglob("*.py"), *LSP.rglob("*.py")]):
        if path.name == "generated.py" or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(PYTHON if path.is_relative_to(PYTHON) else REPO).as_posix()
        found.update(f"{relative}::{name}" for name in python_member_list_returns(path.read_text()))
    assert found - set(PYTHON_MEMBER_LIST_RETURNS) == set(), "a helper returns a record's member list"
    assert set(PYTHON_MEMBER_LIST_RETURNS) - found == set(), "stale allow-list entries"
    split = "def types(self, d):\n    return [f.type for f in TypeSystem.record_fields(d)]\n"
    assert python_member_list_returns(split) == ["types"]
    through_local = "def rest(self, d, i):\n    members = TypeSystem.record_members(d)\n    return members[i:]\n"
    assert python_member_list_returns(through_local) == ["rest"]
    assert _BTRC_MEMBER_LIST_RETURN.search("\t\treturn SemanticTypeSystem.recordFields(declaration);")


def test_the_scans_see_index_pairing() -> None:
    """Both scanners recognize the pairing loops the owner replaced."""
    btrc = (
        "class C {\n\tprivate Node? f(Node node, Node declaration) {\n"
        "\t\twhile (i < node.elements().len && i < declaration.fields().len) {\n"
        "\t\t\tg(declaration.fields().get(i), node.elements().get(i));\n\t\t}\n\t}\n}\n"
    )
    assert btrc_pairing_methods(btrc) == ["f"]
    python = (
        "def f(declaration, value):\n    return zip((field.type for field in declaration.fields), value.elements)\n"
    )
    assert python_pairing_functions(python) == ["f"]


def test_python_slot_plan_follows_members_and_designators() -> None:
    from src.compiler.python.analyzer.types import TypeSystem
    from src.compiler.python.syntax.ast.generated import (
        AnonymousMember,
        BraceInitializer,
        Designation,
        FieldDef,
        FieldDesignator,
        IntLiteral,
        StructDecl,
        TypeExpr,
    )

    kind = FieldDef(type=TypeExpr(base="int"), name="kind")
    padding = FieldDef(type=TypeExpr(base="int"), name="", value=IntLiteral(value=0))
    integer = FieldDef(type=TypeExpr(base="int"), name="integer")
    anonymous = AnonymousMember(is_union=True, fields=[integer])
    tail = FieldDef(type=TypeExpr(base="long"), name="tail")
    record = StructDecl(name="Value", fields=[kind, padding, anonymous, tail])
    one, two, three = IntLiteral(value=1), IntLiteral(value=2), IntLiteral(value=3)
    tables = SimpleNamespace(struct_table={"Value": record}, typedef_table={})

    positional = TypeSystem.plan_initializer_slots(record, BraceInitializer(elements=[one, two, three]), tables)
    assert [slot.path for slot in positional.slots] == [(kind,), (anonymous,), (tail,)]
    assert [slot.type for slot in positional.slots] == [kind.type, None, tail.type]
    assert (positional.capacity, positional.excess) == (3, 0)

    designated = BraceInitializer(
        elements=[one, two, three],
        entries=[
            Designation(parts=[FieldDesignator(field="integer")]),
            Designation(parts=[]),
            Designation(parts=[FieldDesignator(field="missing")]),
        ],
    )
    plan = TypeSystem.plan_initializer_slots(record, designated, tables)
    assert [slot.path for slot in plan.slots] == [(anonymous, integer)]
    assert len(plan.problems) == 2
    assert "cannot follow a designator into an anonymous member" in plan.problems[0][0]
    assert "has no field 'missing'" in plan.problems[1][0]
    assert plan.excess == 0

    union = StructDecl(name="U", fields=[kind, tail], is_union=True)
    first_member = TypeSystem.plan_initializer_slots(union, BraceInitializer(elements=[one, two]), tables)
    assert [slot.path for slot in first_member.slots] == [(kind,)]
    assert (first_member.capacity, first_member.excess) == (1, 1)

    # Static zero-fill: members after the last slot, and none for a union.
    flat = StructDecl(name="P", fields=[kind, tail])
    assert TypeSystem.zero_filled_members(
        flat, TypeSystem.plan_initializer_slots(flat, BraceInitializer(elements=[one]), tables)
    ) == (tail,)
    assert TypeSystem.zero_filled_members(
        flat, TypeSystem.plan_initializer_slots(flat, BraceInitializer(elements=[]), tables)
    ) == (kind, tail)
    one_member = TypeSystem.plan_initializer_slots(union, BraceInitializer(elements=[one]), tables)
    assert TypeSystem.zero_filled_members(union, one_member) == ()
