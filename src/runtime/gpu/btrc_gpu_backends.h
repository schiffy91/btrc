/* btrc native GPU driver: which backends a build links, per platform.
 *
 * Included by btrc_gpu.c and nothing else. This file is data: the front
 * reads `btrc_gpu_platform_backends`, a NULL-terminated list of the backends'
 * exported functions, and references no backend symbol the list does not
 * name (docs/design/gpu-native.md, "Backend selection and registration").
 *
 * How a backend registers. The slice that adds a backend's translation unit
 * changes exactly one line here, its presence switch, from 0 to 1, in the
 * same commit that enables its `[[native.sources]]` record in
 * src/stdlib/GPU/btrc.toml. It edits nothing else in this file: its rows in
 * the platform orders below are already written. The switches are kept apart
 * by comment lines so that three slices' one-line edits merge cleanly.
 *
 * Order. `BTRC_GPU_BACKEND_AUTO` first tries the platform's default backend,
 * which is data: the default-backend table of src/language/gpu.toml
 * (coordinator amendment A2), rendered as BTRC_GPU_DEFAULT_BACKEND in
 * src/runtime/core/btrc_gpu_backend_defaults.h. The compilers read the same
 * table to choose the payloads `--gpu-target auto` embeds, so the backend a
 * device opens on is the one the program carries a payload for. When the
 * default is absent from the build or cannot open a device, AUTO takes the
 * first available backend in the order below. Changing a platform's default
 * is an edit of gpu.toml, never of this file.
 *
 * The Web has no row in gpu.toml's default-backend table (the compilers
 * embed WGSL for it by name), so AUTO there follows the order below, which
 * holds WebGPU alone.
 *
 * CUDA is listed last and is never an AUTO choice unless the caller asks for
 * compute (`preferCompute`), names it, or sets BTRC_GPU_BACKEND=cuda.
 *
 * Tests replace the whole list at run time with
 * `btrc_gpu_override_backends` (btrc_gpu_backend_access.h). The front's own
 * tests also compile it with BTRC_GPU_NO_PLATFORM_BACKENDS defined, which
 * empties the list so that the test program links no backend at all.
 */
#ifndef BTRC_GPU_BACKENDS_H
#define BTRC_GPU_BACKENDS_H

#include "btrc_gpu_driver.h"

/* ---- Presence switches: one line per backend slice ------------------- */

/* Slice 3C (src/stdlib/GPU/Metal/MetalDriver.m, btrc_gpu_metal_driver). */
#define BTRC_GPU_HAVE_METAL 1

/* Slice 3D (src/stdlib/GPU/Vulkan/VulkanDriver.c, btrc_gpu_vulkan_driver). */
#define BTRC_GPU_HAVE_VULKAN 1

/* Slice 3E (src/stdlib/GPU/Cuda/CudaDriver.c, btrc_gpu_cuda_driver). */
#define BTRC_GPU_HAVE_CUDA 1

/* Milestone 2 (src/stdlib/GPU/Web/WebGPUDriver.c, btrc_gpu_webgpu_driver). */
#define BTRC_GPU_HAVE_WEBGPU 1

/* Milestone 2 (src/stdlib/GPU/D3D12/D3D12Driver.c, btrc_gpu_d3d12_driver). */
#define BTRC_GPU_HAVE_D3D12 1

/* ---- Rows: a backend that is absent contributes nothing -------------- */

#if BTRC_GPU_HAVE_METAL
#define BTRC_GPU_ROW_METAL btrc_gpu_metal_driver,
#else
#define BTRC_GPU_ROW_METAL
#endif

#if BTRC_GPU_HAVE_VULKAN
#define BTRC_GPU_ROW_VULKAN btrc_gpu_vulkan_driver,
#else
#define BTRC_GPU_ROW_VULKAN
#endif

#if BTRC_GPU_HAVE_CUDA
#define BTRC_GPU_ROW_CUDA btrc_gpu_cuda_driver,
#else
#define BTRC_GPU_ROW_CUDA
#endif

#if BTRC_GPU_HAVE_WEBGPU
#define BTRC_GPU_ROW_WEBGPU btrc_gpu_webgpu_driver,
#else
#define BTRC_GPU_ROW_WEBGPU
#endif

#if BTRC_GPU_HAVE_D3D12
#define BTRC_GPU_ROW_D3D12 btrc_gpu_d3d12_driver,
#else
#define BTRC_GPU_ROW_D3D12
#endif

/* Vulkan on an Apple host exists only as a test tool (MoltenVK in the Darwin
 * dev shell): a build that defines BTRC_GPU_VULKAN_ON_APPLE and compiles the
 * Vulkan translation unit gets it as the last, never-default row. */
#if BTRC_GPU_HAVE_VULKAN && defined(BTRC_GPU_VULKAN_ON_APPLE)
#define BTRC_GPU_ROW_APPLE_VULKAN btrc_gpu_vulkan_driver,
#else
#define BTRC_GPU_ROW_APPLE_VULKAN
#endif

/* ---- Per-platform order: the first entry is the default -------------- */

#if defined(BTRC_GPU_NO_PLATFORM_BACKENDS)
#define BTRC_GPU_PLATFORM_BACKENDS
#elif defined(__APPLE__)
/* macOS and iOS: Metal. */
#define BTRC_GPU_PLATFORM_BACKENDS BTRC_GPU_ROW_METAL BTRC_GPU_ROW_APPLE_VULKAN
#elif defined(__ANDROID__)
/* Android: Vulkan. */
#define BTRC_GPU_PLATFORM_BACKENDS BTRC_GPU_ROW_VULKAN
#elif defined(__EMSCRIPTEN__)
/* A browser: WebGPU. */
#define BTRC_GPU_PLATFORM_BACKENDS BTRC_GPU_ROW_WEBGPU
#elif defined(_WIN32)
/* Windows: Direct3D 12, then Vulkan by explicit choice or when Direct3D 12
 * opens no device, then CUDA. */
#define BTRC_GPU_PLATFORM_BACKENDS BTRC_GPU_ROW_D3D12 BTRC_GPU_ROW_VULKAN BTRC_GPU_ROW_CUDA
#else
/* Linux: Vulkan, CUDA. */
#define BTRC_GPU_PLATFORM_BACKENDS BTRC_GPU_ROW_VULKAN BTRC_GPU_ROW_CUDA
#endif

typedef const BtrcGpuDriver* (*BtrcGpuBackendEntry)(void);

/* NULL-terminated, so a platform with no backend at all still has a valid
 * initializer. */
static const BtrcGpuBackendEntry btrc_gpu_platform_backends[] = {BTRC_GPU_PLATFORM_BACKENDS NULL};

#endif /* BTRC_GPU_BACKENDS_H */
