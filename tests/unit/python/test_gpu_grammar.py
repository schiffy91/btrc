"""The `@gpu` stage grammar and its AST (docs/design/gpu-native.md, sections 2.1, 2.2 and 2.12).

`PROGRAMS` holds one source per production of section 2.1 and `REFUSALS` the
parse errors D01 to D04. `tests/unit/btrc/test_gpu_grammar_parity.py` reads
both tables and holds the self-hosted parser to the same trees and errors.
"""

import pytest

from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import DirectivePlacementError, ParseError, Parser
from src.compiler.python.syntax.ast.generated import (
    BinaryExpr,
    ClassDecl,
    FieldDef,
    FunctionDecl,
    GpuStage,
    Identifier,
    IntLiteral,
    LambdaExpr,
    MethodDecl,
    StructDecl,
    TypeExpr,
    UnaryExpr,
    VarDeclStmt,
)

GPU_STAGE_REQUIRED = "'@gpu' requires a stage: write '@gpu(compute)', '@gpu(vertex)', '@gpu(pixel)' or '@gpu(stage)'"
GPU_WORKGROUP_COMPUTE_ONLY = "only '@gpu(compute)' accepts a 'workgroup' clause"
GPU_WORKGROUP_CLAUSE = "Expected 'workgroup = [...]' in '@gpu(compute, ...)'"
GPU_WORKGROUP_EXTENTS = "'@gpu(compute)' workgroup must have one to three positive integer constants"
POSITION_PLACEMENT = "'@position' is only allowed on a struct field"
FLAT_PLACEMENT = "'@flat' is only allowed on a struct field"
VERTEX_INPUT_PLACEMENT = "'@vertex_input' is only allowed on a parameter of a '@gpu(vertex)' function"

# One program per production of section 2.1; every one parses.
PROGRAMS = {
    "specialization": "@gpu(compute) void selectMode(ElementIndex e, @specialize int mode) {}",
    "stages": (
        "@gpu(compute)\n"
        "void fill(ElementIndex element, ReadWriteBuffer<float> values) {}\n"
        "@gpu(vertex)\n"
        "Corner place(VertexContext context) { Corner corner; return corner; }\n"
        "@gpu(pixel) Float4 shade(Corner corner) { return corner.position; }\n"
        "@gpu(stage) Float4 tint(PixelCoordinate pixel, Float4 color) { return color; }\n"
        "@gpu(compute) keep Corner kept(ElementIndex element) { return null; }\n"
        "@gpu(compute) void declared(ElementIndex element);\n"
    ),
    "workgroup": (
        "@gpu(compute, workgroup = [8])\n"
        "void one(WorkgroupPosition at) {}\n"
        "@gpu(compute, workgroup = [8, 4]) void two(WorkgroupPosition at) {}\n"
        "@gpu(compute, workgroup = [2 * 4, SIZE, 0x10]) void three(WorkgroupPosition at) {}\n"
    ),
    "compute-before-tuple-type": (
        "@gpu(compute) (int, int) pair() { return (1, 2); }\n"
        "@gpu(compute, workgroup = [4]) (int, int) sized() { return (1, 2); }\n"
    ),
    "methods": (
        "abstract class Kernels {\n"
        "\tstatic @gpu(compute) void fill(ElementIndex element) {}\n"
        "\tstatic @gpu(compute, workgroup = [4, 4]) keep Kernels tile(WorkgroupPosition at) { return null; }\n"
        "\tpublic abstract override @gpu(vertex) keep Corner place(@vertex_input Corner corner);\n"
        "\tpublic @gpu(pixel) Float4 shade(Corner corner) { return corner.position; }\n"
        "\tpublic int plain() { return 0; }\n"
        "}\n"
    ),
    "vertex-inputs": (
        "@gpu(vertex)\n"
        "Corner place(VertexContext context, @vertex_input Corner vertex,\n"
        "\t@vertex_input(instance) keep Corner each, Float4 tint = origin) { return vertex; }\n"
        "@gpu(vertex) Corner declared(@vertex_input Corner vertex);\n"
    ),
    "field-annotations": (
        "struct Corner {\n"
        "\t@position Float4 position;\n"
        "\t@flat int index, layer;\n"
        "\t@position @flat Float4 both;\n"
        "\t@flat @flat int twice;\n"
        "\tFloat2 uv;\n"
        "};\n"
        "union Either { @flat int whole; float part; };\n"
    ),
    "record-terminators": (
        "struct Bare { int x; }\n"
        "struct Closed { int x; };\n"
        "union Choice { int whole; float part; }\n"
        "struct Pair { int a; int b; } first, *second = null, cells[2];\n"
        "struct Hook { int id; } (*callback)(int);\n"
        "struct Tail { int x; }\n"
        "Tail makeTail() { Tail tail; return tail; }\n"
        "struct Before { int x; } int after;\n"
        "struct Forward;\n"
    ),
    "integer-generic-arguments": (
        "SharedMemory<float, 64> scratch;\n"
        "SharedMemory<float, 0x40> hexadecimal;\n"
        "Block<010, 0b11, 7u, 9ULL> radixes;\n"
        "Vector<Block<3>> nested;\n"
        "void use(SharedMemory<float, 16> window) {\n"
        "\tSharedMemory<int, 4> local;\n"
        "\tvar cast = (Block<2>)window;\n"
        "\tvar made = new Block<8>();\n"
        "}\n"
    ),
    "contextual-words": (
        "int compute(int vertex, int pixel) {\n"
        "\tint workgroup = vertex;\n"
        "\tint instance = pixel;\n"
        "\treturn compute(workgroup, instance);\n"
        "}\n"
        "struct pixel { int compute; int vertex; int workgroup; int instance; };\n"
        "@gpu(compute) compute compute(compute compute) {}\n"
        "@gpu(vertex) vertex instance(@vertex_input(instance) vertex workgroup) { return workgroup; }\n"
        "@gpu(pixel) pixel pixel(pixel vertex) { return vertex; }\n"
    ),
}

