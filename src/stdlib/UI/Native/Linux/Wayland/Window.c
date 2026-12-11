#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "../../Shim/ShimBuiltinNames.h"
#include "Client.h"
#include "Clipboard.h"
#include "Cursor.h"
#include "WirePrivate.h"

#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

static unsigned long long monotonicTicksNS(void);

struct BtrcWaylandGPUView {
    BtrcWaylandWindow *window;
    BtrcWaylandGPUView *next;
    uint32_t surface;
    uint32_t subsurface;
    int x, y;
};

struct BtrcWaylandBuffer {
    BtrcWaylandWindow *window;
    BtrcWaylandBuffer *next;
    uint32_t object;
    int width;
    int height;
    void *memory;
    size_t size;
    bool busy;
    bool popup;
};

struct BtrcWaylandOutput {
    BtrcWaylandDisplay *display;
    BtrcWaylandOutput *next;
    uint32_t name;
    uint32_t object;
    uint32_t version;
    int scale;
    int pendingScale;
    int refreshMhz;
    int pendingRefreshMhz;
    uint32_t colorOutput;
    uint32_t imageDesc;
    uint32_t imageDescInfo;
    double maxLuminance;
    double referenceLuminance;
    double pendingMaxLuminance;
    double pendingReferenceLuminance;
};

struct BtrcWaylandEntered {
    BtrcWaylandEntered *next;
    BtrcWaylandOutput *output;
};

struct BtrcWaylandExport {
    BtrcWaylandWindow *window;
    BtrcWaylandExport *next;
    uint32_t object;
    char *identifier;
};

struct BtrcWaylandQueuedEvent {
    BtrcWaylandQueuedEvent *next;
    BtrcShimEvent value;
};

static bool redraw(BtrcWaylandWindow *window);
static const BtrcWaylandOutput *windowPrimaryOutput(const BtrcWaylandWindow *w);
static double outputHeadroom(const BtrcWaylandOutput *out);

bool btrcWaylandQueueEvent(BtrcWaylandDisplay *d, BtrcShimEvent event) {
    pthread_mutex_lock(&d->queueLock);
    bool (*filter)(const BtrcShimEvent *) = d->queueFilter;
    pthread_mutex_unlock(&d->queueLock);
    if (filter && !filter(&event)) { return true; }
    if (event.type == BTRC_SHIM_EVENT_CONTROL_TEXT_CHANGED && d->accessibilityChanged) { d->accessibilityChanged(); }
    if (event.type != BTRC_SHIM_EVENT_USER && event.type != BTRC_SHIM_EVENT_WINDOW_EXPOSED) { ++d->arrivals; }
    if (d->modalFilter) {
        bool consumed = false;
        if (!d->modalFilter(d->modal, &event, &consumed)) { d->failed = true; return false; }
        if (consumed) { return true; }
    }
    if (d->routeInput && event.window && (event.type < BTRC_SHIM_EVENT_CONTROL_ACTIVATED || event.type == BTRC_SHIM_EVENT_TOUCH)) {
        bool handled = false;
        if (!d->routeInput(d, &event, &handled)) { d->failed = true; return false; }
        if (handled) { return true; }
    }
    char *copy = NULL;
    if (event.text) {
        copy = strdup(event.text);
        if (!copy) { d->failed = true; return false; }
    }
    pthread_mutex_lock(&d->queueLock);
    if (event.type == BTRC_SHIM_EVENT_MOUSE_MOTION && d->last && d->last->value.type == event.type && d->last->value.window == event.window) {
        d->last->value.x = event.x;
        d->last->value.y = event.y;
        pthread_mutex_unlock(&d->queueLock);
        free(copy);
        return true;
    }
    /* Held-pointer movement is a distance, so what is still queued adds up. */
    if (event.type == BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE && d->last && d->last->value.type == event.type && d->last->value.window == event.window) {
        d->last->value.x += event.x;
        d->last->value.y += event.y;
        d->last->value.timestampNs = monotonicTicksNS();
        pthread_mutex_unlock(&d->queueLock);
        free(copy);
        return true;
    }
    if (d->queueSize >= 65536) {
        pthread_mutex_unlock(&d->queueLock);
        free(copy);
        d->failed = true;
        return false;
    }
    BtrcWaylandQueuedEvent *item = calloc(1, sizeof(*item));
    if (!item) {
        pthread_mutex_unlock(&d->queueLock);
        free(copy);
        d->failed = true;
        return false;
    }
    item->value = event;
    if (item->value.timestampNs == 0ULL) { item->value.timestampNs = monotonicTicksNS(); }
    item->value.text = copy;
    if (d->last) { d->last->next = item; } else { d->first = item; }
    d->last = item;
    ++d->queueSize;
    pthread_mutex_unlock(&d->queueLock);
    return true;
}

bool btrcWaylandDisplayPushDirect(BtrcWaylandDisplay *d, const BtrcShimEvent *event, const char *text) {
    if (!d || !event) { return false; }
    pthread_mutex_lock(&d->queueLock);
    bool (*filter)(const BtrcShimEvent *) = d->queueFilter;
    pthread_mutex_unlock(&d->queueLock);
    if (filter && !filter(event)) { return false; }
    char *copy = NULL;
    if (text) {
        copy = strdup(text);
        if (!copy) { return false; }
    }
    pthread_mutex_lock(&d->queueLock);
    if (d->queueSize >= 16384) {
        pthread_mutex_unlock(&d->queueLock);
        free(copy);
        return false;
    }
    BtrcWaylandQueuedEvent *item = calloc(1, sizeof(*item));
    if (!item) {
        pthread_mutex_unlock(&d->queueLock);
        free(copy);
        return false;
    }
    item->value = *event;
    if (item->value.timestampNs == 0ULL) { item->value.timestampNs = monotonicTicksNS(); }
    item->value.text = copy;
    if (d->last) { d->last->next = item; } else { d->first = item; }
    d->last = item;
    ++d->queueSize;
    pthread_mutex_unlock(&d->queueLock);
    btrcWaylandDisplayWake(d);
    return true;
}

int btrcWaylandDisplayQueued(BtrcWaylandDisplay *d, unsigned int firstType, unsigned int lastType) {
    if (!d) { return 0; }
    int count = 0;
    pthread_mutex_lock(&d->queueLock);
    for (BtrcWaylandQueuedEvent *item = d->first; item; item = item->next) {
        if (item->value.type >= firstType && item->value.type <= lastType) { ++count; }
    }
    pthread_mutex_unlock(&d->queueLock);
    return count;
}

void btrcWaylandDisplayFlush(BtrcWaylandDisplay *d) {
    if (!d) { return; }
    pthread_mutex_lock(&d->queueLock);
    BtrcWaylandQueuedEvent *item = d->first;
    d->first = d->last = NULL;
    d->queueSize = 0;
    pthread_mutex_unlock(&d->queueLock);
    while (item) {
        BtrcWaylandQueuedEvent *next = item->next;
        free((char *)item->value.text);
        free(item);
        item = next;
    }
}

void btrcWaylandDisplayFilter(BtrcWaylandDisplay *d, bool (*accept)(const BtrcShimEvent *)) {
    if (!d) { return; }
    pthread_mutex_lock(&d->queueLock);
    d->queueFilter = accept;
    pthread_mutex_unlock(&d->queueLock);
}

bool btrcWaylandDisplayPop(BtrcWaylandDisplay *d, BtrcShimEvent *event) {
    if (!event) { return false; }
    pthread_mutex_lock(&d->queueLock);
    BtrcWaylandQueuedEvent *item = d->first;
    if (!item) { pthread_mutex_unlock(&d->queueLock); return false; }
    d->first = item->next;
    if (!d->first) { d->last = NULL; }
    --d->queueSize;
    pthread_mutex_unlock(&d->queueLock);
    free(d->lastText);
    d->lastText = (char *)item->value.text;
    *event = item->value;
    if (event->data2 == 1 && (event->type == BTRC_SHIM_EVENT_CONTROL_SCROLLBAR_CHANGED ||
        (event->type == BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED && event->data1 == BTRC_SHIM_SLIDER_ASSISTIVE_VALUE))) {
        d->accessibilityValuePending = false;
    }
    free(item);
    return true;
}

static bool windowEvent(BtrcWaylandWindow *w, unsigned type, int a, int b) {
    return btrcWaylandQueueEvent(w->display, (BtrcShimEvent){.type = type, .window = w->id, .data1 = a, .data2 = b});
}

bool btrcWaylandWindowModeChanged(BtrcWaylandWindow *w, int mode, bool on, int reason) {
    if (mode < 0 || mode >= (int)(sizeof(w->modes) / sizeof(w->modes[0]))) { return false; }
    w->modes[mode] = on;
    return btrcWaylandQueueEvent(w->display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED, .window = w->id,
        .data1 = mode, .data2 = reason, .down = on});
}

bool btrcWaylandWindowModeActive(const BtrcWaylandWindow *w, int mode) {
    return mode >= 0 && mode < (int)(sizeof(w->modes) / sizeof(w->modes[0])) && w->modes[mode];
}

bool btrcWaylandWindowSupportsMode(const BtrcWaylandWindow *w, int mode) {
    const BtrcWaylandDisplay *d = w->display;
    switch (mode) {
    case BTRC_SHIM_WINDOW_MODE_FULL_SCREEN: return !w->fullscreenUnavailable;
    case BTRC_SHIM_WINDOW_MODE_POINTER_LOCK: return d->pointerConstraints && d->relativePointerManager;
    case BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB: return d->shortcutsInhibitManager != 0;
    default: return false;
    }
}

static void forgetFullscreenSync(BtrcWaylandWindow *w) {
    if (w->fullscreenSync) { btrcWaylandRetire(w->display->wire, w->fullscreenSync); }
    w->fullscreenSync = 0;
    w->fullscreenSettling = false;
}

/* The compositor kept the state it had: a request for on is refused, and one
 * for off, which the contract gives no answer for, is dropped. */
static bool fullscreenKept(BtrcWaylandWindow *w) {
    forgetFullscreenSync(w);
    if (!w->fullscreenAsked) { return true; }
    w->fullscreenAsked = false;
    return !w->fullscreenWanted || w->modes[BTRC_SHIM_WINDOW_MODE_FULL_SCREEN] ||
        btrcWaylandWindowModeChanged(w, BTRC_SHIM_WINDOW_MODE_FULL_SCREEN, false, BTRC_SHIM_WINDOW_MODE_REFUSED);
}

