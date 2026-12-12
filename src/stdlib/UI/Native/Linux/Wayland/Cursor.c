/* Prefer the compositor's themed cursor. On a core-protocol compositor an
 * immutable shared-memory image supplies the default and text shapes.
 *
 * A pixel cursor of width by height pixels at `scale` pixels per point covers
 * width / scale by height / scale points. Three ways reach that, tried in
 * this order:
 *   1. A whole-number scale that divides both sides becomes the surface's
 *      buffer scale (wl_surface.set_buffer_scale, in wl_compositor since
 *      version 3) and the pixels are sent as they are.
 *   2. Otherwise, with wp_viewporter, the image is attached as it is and
 *      wp_viewport.set_destination names the points it covers, so the
 *      compositor samples the full image for each output.
 *   3. Otherwise the image is resampled by area averaging to the window's
 *      integer output scale and attached with that buffer scale. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "../../Shim/ShimBuiltinNames.h"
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

static bool cursorSurface(BtrcWaylandDisplay *d, BtrcWaylandCursor *c) {
    if (c->surface) { return true; }
    c->surface = btrcWaylandObject(d->wire, "wl_surface", NULL, surfaceEvent, 0);
    return c->surface && btrcWaylandSend(d->wire, d->compositor, 0, "u", c->surface);
}

/* Give the cursor surface the buffer scale and the stretch its next buffer
 * needs. Both stay on a surface until changed, and one surface shows every
 * image of a seat, so each image names both. */
static bool surfaceShape(BtrcWaylandDisplay *d, BtrcWaylandCursor *c, int scale, bool stretched, int width, int height) {
    if (scale != (c->scale ? c->scale : 1)) {
        if (!btrcWaylandSend(d->wire, c->surface, 8, "i", scale)) { return false; }
        c->scale = scale;
    }
    if (stretched && !c->viewport) {
        c->viewport = btrcWaylandObject(d->wire, "wp_viewport", NULL, NULL, 0);
        if (!c->viewport) { return false; }
        if (!btrcWaylandSend(d->wire, d->viewporter, 1, "uu", c->viewport, c->surface)) {
            btrcWaylandRetire(d->wire, c->viewport);
            c->viewport = 0;
            return false;
        }
    }
    if (stretched) {
        c->stretched = true;
        return btrcWaylandSend(d->wire, c->viewport, 2, "ii", width, height);
    }
    if (c->stretched) {
        c->stretched = false;
        return btrcWaylandSend(d->wire, c->viewport, 2, "ii", -1, -1);
    }
    return true;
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
    if (!cursorSurface(d, c) || !surfaceShape(d, c, 1, false, 0, 0)) { return false; }
    uint32_t *image = text ? &c->text : &c->arrow;
    if (!*image) { *image = cursorBuffer(d, text); }
    return *image && btrcWaylandSend(d->wire, pointer, 0, "uuii", serial, c->surface, text ? 10 : 2, text ? 12 : 2) &&
        btrcWaylandSend(d->wire, c->surface, 1, "uii", *image, 0, 0) &&
        btrcWaylandSend(d->wire, c->surface, 2, "iiii", 0, 0, SIZE, SIZE) &&
        btrcWaylandSend(d->wire, c->surface, 6, "");
}

bool btrcWaylandCursorHide(BtrcWaylandDisplay *d, uint32_t pointer, uint32_t serial) {
    return btrcWaylandSend(d->wire, pointer, 0, "uuii", serial, 0u, 0, 0);
}

void btrcWaylandCursorClose(BtrcWaylandDisplay *d, BtrcWaylandCursor *c) {
    destroy(d->wire, c->shapeDevice, 0);
    destroy(d->wire, c->viewport, 0);
    destroy(d->wire, c->surface, 0);
    destroy(d->wire, c->arrow, 0);
    destroy(d->wire, c->text, 0);
    *c = (BtrcWaylandCursor){0};
}

/* A wl_buffer holding a copy of `width` by `height` premultiplied ARGB pixels. */
static uint32_t pixelBuffer(BtrcWaylandDisplay *d, const uint32_t *argb, int width, int height) {
    size_t bytes = (size_t)width * (size_t)height * 4u;
    int fd = memfd_create("btrc-wayland-pixel-cursor", MFD_CLOEXEC);
    if (fd < 0) { return 0; }
    uint32_t buffer = 0;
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
    return buffer;
}

/* Each target pixel is the average of the source area it covers. Both sides
 * are premultiplied ARGB, so the average needs no weighting by alpha. */
