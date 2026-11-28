"""Pointer writes and aggregate storage survive a caught BTRC exception in both compilers."""

from pathlib import Path

import pytest

from tests.unit.btrc.selfhost_snippet_harness import compile_reference_source, compile_source, strict_build_and_run


def _compile_both(compiler: Path, tmp_path: Path, source: str):
    return (
        compile_source(compiler, tmp_path, source),
        compile_reference_source(tmp_path, source),
    )


def _check_caught_values(compiler: Path, tmp_path: Path, source: str) -> None:
    for index, (result, generated) in enumerate(_compile_both(compiler, tmp_path, source)):
        assert result.returncode == 0, result.stderr
        strict_build_and_run(generated, tmp_path / f"caught-{index}", optimization="-O2")


@pytest.mark.parametrize(
    "setup, mutation",
    (
        ("", "mutate(&x + 0);"),
        ("int* p = &x; int** pp = &p;", "**pp = 7;"),
        ("int* p = identity(&x);", "*p = 7;"),
    ),
)
def test_pointer_writes_survive_a_throw(
    semantic_btrcc: Path,
    tmp_path: Path,
    setup: str,
    mutation: str,
) -> None:
    identity = "int* identity(int* p) { return p; }" if "identity" in setup else ""
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        f"""
        void mutate(int* p) {{ *p = 7; }}
        {identity}
        int main() {{
            int x = 0; {setup}
            try {{ {mutation} throw "boom"; }}
            catch (string error) {{}}
            return x == 7 ? 0 : 1;
        }}
        """,
    )