static bool fullscreenSeen(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    if (opcode) { return false; }
    (void)btrcWaylandUint(event);
    BtrcWaylandWindow *w = owner;
    btrcWaylandRetire(event->wire, id);
    if (w->fullscreenSync != id) { return true; }
    w->fullscreenSync = 0;
    if (w->fullscreenSettling) { return fullscreenKept(w); }
    w->fullscreenSettling = true;
    w->fullscreenSync = btrcWaylandObject(event->wire, "wl_callback", w, fullscreenSeen, 0);
    return w->fullscreenSync && btrcWaylandSend(event->wire, 1, 0, "u", w->fullscreenSync);
}

/* xdg_toplevel.set_fullscreen on whichever output the compositor picks, or
 * unset_fullscreen. The compositor answers with a configure, and the states
 * of that configure are the truth. When it answers is up to it, so two
 * wl_display.sync rounds follow the request:
 *   - Until the first is done the compositor may not have read the request,
 *     so a configure without the change decides nothing; one with it
 *     confirms the request.
 *   - After that, a configure without the change declines the request.
 *   - When the second is done and still no configure decided, the
 *     compositor has kept the window as it was (some send their answer
 *     before the first callback, some send none), and the request is
 *     declined. A compositor that changes the state later still has the
 *     change reported, as USER.
 * A hidden window keeps the request for btrcWaylandWindowShow, because
 * unmapping discards a toplevel's states. */
static void requestFullscreen(BtrcWaylandWindow *w, bool on) {
    if (on == (w->fullscreenAsked ? w->fullscreenWanted : w->modes[BTRC_SHIM_WINDOW_MODE_FULL_SCREEN])) { return; }
    BtrcWaylandWire *wire = w->display->wire;
    w->fullscreenAsked = true;
    w->fullscreenWanted = on;
    if (!w->visible) { return; }
    forgetFullscreenSync(w);
    w->fullscreenSync = btrcWaylandObject(wire, "wl_callback", w, fullscreenSeen, 0);
    if (!w->fullscreenSync || !(on ? btrcWaylandSend(wire, w->toplevel, 11, "u", 0u) : btrcWaylandSend(wire, w->toplevel, 12, "")) ||
        !btrcWaylandSend(wire, 1, 0, "u", w->fullscreenSync)) { w->display->failed = true; }
}

/* Take the full-screen state of the configure being acknowledged. Any change
 * while a request waits goes the way the program asked, at the time or just
 * before; any other is the compositor's or the person's. */
static bool applyFullscreen(BtrcWaylandWindow *w) {
    bool now = w->configuredFullscreen;
    if (now != w->modes[BTRC_SHIM_WINDOW_MODE_FULL_SCREEN]) {
        bool asked = w->fullscreenAsked;
        if (asked && w->fullscreenWanted == now) {
            w->fullscreenAsked = false;
            forgetFullscreenSync(w);
        }
        return btrcWaylandWindowModeChanged(w, BTRC_SHIM_WINDOW_MODE_FULL_SCREEN, now,
                                            asked ? BTRC_SHIM_WINDOW_MODE_REQUESTED : BTRC_SHIM_WINDOW_MODE_USER);
    }
    /* Unchanged: only a configure sent after the compositor read the request
     * declines it. Without a sync (a request sent at show) every one is. */
    if (!w->fullscreenAsked || (w->fullscreenSync && !w->fullscreenSettling)) { return true; }
    return fullscreenKept(w);
}

void btrcWaylandWindowRequestMode(BtrcWaylandWindow *w, int mode, bool on) {
    if (mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN) { requestFullscreen(w, on); }
    else if (mode == BTRC_SHIM_WINDOW_MODE_POINTER_LOCK || mode == BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB) {
        btrcWaylandSeatRequestMode(w, mode, on);
    }
}

static int scaledPixels(const BtrcWaylandWindow *w, int logical) {
    if (!w || logical <= 0) { return 0; }
    if (w->fractionalScale120 > 0u && w->viewport != 0u) {
        uint64_t px = ((uint64_t)logical * (uint64_t)w->fractionalScale120 + 60ULL) / 120ULL;
        if (px == 0ULL) { px = 1ULL; }
        if (px > (uint64_t)INT_MAX) { px = (uint64_t)INT_MAX; }
        return (int)px;
    }
    return logical * w->scale;
}

static bool dimensions(int width, int height, int scale) {
    return width > 0 && height > 0 && scale > 0 &&
           width <= INT_MAX / 4 / scale && height <= INT_MAX / (width * scale * 4) / scale;
}

static void destroyRequest(BtrcWaylandWire *wire, uint32_t object, unsigned opcode) {
    if (!object) { return; }
    btrcWaylandSend(wire, object, opcode, "");
    btrcWaylandRetire(wire, object);
}

static void freeBuffer(BtrcWaylandBuffer *b) {
    destroyRequest(b->window->display->wire, b->object, 0);
    munmap(b->memory, b->size);
    free(b);
}

static void discardOldBuffers(BtrcWaylandWindow *w) {
    int wantW = scaledPixels(w, w->width);
    int wantH = scaledPixels(w, w->height) + scaledPixels(w, w->barHeight);
    BtrcWaylandBuffer **where = &w->buffers;
    while (*where) {
        BtrcWaylandBuffer *b = *where;
        if (!b->busy && (b->width != wantW || b->height != wantH)) {
            *where = b->next;
            freeBuffer(b);
        } else { where = &b->next; }
    }
}

static bool changeSize(BtrcWaylandWindow *w, int width, int height, int scale) {
    if (height > INT_MAX - w->barHeight || !dimensions(width, height + w->barHeight, scale) || height <= 0) { return false; }
    bool resized = w->width != width || w->height != height;
    bool scaled = w->scale != scale;
    if (!resized && !scaled) { return true; }
    w->width = width;
    w->height = height;
    w->scale = scale;
    free(w->pixels);
    w->pixels = NULL;
    w->dirty = true;
    discardOldBuffers(w);
    if (scaled) {
        for (BtrcWaylandGPUView *view = w->gpuViews; view; view = view->next) {
            if (!btrcWaylandSend(w->display->wire, view->surface, 8, "i", scale)) { return false; }
        }
        /* A cursor that could not be built again keeps its old pixels. */
        (void)btrcWaylandWindowCursorRescale(w);
    }
    int pxW = scaledPixels(w, width);
    int pxH = scaledPixels(w, height);
    if (scaled && !windowEvent(w, BTRC_SHIM_EVENT_WINDOW_DISPLAY_SCALE_CHANGED, scale, 0)) { return false; }
    if (resized && !windowEvent(w, BTRC_SHIM_EVENT_WINDOW_RESIZED, width, height)) { return false; }
    return windowEvent(w, BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED, pxW, pxH);
}

static bool outputScale(BtrcWaylandWindow *w) {
    int scale = w->preferredScale;
    if (w->fractionalScale120 > 0u) {
        scale = (int)((w->fractionalScale120 + 119u) / 120u);
        if (scale < 1) { scale = 1; }
    }
    if (!scale) {
        scale = 1;
        for (BtrcWaylandEntered *e = w->entered; e; e = e->next) {
            if (e->output->scale > scale) { scale = e->output->scale; }
        }
    }
    if (w->display->compositorVersion < 3 && w->fractionalScale120 == 0u) { scale = 1; }
    return changeSize(w, w->width, w->height, scale) && redraw(w);
}

static bool fractionalScaleEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)object;
    BtrcWaylandWindow *w = owner;
    if (opcode != 0u) { return false; }
    uint32_t scale120 = btrcWaylandUint(event);
    if (!event->valid || scale120 == 0u) { return true; }
    if (w->fractionalScale120 == scale120) { return true; }
    int prevScale = w->scale;
    int oldPxW = scaledPixels(w, w->width);
    int oldPxH = scaledPixels(w, w->height);
    uint32_t oldEffective120 = w->fractionalScale120 > 0u ? w->fractionalScale120 : (uint32_t)(prevScale * 120);
    w->fractionalScale120 = scale120;
    int nextScale = (int)((scale120 + 119u) / 120u);
    if (nextScale < 1) { nextScale = 1; }
    if (nextScale != prevScale) {
        return changeSize(w, w->width, w->height, nextScale) && redraw(w);
    }
    int pxW = scaledPixels(w, w->width);
    int pxH = scaledPixels(w, w->height);
    if (scale120 == oldEffective120 && pxW == oldPxW && pxH == oldPxH) {
        return true;
    }
    free(w->pixels);
    w->pixels = NULL;
    w->dirty = true;
    discardOldBuffers(w);
    if (!windowEvent(w, BTRC_SHIM_EVENT_WINDOW_DISPLAY_SCALE_CHANGED, nextScale, (int)scale120)) { return false; }
    if (!windowEvent(w, BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED, pxW, pxH)) { return false; }
    return redraw(w);
}

BtrcWaylandWindow *btrcWaylandSurfaceWindow(BtrcWaylandDisplay *d, uint32_t surface) {
    for (BtrcWaylandWindow *w = d->windows; w; w = w->next) {
        if (w->surface == surface || btrcWaylandMenuSurface(w, surface)) { return w; }
    }
    return NULL;
}

static bool surfaceEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)object;
    BtrcWaylandWindow *w = owner;
    if (opcode == 2) {
        w->preferredScale = btrcWaylandInt(event);
        return w->preferredScale > 0 && outputScale(w);
    }
    if (opcode == 3) { (void)btrcWaylandUint(event); return true; }
    if (opcode > 1) { return false; }
    uint32_t output = btrcWaylandUint(event);
    BtrcWaylandEntered **where = &w->entered;
    while (*where && (*where)->output->object != output) { where = &(*where)->next; }
    if (*where && opcode == 1) {
        BtrcWaylandEntered *old = *where;
        *where = old->next;
        free(old);
    } else if (!*where && opcode == 0) {
        for (BtrcWaylandOutput *out = w->display->outputs; out; out = out->next) {
            if (out->object != output) { continue; }
            BtrcWaylandEntered *added = calloc(1, sizeof(*added));
            if (!added) { return false; }
            added->output = out;
            *where = added;
            break;
        }
    }
    w->edrHeadroom = outputHeadroom(windowPrimaryOutput(w));
    BtrcShimEvent ev = {.type = BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED, .window = w->id};
    (void)btrcWaylandQueueEvent(w->display, ev);
    return outputScale(w);
}

