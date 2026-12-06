/* Tier 2 CBMC + standalone C11 exhaustive proof harness for src/runtime/core/errors.c.
 *
 * Verifies:
 *  1. __btrc_copy_error_message bounds safety (canary-guarded buffer), exact truncation,
 *     guaranteed NUL termination, NULL handling, and overlapping left/right shifts.
 *  2. First-error-wins semantics across NULL, short, and over-long (> error_msg cap) throws.
 *  3. Nested __btrc_error_guard TLS state restoration (error_pending, error_msg, foreign_wait)
 *     across all combinations of ambient errors, throwing/clean nested callbacks, and capacities. */

#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void (*__btrc_hook_fn)(void*);
typedef void (*__btrc_raise_fn)(const char*);

static int __btrc_flush_cycles(void) { return 0; }

#include "../../../src/runtime/core/errors.c"

#if defined(CBMC) || defined(__CPROVER__)
extern int nondet_int(void);
extern size_t nondet_size_t(void);
extern char nondet_char(void);
#define BTRC_PROOF_CBMC 1
#else
#define BTRC_PROOF_CBMC 0
#endif

typedef struct {
    int should_throw;
    int nested_throw;
    int run_nested;
    int saw_clean_pending;
    int saw_foreign_wait;
    int nested_failed;
    char nested_err[16];
    const char* msg;
} NestedGuardCtx;

static void inner_guard_cb(void* raw) {
    NestedGuardCtx* ctx = (NestedGuardCtx*)raw;
    assert(__btrc_tls.error_pending == 0);
    if (ctx->nested_throw) {
        __btrc_error_raise("inner-first");
        __btrc_error_raise("inner-second-must-lose");
    }
}

static void outer_guard_cb(void* raw) {
    NestedGuardCtx* ctx = (NestedGuardCtx*)raw;
    ctx->saw_clean_pending = (__btrc_tls.error_pending == 0);
    ctx->saw_foreign_wait = __btrc_tls.foreign_wait;
    if (ctx->should_throw) {
        __btrc_error_raise(ctx->msg);
        __btrc_error_raise("outer-second-must-lose");
    }
    if (ctx->run_nested) {
        int wait_before = __btrc_tls.foreign_wait;
        ctx->nested_failed = __btrc_error_guard(
            inner_guard_cb, ctx, ctx->nested_err, sizeof(ctx->nested_err));
        assert(__btrc_tls.foreign_wait == wait_before);
    }
}

static void verify_copy_bounds_case(const char* src, size_t cap, int null_dest, int null_src) {
    unsigned char guarded[32];
    memset(guarded, 0xA5, sizeof(guarded));
    char* dest = (char*)(guarded + 4);
    assert(cap <= 24);

    __btrc_copy_error_message(null_dest ? NULL : dest, cap, null_src ? NULL : src);

    /* Guard canaries before dest and after dest[0..cap-1] must remain untouched. */
    for (size_t i = 0; i < 4; i++) {
        assert(guarded[i] == 0xA5);
    }
    size_t tail_start = 4 + (null_dest ? 0 : cap);
    for (size_t i = tail_start; i < sizeof(guarded); i++) {
        assert(guarded[i] == 0xA5);
    }

    if (!null_dest && cap > 0) {
        if (null_src) {
            assert(dest[0] == '\0');
        } else {
            size_t expected = 0;
            while (expected < cap - 1 && src[expected] != '\0') {
                expected++;
            }
            assert(dest[expected] == '\0');
            for (size_t i = 0; i < expected; i++) {
                assert(dest[i] == src[i]);
            }
        }
    }
}

static void verify_overlapping_copies(void) {
    char left[16] = "0123456789abcde";
    __btrc_copy_error_message(left, 8, left + 3);
    assert(strcmp(left, "3456789") == 0);

    char right[16] = "0123456789abcde";
    __btrc_copy_error_message(right + 2, 6, right);
    assert(strcmp(right + 2, "01234") == 0);
}

static void verify_first_error_wins_and_truncation(void) {
    memset(&__btrc_tls, 0, sizeof(__btrc_tls));

    /* NULL first error resolves to "Unknown exception" and blocks later raises. */
    __btrc_error_raise(NULL);
    assert(__btrc_tls.error_pending == 1);
    assert(strcmp(__btrc_tls.error_msg, "Unknown exception") == 0);
    __btrc_error_raise("must-not-overwrite");
    assert(strcmp(__btrc_tls.error_msg, "Unknown exception") == 0);
    __btrc_error_caught();
    assert(__btrc_tls.error_pending == 0);

    /* Overlong error message (> sizeof(__btrc_tls.error_msg)) truncates cleanly with NUL. */
    char huge[sizeof(__btrc_tls.error_msg) + 64];
    memset(huge, 'E', sizeof(huge) - 1);
    huge[sizeof(huge) - 1] = '\0';
    __btrc_error_raise(huge);
    assert(__btrc_tls.error_pending == 1);
    assert(__btrc_tls.error_msg[sizeof(__btrc_tls.error_msg) - 1] == '\0');
    assert(strlen(__btrc_tls.error_msg) == sizeof(__btrc_tls.error_msg) - 1);
    __btrc_error_raise("second-after-huge");
    assert(__btrc_tls.error_msg[0] == 'E');
    __btrc_error_caught();
    assert(__btrc_tls.error_pending == 0);
}

