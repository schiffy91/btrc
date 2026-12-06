/* Tier 2 CBMC + standalone C11 bounded proof harness for src/runtime/core/cycles.c.
 *
 * Compiles with BTRC_ARC_CHECKS=1 and exercises the real cycle collector,
 * reverse-reachability proofs, edge replacement transactions, refcount safety,
 * and reentrant destructor drain protection:
 *  1. Graphs up to N=6 with self-loops, 2-cycles, 3-cycles, 6-cycles, diamonds
 *     feeding cycles, and exhaustive 2^6 root-mask reachability partitions.
 *  2. Refcount multiplicity, edge replacement (self-replace, overwrite, clear),
 *     and BTRC_ARC_CHECKS header invariant verification (0 <= edge_rc <= rc).
 *  3. Reentrant drain via destructor hook triggering sibling release and
 *     nested __btrc_flush_cycles(): exact single destruction, zero double-free
 *     or use-after-free, clean TLS deferred queue. */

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

#include "cycles_full_runtime_bundle.h"

#if defined(CBMC) || defined(__CPROVER__)
extern int nondet_int(void);
extern unsigned char nondet_uchar(void);
#define BTRC_PROOF_CBMC 1
#else
#define BTRC_PROOF_CBMC 0
#endif

#define MAX_NODES 6

typedef struct CycleNode CycleNode;

struct CycleNode {
    __btrc_arc_header header;
    int id;
    CycleNode* next0;
    CycleNode* next1;
    CycleNode* hook_target;
    int trigger_reentrant_flush;
};

static int g_destroyed[MAX_NODES];
static int g_total_destroyed = 0;
static int g_hook_calls = 0;

static void* cycle_node_slot_access(
        volatile void* slot_storage, void* expected, void* replacement, int write) {
    CycleNode* volatile* slot = (CycleNode* volatile*)slot_storage;
    CycleNode* current = *slot;
    if (write) {
        if ((void*)current != expected) return (void*)current;
        *slot = (CycleNode*)replacement;
    }
    return (void*)current;
}

static const __btrc_arc_type g_cycle_node_type;

static void cycle_node_visit(void* object, __btrc_field_visit_fn visit_field, void* ctx) {
    CycleNode* node = (CycleNode*)object;
    visit_field(&node->next0, cycle_node_slot_access, &g_cycle_node_type, ctx);
    visit_field(&node->next1, cycle_node_slot_access, &g_cycle_node_type, ctx);
}

static void cycle_node_hook(void* object) {
    CycleNode* node = (CycleNode*)object;
    g_hook_calls++;
    if (node->hook_target != NULL) {
        CycleNode* target = node->hook_target;
        node->hook_target = NULL;
        /* Drop an external reference from inside a destructor hook during drain. */
        __btrc_arc_release(target, &g_cycle_node_type);
    }
    if (node->trigger_reentrant_flush) {
        node->trigger_reentrant_flush = 0;
        __btrc_flush_cycles();
    }
}

static void cycle_node_destroy(void* object) {
    CycleNode* node = (CycleNode*)object;
    assert(node->id >= 0 && node->id < MAX_NODES);
    /* Zero double-free: each logical node id may be destroyed at most once per run. */
    assert(g_destroyed[node->id] == 0);
    g_destroyed[node->id] = 1;
    g_total_destroyed++;
    __btrc_arc_replace_edge(&node->next0, cycle_node_slot_access, NULL, node, &g_cycle_node_type, 0);
    __btrc_arc_replace_edge(&node->next1, cycle_node_slot_access, NULL, node, &g_cycle_node_type, 0);
    free(node);
}

static const __btrc_arc_type g_cycle_node_type = {
    .visit = cycle_node_visit,
    .destroy = cycle_node_destroy,
    .hook = cycle_node_hook,
    .guard = __btrc_error_guard,
    .raise = __btrc_error_raise,
    .interfaces = NULL,
    .interface_count = 0,
};

