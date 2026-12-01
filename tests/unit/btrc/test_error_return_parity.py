"""Both compilers emit the same error-return guards, cleanup pads and effect summaries."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.application.results import CompilerOutput
from tests.harness.runner import TEST_DIRECTORY, COutputParitySurvey
from tests.harness.toolchains import TRANSPILE_TIMEOUT
from tests.unit.python.test_error_return_codegen_contracts import (
    A5_CAUGHT,
    A5_ESCAPES,
    A5_PLAIN,
    FOREIGN_THREAD,
    FUNCTION_VALUES,
    INTERFACE_DISPATCH,
    PLACEMENT_ROWS,
    QSORT_COMPARATOR,
    RETURN_CALL_THROUGH_FINALLY,
    RETURN_THROUGH_FINALLY,
    RUNTIME_ARRAY,
    THREAD_ENTRY_THROWS,
    THREAD_RECORDS,
    TRY,
    TWO_CALLBACKS,
    e2_cases,
    e2_source,
    placement_program,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires the POSIX self-host driver")

REPO = Path(__file__).resolve().parents[3]
# Listed in tests/fixtures/c_output_parity/identical.txt: both compilers emit the same C for it.
PARITY_PROGRAM = "control_flow/TryFinally.btrc"
SOURCE = TEST_DIRECTORY / PARITY_PROGRAM
# This program has no managed temporary and no throw.
UNCHANGED_PROGRAM = "algorithms/LinkedList.btrc"
# This program has managed string temporaries.
SLOT_PROGRAM = "basics/IntToString.btrc"
# Step 11: every control_flow corpus program with a try statement.
TRY_PROGRAMS = sorted(
    f"control_flow/{path.name}"
    for path in (TEST_DIRECTORY / "control_flow").glob("*.btrc")
    if path.name[0].isupper() and re.search(r"\btry\s*\{", path.read_text(encoding="utf-8"))
)
# Step 9: a throw at each scope depth, owned temporaries in
# its operand and its scopes, a throw in a loop, an uncaught throw from main.
STEP9_SNIPPETS = {
    "ThrowInNestedScopes": """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
}

int risky(int n) {
    Token outer = new Token(n);
    if (n > 2) {
        Token inner = new Token(n * 2);
        string label = f"too big {inner.id}";
        if (n > 4) { throw f"{label} at depth three"; }
        throw label;
    }
    return outer.id;
}

void loopy(int n) {
    for (int i = 0; i < n; i++) {
        Token k = new Token(i);
        if (k.id == 3) { throw "three"; }
    }
}

int main() {
    Token held = new Token(1);
    print(f"start {held.id}");
    loopy(2);
    int r = risky(1);
    print(f"PASS {r}");
    if (r == 1) { throw f"uncaught {held.id}"; }
    return 0;
}
""",
    "ThrowFromLambda": """
int main() {
    var check = (int n) => {
        if (n < 0) { throw f"negative {n}"; }
        return n + 1;
    };
    var twice = (int n) => n * 2;
    print(f"{check(1)} {twice(3)}");
    return 0;
}
""",
}


def _btrcc(compiler: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(compiler), *arguments],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )


def test_parity_program_is_still_listed() -> None:
    assert PARITY_PROGRAM in COutputParitySurvey.manifest_programs()


def test_parity_programs_are_still_listed() -> None:
    listed = COutputParitySurvey.manifest_programs()
    assert UNCHANGED_PROGRAM in listed and SLOT_PROGRAM in listed


def _reference_c(path: Path) -> str:
    reference = Compiler().compile(
        path.read_text(encoding="utf-8"),
        str(path),
        CompilerOptions(map_stdlib_positions=True, use_cache=False),
    )
    assert reference.failure is None and reference.c_source is not None, reference.failure
    return reference.c_source


@pytest.mark.parametrize("program", [UNCHANGED_PROGRAM, SLOT_PROGRAM])
def test_both_compilers_emit_the_same_c(immutable_btrcc: Path, program: str) -> None:
    source = TEST_DIRECTORY / program
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


@pytest.mark.parametrize("name", sorted(STEP9_SNIPPETS))
def test_both_compilers_emit_the_same_slots_and_pads(immutable_btrcc: Path, tmp_path: Path, name: str) -> None:
    source = tmp_path / f"{name}.btrc"
    source.write_text(STEP9_SNIPPETS[name], encoding="utf-8")
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert "__btrc_error_raise" in compiled.stdout
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


@pytest.mark.parametrize("row", sorted(PLACEMENT_ROWS))
def test_both_compilers_place_the_same_guards(immutable_btrcc: Path, tmp_path: Path, row: str) -> None:
    """Gate P1: one program per row of the placement table (section 2.6)."""
    source = tmp_path / f"Placement{row.title()}.btrc"
    source.write_text(placement_program(PLACEMENT_ROWS[row][0]), encoding="utf-8")
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert "error_pending" in compiled.stdout
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


def test_the_try_programs_are_found() -> None:
    assert PARITY_PROGRAM in TRY_PROGRAMS and len(TRY_PROGRAMS) == 35


@pytest.mark.parametrize("program", TRY_PROGRAMS)
def test_both_compilers_lower_try_alike(immutable_btrcc: Path, program: str) -> None:
    source = TEST_DIRECTORY / program
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert "setjmp" not in compiled.stdout
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


@pytest.mark.parametrize(
    "name, text",
    [
        ("Try", TRY),
        ("ReturnThroughFinally", RETURN_THROUGH_FINALLY),
        ("ReturnCallThroughFinally", RETURN_CALL_THROUGH_FINALLY),
        ("NestedTry", e2_source(e2_cases())),
    ],
    ids=["Try", "ReturnThroughFinally", "ReturnCallThroughFinally", "NestedTry"],
)
def test_both_compilers_emit_the_same_handlers(immutable_btrcc: Path, tmp_path: Path, name: str, text: str) -> None:
    source = tmp_path / f"{name}.btrc"
    source.write_text(text, encoding="utf-8")
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert "__btrc_error_caught" in compiled.stdout
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


@pytest.mark.parametrize(
    "name, text",
    [("Caught", A5_CAUGHT), ("Escapes", A5_ESCAPES), ("Plain", A5_PLAIN)],
    ids=["Caught", "Escapes", "Plain"],
)
def test_both_compilers_choose_the_same_retain_forms(
    immutable_btrcc: Path, tmp_path: Path, name: str, text: str
) -> None:
    """Gate A5: the try form only in a destructor hook, through a scratch temporary (section 2.8)."""
    source = tmp_path / f"Retain{name}.btrc"
    source.write_text(text, encoding="utf-8")
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert ("__btrc_arc_try_retain(" in compiled.stdout) == (name != "Plain")
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


STEP12_SNIPPETS = {
    "FunctionValues": FUNCTION_VALUES,
    "QsortComparator": QSORT_COMPARATOR,
    "TwoCallbacks": TWO_CALLBACKS,
    "ForeignThread": FOREIGN_THREAD,
    "ThreadEntryThrows": THREAD_ENTRY_THROWS,
    "ThreadRecords": THREAD_RECORDS,
    "InterfaceDispatch": INTERFACE_DISPATCH,
    "RuntimeArray": RUNTIME_ARRAY,
}

# Three with interfaces: one throwing implementation, one clean, and one in a
# program that takes no function's address (D11).
EFFECT_SNIPPETS = {
    "ThrowingImplementation": INTERFACE_DISPATCH,
    "CleanImplementation": INTERFACE_DISPATCH.replace(
        'public int area() { throw "broken area"; }', "public int area() { return 0; }"
    ),
    "NoAddressTaken": """
