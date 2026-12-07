"""Dual-compiler parity tests for issues #255, #256, #257, #258, #259, and #260."""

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
        pytest.param(
            "typedef void V;\nint f(V x) { return 0; }\nint main() { return 0; }\n",
            (
                "A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'",
                2,
                7,
            ),
            id="issue260-typedef-void-named-param",
        ),
        pytest.param(
            "typedef void V;\nint f(V, int a);\nint main() { return 0; }\n",
            (
                "A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'",
                2,
                7,
            ),
            id="issue260-typedef-void-multiple-params",
        ),
        pytest.param(
            "typedef void V;\nint f(const V);\nint main() { return 0; }\n",
            (
                "A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'",
                2,
                7,
            ),
            id="issue260-typedef-void-const-use",
        ),
        pytest.param(
            "typedef const void CV;\nint f(CV);\nint main() { return 0; }\n",
            (
                "A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'",
                2,
                7,
            ),
            id="issue260-typedef-const-void",
        ),
        pytest.param(
            "typedef int Int;\nint f(Int) { return 0; }\nint main() { return 0; }\n",
            (
                "Parameter name required: only a function prototype without a body may omit it",
                2,
                7,
            ),
            id="issue260-unnamed-nonvoid-typedef-def",
        ),
        pytest.param(
            'int f(int);\nint main() { return f("bad"); }\n',
            ("Argument 1 to 'f()' expects 'int' but got 'string'", 2, 23),
            id="issue260-unnamed-param-arg-type-label",
        ),
        pytest.param(
            "int f(int, int b);\nint main() { return f(b=1); }\n",
            ("'f()' missing required argument 1", 2, 21),
            id="issue260-unnamed-param-missing-arg-label",
        ),
        pytest.param(
            "struct Buf { int n; int data[]; };\nvoid f(struct Buf);\nint main() { return 0; }\n",
            (
                "Parameter 1 of 'f' uses struct 'Buf' with a flexible array member by value; use a pointer",
                2,
                8,
            ),
            id="issue260-unnamed-param-fam-label",
        ),
        pytest.param(
            "int f(int a = 1, int);\nint main() { return 0; }\n",
            ("Non-default parameter 2 follows default parameter", 1, 18),
            id="issue260-unnamed-param-default-order-label",
        ),
        pytest.param(
            "typedef int Values[];\nint main() { return 0; }\n",
            (
                "Typedef 'Values' requires an array bound; write 'typedef T[] Values;' for a pointer-valued array",
                1,
                13,
            ),
            id="issue260-typedef-unsized-array-suffix",
        ),
        pytest.param(
            "typedef int Row[3];\nRow make() { Row r = {1, 2, 3}; return r; }\nint main() { return 0; }\n",
            ("Function 'make' cannot return an array outside @gpu", 2, 1),
            id="issue260-typedef-array-return-refused",
        ),
        pytest.param(
            "struct Fam { int n; int data[]; };\ntypedef struct Fam BadRow[2];\ntypedef BadRow BadMat[2];\nint main() { BadMat m; return 0; }\n",
            (
                "Variable 'm' uses struct 'Fam' with a flexible array member by value; use a pointer",
                4,
                14,
            ),
            id="issue260-typedef-nested-fam-array-refused",
        ),
        pytest.param(
            "int main() { enum Missing x = 0; return 0; }\n",
            (
                "Unknown enum 'Missing'; declare it, or import the C source that declares it",
                1,
                14,
            ),
            id="issue260-unknown-enum-tag-bare",
        ),
        pytest.param(
            "#include <stdio.h>\nint main() { enum Missing x = 0; return 0; }\n",
            (
                "Unknown enum 'Missing'; declare it, or import the C source that declares it",
                2,
                14,
            ),
            id="issue260-unknown-enum-tag-angle-include",
        ),
        pytest.param(
            "class my_t { public int x; }\nstruct Bad { int n; my_t items[]; };\nint main() { return 0; }\n",
            (
                "Flexible array member 'Bad.items' cannot hold managed type 'my_t'",
                2,
                26,
            ),
            id="issue260-managed-class-ending-in-t-fam",
        ),
        pytest.param(
            "struct Buf { int n; int data[]; };\nint f(struct Buf* p) { return p->data.len; }\nint main() { return 0; }\n",
            ("'int[]' has no member 'len'", 2, 31),
            id="issue260-fam-dot-len",
        ),
        pytest.param(
            "struct Fixed { int data[4]; };\nint f(struct Fixed* p) { return p->data.len; }\nint main() { return 0; }\n",
            ("'int[]' has no member 'len'", 2, 33),
            id="issue260-fixed-array-member-dot-len",
        ),
        pytest.param(
            "struct Buf { int n; int data[]; };\nint f(struct Buf* p) { return p->data.len(); }\nint main() { return 0; }\n",
            ("'int[]' has no member 'len'", 2, 31),
            id="issue260-fam-dot-len-call",
        ),
        pytest.param(
            "struct Pt { int x; };\nint f() { struct Pt a[2] = {{1}, {2}}; return a.x; }\nint main() { return 0; }\n",
            ("'Pt[]' has no member 'x'", 2, 47),
            id="issue260-struct-array-dot-member",
        ),
        pytest.param(
            "class Box<T> {\n"
            "    public T value;\n"
            "    public Box(T value) { self.value = value; }\n"
            "    public int f() {\n"
            "        var fn = int function(int k) { return k + 1; };\n"
            "        return fn(1);\n"
            "    }\n"
            "}\n"
            "int main() { Box<int> b = new Box<int>(1); return b.f(); }\n",
            ("Lambda expressions are not supported inside generic declarations", 5, 18),
            id="issue255-function-literal-lambda-in-generic",
        ),
        pytest.param(
            "class Box<T> {\n"
            "    public T value;\n"
            "    public Box(T value) { self.value = value; }\n"
            "    public int f() {\n"
            "        var fn = int function(int k) {\n"
            "            Box<(T, int)>? next = null;\n"
            "            (void)next;\n"
            "            return k + 1;\n"
            "        };\n"
            "        return fn(1);\n"
            "    }\n"
            "}\n"
            "int main() { Box<int> b = new Box<int>(1); return b.f(); }\n",
            ("Lambda expressions are not supported inside generic declarations", 5, 18),
            id="issue255-function-literal-lambda-growing-type-in-generic",
        ),
        pytest.param(
            "class Util {\n"
            "    public int loop<T>(T x) {\n"
            "        (T, int) pair = (x, 1);\n"
            "        return self.loop(pair);\n"
            "    }\n"
            "}\n"
            "class Box<T> {\n"
            "    public T value;\n"
            "    public Box(T value) { self.value = value; }\n"
            "    public int live(Util u) { return u.loop(self.value); }\n"
            "}\n"
            "int main() { Box<int> b = new Box<int>(1); Util u = new Util(); return b.live(u); }\n",
            (
                "Generic method 'Util.loop' grows its own type arguments through this use, so its specializations never end",
                4,
                16,
            ),
            id="issue255-called-growing-generic-method-in-class",
        ),
        pytest.param(
            "class Util {\n"
            "    public int loop<T>(T x) {\n"
            "        (T, int) pair = (x, 1);\n"
            "        return self.loop(pair);\n"
            "    }\n"
            "}\n"
            "class Box<T> {\n"
            "    public T value;\n"
            "    public Box(T value) { self.value = value; }\n"
            "    public int liveProp { get { Util u = new Util(); return u.loop(self.value); } }\n"
            "}\n"
            "int main() { Box<int> b = new Box<int>(1); return b.liveProp; }\n",
            (
                "Generic method 'Util.loop' grows its own type arguments through this use, so its specializations never end",
                4,
                16,
            ),
            id="issue255-called-growing-generic-method-in-property",
        ),
        pytest.param(
            "struct Buffer { int count; int data[]; };\n"
            "class Reader {\n"
            "    public T get<T>(T* p) { return *p; }\n"
            "}\n"
            "int main() {\n"
            "    Reader r = new Reader();\n"
            "    struct Buffer* p = null;\n"
            "    var f = () => r.get(p).count;\n"
            "    return f();\n"
            "}\n",
            (
                "Generic argument 1 for 'Reader.get' uses struct 'Buffer' with a flexible array member by value; use a pointer",
                8,
                19,
            ),
            id="issue255-lambda-inferred-fam-generic-method",
        ),
        pytest.param(
            "struct Buffer { int count; int data[]; };\n"
            "class Reader {\n"
            "    class T get<T>(T* p) { return *p; }\n"
            "}\n"
            "int main() {\n"
            "    struct Buffer* p = null;\n"
            "    return Reader.get(p).count;\n"
            "}\n",
            (
                "Generic argument 1 for 'Reader.get' uses struct 'Buffer' with a flexible array member by value; use a pointer",
                7,
                12,
            ),
            id="issue255-static-generic-call-fam",
        ),
        pytest.param(
            "struct Buffer { int count; int data[]; };\n"
            "class Reader {\n"
            "    class int pair<T>(T* p, int n) { (void)p; return n; }\n"
            "}\n"
            "int main() {\n"
            "    struct Buffer* p = null;\n"
            '    return Reader.pair(p, "bad");\n'
            "}\n",
            (
                "Generic argument 1 for 'Reader.pair' uses struct 'Buffer' with a flexible array member by value; use a pointer",
                7,
                12,
            ),
            id="issue255-static-generic-call-fam-arg-order",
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


def test_issue260_parameter_lists_typedef_arrays_and_fn_ptr_statements(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #260 items 2, 3, 4: prototype name mismatch, typedef void, typedef arrays, and bare-type fn-ptr statements."""
    source = """
typedef void V;
typedef V V2;

int addOne(int);
int addOne(int a);
int addOne(int b) { return b + 1; }

int answer(V);
int answer(V2) { return 42; }

class Service {
    public int ping(V) { return 7; }
}

interface Pingable {
    int ping(V);
}

typedef int Row[3];
typedef Row Mat[2];
typedef Row RowAlias;
typedef int Pair[2], *IntPtr;
typedef struct Pt { int x; int y; } PtArr[2];
typedef char Tag[4];

Row gRow = {10, 20, 30};

int sumRow(Row r) {
    if (sizeof(r) != sizeof(int*)) { return -1; }
    return r[0] + r[1] + r[2];
}

int sumMat(Mat m) {
    if (sizeof(m) != sizeof(Row*) || sizeof(m[0]) != sizeof(Row)) { return -1; }
    return m[0][0] + m[0][2] + m[1][1];
}

typedef int Count;
typedef Count (*CountFn)(Count);

Count incCount(Count x) { return x + 1; }
Count addCounts(Count a, Count b) { return a + b; }
Count derefCount(Count* p) { return *p; }
Count applyCount(Count (*cb)(Count)) { return cb(5); }
Count* pickPtr(Count x) {
    static Count slot = 0;
    slot = x + 3;
    return &slot;
}
size_t bumpSize(size_t n) { return n + (size_t)2; }
CountFn returnCb(int k) { return k > 0 ? incCount : incCount; }

int main() {
    if (addOne(4) != 5) { return 1; }
    int (*ansPtr)(V) = answer;
    if (ansPtr() != 42) { return 2; }
    Service svc = new Service();
    if (svc.ping() != 7) { return 3; }

    Row local = {1, 2, 3};
    RowAlias aliasRow = {4, 5, 6};
    Mat grid = {{1, 2, 3}, {4, 5, 6}};
    Pair pair = {8, 9};
    IntPtr pInt = &pair[0];
    PtArr pts = {{1, 2}, {3, 4}};
    Tag tag = "hi";
    static Row staticRow = {2, 3, 4};

    if (sizeof(Row) != (size_t)3 * sizeof(int) || sizeof(Mat) != (size_t)6 * sizeof(int)) { return 4; }
    if (sizeof(local) != sizeof(Row) || sizeof(grid[0]) != sizeof(Row)) { return 5; }
    if (sumRow(gRow) != 60 || sumRow(local) != 6 || sumRow(aliasRow) != 15) { return 6; }
    if (sumRow(staticRow) != 9 || sumMat(grid) != 9) { return 7; }
    if (*pInt != 8 || pts[1].y != 4 || tag[0] != 'h' || tag[1] != 'i') { return 8; }

    int forSum = 0;
    for v in local { forSum = forSum + v; }
    if (forSum != 6) { return 9; }

    var decayed = local;
    if (decayed[2] != 3) { return 10; }

    Row* rowPtr = &grid[1];
    if ((*rowPtr)[0] != 4) { return 11; }

    int (*rowFn)(Row) = sumRow;
    if (rowFn(local) != 6) { return 12; }

    var capRow = () => {
        int s = 0;
        for v in local { s = s + v; }
        return s;
    };
    if (capRow() != 6) { return 13; }

    size_t (*sf)(size_t);
    sf = bumpSize;
    if (sf((size_t)4) != (size_t)6) { return 14; }

    Count (*cf)(Count);
    cf = incCount;
    if (cf(10) != 11) { return 15; }

    Count* (*pf)(Count);
    pf = pickPtr;
    if (*pf(4) != 7) { return 16; }

    Count (*zf)();
    zf = answer;
    if (zf() != 42) { return 17; }

    Count (*vf)(V);
    vf = answer;
    if (vf() != 42) { return 18; }

    Count (*arr[2])(Count);
    arr[0] = incCount;
    arr[1] = incCount;
    if (arr[0](1) + arr[1](2) != 5) { return 19; }

    Count (*pairFn)(Count, Count);
    pairFn = addCounts;
    if (pairFn(3, 4) != 7) { return 20; }

    Count (*ptrParamFn)(Count*);
    ptrParamFn = derefCount;
    Count val = 9;
    if (ptrParamFn(&val) != 9) { return 21; }

    Count (*namedPtrFn)(Count *x);
    namedPtrFn = derefCount;
    if (namedPtrFn(&val) != 9) { return 22; }

    Count (*nestedFn)(Count (*cb)(Count));
    nestedFn = applyCount;
    if (nestedFn(incCount) != 6) { return 23; }

    Count (*absNestedFn)(Count (*)(Count));
    absNestedFn = applyCount;
    if (absNestedFn(incCount) != 6) { return 24; }

    Count (*m1)(Count), (*m2)(Count);
    m1 = incCount;
    m2 = incCount;
    if (m1(1) + m2(2) != 5) { return 25; }

    int loops = 0;
    for (Count (*it)(Count); loops < 1; loops++) {
        if (sizeof(it) != sizeof(CountFn)) { return 26; }
    }

    int a = 3;
    CountFn cb = incCount;
    CountFn* cbPtr = &cb;
    a * (*cbPtr)(4);
    (*cbPtr)(5);
    int k = 1;
    int* kp = &k;
    returnCb(*kp)(5);
    {
        Count Count = 2;
        Count * (*cbPtr)(4);
    }

    struct Pt pairPts[2] = {{7, 8}, {9, 10}};
    if (pairPts->x != 7) { return 27; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue260_lang_and_fnptr")
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue260_typedef_array_void_param_and_size_t_fn_ptr_byte_parity(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #260 items 2-4: byte-identical C output for prototype names, typedef void, typedef arrays, and size_t fn ptr."""
    source = """
typedef void V;
int addOne(int);
int addOne(int a);
int addOne(int b) { return b + 1; }
int zero(V);
int zero(V) { return 0; }
typedef int Row[3];
typedef Row Mat[2];
int sumMat(Mat m) { return m[0][0] + m[1][2]; }
size_t idSize(size_t n) { return n; }
int main() {
    Row r = {1, 2, 3};
    Mat m = {{1, 2, 3}, {4, 5, 6}};
    size_t (*sf)(size_t);
    sf = idSize;
    int (*zf)(V) = zero;
    if (addOne(r[2]) != 4 || sumMat(m) != 7 || sf((size_t)3) != (size_t)3 || zf() != 0) { return 1; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue260_byte_parity")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue260_fn_ptr_local_shadowing_unimported_stdlib_symbol(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #260 item 4: bare-type fn-ptr local matching an unimported stdlib symbol passes strict import visibility."""
    source = """
typedef int Count;
Count inc(Count x) { return x + 1; }
int main() {
    Count (*open)(Count);
    open = inc;
    return open(4) == 5 ? 0 : 1;
}
"""
    selfhost, reference = _compile_stdlib_pair(semantic_btrcc, tmp_path, source, "issue260_fnptr_stdlib_vis")
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue260_enum_evidence_fam_types_and_sizeof_unused_var(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #260 item 5: quoted-include enum evidence, char16_t/pthread_t FAMs, and sizeof(r.get(p)) unused-var hygiene."""
    header = tmp_path / "issue260_ext.h"
    header.write_text(
        "#include <stdint.h>\ntypedef uint_least16_t char16_t;\nenum ExternalMode { EXT_OFF = 0, EXT_ON = 7 };\n"
    )
    source = f"""
#include <pthread.h>
#include "{header.as_posix()}"

struct U16Buf {{
    int count;
    char16_t units[];
}};

struct ThreadBuf {{
    int count;
    pthread_t workers[];
}};

struct MixedEntry {{
    char16_t ch;
    pthread_t tid;
}};

struct MixedBuf {{
    int count;
    struct MixedEntry items[];
}};

struct Packet {{
    int count;
    int data[];
}};

class Reader {{
    public int get(struct Packet* p) {{
        return p->count;
    }}
}}

int main() {{
    enum ExternalMode mode = EXT_ON;
    if ((int)mode != 7) {{ return 1; }}

    struct U16Buf* u = (struct U16Buf*)calloc((size_t)1, sizeof(struct U16Buf) + (size_t)2 * sizeof(char16_t));
    if (u == null) {{ return 2; }}
    u->count = 2;
    u->units[0] = (char16_t)65;
    u->units[1] = (char16_t)66;
    bool okU16 = u->units[0] == (char16_t)65 && u->units[1] == (char16_t)66;
    free(u);
    if (!okU16) {{ return 3; }}

    struct ThreadBuf* tb = (struct ThreadBuf*)calloc((size_t)1, sizeof(struct ThreadBuf) + sizeof(pthread_t));
    if (tb == null) {{ return 4; }}
    tb->count = 1;
    tb->workers[0] = pthread_self();
    bool okThread = pthread_equal(tb->workers[0], pthread_self()) != 0;
    free(tb);
    if (!okThread) {{ return 5; }}

    struct MixedBuf* mb = (struct MixedBuf*)calloc((size_t)1, sizeof(struct MixedBuf) + sizeof(struct MixedEntry));
    if (mb == null) {{ return 6; }}
    mb->items[0].ch = (char16_t)90;
    mb->items[0].tid = pthread_self();
    bool okMixed = mb->items[0].ch == (char16_t)90 && pthread_equal(mb->items[0].tid, pthread_self()) != 0;
    free(mb);
    if (!okMixed) {{ return 7; }}

    Reader r = new Reader();
    struct Packet* p = null;
    int unusedLocal = 123;
    size_t szCall = sizeof(r.get(p));
    static const size_t szConst = sizeof(unusedLocal + 1);
    if (szCall != sizeof(int) || szConst != sizeof(int)) {{ return 8; }}
    return 0;
}}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue260_enum_fam_sizeof")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue255_recursive_generic_collection_field_initializers(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #255 item 1: self-referential generic collection field initializers emit identical strict C11."""
    source = """
import Library.Core.Collections.Map;
import Library.Core.Collections.Vector;

class Tree<T> {
    public T value;
    public Vector<Tree<T>> children = new Vector<Tree<T>>();
    public Vector<Tree<T>> siblings = [];
    public Map<string, Tree<T>> named = {};

    public Tree(T value) {
        self.value = value;
    }

    public void add(Tree<T> child) {
        self.children.push(child);
    }
}

int main() {
    Tree<int> root = new Tree<int>(10);
    Tree<int> leaf = new Tree<int>(20);
    root.add(leaf);
    root.named.put("leaf", leaf);
    if (root.value != 10 || root.children.length != 1 || root.children.get(0).value != 20) { return 1; }
    if (root.named.get("leaf").value != 20 || root.siblings.length != 0) { return 2; }
    return 0;
}
"""
    selfhost, reference = _compile_stdlib_pair(semantic_btrcc, tmp_path, source, "issue255_tree_field_init")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue255_uncalled_generic_class_methods_and_properties(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #255 item 3: uncalled generic-class methods and properties are not eagerly specialized."""
    source = """
class Wrapper<T> {
    public T item;
    public Wrapper(T item) { self.item = item; }
    public T unwrap() { return self.item; }
}

class Util {
    public int loop<T>(T x) {
        (T, int) pair = (x, 1);
        return self.loop(pair);
    }

    public int id<T>(T x) {
        (void)x;
        return 7;
    }

    public Wrapper<T> wrap<T>(T value) {
        return new Wrapper<T>(value);
    }
}

class Box<T> {
    public T value;
    public Box(T value) { self.value = value; }

    public int dead(Util u) { return u.loop(self.value); }
    public int live(Util u) { return u.id(self.value); }
    public T roundtrip(Util u) {
        var w = u.wrap(self.value);
        return w.unwrap();
    }

    public int deadProp {
        get {
            Util u = new Util();
            return u.loop(self.value);
        }
    }

    public int liveProp {
        get {
            Util u = new Util();
            return u.id(self.value);
        }
    }
}

int main() {
    Box<int> b = new Box<int>(55);
    Util u = new Util();
    if (b.live(u) != 7 || b.liveProp != 7 || b.roundtrip(u) != 55) { return 1; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue255_uncalled_generic_methods")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue255_generic_method_inference_and_copy_data_index(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #255 items 4 and 5: generic method inference in generics/lambdas/properties/literals/for-in and copy.data[index]."""
    source = """
import Library.Core.Collections.Vector;

struct Point { int x; int y; };

struct Buf {
    int count;
    int data[4];
};

class Reader {
    public T get<T>(T* p) { return *p; }
    public int count<T>(T* p) { (void)p; return 1; }
}

class Holder<T> {
    public T* ptr;
    public Holder(T* ptr) { self.ptr = ptr; }
    public T read(Reader r) { return r.get(self.ptr); }
    public int propRead {
        get {
            Reader r = new Reader();
            return r.count(self.ptr);
        }
    }
}

class DistinctHolder<U> {
    public U* ptr;
    public DistinctHolder(U* ptr) { self.ptr = ptr; }
    public U read(Reader r) { return r.get(self.ptr); }
}

class MethodCaller {
    public T read<T>(Reader r, T* ptr) { return r.get(ptr); }
}

class BoxWithProp {
    public int n;
    public BoxWithProp(int n) { self.n = n; }
    public int fromProp {
        get {
            Reader r = new Reader();
            int local = self.n;
            return r.get(&local);
        }
    }
}

class Accessor<T> {
    public T tag;
    public Accessor(T tag) { self.tag = tag; }
    public int readAt(Buf copy, int index) { return copy.data[index]; }
    public int writeAndRead(Buf copy, int index, int value) {
        copy.data[index] = value;
        copy.data[index] += 5;
        return copy.data[index];
    }
    public int readPtr(Buf* p, int index) { return p->data[index]; }
}

int main() {
    Reader r = new Reader();
    Point pt = {3, 4};
    Holder<Point> h = new Holder<Point>(&pt);
    DistinctHolder<Point> dh = new DistinctHolder<Point>(&pt);
    MethodCaller caller = new MethodCaller();
    Point got = h.read(r);
    Point gotDistinct = dh.read(r);
    Point gotMethod = caller.read(r, &pt);
    if (got.x != 3 || got.y != 4 || h.propRead != 1) { return 1; }
    if (gotDistinct.x != 3 || gotMethod.y != 4) { return 2; }

    var fn = (Point* p) => r.get(p).x + r.count(p);
    if (fn(&pt) != 4) { return 3; }

    var blk = int function(Point* p) {
        Point c = r.get(p);
        return c.y;
    };
    if (blk(&pt) != 4) { return 4; }

    BoxWithProp bp = new BoxWithProp(9);
    if (bp.fromProp != 9) { return 5; }

    Vector<int> nums = [r.get(&pt).x, r.get(&pt).y];
    var tup = (r.get(&pt).x, r.count(&pt));
    if (nums.get(0) + nums.get(1) != 7 || tup._0 + tup._1 != 4) { return 6; }

    int total = 0;
    Vector<Point*> ptrs = [&pt];
    for p in ptrs {
        total = total + r.get(p).x;
    }
    if (total != 3) { return 7; }

    Buf b = {4, {10, 20, 30, 40}};
    Accessor<int> a = new Accessor<int>(1);
    if (a.readAt(b, 2) != 30 || a.writeAndRead(b, 1, 7) != 12 || a.readPtr(&b, 3) != 40) { return 8; }
    return 0;
}
"""
    selfhost, reference = _compile_stdlib_pair(semantic_btrcc, tmp_path, source, "issue255_infer_and_index")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue255_static_and_optional_chained_generic_calls(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #255 item 6: static and optional-chained generic calls emit valid, identical strict C11."""
    source = """
struct Point { int count; int val; };

class Reader {
    class T get<T>(T* p) { return *p; }
    public int count<T>(T* p) { (void)p; return 11; }
    public T id<T>(T* p) { return *p; }
    public string label<T>(T* p) { (void)p; return "ok"; }
}

class GenericCaller<T> {
    public T* ptr;
    public GenericCaller(T* ptr) { self.ptr = ptr; }
    public int optCall(Reader? maybe) { return maybe?.count(self.ptr); }
}

int main() {
    Point pt = {19, 23};
    int c = Reader.get(&pt).count;
    if (c != 19) { return 1; }

    Reader? maybe = new Reader();
    Reader? none = null;
    int r1 = maybe?.count(&pt);
    int r2 = none?.count(&pt);
    Point p1 = maybe?.id(&pt);
    Point p2 = none?.id(&pt);
    string? s1 = maybe?.label(&pt);
    string? s2 = none?.label(&pt);
    if (r1 != 11 || r2 != 0) { return 2; }
    if (p1.val != 23 || p2.val != 0) { return 3; }
    if (s1 == null || s2 != null) { return 4; }
    if (s1 != "ok") { return 4; }

    GenericCaller<Point> gc = new GenericCaller<Point>(&pt);
    if (gc.optCall(maybe) != 11 || gc.optCall(none) != 0) { return 5; }
    return 0;
}
"""
    selfhost, reference = compile_snippet_pair(semantic_btrcc, tmp_path, source, "issue255_static_opt_generic_calls")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)


def test_issue255_colliding_record_names_with_generics(tmp_path: Path, semantic_btrcc: Path) -> None:
    """Issue #255 item 7: struct T beside stdlib Vector and outer Buffer values inside Holder<Buffer>."""
    source = """
import Library.Core.Collections.Vector;

struct T { int x; int y; };
struct Buffer { int x; int y; };

Buffer gBuf = {10, 20};
Buffer* gp = &gBuf;
Vector<Buffer>? gVec = null;

struct Wrap { Buffer inner; };
Buffer* getBuf() { return &gBuf; }
int sumBuf(Buffer* p) { return p->x + p->y; }

typedef Buffer BufAlias;

class Holder<Buffer> {
    public Buffer payload;
    public Holder(Buffer payload) { self.payload = payload; }

    public int readGlobal() {
        var x = *gp;
        var y = gBuf;
        var z = getBuf();
        BufAlias aliased = {1, 2};
        return x.x + y.y + z->x + sumBuf(gp) + aliased.x + aliased.y;
    }

    public int readWrap(Wrap w) {
        var inner = w.inner;
        return inner.x + inner.y;
    }

    public int readVec() {
        var v = gVec;
        if (v == null) { return -1; }
        return v.get(0).x + v.get(0).y;
    }
}

int main() {
    Vector<int> ints = [1, 2, 3, 4];
    if (ints.sum() != 10) { return 1; }
    T item = {5, 6};
    Vector<T> items = [item];
    Vector<struct T> sameItems = items;
    if (sameItems.get(0).x + sameItems.get(0).y != 11) { return 2; }

    gVec = [gBuf];
    Holder<int> h = new Holder<int>(99);
    Wrap w = {{3, 4}};
    if (h.payload != 99) { return 3; }
    if (h.readGlobal() != 73) { return 4; }
    if (h.readWrap(w) != 7) { return 5; }
    if (h.readVec() != 30) { return 6; }
    return 0;
}
"""
    selfhost, reference = _compile_stdlib_pair(semantic_btrcc, tmp_path, source, "issue255_colliding_record_generics")
    assert selfhost[1].read_text() == reference[1].read_text()
    strict_c11_matrix(selfhost, tmp_path)
    strict_c11_matrix(reference, tmp_path)
