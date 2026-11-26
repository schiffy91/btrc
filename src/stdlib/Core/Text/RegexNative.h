#ifndef BTRC_CORE_TEXT_REGEX_NATIVE_H
#define BTRC_CORE_TEXT_REGEX_NATIVE_H
#include <regex.h>
#include <stdbool.h>
#include <stdlib.h>

typedef struct BtrcRegexStorage {
    regex_t compiled;
    int lastStart;
    int lastEnd;
} *BtrcRegexHandle;

static inline void btrcCoreRegexRelease(BtrcRegexHandle handle) {
    if (!handle) {
        return;
    }
    regfree(&handle->compiled);
    free(handle);
}

static inline BtrcRegexHandle btrcCoreRegexCompile(const char *pattern) {
    if (!pattern) {
        return NULL;
    }
    BtrcRegexHandle handle = calloc(1, sizeof(*handle));
    if (!handle) {
        return NULL;
    }
    if (regcomp(&handle->compiled, pattern, REG_EXTENDED) != 0) {
        free(handle);
        return NULL;
    }
    return handle;
}

static inline bool btrcCoreRegexTest(BtrcRegexHandle handle, const char *text) {
    if (!handle || !text) {
        return false;
    }
    return regexec(&handle->compiled, text, 0, NULL, 0) == 0;
}

static inline bool btrcCoreRegexMatchFull(BtrcRegexHandle handle, const char *text, int textLength) {
    if (!handle || !text || textLength < 0) {
        return false;
    }
    regmatch_t m[1];
    if (regexec(&handle->compiled, text, 1, m, 0) != 0) {
        return false;
    }
    return (int)m[0].rm_so == 0 && (int)m[0].rm_eo == textLength;
}

static inline int btrcCoreRegexFindFirst(BtrcRegexHandle handle, const char *text, int textLength) {
    if (!handle || !text || textLength < 0) {
        return -1;
    }
    regmatch_t m[1];
    if (regexec(&handle->compiled, text, 1, m, 0) != 0) {
        return -1;
    }
    int index = (int)m[0].rm_so;
    if (index < 0 || index > textLength) {
        return -1;
    }
    return index;
}

static inline bool btrcCoreRegexSearch(BtrcRegexHandle handle, const char *text, int offset, bool notBol) {
    if (!handle || !text || offset < 0) {
        return false;
    }
    regmatch_t m[1];
    int flags = notBol ? REG_NOTBOL : 0;
    if (regexec(&handle->compiled, text + offset, 1, m, flags) != 0) {
        return false;
    }
    handle->lastStart = (int)m[0].rm_so;
    handle->lastEnd = (int)m[0].rm_eo;
    return true;
}

static inline int btrcCoreRegexMatchStart(BtrcRegexHandle handle) {
    return handle ? handle->lastStart : -1;
}

static inline int btrcCoreRegexMatchEnd(BtrcRegexHandle handle) {
    return handle ? handle->lastEnd : -1;
}
#endif
