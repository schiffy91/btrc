#ifndef BTRC_FILESYSTEM_TRASH_H
#define BTRC_FILESYSTEM_TRASH_H

#include <stddef.h>
#include <stdlib.h>

typedef struct BtrcTrashResultStorage {
    char *destination;
    char *message;
    const char *fallback;
} *BtrcTrashResult;

BtrcTrashResult btrcMoveToTrash(const char *path);

static inline const char *btrcTrashDestination(BtrcTrashResult result) {
    return result ? result->destination : NULL;
}

static inline const char *btrcTrashError(BtrcTrashResult result) {
    return result ? (result->message ? result->message : result->fallback) : "Out of memory";
}

static inline void btrcTrashRelease(BtrcTrashResult result) {
    if (result) {
        free(result->destination);
        free(result->message);
        free(result);
    }
}

#endif
