/* Prefer the compositor's themed cursor. On a core-protocol compositor an
 * immutable shared-memory image supplies the default and text shapes. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "Cursor.h"
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

static void destroy(BtrcWaylandWire *wire, uint32_t id, unsigned opcode) {
    if (id) {
        btrcWaylandSend(wire, id, opcode, "");
        btrcWaylandRetire(wire, id);
    }
}

static bool surfaceEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)owner;
    (void)id;
    if (opcode > 3) { return false; }
    (void)btrcWaylandUint(event);
    return true;
}

static bool bufferEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)owner;
    (void)id;
    (void)event;
    return opcode == 0; /* release; the immutable pixels may be attached again */
}

enum { SIZE = 24 };
static bool shape(bool text, int x, int y) {
    if (text) {
        return ((x == 10 || x == 11) && y >= 3 && y <= 20) ||
               (x >= 7 && x <= 14 && (y == 3 || y == 20));
    }
    return (x >= 2 && x <= y && x <= 14 && y >= 2 && y <= 17 && (x <= 6 || x >= y - 4)) ||
           (y >= 13 && y <= 21 && x >= y / 2 - 1 && x <= y / 2 + 1);
}

static uint32_t cursorBuffer(BtrcWaylandDisplay *d, bool text) {
    uint32_t pixels[SIZE][SIZE] = {{0}};
    for (int y = 0; y < SIZE; y++) {
        for (int x = 0; x < SIZE; x++) {
            if (shape(text, x, y)) { pixels[y][x] = 0xff191919u; }
            else if (shape(text, x-1, y) || shape(text, x+1, y) || shape(text, x, y-1) || shape(text, x, y+1)) {
                pixels[y][x] = 0xffffffffu;
            }
        }
    }
    int fd = memfd_create("btrc-wayland-cursor", MFD_CLOEXEC);
    if (fd < 0) { return 0; }
    uint32_t pool = 0, buffer = 0;
    if (write(fd, pixels, sizeof(pixels)) == (ssize_t)sizeof(pixels)) {
        pool = btrcWaylandObject(d->wire, "wl_shm_pool", NULL, NULL, 0);
        if (pool && btrcWaylandSend(d->wire, d->shm, 0, "uhi", pool, fd, (int)sizeof(pixels))) {
            buffer = btrcWaylandObject(d->wire, "wl_buffer", NULL, bufferEvent, 0);
            if (buffer && !btrcWaylandSend(d->wire, pool, 0, "uiiiiu", buffer, 0, SIZE, SIZE, SIZE * 4, 0u)) {
                btrcWaylandRetire(d->wire, buffer);
                buffer = 0;
            }
            destroy(d->wire, pool, 1);
        }
    }
    close(fd);
    return buffer;
}

bool btrcWaylandCursorApply(BtrcWaylandDisplay *d, BtrcWaylandCursor *c, uint32_t pointer, uint32_t serial, int kind) {
    bool text = kind == BTRC_SHIM_CURSOR_TEXT;
    if (d->cursorManager) {
        if (!c->shapeDevice) {
            c->shapeDevice = btrcWaylandObject(d->wire, "wp_cursor_shape_device_v1", NULL, NULL, 0);
            if (!c->shapeDevice || !btrcWaylandSend(d->wire, d->cursorManager, 1, "uu", c->shapeDevice, pointer)) { return false; }
        }
        unsigned shapeId = 1u;
        switch (kind) {
        case BTRC_SHIM_CURSOR_TEXT: shapeId = 9u; break;
        case BTRC_SHIM_CURSOR_POINTER: shapeId = 6u; break;
        case BTRC_SHIM_CURSOR_CROSSHAIR: shapeId = 7u; break;
        case BTRC_SHIM_CURSOR_RESIZE_EW: shapeId = 25u; break;
        case BTRC_SHIM_CURSOR_RESIZE_NS: shapeId = 26u; break;
        case BTRC_SHIM_CURSOR_OPEN_HAND: shapeId = 16u; break;
        case BTRC_SHIM_CURSOR_CLOSED_HAND: shapeId = 17u; break;
        case BTRC_SHIM_CURSOR_RESIZE_NWSE: shapeId = 29u; break;
        case BTRC_SHIM_CURSOR_RESIZE_NESW: shapeId = 28u; break;
        case BTRC_SHIM_CURSOR_COPY: shapeId = 14u; break;
        case BTRC_SHIM_CURSOR_MOVE: shapeId = 18u; break;
        case BTRC_SHIM_CURSOR_NOT_ALLOWED: shapeId = 12u; break;
        default: shapeId = 1u; break;
        }
        return btrcWaylandSend(d->wire, c->shapeDevice, 1, "uu", serial, shapeId);
    }
    if (!c->surface) {
        c->surface = btrcWaylandObject(d->wire, "wl_surface", NULL, surfaceEvent, 0);
        if (!c->surface || !btrcWaylandSend(d->wire, d->compositor, 0, "u", c->surface)) { return false; }
    }
    uint32_t *image = text ? &c->text : &c->arrow;
    if (!*image) { *image = cursorBuffer(d, text); }
    return *image && btrcWaylandSend(d->wire, pointer, 0, "uuii", serial, c->surface, text ? 10 : 2, text ? 12 : 2) &&
        btrcWaylandSend(d->wire, c->surface, 1, "uii", *image, 0, 0) &&
        btrcWaylandSend(d->wire, c->surface, 2, "iiii", 0, 0, SIZE, SIZE) &&
        btrcWaylandSend(d->wire, c->surface, 6, "");
}

