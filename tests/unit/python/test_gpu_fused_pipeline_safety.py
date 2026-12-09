"""ASan/UBSan safety tests for GPU fused pipelines and 64-bit pixel/byte overflow guards."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.python.native_import_fixtures import apple_environment

ROOT = Path(__file__).resolve().parents[3]


def _host_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    base = apple_environment() if sys.platform == "darwin" else dict(os.environ)
    if extra:
        base.update(extra)
    return base


def _asan_cc() -> str:
    """Return a host C compiler that ships ASan/UBSan runtimes."""
    if sys.platform == "darwin":
        return "/usr/bin/clang"
    for cc in HOST_C_COMPILERS:
        if "clang" in Path(cc).name:
            return cc
    return HOST_C_COMPILERS[0]


def _run_cc(args: list[str], cwd: Path = ROOT, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    env = _host_env() if args and args[0] == "/usr/bin/clang" else None
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


@pytest.mark.skipif(sys.platform != "darwin", reason="Metal driver runs on macOS")
@pytest.mark.parametrize("arc_flag", [[], ["-fobjc-arc"]])
def test_metal_fused_pipeline_cache_survives_stack_clobber_under_asan(tmp_path: Path, arc_flag: list[str]) -> None:
    """Fused Metal pipelines must deep-copy their synthesized shader descriptor off the stack.

    Before this fix, btrcMetalFusedPipelineCreate stored &synth (a stack local) into
    pipeline->shaders[0] and cached the pipeline on the device; the next dispatch from
    another stack frame triggered stack-use-after-return under ASan.
    """
    driver_c = tmp_path / "metal_fused_asan.c"
    driver_c.write_text(
        """
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "btrc_gpu_driver.h"

static const char STAGE_ADD_MSL[] =
    "#include <metal_stdlib>\\n"
    "using namespace metal;\\n"
    "static inline float stage_add(uint3 gid, float val, constant uint8_t* u) {\\n"
    "  (void)gid; (void)u;\\n"
    "  return val + 1.0f;\\n"
    "}\\n";

static const char STAGE_MUL_MSL[] =
    "#include <metal_stdlib>\\n"
    "using namespace metal;\\n"
    "static inline float stage_mul(uint3 gid, float val, constant uint8_t* u) {\\n"
    "  (void)gid; (void)u;\\n"
    "  return val * 2.0f;\\n"
    "}\\n";

__attribute__((noinline)) static void clobber_stack_frame(void) {
    volatile uint8_t poison[16384];
    for (size_t i = 0; i < sizeof poison; i++) {
        poison[i] = (uint8_t)(0xA5u ^ (i & 0xFFu));
    }
    (void)poison[0];
}

__attribute__((noinline)) static bool run_fused_pass(
    BtrcGpuDevice* dev,
    const BtrcGpuShaderDescriptor** stages,
    BtrcGpuBuffer* srcBuf,
    BtrcGpuBuffer* dstBuf,
    uint32_t count) {
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    BtrcGpuBatch* batch = btrc_gpu_batch_begin(dev, &err);
    if (batch == NULL) {
        fprintf(stderr, "batch_begin failed: %s\\n", err.message);
        return false;
    }
    BtrcGpuArguments args[2];
    memset(args, 0, sizeof args);
    args[0].shaders[0] = stages[0];
    args[1].shaders[0] = stages[1];
    bool ok = btrc_gpu_batch_dispatch_fused(
        batch, 2u, stages, args, NULL, NULL, srcBuf, dstBuf, count, 1u, (uint32_t)sizeof(float), &err);
    if (!ok) {
        fprintf(stderr, "dispatch_fused failed: %s\\n", err.message);
        btrc_gpu_batch_discard(batch);
        return false;
    }
    BtrcGpuFence* fence = btrc_gpu_batch_submit(batch, &err);
    if (fence == NULL) {
        fprintf(stderr, "batch_submit failed: %s\\n", err.message);
        return false;
    }
    BtrcGpuFenceState st = btrc_gpu_fence_wait(fence, UINT64_MAX, &err);
    btrc_gpu_fence_destroy(fence);
    if (st != BTRC_GPU_FENCE_SIGNALED) {
        fprintf(stderr, "fence_wait failed: %s\\n", err.message);
        return false;
    }
    return true;
}

