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
            'ro\\n"); exit(1); }\n    return a / b;\n}\nstatic inline float __btrc_div_g_'
            'float(float a, float b) {\n    if (b == 0.0F) { fprintf(stderr, "Division'
            ' by zero\\n"); exit(1); }\n    return a / b;\n}\nstatic inline double __btrc'
            '_div_g_double(double a, double b) {\n    if (b == 0.0) { fprintf(stderr, '
            '"Division by zero\\n"); exit(1); }\n    return a / b;\n}\nstatic inline long'
            ' double __btrc_div_g_ldouble(long double a, long double b) {\n    if (b ='
            '= 0.0L) { fprintf(stderr, "Division by zero\\n"); exit(1); }\n    return a'
            ' / b;\n}\n#define __btrc_div(a, b) (_Generic(((a) + (b)), \\\n    int: __btr'
            'c_div_g_int, unsigned int: __btrc_div_g_uint, \\\n    long: __btrc_div_g_l'
            'ong, unsigned long: __btrc_div_g_ulong, \\\n    long long: __btrc_div_g_ll'
            'ong, unsigned long long: __btrc_div_g_ullong, \\\n    float: __btrc_div_g_'
            'float, double: __btrc_div_g_double, \\\n    long double: __btrc_div_g_ldou'
            'ble)((a), (b)))'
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
            'ring_shard;\n\nstatic __btrc_string_shard __btrc_string_shards[__BTRC_STRI'
            'NG_SHARD_COUNT];'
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
            '#endif\ntypedef struct __btrc_string_shard_lock {\n    _Alignas(128) _Atom'
            'ic int word;\n    _Atomic size_t count;\n} __btrc_string_shard_lock;\n\nstat'
            'ic __btrc_string_shard_lock __btrc_string_shard_locks[__BTRC_STRING_SHAR'
            'D_COUNT];'
        ),
        depends_on=(),
        required_headers=('stdatomic.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='string_ownership',
        name='__btrc_string_registry_lock',
        c_source=(
            'static inline void __btrc_string_lock_relax(void) {\n#if defined(__aarch6'
            '4__) || defined(__arm__)\n    __asm__ __volatile__("yield" ::: "memory");'
            '\n#elif (defined(__x86_64__) || defined(__i386__)) && (defined(__GNUC__) '
            '|| defined(__clang__))\n    __asm__ __volatile__("pause" ::: "memory");\n#'
            'else\n    atomic_signal_fence(memory_order_seq_cst);\n#endif\n}\n\nstatic inl'
            'ine void __btrc_string_shard_acquire(size_t shard) {\n    _Atomic int* wo'
            'rd = &__btrc_string_shard_locks[shard].word;\n    for (;;) {\n        if ('
            '!atomic_exchange_explicit(word, 1, memory_order_acquire))\n            re'
            'turn;\n        while (atomic_load_explicit(word, memory_order_relaxed))\n '
            '           __btrc_string_lock_relax();\n    }\n}\n\nstatic inline void __btr'
            'c_string_shard_release(size_t shard) {\n    atomic_store_explicit(\n      '
            '  &__btrc_string_shard_locks[shard].word, 0, memory_order_release);\n}'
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
            're than 16,384. */\nstatic inline size_t __btrc_string_hash(const char* v'
            'alue, size_t buckets) {\n    uintptr_t bits = (uintptr_t)(const void*)val'
            'ue;\n    bits ^= bits >> 17;\n    bits *= (uintptr_t)0xed5ad4bbU;\n    bits'
            ' ^= bits >> 11;\n    return (size_t)((bits >> 14) % (uintptr_t)buckets);\n'
            '}'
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
            'static inline size_t __btrc_string_shard_index(const char* value) {\n    '
            'uintptr_t bits = (uintptr_t)(const void*)value;\n    bits ^= bits >> 17;\n'
            '    bits *= (uintptr_t)0xed5ad4bbU;\n    bits ^= bits >> 11;\n    return ('
            'size_t)((bits >> 6) & (__BTRC_STRING_SHARD_COUNT - 1));\n}\n\nstatic inline'
            ' __btrc_string_entry** __btrc_string_slot(const char* value) {\n    size_'
            't shard_index = __btrc_string_shard_index(value);\n    __btrc_string_shar'
            'd* shard = &__btrc_string_shards[shard_index];\n    size_t bucket_count ='
            ' shard->buckets ? shard->bucket_count : __BTRC_STRING_INLINE_BUCKETS;\n  '
            '  __btrc_string_entry** buckets = shard->buckets ? shard->buckets : shar'
            'd->inline_buckets;\n    size_t index = __btrc_string_hash(value, bucket_c'
            'ount);\n    __btrc_string_entry** slot = &buckets[index];\n    while (*slo'
            't && (*slot)->value != value) slot = &(*slot)->next;\n    return slot;\n}'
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
            'static inline void __btrc_string_shard_resize(size_t shard_index, size_t'
            ' capacity) {\n    __btrc_string_shard* shard = &__btrc_string_shards[shar'
            'd_index];\n    size_t old_capacity = shard->buckets ? shard->bucket_count'
            ' : __BTRC_STRING_INLINE_BUCKETS;\n    __btrc_string_entry** old_buckets ='
            ' shard->buckets ? shard->buckets : shard->inline_buckets;\n    __btrc_str'
            'ing_entry** buckets = (__btrc_string_entry**)\n        __btrc_safe_calloc'
            '(capacity, sizeof(__btrc_string_entry*));\n    for (size_t index = 0; ind'
            'ex < old_capacity; index++) {\n        __btrc_string_entry* entry = old_b'
            'uckets[index];\n        while (entry) {\n            __btrc_string_entry* '
            'next = entry->next;\n            size_t target = __btrc_string_hash(entry'
            '->value, capacity);\n            entry->next = buckets[target];\n         '
            '   buckets[target] = entry;\n            entry = next;\n        }\n    }\n  '
            '  if (old_buckets == shard->inline_buckets) {\n        memset(shard->inli'
            'ne_buckets, 0, sizeof(shard->inline_buckets));\n    } else {\n        free'
            '(old_buckets);\n    }\n    shard->buckets = buckets;\n    shard->bucket_cou'
            'nt = capacity;\n}'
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
            'static inline char* __btrc_string_adopt(char* value) {\n    if (!value) r'
            'eturn NULL;\n    __btrc_string_entry* candidate = (__btrc_string_entry*)\n'
            '        __btrc_safe_realloc(NULL, sizeof(__btrc_string_entry));\n    cand'
            'idate->value = value;\n    candidate->references = 1;\n    candidate->leng'
            'th = 0;\n    candidate->next = NULL;\n\n    size_t shard_index = __btrc_str'
            'ing_shard_index(value);\n    __btrc_string_shard* shard = &__btrc_string_'
            'shards[shard_index];\n    __btrc_string_shard_acquire(shard_index);\n    _'
            '_btrc_string_entry** slot = __btrc_string_slot(value);\n    if (*slot) {\n'
            '        __btrc_string_shard_release(shard_index);\n        free(candidate'
            ');\n        return value;\n    }\n    size_t bucket_count = shard->buckets '
            '? shard->bucket_count : __BTRC_STRING_INLINE_BUCKETS;\n    size_t count ='
            ' atomic_load_explicit(\n        &__btrc_string_shard_locks[shard_index].c'
            'ount, memory_order_relaxed);\n    if (count >= bucket_count - bucket_coun'
            't / 4) {\n        if (bucket_count > SIZE_MAX / 2) {\n            __btrc_s'
            'tring_shard_release(shard_index);\n            fprintf(stderr, "btrc: str'
            'ing registry overflow\\n");\n            exit(1);\n        }\n        __btrc'
            '_string_shard_resize(shard_index, bucket_count * 2);\n        slot = __bt'
            'rc_string_slot(value);\n    }\n    candidate->next = *slot;\n    *slot = ca'
            'ndidate;\n    atomic_store_explicit(\n        &__btrc_string_shard_locks[s'
            'hard_index].count, count + 1, memory_order_release);\n    __btrc_string_s'
            'hard_release(shard_index);\n    return value;\n}'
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
            'static inline char* __btrc_string_retain(const char* value) {\n    if (!v'
            'alue) return NULL;\n    size_t shard_index = __btrc_string_shard_index(va'
            'lue);\n    if (atomic_load_explicit(\n            &__btrc_string_shard_loc'
            'ks[shard_index].count, memory_order_acquire) == 0)\n        return (char*'
            ')value;\n    __btrc_string_shard_acquire(shard_index);\n    __btrc_string_'
            'entry* entry = *__btrc_string_slot(value);\n    if (entry) {\n        if ('
            'entry->references == SIZE_MAX) {\n            __btrc_string_shard_release'
            '(shard_index);\n            fprintf(stderr, "btrc: string reference overf'
            'low\\n");\n            exit(1);\n        }\n        entry->references++;\n   '
            ' }\n    __btrc_string_shard_release(shard_index);\n    return (char*)value'
            ';\n}'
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
            'static inline void __btrc_string_release(const char* value) {\n    if (!v'
            'alue) return;\n    size_t shard_index = __btrc_string_shard_index(value);'
            '\n    if (atomic_load_explicit(\n            &__btrc_string_shard_locks[sh'
            'ard_index].count, memory_order_acquire) == 0)\n        return;\n    __btrc'
            '_string_entry* removed = NULL;\n    __btrc_string_entry** retired_buckets'
            ' = NULL;\n    __btrc_string_shard* shard = &__btrc_string_shards[shard_in'
            'dex];\n    __btrc_string_shard_acquire(shard_index);\n    __btrc_string_en'
            'try** slot = __btrc_string_slot(value);\n    __btrc_string_entry* entry ='
            ' *slot;\n    if (entry && entry->references > 1) {\n        entry->referen'
            'ces--;\n    } else if (entry) {\n        *slot = entry->next;\n        remo'
            'ved = entry;\n        size_t next_count = atomic_load_explicit(\n         '
            '   &__btrc_string_shard_locks[shard_index].count, memory_order_relaxed) '
            '- 1;\n        atomic_store_explicit(\n            &__btrc_string_shard_loc'
            'ks[shard_index].count, next_count, memory_order_release);\n        if (ne'
            'xt_count == 0 && shard->buckets != NULL) {\n            retired_buckets ='
            ' shard->buckets;\n            shard->buckets = NULL;\n            shard->b'
            'ucket_count = 0;\n            memset(shard->inline_buckets, 0, sizeof(sha'
            'rd->inline_buckets));\n        }\n    }\n    __btrc_string_shard_release(sh'
            'ard_index);\n    if (removed) {\n        free(removed->value);\n        fre'
            'e(removed);\n    }\n    free(retired_buckets);\n}'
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
        name='__btrc_string_release_cleanup',
        c_source=(
            'static inline void __btrc_string_release_cleanup(void* value) {\n    __bt'
            'rc_string_release((const char*)value);\n}'
        ),
        depends_on=('__btrc_string_release',),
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
            'static inline size_t __btrc_string_live_count(void) {\n    size_t result '
            '= 0;\n    for (size_t i = 0; i < __BTRC_STRING_SHARD_COUNT; i++) {\n      '
            '  result += atomic_load_explicit(\n            &__btrc_string_shard_locks'
            '[i].count, memory_order_acquire);\n    }\n    return result;\n}'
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
            'rn 0;\n    /* Short strings are measured directly. A long tracked string '
            'is measured\n     * once and the answer kept on its registry entry, so a '
            'lexer or a line\n     * splitter walking a large text stays linear. */\n  '
            "  size_t length = 0;\n    while (length < 64 && s[length] != '\\0') length"
            '++;\n    if (length >= 64) {\n        length = 0;\n        size_t shard_ind'
            'ex = __btrc_string_shard_index(s);\n        if (atomic_load_explicit(\n   '
            '             &__btrc_string_shard_locks[shard_index].count, memory_order'
            '_acquire) != 0) {\n            __btrc_string_shard_acquire(shard_index);\n'
            '            __btrc_string_entry* entry = *__btrc_string_slot(s);\n       '
            '     if (entry) {\n                if (entry->length == 0) entry->length '
            '= strlen(s);\n                length = entry->length;\n            }\n     '
            '       __btrc_string_shard_release(shard_index);\n        }\n        if (l'
            'ength == 0) length = strlen(s);\n    }\n    if (length > (size_t)INT_MAX) '
            '{\n        fprintf(stderr, "btrc: string length overflow\\n"); exit(1);\n  '
            '  }\n    return (int)length;\n}'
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
            '1);\n    }\n    char* result = (char*)__btrc_safe_realloc(\n        NULL, ('
            "size_t)length + 1);\n    result[length] = '\\0';\n    char* adopted = __btr"
            'c_string_adopt(result);\n    if (!adopted) {\n        fprintf(stderr, "btr'
            'c: string allocation adoption failed\\n"); exit(1);\n    }\n    return adop'
            'ted;\n}'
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
            '- start;\n    char* result = __btrc_string_alloc(len);\n    memcpy(result,'
            ' s + start, (size_t)len);\n    return result;\n}'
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
            'ring_alloc(length);\n    memcpy(result, s + start, (size_t)length);\n    r'
            'eturn result;\n}'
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
        category='trycatch',
        name='__btrc_tls_state',
        c_source=(
            '/* One runtime serves two exception lowerings until the setjmp one is de'
            'leted\n * (docs/design/error-return-exceptions.md, section 2.2). A unit l'
            'owered for\n * error returns defines BTRC_ERROR_RETURN as 1 on its first '
            'line. Helpers\n * whose behaviour differs test it with an ordinary `if`, '
            'so both branches are\n * compiled in both modes and a helper only one bra'
            'nch calls is never unused. */\n#ifndef BTRC_ERROR_RETURN\n#define BTRC_ERR'
            'OR_RETURN 0\n#endif\n/* Every per-thread runtime variable lives in one thr'
            'ead-local record. A\n * separate _Thread_local object costs its own addre'
            "ss lookup on targets that\n * resolve thread storage out of line (Darwin'"
            's _tlv_get_addr): a cleanup\n * registration touched four of them, and th'
            "ose lookups were a quarter of the\n * self-hosted compiler's time. The C "
            'compiler folds every access to one record\n * into a single lookup per fu'
            'nction. Runtime helpers, generated code and\n * cross-unit fixtures name '
            "the record's fields directly. */\ntypedef struct {\n    /* Error-return ex"
            'ception state (docs/design/error-return-exceptions.md,\n     * section 2.'
            "2). error_pending is the record's first field: a function that\n     * ca"
            "n observe an error loads the record's address once and tests the flag\n  "
            '   * through it. foreign_wait counts the frames of this thread that are\n'
            '     * inside a call whose callee may be foreign and that test the flag '
            'when it\n     * returns. native_entry_depth is non-zero while a thread en'
            "try owns this\n     * thread's managed state. */\n    int error_pending;\n "
            '   int foreign_wait;\n    int native_entry_depth;\n    volatile int try_to'
            'p;\n    struct __btrc_try_frame** try_stack;\n    char error_msg[1024];\n  '
            '  int try_cap;\n    void* volatile launder_slot;\n    struct __btrc_cleanu'
            'p_entry* cleanup_stack;\n    int cleanup_top;\n    int cleanup_cap;\n    in'
            't tracking;\n    void** destroyed;\n    int destroyed_count;\n    int destr'
            'oyed_cap;\n    int arc_topology_depth;\n    int arc_draining;\n    int arc_'
            'stripe;\n    void* arc_deferred_head;\n    void* arc_deferred_tail;\n    vo'
            'id (*abandon_drain_callback)(void);\n    void** abandon_queue;\n    int ab'
            'andon_count;\n    int abandon_cap;\n} __btrc_tls_record;\nstatic _Thread_lo'
            'cal __btrc_tls_record __btrc_tls = {\n    .try_top = -1, .try_cap = 16, .'
            'cleanup_top = -1, .cleanup_cap = 64};'
        ),
        depends_on=(),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_try_level',
        c_source=(
            '/* __btrc_tls.try_top lives in the thread-local record __btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_trycatch_globals',
        c_source=(
            '/* btrc try/catch runtime (dynamic) */\n#if defined(__APPLE__) && __STDC_'
            "HOSTED__\n/* Darwin's setjmp saves the signal mask and the alternate-stac"
            'k state, two\n * system calls on every try frame, cleanup guard and defer'
            'red drain. A btrc\n * frame never changes either, so the BSD register-onl'
            'y variants serve; on\n * glibc, setjmp already is the register-only form.'
            ' */\n#undef setjmp\n#undef longjmp\n#define setjmp(env) _setjmp(env)\n#defin'
            'e longjmp(env, value) _longjmp(env, value)\n#endif\ntypedef struct __btrc_'
            'try_frame { jmp_buf env; } __btrc_try_frame;\n/* __btrc_tls.try_stack and'
            ' __btrc_tls.error_msg live in the thread-local record __btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state', '__btrc_try_level'),
        required_headers=('setjmp.h',),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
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
        category='trycatch',
        name='__btrc_try_capacity',
        c_source=(
            '/* __btrc_tls.try_cap lives in the thread-local record __btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_launder_state',
        c_source=(
            '/* __btrc_tls.launder_slot lives in the thread-local record __btrc_tls. '
            '*/'
        ),
        depends_on=('__btrc_tls_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_launder',
        c_source=(
            '/* Opaque pointer launder used when returning a freshly-built object\n * '
            "out of a try/catch. gcc -O2 (e.g. nix's fortify hardening) runs\n * point"
            's-to / store-merging across the setjmp(...)==0 vs catch\n * branches and,'
            ' for an object that does not otherwise escape, folds\n * the two branches'
            "' field inits together -- dropping the catch\n * object's initialization "
            "(its fields read back as the other\n * branch's values). Routing the poin"
            'ter through a volatile slot\n * forces the object to escape, which defeat'
            's that miscompilation.\n * Pure C11; the volatile access is the optimizat'
            'ion barrier. */\nstatic inline void* __btrc_launder(void* p) {\n    __btrc'
            '_tls.launder_slot = p;\n    return __btrc_tls.launder_slot;\n}'
        ),
        depends_on=('__btrc_launder_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_push_try',
        c_source=(
            'static inline void __btrc_push_try(void) {\n    if (__btrc_tls.try_cap < '
            '1) __btrc_tls.try_cap = 16;\n    if (__btrc_tls.try_top == INT_MAX) { fpr'
            'intf(stderr, "btrc: try stack overflow\\n"); exit(1); }\n    if (!__btrc_t'
            'ls.try_stack) {\n        if ((size_t)__btrc_tls.try_cap > SIZE_MAX / size'
            'of(*__btrc_tls.try_stack)) { fprintf(stderr, "btrc: try stack size overf'
            'low\\n"); exit(1); }\n        __btrc_tls.try_stack = (__btrc_try_frame**)_'
            '_btrc_safe_realloc(\n            NULL, sizeof(*__btrc_tls.try_stack) * (s'
            'ize_t)__btrc_tls.try_cap);\n        for (int i = 0; i < __btrc_tls.try_ca'
            'p; i++) __btrc_tls.try_stack[i] = NULL;\n    }\n    if (__btrc_tls.try_top'
            ' + 1 >= __btrc_tls.try_cap) {\n        if (__btrc_tls.try_cap > INT_MAX /'
            ' 2) { fprintf(stderr, "btrc: try stack capacity overflow\\n"); exit(1); }'
            '\n        int old_cap = __btrc_tls.try_cap;\n        int new_cap = __btrc_'
            'tls.try_cap * 2;\n        if ((size_t)new_cap > SIZE_MAX / sizeof(*__btrc'
            '_tls.try_stack)) { fprintf(stderr, "btrc: try stack size overflow\\n"); e'
            'xit(1); }\n        __btrc_tls.try_stack = (__btrc_try_frame**)__btrc_safe'
            '_realloc(\n            __btrc_tls.try_stack, sizeof(*__btrc_tls.try_stack'
            ') * (size_t)new_cap);\n        for (int i = old_cap; i < new_cap; i++) __'
            'btrc_tls.try_stack[i] = NULL;\n        __btrc_tls.try_cap = new_cap;\n    '
            '}\n    __btrc_tls.try_top++;\n    if (!__btrc_tls.try_stack[__btrc_tls.try'
            '_top]) {\n        __btrc_tls.try_stack[__btrc_tls.try_top] = (__btrc_try_'
            'frame*)\n            __btrc_safe_realloc(NULL, sizeof(__btrc_try_frame));'
            '\n    }\n}'
        ),
        depends_on=('__btrc_trycatch_globals', '__btrc_try_capacity', '__btrc_safe_realloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_callback_types',
        c_source=(
            '/* Type-erased ARC metadata shared by ownership paths. */\ntypedef _Atomi'
            'c int __btrc_arc_count;\ntypedef struct __btrc_arc_type __btrc_arc_type;\n'
            'typedef struct __btrc_arc_incoming __btrc_arc_incoming;\ntypedef enum {\n '
            '   __BTRC_ARC_LIVE = 1,\n    __BTRC_ARC_QUEUED = 2,\n    __BTRC_ARC_DESTRO'
            'YING = 3\n} __btrc_arc_state;\ntypedef struct __btrc_arc_header {\n    __bt'
            'rc_arc_count rc;\n    __btrc_arc_count edge_rc;\n    /* One current incomi'
            'ng-edge owner, or self as a full-snapshot sentinel. */\n    _Atomic(void*'
            ') live_witness;\n    const __btrc_arc_type* type;\n    __btrc_arc_incoming'
            '* incoming;\n    void* deferred_next;\n    unsigned char suppress_hook;\n  '
            '  _Atomic unsigned char in_suspects;\n    /* Bit 15: per-object edge spin'
            'lock; bits 0..14: active witness-walk pins. */\n    _Atomic unsigned shor'
            't pin_lock;\n    _Atomic int state;\n} __btrc_arc_header;\nstruct __btrc_ar'
            'c_incoming {\n    void* owner;\n    __btrc_arc_incoming* next;\n};\ntypedef '
            'void (*__btrc_destroy_fn)(void*);\ntypedef void* (*__btrc_arc_slot_access'
            '_fn)(\n    volatile void*, void*, void*, int);\ntypedef void (*__btrc_fiel'
            'd_visit_fn)(\n    volatile void*, __btrc_arc_slot_access_fn,\n    const __'
            'btrc_arc_type*, void*);\ntypedef void (*__btrc_visit_fn)(\n    void*, __bt'
            'rc_field_visit_fn, void*);\ntypedef void (*__btrc_hook_fn)(void*);\ntypede'
            'f int (*__btrc_hook_guard_fn)(\n    __btrc_hook_fn, void*, char*, size_t)'
            ';\ntypedef void (*__btrc_raise_fn)(const char*);\ntypedef struct {\n    con'
            'st char* name;\n    const void* methods;\n} __btrc_interface_entry;\nstruct'
            ' __btrc_arc_type {\n    __btrc_visit_fn visit;\n    __btrc_destroy_fn dest'
            'roy;\n    __btrc_hook_fn hook;\n    __btrc_hook_guard_fn guard;\n    __btrc'
            '_raise_fn raise;\n    const __btrc_interface_entry* interfaces;\n    size_'
            't interface_count;\n};'
        ),
        depends_on=(),
        required_headers=('stdatomic.h',),
        provided_types=('__btrc_arc_count', '__btrc_arc_type', '__btrc_interface_entry', '__btrc_arc_incoming', '__btrc_arc_state', '__btrc_arc_header', '__btrc_destroy_fn', '__btrc_arc_slot_access_fn', '__btrc_field_visit_fn', '__btrc_visit_fn', '__btrc_hook_fn', '__btrc_hook_guard_fn', '__btrc_raise_fn'),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_cleanup_types',
        c_source=(
            '/* Cleanup slots are opaque; generated adapters access their exact type.'
            ' */\ntypedef __btrc_destroy_fn __btrc_cleanup_fn;\ntypedef void* (*__btrc_'
            'cleanup_take_fn)(void*);\ntypedef struct __btrc_cleanup_entry { void* slo'
            't; __btrc_cleanup_take_fn take; __btrc_cleanup_fn fn; __btrc_visit_fn vi'
            'sit; int try_level; int direct; } __btrc_cleanup_entry;\n/* __btrc_tls.cl'
            'eanup_stack and __btrc_tls.cleanup_top live in the thread-local record _'
            '_btrc_tls. */'
        ),
        depends_on=('__btrc_tls_state', '__btrc_try_level', '__btrc_arc_callback_types'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_cleanup_capacity',
        c_source=(
            '/* __btrc_tls.cleanup_cap lives in the thread-local record __btrc_tls. *'
            '/'
        ),
        depends_on=('__btrc_tls_state',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_register_cleanup_kind',
        c_source=(
            'static inline void __btrc_register_cleanup_kind(\n        void* slot, __b'
            'trc_cleanup_take_fn take,\n        __btrc_cleanup_fn fn, __btrc_visit_fn '
            'visit, int direct) {\n    if (!slot || !take || (direct && !fn)) return;\n'
            '    /* Look for a superseded entry among the most recent registrations o'
            'nly.\n     *\n     * Finding one is an optimization, not a correctness req'
            'uirement:\n     * __btrc_run_cleanups takes every slot in the batch befor'
            'e running any\n     * cleanup, and a take clears the slot it reads, so a '
            'duplicate left behind\n     * reads back NULL and is skipped. What the se'
            'arch prevents is a slot that\n     * is assigned repeatedly -- a loop bod'
            'y, say -- pushing one entry per\n     * assignment, and the entry to reus'
            'e in that case is the one this scope\n     * pushed most recently. Scanni'
            'ng the whole stack to find it made every\n     * managed assignment linea'
            'r in the number of live entries: over a single\n     * compile of a thirt'
            'y-line input, the self-hosted compiler ran 1.54 billion\n     * iteration'
            's of this loop to serve 41,267 matches, averaging 99.9 iterations\n     *'
            ' per call for a 0.27% hit rate. Entries are never moved, so a window\n   '
            '  * measured down from the top is stable. Four entries catch the loop-bo'
            'dy\n     * case; a wider window only made the misses, which are the commo'
            'n case,\n     * proportionally slower (the scan was a sixth of the self-h'
            "osted\n     * compiler's time at sixteen). */\n    /* Each _Thread_local r"
            'ead is an out-of-line call on some targets, so read\n     * the ones this'
            ' path needs once. The reallocating branch below refreshes\n     * `stack`'
            ', which is the only local a resize can invalidate. */\n    const int rece'
            'nt = 4;\n    const int try_level = __btrc_tls.try_top;\n    int top = __bt'
            'rc_tls.cleanup_top;\n    __btrc_cleanup_entry* stack = __btrc_tls.cleanup'
            '_stack;\n    int oldest = top - (recent - 1);\n    if (oldest < 0) oldest '
            '= 0;\n    for (int i = top; i >= oldest; i--) {\n        __btrc_cleanup_en'
            'try* existing = &stack[i];\n        if (existing->try_level == try_level '
            '&& existing->slot == slot) {\n            existing->take = take;\n        '
            '    existing->fn = fn;\n            existing->visit = visit;\n            '
            'existing->direct = direct;\n            return;\n        }\n    }\n    if (_'
            '_btrc_tls.cleanup_cap < 1) __btrc_tls.cleanup_cap = 64;\n    if (!stack) '
            '{\n        if ((size_t)__btrc_tls.cleanup_cap > SIZE_MAX / sizeof(__btrc_'
            'cleanup_entry)) { fprintf(stderr, "btrc: cleanup stack size overflow\\n")'
            '; exit(1); }\n        stack = (__btrc_cleanup_entry*)__btrc_safe_realloc('
            '\n            NULL, sizeof(__btrc_cleanup_entry) * (size_t)__btrc_tls.cle'
            'anup_cap);\n        __btrc_tls.cleanup_stack = stack;\n    }\n    if (top ='
            '= INT_MAX) { fprintf(stderr, "btrc: cleanup stack overflow\\n"); exit(1);'
            ' }\n    if (top + 1 >= __btrc_tls.cleanup_cap) {\n        if (__btrc_tls.c'
            'leanup_cap > INT_MAX / 2) { fprintf(stderr, "btrc: cleanup stack capacit'
            'y overflow\\n"); exit(1); }\n        int new_cap = __btrc_tls.cleanup_cap '
            '* 2;\n        if ((size_t)new_cap > SIZE_MAX / sizeof(__btrc_cleanup_entr'
            'y)) { fprintf(stderr, "btrc: cleanup stack size overflow\\n"); exit(1); }'
            '\n        stack = (__btrc_cleanup_entry*)__btrc_safe_realloc(\n           '
            ' stack, sizeof(__btrc_cleanup_entry) * (size_t)new_cap);\n        __btrc_'
            'tls.cleanup_stack = stack;\n        __btrc_tls.cleanup_cap = new_cap;\n   '
            ' }\n    top++;\n    __btrc_tls.cleanup_top = top;\n    stack[top] = (__btrc'
            '_cleanup_entry){\n        slot, take, fn, visit, try_level, direct};\n}'
        ),
        depends_on=('__btrc_cleanup_types', '__btrc_cleanup_capacity', '__btrc_safe_realloc'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_register_cleanup',
        c_source=(
            'static inline void __btrc_register_cleanup(\n        void* slot, __btrc_c'
            'leanup_take_fn take,\n        __btrc_cleanup_fn fn, __btrc_visit_fn visit'
            ') {\n    __btrc_register_cleanup_kind(slot, take, fn, visit, 0);\n}'
        ),
        depends_on=('__btrc_register_cleanup_kind',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_register_direct_cleanup',
        c_source=(
            'static inline void __btrc_register_direct_cleanup(\n        void* slot, _'
            '_btrc_cleanup_take_fn take, __btrc_cleanup_fn fn) {\n    __btrc_register_'
            'cleanup_kind(slot, take, fn, NULL, 1);\n}'
        ),
        depends_on=('__btrc_register_cleanup_kind',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_suspect_state',
        c_source=(
            '/* ARC cycle detection: suspect buffer */\nstatic void** __btrc_suspects '
            '= NULL;\nstatic int __btrc_suspect_count = 0;\nstatic _Atomic int __btrc_s'
            'uspect_count_atomic = 0;\nstatic __btrc_visit_fn* __btrc_visit_table = NU'
            'LL;\nstatic __btrc_destroy_fn* __btrc_destroy_table = NULL;\nstatic void**'
            ' __btrc_suspect_keys = NULL;\n/* Buffer index of the suspect held at each'
            ' hash slot, so forgetting one never\n * scans the buffer. */\nstatic int* '
            '__btrc_suspect_slots = NULL;\nstatic int __btrc_suspect_key_cap = 0;'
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
            'static int __btrc_suspect_cap = 0;'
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
            'static size_t __btrc_ptr_hash(const void* ptr) {\n    uintptr_t value = ('
            'uintptr_t)ptr;\n    value ^= value >> 17;\n    value ^= value >> 9;\n    re'
            'turn (size_t)value;\n}'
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
            'itizer)\n#define __BTRC_ARC_CHECKS 1\n#endif\n#endif\nstatic inline void __b'
            'trc_arc_validate(void* object) {\n#if !defined(__BTRC_ARC_CHECKS)\n    (vo'
            'id)object;\n    return;\n#endif\n    if (!object) return;\n    __btrc_arc_he'
            'ader* header = __btrc_arc_header_of(object);\n    int state = atomic_load'
            '_explicit(&header->state, memory_order_acquire);\n    int erc = atomic_lo'
            'ad_explicit(&header->edge_rc, memory_order_acquire);\n    int rc = atomic'
            '_load_explicit(&header->rc, memory_order_acquire);\n    void* witness = a'
            'tomic_load_explicit(&header->live_witness, memory_order_relaxed);\n    in'
            't live = state == __BTRC_ARC_LIVE\n        && rc > 0 && erc >= 0\n        '
            '&& erc <= rc\n        && header->deferred_next == NULL && !header->suppre'
            'ss_hook;\n    int queued = state == __BTRC_ARC_QUEUED\n        && rc == 0 '
            '&& erc == 0\n        && witness == NULL && header->incoming == NULL;\n    '
            'int destroying = state == __BTRC_ARC_DESTROYING\n        && rc == 0 && er'
            'c == 0\n        && witness == NULL && header->incoming == NULL\n        &&'
            ' header->deferred_next == NULL && !header->suppress_hook;\n    if ((!live'
            ' && !queued && !destroying) || !header->type\n            || !header->typ'
            'e->destroy\n            || (header->type->hook\n                && (!heade'
            'r->type->guard || !header->type->raise))) {\n        fprintf(stderr, "btr'
            'c: invalid ARC header\\n");\n        exit(1);\n    }\n}'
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
            'static inline void __btrc_arc_validate_unlocked(void* object) {\n#if !def'
            'ined(__BTRC_ARC_CHECKS)\n    (void)object;\n    return;\n#endif\n    if (!ob'
            'ject) return;\n    __btrc_arc_header* header = __btrc_arc_header_of(objec'
            't);\n    int state = atomic_load_explicit(&header->state, memory_order_ac'
            'quire);\n    int rc = atomic_load_explicit(&header->rc, memory_order_acqu'
            'ire);\n    int erc = atomic_load_explicit(&header->edge_rc, memory_order_'
            'acquire);\n    int live = state == __BTRC_ARC_LIVE\n        && rc > 0 && e'
            'rc >= 0\n        && header->deferred_next == NULL && !header->suppress_ho'
            'ok;\n    int queued = state == __BTRC_ARC_QUEUED && rc == 0 && erc == 0;\n'
            '    int destroying = state == __BTRC_ARC_DESTROYING\n        && rc == 0 &'
            '& erc == 0\n        && header->deferred_next == NULL && !header->suppress'
            '_hook;\n    if ((!live && !queued && !destroying) || !header->type\n      '
            '      || !header->type->destroy\n            || (header->type->hook\n     '
            '           && (!header->type->guard || !header->type->raise))) {\n       '
            ' fprintf(stderr, "btrc: invalid ARC header\\n");\n        exit(1);\n    }\n}'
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
            'static int __btrc_suspect_next_capacity(\n        int capacity, const cha'
            'r* message) {\n    if (capacity < 0 || capacity > INT_MAX / 2) {\n        '
            'fprintf(stderr, "btrc: %s\\n", message);\n        exit(1);\n    }\n    retur'
            'n capacity ? capacity * 2 : 256;\n}\nstatic size_t __btrc_suspect_capacity'
            '_bytes(\n        int capacity, size_t element_size, const char* message) '
            '{\n    if (capacity < 0 || (element_size != 0\n            && (size_t)capa'
            'city > SIZE_MAX / element_size)) {\n        fprintf(stderr, "btrc: %s\\n",'
            ' message);\n        exit(1);\n    }\n    return (size_t)capacity * element_'
            'size;\n}\nstatic void __btrc_grow_suspect_keys_locked(void) {\n    int cap '
            '= __btrc_suspect_next_capacity(\n        __btrc_suspect_key_cap, "cycle s'
            'uspect hash overflow");\n    size_t bytes = __btrc_suspect_capacity_bytes'
            '(\n        cap, sizeof(void*), "cycle suspect hash size overflow");\n    s'
            'ize_t slot_bytes = __btrc_suspect_capacity_bytes(\n        cap, sizeof(in'
            't), "cycle suspect hash size overflow");\n    void** keys = (void**)__btr'
            'c_safe_calloc(1, bytes);\n    int* slots = (int*)__btrc_safe_calloc(1, sl'
            'ot_bytes);\n    for (int i = 0; i < __btrc_suspect_count; i++) {\n        '
            'size_t index = __btrc_ptr_hash(__btrc_suspects[i]) & ((size_t)cap - 1);\n'
            '        while (keys[index]) index = (index + 1) & ((size_t)cap - 1);\n   '
            '     keys[index] = __btrc_suspects[i];\n        slots[index] = i;\n    }\n '
            '   free(__btrc_suspect_keys);\n    free(__btrc_suspect_slots);\n    __btrc'
            '_suspect_keys = keys;\n    __btrc_suspect_slots = slots;\n    __btrc_suspe'
            'ct_key_cap = cap;\n}\nstatic inline void __btrc_suspect_locked(void* obj, '
            '__btrc_visit_fn visit,\n                           __btrc_destroy_fn dest'
            'roy) {\n    if (!obj) return;\n    __btrc_arc_validate(obj);\n    __btrc_ar'
            'c_header* header = __btrc_arc_header_of(obj);\n    if (atomic_load_explic'
            'it(&header->rc, memory_order_acquire)\n            > atomic_load_explicit'
            '(&header->edge_rc, memory_order_acquire))\n        return;\n    __btrc_arc'
            '_type fallback = {\n        .visit = visit, .destroy = destroy,\n        .'
            'hook = NULL, .guard = NULL, .raise = NULL};\n    const __btrc_arc_type* t'
            'ype = __btrc_arc_type_of(obj, &fallback);\n    if (!type || !type->visit '
            '|| !type->destroy) return;\n    if (__btrc_suspect_count < 0 || __btrc_su'
            'spect_count == INT_MAX\n            || __btrc_suspect_cap < 0\n           '
            ' || __btrc_suspect_count > __btrc_suspect_cap) {\n        fprintf(stderr,'
            ' "btrc: cycle suspect overflow\\n");\n        exit(1);\n    }\n    if (__btr'
            'c_suspect_key_cap == 0\n            || __btrc_suspect_count >= __btrc_sus'
            'pect_key_cap / 2)\n        __btrc_grow_suspect_keys_locked();\n    size_t '
            'key = __btrc_ptr_hash(obj)\n        & ((size_t)__btrc_suspect_key_cap - 1'
            ');\n    while (__btrc_suspect_keys[key]) {\n        if (__btrc_suspect_key'
            's[key] == obj) return;\n        key = (key + 1) & ((size_t)__btrc_suspect'
            '_key_cap - 1);\n    }\n    if (__btrc_suspect_count >= __btrc_suspect_cap)'
            ' {\n        int new_cap = __btrc_suspect_next_capacity(\n            __btr'
            'c_suspect_cap, "cycle suspect overflow");\n        size_t object_bytes = '
            '__btrc_suspect_capacity_bytes(\n            new_cap, sizeof(void*), "cycl'
            'e suspect size overflow");\n        size_t visit_bytes = __btrc_suspect_c'
            'apacity_bytes(\n            new_cap, sizeof(__btrc_visit_fn),\n           '
            ' "cycle suspect size overflow");\n        size_t destroy_bytes = __btrc_s'
            'uspect_capacity_bytes(\n            new_cap, sizeof(__btrc_destroy_fn),\n '
            '           "cycle suspect size overflow");\n        __btrc_suspects = (vo'
            'id**)__btrc_safe_realloc(\n            __btrc_suspects, object_bytes);\n  '
            '      __btrc_visit_table = (__btrc_visit_fn*)__btrc_safe_realloc(\n      '
            '      __btrc_visit_table, visit_bytes);\n        __btrc_destroy_table = ('
            '__btrc_destroy_fn*)__btrc_safe_realloc(\n            __btrc_destroy_table'
            ', destroy_bytes);\n        __btrc_suspect_cap = new_cap;\n    }\n    __btrc'
            '_suspects[__btrc_suspect_count] = obj;\n    __btrc_visit_table[__btrc_sus'
            'pect_count] = type->visit;\n    __btrc_destroy_table[__btrc_suspect_count'
            '] = type->destroy;\n    __btrc_suspect_keys[key] = obj;\n    __btrc_suspec'
            't_slots[key] = __btrc_suspect_count;\n    __btrc_suspect_count++;\n    ato'
            'mic_store_explicit(&header->in_suspects, 1, memory_order_release);\n    a'
            'tomic_store_explicit(\n        &__btrc_suspect_count_atomic, __btrc_suspe'
            'ct_count, memory_order_release);\n}'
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
            'static int __btrc_arc_incoming_teardown_pending(\n        void* object) {'
            '\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    if (!'
            'header->incoming) return 0;\n    for (__btrc_arc_incoming* edge = header-'
            '>incoming;\n            edge; edge = edge->next) {\n        void* owner = '
            'edge->owner;\n        if (!owner || owner == object) return 0;\n        __'
            'btrc_arc_validate_unlocked(owner);\n        if (atomic_load_explicit(\n   '
            '             &__btrc_arc_header_of(owner)->state, memory_order_acquire)\n'
            '                != __BTRC_ARC_DESTROYING)\n            return 0;\n    }\n  '
            '  return 1;\n}'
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
            '/* Scratch state for exact reverse-root classification. */\nstatic void**'
            ' __btrc_reverse_queue = NULL;\nstatic int __btrc_reverse_queue_cap = 0;\ns'
            'tatic void** __btrc_reverse_keys = NULL;\nstatic unsigned int* __btrc_rev'
            'erse_marks = NULL;\nstatic int __btrc_reverse_key_cap = 0;\nstatic _Atomic'
            ' int __btrc_reverse_count = 0;\nstatic unsigned int __btrc_reverse_epoch '
            '= 0;'
        ),
        depends_on=(),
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
            't++] = object;\n    *count_ref = count;\n    atomic_store_explicit(&__btrc'
            '_reverse_count, count, memory_order_relaxed);\n    return 1;\n}\nstatic int'
            ' __btrc_arc_reverse_proves_live(void* object) {\n    int count = 0;\n    a'
            'tomic_store_explicit(&__btrc_reverse_count, 0, memory_order_relaxed);\n  '
            '  __btrc_reverse_epoch++;\n    if (__btrc_reverse_epoch == 0) {\n        i'
            'f (__btrc_reverse_marks) {\n            size_t bytes = __btrc_reverse_cap'
            'acity_bytes(\n                __btrc_reverse_key_cap, sizeof(unsigned int'
            '),\n                "reverse ARC hash size overflow");\n            memset'
            '(__btrc_reverse_marks, 0, bytes);\n        }\n        __btrc_reverse_epoch'
            ' = 1;\n    }\n    void* preferred = object;\n    while (preferred && __btrc'
            '_reverse_add(preferred, &count)) {\n        __btrc_arc_validate(preferred'
            ');\n        __btrc_arc_header* header = __btrc_arc_header_of(preferred);\n'
            '        if (atomic_load_explicit(&header->rc, memory_order_acquire)\n    '
            '            > atomic_load_explicit(&header->edge_rc, memory_order_acquir'
            'e))\n            return 1;\n        void* witness = atomic_load_explicit(&'
            'header->live_witness, memory_order_acquire);\n        if (witness == pref'
            'erred) break;\n        preferred = witness;\n    }\n    for (int head = 0; '
            'head < count; head++) {\n        void* current = __btrc_reverse_queue[hea'
            'd];\n        __btrc_arc_validate(current);\n        __btrc_arc_header* hea'
            'der = __btrc_arc_header_of(current);\n        if (atomic_load_explicit(&h'
            'eader->rc, memory_order_acquire)\n                > atomic_load_explicit('
            '&header->edge_rc, memory_order_acquire))\n            return 1;\n        f'
            'or (__btrc_arc_incoming* edge = header->incoming;\n                edge; '
            'edge = edge->next)\n            __btrc_reverse_add(edge->owner, &count);\n'
            '    }\n    return 0;\n}'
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
            '    }\n    int last = --__btrc_suspect_count;\n    atomic_store_explicit(\n'
            '        &__btrc_arc_header_of(obj)->in_suspects, 0, memory_order_release'
            ');\n    atomic_store_explicit(\n        &__btrc_suspect_count_atomic, __bt'
            'rc_suspect_count, memory_order_release);\n    if (index == last) return;\n'
            '    void* moved = __btrc_suspects[last];\n    __btrc_suspects[index] = mo'
            'ved;\n    __btrc_visit_table[index] = __btrc_visit_table[last];\n    __btr'
            'c_destroy_table[index] = __btrc_destroy_table[last];\n    size_t moved_sl'
            'ot = __btrc_ptr_hash(moved) & mask;\n    while (__btrc_suspect_keys[moved'
            '_slot] != moved) {\n        if (!__btrc_suspect_keys[moved_slot]) {\n     '
            '       fprintf(stderr, "btrc: cycle suspect hash lost a suspect\\n");\n   '
            '         exit(1);\n        }\n        moved_slot = (moved_slot + 1) & mask'
            ';\n    }\n    __btrc_suspect_slots[moved_slot] = index;\n}'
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
            ' record __btrc_tls. */\n\nstatic _Noreturn void __btrc_arc_raise_unlocked('
            '\n        const __btrc_arc_type* type, const char* message) {\n    /* An e'
            'rror return needs a guard after the call that raised, and none\n     * fo'
            'llows a helper that reaches this: under that lowering the failure is\n   '
            '  * fatal where it happens. */\n    if (!BTRC_ERROR_RETURN && type && typ'
            'e->raise) type->raise(message);\n    fprintf(stderr, "Unhandled exception'
            ': %s\\n", message);\n    exit(1);\n}\n\nstatic void __btrc_arc_enqueue_locked'
            '(void* object) {\n    __btrc_arc_header* header = __btrc_arc_header_of(ob'
            'ject);\n    if (atomic_load_explicit(&header->state, memory_order_acquire'
            ') != __BTRC_ARC_LIVE\n            || atomic_load_explicit(&header->rc, me'
            'mory_order_acquire) != 0\n            || atomic_load_explicit(&header->ed'
            'ge_rc, memory_order_acquire) != 0\n            || header->incoming != NUL'
            'L || header->deferred_next != NULL) {\n        fprintf(stderr, "btrc: inv'
            'alid ARC enqueue\\n");\n        exit(1);\n    }\n    atomic_store_explicit(&'
            'header->live_witness, NULL, memory_order_relaxed);\n    atomic_store_expl'
            'icit(&header->state, __BTRC_ARC_QUEUED, memory_order_release);\n    if (_'
            '_btrc_tls.arc_deferred_tail) {\n        __btrc_arc_header_of(__btrc_tls.a'
            'rc_deferred_tail)->deferred_next = object;\n    } else {\n        __btrc_t'
            'ls.arc_deferred_head = object;\n    }\n    __btrc_tls.arc_deferred_tail = '
            'object;\n}'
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
            '/* Striped reader-writer snapshot gate + per-object inline header locks.'
            '\n *\n * Pure C11 stdatomic.h so --freestanding builds need no platform lo'
            'ck headers.\n * Lock order (strictly ascending):\n *   Level 0: Snapshot G'
            'ate (mutator stripe shared vs lock_raw + snapshotting exclusive)\n *   Le'
            'vel 1: Slot lock (__btrc_arc_shared.slot_locks[0..511], at most one)\n * '
            '  Level 2: Per-object header locks (header->pin_lock bit 15, ascending a'
            'ddress order)\n *   Level 3: Suspect table lock (__btrc_arc_shared.suspec'
            't_lock) */\n#define __BTRC_ARC_STRIPE_COUNT 64\n#define __BTRC_ARC_SLOT_LO'
            'CK_STRIPES 512\n#define __BTRC_ARC_OBJ_LOCK_BIT ((unsigned short)0x8000u)'
            '\n#define __BTRC_ARC_PIN_MASK ((unsigned short)0x7FFFu)\n\ntypedef struct _'
            '_btrc_arc_stripe {\n    _Alignas(128) _Atomic int active;\n    _Atomic int'
            ' topo_entering;\n    _Atomic int topology;\n    _Atomic int drains;\n    _A'
            'tomic int unwinds;\n} __btrc_arc_stripe;\n\ntypedef struct __btrc_arc_pad_l'
            'ock {\n    _Alignas(128) _Atomic int word;\n} __btrc_arc_pad_lock;\n\ntypede'
            'f struct __btrc_arc_shared_locks {\n    __btrc_arc_stripe stripes[__BTRC_'
            'ARC_STRIPE_COUNT];\n    __btrc_arc_pad_lock slot_locks[__BTRC_ARC_SLOT_LO'
            'CK_STRIPES];\n    _Alignas(128) _Atomic int suspect_lock;\n    _Atomic uns'
            'igned int next_stripe;\n} __btrc_arc_shared_locks;\n\nstatic _Atomic int __'
            'btrc_arc_lock_word = 0;\nstatic __btrc_arc_shared_locks __btrc_arc_shared'
            ';\n\nstatic inline void __btrc_arc_lock_relax(void) {\n#if defined(__aarch6'
            '4__) || defined(__arm__)\n    __asm__ __volatile__("yield" ::: "memory");'
            '\n#elif (defined(__x86_64__) || defined(__i386__)) && (defined(__GNUC__) '
            '|| defined(__clang__))\n    __asm__ __volatile__("pause" ::: "memory");\n#'
            'endif\n}\n\nstatic inline void __btrc_arc_spin_lock(_Atomic int* word) {\n  '
            '  for (;;) {\n        if (!atomic_exchange_explicit(word, 1, memory_order'
            '_acquire))\n            return;\n        while (atomic_load_explicit(word,'
            ' memory_order_relaxed))\n            __btrc_arc_lock_relax();\n    }\n}\n\nst'
            'atic inline void __btrc_arc_spin_unlock(_Atomic int* word) {\n    atomic_'
            'store_explicit(word, 0, memory_order_release);\n}\n\nstatic void __btrc_arc'
            '_lock_raw(void) {\n    __btrc_arc_spin_lock(&__btrc_arc_lock_word);\n}\n\nst'
            'atic void __btrc_arc_unlock_raw(void) {\n    __btrc_arc_spin_unlock(&__bt'
            'rc_arc_lock_word);\n}\n\nstatic inline size_t __btrc_arc_my_stripe(void) {\n'
            '    int stripe = __btrc_tls.arc_stripe;\n    if (stripe > 0) return (size'
            '_t)(stripe - 1);\n    size_t assigned = (size_t)atomic_fetch_add_explicit'
            '(\n        &__btrc_arc_shared.next_stripe, 1u, memory_order_relaxed)\n    '
            '    & (__BTRC_ARC_STRIPE_COUNT - 1);\n    __btrc_tls.arc_stripe = (int)(a'
            'ssigned + 1);\n    return assigned;\n}\n\nstatic inline void __btrc_arc_drai'
            'n_all_mutators(void) {\n    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUN'
            'T; i++) {\n        while (atomic_load_explicit(\n                &__btrc_a'
            'rc_shared.stripes[i].active, memory_order_seq_cst) != 0)\n            __b'
            'trc_arc_lock_relax();\n    }\n}\n\nstatic inline int __btrc_arc_any_topology'
            '_active(void) {\n    for (size_t i = 0; i < __BTRC_ARC_STRIPE_COUNT; i++)'
            ' {\n        while (atomic_load_explicit(\n                &__btrc_arc_shar'
            'ed.stripes[i].topo_entering, memory_order_seq_cst) != 0)\n            __b'
            'trc_arc_lock_relax();\n        if (atomic_load_explicit(\n                '
            '&__btrc_arc_shared.stripes[i].topology, memory_order_seq_cst) != 0)\n    '
            '        return 1;\n    }\n    return 0;\n}\n\n#define __btrc_arc_suspect_lock'
            '() \\\n    __btrc_arc_spin_lock(&__btrc_arc_shared.suspect_lock)\n#define _'
            '_btrc_arc_suspect_unlock() \\\n    __btrc_arc_spin_unlock(&__btrc_arc_shar'
            'ed.suspect_lock)\n#define __btrc_arc_slot_stripe(ptr) \\\n    ((size_t)(((('
            'uintptr_t)(ptr) >> 4) ^ ((uintptr_t)(ptr) >> 13) \\\n        ^ ((uintptr_t'
            ')(ptr) >> 22)) & (__BTRC_ARC_SLOT_LOCK_STRIPES - 1)))\n#define __btrc_arc'
            '_slot_lock(stripe) \\\n    __btrc_arc_spin_lock(&__btrc_arc_shared.slot_lo'
            'cks[(stripe)].word)\n#define __btrc_arc_slot_unlock(stripe) \\\n    __btrc_'
            'arc_spin_unlock(&__btrc_arc_shared.slot_locks[(stripe)].word)\n#define __'
            'btrc_arc_obj_lock(object) do { \\\n    _Atomic unsigned short* __btrc_pl ='
            ' &__btrc_arc_header_of(object)->pin_lock; \\\n    for (;;) { \\\n        if '
            '(!(atomic_fetch_or_explicit( \\\n                __btrc_pl, __BTRC_ARC_OBJ'
            '_LOCK_BIT, memory_order_acquire) \\\n                & __BTRC_ARC_OBJ_LOCK'
            '_BIT)) \\\n            break; \\\n        while (atomic_load_explicit(__btrc'
            '_pl, memory_order_relaxed) \\\n                & __BTRC_ARC_OBJ_LOCK_BIT) '
            '\\\n            __btrc_arc_lock_relax(); \\\n    } \\\n} while (0)\n#define __b'
            'trc_arc_obj_unlock(object) \\\n    ((void)atomic_fetch_and_explicit( \\\n   '
            '     &__btrc_arc_header_of(object)->pin_lock, \\\n        __BTRC_ARC_PIN_M'
            'ASK, memory_order_release))\n#define __btrc_arc_lock_objs(a, b, c, out, c'
            'ount_out) do { \\\n    void* __btrc_raw[3]; \\\n    int __btrc_n = 0; \\\n    '
            'if ((a)) __btrc_raw[__btrc_n++] = (a); \\\n    if ((b)) __btrc_raw[__btrc_'
            'n++] = (b); \\\n    if ((c)) __btrc_raw[__btrc_n++] = (c); \\\n    for (int '
            '__btrc_i = 1; __btrc_i < __btrc_n; __btrc_i++) { \\\n        void* __btrc_'
            'key = __btrc_raw[__btrc_i]; \\\n        int __btrc_j = __btrc_i - 1; \\\n   '
            '     while (__btrc_j >= 0 \\\n                && (uintptr_t)__btrc_raw[__b'
            'trc_j] > (uintptr_t)__btrc_key) { \\\n            __btrc_raw[__btrc_j + 1]'
            ' = __btrc_raw[__btrc_j]; \\\n            __btrc_j--; \\\n        } \\\n       '
            ' __btrc_raw[__btrc_j + 1] = __btrc_key; \\\n    } \\\n    int __btrc_cnt = 0'
            '; \\\n    for (int __btrc_i = 0; __btrc_i < __btrc_n; __btrc_i++) { \\\n    '
            '    if (__btrc_cnt == 0 || __btrc_raw[__btrc_i] != (out)[__btrc_cnt - 1]'
            ') { \\\n            (out)[__btrc_cnt] = __btrc_raw[__btrc_i]; \\\n          '
            '  __btrc_arc_obj_lock((out)[__btrc_cnt]); \\\n            __btrc_cnt++; \\\n'
            '        } \\\n    } \\\n    (count_out) = __btrc_cnt; \\\n} while (0)\n#define '
            '__btrc_arc_unlock_objs(objs, count) do { \\\n    for (int __btrc_i = (coun'
            't) - 1; __btrc_i >= 0; __btrc_i--) \\\n        __btrc_arc_obj_unlock((objs'
            ')[__btrc_i]); \\\n} while (0)'
        ),
        depends_on=('__btrc_tls_state', '__btrc_arc_header_of'),
        required_headers=('stdatomic.h', 'stdint.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_arc_snapshot_state',
        c_source=(
            'static _Atomic int __btrc_arc_snapshotting = 0;'
        ),
        depends_on=(),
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
            'static _Atomic int __btrc_arc_shutdown = 0;'
        ),
        depends_on=(),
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
            'static inline void __btrc_arc_mutator_enter(size_t stripe) {\n    if (__b'
            'trc_tls.arc_topology_depth > 0) return;\n    for (;;) {\n        if (atomi'
            'c_load_explicit(&__btrc_arc_shutdown, memory_order_relaxed)) {\n         '
            '   fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n            '
            'exit(1);\n        }\n        atomic_fetch_add_explicit(\n            &__btr'
            'c_arc_shared.stripes[stripe].active, 1, memory_order_seq_cst);\n        i'
            'f (!atomic_load_explicit(\n                &__btrc_arc_snapshotting, memo'
            'ry_order_seq_cst))\n            return;\n        atomic_fetch_sub_explicit'
            '(\n            &__btrc_arc_shared.stripes[stripe].active, 1, memory_order'
            '_release);\n        while (atomic_load_explicit(\n                &__btrc_'
            'arc_snapshotting, memory_order_acquire))\n            __btrc_arc_lock_rel'
            'ax();\n    }\n}\n\nstatic inline void __btrc_arc_mutator_leave(size_t stripe'
            ') {\n    if (__btrc_tls.arc_topology_depth > 0) return;\n    atomic_fetch_'
            'sub_explicit(\n        &__btrc_arc_shared.stripes[stripe].active, 1, memo'
            'ry_order_release);\n}'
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
            '\n/* ARC cycle collector: typed graph snapshot, O(vertices + edges). */\nt'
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
            'ycle_scratch;\nstatic int __btrc_collecting = 0;\n'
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
            't->slot_cap);\n}\n'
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
            'static void __btrc_arc_unregister_incoming(\n        void* object, void* '
            'owner) {\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n '
            '   if (!owner) {\n        atomic_store_explicit(&header->live_witness, NU'
            'LL, memory_order_release);\n        return;\n    }\n    if (!header->type |'
            '| !header->type->visit) return;\n    __btrc_arc_incoming** link = &header'
            '->incoming;\n    while (*link && (*link)->owner != owner) link = &(*link)'
            '->next;\n    if (!*link) {\n        fprintf(stderr, "btrc: missing managed'
            ' incoming edge\\n");\n        exit(1);\n    }\n    __btrc_arc_incoming* remo'
            'ved = *link;\n    *link = removed->next;\n    free(removed);\n    void* wit'
            'ness = atomic_load_explicit(&header->live_witness, memory_order_relaxed)'
            ';\n    if (witness == object || witness == owner) {\n        void* replace'
            'ment = NULL;\n        for (__btrc_arc_incoming* edge = header->incoming;\n'
            '                edge; edge = edge->next) {\n            if (edge->owner !'
            '= object) {\n                replacement = edge->owner;\n                b'
            'reak;\n            }\n        }\n        atomic_store_explicit(&header->liv'
            'e_witness, replacement, memory_order_release);\n    }\n}'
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
        name='__btrc_arc_snapshot_gate_state',
        c_source=(
            '/* Publish snapshot intent before waiting for topology owners. */\nstatic'
            ' _Atomic int __btrc_arc_snapshot_pending = 0;'
        ),
        depends_on=(),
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
            'static _Atomic int __btrc_arc_topology_active = 0;\nstatic _Atomic int __'
            'btrc_arc_topology_flush_pending = 0;'
        ),
        depends_on=(),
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
            'static void __btrc_cycle_snapshot_edge(\n        volatile void* slot_stor'
            'age, __btrc_arc_slot_access_fn access,\n        const __btrc_arc_type* ty'
            'pe, void* opaque) {\n    __btrc_cycle_context* context = (__btrc_cycle_co'
            'ntext*)opaque;\n    if (!slot_storage || !access) return;\n    void* objec'
            't = access(slot_storage, NULL, NULL, 0);\n    if (!object) return;\n    if'
            ' (__btrc_cycle_find_slot(context, slot_storage) >= 0) return;\n    if (co'
            'ntext->slot_cap == 0\n            || context->edge_count >= context->slot'
            '_cap / 2)\n        __btrc_cycle_grow_slots(context);\n    int target = __b'
            'trc_cycle_add_object(context, object, type);\n    if (context->vertices[t'
            'arget].internal == INT_MAX)\n        __btrc_cycle_fail("cycle incoming-ed'
            'ge overflow");\n    context->vertices[target].internal++;\n    __btrc_cycl'
            'e_vertex* target_vertex = &context->vertices[target];\n    if (target_ver'
            'tex->state == 0) {\n        __btrc_arc_header* header =\n            __btr'
            'c_arc_header_of(target_vertex->object);\n        if (atomic_load_explicit'
            '(&header->rc, memory_order_acquire)\n                > atomic_load_explic'
            'it(&header->edge_rc, memory_order_acquire)) {\n            target_vertex-'
            '>state = 2;\n            target_vertex->live = 1;\n        } else {\n      '
            '      target_vertex->state = 3;\n            __btrc_cycle_push_queue(cont'
            'ext, target);\n        }\n    }\n    if (context->edge_count < 0 || context'
            '->edge_count == INT_MAX)\n        __btrc_cycle_fail("cycle edge overflow"'
            ');\n    __btrc_cycle_reserve_edges(context, context->edge_count + 1);\n   '
            ' int edge = context->edge_count++;\n    context->edges[edge] = (__btrc_cy'
            'cle_edge){\n        slot_storage, access, context->source, target,\n      '
            '  context->vertices[context->source].first_edge};\n    context->vertices['
            'context->source].first_edge = edge;\n    size_t slot = __btrc_ptr_hash((c'
            'onst void*)slot_storage)\n        & ((size_t)context->slot_cap - 1);\n    '
            'while (context->slot_marks[slot] == context->slot_epoch)\n        slot = '
            '(slot + 1) & ((size_t)context->slot_cap - 1);\n    context->slot_marks[sl'
            'ot] = context->slot_epoch;\n    context->slot_keys[slot] = slot_storage;\n'
            '    context->slot_values[slot] = edge;\n}\nstatic void __btrc_cycle_snapsh'
            'ot(__btrc_cycle_context* context) {\n    int seeds = __btrc_suspect_count'
            ';\n    for (int i = 0; i < seeds; i++) {\n        void* object = __btrc_su'
            'spects[i];\n        if (!object) continue;\n        __btrc_arc_header* hea'
            'der = __btrc_arc_header_of(object);\n        atomic_store_explicit(&heade'
            'r->in_suspects, 0, memory_order_release);\n        __btrc_arc_validate(ob'
            'ject);\n        if (atomic_load_explicit(&header->rc, memory_order_acquir'
            'e)\n                > atomic_load_explicit(&header->edge_rc, memory_order'
            '_acquire))\n            continue;\n        __btrc_arc_type fallback = {\n  '
            '          .visit = __btrc_visit_table[i],\n            .destroy = __btrc_'
            'destroy_table[i],\n            .hook = NULL, .guard = NULL, .raise = NULL'
            '};\n        int root = __btrc_cycle_add_object(context, object, &fallback'
            ');\n        if (context->vertices[root].state == 0) {\n            context'
            '->vertices[root].state = 3;\n            __btrc_cycle_push_queue(context,'
            ' root);\n        }\n    }\n    __btrc_suspect_count = 0;\n    atomic_store_e'
            'xplicit(&__btrc_suspect_count_atomic, 0, memory_order_release);\n    if ('
            '__btrc_suspect_keys) {\n        size_t bytes = __btrc_cycle_capacity_byte'
            's(\n            __btrc_suspect_key_cap, sizeof(void*),\n            "cycle'
            ' suspect hash size overflow");\n        memset(__btrc_suspect_keys, 0, by'
            'tes);\n    }\n    int head = 0;\n    while (head < context->queue_count) {\n'
            '        int scanned = context->queue[head++];\n        __btrc_cycle_verte'
            'x* vertex = &context->vertices[scanned];\n        if (vertex->state != 3)'
            ' continue;\n        __btrc_arc_validate(vertex->object);\n        __btrc_a'
            'rc_header* header = __btrc_arc_header_of(vertex->object);\n        if (at'
            'omic_load_explicit(&header->rc, memory_order_acquire)\n                > '
            'atomic_load_explicit(&header->edge_rc, memory_order_acquire)) {\n        '
            '    vertex->state = 2;\n            vertex->live = 1;\n            continu'
            'e;\n        }\n        vertex->state = 1;\n        vertex->live = 0;\n      '
            '  if (!vertex->visit) continue;\n        context->source = scanned;\n     '
            '   vertex->visit(vertex->object, __btrc_cycle_snapshot_edge, context);\n '
            '   }\n}\nstatic void __btrc_cycle_mark_live(__btrc_cycle_context* context)'
            ' {\n    __btrc_cycle_reserve_queue(context, context->vertex_count);\n    i'
            'nt head = 0;\n    int tail = 0;\n    for (int i = 0; i < context->vertex_c'
            'ount; i++) {\n        __btrc_cycle_vertex* vertex = &context->vertices[i]'
            ';\n        __btrc_arc_validate(vertex->object);\n        int rc = atomic_l'
            'oad_explicit(\n            &__btrc_arc_header_of(vertex->object)->rc, mem'
            'ory_order_acquire);\n        if (rc < vertex->internal)\n            __btr'
            'c_cycle_fail("reference count below internal edge count");\n        if (v'
            'ertex->live || rc > vertex->internal) {\n            vertex->live = 1;\n  '
            '          context->queue[tail++] = i;\n        }\n    }\n    while (head < '
            'tail) {\n        int source = context->queue[head++];\n        for (int ed'
            'ge = context->vertices[source].first_edge;\n                edge >= 0; ed'
            'ge = context->edges[edge].next) {\n            int target = context->edge'
            's[edge].target;\n            if (!context->vertices[target].live) {\n     '
            '           context->vertices[target].live = 1;\n                context->'
            'queue[tail++] = target;\n            }\n        }\n    }\n    for (int i = 0'
            '; i < context->vertex_count; i++) {\n        __btrc_cycle_vertex* vertex '
            '= &context->vertices[i];\n        __btrc_arc_header* header =\n           '
            ' __btrc_arc_header_of(vertex->object);\n        if (!vertex->live) {\n    '
            '        atomic_store_explicit(&header->live_witness, NULL, memory_order_'
            'release);\n        } else if (atomic_load_explicit(&header->rc, memory_or'
            'der_acquire)\n                == atomic_load_explicit(&header->edge_rc, m'
            'emory_order_acquire)\n                && !atomic_load_explicit(&header->l'
            'ive_witness, memory_order_acquire)) {\n            atomic_store_explicit('
            '&header->live_witness, vertex->object, memory_order_release);\n        }\n'
            '    }\n}\nstatic void __btrc_cycle_reclaim(__btrc_cycle_context* context) '
            '{\n    for (int i = 0; i < context->edge_count; i++) {\n        __btrc_cyc'
            'le_edge* edge = &context->edges[i];\n        if (context->vertices[edge->'
            'source].live) continue;\n        void* target_object = context->vertices['
            'edge->target].object;\n        if (edge->access(edge->slot_storage,\n     '
            '           target_object, NULL, 1) != target_object)\n            __btrc_'
            'cycle_fail("managed graph changed during cycle collection");\n        __b'
            'trc_arc_unregister_incoming(\n            context->vertices[edge->target]'
            '.object,\n            context->vertices[edge->source].object);\n        __'
            'btrc_arc_header* target = __btrc_arc_header_of(\n            context->ver'
            'tices[edge->target].object);\n        int cur_rc = atomic_load_explicit(&'
            'target->rc, memory_order_acquire);\n        int cur_erc = atomic_load_exp'
            'licit(&target->edge_rc, memory_order_acquire);\n        if (cur_rc <= 0 |'
            '| cur_erc <= 0)\n            __btrc_cycle_fail("managed edge count underf'
            'low");\n        atomic_store_explicit(&target->edge_rc, cur_erc - 1, memo'
            'ry_order_release);\n        atomic_store_explicit(&target->rc, cur_rc - 1'
            ', memory_order_release);\n        if (cur_rc - 1 > 0)\n            __btrc_'
            'arc_validate(context->vertices[edge->target].object);\n    }\n    for (int'
            ' i = 0; i < context->vertex_count; i++) {\n        __btrc_cycle_vertex* v'
            'ertex = &context->vertices[i];\n        if (vertex->live) continue;\n     '
            '   __btrc_arc_header* header = __btrc_arc_header_of(vertex->object);\n   '
            '     if (atomic_load_explicit(&header->rc, memory_order_acquire) != 0\n  '
            '              || atomic_load_explicit(&header->edge_rc, memory_order_acq'
            'uire) != 0)\n            __btrc_cycle_fail("dead cycle retained an owned '
            'reference");\n        if (header->incoming != NULL)\n            __btrc_cy'
            'cle_fail("dead cycle retained an incoming owner");\n        __btrc_forget'
            '_suspect(vertex->object);\n        __btrc_arc_enqueue_locked(vertex->obje'
            'ct);\n    }\n}\nstatic int __btrc_collect_cycles_once(void) {\n    for (;;) '
            '{\n        __btrc_arc_lock_raw();\n        if (atomic_load_explicit(&__btr'
            'c_arc_shutdown, memory_order_acquire)) {\n            __btrc_arc_unlock_r'
            'aw();\n            fprintf(stderr, "btrc: ARC operation after shutdown\\n"'
            ');\n            exit(1);\n        }\n        if (__btrc_collecting\n        '
            '        || atomic_load_explicit(\n                    &__btrc_arc_snapsho'
            't_pending, memory_order_acquire)\n                || atomic_load_explicit'
            '(\n                    &__btrc_arc_snapshotting, memory_order_acquire)) {'
            '\n            __btrc_arc_unlock_raw();\n            __btrc_arc_lock_relax('
            ');\n            continue;\n        }\n        if (atomic_load_explicit(&__b'
            'trc_suspect_count_atomic, memory_order_acquire) == 0) {\n            if ('
            'atomic_load_explicit(\n                    &__btrc_arc_topology_flush_pen'
            'ding, memory_order_relaxed) != 0) {\n                atomic_store_explici'
            't(\n                    &__btrc_arc_snapshotting, 1, memory_order_seq_cst'
            ');\n                if (!__btrc_arc_any_topology_active()) {\n            '
            '        atomic_store_explicit(\n                        &__btrc_arc_topol'
            'ogy_flush_pending, 0, memory_order_release);\n                }\n         '
            '       atomic_store_explicit(\n                    &__btrc_arc_snapshotti'
            'ng, 0, memory_order_release);\n            }\n            __btrc_arc_unloc'
            'k_raw();\n            return 0;\n        }\n        atomic_store_explicit(\n'
            '            &__btrc_arc_snapshotting, 1, memory_order_seq_cst);\n        '
            'if (__btrc_arc_any_topology_active()) {\n            atomic_store_explici'
            't(\n                &__btrc_arc_topology_flush_pending, 1, memory_order_s'
            'eq_cst);\n            if (__btrc_arc_any_topology_active()) {\n           '
            '     atomic_store_explicit(\n                    &__btrc_arc_snapshotting'
            ', 0, memory_order_release);\n                __btrc_arc_unlock_raw();\n   '
            '             return 2;\n            }\n        }\n        __btrc_collecting'
            ' = 1;\n        atomic_store_explicit(\n            &__btrc_arc_topology_fl'
            'ush_pending, 0, memory_order_release);\n        __btrc_arc_unlock_raw();\n'
            '        break;\n    }\n    __btrc_arc_drain_all_mutators();\n\n    if (__btr'
            'c_suspect_count == 0) {\n        __btrc_arc_lock_raw();\n        __btrc_co'
            'llecting = 0;\n        atomic_store_explicit(\n            &__btrc_arc_sna'
            'pshotting, 0, memory_order_release);\n        __btrc_arc_unlock_raw();\n  '
            '      return 0;\n    }\n\n    __btrc_cycle_context* context = &__btrc_cycle'
            '_scratch;\n    __btrc_cycle_reset_context(context);\n    __btrc_cycle_snap'
            'shot(context);\n    __btrc_cycle_mark_live(context);\n\n    __btrc_arc_lock'
            '_raw();\n    __btrc_cycle_reclaim(context);\n    __btrc_collecting = 0;\n  '
            '  atomic_store_explicit(\n        &__btrc_arc_snapshotting, 0, memory_ord'
            'er_release);\n    __btrc_arc_unlock_raw();\n    return 1;\n}\n'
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
            'static void __btrc_arc_drain_deferred(int force_cycles) {\n    if (__btrc'
            '_tls.arc_draining) return;\n    if (!force_cycles && __btrc_tls.arc_topol'
            'ogy_depth == 0\n            && __btrc_tls.arc_deferred_head == NULL)\n    '
            '    return;\n    if (atomic_load_explicit(&__btrc_arc_shutdown, memory_or'
            'der_acquire)) {\n        fprintf(stderr, "btrc: ARC operation after shutd'
            'own\\n");\n        exit(1);\n    }\n    if (__btrc_tls.arc_topology_depth > '
            '0) {\n        if (force_cycles || __btrc_tls.arc_deferred_head\n          '
            '      || atomic_load_explicit(&__btrc_suspect_count_atomic, memory_order'
            '_acquire) > 0)\n            atomic_store_explicit(&__btrc_arc_topology_fl'
            'ush_pending, 1, memory_order_release);\n        return;\n    }\n    int has'
            '_terminal = __btrc_tls.arc_deferred_head != NULL;\n    if (!has_terminal '
            '&& !force_cycles) return;\n    size_t stripe = __btrc_arc_my_stripe();\n  '
            '  atomic_fetch_add_explicit(\n        &__btrc_arc_shared.stripes[stripe].'
            'drains, 1, memory_order_relaxed);\n\n    __btrc_tls.arc_draining = 1;\n    '
            "int cascade = 0;\n    char first_error[1024];\n    first_error[0] = '\\0';\n"
            '    __btrc_raise_fn first_raise = NULL;\n    int has_error = 0;\n    /* Un'
            'der error returns, hooks, destroy functions and the foreign releases\n   '
            '  * they make run with the flag clear: an error that is already propagat'
            'ing\n     * waits here for the whole drain. No error leaves the drain, so'
            ' a release\n     * cannot raise. */\n    char parked_error[sizeof __btrc_t'
            'ls.error_msg];\n    int has_parked = BTRC_ERROR_RETURN && __btrc_tls.erro'
            "r_pending;\n    parked_error[0] = '\\0';\n    if (has_parked) {\n        mem"
            'cpy(parked_error, __btrc_tls.error_msg, sizeof parked_error);\n        __'
            'btrc_tls.error_pending = 0;\n    }\n    for (;;) {\n        void* object = '
            '__btrc_tls.arc_deferred_head;\n        if (object) {\n            __btrc_a'
            'rc_header* header = __btrc_arc_header_of(object);\n            if (atomic'
            '_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_QUEUE'
            'D) {\n                fprintf(stderr, "btrc: invalid deferred ARC state\\n'
            '");\n                exit(1);\n            }\n            __btrc_tls.arc_de'
            'ferred_head = header->deferred_next;\n            if (!__btrc_tls.arc_def'
            'erred_head)\n                __btrc_tls.arc_deferred_tail = NULL;\n       '
            '     header->deferred_next = NULL;\n            int suppress_hook = heade'
            'r->suppress_hook;\n            header->suppress_hook = 0;\n            ato'
            'mic_store_explicit(&header->state, __BTRC_ARC_DESTROYING, memory_order_r'
            'elease);\n            const __btrc_arc_type* type = header->type;\n       '
            '     while (atomic_load_explicit(&header->pin_lock, memory_order_acquire'
            ') != 0u)\n                __btrc_arc_lock_relax();\n\n            if (type-'
            '>visit || type->hook) cascade = 1;\n            if (BTRC_ERROR_RETURN) {\n'
            '                /* A hook failure does not come back from the guard. An '
            'error\n                 * that leaves a destroy function is fatal in the '
            'same way. */\n                if (type->hook && !suppress_hook)\n         '
            '           (void)type->guard(type->hook, object, NULL, 0);\n             '
            '   type->destroy(object);\n                if (__btrc_tls.error_pending)\n'
            '                    __btrc_arc_raise_unlocked(type, __btrc_tls.error_msg'
            ');\n                continue;\n            }\n            if (type->hook &&'
            ' !suppress_hook) {\n                char error[1024];\n                err'
            "or[0] = '\\0';\n                if (type->guard(type->hook, object, error,"
            ' sizeof error)\n                        && !has_error) {\n                '
            '    memcpy(first_error, error, sizeof first_error);\n                    '
            'first_raise = type->raise;\n                    has_error = 1;\n          '
            '      }\n            }\n            type->destroy(object);\n            con'
            'tinue;\n        }\n        int pending = atomic_load_explicit(\n           '
            ' &__btrc_suspect_count_atomic, memory_order_relaxed) > 0;\n        int fl'
            'ush_req = atomic_load_explicit(\n            &__btrc_arc_topology_flush_p'
            'ending, memory_order_acquire) != 0;\n        if (!pending && flush_req\n  '
            '              && !__btrc_arc_any_topology_active()\n                && at'
            'omic_load_explicit(&__btrc_arc_topology_active, memory_order_relaxed) =='
            ' 0)\n            atomic_store_explicit(&__btrc_arc_topology_flush_pending'
            ', 0, memory_order_release);\n        if (!(pending && (force_cycles || ca'
            'scade || flush_req))) break;\n        int collected = __btrc_collect_cycl'
            'es_once();\n        if (collected == 1) continue;\n        break;\n    }\n  '
            '  __btrc_tls.arc_draining = 0;\n    if (atomic_fetch_sub_explicit(\n      '
            '      &__btrc_arc_shared.stripes[stripe].drains, 1, memory_order_release'
            ') <= 0) {\n        fprintf(stderr, "btrc: invalid ARC drain count\\n");\n  '
            '      exit(1);\n    }\n    if (has_parked) {\n        memcpy(__btrc_tls.err'
            'or_msg, parked_error, sizeof parked_error);\n        __btrc_tls.error_pen'
            'ding = 1;\n    }\n    if (has_error) {\n        __btrc_arc_type transport ='
            ' {\n            .visit = NULL, .destroy = NULL, .hook = NULL,\n           '
            ' .guard = NULL, .raise = first_raise};\n        __btrc_arc_raise_unlocked'
            '(&transport, first_error);\n    }\n}'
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
            'static inline int __btrc_arc_lock_raw_trylock(void) {\n    if (atomic_loa'
            'd_explicit(&__btrc_arc_lock_word, memory_order_relaxed))\n        return '
            '0;\n    return !atomic_exchange_explicit(\n        &__btrc_arc_lock_word, '
            '1, memory_order_acquire);\n}\n\nstatic inline int __btrc_arc_obj_trylock(vo'
            'id* object) {\n    _Atomic unsigned short* pl = &__btrc_arc_header_of(obj'
            'ect)->pin_lock;\n    if (atomic_load_explicit(pl, memory_order_relaxed) &'
            ' __BTRC_ARC_OBJ_LOCK_BIT)\n        return 0;\n    return !(atomic_fetch_or'
            '_explicit(pl, __BTRC_ARC_OBJ_LOCK_BIT, memory_order_acquire)\n        & _'
            '_BTRC_ARC_OBJ_LOCK_BIT);\n}\n\nstatic void __btrc_arc_maybe_suspect_pinned('
            '\n        void* object, const __btrc_arc_type* type, size_t stripe) {\n   '
            ' __btrc_arc_header* root_hdr = __btrc_arc_header_of(object);\n    int pro'
            'ved_live = 0;\n    int contended = 0;\n    int hops = 1;\n    void* tortois'
            'e = object;\n    int power = 1;\n    int lam = 0;\n    __btrc_arc_obj_lock('
            'object);\n    int root_state = atomic_load_explicit(&root_hdr->state, mem'
            'ory_order_acquire);\n    int root_rc = atomic_load_explicit(&root_hdr->rc'
            ', memory_order_acquire);\n    int root_erc = atomic_load_explicit(&root_h'
            'dr->edge_rc, memory_order_acquire);\n    if (root_state != __BTRC_ARC_LIV'
            'E || root_rc == 0 || root_rc > root_erc\n            || __btrc_arc_incomi'
            'ng_teardown_pending(object)) {\n        __btrc_arc_obj_unlock(object);\n  '
            '      atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_order_re'
            'lease);\n        return;\n    }\n    void* cur = object;\n    while (hops < '
            '2048) {\n        void* next = atomic_load_explicit(\n            &__btrc_a'
            'rc_header_of(cur)->live_witness, memory_order_acquire);\n        if (!nex'
            't || next == cur || next == tortoise || next == object) break;\n        i'
            'nt locked = __btrc_arc_obj_trylock(next);\n        if (!locked) {\n       '
            '     for (int retry = 0; retry < 8 && !locked; retry++) {\n              '
            '  __btrc_arc_lock_relax();\n                locked = __btrc_arc_obj_trylo'
            'ck(next);\n            }\n        }\n        if (!locked) {\n            con'
            'tended = 1;\n            break;\n        }\n        __btrc_arc_obj_unlock(c'
            'ur);\n        cur = next;\n        hops++;\n        __btrc_arc_header* next'
            '_hdr = __btrc_arc_header_of(next);\n        if (atomic_load_explicit(&nex'
            't_hdr->rc, memory_order_acquire)\n                > atomic_load_explicit('
            '&next_hdr->edge_rc, memory_order_acquire)) {\n            proved_live = 1'
            ';\n            break;\n        }\n        lam++;\n        if (lam == power) '
            '{\n            tortoise = next;\n            power <<= 1;\n            lam '
            '= 0;\n        }\n    }\n    __btrc_arc_obj_unlock(cur);\n    if (proved_live'
            ') {\n        if (atomic_load_explicit(&__btrc_arc_shared.next_stripe, mem'
            'ory_order_relaxed) <= 1u)\n            atomic_store_explicit(&__btrc_reve'
            'rse_count, hops, memory_order_relaxed);\n        atomic_fetch_sub_explici'
            't(&root_hdr->pin_lock, 1u, memory_order_release);\n        return;\n    }\n'
            '    if (!contended && __btrc_tls.arc_topology_depth == 0) {\n        __bt'
            'rc_arc_mutator_leave(stripe);\n        int froze = 0;\n        if (__btrc_'
            'arc_lock_raw_trylock()) {\n            if (!atomic_load_explicit(&__btrc_'
            'arc_shutdown, memory_order_acquire)\n                    && !atomic_load_'
            'explicit(&__btrc_arc_snapshotting, memory_order_acquire)\n               '
            '     && !atomic_load_explicit(&__btrc_arc_snapshot_pending, memory_order'
            '_acquire)) {\n                atomic_store_explicit(&__btrc_arc_snapshott'
            'ing, 1, memory_order_seq_cst);\n                if (!__btrc_arc_any_topol'
            'ogy_active()) {\n                    __btrc_arc_unlock_raw();\n           '
            '         __btrc_arc_drain_all_mutators();\n                    froze = 1;'
            '\n                } else {\n                    atomic_store_explicit(&__b'
            'trc_arc_snapshotting, 0, memory_order_release);\n                    __bt'
            'rc_arc_unlock_raw();\n                }\n            } else {\n            '
            '    __btrc_arc_unlock_raw();\n            }\n        }\n        if (froze) '
            '{\n            int st = atomic_load_explicit(&root_hdr->state, memory_ord'
            'er_acquire);\n            int r = atomic_load_explicit(&root_hdr->rc, mem'
            'ory_order_acquire);\n            int e = atomic_load_explicit(&root_hdr->'
            'edge_rc, memory_order_acquire);\n            if (st == __BTRC_ARC_LIVE &&'
            ' r > 0 && r == e\n                    && !__btrc_arc_incoming_teardown_pe'
            'nding(object)\n                    && !__btrc_arc_reverse_proves_live(obj'
            'ect)) {\n                __btrc_suspect_locked(object, type->visit, type-'
            '>destroy);\n            }\n            atomic_fetch_sub_explicit(&root_hdr'
            '->pin_lock, 1u, memory_order_release);\n            __btrc_arc_lock_raw()'
            ';\n            atomic_store_explicit(&__btrc_arc_snapshotting, 0, memory_'
            'order_release);\n            __btrc_arc_unlock_raw();\n            __btrc_'
            'arc_mutator_enter(stripe);\n            return;\n        }\n        __btrc_'
            'arc_mutator_enter(stripe);\n    }\n    __btrc_arc_obj_lock(object);\n    in'
            't st = atomic_load_explicit(&root_hdr->state, memory_order_acquire);\n   '
            ' int r = atomic_load_explicit(&root_hdr->rc, memory_order_acquire);\n    '
            'int e = atomic_load_explicit(&root_hdr->edge_rc, memory_order_acquire);\n'
            '    if (st == __BTRC_ARC_LIVE && r > 0 && r == e\n            && !__btrc_'
            'arc_incoming_teardown_pending(object)) {\n        __btrc_arc_suspect_lock'
            '();\n        __btrc_suspect_locked(object, type->visit, type->destroy);\n '
            '       __btrc_arc_suspect_unlock();\n        if (__btrc_tls.arc_topology_'
            'depth > 0\n                && atomic_load_explicit(\n                    &'
            '__btrc_suspect_count_atomic, memory_order_acquire) > 0) {\n            at'
            'omic_store_explicit(\n                &__btrc_arc_topology_flush_pending,'
            ' 1, memory_order_release);\n        }\n    }\n    __btrc_arc_obj_unlock(obj'
            'ect);\n    atomic_fetch_sub_explicit(&root_hdr->pin_lock, 1u, memory_orde'
            'r_release);\n}\n\nstatic inline void __btrc_arc_release_leaf_obj(void* obje'
            'ct, int edge) {\n    if (!object) return;\n    __btrc_arc_validate_unlocke'
            'd(object);\n    __btrc_arc_header* header = __btrc_arc_header_of(object);'
            '\n    if (atomic_load_explicit(&header->state, memory_order_acquire) != _'
            '_BTRC_ARC_LIVE) {\n        fprintf(stderr, "btrc: release of non-live man'
            'aged object\\n");\n        exit(1);\n    }\n    if (edge) {\n        int prev'
            '_erc = atomic_fetch_sub_explicit(\n            &header->edge_rc, 1, memor'
            'y_order_acq_rel);\n        if (prev_erc <= 0) {\n            fprintf(stder'
            'r, "btrc: reference count underflow\\n");\n            exit(1);\n        }\n'
            '    }\n    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory'
            '_order_acq_rel);\n    if (prev_rc <= 0) {\n        fprintf(stderr, "btrc: '
            'reference count underflow\\n");\n        exit(1);\n    }\n    if (prev_rc =='
            ' 1) {\n        if (atomic_load_explicit(&header->edge_rc, memory_order_ac'
            'quire) != 0\n                || header->incoming != NULL) {\n            f'
            'printf(stderr, "btrc: terminal object retained an incoming edge\\n");\n   '
            '         exit(1);\n        }\n        if (atomic_load_explicit(&header->in'
            '_suspects, memory_order_acquire)) {\n            __btrc_arc_suspect_lock('
            ');\n            __btrc_forget_suspect(object);\n            __btrc_arc_sus'
            'pect_unlock();\n        }\n        __btrc_arc_enqueue_locked(object);\n    '
            '}\n}\n\nstatic inline int __btrc_arc_release_locked_obj(\n        void* obje'
            'ct, const __btrc_arc_type* fallback,\n        int edge, const __btrc_arc_'
            'type** out_suspect_type) {\n    *out_suspect_type = NULL;\n    if (!object'
            ') return 0;\n    __btrc_arc_validate(object);\n    __btrc_arc_header* head'
            'er = __btrc_arc_header_of(object);\n    const __btrc_arc_type* type = __b'
            'trc_arc_type_of(object, fallback);\n    if (!type || !type->destroy) { fp'
            'rintf(stderr, "btrc: untyped managed release\\n"); exit(1); }\n    if (ato'
            'mic_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LI'
            'VE) {\n        fprintf(stderr, "btrc: release of non-live managed object\\'
            'n");\n        exit(1);\n    }\n    int cur_erc = atomic_load_explicit(&head'
            'er->edge_rc, memory_order_relaxed);\n    if (edge) {\n        int prev_erc'
            ' = atomic_fetch_sub_explicit(\n            &header->edge_rc, 1, memory_or'
            'der_acq_rel);\n        if (prev_erc <= 0) { fprintf(stderr, "btrc: refere'
            'nce count underflow\\n"); exit(1); }\n        cur_erc = prev_erc - 1;\n    '
            '}\n    int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_ord'
            'er_acq_rel);\n    if (prev_rc <= 0) { fprintf(stderr, "btrc: reference co'
            'unt underflow\\n"); exit(1); }\n    int new_rc = prev_rc - 1;\n    if (new_'
            'rc == 0) {\n        if (cur_erc != 0 || header->incoming != NULL) {\n     '
            '       fprintf(stderr, "btrc: terminal object retained an incoming edge\\'
            'n");\n            exit(1);\n        }\n        if (atomic_load_explicit(&he'
            'ader->in_suspects, memory_order_acquire)) {\n            __btrc_arc_suspe'
            'ct_lock();\n            __btrc_forget_suspect(object);\n            __btrc'
            '_arc_suspect_unlock();\n        }\n        __btrc_arc_enqueue_locked(objec'
            't);\n        return 0;\n    }\n    __btrc_arc_validate(object);\n    if (typ'
            'e->visit && new_rc == cur_erc\n            && !__btrc_arc_incoming_teardo'
            'wn_pending(object)) {\n        atomic_fetch_add_explicit(&header->pin_loc'
            'k, 1u, memory_order_acq_rel);\n        *out_suspect_type = type;\n    }\n  '
            '  return 0;\n}'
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
            '_arc_type* type) {\n    if (!object) return 0;\n    size_t stripe = __btrc'
            '_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n    const __btrc'
            '_arc_type* runtime_type = __btrc_arc_type_of(object, type);\n    if (!run'
            'time_type || !runtime_type->destroy) {\n        fprintf(stderr, "btrc: un'
            'typed managed release\\n");\n        exit(1);\n    }\n    if (!runtime_type-'
            '>visit) {\n        __btrc_arc_release_leaf_obj(object, 0);\n        __btrc'
            '_arc_mutator_leave(stripe);\n        if (__btrc_tls.arc_deferred_head) __'
            'btrc_arc_drain_deferred(0);\n        return 0;\n    }\n    __btrc_arc_obj_l'
            'ock(object);\n    const __btrc_arc_type* suspect_type = NULL;\n    __btrc_'
            'arc_release_locked_obj(object, type, 0, &suspect_type);\n    __btrc_arc_o'
            'bj_unlock(object);\n    if (suspect_type)\n        __btrc_arc_maybe_suspec'
            't_pinned(object, suspect_type, stripe);\n    __btrc_arc_mutator_leave(str'
            'ipe);\n    if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0)'
            ';\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_release_impl', '__btrc_arc_mutation_lock', '__btrc_arc_drain'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_run_cleanup_guarded',
        c_source=(
            'static void __btrc_run_cleanup_guarded(\n        __btrc_cleanup_entry ent'
            'ry, void* object) {\n    __btrc_push_try();\n    int guard_level = __btrc_'
            'tls.try_top;\n    if (setjmp(__btrc_tls.try_stack[guard_level]->env) != 0'
            ') return;\n    if (entry.direct) {\n        entry.fn(object);\n    } else {'
            '\n        __btrc_arc_type type = {\n            .visit = entry.visit, .des'
            'troy = entry.fn,\n            .hook = NULL, .guard = NULL, .raise = NULL}'
            ';\n        /* The slot metadata is only a fallback. A base-typed slot\n   '
            '      * may hold a cyclic subclass, so the concrete ARC header\n         '
            '* must choose whether release discovers a cycle. */\n        __btrc_arc_r'
            'elease(object, &type);\n    }\n    __btrc_tls.try_top--;\n}'
        ),
        depends_on=('__btrc_cleanup_types', '__btrc_push_try', '__btrc_arc_release'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_arc_guard_hook',
        c_source=(
            'static int __btrc_arc_guard_hook(\n        __btrc_hook_fn hook, void* obj'
            'ect,\n        char* error, size_t error_capacity) {\n    char ambient[size'
            'of __btrc_tls.error_msg];\n    memcpy(ambient, __btrc_tls.error_msg, size'
            "of ambient);\n    if (error && error_capacity) error[0] = '\\0';\n    __btr"
            'c_push_try();\n    int guard_level = __btrc_tls.try_top;\n    if (setjmp(_'
            '_btrc_tls.try_stack[guard_level]->env) != 0) {\n        __btrc_copy_error'
            '_message(\n            error, error_capacity, __btrc_tls.error_msg);\n    '
            '    memcpy(__btrc_tls.error_msg, ambient, sizeof ambient);\n        retur'
            'n 1;\n    }\n    hook(object);\n    __btrc_tls.try_top--;\n    memcpy(__btrc'
            '_tls.error_msg, ambient, sizeof ambient);\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_callback_types', '__btrc_push_try', '__btrc_copy_error_message'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_raise_captured',
        c_source=(
            'static _Noreturn void __btrc_raise_captured(\n        __btrc_raise_fn rai'
            'se, const char* message) {\n    if (raise) raise(message);\n    fprintf(st'
            'derr, "Unhandled exception: %s\\n", message);\n    exit(1);\n}'
        ),
        depends_on=('__btrc_arc_callback_types',),
        required_headers=('stdio.h', 'stdlib.h'),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_flush_cycles',
        c_source=(
            'static int __btrc_flush_cycles(void) {\n    __btrc_arc_drain_deferred(1);'
            '\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_drain',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_flush_cycles_guarded',
        c_source=(
            'static void __btrc_flush_cycles_guarded(void) {\n    __btrc_push_try();\n '
            '   int guard_level = __btrc_tls.try_top;\n    if (setjmp(__btrc_tls.try_s'
            'tack[guard_level]->env) != 0) return;\n    __btrc_flush_cycles();\n    __b'
            'trc_tls.try_top--;\n}'
        ),
        depends_on=('__btrc_push_try', '__btrc_flush_cycles'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_destroyed_tracking',
        c_source=(
            '/* ARC cascade-destroy tracking: avoid reading freed memory */\n/* __btrc'
            '_tls.tracking, __btrc_tls.destroyed and __btrc_tls.destroyed_count live '
            'in the thread-local record __btrc_tls. */'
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
        name='__btrc_arc_active_unwinds_state',
        c_source=(
            '/* Per-stripe unwind counts live in __btrc_arc_shared.stripes[i].unwinds'
            '. */'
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
        name='__btrc_destroyed_tracking_scope',
        c_source=(
            'static void __btrc_destroyed_tracking_begin(void) {\n    if (atomic_load_'
            'explicit(&__btrc_arc_shutdown, memory_order_acquire)) {\n        fprintf('
            'stderr, "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n'
            '    int active = __btrc_tls.tracking;\n    if (active == 0) {\n        __b'
            'trc_tls.destroyed_count = 0;\n        size_t stripe = __btrc_arc_my_strip'
            'e();\n        atomic_fetch_add_explicit(\n            &__btrc_arc_shared.s'
            'tripes[stripe].unwinds, 1, memory_order_relaxed);\n    }\n    if (active ='
            '= INT_MAX) {\n        fprintf(stderr, "btrc: destroyed tracking depth ove'
            'rflow\\n");\n        exit(1);\n    }\n    __btrc_tls.tracking = active + 1;\n'
            '}\nstatic void __btrc_destroyed_tracking_end(void) {\n    if (atomic_load_'
            'explicit(&__btrc_arc_shutdown, memory_order_acquire)) {\n        fprintf('
            'stderr, "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n'
            '    int active = __btrc_tls.tracking;\n    if (active <= 0) {\n        fpr'
            'intf(stderr, "btrc: unbalanced destroyed tracking scope\\n");\n        exi'
            't(1);\n    }\n    active--;\n    __btrc_tls.tracking = active;\n    if (acti'
            've == 0) {\n        __btrc_tls.destroyed_count = 0;\n        size_t stripe'
            ' = __btrc_arc_my_stripe();\n        if (atomic_fetch_sub_explicit(\n      '
            '          &__btrc_arc_shared.stripes[stripe].unwinds, 1, memory_order_re'
            'laxed) <= 0) {\n            fprintf(stderr, "btrc: invalid active unwind '
            'count\\n");\n            exit(1);\n        }\n    }\n}'
        ),
        depends_on=('__btrc_destroyed_tracking', '__btrc_arc_mutation_lock', '__btrc_arc_active_unwinds_state'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='cycles',
        name='__btrc_is_destroyed',
        c_source=(
            'static int __btrc_is_destroyed(void* ptr) {\n    if (!ptr) return 0;\n    '
            'if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {\n'
            '        fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n       '
            ' exit(1);\n    }\n    for (int i = 0; i < __btrc_tls.destroyed_count; i++)'
            ' {\n        if (__btrc_tls.destroyed[i] != ptr) continue;\n        return '
            '1;\n    }\n    return 0;\n}'
        ),
        depends_on=('__btrc_destroyed_tracking', '__btrc_arc_mutation_lock'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_run_cleanups',
        c_source=(
            'static inline void __btrc_run_cleanups(int level) {\n    int base = __btr'
            'c_tls.cleanup_top;\n    while (base >= 0 && __btrc_tls.cleanup_stack[base'
            '].try_level >= level) base--;\n    base++;\n    if (base > __btrc_tls.clea'
            'nup_top) return;\n    int count = __btrc_tls.cleanup_top - base + 1;\n    '
            'if ((size_t)count > SIZE_MAX / sizeof(__btrc_cleanup_entry)) { fprintf(s'
            'tderr, "btrc: cleanup batch size overflow\\n"); exit(1); }\n    __btrc_cle'
            'anup_entry* entries = (__btrc_cleanup_entry*)__btrc_safe_realloc(\n      '
            '  NULL, sizeof(__btrc_cleanup_entry) * (size_t)count);\n    memcpy(entrie'
            's, &__btrc_tls.cleanup_stack[base],\n        sizeof(__btrc_cleanup_entry)'
            ' * (size_t)count);\n    __btrc_tls.cleanup_top = base - 1;\n    if ((size_'
            't)count > SIZE_MAX / sizeof(void*)) { fprintf(stderr, "btrc: cleanup obj'
            'ect batch size overflow\\n"); exit(1); }\n    void** objects = (void**)__b'
            'trc_safe_realloc(\n        NULL, sizeof(void*) * (size_t)count);\n    for '
            '(int i = count - 1; i >= 0; i--) {\n        __btrc_cleanup_entry entry = '
            'entries[i];\n        objects[i] = ((entry.direct && !entry.fn) || !entry.'
            'slot || !entry.take)\n            ? NULL : entry.take(entry.slot);\n    }\n'
            '    char primary_error[sizeof __btrc_tls.error_msg];\n    memcpy(primary_'
            'error, __btrc_tls.error_msg, sizeof primary_error);\n    __btrc_destroyed'
            '_tracking_begin();\n    for (int i = count - 1; i >= 0; i--) {\n        __'
            'btrc_cleanup_entry entry = entries[i];\n        void* object = objects[i]'
            ';\n        if (!object) continue;\n        if (!entry.direct && __btrc_is_'
            'destroyed(object)) continue;\n        __btrc_run_cleanup_guarded(entry, o'
            'bject);\n        memcpy(__btrc_tls.error_msg, primary_error, sizeof prima'
            'ry_error);\n    }\n    __btrc_flush_cycles_guarded();\n    memcpy(__btrc_tl'
            's.error_msg, primary_error, sizeof primary_error);\n    __btrc_destroyed_'
            'tracking_end();\n    free(objects);\n    free(entries);\n}'
        ),
        depends_on=('__btrc_cleanup_types', '__btrc_safe_realloc', '__btrc_destroyed_tracking_scope', '__btrc_is_destroyed', '__btrc_run_cleanup_guarded', '__btrc_flush_cycles_guarded'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_discard_cleanups',
        c_source=(
            'static inline void __btrc_discard_cleanups(int level) {\n    while (__btr'
            'c_tls.cleanup_top >= 0 &&\n           __btrc_tls.cleanup_stack[__btrc_tls'
            '.cleanup_top].try_level >= level) {\n        __btrc_tls.cleanup_top--;\n  '
            '  }\n}'
        ),
        depends_on=('__btrc_cleanup_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_cleanup_mark',
        c_source=(
            'static inline int __btrc_cleanup_mark(void) { return __btrc_tls.cleanup_'
            'top; }'
        ),
        depends_on=('__btrc_cleanup_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_discard_cleanups_to',
        c_source=(
            'static inline void __btrc_discard_cleanups_to(int mark) {\n    if (mark <'
            ' -1 || mark > __btrc_tls.cleanup_top) {\n        fprintf(stderr, "btrc: i'
            'nvalid cleanup scope marker\\n");\n        exit(1);\n    }\n    __btrc_tls.c'
            'leanup_top = mark;\n}'
        ),
        depends_on=('__btrc_cleanup_types',),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_throw',
        c_source=(
            'static _Noreturn void __btrc_throw(const char* msg) {\n    const char* te'
            'xt = msg ? msg : "Unknown exception";\n    __btrc_copy_error_message(\n   '
            '     __btrc_tls.error_msg, sizeof __btrc_tls.error_msg, text);\n    if (_'
            '_btrc_tls.try_top < 0) {\n        __btrc_run_cleanups(-1);\n        fprint'
            'f(stderr, "Unhandled exception: %s\\n", __btrc_tls.error_msg);\n        ex'
            'it(1);\n    }\n    __btrc_run_cleanups(__btrc_tls.try_top);\n    int level '
            '= __btrc_tls.try_top;\n    __btrc_tls.try_top--;\n    longjmp(__btrc_tls.t'
            'ry_stack[level]->env, 1);\n}'
        ),
        depends_on=('__btrc_trycatch_globals', '__btrc_copy_error_message', '__btrc_run_cleanups'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='trycatch',
        name='__btrc_try_state_cleanup',
        c_source=(
            'static void __btrc_try_state_cleanup(void) {\n    for (int i = 0; i < __b'
            'trc_tls.try_cap; i++) {\n        free(__btrc_tls.try_stack ? __btrc_tls.t'
            'ry_stack[i] : NULL);\n    }\n    free(__btrc_tls.try_stack);\n    free(__bt'
            'rc_tls.cleanup_stack);\n    __btrc_tls.try_stack = NULL;\n    __btrc_tls.c'
            'leanup_stack = NULL;\n    __btrc_tls.try_cap = 16;\n    __btrc_tls.cleanup'
            '_cap = 64;\n    __btrc_tls.try_top = -1;\n    __btrc_tls.cleanup_top = -1;'
            "\n    __btrc_tls.error_msg[0] = '\\0';\n    __btrc_tls.launder_slot = NULL;"
            '\n}'
        ),
        depends_on=('__btrc_trycatch_globals', '__btrc_try_capacity', '__btrc_cleanup_types', '__btrc_cleanup_capacity', '__btrc_launder_state'),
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
        name='__btrc_destroyed_capacity',
        c_source=(
            '/* __btrc_tls.destroyed_cap lives in the thread-local record __btrc_tls.'
            ' */'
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
        name='__btrc_mark_destroyed',
        c_source=(
            'static void __btrc_mark_destroyed(void* ptr) {\n    if (!ptr) return;\n   '
            ' if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {'
            '\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n      '
            '  exit(1);\n    }\n    if (!__btrc_tls.tracking) return;\n    if (__btrc_tl'
            's.destroyed_count < 0 || __btrc_tls.destroyed_cap < 0\n            || __b'
            'trc_tls.destroyed_count > __btrc_tls.destroyed_cap) {\n        fprintf(st'
            'derr, "btrc: invalid destroyed tracking capacity\\n");\n        exit(1);\n '
            '   }\n    for (int i = 0; i < __btrc_tls.destroyed_count; i++) {\n        '
            'if (__btrc_tls.destroyed[i] != ptr) continue;\n        return;\n    }\n    '
            'if (__btrc_tls.destroyed_count >= __btrc_tls.destroyed_cap) {\n        if'
            ' (__btrc_tls.destroyed_cap > INT_MAX / 2) { fprintf(stderr, "btrc: destr'
            'oyed tracking overflow\\n"); exit(1); }\n        int new_cap = __btrc_tls.'
            'destroyed_cap ? __btrc_tls.destroyed_cap * 2 : 256;\n        if ((size_t)'
            'new_cap > SIZE_MAX / sizeof(void*)) { fprintf(stderr, "btrc: destroyed t'
            'racking size overflow\\n"); exit(1); }\n        size_t bytes = sizeof(void'
            '*) * (size_t)new_cap;\n        __btrc_tls.destroyed = (void**)__btrc_safe'
            '_realloc(\n            __btrc_tls.destroyed, bytes);\n        __btrc_tls.d'
            'estroyed_cap = new_cap;\n    }\n    __btrc_tls.destroyed[__btrc_tls.destro'
            'yed_count++] = ptr;\n}'
        ),
        depends_on=('__btrc_destroyed_tracking', '__btrc_destroyed_capacity', '__btrc_safe_realloc', '__btrc_arc_mutation_lock'),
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
            'sit, __btrc_destroy_fn destroy) {\n    if (!obj) return;\n    size_t strip'
            'e = __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n    __'
            'btrc_arc_obj_lock(obj);\n    __btrc_arc_suspect_lock();\n    __btrc_suspec'
            't_locked(obj, visit, destroy);\n    __btrc_arc_suspect_unlock();\n    __bt'
            'rc_arc_obj_unlock(obj);\n    __btrc_arc_mutator_leave(stripe);\n}'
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
            'static void* __btrc_arc_topology_begin(void) {\n    if (__btrc_tls.arc_to'
            'pology_depth > 0) {\n        if (__btrc_tls.arc_topology_depth == INT_MAX'
            ') {\n            fprintf(stderr, "btrc: ARC topology scope overflow\\n");\n'
            '            exit(1);\n        }\n        __btrc_tls.arc_topology_depth++;\n'
            '        return (void*)&__btrc_arc_topology_active;\n    }\n    size_t stri'
            'pe = __btrc_arc_my_stripe();\n    for (;;) {\n        if (atomic_load_expl'
            'icit(&__btrc_arc_shutdown, memory_order_acquire)) {\n            fprintf('
            'stderr, "btrc: ARC operation after shutdown\\n");\n            exit(1);\n  '
            '      }\n        while (atomic_load_explicit(\n                    &__btrc'
            '_arc_snapshot_pending, memory_order_acquire)\n                || atomic_l'
            'oad_explicit(\n                    &__btrc_arc_snapshotting, memory_order'
            '_acquire)\n                || (atomic_load_explicit(\n                    '
            '&__btrc_arc_topology_flush_pending, memory_order_acquire)\n              '
            '      && !__btrc_tls.arc_draining)) {\n            if (atomic_load_explic'
            'it(&__btrc_arc_shutdown, memory_order_acquire)) {\n                fprint'
            'f(stderr, "btrc: ARC operation after shutdown\\n");\n                exit('
            '1);\n            }\n            __btrc_arc_lock_relax();\n        }\n       '
            ' atomic_fetch_add_explicit(\n            &__btrc_arc_shared.stripes[strip'
            'e].topo_entering, 1, memory_order_seq_cst);\n        if (!atomic_load_exp'
            'licit(\n                &__btrc_arc_snapshotting, memory_order_seq_cst)\n '
            '               && !atomic_load_explicit(\n                    &__btrc_arc'
            '_snapshot_pending, memory_order_seq_cst)\n                && (!atomic_loa'
            'd_explicit(\n                    &__btrc_arc_topology_flush_pending, memo'
            'ry_order_seq_cst)\n                    || __btrc_tls.arc_draining)) {\n   '
            '         atomic_fetch_add_explicit(\n                &__btrc_arc_shared.s'
            'tripes[stripe].topology, 1, memory_order_seq_cst);\n            atomic_fe'
            'tch_sub_explicit(\n                &__btrc_arc_shared.stripes[stripe].top'
            'o_entering, 1, memory_order_release);\n            __btrc_tls.arc_topolog'
            'y_depth = 1;\n            return (void*)&__btrc_arc_topology_active;\n    '
            '    }\n        atomic_fetch_sub_explicit(\n            &__btrc_arc_shared.'
            'stripes[stripe].topo_entering, 1, memory_order_release);\n    }\n}'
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
            'static int __btrc_arc_topology_leave(void* token) {\n    if (!token) retu'
            'rn 0;\n    if (token != (void*)&__btrc_arc_topology_active\n            ||'
            ' __btrc_tls.arc_topology_depth <= 0) {\n        fprintf(stderr, "btrc: in'
            'valid ARC topology scope\\n");\n        exit(1);\n    }\n    __btrc_tls.arc_'
            'topology_depth--;\n    if (__btrc_tls.arc_topology_depth > 0) return 0;\n '
            '   if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire))'
            ' {\n        fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n    '
            '    exit(1);\n    }\n    size_t stripe = __btrc_arc_my_stripe();\n    if (a'
            'tomic_fetch_sub_explicit(\n            &__btrc_arc_shared.stripes[stripe]'
            '.topology, 1, memory_order_seq_cst) <= 0) {\n        fprintf(stderr, "btr'
            'c: invalid ARC topology scope\\n");\n        exit(1);\n    }\n    if (!atomi'
            'c_load_explicit(\n            &__btrc_arc_topology_flush_pending, memory_'
            'order_seq_cst))\n        return 0;\n    return !__btrc_arc_any_topology_ac'
            'tive();\n}'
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
            'static void __btrc_arc_drain_pending_abandons(void) {\n    __btrc_abandon'
            '_drain_fn callback =\n        __btrc_tls.abandon_drain_callback;\n    if ('
            'callback) callback();\n}'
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
            'static void __btrc_arc_topology_cleanup(void* token) {\n    int should_fl'
            'ush = __btrc_arc_topology_leave(token);\n    __btrc_arc_drain_pending_aba'
            'ndons();\n    if (should_flush)\n        (void)__btrc_flush_cycles();\n    '
            '__btrc_arc_drain_deferred(0);\n}'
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
            'static void __btrc_arc_topology_complete(\n        void* volatile* token_'
            'ref) {\n    if (!token_ref || !*token_ref) return;\n    void* token = *tok'
            'en_ref;\n    *token_ref = NULL;\n    int should_flush = __btrc_arc_topolog'
            'y_leave(token);\n    __btrc_arc_drain_pending_abandons();\n    if (should_'
            'flush)\n        (void)__btrc_flush_cycles();\n    __btrc_arc_drain_deferre'
            'd(0);\n}'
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
            'static void __btrc_arc_exclusive_snapshot_begin(void) {\n    for (;;) {\n '
            '       __btrc_arc_lock_raw();\n        if (atomic_load_explicit(&__btrc_a'
            'rc_shutdown, memory_order_acquire)) {\n            __btrc_arc_unlock_raw('
            ');\n            fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n'
            '            exit(1);\n        }\n        if (__btrc_tls.arc_topology_depth'
            ' != 0) {\n            __btrc_arc_unlock_raw();\n            fprintf(stderr'
            ', "btrc: ARC snapshot inside topology mutation\\n");\n            exit(1);'
            '\n        }\n        if (!atomic_load_explicit(\n                    &__btr'
            'c_arc_snapshot_pending, memory_order_acquire)\n                && !atomic'
            '_load_explicit(\n                    &__btrc_arc_snapshotting, memory_ord'
            'er_acquire)) {\n            atomic_store_explicit(\n                &__btr'
            'c_arc_snapshot_pending, 1, memory_order_seq_cst);\n            __btrc_arc'
            '_unlock_raw();\n            break;\n        }\n        __btrc_arc_unlock_ra'
            'w();\n        while (atomic_load_explicit(\n                    &__btrc_ar'
            'c_snapshot_pending, memory_order_acquire)\n                || atomic_load'
            '_explicit(\n                    &__btrc_arc_snapshotting, memory_order_ac'
            'quire))\n            __btrc_arc_lock_relax();\n    }\n    for (;;) {\n      '
            '  if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acquire)) '
            '{\n            fprintf(stderr, "btrc: ARC operation after shutdown\\n");\n '
            '           exit(1);\n        }\n        if (!__btrc_arc_any_topology_activ'
            'e()) {\n            __btrc_arc_lock_raw();\n            if (atomic_load_ex'
            'plicit(&__btrc_arc_shutdown, memory_order_acquire)) {\n                __'
            'btrc_arc_unlock_raw();\n                fprintf(stderr, "btrc: ARC operat'
            'ion after shutdown\\n");\n                exit(1);\n            }\n         '
            '   if (!__btrc_arc_any_topology_active()) {\n                atomic_store'
            '_explicit(\n                    &__btrc_arc_snapshotting, 1, memory_order'
            '_seq_cst);\n                atomic_store_explicit(\n                    &_'
            '_btrc_arc_snapshot_pending, 0, memory_order_release);\n                __'
            'btrc_arc_unlock_raw();\n                __btrc_arc_drain_all_mutators();\n'
            '                return;\n            }\n            __btrc_arc_unlock_raw('
            ');\n        }\n        __btrc_arc_lock_relax();\n    }\n}\n\nstatic void __btr'
            'c_arc_exclusive_snapshot_end(void) {\n    __btrc_arc_lock_raw();\n    if ('
            '!atomic_load_explicit(\n            &__btrc_arc_snapshotting, memory_orde'
            'r_acquire)) {\n        __btrc_arc_unlock_raw();\n        fprintf(stderr, "'
            'btrc: invalid ARC snapshot completion\\n");\n        exit(1);\n    }\n    at'
            'omic_store_explicit(\n        &__btrc_arc_snapshotting, 0, memory_order_r'
            'elease);\n    __btrc_arc_unlock_raw();\n}'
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
            'static void __btrc_arc_register_incoming(\n        void* object, void* ow'
            'ner) {\n    if (!owner) {\n        fprintf(stderr, "btrc: managed edge req'
            'uires an owner\\n");\n        exit(1);\n    }\n    __btrc_arc_header* header'
            ' = __btrc_arc_header_of(object);\n    if (!header->type || !header->type-'
            '>visit) return;\n    __btrc_arc_incoming* incoming = (__btrc_arc_incoming'
            '*)\n        __btrc_safe_realloc(NULL, sizeof(__btrc_arc_incoming));\n    i'
            'ncoming->owner = owner;\n    incoming->next = header->incoming;\n    heade'
            'r->incoming = incoming;\n    if (owner != object)\n        atomic_store_ex'
            'plicit(\n            &header->live_witness, owner, memory_order_release);'
            '\n}'
        ),
        depends_on=('__btrc_arc_header_of', '__btrc_safe_realloc'),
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
            '   size_t stripe = __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter('
            'stripe);\n    __btrc_arc_obj_lock(object);\n    __btrc_arc_validate(object'
            ');\n    __btrc_arc_header* header = __btrc_arc_header_of(object);\n    con'
            'st __btrc_arc_type* type = header->type;\n    if (atomic_load_explicit(&h'
            'eader->state, memory_order_acquire) != __BTRC_ARC_LIVE) {\n        __btrc'
            '_arc_obj_unlock(object);\n        __btrc_arc_mutator_leave(stripe);\n     '
            '   if (recoverable) return 1;\n        __btrc_arc_raise_unlocked(\n       '
            '     type, "cannot retain destroying managed object");\n    }\n    int pre'
            'v = atomic_fetch_add_explicit(&header->rc, 1, memory_order_relaxed);\n   '
            ' if (prev == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\\'
            'n"); exit(1); }\n    void* witness = atomic_load_explicit(&header->live_w'
            'itness, memory_order_relaxed);\n    if (witness == object) {\n        atom'
            'ic_compare_exchange_strong_explicit(\n            &header->live_witness, '
            '&witness, NULL,\n            memory_order_relaxed, memory_order_relaxed);'
            '\n    }\n    __btrc_arc_validate(object);\n    __btrc_arc_obj_unlock(object'
            ');\n    __btrc_arc_mutator_leave(stripe);\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_validate', '__btrc_arc_mutation_lock', '__btrc_arc_deferred_state'),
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
            'void* owner, int recoverable) {\n    if (!object) return 0;\n    size_t st'
            'ripe = __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n   '
            ' __btrc_arc_header* header = __btrc_arc_header_of(object);\n    if (heade'
            'r->type && !header->type->visit) {\n        __btrc_arc_validate_unlocked('
            'object);\n        if (owner) __btrc_arc_validate_unlocked(owner);\n       '
            ' const __btrc_arc_type* error_type = header->type;\n        int obj_state'
            ' = atomic_load_explicit(&header->state, memory_order_acquire);\n        i'
            'nt owner_bad = owner && atomic_load_explicit(\n            &__btrc_arc_he'
            'ader_of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;\n       '
            ' if (obj_state != __BTRC_ARC_LIVE || owner_bad) {\n            if (owner_'
            'bad) error_type = __btrc_arc_header_of(owner)->type;\n            __btrc_'
            'arc_mutator_leave(stripe);\n            if (recoverable) return 1;\n      '
            '      __btrc_arc_raise_unlocked(\n                error_type, "cannot ret'
            'ain destroying managed object");\n        }\n        if (!owner) {\n       '
            '     fprintf(stderr, "btrc: managed edge requires an owner\\n");\n        '
            '    exit(1);\n        }\n        int prev_rc = atomic_fetch_add_explicit(&'
            'header->rc, 1, memory_order_relaxed);\n        if (prev_rc == INT_MAX) { '
            'fprintf(stderr, "btrc: reference count overflow\\n"); exit(1); }\n        '
            'int prev_erc = atomic_fetch_add_explicit(&header->edge_rc, 1, memory_ord'
            'er_release);\n        if (prev_erc == INT_MAX) { fprintf(stderr, "btrc: r'
            'eference count overflow\\n"); exit(1); }\n        __btrc_arc_mutator_leave'
            '(stripe);\n        return 0;\n    }\n    void* locks[3];\n    int lock_count'
            ' = 0;\n    __btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);\n'
            '    __btrc_arc_validate(object);\n    if (owner) __btrc_arc_validate(owne'
            'r);\n    const __btrc_arc_type* error_type = header->type;\n    int obj_st'
            'ate = atomic_load_explicit(&header->state, memory_order_acquire);\n    in'
            't owner_bad = owner && atomic_load_explicit(\n        &__btrc_arc_header_'
            'of(owner)->state, memory_order_acquire) != __BTRC_ARC_LIVE;\n    if (obj_'
            'state != __BTRC_ARC_LIVE || owner_bad) {\n        if (owner_bad) error_ty'
            'pe = __btrc_arc_header_of(owner)->type;\n        __btrc_arc_unlock_objs(l'
            'ocks, lock_count);\n        __btrc_arc_mutator_leave(stripe);\n        if '
            '(recoverable) return 1;\n        __btrc_arc_raise_unlocked(\n            e'
            'rror_type, "cannot retain destroying managed object");\n    }\n    int pre'
            'v_rc = atomic_fetch_add_explicit(&header->rc, 1, memory_order_relaxed);\n'
            '    if (prev_rc == INT_MAX) { fprintf(stderr, "btrc: reference count ove'
            'rflow\\n"); exit(1); }\n    int prev_erc = atomic_fetch_add_explicit(&head'
            'er->edge_rc, 1, memory_order_release);\n    if (prev_erc == INT_MAX) { fp'
            'rintf(stderr, "btrc: reference count overflow\\n"); exit(1); }\n    __btrc'
            '_arc_register_incoming(object, owner);\n    __btrc_arc_validate(object);\n'
            '    __btrc_arc_unlock_objs(locks, lock_count);\n    __btrc_arc_mutator_le'
            'ave(stripe);\n    return 0;\n}'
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
            ' void* owner, int recoverable) {\n    if (!object) return 0;\n    size_t s'
            'tripe = __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n  '
            '  __btrc_arc_header* header = __btrc_arc_header_of(object);\n    if (head'
            'er->type && !header->type->visit) {\n        int lock_owner = owner && ow'
            'ner != object\n            && (!__btrc_arc_header_of(owner)->type\n       '
            '         || __btrc_arc_header_of(owner)->type->visit != NULL);\n        i'
            'f (lock_owner) __btrc_arc_obj_lock(owner);\n        __btrc_arc_validate_u'
            'nlocked(object);\n        if (owner) {\n            if (lock_owner) __btrc'
            '_arc_validate(owner);\n            else __btrc_arc_validate_unlocked(owne'
            'r);\n        }\n        const __btrc_arc_type* error_type = header->type;\n'
            '        int obj_state = atomic_load_explicit(&header->state, memory_orde'
            'r_acquire);\n        int owner_bad = owner && atomic_load_explicit(\n     '
            '       &__btrc_arc_header_of(owner)->state, memory_order_acquire) != __B'
            'TRC_ARC_LIVE;\n        if (obj_state != __BTRC_ARC_LIVE || owner_bad) {\n '
            '           if (owner_bad) error_type = __btrc_arc_header_of(owner)->type'
            ';\n            if (lock_owner) __btrc_arc_obj_unlock(owner);\n            '
            '__btrc_arc_mutator_leave(stripe);\n            if (recoverable) return 1;'
            '\n            __btrc_arc_raise_unlocked(\n                error_type, "can'
            'not retain destroying managed object");\n        }\n        if (!owner) {\n'
            '            if (lock_owner) __btrc_arc_obj_unlock(owner);\n            fp'
            'rintf(stderr, "btrc: managed edge requires an owner\\n");\n            exi'
            't(1);\n        }\n        int prev_erc = atomic_fetch_add_explicit(&header'
            '->edge_rc, 1, memory_order_acq_rel);\n        if (prev_erc < 0 || prev_er'
            'c == INT_MAX) {\n            fprintf(stderr, "btrc: invalid owned-edge ad'
            'option\\n");\n            exit(1);\n        }\n        __btrc_arc_validate_u'
            'nlocked(object);\n        if (lock_owner) __btrc_arc_obj_unlock(owner);\n '
            '       __btrc_arc_mutator_leave(stripe);\n        return 0;\n    }\n    voi'
            'd* locks[3];\n    int lock_count = 0;\n    __btrc_arc_lock_objs(object, ow'
            'ner, NULL, locks, lock_count);\n    __btrc_arc_validate(object);\n    if ('
            'owner) __btrc_arc_validate(owner);\n    const __btrc_arc_type* error_type'
            ' = header->type;\n    int obj_state = atomic_load_explicit(&header->state'
            ', memory_order_acquire);\n    int owner_bad = owner && atomic_load_explic'
            'it(\n        &__btrc_arc_header_of(owner)->state, memory_order_acquire) !'
            '= __BTRC_ARC_LIVE;\n    if (obj_state != __BTRC_ARC_LIVE || owner_bad) {\n'
            '        if (owner_bad) error_type = __btrc_arc_header_of(owner)->type;\n '
            '       __btrc_arc_unlock_objs(locks, lock_count);\n        __btrc_arc_mut'
            'ator_leave(stripe);\n        if (recoverable) return 1;\n        __btrc_ar'
            'c_raise_unlocked(\n            error_type, "cannot retain destroying mana'
            'ged object");\n    }\n    int cur_erc = atomic_load_explicit(&header->edge'
            '_rc, memory_order_relaxed);\n    int cur_rc = atomic_load_explicit(&heade'
            'r->rc, memory_order_acquire);\n    if (cur_erc == INT_MAX || cur_erc >= c'
            'ur_rc) {\n        fprintf(stderr, "btrc: invalid owned-edge adoption\\n");'
            '\n        exit(1);\n    }\n    __btrc_arc_register_incoming(object, owner);'
            '\n    atomic_fetch_add_explicit(&header->edge_rc, 1, memory_order_release'
            ');\n    __btrc_arc_validate(object);\n    __btrc_arc_unlock_objs(locks, lo'
            'ck_count);\n    __btrc_arc_mutator_leave(stripe);\n    return 0;\n}'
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
            'ner) {\n    if (!object) return 0;\n    size_t stripe = __btrc_arc_my_stri'
            'pe();\n    __btrc_arc_mutator_enter(stripe);\n    __btrc_arc_header* heade'
            'r = __btrc_arc_header_of(object);\n    if (header->type && !header->type-'
            '>visit) {\n        int lock_owner = owner && owner != object\n            '
            '&& (!__btrc_arc_header_of(owner)->type\n                || __btrc_arc_hea'
            'der_of(owner)->type->visit != NULL);\n        if (lock_owner) __btrc_arc_'
            'obj_lock(owner);\n        __btrc_arc_validate_unlocked(object);\n        i'
            'f (owner) {\n            if (lock_owner) __btrc_arc_validate(owner);\n    '
            '        else __btrc_arc_validate_unlocked(owner);\n        }\n        int '
            'obj_state = atomic_load_explicit(&header->state, memory_order_acquire);\n'
            '        int owner_state = owner\n            ? atomic_load_explicit(&__bt'
            'rc_arc_header_of(owner)->state, memory_order_acquire)\n            : __BT'
            'RC_ARC_LIVE;\n        if (obj_state != __BTRC_ARC_LIVE\n                ||'
            ' (owner && owner_state != __BTRC_ARC_LIVE\n                    && owner_s'
            'tate != __BTRC_ARC_DESTROYING)) {\n            const __btrc_arc_type* typ'
            'e = header->type;\n            if (owner && owner_state != __BTRC_ARC_LIV'
            'E\n                    && owner_state != __BTRC_ARC_DESTROYING)\n         '
            '       type = __btrc_arc_header_of(owner)->type;\n            if (lock_ow'
            'ner) __btrc_arc_obj_unlock(owner);\n            __btrc_arc_mutator_leave('
            'stripe);\n            __btrc_arc_raise_unlocked(\n                type, "c'
            'annot retain destroying managed object");\n        }\n        if (lock_own'
            'er) __btrc_arc_obj_unlock(owner);\n        __btrc_arc_mutator_leave(strip'
            'e);\n        return 0;\n    }\n    void* locks[3];\n    int lock_count = 0;\n'
            '    __btrc_arc_lock_objs(object, owner, NULL, locks, lock_count);\n    __'
            'btrc_arc_validate(object);\n    if (owner) __btrc_arc_validate(owner);\n  '
            '  int obj_state = atomic_load_explicit(&header->state, memory_order_acqu'
            'ire);\n    int owner_state = owner\n        ? atomic_load_explicit(&__btrc'
            '_arc_header_of(owner)->state, memory_order_acquire)\n        : __BTRC_ARC'
            '_LIVE;\n    if (obj_state != __BTRC_ARC_LIVE\n            || (owner && own'
            'er_state != __BTRC_ARC_LIVE\n                && owner_state != __BTRC_ARC'
            '_DESTROYING)) {\n        const __btrc_arc_type* type = header->type;\n    '
            '    if (owner && owner_state != __BTRC_ARC_LIVE\n                && owner'
            '_state != __BTRC_ARC_DESTROYING)\n            type = __btrc_arc_header_of'
            '(owner)->type;\n        __btrc_arc_unlock_objs(locks, lock_count);\n      '
            '  __btrc_arc_mutator_leave(stripe);\n        __btrc_arc_raise_unlocked(\n '
            '           type, "cannot retain destroying managed object");\n    }\n    _'
            '_btrc_arc_unregister_incoming(object, owner);\n    __btrc_arc_unlock_objs'
            '(locks, lock_count);\n    __btrc_arc_mutator_leave(stripe);\n    return 0;'
            '\n}'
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
            'a slot and owner\\n");\n        exit(1);\n    }\n    size_t stripe = __btrc_'
            'arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n    size_t slot_s'
            ' = __btrc_arc_slot_stripe((const void*)slot_storage);\n    __btrc_arc_slo'
            't_lock(slot_s);\n    void* object = access(slot_storage, NULL, NULL, 0);\n'
            '    void* locks[3];\n    int lock_count = 0;\n    int owner_locked = !__bt'
            'rc_arc_header_of(owner)->type\n        || __btrc_arc_header_of(owner)->ty'
            'pe->visit != NULL;\n    int object_locked = object\n        && (!__btrc_ar'
            'c_header_of(object)->type\n            || __btrc_arc_header_of(object)->t'
            'ype->visit != NULL);\n    int replacement_locked = replacement\n        &&'
            ' (!__btrc_arc_header_of(replacement)->type\n            || __btrc_arc_hea'
            'der_of(replacement)->type->visit != NULL);\n    __btrc_arc_lock_objs(\n   '
            '     owner_locked ? owner : NULL,\n        object_locked ? object : NULL,'
            '\n        replacement_locked ? replacement : NULL,\n        locks, lock_co'
            'unt);\n    if (owner_locked) __btrc_arc_validate(owner);\n    else __btrc_'
            'arc_validate_unlocked(owner);\n    __btrc_arc_header* owner_header = __bt'
            'rc_arc_header_of(owner);\n    const __btrc_arc_type* error_type = owner_h'
            'eader->type;\n    int owner_state = atomic_load_explicit(&owner_header->s'
            'tate, memory_order_acquire);\n    int invalid_publication = replacement &'
            '& owner_state != __BTRC_ARC_LIVE;\n    if (replacement) {\n        if (rep'
            'lacement_locked) __btrc_arc_validate(replacement);\n        else __btrc_a'
            'rc_validate_unlocked(replacement);\n        if (atomic_load_explicit(\n   '
            '             &__btrc_arc_header_of(replacement)->state, memory_order_acq'
            'uire)\n                != __BTRC_ARC_LIVE) {\n            invalid_publicat'
            'ion = 1;\n            error_type = __btrc_arc_header_of(replacement)->typ'
            'e;\n        }\n    }\n    if (invalid_publication) {\n        __btrc_arc_unl'
            'ock_objs(locks, lock_count);\n        __btrc_arc_slot_unlock(slot_s);\n   '
            '     __btrc_arc_mutator_leave(stripe);\n        if (recoverable) return -'
            '1;\n        __btrc_arc_raise_unlocked(\n            error_type, "cannot re'
            'tain destroying managed object");\n        return -1;\n    }\n    if (!repl'
            'acement && owner_state != __BTRC_ARC_LIVE\n            && owner_state != '
            '__BTRC_ARC_DESTROYING) {\n        __btrc_arc_unlock_objs(locks, lock_coun'
            't);\n        __btrc_arc_slot_unlock(slot_s);\n        __btrc_arc_mutator_l'
            'eave(stripe);\n        __btrc_arc_raise_unlocked(\n            error_type,'
            ' "cannot retain destroying managed object");\n        return -1;\n    }\n  '
            '  const __btrc_arc_type* suspect_type = NULL;\n    void* suspect_obj = NU'
            'LL;\n    if (object == replacement) {\n        if (replacement && adopt) {'
            '\n            if (replacement_locked) {\n                __btrc_arc_releas'
            'e_locked_obj(replacement, fallback, 0, &suspect_type);\n                i'
            'f (suspect_type) suspect_obj = replacement;\n            } else {\n       '
            '         __btrc_arc_release_leaf_obj(replacement, 0);\n            }\n    '
            '    }\n        __btrc_arc_unlock_objs(locks, lock_count);\n        __btrc_'
            'arc_slot_unlock(slot_s);\n        if (suspect_obj)\n            __btrc_arc'
            '_maybe_suspect_pinned(suspect_obj, suspect_type, stripe);\n        __btrc'
            '_arc_mutator_leave(stripe);\n        if (__btrc_tls.arc_deferred_head) __'
            'btrc_arc_drain_deferred(0);\n        return 0;\n    }\n    if (access(slot_'
            'storage, object, replacement, 1) != object) {\n        __btrc_arc_unlock_'
            'objs(locks, lock_count);\n        __btrc_arc_slot_unlock(slot_s);\n       '
            ' __btrc_arc_mutator_leave(stripe);\n        fprintf(stderr, "btrc: manage'
            'd edge changed during transaction\\n");\n        exit(1);\n    }\n    if (ob'
            'ject) {\n        if (object_locked) __btrc_arc_validate(object);\n        '
            'else __btrc_arc_validate_unlocked(object);\n        __btrc_arc_unregister'
            '_incoming(object, owner);\n    }\n    if (replacement) {\n        __btrc_ar'
            'c_header* next = __btrc_arc_header_of(replacement);\n        if (adopt) {'
            '\n            if (replacement_locked) {\n                int cur_erc = ato'
            'mic_load_explicit(&next->edge_rc, memory_order_relaxed);\n               '
            ' int cur_rc = atomic_load_explicit(&next->rc, memory_order_acquire);\n   '
            '             if (cur_erc == INT_MAX || cur_erc >= cur_rc) {\n            '
            '        fprintf(stderr, "btrc: invalid owned-edge adoption\\n");\n        '
            '            exit(1);\n                }\n                __btrc_arc_regist'
            'er_incoming(replacement, owner);\n                atomic_fetch_add_explic'
            'it(&next->edge_rc, 1, memory_order_release);\n            } else {\n      '
            '          int prev_erc = atomic_fetch_add_explicit(\n                    '
            '&next->edge_rc, 1, memory_order_acq_rel);\n                if (prev_erc <'
            ' 0 || prev_erc == INT_MAX) {\n                    fprintf(stderr, "btrc: '
            'invalid owned-edge adoption\\n");\n                    exit(1);\n          '
            '      }\n            }\n        } else {\n            int prev_rc = atomic_'
            'fetch_add_explicit(&next->rc, 1, memory_order_relaxed);\n            if ('
            'prev_rc == INT_MAX) { fprintf(stderr, "btrc: reference count overflow\\n"'
            '); exit(1); }\n            int prev_erc = atomic_fetch_add_explicit(&next'
            '->edge_rc, 1, memory_order_release);\n            if (prev_erc == INT_MAX'
            ') { fprintf(stderr, "btrc: reference count overflow\\n"); exit(1); }\n    '
            '        __btrc_arc_register_incoming(replacement, owner);\n        }\n    '
            '    if (replacement_locked) __btrc_arc_validate(replacement);\n        el'
            'se __btrc_arc_validate_unlocked(replacement);\n    }\n    if (object) {\n  '
            '      if (object_locked) {\n            __btrc_arc_release_locked_obj(obj'
            'ect, fallback, 1, &suspect_type);\n            if (suspect_type) suspect_'
            'obj = object;\n        } else {\n            __btrc_arc_release_leaf_obj(o'
            'bject, 1);\n        }\n    }\n    __btrc_arc_unlock_objs(locks, lock_count)'
            ';\n    __btrc_arc_slot_unlock(slot_s);\n    if (suspect_obj)\n        __btr'
            'c_arc_maybe_suspect_pinned(suspect_obj, suspect_type, stripe);\n    __btr'
            'c_arc_mutator_leave(stripe);\n    if (__btrc_tls.arc_deferred_head) __btr'
            'c_arc_drain_deferred(0);\n    return 0;\n}'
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
            ' (!object) return 0;\n    size_t stripe = __btrc_arc_my_stripe();\n    __b'
            'trc_arc_mutator_enter(stripe);\n    const __btrc_arc_type* runtime_type ='
            ' __btrc_arc_type_of(object, type);\n    if (!runtime_type || !runtime_typ'
            'e->destroy) {\n        fprintf(stderr, "btrc: untyped managed release\\n")'
            ';\n        exit(1);\n    }\n    if (!runtime_type->visit) {\n        __btrc_'
            'arc_release_leaf_obj(object, 1);\n        __btrc_arc_mutator_leave(stripe'
            ');\n        if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0'
            ');\n        return 0;\n    }\n    __btrc_arc_obj_lock(object);\n    const __'
            'btrc_arc_type* suspect_type = NULL;\n    __btrc_arc_release_locked_obj(ob'
            'ject, type, 1, &suspect_type);\n    __btrc_arc_obj_unlock(object);\n    if'
            ' (suspect_type)\n        __btrc_arc_maybe_suspect_pinned(object, suspect_'
            'type, stripe);\n    __btrc_arc_mutator_leave(stripe);\n    if (__btrc_tls.'
            'arc_deferred_head) __btrc_arc_drain_deferred(0);\n    return 0;\n}'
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
            't __btrc_arc_type* type) {\n    if (!object) return 0;\n    size_t stripe '
            '= __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n    __bt'
            'rc_arc_header* header = __btrc_arc_header_of(object);\n    const __btrc_a'
            'rc_type* runtime_type = __btrc_arc_type_of(object, type);\n    if (!runti'
            'me_type || !runtime_type->destroy) {\n        fprintf(stderr, "btrc: unty'
            'ped managed release\\n");\n        exit(1);\n    }\n    if (!runtime_type->v'
            'isit) {\n        __btrc_arc_validate_unlocked(object);\n        if (atomic'
            '_load_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE)'
            ' {\n            fprintf(stderr, "btrc: release of non-live managed object'
            '\\n");\n            exit(1);\n        }\n        int prev_rc = atomic_fetch_'
            'sub_explicit(&header->rc, 1, memory_order_acq_rel);\n        if (prev_rc '
            '<= 0) {\n            fprintf(stderr, "btrc: reference count underflow\\n")'
            ';\n            exit(1);\n        }\n        if (prev_rc == 1) {\n           '
            ' if (atomic_load_explicit(&header->edge_rc, memory_order_acquire) != 0\n '
            '                   || header->incoming != NULL) {\n                fprint'
            'f(stderr, "btrc: terminal object retained an incoming edge\\n");\n        '
            '        exit(1);\n            }\n            if (atomic_load_explicit(&hea'
            'der->in_suspects, memory_order_acquire)) {\n                __btrc_arc_su'
            'spect_lock();\n                __btrc_forget_suspect(object);\n           '
            '     __btrc_arc_suspect_unlock();\n            }\n            __btrc_arc_e'
            'nqueue_locked(object);\n        }\n        __btrc_arc_mutator_leave(stripe'
            ');\n        if (__btrc_tls.arc_deferred_head) __btrc_arc_drain_deferred(0'
            ');\n        return 0;\n    }\n    __btrc_arc_obj_lock(object);\n    __btrc_a'
            'rc_validate(object);\n    if (atomic_load_explicit(&header->state, memory'
            '_order_acquire) != __BTRC_ARC_LIVE) {\n        fprintf(stderr, "btrc: rel'
            'ease of non-live managed object\\n");\n        exit(1);\n    }\n    int cur_'
            'erc = atomic_load_explicit(&header->edge_rc, memory_order_relaxed);\n    '
            'int prev_rc = atomic_fetch_sub_explicit(&header->rc, 1, memory_order_acq'
            '_rel);\n    if (prev_rc <= 0) {\n        fprintf(stderr, "btrc: reference '
            'count underflow\\n");\n        exit(1);\n    }\n    if (prev_rc == 1) {\n    '
            '    if (cur_erc != 0 || header->incoming != NULL) {\n            fprintf('
            'stderr, "btrc: terminal object retained an incoming edge\\n");\n          '
            '  exit(1);\n        }\n        if (atomic_load_explicit(&header->in_suspec'
            'ts, memory_order_acquire)) {\n            __btrc_arc_suspect_lock();\n    '
            '        __btrc_forget_suspect(object);\n            __btrc_arc_suspect_un'
            'lock();\n        }\n        __btrc_arc_enqueue_locked(object);\n    } else '
            '{\n        __btrc_arc_validate(object);\n    }\n    __btrc_arc_obj_unlock(o'
            'bject);\n    __btrc_arc_mutator_leave(stripe);\n    if (__btrc_tls.arc_def'
            'erred_head) __btrc_arc_drain_deferred(0);\n    return 0;\n}'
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
            ' return 0;\n    size_t stripe = __btrc_arc_my_stripe();\n    __btrc_arc_mu'
            'tator_enter(stripe);\n    __btrc_arc_obj_lock(object);\n    __btrc_arc_val'
            'idate(object);\n    __btrc_arc_obj_unlock(object);\n    __btrc_arc_mutator'
            '_leave(stripe);\n    return 0;\n}'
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
            'g is dropped: the first error\n * wins. */\nstatic inline void __btrc_erro'
            'r_raise(const char* message) {\n    if (__btrc_tls.error_pending) return;'
            '\n    __btrc_copy_error_message(\n        __btrc_tls.error_msg, sizeof __b'
            'trc_tls.error_msg,\n        message ? message : "Unknown exception");\n   '
            ' __btrc_tls.error_pending = 1;\n}'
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
            'static inline _Noreturn void __btrc_error_unhandled(void) {\n    char mes'
            'sage[sizeof __btrc_tls.error_msg];\n    memcpy(message, __btrc_tls.error_'
            'msg, sizeof message);\n    __btrc_tls.error_pending = 0;\n    (void)__btrc'
            '_flush_cycles();\n    fprintf(stderr, "Unhandled exception: %s\\n", messag'
            'e);\n    exit(1);\n}'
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
            ' fallback) {\n    if (!slot_storage || !access) return 0;\n    size_t stri'
            'pe = __btrc_arc_my_stripe();\n    __btrc_arc_mutator_enter(stripe);\n    s'
            'ize_t slot_s = __btrc_arc_slot_stripe((const void*)slot_storage);\n    __'
            'btrc_arc_slot_lock(slot_s);\n    void* object = access(slot_storage, NULL'
            ', NULL, 0);\n    if (!object) {\n        __btrc_arc_slot_unlock(slot_s);\n '
            '       __btrc_arc_mutator_leave(stripe);\n        return 0;\n    }\n    __b'
            'trc_arc_obj_lock(object);\n    __btrc_arc_validate(object);\n    const __b'
            'trc_arc_type* type = __btrc_arc_type_of(object, fallback);\n    if (!type'
            ' || !type->destroy) { fprintf(stderr, "btrc: untyped managed destroy\\n")'
            '; exit(1); }\n    __btrc_arc_header* header = __btrc_arc_header_of(object'
            ');\n    if (atomic_load_explicit(&header->state, memory_order_acquire) !='
            ' __BTRC_ARC_LIVE\n            || atomic_load_explicit(&header->rc, memory'
            '_order_acquire) != 1\n            || atomic_load_explicit(&header->edge_r'
            'c, memory_order_acquire) != 0\n            || header->incoming != NULL) {'
            '\n        __btrc_arc_obj_unlock(object);\n        __btrc_arc_slot_unlock(s'
            'lot_s);\n        __btrc_arc_mutator_leave(stripe);\n        if (BTRC_ERROR'
            '_RETURN) {\n            __btrc_error_raise("cannot delete shared managed '
            'object");\n            return 0;\n        }\n        __btrc_arc_raise_unloc'
            'ked(\n            type, "cannot delete shared managed object");\n    }\n   '
            ' if (access(slot_storage, object, NULL, 1) != object) {\n        __btrc_a'
            'rc_obj_unlock(object);\n        __btrc_arc_slot_unlock(slot_s);\n        _'
            '_btrc_arc_mutator_leave(stripe);\n        fprintf(stderr, "btrc: managed '
            'delete slot changed during transaction\\n");\n        exit(1);\n    }\n    a'
            'tomic_store_explicit(&header->rc, 0, memory_order_release);\n    atomic_s'
            'tore_explicit(&header->live_witness, NULL, memory_order_relaxed);\n    if'
            ' (atomic_load_explicit(&header->in_suspects, memory_order_acquire)) {\n  '
            '      __btrc_arc_suspect_lock();\n        __btrc_forget_suspect(object);\n'
            '        __btrc_arc_suspect_unlock();\n    }\n    __btrc_arc_enqueue_locked'
            '(object);\n    __btrc_arc_obj_unlock(object);\n    __btrc_arc_slot_unlock('
            'slot_s);\n    __btrc_arc_mutator_leave(stripe);\n    __btrc_arc_drain_defe'
            'rred(0);\n    return 0;\n}'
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
            'turn 0;\n    size_t stripe = __btrc_arc_my_stripe();\n    __btrc_arc_mutat'
            'or_enter(stripe);\n    size_t slot_s = __btrc_arc_slot_stripe((const void'
            '*)slot_storage);\n    __btrc_arc_slot_lock(slot_s);\n    void* object = ac'
            'cess(slot_storage, NULL, NULL, 0);\n    if (!object) {\n        __btrc_arc'
            '_slot_unlock(slot_s);\n        __btrc_arc_mutator_leave(stripe);\n        '
            'return 0;\n    }\n    void* locks[3];\n    int lock_count = 0;\n    __btrc_a'
            'rc_lock_objs(owner, object, NULL, locks, lock_count);\n    __btrc_arc_val'
            'idate(owner);\n    __btrc_arc_validate(object);\n    const __btrc_arc_type'
            '* type = __btrc_arc_type_of(object, fallback);\n    __btrc_arc_header* ow'
            'ner_header = __btrc_arc_header_of(owner);\n    __btrc_arc_header* header '
            '= __btrc_arc_header_of(object);\n    int owner_state = atomic_load_explic'
            'it(&owner_header->state, memory_order_acquire);\n    int owner_valid = ow'
            'ner_state == __BTRC_ARC_LIVE\n        || owner_state == __BTRC_ARC_DESTRO'
            'YING;\n    int incoming_unique = (header->type && header->type->visit)\n  '
            '      ? (header->incoming && header->incoming->owner == owner\n          '
            '  && header->incoming->next == NULL)\n        : (header->incoming == NULL'
            ');\n    int unique = atomic_load_explicit(&header->state, memory_order_ac'
            'quire) == __BTRC_ARC_LIVE\n        && atomic_load_explicit(&header->rc, m'
            'emory_order_acquire) == 1\n        && atomic_load_explicit(&header->edge_'
            'rc, memory_order_acquire) == 1\n        && incoming_unique;\n    if (!owne'
            'r_valid || !unique) {\n        __btrc_arc_unlock_objs(locks, lock_count);'
            '\n        __btrc_arc_slot_unlock(slot_s);\n        __btrc_arc_mutator_leav'
            'e(stripe);\n        if (BTRC_ERROR_RETURN) {\n            __btrc_error_rai'
            'se("cannot delete shared managed object");\n            return 0;\n       '
            ' }\n        __btrc_arc_raise_unlocked(\n            type, "cannot delete s'
            'hared managed object");\n    }\n    if (access(slot_storage, object, NULL,'
            ' 1) != object) {\n        __btrc_arc_unlock_objs(locks, lock_count);\n    '
            '    __btrc_arc_slot_unlock(slot_s);\n        __btrc_arc_mutator_leave(str'
            'ipe);\n        fprintf(stderr, "btrc: managed delete slot changed during '
            'transaction\\n");\n        exit(1);\n    }\n    __btrc_arc_unregister_incomi'
            'ng(object, owner);\n    atomic_store_explicit(&header->edge_rc, 0, memory'
            '_order_release);\n    atomic_store_explicit(&header->rc, 0, memory_order_'
            'release);\n    atomic_store_explicit(&header->live_witness, NULL, memory_'
            'order_relaxed);\n    if (atomic_load_explicit(&header->in_suspects, memor'
            'y_order_acquire)) {\n        __btrc_arc_suspect_lock();\n        __btrc_fo'
            'rget_suspect(object);\n        __btrc_arc_suspect_unlock();\n    }\n    __b'
            'trc_arc_enqueue_locked(object);\n    __btrc_arc_unlock_objs(locks, lock_c'
            'ount);\n    __btrc_arc_slot_unlock(slot_s);\n    __btrc_arc_mutator_leave('
            'stripe);\n    __btrc_arc_drain_deferred(0);\n    return 0;\n}'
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
            'static void __btrc_abandon_snapshot_edge(\n        volatile void* slot_st'
            'orage, __btrc_arc_slot_access_fn access,\n        const __btrc_arc_type* '
            'type, void* opaque) {\n    __btrc_cycle_context* context = (__btrc_cycle_'
            'context*)opaque;\n    if (!slot_storage || !access) return;\n    void* obj'
            'ect = access(slot_storage, NULL, NULL, 0);\n    if (!object) return;\n    '
            'if (__btrc_cycle_find_slot(context, slot_storage) >= 0) return;\n    if ('
            'context->slot_cap == 0\n            || context->edge_count >= context->sl'
            'ot_cap / 2)\n        __btrc_cycle_grow_slots(context);\n    int target = _'
            '_btrc_cycle_add_object(context, object, type);\n    if (context->vertices'
            '[target].internal == INT_MAX)\n        __btrc_cycle_fail("partial-constru'
            'ction edge overflow");\n    context->vertices[target].internal++;\n    if '
            '(context->edge_count < 0 || context->edge_count == INT_MAX)\n        __bt'
            'rc_cycle_fail("cycle edge overflow");\n    __btrc_cycle_reserve_edges(con'
            'text, context->edge_count + 1);\n    int edge = context->edge_count++;\n  '
            '  context->edges[edge] = (__btrc_cycle_edge){\n        slot_storage, acce'
            'ss, context->source, target,\n        context->vertices[context->source].'
            'first_edge};\n    context->vertices[context->source].first_edge = edge;\n '
            '   size_t slot = __btrc_ptr_hash((const void*)slot_storage)\n        & (('
            'size_t)context->slot_cap - 1);\n    while (context->slot_marks[slot] == c'
            'ontext->slot_epoch)\n        slot = (slot + 1) & ((size_t)context->slot_c'
            'ap - 1);\n    context->slot_marks[slot] = context->slot_epoch;\n    contex'
            't->slot_keys[slot] = slot_storage;\n    context->slot_values[slot] = edge'
            ';\n    if (context->vertices[target].state == 0) {\n        context->verti'
            'ces[target].state = 3;\n        __btrc_cycle_push_queue(context, target);'
            '\n    }\n}\n\nstatic void __btrc_abandon_snapshot(\n        __btrc_cycle_cont'
            'ext* context,\n        void** roots, int root_count) {\n    if (!roots || '
            'root_count <= 0)\n        __btrc_cycle_fail("invalid construction roots")'
            ';\n    __btrc_cycle_reserve_queue(context, root_count);\n    for (int i = '
            '0; i < root_count; i++) {\n        void* root = roots[i];\n        int roo'
            't_index = __btrc_cycle_add_object(\n            context, root, __btrc_arc'
            '_header_of(root)->type);\n        __btrc_cycle_vertex* vertex = &context-'
            '>vertices[root_index];\n        if (vertex->root)\n            __btrc_cycl'
            'e_fail("duplicate construction root");\n        vertex->root = 1;\n       '
            ' if (vertex->state == 0) {\n            vertex->state = 3;\n            __'
            'btrc_cycle_push_queue(context, root_index);\n        }\n    }\n    int head'
            ' = 0;\n    while (head < context->queue_count) {\n        int current = co'
            'ntext->queue[head++];\n        __btrc_cycle_vertex* vertex = &context->ve'
            'rtices[current];\n        vertex->state = 1;\n        if (!vertex->visit) '
            'continue;\n        context->source = current;\n        vertex->visit(\n    '
            '        vertex->object, __btrc_abandon_snapshot_edge, context);\n    }\n}\n'
            '\nstatic void __btrc_abandon_mark_live(\n        __btrc_cycle_context* con'
            'text) {\n    __btrc_cycle_reserve_queue(context, context->vertex_count);\n'
            '    int head = 0;\n    int tail = 0;\n    for (int i = 0; i < context->ver'
            'tex_count; i++) {\n        __btrc_cycle_vertex* vertex = &context->vertic'
            'es[i];\n        __btrc_arc_header* header =\n            __btrc_arc_header'
            '_of(vertex->object);\n        int incoming = 0;\n        for (__btrc_arc_i'
            'ncoming* edge = header->incoming;\n                edge; edge = edge->nex'
            't) {\n            if (incoming == INT_MAX)\n                __btrc_cycle_f'
            'ail("partial-construction incoming overflow");\n            incoming++;\n '
            '       }\n        int root_hold = vertex->root ? 1 : 0;\n        if (root_'
            'hold && vertex->internal == INT_MAX)\n            __btrc_cycle_fail("part'
            'ial-construction root count overflow");\n        int owned = vertex->inte'
            'rnal + root_hold;\n        int hdr_state = atomic_load_explicit(&header->'
            'state, memory_order_acquire);\n        int hdr_rc = atomic_load_explicit('
            '&header->rc, memory_order_acquire);\n        int hdr_erc = atomic_load_ex'
            'plicit(&header->edge_rc, memory_order_acquire);\n        int incoming_ok '
            '= (header->type && header->type->visit)\n            ? (incoming == hdr_e'
            'rc)\n            : (incoming == 0);\n        if (hdr_state != __BTRC_ARC_L'
            'IVE\n                || !incoming_ok\n                || hdr_rc < owned\n  '
            '              || hdr_erc < vertex->internal)\n            __btrc_cycle_fa'
            'il("invalid escaping partial construction");\n        if (vertex->root &&'
            ' hdr_erc != vertex->internal)\n            __btrc_cycle_fail("invalid esc'
            'aping partial construction");\n        if (hdr_rc > owned) {\n            '
            'vertex->live = 1;\n            context->queue[tail++] = i;\n        }\n    '
            '}\n    while (head < tail) {\n        int source = context->queue[head++];'
            '\n        for (int edge = context->vertices[source].first_edge;\n         '
            '       edge >= 0; edge = context->edges[edge].next) {\n            int ta'
            'rget = context->edges[edge].target;\n            if (context->vertices[ta'
            'rget].live) continue;\n            context->vertices[target].live = 1;\n  '
            '          context->queue[tail++] = target;\n        }\n    }\n    for (int '
            'i = 0; i < context->vertex_count; i++) {\n        if (context->vertices[i'
            '].root\n                && context->vertices[i].live)\n            __btrc_'
            'cycle_fail("invalid escaping partial construction");\n    }\n}\n\nstatic voi'
            'd __btrc_abandon_reclaim(__btrc_cycle_context* context) {\n    for (int i'
            ' = 0; i < context->edge_count; i++) {\n        __btrc_cycle_edge* edge = '
            '&context->edges[i];\n        if (context->vertices[edge->source].live) co'
            'ntinue;\n        void* source = context->vertices[edge->source].object;\n '
            '       void* target = context->vertices[edge->target].object;\n        if'
            ' (edge->access(edge->slot_storage,\n                target, NULL, 1) != t'
            'arget)\n            __btrc_cycle_fail("managed graph changed during const'
            'ruction abandon");\n        __btrc_arc_unregister_incoming(target, source'
            ');\n        __btrc_arc_header* header = __btrc_arc_header_of(target);\n   '
            '     int cur_rc = atomic_load_explicit(&header->rc, memory_order_acquire'
            ');\n        int cur_erc = atomic_load_explicit(&header->edge_rc, memory_o'
            'rder_acquire);\n        if (cur_rc <= 0 || cur_erc <= 0)\n            __bt'
            'rc_cycle_fail("partial-construction edge underflow");\n        atomic_sto'
            're_explicit(&header->edge_rc, cur_erc - 1, memory_order_release);\n      '
            '  atomic_store_explicit(&header->rc, cur_rc - 1, memory_order_release);\n'
            '    }\n    for (int i = 0; i < context->vertex_count; i++) {\n        __bt'
            'rc_cycle_vertex* vertex = &context->vertices[i];\n        if (!vertex->ro'
            'ot) continue;\n        __btrc_arc_header* root =\n            __btrc_arc_h'
            'eader_of(vertex->object);\n        int cur_rc = atomic_load_explicit(&roo'
            't->rc, memory_order_acquire);\n        if (cur_rc <= 0)\n            __btr'
            'c_cycle_fail("partial-construction root underflow");\n        atomic_stor'
            'e_explicit(&root->rc, cur_rc - 1, memory_order_release);\n    }\n    for ('
            'int i = 0; i < context->vertex_count; i++) {\n        __btrc_cycle_vertex'
            '* vertex = &context->vertices[i];\n        __btrc_arc_header* header =\n  '
            '          __btrc_arc_header_of(vertex->object);\n        if (vertex->live'
            ') {\n            __btrc_arc_validate(vertex->object);\n            continu'
            'e;\n        }\n        if (atomic_load_explicit(&header->rc, memory_order_'
            'acquire) != 0\n                || atomic_load_explicit(&header->edge_rc, '
            'memory_order_acquire) != 0\n                || header->incoming != NULL)\n'
            '            __btrc_cycle_fail("partial construction retained a reference'
            '");\n        __btrc_forget_suspect(vertex->object);\n    }\n    for (int i '
            '= 0; i < context->vertex_count; i++) {\n        __btrc_cycle_vertex* vert'
            'ex = &context->vertices[i];\n        if (vertex->live) continue;\n        '
            'if (vertex->root)\n            __btrc_arc_header_of(vertex->object)->supp'
            'ress_hook = 1;\n        __btrc_arc_enqueue_locked(vertex->object);\n    }\n'
            '}\n\nstatic void __btrc_arc_abandon_many(\n        void** roots, int root_c'
            'ount, int free_roots) {\n    if (!roots || root_count <= 0) return;\n    _'
            '_btrc_arc_exclusive_snapshot_begin();\n    __btrc_cycle_context* context '
            '= &__btrc_cycle_scratch;\n    __btrc_cycle_reset_context(context);\n    __'
            'btrc_abandon_snapshot(context, roots, root_count);\n    __btrc_abandon_ma'
            'rk_live(context);\n    __btrc_arc_lock_raw();\n    __btrc_abandon_reclaim('
            'context);\n    __btrc_arc_unlock_raw();\n    __btrc_arc_exclusive_snapshot'
            '_end();\n    if (free_roots) free(roots);\n    __btrc_arc_drain_deferred(0'
            ');\n}\n\nstatic void __btrc_arc_abandon_now(void* object) {\n    if (!object'
            ') return;\n    void* roots[1] = {object};\n    __btrc_arc_abandon_many(roo'
            'ts, 1, 0);\n}'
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
            'c_topology_depth != 0) return;\n    for (;;) {\n        if (atomic_load_ex'
            'plicit(&__btrc_arc_shutdown, memory_order_acquire)) {\n            fprint'
            'f(stderr, "btrc: ARC operation after shutdown\\n");\n            exit(1);\n'
            '        }\n        void** batch = __btrc_tls.abandon_queue;\n        int c'
            'ount = __btrc_tls.abandon_count;\n        __btrc_tls.abandon_queue = NULL'
            ';\n        __btrc_tls.abandon_count = 0;\n        __btrc_tls.abandon_cap ='
            ' 0;\n        __btrc_tls.abandon_drain_callback = NULL;\n        if (count '
            '== 0) {\n            free(batch);\n            break;\n        }\n        __'
            'btrc_arc_abandon_many(batch, count, 1);\n    }\n}\n\nstatic void __btrc_arc_'
            'abandon(void* object) {\n    if (!object) return;\n    if (__btrc_tls.arc_'
            'topology_depth == 0) {\n        __btrc_arc_abandon_now(object);\n        r'
            'eturn;\n    }\n    size_t stripe = __btrc_arc_my_stripe();\n    __btrc_arc_'
            'mutator_enter(stripe);\n    __btrc_arc_validate_unlocked(object);\n    __b'
            'trc_arc_header* header = __btrc_arc_header_of(object);\n    if (atomic_lo'
            'ad_explicit(&header->state, memory_order_acquire) != __BTRC_ARC_LIVE) {\n'
            '        __btrc_arc_mutator_leave(stripe);\n        fprintf(stderr, "btrc:'
            ' invalid deferred construction abandon\\n");\n        exit(1);\n    }\n    i'
            'f (__btrc_tls.abandon_count < 0 || __btrc_tls.abandon_cap < 0\n          '
            '  || __btrc_tls.abandon_count > __btrc_tls.abandon_cap) {\n        __btrc'
            '_arc_mutator_leave(stripe);\n        fprintf(stderr, "btrc: invalid const'
            'ruction abandon capacity\\n");\n        exit(1);\n    }\n    for (int i = 0;'
            ' i < __btrc_tls.abandon_count; i++) {\n        if (__btrc_tls.abandon_que'
            'ue[i] == object) {\n            __btrc_arc_mutator_leave(stripe);\n       '
            '     fprintf(stderr, "btrc: duplicate deferred construction abandon\\n");'
            '\n            exit(1);\n        }\n    }\n    if (__btrc_tls.abandon_count ='
            '= INT_MAX) {\n        __btrc_arc_mutator_leave(stripe);\n        fprintf(s'
            'tderr, "btrc: construction abandon queue overflow\\n");\n        exit(1);\n'
            '    }\n    if (__btrc_tls.abandon_count >= __btrc_tls.abandon_cap) {\n    '
            '    if (__btrc_tls.abandon_cap > INT_MAX / 2) {\n            __btrc_arc_m'
            'utator_leave(stripe);\n            fprintf(stderr, "btrc: construction ab'
            'andon capacity overflow\\n");\n            exit(1);\n        }\n        int '
            'cap = __btrc_tls.abandon_cap\n            ? __btrc_tls.abandon_cap * 2 : '
            '16;\n        if ((size_t)cap > SIZE_MAX / sizeof(void*)) {\n            __'
            'btrc_arc_mutator_leave(stripe);\n            fprintf(stderr, "btrc: const'
            'ruction abandon size overflow\\n");\n            exit(1);\n        }\n      '
            '  size_t bytes = sizeof(void*) * (size_t)cap;\n        __btrc_tls.abandon'
            '_queue = (void**)__btrc_safe_realloc(\n            __btrc_tls.abandon_que'
            'ue, bytes);\n        __btrc_tls.abandon_cap = cap;\n    }\n    __btrc_tls.a'
            'bandon_queue[__btrc_tls.abandon_count++] = object;\n    __btrc_tls.abando'
            'n_drain_callback =\n        __btrc_arc_drain_abandon_queue;\n    atomic_st'
            'ore_explicit(&__btrc_arc_topology_flush_pending, 1, memory_order_release'
            ');\n    __btrc_arc_mutator_leave(stripe);\n}'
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
            'static void __btrc_collect_cycles(void) {\n    __btrc_arc_drain_deferred('
            '1);\n}'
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
            'static inline int __btrc_poll_cycles(void) {\n    if (atomic_load_explici'
            't(&__btrc_arc_shutdown, memory_order_relaxed)) {\n        fprintf(stderr,'
            ' "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }\n    if '
            '(atomic_load_explicit(&__btrc_suspect_count_atomic, memory_order_relaxed'
            ') >= 256)\n        __btrc_arc_drain_deferred(1);\n    return 0;\n}'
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
            'static void __btrc_arc_thread_state_finalize(void) {\n    if (atomic_load'
            '_explicit(&__btrc_arc_shutdown, memory_order_acquire)) {\n        fprintf'
            '(stderr, "btrc: ARC operation after shutdown\\n");\n        exit(1);\n    }'
            '\n    if (__btrc_tls.tracking != 0\n            || __btrc_tls.arc_topology'
            '_depth != 0\n            || __btrc_tls.arc_draining\n            || __btrc'
            '_tls.arc_deferred_head\n            || __btrc_tls.arc_deferred_tail\n     '
            '       || __btrc_tls.abandon_queue\n            || __btrc_tls.abandon_cou'
            'nt != 0\n            || __btrc_tls.abandon_drain_callback) {\n        fpri'
            'ntf(stderr, "btrc: ARC thread cleanup during active work\\n");\n        ex'
            'it(1);\n    }\n    free(__btrc_tls.destroyed);\n    __btrc_tls.destroyed = '
            'NULL;\n    __btrc_tls.destroyed_count = 0;\n    __btrc_tls.destroyed_cap ='
            ' 0;\n    free(__btrc_tls.abandon_queue);\n    __btrc_tls.abandon_queue = N'
            'ULL;\n    __btrc_tls.abandon_count = 0;\n    __btrc_tls.abandon_cap = 0;\n '
            '   __btrc_tls.abandon_drain_callback = NULL;\n}\nstatic void __btrc_arc_th'
            'read_state_cleanup(void) {\n    __btrc_arc_drain_pending_abandons();\n    '
            '__btrc_arc_drain_deferred(1);\n    __btrc_arc_thread_state_finalize();\n}'
        ),
        depends_on=('__btrc_arc_abandon_queue_state', '__btrc_arc_abandon_queue_drain', '__btrc_arc_drain', '__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_shutdown_state', '__btrc_arc_topology_depth_state', '__btrc_arc_deferred_state', '__btrc_destroyed_tracking', '__btrc_destroyed_capacity'),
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
            'static inline void __btrc_cycle_state_cleanup(void) {\n    __btrc_arc_thr'
            'ead_state_cleanup();\n    __btrc_flush_cycles();\n    __btrc_arc_lock_raw('
            ');\n    if (atomic_load_explicit(&__btrc_arc_shutdown, memory_order_acqui'
            're)) {\n        __btrc_arc_unlock_raw();\n        fprintf(stderr, "btrc: r'
            'epeated ARC shutdown\\n");\n        exit(1);\n    }\n    atomic_store_explic'
            'it(&__btrc_arc_shutdown, 1, memory_order_seq_cst);\n    __btrc_arc_drain_'
            'all_mutators();\n    int active_work = 0;\n    for (size_t i = 0; i < __BT'
            'RC_ARC_STRIPE_COUNT; i++) {\n        if (atomic_load_explicit(\n          '
            '          &__btrc_arc_shared.stripes[i].drains, memory_order_acquire) !='
            ' 0\n                || atomic_load_explicit(\n                    &__btrc_'
            'arc_shared.stripes[i].unwinds, memory_order_acquire) != 0) {\n           '
            ' active_work = 1;\n            break;\n        }\n    }\n    if (active_work'
            '\n            || atomic_load_explicit(\n                &__btrc_arc_snapsh'
            'otting, memory_order_acquire) != 0\n            || atomic_load_explicit(\n'
            '                &__btrc_arc_snapshot_pending, memory_order_acquire) != 0'
            '\n            || __btrc_collecting != 0) {\n        fprintf(stderr, "btrc:'
            ' ARC cleanup during active work\\n");\n        exit(1);\n    }\n    if (__bt'
            'rc_arc_any_topology_active()\n            || atomic_load_explicit(&__btrc'
            '_arc_topology_active, memory_order_acquire) != 0) {\n        fprintf(stde'
            'rr, "btrc: ARC cleanup during topology mutation\\n");\n        exit(1);\n  '
            '  }\n    free(__btrc_suspects);\n    free(__btrc_visit_table);\n    free(__'
            'btrc_destroy_table);\n    free(__btrc_suspect_keys);\n    free(__btrc_susp'
            'ect_slots);\n    free(__btrc_reverse_queue);\n    free(__btrc_reverse_keys'
            ');\n    free(__btrc_reverse_marks);\n    free(__btrc_cycle_scratch.vertice'
            's);\n    free(__btrc_cycle_scratch.edges);\n    free(__btrc_cycle_scratch.'
            'queue);\n    free(__btrc_cycle_scratch.object_keys);\n    free(__btrc_cycl'
            'e_scratch.object_values);\n    free(__btrc_cycle_scratch.object_marks);\n '
            '   free(__btrc_cycle_scratch.slot_keys);\n    free(__btrc_cycle_scratch.s'
            'lot_values);\n    free(__btrc_cycle_scratch.slot_marks);\n    memset(&__bt'
            'rc_cycle_scratch, 0, sizeof(__btrc_cycle_scratch));\n    __btrc_suspects '
            '= NULL;\n    __btrc_visit_table = NULL;\n    __btrc_destroy_table = NULL;\n'
            '    __btrc_suspect_keys = NULL;\n    __btrc_suspect_slots = NULL;\n    __b'
            'trc_reverse_queue = NULL;\n    __btrc_reverse_keys = NULL;\n    __btrc_rev'
            'erse_marks = NULL;\n    __btrc_suspect_count = __btrc_suspect_cap = 0;\n  '
            '  atomic_store_explicit(&__btrc_suspect_count_atomic, 0, memory_order_re'
            'lease);\n    __btrc_suspect_key_cap = 0;\n    __btrc_reverse_queue_cap = _'
            '_btrc_reverse_key_cap = 0;\n    atomic_store_explicit(&__btrc_reverse_cou'
            'nt, 0, memory_order_release);\n    __btrc_reverse_epoch = 0;\n    if (__bt'
            'rc_tls.arc_deferred_head || __btrc_tls.arc_deferred_tail\n            || '
            '__btrc_tls.arc_draining) {\n        fprintf(stderr, "btrc: ARC cleanup du'
            'ring active drain\\n");\n        exit(1);\n    }\n    atomic_store_explicit('
            '&__btrc_arc_topology_flush_pending, 0, memory_order_release);\n    __btrc'
            '_collecting = 0;\n    __btrc_arc_unlock_raw();\n}'
        ),
        depends_on=('__btrc_flush_cycles', '__btrc_arc_thread_state_cleanup', '__btrc_suspect_capacity', '__btrc_arc_reverse_state', '__btrc_arc_deferred_state', '__btrc_arc_drain', '__btrc_arc_lock_state', '__btrc_arc_snapshot_state', '__btrc_arc_snapshot_gate_state', '__btrc_arc_shutdown_state', '__btrc_arc_active_drains_state', '__btrc_arc_active_unwinds_state', '__btrc_arc_topology_state', '__btrc_cycle_collector_state'),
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
            '#if defined(__APPLE__)\n#include <spawn.h>\nstatic int __btrc_spawn_map_de'
            'scriptor(\n        posix_spawn_file_actions_t* actions, int source, int t'
            'arget,\n        int inherit_target) {\n    if (source >= 0)\n        return'
            ' posix_spawn_file_actions_adddup2(actions, source, target);\n    if (inhe'
            'rit_target)\n        return posix_spawn_file_actions_addinherit_np(action'
            's, target);\n    return 0;\n}\nstatic int __btrc_spawn_close_source(\n      '
            '  posix_spawn_file_actions_t* actions, int source,\n        int first, in'
            't second) {\n    if (source <= STDERR_FILENO || source == first || source'
            ' == second)\n        return 0;\n    return posix_spawn_file_actions_addclo'
            'se(actions, source);\n}\n#endif\nstatic pid_t __btrc_posix_spawn_cloexec(\n '
            '       const char* executable, char** argv, char** envp,\n        const c'
            'har* cwd, int stdout_source, int stderr_source,\n        int stdin_source'
            ', int combine_stderr, int inherit_stdin,\n        int inherit_stdout, int'
            ' inherit_stderr) {\n#if defined(__APPLE__) && defined(POSIX_SPAWN_CLOEXEC'
            '_DEFAULT)\n    posix_spawn_file_actions_t actions;\n    posix_spawnattr_t '
            'attributes;\n    int error = posix_spawn_file_actions_init(&actions);\n   '
            ' if (error != 0) { errno = error; return (pid_t)-1; }\n    error = posix_'
            'spawnattr_init(&attributes);\n    if (error != 0) {\n        (void)posix_s'
            'pawn_file_actions_destroy(&actions);\n        errno = error;\n        retu'
            'rn (pid_t)-1;\n    }\n    error = __btrc_spawn_map_descriptor(\n        &ac'
            'tions, stdout_source, STDOUT_FILENO, inherit_stdout);\n    if (error == 0'
            ') {\n        if (combine_stderr)\n            error = posix_spawn_file_act'
            'ions_adddup2(\n                &actions, STDOUT_FILENO, STDERR_FILENO);\n '
            '       else\n            error = __btrc_spawn_map_descriptor(\n           '
            '     &actions, stderr_source, STDERR_FILENO, inherit_stderr);\n    }\n    '
            'if (error == 0)\n        error = __btrc_spawn_map_descriptor(\n           '
            ' &actions, stdin_source, STDIN_FILENO, inherit_stdin);\n    if (error == '
            '0)\n        error = __btrc_spawn_close_source(\n            &actions, stdo'
            'ut_source, -1, -1);\n    if (error == 0)\n        error = __btrc_spawn_clo'
            'se_source(\n            &actions, stderr_source, stdout_source, -1);\n    '
            'if (error == 0)\n        error = __btrc_spawn_close_source(\n            &'
            'actions, stdin_source, stdout_source, stderr_source);\n    if (error == 0'
            " && cwd != NULL && cwd[0] != '\\0') {\n        /* macOS 26 replaced the _n"
            'p spelling with the plain POSIX one and\n         * deprecated the old na'
            'me. Picking the spelling the deployment target\n         * actually decla'
            'res leaves both branches warning-free, so no compiler\n         * diagnos'
            'tic has to be silenced to keep -Werror builds green. */\n#if defined(__MA'
            'C_OS_X_VERSION_MIN_REQUIRED) && defined(__MAC_26_0) \\\n        && __MAC_O'
            'S_X_VERSION_MIN_REQUIRED >= __MAC_26_0\n        error = posix_spawn_file_'
            'actions_addchdir(&actions, cwd);\n#else\n        error = posix_spawn_file_'
            'actions_addchdir_np(&actions, cwd);\n#endif\n    }\n    if (error == 0)\n   '
            '     error = posix_spawnattr_setpgroup(&attributes, (pid_t)0);\n    if (e'
            'rror == 0)\n        error = posix_spawnattr_setflags(\n            &attrib'
            'utes, (short)(POSIX_SPAWN_CLOEXEC_DEFAULT\n                | POSIX_SPAWN_'
            'SETPGROUP));\n    pid_t child = (pid_t)-1;\n    if (error == 0)\n        er'
            'ror = posix_spawn(\n            &child, executable, &actions, &attributes'
            ', argv, envp);\n    (void)posix_spawnattr_destroy(&attributes);\n    (void'
            ')posix_spawn_file_actions_destroy(&actions);\n    if (error != 0) { errno'
            ' = error; return (pid_t)-1; }\n    return child;\n#else\n    (void)executab'
            'le; (void)argv; (void)envp; (void)cwd;\n    (void)stdout_source; (void)st'
            'derr_source; (void)stdin_source;\n    (void)combine_stderr; (void)inherit'
            '_stdin;\n    (void)inherit_stdout; (void)inherit_stderr;\n    return (pid_'
            't)-2;\n#endif\n}'
        ),
        depends_on=(),
        required_headers=('errno.h', 'sys/types.h', 'unistd.h'),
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
            '\n            return -1;\n        }\n        if (current.sa_handler == SIG_'
            'IGN) continue;\n        struct sigaction reset;\n        memset(&reset, 0,'
            ' sizeof(reset));\n        reset.sa_handler = SIG_DFL;\n        if (sigempt'
            'yset(&reset.sa_mask) != 0\n                || sigaction(signal_number, &r'
            'eset, NULL) != 0) {\n            if (errno == EINVAL) continue;\n         '
            '   return -1;\n        }\n    }\n    if (sigprocmask(SIG_SETMASK, previous_'
            'mask, NULL) != 0)\n        return -1;\n    return 0;\n}'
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
            'static int __btrc_thread_guard(\n        __btrc_thread_t* t, __btrc_hook_'
            "fn hook, void* object) {\n    char error[1024];\n    error[0] = '\\0';\n    "
            'int failed = __btrc_arc_guard_hook(\n        hook, object, error, sizeof '
            'error);\n    if (failed && !t->has_worker_error) {\n        memcpy(t->work'
            'er_error, error, sizeof t->worker_error);\n        t->has_worker_error = '
            '1;\n    }\n    return failed;\n}\n\nstatic void __btrc_thread_entry_thunk(voi'
            'd* raw) {\n    __btrc_thread_t* t = (__btrc_thread_t*)raw;\n    t->result '
            '= t->fn(t->arg);\n}\n\nstatic void __btrc_thread_arc_cleanup_thunk(void* un'
            'used) {\n    (void)unused;\n    __btrc_arc_thread_state_cleanup();\n}\n\nstat'
            'ic void* __btrc_thread_wrapper(void* raw) {\n    __btrc_thread_t* t = (__'
            'btrc_thread_t*)raw;\n    if (BTRC_ERROR_RETURN) {\n        /* Only the ent'
            "ry can raise: the argument disposer and the thread's\n         * ARC clea"
            "nup are releases. The depth stays at 1 for the thread's\n         * life,"
            ' so __btrc_native_thread_invoke refuses a call from a thread\n         * '
            'btrc owns. */\n        __btrc_tls.native_entry_depth = 1;\n        if (__b'
            'trc_error_guard(\n                __btrc_thread_entry_thunk, t,\n         '
            '       t->worker_error, sizeof t->worker_error))\n            t->has_work'
            'er_error = 1;\n        if (t->dispose_arg) t->dispose_arg(t->arg);\n      '
            '  t->arg = NULL;\n        t->dispose_arg = NULL;\n        __btrc_arc_threa'
            'd_state_cleanup();\n        __btrc_try_state_cleanup();\n        return NU'
            'LL;\n    }\n    (void)__btrc_thread_guard(\n        t, __btrc_thread_entry_'
            'thunk, t);\n    if (t->dispose_arg)\n        (void)__btrc_thread_guard(t, '
            't->dispose_arg, t->arg);\n    t->arg = NULL;\n    t->dispose_arg = NULL;\n '
            '   int cleanup_failed = __btrc_thread_guard(\n        t, __btrc_thread_ar'
            'c_cleanup_thunk, NULL);\n    if (cleanup_failed)\n        __btrc_arc_threa'
            'd_state_finalize();\n    __btrc_try_state_cleanup();\n    return NULL;\n}\n\n'
            'static __btrc_thread_t* __btrc_thread_spawn(\n        void* (*fn)(void*),'
            ' void* arg,\n        __btrc_thread_arg_dispose dispose_arg,\n        const'
            ' void* result_context, size_t context_size,\n        __btrc_thread_result'
            '_dispose dispose_result,\n        __btrc_raise_fn raise_result) {\n    if '
            '(!fn) { fprintf(stderr, "btrc: cannot spawn a null thread function\\n"); '
            'exit(1); }\n    if (dispose_arg && !arg) { fprintf(stderr, "btrc: cannot '
            'dispose a null thread argument\\n"); exit(1); }\n    if ((!result_context)'
            ' != (context_size == 0) || (result_context && !dispose_result)) { fprint'
            'f(stderr, "btrc: invalid thread result disposal context\\n"); exit(1); }\n'
            '    if (raise_result && !dispose_result) { fprintf(stderr, "btrc: invali'
            'd thread result raise callback\\n"); exit(1); }\n    __btrc_thread_t* t = '
            '(__btrc_thread_t*)__btrc_safe_realloc(\n        NULL, sizeof(__btrc_threa'
            'd_t));\n    t->fn = fn;\n    t->arg = arg;\n    t->dispose_arg = dispose_ar'
            'g;\n    t->result = NULL;\n    t->result_context = NULL;\n    if (context_s'
            'ize != 0) {\n        t->result_context = __btrc_safe_realloc(NULL, contex'
            't_size);\n        memcpy(t->result_context, result_context, context_size)'
            ';\n    }\n    t->dispose_result = dispose_result;\n    t->raise_result = ra'
            'ise_result;\n    t->raise_worker = BTRC_ERROR_RETURN ? __btrc_error_raise'
            " : __btrc_throw;\n    t->has_worker_error = 0;\n    t->worker_error[0] = '"
            "\\0';\n    int err = pthread_create(&t->handle, NULL, __btrc_thread_wrappe"
            'r, t);\n    if (err != 0) { fprintf(stderr, "btrc: pthread_create failed '
            '(%d)\\n", err); free(t->result_context); free(t); exit(1); }\n    return t'
            ';\n}'
        ),
        depends_on=('__btrc_thread_types', '__btrc_safe_realloc', '__btrc_try_state_cleanup', '__btrc_arc_thread_state_cleanup', '__btrc_arc_guard_hook', '__btrc_throw', '__btrc_error_guard', '__btrc_error_raise'),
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
        name='__btrc_thread_dispose_guarded',
        c_source=(
            'typedef struct {\n    __btrc_thread_result_dispose callback;\n    void* re'
            'sult;\n    void* context;\n} __btrc_thread_dispose_call;\nstatic void __btr'
            'c_thread_dispose_thunk(void* raw) {\n    __btrc_thread_dispose_call* call'
            ' =\n        (__btrc_thread_dispose_call*)raw;\n    call->callback(call->re'
            'sult, call->context);\n}\nstatic int __btrc_thread_dispose_guarded(\n      '
            '  __btrc_thread_result_dispose callback,\n        void* result, void* con'
            'text,\n        char* error, size_t error_capacity) {\n    __btrc_thread_di'
            'spose_call call = {callback, result, context};\n    return __btrc_arc_gua'
            'rd_hook(\n        __btrc_thread_dispose_thunk, &call, error, error_capaci'
            'ty);\n}'
        ),
        depends_on=('__btrc_thread_spawn', '__btrc_arc_guard_hook'),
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
            ' worker_error[1024];\n        char dispose_error[1024];\n        dispose_e'
            "rror[0] = '\\0';\n        memcpy(worker_error, t->worker_error, sizeof wor"
            'ker_error);\n        __btrc_raise_fn raise = t->raise_worker;\n        if '
            "(BTRC_ERROR_RETURN) {\n            /* The worker's error is raised in the"
            ' joining thread and the join\n             * returns no result; the state'
            'ment after the call tests the flag.\n             * Disposing the result '
            'is a release and cannot raise. */\n            if (t->dispose_result)\n   '
            '             t->dispose_result(t->result, t->result_context);\n          '
            '  __btrc_thread_destroy_handle(t);\n            __btrc_error_reraise(rais'
            'e, worker_error);\n            return NULL;\n        }\n        if (t->disp'
            'ose_result)\n            (void)__btrc_thread_dispose_guarded(\n           '
            '     t->dispose_result, t->result, t->result_context,\n                di'
            'spose_error, sizeof dispose_error);\n        __btrc_thread_destroy_handle'
            '(t);\n        __btrc_raise_captured(raise, worker_error);\n    }\n    void*'
            ' result = t->result;\n    __btrc_thread_destroy_handle(t);\n    return res'
            'ult;\n}'
        ),
        depends_on=('__btrc_thread_finish', '__btrc_thread_destroy_handle', '__btrc_thread_dispose_guarded', '__btrc_raise_captured', '__btrc_error_reraise'),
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
            " char error[1024];\n    error[0] = '\\0';\n    char dispose_error[1024];\n  "
            "  dispose_error[0] = '\\0';\n    int has_error = t->has_worker_error;\n    "
            '__btrc_raise_fn raise = t->raise_worker;\n    if (has_error)\n        memc'
            'py(error, t->worker_error, sizeof error);\n    if (BTRC_ERROR_RETURN) {\n '
            '       if (t->dispose_result)\n            t->dispose_result(t->result, t'
            '->result_context);\n        __btrc_thread_destroy_handle(t);\n        if ('
            'has_error) __btrc_error_reraise(raise, error);\n        return;\n    }\n   '
            ' int has_dispose_error = t->dispose_result\n        && __btrc_thread_disp'
            'ose_guarded(\n            t->dispose_result, t->result, t->result_context'
            ',\n            dispose_error, sizeof dispose_error);\n    if (!has_error &'
            '& has_dispose_error) {\n        memcpy(error, dispose_error, sizeof error'
            ');\n        raise = t->raise_result;\n        has_error = 1;\n    }\n    __b'
            'trc_thread_destroy_handle(t);\n    if (has_error) __btrc_raise_captured(r'
            'aise, error);\n}'
        ),
        depends_on=('__btrc_thread_finish', '__btrc_thread_destroy_handle', '__btrc_thread_dispose_guarded', '__btrc_raise_captured', '__btrc_error_reraise'),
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
        name='__btrc_mutex_value_callback_guard',
        c_source=(
            'typedef struct {\n    __btrc_mutex_value_callback callback;\n    const voi'
            'd* storage;\n    __btrc_mutex_value_access access;\n    void* context;\n   '
            ' void* owner;\n} __btrc_mutex_value_call;\nstatic void __btrc_mutex_value_'
            'callback_thunk(void* raw) {\n    __btrc_mutex_value_call* call = (__btrc_'
            'mutex_value_call*)raw;\n    call->callback(\n        call->storage, call->'
            'access, call->context, call->owner);\n}\nstatic int __btrc_mutex_value_cal'
            'lback_guard(\n        __btrc_mutex_value_callback callback,\n        const'
            ' void* storage, __btrc_mutex_value_access access,\n        void* context,'
            ' void* owner,\n        char* error, size_t error_capacity) {\n    __btrc_m'
            'utex_value_call call = {\n        callback, storage, access, context, own'
            'er};\n    return __btrc_arc_guard_hook(\n        __btrc_mutex_value_callba'
            'ck_thunk,\n        &call, error, error_capacity);\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_arc_guard_hook'),
        required_headers=(),
        provided_types=(),
        provided_objects=(),
        source_visible=False,
        realtime_effect='unknown',
    ),
    GeneratedRuntimeHelperRow(
        category='threads',
        name='__btrc_mutex_finalize_callback_guard',
        c_source=(
            'typedef struct {\n    __btrc_mutex_finalize_callback callback;\n    void* '
            'context;\n} __btrc_mutex_finalize_call;\nstatic void __btrc_mutex_finalize'
            '_callback_thunk(void* raw) {\n    __btrc_mutex_finalize_call* call =\n    '
            '    (__btrc_mutex_finalize_call*)raw;\n    call->callback(call->context);'
            '\n}\nstatic int __btrc_mutex_finalize_callback_guard(\n        __btrc_mutex'
            '_finalize_callback callback, void* context,\n        char* error, size_t '
            'error_capacity) {\n    __btrc_mutex_finalize_call call = {callback, conte'
            'xt};\n    return __btrc_arc_guard_hook(\n        __btrc_mutex_finalize_cal'
            'lback_thunk,\n        &call, error, error_capacity);\n}'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_arc_guard_hook'),
        required_headers=(),
        provided_types=(),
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
            'logy)\n        (void)__btrc_arc_topology_leave(topology);\n    __btrc_mark'
            '_destroyed(m);\n    free(old);\n    free(m->context);\n    free(m);\n}\nstati'
            'c const __btrc_arc_type __btrc_mutex_arc_descriptor = {\n    __btrc_mutex'
            '_arc_visit,\n    __btrc_mutex_arc_destroy,\n    NULL, NULL, __btrc_throw, '
            'NULL, 0\n};'
        ),
        depends_on=('__btrc_mutex_val_types', '__btrc_arc_topology_begin', '__btrc_arc_topology_leave', '__btrc_mark_destroyed', '__btrc_throw'),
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
            '_ARC_LIVE;\n    if (BTRC_ERROR_RETURN) {\n        /* Under error returns t'
            'he value callbacks are a plain retain, which\n         * does not return '
            'when it fails, and a release, which cannot raise.\n         * No Mutex he'
            'lper raises. */\n        if (m->retain)\n            m->retain(m->value, m'
            '->access, m->context, m);\n        return m;\n    }\n    if (m->retain) {\n '
            "       char error[1024];\n        error[0] = '\\0';\n        if (__btrc_mut"
            'ex_value_callback_guard(\n                m->retain, m->value, m->access,'
            ' m->context,\n                m, error, sizeof error)) {\n            __bt'
            'rc_raise_fn saved_raise = m->raise;\n            (void)pthread_mutex_dest'
            'roy(&m->lock);\n            free(m->context);\n            free(initial);\n'
            '            free(m);\n            __btrc_raise_captured(saved_raise, erro'
            'r);\n        }\n    }\n    return m;\n}'
        ),
        depends_on=('__btrc_mutex_arc_type', '__btrc_mutex_value_callback_guard', '__btrc_raise_captured', '__btrc_safe_realloc'),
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
            'f (BTRC_ERROR_RETURN) {\n        if (m->retain)\n            m->retain(cop'
            'y, m->access, m->context, NULL);\n        err = pthread_mutex_unlock(&m->'
            'lock);\n        if (err != 0) {\n            fprintf(stderr, "btrc: mutex '
            'unlock failed (%d)\\n", err);\n            free(copy);\n            exit(1)'
            ';\n        }\n        if (topology && __btrc_arc_topology_leave(topology) '
            '&& m->finalize)\n            m->finalize(m->context);\n        return copy'
            ";\n    }\n    char first_error[1024];\n    first_error[0] = '\\0';\n    int r"
            'etain_failed = m->retain\n        && __btrc_mutex_value_callback_guard(\n '
            '           m->retain, copy, m->access, m->context,\n            NULL, fir'
            'st_error, sizeof first_error);\n    int has_error = retain_failed;\n    __'
            'btrc_raise_fn saved_raise = m->raise;\n    err = pthread_mutex_unlock(&m-'
            '>lock);\n    if (err != 0) {\n        fprintf(stderr, "btrc: mutex unlock '
            'failed (%d)\\n", err);\n        free(copy);\n        exit(1);\n    }\n    int'
            ' should_flush = topology\n        && __btrc_arc_topology_leave(topology);'
            '\n    if (should_flush && m->finalize) {\n        char finalize_error[1024'
            "];\n        finalize_error[0] = '\\0';\n        int finalize_failed = __btr"
            'c_mutex_finalize_callback_guard(\n            m->finalize, m->context,\n  '
            '          finalize_error, sizeof finalize_error);\n        if (finalize_f'
            'ailed && !has_error) {\n            memcpy(first_error, finalize_error, s'
            'izeof first_error);\n            has_error = 1;\n        }\n    }\n    if (h'
            'as_error) {\n        if (m->release && !retain_failed) {\n            char'
            " rollback_error[1024];\n            rollback_error[0] = '\\0';\n           "
            ' (void)__btrc_mutex_value_callback_guard(\n                m->release, co'
            'py, m->access, m->context,\n                NULL, rollback_error, sizeof '
            'rollback_error);\n        }\n        free(copy);\n        __btrc_raise_capt'
            'ured(saved_raise, first_error);\n    }\n    return copy;\n}'
        ),
        depends_on=('__btrc_mutex_value_callback_guard', '__btrc_mutex_finalize_callback_guard', '__btrc_arc_topology_begin', '__btrc_arc_topology_leave', '__btrc_raise_captured', '__btrc_safe_realloc'),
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
            '       exit(1);\n    }\n    if (BTRC_ERROR_RETURN) {\n        if (m->retain'
            ')\n            m->retain(val, m->access, m->context, m);\n        void* pr'
            'evious = m->value;\n        m->value = val;\n        err = pthread_mutex_u'
            'nlock(&m->lock);\n        if (err != 0) {\n            fprintf(stderr, "bt'
            'rc: mutex unlock failed (%d)\\n", err);\n            exit(1);\n        }\n  '
            '      if (m->release)\n            m->release(previous, m->access, m->con'
            'text, m);\n        if (topology && __btrc_arc_topology_leave(topology) &&'
            ' m->finalize)\n            m->finalize(m->context);\n        free(previous'
            ');\n        return;\n    }\n    char first_error[1024];\n    first_error[0] '
            "= '\\0';\n    int has_error = m->retain\n        && __btrc_mutex_value_call"
            'back_guard(\n            m->retain, val, m->access, m->context, m,\n      '
            '      first_error, sizeof first_error);\n    void* old = NULL;\n    if (!h'
            'as_error) {\n        old = m->value;\n        m->value = val;\n    }\n    er'
            'r = pthread_mutex_unlock(&m->lock);\n    if (err != 0) {\n        fprintf('
            'stderr, "btrc: mutex unlock failed (%d)\\n", err);\n        exit(1);\n    }'
            '\n    if (!has_error && m->release)\n        has_error = __btrc_mutex_valu'
            'e_callback_guard(\n            m->release, old, m->access, m->context, m,'
            '\n            first_error, sizeof first_error);\n    int should_flush = to'
            'pology\n        && __btrc_arc_topology_leave(topology);\n    if (should_fl'
            'ush && m->finalize) {\n        char finalize_error[1024];\n        finaliz'
            "e_error[0] = '\\0';\n        int finalize_failed = __btrc_mutex_finalize_c"
            'allback_guard(\n            m->finalize, m->context,\n            finalize'
            '_error, sizeof finalize_error);\n        if (finalize_failed && !has_erro'
            'r) {\n            memcpy(first_error, finalize_error, sizeof first_error)'
            ';\n            has_error = 1;\n        }\n    }\n    __btrc_raise_fn saved_r'
            'aise = m->raise;\n    free(old ? old : val);\n    if (has_error)\n        _'
            '_btrc_raise_captured(saved_raise, first_error);\n}'
        ),
        depends_on=('__btrc_mutex_value_callback_guard', '__btrc_mutex_finalize_callback_guard', '__btrc_arc_topology_begin', '__btrc_arc_topology_leave', '__btrc_raise_captured'),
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
            '_thread_call*)raw;\n    call->value = call->action(call->context);\n}\n\nsta'
            'tic void __btrc_native_thread_cleanup_thunk(void* unused) {\n    (void)un'
            'used;\n    __btrc_arc_thread_state_cleanup();\n}\n\n/* A call-only entry on '
            "a foreign thread, never inside an active BTRC frame.\n * The callback's m"
            'anaged scopes unwind before its thread-local state is freed.\n * Neither '
            'a callback exception nor a cleanup exception crosses the C boundary. */\n'
            'static int __btrc_native_thread_invoke(\n        int (*action)(void*), vo'
            'id* context, int* result) {\n    if (BTRC_ERROR_RETURN) {\n        /* Refu'
            'ses a nested entry and an entry from a thread btrc owns: this\n         *'
            " call frees the thread's managed state when it finishes. The\n         * "
            "action's message is discarded. */\n        if (!action || !result || __bt"
            'rc_tls.native_entry_depth != 0\n                || __btrc_tls.error_pendi'
            'ng) return 1;\n        *result = 0;\n        __btrc_native_thread_call ent'
            'ry = {action, context, 0};\n        __btrc_tls.native_entry_depth++;\n    '
            '    int entry_failed = __btrc_error_guard(\n            __btrc_native_thr'
            'ead_call_thunk, &entry, NULL, 0);\n        __btrc_arc_thread_state_cleanu'
            'p();\n        __btrc_tls.native_entry_depth--;\n        __btrc_try_state_c'
            'leanup();\n        if (entry_failed) return 1;\n        *result = entry.va'
            'lue;\n        return 0;\n    }\n    if (!action || !result || __btrc_tls.tr'
            'y_top != -1\n            || __btrc_tls.cleanup_top != -1) return 1;\n    *'
            'result = 0;\n    __btrc_native_thread_call call = {action, context, 0};\n '
            '   int failed = __btrc_arc_guard_hook(\n        __btrc_native_thread_call'
            '_thunk, &call, NULL, 0);\n    int cleanup_failed = __btrc_arc_guard_hook('
            '\n        __btrc_native_thread_cleanup_thunk, NULL, NULL, 0);\n    if (cle'
            'anup_failed) __btrc_arc_thread_state_finalize();\n    __btrc_try_state_cl'
            'eanup();\n    if (failed || cleanup_failed) return 1;\n    *result = call.'
            'value;\n    return 0;\n}'
        ),
        depends_on=('__btrc_arc_guard_hook', '__btrc_arc_thread_state_cleanup', '__btrc_try_state_cleanup', '__btrc_error_guard'),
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
            ' */\nstatic void __btrc_program_cycle_boundary(void) {\n    (void)__btrc_f'
            'lush_cycles();\n}'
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
    'longjmp',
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
    'setjmp',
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
    ('setjmp.h', 'BTRC_RT_NEEDS_SETJMP'),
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
    '\n#define BTRC_RT_H\n\n/* Feature-test macros must precede every hosted sys'
    'tem header: even stdint.h\n * may include the platform feature dispatcher'
    '. */\n#ifndef BTRC_FREESTANDING\n#ifndef _DEFAULT_SOURCE\n#define _DEFAULT_'
    'SOURCE\n#endif\n#ifndef _DARWIN_C_SOURCE\n#define _DARWIN_C_SOURCE\n#endif\n#'
    'endif\n\n/* --- Foundational types (needed by even the pure subset) ------'
    '------------ */\n#include <stddef.h>   /* size_t, NULL — freestanding-con'
    'forming per C11 7.19 */\n#include <stdint.h>   /* intN_t        — freesta'
    'nding-conforming per C11 7.20 */\n#include <stdbool.h>  /* bool/true/fals'
    'e — a macro header, no libc symbols    */\n#include <stdatomic.h> /* proc'
    'ess-wide managed-value registries                */\n#include <limits.h> '
    '  /* implementation-width integer bounds used by helpers   */\n#include <'
    'float.h>    /* floating-point bounds; also freestanding-conforming    */'
    '\n\n#ifndef BTRC_FREESTANDING\n/* ========================================='
    '================================ *\n *  HOSTED DEFAULT — map the runtime '
    'onto the C standard library.            *\n * ==========================='
    '============================================== */\n#include <stdio.h>    '
    '/* printf, fprintf, snprintf, stderr            */\n#include <stdlib.h>  '
    ' /* malloc, calloc, realloc, free, abort, exit   */\n#include <string.h> '
    '  /* mem*, str*                                   */\n#include <ctype.h> '
    '   /* isspace, isdigit, isalpha, tolower, toupper  */\n#include <math.h> '
    '    /* sqrt, sin, cos, pow, floor, ceil, round, ... */\n#include <setjmp.'
    'h>   /* setjmp, longjmp  (btrc try/catch)            */\n#ifdef BTRC_RT_N'
    'EEDS_PTHREAD\n#include <pthread.h>  /* Thread<T>, Mutex<T>, spawn        '
    '            */\n#endif\n\n#else\n/* ========================================'
    '================================= *\n *  FREESTANDING TARGET — you provid'
    'e every symbol below.                    *\n *                           '
    '                                                *\n *  This is the core e'
    'xternal surface of the btrc runtime. Optional stdlib    *\n *  modules (f'
    'ilesystem, sockets, native UI, etc.) come through the platform *\n *  hea'
    'der hook below. Anything unreachable can remain unimplemented.        *\n'
    ' * ====================================================================='
    '==== */\n\n/* One target-owned umbrella header may provide POSIX/native ty'
    'pes, constants,\n * macros, and declarations used by the selected stdlib '
    'modules. */\n#ifdef BTRC_RT_PLATFORM_HEADER\n#include BTRC_RT_PLATFORM_HEA'
    'DER\n#endif\n\n/* -- Memory -----------------------------------------------'
    '--------------- *\n *  malloc / calloc / realloc / free\n *  kernel:  kmal'
    'loc(n, GFP_KERNEL) / kcalloc / krealloc / kfree\n *  Note: malloc must pr'
    'ovide max-align storage; calloc must zero it.         */\nvoid *malloc(si'
    'ze_t);\nvoid *calloc(size_t, size_t);\nvoid *realloc(void *, size_t);\nvoid'
    '  free(void *);\n\n/* -- Formatted output --------------------------------'
    '-------------------- *\n *  print/println -> printf; f-strings & number->'
    'string -> snprintf;\n *  uncaught-error & assert messages -> fprintf(stde'
    'rr, ...).\n *  kernel:  printf->printk; fprintf(stderr,...)->pr_err(...);'
    '\n *           snprintf is provided by the kernel as-is.                 '
    '      */\nint printf(const char *, ...);\nint snprintf(char *, size_t, con'
    'st char *, ...);\nint fprintf(void *, const char *, ...);   /* stream arg'
    ' is opaque here */\nextern void *stderr;                       /* unused '
    'if you remap fprintf */\n\n/* -- Memory & string ops (kernel provides all '
    'of these by the same name) - */\nvoid  *memcpy(void *, const void *, size'
    '_t);\nvoid  *memmove(void *, const void *, size_t);\nvoid  *memset(void *,'
    ' int, size_t);\nint    memcmp(const void *, const void *, size_t);\nsize_t'
    ' strlen(const char *);\nint    strcmp(const char *, const char *);\nint   '
    ' strncmp(const char *, const char *, size_t);\nchar  *strcpy(char *, cons'
    't char *);\nchar  *strncpy(char *, const char *, size_t);\nchar  *strstr(c'
    'onst char *, const char *);\nchar  *strchr(const char *, int);\nfloat  str'
    'tof(const char *, char **);\ndouble strtod(const char *, char **);\n\n/* --'
    ' Character classification (kernel: linux/ctype.h) -------------------- *'
    '/\nint isspace(int);\nint isdigit(int);\nint isalpha(int);\nint tolower(int)'
    ';\nint toupper(int);\n\n/* -- Abnormal termination ------------------------'
    '------------------------ *\n *  Uncaught btrc errors call exit()/abort().'
    '\n *  kernel:  route to BUG()/panic() or a controlled module-unload path.'
    '      */\n_Noreturn void abort(void);\n_Noreturn void exit(int);\n\n/* -- Fl'
    'oating-point math (only if the program uses the Math module) ------ *\n *'
    '  kernel: no libm — supply your own or avoid floating point in-kernel.  '
    '   */\ndouble sqrt(double);\ndouble pow(double, double);\ndouble sin(double'
    ');\ndouble cos(double);\ndouble floor(double);\ndouble ceil(double);\ndouble'
    ' round(double);\ndouble fmod(double, double);\ndouble fabs(double);\n\n/* --'
    ' Non-local control flow (only if the program uses try/catch) --------- *'
    '\n *  jmp_buf is target-specific and cannot be guessed portably. Name a s'
    'him\n *  that owns its type plus setjmp/longjmp declarations and implemen'
    'tation.  */\n#ifdef BTRC_RT_NEEDS_SETJMP\n#ifndef BTRC_RT_SETJMP_HEADER\n#e'
    'rror "try/catch freestanding builds require BTRC_RT_SETJMP_HEADER"\n#endi'
    'f\n#include BTRC_RT_SETJMP_HEADER\n#endif\n\n/* -- Threads (Thread<T>/Mutex<'
    'T>) ---------------------------------------- *\n *  Backed by pthreads. A'
    ' freestanding program using threads must name a\n *  compatible shim head'
    'er, for example:\n *    -DBTRC_RT_PTHREAD_HEADER=\'"my_pthread_shim.h"\'\n *'
    '  The shim owns pthread_t/pthread_mutex_t and every pthread_* declaratio'
    'n.  */\n#ifdef BTRC_RT_NEEDS_PTHREAD\n#ifndef BTRC_RT_PTHREAD_HEADER\n#erro'
    'r "threaded freestanding builds require BTRC_RT_PTHREAD_HEADER"\n#endif\n#'
    'include BTRC_RT_PTHREAD_HEADER\n#endif\n\n#ifdef BTRC_FREESTANDING_IMPL\n/* '
    '======================================================== *\n * REFERENCE '
    'RUNTIME — a self-contained core implementation with no libc.   *\n * Defi'
    'ne BTRC_FREESTANDING_IMPL in exactly one translation unit.            *\n'
    ' * Replace BTRC_RT_PUTS/BTRC_RT_TRAP and the bump allocator for real tar'
    'gets. *\n * Floating formatted-output precision is intentionally bounded '
    'to 18 digits. *\n * Try/catch and threads intentionally require target-pr'
    'ovided shims.         *\n * ============================================='
    '============================ */\n#include <stdarg.h>   /* freestanding-co'
    'nforming per C11 7.16 */\n\nvoid *memset(void *dest, int value, size_t cou'
    'nt) {\n    unsigned char *out = dest;\n    while (count-- > 0U) *out++ = ('
    'unsigned char)value;\n    return dest;\n}\n\nvoid *memcpy(void *dest, const '
    'void *source, size_t count) {\n    unsigned char *out = dest;\n    const u'
    'nsigned char *in = source;\n    while (count-- > 0U) *out++ = *in++;\n    '
    'return dest;\n}\n\nvoid *memmove(void *dest, const void *source, size_t cou'
    'nt) {\n    unsigned char *out = dest;\n    const unsigned char *in = sourc'
    'e;\n    uintptr_t out_address = (uintptr_t)dest;\n    uintptr_t in_address'
    ' = (uintptr_t)source;\n    if (out_address <= in_address || out_address -'
    ' in_address >= count) {\n        while (count-- > 0U) *out++ = *in++;\n   '
    ' } else {\n        out += count;\n        in += count;\n        while (coun'
    't-- > 0U) *--out = *--in;\n    }\n    return dest;\n}\n\nint memcmp(const voi'
    'd *left, const void *right, size_t count) {\n    const unsigned char *a ='
    ' left;\n    const unsigned char *b = right;\n    while (count-- > 0U) {\n  '
    '      if (*a != *b) return (int)*a - (int)*b;\n        a++;\n        b++;\n'
    '    }\n    return 0;\n}\n\n#ifndef BTRC_RT_ARENA_BYTES\n#define BTRC_RT_ARENA'
    '_BYTES (1u << 22)\n#endif\n#define BTRC_RT_ALIGNMENT ((size_t)_Alignof(max'
    '_align_t))\n#define BTRC_RT_HEADER_BYTES \\\n    ((sizeof(size_t) + BTRC_RT'
    '_ALIGNMENT - 1U) / BTRC_RT_ALIGNMENT * BTRC_RT_ALIGNMENT)\nstatic union {'
    '\n    max_align_t alignment;\n    unsigned char bytes[BTRC_RT_ARENA_BYTES]'
    ';\n} __btrc_arena;\nstatic size_t __btrc_arena_offset = 0U;\n\nvoid *malloc('
    'size_t size) {\n    if (size > SIZE_MAX - (BTRC_RT_ALIGNMENT - 1U)) retur'
    'n (void *)0;\n    size_t aligned = (size + BTRC_RT_ALIGNMENT - 1U)\n      '
    '  / BTRC_RT_ALIGNMENT * BTRC_RT_ALIGNMENT;\n    if (aligned > SIZE_MAX - '
    'BTRC_RT_HEADER_BYTES) return (void *)0;\n    size_t total = BTRC_RT_HEADE'
    'R_BYTES + aligned;\n    if (total > sizeof __btrc_arena.bytes - __btrc_ar'
    'ena_offset) return (void *)0;\n    unsigned char *block = __btrc_arena.by'
    'tes + __btrc_arena_offset;\n    __btrc_arena_offset += total;\n    memcpy('
    'block, &size, sizeof size);\n    return block + BTRC_RT_HEADER_BYTES;\n}\n\n'
    'void free(void *pointer) { (void)pointer; }\n\nvoid *calloc(size_t count, '
    'size_t size) {\n    if (size != 0U && count > SIZE_MAX / size) return (vo'
    'id *)0;\n    size_t total = count * size;\n    void *result = malloc(total'
    ');\n    if (result) memset(result, 0, total);\n    return result;\n}\n\nvoid '
    '*realloc(void *pointer, size_t size) {\n    if (!pointer) return malloc(s'
    'ize);\n    size_t old_size = 0U;\n    memcpy(&old_size, (unsigned char *)p'
    'ointer - BTRC_RT_HEADER_BYTES, sizeof old_size);\n    void *result = mall'
    'oc(size);\n    if (result) memcpy(result, pointer, old_size < size ? old_'
    'size : size);\n    return result;\n}\n\nsize_t strlen(const char *value) {\n '
    '   const char *end = value;\n    while (*end) end++;\n    return (size_t)('
    'end - value);\n}\n\nint strcmp(const char *left, const char *right) {\n    w'
    'hile (*left && *left == *right) { left++; right++; }\n    return (int)(un'
    'signed char)*left - (int)(unsigned char)*right;\n}\n\nint strncmp(const cha'
    'r *left, const char *right, size_t count) {\n    while (count > 0U && *le'
    'ft && *left == *right) { left++; right++; count--; }\n    return count ? '
    '(int)(unsigned char)*left - (int)(unsigned char)*right : 0;\n}\n\nchar *str'
    'cpy(char *dest, const char *source) {\n    char *result = dest;\n    while'
    " ((*dest++ = *source++) != '\\0') {}\n    return result;\n}\n\nchar *strncpy("
    'char *dest, const char *source, size_t count) {\n    size_t index = 0U;\n '
    "   while (index < count && source[index] != '\\0') {\n        dest[index] "
    '= source[index];\n        index++;\n    }\n    while (index < count) dest[i'
    "ndex++] = '\\0';\n    return dest;\n}\n\nchar *strchr(const char *value, int "
    'needle) {\n    do {\n        if (*value == (char)needle) return (char *)va'
    "lue;\n    } while (*value++ != '\\0');\n    return (char *)0;\n}\n\nchar *strs"
    'tr(const char *haystack, const char *needle) {\n    if (!*needle) return '
    '(char *)haystack;\n    for (; *haystack; haystack++) {\n        const char'
    ' *left = haystack;\n        const char *right = needle;\n        while (*l'
    'eft && *right && *left == *right) { left++; right++; }\n        if (!*rig'
    'ht) return (char *)haystack;\n    }\n    return (char *)0;\n}\n\nint isspace('
    "int value) {\n    return value == ' ' || value == '\\t' || value == '\\n'\n "
    "       || value == '\\r' || value == '\\v' || value == '\\f';\n}\nint isdigit"
    "(int value) { return value >= '0' && value <= '9'; }\nint isalpha(int val"
    "ue) {\n    return (value >= 'a' && value <= 'z') || (value >= 'A' && valu"
    "e <= 'Z');\n}\nint tolower(int value) { return value >= 'A' && value <= 'Z"
    "' ? value + 32 : value; }\nint toupper(int value) { return value >= 'a' &"
    "& value <= 'z' ? value - 32 : value; }\n\nstatic long double __btrc_rt_par"
    'se_real(const char *text, char **end_pointer) {\n    const char *start = '
    'text;\n    while (isspace((unsigned char)*text)) text++;\n    bool negativ'
    "e = false;\n    if (*text == '-' || *text == '+') { negative = *text == '"
    "-'; text++; }\n    long double value = 0.0L;\n    bool any = false;\n    wh"
    'ile (isdigit((unsigned char)*text)) {\n        unsigned int digit = (unsi'
    "gned int)(*text++ - '0');\n        any = true;\n        value = value > (L"
    'DBL_MAX - (long double)digit) / 10.0L\n            ? LDBL_MAX : value * 1'
    "0.0L + (long double)digit;\n    }\n    if (*text == '.') {\n        const c"
    'har *fraction_start = text++;\n        long double scale = 0.1L;\n        '
    'while (isdigit((unsigned char)*text)) {\n            unsigned int digit ='
    " (unsigned int)(*text++ - '0');\n            any = true;\n            if ("
    'value < LDBL_MAX) value += (long double)digit * scale;\n            scale'
    ' /= 10.0L;\n        }\n        if (!any) text = fraction_start;\n    }\n    '
    "if (any && (*text == 'e' || *text == 'E')) {\n        const char *exponen"
    't_start = text++;\n        bool exponent_negative = false;\n        if (*t'
    "ext == '-' || *text == '+') {\n            exponent_negative = *text == '"
    "-';\n            text++;\n        }\n        int exponent = 0;\n        bool"
    ' exponent_any = false;\n        while (isdigit((unsigned char)*text)) {\n '
    '           exponent_any = true;\n            if (exponent <= 999) exponen'
    "t = exponent * 10 + (*text - '0');\n            else exponent = 10000;\n  "
    '          text++;\n        }\n        if (!exponent_any) text = exponent_s'
    'tart;\n        else if (exponent_negative) while (exponent-- > 0 && value'
    ' != 0.0L) value /= 10.0L;\n        else while (exponent-- > 0 && value < '
    'LDBL_MAX) {\n            value = value > LDBL_MAX / 10.0L ? LDBL_MAX : va'
    'lue * 10.0L;\n        }\n    }\n    if (end_pointer) *end_pointer = (char *'
    ')(any ? text : start);\n    if (!any) return 0.0L;\n    return negative ? '
    '-value : value;\n}\n\nfloat strtof(const char *text, char **end_pointer) {\n'
    '    return (float)__btrc_rt_parse_real(text, end_pointer);\n}\ndouble strt'
    'od(const char *text, char **end_pointer) {\n    return (double)__btrc_rt_'
    'parse_real(text, end_pointer);\n}\n\n#ifndef BTRC_RT_PUTS\nvoid __btrc_rt_pu'
    'ts(const char *text, size_t length) { (void)text; (void)length; }\n#defin'
    'e BTRC_RT_PUTS __btrc_rt_puts\n#endif\n#ifndef BTRC_RT_TRAP\n_Noreturn void'
    ' __btrc_rt_trap(void) { for (;;) {} }\n#define BTRC_RT_TRAP __btrc_rt_tra'
    'p\n#endif\n_Noreturn void abort(void) { BTRC_RT_TRAP(); for (;;) {} }\n_Nor'
    'eturn void exit(int code) { (void)code; BTRC_RT_TRAP(); for (;;) {} }\nvo'
    'id *stderr = (void *)0;\n\ntypedef struct {\n    char *out;\n    size_t cap;'
    '\n    size_t pos;\n} __btrc_rt_sink;\n\nstatic void __btrc_rt_put(__btrc_rt_'
    'sink *sink, char value) {\n    if (sink->out && sink->pos + 1U < sink->ca'
    'p) sink->out[sink->pos] = value;\n    sink->pos++;\n}\n\nstatic void __btrc_'
    'rt_pad(__btrc_rt_sink *sink, char value, int count) {\n    while (count--'
    ' > 0) __btrc_rt_put(sink, value);\n}\n\nstatic int __btrc_rt_digits(\n      '
    '  char *reversed, uintmax_t value, unsigned int base, bool upper) {\n    '
    'const char *alphabet = upper\n        ? "0123456789ABCDEFGHIJKLMNOPQRSTUV'
    'WXYZ"\n        : "0123456789abcdefghijklmnopqrstuvwxyz";\n    int length ='
    ' 0;\n    do {\n        reversed[length++] = alphabet[value % base];\n      '
    '  value /= base;\n    } while (value != 0U);\n    return length;\n}\n\nstatic'
    ' void __btrc_rt_emit_integer(\n        __btrc_rt_sink *sink, uintmax_t va'
    'lue, bool negative,\n        unsigned int base, bool upper, bool alternat'
    'e, int width,\n        int precision, bool zero, bool left, bool plus, bo'
    'ol space) {\n    char reversed[sizeof(uintmax_t) * CHAR_BIT + 1U];\n    in'
    't digits = value == 0U && precision == 0\n        ? 0 : __btrc_rt_digits('
    "reversed, value, base, upper);\n    char sign = negative ? '-' : plus ? '"
    '+\' : space ? \' \' : \'\\0\';\n    const char *prefix = "";\n    int prefix_len'
    'gth = sign ? 1 : 0;\n    if (alternate && value != 0U && base == 16U) {\n '
    '       prefix = upper ? "0X" : "0x";\n        prefix_length += 2;\n    } e'
    'lse if (alternate && base == 8U && (digits == 0 || reversed[digits - 1] '
    '!= \'0\')) {\n        prefix = "0";\n        prefix_length += 1;\n    }\n    i'
    'nt leading_zeroes = precision > digits ? precision - digits : 0;\n    int'
    ' padding = width - prefix_length - leading_zeroes - digits;\n    if (!lef'
    "t && (!zero || precision >= 0)) __btrc_rt_pad(sink, ' ', padding);\n    i"
    'f (sign) __btrc_rt_put(sink, sign);\n    while (*prefix) __btrc_rt_put(si'
    'nk, *prefix++);\n    if (!left && zero && precision < 0) __btrc_rt_pad(si'
    "nk, '0', padding);\n    __btrc_rt_pad(sink, '0', leading_zeroes);\n    whi"
    'le (digits-- > 0) __btrc_rt_put(sink, reversed[digits]);\n    if (left) _'
    "_btrc_rt_pad(sink, ' ', padding);\n}\n\n\nstatic int __btrc_rt_normalize(lon"
    'g double *value) {\n    int exponent = 0;\n    if (*value == 0.0L) return '
    '0;\n    while (*value >= 10.0L) { *value /= 10.0L; exponent++; }\n    whil'
    'e (*value < 1.0L) { *value *= 10.0L; exponent--; }\n    return exponent;\n'
    '}\n\nstatic int __btrc_rt_next_digit(long double *value) {\n    int digit ='
    ' (int)*value;\n    if (digit < 0) digit = 0;\n    if (digit > 9) digit = 9'
    ';\n    *value = (*value - (long double)digit) * 10.0L;\n    if (*value < 0'
    '.0L) *value = 0.0L;\n    return digit;\n}\n\nstatic void __btrc_rt_emit_expo'
    'nent(\n        __btrc_rt_sink *sink, int exponent, bool upper) {\n    char'
    " reversed[16];\n    int length;\n    __btrc_rt_put(sink, upper ? 'E' : 'e'"
    ");\n    if (exponent < 0) { __btrc_rt_put(sink, '-'); exponent = -exponen"
    "t; }\n    else __btrc_rt_put(sink, '+');\n    length = __btrc_rt_digits(re"
    'versed, (uintmax_t)exponent, 10U, false);\n    if (length < 2) __btrc_rt_'
    "put(sink, '0');\n    while (length-- > 0) __btrc_rt_put(sink, reversed[le"
    'ngth]);\n}\n\nstatic void __btrc_rt_emit_fixed_body(\n        __btrc_rt_sink'
    ' *sink, long double value, int precision) {\n    long double rounding = 0'
    '.5L;\n    for (int i = 0; i < precision; ++i) rounding /= 10.0L;\n    long'
    ' double rounded = value + rounding;\n    if (rounded != 0.0L && rounded +'
    ' rounded == rounded) rounded = value;\n    value = rounded;\n    int expon'
    'ent = __btrc_rt_normalize(&value);\n    if (rounded == 0.0L || exponent <'
    " 0) {\n        __btrc_rt_put(sink, '0');\n    } else {\n        for (int pl"
    'ace = exponent; place >= 0; --place)\n            __btrc_rt_put(sink, (ch'
    "ar)('0' + __btrc_rt_next_digit(&value)));\n    }\n    if (precision <= 0) "
    "return;\n    __btrc_rt_put(sink, '.');\n    for (int place = -1; place >= "
    '-precision; --place) {\n        int digit = place > exponent || rounded ='
    '= 0.0L\n            ? 0 : __btrc_rt_next_digit(&value);\n        __btrc_rt'
    "_put(sink, (char)('0' + digit));\n    }\n}\n\nstatic int __btrc_rt_significa"
    'nt_digits(\n        long double *value, int count, unsigned char *digits)'
    ' {\n    if (*value == 0.0L) {\n        for (int i = 0; i < count; ++i) dig'
    'its[i] = 0U;\n        return 0;\n    }\n    int exponent = __btrc_rt_normal'
    'ize(value);\n    long double rounding = 0.5L;\n    for (int i = 1; i < cou'
    'nt; ++i) rounding /= 10.0L;\n    *value += rounding;\n    if (*value >= 10'
    '.0L) { *value /= 10.0L; exponent++; }\n    for (int i = 0; i < count; ++i'
    ')\n        digits[i] = (unsigned char)__btrc_rt_next_digit(value);\n    re'
    'turn exponent;\n}\n\nstatic void __btrc_rt_emit_scientific_body(\n        __'
    'btrc_rt_sink *sink, long double value, int precision, bool upper) {\n    '
    'unsigned char digits[20];\n    int count = precision + 1;\n    int exponen'
    't = __btrc_rt_significant_digits(&value, count, digits);\n    __btrc_rt_p'
    "ut(sink, (char)('0' + digits[0]));\n    if (precision > 0) {\n        __bt"
    "rc_rt_put(sink, '.');\n        for (int i = 1; i < count; ++i)\n          "
    "  __btrc_rt_put(sink, (char)('0' + digits[i]));\n    }\n    __btrc_rt_emit"
    '_exponent(sink, exponent, upper);\n}\n\nstatic void __btrc_rt_emit_general_'
    'body(\n        __btrc_rt_sink *sink, long double value, int precision,\n  '
    '      bool upper, bool alternate) {\n    unsigned char digits[18];\n    in'
    't exponent = __btrc_rt_significant_digits(&value, precision, digits);\n  '
    '  int last = precision - 1;\n    if (!alternate) while (last >= 0 && digi'
    "ts[last] == 0) last--;\n    if (last < 0) { __btrc_rt_put(sink, '0'); ret"
    'urn; }\n    if (exponent < -4 || exponent >= precision) {\n        __btrc_'
    "rt_put(sink, (char)('0' + digits[0]));\n        if (last > 0 || alternate"
    ") {\n            __btrc_rt_put(sink, '.');\n            for (int i = 1; i "
    "<= last; ++i)\n                __btrc_rt_put(sink, (char)('0' + digits[i]"
    '));\n        }\n        __btrc_rt_emit_exponent(sink, exponent, upper);\n  '
    '      return;\n    }\n    if (exponent < 0) {\n        __btrc_rt_put(sink, '
    "'0');\n        __btrc_rt_put(sink, '.');\n        for (int place = -1; pla"
    "ce > exponent; --place) __btrc_rt_put(sink, '0');\n        for (int i = 0"
    "; i <= last; ++i)\n            __btrc_rt_put(sink, (char)('0' + digits[i]"
    '));\n        return;\n    }\n    for (int place = 0; place <= exponent; ++p'
    'lace) {\n        int digit = place < precision ? digits[place] : 0;\n     '
    "   __btrc_rt_put(sink, (char)('0' + digit));\n    }\n    if (last > expone"
    "nt || alternate) {\n        __btrc_rt_put(sink, '.');\n        for (int i "
    "= exponent + 1; i <= last; ++i)\n            __btrc_rt_put(sink, (char)('"
    "0' + digits[i]));\n    }\n}\n\nstatic void __btrc_rt_emit_real_body(\n       "
    ' __btrc_rt_sink *sink, long double value, char spec,\n        int precisi'
    "on, bool alternate) {\n    bool upper = spec == 'F' || spec == 'E' || spe"
    "c == 'G';\n    char lower = upper ? (char)(spec + ('a' - 'A')) : spec;\n  "
    '  if (value != value) {\n        const char *word = upper ? "NAN" : "nan"'
    ';\n        while (*word) __btrc_rt_put(sink, *word++);\n    } else if (val'
    'ue != 0.0L && value + value == value) {\n        const char *word = upper'
    ' ? "INF" : "inf";\n        while (*word) __btrc_rt_put(sink, *word++);\n  '
    "  } else if (lower == 'f') {\n        __btrc_rt_emit_fixed_body(sink, val"
    "ue, precision);\n    } else if (lower == 'e') {\n        __btrc_rt_emit_sc"
    'ientific_body(sink, value, precision, upper);\n    } else {\n        __btr'
    'c_rt_emit_general_body(sink, value, precision, upper, alternate);\n    }\n'
    '}\n\nstatic void __btrc_rt_emit_real(\n        __btrc_rt_sink *sink, long d'
    'ouble value, char spec, int width,\n        int precision, bool zero, boo'
    'l left, bool plus, bool space,\n        bool alternate) {\n    bool negati'
    've = value < 0.0L;\n    if (negative) value = -value;\n    char sign = neg'
    "ative ? '-' : plus ? '+' : space ? ' ' : '\\0';\n    __btrc_rt_sink count "
    '= {0};\n    __btrc_rt_emit_real_body(&count, value, spec, precision, alte'
    'rnate);\n    int padding = width - (int)count.pos - (sign ? 1 : 0);\n    i'
    "f (!left && !zero) __btrc_rt_pad(sink, ' ', padding);\n    if (sign) __bt"
    "rc_rt_put(sink, sign);\n    if (!left && zero) __btrc_rt_pad(sink, '0', p"
    'adding);\n    __btrc_rt_emit_real_body(sink, value, spec, precision, alte'
    "rnate);\n    if (left) __btrc_rt_pad(sink, ' ', padding);\n}\n\nstatic size_"
    't __btrc_fmt(char *out, size_t cap, const char *fmt, va_list ap) {\n    _'
    '_btrc_rt_sink sink = {out, cap, 0U};\n    while (*fmt) {\n        if (*fmt'
    " != '%') { __btrc_rt_put(&sink, *fmt++); continue; }\n        fmt++;\n    "
    '    bool left = false, plus = false, space = false, alternate = false, z'
    'ero = false;\n        bool flags = true;\n        while (flags) {\n        '
    "    switch (*fmt) {\n            case '-': left = true; fmt++; break;\n   "
    "         case '+': plus = true; fmt++; break;\n            case ' ': spac"
    "e = true; fmt++; break;\n            case '#': alternate = true; fmt++; b"
    "reak;\n            case '0': zero = true; fmt++; break;\n            defau"
    'lt: flags = false; break;\n            }\n        }\n        int width = 0;'
    "\n        if (*fmt == '*') {\n            width = va_arg(ap, int);\n       "
    '     fmt++;\n            if (width < 0) {\n                left = true;\n  '
    '              width = width == INT_MIN ? INT_MAX : -width;\n            }'
    "\n        }\n        else while (*fmt >= '0' && *fmt <= '9') {\n           "
    " if (width <= (INT_MAX - 9) / 10) width = width * 10 + (*fmt - '0');\n   "
    '         fmt++;\n        }\n        int precision = -1;\n        if (*fmt ='
    "= '.') {\n            fmt++; precision = 0;\n            if (*fmt == '*') "
    '{ precision = va_arg(ap, int); fmt++; }\n            else while (*fmt >= '
    "'0' && *fmt <= '9') {\n                if (precision <= (INT_MAX - 9) / 1"
    "0) precision = precision * 10 + (*fmt - '0');\n                fmt++;\n   "
    '         }\n            if (precision < 0) precision = -1;\n        }\n    '
    "    int length = 0;\n        if (*fmt == 'h') { fmt++; length = *fmt == '"
    "h' ? (fmt++, -2) : -1; }\n        else if (*fmt == 'l') { fmt++; length ="
    " *fmt == 'l' ? (fmt++, 2) : 1; }\n        else if (*fmt == 'j') { fmt++; "
    "length = 3; }\n        else if (*fmt == 'z') { fmt++; length = 4; }\n     "
    "   else if (*fmt == 't') { fmt++; length = 5; }\n        else if (*fmt =="
    " 'L') { fmt++; length = 6; }\n        char spec = *fmt;\n        if (!spec"
    ") break;\n        fmt++;\n        if (spec == 'd' || spec == 'i') {\n      "
    '      intmax_t signed_value = length == 1 ? (intmax_t)va_arg(ap, long)\n '
    '               : length == 2 ? (intmax_t)va_arg(ap, long long)\n         '
    '       : length == 3 ? va_arg(ap, intmax_t)\n                : length == '
    '4 || length == 5 ? (intmax_t)va_arg(ap, ptrdiff_t)\n                : (in'
    'tmax_t)va_arg(ap, int);\n            bool negative = signed_value < 0;\n  '
    '          uintmax_t magnitude = negative\n                ? (uintmax_t)(-'
    '(signed_value + 1)) + 1U : (uintmax_t)signed_value;\n            __btrc_r'
    't_emit_integer(&sink, magnitude, negative, 10U, false,\n                f'
    'alse, width, precision, zero, left, plus, space);\n        } else if (spe'
    "c == 'u' || spec == 'o' || spec == 'x' || spec == 'X') {\n            uin"
    'tmax_t value = length == 1 ? (uintmax_t)va_arg(ap, unsigned long)\n      '
    '          : length == 2 ? (uintmax_t)va_arg(ap, unsigned long long)\n    '
    '            : length == 3 ? va_arg(ap, uintmax_t)\n                : leng'
    'th == 4 ? (uintmax_t)va_arg(ap, size_t)\n                : length == 5 ? '
    '(uintmax_t)va_arg(ap, uintptr_t)\n                : (uintmax_t)va_arg(ap,'
    " unsigned int);\n            unsigned int base = spec == 'o' ? 8U : (spec"
    " == 'x' || spec == 'X' ? 16U : 10U);\n            __btrc_rt_emit_integer("
    "&sink, value, false, base, spec == 'X',\n                alternate, width"
    ", precision, zero, left, false, false);\n        } else if (spec == 'f' |"
    "| spec == 'F' || spec == 'e' || spec == 'E'\n                || spec == '"
    "g' || spec == 'G') {\n            long double value = length == 6 ? va_ar"
    'g(ap, long double)\n                                            : (long d'
    'ouble)va_arg(ap, double);\n            int real_precision = precision < 0'
    " ? 6 : precision;\n            if ((spec == 'g' || spec == 'G') && real_p"
    'recision == 0) real_precision = 1;\n            if (real_precision > 18) '
    'real_precision = 18;\n            __btrc_rt_emit_real(&sink, value, spec,'
    ' width, real_precision,\n                zero, left, plus, space, alterna'
    "te);\n        } else if (spec == 'c') {\n            int padding = width -"
    " 1;\n            if (!left) __btrc_rt_pad(&sink, ' ', padding);\n         "
    '   __btrc_rt_put(&sink, (char)va_arg(ap, int));\n            if (left) __'
    "btrc_rt_pad(&sink, ' ', padding);\n        } else if (spec == 's') {\n    "
    '        const char *value = va_arg(ap, const char *);\n            if (!v'
    'alue) value = "(null)";\n            size_t length_value = strlen(value);'
    '\n            if (precision >= 0 && length_value > (size_t)precision) len'
    'gth_value = (size_t)precision;\n            int padding = length_value < '
    '(size_t)width ? width - (int)length_value : 0;\n            if (!left) __'
    "btrc_rt_pad(&sink, ' ', padding);\n            for (size_t i = 0; i < len"
    'gth_value; ++i) __btrc_rt_put(&sink, value[i]);\n            if (left) __'
    "btrc_rt_pad(&sink, ' ', padding);\n        } else if (spec == 'p') {\n    "
    '        uintptr_t value = (uintptr_t)va_arg(ap, void *);\n            __b'
    'trc_rt_emit_integer(&sink, (uintmax_t)value, false, 16U, false,\n        '
    '        true, width, precision, zero, left, false, false);\n        } els'
    "e if (spec == '%') {\n            __btrc_rt_put(&sink, '%');\n        } el"
    "se {\n            __btrc_rt_put(&sink, '%');\n            __btrc_rt_put(&s"
    'ink, spec);\n        }\n    }\n    if (out && cap) out[sink.pos < cap ? sin'
    "k.pos : cap - 1U] = '\\0';\n    return sink.pos;\n}\n\nint snprintf(char *out"
    ', size_t cap, const char *format, ...) {\n    va_list args;\n    va_start('
    'args, format);\n    size_t length = __btrc_fmt(out, cap, format, args);\n '
    '   va_end(args);\n    return length > (size_t)INT_MAX ? -1 : (int)length;'
    '\n}\nstatic int __btrc_rt_vprint(const char *format, va_list args) {\n    v'
    'a_list count_args;\n    va_copy(count_args, args);\n    size_t length = __'
    'btrc_fmt((char *)0, 0U, format, count_args);\n    va_end(count_args);\n   '
    ' if (length > (size_t)INT_MAX || length == SIZE_MAX) return -1;\n    char'
    ' *buffer = malloc(length + 1U);\n    if (!buffer) return -1;\n    (void)__'
    'btrc_fmt(buffer, length + 1U, format, args);\n    BTRC_RT_PUTS(buffer, le'
    'ngth);\n    free(buffer);\n    return (int)length;\n}\nint printf(const char'
    ' *format, ...) {\n    va_list args;\n    va_start(args, format);\n    int r'
    'esult = __btrc_rt_vprint(format, args);\n    va_end(args);\n    return res'
    'ult;\n}\nint fprintf(void *stream, const char *format, ...) {\n    (void)st'
    'ream;\n    va_list args;\n    va_start(args, format);\n    int result = __b'
    'trc_rt_vprint(format, args);\n    va_end(args);\n    return result;\n}\n\n#en'
    'dif /* BTRC_FREESTANDING_IMPL */\n\n#endif /* BTRC_FREESTANDING */\n\n#endif'
    ' /* BTRC_RT_H */\n'
)
