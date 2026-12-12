#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "../../Shim/ShimBuiltinNames.h"
#include "Client.h"
#include "Keymap.h"
#include "Cursor.h"
#include "Clipboard.h"
#include "TextInput.h"
#include "TouchInput.h"

#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

/* A mode one seat holds for one window: the pointer lock
 * (zwp_locked_pointer_v1, with the one-shot lifetime) or the keyboard grab
 * (zwp_keyboard_shortcuts_inhibitor_v1). It is asked for while `object`
 * waits for the compositor, on once the compositor said locked or active,
 * and ending while `ended` waits.
 *
 * Neither protocol says why the compositor took a mode away, so the reason
 * is worked out: on unlocked or inactive the object is destroyed and a
 * wl_display.sync is sent, and when it is done the mode is reported off with
 * FOCUS_LOST if the seat's keyboard has left the window by then, else USER.
 * A keyboard leave that arrives first ends the mode with FOCUS_LOST at once.
 * A destroyed object cannot turn on again, which makes the grab one shot as
 * the lock is. */
typedef struct {
    BtrcWaylandWindow *window;
    uint32_t object;
    uint32_t ended;
    bool on;
} SeatMode;

struct BtrcWaylandSeat {
    BtrcWaylandDisplay *display;
    BtrcWaylandSeat *next;
    uint32_t name;
    uint32_t object;
    uint32_t version;
    uint32_t pointer;
    uint32_t pointerSerial;
    uint32_t pointerSurface;
    BtrcWaylandCursor cursor;
    /* Whether the cursor now shown is the one for the window's content. */
    bool cursorOnContent;
    SeatMode lock;
    /* zwp_relative_pointer_v1, alive as long as the lock's object. */
    uint32_t relative;
    SeatMode grab;
    BtrcWaylandClipboard clipboard;
    BtrcWaylandTextInput text;
    BtrcWaylandTouchInput touches;
    uint32_t keyboard;
    uint32_t modifiers;
    uint32_t active;
    uint32_t group;
    int repeatDelay;
    int repeatRate;
    uint32_t repeatCode;
    long long nextRepeat;
    BtrcWaylandKeymap *keymap;
    BtrcWaylandWindow *pointerFocus;
    BtrcWaylandWindow *keyboardFocus;
    float x;
    float y;
    float axis[2];
    int discrete[2];
    unsigned source;
    uint32_t clickTime;
    uint32_t clickWindow;
    unsigned clickButton;
    unsigned clicks;
    float clickX;
    float clickY;
};

static bool overContent(const BtrcWaylandSeat *s) {
    const BtrcWaylandWindow *w = s->pointerFocus;
    return w && s->pointerSurface == w->surface && s->y >= 0;
}

/* Show the cursor the window under the pointer asks for. The pointer image
 * is undefined when a pointer enters a surface, so this runs at every enter
 * as well as at every change. Nothing is drawn while the seat's lock is on
 * or the window asked for BTRC_SHIM_CURSOR_NONE; a menu and the menu bar are
 * not content and keep the default arrow. */
static bool seatCursor(BtrcWaylandSeat *s) {
    BtrcWaylandWindow *w = s->pointerFocus;
    if (!w || !s->pointer) { return true; }
    BtrcWaylandDisplay *d = s->display;
    s->cursorOnContent = overContent(s);
    if (s->lock.on && s->lock.window == w) { return btrcWaylandCursorHide(d, s->pointer, s->pointerSerial); }
    if (!s->cursorOnContent) { return btrcWaylandCursorApply(d, &s->cursor, s->pointer, s->pointerSerial, BTRC_SHIM_CURSOR_DEFAULT); }
    if (w->customCursor) { return btrcWaylandCursorApplyImage(d, &s->cursor, s->pointer, s->pointerSerial, &w->customCursorImage); }
    if (w->cursor == BTRC_SHIM_CURSOR_NONE) { return btrcWaylandCursorHide(d, s->pointer, s->pointerSerial); }
    return btrcWaylandCursorApply(d, &s->cursor, s->pointer, s->pointerSerial, w->cursor);
}

/* A seat with a keyboard is at the window it has entered. One without takes
 * the toplevel's activated state. */
static bool seatActive(const BtrcWaylandSeat *s, const BtrcWaylandWindow *w) {
    return s->keyboard ? s->keyboardFocus == w : w->activated;
}

