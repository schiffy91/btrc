"""Class declaration rules both compilers enforce alike."""

from pathlib import Path

import pytest

from tests.unit.btrc.dual_frontend_harness import compile_both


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
