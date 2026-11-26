"""Self-host parity for managed-return callback flow edges."""

from pathlib import Path

import pytest

from tests.unit.btrc.allocation_tracking_harness import tracked_strict_matrix
from tests.unit.btrc.dual_frontend_harness import compile_both
from tests.unit.btrc.selfhost_snippet_harness import strict_build_and_run

FIXTURES = Path(__file__).with_name("fixtures")
GENERIC_CALLABLE_RUNTIME = FIXTURES / "GenericCallableReturnOwnershipRuntime.btrc"
GENERIC_FOREIGN_DEFINITION = """
static char* generic_callable_foreign_value;

void genericCallableForeignSet(char* value) {
    generic_callable_foreign_value = value;
}

char* genericCallableForeignString(void) {
    return generic_callable_foreign_value;
}
"""


def _instrument_live_strings(generated: Path, definition: str = "") -> None:
    emitted = generated.read_text()
    marker = "int main(void) {"
    observer = (
        definition
        + "static size_t callable_test_live_strings(void) {\n"
        + "    size_t total = 0;\n"
        + "    for (size_t i = 0; i < __BTRC_STRING_SHARD_COUNT; i++) {\n"
        + "        total += atomic_load_explicit(\n"
        + "            &__btrc_string_shard_locks[i].count, memory_order_acquire);\n"
        + "    }\n"
        + "    return total;\n"
        + "}\n\n"
    )
    generated.write_text(emitted.replace(marker, observer + marker, 1))


