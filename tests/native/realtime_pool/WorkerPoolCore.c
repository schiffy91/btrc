/* Drives Library.Media.Realtime's worker pool core from C: random dependency
 * graphs run on 0 to 7 workers and checked against one thread's result, single
 * levels, a run that times out and the task it leaves behind, and argument
 * checks. Each task reads its prerequisites' outputs, so a task run before one
 * of them, twice or not at all changes the result, and ThreadSanitizer sees any
 * missing synchronization.
 *
 * Built with -DCOUNT_ALLOCATIONS on glibc, the program replaces malloc and its
 * relatives with counting versions and arms them around the steady-state runs:
 * any allocation by any thread while armed fails the check. */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "WorkerPool.h"

#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#if defined(COUNT_ALLOCATIONS)
#if !defined(__GLIBC__)
#error "COUNT_ALLOCATIONS replaces glibc's allocator entry points"
#endif
extern void *__libc_malloc(size_t size);
extern void *__libc_calloc(size_t count, size_t size);
extern void *__libc_realloc(void *pointer, size_t size);
extern void *__libc_memalign(size_t alignment, size_t size);
extern void __libc_free(void *pointer);

static _Atomic int armed;
static _Atomic long allocations;

static void noteAllocation(void) {
    if (atomic_load_explicit(&armed, memory_order_relaxed)) { atomic_fetch_add_explicit(&allocations, 1L, memory_order_relaxed); }
}

void *malloc(size_t size) {
    noteAllocation();
    return __libc_malloc(size);
}

void *calloc(size_t count, size_t size) {
    noteAllocation();
    return __libc_calloc(count, size);
}

void *realloc(void *pointer, size_t size) {
    noteAllocation();
    return __libc_realloc(pointer, size);
}

void *aligned_alloc(size_t alignment, size_t size) {
    noteAllocation();
    return __libc_memalign(alignment, size);
}

void *memalign(size_t alignment, size_t size) {
    noteAllocation();
    return __libc_memalign(alignment, size);
}

int posix_memalign(void **out, size_t alignment, size_t size) {
    noteAllocation();
    void *pointer = __libc_memalign(alignment, size);
    if (pointer == NULL) { return 12; }
    *out = pointer;
    return 0;
}

void free(void *pointer) {
    noteAllocation();
    __libc_free(pointer);
}
#endif

#define CHECK(condition)                                                              \
    do {                                                                              \
        if (!(condition)) {                                                           \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            exit(1);                                                                  \
        }                                                                             \
    } while (0)

typedef struct Graph {
    int count;
    int edges;
    int *prerequisiteStart;
    int *prerequisites;
    uint64_t *expected;
    _Atomic uint64_t *values;
    _Atomic int *runsOf;
    int spin;
} Graph;

static uint64_t seed = 0x9e3779b97f4a7c15ull;

static uint64_t nextRandom(void) {
    seed ^= seed << 13;
    seed ^= seed >> 7;
    seed ^= seed << 17;
    return seed;
}

static uint64_t mix(uint64_t value) {
    value ^= value >> 33;
    value *= 0xff51afd7ed558ccdull;
    value ^= value >> 33;
    return value;
}

/* Work that takes a little time and cannot be optimized away. */
static uint64_t busyWork(uint64_t value, int rounds) {
    for (int i = 0; i < rounds; i++) { value = mix(value + (uint64_t)i); }
    return value;
}

static void evaluate(void *context, int task, int worker) {
    (void)worker;
    Graph *graph = context;
    uint64_t sum = (uint64_t)task * 0x9e3779b97f4a7c15ull;
    for (int i = graph->prerequisiteStart[task]; i < graph->prerequisiteStart[task + 1]; i++) {
        sum += atomic_load_explicit(&graph->values[graph->prerequisites[i]], memory_order_relaxed);
    }
    atomic_store_explicit(&graph->values[task], busyWork(sum, graph->spin), memory_order_relaxed);
    atomic_fetch_add_explicit(&graph->runsOf[task], 1, memory_order_relaxed);
}

/* A random acyclic graph: edges only go from a lower to a higher rank, and the
 * ranks are a random permutation of the task numbers. */
