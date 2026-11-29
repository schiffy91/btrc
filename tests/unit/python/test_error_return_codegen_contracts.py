"""The error-return ABI emits owned slots, cleanup pads, guarded calls and exception handlers."""

from __future__ import annotations

import functools
import itertools
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.ir.lowering.exceptions import (
    ErrorGuardPlacement,
    ExceptionLowerer,
)
from src.compiler.python.ir.lowering.ownership import CleanupScopeState
from src.compiler.python.ir.lowering.session import LoweringSession
from src.compiler.python.ir.nodes import (
    CType,
    IRBinOp,
    IRCall,
    IRCompoundLiteral,
    IRLiteral,
    IRModule,
    IRUnaryOp,
    IRVar,
)
from src.compiler.python.ir.optimization.optimizer import IROptimizer
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.btrc.allocation_tracking_harness import (
    ALLOCATION_REDIRECTS,
    ALLOCATION_TRACKER,
)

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

# The callee releases its local before the caller observes the pending error.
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

# A catch, a finally-only statement and a statement with both, each with
# a managed local in its body; the error crosses one call.
TRY = (
    TOKEN
    + """
int risky(int n) {
    Token t = new Token(n);
    if (n > 1) { throw f"risky {t.id}"; }
    return t.id;
}

int main() {
    try {
        Token a = new Token(1);
        print(f"got {risky(a.id)}");
        print(f"got {risky(2)}");
        print("unreachable");
    } catch (string e) {
        print(f"caught {e}");
    }
    try {
        try {
            Token b = new Token(3);
            risky(b.id);
        } finally {
            print("inner finally");
        }
    } catch (string e) {
        print(f"outer caught {e}");
    } finally {
        print("outer finally");
    }
    return 0;
}
"""
)

# No call in the body can throw: no handler is emitted, and the catch body
# with it.
TRY_CLEAN = """
int main() {
    int a = 1;
    try { a = a + 1; } catch (string e) { print(e); a = 0; }
    print(f"a {a}");
    return 0;
}
"""

# D13: a `return` of a branch local through `finally`, and a borrowed return
# that the return slot retains; a throw after the return slot is filled.
RETURN_THROUGH_FINALLY = (
    TOKEN
    + """
Token moved(int n) {
    try {
        Token local = new Token(n);
        if (n > 2) { throw "too big"; }
        return local;
    } finally {
        print(f"finally {n}");
    }
}

Token borrowed(Token shared) {
    try {
        return shared;
    } finally {
        print("finally borrowed");
    }
}

Token overridden() {
    try {
        Token first = new Token(5);
        return first;
    } finally {
        throw "from finally";
    }
}

int main() {
    Token a = moved(1);
    print(f"a {a.id}");
    Token shared = new Token(9);
    Token b = borrowed(shared);
    print(f"b {b.id}");
    try { moved(3); } catch (string e) { print(f"caught {e}"); }
    try { overridden(); } catch (string e) { print(f"caught {e}"); }
    return 0;
}
"""
)


# The shape of GGUFHeader.read: a call's owned result returned through a
# `finally` that closes a resource declared before the try, after an earlier
# throw. The pad after the rethrow releases the return slot, not the branch's
# return temporary, which is out of scope there.
RETURN_CALL_THROUGH_FINALLY = (
    TOKEN
    + """
class Resource {
    public Resource() {}
    public void close() { print("closed"); }
}

Token parse(Resource file, int n) {
    if (n > 2) { throw "too big"; }
    return new Token(n);
}

Token read(int n) {
    if (n < 0) { throw "negative"; }
    Resource file = new Resource();
    try {
        return parse(file, n);
    } finally {
        file.close();
    }
}

int main() {
    Token a = read(1);
    print(f"a {a.id}");
    try { read(3); } catch (string e) { print(f"caught {e}"); }
    try { read(-1); } catch (string e) { print(f"caught {e}"); }
    return 0;
}
"""
)


def compile_c(source: str, filename: str = "ErrorReturn.btrc") -> str:
    result = Compiler().compile(
        source,
        filename,
        CompilerOptions(map_stdlib_positions=True, use_cache=False),
    )
    assert result.failure is None and result.c_source is not None, result.failure
    return result.c_source


def function_text(c_source: str, signature: str) -> str:
    start = c_source.index(f"\n{signature} {{") + 1
    return c_source[start : c_source.index("\n}\n", start) + 3]


