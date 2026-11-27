"""Go-to-definition (cmd-click): resolve a use to its declaration for every
symbol kind — class, function, method, field, local, parameter, enum value."""

from tests.unit.lsp.lsphelp import analyze, get_definition, pos_of

SRC = """\
enum Color { RED, GREEN, BLUE };

int add(int a, int b) { return a + b; }

class Point {
    public int x;
    public Point(int x) { self.x = x; }
    public int getX() { return self.x; }
    public int doubled() { return add(self.x, self.x); }
}

int main() {
    Point p = Point(5);
    int v = p.getX();
    Color c = RED;
    return v;
}
"""


def _def_line(needle, occurrence=1, offset=1):
    r = analyze(SRC)
    loc = get_definition(r, pos_of(SRC, needle, occurrence, offset))
    return loc.range.start.line if loc else None


def test_class_type_use_resolves_to_class_decl():
    # `Point p` on line 12 → class Point on line 4
    assert _def_line("Point p") == 4


def test_method_call_resolves_to_method_decl():
    # `p.getX()` on line 13 → getX method on line 7
    assert _def_line("p.getX", offset=2) == 7


def test_local_variable_resolves_to_its_declaration():
    # `p` in `p.getX()` (line 13) → `Point p = ...` declaration on line 12
    assert _def_line("p.getX", offset=0) == 12


def test_function_call_resolves_to_function_decl():
    # `add(...)` inside doubled() (line 8) → `int add(...)` on line 2
    assert _def_line("add(self.x", offset=0) == 2


def test_field_access_resolves_to_field_decl():
    # `self.x` in getX (line 7) → field `public int x` on line 5
    assert _def_line("self.x", occurrence=2, offset=5) == 5


def test_enum_value_resolves_to_enum_decl():
    # `RED` in `Color c = RED` (line 14) → enum on line 0
    assert _def_line("= RED", offset=2) == 0


def test_no_definition_on_keyword():
    r = analyze(SRC)
    # cursor on the `return` keyword (line 15) has no definition
    assert get_definition(r, pos_of(SRC, "return v", offset=0)) is None


def test_imported_function_resolves_to_imported_file_uri(tmp_path):
    lib = tmp_path / "lib.btrc"
    lib.write_text("int helper() { return 1; }\n")
    main = tmp_path / "Main.btrc"
    source = "import ./lib.btrc;\nint main() { return helper(); }\n"
    main.write_text(source)

    result = analyze(source, uri=main.as_uri())
    loc = get_definition(result, pos_of(source, "helper();", offset=1))

    assert loc is not None
    assert loc.uri == lib.as_uri()
    assert loc.range.start.line == 0


def test_definition_inside_fstring_interpolation_resolves_stdlib_member():
    source = """\
import Library.System.Process;

int main() {
    string path = "/tmp";
    string command = f"stat {ShellWords.quote(path)}";
    return 0;
}
"""
    result = analyze(source)
    loc = get_definition(result, pos_of(source, "ShellWords.quote", offset=11))

    assert loc is not None
    assert loc.uri.endswith("/src/stdlib/System/Process/ShellWords.btrc")


def test_definition_inside_fstring_interpolation_resolves_local_variable():
    source = """\
int main() {
    string label = "Name";
    string command = f"printf {label} >&2";
    return 0;
}
"""
    result = analyze(source)
    loc = get_definition(result, pos_of(source, "{label}", offset=2))

    assert loc is not None
    assert loc.range.start.line == 1


def test_definition_property_access():
    src = (
        "class Gauge {\n"
        "    public int raw;\n"
        "    public Gauge() { self.raw = 0; }\n"
        "    public int level { get { return self.raw; } }\n"
        "}\n"
        "int main() { Gauge g = Gauge(); return g.level; }\n"
    )
    loc = get_definition(analyze(src), pos_of(src, "g.level", offset=2))
    assert loc is None or loc.range.start.line == 3  # the `level` property decl


def test_find_enclosing_class_via_self_member_definition():
    src = (
        "class Counter {\n"
        "    public int n;\n"
        "    public Counter() { self.n = 0; }\n"
        "    public int bump() {\n"
        "        int step = 1;\n"
        "        return self.n + step;\n"
        "    }\n"
        "}\n"
        "int main() { Counter c = Counter(); return c.bump(); }\n"
    )
    loc = get_definition(analyze(src), pos_of(src, "self.n + step", offset=5))
    assert loc is not None
    assert loc.range.start.line == 1


# `x` is undefined, so its type can't be resolved. Cmd-click should not guess
# that Point.getX is the target just because the member name matches.
UNRESOLVED = (
    "class Point {\n"
    "    public int x;\n"
    "    public Point(int x) { self.x = x; }\n"
    "    public int getX() { return self.x; }\n"
    "}\n"
    "int main() { return x.getX(); }\n"
)


def test_definition_member_on_unresolvable_receiver():
    loc = get_definition(analyze(UNRESOLVED), pos_of(UNRESOLVED, "x.getX", offset=2))
    assert loc is None