static bool outputEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)object;
    BtrcWaylandOutput *out = owner;
    switch (opcode) {
    case 0:
        for (unsigned i = 0; i < 5; i++) { (void)btrcWaylandInt(event); }
        (void)btrcWaylandString(event);
        (void)btrcWaylandString(event);
        (void)btrcWaylandInt(event);
        return true;
    case 1: {
        uint32_t flags = btrcWaylandUint(event);
        (void)btrcWaylandInt(event);
        (void)btrcWaylandInt(event);
        int32_t refresh = btrcWaylandInt(event);
        if ((flags & 1u) != 0u && refresh > 0) { out->pendingRefreshMhz = refresh; }
        return true;
    }
    case 2:
        if (out->scale != out->pendingScale || out->refreshMhz != out->pendingRefreshMhz) {
            bool scaleChanged = out->scale != out->pendingScale;
            out->scale = out->pendingScale;
            out->refreshMhz = out->pendingRefreshMhz;
            for (BtrcWaylandWindow *w = out->display->windows; w; w = w->next) {
                if (scaleChanged && !outputScale(w)) { return false; }
                BtrcShimEvent ev = {.type = BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED, .window = w->id};
                (void)btrcWaylandQueueEvent(out->display, ev);
            }
        }
        return true;
    case 3: out->pendingScale = btrcWaylandInt(event); return out->pendingScale > 0;
    case 4:
    case 5: (void)btrcWaylandString(event); return true;
    default: return false;
    }
}

static bool shellEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)owner;
    return opcode == 0 && btrcWaylandSend(event->wire, object, 3, "u", btrcWaylandUint(event));
}

static bool shmEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)owner;
    (void)object;
    if (opcode != 0) { return false; }
    (void)btrcWaylandUint(event); /* ARGB8888 and XRGB8888 are mandatory. */
    return true;
}

static bool queryOutputImageDescription(BtrcWaylandOutput *out);

static bool colorManagerEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)owner;
    (void)object;
    switch (opcode) {
    case 0: /* supported_intent */
    case 1: /* supported_feature */
    case 2: /* supported_tf_named */
    case 3: /* supported_primaries_named */
        (void)btrcWaylandUint(event);
        return true;
    case 4: /* done */
        return true;
    default:
        return false;
    }
}

static bool imageDescInfoEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    BtrcWaylandOutput *out = owner;
    switch (opcode) {
    case 0: { /* done (destructor) */
        if (out->imageDescInfo == object) { out->imageDescInfo = 0; }
        btrcWaylandRetire(event->wire, object);
        if (out->imageDesc) {
            destroyRequest(event->wire, out->imageDesc, 0);
            out->imageDesc = 0;
        }
        bool changed = out->maxLuminance != out->pendingMaxLuminance ||
                       out->referenceLuminance != out->pendingReferenceLuminance;
        out->maxLuminance = out->pendingMaxLuminance;
        out->referenceLuminance = out->pendingReferenceLuminance;
        for (BtrcWaylandWindow *w = out->display->windows; w; w = w->next) {
            const BtrcWaylandOutput *primary = windowPrimaryOutput(w);
            if (primary == out) {
                w->edrHeadroom = outputHeadroom(out);
                if (changed) {
                    BtrcShimEvent ev = {.type = BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED, .window = w->id};
                    (void)btrcWaylandQueueEvent(out->display, ev);
                }
            }
        }
        return true;
    }
    case 1: { /* icc_file(fd icc, uint icc_size) */
        int fd = btrcWaylandFd(event);
        (void)btrcWaylandUint(event);
        if (fd >= 0) { close(fd); }
        return true;
    }
    case 2: /* primaries(8 ints) */
    case 7: /* target_primaries(8 ints) */
        for (unsigned i = 0; i < 8; i++) { (void)btrcWaylandInt(event); }
        return true;
    case 3: /* primaries_named */
    case 4: /* tf_power */
    case 5: /* tf_named */
    case 9: /* target_max_cll */
    case 10: /* target_max_fall */
        (void)btrcWaylandUint(event);
        return true;
    case 6: { /* luminances(uint min_lum, uint max_lum, uint reference_lum) */
        (void)btrcWaylandUint(event);
        uint32_t maxLum = btrcWaylandUint(event);
        uint32_t refLum = btrcWaylandUint(event);
        out->pendingMaxLuminance = (double)maxLum;
        out->pendingReferenceLuminance = (double)refLum;
        return true;
    }
    case 8: /* target_luminance(uint min_lum, uint max_lum) */
        (void)btrcWaylandUint(event);
        (void)btrcWaylandUint(event);
        return true;
    default:
        return false;
    }
}

static bool imageDescEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    BtrcWaylandOutput *out = owner;
    switch (opcode) {
    case 0: /* failed(uint cause, string msg) */
        (void)btrcWaylandUint(event);
        (void)btrcWaylandString(event);
        if (out->imageDesc == object) {
            out->imageDesc = 0;
            out->maxLuminance = 0.0;
            out->referenceLuminance = 0.0;
        }
        destroyRequest(event->wire, object, 0);
        return true;
    case 1: /* ready(uint identity) */
    case 2: /* ready2(uint identity_hi, uint identity_lo) */
        (void)btrcWaylandUint(event);
        if (opcode == 2) { (void)btrcWaylandUint(event); }
        if (out->imageDesc != object) {
            destroyRequest(event->wire, object, 0);
            return true;
        }
        out->pendingMaxLuminance = 0.0;
        out->pendingReferenceLuminance = 0.0;
        if (out->imageDescInfo) {
            btrcWaylandRetire(event->wire, out->imageDescInfo);
            out->imageDescInfo = 0;
        }
        /* Opcode 1 (icc_file) carries a file descriptor. */
        out->imageDescInfo = btrcWaylandObject(event->wire, "wp_image_description_info_v1", out, imageDescInfoEvent, 1u << 1);
        if (!out->imageDescInfo) { return false; }
        if (!btrcWaylandSend(event->wire, object, 1, "u", out->imageDescInfo)) {
            btrcWaylandRetire(event->wire, out->imageDescInfo);
            out->imageDescInfo = 0;
            return false;
        }
        return true;
    default:
        return false;
    }
}

static bool queryOutputImageDescription(BtrcWaylandOutput *out) {
    if (!out || !out->display || !out->colorOutput) { return true; }
    BtrcWaylandWire *wire = out->display->wire;
    if (out->imageDescInfo) {
        btrcWaylandRetire(wire, out->imageDescInfo);
        out->imageDescInfo = 0;
    }
    if (out->imageDesc) {
        destroyRequest(wire, out->imageDesc, 0);
        out->imageDesc = 0;
    }
    out->imageDesc = btrcWaylandObject(wire, "wp_image_description_v1", out, imageDescEvent, 0);
    if (!out->imageDesc) { return false; }
    if (!btrcWaylandSend(wire, out->colorOutput, 1, "u", out->imageDesc)) {
        btrcWaylandRetire(wire, out->imageDesc);
        out->imageDesc = 0;
        return false;
    }
    return true;
}

static bool colorOutputEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)object;
    (void)event;
    BtrcWaylandOutput *out = owner;
    if (opcode == 0) { /* image_description_changed */
        return queryOutputImageDescription(out);
    }
    return false;
}

static bool bindColorOutput(BtrcWaylandOutput *out) {
    if (!out || !out->display || !out->display->colorManager || !out->object || out->colorOutput) { return true; }
    BtrcWaylandWire *wire = out->display->wire;
    out->colorOutput = btrcWaylandObject(wire, "wp_color_management_output_v1", out, colorOutputEvent, 0);
    if (!out->colorOutput) { return false; }
    if (!btrcWaylandSend(wire, out->display->colorManager, 1, "uu", out->colorOutput, out->object)) {
        btrcWaylandRetire(wire, out->colorOutput);
        out->colorOutput = 0;
        return false;
    }
    return queryOutputImageDescription(out);
}

static uint32_t bindGlobal(BtrcWaylandDisplay *d, uint32_t name, const char *interface, uint32_t version, void *owner, BtrcWaylandDispatch dispatch) {
    uint32_t id = btrcWaylandObject(d->wire, interface, owner, dispatch, 0);
    return id && btrcWaylandSend(d->wire, d->registry, 0, "usuu", name, interface, version, id) ? id : 0;
}

static void removeOutput(BtrcWaylandDisplay *d, uint32_t name) {
    BtrcWaylandOutput **where = &d->outputs;
    while (*where && (*where)->name != name) { where = &(*where)->next; }
    if (!*where) { return; }
    BtrcWaylandOutput *out = *where;
    *where = out->next;
    for (BtrcWaylandWindow *w = d->windows; w; w = w->next) {
        BtrcWaylandEntered **at = &w->entered;
        while (*at && (*at)->output != out) { at = &(*at)->next; }
        if (*at) {
            BtrcWaylandEntered *old = *at;
            *at = old->next;
            free(old);
            if (!outputScale(w)) { d->failed = true; }
        }
    }
    if (out->imageDescInfo) { btrcWaylandRetire(d->wire, out->imageDescInfo); }
    if (out->imageDesc) { destroyRequest(d->wire, out->imageDesc, 0); }
    if (out->colorOutput) { destroyRequest(d->wire, out->colorOutput, 0); }
    if (out->version >= 3) { destroyRequest(d->wire, out->object, 0); }
    else { btrcWaylandRetire(d->wire, out->object); }
    free(out);
}

/* ext_background_effect_manager_v1.capabilities: which effects it applies now. */
static bool effectManagerEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)id;
    BtrcWaylandDisplay *d = owner;
    if (opcode != 0) { return false; }
    d->effectCapabilities = btrcWaylandUint(event);
    return event->valid;
}

