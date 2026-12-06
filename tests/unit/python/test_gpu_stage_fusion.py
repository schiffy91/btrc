"""Unit tests for runtime GPU stage-chain fusion (@gpu(stage) + SPIR-V/MSL/PTX/WGSL + CPU)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.results import CompilerOptions, CompilerOutput
from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TOOL_TIMEOUT

REPO_ROOT = Path(__file__).resolve().parents[3]


def _compile_c(source: str, gpu_target: str = "msl,spirv,ptx,wgsl") -> tuple[str, list[str]]:
    compiler = Compiler()
    opts = CompilerOptions(output=CompilerOutput.C, gpu_target=gpu_target)
    result = compiler.compile(source, "stage_fusion_test.btrc", opts)
    if result.failure is not None:
        return "", [d.message for d in result.failure.diagnostics] or [result.failure.message]
    return result.c_source or "", [str(e) for e in (result.analyzed.errors if result.analyzed else ())]


def test_stage_compiles_all_four_targets_and_cpu_eval() -> None:
    src = """
    @gpu(stage) Float4 exposureStage(PixelCoordinate p, Float4 color, float exposure) {
        float scale = exp2(exposure);
        return Float4(color.x * scale, color.y * scale, color.z * scale, color.w);
    }

    @gpu(stage) float scaleElem(ElementIndex idx, float x, float factor) {
        return x * factor + (float)idx.index;
    }

    int main() {
        GPUStageShader s0 = exposureStage;
        GPUStageShader s1 = scaleElem;
        if (s0 == null || s1 == null) { return 1; }
        return 0;
    }
    """
    c_code, errors = _compile_c(src)
    assert errors == []
    assert "BTRC_GPU_STAGE_POINTWISE" in c_code
    assert "BTRC_GPU_STAGE_ELEMENT" in c_code
    assert "exposureStage__gpu__cpu" in c_code
    assert "scaleElem__gpu__cpu" in c_code
    assert ".cpuEval = exposureStage__gpu__cpu" in c_code
    assert ".elementByteSize = 16u" in c_code
    assert ".elementByteSize = 4u" in c_code
    assert "exposureStage__gpu__msl" in c_code
    assert "exposureStage__gpu__spirv" in c_code
    assert "exposureStage__gpu__ptx" in c_code
    assert "exposureStage__gpu__wgsl" in c_code
    assert "scaleElem__gpu__msl" in c_code
    assert "scaleElem__gpu__spirv" in c_code
    assert "scaleElem__gpu__ptx" in c_code
    assert "scaleElem__gpu__wgsl" in c_code


def test_stage_rejects_forbidden_writes_and_barriers() -> None:
    bad_rw = """
    @gpu(stage) Float4 badStage(PixelCoordinate p, Float4 color, ReadWriteBuffer<float> buf) {
        return color;
    }
    int main() { return 0; }
    """
    _, errs = _compile_c(bad_rw, gpu_target="msl")
    assert errs, "ReadWriteBuffer must be rejected in @gpu(stage)"

    bad_barrier = """
    @gpu(stage) Float4 badBarrier(PixelCoordinate p, Float4 color) {
        workgroupBarrier();
        return color;
    }
    int main() { return 0; }
    """
    _, errs = _compile_c(bad_barrier, gpu_target="msl")
    assert errs, "workgroupBarrier must be rejected in @gpu(stage)"

    bad_ret = """
    @gpu(stage) Float3 badReturn(PixelCoordinate p, Float4 color) {
        return Float3(color.x, color.y, color.z);
    }
    int main() { return 0; }
    """
    _, errs = _compile_c(bad_ret, gpu_target="msl")
    assert errs, "PixelCoordinate @gpu(stage) returning non-Float4 must be rejected"


def test_spirv_stitcher_passes_spirv_val() -> None:
    src = """
    @gpu(stage) Float4 gainStage(PixelCoordinate p, Float4 color, float gain) {
        return Float4(color.x * gain, color.y * gain, color.z * gain, color.w);
    }

    @gpu(stage) Float4 biasStage(PixelCoordinate p, Float4 color, float bias) {
        return Float4(color.x + bias, color.y + bias, color.z + bias, color.w);
    }

    int main() {
        GPUStageShader a = gainStage;
        GPUStageShader b = biasStage;
        if (a == null || b == null) { return 1; }
        return 0;
    }
    """
    c_code, errors = _compile_c(src, gpu_target="spirv")
    assert errors == []

    gcc = shutil.which("gcc") or shutil.which("clang")
    if gcc is None:
        return
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        harness = (
            c_code.replace("int main(void) {", "int btrc_orig_main(void) {")
            + """
#include "btrc_gpu_spirv_fuse.h"
#include <stdio.h>
const BtrcGpuDriver* btrc_gpu_metal_driver(void) { return NULL; }
int main(void) {
    const BtrcGpuShaderDescriptor* stages[2] = { &gainStage__gpu, &biasStage__gpu };
    BtrcGpuFusedDescriptor fd;
    memset(&fd, 0, sizeof fd);
    fd.stageCount = 2u;
    fd.stages = stages;
    fd.dispatchShape = BTRC_GPU_DISPATCH_PIXELS;
    fd.uniformOffsets[0] = 0u;
    fd.uniformOffsets[1] = 32u;
    fd.totalUniformSize = 64u;
    uint32_t* words = NULL;
    size_t count = 0u;
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    if (!btrc_gpu_spirv_fuse(&fd, &words, &count, &err)) {
        fprintf(stderr, "%s\\n", err.message);
        return 1;
    }
    FILE* f = fopen(OUT_SPV, "wb");
    if (!f) { free(words); return 2; }
    fwrite(words, sizeof(uint32_t), count, f);
    fclose(f);
    free(words);
    return 0;
}
"""
        )
        c_file = td_path / "fuse_test.c"
        bin_file = td_path / "fuse_test"
        spv_file = td_path / "fused.spv"
        c_file.write_text(harness)
        subprocess.run(
            [
                gcc,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                f'-DOUT_SPV="{spv_file}"',
                "-I",
                str(REPO_ROOT / "src/runtime/core"),
                "-I",
                str(REPO_ROOT / "src/runtime/gpu"),
                str(c_file),
                str(REPO_ROOT / "src/runtime/gpu/btrc_gpu_spirv_fuse.c"),
                "-lm",
                "-o",
                str(bin_file),
            ],
            check=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        subprocess.run([str(bin_file)], check=True, timeout=RUN_TIMEOUT)
        assert spv_file.exists() and spv_file.stat().st_size > 20
        spirv_val = shutil.which("spirv-val")
        if spirv_val is not None:
            subprocess.run([spirv_val, str(spv_file)], check=True, timeout=TOOL_TIMEOUT)
