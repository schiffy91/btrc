/* The worker pool on Linux and Android: pthreads, futex waits, and realtime
 * scheduling.
 *
 * Linux: a worker asks for SCHED_FIFO at priority 70, the priority the stdlib's
 * ALSA device thread uses, which works when RLIMIT_RTPRIO allows it. Workers
 * it refused are promoted through RealtimeKit when the system runs it, at the
 * highest priority the service allows. SCHED_FIFO has no period, so the
 * pool's period only bounds how long idle workers spin. Linux has no audio
 * workgroup: the workgroup calls report none.
 *
 * Android: an app may not use SCHED_FIFO (AAudio gives its own callback thread
 * realtime scheduling), so a worker takes the urgent-audio nice level, -19.
 * When the device period is known the pool opens an ADPF performance hint
 * session over its workers (Android 13 and later, loaded at run time) with the
 * period as the target, and worker 1 reports each period's measured duration
 * while it is idle, off the audio thread. */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "../Native/WorkerPool.h"
#include "../Native/WorkerPoolPlatform.h"

#include <errno.h>
#include <limits.h>
#include <linux/futex.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#if defined(__ANDROID__)
#include <dlfcn.h>
#else
#include "RealtimeKit.h"
#endif

#define WORKER_PRIORITY 70
#define ANDROID_URGENT_AUDIO (-19)

#if defined(__ANDROID__)
typedef void *(*HintManagerGet)(void);
typedef void *(*HintSessionCreate)(void *manager, const int32_t *threadIds, size_t count, int64_t targetNanoseconds);
typedef int (*HintSessionReport)(void *session, int64_t actualNanoseconds);
typedef void (*HintSessionClose)(void *session);
#endif

struct BtrcRealtimePlatform {
    int workers;
    long long periodNanoseconds;
    pthread_t *threads;
    int *started;
    /* Written by each worker before the pool sees it begin. */
    int *threadIds;
#if defined(__ANDROID__)
    void *hintLibrary;
    void *hintSession;
    HintSessionReport report;
    HintSessionClose closeSession;
    long long periodStart;
    _Atomic long long unreported;
#endif
};

long long btrcRealtimePlatformNow(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) { return 0; }
    return (long long)now.tv_sec * 1000000000LL + (long long)now.tv_nsec;
}

void btrcRealtimePlatformSleep(long long nanoseconds) {
    if (nanoseconds <= 0) { return; }
    struct timespec nap = {(time_t)(nanoseconds / 1000000000LL), (long)(nanoseconds % 1000000000LL)};
    while (nanosleep(&nap, &nap) != 0 && errno == EINTR) {}
}

static int currentThreadId(void) { return (int)syscall(SYS_gettid); }

int btrcRealtimePlatformPromoteCurrent(long long periodNanoseconds) {
    (void)periodNanoseconds;
    struct sched_param parameters;
    memset(&parameters, 0, sizeof parameters);
    int maximum = sched_get_priority_max(SCHED_FIFO);
    parameters.sched_priority = maximum > WORKER_PRIORITY ? WORKER_PRIORITY : maximum;
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &parameters) == 0) { return 1; }
#if defined(__ANDROID__)
    return setpriority(PRIO_PROCESS, (id_t)currentThreadId(), ANDROID_URGENT_AUDIO) == 0 ? 1 : 0;
#else
    int threadId = currentThreadId();
    int promoted = 0;
    return btrcRealtimeKitPromote(&threadId, 1, WORKER_PRIORITY, &promoted) == 1 ? 1 : 0;
#endif
}

/* The CPUs with the highest maximum clock: the big cores of a big.LITTLE or
 * hybrid processor, every online CPU otherwise. */
int btrcRealtimePlatformPerformanceCores(void) {
    long online = sysconf(_SC_NPROCESSORS_ONLN);
    if (online <= 0) { return 1; }
    long fastest = 0;
    int fast = 0;
    for (long cpu = 0; cpu < online && cpu < 4096; cpu++) {
        char path[96];
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%ld/cpufreq/cpuinfo_max_freq", cpu);
        FILE *file = fopen(path, "r");
        if (file == NULL) { return (int)online; }
        long frequency = 0;
        int read = fscanf(file, "%ld", &frequency);
        fclose(file);
        if (read != 1 || frequency <= 0) { return (int)online; }
        if (frequency > fastest) {
            fastest = frequency;
            fast = 1;
        } else if (frequency == fastest) {
            fast++;
        }
    }
    return fast > 0 ? fast : (int)online;
}

BtrcRealtimePlatform *btrcRealtimePlatformOpen(int workers, long long periodNanoseconds) {
    BtrcRealtimePlatform *platform = calloc(1, sizeof *platform);
    if (platform == NULL) { return NULL; }
    size_t slots = workers > 0 ? (size_t)workers : 1u;
    platform->threads = calloc(slots, sizeof(pthread_t));
    platform->started = calloc(slots, sizeof(int));
    platform->threadIds = calloc(slots, sizeof(int));
    if (platform->threads == NULL || platform->started == NULL || platform->threadIds == NULL) {
        btrcRealtimePlatformClose(platform);
        return NULL;
    }
    platform->workers = workers;
    platform->periodNanoseconds = periodNanoseconds;
#if defined(__ANDROID__)
    atomic_init(&platform->unreported, 0LL);
#endif
    return platform;
}

