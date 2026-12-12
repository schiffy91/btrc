/* The portable core of Library.Media.Realtime.RealtimeWorkerPool: dependency
 * graphs, the run protocol and the worker loop. Nothing here names an
 * operating system; WorkerPoolPlatform.h is the seam.
 *
 * A run hands out the tasks of one graph through a ready list. The caller
 * writes the tasks that wait for nothing into the list and opens it; every
 * thread in the run claims a few list slots at a time, runs those tasks, and
 * counts down the tasks that depend on them, appending each one whose count
 * reaches zero. The run is complete when the done counter reaches the run's
 * task count.
 *
 * Every shared word of a run carries the run's 32-bit sequence in its high half
 * and a count or task in its low half. A worker that is still finishing a task
 * of a run that timed out compares its sequence before every update, so it can
 * change nothing in a later run; a list slot is only ever replaced by a newer
 * run's value. The task fields a worker reads are published under the claim
 * word like a sequence lock: the caller closes the claim word under the new
 * sequence before it writes them, and a worker re-reads the claim word after
 * reading them. */

#include "WorkerPool.h"
#include "WorkerPoolPlatform.h"

#include <limits.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define CLOSED 0xffffffffu
#define TAG(sequence) ((uint64_t)(sequence) << 32)
#define SEQUENCE(word) ((uint32_t)((word) >> 32))
#define INDEX(word) ((uint32_t)((word)&0xffffffffu))
/* The most list slots one thread claims at once. */
#define BATCH 16
/* How long an idle worker spins for the next run inside a period, and how long
 * a worker spins in a run for a task to become ready, before it sleeps. A worker
 * that spins through a whole period runs past its realtime computation budget,
 * and macOS then demotes it below ordinary threads. */
#define DEFAULT_SPIN_NANOSECONDS 50000LL
/* A sleeping worker wakes this often to check for a new workgroup and quit. */
#define IDLE_SLEEP_NANOSECONDS 200000000LL
/* How long open waits for every worker to ask for realtime scheduling. */
#define START_WAIT_NANOSECONDS 5000000000LL

struct BtrcRealtimeGraphStorage {
    int taskCount;
    int sealed;
    int edgeCount;
    int edgeCapacity;
    int levelCount;
    /* Dependencies as added: edgeTask[i] waits for edgePrerequisite[i]. Freed
     * when the graph is sealed. */
    int *edgeTask;
    int *edgePrerequisite;
    /* Sealed: the tasks that wait for task t are successors[successorStart[t]]
     * to successors[successorStart[t + 1] - 1]. */
    int *successorStart;
    int *successors;
    int *indegree;
    int *level;
    /* The tasks in level order: level l is order[levelStart[l]] to
     * order[levelStart[l + 1] - 1]. */
    int *levelStart;
    int *order;
    /* Per task: prerequisites left in the current run, and whether a thread is
     * running it. One ready list slot per task. */
    _Atomic uint64_t *pending;
    _Atomic int *busy;
    _Atomic uint64_t *ready;
    /* Only the thread running the graph writes the sequence. */
    uint32_t sequence;
    char claimLine[64];
    _Atomic uint64_t claim;
    char tailLine[64];
    _Atomic uint64_t tail;
    char doneLine[64];
    _Atomic uint64_t done;
    char jobLine[64];
    /* The open run, read under the claim word's sequence. */
    _Atomic(BtrcRealtimeTask) task;
    _Atomic(void *) context;
    _Atomic int runLevel;
    _Atomic int target;
    _Atomic int chunk;
    char endLine[64];
};

typedef struct WorkerRecord {
    struct BtrcRealtimePoolStorage *pool;
    int index;
    _Atomic int began;
    _Atomic int promoted;
    /* Set while the worker may read a graph, so WaitIdle knows none does. */
    _Atomic int holding;
    _Atomic long long tasks;
    char line[64];
} WorkerRecord;

struct BtrcRealtimePoolStorage {
    BtrcRealtimePlatform *platform;
    WorkerRecord *workers;
    int workerCount;
    long long periodNanoseconds;
    long long spinNanoseconds;
    char graphLine[64];
    _Atomic(struct BtrcRealtimeGraphStorage *) graph;
    _Atomic int periodActive;
    _Atomic int quit;
    char wakeLine[64];
    _Atomic uint32_t wake;
    _Atomic int sleepers;
    char statsLine[64];
    _Atomic long long runs;
    _Atomic long long timeouts;
    _Atomic long long skipped;
    char endLine[64];
};

/* The fields of one run, as a thread in it holds them. */
typedef struct RunJob {
    struct BtrcRealtimeGraphStorage *graph;
    uint32_t sequence;
    BtrcRealtimeTask task;
    void *context;
    int level;
    int target;
    int chunk;
} RunJob;

static inline void cpuRelax(void) {
#if defined(__x86_64__) || defined(__i386__)
    __asm__ __volatile__("pause");
#elif defined(__aarch64__) || defined(__arm__)
    __asm__ __volatile__("yield");
#endif
}

/* ---- graphs ---- */