# (id, source, message, line, col): the parse errors of section 2.12.
REFUSALS = (
    (
        "specialization-outside-entry",
        "void f(@specialize int mode) {}",
        "'@specialize' is only allowed on a scalar or enum parameter of a GPU entry point",
        1,
        8,
    ),
    ("D01-bare", "@gpu void kernel(float[] a) {}", GPU_STAGE_REQUIRED, 1, 1),
    ("D01-empty-parens", "@gpu() void kernel() {}", GPU_STAGE_REQUIRED, 1, 1),
    ("D01-unknown-word", "int before;\n  @gpu(fragment) Float4 shade() {}", GPU_STAGE_REQUIRED, 2, 3),
    ("D01-capitalized", "@gpu(Compute) void kernel() {}", GPU_STAGE_REQUIRED, 1, 1),
    ("D01-end-of-file", "@gpu", GPU_STAGE_REQUIRED, 1, 1),
    ("D01-method", "class Kernels {\n\tstatic @gpu void fill() {}\n}", GPU_STAGE_REQUIRED, 2, 9),
    (
        "D01-legacy-pixel",
        "@gpu pixel Float4 shade() {}",
        "'@gpu' requires parentheses around its stage: write '@gpu(pixel)'",
        1,
        1,
    ),
    (
        "D01-legacy-vertex",
        "@gpu vertex Corner place() {}",
        "'@gpu' requires parentheses around its stage: write '@gpu(vertex)'",
        1,
        1,
    ),
    (
        "D01-legacy-stage",
        "@gpu stage Float4 filter() {}",
        "'@gpu' requires parentheses around its stage: write '@gpu(stage)'",
        1,
        1,
    ),
    (
        "D01-legacy-compute",
        "@gpu compute void kernel() {}",
        "'@gpu' requires parentheses around its stage: write '@gpu(compute)'",
        1,
        1,
    ),
    (
        "D01-legacy-workgroup",
        "@gpu compute(workgroup = [8, 8, 1]) void kernel() {}",
        "'@gpu' requires parentheses around its stage: write '@gpu(compute, workgroup = [...])'",
        1,
        1,
    ),
    ("D02-no-extent", "@gpu(compute, workgroup = []) void kernel() {}", GPU_WORKGROUP_EXTENTS, 1, 1),
    ("D02-four-extents", "\n @gpu(compute, workgroup = [1, 2, 3, 4])\nvoid kernel() {}", GPU_WORKGROUP_EXTENTS, 2, 2),
    (
        "D02-method",
        "class Kernels { static @gpu(compute, workgroup = [1, 2, 3, 4]) void fill() {} }",
        GPU_WORKGROUP_EXTENTS,
        1,
        24,
    ),
    ("D03-position-top-level", "@position int x;", POSITION_PLACEMENT, 1, 1),
    ("D03-flat-top-level", "int before;\n@flat int x;", FLAT_PLACEMENT, 2, 1),
    ("D03-position-class-member", "class Box { public @position Float4 corner; }", POSITION_PLACEMENT, 1, 20),
    ("D03-flat-method", "class Box { public override @flat int index() { return 1; } }", FLAT_PLACEMENT, 1, 29),
    ("D03-position-parameter", "void place(@position Float4 corner) {}", POSITION_PLACEMENT, 1, 12),
    ("D03-flat-later-parameter", "void place(int first, @flat int index) {}", FLAT_PLACEMENT, 1, 23),
    ("D03-position-statement", "void place() {\n\t@position Float4 corner;\n}", POSITION_PLACEMENT, 2, 2),
    ("D03-flat-unbraced-body", "void place() { if (true) @flat x = 1; }", FLAT_PLACEMENT, 1, 26),
    ("D03-position-anonymous-struct", "struct S { @position struct { int a; }; };", POSITION_PLACEMENT, 1, 12),
    ("D03-flat-anonymous-union", "struct S { @flat union { int a; float b; }; };", FLAT_PLACEMENT, 1, 12),
    ("D03-position-unnamed-bit-field", "struct S { @position int : 3; };", POSITION_PLACEMENT, 1, 12),
    ("D03-position-unnamed-member", "struct S { @position int; };", POSITION_PLACEMENT, 1, 12),
    ("D03-last-mark-reported", "struct S { @position @flat struct { int a; }; };", FLAT_PLACEMENT, 1, 22),
    ("D04-plain-function", "void place(@vertex_input Corner vertex) {}", VERTEX_INPUT_PLACEMENT, 1, 12),
    (
        "D04-pixel-stage",
        "@gpu(pixel)\nFloat4 shade(Corner corner, @vertex_input Corner vertex) { return corner.position; }",
        VERTEX_INPUT_PLACEMENT,
        2,
        29,
    ),
    (
        "D04-compute-stage",
        "@gpu(compute) void fill(ElementIndex element, @vertex_input(instance) Corner each) {}",
        VERTEX_INPUT_PLACEMENT,
        1,
        47,
    ),
    ("D04-method", "class Box { public void place(@vertex_input Corner vertex) {} }", VERTEX_INPUT_PLACEMENT, 1, 31),
    ("D04-constructor", "class Box { public Box(@vertex_input Corner vertex) {} }", VERTEX_INPUT_PLACEMENT, 1, 24),
    ("D04-unnamed-parameter", "@gpu(vertex) Corner place(@vertex_input Corner);", VERTEX_INPUT_PLACEMENT, 1, 27),
    (
        "D04-interface-method",
        "interface Placer { void place(@vertex_input Corner vertex); }",
        VERTEX_INPUT_PLACEMENT,
        1,
        31,
    ),
    (
        "D04-interface-before-directive",
        "interface Placer { void place(@vertex_input Corner vertex); }\n#define AFTER 1\n",
        VERTEX_INPUT_PLACEMENT,
        1,
        31,
    ),
    ("D04-enum-variant", "enum class Shape { Corner(@vertex_input Corner vertex) }", VERTEX_INPUT_PLACEMENT, 1, 27),
    (
        "D04-arrow-lambda",
        "void place() {\n\tvar pick = (@vertex_input Corner vertex) => 1;\n}",
        VERTEX_INPUT_PLACEMENT,
        2,
        14,
    ),
    (
        "D04-verbose-lambda",
        "void place() { var pick = int function(@vertex_input(instance) Corner each) { return 1; }; }",
        VERTEX_INPUT_PLACEMENT,
        1,
        40,
    ),
    (
        "D04-lambda-in-vertex-default",
        "@gpu(vertex) Corner place(Corner corner = ((@vertex_input Corner vertex) => 1)) { return corner; }",
        VERTEX_INPUT_PLACEMENT,
        1,
        45,
    ),
)

