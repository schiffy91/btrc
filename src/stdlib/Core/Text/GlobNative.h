#ifndef BTRC_CORE_TEXT_GLOB_NATIVE_H
#define BTRC_CORE_TEXT_GLOB_NATIVE_H
#include <fnmatch.h>

static inline int btrcCoreGlobMatch(const char *pattern, const char *text) {
    return fnmatch(pattern, text, 0);
}
#endif
