"""Declarator-aware qualifier provenance and strict-C boundaries."""

import subprocess
from pathlib import Path

import pytest

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.analyzer.storage import StorageModel
from src.compiler.python.application.pipeline import CompilationPipeline
from src.compiler.python.application.results import CompilerOptions
from src.compiler.python.ir.lowering.lowerer import IRLowerer
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.generated import TypeExpr
from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT


def _analyze(source):
    program = Parser(Lexer(source, "<qualifier-contract>").tokenize()).parse()
    return SemanticAnalyzer().analyze(program)


def _emit(source):
    analyzed = _analyze(source)
    assert analyzed.errors == []
    module = IRLowerer(analyzed).lower()
    pipeline = CompilationPipeline()
    module = pipeline.optimize(module, CompilerOptions())
    return module, pipeline.emit(module)


def test_effective_storage_and_decay_provenance_are_distinct():
    typedefs = {"V": TypeExpr(base="int", is_volatile=True)}
    scalar = TypeExpr(base="V")
    pointer = TypeExpr(base="V", pointer_depth=1)
    array = TypeExpr(base="V", is_array=True)

    assert StorageModel.effective_outer_volatile(scalar, typedefs, ())
    assert not StorageModel.effective_outer_volatile(pointer, typedefs, ())
    assert StorageModel.effective_outer_volatile(array, typedefs, ())
    assert StorageModel.volatile_qualifier_depths(pointer, typedefs, ()) == frozenset({1})
    assert StorageModel.volatile_qualifier_depths(array, typedefs, ()) == frozenset({1})


def test_spelled_volatile_qualifies_the_type_before_its_pointers():
    """`volatile T* p` points to a volatile T, as in C; a reference base is the qualified reference."""
    pointer = TypeExpr(base="int", pointer_depth=1, is_volatile=True)
    double = TypeExpr(base="int", pointer_depth=2, is_volatile=True)
    elements = TypeExpr(base="int", pointer_depth=1, is_array=True, is_volatile=True)
    string_pointer = TypeExpr(base="string", pointer_depth=1, is_volatile=True)
    nullable_string = TypeExpr(base="string", pointer_depth=1, is_nullable=True, is_volatile=True)
    class_reference = TypeExpr(base="Box", pointer_depth=1, is_volatile=True)

    assert StorageModel.volatile_qualifier_depths(pointer, {}, ()) == frozenset({1})
    assert not StorageModel.effective_outer_volatile(pointer, {}, ())
    assert StorageModel.volatile_qualifier_depths(double, {}, ()) == frozenset({2})
    assert StorageModel.volatile_qualifier_depths(elements, {}, ()) == frozenset({2})
    assert StorageModel.volatile_qualifier_depths(string_pointer, {}, ()) == frozenset({1})
    assert StorageModel.volatile_qualifier_depths(nullable_string, {}, ()) == frozenset({0})
    assert StorageModel.volatile_qualifier_depths(class_reference, {}, {"Box"}) == frozenset({0})
    assert StorageModel.effective_outer_volatile(class_reference, {}, {"Box"})


def test_typedef_qualifier_depths_preserve_hidden_declarator_layers():
    typedefs = {
        "C": TypeExpr(base="int", is_const=True),
        "CP": TypeExpr(base="C", pointer_depth=1),
        "V": TypeExpr(base="int", is_volatile=True),
        "VP": TypeExpr(base="V", pointer_depth=1),
    }

    assert StorageModel.const_qualifier_depths(TypeExpr(base="C"), typedefs) == frozenset({0})
    assert StorageModel.const_qualifier_depths(TypeExpr(base="C", pointer_depth=1), typedefs) == frozenset({1})
    assert StorageModel.const_qualifier_depths(TypeExpr(base="CP"), typedefs) == frozenset({1})
    assert StorageModel.const_qualifier_depths(TypeExpr(base="CP", is_const=True), typedefs) == frozenset({0, 1})
    assert StorageModel.volatile_qualifier_depths(TypeExpr(base="VP"), typedefs, ()) == frozenset({1})
    assert StorageModel.volatile_qualifier_depths(TypeExpr(base="VP", is_volatile=True), typedefs, ()) == frozenset(
        {0, 1}
    )


@pytest.mark.parametrize(
    "source",
    [
        "volatile int value = 0; int* alias = &value; int main(){ return 0; }",
        "struct S { volatile int value; }; int main(){ S s = {0}; int* p = &s.value; return 0; }",
        "void take(int* p){} int main(){ volatile int values[1]={0}; take(values); return 0; }",
        """
            typedef volatile int V;
            typedef V* P;
            int main() {
                V value = 0;
                P pointer = &value;
                int* bad = &pointer[0];
                return 0;
            }
        """,
        """
            typedef volatile int V;
            typedef V* P;
            int main() {
                V value = 0;
                P pointer = &value;
                int* bad = &*pointer;
                return 0;
            }
        """,
        """
            typedef volatile int V;
            typedef V* P;
            int main() {
                V value = 0;
                Vector<P> pointers = [&value];
                int* bad = pointers[0];
                return 0;
            }
        """,
        """
            typedef volatile int V;
            class Box<T> {
                public T value;
                public Box(T value) { self.value = value; }
            }
            int main() {
                Box<V> box = new Box<V>(0);
                int* bad = &box.value;
                return 0;
            }
        """,
        """
            typedef volatile int V;
            typedef V* P;
            class Source<T> {
                public Source() {}
                public T get() { return (T)null; }
            }
            int main() {
                Source<P> source = new Source<P>();
                int* bad = source.get();
                return 0;
            }
        """,
        """
            typedef volatile int V;
            typedef V* P;
            class Source<T> {
                public Source() {}
                public T __neg__() { return (T)null; }
            }
            int main() {
                Source<P> source = new Source<P>();
                int* bad = -source;
                return 0;
            }
        """,
        """
            typedef volatile int V;
            typedef V* P;
            class Source<T> {
                public Source() {}
                public T get(int index) { return (T)null; }
            }
            int main() {
                Source<P> source = new Source<P>();
                int* bad = source[0];
                return 0;
            }
        """,
    ],
)
def test_nested_volatile_loss_is_rejected_before_ir(source):
    errors = _analyze(source).errors
    assert any("would discard volatile storage qualification" in error for error in errors)
    assert any("unsupported layered pointer qualifiers" in error for error in errors)


