"""Wave G1 multi-GPU backend parity tests: portable C11 telemetry bridge, Vulkan non-blocking acquire/vsync, CUDA and Metal telemetry hooks, and cross-platform strict C11 builds."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from tests.harness.toolchains import C_COMPILE_TIMEOUT, HOST_C_COMPILERS
from tests.unit.python.gpu_cuda_fixtures import BACKEND as CUDA_BACKEND
from tests.unit.python.gpu_cuda_fixtures import StandInLibraries
from tests.unit.python.native_import_fixtures import apple_environment

ROOT = Path(__file__).resolve().parents[3]
GPU_RUNTIME = ROOT / "src" / "runtime" / "gpu"
STDLIB_GPU = ROOT / "src" / "stdlib" / "GPU"
VULKAN_DIR = STDLIB_GPU / "Vulkan"
VULKAN_DRIVER = VULKAN_DIR / "VulkanDriver.c"
VULKAN_SURFACE = VULKAN_DIR / "VulkanSurface.h"
CUDA_DRIVER = CUDA_BACKEND / "CudaDriver.c"
D3D12_DRIVER = ROOT / "src/stdlib/GPU/D3D12/D3D12Driver.c"
CUDA_API = CUDA_BACKEND / "CudaApi.h"
METAL_DRIVER = STDLIB_GPU / "Metal" / "MetalDriver.m"
STRICT_C11 = ("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror")


def _host_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    base = apple_environment() if sys.platform == "darwin" else dict(os.environ)
    if extra:
        base.update(extra)
    return base


def _asan_cc() -> str:
    if sys.platform == "darwin":
        return "/usr/bin/clang"
    for compiler in HOST_C_COMPILERS:
        if "clang" in Path(compiler).name:
            return compiler
    return HOST_C_COMPILERS[0]


def _run_cc(args: list[str], cwd: Path = ROOT, timeout: int = C_COMPILE_TIMEOUT) -> subprocess.CompletedProcess[str]:
    env = _host_env() if args and args[0] == "/usr/bin/clang" else None
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, check=False)


def test_gpu_telemetry_bridge_c11_multitu_and_thread_safety_asan(tmp_path: Path) -> None:
    """Exercise gpu_telemetry_bridge.h across two translation units under ASan+UBSan."""
    cc = _asan_cc()
    registrar_c = tmp_path / "registrar.c"
    emitter_c = tmp_path / "emitter.c"

    emitter_c.write_text(
        """
#include <stdbool.h>
#include <stdint.h>

#include "gpu_telemetry_bridge.h"

bool tu2_is_active(void) {
    return btrcGpuTelemetryIsActive();
}

void tu2_emit_all(uint64_t wait_ns, bool retried, uint64_t present_ns, uint64_t interval_ns,
                  uint64_t exec_ns, bool had_error, int32_t error_code, uint64_t bytes) {
    btrcGpuTelemetryEmitAcquire(wait_ns, retried);
    btrcGpuTelemetryEmitPresent(present_ns, interval_ns);
    btrcGpuTelemetryEmitExecution(exec_ns, had_error);
    btrcGpuTelemetryEmitError(error_code);
    btrcGpuTelemetryEmitMemory(bytes);
}
""",
        encoding="utf-8",
    )

    registrar_c.write_text(
        """
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "gpu_telemetry_bridge.h"

extern bool tu2_is_active(void);
extern void tu2_emit_all(uint64_t wait_ns, bool retried, uint64_t present_ns, uint64_t interval_ns,
                         uint64_t exec_ns, bool had_error, int32_t error_code, uint64_t bytes);

static atomic_uint_fast64_t g_acquire_calls = 0;
static atomic_uint_fast64_t g_acquire_retries = 0;
static atomic_uint_fast64_t g_acquire_last_wait = 0;
static atomic_uint_fast64_t g_present_calls = 0;
static atomic_uint_fast64_t g_present_last_ts = 0;
static atomic_uint_fast64_t g_present_last_interval = 0;
static atomic_uint_fast64_t g_exec_calls = 0;
static atomic_uint_fast64_t g_exec_errors = 0;
static atomic_uint_fast64_t g_exec_last_ns = 0;
static atomic_uint_fast64_t g_error_calls = 0;
static atomic_int_fast32_t g_error_last_code = 0;
static atomic_uint_fast64_t g_memory_calls = 0;
static atomic_uint_fast64_t g_memory_last_bytes = 0;
static atomic_uint_fast64_t g_alt_calls = 0;
static atomic_bool g_stop = false;

static void on_acquire(uint64_t wait_ns, bool retried) {
    atomic_fetch_add(&g_acquire_calls, 1u);
    if (retried) { atomic_fetch_add(&g_acquire_retries, 1u); }
    atomic_store(&g_acquire_last_wait, wait_ns);
}

static void on_present(uint64_t present_ns, uint64_t interval_ns) {
    atomic_fetch_add(&g_present_calls, 1u);
    atomic_store(&g_present_last_ts, present_ns);
    atomic_store(&g_present_last_interval, interval_ns);
}

static void on_exec(uint64_t gpu_exec_ns, bool had_error) {
    atomic_fetch_add(&g_exec_calls, 1u);
    if (had_error) { atomic_fetch_add(&g_exec_errors, 1u); }
    atomic_store(&g_exec_last_ns, gpu_exec_ns);
}

static void on_error(int32_t error_code) {
    atomic_fetch_add(&g_error_calls, 1u);
    atomic_store(&g_error_last_code, error_code);
}

static void on_memory(uint64_t allocated_bytes) {
    atomic_fetch_add(&g_memory_calls, 1u);
    atomic_store(&g_memory_last_bytes, allocated_bytes);
}

static void alt_acquire(uint64_t wait_ns, bool retried) {
    (void)wait_ns;
    (void)retried;
    atomic_fetch_add(&g_alt_calls, 1u);
}

static const BtrcGpuTelemetryHooks k_full_hooks = {
    .record_acquire = on_acquire,
    .record_present = on_present,
    .record_execution = on_exec,
    .record_error = on_error,
    .record_memory = on_memory,
};

static const BtrcGpuTelemetryHooks k_partial_hooks = {
    .record_acquire = on_acquire,
    .record_present = NULL,
    .record_execution = NULL,
    .record_error = NULL,
    .record_memory = on_memory,
};

static const BtrcGpuTelemetryHooks k_alt_hooks = {
    .record_acquire = alt_acquire,
    .record_present = on_present,
    .record_execution = on_exec,
    .record_error = on_error,
    .record_memory = on_memory,
};

static void* emitter_worker(void* arg) {
    (void)arg;
    for (uint64_t i = 0; i < 4000u && !atomic_load(&g_stop); i++) {
        tu2_emit_all(i, (i & 1u) != 0u, 1000u + i, 16u, 500u + i, (i & 7u) == 0u, 6, 4096u * (i & 15u));
    }
    return NULL;
}

static void* toggler_worker(void* arg) {
    (void)arg;
    for (uint32_t i = 0; i < 2000u; i++) {
        btrcGpuTelemetryRegister(&k_full_hooks);
        btrcGpuTelemetryClear();
        btrcGpuTelemetryRegister(&k_alt_hooks);
        btrcGpuTelemetryClear();
    }
    return NULL;
}

