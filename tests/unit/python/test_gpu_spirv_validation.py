"""``spirv-val --target-env vulkan1.2`` accepts every module the SPIR-V emitter makes.

This is the "spirv-val on every emitted module" gate of
docs/design/gpu-native.md, section 9.4. It needs no GPU.

Two sources of modules:

- every entry of the hand-built modules (``gpu_spirv_fixtures`` and
  ``gpu_vulkan_kernels``), which together use every opcode of section 3.2.
  The self-hosted emitter's words for them are the same words
  (test_gpu_spirv_parity.py), so these stand for both compilers;
- every SPIR-V payload in the C each compiler writes, with
  ``--gpu-target spirv``, for the programs of ``tests/corpus/gpu`` and
  ``tests/corpus/ml`` and the GPU fixture the GUI tests draw with. Those
  programs reach the ``Library.ML.Kernels`` entries and the migrated UI
  shaders they use; an entry no typed call names is dropped by Stage 5 and
  has no payload to check.

A payload is the ``E__spirv[]`` array section 4.3 gives the C emitter.
"""

from __future__ import annotations

import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.backend.spirv_emitter import SpirvEmitter
from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule
from tests.harness.corpus import language_test_files
from tests.harness.process_limits import TOOL_TIMEOUT, TRANSPILE_TIMEOUT
from tests.unit.python.gpu_spirv_fixtures import fixtures
from tests.unit.python.gpu_vulkan_kernels import kernels

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "tests" / "corpus"
PROGRAM_DIRECTORIES = ("gpu", "ml")
EXTRA_PROGRAMS = (
    "tests/fixtures/gpu/Triangle.btrc",
    "tests/fixtures/gpu/ImageGridShaders.btrc",
)
SPIRV_VAL = shutil.which("spirv-val")
# The skip reason of docs/design/gpu-native.md, section 9.7.
NO_SPIRV_VAL = "requires spirv-val"
PAYLOAD = re.compile(r"static\s+const\s+uint32_t\s+(\w+)__spirv\s*\[\s*\]\s*=\s*\{(.*?)\};", re.DOTALL)
WORD = re.compile(r"(0[xX][0-9a-fA-F]+|[0-9]+)[uUlL]*")
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)

requires_spirv_val = pytest.mark.skipif(SPIRV_VAL is None, reason=NO_SPIRV_VAL)

HAND_BUILT = [
    (f"{fixture.name}.{entry.name}", fixture.module, entry)
    for fixture in [*fixtures(), *kernels()]
    for entry in fixture.module.entries
]


def _programs() -> list[str]:
    programs = [
        f"tests/corpus/{relative}"
        for relative in language_test_files(CORPUS)
        if Path(relative).parts[0] in PROGRAM_DIRECTORIES
    ]
    programs.extend(path for path in EXTRA_PROGRAMS if (REPO / path).is_file())
    return programs


PROGRAMS = _programs()


def spirv_val(words: list[int], path: Path) -> subprocess.CompletedProcess[str]:
    path.write_bytes(struct.pack(f"<{len(words)}I", *words))
    return subprocess.run(
        [SPIRV_VAL, "--target-env", "vulkan1.2", str(path)],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )


def payloads(c_source: str) -> dict[str, list[int]]:
    """Every SPIR-V payload of an emitted C unit, by descriptor name."""
    found: dict[str, list[int]] = {}
    for match in PAYLOAD.finditer(c_source):
        body = COMMENT.sub(" ", match.group(2))
        found[match.group(1)] = [int(token, 0) for token in WORD.findall(body)]
    return found


@requires_spirv_val
@pytest.mark.parametrize(("name", "module", "entry"), HAND_BUILT, ids=[name for name, _, _ in HAND_BUILT])
def test_hand_built_modules_validate(name: str, module: IRGpuModule, entry: IRGpuEntry, tmp_path: Path) -> None:
    validated = spirv_val(SpirvEmitter.emit(module, entry), tmp_path / f"{name}.spv")
    assert validated.returncode == 0, validated.stdout + validated.stderr


def test_payload_extraction_reads_the_emitted_form() -> None:
    source = (
        "static const uint32_t paintStroke__gpu__spirv[] = {0x07230203u, 0x00010500u,\n"
        "    /* ... */ 0u, 17u};\nstatic const char paintStroke__gpu__wgsl[] = {64, 0};\n"
    )
    assert payloads(source) == {"paintStroke__gpu": [0x07230203, 0x00010500, 0, 17]}


def _reference_c(program: str, output: Path) -> str:
    compiled = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            program,
            "--gpu-target",
            "spirv",
            "-o",
            str(output),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert compiled.returncode == 0, compiled.stderr[:4000]
    return output.read_text(encoding="utf-8")


def _selfhost_c(btrcc: Path, program: str, output: Path) -> str:
    compiled = subprocess.run(
        [str(btrcc), program, "--gpu-target", "spirv", "-o", str(output)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert compiled.returncode == 0, compiled.stderr[:4000]
    return output.read_text(encoding="utf-8")


def _validate_all(found: dict[str, list[int]], directory: Path) -> None:
    failures = []
    for name, words in sorted(found.items()):
        assert words[:2] == [0x07230203, 0x00010500], f"{name} is not a SPIR-V 1.5 module"
        validated = spirv_val(words, directory / f"{name}.spv")
        if validated.returncode != 0:
            failures.append(f"{name}:\n{(validated.stdout + validated.stderr).strip()[:2000]}")
    assert not failures, "\n\n".join(failures)


@requires_spirv_val
@pytest.mark.parametrize("program", PROGRAMS)
def test_reference_compiler_payloads_validate(program: str, tmp_path: Path) -> None:
    _validate_all(payloads(_reference_c(program, tmp_path / "program.c")), tmp_path)


@requires_spirv_val
@pytest.mark.parametrize("program", PROGRAMS)
def test_self_hosted_compiler_payloads_validate(program: str, immutable_btrcc: Path, tmp_path: Path) -> None:
    _validate_all(
        payloads(_selfhost_c(immutable_btrcc, program, tmp_path / "program.c")),
        tmp_path,
    )


@requires_spirv_val
def test_the_corpus_has_spirv_payloads_to_validate(tmp_path: Path) -> None:
    """The per-program tests are not vacuous: the GPU corpus as a whole emits
    payloads (a program that never dispatches emits none)."""
    found = 0
    for program in PROGRAMS:
        if not program.startswith("tests/corpus/gpu/"):
            continue
        found += len(payloads(_reference_c(program, tmp_path / "program.c")))
        if found:
            break
    assert found > 0