static bool registryEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)id;
    BtrcWaylandDisplay *d = owner;
    uint32_t name = btrcWaylandUint(event);
    if (opcode == 1) {
        if (name == d->gesturesName) {
            uint32_t manager=d->gestures;
            d->gestures=d->gesturesName=0;
            if (!btrcWaylandBindGestures(d)) return false;
            if (d->gestureVersion>=2) destroyRequest(d->wire,manager,2);
            else btrcWaylandRetire(d->wire,manager);
        }
        if (name == d->dialogManagerName) { d->dialogManagerName = 0; }
        if (name == d->effectManagerName) {
            destroyRequest(d->wire, d->effectManager, 0);
            d->effectManager = d->effectManagerName = d->effectCapabilities = 0;
        }
        if (name == d->blurManagerName) {
            btrcWaylandRetire(d->wire, d->blurManager);
            d->blurManager = d->blurManagerName = 0;
        }
        if (name == d->subcompositorName) { d->subcompositorName = 0; }
        for (int i = 0; i < 2; ++i) {
            if (name == d->exporterName[i]) {
                d->exporterName[i] = 0;
                destroyRequest(d->wire, d->exporter[i], 0);
                d->exporter[i] = 0;
            }
        }
        removeOutput(d, name);
        btrcWaylandSeatRemove(d, name);
        return true;
    }
    if (opcode) { return false; }
    const char *interface = btrcWaylandString(event);
    uint32_t version = btrcWaylandUint(event);
    if (!event->valid || !version) { return false; }
    if (!strcmp(interface, "wl_compositor") && !d->compositor) {
        d->compositorVersion = version < 6 ? version : 6;
        return (d->compositor = bindGlobal(d, name, "wl_compositor", d->compositorVersion, d, NULL)) != 0;
    }
    if (!strcmp(interface, "zxdg_exporter_v2")) { d->exporterName[1] = name; return true; }
    if (!strcmp(interface, "zxdg_exporter_v1")) { d->exporterName[0] = name; return true; }
    if (!strcmp(interface, "wl_subcompositor")) { d->subcompositorName = name; return true; }
    if (!strcmp(interface, "wl_shm") && !d->shm) {
        return (d->shm = bindGlobal(d, name, "wl_shm", 1, d, shmEvent)) != 0;
    }
    if (!strcmp(interface, "xdg_wm_dialog_v1")) { d->dialogManagerName = name; return true; }
    if (!strcmp(interface, "wp_cursor_shape_manager_v1") && !d->cursorManager) {
        return (d->cursorManager = bindGlobal(d, name, "wp_cursor_shape_manager_v1", 1, d, NULL)) != 0;
    }
    if (!strcmp(interface, "wp_fractional_scale_manager_v1") && !d->fractionalScaleManager) {
        return (d->fractionalScaleManager = bindGlobal(d, name, "wp_fractional_scale_manager_v1", 1, d, NULL)) != 0;
    }
    if (!strcmp(interface, "wp_viewporter") && !d->viewporter) {
        return (d->viewporter = bindGlobal(d, name, "wp_viewporter", 1, d, NULL)) != 0;
    }
    if (!strcmp(interface, "zwp_pointer_constraints_v1") && !d->pointerConstraints) {
        return (d->pointerConstraints = bindGlobal(d, name, "zwp_pointer_constraints_v1", 1, d, NULL)) != 0;
    }
    if (!strcmp(interface, "zwp_relative_pointer_manager_v1") && !d->relativePointerManager) {
        return (d->relativePointerManager = bindGlobal(d, name, "zwp_relative_pointer_manager_v1", 1, d, NULL)) != 0;
    }
    if (!strcmp(interface, "zwp_keyboard_shortcuts_inhibit_manager_v1") && !d->shortcutsInhibitManager) {
        return (d->shortcutsInhibitManager = bindGlobal(d, name, "zwp_keyboard_shortcuts_inhibit_manager_v1", 1, d, NULL)) != 0;
    }
    if (!strcmp(interface,"zwp_pointer_gestures_v1") && !d->gestures) {
        d->gestureVersion = version < 3 ? version : 3;
        d->gesturesName = name;
        d->gestures = bindGlobal(d,name,interface,d->gestureVersion,d,NULL);
        return d->gestures && btrcWaylandBindGestures(d);
    }
    if (!strcmp(interface, "zwp_text_input_manager_v3") && !d->textManager) {
        d->textManager = bindGlobal(d, name, "zwp_text_input_manager_v3", 1, d, NULL);
        return d->textManager && btrcWaylandBindTextInputs(d);
    }
    if (!strcmp(interface, "wl_data_device_manager") && !d->dataManager) {
        d->dataVersion = version < 3 ? version : 3;
        d->dataManager = bindGlobal(d, name, "wl_data_device_manager", d->dataVersion, d, NULL);
        return d->dataManager && btrcWaylandBindClipboards(d);
    }
    if (!strcmp(interface, "xdg_wm_base") && !d->shell) {
        return (d->shell = bindGlobal(d, name, "xdg_wm_base", version < 6 ? version : 6, d, shellEvent)) != 0;
    }
    if (!strcmp(interface, "wl_output")) {
        BtrcWaylandOutput *out = calloc(1, sizeof(*out));
        if (!out) { return false; }
        out->display = d;
        out->name = name;
        out->version = version < 4 ? version : 4;
        out->scale = out->pendingScale = 1;
        out->object = bindGlobal(d, name, "wl_output", out->version, out, outputEvent);
        out->next = d->outputs;
        d->outputs = out;
        return out->object != 0 && bindColorOutput(out);
    }
    if (!strcmp(interface, "wp_color_manager_v1") && !d->colorManager) {
        d->colorManager = bindGlobal(d, name, interface, 1, d, colorManagerEvent);
        if (!d->colorManager) { return false; }
        for (BtrcWaylandOutput *out = d->outputs; out; out = out->next) {
            if (!bindColorOutput(out)) { return false; }
        }
        return true;
    }
    if (!strcmp(interface, "wl_seat")) { return btrcWaylandSeatBind(d, name, version); }
    if (!strcmp(interface, "ext_background_effect_manager_v1") && !d->effectManager) {
        d->effectManagerName = name;
        return (d->effectManager = bindGlobal(d, name, interface, 1, d, effectManagerEvent)) != 0;
    }
    if (!strcmp(interface, "org_kde_kwin_blur_manager") && !d->blurManager) {
        d->blurManagerName = name;
        return (d->blurManager = bindGlobal(d, name, interface, 1, d, NULL)) != 0;
    }
    return true;
}

int btrcWaylandDisplayBlur(const BtrcWaylandDisplay *d) {
    if (!d) { return 0; }
    if (d->effectManager && (d->effectCapabilities & 1u)) { return 2; }
    return d->blurManager ? 1 : 0;
}

/* Drops the window's blur object; the next commit removes the blur. */
static void releaseBlur(BtrcWaylandWindow *w) {
    BtrcWaylandDisplay *d = w->display;
    destroyRequest(d->wire, w->backgroundEffect, 0);
    /* KWin keeps a released blur until the manager unsets it. */
    if (w->blur && d->blurManager) { btrcWaylandSend(d->wire, d->blurManager, 1, "u", w->surface); }
    destroyRequest(d->wire, w->blur, 2);
    w->backgroundEffect = w->blur = 0;
    free(w->blurRectangles);
    w->blurRectangles = NULL;
    w->blurCount = 0;
}

bool btrcWaylandWindowSetBlur(BtrcWaylandWindow *w, const int *rectangles, size_t count) {
    BtrcWaylandDisplay *d = w->display;
    BtrcWaylandWire *wire = d->wire;
    int protocol = btrcWaylandDisplayBlur(d);
    if (count == w->blurCount && (count == 0 || !memcmp(rectangles, w->blurRectangles, count * 4 * sizeof *rectangles))) { return true; }
    if (count == 0) {
        releaseBlur(w);
        return btrcWaylandSend(wire, w->surface, 6, "");
    }
    if (!protocol || count > SIZE_MAX / (4 * sizeof *rectangles)) { return false; }
    int *kept = malloc(count * 4 * sizeof *kept);
    if (!kept) { return false; }
    memcpy(kept, rectangles, count * 4 * sizeof *kept);
    /* The region is in the surface's points, below the title bar this client draws. */
    uint32_t region = btrcWaylandObject(wire, "wl_region", NULL, NULL, 0);
    bool ok = region && btrcWaylandSend(wire, d->compositor, 1, "u", region);
    for (size_t i = 0; ok && i < count; i++) {
        const int *r = rectangles + i * 4;
        ok = btrcWaylandSend(wire, region, 1, "iiii", r[0], r[1] + w->barHeight, r[2], r[3]);
    }
    if (ok && protocol == 2) {
        if (w->blur) { destroyRequest(wire, w->blur, 2); w->blur = 0; }
        if (!w->backgroundEffect) {
            w->backgroundEffect = btrcWaylandObject(wire, "ext_background_effect_surface_v1", NULL, NULL, 0);
            ok = w->backgroundEffect && btrcWaylandSend(wire, d->effectManager, 1, "uu", w->backgroundEffect, w->surface);
        }
        ok = ok && btrcWaylandSend(wire, w->backgroundEffect, 1, "u", region);
    } else if (ok) {
        if (w->backgroundEffect) { destroyRequest(wire, w->backgroundEffect, 0); w->backgroundEffect = 0; }
        if (!w->blur) {
            w->blur = btrcWaylandObject(wire, "org_kde_kwin_blur", NULL, NULL, 0);
            ok = w->blur && btrcWaylandSend(wire, d->blurManager, 0, "uu", w->blur, w->surface);
        }
        ok = ok && btrcWaylandSend(wire, w->blur, 1, "u", region) && btrcWaylandSend(wire, w->blur, 0, "");
    }
    if (region) { destroyRequest(wire, region, 0); }
    ok = ok && btrcWaylandSend(wire, w->surface, 6, "");
    free(w->blurRectangles);
    w->blurRectangles = ok ? kept : NULL;
    w->blurCount = ok ? count : 0;
    if (!ok) { free(kept); }
    return ok;
}

BtrcWaylandDisplay *btrcWaylandDisplayOpen(void) {
    BtrcWaylandDisplay *d = calloc(1, sizeof(*d));
    if (!d) { return NULL; }
    if (pthread_mutex_init(&d->queueLock, NULL) != 0) { free(d); return NULL; }
    d->wire = btrcWaylandConnect();
    if (!d->wire) { pthread_mutex_destroy(&d->queueLock); free(d); return NULL; }
    d->registry = btrcWaylandObject(d->wire, "wl_registry", d, registryEvent, 0);
    if (!d->registry || !btrcWaylandSend(d->wire, 1, 1, "u", d->registry) || !btrcWaylandRoundtrip(d->wire, 5000) ||
        !d->compositor || !d->shm || !d->shell || !btrcWaylandRoundtrip(d->wire, 5000) ||
        (d->colorManager && !btrcWaylandRoundtrip(d->wire, 5000))) {
        btrcWaylandDisplayClose(d);
        errno = EPROTO;
        return NULL;
    }
    return d;
}

int btrcWaylandDisplayPoll(BtrcWaylandDisplay *d, int timeout) {
    if (d->failed) { return -1; }
    /* Modal, clipboard and normal event loops all poll this display. An
     * assistive action can complete the caller's wait without a queued event. */
    int dispatched = 0;
    if (d->accessibilityService) { d->wire->accessibility = d->accessibilityService(&dispatched, &timeout); }
    int result = btrcWaylandPoll(d->wire, btrcWaylandRepeatTimeout(d, dispatched ? 0 : timeout));
    if (result < 0) { return -1; }
    if (result == 2 && !btrcWaylandQueueEvent(d, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_USER})) { return -1; }
    btrcWaylandClipboardTransfers(d);
    int repeated = btrcWaylandSendRepeats(d);
    if (repeated < 0) { return repeated; }
    if (result) { return result; }
    return repeated ? repeated : dispatched;
}

bool btrcWaylandDisplayWake(BtrcWaylandDisplay *d) { return btrcWaylandWake(d->wire); }

const char *btrcWaylandDisplayError(BtrcWaylandDisplay *d) {
    return d->failed ? "Wayland window or event allocation failed" : btrcWaylandError(d->wire);
}