# (id, source, message, line, col): neighbouring refusals the new syntax reaches.
RELATED_REFUSALS = (
    ("stage-then-position", "@gpu(compute) @position void f() {}", "Unexpected token '@position' at top level", 1, 15),
    ("vertex-input-top-level", "@vertex_input int x;", "Unexpected token '@vertex_input' at top level", 1, 1),
    ("workgroup-on-vertex", "@gpu(vertex, workgroup = [8]) void entry() {}", GPU_WORKGROUP_COMPUTE_ONLY, 1, 1),
    ("workgroup-on-pixel", "@gpu(pixel, workgroup = [8]) void entry() {}", GPU_WORKGROUP_COMPUTE_ONLY, 1, 1),
    ("workgroup-on-stage", "@gpu(stage, workgroup = [8]) void entry() {}", GPU_WORKGROUP_COMPUTE_ONLY, 1, 1),
    ("workgroup-unknown-option", "@gpu(compute, threads = [8]) void f() {}", GPU_WORKGROUP_CLAUSE, 1, 15),
    ("workgroup-without-equals", "@gpu(compute, workgroup [8]) void f() {}", "Expected EQ, got LBRACKET '['", 1, 25),
    ("workgroup-unclosed", "@gpu(compute, workgroup = [8) void f() {}", "Expected RBRACKET, got RPAREN ')'", 1, 29),
    ("stage-unclosed", "@gpu(compute void f() {}", "Expected RPAREN, got VOID 'void'", 1, 14),
    ("stage-and-realtime", "@gpu(compute) @realtime void f() {}", "@gpu and @realtime cannot be combined", 1, 25),
    ("stage-on-var", "@gpu(compute) var x = 1;", "@gpu cannot be applied to variables", 1, 15),
    ("stage-on-variable", "@gpu(compute) int x;", "@gpu cannot be applied to variables", 1, 20),
    (
        "instance-misspelled",
        "@gpu(vertex) V f(@vertex_input(vertex) V v) { return v; }",
        "Expected 'instance', got 'vertex'",
        1,
        32,
    ),
    (
        "instance-not-a-word",
        "@gpu(vertex) V f(@vertex_input(3) V v) { return v; }",
        "Expected 'instance', got INT_LIT '3'",
        1,
        32,
    ),
    (
        "instance-keyword",
        "@gpu(vertex) V f(@vertex_input(int) V v) { return v; }",
        "'int' is a reserved word and cannot be used as a name",
        1,
        32,
    ),
    (
        "instance-unclosed",
        "@gpu(vertex) V f(@vertex_input(instance V v) { return v; }",
        "Expected RPAREN, got IDENT 'V'",
        1,
        41,
    ),
    (
        "access-before-field-annotation",
        "class Box { @flat public int x; }",
        "Expected access specifier (public/private/static), got '@flat'",
        1,
        13,
    ),
    ("record-then-function-declarator", "struct S { int x; } f(int a) {}", "Expected SEMICOLON, got LPAREN '('", 1, 22),
    ("record-then-stray-star", "struct S { int x; } * 3;", "Unexpected token '*' at top level", 1, 21),
    ("record-then-second-semicolon", "struct S { int x; };;", "Unexpected token ';' at top level", 1, 21),
    (
        "untagged-record-object",
        "struct { int x; } v;",
        "An untagged struct definition needs a tag to declare 'v'; write 'struct Name { ... } v;'",
        1,
        1,
    ),
    (
        "generic-integer-too-wide",
        "Block<18446744073709551616> b;",
        "Invalid integer literal '18446744073709551616'",
        1,
        7,
    ),
    (
        "generic-integer-past-signed",
        "Block<9223372036854775808> b;",
        "Invalid integer literal '9223372036854775808'",
        1,
        7,
    ),
)