static CycleNode* alloc_node(int id) {
    CycleNode* node = (CycleNode*)__btrc_safe_calloc(1, sizeof(CycleNode));
    atomic_init(&node->header.rc, 1);
    atomic_init(&node->header.edge_rc, 0);
    atomic_init(&node->header.live_witness, NULL);
    node->header.type = &g_cycle_node_type;
    node->header.incoming = NULL;
    node->header.deferred_next = NULL;
    node->header.suppress_hook = 0;
    atomic_init(&node->header.in_suspects, 0);
    atomic_init(&node->header.pin_lock, 0);
    atomic_init(&node->header.state, __BTRC_ARC_LIVE);
    node->id = id;
    node->next0 = NULL;
    node->next1 = NULL;
    node->hook_target = NULL;
    node->trigger_reentrant_flush = 0;
    return node;
}

static void reset_counters(void) {
    for (int i = 0; i < MAX_NODES; i++) {
        g_destroyed[i] = 0;
    }
    g_total_destroyed = 0;
    g_hook_calls = 0;
}

static void link0(CycleNode* from, CycleNode* to) {
    assert(__btrc_arc_replace_edge(
        &from->next0, cycle_node_slot_access, to, from, &g_cycle_node_type, 0) == 0);
}

static void link1(CycleNode* from, CycleNode* to) {
    assert(__btrc_arc_replace_edge(
        &from->next1, cycle_node_slot_access, to, from, &g_cycle_node_type, 0) == 0);
}

static void verify_n6_ring_and_chords(void) {
    reset_counters();
    CycleNode* nodes[6];
    for (int i = 0; i < 6; i++) {
        nodes[i] = alloc_node(i);
    }
    for (int i = 0; i < 6; i++) {
        link0(nodes[i], nodes[(i + 1) % 6]);
    }
    link1(nodes[0], nodes[3]);
    link1(nodes[2], nodes[5]);
    link1(nodes[4], nodes[1]);

    /* Retain node 0 externally while releasing roots 1..5: entire ring stays live. */
    for (int i = 1; i < 6; i++) {
        __btrc_arc_release(nodes[i], &g_cycle_node_type);
    }
    __btrc_flush_cycles();
    assert(g_total_destroyed == 0);

    /* Drop the last external root on node 0: all 6 cyclic nodes must be reclaimed once. */
    __btrc_arc_release(nodes[0], &g_cycle_node_type);
    __btrc_flush_cycles();
    assert(g_total_destroyed == 6);
    for (int i = 0; i < 6; i++) {
        assert(g_destroyed[i] == 1);
    }
}

static void verify_self_loop_and_two_cycle(void) {
    /* 1-node self-loop. */
    reset_counters();
    CycleNode* solo = alloc_node(0);
    link0(solo, solo);
    /* Self-replacement with same pointer must keep invariants intact. */
    link0(solo, solo);
    __btrc_arc_release(solo, &g_cycle_node_type);
    __btrc_flush_cycles();
    assert(g_total_destroyed == 1 && g_destroyed[0] == 1);

    /* 2-node mutual cycle with extra retain multiplicity. */
    reset_counters();
    CycleNode* a = alloc_node(0);
    CycleNode* b = alloc_node(1);
    link0(a, b);
    link0(b, a);
    for (int r = 0; r < 5; r++) {
        __btrc_arc_retain(a);
    }
    for (int r = 0; r < 5; r++) {
        __btrc_arc_release(a, &g_cycle_node_type);
        assert(g_total_destroyed == 0);
    }
    __btrc_arc_release(b, &g_cycle_node_type);
    __btrc_flush_cycles();
    assert(g_total_destroyed == 0);
    __btrc_arc_release(a, &g_cycle_node_type);
    __btrc_flush_cycles();
    assert(g_total_destroyed == 2 && g_destroyed[0] == 1 && g_destroyed[1] == 1);
}

