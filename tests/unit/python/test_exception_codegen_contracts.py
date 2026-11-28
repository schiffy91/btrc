"""White-box contracts for the setjmp/cleanup lowering boundary."""

import re
import shutil
import subprocess

import pytest

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.ir.lowering.exceptions import ExceptionLowerer
from src.compiler.python.ir.lowering.types import CodegenError
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IREnumDef,
    IRExprStmt,
    IRFor,
    IRFunctionDef,
    IRIf,
    IRLiteral,
    IRModule,
    IRParam,
    IRReturn,
    IRStmtExpr,
    IRTypedefDef,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from tests.unit.python.reference_pipeline import emit_c


def analyze_source(source):
    program = Parser(Lexer(source, "<test>").tokenize()).parse()
    return SemanticAnalyzer().analyze(program)


def test_setjmp_functions_qualify_params_loops_and_capture_locals():
    emitted = emit_c("""
        int mutate(int value) {
            try { value = 2; throw "x"; }
            catch (string message) { value++; }
            return value;
        }
        int main() {
            for (int i = 0; i < 1; i++) {
                try { i = 3; throw "loop"; }
                catch (string message) {}
            }
            int captured = 4;
            var closure = () => {
                try { captured = 5; throw "lambda"; }
                catch (string message) {}
                return captured;
            };
            int threaded = 6;
            Thread<int> worker = spawn(() => {
                try { threaded = 7; throw "thread"; }
                catch (string message) {}
                return threaded;
            });
            return mutate(closure()) + worker.join();
        }
    """)

    assert "int mutate(volatile int __btrc_setjmp_parameter_value)" in emitted
    assert "volatile int value = __btrc_setjmp_parameter_value;" in emitted
    assert "volatile int i = 0;" in emitted
    assert "for (; (i < 1); ((void)(" in emitted
    # The volatile loop variable is updated in place on every iteration.
    assert "for (; (i < 1); ((void)(i++))) {" in emitted
    assert re.search(r"static int __btrc_lambda_\d+\(void\* __btrc_env\)", emitted)
    assert re.search(r"static void\* __btrc_spawn_wrapper_\d+\(void\* __arg\)", emitted)
    assert "volatile int captured = __env->captured;" in emitted
    assert "volatile int threaded = __env->threaded;" in emitted


def test_setjmp_volatility_follows_lexical_visibility():
    outer = IRVarDecl(CType("int"), "outer")
    completed_sibling = IRVarDecl(CType("int"), "completed_sibling")
    loop_index = IRVarDecl(CType("int"), "index", IRLiteral("0"))
    capture = IRVarDecl(CType("int"), "capture")
    nested_visible = IRVarDecl(CType("int"), "nested_visible")
    inner_aggregate = IRVarDecl(CType("struct stat"), "inner_aggregate")
    after_loop = IRVarDecl(CType("int"), "after_loop")
    static_local = IRVarDecl(CType("int"), "static_local", is_static=True)

    def setjmp():
        return IRBinOp(
            IRCall("setjmp", [IRVar("frame")]),
            "==",
            IRLiteral("0"),
        )

    body = IRBlock(
        stmts=[
            outer,
            IRIf(
                condition=IRLiteral("1"),
                then_block=IRBlock(stmts=[completed_sibling]),
            ),
            IRExprStmt(expr=IRStmtExpr(stmts=[capture], result=IRLiteral("capture"))),
            IRFor(
                init=loop_index,
                condition=IRLiteral("1"),
                body=IRBlock(
                    stmts=[
                        IRIf(
                            condition=setjmp(),
                            then_block=IRBlock(
                                stmts=[
                                    IRAssign(IRVar("outer"), IRLiteral("1")),
                                    IRAssign(IRVar("parameter"), IRLiteral("1")),
                                    IRAssign(IRVar("index"), IRLiteral("1")),
                                    IRAssign(IRVar("capture"), IRLiteral("1")),
                                    nested_visible,
                                    IRIf(
                                        condition=setjmp(),
                                        then_block=IRBlock(
                                            stmts=[
                                                IRAssign(IRVar("nested_visible"), IRLiteral("1")),
                                                inner_aggregate,
                                            ]
                                        ),
                                    ),
                                ]
                            ),
                        ),
                    ]
                ),
            ),
            after_loop,
            static_local,
        ]
    )
    parameter = IRParam(CType("int"), "parameter")
    module = IRModule(
        function_defs=[
            IRFunctionDef(
                name="probe",
                return_type=CType("void"),
                params=[parameter],
                body=body,
            )
        ]
    )

    ExceptionLowerer.apply_setjmp_volatility(module)

    assert parameter.is_volatile
    assert outer.is_volatile
    assert loop_index.is_volatile
    assert capture.is_volatile
    assert nested_visible.is_volatile
    assert not completed_sibling.is_volatile
    assert not inner_aggregate.is_volatile
    assert not after_loop.is_volatile
    assert not static_local.is_volatile


