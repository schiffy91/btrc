/* btrc-runtime-helper:begin __btrc_string_registry */
#define __BTRC_STRING_SHARD_COUNT 256
#define __BTRC_STRING_INLINE_BUCKETS 8

typedef struct __btrc_string_entry {
    char* value;
    size_t references;
    /* Byte length, cached by the first length query of a long string (0 =
     * not yet measured). Strings are immutable once published, so the cache
     * never goes stale; it turns every substring, length and index query on
     * a large text from a strlen of the whole text into a table lookup. */
    size_t length;
    struct __btrc_string_entry* next;
} __btrc_string_entry;

typedef struct __btrc_string_shard {
    __btrc_string_entry** buckets;
    size_t bucket_count;
    __btrc_string_entry* inline_buckets[__BTRC_STRING_INLINE_BUCKETS];
} __btrc_string_shard;

#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static __btrc_string_shard __btrc_string_shards[__BTRC_STRING_SHARD_COUNT];
#endif
/* btrc-runtime-helper:end __btrc_string_registry */
/* btrc-runtime-helper:begin __btrc_string_registry_lock_state */
#ifndef __BTRC_STRING_SHARD_COUNT
#define __BTRC_STRING_SHARD_COUNT 256
#endif
#ifdef BTRC_SINGLE_THREADED
typedef struct __btrc_string_shard_lock {
    size_t count;
} __btrc_string_shard_lock;

#ifdef BTRC_BATCH_FAST_RUNTIME
#define __BTRC_FAST_SLAB_SHIFT 20u
#define __BTRC_FAST_SLAB_SIZE ((size_t)1u << __BTRC_FAST_SLAB_SHIFT)
#define __BTRC_FAST_SLAB_MASK (~((uintptr_t)__BTRC_FAST_SLAB_SIZE - 1u))
#define __BTRC_FAST_SLAB_CLASSES 8u
#define __BTRC_FAST_SLAB_INLINE_CAP 2048u

typedef struct __btrc_fast_str_hdr {
    union {
        struct {
            unsigned int rc;
            unsigned int length;
        } meta;
        void* next;
    } u;
    unsigned int cls;
    unsigned int pad;
} __btrc_fast_str_hdr;

typedef struct __btrc_fast_large_slot {
    char* value;
    unsigned int rc;
    unsigned int length;
} __btrc_fast_large_slot;

typedef struct __btrc_fast_str_state {
    uintptr_t* slab_bases;
    size_t slab_cap;
    size_t slab_count;
    uintptr_t slab_min;
    uintptr_t slab_max;
    uintptr_t inline_slabs[__BTRC_FAST_SLAB_INLINE_CAP];
    void* freelists[__BTRC_FAST_SLAB_CLASSES];
    char* bump_cur[__BTRC_FAST_SLAB_CLASSES];
    char* bump_end[__BTRC_FAST_SLAB_CLASSES];
    __btrc_fast_large_slot* large;
    size_t large_cap;
    size_t large_count;
    uintptr_t large_min;
    uintptr_t large_max;
} __btrc_fast_str_state;

static __btrc_fast_str_state __btrc_fast_str;
#else
static __btrc_string_shard_lock __btrc_string_shard_locks[__BTRC_STRING_SHARD_COUNT];
#endif
#define __BTRC_STR_LOAD(p, mo) (*(p))
#define __BTRC_STR_STORE(p, v, mo) ((void)(*(p) = (v)))
#else
typedef struct __btrc_string_shard_lock {
    _Alignas(128) _Atomic int word;
    _Atomic size_t count;
} __btrc_string_shard_lock;

static __btrc_string_shard_lock __btrc_string_shard_locks[__BTRC_STRING_SHARD_COUNT];
#define __BTRC_STR_LOAD(p, mo) atomic_load_explicit((p), (mo))
#define __BTRC_STR_STORE(p, v, mo) atomic_store_explicit((p), (v), (mo))
#endif
/* btrc-runtime-helper:end __btrc_string_registry_lock_state */
/* btrc-runtime-helper:begin __btrc_string_registry_lock */
/* The address bounds belong with the lock: every helper that reads them
 * takes it, and a program that roots only the lock state leaves them out. */
#ifdef BTRC_SINGLE_THREADED
#ifndef BTRC_BATCH_FAST_RUNTIME
static uintptr_t __btrc_string_addr_bounds[2];
#endif
#else
static _Atomic uintptr_t __btrc_string_addr_bounds[2];
#endif
#ifdef BTRC_SINGLE_THREADED
#define __btrc_string_lock_relax() ((void)0)
#ifdef BTRC_BATCH_FAST_RUNTIME
#define __btrc_string_shard_acquire(shard) ((void)(shard))
#else
#define __btrc_string_shard_acquire(shard) ((void)(shard), (void)__btrc_string_addr_bounds)
#endif
#define __btrc_string_shard_release(shard) ((void)(shard))
#else
static inline void __btrc_string_lock_relax(void) {
#if defined(__aarch64__) || defined(__arm__)
    __asm__ __volatile__("yield" ::: "memory");
#elif (defined(__x86_64__) || defined(__i386__)) && (defined(__GNUC__) || defined(__clang__))
    __asm__ __volatile__("pause" ::: "memory");
#else
    atomic_signal_fence(memory_order_seq_cst);
#endif
}

static inline void __btrc_string_shard_acquire(size_t shard) {
    (void)__btrc_string_addr_bounds;
    _Atomic int* word = &__btrc_string_shard_locks[shard].word;
    for (;;) {
        if (!atomic_exchange_explicit(word, 1, memory_order_acquire))
            return;
        while (atomic_load_explicit(word, memory_order_relaxed))
            __btrc_string_lock_relax();
    }
}

static inline void __btrc_string_shard_release(size_t shard) {
    atomic_store_explicit(
        &__btrc_string_shard_locks[shard].word, 0, memory_order_release);
}
#endif
/* btrc-runtime-helper:end __btrc_string_registry_lock */
/* btrc-runtime-helper:begin __btrc_string_registry_hash */
/* A string's bucket within its shard. Bits 6 to 13 of the mixed pointer pick
 * the shard (__btrc_string_shard_index), so every string in a shard shares
 * them; the bucket comes from the bits above them. Taken from the low bits, it
 * left a shard only 64 usable buckets until it had more than 16,384. */
#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)
static inline size_t __btrc_string_hash(const char* value, size_t buckets) {
    uintptr_t bits = (uintptr_t)(const void*)value;
    bits ^= bits >> 17;
    bits *= (uintptr_t)0xed5ad4bbU;
    bits ^= bits >> 11;
    return (size_t)((bits >> 14) & ((uintptr_t)buckets - 1));
}
#endif
/* btrc-runtime-helper:end __btrc_string_registry_hash */
/* btrc-runtime-helper:begin __btrc_string_registry_slot */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline size_t __btrc_fast_ptr_hash(const void* ptr) {
    uintptr_t bits = (uintptr_t)ptr;
    bits ^= bits >> 17;
    bits *= (uintptr_t)0xed5ad4bbU;
    bits ^= bits >> 11;
    return (size_t)bits;
}