BtrcRealtimeGraph btrcRealtimeGraphOpen(int taskCount) {
    if (taskCount < 0 || taskCount > BTRC_REALTIME_MAX_TASKS) { return NULL; }
    BtrcRealtimeGraph graph = calloc(1, sizeof *graph);
    if (graph == NULL) { return NULL; }
    graph->taskCount = taskCount;
    atomic_init(&graph->claim, (uint64_t)CLOSED);
    atomic_init(&graph->tail, (uint64_t)CLOSED);
    atomic_init(&graph->done, (uint64_t)0);
    atomic_init(&graph->task, (BtrcRealtimeTask)NULL);
    atomic_init(&graph->context, (void *)NULL);
    atomic_init(&graph->runLevel, -1);
    atomic_init(&graph->target, 0);
    atomic_init(&graph->chunk, 1);
    return graph;
}

int btrcRealtimeGraphDepend(BtrcRealtimeGraph graph, int task, int prerequisite) {
    if (graph == NULL || task < 0 || task >= graph->taskCount || prerequisite < 0 || prerequisite >= graph->taskCount ||
        task == prerequisite) {
        return BTRC_REALTIME_GRAPH_INVALID;
    }
    if (graph->sealed) { return BTRC_REALTIME_GRAPH_SEALED; }
    if (graph->edgeCount == graph->edgeCapacity) {
        if (graph->edgeCapacity > INT_MAX / 2) { return BTRC_REALTIME_GRAPH_OUT_OF_MEMORY; }
        int capacity = graph->edgeCapacity > 0 ? graph->edgeCapacity * 2 : 16;
        int *tasks = realloc(graph->edgeTask, (size_t)capacity * sizeof(int));
        if (tasks == NULL) { return BTRC_REALTIME_GRAPH_OUT_OF_MEMORY; }
        graph->edgeTask = tasks;
        int *prerequisites = realloc(graph->edgePrerequisite, (size_t)capacity * sizeof(int));
        if (prerequisites == NULL) { return BTRC_REALTIME_GRAPH_OUT_OF_MEMORY; }
        graph->edgePrerequisite = prerequisites;
        graph->edgeCapacity = capacity;
    }
    graph->edgeTask[graph->edgeCount] = task;
    graph->edgePrerequisite[graph->edgeCount] = prerequisite;
    graph->edgeCount++;
    return BTRC_REALTIME_GRAPH_OK;
}

static void freeSealedArrays(BtrcRealtimeGraph graph) {
    free(graph->successorStart);
    free(graph->successors);
    free(graph->indegree);
    free(graph->level);
    free(graph->levelStart);
    free(graph->order);
    free((void *)graph->pending);
    free((void *)graph->busy);
    free((void *)graph->ready);
    graph->successorStart = NULL;
    graph->successors = NULL;
    graph->indegree = NULL;
    graph->level = NULL;
    graph->levelStart = NULL;
    graph->order = NULL;
    graph->pending = NULL;
    graph->busy = NULL;
    graph->ready = NULL;
}

int btrcRealtimeGraphSeal(BtrcRealtimeGraph graph) {
    if (graph == NULL) { return BTRC_REALTIME_GRAPH_INVALID; }
    if (graph->sealed) { return BTRC_REALTIME_GRAPH_SEALED; }
    size_t count = (size_t)graph->taskCount;
    size_t slots = count > 0u ? count : 1u;
    size_t edges = graph->edgeCount > 0 ? (size_t)graph->edgeCount : 1u;
    graph->successorStart = calloc(count + 1u, sizeof(int));
    graph->successors = calloc(edges, sizeof(int));
    graph->indegree = calloc(slots, sizeof(int));
    graph->level = calloc(slots, sizeof(int));
    graph->order = calloc(slots, sizeof(int));
    graph->pending = calloc(slots, sizeof(_Atomic uint64_t));
    graph->busy = calloc(slots, sizeof(_Atomic int));
    graph->ready = calloc(slots, sizeof(_Atomic uint64_t));
    int *left = calloc(slots, sizeof(int));
    int *queue = calloc(slots, sizeof(int));
    if (graph->successorStart == NULL || graph->successors == NULL || graph->indegree == NULL || graph->level == NULL ||
        graph->order == NULL || graph->pending == NULL || graph->busy == NULL || graph->ready == NULL || left == NULL ||
        queue == NULL) {
        free(left);
        free(queue);
        freeSealedArrays(graph);
        return BTRC_REALTIME_GRAPH_OUT_OF_MEMORY;
    }
    int taskCount = graph->taskCount;
    for (int e = 0; e < graph->edgeCount; e++) {
        graph->successorStart[graph->edgePrerequisite[e] + 1]++;
        graph->indegree[graph->edgeTask[e]]++;
    }
    for (int t = 0; t < taskCount; t++) { graph->successorStart[t + 1] += graph->successorStart[t]; }
    /* `left` is the fill cursor of each task's successor run here. */
    for (int t = 0; t < taskCount; t++) { left[t] = graph->successorStart[t]; }
    for (int e = 0; e < graph->edgeCount; e++) { graph->successors[left[graph->edgePrerequisite[e]]++] = graph->edgeTask[e]; }
    /* Kahn's algorithm: a task's level is one more than its deepest prerequisite's. */
    int head = 0;
    int end = 0;
    for (int t = 0; t < taskCount; t++) {
        left[t] = graph->indegree[t];
        if (left[t] == 0) { queue[end++] = t; }
    }
    int levels = taskCount > 0 ? 1 : 0;
    while (head < end) {
        int t = queue[head++];
        for (int e = graph->successorStart[t]; e < graph->successorStart[t + 1]; e++) {
            int s = graph->successors[e];
            if (graph->level[s] < graph->level[t] + 1) { graph->level[s] = graph->level[t] + 1; }
            if (--left[s] == 0) {
                queue[end++] = s;
                if (graph->level[s] + 1 > levels) { levels = graph->level[s] + 1; }
            }
        }
    }
    free(queue);
    if (end < taskCount) {
        free(left);
        freeSealedArrays(graph);
        return BTRC_REALTIME_GRAPH_CYCLE;
    }
    graph->levelStart = calloc((size_t)levels + 1u, sizeof(int));
    if (graph->levelStart == NULL) {
        free(left);
        freeSealedArrays(graph);
        return BTRC_REALTIME_GRAPH_OUT_OF_MEMORY;
    }
    /* Counting sort by level, stable in task order. */
    for (int t = 0; t < taskCount; t++) { graph->levelStart[graph->level[t] + 1]++; }
    for (int l = 0; l < levels; l++) { graph->levelStart[l + 1] += graph->levelStart[l]; }
    for (int l = 0; l < levels; l++) { left[l] = graph->levelStart[l]; }
    for (int t = 0; t < taskCount; t++) { graph->order[left[graph->level[t]]++] = t; }
    free(left);
    for (size_t i = 0; i < slots; i++) {
        atomic_init(&graph->pending[i], (uint64_t)0);
        atomic_init(&graph->busy[i], 0);
        atomic_init(&graph->ready[i], (uint64_t)0);
    }
    graph->levelCount = levels;
    free(graph->edgeTask);
    free(graph->edgePrerequisite);
    graph->edgeTask = NULL;
    graph->edgePrerequisite = NULL;
    graph->edgeCapacity = 0;
    graph->sealed = 1;
    return BTRC_REALTIME_GRAPH_OK;
}

