"""Cross-front qualifier provenance and strict-C contracts."""

from pathlib import Path

import pytest

from tests.unit.btrc.dual_frontend_harness import compile_both
from tests.unit.btrc.selfhost_snippet_harness import compile_source, strict_build_and_run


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
            import Library.Core.Collections.Vector;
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
                public T getValue() { return (T)null; }
            }
            int main() {
                Source<P> source = new Source<P>();
                int* bad = source.getValue();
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
def test_selfhost_rejects_nested_volatile_loss(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
) -> None:
    result, _ = compile_source(semantic_btrcc, tmp_path, source)
    assert result.returncode == 1
    assert "would discard volatile storage qualification" in result.stderr
    assert "unsupported layered pointer qualifiers" in result.stderr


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
def test_selfhost_rejects_callable_outer_cv_results(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    subject: str,
) -> None:
    result, _ = compile_source(semantic_btrcc, tmp_path, source)
    assert result.returncode == 1
    assert subject in result.stderr
    assert "C discards qualifiers" in result.stderr


def test_selfhost_rejects_const_rich_enum_payload(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    result, _ = compile_source(
        semantic_btrcc,
        tmp_path,
        "enum class Payload { Some(const int value), None } int main(){ return 0; }",
    )
    assert result.returncode == 1
    assert "cannot use const storage" in result.stderr


def test_selfhost_preserves_typedef_qualified_pointees(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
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
    result, generated = compile_source(semantic_btrcc, tmp_path, source)
    assert result.returncode == 0, result.stderr
    assert "volatile V" not in generated.read_text()
    strict_build_and_run(generated, tmp_path / "qualifier-provenance")


SPELLED_VOLATILE_POINTERS = """
    class Box { public int value = 1; }
    void wipe(volatile unsigned char* data, int length) {
        for (int index = 0; index < length; index++) { data[index] = (unsigned char)0; }
    }
    int main() {
        unsigned char bytes[4];
        bytes[0] = (unsigned char)9;
        wipe(bytes, 4);
        volatile unsigned char* view = (volatile unsigned char*)bytes;
        volatile int counter = 3;
        volatile int* alias = &counter;
        volatile Box box = Box();
        volatile string text = "kept";
        return bytes[0] == 0 && view[1] == 0 && *alias == 3 && box.value == 1 && text == "kept" ? 0 : 1;
    }
"""


def test_spelled_volatile_pointer_qualifies_its_pointee_in_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    """`volatile T* p` points to a volatile T, as in C; a class or string reference is itself volatile."""
    for result, generated in compile_both(semantic_btrcc, tmp_path, SPELLED_VOLATILE_POINTERS):
        assert result.returncode == 0, result.stderr
        emitted = generated.read_text()
        assert "void wipe(volatile unsigned char* data, int length)" in emitted
        assert "volatile unsigned char* view = ((volatile unsigned char*)bytes);" in emitted
        assert "volatile int* alias = (&counter);" in emitted
        assert "Box* volatile box" in emitted
        assert "char* volatile text" in emitted
        assert "unsigned char* volatile" not in emitted
        strict_build_and_run(generated, tmp_path / f"volatile-pointee-{generated.stem}")


def test_dropping_a_spelled_volatile_pointee_is_refused_in_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        int main() {
            unsigned char bytes[1];
            volatile unsigned char* view = bytes;
            unsigned char* raw = view;
            return raw[0];
        }
    """
    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert "would discard volatile storage qualification at pointer depth 1" in result.stderr