static inline int __btrc_fast_str_in_slab(const void* ptr) {
    uintptr_t addr = (uintptr_t)ptr;
    uintptr_t base = addr & __BTRC_FAST_SLAB_MASK;
    if (!__btrc_fast_str.slab_count || base < __btrc_fast_str.slab_min
            || base > __btrc_fast_str.slab_max
            || addr < base + sizeof(__btrc_fast_str_hdr))
        return 0;
    uintptr_t* table = __btrc_fast_str.slab_bases
        ? __btrc_fast_str.slab_bases : __btrc_fast_str.inline_slabs;
    size_t mask = (__btrc_fast_str.slab_bases
        ? __btrc_fast_str.slab_cap : (size_t)__BTRC_FAST_SLAB_INLINE_CAP) - 1u;
    size_t slot = (size_t)(((base >> __BTRC_FAST_SLAB_SHIFT) * (uintptr_t)2654435761u) & mask);
    for (;;) {
        uintptr_t entry = table[slot];
        if (entry == base) return 1;
        if (entry == 0) return 0;
        slot = (slot + 1u) & mask;
    }
}

/* The header in front of a slab string. Whether a string lives in a slab is
 * a run-time fact, so once GCC inlines a caller that passes a literal it
 * still compiles the slab branch, and at -O2 it rejects `literal - 1` there
 * (-Warray-bounds). Stepping back through an integer address keeps that
 * unreachable branch free of pointer arithmetic on the literal. */
static inline __btrc_fast_str_hdr* __btrc_fast_str_header(const void* value) {
    return (__btrc_fast_str_hdr*)((uintptr_t)value - sizeof(__btrc_fast_str_hdr));
}

static inline __btrc_fast_large_slot* __btrc_fast_large_find(const char* value) {
    if (__btrc_fast_str.large_count == 0) return NULL;
    uintptr_t addr = (uintptr_t)(const void*)value;
    if (addr < __btrc_fast_str.large_min || addr > __btrc_fast_str.large_max) return NULL;
    size_t mask = __btrc_fast_str.large_cap - 1u;
    size_t slot = __btrc_fast_ptr_hash(value) & mask;
    for (;;) {
        __btrc_fast_large_slot* entry = &__btrc_fast_str.large[slot];
        if (entry->value == value) return entry;
        if (!entry->value) return NULL;
        slot = (slot + 1u) & mask;
    }
}
#else
static inline size_t __btrc_string_shard_index(const char* value) {
    uintptr_t bits = (uintptr_t)(const void*)value;
    bits ^= bits >> 17;
    bits *= (uintptr_t)0xed5ad4bbU;
    bits ^= bits >> 11;
    return (size_t)((bits >> 6) & (__BTRC_STRING_SHARD_COUNT - 1));
}

static inline __btrc_string_entry** __btrc_string_slot(const char* value) {
    size_t shard_index = __btrc_string_shard_index(value);
    __btrc_string_shard* shard = &__btrc_string_shards[shard_index];
    size_t bucket_count = shard->buckets ? shard->bucket_count : __BTRC_STRING_INLINE_BUCKETS;
    __btrc_string_entry** buckets = shard->buckets ? shard->buckets : shard->inline_buckets;
    size_t index = __btrc_string_hash(value, bucket_count);
    __btrc_string_entry** slot = &buckets[index];
    while (*slot && (*slot)->value != value) slot = &(*slot)->next;
    return slot;
}
#endif
/* btrc-runtime-helper:end __btrc_string_registry_slot */
/* btrc-runtime-helper:begin __btrc_string_registry_count */
/* Per-shard live string counts live in __btrc_string_shard_locks[shard].count. */
/* btrc-runtime-helper:end __btrc_string_registry_count */
/* btrc-runtime-helper:begin __btrc_string_registry_resize */
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
static inline void __btrc_fast_slab_register(uintptr_t base) {
    uintptr_t* table = __btrc_fast_str.slab_bases
        ? __btrc_fast_str.slab_bases : __btrc_fast_str.inline_slabs;
    size_t cap = __btrc_fast_str.slab_bases
        ? __btrc_fast_str.slab_cap : (size_t)__BTRC_FAST_SLAB_INLINE_CAP;
    if (__btrc_fast_str.slab_count * 2u >= cap) {
        size_t new_cap = cap * 2u;
        uintptr_t* grown = (uintptr_t*)__btrc_safe_calloc(new_cap, sizeof(uintptr_t));
        size_t new_mask = new_cap - 1u;
        for (size_t i = 0; i < cap; i++) {
            uintptr_t b = table[i];
            if (!b) continue;
            size_t s = (size_t)(((b >> __BTRC_FAST_SLAB_SHIFT) * (uintptr_t)2654435761u) & new_mask);
            while (grown[s]) s = (s + 1u) & new_mask;
            grown[s] = b;
        }
        if (__btrc_fast_str.slab_bases) free(__btrc_fast_str.slab_bases);
        __btrc_fast_str.slab_bases = grown;
        __btrc_fast_str.slab_cap = new_cap;
        table = grown;
        cap = new_cap;
    }
    size_t mask = cap - 1u;
    size_t slot = (size_t)(((base >> __BTRC_FAST_SLAB_SHIFT) * (uintptr_t)2654435761u) & mask);
    while (table[slot]) slot = (slot + 1u) & mask;
    table[slot] = base;
    if (__btrc_fast_str.slab_count == 0) {
        __btrc_fast_str.slab_min = base;
        __btrc_fast_str.slab_max = base;
    } else {
        if (base < __btrc_fast_str.slab_min) __btrc_fast_str.slab_min = base;
        if (base > __btrc_fast_str.slab_max) __btrc_fast_str.slab_max = base;
    }
    __btrc_fast_str.slab_count++;
}

static inline void __btrc_fast_large_grow(void) {
    size_t old_cap = __btrc_fast_str.large_cap;
    size_t new_cap = old_cap ? old_cap * 2u : 1024u;
    __btrc_fast_large_slot* grown = (__btrc_fast_large_slot*)
        __btrc_safe_calloc(new_cap, sizeof(__btrc_fast_large_slot));
    size_t mask = new_cap - 1u;
    for (size_t i = 0; i < old_cap; i++) {
        __btrc_fast_large_slot entry = __btrc_fast_str.large[i];
        if (!entry.value) continue;
        size_t slot = __btrc_fast_ptr_hash(entry.value) & mask;
        while (grown[slot].value) slot = (slot + 1u) & mask;
        grown[slot] = entry;
    }
    free(__btrc_fast_str.large);
    __btrc_fast_str.large = grown;
    __btrc_fast_str.large_cap = new_cap;
}

static inline char* __btrc_fast_large_adopt(char* value, unsigned int known_len) {
    if (!value) return NULL;
    if (__btrc_fast_str.large_cap == 0
            || __btrc_fast_str.large_count * 4u >= __btrc_fast_str.large_cap * 3u)
        __btrc_fast_large_grow();
    size_t mask = __btrc_fast_str.large_cap - 1u;
    size_t slot = __btrc_fast_ptr_hash(value) & mask;
    for (;;) {
        __btrc_fast_large_slot* entry = &__btrc_fast_str.large[slot];
        if (entry->value == value) return value;
        if (!entry->value) {
            entry->value = value;
            entry->rc = 1u;
            entry->length = known_len;
            uintptr_t addr = (uintptr_t)(const void*)value;
            if (__btrc_fast_str.large_count == 0) {
                __btrc_fast_str.large_min = addr;
                __btrc_fast_str.large_max = addr;
            } else {
                if (addr < __btrc_fast_str.large_min) __btrc_fast_str.large_min = addr;
                if (addr > __btrc_fast_str.large_max) __btrc_fast_str.large_max = addr;
            }
            __btrc_fast_str.large_count++;
            return value;
        }
        slot = (slot + 1u) & mask;
    }
}