void btrcWaylandCursorClose(BtrcWaylandDisplay *d, BtrcWaylandCursor *c) {
    destroy(d->wire, c->shapeDevice, 0);
    destroy(d->wire, c->surface, 0);
    destroy(d->wire, c->arrow, 0);
    destroy(d->wire, c->text, 0);
    *c = (BtrcWaylandCursor){0};
}

uint32_t btrcWaylandCursorCreatePixelBuffer(BtrcWaylandDisplay *d, const unsigned char *rgba, int width, int height) {
    if (!d || !d->shm || !rgba || width <= 0 || height <= 0 || width > 256 || height > 256) { return 0; }
    size_t count = (size_t)width * (size_t)height;
    size_t bytes = count * 4u;
    uint32_t *argb = malloc(bytes);
    if (!argb) { return 0; }
    for (size_t i = 0; i < count; i++) {
        uint32_t r = rgba[i * 4u + 0u];
        uint32_t g = rgba[i * 4u + 1u];
        uint32_t b = rgba[i * 4u + 2u];
        uint32_t a = rgba[i * 4u + 3u];
        r = (r * a + 127u) / 255u;
        g = (g * a + 127u) / 255u;
        b = (b * a + 127u) / 255u;
        argb[i] = (a << 24u) | (r << 16u) | (g << 8u) | b;
    }
    int fd = memfd_create("btrc-wayland-pixel-cursor", MFD_CLOEXEC);
    uint32_t buffer = 0;
    if (fd >= 0) {
        if (write(fd, argb, bytes) == (ssize_t)bytes) {
            uint32_t pool = btrcWaylandObject(d->wire, "wl_shm_pool", NULL, NULL, 0);
            if (pool && btrcWaylandSend(d->wire, d->shm, 0, "uhi", pool, fd, (int)bytes)) {
                buffer = btrcWaylandObject(d->wire, "wl_buffer", NULL, bufferEvent, 0);
                if (buffer && !btrcWaylandSend(d->wire, pool, 0, "uiiiiu", buffer, 0, width, height, width * 4, 0u)) {
                    btrcWaylandRetire(d->wire, buffer);
                    buffer = 0;
                }
                destroy(d->wire, pool, 1);
            }
        }
        close(fd);
    }
    free(argb);
    return buffer;
}

void btrcWaylandCursorDestroyBuffer(BtrcWaylandDisplay *d, uint32_t buffer) {
    if (d && buffer) { destroy(d->wire, buffer, 0); }
}

bool btrcWaylandCursorApplyBuffer(BtrcWaylandDisplay *d, BtrcWaylandCursor *c, uint32_t pointer,
                                  uint32_t serial, uint32_t buffer, int width, int height, int hotX, int hotY) {
    if (!buffer) { return false; }
    if (!c->surface) {
        c->surface = btrcWaylandObject(d->wire, "wl_surface", NULL, surfaceEvent, 0);
        if (!c->surface || !btrcWaylandSend(d->wire, d->compositor, 0, "u", c->surface)) { return false; }
    }
    int hx = hotX < 0 ? 0 : (hotX >= width ? width - 1 : hotX);
    int hy = hotY < 0 ? 0 : (hotY >= height ? height - 1 : hotY);
    return btrcWaylandSend(d->wire, pointer, 0, "uuii", serial, c->surface, hx, hy) &&
           btrcWaylandSend(d->wire, c->surface, 1, "uii", buffer, 0, 0) &&
           btrcWaylandSend(d->wire, c->surface, 2, "iiii", 0, 0, width, height) &&
           btrcWaylandSend(d->wire, c->surface, 6, "");
}