def test_try_local_c_aggregate_is_not_volatile():
    emitted = emit_c("""
        struct Probe { int value; };
        void fill(struct Probe* probe) { probe->value = 42; }
        int run(int outer) {
            try {
                struct Probe probe;
                fill(&probe);
                outer = probe.value;
            } catch (string message) {}
            return outer;
        }
        int main() { return run(0); }
    """)

    assert "int run(volatile int __btrc_setjmp_parameter_outer)" in emitted
    assert "volatile int outer = __btrc_setjmp_parameter_outer;" in emitted
    assert "Probe probe;" in emitted
    assert "volatile Probe probe;" not in emitted


def test_unmodified_aggregate_parameter_is_not_volatile():
    emitted = emit_c("""
        struct Probe { int value; };
        int readValue(int* value) { return *value; }
        int readProbe(struct Probe* probe) { return readValue(&probe->value); }
        int run(struct Probe probe) {
            int result = 0;
            int* alias = &probe.value;
            try {
                result = readProbe(&probe) + readValue(alias);
                throw "done";
            }
            catch (string message) {}
            return result;
        }
        int main() { struct Probe probe = {21}; return run(probe) == 42 ? 0 : 1; }
    """)

    assert "int run(Probe probe)" in emitted
    assert "volatile Probe" not in emitted


@pytest.mark.parametrize(
    "source",
    (
        """
        volatile int globalValue = 0;
        int* globalAlias = &globalValue;
        int main() { return *globalAlias; }
        """,
        """
        volatile int globalValues[1] = {0};
        void take(int* values) {}
        int main() { take(globalValues); return 0; }
        """,
        """
        void mutate(int* value) { *value = 1; }
        int main() {
            int value = 0;
            try { mutate(&value); throw "done"; } catch (string error) {}
            return value;
        }
        """,
        """
        void mutate(int* value) { *value = 1; }
        int main() {
            int value = 0; int* alias = &value;
            try { mutate(alias); throw "done"; } catch (string error) {}
            return value;
        }
        """,
        """
        void mutate(int* values) { values[0] = 1; }
        int main() {
            int values[1] = {0};
            try { mutate(values); throw "done"; } catch (string error) {}
            return values[0];
        }
        """,
        """
        int main() {
            int value = 0; int* alias = &value;
            try { value = 1; throw "done"; } catch (string error) {}
            return *alias;
        }
        """,
        """
        void take(int* values) {}
        struct Probe { int values[2]; };
        int main() {
            struct Probe probe = {{0, 0}};
            try { probe.values[0] = 1; throw "done"; }
            catch (string error) {}
            take(probe.values);
            return 0;
        }
        """,
        """
        int main() {
            int values[1] = {0}; int* alias = values;
            try { values[0] = 1; throw "done"; } catch (string error) {}
            return alias[0];
        }
        """,
        """
        int main() {
            int values[1] = {0}; int* alias = &values[0];
            try { values[0] = 1; throw "done"; } catch (string error) {}
            return alias[0];
        }
        """,
        """
        struct Probe { int value; };
        int main() {
            struct Probe probe = {0}; int* alias = &probe.value;
            try { probe.value = 1; throw "done"; } catch (string error) {}
            return *alias;
        }
        """,
        """
        int main() {
            int first = 0; int second = 1; int* pointer = &first;
            int** alias = &pointer;
            try { pointer = &second; throw "done"; } catch (string error) {}
            return **alias;
        }
        """,
        """
        int run(int value) {
            int* alias = &value;
            try { value = 1; throw "done"; } catch (string error) {}
            return *alias;
        }
        int main() { return run(0); }
        """,
        """
        void mutate(int* value) { *value = 1; }
        void forwardMutation(int* value) { mutate(value); }
        int main() {
            int value = 0;
            try { forwardMutation(&value); throw "done"; }
            catch (string error) {}
            return value;
        }
        """,
        """
        int* escaped;
        void remember(int* value) { escaped = value; }
        int main() {
            int value = 0;
            try { remember(&value); throw "done"; }
            catch (string error) {}
            return value;
        }
        """,
        """
        class Box<T> {
            public Box() {}
            public int run(int value) {
                int* alias = &value;
                try { value = 1; throw "done"; } catch (string error) {}
                return *alias;
            }
        }
        int main() { Box<int> box = new Box<int>(); return box.run(0); }
        """,
    ),
)
def test_volatile_storage_aliases_fail_at_the_owning_stage(source):
    analyzed = analyze_source(source)
    qualifier_errors = [error for error in analyzed.errors if "would discard volatile storage qualification" in error]
    if qualifier_errors:
        assert "volatile" in source
        assert "unsupported layered pointer qualifiers" in qualifier_errors[0]
        return
    assert not analyzed.errors
    with pytest.raises(
        CodegenError,
        match=r"unsupported layered pointer qualifiers|escapes into unmodelled storage",
    ):
        emit_c(source)


