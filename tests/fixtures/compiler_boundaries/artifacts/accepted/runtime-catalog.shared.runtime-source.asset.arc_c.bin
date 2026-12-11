/* btrc-runtime-helper:begin __btrc_weak_state */
/* Thread-safe, lock-free-load zeroing weak reference side table.
 * Objects that never acquire a weak reference pay zero extra header bytes
 * and hit a single atomic zero check on destruction. */
#define __BTRC_WEAK_SHARDS 64u
#define __BTRC_WEAK_BUCKETS 16u
#define __BTRC_WEAK_SLOT_LOCKS 64u
#define __BTRC_WEAK_DEAD_BIT 0x80000000u

typedef struct __btrc_weak_box {
    /* Bit 31: object detached/dying; bits 0..30: active btrc_weak_load readers. */
    __BTRC_ARC_AT(unsigned int) load_state;
    /* Weak-slot references plus 1 while registered in the shard table. */
    __BTRC_ARC_AT(int) weak_rc;
    void* target;
    struct __btrc_weak_box* next;
} __btrc_weak_box;

typedef struct __btrc_weak_shard {
#ifndef BTRC_SINGLE_THREADED
    _Alignas(128)
#endif
    __BTRC_ARC_AT(int) lock;
    __btrc_weak_box* buckets[__BTRC_WEAK_BUCKETS];
} __btrc_weak_shard;

typedef struct __btrc_weak_slot_lock {
#ifndef BTRC_SINGLE_THREADED
    _Alignas(128)
#endif
    __BTRC_ARC_AT(int) word;
} __btrc_weak_slot_lock;

typedef struct __btrc_weak_registry {
    __btrc_weak_shard shards[__BTRC_WEAK_SHARDS];
    __btrc_weak_slot_lock slot_locks[__BTRC_WEAK_SLOT_LOCKS];
#ifndef BTRC_SINGLE_THREADED
    _Alignas(128)
#endif
    __BTRC_ARC_AT(int) active_boxes;
} __btrc_weak_registry;

static __btrc_weak_registry __btrc_weak_table;
/* btrc-runtime-helper:end __btrc_weak_state */
/* btrc-runtime-helper:begin btrc_weak_retain */
static inline void* btrc_weak_retain(void* object) {
    if (!object) return NULL;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE
            || __BTRC_AL(&header->rc, memory_order_acquire) <= 0)
        return NULL;
    size_t hash = __btrc_ptr_hash(object);
    size_t shard_idx = hash & (__BTRC_WEAK_SHARDS - 1u);
    size_t bucket_idx = (hash >> 6) & (__BTRC_WEAK_BUCKETS - 1u);
    __btrc_weak_shard* shard = &__btrc_weak_table.shards[shard_idx];
    __btrc_arc_spin_lock(&shard->lock);
    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE
            || __BTRC_AL(&header->rc, memory_order_acquire) <= 0) {
        __btrc_arc_spin_unlock(&shard->lock);
        return NULL;
    }
    for (__btrc_weak_box* cur = shard->buckets[bucket_idx]; cur; cur = cur->next) {
        if (cur->target == object) {
#ifdef BTRC_SINGLE_THREADED
            int prev = cur->weak_rc++;
#else
            int prev = atomic_fetch_add_explicit(&cur->weak_rc, 1, memory_order_relaxed);
#endif
            if (prev == INT_MAX) {
                __btrc_arc_spin_unlock(&shard->lock);
                fprintf(stderr, "btrc: weak reference count overflow\n");
                exit(1);
            }
            __btrc_arc_spin_unlock(&shard->lock);
            return (void*)cur;
        }
    }
    __btrc_weak_box* box = (__btrc_weak_box*)__btrc_safe_calloc(1, sizeof(__btrc_weak_box));
    __BTRC_AS(&box->load_state, 0u, memory_order_relaxed);
    __BTRC_AS(&box->weak_rc, 2, memory_order_relaxed);
    box->target = object;
    box->next = shard->buckets[bucket_idx];
    shard->buckets[bucket_idx] = box;
#ifdef BTRC_SINGLE_THREADED
    __btrc_weak_table.active_boxes++;
#else
    atomic_fetch_add_explicit(&__btrc_weak_table.active_boxes, 1, memory_order_release);
