/* The allocation probe of the realtime pool conformance program. See
 * AllocationProbe.h. */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "AllocationProbe.h"

#include <stdatomic.h>
#include <stddef.h>
/* The C library's own header, for __GLIBC__: GCC's stdatomic.h and stddef.h
 * do not include one. */
#include <stdlib.h>

#if defined(__GLIBC__)
extern void *__libc_malloc(size_t size);
extern void *__libc_calloc(size_t count, size_t size);
extern void *__libc_realloc(void *pointer, size_t size);
extern void *__libc_memalign(size_t alignment, size_t size);
extern void __libc_free(void *pointer);

static _Atomic int armed;
static _Atomic long calls;

static void note(void) {
    if (atomic_load_explicit(&armed, memory_order_relaxed)) { atomic_fetch_add_explicit(&calls, 1L, memory_order_relaxed); }
}

void *malloc(size_t size) {
    note();
    return __libc_malloc(size);
}

void *calloc(size_t count, size_t size) {
    note();
    return __libc_calloc(count, size);
}

void *realloc(void *pointer, size_t size) {
    note();
    return __libc_realloc(pointer, size);
}

void *aligned_alloc(size_t alignment, size_t size) {
    note();
    return __libc_memalign(alignment, size);
}

void *memalign(size_t alignment, size_t size) {
    note();
    return __libc_memalign(alignment, size);
}

int posix_memalign(void **out, size_t alignment, size_t size) {
    note();
    void *pointer = __libc_memalign(alignment, size);
    if (pointer == NULL) { return 12; }
    *out = pointer;
    return 0;
}

void free(void *pointer) {
    note();
    __libc_free(pointer);
}

int allocationProbeAvailable(void) { return 1; }

void allocationProbeArm(void) {
    atomic_store(&calls, 0L);
    atomic_store(&armed, 1);
}

long allocationProbeDisarm(void) {
    atomic_store(&armed, 0);
    return atomic_load(&calls);
}
#else
int allocationProbeAvailable(void) { return 0; }

void allocationProbeArm(void) {}

long allocationProbeDisarm(void) { return 0L; }
#endif