@pytest.mark.parametrize(
    ("source", "storage_root"),
    (
        (
            """
            int indexCalls = 0;
            int nextIndex() { indexCalls++; return 0; }
            int main() {
                int values[1] = {0};
                try {
                    values[nextIndex()] = 1;
                    throw "done";
                } catch (string error) {}
                return values[0] + indexCalls;
            }
            """,
            "values",
        ),
        (
            """
            int indexCalls = 0;
            int nextIndex() { indexCalls++; return 0; }
            struct Probe { int values[1]; };
            class Exercise<T> {
                public int run() {
                    struct Probe probe = {{0}};
                    try {
                        probe.values[nextIndex()] = 1;
                        throw "done";
                    } catch (string error) {}
                    return probe.values[0] + indexCalls;
                }
            }
            int main() {
                Exercise<int> exercise = new Exercise<int>();
                return exercise.run();
            }
            """,
            "probe",
        ),
    ),
    ids=("ordinary-array", "generic-struct-array-field"),
)
def test_effectful_index_keeps_source_storage_provenance_across_try_throw(
    source: str,
    storage_root: str,
) -> None:
    analyzed = analyze_source(source)
    assert not analyzed.errors
    with pytest.raises(
        CodegenError,
        match=rf"storage object '{storage_root}'.*unsupported layered pointer qualifiers",
    ):
        emit_c(source)


def test_spelled_volatile_pointer_qualifies_its_pointee_in_both_fronts():
    emitted = emit_c("""
        int value = 7;
        volatile int* pointer = &value;
        int main() { return *pointer == 7 ? 0 : 1; }
    """)

    assert "volatile int* pointer = (&value);" in emitted


def test_address_of_a_volatile_object_keeps_its_qualifier():
    source = """
        int main() {
            volatile int value = 0;
            volatile int* alias = &value;
            return alias[0];
        }
    """
    assert not analyze_source(source).errors
    emitted = emit_c(source)
    assert "volatile int value = 0;" in emitted
    assert "volatile int* alias = (&value);" in emitted


def test_unaliased_and_shadowed_setjmp_storage_remains_supported():
    emitted = emit_c("""
        int main() {
            int value = 0;
            try { value = 1; throw "done"; } catch (string error) {}
            int size = sizeof(&value);
            {
                int value = 2;
                int* alias = &value;
                size = size + *alias;
            }
            return value + size;
        }
    """)

    assert "volatile int value = 0;" in emitted