# (id, source, directive, line, col): a directive inside an item is B1, whatever
# the item's own error would say.
DIRECTIVE_REFUSALS = (
    ("stage-word-missing", "@gpu\n#define X 1\n", "define", 2, 1),
    ("after-stage", "@gpu(compute)\n#define X 1\n", "define", 2, 1),
    ("after-workgroup", "@gpu(compute, workgroup = [1, 2, 3, 4])\n#define X\nvoid f() {}", "define", 2, 1),
    ("after-unclaimed-parameter", "void f(@vertex_input V v)\n#undef X\n", "undef", 2, 1),
)


def parse(source: str):
    return Parser(Lexer(source).tokenize()).parse()


def refusal(source: str) -> ParseError:
    with pytest.raises(ParseError) as caught:
        parse(source)
    return caught.value


def function(source: str) -> FunctionDecl:
    declaration = parse(source).declarations[0]
    assert isinstance(declaration, FunctionDecl)
    return declaration


@pytest.mark.parametrize("source", PROGRAMS.values(), ids=PROGRAMS.keys())
def test_every_production_parses(source):
    assert parse(source).declarations


class TestGpuStage:
    @pytest.mark.parametrize("kind", ["compute", "vertex", "pixel", "stage"])
    def test_stage_word_names_the_kind(self, kind):
        f = function(f"  @gpu({kind})\nvoid entry() {{}}")
        assert f.gpu == GpuStage(kind=kind, workgroup=[])
        # The stage is positioned at '@gpu', the function at its return type.
        assert (f.gpu.line, f.gpu.col) == (1, 3)
        assert (f.line, f.col) == (2, 1)

    def test_function_without_annotation_is_not_an_entry(self):
        assert function("void plain() {}").gpu is None
        assert function("@realtime void steady() {}").gpu is None

    def test_prototype_keeps_its_stage(self):
        f = function("@gpu(compute) void declared(ElementIndex element);")
        assert f.body is None
        assert f.gpu == GpuStage(kind="compute")

    def test_keep_follows_the_stage(self):
        f = function("@gpu(compute) keep Corner kept() { return null; }")
        assert f.gpu.kind == "compute" and f.keep_return is True

    @pytest.mark.parametrize("extents", [[8], [8, 4], [8, 4, 2]])
    def test_workgroup_holds_one_to_three_extents(self, extents):
        clause = ", ".join(str(extent) for extent in extents)
        f = function(f"@gpu(compute, workgroup = [{clause}]) void entry() {{}}")
        assert f.gpu.kind == "compute"
        assert all(isinstance(extent, IntLiteral) for extent in f.gpu.workgroup)
        assert [extent.value for extent in f.gpu.workgroup] == extents

    def test_workgroup_extents_are_expressions(self):
        f = function("@gpu(compute, workgroup = [2 * 4, SIZE, 0x10]) void entry() {}")
        product, name, literal = f.gpu.workgroup
        assert isinstance(product, BinaryExpr) and product.op == "*"
        assert isinstance(name, Identifier) and name.name == "SIZE"
        assert isinstance(literal, IntLiteral) and (literal.value, literal.raw) == (16, "0x10")
        assert (product.line, product.col) == (1, 28)

    def test_workgroup_belongs_to_compute_only(self):
        with pytest.raises(ParseError, match=r"only '@gpu\(compute\)' accepts a 'workgroup' clause at 1:1"):
            parse("@gpu(vertex, workgroup = [8]) void entry() {}")

    def test_parenthesis_after_compute_may_start_a_tuple_type(self):
        f = function("@gpu(compute) (int, int) pair() { return (1, 2); }")
        assert f.gpu == GpuStage(kind="compute", workgroup=[])
        assert f.return_type.base == "Tuple"
        assert [argument.base for argument in f.return_type.generic_args] == ["int", "int"]

    def test_workgroup_clause_before_a_tuple_type(self):
        f = function("@gpu(compute, workgroup = [4]) (int, int) sized() { return (1, 2); }")
        assert [extent.value for extent in f.gpu.workgroup] == [4]
        assert f.return_type.base == "Tuple"

    def test_methods_take_a_stage_between_override_and_keep(self):
        members = parse(PROGRAMS["methods"]).declarations[0].members
        assert all(isinstance(member, MethodDecl) for member in members)
        fill, tile, place, shade, plain = members
        assert fill.gpu == GpuStage(kind="compute") and fill.access == "class"
        assert (fill.gpu.line, fill.gpu.col) == (2, 9)
        assert tile.gpu.kind == "compute" and tile.keep_return is True
        assert [extent.value for extent in tile.gpu.workgroup] == [4, 4]
        assert place.gpu == GpuStage(kind="vertex")
        assert place.is_abstract and place.is_override and place.keep_return and place.body is None
        assert place.params[0].vertex_input == "vertex"
        assert shade.gpu == GpuStage(kind="pixel")
        assert plain.gpu is None