static inline char* __btrc_fast_slab_alloc(int length) {
    size_t need = (size_t)length + 1u + sizeof(__btrc_fast_str_hdr);
    unsigned int cls = 0u;
    size_t block = 32u;
    while (block < need) { block <<= 1; cls++; }
    __btrc_fast_str_hdr* hdr = (__btrc_fast_str_hdr*)__btrc_fast_str.freelists[cls];
    if (hdr) {
        __btrc_fast_str.freelists[cls] = hdr->u.next;
    } else {
        char* cur = __btrc_fast_str.bump_cur[cls];
        if (cur == NULL || cur + block > __btrc_fast_str.bump_end[cls]) {
            void* raw = malloc(__BTRC_FAST_SLAB_SIZE * 2u);
            if (!raw) {
                fprintf(stderr, "btrc: out of memory (string slab)\n");
                exit(1);
            }
            uintptr_t base = ((uintptr_t)raw + (uintptr_t)__BTRC_FAST_SLAB_SIZE - 1u)
                & __BTRC_FAST_SLAB_MASK;
            __btrc_fast_slab_register(base);
            cur = (char*)base;
            __btrc_fast_str.bump_end[cls] = cur + __BTRC_FAST_SLAB_SIZE;
        }
        hdr = (__btrc_fast_str_hdr*)(void*)cur;
        __btrc_fast_str.bump_cur[cls] = cur + block;
    }
    hdr->u.meta.rc = 1u;
    hdr->u.meta.length = length >= 64 ? (unsigned int)length : 0xFFFFFFFFu;
    hdr->cls = cls;
    hdr->pad = 0u;
    char* out = (char*)(hdr + 1);
    out[length] = '\0';
    return out;
}
#else
static inline void __btrc_string_shard_resize(size_t shard_index, size_t capacity) {
    __btrc_string_shard* shard = &__btrc_string_shards[shard_index];
    size_t old_capacity = shard->buckets ? shard->bucket_count : __BTRC_STRING_INLINE_BUCKETS;
    __btrc_string_entry** old_buckets = shard->buckets ? shard->buckets : shard->inline_buckets;
    __btrc_string_entry** buckets = (__btrc_string_entry**)
        __btrc_safe_calloc(capacity, sizeof(__btrc_string_entry*));
    for (size_t index = 0; index < old_capacity; index++) {
        __btrc_string_entry* entry = old_buckets[index];
        while (entry) {
            __btrc_string_entry* next = entry->next;
            size_t target = __btrc_string_hash(entry->value, capacity);
            entry->next = buckets[target];
            buckets[target] = entry;
            entry = next;
        }
    }
    if (old_buckets == shard->inline_buckets) {
        memset(shard->inline_buckets, 0, sizeof(shard->inline_buckets));
    } else {
        free(old_buckets);
    }
    shard->buckets = buckets;
    shard->bucket_count = capacity;
}
#endif
/* btrc-runtime-helper:end __btrc_string_registry_resize */
/* btrc-runtime-helper:begin __btrc_string_adopt */
static inline char* __btrc_string_adopt(char* value) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    (void)__btrc_safe_realloc;
    if (!value) return NULL;
    if (__btrc_fast_str_in_slab(value)) return value;
    size_t len = strlen(value);
    if (len <= 4079u) {
        char* slab = __btrc_fast_slab_alloc((int)len);
        if (len > 0u) memcpy(slab, value, len);
        free(value);
        return slab;
    }
    return __btrc_fast_large_adopt(value, (unsigned int)len);
#else
    if (!value) return NULL;
    __btrc_string_entry* candidate = (__btrc_string_entry*)
        __btrc_safe_realloc(NULL, sizeof(__btrc_string_entry));
    candidate->value = value;
    candidate->references = 1;
    candidate->length = 0;
    candidate->next = NULL;

    size_t shard_index = __btrc_string_shard_index(value);
    __btrc_string_shard* shard = &__btrc_string_shards[shard_index];
    __btrc_string_shard_acquire(shard_index);
    __btrc_string_entry** slot = __btrc_string_slot(value);
    if (*slot) {
        __btrc_string_shard_release(shard_index);
        free(candidate);
        return value;
    }
    size_t bucket_count = shard->buckets ? shard->bucket_count : __BTRC_STRING_INLINE_BUCKETS;
    size_t count = __BTRC_STR_LOAD(
        &__btrc_string_shard_locks[shard_index].count, memory_order_relaxed);
    if (count >= bucket_count - bucket_count / 4) {
        if (bucket_count > SIZE_MAX / 2) {
            __btrc_string_shard_release(shard_index);
            fprintf(stderr, "btrc: string registry overflow\n");
            exit(1);
        }
        __btrc_string_shard_resize(shard_index, bucket_count * 2);
        slot = __btrc_string_slot(value);
    }
    candidate->next = *slot;
    *slot = candidate;
    uintptr_t addr = (uintptr_t)(const void*)value;
    uintptr_t inv = ~addr;
#ifdef BTRC_SINGLE_THREADED
    if (addr > __btrc_string_addr_bounds[0]) __btrc_string_addr_bounds[0] = addr;
    if (inv > __btrc_string_addr_bounds[1]) __btrc_string_addr_bounds[1] = inv;
#else
    uintptr_t cur_max = atomic_load_explicit(&__btrc_string_addr_bounds[0], memory_order_relaxed);
    while (addr > cur_max && !atomic_compare_exchange_weak_explicit(
            &__btrc_string_addr_bounds[0], &cur_max, addr,
            memory_order_release, memory_order_relaxed)) {}
    uintptr_t cur_inv = atomic_load_explicit(&__btrc_string_addr_bounds[1], memory_order_relaxed);
    while (inv > cur_inv && !atomic_compare_exchange_weak_explicit(
            &__btrc_string_addr_bounds[1], &cur_inv, inv,
            memory_order_release, memory_order_relaxed)) {}
#endif
    __BTRC_STR_STORE(
        &__btrc_string_shard_locks[shard_index].count, count + 1, memory_order_release);
    __btrc_string_shard_release(shard_index);
    return value;
#endif
}
/* btrc-runtime-helper:end __btrc_string_adopt */
/* btrc-runtime-helper:begin __btrc_string_retain */
static inline char* __btrc_string_retain(const char* value) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    if (!value) return NULL;
    if (__btrc_fast_str_in_slab(value)) {
        __btrc_fast_str_hdr* hdr = __btrc_fast_str_header(value);
        hdr->u.meta.rc++;
        return (char*)value;
    }
    __btrc_fast_large_slot* entry = __btrc_fast_large_find(value);
    if (entry) entry->rc++;
    return (char*)value;