int btrcRealtimeGraphSealed(BtrcRealtimeGraph graph) { return graph != NULL && graph->sealed ? 1 : 0; }

int btrcRealtimeGraphTaskCount(BtrcRealtimeGraph graph) { return graph != NULL ? graph->taskCount : 0; }

int btrcRealtimeGraphDependencyCount(BtrcRealtimeGraph graph) { return graph != NULL ? graph->edgeCount : 0; }

int btrcRealtimeGraphLevelCount(BtrcRealtimeGraph graph) { return graph != NULL && graph->sealed ? graph->levelCount : 0; }

int btrcRealtimeGraphLevelOf(BtrcRealtimeGraph graph, int task) {
    if (graph == NULL || !graph->sealed || task < 0 || task >= graph->taskCount) { return -1; }
    return graph->level[task];
}

int btrcRealtimeGraphLevelSize(BtrcRealtimeGraph graph, int level) {
    if (graph == NULL || !graph->sealed || level < 0 || level >= graph->levelCount) { return 0; }
    return graph->levelStart[level + 1] - graph->levelStart[level];
}

int btrcRealtimeGraphTaskAt(BtrcRealtimeGraph graph, int level, int index) {
    if (index < 0 || index >= btrcRealtimeGraphLevelSize(graph, level)) { return -1; }
    return graph->order[graph->levelStart[level] + index];
}

void btrcRealtimeGraphClose(BtrcRealtimeGraph graph) {
    if (graph == NULL) { return; }
    freeSealedArrays(graph);
    free(graph->edgeTask);
    free(graph->edgePrerequisite);
    free(graph);
}

/* ---- the run protocol ---- */

/* Whether sequence a was issued after sequence b. */
static int newerSequence(uint32_t a, uint32_t b) { return (int32_t)(a - b) > 0; }

static void wakeSleepers(BtrcRealtimePool pool, int want) {
    if (want <= 0) { return; }
    int sleeping = atomic_load_explicit(&pool->sleepers, memory_order_relaxed);
    if (sleeping <= 0) { return; }
    atomic_fetch_add_explicit(&pool->wake, 1u, memory_order_release);
    btrcRealtimePlatformWake(pool->platform, &pool->wake, sleeping < want ? sleeping : want);
}

/* Claims up to `chunk` consecutive ready slots. Returns how many tasks it wrote
 * to `out`, 0 when no slot is ready yet, or -1 when the run is over or every
 * one of its tasks is claimed. */
static int claimTasks(BtrcRealtimeGraph graph, const RunJob *job, int *out) {
    uint32_t sequence = job->sequence;
    for (;;) {
        uint64_t word = atomic_load_explicit(&graph->claim, memory_order_acquire);
        if (SEQUENCE(word) != sequence || INDEX(word) >= (uint32_t)job->target) { return -1; }
        uint32_t head = INDEX(word);
        int take = 0;
        while (take < job->chunk && head + (uint32_t)take < (uint32_t)job->target) {
            uint64_t slot = atomic_load_explicit(&graph->ready[head + (uint32_t)take], memory_order_acquire);
            if (SEQUENCE(slot) != sequence) { break; }
            out[take++] = (int)INDEX(slot);
        }
        if (take == 0) { return 0; }
        if (atomic_compare_exchange_weak_explicit(&graph->claim, &word, word + (uint64_t)take, memory_order_acq_rel,
                                                  memory_order_acquire)) {
            return take;
        }
    }
}

