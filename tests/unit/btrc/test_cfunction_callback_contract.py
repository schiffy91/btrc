"""Exact noncapturing CFunction ABI parity across both compilers."""

import re
from pathlib import Path

import pytest

from tests.unit.btrc.runtime_ownership_harness import require_sanitizers, sanitized_build_and_run
from tests.unit.btrc.selfhost_snippet_harness import compile_reference_source, compile_source, strict_build_and_run

_RECURSIVE_CONST_ALIAS_SOURCE = (
    Path(__file__).resolve().parents[2] / "corpus" / "basics" / "CfunctionRecursiveConstAlias.btrc"
)


def _compile_pair(semantic_btrcc: Path, tmp_path: Path, source: str):
    selfhost, selfhost_c = compile_source(semantic_btrcc, tmp_path, source)
    reference, reference_c = compile_reference_source(tmp_path, source)
    return (selfhost, selfhost_c), (reference, reference_c)


def test_recursive_const_callback_aliases_preserve_declaration_layers_through_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = _RECURSIVE_CONST_ALIAS_SOURCE.read_text()
    (selfhost, selfhost_c), (reference, reference_c) = _compile_pair(
        semantic_btrcc,
        tmp_path,
        source,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr

    callback = (
        "typedef void (*__btrc_fn_void_InputChannels_int_OutputChannels_int)(InputChannels, int, OutputChannels, int);"
    )
    aliases = (
        "typedef const float* InputChannel;",
        "typedef const InputChannel* InputChannels;",
        "typedef float* OutputChannel;",
        "typedef const OutputChannel* OutputChannels;",
    )
    callback_alias = "typedef __btrc_fn_void_InputChannels_int_OutputChannels_int Process;"
    for generated in (selfhost_c.read_text(), reference_c.read_text()):
        alias_positions = [generated.index(alias) for alias in aliases]
        callback_position = generated.index(callback)
        assert alias_positions == sorted(alias_positions)
        assert alias_positions[-1] < callback_position
        assert callback_position < generated.index(callback_alias)
        assert generated.count("(*__btrc_fn_void_InputChannels_int_OutputChannels_int)") == 1
        assert re.search(r"void\* __btrc_(?:call_)?operand_\d+;", generated)
        assert re.search(r"OutputChannels __btrc_(?:call_)?operand_\d+;", generated)
        assert "const float**" not in generated

    strict_build_and_run(selfhost_c, tmp_path / "selfhost-recursive-const-alias")
    strict_build_and_run(reference_c, tmp_path / "reference-recursive-const-alias")


def test_ordered_call_storage_does_not_retain_alias_across_class_upcast(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = r"""
        #include <assert.h>

        int markerCalls = 0;

        int marker() {
            markerCalls++;
            return markerCalls;
        }

        class Base {
            public Base() {}
        }

        class Child extends Base {
            public Child() {}
        }

        typedef Child ChildAlias;

        void accept(int order, Base value) {
            assert(order == 1);
            assert(value != null);
        }

        int main() {
            {
                ChildAlias value = new Child();
                accept(marker(), value);
                assert(markerCalls == 1);
            }
            return 0;
        }
    """
    (selfhost, selfhost_c), (reference, reference_c) = _compile_pair(
        semantic_btrcc,
        tmp_path,
        source,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr

    selfhost_generated = selfhost_c.read_text()
    reference_generated = reference_c.read_text()
    assert re.search(r"Base\* __btrc_call_operand_\d+;", selfhost_generated)
    assert re.search(r"Base\* __btrc_call_operand_\d+;", reference_generated)
    for generated in (selfhost_generated, reference_generated):
        assert not re.search(r"ChildAlias __btrc_(?:call_)?operand_\d+;", generated)

    strict_build_and_run(selfhost_c, tmp_path / "selfhost-ordered-upcast")
    strict_build_and_run(reference_c, tmp_path / "reference-ordered-upcast")


def test_cfunction_qsort_bsearch_compiles_and_runs_through_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        #include <assert.h>
        #include <stdlib.h>

        int compare(const void* left, const void* right) {
            int a = *(const int*)left;
            int b = *(const int*)right;
            return a < b ? -1 : (a > b ? 1 : 0);
        }

        int main() {
            int values[4] = {4, 2, 1, 3};
            CFunction<int, const void*, const void*> callback = compare;
            qsort(values, 4, sizeof(int), callback);
            int key = 3;
            int* found = (int*)bsearch(
                &key, values, 4, sizeof(int), callback);
            assert(found != null);
            assert(*found == 3);
            return 0;
        }
    """
    (selfhost, selfhost_c), (reference, reference_c) = _compile_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    strict_build_and_run(selfhost_c, tmp_path / "selfhost-cfunction")
    strict_build_and_run(reference_c, tmp_path / "reference-cfunction")


@pytest.mark.parametrize(
    "declaration",
    (
        "int compare(const void* value) { return 0; }",
        "void compare(const void* left, const void* right) {}",
        "int compare(void* left, void* right) { return 0; }",
    ),
)
def test_qsort_rejects_wrong_callback_shape_through_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
    declaration: str,
) -> None:
    source = f"""
        #include <stdlib.h>
        {declaration}
        int main() {{
            int values[2] = {{2, 1}};
            qsort(values, 2, sizeof(int), compare);
            return 0;
        }}
    """
    (selfhost, _), (reference, _) = _compile_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode != 0
    assert reference.returncode != 0
    assert "Argument 4" in selfhost.stderr
    assert "Argument 4" in reference.stderr
    assert "CFunction<int, const void*, const void*>" in selfhost.stderr
    assert "CFunction<int, const void*, const void*>" in reference.stderr


def test_qsort_rejects_capturing_lambda_through_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        #include <stdlib.h>
        int main() {
            int values[2] = {2, 1};
            int direction = 1;
            qsort(values, 2, sizeof(int),
                (const void* left, const void* right) => direction);
            return 0;
        }
    """
    (selfhost, _), (reference, _) = _compile_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode != 0
    assert reference.returncode != 0
    assert "environment" in (selfhost.stdout + selfhost.stderr).lower()
    assert "capturing lambda" in reference.stderr.lower()


def test_exact_qsort_declaration_accepts_only_cfunction_shape(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    good = """
        extern void qsort(void* base, size_t count, size_t size,
            CFunction<int, const void*, const void*> compare);
        int main() { return 0; }
    """
    bad = good.replace("const void*, const void*", "void*, void*")
    (selfhost_good, _), (reference_good, _) = _compile_pair(semantic_btrcc, tmp_path, good)
    assert selfhost_good.returncode == 0, selfhost_good.stderr
    assert reference_good.returncode == 0, reference_good.stderr

    (selfhost_bad, _), (reference_bad, _) = _compile_pair(semantic_btrcc, tmp_path, bad)
    assert selfhost_bad.returncode != 0
    assert reference_bad.returncode != 0
    assert "does not match compiler-owned C ABI" in selfhost_bad.stderr
    assert "does not match compiler-owned C ABI" in reference_bad.stderr


@pytest.mark.parametrize("payload", ["Item", "ItemAlias"])
@pytest.mark.parametrize(
    ("declaration", "binding", "invocation"),
    [
        pytest.param("", "CFunction<void, PAYLOAD> handler = receive;", "handler(item);", id="local"),
        pytest.param(
            "typedef CFunction<void, PAYLOAD> Handler;", "Handler handler = receive;", "handler(item);", id="typedef"
        ),
        pytest.param(
            "struct Dispatch { CFunction<void, PAYLOAD> handler; };",
            "Dispatch dispatch = {receive};",
            "dispatch.handler(item);",
            id="record",
        ),
        pytest.param(
            "struct Slot { CFunction<void, PAYLOAD> handler; }; struct Dispatch { Slot slot; };",
            "Dispatch dispatch = {{receive}};",
            "dispatch.slot.handler(item);",
            id="nested-record",
        ),
    ],
)
def test_class_callback_identity_matches_across_declaration_owners(
    semantic_btrcc: Path,
    tmp_path: Path,
    payload: str,
    declaration: str,
    binding: str,
    invocation: str,
) -> None:
    source = (
        """
        #include <assert.h>
        class Item {
            public int value;
            public Item(int value) { self.value = value; }
        }
        typedef Item ItemAlias;
        DECLARATION
        int seen = 0;
        void receive(Item item) { seen = item.value; }
        int main() {
            BINDING
            Item item = new Item(7);
            INVOCATION
            assert(seen == 7);
            return 0;
        }
    """.replace("DECLARATION", declaration)
        .replace("BINDING", binding)
        .replace("INVOCATION", invocation)
    )
    source = source.replace("PAYLOAD", payload)
    sanitizer = require_sanitizers(tmp_path)
    (selfhost, selfhost_c), (reference, reference_c) = _compile_pair(semantic_btrcc, tmp_path, source)
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    for frontend, generated in (("selfhost", selfhost_c), ("reference", reference_c)):
        strict_build_and_run(generated, tmp_path / (frontend + "-strict"), optimization="-O2")
        sanitized_build_and_run(generated, tmp_path / (frontend + "-sanitized"), sanitizer)
    assert selfhost_c.read_text() == reference_c.read_text()
