/* The Android shim's UTF-8 and UTF-16 conversion, checked on the host: what
 * crosses JNI through NewString and GetStringChars must come back intact. */
#include "../../../../src/stdlib/UI/Native/Android/JavaText.h"
#include <stdio.h>

static int failures = 0;

static void check(int ok, const char *what) {
    if (!ok) {
        fprintf(stderr, "FAIL %s\n", what);
        failures++;
    }
}

static void roundTrip(const char *text, const char *what) {
    size_t count = 0;
    uint16_t *units = btrcJavaUtf16(text, &count);
    check(units != NULL, what);
    if (!units) { return; }
    char *back = btrcJavaUtf8(units, count);
    check(back != NULL && strcmp(back, text) == 0, what);
    free(back);
    free(units);
}

static void units(const char *text, const uint16_t *expected, size_t length, const char *what) {
    size_t count = 0;
    uint16_t *got = btrcJavaUtf16(text, &count);
    check(got != NULL && count == length && memcmp(got, expected, length * sizeof *got) == 0, what);
    free(got);
}

static void decoded(const uint16_t *input, size_t length, const char *expected, const char *what) {
    char *got = btrcJavaUtf8(input, length);
    check(got != NULL && strcmp(got, expected) == 0, what);
    free(got);
}

int main(void) {
    roundTrip("", "empty");
    roundTrip("Start VM", "ASCII");
    roundTrip("\xe2\x96\xb6  Start VM \xe2\x98\x85", "BMP symbols");
    roundTrip("\xf0\x9f\x98\x80", "U+1F600");
    roundTrip("\xf0\x9f\x91\xa8\xe2\x80\x8d\xf0\x9f\x91\xa9\xe2\x80\x8d\xf0\x9f\x91\xa7", "ZWJ family");
    roundTrip("\xf0\x9f\x87\xa9\xf0\x9f\x87\xaa", "flag");
    roundTrip("\xe4\xb8\xad\xe6\x96\x87 \xf0\xa0\x80\x80", "CJK and U+20000");
    roundTrip("\xd9\x85\xd8\xb1\xd8\xad\xd8\xa8\xd8\xa7 e\xcc\x81", "Arabic and a combining mark");
    roundTrip("\xf4\x8f\xbf\xbf\xf3\xb0\x80\x80", "U+10FFFF and U+F0000");

    /* A non-BMP character is one surrogate pair, not two modified-UTF-8 halves. */
    static const uint16_t grinning[] = {0xD83D, 0xDE00};
    units("\xf0\x9f\x98\x80", grinning, 2, "U+1F600 as UTF-16");
    static const uint16_t mixed[] = {0x41, 0x00E9, 0x4E2D, 0xD840, 0xDC00};
    units("A\xc3\xa9\xe4\xb8\xad\xf0\xa0\x80\x80", mixed, 5, "one to four byte sequences");

    /* Ill-formed UTF-8: one U+FFFD per maximal subpart. */
    static const uint16_t lone[] = {0x61, 0xFFFD, 0x62};
    units("a\x80" "b", lone, 3, "stray continuation byte");
    static const uint16_t truncated[] = {0xFFFD, 0x63};
    units("\xf0\x9f\x98" "c", truncated, 2, "truncated four-byte sequence");
    static const uint16_t surrogate[] = {0xFFFD, 0xFFFD, 0xFFFD};
    units("\xed\xa0\x80", surrogate, 3, "encoded surrogate");
    static const uint16_t overlong[] = {0xFFFD, 0xFFFD};
    units("\xc0\xaf", overlong, 2, "overlong slash");
    static const uint16_t beyond[] = {0xFFFD, 0xFFFD, 0xFFFD, 0xFFFD};
    units("\xf4\x90\x80\x80", beyond, 4, "above U+10FFFF");

    /* Ill-formed UTF-16: an unpaired surrogate is U+FFFD; a NUL ends the text. */
    static const uint16_t high[] = {0xD83D, 0x41};
    decoded(high, 2, "\xef\xbf\xbd" "A", "unpaired high surrogate");
    static const uint16_t low[] = {0x41, 0xDE00};
    decoded(low, 2, "A\xef\xbf\xbd", "unpaired low surrogate");
    static const uint16_t reversed[] = {0xDE00, 0xD83D};
    decoded(reversed, 2, "\xef\xbf\xbd\xef\xbf\xbd", "reversed pair");
    static const uint16_t nul[] = {0x41, 0, 0x42};
    decoded(nul, 3, "A", "embedded NUL");

    if (failures) { return 1; }
    puts("PASS Android Java text conversion");
    return 0;
}