static int runOver(BtrcRealtimeGraph graph, uint32_t sequence) {
    uint64_t word = atomic_load_explicit(&graph->claim, memory_order_acquire);
    return SEQUENCE(word) != sequence || INDEX(word) == CLOSED;
}

static int runFinished(BtrcRealtimeGraph graph, uint32_t sequence, int target) {
    uint64_t done = atomic_load_explicit(&graph->done, memory_order_acquire);
    return SEQUENCE(done) == sequence && INDEX(done) >= (uint32_t)target;
}

static void addDone(BtrcRealtimeGraph graph, uint32_t sequence, int count) {
    uint64_t done = atomic_load_explicit(&graph->done, memory_order_relaxed);
    while (SEQUENCE(done) == sequence &&
           !atomic_compare_exchange_weak_explicit(&graph->done, &done, done + (uint64_t)count, memory_order_acq_rel,
                                                  memory_order_relaxed)) {
    }
}

/* Counts down one prerequisite of `task`. Returns the prerequisites left, or -1
 * when the run is not the current one. */
static int countDown(BtrcRealtimeGraph graph, uint32_t sequence, int task) {
    uint64_t value = atomic_load_explicit(&graph->pending[task], memory_order_relaxed);
    while (SEQUENCE(value) == sequence && INDEX(value) > 0u) {
        if (atomic_compare_exchange_weak_explicit(&graph->pending[task], &value, value - 1u, memory_order_acq_rel,
                                                  memory_order_relaxed)) {
            return (int)INDEX(value) - 1;
        }
    }
    return -1;
}

/* Appends a task that became ready to the run's list. */
static void pushReady(BtrcRealtimeGraph graph, uint32_t sequence, int task) {
    uint64_t mine = TAG(sequence) | (uint64_t)(uint32_t)task;
    for (;;) {
        uint64_t tail = atomic_load_explicit(&graph->tail, memory_order_acquire);
        if (SEQUENCE(tail) != sequence || INDEX(tail) >= (uint32_t)graph->taskCount) { return; }
        uint32_t at = INDEX(tail);
        uint64_t old = atomic_load_explicit(&graph->ready[at], memory_order_relaxed);
        /* If `old` is a later run's value, the fence makes the tail CAS see that
         * run's closed tail and fail. */
        atomic_thread_fence(memory_order_acquire);
        if (!atomic_compare_exchange_weak_explicit(&graph->tail, &tail, tail + 1u, memory_order_acq_rel,
                                                   memory_order_relaxed)) {
            continue;
        }
        /* A slot only moves to a newer run: a late writer from an older run gives up. */
        while (!newerSequence(SEQUENCE(old), sequence)) {
            if (atomic_compare_exchange_weak_explicit(&graph->ready[at], &old, mine, memory_order_release,
                                                      memory_order_relaxed)) {
                return;
            }
        }
        return;
    }
}

/* Runs one claimed task, then releases the tasks waiting for it. `holdingMore`
 * is set when the calling thread has more claimed tasks to run, so every task
 * this one makes ready may go to a sleeping worker. */
static void runTask(BtrcRealtimePool pool, const RunJob *job, int task, int worker, int holdingMore) {
    BtrcRealtimeGraph graph = job->graph;
    if (atomic_exchange_explicit(&graph->busy[task], 1, memory_order_acq_rel) != 0) {
        /* Still running from a run that timed out: left out of this one. */
        if (pool != NULL) { atomic_fetch_add_explicit(&pool->skipped, 1LL, memory_order_relaxed); }
    } else {
        job->task(job->context, task, worker);
        atomic_store_explicit(&graph->busy[task], 0, memory_order_release);
    }
    if (job->level >= 0) { return; }
    int pushed = 0;
    for (int e = graph->successorStart[task]; e < graph->successorStart[task + 1]; e++) {
        int successor = graph->successors[e];
        if (countDown(graph, job->sequence, successor) == 0) {
            pushReady(graph, job->sequence, successor);
            pushed++;
        }
    }
    int spare = holdingMore ? pushed : pushed - 1;
    if (pool != NULL && spare > 0) {
        /* Pairs with the sleeper's count and re-check in sleepInRun and idleSleep. */
        atomic_thread_fence(memory_order_seq_cst);
        wakeSleepers(pool, spare);
    }
}

/* The calling thread's part of a run: claims and runs tasks until the run is
 * complete or the deadline passes. */
static int driveRun(BtrcRealtimePool pool, const RunJob *job, long long deadline) {
    int batch[BATCH];
    int length = 0;
    int position = 0;
    int finished = 0;
    for (unsigned int spins = 0u;;) {
        if (position < length) {
            int task = batch[position++];
            runTask(pool, job, task, 0, position < length);
            finished++;
            continue;
        }
        if (finished > 0) {
            addDone(job->graph, job->sequence, finished);
            finished = 0;
        }
        int claimed = claimTasks(job->graph, job, batch);
        if (claimed > 0) {
            length = claimed;
            position = 0;
            spins = 0u;
            continue;
        }
        if (runFinished(job->graph, job->sequence, job->target)) { return BTRC_REALTIME_RUN_COMPLETE; }
        if (deadline > 0 && (spins++ & 63u) == 0u && btrcRealtimePlatformNow() >= deadline) {
            return BTRC_REALTIME_RUN_TIMED_OUT;
        }
        cpuRelax();
    }
}

