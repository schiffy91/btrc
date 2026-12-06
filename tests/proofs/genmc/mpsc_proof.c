/* Tier 2 GenMC weak-memory + C11 multi-threaded proof harness for
 * src/stdlib/Media/Realtime/MPSC.btrc.
 *
 * Models the exact single sequence-ring algorithm from MPSCQueues:
 *  - Arbitrary capacity <= ringSize (including non-power-of-two capacity=3, ringSize=4).
 *  - Consumer opens cell `(pos + capacity) & mask` with sequence `pos + capacity`
 *    (release), preventing premature slot reuse.
 *  - Producers CAS `ready_enqueue` (relaxed/relaxed) after acquire-loading
 *    `ready_seqs[cell] == pos`, write payload, then release-store `pos + 1`.
 *  - Explicit 32-bit wraparound test initializing cursors near UINT32_MAX - 2u!
 *
 * Verifies:
 *  1. Zero data races under RC11 / GenMC weak memory.
 *  2. Exact delivery of every produced item (zero drops, zero duplicates).
 *  3. Per-producer FIFO linearizability across wraparound boundaries. */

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
    uint32_t producer_id;
    uint32_t seq;
    uint64_t check;
} MpscPayload;

typedef struct {
    MpscPayload* values;
    _Atomic uint32_t* ready_seqs;
    uint32_t capacity;
    uint32_t ring_size;
    uint32_t ring_mask;
    _Atomic uint32_t ready_enqueue;
    _Atomic uint32_t ready_dequeue;
} MpscRing;

static uint32_t next_power_of_two(uint32_t value) {
    uint32_t size = 1u;
    while (size < value) size <<= 1u;
    return size;
}

static void mpsc_init(MpscRing* q, uint32_t capacity, uint32_t start_pos) {
    assert(capacity > 0u);
    uint32_t ring_size = capacity <= 1u ? 2u : next_power_of_two(capacity);
    q->capacity = capacity;
    q->ring_size = ring_size;
    q->ring_mask = ring_size - 1u;
    q->values = (MpscPayload*)calloc(ring_size, sizeof(MpscPayload));
    q->ready_seqs = (_Atomic uint32_t*)calloc(ring_size, sizeof(_Atomic uint32_t));
    assert(q->values != NULL && q->ready_seqs != NULL);
    for (uint32_t i = 0u; i < ring_size; i++) {
        uint32_t cell = (start_pos + i) & q->ring_mask;
        if (i < capacity) {
            atomic_init(&q->ready_seqs[cell], start_pos + i);
        } else {
            atomic_init(&q->ready_seqs[cell], (start_pos + i) - ring_size);
        }
    }
    atomic_init(&q->ready_enqueue, start_pos);
    atomic_init(&q->ready_dequeue, start_pos);
}

static void mpsc_destroy(MpscRing* q) {
    free(q->values);
    free(q->ready_seqs);
    q->values = NULL;
    q->ready_seqs = NULL;
}

static bool mpsc_try_push(MpscRing* q, MpscPayload value) {
    uint32_t mask = q->ring_mask;
    for (uint32_t attempt = 0u; attempt < 4096u; attempt++) {
        uint32_t pos = atomic_load_explicit(&q->ready_enqueue, memory_order_relaxed);
        uint32_t cell = pos & mask;
        uint32_t seq = atomic_load_explicit(&q->ready_seqs[cell], memory_order_acquire);
        int32_t diff = (int32_t)(seq - pos);
        if (diff == 0) {
            uint32_t expected = pos;
            if (atomic_compare_exchange_strong_explicit(
                    &q->ready_enqueue, &expected, pos + 1u,
                    memory_order_relaxed, memory_order_relaxed)) {
                q->values[cell] = value;
                atomic_store_explicit(&q->ready_seqs[cell], pos + 1u, memory_order_release);
                return true;
            }
        } else if (diff < 0) {
            return false;
        }
    }
    return false;
}

static bool mpsc_try_pop(MpscRing* q, MpscPayload* out) {
    uint32_t mask = q->ring_mask;
    uint32_t pos = atomic_load_explicit(&q->ready_dequeue, memory_order_relaxed);
    uint32_t cell = pos & mask;
    uint32_t seq = atomic_load_explicit(&q->ready_seqs[cell], memory_order_acquire);
    if (seq != pos + 1u) {
        return false;
    }
    *out = q->values[cell];
    uint32_t open_pos = pos + q->capacity;
    uint32_t open_cell = open_pos & mask;
    atomic_store_explicit(&q->ready_seqs[open_cell], open_pos, memory_order_release);
    atomic_store_explicit(&q->ready_dequeue, pos + 1u, memory_order_relaxed);
    return true;
}

