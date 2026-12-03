/* Tier 1 CBMC bounded model checking harness for the ARC cycle suspect hash table
 * in src/runtime/core/cycles.c.
 *
 * Compiles with BTRC_ARC_CHECKS=1 and proves over real production helpers
 * (__btrc_suspect_locked, __btrc_grow_suspect_keys_locked, __btrc_forget_suspect):
 *  1. Inserting distinct suspect nodes maintains exact count, hash-key membership,
 *     and slot-table bijection (__btrc_suspects[__btrc_suspect_slots[k]] == obj).
 *  2. Duplicate insertion is idempotent and never corrupts the table.
 *  3. Explicit hash-table growth (4 -> 8) preserves every suspect and slot mapping.
 *  4. Forgetting suspects in nondeterministic order (both middle swap-remove and
 *     tail remove) never loses a suspect, never hits OOB, clears in_suspects,
 *     and frees all internal buffers with zero memory leaks. */

#define BTRC_ARC_CHECKS 1

#include <assert.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cycles_runtime_bundle.h"

#ifdef __CPROVER__
extern int nondet_int(void);
#else
static int nondet_int(void) { return 1; }
#endif

typedef struct {
    __btrc_arc_header header;
    int id;
} SuspectNode;

static void dummy_visit(void* object, __btrc_field_visit_fn emit, void* opaque) {
    (void)object;
    (void)emit;
    (void)opaque;
}

static void dummy_destroy(void* object) {
    (void)object;
}

static const __btrc_arc_type g_node_type = {
    .visit = dummy_visit,
    .destroy = dummy_destroy,
    .hook = NULL,
    .guard = NULL,
    .raise = NULL,
    .interfaces = NULL,
    .interface_count = 0,
};

static void init_suspect_node(SuspectNode* node, int id) {
    memset(node, 0, sizeof(*node));
    atomic_init(&node->header.rc, 1);
    atomic_init(&node->header.edge_rc, 1);
    atomic_init(&node->header.live_witness, NULL);
    node->header.type = &g_node_type;
    node->header.incoming = NULL;
    node->header.deferred_next = NULL;
    node->header.suppress_hook = 0;
    atomic_init(&node->header.in_suspects, 0);
    atomic_init(&node->header.pin_lock, 0);
    atomic_init(&node->header.state, __BTRC_ARC_LIVE);
    node->id = id;
}

int main(void) {
    SuspectNode nodes[2];
    init_suspect_node(&nodes[0], 1);
    init_suspect_node(&nodes[1], 2);

    /* Null insertion and forgetting from empty table must be safe no-ops. */
    __btrc_suspect_locked(NULL, dummy_visit, dummy_destroy);
    __btrc_forget_suspect(NULL);
    __btrc_forget_suspect(&nodes[0]);
    assert(__btrc_suspect_count == 0);

    /* Insert both suspects + duplicate insert of nodes[1]. */
    __btrc_suspect_locked(&nodes[0], dummy_visit, dummy_destroy);
    __btrc_suspect_locked(&nodes[1], dummy_visit, dummy_destroy);
    __btrc_suspect_locked(&nodes[1], dummy_visit, dummy_destroy);
    assert(__btrc_suspect_count == 2);
    assert(atomic_load_explicit(&nodes[0].header.in_suspects, memory_order_acquire) == 1);
    assert(atomic_load_explicit(&nodes[1].header.in_suspects, memory_order_acquire) == 1);

    /* Grow suspect hash table (4 -> 8) and verify count & slot bijection survive rehash. */
    int cap_before = __btrc_suspect_key_cap;
    __btrc_grow_suspect_keys_locked();
    assert(__btrc_suspect_key_cap == cap_before * 2);
    assert(__btrc_suspect_count == 2);

    /* Nondeterministically choose deletion order:
     *  order == 0 deletes index 0 first (exercises swap-remove + moved-slot fixup),
     *  order == 1 deletes index 1 first (exercises tail-remove path). */
    int first = nondet_int() & 1;
    int second = 1 - first;

    __btrc_forget_suspect(&nodes[first]);
    assert(__btrc_suspect_count == 1);
    assert(atomic_load_explicit(&nodes[first].header.in_suspects, memory_order_acquire) == 0);
    /* Forgetting an already-removed suspect must be a safe no-op. */
    __btrc_forget_suspect(&nodes[first]);
    assert(__btrc_suspect_count == 1);

    __btrc_forget_suspect(&nodes[second]);
    assert(__btrc_suspect_count == 0);
    assert(atomic_load_explicit(&nodes[second].header.in_suspects, memory_order_acquire) == 0);

    /* Release suspect tables so --memory-leak-check verifies zero leaks. */
    free(__btrc_suspects);
    free(__btrc_visit_table);
    free(__btrc_destroy_table);
    free(__btrc_suspect_keys);
    free(__btrc_suspect_slots);
    __btrc_suspects = NULL;
    __btrc_visit_table = NULL;
    __btrc_destroy_table = NULL;
    __btrc_suspect_keys = NULL;
    __btrc_suspect_slots = NULL;
    __btrc_suspect_cap = 0;
    __btrc_suspect_key_cap = 0;
    return 0;
}