class TestVertexInput:
    def test_annotation_precedes_keep_and_the_type(self):
        f = function(PROGRAMS["vertex-inputs"])
        context, vertex, each, tint = f.params
        assert [param.vertex_input for param in f.params] == ["", "vertex", "instance", ""]
        assert each.keep is True and vertex.keep is False
        assert isinstance(tint.default, Identifier)
        # An annotated parameter starts at its annotation; its name keeps its own position.
        assert (vertex.line, vertex.col) == (2, 37)
        assert (vertex.type.line, vertex.type.col) == (2, 51)
        assert (vertex.name_line, vertex.name_col) == (2, 58)
        assert (each.line, each.col) == (3, 2)
        assert (each.type.line, each.type.col) == (3, 31)
        assert (context.line, context.col) == (2, 14)

    def test_vertex_prototype_claims_its_inputs(self):
        f = parse(PROGRAMS["vertex-inputs"]).declarations[1]
        assert f.body is None and f.gpu.kind == "vertex"
        assert f.params[0].vertex_input == "vertex"

    def test_static_vertex_method_claims_its_inputs(self):
        program = parse(
            "class Shaders { static @gpu(vertex) V place(@vertex_input(instance) V each) { return each; } }"
        )
        method = program.declarations[0].members[0]
        assert method.gpu.kind == "vertex"
        assert method.params[0].vertex_input == "instance"

    def test_lambda_in_a_vertex_body_does_not_borrow_the_claim(self):
        with pytest.raises(
            ParseError, match=r"'@vertex_input' is only allowed on a parameter of a '@gpu\(vertex\)' function"
        ):
            parse("@gpu(vertex) V place(V v) { var pick = (@vertex_input V w) => 1; return v; }")

    def test_plain_lambda_parameters_are_unannotated(self):
        f = function("void place() { var pick = (V v) => 1; }")
        pick = f.body.statements[0].initializer
        assert isinstance(pick, LambdaExpr)
        assert pick.params[0].vertex_input == ""


