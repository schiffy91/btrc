#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

/* Deterministic heap allocation counter for pool A/B benchmarks.
 * Linux builds link with -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free.
 * macOS builds install a libmalloc malloc_logger callback at startup. */

static _Atomic uint64_t g_malloc_calls = 0;
static _Atomic uint64_t g_calloc_calls = 0;
static _Atomic uint64_t g_realloc_calls = 0;
static _Atomic uint64_t g_free_calls = 0;
static _Atomic uint64_t g_alloc_bytes = 0;
static _Atomic int g_reporting = 0;

static void btrc_alloc_report(void) {
    atomic_store_explicit(&g_reporting, 1, memory_order_release);
    uint64_t m = atomic_load_explicit(&g_malloc_calls, memory_order_relaxed);
    uint64_t c = atomic_load_explicit(&g_calloc_calls, memory_order_relaxed);
    uint64_t r = atomic_load_explicit(&g_realloc_calls, memory_order_relaxed);
    uint64_t f = atomic_load_explicit(&g_free_calls, memory_order_relaxed);
    uint64_t b = atomic_load_explicit(&g_alloc_bytes, memory_order_relaxed);
    fprintf(stderr, "ALLOC_STATS|malloc=%llu|calloc=%llu|realloc=%llu|free=%llu|total_allocs=%llu|bytes=%llu\n",
            (unsigned long long)m, (unsigned long long)c, (unsigned long long)r,
            (unsigned long long)f, (unsigned long long)(m + c + r), (unsigned long long)b);
}

#if defined(__APPLE__)
typedef void (*btrc_malloc_logger_t)(uint32_t type_flags, uintptr_t zone_ptr, uintptr_t arg2,
                                     uintptr_t arg3, uintptr_t return_val, uint32_t num_hot_to_skip);
extern btrc_malloc_logger_t malloc_logger;

enum {
    BTRC_MALLOC_LOG_TYPE_ALLOCATE = 2,
    BTRC_MALLOC_LOG_TYPE_DEALLOCATE = 4,
    BTRC_MALLOC_LOG_TYPE_HAS_ZONE = 8,
    BTRC_MALLOC_LOG_TYPE_CLEARED = 64
};

static void btrc_apple_malloc_logger(uint32_t type_flags, uintptr_t zone_ptr, uintptr_t arg2,
                                     uintptr_t arg3, uintptr_t return_val, uint32_t num_hot_to_skip) {
    (void)zone_ptr;
    (void)return_val;
    (void)num_hot_to_skip;
    if (atomic_load_explicit(&g_reporting, memory_order_acquire)) {
        return;
    }
    uint32_t base = type_flags & ~(uint32_t)BTRC_MALLOC_LOG_TYPE_HAS_ZONE;
    if (base == (BTRC_MALLOC_LOG_TYPE_ALLOCATE | BTRC_MALLOC_LOG_TYPE_DEALLOCATE)) {
        atomic_fetch_add_explicit(&g_realloc_calls, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_alloc_bytes, (uint64_t)arg3, memory_order_relaxed);
    } else if (base == (BTRC_MALLOC_LOG_TYPE_ALLOCATE | BTRC_MALLOC_LOG_TYPE_CLEARED)) {
        atomic_fetch_add_explicit(&g_calloc_calls, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_alloc_bytes, (uint64_t)arg2, memory_order_relaxed);
    } else if ((base & BTRC_MALLOC_LOG_TYPE_ALLOCATE) != 0u) {
        atomic_fetch_add_explicit(&g_malloc_calls, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_alloc_bytes, (uint64_t)arg2, memory_order_relaxed);
    } else if ((base & BTRC_MALLOC_LOG_TYPE_DEALLOCATE) != 0u) {
        atomic_fetch_add_explicit(&g_free_calls, 1, memory_order_relaxed);
    }
}

__attribute__((constructor)) static void btrc_alloc_counter_init(void) {
    atexit(btrc_alloc_report);
    malloc_logger = btrc_apple_malloc_logger;
}
#elif defined(__linux__)
extern void *__real_malloc(size_t size);
extern void *__real_calloc(size_t nmemb, size_t size);
extern void *__real_realloc(void *ptr, size_t size);
extern void __real_free(void *ptr);

void *__wrap_malloc(size_t size) {
    if (!atomic_load_explicit(&g_reporting, memory_order_acquire)) {
        atomic_fetch_add_explicit(&g_malloc_calls, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_alloc_bytes, (uint64_t)size, memory_order_relaxed);
    }
    return __real_malloc(size);
}

void *__wrap_calloc(size_t nmemb, size_t size) {
    if (!atomic_load_explicit(&g_reporting, memory_order_acquire)) {
        atomic_fetch_add_explicit(&g_calloc_calls, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_alloc_bytes, (uint64_t)nmemb * (uint64_t)size, memory_order_relaxed);
    }
    return __real_calloc(nmemb, size);
}

void *__wrap_realloc(void *ptr, size_t size) {
    if (!atomic_load_explicit(&g_reporting, memory_order_acquire)) {
        atomic_fetch_add_explicit(&g_realloc_calls, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&g_alloc_bytes, (uint64_t)size, memory_order_relaxed);
    }
    return __real_realloc(ptr, size);
}

void __wrap_free(void *ptr) {
    if (ptr != NULL && !atomic_load_explicit(&g_reporting, memory_order_acquire)) {
        atomic_fetch_add_explicit(&g_free_calls, 1, memory_order_relaxed);
    }
    __real_free(ptr);
}

__attribute__((constructor)) static void btrc_alloc_counter_init(void) {
    atexit(btrc_alloc_report);
}
#endif