static void runInline(BtrcRealtimePool pool, BtrcRealtimeGraph graph, int level, BtrcRealtimeTask task, void *context) {
    int first = level < 0 ? 0 : graph->levelStart[level];
    int last = level < 0 ? graph->taskCount : graph->levelStart[level + 1];
    for (int i = first; i < last; i++) {
        int t = graph->order[i];
        if (atomic_exchange_explicit(&graph->busy[t], 1, memory_order_acq_rel) != 0) {
            if (pool != NULL) { atomic_fetch_add_explicit(&pool->skipped, 1LL, memory_order_relaxed); }
            continue;
        }
        task(context, t, 0);
        atomic_store_explicit(&graph->busy[t], 0, memory_order_release);
    }
}

int btrcRealtimePoolRun(BtrcRealtimePool pool, BtrcRealtimeGraph graph, int level, BtrcRealtimeTask task, void *context,
                        long long timeoutNanoseconds) {
    if (graph == NULL || !graph->sealed || task == NULL || level < -1 || level >= graph->levelCount) {
        return BTRC_REALTIME_RUN_INVALID;
    }
    if (graph->taskCount == 0) { return BTRC_REALTIME_RUN_COMPLETE; }
    if (pool == NULL || pool->workerCount == 0) {
        runInline(pool, graph, level, task, context);
        if (pool != NULL) { atomic_fetch_add_explicit(&pool->runs, 1LL, memory_order_relaxed); }
        return BTRC_REALTIME_RUN_COMPLETE;
    }
    long long deadline = timeoutNanoseconds > 0 ? btrcRealtimePlatformNow() + timeoutNanoseconds : 0;
    uint32_t sequence = graph->sequence + 1u;
    if (sequence == 0u) { sequence = 1u; }
    graph->sequence = sequence;
    uint64_t tag = TAG(sequence);
    int first = level < 0 ? 0 : graph->levelStart[level];
    int roots = level < 0 ? graph->levelStart[1] : graph->levelStart[level + 1] - first;
    int target = level < 0 ? graph->taskCount : roots;
    int chunk = roots / ((pool->workerCount + 1) * 4);
    chunk = chunk < 1 ? 1 : (chunk > BATCH ? BATCH : chunk);
    /* Close the run's words under the new sequence before anything else, so a
     * worker that reads the new task fields or list slots fails its CAS on them. */
    atomic_store_explicit(&graph->claim, tag | CLOSED, memory_order_relaxed);
    atomic_store_explicit(&graph->tail, tag | CLOSED, memory_order_relaxed);
    atomic_thread_fence(memory_order_release);
    atomic_store_explicit(&graph->task, task, memory_order_relaxed);
    atomic_store_explicit(&graph->context, context, memory_order_relaxed);
    atomic_store_explicit(&graph->runLevel, level, memory_order_relaxed);
    atomic_store_explicit(&graph->target, target, memory_order_relaxed);
    atomic_store_explicit(&graph->chunk, chunk, memory_order_relaxed);
    if (level < 0) {
        for (int t = 0; t < graph->taskCount; t++) {
            atomic_store_explicit(&graph->pending[t], tag | (uint64_t)(uint32_t)graph->indegree[t], memory_order_relaxed);
        }
    }
    for (int i = 0; i < roots; i++) {
        atomic_store_explicit(&graph->ready[i], tag | (uint64_t)(uint32_t)graph->order[first + i], memory_order_relaxed);
    }
    atomic_store_explicit(&graph->done, tag, memory_order_relaxed);
    atomic_store_explicit(&graph->tail, tag | (uint64_t)(uint32_t)roots, memory_order_relaxed);
    atomic_store_explicit(&pool->graph, graph, memory_order_release);
    atomic_store_explicit(&graph->claim, tag, memory_order_release);
    /* Pairs with the sleeper's count and re-check: either a sleeper is counted
     * here or it sees the open run. */
    atomic_thread_fence(memory_order_seq_cst);
    wakeSleepers(pool, roots - 1);
    RunJob job = {graph, sequence, task, context, level, target, chunk};
    int status = driveRun(pool, &job, deadline);
    atomic_store_explicit(&graph->claim, tag | CLOSED, memory_order_release);
    atomic_store_explicit(&pool->graph, (BtrcRealtimeGraph)NULL, memory_order_release);
    atomic_fetch_add_explicit(&pool->runs, 1LL, memory_order_relaxed);
    if (status == BTRC_REALTIME_RUN_TIMED_OUT) { atomic_fetch_add_explicit(&pool->timeouts, 1LL, memory_order_relaxed); }
    return status;
}

void btrcRealtimePoolBeginPeriod(BtrcRealtimePool pool) {
    if (pool == NULL) { return; }
    atomic_store_explicit(&pool->periodActive, 1, memory_order_release);
    btrcRealtimePlatformPeriodBegin(pool->platform, btrcRealtimePlatformNow());
}

