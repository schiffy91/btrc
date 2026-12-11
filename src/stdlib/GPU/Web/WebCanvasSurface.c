/* Names a page's <canvas> for the WebGPU backend: see WebCanvasSurface.h.
 * Strict C11. */
#include "WebCanvasSurface.h"

#include <stdlib.h>
#include <string.h>

/* One kept copy of each selector the program has named. A page has a
 * handful of canvases, so the list is short and never shrinks. */
typedef struct KeptSelector {
    struct KeptSelector* next;
    char text[];
} KeptSelector;

static KeptSelector* keptSelectors = NULL;

static const char* keep_selector(const char* selector) {
    size_t length = strlen(selector);
    KeptSelector* kept;
    for (kept = keptSelectors; kept != NULL; kept = kept->next) {
        if (strcmp(kept->text, selector) == 0) { return kept->text; }
    }
    kept = malloc(sizeof *kept + length + 1u);
    if (kept == NULL) { return NULL; }
    memcpy(kept->text, selector, length + 1u);
    kept->next = keptSelectors;
    keptSelectors = kept;
    return kept->text;
}

BtrcGpuSurfaceSource btrcGpuWebCanvasSurfaceSource(const char* selector) {
    BtrcGpuSurfaceSource source;
    const char* kept = selector != NULL && selector[0] != '\0' ? keep_selector(selector) : NULL;
    memset(&source, 0, sizeof source);
    if (kept == NULL) { return source; }
    source.kind = BTRC_GPU_SURFACE_WEB_CANVAS;
    /* The record's handles are untyped; the driver reads this one as text. */
    memcpy(&source.first, &kept, sizeof kept);
    return source;
}