int main(void) {
    /* 1. Unregistered fast path: NULL across both translation units. */
    assert(!btrcGpuTelemetryIsActive());
    assert(!tu2_is_active());
    assert(btrcGpuTelemetryGet() == NULL);
    tu2_emit_all(123u, true, 1000u, 16u, 555u, true, 9, 8192u);
    assert(atomic_load(&g_acquire_calls) == 0u);
    assert(atomic_load(&g_present_calls) == 0u);
    assert(atomic_load(&g_exec_calls) == 0u);
    assert(atomic_load(&g_error_calls) == 0u);
    assert(atomic_load(&g_memory_calls) == 0u);

    /* 2. Partial hooks tolerate NULL callbacks. */
    btrcGpuTelemetryRegister(&k_partial_hooks);
    assert(btrcGpuTelemetryIsActive());
    assert(tu2_is_active());
    tu2_emit_all(77u, false, 2000u, 33u, 999u, false, 4, 16384u);
    assert(atomic_load(&g_acquire_calls) == 1u);
    assert(atomic_load(&g_acquire_last_wait) == 77u);
    assert(atomic_load(&g_acquire_retries) == 0u);
    assert(atomic_load(&g_present_calls) == 0u);
    assert(atomic_load(&g_exec_calls) == 0u);
    assert(atomic_load(&g_error_calls) == 0u);
    assert(atomic_load(&g_memory_calls) == 1u);
    assert(atomic_load(&g_memory_last_bytes) == 16384u);

    /* 3. Full hooks record every field across translation units. */
    btrcGpuTelemetryRegister(&k_full_hooks);
    tu2_emit_all(420u, true, 9000000u, 16666667u, 250000u, true, 6, 65536u);
    assert(atomic_load(&g_acquire_calls) == 2u);
    assert(atomic_load(&g_acquire_retries) == 1u);
    assert(atomic_load(&g_acquire_last_wait) == 420u);
    assert(atomic_load(&g_present_calls) == 1u);
    assert(atomic_load(&g_present_last_ts) == 9000000u);
    assert(atomic_load(&g_present_last_interval) == 16666667u);
    assert(atomic_load(&g_exec_calls) == 1u);
    assert(atomic_load(&g_exec_errors) == 1u);
    assert(atomic_load(&g_exec_last_ns) == 250000u);
    assert(atomic_load(&g_error_calls) == 1u);
    assert(atomic_load(&g_error_last_code) == 6);
    assert(atomic_load(&g_memory_calls) == 2u);
    assert(atomic_load(&g_memory_last_bytes) == 65536u);

    /* 4. Clear stops delivery immediately. */
    btrcGpuTelemetryClear();
    assert(!btrcGpuTelemetryIsActive());
    assert(!tu2_is_active());
    tu2_emit_all(999u, true, 12345u, 678u, 111u, true, 10, 99999u);
    assert(atomic_load(&g_acquire_calls) == 2u);
    assert(atomic_load(&g_present_calls) == 1u);
    assert(atomic_load(&g_exec_calls) == 1u);
    assert(atomic_load(&g_error_calls) == 1u);
    assert(atomic_load(&g_memory_calls) == 2u);

    /* 5. Concurrent register/clear/re-register and emit under ASan+UBSan. */
    pthread_t emitters[4];
    pthread_t togglers[2];
    for (int i = 0; i < 4; i++) { assert(pthread_create(&emitters[i], NULL, emitter_worker, NULL) == 0); }
    for (int i = 0; i < 2; i++) { assert(pthread_create(&togglers[i], NULL, toggler_worker, NULL) == 0); }
    for (int i = 0; i < 2; i++) { assert(pthread_join(togglers[i], NULL) == 0); }
    atomic_store(&g_stop, true);
    for (int i = 0; i < 4; i++) { assert(pthread_join(emitters[i], NULL) == 0); }
    btrcGpuTelemetryClear();
    assert(!btrcGpuTelemetryIsActive());
    assert(atomic_load(&g_acquire_calls) + atomic_load(&g_alt_calls) >= 2u);

    printf("PASS_BRIDGE_MULTITU_ASAN\\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "bridge_test"
    built = _run_cc(
        [
            cc,
            *STRICT_C11,
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-g",
            "-O1",
            "-pthread",
            f"-I{GPU_RUNTIME}",
            str(registrar_c),
            str(emitter_c),
            "-o",
            str(exe),
        ]
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run(
        [str(exe)],
        cwd=ROOT,
        env=_host_env({"ASAN_OPTIONS": "halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1"}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "PASS_BRIDGE_MULTITU_ASAN" in run.stdout


def test_vulkan_nonblocking_acquire_vsync_and_telemetry_asan(tmp_path: Path) -> None:
    """Verify Vulkan non-blocking AcquireNextImageKHR (timeout=0), vsync parity, swapchain recreate without semaphore leaks, and full telemetry hooks."""
    surface_src = VULKAN_SURFACE.read_text(encoding="utf-8")
    assert "1000000000ull" not in surface_src, "VulkanSurface.h must not block for 1 second in AcquireNextImageKHR"

    cc = _asan_cc()
    test_c = tmp_path / "vk_parity_asan.c"
    test_c.write_text(
        """
#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "VulkanDriver.c"

/* ------------------------------------------------------------------ */
/* Mock Vulkan device and swapchain driver                            */
/* ------------------------------------------------------------------ */

static VkResult g_next_acquire_result = VK_SUCCESS;
static uint32_t g_next_acquire_image = 0u;
static uint64_t g_last_acquire_timeout = UINT64_MAX;
static uint32_t g_acquire_call_count = 0u;

static VkResult g_next_present_result = VK_SUCCESS;
static uint32_t g_present_call_count = 0u;

static VkResult g_next_submit_result = VK_SUCCESS;
static uint64_t g_timeline_completed = 0u;
static bool g_auto_complete_timeline = true;

static int g_live_semaphores = 0;
static int g_live_swapchains = 0;
static int g_live_command_pools = 0;
static uint64_t g_next_handle_id = 100u;
static VkPresentModeKHR g_last_swapchain_present_mode = VK_PRESENT_MODE_IMMEDIATE_KHR;

static VkResult VKAPI_CALL mock_device_wait_idle(VkDevice d) { (void)d; return VK_SUCCESS; }

static VkResult VKAPI_CALL mock_get_caps(VkPhysicalDevice p, VkSurfaceKHR s, VkSurfaceCapabilitiesKHR* caps) {
    (void)p; (void)s;
    memset(caps, 0, sizeof *caps);
    caps->minImageCount = 2u;
    caps->maxImageCount = 4u;
    caps->currentExtent = (VkExtent2D){320u, 240u};
    caps->minImageExtent = (VkExtent2D){1u, 1u};
    caps->maxImageExtent = (VkExtent2D){4096u, 4096u};
    caps->currentTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR;
    caps->supportedCompositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
    caps->supportedUsageFlags = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_get_formats(VkPhysicalDevice p, VkSurfaceKHR s, uint32_t* count, VkSurfaceFormatKHR* fmts) {
    (void)p; (void)s;
    /* The driver counts the formats first, as vkGetPhysicalDeviceSurfaceFormatsKHR allows. */
    if (fmts == NULL) { *count = 1u; return VK_SUCCESS; }
    assert(*count >= 1u);
    fmts[0] = (VkSurfaceFormatKHR){VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR};
    *count = 1u;
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_get_present_modes(VkPhysicalDevice p, VkSurfaceKHR s, uint32_t* count, VkPresentModeKHR* modes) {
    (void)p; (void)s;
    assert(*count >= 3u);
    modes[0] = VK_PRESENT_MODE_IMMEDIATE_KHR;
    modes[1] = VK_PRESENT_MODE_MAILBOX_KHR;
    modes[2] = VK_PRESENT_MODE_FIFO_KHR;
    *count = 3u;
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_create_swapchain(VkDevice d, const VkSwapchainCreateInfoKHR* info, const VkAllocationCallbacks* a, VkSwapchainKHR* sc) {
    (void)d; (void)a;
    g_last_swapchain_present_mode = info->presentMode;
    g_live_swapchains++;
    *sc = (VkSwapchainKHR)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}

static void VKAPI_CALL mock_destroy_swapchain(VkDevice d, VkSwapchainKHR sc, const VkAllocationCallbacks* a) {
    (void)d; (void)a;
    if (sc != VK_NULL_HANDLE) { g_live_swapchains--; }
}

static VkResult VKAPI_CALL mock_get_swapchain_images(VkDevice d, VkSwapchainKHR sc, uint32_t* count, VkImage* images) {
    (void)d; (void)sc;
    assert(*count >= 3u);
    *count = 3u;
    for (uint32_t i = 0; i < 3u; i++) {
        images[i] = (VkImage)(uintptr_t)(1000u + i);
    }
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_create_semaphore(VkDevice d, const VkSemaphoreCreateInfo* info, const VkAllocationCallbacks* a, VkSemaphore* sem) {
    (void)d; (void)info; (void)a;
    g_live_semaphores++;
    *sem = (VkSemaphore)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}

static void VKAPI_CALL mock_destroy_semaphore(VkDevice d, VkSemaphore sem, const VkAllocationCallbacks* a) {
    (void)d; (void)a;
    if (sem != VK_NULL_HANDLE) { g_live_semaphores--; }
}

static VkResult VKAPI_CALL mock_create_image_view(VkDevice d, const VkImageViewCreateInfo* info, const VkAllocationCallbacks* a, VkImageView* view) {
    (void)d; (void)info; (void)a;
    *view = (VkImageView)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}

static void VKAPI_CALL mock_destroy_image_view(VkDevice d, VkImageView view, const VkAllocationCallbacks* a) {
    (void)d; (void)view; (void)a;
}

static VkResult VKAPI_CALL mock_acquire_next_image(VkDevice d, VkSwapchainKHR sc, uint64_t timeout, VkSemaphore sem, VkFence fence, uint32_t* idx) {
    (void)d; (void)sc; (void)sem; (void)fence;
    g_acquire_call_count++;
    g_last_acquire_timeout = timeout;
    if (g_next_acquire_result == VK_SUCCESS || g_next_acquire_result == VK_SUBOPTIMAL_KHR) {
        *idx = g_next_acquire_image;
        g_next_acquire_image = (g_next_acquire_image + 1u) % 3u;
    }
    return g_next_acquire_result;
}

static VkResult VKAPI_CALL mock_create_command_pool(VkDevice d, const VkCommandPoolCreateInfo* info, const VkAllocationCallbacks* a, VkCommandPool* pool) {
    (void)d; (void)info; (void)a;
    g_live_command_pools++;
    *pool = (VkCommandPool)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_reset_command_pool(VkDevice d, VkCommandPool pool, VkCommandPoolResetFlags flags) {
    (void)d; (void)pool; (void)flags;
    return VK_SUCCESS;
}

static void VKAPI_CALL mock_destroy_command_pool(VkDevice d, VkCommandPool pool, const VkAllocationCallbacks* a) {
    (void)d; (void)a;
    if (pool != VK_NULL_HANDLE) { g_live_command_pools--; }
}

static VkResult VKAPI_CALL mock_allocate_command_buffers(VkDevice d, const VkCommandBufferAllocateInfo* info, VkCommandBuffer* bufs) {
    (void)d; (void)info;
    *bufs = (VkCommandBuffer)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_begin_command_buffer(VkCommandBuffer cb, const VkCommandBufferBeginInfo* info) {
    (void)cb; (void)info;
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_end_command_buffer(VkCommandBuffer cb) {
    (void)cb;
    return VK_SUCCESS;
}

static void VKAPI_CALL mock_cmd_pipeline_barrier(VkCommandBuffer cb, VkPipelineStageFlags s, VkPipelineStageFlags d, VkDependencyFlags f,
                                                 uint32_t mc, const VkMemoryBarrier* m, uint32_t bc, const VkBufferMemoryBarrier* b,
                                                 uint32_t ic, const VkImageMemoryBarrier* im) {
    (void)cb; (void)s; (void)d; (void)f; (void)mc; (void)m; (void)bc; (void)b; (void)ic; (void)im;
}

static VkResult VKAPI_CALL mock_queue_submit(VkQueue q, uint32_t count, const VkSubmitInfo* submits, VkFence fence) {
    (void)q; (void)fence;
    if (g_next_submit_result != VK_SUCCESS) { return g_next_submit_result; }
    if (g_auto_complete_timeline && count > 0u && submits[0].pNext != NULL) {
        const VkTimelineSemaphoreSubmitInfo* ts = (const VkTimelineSemaphoreSubmitInfo*)submits[0].pNext;
        if (ts->signalSemaphoreValueCount > 0u && ts->pSignalSemaphoreValues[0] > g_timeline_completed) {
            g_timeline_completed = ts->pSignalSemaphoreValues[0];
        }
    }
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_queue_present(VkQueue q, const VkPresentInfoKHR* info) {
    (void)q; (void)info;
    g_present_call_count++;
    return g_next_present_result;
}

static VkResult VKAPI_CALL mock_get_semaphore_counter(VkDevice d, VkSemaphore sem, uint64_t* value) {
    (void)d; (void)sem;
    *value = g_timeline_completed;
    return VK_SUCCESS;
}

static VkResult VKAPI_CALL mock_wait_semaphores(VkDevice d, const VkSemaphoreWaitInfo* info, uint64_t timeout) {
    (void)d; (void)timeout;
    if (info->semaphoreCount > 0u && g_timeline_completed >= info->pValues[0]) {
        return VK_SUCCESS;
    }
    return VK_TIMEOUT;
}

static VkDeviceSize g_mock_buf_req_size = 4096u;
static VkDeviceSize g_mock_img_req_size = 8192u;

static VkResult VKAPI_CALL mock_create_buffer(VkDevice d, const VkBufferCreateInfo* info, const VkAllocationCallbacks* a, VkBuffer* buf) {
    (void)d; (void)a;
    g_mock_buf_req_size = info->size;
    *buf = (VkBuffer)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}
static void VKAPI_CALL mock_destroy_buffer(VkDevice d, VkBuffer b, const VkAllocationCallbacks* a) { (void)d; (void)b; (void)a; }
static void VKAPI_CALL mock_get_buf_reqs(VkDevice d, VkBuffer b, VkMemoryRequirements* r) {
    (void)d; (void)b;
    r->size = g_mock_buf_req_size;
    r->alignment = 256u;
    r->memoryTypeBits = 1u;
}
static VkResult VKAPI_CALL mock_create_image(VkDevice d, const VkImageCreateInfo* info, const VkAllocationCallbacks* a, VkImage* img) {
    (void)d; (void)info; (void)a;
    *img = (VkImage)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}
static void VKAPI_CALL mock_destroy_image(VkDevice d, VkImage i, const VkAllocationCallbacks* a) { (void)d; (void)i; (void)a; }
static void VKAPI_CALL mock_get_img_reqs(VkDevice d, VkImage i, VkMemoryRequirements* r) {
    (void)d; (void)i;
    r->size = g_mock_img_req_size;
    r->alignment = 256u;
    r->memoryTypeBits = 1u;
}
static VkResult VKAPI_CALL mock_alloc_mem(VkDevice d, const VkMemoryAllocateInfo* info, const VkAllocationCallbacks* a, VkDeviceMemory* m) {
    (void)d; (void)info; (void)a;
    *m = (VkDeviceMemory)(uintptr_t)(++g_next_handle_id);
    return VK_SUCCESS;
}
static void VKAPI_CALL mock_free_mem(VkDevice d, VkDeviceMemory m, const VkAllocationCallbacks* a) { (void)d; (void)m; (void)a; }
static VkResult VKAPI_CALL mock_bind_buf(VkDevice d, VkBuffer b, VkDeviceMemory m, VkDeviceSize o) { (void)d; (void)b; (void)m; (void)o; return VK_SUCCESS; }
static VkResult VKAPI_CALL mock_bind_img(VkDevice d, VkImage i, VkDeviceMemory m, VkDeviceSize o) { (void)d; (void)i; (void)m; (void)o; return VK_SUCCESS; }
static VkResult VKAPI_CALL mock_map_mem(VkDevice d, VkDeviceMemory m, VkDeviceSize o, VkDeviceSize s, VkMemoryMapFlags f, void** p) {
    (void)d; (void)m; (void)o; (void)s; (void)f;
    static uint8_t dummy[16];
    *p = dummy;
    return VK_SUCCESS;
}
static void VKAPI_CALL mock_destroy_surface(VkInstance i, VkSurfaceKHR s, const VkAllocationCallbacks* a) { (void)i; (void)s; (void)a; }

/* ------------------------------------------------------------------ */
/* Telemetry capture                                                  */
/* ------------------------------------------------------------------ */

static uint32_t g_tel_acquire_count = 0u;
static uint32_t g_tel_acquire_retries = 0u;
static bool g_tel_last_retried = false;
static uint32_t g_tel_present_count = 0u;
static uint64_t g_tel_present_ts[8];
static uint64_t g_tel_present_interval[8];
static uint32_t g_tel_exec_count = 0u;
static uint32_t g_tel_exec_errors = 0u;
static uint32_t g_tel_error_count = 0u;
static int32_t g_tel_last_error = 0;
static uint32_t g_tel_memory_count = 0u;
static uint64_t g_tel_last_memory = 0u;

static void tel_acquire(uint64_t wait_ns, bool retried) {
    (void)wait_ns;
    g_tel_acquire_count++;
    if (retried) { g_tel_acquire_retries++; }
    g_tel_last_retried = retried;
}

static void tel_present(uint64_t present_ns, uint64_t interval_ns) {
    if (g_tel_present_count < 8u) {
        g_tel_present_ts[g_tel_present_count] = present_ns;
        g_tel_present_interval[g_tel_present_count] = interval_ns;
    }
    g_tel_present_count++;
}

static void tel_exec(uint64_t exec_ns, bool had_error) {
    (void)exec_ns;
    g_tel_exec_count++;
    if (had_error) { g_tel_exec_errors++; }
}

static void tel_error(int32_t code) {
    g_tel_error_count++;
    g_tel_last_error = code;
}

static void tel_memory(uint64_t bytes) {
    g_tel_memory_count++;
    g_tel_last_memory = bytes;
}

static const BtrcGpuTelemetryHooks k_hooks = {
    .record_acquire = tel_acquire,
    .record_present = tel_present,
    .record_execution = tel_exec,
    .record_error = tel_error,
    .record_memory = tel_memory,
};

int main(void) {
    /* 1. Verify present-mode vsync parity table directly. */
    const VkPresentModeKHR allModes[3] = {VK_PRESENT_MODE_IMMEDIATE_KHR, VK_PRESENT_MODE_MAILBOX_KHR, VK_PRESENT_MODE_FIFO_KHR};
    const VkPresentModeKHR mailboxOnly[2] = {VK_PRESENT_MODE_MAILBOX_KHR, VK_PRESENT_MODE_FIFO_KHR};
    const VkPresentModeKHR fifoOnly[1] = {VK_PRESENT_MODE_FIFO_KHR};
    assert(bvk_present_mode(allModes, 3u, BTRC_GPU_PRESENT_VSYNC) == VK_PRESENT_MODE_FIFO_KHR);
    assert(bvk_present_mode(allModes, 3u, BTRC_GPU_PRESENT_IMMEDIATE) == VK_PRESENT_MODE_IMMEDIATE_KHR);
    assert(bvk_present_mode(mailboxOnly, 2u, BTRC_GPU_PRESENT_IMMEDIATE) == VK_PRESENT_MODE_MAILBOX_KHR);
    assert(bvk_present_mode(fifoOnly, 1u, BTRC_GPU_PRESENT_IMMEDIATE) == VK_PRESENT_MODE_FIFO_KHR);

    /* Wire mock instance and device. */
    memset(&bvk, 0, sizeof bvk);
    bvk.GetPhysicalDeviceSurfaceCapabilitiesKHR = mock_get_caps;
    bvk.GetPhysicalDeviceSurfaceFormatsKHR = mock_get_formats;
    bvk.GetPhysicalDeviceSurfacePresentModesKHR = mock_get_present_modes;
    bvk.DestroySurfaceKHR = mock_destroy_surface;

    BtrcGpuDevice device;
    memset(&device, 0, sizeof device);
    device.device = (VkDevice)(uintptr_t)1u;
    device.queue = (VkQueue)(uintptr_t)2u;
    device.timeline = (VkSemaphore)(uintptr_t)3u;
    device.hasTimeline = true;
    device.swapchains = true;
    atomic_init(&device.submitted, 0u);
    atomic_init(&device.completed, 0u);
    atomic_init(&device.allocatedBytes, 0u);
    atomic_init(&device.lost, false);
    device.memory.memoryTypeCount = 1u;
    device.memory.memoryTypes[0].propertyFlags = VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    device.vk.DeviceWaitIdle = mock_device_wait_idle;
    device.vk.CreateSwapchainKHR = mock_create_swapchain;
    device.vk.DestroySwapchainKHR = mock_destroy_swapchain;
    device.vk.GetSwapchainImagesKHR = mock_get_swapchain_images;
    device.vk.CreateSemaphore = mock_create_semaphore;
    device.vk.DestroySemaphore = mock_destroy_semaphore;
    device.vk.CreateImageView = mock_create_image_view;
    device.vk.DestroyImageView = mock_destroy_image_view;
    device.vk.AcquireNextImageKHR = mock_acquire_next_image;
    device.vk.CreateCommandPool = mock_create_command_pool;
    device.vk.ResetCommandPool = mock_reset_command_pool;
    device.vk.DestroyCommandPool = mock_destroy_command_pool;
    device.vk.AllocateCommandBuffers = mock_allocate_command_buffers;
    device.vk.BeginCommandBuffer = mock_begin_command_buffer;
    device.vk.EndCommandBuffer = mock_end_command_buffer;
    device.vk.CmdPipelineBarrier = mock_cmd_pipeline_barrier;
    device.vk.QueueSubmit = mock_queue_submit;
    device.vk.QueuePresentKHR = mock_queue_present;
    device.vk.GetSemaphoreCounterValue = mock_get_semaphore_counter;
    device.vk.WaitSemaphores = mock_wait_semaphores;
    device.vk.CreateBuffer = mock_create_buffer;
    device.vk.DestroyBuffer = mock_destroy_buffer;
    device.vk.GetBufferMemoryRequirements = mock_get_buf_reqs;
    device.vk.CreateImage = mock_create_image;
    device.vk.DestroyImage = mock_destroy_image;
    device.vk.GetImageMemoryRequirements = mock_get_img_reqs;
    device.vk.AllocateMemory = mock_alloc_mem;
    device.vk.FreeMemory = mock_free_mem;
    device.vk.BindBufferMemory = mock_bind_buf;
    device.vk.BindImageMemory = mock_bind_img;
    device.vk.MapMemory = mock_map_mem;

    btrcGpuTelemetryRegister(&k_hooks);

    /* 2. Configure swapchain with default VSYNC -> must select FIFO. */
    BtrcGpuSurface* surface = (BtrcGpuSurface*)calloc(1u, sizeof *surface);
    assert(surface != NULL);
    surface->device = &device;
    surface->surface = (VkSurfaceKHR)(uintptr_t)4u;

    BtrcGpuSurfaceConfiguration cfg = {.width = 320u, .height = 240u, .format = BTRC_GPU_FORMAT_BGRA8_UNORM, .presentMode = BTRC_GPU_PRESENT_VSYNC, .colorSpace = BTRC_GPU_COLOR_SPACE_DEFAULT};
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    assert(bvk_surface_configure(surface, &cfg, &err));
    assert(g_last_swapchain_present_mode == VK_PRESENT_MODE_FIFO_KHR);
    assert(surface->presentMode == VK_PRESENT_MODE_FIFO_KHR);
    assert(g_live_swapchains == 1);
    assert(g_live_semaphores == 6);

    /* 3. Non-blocking acquire: VK_TIMEOUT -> timeout == 0, immediate BTRC_GPU_SURFACE_RETRY. */
    BtrcGpuSurfaceFrame frame;
    memset(&frame, 0, sizeof frame);
    g_next_acquire_result = VK_TIMEOUT;
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(g_last_acquire_timeout == 0ull);
    assert(err.status == BTRC_GPU_SURFACE_RETRY);
    assert(err.status == BTRC_GPU_TIMEOUT);
    assert(g_tel_acquire_count == 1u);
    assert(g_tel_acquire_retries == 1u);
    assert(g_tel_last_retried == true);
    assert(g_tel_error_count == 0u);
    assert(!surface->holding);

    /* 4. Non-blocking acquire: VK_NOT_READY -> timeout == 0, immediate BTRC_GPU_SURFACE_RETRY. */
    g_next_acquire_result = VK_NOT_READY;
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(g_last_acquire_timeout == 0ull);
    assert(err.status == BTRC_GPU_SURFACE_RETRY);
    assert(g_tel_acquire_count == 2u);
    assert(g_tel_acquire_retries == 2u);
    assert(g_tel_last_retried == true);
    assert(g_tel_error_count == 0u);

    /* 5. Two successful acquire -> present -> submit -> wait frames record acquire, present interval, and single execution. */
    g_next_acquire_result = VK_SUCCESS;
    g_next_present_result = VK_SUCCESS;
    for (int f = 0; f < 2; f++) {
        assert(bvk_surface_acquire(surface, &frame, &err));
        assert(g_last_acquire_timeout == 0ull);
        assert(g_tel_last_retried == false);
        BtrcGpuBatch* batch = bvk_batch_begin(&device, &err);
        assert(batch != NULL);
        assert(bvk_batch_present(batch, surface, &err));
        BtrcGpuFence* fence = bvk_batch_submit(batch, &err);
        assert(fence != NULL);
        assert(bvk_fence_wait(fence, 1000000ull, &err) == BTRC_GPU_FENCE_SIGNALED);
        bvk_fence_destroy(fence);
        /* Retiring the completed batch must not double-count execution. */
        bvk_collect(&device);
    }
    assert(g_tel_present_count == 2u);
    assert(g_tel_present_ts[0] > 0ull);
    assert(g_tel_present_interval[0] == 0ull);
    assert(g_tel_present_ts[1] >= g_tel_present_ts[0]);
    assert(g_tel_present_interval[1] == g_tel_present_ts[1] - g_tel_present_ts[0]);
    assert(g_tel_exec_count == 2u);
    assert(g_tel_exec_errors == 0u);

    /* 6. In-flight semaphore backpressure: when all 3 acquire semaphores are in flight, 4th acquire retries without calling AcquireNextImageKHR. */
    g_auto_complete_timeline = false;
    BtrcGpuFence* inflight[3] = {NULL, NULL, NULL};
    for (int f = 0; f < 3; f++) {
        assert(bvk_surface_acquire(surface, &frame, &err));
        BtrcGpuBatch* batch = bvk_batch_begin(&device, &err);
        assert(batch != NULL);
        assert(bvk_batch_present(batch, surface, &err));
        inflight[f] = bvk_batch_submit(batch, &err);
        assert(inflight[f] != NULL);
    }
    uint32_t callsBeforeBusy = g_acquire_call_count;
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(err.status == BTRC_GPU_SURFACE_RETRY);
    assert(g_acquire_call_count == callsBeforeBusy);
    assert(g_tel_last_retried == true);

    /* Advance timeline so in-flight frames complete and clean up. */
    g_timeline_completed = atomic_load(&device.submitted);
    g_auto_complete_timeline = true;
    for (int f = 0; f < 3; f++) {
        assert(bvk_fence_wait(inflight[f], 1000000ull, &err) == BTRC_GPU_FENCE_SIGNALED);
        bvk_fence_destroy(inflight[f]);
    }
    bvk_collect(&device);
    assert(g_tel_exec_count == 5u);

    /* 7. VK_SUBOPTIMAL_KHR marks swapchain outdated; next acquire triggers clean reconfigure without semaphore leaks.
     * A swapchain a resize outdated is recreated: each acquire that reports it counts a
     * drawable retry and no GPU error (cases 7 to 9b). */
    uint32_t resizeErrors = g_tel_error_count;
    uint32_t resizeRetries = g_tel_acquire_retries;
    g_next_acquire_result = VK_SUBOPTIMAL_KHR;
    assert(bvk_surface_acquire(surface, &frame, &err));
    assert(surface->outdated == true);
    bvk_surface_discard(surface);
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(err.status == BTRC_GPU_SURFACE_OUTDATED);
    assert(g_tel_last_retried == true);
    assert(g_tel_acquire_retries == resizeRetries + 1u);
    assert(g_tel_error_count == resizeErrors);
    assert(bvk_surface_configure(surface, &cfg, &err));
    assert(!surface->outdated);
    assert(g_live_swapchains == 1);
    assert(g_live_semaphores == 6);

    /* 8. VK_ERROR_OUT_OF_DATE_KHR triggers immediate outdated status & reconfigure with zero leaks. */
    g_next_acquire_result = VK_ERROR_OUT_OF_DATE_KHR;
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(err.status == BTRC_GPU_SURFACE_OUTDATED);
    assert(surface->outdated == true);
    assert(g_tel_acquire_retries == resizeRetries + 2u);
    assert(g_tel_error_count == resizeErrors);
    assert(bvk_surface_configure(surface, &cfg, &err));
    assert(g_live_swapchains == 1);
    assert(g_live_semaphores == 6);

    /* 9. QueuePresentKHR returning VK_SUBOPTIMAL_KHR marks swapchain outdated for the next frame. */
    g_next_acquire_result = VK_SUCCESS;
    g_next_present_result = VK_SUBOPTIMAL_KHR;
    assert(bvk_surface_acquire(surface, &frame, &err));
    BtrcGpuBatch* suboptBatch = bvk_batch_begin(&device, &err);
    assert(suboptBatch != NULL);
    assert(bvk_batch_present(suboptBatch, surface, &err));
    BtrcGpuFence* suboptFence = bvk_batch_submit(suboptBatch, &err);
    assert(suboptFence != NULL);
    assert(surface->outdated == true);
    assert(bvk_fence_wait(suboptFence, 1000000ull, &err) == BTRC_GPU_FENCE_SIGNALED);
    bvk_fence_destroy(suboptFence);
    bvk_collect(&device);
    assert(g_tel_error_count == resizeErrors);
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(err.status == BTRC_GPU_SURFACE_OUTDATED);
    assert(g_tel_acquire_retries == resizeRetries + 3u);
    assert(g_tel_error_count == resizeErrors);
    assert(bvk_surface_configure(surface, &cfg, &err));

    /* 9b. QueuePresentKHR returning VK_ERROR_OUT_OF_DATE_KHR after a resize drops the frame,
     * marks the swapchain outdated and counts no GPU error; the next acquire is a retry. */
    g_next_present_result = VK_ERROR_OUT_OF_DATE_KHR;
    assert(bvk_surface_acquire(surface, &frame, &err));
    BtrcGpuBatch* staleBatch = bvk_batch_begin(&device, &err);
    assert(staleBatch != NULL);
    assert(bvk_batch_present(staleBatch, surface, &err));
    BtrcGpuFence* staleFence = bvk_batch_submit(staleBatch, &err);
    assert(staleFence != NULL);
    assert(surface->outdated == true);
    assert(bvk_fence_wait(staleFence, 1000000ull, &err) == BTRC_GPU_FENCE_SIGNALED);
    bvk_fence_destroy(staleFence);
    bvk_collect(&device);
    assert(g_tel_error_count == resizeErrors);
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(err.status == BTRC_GPU_SURFACE_OUTDATED);
    assert(g_tel_acquire_retries == resizeRetries + 4u);
    assert(g_tel_error_count == resizeErrors);
    g_next_present_result = VK_SUCCESS;
    assert(bvk_surface_configure(surface, &cfg, &err));

    /* 9c. A lost surface is still a GPU error. */
    g_next_acquire_result = VK_ERROR_SURFACE_LOST_KHR;
    memset(&err, 0, sizeof err);
    assert(!bvk_surface_acquire(surface, &frame, &err));
    assert(err.status == BTRC_GPU_SURFACE_LOST);
    assert(g_tel_error_count == resizeErrors + 1u);
    assert(g_tel_last_error == (int32_t)BTRC_GPU_SURFACE_LOST);
    g_next_acquire_result = VK_SUCCESS;
    assert(bvk_surface_configure(surface, &cfg, &err));
    assert(g_live_swapchains == 1);
    assert(g_live_semaphores == 6);

    /* 10. Memory allocation/free telemetry tracks exact live allocated Vulkan device bytes. */
    BtrcGpuBufferDescriptor bufDesc = {.size = 4096u, .usage = BTRC_GPU_BUFFER_STORAGE, .storage = BTRC_GPU_STORAGE_DEVICE, .label = "vram"};
    BtrcGpuBuffer* buf = bvk_buffer_create(&device, &bufDesc, &err);
    assert(buf != NULL);
    assert(atomic_load(&device.allocatedBytes) == 4096u);
    assert(g_tel_last_memory == 4096u);

    BtrcGpuTextureDescriptor texDesc = {
        .dimension = BTRC_GPU_TEXTURE_2D,
        .format = BTRC_GPU_FORMAT_RGBA8_UNORM,
        .width = 64u,
        .height = 32u,
        .depthOrLayers = 1u,
        .mipLevels = 1u,
        .sampleCount = 1u,
        .usage = BTRC_GPU_TEXTURE_SAMPLED,
        .label = "vram_tex",
    };
    BtrcGpuTexture* tex = bvk_texture_create(&device, &texDesc, &err);
    assert(tex != NULL);
    assert(atomic_load(&device.allocatedBytes) == 4096u + 8192u);
    assert(g_tel_last_memory == 4096u + 8192u);

    bvk_texture_destroy(tex);
    assert(atomic_load(&device.allocatedBytes) == 4096u);
    assert(g_tel_last_memory == 4096u);

    bvk_buffer_destroy(buf);
    assert(atomic_load(&device.allocatedBytes) == 0u);
    assert(g_tel_last_memory == 0u);

    /* Clean up swapchain and device pools; verify zero leaks. */
    bvk_surface_destroy(surface);
    assert(g_live_swapchains == 0);
    assert(g_live_semaphores == 0);
    for (uint32_t i = 0; i < device.freeCommandPoolCount; i++) {
        device.vk.DestroyCommandPool(device.device, device.freeCommandPools[i], NULL);
    }
    free(device.freeCommandPools);
    assert(g_live_command_pools == 0);

    btrcGpuTelemetryClear();
    printf("PASS_VULKAN_PARITY_ASAN\\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "vk_parity_asan"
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
            "-g",
            "-O1",
            "-pthread",
            f"-I{GPU_RUNTIME}",
            f"-I{VULKAN_DIR}",
            str(test_c),
            str(GPU_RUNTIME / "btrc_gpu_spirv_fuse.c"),
            "-o",
            str(exe),
        ]
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run(
        [str(exe)],
        cwd=ROOT,
        env=_host_env({"ASAN_OPTIONS": "halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1"}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "PASS_VULKAN_PARITY_ASAN" in run.stdout


def test_cuda_driver_telemetry_hooks_and_strict_c11(tmp_path: Path) -> None:
    """Verify CUDA driver telemetry hooks (execution latency, errors, live VRAM) against the stand-in libcuda across translation units."""
    cuda_api_src = CUDA_API.read_text(encoding="utf-8")
    cuda_driver_src = CUDA_DRIVER.read_text(encoding="utf-8")
    assert "cuEventElapsedTime" in cuda_api_src
    assert "btrcGpuTelemetryEmitExecution" in cuda_driver_src
    assert "btrcGpuTelemetryEmitError" in cuda_driver_src
    assert "btrcGpuTelemetryEmitMemory" in cuda_driver_src

    compiler = HOST_C_COMPILERS[0]
    stand_in = StandInLibraries(tmp_path / "standin", compiler)

    probe_c = tmp_path / "cuda_telemetry_probe.c"
    probe_c.write_text(
        """
#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "btrc_gpu_driver.h"
#include "gpu_telemetry_bridge.h"

static atomic_uint_fast64_t g_exec_count = 0;
static atomic_uint_fast64_t g_exec_errors = 0;
static atomic_uint_fast64_t g_error_count = 0;
static atomic_int_fast32_t g_last_error = 0;
static atomic_uint_fast64_t g_mem_count = 0;
static atomic_uint_fast64_t g_mem_peak = 0;
static atomic_uint_fast64_t g_mem_last = 0;

static void on_exec(uint64_t exec_ns, bool had_error) {
    (void)exec_ns;
    atomic_fetch_add(&g_exec_count, 1u);
    if (had_error) { atomic_fetch_add(&g_exec_errors, 1u); }
}

static void on_error(int32_t code) {
    atomic_fetch_add(&g_error_count, 1u);
    atomic_store(&g_last_error, code);
}

static void on_memory(uint64_t bytes) {
    atomic_fetch_add(&g_mem_count, 1u);
    atomic_store(&g_mem_last, bytes);
    uint64_t peak = atomic_load(&g_mem_peak);
    while (bytes > peak && !atomic_compare_exchange_weak(&g_mem_peak, &peak, bytes)) {}
}

static const BtrcGpuTelemetryHooks k_hooks = {
    .record_acquire = NULL,
    .record_present = NULL,
    .record_execution = on_exec,
    .record_error = on_error,
    .record_memory = on_memory,
};

int main(void) {
    btrcGpuTelemetryRegister(&k_hooks);

    const BtrcGpuDriver* drv = btrc_gpu_cuda_driver();
    assert(drv != NULL && drv->available());

    BtrcGpuDeviceDescriptor ddesc;
    memset(&ddesc, 0, sizeof ddesc);
    ddesc.backend = BTRC_GPU_BACKEND_CUDA;
    ddesc.deviceIndex = -1;
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    BtrcGpuDevice* dev = drv->device_open(&ddesc, &err);
    assert(dev != NULL);

    /* Allocate two device buffers so cuMemAlloc fires and reports live bytes. */
    BtrcGpuBufferDescriptor bdesc = {
        .size = 4096u,
        .usage = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION,
        .storage = BTRC_GPU_STORAGE_DEVICE,
        .label = "cu_a",
    };
    BtrcGpuBuffer* a = drv->buffer_create(dev, &bdesc, &err);
    BtrcGpuBuffer* b = drv->buffer_create(dev, &bdesc, &err);
    assert(a != NULL && b != NULL);
    assert(atomic_load(&g_mem_count) >= 1u);
    assert(atomic_load(&g_mem_peak) >= 4096u);

    /* Submit a copy batch and wait: execution telemetry must fire cleanly. */
    BtrcGpuBatch* batch = drv->batch_begin(dev, &err);
    assert(batch != NULL);
    assert(drv->batch_copy_buffer(batch, a, 0u, b, 0u, 4096u, &err));
    BtrcGpuFence* fence = drv->batch_submit(batch, &err);
    assert(fence != NULL);
    assert(drv->fence_wait(fence, 5000000000ull, &err) == BTRC_GPU_FENCE_SIGNALED);
    drv->fence_destroy(fence);
    assert(atomic_load(&g_exec_count) >= 1u);
    assert(atomic_load(&g_exec_errors) == 0u);

    /* Trigger an invalid-PTX shader error to confirm CUDA error telemetry fires. */
    static const char bad_ptx[] = "not valid ptx";
    BtrcGpuShaderPayload payload = {
        .format = BTRC_GPU_PAYLOAD_PTX,
        .reserved = 0u,
        .data = bad_ptx,
        .size = sizeof(bad_ptx) - 1u,
        .entry = "missing_kernel",
    };
    BtrcGpuShaderDescriptor shader;
    memset(&shader, 0, sizeof shader);
    shader.abi = BTRC_GPU_DRIVER_ABI;
    shader.stage = BTRC_GPU_STAGE_COMPUTE;
    shader.name = "bad_shader";
    shader.payloads = &payload;
    shader.payloadCount = 1u;
    shader.workgroupSize[0] = 1u;
    shader.workgroupSize[1] = 1u;
    shader.workgroupSize[2] = 1u;
    BtrcGpuPipeline* pipe = drv->compute_pipeline_create(dev, &shader, &err);
    assert(pipe == NULL);
    assert(err.status == BTRC_GPU_SHADER_REJECTED);
    assert(atomic_load(&g_error_count) >= 1u);
    assert(atomic_load(&g_last_error) == (int32_t)BTRC_GPU_SHADER_REJECTED);

    /* Destroy buffers and close device: all pooled VRAM returns to 0. */
    drv->buffer_destroy(b);
    drv->buffer_destroy(a);
    drv->device_close(dev);
    assert(atomic_load(&g_mem_last) == 0u);

    btrcGpuTelemetryClear();
    printf("PASS_CUDA_TELEMETRY\\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "cuda_telemetry_probe"
    libs = ["-lpthread", "-lm"] + (["-ldl"] if sys.platform.startswith("linux") else [])
    built = _run_cc(
        [
            compiler,
            *STRICT_C11,
            f"-I{GPU_RUNTIME}",
            f"-I{CUDA_BACKEND}",
            str(probe_c),
            str(CUDA_DRIVER),
            "-o",
            str(exe),
            *libs,
        ]
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run(
        [str(exe)],
        cwd=stand_in.directory,
        env=stand_in.environment(),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "PASS_CUDA_TELEMETRY" in run.stdout


def test_metal_c11_telemetry_bridge_and_no_double_counting(tmp_path: Path) -> None:
    """Verify Metal hooks the portable C11 bridge and avoids double-counting when legacy BtrcTelemetryMetalBridge is also active."""
    metal_src = METAL_DRIVER.read_text(encoding="utf-8")
    assert "gpu_telemetry_bridge.h" in metal_src
    assert "btrcGpuTelemetryGet" in metal_src
    assert "btrcGpuTelemetryEmitAcquire" in metal_src
    assert "btrcGpuTelemetryEmitPresent" in metal_src
    assert "btrcGpuTelemetryEmitExecution" in metal_src
    assert "btrcGpuTelemetryEmitError" in metal_src
    assert "btrcGpuTelemetryEmitMemory" in metal_src
    assert "BtrcTelemetryMetalBridge" in metal_src

    if sys.platform != "darwin":
        return

    probe_m = tmp_path / "metal_dual_bridge.m"
    probe_m.write_text(
        """
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "btrc_gpu_driver.h"
#include "gpu_telemetry_bridge.h"

typedef struct BtrcMetalTelemetryHooks {
    const atomic_int* active;
    void (*recordNextDrawable)(uint64_t waitNs, int retried);
    void (*recordPresent)(double presentedTimeSec);
    void (*recordGpuExec)(double gpuExecMs, int hadError);
    void (*recordAllocatedBytes)(uint64_t bytes);
} BtrcMetalTelemetryHooks;

static atomic_int g_legacy_active = 1;
static atomic_uint_fast64_t g_legacy_exec = 0;
static atomic_uint_fast64_t g_legacy_mem = 0;

static void legacy_next_drawable(uint64_t waitNs, int retried) { (void)waitNs; (void)retried; }
static void legacy_present(double presentedTimeSec) { (void)presentedTimeSec; }
static void legacy_exec(double gpuExecMs, int hadError) {
    (void)gpuExecMs; (void)hadError;
    atomic_fetch_add(&g_legacy_exec, 1u);
}
static void legacy_mem(uint64_t bytes) {
    (void)bytes;
    atomic_fetch_add(&g_legacy_mem, 1u);
}

static const BtrcMetalTelemetryHooks k_legacy_hooks = {
    .active = &g_legacy_active,
    .recordNextDrawable = legacy_next_drawable,
    .recordPresent = legacy_present,
    .recordGpuExec = legacy_exec,
    .recordAllocatedBytes = legacy_mem,
};

@interface BtrcTelemetryMetalBridge : NSObject
+ (NSValue*)btrcMetalHookTableValue;
@end

@implementation BtrcTelemetryMetalBridge
+ (NSValue*)btrcMetalHookTableValue {
    return [NSValue valueWithPointer:&k_legacy_hooks];
}
@end

static atomic_uint_fast64_t g_c11_exec = 0;
static atomic_uint_fast64_t g_c11_mem = 0;
static atomic_uint_fast64_t g_c11_err = 0;

static void c11_exec(uint64_t execNs, bool hadError) {
    (void)execNs; (void)hadError;
    atomic_fetch_add(&g_c11_exec, 1u);
}
static void c11_mem(uint64_t bytes) {
    (void)bytes;
    atomic_fetch_add(&g_c11_mem, 1u);
}
static void c11_err(int32_t code) {
    (void)code;
    atomic_fetch_add(&g_c11_err, 1u);
}

static const BtrcGpuTelemetryHooks k_c11_hooks = {
    .record_acquire = NULL,
    .record_present = NULL,
    .record_execution = c11_exec,
    .record_error = c11_err,
    .record_memory = c11_mem,
};

static void run_copy_batch(BtrcGpuDevice* dev, BtrcGpuBuffer* src, BtrcGpuBuffer* dst) {
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    BtrcGpuBatch* batch = btrc_gpu_batch_begin(dev, &err);
    assert(batch != NULL);
    assert(btrc_gpu_batch_copy_buffer(batch, src, 0u, dst, 0u, 256u, &err));
    BtrcGpuFence* fence = btrc_gpu_batch_submit(batch, &err);
    assert(fence != NULL);
    assert(btrc_gpu_fence_wait(fence, UINT64_MAX, &err) == BTRC_GPU_FENCE_SIGNALED);
    btrc_gpu_fence_destroy(fence);
}

int main(void) {
    (void)[BtrcTelemetryMetalBridge btrcMetalHookTableValue];
    if (!btrc_gpu_available(BTRC_GPU_BACKEND_METAL)) {
        printf("PASS_METAL_NO_DEVICE\\n");
        return 0;
    }

    BtrcGpuDeviceDescriptor ddesc;
    memset(&ddesc, 0, sizeof ddesc);
    ddesc.backend = BTRC_GPU_BACKEND_METAL;
    BtrcGpuError err;
    memset(&err, 0, sizeof err);
    BtrcGpuDevice* dev = btrc_gpu_device_open(&ddesc, &err);
    assert(dev != NULL);

    BtrcGpuBufferDescriptor bdesc = {
        .size = 256u,
        .usage = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION,
        .storage = BTRC_GPU_STORAGE_SHARED,
        .label = "mtl_tel",
    };
    BtrcGpuBuffer* src = btrc_gpu_buffer_create(dev, &bdesc, &err);
    BtrcGpuBuffer* dst = btrc_gpu_buffer_create(dev, &bdesc, &err);
    assert(src != NULL && dst != NULL);

    /* 1. Legacy-only mode: C11 bridge unregistered, legacy ObjC bridge active. */
    run_copy_batch(dev, src, dst);
    assert(atomic_load(&g_legacy_exec) == 1u);
    assert(atomic_load(&g_legacy_mem) >= 1u);
    assert(atomic_load(&g_c11_exec) == 0u);

    /* 2. Dual-active mode: C11 bridge registered while legacy bridge is STILL active -> ZERO double counting. */
    atomic_store(&g_legacy_exec, 0u);
    atomic_store(&g_legacy_mem, 0u);
    btrcGpuTelemetryRegister(&k_c11_hooks);

    BtrcGpuBuffer* extra = btrc_gpu_buffer_create(dev, &bdesc, &err);
    assert(extra != NULL);
    run_copy_batch(dev, src, dst);
    btrc_gpu_buffer_destroy(extra);

    assert(atomic_load(&g_c11_exec) == 1u);
    assert(atomic_load(&g_c11_mem) >= 3u);
    assert(atomic_load(&g_legacy_exec) == 0u);
    assert(atomic_load(&g_legacy_mem) == 0u);

    /* 3. Cleared mode: neither bridge fires. */
    btrcGpuTelemetryClear();
    atomic_store(&g_legacy_active, 0);
    atomic_store(&g_c11_exec, 0u);
    run_copy_batch(dev, src, dst);
    assert(atomic_load(&g_c11_exec) == 0u);
    assert(atomic_load(&g_legacy_exec) == 0u);

    btrc_gpu_buffer_destroy(dst);
    btrc_gpu_buffer_destroy(src);
    btrc_gpu_device_close(dev);
    printf("PASS_METAL_DUAL_BRIDGE\\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    asan_flags = ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-g", "-O1"]
    metal_obj = tmp_path / "MetalDriver.o"
    gpu_obj = tmp_path / "btrc_gpu.o"
    fuse_obj = tmp_path / "btrc_gpu_spirv_fuse.o"
    exe = tmp_path / "metal_dual_bridge"

    for cmd in [
        [
            "/usr/bin/clang",
            "-x",
            "objective-c",
            *STRICT_C11,
            *asan_flags,
            f"-I{GPU_RUNTIME}",
            "-c",
            str(METAL_DRIVER),
            "-o",
            str(metal_obj),
        ],
        [
            "/usr/bin/clang",
            *STRICT_C11,
            *asan_flags,
            f"-I{GPU_RUNTIME}",
            f"-I{ROOT / 'src/runtime/core'}",
            "-c",
            str(GPU_RUNTIME / "btrc_gpu.c"),
            "-o",
            str(gpu_obj),
        ],
        [
            "/usr/bin/clang",
            *STRICT_C11,
            *asan_flags,
            f"-I{GPU_RUNTIME}",
            "-c",
            str(GPU_RUNTIME / "btrc_gpu_spirv_fuse.c"),
            "-o",
            str(fuse_obj),
        ],
        [
            "/usr/bin/clang",
            *STRICT_C11,
            *asan_flags,
            f"-I{GPU_RUNTIME}",
            str(probe_m),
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
        ],
    ]:
        built = _run_cc(cmd)
        assert built.returncode == 0, built.stderr

    run = subprocess.run(
        [str(exe)],
        cwd=ROOT,
        env=_host_env({"ASAN_OPTIONS": "halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1"}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "PASS_METAL_DUAL_BRIDGE" in run.stdout or "PASS_METAL_NO_DEVICE" in run.stdout


def test_cross_platform_strict_c11_compilation(tmp_path: Path) -> None:
    """Cross-compile Vulkan, CUDA, Metal, and multi-TU gpu_telemetry_bridge under strict -std=c11 -Wall -Wextra -Werror."""
    tu_a = tmp_path / "tu_a.c"
    tu_b = tmp_path / "tu_b.c"
    tu_a.write_text(
        """
#include "gpu_telemetry_bridge.h"
extern bool tu_b_active(void);
static void noop_err(int32_t code) { (void)code; }
static const BtrcGpuTelemetryHooks k_h = { NULL, NULL, NULL, noop_err, NULL };
int main(void) {
    btrcGpuTelemetryRegister(&k_h);
    bool ok = tu_b_active();
    btrcGpuTelemetryClear();
    return ok ? 0 : 1;
}
""",
        encoding="utf-8",
    )
    tu_b.write_text(
        """
#include "gpu_telemetry_bridge.h"
bool tu_b_active(void) {
    btrcGpuTelemetryEmitError(1);
    return btrcGpuTelemetryIsActive();
}
""",
        encoding="utf-8",
    )

    # 1. Host compiler (macOS arm64 or Linux host): Vulkan, CUDA, multi-TU bridge.
    host_cc = HOST_C_COMPILERS[0]
    for name, src in [("vk_host.o", VULKAN_DRIVER), ("cu_host.o", CUDA_DRIVER)]:
        res = _run_cc([host_cc, *STRICT_C11, f"-I{GPU_RUNTIME}", "-c", str(src), "-o", str(tmp_path / name)])
        assert res.returncode == 0, f"{src.name} ({host_cc}): {res.stderr}"

    # 2. Metal (Objective-C, both no-ARC and ARC on macOS).
    if sys.platform == "darwin":
        for tag, extra in [("noarc", []), ("arc", ["-fobjc-arc"])]:
            res = _run_cc(
                [
                    "/usr/bin/clang",
                    "-x",
                    "objective-c",
                    *STRICT_C11,
                    *extra,
                    f"-I{GPU_RUNTIME}",
                    "-c",
                    str(METAL_DRIVER),
                    "-o",
                    str(tmp_path / f"mtl_{tag}.o"),
                ]
            )
            assert res.returncode == 0, f"MetalDriver.m ({tag}): {res.stderr}"

    # 3. Cross-compile Linux (x86_64-linux-gnu) and Windows (x86_64-windows-gnu) via zig cc.
    zig = shutil.which("zig")
    assert zig is not None, "zig must be available in the dev shell for Linux and Windows cross-compile verification"

    for target, label in [("x86_64-linux-gnu", "linux"), ("x86_64-windows-gnu", "windows")]:
        vk_obj = tmp_path / f"vk_{label}.o"
        cu_obj = tmp_path / f"cu_{label}.o"
        gpu_obj = tmp_path / f"gpu_{label}.o"
        fuse_obj = tmp_path / f"fuse_{label}.o"
        d3d_obj = tmp_path / f"d3d12_{label}.o"
        sources = [
            (VULKAN_DRIVER, vk_obj),
            (CUDA_DRIVER, cu_obj),
            (GPU_RUNTIME / "btrc_gpu.c", gpu_obj),
            (GPU_RUNTIME / "btrc_gpu_spirv_fuse.c", fuse_obj),
        ]
        # Windows lists Direct3D 12 first in its backend table.
        if label == "windows":
            sources.append((D3D12_DRIVER, d3d_obj))
        for src, out in sources:
            res = _run_cc(
                [
                    zig,
                    "cc",
                    "-target",
                    target,
                    *STRICT_C11,
                    f"-I{GPU_RUNTIME}",
                    f"-I{ROOT / 'src/runtime/core'}",
                    "-c",
                    str(src),
                    "-o",
                    str(out),
                ]
            )
            assert res.returncode == 0, f"{src.name} ({target}): {res.stderr}"

        # Link btrc_gpu + spirv_fuse + Vulkan + CUDA + separate telemetry registrar TU to verify
        # weak/selectany symbol coalescing across multi-TU link plans on ELF and PE/COFF.
        linked = _run_cc(
            [
                zig,
                "cc",
                "-target",
                target,
                *STRICT_C11,
                f"-I{GPU_RUNTIME}",
                str(tu_a),
                str(tu_b),
                str(gpu_obj),
                str(fuse_obj),
                str(vk_obj),
                str(cu_obj),
                *([str(d3d_obj)] if label == "windows" else []),
                *(["-pthread", "-ldl", "-lm"] if label == "linux" else ["-lm"]),
                "-o",
                str(tmp_path / (f"multitu_{label}.exe" if label == "windows" else f"multitu_{label}")),
            ]
        )
        assert linked.returncode == 0, f"multi-TU link ({target}): {linked.stderr}"
