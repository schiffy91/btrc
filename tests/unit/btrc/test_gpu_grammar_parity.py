"""Both parsers read the `@gpu` stage grammar alike (docs/design/gpu-native.md, sections 2.1, 2.2 and 2.12).

The programs and refusals are the reference parser's own tables in
`tests/unit/python/test_gpu_grammar.py`. The self-hosted parser must print the
same canonical AST for every program, and the same message at the same line
and column for every refusal.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import ParseError, Parser
from tests.harness.toolchains import host_c_compiler
from tests.unit.btrc.diagnostic_harness import rendered_at_file
from tests.unit.btrc.parser_driver_harness import REPO
from tests.unit.btrc.parser_driver_harness import selfhost_drivers as selfhost_drivers
from tests.unit.python.test_gpu_grammar import DIRECTIVE_REFUSALS, PROGRAMS, REFUSALS, RELATED_REFUSALS

pytestmark = pytest.mark.skipif(
    host_c_compiler() is None,
    reason="needs a C compiler",
)

PARSE_REFUSALS = REFUSALS + RELATED_REFUSALS


def _run(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=REPO,
        capture_output=True,
        text=True,
        **kwargs,
    )


def _reference_refusal(source: str) -> str:
    """The reference parser's error, as "<message> at <line>:<col>"."""
    with pytest.raises(ParseError) as caught:
        Parser(Lexer(source).tokenize()).parse()
    return str(caught.value)


@pytest.mark.parametrize("name", PROGRAMS)
def test_canonical_ast_matches_reference(selfhost_drivers: dict[str, Path], tmp_path: Path, name: str) -> None:
    program = tmp_path / "GpuGrammar.btrc"
    program.write_text(PROGRAMS[name])

    parsed = _run([str(selfhost_drivers["parser"]), str(program)], timeout=15)
    reference = _run([sys.executable, "-m", "src.compiler.codegen.main", "dump-ast", str(program)], timeout=15)

    assert parsed.returncode == 0, parsed.stderr
    assert reference.returncode == 0, reference.stderr
    assert parsed.stderr == "" and reference.stderr == ""
    assert parsed.stdout == reference.stdout


def test_canonical_ast_carries_every_new_field(selfhost_drivers: dict[str, Path], tmp_path: Path) -> None:
    """The dump the two parsers agree on names the stage, the marks and the integer argument."""
    program = tmp_path / "GpuGrammar.btrc"
    program.write_text(
        "struct Corner { @position Float4 position; @flat int index; }\n"
        "@gpu(compute, workgroup = [8, 4])\n"
        "void fill(WorkgroupPosition at, SharedMemory<float, 0x40> scratch) {}\n"
        "@gpu(vertex) Corner place(@vertex_input Corner vertex, @vertex_input(instance) Corner each) { return vertex; }\n"
        "@gpu(pixel) Float4 shade(Corner corner) { return corner.position; }\n"
        "@gpu(stage) Float4 tint(PixelCoordinate pixel, Float4 color) { return color; }\n"
        "void plain() {}\n"
    )

    parsed = _run([str(selfhost_drivers["parser"]), str(program)], timeout=15)

    assert parsed.returncode == 0, parsed.stderr
    dump = parsed.stdout
    for kind in ("compute", "vertex", "pixel", "stage"):
        assert dump.count(f'(GpuStage\n        kind="{kind}"') == 1
    assert dump.count("gpu=nil") == 1
    assert dump.count("is_position=true") == 1 and dump.count("is_flat=true") == 1
    assert dump.count('vertex_input="vertex"') == 1 and dump.count('vertex_input="instance"') == 1
    assert dump.count('vertex_input=""') == 5
    assert 'base="64"' in dump and "0x40" not in dump


@pytest.mark.parametrize(
    ("source", "message", "line", "col"),
    [case[1:] for case in PARSE_REFUSALS],
    ids=[case[0] for case in PARSE_REFUSALS],
)
def test_parser_refusal_matches_reference(
    selfhost_drivers: dict[str, Path], tmp_path: Path, source: str, message: str, line: int, col: int
) -> None:
    program = tmp_path / "Refused.btrc"
    program.write_text(source)

    parsed = _run([str(selfhost_drivers["parser"]), str(program)], timeout=15)

    assert parsed.returncode == 1
    assert parsed.stdout == ""
    assert parsed.stderr == f"error: {message} at {line}:{col}\n"
    assert parsed.stderr == f"error: {_reference_refusal(source)}\n"


@pytest.mark.parametrize(
    ("source", "directive", "line", "col"),
    [case[1:] for case in DIRECTIVE_REFUSALS],
    ids=[case[0] for case in DIRECTIVE_REFUSALS],
)
def test_directive_placement_wins_in_both_parsers(
    selfhost_drivers: dict[str, Path], tmp_path: Path, source: str, directive: str, line: int, col: int
) -> None:
    program = tmp_path / "Refused.btrc"
    program.write_text(source)

    parsed = _run([str(selfhost_drivers["parser"]), str(program)], timeout=15)

    assert parsed.returncode == 1
    assert parsed.stdout == ""
    assert parsed.stderr == f"error: Preprocessor directive '#{directive}' must be at file scope at {line}:{col}\n"
    assert parsed.stderr == f"error: {_reference_refusal(source)}\n"


@pytest.mark.parametrize(
    ("source", "message", "line", "col"),
    [case[1:] for case in REFUSALS],
    ids=[case[0] for case in REFUSALS],
)
def test_compilers_render_the_refusal_alike(
    selfhost_drivers: dict[str, Path], tmp_path: Path, source: str, message: str, line: int, col: int
) -> None:
    """D01 to D04 stop both production compilers at the parser, rendered at the file's position."""
    program = tmp_path / "Refused.btrc"
    program.write_text(source)
    rendered = rendered_at_file(program, source, f"{message} at {line}:{col}")

    selfhost = _run([str(selfhost_drivers["compiler"]), "--no-stdlib", str(program)], timeout=30)
    reference = _run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(program),
            "--no-stdlib",
            "--no-cache",
            "-o",
            str(tmp_path / "refused.c"),
        ],
        timeout=60,
    )

    assert selfhost.returncode == 1 and reference.returncode == 1
    assert selfhost.stdout == ""
    assert selfhost.stderr == rendered
    assert rendered in reference.stderr
