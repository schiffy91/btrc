#ifndef BTRC_WAYLAND_CURSOR_H
#define BTRC_WAYLAND_CURSOR_H
#include "Client.h"

typedef struct {
    uint32_t shapeDevice;
    uint32_t surface;
    uint32_t arrow;
    uint32_t text;
} BtrcWaylandCursor;

bool btrcWaylandCursorApply(BtrcWaylandDisplay *display, BtrcWaylandCursor *cursor, uint32_t pointer,
                            uint32_t serial, int kind);
uint32_t btrcWaylandCursorCreatePixelBuffer(BtrcWaylandDisplay *display, const unsigned char *rgba, int width, int height);
void btrcWaylandCursorDestroyBuffer(BtrcWaylandDisplay *display, uint32_t buffer);
bool btrcWaylandCursorApplyBuffer(BtrcWaylandDisplay *display, BtrcWaylandCursor *cursor, uint32_t pointer,
                                  uint32_t serial, uint32_t buffer, int width, int height, int hotX, int hotY);
void btrcWaylandCursorClose(BtrcWaylandDisplay *display, BtrcWaylandCursor *cursor);
#endif
