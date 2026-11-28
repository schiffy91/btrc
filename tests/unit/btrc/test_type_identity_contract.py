"""Canonical recursive type identity in the self-hosted syntax and GPU catalogs."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS, host_c_compiler
from tests.unit.btrc.selfhost_snippet_harness import (
    CC,
    REPO,
    compile_reference_source,
    run_in_repo,
    strict_build_and_run,
)

SELFHOST = REPO / "src" / "compiler" / "btrc"

pytestmark = pytest.mark.skipif(
    host_c_compiler() is None,
    reason="needs a C compiler",
)


def test_gpu_catalog_types_compare_by_value(reference_driver) -> None:
    probe = reference_driver(Path(__file__).with_name("fixtures") / "GpuCatalogValues.btrc")
    result = run_in_repo([str(probe)], timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PASS: GPU catalog equality"


def _struct_body(source: str, name: str) -> str:
    start = source.index(f"struct {name} {{")
    return source[start : source.index("};", start)]


def _build_driver(source: Path, output: Path, cache: Path) -> Path:
    generated = output.with_suffix(".c")
    transpile = run_in_repo(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "-o",
            str(generated),
        ],
        env={**os.environ, "BTRC_CACHE_DIR": str(cache)},
        timeout=300,
    )
    assert transpile.returncode == 0 and generated.exists(), transpile.stderr
    compile_result = run_in_repo(
        [
            *CC,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(generated),
            "-o",
            str(output),
            "-lm",
            "-lpthread",
        ],
        timeout=300,
    )
    assert compile_result.returncode == 0 and output.exists(), compile_result.stderr
    return output


@pytest.fixture(scope="module")
def identity_driver(selfhost_driver) -> Path:
    """Built once per revision through the shared driver cache."""

    return selfhost_driver(REPO / "tests/unit/btrc/fixtures/TypeIdentityDriver.btrc")


@pytest.fixture(scope="module")
def selfhost_compiler(immutable_btrcc: Path) -> Path:
    """The production self-host driver the whole suite already shares."""

    return immutable_btrcc


def test_identity_contract_has_one_shared_implementation() -> None:
    identity = (SELFHOST / "syntax/Identity.btrc").read_text()
    composition = (SELFHOST / "syntax/Types.btrc").read_text()
    analyzer_stage = (SELFHOST / "analyzer/Stage.btrc").read_text()
    generics = (SELFHOST / "analyzer/Generics.btrc").read_text()
    semantic_types = (SELFHOST / "analyzer/Types.btrc").read_text()
    c_types = (SELFHOST / "ir/lowering/Types.btrc").read_text()
    lowering = "\n".join(path.read_text() for path in (SELFHOST / "ir/lowering").rglob("*.btrc"))

    assert "import ../syntax/Identity.btrc;" in analyzer_stage
    assert "import ../syntax/Types.btrc;" in analyzer_stage
    assert "import ../syntax/Identity.btrc;" in generics
    assert "import ../../syntax/Identity.btrc;" in c_types
    assert "TypeIdentity.mangleGenericType(" in lowering
    assert "mangleGenericType(" not in lowering.replace(
        "TypeIdentity.mangleGenericType(",
        "",
    )
    assert "string mangleTypeName(" not in lowering
    assert "class TypeIdentity {" in identity
    assert "class TypeComposition {" in composition
    for identity_contract in (
        "class string shapeKey(",
        "class string genericInstanceKey(",
        "class bool referencesNames(",
        'return "ZQt" + TypeIdentity.encode(typeExpr);',
        'return "btrc_ZQg" + TypeIdentity.encodeNameAndTypes(base, args);',
        'return "btrc_ZQm" + payload;',
        'return "__btrc_fn_ZQf" + TypeIdentity.encodeTypes(args);',
        "class int qualifierBits(",
    ):
        assert identity_contract in identity
    for composition_contract in (
        "class bool resolvedReferenceShape(",
        "class int appliedSubstitutionPointerDepth(",
        "class int substitutionPointerDepth(",
        "class Node compose(",
        "class bool isSemanticScalarString(",
    ):
        assert composition_contract in composition
    pointer = identity.index('component = component + "_p"')
    nullable = identity.index('component = component + "_n"')
    array = identity.index('component = component + "_a"')
    assert pointer < nullable < array
    assert "TypeIdentity.genericInstanceKey(base, t.genericArgs())" in generics
    assert "TypeIdentity.methodInstanceKey(" in generics
    assert "TypeIdentity.referencesNames(t, unresolved)" in generics
    assert "isConcreteType" not in generics + semantic_types
    assert "nested array composition for type parameter" in semantic_types
    assert "genericSubstitutionReferenceShape" in semantic_types
    assert "return TypeComposition.compose(" in semantic_types


def test_identity_atoms_run_under_strict_c11(identity_driver) -> None:
    result = run_in_repo([str(identity_driver)], timeout=30)

    assert result.returncode == 0
    assert result.stdout == "PASS: type_identity_driver\n"
    assert result.stderr == ""


INVALID_SPECIALIZATIONS = [
    (
        """
        class Box<T> { public T value; }
        int main() { Box<const int> invalid; return 0; }
        """,
        "cannot be const-qualified",
    ),
    (
        """
        class Box<T> { public T value; }
        int main() { Box<static int> invalid; return 0; }
        """,
        "cannot be static-qualified",
    ),
    (
        """
        class Box<T> { public T value; }
        int main() { Box<extern int> invalid; return 0; }
        """,
        "cannot be extern-qualified",
    ),
    (
        """
        class Box<T> { public T value; }
        int main() { Box<volatile int> invalid; return 0; }
        """,
        "cannot be volatile-qualified",
    ),
    (
        """
        class Buffer<T> { public T[] data; }
        int main() { Buffer<int[]> invalid; return 0; }
        """,
        "nested array composition",
    ),
    (
        """
        class Box<T> { public T value; }
        class Envelope<T> { public Box<const T> value; }
        int main() { Envelope<int> invalid; return 0; }
        """,
        "cannot be const-qualified",
    ),
    (
        """
        class Box<T> { public T value; }
        class Envelope<T> { public T value; }
        int main() {
            Envelope<Tuple<Box<const int>, int>> invalid;
            return 0;
        }
        """,
        "cannot be const-qualified",
    ),
    (
        """
        class Picker {
            public U identity<U>(U value) { return value; }
        }
        int main() {
            Picker picker = Picker();
            const int value = 7;
            picker.identity(value);
            return 0;
        }
        """,
        "cannot be const-qualified",
    ),
]


@pytest.mark.parametrize("source, expected", INVALID_SPECIALIZATIONS)
def test_writable_specializations_fail_closed(
    selfhost_compiler,
    tmp_path: Path,
    source: str,
    expected: str,
) -> None:
    program = tmp_path / "invalid_identity.btrc"
    program.write_text(source)
    result = run_in_repo(
        [str(selfhost_compiler), "--no-stdlib", "--no-dce", str(program)],
        timeout=30,
    )

    assert result.returncode == 1
    assert result.stdout == ""
    assert expected in result.stderr.lower()


def test_structural_qualified_types_remain_allowed(
    selfhost_compiler,
    tmp_path: Path,
) -> None:
    program = tmp_path / "structural_identity.btrc"
    program.write_text("""
        class Holder<T> { public T value; }
        void consume(__fn_ptr<void, const int> callback,
                     Tuple<const int, int> values) {}
        int main() {
            Holder<__fn_ptr<void, const int>> holder;
            return holder == null ? 0 : 1;
        }
    """)
    result = run_in_repo(
        [str(selfhost_compiler), "--no-stdlib", "--no-dce", str(program)],
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert "__btrc_fn_ZQf" in result.stdout
    assert "btrc_ZQg" in result.stdout


def test_declared_one_letter_class_does_not_capture_template_parameter(
    selfhost_compiler,
) -> None:
    program = REPO / "tests/unit/btrc/fixtures/TypeIdentityDeclaredT.btrc"
    result = run_in_repo(
        [str(selfhost_compiler), "--no-stdlib", str(program)],
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert "btrc_Inner_int" in result.stdout
    assert "btrc_Inner_T" not in result.stdout


def test_nullable_generic_substitution_has_dual_runtime_parity(
    selfhost_compiler,
    tmp_path: Path,
) -> None:
    program = REPO / "tests/unit/btrc/fixtures/NullableGenericSubstitutionRuntime.btrc"
    source = program.read_text()
    selfhost = run_in_repo(
        [str(selfhost_compiler), "--no-stdlib", str(program)],
        timeout=30,
    )
    reference, reference_source = compile_reference_source(tmp_path, source)

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    selfhost_source = tmp_path / "selfhost-nullable-substitution.c"
    selfhost_source.write_text(selfhost.stdout)
    for generated in (selfhost_source, reference_source):
        emitted = generated.read_text()
        assert "struct btrc_Maybe_Item_p1" in emitted
        assert "Item* stored;" in emitted
        assert "char* stored;" in emitted
        assert "int* stored;" in emitted
        assert ".destroy = Alias_destroy" not in emitted
        assert ".destroy = AliasChain_destroy" not in emitted
        for alias in ("Alias", "AliasChain", "TextAlias", "RawPointer", "NullableInt", "IntArray"):
            body = _struct_body(emitted, f"btrc_Empty_{alias}")
            assert f"{alias} stored;" in body
            assert f"{alias}* stored;" not in body
    strict_build_and_run(
        selfhost_source,
        tmp_path / "selfhost-nullable-substitution",
    )
    strict_build_and_run(
        reference_source,
        tmp_path / "reference-nullable-substitution",
    )


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_nullable_generic_parameter_accepts_unlifted_value_on_both_frontends(
    selfhost_compiler: Path,
    tmp_path: Path,
) -> None:
    program = REPO / "tests/unit/btrc/fixtures/NullableGenericPromotion.btrc"
    source = program.read_text()
    selfhost = run_in_repo([str(selfhost_compiler), "--no-stdlib", str(program)], timeout=30)
    reference, reference_source = compile_reference_source(tmp_path, source)

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    generated = {
        "reference": reference_source,
        "selfhost": tmp_path / "NullableGenericPromotion.selfhost.c",
    }
    generated["selfhost"].write_text(selfhost.stdout)
    for emitted in generated.values():
        anchor = _struct_body(emitted.read_text(), "btrc_PromotionAnchor_PromotionCursor_p1")
        assert "PromotionCursor* _cursor;" in anchor
        assert "PromotionCursor** _cursor;" not in anchor
    for frontend, emitted in generated.items():
        for compiler in HOST_C_COMPILERS:
            executable = tmp_path / f"NullableGenericPromotion-{frontend}-{Path(compiler).name}"
            built = run_in_repo(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(emitted),
                    "-o",
                    str(executable),
                    "-lm",
                    "-lpthread",
                ],
                timeout=60,
            )
            assert built.returncode == 0, built.stderr
            ran = run_in_repo([str(executable)], timeout=30)
            assert ran.returncode == 0, ran.stderr
            assert ran.stdout == "PASS NullableGenericPromotion\n"
            assert ran.stderr == ""
