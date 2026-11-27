#define BTRC_ERROR_RETURN 1
#include <limits.h>
#include <pthread.h>
#include <setjmp.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* BTRC_RUNTIME_HELPERS */

/* Drives the error-return runtime by hand, one mode per process:
 *   state      raise, first error wins, caught, the capturing guard, reraise
 *   retains    the try forms raise in a hook that catches; clearing an edge
 *              in a hook is a release and raises nothing
 *   plain      a plain retain of a destroying object is fatal
 *   hook       an error that leaves a destructor hook is fatal
 *   destroy    an error that leaves a destroy function is fatal
 *   delete     deleting a shared object raises and returns
 *   parked     a release during unwinding runs its hook with the flag clear
 *   thread     a worker's error is raised at join, and at an unjoined free
 *   foreign    the foreign-thread entry refuses a nested or owned-thread call
 *   unhandled  the unhandled report */

typedef struct Node {
    __btrc_arc_header arc;
    struct Node* next;
    int id;
} Node;

static const __btrc_arc_type node_type;
static const __btrc_arc_type failing_destroy_type;
static int hook_mode;
static int hooks_run;
static int destroys_run;
static int hook_saw_pending = -1;

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "check failed at line %d: %s\n", __LINE__, #condition); \
            exit(70); \
        } \
    } while (0)

static void* node_slot_access(
        volatile void* raw, void* expected, void* replacement, int commit) {
    Node* volatile* slot = (Node* volatile*)raw;
    Node* current = *slot;
    if (commit && current == (Node*)expected)
        *slot = (Node*)replacement;
    return (void*)current;
}

static void node_visit(
        void* raw, __btrc_field_visit_fn visit, void* context) {
    Node* node = (Node*)raw;
    visit((volatile void*)&node->next, node_slot_access, &node_type, context);
}

static Node* node_new(const __btrc_arc_type* type, int id) {
    Node* node = (Node*)__btrc_safe_calloc(1, sizeof(Node));
    node->arc.rc = 1;
    node->arc.type = type;
    node->arc.state = __BTRC_ARC_LIVE;
    node->id = id;
    return node;
}

static int pending_is(const char* message) {
    return __btrc_tls.error_pending
        && strcmp(__btrc_tls.error_msg, message) == 0;
}

static void node_hook(void* raw) {
    Node* node = (Node*)raw;
    hooks_run++;
    hook_saw_pending = __btrc_tls.error_pending;
    if (hook_mode == 1) {
        /* The helper nodes below are destroyed with a quiet hook. */
        hook_mode = 0;
        /* The object is destroying: each try form raises and returns. */
        Node* owner = node_new(&node_type, 90);
        CHECK(__btrc_arc_try_retain(node) != 0);
        CHECK(pending_is("cannot retain destroying managed object"));
        __btrc_error_caught();
        CHECK(__btrc_arc_try_retain_edge(node, owner) != 0);
        CHECK(pending_is("cannot retain destroying managed object"));
        __btrc_error_caught();
        CHECK(__btrc_arc_try_adopt_edge(node, owner) != 0);
        CHECK(pending_is("cannot retain destroying managed object"));
        __btrc_error_caught();
        /* Publishing into a destroying owner is a retain and is refused. */
        Node* fresh = node_new(&node_type, 91);
        CHECK(__btrc_arc_try_replace_edge(
            (volatile void*)&node->next, node_slot_access,
            fresh, node, &node_type, 0) != 0);
        CHECK(pending_is("cannot retain destroying managed object"));
        __btrc_error_caught();
        CHECK(node->next != fresh);
        /* Clearing the edge is a release: the try form does not raise. */
        CHECK(__btrc_arc_try_replace_edge(
            (volatile void*)&node->next, node_slot_access,
            NULL, node, &node_type, 0) == 0);
        CHECK(!__btrc_tls.error_pending && node->next == NULL);
        (void)__btrc_arc_release(fresh, &node_type);
        (void)__btrc_arc_release(owner, &node_type);
    } else if (hook_mode == 2) {
        (void)__btrc_arc_retain(node);
        fprintf(stderr, "plain retain returned\n");
    } else if (hook_mode == 3) {
        __btrc_error_raise("hook failure");
    }
}

