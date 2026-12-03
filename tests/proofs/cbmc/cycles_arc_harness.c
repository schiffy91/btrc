/* Tier 1 CBMC bounded model checking harness for ARC retain/release paths in src/runtime/core/cycles.c.
 *
 * Compiles with BTRC_ARC_CHECKS=1 so every __btrc_arc_validate / __btrc_arc_validate_unlocked
 * invariant check is formally verified:
 *  1. Null-safe retain/release operations.
 *  2. Acyclic thread-local fast paths (__btrc_arc_retain_local / __btrc_arc_release_acyclic_local)
 *     across nondeterministic retain multiplicity (0..3): exact single destruction,
 *     no refcount overflow/underflow, no use-after-free, no memory leaks.
 *  3. Stack-promoted synchronous release (__btrc_arc_release_stack) destroys an
 *     in-frame object cleanly without enqueuing stack addresses onto deferred lists. */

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
static int nondet_int(void) { return 2; }
#endif

typedef struct {
    __btrc_arc_header header;
    int id;
    int heap_allocated;
} LeafObject;

static int g_heap_destroyed = 0;
static int g_stack_destroyed = 0;

static void leaf_destroy(void* object) {
    LeafObject* leaf = (LeafObject*)object;
    if (leaf->heap_allocated) {
        g_heap_destroyed++;
        free(leaf);
    } else {
        g_stack_destroyed++;
    }
}

static const __btrc_arc_type g_leaf_type = {
    .visit = NULL,
    .destroy = leaf_destroy,
    .hook = NULL,
    .guard = NULL,
    .raise = NULL,
    .interfaces = NULL,
    .interface_count = 0,
};

static void init_leaf(LeafObject* leaf, int id, int heap_allocated) {
    memset(leaf, 0, sizeof(*leaf));
    atomic_init(&leaf->header.rc, 1);
    atomic_init(&leaf->header.edge_rc, 0);
    atomic_init(&leaf->header.live_witness, NULL);
    leaf->header.type = &g_leaf_type;
    leaf->header.incoming = NULL;
    leaf->header.deferred_next = NULL;
    leaf->header.suppress_hook = 0;
    atomic_init(&leaf->header.in_suspects, 0);
    atomic_init(&leaf->header.pin_lock, 0);
    atomic_init(&leaf->header.state, __BTRC_ARC_LIVE);
    leaf->id = id;
    leaf->heap_allocated = heap_allocated;
}

int main(void) {
    /* 1. Null safety. */
    assert(__btrc_arc_retain_local(NULL) == 0);
    assert(__btrc_arc_release_acyclic_local(NULL, &g_leaf_type) == 0);
    assert(__btrc_arc_release_stack(NULL, &g_leaf_type) == 0);

    /* 2. Heap-allocated acyclic object with nondeterministic retain multiplicity (0..3). */
    LeafObject* obj = (LeafObject*)__btrc_safe_calloc(1, sizeof(LeafObject));
    init_leaf(obj, 42, 1);

    int extra = nondet_int() & 3;
    for (int i = 0; i < extra; i++) {
        assert(__btrc_arc_retain_local(obj) == 0);
    }
    assert(atomic_load_explicit(&obj->header.rc, memory_order_relaxed) == 1 + extra);

    for (int i = 0; i < extra; i++) {
        assert(__btrc_arc_release_acyclic_local(obj, &g_leaf_type) == 0);
        assert(g_heap_destroyed == 0);
    }
    assert(__btrc_arc_release_acyclic_local(obj, &g_leaf_type) == 0);
    assert(g_heap_destroyed == 1);

    /* 3. Stack-promoted synchronous release never leaves deferred pointers behind. */
    LeafObject stack_obj;
    init_leaf(&stack_obj, 99, 0);
    assert(__btrc_arc_release_stack(&stack_obj, &g_leaf_type) == 0);
    assert(g_stack_destroyed == 1);
    assert(__btrc_tls.arc_deferred_head == NULL);
    assert(__btrc_tls.arc_deferred_tail == NULL);
    return 0;
}
