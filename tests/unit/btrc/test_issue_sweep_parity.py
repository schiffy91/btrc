"""Dual-compiler parity tests for issues #256, #257, #258, #259, and #260."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.btrc.diagnostic_harness import diagnostic_identity
from tests.unit.btrc.dual_frontend_harness import (
    REPO,
    compile_snippet_pair,
    strict_c11_matrix,
)
from tests.unit.btrc.production_readiness_harness import compile_diagnostic_pair


def _compile_stdlib_diagnostic_pair(
    semantic_btrcc: Path, tmp_path: Path, source: str
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    program = tmp_path / "importing_probe.btrc"
    program.write_text(source)
    selfhost = subprocess.run(
        [str(semantic_btrcc), str(program)],
        cwd=REPO,
        env={**os.environ, "BTRC_HOME": str(REPO / "src")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    reference = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", str(program), "--no-cache"],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    return selfhost, reference


def _compile_stdlib_pair(
    semantic_btrcc: Path, tmp_path: Path, source: str, stem: str
) -> tuple[tuple[str, Path], tuple[str, Path]]:
    program = tmp_path / f"{stem}.btrc"
    program.write_text(source)
    selfhost_c = tmp_path / f"{stem}_selfhost.c"
    reference_c = tmp_path / f"{stem}_reference.c"
    selfhost = subprocess.run(
        [str(semantic_btrcc), "--emit-c", str(program)],
        cwd=REPO,
        env={**os.environ, "BTRC_HOME": str(REPO / "src")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    selfhost_c.write_text(selfhost.stdout)
    reference = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(program),
            "--no-cache",
            "-o",
            str(reference_c),
        ],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / f"{stem}_cache")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert reference.returncode == 0, reference.stderr
    return ("selfhost", selfhost_c), ("reference", reference_c)


def test_c_for_header_releases_discarded_managed_results(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #256: C-for init and update headers release discarded managed results in both compilers."""
    source = """
int liveCount = 0;

class Token {
    public int id;
    public Token(int id) {
        self.id = id;
        liveCount = liveCount + 1;
    }
    public void __del__() {
        liveCount = liveCount - 1;
    }
}

Token makeToken(int id) { return new Token(id); }
string makeStr(int id) { return f"tok-{id}"; }

int main() {
    int i = 0;
    for (makeToken(1); i < 3; makeToken(i + 10)) {
        i = i + 1;
    }
    if (liveCount != 0) { return 1; }
    for (i = 0, makeToken(2), makeStr(2); i < 4; i++, makeToken(i + 20), makeStr(i)) {
        if (i == 2) { continue; }
    }
    if (liveCount != 0) { return 2; }
    for (int j = 0; j < 2; makeToken(j + 30)) {
        j = j + 1;
    }
    if (liveCount != 0) { return 3; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "c_for_discarded_managed")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_discarded_tuple_literal_and_raw_string_pointer_and_sizeof_enum(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #258 items 1, 2, 3, and 8a: discarded tuple, try address-of, null string*, sizeof(enum)."""
    source = """
enum Size { SMALL = 1, LARGE = 2 };

int main() {
    int i = 0;
    int j = 0;
    (j = 1, i = i + 1);
    for (int k = 0; k < 2; (j = j + 1, k = k + 1)) {
        i = i + 1;
    }
    if (i != 3 || j != 3) { return 1; }

    string value = "hello";
    string* view = &value;
    try {
        value = "world";
    } catch (string e) {
        return 2;
    }
    if (*view != "world") { return 3; }

    string* p = null;
    if (p != null) { return 4; }

    size_t sz = sizeof(LARGE);
    if (sz != sizeof(int)) { return 5; }

    int selfSized = (int)sizeof(selfSized);
    if (selfSized != (int)sizeof(int)) { return 6; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue258_accepted")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_generic_field_sizeof_type_parameter_and_global_shadowing(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Generic class field array bounds resolve sizeof(T) even beside a same-named global."""
    source = """
int T = 99;

class TypeSizedBuffer<T> {
    public int values[sizeof(T)];

    public TypeSizedBuffer(int value) {
        self.values[0] = value;
    }
}

int main() {
    TypeSizedBuffer<int> sized = new TypeSizedBuffer<int>(23);
    int first = sized.values[0];
    delete sized;
    if (first != 23 || T != 99) { return 1; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "generic_field_sizeof_t")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_stdlib_import_reports_source_line_numbers(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #257: importing stdlib programs report source line numbers, not combined offsets."""
    source = 'import Library.Core.Text.Strings;\n\nint main() {\n    int x = "hello";\n    return 0;\n}\n'
    expected = ("Cannot assign 'string' to variable 'x' of type 'int'", 4, 5)
    selfhost, reference = _compile_stdlib_diagnostic_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode != 0, selfhost.stderr
    assert reference.returncode != 0, reference.stderr
    assert diagnostic_identity(selfhost.stderr) == expected, selfhost.stderr
    assert diagnostic_identity(reference.stderr) == expected, reference.stderr


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            'int main() {\n    (int, string) w[2] = {(1, "a"), (2, "b")};\n    int x = w._0;\n    return x;\n}\n',
            ("Cannot access tuple field '_0' on 'Tuple<int, string>[]'", 3, 13),
            id="issue258-tuple-array-field-access",
        ),
        pytest.param(
            "int main() {\n    (int, int) t = (1, 2);\n    int x = (int)t;\n    return x;\n}\n",
            ("Cannot cast 'Tuple<int, int>' to 'int'", 3, 13),
            id="issue258-tuple-cast",
        ),
        pytest.param(
            "int main() {\n    (int, int) t = (1, 2);\n    if (t) { return 1; }\n    return 0;\n}\n",
            ("If statement requires a scalar condition, got 'Tuple<int, int>'", 3, 9),
            id="issue258-tuple-if-condition",
        ),
        pytest.param(
            "int main() {\n    { int gone = 1; (void)gone; }\n    size_t s = sizeof(gone);\n    return (int)s;\n}\n",
            ("Unknown type or identifier 'gone' in sizeof", 3, 23),
            id="issue258-sizeof-out-of-scope",
        ),
        pytest.param(
            "class BadSized<T> {\n    public int values[sizeof(UnknownType)];\n}\nint main() { return 0; }\n",
            ("Unknown type or identifier 'UnknownType' in sizeof", 2, 30),
            id="issue258-sizeof-unknown-in-generic-field",
        ),
        pytest.param(
            "int main() {\n    var n = sizeof(n);\n    return (int)n;\n}\n",
            ("Unknown type or identifier 'n' in sizeof", 2, 20),
            id="issue258-sizeof-inferred-var-self",
        ),
        pytest.param(
            "@realtime int f(int n) {\n    int* q = &n;\n    for (int i = 0; i < n; i++) { (*q)++; }\n    return n;\n}\nint main() { return f(1); }\n",
            (
                "@realtime callable 'f' reaches forbidden blocking operation 'unproven C-style loop' via f",
                3,
                5,
            ),
            id="issue260-realtime-bound-address-escape",
        ),
        pytest.param(
            "@realtime int f() {\n    int s = 0;\n    for (signed char i = 0; i < 200; i++) { s = s + 1; }\n    return s;\n}\nint main() { return f(); }\n",
            (
                "@realtime callable 'f' reaches forbidden blocking operation 'unproven C-style loop' via f",
                3,
                5,
            ),
            id="issue260-realtime-narrow-induction-overflow",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "struct S { Probe p; };\n"
            "struct S make() { Probe local = new Probe(1); struct S s = {local}; return s; }\n"
            "int main() { return 0; }\n",
            (
                "Return type of function 'make' cannot be nonescaping struct 'S'; its managed fields are borrowed references that it never retains",
                3,
                1,
            ),
            id="issue258-shallow-struct-return-escape",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "struct S { Probe p; };\n"
            "struct S g;\n"
            "int main() { return 0; }\n",
            (
                "Global 'g' cannot store nonescaping struct 'S'; its managed fields are borrowed references that it never retains",
                3,
                1,
            ),
            id="issue258-shallow-struct-global",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "struct S { Probe p; };\n"
            "class Holder { public struct S s; }\n"
            "int main() { return 0; }\n",
            (
                "Field 'Holder.s' cannot store nonescaping struct 'S'; its managed fields are borrowed references that it never retains",
                3,
                23,
            ),
            id="issue258-shallow-struct-class-field",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "struct S { Probe p; };\n"
            "int main() { Probe p = new Probe(1); struct S s = {p}; var f = () => s.p.id; return f(); }\n",
            ("A lambda cannot capture nonescaping struct 's'", 3, 64),
            id="issue258-shallow-struct-lambda-capture",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "struct S { Probe p; };\n"
            "int main() { Probe p1 = new Probe(1); struct S s = {p1}; { Probe p2 = new Probe(2); s = {p2}; } return s.p.id; }\n",
            (
                "Cannot store shorter-lived owner 'p2' into nonescaping struct 's'; its managed fields are borrowed references that it never retains",
                3,
                85,
            ),
            id="issue258-shallow-struct-shorter-lived-assign",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "enum class E { Hold(Probe p), Empty }\n"
            "int main() { Probe p = new Probe(1); E e = E.Hold(p); p = new Probe(2); return 0; }\n",
            ("Cannot reassign borrowed owner 'p' while 'e' still borrows it", 3, 55),
            id="issue258-borrowed-owner-reassign-rich-enum",
        ),
        pytest.param(
            "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            "struct S { Probe p; };\n"
            "int main() { Probe p = new Probe(1); struct S s = {p}; p = new Probe(2); return s.p.id; }\n",
            ("Cannot reassign borrowed owner 'p' while 's' still borrows it", 3, 56),
            id="issue258-borrowed-owner-reassign-struct",
        ),
        pytest.param(
            "int main() { int a = 1; int b = 2; int* ptr = &a; Span<int> s = Span(ptr, 1); ptr = &b; return s.length; }\n",
            ("Cannot reassign borrowed owner 'ptr' while 's' still borrows it", 1, 79),
            id="issue258-borrowed-owner-reassign-span",
        ),
        pytest.param(
            "int main() { var f = () => [1, 2]; return 0; }\n",
            (
                "List literal needs the Vector class; add 'import Library.Core.Collections.Vector;'",
                1,
                28,
            ),
            id="issue259-undeclared-vector-lambda-expr",
        ),
        pytest.param(
            "int main() { var f = () => { return [1, 2]; }; return 0; }\n",
            (
                "List literal needs the Vector class; add 'import Library.Core.Collections.Vector;'",
                1,
                37,
            ),
            id="issue259-undeclared-vector-lambda-return",
        ),
        pytest.param(
            "void f(void* p) {}\nint main() { f([1, 2]); return 0; }\n",
            (
                "List literal needs the Vector class; add 'import Library.Core.Collections.Vector;'",
                2,
                16,
            ),
            id="issue259-undeclared-vector-argument",
        ),
        pytest.param(
            "int main() { bool c = true; for x in (c ? [1] : [2]) { int y = x; } return 0; }\n",
            (
                "List literal needs the Vector class; add 'import Library.Core.Collections.Vector;'",
                1,
                43,
            ),
            id="issue259-undeclared-vector-conditional-for-in",
        ),
        pytest.param(
            "int main() { int a = ([1, 2], 3)._1; return a; }\n",
            (
                "List literal needs the Vector class; add 'import Library.Core.Collections.Vector;'",
                1,
                23,
            ),
            id="issue259-undeclared-vector-tuple",
        ),
    ],
)
def test_issue_sweep_diagnostic_parity(
    tmp_path: Path,
    semantic_btrcc: Path,
    source: str,
    expected: tuple[str, int, int],
) -> None:
    """Issues #258, #259, #260: matching diagnostics, source line numbers, and columns in both compilers."""
    selfhost, reference = compile_diagnostic_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode != 0, selfhost.stderr
    assert reference.returncode != 0, reference.stderr
    assert diagnostic_identity(selfhost.stderr) == expected, selfhost.stderr
    assert diagnostic_identity(reference.stderr) == expected, reference.stderr