static void dropObject(BtrcWaylandWire *wire, uint32_t *object) {
    if (!*object) { return; }
    btrcWaylandSend(wire, *object, 0, ""); /* destroy, in each of the three interfaces */
    btrcWaylandRetire(wire, *object);
    *object = 0;
}

/* Destroy what a mode holds and say nothing. */
static void dropMode(BtrcWaylandSeat *s, SeatMode *m) {
    BtrcWaylandWire *wire = s->display->wire;
    dropObject(wire, &m->object);
    if (m == &s->lock) { dropObject(wire, &s->relative); }
    if (m->ended) { btrcWaylandRetire(wire, m->ended); }
    *m = (SeatMode){0};
}

/* End a mode and report it off. One the compositor never turned on was only
 * a request, and its end answers that request as refused. */
static bool endMode(BtrcWaylandSeat *s, SeatMode *m, int reason) {
    BtrcWaylandWindow *w = m->window;
    if (!w) { return true; }
    bool told = m->on || m->ended;
    bool lock = m == &s->lock;
    dropMode(s, m);
    return (!lock || seatCursor(s)) &&
        btrcWaylandWindowModeChanged(w, lock ? BTRC_SHIM_WINDOW_MODE_POINTER_LOCK : BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB,
                                     false, told ? reason : BTRC_SHIM_WINDOW_MODE_REFUSED);
}

/* The window stopped being the seat's active window. A lock ends, asked for
 * or on. A grab ends only once the window was told it is on: a compositor
 * may take the keyboard to ask the person about a grab still waiting. */
static bool seatUnfocused(BtrcWaylandSeat *s, BtrcWaylandWindow *w) {
    if (s->lock.window == w && !endMode(s, &s->lock, BTRC_SHIM_WINDOW_MODE_FOCUS_LOST)) { return false; }
    return s->grab.window != w || !(s->grab.on || s->grab.ended) || endMode(s, &s->grab, BTRC_SHIM_WINDOW_MODE_FOCUS_LOST);
}

static bool modeEnded(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *e) {
    BtrcWaylandSeat *s = owner;
    if (opcode) { return false; }
    (void)btrcWaylandUint(e);
    SeatMode *m = id == s->lock.ended ? &s->lock : id == s->grab.ended ? &s->grab : NULL;
    if (!m) { btrcWaylandRetire(e->wire, id); return true; }
    return endMode(s, m, seatActive(s, m->window) ? BTRC_SHIM_WINDOW_MODE_USER : BTRC_SHIM_WINDOW_MODE_FOCUS_LOST);
}

/* zwp_locked_pointer_v1 sends locked and unlocked; the shortcuts inhibitor
 * sends active and inactive. Both pairs are opcodes 0 and 1. */
static bool modeEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *e) {
    (void)e;
    BtrcWaylandSeat *s = owner;
    if (opcode > 1) { return false; }
    SeatMode *m = object == s->lock.object ? &s->lock : object == s->grab.object ? &s->grab : NULL;
    if (!m) { return true; }
    bool lock = m == &s->lock;
    if (opcode == 0) {
        if (m->on) { return true; }
        m->on = true;
        return (!lock || seatCursor(s)) &&
            btrcWaylandWindowModeChanged(m->window, lock ? BTRC_SHIM_WINDOW_MODE_POINTER_LOCK : BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB,
                                         true, BTRC_SHIM_WINDOW_MODE_REQUESTED);
    }
    if (!m->on) { return endMode(s, m, BTRC_SHIM_WINDOW_MODE_REFUSED); }
    BtrcWaylandWire *wire = s->display->wire;
    m->on = false;
    dropObject(wire, &m->object);
    if (lock) { dropObject(wire, &s->relative); }
    m->ended = btrcWaylandObject(wire, "wl_callback", s, modeEnded, 0);
    return m->ended && btrcWaylandSend(wire, 1, 0, "u", m->ended) && (!lock || seatCursor(s));
}

/* zwp_relative_pointer_v1.relative_motion: a time in microseconds from a
 * base the protocol leaves open, the accelerated distance, then the
 * unaccelerated one, which is what a held pointer reports. The event is
 * stamped when it is queued, as pointer motion is. */
