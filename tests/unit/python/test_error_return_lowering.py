"""Slots, pads, throws, guards, frame exits and program entries under BTRC_ERROR_RETURN.

Steps 9 and 10 of docs/design/error-return-exceptions.md (sections 2.5, 2.6,
2.7 and 3.3), through the reference compiler. A throw raises the pending error
and jumps to the pad stage covering it; each scope's pad releases its slots in
reverse declaration order and continues at the enclosing scope's stage or at
the frame exit; a program entry reports an error at its frame exit and checks
the flag before each normal return. Every call that can leave the flag set is
put in statement position, in C evaluation order, and followed by a guard to
the stage covering the slots declared before it (gate P1, one program per row
of the placement table, and gate A2). `try` is refused until step 11.
tests/unit/btrc/test_error_return_switch.py compares the self-hosted
compiler's C for the same shapes.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.ir.lowering.exceptions import ExceptionLowerer
from src.compiler.python.ir.nodes import CType, IRCompoundLiteral, IRLiteral
from tests.harness.c_toolchains import HOST_C_COMPILERS

NO_C11 = not HOST_C_COMPILERS or sys.platform == "win32"
FLAGS = ("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2")

TOKEN = """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}
"""

# A throw three scopes deep in main: the pads release the innermost scope's
# slots first, then its parents', then the frame exit reports the error.
NESTED_THROW = (
    TOKEN
    + """
int main() {
    Token a = new Token(1);
    for (int i = 0; i < 3; i++) {
        Token b = new Token(10 + i);
        if (i == 1) {
            Token c = new Token(100);
            string message = f"stop at {b.id}";
            throw f"{message} with {c.id}";
        }
    }
    print("unreachable");
    return 0;
}
"""
)

# An error that leaves a callee is not guarded yet: main goes on and its
# epilogue reports the flag no guard observed, after the callee's pads ran.
CALLEE_THROW = (
    TOKEN
    + """
int risky(int n) {
    Token held = new Token(n);
    if (n > 1) { throw "too big"; }
    return held.id;
}

int main() {
    int r = risky(2);
    print(f"after {r}");
    return 0;
}
"""
)

NO_THROW = (
    TOKEN
    + """