def test_issue258_class_tuple_ownership_cycles_and_indexed_receiver_retention(
    tmp_path: Path, semantic_btrcc: Path
) -> None:
    """Issue #258 item 5: class tuple fields/arrays retain, collect cycles, and indexed stores retain receivers."""
    source = """
int g_destroyed = 0;
int g_cycle_freed = 0;

class Probe {
    public int id;
    public Probe(int id) { self.id = id; }
    public void __del__() { g_destroyed = g_destroyed + 1; }
}

class Box {
    public (int, Probe) pair;
    public Box(Probe p) { self.pair = (10, p); }
}

class PairBox {
    public (Probe, Probe) pair;
    public PairBox(Probe a, Probe b) { self.pair = (a, b); }
}

class Grid {
    public (int, Probe) items[2];
    public Grid(Probe a, Probe b) {
        self.items[0] = (1, a);
        self.items[1] = (2, b);
    }
}

class Node {
    public (int, Node?) edge;
    public Node(int tag) {
        Node? none = null;
        self.edge = (tag, none);
    }
    public void __del__() { g_cycle_freed = g_cycle_freed + 1; }
}

class Holder {
    public int nums[2];
    public (int, Probe?) slots[2];
    public Holder() {
        Probe? none = null;
        self.nums[0] = 0;
        self.nums[1] = 0;
        self.slots[0] = (0, none);
        self.slots[1] = (0, none);
    }
}

Holder? g_holder = null;

int dropHolderIndex() {
    g_holder = null;
    return 0;
}

int dropHolderInt() {
    g_holder = null;
    return 99;
}

Probe dropHolderProbe() {
    g_holder = null;
    return new Probe(77);
}

Box makeBox() {
    Probe local = new Probe(42);
    return new Box(local);
}

Grid makeGrid() {
    Probe a = new Probe(11);
    Probe b = new Probe(22);
    return new Grid(a, b);
}

void makeCycle() {
    Node a = new Node(1);
    Node b = new Node(2);
    Node? bp = b;
    Node? ap = a;
    a.edge = (1, bp);
    b.edge = (2, ap);
}

int main() {
    Box b = makeBox();
    if (b.pair._0 + b.pair._1.id != 52 || g_destroyed != 0) { return 1; }

    PairBox pb = new PairBox(new Probe(1), new Probe(2));
    pb.pair = (pb.pair._1, pb.pair._0);
    if (pb.pair._0.id * 10 + pb.pair._1.id != 21 || g_destroyed != 0) { return 2; }

    Grid g = makeGrid();
    g.items[0]._1 = new Probe(33);
    if (g.items[0]._1.id + g.items[1]._1.id != 55 || g_destroyed != 1) { return 3; }

    makeCycle();
    if (g_cycle_freed != 2) { return 4; }

    g_holder = new Holder();
    g_holder.nums[dropHolderIndex()] = 7;
    g_holder = new Holder();
    g_holder.nums[0] = dropHolderInt();
    g_holder = new Holder();
    g_holder.slots[dropHolderIndex()]._1 = new Probe(55);
    g_holder = new Holder();
    g_holder.slots[0]._1 = dropHolderProbe();
    if (g_destroyed != 3) { return 5; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue258_tuple_and_receiver")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue258_lambda_captured_array_for_in(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #258 item 6: for-in over lambda-captured fixed, VLA, char[], immediate, and nested arrays."""
    source = """
int sumVla(int n) {
    int arr[n];
    for (int i = 0; i < n; i++) { arr[i] = i + 1; }
    var sum = () => {
        int total = 0;
        for v in arr { total = total + v; }
        return total;
    };
    return sum();
}

int main() {
    int fixed[9] = [1, 2, 3, 4, 5, 6, 7, 8, 9];
    var sumFixed = () => {
        int total = 0;
        for v in fixed { total = total + v; }
        return total;
    };
    if (sumFixed() != 45) { return 1; }

    int imm = (() => {
        int total = 0;
        for v in fixed { total = total + v; }
        return total;
    })();
    if (imm != 45) { return 2; }

    var outer = () => {
        var inner = () => {
            int total = 0;
            for v in fixed { total = total + v; }
            return total;
        };
        return inner();
    };
    if (outer() != 45) { return 3; }

    char chars[] = "abcd";
    var countChars = () => {
        int n = 0;
        for c in chars {
            if (c != 0) { n = n + 1; }
        }
        return n;
    };
    if (countChars() != 4) { return 4; }
    if (sumVla(6) != 21) { return 5; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue258_lambda_array_for_in")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue259_collection_literals_typedefs_and_globals(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #259: empty-first literals, declared ternaries, collection typedefs, global &base, and numeric widening."""
    source = """
import Library.Core.Collections.Vector;
import Library.Core.Collections.Map;

typedef Vector<double> Weights;
typedef Vector<double> Doubles;
typedef Map<string, Vector<double>> DirectTable;
typedef Map<string, Doubles> ChainedTable;

int base = 7;
var basePtr = &base;

class Animal {
    public int legs;
    public Animal(int legs) { self.legs = legs; }
}
class Dog extends Animal { public Dog() { self.legs = 4; } }
class Bird extends Animal { public Bird() { self.legs = 2; } }

int totalLegs(Vector<Animal> zoo) {
    int sum = 0;
    for a in zoo { sum = sum + a.legs; }
    return sum;
}

Vector<Animal> makeZoo(bool both) {
    return both ? [Dog(), Bird()] : [Bird()];
}

int main() {
    var emptyFirstMap = {"a": [], "b": [1.5, 2.5]};
    if (emptyFirstMap.get("a").length != 0 || emptyFirstMap.get("b").length != 2) { return 1; }

    var emptyFirstList = [[], [1.5]];
    if (emptyFirstList.get(0).length != 0 || emptyFirstList.get(1).length != 1) { return 2; }

    var emptyFirstNestedMap = {"a": {}, "b": {"x": 4}};
    if (emptyFirstNestedMap.get("a").length != 0 || emptyFirstNestedMap.get("b").get("x") != 4) { return 3; }

    bool flag = true;
    Vector<Animal> zoo = flag ? [Dog(), Bird()] : [Bird()];
    if (totalLegs(zoo) != 6) { return 4; }
    zoo = !flag ? [Dog()] : [Bird(), Dog()];
    if (totalLegs(zoo) != 6) { return 5; }
    if (totalLegs(flag ? [Dog(), Bird()] : [Bird()]) != 6) { return 6; }
    if (totalLegs(makeZoo(true)) != 6 || totalLegs(makeZoo(false)) != 2) { return 7; }

    DirectTable dt = {"a": [1.5, 2.5]};
    if (dt.get("a").length != 2) { return 8; }
    Vector<Weights> vw = [[1.5], [2.5, 3.5]];
    if (vw.length != 2 || vw.get(1).length != 2) { return 9; }
    Vector<Weights> vw2 = [];
    vw2.push([9.5]);
    if (vw2.get(0).length != 1) { return 10; }
    Map<string, Doubles> md = {"k": [1.0, 2.0]};
    if (md.get("k").length != 2) { return 11; }
    ChainedTable ct = {"k": [3.0]};
    if (ct.get("k").length != 1) { return 12; }

    if (*basePtr != 7) { return 13; }

    var widenedMap = {"a": 'c', "b": 300};
    if (widenedMap.get("a") != 'c' || widenedMap.get("b") != 300) { return 14; }
    var widenedList = [1, 2.5];
    if (widenedList.get(0) != 1.0 || widenedList.get(1) != 2.5) { return 15; }
    return 0;
}
"""
    selfhost, reference = _compile_stdlib_pair(semantic_btrcc, tmp_path, source, "issue259_positive")
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