interface ICounter {
    int next();
}

class Steady implements ICounter {
    public Steady() {}
    public int next() { return 1; }
}

class Failing implements ICounter {
    public Failing() {}
    public int next() { throw "no next"; }
}

int total(ICounter counter) { return counter.next() + counter.next(); }

int main() {
    try { print(f"{total(new Steady())} {total(new Failing())}"); } catch (string e) { print(e); }
    return 0;
}
""",
    "FunctionValues": FUNCTION_VALUES,
    "TwoCallbacks": TWO_CALLBACKS,
    "ThreadEntryThrows": THREAD_ENTRY_THROWS,
}


@pytest.mark.parametrize("name", sorted(STEP12_SNIPPETS))
def test_both_compilers_emit_the_same_foreign_entries(immutable_btrcc: Path, tmp_path: Path, name: str) -> None:
    """Step 12: thunks, the wait bracket, thread records, interface roles and array pads."""
    source = tmp_path / f"{name}.btrc"
    source.write_text(STEP12_SNIPPETS[name], encoding="utf-8")
    compiled = _btrcc(immutable_btrcc, str(source))

    assert compiled.returncode == 0, compiled.stderr
    assert COutputParitySurvey.normalize(compiled.stdout) == COutputParitySurvey.normalize(_reference_c(source))


@pytest.mark.parametrize("name", sorted(EFFECT_SNIPPETS))
def test_both_compilers_solve_the_same_effects(immutable_btrcc: Path, tmp_path: Path, name: str) -> None:
    """Step 12: --emit-error-effects matches on six snippets, three with interfaces (D11)."""
    source = tmp_path / f"{name}.btrc"
    source.write_text(EFFECT_SNIPPETS[name], encoding="utf-8")
    options = CompilerOptions(map_stdlib_positions=True, use_cache=False, output=CompilerOutput.ERROR_EFFECTS)
    reference = Compiler().compile(EFFECT_SNIPPETS[name], str(source), options)
    assert reference.failure is None, reference.failure
    expected = "".join(f"{line}\n" for line in reference.error_effect_lines())

    selfhost = _btrcc(immutable_btrcc, str(source), "--emit-error-effects")

    assert (selfhost.returncode, selfhost.stdout) == (0, expected), selfhost.stderr


@pytest.mark.parametrize("program", COutputParitySurvey.corpus_programs())
def test_both_compilers_print_the_same_error_effects(immutable_btrcc: Path, program: str) -> None:
    source = TEST_DIRECTORY / program
    reference = Compiler().compile(
        source.read_text(encoding="utf-8"), str(source), CompilerOptions(map_stdlib_positions=True, use_cache=False)
    )
    assert reference.failure is None and reference.c_source is not None, reference.failure
    effects = reference.error_effect_lines()
    expected = "".join(f"{line}\n" for line in effects)

    selfhost = _btrcc(immutable_btrcc, str(source), "--emit-error-effects")
    assert (selfhost.returncode, selfhost.stdout) == (0, expected), selfhost.stderr
    if "E" not in effects:
        generated = COutputParitySurvey.user_declarations(reference.c_source)
        assert "__btrc_error_pending(" not in generated
        assert not re.search(r"__btrc_(?:unwind|catch|finally_entry|error_exit)_\d+: ;", generated)
