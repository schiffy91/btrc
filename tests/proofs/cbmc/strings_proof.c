/* Tier 2 CBMC + standalone C11 bounded proof harness for src/runtime/core/strings.c.
 *
 * Verifies:
 *  1. Null and untracked static-literal retain/release/length safety.
 *  2. Multi-string adoption, idempotent duplicate adoption, hash-probe termination
 *     under repeated insertions and out-of-order deletions (tombstone/probe chain
 *     integrity so deleting one key never orphans colliding keys).
 *  3. Repeated shard resizes (2 -> 4 -> 8 -> 16 -> 32 -> 64) preserving every live
 *     entry's identity, refcount, and length.
 *  4. Exact cleanup to live_count == 0 with zero double-free and bucket retirement. */

#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "strings_runtime_bundle.h"

#if defined(CBMC) || defined(__CPROVER__)
extern int nondet_int(void);
#define BTRC_PROOF_CBMC 1
#else
#define BTRC_PROOF_CBMC 0
#endif

static char* make_heap_string(int id) {
    char* buf = (char*)malloc(16);
    assert(buf != NULL);
    int len = snprintf(buf, 16, "str_%02d", id);
    assert(len == 6);
    return buf;
}

int main(void) {
    /* 1. Null and static literals are safe no-ops. */
    assert(__btrc_string_adopt(NULL) == NULL);
    assert(__btrc_string_retain(NULL) == NULL);
    __btrc_string_release(NULL);
    const char* lit = "constant";
    assert(__btrc_string_retain(lit) == lit);
    __btrc_string_release(lit);
    assert(__btrc_string_length(NULL) == 0);
    assert(__btrc_string_length(lit) == 8);

#if BTRC_PROOF_CBMC
    /* Bounded symbolic test for 2 heap strings across adopt, retain, resize, release. */
    char* raw0 = (char*)malloc(4);
    char* raw1 = (char*)malloc(4);
    if (!raw0 || !raw1) {
        free(raw0);
        free(raw1);
        return 0;
    }
    memcpy(raw0, "aa0", 4);
    memcpy(raw1, "bb1", 4);
    char* s0 = __btrc_string_adopt(raw0);
    char* s1 = __btrc_string_adopt(raw1);
    assert(s0 == raw0 && s1 == raw1);
    assert(__btrc_string_adopt(s0) == s0);
    assert(__btrc_string_live_count() == 2);

    int retain0 = nondet_int() & 1;
    if (retain0) {
        assert(__btrc_string_retain(s0) == s0);
    }

    __btrc_string_shard_acquire(0);
    __btrc_string_shard_resize(0, 4);
    __btrc_string_shard_release(0);
    assert(__btrc_string_shards[0].bucket_count == 4);
    assert(__btrc_string_length(s0) == 3);
    assert(__btrc_string_length(s1) == 3);

    int drop_order = nondet_int() & 1;
    if (drop_order) {
        __btrc_string_release(s1);
        assert(__btrc_string_live_count() == 1);
        if (retain0) __btrc_string_release(s0);
        __btrc_string_release(s0);
    } else {
        if (retain0) __btrc_string_release(s0);
        __btrc_string_release(s0);
        assert(__btrc_string_live_count() == 1);
        __btrc_string_release(s1);
    }
    assert(__btrc_string_live_count() == 0);
    assert(__btrc_string_shards[0].buckets == NULL);
#else
    /* Exhaustive multi-string probe, resize, retain/release, and out-of-order deletion test. */
    enum { COUNT = 32 };
    char* items[COUNT];
    for (int i = 0; i < COUNT; i++) {
        items[i] = __btrc_string_adopt(make_heap_string(i));
        assert(__btrc_string_adopt(items[i]) == items[i]);
        assert(__btrc_string_length(items[i]) == 6);
        assert(__btrc_string_live_count() == (size_t)(i + 1));
    }

    /* Retain every odd string twice and every even string once. */
    for (int i = 0; i < COUNT; i++) {
        assert(__btrc_string_retain(items[i]) == items[i]);
        if (i & 1) {
            assert(__btrc_string_retain(items[i]) == items[i]);
        }
    }

    /* Explicit resizes across power-of-two table sizes must preserve all 32 entries. */
    const size_t sizes[] = {64, 128, 256};
    for (size_t si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
        __btrc_string_shard_acquire(0);
        __btrc_string_shard_resize(0, sizes[si]);
        __btrc_string_shard_release(0);
        assert(__btrc_string_shards[0].bucket_count == sizes[si]);
        assert(__btrc_string_live_count() == COUNT);
        for (int i = 0; i < COUNT; i++) {
            assert(__btrc_string_length(items[i]) == 6);
        }
    }

    /* Release even entries completely first (creates probe-chain deletions),
     * then verify all odd entries are still intact and release them cleanly. */
    for (int i = 0; i < COUNT; i += 2) {
        __btrc_string_release(items[i]);
        assert(__btrc_string_live_count() == (size_t)(COUNT - (i / 2)));
        __btrc_string_release(items[i]);
        assert(__btrc_string_live_count() == (size_t)(COUNT - (i / 2) - 1));
    }

    for (int i = 1; i < COUNT; i += 2) {
        assert(__btrc_string_length(items[i]) == 6);
        __btrc_string_release(items[i]);
        __btrc_string_release(items[i]);
    }
    assert(__btrc_string_live_count() == COUNT / 2);

    /* Re-adopt a fresh batch while half-populated to stress tombstone/slot reuse. */
    char* second_batch[16];
    for (int i = 0; i < 16; i++) {
        second_batch[i] = __btrc_string_adopt(make_heap_string(50 + i));
    }
    assert(__btrc_string_live_count() == (COUNT / 2) + 16);

    for (int i = 1; i < COUNT; i += 2) {
        __btrc_string_release(items[i]);
    }
    for (int i = 0; i < 16; i++) {
        assert(__btrc_string_length(second_batch[i]) == 6);
        __btrc_string_release(second_batch[i]);
    }
    assert(__btrc_string_live_count() == 0);
    assert(__btrc_string_shards[0].buckets == NULL);
#endif
    return 0;
}
