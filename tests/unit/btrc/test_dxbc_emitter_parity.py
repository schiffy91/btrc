"""Stage 6 DXBC parity: the self-hosted ``GpuDxbcEmitter`` writes the words ``DxbcEmitter`` writes.

Both emitters run on the hand-built modules of
``tests/unit/python/gpu_spirv_fixtures.py``, ``gpu_vulkan_kernels.py`` and
``test_wgsl_emitter.py``, and on the modules the reference compiler's Stage 4
builds from the WGSL test's source programs. The self-hosted emitter receives
them as the records ``GpuModuleText`` writes (with one more record per
specialization slot), which the driver ``fixtures/DxbcEmitterDriver.btrc``
reads back into ``IRGpuModule`` values; the reference compiler builds that
driver. Both refuse the same entries with the same reason, and an entry that
breaks an emitter invariant stops both with the same message. Across the GPU
corpus, both compilers embed the same DXBC words.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import pytest

from src.compiler.python.backend.dxbc_emitter import DxbcEmitter
from src.compiler.python.gpu.catalog import GpuEmissionError
from src.compiler.python.ir.nodes import IRGpuAccess, IRGpuEntry, IRGpuModule, IRGpuStage
from tests.harness.runner import language_test_files
from tests.unit.btrc.test_wgsl_emitter_parity import GpuModuleText
from tests.unit.python.gpu_spirv_fixtures import (
    BOOL,
    U32,
    GpuFunctionBuilder,
    GpuStructs,
    buffer_resource,
    compute_entry,
    fixtures,
)
from tests.unit.python.gpu_vulkan_kernels import kernels
from tests.unit.python.test_wgsl_emitter import WgslFixtures, WgslRejections, WgslSources

REPO = Path(__file__).resolve().parents[3]
DRIVER = REPO / "tests/unit/btrc/fixtures/DxbcEmitterDriver.btrc"
FUSED = (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT)


class DxbcModuleText(GpuModuleText):
    """The WGSL parity records plus ``specialization NAME TYPE`` after an entry's other records."""

    @classmethod
    def _entry(cls, entry: IRGpuEntry) -> list[str]:
        lines = super()._entry(entry)
        lines.extend(f"specialization {cls._word(slot.name)} {cls._type(slot.type)}" for slot in entry.specializations)
        return lines


def reference_outputs(modules: dict[str, IRGpuModule]) -> dict[str, tuple[str, str]]:
    """`{module.entry: (status, text)}` from the reference emitter, as the driver prints them.

    An entry the emitter stops on has the status ``error`` and the message.
    """
    outputs = {}
    for name, module in modules.items():
        for entry in module.entries:
            key = name + "." + entry.name
            if entry.stage in FUSED:
                outputs[key] = ("fused", "")
                continue
            reason = DxbcEmitter.rejection(module, entry)
            if reason is not None:
                outputs[key] = ("rejected", reason + "\n")
                continue
            try:
                words = DxbcEmitter.emit(module, entry)
            except GpuEmissionError as error:
                outputs[key] = ("error", str(error))
                continue
            outputs[key] = ("dxbc", " ".join(f"{word:08x}" for word in words) + "\n")
    return outputs


def broken() -> dict[str, IRGpuModule]:
    """Modules that break an emitter invariant: a compute entry reading
    ``vertex_index``, and a bool buffer whose entry does not declare the 8-bit
    storage it needs."""
    modules = {}
    body = GpuFunctionBuilder("vertexInCompute")
    index = body.input("vertex_index")
    body.store(body.ref_buffer(U32, 0, index), index)
    body.ret()
    resources = [buffer_resource("out", 0, U32, IRGpuAccess.READ_WRITE)]
    entry = compute_entry("vertexInCompute", 0, GpuStructs(), resources=resources)
    modules["broken_input"] = IRGpuModule(structs=[], functions=[body.function], entries=[entry])
    body = GpuFunctionBuilder("storeFlag")
    index = body.extract(U32, body.input("global_id"), 0)
    body.store(body.ref_buffer(BOOL, 0, index), body.const(BOOL, "true"))
    body.ret()
    resources = [buffer_resource("flags", 0, BOOL, IRGpuAccess.READ_WRITE)]
    entry = compute_entry("storeFlag", 0, GpuStructs(), resources=resources)
    modules["broken_flags"] = IRGpuModule(structs=[], functions=[body.function], entries=[entry])
    return modules


def hand_built() -> dict[str, IRGpuModule]:
    """The SPIR-V fixtures, the Vulkan kernels, the WGSL fixtures, the WGSL D33 cases and the broken modules."""
    modules = {"spirv_" + fixture.name: fixture.module for fixture in fixtures()}
    modules.update({"vulkan_" + kernel.name: kernel.module for kernel in kernels()})
    modules.update({"wgsl_" + name: module for name, module in WgslFixtures.all().items()})
    for key, (module, _) in WgslRejections.all().items():
        modules["wgsl_refused_" + key.replace(".", "_")] = module
    modules.update(broken())
    return modules


