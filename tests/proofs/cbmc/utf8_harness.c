/* Tier 1 CBMC bounded model checking harness for src/runtime/windows-win32/windows_utf.h.
 *
 * Exhaustively proves soundness and completeness of btrc_windows_utf8_next over
 * every possible 0..4 byte UTF-8 sequence (all 2^32 byte patterns):
 *  1. Zero out-of-bounds reads for any available length 0..4.
 *  2. Every accepted sequence produces a valid non-surrogate Unicode scalar
 *     <= U+10FFFF with minimal (non-overlong) byte length whose canonical UTF-8
 *     re-encoding equals the input bytes bit-for-bit.
 *  3. Every valid Unicode scalar value (0..0x10FFFF, excluding U+D800..U+DFFF)
 *     encoded canonically is accepted and decodes back to itself. */

#include <assert.h>
#include <stddef.h>
#include <stdint.h>

#include "../../../src/runtime/windows-win32/windows_utf.h"

#ifdef __CPROVER__
extern unsigned char nondet_uchar(void);
extern size_t nondet_size_t(void);
extern uint32_t nondet_uint32_t(void);
#else
static unsigned char nondet_uchar(void) { return 'A'; }
static size_t nondet_size_t(void) { return 1; }
static uint32_t nondet_uint32_t(void) { return 0x1F600u; }
#define __CPROVER_assume(cond) do { if (!(cond)) return; } while (0)
#endif

static void verify_soundness_all_inputs(void) {
    unsigned char buf[4];
    buf[0] = nondet_uchar();
    buf[1] = nondet_uchar();
    buf[2] = nondet_uchar();
    buf[3] = nondet_uchar();

    size_t avail = nondet_size_t();
    __CPROVER_assume(avail <= 4);

    uint32_t cp = 0xDEADBEEFu;
    size_t consumed = btrc_windows_utf8_next(buf, avail, &cp);

    if (avail == 0) {
        assert(consumed == 0);
        return;
    }

    if (consumed > 0) {
        assert(consumed >= 1 && consumed <= avail && consumed <= 4);
        assert(cp <= 0x10FFFFu);
        assert(!(cp >= 0xD800u && cp <= 0xDFFFu));

        if (consumed == 1) {
            assert(cp <= 0x7Fu);
            assert(buf[0] == (unsigned char)cp);
        } else if (consumed == 2) {
            assert(cp >= 0x80u && cp <= 0x7FFu);
            assert(buf[0] == (unsigned char)(0xC0u | (cp >> 6)));
            assert(buf[1] == (unsigned char)(0x80u | (cp & 0x3Fu)));
        } else if (consumed == 3) {
            assert(cp >= 0x800u && cp <= 0xFFFFu);
            assert(buf[0] == (unsigned char)(0xE0u | (cp >> 12)));
            assert(buf[1] == (unsigned char)(0x80u | ((cp >> 6) & 0x3Fu)));
            assert(buf[2] == (unsigned char)(0x80u | (cp & 0x3Fu)));
        } else {
            assert(cp >= 0x10000u && cp <= 0x10FFFFu);
            assert(buf[0] == (unsigned char)(0xF0u | (cp >> 18)));
            assert(buf[1] == (unsigned char)(0x80u | ((cp >> 12) & 0x3Fu)));
            assert(buf[2] == (unsigned char)(0x80u | ((cp >> 6) & 0x3Fu)));
            assert(buf[3] == (unsigned char)(0x80u | (cp & 0x3Fu)));
        }
    }
}

static void verify_completeness_valid_scalars(void) {
    uint32_t cp = nondet_uint32_t();
    __CPROVER_assume(cp <= 0x10FFFFu);
    __CPROVER_assume(!(cp >= 0xD800u && cp <= 0xDFFFu));

    unsigned char encoded[4] = {0, 0, 0, 0};
    size_t expected_len = 0;
    if (cp <= 0x7Fu) {
        encoded[0] = (unsigned char)cp;
        expected_len = 1;
    } else if (cp <= 0x7FFu) {
        encoded[0] = (unsigned char)(0xC0u | (cp >> 6));
        encoded[1] = (unsigned char)(0x80u | (cp & 0x3Fu));
        expected_len = 2;
    } else if (cp <= 0xFFFFu) {
        encoded[0] = (unsigned char)(0xE0u | (cp >> 12));
        encoded[1] = (unsigned char)(0x80u | ((cp >> 6) & 0x3Fu));
        encoded[2] = (unsigned char)(0x80u | (cp & 0x3Fu));
        expected_len = 3;
    } else {
        encoded[0] = (unsigned char)(0xF0u | (cp >> 18));
        encoded[1] = (unsigned char)(0x80u | ((cp >> 12) & 0x3Fu));
        encoded[2] = (unsigned char)(0x80u | ((cp >> 6) & 0x3Fu));
        encoded[3] = (unsigned char)(0x80u | (cp & 0x3Fu));
        expected_len = 4;
    }

    uint32_t decoded = 0;
    size_t got = btrc_windows_utf8_next(encoded, expected_len, &decoded);
    assert(got == expected_len);
    assert(decoded == cp);

    /* Truncated multi-byte sequence must always be rejected. */
    if (expected_len > 1) {
        uint32_t trunc = 0;
        assert(btrc_windows_utf8_next(encoded, expected_len - 1, &trunc) == 0);
    }
}

int main(void) {
    verify_soundness_all_inputs();
    verify_completeness_valid_scalars();
    return 0;
}