static void resample(const uint32_t *from, int fromWidth, int fromHeight, uint32_t *to, int toWidth, int toHeight) {
    double stepX = (double)fromWidth / toWidth, stepY = (double)fromHeight / toHeight;
    for (int y = 0; y < toHeight; y++) {
        double top = y * stepY, bottom = top + stepY;
        for (int x = 0; x < toWidth; x++) {
            double left = x * stepX, right = left + stepX, sum[4] = {0}, area = 0;
            for (int v = (int)top; v < fromHeight && v < bottom; v++) {
                double rows = (v + 1 < bottom ? v + 1 : bottom) - (v > top ? v : top);
                for (int u = (int)left; u < fromWidth && u < right; u++) {
                    double weight = rows * ((u + 1 < right ? u + 1 : right) - (u > left ? u : left));
                    uint32_t pixel = from[(size_t)v * (size_t)fromWidth + (size_t)u];
                    for (int channel = 0; channel < 4; channel++) { sum[channel] += weight * ((pixel >> (channel * 8)) & 255u); }
                    area += weight;
                }
            }
            uint32_t pixel = 0;
            for (int channel = 0; channel < 4 && area > 0; channel++) {
                pixel |= (uint32_t)(sum[channel] / area + 0.5) << (channel * 8);
            }
            to[(size_t)y * (size_t)toWidth + (size_t)x] = pixel;
        }
    }
}

enum { MAX_CURSOR_SIDE = 256, MAX_CURSOR_BUFFER_SIDE = 1024 };

bool btrcWaylandCursorBuildImage(BtrcWaylandDisplay *d, const BtrcWaylandCursorSource *source, int outputScale,
                                 BtrcWaylandCursorImage *image) {
    *image = (BtrcWaylandCursorImage){0};
    int width = source->width, height = source->height;
    double scale = source->scale;
    if (!d || !d->shm || !source->rgba || width <= 0 || height <= 0 || width > MAX_CURSOR_SIDE || height > MAX_CURSOR_SIDE ||
        !(scale > 0.0) || scale > MAX_CURSOR_SIDE) { return false; }
    int whole = (int)(scale + 0.5);
    bool exact = whole >= 1 && scale - whole < 1e-6 && whole - scale < 1e-6 && width % whole == 0 && height % whole == 0 &&
                 (whole == 1 || d->compositorVersion >= 3);
    double wide = width / scale + 0.5, high = height / scale + 0.5;
    if (!(wide < MAX_CURSOR_SIDE + 1) || !(high < MAX_CURSOR_SIDE + 1)) { return false; }
    int pointsWide = exact ? width / whole : (int)wide;
    int pointsHigh = exact ? height / whole : (int)high;
    if (pointsWide < 1) { pointsWide = 1; }
    if (pointsHigh < 1) { pointsHigh = 1; }
    size_t count = (size_t)width * (size_t)height;
    uint32_t *argb = malloc(count * 4u);
    if (!argb) { return false; }
    for (size_t i = 0; i < count; i++) {
        uint32_t r = source->rgba[i * 4u + 0u];
        uint32_t g = source->rgba[i * 4u + 1u];
        uint32_t b = source->rgba[i * 4u + 2u];
        uint32_t a = source->rgba[i * 4u + 3u];
        r = (r * a + 127u) / 255u;
        g = (g * a + 127u) / 255u;
        b = (b * a + 127u) / 255u;
        argb[i] = (a << 24u) | (r << 16u) | (g << 8u) | b;
    }
    image->width = pointsWide;
    image->height = pointsHigh;
    image->scale = exact ? whole : 1;
    if (exact || d->viewporter) {
        image->stretched = !exact;
        image->buffer = pixelBuffer(d, argb, width, height);
    } else {
        int density = d->compositorVersion >= 3 && outputScale > 1 ? outputScale : 1;
        int toWidth = pointsWide * density, toHeight = pointsHigh * density;
        uint32_t *fitted = toWidth <= MAX_CURSOR_BUFFER_SIDE && toHeight <= MAX_CURSOR_BUFFER_SIDE
            ? malloc((size_t)toWidth * (size_t)toHeight * 4u) : NULL;
        if (fitted) {
            resample(argb, width, height, fitted, toWidth, toHeight);
            image->buffer = pixelBuffer(d, fitted, toWidth, toHeight);
            free(fitted);
        }
        image->scale = density;
        image->resampled = true;
    }
    free(argb);
    /* The hot spot is the point that holds its pixel. */
    double hotX = source->hotX / scale, hotY = source->hotY / scale;
    image->hotX = hotX < 0 ? 0 : (hotX >= pointsWide ? pointsWide - 1 : (int)hotX);
    image->hotY = hotY < 0 ? 0 : (hotY >= pointsHigh ? pointsHigh - 1 : (int)hotY);
    return image->buffer != 0;
}

void btrcWaylandCursorDestroyBuffer(BtrcWaylandDisplay *d, uint32_t buffer) {
    if (d && buffer) { destroy(d->wire, buffer, 0); }
}

bool btrcWaylandCursorApplyImage(BtrcWaylandDisplay *d, BtrcWaylandCursor *c, uint32_t pointer,
                                 uint32_t serial, const BtrcWaylandCursorImage *image) {
    if (!image->buffer || !cursorSurface(d, c) ||
        !surfaceShape(d, c, image->scale, image->stretched, image->width, image->height)) { return false; }
    return btrcWaylandSend(d->wire, pointer, 0, "uuii", serial, c->surface, image->hotX, image->hotY) &&
           btrcWaylandSend(d->wire, c->surface, 1, "uii", image->buffer, 0, 0) &&
           btrcWaylandSend(d->wire, c->surface, 2, "iiii", 0, 0, image->width, image->height) &&
           btrcWaylandSend(d->wire, c->surface, 6, "");
}