static bool bufferEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)id;
    (void)event;
    if (opcode) { return false; }
    BtrcWaylandBuffer *buffer = owner;
    BtrcWaylandWindow *w = buffer->window;
    buffer->busy = false;
    if (buffer->popup) { return true; }
    discardOldBuffers(w);
    return redraw(w);
}

static BtrcWaylandBuffer *newBuffer(BtrcWaylandWindow *w, int width, int height) {
    int size = width * height * 4;
    int fd = memfd_create("btrc-wayland-buffer", MFD_CLOEXEC);
    if (fd < 0) { return NULL; }
    void *memory = MAP_FAILED;
    if (ftruncate(fd, size) == 0) { memory = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0); }
    BtrcWaylandBuffer *b = memory != MAP_FAILED ? calloc(1, sizeof(*b)) : NULL;
    BtrcWaylandWire *wire = w->display->wire;
    uint32_t pool = b ? btrcWaylandObject(wire, "wl_shm_pool", NULL, NULL, 0) : 0;
    bool made = pool && btrcWaylandSend(wire, w->display->shm, 0, "uhi", pool, fd, size);
    close(fd);
    if (made) {
        b->object = btrcWaylandObject(wire, "wl_buffer", b, bufferEvent, 0);
        made = b->object && btrcWaylandSend(wire, pool, 0, "uiiiiu", b->object, 0, width, height, width * 4, 0u);
        destroyRequest(wire, pool, 1);
    }
    if (!made) {
        if (memory != MAP_FAILED) { munmap(memory, (size_t)size); }
        free(b);
        return NULL;
    }
    b->window = w;
    b->width = width;
    b->height = height;
    b->memory = memory;
    b->size = (size_t)size;
    b->next = w->buffers;
    w->buffers = b;
    return b;
}

static bool requestDisplayFrame(BtrcWaylandWindow *w);

static unsigned long long monotonicTicksNS(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (unsigned long long)now.tv_sec * 1000000000ULL + (unsigned long long)now.tv_nsec;
}

static bool displayFrameEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    if (opcode) { return false; }
    (void)btrcWaylandUint(event);
    BtrcWaylandWindow *w = owner;
    btrcWaylandRetire(event->wire, id);
    if (w->displayFrameCallback == id) { w->displayFrameCallback = 0; }
    if (!w->displayFrameActive || !w->visible) { return true; }
    unsigned long long nowNs = monotonicTicksNS();
    int refreshMhz = btrcWaylandWindowRefreshRateMillihertz(w);
    unsigned long long periodNs = refreshMhz > 0 ? (1000000000000ULL / (unsigned long long)refreshMhz) : 16666667ULL;
    double scale = btrcWaylandWindowPixelDensity(w);
    w->displayFrameSeq += 1ULL;
    BtrcShimEvent frameEv = {
        .type = BTRC_SHIM_EVENT_DISPLAY_FRAME,
        .window = w->id,
        .frameTimestampNs = nowNs,
        .frameTargetTimestampNs = nowNs + periodNs,
        .frameRefreshRateMillihertz = refreshMhz,
        .frameDisplayScale = scale,
        .frameSequence = w->displayFrameSeq,
        .timestampNs = nowNs
    };
    if (!btrcWaylandQueueEvent(w->display, frameEv)) { return false; }
    return requestDisplayFrame(w);
}

static bool requestDisplayFrame(BtrcWaylandWindow *w) {
    if (!w || !w->displayFrameActive || !w->visible || !w->mapped || w->displayFrameCallback != 0u) { return true; }
    if (w->batchDepth > 0) {
        w->batchCommitPending = true;
        return true;
    }
    BtrcWaylandWire *wire = w->display->wire;
    w->displayFrameCallback = btrcWaylandObject(wire, "wl_callback", w, displayFrameEvent, 0);
    if (!w->displayFrameCallback) { return false; }
    /* Emit minimal damage before wl_surface.frame + commit so compositors always
     * schedule the next vblank callback even when only a GPU subsurface updated. */
    if (!btrcWaylandSend(wire, w->surface, 2, "iiii", 0, 0, 1, 1) ||
        !btrcWaylandSend(wire, w->surface, 3, "u", w->displayFrameCallback) ||
        !btrcWaylandSend(wire, w->surface, 6, "")) {
        btrcWaylandRetire(wire, w->displayFrameCallback);
        w->displayFrameCallback = 0u;
        return false;
    }
    return true;
}

void btrcWaylandWindowSetDisplayFrameActive(BtrcWaylandWindow *w, bool active) {
    if (!w) { return; }
    if (w->displayFrameActive == active) {
        if (active && w->visible && w->mapped && !w->displayFrameCallback) { (void)requestDisplayFrame(w); }
        return;
    }
    w->displayFrameActive = active;
    if (active) {
        if (w->visible && w->mapped && !w->displayFrameCallback) { (void)requestDisplayFrame(w); }
    } else if (w->displayFrameCallback) {
        btrcWaylandRetire(w->display->wire, w->displayFrameCallback);
        w->displayFrameCallback = 0u;
    }
}

void btrcWaylandWindowBeginBatch(BtrcWaylandWindow *w) {
    if (!w) { return; }
    w->batchDepth++;
}

void btrcWaylandWindowEndBatch(BtrcWaylandWindow *w) {
    if (!w || w->batchDepth <= 0) { return; }
    w->batchDepth--;
    if (w->batchDepth == 0) {
        bool pending = w->batchCommitPending;
        w->batchCommitPending = false;
        if (pending) { (void)redraw(w); }
        if (w->displayFrameActive && w->visible && w->mapped && !w->displayFrameCallback) {
            (void)requestDisplayFrame(w);
        }
    }
}

static bool frameEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    if (opcode) { return false; }
    (void)btrcWaylandUint(event);
    BtrcWaylandWindow *w = owner;
    btrcWaylandRetire(event->wire, id);
    w->frame = 0;
    ++w->frames;
    return redraw(w);
}

static bool redraw(BtrcWaylandWindow *w) {
    if (!w->visible || !w->configured || !w->dirty || w->frame) { return true; }
    if (w->batchDepth > 0) { w->batchCommitPending = true; return true; }
    int width = scaledPixels(w, w->width);
    int barPx = scaledPixels(w, w->barHeight);
    int height = scaledPixels(w, w->height) + barPx;
    int count = 0;
    BtrcWaylandBuffer *b = w->buffers;
    while (b && (b->busy || b->width != width || b->height != height)) { ++count; b = b->next; }
    if (!b) {
        if (count >= 3) { return true; }
        b = newBuffer(w, width, height);
        if (!b) { return false; }
    }
    size_t header = (size_t)width * (size_t)barPx;
    if (header && !w->paintBar(w, b->memory, width, barPx, w->scale)) return false;
    uint32_t *content = (uint32_t *)b->memory + header;
    if (w->pixels) { memcpy(content, w->pixels, b->size - header * 4); }
    else {
        uint32_t *pixels = content;
        for (size_t i = 0; i < b->size / 4 - header; i++) { pixels[i] = 0xff000000u; }
    }
    BtrcWaylandWire *wire = w->display->wire;
    bool useViewport = w->fractionalScale120 > 0u && (w->fractionalScale120 % 120u) != 0u && w->viewport != 0u;
    int surfaceScale = useViewport ? 1 : w->scale;
    w->frame = btrcWaylandObject(wire, "wl_callback", w, frameEvent, 0);
    if (!w->frame || (w->display->compositorVersion >= 3 && !btrcWaylandSend(wire, w->surface, 8, "i", surfaceScale)) ||
        (useViewport && !btrcWaylandSend(wire, w->viewport, 2, "ii", w->width, w->height + w->barHeight)) ||
        (!useViewport && w->viewportActive && w->viewport != 0u && !btrcWaylandSend(wire, w->viewport, 2, "ii", -1, -1)) ||
        !btrcWaylandSend(wire, w->xdg, 3, "iiii", 0, 0, w->width, w->height+w->barHeight) ||
        !btrcWaylandSend(wire, w->surface, 1, "uii", b->object, 0, 0) ||
        !btrcWaylandSend(wire, w->surface, 2, "iiii", 0, 0, w->width, w->height+w->barHeight) ||
        !btrcWaylandSend(wire, w->surface, 3, "u", w->frame) || !btrcWaylandSend(wire, w->surface, 6, "")) { return false; }
    w->viewportActive = useViewport;
    w->dirty = false;
    b->busy = true;
    if (!w->mapped) {
        w->mapped = true;
        if (w->displayFrameActive && !w->displayFrameCallback) { (void)requestDisplayFrame(w); }
        return windowEvent(w, BTRC_SHIM_EVENT_WINDOW_SHOWN, 0, 0) && windowEvent(w, BTRC_SHIM_EVENT_WINDOW_EXPOSED, 0, 0);
    }
    return true;
}

static bool xdgEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    if (opcode) { return false; }
    BtrcWaylandWindow *w = owner;
    uint32_t serial = btrcWaylandUint(event);
    if (!btrcWaylandSend(event->wire, id, 4, "u", serial)) { return false; }
    w->configured = true;
    if (w->activated != w->configuredActivated) {
        w->activated = w->configuredActivated;
        if (w->display->accessibilityChanged) { w->display->accessibilityChanged(); }
        if (!w->activated && !btrcWaylandSeatsDeactivated(w->display, w)) { return false; }
    }
    if (!applyFullscreen(w)) { return false; }
    if (w->suspended != w->configuredSuspended) {
        w->suspended = w->configuredSuspended;
        if (!windowEvent(w, w->suspended ? BTRC_SHIM_EVENT_WINDOW_MINIMIZED : BTRC_SHIM_EVENT_WINDOW_RESTORED, 0, 0)) { return false; }
    }
    if (w->resizing != w->configuredResizing) {
        w->resizing = w->configuredResizing;
        if (!windowEvent(w, w->resizing ? BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_START : BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_END, 0, 0)) { return false; }
    }
    int prevW = w->width;
    int prevH = w->height;
    int nextW = w->configuredWidth ? w->configuredWidth : w->requestedWidth;
    int nextH = w->configuredHeight ? (w->configuredHeight > w->barHeight ? w->configuredHeight - w->barHeight : 1) : w->requestedHeight;
    if (!changeSize(w, nextW, nextH, w->scale)) { return false; }
    if (w->mapped && (w->width != prevW || w->height != prevH) && w->display->liveResize) {
        w->display->liveResize(w->id, w->width, w->height);
    }
    return redraw(w);
}