static BtrcRealtimeGraph buildGraph(Graph *model, int count, int perTask, int spin) {
    int *rank = malloc((size_t)(count > 0 ? count : 1) * sizeof(int));
    CHECK(rank != NULL);
    for (int i = 0; i < count; i++) { rank[i] = i; }
    for (int i = count - 1; i > 0; i--) {
        int j = (int)(nextRandom() % (uint64_t)(i + 1));
        int swap = rank[i];
        rank[i] = rank[j];
        rank[j] = swap;
    }
    /* rank[r] is the task at rank r. */
    int capacity = count * perTask + 1;
    int *from = malloc((size_t)capacity * sizeof(int));
    int *to = malloc((size_t)capacity * sizeof(int));
    CHECK(from != NULL && to != NULL);
    int edges = 0;
    for (int r = 1; r < count; r++) {
        int wanted = (int)(nextRandom() % (uint64_t)(perTask + 1));
        for (int k = 0; k < wanted; k++) {
            int lower = (int)(nextRandom() % (uint64_t)r);
            from[edges] = rank[lower];
            to[edges] = rank[r];
            edges++;
        }
    }
    BtrcRealtimeGraph graph = btrcRealtimeGraphOpen(count);
    CHECK(graph != NULL);
    for (int e = 0; e < edges; e++) { CHECK(btrcRealtimeGraphDepend(graph, to[e], from[e]) == BTRC_REALTIME_GRAPH_OK); }
    CHECK(btrcRealtimeGraphSeal(graph) == BTRC_REALTIME_GRAPH_OK);
    CHECK(btrcRealtimeGraphDependencyCount(graph) == edges);
    model->count = count;
    model->edges = edges;
    model->spin = spin;
    model->prerequisiteStart = calloc((size_t)count + 1u, sizeof(int));
    model->prerequisites = malloc((size_t)(edges > 0 ? edges : 1) * sizeof(int));
    model->expected = calloc((size_t)(count > 0 ? count : 1), sizeof(uint64_t));
    model->values = calloc((size_t)(count > 0 ? count : 1), sizeof(_Atomic uint64_t));
    model->runsOf = calloc((size_t)(count > 0 ? count : 1), sizeof(_Atomic int));
    CHECK(model->prerequisiteStart != NULL && model->prerequisites != NULL && model->expected != NULL && model->values != NULL &&
          model->runsOf != NULL);
    for (int e = 0; e < edges; e++) { model->prerequisiteStart[to[e] + 1]++; }
    for (int t = 0; t < count; t++) { model->prerequisiteStart[t + 1] += model->prerequisiteStart[t]; }
    int *cursor = malloc((size_t)(count > 0 ? count : 1) * sizeof(int));
    CHECK(cursor != NULL);
    for (int t = 0; t < count; t++) { cursor[t] = model->prerequisiteStart[t]; }
    for (int e = 0; e < edges; e++) { model->prerequisites[cursor[to[e]]++] = from[e]; }
    /* One thread, in rank order: the result every run must reproduce. */
    for (int r = 0; r < count; r++) { evaluate(model, rank[r], 0); }
    for (int t = 0; t < count; t++) {
        model->expected[t] = atomic_load_explicit(&model->values[t], memory_order_relaxed);
        atomic_store_explicit(&model->values[t], 0u, memory_order_relaxed);
        atomic_store_explicit(&model->runsOf[t], 0, memory_order_relaxed);
    }
    /* Levels: a task's level is past each prerequisite's. */
    for (int t = 0; t < count; t++) {
        for (int i = model->prerequisiteStart[t]; i < model->prerequisiteStart[t + 1]; i++) {
            CHECK(btrcRealtimeGraphLevelOf(graph, model->prerequisites[i]) < btrcRealtimeGraphLevelOf(graph, t));
        }
    }
    free(cursor);
    free(from);
    free(to);
    free(rank);
    return graph;
}

static void freeModel(Graph *model) {
    free(model->prerequisiteStart);
    free(model->prerequisites);
    free(model->expected);
    free((void *)model->values);
    free((void *)model->runsOf);
}

static void verifyAndReset(Graph *model) {
    for (int t = 0; t < model->count; t++) {
        CHECK(atomic_load_explicit(&model->runsOf[t], memory_order_relaxed) == 1);
        CHECK(atomic_load_explicit(&model->values[t], memory_order_relaxed) == model->expected[t]);
        atomic_store_explicit(&model->values[t], 0u, memory_order_relaxed);
        atomic_store_explicit(&model->runsOf[t], 0, memory_order_relaxed);
    }
}

