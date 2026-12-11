/* Window modes, the hidden cursor and scaled pixel cursors of the first-party
 * Wayland client, driven by a compositor this file plays over a socket pair.
 * It reads every request the client sends and answers with the events a
 * compositor would send. Build it with the client sources alone:
 *   cc -std=c11 -Wall -Wextra -Werror -pedantic -pthread -I<Linux/Wayland>
 *      WaylandWindowModes.c Wire.c Window.c Input.c TouchInput.c Keymap.c
 *      GPUConnection.c Cursor.c TextInput.c Clipboard.c */
#define _POSIX_C_SOURCE 200809L
#include "Client.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #condition); \
            exit(1); \
        } \
    } while (0)

enum { FULL = BTRC_SHIM_WINDOW_MODE_FULL_SCREEN, LOCK = BTRC_SHIM_WINDOW_MODE_POINTER_LOCK, GRAB = BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB };
enum { REQUESTED = BTRC_SHIM_WINDOW_MODE_REQUESTED, USER = BTRC_SHIM_WINDOW_MODE_USER,
       FOCUS_LOST = BTRC_SHIM_WINDOW_MODE_FOCUS_LOST, REFUSED = BTRC_SHIM_WINDOW_MODE_REFUSED };

typedef struct {
    uint32_t object;
    unsigned opcode;
    size_t count;
    uint32_t words[24];
} Request;

static int server = -1;
static unsigned char pending[1 << 16];
static size_t pendingSize;
static Request seen[1024];
static size_t seenCount;
static bool withViewporter;
static bool withModes;
static atomic_bool startupDone;

static void event(uint32_t object, unsigned opcode, const uint32_t *words, size_t count) {
    uint32_t message[32] = {object, (uint32_t)((count + 2) * 4) << 16 | opcode};
    CHECK(count <= 30);
    if (count) { memcpy(message + 2, words, count * 4); }
    CHECK(write(server, message, (count + 2) * 4) == (ssize_t)((count + 2) * 4));
}

static void global(uint32_t registry, uint32_t name, const char *interface, uint32_t version) {
    uint32_t words[30] = {name, (uint32_t)strlen(interface) + 1};
    size_t padded = (strlen(interface) + 4) / 4;
    CHECK(padded <= 24);
    memcpy(words + 2, interface, strlen(interface));
    words[2 + padded] = version;
    event(registry, 0, words, 3 + padded);
}

/* Read what the client has sent so far and split it into requests. */
static void drain(void) {
    for (;;) {
        ssize_t n = read(server, pending + pendingSize, sizeof(pending) - pendingSize);
        if (n < 0 && errno == EINTR) { continue; }
        if (n <= 0) { break; }
        pendingSize += (size_t)n;
        size_t at = 0;
        while (pendingSize - at >= 8) {
            uint32_t header[2];
            memcpy(header, pending + at, 8);
            size_t size = header[1] >> 16;
            CHECK(size >= 8 && !(size & 3));
            if (size > pendingSize - at) { break; }
            CHECK(seenCount < sizeof(seen) / sizeof(seen[0]));
            Request *r = &seen[seenCount++];
            *r = (Request){.object = header[0], .opcode = header[1] & 0xffffu, .count = (size - 8) / 4};
            size_t kept = r->count < 24 ? r->count : 24;
            memcpy(r->words, pending + at + 8, kept * 4);
            at += size;
        }
        memmove(pending, pending + at, pendingSize - at);
        pendingSize -= at;
    }
}

static bool sent(uint32_t object, unsigned opcode) {
    drain();
    for (size_t i = 0; i < seenCount; i++) {
        if (seen[i].object == object && seen[i].opcode == opcode) { return true; }
    }
    return false;
}

/* The first request of this kind the client sent, removed from the list. */
static Request take(uint32_t object, unsigned opcode) {
    drain();
    for (size_t i = 0; i < seenCount; i++) {
        if (seen[i].object != object || seen[i].opcode != opcode) { continue; }
        Request found = seen[i];
        memmove(seen + i, seen + i + 1, (--seenCount - i) * sizeof(seen[0]));
        return found;
    }
    fprintf(stderr, "no request %u on object %u\n", opcode, object);
    exit(1);
}

