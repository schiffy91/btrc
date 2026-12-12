/* The worker pool on the web. A web build has one thread, and an AudioWorklet
 * may neither start threads nor wait, so a pool there starts no workers and
 * every run executes its tasks in order on the calling thread. There is no
 * scheduling to ask for and no workgroup to join. */

#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif

#include "../Native/WorkerPool.h"
#include "../Native/WorkerPoolPlatform.h"

#include <stdlib.h>
#include <time.h>

struct BtrcRealtimePlatform {
    int unused;
};

long long btrcRealtimePlatformNow(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) { return 0; }
    return (long long)now.tv_sec * 1000000000LL + (long long)now.tv_nsec;
}

void btrcRealtimePlatformSleep(long long nanoseconds) { (void)nanoseconds; }

int btrcRealtimePlatformPromoteCurrent(long long periodNanoseconds) {
    (void)periodNanoseconds;
    return 0;
}

int btrcRealtimePlatformPerformanceCores(void) { return 1; }

BtrcRealtimePlatform *btrcRealtimePlatformOpen(int workers, long long periodNanoseconds) {
    (void)workers;
    (void)periodNanoseconds;
    return calloc(1, sizeof(BtrcRealtimePlatform));
}

void btrcRealtimePlatformClose(BtrcRealtimePlatform *platform) { free(platform); }

int btrcRealtimePlatformStart(BtrcRealtimePlatform *platform, int index, void *(*entry)(void *), void *argument) {
    (void)platform;
    (void)index;
    (void)entry;
    (void)argument;
    return -1;
}

void btrcRealtimePlatformJoin(BtrcRealtimePlatform *platform, int index) {
    (void)platform;
    (void)index;
}

int btrcRealtimePlatformWorkerBegin(BtrcRealtimePlatform *platform, int index) {
    (void)platform;
    (void)index;
    return 0;
}

void btrcRealtimePlatformWorkerEnd(BtrcRealtimePlatform *platform, int index) {
    (void)platform;
    (void)index;
}

void btrcRealtimePlatformAfterStart(BtrcRealtimePlatform *platform, int workers, int *promoted) {
    (void)platform;
    (void)workers;
    (void)promoted;
}

void btrcRealtimePlatformWorkerIdle(BtrcRealtimePlatform *platform, int index) {
    (void)platform;
    (void)index;
}

void btrcRealtimePlatformWait(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, uint32_t expected, long long timeoutNanoseconds) {
    (void)platform;
    (void)word;
    (void)expected;
    (void)timeoutNanoseconds;
}

void btrcRealtimePlatformWorkerYield(BtrcRealtimePlatform *platform, long long now) {
    (void)platform;
    (void)now;
}

int btrcRealtimePlatformWorkerRealtime(BtrcRealtimePlatform *platform) {
    (void)platform;
    return 1;
}

void btrcRealtimePlatformWake(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, int count) {
    (void)platform;
    (void)word;
    (void)count;
}

int btrcRealtimePlatformUseDevice(BtrcRealtimePlatform *platform, const char *deviceId) {
    (void)platform;
    (void)deviceId;
    return 0;
}

int btrcRealtimePlatformUseInterval(BtrcRealtimePlatform *platform) {
    (void)platform;
    return 0;
}

void btrcRealtimePlatformClearWorkgroup(BtrcRealtimePlatform *platform) { (void)platform; }

int btrcRealtimePlatformWorkgroupKind(BtrcRealtimePlatform *platform) {
    (void)platform;
    return BTRC_REALTIME_WORKGROUP_NONE;
}

void btrcRealtimePlatformPeriodBegin(BtrcRealtimePlatform *platform, long long now) {
    (void)platform;
    (void)now;
}

void btrcRealtimePlatformPeriodEnd(BtrcRealtimePlatform *platform, long long now) {
    (void)platform;
    (void)now;
}