static long long checkGraphs(BtrcRealtimePool pool, int runs, long *allocationsSeen) {
    static const int sizes[] = {0, 1, 2, 7, 64, 300, 1025};
    static const int fanIn[] = {0, 1, 3};
    long long checked = 0;
    for (size_t s = 0; s < sizeof sizes / sizeof sizes[0]; s++) {
        for (size_t f = 0; f < sizeof fanIn / sizeof fanIn[0]; f++) {
            Graph model;
            BtrcRealtimeGraph graph = buildGraph(&model, sizes[s], fanIn[f], sizes[s] > 300 ? 8 : 40);
            /* Warm up: the first runs fault in the graph's run state. */
            for (int i = 0; i < 3; i++) {
                CHECK(btrcRealtimePoolRun(pool, graph, -1, evaluate, &model, 0) == BTRC_REALTIME_RUN_COMPLETE);
                verifyAndReset(&model);
            }
#if defined(COUNT_ALLOCATIONS)
            atomic_store(&allocations, 0L);
            atomic_store(&armed, 1);
#endif
            btrcRealtimePoolBeginPeriod(pool);
            for (int i = 0; i < runs; i++) {
                int status = btrcRealtimePoolRun(pool, graph, -1, evaluate, &model, 0);
#if defined(COUNT_ALLOCATIONS)
                atomic_store(&armed, 0);
#endif
                CHECK(status == BTRC_REALTIME_RUN_COMPLETE);
                verifyAndReset(&model);
#if defined(COUNT_ALLOCATIONS)
                atomic_store(&armed, 1);
#endif
                /* The same graph one level at a time, in level order. */
                if (i % 4 == 0) {
                    for (int level = 0; level < btrcRealtimeGraphLevelCount(graph); level++) {
                        status = btrcRealtimePoolRun(pool, graph, level, evaluate, &model, 0);
#if defined(COUNT_ALLOCATIONS)
                        atomic_store(&armed, 0);
#endif
                        CHECK(status == BTRC_REALTIME_RUN_COMPLETE);
#if defined(COUNT_ALLOCATIONS)
                        atomic_store(&armed, 1);
#endif
                    }
#if defined(COUNT_ALLOCATIONS)
                    atomic_store(&armed, 0);
#endif
                    verifyAndReset(&model);
#if defined(COUNT_ALLOCATIONS)
                    atomic_store(&armed, 1);
#endif
                }
                checked++;
            }
            btrcRealtimePoolEndPeriod(pool);
#if defined(COUNT_ALLOCATIONS)
            atomic_store(&armed, 0);
            *allocationsSeen += atomic_load(&allocations);
#else
            (void)allocationsSeen;
#endif
            CHECK(btrcRealtimePoolWaitIdle(pool, 2000) == 1);
            btrcRealtimeGraphClose(graph);
            freeModel(&model);
        }
    }
    return checked;
}

/* One worker and the caller take one task each. Keep the worker in its
 * callback across the deadline and the following run, regardless of which
 * thread starts first. Sleep so a promoted worker cannot exhaust RTTIME. */
typedef struct Straggler {
    _Atomic int held;
    _Atomic int release;
    int completed;
} Straggler;

static void straggle(void *context, int task, int worker) {
    Straggler *state = context;
    const struct timespec pause = {0, 1000000L};
    long long deadline = btrcRealtimeNowNanoseconds() + 5000000000LL;
    if (worker != 0) {
        atomic_store(&state->held, task);
        while (!atomic_load(&state->release)) {
            CHECK(btrcRealtimeNowNanoseconds() < deadline);
            nanosleep(&pause, NULL);
        }
    } else {
        while (atomic_load(&state->held) < 0) {
            CHECK(btrcRealtimeNowNanoseconds() < deadline);
            nanosleep(&pause, NULL);
        }
    }
}

static void finishFreeTask(void *context, int task, int worker) {
    Straggler *state = context;
    CHECK(worker == 0);
    CHECK(task != atomic_load(&state->held));
    state->completed++;
}

static void checkTimeout(void) {
    BtrcRealtimePool pool = btrcRealtimePoolOpen(1, 2666667LL);
    CHECK(pool != NULL);
    BtrcRealtimeGraph graph = btrcRealtimeGraphOpen(2);
    CHECK(graph != NULL && btrcRealtimeGraphSeal(graph) == BTRC_REALTIME_GRAPH_OK);
    Straggler state;
    atomic_init(&state.held, -1);
    atomic_init(&state.release, 0);
    state.completed = 0;
    CHECK(btrcRealtimePoolRun(pool, graph, -1, straggle, &state, 2000000LL) == BTRC_REALTIME_RUN_TIMED_OUT);
    CHECK(btrcRealtimePoolRun(pool, graph, -1, finishFreeTask, &state, 2000000LL) == BTRC_REALTIME_RUN_COMPLETE);
    CHECK(btrcRealtimePoolTimeouts(pool) == 1);
    CHECK(state.completed == 1 && btrcRealtimePoolSkippedTasks(pool) == 1);
    atomic_store(&state.release, 1);
    CHECK(btrcRealtimePoolWaitIdle(pool, 2000) == 1);
    btrcRealtimeGraphClose(graph);
    btrcRealtimePoolClose(pool);
}

