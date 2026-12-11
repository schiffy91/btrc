"""The self-hosted structural AST walk visits every Node-valued field."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NODE = ROOT / "src/compiler/btrc/generated/ast/Node.btrc"
IDENTITY = ROOT / "src/compiler/btrc/syntax/Identity.btrc"


# Fields a node carries beyond its ASDL constructor, which every walk must
# still reach: an explicit generic call keeps its type arguments on the call.
_EXTRA_WALKED_FIELDS = {"NK_CALL_EXPR": ("genericArgs",)}
_KIND_BRANCH = re.compile(r"\n\t\tif \(((?:k == NK_[A-Z0-9_]+(?: \|\| )?)+)\) \{(.*?)\n\t\t(?=\}|if|Vector)", re.S)


def _node_fields():
    declared = re.findall(r"public (?:Node\??|Vector<Node>\??) ([a-zA-Z_]+);", NODE.read_text())
    return [re.sub(r"Storage$", "", name) for name in declared]


def _walked(text):
    return list(dict.fromkeys(re.sub(r"Storage$", "", name) for name in re.findall(r"node\.([a-zA-Z_]+)", text)))


def _method(source, head):
    body = source[source.index(head) :]
    return body[: body.index("\n\t}")]


def _kind_branches(method):
    """Each `if (k == ...)` fast path: its kinds and the fields it walks."""
    return {
        kind: _walked(match.group(2))
        for match in _KIND_BRANCH.finditer(method)
        for kind in re.findall(r"NK_[A-Z0-9_]+", match.group(1))
    }


def _constructor_fields(source, fields):
    """Node-valued fields per kind, as the ASDL-verified canonical renderer names them."""
    renderer = source[source.index("class AstCanonicalRenderer {") : source.index("\nclass TypeIdentity {")]
    branches = list(re.finditer(r"(?:if|else if) \(node\.kind == (NK_[A-Z0-9_]+)\) \{", renderer))
    result = {}
    for index, branch in enumerate(branches):
        end = branches[index + 1].start() if index + 1 < len(branches) else len(renderer)
        rendered = re.findall(
            r'"[A-Za-z_]+=" \+ self\.canon[A-Za-z]*\(node\.([A-Za-z_]+)', renderer[branch.end() : end]
        )
        rendered = {re.sub(r"Storage$", "", name) for name in rendered}
        result[branch.group(1)] = [name for name in fields if name in rendered]
    return result


def test_structural_walk_lists_every_node_field_in_declaration_order():
    # A lazy list field is declared, and walked, as nullable storage named for
    # the field, so the suffix comes off both sides before comparing.
    fields = _node_fields()
    source = IDENTITY.read_text()
    children = _method(source, "class void children(Node node, Vector<Node> out) {")
    # The general walk, after the per-kind fast paths, names every field. Each
    # single child is named twice (null check, push); a list once.
    general = children[children.rindex("return;") :]
    assert _walked(general) == fields
    # A fast path walks exactly its kind's fields, in declaration order, so the
    # pre-order it produces is the general walk's.
    expected = _constructor_fields(source, fields)
    fast = _kind_branches(children)
    assert fast
    for kind, walked in fast.items():
        extra = _EXTRA_WALKED_FIELDS.get(kind, ())
        assert walked == [name for name in fields if name in expected[kind] or name in extra], kind
    # The recursive pre-order mirrors every fast path and falls back to children().
    preorder = _method(source, "class void visitPreorder(Node? node, Vector<Node> result, Map<Node, bool> seen) {")
    assert _kind_branches(preorder) == fast
    assert "AstStructure.children(node, fallback);" in preorder[preorder.rindex("return;") :]


SELFHOST = ROOT / "src/compiler/btrc"
_METHOD_HEAD = re.compile(r"^\t(?:class|public|private) [^\n]*\{", re.MULTILINE)


def _handwritten_methods():
    """Each handwritten btrc method body, with the file it belongs to."""
    for path in sorted(SELFHOST.rglob("*.btrc")):
        if "generated" in path.relative_to(SELFHOST).parts:
            continue
        source = path.read_text()
        heads = [match.start() for match in _METHOD_HEAD.finditer(source)]
        for index, start in enumerate(heads):
            end = heads[index + 1] if index + 1 < len(heads) else len(source)
            yield path.relative_to(ROOT), source[start:end]


def test_type_expr_copies_carry_inner_extents_and_outer_pointers():
    # C2/r17 (docs/design/c-compatibility.md, "Copies"): `elements` holds a
    # TypeExpr's inner array extents and travels with `arraySize`, copied only
    # when written; `arrayPointerDepth` is copied like `pointerDepth`.
    array_copy = re.compile(r"(\w+)\.arraySize = (\w+)\.arraySize;")
    whole_copy = re.compile(r"(\w+)\.nullableOuterDepth = (\w+)\.nullableOuterDepth;")
    problems = []
    copies = 0
    for path, body in _handwritten_methods():
        for match in array_copy.finditer(body):
            copies += 1
            target, source = match.groups()
            guarded = f"if ({source}.elementsStorage != null)"
            following = body[match.end() :].lstrip()
            if not following.startswith(guarded) or f"{target}.elementsStorage = " not in body:
                problems.append(f"{path}: {match.group(0)} without a guarded copy of {source}'s inner extents")
        for match in whole_copy.finditer(body):
            target, source = match.groups()
            if f"{target}.isVolatile = {source}.isVolatile;" not in body:
                continue
            copies += 1
            if f"{target}.arrayPointerDepth = {source}.arrayPointerDepth;" not in body:
                problems.append(f"{path}: TypeExpr copy into '{target}' drops arrayPointerDepth")
        # A reader's answer may be the shared empty list, which no field holds.
        problems.extend(
            f"{path}: stores a reader's list: {stored.group(0)}"
            for stored in re.finditer(r"\w+\.elementsStorage = \w+\.elements\(\)", body)
        )
    assert copies >= 4
    assert problems == []


def test_type_identity_refuses_inner_extents_and_outer_array_pointers():
    # Module units replay encodable types by their encoding, which carries no
    # extents: `int m[][3]` must never come back as `int[]`.
    source = IDENTITY.read_text()
    body = source[source.index("class bool encodable(Node typeExpr) {") :]
    body = body[: body.index("\n\t}")]
    assert "typeExpr.elementsStorage" in body
    assert "typeExpr.arrayPointerDepth != 0" in body
