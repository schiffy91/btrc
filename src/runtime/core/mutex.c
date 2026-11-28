/* btrc-runtime-helper:begin __btrc_mutex_val_types */
typedef void* (*__btrc_mutex_value_access)(const void*);
typedef void (*__btrc_mutex_value_callback)(
    const void*, __btrc_mutex_value_access, void*, void*);
typedef void (*__btrc_mutex_finalize_callback)(void*);
typedef struct {
    __btrc_arc_header arc;
    pthread_mutex_t lock;
    void* value;
    size_t size;
    __btrc_mutex_value_access access;
    __btrc_arc_slot_access_fn slot_access;
    void* context;
    __btrc_mutex_value_callback retain;
    __btrc_mutex_value_callback release;
    __btrc_mutex_finalize_callback finalize;
    __btrc_raise_fn raise;
} __btrc_mutex_val_t;
/* btrc-runtime-helper:end __btrc_mutex_val_types */
/* btrc-runtime-helper:begin __btrc_mutex_val_create */
static __btrc_mutex_val_t* __btrc_mutex_val_create(
        void* initial, size_t size,
        __btrc_mutex_value_access access,
        __btrc_arc_slot_access_fn slot_access,
        const void* context, size_t context_size,
        __btrc_mutex_value_callback retain,
        __btrc_mutex_value_callback release,
        __btrc_mutex_finalize_callback finalize,
        __btrc_raise_fn raise) {
    if (!initial || size == 0) {
        fprintf(stderr, "btrc: Mutex requires an initial value\n");
        exit(1);
    }
    if ((!retain) != (!release) || (!access) != (!retain)
            || (slot_access && !retain) || (finalize && !release)
            || (raise && !release)
            || ((!context) != (context_size == 0))) {
        fprintf(stderr, "btrc: invalid Mutex ownership metadata\n");
        free(initial);
        exit(1);
    }
    __btrc_mutex_val_t* m = (__btrc_mutex_val_t*)__btrc_safe_realloc(
        NULL, sizeof(__btrc_mutex_val_t));
    memset(m, 0, sizeof(*m));
    int err = pthread_mutex_init(&m->lock, NULL);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex init failed (%d)\n", err);
        free(initial);
        free(m);
        exit(1);
    }
    m->value = initial;
    m->size = size;
    m->access = access;
    m->slot_access = slot_access;
    if (context_size != 0) {
        m->context = __btrc_safe_realloc(NULL, context_size);
        memcpy(m->context, context, context_size);
    }
    m->retain = retain;
    m->release = release;
    m->finalize = finalize;
    m->raise = raise;
    m->arc.rc = 1;
    m->arc.edge_rc = 0;
    m->arc.type = &__btrc_mutex_arc_descriptor;
    m->arc.state = __BTRC_ARC_LIVE;
    /* Under error returns the value callbacks are a plain retain, which
     * does not return when it fails, and a release, which cannot raise.
     * No Mutex helper raises. */
    if (m->retain)
        m->retain(m->value, m->access, m->context, m);
    return m;

}
/* btrc-runtime-helper:end __btrc_mutex_val_create */
/* btrc-runtime-helper:begin __btrc_mutex_arc_retain */
static void __btrc_mutex_arc_retain(
        const void* storage, __btrc_mutex_value_access access,
        void* context, void* owner) {
    (void)context;
    if (owner)
        (void)__btrc_arc_retain_edge(access(storage), owner);
    else
        (void)__btrc_arc_retain(access(storage));
}
/* btrc-runtime-helper:end __btrc_mutex_arc_retain */
/* btrc-runtime-helper:begin __btrc_mutex_arc_release */
static void __btrc_mutex_arc_release(
        const void* storage, __btrc_mutex_value_access access,
        void* context, void* owner) {
    void* object = access(storage);
    if (owner) {
        (void)__btrc_arc_unlink_edge(object, owner);
        (void)__btrc_arc_release_edge(
            object, (const __btrc_arc_type*)context, NULL);
    } else {
        (void)__btrc_arc_release(
            object, (const __btrc_arc_type*)context);
    }
}
/* btrc-runtime-helper:end __btrc_mutex_arc_release */
/* btrc-runtime-helper:begin __btrc_mutex_arc_finalize */
static void __btrc_mutex_arc_finalize(void* context) {
    (void)context;
    (void)__btrc_flush_cycles();
}
/* btrc-runtime-helper:end __btrc_mutex_arc_finalize */
/* btrc-runtime-helper:begin __btrc_mutex_string_retain */
static void __btrc_mutex_string_retain(
        const void* storage, __btrc_mutex_value_access access,
        void* context, void* owner) {
    (void)context;
    (void)owner;
    (void)__btrc_string_retain((const char*)access(storage));
}
/* btrc-runtime-helper:end __btrc_mutex_string_retain */
/* btrc-runtime-helper:begin __btrc_mutex_string_release */
static void __btrc_mutex_string_release(
        const void* storage, __btrc_mutex_value_access access,
        void* context, void* owner) {
    (void)context;
    (void)owner;
    __btrc_string_release((const char*)access(storage));
}
/* btrc-runtime-helper:end __btrc_mutex_string_release */
/* btrc-runtime-helper:begin __btrc_mutex_arc_type */
static void __btrc_mutex_arc_visit(
        void* object, __btrc_field_visit_fn fn, void* context) {
    __btrc_mutex_val_t* m = (__btrc_mutex_val_t*)object;
    if (!m || !fn) return;
    int err = pthread_mutex_lock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex lock failed (%d)\n", err);
        exit(1);
    }
    if (m->value && m->slot_access)
        fn((volatile void*)m->value, m->slot_access,
            (const __btrc_arc_type*)m->context, context);
    err = pthread_mutex_unlock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex unlock failed (%d)\n", err);
        exit(1);
    }
}
static void __btrc_mutex_arc_destroy(void* object) {
    __btrc_mutex_val_t* m = (__btrc_mutex_val_t*)object;
    if (!m) return;
    void* topology = m->slot_access
        ? __btrc_arc_topology_begin() : NULL;
    int err = pthread_mutex_lock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex lock failed (%d)\n", err);
        exit(1);
    }
    void* old = m->value;
    m->value = NULL;
    err = pthread_mutex_unlock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex unlock failed (%d)\n", err);
        exit(1);
    }
    err = pthread_mutex_destroy(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex destroy failed (%d)\n", err);
        exit(1);
    }
    if (m->release && old)
        m->release(old, m->access, m->context, m);
    if (topology)
        (void)__btrc_arc_topology_leave(topology);
    free(old);
    free(m->context);
    free(m);
}
static const __btrc_arc_type __btrc_mutex_arc_descriptor = {
    __btrc_mutex_arc_visit,
    __btrc_mutex_arc_destroy,
    NULL, NULL, NULL, NULL, 0
};
/* btrc-runtime-helper:end __btrc_mutex_arc_type */
/* btrc-runtime-helper:begin __btrc_mutex_val_get */
static void* __btrc_mutex_val_get(__btrc_mutex_val_t* m) {
    if (!m) {
        fprintf(stderr, "btrc: cannot get a null Mutex\n");
        exit(1);
    }
    void* copy = __btrc_safe_realloc(NULL, m->size);
    void* topology = m->slot_access
        ? __btrc_arc_topology_begin() : NULL;
    int err = pthread_mutex_lock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex lock failed (%d)\n", err);
        free(copy);
        exit(1);
    }
    memcpy(copy, m->value, m->size);
    if (m->retain)
        m->retain(copy, m->access, m->context, NULL);
    err = pthread_mutex_unlock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex unlock failed (%d)\n", err);
        free(copy);
        exit(1);
    }
    if (topology && __btrc_arc_topology_leave(topology) && m->finalize)
        m->finalize(m->context);
    return copy;

}
/* btrc-runtime-helper:end __btrc_mutex_val_get */
/* btrc-runtime-helper:begin __btrc_mutex_val_set */
static void __btrc_mutex_val_set(
        __btrc_mutex_val_t* m, void* val) {
    if (!m || !val) {
        fprintf(stderr, "btrc: cannot set a null Mutex\n");
        free(val);
        exit(1);
    }
    void* topology = m->slot_access
        ? __btrc_arc_topology_begin() : NULL;
    int err = pthread_mutex_lock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex lock failed (%d)\n", err);
        free(val);
        exit(1);
    }
    if (m->retain)
        m->retain(val, m->access, m->context, m);
    void* previous = m->value;
    m->value = val;
    err = pthread_mutex_unlock(&m->lock);
    if (err != 0) {
        fprintf(stderr, "btrc: mutex unlock failed (%d)\n", err);
        exit(1);
    }
    if (m->release)
        m->release(previous, m->access, m->context, m);
    if (topology && __btrc_arc_topology_leave(topology) && m->finalize)
        m->finalize(m->context);
    free(previous);
    return;

}
/* btrc-runtime-helper:end __btrc_mutex_val_set */