void btrcRealtimePoolEndPeriod(BtrcRealtimePool pool) {
    if (pool == NULL) { return; }
    atomic_store_explicit(&pool->periodActive, 0, memory_order_release);
    btrcRealtimePlatformPeriodEnd(pool->platform, btrcRealtimePlatformNow());
}

long long btrcRealtimeNowNanoseconds(void) { return btrcRealtimePlatformNow(); }

/* ---- workers ---- */

/* Joins the open run if there is one, holding its graph until the caller
 * clears `holding`. */
static int joinRun(BtrcRealtimePool pool, WorkerRecord *self, RunJob *job) {
    if (atomic_load_explicit(&pool->graph, memory_order_acquire) == NULL) { return 0; }
    atomic_store_explicit(&self->holding, 1, memory_order_seq_cst);
    BtrcRealtimeGraph graph = atomic_load_explicit(&pool->graph, memory_order_seq_cst);
    if (graph != NULL) {
        uint64_t word = atomic_load_explicit(&graph->claim, memory_order_acquire);
        if (INDEX(word) < (uint32_t)graph->taskCount) {
            job->task = atomic_load_explicit(&graph->task, memory_order_relaxed);
            job->context = atomic_load_explicit(&graph->context, memory_order_relaxed);
            job->level = atomic_load_explicit(&graph->runLevel, memory_order_relaxed);
            job->target = atomic_load_explicit(&graph->target, memory_order_relaxed);
            job->chunk = atomic_load_explicit(&graph->chunk, memory_order_relaxed);
            atomic_thread_fence(memory_order_acquire);
            if (SEQUENCE(atomic_load_explicit(&graph->claim, memory_order_relaxed)) == SEQUENCE(word) && job->task != NULL) {
                job->graph = graph;
                job->sequence = SEQUENCE(word);
                return 1;
            }
        }
    }
    atomic_store_explicit(&self->holding, 0, memory_order_release);
    return 0;
}

/* Whether the open run has a ready slot. Holds the graph while it looks. */
static int readyWork(BtrcRealtimePool pool, WorkerRecord *self) {
    atomic_store_explicit(&self->holding, 1, memory_order_seq_cst);
    int ready = 0;
    BtrcRealtimeGraph graph = atomic_load_explicit(&pool->graph, memory_order_seq_cst);
    if (graph != NULL) {
        uint64_t word = atomic_load_explicit(&graph->claim, memory_order_seq_cst);
        uint32_t head = INDEX(word);
        if (head < (uint32_t)graph->taskCount) {
            ready = SEQUENCE(atomic_load_explicit(&graph->ready[head], memory_order_seq_cst)) == SEQUENCE(word);
        }
    }
    atomic_store_explicit(&self->holding, 0, memory_order_release);
    return ready;
}

static void idleSleep(BtrcRealtimePool pool, WorkerRecord *self) {
    uint32_t seen = atomic_load_explicit(&pool->wake, memory_order_acquire);
    atomic_fetch_add_explicit(&pool->sleepers, 1, memory_order_seq_cst);
    if (atomic_load_explicit(&pool->quit, memory_order_seq_cst) == 0 && !readyWork(pool, self)) {
        btrcRealtimePlatformWait(pool->platform, &pool->wake, seen, IDLE_SLEEP_NANOSECONDS);
    }
    atomic_fetch_sub_explicit(&pool->sleepers, 1, memory_order_release);
}

/* A worker in a run with nothing ready: sleeps until a task is pushed, the run
 * ends or the pool quits. The worker already holds the graph. */
static void sleepInRun(BtrcRealtimePool pool, const RunJob *job) {
    BtrcRealtimeGraph graph = job->graph;
    uint32_t seen = atomic_load_explicit(&pool->wake, memory_order_acquire);
    atomic_fetch_add_explicit(&pool->sleepers, 1, memory_order_seq_cst);
    uint64_t word = atomic_load_explicit(&graph->claim, memory_order_seq_cst);
    int over = SEQUENCE(word) != job->sequence || INDEX(word) >= (uint32_t)job->target;
    int ready = !over && SEQUENCE(atomic_load_explicit(&graph->ready[INDEX(word)], memory_order_seq_cst)) == job->sequence;
    if (!over && !ready && atomic_load_explicit(&pool->quit, memory_order_seq_cst) == 0) {
        btrcRealtimePlatformWait(pool->platform, &pool->wake, seen, IDLE_SLEEP_NANOSECONDS);
    }
    atomic_fetch_sub_explicit(&pool->sleepers, 1, memory_order_release);
}