def test_writes_through_nine_pointers_survive_a_throw(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        void mutate9(int********* p) { *********p = 7; }
        int main() {
            int x = 0;
            int* p1 = &x; int** p2 = &p1; int*** p3 = &p2;
            int**** p4 = &p3; int***** p5 = &p4;
            int****** p6 = &p5; int******* p7 = &p6;
            int******** p8 = &p7;
            try { mutate9(&p8); throw "boom"; }
            catch (string error) {}
            return x == 7 ? 0 : 1;
        }
    """
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        source,
    )


@pytest.mark.parametrize(
    "declarations, setup, mutation",
    (
        ("int* saved;", "saved = &x;", "mutate(saved);"),
        (
            "struct Holder { int* p; };",
            "struct Holder h; h.p = &x;",
            "mutate(h.p);",
        ),
        ("", "int* slots[1]; slots[0] = &x;", "*slots[0] = 7;"),
        (
            "int* saved; void mutate_saved() { *saved = 7; }",
            "saved = &x;",
            "mutate_saved();",
        ),
    ),
)
def test_stored_addresses_survive_a_throw(
    semantic_btrcc: Path,
    tmp_path: Path,
    declarations: str,
    setup: str,
    mutation: str,
) -> None:
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        f"""
        {declarations}
        void mutate(int* p) {{ *p = 7; }}
        int main() {{
            int x = 0; {setup}
            try {{ {mutation} throw "boom"; }}
            catch (string error) {{}}
            return x == 7 ? 0 : 1;
        }}
        """,
    )


@pytest.mark.parametrize(
    "declaration",
    (
        "intptr_t bits = (intptr_t)(&value); *((int*)bits) = 7;",
        "struct Holder holder = {&value}; *holder.pointer = 7;",
    ),
)
def test_declaration_initializers_preserve_addresses(
    semantic_btrcc: Path,
    tmp_path: Path,
    declaration: str,
) -> None:
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        f"""
        struct Holder {{ int* pointer; }};
        int main() {{
            int value = 0; {declaration}
            try {{ throw "boom"; }} catch (string error) {{}}
            return value == 7 ? 0 : 1;
        }}
        """,
    )


def test_a_const_pointer_argument_survives_a_throw(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        """
        int observed;
        void observe(const int* value) { observed = *value; }
        int main() {
            int value = 7;
            try { observe(&value); throw "boom"; }
            catch (string error) {}
            return value == 7 ? 0 : 1;
        }
        """,
    )


def test_out_pointer_survives_a_throw(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        """
        long strtol(const char* text, char** end, int base);
        int main() {
            char buffer[8]; buffer[0] = '7'; buffer[1] = 'a'; buffer[2] = 0; char* end = null;
            strtol(buffer, &end, 10);
            try { *end = 'x'; throw "boom"; }
            catch (string error) {}
            return buffer[0] == '7' && buffer[1] == 'x' ? 0 : 1;
        }
        """,
    )


@pytest.mark.parametrize(
    "source",
    (
        """
        int* identity(int* value) { return value; }
        int main() {
            int value = 0;
            try { identity(&value); throw "boom"; }
            catch (string error) {}
            return value;
        }
        """,
        """
        int main() {
            int value = 0; int* pointer = &value;
            bool is_null = !pointer;
            try { throw "boom"; } catch (string error) {}
            return is_null ? 1 : value;
        }
        """,
        """
        int main() {
            int value = 0; int* pointer = &value;
            (const void)pointer;
            try { throw "boom"; } catch (string error) {}
            return value;
        }
        """,
        """
        int global_value = 0;
        void mutate(int* value) { *value = 7; }
        int main() {
            int value = 0; int* pointer = &value;
            pointer = &global_value;
            try { mutate(pointer); throw "boom"; }
            catch (string error) {}
            return value;
        }
        """,
        """
        void run(int* pointer) {
            int** pointer_slot = &pointer;
            try { *pointer = 7; throw "boom"; }
            catch (string error) {}
            if (pointer_slot == null) { return; }
        }
        int main() { int value = 0; run(&value); return value == 7 ? 0 : 1; }
        """,
        """
        int value = 0;
        void mutate(int* pointer) { *pointer = 7; }
        int main() {
            int* global_pointer = &value;
            {
                int value = 1; int* local_pointer = &value;
                try { mutate(global_pointer); throw "boom"; }
                catch (string error) {}
                if (*local_pointer != 1) { return 10; }
            }
            return value == 7 ? 0 : 1;
        }
        """,
    ),
)
def test_non_writing_alias_paths_remain_precise(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
) -> None:
    for index, (result, generated) in enumerate(_compile_both(semantic_btrcc, tmp_path, source)):
        assert result.returncode == 0, result.stderr
        assert "volatile int value" not in generated.read_text()
        strict_build_and_run(
            generated,
            tmp_path / f"pointer-value-{index}",
            optimization="-O2",
        )


def test_short_circuit_keeps_the_unexecuted_path(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        """
        int global_value = 0;
        void mutate(int* value) { *value = 7; }
        int main() {
            int value = 0; int* pointer = &value; bool condition = false;
            condition && ((pointer = &global_value) != null);
            try { mutate(pointer); throw "boom"; }
            catch (string error) {}
            return value == 7 ? 0 : 1;
        }
        """,
    )


@pytest.mark.parametrize(
    "carrier",
    [
        "(intptr_t)(&value)",
        "((((intptr_t)(&value)) ^ (intptr_t)7) ^ (intptr_t)7)",
        "(((intptr_t)(&value)) & ~(intptr_t)0)",
        "(true ? (intptr_t)(&value) : (intptr_t)0)",
        "labs((intptr_t)(&value))",
        "forward(encode(&value))",
    ],
)
def test_address_round_trip_survives_a_throw(semantic_btrcc, tmp_path, carrier):
    _check_caught_values(
        semantic_btrcc,
        tmp_path,
        f"""
        #include <stdint.h>
        #include <stdlib.h>
        intptr_t encode(int* value) {{ return (intptr_t)value; }}
        intptr_t forward(intptr_t bits) {{ return bits; }}
        void mutate(intptr_t bits) {{ *((int*)bits) = 7; }}
        int main() {{
            int value = 0;
            try {{ mutate({carrier}); throw "boom"; }}
            catch (string error) {{ }}
            return value == 7 ? 0 : 1;
        }}
    """,
    )
