/* Java strings are UTF-16. JNI's NewStringUTF and GetStringUTFChars use
 * modified UTF-8, which spells a character outside the Basic Multilingual
 * Plane as two three-byte surrogates and U+0000 as two bytes, so the shim's
 * standard UTF-8 crosses through UTF-16 instead: NewString and
 * GetStringChars. Ill-formed input on either side becomes U+FFFD, one per
 * maximal ill-formed subpart of UTF-8 (Unicode chapter 3) and one per
 * unpaired surrogate. A U+0000 read from Java ends the C string there.
 * Plain C11 with no JNI types, so a host test can check it. */
#ifndef BTRC_ANDROID_JAVA_TEXT_H
#define BTRC_ANDROID_JAVA_TEXT_H

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* The scalar at text[*at], advancing *at past it, or U+FFFD past a
 * maximal ill-formed subpart. */
static inline uint32_t btrcJavaDecodeUtf8(const unsigned char *text, size_t length, size_t *at) {
    unsigned lead = text[*at];
    *at += 1;
    if (lead < 0x80) { return lead; }
    int extra;
    uint32_t value;
    unsigned low = 0x80, high = 0xBF;
    if (lead >= 0xC2 && lead <= 0xDF) { extra = 1; value = lead & 0x1F; }
    else if (lead >= 0xE0 && lead <= 0xEF) {
        extra = 2;
        value = lead & 0x0F;
        if (lead == 0xE0) { low = 0xA0; }
        if (lead == 0xED) { high = 0x9F; }
    } else if (lead >= 0xF0 && lead <= 0xF4) {
        extra = 3;
        value = lead & 0x07;
        if (lead == 0xF0) { low = 0x90; }
        if (lead == 0xF4) { high = 0x8F; }
    } else { return 0xFFFD; }
    for (int i = 0; i < extra; i++) {
        if (*at >= length || text[*at] < low || text[*at] > high) { return 0xFFFD; }
        value = value << 6 | (text[*at] & 0x3F);
        *at += 1;
        low = 0x80;
        high = 0xBF;
    }
    return value;
}

/* The UTF-16 code units of NUL-terminated UTF-8 `text`, allocated, with
 * their number in *count; NULL when memory runs out. */
static inline uint16_t *btrcJavaUtf16(const char *text, size_t *count) {
    size_t length = strlen(text);
    /* No UTF-8 sequence yields more code units than it has bytes. */
    uint16_t *units = malloc((length + 1) * sizeof *units);
    if (!units) { return NULL; }
    size_t n = 0, at = 0;
    while (at < length) {
        uint32_t scalar = btrcJavaDecodeUtf8((const unsigned char *)text, length, &at);
        if (scalar >= 0x10000) {
            scalar -= 0x10000;
            units[n++] = (uint16_t)(0xD800 + (scalar >> 10));
            units[n++] = (uint16_t)(0xDC00 + (scalar & 0x3FF));
        } else {
            units[n++] = (uint16_t)scalar;
        }
    }
    units[n] = 0;
    *count = n;
    return units;
}

/* NUL-terminated UTF-8 for `count` UTF-16 code units, allocated, joining
 * surrogate pairs; NULL when memory runs out. */
static inline char *btrcJavaUtf8(const uint16_t *units, size_t count) {
    if (count > (SIZE_MAX - 1) / 3) { return NULL; }
    /* One unit becomes at most three bytes; a pair of units, four. */
    char *text = malloc(count * 3 + 1);
    if (!text) { return NULL; }
    size_t n = 0;
    for (size_t i = 0; i < count; i++) {
        uint32_t scalar = units[i];
        if (scalar == 0) { break; }
        if (scalar >= 0xD800 && scalar <= 0xDBFF && i + 1 < count && units[i + 1] >= 0xDC00 && units[i + 1] <= 0xDFFF) {
            scalar = 0x10000 + ((scalar - 0xD800) << 10) + (units[i + 1] - 0xDC00u);
            i++;
        } else if (scalar >= 0xD800 && scalar <= 0xDFFF) {
            scalar = 0xFFFD;
        }
        if (scalar < 0x80) { text[n++] = (char)scalar; }
        else if (scalar < 0x800) {
            text[n++] = (char)(0xC0 | scalar >> 6);
            text[n++] = (char)(0x80 | (scalar & 0x3F));
        } else if (scalar < 0x10000) {
            text[n++] = (char)(0xE0 | scalar >> 12);
            text[n++] = (char)(0x80 | (scalar >> 6 & 0x3F));
            text[n++] = (char)(0x80 | (scalar & 0x3F));
        } else {
            text[n++] = (char)(0xF0 | scalar >> 18);
            text[n++] = (char)(0x80 | (scalar >> 12 & 0x3F));
            text[n++] = (char)(0x80 | (scalar >> 6 & 0x3F));
            text[n++] = (char)(0x80 | (scalar & 0x3F));
        }
    }
    text[n] = 0;
    return text;
}

#endif