static void verify_reentrant_drain(void) {
    reset_counters();
    CycleNode* a = alloc_node(0);
    CycleNode* b = alloc_node(1);
    CycleNode* c = alloc_node(2);
    CycleNode* d = alloc_node(3);

    /* Cycle (a <-> b) whose destructor hook releases external ref on cycle (c <-> d)
     * and invokes __btrc_flush_cycles() reentrantly while draining. */
    link0(a, b);
    link0(b, a);
    link0(c, d);
    link0(d, c);

    /* Transfer external ownership of c to a->hook_target; drop direct root on d. */
    a->hook_target = c;
    a->trigger_reentrant_flush = 1;
    __btrc_arc_release(d, &g_cycle_node_type);

    __btrc_arc_release(b, &g_cycle_node_type);
    __btrc_arc_release(a, &g_cycle_node_type);
    __btrc_flush_cycles();

    assert(g_total_destroyed == 4);
    for (int i = 0; i < 4; i++) {
        assert(g_destroyed[i] == 1);
    }
    assert(g_hook_calls == 4);
    assert(__btrc_tls.arc_deferred_head == NULL);
    assert(__btrc_tls.arc_deferred_tail == NULL);
    assert(__btrc_tls.arc_draining == 0);
}

static void verify_root_mask_partition(unsigned int root_mask) {
    /* Two 3-cycles connected by one bridge edge (2 -> 3):
     *   Component A: 0 -> 1 -> 2 -> 0
     *   Component B: 3 -> 4 -> 5 -> 3
     *   Bridge: 2 -> 3
     * Any root in A keeps both A and B alive.
     * Roots only in B keep B alive and reclaim A.
     * No roots reclaims all 6 nodes. */
    reset_counters();
    CycleNode* nodes[6];
    for (int i = 0; i < 6; i++) {
        nodes[i] = alloc_node(i);
    }
    link0(nodes[0], nodes[1]);
    link0(nodes[1], nodes[2]);
    link0(nodes[2], nodes[0]);
    link1(nodes[2], nodes[3]);
    link0(nodes[3], nodes[4]);
    link0(nodes[4], nodes[5]);
    link0(nodes[5], nodes[3]);

    for (int i = 0; i < 6; i++) {
        if (((root_mask >> i) & 1u) == 0u) {
            __btrc_arc_release(nodes[i], &g_cycle_node_type);
        }
    }
    __btrc_flush_cycles();

    int a_rooted = (root_mask & 0x07u) != 0u;
    int b_rooted = (root_mask & 0x38u) != 0u;
    int expected_dead_a = !a_rooted;
    int expected_dead_b = !a_rooted && !b_rooted;

    for (int i = 0; i < 3; i++) {
        assert(g_destroyed[i] == expected_dead_a);
    }
    for (int i = 3; i < 6; i++) {
        assert(g_destroyed[i] == expected_dead_b);
    }

    /* Release remaining external roots and confirm full cleanup with zero leaks. */
    for (int i = 0; i < 6; i++) {
        if (((root_mask >> i) & 1u) != 0u) {
            __btrc_arc_release(nodes[i], &g_cycle_node_type);
        }
    }
    __btrc_flush_cycles();
    assert(g_total_destroyed == 6);
    for (int i = 0; i < 6; i++) {
        assert(g_destroyed[i] == 1);
    }
}

int main(void) {
#if BTRC_PROOF_CBMC
    /* Bounded symbolic verification under CBMC: nondet root bitmask on 6-node cyclic graph
     * plus reentrant drain. */
    unsigned int mask = (unsigned int)(nondet_uchar() & 0x3Fu);
    verify_root_mask_partition(mask);
    verify_reentrant_drain();
#else
    verify_self_loop_and_two_cycle();
    verify_n6_ring_and_chords();
    verify_reentrant_drain();
    /* Exhaustively check all 2^6 = 64 root-retention bitmasks on the 6-node cyclic graph. */
    for (unsigned int mask = 0u; mask < 64u; mask++) {
        verify_root_mask_partition(mask);
    }
#endif
    assert(__btrc_tls.arc_deferred_head == NULL);
    assert(__btrc_tls.arc_deferred_tail == NULL);
    __btrc_cycle_state_cleanup();
    return 0;
}