def test_static_shadow_does_not_qualify_outer_automatic():
    # The outer object's address is taken, so only a misresolved write through
    # the static shadow could qualify it, and qualifier safety would then reject
    # the address it already gave away.
    emitted = emit_c("""
        int main() {
            int value = 0;
            int* outer = &value;
            {
                static int value = 0;
                try { value = 1; throw "done"; } catch (string error) {}
            }
            return *outer;
        }
    """)

    assert "volatile int value = 0;" not in emitted
    assert re.search(r"^\s*int value = 0;", emitted, re.MULTILINE)
    assert re.search(r"static int value(?:_\d+)? = 0;", emitted)


def test_cleanup_scope_markers_precede_registration_and_normal_discard():
    emitted = emit_c("""
        class Item { public Item() {} }
        int main() {
            try {
                { Item item = new Item(); }
                throw "later";
            } catch (string message) {}
            return 0;
        }
    """)

    item_declaration = emitted.index("Item* volatile item")
    marker = emitted.rfind("__btrc_cleanup_mark()", 0, item_declaration)
    registration = emitted.index("__btrc_register_cleanup(", marker)
    registration_text = emitted[registration : registration + 220]
    assert "((void*)(&item))" in registration_text
    assert re.search(r"__btrc_cleanup_take_\d+", registration_text)
    assert "Item* volatile* typed_slot" in emitted
    assert "void** ptr_ref" not in emitted
    adapter = emitted.index("static void* __btrc_cleanup_take_")
    assert emitted.index("struct Item {") < adapter < emitted.index("Item* Item_new(void) {")
    discard = emitted.index("__btrc_discard_cleanups_to(", marker)
    throw = emitted.rindex("__btrc_throw(")
    assert marker < registration < discard < throw


def test_return_expression_registration_is_discarded_before_return():
    emitted = emit_c("""
        class Item {
            public int value;
            public Item(int value) { self.value = value; }
        }
        int read(Item item) { return item.value; }
        int build() { return read(new Item(7)); }
        int main() {
            try {
                int result = build();
                if (result == 7) { throw "later"; }
            } catch (string message) {}
            return 0;
        }
    """)

    start = emitted.rindex("int build(void) {")
    end = emitted.index("\n}", start)
    body = emitted[start:end]
    marker = body.index("__btrc_cleanup_mark()")
    registration = body.index("__btrc_register_cleanup(")
    discard = body.index("__btrc_discard_cleanups_to(")
    returned = body.rindex("return ")
    assert marker < registration < discard < returned


def test_try_frames_are_indirect_and_catch_messages_are_owned():
    emitted = emit_c("""
        int main() {
            try { throw "outer"; }
            catch (string outer) {
                try { throw "inner"; } catch (string inner) {}
                assert(outer.equals("outer"));
            }
            return 0;
        }
    """)

    assert "struct __btrc_try_frame** try_stack;" in emitted
    assert "setjmp(__btrc_tls.try_stack[__btrc_tls.try_top]->env)" in emitted
    assert "longjmp(__btrc_tls.try_stack[level]->env, 1)" in emitted
    assert "__btrc_string_adopt(__btrc_strdup(__btrc_tls.error_msg))" in emitted


def test_terminating_try_catch_materializes_the_impossible_c_edge():
    emitted = emit_c("""
        int choose() {
            try { return 1; } catch (string error) { return 2; }
        }
        int main() { return choose() == 1 ? 0 : 1; }
    """)

    start = emitted.index("int choose(void) {")
    end = emitted.index("\n}", start)
    body = emitted[start:end]
    assert body.rstrip().endswith("(void)(abort());")


def test_string_exception_cleanup_uses_non_arc_unwind_path():
    emitted = emit_c("""
        void fail(string input) {
            string managed = input.substring(1, 2);
            throw managed;
        }
        int main() {
            try { fail("abcd"); } catch (string message) {}
            return 0;
        }
    """)

    assert re.search(
        r"__btrc_register_direct_cleanup\(\(\(void\*\)\(&managed\)\), "
        r"__btrc_cleanup_take_\d+, __btrc_string_release_cleanup\)",
        emitted,
    )
    assert "__btrc_register_cleanup(((void*)(&managed))" not in emitted


