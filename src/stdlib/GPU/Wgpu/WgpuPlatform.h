/* Private to WgpuDriver.c: the three things the wgpu backend needs from the
 * host that strict C11 does not provide everywhere: a monotonic clock, a
 * short sleep and a mutex. Included first, because the POSIX branch asks the
 * C library for clock_gettime and nanosleep. */
#ifndef BTRC_GPU_WGPU_PLATFORM_H
#define BTRC_GPU_WGPU_PLATFORM_H

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include <pthread.h>
#include <time.h>
#endif

#include <stdint.h>

#if defined(_WIN32)

typedef CRITICAL_SECTION WgMutex;

static void wg_mutex_init(WgMutex* mutex) { InitializeCriticalSection(mutex); }
static void wg_mutex_destroy(WgMutex* mutex) { DeleteCriticalSection(mutex); }
static void wg_mutex_lock(WgMutex* mutex) { EnterCriticalSection(mutex); }
static void wg_mutex_unlock(WgMutex* mutex) { LeaveCriticalSection(mutex); }

static uint64_t wg_now(void) {
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&counter);
    uint64_t ticks = (uint64_t)counter.QuadPart;
    uint64_t perSecond = (uint64_t)frequency.QuadPart;
    return (ticks / perSecond) * UINT64_C(1000000000) + ((ticks % perSecond) * UINT64_C(1000000000)) / perSecond;
}

static void wg_sleep(uint64_t nanoseconds) {
    DWORD milliseconds = (DWORD)(nanoseconds / UINT64_C(1000000));
    Sleep(milliseconds == 0 ? 1 : milliseconds);
}

#else

typedef pthread_mutex_t WgMutex;

static void wg_mutex_init(WgMutex* mutex) { pthread_mutex_init(mutex, NULL); }
static void wg_mutex_destroy(WgMutex* mutex) { pthread_mutex_destroy(mutex); }
static void wg_mutex_lock(WgMutex* mutex) { pthread_mutex_lock(mutex); }
static void wg_mutex_unlock(WgMutex* mutex) { pthread_mutex_unlock(mutex); }

static uint64_t wg_now(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
}

static void wg_sleep(uint64_t nanoseconds) {
    struct timespec request;
    request.tv_sec = (time_t)(nanoseconds / UINT64_C(1000000000));
    request.tv_nsec = (long)(nanoseconds % UINT64_C(1000000000));
    nanosleep(&request, NULL);
}

#endif

#endif /* BTRC_GPU_WGPU_PLATFORM_H */