class TestFieldAnnotations:
    def test_marks_apply_to_every_declarator_of_their_member(self):
        corner = parse(PROGRAMS["field-annotations"]).declarations[0]
        assert isinstance(corner, StructDecl)
        assert all(isinstance(field, FieldDef) for field in corner.fields)
        assert [(field.name, field.is_position, field.is_flat) for field in corner.fields] == [
            ("position", True, False),
            ("index", False, True),
            ("layer", False, True),
            ("both", True, True),
            ("twice", False, True),
            ("uv", False, False),
        ]
        # A field stays positioned at its name, not at its annotation.
        assert (corner.fields[0].line, corner.fields[0].col) == (2, 19)
        assert (corner.fields[2].line, corner.fields[2].col) == (3, 19)

    def test_union_fields_take_the_marks(self):
        either = parse(PROGRAMS["field-annotations"]).declarations[1]
        assert either.is_union is True
        assert [(field.name, field.is_flat) for field in either.fields] == [("whole", True), ("part", False)]

    def test_members_of_an_anonymous_record_take_the_marks(self):
        outer = parse("struct S { union { @flat int whole; @position Float4 corner; }; };").declarations[0]
        whole, corner = outer.fields[0].fields
        assert (whole.is_flat, whole.is_position) == (True, False)
        assert (corner.is_flat, corner.is_position) == (False, True)