static bool relativeEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *e) {
    BtrcWaylandSeat *s = owner;
    if (opcode) { return false; }
    for (int i = 0; i < 4; i++) { (void)btrcWaylandUint(e); }
    float dx = btrcWaylandInt(e) / 256.f;
    float dy = btrcWaylandInt(e) / 256.f;
    if (object != s->relative || !s->lock.on || (dx == 0 && dy == 0)) { return true; }
    return btrcWaylandQueueEvent(s->display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE,
        .window = s->lock.window->id, .x = dx, .y = dy, .modifiers = s->modifiers});
}

void btrcWaylandSeatRequestMode(BtrcWaylandWindow *w, int mode, bool on) {
    BtrcWaylandDisplay *d = w->display;
    bool lock = mode == BTRC_SHIM_WINDOW_MODE_POINTER_LOCK;
    BtrcWaylandSeat *holder = NULL, *taker = NULL;
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if ((lock ? s->lock.window : s->grab.window) == w) { holder = s; }
        if (!(lock ? s->pointer : s->keyboard) || !seatActive(s, w)) { continue; }
        if (!taker || (lock && s->pointerFocus == w && taker->pointerFocus != w)) { taker = s; }
    }
    if (holder) {
        SeatMode *held = lock ? &holder->lock : &holder->grab;
        if (!held->ended) {
            if (on) { return; }
            if (!held->on) { dropMode(holder, held); }
            else if (!endMode(holder, held, BTRC_SHIM_WINDOW_MODE_REQUESTED)) { d->failed = true; }
            return;
        }
        /* The compositor has ended it and the reason is still being worked
         * out. Off is where it is heading; on needs that end told first. */
        if (!on) { return; }
        if (!endMode(holder, held, seatActive(holder, w) ? BTRC_SHIM_WINDOW_MODE_USER : BTRC_SHIM_WINDOW_MODE_FOCUS_LOST)) {
            d->failed = true;
            return;
        }
    }
    if (!on) { return; }
    /* Only a mapped window that a seat is at can take either mode. */
    if (!(lock ? d->pointerConstraints && d->relativePointerManager : d->shortcutsInhibitManager) || !taker || !w->mapped) {
        if (!btrcWaylandWindowModeChanged(w, mode, false, BTRC_SHIM_WINDOW_MODE_REFUSED)) { d->failed = true; }
        return;
    }
    SeatMode *m = lock ? &taker->lock : &taker->grab;
    if (!endMode(taker, m, BTRC_SHIM_WINDOW_MODE_FOCUS_LOST)) { d->failed = true; return; }
    BtrcWaylandWire *wire = d->wire;
    bool sent;
    m->window = w;
    if (lock) {
        m->object = btrcWaylandObject(wire, "zwp_locked_pointer_v1", taker, modeEvent, 0);
        taker->relative = btrcWaylandObject(wire, "zwp_relative_pointer_v1", taker, relativeEvent, 0);
        /* lock_pointer(id, surface, pointer, no region, lifetime oneshot). */
        sent = m->object && taker->relative &&
            btrcWaylandSend(wire, d->pointerConstraints, 1, "uuuuu", m->object, w->surface, taker->pointer, 0u, 1u) &&
            btrcWaylandSend(wire, d->relativePointerManager, 1, "uu", taker->relative, taker->pointer);
    } else {
        m->object = btrcWaylandObject(wire, "zwp_keyboard_shortcuts_inhibitor_v1", taker, modeEvent, 0);
        sent = m->object && btrcWaylandSend(wire, d->shortcutsInhibitManager, 1, "uuu", m->object, w->surface, taker->object);
    }
    if (!sent) { d->failed = true; }
}

bool btrcWaylandSeatsDeactivated(BtrcWaylandDisplay *d, BtrcWaylandWindow *w) {
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (!s->keyboard && !seatUnfocused(s, w)) { return false; }
    }
    return true;
}

static bool pointerMessage(BtrcWaylandSeat *s, unsigned type, unsigned button, unsigned clicks, bool down) {
    if (!s->pointerFocus) { return true; }
    BtrcShimEvent event = {.type = type, .window = s->pointerFocus->id,
        .x = s->x, .y = s->y, .button = button, .clicks = clicks, .down = down, .modifiers = s->modifiers};
    if (s->pointerSurface != s->pointerFocus->surface) { return btrcWaylandMenuPointer(s->pointerFocus, s->pointerSurface, &event); }
    return btrcWaylandQueueEvent(s->display, event);
}