#else
    if (!value) return NULL;
    uintptr_t addr = (uintptr_t)(const void*)value;
    if (addr > __BTRC_STR_LOAD(&__btrc_string_addr_bounds[0], memory_order_acquire)
            || (~addr) > __BTRC_STR_LOAD(&__btrc_string_addr_bounds[1], memory_order_acquire))
        return (char*)value;
    size_t shard_index = __btrc_string_shard_index(value);
    if (__BTRC_STR_LOAD(
            &__btrc_string_shard_locks[shard_index].count, memory_order_acquire) == 0)
        return (char*)value;
    __btrc_string_shard_acquire(shard_index);
    __btrc_string_entry* entry = *__btrc_string_slot(value);
    if (entry) {
        if (entry->references == SIZE_MAX) {
            __btrc_string_shard_release(shard_index);
            fprintf(stderr, "btrc: string reference overflow\n");
            exit(1);
        }
        entry->references++;
    }
    __btrc_string_shard_release(shard_index);
    return (char*)value;
#endif
}
/* btrc-runtime-helper:end __btrc_string_retain */
/* btrc-runtime-helper:begin __btrc_string_release */
static inline void __btrc_string_release(const char* value) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    if (!value) return;
    if (__btrc_fast_str_in_slab(value)) {
        __btrc_fast_str_hdr* hdr = __btrc_fast_str_header(value);
        if (--hdr->u.meta.rc == 0u) {
            unsigned int cls = hdr->cls;
            hdr->u.next = __btrc_fast_str.freelists[cls];
            __btrc_fast_str.freelists[cls] = (void*)hdr;
        }
        return;
    }
    if (__btrc_fast_str.large_count == 0) return;
    uintptr_t addr = (uintptr_t)(const void*)value;
    if (addr < __btrc_fast_str.large_min || addr > __btrc_fast_str.large_max) return;
    size_t mask = __btrc_fast_str.large_cap - 1u;
    size_t hole = __btrc_fast_ptr_hash(value) & mask;
    for (;;) {
        __btrc_fast_large_slot* entry = &__btrc_fast_str.large[hole];
        if (!entry->value) return;
        /* Compared as addresses: equal pointers would let GCC, inlining a
         * caller that releases a literal, treat the slot's string as that
         * literal and reject the free below (-Wfree-nonheap-object). */
        if ((uintptr_t)(const void*)entry->value == addr) {
            if (entry->rc > 1u) {
                entry->rc--;
                return;
            }
            char* to_free = entry->value;
            entry->value = NULL;
            __btrc_fast_str.large_count--;
            size_t scan = (hole + 1u) & mask;
            while (__btrc_fast_str.large[scan].value) {
                __btrc_fast_large_slot moved = __btrc_fast_str.large[scan];
                size_t ideal = __btrc_fast_ptr_hash(moved.value) & mask;
                if (((scan - ideal) & mask) >= ((scan - hole) & mask)) {
                    __btrc_fast_str.large[hole] = moved;
                    __btrc_fast_str.large[scan].value = NULL;
                    hole = scan;
                }
                scan = (scan + 1u) & mask;
            }
            free(to_free);
            return;
        }
        hole = (hole + 1u) & mask;
    }
#else
    if (!value) return;
    uintptr_t addr = (uintptr_t)(const void*)value;
    if (addr > __BTRC_STR_LOAD(&__btrc_string_addr_bounds[0], memory_order_acquire)
            || (~addr) > __BTRC_STR_LOAD(&__btrc_string_addr_bounds[1], memory_order_acquire))
        return;
    size_t shard_index = __btrc_string_shard_index(value);
    if (__BTRC_STR_LOAD(
            &__btrc_string_shard_locks[shard_index].count, memory_order_acquire) == 0)
        return;
    __btrc_string_entry* removed = NULL;
    __btrc_string_entry** retired_buckets = NULL;
    __btrc_string_shard* shard = &__btrc_string_shards[shard_index];
    __btrc_string_shard_acquire(shard_index);
    __btrc_string_entry** slot = __btrc_string_slot(value);
    __btrc_string_entry* entry = *slot;
    if (entry && entry->references > 1) {
        entry->references--;
    } else if (entry) {
        *slot = entry->next;
        removed = entry;
        size_t next_count = __BTRC_STR_LOAD(
            &__btrc_string_shard_locks[shard_index].count, memory_order_relaxed) - 1;
        __BTRC_STR_STORE(
            &__btrc_string_shard_locks[shard_index].count, next_count, memory_order_release);
        if (next_count == 0 && shard->buckets != NULL) {
            retired_buckets = shard->buckets;
            shard->buckets = NULL;
            shard->bucket_count = 0;
            memset(shard->inline_buckets, 0, sizeof(shard->inline_buckets));
        }
    }
    __btrc_string_shard_release(shard_index);
    if (removed) {
        free(removed->value);
        free(removed);
    }
    free(retired_buckets);
