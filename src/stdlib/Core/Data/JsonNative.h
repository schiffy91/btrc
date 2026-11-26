#ifndef BTRC_CORE_DATA_JSON_NATIVE_H
#define BTRC_CORE_DATA_JSON_NATIVE_H
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct BtrcJsonScratchStorage {
    char buffer[64];
} *BtrcJsonScratch;

static inline BtrcJsonScratch btrcCoreJsonScratchNew(void) {
    return calloc(1, sizeof(struct BtrcJsonScratchStorage));
}

static inline void btrcCoreJsonScratchRelease(BtrcJsonScratch scratch) {
    free(scratch);
}

static inline double btrcCoreJsonParseDouble(const char *token) {
    if (!token) {
        return 0.0;
    }
    struct lconv *convention = localeconv();
    const char *dec = (convention && convention->decimal_point && convention->decimal_point[0] != '\0')
                          ? convention->decimal_point
                          : ".";
    if (strcmp(dec, ".") == 0) {
        return strtod(token, NULL);
    }
    const char *dot = strchr(token, '.');
    if (!dot) {
        return strtod(token, NULL);
    }
    size_t tokLen = strlen(token);
    size_t decLen = strlen(dec);
    char *buf = malloc(tokLen + decLen + 1);
    if (!buf) {
        return strtod(token, NULL);
    }
    size_t prefix = (size_t)(dot - token);
    memcpy(buf, token, prefix);
    memcpy(buf + prefix, dec, decLen);
    memcpy(buf + prefix + decLen, dot + 1, tokLen - prefix);
    double value = strtod(buf, NULL);
    free(buf);
    return value;
}

static inline const char *btrcCoreJsonFormatInt64(BtrcJsonScratch scratch, long long value) {
    if (!scratch) {
        return "0";
    }
    snprintf(scratch->buffer, sizeof(scratch->buffer), "%lld", value);
    return scratch->buffer;
}

static inline const char *btrcCoreJsonFormatDouble(BtrcJsonScratch scratch, double value) {
    if (!scratch) {
        return "0";
    }
    snprintf(scratch->buffer, sizeof(scratch->buffer), "%.17g", value);
    struct lconv *convention = localeconv();
    const char *dec = (convention && convention->decimal_point && convention->decimal_point[0] != '\0')
                          ? convention->decimal_point
                          : ".";
    if (strcmp(dec, ".") != 0) {
        char *hit = strstr(scratch->buffer, dec);
        if (hit) {
            size_t decLen = strlen(dec);
            size_t tailLen = strlen(hit + decLen);
            hit[0] = '.';
            memmove(hit + 1, hit + decLen, tailLen + 1);
        }
    }
    return scratch->buffer;
}
#endif
