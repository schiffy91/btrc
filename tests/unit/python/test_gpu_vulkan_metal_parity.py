"""Vulkan computes what Metal computes (docs/design/gpu-native.md, 9.4).

On a machine with both backends (this Mac, with MoltenVK in the dev shell)
each compute kernel runs once through each driver table on the same inputs,
and every output agrees within 1 ULP when the kernel uses only correctly
rounded operations and within 4 ULP otherwise; an 8-bit texture within
1/255 per channel (``tests.harness.gpu``). The kernels are the GPU corpus
and the ML corpus, which reach the ``Library.ML.Kernels`` entries they
dispatch, and the hand-built driver kernels.

Elsewhere every test skips with the reason of section 9.7.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuDispatchShape,
    IRGpuOp,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuStage,
    IRGpuTypeKind,
)
from tests.harness.corpus import language_test_files
from tests.harness.gpu import (
    BackendComparison,
    EmittedDescriptors,
    GpuIrDump,
    Kernel,
    KernelRunner,
    RunnerHeader,
    ShaderHeader,
    Ulp,
    VulkanRuntime,
)
from tests.harness.process_limits import TRANSPILE_TIMEOUT
from tests.unit.python.gpu_spirv_fixtures import fixtures
from tests.unit.python.gpu_vulkan_kernels import kernels

NO_BOTH = "requires both a Metal and a Vulkan device"
REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "tests" / "corpus"
PROGRAMS = [
    f"tests/corpus/{relative}" for relative in language_test_files(CORPUS) if Path(relative).parts[0] in ("gpu", "ml")
]
# Hand-built entries with outputs a kernel's inputs decide. math.exercise is
# left out: it adds up every built-in's result, so its error is the sum of
# theirs, which no per-operation tolerance bounds.
HAND_BUILT = (
    "scaleValues",
    "classify",
    "rotate",
    "histogram",
    "invert",
    "mixTypes",
    "spin",
    "sampleCombined",
    "sampleSeparate",
)


@pytest.fixture(scope="module")
def environment() -> dict[str, str]:
    if not KernelRunner.available():
        pytest.skip(NO_BOTH)
    # MoltenVK defaults to MVK_CONFIG_FAST_MATH_ON_DEMAND, which compiles
    # SPIRV-Cross MSL with Metal fast-math on unless SignedZeroInfNanPreserve
    # is set. MetalDriver compiles with fastMathEnabled = NO / MTLMathModeSafe
    # so contraction is off and Kahan reductions hold (docs/design/gpu-native.md
    # 4.4, 9.4); disable MoltenVK fast-math so both backends honor NoContraction.
    env = dict(VulkanRuntime.discover().environment)
    env.setdefault("MVK_CONFIG_FAST_MATH_ENABLED", "0")
    return env


def _agree(runner: KernelRunner, compared: list[Kernel], environment: dict[str, str]) -> None:
    metal = runner.run("metal", environment)
    vulkan = runner.run("vulkan", environment)
    if metal is None or vulkan is None:
        pytest.skip(NO_BOTH)
    assert sorted(metal) == sorted(vulkan), "the backends ran different kernels"
    ran = [kernel for kernel in compared if kernel.entry.c_name in metal]
    assert ran, "no kernel ran on both backends"
    problems = [
        problem
        for kernel in ran
        for problem in BackendComparison.problems(kernel, metal[kernel.entry.c_name], vulkan[kernel.entry.c_name])
    ]
    assert not problems, f"{len(problems)} outputs differ:\n" + "\n".join(problems[:40])


def test_hand_built_kernels_agree(environment: dict[str, str], tmp_path: Path) -> None:
    from src.compiler.python.backend.msl_emitter import MslEmitter

    header = ShaderHeader()
    compared = []
    for fixture in [*fixtures(), *kernels()]:
        for entry in fixture.module.entries:
            if entry.name in HAND_BUILT:
                header.add(fixture.module, entry, MslEmitter.emit(fixture.module, entry))
                compared.append(Kernel.of(fixture.module, entry))
    runner_header = RunnerHeader(header.text())
    for kernel in compared:
        runner_header.add(kernel)
    _agree(KernelRunner.build(runner_header, tmp_path), compared, environment)


def _reference(*arguments: str) -> str:
    ran = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", *arguments],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr[:4000]
    return ran.stdout


@pytest.mark.parametrize("program", PROGRAMS)
def test_corpus_kernels_agree(environment: dict[str, str], program: str, tmp_path: Path) -> None:
    module = GpuIrDump.parse(_reference(program, "--emit-gpu-ir"))
    entries = [entry for entry in module.entries if entry.stage == IRGpuStage.COMPUTE]
    if not entries:
        return  # nothing to dispatch: the program only draws, or declares no entry
    output = tmp_path / "program.c"
    _reference(program, "--gpu-target", "msl,spirv", "-o", str(output))
    descriptors = EmittedDescriptors.extract(output.read_text(encoding="utf-8"), [entry.c_name for entry in entries])
    header = RunnerHeader('#include "btrc_gpu_driver.h"\n' + descriptors)
    compared = [Kernel.of(module, entry) for entry in entries]
    for kernel in compared:
        header.add(kernel)
    _agree(KernelRunner.build(header, tmp_path / "runner"), compared, environment)


# The comparison machinery itself, which needs no device.

DUMP = """gpu-module
struct histogram_GpuUniforms size=32 align=4 c=histogram__gpu__GpuUniforms
  field btrc_dispatch [u32;4] offset=0 size=16 align=4
  field btrc_length_bins u32 offset=16 size=4 align=4
  field scale f32x3 offset=16 size=16 align=16
