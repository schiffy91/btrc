#include "../../Shim/ShimBuiltinNames.h"
#include "UnicodeBridge.h"
#include "../../../../Core/Text/Unicode/Grapheme.h"
#include "../../../../Core/Text/Unicode/LineBreak.h"

#include <stdlib.h>

static BtrcWaylandGraphemeFn graphemeProvider;
static BtrcWaylandLineBreakFn lineBreakProvider;

/* Installed once by WaylandFeatures.initialize() on the GUI thread so native
 * Wayland EditBuffer and TextLines delegate UAX #29 and UAX #14 segmentation
 * to pure-BTRC Library.Core.Text.Grapheme and Library.Core.Text.LineBreak. */
void btrcWaylandUnicodePublish(BtrcWaylandGraphemeFn graphemeFn, BtrcWaylandLineBreakFn lineBreakFn) {
    graphemeProvider = graphemeFn;
    lineBreakProvider = lineBreakFn;
}

BtrcGraphemeResult btrcGraphemeBoundaries(const char *text, size_t bytes, BtrcGraphemes *out) {
    if (!out) { return BTRC_GRAPHEME_INVALID; }
    out->byteOffsets = NULL;
    out->count = 0;
    if (bytes > UINT32_MAX) { return BTRC_GRAPHEME_TOO_LARGE; }
    if ((bytes > 0 && !text) || !graphemeProvider) { return BTRC_GRAPHEME_INVALID; }
    return (BtrcGraphemeResult)graphemeProvider(text ? text : "", bytes, &out->byteOffsets, &out->count);
}

void btrcGraphemeDestroy(BtrcGraphemes *clusters) {
    if (!clusters) { return; }
    free(clusters->byteOffsets);
    clusters->byteOffsets = NULL;
    clusters->count = 0;
}

uint32_t btrcGraphemeFloor(const BtrcGraphemes *clusters, size_t byteOffset) {
    if (!clusters || !clusters->byteOffsets) { return 0; }
    uint32_t end = clusters->byteOffsets[clusters->count];
    if (byteOffset >= end) { return end; }
    size_t low = 0, high = clusters->count;
    while (low < high) {
        size_t mid = low + (high - low + 1) / 2;
        if (clusters->byteOffsets[mid] <= byteOffset) { low = mid; }
        else { high = mid - 1; }
    }
    return clusters->byteOffsets[low];
}

uint32_t btrcGraphemeCeil(const BtrcGraphemes *clusters, size_t byteOffset) {
    if (!clusters || !clusters->byteOffsets) { return 0; }
    uint32_t end = clusters->byteOffsets[clusters->count];
    if (byteOffset >= end) { return end; }
    size_t low = 0, high = clusters->count;
    while (low < high) {
        size_t mid = low + (high - low) / 2;
        if (clusters->byteOffsets[mid] < byteOffset) { low = mid + 1; }
        else { high = mid; }
    }
    return clusters->byteOffsets[low];
}

BtrcLineBreakResult btrcLineBreaks(const char *text, size_t bytes, BtrcLineBreaks *out) {
    if (!out) { return BTRC_LINE_BREAK_INVALID; }
    out->items = NULL;
    out->count = 0;
    if (bytes > UINT32_MAX) { return BTRC_LINE_BREAK_TOO_LARGE; }
    if ((bytes > 0 && !text) || !lineBreakProvider) { return BTRC_LINE_BREAK_INVALID; }
    uint32_t *offsets = NULL;
    bool *mandatory = NULL;
    size_t count = 0;
    int status = lineBreakProvider(text ? text : "", bytes, &offsets, &mandatory, &count);
    if (status != (int)BTRC_LINE_BREAK_OK) {
        free(offsets);
        free(mandatory);
        return (BtrcLineBreakResult)status;
    }
    if (count > SIZE_MAX / sizeof(BtrcLineOpportunity)) {
        free(offsets);
        free(mandatory);
        return BTRC_LINE_BREAK_NO_MEMORY;
    }
    BtrcLineOpportunity *items = calloc(count > 0 ? count : 1, sizeof(BtrcLineOpportunity));
    if (!items) {
        free(offsets);
        free(mandatory);
        return BTRC_LINE_BREAK_NO_MEMORY;
    }
    for (size_t i = 0; i < count; i++) {
        items[i].byteOffset = offsets[i];
        items[i].mandatory = mandatory[i];
    }
    free(offsets);
    free(mandatory);
    out->items = items;
    out->count = count;
    return BTRC_LINE_BREAK_OK;
}

void btrcLineBreakDestroy(BtrcLineBreaks *out) {
    if (!out) { return; }
    free(out->items);
    out->items = NULL;
    out->count = 0;
}