static void forget(void) {
    drain();
    seenCount = 0;
}

/* wl_shm_pool.create_buffer for a buffer of this size, on any pool. */
static bool madeBuffer(int width, int height) {
    drain();
    for (size_t i = 0; i < seenCount; i++) {
        const Request *r = &seen[i];
        if (r->opcode == 0 && r->count == 6 && r->words[1] == 0 && r->words[2] == (uint32_t)width &&
            r->words[3] == (uint32_t)height && r->words[4] == (uint32_t)width * 4 && r->words[5] == 0) { return true; }
    }
    return false;
}

/* Until the client is open it waits on the compositor, so a thread answers
 * its registry request and its roundtrips. Everything later is scripted. */
static void *startup(void *unused) {
    (void)unused;
    size_t handled = 0;
    while (!atomic_load(&startupDone)) {
        struct pollfd fd = {server, POLLIN, 0};
        (void)poll(&fd, 1, 5);
        drain();
        for (; handled < seenCount; handled++) {
            Request r = seen[handled];
            if (r.object != 1) { continue; }
            if (r.opcode == 0) { event(r.words[0], 0, (uint32_t[]){0}, 1); continue; }
            uint32_t registry = r.words[0];
            global(registry, 1, "wl_compositor", 6);
            global(registry, 2, "wl_shm", 1);
            global(registry, 3, "xdg_wm_base", 6);
            if (withViewporter) { global(registry, 4, "wp_viewporter", 1); }
            if (withModes) {
                global(registry, 5, "zwp_pointer_constraints_v1", 1);
                global(registry, 6, "zwp_relative_pointer_manager_v1", 1);
                global(registry, 7, "zwp_keyboard_shortcuts_inhibit_manager_v1", 1);
            }
            global(registry, 8, "wl_seat", 7);
        }
    }
    return NULL;
}

static void pump(BtrcWaylandDisplay *d) {
    int result;
    while ((result = btrcWaylandDisplayPoll(d, 20)) > 0) { }
    CHECK(result == 0);
}

/* The next mode change the client queued, passing over every other event. */
static bool modeChange(BtrcWaylandDisplay *d, int *mode, bool *on, int *reason) {
    BtrcShimEvent e;
    while (btrcWaylandDisplayPop(d, &e)) {
        if (e.type != BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED) { continue; }
        *mode = e.data1;
        *on = e.down != 0;
        *reason = e.data2;
        return true;
    }
    return false;
}

static void expectChange(BtrcWaylandDisplay *d, BtrcWaylandWindow *w, int mode, bool on, int reason) {
    int gotMode = -1, gotReason = -1;
    bool gotOn = false;
    pump(d);
    CHECK(modeChange(d, &gotMode, &gotOn, &gotReason));
    CHECK(gotMode == mode && gotOn == on && gotReason == reason);
    CHECK(btrcWaylandWindowModeActive(w, mode) == on);
    CHECK(!modeChange(d, &gotMode, &gotOn, &gotReason));
}

static void expectNoChange(BtrcWaylandDisplay *d) {
    int mode, reason;
    bool on;
    pump(d);
    CHECK(!modeChange(d, &mode, &on, &reason));
}

static void configure(BtrcWaylandWindow *w, int width, int height, bool fullscreen, bool activated) {
    static uint32_t serial = 100;
    uint32_t words[5] = {(uint32_t)width, (uint32_t)height, 0};
    size_t count = 3;
    if (fullscreen) { words[count++] = 2; }
    if (activated) { words[count++] = 4; }
    words[2] = (uint32_t)(count - 3) * 4;
    event(w->toplevel, 0, words, count);
    event(w->xdg, 0, (uint32_t[]){++serial}, 1);
}

static void done(uint32_t callback) { event(callback, 0, (uint32_t[]){0}, 1); }

