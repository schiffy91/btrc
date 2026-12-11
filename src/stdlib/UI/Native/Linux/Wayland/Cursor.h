#ifndef BTRC_WAYLAND_CURSOR_H
#define BTRC_WAYLAND_CURSOR_H
#include "Client.h"

typedef struct {
    uint32_t shapeDevice;
    uint32_t surface;
    /* The cursor surface's wp_viewport, made for the first pixel cursor. */
    uint32_t viewport;
    /* The buffer scale last given to the surface; 0 and 1 both mean 1. */
    int scale;
    bool stretched;
    uint32_t arrow;
    uint32_t text;
} BtrcWaylandCursor;

bool btrcWaylandCursorApply(BtrcWaylandDisplay *display, BtrcWaylandCursor *cursor, uint32_t pointer,
                            uint32_t serial, int kind);
/* wl_pointer.set_cursor with no surface: nothing is drawn for the pointer
 * until the next set_cursor or shape. */
bool btrcWaylandCursorHide(BtrcWaylandDisplay *display, uint32_t pointer, uint32_t serial);
/* Build the buffer that shows `source` as width / scale by height / scale
 * points, in the order Cursor.c describes: the buffer scale for a whole
 * scale that divides both sides, else a wp_viewport stretch of the image as
 * it is, else a resample to `outputScale` pixels per point, the window's
 * integer scale. False when the image, its scale or the points it would
 * cover are out of range. */
bool btrcWaylandCursorBuildImage(BtrcWaylandDisplay *display, const BtrcWaylandCursorSource *source, int outputScale,
                                 BtrcWaylandCursorImage *image);
void btrcWaylandCursorDestroyBuffer(BtrcWaylandDisplay *display, uint32_t buffer);
bool btrcWaylandCursorApplyImage(BtrcWaylandDisplay *display, BtrcWaylandCursor *cursor, uint32_t pointer,
                                 uint32_t serial, const BtrcWaylandCursorImage *image);
void btrcWaylandCursorClose(BtrcWaylandDisplay *display, BtrcWaylandCursor *cursor);
#endif
