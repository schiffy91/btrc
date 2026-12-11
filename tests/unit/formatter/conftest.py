"""The formatter suite runs against both implementations.

``src/devex/formatter`` is the Python reference and ``src/devex/format`` the
compiled program that ``btrc-format`` is. A test module that asks for the
`formatter_implementation` fixture has each of its tests run twice: once
as written, and once with the reference's `BtrcFormatter`, `FormatError`
and `main` replaced in the module by the compiled binary's. A test that
reaches into the reference (`REFERENCE_ONLY`) runs against it alone.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from tests.unit.formatter.compiled import (
    CompiledBtrcFormatter,
    CompiledFormatError,
    CompiledFormatterBuild,
    compiled_main,
)

REFERENCE = "reference"
COMPILED = "compiled"

# What only the reference has: its argparse parser, its `python -m` entry point, and the engine members
# the language server calls in process. A test whose source names one runs against the reference alone.
REFERENCE_ONLY = ("build_parser(", "src.devex.formatter.cli", "._validated_tokens(", ".format_lines(", ".changed_runs(")


@pytest.fixture(scope="session")
def compiled_formatter(immutable_btrcc: Path) -> Path:
    """The compiled ``btrc-format`` of this tree, built once and shared."""

    return CompiledFormatterBuild().binary(immutable_btrcc)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "formatter_implementation" not in metafunc.fixturenames:
        return
    source = inspect.getsource(metafunc.function)
    implementations = [REFERENCE] if any(member in source for member in REFERENCE_ONLY) else [REFERENCE, COMPILED]
    metafunc.parametrize("formatter_implementation", implementations, indirect=True)


@pytest.fixture
def formatter_implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Which implementation the test's module names resolve to."""

    if request.param == COMPILED:
        monkeypatch.setattr(CompiledBtrcFormatter, "binary", request.getfixturevalue("compiled_formatter"))
        for name, replacement in (
            ("BtrcFormatter", CompiledBtrcFormatter),
            ("FormatError", CompiledFormatError),
            ("main", compiled_main),
        ):
            if hasattr(request.module, name):
                monkeypatch.setattr(request.module, name, replacement)
    return request.param