def run_driver(driver: Path, records: Path, keys: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(driver), str(records), *keys], capture_output=True, text=True, timeout=300)


def selfhost_outputs(driver: Path, modules: dict[str, IRGpuModule], directory: Path) -> dict[str, tuple[str, str]]:
    """`{module.entry: (status, text)}` from the self-hosted emitter.

    Entries the reference emitter stops on run one at a time, and each must
    stop the driver with the reference message.
    """
    records = directory / "modules.txt"
    records.write_text(DxbcModuleText.render(modules), encoding="utf-8")
    expected = reference_outputs(modules)
    failing = [key for key, (status, _) in expected.items() if status == "error"]
    keys = [] if not failing else [key for key in expected if key not in failing]
    outputs: dict[str, tuple[str, str]] = {}
    if not failing or keys:
        result = run_driver(driver, records, keys)
        assert result.returncode == 0, result.stderr
        key = ""
        for line in result.stdout.splitlines(keepends=True):
            if line.startswith("== "):
                _, key, status = line.split()
                outputs[key] = (status, "")
            else:
                outputs[key] = (outputs[key][0], outputs[key][1] + line)
    for key in failing:
        result = run_driver(driver, records, [key])
        assert result.returncode == 1, key
        prefix = "error: internal GPU emitter error: "
        assert result.stderr.startswith(prefix), result.stderr
        outputs[key] = ("error", result.stderr.removeprefix(prefix).removesuffix("\n"))
    return {key: outputs[key] for key in expected if key in outputs}


@pytest.fixture(scope="module")
def driver(reference_driver) -> Path:
    return reference_driver(DRIVER, compile_flags=("-pedantic-errors",))


def test_selfhost_words_refusals_and_failures_are_the_reference_ones(driver, tmp_path):
    modules = hand_built()
    expected = reference_outputs(modules)
    assert selfhost_outputs(driver, modules, tmp_path) == expected
    statuses = [status for status, _ in expected.values()]
    assert statuses.count("dxbc") >= 30 and "rejected" in statuses and statuses.count("error") == 2


def test_selfhost_words_are_the_reference_words_for_what_stage_4_builds(driver, tmp_path):
    modules = WgslSources.all()
    expected = reference_outputs(modules)
    assert selfhost_outputs(driver, modules, tmp_path) == expected
    assert any(status == "dxbc" for status, _ in expected.values())


class DxbcPayloads:
    """The DXBC word arrays of an emitted C unit."""

    PATTERN: ClassVar[re.Pattern[str]] = re.compile(r"static const uint32_t (\w+)__dxbc\[\] = \{([^}]*)\};")
    # What either compiler reports when the dxbc target cannot carry a program.
    FAILURE: ClassVar[re.Pattern[str]] = re.compile(r"(--gpu-target dxbc: .*|DXBC emitter: .*)")

    @classmethod
    def read(cls, text: str, stem: str) -> dict[str, str]:
        return {f"{stem}.{match.group(1)}": " ".join(match.group(2).split()) for match in cls.PATTERN.finditer(text)}


def corpus_dxbc(compiler: list[str], source: Path, output: Path) -> dict[str, str] | str:
    """The DXBC payloads one compiler embeds for one program, or the reason the dxbc target refuses it."""
    command = [*compiler, str(source), "--no-cache", "--gpu-target", "dxbc", "-o", str(output)]
    result = subprocess.run(command, cwd=REPO, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        failure = DxbcPayloads.FAILURE.search(result.stderr)
        assert failure is not None, result.stderr
        return failure.group(1)
    return DxbcPayloads.read(output.read_text(encoding="utf-8"), source.stem)


def test_both_compilers_embed_the_same_dxbc_for_the_gpu_corpus(immutable_btrcc, tmp_path):
    corpus = REPO / "tests/corpus"
    reference = [sys.executable, "-m", "src.compiler.python.main"]
    compared = 0
    for relative in sorted(language_test_files(corpus)):
        if Path(relative).parts[0] != "gpu":
            continue
        source = corpus / relative
        expected = corpus_dxbc(reference, source, tmp_path / f"{source.stem}.py.c")
        selfhosted = corpus_dxbc([str(immutable_btrcc)], source, tmp_path / f"{source.stem}.btrc.c")
        assert selfhosted == expected, relative
        if isinstance(expected, dict):
            compared += len(expected)
    assert compared, "the GPU corpus embeds no DXBC payload"