typedef struct {
    MpscRing* ring;
    uint32_t producer_id;
    uint32_t items_per_producer;
} ProducerArgs;

static void* mpsc_producer(void* raw) {
    ProducerArgs* args = (ProducerArgs*)raw;
    for (uint32_t seq = 1u; seq <= args->items_per_producer; seq++) {
        uint64_t tag = (((uint64_t)args->producer_id) << 32) | (uint64_t)seq;
        MpscPayload item = {
            .producer_id = args->producer_id,
            .seq = seq,
            .check = tag ^ 0xA0761D6478BD642FULL,
        };
        while (!mpsc_try_push(args->ring, item)) {
            /* Retry until space is available. */
        }
    }
    return NULL;
}

typedef struct {
    MpscRing* ring;
    uint32_t producer_count;
    uint32_t items_per_producer;
} ConsumerArgs;

static void* mpsc_consumer(void* raw) {
    ConsumerArgs* args = (ConsumerArgs*)raw;
    uint32_t* next_expected = (uint32_t*)calloc(args->producer_count, sizeof(uint32_t));
    assert(next_expected != NULL);
    for (uint32_t p = 0u; p < args->producer_count; p++) {
        next_expected[p] = 1u;
    }
    uint64_t total = (uint64_t)args->producer_count * (uint64_t)args->items_per_producer;
    for (uint64_t seen = 0u; seen < total; seen++) {
        MpscPayload got = {0, 0, 0};
        while (!mpsc_try_pop(args->ring, &got)) {
            /* Spin until next sequence slot becomes ready. */
        }
        assert(got.producer_id < args->producer_count);
        assert(got.seq == next_expected[got.producer_id]);
        uint64_t tag = (((uint64_t)got.producer_id) << 32) | (uint64_t)got.seq;
        assert(got.check == (tag ^ 0xA0761D6478BD642FULL));
        next_expected[got.producer_id]++;
    }
    for (uint32_t p = 0u; p < args->producer_count; p++) {
        assert(next_expected[p] == args->items_per_producer + 1u);
    }
    MpscPayload extra = {0, 0, 0};
    assert(!mpsc_try_pop(args->ring, &extra));
    free(next_expected);
    return NULL;
}

static void run_mpsc_case(
        uint32_t capacity, uint32_t start_pos, uint32_t producers, uint32_t items_per_producer) {
    MpscRing ring;
    mpsc_init(&ring, capacity, start_pos);

    pthread_t* prod_threads = (pthread_t*)calloc(producers, sizeof(pthread_t));
    ProducerArgs* prod_args = (ProducerArgs*)calloc(producers, sizeof(ProducerArgs));
    assert(prod_threads != NULL && prod_args != NULL);

    ConsumerArgs cons_args = {
        .ring = &ring,
        .producer_count = producers,
        .items_per_producer = items_per_producer,
    };
    pthread_t cons_thread;
    assert(pthread_create(&cons_thread, NULL, mpsc_consumer, &cons_args) == 0);
    for (uint32_t p = 0u; p < producers; p++) {
        prod_args[p].ring = &ring;
        prod_args[p].producer_id = p;
        prod_args[p].items_per_producer = items_per_producer;
        assert(pthread_create(&prod_threads[p], NULL, mpsc_producer, &prod_args[p]) == 0);
    }
    for (uint32_t p = 0u; p < producers; p++) {
        assert(pthread_join(prod_threads[p], NULL) == 0);
    }
    assert(pthread_join(cons_thread, NULL) == 0);

    free(prod_threads);
    free(prod_args);
    mpsc_destroy(&ring);
}

int main(void) {
#if BTRC_GENMC_MODE
    /* Bounded exhaustive GenMC proof: non-power-of-two capacity=3 (ringSize=4)
     * initialized right before 32-bit wraparound (UINT32_MAX - 1u). */
    run_mpsc_case(3u, UINT32_MAX - 1u, 2u, 2u);
#else
    /* Multi-threaded C11 atomics stress across capacities 1, 3, 5 and 32-bit wraparound. */
    run_mpsc_case(1u, 0u, 3u, 15000u);
    run_mpsc_case(3u, 0u, 4u, 25000u);
    run_mpsc_case(3u, UINT32_MAX - 5u, 4u, 25000u);
    run_mpsc_case(5u, UINT32_MAX - 10u, 4u, 25000u);
#endif
    return 0;
}
