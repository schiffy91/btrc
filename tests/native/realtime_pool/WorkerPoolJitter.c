/* Jitter benchmark of the realtime worker pool.
 *
 * A thread with the pool's realtime scheduling wakes once per device period
 * (128 frames at 48 kHz) and renders a mixer graph: tracks that each run a
 * chain of biquad filters over the block, buses that sum and filter eight
 * tracks each, and a master that sums the buses. It does this inline on the
 * one thread, then through pools of several sizes, and prints for each the
 * render time's median, 99th percentile, 99.9th percentile and maximum, the
 * worst lateness of the wake-up and how many periods the render overran.
 *
 *     WorkerPoolJitter [periods] [tracks] [stages]
 *
 * Every render is checked against the first inline render, so the benchmark
 * also fails when a run computes something else. */

#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "WorkerPool.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define FRAMES 128
#define TRACKS_PER_BUS 8
#define PERIOD_NS 2666667LL

typedef struct Biquad {
    float b0, b1, b2, a1, a2;
    float z1, z2;
} Biquad;

typedef struct Mixer {
    int tracks;
    int buses;
    int stages;
    Biquad *filters;   /* stages per node, tracks then buses */
    float *blocks;     /* FRAMES per node, tracks then buses then master */
    float *seeds;      /* FRAMES per track */
} Mixer;

static void filterBlock(Biquad *chain, int stages, float *block) {
    for (int s = 0; s < stages; s++) {
        Biquad *f = &chain[s];
        float z1 = f->z1, z2 = f->z2;
        for (int i = 0; i < FRAMES; i++) {
            float in = block[i];
            float out = f->b0 * in + z1;
            z1 = f->b1 * in - f->a1 * out + z2;
            z2 = f->b2 * in - f->a2 * out;
            block[i] = out;
        }
        f->z1 = z1;
        f->z2 = z2;
    }
}

static void render(void *context, int task, int worker) {
    (void)worker;
    Mixer *mixer = context;
    float *block = mixer->blocks + (size_t)task * FRAMES;
    if (task < mixer->tracks) {
        memcpy(block, mixer->seeds + (size_t)task * FRAMES, sizeof(float) * FRAMES);
        filterBlock(mixer->filters + (size_t)task * (size_t)mixer->stages, mixer->stages, block);
    } else if (task < mixer->tracks + mixer->buses) {
        int bus = task - mixer->tracks;
        memset(block, 0, sizeof(float) * FRAMES);
        for (int t = bus * TRACKS_PER_BUS; t < (bus + 1) * TRACKS_PER_BUS && t < mixer->tracks; t++) {
            const float *source = mixer->blocks + (size_t)t * FRAMES;
            for (int i = 0; i < FRAMES; i++) { block[i] += source[i]; }
        }
        filterBlock(mixer->filters + (size_t)task * (size_t)mixer->stages, mixer->stages, block);
    } else {
        memset(block, 0, sizeof(float) * FRAMES);
        for (int b = 0; b < mixer->buses; b++) {
            const float *source = mixer->blocks + (size_t)(mixer->tracks + b) * FRAMES;
            for (int i = 0; i < FRAMES; i++) { block[i] += source[i]; }
        }
    }
}

static void resetFilters(Mixer *mixer) {
    int nodes = mixer->tracks + mixer->buses;
    for (int n = 0; n < nodes * mixer->stages; n++) {
        Biquad *f = &mixer->filters[n];
        double w = 0.05 + 0.3 * (double)(n % 17) / 17.0, q = 0.9;
        double alpha = sin(w) / (2.0 * q), a0 = 1.0 + alpha;
        f->b0 = (float)((1.0 - cos(w)) / 2.0 / a0);
        f->b1 = (float)((1.0 - cos(w)) / a0);
        f->b2 = f->b0;
        f->a1 = (float)(-2.0 * cos(w) / a0);
        f->a2 = (float)((1.0 - alpha) / a0);
        f->z1 = 0.0f;
        f->z2 = 0.0f;
    }
}

static int compareLong(const void *left, const void *right) {
    long long a = *(const long long *)left, b = *(const long long *)right;
    return (a > b) - (a < b);
}

static void sleepUntil(long long deadline) {
    for (;;) {
        long long left = deadline - btrcRealtimeNowNanoseconds();
        if (left <= 0) { return; }
        if (left > 300000LL) {
#if defined(_WIN32)
            (void)left;
#else
            struct timespec pause = {0, (long)(left - 250000LL)};
            nanosleep(&pause, NULL);
#endif
        }
    }
}

/* Renders `periods` periods paced at the device period; returns 0 when every
 * render matched the reference master block. */
