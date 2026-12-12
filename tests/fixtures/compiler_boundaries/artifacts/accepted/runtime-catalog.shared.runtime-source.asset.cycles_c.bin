/* btrc-runtime-helper:begin __btrc_arc_callback_types */
/* Type-erased ARC metadata shared by ownership paths. Macro parameters use
 * reserved names: this helper is always emitted, and the reference compiler
 * reads its text for the type names it keeps alive. */
#ifdef BTRC_SINGLE_THREADED
typedef int __btrc_arc_count;
#define __BTRC_ARC_AT(__btrc_t) __btrc_t
#define __BTRC_AL(__btrc_p, __btrc_mo) (*(__btrc_p))
#define __BTRC_AS(__btrc_p, __btrc_v, __btrc_mo) ((void)(*(__btrc_p) = (__btrc_v)))
#else
typedef _Atomic int __btrc_arc_count;
#define __BTRC_ARC_AT(__btrc_t) _Atomic(__btrc_t)
#define __BTRC_AL(__btrc_p, __btrc_mo) atomic_load_explicit((__btrc_p), (__btrc_mo))
#define __BTRC_AS(__btrc_p, __btrc_v, __btrc_mo) atomic_store_explicit((__btrc_p), (__btrc_v), (__btrc_mo))
#endif
typedef struct __btrc_arc_type __btrc_arc_type;
typedef struct __btrc_arc_incoming __btrc_arc_incoming;
typedef enum {
    __BTRC_ARC_LIVE = 1,
    __BTRC_ARC_QUEUED = 2,
    __BTRC_ARC_DESTROYING = 3
} __btrc_arc_state;
typedef struct __btrc_arc_header {
    __btrc_arc_count rc;
    __btrc_arc_count edge_rc;
    /* One current incoming-edge owner, or self as a full-snapshot sentinel. */
    __BTRC_ARC_AT(void*) live_witness;
    const __btrc_arc_type* type;
    __btrc_arc_incoming* incoming;
    void* deferred_next;
    unsigned char suppress_hook;
    __BTRC_ARC_AT(unsigned char) in_suspects;
    /* Bit 15: per-object edge spinlock; bits 0..14: active witness-walk pins. */
    __BTRC_ARC_AT(unsigned short) pin_lock;
    __BTRC_ARC_AT(int) state;
    __BTRC_ARC_AT(unsigned char) witness_root;
    __BTRC_ARC_AT(unsigned long long) live_epoch;
} __btrc_arc_header;
struct __btrc_arc_incoming {
    void* owner;
    __btrc_arc_incoming* next;
};
typedef void (*__btrc_destroy_fn)(void*);
typedef void* (*__btrc_arc_slot_access_fn)(
    volatile void*, void*, void*, int);
typedef void (*__btrc_field_visit_fn)(
    volatile void*, __btrc_arc_slot_access_fn,
    const __btrc_arc_type*, void*);
typedef void (*__btrc_visit_fn)(
    void*, __btrc_field_visit_fn, void*);
typedef void (*__btrc_hook_fn)(void*);
typedef int (*__btrc_hook_guard_fn)(
    __btrc_hook_fn, void*, char*, size_t);
typedef void (*__btrc_raise_fn)(const char*);
typedef struct {
    const char* name;
    const void* methods;
} __btrc_interface_entry;
struct __btrc_arc_type {
    __btrc_visit_fn visit;
    __btrc_destroy_fn destroy;
    __btrc_hook_fn hook;
    __btrc_hook_guard_fn guard;
    __btrc_raise_fn raise;
    const __btrc_interface_entry* interfaces;
    size_t interface_count;
};
/* btrc-runtime-helper:end __btrc_arc_callback_types */
/* btrc-runtime-helper:begin __btrc_arc_header_of */
static inline __btrc_arc_header* __btrc_arc_header_of(void* object) {
    return (__btrc_arc_header*)object;
}
/* btrc-runtime-helper:end __btrc_arc_header_of */
/* btrc-runtime-helper:begin __btrc_arc_type_of */
static inline const __btrc_arc_type* __btrc_arc_type_of(
        void* object, const __btrc_arc_type* fallback) {
    if (object && __btrc_arc_header_of(object)->type)
        return __btrc_arc_header_of(object)->type;
    return fallback;
}
/* btrc-runtime-helper:end __btrc_arc_type_of */
/* btrc-runtime-helper:begin __btrc_interface_try_methods */
static inline const void* __btrc_interface_try_methods(void* object, const char* name) {
    const __btrc_arc_type* type = __btrc_arc_type_of(object, NULL);
    size_t first = 0;
    size_t last = type ? type->interface_count : 0;
    while (first < last) {
        size_t middle = first + (last - first) / 2;
        int order = strcmp(type->interfaces[middle].name, name);
        if (order == 0) return type->interfaces[middle].methods;
        if (order < 0) first = middle + 1;
        else last = middle;
    }
    return NULL;
}
/* btrc-runtime-helper:end __btrc_interface_try_methods */
/* btrc-runtime-helper:begin __btrc_interface_methods */
static inline const void* __btrc_interface_methods(void* object, const char* name) {
    const void* methods = __btrc_interface_try_methods(object, name);
    if (methods) return methods;
    fprintf(stderr, "btrc: invalid interface receiver for %s\n", name);
    abort();
}
/* btrc-runtime-helper:end __btrc_interface_methods */
/* btrc-runtime-helper:begin __btrc_arc_validate */
/* Header invariants are checked on every retain, release and edge move.
 * That is a debugging aid, not a memory-safety boundary: the checks cost
 * about a twentieth of a compiled program's time, so they stay on under a
 * sanitizer or BTRC_ARC_CHECKS and are compiled out otherwise. */
#if defined(BTRC_ARC_CHECKS) || defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_THREAD__)
#define __BTRC_ARC_CHECKS 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer) || __has_feature(thread_sanitizer)
#define __BTRC_ARC_CHECKS 1
#endif
#endif
#if !defined(__BTRC_ARC_CHECKS) || (defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME))
#define __btrc_arc_validate(object) ((void)(object))
#else
static inline void __btrc_arc_validate(void* object) {
    if (!object) return;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    int state = __BTRC_AL(&header->state, memory_order_acquire);
    int erc = __BTRC_AL(&header->edge_rc, memory_order_acquire);
    int rc = __BTRC_AL(&header->rc, memory_order_acquire);
    void* witness = __BTRC_AL(&header->live_witness, memory_order_relaxed);
    int live = state == __BTRC_ARC_LIVE
        && rc > 0 && erc >= 0
        && erc <= rc
        && header->deferred_next == NULL && !header->suppress_hook;
    int queued = state == __BTRC_ARC_QUEUED
        && rc == 0 && erc == 0
        && witness == NULL && header->incoming == NULL;
    int destroying = state == __BTRC_ARC_DESTROYING
        && rc == 0 && erc == 0
        && witness == NULL && header->incoming == NULL
        && header->deferred_next == NULL && !header->suppress_hook;
    if ((!live && !queued && !destroying) || !header->type
            || !header->type->destroy
            || (header->type->hook
                && (!header->type->guard || !header->type->raise))) {
        fprintf(stderr, "btrc: invalid ARC header\n");
        exit(1);
    }
}
#endif
/* btrc-runtime-helper:end __btrc_arc_validate */
/* The unlocked check is a row of its own: a unit can carry the collector,
 * which validates headers, without any ARC mutation, the only code that
 * checks them unlocked, and clang rejects an unused function. */
/* btrc-runtime-helper:begin __btrc_arc_validate_unlocked */
#if !defined(__BTRC_ARC_CHECKS) || (defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME))
#define __btrc_arc_validate_unlocked(object) ((void)(object))
#else
static inline void __btrc_arc_validate_unlocked(void* object) {
    if (!object) return;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    int state = __BTRC_AL(&header->state, memory_order_acquire);
    int rc = __BTRC_AL(&header->rc, memory_order_acquire);
    int erc = __BTRC_AL(&header->edge_rc, memory_order_acquire);
    int live = state == __BTRC_ARC_LIVE
        && rc > 0 && erc >= 0
        && header->deferred_next == NULL && !header->suppress_hook;
    int queued = state == __BTRC_ARC_QUEUED && rc == 0 && erc == 0;
    int destroying = state == __BTRC_ARC_DESTROYING
        && rc == 0 && erc == 0
        && header->deferred_next == NULL && !header->suppress_hook;
    if ((!live && !queued && !destroying) || !header->type
            || !header->type->destroy
            || (header->type->hook
                && (!header->type->guard || !header->type->raise))) {
        fprintf(stderr, "btrc: invalid ARC header\n");
        exit(1);
    }
}
#endif
/* btrc-runtime-helper:end __btrc_arc_validate_unlocked */
/* btrc-runtime-helper:begin __btrc_suspect_state */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
#define __btrc_arc_auto_cycles_due() (0)
#else
/* ARC cycle detection: suspect buffer */
static void** __btrc_suspects = NULL;
static int __btrc_suspect_count = 0;
static __BTRC_ARC_AT(int) __btrc_suspect_count_atomic = 0;
static __BTRC_ARC_AT(unsigned long long) __btrc_s_adds = 0;
static __BTRC_ARC_AT(unsigned long long) __btrc_s_last = 0;
static __BTRC_ARC_AT(unsigned long long) __btrc_cycle_collections_atomic = 0;
static __btrc_visit_fn* __btrc_visit_table = NULL;
static __btrc_destroy_fn* __btrc_destroy_table = NULL;
static void** __btrc_suspect_keys = NULL;
/* Buffer index of the suspect held at each hash slot, so forgetting one never
 * scans the buffer. */
static int* __btrc_suspect_slots = NULL;
static int __btrc_suspect_key_cap = 0;
static inline int __btrc_arc_auto_cycles_due(void) {
    int n = __BTRC_AL(&__btrc_suspect_count_atomic, memory_order_relaxed);
    if (n <= 0) return 0;
    if (n >= 256) return 1;
    unsigned long long a = __BTRC_AL(&__btrc_s_adds, memory_order_acquire), l = __BTRC_AL(&__btrc_s_last, memory_order_acquire);
    return a >= l && (a - l) >= 128ULL;
}
#endif
/* btrc-runtime-helper:end __btrc_suspect_state */
/* btrc-runtime-helper:begin __btrc_suspect_capacity */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static int __btrc_suspect_cap = 0;
#endif
/* btrc-runtime-helper:end __btrc_suspect_capacity */
/* btrc-runtime-helper:begin __btrc_ptr_hash */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
#define __btrc_ptr_hash(ptr) \
    ((size_t)(((((uintptr_t)(ptr)) ^ (((uintptr_t)(ptr)) >> 17)) \
        ^ ((((uintptr_t)(ptr)) ^ (((uintptr_t)(ptr)) >> 17)) >> 9))))
#else
static inline size_t __btrc_ptr_hash(const void* ptr) {
    uintptr_t value = (uintptr_t)ptr;
    value ^= value >> 17;
    value ^= value >> 9;
    return (size_t)value;
}
#endif
/* btrc-runtime-helper:end __btrc_ptr_hash */
/* btrc-runtime-helper:begin __btrc_suspect_locked */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
#define __btrc_suspect_locked(obj, visit, destroy) \
    ((void)(obj), (void)(visit), (void)(destroy), \
        (void)__btrc_safe_realloc, (void)__btrc_arc_type_of)
#else
static int __btrc_suspect_next_capacity(
        int capacity, const char* message) {
    if (capacity < 0 || capacity > INT_MAX / 2) {
        fprintf(stderr, "btrc: %s\n", message);
        exit(1);
    }
    return capacity ? capacity * 2 : 256;
}
static size_t __btrc_suspect_capacity_bytes(
        int capacity, size_t element_size, const char* message) {
    if (capacity < 0 || (element_size != 0
            && (size_t)capacity > SIZE_MAX / element_size)) {
        fprintf(stderr, "btrc: %s\n", message);
        exit(1);
    }
    return (size_t)capacity * element_size;
}
static void __btrc_grow_suspect_keys_locked(void) {
    int cap = __btrc_suspect_next_capacity(
        __btrc_suspect_key_cap, "cycle suspect hash overflow");
    size_t bytes = __btrc_suspect_capacity_bytes(
        cap, sizeof(void*), "cycle suspect hash size overflow");
    size_t slot_bytes = __btrc_suspect_capacity_bytes(
        cap, sizeof(int), "cycle suspect hash size overflow");
    void** keys = (void**)__btrc_safe_calloc(1, bytes);
    int* slots = (int*)__btrc_safe_calloc(1, slot_bytes);
    for (int i = 0; i < __btrc_suspect_count; i++) {
        size_t index = __btrc_ptr_hash(__btrc_suspects[i]) & ((size_t)cap - 1);
        while (keys[index]) index = (index + 1) & ((size_t)cap - 1);
        keys[index] = __btrc_suspects[i];
        slots[index] = i;
    }
    free(__btrc_suspect_keys);
    free(__btrc_suspect_slots);
    __btrc_suspect_keys = keys;
    __btrc_suspect_slots = slots;
    __btrc_suspect_key_cap = cap;
}
static inline void __btrc_suspect_locked(void* obj, __btrc_visit_fn visit,
                           __btrc_destroy_fn destroy) {
    if (!obj) return;
    __btrc_arc_validate(obj);
    __btrc_arc_header* header = __btrc_arc_header_of(obj);
    if (__BTRC_AL(&header->rc, memory_order_acquire)
            > __BTRC_AL(&header->edge_rc, memory_order_acquire))
        return;
    __btrc_arc_type fallback = {
        .visit = visit, .destroy = destroy,
        .hook = NULL, .guard = NULL, .raise = NULL};
    const __btrc_arc_type* type = __btrc_arc_type_of(obj, &fallback);
    if (!type || !type->visit || !type->destroy) return;
    if (__btrc_suspect_count < 0 || __btrc_suspect_count == INT_MAX
            || __btrc_suspect_cap < 0
            || __btrc_suspect_count > __btrc_suspect_cap) {
        fprintf(stderr, "btrc: cycle suspect overflow\n");
        exit(1);
    }
    if (__btrc_suspect_key_cap == 0
            || __btrc_suspect_count >= __btrc_suspect_key_cap / 2)
        __btrc_grow_suspect_keys_locked();
    size_t key = __btrc_ptr_hash(obj)
        & ((size_t)__btrc_suspect_key_cap - 1);
    while (__btrc_suspect_keys[key]) {
        if (__btrc_suspect_keys[key] == obj) return;
        key = (key + 1) & ((size_t)__btrc_suspect_key_cap - 1);
    }
    if (__btrc_suspect_count >= __btrc_suspect_cap) {
        int new_cap = __btrc_suspect_next_capacity(
            __btrc_suspect_cap, "cycle suspect overflow");
        size_t object_bytes = __btrc_suspect_capacity_bytes(
            new_cap, sizeof(void*), "cycle suspect size overflow");
        size_t visit_bytes = __btrc_suspect_capacity_bytes(
            new_cap, sizeof(__btrc_visit_fn),
            "cycle suspect size overflow");
        size_t destroy_bytes = __btrc_suspect_capacity_bytes(
            new_cap, sizeof(__btrc_destroy_fn),
            "cycle suspect size overflow");
        __btrc_suspects = (void**)__btrc_safe_realloc(
            __btrc_suspects, object_bytes);
        __btrc_visit_table = (__btrc_visit_fn*)__btrc_safe_realloc(
            __btrc_visit_table, visit_bytes);
        __btrc_destroy_table = (__btrc_destroy_fn*)__btrc_safe_realloc(
            __btrc_destroy_table, destroy_bytes);
        __btrc_suspect_cap = new_cap;
    }
    __btrc_suspects[__btrc_suspect_count] = obj;
    __btrc_visit_table[__btrc_suspect_count] = type->visit;
    __btrc_destroy_table[__btrc_suspect_count] = type->destroy;
    __btrc_suspect_keys[key] = obj;
    __btrc_suspect_slots[key] = __btrc_suspect_count;
    __btrc_suspect_count++;
    __BTRC_AS(&header->in_suspects, 1, memory_order_release);
#ifdef BTRC_SINGLE_THREADED
    __btrc_s_adds++;
#else
    atomic_fetch_add_explicit(&__btrc_s_adds, 1ULL, memory_order_release);
#endif
    __BTRC_AS(
        &__btrc_suspect_count_atomic, __btrc_suspect_count, memory_order_release);
}
#endif
/* btrc-runtime-helper:end __btrc_suspect_locked */
/* btrc-runtime-helper:begin __btrc_suspect */
static inline void __btrc_suspect(
        void* obj, __btrc_visit_fn visit, __btrc_destroy_fn destroy) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)obj; (void)visit; (void)destroy;
#else
    if (!obj) return;
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_obj_lock(obj);
    __btrc_arc_suspect_lock();
    __btrc_suspect_locked(obj, visit, destroy);
    __btrc_arc_suspect_unlock();
    __btrc_arc_obj_unlock(obj);
    __btrc_arc_mutator_leave(stripe);
#endif
}
/* btrc-runtime-helper:end __btrc_suspect */
/* btrc-runtime-helper:begin __btrc_arc_lock_state */
/* Striped snapshot gate + per-object locks (order: gate < slot < obj < suspect). */
#define __BTRC_ARC_STRIPE_COUNT 64
#define __BTRC_ARC_SLOT_LOCK_STRIPES 512
#define __BTRC_ARC_OBJ_LOCK_BIT ((unsigned short)0x8000u)
#define __BTRC_ARC_PIN_MASK ((unsigned short)0x7FFFu)

#ifdef BTRC_SINGLE_THREADED
typedef struct __btrc_arc_shared_locks {
    unsigned long long live_epoch;
} __btrc_arc_shared_locks;

#ifndef BTRC_BATCH_FAST_RUNTIME
static __btrc_arc_shared_locks __btrc_arc_shared;
#endif

#define __btrc_arc_lock_relax() ((void)0)
#define __btrc_arc_lock_backoff(spins) ((void)(spins))
#define __btrc_arc_spin_lock(word) ((void)(word))
#define __btrc_arc_spin_unlock(word) ((void)(word))
#define __btrc_arc_lock_raw() ((void)0)
#define __btrc_arc_unlock_raw() ((void)0)
#define __btrc_arc_my_stripe() ((size_t)0)

#ifdef BTRC_BATCH_FAST_RUNTIME
#define __btrc_arc_cur_epoch() (1ULL)
#define __btrc_arc_bump_epoch() ((void)0)
#else
#define __btrc_arc_cur_epoch() (__btrc_arc_shared.live_epoch + 1ULL)
#define __btrc_arc_bump_epoch() ((void)(++__btrc_arc_shared.live_epoch))
#endif
#define __btrc_arc_stripe_for(tls_ptr) ((void)(tls_ptr), (size_t)0)

#define __btrc_arc_drain_all_mutators() ((void)0)
#define __btrc_arc_any_topology_active() (__btrc_tls.arc_topology_depth > 0)

#define __btrc_arc_suspect_lock() ((void)0)
#define __btrc_arc_suspect_unlock() ((void)0)
#define __btrc_arc_slot_stripe(ptr) ((void)(ptr), (size_t)0)
#define __btrc_arc_slot_lock(stripe) ((void)(stripe))
#define __btrc_arc_slot_unlock(stripe) ((void)(stripe))
#define __btrc_arc_obj_lock(object) ((void)(object))
#define __btrc_arc_obj_unlock(object) ((void)(object))
#define __btrc_arc_lock_objs(a, b, c, out, count_out) do { \
    (void)(a); (void)(b); (void)(c); (void)(out); \
    (count_out) = 0; \
} while (0)
#define __btrc_arc_unlock_objs(objs, count) do { \
    (void)(objs); (void)(count); \
} while (0)
#else
typedef struct __btrc_arc_stripe {
    _Alignas(128) _Atomic int active;
    _Atomic int topo_entering;
    _Atomic int topology;
    _Atomic int drains;
} __btrc_arc_stripe;

typedef struct __btrc_arc_pad_lock {
    _Alignas(128) _Atomic int word;
} __btrc_arc_pad_lock;

typedef struct __btrc_arc_shared_locks {
    __btrc_arc_stripe stripes[__BTRC_ARC_STRIPE_COUNT];
    __btrc_arc_pad_lock slot_locks[__BTRC_ARC_SLOT_LOCK_STRIPES];
    _Alignas(128) _Atomic int suspect_lock;
    _Atomic unsigned int next_stripe;
    _Atomic unsigned long long live_epoch;
} __btrc_arc_shared_locks;

static _Atomic int __btrc_arc_lock_word = 0;
static __btrc_arc_shared_locks __btrc_arc_shared;

#if !defined(BTRC_FREESTANDING)
#if defined(_WIN32)
#if !defined(_WINBASE_) && !defined(_SYNCHAPI_H_) && !defined(_PROCESSTHREADSAPI_H_)
extern int SwitchToThread(void);
extern void Sleep(unsigned long dwMilliseconds);
#endif
#else
extern int sched_yield(void);
#endif
#endif
static inline void __btrc_arc_lock_relax(void) {
#if defined(__aarch64__) || defined(__arm__)
    __asm__ __volatile__("yield" ::: "memory");
#elif (defined(__x86_64__) || defined(__i386__)) && (defined(__GNUC__) || defined(__clang__))
    __asm__ __volatile__("pause" ::: "memory");
#endif
}
static void __btrc_arc_lock_backoff(unsigned int* spins) {
    unsigned int s = *spins;
    if (s < 32u) { for (unsigned int i = 0u, r = 1u << (s < 3u ? s : 3u); i < r; i++) __btrc_arc_lock_relax(); *spins = s + 1u; return; }
#if defined(BTRC_FREESTANDING)
    __btrc_arc_lock_relax();
#elif defined(_WIN32)
    if (s < 64u) { (void)SwitchToThread(); *spins = s + 1u; } else Sleep(1u);
#else
    if (s < 64u) { (void)sched_yield(); *spins = s + 1u; }
#if defined(CLOCK_REALTIME)
    else { long ns = 50000L << (s - 64u < 4u ? s - 64u : 4u); struct timespec req = { .tv_sec = 0, .tv_nsec = ns > 1000000L ? 1000000L : ns }; (void)nanosleep(&req, NULL); if (s < 68u) *spins = s + 1u; }
#else
    else (void)sched_yield();
#endif
#endif
}
static inline void __btrc_arc_spin_lock(_Atomic int* word) {
    for (unsigned int spins = 0u;;) {
        if (!atomic_exchange_explicit(word, 1, memory_order_acquire))
            return;
        while (atomic_load_explicit(word, memory_order_relaxed))
            __btrc_arc_lock_backoff(&spins);
    }
}

