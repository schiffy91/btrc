/* Tier 2 GenMC weak-memory + C11 multi-threaded proof harness for
 * src/stdlib/Media/Realtime/SPSC.btrc.
 *
 * Models the exact C11 <stdatomic.h> memory orderings used by SPSCQueues:
 *  - Producer: relaxed load write_cursor, acquire load read_cursor, plain copy,
 *    release store write_cursor.
 *  - Consumer: relaxed load read_cursor, acquire load write_cursor, plain copy,
 *    release store read_cursor.
 *
 * Verifies:
 *  1. Zero data races under RC11 / GenMC weak memory.
 *  2. Exact FIFO linearizability with zero lost, duplicated, or corrupted items.
 *  3. Ring wraparound safety across capacities 1, 2, 3, and 7. */

#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>

#if defined(GENMC) || defined(__GENMC__)
#define BTRC_GENMC_MODE 1
#else
#define BTRC_GENMC_MODE 0
#endif

typedef struct {
    uint64_t seq;
    uint64_t check;
} SpscPayload;

typedef struct {
    SpscPayload* values;
    uint32_t slot_count;
    _Atomic uint32_t write_cursor;
    _Atomic uint32_t read_cursor;
} SpscRing;

static uint32_t spsc_next_cursor(uint32_t cursor, uint32_t slot_count) {
    cursor++;
    return cursor == slot_count ? 0u : cursor;
}

static void spsc_init(SpscRing* q, uint32_t capacity) {
    assert(capacity > 0u);
    q->slot_count = capacity + 1u;
    q->values = (SpscPayload*)calloc(q->slot_count, sizeof(SpscPayload));
    assert(q->values != NULL);
    atomic_init(&q->write_cursor, 0u);
    atomic_init(&q->read_cursor, 0u);
}

static void spsc_destroy(SpscRing* q) {
    free(q->values);
    q->values = NULL;
}

static bool spsc_try_push(SpscRing* q, SpscPayload value) {
    uint32_t write_pos = atomic_load_explicit(&q->write_cursor, memory_order_relaxed);
    uint32_t next_write = spsc_next_cursor(write_pos, q->slot_count);
    uint32_t read_pos = atomic_load_explicit(&q->read_cursor, memory_order_acquire);
    if (next_write == read_pos) {
        return false;
    }
    q->values[write_pos] = value;
    atomic_store_explicit(&q->write_cursor, next_write, memory_order_release);
    return true;
}

static bool spsc_try_pop(SpscRing* q, SpscPayload* out) {
    uint32_t read_pos = atomic_load_explicit(&q->read_cursor, memory_order_relaxed);
    uint32_t write_pos = atomic_load_explicit(&q->write_cursor, memory_order_acquire);
    if (read_pos == write_pos) {
        return false;
    }
    *out = q->values[read_pos];
    uint32_t next_read = spsc_next_cursor(read_pos, q->slot_count);
    atomic_store_explicit(&q->read_cursor, next_read, memory_order_release);
    return true;
}

typedef struct {
    SpscRing* ring;
    uint64_t count;
} SpscRunArgs;

static void* producer_thread(void* raw) {
    SpscRunArgs* args = (SpscRunArgs*)raw;
    for (uint64_t i = 1; i <= args->count; i++) {
        SpscPayload item = {.seq = i, .check = i ^ 0x9E3779B97F4A7C15ULL};
        while (!spsc_try_push(args->ring, item)) {
            /* Spin until consumer frees a slot. */
        }
    }
    return NULL;
}

static void* consumer_thread(void* raw) {
    SpscRunArgs* args = (SpscRunArgs*)raw;
    for (uint64_t expected = 1; expected <= args->count; expected++) {
        SpscPayload got = {0, 0};
        while (!spsc_try_pop(args->ring, &got)) {
            /* Spin until producer publishes an item. */
        }
        assert(got.seq == expected);
        assert(got.check == (expected ^ 0x9E3779B97F4A7C15ULL));
    }
    /* Queue must be empty after draining every item. */
    SpscPayload extra = {0, 0};
    assert(!spsc_try_pop(args->ring, &extra));
    return NULL;
}

static void run_case(uint32_t capacity, uint64_t items) {
    SpscRing ring;
    spsc_init(&ring, capacity);
    SpscRunArgs args = {.ring = &ring, .count = items};

    pthread_t prod;
    pthread_t cons;
    assert(pthread_create(&prod, NULL, producer_thread, &args) == 0);
    assert(pthread_create(&cons, NULL, consumer_thread, &args) == 0);
    assert(pthread_join(prod, NULL) == 0);
    assert(pthread_join(cons, NULL) == 0);
    spsc_destroy(&ring);
}

int main(void) {
#if BTRC_GENMC_MODE
    /* Bounded exhaustive weak-memory exploration under GenMC: wraps capacity=2 twice. */
    run_case(2u, 4u);
#else
    /* Multi-threaded C11 atomics stress across odd and power-of-two capacities. */
    run_case(1u, 50000u);
    run_case(2u, 100000u);
    run_case(3u, 100000u);
    run_case(7u, 100000u);
#endif
    return 0;
}
