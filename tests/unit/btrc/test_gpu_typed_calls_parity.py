"""The self-hosted compiler emits the same GPU argument packs as the reference compiler."""

import re
import subprocess
from pathlib import Path

import pytest

from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.harness.toolchains import configured_c_compiler
from tests.unit.python.test_gpu_typed_calls import (
    OUTPUT,
    ROOT,
    SOURCES,
    binding_lines,
    reference_c,
    run_c,
)


@pytest.mark.parametrize("name", [*OUTPUT, "ComputedCount"])
def test_emit_and_run_typed_calls(name: str, semantic_btrcc: Path, tmp_path: Path) -> None:
    source = SOURCES / f"{name}.btrc"
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--gpu-target", "wgsl", str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    reference = reference_c(name)
    assert binding_lines(result.stdout) == binding_lines(reference)
    assert run_c(result.stdout, configured_c_compiler(), tmp_path) == OUTPUT.get(name, "8\n")


def test_specialization_payload_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    from src.compiler.python import Compiler, CompilerOptions

    program = tmp_path / "SpecializedCompute.btrc"
    program.write_text(
        "@gpu compute void choose(ElementIndex e, @specialize bool enabled, @specialize float factor, "
        "ReadWriteBuffer<float> output) { if (enabled) { output[e.index] = factor; } }\n"
        "int main() { return 0; }\n"
    )
    targets = "msl,spirv,ptx,wgsl"
    reference = Compiler().compile(
        program.read_text(), str(program), CompilerOptions(dce=False, use_cache=False, gpu_target=targets)
    )
    assert reference.successful, reference.diagnostics
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--no-dce", "--gpu-target", targets, str(program)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    for suffix in targets.split(","):
        array = re.compile(r"choose__gpu__" + suffix + r"\[\] = \{([^}]+)\};")
        source = array.search(reference.c_source)
        actual = array.search(result.stdout)
        assert source and actual, suffix
        assert re.findall(r"0x[0-9a-fA-F]+|[0-9]+", source[1]) == re.findall(r"0x[0-9a-fA-F]+|[0-9]+", actual[1]), (
            suffix
        )


def test_specialization_declared_width_parity(semantic_btrcc: Path) -> None:
    from src.compiler.python import Compiler, CompilerOptions

    path = SOURCES / "SpecializationWidths.btrc"
    reference = Compiler().compile(path.read_text(), str(path), CompilerOptions(use_cache=False, gpu_target="msl"))
    assert reference.successful, reference.diagnostics
    result = subprocess.run(
        [str(semantic_btrcc), "--no-cache", "--gpu-target", "msl", str(path)],
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    assert binding_lines(result.stdout) == binding_lines(reference.c_source)
