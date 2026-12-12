"""Generated shared runtime data. Do not edit by hand."""

from typing import NamedTuple


class GeneratedRuntimeHelperRow(NamedTuple):
    category: str
    name: str
    c_source: str
    depends_on: tuple[str, ...]
    required_headers: tuple[str, ...]
    provided_types: tuple[str, ...]
    provided_objects: tuple[str, ...]
    source_visible: bool
    realtime_effect: str
    error_effect: tuple[str, ...] = ()


class GeneratedIntrinsicEffectRow(NamedTuple):
    receiver: str
    method: str
    realtime_effect: str
    c_callee: str | None
    provenance: str


RUNTIME_HELPER_ROWS: tuple[GeneratedRuntimeHelperRow, ...] = (
    GeneratedRuntimeHelperRow(
        category='alloc',
        name='__btrc_strdup',
        c_source=(
            'static inline char* __btrc_strdup(const char* s) {\n    if (!s) return NU'
            'LL;\n    size_t len = strlen(s);\n    if (len == SIZE_MAX) { fprintf(stder'
            'r, "btrc: strdup size overflow\\n"); exit(1); }\n    len++;\n    char* copy'
            ' = (char*)malloc(len);\n    if (!copy) { fprintf(stderr, "btrc: out of me'
            'mory (strdup %zu bytes)\\n", len); exit(1); }\n    memcpy(copy, s, len);\n '
            '   return copy;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='alloc',
        name='__btrc_safe_realloc',
        c_source=(
            'static inline void* __btrc_safe_realloc(void* ptr, size_t size) {\n    if'
            ' (size == 0) { free(ptr); return NULL; }\n    void* result = realloc(ptr,'
            ' size);\n    if (!result) { fprintf(stderr, "btrc: out of memory (realloc'
            ' %zu bytes)\\n", size); exit(1); }\n    return result;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='alloc',
        name='__btrc_safe_calloc',
        c_source=(
            'static inline void* __btrc_safe_calloc(size_t count, size_t size) {\n    '
            'if (size != 0 && count > SIZE_MAX / size) { fprintf(stderr, "btrc: callo'
            'c size overflow\\n"); exit(1); }\n    void* result = calloc(count, size);\n'
            '    if (!result && count != 0 && size != 0) { fprintf(stderr, "btrc: out'
            ' of memory (calloc %zu bytes)\\n", count * size); exit(1); }\n    return r'
            'esult;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='divmod',
        name='__btrc_div',
        c_source=(
            'static inline int __btrc_div_g_int(int a, int b) {\n    if (b == 0) { fpr'
            'intf(stderr, "Division by zero\\n"); exit(1); }\n    if (a == INT_MIN && b'
            ' == -1) { fprintf(stderr, "Integer division overflow\\n"); exit(1); }\n   '
            ' return a / b;\n}\nstatic inline unsigned int __btrc_div_g_uint(unsigned i'
            'nt a, unsigned int b) {\n    if (b == 0U) { fprintf(stderr, "Division by '
            'zero\\n"); exit(1); }\n    return a / b;\n}\nstatic inline long __btrc_div_g'
            '_long(long a, long b) {\n    if (b == 0L) { fprintf(stderr, "Division by '
            'zero\\n"); exit(1); }\n    if (a == LONG_MIN && b == -1L) { fprintf(stderr'
            ', "Integer division overflow\\n"); exit(1); }\n    return a / b;\n}\nstatic '
            'inline unsigned long __btrc_div_g_ulong(unsigned long a, unsigned long b'
            ') {\n    if (b == 0UL) { fprintf(stderr, "Division by zero\\n"); exit(1); '
            '}\n    return a / b;\n}\nstatic inline long long __btrc_div_g_llong(long lo'
            'ng a, long long b) {\n    if (b == 0LL) { fprintf(stderr, "Division by ze'
            'ro\\n"); exit(1); }\n    if (a == LLONG_MIN && b == -1LL) { fprintf(stderr'
            ', "Integer division overflow\\n"); exit(1); }\n    return a / b;\n}\nstatic '
            'inline unsigned long long __btrc_div_g_ullong(unsigned long long a, unsi'
            'gned long long b) {\n    if (b == 0ULL) { fprintf(stderr, "Division by ze'
            'ro\\n"); exit(1); }\n    return a / b;\n}\n#define __btrc_div(a, b) (_Generi'
            'c(((a) + (b)), \\\n    int: __btrc_div_g_int, unsigned int: __btrc_div_g_u'
            'int, \\\n    long: __btrc_div_g_long, unsigned long: __btrc_div_g_ulong, \\'
            '\n    long long: __btrc_div_g_llong, unsigned long long: __btrc_div_g_ull'
            'ong)((a), (b)))'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='divmod',
        name='__btrc_mod',
        c_source=(
            'static inline int __btrc_mod_g_int(int a, int b) {\n    if (b == 0) { fpr'
            'intf(stderr, "Modulo by zero\\n"); exit(1); }\n    if (a == INT_MIN && b ='
            '= -1) return 0;\n    return a % b;\n}\nstatic inline unsigned int __btrc_mo'
            'd_g_uint(unsigned int a, unsigned int b) {\n    if (b == 0U) { fprintf(st'
            'derr, "Modulo by zero\\n"); exit(1); }\n    return a % b;\n}\nstatic inline '
            'long __btrc_mod_g_long(long a, long b) {\n    if (b == 0L) { fprintf(stde'
            'rr, "Modulo by zero\\n"); exit(1); }\n    if (a == LONG_MIN && b == -1L) r'
            'eturn 0L;\n    return a % b;\n}\nstatic inline unsigned long __btrc_mod_g_u'
            'long(unsigned long a, unsigned long b) {\n    if (b == 0UL) { fprintf(std'
            'err, "Modulo by zero\\n"); exit(1); }\n    return a % b;\n}\nstatic inline l'
            'ong long __btrc_mod_g_llong(long long a, long long b) {\n    if (b == 0LL'
            ') { fprintf(stderr, "Modulo by zero\\n"); exit(1); }\n    if (a == LLONG_M'
            'IN && b == -1LL) return 0LL;\n    return a % b;\n}\nstatic inline unsigned '
            'long long __btrc_mod_g_ullong(unsigned long long a, unsigned long long b'
            ') {\n    if (b == 0ULL) { fprintf(stderr, "Modulo by zero\\n"); exit(1); }'
            '\n    return a % b;\n}\nstatic inline int __btrc_mod_g_real(long double a, '
            'long double b) {\n    /* Converting a real to int is defined exactly when'
            ' its truncated value is\n       representable.  Reject NaN/infinity and t'
            'he two open boundary regions\n       before casting, without requiring ho'
            'sted libm helpers. */\n    const long double lower = (long double)INT_MIN'
            ' - 1.0L;\n    const long double upper = (long double)INT_MAX + 1.0L;\n    '
            'if (a != a || b != b || a <= lower || a >= upper\n            || b <= low'
            'er || b >= upper) {\n        fprintf(stderr, "Floating modulo conversion '
            'out of range\\n"); exit(1);\n    }\n    return __btrc_mod_g_int((int)a, (in'
            't)b);\n}\n#define __btrc_mod(a, b) (_Generic(((a) + (b)), \\\n    int: __btr'
            'c_mod_g_int, unsigned int: __btrc_mod_g_uint, \\\n    long: __btrc_mod_g_l'
            'ong, unsigned long: __btrc_mod_g_ulong, \\\n    long long: __btrc_mod_g_ll'
            'ong, unsigned long long: __btrc_mod_g_ullong, \\\n    float: __btrc_mod_g_'
            'real, double: __btrc_mod_g_real, \\\n    long double: __btrc_mod_g_real)(('
            'a), (b)))'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_index_check',
        c_source=(
            'static inline int __btrc_gpu_index_check(int index, int length) {\n    if'
            ' (index < 0 || index >= length) {\n        fputs("GPU array index out of '
            'bounds\\n", stderr); exit(1);\n    }\n    return index;\n}'
        ),
        depends_on=(),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry',
        c_source=(
            '#define __BTRC_STRING_SHARD_COUNT 256\n#define __BTRC_STRING_INLINE_BUCKE'
            'TS 8\n\ntypedef struct __btrc_string_entry {\n    char* value;\n    size_t r'
            'eferences;\n    /* Byte length, cached by the first length query of a lon'
            'g string (0 =\n     * not yet measured). Strings are immutable once publi'
            'shed, so the cache\n     * never goes stale; it turns every substring, le'
            'ngth and index query on\n     * a large text from a strlen of the whole t'
            'ext into a table lookup. */\n    size_t length;\n    struct __btrc_string_'
            'entry* next;\n} __btrc_string_entry;\n\ntypedef struct __btrc_string_shard '
            '{\n    __btrc_string_entry** buckets;\n    size_t bucket_count;\n    __btrc'
            '_string_entry* inline_buckets[__BTRC_STRING_INLINE_BUCKETS];\n} __btrc_st'
            'ring_shard;\n\n#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_F'
            'AST_RUNTIME)\nstatic __btrc_string_shard __btrc_string_shards[__BTRC_STRI'
            'NG_SHARD_COUNT];\n#endif'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_lock_state',
        c_source=(
            '#ifndef __BTRC_STRING_SHARD_COUNT\n#define __BTRC_STRING_SHARD_COUNT 256\n'
            '#endif\n#ifdef BTRC_SINGLE_THREADED\ntypedef struct __btrc_string_shard_lo'
            'ck {\n    size_t count;\n} __btrc_string_shard_lock;\n\n#ifdef BTRC_BATCH_FA'
            'ST_RUNTIME\n#define __BTRC_FAST_SLAB_SHIFT 20u\n#define __BTRC_FAST_SLAB_S'
            'IZE ((size_t)1u << __BTRC_FAST_SLAB_SHIFT)\n#define __BTRC_FAST_SLAB_MASK'
            ' (~((uintptr_t)__BTRC_FAST_SLAB_SIZE - 1u))\n#define __BTRC_FAST_SLAB_CLA'
            'SSES 8u\n#define __BTRC_FAST_SLAB_INLINE_CAP 2048u\n\ntypedef struct __btrc'
            '_fast_str_hdr {\n    union {\n        struct {\n            unsigned int rc'
            ';\n            unsigned int length;\n        } meta;\n        void* next;\n '
            '   } u;\n    unsigned int cls;\n    unsigned int pad;\n} __btrc_fast_str_hd'
            'r;\n\ntypedef struct __btrc_fast_large_slot {\n    char* value;\n    unsigne'
            'd int rc;\n    unsigned int length;\n} __btrc_fast_large_slot;\n\ntypedef st'
            'ruct __btrc_fast_str_state {\n    uintptr_t* slab_bases;\n    size_t slab_'
            'cap;\n    size_t slab_count;\n    uintptr_t slab_min;\n    uintptr_t slab_m'
            'ax;\n    uintptr_t inline_slabs[__BTRC_FAST_SLAB_INLINE_CAP];\n    void* f'
            'reelists[__BTRC_FAST_SLAB_CLASSES];\n    char* bump_cur[__BTRC_FAST_SLAB_'
            'CLASSES];\n    char* bump_end[__BTRC_FAST_SLAB_CLASSES];\n    __btrc_fast_'
            'large_slot* large;\n    size_t large_cap;\n    size_t large_count;\n    uin'
            'tptr_t large_min;\n    uintptr_t large_max;\n} __btrc_fast_str_state;\n\nsta'
            'tic __btrc_fast_str_state __btrc_fast_str;\n#else\nstatic __btrc_string_sh'
            'ard_lock __btrc_string_shard_locks[__BTRC_STRING_SHARD_COUNT];\n#endif\n#d'
            'efine __BTRC_STR_LOAD(p, mo) (*(p))\n#define __BTRC_STR_STORE(p, v, mo) ('
            '(void)(*(p) = (v)))\n#else\ntypedef struct __btrc_string_shard_lock {\n    '
            '_Alignas(128) _Atomic int word;\n    _Atomic size_t count;\n} __btrc_strin'
            'g_shard_lock;\n\nstatic __btrc_string_shard_lock __btrc_string_shard_locks'
            '[__BTRC_STRING_SHARD_COUNT];\n#define __BTRC_STR_LOAD(p, mo) atomic_load_'
            'explicit((p), (mo))\n#define __BTRC_STR_STORE(p, v, mo) atomic_store_expl'
            'icit((p), (v), (mo))\n#endif'
        ),
        depends_on=(),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_lock',
        c_source=(
            '/* The address bounds belong with the lock: every helper that reads them'
            '\n * takes it, and a program that roots only the lock state leaves them o'
            'ut. */\n#ifdef BTRC_SINGLE_THREADED\n#ifndef BTRC_BATCH_FAST_RUNTIME\nstati'
            'c uintptr_t __btrc_string_addr_bounds[2];\n#endif\n#else\nstatic _Atomic ui'
            'ntptr_t __btrc_string_addr_bounds[2];\n#endif\n#ifdef BTRC_SINGLE_THREADED'
            '\n#define __btrc_string_lock_relax() ((void)0)\n#ifdef BTRC_BATCH_FAST_RUN'
            'TIME\n#define __btrc_string_shard_acquire(shard) ((void)(shard))\n#else\n#d'
            'efine __btrc_string_shard_acquire(shard) ((void)(shard), (void)__btrc_st'
            'ring_addr_bounds)\n#endif\n#define __btrc_string_shard_release(shard) ((vo'
            'id)(shard))\n#else\nstatic inline void __btrc_string_lock_relax(void) {\n#i'
            'f defined(__aarch64__) || defined(__arm__)\n    __asm__ __volatile__("yie'
            'ld" ::: "memory");\n#elif (defined(__x86_64__) || defined(__i386__)) && ('
            'defined(__GNUC__) || defined(__clang__))\n    __asm__ __volatile__("pause'
            '" ::: "memory");\n#else\n    atomic_signal_fence(memory_order_seq_cst);\n#e'
            'ndif\n}\n\nstatic inline void __btrc_string_shard_acquire(size_t shard) {\n '
            '   (void)__btrc_string_addr_bounds;\n    _Atomic int* word = &__btrc_stri'
            'ng_shard_locks[shard].word;\n    for (;;) {\n        if (!atomic_exchange_'
            'explicit(word, 1, memory_order_acquire))\n            return;\n        whi'
            'le (atomic_load_explicit(word, memory_order_relaxed))\n            __btrc'
            '_string_lock_relax();\n    }\n}\n\nstatic inline void __btrc_string_shard_re'
            'lease(size_t shard) {\n    atomic_store_explicit(\n        &__btrc_string_'
            'shard_locks[shard].word, 0, memory_order_release);\n}\n#endif'
        ),
        depends_on=('__btrc_string_registry_lock_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_hash',
        c_source=(
            "/* A string's bucket within its shard. Bits 6 to 13 of the mixed pointer"
            ' pick\n * the shard (__btrc_string_shard_index), so every string in a sha'
            'rd shares\n * them; the bucket comes from the bits above them. Taken from'
            ' the low bits, it\n * left a shard only 64 usable buckets until it had mo'
            're than 16,384. */\n#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_B'
            'ATCH_FAST_RUNTIME)\nstatic inline size_t __btrc_string_hash(const char* v'
            'alue, size_t buckets) {\n    uintptr_t bits = (uintptr_t)(const void*)val'
            'ue;\n    bits ^= bits >> 17;\n    bits *= (uintptr_t)0xed5ad4bbU;\n    bits'
            ' ^= bits >> 11;\n    return (size_t)((bits >> 14) & ((uintptr_t)buckets -'
            ' 1));\n}\n#endif'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_slot',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline size_t __btrc_fast_ptr_hash(const void* ptr) {\n    uintptr_t'
            ' bits = (uintptr_t)ptr;\n    bits ^= bits >> 17;\n    bits *= (uintptr_t)0'
            'xed5ad4bbU;\n    bits ^= bits >> 11;\n    return (size_t)bits;\n}\n\nstatic i'
            'nline int __btrc_fast_str_in_slab(const void* ptr) {\n    uintptr_t addr '
            '= (uintptr_t)ptr;\n    uintptr_t base = addr & __BTRC_FAST_SLAB_MASK;\n   '
            ' if (!__btrc_fast_str.slab_count || base < __btrc_fast_str.slab_min\n    '
            '        || base > __btrc_fast_str.slab_max\n            || addr < base + '
            'sizeof(__btrc_fast_str_hdr))\n        return 0;\n    uintptr_t* table = __'
            'btrc_fast_str.slab_bases\n        ? __btrc_fast_str.slab_bases : __btrc_f'
            'ast_str.inline_slabs;\n    size_t mask = (__btrc_fast_str.slab_bases\n    '
            '    ? __btrc_fast_str.slab_cap : (size_t)__BTRC_FAST_SLAB_INLINE_CAP) - '
            '1u;\n    size_t slot = (size_t)(((base >> __BTRC_FAST_SLAB_SHIFT) * (uint'
            'ptr_t)2654435761u) & mask);\n    for (;;) {\n        uintptr_t entry = tab'
            'le[slot];\n        if (entry == base) return 1;\n        if (entry == 0) r'
            'eturn 0;\n        slot = (slot + 1u) & mask;\n    }\n}\n\n/* The header in fr'
            'ont of a slab string. Whether a string lives in a slab is\n * a run-time '
            'fact, so once GCC inlines a caller that passes a literal it\n * still com'
            'piles the slab branch, and at -O2 it rejects `literal - 1` there\n * (-Wa'
            'rray-bounds). Stepping back through an integer address keeps that\n * unr'
            'eachable branch free of pointer arithmetic on the literal. */\nstatic inl'
            'ine __btrc_fast_str_hdr* __btrc_fast_str_header(const void* value) {\n   '
            ' return (__btrc_fast_str_hdr*)((uintptr_t)value - sizeof(__btrc_fast_str'
            '_hdr));\n}\n\nstatic inline __btrc_fast_large_slot* __btrc_fast_large_find('
            'const char* value) {\n    if (__btrc_fast_str.large_count == 0) return NU'
            'LL;\n    uintptr_t addr = (uintptr_t)(const void*)value;\n    if (addr < _'
            '_btrc_fast_str.large_min || addr > __btrc_fast_str.large_max) return NUL'
            'L;\n    size_t mask = __btrc_fast_str.large_cap - 1u;\n    size_t slot = _'
            '_btrc_fast_ptr_hash(value) & mask;\n    for (;;) {\n        __btrc_fast_la'
            'rge_slot* entry = &__btrc_fast_str.large[slot];\n        if (entry->value'
            ' == value) return entry;\n        if (!entry->value) return NULL;\n       '
            ' slot = (slot + 1u) & mask;\n    }\n}\n#else\nstatic inline size_t __btrc_st'
            'ring_shard_index(const char* value) {\n    uintptr_t bits = (uintptr_t)(c'
            'onst void*)value;\n    bits ^= bits >> 17;\n    bits *= (uintptr_t)0xed5ad'
            '4bbU;\n    bits ^= bits >> 11;\n    return (size_t)((bits >> 6) & (__BTRC_'
            'STRING_SHARD_COUNT - 1));\n}\n\nstatic inline __btrc_string_entry** __btrc_'
            'string_slot(const char* value) {\n    size_t shard_index = __btrc_string_'
            'shard_index(value);\n    __btrc_string_shard* shard = &__btrc_string_shar'
            'ds[shard_index];\n    size_t bucket_count = shard->buckets ? shard->bucke'
            't_count : __BTRC_STRING_INLINE_BUCKETS;\n    __btrc_string_entry** bucket'
            's = shard->buckets ? shard->buckets : shard->inline_buckets;\n    size_t '
            'index = __btrc_string_hash(value, bucket_count);\n    __btrc_string_entry'
            '** slot = &buckets[index];\n    while (*slot && (*slot)->value != value) '
            'slot = &(*slot)->next;\n    return slot;\n}\n#endif'
        ),
        depends_on=('__btrc_string_registry', '__btrc_string_registry_hash'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_count',
        c_source=(
            '/* Per-shard live string counts live in __btrc_string_shard_locks[shard]'
            '.count. */'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_resize',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_fast_slab_register(uintptr_t base) {\n    uintptr'
            '_t* table = __btrc_fast_str.slab_bases\n        ? __btrc_fast_str.slab_ba'
            'ses : __btrc_fast_str.inline_slabs;\n    size_t cap = __btrc_fast_str.sla'
            'b_bases\n        ? __btrc_fast_str.slab_cap : (size_t)__BTRC_FAST_SLAB_IN'
            'LINE_CAP;\n    if (__btrc_fast_str.slab_count * 2u >= cap) {\n        size'
            '_t new_cap = cap * 2u;\n        uintptr_t* grown = (uintptr_t*)__btrc_saf'
            'e_calloc(new_cap, sizeof(uintptr_t));\n        size_t new_mask = new_cap '
            '- 1u;\n        for (size_t i = 0; i < cap; i++) {\n            uintptr_t b'
            ' = table[i];\n            if (!b) continue;\n            size_t s = (size_'
            't)(((b >> __BTRC_FAST_SLAB_SHIFT) * (uintptr_t)2654435761u) & new_mask);'
            '\n            while (grown[s]) s = (s + 1u) & new_mask;\n            grown'
            '[s] = b;\n        }\n        if (__btrc_fast_str.slab_bases) free(__btrc_f'
            'ast_str.slab_bases);\n        __btrc_fast_str.slab_bases = grown;\n       '
            ' __btrc_fast_str.slab_cap = new_cap;\n        table = grown;\n        cap '
            '= new_cap;\n    }\n    size_t mask = cap - 1u;\n    size_t slot = (size_t)('
            '((base >> __BTRC_FAST_SLAB_SHIFT) * (uintptr_t)2654435761u) & mask);\n   '
            ' while (table[slot]) slot = (slot + 1u) & mask;\n    table[slot] = base;\n'
            '    if (__btrc_fast_str.slab_count == 0) {\n        __btrc_fast_str.slab_'
            'min = base;\n        __btrc_fast_str.slab_max = base;\n    } else {\n      '
            '  if (base < __btrc_fast_str.slab_min) __btrc_fast_str.slab_min = base;\n'
            '        if (base > __btrc_fast_str.slab_max) __btrc_fast_str.slab_max = '
            'base;\n    }\n    __btrc_fast_str.slab_count++;\n}\n\nstatic inline void __bt'
            'rc_fast_large_grow(void) {\n    size_t old_cap = __btrc_fast_str.large_ca'
            'p;\n    size_t new_cap = old_cap ? old_cap * 2u : 1024u;\n    __btrc_fast_'
            'large_slot* grown = (__btrc_fast_large_slot*)\n        __btrc_safe_calloc'
            '(new_cap, sizeof(__btrc_fast_large_slot));\n    size_t mask = new_cap - 1'
            'u;\n    for (size_t i = 0; i < old_cap; i++) {\n        __btrc_fast_large_'
            'slot entry = __btrc_fast_str.large[i];\n        if (!entry.value) continu'
            'e;\n        size_t slot = __btrc_fast_ptr_hash(entry.value) & mask;\n     '
            '   while (grown[slot].value) slot = (slot + 1u) & mask;\n        grown[sl'
            'ot] = entry;\n    }\n    free(__btrc_fast_str.large);\n    __btrc_fast_str.'
            'large = grown;\n    __btrc_fast_str.large_cap = new_cap;\n}\n\nstatic inline'
            ' char* __btrc_fast_large_adopt(char* value, unsigned int known_len) {\n  '
            '  if (!value) return NULL;\n    if (__btrc_fast_str.large_cap == 0\n      '
            '      || __btrc_fast_str.large_count * 4u >= __btrc_fast_str.large_cap *'
            ' 3u)\n        __btrc_fast_large_grow();\n    size_t mask = __btrc_fast_str'
            '.large_cap - 1u;\n    size_t slot = __btrc_fast_ptr_hash(value) & mask;\n '
            '   for (;;) {\n        __btrc_fast_large_slot* entry = &__btrc_fast_str.l'
            'arge[slot];\n        if (entry->value == value) return value;\n        if '
            '(!entry->value) {\n            entry->value = value;\n            entry->r'
            'c = 1u;\n            entry->length = known_len;\n            uintptr_t add'
            'r = (uintptr_t)(const void*)value;\n            if (__btrc_fast_str.large'
            '_count == 0) {\n                __btrc_fast_str.large_min = addr;\n       '
            '         __btrc_fast_str.large_max = addr;\n            } else {\n        '
            '        if (addr < __btrc_fast_str.large_min) __btrc_fast_str.large_min '
            '= addr;\n                if (addr > __btrc_fast_str.large_max) __btrc_fas'
            't_str.large_max = addr;\n            }\n            __btrc_fast_str.large_'
            'count++;\n            return value;\n        }\n        slot = (slot + 1u) '
            '& mask;\n    }\n}\n\nstatic inline char* __btrc_fast_slab_alloc(int length) '
            '{\n    size_t need = (size_t)length + 1u + sizeof(__btrc_fast_str_hdr);\n '
            '   unsigned int cls = 0u;\n    size_t block = 32u;\n    while (block < nee'
            'd) { block <<= 1; cls++; }\n    __btrc_fast_str_hdr* hdr = (__btrc_fast_s'
            'tr_hdr*)__btrc_fast_str.freelists[cls];\n    if (hdr) {\n        __btrc_fa'
            'st_str.freelists[cls] = hdr->u.next;\n    } else {\n        char* cur = __'
            'btrc_fast_str.bump_cur[cls];\n        if (cur == NULL || cur + block > __'
            'btrc_fast_str.bump_end[cls]) {\n            void* raw = malloc(__BTRC_FAS'
            'T_SLAB_SIZE * 2u);\n            if (!raw) {\n                fprintf(stder'
            'r, "btrc: out of memory (string slab)\\n");\n                exit(1);\n    '
            '        }\n            uintptr_t base = ((uintptr_t)raw + (uintptr_t)__BT'
            'RC_FAST_SLAB_SIZE - 1u)\n                & __BTRC_FAST_SLAB_MASK;\n       '
            '     __btrc_fast_slab_register(base);\n            cur = (char*)base;\n   '
            '         __btrc_fast_str.bump_end[cls] = cur + __BTRC_FAST_SLAB_SIZE;\n  '
            '      }\n        hdr = (__btrc_fast_str_hdr*)(void*)cur;\n        __btrc_f'
            'ast_str.bump_cur[cls] = cur + block;\n    }\n    hdr->u.meta.rc = 1u;\n    '
            'hdr->u.meta.length = length >= 64 ? (unsigned int)length : 0xFFFFFFFFu;\n'
            '    hdr->cls = cls;\n    hdr->pad = 0u;\n    char* out = (char*)(hdr + 1);'
            "\n    out[length] = '\\0';\n    return out;\n}\n#else\nstatic inline void __bt"
            'rc_string_shard_resize(size_t shard_index, size_t capacity) {\n    __btrc'
            '_string_shard* shard = &__btrc_string_shards[shard_index];\n    size_t ol'
            'd_capacity = shard->buckets ? shard->bucket_count : __BTRC_STRING_INLINE'
            '_BUCKETS;\n    __btrc_string_entry** old_buckets = shard->buckets ? shard'
            '->buckets : shard->inline_buckets;\n    __btrc_string_entry** buckets = ('
            '__btrc_string_entry**)\n        __btrc_safe_calloc(capacity, sizeof(__btr'
            'c_string_entry*));\n    for (size_t index = 0; index < old_capacity; inde'
            'x++) {\n        __btrc_string_entry* entry = old_buckets[index];\n        '
            'while (entry) {\n            __btrc_string_entry* next = entry->next;\n   '
            '         size_t target = __btrc_string_hash(entry->value, capacity);\n   '
            '         entry->next = buckets[target];\n            buckets[target] = en'
            'try;\n            entry = next;\n        }\n    }\n    if (old_buckets == sh'
            'ard->inline_buckets) {\n        memset(shard->inline_buckets, 0, sizeof(s'
            'hard->inline_buckets));\n    } else {\n        free(old_buckets);\n    }\n  '
            '  shard->buckets = buckets;\n    shard->bucket_count = capacity;\n}\n#endif'
        ),
        depends_on=('__btrc_string_registry', '__btrc_string_registry_hash', '__btrc_safe_calloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_adopt',
        c_source=(
            'static inline char* __btrc_string_adopt(char* value) {\n#if defined(BTRC_'
            'SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    (void)__btrc_sa'
            'fe_realloc;\n    if (!value) return NULL;\n    if (__btrc_fast_str_in_slab'
            '(value)) return value;\n    size_t len = strlen(value);\n    if (len <= 40'
            '79u) {\n        char* slab = __btrc_fast_slab_alloc((int)len);\n        if'
            ' (len > 0u) memcpy(slab, value, len);\n        free(value);\n        retur'
            'n slab;\n    }\n    return __btrc_fast_large_adopt(value, (unsigned int)le'
            'n);\n#else\n    if (!value) return NULL;\n    __btrc_string_entry* candidat'
            'e = (__btrc_string_entry*)\n        __btrc_safe_realloc(NULL, sizeof(__bt'
            'rc_string_entry));\n    candidate->value = value;\n    candidate->referenc'
            'es = 1;\n    candidate->length = 0;\n    candidate->next = NULL;\n\n    size'
            '_t shard_index = __btrc_string_shard_index(value);\n    __btrc_string_sha'
            'rd* shard = &__btrc_string_shards[shard_index];\n    __btrc_string_shard_'
            'acquire(shard_index);\n    __btrc_string_entry** slot = __btrc_string_slo'
            't(value);\n    if (*slot) {\n        __btrc_string_shard_release(shard_ind'
            'ex);\n        free(candidate);\n        return value;\n    }\n    size_t buc'
            'ket_count = shard->buckets ? shard->bucket_count : __BTRC_STRING_INLINE_'
            'BUCKETS;\n    size_t count = __BTRC_STR_LOAD(\n        &__btrc_string_shar'
            'd_locks[shard_index].count, memory_order_relaxed);\n    if (count >= buck'
            'et_count - bucket_count / 4) {\n        if (bucket_count > SIZE_MAX / 2) '
            '{\n            __btrc_string_shard_release(shard_index);\n            fpri'
            'ntf(stderr, "btrc: string registry overflow\\n");\n            exit(1);\n  '
            '      }\n        __btrc_string_shard_resize(shard_index, bucket_count * 2'
            ');\n        slot = __btrc_string_slot(value);\n    }\n    candidate->next ='
            ' *slot;\n    *slot = candidate;\n    uintptr_t addr = (uintptr_t)(const vo'
            'id*)value;\n    uintptr_t inv = ~addr;\n#ifdef BTRC_SINGLE_THREADED\n    if'
            ' (addr > __btrc_string_addr_bounds[0]) __btrc_string_addr_bounds[0] = ad'
            'dr;\n    if (inv > __btrc_string_addr_bounds[1]) __btrc_string_addr_bound'
            's[1] = inv;\n#else\n    uintptr_t cur_max = atomic_load_explicit(&__btrc_s'
            'tring_addr_bounds[0], memory_order_relaxed);\n    while (addr > cur_max &'
            '& !atomic_compare_exchange_weak_explicit(\n            &__btrc_string_add'
            'r_bounds[0], &cur_max, addr,\n            memory_order_release, memory_or'
            'der_relaxed)) {}\n    uintptr_t cur_inv = atomic_load_explicit(&__btrc_st'
            'ring_addr_bounds[1], memory_order_relaxed);\n    while (inv > cur_inv && '
            '!atomic_compare_exchange_weak_explicit(\n            &__btrc_string_addr_'
            'bounds[1], &cur_inv, inv,\n            memory_order_release, memory_order'
            '_relaxed)) {}\n#endif\n    __BTRC_STR_STORE(\n        &__btrc_string_shard_'
            'locks[shard_index].count, count + 1, memory_order_release);\n    __btrc_s'
            'tring_shard_release(shard_index);\n    return value;\n#endif\n}'
        ),
        depends_on=('__btrc_string_registry_resize', '__btrc_string_registry_slot', '__btrc_string_registry_lock', '__btrc_string_registry_count', '__btrc_safe_realloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_retain',
        c_source=(
            'static inline char* __btrc_string_retain(const char* value) {\n#if define'
            'd(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    if (!val'
            'ue) return NULL;\n    if (__btrc_fast_str_in_slab(value)) {\n        __btr'
            'c_fast_str_hdr* hdr = __btrc_fast_str_header(value);\n        hdr->u.meta'
            '.rc++;\n        return (char*)value;\n    }\n    __btrc_fast_large_slot* en'
            'try = __btrc_fast_large_find(value);\n    if (entry) entry->rc++;\n    ret'
            'urn (char*)value;\n#else\n    if (!value) return NULL;\n    uintptr_t addr '
            '= (uintptr_t)(const void*)value;\n    if (addr > __BTRC_STR_LOAD(&__btrc_'
            'string_addr_bounds[0], memory_order_acquire)\n            || (~addr) > __'
            'BTRC_STR_LOAD(&__btrc_string_addr_bounds[1], memory_order_acquire))\n    '
            '    return (char*)value;\n    size_t shard_index = __btrc_string_shard_in'
            'dex(value);\n    if (__BTRC_STR_LOAD(\n            &__btrc_string_shard_lo'
            'cks[shard_index].count, memory_order_acquire) == 0)\n        return (char'
            '*)value;\n    __btrc_string_shard_acquire(shard_index);\n    __btrc_string'
            '_entry* entry = *__btrc_string_slot(value);\n    if (entry) {\n        if '
            '(entry->references == SIZE_MAX) {\n            __btrc_string_shard_releas'
            'e(shard_index);\n            fprintf(stderr, "btrc: string reference over'
            'flow\\n");\n            exit(1);\n        }\n        entry->references++;\n  '
            '  }\n    __btrc_string_shard_release(shard_index);\n    return (char*)valu'
            'e;\n#endif\n}'
        ),
        depends_on=('__btrc_string_registry_slot', '__btrc_string_registry_lock'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_release',
        c_source=(
            'static inline void __btrc_string_release(const char* value) {\n#if define'
            'd(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    if (!val'
            'ue) return;\n    if (__btrc_fast_str_in_slab(value)) {\n        __btrc_fas'
            't_str_hdr* hdr = __btrc_fast_str_header(value);\n        if (--hdr->u.met'
            'a.rc == 0u) {\n            unsigned int cls = hdr->cls;\n            hdr->'
            'u.next = __btrc_fast_str.freelists[cls];\n            __btrc_fast_str.fre'
            'elists[cls] = (void*)hdr;\n        }\n        return;\n    }\n    if (__btrc'
            '_fast_str.large_count == 0) return;\n    uintptr_t addr = (uintptr_t)(con'
            'st void*)value;\n    if (addr < __btrc_fast_str.large_min || addr > __btr'
            'c_fast_str.large_max) return;\n    size_t mask = __btrc_fast_str.large_ca'
            'p - 1u;\n    size_t hole = __btrc_fast_ptr_hash(value) & mask;\n    for (;'
            ';) {\n        __btrc_fast_large_slot* entry = &__btrc_fast_str.large[hole'
            '];\n        if (!entry->value) return;\n        /* Compared as addresses: '
            'equal pointers would let GCC, inlining a\n         * caller that releases'
            " a literal, treat the slot's string as that\n         * literal and rejec"
            't the free below (-Wfree-nonheap-object). */\n        if ((uintptr_t)(con'
            'st void*)entry->value == addr) {\n            if (entry->rc > 1u) {\n     '
            '           entry->rc--;\n                return;\n            }\n          '
            '  char* to_free = entry->value;\n            entry->value = NULL;\n       '
            '     __btrc_fast_str.large_count--;\n            size_t scan = (hole + 1u'
            ') & mask;\n            while (__btrc_fast_str.large[scan].value) {\n      '
            '          __btrc_fast_large_slot moved = __btrc_fast_str.large[scan];\n  '
            '              size_t ideal = __btrc_fast_ptr_hash(moved.value) & mask;\n '
            '               if (((scan - ideal) & mask) >= ((scan - hole) & mask)) {\n'
            '                    __btrc_fast_str.large[hole] = moved;\n               '
            '     __btrc_fast_str.large[scan].value = NULL;\n                    hole '
            '= scan;\n                }\n                scan = (scan + 1u) & mask;\n   '
            '         }\n            free(to_free);\n            return;\n        }\n    '
            '    hole = (hole + 1u) & mask;\n    }\n#else\n    if (!value) return;\n    u'
            'intptr_t addr = (uintptr_t)(const void*)value;\n    if (addr > __BTRC_STR'
            '_LOAD(&__btrc_string_addr_bounds[0], memory_order_acquire)\n            |'
            '| (~addr) > __BTRC_STR_LOAD(&__btrc_string_addr_bounds[1], memory_order_'
            'acquire))\n        return;\n    size_t shard_index = __btrc_string_shard_i'
            'ndex(value);\n    if (__BTRC_STR_LOAD(\n            &__btrc_string_shard_l'
            'ocks[shard_index].count, memory_order_acquire) == 0)\n        return;\n   '
            ' __btrc_string_entry* removed = NULL;\n    __btrc_string_entry** retired_'
            'buckets = NULL;\n    __btrc_string_shard* shard = &__btrc_string_shards[s'
            'hard_index];\n    __btrc_string_shard_acquire(shard_index);\n    __btrc_st'
            'ring_entry** slot = __btrc_string_slot(value);\n    __btrc_string_entry* '
            'entry = *slot;\n    if (entry && entry->references > 1) {\n        entry->'
            'references--;\n    } else if (entry) {\n        *slot = entry->next;\n     '
            '   removed = entry;\n        size_t next_count = __BTRC_STR_LOAD(\n       '
            '     &__btrc_string_shard_locks[shard_index].count, memory_order_relaxed'
            ') - 1;\n        __BTRC_STR_STORE(\n            &__btrc_string_shard_locks['
            'shard_index].count, next_count, memory_order_release);\n        if (next_'
            'count == 0 && shard->buckets != NULL) {\n            retired_buckets = sh'
            'ard->buckets;\n            shard->buckets = NULL;\n            shard->buck'
            'et_count = 0;\n            memset(shard->inline_buckets, 0, sizeof(shard-'
            '>inline_buckets));\n        }\n    }\n    __btrc_string_shard_release(shard'
            '_index);\n    if (removed) {\n        free(removed->value);\n        free(r'
            'emoved);\n    }\n    free(retired_buckets);\n#endif\n}'
        ),
        depends_on=('__btrc_string_registry_slot', '__btrc_string_registry_lock', '__btrc_string_registry_count'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_live_count',
        c_source=(
            'static inline size_t __btrc_string_live_count(void) {\n#if defined(BTRC_S'
            'INGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    return __btrc_fa'
            'st_str.large_count;\n#else\n    size_t result = 0;\n    for (size_t i = 0; '
            'i < __BTRC_STRING_SHARD_COUNT; i++) {\n        result += __BTRC_STR_LOAD('
            '\n            &__btrc_string_shard_locks[i].count, memory_order_acquire);'
            '\n    }\n    return result;\n#endif\n}'
        ),
        depends_on=('__btrc_string_registry_lock_state', '__btrc_string_registry_count'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_string_or_empty',
        c_source=(
            'static inline const char* __btrc_string_or_empty(const char* s) {\n    re'
            'turn s ? s : "";\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_string_length',
        c_source=(
            'static inline int __btrc_string_length(const char* s) {\n    if (!s) retu'
            'rn 0;\n#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTI'
            'ME)\n    if (__btrc_fast_str_in_slab(s)) {\n        const __btrc_fast_str_'
            'hdr* hdr = __btrc_fast_str_header(s);\n        if (hdr->u.meta.length != '
            '0xFFFFFFFFu) return (int)hdr->u.meta.length;\n        return (int)strlen('
            's);\n    }\n    size_t length = 0;\n    while (length < 64 && s[length] != '
            "'\\0') length++;\n    if (length >= 64) {\n        /* The tail is read thro"
            'ugh an integer address for the reason given\n         * at __btrc_fast_st'
            'r_header: for a literal shorter than 64 bytes GCC\n         * keeps this '
            'branch and reports `s + 64` as past the literal\n         * (-Warray-boun'
            'ds). */\n        const char* tail = (const char*)((uintptr_t)(const void*'
            ')s + (uintptr_t)64u);\n        __btrc_fast_large_slot* entry = __btrc_fas'
            't_large_find(s);\n        if (entry) {\n            if (entry->length == 0'
            'xFFFFFFFFu) {\n                size_t full = 64 + strlen(tail);\n         '
            '       if (full > (size_t)INT_MAX) {\n                    fprintf(stderr,'
            ' "btrc: string length overflow\\n"); exit(1);\n                }\n         '
            '       entry->length = (unsigned int)full;\n            }\n            ret'
            'urn (int)entry->length;\n        }\n        length = 64 + strlen(tail);\n  '
            '  }\n    if (length > (size_t)INT_MAX) {\n        fprintf(stderr, "btrc: s'
            'tring length overflow\\n"); exit(1);\n    }\n    return (int)length;\n#else\n'
            '    /* Short strings are measured directly. A long tracked string is mea'
            'sured\n     * once and the answer kept on its registry entry, so a lexer '
            'or a line\n     * splitter walking a large text stays linear. */\n    size'
            "_t length = 0;\n    while (length < 64 && s[length] != '\\0') length++;\n  "
            '  if (length >= 64) {\n        length = 0;\n        uintptr_t addr = (uint'
            'ptr_t)(const void*)s;\n        if (addr <= __BTRC_STR_LOAD(&__btrc_string'
            '_addr_bounds[0], memory_order_acquire)\n                && (~addr) <= __B'
            'TRC_STR_LOAD(&__btrc_string_addr_bounds[1], memory_order_acquire)) {\n   '
            '         size_t shard_index = __btrc_string_shard_index(s);\n            '
            'if (__BTRC_STR_LOAD(\n                    &__btrc_string_shard_locks[shar'
            'd_index].count, memory_order_acquire) != 0) {\n                __btrc_str'
            'ing_shard_acquire(shard_index);\n                __btrc_string_entry* ent'
            'ry = *__btrc_string_slot(s);\n                if (entry) {\n              '
            '      if (entry->length == 0) entry->length = strlen(s);\n               '
            '     length = entry->length;\n                }\n                __btrc_st'
            'ring_shard_release(shard_index);\n            }\n        }\n        if (len'
            'gth == 0) length = strlen(s);\n    }\n    if (length > (size_t)INT_MAX) {\n'
            '        fprintf(stderr, "btrc: string length overflow\\n"); exit(1);\n    '
            '}\n    return (int)length;\n#endif\n}'
        ),
        depends_on=('__btrc_string_registry_slot', '__btrc_string_registry_lock'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_string_alloc',
        c_source=(
            'static inline char* __btrc_string_alloc(int length) {\n    if (length < 0'
            ') {\n        fprintf(stderr, "btrc: negative string allocation\\n"); exit('
            '1);\n    }\n#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_R'
            'UNTIME)\n    if (length <= 4079) return __btrc_fast_slab_alloc(length);\n '
            '   char* result = (char*)__btrc_safe_realloc(NULL, (size_t)length + 1);\n'
            "    result[length] = '\\0';\n    return __btrc_fast_large_adopt(result, (u"
            'nsigned int)length);\n#else\n    char* result = (char*)__btrc_safe_realloc'
            "(\n        NULL, (size_t)length + 1);\n    result[length] = '\\0';\n    char"
            '* adopted = __btrc_string_adopt(result);\n    if (!adopted) {\n        fpr'
            'intf(stderr, "btrc: string allocation adoption failed\\n"); exit(1);\n    '
            '}\n    return adopted;\n#endif\n}'
        ),
        depends_on=('__btrc_safe_realloc', '__btrc_string_adopt'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_ascii_upper',
        c_source=(
            'static inline char __btrc_ascii_upper(char value) {\n    unsigned char by'
            "te = (unsigned char)value;\n    return (byte >= 'a' && byte <= 'z') ? (ch"
            "ar)(byte - 'a' + 'A') : value;\n}"
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_ascii_lower',
        c_source=(
            'static inline char __btrc_ascii_lower(char value) {\n    unsigned char by'
            "te = (unsigned char)value;\n    return (byte >= 'A' && byte <= 'Z') ? (ch"
            "ar)(byte - 'A' + 'a') : value;\n}"
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_ascii_space',
        c_source=(
            'static inline bool __btrc_ascii_space(char value) {\n    unsigned char by'
            "te = (unsigned char)value;\n    return byte == ' ' || (byte >= '\\t' && by"
            "te <= '\\r');\n}"
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_substring',
        c_source=(
            'static inline char* __btrc_substring(const char* s, int start, int len) '
            '{\n    if (!s) return __btrc_string_alloc(0);\n    int slen = __btrc_strin'
            'g_length(s);\n    if (start < 0) start = 0;\n    if (start > slen) start ='
            ' slen;\n    if (len < 0) len = 0;\n    if (len > slen - start) len = slen '
            '- start;\n    char* result = __btrc_string_alloc(len);\n    /* The source '
            'is an integer address for the reason given at\n     * __btrc_fast_str_hea'
            'der: for a literal, GCC keeps the slab branch of\n     * __btrc_string_le'
            'ngth, where the length is unknown, and then reports\n     * this copy as '
            'reading past the literal (-Wstringop-overread). */\n    const char* from '
            '= (const char*)((uintptr_t)(const void*)s + (uintptr_t)start);\n    memcp'
            'y(result, from, (size_t)len);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_trim',
        c_source=(
            'static inline char* __btrc_trim(const char* s) {\n    if (!s) return __bt'
            'rc_string_alloc(0);\n    int slen = __btrc_string_length(s);\n    int star'
            't = 0;\n    while (start < slen && __btrc_ascii_space(s[start])) start++;'
            '\n    int end = slen;\n    while (end > start && __btrc_ascii_space(s[end '
            '- 1])) end--;\n    int length = end - start;\n    char* result = __btrc_st'
            'ring_alloc(length);\n    /* An integer address, as in __btrc_substring: G'
            'CC 16 otherwise reports\n     * the copy as reading past a literal (-Warr'
            'ay-bounds). */\n    const char* from = (const char*)((uintptr_t)(const vo'
            'id*)s + (uintptr_t)start);\n    memcpy(result, from, (size_t)length);\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_space'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_toUpper',
        c_source=(
            'static inline char* __btrc_toUpper(const char* s) {\n    if (!s) return _'
            '_btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    char* '
            'result = __btrc_string_alloc(len);\n    for (int i = 0; i < len; i++) res'
            'ult[i] = __btrc_ascii_upper(s[i]);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_upper'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_toLower',
        c_source=(
            'static inline char* __btrc_toLower(const char* s) {\n    if (!s) return _'
            '_btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    char* '
            'result = __btrc_string_alloc(len);\n    for (int i = 0; i < len; i++) res'
            'ult[i] = __btrc_ascii_lower(s[i]);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_lower'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_replace',
        c_source=(
            'static inline char* __btrc_replace(const char* s, const char* old, const'
            ' char* rep) {\n    if (!s) return __btrc_string_alloc(0);\n    if (!old ||'
            ' !old[0]) return __btrc_strdup(s);\n    if (!rep) rep = "";\n    int slen '
            '= __btrc_string_length(s);\n    int oldlen = __btrc_string_length(old);\n '
            '   int replen = __btrc_string_length(rep);\n    int matches = 0;\n    cons'
            't char* scan = s;\n    while ((scan = strstr(scan, old)) != NULL) { match'
            'es++; scan += oldlen; }\n    long long total = (long long)slen\n        + '
            '(long long)matches * ((long long)replen - (long long)oldlen);\n    if (to'
            'tal < 0 || total > INT_MAX) {\n        fprintf(stderr, "btrc: string repl'
            'ace overflow\\n"); exit(1);\n    }\n    char* result = __btrc_string_alloc('
            '(int)total);\n    const char* input = s;\n    char* output = result;\n    c'
            'onst char* found;\n    while ((found = strstr(input, old)) != NULL) {\n   '
            '     size_t prefix = (size_t)(found - input);\n        memcpy(output, inp'
            'ut, prefix); output += prefix;\n        memcpy(output, rep, (size_t)reple'
            'n); output += replen;\n        input = found + oldlen;\n    }\n    memcpy(o'
            'utput, input, strlen(input));\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_strdup'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_split',
        c_source=(
            'static inline char** __btrc_split(const char* s, const char* delim) {\n  '
            '  if (!s || !delim) { char** r = (char**)__btrc_safe_realloc(NULL, sizeo'
            'f(char*)); r[0] = NULL; return r; }\n    int slen = __btrc_string_length('
            's);\n    int dlen = __btrc_string_length(delim);\n    if (dlen == 0) { fpr'
            'intf(stderr, "Empty delimiter in split()\\n"); exit(1); }\n    int cap = 8'
            ';\n    char** result = (char**)__btrc_safe_realloc(NULL, sizeof(char*) * '
            '(size_t)cap);\n    int count = 0;\n    const char* p = s;\n    for (;;) {\n '
            '       const char* found = strstr(p, delim);\n        int offset = (int)('
            'p - s);\n        int seglen = found ? (int)(found - p) : slen - offset;\n '
            '       if (count > INT_MAX - 2) { fprintf(stderr, "btrc: split result ov'
            'erflow\\n"); exit(1); }\n        if (count + 2 > cap) {\n            if (ca'
            'p > INT_MAX / 2\n                    || (size_t)(cap * 2) > SIZE_MAX / si'
            'zeof(char*)) {\n                fprintf(stderr, "btrc: split result overf'
            'low\\n"); exit(1);\n            }\n            cap *= 2;\n            result'
            ' = (char**)__btrc_safe_realloc(\n                result, sizeof(char*) * '
            '(size_t)cap);\n        }\n        result[count] = __btrc_string_alloc(segl'
            'en);\n        memcpy(result[count], p, (size_t)seglen);\n        count++;\n'
            '        if (!found) break;\n        p = found + dlen;\n    }\n    result[co'
            'unt] = NULL;\n    return result;\n}'
        ),
        depends_on=('__btrc_safe_realloc', '__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_repeat',
        c_source=(
            'static inline char* __btrc_repeat(const char* s, int count) {\n    if (!s'
            ') return __btrc_string_alloc(0);\n    if (count <= 0) return __btrc_strin'
            'g_alloc(0);\n    int slen = __btrc_string_length(s);\n    if (slen == 0) r'
            'eturn __btrc_string_alloc(0);\n    if (slen > 0 && count > INT_MAX / slen'
            ') {\n        fprintf(stderr, "btrc: string repeat overflow\\n"); exit(1);\n'
            '    }\n    int total = slen * count;\n    char* result = __btrc_string_all'
            'oc(total);\n    for (int i = 0; i < count; i++)\n        memcpy(result + ('
            'size_t)i * (size_t)slen, s, (size_t)slen);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_reverse',
        c_source=(
            'static inline char* __btrc_reverse(const char* s) {\n    if (!s) return _'
            '_btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    char* '
            'result = __btrc_string_alloc(len);\n    for (int i = 0; i < len; i++) res'
            'ult[i] = s[len - 1 - i];\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_removePrefix',
        c_source=(
            'static inline char* __btrc_removePrefix(const char* s, const char* prefi'
            'x) {\n    if (!s) return __btrc_string_alloc(0);\n    if (!prefix) return '
            '__btrc_strdup(s);\n    int slen = __btrc_string_length(s);\n    int plen ='
            ' __btrc_string_length(prefix);\n    if (plen <= slen && memcmp(s, prefix,'
            ' (size_t)plen) == 0) {\n        int length = slen - plen;\n        char* r'
            'esult = __btrc_string_alloc(length);\n        memcpy(result, s + plen, (s'
            'ize_t)length);\n        return result;\n    }\n    return __btrc_strdup(s);'
            '\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_strdup'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_removeSuffix',
        c_source=(
            'static inline char* __btrc_removeSuffix(const char* s, const char* suffi'
            'x) {\n    if (!s) return __btrc_string_alloc(0);\n    if (!suffix) return '
            '__btrc_strdup(s);\n    int slen = __btrc_string_length(s);\n    int suflen'
            ' = __btrc_string_length(suffix);\n    if (suflen <= slen\n            && m'
            'emcmp(s + slen - suflen, suffix, (size_t)suflen) == 0) {\n        int len'
            'gth = slen - suflen;\n        char* result = __btrc_string_alloc(length);'
            '\n        memcpy(result, s, (size_t)length);\n        return result;\n    }'
            '\n    return __btrc_strdup(s);\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_strdup'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_capitalize',
        c_source=(
            'static inline char* __btrc_capitalize(const char* s) {\n    if (!s) retur'
            'n __btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    cha'
            'r* result = __btrc_string_alloc(len);\n    for (int i = 0; i < len; i++) '
            'result[i] = __btrc_ascii_lower(s[i]);\n    if (len > 0) result[0] = __btr'
            'c_ascii_upper(result[0]);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_lower', '__btrc_ascii_upper'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_title',
        c_source=(
            'static inline char* __btrc_title(const char* s) {\n    if (!s) return __b'
            'trc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    char* re'
            'sult = __btrc_string_alloc(len);\n    int cap_next = 1;\n    for (int i = '
            '0; i < len; i++) {\n        if (__btrc_ascii_space(s[i])) { result[i] = s'
            '[i]; cap_next = 1; }\n        else if (cap_next) { result[i] = __btrc_asc'
            'ii_upper(s[i]); cap_next = 0; }\n        else { result[i] = __btrc_ascii_'
            'lower(s[i]); }\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_lower', '__btrc_ascii_space', '__btrc_ascii_upper'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_swapCase',
        c_source=(
            'static inline char* __btrc_swapCase(const char* s) {\n    if (!s) return '
            '__btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    char*'
            ' result = __btrc_string_alloc(len);\n    for (int i = 0; i < len; i++) {\n'
            "        unsigned char byte = (unsigned char)s[i];\n        if (byte >= 'A"
            "' && byte <= 'Z') result[i] = __btrc_ascii_lower(s[i]);\n        else if "
            "(byte >= 'a' && byte <= 'z') result[i] = __btrc_ascii_upper(s[i]);\n     "
            '   else result[i] = s[i];\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_lower', '__btrc_ascii_upper'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_padLeft',
        c_source=(
            'static inline char* __btrc_padLeft(const char* s, int width, char fill) '
            '{\n    if (!s) return __btrc_string_alloc(0);\n    int len = __btrc_string'
            '_length(s);\n    int result_len = len >= width ? len : width;\n    char* r'
            'esult = __btrc_string_alloc(result_len);\n    int pad = result_len - len;'
            '\n    memset(result, (unsigned char)fill, (size_t)pad);\n    memcpy(result'
            ' + pad, s, (size_t)len);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_padRight',
        c_source=(
            'static inline char* __btrc_padRight(const char* s, int width, char fill)'
            ' {\n    if (!s) return __btrc_string_alloc(0);\n    int len = __btrc_strin'
            'g_length(s);\n    int result_len = len >= width ? len : width;\n    char* '
            'result = __btrc_string_alloc(result_len);\n    memcpy(result, s, (size_t)'
            'len);\n    memset(result + len, (unsigned char)fill, (size_t)(result_len '
            '- len));\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_center',
        c_source=(
            'static inline char* __btrc_center(const char* s, int width, char fill) {'
            '\n    if (!s) return __btrc_string_alloc(0);\n    int len = __btrc_string_'
            'length(s);\n    int result_len = len >= width ? len : width;\n    char* re'
            'sult = __btrc_string_alloc(result_len);\n    int left = (result_len - len'
            ') / 2;\n    int right = result_len - len - left;\n    memset(result, (unsi'
            'gned char)fill, (size_t)left);\n    memcpy(result + left, s, (size_t)len)'
            ';\n    memset(result + left + len, (unsigned char)fill, (size_t)right);\n '
            '   return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_lstrip',
        c_source=(
            'static inline char* __btrc_lstrip(const char* s) {\n    if (!s) return __'
            'btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    int sta'
            'rt = 0;\n    while (start < len && __btrc_ascii_space(s[start])) start++;'
            '\n    int result_len = len - start;\n    char* result = __btrc_string_allo'
            'c(result_len);\n    memcpy(result, s + start, (size_t)result_len);\n    re'
            'turn result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_space'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_rstrip',
        c_source=(
            'static inline char* __btrc_rstrip(const char* s) {\n    if (!s) return __'
            'btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n    while ('
            'len > 0 && __btrc_ascii_space(s[len - 1])) len--;\n    char* result = __b'
            'trc_string_alloc(len);\n    memcpy(result, s, (size_t)len);\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_ascii_space'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_zfill',
        c_source=(
            'static inline char* __btrc_zfill(const char* s, int width) {\n    if (!s)'
            ' return __btrc_string_alloc(0);\n    int len = __btrc_string_length(s);\n '
            '   int result_len = len >= width ? len : width;\n    char* result = __btr'
            "c_string_alloc(result_len);\n    int start = (len > 0 && (s[0] == '-' || "
            "s[0] == '+')) ? 1 : 0;\n    int pad = result_len - len;\n    if (start) re"
            "sult[0] = s[0];\n    memset(result + start, '0', (size_t)pad);\n    memcpy"
            '(result + start + pad, s + start, (size_t)(len - start));\n    return res'
            'ult;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_strcat',
        c_source=(
            'static inline char* __btrc_strcat(const char* a, const char* b) {\n    if'
            ' (!a && !b) return __btrc_string_alloc(0);\n    if (!a) return __btrc_str'
            'dup(b);\n    if (!b) return __btrc_strdup(a);\n    int left_len = __btrc_s'
            'tring_length(a);\n    int right_len = __btrc_string_length(b);\n    if (ri'
            'ght_len > INT_MAX - left_len) {\n        fprintf(stderr, "btrc: string co'
            'ncatenation overflow\\n"); exit(1);\n    }\n    int total = left_len + righ'
            't_len;\n    char* result = __btrc_string_alloc(total);\n    memcpy(result,'
            ' a, (size_t)left_len);\n    memcpy(result + left_len, b, (size_t)right_le'
            'n);\n    return result;\n}'
        ),
        depends_on=('__btrc_string_length', '__btrc_string_alloc', '__btrc_strdup'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_charAt',
        c_source=(
            'static inline char __btrc_charAt(const char* s, int idx) {\n    if (!s) {'
            ' fprintf(stderr, "String index on NULL\\n"); exit(1); }\n    int len = __b'
            'trc_string_length(s);\n    if (idx < 0 || idx >= len) { fprintf(stderr, "'
            'String index out of bounds: %d (length %d)\\n", idx, len); exit(1); }\n   '
            ' return s[idx];\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_indexOf',
        c_source=(
            'static inline int __btrc_indexOf(const char* s, const char* sub) {\n    i'
            'f (!s || !sub) return -1;\n    (void)__btrc_string_length(s);\n    (void)_'
            '_btrc_string_length(sub);\n    const char* found = strstr(s, sub);\n    re'
            'turn found ? (int)(found - s) : -1;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_lastIndexOf',
        c_source=(
            'static inline int __btrc_lastIndexOf(const char* s, const char* sub) {\n '
            '   if (!s || !sub) return -1;\n    int slen = __btrc_string_length(s);\n  '
            '  int sublen = __btrc_string_length(sub);\n    if (sublen == 0) return sl'
            'en;\n    for (int i = slen - sublen; i >= 0; i--) {\n        if (memcmp(s '
            '+ i, sub, (size_t)sublen) == 0) return i;\n    }\n    return -1;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isEmpty',
        c_source=(
            'static inline bool __btrc_isEmpty(const char* s) {\n    return !s || s[0]'
            " == '\\0';\n}"
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_startsWith',
        c_source=(
            'static inline bool __btrc_startsWith(const char* s, const char* prefix) '
            '{\n    if (!s || !prefix) return false;\n    int slen = __btrc_string_leng'
            'th(s);\n    int prefix_len = __btrc_string_length(prefix);\n    return pre'
            'fix_len <= slen\n        && memcmp(s, prefix, (size_t)prefix_len) == 0;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_endsWith',
        c_source=(
            'static inline bool __btrc_endsWith(const char* s, const char* suffix) {\n'
            '    if (!s || !suffix) return false;\n    int slen = __btrc_string_length'
            '(s);\n    int suffix_len = __btrc_string_length(suffix);\n    return suffi'
            'x_len <= slen\n        && memcmp(s + slen - suffix_len, suffix, (size_t)s'
            'uffix_len) == 0;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_strContains',
        c_source=(
            'static inline bool __btrc_strContains(const char* s, const char* sub) {\n'
            '    if (!s || !sub) return false;\n    (void)__btrc_string_length(s);\n   '
            ' (void)__btrc_string_length(sub);\n    return strstr(s, sub) != NULL;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_count',
        c_source=(
            'static inline int __btrc_count(const char* s, const char* sub) {\n    if '
            '(!s || !sub) return 0;\n    (void)__btrc_string_length(s);\n    int sublen'
            ' = __btrc_string_length(sub);\n    if (sublen == 0) return 0;\n    int cou'
            'nt = 0;\n    const char* cursor = s;\n    while ((cursor = strstr(cursor, '
            'sub)) != NULL) {\n        count++; cursor += sublen;\n    }\n    return cou'
            'nt;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_find',
        c_source=(
            'static inline int __btrc_find(const char* s, const char* sub, int start)'
            ' {\n    if (!s || !sub) return -1;\n    int len = __btrc_string_length(s);'
            '\n    int sublen = __btrc_string_length(sub);\n    if (start < 0) start = '
            '0;\n    if (start > len) return -1;\n    if (sublen == 0) return start;\n  '
            '  /* The search starts back from the measured end, not forward from s. A'
            '\n     * constant start past the end of a literal is already refused abov'
            'e, but\n     * gcc cannot see that bound through the length helper, and `'
            's + start`\n     * would then make it report -Warray-bounds on that dead '
            'path. */\n    const char* end = s + len;\n    const char* found = strstr(e'
            'nd - (len - start), sub);\n    return found ? (int)(found - s) : -1;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isDigitStr',
        c_source=(
            'static inline bool __btrc_isDigitStr(const char* s) {\n    if (!s || !*s)'
            " return false;\n    for (; *s; s++) if (*s < '0' || *s > '9') return fals"
            'e;\n    return true;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isAlphaStr',
        c_source=(
            'static inline bool __btrc_isAlphaStr(const char* s) {\n    if (!s || !*s)'
            ' return false;\n    for (; *s; s++) {\n        unsigned char byte = (unsig'
            "ned char)*s;\n        if (!((byte >= 'A' && byte <= 'Z')\n                "
            "|| (byte >= 'a' && byte <= 'z'))) return false;\n    }\n    return true;\n}"
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isBlank',
        c_source=(
            'static inline bool __btrc_isBlank(const char* s) {\n    if (!s) return tr'
            'ue;\n    for (; *s; s++) if (!__btrc_ascii_space(*s)) return false;\n    r'
            'eturn true;\n}'
        ),
        depends_on=('__btrc_ascii_space',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isUpper',
        c_source=(
            "static inline bool __btrc_isUpper(const char* s) {\n    if (!s || *s == '"
            "\\0') return false;\n    for (; *s; s++) {\n        unsigned char byte = (u"
            "nsigned char)*s;\n        if (!(byte >= 'A' && byte <= 'Z') && !__btrc_as"
            'cii_space(*s))\n            return false;\n    }\n    return true;\n}'
        ),
        depends_on=('__btrc_ascii_space',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isLower',
        c_source=(
            "static inline bool __btrc_isLower(const char* s) {\n    if (!s || *s == '"
            "\\0') return false;\n    for (; *s; s++) {\n        unsigned char byte = (u"
            "nsigned char)*s;\n        if (!(byte >= 'a' && byte <= 'z') && !__btrc_as"
            'cii_space(*s))\n            return false;\n    }\n    return true;\n}'
        ),
        depends_on=('__btrc_ascii_space',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_isAlnumStr',
        c_source=(
            'static inline bool __btrc_isAlnumStr(const char* s) {\n    if (!s || *s ='
            "= '\\0') return false;\n    for (; *s; s++) {\n        unsigned char byte ="
            " (unsigned char)*s;\n        if (!((byte >= '0' && byte <= '9')\n         "
            "       || (byte >= 'A' && byte <= 'Z')\n                || (byte >= 'a' &"
            "& byte <= 'z'))) return false;\n    }\n    return true;\n}"
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_utf8_charlen',
        c_source=(
            'static inline int __btrc_utf8_charlen(const char* s) {\n    if (!s) retur'
            'n 0;\n    int length = __btrc_string_length(s);\n    int count = 0;\n    in'
            't index = 0;\n    while (index < length) {\n        int remaining = length'
            ' - index;\n        unsigned char c0 = (unsigned char)s[index];\n        un'
            'signed char c1 = remaining > 1 ? (unsigned char)s[index + 1] : 0;\n      '
            '  unsigned char c2 = remaining > 2 ? (unsigned char)s[index + 2] : 0;\n  '
            '      unsigned char c3 = remaining > 3 ? (unsigned char)s[index + 3] : 0'
            ';\n        int advance = 1;\n        if (c0 >= 0xC2 && c0 <= 0xDF\n        '
            '        && c1 >= 0x80 && c1 <= 0xBF) advance = 2;\n        else if (((c0 '
            '== 0xE0 && c1 >= 0xA0 && c1 <= 0xBF)\n                    || (c0 >= 0xE1 '
            '&& c0 <= 0xEC && c1 >= 0x80 && c1 <= 0xBF)\n                    || (c0 =='
            ' 0xED && c1 >= 0x80 && c1 <= 0x9F)\n                    || (c0 >= 0xEE &&'
            ' c0 <= 0xEF && c1 >= 0x80 && c1 <= 0xBF))\n                && c2 >= 0x80 '
            '&& c2 <= 0xBF) advance = 3;\n        else if (((c0 == 0xF0 && c1 >= 0x90 '
            '&& c1 <= 0xBF)\n                    || (c0 >= 0xF1 && c0 <= 0xF3 && c1 >='
            ' 0x80 && c1 <= 0xBF)\n                    || (c0 == 0xF4 && c1 >= 0x80 &&'
            ' c1 <= 0x8F))\n                && c2 >= 0x80 && c2 <= 0xBF\n              '
            '  && c3 >= 0x80 && c3 <= 0xBF) advance = 4;\n        index += advance;\n  '
            '      count++;\n    }\n    return count;\n}'
        ),
        depends_on=('__btrc_string_length',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_charLen',
        c_source=(
            'static inline int __btrc_charLen(const char* s) {\n    return __btrc_utf8'
            '_charlen(s);\n}'
        ),
        depends_on=('__btrc_utf8_charlen',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_parseLong',
        c_source=(
            'static inline long __btrc_parseLong(const char* s) {\n    if (!s) return '
            "0;\n    while (*s == ' ' || *s == '\\t' || *s == '\\n'\n            || *s =="
            " '\\r' || *s == '\\v' || *s == '\\f') ++s;\n    bool negative = false;\n    i"
            "f (*s == '-' || *s == '+') { negative = *s == '-'; ++s; }\n    unsigned l"
            'ong limit = negative\n        ? (unsigned long)LONG_MAX + 1UL : (unsigned'
            ' long)LONG_MAX;\n    unsigned long value = 0UL;\n    bool any = false;\n   '
            " while (*s >= '0' && *s <= '9') {\n        unsigned long digit = (unsigne"
            "d long)(*s - '0');\n        any = true;\n        if (value > (limit - digi"
            't) / 10UL)\n            return negative ? LONG_MIN : LONG_MAX;\n        va'
            'lue = value * 10UL + digit;\n        ++s;\n    }\n    if (!any) return 0L;\n'
            '    if (!negative) return (long)value;\n    if (value == (unsigned long)L'
            'ONG_MAX + 1UL) return LONG_MIN;\n    return -(long)value;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_parseInt',
        c_source=(
            'static inline int __btrc_parseInt(const char* s) {\n    long value = __bt'
            'rc_parseLong(s);\n    if (value > INT_MAX) return INT_MAX;\n    if (value '
            '< INT_MIN) return INT_MIN;\n    return (int)value;\n}'
        ),
        depends_on=('__btrc_parseLong',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_parseBool',
        c_source=(
            'static inline bool __btrc_parseBool(const char* s) {\n    return s && *s '
            '!= \'\\0\' && strcmp(s, "false") != 0\n        && strcmp(s, "0") != 0;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_intToString',
        c_source=(
            'static inline char* __btrc_intToString(int n) {\n    char* buf = __btrc_s'
            'tring_alloc(31);\n    snprintf(buf, 32, "%d", n);\n    return buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_longToString',
        c_source=(
            'static inline char* __btrc_longToString(long n) {\n    char* buf = __btrc'
            '_string_alloc(31);\n    snprintf(buf, 32, "%ld", n);\n    return buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_longLongToString',
        c_source=(
            'static inline char* __btrc_longLongToString(long long n) {\n    char* buf'
            ' = __btrc_string_alloc(31);\n    snprintf(buf, 32, "%lld", n);\n    return'
            ' buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_uintToString',
        c_source=(
            'static inline char* __btrc_uintToString(unsigned int n) {\n    char* buf '
            '= __btrc_string_alloc(31);\n    snprintf(buf, 32, "%u", n);\n    return bu'
            'f;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_ulongToString',
        c_source=(
            'static inline char* __btrc_ulongToString(unsigned long n) {\n    char* bu'
            'f = __btrc_string_alloc(31);\n    snprintf(buf, 32, "%lu", n);\n    return'
            ' buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_ulongLongToString',
        c_source=(
            'static inline char* __btrc_ulongLongToString(unsigned long long n) {\n   '
            ' char* buf = __btrc_string_alloc(31);\n    snprintf(buf, 32, "%llu", n);\n'
            '    return buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_floatToString',
        c_source=(
            'static inline char* __btrc_floatToString(float f) {\n    char* buf = __bt'
            'rc_string_alloc(63);\n    snprintf(buf, 64, "%g", (double)f);\n    return '
            'buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_doubleToString',
        c_source=(
            'static inline char* __btrc_doubleToString(double d) {\n    char* buf = __'
            'btrc_string_alloc(63);\n    snprintf(buf, 64, "%g", d);\n    return buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_longDoubleToString',
        c_source=(
            'static inline char* __btrc_longDoubleToString(long double d) {\n    char*'
            ' buf = __btrc_string_alloc(63);\n    snprintf(buf, 64, "%Lg", d);\n    ret'
            'urn buf;\n}'
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string',
        name='__btrc_charToString',
        c_source=(
            'static inline char* __btrc_charToString(char c) {\n    char* buf = __btrc'
            "_string_alloc(1);\n    buf[0] = c; buf[1] = '\\0';\n    return buf;\n}"
        ),
        depends_on=('__btrc_string_alloc',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_tls_state',
        c_source=(
            '/* One thread-local record for exceptions and managed values. */\ntypedef'
            ' struct {\n    /* Error-return exception state (docs/design/error-return-'
            "exceptions.md,\n     * section 2.2). error_pending is the record's first "
            "field: a function that\n     * can observe an error loads the record's ad"
            'dress once and tests the flag\n     * through it. foreign_wait counts the'
            ' frames of this thread that are\n     * inside a call whose callee may be'
            ' foreign and that test the flag when it\n     * returns. native_entry_dep'
            "th is non-zero while a thread entry owns this\n     * thread's managed st"
            'ate. */\n    int error_pending;\n    int foreign_wait;\n    int native_entr'
            'y_depth;\n    char error_msg[1024];\n    int arc_topology_depth;\n    int a'
            'rc_draining;\n    int arc_stripe;\n    void* arc_deferred_head;\n    void* '
            'arc_deferred_tail;\n    void* arc_incoming_free;\n    int arc_incoming_fre'
            'e_count;\n    void (*abandon_drain_callback)(void);\n    void** abandon_qu'
            'eue;\n    int abandon_count;\n    int abandon_cap;\n} __btrc_tls_record;\n#i'
            'fdef BTRC_SINGLE_THREADED\nstatic __btrc_tls_record __btrc_tls;\n#else\nsta'
            'tic _Thread_local __btrc_tls_record __btrc_tls;\n#endif'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=('__btrc_tls_record',),
        provided_objects=('__btrc_tls',),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_copy_error_message',
        c_source=(
            'static inline void __btrc_copy_error_message(\n        char* destination,'
            ' size_t capacity, const char* source) {\n    if (!destination || capacity'
            " == 0) return;\n    if (!source) {\n        destination[0] = '\\0';\n       "
            ' return;\n    }\n    size_t length = 0;\n    while (length < capacity - 1 &'
            "& source[length] != '\\0') length++;\n    memmove(destination, source, len"
            "gth);\n    destination[length] = '\\0';\n}"
        ),
        depends_on=(),
        required_headers=('string.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_callback_types',
        c_source=(
            '/* Type-erased ARC metadata shared by ownership paths. Macro parameters '
            'use\n * reserved names: this helper is always emitted, and the reference '
            'compiler\n * reads its text for the type names it keeps alive. */\n#ifdef '
            'BTRC_SINGLE_THREADED\ntypedef int __btrc_arc_count;\n#define __BTRC_ARC_AT'
            '(__btrc_t) __btrc_t\n#define __BTRC_AL(__btrc_p, __btrc_mo) (*(__btrc_p))'
            '\n#define __BTRC_AS(__btrc_p, __btrc_v, __btrc_mo) ((void)(*(__btrc_p) = '
            '(__btrc_v)))\n#else\ntypedef _Atomic int __btrc_arc_count;\n#define __BTRC_'
            'ARC_AT(__btrc_t) _Atomic(__btrc_t)\n#define __BTRC_AL(__btrc_p, __btrc_mo'
            ') atomic_load_explicit((__btrc_p), (__btrc_mo))\n#define __BTRC_AS(__btrc'
            '_p, __btrc_v, __btrc_mo) atomic_store_explicit((__btrc_p), (__btrc_v), ('
            '__btrc_mo))\n#endif\ntypedef struct __btrc_arc_type __btrc_arc_type;\ntyped'
            'ef struct __btrc_arc_incoming __btrc_arc_incoming;\ntypedef enum {\n    __'
            'BTRC_ARC_LIVE = 1,\n    __BTRC_ARC_QUEUED = 2,\n    __BTRC_ARC_DESTROYING '
            '= 3\n} __btrc_arc_state;\ntypedef struct __btrc_arc_header {\n    __btrc_ar'
            'c_count rc;\n    __btrc_arc_count edge_rc;\n    /* One current incoming-ed'
            'ge owner, or self as a full-snapshot sentinel. */\n    __BTRC_ARC_AT(void'
            '*) live_witness;\n    const __btrc_arc_type* type;\n    __btrc_arc_incomin'
            'g* incoming;\n    void* deferred_next;\n    unsigned char suppress_hook;\n '
            '   __BTRC_ARC_AT(unsigned char) in_suspects;\n    /* Bit 15: per-object e'
            'dge spinlock; bits 0..14: active witness-walk pins. */\n    __BTRC_ARC_AT'
            '(unsigned short) pin_lock;\n    __BTRC_ARC_AT(int) state;\n    __BTRC_ARC_'
            'AT(unsigned char) witness_root;\n    __BTRC_ARC_AT(unsigned long long) li'
            've_epoch;\n} __btrc_arc_header;\nstruct __btrc_arc_incoming {\n    void* ow'
            'ner;\n    __btrc_arc_incoming* next;\n};\ntypedef void (*__btrc_destroy_fn)'
            '(void*);\ntypedef void* (*__btrc_arc_slot_access_fn)(\n    volatile void*,'
            ' void*, void*, int);\ntypedef void (*__btrc_field_visit_fn)(\n    volatile'
            ' void*, __btrc_arc_slot_access_fn,\n    const __btrc_arc_type*, void*);\nt'
            'ypedef void (*__btrc_visit_fn)(\n    void*, __btrc_field_visit_fn, void*)'
            ';\ntypedef void (*__btrc_hook_fn)(void*);\ntypedef int (*__btrc_hook_guard'
            '_fn)(\n    __btrc_hook_fn, void*, char*, size_t);\ntypedef void (*__btrc_r'
            'aise_fn)(const char*);\ntypedef struct {\n    const char* name;\n    const '
            'void* methods;\n} __btrc_interface_entry;\nstruct __btrc_arc_type {\n    __'
            'btrc_visit_fn visit;\n    __btrc_destroy_fn destroy;\n    __btrc_hook_fn h'
            'ook;\n    __btrc_hook_guard_fn guard;\n    __btrc_raise_fn raise;\n    cons'
            't __btrc_interface_entry* interfaces;\n    size_t interface_count;\n};'
        ),
        depends_on=(),
        required_headers=('stdatomic.h',),
        provided_types=('__btrc_arc_count', '__btrc_arc_type', '__btrc_interface_entry', '__btrc_arc_incoming', '__btrc_arc_state', '__btrc_arc_header', '__btrc_destroy_fn', '__btrc_arc_slot_access_fn', '__btrc_field_visit_fn', '__btrc_visit_fn', '__btrc_hook_fn', '__btrc_hook_guard_fn', '__btrc_raise_fn'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_suspect_state',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n#d'
            'efine __btrc_arc_auto_cycles_due() (0)\n#else\n/* ARC cycle detection: sus'
            'pect buffer */\nstatic void** __btrc_suspects = NULL;\nstatic int __btrc_s'
            'uspect_count = 0;\nstatic __BTRC_ARC_AT(int) __btrc_suspect_count_atomic '
            '= 0;\nstatic __BTRC_ARC_AT(unsigned long long) __btrc_s_adds = 0;\nstatic '
            '__BTRC_ARC_AT(unsigned long long) __btrc_s_last = 0;\nstatic __BTRC_ARC_A'
            'T(unsigned long long) __btrc_cycle_collections_atomic = 0;\nstatic __btrc'
            '_visit_fn* __btrc_visit_table = NULL;\nstatic __btrc_destroy_fn* __btrc_d'
            'estroy_table = NULL;\nstatic void** __btrc_suspect_keys = NULL;\n/* Buffer'
            ' index of the suspect held at each hash slot, so forgetting one never\n *'
            ' scans the buffer. */\nstatic int* __btrc_suspect_slots = NULL;\nstatic in'
            't __btrc_suspect_key_cap = 0;\nstatic inline int __btrc_arc_auto_cycles_d'
            'ue(void) {\n    int n = __BTRC_AL(&__btrc_suspect_count_atomic, memory_or'
            'der_relaxed);\n    if (n <= 0) return 0;\n    if (n >= 256) return 1;\n    '
            'unsigned long long a = __BTRC_AL(&__btrc_s_adds, memory_order_acquire), '
            'l = __BTRC_AL(&__btrc_s_last, memory_order_acquire);\n    return a >= l &'
            '& (a - l) >= 128ULL;\n}\n#endif'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_suspect_capacity',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static int __btrc_suspect_cap = 0;\n#endif'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_ptr_hash',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n#d'
            'efine __btrc_ptr_hash(ptr) \\\n    ((size_t)(((((uintptr_t)(ptr)) ^ (((uin'
            'tptr_t)(ptr)) >> 17)) \\\n        ^ ((((uintptr_t)(ptr)) ^ (((uintptr_t)(p'
            'tr)) >> 17)) >> 9))))\n#else\nstatic inline size_t __btrc_ptr_hash(const v'
            'oid* ptr) {\n    uintptr_t value = (uintptr_t)ptr;\n    value ^= value >> '
            '17;\n    value ^= value >> 9;\n    return (size_t)value;\n}\n#endif'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_header_of',
        c_source=(
            'static inline __btrc_arc_header* __btrc_arc_header_of(void* object) {\n  '
            '  return (__btrc_arc_header*)object;\n}'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_type_of',
        c_source=(
            'static inline const __btrc_arc_type* __btrc_arc_type_of(\n        void* o'
            'bject, const __btrc_arc_type* fallback) {\n    if (object && __btrc_arc_h'
            'eader_of(object)->type)\n        return __btrc_arc_header_of(object)->typ'
            'e;\n    return fallback;\n}'
        ),
        depends_on=('__btrc_arc_header_of',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_validate',
        c_source=(
            '/* Header invariants are checked on every retain, release and edge move.'
            '\n * That is a debugging aid, not a memory-safety boundary: the checks co'
            "st\n * about a twentieth of a compiled program's time, so they stay on un"
            'der a\n * sanitizer or BTRC_ARC_CHECKS and are compiled out otherwise. */'
            '\n#if defined(BTRC_ARC_CHECKS) || defined(__SANITIZE_ADDRESS__) || define'
            'd(__SANITIZE_THREAD__)\n#define __BTRC_ARC_CHECKS 1\n#elif defined(__has_f'
            'eature)\n#if __has_feature(address_sanitizer) || __has_feature(thread_san'
            'itizer)\n#define __BTRC_ARC_CHECKS 1\n#endif\n#endif\n#if !defined(__BTRC_AR'
            'C_CHECKS) || (defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_R'
            'UNTIME))\n#define __btrc_arc_validate(object) ((void)(object))\n#else\nstat'
            'ic inline void __btrc_arc_validate(void* object) {\n    if (!object) retu'
            'rn;\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    in'
            't state = __BTRC_AL(&header->state, memory_order_acquire);\n    int erc ='
            ' __BTRC_AL(&header->edge_rc, memory_order_acquire);\n    int rc = __BTRC_'
            'AL(&header->rc, memory_order_acquire);\n    void* witness = __BTRC_AL(&he'
            'ader->live_witness, memory_order_relaxed);\n    int live = state == __BTR'
            'C_ARC_LIVE\n        && rc > 0 && erc >= 0\n        && erc <= rc\n        &&'
            ' header->deferred_next == NULL && !header->suppress_hook;\n    int queued'
            ' = state == __BTRC_ARC_QUEUED\n        && rc == 0 && erc == 0\n        && '
            'witness == NULL && header->incoming == NULL;\n    int destroying = state '
            '== __BTRC_ARC_DESTROYING\n        && rc == 0 && erc == 0\n        && witne'
            'ss == NULL && header->incoming == NULL\n        && header->deferred_next '
            '== NULL && !header->suppress_hook;\n    if ((!live && !queued && !destroy'
            'ing) || !header->type\n            || !header->type->destroy\n            '
            '|| (header->type->hook\n                && (!header->type->guard || !head'
            'er->type->raise))) {\n        fprintf(stderr, "btrc: invalid ARC header\\n'
            '");\n        exit(1);\n    }\n}\n#endif'
        ),
        depends_on=('__btrc_arc_header_of',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_validate_unlocked',
        c_source=(
            '#if !defined(__BTRC_ARC_CHECKS) || (defined(BTRC_SINGLE_THREADED) && def'
            'ined(BTRC_BATCH_FAST_RUNTIME))\n#define __btrc_arc_validate_unlocked(obje'
            'ct) ((void)(object))\n#else\nstatic inline void __btrc_arc_validate_unlock'
            'ed(void* object) {\n    if (!object) return;\n    __btrc_arc_header* heade'
            'r = __btrc_arc_header_of(object);\n    int state = __BTRC_AL(&header->sta'
            'te, memory_order_acquire);\n    int rc = __BTRC_AL(&header->rc, memory_or'
            'der_acquire);\n    int erc = __BTRC_AL(&header->edge_rc, memory_order_acq'
            'uire);\n    int live = state == __BTRC_ARC_LIVE\n        && rc > 0 && erc '
            '>= 0\n        && header->deferred_next == NULL && !header->suppress_hook;'
            '\n    int queued = state == __BTRC_ARC_QUEUED && rc == 0 && erc == 0;\n   '
            ' int destroying = state == __BTRC_ARC_DESTROYING\n        && rc == 0 && e'
            'rc == 0\n        && header->deferred_next == NULL && !header->suppress_ho'
            'ok;\n    if ((!live && !queued && !destroying) || !header->type\n         '
            '   || !header->type->destroy\n            || (header->type->hook\n        '
            '        && (!header->type->guard || !header->type->raise))) {\n        fp'
            'rintf(stderr, "btrc: invalid ARC header\\n");\n        exit(1);\n    }\n}\n#e'
            'ndif'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_arc_validate'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_suspect_locked',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n#d'
            'efine __btrc_suspect_locked(obj, visit, destroy) \\\n    ((void)(obj), (vo'
            'id)(visit), (void)(destroy), \\\n        (void)__btrc_safe_realloc, (void)'
            '__btrc_arc_type_of)\n#else\nstatic int __btrc_suspect_next_capacity(\n     '
            '   int capacity, const char* message) {\n    if (capacity < 0 || capacity'
            ' > INT_MAX / 2) {\n        fprintf(stderr, "btrc: %s\\n", message);\n      '
            '  exit(1);\n    }\n    return capacity ? capacity * 2 : 256;\n}\nstatic size'
            '_t __btrc_suspect_capacity_bytes(\n        int capacity, size_t element_s'
            'ize, const char* message) {\n    if (capacity < 0 || (element_size != 0\n '
            '           && (size_t)capacity > SIZE_MAX / element_size)) {\n        fpr'
            'intf(stderr, "btrc: %s\\n", message);\n        exit(1);\n    }\n    return ('
            'size_t)capacity * element_size;\n}\nstatic void __btrc_grow_suspect_keys_l'
            'ocked(void) {\n    int cap = __btrc_suspect_next_capacity(\n        __btrc'
            '_suspect_key_cap, "cycle suspect hash overflow");\n    size_t bytes = __b'
            'trc_suspect_capacity_bytes(\n        cap, sizeof(void*), "cycle suspect h'
            'ash size overflow");\n    size_t slot_bytes = __btrc_suspect_capacity_byt'
            'es(\n        cap, sizeof(int), "cycle suspect hash size overflow");\n    v'
            'oid** keys = (void**)__btrc_safe_calloc(1, bytes);\n    int* slots = (int'
            '*)__btrc_safe_calloc(1, slot_bytes);\n    for (int i = 0; i < __btrc_susp'
            'ect_count; i++) {\n        size_t index = __btrc_ptr_hash(__btrc_suspects'
            '[i]) & ((size_t)cap - 1);\n        while (keys[index]) index = (index + 1'
            ') & ((size_t)cap - 1);\n        keys[index] = __btrc_suspects[i];\n       '
            ' slots[index] = i;\n    }\n    free(__btrc_suspect_keys);\n    free(__btrc_'
            'suspect_slots);\n    __btrc_suspect_keys = keys;\n    __btrc_suspect_slots'
            ' = slots;\n    __btrc_suspect_key_cap = cap;\n}\nstatic inline void __btrc_'
            'suspect_locked(void* obj, __btrc_visit_fn visit,\n                       '
            '    __btrc_destroy_fn destroy) {\n    if (!obj) return;\n    __btrc_arc_va'
            'lidate(obj);\n    __btrc_arc_header* header = __btrc_arc_header_of(obj);\n'
            '    if (__BTRC_AL(&header->rc, memory_order_acquire)\n            > __BTR'
            'C_AL(&header->edge_rc, memory_order_acquire))\n        return;\n    __btrc'
            '_arc_type fallback = {\n        .visit = visit, .destroy = destroy,\n     '
            '   .hook = NULL, .guard = NULL, .raise = NULL};\n    const __btrc_arc_typ'
            'e* type = __btrc_arc_type_of(obj, &fallback);\n    if (!type || !type->vi'
            'sit || !type->destroy) return;\n    if (__btrc_suspect_count < 0 || __btr'
            'c_suspect_count == INT_MAX\n            || __btrc_suspect_cap < 0\n       '
            '     || __btrc_suspect_count > __btrc_suspect_cap) {\n        fprintf(std'
            'err, "btrc: cycle suspect overflow\\n");\n        exit(1);\n    }\n    if (_'
            '_btrc_suspect_key_cap == 0\n            || __btrc_suspect_count >= __btrc'
            '_suspect_key_cap / 2)\n        __btrc_grow_suspect_keys_locked();\n    siz'
            'e_t key = __btrc_ptr_hash(obj)\n        & ((size_t)__btrc_suspect_key_cap'
            ' - 1);\n    while (__btrc_suspect_keys[key]) {\n        if (__btrc_suspect'
            '_keys[key] == obj) return;\n        key = (key + 1) & ((size_t)__btrc_sus'
            'pect_key_cap - 1);\n    }\n    if (__btrc_suspect_count >= __btrc_suspect_'
            'cap) {\n        int new_cap = __btrc_suspect_next_capacity(\n            _'
            '_btrc_suspect_cap, "cycle suspect overflow");\n        size_t object_byte'
            's = __btrc_suspect_capacity_bytes(\n            new_cap, sizeof(void*), "'
            'cycle suspect size overflow");\n        size_t visit_bytes = __btrc_suspe'
            'ct_capacity_bytes(\n            new_cap, sizeof(__btrc_visit_fn),\n       '
            '     "cycle suspect size overflow");\n        size_t destroy_bytes = __bt'
            'rc_suspect_capacity_bytes(\n            new_cap, sizeof(__btrc_destroy_fn'
            '),\n            "cycle suspect size overflow");\n        __btrc_suspects ='
            ' (void**)__btrc_safe_realloc(\n            __btrc_suspects, object_bytes)'
            ';\n        __btrc_visit_table = (__btrc_visit_fn*)__btrc_safe_realloc(\n  '
            '          __btrc_visit_table, visit_bytes);\n        __btrc_destroy_table'
            ' = (__btrc_destroy_fn*)__btrc_safe_realloc(\n            __btrc_destroy_t'
            'able, destroy_bytes);\n        __btrc_suspect_cap = new_cap;\n    }\n    __'
            'btrc_suspects[__btrc_suspect_count] = obj;\n    __btrc_visit_table[__btrc'
            '_suspect_count] = type->visit;\n    __btrc_destroy_table[__btrc_suspect_c'
            'ount] = type->destroy;\n    __btrc_suspect_keys[key] = obj;\n    __btrc_su'
            'spect_slots[key] = __btrc_suspect_count;\n    __btrc_suspect_count++;\n   '
            ' __BTRC_AS(&header->in_suspects, 1, memory_order_release);\n#ifdef BTRC_S'
            'INGLE_THREADED\n    __btrc_s_adds++;\n#else\n    atomic_fetch_add_explicit('
            '&__btrc_s_adds, 1ULL, memory_order_release);\n#endif\n    __BTRC_AS(\n     '
            '   &__btrc_suspect_count_atomic, __btrc_suspect_count, memory_order_rele'
            'ase);\n}\n#endif'
        ),
        depends_on=('__btrc_suspect_state', '__btrc_suspect_capacity', '__btrc_ptr_hash', '__btrc_safe_calloc', '__btrc_safe_realloc', '__btrc_arc_type_of', '__btrc_arc_validate'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_incoming_teardown_pending',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static int __btrc_arc_incoming_teardown_pending(\n        void* object) {'
            '\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    if (!'
            'header->incoming) return 0;\n    for (__btrc_arc_incoming* edge = header-'
            '>incoming;\n            edge; edge = edge->next) {\n        void* owner = '
            'edge->owner;\n        if (!owner || owner == object) return 0;\n        __'
            'btrc_arc_validate_unlocked(owner);\n        if (__BTRC_AL(\n              '
            '  &__btrc_arc_header_of(owner)->state, memory_order_acquire)\n           '
            '     != __BTRC_ARC_DESTROYING)\n            return 0;\n    }\n    return 1;'
            '\n}\n#endif'
        ),
        depends_on=('__btrc_arc_validate', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_reverse_state',
        c_source=(
            '/* Scratch state for exact reverse-root classification. */\n#if !defined('
            'BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\nstatic void**'
            ' __btrc_reverse_queue = NULL;\nstatic int __btrc_reverse_queue_cap = 0;\ns'
            'tatic void** __btrc_reverse_keys = NULL;\nstatic unsigned int* __btrc_rev'
            'erse_marks = NULL;\nstatic int __btrc_reverse_key_cap = 0;\nstatic __BTRC_'
            'ARC_AT(int) __btrc_reverse_count = 0;\nstatic unsigned int __btrc_reverse'
            '_epoch = 0;\n#endif'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_reverse_proves_live',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static int __btrc_reverse_next_capacity(\n        int capacity, const cha'
            'r* message) {\n    if (capacity < 0 || capacity > INT_MAX / 2) {\n        '
            'fprintf(stderr, "btrc: %s\\n", message);\n        exit(1);\n    }\n    retur'
            'n capacity ? capacity * 2 : 256;\n}\nstatic size_t __btrc_reverse_capacity'
            '_bytes(\n        int capacity, size_t element_size, const char* message) '
            '{\n    if (capacity < 0 || (element_size != 0\n            && (size_t)capa'
            'city > SIZE_MAX / element_size)) {\n        fprintf(stderr, "btrc: %s\\n",'
            ' message);\n        exit(1);\n    }\n    return (size_t)capacity * element_'
            'size;\n}\nstatic void __btrc_reverse_reserve_queue(int needed) {\n    if (n'
            'eeded < 0 || __btrc_reverse_queue_cap < 0) {\n        fprintf(stderr, "bt'
            'rc: reverse ARC queue overflow\\n");\n        exit(1);\n    }\n    if (neede'
            'd <= __btrc_reverse_queue_cap) return;\n    int cap = __btrc_reverse_queu'
            'e_cap;\n    while (cap < needed)\n        cap = __btrc_reverse_next_capaci'
            'ty(\n            cap, "reverse ARC queue overflow");\n    size_t bytes = _'
            '_btrc_reverse_capacity_bytes(\n        cap, sizeof(void*), "reverse ARC q'
            'ueue size overflow");\n    __btrc_reverse_queue = (void**)__btrc_safe_rea'
            'lloc(\n        __btrc_reverse_queue, bytes);\n    __btrc_reverse_queue_cap'
            ' = cap;\n}\nstatic void __btrc_reverse_grow_keys(int count) {\n    int cap '
            '= __btrc_reverse_next_capacity(\n        __btrc_reverse_key_cap, "reverse'
            ' ARC hash overflow");\n    size_t key_bytes = __btrc_reverse_capacity_byt'
            'es(\n        cap, sizeof(void*), "reverse ARC hash size overflow");\n    s'
            'ize_t mark_bytes = __btrc_reverse_capacity_bytes(\n        cap, sizeof(un'
            'signed int), "reverse ARC hash size overflow");\n    void** keys = (void*'
            '*)__btrc_safe_calloc(1, key_bytes);\n    unsigned int* marks = (unsigned '
            'int*)__btrc_safe_calloc(1, mark_bytes);\n    for (int i = 0; i < count; i'
            '++) {\n        void* object = __btrc_reverse_queue[i];\n        size_t slo'
            't = __btrc_ptr_hash(object) & ((size_t)cap - 1);\n        while (marks[sl'
            'ot] == __btrc_reverse_epoch)\n            slot = (slot + 1) & ((size_t)ca'
            'p - 1);\n        marks[slot] = __btrc_reverse_epoch;\n        keys[slot] ='
            ' object;\n    }\n    free(__btrc_reverse_keys);\n    free(__btrc_reverse_ma'
            'rks);\n    __btrc_reverse_keys = keys;\n    __btrc_reverse_marks = marks;\n'
            '    __btrc_reverse_key_cap = cap;\n}\nstatic int __btrc_reverse_add(void* '
            'object, int* count_ref) {\n    if (!object) return 0;\n    int count = *co'
            'unt_ref;\n    if (count < 0 || count == INT_MAX) {\n        fprintf(stderr'
            ', "btrc: reverse ARC count overflow\\n");\n        exit(1);\n    }\n    if ('
            '__btrc_reverse_key_cap == 0\n            || count >= __btrc_reverse_key_c'
            'ap / 2)\n        __btrc_reverse_grow_keys(count);\n    size_t slot = __btr'
            'c_ptr_hash(object)\n        & ((size_t)__btrc_reverse_key_cap - 1);\n    w'
            'hile (__btrc_reverse_marks[slot] == __btrc_reverse_epoch) {\n        if ('
            '__btrc_reverse_keys[slot] == object) return 0;\n        slot = (slot + 1)'
            ' & ((size_t)__btrc_reverse_key_cap - 1);\n    }\n    __btrc_reverse_reserv'
            'e_queue(count + 1);\n    __btrc_reverse_marks[slot] = __btrc_reverse_epoc'
            'h;\n    __btrc_reverse_keys[slot] = object;\n    __btrc_reverse_queue[coun'
            't++] = object;\n    *count_ref = count;\n    __BTRC_AS(&__btrc_reverse_cou'
            'nt, count, memory_order_relaxed);\n    return 1;\n}\nstatic int __btrc_arc_'
            'reverse_proves_live(void* object) {\n    int count = 0;\n    __BTRC_AS(&__'
            'btrc_reverse_count, 0, memory_order_relaxed);\n    __btrc_reverse_epoch++'
            ';\n    if (__btrc_reverse_epoch == 0) {\n        if (__btrc_reverse_marks)'
            ' {\n            size_t bytes = __btrc_reverse_capacity_bytes(\n           '
            '     __btrc_reverse_key_cap, sizeof(unsigned int),\n                "reve'
            'rse ARC hash size overflow");\n            memset(__btrc_reverse_marks, 0'
            ', bytes);\n        }\n        __btrc_reverse_epoch = 1;\n    }\n    void* pr'
            'eferred = object;\n    while (preferred && __btrc_reverse_add(preferred, '
            '&count)) {\n        __btrc_arc_validate(preferred);\n        __btrc_arc_he'
            'ader* header = __btrc_arc_header_of(preferred);\n        if (__BTRC_AL(&h'
            'eader->rc, memory_order_acquire)\n                > __BTRC_AL(&header->ed'
            'ge_rc, memory_order_acquire))\n            return 1;\n        void* witnes'
            's = __BTRC_AL(&header->live_witness, memory_order_acquire);\n        if ('
            'witness == preferred) break;\n        preferred = witness;\n    }\n    for '
            '(int head = 0; head < count; head++) {\n        void* current = __btrc_re'
            'verse_queue[head];\n        __btrc_arc_validate(current);\n        __btrc_'
            'arc_header* header = __btrc_arc_header_of(current);\n        if (__BTRC_A'
            'L(&header->rc, memory_order_acquire)\n                > __BTRC_AL(&header'
            '->edge_rc, memory_order_acquire))\n            return 1;\n        for (__b'
            'trc_arc_incoming* edge = header->incoming;\n                edge; edge = '
            'edge->next)\n            __btrc_reverse_add(edge->owner, &count);\n    }\n '
            '   return 0;\n}\n#endif'
        ),
        depends_on=('__btrc_arc_reverse_state', '__btrc_arc_validate', '__btrc_ptr_hash', '__btrc_safe_calloc', '__btrc_safe_realloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_forget_suspect',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static void __btrc_forget_suspect(void* obj) {\n    if (!obj || __btrc_su'
            'spect_key_cap == 0) return;\n    size_t mask = (size_t)__btrc_suspect_key'
            '_cap - 1;\n    size_t hole = __btrc_ptr_hash(obj) & mask;\n    while (__bt'
            'rc_suspect_keys[hole]\n            && __btrc_suspect_keys[hole] != obj)\n '
            '       hole = (hole + 1) & mask;\n    if (!__btrc_suspect_keys[hole]) ret'
            'urn;\n    int index = __btrc_suspect_slots[hole];\n    __btrc_suspect_keys'
            '[hole] = NULL;\n    size_t scan = (hole + 1) & mask;\n    while (__btrc_su'
            'spect_keys[scan]) {\n        void* displaced = __btrc_suspect_keys[scan];'
            '\n        int displaced_index = __btrc_suspect_slots[scan];\n        __btr'
            'c_suspect_keys[scan] = NULL;\n        size_t target = __btrc_ptr_hash(dis'
            'placed) & mask;\n        while (__btrc_suspect_keys[target])\n            '
            'target = (target + 1) & mask;\n        __btrc_suspect_keys[target] = disp'
            'laced;\n        __btrc_suspect_slots[target] = displaced_index;\n        s'
            'can = (scan + 1) & mask;\n    }\n    if (index < 0 || index >= __btrc_susp'
            'ect_count\n            || __btrc_suspects[index] != obj) {\n        fprint'
            'f(stderr, "btrc: cycle suspect buffer out of sync\\n");\n        exit(1);\n'
            '    }\n    int last = --__btrc_suspect_count;\n    __BTRC_AS(\n        &__b'
            'trc_arc_header_of(obj)->in_suspects, 0, memory_order_release);\n    __BTR'
            'C_AS(\n        &__btrc_suspect_count_atomic, __btrc_suspect_count, memory'
            '_order_release);\n    if (index == last) return;\n    void* moved = __btrc'
            '_suspects[last];\n    __btrc_suspects[index] = moved;\n    __btrc_visit_ta'
            'ble[index] = __btrc_visit_table[last];\n    __btrc_destroy_table[index] ='
            ' __btrc_destroy_table[last];\n    size_t moved_slot = __btrc_ptr_hash(mov'
            'ed) & mask;\n    while (__btrc_suspect_keys[moved_slot] != moved) {\n     '
            '   if (!__btrc_suspect_keys[moved_slot]) {\n            fprintf(stderr, "'
            'btrc: cycle suspect hash lost a suspect\\n");\n            exit(1);\n      '
            '  }\n        moved_slot = (moved_slot + 1) & mask;\n    }\n    __btrc_suspe'
            'ct_slots[moved_slot] = index;\n}\n#endif'
        ),
        depends_on=('__btrc_suspect_state', '__btrc_ptr_hash', '__btrc_arc_header_of'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_deferred_state',
        c_source=(
            '/* Per-thread intrusive FIFO for terminal ARC work. */\n/* __btrc_tls.arc'
            '_deferred_head and __btrc_tls.arc_deferred_tail live in the thread-local'
            ' record __btrc_tls. */\n\n#if defined(BTRC_SINGLE_THREADED) && defined(BTR'
            'C_BATCH_FAST_RUNTIME)\nstatic inline _Noreturn void __btrc_arc_raise_unlo'
            'cked(\n        const __btrc_arc_type* type, const char* message) {\n    (v'
            'oid)type;\n    fprintf(stderr, "Unhandled exception: %s\\n", message);\n   '
            ' exit(1);\n}\n\nstatic inline void __btrc_arc_enqueue_locked(void* object) '
            '{\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    head'
            'er->state = __BTRC_ARC_QUEUED;\n    if (__btrc_tls.arc_deferred_tail) {\n '
            '       __btrc_arc_header_of(__btrc_tls.arc_deferred_tail)->deferred_next'
            ' = object;\n    } else {\n        __btrc_tls.arc_deferred_head = object;\n '
            '   }\n    __btrc_tls.arc_deferred_tail = object;\n}\n#else\nstatic _Noreturn'
            ' void __btrc_arc_raise_unlocked(\n        const __btrc_arc_type* type, co'
            'nst char* message) {\n    (void)type;\n    fprintf(stderr, "Unhandled exce'
            'ption: %s\\n", message);\n    exit(1);\n}\n\nstatic void __btrc_arc_enqueue_l'
            'ocked(void* object) {\n    __btrc_arc_header* header = __btrc_arc_header_'
            'of(object);\n    if (__BTRC_AL(&header->state, memory_order_acquire) != _'
            '_BTRC_ARC_LIVE\n            || __BTRC_AL(&header->rc, memory_order_acquir'
            'e) != 0\n            || __BTRC_AL(&header->edge_rc, memory_order_acquire)'
            ' != 0\n            || header->incoming != NULL || header->deferred_next !'
            '= NULL) {\n        fprintf(stderr, "btrc: invalid ARC enqueue\\n");\n      '
            '  exit(1);\n    }\n    __BTRC_AS(&header->live_witness, NULL, memory_order'
            '_relaxed);\n    __BTRC_AS(&header->state, __BTRC_ARC_QUEUED, memory_order'
            '_release);\n    if (__btrc_tls.arc_deferred_tail) {\n        __btrc_arc_he'
            'ader_of(__btrc_tls.arc_deferred_tail)->deferred_next = object;\n    } els'
            'e {\n        __btrc_tls.arc_deferred_head = object;\n    }\n    __btrc_tls.'
            'arc_deferred_tail = object;\n}\n#endif'
        ),
        depends_on=('__btrc_tls_state', '__btrc_arc_callback_types', '__btrc_arc_header_of'),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_lock_state',
        c_source=(
            '/* Striped snapshot gate + per-object locks (order: gate < slot < obj < '
            'suspect). */\n#define __BTRC_ARC_STRIPE_COUNT 64\n#define __BTRC_ARC_SLOT_'
            'LOCK_STRIPES 512\n#define __BTRC_ARC_OBJ_LOCK_BIT ((unsigned short)0x8000'
            'u)\n#define __BTRC_ARC_PIN_MASK ((unsigned short)0x7FFFu)\n\n#ifdef BTRC_SI'
            'NGLE_THREADED\ntypedef struct __btrc_arc_shared_locks {\n    unsigned long'
            ' long live_epoch;\n} __btrc_arc_shared_locks;\n\n#ifndef BTRC_BATCH_FAST_RU'
            'NTIME\nstatic __btrc_arc_shared_locks __btrc_arc_shared;\n#endif\n\n#define '
            '__btrc_arc_lock_relax() ((void)0)\n#define __btrc_arc_lock_backoff(spins)'
            ' ((void)(spins))\n#define __btrc_arc_spin_lock(word) ((void)(word))\n#defi'
            'ne __btrc_arc_spin_unlock(word) ((void)(word))\n#define __btrc_arc_lock_r'
            'aw() ((void)0)\n#define __btrc_arc_unlock_raw() ((void)0)\n#define __btrc_'
            'arc_my_stripe() ((size_t)0)\n\n#ifdef BTRC_BATCH_FAST_RUNTIME\n#define __bt'
            'rc_arc_cur_epoch() (1ULL)\n#define __btrc_arc_bump_epoch() ((void)0)\n#els'
            'e\n#define __btrc_arc_cur_epoch() (__btrc_arc_shared.live_epoch + 1ULL)\n#'
            'define __btrc_arc_bump_epoch() ((void)(++__btrc_arc_shared.live_epoch))\n'
            '#endif\n#define __btrc_arc_stripe_for(tls_ptr) ((void)(tls_ptr), (size_t)'
            '0)\n\n#define __btrc_arc_drain_all_mutators() ((void)0)\n#define __btrc_arc'
            '_any_topology_active() (__btrc_tls.arc_topology_depth > 0)\n\n#define __bt'
            'rc_arc_suspect_lock() ((void)0)\n#define __btrc_arc_suspect_unlock() ((vo'
            'id)0)\n#define __btrc_arc_slot_stripe(ptr) ((void)(ptr), (size_t)0)\n#defi'
            'ne __btrc_arc_slot_lock(stripe) ((void)(stripe))\n#define __btrc_arc_slot'
            '_unlock(stripe) ((void)(stripe))\n#define __btrc_arc_obj_lock(object) ((v'
            'oid)(object))\n#define __btrc_arc_obj_unlock(object) ((void)(object))\n#de'
            'fine __btrc_arc_lock_objs(a, b, c, out, count_out) do { \\\n    (void)(a);'
            ' (void)(b); (void)(c); (void)(out); \\\n    (count_out) = 0; \\\n} while (0)'
            '\n#define __btrc_arc_unlock_objs(objs, count) do { \\\n    (void)(objs); (v'
            'oid)(count); \\\n} while (0)\n#else\ntypedef struct __btrc_arc_stripe {\n    '
            '_Alignas(128) _Atomic int active;\n    _Atomic int topo_entering;\n    _At'
            'omic int topology;\n    _Atomic int drains;\n} __btrc_arc_stripe;\n\ntypedef'
            ' struct __btrc_arc_pad_lock {\n    _Alignas(128) _Atomic int word;\n} __bt'
            'rc_arc_pad_lock;\n\ntypedef struct __btrc_arc_shared_locks {\n    __btrc_ar'
            'c_stripe stripes[__BTRC_ARC_STRIPE_COUNT];\n    __btrc_arc_pad_lock slot_'
            'locks[__BTRC_ARC_SLOT_LOCK_STRIPES];\n    _Alignas(128) _Atomic int suspe'
            'ct_lock;\n    _Atomic unsigned int next_stripe;\n    _Atomic unsigned long'
            ' long live_epoch;\n} __btrc_arc_shared_locks;\n\nstatic _Atomic int __btrc_'
            'arc_lock_word = 0;\nstatic __btrc_arc_shared_locks __btrc_arc_shared;\n\n#i'
            'f !defined(BTRC_FREESTANDING)\n#if defined(_WIN32)\n#if !defined(_WINBASE_'
            ') && !defined(_SYNCHAPI_H_) && !defined(_PROCESSTHREADSAPI_H_)\nextern in'
            't SwitchToThread(void);\nextern void Sleep(unsigned long dwMilliseconds);'
            '\n#endif\n#else\nextern int sched_yield(void);\n#endif\n#endif\nstatic inline '
            'void __btrc_arc_lock_relax(void) {\n#if defined(__aarch64__) || defined(_'
            '_arm__)\n    __asm__ __volatile__("yield" ::: "memory");\n#elif (defined(_'
            '_x86_64__) || defined(__i386__)) && (defined(__GNUC__) || defined(__clan'
            'g__))\n    __asm__ __volatile__("pause" ::: "memory");\n#endif\n}\nstatic vo'
            'id __btrc_arc_lock_backoff(unsigned int* spins) {\n    unsigned int s = *'
            'spins;\n    if (s < 32u) { for (unsigned int i = 0u, r = 1u << (s < 3u ? '
            's : 3u); i < r; i++) __btrc_arc_lock_relax(); *spins = s + 1u; return; }'
            '\n#if defined(BTRC_FREESTANDING)\n    __btrc_arc_lock_relax();\n#elif defin'
            'ed(_WIN32)\n    if (s < 64u) { (void)SwitchToThread(); *spins = s + 1u; }'
            ' else Sleep(1u);\n#else\n    if (s < 64u) { (void)sched_yield(); *spins = '
            's + 1u; }\n#if defined(CLOCK_REALTIME)\n    else { long ns = 50000L << (s '
            '- 64u < 4u ? s - 64u : 4u); struct timespec req = { .tv_sec = 0, .tv_nse'
            'c = ns > 1000000L ? 1000000L : ns }; (void)nanosleep(&req, NULL); if (s '
            '< 68u) *spins = s + 1u; }\n#else\n    else (void)sched_yield();\n#endif\n#en'
            'dif\n}\nstatic inline void __btrc_arc_spin_lock(_Atomic int* word) {\n    f'
            'or (unsigned int spins = 0u;;) {\n        if (!atomic_exchange_explicit(w'
            'ord, 1, memory_order_acquire))\n            return;\n        while (atomic'
            '_load_explicit(word, memory_order_relaxed))\n            __btrc_arc_lock_'
            'backoff(&spins);\n    }\n}\n\nstatic inline void __btrc_arc_spin_unlock(_Ato'
            'mic int* word) {\n    atomic_store_explicit(word, 0, memory_order_release'
            ');\n}\n\nstatic void __btrc_arc_lock_raw(void) {\n    __btrc_arc_spin_lock(&'
            '__btrc_arc_lock_word);\n}\n\nstatic void __btrc_arc_unlock_raw(void) {\n    '
            '__btrc_arc_spin_unlock(&__btrc_arc_lock_word);\n}\n\nstatic inline size_t _'
            '_btrc_arc_my_stripe(void) {\n    int stripe = __btrc_tls.arc_stripe;\n    '
            'if (stripe > 0) return (size_t)(stripe - 1);\n    size_t assigned = (size'
            '_t)atomic_fetch_add_explicit(\n        &__btrc_arc_shared.next_stripe, 1u'
            ', memory_order_relaxed)\n        & (__BTRC_ARC_STRIPE_COUNT - 1);\n    __b'
            'trc_tls.arc_stripe = (int)(assigned + 1);\n    return assigned;\n}\n\n#defin'
            'e __btrc_arc_cur_epoch() \\\n    (atomic_load_explicit(&__btrc_arc_shared.'
            'live_epoch, memory_order_seq_cst) + 1ULL)\n#define __btrc_arc_bump_epoch('
            ') \\\n    ((void)atomic_fetch_add_explicit(&__btrc_arc_shared.live_epoch, '
            '1ULL, memory_order_seq_cst))\n#define __btrc_arc_stripe_for(tls_ptr) \\\n  '
            '  ((tls_ptr)->arc_stripe > 0 ? (size_t)((tls_ptr)->arc_stripe - 1) : __b'
            'trc_arc_my_stripe())\n\nstatic inline void __btrc_arc_drain_all_mutators(v'
            'oid) {\n    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUNT; i++)\n        '
            'for (unsigned int spins = 0u; atomic_load_explicit(\n                &__b'
            'trc_arc_shared.stripes[i].active, memory_order_seq_cst) != 0;)\n         '
            '   __btrc_arc_lock_backoff(&spins);\n}\n\nstatic inline int __btrc_arc_any_'
            'topology_active(void) {\n    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COU'
            'NT; i++) {\n        for (unsigned int spins = 0u; atomic_load_explicit(\n '
            '               &__btrc_arc_shared.stripes[i].topo_entering, memory_order'
            '_seq_cst) != 0;)\n            __btrc_arc_lock_backoff(&spins);\n        if'
            ' (atomic_load_explicit(\n                &__btrc_arc_shared.stripes[i].to'
            'pology, memory_order_seq_cst) != 0)\n            return 1;\n    }\n    retu'
            'rn 0;\n}\n\n#define __btrc_arc_suspect_lock() \\\n    __btrc_arc_spin_lock(&_'
            '_btrc_arc_shared.suspect_lock)\n#define __btrc_arc_suspect_unlock() \\\n   '
            ' __btrc_arc_spin_unlock(&__btrc_arc_shared.suspect_lock)\n#define __btrc_'
            'arc_slot_stripe(ptr) \\\n    ((size_t)((((uintptr_t)(ptr) >> 4) ^ ((uintpt'
            'r_t)(ptr) >> 13) \\\n        ^ ((uintptr_t)(ptr) >> 22)) & (__BTRC_ARC_SLO'
            'T_LOCK_STRIPES - 1)))\n#define __btrc_arc_slot_lock(stripe) \\\n    __btrc_'
            'arc_spin_lock(&__btrc_arc_shared.slot_locks[(stripe)].word)\n#define __bt'
            'rc_arc_slot_unlock(stripe) \\\n    __btrc_arc_spin_unlock(&__btrc_arc_shar'
            'ed.slot_locks[(stripe)].word)\n#define __btrc_arc_obj_lock(object) do { \\'
            '\n    _Atomic unsigned short* __btrc_pl = &__btrc_arc_header_of(object)->'
            'pin_lock; \\\n    for (unsigned int __btrc_spins = 0u;;) { \\\n        if (!'
            '(atomic_fetch_or_explicit( \\\n                __btrc_pl, __BTRC_ARC_OBJ_L'
            'OCK_BIT, memory_order_acquire) \\\n                & __BTRC_ARC_OBJ_LOCK_B'
            'IT)) \\\n            break; \\\n        while (atomic_load_explicit(__btrc_p'
            'l, memory_order_relaxed) \\\n                & __BTRC_ARC_OBJ_LOCK_BIT) \\\n'
            '            __btrc_arc_lock_backoff(&__btrc_spins); \\\n    } \\\n} while (0'
            ')\n#define __btrc_arc_obj_unlock(object) \\\n    ((void)atomic_fetch_and_ex'
            'plicit( \\\n        &__btrc_arc_header_of(object)->pin_lock, \\\n        __B'
            'TRC_ARC_PIN_MASK, memory_order_release))\n#define __btrc_arc_lock_objs(a,'
            ' b, c, out, count_out) do { \\\n    void* __btrc_raw[3]; \\\n    int __btrc_'
            'n = 0; \\\n    if ((a)) __btrc_raw[__btrc_n++] = (a); \\\n    if ((b)) __btr'
            'c_raw[__btrc_n++] = (b); \\\n    if ((c)) __btrc_raw[__btrc_n++] = (c); \\\n'
            '    for (int __btrc_i = 1; __btrc_i < __btrc_n; __btrc_i++) { \\\n        '
            'void* __btrc_key = __btrc_raw[__btrc_i]; \\\n        int __btrc_j = __btrc'
            '_i - 1; \\\n        while (__btrc_j >= 0 \\\n                && (uintptr_t)_'
            '_btrc_raw[__btrc_j] > (uintptr_t)__btrc_key) { \\\n            __btrc_raw['
            '__btrc_j + 1] = __btrc_raw[__btrc_j]; \\\n            __btrc_j--; \\\n      '
            '  } \\\n        __btrc_raw[__btrc_j + 1] = __btrc_key; \\\n    } \\\n    int _'
            '_btrc_cnt = 0; \\\n    for (int __btrc_i = 0; __btrc_i < __btrc_n; __btrc_'
            'i++) { \\\n        if (__btrc_cnt == 0 || __btrc_raw[__btrc_i] != (out)[__'
            'btrc_cnt - 1]) { \\\n            (out)[__btrc_cnt] = __btrc_raw[__btrc_i];'
            ' \\\n            __btrc_arc_obj_lock((out)[__btrc_cnt]); \\\n            __b'
            'trc_cnt++; \\\n        } \\\n    } \\\n    (count_out) = __btrc_cnt; \\\n} while'
            ' (0)\n#define __btrc_arc_unlock_objs(objs, count) do { \\\n    for (int __b'
            'trc_i = (count) - 1; __btrc_i >= 0; __btrc_i--) \\\n        __btrc_arc_obj'
            '_unlock((objs)[__btrc_i]); \\\n} while (0)\n#endif'
        ),
        depends_on=('__btrc_tls_state', '__btrc_arc_header_of'),
        required_headers=('stdatomic.h', 'stdint.h', 'time.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_snapshot_state',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static __BTRC_ARC_AT(int) __btrc_arc_snapshotting = 0;\n#endif'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_shutdown_state',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static __BTRC_ARC_AT(int) __btrc_arc_shutdown = 0;\n#endif'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_mutation_lock',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n#d'
            'efine __btrc_arc_mutator_enter(stripe) ((void)(stripe))\n#define __btrc_a'
            'rc_mutator_leave(stripe) ((void)(stripe))\n#elif defined(BTRC_SINGLE_THRE'
            'ADED)\n#define __btrc_arc_mutator_enter(stripe) do { \\\n    (void)(stripe)'
            '; \\\n    if (__btrc_tls.arc_topology_depth <= 0 && __btrc_arc_shutdown) {'
            ' \\\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n"); \\\n  '
            '      exit(1); \\\n    } \\\n} while (0)\n#define __btrc_arc_mutator_leave(st'
            'ripe) ((void)(stripe))\n#else\nstatic inline void __btrc_arc_mutator_enter'
            '(size_t stripe) {\n    if (__btrc_tls.arc_topology_depth > 0) return;\n   '
            ' for (unsigned int spins = 0u;;) {\n        if (atomic_load_explicit(&__b'
            'trc_arc_shutdown, memory_order_relaxed)) {\n            fprintf(stderr, "'
            'btrc: ARC operation after shutdown\\n");\n            exit(1);\n        }\n '
            '       atomic_fetch_add_explicit(\n            &__btrc_arc_shared.stripes'
            '[stripe].active, 1, memory_order_seq_cst);\n        if (!atomic_load_expl'
            'icit(\n                &__btrc_arc_snapshotting, memory_order_seq_cst))\n '
            '           return;\n        atomic_fetch_sub_explicit(\n            &__btr'
            'c_arc_shared.stripes[stripe].active, 1, memory_order_release);\n        w'
            'hile (atomic_load_explicit(\n                &__btrc_arc_snapshotting, me'
            'mory_order_acquire))\n            __btrc_arc_lock_backoff(&spins);\n    }\n'
            '}\n\nstatic inline void __btrc_arc_mutator_leave(size_t stripe) {\n    if ('
            '__btrc_tls.arc_topology_depth > 0) return;\n    atomic_fetch_sub_explicit'
            '(\n        &__btrc_arc_shared.stripes[stripe].active, 1, memory_order_rel'
            'ease);\n}\n#endif'
        ),
        depends_on=('__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_shutdown_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_cycle_collector_state',
        c_source=(
            '\n/* ARC cycle collector: typed graph snapshot, O(vertices + edges). */\n#'
            'if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\nt'
            'ypedef struct {\n    void* object;\n    __btrc_visit_fn visit;\n    __btrc_'
            'destroy_fn destroy;\n    int internal;\n    int first_edge;\n    unsigned c'
            'har live;\n    unsigned char state;\n    unsigned char root;\n} __btrc_cycl'
            'e_vertex;\ntypedef struct {\n    volatile void* slot_storage;\n    __btrc_a'
            'rc_slot_access_fn access;\n    int source;\n    int target;\n    int next;\n'
            '} __btrc_cycle_edge;\ntypedef struct {\n    __btrc_cycle_vertex* vertices;'
            '\n    __btrc_cycle_edge* edges;\n    int* queue;\n    int vertex_count;\n   '
            ' int vertex_cap;\n    int edge_count;\n    int edge_cap;\n    int queue_cap'
            ';\n    int queue_count;\n    int source;\n    void** object_keys;\n    int* '
            'object_values;\n    unsigned int* object_marks;\n    int object_cap;\n    u'
            'nsigned int object_epoch;\n    volatile void** slot_keys;\n    int* slot_v'
            'alues;\n    unsigned int* slot_marks;\n    int slot_cap;\n    unsigned int '
            'slot_epoch;\n} __btrc_cycle_context;\nstatic __btrc_cycle_context __btrc_c'
            'ycle_scratch;\nstatic int __btrc_collecting = 0;\n#endif\n'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_graph_primitives',
        c_source=(
            '\n#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)'
            '\nstatic void __btrc_cycle_fail(const char* message) {\n    fprintf(stderr'
            ', "btrc: %s\\n", message);\n    exit(1);\n}\nstatic int __btrc_cycle_next_ca'
            'pacity(\n        int capacity, const char* message) {\n    if (capacity < '
            '0 || capacity > INT_MAX / 2)\n        __btrc_cycle_fail(message);\n    ret'
            'urn capacity ? capacity * 2 : 256;\n}\nstatic size_t __btrc_cycle_capacity'
            '_bytes(\n        int capacity, size_t element_size, const char* message) '
            '{\n    if (capacity < 0 || (element_size != 0\n            && (size_t)capa'
            'city > SIZE_MAX / element_size))\n        __btrc_cycle_fail(message);\n   '
            ' return (size_t)capacity * element_size;\n}\nstatic void __btrc_cycle_next'
            '_epoch(\n        unsigned int* epoch, unsigned int* marks, int cap) {\n   '
            ' (*epoch)++;\n    if (*epoch == 0) {\n        if (marks) {\n            siz'
            'e_t bytes = __btrc_cycle_capacity_bytes(\n                cap, sizeof(uns'
            'igned int), "cycle epoch size overflow");\n            memset(marks, 0, b'
            'ytes);\n        }\n        *epoch = 1;\n    }\n}\nstatic void __btrc_cycle_re'
            'serve_vertices(\n        __btrc_cycle_context* context, int needed) {\n   '
            ' if (needed < 0 || context->vertex_cap < 0)\n        __btrc_cycle_fail("c'
            'ycle vertex overflow");\n    if (needed <= context->vertex_cap) return;\n '
            '   int cap = context->vertex_cap;\n    while (cap < needed)\n        cap ='
            ' __btrc_cycle_next_capacity(cap, "cycle vertex overflow");\n    size_t by'
            'tes = __btrc_cycle_capacity_bytes(\n        cap, sizeof(__btrc_cycle_vert'
            'ex), "cycle vertex size overflow");\n    context->vertices = (__btrc_cycl'
            'e_vertex*)__btrc_safe_realloc(\n        context->vertices, bytes);\n    co'
            'ntext->vertex_cap = cap;\n}\nstatic void __btrc_cycle_reserve_edges(\n     '
            '   __btrc_cycle_context* context, int needed) {\n    if (needed < 0 || co'
            'ntext->edge_cap < 0)\n        __btrc_cycle_fail("cycle edge overflow");\n '
            '   if (needed <= context->edge_cap) return;\n    int cap = context->edge_'
            'cap;\n    while (cap < needed)\n        cap = __btrc_cycle_next_capacity(c'
            'ap, "cycle edge overflow");\n    size_t bytes = __btrc_cycle_capacity_byt'
            'es(\n        cap, sizeof(__btrc_cycle_edge), "cycle edge size overflow");'
            '\n    context->edges = (__btrc_cycle_edge*)__btrc_safe_realloc(\n        c'
            'ontext->edges, bytes);\n    context->edge_cap = cap;\n}\nstatic void __btrc'
            '_cycle_reserve_queue(\n        __btrc_cycle_context* context, int needed)'
            ' {\n    if (needed < 0 || context->queue_cap < 0)\n        __btrc_cycle_fa'
            'il("cycle queue overflow");\n    if (needed <= context->queue_cap) return'
            ';\n    int cap = context->queue_cap;\n    while (cap < needed)\n        cap'
            ' = __btrc_cycle_next_capacity(cap, "cycle queue overflow");\n    size_t b'
            'ytes = __btrc_cycle_capacity_bytes(\n        cap, sizeof(int), "cycle que'
            'ue size overflow");\n    context->queue = (int*)__btrc_safe_realloc(\n    '
            '    context->queue, bytes);\n    context->queue_cap = cap;\n}\nstatic void '
            '__btrc_cycle_push_queue(\n        __btrc_cycle_context* context, int valu'
            'e) {\n    if (context->queue_count < 0 || context->queue_count == INT_MAX'
            ')\n        __btrc_cycle_fail("cycle queue overflow");\n    __btrc_cycle_re'
            'serve_queue(context, context->queue_count + 1);\n    context->queue[conte'
            'xt->queue_count++] = value;\n}\nstatic void __btrc_cycle_grow_objects(__bt'
            'rc_cycle_context* context) {\n    int cap = __btrc_cycle_next_capacity(\n '
            '       context->object_cap, "cycle object hash overflow");\n    size_t ke'
            'y_bytes = __btrc_cycle_capacity_bytes(\n        cap, sizeof(void*), "cycl'
            'e object hash size overflow");\n    size_t value_bytes = __btrc_cycle_cap'
            'acity_bytes(\n        cap, sizeof(int), "cycle object hash size overflow"'
            ');\n    size_t mark_bytes = __btrc_cycle_capacity_bytes(\n        cap, siz'
            'eof(unsigned int), "cycle object hash size overflow");\n    void** keys ='
            ' (void**)__btrc_safe_calloc(1, key_bytes);\n    int* values = (int*)__btr'
            'c_safe_realloc(NULL, value_bytes);\n    unsigned int* marks = (unsigned i'
            'nt*)__btrc_safe_calloc(1, mark_bytes);\n    for (int i = 0; i < context->'
            'vertex_count; i++) {\n        void* object = context->vertices[i].object;'
            '\n        size_t slot = __btrc_ptr_hash(object) & ((size_t)cap - 1);\n    '
            '    while (marks[slot] == context->object_epoch)\n            slot = (slo'
            't + 1) & ((size_t)cap - 1);\n        marks[slot] = context->object_epoch;'
            '\n        keys[slot] = object;\n        values[slot] = i;\n    }\n    free(c'
            'ontext->object_keys);\n    free(context->object_values);\n    free(context'
            '->object_marks);\n    context->object_keys = keys;\n    context->object_va'
            'lues = values;\n    context->object_marks = marks;\n    context->object_ca'
            'p = cap;\n}\nstatic int __btrc_cycle_find_object(\n        __btrc_cycle_con'
            'text* context, void* object) {\n    if (context->object_cap == 0) return '
            '-1;\n    size_t slot = __btrc_ptr_hash(object)\n        & ((size_t)context'
            '->object_cap - 1);\n    while (context->object_marks[slot] == context->ob'
            'ject_epoch) {\n        if (context->object_keys[slot] == object)\n        '
            '    return context->object_values[slot];\n        slot = (slot + 1) & ((s'
            'ize_t)context->object_cap - 1);\n    }\n    return -1;\n}\nstatic int __btrc'
            '_cycle_add_object(__btrc_cycle_context* context,\n        void* object, c'
            'onst __btrc_arc_type* fallback) {\n    if (!object) __btrc_cycle_fail("nu'
            'll managed cycle edge");\n    __btrc_arc_validate(object);\n    const __bt'
            'rc_arc_type* type = __btrc_arc_type_of(object, fallback);\n    if (!type '
            '|| !type->destroy)\n        __btrc_cycle_fail("untyped managed cycle edge'
            '");\n    int found = __btrc_cycle_find_object(context, object);\n    if (f'
            'ound >= 0) {\n        __btrc_cycle_vertex* vertex = &context->vertices[fo'
            'und];\n        if (vertex->visit != type->visit || vertex->destroy != typ'
            'e->destroy)\n            __btrc_cycle_fail("conflicting runtime types for'
            ' cycle object");\n        return found;\n    }\n    if (context->vertex_cou'
            'nt < 0 || context->vertex_count == INT_MAX)\n        __btrc_cycle_fail("c'
            'ycle vertex overflow");\n    if (context->object_cap == 0\n            || '
            'context->vertex_count >= context->object_cap / 2)\n        __btrc_cycle_g'
            'row_objects(context);\n    __btrc_cycle_reserve_vertices(context, context'
            '->vertex_count + 1);\n    int index = context->vertex_count++;\n    contex'
            't->vertices[index] = (__btrc_cycle_vertex){\n        object, type->visit,'
            ' type->destroy, 0, -1, 0, 0, 0};\n    size_t slot = __btrc_ptr_hash(objec'
            't)\n        & ((size_t)context->object_cap - 1);\n    while (context->obje'
            'ct_marks[slot] == context->object_epoch)\n        slot = (slot + 1) & ((s'
            'ize_t)context->object_cap - 1);\n    context->object_marks[slot] = contex'
            't->object_epoch;\n    context->object_keys[slot] = object;\n    context->o'
            'bject_values[slot] = index;\n    return index;\n}\nstatic void __btrc_cycle'
            '_grow_slots(__btrc_cycle_context* context) {\n    int cap = __btrc_cycle_'
            'next_capacity(\n        context->slot_cap, "cycle slot hash overflow");\n '
            '   size_t key_bytes = __btrc_cycle_capacity_bytes(\n        cap, sizeof(v'
            'olatile void*), "cycle slot hash size overflow");\n    size_t value_bytes'
            ' = __btrc_cycle_capacity_bytes(\n        cap, sizeof(int), "cycle slot ha'
            'sh size overflow");\n    size_t mark_bytes = __btrc_cycle_capacity_bytes('
            '\n        cap, sizeof(unsigned int), "cycle slot hash size overflow");\n  '
            '  volatile void** keys = (volatile void**)__btrc_safe_calloc(\n        1,'
            ' key_bytes);\n    int* values = (int*)__btrc_safe_realloc(NULL, value_byt'
            'es);\n    unsigned int* marks = (unsigned int*)__btrc_safe_calloc(1, mark'
            '_bytes);\n    for (int i = 0; i < context->edge_count; i++) {\n        vol'
            'atile void* storage = context->edges[i].slot_storage;\n        size_t slo'
            't = __btrc_ptr_hash((const void*)storage)\n            & ((size_t)cap - 1'
            ');\n        while (marks[slot] == context->slot_epoch)\n            slot ='
            ' (slot + 1) & ((size_t)cap - 1);\n        marks[slot] = context->slot_epo'
            'ch;\n        keys[slot] = storage;\n        values[slot] = i;\n    }\n    fr'
            'ee(context->slot_keys);\n    free(context->slot_values);\n    free(context'
            '->slot_marks);\n    context->slot_keys = keys;\n    context->slot_values ='
            ' values;\n    context->slot_marks = marks;\n    context->slot_cap = cap;\n}'
            '\nstatic int __btrc_cycle_find_slot(\n        __btrc_cycle_context* contex'
            't, volatile void* storage) {\n    if (context->slot_cap == 0) return -1;\n'
            '    size_t slot = __btrc_ptr_hash((const void*)storage)\n        & ((size'
            '_t)context->slot_cap - 1);\n    while (context->slot_marks[slot] == conte'
            'xt->slot_epoch) {\n        if (context->slot_keys[slot] == storage)\n     '
            '       return context->slot_values[slot];\n        slot = (slot + 1) & (('
            'size_t)context->slot_cap - 1);\n    }\n    return -1;\n}\nstatic void __btrc'
            '_cycle_reset_context(__btrc_cycle_context* context) {\n    context->verte'
            'x_count = 0;\n    context->edge_count = 0;\n    context->source = -1;\n    '
            'context->queue_count = 0;\n    __btrc_cycle_next_epoch(&context->object_e'
            'poch,\n        context->object_marks, context->object_cap);\n    __btrc_cy'
            'cle_next_epoch(&context->slot_epoch,\n        context->slot_marks, contex'
            't->slot_cap);\n}\n#endif\n'
        ),
        depends_on=('__btrc_cycle_collector_state', '__btrc_ptr_hash', '__btrc_safe_calloc', '__btrc_safe_realloc', '__btrc_arc_type_of', '__btrc_arc_validate'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_unregister_incoming',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static void __btrc_arc_unregister_incoming(\n        void* object, void* '
            'owner) {\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n '
            '   if (!owner) {\n        void* prev_w = __BTRC_AL(&header->live_witness,'
            ' memory_order_relaxed);\n        __BTRC_AS(&header->live_witness, NULL, m'
            'emory_order_release);\n        __BTRC_AS(&header->live_epoch, 0ULL, memor'
            'y_order_relaxed);\n        if (prev_w && prev_w != object\n               '
            ' && (__BTRC_AL(&header->witness_root, memory_order_acquire) & 2u)) {\n#if'
            'def BTRC_SINGLE_THREADED\n            header->witness_root &= (unsigned c'
            'har)~2u;\n#else\n            atomic_fetch_and_explicit(&header->witness_ro'
            'ot, (unsigned char)~2u, memory_order_relaxed);\n#endif\n            __btrc'
            '_arc_bump_epoch();\n        }\n        return;\n    }\n    if (!header->type'
            ' || !header->type->visit) return;\n    __btrc_arc_incoming** link = &head'
            'er->incoming;\n    while (*link && (*link)->owner != owner) link = &(*lin'
            'k)->next;\n    if (!*link) {\n        fprintf(stderr, "btrc: missing manag'
            'ed incoming edge\\n");\n        exit(1);\n    }\n    __btrc_arc_incoming* re'
            'moved = *link;\n    *link = removed->next;\n    __btrc_tls_record* tls = &'
            '__btrc_tls;\n    if (tls->arc_incoming_free_count < 256) {\n        remove'
            'd->next = (__btrc_arc_incoming*)tls->arc_incoming_free;\n        tls->arc'
            '_incoming_free = removed;\n        tls->arc_incoming_free_count++;\n    } '
            'else {\n        free(removed);\n    }\n    void* witness = __BTRC_AL(&heade'
            'r->live_witness, memory_order_relaxed);\n    if (witness == object || wit'
            'ness == owner) {\n        __BTRC_AS(&header->live_epoch, 0ULL, memory_ord'
            'er_relaxed);\n        if (witness == owner\n                && (__BTRC_AL('
            '&header->witness_root, memory_order_acquire) & 2u)) {\n#ifdef BTRC_SINGLE'
            '_THREADED\n            header->witness_root &= (unsigned char)~2u;\n#else\n'
            '            atomic_fetch_and_explicit(&header->witness_root, (unsigned c'
            'har)~2u, memory_order_relaxed);\n#endif\n            __btrc_arc_bump_epoch'
            '();\n        }\n        void* replacement = NULL;\n        for (__btrc_arc_'
            'incoming* edge = header->incoming;\n                edge; edge = edge->ne'
            'xt) {\n            if (edge->owner != object) {\n                replaceme'
            'nt = edge->owner;\n                break;\n            }\n        }\n       '
            ' __BTRC_AS(&header->live_witness, replacement, memory_order_release);\n  '
            '  }\n}\n#endif'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_arc_lock_state', '__btrc_tls_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_snapshot_gate_state',
        c_source=(
            '/* Publish snapshot intent before waiting for topology owners. */\n#if !d'
            'efined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\nstatic'
            ' __BTRC_ARC_AT(int) __btrc_arc_snapshot_pending = 0;\n#endif'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_topology_state',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static __BTRC_ARC_AT(int) __btrc_arc_topology_active = 0;\nstatic __BTRC_'
            'ARC_AT(int) __btrc_arc_topology_flush_pending = 0;\n#endif'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_collect_cycles_once',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n#d'
            'efine __btrc_collect_cycles_once() \\\n    ((void)__btrc_safe_realloc, (vo'
            'id)__btrc_arc_type_of, 0)\n#else\n/* Cycle snapshots run on the slow path '
            'of a drain. Keep the graph walk\n * and its visitor separate from ordinar'
            'y stack and heap releases. */\n#if defined(__GNUC__) || defined(__clang__'
            ')\n#define __BTRC_CYCLE_COLD __attribute__((cold))\n#else\n#define __BTRC_C'
            'YCLE_COLD\n#endif\nstatic __BTRC_CYCLE_COLD void __btrc_cycle_snapshot_edg'
            'e(\n        volatile void* slot_storage, __btrc_arc_slot_access_fn access'
            ',\n        const __btrc_arc_type* type, void* opaque) {\n    __btrc_cycle_'
            'context* context = (__btrc_cycle_context*)opaque;\n    if (!slot_storage '
            '|| !access) return;\n    void* object = access(slot_storage, NULL, NULL, '
            '0);\n    if (!object) return;\n    if (__btrc_cycle_find_slot(context, slo'
            't_storage) >= 0) return;\n    if (context->slot_cap == 0\n            || c'
            'ontext->edge_count >= context->slot_cap / 2)\n        __btrc_cycle_grow_s'
            'lots(context);\n    int target = __btrc_cycle_add_object(context, object,'
            ' type);\n    if (context->vertices[target].internal == INT_MAX)\n        _'
            '_btrc_cycle_fail("cycle incoming-edge overflow");\n    context->vertices['
            'target].internal++;\n    __btrc_cycle_vertex* target_vertex = &context->v'
            'ertices[target];\n    if (target_vertex->state == 0) {\n        __btrc_arc'
            '_header* header =\n            __btrc_arc_header_of(target_vertex->object'
            ');\n        if (__BTRC_AL(&header->rc, memory_order_acquire)\n            '
            '    > __BTRC_AL(&header->edge_rc, memory_order_acquire)) {\n            t'
            'arget_vertex->state = 2;\n            target_vertex->live = 1;\n        } '
            'else {\n            target_vertex->state = 3;\n            __btrc_cycle_pu'
            'sh_queue(context, target);\n        }\n    }\n    if (context->edge_count <'
            ' 0 || context->edge_count == INT_MAX)\n        __btrc_cycle_fail("cycle e'
            'dge overflow");\n    __btrc_cycle_reserve_edges(context, context->edge_co'
            'unt + 1);\n    int edge = context->edge_count++;\n    context->edges[edge]'
            ' = (__btrc_cycle_edge){\n        slot_storage, access, context->source, t'
            'arget,\n        context->vertices[context->source].first_edge};\n    conte'
            'xt->vertices[context->source].first_edge = edge;\n    size_t slot = __btr'
            'c_ptr_hash((const void*)slot_storage)\n        & ((size_t)context->slot_c'
            'ap - 1);\n    while (context->slot_marks[slot] == context->slot_epoch)\n  '
            '      slot = (slot + 1) & ((size_t)context->slot_cap - 1);\n    context->'
            'slot_marks[slot] = context->slot_epoch;\n    context->slot_keys[slot] = s'
            'lot_storage;\n    context->slot_values[slot] = edge;\n}\nstatic void __btrc'
            '_cycle_snapshot(__btrc_cycle_context* context) {\n    int seeds = __btrc_'
            'suspect_count;\n    for (int i = 0; i < seeds; i++) {\n        void* objec'
            't = __btrc_suspects[i];\n        if (!object) continue;\n        __btrc_ar'
            'c_header* header = __btrc_arc_header_of(object);\n        __BTRC_AS(&head'
            'er->in_suspects, 0, memory_order_release);\n        __btrc_arc_validate(o'
            'bject);\n        if (__BTRC_AL(&header->rc, memory_order_acquire)\n       '
            '         > __BTRC_AL(&header->edge_rc, memory_order_acquire))\n          '
            '  continue;\n        __btrc_arc_type fallback = {\n            .visit = __'
            'btrc_visit_table[i],\n            .destroy = __btrc_destroy_table[i],\n   '
            '         .hook = NULL, .guard = NULL, .raise = NULL};\n        int root ='
            ' __btrc_cycle_add_object(context, object, &fallback);\n        if (contex'
            't->vertices[root].state == 0) {\n            context->vertices[root].stat'
            'e = 3;\n            __btrc_cycle_push_queue(context, root);\n        }\n   '
            ' }\n    __btrc_suspect_count = 0;\n    __BTRC_AS(&__btrc_suspect_count_ato'
            'mic, 0, memory_order_release);\n    __BTRC_AS(&__btrc_s_last, __BTRC_AL(&'
            '__btrc_s_adds, memory_order_acquire), memory_order_release);\n#ifdef BTRC'
            '_SINGLE_THREADED\n    __btrc_cycle_collections_atomic++;\n#else\n    atomic'
            '_fetch_add_explicit(&__btrc_cycle_collections_atomic, 1ULL, memory_order'
            '_relaxed);\n#endif\n    if (__btrc_suspect_keys) {\n        size_t bytes = '
            '__btrc_cycle_capacity_bytes(\n            __btrc_suspect_key_cap, sizeof('
            'void*),\n            "cycle suspect hash size overflow");\n        memset('
            '__btrc_suspect_keys, 0, bytes);\n    }\n    int head = 0;\n    while (head '
            '< context->queue_count) {\n        int scanned = context->queue[head++];\n'
            '        __btrc_cycle_vertex* vertex = &context->vertices[scanned];\n     '
            '   if (vertex->state != 3) continue;\n        __btrc_arc_validate(vertex-'
            '>object);\n        __btrc_arc_header* header = __btrc_arc_header_of(verte'
            'x->object);\n        if (__BTRC_AL(&header->rc, memory_order_acquire)\n   '
            '             > __BTRC_AL(&header->edge_rc, memory_order_acquire)) {\n    '
            '        vertex->state = 2;\n            vertex->live = 1;\n            con'
            'tinue;\n        }\n        vertex->state = 1;\n        vertex->live = 0;\n  '
            '      if (!vertex->visit) continue;\n        context->source = scanned;\n '
            '       vertex->visit(vertex->object, __btrc_cycle_snapshot_edge, context'
            ');\n    }\n}\nstatic int __btrc_cycle_mark_live(__btrc_cycle_context* conte'
            'xt) {\n    __btrc_cycle_reserve_queue(context, context->vertex_count);\n  '
            '  int head = 0;\n    int tail = 0;\n    for (int i = 0; i < context->verte'
            'x_count; i++) {\n        __btrc_cycle_vertex* vertex = &context->vertices'
            '[i];\n        __btrc_arc_validate(vertex->object);\n        int rc = __BTR'
            'C_AL(\n            &__btrc_arc_header_of(vertex->object)->rc, memory_orde'
            'r_acquire);\n        if (rc < vertex->internal)\n            __btrc_cycle_'
            'fail("reference count below internal edge count");\n        if (vertex->l'
            'ive || rc > vertex->internal) {\n            vertex->live = 1;\n          '
            '  context->queue[tail++] = i;\n        }\n    }\n    while (head < tail) {\n'
            '        int source = context->queue[head++];\n        for (int edge = con'
            'text->vertices[source].first_edge;\n                edge >= 0; edge = con'
            'text->edges[edge].next) {\n            int target = context->edges[edge].'
            'target;\n            if (!context->vertices[target].live) {\n             '
            '   context->vertices[target].live = 1;\n                context->queue[ta'
            'il++] = target;\n            }\n        }\n    }\n    for (int i = 0; i < co'
            'ntext->vertex_count; i++) {\n        __btrc_cycle_vertex* vertex = &conte'
            'xt->vertices[i];\n        __btrc_arc_header* header =\n            __btrc_'
            'arc_header_of(vertex->object);\n        if (!vertex->live) {\n            '
            '__BTRC_AS(&header->live_witness, NULL, memory_order_release);\n          '
            '  __btrc_arc_bump_epoch();\n        } else if (__BTRC_AL(&header->rc, mem'
            'ory_order_acquire)\n                == __BTRC_AL(&header->edge_rc, memory'
            '_order_acquire)\n                && !__BTRC_AL(&header->live_witness, mem'
            'ory_order_acquire)) {\n            __BTRC_AS(&header->live_witness, verte'
            'x->object, memory_order_release);\n        }\n    }\n    return tail;\n}\n/* '
            'A dead cycle can own a tree or DAG of ordinary resources. Clearing that\n'
            ' * whole graph before running hooks leaves their destructors without eve'
            'n\n * their non-null fields. Peel sinks in reverse edge order so those ob'
            "jects\n * stay attached and normal ARC releases them after their owners' "
            'hooks.\n * Only a vertex that can still reach a dead cycle needs detachme'
            "nt.\n *\n * Liveness is final. Reuse the snapshot's adjacency lists in rev"
            'erse, its\n * incoming counts for outdegrees, and the already reserved ma'
            'rking queue.\n * Here live means to keep the vertex intact for ordinary r'
            'elease. */\nstatic void __btrc_cycle_preserve_dependents(__btrc_cycle_con'
            'text* context) {\n    for (int i = 0; i < context->vertex_count; i++) {\n '
            '       context->vertices[i].internal = 0;\n        context->vertices[i].f'
            'irst_edge = -1;\n    }\n    for (int i = 0; i < context->edge_count; i++) '
            '{\n        __btrc_cycle_edge* edge = &context->edges[i];\n        __btrc_c'
            'ycle_vertex* source = &context->vertices[edge->source];\n        __btrc_c'
            'ycle_vertex* target = &context->vertices[edge->target];\n        if (sour'
            'ce->live || target->live) continue;\n        source->internal++;\n        '
            'edge->next = target->first_edge;\n        target->first_edge = i;\n    }\n '
            '   int tail = 0;\n    for (int i = 0; i < context->vertex_count; i++) {\n '
            '       __btrc_cycle_vertex* vertex = &context->vertices[i];\n        if ('
            '!vertex->live && !vertex->internal) context->queue[tail++] = i;\n    }\n  '
            '  for (int head = 0; head < tail; head++) {\n        __btrc_cycle_vertex*'
            ' vertex = &context->vertices[context->queue[head]];\n        vertex->live'
            ' = 1;\n        for (int i = vertex->first_edge; i >= 0; i = context->edge'
            's[i].next) {\n            int source = context->edges[i].source;\n        '
            '    if (--context->vertices[source].internal == 0)\n                conte'
            'xt->queue[tail++] = source;\n        }\n    }\n}\nstatic void __btrc_cycle_r'
            'eclaim(__btrc_cycle_context* context) {\n    for (int i = 0; i < context-'
            '>edge_count; i++) {\n        __btrc_cycle_edge* edge = &context->edges[i]'
            ';\n        if (context->vertices[edge->source].live\n                || co'
            'ntext->vertices[edge->target].live) continue;\n        void* target_objec'
            't = context->vertices[edge->target].object;\n        if (edge->access(edg'
            'e->slot_storage,\n                target_object, NULL, 1) != target_objec'
            't)\n            __btrc_cycle_fail("managed graph changed during cycle col'
            'lection");\n        __btrc_arc_unregister_incoming(\n            context->'
            'vertices[edge->target].object,\n            context->vertices[edge->sourc'
            'e].object);\n        __btrc_arc_header* target = __btrc_arc_header_of(\n  '
            '          context->vertices[edge->target].object);\n        int cur_rc = '
            '__BTRC_AL(&target->rc, memory_order_acquire);\n        int cur_erc = __BT'
            'RC_AL(&target->edge_rc, memory_order_acquire);\n        if (cur_rc <= 0 |'
            '| cur_erc <= 0)\n            __btrc_cycle_fail("managed edge count underf'
            'low");\n        __BTRC_AS(&target->edge_rc, cur_erc - 1, memory_order_rel'
            'ease);\n        __BTRC_AS(&target->rc, cur_rc - 1, memory_order_release);'
            '\n        if (cur_rc - 1 > 0)\n            __btrc_arc_validate(context->ve'
            'rtices[edge->target].object);\n    }\n    for (int i = 0; i < context->ver'
            'tex_count; i++) {\n        __btrc_cycle_vertex* vertex = &context->vertic'
            'es[i];\n        if (vertex->live) continue;\n        __btrc_arc_header* he'
            'ader = __btrc_arc_header_of(vertex->object);\n        if (__BTRC_AL(&head'
            'er->rc, memory_order_acquire) != 0\n                || __BTRC_AL(&header-'
            '>edge_rc, memory_order_acquire) != 0)\n            __btrc_cycle_fail("dea'
            'd cycle retained an owned reference");\n        if (header->incoming != N'
            'ULL)\n            __btrc_cycle_fail("dead cycle retained an incoming owne'
            'r");\n        __btrc_forget_suspect(vertex->object);\n        __btrc_arc_e'
            'nqueue_locked(vertex->object);\n    }\n}\nstatic __BTRC_CYCLE_COLD int __bt'
            'rc_collect_cycles_once(void) {\n    for (unsigned int spins = 0u;;) {\n   '
            '     __btrc_arc_lock_raw();\n        if (__BTRC_AL(&__btrc_arc_shutdown, '
            'memory_order_acquire)) {\n            __btrc_arc_unlock_raw();\n          '
            '  fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n            e'
            'xit(1);\n        }\n        if (__btrc_collecting\n                || __BTR'
            'C_AL(\n                    &__btrc_arc_snapshot_pending, memory_order_acq'
            'uire)\n                || __BTRC_AL(\n                    &__btrc_arc_snap'
            'shotting, memory_order_acquire)) {\n            __btrc_arc_unlock_raw();\n'
            '            __btrc_arc_lock_backoff(&spins);\n            continue;\n     '
            '   }\n        if (__BTRC_AL(&__btrc_suspect_count_atomic, memory_order_ac'
            'quire) == 0) {\n            if (__BTRC_AL(\n                    &__btrc_ar'
            'c_topology_flush_pending, memory_order_relaxed) != 0) {\n                '
            '__BTRC_AS(\n                    &__btrc_arc_snapshotting, 1, memory_order'
            '_seq_cst);\n                if (!__btrc_arc_any_topology_active()) {\n    '
            '                __BTRC_AS(\n                        &__btrc_arc_topology_'
            'flush_pending, 0, memory_order_release);\n                }\n             '
            '   __BTRC_AS(\n                    &__btrc_arc_snapshotting, 0, memory_or'
            'der_release);\n            }\n            __btrc_arc_unlock_raw();\n       '
            '     return 0;\n        }\n        __BTRC_AS(\n            &__btrc_arc_snap'
            'shotting, 1, memory_order_seq_cst);\n        if (__btrc_arc_any_topology_'
            'active()) {\n            __BTRC_AS(\n                &__btrc_arc_topology_'
            'flush_pending, 1, memory_order_seq_cst);\n            if (__btrc_arc_any_'
            'topology_active()) {\n                __BTRC_AS(\n                    &__b'
            'trc_arc_snapshotting, 0, memory_order_release);\n                __btrc_a'
            'rc_unlock_raw();\n                return 2;\n            }\n        }\n     '
            '   __btrc_collecting = 1;\n        __BTRC_AS(\n            &__btrc_arc_top'
            'ology_flush_pending, 0, memory_order_release);\n        __btrc_arc_unlock'
            '_raw();\n        break;\n    }\n    __btrc_arc_drain_all_mutators();\n\n    i'
            'f (__btrc_suspect_count == 0) {\n        __btrc_arc_lock_raw();\n        _'
            '_btrc_collecting = 0;\n        __BTRC_AS(\n            &__btrc_arc_snapsho'
            'tting, 0, memory_order_release);\n        __btrc_arc_unlock_raw();\n      '
            '  return 0;\n    }\n\n    __btrc_cycle_context* context = &__btrc_cycle_scr'
            'atch;\n    __btrc_cycle_reset_context(context);\n    __btrc_cycle_snapshot'
            '(context);\n    int live = __btrc_cycle_mark_live(context);\n    if (live '
            '< context->vertex_count)\n        __btrc_cycle_preserve_dependents(contex'
            't);\n\n    __btrc_arc_lock_raw();\n    if (live < context->vertex_count) __'
            'btrc_cycle_reclaim(context);\n    __btrc_collecting = 0;\n    __BTRC_AS(\n '
            '       &__btrc_arc_snapshotting, 0, memory_order_release);\n    __btrc_ar'
            'c_unlock_raw();\n    return 1;\n}\n#undef __BTRC_CYCLE_COLD\n#endif\n'
        ),
        depends_on=('__btrc_arc_graph_primitives', '__btrc_suspect_state', '__btrc_ptr_hash', '__btrc_safe_realloc', '__btrc_arc_unregister_incoming', '__btrc_forget_suspect', '__btrc_arc_type_of', '__btrc_arc_validate', '__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_snapshot_gate_state', '__btrc_arc_topology_state', '__btrc_arc_shutdown_state', '__btrc_arc_deferred_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_topology_depth_state',
        c_source=(
            '/* __btrc_tls.arc_topology_depth and __btrc_tls.arc_draining live in the'
            ' thread-local record __btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_active_drains_state',
        c_source=(
            '/* Per-stripe drain counts live in __btrc_arc_shared.stripes[i].drains. '
            '*/'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_drain',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_arc_drain_deferred(int force_cycles) {\n    (void'
            ')force_cycles;\n    (void)__btrc_collect_cycles_once();\n    __btrc_tls_re'
            'cord* tls = &__btrc_tls;\n    if (tls->arc_draining || tls->arc_topology_'
            'depth > 0\n            || tls->arc_deferred_head == NULL)\n        return;'
            '\n    tls->arc_draining = 1;\n    static char parked_error[sizeof tls->err'
            'or_msg];\n    int has_parked = tls->error_pending;\n    if (has_parked) {\n'
            '        memcpy(parked_error, tls->error_msg, sizeof parked_error);\n     '
            '   tls->error_pending = 0;\n    }\n    void* object;\n    while ((object = '
            'tls->arc_deferred_head) != NULL) {\n        __btrc_arc_header* header = _'
            '_btrc_arc_header_of(object);\n        tls->arc_deferred_head = header->de'
            'ferred_next;\n        if (!tls->arc_deferred_head)\n            tls->arc_d'
            'eferred_tail = NULL;\n        header->deferred_next = NULL;\n        heade'
            'r->state = __BTRC_ARC_DESTROYING;\n        const __btrc_arc_type* type = '
            'header->type;\n        if (type->hook) {\n            int suppress_hook = '
            'header->suppress_hook;\n            header->suppress_hook = 0;\n          '
            '  if (!suppress_hook)\n                (void)type->guard(type->hook, obje'
            'ct, NULL, 0);\n            type->destroy(object);\n            if (tls->er'
            'ror_pending)\n                __btrc_arc_raise_unlocked(type, tls->error_'
            'msg);\n        } else {\n            type->destroy(object);\n        }\n    '
            '}\n    tls->arc_draining = 0;\n    if (has_parked) {\n        memcpy(tls->e'
            'rror_msg, parked_error, sizeof parked_error);\n        tls->error_pending'
            ' = 1;\n    }\n}\n#else\nstatic void __btrc_arc_drain_deferred(int force_cycl'
            'es) {\n    __btrc_tls_record* tls = &__btrc_tls;\n    if (tls->arc_drainin'
            'g) return;\n    if (!force_cycles && tls->arc_topology_depth == 0\n       '
            '     && tls->arc_deferred_head == NULL)\n        return;\n    if (__BTRC_A'
            'L(&__btrc_arc_shutdown, memory_order_acquire)) {\n        fprintf(stderr,'
            ' "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n    if '
            '(tls->arc_topology_depth > 0) {\n        if (force_cycles || __btrc_arc_a'
            'uto_cycles_due())\n            __BTRC_AS(&__btrc_arc_topology_flush_pendi'
            'ng, 1, memory_order_release);\n        return;\n    }\n    int has_terminal'
            ' = tls->arc_deferred_head != NULL;\n    if (!has_terminal && !force_cycle'
            's) return;\n#ifndef BTRC_SINGLE_THREADED\n    size_t stripe = __btrc_arc_s'
            'tripe_for(tls);\n    atomic_fetch_add_explicit(\n        &__btrc_arc_share'
            'd.stripes[stripe].drains, 1, memory_order_relaxed);\n#endif\n\n    tls->arc'
            '_draining = 1;\n    int cascade = 0;\n    unsigned long long sa = __BTRC_A'
            'L(&__btrc_s_adds, memory_order_acquire), sc = __BTRC_AL(&__btrc_cycle_co'
            'llections_atomic, memory_order_acquire);\n    /* Park any propagating err'
            'or across the drain. */\n    char parked_error[sizeof tls->error_msg];\n  '
            "  int has_parked = tls->error_pending;\n    parked_error[0] = '\\0';\n    i"
            'f (has_parked) {\n        memcpy(parked_error, tls->error_msg, sizeof par'
            'ked_error);\n        tls->error_pending = 0;\n    }\n    for (;;) {\n       '
            ' void* object = tls->arc_deferred_head;\n        if (object) {\n          '
            '  __btrc_arc_header* header = __btrc_arc_header_of(object);\n            '
            'if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_QUEUED'
            ') {\n                fprintf(stderr, "btrc: invalid deferred ARC state\\n"'
            ');\n                exit(1);\n            }\n            tls->arc_deferred_'
            'head = header->deferred_next;\n            if (!tls->arc_deferred_head)\n '
            '               tls->arc_deferred_tail = NULL;\n            header->deferr'
            'ed_next = NULL;\n            int suppress_hook = header->suppress_hook;\n '
            '           header->suppress_hook = 0;\n            __BTRC_AS(&header->sta'
            'te, __BTRC_ARC_DESTROYING, memory_order_release);\n            const __bt'
            'rc_arc_type* type = header->type;\n#ifndef BTRC_SINGLE_THREADED\n         '
            '   for (unsigned int spins = 0u; atomic_load_explicit(&header->pin_lock,'
            ' memory_order_acquire) != 0u;)\n                __btrc_arc_lock_backoff(&'
            'spins);\n#endif\n\n            if (type->visit || type->hook) cascade = 1;\n'
            '            if (type->hook && !suppress_hook)\n                (void)type'
            '->guard(type->hook, object, NULL, 0);\n            type->destroy(object);'
            '\n            if (tls->error_pending)\n                __btrc_arc_raise_un'
            'locked(type, tls->error_msg);\n            continue;\n        }\n        in'
            't pending = __BTRC_AL(\n            &__btrc_suspect_count_atomic, memory_'
            'order_relaxed) > 0;\n        int flush_req = __BTRC_AL(\n            &__bt'
            'rc_arc_topology_flush_pending, memory_order_acquire) != 0;\n        if (!'
            'pending && flush_req\n                && !__btrc_arc_any_topology_active('
            ')\n                && __BTRC_AL(&__btrc_arc_topology_active, memory_order'
            '_relaxed) == 0)\n            __BTRC_AS(&__btrc_arc_topology_flush_pending'
            ', 0, memory_order_release);\n        int exposed = (tls->arc_draining == '
            '2), due = 0;\n        tls->arc_draining = 1;\n        if (pending && !forc'
            'e_cycles && !flush_req && cascade) {\n            if (__btrc_arc_auto_cyc'
            'les_due() || exposed) due = 1;\n            else if (__BTRC_AL(&__btrc_s_'
            'adds, memory_order_acquire) > sa) {\n                if (__BTRC_AL(&__btr'
            'c_cycle_collections_atomic, memory_order_acquire) > sc) due = 1;\n       '
            '         else if (__btrc_arc_any_topology_active()) __BTRC_AS(&__btrc_ar'
            'c_topology_flush_pending, 1, memory_order_release);\n            }\n      '
            '  }\n        if (!(pending && (force_cycles || flush_req || due))) break;'
            '\n        if (__btrc_collect_cycles_once() == 1) {\n            sa = __BTR'
            'C_AL(&__btrc_s_adds, memory_order_acquire);\n            sc = __BTRC_AL(&'
            '__btrc_cycle_collections_atomic, memory_order_acquire);\n            cont'
            'inue;\n        }\n        break;\n    }\n    tls->arc_draining = 0;\n#ifndef '
            'BTRC_SINGLE_THREADED\n    if (atomic_fetch_sub_explicit(\n            &__b'
            'trc_arc_shared.stripes[stripe].drains, 1, memory_order_release) <= 0) {\n'
            '        fprintf(stderr, "btrc: invalid ARC drain count\\n");\n        exit'
            '(1);\n    }\n#endif\n    if (has_parked) {\n        memcpy(tls->error_msg, p'
            'arked_error, sizeof parked_error);\n        tls->error_pending = 1;\n    }'
            '\n\n}\n#endif'
        ),
        depends_on=('__btrc_arc_deferred_state', '__btrc_collect_cycles_once', '__btrc_arc_topology_state', '__btrc_arc_topology_depth_state', '__btrc_arc_shutdown_state', '__btrc_arc_active_drains_state'),
        required_headers=('limits.h', 'stdio.h', 'stdlib.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_release_impl',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            '#ifdef BTRC_SINGLE_THREADED\n#define __btrc_arc_lock_raw_trylock() (1)\n#d'
            'efine __btrc_arc_obj_trylock(object) ((void)(object), 1)\n#else\nstatic in'
            'line int __btrc_arc_lock_raw_trylock(void) {\n    if (atomic_load_explici'
            't(&__btrc_arc_lock_word, memory_order_relaxed))\n        return 0;\n    re'
            'turn !atomic_exchange_explicit(\n        &__btrc_arc_lock_word, 1, memory'
            '_order_acquire);\n}\n\nstatic inline int __btrc_arc_obj_trylock(void* objec'
            't) {\n    _Atomic unsigned short* pl = &__btrc_arc_header_of(object)->pin'
            '_lock;\n    if (atomic_load_explicit(pl, memory_order_relaxed) & __BTRC_A'
            'RC_OBJ_LOCK_BIT)\n        return 0;\n    return !(atomic_fetch_or_explicit'
            '(pl, __BTRC_ARC_OBJ_LOCK_BIT, memory_order_acquire)\n        & __BTRC_ARC'
            '_OBJ_LOCK_BIT);\n}\n#endif\n\nstatic void __btrc_arc_maybe_suspect_pinned(\n '
            '       void* object, const __btrc_arc_type* type, size_t stripe) {\n#ifde'
            'f BTRC_SINGLE_THREADED\n    (void)stripe;\n    __btrc_arc_header* root_hdr'
            ' = __btrc_arc_header_of(object);\n    unsigned long long epoch = __btrc_a'
            'rc_cur_epoch();\n    if (root_hdr->live_epoch == epoch) {\n        __btrc_'
            'reverse_count = 2;\n        return;\n    }\n    if (root_hdr->state != __BT'
            'RC_ARC_LIVE || root_hdr->rc == 0\n            || root_hdr->rc > root_hdr-'
            '>edge_rc\n            || __btrc_arc_incoming_teardown_pending(object))\n  '
            '      return;\n    int proved_live = 0;\n    int hops = 1;\n    void* first'
            '_hop = NULL;\n    void* path[64];\n    int path_len = 0;\n    void* tortois'
            'e = object;\n    int power = 1;\n    int lam = 0;\n    void* cur = object;\n'
            '    while (hops < 2048) {\n        __btrc_arc_header* cur_hdr = __btrc_ar'
            'c_header_of(cur);\n        void* next = cur_hdr->live_witness;\n        if'
            ' (!next || next == cur) {\n            void* repaired = NULL;\n           '
            ' for (__btrc_arc_incoming* edge = cur_hdr->incoming;\n                   '
            ' edge; edge = edge->next) {\n                if (edge->owner && edge->own'
            'er != cur) {\n                    repaired = edge->owner;\n               '
            '     break;\n                }\n            }\n            if (repaired) {\n'
            '                cur_hdr->live_witness = repaired;\n                next ='
            ' repaired;\n            }\n        }\n        if (!next || next == cur || n'
            'ext == tortoise || next == object) break;\n        if (hops == 1) {\n     '
            '       first_hop = next;\n        } else {\n            cur_hdr->witness_r'
            'oot |= (unsigned char)2u;\n            if (path_len < 64) path[path_len++'
            '] = cur;\n        }\n        cur = next;\n        hops++;\n        __btrc_ar'
            'c_header* next_hdr = __btrc_arc_header_of(next);\n        if (next_hdr->r'
            'c > next_hdr->edge_rc && next_hdr->state == __BTRC_ARC_LIVE) {\n         '
            '   if (hops >= 3) next_hdr->witness_root |= (unsigned char)1u;\n         '
            '   proved_live = 1;\n            break;\n        }\n        if (next_hdr->l'
            'ive_epoch == epoch) {\n            next_hdr->witness_root |= (unsigned ch'
            'ar)2u;\n            proved_live = 1;\n            break;\n        }\n       '
            ' lam++;\n        if (lam == power) {\n            tortoise = next;\n       '
            '     power <<= 1;\n            lam = 0;\n        }\n    }\n    if (proved_li'
            've) {\n        if (hops >= 3 && first_hop != NULL) {\n            for (int'
            ' pi = 0; pi < path_len; pi++)\n                __btrc_arc_header_of(path['
            'pi])->live_epoch = epoch;\n            root_hdr->witness_root |= (unsigne'
            'd char)2u;\n            root_hdr->live_epoch = epoch;\n        }\n        _'
            '_btrc_reverse_count = hops;\n        return;\n    }\n    if (__btrc_tls.arc'
            '_topology_depth == 0) {\n        if (!__btrc_arc_reverse_proves_live(obje'
            'ct)) {\n            __btrc_suspect_locked(object, type->visit, type->dest'
            'roy);\n            if (__btrc_tls.arc_draining == 1)\n                __bt'
            'rc_tls.arc_draining = 2;\n        }\n        return;\n    }\n    __btrc_susp'
            'ect_locked(object, type->visit, type->destroy);\n    __btrc_arc_topology_'
            'flush_pending = 1;\n#else\n    __btrc_arc_header* root_hdr = __btrc_arc_he'
            'ader_of(object);\n    unsigned long long epoch = __btrc_arc_cur_epoch();\n'
            '    if (atomic_load_explicit(&root_hdr->live_epoch, memory_order_relaxed'
            ') == epoch) {\n        if (atomic_load_explicit(&__btrc_arc_shared.next_s'
            'tripe, memory_order_relaxed) <= 1u)\n            atomic_store_explicit(&_'
            '_btrc_reverse_count, 2, memory_order_relaxed);\n        atomic_fetch_sub_'
            'explicit(&root_hdr->pin_lock, 1u, memory_order_release);\n        return;'
            '\n    }\n    int proved_live = 0;\n    int contended = 0;\n    int hops = 1;'
            '\n    void* first_hop = NULL;\n    void* path[64];\n    int path_len = 0;\n '
            '   void* tortoise = object;\n    int power = 1;\n    int lam = 0;\n    __bt'
            'rc_arc_obj_lock(object);\n    int root_state = atomic_load_explicit(&root'
            '_hdr->state, memory_order_acquire);\n    int root_rc = atomic_load_explic'
            'it(&root_hdr->rc, memory_order_acquire);\n    int root_erc = atomic_load_'
            'explicit(&root_hdr->edge_rc, memory_order_acquire);\n    if (root_state !'
            '= __BTRC_ARC_LIVE || root_rc == 0 || root_rc > root_erc\n            || _'
            '_btrc_arc_incoming_teardown_pending(object)) {\n        __btrc_arc_obj_un'
            'lock(object);\n        atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u,'
            ' memory_order_release);\n        return;\n    }\n    void* cur = object;\n  '
            '  while (hops < 2048) {\n        __btrc_arc_header* cur_hdr = __btrc_arc_'
            'header_of(cur);\n        void* next = atomic_load_explicit(\n            &'
            'cur_hdr->live_witness, memory_order_acquire);\n        if (!next || next '
            '== cur) {\n            void* repaired = NULL;\n            for (__btrc_arc'
            '_incoming* edge = cur_hdr->incoming;\n                    edge; edge = ed'
            'ge->next) {\n                if (edge->owner && edge->owner != cur) {\n   '
            '                 repaired = edge->owner;\n                    break;\n    '
            '            }\n            }\n            if (repaired) {\n                '
            'atomic_store_explicit(&cur_hdr->live_witness, repaired, memory_order_rel'
            'ease);\n                next = repaired;\n            }\n        }\n        '
            'if (!next || next == cur || next == tortoise || next == object) break;\n '
            '       if (hops == 1) {\n            first_hop = next;\n        } else {\n '
            '           if (!(atomic_load_explicit(&cur_hdr->witness_root, memory_ord'
            'er_relaxed) & 2u)) {\n                atomic_fetch_or_explicit(&cur_hdr->'
            'witness_root, (unsigned char)2u, memory_order_release);\n            }\n  '
            '          if (path_len < 64\n                    && atomic_load_explicit('
            '&cur_hdr->state, memory_order_acquire) == __BTRC_ARC_LIVE\n              '
            '      && (atomic_load_explicit(&cur_hdr->pin_lock, memory_order_relaxed)'
            ' & __BTRC_ARC_PIN_MASK)\n                        < (__BTRC_ARC_PIN_MASK -'
            ' 1u)) {\n                atomic_fetch_add_explicit(&cur_hdr->pin_lock, 1u'
            ', memory_order_relaxed);\n                path[path_len++] = cur;\n       '
            '     }\n        }\n        int locked = __btrc_arc_obj_trylock(next);\n    '
            '    if (!locked) {\n            for (int retry = 0; retry < 8 && !locked;'
            ' retry++) {\n                __btrc_arc_lock_relax();\n                loc'
            'ked = __btrc_arc_obj_trylock(next);\n            }\n        }\n        if ('
            '!locked) {\n            contended = 1;\n            break;\n        }\n     '
            '   __btrc_arc_obj_unlock(cur);\n        cur = next;\n        hops++;\n     '
            '   __btrc_arc_header* next_hdr = __btrc_arc_header_of(next);\n        if '
            '(atomic_load_explicit(&next_hdr->rc, memory_order_seq_cst)\n             '
            '   > atomic_load_explicit(&next_hdr->edge_rc, memory_order_seq_cst)\n    '
            '            && atomic_load_explicit(&next_hdr->state, memory_order_acqui'
            're) == __BTRC_ARC_LIVE) {\n            if (hops >= 3) {\n                i'
            'f (!(atomic_load_explicit(&next_hdr->witness_root, memory_order_relaxed)'
            ' & 1u)) {\n                    atomic_fetch_or_explicit(&next_hdr->witnes'
            's_root, (unsigned char)1u, memory_order_seq_cst);\n                    if'
            ' (atomic_load_explicit(&next_hdr->state, memory_order_seq_cst) != __BTRC'
            '_ARC_LIVE\n                            || atomic_load_explicit(&next_hdr-'
            '>rc, memory_order_seq_cst)\n                                <= atomic_loa'
            'd_explicit(&next_hdr->edge_rc, memory_order_seq_cst)) {\n                '
            '        contended = 1;\n                        break;\n                  '
            '  }\n                }\n            }\n            proved_live = 1;\n       '
            '     break;\n        }\n        if (atomic_load_explicit(&next_hdr->live_e'
            'poch, memory_order_relaxed) == epoch) {\n            if (!(atomic_load_ex'
            'plicit(&next_hdr->witness_root, memory_order_relaxed) & 2u)) {\n         '
            '       atomic_fetch_or_explicit(&next_hdr->witness_root, (unsigned char)'
            '2u, memory_order_release);\n            }\n            if (atomic_load_exp'
            'licit(&next_hdr->live_epoch, memory_order_acquire) == epoch\n            '
            '        && __btrc_arc_cur_epoch() == epoch) {\n                proved_liv'
            'e = 1;\n                break;\n            }\n        }\n        lam++;\n   '
            '     if (lam == power) {\n            tortoise = next;\n            power '
            '<<= 1;\n            lam = 0;\n        }\n    }\n    __btrc_arc_obj_unlock(cu'
            'r);\n    if (proved_live) {\n        if (hops >= 3 && first_hop != NULL &&'
            ' __btrc_arc_cur_epoch() == epoch) {\n            for (int pi = 0; pi < pa'
            'th_len; pi++) {\n                void* hop = path[pi];\n                __'
            'btrc_arc_header* hh = __btrc_arc_header_of(hop);\n                __btrc_'
            'arc_obj_lock(hop);\n                if (__btrc_arc_cur_epoch() == epoch\n '
            '                       && atomic_load_explicit(&hh->state, memory_order_'
            'acquire) == __BTRC_ARC_LIVE\n                        && (atomic_load_expl'
            'icit(&hh->witness_root, memory_order_relaxed) & 2u)) {\n                 '
            '   atomic_store_explicit(&hh->live_epoch, epoch, memory_order_release);\n'
            '                }\n                __btrc_arc_obj_unlock(hop);\n          '
            '  }\n            __btrc_arc_obj_lock(object);\n            if (!(atomic_lo'
            'ad_explicit(&root_hdr->witness_root, memory_order_relaxed) & 2u)) {\n    '
            '            atomic_fetch_or_explicit(&root_hdr->witness_root, (unsigned '
            'char)2u, memory_order_release);\n            }\n            if (atomic_loa'
            'd_explicit(&root_hdr->live_witness, memory_order_acquire) == first_hop\n '
            '                   && __btrc_arc_cur_epoch() == epoch) {\n               '
            ' atomic_store_explicit(&root_hdr->live_epoch, epoch, memory_order_releas'
            'e);\n            }\n            __btrc_arc_obj_unlock(object);\n        }\n '
            '       for (int pi = 0; pi < path_len; pi++) {\n            atomic_fetch_'
            'sub_explicit(\n                &__btrc_arc_header_of(path[pi])->pin_lock,'
            ' 1u, memory_order_release);\n        }\n        if (atomic_load_explicit(&'
            '__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)\n            '
            'atomic_store_explicit(&__btrc_reverse_count, hops, memory_order_relaxed)'
            ';\n        atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_orde'
            'r_release);\n        return;\n    }\n    for (int pi = 0; pi < path_len; pi'
            '++) {\n        atomic_fetch_sub_explicit(\n            &__btrc_arc_header_'
            'of(path[pi])->pin_lock, 1u, memory_order_release);\n    }\n    if (!conten'
            'ded && __btrc_tls.arc_topology_depth == 0) {\n        __btrc_arc_mutator_'
            'leave(stripe);\n        int froze = 0;\n        if (__btrc_arc_lock_raw_tr'
            'ylock()) {\n            if (!atomic_load_explicit(&__btrc_arc_shutdown, m'
            'emory_order_acquire)\n                    && !atomic_load_explicit(&__btr'
            'c_arc_snapshotting, memory_order_acquire)\n                    && !atomic'
            '_load_explicit(&__btrc_arc_snapshot_pending, memory_order_acquire)) {\n  '
            '              atomic_store_explicit(&__btrc_arc_snapshotting, 1, memory_'
            'order_seq_cst);\n                if (!__btrc_arc_any_topology_active()) {'
            '\n                    __btrc_arc_unlock_raw();\n                    __btrc'
            '_arc_drain_all_mutators();\n                    froze = 1;\n              '
            '  } else {\n                    atomic_store_explicit(&__btrc_arc_snapsho'
            'tting, 0, memory_order_release);\n                    __btrc_arc_unlock_r'
            'aw();\n                }\n            } else {\n                __btrc_arc_'
            'unlock_raw();\n            }\n        }\n        if (froze) {\n            i'
            'nt st = atomic_load_explicit(&root_hdr->state, memory_order_acquire);\n  '
            '          int r = atomic_load_explicit(&root_hdr->rc, memory_order_acqui'
            're);\n            int e = atomic_load_explicit(&root_hdr->edge_rc, memory'
            '_order_acquire);\n            if (st == __BTRC_ARC_LIVE && r > 0 && r == '
            'e\n                    && !__btrc_arc_incoming_teardown_pending(object)\n '
            '                   && !__btrc_arc_reverse_proves_live(object)) {\n       '
            '         __btrc_suspect_locked(object, type->visit, type->destroy);\n    '
            '            if (__btrc_tls.arc_draining == 1)\n                    __btrc'
            '_tls.arc_draining = 2;\n            }\n            atomic_fetch_sub_explic'
            'it(&root_hdr->pin_lock, 1u, memory_order_release);\n            __btrc_ar'
            'c_lock_raw();\n            atomic_store_explicit(&__btrc_arc_snapshotting'
            ', 0, memory_order_release);\n            __btrc_arc_unlock_raw();\n       '
            '     __btrc_arc_mutator_enter(stripe);\n            return;\n        }\n   '
            '     __btrc_arc_mutator_enter(stripe);\n    }\n    __btrc_arc_obj_lock(obj'
            'ect);\n    int st = atomic_load_explicit(&root_hdr->state, memory_order_a'
            'cquire);\n    int r = atomic_load_explicit(&root_hdr->rc, memory_order_ac'
            'quire);\n    int e = atomic_load_explicit(&root_hdr->edge_rc, memory_orde'
            'r_acquire);\n    if (st == __BTRC_ARC_LIVE && r > 0 && r == e\n           '
            ' && !__btrc_arc_incoming_teardown_pending(object)) {\n        __btrc_arc_'
            'suspect_lock();\n        __btrc_suspect_locked(object, type->visit, type-'
            '>destroy);\n        __btrc_arc_suspect_unlock();\n        if (__btrc_tls.a'
            'rc_topology_depth > 0) {\n            atomic_store_explicit(\n            '
            '    &__btrc_arc_topology_flush_pending, 1, memory_order_release);\n      '
            '  }\n    }\n    __btrc_arc_obj_unlock(object);\n    atomic_fetch_sub_explic'
            'it(&root_hdr->pin_lock, 1u, memory_order_release);\n#endif\n}\n\nstatic inli'
            'ne void __btrc_arc_release_leaf_obj(void* object, int edge) {\n    if (!o'
            'bject) return;\n    __btrc_arc_validate_unlocked(object);\n    __btrc_arc_'
            'header* header = __btrc_arc_header_of(object);\n#ifdef BTRC_SINGLE_THREAD'
            'ED\n    if (header->state != __BTRC_ARC_LIVE) {\n        fprintf(stderr, "'
            'btrc: release of non-live managed object\\n");\n        exit(1);\n    }\n   '
            ' if (edge) {\n        if (header->edge_rc <= 0) {\n            fprintf(std'
            'err, "btrc: reference count underflow\\n");\n            exit(1);\n        '
            '}\n        header->edge_rc--;\n    }\n    if (header->rc <= 0) {\n        fp'
            'rintf(stderr, "btrc: reference count underflow\\n");\n        exit(1);\n   '
            ' }\n    int new_rc = --header->rc;\n    if (new_rc == 0) {\n        if (hea'
            'der->witness_root) {\n            header->witness_root = 0;\n            _'
            '_btrc_arc_bump_epoch();\n        }\n        if (header->edge_rc != 0 || he'
            'ader->incoming != NULL) {\n            fprintf(stderr, "btrc: terminal ob'
            'ject retained an incoming edge\\n");\n            exit(1);\n        }\n     '
            '   if (header->in_suspects) __btrc_forget_suspect(object);\n        __btr'
            'c_arc_enqueue_locked(object);\n    } else if ((header->witness_root & 1u)'
            ' && new_rc <= header->edge_rc) {\n        header->witness_root &= (unsign'
            'ed char)~1u;\n        __btrc_arc_bump_epoch();\n    }\n#else\n    if (atomic'
            '_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE)'
            ' {\n        fprintf(stderr, "btrc: release of non-live managed object\\n")'
            ';\n        exit(1);\n    }\n    if (edge) {\n        int prev_erc = atomic_f'
            'etch_sub_explicit(\n            &header->edge_rc, 1, memory_order_acq_rel'
            ');\n        if (prev_erc <= 0) {\n            fprintf(stderr, "btrc: refer'
            'ence count underflow\\n");\n            exit(1);\n        }\n    }\n    /* Pi'
            'nned across the decrement: once it lands another thread may drop the\n   '
            '  * last reference, and the destroyer waits for pins to clear before it '
            'frees,\n     * so the witness check after the decrement reads live memory'
            '. */\n    atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_a'
            'cq_rel);\n    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, mem'
            'ory_order_seq_cst);\n    if (prev_rc <= 0) {\n        fprintf(stderr, "btr'
            'c: reference count underflow\\n");\n        exit(1);\n    }\n    if (prev_rc'
            ' == 1) {\n        if (atomic_load_explicit(&header->witness_root, memory_'
            'order_seq_cst)) {\n            atomic_store_explicit(&header->witness_roo'
            't, 0, memory_order_relaxed);\n            __btrc_arc_bump_epoch();\n      '
            '  }\n        if (atomic_load_explicit(&header->edge_rc, memory_order_acqu'
            'ire) != 0\n                || header->incoming != NULL) {\n            fpr'
            'intf(stderr, "btrc: terminal object retained an incoming edge\\n");\n     '
            '       exit(1);\n        }\n        if (atomic_load_explicit(&header->in_s'
            'uspects, memory_order_acquire)) {\n            __btrc_arc_suspect_lock();'
            '\n            __btrc_forget_suspect(object);\n            __btrc_arc_suspe'
            'ct_unlock();\n        }\n        __btrc_arc_enqueue_locked(object);\n    } '
            'else if ((atomic_load_explicit(&header->witness_root, memory_order_seq_c'
            'st) & 1u)\n            && prev_rc - 1 <= atomic_load_explicit(&header->ed'
            'ge_rc, memory_order_acquire)) {\n        atomic_fetch_and_explicit(&heade'
            'r->witness_root, (unsigned char)~1u, memory_order_relaxed);\n        __bt'
            'rc_arc_bump_epoch();\n    }\n    atomic_fetch_sub_explicit(&header->pin_lo'
            'ck, 1u, memory_order_release);\n#endif\n}\n\nstatic inline int __btrc_arc_re'
            'lease_locked_obj(\n        void* object, const __btrc_arc_type* fallback,'
            '\n        int edge, const __btrc_arc_type** out_suspect_type) {\n    *out_'
            'suspect_type = NULL;\n    if (!object) return 0;\n    __btrc_arc_validate('
            'object);\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n '
            '   const __btrc_arc_type* type = __btrc_arc_type_of(object, fallback);\n '
            '   if (!type || !type->destroy) { fprintf(stderr, "btrc: untyped managed'
            ' release\\n"); exit(1); }\n#ifdef BTRC_SINGLE_THREADED\n    if (header->sta'
            'te != __BTRC_ARC_LIVE) {\n        fprintf(stderr, "btrc: release of non-l'
            'ive managed object\\n");\n        exit(1);\n    }\n    if (edge) {\n        i'
            'f (header->edge_rc <= 0) { fprintf(stderr, "btrc: reference count underf'
            'low\\n"); exit(1); }\n        header->edge_rc--;\n    }\n    if (header->rc '
            '<= 0) { fprintf(stderr, "btrc: reference count underflow\\n"); exit(1); }'
            '\n    int new_rc = --header->rc;\n    int cur_erc = header->edge_rc;\n    i'
            'f (new_rc == 0) {\n        if (header->witness_root) {\n            header'
            '->witness_root = 0;\n            __btrc_arc_bump_epoch();\n        }\n     '
            '   if (cur_erc != 0 || header->incoming != NULL) {\n            fprintf(s'
            'tderr, "btrc: terminal object retained an incoming edge\\n");\n           '
            ' exit(1);\n        }\n        if (header->in_suspects) __btrc_forget_suspe'
            'ct(object);\n        __btrc_arc_enqueue_locked(object);\n        return 0;'
            '\n    }\n    __btrc_arc_validate(object);\n    if (new_rc == cur_erc) {\n   '
            '     if (header->witness_root & 1u) {\n            header->witness_root &'
            '= (unsigned char)~1u;\n            __btrc_arc_bump_epoch();\n        }\n   '
            '     if (type->visit) {\n            void* w = header->live_witness;\n    '
            '        if (w && w != object) {\n                __btrc_arc_header* wh = '
            '__btrc_arc_header_of(w);\n                if (wh->rc > wh->edge_rc && wh-'
            '>state == __BTRC_ARC_LIVE) {\n                    __btrc_reverse_count = '
            '2;\n                    return 0;\n                }\n            }\n       '
            '     unsigned long long epoch = __btrc_arc_cur_epoch();\n            if ('
            'header->live_epoch == epoch) {\n                __btrc_reverse_count = 2;'
            '\n                return 0;\n            }\n            if (w && w != objec'
            't && __btrc_arc_header_of(w)->live_epoch == epoch) {\n                __b'
            'trc_reverse_count = 2;\n                return 0;\n            }\n         '
            '   if (!__btrc_arc_incoming_teardown_pending(object))\n                *o'
            'ut_suspect_type = type;\n        }\n    }\n    return 0;\n#else\n    if (atom'
            'ic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIV'
            'E) {\n        fprintf(stderr, "btrc: release of non-live managed object\\n'
            '");\n        exit(1);\n    }\n    int cur_erc = atomic_load_explicit(&heade'
            'r->edge_rc, memory_order_relaxed);\n    if (edge) {\n        int prev_erc '
            '= atomic_fetch_sub_explicit(\n            &header->edge_rc, 1, memory_ord'
            'er_acq_rel);\n        if (prev_erc <= 0) { fprintf(stderr, "btrc: referen'
            'ce count underflow\\n"); exit(1); }\n        cur_erc = prev_erc - 1;\n    }'
            '\n    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_orde'
            'r_seq_cst);\n    if (prev_rc <= 0) { fprintf(stderr, "btrc: reference cou'
            'nt underflow\\n"); exit(1); }\n    int new_rc = prev_rc - 1;\n    if (new_r'
            'c == 0) {\n        if (atomic_load_explicit(&header->witness_root, memory'
            '_order_seq_cst)) {\n            atomic_store_explicit(&header->witness_ro'
            'ot, 0, memory_order_relaxed);\n            __btrc_arc_bump_epoch();\n     '
            '   }\n        if (cur_erc != 0 || header->incoming != NULL) {\n           '
            ' fprintf(stderr, "btrc: terminal object retained an incoming edge\\n");\n '
            '           exit(1);\n        }\n        if (atomic_load_explicit(&header->'
            'in_suspects, memory_order_acquire)) {\n            __btrc_arc_suspect_loc'
            'k();\n            __btrc_forget_suspect(object);\n            __btrc_arc_s'
            'uspect_unlock();\n        }\n        __btrc_arc_enqueue_locked(object);\n  '
            '      return 0;\n    }\n    __btrc_arc_validate(object);\n    if (new_rc =='
            ' cur_erc) {\n        if (atomic_load_explicit(&header->witness_root, memo'
            'ry_order_seq_cst) & 1u) {\n            atomic_fetch_and_explicit(&header-'
            '>witness_root, (unsigned char)~1u, memory_order_relaxed);\n            __'
            'btrc_arc_bump_epoch();\n        }\n        if (type->visit) {\n            '
            'void* w = atomic_load_explicit(&header->live_witness, memory_order_relax'
            'ed);\n            if (w && w != object) {\n                __btrc_arc_head'
            'er* wh = __btrc_arc_header_of(w);\n                int w_rc = atomic_load'
            '_explicit(&wh->rc, memory_order_seq_cst);\n                int w_erc = at'
            'omic_load_explicit(&wh->edge_rc, memory_order_seq_cst);\n                '
            'if (w_rc > w_erc\n                        && (w_erc == 0 || (wh->type && '
            'wh->type->visit != NULL))\n                        && atomic_load_explici'
            't(&wh->state, memory_order_acquire) == __BTRC_ARC_LIVE) {\n              '
            '      if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, memory_or'
            'der_relaxed) <= 1u)\n                        atomic_store_explicit(&__btr'
            'c_reverse_count, 2, memory_order_relaxed);\n                    return 0;'
            '\n                }\n            }\n            unsigned long long epoch = '
            '__btrc_arc_cur_epoch();\n            if (atomic_load_explicit(&header->li'
            've_epoch, memory_order_relaxed) == epoch) {\n                if (atomic_l'
            'oad_explicit(&__btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u'
            ')\n                    atomic_store_explicit(&__btrc_reverse_count, 2, me'
            'mory_order_relaxed);\n                return 0;\n            }\n           '
            ' if (w && w != object) {\n                __btrc_arc_header* wh = __btrc_'
            'arc_header_of(w);\n                if (atomic_load_explicit(&wh->live_epo'
            'ch, memory_order_acquire) == epoch\n                        && __btrc_arc'
            '_cur_epoch() == epoch) {\n                    if (atomic_load_explicit(&_'
            '_btrc_arc_shared.next_stripe, memory_order_relaxed) <= 1u)\n             '
            '           atomic_store_explicit(&__btrc_reverse_count, 2, memory_order_'
            'relaxed);\n                    return 0;\n                }\n            }\n'
            '            if (!__btrc_arc_incoming_teardown_pending(object)) {\n       '
            '         atomic_fetch_add_explicit(&header->pin_lock, 1u, memory_order_a'
            'cq_rel);\n                *out_suspect_type = type;\n            }\n       '
            ' }\n    }\n    return 0;\n#endif\n}\n#endif'
        ),
        depends_on=('__btrc_suspect_locked', '__btrc_arc_incoming_teardown_pending', '__btrc_arc_reverse_proves_live', '__btrc_forget_suspect', '__btrc_arc_deferred_state', '__btrc_arc_mutation_lock', '__btrc_arc_snapshot_gate_state', '__btrc_arc_topology_state', '__btrc_arc_topology_depth_state', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_release',
        c_source=(
            'static inline int __btrc_arc_release(\n        void* object, const __btrc'
            '_arc_type* type) {\n    if (!object) return 0;\n    __btrc_arc_header* hea'
            'der = __btrc_arc_header_of(object);\n#if defined(BTRC_SINGLE_THREADED) &&'
            ' defined(BTRC_BATCH_FAST_RUNTIME)\n    (void)type;\n    if (--header->rc ='
            '= 0) {\n        __btrc_arc_enqueue_locked(object);\n        __btrc_arc_dra'
            'in_deferred(0);\n    }\n    return 0;\n#else\n    const __btrc_arc_type* run'
            'time_type = __btrc_arc_type_of(object, type);\n    if (!runtime_type || !'
            'runtime_type->destroy) {\n        fprintf(stderr, "btrc: untyped managed '
            'release\\n");\n        exit(1);\n    }\n#ifdef BTRC_SINGLE_THREADED\n    if ('
            'header->rc > header->edge_rc + 1 && header->state == __BTRC_ARC_LIVE) {\n'
            '        header->rc--;\n        return 0;\n    }\n    if (__btrc_arc_shutdow'
            'n) {\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n  '
            '      exit(1);\n    }\n    if (!runtime_type->visit) {\n        __btrc_arc_'
            'release_leaf_obj(object, 0);\n        if (__btrc_tls.arc_deferred_head) _'
            '_btrc_arc_drain_deferred(0);\n        return 0;\n    }\n    const __btrc_ar'
            'c_type* suspect_type = NULL;\n    __btrc_arc_release_locked_obj(object, t'
            'ype, 0, &suspect_type);\n    if (suspect_type)\n        __btrc_arc_maybe_s'
            'uspect_pinned(object, suspect_type, 0);\n    if (__btrc_tls.arc_deferred_'
            'head) __btrc_arc_drain_deferred(0);\n    return 0;\n#else\n    if (!runtime'
            '_type->visit\n            || !atomic_load_explicit(&__btrc_arc_snapshotti'
            'ng, memory_order_acquire)) {\n        int cur = atomic_load_explicit(&hea'
            'der->rc, memory_order_relaxed);\n        int erc = atomic_load_explicit(&'
            'header->edge_rc, memory_order_relaxed);\n        /* Pinned across the dec'
            'rement: once it lands another thread may drop\n         * the last refere'
            'nce, and the destroyer waits for pins to clear before\n         * it free'
            's, so the edge and witness reads after the decrement read\n         * liv'
            'e memory. */\n        int pinned = cur > erc + 1\n                && atomi'
            'c_load_explicit(&header->state, memory_order_acquire) == __BTRC_ARC_LIVE'
            ';\n        if (pinned)\n            atomic_fetch_add_explicit(&header->pin'
            '_lock, 1u, memory_order_acq_rel);\n        if (pinned\n                && '
            'atomic_compare_exchange_strong_explicit(\n                    &header->rc'
            ', &cur, cur - 1,\n                    memory_order_seq_cst, memory_order_'
            'relaxed)) {\n            int erc2 = atomic_load_explicit(&header->edge_rc'
            ', memory_order_seq_cst);\n            if (cur - 1 > erc2) {\n             '
            '   atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_release'
            ');\n                return 0;\n            }\n            if (!runtime_type'
            '->visit) {\n                if (atomic_load_explicit(&header->witness_roo'
            't, memory_order_seq_cst) & 1u) {\n                    atomic_fetch_and_ex'
            'plicit(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);'
            '\n                    __btrc_arc_bump_epoch();\n                }\n        '
            '        atomic_fetch_sub_explicit(&header->pin_lock, 1u, memory_order_re'
            'lease);\n                return 0;\n            }\n            __btrc_tls_r'
            'ecord* tls_r = &__btrc_tls;\n            size_t stripe_r = __btrc_arc_str'
            'ipe_for(tls_r);\n            __btrc_arc_mutator_enter(stripe_r);\n        '
            '    __btrc_arc_obj_lock(object);\n            int do_suspect = 0;\n       '
            '     if (atomic_load_explicit(&header->witness_root, memory_order_seq_cs'
            't) & 1u) {\n                atomic_fetch_and_explicit(&header->witness_ro'
            'ot, (unsigned char)~1u, memory_order_relaxed);\n                __btrc_ar'
            'c_bump_epoch();\n            }\n            if (atomic_load_explicit(&head'
            'er->state, memory_order_acquire) == __BTRC_ARC_LIVE\n                    '
            '&& atomic_load_explicit(&header->rc, memory_order_acquire)\n             '
            '           == atomic_load_explicit(&header->edge_rc, memory_order_acquir'
            'e)\n                    && !__btrc_arc_incoming_teardown_pending(object))'
            ' {\n                atomic_fetch_add_explicit(&header->pin_lock, 1u, memo'
            'ry_order_acq_rel);\n                do_suspect = 1;\n            }\n       '
            '     __btrc_arc_obj_unlock(object);\n            atomic_fetch_sub_explici'
            't(&header->pin_lock, 1u, memory_order_release);\n            if (do_suspe'
            'ct)\n                __btrc_arc_maybe_suspect_pinned(object, runtime_type'
            ', stripe_r);\n            __btrc_arc_mutator_leave(stripe_r);\n           '
            ' if (tls_r->arc_deferred_head) __btrc_arc_drain_deferred(0);\n           '
            ' return 0;\n        }\n        if (pinned)\n            atomic_fetch_sub_ex'
            'plicit(&header->pin_lock, 1u, memory_order_release);\n    }\n    __btrc_tl'
            's_record* tls = &__btrc_tls;\n    size_t stripe = __btrc_arc_stripe_for(t'
            'ls);\n    __btrc_arc_mutator_enter(stripe);\n    if (!runtime_type->visit)'
            ' {\n        __btrc_arc_release_leaf_obj(object, 0);\n        __btrc_arc_mu'
            'tator_leave(stripe);\n        if (tls->arc_deferred_head) __btrc_arc_drai'
            'n_deferred(0);\n        return 0;\n    }\n    __btrc_arc_obj_lock(object);\n'
            '    const __btrc_arc_type* suspect_type = NULL;\n    __btrc_arc_release_l'
            'ocked_obj(object, type, 0, &suspect_type);\n    __btrc_arc_obj_unlock(obj'
            'ect);\n    if (suspect_type)\n        __btrc_arc_maybe_suspect_pinned(obje'
            'ct, suspect_type, stripe);\n    __btrc_arc_mutator_leave(stripe);\n    if '
            '(tls->arc_deferred_head) __btrc_arc_drain_deferred(0);\n    return 0;\n#en'
            'dif\n#endif\n}'
        ),
        depends_on=('__btrc_arc_release_impl', '__btrc_arc_mutation_lock', '__btrc_arc_drain', '__btrc_arc_snapshot_state', '__btrc_arc_incoming_teardown_pending'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_flush_cycles',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline int __btrc_flush_cycles(void) {\n    __btrc_arc_drain_deferre'
            'd(0);\n    return 0;\n}\n#else\nstatic int __btrc_flush_cycles(void) {\n    _'
            '_btrc_arc_drain_deferred(1);\n    return 0;\n}\n#endif'
        ),
        depends_on=('__btrc_arc_drain',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='hash',
        name='__btrc_hash_real',
        c_source=(
            'static inline unsigned int __btrc_hash_real(long double value) {\n    if '
            '(value == 0.0L) return 0U;\n    /* Hash a canonical-width conversion, not'
            ' long-double padding.\n       Equal real values convert to equal doubles;'
            ' unequal values\n       may collide, which is permitted by the hash contr'
            'act. */\n    double canonical = (double)value;\n    unsigned char bytes[si'
            'zeof canonical];\n    memcpy(bytes, &canonical, sizeof canonical);\n    un'
            'signed int h = 2166136261U;\n    for (size_t i = 0; i < sizeof canonical;'
            ' ++i) {\n        h ^= (unsigned int)bytes[i];\n        h *= 16777619U;\n   '
            ' }\n    return h;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='hash',
        name='__btrc_hash_str',
        c_source=(
            'static inline unsigned int __btrc_hash_str(const char* s) {\n    if (!s) '
            'return 0;\n    unsigned int h = 5381;\n    while (*s) { h = ((h << 5) + h)'
            ' + (unsigned char)*s++; }\n    return h;\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_suspect',
        c_source=(
            'static inline void __btrc_suspect(\n        void* obj, __btrc_visit_fn vi'
            'sit, __btrc_destroy_fn destroy) {\n#if defined(BTRC_SINGLE_THREADED) && d'
            'efined(BTRC_BATCH_FAST_RUNTIME)\n    (void)obj; (void)visit; (void)destro'
            'y;\n#else\n    if (!obj) return;\n    size_t stripe = __btrc_arc_my_stripe('
            ');\n    __btrc_arc_mutator_enter(stripe);\n    __btrc_arc_obj_lock(obj);\n '
            '   __btrc_arc_suspect_lock();\n    __btrc_suspect_locked(obj, visit, dest'
            'roy);\n    __btrc_arc_suspect_unlock();\n    __btrc_arc_obj_unlock(obj);\n '
            '   __btrc_arc_mutator_leave(stripe);\n#endif\n}'
        ),
        depends_on=('__btrc_suspect_locked', '__btrc_arc_mutation_lock'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_topology_begin',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void* __btrc_arc_topology_begin(void) {\n    __btrc_tls.arc_t'
            'opology_depth++;\n    return (void*)&__btrc_tls;\n}\n#else\nstatic void* __b'
            'trc_arc_topology_begin(void) {\n#ifdef BTRC_SINGLE_THREADED\n    if (__btr'
            'c_arc_shutdown) {\n        fprintf(stderr, "btrc: ARC operation after shu'
            'tdown\\n");\n        exit(1);\n    }\n    if (__btrc_tls.arc_topology_depth '
            '== INT_MAX) {\n        fprintf(stderr, "btrc: ARC topology scope overflow'
            '\\n");\n        exit(1);\n    }\n    __btrc_tls.arc_topology_depth++;\n    re'
            'turn (void*)&__btrc_arc_topology_active;\n#else\n    if (__btrc_tls.arc_to'
            'pology_depth > 0) {\n        if (__btrc_tls.arc_topology_depth == INT_MAX'
            ') {\n            fprintf(stderr, "btrc: ARC topology scope overflow\\n");\n'
            '            exit(1);\n        }\n        __btrc_tls.arc_topology_depth++;\n'
            '        return (void*)&__btrc_arc_topology_active;\n    }\n    size_t stri'
            'pe = __btrc_arc_my_stripe();\n    for (unsigned int spins = 0u;;) {\n     '
            '   if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire))'
            ' {\n            fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n'
            '            exit(1);\n        }\n        while (atomic_load_explicit(\n    '
            '                &__btrc_arc_snapshot_pending, memory_order_acquire)\n    '
            '            || atomic_load_explicit(\n                    &__btrc_arc_sna'
            'pshotting, memory_order_acquire)\n                || (atomic_load_explici'
            't(\n                    &__btrc_arc_topology_flush_pending, memory_order_'
            'acquire)\n                    && !__btrc_tls.arc_draining)) {\n           '
            ' if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {'
            '\n                fprintf(stderr, "btrc: ARC operation after shutdown\\n")'
            ';\n                exit(1);\n            }\n            __btrc_arc_lock_bac'
            'koff(&spins);\n        }\n        atomic_fetch_add_explicit(\n            &'
            '__btrc_arc_shared.stripes[stripe].topo_entering, 1, memory_order_seq_cst'
            ');\n        if (!atomic_load_explicit(\n                &__btrc_arc_snapsh'
            'otting, memory_order_seq_cst)\n                && !atomic_load_explicit(\n'
            '                    &__btrc_arc_snapshot_pending, memory_order_seq_cst)\n'
            '                && (!atomic_load_explicit(\n                    &__btrc_a'
            'rc_topology_flush_pending, memory_order_seq_cst)\n                    || '
            '__btrc_tls.arc_draining)) {\n            atomic_fetch_add_explicit(\n     '
            '           &__btrc_arc_shared.stripes[stripe].topology, 1, memory_order_'
            'seq_cst);\n            atomic_fetch_sub_explicit(\n                &__btrc'
            '_arc_shared.stripes[stripe].topo_entering, 1, memory_order_release);\n   '
            '         __btrc_tls.arc_topology_depth = 1;\n            return (void*)&_'
            '_btrc_arc_topology_active;\n        }\n        atomic_fetch_sub_explicit(\n'
            '            &__btrc_arc_shared.stripes[stripe].topo_entering, 1, memory_'
            'order_release);\n    }\n#endif\n}\n#endif'
        ),
        depends_on=('__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_snapshot_gate_state', '__btrc_arc_shutdown_state', '__btrc_arc_topology_state', '__btrc_arc_topology_depth_state'),
        required_headers=('limits.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_topology_leave',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline int __btrc_arc_topology_leave(void* token) {\n    if (!token)'
            ' return 0;\n    __btrc_tls.arc_topology_depth--;\n    if (__btrc_tls.arc_t'
            'opology_depth > 0) return 0;\n    return __btrc_tls.arc_deferred_head != '
            'NULL ? 2 : 0;\n}\n#else\nstatic int __btrc_arc_topology_leave(void* token) '
            '{\n    if (!token) return 0;\n    if (token != (void*)&__btrc_arc_topology'
            '_active\n            || __btrc_tls.arc_topology_depth <= 0) {\n        fpr'
            'intf(stderr, "btrc: invalid ARC topology scope\\n");\n        exit(1);\n   '
            ' }\n    __btrc_tls.arc_topology_depth--;\n    if (__btrc_tls.arc_topology_'
            'depth > 0) return 0;\n    if (__BTRC_AL(&__btrc_arc_shutdown, memory_orde'
            'r_acquire)) {\n        fprintf(stderr, "btrc: ARC operation after shutdow'
            'n\\n");\n        exit(1);\n    }\n#ifdef BTRC_SINGLE_THREADED\n    if (__btrc'
            '_arc_topology_flush_pending) return 1;\n    return __btrc_tls.arc_deferre'
            'd_head != NULL ? 2 : 0;\n#else\n    size_t stripe = __btrc_arc_my_stripe()'
            ';\n    if (atomic_fetch_sub_explicit(\n            &__btrc_arc_shared.stri'
            'pes[stripe].topology, 1, memory_order_seq_cst) <= 0) {\n        fprintf(s'
            'tderr, "btrc: invalid ARC topology scope\\n");\n        exit(1);\n    }\n   '
            ' if (atomic_load_explicit(\n            &__btrc_arc_topology_flush_pendin'
            'g, memory_order_seq_cst))\n        return !__btrc_arc_any_topology_active'
            '() ? 1 : 0;\n    return __btrc_tls.arc_deferred_head != NULL ? 2 : 0;\n#en'
            'dif\n}\n#endif'
        ),
        depends_on=('__btrc_arc_lock_state', '__btrc_arc_shutdown_state', '__btrc_arc_topology_state', '__btrc_arc_topology_depth_state'),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_abandon_callback_state',
        c_source=(
            'typedef void (*__btrc_abandon_drain_fn)(void);\n/* __btrc_tls.abandon_dra'
            'in_callback lives in the thread-local record __btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_abandon_queue_drain',
        c_source=(
            'static inline void __btrc_arc_drain_pending_abandons(void) {\n    __btrc_'
            'abandon_drain_fn callback =\n        __btrc_tls.abandon_drain_callback;\n '
            '   if (callback) callback();\n}'
        ),
        depends_on=('__btrc_arc_abandon_callback_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_topology_cleanup',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_arc_topology_cleanup(void* token) {\n    (void)__'
            'btrc_arc_topology_leave(token);\n    __btrc_arc_drain_pending_abandons();'
            '\n    __btrc_arc_drain_deferred(0);\n}\n#else\nstatic void __btrc_arc_topolo'
            'gy_cleanup(void* token) {\n    int should_flush = __btrc_arc_topology_lea'
            've(token);\n    __btrc_arc_drain_pending_abandons();\n    if (should_flush'
            ' == 1)\n        (void)__btrc_flush_cycles();\n    __btrc_arc_drain_deferre'
            'd(0);\n}\n#endif'
        ),
        depends_on=('__btrc_arc_topology_leave', '__btrc_arc_abandon_queue_drain', '__btrc_flush_cycles', '__btrc_arc_drain'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_topology_complete',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_arc_topology_complete(\n        void* volatile* t'
            'oken_ref) {\n    if (!token_ref || !*token_ref) return;\n    void* token ='
            ' *token_ref;\n    *token_ref = NULL;\n    (void)__btrc_arc_topology_leave('
            'token);\n    __btrc_arc_drain_pending_abandons();\n    __btrc_arc_drain_de'
            'ferred(0);\n}\n#else\nstatic void __btrc_arc_topology_complete(\n        voi'
            'd* volatile* token_ref) {\n    if (!token_ref || !*token_ref) return;\n   '
            ' void* token = *token_ref;\n    *token_ref = NULL;\n    int should_flush ='
            ' __btrc_arc_topology_leave(token);\n    __btrc_arc_drain_pending_abandons'
            '();\n    if (should_flush == 1)\n        (void)__btrc_flush_cycles();\n    '
            '__btrc_arc_drain_deferred(0);\n}\n#endif'
        ),
        depends_on=('__btrc_arc_topology_leave', '__btrc_arc_abandon_queue_drain', '__btrc_flush_cycles', '__btrc_arc_drain'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_exclusive_snapshot',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static void __btrc_arc_exclusive_snapshot_begin(void) {\n#ifdef BTRC_SING'
            'LE_THREADED\n    if (__btrc_arc_shutdown) {\n        fprintf(stderr, "btrc'
            ': ARC operation after shutdown\\n");\n        exit(1);\n    }\n    if (__btr'
            'c_tls.arc_topology_depth != 0) {\n        fprintf(stderr, "btrc: ARC snap'
            'shot inside topology mutation\\n");\n        exit(1);\n    }\n    __btrc_arc'
            '_snapshotting = 1;\n#else\n    for (unsigned int spins = 0u;;) {\n        _'
            '_btrc_arc_lock_raw();\n        if (atomic_load_explicit(&__btrc_arc_shutd'
            'own, memory_order_acquire)) {\n            __btrc_arc_unlock_raw();\n     '
            '       fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n        '
            '    exit(1);\n        }\n        if (__btrc_tls.arc_topology_depth != 0) {'
            '\n            __btrc_arc_unlock_raw();\n            fprintf(stderr, "btrc:'
            ' ARC snapshot inside topology mutation\\n");\n            exit(1);\n       '
            ' }\n        if (!atomic_load_explicit(\n                    &__btrc_arc_sn'
            'apshot_pending, memory_order_acquire)\n                && !atomic_load_ex'
            'plicit(\n                    &__btrc_arc_snapshotting, memory_order_acqui'
            're)) {\n            atomic_store_explicit(\n                &__btrc_arc_sn'
            'apshot_pending, 1, memory_order_seq_cst);\n            __btrc_arc_unlock_'
            'raw();\n            break;\n        }\n        __btrc_arc_unlock_raw();\n   '
            '     while (atomic_load_explicit(\n                    &__btrc_arc_snapsh'
            'ot_pending, memory_order_acquire)\n                || atomic_load_explici'
            't(\n                    &__btrc_arc_snapshotting, memory_order_acquire))\n'
            '            __btrc_arc_lock_backoff(&spins);\n    }\n    for (unsigned int'
            ' spins = 0u;;) {\n        if (atomic_load_explicit(&__btrc_arc_shutdown, '
            'memory_order_acquire)) {\n            fprintf(stderr, "btrc: ARC operatio'
            'n after shutdown\\n");\n            exit(1);\n        }\n        if (!__btrc'
            '_arc_any_topology_active()) {\n            __btrc_arc_lock_raw();\n       '
            '     if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire'
            ')) {\n                __btrc_arc_unlock_raw();\n                fprintf(st'
            'derr, "btrc: ARC operation after shutdown\\n");\n                exit(1);\n'
            '            }\n            if (!__btrc_arc_any_topology_active()) {\n     '
            '           atomic_store_explicit(\n                    &__btrc_arc_snapsh'
            'otting, 1, memory_order_seq_cst);\n                atomic_store_explicit('
            '\n                    &__btrc_arc_snapshot_pending, 0, memory_order_relea'
            'se);\n                __btrc_arc_unlock_raw();\n                __btrc_arc'
            '_drain_all_mutators();\n                return;\n            }\n           '
            ' __btrc_arc_unlock_raw();\n        }\n        __btrc_arc_lock_backoff(&spi'
            'ns);\n    }\n#endif\n}\n\nstatic void __btrc_arc_exclusive_snapshot_end(void)'
            ' {\n#ifdef BTRC_SINGLE_THREADED\n    if (!__btrc_arc_snapshotting) {\n     '
            '   fprintf(stderr, "btrc: invalid ARC snapshot completion\\n");\n        e'
            'xit(1);\n    }\n    __btrc_arc_snapshotting = 0;\n#else\n    __btrc_arc_lock'
            '_raw();\n    if (!atomic_load_explicit(\n            &__btrc_arc_snapshott'
            'ing, memory_order_acquire)) {\n        __btrc_arc_unlock_raw();\n        f'
            'printf(stderr, "btrc: invalid ARC snapshot completion\\n");\n        exit('
            '1);\n    }\n    atomic_store_explicit(\n        &__btrc_arc_snapshotting, 0'
            ', memory_order_release);\n    __btrc_arc_unlock_raw();\n#endif\n}\n#endif'
        ),
        depends_on=('__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_snapshot_gate_state', '__btrc_arc_shutdown_state', '__btrc_arc_topology_state', '__btrc_arc_topology_depth_state'),
        required_headers=('limits.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_register_incoming',
        c_source=(
            '#if !defined(BTRC_SINGLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n'
            'static void __btrc_arc_register_incoming(\n        void* object, void* ow'
            'ner) {\n    if (!owner) {\n        fprintf(stderr, "btrc: managed edge req'
            'uires an owner\\n");\n        exit(1);\n    }\n    __btrc_arc_header* header'
            ' = __btrc_arc_header_of(object);\n    if (!header->type || !header->type-'
            '>visit) return;\n    __btrc_arc_incoming* incoming;\n    __btrc_tls_record'
            '* tls = &__btrc_tls;\n    if (tls->arc_incoming_free) {\n        incoming '
            '= (__btrc_arc_incoming*)tls->arc_incoming_free;\n        tls->arc_incomin'
            'g_free = incoming->next;\n        tls->arc_incoming_free_count--;\n    } e'
            'lse {\n        incoming = (__btrc_arc_incoming*)\n            __btrc_safe_'
            'realloc(NULL, sizeof(__btrc_arc_incoming));\n    }\n    incoming->owner = '
            'owner;\n    incoming->next = header->incoming;\n    header->incoming = inc'
            'oming;\n    if (owner != object) {\n        void* cur_witness = __BTRC_AL('
            '\n            &header->live_witness, memory_order_relaxed);\n        if (!'
            'cur_witness || cur_witness == object)\n            __BTRC_AS(\n           '
            '     &header->live_witness, owner, memory_order_release);\n    }\n}\n#endif'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_safe_realloc', '__btrc_tls_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_retain_checked',
        c_source=(
            '/* The retain behind both forms. On a destroying object the plain form d'
            'oes not\n * return; the try form (`recoverable`) unlocks and returns 1, a'
            'nd\n * __btrc_arc_try_retain raises. */\nstatic inline int __btrc_arc_reta'
            'in_checked(void* object, int recoverable) {\n    if (!object) return 0;\n '
            '   __btrc_arc_header* header = __btrc_arc_header_of(object);\n#if defined'
            '(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    if (heade'
            'r->state != __BTRC_ARC_LIVE) {\n        if (recoverable) return 1;\n      '
            '  __btrc_arc_raise_unlocked(\n            header->type, "cannot retain de'
            'stroying managed object");\n    }\n    header->rc++;\n    return 0;\n#elif d'
            'efined(BTRC_SINGLE_THREADED)\n    __btrc_arc_validate(object);\n    if (he'
            'ader->state != __BTRC_ARC_LIVE) {\n        if (recoverable) return 1;\n   '
            '     __btrc_arc_raise_unlocked(\n            header->type, "cannot retain'
            ' destroying managed object");\n    }\n    if (header->rc == INT_MAX) { fpr'
            'intf(stderr, "btrc: reference count overflow\\n"); exit(1); }\n    header-'
            '>rc++;\n    if (header->live_witness == object) header->live_witness = NU'
            'LL;\n    return 0;\n#else\n    const __btrc_arc_type* fast_type = header->t'
            'ype;\n    if (fast_type\n            && (!fast_type->visit\n               '
            ' || (!atomic_load_explicit(&__btrc_arc_snapshotting, memory_order_acquir'
            'e)\n                    && atomic_load_explicit(&header->live_witness, me'
            'mory_order_relaxed) != object))) {\n        int cur = atomic_load_explici'
            't(&header->rc, memory_order_relaxed);\n        if (cur > 0 && cur < INT_M'
            'AX\n                && atomic_load_explicit(&header->state, memory_order_'
            'acquire) == __BTRC_ARC_LIVE\n                && atomic_compare_exchange_s'
            'trong_explicit(\n                    &header->rc, &cur, cur + 1,\n        '
            '            memory_order_acq_rel, memory_order_relaxed)) {\n            r'
            'eturn 0;\n        }\n    }\n    size_t stripe = __btrc_arc_my_stripe();\n   '
            ' __btrc_arc_mutator_enter(stripe);\n    __btrc_arc_obj_lock(object);\n    '
            '__btrc_arc_validate(object);\n    const __btrc_arc_type* type = header->t'
            'ype;\n    if (atomic_load_explicit(&header->state, memory_order_acquire) '
            '!= __BTRC_ARC_LIVE) {\n        __btrc_arc_obj_unlock(object);\n        __b'
            'trc_arc_mutator_leave(stripe);\n        if (recoverable) return 1;\n      '
            '  __btrc_arc_raise_unlocked(\n            type, "cannot retain destroying'
            ' managed object");\n    }\n    int prev = atomic_fetch_add_explicit(&heade'
            'r->rc, 1, memory_order_relaxed);\n    if (prev == INT_MAX) { fprintf(stde'
            'rr, "btrc: reference count overflow\\n"); exit(1); }\n    void* witness = '
            'atomic_load_explicit(&header->live_witness, memory_order_relaxed);\n    i'
            'f (witness == object) {\n        atomic_compare_exchange_strong_explicit('
            '\n            &header->live_witness, &witness, NULL,\n            memory_o'
            'rder_relaxed, memory_order_relaxed);\n    }\n    __btrc_arc_validate(objec'
            't);\n    __btrc_arc_obj_unlock(object);\n    __btrc_arc_mutator_leave(stri'
            'pe);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state', '__btrc_arc_snapshot_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_retain',
        c_source=(
            'static inline int __btrc_arc_retain(void* object) {\n    return __btrc_ar'
            'c_retain_checked(object, 0);\n}'
        ),
        depends_on=('__btrc_arc_retain_checked',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_retain_edge_checked',
        c_source=(
            '/* The edge retain behind both forms: see __btrc_arc_retain_checked. */\n'
            'static inline int __btrc_arc_retain_edge_checked(\n        void* object, '
            'void* owner, int recoverable) {\n    if (!object) return 0;\n#if defined(B'
            'TRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    __btrc_arc_'
            'header* header = __btrc_arc_header_of(object);\n    if (header->state != '
            '__BTRC_ARC_LIVE\n            || (owner && __btrc_arc_header_of(owner)->st'
            'ate != __BTRC_ARC_LIVE)) {\n        if (recoverable) return 1;\n        __'
            'btrc_arc_raise_unlocked(\n            header->type, "cannot retain destro'
            'ying managed object");\n    }\n    header->rc++;\n    return 0;\n#elif defin'
            'ed(BTRC_SINGLE_THREADED)\n    if (__btrc_arc_shutdown) {\n        fprintf('
            'stderr, "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n'
            '    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    __btrc'
            '_arc_validate(object);\n    if (owner) __btrc_arc_validate(owner);\n    co'
            'nst __btrc_arc_type* error_type = header->type;\n    int owner_bad = owne'
            'r && __btrc_arc_header_of(owner)->state != __BTRC_ARC_LIVE;\n    if (head'
            'er->state != __BTRC_ARC_LIVE || owner_bad) {\n        if (owner_bad) erro'
            'r_type = __btrc_arc_header_of(owner)->type;\n        if (recoverable) ret'
            'urn 1;\n        __btrc_arc_raise_unlocked(\n            error_type, "canno'
            't retain destroying managed object");\n    }\n    if (!owner) {\n        fp'
            'rintf(stderr, "btrc: managed edge requires an owner\\n");\n        exit(1)'
            ';\n    }\n    if (header->rc == INT_MAX || header->edge_rc == INT_MAX) {\n '
            '       fprintf(stderr, "btrc: reference count overflow\\n");\n        exit'
            '(1);\n    }\n    header->rc++;\n    header->edge_rc++;\n    if (!header->typ'
            'e || header->type->visit)\n        __btrc_arc_register_incoming(object, o'
            'wner);\n    __btrc_arc_validate(object);\n    return 0;\n#else\n    size_t s'
            'tripe = __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n  '
            '  __btrc_arc_header* header = __btrc_arc_header_of(object);\n    if (head'
            'er->type && !header->type->visit) {\n        __btrc_arc_validate_unlocked'
            '(object);\n        if (owner) __btrc_arc_validate_unlocked(owner);\n      '
            '  const __btrc_arc_type* error_type = header->type;\n        int obj_stat'
            'e = atomic_load_explicit(&header->state, memory_order_acquire);\n        '
            'int owner_bad = owner && atomic_load_explicit(\n            &__btrc_arc_h'
            'eader_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;\n      '
            '  if (obj_state != __BTRC_ARC_LIVE || owner_bad) {\n            if (owner'
            '_bad) error_type = __btrc_arc_header_of(owner)->type;\n            __btrc'
            '_arc_mutator_leave(stripe);\n            if (recoverable) return 1;\n     '
            '       __btrc_arc_raise_unlocked(\n                error_type, "cannot re'
            'tain destroying managed object");\n        }\n        if (!owner) {\n      '
            '      fprintf(stderr, "btrc: managed edge requires an owner\\n");\n       '
            '     exit(1);\n        }\n        int prev_rc = atomic_fetch_add_explicit('
            '&header->rc, 1, memory_order_relaxed);\n        if (prev_rc == INT_MAX) {'
            ' fprintf(stderr, "btrc: reference count overflow\\n"); exit(1); }\n       '
            ' int prev_erc = atomic_fetch_add_explicit(&header->edge_rc, 1, memory_or'
            'der_release);\n        if (prev_erc == INT_MAX) { fprintf(stderr, "btrc: '
            'reference count overflow\\n"); exit(1); }\n        __btrc_arc_mutator_leav'
            'e(stripe);\n        return 0;\n    }\n    void* locks[3];\n    int lock_coun'
            't = 0;\n    __btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);'
            '\n    __btrc_arc_validate(object);\n    if (owner) __btrc_arc_validate(own'
            'er);\n    const __btrc_arc_type* error_type = header->type;\n    int obj_s'
            'tate = atomic_load_explicit(&header->state, memory_order_acquire);\n    i'
            'nt owner_bad = owner && atomic_load_explicit(\n        &__btrc_arc_header'
            '_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;\n    if (obj'
            '_state != __BTRC_ARC_LIVE || owner_bad) {\n        if (owner_bad) error_t'
            'ype = __btrc_arc_header_of(owner)->type;\n        __btrc_arc_unlock_objs('
            'locks, lock_count);\n        __btrc_arc_mutator_leave(stripe);\n        if'
            ' (recoverable) return 1;\n        __btrc_arc_raise_unlocked(\n            '
            'error_type, "cannot retain destroying managed object");\n    }\n    int pr'
            'ev_rc = atomic_fetch_add_explicit(&header->rc, 1, memory_order_relaxed);'
            '\n    if (prev_rc == INT_MAX) { fprintf(stderr, "btrc: reference count ov'
            'erflow\\n"); exit(1); }\n    int prev_erc = atomic_fetch_add_explicit(&hea'
            'der->edge_rc, 1, memory_order_release);\n    if (prev_erc == INT_MAX) { f'
            'printf(stderr, "btrc: reference count overflow\\n"); exit(1); }\n    __btr'
            'c_arc_register_incoming(object, owner);\n    __btrc_arc_validate(object);'
            '\n    __btrc_arc_unlock_objs(locks, lock_count);\n    __btrc_arc_mutator_l'
            'eave(stripe);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_register_incoming', '__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_retain_edge',
        c_source=(
            'static inline int __btrc_arc_retain_edge(\n        void* object, void* ow'
            'ner) {\n    return __btrc_arc_retain_edge_checked(object, owner, 0);\n}'
        ),
        depends_on=('__btrc_arc_retain_edge_checked',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_adopt_edge_checked',
        c_source=(
            '/* The edge adoption behind both forms: see __btrc_arc_retain_checked. *'
            '/\nstatic inline int __btrc_arc_adopt_edge_checked(\n        void* object,'
            ' void* owner, int recoverable) {\n    if (!object) return 0;\n#if defined('
            'BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    if (recove'
            'rable) {\n        if (__btrc_arc_header_of(object)->state != __BTRC_ARC_L'
            'IVE\n                || (owner && __btrc_arc_header_of(owner)->state != _'
            '_BTRC_ARC_LIVE))\n            return 1;\n    }\n    (void)owner;\n    return'
            ' 0;\n#elif defined(BTRC_SINGLE_THREADED)\n    if (__btrc_arc_shutdown) {\n '
            '       fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n        '
            'exit(1);\n    }\n    __btrc_arc_header* header = __btrc_arc_header_of(obje'
            'ct);\n    __btrc_arc_validate(object);\n    if (owner) __btrc_arc_validate'
            '(owner);\n    const __btrc_arc_type* error_type = header->type;\n    int o'
            'wner_bad = owner && __btrc_arc_header_of(owner)->state != __BTRC_ARC_LIV'
            'E;\n    if (header->state != __BTRC_ARC_LIVE || owner_bad) {\n        if ('
            'owner_bad) error_type = __btrc_arc_header_of(owner)->type;\n        if (r'
            'ecoverable) return 1;\n        __btrc_arc_raise_unlocked(\n            err'
            'or_type, "cannot retain destroying managed object");\n    }\n    if (!owne'
            'r) {\n        fprintf(stderr, "btrc: managed edge requires an owner\\n");\n'
            '        exit(1);\n    }\n    if (header->edge_rc < 0 || header->edge_rc =='
            ' INT_MAX || header->edge_rc >= header->rc) {\n        fprintf(stderr, "bt'
            'rc: invalid owned-edge adoption\\n");\n        exit(1);\n    }\n    if (!hea'
            'der->type || header->type->visit)\n        __btrc_arc_register_incoming(o'
            'bject, owner);\n    header->edge_rc++;\n    if (header->edge_rc == header-'
            '>rc && (header->witness_root & 1u)) {\n        header->witness_root &= (u'
            'nsigned char)~1u;\n        __btrc_arc_bump_epoch();\n    }\n    __btrc_arc_'
            'validate(object);\n    return 0;\n#else\n    size_t stripe = __btrc_arc_my_'
            'stripe();\n    __btrc_arc_mutator_enter(stripe);\n    __btrc_arc_header* h'
            'eader = __btrc_arc_header_of(object);\n    if (header->type && !header->t'
            'ype->visit) {\n        int lock_owner = owner && owner != object\n        '
            '    && (!__btrc_arc_header_of(owner)->type\n                || __btrc_arc'
            '_header_of(owner)->type->visit != NULL);\n        if (lock_owner) __btrc_'
            'arc_obj_lock(owner);\n        __btrc_arc_validate_unlocked(object);\n     '
            '   if (owner) {\n            if (lock_owner) __btrc_arc_validate(owner);\n'
            '            else __btrc_arc_validate_unlocked(owner);\n        }\n        '
            'const __btrc_arc_type* error_type = header->type;\n        int obj_state '
            '= atomic_load_explicit(&header->state, memory_order_acquire);\n        in'
            't owner_bad = owner && atomic_load_explicit(\n            &__btrc_arc_hea'
            'der_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;\n        '
            'if (obj_state != __BTRC_ARC_LIVE || owner_bad) {\n            if (owner_b'
            'ad) error_type = __btrc_arc_header_of(owner)->type;\n            if (lock'
            '_owner) __btrc_arc_obj_unlock(owner);\n            __btrc_arc_mutator_lea'
            've(stripe);\n            if (recoverable) return 1;\n            __btrc_ar'
            'c_raise_unlocked(\n                error_type, "cannot retain destroying '
            'managed object");\n        }\n        if (!owner) {\n            if (lock_o'
            'wner) __btrc_arc_obj_unlock(owner);\n            fprintf(stderr, "btrc: m'
            'anaged edge requires an owner\\n");\n            exit(1);\n        }\n      '
            '  int prev_erc = atomic_fetch_add_explicit(&header->edge_rc, 1, memory_o'
            'rder_seq_cst);\n        if (prev_erc < 0 || prev_erc == INT_MAX) {\n      '
            '      fprintf(stderr, "btrc: invalid owned-edge adoption\\n");\n          '
            '  exit(1);\n        }\n        if ((atomic_load_explicit(&header->witness_'
            'root, memory_order_seq_cst) & 1u)\n                && prev_erc + 1 >= ato'
            'mic_load_explicit(&header->rc, memory_order_acquire)) {\n            atom'
            'ic_fetch_and_explicit(&header->witness_root, (unsigned char)~1u, memory_'
            'order_relaxed);\n            __btrc_arc_bump_epoch();\n        }\n        _'
            '_btrc_arc_validate_unlocked(object);\n        if (lock_owner) __btrc_arc_'
            'obj_unlock(owner);\n        __btrc_arc_mutator_leave(stripe);\n        ret'
            'urn 0;\n    }\n    void* locks[3];\n    int lock_count = 0;\n    __btrc_arc_'
            'lock_objs(object, owner, NULL, locks, lock_count);\n    __btrc_arc_valida'
            'te(object);\n    if (owner) __btrc_arc_validate(owner);\n    const __btrc_'
            'arc_type* error_type = header->type;\n    int obj_state = atomic_load_exp'
            'licit(&header->state, memory_order_acquire);\n    int owner_bad = owner &'
            '& atomic_load_explicit(\n        &__btrc_arc_header_of(owner)->state, mem'
            'ory_order_acquire) != __BTRC_ARC_LIVE;\n    if (obj_state != __BTRC_ARC_L'
            'IVE || owner_bad) {\n        if (owner_bad) error_type = __btrc_arc_heade'
            'r_of(owner)->type;\n        __btrc_arc_unlock_objs(locks, lock_count);\n  '
            '      __btrc_arc_mutator_leave(stripe);\n        if (recoverable) return '
            '1;\n        __btrc_arc_raise_unlocked(\n            error_type, "cannot re'
            'tain destroying managed object");\n    }\n    int cur_erc = atomic_load_ex'
            'plicit(&header->edge_rc, memory_order_relaxed);\n    int cur_rc = atomic_'
            'load_explicit(&header->rc, memory_order_acquire);\n    if (cur_erc == INT'
            '_MAX || cur_erc >= cur_rc) {\n        fprintf(stderr, "btrc: invalid owne'
            'd-edge adoption\\n");\n        exit(1);\n    }\n    __btrc_arc_register_inco'
            'ming(object, owner);\n    atomic_fetch_add_explicit(&header->edge_rc, 1, '
            'memory_order_seq_cst);\n    if (cur_erc + 1 == cur_rc\n            && (ato'
            'mic_load_explicit(&header->witness_root, memory_order_seq_cst) & 1u)) {\n'
            '        atomic_fetch_and_explicit(&header->witness_root, (unsigned char)'
            '~1u, memory_order_relaxed);\n        __btrc_arc_bump_epoch();\n    }\n    _'
            '_btrc_arc_validate(object);\n    __btrc_arc_unlock_objs(locks, lock_count'
            ');\n    __btrc_arc_mutator_leave(stripe);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_register_incoming', '__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_adopt_edge',
        c_source=(
            'static inline int __btrc_arc_adopt_edge(\n        void* object, void* own'
            'er) {\n    return __btrc_arc_adopt_edge_checked(object, owner, 0);\n}'
        ),
        depends_on=('__btrc_arc_adopt_edge_checked',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_unlink_edge',
        c_source=(
            'static inline int __btrc_arc_unlink_edge(\n        void* object, void* ow'
            'ner) {\n    if (!object) return 0;\n#if defined(BTRC_SINGLE_THREADED) && d'
            'efined(BTRC_BATCH_FAST_RUNTIME)\n    (void)owner;\n    return 0;\n#elif def'
            'ined(BTRC_SINGLE_THREADED)\n    if (__btrc_arc_shutdown) {\n        fprint'
            'f(stderr, "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    '
            '}\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    __bt'
            'rc_arc_validate(object);\n    if (owner) __btrc_arc_validate(owner);\n    '
            'int owner_state = owner ? __btrc_arc_header_of(owner)->state : __BTRC_AR'
            'C_LIVE;\n    if (header->state != __BTRC_ARC_LIVE\n            || (owner &'
            '& owner_state != __BTRC_ARC_LIVE\n                && owner_state != __BTR'
            'C_ARC_DESTROYING)) {\n        const __btrc_arc_type* type = header->type;'
            '\n        if (owner && owner_state != __BTRC_ARC_LIVE\n                && '
            'owner_state != __BTRC_ARC_DESTROYING)\n            type = __btrc_arc_head'
            'er_of(owner)->type;\n        __btrc_arc_raise_unlocked(\n            type,'
            ' "cannot retain destroying managed object");\n    }\n    if (!header->type'
            ' || header->type->visit)\n        __btrc_arc_unregister_incoming(object, '
            'owner);\n    return 0;\n#else\n    size_t stripe = __btrc_arc_my_stripe();\n'
            '    __btrc_arc_mutator_enter(stripe);\n    __btrc_arc_header* header = __'
            'btrc_arc_header_of(object);\n    if (header->type && !header->type->visit'
            ') {\n        int lock_owner = owner && owner != object\n            && (!_'
            '_btrc_arc_header_of(owner)->type\n                || __btrc_arc_header_of'
            '(owner)->type->visit != NULL);\n        if (lock_owner) __btrc_arc_obj_lo'
            'ck(owner);\n        __btrc_arc_validate_unlocked(object);\n        if (own'
            'er) {\n            if (lock_owner) __btrc_arc_validate(owner);\n          '
            '  else __btrc_arc_validate_unlocked(owner);\n        }\n        int obj_st'
            'ate = atomic_load_explicit(&header->state, memory_order_acquire);\n      '
            '  int owner_state = owner\n            ? atomic_load_explicit(&__btrc_arc'
            '_header_of(owner)->state, memory_order_acquire)\n            : __BTRC_ARC'
            '_LIVE;\n        if (obj_state != __BTRC_ARC_LIVE\n                || (owne'
            'r && owner_state != __BTRC_ARC_LIVE\n                    && owner_state !'
            '= __BTRC_ARC_DESTROYING)) {\n            const __btrc_arc_type* type = he'
            'ader->type;\n            if (owner && owner_state != __BTRC_ARC_LIVE\n    '
            '                && owner_state != __BTRC_ARC_DESTROYING)\n               '
            ' type = __btrc_arc_header_of(owner)->type;\n            if (lock_owner) _'
            '_btrc_arc_obj_unlock(owner);\n            __btrc_arc_mutator_leave(stripe'
            ');\n            __btrc_arc_raise_unlocked(\n                type, "cannot '
            'retain destroying managed object");\n        }\n        if (lock_owner) __'
            'btrc_arc_obj_unlock(owner);\n        __btrc_arc_mutator_leave(stripe);\n  '
            '      return 0;\n    }\n    void* locks[3];\n    int lock_count = 0;\n    __'
            'btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);\n    __btrc_a'
            'rc_validate(object);\n    if (owner) __btrc_arc_validate(owner);\n    int '
            'obj_state = atomic_load_explicit(&header->state, memory_order_acquire);\n'
            '    int owner_state = owner\n        ? atomic_load_explicit(&__btrc_arc_h'
            'eader_of(owner)->state, memory_order_acquire)\n        : __BTRC_ARC_LIVE;'
            '\n    if (obj_state != __BTRC_ARC_LIVE\n            || (owner && owner_sta'
            'te != __BTRC_ARC_LIVE\n                && owner_state != __BTRC_ARC_DESTR'
            'OYING)) {\n        const __btrc_arc_type* type = header->type;\n        if'
            ' (owner && owner_state != __BTRC_ARC_LIVE\n                && owner_state'
            ' != __BTRC_ARC_DESTROYING)\n            type = __btrc_arc_header_of(owner'
            ')->type;\n        __btrc_arc_unlock_objs(locks, lock_count);\n        __bt'
            'rc_arc_mutator_leave(stripe);\n        __btrc_arc_raise_unlocked(\n       '
            '     type, "cannot retain destroying managed object");\n    }\n    __btrc_'
            'arc_unregister_incoming(object, owner);\n    __btrc_arc_unlock_objs(locks'
            ', lock_count);\n    __btrc_arc_mutator_leave(stripe);\n    return 0;\n#endi'
            'f\n}'
        ),
        depends_on=('__btrc_arc_unregister_incoming', '__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_replace_edge_checked',
        c_source=(
            '/* The edge replacement behind both forms. Publishing a replacement is a'
            '\n * retain, so the try form may refuse it: `recoverable` unlocks and ret'
            'urns -1\n * with the slot unchanged, and __btrc_arc_try_replace_edge rais'
            'es. Clearing\n * the slot (a NULL replacement) is a release and is never '
            'recoverable. */\nstatic inline int __btrc_arc_replace_edge_checked(\n     '
            '   volatile void* slot_storage, __btrc_arc_slot_access_fn access,\n      '
            '  void* replacement, void* owner,\n        const __btrc_arc_type* fallbac'
            'k, int adopt, int recoverable) {\n    if (!slot_storage || !access || !ow'
            'ner) {\n        fprintf(stderr, "btrc: managed edge replacement requires '
            'a slot and owner\\n");\n        exit(1);\n    }\n#if defined(BTRC_SINGLE_THR'
            'EADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    (void)fallback;\n    void*'
            ' object = access(slot_storage, NULL, NULL, 0);\n    if (recoverable && re'
            'placement) {\n        if (__btrc_arc_header_of(owner)->state != __BTRC_AR'
            'C_LIVE\n                || __btrc_arc_header_of(replacement)->state != __'
            'BTRC_ARC_LIVE)\n            return -1;\n    }\n    if (object == replacemen'
            't) {\n        if (replacement && adopt) {\n            __btrc_arc_header* '
            'h = __btrc_arc_header_of(replacement);\n            if (--h->rc == 0) {\n '
            '               __btrc_arc_enqueue_locked(replacement);\n                _'
            '_btrc_arc_drain_deferred(0);\n            }\n        }\n        return 0;\n '
            '   }\n    (void)access(slot_storage, object, replacement, 1);\n    if (rep'
            'lacement && !adopt) {\n        __btrc_arc_header_of(replacement)->rc++;\n '
            '   }\n    if (object) {\n        __btrc_arc_header* h = __btrc_arc_header_'
            'of(object);\n        if (--h->rc == 0) {\n            __btrc_arc_enqueue_l'
            'ocked(object);\n            __btrc_arc_drain_deferred(0);\n        }\n    }'
            '\n    return 0;\n#elif defined(BTRC_SINGLE_THREADED)\n    if (__btrc_arc_sh'
            'utdown) {\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n"'
            ');\n        exit(1);\n    }\n    void* object = access(slot_storage, NULL, '
            'NULL, 0);\n    __btrc_arc_header* owner_header = __btrc_arc_header_of(own'
            'er);\n    __btrc_arc_validate(owner);\n    const __btrc_arc_type* error_ty'
            'pe = owner_header->type;\n    int owner_state = owner_header->state;\n    '
            'int invalid_publication = replacement && owner_state != __BTRC_ARC_LIVE;'
            '\n    if (replacement) {\n        __btrc_arc_validate(replacement);\n      '
            '  if (__btrc_arc_header_of(replacement)->state != __BTRC_ARC_LIVE) {\n   '
            '         invalid_publication = 1;\n            error_type = __btrc_arc_he'
            'ader_of(replacement)->type;\n        }\n    }\n    if (invalid_publication)'
            ' {\n        if (recoverable) return -1;\n        __btrc_arc_raise_unlocked'
            '(\n            error_type, "cannot retain destroying managed object");\n  '
            '      return -1;\n    }\n    if (!replacement && owner_state != __BTRC_ARC'
            '_LIVE\n            && owner_state != __BTRC_ARC_DESTROYING) {\n        __b'
            'trc_arc_raise_unlocked(\n            error_type, "cannot retain destroyin'
            'g managed object");\n        return -1;\n    }\n    const __btrc_arc_type* '
            'suspect_type = NULL;\n    void* suspect_obj = NULL;\n    if (object == rep'
            'lacement) {\n        if (replacement && adopt) {\n            if (!__btrc_'
            'arc_header_of(replacement)->type\n                    || __btrc_arc_heade'
            'r_of(replacement)->type->visit != NULL) {\n                __btrc_arc_rel'
            'ease_locked_obj(replacement, fallback, 0, &suspect_type);\n              '
            '  if (suspect_type) suspect_obj = replacement;\n            } else {\n    '
            '            __btrc_arc_release_leaf_obj(replacement, 0);\n            }\n '
            '       }\n        if (suspect_obj)\n            __btrc_arc_maybe_suspect_p'
            'inned(suspect_obj, suspect_type, 0);\n        if (__btrc_tls.arc_deferred'
            '_head) __btrc_arc_drain_deferred(0);\n        return 0;\n    }\n    if (acc'
            'ess(slot_storage, object, replacement, 1) != object) {\n        fprintf(s'
            'tderr, "btrc: managed edge changed during transaction\\n");\n        exit('
            '1);\n    }\n    if (object) {\n        __btrc_arc_validate(object);\n       '
            ' __btrc_arc_unregister_incoming(object, owner);\n    }\n    if (replacemen'
            't) {\n        __btrc_arc_header* next = __btrc_arc_header_of(replacement)'
            ';\n        int replacement_cyclic = !next->type || next->type->visit != N'
            'ULL;\n        if (adopt) {\n            if (next->edge_rc < 0 || next->edg'
            'e_rc == INT_MAX || next->edge_rc >= next->rc) {\n                fprintf('
            'stderr, "btrc: invalid owned-edge adoption\\n");\n                exit(1);'
            '\n            }\n            if (replacement_cyclic) __btrc_arc_register_i'
            'ncoming(replacement, owner);\n            next->edge_rc++;\n            if'
            ' (next->edge_rc == next->rc && (next->witness_root & 1u)) {\n            '
            '    next->witness_root &= (unsigned char)~1u;\n                __btrc_arc'
            '_bump_epoch();\n            }\n        } else {\n            if (next->rc ='
            '= INT_MAX || next->edge_rc == INT_MAX) {\n                fprintf(stderr,'
            ' "btrc: reference count overflow\\n");\n                exit(1);\n         '
            '   }\n            next->rc++;\n            next->edge_rc++;\n            if'
            ' (replacement_cyclic) __btrc_arc_register_incoming(replacement, owner);\n'
            '        }\n        __btrc_arc_validate(replacement);\n    }\n    if (object'
            ') {\n        if (!__btrc_arc_header_of(object)->type\n                || _'
            '_btrc_arc_header_of(object)->type->visit != NULL) {\n            __btrc_a'
            'rc_release_locked_obj(object, fallback, 1, &suspect_type);\n            i'
            'f (suspect_type) suspect_obj = object;\n        } else {\n            __bt'
            'rc_arc_release_leaf_obj(object, 1);\n        }\n    }\n    if (suspect_obj)'
            '\n        __btrc_arc_maybe_suspect_pinned(suspect_obj, suspect_type, 0);\n'
            '    if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0);\n    '
            'return 0;\n#else\n    __btrc_tls_record* tls = &__btrc_tls;\n    size_t str'
            'ipe = __btrc_arc_stripe_for(tls);\n    __btrc_arc_mutator_enter(stripe);\n'
            '    size_t slot_s = __btrc_arc_slot_stripe((const void*)slot_storage);\n '
            '   __btrc_arc_slot_lock(slot_s);\n    void* object = access(slot_storage,'
            ' NULL, NULL, 0);\n    void* locks[3];\n    int lock_count = 0;\n    int own'
            'er_locked = !__btrc_arc_header_of(owner)->type\n        || __btrc_arc_hea'
            'der_of(owner)->type->visit != NULL;\n    int object_locked = object\n     '
            '   && (!__btrc_arc_header_of(object)->type\n            || __btrc_arc_hea'
            'der_of(object)->type->visit != NULL);\n    int replacement_locked = repla'
            'cement\n        && (!__btrc_arc_header_of(replacement)->type\n            '
            '|| __btrc_arc_header_of(replacement)->type->visit != NULL);\n    __btrc_a'
            'rc_lock_objs(\n        owner_locked ? owner : NULL,\n        object_locked'
            ' ? object : NULL,\n        replacement_locked ? replacement : NULL,\n     '
            '   locks, lock_count);\n    if (owner_locked) __btrc_arc_validate(owner);'
            '\n    else __btrc_arc_validate_unlocked(owner);\n    __btrc_arc_header* ow'
            'ner_header = __btrc_arc_header_of(owner);\n    const __btrc_arc_type* err'
            'or_type = owner_header->type;\n    int owner_state = atomic_load_explicit'
            '(&owner_header->state, memory_order_acquire);\n    int invalid_publicatio'
            'n = replacement && owner_state != __BTRC_ARC_LIVE;\n    if (replacement) '
            '{\n        if (replacement_locked) __btrc_arc_validate(replacement);\n    '
            '    else __btrc_arc_validate_unlocked(replacement);\n        if (atomic_l'
            'oad_explicit(\n                &__btrc_arc_header_of(replacement)->state,'
            ' memory_order_acquire)\n                != __BTRC_ARC_LIVE) {\n           '
            ' invalid_publication = 1;\n            error_type = __btrc_arc_header_of('
            'replacement)->type;\n        }\n    }\n    if (invalid_publication) {\n     '
            '   __btrc_arc_unlock_objs(locks, lock_count);\n        __btrc_arc_slot_un'
            'lock(slot_s);\n        __btrc_arc_mutator_leave(stripe);\n        if (reco'
            'verable) return -1;\n        __btrc_arc_raise_unlocked(\n            error'
            '_type, "cannot retain destroying managed object");\n        return -1;\n  '
            '  }\n    if (!replacement && owner_state != __BTRC_ARC_LIVE\n            &'
            '& owner_state != __BTRC_ARC_DESTROYING) {\n        __btrc_arc_unlock_objs'
            '(locks, lock_count);\n        __btrc_arc_slot_unlock(slot_s);\n        __b'
            'trc_arc_mutator_leave(stripe);\n        __btrc_arc_raise_unlocked(\n      '
            '      error_type, "cannot retain destroying managed object");\n        re'
            'turn -1;\n    }\n    const __btrc_arc_type* suspect_type = NULL;\n    void*'
            ' suspect_obj = NULL;\n    if (object == replacement) {\n        if (replac'
            'ement && adopt) {\n            if (replacement_locked) {\n                '
            '__btrc_arc_release_locked_obj(replacement, fallback, 0, &suspect_type);\n'
            '                if (suspect_type) suspect_obj = replacement;\n           '
            ' } else {\n                __btrc_arc_release_leaf_obj(replacement, 0);\n '
            '           }\n        }\n        __btrc_arc_unlock_objs(locks, lock_count)'
            ';\n        __btrc_arc_slot_unlock(slot_s);\n        if (suspect_obj)\n     '
            '       __btrc_arc_maybe_suspect_pinned(suspect_obj, suspect_type, stripe'
            ');\n        __btrc_arc_mutator_leave(stripe);\n        if (tls->arc_deferr'
            'ed_head) __btrc_arc_drain_deferred(0);\n        return 0;\n    }\n    if (a'
            'ccess(slot_storage, object, replacement, 1) != object) {\n        __btrc_'
            'arc_unlock_objs(locks, lock_count);\n        __btrc_arc_slot_unlock(slot_'
            's);\n        __btrc_arc_mutator_leave(stripe);\n        fprintf(stderr, "b'
            'trc: managed edge changed during transaction\\n");\n        exit(1);\n    }'
            '\n    if (object) {\n        if (object_locked) __btrc_arc_validate(object'
            ');\n        else __btrc_arc_validate_unlocked(object);\n        __btrc_arc'
            '_unregister_incoming(object, owner);\n    }\n    if (replacement) {\n      '
            '  __btrc_arc_header* next = __btrc_arc_header_of(replacement);\n        i'
            'f (adopt) {\n            if (replacement_locked) {\n                int cu'
            'r_erc = atomic_load_explicit(&next->edge_rc, memory_order_relaxed);\n    '
            '            int cur_rc = atomic_load_explicit(&next->rc, memory_order_ac'
            'quire);\n                if (cur_erc == INT_MAX || cur_erc >= cur_rc) {\n '
            '                   fprintf(stderr, "btrc: invalid owned-edge adoption\\n"'
            ');\n                    exit(1);\n                }\n                __btrc'
            '_arc_register_incoming(replacement, owner);\n                atomic_fetch'
            '_add_explicit(&next->edge_rc, 1, memory_order_seq_cst);\n                '
            'if (cur_erc + 1 == cur_rc\n                        && (atomic_load_explic'
            'it(&next->witness_root, memory_order_seq_cst) & 1u)) {\n                 '
            '   atomic_fetch_and_explicit(&next->witness_root, (unsigned char)~1u, me'
            'mory_order_relaxed);\n                    __btrc_arc_bump_epoch();\n      '
            '          }\n            } else {\n                int prev_erc = atomic_f'
            'etch_add_explicit(\n                    &next->edge_rc, 1, memory_order_s'
            'eq_cst);\n                if (prev_erc < 0 || prev_erc == INT_MAX) {\n    '
            '                fprintf(stderr, "btrc: invalid owned-edge adoption\\n");\n'
            '                    exit(1);\n                }\n                if ((atom'
            'ic_load_explicit(&next->witness_root, memory_order_seq_cst) & 1u)\n      '
            '                  && prev_erc + 1 >= atomic_load_explicit(&next->rc, mem'
            'ory_order_acquire)) {\n                    atomic_fetch_and_explicit(&nex'
            't->witness_root, (unsigned char)~1u, memory_order_relaxed);\n            '
            '        __btrc_arc_bump_epoch();\n                }\n            }\n       '
            ' } else {\n            int prev_rc = atomic_fetch_add_explicit(&next->rc,'
            ' 1, memory_order_relaxed);\n            if (prev_rc == INT_MAX) { fprintf'
            '(stderr, "btrc: reference count overflow\\n"); exit(1); }\n            int'
            ' prev_erc = atomic_fetch_add_explicit(&next->edge_rc, 1, memory_order_re'
            'lease);\n            if (prev_erc == INT_MAX) { fprintf(stderr, "btrc: re'
            'ference count overflow\\n"); exit(1); }\n            __btrc_arc_register_i'
            'ncoming(replacement, owner);\n        }\n        if (replacement_locked) _'
            '_btrc_arc_validate(replacement);\n        else __btrc_arc_validate_unlock'
            'ed(replacement);\n    }\n    if (object) {\n        if (object_locked) {\n  '
            '          __btrc_arc_release_locked_obj(object, fallback, 1, &suspect_ty'
            'pe);\n            if (suspect_type) suspect_obj = object;\n        } else '
            '{\n            __btrc_arc_release_leaf_obj(object, 1);\n        }\n    }\n  '
            '  __btrc_arc_unlock_objs(locks, lock_count);\n    __btrc_arc_slot_unlock('
            'slot_s);\n    if (suspect_obj)\n        __btrc_arc_maybe_suspect_pinned(su'
            'spect_obj, suspect_type, stripe);\n    __btrc_arc_mutator_leave(stripe);\n'
            '    if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);\n    return'
            ' 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_release_impl', '__btrc_arc_register_incoming', '__btrc_arc_unregister_incoming', '__btrc_arc_mutation_lock', '__btrc_arc_drain', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_replace_edge',
        c_source=(
            'static inline int __btrc_arc_replace_edge(\n        volatile void* slot_s'
            'torage, __btrc_arc_slot_access_fn access,\n        void* replacement, voi'
            'd* owner,\n        const __btrc_arc_type* fallback, int adopt) {\n    retu'
            'rn __btrc_arc_replace_edge_checked(\n        slot_storage, access, replac'
            'ement, owner, fallback, adopt, 0);\n}'
        ),
        depends_on=('__btrc_arc_replace_edge_checked',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_release_edge',
        c_source=(
            'static inline int __btrc_arc_release_edge(\n        void* object, const _'
            '_btrc_arc_type* type, void* replacement) {\n    (void)replacement;\n    if'
            ' (!object) return 0;\n#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_B'
            'ATCH_FAST_RUNTIME)\n    (void)type;\n    __btrc_arc_header* header = __btr'
            'c_arc_header_of(object);\n    if (--header->rc == 0) {\n        __btrc_arc'
            '_enqueue_locked(object);\n        __btrc_arc_drain_deferred(0);\n    }\n   '
            ' return 0;\n#elif defined(BTRC_SINGLE_THREADED)\n    if (__btrc_arc_shutdo'
            'wn) {\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n '
            '       exit(1);\n    }\n    const __btrc_arc_type* runtime_type = __btrc_a'
            'rc_type_of(object, type);\n    if (!runtime_type || !runtime_type->destro'
            'y) {\n        fprintf(stderr, "btrc: untyped managed release\\n");\n       '
            ' exit(1);\n    }\n    if (!runtime_type->visit) {\n        __btrc_arc_relea'
            'se_leaf_obj(object, 1);\n        if (__btrc_tls.arc_deferred_head) __btrc'
            '_arc_drain_deferred(0);\n        return 0;\n    }\n    const __btrc_arc_typ'
            'e* suspect_type = NULL;\n    __btrc_arc_release_locked_obj(object, type, '
            '1, &suspect_type);\n    if (suspect_type)\n        __btrc_arc_maybe_suspec'
            't_pinned(object, suspect_type, 0);\n    if (__btrc_tls.arc_deferred_head)'
            ' __btrc_arc_drain_deferred(0);\n    return 0;\n#else\n    __btrc_tls_record'
            '* tls = &__btrc_tls;\n    size_t stripe = __btrc_arc_stripe_for(tls);\n   '
            ' __btrc_arc_mutator_enter(stripe);\n    const __btrc_arc_type* runtime_ty'
            'pe = __btrc_arc_type_of(object, type);\n    if (!runtime_type || !runtime'
            '_type->destroy) {\n        fprintf(stderr, "btrc: untyped managed release'
            '\\n");\n        exit(1);\n    }\n    if (!runtime_type->visit) {\n        __b'
            'trc_arc_release_leaf_obj(object, 1);\n        __btrc_arc_mutator_leave(st'
            'ripe);\n        if (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);'
            '\n        return 0;\n    }\n    __btrc_arc_obj_lock(object);\n    const __bt'
            'rc_arc_type* suspect_type = NULL;\n    __btrc_arc_release_locked_obj(obje'
            'ct, type, 1, &suspect_type);\n    __btrc_arc_obj_unlock(object);\n    if ('
            'suspect_type)\n        __btrc_arc_maybe_suspect_pinned(object, suspect_ty'
            'pe, stripe);\n    __btrc_arc_mutator_leave(stripe);\n    if (tls->arc_defe'
            'rred_head) __btrc_arc_drain_deferred(0);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_release_impl', '__btrc_arc_mutation_lock', '__btrc_arc_drain'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_release_acyclic',
        c_source=(
            'static inline int __btrc_arc_release_acyclic(\n        void* object, cons'
            't __btrc_arc_type* type) {\n    if (!object) return 0;\n    __btrc_arc_hea'
            'der* header = __btrc_arc_header_of(object);\n#if defined(BTRC_SINGLE_THRE'
            'ADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    (void)type;\n    (void)__bt'
            'rc_arc_type_of;\n    if (--header->rc == 0) {\n        __btrc_arc_enqueue_'
            'locked(object);\n        __btrc_arc_drain_deferred(0);\n    }\n    return 0'
            ';\n#else\n    const __btrc_arc_type* runtime_type = __btrc_arc_type_of(obj'
            'ect, type);\n    if (!runtime_type || !runtime_type->destroy) {\n        f'
            'printf(stderr, "btrc: untyped managed release\\n");\n        exit(1);\n    '
            '}\n#ifdef BTRC_SINGLE_THREADED\n    if (header->rc > 1 && header->edge_rc '
            '== 0 && header->state == __BTRC_ARC_LIVE) {\n        header->rc--;\n      '
            '  return 0;\n    }\n    if (__btrc_arc_shutdown) {\n        fprintf(stderr,'
            ' "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n    __b'
            'trc_arc_validate(object);\n    if (header->state != __BTRC_ARC_LIVE) {\n  '
            '      fprintf(stderr, "btrc: release of non-live managed object\\n");\n   '
            '     exit(1);\n    }\n    if (header->rc <= 0) {\n        fprintf(stderr, "'
            'btrc: reference count underflow\\n");\n        exit(1);\n    }\n    int new_'
            'rc = --header->rc;\n    if (new_rc == 0) {\n        if (header->witness_ro'
            'ot) {\n            header->witness_root = 0;\n            __btrc_arc_bump_'
            'epoch();\n        }\n        if (header->edge_rc != 0 || header->incoming '
            '!= NULL) {\n            fprintf(stderr, "btrc: terminal object retained a'
            'n incoming edge\\n");\n            exit(1);\n        }\n        if (header->'
            'in_suspects) __btrc_forget_suspect(object);\n        __btrc_arc_enqueue_l'
            'ocked(object);\n    } else if ((header->witness_root & 1u) && new_rc <= h'
            'eader->edge_rc) {\n        header->witness_root &= (unsigned char)~1u;\n  '
            '      __btrc_arc_bump_epoch();\n    }\n    if (__btrc_tls.arc_deferred_hea'
            'd) __btrc_arc_drain_deferred(0);\n    return 0;\n#else\n    if (!runtime_ty'
            'pe->visit) {\n        /* Once the decrement lands another thread may free'
            ' the object, so the\n         * fast path touches nothing after it. It ru'
            'ns only when the release\n         * cannot leave a witness root to clear'
            ': no heap edges and no witness\n         * bit. Anything else takes the l'
            'ocked path below. */\n        int cur = atomic_load_explicit(&header->rc,'
            ' memory_order_relaxed);\n        if (cur > 1\n                && atomic_lo'
            'ad_explicit(&header->edge_rc, memory_order_relaxed) == 0\n               '
            ' && !(atomic_load_explicit(&header->witness_root, memory_order_seq_cst) '
            '& 1u)\n                && atomic_load_explicit(&header->state, memory_ord'
            'er_acquire) == __BTRC_ARC_LIVE\n                && atomic_compare_exchang'
            'e_strong_explicit(\n                    &header->rc, &cur, cur - 1,\n     '
            '               memory_order_seq_cst, memory_order_relaxed)) {\n          '
            '  return 0;\n        }\n    }\n    __btrc_tls_record* tls = &__btrc_tls;\n  '
            '  size_t stripe = __btrc_arc_stripe_for(tls);\n    __btrc_arc_mutator_ent'
            'er(stripe);\n    if (!runtime_type->visit) {\n        __btrc_arc_validate_'
            'unlocked(object);\n        if (atomic_load_explicit(&header->state, memor'
            'y_order_acquire) != __BTRC_ARC_LIVE) {\n            fprintf(stderr, "btrc'
            ': release of non-live managed object\\n");\n            exit(1);\n        }'
            '\n        /* Pinned across the decrement: once it lands another thread ma'
            'y drop the\n         * last reference, and the destroyer waits for pins t'
            'o clear before it frees,\n         * so the witness check after the decre'
            'ment reads live memory. */\n        atomic_fetch_add_explicit(&header->pi'
            'n_lock, 1u, memory_order_acq_rel);\n        int prev_rc = atomic_fetch_su'
            'b_explicit(&header->rc, 1, memory_order_seq_cst);\n        if (prev_rc <='
            ' 0) {\n            fprintf(stderr, "btrc: reference count underflow\\n");\n'
            '            exit(1);\n        }\n        if (prev_rc == 1) {\n            i'
            'f (atomic_load_explicit(&header->witness_root, memory_order_seq_cst)) {\n'
            '                atomic_store_explicit(&header->witness_root, 0, memory_o'
            'rder_relaxed);\n                __btrc_arc_bump_epoch();\n            }\n  '
            '          if (atomic_load_explicit(&header->edge_rc, memory_order_acquir'
            'e) != 0\n                    || header->incoming != NULL) {\n             '
            '   fprintf(stderr, "btrc: terminal object retained an incoming edge\\n");'
            '\n                exit(1);\n            }\n            if (atomic_load_expl'
            'icit(&header->in_suspects, memory_order_acquire)) {\n                __bt'
            'rc_arc_suspect_lock();\n                __btrc_forget_suspect(object);\n  '
            '              __btrc_arc_suspect_unlock();\n            }\n            __b'
            'trc_arc_enqueue_locked(object);\n        } else if ((atomic_load_explicit'
            '(&header->witness_root, memory_order_seq_cst) & 1u)\n                && p'
            'rev_rc - 1 <= atomic_load_explicit(&header->edge_rc, memory_order_acquir'
            'e)) {\n            atomic_fetch_and_explicit(&header->witness_root, (unsi'
            'gned char)~1u, memory_order_relaxed);\n            __btrc_arc_bump_epoch('
            ');\n        }\n        atomic_fetch_sub_explicit(&header->pin_lock, 1u, me'
            'mory_order_release);\n        __btrc_arc_mutator_leave(stripe);\n        i'
            'f (tls->arc_deferred_head) __btrc_arc_drain_deferred(0);\n        return '
            '0;\n    }\n    __btrc_arc_obj_lock(object);\n    __btrc_arc_validate(object'
            ');\n    if (atomic_load_explicit(&header->state, memory_order_acquire) !='
            ' __BTRC_ARC_LIVE) {\n        fprintf(stderr, "btrc: release of non-live m'
            'anaged object\\n");\n        exit(1);\n    }\n    int cur_erc = atomic_load_'
            'explicit(&header->edge_rc, memory_order_relaxed);\n    int prev_rc = atom'
            'ic_fetch_sub_explicit(&header->rc, 1, memory_order_seq_cst);\n    if (pre'
            'v_rc <= 0) {\n        fprintf(stderr, "btrc: reference count underflow\\n"'
            ');\n        exit(1);\n    }\n    if (prev_rc == 1) {\n        if (atomic_loa'
            'd_explicit(&header->witness_root, memory_order_seq_cst)) {\n            a'
            'tomic_store_explicit(&header->witness_root, 0, memory_order_relaxed);\n  '
            '          __btrc_arc_bump_epoch();\n        }\n        if (cur_erc != 0 ||'
            ' header->incoming != NULL) {\n            fprintf(stderr, "btrc: terminal'
            ' object retained an incoming edge\\n");\n            exit(1);\n        }\n  '
            '      if (atomic_load_explicit(&header->in_suspects, memory_order_acquir'
            'e)) {\n            __btrc_arc_suspect_lock();\n            __btrc_forget_s'
            'uspect(object);\n            __btrc_arc_suspect_unlock();\n        }\n     '
            '   __btrc_arc_enqueue_locked(object);\n    } else {\n        if (prev_rc -'
            ' 1 == cur_erc\n                && (atomic_load_explicit(&header->witness_'
            'root, memory_order_seq_cst) & 1u)) {\n            atomic_fetch_and_explic'
            'it(&header->witness_root, (unsigned char)~1u, memory_order_relaxed);\n   '
            '         __btrc_arc_bump_epoch();\n        }\n        __btrc_arc_validate('
            'object);\n    }\n    __btrc_arc_obj_unlock(object);\n    __btrc_arc_mutator'
            '_leave(stripe);\n    if (tls->arc_deferred_head) __btrc_arc_drain_deferre'
            'd(0);\n    return 0;\n#endif\n#endif\n}'
        ),
        depends_on=('__btrc_arc_type_of', '__btrc_arc_validate', '__btrc_forget_suspect', '__btrc_arc_deferred_state', '__btrc_arc_mutation_lock', '__btrc_arc_drain', '__btrc_arc_validate_unlocked'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_invalidate',
        c_source=(
            'static inline int __btrc_arc_invalidate(void* object) {\n    if (!object)'
            ' return 0;\n#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_'
            'RUNTIME)\n    return 0;\n#else\n    size_t stripe = __btrc_arc_my_stripe();'
            '\n    __btrc_arc_mutator_enter(stripe);\n    __btrc_arc_obj_lock(object);\n'
            '    __btrc_arc_validate(object);\n    __btrc_arc_obj_unlock(object);\n    '
            '__btrc_arc_mutator_leave(stripe);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_validate', '__btrc_arc_mutation_lock'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_error_raise',
        c_source=(
            '/* Error-return exceptions (docs/design/error-return-exceptions.md). A t'
            "hrow\n * sets the calling thread's pending flag and its message, both fie"
            'lds of the\n * thread-local record __btrc_tls, and returns; the statement'
            ' after a call that\n * can leave the flag set tests it. This is the only '
            'function that sets the\n * flag. A raise while an error is already pendin'
            'g is dropped: the first error\n * wins. */\n#ifndef __BTRC_COLD_NOINLINE\n#'
            'if defined(__GNUC__) || defined(__clang__)\n#define __BTRC_COLD_NOINLINE '
            '__attribute__((cold, noinline))\n#else\n#define __BTRC_COLD_NOINLINE\n#endi'
            'f\n#endif\nstatic __BTRC_COLD_NOINLINE void __btrc_error_raise(const char*'
            ' message) {\n    if (__btrc_tls.error_pending) return;\n    __btrc_copy_er'
            'ror_message(\n        __btrc_tls.error_msg, sizeof __btrc_tls.error_msg,\n'
            '        message ? message : "Unknown exception");\n    __btrc_tls.error_p'
            'ending = 1;\n}'
        ),
        depends_on=('__btrc_tls_state', '__btrc_copy_error_message'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_error_caught',
        c_source=(
            '/* Handler entry, called after the handler has copied the message out: a'
            '\n * destructor the flush runs may raise and catch on its own, and that\n '
            '* overwrites the message. */\nstatic inline void __btrc_error_caught(void'
            ') {\n    __btrc_tls.error_pending = 0;\n    (void)__btrc_flush_cycles();\n}'
        ),
        depends_on=('__btrc_tls_state', '__btrc_flush_cycles'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_error_unhandled',
        c_source=(
            '#ifndef __BTRC_COLD_NOINLINE\n#if defined(__GNUC__) || defined(__clang__)'
            '\n#define __BTRC_COLD_NOINLINE __attribute__((cold, noinline))\n#else\n#def'
            'ine __BTRC_COLD_NOINLINE\n#endif\n#endif\nstatic __BTRC_COLD_NOINLINE _Nore'
            'turn void __btrc_error_unhandled(void) {\n    char message[sizeof __btrc_'
            'tls.error_msg];\n    memcpy(message, __btrc_tls.error_msg, sizeof message'
            ');\n    __btrc_tls.error_pending = 0;\n    (void)__btrc_flush_cycles();\n  '
            '  fprintf(stderr, "Unhandled exception: %s\\n", message);\n    exit(1);\n}'
        ),
        depends_on=('__btrc_tls_state', '__btrc_flush_cycles'),
        required_headers=('stdio.h', 'stdlib.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_error_guard',
        c_source=(
            '/* The capturing boundary of a thread entry. An error already pending wa'
            'its in\n * automatic storage while the callback runs, so the callback sta'
            'rts with the\n * flag clear; a new error is copied out and cleared; the w'
            'aiting one is then\n * raised again. The callback counts as a frame waiti'
            'ng on a foreign call, so\n * a foreign-entry thunk it reaches leaves its '
            'error here. Returns 1 when the\n * callback failed. */\nstatic inline int '
            '__btrc_error_guard(\n        __btrc_hook_fn hook, void* object,\n        c'
            'har* error, size_t error_capacity) {\n    char ambient[sizeof __btrc_tls.'
            'error_msg];\n    int has_ambient = __btrc_tls.error_pending;\n    ambient['
            "0] = '\\0';\n    if (has_ambient) {\n        memcpy(ambient, __btrc_tls.err"
            'or_msg, sizeof ambient);\n        __btrc_tls.error_pending = 0;\n    }\n   '
            " if (error && error_capacity) error[0] = '\\0';\n    __btrc_tls.foreign_wa"
            'it++;\n    hook(object);\n    __btrc_tls.foreign_wait--;\n    int failed = '
            '__btrc_tls.error_pending;\n    if (failed) {\n        __btrc_copy_error_me'
            'ssage(\n            error, error_capacity, __btrc_tls.error_msg);\n       '
            ' __btrc_tls.error_pending = 0;\n    }\n    if (has_ambient) __btrc_error_r'
            'aise(ambient);\n    return failed;\n}'
        ),
        depends_on=('__btrc_arc_callback_types', '__btrc_error_raise'),
        required_headers=('string.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_arc_hook_guard',
        c_source=(
            '/* The descriptor guard of a destructor hook. An error that leaves the h'
            'ook is\n * fatal where it leaves: nothing propagates into the frame that '
            'released the\n * object. The drain has parked any error that was already '
            'pending, so the\n * hook starts with the flag clear. */\nstatic inline int'
            ' __btrc_arc_hook_guard(\n        __btrc_hook_fn hook, void* object,\n     '
            '   char* error, size_t error_capacity) {\n    (void)error;\n    (void)erro'
            'r_capacity;\n    hook(object);\n    if (__btrc_tls.error_pending) __btrc_e'
            'rror_unhandled();\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_callback_types', '__btrc_error_unhandled', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='errors',
        name='__btrc_error_reraise',
        c_source=(
            '/* Delivers a captured message in the calling thread and returns: `raise'
            '` is\n * __btrc_error_raise for a generated caller, so the statement afte'
            'r the call\n * that reached this tests the flag. */\nstatic inline void __'
            'btrc_error_reraise(\n        __btrc_raise_fn raise, const char* message) '
            '{\n    if (raise) {\n        raise(message);\n        return;\n    }\n    fpr'
            'intf(stderr, "Unhandled exception: %s\\n", message);\n    exit(1);\n}'
        ),
        depends_on=('__btrc_arc_callback_types', '__btrc_error_raise'),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_try_retain',
        c_source=(
            '/* The try forms raise where the plain forms are fatal. Lowering calls o'
            'ne only\n * in the body of a destructor hook or a generated destroy funct'
            'ion, and always\n * places a guard after it. Each returns non-zero when i'
            't raised. */\nstatic inline int __btrc_arc_try_retain(void* object) {\n   '
            ' if (!__btrc_arc_retain_checked(object, 1)) return 0;\n    __btrc_error_r'
            'aise("cannot retain destroying managed object");\n    return 1;\n}'
        ),
        depends_on=('__btrc_arc_retain_checked', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_try_retain_edge',
        c_source=(
            'static inline int __btrc_arc_try_retain_edge(\n        void* object, void'
            '* owner) {\n    if (!__btrc_arc_retain_edge_checked(object, owner, 1)) re'
            'turn 0;\n    __btrc_error_raise("cannot retain destroying managed object"'
            ');\n    return 1;\n}'
        ),
        depends_on=('__btrc_arc_retain_edge_checked', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_try_adopt_edge',
        c_source=(
            'static inline int __btrc_arc_try_adopt_edge(\n        void* object, void*'
            ' owner) {\n    if (!__btrc_arc_adopt_edge_checked(object, owner, 1)) retu'
            'rn 0;\n    __btrc_error_raise("cannot retain destroying managed object");'
            '\n    return 1;\n}'
        ),
        depends_on=('__btrc_arc_adopt_edge_checked', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_try_replace_edge',
        c_source=(
            '/* For a replacement that is not NULL. With NULL the call is a release a'
            'nd\n * lowering uses __btrc_arc_replace_edge. */\nstatic inline int __btrc'
            '_arc_try_replace_edge(\n        volatile void* slot_storage, __btrc_arc_s'
            'lot_access_fn access,\n        void* replacement, void* owner,\n        co'
            'nst __btrc_arc_type* fallback, int adopt) {\n    int status = __btrc_arc_'
            'replace_edge_checked(\n        slot_storage, access, replacement, owner, '
            'fallback, adopt,\n        replacement != NULL);\n    if (status == 0) retu'
            'rn 0;\n    __btrc_error_raise("cannot retain destroying managed object");'
            '\n    return status;\n}'
        ),
        depends_on=('__btrc_arc_replace_edge_checked', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_destroy_slot',
        c_source=(
            'static inline int __btrc_arc_destroy_slot(\n        volatile void* slot_s'
            'torage, __btrc_arc_slot_access_fn access,\n        const __btrc_arc_type*'
            ' fallback) {\n    if (!slot_storage || !access) return 0;\n#if defined(BTR'
            'C_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    (void)fallbac'
            'k;\n    (void)__btrc_arc_type_of;\n    void* object = access(slot_storage,'
            ' NULL, NULL, 0);\n    if (!object) return 0;\n    __btrc_arc_header* heade'
            'r = __btrc_arc_header_of(object);\n    if (header->state != __BTRC_ARC_LI'
            'VE || header->rc != 1) {\n        __btrc_error_raise("cannot delete share'
            'd managed object");\n        return 0;\n    }\n    header->rc = 0;\n    (voi'
            'd)access(slot_storage, object, NULL, 1);\n    __btrc_arc_enqueue_locked(o'
            'bject);\n    __btrc_arc_drain_deferred(0);\n    return 0;\n#else\n    __btrc'
            '_tls_record* tls = &__btrc_tls;\n    size_t stripe = __btrc_arc_stripe_fo'
            'r(tls);\n    __btrc_arc_mutator_enter(stripe);\n    size_t slot_s = __btrc'
            '_arc_slot_stripe((const void*)slot_storage);\n    __btrc_arc_slot_lock(sl'
            'ot_s);\n    void* object = access(slot_storage, NULL, NULL, 0);\n    if (!'
            'object) {\n        __btrc_arc_slot_unlock(slot_s);\n        __btrc_arc_mut'
            'ator_leave(stripe);\n        return 0;\n    }\n    __btrc_arc_obj_lock(obje'
            'ct);\n    __btrc_arc_validate(object);\n    const __btrc_arc_type* type = '
            '__btrc_arc_type_of(object, fallback);\n    if (!type || !type->destroy) {'
            ' fprintf(stderr, "btrc: untyped managed destroy\\n"); exit(1); }\n    __bt'
            'rc_arc_header* header = __btrc_arc_header_of(object);\n    if (__BTRC_AL('
            '&header->state, memory_order_acquire) != __BTRC_ARC_LIVE\n            || '
            '__BTRC_AL(&header->rc, memory_order_acquire) != 1\n            || __BTRC_'
            'AL(&header->edge_rc, memory_order_acquire) != 0\n            || header->i'
            'ncoming != NULL) {\n        __btrc_arc_obj_unlock(object);\n        __btrc'
            '_arc_slot_unlock(slot_s);\n        __btrc_arc_mutator_leave(stripe);\n    '
            '    __btrc_error_raise("cannot delete shared managed object");\n        r'
            'eturn 0;\n    }\n#ifdef BTRC_SINGLE_THREADED\n    header->rc = 0;\n#else\n   '
            ' int expected_rc = 1;\n    if (!atomic_compare_exchange_strong_explicit(\n'
            '            &header->rc, &expected_rc, 0,\n            memory_order_seq_c'
            'st, memory_order_acquire)) {\n        __btrc_arc_obj_unlock(object);\n    '
            '    __btrc_arc_slot_unlock(slot_s);\n        __btrc_arc_mutator_leave(str'
            'ipe);\n        __btrc_error_raise("cannot delete shared managed object");'
            '\n        return 0;\n    }\n#endif\n    if (access(slot_storage, object, NUL'
            'L, 1) != object) {\n        __BTRC_AS(&header->rc, 1, memory_order_releas'
            'e);\n        __btrc_arc_obj_unlock(object);\n        __btrc_arc_slot_unloc'
            'k(slot_s);\n        __btrc_arc_mutator_leave(stripe);\n        fprintf(std'
            'err, "btrc: managed delete slot changed during transaction\\n");\n        '
            'exit(1);\n    }\n    if (__BTRC_AL(&header->witness_root, memory_order_seq'
            '_cst)) {\n        __BTRC_AS(&header->witness_root, 0, memory_order_relaxe'
            'd);\n        __btrc_arc_bump_epoch();\n    }\n    __BTRC_AS(&header->live_w'
            'itness, NULL, memory_order_relaxed);\n    if (__BTRC_AL(&header->in_suspe'
            'cts, memory_order_acquire)) {\n        __btrc_arc_suspect_lock();\n       '
            ' __btrc_forget_suspect(object);\n        __btrc_arc_suspect_unlock();\n   '
            ' }\n    __btrc_arc_enqueue_locked(object);\n    __btrc_arc_obj_unlock(obje'
            'ct);\n    __btrc_arc_slot_unlock(slot_s);\n    __btrc_arc_mutator_leave(st'
            'ripe);\n    __btrc_arc_drain_deferred(0);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_forget_suspect', '__btrc_arc_type_of', '__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state', '__btrc_arc_drain', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_destroy_edge',
        c_source=(
            'static inline int __btrc_arc_destroy_edge(\n        volatile void* slot_s'
            'torage, __btrc_arc_slot_access_fn access, void* owner,\n        const __b'
            'trc_arc_type* fallback) {\n    if (!slot_storage || !access || !owner) re'
            'turn 0;\n#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUN'
            'TIME)\n    (void)fallback;\n    (void)__btrc_arc_type_of;\n    void* object'
            ' = access(slot_storage, NULL, NULL, 0);\n    if (!object) return 0;\n    i'
            'nt owner_state = __btrc_arc_header_of(owner)->state;\n    __btrc_arc_head'
            'er* header = __btrc_arc_header_of(object);\n    if ((owner_state != __BTR'
            'C_ARC_LIVE && owner_state != __BTRC_ARC_DESTROYING)\n            || heade'
            'r->state != __BTRC_ARC_LIVE || header->rc != 1) {\n        __btrc_error_r'
            'aise("cannot delete shared managed object");\n        return 0;\n    }\n   '
            ' (void)access(slot_storage, object, NULL, 1);\n    header->rc = 0;\n    __'
            'btrc_arc_enqueue_locked(object);\n    __btrc_arc_drain_deferred(0);\n    r'
            'eturn 0;\n#else\n    __btrc_tls_record* tls = &__btrc_tls;\n    size_t stri'
            'pe = __btrc_arc_stripe_for(tls);\n    __btrc_arc_mutator_enter(stripe);\n '
            '   size_t slot_s = __btrc_arc_slot_stripe((const void*)slot_storage);\n  '
            '  __btrc_arc_slot_lock(slot_s);\n    void* object = access(slot_storage, '
            'NULL, NULL, 0);\n    if (!object) {\n        __btrc_arc_slot_unlock(slot_s'
            ');\n        __btrc_arc_mutator_leave(stripe);\n        return 0;\n    }\n   '
            ' void* locks[3];\n    int lock_count = 0;\n    __btrc_arc_lock_objs(owner,'
            ' object, NULL, locks, lock_count);\n    __btrc_arc_validate(owner);\n    _'
            '_btrc_arc_validate(object);\n    const __btrc_arc_type* type = __btrc_arc'
            '_type_of(object, fallback);\n    if (!type || !type->destroy) {\n        _'
            '_btrc_arc_unlock_objs(locks, lock_count);\n        __btrc_arc_slot_unlock'
            '(slot_s);\n        __btrc_arc_mutator_leave(stripe);\n        fprintf(stde'
            'rr, "btrc: untyped managed destroy\\n");\n        exit(1);\n    }\n    __btr'
            'c_arc_header* owner_header = __btrc_arc_header_of(owner);\n    __btrc_arc'
            '_header* header = __btrc_arc_header_of(object);\n    int owner_state = __'
            'BTRC_AL(&owner_header->state, memory_order_acquire);\n    int owner_valid'
            ' = owner_state == __BTRC_ARC_LIVE\n        || owner_state == __BTRC_ARC_D'
            'ESTROYING;\n    int incoming_unique = (header->type && header->type->visi'
            't)\n        ? (header->incoming && header->incoming->owner == owner\n     '
            '       && header->incoming->next == NULL)\n        : (header->incoming =='
            ' NULL);\n    int unique = __BTRC_AL(&header->state, memory_order_acquire)'
            ' == __BTRC_ARC_LIVE\n        && __BTRC_AL(&header->rc, memory_order_acqui'
            're) == 1\n        && __BTRC_AL(&header->edge_rc, memory_order_acquire) =='
            ' 1\n        && incoming_unique;\n    if (!owner_valid || !unique) {\n      '
            '  __btrc_arc_unlock_objs(locks, lock_count);\n        __btrc_arc_slot_unl'
            'ock(slot_s);\n        __btrc_arc_mutator_leave(stripe);\n        __btrc_er'
            'ror_raise("cannot delete shared managed object");\n        return 0;\n    '
            '}\n    if (access(slot_storage, object, NULL, 1) != object) {\n        __b'
            'trc_arc_unlock_objs(locks, lock_count);\n        __btrc_arc_slot_unlock(s'
            'lot_s);\n        __btrc_arc_mutator_leave(stripe);\n        fprintf(stderr'
            ', "btrc: managed delete slot changed during transaction\\n");\n        exi'
            't(1);\n    }\n    __btrc_arc_unregister_incoming(object, owner);\n    if (_'
            '_BTRC_AL(&header->witness_root, memory_order_seq_cst)) {\n        __BTRC_'
            'AS(&header->witness_root, 0, memory_order_relaxed);\n        __btrc_arc_b'
            'ump_epoch();\n    }\n    __BTRC_AS(&header->edge_rc, 0, memory_order_relea'
            'se);\n    __BTRC_AS(&header->rc, 0, memory_order_release);\n    __BTRC_AS('
            '&header->live_witness, NULL, memory_order_relaxed);\n    if (__BTRC_AL(&h'
            'eader->in_suspects, memory_order_acquire)) {\n        __btrc_arc_suspect_'
            'lock();\n        __btrc_forget_suspect(object);\n        __btrc_arc_suspec'
            't_unlock();\n    }\n    __btrc_arc_enqueue_locked(object);\n    __btrc_arc_'
            'unlock_objs(locks, lock_count);\n    __btrc_arc_slot_unlock(slot_s);\n    '
            '__btrc_arc_mutator_leave(stripe);\n    __btrc_arc_drain_deferred(0);\n    '
            'return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_forget_suspect', '__btrc_arc_unregister_incoming', '__btrc_arc_type_of', '__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state', '__btrc_arc_drain', '__btrc_error_raise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_abandon_graph',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_arc_abandon_many(\n        void** roots, int root'
            '_count, int free_roots) {\n    if (!roots || root_count <= 0) return;\n   '
            ' for (int i = 0; i < root_count; i++) {\n        void* obj = roots[i];\n  '
            '      if (!obj) continue;\n        __btrc_arc_header* h = __btrc_arc_head'
            'er_of(obj);\n        if (--h->rc == 0) {\n            h->suppress_hook = 1'
            ';\n            __btrc_arc_enqueue_locked(obj);\n        }\n    }\n    if (fr'
            'ee_roots) free(roots);\n    __btrc_arc_drain_deferred(0);\n}\n\nstatic inlin'
            'e void __btrc_arc_abandon_now(void* object) {\n    if (!object) return;\n '
            '   __btrc_arc_header* h = __btrc_arc_header_of(object);\n    if (--h->rc '
            '== 0) {\n        h->suppress_hook = 1;\n        __btrc_arc_enqueue_locked('
            'object);\n        __btrc_arc_drain_deferred(0);\n    }\n}\n#else\nstatic void'
            ' __btrc_abandon_snapshot_edge(\n        volatile void* slot_storage, __bt'
            'rc_arc_slot_access_fn access,\n        const __btrc_arc_type* type, void*'
            ' opaque) {\n    __btrc_cycle_context* context = (__btrc_cycle_context*)op'
            'aque;\n    if (!slot_storage || !access) return;\n    void* object = acces'
            's(slot_storage, NULL, NULL, 0);\n    if (!object) return;\n    if (__btrc_'
            'cycle_find_slot(context, slot_storage) >= 0) return;\n    if (context->sl'
            'ot_cap == 0\n            || context->edge_count >= context->slot_cap / 2)'
            '\n        __btrc_cycle_grow_slots(context);\n    int target = __btrc_cycle'
            '_add_object(context, object, type);\n    if (context->vertices[target].in'
            'ternal == INT_MAX)\n        __btrc_cycle_fail("partial-construction edge '
            'overflow");\n    context->vertices[target].internal++;\n    if (context->e'
            'dge_count < 0 || context->edge_count == INT_MAX)\n        __btrc_cycle_fa'
            'il("cycle edge overflow");\n    __btrc_cycle_reserve_edges(context, conte'
            'xt->edge_count + 1);\n    int edge = context->edge_count++;\n    context->'
            'edges[edge] = (__btrc_cycle_edge){\n        slot_storage, access, context'
            '->source, target,\n        context->vertices[context->source].first_edge}'
            ';\n    context->vertices[context->source].first_edge = edge;\n    size_t s'
            'lot = __btrc_ptr_hash((const void*)slot_storage)\n        & ((size_t)cont'
            'ext->slot_cap - 1);\n    while (context->slot_marks[slot] == context->slo'
            't_epoch)\n        slot = (slot + 1) & ((size_t)context->slot_cap - 1);\n  '
            '  context->slot_marks[slot] = context->slot_epoch;\n    context->slot_key'
            's[slot] = slot_storage;\n    context->slot_values[slot] = edge;\n    if (c'
            'ontext->vertices[target].state == 0) {\n        context->vertices[target]'
            '.state = 3;\n        __btrc_cycle_push_queue(context, target);\n    }\n}\n\ns'
            'tatic void __btrc_abandon_snapshot(\n        __btrc_cycle_context* contex'
            't,\n        void** roots, int root_count) {\n    if (!roots || root_count '
            '<= 0)\n        __btrc_cycle_fail("invalid construction roots");\n    __btr'
            'c_cycle_reserve_queue(context, root_count);\n    for (int i = 0; i < root'
            '_count; i++) {\n        void* root = roots[i];\n        int root_index = _'
            '_btrc_cycle_add_object(\n            context, root, __btrc_arc_header_of('
            'root)->type);\n        __btrc_cycle_vertex* vertex = &context->vertices[r'
            'oot_index];\n        if (vertex->root)\n            __btrc_cycle_fail("dup'
            'licate construction root");\n        vertex->root = 1;\n        if (vertex'
            '->state == 0) {\n            vertex->state = 3;\n            __btrc_cycle_'
            'push_queue(context, root_index);\n        }\n    }\n    int head = 0;\n    w'
            'hile (head < context->queue_count) {\n        int current = context->queu'
            'e[head++];\n        __btrc_cycle_vertex* vertex = &context->vertices[curr'
            'ent];\n        vertex->state = 1;\n        if (!vertex->visit) continue;\n '
            '       context->source = current;\n        vertex->visit(\n            ver'
            'tex->object, __btrc_abandon_snapshot_edge, context);\n    }\n}\n\nstatic voi'
            'd __btrc_abandon_mark_live(\n        __btrc_cycle_context* context) {\n   '
            ' __btrc_cycle_reserve_queue(context, context->vertex_count);\n    int hea'
            'd = 0;\n    int tail = 0;\n    for (int i = 0; i < context->vertex_count; '
            'i++) {\n        __btrc_cycle_vertex* vertex = &context->vertices[i];\n    '
            '    __btrc_arc_header* header =\n            __btrc_arc_header_of(vertex-'
            '>object);\n        int incoming = 0;\n        for (__btrc_arc_incoming* ed'
            'ge = header->incoming;\n                edge; edge = edge->next) {\n      '
            '      if (incoming == INT_MAX)\n                __btrc_cycle_fail("partia'
            'l-construction incoming overflow");\n            incoming++;\n        }\n  '
            '      int root_hold = vertex->root ? 1 : 0;\n        if (root_hold && ver'
            'tex->internal == INT_MAX)\n            __btrc_cycle_fail("partial-constru'
            'ction root count overflow");\n        int owned = vertex->internal + root'
            '_hold;\n        int hdr_state = __BTRC_AL(&header->state, memory_order_ac'
            'quire);\n        int hdr_rc = __BTRC_AL(&header->rc, memory_order_acquire'
            ');\n        int hdr_erc = __BTRC_AL(&header->edge_rc, memory_order_acquir'
            'e);\n        int incoming_ok = (header->type && header->type->visit)\n    '
            '        ? (incoming == hdr_erc)\n            : (incoming == 0);\n        i'
            'f (hdr_state != __BTRC_ARC_LIVE\n                || !incoming_ok\n        '
            '        || hdr_rc < owned\n                || hdr_erc < vertex->internal)'
            '\n            __btrc_cycle_fail("invalid escaping partial construction");'
            '\n        if (vertex->root && hdr_erc != vertex->internal)\n            __'
            'btrc_cycle_fail("invalid escaping partial construction");\n        if (hd'
            'r_rc > owned) {\n            vertex->live = 1;\n            context->queue'
            '[tail++] = i;\n        }\n    }\n    while (head < tail) {\n        int sour'
            'ce = context->queue[head++];\n        for (int edge = context->vertices[s'
            'ource].first_edge;\n                edge >= 0; edge = context->edges[edge'
            '].next) {\n            int target = context->edges[edge].target;\n        '
            '    if (context->vertices[target].live) continue;\n            context->v'
            'ertices[target].live = 1;\n            context->queue[tail++] = target;\n '
            '       }\n    }\n    for (int i = 0; i < context->vertex_count; i++) {\n   '
            '     if (context->vertices[i].root\n                && context->vertices['
            'i].live)\n            __btrc_cycle_fail("invalid escaping partial constru'
            'ction");\n    }\n}\n\nstatic void __btrc_abandon_reclaim(__btrc_cycle_contex'
            't* context) {\n    for (int i = 0; i < context->edge_count; i++) {\n      '
            '  __btrc_cycle_edge* edge = &context->edges[i];\n        if (context->ver'
            'tices[edge->source].live) continue;\n        void* source = context->vert'
            'ices[edge->source].object;\n        void* target = context->vertices[edge'
            '->target].object;\n        if (edge->access(edge->slot_storage,\n         '
            '       target, NULL, 1) != target)\n            __btrc_cycle_fail("manage'
            'd graph changed during construction abandon");\n        __btrc_arc_unregi'
            'ster_incoming(target, source);\n        __btrc_arc_header* header = __btr'
            'c_arc_header_of(target);\n        int cur_rc = __BTRC_AL(&header->rc, mem'
            'ory_order_acquire);\n        int cur_erc = __BTRC_AL(&header->edge_rc, me'
            'mory_order_acquire);\n        if (cur_rc <= 0 || cur_erc <= 0)\n          '
            '  __btrc_cycle_fail("partial-construction edge underflow");\n        __BT'
            'RC_AS(&header->edge_rc, cur_erc - 1, memory_order_release);\n        __BT'
            'RC_AS(&header->rc, cur_rc - 1, memory_order_release);\n    }\n    for (int'
            ' i = 0; i < context->vertex_count; i++) {\n        __btrc_cycle_vertex* v'
            'ertex = &context->vertices[i];\n        if (!vertex->root) continue;\n    '
            '    __btrc_arc_header* root =\n            __btrc_arc_header_of(vertex->o'
            'bject);\n        int cur_rc = __BTRC_AL(&root->rc, memory_order_acquire);'
            '\n        if (cur_rc <= 0)\n            __btrc_cycle_fail("partial-constru'
            'ction root underflow");\n        __BTRC_AS(&root->rc, cur_rc - 1, memory_'
            'order_release);\n    }\n    for (int i = 0; i < context->vertex_count; i++'
            ') {\n        __btrc_cycle_vertex* vertex = &context->vertices[i];\n       '
            ' __btrc_arc_header* header =\n            __btrc_arc_header_of(vertex->ob'
            'ject);\n        if (vertex->live) {\n            __btrc_arc_validate(verte'
            'x->object);\n            continue;\n        }\n        if (__BTRC_AL(&heade'
            'r->rc, memory_order_acquire) != 0\n                || __BTRC_AL(&header->'
            'edge_rc, memory_order_acquire) != 0\n                || header->incoming '
            '!= NULL)\n            __btrc_cycle_fail("partial construction retained a '
            'reference");\n        __btrc_forget_suspect(vertex->object);\n    }\n    fo'
            'r (int i = 0; i < context->vertex_count; i++) {\n        __btrc_cycle_ver'
            'tex* vertex = &context->vertices[i];\n        if (vertex->live) continue;'
            '\n        if (vertex->root)\n            __btrc_arc_header_of(vertex->obje'
            'ct)->suppress_hook = 1;\n        __btrc_arc_enqueue_locked(vertex->object'
            ');\n    }\n}\n\nstatic void __btrc_arc_abandon_many(\n        void** roots, i'
            'nt root_count, int free_roots) {\n    if (!roots || root_count <= 0) retu'
            'rn;\n    __btrc_arc_exclusive_snapshot_begin();\n    __btrc_cycle_context*'
            ' context = &__btrc_cycle_scratch;\n    __btrc_cycle_reset_context(context'
            ');\n    __btrc_abandon_snapshot(context, roots, root_count);\n    __btrc_a'
            'bandon_mark_live(context);\n    __btrc_arc_lock_raw();\n    __btrc_abandon'
            '_reclaim(context);\n    __btrc_arc_unlock_raw();\n    __btrc_arc_exclusive'
            '_snapshot_end();\n    if (free_roots) free(roots);\n    __btrc_arc_drain_d'
            'eferred(0);\n}\n\nstatic void __btrc_arc_abandon_now(void* object) {\n    if'
            ' (!object) return;\n    void* roots[1] = {object};\n    __btrc_arc_abandon'
            '_many(roots, 1, 0);\n}\n#endif'
        ),
        depends_on=('__btrc_arc_graph_primitives', '__btrc_arc_unregister_incoming', '__btrc_forget_suspect', '__btrc_arc_exclusive_snapshot', '__btrc_arc_deferred_state', '__btrc_arc_drain'),
        required_headers=('stdlib.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_abandon_queue_state',
        c_source=(
            '/* __btrc_tls.abandon_queue, __btrc_tls.abandon_count and __btrc_tls.aba'
            'ndon_cap live in the thread-local record __btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state', '__btrc_arc_abandon_callback_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_abandon',
        c_source=(
            'static void __btrc_arc_drain_abandon_queue(void) {\n    if (__btrc_tls.ar'
            'c_topology_depth != 0) return;\n    for (;;) {\n#if !defined(BTRC_SINGLE_T'
            'HREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n        if (__BTRC_AL(&__b'
            'trc_arc_shutdown, memory_order_acquire)) {\n            fprintf(stderr, "'
            'btrc: ARC operation after shutdown\\n");\n            exit(1);\n        }\n#'
            'endif\n        void** batch = __btrc_tls.abandon_queue;\n        int count'
            ' = __btrc_tls.abandon_count;\n        __btrc_tls.abandon_queue = NULL;\n  '
            '      __btrc_tls.abandon_count = 0;\n        __btrc_tls.abandon_cap = 0;\n'
            '        __btrc_tls.abandon_drain_callback = NULL;\n        if (count == 0'
            ') {\n            free(batch);\n            break;\n        }\n        __btrc'
            '_arc_abandon_many(batch, count, 1);\n    }\n}\n\nstatic inline void __btrc_a'
            'rc_abandon(void* object) {\n    if (!object) return;\n    if (__btrc_tls.a'
            'rc_topology_depth == 0) {\n        __btrc_arc_abandon_now(object);\n      '
            '  return;\n    }\n    size_t stripe = __btrc_arc_my_stripe();\n    __btrc_a'
            'rc_mutator_enter(stripe);\n    __btrc_arc_validate_unlocked(object);\n    '
            '__btrc_arc_header* header = __btrc_arc_header_of(object);\n    if (__BTRC'
            '_AL(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {\n        '
            '__btrc_arc_mutator_leave(stripe);\n        fprintf(stderr, "btrc: invalid'
            ' deferred construction abandon\\n");\n        exit(1);\n    }\n    if (__btr'
            'c_tls.abandon_count < 0 || __btrc_tls.abandon_cap < 0\n            || __b'
            'trc_tls.abandon_count > __btrc_tls.abandon_cap) {\n        __btrc_arc_mut'
            'ator_leave(stripe);\n        fprintf(stderr, "btrc: invalid construction '
            'abandon capacity\\n");\n        exit(1);\n    }\n    for (int i = 0; i < __b'
            'trc_tls.abandon_count; i++) {\n        if (__btrc_tls.abandon_queue[i] =='
            ' object) {\n            __btrc_arc_mutator_leave(stripe);\n            fpr'
            'intf(stderr, "btrc: duplicate deferred construction abandon\\n");\n       '
            '     exit(1);\n        }\n    }\n    if (__btrc_tls.abandon_count == INT_MA'
            'X) {\n        __btrc_arc_mutator_leave(stripe);\n        fprintf(stderr, "'
            'btrc: construction abandon queue overflow\\n");\n        exit(1);\n    }\n  '
            '  if (__btrc_tls.abandon_count >= __btrc_tls.abandon_cap) {\n        if ('
            '__btrc_tls.abandon_cap > INT_MAX / 2) {\n            __btrc_arc_mutator_l'
            'eave(stripe);\n            fprintf(stderr, "btrc: construction abandon ca'
            'pacity overflow\\n");\n            exit(1);\n        }\n        int cap = __'
            'btrc_tls.abandon_cap\n            ? __btrc_tls.abandon_cap * 2 : 16;\n    '
            '    if ((size_t)cap > SIZE_MAX / sizeof(void*)) {\n            __btrc_arc'
            '_mutator_leave(stripe);\n            fprintf(stderr, "btrc: construction '
            'abandon size overflow\\n");\n            exit(1);\n        }\n        size_t'
            ' bytes = sizeof(void*) * (size_t)cap;\n        __btrc_tls.abandon_queue ='
            ' (void**)__btrc_safe_realloc(\n            __btrc_tls.abandon_queue, byte'
            's);\n        __btrc_tls.abandon_cap = cap;\n    }\n    __btrc_tls.abandon_q'
            'ueue[__btrc_tls.abandon_count++] = object;\n    __btrc_tls.abandon_drain_'
            'callback =\n        __btrc_arc_drain_abandon_queue;\n#if !defined(BTRC_SIN'
            'GLE_THREADED) || !defined(BTRC_BATCH_FAST_RUNTIME)\n    __BTRC_AS(&__btrc'
            '_arc_topology_flush_pending, 1, memory_order_release);\n#endif\n    __btrc'
            '_arc_mutator_leave(stripe);\n}'
        ),
        depends_on=('__btrc_arc_abandon_graph', '__btrc_arc_abandon_queue_state', '__btrc_safe_realloc', '__btrc_arc_mutation_lock', '__btrc_arc_topology_state', '__btrc_arc_topology_depth_state', '__btrc_arc_validate_unlocked'),
        required_headers=('limits.h', 'stdint.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_collect_cycles',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_collect_cycles(void) {\n    __btrc_arc_drain_defe'
            'rred(0);\n}\n#else\nstatic void __btrc_collect_cycles(void) {\n    __btrc_ar'
            'c_drain_deferred(1);\n}\n#endif'
        ),
        depends_on=('__btrc_arc_drain',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_poll_cycles',
        c_source=(
            'static inline int __btrc_poll_cycles(void) {\n#if defined(BTRC_SINGLE_THR'
            'EADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    return 0;\n#else\n    if (_'
            '_BTRC_AL(&__btrc_arc_shutdown, memory_order_relaxed)) {\n        fprintf('
            'stderr, "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n'
            '    if (__btrc_arc_auto_cycles_due())\n        __btrc_arc_drain_deferred('
            '1);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_drain', '__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_shutdown_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_thread_state_cleanup',
        c_source=(
            '#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\nst'
            'atic inline void __btrc_arc_thread_state_cleanup(void) {\n    __btrc_arc_'
            'drain_pending_abandons();\n    __btrc_arc_drain_deferred(0);\n    free(__b'
            'trc_tls.abandon_queue);\n    __btrc_tls.abandon_queue = NULL;\n    __btrc_'
            'tls.abandon_count = 0;\n    __btrc_tls.abandon_cap = 0;\n    __btrc_tls.ab'
            'andon_drain_callback = NULL;\n}\n#else\nstatic void __btrc_arc_thread_state'
            '_finalize(void) {\n    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_a'
            'cquire)) {\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n'
            '");\n        exit(1);\n    }\n    if (__btrc_tls.arc_topology_depth != 0\n  '
            '          || __btrc_tls.arc_draining\n            || __btrc_tls.arc_defer'
            'red_head\n            || __btrc_tls.arc_deferred_tail\n            || __bt'
            'rc_tls.abandon_queue\n            || __btrc_tls.abandon_count != 0\n      '
            '      || __btrc_tls.abandon_drain_callback) {\n        fprintf(stderr, "b'
            'trc: ARC thread cleanup during active work\\n");\n        exit(1);\n    }\n '
            '   free(__btrc_tls.abandon_queue);\n    __btrc_tls.abandon_queue = NULL;\n'
            '    __btrc_tls.abandon_count = 0;\n    __btrc_tls.abandon_cap = 0;\n    __'
            'btrc_tls.abandon_drain_callback = NULL;\n    while (__btrc_tls.arc_incomi'
            'ng_free) {\n        __btrc_arc_incoming* node = (__btrc_arc_incoming*)__b'
            'trc_tls.arc_incoming_free;\n        __btrc_tls.arc_incoming_free = node->'
            'next;\n        free(node);\n    }\n    __btrc_tls.arc_incoming_free_count ='
            ' 0;\n}\nstatic void __btrc_arc_thread_state_cleanup(void) {\n    __btrc_arc'
            '_drain_pending_abandons();\n    __btrc_arc_drain_deferred(1);\n    __btrc_'
            'arc_thread_state_finalize();\n}\n#endif'
        ),
        depends_on=('__btrc_arc_abandon_queue_state', '__btrc_arc_abandon_queue_drain', '__btrc_arc_drain', '__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_shutdown_state', '__btrc_arc_topology_depth_state', '__btrc_arc_deferred_state', '__btrc_tls_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_cycle_state_cleanup',
        c_source=(
            'static inline void __btrc_cycle_state_cleanup(void) {\n#if defined(BTRC_S'
            'INGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    __btrc_arc_threa'
            'd_state_cleanup();\n#else\n    __btrc_arc_thread_state_cleanup();\n    __bt'
            'rc_flush_cycles();\n    __btrc_arc_lock_raw();\n    if (__BTRC_AL(&__btrc_'
            'arc_shutdown, memory_order_acquire)) {\n        __btrc_arc_unlock_raw();\n'
            '        fprintf(stderr, "btrc: repeated ARC shutdown\\n");\n        exit(1'
            ');\n    }\n    __BTRC_AS(&__btrc_arc_shutdown, 1, memory_order_seq_cst);\n '
            '   __btrc_arc_drain_all_mutators();\n    int active_work = 0;\n#ifndef BTR'
            'C_SINGLE_THREADED\n    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUNT; i+'
            '+) {\n        if (atomic_load_explicit(\n                    &__btrc_arc_s'
            'hared.stripes[i].drains, memory_order_acquire) != 0) {\n            activ'
            'e_work = 1;\n            break;\n        }\n    }\n#endif\n    if (active_wor'
            'k\n            || __BTRC_AL(\n                &__btrc_arc_snapshotting, me'
            'mory_order_acquire) != 0\n            || __BTRC_AL(\n                &__bt'
            'rc_arc_snapshot_pending, memory_order_acquire) != 0\n            || __btr'
            'c_collecting != 0) {\n        fprintf(stderr, "btrc: ARC cleanup during a'
            'ctive work\\n");\n        exit(1);\n    }\n    if (__btrc_arc_any_topology_a'
            'ctive()\n            || __BTRC_AL(&__btrc_arc_topology_active, memory_ord'
            'er_acquire) != 0) {\n        fprintf(stderr, "btrc: ARC cleanup during to'
            'pology mutation\\n");\n        exit(1);\n    }\n    free(__btrc_suspects);\n '
            '   free(__btrc_visit_table);\n    free(__btrc_destroy_table);\n    free(__'
            'btrc_suspect_keys);\n    free(__btrc_suspect_slots);\n    free(__btrc_reve'
            'rse_queue);\n    free(__btrc_reverse_keys);\n    free(__btrc_reverse_marks'
            ');\n    free(__btrc_cycle_scratch.vertices);\n    free(__btrc_cycle_scratc'
            'h.edges);\n    free(__btrc_cycle_scratch.queue);\n    free(__btrc_cycle_sc'
            'ratch.object_keys);\n    free(__btrc_cycle_scratch.object_values);\n    fr'
            'ee(__btrc_cycle_scratch.object_marks);\n    free(__btrc_cycle_scratch.slo'
            't_keys);\n    free(__btrc_cycle_scratch.slot_values);\n    free(__btrc_cyc'
            'le_scratch.slot_marks);\n    memset(&__btrc_cycle_scratch, 0, sizeof(__bt'
            'rc_cycle_scratch));\n    __btrc_suspects = NULL;\n    __btrc_visit_table ='
            ' NULL;\n    __btrc_destroy_table = NULL;\n    __btrc_suspect_keys = NULL;\n'
            '    __btrc_suspect_slots = NULL;\n    __btrc_reverse_queue = NULL;\n    __'
            'btrc_reverse_keys = NULL;\n    __btrc_reverse_marks = NULL;\n    __btrc_su'
            'spect_count = __btrc_suspect_cap = 0;\n    __BTRC_AS(&__btrc_suspect_coun'
            't_atomic, 0, memory_order_release);\n    __BTRC_AS(&__btrc_s_adds, 0, mem'
            'ory_order_release); __BTRC_AS(&__btrc_s_last, 0, memory_order_release); '
            '__BTRC_AS(&__btrc_cycle_collections_atomic, 0, memory_order_release);\n  '
            '  __btrc_suspect_key_cap = 0;\n    __btrc_reverse_queue_cap = __btrc_reve'
            'rse_key_cap = 0;\n    __BTRC_AS(&__btrc_reverse_count, 0, memory_order_re'
            'lease);\n    __btrc_reverse_epoch = 0;\n    if (__btrc_tls.arc_deferred_he'
            'ad || __btrc_tls.arc_deferred_tail\n            || __btrc_tls.arc_drainin'
            'g) {\n        fprintf(stderr, "btrc: ARC cleanup during active drain\\n");'
            '\n        exit(1);\n    }\n    __BTRC_AS(&__btrc_arc_topology_flush_pending'
            ', 0, memory_order_release);\n    __btrc_collecting = 0;\n    __btrc_arc_un'
            'lock_raw();\n#endif\n}'
        ),
        depends_on=('__btrc_flush_cycles', '__btrc_arc_thread_state_cleanup', '__btrc_suspect_capacity', '__btrc_arc_reverse_state', '__btrc_arc_deferred_state', '__btrc_arc_drain', '__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_snapshot_gate_state', '__btrc_arc_shutdown_state', '__btrc_arc_active_drains_state', '__btrc_arc_topology_state', '__btrc_cycle_collector_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_descriptor_close_bound',
        c_source=(
            '#if defined(__APPLE__)\n#include <sys/sysctl.h>\n#endif\nstatic int __btrc_'
            'descriptor_close_bound(void) {\n    struct rlimit limit;\n    if (getrlimi'
            't(RLIMIT_NOFILE, &limit) != 0) return -1;\n    uintmax_t bound = (uintmax'
            '_t)limit.rlim_max;\n#if defined(__APPLE__)\n    if (bound == (uintmax_t)RL'
            'IM_INFINITY\n            || bound > (uintmax_t)1048576) {\n        int sys'
            'tem_bound = 0;\n        size_t size = sizeof(system_bound);\n        if (s'
            'ysctlbyname("kern.maxfilesperproc", &system_bound, &size,\n              '
            '  NULL, (size_t)0) != 0\n                || size != sizeof(system_bound) '
            '|| system_bound < 3)\n            return -1;\n        bound = (uintmax_t)s'
            'ystem_bound;\n    }\n#endif\n    if (bound == (uintmax_t)RLIM_INFINITY\n    '
            '        || bound < (uintmax_t)3\n            || bound > (uintmax_t)104857'
            '6)\n        return -1;\n    return (int)bound;\n}'
        ),
        depends_on=(),
        required_headers=('stdint.h', 'sys/resource.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_close_descriptors_from',
        c_source=(
            '#if defined(__linux__)\n#include <sys/syscall.h>\n#endif\n#if defined(__lin'
            'ux__) && defined(SYS_close_range)\nextern long syscall(long number, ...);'
            '\n#endif\nstatic int __btrc_close_descriptor_range(\n        unsigned int f'
            'irst, unsigned int last, int bound) {\n    if (first > last) return 0;\n#i'
            'f defined(__linux__) && defined(SYS_close_range)\n    if (syscall((long)S'
            'YS_close_range, first, last, 0U) == 0L) return 0;\n#endif\n    if (bound <'
            ' 3) return -1;\n    unsigned int end = last == ~0U || last >= (unsigned i'
            'nt)bound\n        ? (unsigned int)bound : last + 1U;\n    for (unsigned in'
            't descriptor = first; descriptor < end; descriptor++) {\n        int clos'
            'ed = close(descriptor);\n        /* close(2) may already have released th'
            'e descriptor when it\n         * reports EINTR. Retrying can close an unr'
            'elated descriptor that\n         * a signal handler opened in the meantim'
            'e; continuing could leak\n         * that replacement into exec. Fail clo'
            'sed instead. */\n        if (closed != 0 && errno != EBADF) return -1;\n  '
            '  }\n    return 0;\n}\nstatic int __btrc_close_descriptors_from(int bound) '
            '{\n#if defined(__FreeBSD__) || defined(__OpenBSD__) || defined(__NetBSD__'
            ') || defined(__DragonFly__)\n    closefrom(3);\n    return 0;\n#else\n    re'
            'turn __btrc_close_descriptor_range(3U, ~0U, bound);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_close_descriptors_except',
        c_source=(
            'static int __btrc_close_descriptors_except(\n        int bound, int prese'
            'rved) {\n    if (preserved < 3) return -1;\n    if (__btrc_close_descripto'
            'r_range(\n            3U, (unsigned int)preserved - 1U, bound) != 0)\n    '
            '    return -1;\n    return __btrc_close_descriptor_range(\n        (unsign'
            'ed int)preserved + 1U, ~0U, bound);\n}'
        ),
        depends_on=('__btrc_close_descriptors_from',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_close_descriptors_except_many',
        c_source=(
            'static int __btrc_close_descriptors_except_many(\n        int bound, cons'
            't int* preserved, int count) {\n    if (bound < 3 || count < 0 || (count '
            '> 0 && preserved == NULL)) {\n        errno = EINVAL;\n        return -1;\n'
            '    }\n    int previous = 2;\n    for (int index = 0; index < count; index'
            '++) {\n        int descriptor = preserved[index];\n        if (descriptor '
            '< 3 || descriptor >= bound\n                || descriptor <= previous) {\n'
            '            errno = EINVAL;\n            return -1;\n        }\n        pre'
            'vious = descriptor;\n    }\n    unsigned int first = 3U;\n    for (int inde'
            'x = 0; index < count; index++) {\n        int descriptor = preserved[inde'
            'x];\n        if (__btrc_close_descriptor_range(\n                first, (u'
            'nsigned int)descriptor - 1U, bound) != 0)\n            return -1;\n       '
            ' first = (unsigned int)descriptor + 1U;\n    }\n    return __btrc_close_de'
            'scriptor_range(first, ~0U, bound);\n}'
        ),
        depends_on=('__btrc_close_descriptors_from',),
        required_headers=('errno.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_move_descriptor_outside_stdio',
        c_source=(
            'static int __btrc_move_descriptor_outside_stdio(int* descriptor) {\n    i'
            'f (descriptor == NULL || *descriptor < 0) return -1;\n    int original = '
            '*descriptor;\n    if (original > STDERR_FILENO) return 0;\n    int flags ='
            ' fcntl(original, F_GETFD, 0);\n    if (flags < 0\n            || fcntl(ori'
            'ginal, F_SETFD, flags | FD_CLOEXEC) != 0)\n        return -1;\n    int mov'
            'ed = fcntl(original, F_DUPFD_CLOEXEC, 3);\n    if (moved < 0) return -1;\n'
            '    *descriptor = -1;\n    if (close(original) != 0) {\n        int close_'
            'error = errno;\n        /* The original may already name another descript'
            'or. Never retry\n         * or return it to a caller that would close it '
            'again. The known\n         * duplicate is CLOEXEC even if its cleanup is '
            'interrupted. */\n        int current_flags = fcntl(original, F_GETFD, 0);'
            '\n        if (current_flags >= 0)\n            (void)fcntl(original, F_SET'
            'FD, current_flags | FD_CLOEXEC);\n        (void)close(moved);\n        err'
            'no = close_error;\n        return -1;\n    }\n    *descriptor = moved;\n    '
            'return 0;\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'fcntl.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_spawn_cloexec',
        c_source=(
            '#if defined(__APPLE__)\n#include <spawn.h>\n#include <sys/event.h>\n#includ'
            'e <sys/sysctl.h>\nstatic int __btrc_spawn_map_descriptor(\n        posix_s'
            'pawn_file_actions_t* actions, int source, int target,\n        int inheri'
            't_target) {\n    if (source >= 0)\n        return posix_spawn_file_actions'
            '_adddup2(actions, source, target);\n    if (inherit_target)\n        retur'
            'n posix_spawn_file_actions_addinherit_np(actions, target);\n    return 0;'
            '\n}\nstatic int __btrc_spawn_close_source(\n        posix_spawn_file_action'
            's_t* actions, int source,\n        int first, int second) {\n    if (sourc'
            'e <= STDERR_FILENO || source == first || source == second)\n        retur'
            'n 0;\n    return posix_spawn_file_actions_addclose(actions, source);\n}\nst'
            'atic int __btrc_spawn_open_max_bound(void) {\n    struct rlimit limit;\n  '
            '  uintmax_t bound = (uintmax_t)1024;\n    if (getrlimit(RLIMIT_NOFILE, &l'
            'imit) == 0) {\n        bound = (uintmax_t)limit.rlim_max;\n        if (bou'
            'nd == (uintmax_t)RLIM_INFINITY || bound > (uintmax_t)65536) {\n          '
            '  int system_bound = 0;\n            size_t size = sizeof(system_bound);\n'
            '            if (sysctlbyname("kern.maxfilesperproc", &system_bound, &siz'
            'e,\n                    NULL, (size_t)0) == 0\n                    && size'
            ' == sizeof(system_bound) && system_bound >= 3)\n                bound = ('
            'uintmax_t)system_bound;\n            else\n                bound = (uintma'
            'x_t)4096;\n        }\n    }\n    if (bound < (uintmax_t)3) bound = (uintmax'
            '_t)3;\n    if (bound > (uintmax_t)65536) bound = (uintmax_t)65536;\n    re'
            'turn (int)bound;\n}\nstatic void __btrc_spawn_terminate_group(int kq, pid_'
            't child_pid) {\n    if (kill(-child_pid, SIGTERM) != 0 && errno == ESRCH)'
            '\n        (void)kill(child_pid, SIGTERM);\n    struct kevent fired;\n    st'
            'ruct timespec grace;\n    grace.tv_sec = 0;\n    grace.tv_nsec = 200000000'
            'L;\n    int waited = kevent(kq, NULL, 0, &fired, 1, &grace);\n    if (wait'
            'ed <= 0 || fired.ident != (uintptr_t)child_pid) {\n        if (kill(-chil'
            'd_pid, SIGKILL) != 0 && errno == ESRCH)\n            (void)kill(child_pid'
            ', SIGKILL);\n    }\n}\n/* Attaches an independent kqueue EVFILT_PROC(NOTE_E'
            'XIT) parent-death monitor\n * on macOS so `child_pid` (and its process gr'
            'oup) terminates promptly if the\n * spawning parent dies by SIGKILL or cr'
            'ash, without leaking any caller FDs. */\nstatic void __btrc_spawn_attach_'
            'parent_death_watcher(\n        pid_t parent_pid, pid_t child_pid) {\n    i'
            'nt ready_pipe[2];\n    if (pipe(ready_pipe) != 0) return;\n    int f0 = fc'
            'ntl(ready_pipe[0], F_GETFD, 0);\n    int f1 = fcntl(ready_pipe[1], F_GETF'
            'D, 0);\n    if (f0 >= 0) (void)fcntl(ready_pipe[0], F_SETFD, f0 | FD_CLOE'
            'XEC);\n    if (f1 >= 0) (void)fcntl(ready_pipe[1], F_SETFD, f1 | FD_CLOEX'
            'EC);\n    int close_bound = __btrc_spawn_open_max_bound();\n    pid_t mid '
            '= fork();\n    if (mid < (pid_t)0) {\n        (void)close(ready_pipe[0]);\n'
            '        (void)close(ready_pipe[1]);\n        return;\n    }\n    if (mid =='
            ' (pid_t)0) {\n        (void)close(ready_pipe[0]);\n        pid_t watcher ='
            ' fork();\n        if (watcher != (pid_t)0) {\n            (void)close(read'
            'y_pipe[1]);\n            _exit(0);\n        }\n        (void)setsid();\n    '
            '    int devnull = open("/dev/null", O_RDWR);\n        if (devnull >= 0) {'
            '\n            (void)dup2(devnull, STDIN_FILENO);\n            (void)dup2(d'
            'evnull, STDOUT_FILENO);\n            (void)dup2(devnull, STDERR_FILENO);\n'
            '            if (devnull > STDERR_FILENO && devnull != ready_pipe[1])\n   '
            '             (void)close(devnull);\n        }\n        for (int fd = 3; fd'
            ' < close_bound; fd++) {\n            if (fd != ready_pipe[1]) (void)close'
            '(fd);\n        }\n        int kq = kqueue();\n        if (kq < 0) {\n       '
            '     (void)close(ready_pipe[1]);\n            _exit(1);\n        }\n       '
            ' struct kevent watch_child;\n        EV_SET(&watch_child, (uintptr_t)chil'
            'd_pid, EVFILT_PROC,\n            EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL)'
            ';\n        if (kevent(kq, &watch_child, 1, NULL, 0, NULL) < 0) {\n        '
            '    unsigned char ack = 1u;\n            ssize_t written = write(ready_pi'
            'pe[1], &ack, (size_t)1);\n            (void)written;\n            (void)cl'
            'ose(ready_pipe[1]);\n            (void)close(kq);\n            _exit(0);\n '
            '       }\n        struct kevent watch_parent;\n        EV_SET(&watch_paren'
            't, (uintptr_t)parent_pid, EVFILT_PROC,\n            EV_ADD | EV_ONESHOT, '
            'NOTE_EXIT, 0, NULL);\n        if (kevent(kq, &watch_parent, 1, NULL, 0, N'
            'ULL) < 0) {\n            (void)close(ready_pipe[1]);\n            __btrc_s'
            'pawn_terminate_group(kq, child_pid);\n            (void)close(kq);\n      '
            '      _exit(0);\n        }\n        unsigned char ack = 1u;\n        ssize_'
            't written = write(ready_pipe[1], &ack, (size_t)1);\n        (void)written'
            ';\n        (void)close(ready_pipe[1]);\n        for (;;) {\n            str'
            'uct kevent fired;\n            int n = kevent(kq, NULL, 0, &fired, 1, NUL'
            'L);\n            if (n < 0) {\n                if (errno == EINTR) continu'
            'e;\n                break;\n            }\n            if (n == 0) continue'
            ';\n            if (fired.ident == (uintptr_t)child_pid) break;\n          '
            '  if (fired.ident == (uintptr_t)parent_pid) {\n                __btrc_spa'
            'wn_terminate_group(kq, child_pid);\n                break;\n            }\n'
            '        }\n        (void)close(kq);\n        _exit(0);\n    }\n    (void)clo'
            'se(ready_pipe[1]);\n    while (waitpid(mid, NULL, 0) < (pid_t)0 && errno '
            '== EINTR) {}\n    unsigned char ack = 0u;\n    ssize_t got = read(ready_pi'
            'pe[0], &ack, (size_t)1);\n    while (got < (ssize_t)0 && errno == EINTR)\n'
            '        got = read(ready_pipe[0], &ack, (size_t)1);\n    (void)close(read'
            'y_pipe[0]);\n}\n#elif defined(__linux__)\n#include <sys/prctl.h>\n#include <'
            'sys/syscall.h>\n#if defined(SYS_close_range)\nextern long syscall(long num'
            'ber, ...);\n#endif\nstatic int __btrc_linux_spawn_close_except(int bound, '
            'int preserved) {\n    if (preserved < 3) return -1;\n#if defined(SYS_close'
            '_range)\n    if (preserved == 3\n            || syscall((long)SYS_close_ra'
            'nge, 3U, (unsigned int)preserved - 1U, 0U) == 0L) {\n        if (syscall('
            '(long)SYS_close_range, (unsigned int)preserved + 1U, ~0U, 0U) == 0L)\n   '
            '         return 0;\n    }\n#endif\n    if (bound < 3) return -1;\n    for (i'
            'nt fd = 3; fd < bound; fd++) {\n        if (fd == preserved) continue;\n  '
            '      if (close(fd) != 0 && errno != EBADF) return -1;\n    }\n    return '
            '0;\n}\n#endif\nstatic pid_t __btrc_posix_spawn_cloexec(\n        const char*'
            ' executable, char** argv, char** envp,\n        const char* cwd, int stdo'
            'ut_source, int stderr_source,\n        int stdin_source, int combine_stde'
            'rr, int inherit_stdin,\n        int inherit_stdout, int inherit_stderr) {'
            '\n    int combine = (combine_stderr & 1) != 0;\n    int kill_on_parent_dea'
            'th = (combine_stderr & 2) != 0;\n#if defined(__APPLE__) && defined(POSIX_'
            'SPAWN_CLOEXEC_DEFAULT)\n    posix_spawn_file_actions_t actions;\n    posix'
            '_spawnattr_t attributes;\n    int error = posix_spawn_file_actions_init(&'
            'actions);\n    if (error != 0) { errno = error; return (pid_t)-1; }\n    e'
            'rror = posix_spawnattr_init(&attributes);\n    if (error != 0) {\n        '
            '(void)posix_spawn_file_actions_destroy(&actions);\n        errno = error;'
            '\n        return (pid_t)-1;\n    }\n    error = __btrc_spawn_map_descriptor'
            '(\n        &actions, stdout_source, STDOUT_FILENO, inherit_stdout);\n    i'
            'f (error == 0) {\n        if (combine)\n            error = posix_spawn_fi'
            'le_actions_adddup2(\n                &actions, STDOUT_FILENO, STDERR_FILE'
            'NO);\n        else\n            error = __btrc_spawn_map_descriptor(\n     '
            '           &actions, stderr_source, STDERR_FILENO, inherit_stderr);\n    '
            '}\n    if (error == 0)\n        error = __btrc_spawn_map_descriptor(\n     '
            '       &actions, stdin_source, STDIN_FILENO, inherit_stdin);\n    if (err'
            'or == 0)\n        error = __btrc_spawn_close_source(\n            &actions'
            ', stdout_source, -1, -1);\n    if (error == 0)\n        error = __btrc_spa'
            'wn_close_source(\n            &actions, stderr_source, stdout_source, -1)'
            ';\n    if (error == 0)\n        error = __btrc_spawn_close_source(\n       '
            '     &actions, stdin_source, stdout_source, stderr_source);\n    if (erro'
            "r == 0 && cwd != NULL && cwd[0] != '\\0') {\n        /* macOS 26 replaced "
            'the _np spelling with the plain POSIX one and\n         * deprecated the '
            'old name. Picking the spelling the deployment target\n         * actually'
            ' declares leaves both branches warning-free, so no compiler\n         * d'
            'iagnostic has to be silenced to keep -Werror builds green. */\n#if define'
            'd(__MAC_OS_X_VERSION_MIN_REQUIRED) && defined(__MAC_26_0) \\\n        && _'
            '_MAC_OS_X_VERSION_MIN_REQUIRED >= __MAC_26_0\n        error = posix_spawn'
            '_file_actions_addchdir(&actions, cwd);\n#else\n        error = posix_spawn'
            '_file_actions_addchdir_np(&actions, cwd);\n#endif\n    }\n    if (error == '
            '0)\n        error = posix_spawnattr_setpgroup(&attributes, (pid_t)0);\n   '
            ' /* Every signal starts at its default action in the child, including\n  '
            '   * those this process ignores: a parent started as a background job\n  '
            '   * ignores SIGINT and SIGQUIT, and a child that kept that would ignore'
            ' an\n     * interrupt request. */\n    sigset_t defaults;\n    if (error =='
            ' 0 && sigfillset(&defaults) != 0) error = errno;\n    if (error == 0)\n   '
            '     error = posix_spawnattr_setsigdefault(&attributes, &defaults);\n    '
            'if (error == 0)\n        error = posix_spawnattr_setflags(\n            &a'
            'ttributes, (short)(POSIX_SPAWN_CLOEXEC_DEFAULT\n                | POSIX_S'
            'PAWN_SETPGROUP | POSIX_SPAWN_SETSIGDEF));\n    pid_t child = (pid_t)-1;\n '
            '   if (error == 0)\n        error = posix_spawn(\n            &child, exec'
            'utable, &actions, &attributes, argv, envp);\n    (void)posix_spawnattr_de'
            'stroy(&attributes);\n    (void)posix_spawn_file_actions_destroy(&actions)'
            ';\n    if (error != 0) { errno = error; return (pid_t)-1; }\n    if (kill_'
            'on_parent_death && child > (pid_t)0)\n        __btrc_spawn_attach_parent_'
            'death_watcher(getpid(), child);\n    return child;\n#elif defined(__linux_'
            '_)\n    (void)inherit_stdin; (void)inherit_stdout; (void)inherit_stderr;\n'
            '    if (!kill_on_parent_death) return (pid_t)-2;\n    struct rlimit limit'
            ';\n    int close_bound = 1024;\n    if (getrlimit(RLIMIT_NOFILE, &limit) ='
            '= 0\n            && limit.rlim_max != RLIM_INFINITY\n            && limit.'
            'rlim_max >= 3\n            && limit.rlim_max <= 1048576) {\n        close_'
            'bound = (int)limit.rlim_max;\n    }\n    int err_pipe[2];\n    if (pipe(err'
            '_pipe) != 0) return (pid_t)-1;\n    for (int idx = 0; idx < 2; idx++) {\n '
            '       int fl = fcntl(err_pipe[idx], F_GETFD, 0);\n        if (fl < 0 || '
            'fcntl(err_pipe[idx], F_SETFD, fl | FD_CLOEXEC) != 0) {\n            int s'
            'aved = errno;\n            (void)close(err_pipe[0]);\n            (void)cl'
            'ose(err_pipe[1]);\n            errno = saved;\n            return (pid_t)-'
            '1;\n        }\n        if (err_pipe[idx] <= STDERR_FILENO) {\n            i'
            'nt moved = fcntl(err_pipe[idx], F_DUPFD_CLOEXEC, 3);\n            int sav'
            'ed = errno;\n            (void)close(err_pipe[idx]);\n            if (move'
            'd < 0) {\n                if (idx == 0) (void)close(err_pipe[1]);\n       '
            '         else (void)close(err_pipe[0]);\n                errno = saved;\n '
            '               return (pid_t)-1;\n            }\n            err_pipe[idx]'
            ' = moved;\n        }\n    }\n    sigset_t blocked;\n    sigset_t previous_ma'
            'sk;\n    if (sigfillset(&blocked) != 0\n            || pthread_sigmask(SIG'
            '_BLOCK, &blocked, &previous_mask) != 0) {\n        int saved = errno;\n   '
            '     (void)close(err_pipe[0]);\n        (void)close(err_pipe[1]);\n       '
            ' errno = saved;\n        return (pid_t)-1;\n    }\n    pid_t parent_pid = g'
            'etpid();\n    pid_t child = fork();\n    if (child == (pid_t)0) {\n        '
            '(void)close(err_pipe[0]);\n        if (prctl(PR_SET_PDEATHSIG, SIGTERM) !'
            '= 0) {\n            int fail = errno != 0 ? errno : EPERM;\n            ss'
            'ize_t written = write(err_pipe[1], &fail, sizeof(fail));\n            (vo'
            'id)written;\n            _exit(127);\n        }\n        if (getppid() != p'
            'arent_pid) _exit(143);\n        (void)setpgid((pid_t)0, (pid_t)0);\n      '
            '  int ok = 1;\n        if (stdout_source >= 0 && dup2(stdout_source, STDO'
            'UT_FILENO) < 0) ok = 0;\n        if (ok) {\n            if (combine) {\n   '
            '             if (dup2(STDOUT_FILENO, STDERR_FILENO) < 0) ok = 0;\n       '
            '     } else if (stderr_source >= 0 && dup2(stderr_source, STDERR_FILENO)'
            ' < 0) {\n                ok = 0;\n            }\n        }\n        if (ok &'
            '& stdin_source >= 0 && dup2(stdin_source, STDIN_FILENO) < 0) ok = 0;\n   '
            "     if (ok && cwd != NULL && cwd[0] != '\\0' && chdir(cwd) != 0) ok = 0;"
            '\n        if (ok && __btrc_linux_spawn_close_except(close_bound, err_pipe'
            '[1]) != 0) ok = 0;\n        if (ok) {\n            /* Ignored signals are '
            'reset too, as on the posix_spawn path. */\n            for (int sig = 1; '
            'sig < NSIG; sig++) {\n                struct sigaction cur;\n             '
            '   if (sigaction(sig, NULL, &cur) != 0) continue;\n                if (cu'
            'r.sa_handler == SIG_DFL) continue;\n                struct sigaction rst;'
            '\n                memset(&rst, 0, sizeof(rst));\n                rst.sa_ha'
            'ndler = SIG_DFL;\n                if (sigemptyset(&rst.sa_mask) == 0) (vo'
            'id)sigaction(sig, &rst, NULL);\n            }\n            if (sigprocmask'
            '(SIG_SETMASK, &previous_mask, NULL) != 0) ok = 0;\n        }\n        if ('
            'ok) (void)execve(executable, argv, envp);\n        int fail = errno != 0 '
            '? errno : ENOEXEC;\n        ssize_t written = write(err_pipe[1], &fail, s'
            'izeof(fail));\n        (void)written;\n        _exit(127);\n    }\n    int s'
            'aved = errno;\n    (void)close(err_pipe[1]);\n    (void)pthread_sigmask(SI'
            'G_SETMASK, &previous_mask, NULL);\n    if (child < (pid_t)0) {\n        (v'
            'oid)close(err_pipe[0]);\n        errno = saved;\n        return (pid_t)-1;'
            '\n    }\n    int exec_err = 0;\n    ssize_t got = read(err_pipe[0], &exec_e'
            'rr, sizeof(exec_err));\n    while (got < (ssize_t)0 && errno == EINTR)\n  '
            '      got = read(err_pipe[0], &exec_err, sizeof(exec_err));\n    (void)cl'
            'ose(err_pipe[0]);\n    if (got > (ssize_t)0) {\n        int raw = 0;\n     '
            '   while (waitpid(child, &raw, 0) < (pid_t)0 && errno == EINTR) {}\n     '
            '   errno = exec_err != 0 ? exec_err : ENOEXEC;\n        return (pid_t)-1;'
            '\n    }\n    (void)setpgid(child, child);\n    return child;\n#else\n    (voi'
            'd)executable; (void)argv; (void)envp; (void)cwd;\n    (void)stdout_source'
            '; (void)stderr_source; (void)stdin_source;\n    (void)combine; (void)kill'
            '_on_parent_death; (void)inherit_stdin;\n    (void)inherit_stdout; (void)i'
            'nherit_stderr;\n    return (pid_t)-2;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'fcntl.h', 'pthread.h', 'signal.h', 'string.h', 'sys/resource.h', 'sys/types.h', 'sys/wait.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_process_descriptors_supported',
        c_source=(
            'static int __btrc_process_descriptors_supported(void) {\n#if defined(__li'
            'nux__)\n    return 1;\n#else\n    return 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_validate_executable_descriptor',
        c_source=(
            'static int __btrc_validate_executable_descriptor(int descriptor) {\n#if d'
            'efined(__linux__)\n    struct stat status;\n    if (descriptor < 0) { errn'
            'o = EBADF; return -1; }\n    if (fstat(descriptor, &status) != 0) return '
            '-1;\n    if (!S_ISREG(status.st_mode)) { errno = EACCES; return -1; }\n   '
            ' return 0;\n#else\n    (void)descriptor;\n    errno = ENOTSUP;\n    return -'
            '1;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'sys/stat.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_validate_working_directory_descriptor',
        c_source=(
            'static int __btrc_validate_working_directory_descriptor(int descriptor) '
            '{\n#if defined(__linux__)\n    struct stat status;\n    if (descriptor < 0)'
            ' { errno = EBADF; return -1; }\n    if (fstat(descriptor, &status) != 0) '
            'return -1;\n    if (!S_ISDIR(status.st_mode)) { errno = ENOTDIR; return -'
            '1; }\n    return 0;\n#else\n    (void)descriptor;\n    errno = ENOTSUP;\n    '
            'return -1;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'sys/stat.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_enter_working_directory_descriptor',
        c_source=(
            'static int __btrc_enter_working_directory_descriptor(int descriptor) {\n#'
            'if defined(__linux__)\n    return fchdir(descriptor);\n#else\n    (void)des'
            'criptor;\n    errno = ENOTSUP;\n    return -1;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_exec_signal_guard_begin',
        c_source=(
            'static int __btrc_exec_signal_guard_begin(\n        sigset_t* previous_ma'
            'sk) {\n    if (previous_mask == NULL) { errno = EINVAL; return -1; }\n    '
            'sigset_t blocked;\n    if (sigfillset(&blocked) != 0) return -1;\n    int '
            'error = pthread_sigmask(SIG_BLOCK, &blocked, previous_mask);\n    if (err'
            'or != 0) { errno = error; return -1; }\n    return 0;\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'pthread.h', 'signal.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_exec_signal_guard_parent_end',
        c_source=(
            'static int __btrc_exec_signal_guard_parent_end(\n        const sigset_t* '
            'previous_mask) {\n    if (previous_mask == NULL) { errno = EINVAL; return'
            ' -1; }\n    int error = pthread_sigmask(SIG_SETMASK, previous_mask, NULL)'
            ';\n    if (error != 0) { errno = error; return -1; }\n    return 0;\n}'
        ),
        depends_on=('__btrc_exec_signal_guard_begin',),
        required_headers=('errno.h', 'pthread.h', 'signal.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_exec_signal_guard_child_end',
        c_source=(
            'static int __btrc_exec_signal_guard_child_end(\n        const sigset_t* p'
            'revious_mask) {\n    if (previous_mask == NULL) { errno = EINVAL; return '
            '-1; }\n    for (int signal_number = 1; signal_number < NSIG; signal_numbe'
            'r++) {\n        struct sigaction current;\n        if (sigaction(signal_nu'
            'mber, NULL, &current) != 0) {\n            if (errno == EINVAL) continue;'
            '\n            return -1;\n        }\n        /* An ignored signal is reset '
            'as well: exec keeps SIG_IGN, and a\n         * child must not inherit a b'
            "ackground job's ignored SIGINT. */\n        if (current.sa_handler == SIG"
            '_DFL) continue;\n        struct sigaction reset;\n        memset(&reset, 0'
            ', sizeof(reset));\n        reset.sa_handler = SIG_DFL;\n        if (sigemp'
            'tyset(&reset.sa_mask) != 0\n                || sigaction(signal_number, &'
            'reset, NULL) != 0) {\n            if (errno == EINVAL) continue;\n        '
            '    return -1;\n        }\n    }\n    if (sigprocmask(SIG_SETMASK, previous'
            '_mask, NULL) != 0)\n        return -1;\n    return 0;\n}'
        ),
        depends_on=('__btrc_exec_signal_guard_begin',),
        required_headers=('errno.h', 'pthread.h', 'signal.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_exec_executable_descriptor',
        c_source=(
            'static int __btrc_exec_executable_descriptor(\n        int descriptor, ch'
            'ar** argv, char** envp) {\n#if defined(__linux__)\n    return fexecve(desc'
            'riptor, argv, envp);\n#else\n    (void)descriptor; (void)argv; (void)envp;'
            '\n    errno = ENOTSUP;\n    return -1;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_types',
        c_source=(
            'typedef void (*__btrc_thread_result_dispose)(void*, void*);\ntypedef void'
            ' (*__btrc_thread_arg_dispose)(void*);\ntypedef struct {\n    void* (*fn)(v'
            'oid*);\n    void* arg;\n    __btrc_thread_arg_dispose dispose_arg;\n    voi'
            'd* result;\n    void* result_context;\n    __btrc_thread_result_dispose di'
            'spose_result;\n    __btrc_raise_fn raise_result;\n    __btrc_raise_fn rais'
            'e_worker;\n    int has_worker_error;\n    char worker_error[1024];\n    pth'
            'read_t handle;\n} __btrc_thread_t;'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('pthread.h',),
        provided_types=('__btrc_thread_result_dispose', '__btrc_thread_arg_dispose', '__btrc_thread_t'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_spawn',
        c_source=(
            'static void __btrc_thread_entry_thunk(void* raw) {\n    __btrc_thread_t* '
            't = (__btrc_thread_t*)raw;\n    t->result = t->fn(t->arg);\n}\n\nstatic void'
            '* __btrc_thread_wrapper(void* raw) {\n    __btrc_thread_t* t = (__btrc_th'
            'read_t*)raw;\n    /* Only the entry can raise: the argument disposer and '
            "the thread's\n     * ARC cleanup are releases. The depth stays at 1 for t"
            "he thread's\n     * life, so __btrc_native_thread_invoke refuses a call f"
            'rom a thread\n     * btrc owns. */\n    __btrc_tls.native_entry_depth = 1;'
            '\n    if (__btrc_error_guard(\n            __btrc_thread_entry_thunk, t,\n '
            '           t->worker_error, sizeof t->worker_error))\n        t->has_work'
            'er_error = 1;\n    if (t->dispose_arg) t->dispose_arg(t->arg);\n    t->arg'
            ' = NULL;\n    t->dispose_arg = NULL;\n    __btrc_arc_thread_state_cleanup('
            ');\n    return NULL;\n}\n\nstatic __btrc_thread_t* __btrc_thread_spawn(\n    '
            '    void* (*fn)(void*), void* arg,\n        __btrc_thread_arg_dispose dis'
            'pose_arg,\n        const void* result_context, size_t context_size,\n     '
            '   __btrc_thread_result_dispose dispose_result,\n        __btrc_raise_fn '
            'raise_result) {\n    if (!fn) { fprintf(stderr, "btrc: cannot spawn a nul'
            'l thread function\\n"); exit(1); }\n    if (dispose_arg && !arg) { fprintf'
            '(stderr, "btrc: cannot dispose a null thread argument\\n"); exit(1); }\n  '
            '  if ((!result_context) != (context_size == 0) || (result_context && !di'
            'spose_result)) { fprintf(stderr, "btrc: invalid thread result disposal c'
            'ontext\\n"); exit(1); }\n    if (raise_result && !dispose_result) { fprint'
            'f(stderr, "btrc: invalid thread result raise callback\\n"); exit(1); }\n  '
            '  __btrc_thread_t* t = (__btrc_thread_t*)__btrc_safe_realloc(\n        NU'
            'LL, sizeof(__btrc_thread_t));\n    t->fn = fn;\n    t->arg = arg;\n    t->d'
            'ispose_arg = dispose_arg;\n    t->result = NULL;\n    t->result_context = '
            'NULL;\n    if (context_size != 0) {\n        t->result_context = __btrc_sa'
            'fe_realloc(NULL, context_size);\n        memcpy(t->result_context, result'
            '_context, context_size);\n    }\n    t->dispose_result = dispose_result;\n '
            '   t->raise_result = raise_result;\n    t->raise_worker = __btrc_error_ra'
            "ise;\n    t->has_worker_error = 0;\n    t->worker_error[0] = '\\0';\n    int"
            ' err = pthread_create(&t->handle, NULL, __btrc_thread_wrapper, t);\n    i'
            'f (err != 0) { fprintf(stderr, "btrc: pthread_create failed (%d)\\n", err'
            '); free(t->result_context); free(t); exit(1); }\n    return t;\n}'
        ),
        depends_on=('__btrc_thread_types', '__btrc_safe_realloc', '__btrc_arc_thread_state_cleanup', '__btrc_error_guard', '__btrc_error_raise'),
        required_headers=('pthread.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_finish',
        c_source=(
            'static void __btrc_thread_finish(__btrc_thread_t* t) {\n    int err = pth'
            'read_join(t->handle, NULL);\n    if (err != 0) { fprintf(stderr, "btrc: p'
            'thread_join failed (%d)\\n", err); exit(1); }\n}'
        ),
        depends_on=('__btrc_thread_spawn',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_destroy_handle',
        c_source=(
            'static void __btrc_thread_destroy_handle(__btrc_thread_t* t) {\n    free('
            't->result_context);\n    free(t);\n}'
        ),
        depends_on=('__btrc_thread_spawn',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_box_dispose',
        c_source=(
            'static inline void __btrc_thread_box_dispose(\n        void* result, void'
            '* context) {\n    (void)context;\n    free(result);\n}'
        ),
        depends_on=('__btrc_thread_spawn',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_arc_dispose',
        c_source=(
            'static inline void __btrc_thread_arc_dispose(\n        void* result, void'
            '* context) {\n    __btrc_arc_release(\n        result, (const __btrc_arc_t'
            'ype*)context);\n    __btrc_flush_cycles();\n}'
        ),
        depends_on=('__btrc_thread_spawn', '__btrc_arc_release', '__btrc_flush_cycles'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_string_dispose',
        c_source=(
            'static inline void __btrc_thread_string_dispose(\n        void* result, v'
            'oid* context) {\n    (void)context;\n    __btrc_string_release((const char'
            '*)result);\n}'
        ),
        depends_on=('__btrc_thread_spawn', '__btrc_string_release'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_join',
        c_source=(
            'static void* __btrc_thread_join(__btrc_thread_t* t) {\n    if (!t) { fpri'
            'ntf(stderr, "btrc: cannot join a consumed thread handle\\n"); exit(1); }\n'
            '    __btrc_thread_finish(t);\n    if (t->has_worker_error) {\n        char'
            ' worker_error[1024];\n\n        memcpy(worker_error, t->worker_error, size'
            'of worker_error);\n        __btrc_raise_fn raise = t->raise_worker;\n     '
            "   /* The worker's error is raised in the joining thread and the join\n  "
            '       * returns no result; the statement after the call tests the flag.'
            '\n         * Disposing the result is a release and cannot raise. */\n     '
            '   if (t->dispose_result)\n            t->dispose_result(t->result, t->re'
            'sult_context);\n        __btrc_thread_destroy_handle(t);\n        __btrc_e'
            'rror_reraise(raise, worker_error);\n        return NULL;\n    }\n    void* '
            'result = t->result;\n    __btrc_thread_destroy_handle(t);\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_thread_finish', '__btrc_thread_destroy_handle', '__btrc_error_reraise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_thread_free',
        c_source=(
            'static void __btrc_thread_free(void* raw) {\n    __btrc_thread_t* t = (__'
            'btrc_thread_t*)raw;\n    if (!t) return;\n    __btrc_thread_finish(t);\n   '
            " char error[1024];\n    error[0] = '\\0';\n\n    int has_error = t->has_work"
            'er_error;\n    __btrc_raise_fn raise = t->raise_worker;\n    if (has_error'
            ')\n        memcpy(error, t->worker_error, sizeof error);\n    if (t->dispo'
            'se_result)\n        t->dispose_result(t->result, t->result_context);\n    '
            '__btrc_thread_destroy_handle(t);\n    if (has_error) __btrc_error_reraise'
            '(raise, error);\n}'
        ),
        depends_on=('__btrc_thread_finish', '__btrc_thread_destroy_handle', '__btrc_error_reraise'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_val_types',
        c_source=(
            'typedef void* (*__btrc_mutex_value_access)(const void*);\ntypedef void (*'
            '__btrc_mutex_value_callback)(\n    const void*, __btrc_mutex_value_access'
            ', void*, void*);\ntypedef void (*__btrc_mutex_finalize_callback)(void*);\n'
            'typedef struct {\n    __btrc_arc_header arc;\n    pthread_mutex_t lock;\n  '
            '  void* value;\n    size_t size;\n    __btrc_mutex_value_access access;\n  '
            '  __btrc_arc_slot_access_fn slot_access;\n    void* context;\n    __btrc_m'
            'utex_value_callback retain;\n    __btrc_mutex_value_callback release;\n   '
            ' __btrc_mutex_finalize_callback finalize;\n    __btrc_raise_fn raise;\n} _'
            '_btrc_mutex_val_t;'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('pthread.h',),
        provided_types=('__btrc_mutex_value_access', '__btrc_mutex_value_callback', '__btrc_mutex_finalize_callback', '__btrc_mutex_val_t'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_arc_type',
        c_source=(
            'static void __btrc_mutex_arc_visit(\n        void* object, __btrc_field_v'
            'isit_fn fn, void* context) {\n    __btrc_mutex_val_t* m = (__btrc_mutex_v'
            'al_t*)object;\n    if (!m || !fn) return;\n    int err = pthread_mutex_loc'
            'k(&m->lock);\n    if (err != 0) {\n        fprintf(stderr, "btrc: mutex lo'
            'ck failed (%d)\\n", err);\n        exit(1);\n    }\n    if (m->value && m->s'
            'lot_access)\n        fn((volatile void*)m->value, m->slot_access,\n       '
            '     (const __btrc_arc_type*)m->context, context);\n    err = pthread_mut'
            'ex_unlock(&m->lock);\n    if (err != 0) {\n        fprintf(stderr, "btrc: '
            'mutex unlock failed (%d)\\n", err);\n        exit(1);\n    }\n}\nstatic void '
            '__btrc_mutex_arc_destroy(void* object) {\n    __btrc_mutex_val_t* m = (__'
            'btrc_mutex_val_t*)object;\n    if (!m) return;\n    void* topology = m->sl'
            'ot_access\n        ? __btrc_arc_topology_begin() : NULL;\n    int err = pt'
            'hread_mutex_lock(&m->lock);\n    if (err != 0) {\n        fprintf(stderr, '
            '"btrc: mutex lock failed (%d)\\n", err);\n        exit(1);\n    }\n    void*'
            ' old = m->value;\n    m->value = NULL;\n    err = pthread_mutex_unlock(&m-'
            '>lock);\n    if (err != 0) {\n        fprintf(stderr, "btrc: mutex unlock '
            'failed (%d)\\n", err);\n        exit(1);\n    }\n    err = pthread_mutex_des'
            'troy(&m->lock);\n    if (err != 0) {\n        fprintf(stderr, "btrc: mutex'
            ' destroy failed (%d)\\n", err);\n        exit(1);\n    }\n    if (m->release'
            ' && old)\n        m->release(old, m->access, m->context, m);\n    if (topo'
            'logy)\n        (void)__btrc_arc_topology_leave(topology);\n    free(old);\n'
            '    free(m->context);\n    free(m);\n}\nstatic const __btrc_arc_type __btrc'
            '_mutex_arc_descriptor = {\n    __btrc_mutex_arc_visit,\n    __btrc_mutex_a'
            'rc_destroy,\n    NULL, NULL, NULL, NULL, 0\n};'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_arc_topology_begin', '__btrc_arc_topology_leave'),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=('__btrc_mutex_arc_descriptor',),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_val_create',
        c_source=(
            'static __btrc_mutex_val_t* __btrc_mutex_val_create(\n        void* initia'
            'l, size_t size,\n        __btrc_mutex_value_access access,\n        __btrc'
            '_arc_slot_access_fn slot_access,\n        const void* context, size_t con'
            'text_size,\n        __btrc_mutex_value_callback retain,\n        __btrc_mu'
            'tex_value_callback release,\n        __btrc_mutex_finalize_callback final'
            'ize,\n        __btrc_raise_fn raise) {\n    if (!initial || size == 0) {\n '
            '       fprintf(stderr, "btrc: Mutex requires an initial value\\n");\n     '
            '   exit(1);\n    }\n    if ((!retain) != (!release) || (!access) != (!reta'
            'in)\n            || (slot_access && !retain) || (finalize && !release)\n  '
            '          || (raise && !release)\n            || ((!context) != (context_'
            'size == 0))) {\n        fprintf(stderr, "btrc: invalid Mutex ownership me'
            'tadata\\n");\n        free(initial);\n        exit(1);\n    }\n    __btrc_mut'
            'ex_val_t* m = (__btrc_mutex_val_t*)__btrc_safe_realloc(\n        NULL, si'
            'zeof(__btrc_mutex_val_t));\n    memset(m, 0, sizeof(*m));\n    int err = p'
            'thread_mutex_init(&m->lock, NULL);\n    if (err != 0) {\n        fprintf(s'
            'tderr, "btrc: mutex init failed (%d)\\n", err);\n        free(initial);\n  '
            '      free(m);\n        exit(1);\n    }\n    m->value = initial;\n    m->siz'
            'e = size;\n    m->access = access;\n    m->slot_access = slot_access;\n    '
            'if (context_size != 0) {\n        m->context = __btrc_safe_realloc(NULL, '
            'context_size);\n        memcpy(m->context, context, context_size);\n    }\n'
            '    m->retain = retain;\n    m->release = release;\n    m->finalize = fina'
            'lize;\n    m->raise = raise;\n    m->arc.rc = 1;\n    m->arc.edge_rc = 0;\n '
            '   m->arc.type = &__btrc_mutex_arc_descriptor;\n    m->arc.state = __BTRC'
            '_ARC_LIVE;\n    /* Under error returns the value callbacks are a plain re'
            'tain, which\n     * does not return when it fails, and a release, which c'
            'annot raise.\n     * No Mutex helper raises. */\n    if (m->retain)\n      '
            '  m->retain(m->value, m->access, m->context, m);\n    return m;\n\n}'
        ),
        depends_on=('__btrc_mutex_arc_type', '__btrc_safe_realloc'),
        required_headers=('string.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_arc_retain',
        c_source=(
            'static void __btrc_mutex_arc_retain(\n        const void* storage, __btrc'
            '_mutex_value_access access,\n        void* context, void* owner) {\n    (v'
            'oid)context;\n    if (owner)\n        (void)__btrc_arc_retain_edge(access('
            'storage), owner);\n    else\n        (void)__btrc_arc_retain(access(storag'
            'e));\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_arc_retain', '__btrc_arc_retain_edge'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_arc_release',
        c_source=(
            'static void __btrc_mutex_arc_release(\n        const void* storage, __btr'
            'c_mutex_value_access access,\n        void* context, void* owner) {\n    v'
            'oid* object = access(storage);\n    if (owner) {\n        (void)__btrc_arc'
            '_unlink_edge(object, owner);\n        (void)__btrc_arc_release_edge(\n    '
            '        object, (const __btrc_arc_type*)context, NULL);\n    } else {\n   '
            '     (void)__btrc_arc_release(\n            object, (const __btrc_arc_typ'
            'e*)context);\n    }\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_arc_release', '__btrc_arc_release_edge', '__btrc_arc_unlink_edge'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_arc_finalize',
        c_source=(
            'static void __btrc_mutex_arc_finalize(void* context) {\n    (void)context'
            ';\n    (void)__btrc_flush_cycles();\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_flush_cycles'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_string_retain',
        c_source=(
            'static void __btrc_mutex_string_retain(\n        const void* storage, __b'
            'trc_mutex_value_access access,\n        void* context, void* owner) {\n   '
            ' (void)context;\n    (void)owner;\n    (void)__btrc_string_retain((const c'
            'har*)access(storage));\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_string_retain'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_string_release',
        c_source=(
            'static void __btrc_mutex_string_release(\n        const void* storage, __'
            'btrc_mutex_value_access access,\n        void* context, void* owner) {\n  '
            '  (void)context;\n    (void)owner;\n    __btrc_string_release((const char*'
            ')access(storage));\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_string_release'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_val_get',
        c_source=(
            'static void* __btrc_mutex_val_get(__btrc_mutex_val_t* m) {\n    if (!m) {'
            '\n        fprintf(stderr, "btrc: cannot get a null Mutex\\n");\n        exi'
            't(1);\n    }\n    void* copy = __btrc_safe_realloc(NULL, m->size);\n    voi'
            'd* topology = m->slot_access\n        ? __btrc_arc_topology_begin() : NUL'
            'L;\n    int err = pthread_mutex_lock(&m->lock);\n    if (err != 0) {\n     '
            '   fprintf(stderr, "btrc: mutex lock failed (%d)\\n", err);\n        free('
            'copy);\n        exit(1);\n    }\n    memcpy(copy, m->value, m->size);\n    i'
            'f (m->retain)\n        m->retain(copy, m->access, m->context, NULL);\n    '
            'err = pthread_mutex_unlock(&m->lock);\n    if (err != 0) {\n        fprint'
            'f(stderr, "btrc: mutex unlock failed (%d)\\n", err);\n        free(copy);\n'
            '        exit(1);\n    }\n    if (topology && __btrc_arc_topology_leave(top'
            'ology) && m->finalize)\n        m->finalize(m->context);\n    return copy;'
            '\n\n}'
        ),
        depends_on=('__btrc_arc_topology_begin', '__btrc_arc_topology_leave', '__btrc_safe_realloc', '__btrc_mutex_val_types'),
        required_headers=('string.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_val_set',
        c_source=(
            'static void __btrc_mutex_val_set(\n        __btrc_mutex_val_t* m, void* v'
            'al) {\n    if (!m || !val) {\n        fprintf(stderr, "btrc: cannot set a '
            'null Mutex\\n");\n        free(val);\n        exit(1);\n    }\n    void* topo'
            'logy = m->slot_access\n        ? __btrc_arc_topology_begin() : NULL;\n    '
            'int err = pthread_mutex_lock(&m->lock);\n    if (err != 0) {\n        fpri'
            'ntf(stderr, "btrc: mutex lock failed (%d)\\n", err);\n        free(val);\n '
            '       exit(1);\n    }\n    if (m->retain)\n        m->retain(val, m->acces'
            's, m->context, m);\n    void* previous = m->value;\n    m->value = val;\n  '
            '  err = pthread_mutex_unlock(&m->lock);\n    if (err != 0) {\n        fpri'
            'ntf(stderr, "btrc: mutex unlock failed (%d)\\n", err);\n        exit(1);\n '
            '   }\n    if (m->release)\n        m->release(previous, m->access, m->cont'
            'ext, m);\n    if (topology && __btrc_arc_topology_leave(topology) && m->f'
            'inalize)\n        m->finalize(m->context);\n    free(previous);\n    return'
            ';\n\n}'
        ),
        depends_on=('__btrc_arc_topology_begin', '__btrc_arc_topology_leave', '__btrc_mutex_val_types'),
        required_headers=('string.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_controlling_terminal_descriptor',
        c_source=(
            'static int __btrc_controlling_terminal_descriptor(void) {\n    int candid'
            'ates[3];\n    candidates[0] = STDIN_FILENO;\n    candidates[1] = STDOUT_FI'
            'LENO;\n    candidates[2] = STDERR_FILENO;\n    for (size_t i = (size_t)0; '
            'i < sizeof(candidates) / sizeof(candidates[0]); i++) {\n        if (tcget'
            'pgrp(candidates[i]) >= (pid_t)0)\n            return candidates[i];\n    }'
            '\n    errno = ENOTTY;\n    return -1;\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'stddef.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_terminal_foreground_group',
        c_source=(
            'static pid_t __btrc_terminal_foreground_group(int descriptor) {\n    if ('
            'descriptor < 0) { errno = EBADF; return (pid_t)-1; }\n    return tcgetpgr'
            'p(descriptor);\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_terminal_adopt_foreground',
        c_source=(
            '/* tcsetpgrp from a background process group raises SIGTTOU at the calle'
            'r, so\n * the disposition is suppressed across the handoff and restored a'
            'fterwards.\n * Only async-signal-safe calls are used: the child branch ru'
            'ns this after fork\n * and before execve. */\nstatic int __btrc_terminal_a'
            'dopt_foreground(int descriptor, pid_t group) {\n    struct sigaction igno'
            'red;\n    struct sigaction previous;\n    int result;\n    int saved;\n    i'
            'f (descriptor < 0 || group <= (pid_t)0) { errno = EINVAL; return -1; }\n '
            '   memset(&ignored, 0, sizeof(ignored));\n    ignored.sa_handler = SIG_IG'
            'N;\n    if (sigemptyset(&ignored.sa_mask) != 0) return -1;\n    if (sigact'
            'ion(SIGTTOU, &ignored, &previous) != 0) return -1;\n    result = tcsetpgr'
            'p(descriptor, group);\n    saved = errno;\n    if (sigaction(SIGTTOU, &pre'
            'vious, NULL) != 0) return -1;\n    errno = saved;\n    return result;\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'signal.h', 'string.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='runtime',
        name='__btrc_target_platform',
        c_source=(
            'static inline int __btrc_target_platform(void) {\n#if defined(BTRC_TARGET'
            '_PLATFORM_OVERRIDE)\n    return BTRC_TARGET_PLATFORM_OVERRIDE;\n#elif defi'
            'ned(__APPLE__) && defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__'
            ')\n    return 4;\n#elif defined(__APPLE__)\n    return 1;\n#elif defined(__A'
            'NDROID__)\n    return 5;\n#elif defined(__linux__)\n    return 2;\n#elif def'
            'ined(_WIN32)\n    return 3;\n#else\n    return 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_native_thread_invoke',
        c_source=(
            'typedef struct {\n    int (*action)(void*);\n    void* context;\n    int va'
            'lue;\n} __btrc_native_thread_call;\n\nstatic void __btrc_native_thread_call'
            '_thunk(void* raw) {\n    __btrc_native_thread_call* call = (__btrc_native'
            '_thread_call*)raw;\n    call->value = call->action(call->context);\n}\n\n/* '
            'A call-only entry on a foreign thread, never inside an active BTRC frame'
            ".\n * The callback's managed scopes unwind before its thread-local state "
            'is freed.\n * Neither a callback exception nor a cleanup exception crosse'
            's the C boundary. */\nstatic int __btrc_native_thread_invoke(\n        int'
            ' (*action)(void*), void* context, int* result) {\n    /* Refuses a nested'
            ' entry and an entry from a thread btrc owns: this\n     * call frees the '
            "thread's managed state when it finishes. The\n     * action's message is "
            'discarded. */\n    if (!action || !result || __btrc_tls.native_entry_dept'
            'h != 0\n            || __btrc_tls.error_pending) return 1;\n    *result = '
            '0;\n    __btrc_native_thread_call entry = {action, context, 0};\n    __btr'
            'c_tls.native_entry_depth++;\n    int entry_failed = __btrc_error_guard(\n '
            '       __btrc_native_thread_call_thunk, &entry, NULL, 0);\n    __btrc_arc'
            '_thread_state_cleanup();\n    __btrc_tls.native_entry_depth--;\n    if (en'
            'try_failed) return 1;\n    *result = entry.value;\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_thread_state_cleanup', '__btrc_error_guard'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_interface_try_methods',
        c_source=(
            'static inline const void* __btrc_interface_try_methods(void* object, con'
            'st char* name) {\n    const __btrc_arc_type* type = __btrc_arc_type_of(ob'
            'ject, NULL);\n    size_t first = 0;\n    size_t last = type ? type->interf'
            'ace_count : 0;\n    while (first < last) {\n        size_t middle = first '
            '+ (last - first) / 2;\n        int order = strcmp(type->interfaces[middle'
            '].name, name);\n        if (order == 0) return type->interfaces[middle].m'
            'ethods;\n        if (order < 0) first = middle + 1;\n        else last = m'
            'iddle;\n    }\n    return NULL;\n}'
        ),
        depends_on=('__btrc_arc_type_of',),
        required_headers=('string.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_interface_methods',
        c_source=(
            'static inline const void* __btrc_interface_methods(void* object, const c'
            'har* name) {\n    const void* methods = __btrc_interface_try_methods(obje'
            'ct, name);\n    if (methods) return methods;\n    fprintf(stderr, "btrc: i'
            'nvalid interface receiver for %s\\n", name);\n    abort();\n}'
        ),
        depends_on=('__btrc_interface_try_methods',),
        required_headers=('string.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='runtime',
        name='__btrc_target_architecture',
        c_source=(
            'static inline int __btrc_target_architecture(void) {\n#if defined(BTRC_TA'
            'RGET_ARCHITECTURE_OVERRIDE)\n    return BTRC_TARGET_ARCHITECTURE_OVERRIDE'
            ';\n#elif defined(__x86_64__) || defined(_M_X64) || defined(_M_AMD64)\n    '
            'return 1;\n#elif defined(__aarch64__) || defined(_M_ARM64)\n    return 2;\n'
            '#else\n    return 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_launch_types',
        c_source=(
            "/* The launch seam's records. Strings are NUL-terminated UTF-8 borrowed "
            'for\n * the call; the runtime copies everything it keeps before __btrc_wi'
            'ndows_launch\n * returns and never writes through these pointers.\n *\n * s'
            "tdin_mode: 0 = the NUL device, 1 = the parent's stdin; nonempty stdin_by"
            'tes\n * is a separate source and cannot combine with 1. stdout_mode/stder'
            "r_mode:\n * 0 = collect, 1 = stream to the parent's stream, 2 = combine i"
            'nto stdout\n * (stderr only, with stdout collected), 3 = suppress. These '
            'equal the public\n * ChildStdin and CommandOutput values.\n *\n * Result st'
            'ate: 0 running, 1 exited, 2 timed out, 3 capture limit, 4 capture\n * I/O'
            ' failed; launch_failed stays 0, since a launch that fails returns no\n * '
            'owner to wait on. Error stage: 0 none, 1 validation, 2 UTF\n * conversion'
            ', 3 allocation, 4 executable not found, 5 executable refused (not\n * a l'
            'aunchable PE image), 6 stdio setup, 7 attribute list, 8 job setup,\n * 9 '
            'CreateProcessW, 10 job assignment, 11 resume, 12 pipe I/O, 13 wait,\n * 1'
            '4 termination, 15 unsupported host, 16 environment, 17 working directory'
            ',\n * 18 buffer capacity. Error domain: 0 none, 1 validation, 2 Win32\n * '
            '(native_code is the GetLastError value), 3 raw NTSTATUS, 4 runtime refus'
            'al. Ownership\n * state: 0 none or released, 1 a live owner is retained, '
            '2 poisoned. */\ntypedef struct __btrc_windows_launch_owner_t __btrc_windo'
            'ws_launch_owner_t;\ntypedef struct {\n    char *executable_utf8;\n    char '
            '**argv_utf8;\n    size_t argc;\n    char *cwd_utf8;\n    char **environment'
            '_overrides_utf8;\n    size_t override_count;\n    char **environment_unset'
            's_utf8;\n    size_t unset_count;\n    unsigned char *stdin_bytes;\n    size'
            '_t stdin_size;\n    uint32_t stdin_mode;\n    uint32_t stdout_mode;\n    ui'
            'nt32_t stderr_mode;\n    size_t stdout_limit;\n    size_t stderr_limit;\n} '
            '__btrc_windows_launch_options_t;\ntypedef struct {\n    uint32_t stage;\n  '
            '  uint32_t domain;\n    uint32_t native_code;\n    uint32_t ownership_stat'
            'e;\n} __btrc_windows_launch_error_t;\ntypedef struct {\n    uint32_t state;'
            '\n    uint32_t native_exit_code;\n    uint32_t has_exit_code;\n    uint32_t'
            ' launch_failed;\n    uint32_t timed_out;\n    uint32_t capture_exceeded;\n '
            '   uint32_t capture_failed;\n    uint64_t stdout_bytes_seen;\n    uint64_t'
            ' stderr_bytes_seen;\n    size_t stdout_bytes_retained;\n    size_t stderr_'
            'bytes_retained;\n} __btrc_windows_launch_result_t;'
        ),
        depends_on=(),
        required_headers=('stddef.h', 'stdint.h'),
        provided_types=('__btrc_windows_launch_owner_t', '__btrc_windows_launch_options_t', '__btrc_windows_launch_error_t', '__btrc_windows_launch_result_t'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_launch',
        c_source=(
            '/* Resolve, validate and start one child, suspended inside a new\n * kill'
            '-on-close job, then resume it. Returns 0 with *out set, or nonzero with\n'
            ' * *out NULL and *error describing the first failure. */\nint __btrc_wind'
            'ows_launch(const __btrc_windows_launch_options_t *options,\n    __btrc_wi'
            'ndows_launch_owner_t **out, __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_launch_wait',
        c_source=(
            '/* wait_mode 0 polls, 1 waits until the child completes or timeout_ms\n *'
            ' (positive) expires, killing the whole job at expiry, 2 waits without a\n'
            ' * deadline. Returns 0 when *result describes the launch. */\nint __btrc_'
            'windows_launch_wait(__btrc_windows_launch_owner_t *launch,\n    uint32_t '
            'wait_mode, uint64_t timeout_ms,\n    __btrc_windows_launch_result_t *resu'
            'lt,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_launch_copy_output',
        c_source=(
            "/* Copy a completed launch's retained bytes of stream 1 (stdout) or 2\n *"
            ' (stderr). *written reports the retained size; a NULL buffer with zero\n '
            '* capacity only queries it, and a smaller buffer copies nothing and fail'
            's. */\nint __btrc_windows_launch_copy_output(__btrc_windows_launch_owner_'
            't *launch,\n    uint32_t stream, unsigned char *buffer, size_t capacity, '
            'size_t *written);'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_launch_terminate',
        c_source=(
            "/* Terminate the launch's whole job with exit_code. Idempotent. */\nint _"
            '_btrc_windows_launch_terminate(__btrc_windows_launch_owner_t *launch,\n  '
            '  uint32_t exit_code, __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_launch_close',
        c_source=(
            "/* Release a launch. An active launch's job is terminated and its I/O\n *"
            ' cancelled and drained within timeout_ms. Returns 0 and sets *launch NUL'
            'L\n * only after everything is released; a NULL owner is success. */\nint '
            '__btrc_windows_launch_close(__btrc_windows_launch_owner_t **launch,\n    '
            'uint64_t timeout_ms, __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_quote_argv_utf8',
        c_source=(
            '/* Render argv as the CommandLineToArgvW-compatible command line that\n *'
            ' __btrc_windows_launch passes to CreateProcessW: argv[0] always quoted a'
            'nd\n * free of \'"\', every other argument quoted only when empty or when i'
            't holds\n * whitespace or \'"\', with backslashes doubled before a quote. *'
            'required_units\n * counts the UTF-16 units including the terminating NUL;'
            ' a NULL buffer with\n * zero capacity only queries it, and a smaller buff'
            'er writes nothing. Never\n * invokes a shell. */\nint __btrc_windows_quote'
            '_argv_utf8(char **argv, size_t argc,\n    uint16_t *buffer, size_t capaci'
            'ty_units, size_t *required_units,\n    __btrc_windows_launch_error_t *err'
            'or);'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_types',
        c_source=(
            'typedef struct __btrc_windows_supervisor_owner __btrc_windows_supervisor'
            '_owner;'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=('__btrc_windows_supervisor_owner',),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_accept',
        c_source=(
            '/* Admit the inherited bootstrap handles and receive one complete INIT w'
            'ithin\n * a positive finite budget. Failure releases acquired resources, '
            'or retains\n * *out and reports live/poisoned ownership when cleanup cann'
            'ot finish. */\nint __btrc_windows_supervisor_accept(uint64_t startup_time'
            'out_ms,\n    __btrc_windows_supervisor_owner **out, __btrc_windows_launch'
            '_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_copy_startup',
        c_source=(
            '/* Query/copy the canonical INIT payload, without its 16-byte frame head'
            'er.\n * Includes the token; the caller must scrub its copy. Insufficient '
            'capacity\n * reports the required byte count and makes no partial copy. *'
            '/\nint __btrc_windows_supervisor_copy_startup(__btrc_windows_supervisor_o'
            'wner *owner,\n    unsigned char *buffer, size_t capacity, size_t *require'
            'd_bytes,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_prepare',
        c_source=(
            '/* Validate and retain the command/environment snapshot, create an unnam'
            'ed\n * kill-on-close job, hold the private append log, and redirect CRT/n'
            'ative\n * diagnostics to it. No managed command runs during preparation. '
            '*/\nint __btrc_windows_supervisor_prepare(__btrc_windows_supervisor_owner'
            ' *owner,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_ready_wait_commit',
        c_source=(
            "/* READY and the complete authenticated COMMIT share accept's deadline. "
            'A\n * failed exchange aborts preparation; no managed command has started.'
            ' */\nint __btrc_windows_supervisor_ready_wait_commit(__btrc_windows_super'
            'visor_owner *owner,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_ack',
        c_source=(
            '/* Verify the protected record before ACK. After verification, ordinary '
            'ACK\n * loss succeeds with delivered=0. Failed cleanup poisons the retain'
            'ed owner.\n * Success scrubs startup storage, so copy_startup must preced'
            'e this call. */\nint __btrc_windows_supervisor_ack(__btrc_windows_supervi'
            'sor_owner *owner,\n    uint32_t *ack_delivered, __btrc_windows_launch_err'
            'or_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_spawn_managed',
        c_source=(
            '/* Start only after COMMIT, protected publication and completed bootstra'
            'p\n * cleanup. An active generation cannot be replaced. A restart gets a '
            'new job\n * and the exact retained command/environment snapshot. */\nint _'
            '_btrc_windows_supervisor_spawn_managed(__btrc_windows_supervisor_owner *'
            'owner,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_poll_managed',
        c_source=(
            '/* Poll never waits. running stays true until the root and all descendan'
            "ts\n * have exited; only then is native_exit_code the root's complete DWO"
            'RD code. */\nint __btrc_windows_supervisor_poll_managed(__btrc_windows_su'
            'pervisor_owner *owner,\n    uint32_t *running, uint32_t *native_exit_code'
            ', __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_terminate_managed',
        c_source=(
            '/* Idempotent termination of the current tree; poll or close reaps it. *'
            '/\nint __btrc_windows_supervisor_terminate_managed(__btrc_windows_supervi'
            'sor_owner *owner,\n    uint32_t exit_code, __btrc_windows_launch_error_t '
            '*error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_close',
        c_source=(
            '/* Terminate/reap the managed tree, cancel/drain bootstrap operations, r'
            'elease\n * preparation and scrub storage within one timeout. Only complet'
            'e release\n * nulls *owner; live state is never freed on timeout. A retai'
            'ned\n * poisoned owner must be left to process teardown, not retried. */\n'
            'int __btrc_windows_supervisor_close(__btrc_windows_supervisor_owner **ow'
            'ner,\n    uint64_t timeout_ms, __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_image_types',
        c_source=(
            'typedef struct __btrc_windows_image_owner __btrc_windows_image_owner;\nty'
            'pedef struct {\n    unsigned char sha256[32];\n    uint32_t protocol;\n    '
            'const char *abi_utf8;\n    const char *basename_utf8;\n} __btrc_windows_da'
            'emon_metadata_t;\nextern const __btrc_windows_daemon_metadata_t __btrc_wi'
            'ndows_daemon_metadata;\n\ntypedef struct {\n    __btrc_windows_launch_optio'
            'ns_t command;\n    const char *name_utf8, *control_path_utf8, *log_path_u'
            'tf8;\n    uint32_t auto_restart;\n} __btrc_windows_daemon_startup;\ntypedef'
            ' struct {\n    uint32_t state; /* 0 confirmed, 1 failed before COMMIT, 2 '
            'indeterminate */\n    uint32_t supervisor_pid, lifetime; /* lifetime: 0 i'
            'ndependent, 1 contained */\n} __btrc_windows_transfer_result;'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=('__btrc_windows_image_owner', '__btrc_windows_daemon_metadata_t', '__btrc_windows_daemon_startup', '__btrc_windows_transfer_result'),
        provided_objects=('__btrc_windows_daemon_metadata',),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_image_verify',
        c_source=(
            '/* out initializes to null. Failure retains an owner only if cleanup is\n'
            ' * uncertain; ownership_state=2 forbids retry and leaves release to proc'
            'ess\n * teardown. Successful admission holds the image and every ancestor'
            ' against\n * replacement until close. After transfer, pending cleanup ret'
            'ains a live\n * owner (ownership_state=1); image_close polls cleanup with'
            'out adding a wait\n * budget and may be retried. Uncertain release poison'
            's it (state=2). Calls on\n * one owner, including transfer and close, mus'
            't not overlap. */\nint __btrc_windows_supervisor_image_verify(__btrc_wind'
            'ows_image_owner **out,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_image_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_image_close',
        c_source=(
            'int __btrc_windows_supervisor_image_close(__btrc_windows_image_owner **i'
            'mage,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_image_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_supervisor_transfer',
        c_source=(
            '/* Strings/token are copied for this call. Daemon policy fixes stdio: co'
            'mmand\n * input/output options do not create extra mappings. One positive'
            ' finite\n * budget covers snapshot, launch, handshake, record verificatio'
            'n and cleanup.\n * State 2 never authorizes an automatic retry; the contr'
            'oller reconciles the\n * token-bound record and liveness separately. Pend'
            'ing cleanup stays reachable\n * through image; image_close never terminat'
            'es after COMMIT was attempted. */\nint __btrc_windows_supervisor_transfer'
            '(const __btrc_windows_image_owner *image,\n    const __btrc_windows_daemo'
            'n_startup *startup, const unsigned char token[16],\n    uint64_t startup_'
            'timeout_ms, __btrc_windows_transfer_result *result,\n    __btrc_windows_l'
            'aunch_error_t *error);'
        ),
        depends_on=('__btrc_windows_supervisor_image_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_types',
        c_source=(
            '/* Private daemon files retain verified ancestry and current-user ACLs.\n'
            ' * The opaque owner holds native handles; no SDK type escapes this inter'
            'face.\n * Paths/names are strict UTF-8 byte spans. Buffers are borrowed o'
            'nly during\n * synchronous calls. A failed acquisition can retain a poiso'
            'ned output owner\n * when native cleanup is uncertain; never discard or r'
            'etry that owner. */\ntypedef struct __btrc_windows_daemon_file_owner __bt'
            'rc_windows_daemon_file_owner;\ntypedef struct {\n    uint32_t present, kin'
            'd; /* kind: regular=0, directory=1, surrogate=2, other=3 */\n    uint64_t'
            ' volume;\n    unsigned char file_id[16];\n} __btrc_windows_daemon_director'
            'y_entry;\nenum {\n    BTRC_WOS_CONTROL_READ = 0,\n    BTRC_WOS_CONTROL_CREA'
            'TE = 1,\n    BTRC_WOS_CONTROL_REMOVE = 2\n};'
        ),
        depends_on=('__btrc_windows_launch_types',),
        required_headers=(),
        provided_types=('__btrc_windows_daemon_file_owner', '__btrc_windows_daemon_directory_entry'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_directory_open',
        c_source=(
            'int __btrc_windows_daemon_directory_open(const unsigned char *path, size'
            '_t size,\n    uint32_t create, __btrc_windows_daemon_file_owner **out, __'
            'btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_directory_path',
        c_source=(
            'int __btrc_windows_daemon_directory_path(__btrc_windows_daemon_file_owne'
            'r *directory,\n    unsigned char *buffer, size_t capacity, size_t *requir'
            'ed_bytes,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_directory_next',
        c_source=(
            'int __btrc_windows_daemon_directory_next(__btrc_windows_daemon_file_owne'
            'r *directory, uint32_t restart,\n    unsigned char *buffer, size_t capaci'
            'ty, size_t *required_bytes,\n    __btrc_windows_daemon_directory_entry *e'
            'ntry, __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_control_open',
        c_source=(
            'int __btrc_windows_daemon_control_open(const unsigned char *path, size_t'
            ' size,\n    uint32_t access, __btrc_windows_daemon_file_owner **out, __bt'
            'rc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_control_open_at',
        c_source=(
            'int __btrc_windows_daemon_control_open_at(__btrc_windows_daemon_file_own'
            'er *directory,\n    const unsigned char *name, size_t size, uint32_t acce'
            'ss,\n    const __btrc_windows_daemon_directory_entry *expected,\n    __btr'
            'c_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *error)'
            ';'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_read',
        c_source=(
            'int __btrc_windows_daemon_file_read(__btrc_windows_daemon_file_owner *fi'
            'le, uint64_t offset,\n    unsigned char *buffer, size_t capacity, size_t '
            '*transferred,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_write',
        c_source=(
            'int __btrc_windows_daemon_file_write(__btrc_windows_daemon_file_owner *f'
            'ile, uint64_t offset,\n    const unsigned char *buffer, size_t size, size'
            '_t *transferred,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_flush',
        c_source=(
            'int __btrc_windows_daemon_file_flush(__btrc_windows_daemon_file_owner *f'
            'ile,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_dispose',
        c_source=(
            'int __btrc_windows_daemon_file_dispose(__btrc_windows_daemon_file_owner '
            '*file, uint32_t *state,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_log_open',
        c_source=(
            'int __btrc_windows_daemon_log_open(const unsigned char *path, size_t siz'
            'e,\n    __btrc_windows_daemon_file_owner **out, __btrc_windows_launch_err'
            'or_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_record_open',
        c_source=(
            'int __btrc_windows_daemon_record_open(const unsigned char *path, size_t '
            'size,\n    const unsigned char token[16], uint32_t supervisor_pid,\n    __'
            'btrc_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *err'
            'or);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_close',
        c_source=(
            'int __btrc_windows_daemon_file_close(__btrc_windows_daemon_file_owner **'
            'file,\n    __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_windows_daemon_file_identity',
        c_source=(
            "/* Snapshot the checked held object's full identity. It grants no author"
            'ity;\n * pass it to a later relative control open to reject replacements.'
            ' Failure\n * clears the snapshot and preserves the owner. No pathname is '
            'reopened. */\nint __btrc_windows_daemon_file_identity(__btrc_windows_daem'
            'on_file_owner *file,\n    __btrc_windows_daemon_directory_entry *identity'
            ', __btrc_windows_launch_error_t *error);'
        ),
        depends_on=('__btrc_windows_daemon_file_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_program_cycle_boundary',
        c_source=(
            '/* The drain at each exit of a program entry. It has its own name so the'
            '\n * optimizer can delete it when the program releases no cyclable value.'
            ' */\n#if defined(BTRC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME'
            ')\nstatic inline void __btrc_program_cycle_boundary(void) {\n    __btrc_ar'
            'c_drain_deferred(0);\n}\n#else\nstatic void __btrc_program_cycle_boundary(v'
            'oid) {\n    (void)__btrc_flush_cycles();\n}\n#endif'
        ),
        depends_on=('__btrc_flush_cycles',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_value_types',
        c_source=(
            'typedef struct btrc_Float2 { _Alignas(8) float x; float y; } btrc_Float2'
            ';\ntypedef struct btrc_Float3 { _Alignas(16) float x; float y; float z; }'
            ' btrc_Float3;\ntypedef struct btrc_Float4 { _Alignas(16) float x; float y'
            '; float z; float w; } btrc_Float4;\ntypedef struct btrc_Int2 { _Alignas(8'
            ') int32_t x; int32_t y; } btrc_Int2;\ntypedef struct btrc_Int3 { _Alignas'
            '(16) int32_t x; int32_t y; int32_t z; } btrc_Int3;\ntypedef struct btrc_I'
            'nt4 { _Alignas(16) int32_t x; int32_t y; int32_t z; int32_t w; } btrc_In'
            't4;\ntypedef struct btrc_UInt2 { _Alignas(8) uint32_t x; uint32_t y; } bt'
            'rc_UInt2;\ntypedef struct btrc_UInt3 { _Alignas(16) uint32_t x; uint32_t '
            'y; uint32_t z; } btrc_UInt3;\ntypedef struct btrc_UInt4 { _Alignas(16) ui'
            'nt32_t x; uint32_t y; uint32_t z; uint32_t w; } btrc_UInt4;\ntypedef stru'
            'ct btrc_Matrix3x3 { btrc_Float3 columns[3]; } btrc_Matrix3x3;\ntypedef st'
            'ruct btrc_Matrix4x4 { btrc_Float4 columns[4]; } btrc_Matrix4x4;\ntypedef '
            'struct btrc_Float16 { uint16_t bits; } btrc_Float16;\ntypedef struct btrc'
            '_BFloat16 { uint16_t bits; } btrc_BFloat16;'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=('btrc_Float2', 'btrc_Float3', 'btrc_Float4', 'btrc_Int2', 'btrc_Int3', 'btrc_Int4', 'btrc_UInt2', 'btrc_UInt3', 'btrc_UInt4', 'btrc_Matrix3x3', 'btrc_Matrix4x4', 'btrc_Float16', 'btrc_BFloat16'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_to_float_Float16',
        c_source=(
            'static inline float __btrc_gpu_to_float_Float16(btrc_Float16 value) {\n  '
            '  union { uint32_t bits; float value; } pun;\n    uint32_t sign = ((uint3'
            '2_t)value.bits & 0x8000u) << 16;\n    uint32_t exponent = ((uint32_t)valu'
            'e.bits >> 10) & 0x1Fu;\n    uint32_t mantissa = (uint32_t)value.bits & 0x'
            '3FFu;\n    if (exponent == 0u) {\n        if (mantissa == 0u) {\n          '
            '  pun.bits = sign;\n        } else {\n            uint32_t shift = 0u;\n   '
            '         while ((mantissa & 0x400u) == 0u) {\n                mantissa <<'
            '= 1;\n                shift += 1u;\n            }\n            pun.bits = s'
            'ign | ((113u - shift) << 23) | ((mantissa & 0x3FFu) << 13);\n        }\n  '
            '  } else if (exponent == 0x1Fu) {\n        pun.bits = sign | 0x7F800000u '
            '| (mantissa << 13);\n    } else {\n        pun.bits = sign | ((exponent + '
            '112u) << 23) | (mantissa << 13);\n    }\n    return pun.value;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_from_float_Float16',
        c_source=(
            '/* Round to nearest, ties to even; NaN stays a quiet NaN, overflow becom'
            'es infinity. */\nstatic inline btrc_Float16 __btrc_gpu_from_float_Float16'
            '(float value) {\n    union { float value; uint32_t bits; } pun;\n    btrc_'
            'Float16 result;\n    pun.value = value;\n    uint32_t sign = (pun.bits >> '
            '16) & 0x8000u;\n    uint32_t exponent = (pun.bits >> 23) & 0xFFu;\n    uin'
            't32_t mantissa = pun.bits & 0x7FFFFFu;\n    if (exponent == 0xFFu) {\n    '
            '    result.bits = (uint16_t)(sign | 0x7C00u | (mantissa != 0u ? 0x200u |'
            ' (mantissa >> 13) : 0u));\n        return result;\n    }\n    int32_t biase'
            'd = (int32_t)exponent - 112;\n    if (biased >= 31) {\n        result.bits'
            ' = (uint16_t)(sign | 0x7C00u);\n        return result;\n    }\n    if (bias'
            'ed <= 0) {\n        if (biased < -10) {\n            result.bits = (uint16'
            '_t)sign;\n            return result;\n        }\n        uint32_t full = ma'
            'ntissa | 0x800000u;\n        uint32_t shift = (uint32_t)(14 - biased);\n  '
            '      uint32_t kept = full >> shift;\n        uint32_t dropped = full & ('
            '(1u << shift) - 1u);\n        uint32_t halfway = 1u << (shift - 1u);\n    '
            '    if (dropped > halfway || (dropped == halfway && (kept & 1u) != 0u)) '
            '{\n            kept += 1u;\n        }\n        result.bits = (uint16_t)(sig'
            'n | kept);\n        return result;\n    }\n    uint32_t bits = sign | ((uin'
            't32_t)biased << 10) | (mantissa >> 13);\n    uint32_t dropped = mantissa '
            '& 0x1FFFu;\n    if (dropped > 0x1000u || (dropped == 0x1000u && (bits & 1'
            'u) != 0u)) {\n        bits += 1u;\n    }\n    result.bits = (uint16_t)bits;'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_to_float_BFloat16',
        c_source=(
            'static inline float __btrc_gpu_to_float_BFloat16(btrc_BFloat16 value) {\n'
            '    union { uint32_t bits; float value; } pun;\n    pun.bits = (uint32_t)'
            'value.bits << 16;\n    return pun.value;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_from_float_BFloat16',
        c_source=(
            '/* The steps of [bfloat16].from_float in src/language/gpu.toml. */\nstati'
            'c inline btrc_BFloat16 __btrc_gpu_from_float_BFloat16(float value) {\n   '
            ' union { float value; uint32_t bits; } pun;\n    btrc_BFloat16 result;\n  '
            '  pun.value = value;\n    uint32_t high = pun.bits >> 16;\n    uint32_t bi'
            'as = (high & 1u) + 32767u;\n    uint32_t nearest = (pun.bits + bias) >> 1'
            '6;\n    result.bits = (uint16_t)(value != value ? (high | 64u) : nearest)'
            ';\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_make_Float2(float x, float y) {\n   '
            ' btrc_Float2 result;\n    result.x = x;\n    result.y = y;\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_splat_Float2(float value) {\n    btr'
            'c_Float2 result;\n    result.x = value;\n    result.y = value;\n    return '
            'result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_add_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = a.x + b.x;\n    result.y ='
            ' a.y + b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_sub_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = a.x - b.x;\n    result.y ='
            ' a.y - b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_mul_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = a.x * b.x;\n    result.y ='
            ' a.y * b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_div_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = a.x / b.x;\n    result.y ='
            ' a.y / b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_neg_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = -a.x;\n    result.y = -a.y;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_Float2',
        c_source=(
            'static inline bool __btrc_gpu_eq_Float2(btrc_Float2 a, btrc_Float2 b) {\n'
            '    return a.x == b.x && a.y == b.y;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Float2',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline float __btrc_gpu_get_Float2(btrc_Float2 v, int64_t i) '
            '{\n    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    d'
            'efault: return 0.0f;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Float2',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline float* __btrc_gpu_at_Float2(btrc_Float2*'
            ' v, int64_t i) {\n    static _Thread_local float discarded;\n    switch (i'
            ') {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    default:\n   '
            '     discarded = 0.0f;\n        return &discarded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_Float2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float2 __btrc_gpu_swizzle2_Float2(btrc_Float2 v, int a, int b)'
            ' {\n    btrc_Float2 result;\n    result.x = __btrc_gpu_get_Float2(v, a);\n '
            '   result.y = __btrc_gpu_get_Float2(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_Float2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float3 __btrc_gpu_swizzle3_Float2(btrc_Float2 v, int a, int b,'
            ' int c) {\n    btrc_Float3 result;\n    result.x = __btrc_gpu_get_Float2(v'
            ', a);\n    result.y = __btrc_gpu_get_Float2(v, b);\n    result.z = __btrc_'
            'gpu_get_Float2(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_Float2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float4 __btrc_gpu_swizzle4_Float2(btrc_Float2 v, int a, int b,'
            ' int c, int d) {\n    btrc_Float4 result;\n    result.x = __btrc_gpu_get_F'
            'loat2(v, a);\n    result.y = __btrc_gpu_get_Float2(v, b);\n    result.z = '
            '__btrc_gpu_get_Float2(v, c);\n    result.w = __btrc_gpu_get_Float2(v, d);'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_make_Float3(float x, float y, float'
            ' z) {\n    btrc_Float3 result;\n    result.x = x;\n    result.y = y;\n    re'
            'sult.z = z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_splat_Float3(float value) {\n    btr'
            'c_Float3 result;\n    result.x = value;\n    result.y = value;\n    result.'
            'z = value;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_add_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = a.x + b.x;\n    result.y ='
            ' a.y + b.y;\n    result.z = a.z + b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_sub_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = a.x - b.x;\n    result.y ='
            ' a.y - b.y;\n    result.z = a.z - b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_mul_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = a.x * b.x;\n    result.y ='
            ' a.y * b.y;\n    result.z = a.z * b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_div_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = a.x / b.x;\n    result.y ='
            ' a.y / b.y;\n    result.z = a.z / b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_neg_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = -a.x;\n    result.y = -a.y;\n    result.z '
            '= -a.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_Float3',
        c_source=(
            'static inline bool __btrc_gpu_eq_Float3(btrc_Float3 a, btrc_Float3 b) {\n'
            '    return a.x == b.x && a.y == b.y && a.z == b.z;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Float3',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline float __btrc_gpu_get_Float3(btrc_Float3 v, int64_t i) '
            '{\n    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    c'
            'ase 2: return v.z;\n    default: return 0.0f;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Float3',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline float* __btrc_gpu_at_Float3(btrc_Float3*'
            ' v, int64_t i) {\n    static _Thread_local float discarded;\n    switch (i'
            ') {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    case 2: retu'
            'rn &v->z;\n    default:\n        discarded = 0.0f;\n        return &discard'
            'ed;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_Float3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float2 __btrc_gpu_swizzle2_Float3(btrc_Float3 v, int a, int b)'
            ' {\n    btrc_Float2 result;\n    result.x = __btrc_gpu_get_Float3(v, a);\n '
            '   result.y = __btrc_gpu_get_Float3(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_Float3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float3 __btrc_gpu_swizzle3_Float3(btrc_Float3 v, int a, int b,'
            ' int c) {\n    btrc_Float3 result;\n    result.x = __btrc_gpu_get_Float3(v'
            ', a);\n    result.y = __btrc_gpu_get_Float3(v, b);\n    result.z = __btrc_'
            'gpu_get_Float3(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_Float3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float4 __btrc_gpu_swizzle4_Float3(btrc_Float3 v, int a, int b,'
            ' int c, int d) {\n    btrc_Float4 result;\n    result.x = __btrc_gpu_get_F'
            'loat3(v, a);\n    result.y = __btrc_gpu_get_Float3(v, b);\n    result.z = '
            '__btrc_gpu_get_Float3(v, c);\n    result.w = __btrc_gpu_get_Float3(v, d);'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_make_Float4(float x, float y, float'
            ' z, float w) {\n    btrc_Float4 result;\n    result.x = x;\n    result.y = '
            'y;\n    result.z = z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_splat_Float4(float value) {\n    btr'
            'c_Float4 result;\n    result.x = value;\n    result.y = value;\n    result.'
            'z = value;\n    result.w = value;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_add_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = a.x + b.x;\n    result.y ='
            ' a.y + b.y;\n    result.z = a.z + b.z;\n    result.w = a.w + b.w;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_sub_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = a.x - b.x;\n    result.y ='
            ' a.y - b.y;\n    result.z = a.z - b.z;\n    result.w = a.w - b.w;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_mul_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = a.x * b.x;\n    result.y ='
            ' a.y * b.y;\n    result.z = a.z * b.z;\n    result.w = a.w * b.w;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_div_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = a.x / b.x;\n    result.y ='
            ' a.y / b.y;\n    result.z = a.z / b.z;\n    result.w = a.w / b.w;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_neg_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = -a.x;\n    result.y = -a.y;\n    result.z '
            '= -a.z;\n    result.w = -a.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_Float4',
        c_source=(
            'static inline bool __btrc_gpu_eq_Float4(btrc_Float4 a, btrc_Float4 b) {\n'
            '    return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Float4',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline float __btrc_gpu_get_Float4(btrc_Float4 v, int64_t i) '
            '{\n    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    c'
            'ase 2: return v.z;\n    case 3: return v.w;\n    default: return 0.0f;\n   '
            ' }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Float4',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline float* __btrc_gpu_at_Float4(btrc_Float4*'
            ' v, int64_t i) {\n    static _Thread_local float discarded;\n    switch (i'
            ') {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    case 2: retu'
            'rn &v->z;\n    case 3: return &v->w;\n    default:\n        discarded = 0.0'
            'f;\n        return &discarded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_Float4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float2 __btrc_gpu_swizzle2_Float4(btrc_Float4 v, int a, int b)'
            ' {\n    btrc_Float2 result;\n    result.x = __btrc_gpu_get_Float4(v, a);\n '
            '   result.y = __btrc_gpu_get_Float4(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_Float4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float3 __btrc_gpu_swizzle3_Float4(btrc_Float4 v, int a, int b,'
            ' int c) {\n    btrc_Float3 result;\n    result.x = __btrc_gpu_get_Float4(v'
            ', a);\n    result.y = __btrc_gpu_get_Float4(v, b);\n    result.z = __btrc_'
            'gpu_get_Float4(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_Float4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Float4 __btrc_gpu_swizzle4_Float4(btrc_Float4 v, int a, int b,'
            ' int c, int d) {\n    btrc_Float4 result;\n    result.x = __btrc_gpu_get_F'
            'loat4(v, a);\n    result.y = __btrc_gpu_get_Float4(v, b);\n    result.z = '
            '__btrc_gpu_get_Float4(v, c);\n    result.w = __btrc_gpu_get_Float4(v, d);'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Float4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat21_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_concat21_Float3(btrc_Float2 xy, flo'
            'at z) {\n    btrc_Float3 result;\n    result.x = xy.x;\n    result.y = xy.y'
            ';\n    result.z = z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat31_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_concat31_Float4(btrc_Float3 xyz, fl'
            'oat w) {\n    btrc_Float4 result;\n    result.x = xyz.x;\n    result.y = xy'
            'z.y;\n    result.z = xyz.z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat22_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_concat22_Float4(btrc_Float2 xy, btr'
            'c_Float2 zw) {\n    btrc_Float4 result;\n    result.x = xy.x;\n    result.y'
            ' = xy.y;\n    result.z = zw.x;\n    result.w = zw.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat211_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_concat211_Float4(btrc_Float2 xy, fl'
            'oat z, float w) {\n    btrc_Float4 result;\n    result.x = xy.x;\n    resul'
            't.y = xy.y;\n    result.z = z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_make_Int2(int32_t x, int32_t y) {\n   '
            ' btrc_Int2 result;\n    result.x = x;\n    result.y = y;\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_splat_Int2(int32_t value) {\n    btrc_'
            'Int2 result;\n    result.x = value;\n    result.y = value;\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_add_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = (int32_t)((uint32_t)a.x + (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y + (uint32_t)b.y);\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_sub_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = (int32_t)((uint32_t)a.x - (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y - (uint32_t)b.y);\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_mul_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = (int32_t)((uint32_t)a.x * (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y * (uint32_t)b.y);\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_div_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = b.x == 0 ? 0 : (a.x == INT32_MIN &&'
            ' b.x == -1 ? INT32_MIN : a.x / b.x);\n    result.y = b.y == 0 ? 0 : (a.y '
            '== INT32_MIN && b.y == -1 ? INT32_MIN : a.y / b.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_rem_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_rem_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = b.x == 0 || (a.x == INT32_MIN && b.'
            'x == -1) ? 0 : a.x % b.x;\n    result.y = b.y == 0 || (a.y == INT32_MIN &'
            '& b.y == -1) ? 0 : a.y % b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_and_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_and_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = a.x & b.x;\n    result.y = a.y & b.y'
            ';\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_or_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_or_Int2(btrc_Int2 a, btrc_Int2 b) {\n '
            '   btrc_Int2 result;\n    result.x = a.x | b.x;\n    result.y = a.y | b.y;'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_xor_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_xor_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = a.x ^ b.x;\n    result.y = a.y ^ b.y'
            ';\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shl_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_shl_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = (int32_t)((uint32_t)a.x << ((uint32'
            '_t)b.x & 31u));\n    result.y = (int32_t)((uint32_t)a.y << ((uint32_t)b.y'
            ' & 31u));\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shr_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_shr_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = a.x >> ((uint32_t)b.x & 31u);\n    r'
            'esult.y = a.y >> ((uint32_t)b.y & 31u);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_neg_Int2(btrc_Int2 a) {\n    btrc_Int2'
            ' result;\n    result.x = (int32_t)(0u - (uint32_t)a.x);\n    result.y = (i'
            'nt32_t)(0u - (uint32_t)a.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_not_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_not_Int2(btrc_Int2 a) {\n    btrc_Int2'
            ' result;\n    result.x = ~a.x;\n    result.y = ~a.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_Int2',
        c_source=(
            'static inline bool __btrc_gpu_eq_Int2(btrc_Int2 a, btrc_Int2 b) {\n    re'
            'turn a.x == b.x && a.y == b.y;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Int2',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline int32_t __btrc_gpu_get_Int2(btrc_Int2 v, int64_t i) {\n'
            '    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    def'
            'ault: return 0;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Int2',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline int32_t* __btrc_gpu_at_Int2(btrc_Int2* v'
            ', int64_t i) {\n    static _Thread_local int32_t discarded;\n    switch (i'
            ') {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    default:\n   '
            '     discarded = 0;\n        return &discarded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_Int2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int2 __btrc_gpu_swizzle2_Int2(btrc_Int2 v, int a, int b) {\n   '
            ' btrc_Int2 result;\n    result.x = __btrc_gpu_get_Int2(v, a);\n    result.'
            'y = __btrc_gpu_get_Int2(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_Int2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int3 __btrc_gpu_swizzle3_Int2(btrc_Int2 v, int a, int b, int c'
            ') {\n    btrc_Int3 result;\n    result.x = __btrc_gpu_get_Int2(v, a);\n    '
            'result.y = __btrc_gpu_get_Int2(v, b);\n    result.z = __btrc_gpu_get_Int2'
            '(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_Int2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int4 __btrc_gpu_swizzle4_Int2(btrc_Int2 v, int a, int b, int c'
            ', int d) {\n    btrc_Int4 result;\n    result.x = __btrc_gpu_get_Int2(v, a'
            ');\n    result.y = __btrc_gpu_get_Int2(v, b);\n    result.z = __btrc_gpu_g'
            'et_Int2(v, c);\n    result.w = __btrc_gpu_get_Int2(v, d);\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_make_Int3(int32_t x, int32_t y, int32'
            '_t z) {\n    btrc_Int3 result;\n    result.x = x;\n    result.y = y;\n    re'
            'sult.z = z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_splat_Int3(int32_t value) {\n    btrc_'
            'Int3 result;\n    result.x = value;\n    result.y = value;\n    result.z = '
            'value;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_add_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = (int32_t)((uint32_t)a.x + (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y + (uint32_t)b.y);\n    resu'
            'lt.z = (int32_t)((uint32_t)a.z + (uint32_t)b.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_sub_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = (int32_t)((uint32_t)a.x - (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y - (uint32_t)b.y);\n    resu'
            'lt.z = (int32_t)((uint32_t)a.z - (uint32_t)b.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_mul_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = (int32_t)((uint32_t)a.x * (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y * (uint32_t)b.y);\n    resu'
            'lt.z = (int32_t)((uint32_t)a.z * (uint32_t)b.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_div_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = b.x == 0 ? 0 : (a.x == INT32_MIN &&'
            ' b.x == -1 ? INT32_MIN : a.x / b.x);\n    result.y = b.y == 0 ? 0 : (a.y '
            '== INT32_MIN && b.y == -1 ? INT32_MIN : a.y / b.y);\n    result.z = b.z ='
            '= 0 ? 0 : (a.z == INT32_MIN && b.z == -1 ? INT32_MIN : a.z / b.z);\n    r'
            'eturn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_rem_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_rem_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = b.x == 0 || (a.x == INT32_MIN && b.'
            'x == -1) ? 0 : a.x % b.x;\n    result.y = b.y == 0 || (a.y == INT32_MIN &'
            '& b.y == -1) ? 0 : a.y % b.y;\n    result.z = b.z == 0 || (a.z == INT32_M'
            'IN && b.z == -1) ? 0 : a.z % b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_and_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_and_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = a.x & b.x;\n    result.y = a.y & b.y'
            ';\n    result.z = a.z & b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_or_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_or_Int3(btrc_Int3 a, btrc_Int3 b) {\n '
            '   btrc_Int3 result;\n    result.x = a.x | b.x;\n    result.y = a.y | b.y;'
            '\n    result.z = a.z | b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_xor_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_xor_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = a.x ^ b.x;\n    result.y = a.y ^ b.y'
            ';\n    result.z = a.z ^ b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shl_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_shl_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = (int32_t)((uint32_t)a.x << ((uint32'
            '_t)b.x & 31u));\n    result.y = (int32_t)((uint32_t)a.y << ((uint32_t)b.y'
            ' & 31u));\n    result.z = (int32_t)((uint32_t)a.z << ((uint32_t)b.z & 31u'
            '));\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shr_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_shr_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = a.x >> ((uint32_t)b.x & 31u);\n    r'
            'esult.y = a.y >> ((uint32_t)b.y & 31u);\n    result.z = a.z >> ((uint32_t'
            ')b.z & 31u);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_neg_Int3(btrc_Int3 a) {\n    btrc_Int3'
            ' result;\n    result.x = (int32_t)(0u - (uint32_t)a.x);\n    result.y = (i'
            'nt32_t)(0u - (uint32_t)a.y);\n    result.z = (int32_t)(0u - (uint32_t)a.z'
            ');\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_not_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_not_Int3(btrc_Int3 a) {\n    btrc_Int3'
            ' result;\n    result.x = ~a.x;\n    result.y = ~a.y;\n    result.z = ~a.z;\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_Int3',
        c_source=(
            'static inline bool __btrc_gpu_eq_Int3(btrc_Int3 a, btrc_Int3 b) {\n    re'
            'turn a.x == b.x && a.y == b.y && a.z == b.z;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Int3',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline int32_t __btrc_gpu_get_Int3(btrc_Int3 v, int64_t i) {\n'
            '    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    cas'
            'e 2: return v.z;\n    default: return 0;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Int3',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline int32_t* __btrc_gpu_at_Int3(btrc_Int3* v'
            ', int64_t i) {\n    static _Thread_local int32_t discarded;\n    switch (i'
            ') {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    case 2: retu'
            'rn &v->z;\n    default:\n        discarded = 0;\n        return &discarded;'
            '\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_Int3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int2 __btrc_gpu_swizzle2_Int3(btrc_Int3 v, int a, int b) {\n   '
            ' btrc_Int2 result;\n    result.x = __btrc_gpu_get_Int3(v, a);\n    result.'
            'y = __btrc_gpu_get_Int3(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_Int3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int3 __btrc_gpu_swizzle3_Int3(btrc_Int3 v, int a, int b, int c'
            ') {\n    btrc_Int3 result;\n    result.x = __btrc_gpu_get_Int3(v, a);\n    '
            'result.y = __btrc_gpu_get_Int3(v, b);\n    result.z = __btrc_gpu_get_Int3'
            '(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_Int3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int4 __btrc_gpu_swizzle4_Int3(btrc_Int3 v, int a, int b, int c'
            ', int d) {\n    btrc_Int4 result;\n    result.x = __btrc_gpu_get_Int3(v, a'
            ');\n    result.y = __btrc_gpu_get_Int3(v, b);\n    result.z = __btrc_gpu_g'
            'et_Int3(v, c);\n    result.w = __btrc_gpu_get_Int3(v, d);\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_make_Int4(int32_t x, int32_t y, int32'
            '_t z, int32_t w) {\n    btrc_Int4 result;\n    result.x = x;\n    result.y '
            '= y;\n    result.z = z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_splat_Int4(int32_t value) {\n    btrc_'
            'Int4 result;\n    result.x = value;\n    result.y = value;\n    result.z = '
            'value;\n    result.w = value;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_add_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = (int32_t)((uint32_t)a.x + (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y + (uint32_t)b.y);\n    resu'
            'lt.z = (int32_t)((uint32_t)a.z + (uint32_t)b.z);\n    result.w = (int32_t'
            ')((uint32_t)a.w + (uint32_t)b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_sub_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = (int32_t)((uint32_t)a.x - (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y - (uint32_t)b.y);\n    resu'
            'lt.z = (int32_t)((uint32_t)a.z - (uint32_t)b.z);\n    result.w = (int32_t'
            ')((uint32_t)a.w - (uint32_t)b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_mul_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = (int32_t)((uint32_t)a.x * (uint32_t'
            ')b.x);\n    result.y = (int32_t)((uint32_t)a.y * (uint32_t)b.y);\n    resu'
            'lt.z = (int32_t)((uint32_t)a.z * (uint32_t)b.z);\n    result.w = (int32_t'
            ')((uint32_t)a.w * (uint32_t)b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_div_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = b.x == 0 ? 0 : (a.x == INT32_MIN &&'
            ' b.x == -1 ? INT32_MIN : a.x / b.x);\n    result.y = b.y == 0 ? 0 : (a.y '
            '== INT32_MIN && b.y == -1 ? INT32_MIN : a.y / b.y);\n    result.z = b.z ='
            '= 0 ? 0 : (a.z == INT32_MIN && b.z == -1 ? INT32_MIN : a.z / b.z);\n    r'
            'esult.w = b.w == 0 ? 0 : (a.w == INT32_MIN && b.w == -1 ? INT32_MIN : a.'
            'w / b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_rem_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_rem_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = b.x == 0 || (a.x == INT32_MIN && b.'
            'x == -1) ? 0 : a.x % b.x;\n    result.y = b.y == 0 || (a.y == INT32_MIN &'
            '& b.y == -1) ? 0 : a.y % b.y;\n    result.z = b.z == 0 || (a.z == INT32_M'
            'IN && b.z == -1) ? 0 : a.z % b.z;\n    result.w = b.w == 0 || (a.w == INT'
            '32_MIN && b.w == -1) ? 0 : a.w % b.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_and_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_and_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = a.x & b.x;\n    result.y = a.y & b.y'
            ';\n    result.z = a.z & b.z;\n    result.w = a.w & b.w;\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_or_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_or_Int4(btrc_Int4 a, btrc_Int4 b) {\n '
            '   btrc_Int4 result;\n    result.x = a.x | b.x;\n    result.y = a.y | b.y;'
            '\n    result.z = a.z | b.z;\n    result.w = a.w | b.w;\n    return result;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_xor_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_xor_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = a.x ^ b.x;\n    result.y = a.y ^ b.y'
            ';\n    result.z = a.z ^ b.z;\n    result.w = a.w ^ b.w;\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shl_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_shl_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = (int32_t)((uint32_t)a.x << ((uint32'
            '_t)b.x & 31u));\n    result.y = (int32_t)((uint32_t)a.y << ((uint32_t)b.y'
            ' & 31u));\n    result.z = (int32_t)((uint32_t)a.z << ((uint32_t)b.z & 31u'
            '));\n    result.w = (int32_t)((uint32_t)a.w << ((uint32_t)b.w & 31u));\n  '
            '  return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shr_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_shr_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = a.x >> ((uint32_t)b.x & 31u);\n    r'
            'esult.y = a.y >> ((uint32_t)b.y & 31u);\n    result.z = a.z >> ((uint32_t'
            ')b.z & 31u);\n    result.w = a.w >> ((uint32_t)b.w & 31u);\n    return res'
            'ult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_neg_Int4(btrc_Int4 a) {\n    btrc_Int4'
            ' result;\n    result.x = (int32_t)(0u - (uint32_t)a.x);\n    result.y = (i'
            'nt32_t)(0u - (uint32_t)a.y);\n    result.z = (int32_t)(0u - (uint32_t)a.z'
            ');\n    result.w = (int32_t)(0u - (uint32_t)a.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_not_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_not_Int4(btrc_Int4 a) {\n    btrc_Int4'
            ' result;\n    result.x = ~a.x;\n    result.y = ~a.y;\n    result.z = ~a.z;\n'
            '    result.w = ~a.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_Int4',
        c_source=(
            'static inline bool __btrc_gpu_eq_Int4(btrc_Int4 a, btrc_Int4 b) {\n    re'
            'turn a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Int4',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline int32_t __btrc_gpu_get_Int4(btrc_Int4 v, int64_t i) {\n'
            '    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    cas'
            'e 2: return v.z;\n    case 3: return v.w;\n    default: return 0;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Int4',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline int32_t* __btrc_gpu_at_Int4(btrc_Int4* v'
            ', int64_t i) {\n    static _Thread_local int32_t discarded;\n    switch (i'
            ') {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    case 2: retu'
            'rn &v->z;\n    case 3: return &v->w;\n    default:\n        discarded = 0;\n'
            '        return &discarded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_Int4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int2 __btrc_gpu_swizzle2_Int4(btrc_Int4 v, int a, int b) {\n   '
            ' btrc_Int2 result;\n    result.x = __btrc_gpu_get_Int4(v, a);\n    result.'
            'y = __btrc_gpu_get_Int4(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_Int4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int3 __btrc_gpu_swizzle3_Int4(btrc_Int4 v, int a, int b, int c'
            ') {\n    btrc_Int3 result;\n    result.x = __btrc_gpu_get_Int4(v, a);\n    '
            'result.y = __btrc_gpu_get_Int4(v, b);\n    result.z = __btrc_gpu_get_Int4'
            '(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_Int4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_Int4 __btrc_gpu_swizzle4_Int4(btrc_Int4 v, int a, int b, int c'
            ', int d) {\n    btrc_Int4 result;\n    result.x = __btrc_gpu_get_Int4(v, a'
            ');\n    result.y = __btrc_gpu_get_Int4(v, b);\n    result.z = __btrc_gpu_g'
            'et_Int4(v, c);\n    result.w = __btrc_gpu_get_Int4(v, d);\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_Int4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat21_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_concat21_Int3(btrc_Int2 xy, int32_t z'
            ') {\n    btrc_Int3 result;\n    result.x = xy.x;\n    result.y = xy.y;\n    '
            'result.z = z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat31_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_concat31_Int4(btrc_Int3 xyz, int32_t '
            'w) {\n    btrc_Int4 result;\n    result.x = xyz.x;\n    result.y = xyz.y;\n '
            '   result.z = xyz.z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat22_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_concat22_Int4(btrc_Int2 xy, btrc_Int2'
            ' zw) {\n    btrc_Int4 result;\n    result.x = xy.x;\n    result.y = xy.y;\n '
            '   result.z = zw.x;\n    result.w = zw.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat211_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_concat211_Int4(btrc_Int2 xy, int32_t '
            'z, int32_t w) {\n    btrc_Int4 result;\n    result.x = xy.x;\n    result.y '
            '= xy.y;\n    result.z = z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_make_UInt2(uint32_t x, uint32_t y) {'
            '\n    btrc_UInt2 result;\n    result.x = x;\n    result.y = y;\n    return r'
            'esult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_splat_UInt2(uint32_t value) {\n    bt'
            'rc_UInt2 result;\n    result.x = value;\n    result.y = value;\n    return '
            'result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_add_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x + b.x;\n    result.y = a.y '
            '+ b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_sub_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x - b.x;\n    result.y = a.y '
            '- b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_mul_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x * b.x;\n    result.y = a.y '
            '* b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_div_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = b.x == 0u ? 0u : a.x / b.x;\n  '
            '  result.y = b.y == 0u ? 0u : a.y / b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_rem_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_rem_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = b.x == 0u ? 0u : a.x % b.x;\n  '
            '  result.y = b.y == 0u ? 0u : a.y % b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_and_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_and_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x & b.x;\n    result.y = a.y '
            '& b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_or_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_or_UInt2(btrc_UInt2 a, btrc_UInt2 b)'
            ' {\n    btrc_UInt2 result;\n    result.x = a.x | b.x;\n    result.y = a.y |'
            ' b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_xor_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_xor_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x ^ b.x;\n    result.y = a.y '
            '^ b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shl_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_shl_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x << (b.x & 31u);\n    result'
            '.y = a.y << (b.y & 31u);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shr_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_shr_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x >> (b.x & 31u);\n    result'
            '.y = a.y >> (b.y & 31u);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_neg_UInt2(btrc_UInt2 a) {\n    btrc_U'
            'Int2 result;\n    result.x = 0u - a.x;\n    result.y = 0u - a.y;\n    retur'
            'n result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_not_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_not_UInt2(btrc_UInt2 a) {\n    btrc_U'
            'Int2 result;\n    result.x = ~a.x;\n    result.y = ~a.y;\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_UInt2',
        c_source=(
            'static inline bool __btrc_gpu_eq_UInt2(btrc_UInt2 a, btrc_UInt2 b) {\n   '
            ' return a.x == b.x && a.y == b.y;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_UInt2',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline uint32_t __btrc_gpu_get_UInt2(btrc_UInt2 v, int64_t i)'
            ' {\n    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    '
            'default: return 0u;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_UInt2',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline uint32_t* __btrc_gpu_at_UInt2(btrc_UInt2'
            '* v, int64_t i) {\n    static _Thread_local uint32_t discarded;\n    switc'
            'h (i) {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    default:'
            '\n        discarded = 0u;\n        return &discarded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_UInt2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt2 __btrc_gpu_swizzle2_UInt2(btrc_UInt2 v, int a, int b) {\n'
            '    btrc_UInt2 result;\n    result.x = __btrc_gpu_get_UInt2(v, a);\n    re'
            'sult.y = __btrc_gpu_get_UInt2(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_UInt2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt3 __btrc_gpu_swizzle3_UInt2(btrc_UInt2 v, int a, int b, in'
            't c) {\n    btrc_UInt3 result;\n    result.x = __btrc_gpu_get_UInt2(v, a);'
            '\n    result.y = __btrc_gpu_get_UInt2(v, b);\n    result.z = __btrc_gpu_ge'
            't_UInt2(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_UInt2',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt4 __btrc_gpu_swizzle4_UInt2(btrc_UInt2 v, int a, int b, in'
            't c, int d) {\n    btrc_UInt4 result;\n    result.x = __btrc_gpu_get_UInt2'
            '(v, a);\n    result.y = __btrc_gpu_get_UInt2(v, b);\n    result.z = __btrc'
            '_gpu_get_UInt2(v, c);\n    result.w = __btrc_gpu_get_UInt2(v, d);\n    ret'
            'urn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt2'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_make_UInt3(uint32_t x, uint32_t y, u'
            'int32_t z) {\n    btrc_UInt3 result;\n    result.x = x;\n    result.y = y;\n'
            '    result.z = z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_splat_UInt3(uint32_t value) {\n    bt'
            'rc_UInt3 result;\n    result.x = value;\n    result.y = value;\n    result.'
            'z = value;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_add_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x + b.x;\n    result.y = a.y '
            '+ b.y;\n    result.z = a.z + b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_sub_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x - b.x;\n    result.y = a.y '
            '- b.y;\n    result.z = a.z - b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_mul_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x * b.x;\n    result.y = a.y '
            '* b.y;\n    result.z = a.z * b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_div_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = b.x == 0u ? 0u : a.x / b.x;\n  '
            '  result.y = b.y == 0u ? 0u : a.y / b.y;\n    result.z = b.z == 0u ? 0u :'
            ' a.z / b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_rem_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_rem_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = b.x == 0u ? 0u : a.x % b.x;\n  '
            '  result.y = b.y == 0u ? 0u : a.y % b.y;\n    result.z = b.z == 0u ? 0u :'
            ' a.z % b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_and_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_and_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x & b.x;\n    result.y = a.y '
            '& b.y;\n    result.z = a.z & b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_or_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_or_UInt3(btrc_UInt3 a, btrc_UInt3 b)'
            ' {\n    btrc_UInt3 result;\n    result.x = a.x | b.x;\n    result.y = a.y |'
            ' b.y;\n    result.z = a.z | b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_xor_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_xor_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x ^ b.x;\n    result.y = a.y '
            '^ b.y;\n    result.z = a.z ^ b.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shl_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_shl_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x << (b.x & 31u);\n    result'
            '.y = a.y << (b.y & 31u);\n    result.z = a.z << (b.z & 31u);\n    return r'
            'esult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shr_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_shr_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x >> (b.x & 31u);\n    result'
            '.y = a.y >> (b.y & 31u);\n    result.z = a.z >> (b.z & 31u);\n    return r'
            'esult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_neg_UInt3(btrc_UInt3 a) {\n    btrc_U'
            'Int3 result;\n    result.x = 0u - a.x;\n    result.y = 0u - a.y;\n    resul'
            't.z = 0u - a.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_not_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_not_UInt3(btrc_UInt3 a) {\n    btrc_U'
            'Int3 result;\n    result.x = ~a.x;\n    result.y = ~a.y;\n    result.z = ~a'
            '.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_UInt3',
        c_source=(
            'static inline bool __btrc_gpu_eq_UInt3(btrc_UInt3 a, btrc_UInt3 b) {\n   '
            ' return a.x == b.x && a.y == b.y && a.z == b.z;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_UInt3',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline uint32_t __btrc_gpu_get_UInt3(btrc_UInt3 v, int64_t i)'
            ' {\n    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    '
            'case 2: return v.z;\n    default: return 0u;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_UInt3',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline uint32_t* __btrc_gpu_at_UInt3(btrc_UInt3'
            '* v, int64_t i) {\n    static _Thread_local uint32_t discarded;\n    switc'
            'h (i) {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    case 2: '
            'return &v->z;\n    default:\n        discarded = 0u;\n        return &disca'
            'rded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_UInt3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt2 __btrc_gpu_swizzle2_UInt3(btrc_UInt3 v, int a, int b) {\n'
            '    btrc_UInt2 result;\n    result.x = __btrc_gpu_get_UInt3(v, a);\n    re'
            'sult.y = __btrc_gpu_get_UInt3(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_UInt3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt3 __btrc_gpu_swizzle3_UInt3(btrc_UInt3 v, int a, int b, in'
            't c) {\n    btrc_UInt3 result;\n    result.x = __btrc_gpu_get_UInt3(v, a);'
            '\n    result.y = __btrc_gpu_get_UInt3(v, b);\n    result.z = __btrc_gpu_ge'
            't_UInt3(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_UInt3',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt4 __btrc_gpu_swizzle4_UInt3(btrc_UInt3 v, int a, int b, in'
            't c, int d) {\n    btrc_UInt4 result;\n    result.x = __btrc_gpu_get_UInt3'
            '(v, a);\n    result.y = __btrc_gpu_get_UInt3(v, b);\n    result.z = __btrc'
            '_gpu_get_UInt3(v, c);\n    result.w = __btrc_gpu_get_UInt3(v, d);\n    ret'
            'urn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt3'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_make_UInt4(uint32_t x, uint32_t y, u'
            'int32_t z, uint32_t w) {\n    btrc_UInt4 result;\n    result.x = x;\n    re'
            'sult.y = y;\n    result.z = z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_splat_UInt4(uint32_t value) {\n    bt'
            'rc_UInt4 result;\n    result.x = value;\n    result.y = value;\n    result.'
            'z = value;\n    result.w = value;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_add_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x + b.x;\n    result.y = a.y '
            '+ b.y;\n    result.z = a.z + b.z;\n    result.w = a.w + b.w;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_sub_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x - b.x;\n    result.y = a.y '
            '- b.y;\n    result.z = a.z - b.z;\n    result.w = a.w - b.w;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_mul_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x * b.x;\n    result.y = a.y '
            '* b.y;\n    result.z = a.z * b.z;\n    result.w = a.w * b.w;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_div_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_div_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = b.x == 0u ? 0u : a.x / b.x;\n  '
            '  result.y = b.y == 0u ? 0u : a.y / b.y;\n    result.z = b.z == 0u ? 0u :'
            ' a.z / b.z;\n    result.w = b.w == 0u ? 0u : a.w / b.w;\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_rem_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_rem_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = b.x == 0u ? 0u : a.x % b.x;\n  '
            '  result.y = b.y == 0u ? 0u : a.y % b.y;\n    result.z = b.z == 0u ? 0u :'
            ' a.z % b.z;\n    result.w = b.w == 0u ? 0u : a.w % b.w;\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_and_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_and_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x & b.x;\n    result.y = a.y '
            '& b.y;\n    result.z = a.z & b.z;\n    result.w = a.w & b.w;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_or_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_or_UInt4(btrc_UInt4 a, btrc_UInt4 b)'
            ' {\n    btrc_UInt4 result;\n    result.x = a.x | b.x;\n    result.y = a.y |'
            ' b.y;\n    result.z = a.z | b.z;\n    result.w = a.w | b.w;\n    return res'
            'ult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_xor_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_xor_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x ^ b.x;\n    result.y = a.y '
            '^ b.y;\n    result.z = a.z ^ b.z;\n    result.w = a.w ^ b.w;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shl_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_shl_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x << (b.x & 31u);\n    result'
            '.y = a.y << (b.y & 31u);\n    result.z = a.z << (b.z & 31u);\n    result.w'
            ' = a.w << (b.w & 31u);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_shr_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_shr_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x >> (b.x & 31u);\n    result'
            '.y = a.y >> (b.y & 31u);\n    result.z = a.z >> (b.z & 31u);\n    result.w'
            ' = a.w >> (b.w & 31u);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_neg_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_neg_UInt4(btrc_UInt4 a) {\n    btrc_U'
            'Int4 result;\n    result.x = 0u - a.x;\n    result.y = 0u - a.y;\n    resul'
            't.z = 0u - a.z;\n    result.w = 0u - a.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_not_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_not_UInt4(btrc_UInt4 a) {\n    btrc_U'
            'Int4 result;\n    result.x = ~a.x;\n    result.y = ~a.y;\n    result.z = ~a'
            '.z;\n    result.w = ~a.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_eq_UInt4',
        c_source=(
            'static inline bool __btrc_gpu_eq_UInt4(btrc_UInt4 a, btrc_UInt4 b) {\n   '
            ' return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_UInt4',
        c_source=(
            '/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9).'
            ' */\nstatic inline uint32_t __btrc_gpu_get_UInt4(btrc_UInt4 v, int64_t i)'
            ' {\n    switch (i) {\n    case 0: return v.x;\n    case 1: return v.y;\n    '
            'case 2: return v.z;\n    case 3: return v.w;\n    default: return 0u;\n    '
            '}\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_UInt4',
        c_source=(
            '/* Component i as storage; outside the vector a write is discarded and a'
            ' read is zero. */\nstatic inline uint32_t* __btrc_gpu_at_UInt4(btrc_UInt4'
            '* v, int64_t i) {\n    static _Thread_local uint32_t discarded;\n    switc'
            'h (i) {\n    case 0: return &v->x;\n    case 1: return &v->y;\n    case 2: '
            'return &v->z;\n    case 3: return &v->w;\n    default:\n        discarded ='
            ' 0u;\n        return &discarded;\n    }\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle2_UInt4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt2 __btrc_gpu_swizzle2_UInt4(btrc_UInt4 v, int a, int b) {\n'
            '    btrc_UInt2 result;\n    result.x = __btrc_gpu_get_UInt4(v, a);\n    re'
            'sult.y = __btrc_gpu_get_UInt4(v, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle3_UInt4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt3 __btrc_gpu_swizzle3_UInt4(btrc_UInt4 v, int a, int b, in'
            't c) {\n    btrc_UInt3 result;\n    result.x = __btrc_gpu_get_UInt4(v, a);'
            '\n    result.y = __btrc_gpu_get_UInt4(v, b);\n    result.z = __btrc_gpu_ge'
            't_UInt4(v, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_swizzle4_UInt4',
        c_source=(
            '/* The components named by a swizzle, as component indexes. */\nstatic in'
            'line btrc_UInt4 __btrc_gpu_swizzle4_UInt4(btrc_UInt4 v, int a, int b, in'
            't c, int d) {\n    btrc_UInt4 result;\n    result.x = __btrc_gpu_get_UInt4'
            '(v, a);\n    result.y = __btrc_gpu_get_UInt4(v, b);\n    result.z = __btrc'
            '_gpu_get_UInt4(v, c);\n    result.w = __btrc_gpu_get_UInt4(v, d);\n    ret'
            'urn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types', '__btrc_gpu_get_UInt4'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat21_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_concat21_UInt3(btrc_UInt2 xy, uint32'
            '_t z) {\n    btrc_UInt3 result;\n    result.x = xy.x;\n    result.y = xy.y;'
            '\n    result.z = z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat31_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_concat31_UInt4(btrc_UInt3 xyz, uint3'
            '2_t w) {\n    btrc_UInt4 result;\n    result.x = xyz.x;\n    result.y = xyz'
            '.y;\n    result.z = xyz.z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat22_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_concat22_UInt4(btrc_UInt2 xy, btrc_U'
            'Int2 zw) {\n    btrc_UInt4 result;\n    result.x = xy.x;\n    result.y = xy'
            '.y;\n    result.z = zw.x;\n    result.w = zw.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_concat211_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_concat211_UInt4(btrc_UInt2 xy, uint3'
            '2_t z, uint32_t w) {\n    btrc_UInt4 result;\n    result.x = xy.x;\n    res'
            'ult.y = xy.y;\n    result.z = z;\n    result.w = w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Float2_Int2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_convert_Float2_Int2(btrc_Int2 v) {\n'
            '    btrc_Float2 result;\n    result.x = (float)v.x;\n    result.y = (float'
            ')v.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Float2_UInt2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_convert_Float2_UInt2(btrc_UInt2 v) '
            '{\n    btrc_Float2 result;\n    result.x = (float)v.x;\n    result.y = (flo'
            'at)v.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Int2_Float2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_convert_Int2_Float2(btrc_Float2 v) {\n'
            '    btrc_Int2 result;\n    result.x = (int32_t)v.x;\n    result.y = (int32'
            '_t)v.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Int2_UInt2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_convert_Int2_UInt2(btrc_UInt2 v) {\n  '
            '  btrc_Int2 result;\n    result.x = (int32_t)v.x;\n    result.y = (int32_t'
            ')v.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_UInt2_Float2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_convert_UInt2_Float2(btrc_Float2 v) '
            '{\n    btrc_UInt2 result;\n    result.x = (uint32_t)v.x;\n    result.y = (u'
            'int32_t)v.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_UInt2_Int2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_convert_UInt2_Int2(btrc_Int2 v) {\n  '
            '  btrc_UInt2 result;\n    result.x = (uint32_t)v.x;\n    result.y = (uint3'
            '2_t)v.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Float3_Int3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_convert_Float3_Int3(btrc_Int3 v) {\n'
            '    btrc_Float3 result;\n    result.x = (float)v.x;\n    result.y = (float'
            ')v.y;\n    result.z = (float)v.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Float3_UInt3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_convert_Float3_UInt3(btrc_UInt3 v) '
            '{\n    btrc_Float3 result;\n    result.x = (float)v.x;\n    result.y = (flo'
            'at)v.y;\n    result.z = (float)v.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Int3_Float3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_convert_Int3_Float3(btrc_Float3 v) {\n'
            '    btrc_Int3 result;\n    result.x = (int32_t)v.x;\n    result.y = (int32'
            '_t)v.y;\n    result.z = (int32_t)v.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Int3_UInt3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_convert_Int3_UInt3(btrc_UInt3 v) {\n  '
            '  btrc_Int3 result;\n    result.x = (int32_t)v.x;\n    result.y = (int32_t'
            ')v.y;\n    result.z = (int32_t)v.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_UInt3_Float3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_convert_UInt3_Float3(btrc_Float3 v) '
            '{\n    btrc_UInt3 result;\n    result.x = (uint32_t)v.x;\n    result.y = (u'
            'int32_t)v.y;\n    result.z = (uint32_t)v.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_UInt3_Int3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_convert_UInt3_Int3(btrc_Int3 v) {\n  '
            '  btrc_UInt3 result;\n    result.x = (uint32_t)v.x;\n    result.y = (uint3'
            '2_t)v.y;\n    result.z = (uint32_t)v.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Float4_Int4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_convert_Float4_Int4(btrc_Int4 v) {\n'
            '    btrc_Float4 result;\n    result.x = (float)v.x;\n    result.y = (float'
            ')v.y;\n    result.z = (float)v.z;\n    result.w = (float)v.w;\n    return r'
            'esult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Float4_UInt4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_convert_Float4_UInt4(btrc_UInt4 v) '
            '{\n    btrc_Float4 result;\n    result.x = (float)v.x;\n    result.y = (flo'
            'at)v.y;\n    result.z = (float)v.z;\n    result.w = (float)v.w;\n    return'
            ' result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Int4_Float4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_convert_Int4_Float4(btrc_Float4 v) {\n'
            '    btrc_Int4 result;\n    result.x = (int32_t)v.x;\n    result.y = (int32'
            '_t)v.y;\n    result.z = (int32_t)v.z;\n    result.w = (int32_t)v.w;\n    re'
            'turn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_Int4_UInt4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_convert_Int4_UInt4(btrc_UInt4 v) {\n  '
            '  btrc_Int4 result;\n    result.x = (int32_t)v.x;\n    result.y = (int32_t'
            ')v.y;\n    result.z = (int32_t)v.z;\n    result.w = (int32_t)v.w;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_UInt4_Float4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_convert_UInt4_Float4(btrc_Float4 v) '
            '{\n    btrc_UInt4 result;\n    result.x = (uint32_t)v.x;\n    result.y = (u'
            'int32_t)v.y;\n    result.z = (uint32_t)v.z;\n    result.w = (uint32_t)v.w;'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_convert_UInt4_Int4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_convert_UInt4_Int4(btrc_Int4 v) {\n  '
            '  btrc_UInt4 result;\n    result.x = (uint32_t)v.x;\n    result.y = (uint3'
            '2_t)v.y;\n    result.z = (uint32_t)v.z;\n    result.w = (uint32_t)v.w;\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Matrix3x3',
        c_source=(
            'static inline btrc_Matrix3x3 __btrc_gpu_add_Matrix3x3(btrc_Matrix3x3 a, '
            'btrc_Matrix3x3 b) {\n    btrc_Matrix3x3 result;\n    result.columns[0].x ='
            ' a.columns[0].x + b.columns[0].x;\n    result.columns[0].y = a.columns[0]'
            '.y + b.columns[0].y;\n    result.columns[0].z = a.columns[0].z + b.column'
            's[0].z;\n    result.columns[1].x = a.columns[1].x + b.columns[1].x;\n    r'
            'esult.columns[1].y = a.columns[1].y + b.columns[1].y;\n    result.columns'
            '[1].z = a.columns[1].z + b.columns[1].z;\n    result.columns[2].x = a.col'
            'umns[2].x + b.columns[2].x;\n    result.columns[2].y = a.columns[2].y + b'
            '.columns[2].y;\n    result.columns[2].z = a.columns[2].z + b.columns[2].z'
            ';\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Matrix3x3',
        c_source=(
            'static inline btrc_Matrix3x3 __btrc_gpu_sub_Matrix3x3(btrc_Matrix3x3 a, '
            'btrc_Matrix3x3 b) {\n    btrc_Matrix3x3 result;\n    result.columns[0].x ='
            ' a.columns[0].x - b.columns[0].x;\n    result.columns[0].y = a.columns[0]'
            '.y - b.columns[0].y;\n    result.columns[0].z = a.columns[0].z - b.column'
            's[0].z;\n    result.columns[1].x = a.columns[1].x - b.columns[1].x;\n    r'
            'esult.columns[1].y = a.columns[1].y - b.columns[1].y;\n    result.columns'
            '[1].z = a.columns[1].z - b.columns[1].z;\n    result.columns[2].x = a.col'
            'umns[2].x - b.columns[2].x;\n    result.columns[2].y = a.columns[2].y - b'
            '.columns[2].y;\n    result.columns[2].z = a.columns[2].z - b.columns[2].z'
            ';\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Matrix3x3',
        c_source=(
            '/* The linear-algebra product; each element sums its products in column '
            'order. */\nstatic inline btrc_Matrix3x3 __btrc_gpu_mul_Matrix3x3(btrc_Mat'
            'rix3x3 a, btrc_Matrix3x3 b) {\n    btrc_Matrix3x3 result;\n    {\n        f'
            'loat sum = a.columns[0].x * b.columns[0].x;\n        float product1 = a.c'
            'olumns[1].x * b.columns[0].y;\n        sum = sum + product1;\n        floa'
            't product2 = a.columns[2].x * b.columns[0].z;\n        sum = sum + produc'
            't2;\n        result.columns[0].x = sum;\n    }\n    {\n        float sum = a'
            '.columns[0].y * b.columns[0].x;\n        float product1 = a.columns[1].y '
            '* b.columns[0].y;\n        sum = sum + product1;\n        float product2 ='
            ' a.columns[2].y * b.columns[0].z;\n        sum = sum + product2;\n        '
            'result.columns[0].y = sum;\n    }\n    {\n        float sum = a.columns[0].'
            'z * b.columns[0].x;\n        float product1 = a.columns[1].z * b.columns['
            '0].y;\n        sum = sum + product1;\n        float product2 = a.columns[2'
            '].z * b.columns[0].z;\n        sum = sum + product2;\n        result.colum'
            'ns[0].z = sum;\n    }\n    {\n        float sum = a.columns[0].x * b.column'
            's[1].x;\n        float product1 = a.columns[1].x * b.columns[1].y;\n      '
            '  sum = sum + product1;\n        float product2 = a.columns[2].x * b.colu'
            'mns[1].z;\n        sum = sum + product2;\n        result.columns[1].x = su'
            'm;\n    }\n    {\n        float sum = a.columns[0].y * b.columns[1].x;\n    '
            '    float product1 = a.columns[1].y * b.columns[1].y;\n        sum = sum '
            '+ product1;\n        float product2 = a.columns[2].y * b.columns[1].z;\n  '
            '      sum = sum + product2;\n        result.columns[1].y = sum;\n    }\n   '
            ' {\n        float sum = a.columns[0].z * b.columns[1].x;\n        float pr'
            'oduct1 = a.columns[1].z * b.columns[1].y;\n        sum = sum + product1;\n'
            '        float product2 = a.columns[2].z * b.columns[1].z;\n        sum = '
            'sum + product2;\n        result.columns[1].z = sum;\n    }\n    {\n        f'
            'loat sum = a.columns[0].x * b.columns[2].x;\n        float product1 = a.c'
            'olumns[1].x * b.columns[2].y;\n        sum = sum + product1;\n        floa'
            't product2 = a.columns[2].x * b.columns[2].z;\n        sum = sum + produc'
            't2;\n        result.columns[2].x = sum;\n    }\n    {\n        float sum = a'
            '.columns[0].y * b.columns[2].x;\n        float product1 = a.columns[1].y '
            '* b.columns[2].y;\n        sum = sum + product1;\n        float product2 ='
            ' a.columns[2].y * b.columns[2].z;\n        sum = sum + product2;\n        '
            'result.columns[2].y = sum;\n    }\n    {\n        float sum = a.columns[0].'
            'z * b.columns[2].x;\n        float product1 = a.columns[1].z * b.columns['
            '2].y;\n        sum = sum + product1;\n        float product2 = a.columns[2'
            '].z * b.columns[2].z;\n        sum = sum + product2;\n        result.colum'
            'ns[2].z = sum;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mulvec_Matrix3x3',
        c_source=(
            '/* Matrix times column vector. */\nstatic inline btrc_Float3 __btrc_gpu_m'
            'ulvec_Matrix3x3(btrc_Matrix3x3 m, btrc_Float3 v) {\n    btrc_Float3 resul'
            't;\n    {\n        float sum = m.columns[0].x * v.x;\n        float product'
            '1 = m.columns[1].x * v.y;\n        sum = sum + product1;\n        float pr'
            'oduct2 = m.columns[2].x * v.z;\n        sum = sum + product2;\n        res'
            'ult.x = sum;\n    }\n    {\n        float sum = m.columns[0].y * v.x;\n     '
            '   float product1 = m.columns[1].y * v.y;\n        sum = sum + product1;\n'
            '        float product2 = m.columns[2].y * v.z;\n        sum = sum + produ'
            'ct2;\n        result.y = sum;\n    }\n    {\n        float sum = m.columns[0'
            '].z * v.x;\n        float product1 = m.columns[1].z * v.y;\n        sum = '
            'sum + product1;\n        float product2 = m.columns[2].z * v.z;\n        s'
            'um = sum + product2;\n        result.z = sum;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_vecmul_Matrix3x3',
        c_source=(
            '/* Row vector times matrix. */\nstatic inline btrc_Float3 __btrc_gpu_vecm'
            'ul_Matrix3x3(btrc_Float3 v, btrc_Matrix3x3 m) {\n    btrc_Float3 result;\n'
            '    {\n        float sum = v.x * m.columns[0].x;\n        float product1 ='
            ' v.y * m.columns[0].y;\n        sum = sum + product1;\n        float produ'
            'ct2 = v.z * m.columns[0].z;\n        sum = sum + product2;\n        result'
            '.x = sum;\n    }\n    {\n        float sum = v.x * m.columns[1].x;\n        '
            'float product1 = v.y * m.columns[1].y;\n        sum = sum + product1;\n   '
            '     float product2 = v.z * m.columns[1].z;\n        sum = sum + product2'
            ';\n        result.y = sum;\n    }\n    {\n        float sum = v.x * m.column'
            's[2].x;\n        float product1 = v.y * m.columns[2].y;\n        sum = sum'
            ' + product1;\n        float product2 = v.z * m.columns[2].z;\n        sum '
            '= sum + product2;\n        result.z = sum;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_scale_Matrix3x3',
        c_source=(
            'static inline btrc_Matrix3x3 __btrc_gpu_scale_Matrix3x3(btrc_Matrix3x3 m'
            ', float s) {\n    btrc_Matrix3x3 result;\n    result.columns[0].x = m.colu'
            'mns[0].x * s;\n    result.columns[0].y = m.columns[0].y * s;\n    result.c'
            'olumns[0].z = m.columns[0].z * s;\n    result.columns[1].x = m.columns[1]'
            '.x * s;\n    result.columns[1].y = m.columns[1].y * s;\n    result.columns'
            '[1].z = m.columns[1].z * s;\n    result.columns[2].x = m.columns[2].x * s'
            ';\n    result.columns[2].y = m.columns[2].y * s;\n    result.columns[2].z '
            '= m.columns[2].z * s;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Matrix3x3',
        c_source=(
            'static inline btrc_Matrix3x3 __btrc_gpu_make_Matrix3x3(btrc_Float3 c0, b'
            'trc_Float3 c1, btrc_Float3 c2) {\n    btrc_Matrix3x3 result;\n    result.c'
            'olumns[0] = c0;\n    result.columns[1] = c1;\n    result.columns[2] = c2;\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Matrix3x3',
        c_source=(
            '/* s on the diagonal, zero elsewhere. */\nstatic inline btrc_Matrix3x3 __'
            'btrc_gpu_splat_Matrix3x3(float s) {\n    btrc_Matrix3x3 result;\n    resul'
            't.columns[0].x = s;\n    result.columns[0].y = 0.0f;\n    result.columns[0'
            '].z = 0.0f;\n    result.columns[1].x = 0.0f;\n    result.columns[1].y = s;'
            '\n    result.columns[1].z = 0.0f;\n    result.columns[2].x = 0.0f;\n    res'
            'ult.columns[2].y = 0.0f;\n    result.columns[2].z = s;\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Matrix3x3',
        c_source=(
            '/* Column c; zero outside the matrix. */\nstatic inline btrc_Float3 __btr'
            'c_gpu_get_Matrix3x3(btrc_Matrix3x3 m, int64_t c) {\n    btrc_Float3 zero;'
            '\n    if (c >= 0 && c < 3) {\n        return m.columns[c];\n    }\n    zero.'
            'x = 0.0f;\n    zero.y = 0.0f;\n    zero.z = 0.0f;\n    return zero;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Matrix3x3',
        c_source=(
            '/* Column c as storage; outside the matrix a write is discarded and a re'
            'ad is zero. */\nstatic inline btrc_Float3* __btrc_gpu_at_Matrix3x3(btrc_M'
            'atrix3x3* m, int64_t c) {\n    static _Thread_local btrc_Float3 discarded'
            ';\n    if (c >= 0 && c < 3) {\n        return &m->columns[c];\n    }\n    di'
            'scarded.x = 0.0f;\n    discarded.y = 0.0f;\n    discarded.z = 0.0f;\n    re'
            'turn &discarded;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_transpose_Matrix3x3',
        c_source=(
            'static inline btrc_Matrix3x3 __btrc_gpu_transpose_Matrix3x3(btrc_Matrix3'
            'x3 m) {\n    btrc_Matrix3x3 result;\n    result.columns[0].x = m.columns[0'
            '].x;\n    result.columns[0].y = m.columns[1].x;\n    result.columns[0].z ='
            ' m.columns[2].x;\n    result.columns[1].x = m.columns[0].y;\n    result.co'
            'lumns[1].y = m.columns[1].y;\n    result.columns[1].z = m.columns[2].y;\n '
            '   result.columns[2].x = m.columns[0].z;\n    result.columns[2].y = m.col'
            'umns[1].z;\n    result.columns[2].z = m.columns[2].z;\n    return result;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_add_Matrix4x4',
        c_source=(
            'static inline btrc_Matrix4x4 __btrc_gpu_add_Matrix4x4(btrc_Matrix4x4 a, '
            'btrc_Matrix4x4 b) {\n    btrc_Matrix4x4 result;\n    result.columns[0].x ='
            ' a.columns[0].x + b.columns[0].x;\n    result.columns[0].y = a.columns[0]'
            '.y + b.columns[0].y;\n    result.columns[0].z = a.columns[0].z + b.column'
            's[0].z;\n    result.columns[0].w = a.columns[0].w + b.columns[0].w;\n    r'
            'esult.columns[1].x = a.columns[1].x + b.columns[1].x;\n    result.columns'
            '[1].y = a.columns[1].y + b.columns[1].y;\n    result.columns[1].z = a.col'
            'umns[1].z + b.columns[1].z;\n    result.columns[1].w = a.columns[1].w + b'
            '.columns[1].w;\n    result.columns[2].x = a.columns[2].x + b.columns[2].x'
            ';\n    result.columns[2].y = a.columns[2].y + b.columns[2].y;\n    result.'
            'columns[2].z = a.columns[2].z + b.columns[2].z;\n    result.columns[2].w '
            '= a.columns[2].w + b.columns[2].w;\n    result.columns[3].x = a.columns[3'
            '].x + b.columns[3].x;\n    result.columns[3].y = a.columns[3].y + b.colum'
            'ns[3].y;\n    result.columns[3].z = a.columns[3].z + b.columns[3].z;\n    '
            'result.columns[3].w = a.columns[3].w + b.columns[3].w;\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sub_Matrix4x4',
        c_source=(
            'static inline btrc_Matrix4x4 __btrc_gpu_sub_Matrix4x4(btrc_Matrix4x4 a, '
            'btrc_Matrix4x4 b) {\n    btrc_Matrix4x4 result;\n    result.columns[0].x ='
            ' a.columns[0].x - b.columns[0].x;\n    result.columns[0].y = a.columns[0]'
            '.y - b.columns[0].y;\n    result.columns[0].z = a.columns[0].z - b.column'
            's[0].z;\n    result.columns[0].w = a.columns[0].w - b.columns[0].w;\n    r'
            'esult.columns[1].x = a.columns[1].x - b.columns[1].x;\n    result.columns'
            '[1].y = a.columns[1].y - b.columns[1].y;\n    result.columns[1].z = a.col'
            'umns[1].z - b.columns[1].z;\n    result.columns[1].w = a.columns[1].w - b'
            '.columns[1].w;\n    result.columns[2].x = a.columns[2].x - b.columns[2].x'
            ';\n    result.columns[2].y = a.columns[2].y - b.columns[2].y;\n    result.'
            'columns[2].z = a.columns[2].z - b.columns[2].z;\n    result.columns[2].w '
            '= a.columns[2].w - b.columns[2].w;\n    result.columns[3].x = a.columns[3'
            '].x - b.columns[3].x;\n    result.columns[3].y = a.columns[3].y - b.colum'
            'ns[3].y;\n    result.columns[3].z = a.columns[3].z - b.columns[3].z;\n    '
            'result.columns[3].w = a.columns[3].w - b.columns[3].w;\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mul_Matrix4x4',
        c_source=(
            '/* The linear-algebra product; each element sums its products in column '
            'order. */\nstatic inline btrc_Matrix4x4 __btrc_gpu_mul_Matrix4x4(btrc_Mat'
            'rix4x4 a, btrc_Matrix4x4 b) {\n    btrc_Matrix4x4 result;\n    {\n        f'
            'loat sum = a.columns[0].x * b.columns[0].x;\n        float product1 = a.c'
            'olumns[1].x * b.columns[0].y;\n        sum = sum + product1;\n        floa'
            't product2 = a.columns[2].x * b.columns[0].z;\n        sum = sum + produc'
            't2;\n        float product3 = a.columns[3].x * b.columns[0].w;\n        su'
            'm = sum + product3;\n        result.columns[0].x = sum;\n    }\n    {\n     '
            '   float sum = a.columns[0].y * b.columns[0].x;\n        float product1 ='
            ' a.columns[1].y * b.columns[0].y;\n        sum = sum + product1;\n        '
            'float product2 = a.columns[2].y * b.columns[0].z;\n        sum = sum + pr'
            'oduct2;\n        float product3 = a.columns[3].y * b.columns[0].w;\n      '
            '  sum = sum + product3;\n        result.columns[0].y = sum;\n    }\n    {\n '
            '       float sum = a.columns[0].z * b.columns[0].x;\n        float produc'
            't1 = a.columns[1].z * b.columns[0].y;\n        sum = sum + product1;\n    '
            '    float product2 = a.columns[2].z * b.columns[0].z;\n        sum = sum '
            '+ product2;\n        float product3 = a.columns[3].z * b.columns[0].w;\n  '
            '      sum = sum + product3;\n        result.columns[0].z = sum;\n    }\n   '
            ' {\n        float sum = a.columns[0].w * b.columns[0].x;\n        float pr'
            'oduct1 = a.columns[1].w * b.columns[0].y;\n        sum = sum + product1;\n'
            '        float product2 = a.columns[2].w * b.columns[0].z;\n        sum = '
            'sum + product2;\n        float product3 = a.columns[3].w * b.columns[0].w'
            ';\n        sum = sum + product3;\n        result.columns[0].w = sum;\n    }'
            '\n    {\n        float sum = a.columns[0].x * b.columns[1].x;\n        floa'
            't product1 = a.columns[1].x * b.columns[1].y;\n        sum = sum + produc'
            't1;\n        float product2 = a.columns[2].x * b.columns[1].z;\n        su'
            'm = sum + product2;\n        float product3 = a.columns[3].x * b.columns['
            '1].w;\n        sum = sum + product3;\n        result.columns[1].x = sum;\n '
            '   }\n    {\n        float sum = a.columns[0].y * b.columns[1].x;\n        '
            'float product1 = a.columns[1].y * b.columns[1].y;\n        sum = sum + pr'
            'oduct1;\n        float product2 = a.columns[2].y * b.columns[1].z;\n      '
            '  sum = sum + product2;\n        float product3 = a.columns[3].y * b.colu'
            'mns[1].w;\n        sum = sum + product3;\n        result.columns[1].y = su'
            'm;\n    }\n    {\n        float sum = a.columns[0].z * b.columns[1].x;\n    '
            '    float product1 = a.columns[1].z * b.columns[1].y;\n        sum = sum '
            '+ product1;\n        float product2 = a.columns[2].z * b.columns[1].z;\n  '
            '      sum = sum + product2;\n        float product3 = a.columns[3].z * b.'
            'columns[1].w;\n        sum = sum + product3;\n        result.columns[1].z '
            '= sum;\n    }\n    {\n        float sum = a.columns[0].w * b.columns[1].x;\n'
            '        float product1 = a.columns[1].w * b.columns[1].y;\n        sum = '
            'sum + product1;\n        float product2 = a.columns[2].w * b.columns[1].z'
            ';\n        sum = sum + product2;\n        float product3 = a.columns[3].w '
            '* b.columns[1].w;\n        sum = sum + product3;\n        result.columns[1'
            '].w = sum;\n    }\n    {\n        float sum = a.columns[0].x * b.columns[2]'
            '.x;\n        float product1 = a.columns[1].x * b.columns[2].y;\n        su'
            'm = sum + product1;\n        float product2 = a.columns[2].x * b.columns['
            '2].z;\n        sum = sum + product2;\n        float product3 = a.columns[3'
            '].x * b.columns[2].w;\n        sum = sum + product3;\n        result.colum'
            'ns[2].x = sum;\n    }\n    {\n        float sum = a.columns[0].y * b.column'
            's[2].x;\n        float product1 = a.columns[1].y * b.columns[2].y;\n      '
            '  sum = sum + product1;\n        float product2 = a.columns[2].y * b.colu'
            'mns[2].z;\n        sum = sum + product2;\n        float product3 = a.colum'
            'ns[3].y * b.columns[2].w;\n        sum = sum + product3;\n        result.c'
            'olumns[2].y = sum;\n    }\n    {\n        float sum = a.columns[0].z * b.co'
            'lumns[2].x;\n        float product1 = a.columns[1].z * b.columns[2].y;\n  '
            '      sum = sum + product1;\n        float product2 = a.columns[2].z * b.'
            'columns[2].z;\n        sum = sum + product2;\n        float product3 = a.c'
            'olumns[3].z * b.columns[2].w;\n        sum = sum + product3;\n        resu'
            'lt.columns[2].z = sum;\n    }\n    {\n        float sum = a.columns[0].w * '
            'b.columns[2].x;\n        float product1 = a.columns[1].w * b.columns[2].y'
            ';\n        sum = sum + product1;\n        float product2 = a.columns[2].w '
            '* b.columns[2].z;\n        sum = sum + product2;\n        float product3 ='
            ' a.columns[3].w * b.columns[2].w;\n        sum = sum + product3;\n        '
            'result.columns[2].w = sum;\n    }\n    {\n        float sum = a.columns[0].'
            'x * b.columns[3].x;\n        float product1 = a.columns[1].x * b.columns['
            '3].y;\n        sum = sum + product1;\n        float product2 = a.columns[2'
            '].x * b.columns[3].z;\n        sum = sum + product2;\n        float produc'
            't3 = a.columns[3].x * b.columns[3].w;\n        sum = sum + product3;\n    '
            '    result.columns[3].x = sum;\n    }\n    {\n        float sum = a.columns'
            '[0].y * b.columns[3].x;\n        float product1 = a.columns[1].y * b.colu'
            'mns[3].y;\n        sum = sum + product1;\n        float product2 = a.colum'
            'ns[2].y * b.columns[3].z;\n        sum = sum + product2;\n        float pr'
            'oduct3 = a.columns[3].y * b.columns[3].w;\n        sum = sum + product3;\n'
            '        result.columns[3].y = sum;\n    }\n    {\n        float sum = a.col'
            'umns[0].z * b.columns[3].x;\n        float product1 = a.columns[1].z * b.'
            'columns[3].y;\n        sum = sum + product1;\n        float product2 = a.c'
            'olumns[2].z * b.columns[3].z;\n        sum = sum + product2;\n        floa'
            't product3 = a.columns[3].z * b.columns[3].w;\n        sum = sum + produc'
            't3;\n        result.columns[3].z = sum;\n    }\n    {\n        float sum = a'
            '.columns[0].w * b.columns[3].x;\n        float product1 = a.columns[1].w '
            '* b.columns[3].y;\n        sum = sum + product1;\n        float product2 ='
            ' a.columns[2].w * b.columns[3].z;\n        sum = sum + product2;\n        '
            'float product3 = a.columns[3].w * b.columns[3].w;\n        sum = sum + pr'
            'oduct3;\n        result.columns[3].w = sum;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mulvec_Matrix4x4',
        c_source=(
            '/* Matrix times column vector. */\nstatic inline btrc_Float4 __btrc_gpu_m'
            'ulvec_Matrix4x4(btrc_Matrix4x4 m, btrc_Float4 v) {\n    btrc_Float4 resul'
            't;\n    {\n        float sum = m.columns[0].x * v.x;\n        float product'
            '1 = m.columns[1].x * v.y;\n        sum = sum + product1;\n        float pr'
            'oduct2 = m.columns[2].x * v.z;\n        sum = sum + product2;\n        flo'
            'at product3 = m.columns[3].x * v.w;\n        sum = sum + product3;\n      '
            '  result.x = sum;\n    }\n    {\n        float sum = m.columns[0].y * v.x;\n'
            '        float product1 = m.columns[1].y * v.y;\n        sum = sum + produ'
            'ct1;\n        float product2 = m.columns[2].y * v.z;\n        sum = sum + '
            'product2;\n        float product3 = m.columns[3].y * v.w;\n        sum = s'
            'um + product3;\n        result.y = sum;\n    }\n    {\n        float sum = m'
            '.columns[0].z * v.x;\n        float product1 = m.columns[1].z * v.y;\n    '
            '    sum = sum + product1;\n        float product2 = m.columns[2].z * v.z;'
            '\n        sum = sum + product2;\n        float product3 = m.columns[3].z *'
            ' v.w;\n        sum = sum + product3;\n        result.z = sum;\n    }\n    {\n'
            '        float sum = m.columns[0].w * v.x;\n        float product1 = m.col'
            'umns[1].w * v.y;\n        sum = sum + product1;\n        float product2 = '
            'm.columns[2].w * v.z;\n        sum = sum + product2;\n        float produc'
            't3 = m.columns[3].w * v.w;\n        sum = sum + product3;\n        result.'
            'w = sum;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_vecmul_Matrix4x4',
        c_source=(
            '/* Row vector times matrix. */\nstatic inline btrc_Float4 __btrc_gpu_vecm'
            'ul_Matrix4x4(btrc_Float4 v, btrc_Matrix4x4 m) {\n    btrc_Float4 result;\n'
            '    {\n        float sum = v.x * m.columns[0].x;\n        float product1 ='
            ' v.y * m.columns[0].y;\n        sum = sum + product1;\n        float produ'
            'ct2 = v.z * m.columns[0].z;\n        sum = sum + product2;\n        float '
            'product3 = v.w * m.columns[0].w;\n        sum = sum + product3;\n        r'
            'esult.x = sum;\n    }\n    {\n        float sum = v.x * m.columns[1].x;\n   '
            '     float product1 = v.y * m.columns[1].y;\n        sum = sum + product1'
            ';\n        float product2 = v.z * m.columns[1].z;\n        sum = sum + pro'
            'duct2;\n        float product3 = v.w * m.columns[1].w;\n        sum = sum '
            '+ product3;\n        result.y = sum;\n    }\n    {\n        float sum = v.x '
            '* m.columns[2].x;\n        float product1 = v.y * m.columns[2].y;\n       '
            ' sum = sum + product1;\n        float product2 = v.z * m.columns[2].z;\n  '
            '      sum = sum + product2;\n        float product3 = v.w * m.columns[2].'
            'w;\n        sum = sum + product3;\n        result.z = sum;\n    }\n    {\n   '
            '     float sum = v.x * m.columns[3].x;\n        float product1 = v.y * m.'
            'columns[3].y;\n        sum = sum + product1;\n        float product2 = v.z'
            ' * m.columns[3].z;\n        sum = sum + product2;\n        float product3 '
            '= v.w * m.columns[3].w;\n        sum = sum + product3;\n        result.w ='
            ' sum;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_scale_Matrix4x4',
        c_source=(
            'static inline btrc_Matrix4x4 __btrc_gpu_scale_Matrix4x4(btrc_Matrix4x4 m'
            ', float s) {\n    btrc_Matrix4x4 result;\n    result.columns[0].x = m.colu'
            'mns[0].x * s;\n    result.columns[0].y = m.columns[0].y * s;\n    result.c'
            'olumns[0].z = m.columns[0].z * s;\n    result.columns[0].w = m.columns[0]'
            '.w * s;\n    result.columns[1].x = m.columns[1].x * s;\n    result.columns'
            '[1].y = m.columns[1].y * s;\n    result.columns[1].z = m.columns[1].z * s'
            ';\n    result.columns[1].w = m.columns[1].w * s;\n    result.columns[2].x '
            '= m.columns[2].x * s;\n    result.columns[2].y = m.columns[2].y * s;\n    '
            'result.columns[2].z = m.columns[2].z * s;\n    result.columns[2].w = m.co'
            'lumns[2].w * s;\n    result.columns[3].x = m.columns[3].x * s;\n    result'
            '.columns[3].y = m.columns[3].y * s;\n    result.columns[3].z = m.columns['
            '3].z * s;\n    result.columns[3].w = m.columns[3].w * s;\n    return resul'
            't;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_make_Matrix4x4',
        c_source=(
            'static inline btrc_Matrix4x4 __btrc_gpu_make_Matrix4x4(btrc_Float4 c0, b'
            'trc_Float4 c1, btrc_Float4 c2, btrc_Float4 c3) {\n    btrc_Matrix4x4 resu'
            'lt;\n    result.columns[0] = c0;\n    result.columns[1] = c1;\n    result.c'
            'olumns[2] = c2;\n    result.columns[3] = c3;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_splat_Matrix4x4',
        c_source=(
            '/* s on the diagonal, zero elsewhere. */\nstatic inline btrc_Matrix4x4 __'
            'btrc_gpu_splat_Matrix4x4(float s) {\n    btrc_Matrix4x4 result;\n    resul'
            't.columns[0].x = s;\n    result.columns[0].y = 0.0f;\n    result.columns[0'
            '].z = 0.0f;\n    result.columns[0].w = 0.0f;\n    result.columns[1].x = 0.'
            '0f;\n    result.columns[1].y = s;\n    result.columns[1].z = 0.0f;\n    res'
            'ult.columns[1].w = 0.0f;\n    result.columns[2].x = 0.0f;\n    result.colu'
            'mns[2].y = 0.0f;\n    result.columns[2].z = s;\n    result.columns[2].w = '
            '0.0f;\n    result.columns[3].x = 0.0f;\n    result.columns[3].y = 0.0f;\n  '
            '  result.columns[3].z = 0.0f;\n    result.columns[3].w = s;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_get_Matrix4x4',
        c_source=(
            '/* Column c; zero outside the matrix. */\nstatic inline btrc_Float4 __btr'
            'c_gpu_get_Matrix4x4(btrc_Matrix4x4 m, int64_t c) {\n    btrc_Float4 zero;'
            '\n    if (c >= 0 && c < 4) {\n        return m.columns[c];\n    }\n    zero.'
            'x = 0.0f;\n    zero.y = 0.0f;\n    zero.z = 0.0f;\n    zero.w = 0.0f;\n    r'
            'eturn zero;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_at_Matrix4x4',
        c_source=(
            '/* Column c as storage; outside the matrix a write is discarded and a re'
            'ad is zero. */\nstatic inline btrc_Float4* __btrc_gpu_at_Matrix4x4(btrc_M'
            'atrix4x4* m, int64_t c) {\n    static _Thread_local btrc_Float4 discarded'
            ';\n    if (c >= 0 && c < 4) {\n        return &m->columns[c];\n    }\n    di'
            'scarded.x = 0.0f;\n    discarded.y = 0.0f;\n    discarded.z = 0.0f;\n    di'
            'scarded.w = 0.0f;\n    return &discarded;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_transpose_Matrix4x4',
        c_source=(
            'static inline btrc_Matrix4x4 __btrc_gpu_transpose_Matrix4x4(btrc_Matrix4'
            'x4 m) {\n    btrc_Matrix4x4 result;\n    result.columns[0].x = m.columns[0'
            '].x;\n    result.columns[0].y = m.columns[1].x;\n    result.columns[0].z ='
            ' m.columns[2].x;\n    result.columns[0].w = m.columns[3].x;\n    result.co'
            'lumns[1].x = m.columns[0].y;\n    result.columns[1].y = m.columns[1].y;\n '
            '   result.columns[1].z = m.columns[2].y;\n    result.columns[1].w = m.col'
            'umns[3].y;\n    result.columns[2].x = m.columns[0].z;\n    result.columns['
            '2].y = m.columns[1].z;\n    result.columns[2].z = m.columns[2].z;\n    res'
            'ult.columns[2].w = m.columns[3].z;\n    result.columns[3].x = m.columns[0'
            '].w;\n    result.columns[3].y = m.columns[1].w;\n    result.columns[3].z ='
            ' m.columns[2].w;\n    result.columns[3].w = m.columns[3].w;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_resize_Matrix3x3',
        c_source=(
            '/* The upper-left 3x3 of a 4x4 matrix. */\nstatic inline btrc_Matrix3x3 _'
            '_btrc_gpu_resize_Matrix3x3(btrc_Matrix4x4 m) {\n    btrc_Matrix3x3 result'
            ';\n    result.columns[0].x = m.columns[0].x;\n    result.columns[0].y = m.'
            'columns[0].y;\n    result.columns[0].z = m.columns[0].z;\n    result.colum'
            'ns[1].x = m.columns[1].x;\n    result.columns[1].y = m.columns[1].y;\n    '
            'result.columns[1].z = m.columns[1].z;\n    result.columns[2].x = m.column'
            's[2].x;\n    result.columns[2].y = m.columns[2].y;\n    result.columns[2].'
            'z = m.columns[2].z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_determinant_Matrix3x3',
        c_source=(
            '/* Laplace expansion along row 0, element m[c][r] = m.columns[c] compone'
            'nt r. */\nstatic inline float __btrc_gpu_determinant_Matrix3x3(btrc_Matri'
            'x3x3 m) {\n    float t1 = m.columns[1].y * m.columns[2].z;\n    float t2 ='
            ' m.columns[2].y * m.columns[1].z;\n    float t3 = t1 - t2;\n    float t4 ='
            ' m.columns[0].x * t3;\n    float t5 = m.columns[0].y * m.columns[2].z;\n  '
            '  float t6 = m.columns[2].y * m.columns[0].z;\n    float t7 = t5 - t6;\n  '
            '  float t8 = m.columns[1].x * t7;\n    float t9 = t4 - t8;\n    float t10 '
            '= m.columns[0].y * m.columns[1].z;\n    float t11 = m.columns[1].y * m.co'
            'lumns[0].z;\n    float t12 = t10 - t11;\n    float t13 = m.columns[2].x * '
            't12;\n    float t14 = t9 + t13;\n    return t14;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_determinant_Matrix4x4',
        c_source=(
            '/* Laplace expansion along row 0, element m[c][r] = m.columns[c] compone'
            'nt r. */\nstatic inline float __btrc_gpu_determinant_Matrix4x4(btrc_Matri'
            'x4x4 m) {\n    float t1 = m.columns[2].z * m.columns[3].w;\n    float t2 ='
            ' m.columns[3].z * m.columns[2].w;\n    float t3 = t1 - t2;\n    float t4 ='
            ' m.columns[1].y * t3;\n    float t5 = m.columns[1].z * m.columns[3].w;\n  '
            '  float t6 = m.columns[3].z * m.columns[1].w;\n    float t7 = t5 - t6;\n  '
            '  float t8 = m.columns[2].y * t7;\n    float t9 = t4 - t8;\n    float t10 '
            '= m.columns[1].z * m.columns[2].w;\n    float t11 = m.columns[2].z * m.co'
            'lumns[1].w;\n    float t12 = t10 - t11;\n    float t13 = m.columns[3].y * '
            't12;\n    float t14 = t9 + t13;\n    float t15 = m.columns[0].x * t14;\n   '
            ' float t16 = m.columns[2].z * m.columns[3].w;\n    float t17 = m.columns['
            '3].z * m.columns[2].w;\n    float t18 = t16 - t17;\n    float t19 = m.colu'
            'mns[0].y * t18;\n    float t20 = m.columns[0].z * m.columns[3].w;\n    flo'
            'at t21 = m.columns[3].z * m.columns[0].w;\n    float t22 = t20 - t21;\n   '
            ' float t23 = m.columns[2].y * t22;\n    float t24 = t19 - t23;\n    float '
            't25 = m.columns[0].z * m.columns[2].w;\n    float t26 = m.columns[2].z * '
            'm.columns[0].w;\n    float t27 = t25 - t26;\n    float t28 = m.columns[3].'
            'y * t27;\n    float t29 = t24 + t28;\n    float t30 = m.columns[1].x * t29'
            ';\n    float t31 = t15 - t30;\n    float t32 = m.columns[1].z * m.columns['
            '3].w;\n    float t33 = m.columns[3].z * m.columns[1].w;\n    float t34 = t'
            '32 - t33;\n    float t35 = m.columns[0].y * t34;\n    float t36 = m.column'
            's[0].z * m.columns[3].w;\n    float t37 = m.columns[3].z * m.columns[0].w'
            ';\n    float t38 = t36 - t37;\n    float t39 = m.columns[1].y * t38;\n    f'
            'loat t40 = t35 - t39;\n    float t41 = m.columns[0].z * m.columns[1].w;\n '
            '   float t42 = m.columns[1].z * m.columns[0].w;\n    float t43 = t41 - t4'
            '2;\n    float t44 = m.columns[3].y * t43;\n    float t45 = t40 + t44;\n    '
            'float t46 = m.columns[2].x * t45;\n    float t47 = t31 + t46;\n    float t'
            '48 = m.columns[1].z * m.columns[2].w;\n    float t49 = m.columns[2].z * m'
            '.columns[1].w;\n    float t50 = t48 - t49;\n    float t51 = m.columns[0].y'
            ' * t50;\n    float t52 = m.columns[0].z * m.columns[2].w;\n    float t53 ='
            ' m.columns[2].z * m.columns[0].w;\n    float t54 = t52 - t53;\n    float t'
            '55 = m.columns[1].y * t54;\n    float t56 = t51 - t55;\n    float t57 = m.'
            'columns[0].z * m.columns[1].w;\n    float t58 = m.columns[1].z * m.column'
            's[0].w;\n    float t59 = t57 - t58;\n    float t60 = m.columns[2].y * t59;'
            '\n    float t61 = t56 + t60;\n    float t62 = m.columns[3].x * t61;\n    fl'
            'oat t63 = t47 - t62;\n    return t63;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_float',
        c_source=(
            'static inline float __btrc_gpu_abs_float(float a) {\n    float result;\n  '
            '  result = fabsf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_abs_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = fabsf(a.x);\n    result.y = fabsf(a.y);\n '
            '   return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_abs_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = fabsf(a.x);\n    result.y = fabsf(a.y);\n '
            '   result.z = fabsf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_abs_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = fabsf(a.x);\n    result.y = fabsf(a.y);\n '
            '   result.z = fabsf(a.z);\n    result.w = fabsf(a.w);\n    return result;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_int',
        c_source=(
            'static inline int32_t __btrc_gpu_abs_int(int32_t a) {\n    int32_t result'
            ';\n    result = a < 0 ? (int32_t)(0u - (uint32_t)a) : a;\n    return resul'
            't;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_uint',
        c_source=(
            'static inline uint32_t __btrc_gpu_abs_uint(uint32_t a) {\n    uint32_t re'
            'sult;\n    result = a;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_abs_Int2(btrc_Int2 a) {\n    btrc_Int2'
            ' result;\n    result.x = a.x < 0 ? (int32_t)(0u - (uint32_t)a.x) : a.x;\n '
            '   result.y = a.y < 0 ? (int32_t)(0u - (uint32_t)a.y) : a.y;\n    return '
            'result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_abs_Int3(btrc_Int3 a) {\n    btrc_Int3'
            ' result;\n    result.x = a.x < 0 ? (int32_t)(0u - (uint32_t)a.x) : a.x;\n '
            '   result.y = a.y < 0 ? (int32_t)(0u - (uint32_t)a.y) : a.y;\n    result.'
            'z = a.z < 0 ? (int32_t)(0u - (uint32_t)a.z) : a.z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_abs_Int4(btrc_Int4 a) {\n    btrc_Int4'
            ' result;\n    result.x = a.x < 0 ? (int32_t)(0u - (uint32_t)a.x) : a.x;\n '
            '   result.y = a.y < 0 ? (int32_t)(0u - (uint32_t)a.y) : a.y;\n    result.'
            'z = a.z < 0 ? (int32_t)(0u - (uint32_t)a.z) : a.z;\n    result.w = a.w < '
            '0 ? (int32_t)(0u - (uint32_t)a.w) : a.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_abs_UInt2(btrc_UInt2 a) {\n    btrc_U'
            'Int2 result;\n    result.x = a.x;\n    result.y = a.y;\n    return result;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_abs_UInt3(btrc_UInt3 a) {\n    btrc_U'
            'Int3 result;\n    result.x = a.x;\n    result.y = a.y;\n    result.z = a.z;'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_abs_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_abs_UInt4(btrc_UInt4 a) {\n    btrc_U'
            'Int4 result;\n    result.x = a.x;\n    result.y = a.y;\n    result.z = a.z;'
            '\n    result.w = a.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_float',
        c_source=(
            'static inline float __btrc_gpu_min_float(float a, float b) {\n    float r'
            'esult;\n    result = fminf(a, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_min_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = fminf(a.x, b.x);\n    resu'
            'lt.y = fminf(a.y, b.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_min_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = fminf(a.x, b.x);\n    resu'
            'lt.y = fminf(a.y, b.y);\n    result.z = fminf(a.z, b.z);\n    return resul'
            't;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_min_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = fminf(a.x, b.x);\n    resu'
            'lt.y = fminf(a.y, b.y);\n    result.z = fminf(a.z, b.z);\n    result.w = f'
            'minf(a.w, b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_int',
        c_source=(
            'static inline int32_t __btrc_gpu_min_int(int32_t a, int32_t b) {\n    int'
            '32_t result;\n    result = a < b ? a : b;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_uint',
        c_source=(
            'static inline uint32_t __btrc_gpu_min_uint(uint32_t a, uint32_t b) {\n   '
            ' uint32_t result;\n    result = a < b ? a : b;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_min_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = a.x < b.x ? a.x : b.x;\n    result.y'
            ' = a.y < b.y ? a.y : b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_min_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = a.x < b.x ? a.x : b.x;\n    result.y'
            ' = a.y < b.y ? a.y : b.y;\n    result.z = a.z < b.z ? a.z : b.z;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_min_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = a.x < b.x ? a.x : b.x;\n    result.y'
            ' = a.y < b.y ? a.y : b.y;\n    result.z = a.z < b.z ? a.z : b.z;\n    resu'
            'lt.w = a.w < b.w ? a.w : b.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_min_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x < b.x ? a.x : b.x;\n    res'
            'ult.y = a.y < b.y ? a.y : b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_min_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x < b.x ? a.x : b.x;\n    res'
            'ult.y = a.y < b.y ? a.y : b.y;\n    result.z = a.z < b.z ? a.z : b.z;\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_min_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_min_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x < b.x ? a.x : b.x;\n    res'
            'ult.y = a.y < b.y ? a.y : b.y;\n    result.z = a.z < b.z ? a.z : b.z;\n   '
            ' result.w = a.w < b.w ? a.w : b.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_float',
        c_source=(
            'static inline float __btrc_gpu_max_float(float a, float b) {\n    float r'
            'esult;\n    result = fmaxf(a, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_max_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = fmaxf(a.x, b.x);\n    resu'
            'lt.y = fmaxf(a.y, b.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_max_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = fmaxf(a.x, b.x);\n    resu'
            'lt.y = fmaxf(a.y, b.y);\n    result.z = fmaxf(a.z, b.z);\n    return resul'
            't;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_max_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = fmaxf(a.x, b.x);\n    resu'
            'lt.y = fmaxf(a.y, b.y);\n    result.z = fmaxf(a.z, b.z);\n    result.w = f'
            'maxf(a.w, b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_int',
        c_source=(
            'static inline int32_t __btrc_gpu_max_int(int32_t a, int32_t b) {\n    int'
            '32_t result;\n    result = a > b ? a : b;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_uint',
        c_source=(
            'static inline uint32_t __btrc_gpu_max_uint(uint32_t a, uint32_t b) {\n   '
            ' uint32_t result;\n    result = a > b ? a : b;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_max_Int2(btrc_Int2 a, btrc_Int2 b) {\n'
            '    btrc_Int2 result;\n    result.x = a.x > b.x ? a.x : b.x;\n    result.y'
            ' = a.y > b.y ? a.y : b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_max_Int3(btrc_Int3 a, btrc_Int3 b) {\n'
            '    btrc_Int3 result;\n    result.x = a.x > b.x ? a.x : b.x;\n    result.y'
            ' = a.y > b.y ? a.y : b.y;\n    result.z = a.z > b.z ? a.z : b.z;\n    retu'
            'rn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_max_Int4(btrc_Int4 a, btrc_Int4 b) {\n'
            '    btrc_Int4 result;\n    result.x = a.x > b.x ? a.x : b.x;\n    result.y'
            ' = a.y > b.y ? a.y : b.y;\n    result.z = a.z > b.z ? a.z : b.z;\n    resu'
            'lt.w = a.w > b.w ? a.w : b.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_max_UInt2(btrc_UInt2 a, btrc_UInt2 b'
            ') {\n    btrc_UInt2 result;\n    result.x = a.x > b.x ? a.x : b.x;\n    res'
            'ult.y = a.y > b.y ? a.y : b.y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_max_UInt3(btrc_UInt3 a, btrc_UInt3 b'
            ') {\n    btrc_UInt3 result;\n    result.x = a.x > b.x ? a.x : b.x;\n    res'
            'ult.y = a.y > b.y ? a.y : b.y;\n    result.z = a.z > b.z ? a.z : b.z;\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_max_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_max_UInt4(btrc_UInt4 a, btrc_UInt4 b'
            ') {\n    btrc_UInt4 result;\n    result.x = a.x > b.x ? a.x : b.x;\n    res'
            'ult.y = a.y > b.y ? a.y : b.y;\n    result.z = a.z > b.z ? a.z : b.z;\n   '
            ' result.w = a.w > b.w ? a.w : b.w;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_float',
        c_source=(
            'static inline float __btrc_gpu_clamp_float(float a, float b, float c) {\n'
            '    float result;\n    result = fminf(fmaxf(a, b), c);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_clamp_Float2(btrc_Float2 a, btrc_Fl'
            'oat2 b, btrc_Float2 c) {\n    btrc_Float2 result;\n    result.x = fminf(fm'
            'axf(a.x, b.x), c.x);\n    result.y = fminf(fmaxf(a.y, b.y), c.y);\n    ret'
            'urn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_clamp_Float3(btrc_Float3 a, btrc_Fl'
            'oat3 b, btrc_Float3 c) {\n    btrc_Float3 result;\n    result.x = fminf(fm'
            'axf(a.x, b.x), c.x);\n    result.y = fminf(fmaxf(a.y, b.y), c.y);\n    res'
            'ult.z = fminf(fmaxf(a.z, b.z), c.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_clamp_Float4(btrc_Float4 a, btrc_Fl'
            'oat4 b, btrc_Float4 c) {\n    btrc_Float4 result;\n    result.x = fminf(fm'
            'axf(a.x, b.x), c.x);\n    result.y = fminf(fmaxf(a.y, b.y), c.y);\n    res'
            'ult.z = fminf(fmaxf(a.z, b.z), c.z);\n    result.w = fminf(fmaxf(a.w, b.w'
            '), c.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_int',
        c_source=(
            'static inline int32_t __btrc_gpu_clamp_int(int32_t a, int32_t b, int32_t'
            ' c) {\n    int32_t result;\n    {\n        int32_t raised = a > b ? a : b;\n'
            '        result = raised < c ? raised : c;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_uint',
        c_source=(
            'static inline uint32_t __btrc_gpu_clamp_uint(uint32_t a, uint32_t b, uin'
            't32_t c) {\n    uint32_t result;\n    {\n        uint32_t raised = a > b ? '
            'a : b;\n        result = raised < c ? raised : c;\n    }\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_clamp_Int2(btrc_Int2 a, btrc_Int2 b, '
            'btrc_Int2 c) {\n    btrc_Int2 result;\n    {\n        int32_t raised = a.x '
            '> b.x ? a.x : b.x;\n        result.x = raised < c.x ? raised : c.x;\n    }'
            '\n    {\n        int32_t raised = a.y > b.y ? a.y : b.y;\n        result.y '
            '= raised < c.y ? raised : c.y;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_clamp_Int3(btrc_Int3 a, btrc_Int3 b, '
            'btrc_Int3 c) {\n    btrc_Int3 result;\n    {\n        int32_t raised = a.x '
            '> b.x ? a.x : b.x;\n        result.x = raised < c.x ? raised : c.x;\n    }'
            '\n    {\n        int32_t raised = a.y > b.y ? a.y : b.y;\n        result.y '
            '= raised < c.y ? raised : c.y;\n    }\n    {\n        int32_t raised = a.z '
            '> b.z ? a.z : b.z;\n        result.z = raised < c.z ? raised : c.z;\n    }'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_clamp_Int4(btrc_Int4 a, btrc_Int4 b, '
            'btrc_Int4 c) {\n    btrc_Int4 result;\n    {\n        int32_t raised = a.x '
            '> b.x ? a.x : b.x;\n        result.x = raised < c.x ? raised : c.x;\n    }'
            '\n    {\n        int32_t raised = a.y > b.y ? a.y : b.y;\n        result.y '
            '= raised < c.y ? raised : c.y;\n    }\n    {\n        int32_t raised = a.z '
            '> b.z ? a.z : b.z;\n        result.z = raised < c.z ? raised : c.z;\n    }'
            '\n    {\n        int32_t raised = a.w > b.w ? a.w : b.w;\n        result.w '
            '= raised < c.w ? raised : c.w;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_clamp_UInt2(btrc_UInt2 a, btrc_UInt2'
            ' b, btrc_UInt2 c) {\n    btrc_UInt2 result;\n    {\n        uint32_t raised'
            ' = a.x > b.x ? a.x : b.x;\n        result.x = raised < c.x ? raised : c.x'
            ';\n    }\n    {\n        uint32_t raised = a.y > b.y ? a.y : b.y;\n        r'
            'esult.y = raised < c.y ? raised : c.y;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_clamp_UInt3(btrc_UInt3 a, btrc_UInt3'
            ' b, btrc_UInt3 c) {\n    btrc_UInt3 result;\n    {\n        uint32_t raised'
            ' = a.x > b.x ? a.x : b.x;\n        result.x = raised < c.x ? raised : c.x'
            ';\n    }\n    {\n        uint32_t raised = a.y > b.y ? a.y : b.y;\n        r'
            'esult.y = raised < c.y ? raised : c.y;\n    }\n    {\n        uint32_t rais'
            'ed = a.z > b.z ? a.z : b.z;\n        result.z = raised < c.z ? raised : c'
            '.z;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_clamp_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_clamp_UInt4(btrc_UInt4 a, btrc_UInt4'
            ' b, btrc_UInt4 c) {\n    btrc_UInt4 result;\n    {\n        uint32_t raised'
            ' = a.x > b.x ? a.x : b.x;\n        result.x = raised < c.x ? raised : c.x'
            ';\n    }\n    {\n        uint32_t raised = a.y > b.y ? a.y : b.y;\n        r'
            'esult.y = raised < c.y ? raised : c.y;\n    }\n    {\n        uint32_t rais'
            'ed = a.z > b.z ? a.z : b.z;\n        result.z = raised < c.z ? raised : c'
            '.z;\n    }\n    {\n        uint32_t raised = a.w > b.w ? a.w : b.w;\n       '
            ' result.w = raised < c.w ? raised : c.w;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_float',
        c_source=(
            'static inline float __btrc_gpu_sign_float(float a) {\n    float result;\n '
            '   result = a > 0.0f ? 1.0f : (a < 0.0f ? -1.0f : 0.0f);\n    return resu'
            'lt;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_sign_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = a.x > 0.0f ? 1.0f : (a.x < 0.0f ? -1.0f'
            ' : 0.0f);\n    result.y = a.y > 0.0f ? 1.0f : (a.y < 0.0f ? -1.0f : 0.0f)'
            ';\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_sign_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = a.x > 0.0f ? 1.0f : (a.x < 0.0f ? -1.0f'
            ' : 0.0f);\n    result.y = a.y > 0.0f ? 1.0f : (a.y < 0.0f ? -1.0f : 0.0f)'
            ';\n    result.z = a.z > 0.0f ? 1.0f : (a.z < 0.0f ? -1.0f : 0.0f);\n    re'
            'turn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_sign_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = a.x > 0.0f ? 1.0f : (a.x < 0.0f ? -1.0f'
            ' : 0.0f);\n    result.y = a.y > 0.0f ? 1.0f : (a.y < 0.0f ? -1.0f : 0.0f)'
            ';\n    result.z = a.z > 0.0f ? 1.0f : (a.z < 0.0f ? -1.0f : 0.0f);\n    re'
            'sult.w = a.w > 0.0f ? 1.0f : (a.w < 0.0f ? -1.0f : 0.0f);\n    return res'
            'ult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_int',
        c_source=(
            'static inline int32_t __btrc_gpu_sign_int(int32_t a) {\n    int32_t resul'
            't;\n    result = a > 0 ? 1 : (a < 0 ? -1 : 0);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_sign_Int2(btrc_Int2 a) {\n    btrc_Int'
            '2 result;\n    result.x = a.x > 0 ? 1 : (a.x < 0 ? -1 : 0);\n    result.y '
            '= a.y > 0 ? 1 : (a.y < 0 ? -1 : 0);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_sign_Int3(btrc_Int3 a) {\n    btrc_Int'
            '3 result;\n    result.x = a.x > 0 ? 1 : (a.x < 0 ? -1 : 0);\n    result.y '
            '= a.y > 0 ? 1 : (a.y < 0 ? -1 : 0);\n    result.z = a.z > 0 ? 1 : (a.z < '
            '0 ? -1 : 0);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sign_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_sign_Int4(btrc_Int4 a) {\n    btrc_Int'
            '4 result;\n    result.x = a.x > 0 ? 1 : (a.x < 0 ? -1 : 0);\n    result.y '
            '= a.y > 0 ? 1 : (a.y < 0 ? -1 : 0);\n    result.z = a.z > 0 ? 1 : (a.z < '
            '0 ? -1 : 0);\n    result.w = a.w > 0 ? 1 : (a.w < 0 ? -1 : 0);\n    return'
            ' result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_floor_float',
        c_source=(
            'static inline float __btrc_gpu_floor_float(float a) {\n    float result;\n'
            '    result = floorf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_floor_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_floor_Float2(btrc_Float2 a) {\n    b'
            'trc_Float2 result;\n    result.x = floorf(a.x);\n    result.y = floorf(a.y'
            ');\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_floor_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_floor_Float3(btrc_Float3 a) {\n    b'
            'trc_Float3 result;\n    result.x = floorf(a.x);\n    result.y = floorf(a.y'
            ');\n    result.z = floorf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_floor_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_floor_Float4(btrc_Float4 a) {\n    b'
            'trc_Float4 result;\n    result.x = floorf(a.x);\n    result.y = floorf(a.y'
            ');\n    result.z = floorf(a.z);\n    result.w = floorf(a.w);\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_ceil_float',
        c_source=(
            'static inline float __btrc_gpu_ceil_float(float a) {\n    float result;\n '
            '   result = ceilf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_ceil_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_ceil_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = ceilf(a.x);\n    result.y = ceilf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_ceil_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_ceil_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = ceilf(a.x);\n    result.y = ceilf(a.y);\n'
            '    result.z = ceilf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_ceil_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_ceil_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = ceilf(a.x);\n    result.y = ceilf(a.y);\n'
            '    result.z = ceilf(a.z);\n    result.w = ceilf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_round_float',
        c_source=(
            'static inline float __btrc_gpu_round_float(float a) {\n    float result;\n'
            '    result = roundf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_round_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_round_Float2(btrc_Float2 a) {\n    b'
            'trc_Float2 result;\n    result.x = roundf(a.x);\n    result.y = roundf(a.y'
            ');\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_round_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_round_Float3(btrc_Float3 a) {\n    b'
            'trc_Float3 result;\n    result.x = roundf(a.x);\n    result.y = roundf(a.y'
            ');\n    result.z = roundf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_round_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_round_Float4(btrc_Float4 a) {\n    b'
            'trc_Float4 result;\n    result.x = roundf(a.x);\n    result.y = roundf(a.y'
            ');\n    result.z = roundf(a.z);\n    result.w = roundf(a.w);\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_trunc_float',
        c_source=(
            'static inline float __btrc_gpu_trunc_float(float a) {\n    float result;\n'
            '    result = truncf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_trunc_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_trunc_Float2(btrc_Float2 a) {\n    b'
            'trc_Float2 result;\n    result.x = truncf(a.x);\n    result.y = truncf(a.y'
            ');\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_trunc_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_trunc_Float3(btrc_Float3 a) {\n    b'
            'trc_Float3 result;\n    result.x = truncf(a.x);\n    result.y = truncf(a.y'
            ');\n    result.z = truncf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_trunc_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_trunc_Float4(btrc_Float4 a) {\n    b'
            'trc_Float4 result;\n    result.x = truncf(a.x);\n    result.y = truncf(a.y'
            ');\n    result.z = truncf(a.z);\n    result.w = truncf(a.w);\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fract_float',
        c_source=(
            'static inline float __btrc_gpu_fract_float(float a) {\n    float result;\n'
            '    {\n        float whole = floorf(a);\n        result = a - whole;\n    }'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fract_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_fract_Float2(btrc_Float2 a) {\n    b'
            'trc_Float2 result;\n    {\n        float whole = floorf(a.x);\n        resu'
            'lt.x = a.x - whole;\n    }\n    {\n        float whole = floorf(a.y);\n     '
            '   result.y = a.y - whole;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fract_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_fract_Float3(btrc_Float3 a) {\n    b'
            'trc_Float3 result;\n    {\n        float whole = floorf(a.x);\n        resu'
            'lt.x = a.x - whole;\n    }\n    {\n        float whole = floorf(a.y);\n     '
            '   result.y = a.y - whole;\n    }\n    {\n        float whole = floorf(a.z)'
            ';\n        result.z = a.z - whole;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fract_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_fract_Float4(btrc_Float4 a) {\n    b'
            'trc_Float4 result;\n    {\n        float whole = floorf(a.x);\n        resu'
            'lt.x = a.x - whole;\n    }\n    {\n        float whole = floorf(a.y);\n     '
            '   result.y = a.y - whole;\n    }\n    {\n        float whole = floorf(a.z)'
            ';\n        result.z = a.z - whole;\n    }\n    {\n        float whole = floo'
            'rf(a.w);\n        result.w = a.w - whole;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sqrt_float',
        c_source=(
            'static inline float __btrc_gpu_sqrt_float(float a) {\n    float result;\n '
            '   result = sqrtf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sqrt_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_sqrt_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = sqrtf(a.x);\n    result.y = sqrtf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sqrt_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_sqrt_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = sqrtf(a.x);\n    result.y = sqrtf(a.y);\n'
            '    result.z = sqrtf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sqrt_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_sqrt_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = sqrtf(a.x);\n    result.y = sqrtf(a.y);\n'
            '    result.z = sqrtf(a.z);\n    result.w = sqrtf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_inverseSqrt_float',
        c_source=(
            'static inline float __btrc_gpu_inverseSqrt_float(float a) {\n    float re'
            'sult;\n    {\n        float root = sqrtf(a);\n        result = 1.0f / root;'
            '\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_inverseSqrt_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_inverseSqrt_Float2(btrc_Float2 a) {'
            '\n    btrc_Float2 result;\n    {\n        float root = sqrtf(a.x);\n        '
            'result.x = 1.0f / root;\n    }\n    {\n        float root = sqrtf(a.y);\n   '
            '     result.y = 1.0f / root;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_inverseSqrt_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_inverseSqrt_Float3(btrc_Float3 a) {'
            '\n    btrc_Float3 result;\n    {\n        float root = sqrtf(a.x);\n        '
            'result.x = 1.0f / root;\n    }\n    {\n        float root = sqrtf(a.y);\n   '
            '     result.y = 1.0f / root;\n    }\n    {\n        float root = sqrtf(a.z)'
            ';\n        result.z = 1.0f / root;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_inverseSqrt_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_inverseSqrt_Float4(btrc_Float4 a) {'
            '\n    btrc_Float4 result;\n    {\n        float root = sqrtf(a.x);\n        '
            'result.x = 1.0f / root;\n    }\n    {\n        float root = sqrtf(a.y);\n   '
            '     result.y = 1.0f / root;\n    }\n    {\n        float root = sqrtf(a.z)'
            ';\n        result.z = 1.0f / root;\n    }\n    {\n        float root = sqrtf'
            '(a.w);\n        result.w = 1.0f / root;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp_float',
        c_source=(
            'static inline float __btrc_gpu_exp_float(float a) {\n    float result;\n  '
            '  result = expf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_exp_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = expf(a.x);\n    result.y = expf(a.y);\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_exp_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = expf(a.x);\n    result.y = expf(a.y);\n   '
            ' result.z = expf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_exp_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = expf(a.x);\n    result.y = expf(a.y);\n   '
            ' result.z = expf(a.z);\n    result.w = expf(a.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp2_float',
        c_source=(
            'static inline float __btrc_gpu_exp2_float(float a) {\n    float result;\n '
            '   result = exp2f(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp2_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_exp2_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = exp2f(a.x);\n    result.y = exp2f(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp2_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_exp2_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = exp2f(a.x);\n    result.y = exp2f(a.y);\n'
            '    result.z = exp2f(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_exp2_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_exp2_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = exp2f(a.x);\n    result.y = exp2f(a.y);\n'
            '    result.z = exp2f(a.z);\n    result.w = exp2f(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log_float',
        c_source=(
            'static inline float __btrc_gpu_log_float(float a) {\n    float result;\n  '
            '  result = logf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_log_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = logf(a.x);\n    result.y = logf(a.y);\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_log_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = logf(a.x);\n    result.y = logf(a.y);\n   '
            ' result.z = logf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_log_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = logf(a.x);\n    result.y = logf(a.y);\n   '
            ' result.z = logf(a.z);\n    result.w = logf(a.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log2_float',
        c_source=(
            'static inline float __btrc_gpu_log2_float(float a) {\n    float result;\n '
            '   result = log2f(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log2_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_log2_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = log2f(a.x);\n    result.y = log2f(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log2_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_log2_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = log2f(a.x);\n    result.y = log2f(a.y);\n'
            '    result.z = log2f(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_log2_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_log2_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = log2f(a.x);\n    result.y = log2f(a.y);\n'
            '    result.z = log2f(a.z);\n    result.w = log2f(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_pow_float',
        c_source=(
            'static inline float __btrc_gpu_pow_float(float a, float b) {\n    float r'
            'esult;\n    result = powf(a, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_pow_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_pow_Float2(btrc_Float2 a, btrc_Floa'
            't2 b) {\n    btrc_Float2 result;\n    result.x = powf(a.x, b.x);\n    resul'
            't.y = powf(a.y, b.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_pow_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_pow_Float3(btrc_Float3 a, btrc_Floa'
            't3 b) {\n    btrc_Float3 result;\n    result.x = powf(a.x, b.x);\n    resul'
            't.y = powf(a.y, b.y);\n    result.z = powf(a.z, b.z);\n    return result;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_pow_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_pow_Float4(btrc_Float4 a, btrc_Floa'
            't4 b) {\n    btrc_Float4 result;\n    result.x = powf(a.x, b.x);\n    resul'
            't.y = powf(a.y, b.y);\n    result.z = powf(a.z, b.z);\n    result.w = powf'
            '(a.w, b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sin_float',
        c_source=(
            'static inline float __btrc_gpu_sin_float(float a) {\n    float result;\n  '
            '  result = sinf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sin_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_sin_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = sinf(a.x);\n    result.y = sinf(a.y);\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sin_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_sin_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = sinf(a.x);\n    result.y = sinf(a.y);\n   '
            ' result.z = sinf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sin_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_sin_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = sinf(a.x);\n    result.y = sinf(a.y);\n   '
            ' result.z = sinf(a.z);\n    result.w = sinf(a.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cos_float',
        c_source=(
            'static inline float __btrc_gpu_cos_float(float a) {\n    float result;\n  '
            '  result = cosf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cos_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_cos_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = cosf(a.x);\n    result.y = cosf(a.y);\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cos_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_cos_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = cosf(a.x);\n    result.y = cosf(a.y);\n   '
            ' result.z = cosf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cos_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_cos_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = cosf(a.x);\n    result.y = cosf(a.y);\n   '
            ' result.z = cosf(a.z);\n    result.w = cosf(a.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tan_float',
        c_source=(
            'static inline float __btrc_gpu_tan_float(float a) {\n    float result;\n  '
            '  result = tanf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tan_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_tan_Float2(btrc_Float2 a) {\n    btr'
            'c_Float2 result;\n    result.x = tanf(a.x);\n    result.y = tanf(a.y);\n   '
            ' return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tan_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_tan_Float3(btrc_Float3 a) {\n    btr'
            'c_Float3 result;\n    result.x = tanf(a.x);\n    result.y = tanf(a.y);\n   '
            ' result.z = tanf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tan_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_tan_Float4(btrc_Float4 a) {\n    btr'
            'c_Float4 result;\n    result.x = tanf(a.x);\n    result.y = tanf(a.y);\n   '
            ' result.z = tanf(a.z);\n    result.w = tanf(a.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_asin_float',
        c_source=(
            'static inline float __btrc_gpu_asin_float(float a) {\n    float result;\n '
            '   result = asinf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_asin_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_asin_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = asinf(a.x);\n    result.y = asinf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_asin_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_asin_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = asinf(a.x);\n    result.y = asinf(a.y);\n'
            '    result.z = asinf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_asin_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_asin_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = asinf(a.x);\n    result.y = asinf(a.y);\n'
            '    result.z = asinf(a.z);\n    result.w = asinf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_acos_float',
        c_source=(
            'static inline float __btrc_gpu_acos_float(float a) {\n    float result;\n '
            '   result = acosf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_acos_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_acos_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = acosf(a.x);\n    result.y = acosf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_acos_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_acos_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = acosf(a.x);\n    result.y = acosf(a.y);\n'
            '    result.z = acosf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_acos_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_acos_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = acosf(a.x);\n    result.y = acosf(a.y);\n'
            '    result.z = acosf(a.z);\n    result.w = acosf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan_float',
        c_source=(
            'static inline float __btrc_gpu_atan_float(float a) {\n    float result;\n '
            '   result = atanf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_atan_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = atanf(a.x);\n    result.y = atanf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_atan_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = atanf(a.x);\n    result.y = atanf(a.y);\n'
            '    result.z = atanf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_atan_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = atanf(a.x);\n    result.y = atanf(a.y);\n'
            '    result.z = atanf(a.z);\n    result.w = atanf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan2_float',
        c_source=(
            'static inline float __btrc_gpu_atan2_float(float a, float b) {\n    float'
            ' result;\n    result = atan2f(a, b);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan2_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_atan2_Float2(btrc_Float2 a, btrc_Fl'
            'oat2 b) {\n    btrc_Float2 result;\n    result.x = atan2f(a.x, b.x);\n    r'
            'esult.y = atan2f(a.y, b.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan2_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_atan2_Float3(btrc_Float3 a, btrc_Fl'
            'oat3 b) {\n    btrc_Float3 result;\n    result.x = atan2f(a.x, b.x);\n    r'
            'esult.y = atan2f(a.y, b.y);\n    result.z = atan2f(a.z, b.z);\n    return '
            'result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_atan2_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_atan2_Float4(btrc_Float4 a, btrc_Fl'
            'oat4 b) {\n    btrc_Float4 result;\n    result.x = atan2f(a.x, b.x);\n    r'
            'esult.y = atan2f(a.y, b.y);\n    result.z = atan2f(a.z, b.z);\n    result.'
            'w = atan2f(a.w, b.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sinh_float',
        c_source=(
            'static inline float __btrc_gpu_sinh_float(float a) {\n    float result;\n '
            '   result = sinhf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sinh_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_sinh_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = sinhf(a.x);\n    result.y = sinhf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sinh_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_sinh_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = sinhf(a.x);\n    result.y = sinhf(a.y);\n'
            '    result.z = sinhf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_sinh_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_sinh_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = sinhf(a.x);\n    result.y = sinhf(a.y);\n'
            '    result.z = sinhf(a.z);\n    result.w = sinhf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cosh_float',
        c_source=(
            'static inline float __btrc_gpu_cosh_float(float a) {\n    float result;\n '
            '   result = coshf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cosh_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_cosh_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = coshf(a.x);\n    result.y = coshf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cosh_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_cosh_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = coshf(a.x);\n    result.y = coshf(a.y);\n'
            '    result.z = coshf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cosh_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_cosh_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = coshf(a.x);\n    result.y = coshf(a.y);\n'
            '    result.z = coshf(a.z);\n    result.w = coshf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tanh_float',
        c_source=(
            'static inline float __btrc_gpu_tanh_float(float a) {\n    float result;\n '
            '   result = tanhf(a);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tanh_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_tanh_Float2(btrc_Float2 a) {\n    bt'
            'rc_Float2 result;\n    result.x = tanhf(a.x);\n    result.y = tanhf(a.y);\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tanh_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_tanh_Float3(btrc_Float3 a) {\n    bt'
            'rc_Float3 result;\n    result.x = tanhf(a.x);\n    result.y = tanhf(a.y);\n'
            '    result.z = tanhf(a.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_tanh_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_tanh_Float4(btrc_Float4 a) {\n    bt'
            'rc_Float4 result;\n    result.x = tanhf(a.x);\n    result.y = tanhf(a.y);\n'
            '    result.z = tanhf(a.z);\n    result.w = tanhf(a.w);\n    return result;'
            '\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_saturate_float',
        c_source=(
            'static inline float __btrc_gpu_saturate_float(float a) {\n    float resul'
            't;\n    result = fminf(fmaxf(a, 0.0f), 1.0f);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_saturate_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_saturate_Float2(btrc_Float2 a) {\n  '
            '  btrc_Float2 result;\n    result.x = fminf(fmaxf(a.x, 0.0f), 1.0f);\n    '
            'result.y = fminf(fmaxf(a.y, 0.0f), 1.0f);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_saturate_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_saturate_Float3(btrc_Float3 a) {\n  '
            '  btrc_Float3 result;\n    result.x = fminf(fmaxf(a.x, 0.0f), 1.0f);\n    '
            'result.y = fminf(fmaxf(a.y, 0.0f), 1.0f);\n    result.z = fminf(fmaxf(a.z'
            ', 0.0f), 1.0f);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_saturate_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_saturate_Float4(btrc_Float4 a) {\n  '
            '  btrc_Float4 result;\n    result.x = fminf(fmaxf(a.x, 0.0f), 1.0f);\n    '
            'result.y = fminf(fmaxf(a.y, 0.0f), 1.0f);\n    result.z = fminf(fmaxf(a.z'
            ', 0.0f), 1.0f);\n    result.w = fminf(fmaxf(a.w, 0.0f), 1.0f);\n    return'
            ' result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mix_float',
        c_source=(
            'static inline float __btrc_gpu_mix_float(float a, float b, float c) {\n  '
            '  float result;\n    {\n        float span = b - a;\n        float scaled ='
            ' span * c;\n        result = a + scaled;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mix_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_mix_Float2(btrc_Float2 a, btrc_Floa'
            't2 b, btrc_Float2 c) {\n    btrc_Float2 result;\n    {\n        float span '
            '= b.x - a.x;\n        float scaled = span * c.x;\n        result.x = a.x +'
            ' scaled;\n    }\n    {\n        float span = b.y - a.y;\n        float scale'
            'd = span * c.y;\n        result.y = a.y + scaled;\n    }\n    return result'
            ';\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mix_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_mix_Float3(btrc_Float3 a, btrc_Floa'
            't3 b, btrc_Float3 c) {\n    btrc_Float3 result;\n    {\n        float span '
            '= b.x - a.x;\n        float scaled = span * c.x;\n        result.x = a.x +'
            ' scaled;\n    }\n    {\n        float span = b.y - a.y;\n        float scale'
            'd = span * c.y;\n        result.y = a.y + scaled;\n    }\n    {\n        flo'
            'at span = b.z - a.z;\n        float scaled = span * c.z;\n        result.z'
            ' = a.z + scaled;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_mix_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_mix_Float4(btrc_Float4 a, btrc_Floa'
            't4 b, btrc_Float4 c) {\n    btrc_Float4 result;\n    {\n        float span '
            '= b.x - a.x;\n        float scaled = span * c.x;\n        result.x = a.x +'
            ' scaled;\n    }\n    {\n        float span = b.y - a.y;\n        float scale'
            'd = span * c.y;\n        result.y = a.y + scaled;\n    }\n    {\n        flo'
            'at span = b.z - a.z;\n        float scaled = span * c.z;\n        result.z'
            ' = a.z + scaled;\n    }\n    {\n        float span = b.w - a.w;\n        flo'
            'at scaled = span * c.w;\n        result.w = a.w + scaled;\n    }\n    retur'
            'n result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_step_float',
        c_source=(
            'static inline float __btrc_gpu_step_float(float a, float b) {\n    float '
            'result;\n    result = b < a ? 0.0f : 1.0f;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_step_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_step_Float2(btrc_Float2 a, btrc_Flo'
            'at2 b) {\n    btrc_Float2 result;\n    result.x = b.x < a.x ? 0.0f : 1.0f;'
            '\n    result.y = b.y < a.y ? 0.0f : 1.0f;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_step_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_step_Float3(btrc_Float3 a, btrc_Flo'
            'at3 b) {\n    btrc_Float3 result;\n    result.x = b.x < a.x ? 0.0f : 1.0f;'
            '\n    result.y = b.y < a.y ? 0.0f : 1.0f;\n    result.z = b.z < a.z ? 0.0f'
            ' : 1.0f;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_step_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_step_Float4(btrc_Float4 a, btrc_Flo'
            'at4 b) {\n    btrc_Float4 result;\n    result.x = b.x < a.x ? 0.0f : 1.0f;'
            '\n    result.y = b.y < a.y ? 0.0f : 1.0f;\n    result.z = b.z < a.z ? 0.0f'
            ' : 1.0f;\n    result.w = b.w < a.w ? 0.0f : 1.0f;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_smoothstep_float',
        c_source=(
            'static inline float __btrc_gpu_smoothstep_float(float a, float b, float '
            'c) {\n    float result;\n    {\n        float offset = c - a;\n        float'
            ' width = b - a;\n        float ratio = offset / width;\n        float t = '
            'fminf(fmaxf(ratio, 0.0f), 1.0f);\n        float twice = 2.0f * t;\n       '
            ' float rest = 3.0f - twice;\n        float square = t * t;\n        result'
            ' = square * rest;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_smoothstep_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_smoothstep_Float2(btrc_Float2 a, bt'
            'rc_Float2 b, btrc_Float2 c) {\n    btrc_Float2 result;\n    {\n        floa'
            't offset = c.x - a.x;\n        float width = b.x - a.x;\n        float rat'
            'io = offset / width;\n        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);\n'
            '        float twice = 2.0f * t;\n        float rest = 3.0f - twice;\n     '
            '   float square = t * t;\n        result.x = square * rest;\n    }\n    {\n '
            '       float offset = c.y - a.y;\n        float width = b.y - a.y;\n      '
            '  float ratio = offset / width;\n        float t = fminf(fmaxf(ratio, 0.0'
            'f), 1.0f);\n        float twice = 2.0f * t;\n        float rest = 3.0f - t'
            'wice;\n        float square = t * t;\n        result.y = square * rest;\n  '
            '  }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_smoothstep_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_smoothstep_Float3(btrc_Float3 a, bt'
            'rc_Float3 b, btrc_Float3 c) {\n    btrc_Float3 result;\n    {\n        floa'
            't offset = c.x - a.x;\n        float width = b.x - a.x;\n        float rat'
            'io = offset / width;\n        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);\n'
            '        float twice = 2.0f * t;\n        float rest = 3.0f - twice;\n     '
            '   float square = t * t;\n        result.x = square * rest;\n    }\n    {\n '
            '       float offset = c.y - a.y;\n        float width = b.y - a.y;\n      '
            '  float ratio = offset / width;\n        float t = fminf(fmaxf(ratio, 0.0'
            'f), 1.0f);\n        float twice = 2.0f * t;\n        float rest = 3.0f - t'
            'wice;\n        float square = t * t;\n        result.y = square * rest;\n  '
            '  }\n    {\n        float offset = c.z - a.z;\n        float width = b.z - '
            'a.z;\n        float ratio = offset / width;\n        float t = fminf(fmaxf'
            '(ratio, 0.0f), 1.0f);\n        float twice = 2.0f * t;\n        float rest'
            ' = 3.0f - twice;\n        float square = t * t;\n        result.z = square'
            ' * rest;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_smoothstep_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_smoothstep_Float4(btrc_Float4 a, bt'
            'rc_Float4 b, btrc_Float4 c) {\n    btrc_Float4 result;\n    {\n        floa'
            't offset = c.x - a.x;\n        float width = b.x - a.x;\n        float rat'
            'io = offset / width;\n        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);\n'
            '        float twice = 2.0f * t;\n        float rest = 3.0f - twice;\n     '
            '   float square = t * t;\n        result.x = square * rest;\n    }\n    {\n '
            '       float offset = c.y - a.y;\n        float width = b.y - a.y;\n      '
            '  float ratio = offset / width;\n        float t = fminf(fmaxf(ratio, 0.0'
            'f), 1.0f);\n        float twice = 2.0f * t;\n        float rest = 3.0f - t'
            'wice;\n        float square = t * t;\n        result.y = square * rest;\n  '
            '  }\n    {\n        float offset = c.z - a.z;\n        float width = b.z - '
            'a.z;\n        float ratio = offset / width;\n        float t = fminf(fmaxf'
            '(ratio, 0.0f), 1.0f);\n        float twice = 2.0f * t;\n        float rest'
            ' = 3.0f - twice;\n        float square = t * t;\n        result.z = square'
            ' * rest;\n    }\n    {\n        float offset = c.w - a.w;\n        float wid'
            'th = b.w - a.w;\n        float ratio = offset / width;\n        float t = '
            'fminf(fmaxf(ratio, 0.0f), 1.0f);\n        float twice = 2.0f * t;\n       '
            ' float rest = 3.0f - twice;\n        float square = t * t;\n        result'
            '.w = square * rest;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fma_float',
        c_source=(
            'static inline float __btrc_gpu_fma_float(float a, float b, float c) {\n  '
            '  float result;\n    result = fmaf(a, b, c);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fma_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_fma_Float2(btrc_Float2 a, btrc_Floa'
            't2 b, btrc_Float2 c) {\n    btrc_Float2 result;\n    result.x = fmaf(a.x, '
            'b.x, c.x);\n    result.y = fmaf(a.y, b.y, c.y);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fma_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_fma_Float3(btrc_Float3 a, btrc_Floa'
            't3 b, btrc_Float3 c) {\n    btrc_Float3 result;\n    result.x = fmaf(a.x, '
            'b.x, c.x);\n    result.y = fmaf(a.y, b.y, c.y);\n    result.z = fmaf(a.z, '
            'b.z, c.z);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_fma_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_fma_Float4(btrc_Float4 a, btrc_Floa'
            't4 b, btrc_Float4 c) {\n    btrc_Float4 result;\n    result.x = fmaf(a.x, '
            'b.x, c.x);\n    result.y = fmaf(a.y, b.y, c.y);\n    result.z = fmaf(a.z, '
            'b.z, c.z);\n    result.w = fmaf(a.w, b.w, c.w);\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_int',
        c_source=(
            'static inline int32_t __btrc_gpu_countOneBits_int(int32_t a) {\n    int32'
            '_t result;\n    {\n        uint32_t bits = (uint32_t)a;\n        uint32_t c'
            'ount = 0u;\n        while (bits != 0u) {\n            count += bits & 1u;\n'
            '            bits >>= 1;\n        }\n        result = (int32_t)count;\n    }'
            '\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_uint',
        c_source=(
            'static inline uint32_t __btrc_gpu_countOneBits_uint(uint32_t a) {\n    ui'
            'nt32_t result;\n    {\n        uint32_t bits = (uint32_t)a;\n        uint32'
            '_t count = 0u;\n        while (bits != 0u) {\n            count += bits & '
            '1u;\n            bits >>= 1;\n        }\n        result = (uint32_t)count;\n'
            '    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_countOneBits_Int2(btrc_Int2 a) {\n    '
            'btrc_Int2 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n        u'
            'int32_t count = 0u;\n        while (bits != 0u) {\n            count += bi'
            'ts & 1u;\n            bits >>= 1;\n        }\n        result.x = (int32_t)c'
            'ount;\n    }\n    {\n        uint32_t bits = (uint32_t)a.y;\n        uint32_'
            't count = 0u;\n        while (bits != 0u) {\n            count += bits & 1'
            'u;\n            bits >>= 1;\n        }\n        result.y = (int32_t)count;\n'
            '    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_countOneBits_Int3(btrc_Int3 a) {\n    '
            'btrc_Int3 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n        u'
            'int32_t count = 0u;\n        while (bits != 0u) {\n            count += bi'
            'ts & 1u;\n            bits >>= 1;\n        }\n        result.x = (int32_t)c'
            'ount;\n    }\n    {\n        uint32_t bits = (uint32_t)a.y;\n        uint32_'
            't count = 0u;\n        while (bits != 0u) {\n            count += bits & 1'
            'u;\n            bits >>= 1;\n        }\n        result.y = (int32_t)count;\n'
            '    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n        uint32_t coun'
            't = 0u;\n        while (bits != 0u) {\n            count += bits & 1u;\n   '
            '         bits >>= 1;\n        }\n        result.z = (int32_t)count;\n    }\n'
            '    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_countOneBits_Int4(btrc_Int4 a) {\n    '
            'btrc_Int4 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n        u'
            'int32_t count = 0u;\n        while (bits != 0u) {\n            count += bi'
            'ts & 1u;\n            bits >>= 1;\n        }\n        result.x = (int32_t)c'
            'ount;\n    }\n    {\n        uint32_t bits = (uint32_t)a.y;\n        uint32_'
            't count = 0u;\n        while (bits != 0u) {\n            count += bits & 1'
            'u;\n            bits >>= 1;\n        }\n        result.y = (int32_t)count;\n'
            '    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n        uint32_t coun'
            't = 0u;\n        while (bits != 0u) {\n            count += bits & 1u;\n   '
            '         bits >>= 1;\n        }\n        result.z = (int32_t)count;\n    }\n'
            '    {\n        uint32_t bits = (uint32_t)a.w;\n        uint32_t count = 0u'
            ';\n        while (bits != 0u) {\n            count += bits & 1u;\n         '
            '   bits >>= 1;\n        }\n        result.w = (int32_t)count;\n    }\n    re'
            'turn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_countOneBits_UInt2(btrc_UInt2 a) {\n '
            '   btrc_UInt2 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n     '
            '   uint32_t count = 0u;\n        while (bits != 0u) {\n            count +'
            '= bits & 1u;\n            bits >>= 1;\n        }\n        result.x = (uint3'
            '2_t)count;\n    }\n    {\n        uint32_t bits = (uint32_t)a.y;\n        ui'
            'nt32_t count = 0u;\n        while (bits != 0u) {\n            count += bit'
            's & 1u;\n            bits >>= 1;\n        }\n        result.y = (uint32_t)c'
            'ount;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_countOneBits_UInt3(btrc_UInt3 a) {\n '
            '   btrc_UInt3 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n     '
            '   uint32_t count = 0u;\n        while (bits != 0u) {\n            count +'
            '= bits & 1u;\n            bits >>= 1;\n        }\n        result.x = (uint3'
            '2_t)count;\n    }\n    {\n        uint32_t bits = (uint32_t)a.y;\n        ui'
            'nt32_t count = 0u;\n        while (bits != 0u) {\n            count += bit'
            's & 1u;\n            bits >>= 1;\n        }\n        result.y = (uint32_t)c'
            'ount;\n    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n        uint32_'
            't count = 0u;\n        while (bits != 0u) {\n            count += bits & 1'
            'u;\n            bits >>= 1;\n        }\n        result.z = (uint32_t)count;'
            '\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_countOneBits_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_countOneBits_UInt4(btrc_UInt4 a) {\n '
            '   btrc_UInt4 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n     '
            '   uint32_t count = 0u;\n        while (bits != 0u) {\n            count +'
            '= bits & 1u;\n            bits >>= 1;\n        }\n        result.x = (uint3'
            '2_t)count;\n    }\n    {\n        uint32_t bits = (uint32_t)a.y;\n        ui'
            'nt32_t count = 0u;\n        while (bits != 0u) {\n            count += bit'
            's & 1u;\n            bits >>= 1;\n        }\n        result.y = (uint32_t)c'
            'ount;\n    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n        uint32_'
            't count = 0u;\n        while (bits != 0u) {\n            count += bits & 1'
            'u;\n            bits >>= 1;\n        }\n        result.z = (uint32_t)count;'
            '\n    }\n    {\n        uint32_t bits = (uint32_t)a.w;\n        uint32_t cou'
            'nt = 0u;\n        while (bits != 0u) {\n            count += bits & 1u;\n  '
            '          bits >>= 1;\n        }\n        result.w = (uint32_t)count;\n    '
            '}\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_int',
        c_source=(
            'static inline int32_t __btrc_gpu_reverseBits_int(int32_t a) {\n    int32_'
            't result;\n    {\n        uint32_t bits = (uint32_t)a;\n        uint32_t re'
            'versed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n            re'
            'versed = (reversed << 1) | (bits & 1u);\n            bits >>= 1;\n        '
            '}\n        result = (int32_t)reversed;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_uint',
        c_source=(
            'static inline uint32_t __btrc_gpu_reverseBits_uint(uint32_t a) {\n    uin'
            't32_t result;\n    {\n        uint32_t bits = (uint32_t)a;\n        uint32_'
            't reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n          '
            '  reversed = (reversed << 1) | (bits & 1u);\n            bits >>= 1;\n    '
            '    }\n        result = (uint32_t)reversed;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_Int2',
        c_source=(
            'static inline btrc_Int2 __btrc_gpu_reverseBits_Int2(btrc_Int2 a) {\n    b'
            'trc_Int2 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n        ui'
            'nt32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n     '
            '       reversed = (reversed << 1) | (bits & 1u);\n            bits >>= 1;'
            '\n        }\n        result.x = (int32_t)reversed;\n    }\n    {\n        uin'
            't32_t bits = (uint32_t)a.y;\n        uint32_t reversed = 0u;\n        for '
            '(int bit = 0; bit < 32; bit++) {\n            reversed = (reversed << 1) '
            '| (bits & 1u);\n            bits >>= 1;\n        }\n        result.y = (int'
            '32_t)reversed;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_Int3',
        c_source=(
            'static inline btrc_Int3 __btrc_gpu_reverseBits_Int3(btrc_Int3 a) {\n    b'
            'trc_Int3 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n        ui'
            'nt32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n     '
            '       reversed = (reversed << 1) | (bits & 1u);\n            bits >>= 1;'
            '\n        }\n        result.x = (int32_t)reversed;\n    }\n    {\n        uin'
            't32_t bits = (uint32_t)a.y;\n        uint32_t reversed = 0u;\n        for '
            '(int bit = 0; bit < 32; bit++) {\n            reversed = (reversed << 1) '
            '| (bits & 1u);\n            bits >>= 1;\n        }\n        result.y = (int'
            '32_t)reversed;\n    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n      '
            '  uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n '
            '           reversed = (reversed << 1) | (bits & 1u);\n            bits >>'
            '= 1;\n        }\n        result.z = (int32_t)reversed;\n    }\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_Int4',
        c_source=(
            'static inline btrc_Int4 __btrc_gpu_reverseBits_Int4(btrc_Int4 a) {\n    b'
            'trc_Int4 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n        ui'
            'nt32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n     '
            '       reversed = (reversed << 1) | (bits & 1u);\n            bits >>= 1;'
            '\n        }\n        result.x = (int32_t)reversed;\n    }\n    {\n        uin'
            't32_t bits = (uint32_t)a.y;\n        uint32_t reversed = 0u;\n        for '
            '(int bit = 0; bit < 32; bit++) {\n            reversed = (reversed << 1) '
            '| (bits & 1u);\n            bits >>= 1;\n        }\n        result.y = (int'
            '32_t)reversed;\n    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n      '
            '  uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n '
            '           reversed = (reversed << 1) | (bits & 1u);\n            bits >>'
            '= 1;\n        }\n        result.z = (int32_t)reversed;\n    }\n    {\n       '
            ' uint32_t bits = (uint32_t)a.w;\n        uint32_t reversed = 0u;\n        '
            'for (int bit = 0; bit < 32; bit++) {\n            reversed = (reversed <<'
            ' 1) | (bits & 1u);\n            bits >>= 1;\n        }\n        result.w = '
            '(int32_t)reversed;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_UInt2',
        c_source=(
            'static inline btrc_UInt2 __btrc_gpu_reverseBits_UInt2(btrc_UInt2 a) {\n  '
            '  btrc_UInt2 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n      '
            '  uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n '
            '           reversed = (reversed << 1) | (bits & 1u);\n            bits >>'
            '= 1;\n        }\n        result.x = (uint32_t)reversed;\n    }\n    {\n      '
            '  uint32_t bits = (uint32_t)a.y;\n        uint32_t reversed = 0u;\n       '
            ' for (int bit = 0; bit < 32; bit++) {\n            reversed = (reversed <'
            '< 1) | (bits & 1u);\n            bits >>= 1;\n        }\n        result.y ='
            ' (uint32_t)reversed;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_UInt3',
        c_source=(
            'static inline btrc_UInt3 __btrc_gpu_reverseBits_UInt3(btrc_UInt3 a) {\n  '
            '  btrc_UInt3 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n      '
            '  uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n '
            '           reversed = (reversed << 1) | (bits & 1u);\n            bits >>'
            '= 1;\n        }\n        result.x = (uint32_t)reversed;\n    }\n    {\n      '
            '  uint32_t bits = (uint32_t)a.y;\n        uint32_t reversed = 0u;\n       '
            ' for (int bit = 0; bit < 32; bit++) {\n            reversed = (reversed <'
            '< 1) | (bits & 1u);\n            bits >>= 1;\n        }\n        result.y ='
            ' (uint32_t)reversed;\n    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n'
            '        uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit+'
            '+) {\n            reversed = (reversed << 1) | (bits & 1u);\n            b'
            'its >>= 1;\n        }\n        result.z = (uint32_t)reversed;\n    }\n    re'
            'turn result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reverseBits_UInt4',
        c_source=(
            'static inline btrc_UInt4 __btrc_gpu_reverseBits_UInt4(btrc_UInt4 a) {\n  '
            '  btrc_UInt4 result;\n    {\n        uint32_t bits = (uint32_t)a.x;\n      '
            '  uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit++) {\n '
            '           reversed = (reversed << 1) | (bits & 1u);\n            bits >>'
            '= 1;\n        }\n        result.x = (uint32_t)reversed;\n    }\n    {\n      '
            '  uint32_t bits = (uint32_t)a.y;\n        uint32_t reversed = 0u;\n       '
            ' for (int bit = 0; bit < 32; bit++) {\n            reversed = (reversed <'
            '< 1) | (bits & 1u);\n            bits >>= 1;\n        }\n        result.y ='
            ' (uint32_t)reversed;\n    }\n    {\n        uint32_t bits = (uint32_t)a.z;\n'
            '        uint32_t reversed = 0u;\n        for (int bit = 0; bit < 32; bit+'
            '+) {\n            reversed = (reversed << 1) | (bits & 1u);\n            b'
            'its >>= 1;\n        }\n        result.z = (uint32_t)reversed;\n    }\n    {\n'
            '        uint32_t bits = (uint32_t)a.w;\n        uint32_t reversed = 0u;\n '
            '       for (int bit = 0; bit < 32; bit++) {\n            reversed = (reve'
            'rsed << 1) | (bits & 1u);\n            bits >>= 1;\n        }\n        resu'
            'lt.w = (uint32_t)reversed;\n    }\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_dot_float',
        c_source=(
            'static inline float __btrc_gpu_dot_float(float a, float b) {\n    float r'
            'esult;\n    result = a * b;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_length_float',
        c_source=(
            'static inline float __btrc_gpu_length_float(float a) {\n    return fabsf('
            'a);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_distance_float',
        c_source=(
            'static inline float __btrc_gpu_distance_float(float a, float b) {\n    fl'
            'oat difference = a - b;\n    return fabsf(difference);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_normalize_float',
        c_source=(
            'static inline float __btrc_gpu_normalize_float(float a) {\n    return a >'
            ' 0.0f ? 1.0f : (a < 0.0f ? -1.0f : 0.0f);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reflect_float',
        c_source=(
            '/* i - 2 * n * n * i, evaluated left to right as the shader spellings ar'
            'e. */\nstatic inline float __btrc_gpu_reflect_float(float a, float b) {\n '
            '   float twice = 2.0f * b;\n    float square = twice * b;\n    float scale'
            'd = square * a;\n    return a - scaled;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_dot_Float2',
        c_source=(
            'static inline float __btrc_gpu_dot_Float2(btrc_Float2 a, btrc_Float2 b) '
            '{\n    float result;\n    float sum = a.x * b.x;\n    float product_y = a.y'
            ' * b.y;\n    sum = sum + product_y;\n    result = sum;\n    return result;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_length_Float2',
        c_source=(
            'static inline float __btrc_gpu_length_Float2(btrc_Float2 a) {\n    float '
            'squared;\n    float sum = a.x * a.x;\n    float product_y = a.y * a.y;\n   '
            ' sum = sum + product_y;\n    squared = sum;\n    return sqrtf(squared);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_distance_Float2',
        c_source=(
            'static inline float __btrc_gpu_distance_Float2(btrc_Float2 a, btrc_Float'
            '2 b) {\n    btrc_Float2 difference;\n    difference.x = a.x - b.x;\n    dif'
            'ference.y = a.y - b.y;\n    float squared;\n    float sum = difference.x *'
            ' difference.x;\n    float product_y = difference.y * difference.y;\n    su'
            'm = sum + product_y;\n    squared = sum;\n    return sqrtf(squared);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_normalize_Float2',
        c_source=(
            'static inline btrc_Float2 __btrc_gpu_normalize_Float2(btrc_Float2 a) {\n '
            '   btrc_Float2 result;\n    float squared;\n    float sum = a.x * a.x;\n   '
            ' float product_y = a.y * a.y;\n    sum = sum + product_y;\n    squared = s'
            'um;\n    float length = sqrtf(squared);\n    result.x = a.x / length;\n    '
            'result.y = a.y / length;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reflect_Float2',
        c_source=(
            '/* incident - 2 * dot(normal, incident) * normal */\nstatic inline btrc_F'
            'loat2 __btrc_gpu_reflect_Float2(btrc_Float2 a, btrc_Float2 b) {\n    btrc'
            '_Float2 result;\n    float projection;\n    float sum = b.x * a.x;\n    flo'
            'at product_y = b.y * a.y;\n    sum = sum + product_y;\n    projection = su'
            'm;\n    float twice = 2.0f * projection;\n    float offset_x = twice * b.x'
            ';\n    result.x = a.x - offset_x;\n    float offset_y = twice * b.y;\n    r'
            'esult.y = a.y - offset_y;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_dot_Float3',
        c_source=(
            'static inline float __btrc_gpu_dot_Float3(btrc_Float3 a, btrc_Float3 b) '
            '{\n    float result;\n    float sum = a.x * b.x;\n    float product_y = a.y'
            ' * b.y;\n    sum = sum + product_y;\n    float product_z = a.z * b.z;\n    '
            'sum = sum + product_z;\n    result = sum;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_length_Float3',
        c_source=(
            'static inline float __btrc_gpu_length_Float3(btrc_Float3 a) {\n    float '
            'squared;\n    float sum = a.x * a.x;\n    float product_y = a.y * a.y;\n   '
            ' sum = sum + product_y;\n    float product_z = a.z * a.z;\n    sum = sum +'
            ' product_z;\n    squared = sum;\n    return sqrtf(squared);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_distance_Float3',
        c_source=(
            'static inline float __btrc_gpu_distance_Float3(btrc_Float3 a, btrc_Float'
            '3 b) {\n    btrc_Float3 difference;\n    difference.x = a.x - b.x;\n    dif'
            'ference.y = a.y - b.y;\n    difference.z = a.z - b.z;\n    float squared;\n'
            '    float sum = difference.x * difference.x;\n    float product_y = diffe'
            'rence.y * difference.y;\n    sum = sum + product_y;\n    float product_z ='
            ' difference.z * difference.z;\n    sum = sum + product_z;\n    squared = s'
            'um;\n    return sqrtf(squared);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_normalize_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_normalize_Float3(btrc_Float3 a) {\n '
            '   btrc_Float3 result;\n    float squared;\n    float sum = a.x * a.x;\n   '
            ' float product_y = a.y * a.y;\n    sum = sum + product_y;\n    float produ'
            'ct_z = a.z * a.z;\n    sum = sum + product_z;\n    squared = sum;\n    floa'
            't length = sqrtf(squared);\n    result.x = a.x / length;\n    result.y = a'
            '.y / length;\n    result.z = a.z / length;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reflect_Float3',
        c_source=(
            '/* incident - 2 * dot(normal, incident) * normal */\nstatic inline btrc_F'
            'loat3 __btrc_gpu_reflect_Float3(btrc_Float3 a, btrc_Float3 b) {\n    btrc'
            '_Float3 result;\n    float projection;\n    float sum = b.x * a.x;\n    flo'
            'at product_y = b.y * a.y;\n    sum = sum + product_y;\n    float product_z'
            ' = b.z * a.z;\n    sum = sum + product_z;\n    projection = sum;\n    float'
            ' twice = 2.0f * projection;\n    float offset_x = twice * b.x;\n    result'
            '.x = a.x - offset_x;\n    float offset_y = twice * b.y;\n    result.y = a.'
            'y - offset_y;\n    float offset_z = twice * b.z;\n    result.z = a.z - off'
            'set_z;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_dot_Float4',
        c_source=(
            'static inline float __btrc_gpu_dot_Float4(btrc_Float4 a, btrc_Float4 b) '
            '{\n    float result;\n    float sum = a.x * b.x;\n    float product_y = a.y'
            ' * b.y;\n    sum = sum + product_y;\n    float product_z = a.z * b.z;\n    '
            'sum = sum + product_z;\n    float product_w = a.w * b.w;\n    sum = sum + '
            'product_w;\n    result = sum;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_length_Float4',
        c_source=(
            'static inline float __btrc_gpu_length_Float4(btrc_Float4 a) {\n    float '
            'squared;\n    float sum = a.x * a.x;\n    float product_y = a.y * a.y;\n   '
            ' sum = sum + product_y;\n    float product_z = a.z * a.z;\n    sum = sum +'
            ' product_z;\n    float product_w = a.w * a.w;\n    sum = sum + product_w;\n'
            '    squared = sum;\n    return sqrtf(squared);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_distance_Float4',
        c_source=(
            'static inline float __btrc_gpu_distance_Float4(btrc_Float4 a, btrc_Float'
            '4 b) {\n    btrc_Float4 difference;\n    difference.x = a.x - b.x;\n    dif'
            'ference.y = a.y - b.y;\n    difference.z = a.z - b.z;\n    difference.w = '
            'a.w - b.w;\n    float squared;\n    float sum = difference.x * difference.'
            'x;\n    float product_y = difference.y * difference.y;\n    sum = sum + pr'
            'oduct_y;\n    float product_z = difference.z * difference.z;\n    sum = su'
            'm + product_z;\n    float product_w = difference.w * difference.w;\n    su'
            'm = sum + product_w;\n    squared = sum;\n    return sqrtf(squared);\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_normalize_Float4',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_normalize_Float4(btrc_Float4 a) {\n '
            '   btrc_Float4 result;\n    float squared;\n    float sum = a.x * a.x;\n   '
            ' float product_y = a.y * a.y;\n    sum = sum + product_y;\n    float produ'
            'ct_z = a.z * a.z;\n    sum = sum + product_z;\n    float product_w = a.w *'
            ' a.w;\n    sum = sum + product_w;\n    squared = sum;\n    float length = s'
            'qrtf(squared);\n    result.x = a.x / length;\n    result.y = a.y / length;'
            '\n    result.z = a.z / length;\n    result.w = a.w / length;\n    return re'
            'sult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_reflect_Float4',
        c_source=(
            '/* incident - 2 * dot(normal, incident) * normal */\nstatic inline btrc_F'
            'loat4 __btrc_gpu_reflect_Float4(btrc_Float4 a, btrc_Float4 b) {\n    btrc'
            '_Float4 result;\n    float projection;\n    float sum = b.x * a.x;\n    flo'
            'at product_y = b.y * a.y;\n    sum = sum + product_y;\n    float product_z'
            ' = b.z * a.z;\n    sum = sum + product_z;\n    float product_w = b.w * a.w'
            ';\n    sum = sum + product_w;\n    projection = sum;\n    float twice = 2.0'
            'f * projection;\n    float offset_x = twice * b.x;\n    result.x = a.x - o'
            'ffset_x;\n    float offset_y = twice * b.y;\n    result.y = a.y - offset_y'
            ';\n    float offset_z = twice * b.z;\n    result.z = a.z - offset_z;\n    f'
            'loat offset_w = twice * b.w;\n    result.w = a.w - offset_w;\n    return r'
            'esult;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_cross_Float3',
        c_source=(
            'static inline btrc_Float3 __btrc_gpu_cross_Float3(btrc_Float3 a, btrc_Fl'
            'oat3 b) {\n    btrc_Float3 result;\n    float yz = a.y * b.z;\n    float zy'
            ' = a.z * b.y;\n    float zx = a.z * b.x;\n    float xz = a.x * b.z;\n    fl'
            'oat xy = a.x * b.y;\n    float yx = a.y * b.x;\n    result.x = yz - zy;\n  '
            '  result.y = zx - xz;\n    result.z = xy - yx;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_isNan_float',
        c_source=(
            'static inline bool __btrc_gpu_isNan_float(float a) {\n    return a != a;\n'
            '}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_isInf_float',
        c_source=(
            'static inline bool __btrc_gpu_isInf_float(float a) {\n    return fabsf(a)'
            ' > FLT_MAX;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_uintBitsToFloat_uint',
        c_source=(
            'static inline float __btrc_gpu_uintBitsToFloat_uint(uint32_t value) {\n  '
            '  float result;\n    _Static_assert(sizeof(result) == sizeof(value), "bit'
            ' reinterpretation requires a 32-bit float");\n    memcpy(&result, &value,'
            ' sizeof(result));\n    return result;\n}'
        ),
        depends_on=(),
        required_headers=('stdint.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_floatBitsToUint_float',
        c_source=(
            'static inline uint32_t __btrc_gpu_floatBitsToUint_float(float value) {\n '
            '   uint32_t result;\n    _Static_assert(sizeof(result) == sizeof(value), '
            '"bit reinterpretation requires a 32-bit float");\n    memcpy(&result, &va'
            'lue, sizeof(result));\n    return result;\n}'
        ),
        depends_on=(),
        required_headers=('stdint.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_require_element_size',
        c_source=(
            '/* A typed GPU call binds an erased IGPUBuffer only when its elements ha'
            "ve the\n * shader's size; on a mismatch the call raises its message. */\ns"
            'tatic inline void __btrc_gpu_require_element_size(int actual, int expect'
            'ed, const char* message) {\n    if (actual != expected) __btrc_error_rais'
            'e(message);\n}'
        ),
        depends_on=('__btrc_error_raise',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
        error_effect=('raise',),
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_pack4x8unorm_Float4',
        c_source=(
            'static inline uint32_t __btrc_gpu_pack4x8unorm_Float4(btrc_Float4 value)'
            ' {\n    float lanes[4] = { value.x, value.y, value.z, value.w };\n    uint'
            '32_t packed = 0u;\n    for (int i = 0; i < 4; i++) {\n        float c = la'
            'nes[i];\n        float clamped = c > 0.0f ? (c < 1.0f ? c : 1.0f) : 0.0f;'
            '\n        uint32_t byte_val = (uint32_t)floorf(clamped * 255.0f + 0.5f);\n'
            '        packed |= (byte_val & 0xFFu) << (unsigned)(i * 8);\n    }\n    ret'
            'urn packed;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('math.h', 'stdint.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='gpu',
        name='__btrc_gpu_unpack4x8unorm_uint',
        c_source=(
            'static inline btrc_Float4 __btrc_gpu_unpack4x8unorm_uint(uint32_t value)'
            ' {\n    btrc_Float4 result;\n    result.x = (float)(value & 0xFFu) / 255.0'
            'f;\n    result.y = (float)((value >> 8u) & 0xFFu) / 255.0f;\n    result.z '
            '= (float)((value >> 16u) & 0xFFu) / 255.0f;\n    result.w = (float)((valu'
            'e >> 24u) & 0xFFu) / 255.0f;\n    return result;\n}'
        ),
        depends_on=('__btrc_gpu_value_types',),
        required_headers=('stdint.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_retain_local',
        c_source=(
            '/* Non-atomic fast-path retain for acyclic objects proven thread-local b'
            'y\n * Stage 5 escape analysis. Uses relaxed load/store (compiles to plain'
            ' load,\n * add, store with no lock or atomic RMW) while keeping C11 _Atom'
            'ic soundness. */\nstatic inline int __btrc_arc_retain_local(void* object)'
            ' {\n    if (!object) return 0;\n#if defined(BTRC_SINGLE_THREADED) && defin'
            'ed(BTRC_BATCH_FAST_RUNTIME)\n    __btrc_arc_header_of(object)->rc++;\n    '
            'return 0;\n#else\n    __btrc_arc_validate_unlocked(object);\n    __btrc_arc'
            '_header* header = __btrc_arc_header_of(object);\n    if (__BTRC_AL(&heade'
            'r->state, memory_order_relaxed) != __BTRC_ARC_LIVE) {\n        fprintf(st'
            'derr, "Unhandled exception: cannot retain destroying managed object\\n");'
            '\n        exit(1);\n    }\n    int prev = __BTRC_AL(&header->rc, memory_ord'
            'er_relaxed);\n    if (prev == INT_MAX) {\n        fprintf(stderr, "btrc: r'
            'eference count overflow\\n");\n        exit(1);\n    }\n    __BTRC_AS(&heade'
            'r->rc, prev + 1, memory_order_relaxed);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_arc_validate_unlocked'),
        required_headers=('limits.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_release_acyclic_local',
        c_source=(
            '/* Non-atomic fast-path release for acyclic objects proven thread-local '
            'by\n * Stage 5 escape analysis. Avoids mutator stripe fences and atomic R'
            'MWs. */\nstatic inline int __btrc_arc_release_acyclic_local(\n        void'
            '* object, const __btrc_arc_type* type) {\n    if (!object) return 0;\n    '
            '__btrc_arc_header* header = __btrc_arc_header_of(object);\n#if defined(BT'
            'RC_SINGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    (void)type;\n'
            '    (void)__btrc_arc_type_of;\n    if (--header->rc == 0) {\n        __btr'
            'c_arc_enqueue_locked(object);\n        __btrc_arc_drain_deferred(0);\n    '
            '}\n    return 0;\n#else\n    const __btrc_arc_type* runtime_type = __btrc_a'
            'rc_type_of(object, type);\n    if (!runtime_type || !runtime_type->destro'
            'y) {\n        fprintf(stderr, "btrc: untyped managed release\\n");\n       '
            ' exit(1);\n    }\n    __btrc_arc_validate_unlocked(object);\n    if (__BTRC'
            '_AL(&header->state, memory_order_relaxed) != __BTRC_ARC_LIVE) {\n        '
            'fprintf(stderr, "btrc: release of non-live managed object\\n");\n        e'
            'xit(1);\n    }\n    int prev_rc = __BTRC_AL(&header->rc, memory_order_rela'
            'xed);\n    if (prev_rc <= 0) {\n        fprintf(stderr, "btrc: reference c'
            'ount underflow\\n");\n        exit(1);\n    }\n    __BTRC_AS(&header->rc, pr'
            'ev_rc - 1, memory_order_relaxed);\n    if (prev_rc == 1) {\n        if (__'
            'BTRC_AL(&header->edge_rc, memory_order_relaxed) != 0\n                || '
            'header->incoming != NULL) {\n            fprintf(stderr, "btrc: terminal '
            'object retained an incoming edge\\n");\n            exit(1);\n        }\n   '
            '     if (__BTRC_AL(&header->in_suspects, memory_order_relaxed)) {\n      '
            '      __btrc_arc_suspect_lock();\n            __btrc_forget_suspect(objec'
            't);\n            __btrc_arc_suspect_unlock();\n        }\n        __btrc_ar'
            'c_enqueue_locked(object);\n        __btrc_arc_drain_deferred(0);\n    }\n  '
            '  return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_arc_type_of', '__btrc_arc_validate_unlocked', '__btrc_arc_lock_state', '__btrc_forget_suspect', '__btrc_arc_deferred_state', '__btrc_arc_drain'),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_release_stack',
        c_source=(
            '/* Synchronous release for stack-promoted non-escaping acyclic objects.\n'
            ' * Never enqueues a stack address onto __btrc_tls.arc_deferred_head so t'
            'he\n * object is always destroyed before its stack frame unwinds, even wh'
            'en called\n * dynamically during an outer ARC drain or topology guard. */'
            '\nstatic inline int __btrc_arc_release_stack(\n        void* object, const'
            ' __btrc_arc_type* type) {\n    if (!object) return 0;\n#if defined(BTRC_SI'
            'NGLE_THREADED) && defined(BTRC_BATCH_FAST_RUNTIME)\n    __btrc_arc_header'
            '* header = __btrc_arc_header_of(object);\n    const __btrc_arc_type* runt'
            'ime_type = __btrc_arc_type_of(object, type);\n    header->rc--;\n    int s'
            'uppress_hook = header->suppress_hook;\n    header->suppress_hook = 0;\n   '
            ' header->state = __BTRC_ARC_DESTROYING;\n    char parked_error[sizeof __b'
            'trc_tls.error_msg];\n    int has_parked = __btrc_tls.error_pending;\n    i'
            'f (has_parked) {\n        memcpy(parked_error, __btrc_tls.error_msg, size'
            'of parked_error);\n        __btrc_tls.error_pending = 0;\n    }\n    int pr'
            'ev_draining = __btrc_tls.arc_draining;\n    if (!prev_draining) __btrc_tl'
            's.arc_draining = 1;\n    if (runtime_type->hook && !suppress_hook)\n      '
            '  (void)runtime_type->guard(runtime_type->hook, object, NULL, 0);\n    ru'
            'ntime_type->destroy(object);\n    if (__btrc_tls.error_pending)\n        _'
            '_btrc_arc_raise_unlocked(runtime_type, __btrc_tls.error_msg);\n    if (!p'
            'rev_draining) __btrc_tls.arc_draining = 0;\n    if (has_parked) {\n       '
            ' memcpy(__btrc_tls.error_msg, parked_error, sizeof parked_error);\n      '
            '  __btrc_tls.error_pending = 1;\n    }\n    if (!prev_draining && __btrc_t'
            'ls.arc_topology_depth == 0)\n        __btrc_arc_drain_deferred(0);\n    re'
            'turn 0;\n#else\n    if (__BTRC_AL(&__btrc_arc_shutdown, memory_order_acqui'
            're)) {\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n'
            '        exit(1);\n    }\n    __btrc_arc_header* header = __btrc_arc_header'
            '_of(object);\n    const __btrc_arc_type* runtime_type = __btrc_arc_type_o'
            'f(object, type);\n    if (!runtime_type || !runtime_type->destroy) {\n    '
            '    fprintf(stderr, "btrc: untyped managed release\\n");\n        exit(1);'
            '\n    }\n    __btrc_arc_validate_unlocked(object);\n    if (__BTRC_AL(&head'
            'er->state, memory_order_acquire) != __BTRC_ARC_LIVE) {\n        fprintf(s'
            'tderr, "btrc: release of non-live managed object\\n");\n        exit(1);\n '
            '   }\n#ifdef BTRC_SINGLE_THREADED\n    int prev_rc = header->rc--;\n#else\n '
            '   int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_'
            'acq_rel);\n#endif\n    if (prev_rc != 1) {\n        fprintf(stderr, prev_rc'
            ' <= 0\n                ? "btrc: reference count underflow\\n"\n            '
            '    : "btrc: stack-promoted object retained past frame exit\\n");\n       '
            ' exit(1);\n    }\n    if (__BTRC_AL(&header->edge_rc, memory_order_acquire'
            ') != 0\n            || header->incoming != NULL) {\n        fprintf(stderr'
            ', "btrc: terminal object retained an incoming edge\\n");\n        exit(1);'
            '\n    }\n    if (__BTRC_AL(&header->in_suspects, memory_order_acquire)) {\n'
            '        __btrc_arc_suspect_lock();\n        __btrc_forget_suspect(object)'
            ';\n        __btrc_arc_suspect_unlock();\n    }\n    int suppress_hook = hea'
            'der->suppress_hook;\n    header->suppress_hook = 0;\n    __BTRC_AS(&header'
            '->live_witness, NULL, memory_order_relaxed);\n    __BTRC_AS(&header->stat'
            'e, __BTRC_ARC_DESTROYING, memory_order_release);\n#ifndef BTRC_SINGLE_THR'
            'EADED\n    for (unsigned int spins = 0u; atomic_load_explicit(&header->pi'
            'n_lock, memory_order_acquire) != 0u;)\n        __btrc_arc_lock_backoff(&s'
            'pins);\n#endif\n    char parked_error[sizeof __btrc_tls.error_msg];\n    in'
            "t has_parked = __btrc_tls.error_pending;\n    parked_error[0] = '\\0';\n   "
            ' if (has_parked) {\n        memcpy(parked_error, __btrc_tls.error_msg, si'
            'zeof parked_error);\n        __btrc_tls.error_pending = 0;\n    }\n    int '
            'prev_draining = __btrc_tls.arc_draining;\n#ifndef BTRC_SINGLE_THREADED\n  '
            '  size_t stripe = 0;\n#endif\n    if (!prev_draining) {\n#ifndef BTRC_SINGL'
            'E_THREADED\n        stripe = __btrc_arc_my_stripe();\n        atomic_fetch'
            '_add_explicit(\n            &__btrc_arc_shared.stripes[stripe].drains, 1,'
            ' memory_order_relaxed);\n#endif\n        __btrc_tls.arc_draining = 1;\n    '
            '}\n    if (runtime_type->hook && !suppress_hook)\n        (void)runtime_ty'
            'pe->guard(runtime_type->hook, object, NULL, 0);\n    runtime_type->destro'
            'y(object);\n    if (__btrc_tls.error_pending)\n        __btrc_arc_raise_un'
            'locked(runtime_type, __btrc_tls.error_msg);\n    if (!prev_draining) {\n  '
            '      __btrc_tls.arc_draining = 0;\n#ifndef BTRC_SINGLE_THREADED\n        '
            'if (atomic_fetch_sub_explicit(\n                &__btrc_arc_shared.stripe'
            's[stripe].drains, 1, memory_order_release) <= 0) {\n            fprintf(s'
            'tderr, "btrc: invalid ARC drain count\\n");\n            exit(1);\n        '
            '}\n#endif\n    }\n    if (has_parked) {\n        memcpy(__btrc_tls.error_msg'
            ', parked_error, sizeof parked_error);\n        __btrc_tls.error_pending ='
            ' 1;\n    }\n    if (!prev_draining && __btrc_tls.arc_topology_depth == 0)\n'
            '        __btrc_arc_drain_deferred(0);\n    return 0;\n#endif\n}'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_arc_type_of', '__btrc_arc_validate_unlocked', '__btrc_arc_lock_state', '__btrc_arc_shutdown_state', '__btrc_arc_active_drains_state', '__btrc_arc_topology_depth_state', '__btrc_forget_suspect', '__btrc_arc_deferred_state', '__btrc_arc_drain'),
        required_headers=('stdio.h', 'stdlib.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_linux_process_thread_count',
        c_source=(
            'static int __btrc_linux_process_thread_count(void) {\n#if defined(__linux'
            '__) || defined(__ANDROID__)\n    DIR* tasks = opendir("/proc/self/task");'
            '\n    if (tasks == NULL) return -1;\n    int count = 0;\n    errno = 0;\n   '
            ' struct dirent* entry = readdir(tasks);\n    while (entry != NULL) {\n    '
            "    if (entry->d_name[0] != '.') count = count + 1;\n        errno = 0;\n "
            '       entry = readdir(tasks);\n    }\n    int read_error = errno;\n    clo'
            'sedir(tasks);\n    return read_error == 0 ? count : -1;\n#else\n    return '
            '-1;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('dirent.h', 'errno.h', 'stddef.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_apple_process_thread_count',
        c_source=(
            '#if defined(__APPLE__)\n#include <libproc.h>\n#include <sys/proc_info.h>\n#'
            'endif\nstatic int __btrc_apple_process_thread_count(void) {\n#if defined(_'
            '_APPLE__)\n    struct proc_taskinfo info;\n    int size = (int)sizeof(stru'
            'ct proc_taskinfo);\n    if ((int)proc_pidinfo(getpid(), (int)PROC_PIDTASK'
            'INFO, 0ULL, &info, size) != size)\n        return -1;\n    return (int)inf'
            'o.pti_threadnum;\n#else\n    return -1;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('unistd.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_send_nosigpipe',
        c_source=(
            'static ssize_t __btrc_posix_send_nosigpipe(int descriptor, const void* d'
            'ata, size_t count) {\n#if defined(_WIN32)\n    (void)descriptor; (void)dat'
            'a; (void)count;\n    errno = ENOSYS;\n    return (ssize_t)-1;\n#elif define'
            'd(MSG_NOSIGNAL)\n    return send(descriptor, data, count, MSG_NOSIGNAL);\n'
            '#else\n    return send(descriptor, data, count, 0);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'stddef.h', 'sys/socket.h', 'sys/types.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_descriptor_limit_bound',
        c_source=(
            'static int __btrc_posix_descriptor_limit_bound(void) {\n#if defined(_WIN3'
            '2)\n    return -1;\n#else\n    struct rlimit limit;\n    if (getrlimit(RLIMI'
            'T_NOFILE, &limit) != 0) return -1;\n    if (limit.rlim_max == RLIM_INFINI'
            'TY || limit.rlim_max > (rlim_t)1048576) return 1048576;\n    if (limit.rl'
            'im_max < (rlim_t)3) return 3;\n    return (int)limit.rlim_max;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('sys/resource.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_environ',
        c_source=(
            'static char** __btrc_posix_environ(void) {\n#if defined(_WIN32)\n    retur'
            'n NULL;\n#else\n    extern char** environ;\n    return environ;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('stddef.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_exit_code',
        c_source=(
            'static int __btrc_posix_exit_code(int raw) {\n#if defined(_WIN32)\n    ret'
            'urn raw;\n#else\n    if (raw == -1) return 127;\n    if (WIFEXITED(raw)) re'
            'turn WEXITSTATUS(raw);\n    if (WIFSIGNALED(raw)) return 128 + WTERMSIG(r'
            'aw);\n    return raw;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('sys/wait.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_terminating_signal',
        c_source=(
            'static int __btrc_posix_terminating_signal(int raw) {\n#if defined(_WIN32'
            ')\n    (void)raw;\n    return 0;\n#else\n    if (raw == -1 || !WIFSIGNALED(r'
            'aw)) return 0;\n    return WTERMSIG(raw);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('sys/wait.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_suppress_sigpipe',
        c_source=(
            'static void __btrc_posix_suppress_sigpipe(int descriptor) {\n#if defined('
            '__APPLE__)\n    if (descriptor >= 0) fcntl(descriptor, F_SETNOSIGPIPE, 1)'
            ';\n#else\n    (void)descriptor;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('fcntl.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_write_no_sigpipe',
        c_source=(
            'static ssize_t __btrc_posix_write_no_sigpipe(int descriptor, const char*'
            ' data, size_t count) {\n#if defined(_WIN32)\n    (void)descriptor; (void)d'
            'ata; (void)count;\n    errno = ENOSYS;\n    return (ssize_t)-1;\n#elif defi'
            'ned(__APPLE__)\n    return write(descriptor, data, count);\n#else\n    int '
            'pipe_signal = (int)SIGPIPE;\n    sigset_t pipe_mask;\n    sigset_t previou'
            's_mask;\n    sigset_t pending_before;\n    sigemptyset(&pipe_mask);\n    si'
            'gaddset(&pipe_mask, pipe_signal);\n    int was_pending = 0;\n    if (sigpe'
            'nding(&pending_before) == 0) {\n        was_pending = sigismember(&pendin'
            'g_before, pipe_signal) == 1 ? 1 : 0;\n    }\n    int masked = pthread_sigm'
            'ask(SIG_BLOCK, &pipe_mask, &previous_mask) == 0 ? 1 : 0;\n    ssize_t wri'
            'tten = write(descriptor, data, count);\n    int saved_errno = errno;\n    '
            'if (written < (ssize_t)0 && saved_errno == EPIPE && !was_pending) {\n    '
            '    sigset_t pending_after;\n        if (sigpending(&pending_after) == 0 '
            '&& sigismember(&pending_after, pipe_signal) == 1) {\n            int cons'
            'umed = 0;\n            sigwait(&pipe_mask, &consumed);\n        }\n    }\n  '
            '  if (masked) {\n        pthread_sigmask(SIG_SETMASK, &previous_mask, NUL'
            'L);\n    }\n    errno = saved_errno;\n    return written;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'signal.h', 'stddef.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_fopen_utf8',
        c_source=(
            '#if defined(_WIN32)\nstatic wchar_t* __btrc_utf8_to_wide_strict(const cha'
            'r* text) {\n    if (text == NULL) return NULL;\n    size_t units = 0;\n    '
            'const unsigned char* cursor = (const unsigned char*)text;\n    while (*cu'
            'rsor != 0) {\n        unsigned int c0 = *cursor;\n        if (c0 < 0x80u) '
            '{\n            units += 1;\n            cursor += 1;\n        } else if ((c'
            '0 & 0xE0u) == 0xC0u) {\n            unsigned int c1 = cursor[1];\n        '
            '    if ((c1 & 0xC0u) != 0x80u) return NULL;\n            unsigned int cp '
            '= ((c0 & 0x1Fu) << 6) | (c1 & 0x3Fu);\n            if (cp < 0x80u) return'
            ' NULL;\n            units += 1;\n            cursor += 2;\n        } else i'
            'f ((c0 & 0xF0u) == 0xE0u) {\n            unsigned int c1 = cursor[1];\n   '
            '         if ((c1 & 0xC0u) != 0x80u) return NULL;\n            unsigned in'
            't c2 = cursor[2];\n            if ((c2 & 0xC0u) != 0x80u) return NULL;\n  '
            '          unsigned int cp = ((c0 & 0x0Fu) << 12) | ((c1 & 0x3Fu) << 6) |'
            ' (c2 & 0x3Fu);\n            if (cp < 0x800u || (cp >= 0xD800u && cp <= 0x'
            'DFFFu)) return NULL;\n            units += 1;\n            cursor += 3;\n  '
            '      } else if ((c0 & 0xF8u) == 0xF0u) {\n            unsigned int c1 = '
            'cursor[1];\n            if ((c1 & 0xC0u) != 0x80u) return NULL;\n         '
            '   unsigned int c2 = cursor[2];\n            if ((c2 & 0xC0u) != 0x80u) r'
            'eturn NULL;\n            unsigned int c3 = cursor[3];\n            if ((c3'
            ' & 0xC0u) != 0x80u) return NULL;\n            unsigned int cp = ((c0 & 0x'
            '07u) << 18) | ((c1 & 0x3Fu) << 12) | ((c2 & 0x3Fu) << 6) | (c3 & 0x3Fu);'
            '\n            if (cp < 0x10000u || cp > 0x10FFFFu) return NULL;\n         '
            '   units += 2;\n            cursor += 4;\n        } else {\n            ret'
            'urn NULL;\n        }\n    }\n    wchar_t* out = (wchar_t*)malloc((units + 1'
            'u) * sizeof(wchar_t));\n    if (out == NULL) return NULL;\n    size_t pos '
            '= 0;\n    cursor = (const unsigned char*)text;\n    while (*cursor != 0) {'
            '\n        unsigned int c0 = *cursor;\n        if (c0 < 0x80u) {\n          '
            '  out[pos++] = (wchar_t)c0;\n            cursor += 1;\n        } else if ('
            '(c0 & 0xE0u) == 0xC0u) {\n            unsigned int cp = ((c0 & 0x1Fu) << '
            '6) | ((unsigned int)cursor[1] & 0x3Fu);\n            out[pos++] = (wchar_'
            't)cp;\n            cursor += 2;\n        } else if ((c0 & 0xF0u) == 0xE0u)'
            ' {\n            unsigned int cp = ((c0 & 0x0Fu) << 12) | (((unsigned int)'
            'cursor[1] & 0x3Fu) << 6) | ((unsigned int)cursor[2] & 0x3Fu);\n          '
            '  out[pos++] = (wchar_t)cp;\n            cursor += 3;\n        } else {\n  '
            '          unsigned int cp = ((c0 & 0x07u) << 18) | (((unsigned int)curso'
            'r[1] & 0x3Fu) << 12)\n                | (((unsigned int)cursor[2] & 0x3Fu'
            ') << 6) | ((unsigned int)cursor[3] & 0x3Fu);\n            cp -= 0x10000u;'
            '\n            out[pos++] = (wchar_t)(0xD800u + (cp >> 10));\n            o'
            'ut[pos++] = (wchar_t)(0xDC00u + (cp & 0x3FFu));\n            cursor += 4;'
            '\n        }\n    }\n    out[pos] = 0;\n    return out;\n}\n#endif\nstatic FILE*'
            ' __btrc_fopen_utf8(const char* path, const char* mode) {\n    if (path =='
            ' NULL || mode == NULL) return NULL;\n#if defined(_WIN32)\n    wchar_t* wpa'
            'th = __btrc_utf8_to_wide_strict(path);\n    wchar_t* wmode = __btrc_utf8_'
            'to_wide_strict(mode);\n    FILE* handle = NULL;\n    if (wpath != NULL && '
            'wmode != NULL) handle = _wfopen(wpath, wmode);\n    free(wpath);\n    free'
            '(wmode);\n    return handle;\n#else\n    return fopen(path, mode);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('stdio.h', 'stdlib.h', 'wchar.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_trash_move',
        c_source=(
            'struct BtrcTrashResultStorage {\n    char* destination;\n    char* message'
            ';\n    const char* fallback;\n};\nextern struct BtrcTrashResultStorage* btr'
            'cMoveToTrash(const char* path);\nstatic int __btrc_trash_move(const char*'
            ' path, char** destination_out, char** error_out) {\n    if (destination_o'
            'ut != NULL) *destination_out = NULL;\n    if (error_out != NULL) *error_o'
            'ut = NULL;\n    struct BtrcTrashResultStorage* result = btrcMoveToTrash(p'
            'ath);\n    if (result == NULL) return -1;\n    const char* error = result-'
            '>message != NULL ? result->message : result->fallback;\n    if (error != '
            'NULL) {\n        if (error_out != NULL) {\n            size_t len = strlen'
            '(error);\n            char* copy = (char*)malloc(len + 1u);\n            i'
            'f (copy != NULL) memcpy(copy, error, len + 1u);\n            *error_out ='
            ' copy;\n        }\n        free(result->destination);\n        free(result-'
            '>message);\n        free(result);\n        return 1;\n    }\n    if (destina'
            'tion_out != NULL) {\n        *destination_out = result->destination;\n    '
            '} else {\n        free(result->destination);\n    }\n    free(result->messa'
            'ge);\n    free(result);\n    return 0;\n}'
        ),
        depends_on=(),
        required_headers=('stdlib.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_descriptor_cloexec',
        c_source=(
            'static int __btrc_posix_descriptor_cloexec(int descriptor) {\n#if defined'
            '(_WIN32)\n    (void)descriptor;\n    return 0;\n#else\n    int flags = fcntl'
            '(descriptor, F_GETFD, 0);\n    return (flags >= 0 && fcntl(descriptor, F_'
            'SETFD, flags | FD_CLOEXEC) == 0) ? 1 : 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('fcntl.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_descriptor_nonblocking',
        c_source=(
            'static int __btrc_posix_descriptor_nonblocking(int descriptor) {\n#if def'
            'ined(_WIN32)\n    (void)descriptor;\n    return 0;\n#else\n    int flags = f'
            'cntl(descriptor, F_GETFL, 0);\n    return (flags >= 0 && fcntl(descriptor'
            ', F_SETFL, flags | O_NONBLOCK) == 0) ? 1 : 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('fcntl.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_path_exists',
        c_source=(
            'static int __btrc_posix_path_exists(const char* path) {\n    if (path == '
            'NULL) return 0;\n    struct stat st;\n    return stat(path, &st) == 0 ? 1 '
            ': 0;\n}'
        ),
        depends_on=(),
        required_headers=('stddef.h', 'sys/stat.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_fill_snapshot_fields',
        c_source=(
            'static void __btrc_posix_fill_snapshot_fields(\n        const struct stat'
            '* status,\n        int* kind_out,\n        long long* size_out,\n        un'
            'signed long long* dev_out,\n        unsigned long long* ino_out,\n        '
            'unsigned long long* mode_out,\n        unsigned long long* mtime_sec_out,'
            '\n        unsigned long long* mtime_nsec_out,\n        unsigned long long*'
            ' ctime_sec_out,\n        unsigned long long* ctime_nsec_out) {\n#if define'
            'd(_WIN32)\n    (void)status;\n    *kind_out = 3;\n    *size_out = 0LL;\n    '
            '*dev_out = 0ULL;\n    *ino_out = 0ULL;\n    *mode_out = 0ULL;\n    *mtime_s'
            'ec_out = 0ULL;\n    *mtime_nsec_out = 0ULL;\n    *ctime_sec_out = 0ULL;\n  '
            '  *ctime_nsec_out = 0ULL;\n#else\n    int kind = 3;\n    if (S_ISREG(status'
            '->st_mode)) kind = 0;\n    else if (S_ISDIR(status->st_mode)) kind = 1;\n '
            '   else if (S_ISLNK(status->st_mode)) kind = 2;\n    const struct timespe'
            'c* modified = (const struct timespec*)&status->st_mtime;\n    const struc'
            't timespec* changed = (const struct timespec*)&status->st_ctime;\n    *ki'
            'nd_out = kind;\n    *size_out = (long long)status->st_size;\n    *dev_out '
            '= (unsigned long long)status->st_dev;\n    *ino_out = (unsigned long long'
            ')status->st_ino;\n    *mode_out = (unsigned long long)status->st_mode;\n  '
            '  *mtime_sec_out = (unsigned long long)modified->tv_sec;\n    *mtime_nsec'
            '_out = (unsigned long long)modified->tv_nsec;\n    *ctime_sec_out = (unsi'
            'gned long long)changed->tv_sec;\n    *ctime_nsec_out = (unsigned long lon'
            'g)changed->tv_nsec;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h', 'time.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_describe_stream',
        c_source=(
            'static int __btrc_posix_describe_stream(\n        FILE* stream,\n        i'
            'nt* native_err,\n        int* kind_out,\n        long long* size_out,\n    '
            '    unsigned long long* dev_out,\n        unsigned long long* ino_out,\n  '
            '      unsigned long long* mode_out,\n        unsigned long long* mtime_se'
            'c_out,\n        unsigned long long* mtime_nsec_out,\n        unsigned long'
            ' long* ctime_sec_out,\n        unsigned long long* ctime_nsec_out) {\n#if '
            'defined(_WIN32)\n    (void)stream; (void)kind_out; (void)size_out; (void)'
            'dev_out; (void)ino_out;\n    (void)mode_out; (void)mtime_sec_out; (void)m'
            'time_nsec_out; (void)ctime_sec_out; (void)ctime_nsec_out;\n    *native_er'
            'r = ENOSYS;\n    return 1;\n#else\n    struct stat status;\n    errno = 0;\n '
            '   if (fstat(fileno(stream), &status) != 0) {\n        *native_err = errn'
            'o;\n        return 1;\n    }\n    __btrc_posix_fill_snapshot_fields(\n      '
            '  &status, kind_out, size_out, dev_out, ino_out, mode_out,\n        mtime'
            '_sec_out, mtime_nsec_out, ctime_sec_out, ctime_nsec_out);\n    return 0;\n'
            '#endif\n}'
        ),
        depends_on=('__btrc_posix_fill_snapshot_fields',),
        required_headers=('errno.h', 'stdio.h', 'sys/stat.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_protected_stage_source',
        c_source=(
            '#if defined(__APPLE__)\n#include <sys/acl.h>\nstatic int __btrc_posix_stag'
            'e_acl_protected(int descriptor) {\n    filesec_t security = filesec_init('
            ');\n    if (security == NULL) return 0;\n    struct stat status;\n    int p'
            'resent = 0;\n    acl_t acl = NULL;\n    int ok = fstatx_np(descriptor, &st'
            'atus, security) == 0\n        && filesec_query_property(security, FILESEC'
            '_ACL, &present) == 0;\n    if (ok && present) {\n        ok = filesec_get_'
            'property(security, FILESEC_ACL, &acl) == 0 && acl != NULL;\n        if (o'
            'k) {\n            acl_entry_t entry;\n            int index = ACL_FIRST_EN'
            'TRY;\n            while (acl_get_entry(acl, index, &entry) == 0) {\n      '
            '          acl_tag_t tag;\n                if (acl_get_tag_type(entry, &ta'
            'g) != 0 || tag != ACL_EXTENDED_DENY) {\n                    ok = 0;\n     '
            '               break;\n                }\n                index = ACL_NEXT'
            '_ENTRY;\n            }\n        }\n    }\n    if (acl != NULL) acl_free(acl)'
            ';\n    filesec_free(security);\n    return ok;\n}\n#endif\nstatic int __btrc_'
            'posix_protected_stage_source(int descriptor, int private_area) {\n#if def'
            'ined(_WIN32)\n    (void)descriptor; (void)private_area;\n    return 0;\n#el'
            'se\n    struct stat status;\n    if (fstat(descriptor, &status) != 0 || !S'
            '_ISDIR(status.st_mode)) return 0;\n    if (private_area) {\n        if (st'
            'atus.st_uid != geteuid() || (status.st_mode & 0777) != 0700) return 0;\n '
            '   } else if ((status.st_uid != geteuid() && status.st_uid != 0) || (sta'
            'tus.st_mode & 0022) != 0) {\n        return 0;\n    }\n#if defined(__APPLE_'
            '_)\n    return __btrc_posix_stage_acl_protected(descriptor);\n#else\n    re'
            'turn 1;\n#endif\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('stddef.h', 'sys/stat.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_monotonic_seed',
        c_source=(
            'static int __btrc_posix_monotonic_seed(void) {\n#if defined(_WIN32)\n    r'
            'eturn 0;\n#else\n    struct timespec now;\n    if (clock_gettime(CLOCK_MONO'
            'TONIC, &now) == 0) return (int)now.tv_nsec;\n    return 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('time.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_search_access_flag',
        c_source=(
            'static int __btrc_posix_search_access_flag(void) {\n#if defined(__linux__'
            ') || defined(__ANDROID__)\n#ifdef O_PATH\n    return (int)O_PATH;\n#else\n  '
            '  return (int)O_RDONLY;\n#endif\n#elif defined(__APPLE__)\n    return (int)'
            'O_SEARCH;\n#else\n    return (int)O_RDONLY;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('fcntl.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_snapshot_from_stat',
        c_source=(
            'static void __btrc_posix_snapshot_from_stat(const struct stat* status, l'
            'ong long* fields) {\n    int kind = 3;\n    long long size = 0LL;\n    unsi'
            'gned long long dev = 0ULL;\n    unsigned long long ino = 0ULL;\n    unsign'
            'ed long long mode = 0ULL;\n    unsigned long long mtime_sec = 0ULL;\n    u'
            'nsigned long long mtime_nsec = 0ULL;\n    unsigned long long ctime_sec = '
            '0ULL;\n    unsigned long long ctime_nsec = 0ULL;\n    __btrc_posix_fill_sn'
            'apshot_fields(\n        status, &kind, &size, &dev, &ino, &mode,\n        '
            '&mtime_sec, &mtime_nsec, &ctime_sec, &ctime_nsec);\n    fields[0] = (long'
            ' long)kind;\n    fields[1] = size;\n    fields[2] = (long long)dev;\n    fi'
            'elds[3] = (long long)ino;\n    fields[4] = (long long)mode;\n    fields[5]'
            ' = (long long)mtime_sec;\n    fields[6] = (long long)mtime_nsec;\n    fiel'
            'ds[7] = (long long)ctime_sec;\n    fields[8] = (long long)ctime_nsec;\n   '
            ' fields[12] = 0LL;\n}'
        ),
        depends_on=('__btrc_posix_fill_snapshot_fields',),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_pair',
        c_source=(
            'static int __btrc_posix_stat_pair(\n        const char* path,\n        int'
            '* found_out,\n        int* mode_out,\n        long long* size_out,\n       '
            ' int* uid_out,\n        int* gid_out,\n        long long* mtime_out,\n     '
            '   int* err_out,\n        int* link_found_out,\n        int* link_mode_out'
            ',\n        int* link_err_out) {\n#if defined(_WIN32)\n    (void)path;\n    *'
            'found_out = 0; *mode_out = 0; *size_out = 0LL; *uid_out = 0; *gid_out = '
            '0;\n    *mtime_out = 0LL; *err_out = ENOSYS; *link_found_out = 0; *link_m'
            'ode_out = 0; *link_err_out = ENOSYS;\n    return 0;\n#else\n    struct stat'
            ' st;\n    errno = 0;\n    int ok = stat(path, &st) == 0 ? 1 : 0;\n    *foun'
            'd_out = ok;\n    *err_out = ok ? 0 : errno;\n    *mode_out = ok ? (int)st.'
            'st_mode : 0;\n    *size_out = ok ? (long long)st.st_size : 0LL;\n    *uid_'
            'out = ok ? (int)st.st_uid : 0;\n    *gid_out = ok ? (int)st.st_gid : 0;\n '
            '   *mtime_out = ok ? (long long)st.st_mtime : 0LL;\n    struct stat lst;\n'
            '    errno = 0;\n    int lok = lstat(path, &lst) == 0 ? 1 : 0;\n    *link_f'
            'ound_out = lok;\n    *link_err_out = lok ? 0 : errno;\n    *link_mode_out '
            '= lok ? (int)lst.st_mode : 0;\n    return ok;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'sys/stat.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_is_link',
        c_source=(
            'static int __btrc_posix_stat_is_link(const struct stat* status) {\n#if de'
            'fined(_WIN32)\n    (void)status;\n    return 0;\n#else\n    return S_ISLNK(s'
            'tatus->st_mode) ? 1 : 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_is_reg',
        c_source=(
            'static int __btrc_posix_stat_is_reg(const struct stat* status) {\n    ret'
            'urn S_ISREG(status->st_mode) ? 1 : 0;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_is_dir',
        c_source=(
            'static int __btrc_posix_stat_is_dir(const struct stat* status) {\n    ret'
            'urn S_ISDIR(status->st_mode) ? 1 : 0;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_mode_perm',
        c_source=(
            'static int __btrc_posix_stat_mode_perm(const struct stat* status) {\n    '
            'return (int)(status->st_mode & (mode_t)0777);\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_mode',
        c_source=(
            'static unsigned long long __btrc_posix_stat_mode(const struct stat* stat'
            'us) {\n    return (unsigned long long)status->st_mode;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_uid',
        c_source=(
            'static unsigned long long __btrc_posix_stat_uid(const struct stat* statu'
            's) {\n    return (unsigned long long)status->st_uid;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_size',
        c_source=(
            'static long long __btrc_posix_stat_size(const struct stat* status) {\n   '
            ' return (long long)status->st_size;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_nlink',
        c_source=(
            'static long long __btrc_posix_stat_nlink(const struct stat* status) {\n  '
            '  return (long long)status->st_nlink;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_stat_same_identity',
        c_source=(
            'static int __btrc_posix_stat_same_identity(const struct stat* left, cons'
            't struct stat* right) {\n    return (left->st_dev == right->st_dev && lef'
            't->st_ino == right->st_ino) ? 1 : 0;\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_remove_empty_dir_at',
        c_source=(
            'static int __btrc_posix_remove_empty_dir_at(int directory, const char* n'
            'ame) {\n#if defined(_WIN32)\n    (void)directory; (void)name;\n    errno = '
            'ENOSYS;\n    return -1;\n#else\n    return unlinkat(directory, name, AT_REM'
            'OVEDIR);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'fcntl.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_os_pid',
        c_source=(
            'static int __btrc_os_pid(void) {\n    return (int)getpid();\n}'
        ),
        depends_on=(),
        required_headers=('unistd.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_uid',
        c_source=(
            'static int __btrc_posix_uid(void) {\n#if defined(_WIN32)\n    return 0;\n#e'
            'lse\n    return (int)getuid();\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('unistd.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_euid',
        c_source=(
            'static int __btrc_posix_euid(void) {\n#if defined(_WIN32)\n    return 0;\n#'
            'else\n    return (int)geteuid();\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('unistd.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_os_set_umask',
        c_source=(
            'static int __btrc_os_set_umask(int mask) {\n    return (int)umask((mode_t'
            ')mask);\n}'
        ),
        depends_on=(),
        required_headers=('sys/stat.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_disable_core_dumps',
        c_source=(
            'static int __btrc_posix_disable_core_dumps(void) {\n#if defined(_WIN32)\n '
            '   return 1;\n#else\n    struct rlimit limit;\n    limit.rlim_cur = 0;\n    '
            'limit.rlim_max = 0;\n    return setrlimit(RLIMIT_CORE, &limit) == 0 ? 1 :'
            ' 0;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('sys/resource.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_hostname',
        c_source=(
            'static int __btrc_posix_hostname(char* buffer, int capacity) {\n#if defin'
            'ed(_WIN32)\n    (void)buffer; (void)capacity;\n    return -1;\n#else\n    if'
            ' (buffer == NULL || capacity <= 1) return -1;\n    if (gethostname(buffer'
            ", (size_t)(capacity - 1)) != 0) return -1;\n    buffer[capacity - 1] = '\\"
            "0';\n    return 0;\n#endif\n}"
        ),
        depends_on=(),
        required_headers=('stddef.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_os_current_directory',
        c_source=(
            'static char* __btrc_os_current_directory(void) {\n    int capacity = 256;'
            '\n    char* buffer = (char*)malloc((size_t)capacity);\n    if (buffer == N'
            'ULL) return NULL;\n    while (getcwd(buffer, (size_t)capacity) == NULL) {'
            '\n        if (errno != ERANGE || capacity > 1073741823) {\n            fre'
            'e(buffer);\n            return NULL;\n        }\n        capacity *= 2;\n   '
            '     char* grown = (char*)realloc(buffer, (size_t)capacity);\n        if '
            '(grown == NULL) {\n            free(buffer);\n            return NULL;\n   '
            '     }\n        buffer = grown;\n    }\n    return buffer;\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'stdlib.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_os_program_name',
        c_source=(
            '#if defined(__APPLE__)\n#include <crt_externs.h>\n#include <mach-o/dyld.h>'
            '\n#endif\nstatic char* __btrc_os_program_name(void) {\n#if defined(_WIN32)\n'
            '    return btrcWinProgramName();\n#elif defined(__linux__)\n    int open_f'
            'lags = O_RDONLY;\n#ifdef O_CLOEXEC\n    open_flags |= O_CLOEXEC;\n#endif\n  '
            '  int fd = open("/proc/self/cmdline", open_flags);\n#ifndef O_CLOEXEC\n   '
            ' if (fd >= 0) (void)fcntl(fd, F_SETFD, FD_CLOEXEC);\n#endif\n    if (fd >='
            ' 0) {\n        int capacity = 256;\n        int length = 0;\n        char* '
            'buffer = (char*)malloc((size_t)capacity);\n        if (buffer == NULL) {\n'
            '            close(fd);\n            return NULL;\n        }\n        int sa'
            'w_nul = 0;\n        while (!saw_nul && capacity <= 1048576) {\n           '
            ' ssize_t got = read(fd, buffer + length, (size_t)(capacity - 1 - length)'
            ');\n            if (got < 0) {\n                if (errno == EINTR) contin'
            'ue;\n                break;\n            }\n            if (got == 0) break'
            ';\n            int limit = length + (int)got;\n            while (length <'
            " limit) {\n                if (buffer[length] == '\\0') {\n                "
            '    saw_nul = 1;\n                    break;\n                }\n          '
            '      length++;\n            }\n            if (!saw_nul && length >= capa'
            'city - 1) {\n                capacity *= 2;\n                char* grown ='
            ' (char*)realloc(buffer, (size_t)capacity);\n                if (grown == '
            'NULL) {\n                    free(buffer);\n                    close(fd);'
            '\n                    return NULL;\n                }\n                buff'
            'er = grown;\n            }\n        }\n        close(fd);\n        if (lengt'
            "h > 0) {\n            buffer[length] = '\\0';\n            return buffer;\n "
            '       }\n        free(buffer);\n    }\n    int exe_cap = 256;\n    while (e'
            'xe_cap >= 2 && exe_cap <= 1048576) {\n        char* exe_buf = (char*)mall'
            'oc((size_t)exe_cap);\n        if (exe_buf == NULL) return NULL;\n        s'
            'size_t exe_len = readlink("/proc/self/exe", exe_buf, (size_t)(exe_cap - '
            '1));\n        if (exe_len < 0) {\n            free(exe_buf);\n            r'
            'eturn NULL;\n        }\n        if (exe_len < (ssize_t)(exe_cap - 1)) {\n  '
            "          exe_buf[(int)exe_len] = '\\0';\n            return exe_buf;\n    "
            '    }\n        free(exe_buf);\n        exe_cap *= 2;\n    }\n    return NULL'
            ';\n#elif defined(__APPLE__)\n    char** arguments = *_NSGetArgv();\n    if '
            '(arguments != NULL && arguments[0] != NULL) {\n        size_t size = strl'
            'en(arguments[0]) + 1u;\n        char* name = (char*)malloc(size);\n       '
            ' if (name != NULL) memcpy(name, arguments[0], size);\n        return name'
            ';\n    }\n    uint32_t size = 0;\n    (void)_NSGetExecutablePath(NULL, &siz'
            'e);\n    if (size == 0 || size > 1048576u) return NULL;\n    char* buffer '
            '= (char*)malloc((size_t)size);\n    if (buffer == NULL) return NULL;\n    '
            'if (_NSGetExecutablePath(buffer, &size) != 0) {\n        free(buffer);\n  '
            '      return NULL;\n    }\n    return buffer;\n#else\n    return NULL;\n#endi'
            'f\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'fcntl.h', 'stdint.h', 'stdlib.h', 'string.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_os_set_env',
        c_source=(
            'static int __btrc_os_set_env(const char* name, const char* value, int ov'
            'erwrite) {\n    return setenv(name, value, overwrite) == 0 ? 1 : 0;\n}'
        ),
        depends_on=(),
        required_headers=('stdlib.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_os_unset_env',
        c_source=(
            'static int __btrc_os_unset_env(const char* name) {\n    return unsetenv(n'
            'ame) == 0 ? 1 : 0;\n}'
        ),
        depends_on=(),
        required_headers=('stdlib.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_apple_preferred_languages',
        c_source=(
            '#if defined(__APPLE__)\n#include <dlfcn.h>\n#endif\nstatic size_t __btrc_ap'
            'ple_preferred_languages(char* buf, size_t cap) {\n    if (buf == NULL || '
            "cap == 0u) return 0u;\n    buf[0] = '\\0';\n#if defined(__APPLE__)\n    void"
            '* cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreF'
            'oundation", RTLD_LAZY | RTLD_LOCAL);\n    if (cf == NULL) return 0u;\n\n   '
            ' typedef const void* (*__btrc_cf_copy_preferred_fn)(void);\n    typedef l'
            'ong (*__btrc_cf_array_count_fn)(const void*);\n    typedef const void* (*'
            '__btrc_cf_array_value_fn)(const void*, long);\n    typedef unsigned char '
            '(*__btrc_cf_string_cstr_fn)(const void*, char*, long, uint32_t);\n    typ'
            'edef void (*__btrc_cf_release_fn)(const void*);\n\n    __btrc_cf_copy_pref'
            'erred_fn copy_preferred = NULL;\n    __btrc_cf_array_count_fn array_count'
            ' = NULL;\n    __btrc_cf_array_value_fn array_value = NULL;\n    __btrc_cf_'
            'string_cstr_fn string_cstr = NULL;\n    __btrc_cf_release_fn cf_release ='
            ' NULL;\n\n    void* sym_copy = dlsym(cf, "CFLocaleCopyPreferredLanguages")'
            ';\n    void* sym_count = dlsym(cf, "CFArrayGetCount");\n    void* sym_valu'
            'e = dlsym(cf, "CFArrayGetValueAtIndex");\n    void* sym_cstr = dlsym(cf, '
            '"CFStringGetCString");\n    void* sym_release = dlsym(cf, "CFRelease");\n '
            '   if (sym_copy == NULL || sym_count == NULL || sym_value == NULL || sym'
            '_cstr == NULL || sym_release == NULL)\n        return 0u;\n    memcpy(&cop'
            'y_preferred, &sym_copy, sizeof(copy_preferred));\n    memcpy(&array_count'
            ', &sym_count, sizeof(array_count));\n    memcpy(&array_value, &sym_value,'
            ' sizeof(array_value));\n    memcpy(&string_cstr, &sym_cstr, sizeof(string'
            '_cstr));\n    memcpy(&cf_release, &sym_release, sizeof(cf_release));\n\n   '
            ' const void* langs = copy_preferred();\n    if (langs == NULL) return 0u;'
            '\n    long count = array_count(langs);\n    size_t used = 0u;\n    for (lon'
            'g i = 0; i < count; i++) {\n        const void* item = array_value(langs,'
            ' i);\n        if (item == NULL) continue;\n        char tag[128];\n        '
            'if (!string_cstr(item, tag, (long)sizeof(tag), 0x08000100u)) continue;\n '
            '       size_t tlen = strlen(tag);\n        if (tlen == 0u) continue;\n    '
            '    size_t need = tlen + (used > 0u ? 1u : 0u);\n        if (used + need '
            "+ 1u > cap) break;\n        if (used > 0u) buf[used++] = '\\n';\n        me"
            "mcpy(buf + used, tag, tlen);\n        used += tlen;\n        buf[used] = '"
            "\\0';\n    }\n    cf_release(langs);\n    return used;\n#else\n    return 0u;\n"
            '#endif\n}'
        ),
        depends_on=(),
        required_headers=('stddef.h', 'stdint.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_path_exists',
        c_source=(
            'int __btrc_win_path_exists(const char *path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_describe_stream',
        c_source=(
            'int __btrc_win_describe_stream(FILE *handle, long long *fields);'
        ),
        depends_on=(),
        required_headers=('stdio.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_check_private',
        c_source=(
            'int __btrc_win_fs_check_private(void *handle, int require_protected);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_chmod_path',
        c_source=(
            'int __btrc_win_fs_chmod_path(const char *path, int mode);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_close',
        c_source=(
            'int __btrc_win_fs_close(void *handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_create_symlink',
        c_source=(
            'int __btrc_win_fs_create_symlink(const char *target, const char *link);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_delete',
        c_source=(
            'int __btrc_win_fs_delete(void *handle, int ignore_read_only);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_describe_handle',
        c_source=(
            'int __btrc_win_fs_describe_handle(void *handle, long long *fields);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_directory_close',
        c_source=(
            'void __btrc_win_fs_directory_close(void *cursor);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_directory_next',
        c_source=(
            'int __btrc_win_fs_directory_next(void *cursor, char **name);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_directory_open',
        c_source=(
            'void *__btrc_win_fs_directory_open(void *directory);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_duplicate',
        c_source=(
            'int __btrc_win_fs_duplicate(void *handle, void **copy);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_flush',
        c_source=(
            'int __btrc_win_fs_flush(void *handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_flush_directory',
        c_source=(
            'int __btrc_win_fs_flush_directory(void *handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_free',
        c_source=(
            'void __btrc_win_fs_free(void *pointer);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_full_path',
        c_source=(
            'int __btrc_win_fs_full_path(const char *path, char **full);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_known_folder',
        c_source=(
            'int __btrc_win_fs_known_folder(int which, char **path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_lock',
        c_source=(
            'int __btrc_win_fs_lock(void *handle, int wait);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_message',
        c_source=(
            'char *__btrc_win_fs_message(int code);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_mkdir_path',
        c_source=(
            'int __btrc_win_fs_mkdir_path(const char *path, int mode);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_open_at',
        c_source=(
            'int __btrc_win_fs_open_at(void *parent, const char *name, int purpose, i'
            'nt disposition,\n    int shape, void *descriptor, void **handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_open_barrier',
        c_source=(
            'int __btrc_win_fs_open_barrier(const char *path, void **handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_open_path',
        c_source=(
            'int __btrc_win_fs_open_path(const char *path, int purpose, int dispositi'
            'on,\n    void *descriptor, void **handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_open_root',
        c_source=(
            'int __btrc_win_fs_open_root(const char *path, void **handle, int *consum'
            'ed);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_open_stage_at',
        c_source=(
            'int __btrc_win_fs_open_stage_at(void *parent, const char *name, int crea'
            'te,\n    void *descriptor, void **handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_private_descriptor',
        c_source=(
            'int __btrc_win_fs_private_descriptor(int container, void **descriptor);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_process_id',
        c_source=(
            'int __btrc_win_fs_process_id(void);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_read_at',
        c_source=(
            'int __btrc_win_fs_read_at(void *handle, long long offset, char *buffer, '
            'int count, int *received);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_read_link',
        c_source=(
            'int __btrc_win_fs_read_link(const char *path, char **target);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_real_path_dup',
        c_source=(
            'char *__btrc_win_fs_real_path_dup(const char *path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_remove_recursive_path',
        c_source=(
            'int __btrc_win_fs_remove_recursive_path(const char *path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_rename_at',
        c_source=(
            'int __btrc_win_fs_rename_at(void *handle, void *directory, const char *n'
            'ame, int replace);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_rename_path',
        c_source=(
            'int __btrc_win_fs_rename_path(const char *source, const char *destinatio'
            'n);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_reserve_temporary_directory',
        c_source=(
            'int __btrc_win_fs_reserve_temporary_directory(const char *template_path,'
            ' char **path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_root_length',
        c_source=(
            'int __btrc_win_fs_root_length(const char *path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_same_name',
        c_source=(
            'int __btrc_win_fs_same_name(const char *left, const char *right);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_stat_pair',
        c_source=(
            'int __btrc_win_fs_stat_pair(const char *path, int *found_out, int *mode_'
            'out,\n    long long *size_out, int *uid_out, int *gid_out, long long *mti'
            'me_out,\n    int *err_out, int *link_found_out, int *link_mode_out, int *'
            'link_err_out);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_temporary_root',
        c_source=(
            'int __btrc_win_fs_temporary_root(char **path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_ticks',
        c_source=(
            'long long __btrc_win_fs_ticks(void);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_unlink_path',
        c_source=(
            'int __btrc_win_fs_unlink_path(const char *path);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_unlock',
        c_source=(
            'int __btrc_win_fs_unlock(void *handle);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_valid_component',
        c_source=(
            'int __btrc_win_fs_valid_component(const char *name);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_write_all',
        c_source=(
            'int __btrc_win_fs_write_all(void *handle, const char *data, int count);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_fs_write_temp_and_replace',
        c_source=(
            'int __btrc_win_fs_write_temp_and_replace(const char *path, const char *c'
            'andidate,\n    const char *data, int total);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_hostname',
        c_source=(
            'char *__btrc_win_hostname(void);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_preferred_languages',
        c_source=(
            'size_t __btrc_win_preferred_languages(char *buf, size_t cap);'
        ),
        depends_on=(),
        required_headers=('stddef.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_find_executable',
        c_source=(
            'char *__btrc_win_find_executable(const char *executable, const char *cwd'
            ',\n    char **env_overrides, int env_count, char **env_unsets, int unset_'
            'count);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_open',
        c_source=(
            'void *__btrc_win_pipe_open(const char *executable, char **argv, int argc'
            ',\n    const char *error_log, const char *cwd, char **env_overrides, int '
            'env_count,\n    char **env_unsets, int unset_count, int *error_code_out);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_pid',
        c_source=(
            'int __btrc_win_pipe_pid(void *session);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_write',
        c_source=(
            'int __btrc_win_pipe_write(void *session, const char *data, int length);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_read',
        c_source=(
            'int __btrc_win_pipe_read(void *session, int timeout_ms);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_copy_read_bytes',
        c_source=(
            'char *__btrc_win_pipe_copy_read_bytes(void *session, int *length_out);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='allocation',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_close_input',
        c_source=(
            'void __btrc_win_pipe_close_input(void *session);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_wait',
        c_source=(
            'int __btrc_win_pipe_wait(void *session, int timeout_ms);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_kill',
        c_source=(
            'void __btrc_win_pipe_kill(void *session);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_pipe_release',
        c_source=(
            'void __btrc_win_pipe_release(void *session);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_bg_start',
        c_source=(
            'int __btrc_win_bg_start(const char *executable, char **argv, int argc, c'
            'onst char *cwd,\n    char **env_overrides, int env_count, char **env_unse'
            'ts, int unset_count,\n    int stdout_mode, int stderr_mode, int stdin_mod'
            'e, int *error_code_out);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_bg_reap',
        c_source=(
            'int __btrc_win_bg_reap(int child_pid, int blocking, int *raw_status_out)'
            ';'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_bg_signal',
        c_source=(
            'int __btrc_win_bg_signal(int child_pid, int kind);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_win_bg_kill_and_reap',
        c_source=(
            'void __btrc_win_bg_kill_and_reap(int child_pid);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_poll',
        c_source=(
            'static int __btrc_posix_poll(struct pollfd* fds, nfds_t count, int timeo'
            'ut_ms) {\n#if defined(_WIN32)\n    (void)fds; (void)count; (void)timeout_m'
            's;\n    errno = ENOSYS;\n    return -1;\n#else\n    return poll(fds, count, '
            'timeout_ms);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'poll.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_wait4',
        c_source=(
            'static pid_t __btrc_posix_wait4(pid_t pid, int* status, int options, str'
            'uct rusage* usage) {\n#if defined(_WIN32)\n    (void)pid; (void)status; (v'
            'oid)options; (void)usage;\n    errno = ENOSYS;\n    return (pid_t)-1;\n#els'
            'e\n    return wait4(pid, status, options, usage);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'sys/resource.h', 'sys/time.h', 'sys/wait.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='process',
        name='__btrc_posix_online_cpus',
        c_source=(
            'static long __btrc_posix_online_cpus(void) {\n#if defined(_WIN32)\n    ret'
            'urn 1L;\n#else\n    return sysconf(_SC_NPROCESSORS_ONLN);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('unistd.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_dir_open',
        c_source=(
            'static DIR* __btrc_posix_dir_open(const char* path) {\n#if defined(_WIN32'
            ')\n    (void)path;\n    return NULL;\n#else\n    return path == NULL ? NULL '
            ': opendir(path);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('dirent.h', 'stddef.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_dir_fdopen',
        c_source=(
            'static DIR* __btrc_posix_dir_fdopen(int descriptor) {\n#if defined(_WIN32'
            ')\n    (void)descriptor;\n    return NULL;\n#else\n    return fdopendir(desc'
            'riptor);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('dirent.h', 'stddef.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_flock',
        c_source=(
            'static int __btrc_posix_flock(int descriptor, int operation) {\n#if defin'
            "ed(_WIN32) || defined(__EMSCRIPTEN__)\n    /* Emscripten's flock succeeds"
            ' without locking anything; a page has no\n     * other process to exclude'
            ', so it says the call is not there. */\n    (void)descriptor; (void)opera'
            'tion;\n    errno = ENOSYS;\n    return -1;\n#else\n    return flock(descript'
            'or, operation);\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'sys/file.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='blocking',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='__btrc_weak_state',
        c_source=(
            '/* Thread-safe, lock-free-load zeroing weak reference side table.\n * Obj'
            'ects that never acquire a weak reference pay zero extra header bytes\n * '
            'and hit a single atomic zero check on destruction. */\n#define __BTRC_WEA'
            'K_SHARDS 64u\n#define __BTRC_WEAK_BUCKETS 16u\n#define __BTRC_WEAK_SLOT_LO'
            'CKS 64u\n#define __BTRC_WEAK_DEAD_BIT 0x80000000u\n\ntypedef struct __btrc_'
            'weak_box {\n    /* Bit 31: object detached/dying; bits 0..30: active btrc'
            '_weak_load readers. */\n    __BTRC_ARC_AT(unsigned int) load_state;\n    /'
            '* Weak-slot references plus 1 while registered in the shard table. */\n  '
            '  __BTRC_ARC_AT(int) weak_rc;\n    void* target;\n    struct __btrc_weak_b'
            'ox* next;\n} __btrc_weak_box;\n\ntypedef struct __btrc_weak_shard {\n#ifndef'
            ' BTRC_SINGLE_THREADED\n    _Alignas(128)\n#endif\n    __BTRC_ARC_AT(int) lo'
            'ck;\n    __btrc_weak_box* buckets[__BTRC_WEAK_BUCKETS];\n} __btrc_weak_sha'
            'rd;\n\ntypedef struct __btrc_weak_slot_lock {\n#ifndef BTRC_SINGLE_THREADED'
            '\n    _Alignas(128)\n#endif\n    __BTRC_ARC_AT(int) word;\n} __btrc_weak_slo'
            't_lock;\n\ntypedef struct __btrc_weak_registry {\n    __btrc_weak_shard sha'
            'rds[__BTRC_WEAK_SHARDS];\n    __btrc_weak_slot_lock slot_locks[__BTRC_WEA'
            'K_SLOT_LOCKS];\n#ifndef BTRC_SINGLE_THREADED\n    _Alignas(128)\n#endif\n   '
            ' __BTRC_ARC_AT(int) active_boxes;\n} __btrc_weak_registry;\n\nstatic __btrc'
            '_weak_registry __btrc_weak_table;'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=('__btrc_weak_box', '__btrc_weak_shard', '__btrc_weak_slot_lock', '__btrc_weak_registry'),
        provided_objects=('__btrc_weak_table',),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='btrc_weak_retain',
        c_source=(
            'static inline void* btrc_weak_retain(void* object) {\n    if (!object) re'
            'turn NULL;\n    __btrc_arc_header* header = __btrc_arc_header_of(object);'
            '\n    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_ARC_L'
            'IVE\n            || __BTRC_AL(&header->rc, memory_order_acquire) <= 0)\n  '
            '      return NULL;\n    size_t hash = __btrc_ptr_hash(object);\n    size_t'
            ' shard_idx = hash & (__BTRC_WEAK_SHARDS - 1u);\n    size_t bucket_idx = ('
            'hash >> 6) & (__BTRC_WEAK_BUCKETS - 1u);\n    __btrc_weak_shard* shard = '
            '&__btrc_weak_table.shards[shard_idx];\n    __btrc_arc_spin_lock(&shard->l'
            'ock);\n    if (__BTRC_AL(&header->state, memory_order_acquire) != __BTRC_'
            'ARC_LIVE\n            || __BTRC_AL(&header->rc, memory_order_acquire) <= '
            '0) {\n        __btrc_arc_spin_unlock(&shard->lock);\n        return NULL;\n'
            '    }\n    for (__btrc_weak_box* cur = shard->buckets[bucket_idx]; cur; c'
            'ur = cur->next) {\n        if (cur->target == object) {\n#ifdef BTRC_SINGL'
            'E_THREADED\n            int prev = cur->weak_rc++;\n#else\n            int '
            'prev = atomic_fetch_add_explicit(&cur->weak_rc, 1, memory_order_relaxed)'
            ';\n#endif\n            if (prev == INT_MAX) {\n                __btrc_arc_s'
            'pin_unlock(&shard->lock);\n                fprintf(stderr, "btrc: weak re'
            'ference count overflow\\n");\n                exit(1);\n            }\n     '
            '       __btrc_arc_spin_unlock(&shard->lock);\n            return (void*)c'
            'ur;\n        }\n    }\n    __btrc_weak_box* box = (__btrc_weak_box*)__btrc_'
            'safe_calloc(1, sizeof(__btrc_weak_box));\n    __BTRC_AS(&box->load_state,'
            ' 0u, memory_order_relaxed);\n    __BTRC_AS(&box->weak_rc, 2, memory_order'
            '_relaxed);\n    box->target = object;\n    box->next = shard->buckets[buck'
            'et_idx];\n    shard->buckets[bucket_idx] = box;\n#ifdef BTRC_SINGLE_THREAD'
            'ED\n    __btrc_weak_table.active_boxes++;\n#else\n    atomic_fetch_add_expl'
            'icit(&__btrc_weak_table.active_boxes, 1, memory_order_release);\n#endif\n '
            '   __btrc_arc_spin_unlock(&shard->lock);\n    return (void*)box;\n}'
        ),
        depends_on=('__btrc_weak_state', '__btrc_arc_header_of', '__btrc_arc_lock_state', '__btrc_ptr_hash', '__btrc_safe_calloc'),
        required_headers=('limits.h', 'stdatomic.h', 'stddef.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='btrc_weak_release',
        c_source=(
            'static inline void btrc_weak_release(void* weak_handle) {\n    if (!weak_'
            'handle) return;\n    __btrc_weak_box* box = (__btrc_weak_box*)weak_handle'
            ';\n#ifdef BTRC_SINGLE_THREADED\n    int prev = box->weak_rc--;\n#else\n    i'
            'nt prev = atomic_fetch_sub_explicit(&box->weak_rc, 1, memory_order_acq_r'
            'el);\n#endif\n    if (prev <= 0) {\n        fprintf(stderr, "btrc: weak ref'
            'erence count underflow\\n");\n        exit(1);\n    }\n    if (prev == 1) fr'
            'ee(box);\n}'
        ),
        depends_on=('__btrc_weak_state',),
        required_headers=('stdatomic.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='btrc_weak_load',
        c_source=(
            'static inline void* btrc_weak_load(void* weak_handle) {\n    if (!weak_ha'
            'ndle) return NULL;\n    __btrc_weak_box* box = (__btrc_weak_box*)weak_han'
            'dle;\n#ifdef BTRC_SINGLE_THREADED\n    if (box->load_state & __BTRC_WEAK_D'
            'EAD_BIT) return NULL;\n    void* obj = box->target;\n    if (!obj) return '
            'NULL;\n    __btrc_arc_header* header = __btrc_arc_header_of(obj);\n    if '
            '(header->state != __BTRC_ARC_LIVE || header->rc <= 0) return NULL;\n    i'
            'f (header->rc == INT_MAX) {\n        fprintf(stderr, "btrc: reference cou'
            'nt overflow\\n");\n        exit(1);\n    }\n    header->rc++;\n    if (header'
            '->live_witness == obj) header->live_witness = NULL;\n    return obj;\n#els'
            'e\n    unsigned int st = atomic_load_explicit(&box->load_state, memory_or'
            'der_acquire);\n    for (;;) {\n        if (st & __BTRC_WEAK_DEAD_BIT) retu'
            'rn NULL;\n        if (atomic_compare_exchange_weak_explicit(\n            '
            '    &box->load_state, &st, st + 1u,\n                memory_order_acquire'
            ', memory_order_acquire))\n            break;\n    }\n    void* obj = box->t'
            'arget;\n    void* result = NULL;\n    if (obj) {\n        size_t stripe = _'
            '_btrc_arc_my_stripe();\n        __btrc_arc_mutator_enter(stripe);\n       '
            ' __btrc_arc_header* header = __btrc_arc_header_of(obj);\n        const __'
            'btrc_arc_type* arc_type = header->type;\n        int obj_locked = !arc_ty'
            'pe || arc_type->visit != NULL;\n        if (obj_locked) __btrc_arc_obj_lo'
            'ck(obj);\n        if (atomic_load_explicit(&header->state, memory_order_a'
            'cquire) == __BTRC_ARC_LIVE) {\n            int rc = atomic_load_explicit('
            '&header->rc, memory_order_acquire);\n            while (rc > 0) {\n       '
            '         if (rc == INT_MAX) {\n                    if (obj_locked) __btrc'
            '_arc_obj_unlock(obj);\n                    __btrc_arc_mutator_leave(strip'
            'e);\n                    atomic_fetch_sub_explicit(&box->load_state, 1u, '
            'memory_order_release);\n                    fprintf(stderr, "btrc: refere'
            'nce count overflow\\n");\n                    exit(1);\n                }\n '
            '               if (atomic_compare_exchange_weak_explicit(\n              '
            '          &header->rc, &rc, rc + 1,\n                        memory_order'
            '_acq_rel, memory_order_acquire)) {\n                    if (obj_locked) {'
            '\n                        void* witness = atomic_load_explicit(&header->l'
            'ive_witness, memory_order_relaxed);\n                        if (witness '
            '== obj) {\n                            atomic_compare_exchange_strong_exp'
            'licit(\n                                &header->live_witness, &witness, '
            'NULL,\n                                memory_order_relaxed, memory_order'
            '_relaxed);\n                        }\n                    }\n             '
            '       result = obj;\n                    break;\n                }\n      '
            '      }\n        }\n        if (obj_locked) __btrc_arc_obj_unlock(obj);\n  '
            '      __btrc_arc_mutator_leave(stripe);\n    }\n    atomic_fetch_sub_expli'
            'cit(&box->load_state, 1u, memory_order_release);\n    return result;\n#end'
            'if\n}'
        ),
        depends_on=('__btrc_weak_state', '__btrc_arc_header_of', '__btrc_arc_lock_state', '__btrc_arc_mutation_lock'),
        required_headers=('limits.h', 'stdatomic.h', 'stddef.h', 'stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='__btrc_weak_load_slot',
        c_source=(
            'static inline void* __btrc_weak_load_slot(void** slot) {\n    if (!slot) '
            'return NULL;\n    size_t lock_idx = __btrc_ptr_hash(slot) & (__BTRC_WEAK_'
            'SLOT_LOCKS - 1u);\n    __btrc_arc_spin_lock(&__btrc_weak_table.slot_locks'
            '[lock_idx].word);\n    __btrc_weak_box* box = (__btrc_weak_box*)(*slot);\n'
            '    if (!box) {\n        __btrc_arc_spin_unlock(&__btrc_weak_table.slot_l'
            'ocks[lock_idx].word);\n        return NULL;\n    }\n    if (__BTRC_AL(&box-'
            '>load_state, memory_order_acquire) & __BTRC_WEAK_DEAD_BIT) {\n        *sl'
            'ot = NULL;\n        __btrc_arc_spin_unlock(&__btrc_weak_table.slot_locks['
            'lock_idx].word);\n        btrc_weak_release(box);\n        return NULL;\n  '
            '  }\n#ifdef BTRC_SINGLE_THREADED\n    box->weak_rc++;\n#else\n    atomic_fet'
            'ch_add_explicit(&box->weak_rc, 1, memory_order_relaxed);\n#endif\n    __bt'
            'rc_arc_spin_unlock(&__btrc_weak_table.slot_locks[lock_idx].word);\n    vo'
            'id* obj = btrc_weak_load(box);\n    btrc_weak_release(box);\n    return ob'
            'j;\n}'
        ),
        depends_on=('__btrc_weak_state', '__btrc_arc_lock_state', '__btrc_ptr_hash', 'btrc_weak_load', 'btrc_weak_release'),
        required_headers=('stdatomic.h', 'stddef.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='btrc_weak_store',
        c_source=(
            'static inline void btrc_weak_store(void** slot, void* new_strong_obj) {\n'
            '    if (!slot) return;\n    void* new_box = new_strong_obj ? btrc_weak_re'
            'tain(new_strong_obj) : NULL;\n    size_t lock_idx = __btrc_ptr_hash(slot)'
            ' & (__BTRC_WEAK_SLOT_LOCKS - 1u);\n    __btrc_arc_spin_lock(&__btrc_weak_'
            'table.slot_locks[lock_idx].word);\n    void* old_box = *slot;\n    *slot ='
            ' new_box;\n    __btrc_arc_spin_unlock(&__btrc_weak_table.slot_locks[lock_'
            'idx].word);\n    if (old_box) btrc_weak_release(old_box);\n}'
        ),
        depends_on=('__btrc_weak_state', '__btrc_arc_lock_state', '__btrc_ptr_hash', 'btrc_weak_retain', 'btrc_weak_release'),
        required_headers=('stddef.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='weak',
        name='__btrc_weak_detach',
        c_source=(
            'static inline void __btrc_weak_detach(void* object) {\n    if (!object) r'
            'eturn;\n    if (__BTRC_AL(&__btrc_weak_table.active_boxes, memory_order_a'
            'cquire) == 0)\n        return;\n    size_t hash = __btrc_ptr_hash(object);'
            '\n    size_t shard_idx = hash & (__BTRC_WEAK_SHARDS - 1u);\n    size_t buc'
            'ket_idx = (hash >> 6) & (__BTRC_WEAK_BUCKETS - 1u);\n    __btrc_weak_shar'
            'd* shard = &__btrc_weak_table.shards[shard_idx];\n    __btrc_arc_spin_loc'
            'k(&shard->lock);\n    __btrc_weak_box** link = &shard->buckets[bucket_idx'
            '];\n    __btrc_weak_box* found = NULL;\n    while (*link) {\n        if ((*'
            'link)->target == object) {\n            found = *link;\n            *link '
            '= found->next;\n            found->next = NULL;\n            break;\n      '
            '  }\n        link = &(*link)->next;\n    }\n    if (found) {\n#ifdef BTRC_SI'
            'NGLE_THREADED\n        __btrc_weak_table.active_boxes--;\n#else\n        at'
            'omic_fetch_sub_explicit(&__btrc_weak_table.active_boxes, 1, memory_order'
            '_release);\n#endif\n    }\n    __btrc_arc_spin_unlock(&shard->lock);\n    if'
            ' (!found) return;\n#ifdef BTRC_SINGLE_THREADED\n    found->load_state |= _'
            '_BTRC_WEAK_DEAD_BIT;\n#else\n    atomic_fetch_or_explicit(&found->load_sta'
            'te, __BTRC_WEAK_DEAD_BIT, memory_order_acq_rel);\n    while ((atomic_load'
            '_explicit(&found->load_state, memory_order_acquire) & ~__BTRC_WEAK_DEAD_'
            'BIT) != 0u)\n        __btrc_arc_lock_relax();\n#endif\n    found->target = '
            'NULL;\n    btrc_weak_release(found);\n}'
        ),
        depends_on=('__btrc_weak_state', '__btrc_arc_lock_state', '__btrc_ptr_hash', 'btrc_weak_release'),
        required_headers=('stdatomic.h', 'stddef.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='arc',
        name='__btrc_ui_destroy_state',
        c_source=(
            '/* Optional main-thread destructor affinity dispatcher for @ui classes. '
            '*/\ntypedef void (*BtrcUiDestroyDispatcher)(void (*destroy_fn)(void*), vo'
            'id* obj);\nstatic _Atomic(BtrcUiDestroyDispatcher) __btrc_ui_destroy_disp'
            'atcher;\nstatic _Atomic uint64_t __btrc_ui_destroy_thread_token;'
        ),
        depends_on=(),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=('BtrcUiDestroyDispatcher',),
        provided_objects=('__btrc_ui_destroy_dispatcher', '__btrc_ui_destroy_thread_token'),
        source_visible=False,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='arc',
        name='btrc_current_thread_token',
        c_source=(
            'static inline uint64_t btrc_current_thread_token(void) {\n#if defined(__E'
            'MSCRIPTEN__)\n    return 1ULL;\n#else\n    pthread_t current = pthread_self'
            '();\n    uint64_t token = 0ULL;\n    size_t copy_bytes = sizeof(current) <'
            ' sizeof(token) ? sizeof(current) : sizeof(token);\n    memcpy(&token, &cu'
            'rrent, copy_bytes);\n    return token == 0ULL ? 1ULL : token;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('pthread.h', 'stddef.h', 'stdint.h', 'string.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='arc',
        name='btrc_register_ui_destructor_dispatcher',
        c_source=(
            'static inline void btrc_register_ui_destructor_dispatcher(\n        BtrcU'
            'iDestroyDispatcher fn, uint64_t ui_thread_token) {\n    uint64_t token = '
            'ui_thread_token != 0ULL ? ui_thread_token : btrc_current_thread_token();'
            '\n    atomic_store_explicit(&__btrc_ui_destroy_thread_token, token, memor'
            'y_order_release);\n    atomic_store_explicit(&__btrc_ui_destroy_dispatche'
            'r, fn, memory_order_release);\n}'
        ),
        depends_on=('__btrc_ui_destroy_state', 'btrc_current_thread_token'),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='runtime',
    ),
    GeneratedRuntimeHelperRow(
        category='arc',
        name='btrc_clear_ui_destructor_dispatcher',
        c_source=(
            'static inline void btrc_clear_ui_destructor_dispatcher(void) {\n    atomi'
            'c_store_explicit(\n        &__btrc_ui_destroy_dispatcher, (BtrcUiDestroyD'
            'ispatcher)0, memory_order_release);\n    atomic_store_explicit(&__btrc_ui'
            '_destroy_thread_token, 0ULL, memory_order_release);\n}'
        ),
        depends_on=('__btrc_ui_destroy_state',),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='safe',
    ),
    GeneratedRuntimeHelperRow(
        category='arc',
        name='btrc_destroy_on_ui_thread',
        c_source=(
            'static inline void btrc_destroy_on_ui_thread(\n        void (*destroy_fn)'
            '(void*), void* obj) {\n    if (!destroy_fn) return;\n    BtrcUiDestroyDisp'
            'atcher fn = atomic_load_explicit(\n        &__btrc_ui_destroy_dispatcher,'
            ' memory_order_acquire);\n    if (!fn) {\n        destroy_fn(obj);\n        '
            'return;\n    }\n    uint64_t ui_token = atomic_load_explicit(\n        &__b'
            'trc_ui_destroy_thread_token, memory_order_acquire);\n    if (ui_token != '
            '0ULL && btrc_current_thread_token() != ui_token) {\n        fn(destroy_fn'
            ', obj);\n        return;\n    }\n    destroy_fn(obj);\n}'
        ),
        depends_on=('__btrc_ui_destroy_state', 'btrc_current_thread_token'),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='arc',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_total_memory_bytes',
        c_source=(
            '#if defined(__APPLE__)\n#include <sys/sysctl.h>\n#endif\nstatic unsigned lo'
            'ng long __btrc_posix_total_memory_bytes(void) {\n#if defined(_WIN32)\n    '
            'return 0ULL;\n#elif defined(__APPLE__)\n    uint64_t memsize = 0ULL;\n    s'
            'ize_t size = sizeof(memsize);\n    if (sysctlbyname("hw.memsize", &memsiz'
            'e, &size, NULL, (size_t)0) == 0 && memsize > 0ULL) {\n        return (uns'
            'igned long long)memsize;\n    }\n    return 0ULL;\n#elif defined(_SC_PHYS_P'
            'AGES) && defined(_SC_PAGE_SIZE)\n    long pages = sysconf(_SC_PHYS_PAGES)'
            ';\n    long page_size = sysconf(_SC_PAGE_SIZE);\n    if (pages > 0L && pag'
            'e_size > 0L) {\n        return (unsigned long long)pages * (unsigned long'
            ' long)page_size;\n    }\n    return 0ULL;\n#else\n    return 0ULL;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('stddef.h', 'stdint.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_posix_desktop_open',
        c_source=(
            '#if defined(__APPLE__)\n#include <TargetConditionals.h>\n#include <dlfcn.h'
            '>\n#endif\n#if defined(__linux__) && !defined(__ANDROID__)\ntypedef struct '
            '__BtrcDesktopDbusBuf {\n    uint8_t data[4096];\n    size_t len;\n} __BtrcD'
            'esktopDbusBuf;\n\nstatic void __btrc_dbus_align(__BtrcDesktopDbusBuf* b, s'
            'ize_t align) {\n    while ((b->len % align) != 0u && b->len < sizeof(b->d'
            'ata)) {\n        b->data[b->len++] = 0u;\n    }\n}\n\nstatic void __btrc_dbus'
            '_u32(__BtrcDesktopDbusBuf* b, uint32_t v) {\n    __btrc_dbus_align(b, 4u)'
            ';\n    if (b->len + 4u > sizeof(b->data)) return;\n    b->data[b->len++] ='
            ' (uint8_t)(v & 0xFFu);\n    b->data[b->len++] = (uint8_t)((v >> 8) & 0xFF'
            'u);\n    b->data[b->len++] = (uint8_t)((v >> 16) & 0xFFu);\n    b->data[b-'
            '>len++] = (uint8_t)((v >> 24) & 0xFFu);\n}\n\nstatic void __btrc_dbus_str(_'
            '_BtrcDesktopDbusBuf* b, const char* s) {\n    size_t n = strlen(s);\n    _'
            '_btrc_dbus_u32(b, (uint32_t)n);\n    if (b->len + n + 1u > sizeof(b->data'
            ')) return;\n    memcpy(b->data + b->len, s, n);\n    b->len += n;\n    b->d'
            'ata[b->len++] = 0u;\n}\n\nstatic void __btrc_dbus_sig(__BtrcDesktopDbusBuf*'
            ' b, const char* s) {\n    size_t n = strlen(s);\n    if (b->len + n + 2u >'
            ' sizeof(b->data)) return;\n    b->data[b->len++] = (uint8_t)n;\n    memcpy'
            '(b->data + b->len, s, n);\n    b->len += n;\n    b->data[b->len++] = 0u;\n}'
            '\n\n/* `len < sizeof` rather than `len + 1 > sizeof`: GCC 16 at -O3 lets l'
            'en be\n * SIZE_MAX in the wrapped sum and reports the write at offset -1\n'
            ' * (-Wstringop-overflow). align() never leaves len past the buffer. */\ns'
            'tatic void __btrc_dbus_hdr_str(__BtrcDesktopDbusBuf* b, uint8_t code, co'
            'nst char* sig, const char* val) {\n    __btrc_dbus_align(b, 8u);\n    if ('
            'b->len >= sizeof(b->data)) return;\n    b->data[b->len++] = code;\n    __b'
            "trc_dbus_sig(b, sig);\n    if (sig[0] == 'g') __btrc_dbus_sig(b, val);\n  "
            '  else __btrc_dbus_str(b, val);\n}\n\nstatic void __btrc_dbus_hdr_u32(__Btr'
            'cDesktopDbusBuf* b, uint8_t code, uint32_t val) {\n    __btrc_dbus_align('
            'b, 8u);\n    if (b->len >= sizeof(b->data)) return;\n    b->data[b->len++]'
            ' = code;\n    __btrc_dbus_sig(b, "u");\n    __btrc_dbus_u32(b, val);\n}\n\nst'
            'atic int __btrc_dbus_send_all(int fd, const void* buf, size_t len, int a'
            'ttach_fd) {\n    const uint8_t* ptr = (const uint8_t*)buf;\n    size_t sen'
            't = 0u;\n    int fd_sent = (attach_fd < 0) ? 1 : 0;\n    int send_flags = '
            '0;\n#ifdef MSG_NOSIGNAL\n    send_flags = MSG_NOSIGNAL;\n#endif\n    while ('
            'sent < len) {\n        struct pollfd pfd;\n        pfd.fd = fd;\n        pf'
            'd.events = POLLOUT;\n        pfd.revents = 0;\n        if (poll(&pfd, 1, 2'
            '000) <= 0) return 0;\n        struct msghdr msg;\n        memset(&msg, 0, '
            'sizeof(msg));\n        struct iovec iov;\n        iov.iov_base = (void*)(p'
            'tr + sent);\n        iov.iov_len = len - sent;\n        msg.msg_iov = &iov'
            ';\n        msg.msg_iovlen = 1;\n        union {\n            char buf[CMSG_'
            'SPACE(sizeof(int))];\n            struct cmsghdr align;\n        } ctrl;\n '
            '       if (!fd_sent) {\n            memset(&ctrl, 0, sizeof(ctrl));\n     '
            '       msg.msg_control = ctrl.buf;\n            msg.msg_controllen = size'
            'of(ctrl.buf);\n            struct cmsghdr* cmsg = CMSG_FIRSTHDR(&msg);\n  '
            '          cmsg->cmsg_level = SOL_SOCKET;\n            cmsg->cmsg_type = S'
            'CM_RIGHTS;\n            cmsg->cmsg_len = CMSG_LEN(sizeof(int));\n         '
            '   memcpy(CMSG_DATA(cmsg), &attach_fd, sizeof(int));\n        }\n        s'
            'size_t n = sendmsg(fd, &msg, send_flags);\n        if (n < 0) {\n         '
            '   if (errno == EINTR) continue;\n            return 0;\n        }\n       '
            ' if (n == 0) return 0;\n        fd_sent = 1;\n        sent += (size_t)n;\n '
            '   }\n    return 1;\n}\n\nstatic int __btrc_dbus_read_line(int fd, char* out'
            ', size_t cap) {\n    size_t used = 0u;\n    while (used + 1u < cap) {\n    '
            '    struct pollfd pfd;\n        pfd.fd = fd;\n        pfd.events = POLLIN;'
            '\n        pfd.revents = 0;\n        if (poll(&pfd, 1, 2000) <= 0) return 0'
            ';\n        char ch = 0;\n        ssize_t n = recv(fd, &ch, 1u, 0);\n       '
            ' if (n < 0 && errno == EINTR) continue;\n        if (n <= 0) return 0;\n  '
            "      out[used++] = ch;\n        if (ch == '\\n') {\n            out[used] "
            "= '\\0';\n            return 1;\n        }\n    }\n    return 0;\n}\n\nstatic in"
            't __btrc_dbus_read_reply(int fd, uint32_t expected_serial) {\n    for (in'
            't attempt = 0; attempt < 8; attempt++) {\n        uint8_t hdr[16];\n      '
            '  size_t got = 0u;\n        while (got < 16u) {\n            struct pollfd'
            ' pfd;\n            pfd.fd = fd;\n            pfd.events = POLLIN;\n        '
            '    pfd.revents = 0;\n            if (poll(&pfd, 1, 2000) <= 0) return 0;'
            '\n            ssize_t n = recv(fd, hdr + got, 16u - got, 0);\n            '
            'if (n < 0 && errno == EINTR) continue;\n            if (n <= 0) return 0;'
            '\n            got += (size_t)n;\n        }\n        uint8_t msg_type = hdr['
            '1];\n        uint32_t body_len = (uint32_t)hdr[4] | ((uint32_t)hdr[5] << '
            '8)\n            | ((uint32_t)hdr[6] << 16) | ((uint32_t)hdr[7] << 24);\n  '
            '      uint32_t fields_len = (uint32_t)hdr[12] | ((uint32_t)hdr[13] << 8)'
            '\n            | ((uint32_t)hdr[14] << 16) | ((uint32_t)hdr[15] << 24);\n  '
            '      size_t padded_fields = (fields_len + 7u) & ~(size_t)7u;\n        si'
            'ze_t remain = padded_fields + (size_t)body_len;\n        if (remain > 655'
            '36u) return 0;\n        uint8_t* payload = remain > 0u ? (uint8_t*)malloc'
            '(remain) : NULL;\n        if (remain > 0u && payload == NULL) return 0;\n '
            '       size_t r = 0u;\n        while (r < remain) {\n            struct po'
            'llfd pfd;\n            pfd.fd = fd;\n            pfd.events = POLLIN;\n    '
            '        pfd.revents = 0;\n            if (poll(&pfd, 1, 2000) <= 0) { fre'
            'e(payload); return 0; }\n            ssize_t n = recv(fd, payload + r, re'
            'main - r, 0);\n            if (n < 0 && errno == EINTR) continue;\n       '
            '     if (n <= 0) { free(payload); return 0; }\n            r += (size_t)n'
            ';\n        }\n        uint32_t reply_serial = 0u;\n        size_t off = 0u;'
            '\n        while (off + 4u <= fields_len && payload != NULL) {\n           '
            ' off = (off + 7u) & ~(size_t)7u;\n            if (off + 3u > fields_len) '
            'break;\n            uint8_t code = payload[off++];\n            uint8_t sl'
            'en = payload[off++];\n            if (off + slen + 1u > fields_len) break'
            ';\n            char sig0 = (char)payload[off];\n            off += (size_t'
            ")slen + 1u;\n            if (sig0 == 'u') {\n                off = (off + "
            '3u) & ~(size_t)3u;\n                if (off + 4u > fields_len) break;\n   '
            '             uint32_t v = (uint32_t)payload[off] | ((uint32_t)payload[of'
            'f + 1u] << 8)\n                    | ((uint32_t)payload[off + 2u] << 16) '
            '| ((uint32_t)payload[off + 3u] << 24);\n                if (code == 5u) r'
            'eply_serial = v;\n                off += 4u;\n            } else if (sig0 '
            "== 's' || sig0 == 'o') {\n                off = (off + 3u) & ~(size_t)3u;"
            '\n                if (off + 4u > fields_len) break;\n                uint3'
            '2_t nlen = (uint32_t)payload[off] | ((uint32_t)payload[off + 1u] << 8)\n '
            '                   | ((uint32_t)payload[off + 2u] << 16) | ((uint32_t)pa'
            'yload[off + 3u] << 24);\n                off += 4u + (size_t)nlen + 1u;\n '
            "           } else if (sig0 == 'g') {\n                uint8_t glen = payl"
            'oad[off++];\n                off += (size_t)glen + 1u;\n            } else'
            ' {\n                break;\n            }\n        }\n        free(payload);'
            '\n        if (reply_serial == expected_serial) return msg_type == 2u ? 1 '
            ': 0;\n    }\n    return 0;\n}\n\nstatic int __btrc_dbus_build_and_send(\n     '
            '   int fd, uint32_t serial, const char* dest, const char* path,\n        '
            'const char* iface, const char* member, const char* sig,\n        const __'
            'BtrcDesktopDbusBuf* body, int attach_fd) {\n    __BtrcDesktopDbusBuf fiel'
            'ds;\n    fields.len = 0u;\n    __btrc_dbus_hdr_str(&fields, 1u, "o", path)'
            ';\n    __btrc_dbus_hdr_str(&fields, 2u, "s", iface);\n    __btrc_dbus_hdr_'
            'str(&fields, 3u, "s", member);\n    __btrc_dbus_hdr_str(&fields, 6u, "s",'
            " dest);\n    if (sig != NULL && sig[0] != '\\0') __btrc_dbus_hdr_str(&fiel"
            'ds, 8u, "g", sig);\n    if (attach_fd >= 0) __btrc_dbus_hdr_u32(&fields, '
            '9u, 1u);\n    __BtrcDesktopDbusBuf msg;\n    msg.len = 0u;\n    msg.data[ms'
            "g.len++] = 'l';\n    msg.data[msg.len++] = 1u;\n    msg.data[msg.len++] = "
            '0u;\n    msg.data[msg.len++] = 1u;\n    uint32_t body_len = body != NULL ?'
            ' (uint32_t)body->len : 0u;\n    __btrc_dbus_u32(&msg, body_len);\n    __bt'
            'rc_dbus_u32(&msg, serial);\n    __btrc_dbus_u32(&msg, (uint32_t)fields.le'
            'n);\n    if (msg.len + fields.len + 8u + body_len > sizeof(msg.data)) ret'
            'urn 0;\n    memcpy(msg.data + msg.len, fields.data, fields.len);\n    msg.'
            'len += fields.len;\n    __btrc_dbus_align(&msg, 8u);\n    if (body_len > 0'
            'u) {\n        memcpy(msg.data + msg.len, body->data, body_len);\n        m'
            'sg.len += body_len;\n    }\n    return __btrc_dbus_send_all(fd, msg.data, '
            'msg.len, attach_fd);\n}\n\nstatic int __btrc_dbus_connect_session(int want_'
            "unix_fds) {\n    char sock_path[4096];\n    sock_path[0] = '\\0';\n    const"
            ' char* addr = getenv("DBUS_SESSION_BUS_ADDRESS");\n    if (addr != NULL) '
            '{\n        const char* p = strstr(addr, "unix:path=");\n        if (p != N'
            'ULL) {\n            p += 10;\n            size_t i = 0u;\n            while'
            " (p[i] != '\\0' && p[i] != ',' && p[i] != ';' && i + 1u < sizeof(sock_pat"
            'h)) {\n                sock_path[i] = p[i];\n                i++;\n        '
            "    }\n            sock_path[i] = '\\0';\n        }\n    }\n    if (sock_path"
            '[0] == \'\\0\') {\n        const char* xdg = getenv("XDG_RUNTIME_DIR");\n    '
            "    if (xdg == NULL || xdg[0] == '\\0') return -1;\n        snprintf(sock_"
            'path, sizeof(sock_path), "%s/bus", xdg);\n    }\n    int sock_type = SOCK_'
            'STREAM;\n#ifdef SOCK_CLOEXEC\n    sock_type |= SOCK_CLOEXEC;\n#endif\n    in'
            't fd = socket(AF_UNIX, sock_type, 0);\n    if (fd < 0) return -1;\n#ifndef'
            ' SOCK_CLOEXEC\n    (void)fcntl(fd, F_SETFD, FD_CLOEXEC);\n#endif\n    struc'
            't sockaddr_un sa;\n    memset(&sa, 0, sizeof(sa));\n    sa.sun_family = AF'
            '_UNIX;\n    if (strlen(sock_path) >= sizeof(sa.sun_path)) { close(fd); re'
            'turn -1; }\n    strcpy(sa.sun_path, sock_path);\n    if (connect(fd, (stru'
            'ct sockaddr*)&sa, sizeof(sa)) != 0) { close(fd); return -1; }\n    char u'
            'id_dec[32];\n    snprintf(uid_dec, sizeof(uid_dec), "%lu", (unsigned long'
            ')geteuid());\n    char uid_hex[65];\n    size_t uid_len = strlen(uid_dec);'
            '\n    for (size_t i = 0u; i < uid_len; i++) {\n        snprintf(uid_hex + '
            'i * 2u, 3u, "%02x", (unsigned int)(unsigned char)uid_dec[i]);\n    }\n    '
            "char auth_buf[128];\n    auth_buf[0] = '\\0';\n    int auth_n = snprintf(au"
            'th_buf + 1, sizeof(auth_buf) - 1u, "AUTH EXTERNAL %s\\r\\n", uid_hex);\n   '
            ' if (auth_n <= 0 || !__btrc_dbus_send_all(fd, auth_buf, (size_t)auth_n +'
            ' 1u, -1)) {\n        close(fd); return -1;\n    }\n    char line[256];\n    '
            'if (!__btrc_dbus_read_line(fd, line, sizeof(line)) || strncmp(line, "OK '
            '", 3u) != 0) {\n        close(fd); return -1;\n    }\n    if (want_unix_fds'
            ') {\n        const char* neg = "NEGOTIATE_UNIX_FD\\r\\n";\n        if (!__bt'
            'rc_dbus_send_all(fd, neg, strlen(neg), -1)\n                || !__btrc_db'
            'us_read_line(fd, line, sizeof(line))\n                || strncmp(line, "A'
            'GREE_UNIX_FD", 13u) != 0) {\n            close(fd); return -1;\n        }\n'
            '    }\n    const char* begin = "BEGIN\\r\\n";\n    if (!__btrc_dbus_send_all'
            '(fd, begin, strlen(begin), -1)) { close(fd); return -1; }\n    if (!__btr'
            'c_dbus_build_and_send(fd, 1u, "org.freedesktop.DBus", "/org/freedesktop/'
            'DBus",\n            "org.freedesktop.DBus", "Hello", NULL, NULL, -1)\n    '
            '        || !__btrc_dbus_read_reply(fd, 1u)) {\n        close(fd); return '
            '-1;\n    }\n    return fd;\n}\n\nstatic int __btrc_encode_file_uri(const char'
            '* path, char* out, size_t cap) {\n    static const char hex[] = "01234567'
            '89ABCDEF";\n    const char* prefix = "file://";\n    size_t plen = strlen('
            'prefix);\n    if (plen + 1u >= cap) return 0;\n    memcpy(out, prefix, ple'
            'n);\n    size_t used = plen;\n    for (const unsigned char* p = (const uns'
            "igned char*)path; *p != '\\0'; p++) {\n        unsigned char c = *p;\n     "
            "   int safe = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= "
            "'0' && c <= '9')\n            || c == '/' || c == '-' || c == '_' || c =="
            " '.' || c == '~';\n        if (safe) {\n            if (used + 2u > cap) r"
            'eturn 0;\n            out[used++] = (char)c;\n        } else {\n           '
            " if (used + 4u > cap) return 0;\n            out[used++] = '%';\n         "
            '   out[used++] = hex[(c >> 4) & 0x0Fu];\n            out[used++] = hex[c '
            "& 0x0Fu];\n        }\n    }\n    out[used] = '\\0';\n    return 1;\n}\n#endif\ns"
            'tatic int __btrc_posix_desktop_open(const char* path, int reveal) {\n    '
            "if (path == NULL || path[0] == '\\0') return 0;\n#if defined(__APPLE__) &&"
            ' !TARGET_OS_IPHONE\n    char resolved[4096];\n    if (realpath(path, resol'
            'ved) == NULL) return 0;\n    struct stat st;\n    if (stat(resolved, &st) '
            '!= 0) return 0;\n    void* objc_lib = dlopen("/usr/lib/libobjc.A.dylib", '
            'RTLD_LAZY | RTLD_LOCAL);\n    void* foundation_lib = dlopen("/System/Libr'
            'ary/Frameworks/Foundation.framework/Foundation", RTLD_LAZY | RTLD_LOCAL)'
            ';\n    if (objc_lib == NULL || foundation_lib == NULL) return 0;\n    void'
            '* get_class_sym = dlsym(objc_lib, "objc_getClass");\n    void* sel_reg_sy'
            'm = dlsym(objc_lib, "sel_registerName");\n    void* msg_send_sym = dlsym('
            'objc_lib, "objc_msgSend");\n    if (get_class_sym == NULL || sel_reg_sym '
            '== NULL || msg_send_sym == NULL) return 0;\n    typedef void* (*__btrc_ob'
            'jc_get_class_fn)(const char*);\n    typedef void* (*__btrc_sel_reg_fn)(co'
            'nst char*);\n    typedef void* (*__btrc_msg_id0_fn)(void*, void*);\n    ty'
            'pedef void* (*__btrc_msg_id1_fn)(void*, void*, void*);\n    typedef void*'
            ' (*__btrc_msg_idcstr_fn)(void*, void*, const char*);\n    typedef signed '
            'char (*__btrc_msg_bool0_fn)(void*, void*);\n    typedef signed char (*__b'
            'trc_msg_bool1_fn)(void*, void*, void*);\n    typedef void (*__btrc_msg_vo'
            'id0_fn)(void*, void*);\n    typedef void (*__btrc_msg_void1_fn)(void*, vo'
            'id*, void*);\n    __btrc_objc_get_class_fn get_class_fn = NULL;\n    __btr'
            'c_sel_reg_fn sel_reg_fn = NULL;\n    __btrc_msg_id0_fn msg_id0 = NULL;\n  '
            '  __btrc_msg_id1_fn msg_id1 = NULL;\n    __btrc_msg_idcstr_fn msg_idcstr '
            '= NULL;\n    __btrc_msg_bool0_fn msg_bool0 = NULL;\n    __btrc_msg_bool1_f'
            'n msg_bool1 = NULL;\n    __btrc_msg_void0_fn msg_void0 = NULL;\n    __btrc'
            '_msg_void1_fn msg_void1 = NULL;\n    memcpy(&get_class_fn, &get_class_sym'
            ', sizeof(get_class_fn));\n    memcpy(&sel_reg_fn, &sel_reg_sym, sizeof(se'
            'l_reg_fn));\n    memcpy(&msg_id0, &msg_send_sym, sizeof(msg_id0));\n    me'
            'mcpy(&msg_id1, &msg_send_sym, sizeof(msg_id1));\n    memcpy(&msg_idcstr, '
            '&msg_send_sym, sizeof(msg_idcstr));\n    memcpy(&msg_bool0, &msg_send_sym'
            ', sizeof(msg_bool0));\n    memcpy(&msg_bool1, &msg_send_sym, sizeof(msg_b'
            'ool1));\n    memcpy(&msg_void0, &msg_send_sym, sizeof(msg_void0));\n    me'
            'mcpy(&msg_void1, &msg_send_sym, sizeof(msg_void1));\n    void* pool_cls ='
            ' get_class_fn("NSAutoreleasePool");\n    void* str_cls = get_class_fn("NS'
            'String");\n    void* url_cls = get_class_fn("NSURL");\n    void* arr_cls ='
            ' get_class_fn("NSArray");\n    void* bundle_cls = get_class_fn("NSBundle"'
            ');\n    if (pool_cls == NULL || str_cls == NULL || url_cls == NULL || arr'
            '_cls == NULL || bundle_cls == NULL) return 0;\n    void* pool = msg_id0(m'
            'sg_id0(pool_cls, sel_reg_fn("alloc")), sel_reg_fn("init"));\n    int ok ='
            ' 0;\n    void* ws_cls = get_class_fn("NSWorkspace");\n    if (ws_cls == NU'
            'LL) {\n        void* appkit_path = msg_idcstr(str_cls, sel_reg_fn("string'
            'WithUTF8String:"), "/System/Library/Frameworks/AppKit.framework");\n     '
            '   void* bundle = appkit_path != NULL ? msg_id1(bundle_cls, sel_reg_fn("'
            'bundleWithPath:"), appkit_path) : NULL;\n        if (bundle != NULL && ms'
            'g_bool0(bundle, sel_reg_fn("load")) != 0) ws_cls = get_class_fn("NSWorks'
            'pace");\n    }\n    if (ws_cls != NULL) {\n        void* workspace = msg_id'
            '0(ws_cls, sel_reg_fn("sharedWorkspace"));\n        void* path_str = msg_i'
            'dcstr(str_cls, sel_reg_fn("stringWithUTF8String:"), resolved);\n        v'
            'oid* file_url = path_str != NULL ? msg_id1(url_cls, sel_reg_fn("fileURLW'
            'ithPath:"), path_str) : NULL;\n        if (workspace != NULL && file_url '
            '!= NULL) {\n            if (reveal) {\n                void* urls = msg_id'
            '1(arr_cls, sel_reg_fn("arrayWithObject:"), file_url);\n                if'
            ' (urls != NULL) {\n                    msg_void1(workspace, sel_reg_fn("a'
            'ctivateFileViewerSelectingURLs:"), urls);\n                    ok = 1;\n  '
            '              }\n            } else {\n                ok = msg_bool1(work'
            'space, sel_reg_fn("openURL:"), file_url) != 0 ? 1 : 0;\n            }\n   '
            '     }\n    }\n    if (pool != NULL) msg_void0(pool, sel_reg_fn("drain"));'
            '\n    return ok;\n#elif defined(__linux__) && !defined(__ANDROID__)\n    ch'
            'ar resolved[4096];\n    if (realpath(path, resolved) == NULL) return 0;\n '
            '   if (!reveal) {\n        int open_flags = O_RDONLY;\n#ifdef O_CLOEXEC\n  '
            '      open_flags |= O_CLOEXEC;\n#endif\n        int file_fd = open(resolve'
            'd, open_flags);\n        if (file_fd < 0) return 0;\n#ifndef O_CLOEXEC\n   '
            '     (void)fcntl(file_fd, F_SETFD, FD_CLOEXEC);\n#endif\n        int bus_f'
            'd = __btrc_dbus_connect_session(1);\n        if (bus_fd < 0) { close(file'
            '_fd); return 0; }\n        __BtrcDesktopDbusBuf body;\n        body.len = '
            '0u;\n        __btrc_dbus_str(&body, "");\n        __btrc_dbus_u32(&body, 0'
            'u);\n        __btrc_dbus_u32(&body, 0u);\n        int ok = __btrc_dbus_bui'
            'ld_and_send(bus_fd, 2u, "org.freedesktop.portal.Desktop",\n            "/'
            'org/freedesktop/portal/desktop", "org.freedesktop.portal.OpenURI",\n     '
            '       "OpenFile", "sha{sv}", &body, file_fd) && __btrc_dbus_read_reply('
            'bus_fd, 2u);\n        close(file_fd);\n        close(bus_fd);\n        retu'
            'rn ok;\n    } else {\n        char uri[4096 * 3];\n        if (!__btrc_enco'
            'de_file_uri(resolved, uri, sizeof(uri))) return 0;\n        int bus_fd = '
            '__btrc_dbus_connect_session(0);\n        if (bus_fd < 0) return 0;\n      '
            '  __BtrcDesktopDbusBuf arr;\n        arr.len = 0u;\n        __btrc_dbus_st'
            'r(&arr, uri);\n        __BtrcDesktopDbusBuf body;\n        body.len = 0u;\n'
            '        __btrc_dbus_u32(&body, (uint32_t)arr.len);\n        if (body.len '
            '+ arr.len < sizeof(body.data)) {\n            memcpy(body.data + body.len'
            ', arr.data, arr.len);\n            body.len += arr.len;\n        }\n       '
            ' __btrc_dbus_str(&body, "");\n        int ok = __btrc_dbus_build_and_send'
            '(bus_fd, 2u, "org.freedesktop.FileManager1",\n            "/org/freedeskt'
            'op/FileManager1", "org.freedesktop.FileManager1",\n            "ShowItems'
            '", "ass", &body, -1) && __btrc_dbus_read_reply(bus_fd, 2u);\n        clos'
            'e(bus_fd);\n        return ok;\n    }\n#else\n    (void)reveal;\n    return 0'
            ';\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'fcntl.h', 'poll.h', 'stddef.h', 'stdint.h', 'stdio.h', 'stdlib.h', 'string.h', 'sys/socket.h', 'sys/stat.h', 'sys/un.h', 'unistd.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_cpu_count',
        c_source=(
            'int __btrc_win_cpu_count(void);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_total_memory_bytes',
        c_source=(
            'unsigned long long __btrc_win_total_memory_bytes(void);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
    GeneratedRuntimeHelperRow(
        category='os',
        name='__btrc_win_desktop_open',
        c_source=(
            'int __btrc_win_desktop_open(const char *path, int reveal);'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=True,
        realtime_effect='io',
    ),
)

INTRINSIC_EFFECT_ROWS: tuple[GeneratedIntrinsicEffectRow, ...] = (
    GeneratedIntrinsicEffectRow('Atomic', 'compareExchangeStrong', 'safe', 'atomic_compare_exchange_strong_explicit', 'Atomic.compareExchangeStrong'),
    GeneratedIntrinsicEffectRow('Atomic', 'exchange', 'safe', 'atomic_exchange_explicit', 'Atomic.exchange'),
    GeneratedIntrinsicEffectRow('Atomic', 'fetchAdd', 'safe', 'atomic_fetch_add_explicit', 'Atomic.fetchAdd'),
    GeneratedIntrinsicEffectRow('Atomic', 'fetchAnd', 'safe', 'atomic_fetch_and_explicit', 'Atomic.fetchAnd'),
    GeneratedIntrinsicEffectRow('Atomic', 'fetchOr', 'safe', 'atomic_fetch_or_explicit', 'Atomic.fetchOr'),
    GeneratedIntrinsicEffectRow('Atomic', 'fetchSub', 'safe', 'atomic_fetch_sub_explicit', 'Atomic.fetchSub'),
    GeneratedIntrinsicEffectRow('Atomic', 'fetchXor', 'safe', 'atomic_fetch_xor_explicit', 'Atomic.fetchXor'),
    GeneratedIntrinsicEffectRow('Atomic', 'init', 'unknown', 'atomic_init', 'Atomic.init'),
    GeneratedIntrinsicEffectRow('Atomic', 'load', 'safe', 'atomic_load_explicit', 'Atomic.load'),
    GeneratedIntrinsicEffectRow('Atomic', 'store', 'safe', 'atomic_store_explicit', 'Atomic.store'),
    GeneratedIntrinsicEffectRow('Span', 'constructor', 'safe', None, 'Span.constructor'),
    GeneratedIntrinsicEffectRow('Span', 'isEmpty', 'safe', None, 'Span.isEmpty'),
    GeneratedIntrinsicEffectRow('Span', 'isValid', 'safe', None, 'Span.isValid'),
    GeneratedIntrinsicEffectRow('Span', 'length', 'safe', None, 'Span.length'),
    GeneratedIntrinsicEffectRow('Span', 'tryGet', 'safe', None, 'Span.tryGet'),
    GeneratedIntrinsicEffectRow('Span', 'trySet', 'safe', None, 'Span.trySet'),
)

C_RUNTIME_CALLS: tuple[str, ...] = (
    'abort',
    'calloc',
    'ceil',
    'clock_gettime',
    'exit',
    'fabs',
    'floor',
    'fmod',
    'fprintf',
    'free',
    'isalpha',
    'isdigit',
    'isspace',
    'malloc',
    'memcmp',
    'memcpy',
    'memmove',
    'memset',
    'nanosleep',
    'pow',
    'printf',
    'qsort',
    'realloc',
    'round',
    'sin',
    'snprintf',
    'sqrt',
    'strchr',
    'strcmp',
    'strcpy',
    'strlen',
    'strncmp',
    'strncpy',
    'strstr',
    'strtod',
    'strtof',
    'tolower',
    'toupper',
)

C_RUNTIME_OBJECTS: tuple[str, ...] = (
    'errno',
    'stderr',
    'stdin',
    'stdout',
)

C_RUNTIME_TYPES: tuple[str, ...] = (
    'bool',
    'int16_t',
    'int32_t',
    'int64_t',
    'int8_t',
    'intptr_t',
    'max_align_t',
    'ptrdiff_t',
    'size_t',
    'uint16_t',
    'uint32_t',
    'uint64_t',
    'uint8_t',
    'uintptr_t',
)

C_RUNTIME_LITERALS: tuple[str, ...] = (
    'CHAR_BIT',
    'CHAR_MAX',
    'CHAR_MIN',
    'INT_MAX',
    'INT_MIN',
    'LLONG_MAX',
    'LLONG_MIN',
    'LONG_MAX',
    'LONG_MIN',
    'NULL',
    'SCHAR_MAX',
    'SCHAR_MIN',
    'SHRT_MAX',
    'SHRT_MIN',
    'SIZE_MAX',
    'UCHAR_MAX',
    'UINT_MAX',
    'ULLONG_MAX',
    'ULONG_MAX',
    'USHRT_MAX',
    'false',
    'true',
)

RUNTIME_CALL_FEATURES: tuple[tuple[str, str], ...] = (
    ('pthread_', 'BTRC_RT_NEEDS_PTHREAD'),
)

HEADER_FEATURES: tuple[tuple[str, str], ...] = (
    ('pthread.h', 'BTRC_RT_NEEDS_PTHREAD'),
)

RUNTIME_HEADER = (
    '/* btrc_rt.h — the single retargeting seam for --freestanding btrc outpu'
    't.\n *\n * Generated btrc code in --freestanding mode includes ONLY this h'
    'eader. It is\n * the one place an embedder maps the btrc runtime onto the'
    ' target environment.\n *\n *   Hosted (default):      builds against the C'
    ' standard library, unchanged.\n *   Freestanding target:   compile with -'
    'ffreestanding -fno-builtin and\n *                          -DBTRC_FREEST'
    'ANDING, optionally name\n *                          BTRC_RT_PLATFORM_HEA'
    'DER, and provide reached APIs.\n *\n * The pure btrc subset (integer/float'
    '/struct code, no strings/collections/\n * try-catch) references NONE of t'
    'hese symbols, so its translation unit is fully\n * self-contained and nee'
    'ds nothing from this header beyond the base types.\n */\n#ifndef BTRC_RT_H'
    '\n#define BTRC_RT_H\n\n#ifndef __BTRC_COLD_NOINLINE\n#if defined(__GNUC__) |'
    '| defined(__clang__)\n#define __BTRC_COLD_NOINLINE __attribute__((cold, n'
    'oinline))\n#else\n#define __BTRC_COLD_NOINLINE\n#endif\n#endif\n\n/* Feature-t'
    'est macros must precede every hosted system header: even stdint.h\n * may'
    ' include the platform feature dispatcher. */\n#ifndef BTRC_FREESTANDING\n#'
    'ifndef _DEFAULT_SOURCE\n#define _DEFAULT_SOURCE\n#endif\n#ifndef _DARWIN_C_'
    'SOURCE\n#define _DARWIN_C_SOURCE\n#endif\n#endif\n\n/* --- Foundational types'
    ' (needed by even the pure subset) ------------------ */\n#include <stddef'
    '.h>   /* size_t, NULL — freestanding-conforming per C11 7.19 */\n#include'
    ' <stdint.h>   /* intN_t        — freestanding-conforming per C11 7.20 */'
    '\n#include <stdbool.h>  /* bool/true/false — a macro header, no libc symb'
    'ols    */\n#include <stdatomic.h> /* process-wide managed-value registrie'
    's                */\n#include <limits.h>   /* implementation-width intege'
    'r bounds used by helpers   */\n#include <float.h>    /* floating-point bo'
    'unds; also freestanding-conforming    */\n\n#ifndef BTRC_FREESTANDING\n/* ='
    '========================================================================'
    ' *\n *  HOSTED DEFAULT — map the runtime onto the C standard library.    '
    '        *\n * ==========================================================='
    '============== */\n#include <stdio.h>    /* printf, fprintf, snprintf, st'
    'derr            */\n#include <stdlib.h>   /* malloc, calloc, realloc, fre'
    'e, abort, exit   */\n#include <string.h>   /* mem*, str*                 '
    '                  */\n#include <ctype.h>    /* isspace, isdigit, isalpha,'
    ' tolower, toupper  */\n#include <math.h>     /* sqrt, sin, cos, pow, floo'
    'r, ceil, round, ... */\n#ifdef BTRC_RT_NEEDS_PTHREAD\n#include <pthread.h>'
    '  /* Thread<T>, Mutex<T>, spawn                    */\n#endif\n\n#else\n/* ='
    '========================================================================'
    ' *\n *  FREESTANDING TARGET — you provide every symbol below.            '
    '        *\n *                                                            '
    '               *\n *  This is the core external surface of the btrc runti'
    'me. Optional stdlib    *\n *  modules (filesystem, sockets, native UI, et'
    'c.) come through the platform *\n *  header hook below. Anything unreacha'
    'ble can remain unimplemented.        *\n * =============================='
    '=========================================== */\n\n/* One target-owned umbr'
    'ella header may provide POSIX/native types, constants,\n * macros, and de'
    'clarations used by the selected stdlib modules. */\n#ifdef BTRC_RT_PLATFO'
    'RM_HEADER\n#include BTRC_RT_PLATFORM_HEADER\n#endif\n\n/* -- Memory --------'
    '------------------------------------------------------ *\n *  malloc / ca'
    'lloc / realloc / free\n *  kernel:  kmalloc(n, GFP_KERNEL) / kcalloc / kr'
    'ealloc / kfree\n *  Note: malloc must provide max-align storage; calloc m'
    'ust zero it.         */\nvoid *malloc(size_t);\nvoid *calloc(size_t, size_'
    't);\nvoid *realloc(void *, size_t);\nvoid  free(void *);\n\n/* -- Formatted '
    'output ---------------------------------------------------- *\n *  print/'
    'println -> printf; f-strings & number->string -> snprintf;\n *  uncaught-'
    'error & assert messages -> fprintf(stderr, ...).\n *  kernel:  printf->pr'
    'intk; fprintf(stderr,...)->pr_err(...);\n *           snprintf is provide'
    'd by the kernel as-is.                       */\nint printf(const char *,'
    ' ...);\nint snprintf(char *, size_t, const char *, ...);\nint fprintf(void'
    ' *, const char *, ...);   /* stream arg is opaque here */\nextern void *s'
    'tderr;                       /* unused if you remap fprintf */\n\n/* -- Me'
    'mory & string ops (kernel provides all of these by the same name) - */\nv'
    'oid  *memcpy(void *, const void *, size_t);\nvoid  *memmove(void *, const'
    ' void *, size_t);\nvoid  *memset(void *, int, size_t);\nint    memcmp(cons'
    't void *, const void *, size_t);\nsize_t strlen(const char *);\nint    str'
    'cmp(const char *, const char *);\nint    strncmp(const char *, const char'
    ' *, size_t);\nchar  *strcpy(char *, const char *);\nchar  *strncpy(char *,'
    ' const char *, size_t);\nchar  *strstr(const char *, const char *);\nchar '
    ' *strchr(const char *, int);\nfloat  strtof(const char *, char **);\ndoubl'
    'e strtod(const char *, char **);\n\n/* -- Character classification (kernel'
    ': linux/ctype.h) -------------------- */\nint isspace(int);\nint isdigit(i'
    'nt);\nint isalpha(int);\nint tolower(int);\nint toupper(int);\n\n/* -- Abnorm'
    'al termination ------------------------------------------------ *\n *  Un'
    'caught btrc errors call exit()/abort().\n *  kernel:  route to BUG()/pani'
    'c() or a controlled module-unload path.      */\n_Noreturn void abort(voi'
    'd);\n_Noreturn void exit(int);\n\n/* -- Floating-point math (only if the pr'
    'ogram uses the Math module) ------ *\n *  kernel: no libm — supply your o'
    'wn or avoid floating point in-kernel.     */\ndouble sqrt(double);\ndouble'
    ' pow(double, double);\ndouble sin(double);\ndouble cos(double);\ndouble flo'
    'or(double);\ndouble ceil(double);\ndouble round(double);\ndouble fmod(doubl'
    'e, double);\ndouble fabs(double);\n\n/* -- Threads (Thread<T>/Mutex<T>) ---'
    '------------------------------------- *\n *  Backed by pthreads. A freest'
    'anding program using threads must name a\n *  compatible shim header, for'
    ' example:\n *    -DBTRC_RT_PTHREAD_HEADER=\'"my_pthread_shim.h"\'\n *  The s'
    'him owns pthread_t/pthread_mutex_t and every pthread_* declaration.  */\n'
    '#ifdef BTRC_RT_NEEDS_PTHREAD\n#ifndef BTRC_RT_PTHREAD_HEADER\n#error "thre'
    'aded freestanding builds require BTRC_RT_PTHREAD_HEADER"\n#endif\n#include'
    ' BTRC_RT_PTHREAD_HEADER\n#endif\n\n#ifdef BTRC_FREESTANDING_IMPL\n/* ======='
    '================================================= *\n * REFERENCE RUNTIME'
    ' — a self-contained core implementation with no libc.   *\n * Define BTRC'
    '_FREESTANDING_IMPL in exactly one translation unit.            *\n * Repl'
    'ace BTRC_RT_PUTS/BTRC_RT_TRAP and the bump allocator for real targets. *'
    '\n * Floating formatted-output precision is intentionally bounded to 18 d'
    'igits. *\n * Try/catch and threads intentionally require target-provided '
    'shims.         *\n * ===================================================='
    '===================== */\n#include <stdarg.h>   /* freestanding-conformin'
    'g per C11 7.16 */\n\nvoid *memset(void *dest, int value, size_t count) {\n '
    '   unsigned char *out = dest;\n    while (count-- > 0U) *out++ = (unsigne'
    'd char)value;\n    return dest;\n}\n\nvoid *memcpy(void *dest, const void *s'
    'ource, size_t count) {\n    unsigned char *out = dest;\n    const unsigned'
    ' char *in = source;\n    while (count-- > 0U) *out++ = *in++;\n    return '
    'dest;\n}\n\nvoid *memmove(void *dest, const void *source, size_t count) {\n '
    '   unsigned char *out = dest;\n    const unsigned char *in = source;\n    '
    'uintptr_t out_address = (uintptr_t)dest;\n    uintptr_t in_address = (uin'
    'tptr_t)source;\n    if (out_address <= in_address || out_address - in_add'
    'ress >= count) {\n        while (count-- > 0U) *out++ = *in++;\n    } else'
    ' {\n        out += count;\n        in += count;\n        while (count-- > 0'
    'U) *--out = *--in;\n    }\n    return dest;\n}\n\nint memcmp(const void *left'
    ', const void *right, size_t count) {\n    const unsigned char *a = left;\n'
    '    const unsigned char *b = right;\n    while (count-- > 0U) {\n        i'
    'f (*a != *b) return (int)*a - (int)*b;\n        a++;\n        b++;\n    }\n '
    '   return 0;\n}\n\n#ifndef BTRC_RT_ARENA_BYTES\n#define BTRC_RT_ARENA_BYTES '
    '(1u << 22)\n#endif\n#define BTRC_RT_ALIGNMENT ((size_t)_Alignof(max_align_'
    't))\n#define BTRC_RT_HEADER_BYTES \\\n    ((sizeof(size_t) + BTRC_RT_ALIGNM'
    'ENT - 1U) / BTRC_RT_ALIGNMENT * BTRC_RT_ALIGNMENT)\nstatic union {\n    ma'
    'x_align_t alignment;\n    unsigned char bytes[BTRC_RT_ARENA_BYTES];\n} __b'
    'trc_arena;\nstatic size_t __btrc_arena_offset = 0U;\n\nvoid *malloc(size_t '
    'size) {\n    if (size > SIZE_MAX - (BTRC_RT_ALIGNMENT - 1U)) return (void'
    ' *)0;\n    size_t aligned = (size + BTRC_RT_ALIGNMENT - 1U)\n        / BTR'
    'C_RT_ALIGNMENT * BTRC_RT_ALIGNMENT;\n    if (aligned > SIZE_MAX - BTRC_RT'
    '_HEADER_BYTES) return (void *)0;\n    size_t total = BTRC_RT_HEADER_BYTES'
    ' + aligned;\n    if (total > sizeof __btrc_arena.bytes - __btrc_arena_off'
    'set) return (void *)0;\n    unsigned char *block = __btrc_arena.bytes + _'
    '_btrc_arena_offset;\n    __btrc_arena_offset += total;\n    memcpy(block, '
    '&size, sizeof size);\n    return block + BTRC_RT_HEADER_BYTES;\n}\n\nvoid fr'
    'ee(void *pointer) { (void)pointer; }\n\nvoid *calloc(size_t count, size_t '
    'size) {\n    if (size != 0U && count > SIZE_MAX / size) return (void *)0;'
    '\n    size_t total = count * size;\n    void *result = malloc(total);\n    '
    'if (result) memset(result, 0, total);\n    return result;\n}\n\nvoid *reallo'
    'c(void *pointer, size_t size) {\n    if (!pointer) return malloc(size);\n '
    '   size_t old_size = 0U;\n    memcpy(&old_size, (unsigned char *)pointer '
    '- BTRC_RT_HEADER_BYTES, sizeof old_size);\n    void *result = malloc(size'
    ');\n    if (result) memcpy(result, pointer, old_size < size ? old_size : '
    'size);\n    return result;\n}\n\nsize_t strlen(const char *value) {\n    cons'
    't char *end = value;\n    while (*end) end++;\n    return (size_t)(end - v'
    'alue);\n}\n\nint strcmp(const char *left, const char *right) {\n    while (*'
    'left && *left == *right) { left++; right++; }\n    return (int)(unsigned '
    'char)*left - (int)(unsigned char)*right;\n}\n\nint strncmp(const char *left'
    ', const char *right, size_t count) {\n    while (count > 0U && *left && *'
    'left == *right) { left++; right++; count--; }\n    return count ? (int)(u'
    'nsigned char)*left - (int)(unsigned char)*right : 0;\n}\n\nchar *strcpy(cha'
    'r *dest, const char *source) {\n    char *result = dest;\n    while ((*des'
    "t++ = *source++) != '\\0') {}\n    return result;\n}\n\nchar *strncpy(char *d"
    'est, const char *source, size_t count) {\n    size_t index = 0U;\n    whil'
    "e (index < count && source[index] != '\\0') {\n        dest[index] = sourc"
    'e[index];\n        index++;\n    }\n    while (index < count) dest[index++]'
    " = '\\0';\n    return dest;\n}\n\nchar *strchr(const char *value, int needle)"
    ' {\n    do {\n        if (*value == (char)needle) return (char *)value;\n  '
    "  } while (*value++ != '\\0');\n    return (char *)0;\n}\n\nchar *strstr(cons"
    't char *haystack, const char *needle) {\n    if (!*needle) return (char *'
    ')haystack;\n    for (; *haystack; haystack++) {\n        const char *left '
    '= haystack;\n        const char *right = needle;\n        while (*left && '
    '*right && *left == *right) { left++; right++; }\n        if (!*right) ret'
    'urn (char *)haystack;\n    }\n    return (char *)0;\n}\n\nint isspace(int val'
    "ue) {\n    return value == ' ' || value == '\\t' || value == '\\n'\n        "
    "|| value == '\\r' || value == '\\v' || value == '\\f';\n}\nint isdigit(int va"
    "lue) { return value >= '0' && value <= '9'; }\nint isalpha(int value) {\n "
    "   return (value >= 'a' && value <= 'z') || (value >= 'A' && value <= 'Z"
    "');\n}\nint tolower(int value) { return value >= 'A' && value <= 'Z' ? val"
    "ue + 32 : value; }\nint toupper(int value) { return value >= 'a' && value"
    " <= 'z' ? value - 32 : value; }\n\nstatic long double __btrc_rt_parse_real"
    '(const char *text, char **end_pointer) {\n    const char *start = text;\n '
    '   while (isspace((unsigned char)*text)) text++;\n    bool negative = fal'
    "se;\n    if (*text == '-' || *text == '+') { negative = *text == '-'; tex"
    't++; }\n    long double value = 0.0L;\n    bool any = false;\n    while (is'
    'digit((unsigned char)*text)) {\n        unsigned int digit = (unsigned in'
    "t)(*text++ - '0');\n        any = true;\n        value = value > (LDBL_MAX"
    ' - (long double)digit) / 10.0L\n            ? LDBL_MAX : value * 10.0L + '
    "(long double)digit;\n    }\n    if (*text == '.') {\n        const char *fr"
    'action_start = text++;\n        long double scale = 0.1L;\n        while ('
    'isdigit((unsigned char)*text)) {\n            unsigned int digit = (unsig'
    "ned int)(*text++ - '0');\n            any = true;\n            if (value <"
    ' LDBL_MAX) value += (long double)digit * scale;\n            scale /= 10.'
    '0L;\n        }\n        if (!any) text = fraction_start;\n    }\n    if (any'
    " && (*text == 'e' || *text == 'E')) {\n        const char *exponent_start"
    ' = text++;\n        bool exponent_negative = false;\n        if (*text == '
    "'-' || *text == '+') {\n            exponent_negative = *text == '-';\n   "
    '         text++;\n        }\n        int exponent = 0;\n        bool expone'
    'nt_any = false;\n        while (isdigit((unsigned char)*text)) {\n        '
    '    exponent_any = true;\n            if (exponent <= 999) exponent = exp'
    "onent * 10 + (*text - '0');\n            else exponent = 10000;\n         "
    '   text++;\n        }\n        if (!exponent_any) text = exponent_start;\n '
    '       else if (exponent_negative) while (exponent-- > 0 && value != 0.0'
    'L) value /= 10.0L;\n        else while (exponent-- > 0 && value < LDBL_MA'
    'X) {\n            value = value > LDBL_MAX / 10.0L ? LDBL_MAX : value * 1'
    '0.0L;\n        }\n    }\n    if (end_pointer) *end_pointer = (char *)(any ?'
    ' text : start);\n    if (!any) return 0.0L;\n    return negative ? -value '
    ': value;\n}\n\nfloat strtof(const char *text, char **end_pointer) {\n    ret'
    'urn (float)__btrc_rt_parse_real(text, end_pointer);\n}\ndouble strtod(cons'
    't char *text, char **end_pointer) {\n    return (double)__btrc_rt_parse_r'
    'eal(text, end_pointer);\n}\n\n#ifndef BTRC_RT_PUTS\nvoid __btrc_rt_puts(cons'
    't char *text, size_t length) { (void)text; (void)length; }\n#define BTRC_'
    'RT_PUTS __btrc_rt_puts\n#endif\n#ifndef BTRC_RT_TRAP\n_Noreturn void __btrc'
    '_rt_trap(void) { for (;;) {} }\n#define BTRC_RT_TRAP __btrc_rt_trap\n#endi'
    'f\n_Noreturn void abort(void) { BTRC_RT_TRAP(); for (;;) {} }\n_Noreturn v'
    'oid exit(int code) { (void)code; BTRC_RT_TRAP(); for (;;) {} }\nvoid *std'
    'err = (void *)0;\n\ntypedef struct {\n    char *out;\n    size_t cap;\n    si'
    'ze_t pos;\n} __btrc_rt_sink;\n\nstatic void __btrc_rt_put(__btrc_rt_sink *s'
    'ink, char value) {\n    if (sink->out && sink->pos + 1U < sink->cap) sink'
    '->out[sink->pos] = value;\n    sink->pos++;\n}\n\nstatic void __btrc_rt_pad('
    '__btrc_rt_sink *sink, char value, int count) {\n    while (count-- > 0) _'
    '_btrc_rt_put(sink, value);\n}\n\nstatic int __btrc_rt_digits(\n        char '
    '*reversed, uintmax_t value, unsigned int base, bool upper) {\n    const c'
    'har *alphabet = upper\n        ? "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"\n '
    '       : "0123456789abcdefghijklmnopqrstuvwxyz";\n    int length = 0;\n   '
    ' do {\n        reversed[length++] = alphabet[value % base];\n        value'
    ' /= base;\n    } while (value != 0U);\n    return length;\n}\n\nstatic void _'
    '_btrc_rt_emit_integer(\n        __btrc_rt_sink *sink, uintmax_t value, bo'
    'ol negative,\n        unsigned int base, bool upper, bool alternate, int '
    'width,\n        int precision, bool zero, bool left, bool plus, bool spac'
    'e) {\n    char reversed[sizeof(uintmax_t) * CHAR_BIT + 1U];\n    int digit'
    's = value == 0U && precision == 0\n        ? 0 : __btrc_rt_digits(reverse'
    "d, value, base, upper);\n    char sign = negative ? '-' : plus ? '+' : sp"
    'ace ? \' \' : \'\\0\';\n    const char *prefix = "";\n    int prefix_length = s'
    'ign ? 1 : 0;\n    if (alternate && value != 0U && base == 16U) {\n        '
    'prefix = upper ? "0X" : "0x";\n        prefix_length += 2;\n    } else if '
    "(alternate && base == 8U && (digits == 0 || reversed[digits - 1] != '0')"
    ') {\n        prefix = "0";\n        prefix_length += 1;\n    }\n    int lead'
    'ing_zeroes = precision > digits ? precision - digits : 0;\n    int paddin'
    'g = width - prefix_length - leading_zeroes - digits;\n    if (!left && (!'
    "zero || precision >= 0)) __btrc_rt_pad(sink, ' ', padding);\n    if (sign"
    ') __btrc_rt_put(sink, sign);\n    while (*prefix) __btrc_rt_put(sink, *pr'
    "efix++);\n    if (!left && zero && precision < 0) __btrc_rt_pad(sink, '0'"
    ", padding);\n    __btrc_rt_pad(sink, '0', leading_zeroes);\n    while (dig"
    'its-- > 0) __btrc_rt_put(sink, reversed[digits]);\n    if (left) __btrc_r'
    "t_pad(sink, ' ', padding);\n}\n\n\nstatic int __btrc_rt_normalize(long doubl"
    'e *value) {\n    int exponent = 0;\n    if (*value == 0.0L) return 0;\n    '
    'while (*value >= 10.0L) { *value /= 10.0L; exponent++; }\n    while (*val'
    'ue < 1.0L) { *value *= 10.0L; exponent--; }\n    return exponent;\n}\n\nstat'
    'ic int __btrc_rt_next_digit(long double *value) {\n    int digit = (int)*'
    'value;\n    if (digit < 0) digit = 0;\n    if (digit > 9) digit = 9;\n    *'
    'value = (*value - (long double)digit) * 10.0L;\n    if (*value < 0.0L) *v'
    'alue = 0.0L;\n    return digit;\n}\n\nstatic void __btrc_rt_emit_exponent(\n '
    '       __btrc_rt_sink *sink, int exponent, bool upper) {\n    char revers'
    "ed[16];\n    int length;\n    __btrc_rt_put(sink, upper ? 'E' : 'e');\n    "
    "if (exponent < 0) { __btrc_rt_put(sink, '-'); exponent = -exponent; }\n  "
    "  else __btrc_rt_put(sink, '+');\n    length = __btrc_rt_digits(reversed,"
    ' (uintmax_t)exponent, 10U, false);\n    if (length < 2) __btrc_rt_put(sin'
    "k, '0');\n    while (length-- > 0) __btrc_rt_put(sink, reversed[length]);"
    '\n}\n\nstatic void __btrc_rt_emit_fixed_body(\n        __btrc_rt_sink *sink,'
    ' long double value, int precision) {\n    long double rounding = 0.5L;\n  '
    '  for (int i = 0; i < precision; ++i) rounding /= 10.0L;\n    long double'
    ' rounded = value + rounding;\n    if (rounded != 0.0L && rounded + rounde'
    'd == rounded) rounded = value;\n    value = rounded;\n    int exponent = _'
    '_btrc_rt_normalize(&value);\n    if (rounded == 0.0L || exponent < 0) {\n '
    "       __btrc_rt_put(sink, '0');\n    } else {\n        for (int place = e"
    "xponent; place >= 0; --place)\n            __btrc_rt_put(sink, (char)('0'"
    ' + __btrc_rt_next_digit(&value)));\n    }\n    if (precision <= 0) return;'
    "\n    __btrc_rt_put(sink, '.');\n    for (int place = -1; place >= -precis"
    'ion; --place) {\n        int digit = place > exponent || rounded == 0.0L\n'
    '            ? 0 : __btrc_rt_next_digit(&value);\n        __btrc_rt_put(si'
    "nk, (char)('0' + digit));\n    }\n}\n\nstatic int __btrc_rt_significant_digi"
    'ts(\n        long double *value, int count, unsigned char *digits) {\n    '
    'if (*value == 0.0L) {\n        for (int i = 0; i < count; ++i) digits[i] '
    '= 0U;\n        return 0;\n    }\n    int exponent = __btrc_rt_normalize(val'
    'ue);\n    long double rounding = 0.5L;\n    for (int i = 1; i < count; ++i'
    ') rounding /= 10.0L;\n    *value += rounding;\n    if (*value >= 10.0L) { '
    '*value /= 10.0L; exponent++; }\n    for (int i = 0; i < count; ++i)\n     '
    '   digits[i] = (unsigned char)__btrc_rt_next_digit(value);\n    return ex'
    'ponent;\n}\n\nstatic void __btrc_rt_emit_scientific_body(\n        __btrc_rt'
    '_sink *sink, long double value, int precision, bool upper) {\n    unsigne'
    'd char digits[20];\n    int count = precision + 1;\n    int exponent = __b'
    'trc_rt_significant_digits(&value, count, digits);\n    __btrc_rt_put(sink'
    ", (char)('0' + digits[0]));\n    if (precision > 0) {\n        __btrc_rt_p"
    "ut(sink, '.');\n        for (int i = 1; i < count; ++i)\n            __btr"
    "c_rt_put(sink, (char)('0' + digits[i]));\n    }\n    __btrc_rt_emit_expone"
    'nt(sink, exponent, upper);\n}\n\nstatic void __btrc_rt_emit_general_body(\n '
    '       __btrc_rt_sink *sink, long double value, int precision,\n        b'
    'ool upper, bool alternate) {\n    unsigned char digits[18];\n    int expon'
    'ent = __btrc_rt_significant_digits(&value, precision, digits);\n    int l'
    'ast = precision - 1;\n    if (!alternate) while (last >= 0 && digits[last'
    "] == 0) last--;\n    if (last < 0) { __btrc_rt_put(sink, '0'); return; }\n"
    '    if (exponent < -4 || exponent >= precision) {\n        __btrc_rt_put('
    "sink, (char)('0' + digits[0]));\n        if (last > 0 || alternate) {\n   "
    "         __btrc_rt_put(sink, '.');\n            for (int i = 1; i <= last"
    "; ++i)\n                __btrc_rt_put(sink, (char)('0' + digits[i]));\n   "
    '     }\n        __btrc_rt_emit_exponent(sink, exponent, upper);\n        r'
    "eturn;\n    }\n    if (exponent < 0) {\n        __btrc_rt_put(sink, '0');\n "
    "       __btrc_rt_put(sink, '.');\n        for (int place = -1; place > ex"
    "ponent; --place) __btrc_rt_put(sink, '0');\n        for (int i = 0; i <= "
    "last; ++i)\n            __btrc_rt_put(sink, (char)('0' + digits[i]));\n   "
    '     return;\n    }\n    for (int place = 0; place <= exponent; ++place) {'
    '\n        int digit = place < precision ? digits[place] : 0;\n        __bt'
    "rc_rt_put(sink, (char)('0' + digit));\n    }\n    if (last > exponent || a"
    "lternate) {\n        __btrc_rt_put(sink, '.');\n        for (int i = expon"
    "ent + 1; i <= last; ++i)\n            __btrc_rt_put(sink, (char)('0' + di"
    'gits[i]));\n    }\n}\n\nstatic void __btrc_rt_emit_real_body(\n        __btrc'
    '_rt_sink *sink, long double value, char spec,\n        int precision, boo'
    "l alternate) {\n    bool upper = spec == 'F' || spec == 'E' || spec == 'G"
    "';\n    char lower = upper ? (char)(spec + ('a' - 'A')) : spec;\n    if (v"
    'alue != value) {\n        const char *word = upper ? "NAN" : "nan";\n     '
    '   while (*word) __btrc_rt_put(sink, *word++);\n    } else if (value != 0'
    '.0L && value + value == value) {\n        const char *word = upper ? "INF'
    '" : "inf";\n        while (*word) __btrc_rt_put(sink, *word++);\n    } els'
    "e if (lower == 'f') {\n        __btrc_rt_emit_fixed_body(sink, value, pre"
    "cision);\n    } else if (lower == 'e') {\n        __btrc_rt_emit_scientifi"
    'c_body(sink, value, precision, upper);\n    } else {\n        __btrc_rt_em'
    'it_general_body(sink, value, precision, upper, alternate);\n    }\n}\n\nstat'
    'ic void __btrc_rt_emit_real(\n        __btrc_rt_sink *sink, long double v'
    'alue, char spec, int width,\n        int precision, bool zero, bool left,'
    ' bool plus, bool space,\n        bool alternate) {\n    bool negative = va'
    'lue < 0.0L;\n    if (negative) value = -value;\n    char sign = negative ?'
    " '-' : plus ? '+' : space ? ' ' : '\\0';\n    __btrc_rt_sink count = {0};\n"
    '    __btrc_rt_emit_real_body(&count, value, spec, precision, alternate);'
    '\n    int padding = width - (int)count.pos - (sign ? 1 : 0);\n    if (!lef'
    "t && !zero) __btrc_rt_pad(sink, ' ', padding);\n    if (sign) __btrc_rt_p"
    "ut(sink, sign);\n    if (!left && zero) __btrc_rt_pad(sink, '0', padding)"
    ';\n    __btrc_rt_emit_real_body(sink, value, spec, precision, alternate);'
    "\n    if (left) __btrc_rt_pad(sink, ' ', padding);\n}\n\nstatic size_t __btr"
    'c_fmt(char *out, size_t cap, const char *fmt, va_list ap) {\n    __btrc_r'
    "t_sink sink = {out, cap, 0U};\n    while (*fmt) {\n        if (*fmt != '%'"
    ') { __btrc_rt_put(&sink, *fmt++); continue; }\n        fmt++;\n        boo'
    'l left = false, plus = false, space = false, alternate = false, zero = f'
    'alse;\n        bool flags = true;\n        while (flags) {\n            swi'
    "tch (*fmt) {\n            case '-': left = true; fmt++; break;\n          "
    "  case '+': plus = true; fmt++; break;\n            case ' ': space = tru"
    "e; fmt++; break;\n            case '#': alternate = true; fmt++; break;\n "
    "           case '0': zero = true; fmt++; break;\n            default: fla"
    'gs = false; break;\n            }\n        }\n        int width = 0;\n      '
    "  if (*fmt == '*') {\n            width = va_arg(ap, int);\n            fm"
    't++;\n            if (width < 0) {\n                left = true;\n         '
    '       width = width == INT_MIN ? INT_MAX : -width;\n            }\n      '
    "  }\n        else while (*fmt >= '0' && *fmt <= '9') {\n            if (wi"
    "dth <= (INT_MAX - 9) / 10) width = width * 10 + (*fmt - '0');\n          "
    "  fmt++;\n        }\n        int precision = -1;\n        if (*fmt == '.') "
    "{\n            fmt++; precision = 0;\n            if (*fmt == '*') { preci"
    "sion = va_arg(ap, int); fmt++; }\n            else while (*fmt >= '0' && "
    "*fmt <= '9') {\n                if (precision <= (INT_MAX - 9) / 10) prec"
    "ision = precision * 10 + (*fmt - '0');\n                fmt++;\n          "
    '  }\n            if (precision < 0) precision = -1;\n        }\n        int'
    " length = 0;\n        if (*fmt == 'h') { fmt++; length = *fmt == 'h' ? (f"
    "mt++, -2) : -1; }\n        else if (*fmt == 'l') { fmt++; length = *fmt ="
    "= 'l' ? (fmt++, 2) : 1; }\n        else if (*fmt == 'j') { fmt++; length "
    "= 3; }\n        else if (*fmt == 'z') { fmt++; length = 4; }\n        else"
    " if (*fmt == 't') { fmt++; length = 5; }\n        else if (*fmt == 'L') {"
    ' fmt++; length = 6; }\n        char spec = *fmt;\n        if (!spec) break'
    ";\n        fmt++;\n        if (spec == 'd' || spec == 'i') {\n            i"
    'ntmax_t signed_value = length == 1 ? (intmax_t)va_arg(ap, long)\n        '
    '        : length == 2 ? (intmax_t)va_arg(ap, long long)\n                '
    ': length == 3 ? va_arg(ap, intmax_t)\n                : length == 4 || le'
    'ngth == 5 ? (intmax_t)va_arg(ap, ptrdiff_t)\n                : (intmax_t)'
    'va_arg(ap, int);\n            bool negative = signed_value < 0;\n         '
    '   uintmax_t magnitude = negative\n                ? (uintmax_t)(-(signed'
    '_value + 1)) + 1U : (uintmax_t)signed_value;\n            __btrc_rt_emit_'
    'integer(&sink, magnitude, negative, 10U, false,\n                false, w'
    "idth, precision, zero, left, plus, space);\n        } else if (spec == 'u"
    "' || spec == 'o' || spec == 'x' || spec == 'X') {\n            uintmax_t "
    'value = length == 1 ? (uintmax_t)va_arg(ap, unsigned long)\n             '
    '   : length == 2 ? (uintmax_t)va_arg(ap, unsigned long long)\n           '
    '     : length == 3 ? va_arg(ap, uintmax_t)\n                : length == 4'
    ' ? (uintmax_t)va_arg(ap, size_t)\n                : length == 5 ? (uintma'
    'x_t)va_arg(ap, uintptr_t)\n                : (uintmax_t)va_arg(ap, unsign'
    "ed int);\n            unsigned int base = spec == 'o' ? 8U : (spec == 'x'"
    " || spec == 'X' ? 16U : 10U);\n            __btrc_rt_emit_integer(&sink, "
    "value, false, base, spec == 'X',\n                alternate, width, preci"
    "sion, zero, left, false, false);\n        } else if (spec == 'f' || spec "
    "== 'F' || spec == 'e' || spec == 'E'\n                || spec == 'g' || s"
    "pec == 'G') {\n            long double value = length == 6 ? va_arg(ap, l"
    'ong double)\n                                            : (long double)v'
    'a_arg(ap, double);\n            int real_precision = precision < 0 ? 6 : '
    "precision;\n            if ((spec == 'g' || spec == 'G') && real_precisio"
    'n == 0) real_precision = 1;\n            if (real_precision > 18) real_pr'
    'ecision = 18;\n            __btrc_rt_emit_real(&sink, value, spec, width,'
    ' real_precision,\n                zero, left, plus, space, alternate);\n  '
    "      } else if (spec == 'c') {\n            int padding = width - 1;\n   "
    "         if (!left) __btrc_rt_pad(&sink, ' ', padding);\n            __bt"
    'rc_rt_put(&sink, (char)va_arg(ap, int));\n            if (left) __btrc_rt'
    "_pad(&sink, ' ', padding);\n        } else if (spec == 's') {\n           "
    ' const char *value = va_arg(ap, const char *);\n            if (!value) v'
    'alue = "(null)";\n            size_t length_value = strlen(value);\n      '
    '      if (precision >= 0 && length_value > (size_t)precision) length_val'
    'ue = (size_t)precision;\n            int padding = length_value < (size_t'
    ')width ? width - (int)length_value : 0;\n            if (!left) __btrc_rt'
    "_pad(&sink, ' ', padding);\n            for (size_t i = 0; i < length_val"
    'ue; ++i) __btrc_rt_put(&sink, value[i]);\n            if (left) __btrc_rt'
    "_pad(&sink, ' ', padding);\n        } else if (spec == 'p') {\n           "
    ' uintptr_t value = (uintptr_t)va_arg(ap, void *);\n            __btrc_rt_'
    'emit_integer(&sink, (uintmax_t)value, false, 16U, false,\n               '
    ' true, width, precision, zero, left, false, false);\n        } else if (s'
    "pec == '%') {\n            __btrc_rt_put(&sink, '%');\n        } else {\n  "
    "          __btrc_rt_put(&sink, '%');\n            __btrc_rt_put(&sink, sp"
    'ec);\n        }\n    }\n    if (out && cap) out[sink.pos < cap ? sink.pos :'
    " cap - 1U] = '\\0';\n    return sink.pos;\n}\n\nint snprintf(char *out, size_"
    't cap, const char *format, ...) {\n    va_list args;\n    va_start(args, f'
    'ormat);\n    size_t length = __btrc_fmt(out, cap, format, args);\n    va_e'
    'nd(args);\n    return length > (size_t)INT_MAX ? -1 : (int)length;\n}\nstat'
    'ic int __btrc_rt_vprint(const char *format, va_list args) {\n    va_list '
    'count_args;\n    va_copy(count_args, args);\n    size_t length = __btrc_fm'
    't((char *)0, 0U, format, count_args);\n    va_end(count_args);\n    if (le'
    'ngth > (size_t)INT_MAX || length == SIZE_MAX) return -1;\n    char *buffe'
    'r = malloc(length + 1U);\n    if (!buffer) return -1;\n    (void)__btrc_fm'
    't(buffer, length + 1U, format, args);\n    BTRC_RT_PUTS(buffer, length);\n'
    '    free(buffer);\n    return (int)length;\n}\nint printf(const char *forma'
    't, ...) {\n    va_list args;\n    va_start(args, format);\n    int result ='
    ' __btrc_rt_vprint(format, args);\n    va_end(args);\n    return result;\n}\n'
    'int fprintf(void *stream, const char *format, ...) {\n    (void)stream;\n '
    '   va_list args;\n    va_start(args, format);\n    int result = __btrc_rt_'
    'vprint(format, args);\n    va_end(args);\n    return result;\n}\n\n#endif /* '
    'BTRC_FREESTANDING_IMPL */\n\n#endif /* BTRC_FREESTANDING */\n\n#endif /* BTR'
    'C_RT_H */\n'
)