class TestRecordTerminator:
    def test_semicolon_after_a_record_body_is_optional(self):
        declarations = parse(
            "struct Bare { int x; }\nstruct Closed { int x; };\nunion Choice { int a; float b; }"
        ).declarations
        assert [(type(d), d.name, d.is_union, d.is_forward) for d in declarations] == [
            (StructDecl, "Bare", False, False),
            (StructDecl, "Closed", False, False),
            (StructDecl, "Choice", True, False),
        ]

    def test_both_spellings_are_one_tree(self):
        assert parse("struct S { int x; }") == parse("struct S { int x; };")

    def test_declarator_list_still_declares_objects(self):
        record, first, second, cells = parse(
            "struct Pair { int a; int b; } first, *second = null, cells[2];"
        ).declarations
        assert isinstance(record, StructDecl) and record.name == "Pair"
        assert all(isinstance(declarator, VarDeclStmt) for declarator in (first, second, cells))
        assert [declarator.name for declarator in (first, second, cells)] == ["first", "second", "cells"]
        assert first.type.base == "struct Pair" and first.type.pointer_depth == 0
        assert second.type.pointer_depth == 1 and second.initializer is not None
        assert cells.type.is_array is True

    @pytest.mark.parametrize(
        ("declarator", "name"),
        [
            ("value;", "value"),
            ("*pointer;", "pointer"),
            ("**deep = null;", "deep"),
            ("cells[4];", "cells"),
            ("(*callback)(int);", "callback"),
        ],
    )
    def test_declarator_lookahead(self, declarator, name):
        record, declared = parse(f"struct S {{ int x; }} {declarator}").declarations
        assert isinstance(record, StructDecl) and isinstance(declared, VarDeclStmt)
        assert declared.name == name

    def test_identifier_typed_declaration_after_a_body_is_its_own_item(self):
        record, make = parse("struct Tail { int x; }\nTail makeTail() { Tail tail; return tail; }").declarations
        assert isinstance(record, StructDecl) and isinstance(make, FunctionDecl)
        assert make.return_type.base == "Tail"

    def test_keyword_typed_declaration_after_a_body_is_its_own_item(self):
        record, after = parse("struct Before { int x; } int after;").declarations
        assert isinstance(record, StructDecl) and isinstance(after, VarDeclStmt)
        assert after.type.base == "int"

    def test_untagged_record_needs_no_semicolon(self):
        (record,) = parse("struct { int x; }").declarations
        assert isinstance(record, StructDecl) and record.name == ""

    def test_forward_declaration_keeps_its_semicolon(self):
        (forward,) = parse("struct Forward;").declarations
        assert forward.is_forward is True and forward.fields == []

    def test_typedef_record_keeps_its_semicolon(self):
        with pytest.raises(ParseError, match="Expected SEMICOLON"):
            parse("typedef struct { int x; } Point\nint y;")


class TestIntegerGenericArgument:
    def test_integer_is_a_type_expr_named_by_its_decimal_text(self):
        scratch = parse("SharedMemory<float, 64> scratch;").declarations[0]
        element, count = scratch.type.generic_args
        assert element == TypeExpr(base="float")
        assert count == TypeExpr(base="64")
        assert (count.line, count.col) == (1, 21)

    @pytest.mark.parametrize(
        ("literal", "decimal"),
        [("0x40", "64"), ("010", "8"), ("0o17", "15"), ("0b101", "5"), ("7u", "7"), ("9ULL", "9"), ("0", "0")],
    )
    def test_base_is_the_decimal_value(self, literal, decimal):
        declaration = parse(f"Block<{literal}> block;").declarations[0]
        assert declaration.type.generic_args == [TypeExpr(base=decimal)]

    def test_largest_integers(self):
        declaration = parse("Block<9223372036854775807, 0xFFFFFFFFFFFFFFFF> block;").declarations[0]
        assert [argument.base for argument in declaration.type.generic_args] == [
            "9223372036854775807",
            "18446744073709551615",
        ]

    def test_integers_and_types_mix_at_any_depth(self):
        declaration = parse("Map<string, Vector<Block<3, int>>> nested;").declarations[0]
        block = declaration.type.generic_args[1].generic_args[0]
        assert [argument.base for argument in block.generic_args] == ["3", "int"]

    def test_accepted_wherever_a_type_is_read(self):
        f = function(PROGRAMS["integer-generic-arguments"].split("\n", 4)[4])
        assert f.params[0].type.generic_args[1].base == "16"
        local, cast, made = f.body.statements
        assert local.type.generic_args[1].base == "4"
        assert cast.initializer.target_type.generic_args[0].base == "2"
        assert made.initializer.type.generic_args[0].base == "8"

    def test_comparison_is_still_a_comparison(self):
        f = function("bool less(int a, int b) { return a < 4 && b > 2; }")
        assert isinstance(f.body.statements[0].value, BinaryExpr)

    def test_negative_integer_generic_argument_parses_as_const_expr(self):
        declaration = parse("Block<-1> block;").declarations[0]
        (argument,) = declaration.type.generic_args
        assert argument.base == "__const_expr"
        assert isinstance(argument.generic_value, UnaryExpr)
        assert argument.generic_value.op == "-"
        assert isinstance(argument.generic_value.operand, IntLiteral)
        assert argument.generic_value.operand.value == 1