static bool emitAxis(BtrcWaylandSeat *s) {
    bool smooth = s->source == 1 || s->source == 2;
    float dx = !smooth && s->discrete[1] ? (float)s->discrete[1] : s->axis[1];
    float dy = !smooth && s->discrete[0] ? (float)s->discrete[0] : s->axis[0];
    s->axis[0] = s->axis[1] = 0;
    s->discrete[0] = s->discrete[1] = 0;
    s->source = 0;
    if (!s->pointerFocus || (dx == 0 && dy == 0)) { return true; }
    BtrcShimEvent event = {.type = BTRC_SHIM_EVENT_MOUSE_WHEEL, .window = s->pointerFocus->id,
        .x = s->x, .y = s->y, .wheelX = dx, .wheelY = -dy, .data1 = smooth, .modifiers = s->modifiers};
    if (s->pointerSurface != s->pointerFocus->surface) { return btrcWaylandMenuPointer(s->pointerFocus, s->pointerSurface, &event); }
    return btrcWaylandQueueEvent(s->display, event);
}

static bool pointerEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *e) {
    (void)object;
    BtrcWaylandSeat *s = owner;
    switch (opcode) {
    case 0:
        s->pointerSerial = btrcWaylandUint(e);
        s->pointerSurface = btrcWaylandUint(e);
        s->pointerFocus = btrcWaylandSurfaceWindow(s->display, s->pointerSurface);
        s->x = btrcWaylandInt(e) / 256.f;
        s->y = btrcWaylandInt(e) / 256.f;
        if (s->pointerFocus && s->pointerSurface == s->pointerFocus->surface) s->y -= s->pointerFocus->barHeight;
        return seatCursor(s) && pointerMessage(s, BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER, 0, 0, false);
    case 1:
        (void)btrcWaylandUint(e);
        (void)btrcWaylandUint(e);
        if (!pointerMessage(s, BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE, 0, 0, false)) { return false; }
        s->pointerFocus = NULL;
        return true;
    case 2: {
        (void)btrcWaylandUint(e);
        float x = btrcWaylandInt(e) / 256.f;
        float y = btrcWaylandInt(e) / 256.f;
        /* A held pointer stays where it was held: buttons and the wheel
         * report that place, and movement arrives as relative motion only. */
        if (s->lock.on && s->lock.window == s->pointerFocus) { return true; }
        s->x = x;
        s->y = y;
        if (s->pointerFocus && s->pointerSurface == s->pointerFocus->surface) s->y -= s->pointerFocus->barHeight;
        if (s->pointerFocus && overContent(s) != s->cursorOnContent && !seatCursor(s)) { return false; }
        return pointerMessage(s, BTRC_SHIM_EVENT_MOUSE_MOTION, 0, 0, false);
    }
    case 3: {
        uint32_t serial = btrcWaylandUint(e);
        if (!btrcWaylandClipboardSerial(&s->clipboard, serial)) { return false; }
        uint32_t time = btrcWaylandUint(e);
        unsigned code = btrcWaylandUint(e);
        bool down = btrcWaylandUint(e) != 0;
        if (down && s->pointerFocus) { s->pointerFocus->activationSeat = s->object; s->pointerFocus->activationSerial = serial; }
        unsigned button = code == BTN_LEFT ? 1 : code == BTN_MIDDLE ? 2 : code == BTN_RIGHT ? 3 : code == BTN_SIDE ? 4 : code == BTN_EXTRA ? 5 : 0;
        if (down && s->pointerFocus) {
            uint32_t doubleClickMs = 400u;
            const char *overrideMs = getenv("BTRC_DOUBLE_CLICK_MS");
            if (overrideMs && *overrideMs) {
                char *end = NULL;
                unsigned long parsed = strtoul(overrideMs, &end, 10);
                if (end != overrideMs && *end == '\0' && parsed >= 100ul && parsed <= 2000ul) {
                    doubleClickMs = (uint32_t)parsed;
                }
            }
            float dx = s->x - s->clickX;
            float dy = s->y - s->clickY;
            s->clicks = s->clickButton == button && s->clickWindow == s->pointerFocus->id && time - s->clickTime < doubleClickMs && dx*dx + dy*dy <= 25 ? s->clicks + 1 : 1;
            s->clickTime = time;
            s->clickWindow = s->pointerFocus->id;
            s->clickX = s->x;
            s->clickY = s->y;
            s->clickButton = button;
        }
        return pointerMessage(s, down ? BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN : BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, button, s->clicks, down);
    }
    case 4: {
        (void)btrcWaylandUint(e);
        unsigned axis = btrcWaylandUint(e);
        float value = btrcWaylandInt(e) / 256.f;
        if (axis < 2) { s->axis[axis] += value; }
        return s->version >= 5 || emitAxis(s);
    }
    case 5: return emitAxis(s);
    case 6: s->source = btrcWaylandUint(e); return true;
    case 7: (void)btrcWaylandUint(e); (void)btrcWaylandUint(e); return true;
    case 8: {
        unsigned axis = btrcWaylandUint(e);
        int value = btrcWaylandInt(e);
        if (axis < 2) { s->discrete[axis] = value; }
        return true;
    }
    default: return false;
    }
}