static void checkArguments(void) {
    CHECK(btrcRealtimeGraphOpen(-1) == NULL);
    BtrcRealtimeGraph graph = btrcRealtimeGraphOpen(3);
    CHECK(graph != NULL);
    CHECK(btrcRealtimeGraphDepend(graph, 1, 1) == BTRC_REALTIME_GRAPH_INVALID);
    CHECK(btrcRealtimeGraphDepend(graph, 3, 0) == BTRC_REALTIME_GRAPH_INVALID);
    CHECK(btrcRealtimeGraphDepend(graph, 1, 0) == BTRC_REALTIME_GRAPH_OK);
    CHECK(btrcRealtimeGraphDepend(graph, 2, 1) == BTRC_REALTIME_GRAPH_OK);
    CHECK(btrcRealtimeGraphDepend(graph, 0, 2) == BTRC_REALTIME_GRAPH_OK);
    CHECK(btrcRealtimePoolRun(NULL, graph, -1, evaluate, NULL, 0) == BTRC_REALTIME_RUN_INVALID);
    CHECK(btrcRealtimeGraphSeal(graph) == BTRC_REALTIME_GRAPH_CYCLE);
    CHECK(btrcRealtimeGraphSealed(graph) == 0);
    btrcRealtimeGraphClose(graph);
    graph = btrcRealtimeGraphOpen(3);
    CHECK(btrcRealtimeGraphDepend(graph, 2, 0) == BTRC_REALTIME_GRAPH_OK);
    CHECK(btrcRealtimeGraphSeal(graph) == BTRC_REALTIME_GRAPH_OK);
    CHECK(btrcRealtimeGraphSeal(graph) == BTRC_REALTIME_GRAPH_SEALED);
    CHECK(btrcRealtimeGraphDepend(graph, 1, 0) == BTRC_REALTIME_GRAPH_SEALED);
    CHECK(btrcRealtimeGraphLevelCount(graph) == 2);
    CHECK(btrcRealtimeGraphLevelSize(graph, 0) == 2);
    CHECK(btrcRealtimeGraphTaskAt(graph, 0, 0) == 0 && btrcRealtimeGraphTaskAt(graph, 0, 1) == 1);
    CHECK(btrcRealtimeGraphTaskAt(graph, 1, 0) == 2 && btrcRealtimeGraphTaskAt(graph, 1, 1) == -1);
    CHECK(btrcRealtimePoolRun(NULL, graph, 2, evaluate, NULL, 0) == BTRC_REALTIME_RUN_INVALID);
    CHECK(btrcRealtimePoolRun(NULL, graph, -1, NULL, NULL, 0) == BTRC_REALTIME_RUN_INVALID);
    btrcRealtimeGraphClose(graph);
}

int main(int argc, char **argv) {
    int runs = argc > 1 ? atoi(argv[1]) : 40;
#if defined(COUNT_ALLOCATIONS)
    /* The counter sees an allocation when armed (volatile, so the pair is not
     * optimized away). */
    atomic_store(&armed, 1);
    void *volatile probe = malloc(16u);
    free(probe);
    atomic_store(&armed, 0);
    CHECK(atomic_load(&allocations) >= 2);
#endif
    checkArguments();
    long allocationsSeen = 0;
    long long checked = 0;
    long long workerTasks = 0;
    static const int workerCounts[] = {0, 1, 3, 7};
    for (size_t w = 0; w < sizeof workerCounts / sizeof workerCounts[0]; w++) {
        BtrcRealtimePool pool = btrcRealtimePoolOpen(workerCounts[w], 2666667LL);
        CHECK(pool != NULL);
        CHECK(btrcRealtimePoolWorkers(pool) == workerCounts[w]);
        if (workerCounts[w] == 7) { fprintf(stderr, "promoted: %d of 7\n", btrcRealtimePoolPromotedWorkers(pool)); }
        checked += checkGraphs(pool, runs, &allocationsSeen);
        CHECK(btrcRealtimePoolTimeouts(pool) == 0);
        CHECK(btrcRealtimePoolSkippedTasks(pool) == 0);
        if (workerCounts[w] > 0) { CHECK(btrcRealtimePoolWorkerTasks(pool) > 0); }
        workerTasks += btrcRealtimePoolWorkerTasks(pool);
        btrcRealtimePoolClose(pool);
    }
    /* A null pool runs inline. */
    Graph model;
    BtrcRealtimeGraph graph = buildGraph(&model, 50, 2, 4);
    CHECK(btrcRealtimePoolRun(NULL, graph, -1, evaluate, &model, 0) == BTRC_REALTIME_RUN_COMPLETE);
    verifyAndReset(&model);
    btrcRealtimeGraphClose(graph);
    freeModel(&model);
    checkTimeout();
    printf("PASS: %lld runs matched one thread on 0, 1, 3 and 7 workers\n", checked);
#if defined(COUNT_ALLOCATIONS)
    printf("allocations while armed: %ld\n", allocationsSeen);
    if (allocationsSeen != 0) { return 1; }
#endif
    fprintf(stderr, "worker tasks: %lld\n", workerTasks);
    return 0;
}