static inline void __btrc_arc_spin_unlock(_Atomic int* word) {
    atomic_store_explicit(word, 0, memory_order_release);
}

static void __btrc_arc_lock_raw(void) {
    __btrc_arc_spin_lock(&__btrc_arc_lock_word);
}

static void __btrc_arc_unlock_raw(void) {
    __btrc_arc_spin_unlock(&__btrc_arc_lock_word);
}

static inline size_t __btrc_arc_my_stripe(void) {
    int stripe = __btrc_tls.arc_stripe;
    if (stripe > 0) return (size_t)(stripe - 1);
    size_t assigned = (size_t)atomic_fetch_add_explicit(
        &__btrc_arc_shared.next_stripe, 1u, memory_order_relaxed)
        & (__BTRC_ARC_STRIPE_COUNT - 1);
    __btrc_tls.arc_stripe = (int)(assigned + 1);
    return assigned;
}

#define __btrc_arc_cur_epoch() \
    (atomic_load_explicit(&__btrc_arc_shared.live_epoch, memory_order_seq_cst) + 1ULL)
#define __btrc_arc_bump_epoch() \
    ((void)atomic_fetch_add_explicit(&__btrc_arc_shared.live_epoch, 1ULL, memory_order_seq_cst))
#define __btrc_arc_stripe_for(tls_ptr) \
    ((tls_ptr)->arc_stripe > 0 ? (size_t)((tls_ptr)->arc_stripe - 1) : __btrc_arc_my_stripe())

static inline void __btrc_arc_drain_all_mutators(void) {
    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUNT; i++)
        for (unsigned int spins = 0u; atomic_load_explicit(
                &__btrc_arc_shared.stripes[i].active, memory_order_seq_cst) != 0;)
            __btrc_arc_lock_backoff(&spins);
}

static inline int __btrc_arc_any_topology_active(void) {
    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUNT; i++) {
        for (unsigned int spins = 0u; atomic_load_explicit(
                &__btrc_arc_shared.stripes[i].topo_entering, memory_order_seq_cst) != 0;)
            __btrc_arc_lock_backoff(&spins);
        if (atomic_load_explicit(
                &__btrc_arc_shared.stripes[i].topology, memory_order_seq_cst) != 0)
            return 1;
    }
    return 0;
}

#define __btrc_arc_suspect_lock() \
    __btrc_arc_spin_lock(&__btrc_arc_shared.suspect_lock)
#define __btrc_arc_suspect_unlock() \
    __btrc_arc_spin_unlock(&__btrc_arc_shared.suspect_lock)
#define __btrc_arc_slot_stripe(ptr) \
    ((size_t)((((uintptr_t)(ptr) >> 4) ^ ((uintptr_t)(ptr) >> 13) \
        ^ ((uintptr_t)(ptr) >> 22)) & (__BTRC_ARC_SLOT_LOCK_STRIPES - 1)))
#define __btrc_arc_slot_lock(stripe) \
    __btrc_arc_spin_lock(&__btrc_arc_shared.slot_locks[(stripe)].word)
#define __btrc_arc_slot_unlock(stripe) \
    __btrc_arc_spin_unlock(&__btrc_arc_shared.slot_locks[(stripe)].word)
#define __btrc_arc_obj_lock(object) do { \
    _Atomic unsigned short* __btrc_pl = &__btrc_arc_header_of(object)->pin_lock; \
    for (unsigned int __btrc_spins = 0u;;) { \
        if (!(atomic_fetch_or_explicit( \
                __btrc_pl, __BTRC_ARC_OBJ_LOCK_BIT, memory_order_acquire) \
                & __BTRC_ARC_OBJ_LOCK_BIT)) \
            break; \
        while (atomic_load_explicit(__btrc_pl, memory_order_relaxed) \
                & __BTRC_ARC_OBJ_LOCK_BIT) \
            __btrc_arc_lock_backoff(&__btrc_spins); \
    } \
} while (0)
#define __btrc_arc_obj_unlock(object) \
    ((void)atomic_fetch_and_explicit( \
        &__btrc_arc_header_of(object)->pin_lock, \
        __BTRC_ARC_PIN_MASK, memory_order_release))
#define __btrc_arc_lock_objs(a, b, c, out, count_out) do { \
    void* __btrc_raw[3]; \
    int __btrc_n = 0; \
    if ((a)) __btrc_raw[__btrc_n++] = (a); \
    if ((b)) __btrc_raw[__btrc_n++] = (b); \
    if ((c)) __btrc_raw[__btrc_n++] = (c); \
    for (int __btrc_i = 1; __btrc_i < __btrc_n; __btrc_i++) { \
        void* __btrc_key = __btrc_raw[__btrc_i]; \
        int __btrc_j = __btrc_i - 1; \
        while (__btrc_j >= 0 \
                && (uintptr_t)__btrc_raw[__btrc_j] > (uintptr_t)__btrc_key) { \
            __btrc_raw[__btrc_j + 1] = __btrc_raw[__btrc_j]; \
            __btrc_j--; \
        } \
        __btrc_raw[__btrc_j + 1] = __btrc_key; \
    } \
    int __btrc_cnt = 0; \
    for (int __btrc_i = 0; __btrc_i < __btrc_n; __btrc_i++) { \
        if (__btrc_cnt == 0 || __btrc_raw[__btrc_i] != (out)[__btrc_cnt - 1]) { \
            (out)[__btrc_cnt] = __btrc_raw[__btrc_i]; \
            __btrc_arc_obj_lock((out)[__btrc_cnt]); \
            __btrc_cnt++; \
        } \
    } \
    (count_out) = __btrc_cnt; \
} while (0)
#define __btrc_arc_unlock_objs(objs, count) do { \
    for (int __btrc_i = (count) - 1; __btrc_i >= 0; __btrc_i--) \
        __btrc_arc_obj_unlock((objs)[__btrc_i]); \
} while (0)
#endif
/* btrc-runtime-helper:end __btrc_arc_lock_state */
/* btrc-runtime-helper:begin __btrc_arc_shutdown_state */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static __BTRC_ARC_AT(int) __btrc_arc_shutdown = 0;
#endif
/* btrc-runtime-helper:end __btrc_arc_shutdown_state */
/* btrc-runtime-helper:begin __btrc_arc_active_drains_state */
/* Per-stripe drain counts live in __btrc_arc_shared.stripes[i].drains. */
/* btrc-runtime-helper:end __btrc_arc_active_drains_state */
/* btrc-runtime-helper:begin __btrc_arc_snapshot_state */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static __BTRC_ARC_AT(int) __btrc_arc_snapshotting = 0;
#endif
/* btrc-runtime-helper:end __btrc_arc_snapshot_state */
/* btrc-runtime-helper:begin __btrc_arc_mutation_lock */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
#define __btrc_arc_mutator_enter(stripe) ((void)(stripe))
#define __btrc_arc_mutator_leave(stripe) ((void)(stripe))
#elif defined(BTRC_SINGLE_THREADED)
#define __btrc_arc_mutator_enter(stripe) do { \
    (void)(stripe); \
    if (__btrc_tls.arc_topology_depth <= 0 && __btrc_arc_shutdown) { \
        fprintf(stderr, "btrc: ARC operation after shutdown\n"); \
        exit(1); \
    } \
} while (0)
#define __btrc_arc_mutator_leave(stripe) ((void)(stripe))
#else
static inline void __btrc_arc_mutator_enter(size_t stripe) {
    if (__btrc_tls.arc_topology_depth > 0) return;
    for (unsigned int spins = 0u;;) {
        if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_relaxed)) {
            fprintf(stderr, "btrc: ARC operation after shutdown\n");
            exit(1);
        }
        atomic_fetch_add_explicit(
            &__btrc_arc_shared.stripes[stripe].active, 1, memory_order_seq_cst);
        if (!atomic_load_explicit(
                &__btrc_arc_snapshotting, memory_order_seq_cst))
            return;
        atomic_fetch_sub_explicit(
            &__btrc_arc_shared.stripes[stripe].active, 1, memory_order_release);
        while (atomic_load_explicit(
                &__btrc_arc_snapshotting, memory_order_acquire))
            __btrc_arc_lock_backoff(&spins);
    }
}

static inline void __btrc_arc_mutator_leave(size_t stripe) {
    if (__btrc_tls.arc_topology_depth > 0) return;
    atomic_fetch_sub_explicit(
        &__btrc_arc_shared.stripes[stripe].active, 1, memory_order_release);
}
#endif
/* btrc-runtime-helper:end __btrc_arc_mutation_lock */
/* btrc-runtime-helper:begin __btrc_arc_topology_state */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static __BTRC_ARC_AT(int) __btrc_arc_topology_active = 0;
static __BTRC_ARC_AT(int) __btrc_arc_topology_flush_pending = 0;
#endif
/* btrc-runtime-helper:end __btrc_arc_topology_state */
/* btrc-runtime-helper:begin __btrc_arc_topology_depth_state */
/* __btrc_tls.arc_topology_depth and __btrc_tls.arc_draining live in the thread-local record __btrc_tls. */
/* btrc-runtime-helper:end __btrc_arc_topology_depth_state */
/* btrc-runtime-helper:begin __btrc_arc_topology_begin */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void* __btrc_arc_topology_begin(void) {
    __btrc_tls.arc_topology_depth++;
    return (void*)&__btrc_tls;
}
#else
static void* __btrc_arc_topology_begin(void) {
#ifdef BTRC_SINGLE_THREADED
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    if (__btrc_tls.arc_topology_depth == INT_MAX) {
        fprintf(stderr, "btrc: ARC topology scope overflow\n");
        exit(1);
    }
    __btrc_tls.arc_topology_depth++;
    return (void*)&__btrc_arc_topology_active;
#else
    if (__btrc_tls.arc_topology_depth > 0) {
        if (__btrc_tls.arc_topology_depth == INT_MAX) {
            fprintf(stderr, "btrc: ARC topology scope overflow\n");
            exit(1);
        }
        __btrc_tls.arc_topology_depth++;
        return (void*)&__btrc_arc_topology_active;
    }
    size_t stripe = __btrc_arc_my_stripe();
    for (unsigned int spins = 0u;;) {
        if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {
            fprintf(stderr, "btrc: ARC operation after shutdown\n");
            exit(1);
        }
        while (atomic_load_explicit(
                    &__btrc_arc_snapshot_pending, memory_order_acquire)
                || atomic_load_explicit(
                    &__btrc_arc_snapshotting, memory_order_acquire)
                || (atomic_load_explicit(
                    &__btrc_arc_topology_flush_pending, memory_order_acquire)
                    && !__btrc_tls.arc_draining)) {
            if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {
                fprintf(stderr, "btrc: ARC operation after shutdown\n");
                exit(1);
            }
            __btrc_arc_lock_backoff(&spins);
        }
        atomic_fetch_add_explicit(
            &__btrc_arc_shared.stripes[stripe].topo_entering, 1, memory_order_seq_cst);
        if (!atomic_load_explicit(
                &__btrc_arc_snapshotting, memory_order_seq_cst)
                && !atomic_load_explicit(
                    &__btrc_arc_snapshot_pending, memory_order_seq_cst)
                && (!atomic_load_explicit(
                    &__btrc_arc_topology_flush_pending, memory_order_seq_cst)
                    || __btrc_tls.arc_draining)) {
            atomic_fetch_add_explicit(
                &__btrc_arc_shared.stripes[stripe].topology, 1, memory_order_seq_cst);
            atomic_fetch_sub_explicit(
                &__btrc_arc_shared.stripes[stripe].topo_entering, 1, memory_order_release);
            __btrc_tls.arc_topology_depth = 1;
            return (void*)&__btrc_arc_topology_active;
        }
        atomic_fetch_sub_explicit(
            &__btrc_arc_shared.stripes[stripe].topo_entering, 1, memory_order_release);
    }
#endif
}
#endif
/* btrc-runtime-helper:end __btrc_arc_topology_begin */
/* btrc-runtime-helper:begin __btrc_arc_topology_leave */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline int __btrc_arc_topology_leave(void* token) {
    if (!token) return 0;
    __btrc_tls.arc_topology_depth--;
    if (__btrc_tls.arc_topology_depth > 0) return 0;
    return __btrc_tls.arc_deferred_head != NULL ? 2 : 0;
}
#else
static int __btrc_arc_topology_leave(void* token) {
    if (!token) return 0;
    if (token != (void*)&__btrc_arc_topology_active
            || __btrc_tls.arc_topology_depth <= 0) {
        fprintf(stderr, "btrc: invalid ARC topology scope\n");
        exit(1);
    }
    __btrc_tls.arc_topology_depth--;
    if (__btrc_tls.arc_topology_depth > 0) return 0;
    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
#ifdef BTRC_SINGLE_THREADED
    if (__btrc_arc_topology_flush_pending) return 1;
    return __btrc_tls.arc_deferred_head != NULL ? 2 : 0;
#else
    size_t stripe = __btrc_arc_my_stripe();
    if (atomic_fetch_sub_explicit(
            &__btrc_arc_shared.stripes[stripe].topology, 1, memory_order_seq_cst) <= 0) {
        fprintf(stderr, "btrc: invalid ARC topology scope\n");
        exit(1);
    }
    if (atomic_load_explicit(
            &__btrc_arc_topology_flush_pending, memory_order_seq_cst))
        return !__btrc_arc_any_topology_active() ? 1 : 0;
    return __btrc_tls.arc_deferred_head != NULL ? 2 : 0;
#endif
}
#endif
/* btrc-runtime-helper:end __btrc_arc_topology_leave */
/* btrc-runtime-helper:begin __btrc_arc_topology_cleanup */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_arc_topology_cleanup(void* token) {
    (void)__btrc_arc_topology_leave(token);
    __btrc_arc_drain_pending_abandons();
    __btrc_arc_drain_deferred(0);
}
#else
static void __btrc_arc_topology_cleanup(void* token) {
    int should_flush = __btrc_arc_topology_leave(token);
    __btrc_arc_drain_pending_abandons();
    if (should_flush == 1)
        (void)__btrc_flush_cycles();
    __btrc_arc_drain_deferred(0);
}
#endif
/* btrc-runtime-helper:end __btrc_arc_topology_cleanup */
/* btrc-runtime-helper:begin __btrc_arc_topology_complete */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_arc_topology_complete(
        void* volatile* token_ref) {
    if (!token_ref || !*token_ref) return;
    void* token = *token_ref;
    *token_ref = NULL;
    (void)__btrc_arc_topology_leave(token);
    __btrc_arc_drain_pending_abandons();
    __btrc_arc_drain_deferred(0);
}
#else
static void __btrc_arc_topology_complete(
        void* volatile* token_ref) {
    if (!token_ref || !*token_ref) return;
    void* token = *token_ref;
    *token_ref = NULL;
    int should_flush = __btrc_arc_topology_leave(token);
    __btrc_arc_drain_pending_abandons();
    if (should_flush == 1)
        (void)__btrc_flush_cycles();
    __btrc_arc_drain_deferred(0);
}
#endif
/* btrc-runtime-helper:end __btrc_arc_topology_complete */
/* btrc-runtime-helper:begin __btrc_arc_deferred_state */
/* Per-thread intrusive FIFO for terminal ARC work. */
/* __btrc_tls.arc_deferred_head and __btrc_tls.arc_deferred_tail live in the thread-local record __btrc_tls. */

#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline _Noreturn void __btrc_arc_raise_unlocked(
        const __btrc_arc_type* type, const char* message) {
    (void)type;
    fprintf(stderr, "Unhandled exception: %s\n", message);
    exit(1);
}

static inline void __btrc_arc_enqueue_locked(void* object) {
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    header->state = __BTRC_ARC_QUEUED;
    if (__btrc_tls.arc_deferred_tail) {
        __btrc_arc_header_of(__btrc_tls.arc_deferred_tail)->deferred_next = object;
    } else {
        __btrc_tls.arc_deferred_head = object;
    }
    __btrc_tls.arc_deferred_tail = object;
}
#else
static _Noreturn void __btrc_arc_raise_unlocked(
        const __btrc_arc_type* type, const char* message) {
    (void)type;
    fprintf(stderr, "Unhandled exception: %s\n", message);
    exit(1);
}

static void __btrc_arc_enqueue_locked(void* object) {
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE
            || __BTRC_AL(&header->rc, memory_order_acquire) != 0
            || __BTRC_AL(&header->edge_rc, memory_order_acquire) != 0
            || header->incoming != NULL || header->deferred_next != NULL) {
        fprintf(stderr, "btrc: invalid ARC enqueue\n");
        exit(1);
    }
    __BTRC_AS(&header->live_witness, NULL, memory_order_relaxed);
    __BTRC_AS(&header->state, __BTRC_ARC_QUEUED, memory_order_release);
    if (__btrc_tls.arc_deferred_tail) {
        __btrc_arc_header_of(__btrc_tls.arc_deferred_tail)->deferred_next = object;
    } else {
        __btrc_tls.arc_deferred_head = object;
    }
    __btrc_tls.arc_deferred_tail = object;
}
#endif
/* btrc-runtime-helper:end __btrc_arc_deferred_state */
/* btrc-runtime-helper:begin __btrc_arc_snapshot_gate_state */
/* Publish snapshot intent before waiting for topology owners. */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static __BTRC_ARC_AT(int) __btrc_arc_snapshot_pending = 0;
#endif
/* btrc-runtime-helper:end __btrc_arc_snapshot_gate_state */
/* btrc-runtime-helper:begin __btrc_arc_exclusive_snapshot */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static void __btrc_arc_exclusive_snapshot_begin(void) {
#ifdef BTRC_SINGLE_THREADED
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    if (__btrc_tls.arc_topology_depth != 0) {
        fprintf(stderr, "btrc: ARC snapshot inside topology mutation\n");
        exit(1);
    }
    __btrc_arc_snapshotting = 1;
#else
    for (unsigned int spins = 0u;;) {
        __btrc_arc_lock_raw();
        if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {
            __btrc_arc_unlock_raw();
            fprintf(stderr, "btrc: ARC operation after shutdown\n");
            exit(1);
        }
        if (__btrc_tls.arc_topology_depth != 0) {
            __btrc_arc_unlock_raw();
            fprintf(stderr, "btrc: ARC snapshot inside topology mutation\n");
            exit(1);
        }
        if (!atomic_load_explicit(
                    &__btrc_arc_snapshot_pending, memory_order_acquire)
                && !atomic_load_explicit(
                    &__btrc_arc_snapshotting, memory_order_acquire)) {
            atomic_store_explicit(
                &__btrc_arc_snapshot_pending, 1, memory_order_seq_cst);
            __btrc_arc_unlock_raw();
            break;
        }
        __btrc_arc_unlock_raw();
        while (atomic_load_explicit(
                    &__btrc_arc_snapshot_pending, memory_order_acquire)
                || atomic_load_explicit(
                    &__btrc_arc_snapshotting, memory_order_acquire))
            __btrc_arc_lock_backoff(&spins);
    }
    for (unsigned int spins = 0u;;) {
        if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {
            fprintf(stderr, "btrc: ARC operation after shutdown\n");
            exit(1);
        }
        if (!__btrc_arc_any_topology_active()) {
            __btrc_arc_lock_raw();
            if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {
                __btrc_arc_unlock_raw();
                fprintf(stderr, "btrc: ARC operation after shutdown\n");
                exit(1);
            }
            if (!__btrc_arc_any_topology_active()) {
                atomic_store_explicit(
                    &__btrc_arc_snapshotting, 1, memory_order_seq_cst);
                atomic_store_explicit(
                    &__btrc_arc_snapshot_pending, 0, memory_order_release);
                __btrc_arc_unlock_raw();
                __btrc_arc_drain_all_mutators();
                return;
            }
            __btrc_arc_unlock_raw();
        }
        __btrc_arc_lock_backoff(&spins);
    }
#endif
}