int main() {
    Token a = new Token(7);
    print(f"value {a.id}");
    return 0;
}
"""
)

TRY = """
int main() {
    try { print("x"); } catch (string e) { print(e); }
    return 0;
}
"""


def compile_c(source: str, *, error_return: bool = True) -> str:
    result = Compiler().compile(
        source,
        "ErrorReturn.btrc",
        CompilerOptions(map_stdlib_positions=True, use_cache=False, error_return=error_return),
    )
    assert result.failure is None and result.c_source is not None, result.failure
    return result.c_source


def function_text(c_source: str, signature: str) -> str:
    start = c_source.index(f"\n{signature} {{") + 1
    return c_source[start : c_source.index("\n}\n", start) + 3]


def run(c_source: str, compiler: str, directory: Path) -> subprocess.CompletedProcess[str]:
    path = directory / "program.c"
    path.write_text(c_source)
    binary = directory / f"program-{Path(compiler).name}"
    built = subprocess.run(
        [compiler, *FLAGS, str(path), "-o", str(binary), "-lm", "-pthread"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert built.returncode == 0, built.stderr
    return subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)


def test_a_throw_raises_and_jumps_to_the_stage_covering_it() -> None:
    main = function_text(compile_c(NESTED_THROW), "int main(void)")

    assert "__btrc_error_raise(" in main
    assert "__btrc_throw" not in main and "setjmp" not in main
    # Registrations and runtime markers are gone: slots are plain locals.
    assert "__btrc_register" not in main and "__btrc_cleanup_mark" not in main and "volatile" not in main
    # Every managed local and temporary is a slot: NULL or owned from its declaration.
    assert re.search(r"char\* __btrc_terminal_operand_\d+ = ", main)
    # Each scope's pad continues at its parent's stage; the last ends at
    # main's frame exit, which reports the error. Stage 5 dropped the label
    # its one jump fell into.
    assert len(re.findall(r"__btrc_unwind_\d+: ;", main)) == 2
    assert main.endswith("    (void)(__btrc_error_unhandled());\n}\n")


def test_a_function_that_can_throw_returns_zero_at_its_frame_exit() -> None:
    risky = function_text(compile_c(CALLEE_THROW), "int risky(int n)")

    # The design's own example (section 2.10): the pad releases the local and
    # the frame exit returns zero with the flag still set.
    assert re.search(r"__btrc_error_raise\(\"too big\"\)\);\n        goto (__btrc_unwind_\d+);", risky)
    assert re.search(r"return __btrc_ret_\d+;\n    __btrc_unwind_\d+: ;\n", risky)
    assert risky.endswith("    return 0;\n}\n")


def test_a_program_entry_checks_the_flag_before_returning() -> None:
    main = function_text(compile_c(CALLEE_THROW), "int main(void)")

    assert re.search(r"__btrc_tls_record\* __btrc_error_state_\d+ = \(&__btrc_tls\);", main)
    assert re.search(
        r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+\(void\)\(__btrc_error_unhandled\(\)\);",
        main,
    )


def test_a_program_that_cannot_throw_has_no_error_structure() -> None:
    main = function_text(compile_c(NO_THROW), "int main(void)")

    # Stage 5 deleted the epilogue checks and the error-state local: nothing can set the flag.
    assert "error_pending" not in main
    assert not re.search(r"__btrc_(unwind|scope_end|error_exit|error_state)_\d+", main)


def test_the_default_lowering_is_unchanged() -> None:
    c_source = compile_c(NESTED_THROW, error_return=False)

    assert "__btrc_throw(" in c_source and "__btrc_error_raise(" not in c_source
    assert "BTRC_ERROR_RETURN" not in c_source.splitlines()[0]


def test_try_is_refused_until_its_lowering_exists() -> None:
    result = Compiler().compile(
        TRY,
        "Try.btrc",
        CompilerOptions(map_stdlib_positions=True, use_cache=False, error_return=True),
    )

    assert result.failure is not None
    assert result.failure.message == ExceptionLowerer.TRY_UNSUPPORTED


@pytest.mark.parametrize(
    "spelling, zero",
    [
        ("void", None),
        ("int", IRLiteral(text="0")),
        ("unsigned long", IRLiteral(text="0")),
        ("bool", IRLiteral(text="0")),
        ("Token*", IRLiteral(text="NULL")),
        ("const char*", IRLiteral(text="NULL")),
        ("size_t", IRCompoundLiteral(c_type=CType(text="size_t"), fields=[])),
        ("__btrc_tuple_int_int", IRCompoundLiteral(c_type=CType(text="__btrc_tuple_int_int"), fields=[])),
    ],
)
def test_the_frame_exit_returns_zero_by_return_type(spelling: str, zero: object) -> None:
    assert ExceptionLowerer.frame_zero(CType(text=spelling)) == zero


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
def test_an_uncaught_throw_releases_every_scope_then_reports(compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(NESTED_THROW), compiler, tmp_path)

    assert result.returncode == 1
    # The first iteration released its token normally.
    assert result.stdout == "release 10\nrelease 100\nrelease 11\nrelease 1\n"
    assert result.stderr == "Unhandled exception: stop at 11 with 100\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
def test_an_error_that_leaves_a_callee_unwinds_its_caller(compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(CALLEE_THROW), compiler, tmp_path)

    # The guard after risky(2) jumps to main's frame exit: nothing after the call runs.
    assert result.returncode == 1
    assert result.stdout == "release 2\n"
    assert result.stderr == "Unhandled exception: too big\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
def test_a_program_that_does_not_throw_runs_as_before(compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(NO_THROW), compiler, tmp_path)

    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "value 7\nrelease 7\n",
        "",
    )


# -- guard placement (section 2.6) -------------------------------------------

# Every row of the placement table. `step(k)` logs its argument and throws at
# the call numbered by the program's first argument, so each row runs once
# with no throw and once with a throw at each of its calls.
PLACEMENT_PRELUDE = (
    TOKEN
    + """
int calls = 0;
int stop = 0;

int step(int value) {
    calls = calls + 1;
    print(f"step {value}");
    if (calls == stop) { throw f"stop {value}"; }
    return value;
}