void btrcRealtimePlatformClose(BtrcRealtimePlatform *platform) {
    if (platform == NULL) { return; }
#if defined(__ANDROID__)
    if (platform->hintSession != NULL && platform->closeSession != NULL) { platform->closeSession(platform->hintSession); }
    if (platform->hintLibrary != NULL) { dlclose(platform->hintLibrary); }
#endif
    free(platform->threads);
    free(platform->started);
    free(platform->threadIds);
    free(platform);
}

int btrcRealtimePlatformStart(BtrcRealtimePlatform *platform, int index, void *(*entry)(void *), void *argument) {
    if (index < 1 || index > platform->workers) { return -1; }
    if (pthread_create(&platform->threads[index - 1], NULL, entry, argument) != 0) { return -1; }
    platform->started[index - 1] = 1;
    return 0;
}

void btrcRealtimePlatformJoin(BtrcRealtimePlatform *platform, int index) {
    if (index < 1 || index > platform->workers || !platform->started[index - 1]) { return; }
    pthread_join(platform->threads[index - 1], NULL);
    platform->started[index - 1] = 0;
}

int btrcRealtimePlatformWorkerBegin(BtrcRealtimePlatform *platform, int index) {
    char name[16];
    snprintf(name, sizeof name, "btrc-rt-%d", index);
    pthread_setname_np(pthread_self(), name);
    platform->threadIds[index - 1] = currentThreadId();
    struct sched_param parameters;
    memset(&parameters, 0, sizeof parameters);
    int maximum = sched_get_priority_max(SCHED_FIFO);
    parameters.sched_priority = maximum > WORKER_PRIORITY ? WORKER_PRIORITY : maximum;
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &parameters) == 0) { return 1; }
#if defined(__ANDROID__)
    return setpriority(PRIO_PROCESS, (id_t)platform->threadIds[index - 1], ANDROID_URGENT_AUDIO) == 0 ? 1 : 0;
#else
    return 0;
#endif
}

void btrcRealtimePlatformWorkerEnd(BtrcRealtimePlatform *platform, int index) {
    (void)platform;
    (void)index;
}

void btrcRealtimePlatformAfterStart(BtrcRealtimePlatform *platform, int workers, int *promoted) {
    if (workers <= 0) { return; }
#if defined(__ANDROID__)
    (void)promoted;
    if (platform->periodNanoseconds <= 0) { return; }
    platform->hintLibrary = dlopen("libandroid.so", RTLD_NOW | RTLD_LOCAL);
    if (platform->hintLibrary == NULL) { return; }
    /* dlsym returns an object pointer; ISO C has no cast from it to a function
     * pointer, so the bits are copied. */
    void *symbols[4] = {
        dlsym(platform->hintLibrary, "APerformanceHint_getManager"),
        dlsym(platform->hintLibrary, "APerformanceHint_createSession"),
        dlsym(platform->hintLibrary, "APerformanceHint_reportActualWorkDuration"),
        dlsym(platform->hintLibrary, "APerformanceHint_closeSession"),
    };
    if (symbols[0] == NULL || symbols[1] == NULL || symbols[2] == NULL || symbols[3] == NULL) { return; }
    HintManagerGet getManager;
    HintSessionCreate createSession;
    memcpy(&getManager, &symbols[0], sizeof getManager);
    memcpy(&createSession, &symbols[1], sizeof createSession);
    memcpy(&platform->report, &symbols[2], sizeof platform->report);
    memcpy(&platform->closeSession, &symbols[3], sizeof platform->closeSession);
    void *manager = getManager();
    int32_t threadIds[BTRC_REALTIME_MAX_WORKERS];
    for (int i = 0; i < workers; i++) { threadIds[i] = platform->threadIds[i]; }
    if (manager != NULL) {
        platform->hintSession = createSession(manager, threadIds, (size_t)workers, (int64_t)platform->periodNanoseconds);
    }
#else
    btrcRealtimeKitPromote(platform->threadIds, workers, WORKER_PRIORITY, promoted);
#endif
}

void btrcRealtimePlatformWorkerIdle(BtrcRealtimePlatform *platform, int index) {
#if defined(__ANDROID__)
    if (index != 1 || platform->hintSession == NULL) { return; }
    long long duration = atomic_exchange_explicit(&platform->unreported, 0LL, memory_order_acquire);
    if (duration > 0) { platform->report(platform->hintSession, (int64_t)duration); }
#else
    (void)platform;
    (void)index;
#endif
}

void btrcRealtimePlatformWait(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, uint32_t expected, long long timeoutNanoseconds) {
    (void)platform;
    struct timespec limit = {(time_t)(timeoutNanoseconds / 1000000000LL), (long)(timeoutNanoseconds % 1000000000LL)};
    syscall(SYS_futex, (void *)word, FUTEX_WAIT_PRIVATE, expected, &limit, NULL, 0);
}

void btrcRealtimePlatformWake(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, int count) {
    (void)platform;
    syscall(SYS_futex, (void *)word, FUTEX_WAKE_PRIVATE, count, NULL, NULL, 0);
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
#if defined(__ANDROID__)
    platform->periodStart = now;
#else
    (void)platform;
    (void)now;
#endif
}

void btrcRealtimePlatformPeriodEnd(BtrcRealtimePlatform *platform, long long now) {
#if defined(__ANDROID__)
    if (platform->hintSession != NULL && platform->periodStart > 0) {
        atomic_store_explicit(&platform->unreported, now - platform->periodStart, memory_order_release);
    }
#else
    (void)platform;
    (void)now;
#endif
}