static void __btrc_arc_exclusive_snapshot_end(void) {
#ifdef BTRC_SINGLE_THREADED
    if (!__btrc_arc_snapshotting) {
        fprintf(stderr, "btrc: invalid ARC snapshot completion\n");
        exit(1);
    }
    __btrc_arc_snapshotting = 0;
#else
    __btrc_arc_lock_raw();
    if (!atomic_load_explicit(
            &__btrc_arc_snapshotting, memory_order_acquire)) {
        __btrc_arc_unlock_raw();
        fprintf(stderr, "btrc: invalid ARC snapshot completion\n");
        exit(1);
    }
    atomic_store_explicit(
        &__btrc_arc_snapshotting, 0, memory_order_release);
    __btrc_arc_unlock_raw();
#endif
}
#endif
/* btrc-runtime-helper:end __btrc_arc_exclusive_snapshot */
/* btrc-runtime-helper:begin __btrc_arc_reverse_state */
/* Scratch state for exact reverse-root classification. */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static void** __btrc_reverse_queue = NULL;
static int __btrc_reverse_queue_cap = 0;
static void** __btrc_reverse_keys = NULL;
static unsigned int* __btrc_reverse_marks = NULL;
static int __btrc_reverse_key_cap = 0;
static __BTRC_ARC_AT(int) __btrc_reverse_count = 0;
static unsigned int __btrc_reverse_epoch = 0;
#endif
/* btrc-runtime-helper:end __btrc_arc_reverse_state */
/* btrc-runtime-helper:begin __btrc_arc_register_incoming */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static void __btrc_arc_register_incoming(
        void* object, void* owner) {
    if (!owner) {
        fprintf(stderr, "btrc: managed edge requires an owner\n");
        exit(1);
    }
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (!header->type || !header->type->visit) return;
    __btrc_arc_incoming* incoming;
    __btrc_tls_record* tls = &__btrc_tls;
    if (tls->arc_incoming_free) {
        incoming = (__btrc_arc_incoming*)tls->arc_incoming_free;
        tls->arc_incoming_free = incoming->next;
        tls->arc_incoming_free_count--;
    } else {
        incoming = (__btrc_arc_incoming*)
            __btrc_safe_realloc(NULL, sizeof(__btrc_arc_incoming));
    }
    incoming->owner = owner;
    incoming->next = header->incoming;
    header->incoming = incoming;
    if (owner != object) {
        void* cur_witness = __BTRC_AL(
            &header->live_witness, memory_order_relaxed);
        if (!cur_witness || cur_witness == object)
            __BTRC_AS(
                &header->live_witness, owner, memory_order_release);
    }
}
#endif
/* btrc-runtime-helper:end __btrc_arc_register_incoming */
/* btrc-runtime-helper:begin __btrc_arc_unregister_incoming */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static void __btrc_arc_unregister_incoming(
        void* object, void* owner) {
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (!owner) {
        void* prev_w = __BTRC_AL(&header->live_witness, memory_order_relaxed);
        __BTRC_AS(&header->live_witness, NULL, memory_order_release);
        __BTRC_AS(&header->live_epoch, 0ULL, memory_order_relaxed);
        if (prev_w && prev_w != object
                && (__BTRC_AL(&header->witness_root, memory_order_acquire) & 2u)) {
#ifdef BTRC_SINGLE_THREADED
            header->witness_root &= (unsigned char)~2u;
#else
            atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~2u, memory_order_relaxed);
#endif
            __btrc_arc_bump_epoch();
        }
        return;
    }
    if (!header->type || !header->type->visit) return;
    __btrc_arc_incoming** link = &header->incoming;
    while (*link && (*link)->owner != owner) link = &(*link)->next;
    if (!*link) {
        fprintf(stderr, "btrc: missing managed incoming edge\n");
        exit(1);
    }
    __btrc_arc_incoming* removed = *link;
    *link = removed->next;
    __btrc_tls_record* tls = &__btrc_tls;
    if (tls->arc_incoming_free_count < 256) {
        removed->next = (__btrc_arc_incoming*)tls->arc_incoming_free;
        tls->arc_incoming_free = removed;
        tls->arc_incoming_free_count++;
    } else {
        free(removed);
    }
    void* witness = __BTRC_AL(&header->live_witness, memory_order_relaxed);
    if (witness == object || witness == owner) {
        __BTRC_AS(&header->live_epoch, 0ULL, memory_order_relaxed);
        if (witness == owner
                && (__BTRC_AL(&header->witness_root, memory_order_acquire) & 2u)) {
#ifdef BTRC_SINGLE_THREADED
            header->witness_root &= (unsigned char)~2u;
#else
            atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~2u, memory_order_relaxed);
#endif
            __btrc_arc_bump_epoch();
        }
        void* replacement = NULL;
        for (__btrc_arc_incoming* edge = header->incoming;
                edge; edge = edge->next) {
            if (edge->owner != object) {
                replacement = edge->owner;
                break;
            }
        }
        __BTRC_AS(&header->live_witness, replacement, memory_order_release);
    }
}
#endif
/* btrc-runtime-helper:end __btrc_arc_unregister_incoming */
/* btrc-runtime-helper:begin __btrc_arc_incoming_teardown_pending */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static int __btrc_arc_incoming_teardown_pending(
        void* object) {
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (!header->incoming) return 0;
    for (__btrc_arc_incoming* edge = header->incoming;
            edge; edge = edge->next) {
        void* owner = edge->owner;
        if (!owner || owner == object) return 0;
        __btrc_arc_validate_unlocked(owner);
        if (__BTRC_AL(
                &__btrc_arc_header_of(owner)->state, memory_order_acquire)
                != __BTRC_ARC_DESTROYING)
            return 0;
    }
    return 1;
}
#endif
/* btrc-runtime-helper:end __btrc_arc_incoming_teardown_pending */
/* btrc-runtime-helper:begin __btrc_arc_reverse_proves_live */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static int __btrc_reverse_next_capacity(
        int capacity, const char* message) {
    if (capacity < 0 || capacity > INT_MAX / 2) {
        fprintf(stderr, "btrc: %s\n", message);
        exit(1);
    }
    return capacity ? capacity * 2 : 256;
}
static size_t __btrc_reverse_capacity_bytes(
        int capacity, size_t element_size, const char* message) {
    if (capacity < 0 || (element_size != 0
            && (size_t)capacity > SIZE_MAX / element_size)) {
        fprintf(stderr, "btrc: %s\n", message);
        exit(1);
    }
    return (size_t)capacity * element_size;
}
static void __btrc_reverse_reserve_queue(int needed) {
    if (needed < 0 || __btrc_reverse_queue_cap < 0) {
        fprintf(stderr, "btrc: reverse ARC queue overflow\n");
        exit(1);
    }
    if (needed <= __btrc_reverse_queue_cap) return;
    int cap = __btrc_reverse_queue_cap;
    while (cap < needed)
        cap = __btrc_reverse_next_capacity(
            cap, "reverse ARC queue overflow");
    size_t bytes = __btrc_reverse_capacity_bytes(
        cap, sizeof(void*), "reverse ARC queue size overflow");
    __btrc_reverse_queue = (void**)__btrc_safe_realloc(
        __btrc_reverse_queue, bytes);
    __btrc_reverse_queue_cap = cap;
}
static void __btrc_reverse_grow_keys(int count) {
    int cap = __btrc_reverse_next_capacity(
        __btrc_reverse_key_cap, "reverse ARC hash overflow");
    size_t key_bytes = __btrc_reverse_capacity_bytes(
        cap, sizeof(void*), "reverse ARC hash size overflow");
    size_t mark_bytes = __btrc_reverse_capacity_bytes(
        cap, sizeof(unsigned int), "reverse ARC hash size overflow");
    void** keys = (void**)__btrc_safe_calloc(1, key_bytes);
    unsigned int* marks = (unsigned int*)__btrc_safe_calloc(1, mark_bytes);
    for (int i = 0; i < count; i++) {
        void* object = __btrc_reverse_queue[i];
        size_t slot = __btrc_ptr_hash(object) & ((size_t)cap - 1);
        while (marks[slot] == __btrc_reverse_epoch)
            slot = (slot + 1) & ((size_t)cap - 1);
        marks[slot] = __btrc_reverse_epoch;
        keys[slot] = object;
    }
    free(__btrc_reverse_keys);
    free(__btrc_reverse_marks);
    __btrc_reverse_keys = keys;
    __btrc_reverse_marks = marks;
    __btrc_reverse_key_cap = cap;
}
static int __btrc_reverse_add(void* object, int* count_ref) {
    if (!object) return 0;
    int count = *count_ref;
    if (count < 0 || count == INT_MAX) {
        fprintf(stderr, "btrc: reverse ARC count overflow\n");
        exit(1);
    }
    if (__btrc_reverse_key_cap == 0
            || count >= __btrc_reverse_key_cap / 2)
        __btrc_reverse_grow_keys(count);
    size_t slot = __btrc_ptr_hash(object)
        & ((size_t)__btrc_reverse_key_cap - 1);
    while (__btrc_reverse_marks[slot] == __btrc_reverse_epoch) {
        if (__btrc_reverse_keys[slot] == object) return 0;
        slot = (slot + 1) & ((size_t)__btrc_reverse_key_cap - 1);
    }
    __btrc_reverse_reserve_queue(count + 1);
    __btrc_reverse_marks[slot] = __btrc_reverse_epoch;
    __btrc_reverse_keys[slot] = object;
    __btrc_reverse_queue[count++] = object;
    *count_ref = count;
    __BTRC_AS(&__btrc_reverse_count, count, memory_order_relaxed);
    return 1;
}
static int __btrc_arc_reverse_proves_live(void* object) {
    int count = 0;
    __BTRC_AS(&__btrc_reverse_count, 0, memory_order_relaxed);
    __btrc_reverse_epoch++;
    if (__btrc_reverse_epoch == 0) {
        if (__btrc_reverse_marks) {
            size_t bytes = __btrc_reverse_capacity_bytes(
                __btrc_reverse_key_cap, sizeof(unsigned int),
                "reverse ARC hash size overflow");
            memset(__btrc_reverse_marks, 0, bytes);
        }
        __btrc_reverse_epoch = 1;
    }
    void* preferred = object;
    while (preferred && __btrc_reverse_add(preferred, &count)) {
        __btrc_arc_validate(preferred);
        __btrc_arc_header* header = __btrc_arc_header_of(preferred);
        if (__BTRC_AL(&header->rc, memory_order_acquire)
                > __BTRC_AL(&header->edge_rc, memory_order_acquire))
            return 1;
        void* witness = __BTRC_AL(&header->live_witness, memory_order_acquire);
        if (witness == preferred) break;
        preferred = witness;
    }
    for (int head = 0; head < count; head++) {
        void* current = __btrc_reverse_queue[head];
        __btrc_arc_validate(current);
        __btrc_arc_header* header = __btrc_arc_header_of(current);
        if (__BTRC_AL(&header->rc, memory_order_acquire)
                > __BTRC_AL(&header->edge_rc, memory_order_acquire))
            return 1;
        for (__btrc_arc_incoming* edge = header->incoming;
                edge; edge = edge->next)
            __btrc_reverse_add(edge->owner, &count);
    }
    return 0;
}
#endif
/* btrc-runtime-helper:end __btrc_arc_reverse_proves_live */
/* btrc-runtime-helper:begin __btrc_arc_retain_checked */
/* The retain behind both forms. On a destroying object the plain form does not
 * return; the try form (`recoverable`) unlocks and returns 1, and
 * __btrc_arc_try_retain raises. */
static inline int __btrc_arc_retain_checked(void* object, int recoverable) {
    if (!object) return 0;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    if (header->state != __BTRC_ARC_LIVE) {
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            header->type, "cannot retain destroying managed object");
    }
    header->rc++;
    return 0;
