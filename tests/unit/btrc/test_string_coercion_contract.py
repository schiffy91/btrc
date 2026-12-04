"""Executable ownership contracts for target-directed class-to-string coercion."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.btrc.allocation_tracking_harness import tracked_strict_matrix
from tests.unit.btrc.selfhost_snippet_harness import REPO, compile_reference_source, compile_source
from tests.unit.btrc.string_coercion_harness import (
    assert_tracked_strict_pair,
)

pytestmark = pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a C11 compiler")

FIXTURES = Path(__file__).with_name("fixtures")
RUNTIME_CASES = (
    ("StringCoercionStorageRuntime.btrc", False, None),
    ("StringCoercionVirtualAssignmentRuntime.btrc", False, None),
    ("StringCoercionCallsRuntime.btrc", False, "1015\n2015\n"),
    ("StringCoercionCollectionsRuntime.btrc", True, None),
    ("StringCoercionExceptionRuntime.btrc", True, None),
)


@pytest.mark.parametrize(
    ("fixture_name", "include_stdlib", "expected_stdout"),
    RUNTIME_CASES,
)
def test_target_string_coercion_is_exactly_owned_across_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
    fixture_name: str,
    include_stdlib: bool,
    expected_stdout: str | None,
) -> None:
    fixture = FIXTURES / fixture_name
    if fixture_name == "StringCoercionStorageRuntime.btrc":
        # exerciseNullableTarget explicitly tests runtime null-coercion of a nullable class to string.
        source = fixture.read_text()
        selfhost_src = tmp_path / "program.btrc"
        selfhost_c = tmp_path / "program.c"
        selfhost_src.write_text(source)
        selfhost = subprocess.run(
            [str(semantic_btrcc), "--no-stdlib", "--warn-nullable", str(selfhost_src)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert selfhost.returncode == 0, selfhost.stderr
        selfhost_c.write_text(selfhost.stdout)

        ref_src = tmp_path / f"{fixture.stem}.btrc"
        ref_c = tmp_path / f"{fixture.stem}.reference.c"
        ref_src.write_text(source)
        reference = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                str(ref_src),
                "--no-stdlib",
                "--no-cache",
                "--warn-nullable",
                "-o",
                str(ref_c),
            ],
            cwd=REPO,
            env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache")},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert reference.returncode == 0, reference.stderr
        for artifact in (("selfhost", selfhost_c), ("reference", ref_c)):
            tracked_strict_matrix(artifact, tmp_path, expected_stdout=expected_stdout)
        return

    assert_tracked_strict_pair(
        semantic_btrcc,
        tmp_path,
        fixture,
        include_stdlib=include_stdlib,
        expected_stdout=expected_stdout,
        fatal_error="return cleanup" if fixture_name == "StringCoercionExceptionRuntime.btrc" else None,
    )


@pytest.mark.parametrize(
    "source",
    (
        pytest.param(
            """
            class Label {
                public Label() {}
                public string toString() { return "global"; }
            }
            string globalLabel = new Label();
            int main() { return 0; }
            """,
            id="global",
        ),
        pytest.param(
            """
            class Label {
                public Label() {}
                public string toString() { return "static"; }
            }
            class Globals { class string label = new Label(); }
            int main() { return 0; }
            """,
            id="class-static",
        ),
    ),
)
def test_runtime_string_conversion_is_rejected_in_static_storage(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
) -> None:
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    for result in (selfhost, reference):
        assert result.returncode != 0
        assert "initializer" in result.stderr.lower()
        assert "constant" in result.stderr.lower()


@pytest.mark.parametrize(
    ("source", "diagnostic"),
    (
        pytest.param(
            """
            class Label {
                public Label() {}
                public string toString() { return "source pointer"; }
            }
            int main() {
                Label** pointer = null;
                string text = pointer;
                return 0;
            }
            """,
            "Cannot assign",
            id="raw-class-pointer-source",
        ),
        pytest.param(
            """
            class Label {
                public Label() {}
                public string toString() { return "target pointer"; }
            }
            int main() {
                string* text = new Label();
                return 0;
            }
            """,
            "Cannot assign",
            id="raw-string-pointer-target",
        ),
        pytest.param(
            """
            class Label {
                public Label() {}
                public string toString() { return "array"; }
            }
            int main() {
                Label values[1];
                string text = values;
                return 0;
            }
            """,
            "Cannot assign",
            id="class-array",
        ),
    ),
)
def test_pointer_and_array_shapes_do_not_inherit_scalar_string_conversion(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    diagnostic: str,
) -> None:
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    for result in (selfhost, reference):
        assert result.returncode != 0
        assert diagnostic in result.stderr


def test_converted_value_cannot_rebind_borrowed_string_parameter(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        class Label {
            public Label() {}
            public string toString() { return "borrowed"; }
        }
        void invalid(string borrowed, Label replacement) {
            borrowed = replacement;
        }
        int main() { return 0; }
    """
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    for result in (selfhost, reference):
        assert result.returncode != 0
        assert "Borrowed managed bindings cannot be rebound" in result.stderr


def test_converted_value_cannot_hide_in_shallow_array_field(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        class Label {
            public Label() {}
            public string toString() { return "array"; }
        }
        int main() {
            string values[1] = [new Label()];
            return 0;
        }
    """
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    for result in (selfhost, reference):
        diagnostic = result.stderr.lower()
        assert result.returncode != 0
        assert "class-to-string" in diagnostic
        assert "shallow" in diagnostic