#endif
    __btrc_arc_spin_unlock(&shard->lock);
    return (void*)box;
}
/* btrc-runtime-helper:end btrc_weak_retain */
/* btrc-runtime-helper:begin btrc_weak_release */
static inline void btrc_weak_release(void* weak_handle) {
    if (!weak_handle) return;
    __btrc_weak_box* box = (__btrc_weak_box*)weak_handle;
#ifdef BTRC_SINGLE_THREADED
    int prev = box->weak_rc--;
#else
    int prev = atomic_fetch_sub_explicit(&box->weak_rc, 1, memory_order_acq_rel);
#endif
    if (prev <= 0) {
        fprintf(stderr, "btrc: weak reference count underflow\n");
        exit(1);
    }
    if (prev == 1) free(box);
}
/* btrc-runtime-helper:end btrc_weak_release */
/* btrc-runtime-helper:begin btrc_weak_load */
static inline void* btrc_weak_load(void* weak_handle) {
    if (!weak_handle) return NULL;
    __btrc_weak_box* box = (__btrc_weak_box*)weak_handle;
#ifdef BTRC_SINGLE_THREADED
    if (box->load_state & __BTRC_WEAK_DEAD_BIT) return NULL;
    void* obj = box->target;
    if (!obj) return NULL;
    __btrc_arc_header* header = __btrc_arc_header_of(obj);
    if (header->state != __BTRC_ARC_LIVE || header->rc <= 0) return NULL;
    if (header->rc == INT_MAX) {
        fprintf(stderr, "btrc: reference count overflow\n");
        exit(1);
    }
    header->rc++;
    if (header->live_witness == obj) header->live_witness = NULL;
    return obj;
#else
    unsigned int st = atomic_load_explicit(&box->load_state, memory_order_acquire);
    for (;;) {
        if (st & __BTRC_WEAK_DEAD_BIT) return NULL;
        if (atomic_compare_exchange_weak_explicit(
                &box->load_state, &st, st + 1u,
                memory_order_acquire, memory_order_acquire))
            break;
    }
    void* obj = box->target;
    void* result = NULL;
    if (obj) {
        size_t stripe = __btrc_arc_my_stripe();
        __btrc_arc_mutator_enter(stripe);
        __btrc_arc_header* header = __btrc_arc_header_of(obj);
        const __btrc_arc_type* arc_type = header->type;
        int obj_locked = !arc_type || arc_type->visit != NULL;
        if (obj_locked) __btrc_arc_obj_lock(obj);
        if (atomic_load_explicit(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE) {
            int rc = atomic_load_explicit(&header->rc, memory_order_acquire);
            while (rc > 0) {
                if (rc == INT_MAX) {
                    if (obj_locked) __btrc_arc_obj_unlock(obj);
                    __btrc_arc_mutator_leave(stripe);
                    atomic_fetch_sub_explicit(&box->load_state, 1u, memory_order_release);
                    fprintf(stderr, "btrc: reference count overflow\n");
                    exit(1);
                }
                if (atomic_compare_exchange_weak_explicit(
                        &header->rc, &rc, rc + 1,
                        memory_order_acq_rel, memory_order_acquire)) {
                    if (obj_locked) {
                        void* witness = atomic_load_explicit(&header->live_witness, memory_order_relaxed);
                        if (witness == obj) {
                            atomic_compare_exchange_strong_explicit(
                                &header->live_witness, &witness, NULL,
                                memory_order_relaxed, memory_order_relaxed);
                        }
                    }
                    result = obj;
                    break;
                }
            }
        }
        if (obj_locked) __btrc_arc_obj_unlock(obj);
        __btrc_arc_mutator_leave(stripe);
    }
    atomic_fetch_sub_explicit(&box->load_state, 1u, memory_order_release);
    return result;
#endif
}
/* btrc-runtime-helper:end btrc_weak_load */
/* btrc-runtime-helper:begin __btrc_weak_load_slot */
static inline void* __btrc_weak_load_slot(void** slot) {
    if (!slot) return NULL;
    size_t lock_idx = __btrc_ptr_hash(slot) & (__BTRC_WEAK_SLOT_LOCKS - 1u);
    __btrc_arc_spin_lock(&__btrc_weak_table.slot_locks[lock_idx].word);
    __btrc_weak_box* box = (__btrc_weak_box*)(*slot);
    if (!box) {
        __btrc_arc_spin_unlock(&__btrc_weak_table.slot_locks[lock_idx].word);
        return NULL;
    }
    if (__BTRC_AL(&box->load_state, memory_order_acquire) & __BTRC_WEAK_DEAD_BIT) {
        *slot = NULL;
        __btrc_arc_spin_unlock(&__btrc_weak_table.slot_locks[lock_idx].word);
        btrc_weak_release(box);
        return NULL;
    }
#ifdef BTRC_SINGLE_THREADED
    box->weak_rc++;
#else
    atomic_fetch_add_explicit(&box->weak_rc, 1, memory_order_relaxed);
#endif
    __btrc_arc_spin_unlock(&__btrc_weak_table.slot_locks[lock_idx].word);
    void* obj = btrc_weak_load(box);
    btrc_weak_release(box);
    return obj;
}
/* btrc-runtime-helper:end __btrc_weak_load_slot */
/* btrc-runtime-helper:begin btrc_weak_store */
static inline void btrc_weak_store(void** slot, void* new_strong_obj) {
    if (!slot) return;
    void* new_box = new_strong_obj ? btrc_weak_retain(new_strong_obj) : NULL;
    size_t lock_idx = __btrc_ptr_hash(slot) & (__BTRC_WEAK_SLOT_LOCKS - 1u);
    __btrc_arc_spin_lock(&__btrc_weak_table.slot_locks[lock_idx].word);
    void* old_box = *slot;
    *slot = new_box;
    __btrc_arc_spin_unlock(&__btrc_weak_table.slot_locks[lock_idx].word);
    if (old_box) btrc_weak_release(old_box);
}
/* btrc-runtime-helper:end btrc_weak_store */
/* btrc-runtime-helper:begin __btrc_weak_detach */
static inline void __btrc_weak_detach(void* object) {
    if (!object) return;
    if (__BTRC_AL(&__btrc_weak_table.active_boxes, memory_order_acquire) == 0)
        return;
    size_t hash = __btrc_ptr_hash(object);
    size_t shard_idx = hash & (__BTRC_WEAK_SHARDS - 1u);
    size_t bucket_idx = (hash >> 6) & (__BTRC_WEAK_BUCKETS - 1u);
    __btrc_weak_shard* shard = &__btrc_weak_table.shards[shard_idx];
    __btrc_arc_spin_lock(&shard->lock);
    __btrc_weak_box** link = &shard->buckets[bucket_idx];
    __btrc_weak_box* found = NULL;
    while (*link) {
        if ((*link)->target == object) {
            found = *link;
            *link = found->next;
            found->next = NULL;
            break;
        }
        link = &(*link)->next;
    }
    if (found) {
#ifdef BTRC_SINGLE_THREADED
        __btrc_weak_table.active_boxes--;
#else
        atomic_fetch_sub_explicit(&__btrc_weak_table.active_boxes, 1, memory_order_release);
#endif
    }
    __btrc_arc_spin_unlock(&shard->lock);
    if (!found) return;
#ifdef BTRC_SINGLE_THREADED
    found->load_state |= __BTRC_WEAK_DEAD_BIT;
#else
    atomic_fetch_or_explicit(&found->load_state, __BTRC_WEAK_DEAD_BIT, memory_order_acq_rel);
    while ((atomic_load_explicit(&found->load_state, memory_order_acquire) & ~__BTRC_WEAK_DEAD_BIT) != 0u)
        __btrc_arc_lock_relax();
#endif
    found->target = NULL;
    btrc_weak_release(found);
}
/* btrc-runtime-helper:end __btrc_weak_detach */
/* btrc-runtime-helper:begin __btrc_ui_destroy_state */
/* Optional main-thread destructor affinity dispatcher for @ui classes. */
typedef void (*BtrcUiDestroyDispatcher)(void (*destroy_fn)(void*), void* obj);
static _Atomic(BtrcUiDestroyDispatcher) __btrc_ui_destroy_dispatcher;
static _Atomic uint64_t __btrc_ui_destroy_thread_token;
/* btrc-runtime-helper:end __btrc_ui_destroy_state */
/* btrc-runtime-helper:begin btrc_current_thread_token */
static inline uint64_t btrc_current_thread_token(void) {
#if defined(__EMSCRIPTEN__)
    return 1ULL;
#else
    pthread_t current = pthread_self();
    uint64_t token = 0ULL;
    size_t copy_bytes = sizeof(current) < sizeof(token) ? sizeof(current) : sizeof(token);
    memcpy(&token, &current, copy_bytes);
    return token == 0ULL ? 1ULL : token;
#endif
}
/* btrc-runtime-helper:end btrc_current_thread_token */
/* btrc-runtime-helper:begin btrc_register_ui_destructor_dispatcher */
static inline void btrc_register_ui_destructor_dispatcher(
        BtrcUiDestroyDispatcher fn, uint64_t ui_thread_token) {
    uint64_t token = ui_thread_token != 0ULL ? ui_thread_token : btrc_current_thread_token();
    atomic_store_explicit(&__btrc_ui_destroy_thread_token, token, memory_order_release);
    atomic_store_explicit(&__btrc_ui_destroy_dispatcher, fn, memory_order_release);
}
/* btrc-runtime-helper:end btrc_register_ui_destructor_dispatcher */
/* btrc-runtime-helper:begin btrc_clear_ui_destructor_dispatcher */
static inline void btrc_clear_ui_destructor_dispatcher(void) {
    atomic_store_explicit(
        &__btrc_ui_destroy_dispatcher, (BtrcUiDestroyDispatcher)0, memory_order_release);
    atomic_store_explicit(&__btrc_ui_destroy_thread_token, 0ULL, memory_order_release);
}
/* btrc-runtime-helper:end btrc_clear_ui_destructor_dispatcher */
/* btrc-runtime-helper:begin btrc_destroy_on_ui_thread */
static inline void btrc_destroy_on_ui_thread(
        void (*destroy_fn)(void*), void* obj) {
    if (!destroy_fn) return;
    BtrcUiDestroyDispatcher fn = atomic_load_explicit(
        &__btrc_ui_destroy_dispatcher, memory_order_acquire);
    if (!fn) {
        destroy_fn(obj);
        return;
    }
    uint64_t ui_token = atomic_load_explicit(
        &__btrc_ui_destroy_thread_token, memory_order_acquire);
    if (ui_token != 0ULL && btrc_current_thread_token() != ui_token) {
        fn(destroy_fn, obj);
        return;
    }
    destroy_fn(obj);
}
/* btrc-runtime-helper:end btrc_destroy_on_ui_thread */