class TestContextualWords:
    def test_stage_words_stay_identifiers(self):
        f = function(PROGRAMS["contextual-words"])
        assert f.name == "compute" and f.gpu is None
        assert [param.name for param in f.params] == ["vertex", "pixel"]
        assert [statement.name for statement in f.body.statements[:2]] == ["workgroup", "instance"]

    def test_stage_words_name_types_and_fields(self):
        record = parse(PROGRAMS["contextual-words"]).declarations[1]
        assert record.name == "pixel"
        assert [field.name for field in record.fields] == ["compute", "vertex", "workgroup", "instance"]

    def test_stage_word_is_read_once_after_the_annotation(self):
        compute, vertex, pixel = parse(PROGRAMS["contextual-words"]).declarations[2:]
        assert (compute.gpu.kind, compute.return_type.base, compute.name) == ("compute", "compute", "compute")
        assert (compute.params[0].type.base, compute.params[0].name) == ("compute", "compute")
        assert (vertex.gpu.kind, vertex.return_type.base, vertex.name) == ("vertex", "vertex", "instance")
        assert (vertex.params[0].vertex_input, vertex.params[0].name) == ("instance", "workgroup")
        assert (pixel.gpu.kind, pixel.return_type.base, pixel.name) == ("pixel", "pixel", "pixel")

    def test_call_named_compute_is_not_a_workgroup_clause(self):
        f = function("@gpu(compute, workgroup = [workgroup(8)]) void entry() {}")
        assert f.gpu.workgroup[0].callee.name == "workgroup"

    def test_class_may_be_named_for_a_stage(self):
        declaration = parse("class vertex { public int instance; public int workgroup() { return 1; } }").declarations[
            0
        ]
        assert isinstance(declaration, ClassDecl) and declaration.name == "vertex"


@pytest.mark.parametrize(
    ("source", "message", "line", "col"),
    [case[1:] for case in REFUSALS + RELATED_REFUSALS],
    ids=[case[0] for case in REFUSALS + RELATED_REFUSALS],
)
def test_refusal_text_and_position(source, message, line, col):
    error = refusal(source)
    assert not isinstance(error, DirectivePlacementError)
    assert str(error) == f"{message} at {line}:{col}"
    assert (error.line, error.col) == (line, col)


@pytest.mark.parametrize(
    ("source", "directive", "line", "col"),
    [case[1:] for case in DIRECTIVE_REFUSALS],
    ids=[case[0] for case in DIRECTIVE_REFUSALS],
)
def test_directive_inside_an_annotated_item_is_out_of_place(source, directive, line, col):
    error = refusal(source)
    assert isinstance(error, DirectivePlacementError)
    assert str(error) == f"Preprocessor directive '#{directive}' must be at file scope at {line}:{col}"


def test_unnamed_vertex_input_is_refused_before_a_directive_is_reached():
    error = refusal("void f(@vertex_input(instance) V)\n#define X 1\n;")
    assert str(error) == f"{VERTEX_INPUT_PLACEMENT} at 1:8"