@pytest.mark.parametrize(
    "source, subject",
    [
        ("const int f(){ return 1; } int main(){ return 0; }", "function 'f'"),
        (
            "class C { public volatile int f(){ return 0; } } int main(){ return 0; }",
            "method 'C.f'",
        ),
        ("__fn_ptr<const int> callback; int main(){ return 0; }", "Global 'callback'"),
        (
            "int main(){ var callback = const int function(){ return 1; }; return 0; }",
            "Lambda return type",
        ),
    ],
)
def test_callable_outer_cv_results_are_rejected(source, subject):
    errors = _analyze(source).errors
    assert any(subject in error and "C discards qualifiers" in error for error in errors)


@pytest.mark.parametrize(
    "source",
    [
        "const char* f(const char* value){ return value; } int main(){ return 0; }",
        "typedef const int C; C* f(){ return null; } int main(){ return 0; }",
        "typedef const int* CP; CP f(){ return null; } int main(){ return 0; }",
        "typedef volatile int V; V* f(){ return null; } int main(){ return 0; }",
        "typedef volatile int V; typedef V* VP; VP f(){ return null; } int main(){ return 0; }",
        "class C { public volatile int* f(){ return null; } } int main(){ return 0; }",
        "typedef volatile int* VP; VP f(){ return null; } int main(){ return 0; }",
    ],
)
def test_callable_pointee_cv_results_are_accepted(source):
    assert _analyze(source).errors == []


@pytest.mark.parametrize(
    "source",
    [
        "typedef const int C; C f(){ return 1; } int main(){ return 0; }",
        "typedef int* P; const P f(){ return null; } int main(){ return 0; }",
        "typedef int* P; volatile P f(){ return null; } int main(){ return 0; }",
        "typedef volatile string VS; VS f(){ return null; } int main(){ return 0; }",
    ],
)
def test_callable_outer_cv_results_hidden_by_typedef_are_rejected(source):
    errors = _analyze(source).errors
    assert any("C discards qualifiers" in error for error in errors)


def test_const_rich_enum_payload_is_rejected_but_const_pointee_is_valid():
    rejected = _analyze("enum class Payload { Some(const int value), None } int main(){ return 0; }")
    assert any("cannot use const storage" in error for error in rejected.errors)

    accepted = _analyze("enum class Payload { Some(const int* value), None } int main(){ return 0; }")
    assert accepted.errors == []


def test_effective_metadata_does_not_duplicate_physical_qualifiers():
    module, emitted = _emit(
        """
        typedef volatile int V;
        struct Probe { V value; V* pointer; volatile int values[2]; };
        V global = 0;
        int read(V value) { V local = value; return local; }
        int main(){ Probe probe = {0}; return read(global) + probe.value; }
        """
    )
    probe = next(item for item in module.struct_defs if item.name == "Probe")
    fields = {field.name: field for field in probe.fields}
    assert (fields["value"].is_volatile, fields["value"].effective_is_volatile) == (False, True)
    assert (fields["pointer"].is_volatile, fields["pointer"].effective_is_volatile) == (False, False)
    assert (fields["values"].is_volatile, fields["values"].effective_is_volatile) == (True, True)
    global_value = next(item for item in module.global_decls if item.name == "global")
    assert (global_value.is_volatile, global_value.effective_is_volatile) == (False, True)
    read = next(item for item in module.function_defs if item.name.endswith("read"))
    assert (read.params[0].is_volatile, read.params[0].effective_is_volatile) == (False, True)
    local = next(item for item in read.body.stmts if getattr(item, "name", None) == "local")
    assert (local.is_volatile, local.effective_is_volatile) == (False, True)
    assert "volatile V" not in emitted


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_typedef_preserved_volatile_aliases_compile_as_strict_c11(
    tmp_path: Path,
    c_compiler: str,
):
    _, emitted = _emit(
        """
        typedef volatile int V;
        typedef V* P;
        struct Probe { V value; };
        void writeValue(V* value) { *value = 7; }
        int main() {
            V value = 0;
            V values[1] = {0};
            P pointer = &value;
            long distance = pointer - pointer;
            bool absent = !pointer;
            struct Probe probe = {0};
            writeValue(&value);
            writeValue(values);
            writeValue(&pointer[0]);
            writeValue(&*pointer);
            writeValue(&probe.value);
            return value == 7 && values[0] == 7 && probe.value == 7
                && distance == 0 && !absent ? 0 : 1;
        }
        """
    )
    source = tmp_path / "qualifiers.c"
    binary = tmp_path / "qualifiers"
    source.write_text(emitted)
    built = subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
            "-lm",
            "-lpthread",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