int main(void) {
    if (!btrc_gpu_available(BTRC_GPU_BACKEND_METAL)) {
        printf("NO_METAL_DEVICE\\n");
        return 0;
    }
    BtrcGpuDeviceDescriptor ddesc;
    memset(&ddesc, 0, sizeof ddesc);
    ddesc.backend = BTRC_GPU_BACKEND_METAL;
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    BtrcGpuDevice* dev = btrc_gpu_device_open(&ddesc, &err);
    assert(dev != NULL);

    const uint32_t count = 64u;
    BtrcGpuBufferDescriptor bdesc;
    memset(&bdesc, 0, sizeof bdesc);
    bdesc.size = (uint64_t)count * sizeof(float);
    bdesc.usage = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION;
    bdesc.storage = BTRC_GPU_STORAGE_SHARED;
    BtrcGpuBuffer* src = btrc_gpu_buffer_create(dev, &bdesc, &err);
    BtrcGpuBuffer* dst = btrc_gpu_buffer_create(dev, &bdesc, &err);
    assert(src != NULL && dst != NULL);

    float* inData = (float*)btrc_gpu_buffer_contents(src);
    float* outData = (float*)btrc_gpu_buffer_contents(dst);
    for (uint32_t i = 0; i < count; i++) {
        inData[i] = (float)i;
        outData[i] = -999.0f;
    }

    BtrcGpuShaderPayload pAdd = {
        .format = BTRC_GPU_PAYLOAD_MSL_SOURCE,
        .reserved = 0u,
        .data = STAGE_ADD_MSL,
        .size = sizeof(STAGE_ADD_MSL) - 1u,
        .entry = "stage_add",
    };
    BtrcGpuShaderPayload pMul = {
        .format = BTRC_GPU_PAYLOAD_MSL_SOURCE,
        .reserved = 0u,
        .data = STAGE_MUL_MSL,
        .size = sizeof(STAGE_MUL_MSL) - 1u,
        .entry = "stage_mul",
    };

    BtrcGpuShaderDescriptor sAdd;
    memset(&sAdd, 0, sizeof sAdd);
    sAdd.abi = BTRC_GPU_DRIVER_ABI;
    sAdd.stage = BTRC_GPU_STAGE_COMPUTE;
    sAdd.name = "stage_add";
    sAdd.payloads = &pAdd;
    sAdd.payloadCount = 1u;
    sAdd.dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS;
    sAdd.workgroupSize[0] = 64u;
    sAdd.workgroupSize[1] = 1u;
    sAdd.workgroupSize[2] = 1u;

    BtrcGpuShaderDescriptor sMul;
    memset(&sMul, 0, sizeof sMul);
    sMul.abi = BTRC_GPU_DRIVER_ABI;
    sMul.stage = BTRC_GPU_STAGE_COMPUTE;
    sMul.name = "stage_mul";
    sMul.payloads = &pMul;
    sMul.payloadCount = 1u;
    sMul.dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS;
    sMul.workgroupSize[0] = 64u;
    sMul.workgroupSize[1] = 1u;
    sMul.workgroupSize[2] = 1u;

    const BtrcGpuShaderDescriptor* stages[2] = {&sAdd, &sMul};

    /* Pass 1: synthesizes and caches the fused pipeline. */
    assert(run_fused_pass(dev, stages, src, dst, count));
    for (uint32_t i = 0; i < count; i++) {
        float expected = ((float)i + 1.0f) * 2.0f;
        assert(fabsf(outData[i] - expected) < 1e-4f);
    }

    /* Clobber the stack where synth lived, then reuse cached fused pipeline. */
    clobber_stack_frame();
    for (uint32_t i = 0; i < count; i++) {
        inData[i] = (float)(i + 10u);
        outData[i] = -777.0f;
    }
    assert(run_fused_pass(dev, stages, src, dst, count));
    for (uint32_t i = 0; i < count; i++) {
        float expected = ((float)(i + 10u) + 1.0f) * 2.0f;
        assert(fabsf(outData[i] - expected) < 1e-4f);
    }

    /* Third pass after another clobber to confirm repeated reuse. */
    clobber_stack_frame();
    assert(run_fused_pass(dev, stages, src, dst, count));

    btrc_gpu_buffer_destroy(dst);
    btrc_gpu_buffer_destroy(src);
    btrc_gpu_device_close(dev);
    printf("PASS_METAL_FUSED_ASAN\\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    metal_obj = tmp_path / "MetalDriver.o"
    gpu_obj = tmp_path / "btrc_gpu.o"
    fuse_obj = tmp_path / "btrc_gpu_spirv_fuse.o"
    exe = tmp_path / "metal_fused_asan"

    asan_flags = ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-g", "-O1"]
    built_metal = _run_cc(
        [
            "/usr/bin/clang",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            *arc_flag,
            *asan_flags,
            "-I",
            str(ROOT / "src/runtime/gpu"),
            "-c",
            str(ROOT / "src/stdlib/GPU/Metal/MetalDriver.m"),
            "-o",
            str(metal_obj),
        ]
    )
    assert built_metal.returncode == 0, built_metal.stderr

    for src_path, obj_path in [
        (ROOT / "src/runtime/gpu/btrc_gpu.c", gpu_obj),
        (ROOT / "src/runtime/gpu/btrc_gpu_spirv_fuse.c", fuse_obj),
    ]:
        built = _run_cc(
            [
                "/usr/bin/clang",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                *asan_flags,
                "-I",
                str(ROOT / "src/runtime/gpu"),
                "-I",
                str(ROOT / "src/runtime/core"),
                "-c",
                str(src_path),
                "-o",
                str(obj_path),
            ]
        )
        assert built.returncode == 0, built.stderr

    linked = _run_cc(
        [
            "/usr/bin/clang",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            *asan_flags,
            "-I",
            str(ROOT / "src/runtime/gpu"),
            str(driver_c),
            str(metal_obj),
            str(gpu_obj),
            str(fuse_obj),
            "-framework",
            "Foundation",
            "-framework",
            "CoreGraphics",
            "-framework",
            "Metal",
            "-framework",
            "MetalPerformanceShaders",
            "-framework",
            "QuartzCore",
            "-lm",
            "-pthread",
            "-o",
            str(exe),
        ]
    )
    assert linked.returncode == 0, linked.stderr

    env = _host_env({"ASAN_OPTIONS": "detect_stack_use_after_return=1:halt_on_error=1"})
    run = subprocess.run([str(exe)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "PASS_METAL_FUSED_ASAN" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_vulkan_and_cuda_drivers_compile_strict_c11_and_fix_fused_descriptors(tmp_path: Path) -> None:
    """Verify VulkanDriver.c and CudaDriver.c compile under strict C11 and contain heap-owned descriptors."""
    cc = HOST_C_COMPILERS[0]
    for name, rel in [
        ("VulkanDriver.o", "src/stdlib/GPU/Vulkan/VulkanDriver.c"),
        ("CudaDriver.o", "src/stdlib/GPU/Cuda/CudaDriver.c"),
    ]:
        res = _run_cc(
            [
                cc,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic",
                "-pthread",
                "-O2",
                "-I",
                str(ROOT / "src/runtime/gpu"),
                "-c",
                str(ROOT / rel),
                "-o",
                str(tmp_path / name),
            ]
        )
        assert res.returncode == 0, f"{rel}: {res.stderr}"

    vk_src = (ROOT / "src/stdlib/GPU/Vulkan/VulkanDriver.c").read_text(encoding="utf-8")
    vk_batch = (ROOT / "src/stdlib/GPU/Vulkan/VulkanBatch.h").read_text(encoding="utf-8")
    cuda_src = (ROOT / "src/stdlib/GPU/Cuda/CudaDriver.c").read_text(encoding="utf-8")

    # Vulkan: heap-owned fused descriptor, uniform slot 0, payload.entry, dynamic present arrays.
    vk_fused = vk_src.split("bvk_fused_pipeline_create(", 1)[1]
    assert "BvkOwnedShader" in vk_src
    assert "bvk_owned_shader_clone" in vk_src
    assert "bvk_owned_shader_free" in vk_src
    assert '.entry = "btrc_fused_main"' in vk_fused
    assert "BTRC_GPU_BINDING_UNIFORM_BLOCK" in vk_fused
    assert "BVK_MAX_SURFACES" not in vk_batch
    assert "bvk_grow" in vk_batch

    # CUDA: heap-owned fused descriptor, uniform slot 0, payload.entry.
    cuda_fused = cuda_src.split("cudaFusedPipelineCreate(", 1)[1]
    assert "CudaOwnedShader" in cuda_src
    assert "cudaOwnedShaderClone" in cuda_src
    assert "cudaOwnedShaderFree" in cuda_src
    assert '.entry = "btrc_fused_main"' in cuda_fused or 'payload.entry = "btrc_fused_main"' in cuda_fused
    assert "BTRC_GPU_BINDING_UNIFORM_BLOCK" in cuda_fused


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_vulkan_and_cuda_owned_shader_and_dynamic_presents_asan(tmp_path: Path) -> None:
    """Exercise Vulkan dynamic present-surface tracking past 4 surfaces and Vulkan/CUDA owned shader deep-copy under ASan."""
    cc = _asan_cc()
    test_c = tmp_path / "vk_present_and_shader_asan.c"
    test_c.write_text(
        """
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "VulkanDriver.c"

__attribute__((noinline)) static BvkOwnedShader* build_owned_from_stack(void) {
    char nameBuf[32];
    char b0Name[32];
    char b1Name[32];
    strcpy(nameBuf, "btrc_fused_main");
    strcpy(b0Name, "_hdr");
    strcpy(b1Name, "_src");

    BtrcGpuBindingDescriptor bindings[2];
    memset(bindings, 0, sizeof bindings);
    bindings[0].name = b0Name;
    bindings[0].slot = 0u;
    bindings[0].kind = BTRC_GPU_BINDING_UNIFORM_BLOCK;
    bindings[0].access = BTRC_GPU_ACCESS_READ;
    bindings[1].name = b1Name;
    bindings[1].slot = 1u;
    bindings[1].kind = BTRC_GPU_BINDING_BUFFER;
    bindings[1].access = BTRC_GPU_ACCESS_READ;

    BtrcGpuShaderDescriptor synth;
    memset(&synth, 0, sizeof synth);
    synth.abi = BTRC_GPU_DRIVER_ABI;
    synth.stage = BTRC_GPU_STAGE_COMPUTE;
    synth.name = nameBuf;
    synth.bindings = bindings;
    synth.bindingCount = 2u;
    synth.uniformSize = 64u;
    return bvk_owned_shader_clone(&synth);
}

__attribute__((noinline)) static void clobber_stack(void) {
    volatile uint8_t trash[8192];
    for (size_t i = 0; i < sizeof trash; i++) { trash[i] = 0x5Au; }
    (void)trash[0];
}

int main(void) {
    /* 1. Verify BvkOwnedShader survives stack destruction & clobbering. */
    BvkOwnedShader* owned = build_owned_from_stack();
    assert(owned != NULL);
    clobber_stack();
    assert(strcmp(owned->descriptor.name, "btrc_fused_main") == 0);
    assert(owned->descriptor.bindingCount == 2u);
    assert(owned->descriptor.bindings[0].kind == BTRC_GPU_BINDING_UNIFORM_BLOCK);
    assert(strcmp(owned->descriptor.bindings[0].name, "_hdr") == 0);
    assert(strcmp(owned->descriptor.bindings[1].name, "_src") == 0);
    bvk_owned_shader_free(owned);

    /* 2. Verify BvkEncoder dynamically grows waits and presents past the old 4-surface cap. */
    BvkEncoder encoder;
    memset(&encoder, 0, sizeof encoder);
    struct BtrcGpuSurface surfaces[12];
    memset(surfaces, 0, sizeof surfaces);

    for (uint32_t i = 0; i < 12u; i++) {
        BtrcGpuSurface** grownWaits = bvk_grow(encoder.waits, &encoder.waitCapacity, encoder.waitCount + 1u, sizeof *encoder.waits);
        assert(grownWaits != NULL);
        encoder.waits = grownWaits;
        encoder.waits[encoder.waitCount++] = &surfaces[i];

        BtrcGpuSurface** grownPresents = bvk_grow(encoder.presents, &encoder.presentCapacity, encoder.presentCount + 1u, sizeof *encoder.presents);
        assert(grownPresents != NULL);
        encoder.presents = grownPresents;
        encoder.presents[encoder.presentCount++] = &surfaces[i];
    }
    assert(encoder.waitCount == 12u);
    assert(encoder.presentCount == 12u);
    for (uint32_t i = 0; i < 12u; i++) {
        assert(encoder.waits[i] == &surfaces[i]);
        assert(encoder.presents[i] == &surfaces[i]);
    }
    free(encoder.waits);
    free(encoder.presents);
    printf("PASS_VULKAN_ASAN\\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "vk_present_and_shader_asan"
    built = _run_cc(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-pthread",
            "-I",
            str(ROOT / "src/runtime/gpu"),
            "-I",
            str(ROOT / "src/stdlib/GPU/Vulkan"),
            str(test_c),
            str(ROOT / "src/runtime/gpu/btrc_gpu_spirv_fuse.c"),
            "-o",
            str(exe),
        ]
    )
    assert built.returncode == 0, built.stderr
    env = _host_env({"ASAN_OPTIONS": "detect_stack_use_after_return=1:halt_on_error=1"})
    run = subprocess.run([str(exe)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert "PASS_VULKAN_ASAN" in run.stdout

    # Also test CUDA owned shader deep-copy across stack frames under ASan.
    cuda_c = tmp_path / "cuda_owned_shader_asan.c"
    cuda_c.write_text(
        """
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "CudaDriver.c"

__attribute__((noinline)) static CudaOwnedShader* build_cuda_owned(void) {
    char nameBuf[32];
    char b0Name[32];
    strcpy(nameBuf, "btrc_fused_main");
    strcpy(b0Name, "_hdr");
    BtrcGpuBindingDescriptor bindings[1];
    memset(bindings, 0, sizeof bindings);
    bindings[0].name = b0Name;
    bindings[0].slot = 0u;
    bindings[0].kind = BTRC_GPU_BINDING_UNIFORM_BLOCK;
    bindings[0].access = BTRC_GPU_ACCESS_READ;
    BtrcGpuShaderDescriptor synth;
    memset(&synth, 0, sizeof synth);
    synth.abi = BTRC_GPU_DRIVER_ABI;
    synth.stage = BTRC_GPU_STAGE_COMPUTE;
    synth.name = nameBuf;
    synth.bindings = bindings;
    synth.bindingCount = 1u;
    synth.uniformSize = 32u;
    return cudaOwnedShaderClone(&synth);
}

__attribute__((noinline)) static void clobber_stack(void) {
    volatile uint8_t trash[8192];
    for (size_t i = 0; i < sizeof trash; i++) { trash[i] = 0x3Cu; }
    (void)trash[0];
}

int main(void) {
    CudaOwnedShader* owned = build_cuda_owned();
    assert(owned != NULL);
    clobber_stack();
    assert(strcmp(owned->descriptor.name, "btrc_fused_main") == 0);
    assert(owned->descriptor.bindingCount == 1u);
    assert(owned->descriptor.bindings[0].kind == BTRC_GPU_BINDING_UNIFORM_BLOCK);
    assert(strcmp(owned->descriptor.bindings[0].name, "_hdr") == 0);
    cudaOwnedShaderFree(owned);
    printf("PASS_CUDA_ASAN\\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    cuda_exe = tmp_path / "cuda_owned_shader_asan"
    built_cuda = _run_cc(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-pthread",
            "-I",
            str(ROOT / "src/runtime/gpu"),
            "-I",
            str(ROOT / "src/stdlib/GPU/Cuda"),
            str(cuda_c),
            "-o",
            str(cuda_exe),
        ]
    )
    assert built_cuda.returncode == 0, built_cuda.stderr
    run_cuda = subprocess.run([str(cuda_exe)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert run_cuda.returncode == 0, run_cuda.stderr
    assert "PASS_CUDA_ASAN" in run_cuda.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_gpu_stage_chain_64bit_overflow_rejected(tmp_path: Path) -> None:
    """GPUStageChain rejects 64-bit pixel/element byte overflows before allocating memory."""
    src = tmp_path / "StageChainOverflow.btrc"
    src.write_text(
        """
import Library.GPU.GPUStageChain;

int main() {
    var imgChain = GPUStageChain.image(null);
    Array<float> tiny = new Array<float>(4);
    Array<float> dst = new Array<float>(4);

    bool overflow1 = false;
    try {
        // 65536 * 65536 * 4 overflows 32-bit signed int (would wrap to 0 without 64-bit guard!)
        imgChain.executeCpuFloat(tiny, 65536, 65536, dst);
    } catch (string e) {
        overflow1 = e.contains("overflow");
    }
    if (!overflow1) { return 1; }

    bool overflow2 = false;
    try {
        // 46341 * 46341 * 4 overflows INT32_MAX
        imgChain.executeCpuFloat(tiny, 46341, 46341, dst);
    } catch (string e) {
        overflow2 = e.contains("overflow");
    }
    if (!overflow2) { return 2; }

    bool overflow3 = false;
    try {
        // 536870912 * 4 overflows INT32_MAX
        imgChain.executeCpuFloat(tiny, 536870912, 1, dst);
    } catch (string e) {
        overflow3 = e.contains("overflow");
    }
    if (!overflow3) { return 3; }

    // Non-overflowing valid small 1x1 copy still succeeds cleanly.
    tiny.set(0, 0.25f);
    tiny.set(1, 0.5f);
    tiny.set(2, 0.75f);
    tiny.set(3, 1.0f);
    imgChain.executeCpuFloat(tiny, 1, 1, dst);
    if (dst.get(0) != 0.25f || dst.get(3) != 1.0f) { return 4; }

    print("PASS_GPU_OVERFLOW");
    return 0;
}
""",
        encoding="utf-8",
    )
    out_c = tmp_path / "StageChainOverflow.c"
    transpiled = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(src),
            "--strict-imports",
            "--no-cache",
            "-o",
            str(out_c),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert transpiled.returncode == 0, transpiled.stderr
    gpu_obj = tmp_path / "btrc_gpu_cpu.o"
    built_gpu = _run_cc(
        [
            _asan_cc(),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DBTRC_GPU_NO_PLATFORM_BACKENDS",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-I",
            str(ROOT / "src/runtime/gpu"),
            "-I",
            str(ROOT / "src/runtime/core"),
            "-c",
            str(ROOT / "src/runtime/gpu/btrc_gpu.c"),
            "-o",
            str(gpu_obj),
        ]
    )
    assert built_gpu.returncode == 0, built_gpu.stderr
    exe = tmp_path / "StageChainOverflow"
    built = _run_cc(
        [
            _asan_cc(),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-I",
            str(ROOT / "src/runtime/gpu"),
            str(out_c),
            str(gpu_obj),
            "-lm",
            "-pthread",
            "-o",
            str(exe),
        ]
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run([str(exe)], cwd=ROOT, env=_host_env(), capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert "PASS_GPU_OVERFLOW" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_android_shim_picture_set_64bit_overflow_guard(tmp_path: Path) -> None:
    """Verify AndroidShim.c btrcShimPictureSet rejects 64-bit pixel*4 overflow before JNI allocation."""
    shim_text = (ROOT / "src/stdlib/UI/Native/Android/AndroidShim.c").read_text(encoding="utf-8")
    body = shim_text.split("void btrcShimPictureSet(", 1)[1].split("\n}\n", 1)[0]
    assert "unsigned long long uw = (unsigned long long)width;" in body
    assert "uw <= limit / 4ULL && uh <= (limit / 4ULL) / uw" in body

    probe_c = tmp_path / "android_overflow_probe.c"
    probe_c.write_text(
        """
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

static bool check_picture_bytes(int width, int height, size_t* out_bytes) {
    if (width <= 0 || height <= 0) { return false; }
    unsigned long long uw = (unsigned long long)width;
    unsigned long long uh = (unsigned long long)height;
    unsigned long long maxJsize = 2147483647ULL;
    unsigned long long maxSize = (unsigned long long)(size_t)-1;
    unsigned long long limit = maxJsize < maxSize ? maxJsize : maxSize;
    if (uw <= limit / 4ULL && uh <= (limit / 4ULL) / uw) {
        *out_bytes = (size_t)(uw * uh * 4ULL);
        return true;
    }
    return false;
}

int main(void) {
    size_t n = 0;
    assert(!check_picture_bytes(65536, 65536, &n));
    assert(!check_picture_bytes(46341, 46341, &n));
    assert(!check_picture_bytes(2147483647, 1, &n));
    assert(!check_picture_bytes(1, 2147483647, &n));
    assert(!check_picture_bytes(536870912, 1, &n));
    assert(check_picture_bytes(536870911, 1, &n) && n == (size_t)2147483644ULL);
    assert(check_picture_bytes(1920, 1080, &n) && n == (size_t)(1920ULL * 1080ULL * 4ULL));
    printf("PASS_ANDROID_OVERFLOW\\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "android_overflow_probe"
    built = _run_cc(
        [
            _asan_cc(),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address,undefined",
            str(probe_c),
            "-o",
            str(exe),
        ]
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run([str(exe)], cwd=ROOT, env=_host_env(), capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert "PASS_ANDROID_OVERFLOW" in run.stdout
