"""The two SPIR-V emitters produce the same words (docs/design/gpu-native.md, 4.1).

``GpuSpirvEmitter`` (src/compiler/btrc/ir/gpu/Spirv.btrc) runs inside a small
btrc driver that the reference compiler transpiles; it rebuilds every
hand-built module of ``gpu_spirv_fixtures`` and ``gpu_vulkan_kernels`` and
prints each entry's words, which must equal ``SpirvEmitter``'s word for
word. Together the modules use every opcode of section 3.2.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.compiler.python.backend.spirv_emitter import SpirvEmitter
from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule
from tests.unit.python.gpu_spirv_fixtures import fixtures
from tests.unit.python.gpu_spirv_parity_harness import selfhost_words
from tests.unit.python.gpu_vulkan_kernels import kernels

MODULES = [(fixture.name, fixture.module) for fixture in [*fixtures(), *kernels()]]
ENTRIES = [(f"{name}.{entry.name}", module, entry) for name, module in MODULES for entry in module.entries]


@pytest.fixture(scope="module")
def selfhost(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[int]]:
    directory: Path = tmp_path_factory.mktemp("spirv-parity")
    return selfhost_words(MODULES, directory)


def test_every_entry_is_emitted_by_the_self_hosted_compiler(
    selfhost: dict[str, list[int]],
) -> None:
    assert sorted(selfhost) == sorted(name for name, _, _ in ENTRIES)


@pytest.mark.parametrize(("name", "module", "entry"), ENTRIES, ids=[name for name, _, _ in ENTRIES])
def test_the_self_hosted_words_equal_the_reference_words(
    selfhost: dict[str, list[int]], name: str, module: IRGpuModule, entry: IRGpuEntry
) -> None:
    expected = SpirvEmitter.emit(module, entry)
    actual = selfhost[name]
    first = next(
        (index for index, (a, b) in enumerate(zip(expected, actual, strict=False)) if a != b),
        None,
    )
    assert actual == expected, f"{len(actual)} words, not {len(expected)}; first difference at word {first}"
