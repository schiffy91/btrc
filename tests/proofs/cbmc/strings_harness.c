/* Tier 1 CBMC bounded model checking harness for src/runtime/core/strings.c.
 *
 * Uses bounded shard/bucket table dimensions (1 shard, 2 inline buckets -> 4 on
 * resize) via RuntimeHelperCatalog materialization so CBMC + Bitwuzla proves:
 *  1. Null and untracked static-literal retain/release/length safety.
 *  2. Heap string adoption, idempotent duplicate-adopt, nondeterministic retain
 *     multiplicity, shard hash-table resize (2 -> 4 buckets) with power-of-two
 *     invariant, refcounted release, and empty-shard bucket-table retirement
 *     with zero memory leaks or double-frees. */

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

#ifdef __CPROVER__
extern int nondet_int(void);
#else
static int nondet_int(void) { return 1; }
#endif

int main(void) {
    /* 1. Null and untracked static literal retain/release/length must be safe no-ops. */
    assert(__btrc_string_adopt(NULL) == NULL);
    assert(__btrc_string_retain(NULL) == NULL);
    __btrc_string_release(NULL);
    const char* literal = "ok";
    assert(__btrc_string_retain(literal) == literal);
    __btrc_string_release(literal);
    assert(__btrc_string_length(NULL) == 0);
    assert(__btrc_string_length(literal) == 2);

    /* 2. Adopt a heap string, exercise duplicate-adopt, nondet retain, resize, and release. */
    char* raw = (char*)malloc(4);
    if (!raw) return 0;
    raw[0] = 'a';
    raw[1] = 'b';
    raw[2] = 'c';
    raw[3] = '\0';

    char* s0 = __btrc_string_adopt(raw);
    assert(s0 == raw);
    assert(__btrc_string_adopt(s0) == s0);
    assert(__btrc_string_live_count() == 1);

    int extra = nondet_int() & 1;
    if (extra) {
        assert(__btrc_string_retain(s0) == s0);
    }

    /* Resize shard 0 (2 -> 4 buckets) and verify tracked entry survives rehash. */
    __btrc_string_shard_acquire(0);
    __btrc_string_shard_resize(0, 4);
    __btrc_string_shard_release(0);
    assert(__btrc_string_shards[0].bucket_count == 4);

    if (extra) {
        __btrc_string_release(s0);
        assert(__btrc_string_live_count() == 1);
    }
    __btrc_string_release(s0);
    assert(__btrc_string_live_count() == 0);
    assert(__btrc_string_shards[0].buckets == NULL);
    return 0;
}
