"""Transitive generic-instance discovery parity and runtime contracts."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.btrc.selfhost_snippet_harness import compile_source, strict_build_and_run

REPO = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).with_name("fixtures")


def _initializer_calls_symbol(emitted: str, marker: str, callee: str) -> bool:
    lines = emitted.splitlines()
    idx = next(i for i, line in enumerate(lines) if marker in line)
    if callee in lines[idx]:
        return True
    match = re.search(r"=\s*(__btrc_call_result(?:_handoff)?_\d+)\s*;", lines[idx])
    if match is None:
        return False
    temp = match.group(1)
    for line in reversed(lines[:idx]):
        assign = re.search(rf"\b{re.escape(temp)}\s*=\s*(.+)", line)
        if assign is None:
            continue
        rhs = assign.group(1)
        if callee in rhs:
            return True
        chained = re.match(r"\(?(__btrc_call_result(?:_handoff)?_\d+)\b", rhs.strip())
        if chained is not None:
            temp = chained.group(1)
    return False


def _compile_reference(tmp_path: Path, fixture: Path) -> tuple[subprocess.CompletedProcess[str], Path]:
    generated = tmp_path / f"python-{fixture.stem}.c"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(fixture),
            "--no-stdlib",
            "--no-cache",
            "-o",
            str(generated),
        ],
        cwd=REPO,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, generated


@pytest.mark.parametrize(
    "fixture_name, symbols",
    [
        (
            "GenericClosureOneLevel.btrc",
            ("btrc_Bag_int", "btrc_Node_int"),
        ),
        (
            "GenericClosureMultilevel.btrc",
            ("btrc_Outer_int", "btrc_Middle_int", "btrc_Leaf_int"),
        ),
        ("GenericClosureRecursive.btrc", ("btrc_Link_int",)),
        (
            "GenericClosureCycleRuntime.btrc",
            ("btrc_CycleLink_int",),
        ),
        (
            "GenericClosureConstructor.btrc",
            ("btrc_ConstructorSeed_int", "btrc_ConstructorLeaf_int"),
        ),
        (
            "GenericClosureField.btrc",
            ("btrc_FieldSeed_int", "btrc_FieldLeaf_int"),
        ),
        (
            "GenericClosureProperty.btrc",
            ("btrc_PropertySeed_int", "btrc_PropertyLeaf_int"),
        ),
        (
            "GenericClosureMethodBody.btrc",
            ("btrc_Factory_int", "btrc_Crate_int", "btrc_Crate_string"),
        ),
        (
            "CrossGenericConstructorRuntime.btrc",
            ("btrc_Maker_string", "btrc_Pair_string_int", "btrc_Empty_int"),
        ),
        (
            "GenericConstructorExpressionPositionsRuntime.btrc",
            ("btrc_Box_int", "btrc_Empty_int"),
        ),
        (
            "GenericCallTargetBindingRuntime.btrc",
            ("btrc_Sized_int", "btrc_Pair_Base_p1", "btrc_Factory_int"),
        ),
        (
            "GenericChainedMethodResultRuntime.btrc",
            ("btrc_Controller_Transport_p1",),
        ),
        (
            "GenericTypeParameterChainedReceiverRuntime.btrc",
            ("btrc_Runner_Endpoint_p1",),
        ),
        (
            "GenericTypedefConstructorRuntime.btrc",
            ("btrc_Box_int",),
        ),
    ],
)
def test_transitive_generic_instances_match_and_run_strictly(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
    symbols: tuple[str, ...],
) -> None:
    fixture = FIXTURES / fixture_name
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, fixture.read_text())
    assert selfhost.returncode == 0, selfhost.stderr

    reference, reference_source = _compile_reference(tmp_path, fixture)
    assert reference.returncode == 0, reference.stderr

    for symbol in symbols:
        struct = f"struct {symbol} {{"
        assert selfhost.stdout.count(struct) == 1
        assert reference_source.read_text().count(struct) == 1

    if fixture_name == "GenericCallTargetBindingRuntime.btrc":
        emitted = selfhost_source.read_text()
        assert _initializer_calls_symbol(emitted, "directBareSize =", "btrc_Sized_int_new(")
        assert _initializer_calls_symbol(emitted, "directBarePair =", "btrc_Pair_Base_p1_new(")
        assert "__btrc_arc_retain(directBareSize)" not in emitted
        assert "__btrc_arc_retain(directBarePair)" not in emitted

    if fixture_name == "GenericChainedMethodResultRuntime.btrc":
        for emitted in (selfhost_source.read_text(), reference_source.read_text()):
            assert "ConfigureOutcome_succeeded(" in emitted
            assert ".succeeded()" not in emitted
            assert "__btrc_arc_release" in emitted

    if fixture_name == "GenericTypeParameterChainedReceiverRuntime.btrc":
        # A call on a type-parameter local or parameter has no analyzed type, so
        # the chained receiver's method comes from the inner call's target. The
        # fixture's live-object count proves each owned receiver is released.
        for emitted in (selfhost_source.read_text(), reference_source.read_text()):
            assert "Outcome_value(" in emitted
            assert "Outcome_advance(" in emitted
            assert "Outcome_document(" in emitted
            assert ".value()" not in emitted
            assert "__btrc_arc_release" in emitted

    if fixture_name == "GenericTypedefConstructorRuntime.btrc":
        for emitted in (selfhost_source.read_text(), reference_source.read_text()):
            constructor_line = next(line for line in emitted.splitlines() if "BoxAlias box =" in line)
            assert _initializer_calls_symbol(emitted, "BoxAlias box =", "btrc_Box_int_new(")
            assert "BoxAlias(" not in constructor_line

    strict_build_and_run(selfhost_source, tmp_path / f"selfhost-{fixture.stem}")
    strict_build_and_run(reference_source, tmp_path / f"python-{fixture.stem}")


def test_typedef_constructor_validates_the_specialized_signature(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    fixture = FIXTURES / "GenericTypedefConstructorInvalid.btrc"
    selfhost, _selfhost_source = compile_source(semantic_btrcc, tmp_path, fixture.read_text())
    reference, _reference_source = _compile_reference(tmp_path, fixture)

    assert selfhost.returncode != 0
    assert reference.returncode != 0
    for diagnostic in (selfhost.stderr, reference.stderr):
        assert "expects 'int' but got 'string'" in diagnostic


@pytest.mark.parametrize(
    "fixture_name, diagnostic",
    [
        (
            "GenericInheritanceParentUnsupported.btrc",
            "Parent class 'GenericInheritanceBase' expects 1 generic argument(s), got 0",
        ),
        (
            "GenericStaticMethodCallUnsupported.btrc",
            "Generic class 'Factory' requires type arguments to access static member 'make'",
        ),
        (
            "GenericStaticMethodValueUnsupported.btrc",
            "Generic class 'Factory' requires type arguments to access static member 'make'",
        ),
        (
            "GenericSpawnUnsupported.btrc",
            "Non-lambda spawn requires __fn_ptr<void*, void*>; use a lambda adapter for other signatures",
        ),
    ],
)
def test_unsupported_generic_storage_and_inheritance_fail_with_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
    diagnostic: str,
) -> None:
    fixture = FIXTURES / fixture_name
    selfhost, _generated = compile_source(semantic_btrcc, tmp_path, fixture.read_text())
    reference, _reference_source = _compile_reference(tmp_path, fixture)

    assert selfhost.returncode != 0
    assert reference.returncode != 0
    assert diagnostic in selfhost.stderr
    assert diagnostic in reference.stderr


@pytest.mark.parametrize(
    "fixture_name, expected_exit",
    [
        ("GenericInheritanceChildUnsupported.btrc", 0),
        ("GenericStaticFieldUnsupported.btrc", 0),
        ("StaticPropertyUnsupported.btrc", 0),
        ("GenericLambdaUnsupported.btrc", 2),
    ],
)
def test_supported_generic_storage_inheritance_and_lambda_fixtures_run_with_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
    expected_exit: int,
) -> None:
    fixture = FIXTURES / fixture_name
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, fixture.read_text())
    reference, reference_source = _compile_reference(tmp_path, fixture)

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    assert selfhost_source.read_text() == reference_source.read_text()
    for tag, generated in (("selfhost", selfhost_source), ("python", reference_source)):
        binary = tmp_path / f"{fixture.stem}-{tag}"
        if expected_exit == 0:
            strict_build_and_run(generated, binary)
        else:
            from tests.unit.btrc.selfhost_snippet_harness import CC, run_in_repo

            build = run_in_repo(
                [
                    *CC,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(generated),
                    "-o",
                    str(binary),
                    "-lm",
                    "-lpthread",
                ],
                timeout=60,
            )
            assert build.returncode == 0, build.stderr
            run = run_in_repo([str(binary)], timeout=30)
            assert run.returncode == expected_exit, run.stderr


def test_generic_method_tuple_and_complex_callee_run_with_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    fixture = FIXTURES / "GenericMethodTupleRuntime.btrc"
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, fixture.read_text())
    reference, reference_source = _compile_reference(tmp_path, fixture)

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    strict_build_and_run(selfhost_source, tmp_path / "selfhost-generic-tuple")
    strict_build_and_run(reference_source, tmp_path / "python-generic-tuple")


def test_ordinary_static_calls_from_generic_methods_bind_without_receiver(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    fixture = FIXTURES / "GenericOrdinaryStaticCallRuntime.btrc"
    selfhost, selfhost_source = compile_source(
        semantic_btrcc,
        tmp_path,
        fixture.read_text(),
    )
    reference, reference_source = _compile_reference(tmp_path, fixture)

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    for generated in (selfhost_source, reference_source):
        emitted = generated.read_text()
        assert "Tools_add(1, 4)" in emitted
        assert emitted.count("__btrc_default_Tools_add_2(") >= 2
        assert "Tools_add(Tools" not in emitted
    strict_build_and_run(selfhost_source, tmp_path / "selfhost-generic-static")
    strict_build_and_run(reference_source, tmp_path / "python-generic-static")


def test_generic_method_return_infers_from_inline_lambda_with_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    fixture = FIXTURES / "GenericMethodInlineLambdaRuntime.btrc"
    selfhost, selfhost_source = compile_source(
        semantic_btrcc,
        tmp_path,
        fixture.read_text(),
    )
    reference, reference_source = _compile_reference(tmp_path, fixture)

    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    strict_build_and_run(
        selfhost_source,
        tmp_path / "selfhost-generic-inline-lambda",
    )
    strict_build_and_run(
        reference_source,
        tmp_path / "python-generic-inline-lambda",
    )