def test_string_pointer_arithmetic_is_a_borrowed_c_operand():
    emitted = emit_c("""
        bool matchesAt(string text, int offset) {
            return strncmp((char*)text + offset, "x", 1) == 0;
        }
        int main() { return matchesAt("ax", 1) ? 0 : 1; }
    """)

    start = emitted.index("bool matchesAt(")
    end = emitted.index("\n}", start)
    body = emitted[start:end]
    assert 'strncmp((((char*)text) + offset), "x", 1)' in body
    assert "__btrc_string_retain" not in body
    assert "__btrc_string_release" not in body


_CLOBBER_SHAPES = """
    #include <assert.h>
    class Box {
        public int v;
        public Box(int v) { self.v = v; }
    }
    int risky(int x) {
        if (x > 3) { throw "big"; }
        return x;
    }
    int returnInsideTry(int x) {
        try {
            int y = risky(x);
            return y + 1;
        } catch (string e) {
            return -1;
        }
        return 0;
    }
    int nestedTry(int x) {
        int total = 0;
        try {
            int inner = x * 2;
            Box b = new Box(x);
            try {
                inner = inner + risky(x);
                total = inner + b.v;
            } catch (string e) {
                total = inner + 7;
            }
        } catch (string e) {
            total = -1;
        }
        return total;
    }
    int withoutTry(int x) {
        Box b = new Box(x);
        return b.v + 1;
    }
    int main() {
        assert(returnInsideTry(1) == 2 && returnInsideTry(9) == -1);
        assert(nestedTry(1) == 4 && nestedTry(9) == 25);
        assert(withoutTry(2) == 3);
        return 0;
    }
"""


def _function_body(emitted: str, name: str) -> str:
    match = re.search(rf"^int {name}\((?:volatile )?int x\) \{{\n(.*?)^\}}", emitted, re.MULTILINE | re.DOTALL)
    assert match is not None, name
    return match.group(1)


def test_generated_locals_of_a_setjmp_function_are_volatile():
    """GCC's -Wclobbered judges register pseudos after -O2 coalescing, so a
    generated temporary that is never live across a setjmp (a return
    temporary, a call operand inside a nested try) can still be reported in a
    large function. Return temporaries of a setjmp function and generated
    locals of a try that encloses another try are volatile; a function without
    a setjmp keeps plain temporaries."""
    emitted = emit_c(_CLOBBER_SHAPES)

    returns = re.findall(r"^\s*(.*)\b__btrc_ret_\d+ = ", _function_body(emitted, "returnInsideTry"), re.MULTILINE)
    assert len(returns) == 2 and all(qualifier == "volatile int " for qualifier in returns), returns
    nested = _function_body(emitted, "nestedTry")
    generated = re.findall(r"^\s*([^;(]*?)\b(__btrc_\w+)(?: = [^;]*)?;$", nested, re.MULTILINE)
    assert generated, nested
    assert all("volatile" in declarator for declarator, _name in generated), generated
    assert any(name.startswith("__btrc_call_operand_") for _declarator, name in generated), generated
    assert re.search(r"^\s*int __btrc_ret_\d+ = ", _function_body(emitted, "withoutTry"), re.MULTILINE)
    assert "int withoutTry(int x) {" in emitted