static void node_destroy(void* raw) {
    Node* node = (Node*)raw;
    destroys_run++;
    Node* next = node->next;
    node->next = NULL;
    if (next) {
        (void)__btrc_arc_unlink_edge(next, node);
        (void)__btrc_arc_release_edge(next, &node_type, NULL);
    }
    free(node);
}

static void failing_destroy(void* raw) {
    free(raw);
    __btrc_error_raise("destroy failure");
}

static const __btrc_arc_type node_type = {
    node_visit, node_destroy, node_hook,
    __btrc_arc_hook_guard, __btrc_error_raise, NULL, 0
};

static const __btrc_arc_type failing_destroy_type = {
    NULL, failing_destroy, NULL, NULL, __btrc_error_raise, NULL, 0
};

static void raising_callback(void* raw) {
    int* observed = (int*)raw;
    observed[0] = __btrc_tls.error_pending;
    observed[1] = __btrc_tls.foreign_wait;
    __btrc_error_raise("inner");
}

static void quiet_callback(void* raw) {
    (void)raw;
}

static int mode_state(void) {
    CHECK(!__btrc_tls.error_pending);
    __btrc_error_raise("first");
    CHECK(pending_is("first"));
    __btrc_error_raise("second");
    CHECK(pending_is("first"));
    __btrc_error_caught();
    CHECK(!__btrc_tls.error_pending);
    __btrc_error_raise(NULL);
    CHECK(pending_is("Unknown exception"));
    __btrc_error_caught();

    /* The guard parks a pending error, captures the callback's own, and
     * raises the parked one again. */
    char captured[1024];
    int observed[2] = {-1, -1};
    __btrc_error_raise("ambient");
    CHECK(__btrc_error_guard(
        raising_callback, observed, captured, sizeof captured) == 1);
    CHECK(observed[0] == 0 && observed[1] == 1);
    CHECK(strcmp(captured, "inner") == 0);
    CHECK(pending_is("ambient") && __btrc_tls.foreign_wait == 0);
    __btrc_error_caught();
    CHECK(__btrc_error_guard(
        quiet_callback, NULL, captured, sizeof captured) == 0);
    CHECK(captured[0] == '\0' && !__btrc_tls.error_pending);
    CHECK(__btrc_error_guard(raising_callback, observed, NULL, 0) == 1);
    CHECK(!__btrc_tls.error_pending);

    __btrc_error_reraise(__btrc_error_raise, "again");
    CHECK(pending_is("again"));
    __btrc_error_caught();
    return 0;
}

static int mode_retains(void) {
    Node* live = node_new(&node_type, 1);
    CHECK(__btrc_arc_try_retain(live) == 0 && !__btrc_tls.error_pending);
    (void)__btrc_arc_release(live, &node_type);
    hook_mode = 1;
    (void)__btrc_arc_release(live, &node_type);
    (void)__btrc_flush_cycles();
    CHECK(hooks_run >= 1 && destroys_run >= 1);
    CHECK(!__btrc_tls.error_pending);
    return 0;
}

static int mode_fatal_hook(int mode) {
    Node* node = node_new(&node_type, 2);
    hook_mode = mode;
    (void)__btrc_arc_release(node, &node_type);
    (void)__btrc_flush_cycles();
    fprintf(stderr, "release returned\n");
    return 71;
}

static int mode_destroy(void) {
    Node* node = node_new(&failing_destroy_type, 3);
    (void)__btrc_arc_release(node, &failing_destroy_type);
    (void)__btrc_flush_cycles();
    fprintf(stderr, "release returned\n");
    return 71;
}

static int mode_delete(void) {
    Node* node = node_new(&node_type, 4);
    Node* volatile slot = node;
    (void)__btrc_arc_retain(node);
    CHECK(__btrc_arc_destroy_slot(
        (volatile void*)&slot, node_slot_access, &node_type) == 0);
    CHECK(pending_is("cannot delete shared managed object"));
    CHECK(slot == node && destroys_run == 0);
    __btrc_error_caught();
    (void)__btrc_arc_release(node, &node_type);
    (void)__btrc_arc_release(node, &node_type);
    (void)__btrc_flush_cycles();
    CHECK(destroys_run == 1);
    return 0;
}

static int mode_parked(void) {
    /* A pad releases a slot while an error propagates: the hook starts with
     * the flag clear and the error is pending again afterwards. */
    Node* node = node_new(&node_type, 5);
    __btrc_error_raise("propagating");
    (void)__btrc_arc_release(node, &node_type);
    (void)__btrc_flush_cycles();
    CHECK(hooks_run == 1 && hook_saw_pending == 0 && destroys_run == 1);
    CHECK(pending_is("propagating"));
    __btrc_error_caught();
    return 0;
}

