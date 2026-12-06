"""Dual-compiler parity tests for issues #256, #257, #258, and #260."""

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
    ],
)
def test_issue_sweep_diagnostic_parity(
    tmp_path: Path,
    semantic_btrcc: Path,
    source: str,
    expected: tuple[str, int, int],
) -> None:
    """Issues #258, #260: matching diagnostics, source line numbers, and columns in both compilers."""
    selfhost, reference = compile_diagnostic_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode != 0, selfhost.stderr
    assert reference.returncode != 0, reference.stderr
    assert diagnostic_identity(selfhost.stderr) == expected, selfhost.stderr
    assert diagnostic_identity(reference.stderr) == expected, reference.stderr