static bool focus(BtrcWaylandSeat *s, BtrcWaylandWindow *window) {
    if (s->keyboardFocus == window) { return true; }
    BtrcWaylandWindow *left = s->keyboardFocus;
    if (left && !btrcWaylandQueueEvent(s->display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST, .window = left->id})) { return false; }
    s->nextRepeat = 0;
    s->keyboardFocus = window;
    if (left && !seatUnfocused(s, left)) { return false; }
    return !window || btrcWaylandQueueEvent(s->display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED, .window = window->id});
}

static bool sendKey(BtrcWaylandSeat *s, uint32_t code, BtrcWaylandKey key, bool down, bool repeat) {
    unsigned id = s->keyboardFocus->id;
    if (!btrcWaylandQueueEvent(s->display, (BtrcShimEvent){
            .key = key.key, .scancode = key.scancode,
            .physicalSet = BTRC_SHIM_PHYSICAL_XKB, .physicalCode = code + 8u,
            .type = down ? BTRC_SHIM_EVENT_KEY_DOWN : BTRC_SHIM_EVENT_KEY_UP,
            .window = id, .down = down, .repeat = repeat, .data1 = (int)code, .modifiers = s->modifiers})) { return false; }
    if (!down || !key.text[0]) { return true; }
    BtrcShimEvent text = {.type = BTRC_SHIM_EVENT_TEXT_INPUT, .window = id, .text = key.text};
    if (s->keyboardFocus->textInput) { return btrcWaylandQueueEvent(s->display, text); }
    /* A pointer press can focus an editor in this very dispatch batch. The
     * public event loop enables window text input after it sees the focus
     * event. Give the focused native editor these intervening keystrokes. */
    bool handled = false;
    return !s->display->routeInput || s->display->routeInput(s->display, &text, &handled);
}

/* Runs evdev key `code` through the first seat's keymap as a press and a
 * release on `window`, as the keyboard events of that seat would. */
bool btrcWaylandDeliverKey(BtrcWaylandWindow *window, uint32_t code) {
    BtrcWaylandSeat *s = window->display->seats;
    while (s && !s->keymap) { s = s->next; }
    if (!s) { return false; }
    BtrcWaylandWindow *focused = s->keyboardFocus;
    s->keyboardFocus = window;
    BtrcWaylandKey key = btrcWaylandKey(s->keymap, code, s->active, s->group);
    bool sent = sendKey(s, code, key, true, false) && sendKey(s, code, key, false, false);
    s->keyboardFocus = focused;
    return sent;
}

int btrcWaylandRepeatTimeout(BtrcWaylandDisplay *d, int timeout) {
    long long now = btrcWaylandMilliseconds();
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (!s->nextRepeat) { continue; }
        long long left = s->nextRepeat - now;
        if (left <= 0) { return 0; }
        if (timeout < 0 || left < timeout) { timeout = (int)left; }
    }
    return timeout;
}

int btrcWaylandSendRepeats(BtrcWaylandDisplay *d) {
    int sent = 0;
    long long now = btrcWaylandMilliseconds();
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (!s->keyboardFocus || !s->nextRepeat || s->nextRepeat > now) { continue; }
        BtrcWaylandKey key = btrcWaylandKey(s->keymap, s->repeatCode, s->active, s->group);
        if (!sendKey(s, s->repeatCode, key, true, true)) { return -1; }
        /* Keep the loop responsive after suspension or an application stall. */
        s->nextRepeat = now + (s->repeatRate > 1000 ? 1 : 1000 / s->repeatRate);
        sent = 1;
    }
    return sent;
}