def test_source_static_method_callback_keeps_owned_return_abi(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        #include <assert.h>
        class Factory {
            static string make() { return f"owned={1}"; }
        }
        int main() {
            {
                __fn_ptr<string> callback = Factory.make;
                string value = callback();
                assert(value != null);
            }
            assert((int)callable_test_live_strings() == 0);
            return 0;
        }
    """

    for index, (result, generated) in enumerate(compile_both(semantic_btrcc, tmp_path, source)):
        assert result.returncode == 0, result.stdout + result.stderr
        main = generated.read_text().split("int main(void) {", 1)[1]
        assert "__btrc_string_retain(value)" not in main
        _instrument_live_strings(generated)
        strict_build_and_run(generated, tmp_path / f"static-owned-{index}")


def test_bodyless_static_method_callback_keeps_borrowed_return_abi(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        #include <assert.h>
        abstract class Foreign {
            static abstract string make();
        }
        int main() {
            {
                __fn_ptr<string> callback = Foreign.make;
                string value = callback();
                assert(value != null);
            }
            assert((int)callable_test_live_strings() == 0);
            return 0;
        }
    """
    definition = 'char* Foreign_make(void) {\n    return (char*)"borrowed";\n}\n\n'

    for index, (result, generated) in enumerate(compile_both(semantic_btrcc, tmp_path, source)):
        assert result.returncode == 0, result.stdout + result.stderr
        emitted = generated.read_text()
        main = emitted.split("int main(void) {", 1)[1]
        assert main.count("__btrc_string_retain(") == 1
        assert emitted.count("Foreign_make(void) {") == 0
        _instrument_live_strings(generated, definition)
        strict_build_and_run(generated, tmp_path / f"static-borrowed-{index}")


def test_generic_callable_returns_preserve_borrowed_and_owned_abis(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = GENERIC_CALLABLE_RUNTIME.read_text()
    for index, (result, generated) in enumerate(compile_both(semantic_btrcc, tmp_path, source)):
        assert result.returncode == 0, result.stdout + result.stderr
        emitted = generated.read_text()
        generated.write_text(emitted + GENERIC_FOREIGN_DEFINITION)
        tracked_strict_matrix(
            (f"generic-callable-return-{index}", generated),
            tmp_path,
        )


@pytest.mark.parametrize(
    ("mutation", "diagnostic"),
    (
        (
            "if (choose) { callback = genericCallableSourceString; }",
            "ambiguous ownership ABI",
        ),
        (
            "while (choose) { callback = genericCallableSourceString; break; }",
            "ambiguous ownership ABI",
        ),
        (
            "do { if (choose) { callback = genericCallableSourceString; break; } } while (false);",
            "ambiguous ownership ABI",
        ),
        (
            "for (int index = 0; choose && index < 1; index++) { callback = genericCallableSourceString; }",
            "invariant across a repeated loop back-edge",
        ),
        (
            "for index in range(choose ? 1 : 0) { callback = genericCallableSourceString; }",
            "invariant across a repeated loop back-edge",
        ),
        (
            "switch (choose ? 1 : 0) { case 1: callback = genericCallableSourceString; break; default: break; }",
            "ambiguous ownership ABI",
        ),
        (
            "try { callback = genericCallableSourceString; } catch (string error) {}",
            "ambiguous ownership ABI",
        ),
    ),
    ids=("if", "while", "do-while-conditional", "c-for", "range", "switch", "try-catch"),
)
def test_generic_mixed_callback_flows_fail_closed(
    semantic_btrcc: Path,
    tmp_path: Path,
    mutation: str,
    diagnostic: str,
) -> None:
    source = f"""
        extern string genericCallableForeignString();
        string genericCallableSourceString() {{ return f"source={{17}}"; }}

        class GenericCallableFlow<T> {{
            public GenericCallableFlow() {{}}
            public string invoke(bool choose) {{
                __fn_ptr<string> callback = genericCallableForeignString;
                {mutation}
                return callback();
            }}
        }}

        int main() {{
            GenericCallableFlow<int> flow = new GenericCallableFlow<int>();
            string value = flow.invoke(false);
            return 0;
        }}
    """
    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert diagnostic in result.stdout + result.stderr


def test_generic_mixed_callback_ternary_fails_closed(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        extern string genericCallableForeignString();
        string genericCallableSourceString() { return f"source={17}"; }

        class GenericCallableFlow<T> {
            public GenericCallableFlow() {}
            public string invoke(bool choose) {
                __fn_ptr<string> callback = choose
                    ? genericCallableForeignString
                    : genericCallableSourceString;
                return callback();
            }
        }

        int main() {
            GenericCallableFlow<int> flow = new GenericCallableFlow<int>();
            string value = flow.invoke(false);
            return 0;
        }
    """
    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert "ambiguous ownership ABI" in result.stdout + result.stderr


def test_abstract_override_does_not_restore_inherited_implementation(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        class Base {
            static string make() { return f"base={1}"; }
        }
        abstract class Child extends Base {
            static abstract string make();
        }
        int main() {
            __fn_ptr<string> callback = Child.make;
            return callback == null ? 1 : 0;
        }
    """

    for result, generated in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode == 0, result.stdout + result.stderr
        emitted = generated.read_text()
        assert "char* Child_make(void);" in emitted
        assert "char* Child_make(void) {" not in emitted


@pytest.mark.parametrize(
    "body",
    (
        """
            try {
                callback = () => f"owned={1}";
                fail();
                callback = foreignString;
            } catch (string error) {
                string value = callback();
            }
        """,
        """
            switch (1) {
                case 1:
                    callback = () => f"owned={1}";
                case 2:
                    string value = callback();
                    break;
                default:
                    break;
            }
        """,
    ),
    ids=("throw-from-intermediate-state", "switch-fallthrough"),
)
def test_reached_callback_states_are_conservatively_joined(
    semantic_btrcc: Path,
    tmp_path: Path,
    body: str,
) -> None:
    source = f"""
        extern string foreignString();
        void fail() {{ throw "stop"; }}
        int main() {{
            __fn_ptr<string> callback = foreignString;
            {body}
            return 0;
        }}
    """

    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert "ambiguous ownership ABI" in result.stdout + result.stderr


def test_for_in_break_preserves_callback_mutation_provenance(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        extern string foreignString();
        string sourceString() { return f"source={1}"; }

        class Items {
            public Items() {}
            public int iterLen() { return 1; }
            public int iterGet(int index) { return index; }
        }

        int main() {
            __fn_ptr<string> callback = foreignString;
            Items items = new Items();
            bool choose = true;
            for value in items {
                if (choose) {
                    callback = sourceString;
                    break;
                }
                callback = foreignString;
            }
            string value = callback();
            return 0;
        }
    """

    for result, _ in compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode != 0
        assert "ambiguous ownership ABI" in result.stdout + result.stderr