#elif defined(BTRC_SINGLE_THREADED)
    __btrc_arc_validate(object);
    if (header->state != __BTRC_ARC_LIVE) {
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            header->type, "cannot retain destroying managed object");
    }
    if (header->rc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
    header->rc++;
    if (header->live_witness == object) header->live_witness = NULL;
    return 0;
#else
    const __btrc_arc_type* fast_type = header->type;
    if (fast_type
            && (!fast_type->visit
                || (!atomic_load_explicit(&__btrc_arc_snapshotting, memory_order_acquire)
                    && atomic_load_explicit(&header->live_witness, memory_order_relaxed) != object))) {
        int cur = atomic_load_explicit(&header->rc, memory_order_relaxed);
        if (cur > 0 && cur < INT_MAX
                && atomic_load_explicit(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE
                && atomic_compare_exchange_strong_explicit(
                    &header->rc, &cur, cur + 1,
                    memory_order_acq_rel, memory_order_relaxed)) {
            return 0;
        }
    }
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_obj_lock(object);
    __btrc_arc_validate(object);
    const __btrc_arc_type* type = header->type;
    if (atomic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
        __btrc_arc_obj_unlock(object);
        __btrc_arc_mutator_leave(stripe);
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            type, "cannot retain destroying managed object");
    }
    int prev = atomic_fetch_add_explicit(&header->rc, 1, memory_order_relaxed);
    if (prev == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
    void* witness = atomic_load_explicit(&header->live_witness, memory_order_relaxed);
    if (witness == object) {
        atomic_compare_exchange_strong_explicit(
            &header->live_witness, &witness, NULL,
            memory_order_relaxed, memory_order_relaxed);
    }
    __btrc_arc_validate(object);
    __btrc_arc_obj_unlock(object);
    __btrc_arc_mutator_leave(stripe);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_retain_checked */
/* btrc-runtime-helper:begin __btrc_arc_retain */
static inline int __btrc_arc_retain(void* object) {
    return __btrc_arc_retain_checked(object, 0);
}
/* btrc-runtime-helper:end __btrc_arc_retain */
/* btrc-runtime-helper:begin __btrc_arc_retain_edge_checked */
/* The edge retain behind both forms: see __btrc_arc_retain_checked. */
static inline int __btrc_arc_retain_edge_checked(
        void* object, void* owner, int recoverable) {
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (header->state != __BTRC_ARC_LIVE
            || (owner && __btrc_arc_header_of(owner)->state != __BTRC_ARC_LIVE)) {
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            header->type, "cannot retain destroying managed object");
    }
    header->rc++;
    return 0;
#elif defined(BTRC_SINGLE_THREADED)
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    __btrc_arc_validate(object);
    if (owner) __btrc_arc_validate(owner);
    const __btrc_arc_type* error_type = header->type;
    int owner_bad = owner && __btrc_arc_header_of(owner)->state != __BTRC_ARC_LIVE;
    if (header->state != __BTRC_ARC_LIVE || owner_bad) {
        if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
    }
    if (!owner) {
        fprintf(stderr, "btrc: managed edge requires an owner\n");
        exit(1);
    }
    if (header->rc == INT_MAX || header->edge_rc == INT_MAX) {
        fprintf(stderr, "btrc: reference count overflow\n");
        exit(1);
    }
    header->rc++;
    header->edge_rc++;
    if (!header->type || header->type->visit)
        __btrc_arc_register_incoming(object, owner);
    __btrc_arc_validate(object);
    return 0;
#else
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (header->type && !header->type->visit) {
        __btrc_arc_validate_unlocked(object);
        if (owner) __btrc_arc_validate_unlocked(owner);
        const __btrc_arc_type* error_type = header->type;
        int obj_state = atomic_load_explicit(&header->state, memory_order_acquire);
        int owner_bad = owner && atomic_load_explicit(
            &__btrc_arc_header_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;
        if (obj_state != __BTRC_ARC_LIVE || owner_bad) {
            if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;
            __btrc_arc_mutator_leave(stripe);
            if (recoverable) return 1;
            __btrc_arc_raise_unlocked(
                error_type, "cannot retain destroying managed object");
        }
        if (!owner) {
            fprintf(stderr, "btrc: managed edge requires an owner\n");
            exit(1);
        }
        int prev_rc = atomic_fetch_add_explicit(&header->rc, 1, memory_order_relaxed);
        if (prev_rc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
        int prev_erc = atomic_fetch_add_explicit(&header->edge_rc, 1, memory_order_release);
        if (prev_erc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
        __btrc_arc_mutator_leave(stripe);
        return 0;
    }
    void* locks[3];
    int lock_count = 0;
    __btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);
    __btrc_arc_validate(object);
    if (owner) __btrc_arc_validate(owner);
    const __btrc_arc_type* error_type = header->type;
    int obj_state = atomic_load_explicit(&header->state, memory_order_acquire);
    int owner_bad = owner && atomic_load_explicit(
        &__btrc_arc_header_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;
    if (obj_state != __BTRC_ARC_LIVE || owner_bad) {
        if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_mutator_leave(stripe);
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
    }
    int prev_rc = atomic_fetch_add_explicit(&header->rc, 1, memory_order_relaxed);
    if (prev_rc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
    int prev_erc = atomic_fetch_add_explicit(&header->edge_rc, 1, memory_order_release);
    if (prev_erc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
    __btrc_arc_register_incoming(object, owner);
    __btrc_arc_validate(object);
    __btrc_arc_unlock_objs(locks, lock_count);
    __btrc_arc_mutator_leave(stripe);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_retain_edge_checked */
/* btrc-runtime-helper:begin __btrc_arc_retain_edge */
static inline int __btrc_arc_retain_edge(
        void* object, void* owner) {
    return __btrc_arc_retain_edge_checked(object, owner, 0);
}
/* btrc-runtime-helper:end __btrc_arc_retain_edge */
/* btrc-runtime-helper:begin __btrc_arc_adopt_edge_checked */
/* The edge adoption behind both forms: see __btrc_arc_retain_checked. */
static inline int __btrc_arc_adopt_edge_checked(
        void* object, void* owner, int recoverable) {
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    if (recoverable) {
        if (__btrc_arc_header_of(object)->state != __BTRC_ARC_LIVE
                || (owner && __btrc_arc_header_of(owner)->state != __BTRC_ARC_LIVE))
            return 1;
    }
    (void)owner;
    return 0;
#elif defined(BTRC_SINGLE_THREADED)
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    __btrc_arc_validate(object);
    if (owner) __btrc_arc_validate(owner);
    const __btrc_arc_type* error_type = header->type;
    int owner_bad = owner && __btrc_arc_header_of(owner)->state != __BTRC_ARC_LIVE;
    if (header->state != __BTRC_ARC_LIVE || owner_bad) {
        if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
    }
    if (!owner) {
        fprintf(stderr, "btrc: managed edge requires an owner\n");
        exit(1);
    }
    if (header->edge_rc < 0 || header->edge_rc == INT_MAX || header->edge_rc >= header->rc) {
        fprintf(stderr, "btrc: invalid owned-edge adoption\n");
        exit(1);
    }
    if (!header->type || header->type->visit)
        __btrc_arc_register_incoming(object, owner);
    header->edge_rc++;
    if (header->edge_rc == header->rc && (header->witness_root & 1u)) {
        header->witness_root &= (unsigned char)~1u;
        __btrc_arc_bump_epoch();
    }
    __btrc_arc_validate(object);
    return 0;
#else
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (header->type && !header->type->visit) {
        int lock_owner = owner && owner != object
            && (!__btrc_arc_header_of(owner)->type
                || __btrc_arc_header_of(owner)->type->visit != NULL);
        if (lock_owner) __btrc_arc_obj_lock(owner);
        __btrc_arc_validate_unlocked(object);
        if (owner) {
            if (lock_owner) __btrc_arc_validate(owner);
            else __btrc_arc_validate_unlocked(owner);
        }
        const __btrc_arc_type* error_type = header->type;
        int obj_state = atomic_load_explicit(&header->state, memory_order_acquire);
        int owner_bad = owner && atomic_load_explicit(
            &__btrc_arc_header_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;
        if (obj_state != __BTRC_ARC_LIVE || owner_bad) {
            if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;
            if (lock_owner) __btrc_arc_obj_unlock(owner);
            __btrc_arc_mutator_leave(stripe);
            if (recoverable) return 1;
            __btrc_arc_raise_unlocked(
                error_type, "cannot retain destroying managed object");
        }
        if (!owner) {
            if (lock_owner) __btrc_arc_obj_unlock(owner);
            fprintf(stderr, "btrc: managed edge requires an owner\n");
            exit(1);
        }
        int prev_erc = atomic_fetch_add_explicit(&header->edge_rc, 1, memory_order_seq_cst);
        if (prev_erc < 0 || prev_erc == INT_MAX) {
            fprintf(stderr, "btrc: invalid owned-edge adoption\n");
            exit(1);
        }
        if ((atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)
                && prev_erc + 1 >= atomic_load_explicit(&header->rc, memory_order_acquire)) {
            atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        __btrc_arc_validate_unlocked(object);
        if (lock_owner) __btrc_arc_obj_unlock(owner);
        __btrc_arc_mutator_leave(stripe);
        return 0;
    }
    void* locks[3];
    int lock_count = 0;
    __btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);
    __btrc_arc_validate(object);
    if (owner) __btrc_arc_validate(owner);
    const __btrc_arc_type* error_type = header->type;
    int obj_state = atomic_load_explicit(&header->state, memory_order_acquire);
    int owner_bad = owner && atomic_load_explicit(
        &__btrc_arc_header_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;
    if (obj_state != __BTRC_ARC_LIVE || owner_bad) {
        if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_mutator_leave(stripe);
        if (recoverable) return 1;
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
    }
    int cur_erc = atomic_load_explicit(&header->edge_rc, memory_order_relaxed);
    int cur_rc = atomic_load_explicit(&header->rc, memory_order_acquire);
    if (cur_erc == INT_MAX || cur_erc >= cur_rc) {
        fprintf(stderr, "btrc: invalid owned-edge adoption\n");
        exit(1);
    }
    __btrc_arc_register_incoming(object, owner);
    atomic_fetch_add_explicit(&header->edge_rc, 1, memory_order_seq_cst);
    if (cur_erc + 1 == cur_rc
            && (atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)) {
        atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
        __btrc_arc_bump_epoch();
    }
    __btrc_arc_validate(object);
    __btrc_arc_unlock_objs(locks, lock_count);
    __btrc_arc_mutator_leave(stripe);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_adopt_edge_checked */
/* btrc-runtime-helper:begin __btrc_arc_adopt_edge */
static inline int __btrc_arc_adopt_edge(
        void* object, void* owner) {
    return __btrc_arc_adopt_edge_checked(object, owner, 0);
}
/* btrc-runtime-helper:end __btrc_arc_adopt_edge */
/* btrc-runtime-helper:begin __btrc_arc_unlink_edge */
static inline int __btrc_arc_unlink_edge(
        void* object, void* owner) {
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)owner;
    return 0;
#elif defined(BTRC_SINGLE_THREADED)
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    __btrc_arc_validate(object);
    if (owner) __btrc_arc_validate(owner);
    int owner_state = owner ? __btrc_arc_header_of(owner)->state : __BTRC_ARC_LIVE;
    if (header->state != __BTRC_ARC_LIVE
            || (owner && owner_state != __BTRC_ARC_LIVE
                && owner_state != __BTRC_ARC_DESTROYING)) {
        const __btrc_arc_type* type = header->type;
        if (owner && owner_state != __BTRC_ARC_LIVE
                && owner_state != __BTRC_ARC_DESTROYING)
            type = __btrc_arc_header_of(owner)->type;
        __btrc_arc_raise_unlocked(
            type, "cannot retain destroying managed object");
    }
    if (!header->type || header->type->visit)
        __btrc_arc_unregister_incoming(object, owner);
    return 0;
#else
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (header->type && !header->type->visit) {
        int lock_owner = owner && owner != object
            && (!__btrc_arc_header_of(owner)->type
                || __btrc_arc_header_of(owner)->type->visit != NULL);
        if (lock_owner) __btrc_arc_obj_lock(owner);
        __btrc_arc_validate_unlocked(object);
        if (owner) {
            if (lock_owner) __btrc_arc_validate(owner);
            else __btrc_arc_validate_unlocked(owner);
        }
        int obj_state = atomic_load_explicit(&header->state, memory_order_acquire);
        int owner_state = owner
            ? atomic_load_explicit(&__btrc_arc_header_of(owner)->state, memory_order_acquire)
            : __BTRC_ARC_LIVE;
        if (obj_state != __BTRC_ARC_LIVE
                || (owner && owner_state != __BTRC_ARC_LIVE
                    && owner_state != __BTRC_ARC_DESTROYING)) {
            const __btrc_arc_type* type = header->type;
            if (owner && owner_state != __BTRC_ARC_LIVE
                    && owner_state != __BTRC_ARC_DESTROYING)
                type = __btrc_arc_header_of(owner)->type;
            if (lock_owner) __btrc_arc_obj_unlock(owner);
            __btrc_arc_mutator_leave(stripe);
            __btrc_arc_raise_unlocked(
                type, "cannot retain destroying managed object");
        }
        if (lock_owner) __btrc_arc_obj_unlock(owner);
        __btrc_arc_mutator_leave(stripe);
        return 0;
    }
    void* locks[3];
    int lock_count = 0;
    __btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);
    __btrc_arc_validate(object);
    if (owner) __btrc_arc_validate(owner);
    int obj_state = atomic_load_explicit(&header->state, memory_order_acquire);
    int owner_state = owner
        ? atomic_load_explicit(&__btrc_arc_header_of(owner)->state, memory_order_acquire)
        : __BTRC_ARC_LIVE;
    if (obj_state != __BTRC_ARC_LIVE
            || (owner && owner_state != __BTRC_ARC_LIVE
                && owner_state != __BTRC_ARC_DESTROYING)) {
        const __btrc_arc_type* type = header->type;
        if (owner && owner_state != __BTRC_ARC_LIVE
                && owner_state != __BTRC_ARC_DESTROYING)
            type = __btrc_arc_header_of(owner)->type;
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_mutator_leave(stripe);
        __btrc_arc_raise_unlocked(
            type, "cannot retain destroying managed object");
    }
    __btrc_arc_unregister_incoming(object, owner);
    __btrc_arc_unlock_objs(locks, lock_count);
    __btrc_arc_mutator_leave(stripe);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_unlink_edge */
/* btrc-runtime-helper:begin __btrc_forget_suspect */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static void __btrc_forget_suspect(void* obj) {
    if (!obj || __btrc_suspect_key_cap == 0) return;
    size_t mask = (size_t)__btrc_suspect_key_cap - 1;
    size_t hole = __btrc_ptr_hash(obj) & mask;
    while (__btrc_suspect_keys[hole]
            && __btrc_suspect_keys[hole] != obj)
        hole = (hole + 1) & mask;
    if (!__btrc_suspect_keys[hole]) return;
    int index = __btrc_suspect_slots[hole];
    __btrc_suspect_keys[hole] = NULL;
    size_t scan = (hole + 1) & mask;
    while (__btrc_suspect_keys[scan]) {
        void* displaced = __btrc_suspect_keys[scan];
        int displaced_index = __btrc_suspect_slots[scan];
        __btrc_suspect_keys[scan] = NULL;
        size_t target = __btrc_ptr_hash(displaced) & mask;
        while (__btrc_suspect_keys[target])
            target = (target + 1) & mask;
        __btrc_suspect_keys[target] = displaced;
        __btrc_suspect_slots[target] = displaced_index;
        scan = (scan + 1) & mask;
    }
    if (index < 0 || index >= __btrc_suspect_count
            || __btrc_suspects[index] != obj) {
        fprintf(stderr, "btrc: cycle suspect buffer out of sync\n");
        exit(1);
    }
    int last = --__btrc_suspect_count;
    __BTRC_AS(
        &__btrc_arc_header_of(obj)->in_suspects, 0, memory_order_release);
    __BTRC_AS(
        &__btrc_suspect_count_atomic, __btrc_suspect_count, memory_order_release);
    if (index == last) return;
    void* moved = __btrc_suspects[last];
    __btrc_suspects[index] = moved;
    __btrc_visit_table[index] = __btrc_visit_table[last];
    __btrc_destroy_table[index] = __btrc_destroy_table[last];
    size_t moved_slot = __btrc_ptr_hash(moved) & mask;
    while (__btrc_suspect_keys[moved_slot] != moved) {
        if (!__btrc_suspect_keys[moved_slot]) {
            fprintf(stderr, "btrc: cycle suspect hash lost a suspect\n");
            exit(1);
        }
        moved_slot = (moved_slot + 1) & mask;
    }
    __btrc_suspect_slots[moved_slot] = index;
}
#endif
/* btrc-runtime-helper:end __btrc_forget_suspect */
/* btrc-runtime-helper:begin __btrc_arc_release_impl */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
#ifdef BTRC_SINGLE_THREADED
#define __btrc_arc_lock_raw_trylock() (1)
#define __btrc_arc_obj_trylock(object) ((void)(object), 1)
#else
static inline int __btrc_arc_lock_raw_trylock(void) {
    if (atomic_load_explicit(&__btrc_arc_lock_word, memory_order_relaxed))
        return 0;
    return !atomic_exchange_explicit(
        &__btrc_arc_lock_word, 1, memory_order_acquire);
}

static inline int __btrc_arc_obj_trylock(void* object) {
    _Atomic unsigned short* pl = &__btrc_arc_header_of(object)->pin_lock;
    if (atomic_load_explicit(pl, memory_order_relaxed) & __BTRC_ARC_OBJ_LOCK_BIT)
        return 0;
    return !(atomic_fetch_or_explicit(pl, __BTRC_ARC_OBJ_LOCK_BIT, memory_order_acquire)
        & __BTRC_ARC_OBJ_LOCK_BIT);
}
#endif

static void __btrc_arc_maybe_suspect_pinned(
        void* object, const __btrc_arc_type* type, size_t stripe) {
#ifdef BTRC_SINGLE_THREADED
    (void)stripe;
    __btrc_arc_header* root_hdr = __btrc_arc_header_of(object);
    unsigned long long epoch = __btrc_arc_cur_epoch();
    if (root_hdr->live_epoch == epoch) {
        __btrc_reverse_count = 2;
        return;
    }
    if (root_hdr->state != __BTRC_ARC_LIVE || root_hdr->rc == 0
            || root_hdr->rc > root_hdr->edge_rc
            || __btrc_arc_incoming_teardown_pending(object))
        return;
    int proved_live = 0;
    int hops = 1;
    void* first_hop = NULL;
    void* path[64];
    int path_len = 0;
    void* tortoise = object;
    int power = 1;
    int lam = 0;
    void* cur = object;
    while (hops < 2048) {
        __btrc_arc_header* cur_hdr = __btrc_arc_header_of(cur);
        void* next = cur_hdr->live_witness;
        if (!next || next == cur) {
            void* repaired = NULL;
            for (__btrc_arc_incoming* edge = cur_hdr->incoming;
                    edge; edge = edge->next) {
                if (edge->owner && edge->owner != cur) {
                    repaired = edge->owner;
                    break;
                }
            }
            if (repaired) {
                cur_hdr->live_witness = repaired;
                next = repaired;
            }
        }
        if (!next || next == cur || next == tortoise || next == object) break;
        if (hops == 1) {
            first_hop = next;
        } else {
            cur_hdr->witness_root |= (unsigned char)2u;
            if (path_len < 64) path[path_len++] = cur;
        }
        cur = next;
        hops++;
        __btrc_arc_header* next_hdr = __btrc_arc_header_of(next);
        if (next_hdr->rc > next_hdr->edge_rc && next_hdr->state == __BTRC_ARC_LIVE) {
            if (hops >= 3) next_hdr->witness_root |= (unsigned char)1u;
            proved_live = 1;
            break;
        }
        if (next_hdr->live_epoch == epoch) {
            next_hdr->witness_root |= (unsigned char)2u;
            proved_live = 1;
            break;
        }
        lam++;
        if (lam == power) {
            tortoise = next;
            power <<= 1;
            lam = 0;
        }
    }
    if (proved_live) {
        if (hops >= 3 && first_hop != NULL) {
            for (int pi = 0; pi < path_len; pi++)
                __btrc_arc_header_of(path[pi])->live_epoch = epoch;
            root_hdr->witness_root |= (unsigned char)2u;
            root_hdr->live_epoch = epoch;
        }
        __btrc_reverse_count = hops;
        return;
    }
    if (__btrc_tls.arc_topology_depth == 0) {
        if (!__btrc_arc_reverse_proves_live(object)) {
            __btrc_suspect_locked(object, type->visit, type->destroy);
            if (__btrc_tls.arc_draining == 1)
                __btrc_tls.arc_draining = 2;
        }
        return;
    }
    __btrc_suspect_locked(object, type->visit, type->destroy);
    __btrc_arc_topology_flush_pending = 1;
#else
    __btrc_arc_header* root_hdr = __btrc_arc_header_of(object);
    unsigned long long epoch = __btrc_arc_cur_epoch();
    if (atomic_load_explicit(&root_hdr->live_epoch, memory_order_relaxed) == epoch) {
        if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)
            atomic_store_explicit(&__btrc_reverse_count, 2, memory_order_relaxed);
        atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_order_release);
        return;
    }
    int proved_live = 0;
    int contended = 0;
    int hops = 1;
    void* first_hop = NULL;
    void* path[64];
    int path_len = 0;
    void* tortoise = object;
    int power = 1;
    int lam = 0;
    __btrc_arc_obj_lock(object);
    int root_state = atomic_load_explicit(&root_hdr->state, memory_order_acquire);
    int root_rc = atomic_load_explicit(&root_hdr->rc, memory_order_acquire);
    int root_erc = atomic_load_explicit(&root_hdr->edge_rc, memory_order_acquire);
    if (root_state != __BTRC_ARC_LIVE || root_rc == 0 || root_rc > root_erc
            || __btrc_arc_incoming_teardown_pending(object)) {
        __btrc_arc_obj_unlock(object);
        atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_order_release);
        return;
    }
    void* cur = object;
    while (hops < 2048) {
        __btrc_arc_header* cur_hdr = __btrc_arc_header_of(cur);
        void* next = atomic_load_explicit(
            &cur_hdr->live_witness, memory_order_acquire);
        if (!next || next == cur) {
            void* repaired = NULL;
            for (__btrc_arc_incoming* edge = cur_hdr->incoming;
                    edge; edge = edge->next) {
                if (edge->owner && edge->owner != cur) {
                    repaired = edge->owner;
                    break;
                }
            }
            if (repaired) {
                atomic_store_explicit(&cur_hdr->live_witness, repaired, memory_order_release);
                next = repaired;
            }
        }
        if (!next || next == cur || next == tortoise || next == object) break;
        if (hops == 1) {
            first_hop = next;
        } else {
            if (!(atomic_load_explicit(&cur_hdr->witness_root, memory_order_relaxed) & 2u)) {
                atomic_fetch_or_explicit(&cur_hdr->witness_root, (unsigned char)2u, memory_order_release);
            }
            if (path_len < 64
                    && atomic_load_explicit(&cur_hdr->state, memory_order_acquire) == __BTRC_ARC_LIVE
                    && (atomic_load_explicit(&cur_hdr->pin_lock, memory_order_relaxed) & __BTRC_ARC_PIN_MASK)
                        < (__BTRC_ARC_PIN_MASK - 1u)) {
                atomic_fetch_add_explicit(&cur_hdr->pin_lock, 1u, memory_order_relaxed);
                path[path_len++] = cur;
            }
        }
        int locked = __btrc_arc_obj_trylock(next);
        if (!locked) {
            for (int retry = 0; retry < 8 && !locked; retry++) {
                __btrc_arc_lock_relax();
                locked = __btrc_arc_obj_trylock(next);
            }
        }
        if (!locked) {
            contended = 1;
            break;
        }
        __btrc_arc_obj_unlock(cur);
        cur = next;
        hops++;
        __btrc_arc_header* next_hdr = __btrc_arc_header_of(next);
        if (atomic_load_explicit(&next_hdr->rc, memory_order_seq_cst)
                > atomic_load_explicit(&next_hdr->edge_rc, memory_order_seq_cst)
                && atomic_load_explicit(&next_hdr->state, memory_order_acquire) == __BTRC_ARC_LIVE) {
            if (hops >= 3) {
                if (!(atomic_load_explicit(&next_hdr->witness_root, memory_order_relaxed) & 1u)) {
                    atomic_fetch_or_explicit(&next_hdr->witness_root, (unsigned char)1u, memory_order_seq_cst);
                    if (atomic_load_explicit(&next_hdr->state, memory_order_seq_cst) != __BTRC_ARC_LIVE
                            || atomic_load_explicit(&next_hdr->rc, memory_order_seq_cst)
                                <= atomic_load_explicit(&next_hdr->edge_rc, memory_order_seq_cst)) {
                        contended = 1;
                        break;
                    }
                }
            }
            proved_live = 1;
            break;
        }
        if (atomic_load_explicit(&next_hdr->live_epoch, memory_order_relaxed) == epoch) {
            if (!(atomic_load_explicit(&next_hdr->witness_root, memory_order_relaxed) & 2u)) {
                atomic_fetch_or_explicit(&next_hdr->witness_root, (unsigned char)2u, memory_order_release);
            }
            if (atomic_load_explicit(&next_hdr->live_epoch, memory_order_acquire) == epoch
                    && __btrc_arc_cur_epoch() == epoch) {
                proved_live = 1;
                break;
            }
        }
        lam++;
        if (lam == power) {
            tortoise = next;
            power <<= 1;
            lam = 0;
        }
    }
    __btrc_arc_obj_unlock(cur);
    if (proved_live) {
        if (hops >= 3 && first_hop != NULL && __btrc_arc_cur_epoch() == epoch) {
            for (int pi = 0; pi < path_len; pi++) {
                void* hop = path[pi];
                __btrc_arc_header* hh = __btrc_arc_header_of(hop);
                __btrc_arc_obj_lock(hop);
                if (__btrc_arc_cur_epoch() == epoch
                        && atomic_load_explicit(&hh->state, memory_order_acquire) == __BTRC_ARC_LIVE
                        && (atomic_load_explicit(&hh->witness_root, memory_order_relaxed) & 2u)) {
                    atomic_store_explicit(&hh->live_epoch, epoch, memory_order_release);
                }
                __btrc_arc_obj_unlock(hop);
            }
            __btrc_arc_obj_lock(object);
            if (!(atomic_load_explicit(&root_hdr->witness_root, memory_order_relaxed) & 2u)) {
                atomic_fetch_or_explicit(&root_hdr->witness_root, (unsigned char)2u, memory_order_release);
            }
            if (atomic_load_explicit(&root_hdr->live_witness, memory_order_acquire) == first_hop
                    && __btrc_arc_cur_epoch() == epoch) {
                atomic_store_explicit(&root_hdr->live_epoch, epoch, memory_order_release);
            }
            __btrc_arc_obj_unlock(object);
        }
        for (int pi = 0; pi < path_len; pi++) {
            atomic_fetch_sub_explicit(
                &__btrc_arc_header_of(path[pi])->pin_lock, 1u, memory_order_release);
        }
        if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)
            atomic_store_explicit(&__btrc_reverse_count, hops, memory_order_relaxed);
        atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_order_release);
        return;
    }
    for (int pi = 0; pi < path_len; pi++) {
        atomic_fetch_sub_explicit(
            &__btrc_arc_header_of(path[pi])->pin_lock, 1u, memory_order_release);
    }
    if (!contended && __btrc_tls.arc_topology_depth == 0) {
        __btrc_arc_mutator_leave(stripe);
        int froze = 0;
        if (__btrc_arc_lock_raw_trylock()) {
            if (!atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)
                    && !atomic_load_explicit(&__btrc_arc_snapshotting, memory_order_acquire)
                    && !atomic_load_explicit(&__btrc_arc_snapshot_pending, memory_order_acquire)) {
                atomic_store_explicit(&__btrc_arc_snapshotting, 1, memory_order_seq_cst);
                if (!__btrc_arc_any_topology_active()) {
                    __btrc_arc_unlock_raw();
                    __btrc_arc_drain_all_mutators();
                    froze = 1;
                } else {
                    atomic_store_explicit(&__btrc_arc_snapshotting, 0, memory_order_release);
                    __btrc_arc_unlock_raw();
                }
            } else {
                __btrc_arc_unlock_raw();
            }
        }
        if (froze) {
            int st = atomic_load_explicit(&root_hdr->state, memory_order_acquire);
            int r = atomic_load_explicit(&root_hdr->rc, memory_order_acquire);
            int e = atomic_load_explicit(&root_hdr->edge_rc, memory_order_acquire);
            if (st == __BTRC_ARC_LIVE && r > 0 && r == e
                    && !__btrc_arc_incoming_teardown_pending(object)
                    && !__btrc_arc_reverse_proves_live(object)) {
                __btrc_suspect_locked(object, type->visit, type->destroy);
                if (__btrc_tls.arc_draining == 1)
                    __btrc_tls.arc_draining = 2;
            }
            atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_order_release);
            __btrc_arc_lock_raw();
            atomic_store_explicit(&__btrc_arc_snapshotting, 0, memory_order_release);
            __btrc_arc_unlock_raw();
            __btrc_arc_mutator_enter(stripe);
            return;
        }
        __btrc_arc_mutator_enter(stripe);
    }
    __btrc_arc_obj_lock(object);
    int st = atomic_load_explicit(&root_hdr->state, memory_order_acquire);
    int r = atomic_load_explicit(&root_hdr->rc, memory_order_acquire);
    int e = atomic_load_explicit(&root_hdr->edge_rc, memory_order_acquire);
    if (st == __BTRC_ARC_LIVE && r > 0 && r == e
            && !__btrc_arc_incoming_teardown_pending(object)) {
        __btrc_arc_suspect_lock();
        __btrc_suspect_locked(object, type->visit, type->destroy);
        __btrc_arc_suspect_unlock();
        if (__btrc_tls.arc_topology_depth > 0) {
            atomic_store_explicit(
                &__btrc_arc_topology_flush_pending, 1, memory_order_release);
        }
    }
    __btrc_arc_obj_unlock(object);
    atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_order_release);
#endif
}

static inline void __btrc_arc_release_leaf_obj(void* object, int edge) {
    if (!object) return;
    __btrc_arc_validate_unlocked(object);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
#ifdef BTRC_SINGLE_THREADED
    if (header->state != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    if (edge) {
        if (header->edge_rc <= 0) {
            fprintf(stderr, "btrc: reference count underflow\n");
            exit(1);
        }
        header->edge_rc--;
    }
    if (header->rc <= 0) {
        fprintf(stderr, "btrc: reference count underflow\n");
        exit(1);
    }
    int new_rc = --header->rc;
    if (new_rc == 0) {
        if (header->witness_root) {
            header->witness_root = 0;
            __btrc_arc_bump_epoch();
        }
        if (header->edge_rc != 0 || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (header->in_suspects) __btrc_forget_suspect(object);
        __btrc_arc_enqueue_locked(object);
    } else if ((header->witness_root & 1u) && new_rc <= header->edge_rc) {
        header->witness_root &= (unsigned char)~1u;
        __btrc_arc_bump_epoch();
    }
#else
    if (atomic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    if (edge) {
        int prev_erc = atomic_fetch_sub_explicit(
            &header->edge_rc, 1, memory_order_acq_rel);
        if (prev_erc <= 0) {
            fprintf(stderr, "btrc: reference count underflow\n");
            exit(1);
        }
    }
    /* Pinned across the decrement: once it lands another thread may drop the
     * last reference, and the destroyer waits for pins to clear before it frees,
     * so the witness check after the decrement reads live memory. */
    atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_acq_rel);
    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_seq_cst);
    if (prev_rc <= 0) {
        fprintf(stderr, "btrc: reference count underflow\n");
        exit(1);
    }
    if (prev_rc == 1) {
        if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst)) {
            atomic_store_explicit(&header->witness_root, 0, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        if (atomic_load_explicit(&header->edge_rc, memory_order_acquire) != 0
                || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (atomic_load_explicit(&header->in_suspects, memory_order_acquire)) {
            __btrc_arc_suspect_lock();
            __btrc_forget_suspect(object);
            __btrc_arc_suspect_unlock();
        }
        __btrc_arc_enqueue_locked(object);
    } else if ((atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)
            && prev_rc - 1 <= atomic_load_explicit(&header->edge_rc, memory_order_acquire)) {
        atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
        __btrc_arc_bump_epoch();
    }
    atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release);
#endif
}

static inline int __btrc_arc_release_locked_obj(
        void* object, const __btrc_arc_type* fallback,
        int edge, const __btrc_arc_type** out_suspect_type) {
    *out_suspect_type = NULL;
    if (!object) return 0;
    __btrc_arc_validate(object);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    const __btrc_arc_type* type = __btrc_arc_type_of(object, fallback);
    if (!type || !type->destroy) { fprintf(stderr, "btrc: untyped managed release\n"); exit(1); }
#ifdef BTRC_SINGLE_THREADED
    if (header->state != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    if (edge) {
        if (header->edge_rc <= 0) { fprintf(stderr, "btrc: reference count underflow\n"); exit(1); }
        header->edge_rc--;
    }
    if (header->rc <= 0) { fprintf(stderr, "btrc: reference count underflow\n"); exit(1); }
    int new_rc = --header->rc;
    int cur_erc = header->edge_rc;
    if (new_rc == 0) {
        if (header->witness_root) {
            header->witness_root = 0;
            __btrc_arc_bump_epoch();
        }
        if (cur_erc != 0 || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (header->in_suspects) __btrc_forget_suspect(object);
        __btrc_arc_enqueue_locked(object);
        return 0;
    }
    __btrc_arc_validate(object);
    if (new_rc == cur_erc) {
        if (header->witness_root & 1u) {
            header->witness_root &= (unsigned char)~1u;
            __btrc_arc_bump_epoch();
        }
        if (type->visit) {
            void* w = header->live_witness;
            if (w && w != object) {
                __btrc_arc_header* wh = __btrc_arc_header_of(w);
                if (wh->rc > wh->edge_rc && wh->state == __BTRC_ARC_LIVE) {
                    __btrc_reverse_count = 2;
                    return 0;
                }
            }
            unsigned long long epoch = __btrc_arc_cur_epoch();
            if (header->live_epoch == epoch) {
                __btrc_reverse_count = 2;
                return 0;
            }
            if (w && w != object && __btrc_arc_header_of(w)->live_epoch == epoch) {
                __btrc_reverse_count = 2;
                return 0;
            }
            if (!__btrc_arc_incoming_teardown_pending(object))
                *out_suspect_type = type;
        }
    }
    return 0;
#else
    if (atomic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    int cur_erc = atomic_load_explicit(&header->edge_rc, memory_order_relaxed);
    if (edge) {
        int prev_erc = atomic_fetch_sub_explicit(
            &header->edge_rc, 1, memory_order_acq_rel);
        if (prev_erc <= 0) { fprintf(stderr, "btrc: reference count underflow\n"); exit(1); }
        cur_erc = prev_erc - 1;
    }
    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_seq_cst);
    if (prev_rc <= 0) { fprintf(stderr, "btrc: reference count underflow\n"); exit(1); }
    int new_rc = prev_rc - 1;
    if (new_rc == 0) {
        if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst)) {
            atomic_store_explicit(&header->witness_root, 0, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        if (cur_erc != 0 || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (atomic_load_explicit(&header->in_suspects, memory_order_acquire)) {
            __btrc_arc_suspect_lock();
            __btrc_forget_suspect(object);
            __btrc_arc_suspect_unlock();
        }
        __btrc_arc_enqueue_locked(object);
        return 0;
    }
    __btrc_arc_validate(object);
    if (new_rc == cur_erc) {
        if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u) {
            atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        if (type->visit) {
            void* w = atomic_load_explicit(&header->live_witness, memory_order_relaxed);
            if (w && w != object) {
                __btrc_arc_header* wh = __btrc_arc_header_of(w);
                int w_rc = atomic_load_explicit(&wh->rc, memory_order_seq_cst);
                int w_erc = atomic_load_explicit(&wh->edge_rc, memory_order_seq_cst);
                if (w_rc > w_erc
                        && (w_erc == 0 || (wh->type && wh->type->visit != NULL))
                        && atomic_load_explicit(&wh->state, memory_order_acquire) == __BTRC_ARC_LIVE) {
                    if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)
                        atomic_store_explicit(&__btrc_reverse_count, 2, memory_order_relaxed);
                    return 0;
                }
            }
            unsigned long long epoch = __btrc_arc_cur_epoch();
            if (atomic_load_explicit(&header->live_epoch, memory_order_relaxed) == epoch) {
                if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)
                    atomic_store_explicit(&__btrc_reverse_count, 2, memory_order_relaxed);
                return 0;
            }
            if (w && w != object) {
                __btrc_arc_header* wh = __btrc_arc_header_of(w);
                if (atomic_load_explicit(&wh->live_epoch, memory_order_acquire) == epoch
                        && __btrc_arc_cur_epoch() == epoch) {
                    if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)
                        atomic_store_explicit(&__btrc_reverse_count, 2, memory_order_relaxed);
                    return 0;
                }
            }
            if (!__btrc_arc_incoming_teardown_pending(object)) {
                atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_acq_rel);
                *out_suspect_type = type;
            }
        }
    }
    return 0;
#endif
}
#endif
/* btrc-runtime-helper:end __btrc_arc_release_impl */
/* btrc-runtime-helper:begin __btrc_arc_replace_edge_checked */
/* The edge replacement behind both forms. Publishing a replacement is a
 * retain, so the try form may refuse it: `recoverable` unlocks and returns -1
 * with the slot unchanged, and __btrc_arc_try_replace_edge raises. Clearing
 * the slot (a NULL replacement) is a release and is never recoverable. */
static inline int __btrc_arc_replace_edge_checked(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access,
        void* replacement, void* owner,
        const __btrc_arc_type* fallback, int adopt, int recoverable) {
    if (!slot_storage || !access || !owner) {
        fprintf(stderr, "btrc: managed edge replacement requires a slot and owner\n");
        exit(1);
    }
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)fallback;
    void* object = access(slot_storage, NULL, NULL, 0);
    if (recoverable && replacement) {
        if (__btrc_arc_header_of(owner)->state != __BTRC_ARC_LIVE
                || __btrc_arc_header_of(replacement)->state != __BTRC_ARC_LIVE)
            return -1;
    }
    if (object == replacement) {
        if (replacement && adopt) {
            __btrc_arc_header* h = __btrc_arc_header_of(replacement);
            if (--h->rc == 0) {
                __btrc_arc_enqueue_locked(replacement);
                __btrc_arc_drain_deferred(0);
            }
        }
        return 0;
    }
    (void)access(slot_storage, object, replacement, 1);
    if (replacement && !adopt) {
        __btrc_arc_header_of(replacement)->rc++;
    }
    if (object) {
        __btrc_arc_header* h = __btrc_arc_header_of(object);
        if (--h->rc == 0) {
            __btrc_arc_enqueue_locked(object);
            __btrc_arc_drain_deferred(0);
        }
    }
    return 0;
#elif defined(BTRC_SINGLE_THREADED)
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    void* object = access(slot_storage, NULL, NULL, 0);
    __btrc_arc_header* owner_header = __btrc_arc_header_of(owner);
    __btrc_arc_validate(owner);
    const __btrc_arc_type* error_type = owner_header->type;
    int owner_state = owner_header->state;
    int invalid_publication = replacement && owner_state != __BTRC_ARC_LIVE;
    if (replacement) {
        __btrc_arc_validate(replacement);
        if (__btrc_arc_header_of(replacement)->state != __BTRC_ARC_LIVE) {
            invalid_publication = 1;
            error_type = __btrc_arc_header_of(replacement)->type;
        }
    }
    if (invalid_publication) {
        if (recoverable) return -1;
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
        return -1;
    }
    if (!replacement && owner_state != __BTRC_ARC_LIVE
            && owner_state != __BTRC_ARC_DESTROYING) {
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
        return -1;
    }
    const __btrc_arc_type* suspect_type = NULL;
    void* suspect_obj = NULL;
    if (object == replacement) {
        if (replacement && adopt) {
            if (!__btrc_arc_header_of(replacement)->type
                    || __btrc_arc_header_of(replacement)->type->visit != NULL) {
                __btrc_arc_release_locked_obj(replacement, fallback, 0, &suspect_type);
                if (suspect_type) suspect_obj = replacement;
            } else {
                __btrc_arc_release_leaf_obj(replacement, 0);
            }
        }
        if (suspect_obj)
            __btrc_arc_maybe_suspect_pinned(suspect_obj, suspect_type, 0);
        if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    if (access(slot_storage, object, replacement, 1) != object) {
        fprintf(stderr, "btrc: managed edge changed during transaction\n");
        exit(1);
    }
    if (object) {
        __btrc_arc_validate(object);
        __btrc_arc_unregister_incoming(object, owner);
    }
    if (replacement) {
        __btrc_arc_header* next = __btrc_arc_header_of(replacement);
        int replacement_cyclic = !next->type || next->type->visit != NULL;
        if (adopt) {
            if (next->edge_rc < 0 || next->edge_rc == INT_MAX || next->edge_rc >= next->rc) {
                fprintf(stderr, "btrc: invalid owned-edge adoption\n");
                exit(1);
            }
            if (replacement_cyclic) __btrc_arc_register_incoming(replacement, owner);
            next->edge_rc++;
            if (next->edge_rc == next->rc && (next->witness_root & 1u)) {
                next->witness_root &= (unsigned char)~1u;
                __btrc_arc_bump_epoch();
            }
        } else {
            if (next->rc == INT_MAX || next->edge_rc == INT_MAX) {
                fprintf(stderr, "btrc: reference count overflow\n");
                exit(1);
            }
            next->rc++;
            next->edge_rc++;
            if (replacement_cyclic) __btrc_arc_register_incoming(replacement, owner);
        }
        __btrc_arc_validate(replacement);
    }
    if (object) {
        if (!__btrc_arc_header_of(object)->type
                || __btrc_arc_header_of(object)->type->visit != NULL) {
            __btrc_arc_release_locked_obj(object, fallback, 1, &suspect_type);
            if (suspect_type) suspect_obj = object;
        } else {
            __btrc_arc_release_leaf_obj(object, 1);
        }
    }
    if (suspect_obj)
        __btrc_arc_maybe_suspect_pinned(suspect_obj, suspect_type, 0);
    if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#else
    __btrc_tls_record* tls = &__btrc_tls;
    size_t stripe = __btrc_arc_stripe_for(tls);
    __btrc_arc_mutator_enter(stripe);
    size_t slot_s = __btrc_arc_slot_stripe((const void*)slot_storage);
    __btrc_arc_slot_lock(slot_s);
    void* object = access(slot_storage, NULL, NULL, 0);
    void* locks[3];
    int lock_count = 0;
    int owner_locked = !__btrc_arc_header_of(owner)->type
        || __btrc_arc_header_of(owner)->type->visit != NULL;
    int object_locked = object
        && (!__btrc_arc_header_of(object)->type
            || __btrc_arc_header_of(object)->type->visit != NULL);
    int replacement_locked = replacement
        && (!__btrc_arc_header_of(replacement)->type
            || __btrc_arc_header_of(replacement)->type->visit != NULL);
    __btrc_arc_lock_objs(
        owner_locked ? owner : NULL,
        object_locked ? object : NULL,
        replacement_locked ? replacement : NULL,
        locks, lock_count);
    if (owner_locked) __btrc_arc_validate(owner);
    else __btrc_arc_validate_unlocked(owner);
    __btrc_arc_header* owner_header = __btrc_arc_header_of(owner);
    const __btrc_arc_type* error_type = owner_header->type;
    int owner_state = atomic_load_explicit(&owner_header->state, memory_order_acquire);
    int invalid_publication = replacement && owner_state != __BTRC_ARC_LIVE;
    if (replacement) {
        if (replacement_locked) __btrc_arc_validate(replacement);
        else __btrc_arc_validate_unlocked(replacement);
        if (atomic_load_explicit(
                &__btrc_arc_header_of(replacement)->state, memory_order_acquire)
                != __BTRC_ARC_LIVE) {
            invalid_publication = 1;
            error_type = __btrc_arc_header_of(replacement)->type;
        }
    }
    if (invalid_publication) {
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        if (recoverable) return -1;
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
        return -1;
    }
    if (!replacement && owner_state != __BTRC_ARC_LIVE
            && owner_state != __BTRC_ARC_DESTROYING) {
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        __btrc_arc_raise_unlocked(
            error_type, "cannot retain destroying managed object");
        return -1;
    }
    const __btrc_arc_type* suspect_type = NULL;
    void* suspect_obj = NULL;
    if (object == replacement) {
        if (replacement && adopt) {
            if (replacement_locked) {
                __btrc_arc_release_locked_obj(replacement, fallback, 0, &suspect_type);
                if (suspect_type) suspect_obj = replacement;
            } else {
                __btrc_arc_release_leaf_obj(replacement, 0);
            }
        }
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        if (suspect_obj)
            __btrc_arc_maybe_suspect_pinned(suspect_obj, suspect_type, stripe);
        __btrc_arc_mutator_leave(stripe);
        if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    if (access(slot_storage, object, replacement, 1) != object) {
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: managed edge changed during transaction\n");
        exit(1);
    }
    if (object) {
        if (object_locked) __btrc_arc_validate(object);
        else __btrc_arc_validate_unlocked(object);
        __btrc_arc_unregister_incoming(object, owner);
    }
    if (replacement) {
        __btrc_arc_header* next = __btrc_arc_header_of(replacement);
        if (adopt) {
            if (replacement_locked) {
                int cur_erc = atomic_load_explicit(&next->edge_rc, memory_order_relaxed);
                int cur_rc = atomic_load_explicit(&next->rc, memory_order_acquire);
                if (cur_erc == INT_MAX || cur_erc >= cur_rc) {
                    fprintf(stderr, "btrc: invalid owned-edge adoption\n");
                    exit(1);
                }
                __btrc_arc_register_incoming(replacement, owner);
                atomic_fetch_add_explicit(&next->edge_rc, 1, memory_order_seq_cst);
                if (cur_erc + 1 == cur_rc
                        && (atomic_load_explicit(&next->witness_root, memory_order_seq_cst) & 1u)) {
                    atomic_fetch_and_explicit(&next->witness_root, (unsigned char)~1u, memory_order_relaxed);
                    __btrc_arc_bump_epoch();
                }
            } else {
                int prev_erc = atomic_fetch_add_explicit(
                    &next->edge_rc, 1, memory_order_seq_cst);
                if (prev_erc < 0 || prev_erc == INT_MAX) {
                    fprintf(stderr, "btrc: invalid owned-edge adoption\n");
                    exit(1);
                }
                if ((atomic_load_explicit(&next->witness_root, memory_order_seq_cst) & 1u)
                        && prev_erc + 1 >= atomic_load_explicit(&next->rc, memory_order_acquire)) {
                    atomic_fetch_and_explicit(&next->witness_root, (unsigned char)~1u, memory_order_relaxed);
                    __btrc_arc_bump_epoch();
                }
            }
        } else {
            int prev_rc = atomic_fetch_add_explicit(&next->rc, 1, memory_order_relaxed);
            if (prev_rc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
            int prev_erc = atomic_fetch_add_explicit(&next->edge_rc, 1, memory_order_release);
            if (prev_erc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\n"); exit(1); }
            __btrc_arc_register_incoming(replacement, owner);
        }
        if (replacement_locked) __btrc_arc_validate(replacement);
        else __btrc_arc_validate_unlocked(replacement);
    }
    if (object) {
        if (object_locked) {
            __btrc_arc_release_locked_obj(object, fallback, 1, &suspect_type);
            if (suspect_type) suspect_obj = object;
        } else {
            __btrc_arc_release_leaf_obj(object, 1);
        }
    }
    __btrc_arc_unlock_objs(locks, lock_count);
    __btrc_arc_slot_unlock(slot_s);
    if (suspect_obj)
        __btrc_arc_maybe_suspect_pinned(suspect_obj, suspect_type, stripe);
    __btrc_arc_mutator_leave(stripe);
    if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_replace_edge_checked */
/* btrc-runtime-helper:begin __btrc_arc_replace_edge */
static inline int __btrc_arc_replace_edge(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access,
        void* replacement, void* owner,
        const __btrc_arc_type* fallback, int adopt) {
    return __btrc_arc_replace_edge_checked(
        slot_storage, access, replacement, owner, fallback, adopt, 0);
}
/* btrc-runtime-helper:end __btrc_arc_replace_edge */
/* btrc-runtime-helper:begin __btrc_arc_try_retain */
/* The try forms raise where the plain forms are fatal. Lowering calls one only
 * in the body of a destructor hook or a generated destroy function, and always
 * places a guard after it. Each returns non-zero when it raised. */
static inline int __btrc_arc_try_retain(void* object) {
    if (!__btrc_arc_retain_checked(object, 1)) return 0;
    __btrc_error_raise("cannot retain destroying managed object");
    return 1;
}
/* btrc-runtime-helper:end __btrc_arc_try_retain */
/* btrc-runtime-helper:begin __btrc_arc_try_retain_edge */
static inline int __btrc_arc_try_retain_edge(
        void* object, void* owner) {
    if (!__btrc_arc_retain_edge_checked(object, owner, 1)) return 0;
    __btrc_error_raise("cannot retain destroying managed object");
    return 1;
}
/* btrc-runtime-helper:end __btrc_arc_try_retain_edge */
/* btrc-runtime-helper:begin __btrc_arc_try_adopt_edge */
static inline int __btrc_arc_try_adopt_edge(
        void* object, void* owner) {
    if (!__btrc_arc_adopt_edge_checked(object, owner, 1)) return 0;
    __btrc_error_raise("cannot retain destroying managed object");
    return 1;
}
/* btrc-runtime-helper:end __btrc_arc_try_adopt_edge */
/* btrc-runtime-helper:begin __btrc_arc_try_replace_edge */
/* For a replacement that is not NULL. With NULL the call is a release and
 * lowering uses __btrc_arc_replace_edge. */
static inline int __btrc_arc_try_replace_edge(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access,
        void* replacement, void* owner,
        const __btrc_arc_type* fallback, int adopt) {
    int status = __btrc_arc_replace_edge_checked(
        slot_storage, access, replacement, owner, fallback, adopt,
        replacement != NULL);
    if (status == 0) return 0;
    __btrc_error_raise("cannot retain destroying managed object");
    return status;
}
/* btrc-runtime-helper:end __btrc_arc_try_replace_edge */
/* btrc-runtime-helper:begin __btrc_arc_release */
static inline int __btrc_arc_release(
        void* object, const __btrc_arc_type* type) {
    if (!object) return 0;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)type;
    if (--header->rc == 0) {
        __btrc_arc_enqueue_locked(object);
        __btrc_arc_drain_deferred(0);
    }
    return 0;
#else
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    if (!runtime_type || !runtime_type->destroy) {
        fprintf(stderr, "btrc: untyped managed release\n");
        exit(1);
    }
#ifdef BTRC_SINGLE_THREADED
    if (header->rc > header->edge_rc + 1 && header->state == __BTRC_ARC_LIVE) {
        header->rc--;
        return 0;
    }
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    if (!runtime_type->visit) {
        __btrc_arc_release_leaf_obj(object, 0);
        if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    const __btrc_arc_type* suspect_type = NULL;
    __btrc_arc_release_locked_obj(object, type, 0, &suspect_type);
    if (suspect_type)
        __btrc_arc_maybe_suspect_pinned(object, suspect_type, 0);
    if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#else
    if (!runtime_type->visit
            || !atomic_load_explicit(&__btrc_arc_snapshotting, memory_order_acquire)) {
        int cur = atomic_load_explicit(&header->rc, memory_order_relaxed);
        int erc = atomic_load_explicit(&header->edge_rc, memory_order_relaxed);
        /* Pinned across the decrement: once it lands another thread may drop
         * the last reference, and the destroyer waits for pins to clear before
         * it frees, so the edge and witness reads after the decrement read
         * live memory. */
        int pinned = cur > erc + 1
                && atomic_load_explicit(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE;
        if (pinned)
            atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_acq_rel);
        if (pinned
                && atomic_compare_exchange_strong_explicit(
                    &header->rc, &cur, cur - 1,
                    memory_order_seq_cst, memory_order_relaxed)) {
            int erc2 = atomic_load_explicit(&header->edge_rc, memory_order_seq_cst);
            if (cur - 1 > erc2) {
                atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release);
                return 0;
            }
            if (!runtime_type->visit) {
                if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u) {
                    atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
                    __btrc_arc_bump_epoch();
                }
                atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release);
                return 0;
            }
            __btrc_tls_record* tls_r = &__btrc_tls;
            size_t stripe_r = __btrc_arc_stripe_for(tls_r);
            __btrc_arc_mutator_enter(stripe_r);
            __btrc_arc_obj_lock(object);
            int do_suspect = 0;
            if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u) {
                atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
                __btrc_arc_bump_epoch();
            }
            if (atomic_load_explicit(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE
                    && atomic_load_explicit(&header->rc, memory_order_acquire)
                        == atomic_load_explicit(&header->edge_rc, memory_order_acquire)
                    && !__btrc_arc_incoming_teardown_pending(object)) {
                atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_acq_rel);
                do_suspect = 1;
            }
            __btrc_arc_obj_unlock(object);
            atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release);
            if (do_suspect)
                __btrc_arc_maybe_suspect_pinned(object, runtime_type, stripe_r);
            __btrc_arc_mutator_leave(stripe_r);
            if (tls_r->arc_deferred_head) __btrc_arc_drain_deferred(0);
            return 0;
        }
        if (pinned)
            atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release);
    }
    __btrc_tls_record* tls = &__btrc_tls;
    size_t stripe = __btrc_arc_stripe_for(tls);
    __btrc_arc_mutator_enter(stripe);
    if (!runtime_type->visit) {
        __btrc_arc_release_leaf_obj(object, 0);
        __btrc_arc_mutator_leave(stripe);
        if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    __btrc_arc_obj_lock(object);
    const __btrc_arc_type* suspect_type = NULL;
    __btrc_arc_release_locked_obj(object, type, 0, &suspect_type);
    __btrc_arc_obj_unlock(object);
    if (suspect_type)
        __btrc_arc_maybe_suspect_pinned(object, suspect_type, stripe);
    __btrc_arc_mutator_leave(stripe);
    if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#endif
#endif
}
/* btrc-runtime-helper:end __btrc_arc_release */
/* btrc-runtime-helper:begin __btrc_arc_release_edge */
static inline int __btrc_arc_release_edge(
        void* object, const __btrc_arc_type* type, void* replacement) {
    (void)replacement;
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)type;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (--header->rc == 0) {
        __btrc_arc_enqueue_locked(object);
        __btrc_arc_drain_deferred(0);
    }
    return 0;