static bool toplevelEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)id;
    BtrcWaylandWindow *w = owner;
    if (opcode == 1) { return windowEvent(w, BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED, 0, 0); }
    if (opcode == 2) { /* configure_bounds is a recommended maximum. */
        (void)btrcWaylandInt(event);
        (void)btrcWaylandInt(event);
        return true;
    }
    if (opcode == 3) { /* wm_capabilities: what the compositor can do for a toplevel. */
        uint32_t size;
        const unsigned char *capabilities = btrcWaylandArray(event, &size);
        if (!event->valid || (size & 3u)) { return false; }
        w->fullscreenUnavailable = true;
        for (size_t offset = 0; offset < size; offset += 4) {
            uint32_t capability;
            memcpy(&capability, capabilities + offset, sizeof(capability));
            if (capability == 3) { w->fullscreenUnavailable = false; } /* xdg_toplevel.wm_capabilities.fullscreen */
        }
        return true;
    }
    if (opcode) { return false; }
    w->configuredWidth = btrcWaylandInt(event);
    w->configuredHeight = btrcWaylandInt(event);
    uint32_t size;
    const unsigned char *states = btrcWaylandArray(event, &size);
    if (!event->valid || (size & 3u)) { return false; }
    w->configuredActivated = false;
    w->configuredSuspended = false;
    w->configuredResizing = false;
    w->configuredFullscreen = false;
    for (size_t offset = 0; offset < size; offset += 4) {
        uint32_t state;
        memcpy(&state, states + offset, sizeof(state));
        if (state == 2) { w->configuredFullscreen = true; } /* xdg_toplevel.state.fullscreen */
        if (state == 3) { w->configuredResizing = true; }  /* xdg_toplevel.state.resizing */
        if (state == 4) { w->configuredActivated = true; } /* xdg_toplevel.state.activated */
        if (state == 9) { w->configuredSuspended = true; } /* xdg_toplevel.state.suspended */
    }
    return w->configuredWidth >= 0 && w->configuredHeight >= 0;
}

BtrcWaylandWindow *btrcWaylandWindowCreate(BtrcWaylandDisplay *d, const char *title, int width, int height) {
    if (!title || !dimensions(width, height, 1) || d->nextWindow == UINT32_MAX) { return NULL; }
    BtrcWaylandWindow *w = calloc(1, sizeof(*w));
    if (!w) { return NULL; }
    w->display = d;
    w->id = ++d->nextWindow;
    w->width = w->requestedWidth = width;
    w->height = w->requestedHeight = height;
    w->scale = 1;
    w->textWidth = w->textHeight = 1;
    w->dirty = true;
    w->next = d->windows;
    d->windows = w;
    BtrcWaylandWire *wire = d->wire;
    w->surface = btrcWaylandObject(wire, "wl_surface", w, surfaceEvent, 0);
    w->xdg = btrcWaylandObject(wire, "xdg_surface", w, xdgEvent, 0);
    w->toplevel = btrcWaylandObject(wire, "xdg_toplevel", w, toplevelEvent, 0);
    if (!w->surface || !w->xdg || !w->toplevel ||
        !btrcWaylandSend(wire, d->compositor, 0, "u", w->surface) ||
        !btrcWaylandSend(wire, d->shell, 2, "uu", w->xdg, w->surface) ||
        !btrcWaylandSend(wire, w->xdg, 1, "u", w->toplevel) ||
        !btrcWaylandWindowTitle(w, title)) {
        btrcWaylandWindowDestroy(w);
        return NULL;
    }
    if (d->fractionalScaleManager) {
        w->fractionalScaleObj = btrcWaylandObject(wire, "wp_fractional_scale_v1", w, fractionalScaleEvent, 0);
        if (w->fractionalScaleObj && !btrcWaylandSend(wire, d->fractionalScaleManager, 1, "uu", w->fractionalScaleObj, w->surface)) {
            btrcWaylandRetire(wire, w->fractionalScaleObj);
            w->fractionalScaleObj = 0u;
        }
    }
    if (d->viewporter) {
        w->viewport = btrcWaylandObject(wire, "wp_viewport", w, NULL, 0);
        if (w->viewport && !btrcWaylandSend(wire, d->viewporter, 1, "uu", w->viewport, w->surface)) {
            btrcWaylandRetire(wire, w->viewport);
            w->viewport = 0u;
        }
    }
    return w;
}

bool btrcWaylandWindowMakeDialog(BtrcWaylandWindow *w, BtrcWaylandWindow *owner) {
    if (!w || !owner || w == owner || w->display != owner->display || w->visible || w->dialog) { return false; }
    BtrcWaylandDisplay *d = w->display;
    if (!btrcWaylandSend(d->wire, w->toplevel, 1, "u", owner->toplevel)) { return false; }
    /* xdg_toplevel supplies the transient relationship on all desktops.
     * xdg-dialog adds a modal hint on compositors that advertise it. */
    if (!d->dialogManager && d->dialogManagerName) {
        d->dialogManager = bindGlobal(d, d->dialogManagerName, "xdg_wm_dialog_v1", 1, d, NULL);
        if (!d->dialogManager) { return false; }
    }
    if (!d->dialogManager) { return true; }
    w->dialog = btrcWaylandObject(d->wire, "xdg_dialog_v1", w, NULL, 0);
    return w->dialog && btrcWaylandSend(d->wire, d->dialogManager, 1, "uu", w->dialog, w->toplevel) &&
           btrcWaylandSend(d->wire, w->dialog, 1, "");
}

bool btrcWaylandWindowTitle(BtrcWaylandWindow *w, const char *title) {
    if (!title) { return false; }
    char *copy = strdup(title);
    if (!copy) { return false; }
    if (w->visible && !btrcWaylandSend(w->display->wire, w->toplevel, 2, "s", copy)) {
        free(copy);
        return false;
    }
    free(w->title);
    w->title = copy;
    return true;
}

bool btrcWaylandWindowMinimum(BtrcWaylandWindow *w, int width, int height) {
    if (width < 0 || height < 0 || height > INT_MAX - w->barHeight) { return false; }
    w->minWidth = width;
    w->minHeight = height;
    return !w->visible || btrcWaylandSend(w->display->wire, w->toplevel, 8, "ii", width, height + w->barHeight);
}

bool btrcWaylandWindowMenuBar(BtrcWaylandWindow *w, int height, BtrcWaylandBarPainter paint) {
    if (height < 0 || (height && !paint) || height > INT_MAX - w->height || height > INT_MAX-w->minHeight ||
        !dimensions(w->width,w->height+height,w->scale)) return false;
    w->barHeight = height; w->paintBar = paint; w->dirty = true;
    discardOldBuffers(w);
    for (BtrcWaylandGPUView *v=w->gpuViews; v; v=v->next)
        if (!btrcWaylandGPUViewMove(v,v->x,v->y)) return false;
    return btrcWaylandWindowMinimum(w,w->minWidth,w->minHeight) && redraw(w);
}

bool btrcWaylandWindowShow(BtrcWaylandWindow *w) {
    if (w->visible) { return true; }
    BtrcWaylandWire *wire = w->display->wire;
    /* Full screen is sent again with the title: a toplevel that was unmapped
     * has lost it. The first configure of the new mapping answers. */
    bool fullscreen = w->fullscreenAsked ? w->fullscreenWanted : w->modes[BTRC_SHIM_WINDOW_MODE_FULL_SCREEN];
    if (!btrcWaylandSend(wire, w->toplevel, 2, "s", w->title) ||
        !btrcWaylandSend(wire, w->toplevel, 3, "s", "btrc") ||
        !btrcWaylandSend(wire, w->toplevel, 8, "ii", w->minWidth, w->minHeight + w->barHeight) ||
        (fullscreen && !btrcWaylandSend(wire, w->toplevel, 11, "u", 0u)) ||
        !btrcWaylandSend(wire, w->surface, 6, "")) { return false; }
    w->visible = true;
    w->dirty = true;
    if (w->displayFrameActive && !w->displayFrameCallback) { (void)requestDisplayFrame(w); }
    return true;
}

bool btrcWaylandWindowHide(BtrcWaylandWindow *w) {
    btrcWaylandWindowClosePopup(w);
    if (!w->visible) { return true; }
    bool wasActive = w->activated;
    w->activated = w->configuredActivated = false;
    w->visible = w->configured = false;
    /* A seat with a keyboard hears of it from the leave; one without, here. */
    if (wasActive && !btrcWaylandSeatsDeactivated(w->display, w)) { return false; }
    if (w->frame) { btrcWaylandRetire(w->display->wire, w->frame); w->frame = 0; }
    if (w->displayFrameCallback) { btrcWaylandRetire(w->display->wire, w->displayFrameCallback); w->displayFrameCallback = 0; }
    forgetFullscreenSync(w);
    if (!btrcWaylandSend(w->display->wire, w->surface, 1, "uii", 0u, 0, 0) || !btrcWaylandSend(w->display->wire, w->surface, 6, "")) { return false; }
    if (w->mapped) {
        w->mapped = false;
        return windowEvent(w, BTRC_SHIM_EVENT_WINDOW_HIDDEN, 0, 0);
    }
    return true;
}

bool btrcWaylandWindowResize(BtrcWaylandWindow *w, int width, int height) {
    if (!dimensions(width, height, w->scale)) { return false; }
    w->requestedWidth = width;
    w->requestedHeight = height;
    return changeSize(w, width, height, w->scale) && redraw(w);
}

bool btrcWaylandWindowPaint(BtrcWaylandWindow *w, const uint32_t *pixels, int width, int height, size_t stride) {
    int wantW = scaledPixels(w, w->width);
    int wantH = scaledPixels(w, w->height);
    if (!pixels || width != wantW || height != wantH ||
        stride < (size_t)width * 4 || (height > 1 && stride > (SIZE_MAX - (size_t)width * 4) / (size_t)(height-1))) { return false; }
    if (!w->pixels) { w->pixels = malloc((size_t)width * height * 4); }
    if (!w->pixels) { return false; }
    for (int y = 0; y < height; y++) { memcpy(w->pixels + (size_t)y * width, (const unsigned char *)pixels + (size_t)y * stride, (size_t)width * 4); }
    w->dirty = true;
    return redraw(w);
}

int btrcWaylandWindowWidth(const BtrcWaylandWindow *w) { return w->width; }
int btrcWaylandWindowHeight(const BtrcWaylandWindow *w) { return w->height; }
int btrcWaylandWindowScale(const BtrcWaylandWindow *w) { return w->scale; }
double btrcWaylandWindowPixelDensity(const BtrcWaylandWindow *w) {
    if (!w) { return 1.0; }
    if (w->fractionalScale120 > 0u && w->viewport != 0u) { return (double)w->fractionalScale120 / 120.0; }
    return (double)(w->scale > 0 ? w->scale : 1);
}
int btrcWaylandWindowPixelWidth(const BtrcWaylandWindow *w) { return scaledPixels(w, w ? w->width : 0); }
int btrcWaylandWindowPixelHeight(const BtrcWaylandWindow *w) { return scaledPixels(w, w ? w->height : 0); }
uint32_t btrcWaylandWindowId(const BtrcWaylandWindow *w) { return w->id; }
unsigned btrcWaylandWindowFrames(const BtrcWaylandWindow *w) { return w->frames; }
void btrcWaylandWindowTextInput(BtrcWaylandWindow *w, bool active) {
    if (w->textInput == active) { return; }
    w->textInput = active;
    btrcWaylandUpdateTextInputs(w, false);
}
bool btrcWaylandWindowMapped(const BtrcWaylandWindow *w) { return w->mapped; }