Token make(int value) {
    calls = calls + 1;
    print(f"make {value}");
    if (calls == stop) { throw f"stop {value}"; }
    return new Token(value);
}

int sum4(Token a, Token b, Token c, Token d) { return a.id + b.id + c.id + d.id; }
int pair(int a, int b) { return a * 10 + b; }
"""
)

PLACEMENT_ROWS = {
    # IRVarDecl with a guarded call as its initializer: the declaration, then the guard.
    "declaration": ('int a = step(1);\nprint(f"a {a}");', 1),
    # A comma element `t = call`: each operand temporary, then the result.
    "operands": ('int b = pair(step(1), step(2));\nprint(f"b {b}");', 2),
    # A bare guarded call statement.
    "statement": ('step(1);\nprint("after");', 1),
    # A guarded call nested in a call: held in a temporary first (G1).
    "nested": ('print(f"n {pair(1, step(2))}");', 1),
    # An assignment keeps its target until the guard passes (I4).
    "assignment": ('int a = 5;\na = step(1) + 1;\nprint(f"a {a}");', 1),
    # `&&` and `||` with a guarded right operand (G2).
    "logical": ('bool both = step(1) > 0 && step(2) > 0;\nprint(f"both {both}");', 2),
    # A conditional with a guarded arm (G2).
    "conditional": ('int c = step(1) > 0 ? step(2) : 0;\nprint(f"c {c}");', 2),
    # The condition of an if and the value of a switch.
    "if": ('if (step(1) > 0) { print("then"); }', 1),
    "switch": ('switch (step(1)) { case 1: print("one"); break; default: break; }', 1),
    # The loop rows: a guarded while condition, for condition, do-while
    # condition and for update.
    "while": ('int i = 0;\nwhile (step(i) < 2) { i = i + 1; }\nprint(f"i {i}");', 3),
    "for": (
        'int total = 0;\nfor (int i = 0; step(i) < 2; i++) { total = total + i; }\nprint(f"t {total}");',
        3,
    ),
    "do": ('int i = 0;\ndo { i = i + 1; } while (step(i) < 2);\nprint(f"i {i}");', 2),
    "update": (
        'int total = 0;\nfor (int i = 0; i < 2; i = step(i + 1)) { total = total + i; }\nprint(f"t {total}");',
        2,
    ),
    # Four owned temporaries, a throw at each position (gate A2).
    "owned": ('print(f"sum {sum4(make(1), make(2), make(3), make(4))}");', 4),
}


def placement_program(body: str) -> str:
    indented = "\n".join(f"    {line}" for line in body.splitlines())
    return (
        PLACEMENT_PRELUDE
        + f"""