function 0 histogram() -> void values=6 labels=2
  local 0 seen u32
  %1 = input u32x3 "global_id"
  %2 = extract u32 %1 #0
  %3 = ref.buffer atomic.u32 %2 #2
  %4 = const u32 "1u"
  %5 = atomic.update u32 %3 %4 "add" @12
  if %6 #1 ^1,2,2
  endif
  return
entry 0 compute histogram c=histogram__gpu symbol=btrc_histogram function=0 features=0x8
  functions 0
  structs 0
  uniform histogram_GpuUniforms
  workgroup 64 1 1 shape=elements
  resource 0 uniforms uniform read element=struct.histogram_GpuUniforms dimension=0 sample=- format=0 indexed=0
  resource 2 bins buffer readwrite element=atomic.u32 dimension=0 sample=- format=0 indexed=1
  resource 3 target storage write element=- dimension=1 sample=f32 format=3 indexed=0
"""


def test_the_dump_reader_reads_section_3_4() -> None:
    module = GpuIrDump.parse(DUMP)
    (struct,) = module.structs
    assert (struct.name, struct.size, struct.c_name) == ("histogram_GpuUniforms", 32, "histogram__gpu__GpuUniforms")
    assert struct.fields[0].type.kind == IRGpuTypeKind.ARRAY and struct.fields[0].type.length == 4
    assert struct.fields[2].type.kind == IRGpuTypeKind.VECTOR and struct.fields[2].type.rows == 3
    (function,) = module.functions
    update = function.instructions[4]
    assert (update.op, update.result, update.operands, update.text, update.line) == (
        IRGpuOp.ATOMIC_UPDATE, 5, [3, 4], "add", 12,
    )  # fmt: skip
    assert function.instructions[2].index == 2 and function.instructions[2].type.kind == IRGpuTypeKind.ATOMIC
    assert function.instructions[5].labels == [1, 2, 2]
    (entry,) = module.entries
    assert (entry.c_name, entry.symbol, entry.required_features, entry.workgroup_size) == (
        "histogram__gpu", "btrc_histogram", 8, (64, 1, 1),
    )  # fmt: skip
    assert entry.dispatch_shape == IRGpuDispatchShape.ELEMENTS and entry.uniform_struct == "histogram_GpuUniforms"
    kinds = [(resource.slot, resource.kind, resource.access) for resource in entry.resources]
    assert kinds == [
        (0, IRGpuResourceKind.UNIFORM_BLOCK, IRGpuAccess.READ),
        (2, IRGpuResourceKind.BUFFER, IRGpuAccess.READ_WRITE),
        (3, IRGpuResourceKind.STORAGE_TEXTURE, IRGpuAccess.WRITE),
    ]
    assert entry.resources[1].element_indexed and entry.resources[2].sample_type == IRGpuScalar.FLOAT


def test_an_order_free_atomic_buffer_is_compared() -> None:
    kernel = Kernel.of(GpuIrDump.parse(DUMP), GpuIrDump.parse(DUMP).entries[0])
    assert [(binding.resource.name, binding.output) for binding in kernel.bindings] == [
        ("bins", True),
        ("target", True),
    ]
    assert [leaf.offset for leaf in kernel.uniforms] == [16], "the compiler's fields are the runner's to write"


def test_ulp_distances() -> None:
    one = 0x3F800000
    assert Ulp.distance(one, one + 1, 32, 8) == 1
    assert Ulp.distance(0x80000000, 0, 32, 8) == 0, "the two zeros are one value"
    assert Ulp.distance(0x00000001, 0x80000001, 32, 8) == 2
    assert Ulp.distance(0x7FC00000, 0x7FC00001, 32, 8) == 0, "two NaNs agree"
    assert Ulp.distance(0x7FC00000, one, 32, 8) > 4
    assert Ulp.distance(0x3C00, 0x3C02, 16, 5) == 2
    assert Ulp.distance(0x3F80, 0x3F81, 16, 8) == 1


def test_descriptors_are_taken_from_emitted_c() -> None:
    source = """#include "btrc_gpu_driver.h"
static const char paintStroke__gpu__msl[] = {35, 105,
    10, 0};
static const uint32_t paintStroke__gpu__spirv[] = {0x07230203u, 0x00010500u};
static const BtrcGpuShaderPayload paintStroke__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_MSL_SOURCE, 0u, paintStroke__gpu__msl, sizeof paintStroke__gpu__msl, "btrc_paintStroke"},
};
static const BtrcGpuBindingDescriptor paintStroke__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 64u},
};
const BtrcGpuShaderDescriptor paintStroke__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .payloads = paintStroke__gpu__payloads,
};
struct paintStroke__gpu__GpuUniforms {
    uint32_t btrc_dispatch[4];
};
static const uint32_t other__gpu__spirv[] = {1u};
int main(void) { return 0; }
"""
    extracted = EmittedDescriptors.extract(source, ["paintStroke__gpu"])
    assert "static const BtrcGpuShaderDescriptor paintStroke__gpu = {" in extracted
    assert extracted.count("static const") == 5
    assert "other__gpu" not in extracted and "main" not in extracted and "GpuUniforms" not in extracted


def test_a_difference_beyond_the_tolerance_is_reported() -> None:
    from tests.unit.python.gpu_spirv_fixtures import elementwise_module

    module = elementwise_module().module
    kernel = Kernel.of(module, module.entries[0])
    assert kernel.tolerance == 1
    same = bytes(4 * 256)
    nudged = bytearray(same)
    nudged[0:4] = (0x00000002).to_bytes(4, "little")
    assert BackendComparison.problems(kernel, {2: same}, {2: same}) == []
    (problem,) = BackendComparison.problems(kernel, {2: same}, {2: bytes(nudged)})
    assert "result[0]" in problem