_STDLIB_COLL = (
    "import Library.Core.Collections.Vector;\n"
    "import Library.Core.Collections.Map;\n"
    "import Library.Core.Collections.Set;\n"
)
_ANIMALS = (
    "class Animal { public int legs; public Animal(int legs) { self.legs = legs; } }\n"
    "class Dog extends Animal { public Dog() { self.legs = 4; } }\n"
    "class Bird extends Animal { public Bird() { self.legs = 2; } }\n"
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            _STDLIB_COLL
            + "class Probe { public int id; public Probe(int id) { self.id = id; } }\n"
            + "struct S { Probe p; };\n"
            + "int main() { Vector<struct S> v = []; return v.length; }\n",
            (
                "Variable 'v' cannot contain nonescaping struct 'S' in aggregate or managed storage",
                6,
                14,
            ),
            id="issue258-shallow-struct-vector",
        ),
        pytest.param(
            _STDLIB_COLL + "void f(Set<int> s) {}\nint main() { f([1, 2]); return 0; }\n",
            ("Argument 's' to 'f()' expects 'Set<int>' but got 'Vector<int>'", 5, 16),
            id="issue259-set-list-literal-arg",
        ),
        pytest.param(
            _STDLIB_COLL + "void f(Set<int> s) {}\nint main() { f([]); return 0; }\n",
            ("Argument 's' to 'f()' expects 'Set<int>' but got 'Vector<int>'", 5, 16),
            id="issue259-set-empty-list-arg",
        ),
        pytest.param(
            _STDLIB_COLL + "void f(int* p) {}\nint main() { f([1, 2]); return 0; }\n",
            ("Argument 'p' to 'f()' expects 'int*' but got 'Vector<int>'", 5, 16),
            id="issue259-ptr-list-literal-arg",
        ),
        pytest.param(
            _STDLIB_COLL + "void f(int a[]) {}\nint main() { f([1, 2]); return 0; }\n",
            ("Argument 'a' to 'f()' expects 'int[]' but got 'Vector<int>'", 5, 16),
            id="issue259-array-list-literal-arg",
        ),
        pytest.param(
            _STDLIB_COLL + 'void f(Set<int> s) {}\nint main() { f({"a": 1}); return 0; }\n',
            (
                "Argument 's' to 'f()' expects 'Set<int>' but got 'Map<string, int>'",
                5,
                16,
            ),
            id="issue259-set-map-literal-arg",
        ),
        pytest.param(
            _STDLIB_COLL + 'int main() { var f = (Vector<int> v) => v.length; return f(["x"]); }\n',
            ("Argument 1 to 'f()' expects 'int' elements but got 'string'", 4, 61),
            id="issue259-fnptr-vector-bad-element",
        ),
        pytest.param(
            _STDLIB_COLL + 'void f(Vector<int> v, int n) {}\nint main() { f(["x"], "y"); return 0; }\n',
            ("Argument 'v' to 'f()' expects 'int' elements but got 'string'", 5, 17),
            id="issue259-arg-element-order-first",
        ),
        pytest.param(
            _STDLIB_COLL + 'void f(int n, Vector<int> v) {}\nint main() { f("y", ["x"]); return 0; }\n',
            ("Argument 'n' to 'f()' expects 'int' but got 'string'", 5, 16),
            id="issue259-arg-element-order-second",
        ),
        pytest.param(
            _STDLIB_COLL
            + _ANIMALS
            + "int main() { bool c = true; Vector<Animal> zoo = c ? [Dog(), 3] : [Bird()]; return zoo.length; }\n",
            ("Initializer for 'zoo' expects 'Animal*' elements but got 'int'", 7, 62),
            id="issue259-declared-ternary-bad-element",
        ),
        pytest.param(
            _STDLIB_COLL
            + _ANIMALS
            + "int main() { bool c = true; var zoo = c ? [Dog()] : [Bird()]; return zoo.length; }\n",
            (
                "Ternary branches have incompatible types 'Vector<Dog*>' and 'Vector<Bird*>'",
                7,
                39,
            ),
            id="issue259-untyped-ternary-spelling",
        ),
        pytest.param(
            _STDLIB_COLL + "var values = [];\nint main() { return 0; }\n",
            (
                "Global 'values' requires a C constant/address initializer for static storage",
                4,
                1,
            ),
            id="issue259-global-empty-list",
        ),
        pytest.param(
            _STDLIB_COLL + "var pair = ([1, 2], 3);\nint main() { return 0; }\n",
            (
                "Global 'pair' requires a C constant/address initializer for static storage",
                4,
                1,
            ),
            id="issue259-global-tuple-list",
        ),
        pytest.param(
            _STDLIB_COLL
            + 'int main() { char buf[4] = "hi"; char* raw = buf; var m = {"a": "x", "b": raw}; return m.length; }\n',
            (
                "Map value 1 cannot implicitly convert raw 'char*' storage to managed 'string' because its ownership is not proven; transfer fresh storage with __btrc_string_adopt() or make an explicit copy",
                4,
                75,
            ),
            id="issue259-raw-char-in-inferred-map",
        ),
        pytest.param(
            _STDLIB_COLL
            + 'int main() { char buf[4] = "hi"; char* raw = buf; var xs = ["x", raw]; return xs.length; }\n',
            (
                "List element 1 cannot implicitly convert raw 'char*' storage to managed 'string' because its ownership is not proven; transfer fresh storage with __btrc_string_adopt() or make an explicit copy",
                4,
                66,
            ),
            id="issue259-raw-char-in-inferred-list",
        ),
        pytest.param(
            _STDLIB_COLL + 'Map<string, int> f() { return {"a": "x"}; }\nint main() { return 0; }\n',
            ("Return value expects 'int' elements but got 'string'", 4, 37),
            id="issue259-return-map-value-wording",
        ),
        pytest.param(
            'int main() { var f = (int x) => x; return f("x"); }\n',
            ("Argument 1 to 'f()' expects 'int' but got 'string'", 1, 45),
            id="issue259-positional-argument-wording",
        ),
    ],
)
def test_issue259_stdlib_diagnostic_parity(
    tmp_path: Path,
    semantic_btrcc: Path,
    source: str,
    expected: tuple[str, int, int],
) -> None:
    """Issues #258, #259: matching stdlib diagnostics, source line numbers, and columns in both compilers."""
    selfhost, reference = _compile_stdlib_diagnostic_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode != 0, selfhost.stderr
    assert reference.returncode != 0, reference.stderr
    assert diagnostic_identity(selfhost.stderr) == expected, selfhost.stderr
    assert diagnostic_identity(reference.stderr) == expected, reference.stderr
