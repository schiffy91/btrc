/* Tier 1 CBMC bounded model checking harness for src/runtime/core/errors.c.
 *
 * Proves:
 *  1. __btrc_copy_error_message never reads/writes out of bounds and always
 *     NUL-terminates non-empty destinations (including overlapping buffers and NULL).
 *  2. __btrc_error_raise enforces first-error-wins and handles NULL safely.
 *  3. __btrc_error_guard preserves ambient pending errors, restores foreign_wait,
 *     captures callback errors without overrunning caller buffers, and leaves
 *     TLS state exact on both normal and throwing callback exits. */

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

#ifdef __CPROVER__
extern int nondet_int(void);
extern size_t nondet_size_t(void);
extern char nondet_char(void);
#else
static int nondet_int(void) { return 1; }
static size_t nondet_size_t(void) { return 8; }
static char nondet_char(void) { return 'x'; }
#define __CPROVER_assume(cond) do { if (!(cond)) return; } while (0)
#endif

typedef struct {
    int should_throw;
    int saw_clean_pending;
    int saw_foreign_wait;
    char msg[16];
} GuardContext;

static void guard_callback(void* raw) {
    GuardContext* ctx = (GuardContext*)raw;
    ctx->saw_clean_pending = (__btrc_tls.error_pending == 0);
    ctx->saw_foreign_wait = __btrc_tls.foreign_wait;
    if (ctx->should_throw) {
        __btrc_error_raise(ctx->msg);
        /* Second raise inside callback must not overwrite the first error. */
        __btrc_error_raise("second-error-must-lose");
    }
}

static void verify_copy_error_message(void) {
    char dest[16];
    char src[20];
    for (size_t i = 0; i < sizeof(src) - 1; i++) {
        src[i] = nondet_char();
    }
    src[sizeof(src) - 1] = '\0';

    size_t cap = nondet_size_t();
    __CPROVER_assume(cap <= sizeof(dest));

    int null_dest = nondet_int() & 1;
    int null_src = nondet_int() & 1;

    __btrc_copy_error_message(null_dest ? NULL : dest, cap, null_src ? NULL : src);

    if (!null_dest && cap > 0) {
        if (null_src) {
            assert(dest[0] == '\0');
        } else {
            size_t expected_len = 0;
            while (expected_len < cap - 1 && src[expected_len] != '\0') {
                expected_len++;
            }
            assert(dest[expected_len] == '\0');
            for (size_t i = 0; i < expected_len; i++) {
                assert(dest[i] == src[i]);
            }
        }
    }

    /* Overlapping self-copy must also stay bounded and NUL-terminated. */
    char overlap[12] = "hello-world";
    __btrc_copy_error_message(overlap, 6, overlap + 2);
    assert(overlap[5] == '\0');
    assert(overlap[0] == 'l' && overlap[1] == 'l' && overlap[2] == 'o');
}

static void verify_first_error_wins(void) {
    memset(&__btrc_tls, 0, sizeof(__btrc_tls));

    int use_null_first = nondet_int() & 1;
    if (use_null_first) {
        __btrc_error_raise(NULL);
        assert(__btrc_tls.error_pending == 1);
        assert(strcmp(__btrc_tls.error_msg, "Unknown exception") == 0);
    } else {
        __btrc_error_raise("first");
        assert(__btrc_tls.error_pending == 1);
        assert(strcmp(__btrc_tls.error_msg, "first") == 0);
    }

    __btrc_error_raise("second");
    assert(__btrc_tls.error_pending == 1);
    if (use_null_first) {
        assert(strcmp(__btrc_tls.error_msg, "Unknown exception") == 0);
    } else {
        assert(strcmp(__btrc_tls.error_msg, "first") == 0);
    }

    __btrc_error_caught();
    assert(__btrc_tls.error_pending == 0);
}

static void verify_error_guard(void) {
    memset(&__btrc_tls, 0, sizeof(__btrc_tls));

    int has_ambient = nondet_int() & 1;
    int initial_wait = nondet_int();
    __CPROVER_assume(initial_wait >= 0 && initial_wait <= 4);
    __btrc_tls.foreign_wait = initial_wait;

    if (has_ambient) {
        __btrc_error_raise("ambient-err");
    }

    GuardContext ctx;
    ctx.should_throw = nondet_int() & 1;
    ctx.saw_clean_pending = 0;
    ctx.saw_foreign_wait = -1;
    memcpy(ctx.msg, "cb-fail", 8);

    char out_err[12];
    size_t out_cap = nondet_size_t();
    __CPROVER_assume(out_cap <= sizeof(out_err));

    int failed = __btrc_error_guard(guard_callback, &ctx, out_err, out_cap);

    assert(ctx.saw_clean_pending == 1);
    assert(ctx.saw_foreign_wait == initial_wait + 1);
    assert(__btrc_tls.foreign_wait == initial_wait);
    assert(failed == ctx.should_throw);

    if (out_cap > 0) {
        if (ctx.should_throw) {
            size_t expected = 7 < (out_cap - 1) ? 7 : (out_cap - 1);
            assert(out_err[expected] == '\0');
            for (size_t i = 0; i < expected; i++) {
                assert(out_err[i] == ctx.msg[i]);
            }
        } else {
            assert(out_err[0] == '\0');
        }
    }

    if (has_ambient) {
        assert(__btrc_tls.error_pending == 1);
        assert(strcmp(__btrc_tls.error_msg, "ambient-err") == 0);
    } else {
        assert(__btrc_tls.error_pending == 0);
    }
}

int main(void) {
    verify_copy_error_message();
    verify_first_error_wins();
    verify_error_guard();
    return 0;
}