static bool exportEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *event) {
    (void)object;
    BtrcWaylandExport *token = owner;
    if (opcode || token->identifier) { return false; }
    const char *name = btrcWaylandString(event);
    if (!*name) { return false; }
    size_t size = strlen(name);
    token->identifier = malloc(size + sizeof("wayland:"));
    if (!token->identifier) { return false; }
    memcpy(token->identifier, "wayland:", 8);
    memcpy(token->identifier + 8, name, size + 1);
    return true;
}

static void revokeExport(BtrcWaylandExport *token) {
    BtrcWaylandWindow *w = token->window;
    if (!w) { return; }
    BtrcWaylandExport **where = &w->exports;
    while (*where && *where != token) { where = &(*where)->next; }
    if (*where) { *where = token->next; }
    destroyRequest(w->display->wire, token->object, 0);
    token->window = NULL;
}

BtrcWaylandExport *btrcWaylandWindowExport(BtrcWaylandWindow *w) {
    if (!w || !w->mapped) { return NULL; }
    BtrcWaylandDisplay *d = w->display;
    int version = d->exporterName[1] ? 1 : 0;
    if (!d->exporterName[version]) { return NULL; }
    if (!d->exporter[version]) {
        const char *manager = version ? "zxdg_exporter_v2" : "zxdg_exporter_v1";
        d->exporter[version] = bindGlobal(d, d->exporterName[version], manager, 1, d, NULL);
        if (!d->exporter[version]) { return NULL; }
    }
    BtrcWaylandExport *token = calloc(1, sizeof(*token));
    if (!token) { return NULL; }
    token->window = w;
    const char *interface = version ? "zxdg_exported_v2" : "zxdg_exported_v1";
    token->object = btrcWaylandObject(d->wire, interface, token, exportEvent, 0);
    if (!token->object || !btrcWaylandSend(d->wire, d->exporter[version], 1, "uu", token->object, w->surface)) {
        btrcWaylandExportRelease(token);
        return NULL;
    }
    token->next = w->exports;
    w->exports = token;
    return token;
}

const char *btrcWaylandExportIdentifier(const BtrcWaylandExport *token) {
    return token && token->window ? token->identifier : NULL;
}

void btrcWaylandExportRelease(BtrcWaylandExport *token) {
    if (!token) { return; }
    revokeExport(token);
    free(token->identifier);
    free(token);
}

static bool childSurfaceEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)owner;
    (void)id;
    /* The toplevel tracks outputs and scale for every child in its scene. */
    if (opcode > 3) { return false; }
    (void)btrcWaylandUint(event);
    return true;
}

typedef struct BtrcWaylandPopup {
    struct BtrcWaylandPopup *previous;
    BtrcWaylandWindow *parent;
    uint32_t surface, xdg, role;
    int width, height, scale;
    bool configured;
    const BtrcWaylandMenuEvents *events;
    void *owner;
    BtrcWaylandBuffer *buffer;
} BtrcWaylandPopup;

static BtrcWaylandPopup *popupAt(const BtrcWaylandWindow *w, uint32_t surface) {
    for (BtrcWaylandPopup *p=w->popup;p;p=p->previous) if (p->events && p->surface==surface) return p;
    return NULL;
}
bool btrcWaylandMenuSurface(const BtrcWaylandWindow *w, uint32_t surface) { return popupAt(w,surface) != NULL; }

bool btrcWaylandMenuPointer(BtrcWaylandWindow *w, uint32_t surface, const BtrcShimEvent *event) {
    BtrcWaylandPopup *p=popupAt(w,surface);
    return !p || p->events->input(p->owner,event);
}

void btrcWaylandWindowClosePopup(BtrcWaylandWindow *w) {
    while (w->popup) btrcWaylandWindowCloseMenuLevel(w);
}

void btrcWaylandWindowCloseMenuLevel(BtrcWaylandWindow *w) {
    BtrcWaylandPopup *popup = w->popup;
    if (!popup) return;
    w->popup = popup->previous;
    destroyRequest(w->display->wire, popup->role, 0);
    destroyRequest(w->display->wire, popup->xdg, 0);
    destroyRequest(w->display->wire, popup->surface, 0);
    if (popup->buffer) { freeBuffer(popup->buffer); }
    free(popup);
}

static bool popupRoleEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    (void)id;
    BtrcWaylandPopup *popup = owner;
    if (opcode == 0) {
        /* With side flipping and sliding (no resizing), x and y are chosen
         * by the compositor; the client does not move the parent. */
        for (int i = 0; i < 4; i++) { (void)btrcWaylandInt(event); }
    } else if (opcode == 1) {
        const BtrcWaylandMenuEvents *events = popup->events;
        void *target = popup->owner;
        btrcWaylandWindowClosePopup(popup->parent);
        return !events || events->dismissed(target);
    }
    else if (opcode == 2) { (void)btrcWaylandUint(event); }
    else { return false; }
    return true;
}

static bool popupConfigure(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    BtrcWaylandPopup *popup = owner;
    BtrcWaylandWindow *w = popup->parent;
    BtrcWaylandWire *wire = w->display->wire;
    if (opcode || !btrcWaylandSend(wire, id, 4, "u", btrcWaylandUint(event))) { return false; }
    popup->configured = true;
    bool ok = (w->display->compositorVersion < 3 || btrcWaylandSend(wire, popup->surface, 8, "i", popup->scale)) &&
              btrcWaylandSend(wire, popup->xdg, 3, "iiii", 0, 0, popup->width, popup->height) &&
              btrcWaylandSend(wire, popup->surface, 1, "uii", popup->buffer->object, 0, 0) &&
              btrcWaylandSend(wire, popup->surface, 2, "iiii", 0, 0, popup->width, popup->height) &&
              btrcWaylandSend(wire, popup->surface, 6, "");
    return ok;
}

static bool transparentInput(BtrcWaylandDisplay *d, uint32_t surface) {
    BtrcWaylandWire *wire = d->wire;
    uint32_t region = btrcWaylandObject(wire, "wl_region", NULL, NULL, 0);
    if (!region || !btrcWaylandSend(wire, d->compositor, 1, "u", region)) { return false; }
    bool ok = btrcWaylandSend(wire, surface, 5, "u", region);
    destroyRequest(wire, region, 0);
    return ok;
}

static bool showPopup(BtrcWaylandWindow *w, int x, int y, int anchorWidth, int anchorHeight, int width, int height,
                      const uint32_t *pixels, const BtrcWaylandMenuEvents *events, void *owner, bool nested) {
    if (!w || !w->mapped || !pixels || !dimensions(width, height, w->scale)) { return false; }
    if (events && (!events->input || !events->dismissed || !w->activationSeat || !w->activationSerial)) { return false; }
    if (nested && !w->popup) return false;
    if (!nested) btrcWaylandWindowClosePopup(w);
    BtrcWaylandPopup *popup = calloc(1, sizeof(*popup));
    if (!popup) { return false; }
    popup->previous = w->popup;
    w->popup = popup;
    popup->parent = w;
    popup->events = events;
    popup->owner = owner;
    popup->width = width;
    popup->height = height;
    popup->scale = w->scale;
    popup->buffer = newBuffer(w, width * w->scale, height * w->scale);
    if (!popup->buffer) { btrcWaylandWindowCloseMenuLevel(w); return false; }
    /* The popup owns its immutable frame until the surface is destroyed.
     * It never enters the parent's frame-reuse or resize path. */
    w->buffers = popup->buffer->next;
    popup->buffer->popup = true;
    memcpy(popup->buffer->memory, pixels, popup->buffer->size);
    BtrcWaylandDisplay *d = w->display;
    BtrcWaylandWire *wire = d->wire;
    int parentWidth=nested ? popup->previous->width : w->width;
    int parentHeight=nested ? popup->previous->height : w->height+w->barHeight;
    if (!nested) y += w->barHeight;
    x = x < 0 ? 0 : x >= parentWidth ? parentWidth-1 : x;
    y = y < 0 ? 0 : y >= parentHeight ? parentHeight-1 : y;
    if (anchorWidth > parentWidth - x) { anchorWidth = parentWidth - x; }
    if (anchorHeight > parentHeight - y) { anchorHeight = parentHeight - y; }
    uint32_t position = btrcWaylandObject(wire, "xdg_positioner", NULL, NULL, 0);
    if (!position || !btrcWaylandSend(wire, d->shell, 1, "u", position)) { goto failed; }
    popup->surface = btrcWaylandObject(wire, "wl_surface", popup, childSurfaceEvent, 0);
    if (!popup->surface || !btrcWaylandSend(wire, d->compositor, 0, "u", popup->surface) ||
        (!events && !transparentInput(d, popup->surface))) { goto failed; }
    popup->xdg = btrcWaylandObject(wire, "xdg_surface", popup, popupConfigure, 0);
    if (!popup->xdg || !btrcWaylandSend(wire, d->shell, 2, "uu", popup->xdg, popup->surface) ||
        !btrcWaylandSend(wire, position, 1, "ii", width, height) ||
        !btrcWaylandSend(wire, position, 2, "iiii", x, y, anchorWidth, anchorHeight) ||
        !btrcWaylandSend(wire, position, 3, "u", nested ? 7u : events ? 6u : 8u) || !btrcWaylandSend(wire, position, 4, "u", 8u) ||
        !btrcWaylandSend(wire, position, 5, "u", 1u|2u|4u|8u) ||
        !btrcWaylandSend(wire, position, 6, "ii", 0, events ? 0 : 12)) { goto failed; }
    popup->role = btrcWaylandObject(wire, "xdg_popup", popup, popupRoleEvent, 0);
    if (!popup->role || !btrcWaylandSend(wire, popup->xdg, 2, "uuu", popup->role, nested ? popup->previous->xdg : w->xdg, position) ||
        (events && !btrcWaylandSend(wire, popup->role, 1, "uu", w->activationSeat, w->activationSerial)) ||
        !btrcWaylandSend(wire, popup->surface, 6, "")) { goto failed; }
    destroyRequest(wire, position, 0);
    return true;
failed:
    destroyRequest(wire, position, 0);
    btrcWaylandWindowCloseMenuLevel(w);
    return false;
}

