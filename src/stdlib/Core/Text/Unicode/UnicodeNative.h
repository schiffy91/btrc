#ifndef BTRC_CORE_TEXT_UNICODE_NATIVE_H
#define BTRC_CORE_TEXT_UNICODE_NATIVE_H
#include "Grapheme.h"
#include "LineBreak.h"
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

typedef struct BtrcCoreGraphemeStorage {
    BtrcGraphemes clusters;
} *BtrcCoreGraphemeHandle;

static inline void btrcCoreGraphemeRelease(BtrcCoreGraphemeHandle handle) {
    if (!handle) {
        return;
    }
    btrcGraphemeDestroy(&handle->clusters);
    free(handle);
}

static inline BtrcCoreGraphemeHandle btrcCoreGraphemeCompute(const char *text) {
    if (!text) {
        return NULL;
    }
    BtrcCoreGraphemeHandle handle = calloc(1, sizeof(*handle));
    if (!handle) {
        return NULL;
    }
    if (btrcGraphemeBoundaries(text, strlen(text), &handle->clusters) != BTRC_GRAPHEME_OK) {
        free(handle);
        return NULL;
    }
    return handle;
}

static inline int btrcCoreGraphemeCount(BtrcCoreGraphemeHandle handle) {
    if (!handle) {
        return 0;
    }
    return (int)handle->clusters.count;
}

static inline int btrcCoreGraphemeBoundaryAt(BtrcCoreGraphemeHandle handle, int index) {
    if (!handle || index < 0 || (size_t)index > handle->clusters.count) {
        return 0;
    }
    return (int)handle->clusters.byteOffsets[index];
}

static inline int btrcCoreGraphemeFloorOffset(BtrcCoreGraphemeHandle handle, int byteOffset) {
    if (!handle || byteOffset < 0) {
        return 0;
    }
    return (int)btrcGraphemeFloor(&handle->clusters, (size_t)byteOffset);
}

static inline int btrcCoreGraphemeCeilOffset(BtrcCoreGraphemeHandle handle, int byteOffset) {
    if (!handle || byteOffset < 0) {
        return 0;
    }
    return (int)btrcGraphemeCeil(&handle->clusters, (size_t)byteOffset);
}

typedef struct BtrcCoreLineBreakStorage {
    BtrcLineBreaks breaks;
} *BtrcCoreLineBreakHandle;

static inline void btrcCoreLineBreakRelease(BtrcCoreLineBreakHandle handle) {
    if (!handle) {
        return;
    }
    btrcLineBreakDestroy(&handle->breaks);
    free(handle);
}

static inline BtrcCoreLineBreakHandle btrcCoreLineBreakCompute(const char *text) {
    if (!text) {
        return NULL;
    }
    BtrcCoreLineBreakHandle handle = calloc(1, sizeof(*handle));
    if (!handle) {
        return NULL;
    }
    if (btrcLineBreaks(text, strlen(text), &handle->breaks) != BTRC_LINE_BREAK_OK) {
        free(handle);
        return NULL;
    }
    return handle;
}

static inline int btrcCoreLineBreakCount(BtrcCoreLineBreakHandle handle) {
    if (!handle) {
        return 0;
    }
    return (int)handle->breaks.count;
}

static inline int btrcCoreLineBreakOffsetAt(BtrcCoreLineBreakHandle handle, int index) {
    if (!handle || index < 0 || (size_t)index >= handle->breaks.count) {
        return 0;
    }
    return (int)handle->breaks.items[index].byteOffset;
}

static inline bool btrcCoreLineBreakMandatoryAt(BtrcCoreLineBreakHandle handle, int index) {
    if (!handle || index < 0 || (size_t)index >= handle->breaks.count) {
        return false;
    }
    return handle->breaks.items[index].mandatory;
}
#endif