#elif defined(BTRC_SINGLE_THREADED)
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    if (!runtime_type || !runtime_type->destroy) {
        fprintf(stderr, "btrc: untyped managed release\n");
        exit(1);
    }
    if (!runtime_type->visit) {
        __btrc_arc_release_leaf_obj(object, 1);
        if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    const __btrc_arc_type* suspect_type = NULL;
    __btrc_arc_release_locked_obj(object, type, 1, &suspect_type);
    if (suspect_type)
        __btrc_arc_maybe_suspect_pinned(object, suspect_type, 0);
    if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#else
    __btrc_tls_record* tls = &__btrc_tls;
    size_t stripe = __btrc_arc_stripe_for(tls);
    __btrc_arc_mutator_enter(stripe);
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    if (!runtime_type || !runtime_type->destroy) {
        fprintf(stderr, "btrc: untyped managed release\n");
        exit(1);
    }
    if (!runtime_type->visit) {
        __btrc_arc_release_leaf_obj(object, 1);
        __btrc_arc_mutator_leave(stripe);
        if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    __btrc_arc_obj_lock(object);
    const __btrc_arc_type* suspect_type = NULL;
    __btrc_arc_release_locked_obj(object, type, 1, &suspect_type);
    __btrc_arc_obj_unlock(object);
    if (suspect_type)
        __btrc_arc_maybe_suspect_pinned(object, suspect_type, stripe);
    __btrc_arc_mutator_leave(stripe);
    if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_release_edge */
/* btrc-runtime-helper:begin __btrc_arc_release_acyclic */
static inline int __btrc_arc_release_acyclic(
        void* object, const __btrc_arc_type* type) {
    if (!object) return 0;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)type;
    (void)__btrc_arc_type_of;
    if (--header->rc == 0) {
        __btrc_arc_enqueue_locked(object);
        __btrc_arc_drain_deferred(0);
    }
    return 0;
#else
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    if (!runtime_type || !runtime_type->destroy) {
        fprintf(stderr, "btrc: untyped managed release\n");
        exit(1);
    }
#ifdef BTRC_SINGLE_THREADED
    if (header->rc > 1 && header->edge_rc == 0 && header->state == __BTRC_ARC_LIVE) {
        header->rc--;
        return 0;
    }
    if (__btrc_arc_shutdown) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    __btrc_arc_validate(object);
    if (header->state != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    if (header->rc <= 0) {
        fprintf(stderr, "btrc: reference count underflow\n");
        exit(1);
    }
    int new_rc = --header->rc;
    if (new_rc == 0) {
        if (header->witness_root) {
            header->witness_root = 0;
            __btrc_arc_bump_epoch();
        }
        if (header->edge_rc != 0 || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (header->in_suspects) __btrc_forget_suspect(object);
        __btrc_arc_enqueue_locked(object);
    } else if ((header->witness_root & 1u) && new_rc <= header->edge_rc) {
        header->witness_root &= (unsigned char)~1u;
        __btrc_arc_bump_epoch();
    }
    if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#else
    if (!runtime_type->visit) {
        /* Once the decrement lands another thread may free the object, so the
         * fast path touches nothing after it. It runs only when the release
         * cannot leave a witness root to clear: no heap edges and no witness
         * bit. Anything else takes the locked path below. */
        int cur = atomic_load_explicit(&header->rc, memory_order_relaxed);
        if (cur > 1
                && atomic_load_explicit(&header->edge_rc, memory_order_relaxed) == 0
                && !(atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)
                && atomic_load_explicit(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE
                && atomic_compare_exchange_strong_explicit(
                    &header->rc, &cur, cur - 1,
                    memory_order_seq_cst, memory_order_relaxed)) {
            return 0;
        }
    }
    __btrc_tls_record* tls = &__btrc_tls;
    size_t stripe = __btrc_arc_stripe_for(tls);
    __btrc_arc_mutator_enter(stripe);
    if (!runtime_type->visit) {
        __btrc_arc_validate_unlocked(object);
        if (atomic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
            fprintf(stderr, "btrc: release of non-live managed object\n");
            exit(1);
        }
        /* Pinned across the decrement: once it lands another thread may drop the
         * last reference, and the destroyer waits for pins to clear before it frees,
         * so the witness check after the decrement reads live memory. */
        atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_acq_rel);
        int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_seq_cst);
        if (prev_rc <= 0) {
            fprintf(stderr, "btrc: reference count underflow\n");
            exit(1);
        }
        if (prev_rc == 1) {
            if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst)) {
                atomic_store_explicit(&header->witness_root, 0, memory_order_relaxed);
                __btrc_arc_bump_epoch();
            }
            if (atomic_load_explicit(&header->edge_rc, memory_order_acquire) != 0
                    || header->incoming != NULL) {
                fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
                exit(1);
            }
            if (atomic_load_explicit(&header->in_suspects, memory_order_acquire)) {
                __btrc_arc_suspect_lock();
                __btrc_forget_suspect(object);
                __btrc_arc_suspect_unlock();
            }
            __btrc_arc_enqueue_locked(object);
        } else if ((atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)
                && prev_rc - 1 <= atomic_load_explicit(&header->edge_rc, memory_order_acquire)) {
            atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release);
        __btrc_arc_mutator_leave(stripe);
        if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
        return 0;
    }
    __btrc_arc_obj_lock(object);
    __btrc_arc_validate(object);
    if (atomic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    int cur_erc = atomic_load_explicit(&header->edge_rc, memory_order_relaxed);
    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_seq_cst);
    if (prev_rc <= 0) {
        fprintf(stderr, "btrc: reference count underflow\n");
        exit(1);
    }
    if (prev_rc == 1) {
        if (atomic_load_explicit(&header->witness_root, memory_order_seq_cst)) {
            atomic_store_explicit(&header->witness_root, 0, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        if (cur_erc != 0 || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (atomic_load_explicit(&header->in_suspects, memory_order_acquire)) {
            __btrc_arc_suspect_lock();
            __btrc_forget_suspect(object);
            __btrc_arc_suspect_unlock();
        }
        __btrc_arc_enqueue_locked(object);
    } else {
        if (prev_rc - 1 == cur_erc
                && (atomic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)) {
            atomic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);
            __btrc_arc_bump_epoch();
        }
        __btrc_arc_validate(object);
    }
    __btrc_arc_obj_unlock(object);
    __btrc_arc_mutator_leave(stripe);
    if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);
    return 0;
#endif
#endif
}
/* btrc-runtime-helper:end __btrc_arc_release_acyclic */
/* btrc-runtime-helper:begin __btrc_arc_invalidate */
static inline int __btrc_arc_invalidate(void* object) {
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    return 0;
#else
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_obj_lock(object);
    __btrc_arc_validate(object);
    __btrc_arc_obj_unlock(object);
    __btrc_arc_mutator_leave(stripe);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_invalidate */
/* btrc-runtime-helper:begin __btrc_arc_destroy_slot */
static inline int __btrc_arc_destroy_slot(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access,
        const __btrc_arc_type* fallback) {
    if (!slot_storage || !access) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)fallback;
    (void)__btrc_arc_type_of;
    void* object = access(slot_storage, NULL, NULL, 0);
    if (!object) return 0;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (header->state != __BTRC_ARC_LIVE || header->rc != 1) {
        __btrc_error_raise("cannot delete shared managed object");
        return 0;
    }
    header->rc = 0;
    (void)access(slot_storage, object, NULL, 1);
    __btrc_arc_enqueue_locked(object);
    __btrc_arc_drain_deferred(0);
    return 0;
#else
    __btrc_tls_record* tls = &__btrc_tls;
    size_t stripe = __btrc_arc_stripe_for(tls);
    __btrc_arc_mutator_enter(stripe);
    size_t slot_s = __btrc_arc_slot_stripe((const void*)slot_storage);
    __btrc_arc_slot_lock(slot_s);
    void* object = access(slot_storage, NULL, NULL, 0);
    if (!object) {
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        return 0;
    }
    __btrc_arc_obj_lock(object);
    __btrc_arc_validate(object);
    const __btrc_arc_type* type = __btrc_arc_type_of(object, fallback);
    if (!type || !type->destroy) { fprintf(stderr, "btrc: untyped managed destroy\n"); exit(1); }
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE
            || __BTRC_AL(&header->rc, memory_order_acquire) != 1
            || __BTRC_AL(&header->edge_rc, memory_order_acquire) != 0
            || header->incoming != NULL) {
        __btrc_arc_obj_unlock(object);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        __btrc_error_raise("cannot delete shared managed object");
        return 0;
    }
#ifdef BTRC_SINGLE_THREADED
    header->rc = 0;
#else
    int expected_rc = 1;
    if (!atomic_compare_exchange_strong_explicit(
            &header->rc, &expected_rc, 0,
            memory_order_seq_cst, memory_order_acquire)) {
        __btrc_arc_obj_unlock(object);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        __btrc_error_raise("cannot delete shared managed object");
        return 0;
    }
#endif
    if (access(slot_storage, object, NULL, 1) != object) {
        __BTRC_AS(&header->rc, 1, memory_order_release);
        __btrc_arc_obj_unlock(object);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: managed delete slot changed during transaction\n");
        exit(1);
    }
    if (__BTRC_AL(&header->witness_root, memory_order_seq_cst)) {
        __BTRC_AS(&header->witness_root, 0, memory_order_relaxed);
        __btrc_arc_bump_epoch();
    }
    __BTRC_AS(&header->live_witness, NULL, memory_order_relaxed);
    if (__BTRC_AL(&header->in_suspects, memory_order_acquire)) {
        __btrc_arc_suspect_lock();
        __btrc_forget_suspect(object);
        __btrc_arc_suspect_unlock();
    }
    __btrc_arc_enqueue_locked(object);
    __btrc_arc_obj_unlock(object);
    __btrc_arc_slot_unlock(slot_s);
    __btrc_arc_mutator_leave(stripe);
    __btrc_arc_drain_deferred(0);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_destroy_slot */
/* btrc-runtime-helper:begin __btrc_arc_destroy_edge */
static inline int __btrc_arc_destroy_edge(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access, void* owner,
        const __btrc_arc_type* fallback) {
    if (!slot_storage || !access || !owner) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)fallback;
    (void)__btrc_arc_type_of;
    void* object = access(slot_storage, NULL, NULL, 0);
    if (!object) return 0;
    int owner_state = __btrc_arc_header_of(owner)->state;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if ((owner_state != __BTRC_ARC_LIVE && owner_state != __BTRC_ARC_DESTROYING)
            || header->state != __BTRC_ARC_LIVE || header->rc != 1) {
        __btrc_error_raise("cannot delete shared managed object");
        return 0;
    }
    (void)access(slot_storage, object, NULL, 1);
    header->rc = 0;
    __btrc_arc_enqueue_locked(object);
    __btrc_arc_drain_deferred(0);
    return 0;
#else
    __btrc_tls_record* tls = &__btrc_tls;
    size_t stripe = __btrc_arc_stripe_for(tls);
    __btrc_arc_mutator_enter(stripe);
    size_t slot_s = __btrc_arc_slot_stripe((const void*)slot_storage);
    __btrc_arc_slot_lock(slot_s);
    void* object = access(slot_storage, NULL, NULL, 0);
    if (!object) {
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        return 0;
    }
    void* locks[3];
    int lock_count = 0;
    __btrc_arc_lock_objs(owner, object, NULL, locks, lock_count);
    __btrc_arc_validate(owner);
    __btrc_arc_validate(object);
    const __btrc_arc_type* type = __btrc_arc_type_of(object, fallback);
    if (!type || !type->destroy) {
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: untyped managed destroy\n");
        exit(1);
    }
    __btrc_arc_header* owner_header = __btrc_arc_header_of(owner);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    int owner_state = __BTRC_AL(&owner_header->state, memory_order_acquire);
    int owner_valid = owner_state == __BTRC_ARC_LIVE
        || owner_state == __BTRC_ARC_DESTROYING;
    int incoming_unique = (header->type && header->type->visit)
        ? (header->incoming && header->incoming->owner == owner
            && header->incoming->next == NULL)
        : (header->incoming == NULL);
    int unique = __BTRC_AL(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE
        && __BTRC_AL(&header->rc, memory_order_acquire) == 1
        && __BTRC_AL(&header->edge_rc, memory_order_acquire) == 1
        && incoming_unique;
    if (!owner_valid || !unique) {
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        __btrc_error_raise("cannot delete shared managed object");
        return 0;
    }
    if (access(slot_storage, object, NULL, 1) != object) {
        __btrc_arc_unlock_objs(locks, lock_count);
        __btrc_arc_slot_unlock(slot_s);
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: managed delete slot changed during transaction\n");
        exit(1);
    }
    __btrc_arc_unregister_incoming(object, owner);
    if (__BTRC_AL(&header->witness_root, memory_order_seq_cst)) {
        __BTRC_AS(&header->witness_root, 0, memory_order_relaxed);
        __btrc_arc_bump_epoch();
    }
    __BTRC_AS(&header->edge_rc, 0, memory_order_release);
    __BTRC_AS(&header->rc, 0, memory_order_release);
    __BTRC_AS(&header->live_witness, NULL, memory_order_relaxed);
    if (__BTRC_AL(&header->in_suspects, memory_order_acquire)) {
        __btrc_arc_suspect_lock();
        __btrc_forget_suspect(object);
        __btrc_arc_suspect_unlock();
    }
    __btrc_arc_enqueue_locked(object);
    __btrc_arc_unlock_objs(locks, lock_count);
    __btrc_arc_slot_unlock(slot_s);
    __btrc_arc_mutator_leave(stripe);
    __btrc_arc_drain_deferred(0);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_destroy_edge */
/* btrc-runtime-helper:begin __btrc_cycle_collector_state */

/* ARC cycle collector: typed graph snapshot, O(vertices + edges). */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
typedef struct {
    void* object;
    __btrc_visit_fn visit;
    __btrc_destroy_fn destroy;
    int internal;
    int first_edge;
    unsigned char live;
    unsigned char state;
    unsigned char root;
} __btrc_cycle_vertex;
typedef struct {
    volatile void* slot_storage;
    __btrc_arc_slot_access_fn access;
    int source;
    int target;
    int next;
} __btrc_cycle_edge;
typedef struct {
    __btrc_cycle_vertex* vertices;
    __btrc_cycle_edge* edges;
    int* queue;
    int vertex_count;
    int vertex_cap;
    int edge_count;
    int edge_cap;
    int queue_cap;
    int queue_count;
    int source;
    void** object_keys;
    int* object_values;
    unsigned int* object_marks;
    int object_cap;
    unsigned int object_epoch;
    volatile void** slot_keys;
    int* slot_values;
    unsigned int* slot_marks;
    int slot_cap;
    unsigned int slot_epoch;
} __btrc_cycle_context;
static __btrc_cycle_context __btrc_cycle_scratch;
static int __btrc_collecting = 0;
#endif

/* btrc-runtime-helper:end __btrc_cycle_collector_state */
/* btrc-runtime-helper:begin __btrc_arc_graph_primitives */

#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static void __btrc_cycle_fail(const char* message) {
    fprintf(stderr, "btrc: %s\n", message);
    exit(1);
}
static int __btrc_cycle_next_capacity(
        int capacity, const char* message) {
    if (capacity < 0 || capacity > INT_MAX / 2)
        __btrc_cycle_fail(message);
    return capacity ? capacity * 2 : 256;
}
static size_t __btrc_cycle_capacity_bytes(
        int capacity, size_t element_size, const char* message) {
    if (capacity < 0 || (element_size != 0
            && (size_t)capacity > SIZE_MAX / element_size))
        __btrc_cycle_fail(message);
    return (size_t)capacity * element_size;
}
static void __btrc_cycle_next_epoch(
        unsigned int* epoch, unsigned int* marks, int cap) {
    (*epoch)++;
    if (*epoch == 0) {
        if (marks) {
            size_t bytes = __btrc_cycle_capacity_bytes(
                cap, sizeof(unsigned int), "cycle epoch size overflow");
            memset(marks, 0, bytes);
        }
        *epoch = 1;
    }
}
static void __btrc_cycle_reserve_vertices(
        __btrc_cycle_context* context, int needed) {
    if (needed < 0 || context->vertex_cap < 0)
        __btrc_cycle_fail("cycle vertex overflow");
    if (needed <= context->vertex_cap) return;
    int cap = context->vertex_cap;
    while (cap < needed)
        cap = __btrc_cycle_next_capacity(cap, "cycle vertex overflow");
    size_t bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(__btrc_cycle_vertex), "cycle vertex size overflow");
    context->vertices = (__btrc_cycle_vertex*)__btrc_safe_realloc(
        context->vertices, bytes);
    context->vertex_cap = cap;
}
static void __btrc_cycle_reserve_edges(
        __btrc_cycle_context* context, int needed) {
    if (needed < 0 || context->edge_cap < 0)
        __btrc_cycle_fail("cycle edge overflow");
    if (needed <= context->edge_cap) return;
    int cap = context->edge_cap;
    while (cap < needed)
        cap = __btrc_cycle_next_capacity(cap, "cycle edge overflow");
    size_t bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(__btrc_cycle_edge), "cycle edge size overflow");
    context->edges = (__btrc_cycle_edge*)__btrc_safe_realloc(
        context->edges, bytes);
    context->edge_cap = cap;
}
static void __btrc_cycle_reserve_queue(
        __btrc_cycle_context* context, int needed) {
    if (needed < 0 || context->queue_cap < 0)
        __btrc_cycle_fail("cycle queue overflow");
    if (needed <= context->queue_cap) return;
    int cap = context->queue_cap;
    while (cap < needed)
        cap = __btrc_cycle_next_capacity(cap, "cycle queue overflow");
    size_t bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(int), "cycle queue size overflow");
    context->queue = (int*)__btrc_safe_realloc(
        context->queue, bytes);
    context->queue_cap = cap;
}
static void __btrc_cycle_push_queue(
        __btrc_cycle_context* context, int value) {
    if (context->queue_count < 0 || context->queue_count == INT_MAX)
        __btrc_cycle_fail("cycle queue overflow");
    __btrc_cycle_reserve_queue(context, context->queue_count + 1);
    context->queue[context->queue_count++] = value;
}
static void __btrc_cycle_grow_objects(__btrc_cycle_context* context) {
    int cap = __btrc_cycle_next_capacity(
        context->object_cap, "cycle object hash overflow");
    size_t key_bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(void*), "cycle object hash size overflow");
    size_t value_bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(int), "cycle object hash size overflow");
    size_t mark_bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(unsigned int), "cycle object hash size overflow");
    void** keys = (void**)__btrc_safe_calloc(1, key_bytes);
    int* values = (int*)__btrc_safe_realloc(NULL, value_bytes);
    unsigned int* marks = (unsigned int*)__btrc_safe_calloc(1, mark_bytes);
    for (int i = 0; i < context->vertex_count; i++) {
        void* object = context->vertices[i].object;
        size_t slot = __btrc_ptr_hash(object) & ((size_t)cap - 1);
        while (marks[slot] == context->object_epoch)
            slot = (slot + 1) & ((size_t)cap - 1);
        marks[slot] = context->object_epoch;
        keys[slot] = object;
        values[slot] = i;
    }
    free(context->object_keys);
    free(context->object_values);
    free(context->object_marks);
    context->object_keys = keys;
    context->object_values = values;
    context->object_marks = marks;
    context->object_cap = cap;
}
static int __btrc_cycle_find_object(
        __btrc_cycle_context* context, void* object) {
    if (context->object_cap == 0) return -1;
    size_t slot = __btrc_ptr_hash(object)
        & ((size_t)context->object_cap - 1);
    while (context->object_marks[slot] == context->object_epoch) {
        if (context->object_keys[slot] == object)
            return context->object_values[slot];
        slot = (slot + 1) & ((size_t)context->object_cap - 1);
    }
    return -1;
}
static int __btrc_cycle_add_object(__btrc_cycle_context* context,
        void* object, const __btrc_arc_type* fallback) {
    if (!object) __btrc_cycle_fail("null managed cycle edge");
    __btrc_arc_validate(object);
    const __btrc_arc_type* type = __btrc_arc_type_of(object, fallback);
    if (!type || !type->destroy)
        __btrc_cycle_fail("untyped managed cycle edge");
    int found = __btrc_cycle_find_object(context, object);
    if (found >= 0) {
        __btrc_cycle_vertex* vertex = &context->vertices[found];
        if (vertex->visit != type->visit || vertex->destroy != type->destroy)
            __btrc_cycle_fail("conflicting runtime types for cycle object");
        return found;
    }
    if (context->vertex_count < 0 || context->vertex_count == INT_MAX)
        __btrc_cycle_fail("cycle vertex overflow");
    if (context->object_cap == 0
            || context->vertex_count >= context->object_cap / 2)
        __btrc_cycle_grow_objects(context);
    __btrc_cycle_reserve_vertices(context, context->vertex_count + 1);
    int index = context->vertex_count++;
    context->vertices[index] = (__btrc_cycle_vertex){
        object, type->visit, type->destroy, 0, -1, 0, 0, 0};
    size_t slot = __btrc_ptr_hash(object)
        & ((size_t)context->object_cap - 1);
    while (context->object_marks[slot] == context->object_epoch)
        slot = (slot + 1) & ((size_t)context->object_cap - 1);
    context->object_marks[slot] = context->object_epoch;
    context->object_keys[slot] = object;
    context->object_values[slot] = index;
    return index;
}
static void __btrc_cycle_grow_slots(__btrc_cycle_context* context) {
    int cap = __btrc_cycle_next_capacity(
        context->slot_cap, "cycle slot hash overflow");
    size_t key_bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(volatile void*), "cycle slot hash size overflow");
    size_t value_bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(int), "cycle slot hash size overflow");
    size_t mark_bytes = __btrc_cycle_capacity_bytes(
        cap, sizeof(unsigned int), "cycle slot hash size overflow");
    volatile void** keys = (volatile void**)__btrc_safe_calloc(
        1, key_bytes);
    int* values = (int*)__btrc_safe_realloc(NULL, value_bytes);
    unsigned int* marks = (unsigned int*)__btrc_safe_calloc(1, mark_bytes);
    for (int i = 0; i < context->edge_count; i++) {
        volatile void* storage = context->edges[i].slot_storage;
        size_t slot = __btrc_ptr_hash((const void*)storage)
            & ((size_t)cap - 1);
        while (marks[slot] == context->slot_epoch)
            slot = (slot + 1) & ((size_t)cap - 1);
        marks[slot] = context->slot_epoch;
        keys[slot] = storage;
        values[slot] = i;
    }
    free(context->slot_keys);
    free(context->slot_values);
    free(context->slot_marks);
    context->slot_keys = keys;
    context->slot_values = values;
    context->slot_marks = marks;
    context->slot_cap = cap;
}
static int __btrc_cycle_find_slot(
        __btrc_cycle_context* context, volatile void* storage) {
    if (context->slot_cap == 0) return -1;
    size_t slot = __btrc_ptr_hash((const void*)storage)
        & ((size_t)context->slot_cap - 1);
    while (context->slot_marks[slot] == context->slot_epoch) {
        if (context->slot_keys[slot] == storage)
            return context->slot_values[slot];
        slot = (slot + 1) & ((size_t)context->slot_cap - 1);
    }
    return -1;
}
static void __btrc_cycle_reset_context(__btrc_cycle_context* context) {
    context->vertex_count = 0;
    context->edge_count = 0;
    context->source = -1;
    context->queue_count = 0;
    __btrc_cycle_next_epoch(&context->object_epoch,
        context->object_marks, context->object_cap);
    __btrc_cycle_next_epoch(&context->slot_epoch,
        context->slot_marks, context->slot_cap);
}
#endif