static void verify_nested_guard_case(
        int has_ambient, int initial_wait, int outer_throw, int inner_throw, size_t out_cap) {
    memset(&__btrc_tls, 0, sizeof(__btrc_tls));
    __btrc_tls.foreign_wait = initial_wait;
    if (has_ambient) {
        __btrc_error_raise("ambient-error");
    }

    NestedGuardCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.should_throw = outer_throw;
    ctx.nested_throw = inner_throw;
    ctx.run_nested = 1;
    ctx.msg = "outer-fail";

    unsigned char guarded[24];
    memset(guarded, 0x5A, sizeof(guarded));
    char* out_err = (char*)(guarded + 4);
    assert(out_cap <= 16);

    int failed = __btrc_error_guard(outer_guard_cb, &ctx, out_err, out_cap);

    assert(ctx.saw_clean_pending == 1);
    assert(ctx.saw_foreign_wait == initial_wait + 1);
    assert(__btrc_tls.foreign_wait == initial_wait);
    assert(ctx.nested_failed == inner_throw);
    assert(failed == outer_throw);

    /* Guard canaries around out_err must remain intact. */
    for (size_t i = 0; i < 4; i++) {
        assert(guarded[i] == 0x5A);
    }
    for (size_t i = 4 + out_cap; i < sizeof(guarded); i++) {
        assert(guarded[i] == 0x5A);
    }

    if (inner_throw) {
        assert(strcmp(ctx.nested_err, "inner-first") == 0);
    } else {
        assert(ctx.nested_err[0] == '\0');
    }

    if (out_cap > 0) {
        if (outer_throw) {
            size_t want = strlen(ctx.msg);
            if (want > out_cap - 1) want = out_cap - 1;
            assert(out_err[want] == '\0');
            assert(memcmp(out_err, ctx.msg, want) == 0);
        } else {
            assert(out_err[0] == '\0');
        }
    }

    if (has_ambient) {
        assert(__btrc_tls.error_pending == 1);
        assert(strcmp(__btrc_tls.error_msg, "ambient-error") == 0);
    } else {
        assert(__btrc_tls.error_pending == 0);
    }
}

int main(void) {
#if BTRC_PROOF_CBMC
    char src[12];
    for (size_t i = 0; i < sizeof(src) - 1; i++) {
        src[i] = nondet_char();
    }
    src[sizeof(src) - 1] = '\0';
    size_t cap = nondet_size_t();
    __CPROVER_assume(cap <= 12);
    verify_copy_bounds_case(src, cap, nondet_int() & 1, nondet_int() & 1);
    verify_overlapping_copies();
    verify_first_error_wins_and_truncation();
    size_t out_cap = nondet_size_t();
    __CPROVER_assume(out_cap <= 16);
    int wait = nondet_int();
    __CPROVER_assume(wait >= 0 && wait <= 4);
    verify_nested_guard_case(nondet_int() & 1, wait, nondet_int() & 1, nondet_int() & 1, out_cap);
#else
    char src[25];
    for (size_t len = 0; len <= 24; len++) {
        for (size_t i = 0; i < len; i++) {
            src[i] = (char)('a' + (i % 26));
        }
        src[len] = '\0';
        for (size_t cap = 0; cap <= 24; cap++) {
            verify_copy_bounds_case(src, cap, 0, 0);
            verify_copy_bounds_case(src, cap, 1, 0);
            verify_copy_bounds_case(src, cap, 0, 1);
            verify_copy_bounds_case(src, cap, 1, 1);
        }
    }
    verify_overlapping_copies();
    verify_first_error_wins_and_truncation();
    const size_t caps[] = {0, 1, 2, 5, 10, 11, 16};
    for (int ambient = 0; ambient <= 1; ambient++) {
        for (int wait = 0; wait <= 3; wait++) {
            for (int outer = 0; outer <= 1; outer++) {
                for (int inner = 0; inner <= 1; inner++) {
                    for (size_t ci = 0; ci < sizeof(caps) / sizeof(caps[0]); ci++) {
                        verify_nested_guard_case(ambient, wait, outer, inner, caps[ci]);
                    }
                }
            }
        }
    }
#endif
    return 0;
}