static void workRun(BtrcRealtimePool pool, WorkerRecord *self, const RunJob *job) {
    int batch[BATCH];
    int length = 0;
    int position = 0;
    int finished = 0;
    long long ran = 0;
    long long spinStart = 0;
    for (unsigned int spins = 0u;;) {
        if (position < length) {
            /* A batch from a run that was closed is dropped. */
            if (runOver(job->graph, job->sequence)) { break; }
            int task = batch[position++];
            runTask(pool, job, task, self->index, position < length);
            finished++;
            ran++;
            if ((ran & 63) == 0) { btrcRealtimePlatformWorkerYield(pool->platform, btrcRealtimePlatformNow()); }
            continue;
        }
        if (finished > 0) {
            addDone(job->graph, job->sequence, finished);
            finished = 0;
        }
        int claimed = claimTasks(job->graph, job, batch);
        if (claimed < 0) { break; }
        if (claimed > 0) {
            length = claimed;
            position = 0;
            spins = 0u;
            spinStart = 0;
            continue;
        }
        if (runFinished(job->graph, job->sequence, job->target)) { break; }
        if ((spins++ & 63u) == 0u) {
            long long now = btrcRealtimePlatformNow();
            btrcRealtimePlatformWorkerYield(pool->platform, now);
            if (spinStart == 0) {
                spinStart = now;
            } else if (now - spinStart >= pool->spinNanoseconds) {
                sleepInRun(pool, job);
                spinStart = 0;
                continue;
            }
        }
        cpuRelax();
    }
    if (ran > 0) {
        long long total = atomic_load_explicit(&self->tasks, memory_order_relaxed);
        atomic_store_explicit(&self->tasks, total + ran, memory_order_relaxed);
    }
}

static void *workerMain(void *argument) {
    WorkerRecord *self = argument;
    BtrcRealtimePool pool = self->pool;
    atomic_store_explicit(&self->promoted, btrcRealtimePlatformWorkerBegin(pool->platform, self->index), memory_order_relaxed);
    atomic_store_explicit(&self->began, 1, memory_order_release);
    btrcRealtimePlatformWorkerIdle(pool->platform, self->index);
    long long idleSince = btrcRealtimePlatformNow();
    for (unsigned int spins = 0u;;) {
        if (atomic_load_explicit(&pool->quit, memory_order_acquire) != 0) { break; }
        RunJob job;
        if (joinRun(pool, self, &job)) {
            workRun(pool, self, &job);
            atomic_store_explicit(&self->holding, 0, memory_order_release);
            idleSince = btrcRealtimePlatformNow();
            spins = 0u;
            continue;
        }
        if (atomic_load_explicit(&pool->periodActive, memory_order_acquire) != 0) {
            if ((++spins & 63u) != 0u) {
                cpuRelax();
                continue;
            }
            long long now = btrcRealtimePlatformNow();
            btrcRealtimePlatformWorkerYield(pool->platform, now);
            if (now - idleSince < pool->spinNanoseconds) {
                cpuRelax();
                continue;
            }
        }
        if (atomic_load_explicit(&self->promoted, memory_order_relaxed) != 0 && !btrcRealtimePlatformWorkerRealtime(pool->platform)) {
            atomic_store_explicit(&self->promoted, 0, memory_order_relaxed);
        }
        btrcRealtimePlatformWorkerIdle(pool->platform, self->index);
        idleSleep(pool, self);
        idleSince = btrcRealtimePlatformNow();
        spins = 0u;
    }
    btrcRealtimePlatformWorkerEnd(pool->platform, self->index);
    return NULL;
}

/* ---- pools ---- */

BtrcRealtimePool btrcRealtimePoolOpen(int workers, long long periodNanoseconds) {
    if (workers < 0) { workers = 0; }
    if (workers > BTRC_REALTIME_MAX_WORKERS) { workers = BTRC_REALTIME_MAX_WORKERS; }
    if (periodNanoseconds < 0) { periodNanoseconds = 0; }
    BtrcRealtimePool pool = calloc(1, sizeof *pool);
    if (pool == NULL) { return NULL; }
    if (workers > 0) {
        pool->workers = calloc((size_t)workers, sizeof(WorkerRecord));
        if (pool->workers == NULL) {
            free(pool);
            return NULL;
        }
    }
    pool->platform = btrcRealtimePlatformOpen(workers, periodNanoseconds);
    if (pool->platform == NULL) {
        free(pool->workers);
        free(pool);
        return NULL;
    }
    pool->periodNanoseconds = periodNanoseconds;
    pool->spinNanoseconds = periodNanoseconds > 0 && periodNanoseconds / 4 < DEFAULT_SPIN_NANOSECONDS ? periodNanoseconds / 4
                                                                                                       : DEFAULT_SPIN_NANOSECONDS;
    atomic_init(&pool->graph, (BtrcRealtimeGraph)NULL);
    atomic_init(&pool->periodActive, 0);
    atomic_init(&pool->quit, 0);
    atomic_init(&pool->wake, 0u);
    atomic_init(&pool->sleepers, 0);
    atomic_init(&pool->runs, 0LL);
    atomic_init(&pool->timeouts, 0LL);
    atomic_init(&pool->skipped, 0LL);
    int started = 0;
    for (int i = 0; i < workers; i++) {
        WorkerRecord *record = &pool->workers[i];
        record->pool = pool;
        record->index = i + 1;
        atomic_init(&record->began, 0);
        atomic_init(&record->promoted, 0);
        atomic_init(&record->holding, 0);
        atomic_init(&record->tasks, 0LL);
        if (btrcRealtimePlatformStart(pool->platform, i + 1, workerMain, record) != 0) { break; }
        started++;
    }
    pool->workerCount = started;
    long long waitUntil = btrcRealtimePlatformNow() + START_WAIT_NANOSECONDS;
    for (int i = 0; i < started; i++) {
        while (atomic_load_explicit(&pool->workers[i].began, memory_order_acquire) == 0 && btrcRealtimePlatformNow() < waitUntil) {
            btrcRealtimePlatformSleep(100000LL);
        }
    }
    int promoted[BTRC_REALTIME_MAX_WORKERS];
    for (int i = 0; i < started; i++) { promoted[i] = atomic_load_explicit(&pool->workers[i].promoted, memory_order_relaxed); }
    btrcRealtimePlatformAfterStart(pool->platform, started, promoted);
    for (int i = 0; i < started; i++) {
        atomic_store_explicit(&pool->workers[i].promoted, promoted[i], memory_order_relaxed);
    }
    return pool;
}