def test_register_scalars_visible_at_setjmp_are_volatile():
    """GCC judges -Wclobbered on register pseudos after inlining and coalescing,
    so an unmodified parameter or a once-initialized scalar can be reported.
    Every scalar or pointer object visible at a setjmp is qualified; addressed,
    aggregate, array, static and later-declared objects keep their rules."""
    parameter = IRParam(CType("int"), "parameter")
    pointer_parameter = IRParam(CType("Box*"), "box")
    aggregate_parameter = IRParam(CType("struct stat"), "status")
    scalar = IRVarDecl(CType("int"), "scalar", IRLiteral("1"))
    unsigned = IRVarDecl(CType("unsigned long long"), "wide", IRLiteral("1"))
    enumeration = IRVarDecl(CType("Phase"), "phase", IRLiteral("0"))
    alias = IRVarDecl(CType("Count"), "count", IRLiteral("0"))
    pointer = IRVarDecl(CType("char*"), "text")
    record = IRVarDecl(CType("Pair"), "pair")
    native = IRVarDecl(CType("va_list"), "arguments")
    addressed = IRVarDecl(CType("int"), "addressed", IRLiteral("0"))
    array = IRVarDecl(CType("int"), "array", array_size=IRLiteral("2"))
    static = IRVarDecl(CType("int"), "persistent", is_static=True)
    later = IRVarDecl(CType("int"), "later", IRLiteral("0"))
    inner = IRVarDecl(CType("int"), "inner", IRLiteral("0"))
    body = IRBlock(
        stmts=[
            scalar,
            unsigned,
            enumeration,
            alias,
            pointer,
            record,
            native,
            addressed,
            array,
            static,
            IRExprStmt(IRAddressOf(IRVar("addressed"))),
            IRIf(
                condition=IRBinOp(IRCall("setjmp", [IRVar("frame")]), "==", IRLiteral("0")),
                then_block=IRBlock(stmts=[inner]),
            ),
            later,
        ]
    )
    module = IRModule(
        enum_defs=[IREnumDef(name="Phase")],
        typedef_defs=[
            IRTypedefDef(CType("long long"), "Wide"),
            IRTypedefDef(CType("Wide"), "Count"),
            IRTypedefDef(CType("struct PairStorage"), "Pair"),
        ],
        function_defs=[
            IRFunctionDef(
                name="probe",
                return_type=CType("void"),
                params=[parameter, pointer_parameter, aggregate_parameter],
                body=body,
            )
        ],
    )
    ExceptionLowerer.apply_setjmp_volatility(module)
    assert all(
        value.is_volatile for value in (parameter, pointer_parameter, scalar, unsigned, enumeration, alias, pointer)
    )
    assert not any(
        value.is_volatile for value in (aggregate_parameter, record, native, addressed, array, static, later, inner)
    )


_REGISTER_SCALARS = """
    #include <assert.h>
    class Pump {
        public int rounds = 0;
        public bool active = false;
        public int ready = 3;
        public int waitMilliseconds() { return self.ready; }
        public void pumpEvents(int timeout) {
            if (timeout > 100) { throw "too long"; }
            self.rounds = self.rounds + timeout;
        }
        public void pumpOnce(int timeoutMilliseconds) {
            int readyTimeout = self.waitMilliseconds();
            if (readyTimeout == 0 || (readyTimeout > 0 && (timeoutMilliseconds < 0 || readyTimeout < timeoutMilliseconds))) {
                timeoutMilliseconds = readyTimeout;
            }
            self.active = true;
            try {
                try {
                    self.pumpEvents(timeoutMilliseconds);
                } finally {
                    self.active = false;
                }
            } finally {
                self.active = false;
            }
        }
    }
    class Barrier {
        public int entered = 0;
        public void require(bool condition) { if (!condition) { throw "barrier"; } }
        public int poll(int turn) {
            self.entered = self.entered + (turn % 3 == 0 ? 1 : 0);
            return self.entered;
        }
    }
    int publish(int count, long key, bool fail) {
        int replace = -1;
        for (int index = count - 1; index >= 0; index--) {
            if (index == key) {
                replace = index;
                break;
            }
        }
        bool signalled = false;
        try {
            if (fail) { throw "host"; }
            signalled = true;
        } catch (string error) {
            signalled = false;
        }
        return signalled ? replace : -2;
    }
    int verify(int workers, int capacity, bool fail) {
        int window = capacity == 1 ? 1 : (workers < capacity - 1 ? workers : capacity - 1);
        Barrier barrier = new Barrier();
        int outcome = 0;
        try {
            for (int turn = 0; turn < 9; turn++) { barrier.require(barrier.poll(turn) >= 0); }
            barrier.require(!fail && barrier.entered >= window);
            outcome = window;
        } catch (string error) {
            outcome = -window;
        }
        return outcome;
    }
    int main() {
        Pump pump = new Pump();
        pump.pumpOnce(50);
        assert(pump.rounds == 3 && !pump.active);
        pump.ready = 500;
        try { pump.pumpOnce(-1); assert(false); } catch (string error) { assert(!pump.active); }
        assert(publish(4, 2, false) == 2 && publish(4, 2, true) == -2);
        assert(verify(2, 8, false) == 2 && verify(2, 8, true) == -2 && verify(4, 1, false) == 1);
        return 0;
    }
"""


