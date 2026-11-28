"""Class declaration rules both compilers enforce alike: private static members and generic interface binding."""

from pathlib import Path

import pytest

from tests.unit.btrc.dual_frontend_harness import compile_both, strict_dual_frontend_runtime

PRIVATE_STATIC_CLASS = """
    class Counter {
        private class int created = 0;
        private class int bump(int value) { return value + 1; }
        private static int twice(int value) { return value * 2; }
        public class int next() {
            Counter.created = Counter.bump(Counter.created);
            return Counter.twice(Counter.created);
        }
    }
"""


def test_private_static_members_are_usable_inside_their_class(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = (
        "#include <assert.h>\n"
        + PRIVATE_STATIC_CLASS
        + """
    int main() {
        assert(Counter.next() == 2);
        assert(Counter.next() == 4);
        return 0;
    }
    """
    )
    strict_dual_frontend_runtime(semantic_btrcc, tmp_path, source, "private-static")


@pytest.mark.parametrize(
    "use, message",
    [
        ("Counter.bump(1)", "Cannot access private method 'bump' of class 'Counter'"),
        ("Counter.twice(1)", "Cannot access private method 'twice' of class 'Counter'"),
        ("Counter.created", "Cannot access private field 'created' of class 'Counter'"),
    ],
)
def test_private_static_members_are_refused_outside_their_class(
    semantic_btrcc: Path, tmp_path: Path, use: str, message: str
) -> None:
    source = PRIVATE_STATIC_CLASS + f"int main() {{ return {use}; }}\n"
    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert message in result.stderr


@pytest.mark.parametrize(
    "declaration, needed",
    [
        ("class Digits implements Source", "'Digits' declares none"),
        ("class Digits<T> implements Pairs", "'Digits' declares 1 of the 2"),
    ],
)
def test_a_generic_interface_needs_the_class_type_parameters_it_binds(
    semantic_btrcc: Path, tmp_path: Path, declaration: str, needed: str
) -> None:
    source = f"""
        interface Source<T> {{ T item(int index); }}
        interface Pairs<K, V> {{ K key(int index); V value(int index); }}
        {declaration} {{
            public int item(int index) {{ return index; }}
            public int key(int index) {{ return index; }}
            public int value(int index) {{ return index; }}
        }}
        int main() {{ return 0; }}
    """
    interface = "Source<T>" if "Source" in declaration else "Pairs<K, V>"
    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert f"cannot implement generic interface '{interface}'" in result.stderr
        assert "type parameters bind to the implementing class's own, in order" in result.stderr
        assert needed in result.stderr
