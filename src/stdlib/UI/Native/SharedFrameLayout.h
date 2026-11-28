#ifndef BTRC_SHARED_FRAME_LAYOUT_H
#define BTRC_SHARED_FRAME_LAYOUT_H

#include <stdbool.h>
#include <stdint.h>

/* Accept 8K UHD and DCI frames in either orientation. Limit padded storage
 * separately so a narrow image cannot claim an arbitrarily large backing. */
#define BTRC_SHARED_FRAME_MAX_BYTES (UINT64_C(256) * 1024 * 1024)

static inline bool btrcSharedFrameDimensions(uint64_t width, uint64_t height) {
    return width > 0 && height > 0 && width <= 16384 && height <= 16384
        && width * height <= UINT64_C(8192) * 4320;
}

static inline bool btrcSharedFrameStorage(uint64_t width, uint64_t height,
        uint64_t strideBytes, uint64_t allocationBytes) {
    return btrcSharedFrameDimensions(width, height)
        && allocationBytes <= BTRC_SHARED_FRAME_MAX_BYTES
        && strideBytes >= width * 4 && strideBytes <= allocationBytes / height;
}

#endif