static bool keyboardEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *e) {
    (void)object;
    BtrcWaylandSeat *s = owner;
    switch (opcode) {
    case 0: {
        uint32_t format = btrcWaylandUint(e);
        int fd = btrcWaylandFd(e);
        uint32_t size = btrcWaylandUint(e);
        if (fd < 0) { return false; }
        s->nextRepeat = 0;
        btrcWaylandKeymapFree(s->keymap);
        s->keymap = format == 1 ? btrcWaylandKeymapRead(fd, size) : NULL;
        close(fd);
        return true;
    }
    case 1: {
        s->clipboard.lostFocus = false;
        if (!btrcWaylandClipboardSerial(&s->clipboard, btrcWaylandUint(e))) { return false; }
        uint32_t surface = btrcWaylandUint(e);
        uint32_t length;
        (void)btrcWaylandArray(e, &length);
        return !(length & 3u) && focus(s, btrcWaylandSurfaceWindow(s->display, surface));
    }
    case 2:
        (void)btrcWaylandUint(e);
        (void)btrcWaylandUint(e);
        s->clipboard.hasSerial = false;
        s->clipboard.lostFocus = true;
        return focus(s, NULL);
    case 3: {
        uint32_t serial = btrcWaylandUint(e);
        if (!btrcWaylandClipboardSerial(&s->clipboard, serial)) { return false; }
        (void)btrcWaylandUint(e);
        unsigned keycode = btrcWaylandUint(e);
        bool down = btrcWaylandUint(e) != 0;
        if (!s->keyboardFocus) { return true; }
        if (down) { s->keyboardFocus->activationSeat = s->object; s->keyboardFocus->activationSerial = serial; }
        BtrcWaylandKey key = btrcWaylandKey(s->keymap, keycode, s->active, s->group);
        if (down && key.repeats && s->repeatRate) {
            s->repeatCode = keycode;
            s->nextRepeat = btrcWaylandMilliseconds() + s->repeatDelay;
        } else if (!down && keycode == s->repeatCode) { s->nextRepeat = 0; }
        return sendKey(s, keycode, key, down, false);
    }
    case 4: {
        (void)btrcWaylandUint(e);
        uint32_t active = btrcWaylandUint(e);
        active |= btrcWaylandUint(e);
        active |= btrcWaylandUint(e);
        s->active = active;
        s->group = btrcWaylandUint(e);
        s->modifiers = (active & 1 ? BTRC_SHIM_MOD_SHIFT : 0) | (active & 4 ? BTRC_SHIM_MOD_CTRL : 0) |
            (active & 8 ? BTRC_SHIM_MOD_ALT : 0) | (active & 64 ? BTRC_SHIM_MOD_GUI : 0);
        s->display->modifiers = s->modifiers;
        return true;
    }
    case 5:
        s->repeatRate = btrcWaylandInt(e);
        s->repeatDelay = btrcWaylandInt(e);
        s->nextRepeat = 0;
        return s->repeatRate >= 0 && s->repeatDelay >= 0;
    default: return false;
    }
}

static void dropDevice(BtrcWaylandSeat *s, uint32_t *device, unsigned opcode) {
    if (*device) {
        if (s->version >= 3) { btrcWaylandSend(s->display->wire, *device, opcode, ""); }
        btrcWaylandRetire(s->display->wire, *device);
        *device = 0;
    }
}

static bool seatEvent(void *owner, uint32_t id, unsigned opcode, BtrcWaylandEvent *event) {
    BtrcWaylandSeat *s = owner;
    if (opcode == 1) { (void)btrcWaylandString(event); return true; }
    if (opcode) { return false; }
    uint32_t capabilities = btrcWaylandUint(event);
    if ((capabilities & 1) && !s->pointer) {
        s->pointer = btrcWaylandObject(event->wire, "wl_pointer", s, pointerEvent, 0);
        if (!s->pointer || !btrcWaylandSend(event->wire, id, 0, "u", s->pointer)) { return false; }
    } else if (!(capabilities & 1)) {
        /* The device that was held is gone. */
        if (!endMode(s, &s->lock, BTRC_SHIM_WINDOW_MODE_USER)) { return false; }
        btrcWaylandCursorClose(s->display, &s->cursor);
        dropDevice(s, &s->pointer, 1);
        s->pointerFocus = NULL;
    }
    if (!btrcWaylandTouchDevices(&s->touches,(capabilities & 4) != 0,s->pointer,s->version)) return false;
    if ((capabilities & 2) && !s->keyboard) {
        s->keyboard = btrcWaylandObject(event->wire, "wl_keyboard", s, keyboardEvent, 1u);
        if (!s->keyboard || !btrcWaylandSend(event->wire, id, 1, "u", s->keyboard)) { return false; }
    } else if (!(capabilities & 2)) {
        if (!endMode(s, &s->grab, BTRC_SHIM_WINDOW_MODE_USER)) { return false; }
        dropDevice(s, &s->keyboard, 0);
        return focus(s, NULL);
    }
    return true;
}