def run(
    c_source: str,
    c_compiler: str,
    directory: Path,
    *,
    extra_args: tuple[str, ...] = (),
    args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    path = directory / "program.c"
    path.write_text(c_source)
    binary = directory / f"program-{Path(c_compiler).name}"
    built = subprocess.run(
        [
            c_compiler,
            *FLAGS,
            str(path),
            *extra_args,
            "-o",
            str(binary),
            "-lm",
            "-pthread",
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert built.returncode == 0, built.stderr
    return subprocess.run(
        [str(binary), *args], capture_output=True, text=True, timeout=60
    )


def test_a_throw_raises_and_jumps_to_the_stage_covering_it() -> None:
    main = function_text(compile_c(NESTED_THROW), "int main(void)")

    assert "__btrc_error_raise(" in main
    assert "__btrc_throw" not in main and "setjmp" not in main
    # Registrations and runtime markers are gone: slots are plain locals.
    assert (
        "__btrc_register" not in main
        and "__btrc_cleanup_mark" not in main
        and "volatile" not in main
    )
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
    assert re.search(
        r"__btrc_error_raise\(\"too big\"\)\);\n        goto (__btrc_unwind_\d+);",
        risky,
    )
    assert re.search(r"return __btrc_ret_\d+;\n    __btrc_unwind_\d+: ;\n", risky)
    assert risky.endswith("    return 0;\n}\n")


def test_a_program_entry_checks_the_flag_before_returning() -> None:
    main = function_text(compile_c(CALLEE_THROW), "int main(void)")

    assert re.search(
        r"__btrc_tls_record\* __btrc_error_state_\d+ = \(&__btrc_tls\);", main
    )
    assert re.search(
        r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+\(void\)\(__btrc_error_unhandled\(\)\);",
        main,
    )


def test_a_program_that_cannot_throw_has_no_error_structure() -> None:
    main = function_text(compile_c(NO_THROW), "int main(void)")

    # Stage 5 deleted the epilogue checks and the error-state local: nothing can set the flag.
    assert "error_pending" not in main
    assert not re.search(r"__btrc_(unwind|scope_end|error_exit|error_state)_\d+", main)


def test_a_try_body_unwinds_to_its_handler() -> None:
    main = function_text(compile_c(TRY), "int main(void)")

    assert (
        "setjmp" not in main and "__btrc_push_try" not in main and "try_top" not in main
    )
    # The guard after the call in the body jumps to the catch label, past the
    # body's pad; the catch binding copies the message before the handler entry.
    assert re.search(r"goto __btrc_catch_\d+;", main)
    assert re.search(
        r"__btrc_catch_\d+: ;\n    \{\n        char\* e = __btrc_string_adopt\(__btrc_strdup\(__btrc_tls\.error_msg\)\);"
        r"\n        \(void\)\(e\);\n        \(void\)\(__btrc_error_caught\(\)\);",
        main,
    )
    assert re.search(r"goto __btrc_try_end_\d+;\n    __btrc_catch_\d+: ;", main)
    # The finally-only statement parks the error, runs its body, then raises it again.
    assert re.search(
        r"__btrc_finally_entry_\d+: ;\n\s+__btrc_finally_pending_\d+ = true;\n"
        r"\s+\(void\)\(__btrc_copy_error_message\(",
        main,
    )
    assert re.search(
        r"if \(__btrc_finally_pending_\d+\) \{\n\s+\(void\)\(__btrc_error_raise\(\(\(const char\*\)__btrc_finally_error_\d+\)\)\);"
        r"\n\s+goto __btrc_catch_\d+;",
        main,
    )


def test_a_handler_no_error_reaches_is_not_emitted() -> None:
    main = function_text(compile_c(TRY_CLEAN), "int main(void)")

    assert (
        "__btrc_catch" not in main
        and "__btrc_try_end" not in main
        and "__btrc_error_caught" not in main
    )
    assert "error_pending" not in main


def test_a_return_through_finally_moves_its_local_into_the_slot() -> None:
    moved = function_text(compile_c(RETURN_THROUGH_FINALLY), "Token* moved(int n)")

    # D13: the return slot is a slot of the scope holding the try statement;
    # the branch local moves into it, and nothing releases it on that path.
    assert re.search(r"Token\* __btrc_finally_return_\d+ = NULL;", moved)
    assert re.search(r"__btrc_finally_return_(\d+) = local;\n\s+local = NULL;", moved)
    assert "__btrc_launder" not in moved


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_try_catch_and_finally_run_in_order(c_compiler: str, tmp_path: Path) -> None:
    result = run(compile_c(TRY), c_compiler, tmp_path)

    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == (
        "release 1\ngot 1\nrelease 2\nrelease 1\ncaught risky 2\n"
        "release 3\nrelease 3\ninner finally\nouter caught risky 3\nouter finally\n"
    )


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_a_return_through_finally_releases_each_reference_once(
    c_compiler: str, tmp_path: Path
) -> None:
    result = run(compile_c(RETURN_THROUGH_FINALLY), c_compiler, tmp_path)

    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == (
        "finally 1\na 1\nfinally borrowed\nb 9\n"
        "release 3\nfinally 3\ncaught too big\n"
        "release 5\ncaught from finally\n"
        "release 9\nrelease 1\n"
    )


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_a_returned_call_through_finally_builds_and_releases_once(
    c_compiler: str, tmp_path: Path
) -> None:
    result = run(compile_c(RETURN_CALL_THROUGH_FINALLY), c_compiler, tmp_path)

    assert (result.returncode, result.stderr) == (0, "")
    assert (
        result.stdout
        == "closed\na 1\nclosed\ncaught too big\ncaught negative\nrelease 1\n"
    )


def test_checked_division_is_not_an_ordering_effect() -> None:
    # Placement may move a later guarded call ahead of a checked division or
    # remainder (G3): it reads its operands and returns or stops the process.
    scope = CleanupScopeState(
        LoweringSession(module=IRModule(), node_types={}),
        runtime_catalog=RuntimeHelperCatalog(),
    )
    division = IRCall(
        "__btrc_div", [IRVar("n"), IRLiteral("8")], helper_ref="__btrc_div"
    )
    remainder = IRCall(
        "__btrc_mod", [IRVar("n"), IRLiteral("8")], helper_ref="__btrc_mod"
    )

    assert not ErrorGuardPlacement._effect(IRBinOp(division, "+", remainder), scope)
    assert ErrorGuardPlacement._effect(IRCall("record", [division]), scope)
    assert ErrorGuardPlacement._effect(
        IRCall("__btrc_div", [IRUnaryOp("++", IRVar("n")), IRLiteral("8")]), scope
    )
    assert not RuntimeHelperCatalog().order_pure("__btrc_error_raise")


# -- gate A5: retains by role (section 2.8) ----------------------------------

A5_NODE = """
class Node {
    public int id;
    public Node? next = null;
    public Node(int id) { self.id = id; }
    public void __del__() {
        BODY
    }
}

void hold(Node n) {
    Node me = n;
    print(f"held {me.id}");
}

int main() {
    Node? n = new Node(1);
    n.next = new Node(2);
    n = null;
    print("after");
    return 0;
}
"""

# A hook that retains itself and catches the failure: the try form raises
# and the hook's catch sees it. Clearing an edge in a hook is a release.
A5_CAUGHT = A5_NODE.replace(
    "BODY",
    """try {
            Node me = self;
            print(f"not reached {me.id}");
        } catch (string e) {
            print(f"caught {e}");
        }
        self.next = null;
        print(f"hook done {self.id}");""",
)
# The same retain with no catch: the error leaves the hook, which is fatal (D2).
A5_ESCAPES = A5_NODE.replace(
    "BODY", 'Node me = self;\n        print(f"not reached {me.id}");'
)
# A function the hook calls retains in the plain form: fatal even under the hook's catch.
A5_PLAIN = A5_NODE.replace(
    "BODY", 'try { hold(self); } catch (string e) { print(f"caught {e}"); }'
)
RETAIN_FAILURE = "Unhandled exception: cannot retain destroying managed object\n"


def test_a_retain_in_a_destructor_takes_the_try_form() -> None:
    c_source = compile_c(A5_CAUGHT)
    hook = function_text(
        c_source, "static void __btrc_Node_destructor_hook(void* object)"
    )

    # Slot rule 2: the borrowed value is out of its slot while the retain can fail.
    assert re.search(
        r"Node\* me = self;\n\s+Node\* (__btrc_retain_scratch_\d+);\n\s+\1 = me;\n\s+me = NULL;\n"
        r"\s+\(void\)\(__btrc_arc_try_retain\(\1\)\);\n\s+if \(__btrc_error_state_\d+->error_pending\) \{\n"
        r"\s+goto __btrc_unwind_\d+;\n\s+\}\n\s+me = \1;",
        hook,
    )
    # Clearing an edge is a release: the plain helper, and no guard (D10).
    assert "__btrc_arc_try_replace_edge" not in hook
    assert re.search(
        r"__btrc_arc_replace_edge\([^;]*, NULL, [^;]*\);\n(?!\s+if \(__btrc_error_state)",
        hook,
    )
    hold = function_text(compile_c(A5_PLAIN), "void hold(Node* n)")
    assert "__btrc_arc_retain(" in hold and "__btrc_arc_try_" not in hold


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
@pytest.mark.parametrize(
    "name, expected",
    [
        (
            "caught",
            (
                0,
                "caught cannot retain destroying managed object\nhook done 1\n"
                "caught cannot retain destroying managed object\nhook done 2\nafter\n",
                "",
            ),
        ),
        ("escapes", (1, "", RETAIN_FAILURE)),
        ("plain", (1, "", RETAIN_FAILURE)),
    ],
)
def test_a_retain_of_a_destroying_object_fails_by_its_form(
    c_compiler: str, tmp_path: Path, name: str, expected: tuple[int, str, str]
) -> None:
    source = {"caught": A5_CAUGHT, "escapes": A5_ESCAPES, "plain": A5_PLAIN}[name]
    result = run(compile_c(source), c_compiler, tmp_path)

    assert (result.returncode, result.stdout, result.stderr) == expected


# -- step 12: foreign entries, threads, interfaces, runtime-sized arrays -----

# Function values a source wrote (a function, a static method, a lambda) name
# a foreign-entry thunk; a clean target's thunk is deleted (section 3.2).
FUNCTION_VALUES = """
class Util {
    class int twice(int x) {
        if (x < 0) { throw "negative twice"; }
        return x * 2;
    }
}

int risky(int x) {
    if (x > 2) { throw f"risky {x}"; }
    return x + 1;
}

int clean(int x) { return x - 1; }

int apply(CFunction<int, int> f, int x) { return f(x); }

int main() {
    print(f"{risky(1)} {apply(risky, 2)} {apply(clean, 5)} {apply(Util.twice, 4)}");
    var lam = (int x) => {
        if (x == 7) { throw "seven"; }
        return x;
    };
    try { apply(risky, 3); } catch (string e) { print(f"caught {e}"); }
    try { apply(Util.twice, -1); } catch (string e) { print(f"caught {e}"); }
    try { print(f"{lam(1)}"); lam(7); } catch (string e) { print(f"caught {e}"); }
    try { apply(lam, 7); } catch (string e) { print(f"caught {e}"); }
    return 0;
}
"""

# Gate B2: a qsort comparator that throws on its third call, inside a try.
QSORT_COMPARATOR = """
#include <stdlib.h>

int calls = 0;

int cmpInt(const void* a, const void* b) {
	calls = calls + 1;
	if (calls == 3) { throw "comparator failed"; }
	int x = *(const int*)a;
	int y = *(const int*)b;
	return x < y ? -1 : (x > y ? 1 : 0);
}

int main() {
	int arr[6] = {5, 3, 1, 4, 2, 0};
	CFunction<int, const void*, const void*> comparator = cmpInt;
	try {
		qsort(arr, 6, sizeof(int), comparator);
		print("not reached");
	} catch (string e) {
		print(f"caught {e} after {calls} calls");
	}
	int sum = 0;
	for (int i = 0; i < 6; i++) { sum = sum + arr[i]; }
	print(f"sum {sum}");
	return 0;
}
"""

# Gate B4: two callbacks under one foreign call; the first throws, the second
# reads the flag (its try body makes a call that may throw).
TWO_CALLBACKS = """
void callTwice(void (*first)(void), void (*second)(void));

int secondRan = 0;

void mayFail(int n) {
	if (n > 0) { throw "second failed"; }
}

void first() { throw "first failed"; }

void second() {
	try {
		secondRan = 1;
		mayFail(0);
		print("second body");
	} catch (string e) {
		print(f"second caught {e}");
	}
}

int main() {
	try {
		callTwice(first, second);
		print("not reached");
	} catch (string e) {
		print(f"main caught {e} secondRan {secondRan}");
	}
	second();
	print(f"secondRan {secondRan}");
	return 0;
}
"""

# Gate B3: a callback a foreign thread runs with no btrc frame waiting.
FOREIGN_THREAD = """
void runOnThread(void (*entry)(void));

void entry() {
	print("entry runs");
	throw "foreign thread failure";
}

int main() {
	runOnThread(entry);
	print("not reached");
	return 0;
}
"""

# The C side of B3 and B4: foreign code calling btrc callbacks.
CALLBACK_HARNESS = """
#include <pthread.h>
#include <stdio.h>
void callTwice(void (*first)(void), void (*second)(void)) { first(); second(); }
static void (*threadEntry)(void);
static void* runEntry(void* unused) { (void)unused; threadEntry(); return NULL; }
void runOnThread(void (*entry)(void)) {
    pthread_t thread;
    threadEntry = entry;
    if (pthread_create(&thread, NULL, runEntry, NULL) != 0) return;
    pthread_join(thread, NULL);
    printf("thread returned\\n");
}
"""

# Gate B7: a thread whose entry throws, joined and left unjoined.
THREAD_ENTRY_THROWS = """
int work(int n) {
	if (n > 1) { throw f"worker {n} failed"; }
	return n * 10;
}

int main() {
	try {
		var good = spawn(() => work(1));
		print(f"good {good.join()}");
		var bad = spawn(() => work(2));
		print(f"bad {bad.join()}");
		print("not reached");
	} catch (string e) {
		print(f"joined caught {e}");
	}
	try {
		var unjoined = spawn(() => work(3));
		print("leaving scope");
	} catch (string e) {
		print(f"unjoined caught {e}");
	}
	return 0;
}
"""

# D11: an interface whose only throwing implementation keeps its dispatcher's guard.
INTERFACE_DISPATCH = """
interface IShape {
    int area();
}

class Square implements IShape {
    public int side;
    public Square(int side) { self.side = side; }
    public int area() { return self.side * self.side; }
}

class Broken implements IShape {
    public Broken() {}
    public int area() { throw "broken area"; }
}

int measure(IShape shape) { return shape.area(); }

int main() {
    print(f"{measure(new Square(3))}");
    try { print(f"{measure(new Broken())}"); } catch (string e) { print(f"caught {e}"); }
    return 0;
}
"""

# A pad in a scope holding a runtime-sized array: the array's block closes its own.
RUNTIME_ARRAY = """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

int risky(int n) {
    if (n > 2) { throw f"risky {n}"; }
    return n;
}

int fill(int n) {
    Token before = new Token(n);
    int values[n];
    Token after = new Token(n + 100);
    for (int i = 0; i < n; i++) { values[i] = risky(i + n - 2); }
    int total = 0;
    for (int i = 0; i < n; i++) { total = total + values[i]; }
    return total + before.id + after.id;
}

int main() {
    print(f"fill {fill(2)}");
    try { print(f"fill {fill(4)}"); } catch (string e) { print(f"caught {e}"); }
    return 0;
}
"""


def run_with_harness(
    c_source: str, c_compiler: str, directory: Path
) -> subprocess.CompletedProcess[str]:
    path = directory / "program.c"
    path.write_text(c_source)
    harness = directory / "harness.c"
    harness.write_text(CALLBACK_HARNESS)
    binary = directory / f"program-{Path(c_compiler).name}"
    built = subprocess.run(
        [
            c_compiler,
            *FLAGS,
            str(path),
            str(harness),
            "-o",
            str(binary),
            "-lm",
            "-pthread",
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert built.returncode == 0, built.stderr
    return subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)


def test_a_function_value_names_a_foreign_entry_thunk() -> None:
    c_source = compile_c(FUNCTION_VALUES)
    thunk = function_text(c_source, "static int __btrc_entry_risky(int x)")

    # A: entered with the flag set, the target does not run; B: an error with
    # no btrc frame waiting is reported.
    assert re.search(
        r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+return 0;\n\s+\}\n\s+int __btrc_call_result_\d+ = risky\(x\);",
        thunk,
    )
    assert re.search(
        r"if \(__btrc_error_state_\d+->foreign_wait == 0\) \{\n\s+\(void\)\(__btrc_error_unhandled\(\)\);",
        thunk,
    )
    main = function_text(c_source, "int main(void)")
    assert (
        "apply(__btrc_entry_risky, 2)" in main
        and "apply(__btrc_entry_Util_twice, 4)" in main
    )
    # A clean target's thunk only forwards: Stage 5 deleted it and renamed its references.
    assert "__btrc_entry_clean" not in c_source and "apply(clean, 5)" in main
    # The indirect call in apply is bracketed by the wait count.
    apply = function_text(c_source, "int apply(__btrc_fn_int_int f, int x)")
    assert re.search(r"\+\+__btrc_error_state_\d+->foreign_wait", apply)


def test_the_dispatcher_of_a_throwing_implementation_keeps_its_guard() -> None:
    dispatcher = function_text(
        compile_c(INTERFACE_DISPATCH), "static int IShape_area(IShape* self)"
    )

    assert re.search(
        r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+goto __btrc_error_exit_\d+;",
        dispatcher,
    )


# A thread result and a Mutex value of a class type carry a raise callback.
THREAD_RECORDS = """
class Box {
    public int v;
    public Box(int v) { self.v = v; }
}

int main() {
    Box held = new Box(5);
    var t = spawn(() => new Box(held.v - 1));
    Box b = t.join();
    Mutex<Box> m = Mutex(held);
    print(f"{b.v}");
    return 0;
}
"""


def test_thread_and_mutex_records_raise_through_the_pending_error() -> None:
    main = function_text(compile_c(THREAD_RECORDS), "int main(void)")

    assert "__btrc_error_raise" in main and "__btrc_throw" not in main


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
@pytest.mark.parametrize(
    "name, expected",
    [
        (
            "values",
            "2 3 4 8\ncaught risky 3\ncaught negative twice\n1\ncaught seven\ncaught seven\n",
        ),
        # The catch runs; later comparator calls skip the body (A); the array is a permutation.
        ("qsort", "caught comparator failed after 3 calls\nsum 15\n"),
        (
            "threads",
            "good 10\njoined caught worker 2 failed\nleaving scope\nunjoined caught worker 3 failed\n",
        ),
        ("interface", "9\ncaught broken area\n"),
        (
            "array",
            "release 102\nrelease 2\nfill 105\nrelease 104\nrelease 4\ncaught risky 3\n",
        ),
    ],
)
def test_foreign_entries_threads_interfaces_and_arrays_run(
    c_compiler: str, tmp_path: Path, name: str, expected: str
) -> None:
    source = {
        "values": FUNCTION_VALUES,
        "qsort": QSORT_COMPARATOR,
        "threads": THREAD_ENTRY_THROWS,
        "interface": INTERFACE_DISPATCH,
        "array": RUNTIME_ARRAY,
    }[name]
    result = run(compile_c(source), c_compiler, tmp_path)

    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


@pytest.mark.skipif(
    NO_C11 or sys.platform == "win32",
    reason="requires a host C11 compiler and pthreads",
)
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_a_callback_entered_with_an_error_pending_does_not_run(
    c_compiler: str, tmp_path: Path
) -> None:
    """Gate B4: the second callback's body does not run and its catch does not see the first's error."""
    result = run_with_harness(compile_c(TWO_CALLBACKS), c_compiler, tmp_path)

    assert (result.returncode, result.stderr) == (0, "")
    assert (
        result.stdout
        == "main caught first failed secondRan 0\nsecond body\nsecondRan 1\n"
    )


@pytest.mark.skipif(
    NO_C11 or sys.platform == "win32",
    reason="requires a host C11 compiler and pthreads",
)
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_a_foreign_thread_reports_its_callback_error(
    c_compiler: str, tmp_path: Path
) -> None:
    """Gate B3: no btrc frame waits on that thread, so the thunk reports the error."""
    result = run_with_harness(compile_c(FOREIGN_THREAD), c_compiler, tmp_path)

    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        "entry runs\n",
        "Unhandled exception: foreign thread failure\n",
    )


# -- gate E2: nested try, catch and finally ----------------------------------

E2_KINDS = ("c", "f", "cf")
E2_ACTIONS = ("throw", "return", "break", "continue", "fall")


def e2_cases() -> list[tuple[tuple[str, ...], str, bool]]:
    """Every combination of three nested statements (a catch, a finally or
    both) with each action in the innermost body; with a catch at level 1,
    also a throw whose catch raises again."""
    cases: list[tuple[tuple[str, ...], str, bool]] = []
    for kinds in itertools.product(E2_KINDS, repeat=3):
        cases.extend((kinds, action, False) for action in E2_ACTIONS)
        if "c" in kinds[1]:
            cases.append((kinds, "throw", True))
    # Exercise the eight-deep lowering without generating 3**8 copies of each action.
    for first in range(len(E2_KINDS)):
        kinds = tuple(E2_KINDS[(first + level) % len(E2_KINDS)] for level in range(8))
        cases.extend((kinds, action, False) for action in E2_ACTIONS)
    return cases


def e2_source(cases: list[tuple[tuple[str, ...], str, bool]]) -> str:
    lines = [
        *TOKEN.strip()
        .replace('print(f"release {self.id}")', 'print(f"rel {self.id}")')
        .splitlines(),
        "",
    ]
    for number, (kinds, action, rethrow) in enumerate(cases):
        lines.append(f"void case{number}() {{")
        lines.extend(_e2_level(number, 0, kinds, action, rethrow, "    "))
        lines.extend(["}", ""])
    lines.append("int main() {")
    lines.extend(
        f'    try {{ case{number}(); }} catch (string e) {{ print(f"{number} escaped {{e}}"); }}'
        for number in range(len(cases))
    )
    lines.extend(["    return 0;", "}"])
    return "\n".join(lines) + "\n"


def _e2_level(
    number: int,
    level: int,
    kinds: tuple[str, ...],
    action: str,
    rethrow: bool,
    pad: str,
) -> list[str]:
    inner = pad + "        "
    lines = [
        f"{pad}for (int i{level} = 0; i{level} < 2; i{level}++) {{",
        f'{pad}    print(f"{number} a{level} {{i{level}}}");',
        f"{pad}    try {{",
        f"{inner}Token t{level} = new Token({number * 10 + level});",
    ]
    if level + 1 < len(kinds):
        lines.extend(_e2_level(number, level + 1, kinds, action, rethrow, inner))
    elif action != "fall":
        statement = {
            "throw": 'throw "x";',
            "return": "return;",
            "break": "break;",
            "continue": "continue;",
        }[action]
        lines.append(f"{inner}if (i{level} == 0) {{ {statement} }}")
    lines.append(f'{inner}print(f"{number} t{level} {{t{level}.id}}");')
    if "c" in kinds[level]:
        lines.extend(
            [
                f"{pad}    }} catch (string e) {{",
                f'{inner}print(f"{number} c{level} {{e}}");',
            ]
        )
        if rethrow and level == 1:
            lines.append(f'{inner}throw "re1";')
    if "f" in kinds[level]:
        lines.extend([f"{pad}    }} finally {{", f'{inner}print("{number} f{level}");'])
    lines.extend([f"{pad}    }}", f'{pad}    print("{number} z{level}");', f"{pad}}}"])
    return lines


def e2_expected(cases: list[tuple[tuple[str, ...], str, bool]]) -> str:
    """The log the language defines: a body's managed local is released when
    the body exits, before its catch or finally; a catch handles a throw; a
    finally runs after the body or catch and its own exit wins; a throw in a
    catch skips the sibling finally (section 1.3)."""
    out: list[str] = []
    for number, (kinds, action, rethrow) in enumerate(cases):
        completion = _e2_run(number, 0, kinds, action, rethrow, out)
        if completion[0] == "throw":
            out.append(f"{number} escaped {completion[1]}")
    return "".join(f"{line}\n" for line in out)


def _e2_run(
    number: int,
    level: int,
    kinds: tuple[str, ...],
    action: str,
    rethrow: bool,
    out: list[str],
) -> tuple[str, ...]:
    for index in range(2):
        out.append(f"{number} a{level} {index}")
        if level + 1 < len(kinds):
            completion = _e2_run(number, level + 1, kinds, action, rethrow, out)
        elif index == 0 and action != "fall":
            completion = ("throw", "x") if action == "throw" else (action,)
        else:
            completion = ("normal",)
        if completion == ("normal",):
            out.append(f"{number} t{level} {number * 10 + level}")
        out.append(f"rel {number * 10 + level}")
        if completion[0] == "throw" and "c" in kinds[level]:
            out.append(f"{number} c{level} {completion[1]}")
            if rethrow and level == 1:
                return ("throw", "re1")
            completion = ("normal",)
        if "f" in kinds[level]:
            out.append(f"{number} f{level}")
        if completion[0] in ("throw", "return"):
            return completion
        if completion == ("break",):
            break
        if completion == ("continue",):
            continue
        out.append(f"{number} z{level}")
    return ("normal",)


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
def test_nested_try_statements_match_the_model(tmp_path: Path) -> None:
    """Three-level combinations and eight-level paths, each compiler's binary
    against the model's log."""
    cases = e2_cases()
    c_source = compile_c(e2_source(cases))
    expected = e2_expected(cases)
    for c_compiler in HOST_C_COMPILERS:
        result = run(c_source, c_compiler, tmp_path)
        assert (result.returncode, result.stderr) == (0, ""), c_compiler
        assert result.stdout == expected, c_compiler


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
        (
            "__btrc_tuple_int_int",
            IRCompoundLiteral(c_type=CType(text="__btrc_tuple_int_int"), fields=[]),
        ),
    ],
)
def test_the_frame_exit_returns_zero_by_return_type(
    spelling: str, zero: object
) -> None:
    assert ExceptionLowerer.frame_zero(CType(text=spelling)) == zero


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_an_uncaught_throw_releases_every_scope_then_reports(
    c_compiler: str, tmp_path: Path
) -> None:
    result = run(compile_c(NESTED_THROW), c_compiler, tmp_path)

    assert result.returncode == 1
    # The first iteration released its token normally.
    assert result.stdout == "release 10\nrelease 100\nrelease 11\nrelease 1\n"
    assert result.stderr == "Unhandled exception: stop at 11 with 100\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_an_error_that_leaves_a_callee_unwinds_its_caller(
    c_compiler: str, tmp_path: Path
) -> None:
    result = run(compile_c(CALLEE_THROW), c_compiler, tmp_path)

    # The guard after risky(2) jumps to main's frame exit: nothing after the call runs.
    assert result.returncode == 1
    assert result.stdout == "release 2\n"
    assert result.stderr == "Unhandled exception: too big\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