/* btrc-runtime-helper:end __btrc_arc_graph_primitives */
/* btrc-runtime-helper:begin __btrc_arc_abandon_graph */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_arc_abandon_many(
        void** roots, int root_count, int free_roots) {
    if (!roots || root_count <= 0) return;
    for (int i = 0; i < root_count; i++) {
        void* obj = roots[i];
        if (!obj) continue;
        __btrc_arc_header* h = __btrc_arc_header_of(obj);
        if (--h->rc == 0) {
            h->suppress_hook = 1;
            __btrc_arc_enqueue_locked(obj);
        }
    }
    if (free_roots) free(roots);
    __btrc_arc_drain_deferred(0);
}

static inline void __btrc_arc_abandon_now(void* object) {
    if (!object) return;
    __btrc_arc_header* h = __btrc_arc_header_of(object);
    if (--h->rc == 0) {
        h->suppress_hook = 1;
        __btrc_arc_enqueue_locked(object);
        __btrc_arc_drain_deferred(0);
    }
}
#else
static void __btrc_abandon_snapshot_edge(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access,
        const __btrc_arc_type* type, void* opaque) {
    __btrc_cycle_context* context = (__btrc_cycle_context*)opaque;
    if (!slot_storage || !access) return;
    void* object = access(slot_storage, NULL, NULL, 0);
    if (!object) return;
    if (__btrc_cycle_find_slot(context, slot_storage) >= 0) return;
    if (context->slot_cap == 0
            || context->edge_count >= context->slot_cap / 2)
        __btrc_cycle_grow_slots(context);
    int target = __btrc_cycle_add_object(context, object, type);
    if (context->vertices[target].internal == INT_MAX)
        __btrc_cycle_fail("partial-construction edge overflow");
    context->vertices[target].internal++;
    if (context->edge_count < 0 || context->edge_count == INT_MAX)
        __btrc_cycle_fail("cycle edge overflow");
    __btrc_cycle_reserve_edges(context, context->edge_count + 1);
    int edge = context->edge_count++;
    context->edges[edge] = (__btrc_cycle_edge){
        slot_storage, access, context->source, target,
        context->vertices[context->source].first_edge};
    context->vertices[context->source].first_edge = edge;
    size_t slot = __btrc_ptr_hash((const void*)slot_storage)
        & ((size_t)context->slot_cap - 1);
    while (context->slot_marks[slot] == context->slot_epoch)
        slot = (slot + 1) & ((size_t)context->slot_cap - 1);
    context->slot_marks[slot] = context->slot_epoch;
    context->slot_keys[slot] = slot_storage;
    context->slot_values[slot] = edge;
    if (context->vertices[target].state == 0) {
        context->vertices[target].state = 3;
        __btrc_cycle_push_queue(context, target);
    }
}