bool btrcWaylandSeatBind(BtrcWaylandDisplay *d, uint32_t name, uint32_t version) {
    BtrcWaylandSeat *s = calloc(1, sizeof(*s));
    if (!s) { return false; }
    s->display = d;
    s->name = name;
    s->repeatDelay = 600;
    s->repeatRate = 25;
    s->version = version < 7 ? version : 7;
    s->object = btrcWaylandObject(d->wire, "wl_seat", s, seatEvent, 0);
    s->touches = (BtrcWaylandTouchInput){.display=d,.seat=s->object,.name=name};
    s->next = d->seats;
    d->seats = s;
    return s->object && btrcWaylandSend(d->wire, d->registry, 0, "usuu", name, "wl_seat", s->version, s->object) &&
        btrcWaylandTextBind(&s->text, d, s->object) && btrcWaylandClipboardBind(&s->clipboard, d, s->object);
}

void btrcWaylandSeatRemove(BtrcWaylandDisplay *d, uint32_t name) {
    BtrcWaylandSeat **where = &d->seats;
    while (*where && (*where)->name != name) { where = &(*where)->next; }
    if (!*where) { return; }
    BtrcWaylandSeat *s = *where;
    *where = s->next;
    for (BtrcWaylandWindow *w = d->windows; w; w = w->next) {
        if (w->activationSeat == s->object) { w->activationSeat = 0; w->activationSerial = 0; }
    }
    /* The seat is gone, and what it held with it. */
    if (!endMode(s, &s->lock, BTRC_SHIM_WINDOW_MODE_USER) || !endMode(s, &s->grab, BTRC_SHIM_WINDOW_MODE_USER)) { d->failed = true; }
    btrcWaylandTouchDevices(&s->touches,false,0,s->version);
    btrcWaylandTouchForget(&s->touches,NULL);
    btrcWaylandTextClose(&s->text);
    btrcWaylandClipboardClose(&s->clipboard);
    btrcWaylandCursorClose(s->display, &s->cursor);
    dropDevice(s, &s->pointer, 1);
    dropDevice(s, &s->keyboard, 0);
    if (s->version >= 5) { btrcWaylandSend(d->wire, s->object, 3, ""); }
    btrcWaylandRetire(d->wire, s->object);
    btrcWaylandKeymapFree(s->keymap);
    free(s);
}

bool btrcWaylandBindGestures(BtrcWaylandDisplay *d) {
    for (BtrcWaylandSeat *s=d->seats; s; s=s->next) {
        if (!btrcWaylandTouchDevices(&s->touches,s->touches.touch != 0,s->pointer,s->version)) return false;
    }
    return true;
}

bool btrcWaylandBindClipboards(BtrcWaylandDisplay *d) {
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (!btrcWaylandClipboardBind(&s->clipboard, d, s->object)) { return false; }
    }
    return true;
}

BtrcWaylandClipboard *btrcWaylandActiveClipboard(BtrcWaylandDisplay *d) {
    if (!d || !d->seats) { return NULL; }
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) { if (s->keyboardFocus) { return &s->clipboard; } }
    return &d->seats->clipboard;
}

bool btrcWaylandBindTextInputs(BtrcWaylandDisplay *d) {
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (!btrcWaylandTextBind(&s->text, d, s->object)) { return false; }
    }
    return true;
}

void btrcWaylandUpdateTextInputs(BtrcWaylandWindow *w, bool reset) {
    for (BtrcWaylandSeat *s = w->display->seats; s; s = s->next) {
        if (s->text.focus == w && !btrcWaylandTextUpdate(&s->text, reset)) { w->display->failed = true; }
    }
}