int main(int argc, char** argv) {{
    if (argc > 1) {{ stop = atoi(argv[1]); }}
{indented}
    return 0;
}}
"""
    )


def run_with(c_source: str, compiler: str, directory: Path, stop: int) -> subprocess.CompletedProcess[str]:
    path = directory / "program.c"
    binary = directory / f"program-{Path(compiler).name}"
    if not binary.exists():
        path.write_text(c_source)
        built = subprocess.run(
            [compiler, *FLAGS, str(path), "-o", str(binary), "-lm", "-pthread"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert built.returncode == 0, built.stderr
    return subprocess.run([str(binary), str(stop)], capture_output=True, text=True, timeout=60)


def test_every_guarded_call_is_followed_by_its_guard() -> None:
    main = function_text(
        compile_c(placement_program(PLACEMENT_ROWS["operands"][0])),
        "int main(int argc, char** argv)",
    )

    # Each operand's call sits in its own statement, followed by a guard
    # read through the function's error-state local (D14). Stage 5 deleted
    # the guard after pair(), which cannot throw.
    guards = re.findall(r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+goto (__btrc_\w+);", main)
    assert len(guards) == 2
    assert re.search(
        r"\(void\)\(\(__btrc_call_result_\d+ = pair\(__btrc_call_operand_\d+, __btrc_call_operand_\d+\)\)\);\n\s+int b = ",
        main,
    )
    assert re.search(r"__btrc_call_operand_\d+ = step\(1\)\)\);\n\s+if \(__btrc_error_state_", main)


def test_a_nested_guarded_call_is_held_in_a_temporary() -> None:
    main = function_text(
        compile_c(placement_program(PLACEMENT_ROWS["nested"][0])),
        "int main(int argc, char** argv)",
    )

    assert re.search(
        r"int __btrc_call_result_\d+;\n\s+\(void\)\(\(__btrc_call_result_\d+ = step\(2\)\)\);",
        main,
    )


def test_a_guarded_loop_condition_moves_into_the_loop() -> None:
    main = function_text(
        compile_c(placement_program(PLACEMENT_ROWS["do"][0])),
        "int main(int argc, char** argv)",
    )

    assert re.search(r"bool __btrc_loop_first_\d+ = true;", main)
    assert "for (; ; ) {" in main
    assert "while (" not in main


def test_a_program_with_no_throw_has_no_guard() -> None:
    main = function_text(compile_c(NO_THROW), "int main(void)")

    # Stage 4 guarded Token_new; Stage 5 deleted the guard because it cannot throw (I10).
    assert "error_pending" not in main and "goto" not in main


def _expected_log(row: str, stop: int) -> tuple[str, str, int]:
    """What a row prints with no throw (stop 0) and with a throw at call ``stop``."""
    return EXPECTED_LOGS[row][stop]


EXPECTED_LOGS = {
    "declaration": {
        0: ("step 1\na 1\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
    },
    "operands": {
        0: ("step 1\nstep 2\nb 12\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
        2: ("step 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "statement": {
        0: ("step 1\nafter\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
    },
    "nested": {
        0: ("step 2\nn 12\n", "", 0),
        1: ("step 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "assignment": {
        0: ("step 1\na 2\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
    },
    "logical": {
        0: ("step 1\nstep 2\nboth true\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
        2: ("step 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "conditional": {
        0: ("step 1\nstep 2\nc 2\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
        2: ("step 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "if": {
        0: ("step 1\nthen\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
    },
    "switch": {
        0: ("step 1\none\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
    },
    "while": {
        0: ("step 0\nstep 1\nstep 2\ni 2\n", "", 0),
        1: ("step 0\n", "Unhandled exception: stop 0\n", 1),
        2: ("step 0\nstep 1\n", "Unhandled exception: stop 1\n", 1),
        3: ("step 0\nstep 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "for": {
        0: ("step 0\nstep 1\nstep 2\nt 1\n", "", 0),
        1: ("step 0\n", "Unhandled exception: stop 0\n", 1),
        2: ("step 0\nstep 1\n", "Unhandled exception: stop 1\n", 1),
        3: ("step 0\nstep 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "do": {
        0: ("step 1\nstep 2\ni 2\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
        2: ("step 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    "update": {
        0: ("step 1\nstep 2\nt 1\n", "", 0),
        1: ("step 1\n", "Unhandled exception: stop 1\n", 1),
        2: ("step 1\nstep 2\n", "Unhandled exception: stop 2\n", 1),
    },
    # Each owned temporary is released exactly once: after the call in operand
    # order, or by the pad in reverse order of declaration.
    "owned": {
        0: (
            "make 1\nmake 2\nmake 3\nmake 4\nrelease 1\nrelease 2\nrelease 3\nrelease 4\nsum 10\n",
            "",
            0,
        ),
        1: ("make 1\n", "Unhandled exception: stop 1\n", 1),
        2: ("make 1\nmake 2\nrelease 1\n", "Unhandled exception: stop 2\n", 1),
        3: (
            "make 1\nmake 2\nmake 3\nrelease 2\nrelease 1\n",
            "Unhandled exception: stop 3\n",
            1,
        ),
        4: (
            "make 1\nmake 2\nmake 3\nmake 4\nrelease 3\nrelease 2\nrelease 1\n",
            "Unhandled exception: stop 4\n",
            1,
        ),
    },
}


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
@pytest.mark.parametrize("row", sorted(PLACEMENT_ROWS))
def test_each_placement_row_stops_where_its_call_throws(row: str, compiler: str, tmp_path: Path) -> None:
    body, calls = PLACEMENT_ROWS[row]
    c_source = compile_c(placement_program(body))
    for stop in range(calls + 1):
        result = run_with(c_source, compiler, tmp_path, stop)
        assert (result.stdout, result.stderr, result.returncode) == _expected_log(row, stop), (row, stop)