static int measure(const char *label, Mixer *mixer, BtrcRealtimeGraph graph, int workers, int periods,
                   float *reference, long long *renderTimes) {
    BtrcRealtimePool pool = workers > 0 ? btrcRealtimePoolOpen(workers, PERIOD_NS) : NULL;
    if (workers > 0 && pool == NULL) { return 1; }
    resetFilters(mixer);
    float *master = mixer->blocks + (size_t)(mixer->tracks + mixer->buses) * FRAMES;
    int mismatches = 0, overruns = 0;
    long long worstLate = 0, deadline = btrcRealtimeNowNanoseconds() + PERIOD_NS;
    for (int p = 0; p < periods; p++) {
        sleepUntil(deadline);
        long long start = btrcRealtimeNowNanoseconds();
        if (start - deadline > worstLate) { worstLate = start - deadline; }
        btrcRealtimePoolBeginPeriod(pool);
        int status = btrcRealtimePoolRun(pool, graph, -1, render, mixer, PERIOD_NS);
        btrcRealtimePoolEndPeriod(pool);
        long long took = btrcRealtimeNowNanoseconds() - start;
        renderTimes[p] = took;
        if (took > PERIOD_NS) { overruns++; }
        if (status != BTRC_REALTIME_RUN_COMPLETE) { mismatches++; }
        if (memcmp(reference + (size_t)p * FRAMES, master, sizeof(float) * FRAMES) != 0) {
            mismatches++;
        }
        deadline += PERIOD_NS;
        if (btrcRealtimeNowNanoseconds() > deadline) { deadline = btrcRealtimeNowNanoseconds() + PERIOD_NS; }
    }
    int promoted = btrcRealtimePoolPromotedWorkers(pool);
    if (pool != NULL && !btrcRealtimePoolWaitIdle(pool, 2000)) { mismatches++; }
    btrcRealtimePoolClose(pool);
    qsort(renderTimes, (size_t)periods, sizeof(long long), compareLong);
    long long p50 = renderTimes[periods / 2];
    long long p99 = renderTimes[(int)((long long)periods * 99 / 100)];
    long long p999 = renderTimes[(int)((long long)periods * 999 / 1000)];
    long long worst = renderTimes[periods - 1];
    printf("%-10s workers %2d (%2d promoted)  render p50 %6.1f us  p99 %6.1f us  p99.9 %6.1f us  max %7.1f us  "
           "wake late max %6.1f us  overruns %d of %d\n",
           label, workers, promoted, (double)p50 / 1000.0, (double)p99 / 1000.0, (double)p999 / 1000.0,
           (double)worst / 1000.0, (double)worstLate / 1000.0, overruns, periods);
    if (mismatches != 0) { fprintf(stderr, "%s: %d periods differed from the inline render\n", label, mismatches); }
    return mismatches != 0;
}

int main(int argc, char **argv) {
    int periods = argc > 1 ? atoi(argv[1]) : 6000;
    int tracks = argc > 2 ? atoi(argv[2]) : 96;
    int stages = argc > 3 ? atoi(argv[3]) : 24;
    if (periods < 10 || tracks < 1 || stages < 1) { return 2; }
    Mixer mixer;
    mixer.tracks = tracks;
    mixer.buses = (tracks + TRACKS_PER_BUS - 1) / TRACKS_PER_BUS;
    mixer.stages = stages;
    int nodes = mixer.tracks + mixer.buses + 1;
    mixer.filters = calloc((size_t)(mixer.tracks + mixer.buses) * (size_t)stages, sizeof(Biquad));
    mixer.blocks = calloc((size_t)nodes * FRAMES, sizeof(float));
    mixer.seeds = calloc((size_t)tracks * FRAMES, sizeof(float));
    float *reference = calloc((size_t)periods * FRAMES, sizeof(float));
    long long *renderTimes = calloc((size_t)periods, sizeof(long long));
    if (mixer.filters == NULL || mixer.blocks == NULL || mixer.seeds == NULL || reference == NULL || renderTimes == NULL) {
        return 2;
    }
    for (int i = 0; i < tracks * FRAMES; i++) { mixer.seeds[i] = (float)((i * 7919) % 2003) / 1001.0f - 1.0f; }

    BtrcRealtimeGraph graph = btrcRealtimeGraphOpen(nodes);
    for (int bus = 0; bus < mixer.buses; bus++) {
        for (int t = bus * TRACKS_PER_BUS; t < (bus + 1) * TRACKS_PER_BUS && t < tracks; t++) {
            btrcRealtimeGraphDepend(graph, tracks + bus, t);
        }
        btrcRealtimeGraphDepend(graph, nodes - 1, tracks + bus);
    }
    if (btrcRealtimeGraphSeal(graph) != BTRC_REALTIME_GRAPH_OK) { return 2; }

    /* The reference: every period rendered once on this thread. */
    resetFilters(&mixer);
    float *master = mixer.blocks + (size_t)(tracks + mixer.buses) * FRAMES;
    for (int p = 0; p < periods; p++) {
        btrcRealtimePoolRun(NULL, graph, -1, render, &mixer, 0LL);
        memcpy(reference + (size_t)p * FRAMES, master, sizeof(float) * FRAMES);
    }

    int promoted = btrcRealtimePromoteCurrentThread(PERIOD_NS);
    int cores = btrcRealtimePerformanceCores();
    printf("%d tracks, %d buses, %d biquads per node, %d frames per %.3f ms period; %d performance cores; "
           "calling thread %s\n",
           tracks, mixer.buses, stages, FRAMES, (double)PERIOD_NS / 1e6, cores, promoted ? "promoted" : "not promoted");
    int failed = measure("inline", &mixer, graph, 0, periods, reference, renderTimes);
    int counts[3] = {1, 3, cores - 1 > 15 ? 15 : cores - 1};
    for (int c = 0; c < 3; c++) {
        if (counts[c] < 1 || (c == 2 && counts[c] <= 3)) { continue; }
        failed |= measure("pool", &mixer, graph, counts[c], periods, reference, renderTimes);
    }
    btrcRealtimeGraphClose(graph);
    free(mixer.filters);
    free(mixer.blocks);
    free(mixer.seeds);
    free(reference);
    free(renderTimes);
    return failed;
}