#endif
}
/* btrc-runtime-helper:end __btrc_string_release */
/* btrc-runtime-helper:begin __btrc_string_live_count */
static inline size_t __btrc_string_live_count(void) {
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    return __btrc_fast_str.large_count;
#else
    size_t result = 0;
    for (size_t i = 0; i < __BTRC_STRING_SHARD_COUNT; i++) {
        result += __BTRC_STR_LOAD(
            &__btrc_string_shard_locks[i].count, memory_order_acquire);
    }
    return result;
#endif
}
/* btrc-runtime-helper:end __btrc_string_live_count */
/* btrc-runtime-helper:begin __btrc_string_or_empty */
static inline const char* __btrc_string_or_empty(const char* s) {
    return s ? s : "";
}
/* btrc-runtime-helper:end __btrc_string_or_empty */
/* btrc-runtime-helper:begin __btrc_string_length */
static inline int __btrc_string_length(const char* s) {
    if (!s) return 0;
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    if (__btrc_fast_str_in_slab(s)) {
        const __btrc_fast_str_hdr* hdr = __btrc_fast_str_header(s);
        if (hdr->u.meta.length != 0xFFFFFFFFu) return (int)hdr->u.meta.length;
        return (int)strlen(s);
    }
    size_t length = 0;
    while (length < 64 && s[length] != '\0') length++;
    if (length >= 64) {
        /* The tail is read through an integer address for the reason given
         * at __btrc_fast_str_header: for a literal shorter than 64 bytes GCC
         * keeps this branch and reports `s + 64` as past the literal
         * (-Warray-bounds). */
        const char* tail = (const char*)((uintptr_t)(const void*)s + (uintptr_t)64u);
        __btrc_fast_large_slot* entry = __btrc_fast_large_find(s);
        if (entry) {
            if (entry->length == 0xFFFFFFFFu) {
                size_t full = 64 + strlen(tail);
                if (full > (size_t)INT_MAX) {
                    fprintf(stderr, "btrc: string length overflow\n"); exit(1);
                }
                entry->length = (unsigned int)full;
            }
            return (int)entry->length;
        }
        length = 64 + strlen(tail);
    }
    if (length > (size_t)INT_MAX) {
        fprintf(stderr, "btrc: string length overflow\n"); exit(1);
    }
    return (int)length;
#else
    /* Short strings are measured directly. A long tracked string is measured
     * once and the answer kept on its registry entry, so a lexer or a line
     * splitter walking a large text stays linear. */
    size_t length = 0;
    while (length < 64 && s[length] != '\0') length++;
    if (length >= 64) {
        length = 0;
        uintptr_t addr = (uintptr_t)(const void*)s;
        if (addr <= __BTRC_STR_LOAD(&__btrc_string_addr_bounds[0], memory_order_acquire)
                && (~addr) <= __BTRC_STR_LOAD(&__btrc_string_addr_bounds[1], memory_order_acquire)) {
            size_t shard_index = __btrc_string_shard_index(s);
            if (__BTRC_STR_LOAD(
                    &__btrc_string_shard_locks[shard_index].count, memory_order_acquire) != 0) {
                __btrc_string_shard_acquire(shard_index);
                __btrc_string_entry* entry = *__btrc_string_slot(s);
                if (entry) {
                    if (entry->length == 0) entry->length = strlen(s);
                    length = entry->length;
                }
                __btrc_string_shard_release(shard_index);
            }
        }
        if (length == 0) length = strlen(s);
    }
    if (length > (size_t)INT_MAX) {
        fprintf(stderr, "btrc: string length overflow\n"); exit(1);
    }
    return (int)length;
#endif
}
/* btrc-runtime-helper:end __btrc_string_length */
/* btrc-runtime-helper:begin __btrc_string_alloc */
static inline char* __btrc_string_alloc(int length) {
    if (length < 0) {
        fprintf(stderr, "btrc: negative string allocation\n"); exit(1);
    }
#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)
    if (length <= 4079) return __btrc_fast_slab_alloc(length);
    char* result = (char*)__btrc_safe_realloc(NULL, (size_t)length + 1);
    result[length] = '\0';
    return __btrc_fast_large_adopt(result, (unsigned int)length);
#else
    char* result = (char*)__btrc_safe_realloc(
        NULL, (size_t)length + 1);
    result[length] = '\0';
    char* adopted = __btrc_string_adopt(result);
    if (!adopted) {
        fprintf(stderr, "btrc: string allocation adoption failed\n"); exit(1);
    }
    return adopted;
#endif
}
/* btrc-runtime-helper:end __btrc_string_alloc */
/* btrc-runtime-helper:begin __btrc_ascii_upper */
static inline char __btrc_ascii_upper(char value) {
    unsigned char byte = (unsigned char)value;
    return (byte >= 'a' && byte <= 'z') ? (char)(byte - 'a' + 'A') : value;
}
/* btrc-runtime-helper:end __btrc_ascii_upper */
/* btrc-runtime-helper:begin __btrc_ascii_lower */
static inline char __btrc_ascii_lower(char value) {
    unsigned char byte = (unsigned char)value;
    return (byte >= 'A' && byte <= 'Z') ? (char)(byte - 'A' + 'a') : value;
}
/* btrc-runtime-helper:end __btrc_ascii_lower */
/* btrc-runtime-helper:begin __btrc_ascii_space */
static inline bool __btrc_ascii_space(char value) {
    unsigned char byte = (unsigned char)value;
    return byte == ' ' || (byte >= '\t' && byte <= '\r');
}
/* btrc-runtime-helper:end __btrc_ascii_space */
/* btrc-runtime-helper:begin __btrc_substring */
static inline char* __btrc_substring(const char* s, int start, int len) {
    if (!s) return __btrc_string_alloc(0);
    int slen = __btrc_string_length(s);
    if (start < 0) start = 0;
    if (start > slen) start = slen;
    if (len < 0) len = 0;
    if (len > slen - start) len = slen - start;
    char* result = __btrc_string_alloc(len);
    /* The source is an integer address for the reason given at
     * __btrc_fast_str_header: for a literal, GCC keeps the slab branch of
     * __btrc_string_length, where the length is unknown, and then reports
     * this copy as reading past the literal (-Wstringop-overread). */
    const char* from = (const char*)((uintptr_t)(const void*)s + (uintptr_t)start);
    memcpy(result, from, (size_t)len);
    return result;
}
/* btrc-runtime-helper:end __btrc_substring */
/* btrc-runtime-helper:begin __btrc_trim */
static inline char* __btrc_trim(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int slen = __btrc_string_length(s);
    int start = 0;
    while (start < slen && __btrc_ascii_space(s[start])) start++;
    int end = slen;
    while (end > start && __btrc_ascii_space(s[end - 1])) end--;
    int length = end - start;
    char* result = __btrc_string_alloc(length);
    /* An integer address, as in __btrc_substring: GCC 16 otherwise reports
     * the copy as reading past a literal (-Warray-bounds). */
    const char* from = (const char*)((uintptr_t)(const void*)s + (uintptr_t)start);
    memcpy(result, from, (size_t)length);
    return result;
}
/* btrc-runtime-helper:end __btrc_trim */
/* btrc-runtime-helper:begin __btrc_toUpper */
static inline char* __btrc_toUpper(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    char* result = __btrc_string_alloc(len);
    for (int i = 0; i < len; i++) result[i] = __btrc_ascii_upper(s[i]);
    return result;
}
/* btrc-runtime-helper:end __btrc_toUpper */
/* btrc-runtime-helper:begin __btrc_toLower */
static inline char* __btrc_toLower(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    char* result = __btrc_string_alloc(len);
    for (int i = 0; i < len; i++) result[i] = __btrc_ascii_lower(s[i]);
    return result;
}
/* btrc-runtime-helper:end __btrc_toLower */
/* btrc-runtime-helper:begin __btrc_replace */
static inline char* __btrc_replace(const char* s, const char* old, const char* rep) {
    if (!s) return __btrc_string_alloc(0);
    if (!old || !old[0]) return __btrc_strdup(s);
    if (!rep) rep = "";
    int slen = __btrc_string_length(s);
    int oldlen = __btrc_string_length(old);
    int replen = __btrc_string_length(rep);
    int matches = 0;
    const char* scan = s;
    while ((scan = strstr(scan, old)) != NULL) { matches++; scan += oldlen; }
    long long total = (long long)slen
        + (long long)matches * ((long long)replen - (long long)oldlen);
    if (total < 0 || total > INT_MAX) {
        fprintf(stderr, "btrc: string replace overflow\n"); exit(1);
    }
    char* result = __btrc_string_alloc((int)total);
    const char* input = s;
    char* output = result;
    const char* found;
    while ((found = strstr(input, old)) != NULL) {
        size_t prefix = (size_t)(found - input);
        memcpy(output, input, prefix); output += prefix;
        memcpy(output, rep, (size_t)replen); output += replen;
        input = found + oldlen;
    }
    memcpy(output, input, strlen(input));
    return result;
}
/* btrc-runtime-helper:end __btrc_replace */
/* btrc-runtime-helper:begin __btrc_split */
static inline char** __btrc_split(const char* s, const char* delim) {
    if (!s || !delim) { char** r = (char**)__btrc_safe_realloc(NULL, sizeof(char*)); r[0] = NULL; return r; }
    int slen = __btrc_string_length(s);
    int dlen = __btrc_string_length(delim);
    if (dlen == 0) { fprintf(stderr, "Empty delimiter in split()\n"); exit(1); }
    int cap = 8;
    char** result = (char**)__btrc_safe_realloc(NULL, sizeof(char*) * (size_t)cap);
    int count = 0;
    const char* p = s;
    for (;;) {
        const char* found = strstr(p, delim);
        int offset = (int)(p - s);
        int seglen = found ? (int)(found - p) : slen - offset;
        if (count > INT_MAX - 2) { fprintf(stderr, "btrc: split result overflow\n"); exit(1); }
        if (count + 2 > cap) {
            if (cap > INT_MAX / 2
                    || (size_t)(cap * 2) > SIZE_MAX / sizeof(char*)) {
                fprintf(stderr, "btrc: split result overflow\n"); exit(1);
            }
            cap *= 2;
            result = (char**)__btrc_safe_realloc(
                result, sizeof(char*) * (size_t)cap);
        }
        result[count] = __btrc_string_alloc(seglen);
        memcpy(result[count], p, (size_t)seglen);
        count++;
        if (!found) break;
        p = found + dlen;
    }
    result[count] = NULL;
    return result;
}
/* btrc-runtime-helper:end __btrc_split */
/* btrc-runtime-helper:begin __btrc_repeat */
static inline char* __btrc_repeat(const char* s, int count) {
    if (!s) return __btrc_string_alloc(0);
    if (count <= 0) return __btrc_string_alloc(0);
    int slen = __btrc_string_length(s);
    if (slen == 0) return __btrc_string_alloc(0);
    if (slen > 0 && count > INT_MAX / slen) {
        fprintf(stderr, "btrc: string repeat overflow\n"); exit(1);
    }
    int total = slen * count;
    char* result = __btrc_string_alloc(total);
    for (int i = 0; i < count; i++)
        memcpy(result + (size_t)i * (size_t)slen, s, (size_t)slen);
    return result;
}
/* btrc-runtime-helper:end __btrc_repeat */
/* btrc-runtime-helper:begin __btrc_reverse */
static inline char* __btrc_reverse(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    char* result = __btrc_string_alloc(len);
    for (int i = 0; i < len; i++) result[i] = s[len - 1 - i];
    return result;
}
/* btrc-runtime-helper:end __btrc_reverse */
/* btrc-runtime-helper:begin __btrc_removePrefix */
static inline char* __btrc_removePrefix(const char* s, const char* prefix) {
    if (!s) return __btrc_string_alloc(0);
    if (!prefix) return __btrc_strdup(s);
    int slen = __btrc_string_length(s);
    int plen = __btrc_string_length(prefix);
    if (plen <= slen && memcmp(s, prefix, (size_t)plen) == 0) {
        int length = slen - plen;
        char* result = __btrc_string_alloc(length);
        memcpy(result, s + plen, (size_t)length);
        return result;
    }
    return __btrc_strdup(s);
}
/* btrc-runtime-helper:end __btrc_removePrefix */
/* btrc-runtime-helper:begin __btrc_removeSuffix */
static inline char* __btrc_removeSuffix(const char* s, const char* suffix) {
    if (!s) return __btrc_string_alloc(0);
    if (!suffix) return __btrc_strdup(s);
    int slen = __btrc_string_length(s);
    int suflen = __btrc_string_length(suffix);
    if (suflen <= slen
            && memcmp(s + slen - suflen, suffix, (size_t)suflen) == 0) {
        int length = slen - suflen;
        char* result = __btrc_string_alloc(length);
        memcpy(result, s, (size_t)length);
        return result;
    }
    return __btrc_strdup(s);
}
/* btrc-runtime-helper:end __btrc_removeSuffix */
/* btrc-runtime-helper:begin __btrc_capitalize */
static inline char* __btrc_capitalize(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    char* result = __btrc_string_alloc(len);
    for (int i = 0; i < len; i++) result[i] = __btrc_ascii_lower(s[i]);
    if (len > 0) result[0] = __btrc_ascii_upper(result[0]);
    return result;
}
/* btrc-runtime-helper:end __btrc_capitalize */
/* btrc-runtime-helper:begin __btrc_title */
static inline char* __btrc_title(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    char* result = __btrc_string_alloc(len);
    int cap_next = 1;
    for (int i = 0; i < len; i++) {
        if (__btrc_ascii_space(s[i])) { result[i] = s[i]; cap_next = 1; }
        else if (cap_next) { result[i] = __btrc_ascii_upper(s[i]); cap_next = 0; }
        else { result[i] = __btrc_ascii_lower(s[i]); }
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_title */
/* btrc-runtime-helper:begin __btrc_swapCase */
static inline char* __btrc_swapCase(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    char* result = __btrc_string_alloc(len);
    for (int i = 0; i < len; i++) {
        unsigned char byte = (unsigned char)s[i];
        if (byte >= 'A' && byte <= 'Z') result[i] = __btrc_ascii_lower(s[i]);
        else if (byte >= 'a' && byte <= 'z') result[i] = __btrc_ascii_upper(s[i]);
        else result[i] = s[i];
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_swapCase */
/* btrc-runtime-helper:begin __btrc_padLeft */
static inline char* __btrc_padLeft(const char* s, int width, char fill) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    int result_len = len >= width ? len : width;
    char* result = __btrc_string_alloc(result_len);
    int pad = result_len - len;
    memset(result, (unsigned char)fill, (size_t)pad);
    memcpy(result + pad, s, (size_t)len);
    return result;
}
/* btrc-runtime-helper:end __btrc_padLeft */
/* btrc-runtime-helper:begin __btrc_padRight */
static inline char* __btrc_padRight(const char* s, int width, char fill) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    int result_len = len >= width ? len : width;
    char* result = __btrc_string_alloc(result_len);
    memcpy(result, s, (size_t)len);
    memset(result + len, (unsigned char)fill, (size_t)(result_len - len));
    return result;
}
/* btrc-runtime-helper:end __btrc_padRight */
/* btrc-runtime-helper:begin __btrc_center */
static inline char* __btrc_center(const char* s, int width, char fill) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    int result_len = len >= width ? len : width;
    char* result = __btrc_string_alloc(result_len);
    int left = (result_len - len) / 2;
    int right = result_len - len - left;
    memset(result, (unsigned char)fill, (size_t)left);
    memcpy(result + left, s, (size_t)len);
    memset(result + left + len, (unsigned char)fill, (size_t)right);
    return result;
}
/* btrc-runtime-helper:end __btrc_center */
/* btrc-runtime-helper:begin __btrc_lstrip */
static inline char* __btrc_lstrip(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    int start = 0;
    while (start < len && __btrc_ascii_space(s[start])) start++;
    int result_len = len - start;
    char* result = __btrc_string_alloc(result_len);
    memcpy(result, s + start, (size_t)result_len);
    return result;
}
/* btrc-runtime-helper:end __btrc_lstrip */
/* btrc-runtime-helper:begin __btrc_rstrip */
static inline char* __btrc_rstrip(const char* s) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    while (len > 0 && __btrc_ascii_space(s[len - 1])) len--;
    char* result = __btrc_string_alloc(len);
    memcpy(result, s, (size_t)len);
    return result;
}
/* btrc-runtime-helper:end __btrc_rstrip */
/* btrc-runtime-helper:begin __btrc_zfill */
static inline char* __btrc_zfill(const char* s, int width) {
    if (!s) return __btrc_string_alloc(0);
    int len = __btrc_string_length(s);
    int result_len = len >= width ? len : width;
    char* result = __btrc_string_alloc(result_len);
    int start = (len > 0 && (s[0] == '-' || s[0] == '+')) ? 1 : 0;
    int pad = result_len - len;
    if (start) result[0] = s[0];
    memset(result + start, '0', (size_t)pad);
    memcpy(result + start + pad, s + start, (size_t)(len - start));
    return result;
}
/* btrc-runtime-helper:end __btrc_zfill */
/* btrc-runtime-helper:begin __btrc_strcat */
static inline char* __btrc_strcat(const char* a, const char* b) {
    if (!a && !b) return __btrc_string_alloc(0);
    if (!a) return __btrc_strdup(b);
    if (!b) return __btrc_strdup(a);
    int left_len = __btrc_string_length(a);
    int right_len = __btrc_string_length(b);
    if (right_len > INT_MAX - left_len) {
        fprintf(stderr, "btrc: string concatenation overflow\n"); exit(1);
    }
    int total = left_len + right_len;
    char* result = __btrc_string_alloc(total);
    memcpy(result, a, (size_t)left_len);
    memcpy(result + left_len, b, (size_t)right_len);
    return result;
}
/* btrc-runtime-helper:end __btrc_strcat */
/* btrc-runtime-helper:begin __btrc_charAt */
static inline char __btrc_charAt(const char* s, int idx) {
    if (!s) { fprintf(stderr, "String index on NULL\n"); exit(1); }
    int len = __btrc_string_length(s);
    if (idx < 0 || idx >= len) { fprintf(stderr, "String index out of bounds: %d (length %d)\n", idx, len); exit(1); }
    return s[idx];
}
/* btrc-runtime-helper:end __btrc_charAt */
/* btrc-runtime-helper:begin __btrc_indexOf */
static inline int __btrc_indexOf(const char* s, const char* sub) {
    if (!s || !sub) return -1;
    (void)__btrc_string_length(s);
    (void)__btrc_string_length(sub);
    const char* found = strstr(s, sub);
    return found ? (int)(found - s) : -1;
}
/* btrc-runtime-helper:end __btrc_indexOf */
/* btrc-runtime-helper:begin __btrc_lastIndexOf */
static inline int __btrc_lastIndexOf(const char* s, const char* sub) {
    if (!s || !sub) return -1;
    int slen = __btrc_string_length(s);
    int sublen = __btrc_string_length(sub);
    if (sublen == 0) return slen;
    for (int i = slen - sublen; i >= 0; i--) {
        if (memcmp(s + i, sub, (size_t)sublen) == 0) return i;
    }
    return -1;
}
/* btrc-runtime-helper:end __btrc_lastIndexOf */
/* btrc-runtime-helper:begin __btrc_isEmpty */
static inline bool __btrc_isEmpty(const char* s) {
    return !s || s[0] == '\0';
}
/* btrc-runtime-helper:end __btrc_isEmpty */
/* btrc-runtime-helper:begin __btrc_startsWith */
static inline bool __btrc_startsWith(const char* s, const char* prefix) {
    if (!s || !prefix) return false;
    int slen = __btrc_string_length(s);
    int prefix_len = __btrc_string_length(prefix);
    return prefix_len <= slen
        && memcmp(s, prefix, (size_t)prefix_len) == 0;
}
/* btrc-runtime-helper:end __btrc_startsWith */
/* btrc-runtime-helper:begin __btrc_endsWith */
static inline bool __btrc_endsWith(const char* s, const char* suffix) {
    if (!s || !suffix) return false;
    int slen = __btrc_string_length(s);
    int suffix_len = __btrc_string_length(suffix);
    return suffix_len <= slen
        && memcmp(s + slen - suffix_len, suffix, (size_t)suffix_len) == 0;
}
/* btrc-runtime-helper:end __btrc_endsWith */
/* btrc-runtime-helper:begin __btrc_strContains */
static inline bool __btrc_strContains(const char* s, const char* sub) {
    if (!s || !sub) return false;
    (void)__btrc_string_length(s);
    (void)__btrc_string_length(sub);
    return strstr(s, sub) != NULL;
}
/* btrc-runtime-helper:end __btrc_strContains */
/* btrc-runtime-helper:begin __btrc_count */
static inline int __btrc_count(const char* s, const char* sub) {
    if (!s || !sub) return 0;
    (void)__btrc_string_length(s);
    int sublen = __btrc_string_length(sub);
    if (sublen == 0) return 0;
    int count = 0;
    const char* cursor = s;
    while ((cursor = strstr(cursor, sub)) != NULL) {
        count++; cursor += sublen;
    }
    return count;
}
/* btrc-runtime-helper:end __btrc_count */
/* btrc-runtime-helper:begin __btrc_find */
static inline int __btrc_find(const char* s, const char* sub, int start) {
    if (!s || !sub) return -1;
    int len = __btrc_string_length(s);
    int sublen = __btrc_string_length(sub);
    if (start < 0) start = 0;
    if (start > len) return -1;
    if (sublen == 0) return start;
    /* The search starts back from the measured end, not forward from s. A
     * constant start past the end of a literal is already refused above, but
     * gcc cannot see that bound through the length helper, and `s + start`
     * would then make it report -Warray-bounds on that dead path. */
    const char* end = s + len;
    const char* found = strstr(end - (len - start), sub);
    return found ? (int)(found - s) : -1;
}
/* btrc-runtime-helper:end __btrc_find */
/* btrc-runtime-helper:begin __btrc_isDigitStr */
static inline bool __btrc_isDigitStr(const char* s) {
    if (!s || !*s) return false;
    for (; *s; s++) if (*s < '0' || *s > '9') return false;
    return true;
}
/* btrc-runtime-helper:end __btrc_isDigitStr */
/* btrc-runtime-helper:begin __btrc_isAlphaStr */
static inline bool __btrc_isAlphaStr(const char* s) {
    if (!s || !*s) return false;
    for (; *s; s++) {
        unsigned char byte = (unsigned char)*s;
        if (!((byte >= 'A' && byte <= 'Z')
                || (byte >= 'a' && byte <= 'z'))) return false;
    }
    return true;
}
/* btrc-runtime-helper:end __btrc_isAlphaStr */
/* btrc-runtime-helper:begin __btrc_isBlank */
static inline bool __btrc_isBlank(const char* s) {
    if (!s) return true;
    for (; *s; s++) if (!__btrc_ascii_space(*s)) return false;
    return true;
}
/* btrc-runtime-helper:end __btrc_isBlank */
/* btrc-runtime-helper:begin __btrc_isUpper */
static inline bool __btrc_isUpper(const char* s) {
    if (!s || *s == '\0') return false;
    for (; *s; s++) {
        unsigned char byte = (unsigned char)*s;
        if (!(byte >= 'A' && byte <= 'Z') && !__btrc_ascii_space(*s))
            return false;
    }
    return true;
}
/* btrc-runtime-helper:end __btrc_isUpper */
/* btrc-runtime-helper:begin __btrc_isLower */
static inline bool __btrc_isLower(const char* s) {
    if (!s || *s == '\0') return false;
    for (; *s; s++) {
        unsigned char byte = (unsigned char)*s;
        if (!(byte >= 'a' && byte <= 'z') && !__btrc_ascii_space(*s))
            return false;
    }
    return true;
}
/* btrc-runtime-helper:end __btrc_isLower */
/* btrc-runtime-helper:begin __btrc_isAlnumStr */
static inline bool __btrc_isAlnumStr(const char* s) {
    if (!s || *s == '\0') return false;
    for (; *s; s++) {
        unsigned char byte = (unsigned char)*s;
        if (!((byte >= '0' && byte <= '9')
                || (byte >= 'A' && byte <= 'Z')
                || (byte >= 'a' && byte <= 'z'))) return false;
    }
    return true;
}
/* btrc-runtime-helper:end __btrc_isAlnumStr */
/* btrc-runtime-helper:begin __btrc_utf8_charlen */
static inline int __btrc_utf8_charlen(const char* s) {
    if (!s) return 0;
    int length = __btrc_string_length(s);
    int count = 0;
    int index = 0;
    while (index < length) {
        int remaining = length - index;
        unsigned char c0 = (unsigned char)s[index];
        unsigned char c1 = remaining > 1 ? (unsigned char)s[index + 1] : 0;
        unsigned char c2 = remaining > 2 ? (unsigned char)s[index + 2] : 0;
        unsigned char c3 = remaining > 3 ? (unsigned char)s[index + 3] : 0;
        int advance = 1;
        if (c0 >= 0xC2 && c0 <= 0xDF
                && c1 >= 0x80 && c1 <= 0xBF) advance = 2;
        else if (((c0 == 0xE0 && c1 >= 0xA0 && c1 <= 0xBF)
                    || (c0 >= 0xE1 && c0 <= 0xEC && c1 >= 0x80 && c1 <= 0xBF)
                    || (c0 == 0xED && c1 >= 0x80 && c1 <= 0x9F)
                    || (c0 >= 0xEE && c0 <= 0xEF && c1 >= 0x80 && c1 <= 0xBF))
                && c2 >= 0x80 && c2 <= 0xBF) advance = 3;
        else if (((c0 == 0xF0 && c1 >= 0x90 && c1 <= 0xBF)
                    || (c0 >= 0xF1 && c0 <= 0xF3 && c1 >= 0x80 && c1 <= 0xBF)
                    || (c0 == 0xF4 && c1 >= 0x80 && c1 <= 0x8F))
                && c2 >= 0x80 && c2 <= 0xBF
                && c3 >= 0x80 && c3 <= 0xBF) advance = 4;
        index += advance;
        count++;
    }
    return count;
}
/* btrc-runtime-helper:end __btrc_utf8_charlen */
/* btrc-runtime-helper:begin __btrc_charLen */
static inline int __btrc_charLen(const char* s) {
    return __btrc_utf8_charlen(s);
}
/* btrc-runtime-helper:end __btrc_charLen */
/* btrc-runtime-helper:begin __btrc_parseLong */
static inline long __btrc_parseLong(const char* s) {
    if (!s) return 0;
    while (*s == ' ' || *s == '\t' || *s == '\n'
            || *s == '\r' || *s == '\v' || *s == '\f') ++s;
    bool negative = false;
    if (*s == '-' || *s == '+') { negative = *s == '-'; ++s; }
    unsigned long limit = negative
        ? (unsigned long)LONG_MAX + 1UL : (unsigned long)LONG_MAX;
    unsigned long value = 0UL;
    bool any = false;
    while (*s >= '0' && *s <= '9') {
        unsigned long digit = (unsigned long)(*s - '0');
        any = true;
        if (value > (limit - digit) / 10UL)
            return negative ? LONG_MIN : LONG_MAX;
        value = value * 10UL + digit;
        ++s;
    }
    if (!any) return 0L;
    if (!negative) return (long)value;
    if (value == (unsigned long)LONG_MAX + 1UL) return LONG_MIN;
    return -(long)value;
}
/* btrc-runtime-helper:end __btrc_parseLong */
/* btrc-runtime-helper:begin __btrc_parseInt */
static inline int __btrc_parseInt(const char* s) {
    long value = __btrc_parseLong(s);
    if (value > INT_MAX) return INT_MAX;
    if (value < INT_MIN) return INT_MIN;
    return (int)value;
}
/* btrc-runtime-helper:end __btrc_parseInt */
/* btrc-runtime-helper:begin __btrc_parseBool */
static inline bool __btrc_parseBool(const char* s) {
    return s && *s != '\0' && strcmp(s, "false") != 0
        && strcmp(s, "0") != 0;
}
/* btrc-runtime-helper:end __btrc_parseBool */
/* btrc-runtime-helper:begin __btrc_intToString */
static inline char* __btrc_intToString(int n) {
    char* buf = __btrc_string_alloc(31);
    snprintf(buf, 32, "%d", n);
    return buf;
}
/* btrc-runtime-helper:end __btrc_intToString */
/* btrc-runtime-helper:begin __btrc_longToString */
static inline char* __btrc_longToString(long n) {
    char* buf = __btrc_string_alloc(31);
    snprintf(buf, 32, "%ld", n);
    return buf;
}
/* btrc-runtime-helper:end __btrc_longToString */
/* btrc-runtime-helper:begin __btrc_longLongToString */
static inline char* __btrc_longLongToString(long long n) {
    char* buf = __btrc_string_alloc(31);
    snprintf(buf, 32, "%lld", n);
    return buf;
}
/* btrc-runtime-helper:end __btrc_longLongToString */
/* btrc-runtime-helper:begin __btrc_uintToString */
static inline char* __btrc_uintToString(unsigned int n) {
    char* buf = __btrc_string_alloc(31);
    snprintf(buf, 32, "%u", n);
    return buf;
}
/* btrc-runtime-helper:end __btrc_uintToString */
/* btrc-runtime-helper:begin __btrc_ulongToString */
static inline char* __btrc_ulongToString(unsigned long n) {
    char* buf = __btrc_string_alloc(31);
    snprintf(buf, 32, "%lu", n);
    return buf;
}
/* btrc-runtime-helper:end __btrc_ulongToString */
/* btrc-runtime-helper:begin __btrc_ulongLongToString */
static inline char* __btrc_ulongLongToString(unsigned long long n) {
    char* buf = __btrc_string_alloc(31);
    snprintf(buf, 32, "%llu", n);
    return buf;
}
/* btrc-runtime-helper:end __btrc_ulongLongToString */
/* btrc-runtime-helper:begin __btrc_floatToString */
static inline char* __btrc_floatToString(float f) {
    char* buf = __btrc_string_alloc(63);
    snprintf(buf, 64, "%g", (double)f);
    return buf;
}
/* btrc-runtime-helper:end __btrc_floatToString */
/* btrc-runtime-helper:begin __btrc_doubleToString */
static inline char* __btrc_doubleToString(double d) {
    char* buf = __btrc_string_alloc(63);
    snprintf(buf, 64, "%g", d);
    return buf;
}
/* btrc-runtime-helper:end __btrc_doubleToString */
/* btrc-runtime-helper:begin __btrc_longDoubleToString */
static inline char* __btrc_longDoubleToString(long double d) {
    char* buf = __btrc_string_alloc(63);
    snprintf(buf, 64, "%Lg", d);
    return buf;
}
/* btrc-runtime-helper:end __btrc_longDoubleToString */
/* btrc-runtime-helper:begin __btrc_charToString */
static inline char* __btrc_charToString(char c) {
    char* buf = __btrc_string_alloc(1);
    buf[0] = c; buf[1] = '\0';
    return buf;
}
/* btrc-runtime-helper:end __btrc_charToString */