static void __btrc_abandon_snapshot(
        __btrc_cycle_context* context,
        void** roots, int root_count) {
    if (!roots || root_count <= 0)
        __btrc_cycle_fail("invalid construction roots");
    __btrc_cycle_reserve_queue(context, root_count);
    for (int i = 0; i < root_count; i++) {
        void* root = roots[i];
        int root_index = __btrc_cycle_add_object(
            context, root, __btrc_arc_header_of(root)->type);
        __btrc_cycle_vertex* vertex = &context->vertices[root_index];
        if (vertex->root)
            __btrc_cycle_fail("duplicate construction root");
        vertex->root = 1;
        if (vertex->state == 0) {
            vertex->state = 3;
            __btrc_cycle_push_queue(context, root_index);
        }
    }
    int head = 0;
    while (head < context->queue_count) {
        int current = context->queue[head++];
        __btrc_cycle_vertex* vertex = &context->vertices[current];
        vertex->state = 1;
        if (!vertex->visit) continue;
        context->source = current;
        vertex->visit(
            vertex->object, __btrc_abandon_snapshot_edge, context);
    }
}

static void __btrc_abandon_mark_live(
        __btrc_cycle_context* context) {
    __btrc_cycle_reserve_queue(context, context->vertex_count);
    int head = 0;
    int tail = 0;
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        __btrc_arc_header* header =
            __btrc_arc_header_of(vertex->object);
        int incoming = 0;
        for (__btrc_arc_incoming* edge = header->incoming;
                edge; edge = edge->next) {
            if (incoming == INT_MAX)
                __btrc_cycle_fail("partial-construction incoming overflow");
            incoming++;
        }
        int root_hold = vertex->root ? 1 : 0;
        if (root_hold && vertex->internal == INT_MAX)
            __btrc_cycle_fail("partial-construction root count overflow");
        int owned = vertex->internal + root_hold;
        int hdr_state = __BTRC_AL(&header->state, memory_order_acquire);
        int hdr_rc = __BTRC_AL(&header->rc, memory_order_acquire);
        int hdr_erc = __BTRC_AL(&header->edge_rc, memory_order_acquire);
        int incoming_ok = (header->type && header->type->visit)
            ? (incoming == hdr_erc)
            : (incoming == 0);
        if (hdr_state != __BTRC_ARC_LIVE
                || !incoming_ok
                || hdr_rc < owned
                || hdr_erc < vertex->internal)
            __btrc_cycle_fail("invalid escaping partial construction");
        if (vertex->root && hdr_erc != vertex->internal)
            __btrc_cycle_fail("invalid escaping partial construction");
        if (hdr_rc > owned) {
            vertex->live = 1;
            context->queue[tail++] = i;
        }
    }
    while (head < tail) {
        int source = context->queue[head++];
        for (int edge = context->vertices[source].first_edge;
                edge >= 0; edge = context->edges[edge].next) {
            int target = context->edges[edge].target;
            if (context->vertices[target].live) continue;
            context->vertices[target].live = 1;
            context->queue[tail++] = target;
        }
    }
    for (int i = 0; i < context->vertex_count; i++) {
        if (context->vertices[i].root
                && context->vertices[i].live)
            __btrc_cycle_fail("invalid escaping partial construction");
    }
}

static void __btrc_abandon_reclaim(__btrc_cycle_context* context) {
    for (int i = 0; i < context->edge_count; i++) {
        __btrc_cycle_edge* edge = &context->edges[i];
        if (context->vertices[edge->source].live) continue;
        void* source = context->vertices[edge->source].object;
        void* target = context->vertices[edge->target].object;
        if (edge->access(edge->slot_storage,
                target, NULL, 1) != target)
            __btrc_cycle_fail("managed graph changed during construction abandon");
        __btrc_arc_unregister_incoming(target, source);
        __btrc_arc_header* header = __btrc_arc_header_of(target);
        int cur_rc = __BTRC_AL(&header->rc, memory_order_acquire);
        int cur_erc = __BTRC_AL(&header->edge_rc, memory_order_acquire);
        if (cur_rc <= 0 || cur_erc <= 0)
            __btrc_cycle_fail("partial-construction edge underflow");
        __BTRC_AS(&header->edge_rc, cur_erc - 1, memory_order_release);
        __BTRC_AS(&header->rc, cur_rc - 1, memory_order_release);
    }
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        if (!vertex->root) continue;
        __btrc_arc_header* root =
            __btrc_arc_header_of(vertex->object);
        int cur_rc = __BTRC_AL(&root->rc, memory_order_acquire);
        if (cur_rc <= 0)
            __btrc_cycle_fail("partial-construction root underflow");
        __BTRC_AS(&root->rc, cur_rc - 1, memory_order_release);
    }
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        __btrc_arc_header* header =
            __btrc_arc_header_of(vertex->object);
        if (vertex->live) {
            __btrc_arc_validate(vertex->object);
            continue;
        }
        if (__BTRC_AL(&header->rc, memory_order_acquire) != 0
                || __BTRC_AL(&header->edge_rc, memory_order_acquire) != 0
                || header->incoming != NULL)
            __btrc_cycle_fail("partial construction retained a reference");
        __btrc_forget_suspect(vertex->object);
    }
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        if (vertex->live) continue;
        if (vertex->root)
            __btrc_arc_header_of(vertex->object)->suppress_hook = 1;
        __btrc_arc_enqueue_locked(vertex->object);
    }
}

static void __btrc_arc_abandon_many(
        void** roots, int root_count, int free_roots) {
    if (!roots || root_count <= 0) return;
    __btrc_arc_exclusive_snapshot_begin();
    __btrc_cycle_context* context = &__btrc_cycle_scratch;
    __btrc_cycle_reset_context(context);
    __btrc_abandon_snapshot(context, roots, root_count);
    __btrc_abandon_mark_live(context);
    __btrc_arc_lock_raw();
    __btrc_abandon_reclaim(context);
    __btrc_arc_unlock_raw();
    __btrc_arc_exclusive_snapshot_end();
    if (free_roots) free(roots);
    __btrc_arc_drain_deferred(0);
}

static void __btrc_arc_abandon_now(void* object) {
    if (!object) return;
    void* roots[1] = {object};
    __btrc_arc_abandon_many(roots, 1, 0);
}
#endif
/* btrc-runtime-helper:end __btrc_arc_abandon_graph */
/* btrc-runtime-helper:begin __btrc_arc_abandon_callback_state */
typedef void (*__btrc_abandon_drain_fn)(void);
/* __btrc_tls.abandon_drain_callback lives in the thread-local record __btrc_tls. */
/* btrc-runtime-helper:end __btrc_arc_abandon_callback_state */
/* btrc-runtime-helper:begin __btrc_arc_abandon_queue_state */
/* __btrc_tls.abandon_queue, __btrc_tls.abandon_count and __btrc_tls.abandon_cap live in the thread-local record __btrc_tls. */
/* btrc-runtime-helper:end __btrc_arc_abandon_queue_state */
/* btrc-runtime-helper:begin __btrc_arc_abandon_queue_drain */
static inline void __btrc_arc_drain_pending_abandons(void) {
    __btrc_abandon_drain_fn callback =
        __btrc_tls.abandon_drain_callback;
    if (callback) callback();
}
/* btrc-runtime-helper:end __btrc_arc_abandon_queue_drain */
/* btrc-runtime-helper:begin __btrc_arc_abandon */
static void __btrc_arc_drain_abandon_queue(void) {
    if (__btrc_tls.arc_topology_depth != 0) return;
    for (;;) {
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
        if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
            fprintf(stderr, "btrc: ARC operation after shutdown\n");
            exit(1);
        }
#endif
        void** batch = __btrc_tls.abandon_queue;
        int count = __btrc_tls.abandon_count;
        __btrc_tls.abandon_queue = NULL;
        __btrc_tls.abandon_count = 0;
        __btrc_tls.abandon_cap = 0;
        __btrc_tls.abandon_drain_callback = NULL;
        if (count == 0) {
            free(batch);
            break;
        }
        __btrc_arc_abandon_many(batch, count, 1);
    }
}

static inline void __btrc_arc_abandon(void* object) {
    if (!object) return;
    if (__btrc_tls.arc_topology_depth == 0) {
        __btrc_arc_abandon_now(object);
        return;
    }
    size_t stripe = __btrc_arc_my_stripe();
    __btrc_arc_mutator_enter(stripe);
    __btrc_arc_validate_unlocked(object);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: invalid deferred construction abandon\n");
        exit(1);
    }
    if (__btrc_tls.abandon_count < 0 || __btrc_tls.abandon_cap < 0
            || __btrc_tls.abandon_count > __btrc_tls.abandon_cap) {
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: invalid construction abandon capacity\n");
        exit(1);
    }
    for (int i = 0; i < __btrc_tls.abandon_count; i++) {
        if (__btrc_tls.abandon_queue[i] == object) {
            __btrc_arc_mutator_leave(stripe);
            fprintf(stderr, "btrc: duplicate deferred construction abandon\n");
            exit(1);
        }
    }
    if (__btrc_tls.abandon_count == INT_MAX) {
        __btrc_arc_mutator_leave(stripe);
        fprintf(stderr, "btrc: construction abandon queue overflow\n");
        exit(1);
    }
    if (__btrc_tls.abandon_count >= __btrc_tls.abandon_cap) {
        if (__btrc_tls.abandon_cap > INT_MAX / 2) {
            __btrc_arc_mutator_leave(stripe);
            fprintf(stderr, "btrc: construction abandon capacity overflow\n");
            exit(1);
        }
        int cap = __btrc_tls.abandon_cap
            ? __btrc_tls.abandon_cap * 2 : 16;
        if ((size_t)cap > SIZE_MAX / sizeof(void*)) {
            __btrc_arc_mutator_leave(stripe);
            fprintf(stderr, "btrc: construction abandon size overflow\n");
            exit(1);
        }
        size_t bytes = sizeof(void*) * (size_t)cap;
        __btrc_tls.abandon_queue = (void**)__btrc_safe_realloc(
            __btrc_tls.abandon_queue, bytes);
        __btrc_tls.abandon_cap = cap;
    }
    __btrc_tls.abandon_queue[__btrc_tls.abandon_count++] = object;
    __btrc_tls.abandon_drain_callback =
        __btrc_arc_drain_abandon_queue;
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
    __BTRC_AS(&__btrc_arc_topology_flush_pending, 1, memory_order_release);
#endif
    __btrc_arc_mutator_leave(stripe);
}
/* btrc-runtime-helper:end __btrc_arc_abandon */
/* btrc-runtime-helper:begin __btrc_collect_cycles_once */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
#define __btrc_collect_cycles_once() \
    ((void)__btrc_safe_realloc, (void)__btrc_arc_type_of, 0)
#else
/* Cycle snapshots run on the slow path of a drain. Keep the graph walk
 * and its visitor separate from ordinary stack and heap releases. */
#if defined(__GNUC__) || defined(__clang__)
#define __BTRC_CYCLE_COLD __attribute__((cold))
#else
#define __BTRC_CYCLE_COLD
#endif
static __BTRC_CYCLE_COLD void __btrc_cycle_snapshot_edge(
        volatile void* slot_storage, __btrc_arc_slot_access_fn access,
        const __btrc_arc_type* type, void* opaque) {
    __btrc_cycle_context* context = (__btrc_cycle_context*)opaque;
    if (!slot_storage || !access) return;
    void* object = access(slot_storage, NULL, NULL, 0);
    if (!object) return;
    if (__btrc_cycle_find_slot(context, slot_storage) >= 0) return;
    if (context->slot_cap == 0
            || context->edge_count >= context->slot_cap / 2)
        __btrc_cycle_grow_slots(context);
    int target = __btrc_cycle_add_object(context, object, type);
    if (context->vertices[target].internal == INT_MAX)
        __btrc_cycle_fail("cycle incoming-edge overflow");
    context->vertices[target].internal++;
    __btrc_cycle_vertex* target_vertex = &context->vertices[target];
    if (target_vertex->state == 0) {
        __btrc_arc_header* header =
            __btrc_arc_header_of(target_vertex->object);
        if (__BTRC_AL(&header->rc, memory_order_acquire)
                > __BTRC_AL(&header->edge_rc, memory_order_acquire)) {
            target_vertex->state = 2;
            target_vertex->live = 1;
        } else {
            target_vertex->state = 3;
            __btrc_cycle_push_queue(context, target);
        }
    }
    if (context->edge_count < 0 || context->edge_count == INT_MAX)
        __btrc_cycle_fail("cycle edge overflow");
    __btrc_cycle_reserve_edges(context, context->edge_count + 1);
    int edge = context->edge_count++;
    context->edges[edge] = (__btrc_cycle_edge){
        slot_storage, access, context->source, target,
        context->vertices[context->source].first_edge};
    context->vertices[context->source].first_edge = edge;
    size_t slot = __btrc_ptr_hash((const void*)slot_storage)
        & ((size_t)context->slot_cap - 1);
    while (context->slot_marks[slot] == context->slot_epoch)
        slot = (slot + 1) & ((size_t)context->slot_cap - 1);
    context->slot_marks[slot] = context->slot_epoch;
    context->slot_keys[slot] = slot_storage;
    context->slot_values[slot] = edge;
}
static void __btrc_cycle_snapshot(__btrc_cycle_context* context) {
    int seeds = __btrc_suspect_count;
    for (int i = 0; i < seeds; i++) {
        void* object = __btrc_suspects[i];
        if (!object) continue;
        __btrc_arc_header* header = __btrc_arc_header_of(object);
        __BTRC_AS(&header->in_suspects, 0, memory_order_release);
        __btrc_arc_validate(object);
        if (__BTRC_AL(&header->rc, memory_order_acquire)
                > __BTRC_AL(&header->edge_rc, memory_order_acquire))
            continue;
        __btrc_arc_type fallback = {
            .visit = __btrc_visit_table[i],
            .destroy = __btrc_destroy_table[i],
            .hook = NULL, .guard = NULL, .raise = NULL};
        int root = __btrc_cycle_add_object(context, object, &fallback);
        if (context->vertices[root].state == 0) {
            context->vertices[root].state = 3;
            __btrc_cycle_push_queue(context, root);
        }
    }
    __btrc_suspect_count = 0;
    __BTRC_AS(&__btrc_suspect_count_atomic, 0, memory_order_release);
    __BTRC_AS(&__btrc_s_last, __BTRC_AL(&__btrc_s_adds, memory_order_acquire), memory_order_release);
#ifdef BTRC_SINGLE_THREADED
    __btrc_cycle_collections_atomic++;
#else
    atomic_fetch_add_explicit(&__btrc_cycle_collections_atomic, 1ULL, memory_order_relaxed);
#endif
    if (__btrc_suspect_keys) {
        size_t bytes = __btrc_cycle_capacity_bytes(
            __btrc_suspect_key_cap, sizeof(void*),
            "cycle suspect hash size overflow");
        memset(__btrc_suspect_keys, 0, bytes);
    }
    int head = 0;
    while (head < context->queue_count) {
        int scanned = context->queue[head++];
        __btrc_cycle_vertex* vertex = &context->vertices[scanned];
        if (vertex->state != 3) continue;
        __btrc_arc_validate(vertex->object);
        __btrc_arc_header* header = __btrc_arc_header_of(vertex->object);
        if (__BTRC_AL(&header->rc, memory_order_acquire)
                > __BTRC_AL(&header->edge_rc, memory_order_acquire)) {
            vertex->state = 2;
            vertex->live = 1;
            continue;
        }
        vertex->state = 1;
        vertex->live = 0;
        if (!vertex->visit) continue;
        context->source = scanned;
        vertex->visit(vertex->object, __btrc_cycle_snapshot_edge, context);
    }
}
static int __btrc_cycle_mark_live(__btrc_cycle_context* context) {
    __btrc_cycle_reserve_queue(context, context->vertex_count);
    int head = 0;
    int tail = 0;
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        __btrc_arc_validate(vertex->object);
        int rc = __BTRC_AL(
            &__btrc_arc_header_of(vertex->object)->rc, memory_order_acquire);
        if (rc < vertex->internal)
            __btrc_cycle_fail("reference count below internal edge count");
        if (vertex->live || rc > vertex->internal) {
            vertex->live = 1;
            context->queue[tail++] = i;
        }
    }
    while (head < tail) {
        int source = context->queue[head++];
        for (int edge = context->vertices[source].first_edge;
                edge >= 0; edge = context->edges[edge].next) {
            int target = context->edges[edge].target;
            if (!context->vertices[target].live) {
                context->vertices[target].live = 1;
                context->queue[tail++] = target;
            }
        }
    }
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        __btrc_arc_header* header =
            __btrc_arc_header_of(vertex->object);
        if (!vertex->live) {
            __BTRC_AS(&header->live_witness, NULL, memory_order_release);
            __btrc_arc_bump_epoch();
        } else if (__BTRC_AL(&header->rc, memory_order_acquire)
                == __BTRC_AL(&header->edge_rc, memory_order_acquire)
                && !__BTRC_AL(&header->live_witness, memory_order_acquire)) {
            __BTRC_AS(&header->live_witness, vertex->object, memory_order_release);
        }
    }
    return tail;
}
/* A dead cycle can own a tree or DAG of ordinary resources. Clearing that
 * whole graph before running hooks leaves their destructors without even
 * their non-null fields. Peel sinks in reverse edge order so those objects
 * stay attached and normal ARC releases them after their owners' hooks.
 * Only a vertex that can still reach a dead cycle needs detachment.
 *
 * Liveness is final. Reuse the snapshot's adjacency lists in reverse, its
 * incoming counts for outdegrees, and the already reserved marking queue.
 * Here live means to keep the vertex intact for ordinary release. */
static void __btrc_cycle_preserve_dependents(__btrc_cycle_context* context) {
    for (int i = 0; i < context->vertex_count; i++) {
        context->vertices[i].internal = 0;
        context->vertices[i].first_edge = -1;
    }
    for (int i = 0; i < context->edge_count; i++) {
        __btrc_cycle_edge* edge = &context->edges[i];
        __btrc_cycle_vertex* source = &context->vertices[edge->source];
        __btrc_cycle_vertex* target = &context->vertices[edge->target];
        if (source->live || target->live) continue;
        source->internal++;
        edge->next = target->first_edge;
        target->first_edge = i;
    }
    int tail = 0;
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        if (!vertex->live && !vertex->internal) context->queue[tail++] = i;
    }
    for (int head = 0; head < tail; head++) {
        __btrc_cycle_vertex* vertex = &context->vertices[context->queue[head]];
        vertex->live = 1;
        for (int i = vertex->first_edge; i >= 0; i = context->edges[i].next) {
            int source = context->edges[i].source;
            if (--context->vertices[source].internal == 0)
                context->queue[tail++] = source;
        }
    }
}
static void __btrc_cycle_reclaim(__btrc_cycle_context* context) {
    for (int i = 0; i < context->edge_count; i++) {
        __btrc_cycle_edge* edge = &context->edges[i];
        if (context->vertices[edge->source].live
                || context->vertices[edge->target].live) continue;
        void* target_object = context->vertices[edge->target].object;
        if (edge->access(edge->slot_storage,
                target_object, NULL, 1) != target_object)
            __btrc_cycle_fail("managed graph changed during cycle collection");
        __btrc_arc_unregister_incoming(
            context->vertices[edge->target].object,
            context->vertices[edge->source].object);
        __btrc_arc_header* target = __btrc_arc_header_of(
            context->vertices[edge->target].object);
        int cur_rc = __BTRC_AL(&target->rc, memory_order_acquire);
        int cur_erc = __BTRC_AL(&target->edge_rc, memory_order_acquire);
        if (cur_rc <= 0 || cur_erc <= 0)
            __btrc_cycle_fail("managed edge count underflow");
        __BTRC_AS(&target->edge_rc, cur_erc - 1, memory_order_release);
        __BTRC_AS(&target->rc, cur_rc - 1, memory_order_release);
        if (cur_rc - 1 > 0)
            __btrc_arc_validate(context->vertices[edge->target].object);
    }
    for (int i = 0; i < context->vertex_count; i++) {
        __btrc_cycle_vertex* vertex = &context->vertices[i];
        if (vertex->live) continue;
        __btrc_arc_header* header = __btrc_arc_header_of(vertex->object);
        if (__BTRC_AL(&header->rc, memory_order_acquire) != 0
                || __BTRC_AL(&header->edge_rc, memory_order_acquire) != 0)
            __btrc_cycle_fail("dead cycle retained an owned reference");
        if (header->incoming != NULL)
            __btrc_cycle_fail("dead cycle retained an incoming owner");
        __btrc_forget_suspect(vertex->object);
        __btrc_arc_enqueue_locked(vertex->object);
    }
}
static __BTRC_CYCLE_COLD int __btrc_collect_cycles_once(void) {
    for (unsigned int spins = 0u;;) {
        __btrc_arc_lock_raw();
        if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
            __btrc_arc_unlock_raw();
            fprintf(stderr, "btrc: ARC operation after shutdown\n");
            exit(1);
        }
        if (__btrc_collecting
                || __BTRC_AL(
                    &__btrc_arc_snapshot_pending, memory_order_acquire)
                || __BTRC_AL(
                    &__btrc_arc_snapshotting, memory_order_acquire)) {
            __btrc_arc_unlock_raw();
            __btrc_arc_lock_backoff(&spins);
            continue;
        }
        if (__BTRC_AL(&__btrc_suspect_count_atomic, memory_order_acquire) == 0) {
            if (__BTRC_AL(
                    &__btrc_arc_topology_flush_pending, memory_order_relaxed) != 0) {
                __BTRC_AS(
                    &__btrc_arc_snapshotting, 1, memory_order_seq_cst);
                if (!__btrc_arc_any_topology_active()) {
                    __BTRC_AS(
                        &__btrc_arc_topology_flush_pending, 0, memory_order_release);
                }
                __BTRC_AS(
                    &__btrc_arc_snapshotting, 0, memory_order_release);
            }
            __btrc_arc_unlock_raw();
            return 0;
        }
        __BTRC_AS(
            &__btrc_arc_snapshotting, 1, memory_order_seq_cst);
        if (__btrc_arc_any_topology_active()) {
            __BTRC_AS(
                &__btrc_arc_topology_flush_pending, 1, memory_order_seq_cst);
            if (__btrc_arc_any_topology_active()) {
                __BTRC_AS(
                    &__btrc_arc_snapshotting, 0, memory_order_release);
                __btrc_arc_unlock_raw();
                return 2;
            }
        }
        __btrc_collecting = 1;
        __BTRC_AS(
            &__btrc_arc_topology_flush_pending, 0, memory_order_release);
        __btrc_arc_unlock_raw();
        break;
    }
    __btrc_arc_drain_all_mutators();

    if (__btrc_suspect_count == 0) {
        __btrc_arc_lock_raw();
        __btrc_collecting = 0;
        __BTRC_AS(
            &__btrc_arc_snapshotting, 0, memory_order_release);
        __btrc_arc_unlock_raw();
        return 0;
    }

    __btrc_cycle_context* context = &__btrc_cycle_scratch;
    __btrc_cycle_reset_context(context);
    __btrc_cycle_snapshot(context);
    int live = __btrc_cycle_mark_live(context);
    if (live < context->vertex_count)
        __btrc_cycle_preserve_dependents(context);

    __btrc_arc_lock_raw();
    if (live < context->vertex_count) __btrc_cycle_reclaim(context);
    __btrc_collecting = 0;
    __BTRC_AS(
        &__btrc_arc_snapshotting, 0, memory_order_release);
    __btrc_arc_unlock_raw();
    return 1;
}
#undef __BTRC_CYCLE_COLD
#endif

