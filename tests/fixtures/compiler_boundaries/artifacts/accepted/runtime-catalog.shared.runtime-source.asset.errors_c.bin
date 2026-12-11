/* btrc-runtime-helper:begin __btrc_tls_state */
/* One thread-local record for exceptions and managed values. */
typedef struct {
    /* Error-return exception state (docs/design/error-return-exceptions.md,
     * section 2.2). error_pending is the record's first field: a function that
     * can observe an error loads the record's address once and tests the flag
     * through it. foreign_wait counts the frames of this thread that are
     * inside a call whose callee may be foreign and that test the flag when it
     * returns. native_entry_depth is non-zero while a thread entry owns this
     * thread's managed state. */
    int error_pending;
    int foreign_wait;
    int native_entry_depth;
    char error_msg[1024];
    int arc_topology_depth;
    int arc_draining;
    int arc_stripe;
    void* arc_deferred_head;
    void* arc_deferred_tail;
    void* arc_incoming_free;
    int arc_incoming_free_count;
    void (*abandon_drain_callback)(void);
    void** abandon_queue;
    int abandon_count;
    int abandon_cap;
} __btrc_tls_record;
#ifdef BTRC_SINGLE_THREADED
static __btrc_tls_record __btrc_tls;
#else
static _Thread_local __btrc_tls_record __btrc_tls;
#endif
/* btrc-runtime-helper:end __btrc_tls_state */
/* btrc-runtime-helper:begin __btrc_copy_error_message */
static inline void __btrc_copy_error_message(
        char* destination, size_t capacity, const char* source) {
    if (!destination || capacity == 0) return;
    if (!source) {
        destination[0] = '\0';
        return;
    }
    size_t length = 0;
    while (length < capacity - 1 && source[length] != '\0') length++;
    memmove(destination, source, length);
    destination[length] = '\0';
}
/* btrc-runtime-helper:end __btrc_copy_error_message */
/* btrc-runtime-helper:begin __btrc_error_raise */
/* Error-return exceptions (docs/design/error-return-exceptions.md). A throw
 * sets the calling thread's pending flag and its message, both fields of the
 * thread-local record __btrc_tls, and returns; the statement after a call that
 * can leave the flag set tests it. This is the only function that sets the
 * flag. A raise while an error is already pending is dropped: the first error
 * wins. */
#ifndef __BTRC_COLD_NOINLINE
#if defined(__GNUC__) || defined(__clang__)
#define __BTRC_COLD_NOINLINE __attribute__((cold, noinline))
#else
#define __BTRC_COLD_NOINLINE
#endif
#endif
static __BTRC_COLD_NOINLINE void __btrc_error_raise(const char* message) {
    if (__btrc_tls.error_pending) return;
    __btrc_copy_error_message(
        __btrc_tls.error_msg, sizeof __btrc_tls.error_msg,
        message ? message : "Unknown exception");
    __btrc_tls.error_pending = 1;
}
/* btrc-runtime-helper:end __btrc_error_raise */
/* btrc-runtime-helper:begin __btrc_error_caught */
/* Handler entry, called after the handler has copied the message out: a
 * destructor the flush runs may raise and catch on its own, and that
 * overwrites the message. */
static inline void __btrc_error_caught(void) {
    __btrc_tls.error_pending = 0;
    (void)__btrc_flush_cycles();
}
/* btrc-runtime-helper:end __btrc_error_caught */
/* btrc-runtime-helper:begin __btrc_error_unhandled */
#ifndef __BTRC_COLD_NOINLINE
#if defined(__GNUC__) || defined(__clang__)
#define __BTRC_COLD_NOINLINE __attribute__((cold, noinline))
#else
#define __BTRC_COLD_NOINLINE
#endif
#endif
static __BTRC_COLD_NOINLINE _Noreturn void __btrc_error_unhandled(void) {
    char message[sizeof __btrc_tls.error_msg];
    memcpy(message, __btrc_tls.error_msg, sizeof message);
    __btrc_tls.error_pending = 0;
    (void)__btrc_flush_cycles();
    fprintf(stderr, "Unhandled exception: %s\n", message);
    exit(1);
}
/* btrc-runtime-helper:end __btrc_error_unhandled */
/* btrc-runtime-helper:begin __btrc_error_guard */
/* The capturing boundary of a thread entry. An error already pending waits in
 * automatic storage while the callback runs, so the callback starts with the
 * flag clear; a new error is copied out and cleared; the waiting one is then
 * raised again. The callback counts as a frame waiting on a foreign call, so
 * a foreign-entry thunk it reaches leaves its error here. Returns 1 when the
 * callback failed. */
static inline int __btrc_error_guard(
        __btrc_hook_fn hook, void* object,
        char* error, size_t error_capacity) {
    char ambient[sizeof __btrc_tls.error_msg];
    int has_ambient = __btrc_tls.error_pending;
    ambient[0] = '\0';
    if (has_ambient) {
        memcpy(ambient, __btrc_tls.error_msg, sizeof ambient);
        __btrc_tls.error_pending = 0;
    }
    if (error && error_capacity) error[0] = '\0';
    __btrc_tls.foreign_wait++;
    hook(object);
    __btrc_tls.foreign_wait--;
    int failed = __btrc_tls.error_pending;
    if (failed) {
        __btrc_copy_error_message(
            error, error_capacity, __btrc_tls.error_msg);
        __btrc_tls.error_pending = 0;
    }
    if (has_ambient) __btrc_error_raise(ambient);
    return failed;
}
/* btrc-runtime-helper:end __btrc_error_guard */
/* btrc-runtime-helper:begin __btrc_arc_hook_guard */
/* The descriptor guard of a destructor hook. An error that leaves the hook is
 * fatal where it leaves: nothing propagates into the frame that released the
 * object. The drain has parked any error that was already pending, so the
 * hook starts with the flag clear. */
static inline int __btrc_arc_hook_guard(
        __btrc_hook_fn hook, void* object,
        char* error, size_t error_capacity) {
    (void)error;
    (void)error_capacity;
    hook(object);
    if (__btrc_tls.error_pending) __btrc_error_unhandled();
    return 0;
}
/* btrc-runtime-helper:end __btrc_arc_hook_guard */
/* btrc-runtime-helper:begin __btrc_error_reraise */
/* Delivers a captured message in the calling thread and returns: `raise` is
 * __btrc_error_raise for a generated caller, so the statement after the call
 * that reached this tests the flag. */
static inline void __btrc_error_reraise(
        __btrc_raise_fn raise, const char* message) {
    if (raise) {
        raise(message);
        return;
    }
    fprintf(stderr, "Unhandled exception: %s\n", message);
    exit(1);
}
/* btrc-runtime-helper:end __btrc_error_reraise */