bool btrcWaylandWindowPopup(BtrcWaylandWindow *w, int x, int y, int width, int height, const uint32_t *pixels) {
    return showPopup(w, x, y, 1, 1, width, height, pixels, NULL, NULL, false);
}

bool btrcWaylandWindowMenu(BtrcWaylandWindow *w, int x, int y, int anchorWidth, int anchorHeight,
                           int width, int height, const uint32_t *pixels, size_t pixelCount, const BtrcWaylandMenuEvents *events, void *owner) {
    if (!w || !events || anchorWidth < 1 || anchorHeight < 1 || !dimensions(width, height, w->scale) ||
        pixelCount != (size_t)width * height * w->scale * w->scale) { return false; }
    return showPopup(w, x, y, anchorWidth, anchorHeight, width, height, pixels, events, owner, false);
}

bool btrcWaylandWindowSubmenu(BtrcWaylandWindow *w, int x, int y, int anchorWidth, int anchorHeight,
                              int width, int height, const uint32_t *pixels, size_t count, const BtrcWaylandMenuEvents *events, void *owner) {
    if (!w || !events || anchorWidth<1 || anchorHeight<1 || !dimensions(width,height,w->scale) ||
        count!=(size_t)width*height*w->scale*w->scale) return false;
    return showPopup(w,x,y,anchorWidth,anchorHeight,width,height,pixels,events,owner,true);
}

bool btrcWaylandWindowUpdateMenu(BtrcWaylandWindow *w, const uint32_t *pixels, size_t pixelCount) {
    BtrcWaylandPopup *popup = w ? w->popup : NULL;
    if (!popup || !popup->events || !pixels || pixelCount != popup->buffer->size / sizeof(*pixels)) { return false; }
    BtrcWaylandBuffer *next = newBuffer(w, popup->width * popup->scale, popup->height * popup->scale);
    if (!next) { return false; }
    w->buffers = next->next;
    next->popup = true;
    memcpy(next->memory, pixels, next->size);
    BtrcWaylandWire *wire = w->display->wire;
    bool ok = !popup->configured || (btrcWaylandSend(wire, popup->surface, 1, "uii", next->object, 0, 0) &&
        btrcWaylandSend(wire, popup->surface, 2, "iiii", 0, 0, popup->width, popup->height) &&
        btrcWaylandSend(wire, popup->surface, 6, ""));
    if (!ok) { freeBuffer(next); return false; }
    freeBuffer(popup->buffer);
    popup->buffer = next;
    return true;
}

BtrcWaylandGPUView *btrcWaylandWindowAttachGPU(BtrcWaylandWindow *w, int x, int y) {
    BtrcWaylandDisplay *d = w->display;
    BtrcWaylandWire *wire = d->wire;
    if (!d->subcompositorName || !btrcWaylandEnableGPUWire(wire)) { return NULL; }
    if (!d->subcompositor) {
        d->subcompositor = bindGlobal(d, d->subcompositorName, "wl_subcompositor", 1, d, NULL);
        if (!d->subcompositor) { return NULL; }
    }
    BtrcWaylandGPUView *view = calloc(1, sizeof(*view));
    if (!view) { return NULL; }
    view->window = w;
    view->next = w->gpuViews;
    w->gpuViews = view;
    view->surface = btrcWaylandObject(wire, "wl_surface", view, childSurfaceEvent, 0);
    if (!view->surface || !btrcWaylandSend(wire, d->compositor, 0, "u", view->surface)) { goto failed; }
    view->subsurface = btrcWaylandObject(wire, "wl_subsurface", view, NULL, 0);
    if (!view->subsurface || !btrcWaylandSend(wire, d->subcompositor, 1, "uuu", view->subsurface, view->surface, w->surface) ||
        !btrcWaylandSend(wire, view->subsurface, 5, "") ||
        (d->compositorVersion >= 3 && !btrcWaylandSend(wire, view->surface, 8, "i", w->scale))) { goto failed; }
    if (!transparentInput(d, view->surface) || !btrcWaylandGPUViewMove(view, x, y)) { goto failed; }
    return view;

failed:
    btrcWaylandGPUViewDestroy(view);
    return NULL;
}

void *btrcWaylandGPUViewDisplay(BtrcWaylandGPUView *view) {
    return btrcWaylandGPUDisplay(view->window->display->wire->gpu);
}

void *btrcWaylandGPUViewSurface(BtrcWaylandGPUView *view) {
    return btrcWaylandGPUProxy(view->window->display->wire->gpu, view->surface);
}

bool btrcWaylandGPUViewPlaceBelowParent(BtrcWaylandGPUView *view) {
    BtrcWaylandWindow *w = view->window;
    return btrcWaylandSend(w->display->wire, view->subsurface, 3, "u", w->surface) &&
           btrcWaylandSend(w->display->wire, w->surface, 6, "");
}

bool btrcWaylandGPUViewMove(BtrcWaylandGPUView *view, int x, int y) {
    BtrcWaylandWindow *w = view->window;
    view->x = x; view->y = y;
    return btrcWaylandSend(w->display->wire, view->subsurface, 1, "ii", x, y+w->barHeight) &&
           btrcWaylandSend(w->display->wire, w->surface, 6, "");
}

void btrcWaylandGPUViewDestroy(BtrcWaylandGPUView *view) {
    if (!view) { return; }
    BtrcWaylandWindow *w = view->window;
    BtrcWaylandGPUView **where = &w->gpuViews;
    while (*where && *where != view) { where = &(*where)->next; }
    if (*where) { *where = view->next; }
    destroyRequest(w->display->wire, view->subsurface, 0);
    destroyRequest(w->display->wire, view->surface, 0);
    free(view);
}

void btrcWaylandWindowDestroy(BtrcWaylandWindow *w) {
    if (!w) { return; }
    BtrcWaylandDisplay *d = w->display;
    BtrcWaylandWindow **where = &d->windows;
    while (*where && *where != w) { where = &(*where)->next; }
    if (*where) { *where = w->next; }
    btrcWaylandWindowClosePopup(w);
    while (w->exports) { revokeExport(w->exports); }
    while (w->gpuViews) { btrcWaylandGPUViewDestroy(w->gpuViews); }
    releaseBlur(w);
    btrcWaylandSeatForget(d, w);
    w->displayFrameActive = false;
    if (w->displayFrameCallback) { btrcWaylandRetire(d->wire, w->displayFrameCallback); w->displayFrameCallback = 0u; }
    if (w->frame) { btrcWaylandRetire(d->wire, w->frame); }
    if (w->fullscreenSync) { btrcWaylandRetire(d->wire, w->fullscreenSync); }
    btrcWaylandCursorDestroyBuffer(d, w->customCursorImage.buffer);
    free(w->customCursorSource.rgba);
    destroyRequest(d->wire, w->fractionalScaleObj, 0);
    destroyRequest(d->wire, w->viewport, 0);
    destroyRequest(d->wire, w->dialog, 0);
    destroyRequest(d->wire, w->toplevel, 0);
    destroyRequest(d->wire, w->xdg, 0);
    destroyRequest(d->wire, w->surface, 0);
    while (w->buffers) { BtrcWaylandBuffer *b = w->buffers; w->buffers = b->next; freeBuffer(b); }
    while (w->entered) { BtrcWaylandEntered *e = w->entered; w->entered = e->next; free(e); }
    free(w->pixels);
    free(w->title);
    free(w);
}

void btrcWaylandDisplayClose(BtrcWaylandDisplay *d) {
    if (!d) { return; }
    while (d->windows) { btrcWaylandWindowDestroy(d->windows); }
    while (d->outputs) { removeOutput(d, d->outputs->name); }
    destroyRequest(d->wire, d->colorManager, 0);
    destroyRequest(d->wire, d->effectManager, 0);
    btrcWaylandRetire(d->wire, d->blurManager);
    destroyRequest(d->wire, d->fractionalScaleManager, 0);
    destroyRequest(d->wire, d->viewporter, 0);
    btrcWaylandSeatsClose(d);
    destroyRequest(d->wire, d->pointerConstraints, 0);
    destroyRequest(d->wire, d->relativePointerManager, 0);
    destroyRequest(d->wire, d->shortcutsInhibitManager, 0);
    btrcWaylandClipboardStop(d);
    BtrcShimEvent event;
    while (btrcWaylandDisplayPop(d, &event)) { }
    free(d->lastText);
    btrcWaylandDisconnect(d->wire);
    pthread_mutex_destroy(&d->queueLock);
    free(d);
}

static const BtrcWaylandOutput *windowPrimaryOutput(const BtrcWaylandWindow *w) {
    if (!w || !w->display) { return NULL; }
    if (w->entered && w->entered->output) { return w->entered->output; }
    return w->display->outputs;
}

int btrcWaylandWindowRefreshRateMillihertz(const BtrcWaylandWindow *w) {
    const BtrcWaylandOutput *out = windowPrimaryOutput(w);
    return (out && out->refreshMhz > 0) ? out->refreshMhz : 60000;
}

long long btrcWaylandWindowDisplayId(const BtrcWaylandWindow *w) {
    const BtrcWaylandOutput *out = windowPrimaryOutput(w);
    return out ? (long long)out->name : 0;
}

void btrcWaylandWindowSetEdr(BtrcWaylandWindow *w, bool enabled) {
    if (w) { w->edrEnabled = enabled; }
}

/* The compositor learns the surface's color space from the Vulkan swapchain,
 * whose window system integration attaches the image description. What is
 * kept here is whether frames carry values above SDR white, which decides
 * the headroom the window reports. */
void btrcWaylandWindowSetColorSpace(BtrcWaylandWindow *w, int colorSpace) {
    if (w) { w->extendedSpace = colorSpace == 3; }
}

static double outputHeadroom(const BtrcWaylandOutput *out) {
    if (!out || out->maxLuminance <= 0.0) { return 1.0; }
    double ref = out->referenceLuminance > 0.0 ? out->referenceLuminance : 80.0;
    double ratio = out->maxLuminance / ref;
    return ratio >= 1.0 ? ratio : 1.0;
}

double btrcWaylandWindowPotentialEdrHeadroom(const BtrcWaylandWindow *w) {
    if (!w || !w->display || !w->display->colorManager) { return 1.0; }
    const BtrcWaylandOutput *out = windowPrimaryOutput(w);
    if (out && out->maxLuminance > 0.0) { return outputHeadroom(out); }
    return w->edrHeadroom >= 1.0 ? w->edrHeadroom : 1.0;
}

double btrcWaylandWindowCurrentEdrHeadroom(const BtrcWaylandWindow *w) {
    if (!w || (!w->edrEnabled && !w->extendedSpace)) { return 1.0; }
    return btrcWaylandWindowPotentialEdrHeadroom(w);
}