static void scenario(bool viewporter, bool modes) {
    int pair[2];
    char name[32];
    pthread_t responder;
    withViewporter = viewporter;
    withModes = modes;
    pendingSize = seenCount = 0;
    atomic_store(&startupDone, false);
    CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    server = pair[1];
    CHECK(!fcntl(server, F_SETFL, fcntl(server, F_GETFL) | O_NONBLOCK));
    snprintf(name, sizeof name, "%d", pair[0]);
    CHECK(!setenv("WAYLAND_SOCKET", name, 1));
    CHECK(!pthread_create(&responder, NULL, startup, NULL));
    BtrcWaylandDisplay *d = btrcWaylandDisplayOpen();
    atomic_store(&startupDone, true);
    CHECK(!pthread_join(responder, NULL));
    CHECK(d);
    CHECK((d->pointerConstraints != 0) == modes && (d->relativePointerManager != 0) == modes &&
          (d->shortcutsInhibitManager != 0) == modes && (d->viewporter != 0) == viewporter);

    /* The seat is the client's last bind; its id is the request's last word. */
    uint32_t seat = 0;
    drain();
    for (size_t i = 0; i < seenCount; i++) {
        if (seen[i].object == d->registry && seen[i].opcode == 0 && seen[i].words[0] == 8) { seat = seen[i].words[seen[i].count - 1]; }
    }
    CHECK(seat);
    forget();
    event(seat, 0, (uint32_t[]){3}, 1);
    pump(d);
    uint32_t pointer = take(seat, 0).words[0], keyboard = take(seat, 1).words[0];

    BtrcWaylandWindow *w = btrcWaylandWindowCreate(d, "modes", 320, 200);
    CHECK(w && btrcWaylandWindowShow(w));
    configure(w, 0, 0, false, true);
    pump(d);
    CHECK(btrcWaylandWindowMapped(w));
    CHECK(btrcWaylandWindowSupportsMode(w, FULL));
    CHECK(btrcWaylandWindowSupportsMode(w, LOCK) == modes && btrcWaylandWindowSupportsMode(w, GRAB) == modes);
    CHECK(!btrcWaylandWindowSupportsMode(w, 3) && !btrcWaylandWindowModeActive(w, 3));

    /* A request with nothing at the window is refused at once, and nothing
     * is sent for it. */
    forget();
    btrcWaylandWindowRequestMode(w, LOCK, true);
    expectChange(d, w, LOCK, false, REFUSED);
    btrcWaylandWindowRequestMode(w, GRAB, true);
    expectChange(d, w, GRAB, false, REFUSED);
    drain();
    CHECK(seenCount == 0);

    /* The cursor is set at every enter. */
    event(pointer, 0, (uint32_t[]){20, w->surface, 30 * 256, 40 * 256}, 4);
    event(keyboard, 1, (uint32_t[]){21, w->surface, 0}, 3);
    pump(d);
    Request shown = take(pointer, 0);
    uint32_t cursorSurface = shown.words[1];
    CHECK(shown.words[0] == 20 && cursorSurface != 0);

    /* No cursor, and still none after the pointer leaves and comes back. */
    btrcWaylandWindowCursor(w, BTRC_SHIM_CURSOR_NONE);
    Request hidden = take(pointer, 0);
    CHECK(hidden.words[0] == 20 && hidden.words[1] == 0);
    event(pointer, 1, (uint32_t[]){22, w->surface}, 2);
    event(pointer, 0, (uint32_t[]){23, w->surface, 30 * 256, 40 * 256}, 4);
    pump(d);
    hidden = take(pointer, 0);
    CHECK(hidden.words[0] == 23 && hidden.words[1] == 0 && !sent(pointer, 0));
    btrcWaylandWindowCursor(w, BTRC_SHIM_CURSOR_DEFAULT);
    CHECK(take(pointer, 0).words[1] == cursorSurface);

    /* An 8 by 8 image at 2 pixels per point covers 4 by 4 points through
     * the buffer scale, with the hot spot in points. */
    unsigned char pixels[9 * 9 * 4];
    memset(pixels, 255, sizeof pixels);
    forget();
    CHECK(btrcWaylandWindowPixelCursor(w, pixels, 8, 8, 6, 4, 2.0));
    CHECK(madeBuffer(8, 8));
    CHECK(take(cursorSurface, 8).words[0] == 2);
    shown = take(pointer, 0);
    CHECK(shown.words[1] == cursorSurface && shown.words[2] == 3 && shown.words[3] == 2);
    Request damage = take(cursorSurface, 2);
    CHECK(damage.words[2] == 4 && damage.words[3] == 4);
    CHECK(!viewporter || !sent(d->viewporter, 1));

    /* 9 by 9 at 1.5 covers 6 by 6 points: a viewport stretches the whole
     * image when the compositor has one, and it is resampled when not. */
    forget();
    CHECK(btrcWaylandWindowPixelCursor(w, pixels, 9, 9, 3, 3, 1.5));
    CHECK(take(cursorSurface, 8).words[0] == 1);
    if (viewporter) {
        Request viewport = take(d->viewporter, 1);
        CHECK(viewport.words[1] == cursorSurface && madeBuffer(9, 9));
        Request destination = take(viewport.words[0], 2);
        CHECK(destination.words[0] == 6 && destination.words[1] == 6);
    } else {
        CHECK(madeBuffer(6, 6) && !madeBuffer(9, 9));
    }
    shown = take(pointer, 0);
    CHECK(shown.words[1] == cursorSurface && shown.words[2] == 2 && shown.words[3] == 2);
    CHECK(!btrcWaylandWindowPixelCursor(w, pixels, 8, 8, 0, 0, 0.0));
    CHECK(!btrcWaylandWindowPixelCursor(w, pixels, 257, 8, 0, 0, 1.0));
    forget();
    CHECK(btrcWaylandWindowPixelCursor(w, NULL, 0, 0, 0, 0, 1.0));
    CHECK(take(pointer, 0).words[1] == cursorSurface);

    /* Full screen. A configure the compositor sent before it read the
     * request decides nothing; the one after it does. */
    forget();
    btrcWaylandWindowRequestMode(w, FULL, true);
    btrcWaylandWindowRequestMode(w, FULL, true);
    CHECK(take(w->toplevel, 11).words[0] == 0 && !sent(w->toplevel, 11));
    uint32_t sync = take(1, 0).words[0];
    configure(w, 0, 0, false, true);
    expectNoChange(d);
    done(sync);
    configure(w, 640, 480, true, true);
    expectChange(d, w, FULL, true, REQUESTED);
    CHECK(btrcWaylandWindowWidth(w) == 640 && btrcWaylandWindowHeight(w) == 480);
    /* The person leaves full screen through the compositor. */
    configure(w, 0, 0, false, true);
    expectChange(d, w, FULL, false, USER);
    configure(w, 640, 480, true, true);
    expectChange(d, w, FULL, true, USER);
    forget();
    btrcWaylandWindowRequestMode(w, FULL, false);
    (void)take(w->toplevel, 12);
    done(take(1, 0).words[0]);
    configure(w, 0, 0, false, true);
    expectChange(d, w, FULL, false, REQUESTED);
    /* The compositor reads a request and keeps the window as it was. */
    forget();
    btrcWaylandWindowRequestMode(w, FULL, true);
    done(take(1, 0).words[0]);
    configure(w, 0, 0, false, true);
    expectChange(d, w, FULL, false, REFUSED);
    /* One that answers before the first callback, unchanged, and one that
     * sends no configure at all: the second callback declines the request. */
    for (int answers = 1; answers >= 0; answers--) {
        forget();
        btrcWaylandWindowRequestMode(w, FULL, true);
        uint32_t first = take(1, 0).words[0];
        if (answers) { configure(w, 0, 0, false, true); }
        done(first);
        expectNoChange(d);
        done(take(1, 0).words[0]);
        expectChange(d, w, FULL, false, REFUSED);
    }
    /* A request taken back before the compositor answered it: the change it
     * made in between is still the program's. */
    forget();
    btrcWaylandWindowRequestMode(w, FULL, true);
    btrcWaylandWindowRequestMode(w, FULL, false);
    CHECK(sent(w->toplevel, 11) && sent(w->toplevel, 12));
    configure(w, 640, 480, true, true);
    expectChange(d, w, FULL, true, REQUESTED);
    configure(w, 0, 0, false, true);
    expectChange(d, w, FULL, false, REQUESTED);
    forget();
    btrcWaylandWindowRequestMode(w, FULL, false);
    drain();
    CHECK(seenCount == 0);
    /* A hidden window keeps the request and sends it when it is shown. */
    CHECK(btrcWaylandWindowHide(w));
    btrcWaylandWindowRequestMode(w, FULL, true);
    CHECK(!sent(w->toplevel, 11));
    CHECK(btrcWaylandWindowShow(w));
    (void)take(w->toplevel, 11);
    configure(w, 640, 480, true, true);
    expectChange(d, w, FULL, true, REQUESTED);
    event(pointer, 0, (uint32_t[]){24, w->surface, 30 * 256, 40 * 256}, 4);
    event(keyboard, 1, (uint32_t[]){25, w->surface, 0}, 3);
    pump(d);
    /* A compositor that says it has no full screen. */
    event(w->toplevel, 3, (uint32_t[]){8, 1, 4}, 3);
    pump(d);
    CHECK(!btrcWaylandWindowSupportsMode(w, FULL));
    event(w->toplevel, 3, (uint32_t[]){8, 3, 4}, 3);
    pump(d);
    CHECK(btrcWaylandWindowSupportsMode(w, FULL));

    uint32_t held[3] = {0};
    if (modes) {
        BtrcShimEvent e;
        /* Pointer lock: asked for, then on only when the compositor says. */
        forget();
        btrcWaylandWindowRequestMode(w, LOCK, true);
        btrcWaylandWindowRequestMode(w, LOCK, true);
        Request lock = take(d->pointerConstraints, 1);
        CHECK(lock.words[1] == w->surface && lock.words[2] == pointer && lock.words[3] == 0 && lock.words[4] == 1);
        CHECK(!sent(d->pointerConstraints, 1));
        Request relative = take(d->relativePointerManager, 1);
        CHECK(relative.words[1] == pointer);
        event(relative.words[0], 0, (uint32_t[]){0, 1, 9 * 256, 9 * 256, 9 * 256, 9 * 256}, 6);
        expectNoChange(d);
        CHECK(!btrcWaylandWindowModeActive(w, LOCK));
        forget();
        event(lock.words[0], 0, NULL, 0);
        expectChange(d, w, LOCK, true, REQUESTED);
        CHECK(take(pointer, 0).words[1] == 0);
        /* Movement is the unaccelerated distance, added up while queued.
         * The pointer itself stays where it was held. */
        event(relative.words[0], 0, (uint32_t[]){0, 2, 50 * 256, 50 * 256, 3 * 256, (uint32_t)(-2 * 256)}, 6);
        event(relative.words[0], 0, (uint32_t[]){0, 3, 50 * 256, 50 * 256, 3 * 256, (uint32_t)(-2 * 256)}, 6);
        event(pointer, 2, (uint32_t[]){4, 99 * 256, 99 * 256}, 3);
        event(pointer, 3, (uint32_t[]){26, 5, 0x110, 1}, 4);
        pump(d);
        bool moved = false, pressed = false;
        while (btrcWaylandDisplayPop(d, &e)) {
            CHECK(e.type != BTRC_SHIM_EVENT_MOUSE_MOTION);
            if (e.type == BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE) {
                CHECK(!moved && e.window == w->id && e.x == 6 && e.y == -4 && e.timestampNs != 0);
                moved = true;
            }
            if (e.type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN) {
                CHECK(e.x == 30 && e.y == 40 && e.button == 1);
                pressed = true;
            }
        }
        CHECK(moved && pressed);
        /* The compositor unlocks with the keyboard still here: the person
         * did it. The cursor is back before the reason is known. */
        forget();
        event(lock.words[0], 1, NULL, 0);
        expectNoChange(d);
        CHECK(sent(lock.words[0], 0) && sent(relative.words[0], 0));
        CHECK(take(pointer, 0).words[1] == cursorSurface);
        done(take(1, 0).words[0]);
        expectChange(d, w, LOCK, false, USER);
        event(relative.words[0], 0, (uint32_t[]){0, 4, 256, 256, 256, 256}, 6);
        pump(d);
        while (btrcWaylandDisplayPop(d, &e)) { CHECK(e.type != BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE); }
        /* The keyboard leaves a locked window. */
        forget();
        btrcWaylandWindowRequestMode(w, LOCK, true);
        lock = take(d->pointerConstraints, 1);
        relative = take(d->relativePointerManager, 1);
        event(lock.words[0], 0, NULL, 0);
        expectChange(d, w, LOCK, true, REQUESTED);
        event(keyboard, 2, (uint32_t[]){27, w->surface}, 2);
        expectChange(d, w, LOCK, false, FOCUS_LOST);
        CHECK(sent(lock.words[0], 0) && sent(relative.words[0], 0));
        /* A window without the keyboard cannot take the pointer. */
        forget();
        btrcWaylandWindowRequestMode(w, LOCK, true);
        expectChange(d, w, LOCK, false, REFUSED);
        CHECK(!sent(d->pointerConstraints, 1));
        /* Unlocked first and the leave right after it: one event, and the
         * late answer to the sync changes nothing. */
        event(keyboard, 1, (uint32_t[]){28, w->surface, 0}, 3);
        pump(d);
        btrcWaylandWindowRequestMode(w, LOCK, true);
        lock = take(d->pointerConstraints, 1);
        event(lock.words[0], 0, NULL, 0);
        expectChange(d, w, LOCK, true, REQUESTED);
        forget();
        event(lock.words[0], 1, NULL, 0);
        event(keyboard, 2, (uint32_t[]){29, w->surface}, 2);
        expectChange(d, w, LOCK, false, FOCUS_LOST);
        done(take(1, 0).words[0]);
        expectNoChange(d);
        /* A lock still waiting ends as refused when the keyboard leaves,
         * and silently when the program takes the request back. */
        event(keyboard, 1, (uint32_t[]){30, w->surface, 0}, 3);
        pump(d);
        btrcWaylandWindowRequestMode(w, LOCK, true);
        lock = take(d->pointerConstraints, 1);
        event(keyboard, 2, (uint32_t[]){31, w->surface}, 2);
        expectChange(d, w, LOCK, false, REFUSED);
        CHECK(sent(lock.words[0], 0));
        event(keyboard, 1, (uint32_t[]){32, w->surface, 0}, 3);
        pump(d);
        btrcWaylandWindowRequestMode(w, LOCK, true);
        lock = take(d->pointerConstraints, 1);
        btrcWaylandWindowRequestMode(w, LOCK, false);
        expectNoChange(d);
        CHECK(sent(lock.words[0], 0));
        /* The program lets go of a lock that is on. */
        btrcWaylandWindowRequestMode(w, LOCK, true);
        lock = take(d->pointerConstraints, 1);
        event(lock.words[0], 0, NULL, 0);
        expectChange(d, w, LOCK, true, REQUESTED);
        btrcWaylandWindowRequestMode(w, LOCK, false);
        expectChange(d, w, LOCK, false, REQUESTED);
        CHECK(sent(lock.words[0], 0));

        /* Keyboard grab: a compositor that has not said active has not
         * grabbed, and may take the keyboard away to ask the person. */
        forget();
        btrcWaylandWindowRequestMode(w, GRAB, true);
        btrcWaylandWindowRequestMode(w, GRAB, true);
        Request grab = take(d->shortcutsInhibitManager, 1);
        CHECK(grab.words[1] == w->surface && grab.words[2] == seat && !sent(d->shortcutsInhibitManager, 1));
        event(keyboard, 2, (uint32_t[]){33, w->surface}, 2);
        event(keyboard, 1, (uint32_t[]){34, w->surface, 0}, 3);
        expectNoChange(d);
        CHECK(!btrcWaylandWindowModeActive(w, GRAB) && !sent(grab.words[0], 0));
        event(grab.words[0], 0, NULL, 0);
        expectChange(d, w, GRAB, true, REQUESTED);
        /* The person turns it off through the compositor. */
        forget();
        event(grab.words[0], 1, NULL, 0);
        expectNoChange(d);
        CHECK(sent(grab.words[0], 0));
        done(take(1, 0).words[0]);
        expectChange(d, w, GRAB, false, USER);
        /* The compositor declines a grab still waiting. */
        btrcWaylandWindowRequestMode(w, GRAB, true);
        grab = take(d->shortcutsInhibitManager, 1);
        event(grab.words[0], 1, NULL, 0);
        expectChange(d, w, GRAB, false, REFUSED);
        /* The keyboard leaves a grabbed window; a request without the
         * keyboard is refused. */
        btrcWaylandWindowRequestMode(w, GRAB, true);
        grab = take(d->shortcutsInhibitManager, 1);
        event(grab.words[0], 0, NULL, 0);
        expectChange(d, w, GRAB, true, REQUESTED);
        event(keyboard, 2, (uint32_t[]){35, w->surface}, 2);
        expectChange(d, w, GRAB, false, FOCUS_LOST);
        CHECK(sent(grab.words[0], 0));
        forget();
        btrcWaylandWindowRequestMode(w, GRAB, true);
        expectChange(d, w, GRAB, false, REFUSED);
        CHECK(!sent(d->shortcutsInhibitManager, 1));
        /* The program gives a grab back. */
        event(keyboard, 1, (uint32_t[]){36, w->surface, 0}, 3);
        pump(d);
        btrcWaylandWindowRequestMode(w, GRAB, true);
        grab = take(d->shortcutsInhibitManager, 1);
        event(grab.words[0], 0, NULL, 0);
        expectChange(d, w, GRAB, true, REQUESTED);
        btrcWaylandWindowRequestMode(w, GRAB, false);
        expectChange(d, w, GRAB, false, REQUESTED);
        CHECK(sent(grab.words[0], 0));

        /* Destroying the window ends both modes with their objects and
         * without events. */
        btrcWaylandWindowRequestMode(w, LOCK, true);
        btrcWaylandWindowRequestMode(w, GRAB, true);
        lock = take(d->pointerConstraints, 1);
        relative = take(d->relativePointerManager, 1);
        grab = take(d->shortcutsInhibitManager, 1);
        event(lock.words[0], 0, NULL, 0);
        event(grab.words[0], 0, NULL, 0);
        pump(d);
        while (btrcWaylandDisplayPop(d, &e)) { }
        CHECK(btrcWaylandWindowModeActive(w, LOCK) && btrcWaylandWindowModeActive(w, GRAB));
        held[0] = lock.words[0];
        held[1] = relative.words[0];
        held[2] = grab.words[0];
    }
    uint32_t surface = w->surface;
    uint32_t managers[] = {d->pointerConstraints, d->relativePointerManager, d->shortcutsInhibitManager};
    forget();
    btrcWaylandWindowDestroy(w);
    int mode, reason;
    bool on;
    CHECK(!modeChange(d, &mode, &on, &reason));
    for (size_t i = 0; modes && i < 3; i++) { CHECK(sent(held[i], 0)); }
    CHECK(sent(surface, 0));
    forget();
    btrcWaylandDisplayClose(d);
    for (size_t i = 0; modes && i < 3; i++) { CHECK(sent(managers[i], 0)); }
    close(server);
}

int main(void) {
    scenario(true, true);
    scenario(false, true);
    scenario(false, false);
    puts("window modes ok");
    return 0;
}