def test_a_program_that_does_not_throw_runs_as_before(
    c_compiler: str, tmp_path: Path
) -> None:
    result = run(compile_c(NO_THROW), c_compiler, tmp_path)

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


def run_with(
    c_source: str, c_compiler: str, directory: Path, stop: int
) -> subprocess.CompletedProcess[str]:
    path = directory / "program.c"
    binary = directory / f"program-{Path(c_compiler).name}"
    if not binary.exists():
        path.write_text(c_source)
        built = subprocess.run(
            [c_compiler, *FLAGS, str(path), "-o", str(binary), "-lm", "-pthread"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert built.returncode == 0, built.stderr
    return subprocess.run(
        [str(binary), str(stop)], capture_output=True, text=True, timeout=60
    )


def test_every_guarded_call_is_followed_by_its_guard() -> None:
    main = function_text(
        compile_c(placement_program(PLACEMENT_ROWS["operands"][0])),
        "int main(int argc, char** argv)",
    )

    # Each operand's call sits in its own statement, followed by a guard
    # read through the function's error-state local (D14). Stage 5 deleted
    # the guard after pair(), which cannot throw.
    guards = re.findall(
        r"if \(__btrc_error_state_\d+->error_pending\) \{\n\s+goto (__btrc_\w+);", main
    )
    assert len(guards) == 2
    assert re.search(
        r"\(void\)\(\(__btrc_call_result_\d+ = pair\(__btrc_call_operand_\d+, __btrc_call_operand_\d+\)\)\);\n\s+int b = ",
        main,
    )
    assert re.search(
        r"__btrc_call_operand_\d+ = step\(1\)\)\);\n\s+if \(__btrc_error_state_", main
    )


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


def test_string_conversion_temporaries_use_the_callee_return_types() -> None:
    source = """
enum Color { RED };
class Label {
    public string toString() { throw "conversion"; }
}
string asText(Label label, Color color) {
    string text = label;
    return f"{color.toString()} {text}";
}
int main() {
    try { print(asText(Label(), Color.RED)); }
    catch (string error) { print(error); }
    return 0;
}
"""
    c = compile_c(source)
    for c_type, callee in (
        ("const char*", "Color_toString"),
        ("char*", "Label_toString"),
    ):
        assert re.search(
            rf"(?m)^\s*{re.escape(c_type)} (__btrc_call_result_\d+);\n\s*\(void\)\(\(\1 = {callee}\(",
            c,
        )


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
@pytest.mark.parametrize(
    "c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name
)
@pytest.mark.parametrize("row", sorted(PLACEMENT_ROWS))
def test_each_placement_row_stops_where_its_call_throws(
    row: str, c_compiler: str, tmp_path: Path
) -> None:
    body, calls = PLACEMENT_ROWS[row]
    c_source = compile_c(placement_program(body))
    for stop in range(calls + 1):
        result = run_with(c_source, c_compiler, tmp_path, stop)
        assert (result.stdout, result.stderr, result.returncode) == _expected_log(
            row, stop
        ), (row, stop)


def prune_differential(
    source: str,
    filename: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    args: tuple[str, ...] = (),
) -> None:
    optimized = compile_c(source, filename)
    with monkeypatch.context() as patch:
        patch.setattr(
            IROptimizer,
            "__init__",
            functools.partialmethod(IROptimizer.__init__, preserve_error_guards=True),
        )
        conservative = compile_c(source, filename)
    link = (
        (*ALLOCATION_REDIRECTS, str(ALLOCATION_TRACKER))
        if "arc_test_allocation_checkpoint" in source
        else ()
    )
    outputs = []
    for generated in (optimized, conservative):
        completed = run(
            generated, HOST_C_COMPILERS[0], tmp_path, extra_args=link, args=args
        )
        outputs.append((completed.returncode, completed.stdout, completed.stderr))
    assert outputs[0] == outputs[1]


def exception_fixture_paths() -> list[Path]:
    tests = Path(__file__).resolve().parents[2]
    corpus = tests / "corpus"
    paths = {
        path
        for group in ("control_flow", "functions", "generics", "memory", "threads")
        for path in (corpus / group).glob("*.btrc")
        if re.search(r"\b(?:try\s*\{|throw\s+)", path.read_text())
    }
    fixtures = tests / "unit/btrc/fixtures"
    paths.update(
        path
        for word in ("Throw", "Exception", "Cleanup", "ConstructorAbandon")
        for path in fixtures.glob(f"*{word}*Runtime.btrc")
    )
    return sorted(paths)


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    "source", exception_fixture_paths(), ids=lambda path: path.stem
)
def test_guard_pruning_preserves_exception_and_lifetime_fixtures(
    source: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prune_differential(source.read_text(), str(source), monkeypatch, tmp_path)


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    ("source", "args"),
    [
        pytest.param(e2_source(e2_cases()), (), id="nested-control"),
        pytest.param(NESTED_THROW, (), id="unhandled"),
        pytest.param(RETURN_THROUGH_FINALLY, (), id="owned-return"),
        pytest.param(A5_CAUGHT, (), id="caught-retain"),
        pytest.param(A5_ESCAPES, (), id="escaping-retain"),
        pytest.param(A5_PLAIN, (), id="indirect-retain"),
        *(
            pytest.param(
                f'int main() {{ try {{ throw "{("x" * length)}"; }} catch (string e) {{ print(e); }} return 0; }}',
                (),
                id=f"message-{length}",
            )
            # 4095 is C11's minimum string-literal limit, which -pedantic enforces.
            for length in (0, 1023, 1024, 4095)
        ),
        *(
            pytest.param(
                placement_program(PLACEMENT_ROWS[row][0]),
                (str(stop),),
                id=f"{row}-{stop}",
            )
            for row in ("owned", "do", "update")
            for stop in range(PLACEMENT_ROWS[row][1] + 1)
        ),
    ],
)
def test_guard_pruning_preserves_throws_and_owned_temporaries(
    source: str, args: tuple[str, ...], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prune_differential(source, "ErrorReturn.btrc", monkeypatch, tmp_path, args)


@pytest.mark.skipif(
    NO_C11 or not shutil.which("nm"), reason="requires a host C11 compiler and nm"
)
def test_linked_exception_program_has_no_nonlocal_jump_dependency(
    tmp_path: Path,
) -> None:
    compiler = HOST_C_COMPILERS[0]
    assert run(compile_c(TRY), compiler, tmp_path).returncode == 0
    binary = tmp_path / f"program-{Path(compiler).name}"
    symbols = subprocess.check_output(["nm", "-u", str(binary)], text=True)
    undefined = {
        line.split()[-1].lstrip("_").partition("@")[0]
        for line in symbols.splitlines()
        if line.split()
    }
    assert undefined.isdisjoint({"setjmp", "longjmp", "sigsetjmp", "siglongjmp"})


GATE_E3_CASES = [
    pytest.param(
        """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

class Failing {
    public Token held;
    public Failing(int n) {
        self.held = new Token(n);
        if (n > 1) { throw f"constructor {n}"; }
    }
}

int main() {
    Token a = new Token(1);
    Failing f = new Failing(2);
    print(f"unreachable {f.held.id} {a.id}");
    return 0;
}
""",
        "release 2\nrelease 1\n",
        "constructor 2",
        id="e3-constructor",
    ),
    pytest.param(
        """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

int main() {
    Token a = new Token(1);
    var check = (int n) => {
        Token inner = new Token(n);
        if (n > 1) { throw f"lambda {inner.id}"; }
        return n;
    };
    print(f"first {check(1)}");
    print(f"second {check(2)}");
    print(f"unreachable {a.id}");
    return 0;
}
""",
        "release 1\nfirst 1\nrelease 2\nrelease 1\n",
        "lambda 2",
        id="e3-lambda",
    ),
    pytest.param(
        """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

class Box<T> {
    public T value;
    public Box(T value) { self.value = value; }
    public T checked(int n) {
        if (n > 1) { throw f"generic {n}"; }
        return self.value;
    }
}

int main() {
    Box<Token> box = new Box<Token>(new Token(1));
    Token first = box.checked(1);
    print(f"first {first.id}");
    Token second = box.checked(2);
    print(f"unreachable {second.id}");
    return 0;
}
""",
        "first 1\nrelease 1\n",
        "generic 2",
        id="e3-generic",
    ),
    pytest.param(
        """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

int main() {
    Token a = new Token(1);
    try {
        Token b = new Token(2);
        print(f"body {b.id}");
    } finally {
        throw f"finally {a.id}";
    }
    print("unreachable");
    return 0;
}
""",
        "body 2\nrelease 2\nrelease 1\n",
        "finally 1",
        id="e3-finally",
    ),
]


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
@pytest.mark.parametrize(
    ("source", "expected_stdout", "expected_stderr"), GATE_E3_CASES
)
def test_uncaught_throws_release_and_report_across_entry_shapes(
    source: str, expected_stdout: str, expected_stderr: str, tmp_path: Path
) -> None:
    emitted = compile_c(source)
    for compiler in HOST_C_COMPILERS:
        result = run(emitted, compiler, tmp_path)
        assert result.returncode == 1
        assert result.stdout == expected_stdout
        assert expected_stderr in result.stderr


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
def test_exception_message_edge_cases_and_pad_release(tmp_path: Path) -> None:
    source = """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

string repeat(int count) {
    string text = "";
    for (int i = 0; i < count; i++) { text = text + "x"; }
    return text;
}

void rethrow(int n) {
    try {
        throw f"inner {n}";
    } catch (string e) {
        throw e;
    }
}

void released(int n) {
    Token held = new Token(n);
    string message = f"dynamic {n} {held.id}";
    throw message;
}

int main() {
    for length in [0, 1, 1022, 1023, 1024, 4095, 4096] {
        try { throw repeat(length); } catch (string e) { print(f"{length} {e.length()}"); }
    }
    try { throw ""; } catch (string e) { print(f"empty [{e}]"); }
    try { rethrow(3); } catch (string e) { print(f"outer {e}"); }
    try { released(4); } catch (string e) { print(f"caught {e}"); }
    return 0;
}
"""
    emitted = compile_c(source)
    expected = (
        "0 0\n1 1\n1022 1022\n1023 1023\n1024 1023\n4095 1023\n4096 1023\n"
        "empty []\nouter inner 3\nrelease 4\ncaught dynamic 4 4\n"
    )
    for compiler in HOST_C_COMPILERS:
        result = run(emitted, compiler, tmp_path)
        assert result.returncode == 0, result.stderr
        assert result.stdout == expected


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
def test_destructor_throw_during_entry_cycle_flush_exits_fatally(
    tmp_path: Path,
) -> None:
    source = """
class Node {
    public Node? next;
    public int id;
    public Node(int id) { self.id = id; }
    public void __del__() {
        print(f"hook {self.id}");
        if (self.id == 1) { throw f"hook failed {self.id}"; }
    }
}

int main() {
    Node a = new Node(1);
    Node b = new Node(2);
    a.next = b;
    b.next = a;
    print("built");
    return 0;
}
"""
    emitted = compile_c(source)
    for compiler in HOST_C_COMPILERS:
        result = run(emitted, compiler, tmp_path)
        assert result.returncode == 1
        assert "built\n" in result.stdout
        assert "hook failed 1" in result.stderr


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
def test_native_thread_invoke_refuses_entry_from_spawned_btrc_thread(
    tmp_path: Path,
) -> None:
    source = """
int action(void* context) {
    print("action ran");
    return 7;
}

int probe() {
    int result = 99;
    int status = __btrc_native_thread_invoke(action, null, &result);
    return status * 1000 + result;
}

int main() {
    var worker = spawn(() => probe());
    print(f"thread {worker.join()}");
    return 0;
}
"""
    emitted = compile_c(source)
    for compiler in HOST_C_COMPILERS:
        result = run(emitted, compiler, tmp_path)
        assert result.returncode == 0, result.stderr
        assert result.stdout == "thread 1099\n"


@pytest.mark.skipif(NO_C11, reason="requires a host C11 compiler")
def test_uncaught_throw_from_btrc_main_entry_releases_and_exits(tmp_path: Path) -> None:
    source = """
class Token {
    public int id;
    public Token(int id) { self.id = id; }
    public void __del__() { print(f"release {self.id}"); }
}

int main() {
    Token a = new Token(1);
    if (a.id > 0) { throw f"btrc_main {a.id}"; }
    return 0;
}
"""
    emitted = compile_c(source).replace("int main(void)", "int btrc_main(void)")
    harness = emitted + "\nint main(void) { return btrc_main(); }\n"
    for compiler in HOST_C_COMPILERS:
        result = run(harness, compiler, tmp_path)
        assert result.returncode == 1
        assert result.stdout == "release 1\n"
        assert "btrc_main 1" in result.stderr