int btrcRealtimePoolWorkers(BtrcRealtimePool pool) { return pool != NULL ? pool->workerCount : 0; }

int btrcRealtimePoolPromotedWorkers(BtrcRealtimePool pool) {
    if (pool == NULL) { return 0; }
    /* A worker the system later demoted clears its flag when it next idles. */
    int promoted = 0;
    for (int i = 0; i < pool->workerCount; i++) { promoted += atomic_load_explicit(&pool->workers[i].promoted, memory_order_relaxed); }
    return promoted;
}

long long btrcRealtimePoolPeriodNanoseconds(BtrcRealtimePool pool) { return pool != NULL ? pool->periodNanoseconds : 0; }

long long btrcRealtimePoolRuns(BtrcRealtimePool pool) {
    return pool != NULL ? atomic_load_explicit(&pool->runs, memory_order_relaxed) : 0;
}

long long btrcRealtimePoolTimeouts(BtrcRealtimePool pool) {
    return pool != NULL ? atomic_load_explicit(&pool->timeouts, memory_order_relaxed) : 0;
}

long long btrcRealtimePoolSkippedTasks(BtrcRealtimePool pool) {
    return pool != NULL ? atomic_load_explicit(&pool->skipped, memory_order_relaxed) : 0;
}

long long btrcRealtimePoolWorkerTasks(BtrcRealtimePool pool) {
    long long total = 0;
    for (int i = 0; pool != NULL && i < pool->workerCount; i++) {
        total += atomic_load_explicit(&pool->workers[i].tasks, memory_order_relaxed);
    }
    return total;
}

static int anyHolding(BtrcRealtimePool pool) {
    for (int i = 0; i < pool->workerCount; i++) {
        if (atomic_load_explicit(&pool->workers[i].holding, memory_order_seq_cst) != 0) { return 1; }
    }
    return 0;
}

int btrcRealtimePoolWaitIdle(BtrcRealtimePool pool, int milliseconds) {
    if (pool == NULL) { return 1; }
    /* Workers asleep inside a run that ended notice at once. */
    atomic_fetch_add_explicit(&pool->wake, 1u, memory_order_seq_cst);
    btrcRealtimePlatformWake(pool->platform, &pool->wake, INT_MAX);
    long long until = btrcRealtimePlatformNow() + (long long)(milliseconds > 0 ? milliseconds : 0) * 1000000LL;
    for (;;) {
        if (atomic_load_explicit(&pool->graph, memory_order_seq_cst) == NULL && !anyHolding(pool)) { return 1; }
        if (btrcRealtimePlatformNow() >= until) { return 0; }
        btrcRealtimePlatformSleep(200000LL);
    }
}

int btrcRealtimePoolJoinDeviceWorkgroup(BtrcRealtimePool pool, const char *deviceId) {
    return pool != NULL ? btrcRealtimePlatformUseDevice(pool->platform, deviceId) : 0;
}

int btrcRealtimePoolJoinNewWorkInterval(BtrcRealtimePool pool) {
    return pool != NULL ? btrcRealtimePlatformUseInterval(pool->platform) : 0;
}

void btrcRealtimePoolLeaveWorkgroup(BtrcRealtimePool pool) {
    if (pool != NULL) { btrcRealtimePlatformClearWorkgroup(pool->platform); }
}

int btrcRealtimePoolWorkgroup(BtrcRealtimePool pool) {
    return pool != NULL ? btrcRealtimePlatformWorkgroupKind(pool->platform) : BTRC_REALTIME_WORKGROUP_NONE;
}

void btrcRealtimePoolClose(BtrcRealtimePool pool) {
    if (pool == NULL) { return; }
    atomic_store_explicit(&pool->quit, 1, memory_order_seq_cst);
    atomic_fetch_add_explicit(&pool->wake, 1u, memory_order_seq_cst);
    btrcRealtimePlatformWake(pool->platform, &pool->wake, INT_MAX);
    for (int i = 0; i < pool->workerCount; i++) { btrcRealtimePlatformJoin(pool->platform, i + 1); }
    btrcRealtimePlatformClose(pool->platform);
    free(pool->workers);
    free(pool);
}

/* ---- threads ---- */

int btrcRealtimePromoteCurrentThread(long long periodNanoseconds) {
    return btrcRealtimePlatformPromoteCurrent(periodNanoseconds < 0 ? 0 : periodNanoseconds);
}

int btrcRealtimePerformanceCores(void) {
    int cores = btrcRealtimePlatformPerformanceCores();
    return cores > 0 ? cores : 1;
}
