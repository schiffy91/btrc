"""Stage 6 MSL: ``MslEmitter`` prints hand-built ``IRGpuModule`` values as the committed text, and Metal accepts it.

The modules of ``msl_module_fixtures`` cover every opcode and every MSL row of
the duty table (docs/design/gpu-native.md, section 4.4). Their text is pinned
in ``tests/fixtures/gpu/msl``; regenerate it with
``python3 -m tests.unit.python.msl_module_fixtures`` after an intended change.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.backend.gpu_shaders import GpuEmissionError
from src.compiler.python.backend.msl_emitter import MslEmitter
from src.compiler.python.ir.nodes import IRGpuInstruction, IRGpuOp, IRGpuSlot
from tests.harness.corpus import language_test_files
from tests.unit.python.metal_native_fixtures import CLANG, NO_DEVICE, REQUIRES_METAL, STRICT, MetalNativeBuild
from tests.unit.python.msl_module_fixtures import GpuFunctionBuilder, GpuTypes, MslFixtures

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gpu/metal/CompileProbe.m"
FEATURE_BFLOAT16 = 1 << 1


@pytest.fixture(scope="module")
def emitted() -> dict[str, str]:
    return MslFixtures.emitted()


@pytest.fixture(scope="module")
def compile_probe(tmp_path_factory) -> Path:
    MetalNativeBuild.require_macos()
    probe = tmp_path_factory.mktemp("msl-probe") / "CompileProbe"
    command = [
        CLANG,
        *STRICT,
        "-fobjc-arc",
        str(PROBE),
        "-framework",
        "Foundation",
        "-framework",
        "Metal",
        "-o",
        str(probe),
    ]
    built = MetalNativeBuild.run_tool(command)
    assert built.returncode == 0, built.stderr
    return probe


def compile_sources(probe: Path, directory: Path, sources: dict[str, tuple[str, str]]) -> dict[str, list[str]]:
    """Compile `{key: (text, language version)}` on the Metal device; the function names of each library."""
    arguments: list[str] = []
    paths = {}
    for key, (text, version) in sources.items():
        path = directory / f"{key}.metal"
        path.write_text(text, encoding="utf-8")
        paths[str(path)] = key
        arguments.extend(["--version", version, str(path)])
    result = MetalNativeBuild.run_tool([str(probe), *arguments], timeout=600)
    if result.returncode == NO_DEVICE:
        pytest.skip(REQUIRES_METAL)
    assert result.returncode == 0, result.stderr
    functions = {}
    for line in result.stdout.splitlines():
        status, path, names = line.split(" ", 2)
        assert status == "ok", line
        functions[paths[path]] = names.split(",")
    return functions


def test_fixture_entries_are_the_committed_set():
    committed = {path.stem for path in MslFixtures.GOLDEN_DIRECTORY.glob("*.metal")}
    assert committed == set(MslFixtures.entries())


@pytest.mark.parametrize("key", MslFixtures.entries())
def test_emitted_text_equals_the_committed_text(emitted, key):
    assert emitted[key] == MslFixtures.golden(key)


@pytest.mark.parametrize("key", MslFixtures.entries())
def test_text_is_reproducible_and_well_formed(emitted, key):
    text = emitted[key]
    assert text == MslFixtures.emitted()[key]
    assert text.startswith("#include <metal_stdlib>\n\nusing namespace metal;\n")
    assert text.endswith("}\n") and not text.endswith("\n\n")
    assert "\t" not in text and "\r" not in text
    for line in text.splitlines():
        assert line == line.rstrip()
        assert (len(line) - len(line.lstrip(" "))) % 4 == 0


def test_every_opcode_is_emitted_by_some_fixture():
    used = set()
    for module in MslFixtures.all().values():
        for function in module.functions:
            used.update(instruction.op for instruction in function.instructions)
    spec_module = MslFixtures.module("saxpy")
    spec_entry = spec_module.entries[0]
    spec_entry.specializations.append(IRGpuSlot(name="mode", type=GpuTypes.I32))
    spec_fn = spec_module.functions[spec_entry.function_index]
    spec_fn.value_count += 1
    spec_fn.instructions.insert(
        0,
        IRGpuInstruction(op=IRGpuOp.SPECIALIZATION, result=spec_fn.value_count, type=GpuTypes.I32, index=0),
    )
    spec_msl = MslEmitter.emit(spec_module, spec_entry)
    assert "constant int __btrc_spec_0 [[function_constant(0)]]" in spec_msl
    used.update(instruction.op for instruction in spec_fn.instructions)
    assert used == set(IRGpuOp)


def test_duty_table_rows(emitted):
    """Section 4.4, column MSL: one assertion per row an emitter owns."""

    saxpy = emitted["saxpy.saxpy"]
    assert "constant saxpy_GpuUniforms& uniforms [[buffer(0)]]" in saxpy
    assert "const device float* x [[buffer(1)]]" in saxpy
    assert "device float* y [[buffer(2)]]" in saxpy
    # The workgroup size is the driver's to pass; the kernel does not state it.
    assert "kernel void btrc_saxpy(" in saxpy and "workgroup" not in saxpy
    assert "uint3 __global_id [[thread_position_in_grid]]" in saxpy

    textures = emitted["textures.invert"]
    assert "texture2d<float> source [[texture(1)]]" in textures
    assert "texture2d<float, access::write> target [[texture(2)]]" in textures
    assert "texture2d<float> overlay [[texture(3)]]" in textures
    assert "sampler __overlay_sampler [[sampler(4)]]" in textures
    assert "overlay.sample(__overlay_sampler, " in textures and ", level(" in textures

    shared = emitted["shared.reverseTiles"]
    assert "    threadgroup float tile[64];" in shared
    assert "threadgroup_barrier(mem_flags::mem_threadgroup);" in shared
    assert "uint3 __local_id [[thread_position_in_threadgroup]]" in shared

    histogram = emitted["histogram.histogram"]
    assert "device atomic_uint* bins [[buffer(2)]]" in histogram
    assert "atomic_fetch_add_explicit(&bins[" in histogram and "memory_order_relaxed" in histogram

    halves = emitted["halves.packHalves"]
    assert "device half* halves [[buffer(2)]]" in halves and "device bfloat* brains [[buffer(3)]]" in halves
    assert "= half(" in halves and "= bfloat(" in halves

    layout = emitted["layout.markRecords"]
    for member in ("bool flag;", "uchar byte;", "half narrow;", "long big;", "float3 direction;", "float3x3 basis;"):
        assert f"    {member}\n" in layout
    assert (
        "    float samples[3];\n" in layout and "    float4x4 camera;\n" in layout and "    bfloat brain;\n" in layout
    )

    vertex = emitted["render.placeCorner"]
    assert "    float2 a2 [[attribute(2)]];" in vertex
    assert "    float4 position [[position]];" in vertex
    assert "    int v1 [[user(locn1), flat]];" in vertex
    assert "vertex __StageOut btrc_placeCorner(" in vertex and "__StageIn __in [[stage_in]]" in vertex
    assert "uint __instance_index [[instance_id]]" in vertex
    # Clip space and texture origin are Metal's own: nothing is negated or flipped.
    assert "-__v" not in vertex and "1.0f - " not in vertex

    pixel = emitted["render.splitTargets"]
    assert "    float4 c0 [[color(0)]];" in pixel and "    uint4 c1 [[color(1)]];" in pixel
    assert "fragment __StageOut btrc_splitTargets(" in pixel
    assert "        discard_fragment();\n        return {};\n" in pixel


def test_signed_arithmetic_wraps_through_the_unsigned_twin(emitted):
    helpers = emitted["helpers.applyPoly"]
    assert re.search(r"const int __v\d+ = int\(uint\(seed\) \* uint\(__v\d+\)\);", helpers)
    assert re.search(r"const int __v\d+ = int\(uint\(__v\d+\) \+ uint\(__v\d+\)\);", helpers)
    coverage = emitted["coverage.everything"]
    assert re.search(r"const int3 __v\d+ = int3\(-uint3\(__v\d+\)\);", coverage)
    assert re.search(r"const long __v\d+ = long\(ulong\(__v\d+\) \* ulong\(__v\d+\)\);", coverage)


def test_literals_are_spelled_for_metal(emitted):
    coverage = emitted["coverage.everything"]
    for literal in (
        "= (-2147483647 - 1);",
        "= (-9223372036854775807L - 1L);",
        "= 5000000000L;",
        "= 18446744073709551615ul;",
        "= INFINITY;",
        "= -INFINITY;",
        "= NAN;",
        "= -0x0p+0f;",
        "= half(0x1.8p+0f);",
        "= bfloat(0x1p-2f);",
    ):
        assert literal in coverage


def test_language_version_follows_bfloat():
    versions = MslFixtures.language_versions()
    assert versions["saxpy.saxpy"] == "3.0"
    assert versions["halves.packHalves"] == "3.1"
    for name, module in MslFixtures.all().items():
        for entry in module.entries:
            expected = "3.1" if entry.required_features & FEATURE_BFLOAT16 else "3.0"
            assert versions[name + "." + entry.name] == expected


def broken(mutate) -> str:
    """Emit `saxpy` after `mutate` has broken an invariant of its function."""
    module = MslFixtures.module("saxpy")
    mutate(module.functions[0])
    return MslEmitter.emit(module, module.entries[0])


def test_a_broken_invariant_is_an_internal_error():
    def undefined_value(function):
        function.instructions.insert(0, IRGpuInstruction(op=IRGpuOp.NEG, result=1, type=GpuTypes.F32, operands=[9]))

    def unknown_builtin(function):
        function.instructions.insert(
            0, IRGpuInstruction(op=IRGpuOp.BUILTIN, result=1, type=GpuTypes.F32, text="frobnicate")
        )

    def stray_close(function):
        function.instructions.insert(0, IRGpuInstruction(op=IRGpuOp.END_LOOP))

    for mutate, message in (
        (undefined_value, "used before it is defined"),
        (unknown_builtin, "unknown built-in 'frobnicate'"),
        (stray_close, "not the innermost open one"),
    ):
        with pytest.raises(GpuEmissionError, match=message):
            broken(mutate)


def test_a_switchbreak_inside_a_nested_loop_is_refused():
    """C++ has no way to leave a switch from inside a loop it contains."""

    module = MslFixtures.module("saxpy")
    f = GpuFunctionBuilder("nested")
    f.switch(f.int(0))
    f.default()
    f.loop()
    f.switch_break()
    f.end_loop()
    f.end_switch()
    f.ret()
    module.functions[0] = f.function
    with pytest.raises(GpuEmissionError, match="switchbreak lies inside a loop"):
        MslEmitter.emit(module, module.entries[0])


def test_fixtures_compile_on_the_metal_device(compile_probe, tmp_path, emitted):
    versions = MslFixtures.language_versions()
    functions = compile_sources(compile_probe, tmp_path, {key: (text, versions[key]) for key, text in emitted.items()})
    for name, module in MslFixtures.all().items():
        for entry in module.entries:
            assert functions[name + "." + entry.name] == [entry.symbol]


def corpus_payloads(source: Path, directory: Path) -> dict[str, tuple[str, str]]:
    """The MSL payloads the reference compiler embeds for one program, keyed by descriptor name.

    Section 4.3: `static const char E__msl[] = {35, 105, ..., 0};`, and E's
    descriptor names the features that choose the language version.
    """
    generated = directory / f"{source.stem}.c"
    command = [sys.executable, "-m", "src.compiler.python.main", str(source), "--no-cache", "--gpu-target", "msl"]
    result = subprocess.run([*command, "-o", str(generated)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    text = generated.read_text(encoding="utf-8")
    payloads = {}
    for match in re.finditer(r"static const char (\w+)__msl\[\] = \{([^}]*)\};", text):
        name = match.group(1)
        values = [int(value) for value in match.group(2).replace("\n", " ").split(",") if value.strip()]
        assert values[-1] == 0
        features = re.search(
            rf"const BtrcGpuShaderDescriptor {name} = \{{.*?\.requiredFeatures = (\d+)u", text, re.DOTALL
        )
        assert features is not None, name
        version = "3.1" if int(features.group(1)) & FEATURE_BFLOAT16 else "3.0"
        payloads[f"{source.stem}.{name}"] = (bytes(values[:-1]).decode("utf-8"), version)
    return payloads


def test_every_gpu_corpus_entry_compiles_on_the_metal_device(compile_probe, tmp_path):
    corpus = ROOT / "tests/corpus"
    sources: dict[str, tuple[str, str]] = {}
    for relative in sorted(language_test_files(corpus)):
        if Path(relative).parts[0] == "gpu":
            sources.update(corpus_payloads(corpus / relative, tmp_path))
    assert sources, "the GPU corpus embeds no MSL payload"
    compile_sources(compile_probe, tmp_path, sources)


def test_msl_and_cpp_reserved_keywords_are_escaped_consistently(compile_probe, tmp_path):
    """Reserved C++14 and MSL names in buffers, locals, params, and fields compile cleanly."""
    module = MslFixtures.module("saxpy")
    module.structs[0].fields[0].name = "const"
    module.entries[0].resources[1].name = "unsigned"
    module.entries[0].resources[2].name = "device"
    module.functions[0].locals.append(IRGpuSlot(name="thread", type=GpuTypes.F32))
    text = MslEmitter.emit(module, module.entries[0])
    assert "float const_;" in text
    assert "const device float* unsigned_ [[buffer(1)]]" in text
    assert "device float* device_ [[buffer(2)]]" in text
    assert "float thread_;" in text
    assert "unsigned_[__v2]" in text
    assert "device_[__v2]" in text
    assert "uniforms.scale.const_" in text
    functions = compile_sources(compile_probe, tmp_path, {"keywords": (text, "3.0")})
    assert functions["keywords"] == [module.entries[0].symbol]