def test_register_scalar_shapes_qualify_parameters_and_once_initialized_locals():
    emitted = emit_c(_REGISTER_SCALARS)
    assert (
        "void Pump_pumpOnce(Pump* volatile self, volatile int __btrc_setjmp_parameter_timeoutMilliseconds) {" in emitted
    )
    assert "volatile int timeoutMilliseconds = __btrc_setjmp_parameter_timeoutMilliseconds;" in emitted
    assert re.search(r"^\s*volatile int window = ", emitted, re.MULTILINE)
    assert re.search(r"^\s*volatile int replace = ", emitted, re.MULTILINE)
    assert "int publish(volatile int count, volatile long key, volatile bool fail) {" in emitted


def test_generated_pointer_temporaries_follow_setjmp_regions_and_storage_kinds():
    """Pointer pseudos inside one try need protection without widening to scalars,
    source locals, address-exposed objects or unaffected surrounding regions."""
    before = IRVarDecl(CType("int*"), "__btrc_before")
    after = IRVarDecl(CType("int*"), "__btrc_after")
    pointer = IRVarDecl(CType("int*"), "__btrc_pointer")
    alias = IRVarDecl(CType("PointerAlias"), "__btrc_alias")
    handler = IRVarDecl(CType("int*"), "__btrc_handler")
    scalar = IRVarDecl(CType("int"), "__btrc_scalar")
    source = IRVarDecl(CType("int*"), "sourcePointer")
    addressed = IRVarDecl(CType("int*"), "__btrc_addressed")
    array = IRVarDecl(CType("int*"), "__btrc_array", array_size=IRLiteral("2"))
    static = IRVarDecl(CType("int*"), "__btrc_static", is_static=True)
    external = IRVarDecl(CType("int*"), "__btrc_external", is_extern=True)
    body = IRBlock(
        stmts=[
            before,
            IRIf(
                condition=IRBinOp(IRCall("setjmp", [IRVar("frame")]), "==", IRLiteral("0")),
                then_block=IRBlock(
                    stmts=[
                        pointer,
                        alias,
                        scalar,
                        source,
                        addressed,
                        array,
                        static,
                        external,
                        IRExprStmt(IRAddressOf(IRVar(addressed.name))),
                    ]
                ),
                else_block=IRBlock(stmts=[handler]),
            ),
            after,
        ]
    )
    module = IRModule(
        typedef_defs=[IRTypedefDef(CType("int*"), "PointerAlias")],
        function_defs=[IRFunctionDef(name="probe", return_type=CType("void"), body=body)],
    )
    ExceptionLowerer.apply_setjmp_volatility(module)
    assert all(value.is_volatile for value in (pointer, alias, handler))
    assert before.is_volatile  # Existing visible-generated-storage rule across setjmp.
    assert all(not value.is_volatile for value in (after, scalar, source, addressed, array, static, external))


_SINGLE_TRY_POINTERS = """
    #include <stdlib.h>
    int produceValue() { return 4; }
    void store(int* values, int value) { values[0] = value; }
    int pointerTry(bool fail) {
        int* values = (int*)malloc(sizeof(int));
        if (values == NULL) { return -1; }
        values[0] = 0;
        try {
            store(values, produceValue());
            values[0] = values[0] + 3;
            if (fail) { throw "expected"; }
        } catch (string error) {
            values[0] = values[0] + 2;
        } finally {
            values[0] = values[0] + 1;
        }
        int result = values[0];
        free(values);
        return result;
    }
    int main() { assert(pointerTry(false) == 8 && pointerTry(true) == 10); return 0; }
"""


def test_single_try_pointer_call_and_storage_operands_are_volatile():
    emitted = emit_c(_SINGLE_TRY_POINTERS)
    assert re.search(r"^\s*int\* volatile __btrc_call_operand_\d+(?:\s*=[^;]*)?;", emitted, re.MULTILINE), "\n".join(
        line for line in emitted.splitlines() if "int*" in line and "__btrc_" in line
    )
    assert re.search(r"^\s*int\* volatile __btrc_storage_receiver_\d+(?:\s*=[^;]*)?;", emitted, re.MULTILINE)
    # Qualify the pointer object, never its pointee.
    assert not re.search(r"^\s*volatile int\* __btrc_(?:call_operand|storage_receiver)_\d+", emitted, re.MULTILINE)