/* btrc-runtime-helper:end __btrc_collect_cycles_once */
/* btrc-runtime-helper:begin __btrc_arc_drain */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_arc_drain_deferred(int force_cycles) {
    (void)force_cycles;
    (void)__btrc_collect_cycles_once();
    __btrc_tls_record* tls = &__btrc_tls;
    if (tls->arc_draining || tls->arc_topology_depth > 0
            || tls->arc_deferred_head == NULL)
        return;
    tls->arc_draining = 1;
    static char parked_error[sizeof tls->error_msg];
    int has_parked = tls->error_pending;
    if (has_parked) {
        memcpy(parked_error, tls->error_msg, sizeof parked_error);
        tls->error_pending = 0;
    }
    void* object;
    while ((object = tls->arc_deferred_head) != NULL) {
        __btrc_arc_header* header = __btrc_arc_header_of(object);
        tls->arc_deferred_head = header->deferred_next;
        if (!tls->arc_deferred_head)
            tls->arc_deferred_tail = NULL;
        header->deferred_next = NULL;
        header->state = __BTRC_ARC_DESTROYING;
        const __btrc_arc_type* type = header->type;
        if (type->hook) {
            int suppress_hook = header->suppress_hook;
            header->suppress_hook = 0;
            if (!suppress_hook)
                (void)type->guard(type->hook, object, NULL, 0);
            type->destroy(object);
            if (tls->error_pending)
                __btrc_arc_raise_unlocked(type, tls->error_msg);
        } else {
            type->destroy(object);
        }
    }
    tls->arc_draining = 0;
    if (has_parked) {
        memcpy(tls->error_msg, parked_error, sizeof parked_error);
        tls->error_pending = 1;
    }
}
#else
static void __btrc_arc_drain_deferred(int force_cycles) {
    __btrc_tls_record* tls = &__btrc_tls;
    if (tls->arc_draining) return;
    if (!force_cycles && tls->arc_topology_depth == 0
            && tls->arc_deferred_head == NULL)
        return;
    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    if (tls->arc_topology_depth > 0) {
        if (force_cycles || __btrc_arc_auto_cycles_due())
            __BTRC_AS(&__btrc_arc_topology_flush_pending, 1, memory_order_release);
        return;
    }
    int has_terminal = tls->arc_deferred_head != NULL;
    if (!has_terminal && !force_cycles) return;
#ifndef BTRC_SINGLE_THREADED
    size_t stripe = __btrc_arc_stripe_for(tls);
    atomic_fetch_add_explicit(
        &__btrc_arc_shared.stripes[stripe].drains, 1, memory_order_relaxed);
#endif

    tls->arc_draining = 1;
    int cascade = 0;
    unsigned long long sa = __BTRC_AL(&__btrc_s_adds, memory_order_acquire), sc = __BTRC_AL(&__btrc_cycle_collections_atomic, memory_order_acquire);
    /* Park any propagating error across the drain. */
    char parked_error[sizeof tls->error_msg];
    int has_parked = tls->error_pending;
    parked_error[0] = '\0';
    if (has_parked) {
        memcpy(parked_error, tls->error_msg, sizeof parked_error);
        tls->error_pending = 0;
    }
    for (;;) {
        void* object = tls->arc_deferred_head;
        if (object) {
            __btrc_arc_header* header = __btrc_arc_header_of(object);
            if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_QUEUED) {
                fprintf(stderr, "btrc: invalid deferred ARC state\n");
                exit(1);
            }
            tls->arc_deferred_head = header->deferred_next;
            if (!tls->arc_deferred_head)
                tls->arc_deferred_tail = NULL;
            header->deferred_next = NULL;
            int suppress_hook = header->suppress_hook;
            header->suppress_hook = 0;
            __BTRC_AS(&header->state, __BTRC_ARC_DESTROYING, memory_order_release);
            const __btrc_arc_type* type = header->type;
#ifndef BTRC_SINGLE_THREADED
            for (unsigned int spins = 0u; atomic_load_explicit(&header->pin_lock, memory_order_acquire) != 0u;)
                __btrc_arc_lock_backoff(&spins);
#endif

            if (type->visit || type->hook) cascade = 1;
            if (type->hook && !suppress_hook)
                (void)type->guard(type->hook, object, NULL, 0);
            type->destroy(object);
            if (tls->error_pending)
                __btrc_arc_raise_unlocked(type, tls->error_msg);
            continue;
        }
        int pending = __BTRC_AL(
            &__btrc_suspect_count_atomic, memory_order_relaxed) > 0;
        int flush_req = __BTRC_AL(
            &__btrc_arc_topology_flush_pending, memory_order_acquire) != 0;
        if (!pending && flush_req
                && !__btrc_arc_any_topology_active()
                && __BTRC_AL(&__btrc_arc_topology_active, memory_order_relaxed) == 0)
            __BTRC_AS(&__btrc_arc_topology_flush_pending, 0, memory_order_release);
        int exposed = (tls->arc_draining == 2), due = 0;
        tls->arc_draining = 1;
        if (pending && !force_cycles && !flush_req && cascade) {
            if (__btrc_arc_auto_cycles_due() || exposed) due = 1;
            else if (__BTRC_AL(&__btrc_s_adds, memory_order_acquire) > sa) {
                if (__BTRC_AL(&__btrc_cycle_collections_atomic, memory_order_acquire) > sc) due = 1;
                else if (__btrc_arc_any_topology_active()) __BTRC_AS(&__btrc_arc_topology_flush_pending, 1, memory_order_release);
            }
        }
        if (!(pending && (force_cycles || flush_req || due))) break;
        if (__btrc_collect_cycles_once() == 1) {
            sa = __BTRC_AL(&__btrc_s_adds, memory_order_acquire);
            sc = __BTRC_AL(&__btrc_cycle_collections_atomic, memory_order_acquire);
            continue;
        }
        break;
    }
    tls->arc_draining = 0;
#ifndef BTRC_SINGLE_THREADED
    if (atomic_fetch_sub_explicit(
            &__btrc_arc_shared.stripes[stripe].drains, 1, memory_order_release) <= 0) {
        fprintf(stderr, "btrc: invalid ARC drain count\n");
        exit(1);
    }
#endif
    if (has_parked) {
        memcpy(tls->error_msg, parked_error, sizeof parked_error);
        tls->error_pending = 1;
    }

}
#endif
/* btrc-runtime-helper:end __btrc_arc_drain */
/* btrc-runtime-helper:begin __btrc_collect_cycles */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_collect_cycles(void) {
    __btrc_arc_drain_deferred(0);
}
#else
static void __btrc_collect_cycles(void) {
    __btrc_arc_drain_deferred(1);
}
#endif
/* btrc-runtime-helper:end __btrc_collect_cycles */
/* btrc-runtime-helper:begin __btrc_poll_cycles */
static inline int __btrc_poll_cycles(void) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    return 0;
#else
    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_relaxed)) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    if (__btrc_arc_auto_cycles_due())
        __btrc_arc_drain_deferred(1);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_poll_cycles */
/* btrc-runtime-helper:begin __btrc_flush_cycles */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline int __btrc_flush_cycles(void) {
    __btrc_arc_drain_deferred(0);
    return 0;
}
#else
static int __btrc_flush_cycles(void) {
    __btrc_arc_drain_deferred(1);
    return 0;
}
#endif
/* btrc-runtime-helper:end __btrc_flush_cycles */
/* btrc-runtime-helper:begin __btrc_arc_thread_state_cleanup */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_arc_thread_state_cleanup(void) {
    __btrc_arc_drain_pending_abandons();
    __btrc_arc_drain_deferred(0);
    free(__btrc_tls.abandon_queue);
    __btrc_tls.abandon_queue = NULL;
    __btrc_tls.abandon_count = 0;
    __btrc_tls.abandon_cap = 0;
    __btrc_tls.abandon_drain_callback = NULL;
}
#else
static void __btrc_arc_thread_state_finalize(void) {
    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    if (__btrc_tls.arc_topology_depth != 0
            || __btrc_tls.arc_draining
            || __btrc_tls.arc_deferred_head
            || __btrc_tls.arc_deferred_tail
            || __btrc_tls.abandon_queue
            || __btrc_tls.abandon_count != 0
            || __btrc_tls.abandon_drain_callback) {
        fprintf(stderr, "btrc: ARC thread cleanup during active work\n");
        exit(1);
    }
    free(__btrc_tls.abandon_queue);
    __btrc_tls.abandon_queue = NULL;
    __btrc_tls.abandon_count = 0;
    __btrc_tls.abandon_cap = 0;
    __btrc_tls.abandon_drain_callback = NULL;
    while (__btrc_tls.arc_incoming_free) {
        __btrc_arc_incoming* node = (__btrc_arc_incoming*)__btrc_tls.arc_incoming_free;
        __btrc_tls.arc_incoming_free = node->next;
        free(node);
    }
    __btrc_tls.arc_incoming_free_count = 0;
}
static void __btrc_arc_thread_state_cleanup(void) {
    __btrc_arc_drain_pending_abandons();
    __btrc_arc_drain_deferred(1);
    __btrc_arc_thread_state_finalize();
}
#endif
/* btrc-runtime-helper:end __btrc_arc_thread_state_cleanup */
/* btrc-runtime-helper:begin __btrc_cycle_state_cleanup */
static inline void __btrc_cycle_state_cleanup(void) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    __btrc_arc_thread_state_cleanup();
#else
    __btrc_arc_thread_state_cleanup();
    __btrc_flush_cycles();
    __btrc_arc_lock_raw();
    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
        __btrc_arc_unlock_raw();
        fprintf(stderr, "btrc: repeated ARC shutdown\n");
        exit(1);
    }
    __BTRC_AS(&__btrc_arc_shutdown, 1, memory_order_seq_cst);
    __btrc_arc_drain_all_mutators();
    int active_work = 0;
#ifndef BTRC_SINGLE_THREADED
    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUNT; i++) {
        if (atomic_load_explicit(
                    &__btrc_arc_shared.stripes[i].drains, memory_order_acquire) != 0) {
            active_work = 1;
            break;
        }
    }
#endif
    if (active_work
            || __BTRC_AL(
                &__btrc_arc_snapshotting, memory_order_acquire) != 0
            || __BTRC_AL(
                &__btrc_arc_snapshot_pending, memory_order_acquire) != 0
            || __btrc_collecting != 0) {
        fprintf(stderr, "btrc: ARC cleanup during active work\n");
        exit(1);
    }
    if (__btrc_arc_any_topology_active()
            || __BTRC_AL(&__btrc_arc_topology_active, memory_order_acquire) != 0) {
        fprintf(stderr, "btrc: ARC cleanup during topology mutation\n");
        exit(1);
    }
    free(__btrc_suspects);
    free(__btrc_visit_table);
    free(__btrc_destroy_table);
    free(__btrc_suspect_keys);
    free(__btrc_suspect_slots);
    free(__btrc_reverse_queue);
    free(__btrc_reverse_keys);
    free(__btrc_reverse_marks);
    free(__btrc_cycle_scratch.vertices);
    free(__btrc_cycle_scratch.edges);
    free(__btrc_cycle_scratch.queue);
    free(__btrc_cycle_scratch.object_keys);
    free(__btrc_cycle_scratch.object_values);
    free(__btrc_cycle_scratch.object_marks);
    free(__btrc_cycle_scratch.slot_keys);
    free(__btrc_cycle_scratch.slot_values);
    free(__btrc_cycle_scratch.slot_marks);
    memset(&__btrc_cycle_scratch, 0, sizeof(__btrc_cycle_scratch));
    __btrc_suspects = NULL;
    __btrc_visit_table = NULL;
    __btrc_destroy_table = NULL;
    __btrc_suspect_keys = NULL;
    __btrc_suspect_slots = NULL;
    __btrc_reverse_queue = NULL;
    __btrc_reverse_keys = NULL;
    __btrc_reverse_marks = NULL;
    __btrc_suspect_count = __btrc_suspect_cap = 0;
    __BTRC_AS(&__btrc_suspect_count_atomic, 0, memory_order_release);
    __BTRC_AS(&__btrc_s_adds, 0, memory_order_release); __BTRC_AS(&__btrc_s_last, 0, memory_order_release); __BTRC_AS(&__btrc_cycle_collections_atomic, 0, memory_order_release);
    __btrc_suspect_key_cap = 0;
    __btrc_reverse_queue_cap = __btrc_reverse_key_cap = 0;
    __BTRC_AS(&__btrc_reverse_count, 0, memory_order_release);
    __btrc_reverse_epoch = 0;
    if (__btrc_tls.arc_deferred_head || __btrc_tls.arc_deferred_tail
            || __btrc_tls.arc_draining) {
        fprintf(stderr, "btrc: ARC cleanup during active drain\n");
        exit(1);
    }
    __BTRC_AS(&__btrc_arc_topology_flush_pending, 0, memory_order_release);
    __btrc_collecting = 0;
    __btrc_arc_unlock_raw();
#endif
}
/* btrc-runtime-helper:end __btrc_cycle_state_cleanup */
/* btrc-runtime-helper:begin __btrc_program_cycle_boundary */
/* The drain at each exit of a program entry. It has its own name so the
 * optimizer can delete it when the program releases no cyclable value. */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_program_cycle_boundary(void) {
    __btrc_arc_drain_deferred(0);
}
#else
static void __btrc_program_cycle_boundary(void) {
    (void)__btrc_flush_cycles();
}
#endif
/* btrc-runtime-helper:end __btrc_program_cycle_boundary */
/* btrc-runtime-helper:begin __btrc_arc_retain_local */
/* Non-atomic fast-path retain for acyclic objects proven thread-local by
 * Stage 5 escape analysis. Uses relaxed load/store (compiles to plain load,
 * add, store with no lock or atomic RMW) while keeping C11 _Atomic soundness. */
static inline int __btrc_arc_retain_local(void* object) {
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    __btrc_arc_header_of(object)->rc++;
    return 0;
#else
    __btrc_arc_validate_unlocked(object);
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    if (__BTRC_AL(&header->state, memory_order_relaxed) != __BTRC_ARC_LIVE) {
        fprintf(stderr, "Unhandled exception: cannot retain destroying managed object\n");
        exit(1);
    }
    int prev = __BTRC_AL(&header->rc, memory_order_relaxed);
    if (prev == INT_MAX) {
        fprintf(stderr, "btrc: reference count overflow\n");
        exit(1);
    }
    __BTRC_AS(&header->rc, prev + 1, memory_order_relaxed);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_retain_local */
/* btrc-runtime-helper:begin __btrc_arc_release_acyclic_local */
/* Non-atomic fast-path release for acyclic objects proven thread-local by
 * Stage 5 escape analysis. Avoids mutator stripe fences and atomic RMWs. */
static inline int __btrc_arc_release_acyclic_local(
        void* object, const __btrc_arc_type* type) {
    if (!object) return 0;
    __btrc_arc_header* header = __btrc_arc_header_of(object);
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)type;
    (void)__btrc_arc_type_of;
    if (--header->rc == 0) {
        __btrc_arc_enqueue_locked(object);
        __btrc_arc_drain_deferred(0);
    }
    return 0;
#else
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    if (!runtime_type || !runtime_type->destroy) {
        fprintf(stderr, "btrc: untyped managed release\n");
        exit(1);
    }
    __btrc_arc_validate_unlocked(object);
    if (__BTRC_AL(&header->state, memory_order_relaxed) != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
    int prev_rc = __BTRC_AL(&header->rc, memory_order_relaxed);
    if (prev_rc <= 0) {
        fprintf(stderr, "btrc: reference count underflow\n");
        exit(1);
    }
    __BTRC_AS(&header->rc, prev_rc - 1, memory_order_relaxed);
    if (prev_rc == 1) {
        if (__BTRC_AL(&header->edge_rc, memory_order_relaxed) != 0
                || header->incoming != NULL) {
            fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
            exit(1);
        }
        if (__BTRC_AL(&header->in_suspects, memory_order_relaxed)) {
            __btrc_arc_suspect_lock();
            __btrc_forget_suspect(object);
            __btrc_arc_suspect_unlock();
        }
        __btrc_arc_enqueue_locked(object);
        __btrc_arc_drain_deferred(0);
    }
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_release_acyclic_local */
/* btrc-runtime-helper:begin __btrc_arc_release_stack */
/* Synchronous release for stack-promoted non-escaping acyclic objects.
 * Never enqueues a stack address onto __btrc_tls.arc_deferred_head so the
 * object is always destroyed before its stack frame unwinds, even when called
 * dynamically during an outer ARC drain or topology guard. */
static inline int __btrc_arc_release_stack(
        void* object, const __btrc_arc_type* type) {
    if (!object) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    header->rc--;
    int suppress_hook = header->suppress_hook;
    header->suppress_hook = 0;
    header->state = __BTRC_ARC_DESTROYING;
    char parked_error[sizeof __btrc_tls.error_msg];
    int has_parked = __btrc_tls.error_pending;
    if (has_parked) {
        memcpy(parked_error, __btrc_tls.error_msg, sizeof parked_error);
        __btrc_tls.error_pending = 0;
    }
    int prev_draining = __btrc_tls.arc_draining;
    if (!prev_draining) __btrc_tls.arc_draining = 1;
    if (runtime_type->hook && !suppress_hook)
        (void)runtime_type->guard(runtime_type->hook, object, NULL, 0);
    runtime_type->destroy(object);
    if (__btrc_tls.error_pending)
        __btrc_arc_raise_unlocked(runtime_type, __btrc_tls.error_msg);
    if (!prev_draining) __btrc_tls.arc_draining = 0;
    if (has_parked) {
        memcpy(__btrc_tls.error_msg, parked_error, sizeof parked_error);
        __btrc_tls.error_pending = 1;
    }
    if (!prev_draining && __btrc_tls.arc_topology_depth == 0)
        __btrc_arc_drain_deferred(0);
    return 0;
#else
    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acquire)) {
        fprintf(stderr, "btrc: ARC operation after shutdown\n");
        exit(1);
    }
    __btrc_arc_header* header = __btrc_arc_header_of(object);
    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(object, type);
    if (!runtime_type || !runtime_type->destroy) {
        fprintf(stderr, "btrc: untyped managed release\n");
        exit(1);
    }
    __btrc_arc_validate_unlocked(object);
    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {
        fprintf(stderr, "btrc: release of non-live managed object\n");
        exit(1);
    }
#ifdef BTRC_SINGLE_THREADED
    int prev_rc = header->rc--;
#else
    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_acq_rel);
#endif
    if (prev_rc != 1) {
        fprintf(stderr, prev_rc <= 0
                ? "btrc: reference count underflow\n"
                : "btrc: stack-promoted object retained past frame exit\n");
        exit(1);
    }
    if (__BTRC_AL(&header->edge_rc, memory_order_acquire) != 0
            || header->incoming != NULL) {
        fprintf(stderr, "btrc: terminal object retained an incoming edge\n");
        exit(1);
    }
    if (__BTRC_AL(&header->in_suspects, memory_order_acquire)) {
        __btrc_arc_suspect_lock();
        __btrc_forget_suspect(object);
        __btrc_arc_suspect_unlock();
    }
    int suppress_hook = header->suppress_hook;
    header->suppress_hook = 0;
    __BTRC_AS(&header->live_witness, NULL, memory_order_relaxed);
    __BTRC_AS(&header->state, __BTRC_ARC_DESTROYING, memory_order_release);
#ifndef BTRC_SINGLE_THREADED
    for (unsigned int spins = 0u; atomic_load_explicit(&header->pin_lock, memory_order_acquire) != 0u;)
        __btrc_arc_lock_backoff(&spins);
#endif
    char parked_error[sizeof __btrc_tls.error_msg];
    int has_parked = __btrc_tls.error_pending;
    parked_error[0] = '\0';
    if (has_parked) {
        memcpy(parked_error, __btrc_tls.error_msg, sizeof parked_error);
        __btrc_tls.error_pending = 0;
    }
    int prev_draining = __btrc_tls.arc_draining;
#ifndef BTRC_SINGLE_THREADED
    size_t stripe = 0;
#endif
    if (!prev_draining) {
#ifndef BTRC_SINGLE_THREADED
        stripe = __btrc_arc_my_stripe();
        atomic_fetch_add_explicit(
            &__btrc_arc_shared.stripes[stripe].drains, 1, memory_order_relaxed);
#endif
        __btrc_tls.arc_draining = 1;
    }
    if (runtime_type->hook && !suppress_hook)
        (void)runtime_type->guard(runtime_type->hook, object, NULL, 0);
    runtime_type->destroy(object);
    if (__btrc_tls.error_pending)
        __btrc_arc_raise_unlocked(runtime_type, __btrc_tls.error_msg);
    if (!prev_draining) {
        __btrc_tls.arc_draining = 0;
#ifndef BTRC_SINGLE_THREADED
        if (atomic_fetch_sub_explicit(
                &__btrc_arc_shared.stripes[stripe].drains, 1, memory_order_release) <= 0) {
            fprintf(stderr, "btrc: invalid ARC drain count\n");
            exit(1);
        }
#endif
    }
    if (has_parked) {
        memcpy(__btrc_tls.error_msg, parked_error, sizeof parked_error);
        __btrc_tls.error_pending = 1;
    }
    if (!prev_draining && __btrc_tls.arc_topology_depth == 0)
        __btrc_arc_drain_deferred(0);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_arc_release_stack */
