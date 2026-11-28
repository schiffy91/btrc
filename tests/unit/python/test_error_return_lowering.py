"""Slots, pads, throws, frame exits and program entries under BTRC_ERROR_RETURN.

Step 9 of docs/design/error-return-exceptions.md (sections 2.5, 2.7 and 3.3),
through the reference compiler. A throw raises the pending error and jumps to
the pad stage covering it; each scope's pad releases its slots in reverse
declaration order and continues at the enclosing scope's stage or at the frame
exit; a program entry reports an error at its frame exit and checks the flag
before each normal return. No call is guarded yet (step 10), so an error that
leaves a callee is observed only at the program entry's epilogue. `try` is
refused until step 11. tests/unit/btrc/test_error_return_switch.py compares the
self-hosted compiler's C for the same shapes.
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


def run(c_source: str, c_compiler: str, directory: Path) -> subprocess.CompletedProcess[str]:
    path = directory / "program.c"
    path.write_text(c_source)
    binary = directory / f"program-{Path(c_compiler).name}"
    built = subprocess.run(
        [c_compiler, *FLAGS, str(path), "-o", str(binary), "-lm", "-pthread"],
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
        r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+\(void\)\(__btrc_error_unhandled\(\)\);", main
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
        TRY, "Try.btrc", CompilerOptions(map_stdlib_positions=True, use_cache=False, error_return=True)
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
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_an_uncaught_throw_releases_every_scope_then_reports(c_compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(NESTED_THROW), c_compiler, tmp_path)

    assert result.returncode == 1
    # The first iteration released its token normally.
    assert result.stdout == "release 10\nrelease 100\nrelease 11\nrelease 1\n"
    assert result.stderr == "Unhandled exception: stop at 11 with 100\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_an_unobserved_error_is_reported_at_the_program_epilogue(c_compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(CALLEE_THROW), c_compiler, tmp_path)

    assert result.returncode == 1
    assert result.stdout == "release 2\nafter 0\n"
    assert result.stderr == "Unhandled exception: too big\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_a_program_that_does_not_throw_runs_as_before(c_compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(NO_THROW), c_compiler, tmp_path)

    assert (result.returncode, result.stdout, result.stderr) == (0, "value 7\nrelease 7\n", "")