static void showWindowCursor(BtrcWaylandWindow *w) {
    for (BtrcWaylandSeat *s = w->display->seats; s; s = s->next) {
        if (s->pointerFocus == w && !seatCursor(s)) { w->display->failed = true; }
    }
}

/* Put a pixel cursor, or none, in the window, show it, and only then let go
 * of the buffer the cursor surface was showing. */
static void replacePixelCursor(BtrcWaylandWindow *w, const BtrcWaylandCursorSource *source, const BtrcWaylandCursorImage *image) {
    BtrcWaylandCursorSource oldSource = w->customCursorSource;
    BtrcWaylandCursorImage oldImage = w->customCursorImage;
    w->customCursor = image != NULL;
    w->customCursorSource = source ? *source : (BtrcWaylandCursorSource){0};
    w->customCursorImage = image ? *image : (BtrcWaylandCursorImage){0};
    showWindowCursor(w);
    btrcWaylandCursorDestroyBuffer(w->display, oldImage.buffer);
    if (oldSource.rgba != w->customCursorSource.rgba) { free(oldSource.rgba); }
}

void btrcWaylandWindowCursor(BtrcWaylandWindow *w, int kind) {
    if (!w->customCursor && kind == w->cursor) { return; }
    w->cursor = kind;
    replacePixelCursor(w, NULL, NULL);
}

bool btrcWaylandWindowPixelCursor(BtrcWaylandWindow *w, const unsigned char *rgba, int width, int height, int hotX, int hotY, double scale) {
    if (!w) { return false; }
    if (!rgba || width <= 0 || height <= 0) {
        if (w->customCursor) { replacePixelCursor(w, NULL, NULL); }
        return true;
    }
    if (width > 256 || height > 256) { return false; }
    size_t bytes = (size_t)width * (size_t)height * 4u;
    BtrcWaylandCursorSource source = {malloc(bytes), width, height, hotX, hotY, scale};
    BtrcWaylandCursorImage image;
    if (!source.rgba) { return false; }
    memcpy(source.rgba, rgba, bytes);
    if (!btrcWaylandCursorBuildImage(w->display, &source, w->scale, &image)) {
        free(source.rgba);
        return false;
    }
    replacePixelCursor(w, &source, &image);
    return true;
}

bool btrcWaylandWindowCursorRescale(BtrcWaylandWindow *w) {
    BtrcWaylandCursorSource source = w->customCursorSource;
    BtrcWaylandCursorImage image;
    if (!w->customCursor || !w->customCursorImage.resampled) { return true; }
    if (!btrcWaylandCursorBuildImage(w->display, &source, w->scale, &image)) { return false; }
    replacePixelCursor(w, &source, &image);
    return true;
}

bool btrcWaylandPointerPosition(BtrcWaylandDisplay *d, uint32_t window, double *x, double *y) {
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (s->pointerFocus && s->pointerFocus->id == window) {
            *x = s->x;
            *y = s->y;
            return true;
        }
    }
    return false;
}

int btrcWaylandInputModality(BtrcWaylandDisplay *d) {
    if (!d) { return 0; }
    bool hasPointer = false;
    bool hasTouch = false;
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (s->pointer != 0u) { hasPointer = true; }
        if (s->touches.touch != 0u) { hasTouch = true; }
    }
    if (hasTouch && hasPointer) { return 2; }
    if (hasTouch) { return 1; }
    return 0;
}

void btrcWaylandSeatForget(BtrcWaylandDisplay *d, BtrcWaylandWindow *w) {
    for (BtrcWaylandSeat *s = d->seats; s; s = s->next) {
        if (s->pointerFocus == w) { s->pointerFocus = NULL; }
        /* A destroyed window's modes end without events. */
        if (s->lock.window == w) { dropMode(s, &s->lock); }
        if (s->grab.window == w) { dropMode(s, &s->grab); }
        btrcWaylandTouchForget(&s->touches,w);
        btrcWaylandTextForget(&s->text, w);
        if (s->keyboardFocus == w) { s->keyboardFocus = NULL; s->nextRepeat = 0; }
    }
}

void btrcWaylandSeatsClose(BtrcWaylandDisplay *d) {
    while (d->seats) { btrcWaylandSeatRemove(d, d->seats->name); }
}
