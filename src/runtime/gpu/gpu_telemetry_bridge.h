/* Portable zero-overhead C11 GPU telemetry bridge.
 *
 * Connects native GPU drivers (Vulkan, CUDA, Metal) to an optional consumer
 * (such as Library.UI.Native telemetry or a test harness) without introducing
 * any link dependency on UI frameworks (AppKit, Wayland, Win32, Android, iOS).
 *
 * Linkage: header-only with weak/selectany atomic storage so single-TU
 * generated C, multi-TU native link plans, and standalone driver probes all
 * share one process-wide hook pointer across translation units without
 * duplicate or undefined symbol errors.
 *
 * Fast path: when no hooks are registered, every emit helper performs a single
 * relaxed atomic load of NULL and returns immediately.
 *
 * Lifetime: the BtrcGpuTelemetryHooks table passed to btrcGpuTelemetryRegister
 * must have static storage duration or outlive all concurrent GPU calls until
 * after btrcGpuTelemetryClear completes and in-flight GPU callbacks drain.
 *
 * Strict C11; compiles cleanly with -std=c11 -pedantic-errors -Wall -Wextra -Werror
 * across macOS, iOS, Linux, Android, Windows (MinGW and MSVC), and WebAssembly.
 */
#ifndef BTRC_GPU_TELEMETRY_BRIDGE_H
#define BTRC_GPU_TELEMETRY_BRIDGE_H

#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct BtrcGpuTelemetryHooks {
    void (*record_acquire)(uint64_t wait_ns, bool retried);
    void (*record_present)(uint64_t present_timestamp_ns, uint64_t interval_ns);
    void (*record_execution)(uint64_t gpu_exec_ns, bool had_error);
    void (*record_error)(int32_t error_code);
    void (*record_memory)(uint64_t allocated_bytes);
} BtrcGpuTelemetryHooks;

#if defined(_WIN32)
#if defined(_MSC_VER)
__declspec(selectany) atomic_uintptr_t btrc_gpu_telemetry_hooks_slot = 0u;
#else
__attribute__((selectany)) atomic_uintptr_t btrc_gpu_telemetry_hooks_slot = 0u;
#endif
#elif defined(__GNUC__) || defined(__clang__)
__attribute__((weak)) atomic_uintptr_t btrc_gpu_telemetry_hooks_slot = 0u;
#else
extern atomic_uintptr_t btrc_gpu_telemetry_hooks_slot;
#endif

static inline void btrcGpuTelemetryRegister(const BtrcGpuTelemetryHooks* hooks) {
    atomic_store_explicit(&btrc_gpu_telemetry_hooks_slot, (uintptr_t)hooks, memory_order_release);
}

static inline void btrcGpuTelemetryClear(void) {
    atomic_store_explicit(&btrc_gpu_telemetry_hooks_slot, (uintptr_t)0u, memory_order_release);
}

static inline bool btrcGpuTelemetryIsActive(void) {
    return atomic_load_explicit(&btrc_gpu_telemetry_hooks_slot, memory_order_relaxed) != (uintptr_t)0u;
}

static inline const BtrcGpuTelemetryHooks* btrcGpuTelemetryGet(void) {
    uintptr_t raw = atomic_load_explicit(&btrc_gpu_telemetry_hooks_slot, memory_order_relaxed);
    if (raw == (uintptr_t)0u) {
        return NULL;
    }
    atomic_thread_fence(memory_order_acquire);
    return (const BtrcGpuTelemetryHooks*)raw;
}

static inline void btrcGpuTelemetryEmitAcquire(uint64_t wait_ns, bool retried) {
    const BtrcGpuTelemetryHooks* hooks = btrcGpuTelemetryGet();
    if (hooks != NULL && hooks->record_acquire != NULL) {
        hooks->record_acquire(wait_ns, retried);
    }
}

static inline void btrcGpuTelemetryEmitPresent(uint64_t present_timestamp_ns, uint64_t interval_ns) {
    const BtrcGpuTelemetryHooks* hooks = btrcGpuTelemetryGet();
    if (hooks != NULL && hooks->record_present != NULL) {
        hooks->record_present(present_timestamp_ns, interval_ns);
    }
}

static inline void btrcGpuTelemetryEmitExecution(uint64_t gpu_exec_ns, bool had_error) {
    const BtrcGpuTelemetryHooks* hooks = btrcGpuTelemetryGet();
    if (hooks != NULL && hooks->record_execution != NULL) {
        hooks->record_execution(gpu_exec_ns, had_error);
    }
}

static inline void btrcGpuTelemetryEmitError(int32_t error_code) {
    const BtrcGpuTelemetryHooks* hooks = btrcGpuTelemetryGet();
    if (hooks != NULL && hooks->record_error != NULL) {
        hooks->record_error(error_code);
    }
}

static inline void btrcGpuTelemetryEmitMemory(uint64_t allocated_bytes) {
    const BtrcGpuTelemetryHooks* hooks = btrcGpuTelemetryGet();
    if (hooks != NULL && hooks->record_memory != NULL) {
        hooks->record_memory(allocated_bytes);
    }
}

#ifdef __cplusplus
}
#endif

#endif /* BTRC_GPU_TELEMETRY_BRIDGE_H */