static int worker_refused = -1;

static int nested_action(void* raw) {
    (void)raw;
    return 9;
}

static void* failing_worker(void* raw) {
    int result = 73;
    /* A thread btrc owns holds the entry depth: the foreign entry refuses. */
    worker_refused = __btrc_native_thread_invoke(nested_action, NULL, &result) == 1
        && result == 73;
    if (raw) __btrc_error_raise("worker failure");
    return NULL;
}

static int mode_thread(void) {
    __btrc_thread_t* worker = __btrc_thread_spawn(
        failing_worker, &worker_refused, NULL, NULL, 0, NULL, NULL);
    CHECK(__btrc_thread_join(worker) == NULL);
    CHECK(pending_is("worker failure") && worker_refused == 1);
    __btrc_error_caught();

    worker = __btrc_thread_spawn(
        failing_worker, &worker_refused, NULL, NULL, 0, NULL, NULL);
    __btrc_thread_free(worker);
    CHECK(pending_is("worker failure"));
    __btrc_error_caught();

    worker = __btrc_thread_spawn(
        failing_worker, NULL, NULL, NULL, 0, NULL, NULL);
    CHECK(__btrc_thread_join(worker) == NULL && !__btrc_tls.error_pending);
    return 0;
}

static int foreign_action(void* raw) {
    int mode = *(int*)raw;
    if (__btrc_tls.native_entry_depth != 1 || __btrc_tls.foreign_wait != 1)
        return -1;
    if (mode == 1) __btrc_error_raise("callback failure");
    if (mode == 2) {
        int result = 73;
        if (__btrc_native_thread_invoke(nested_action, NULL, &result) != 1
                || result != 73) return -2;
    }
    return 42;
}

static int foreign_clean(void) {
    return __btrc_tls.error_pending == 0 && __btrc_tls.foreign_wait == 0
        && __btrc_tls.native_entry_depth == 0;
}

static void* foreign_thread(void* unused) {
    (void)unused;
    if (!foreign_clean()) return (void*)1;
    for (int index = 0; index < 96; index++) {
        int mode = index % 3;
        int result = 73;
        int status = __btrc_native_thread_invoke(foreign_action, &mode, &result);
        int failed = mode == 1;
        if (status != failed || result != (failed ? 0 : 42) || !foreign_clean())
            return (void*)2;
    }
    int result = 73;
    if (__btrc_native_thread_invoke(NULL, NULL, &result) != 1 || result != 73)
        return (void*)3;
    /* An error already pending on the thread is not the action's to clear. */
    __btrc_error_raise("stale");
    int mode = 0;
    if (__btrc_native_thread_invoke(foreign_action, &mode, &result) != 1
            || result != 73 || !pending_is("stale"))
        return (void*)4;
    __btrc_error_caught();
    return NULL;
}

static int mode_foreign(void) {
    pthread_t thread;
    CHECK(pthread_create(&thread, NULL, foreign_thread, NULL) == 0);
    void* result = NULL;
    CHECK(pthread_join(thread, &result) == 0);
    return result == NULL ? 0 : 72;
}

static int mode_unhandled(void) {
    __btrc_error_raise("nobody caught this");
    __btrc_error_unhandled();
}

int main(int argc, char** argv) {
    const char* mode = argc > 1 ? argv[1] : "";
    int status = 64;
    if (strcmp(mode, "state") == 0) status = mode_state();
    else if (strcmp(mode, "retains") == 0) status = mode_retains();
    else if (strcmp(mode, "plain") == 0) status = mode_fatal_hook(2);
    else if (strcmp(mode, "hook") == 0) status = mode_fatal_hook(3);
    else if (strcmp(mode, "destroy") == 0) status = mode_destroy();
    else if (strcmp(mode, "delete") == 0) status = mode_delete();
    else if (strcmp(mode, "parked") == 0) status = mode_parked();
    else if (strcmp(mode, "thread") == 0) status = mode_thread();
    else if (strcmp(mode, "foreign") == 0) status = mode_foreign();
    else if (strcmp(mode, "unhandled") == 0) status = mode_unhandled();
    if (status == 0) puts("PASS");
    return status;
}
