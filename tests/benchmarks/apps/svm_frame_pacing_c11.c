/* Pure C11 competitive baseline for tests/benchmarks/apps/SvmFramePacingBench.btrc.
 * Uses identical deterministic work and FNV-1a checksum so timings, RSS, and
 * allocation counts compare apples-to-apples against btrc. */

#define _POSIX_C_SOURCE 200809L

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

typedef struct {
    int width;
    int height;
    int cursorVisible;
    int captured;
    unsigned long long frameSerial;
} DirtyViewState;

static long long monotonic_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000000LL + (long long)ts.tv_nsec;
}

static void sort_doubles(double *values, int count) {
    for (int i = 1; i < count; i++) {
        double key = values[i];
        int j = i - 1;
        while (j >= 0 && values[j] > key) {
            values[j + 1] = values[j];
            j--;
        }
        values[j + 1] = key;
    }
}

static double percentile_at(const double *sorted, int count, double q) {
    int idx = (int)((double)(count - 1) * q + 0.5);
    if (idx < 0) idx = 0;
    if (idx >= count) idx = count - 1;
    return sorted[idx];
}

int main(void) {
    const int frames = 1200;
    const int tile_bytes = 65536;
    unsigned long long checksum = 14695981039346656037ULL;

    double *frame_us = (double *)malloc((size_t)frames * sizeof(double));
    unsigned char *tile = (unsigned char *)calloc((size_t)tile_bytes, 1);
    int *pointer_batch = (int *)malloc(32u * sizeof(int));
    if (!frame_us || !tile || !pointer_batch) {
        free(frame_us);
        free(tile);
        free(pointer_batch);
        return 2;
    }

    DirtyViewState last = {1280, 720, 0, 1, 0ULL};
    int skipped = 0;
    int applied = 0;
    int stalls = 0;

    long long total_start = monotonic_ns();
    for (int f = 0; f < frames; f++) {
        long long f_start = monotonic_ns();

        int base = (f * 37) & 255;
        for (int i = 0; i < tile_bytes; i += 256) {
            tile[i] = (unsigned char)((base + (i >> 8)) & 255);
        }

        int next_width = (f == 600) ? 1920 : last.width;
        int next_height = (f == 600) ? 1080 : last.height;
        int next_cursor = 0;
        int next_captured = 1;
        if (next_width != last.width || next_height != last.height ||
            next_cursor != last.cursorVisible || next_captured != last.captured) {
            last.width = next_width;
            last.height = next_height;
            last.cursorVisible = next_cursor;
            last.captured = next_captured;
            applied++;
        } else {
            skipped++;
        }
        last.frameSerial++;

        unsigned int ptr_mix = 0u;
        for (int p = 0; p < 32; p++) {
            int px = (f * 3 + p * 7) & 2047;
            int py = (f * 5 + p * 11) & 1023;
            pointer_batch[p] = (px << 11) | py;
            ptr_mix = (ptr_mix * 31u + (unsigned int)pointer_batch[p]) & 2147483647u;
        }
        unsigned long long mix = (unsigned long long)ptr_mix ^
                                 ((unsigned long long)tile[(f * 256) & (tile_bytes - 1)] << 32) ^
                                 last.frameSerial;
        checksum = (checksum ^ mix) * 1099511628211ULL;

        long long f_end = monotonic_ns();
        double us = (double)(f_end - f_start) / 1000.0;
        if (us > 8330.0) stalls++;
        frame_us[f] = us;
    }
    long long total_ns = monotonic_ns() - total_start;
    double total_ms = (double)total_ns / 1000000.0;

    double mean = 0.0;
    for (int i = 0; i < frames; i++) mean += frame_us[i];
    mean /= (double)frames;
    double var_sum = 0.0;
    for (int i = 0; i < frames; i++) {
        double d = frame_us[i] - mean;
        var_sum += d * d;
    }
    double stdev_us = sqrt(var_sum / (double)frames);

    sort_doubles(frame_us, frames);
    double p50 = percentile_at(frame_us, frames, 0.50);
    double p99 = percentile_at(frame_us, frames, 0.99);
    double low1 = percentile_at(frame_us, frames, 0.99);
    double low01 = percentile_at(frame_us, frames, 0.999);
    double max_us = frame_us[frames - 1];

    printf("APP_BENCH|svm_frame_pacing|%d|%.6f|%.6f|%.6f|%.6f|%.6f|%.6f|%.6f|%d|%d|%d|%llu\n",
           frames, total_ms, p50, p99, low1, low01, max_us, stdev_us, stalls, skipped, applied, checksum);

    free(frame_us);
    free(tile);
    free(pointer_batch);
    return stalls == 0 ? 0 : 1;
}