@pytest.mark.parametrize(
    "program",
    [_CLOBBER_SHAPES, _SINGLE_TRY_POINTERS, _REGISTER_SCALARS],
    ids=["nested-and-return", "single-pointer", "register-scalars"],
)
@pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc for -Wclobbered")
def test_setjmp_shapes_build_with_gcc_clobbered_errors(tmp_path, program):
    source = tmp_path / "shapes.c"
    source.write_text(emit_c(program))
    for optimization in ("-O1", "-O2", "-O3", "-Os"):
        build = subprocess.run(
            [
                "gcc",
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Wclobbered",
                "-Werror",
                optimization,
                str(source),
                "-o",
                str(tmp_path / "shapes"),
                "-lm",
                "-lpthread",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert build.returncode == 0, build.stderr
        run = subprocess.run([str(tmp_path / "shapes")], capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr


def test_mutated_setjmp_parameters_use_local_storage_once():
    parameter = IRParam(CType("int"), "value")
    untouched = IRParam(CType("int"), "untouched")
    shadow = IRVarDecl(CType("int"), "untouched", IRLiteral("1"))
    branch = IRIf(
        condition=IRBinOp(IRCall("setjmp", [IRVar("frame")]), "==", IRLiteral("0")),
        then_block=IRBlock(
            stmts=[
                IRAssign(IRVar("value"), IRLiteral("4")),
                shadow,
                IRAssign(IRVar("untouched"), IRLiteral("2")),
            ]
        ),
    )
    function = IRFunctionDef(
        name="probe",
        return_type=CType("int"),
        params=[parameter, untouched],
        body=IRBlock(stmts=[branch, IRReturn(IRVar("value"))]),
        is_static=True,
    )
    module = IRModule(function_defs=[function])
    ExceptionLowerer.apply_setjmp_volatility(module)
    local = function.body.stmts[0]
    assert isinstance(local, IRVarDecl)
    assert local.name == "value" and local.is_volatile and local.effective_is_volatile
    assert isinstance(local.init, IRVar) and local.init.name == parameter.name
    assert parameter.name != "value"
    assert untouched.name == "untouched"
    assert function.body.stmts[1] is branch
    result = function.body.stmts[-1]
    ExceptionLowerer.apply_setjmp_volatility(module)
    assert function.body.stmts == [local, branch, result]


@pytest.mark.parametrize("hosted_type", ["pid_t", "size_t", "ssize_t", "uint64_t", "time_t", "double_t"])
def test_hosted_arithmetic_storage_visible_at_setjmp_is_volatile(hosted_type):
    parameter = IRParam(CType(hosted_type), "parameter")
    local = IRVarDecl(CType(hosted_type), "local", IRLiteral("0"))
    alias = IRVarDecl(CType("Count"), "count", IRLiteral("0"))
    addressed = IRVarDecl(CType(hosted_type), "addressed", IRLiteral("0"))
    body = IRBlock(
        stmts=[
            local,
            alias,
            addressed,
            IRExprStmt(IRAddressOf(IRVar("addressed"))),
            IRIf(IRBinOp(IRCall("setjmp", [IRVar("frame")]), "==", IRLiteral("0")), IRBlock()),
        ]
    )
    module = IRModule(
        typedef_defs=[IRTypedefDef(CType(hosted_type), "Count")],
        function_defs=[IRFunctionDef(name="probe", return_type=CType("void"), params=[parameter], body=body)],
    )
    ExceptionLowerer.apply_setjmp_volatility(module)
    assert all(value.is_volatile for value in (parameter, local, alias))
    assert not addressed.is_volatile


def test_local_typedef_representation_overrides_hosted_scalar_classification():
    module = IRModule(typedef_defs=[IRTypedefDef(CType("struct Record"), "pid_t")])
    assert "pid_t" not in ExceptionLowerer.scalar_type_aliases(module)
