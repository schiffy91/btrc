/* The pool on Linux with every CPU busy and a tight RLIMIT_RTTIME.
 *
 * The process sets its RLIMIT_RTTIME to 100 ms, soft and hard, the way
 * RealtimeKit's client used to, and starts one busy ordinary thread per CPU.
 * Then:
 *
 * 1. It drives back-to-back runs for the given seconds. Realtime workers that
 *    never blocked would pass the hard limit within a second and the kernel
 *    would kill the process; the pool's workers block often enough that none
 *    is warned or demoted.
 * 2. When the workers are realtime, one task overruns on a worker for 300 ms.
 *    The pool lowered the soft limit to half the hard one and handles SIGXCPU,
 *    so that worker is demoted to ordinary scheduling instead of the process
 *    dying, and the pool stops counting it as realtime.
 *
 * Prints "PASS ..." with the counts. Usage: WorkerPoolLoad [seconds] */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "WorkerPool.h"

#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <unistd.h>

#define CHECK(condition)                                                                   \
    do {                                                                                   \
        if (!(condition)) {                                                                \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            exit(1);                                                                       \
        }                                                                                  \
    } while (0)

#define TASKS 64
#define WORKERS 4
#define HARD_RTTIME 100000L
#define OVERRUN_NANOSECONDS 300000000LL

static _Atomic int loading = 1;

static void *burn(void *argument) {
    (void)argument;
    setpriority(PRIO_PROCESS, 0, 19);
    uint64_t value = 1u;
    while (atomic_load_explicit(&loading, memory_order_relaxed)) { value = value * 6364136223846793005ULL + 1442695040888963407ULL; }
    return (void *)(uintptr_t)(value & 1u);
}

typedef struct Work {
    _Atomic long long sum;
    /* Phase 2: the first task a pool worker takes spins this long. */
    long long overrunNanoseconds;
    _Atomic int overrunTaken;
} Work;

static void task(void *context, int index, int worker) {
    Work *work = context;
    if (work->overrunNanoseconds > 0 && worker > 0 && atomic_exchange_explicit(&work->overrunTaken, 1, memory_order_relaxed) == 0) {
        long long until = btrcRealtimeNowNanoseconds() + work->overrunNanoseconds;
        while (btrcRealtimeNowNanoseconds() < until) {}
    }
    uint64_t value = (uint64_t)index + 1u;
    for (int i = 0; i < 2000; i++) { value = value * 2862933555777941757ULL + 3037000493ULL; }
    atomic_fetch_add_explicit(&work->sum, (long long)(value & 0xffu), memory_order_relaxed);
}

int main(int argc, char **argv) {
    double seconds = argc > 1 ? atof(argv[1]) : 2.0;
    struct rlimit limit;
    CHECK(getrlimit(RLIMIT_RTTIME, &limit) == 0);
    if (limit.rlim_max == RLIM_INFINITY || limit.rlim_max > (rlim_t)HARD_RTTIME) { limit.rlim_max = (rlim_t)HARD_RTTIME; }
    limit.rlim_cur = limit.rlim_max;
    CHECK(setrlimit(RLIMIT_RTTIME, &limit) == 0);

    long cpus = sysconf(_SC_NPROCESSORS_ONLN);
    if (cpus < 1) { cpus = 1; }
    if (cpus > 256) { cpus = 256; }
    pthread_t burners[256];
    for (long i = 0; i < cpus; i++) { CHECK(pthread_create(&burners[i], NULL, burn, NULL) == 0); }

    BtrcRealtimePool pool = btrcRealtimePoolOpen(WORKERS, 1000000LL);
    CHECK(pool != NULL);
    int promoted = btrcRealtimePoolPromotedWorkers(pool);
    /* The caller checks that the pool lowered the soft limit (soft= below). */
    CHECK(getrlimit(RLIMIT_RTTIME, &limit) == 0);

    BtrcRealtimeGraph graph = btrcRealtimeGraphOpen(TASKS);
    CHECK(graph != NULL);
    CHECK(btrcRealtimeGraphSeal(graph) == BTRC_REALTIME_GRAPH_OK);

    Work work;
    memset(&work, 0, sizeof work);
    long long runs = 0;
    long long end = btrcRealtimeNowNanoseconds() + (long long)(seconds * 1e9);
    while (btrcRealtimeNowNanoseconds() < end) {
        btrcRealtimePoolBeginPeriod(pool);
        CHECK(btrcRealtimePoolRun(pool, graph, -1, task, &work, 0) == BTRC_REALTIME_RUN_COMPLETE);
        btrcRealtimePoolEndPeriod(pool);
        runs++;
    }
    CHECK(btrcRealtimePoolWaitIdle(pool, 5000) != 0);
    /* No worker overran, so none was demoted. */
    CHECK(btrcRealtimePoolPromotedWorkers(pool) == promoted);

    int demoted = 0;
    if (promoted > 0) {
        work.overrunNanoseconds = OVERRUN_NANOSECONDS;
        btrcRealtimePoolBeginPeriod(pool);
        CHECK(btrcRealtimePoolRun(pool, graph, -1, task, &work, 0) == BTRC_REALTIME_RUN_COMPLETE);
        btrcRealtimePoolEndPeriod(pool);
        CHECK(atomic_load_explicit(&work.overrunTaken, memory_order_relaxed) == 1);
        CHECK(btrcRealtimePoolWaitIdle(pool, 5000) != 0);
        /* Idle workers notice their demotion before each sleep. */
        long long deadline = btrcRealtimeNowNanoseconds() + 3000000000LL;
        while (btrcRealtimePoolPromotedWorkers(pool) == promoted && btrcRealtimeNowNanoseconds() < deadline) { usleep(10000); }
        demoted = promoted - btrcRealtimePoolPromotedWorkers(pool);
        CHECK(demoted >= 1);
    }

    atomic_store_explicit(&loading, 0, memory_order_relaxed);
    for (long i = 0; i < cpus; i++) { pthread_join(burners[i], NULL); }
    btrcRealtimeGraphClose(graph);
    btrcRealtimePoolClose(pool);
    printf("PASS runs=%lld promoted=%d demoted=%d soft=%ld hard=%ld busy=%ld\n", runs, promoted, demoted, (long)limit.rlim_cur,
           (long)limit.rlim_max, cpus);
    return 0;
}
