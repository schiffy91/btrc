#include "../../Shim/ShimBuiltinNames.h"
#include "TouchInput.h"
#include <stdlib.h>

typedef struct BtrcWaylandContact {
    struct BtrcWaylandContact *next;
    BtrcWaylandWindow *window;
    uint32_t surface, id;
    bool pending;
    BtrcShimEvent event;
} Contact;

static double seconds(BtrcWaylandTouchInput *input, uint32_t time) {
    if (!input->elapsed) input->elapsed = time;
    else input->elapsed += time - input->lastTime;
    input->lastTime = time;
    return input->elapsed / 1000.0;
}

static bool flush(BtrcWaylandTouchInput *input) {
    Contact **at = &input->contacts;
    while (*at) {
        Contact *c = *at;
        if (!c->pending) { at = &c->next; continue; }
        unsigned left = 0;
        for (Contact *other = c->next; other; other = other->next)
            if (other->pending && other->window == c->window && other->surface == c->surface) left++;
        c->event.touchRemaining = left;
        bool ok = true;
        if (c->surface == c->window->surface) ok = btrcWaylandQueueEvent(input->display,c->event);
        else {
            /* A popup accepts the same target-relative press and release as a pointer. */
            BtrcShimEvent e = c->event;
            e.button = 1;
            e.pointerDirectTouch = 1u;
            e.down = e.touchPhase == BTRC_SHIM_TOUCH_BEGAN;
            e.type = e.down ? BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN : e.touchPhase == BTRC_SHIM_TOUCH_ENDED ?
                     BTRC_SHIM_EVENT_MOUSE_BUTTON_UP : BTRC_SHIM_EVENT_MOUSE_MOTION;
            if (e.touchPhase != BTRC_SHIM_TOUCH_CANCELLED) ok = btrcWaylandMenuPointer(c->window,c->surface,&e);
        }
        if (!ok) return false;
        c->pending = false;
        if (c->event.touchPhase == BTRC_SHIM_TOUCH_ENDED || c->event.touchPhase == BTRC_SHIM_TOUCH_CANCELLED) {
            *at = c->next;
            free(c);
        } else at = &c->next;
    }
    return true;
}

static bool cancel(BtrcWaylandTouchInput *input) {
    for (Contact *c = input->contacts; c; c = c->next) {
        c->event.touchPhase = BTRC_SHIM_TOUCH_CANCELLED;
        c->pending = true;
    }
    return flush(input);
}

static bool touchEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *e) {
    (void)object;
    BtrcWaylandTouchInput *input = owner;
    if (opcode == 3) return flush(input);
    if (opcode == 4) return cancel(input);
    if (opcode == 5 || opcode == 6) {
        (void)btrcWaylandInt(e); (void)btrcWaylandInt(e);
        if (opcode == 5) (void)btrcWaylandInt(e);
        return e->valid;
    }
    if (opcode > 2) return false;
    uint32_t serial = opcode == 2 ? 0 : btrcWaylandUint(e);
    double time = seconds(input,btrcWaylandUint(e));
    uint32_t surface = opcode == 0 ? btrcWaylandUint(e) : 0;
    uint32_t id = btrcWaylandUint(e);
    float x = 0, y = 0;
    if (opcode != 1) { x = btrcWaylandInt(e)/256.f; y = btrcWaylandInt(e)/256.f; }
    if (!e->valid) return false;
    Contact *c = input->contacts;
    while (c && c->id != id) c = c->next;
    if (c && c->pending && !flush(input)) return false;
    if (opcode == 0) {
        BtrcWaylandWindow *w = btrcWaylandSurfaceWindow(input->display,surface);
        if (!w) return true;
        c = calloc(1,sizeof *c);
        if (!c) return false;
        c->window = w; c->id = id; c->surface = surface;
        c->next = input->contacts; input->contacts = c;
        c->event.type = BTRC_SHIM_EVENT_TOUCH; c->event.window = w->id;
        c->event.touchKind = BTRC_SHIM_TOUCH_DIRECT;
        c->event.touchId = (long long)(((uint64_t)input->name << 32) | id);
        w->activationSeat = input->seat; w->activationSerial = serial;
    } else {
        c = input->contacts;
        while (c && c->id != id) c = c->next;
        if (!c) return true;
    }
    if (opcode != 1) { c->event.x = x; c->event.y = y - (c->surface == c->window->surface ? c->window->barHeight : 0); }
    c->event.touchPhase = opcode == 0 ? BTRC_SHIM_TOUCH_BEGAN : opcode == 1 ? BTRC_SHIM_TOUCH_ENDED : BTRC_SHIM_TOUCH_MOVED;
    c->event.touchTime = time; c->event.touchWidth = c->window->width; c->event.touchHeight = c->window->height;
    c->event.modifiers = input->display->modifiers;
    c->pending = true;
    return true;
}

static bool endGesture(BtrcWaylandTouchInput *input, bool cancelled) {
    if (!input->gestureWindow) return true;
    input->gesture.gesturePhase = cancelled ? 4 : 3;
    input->gestureWindow = NULL;
    return btrcWaylandQueueEvent(input->display,input->gesture);
}

static bool gestureEvent(void *owner, uint32_t object, unsigned opcode, BtrcWaylandEvent *e) {
    BtrcWaylandTouchInput *input = owner;
    unsigned kind = object == input->gestures[0] ? 1 : object == input->gestures[1] ? 2 : 3;
    bool end = opcode == (kind == 3 ? 1u : 2u);
    if (opcode == 0 || end) (void)btrcWaylandUint(e);
    double time = seconds(input,btrcWaylandUint(e));
    BtrcShimEvent *frame = &input->gesture;
    if (!opcode) {
        uint32_t surface = btrcWaylandUint(e);
        unsigned fingers = btrcWaylandUint(e);
        if (!endGesture(input,true)) return false;
        BtrcWaylandWindow *w = btrcWaylandSurfaceWindow(input->display,surface);
        if (!w || surface != w->surface) return true;
        input->gestureWindow = w;
        double x = 0, y = 0;
        btrcWaylandPointerPosition(input->display,w->id,&x,&y);
        *frame = (BtrcShimEvent){.type=BTRC_SHIM_EVENT_TOUCH_GESTURE, .window=w->id, .gestureKind=kind,
            .gesturePhase=1, .gestureFingers=fingers, .gestureScale=1.0, .x=(float)x, .y=(float)y,
            .touchWidth=w->width, .touchHeight=w->height};
    } else if (end) {
        bool cancelled = btrcWaylandInt(e) != 0;
        if (frame->gestureKind != kind) return true;
        frame->touchTime = time;
        return endGesture(input,cancelled);
    } else if (opcode == 1 && kind != 3) {
        double dx = btrcWaylandInt(e)/256.0, dy = btrcWaylandInt(e)/256.0;
        double scale = kind == 2 ? btrcWaylandInt(e)/256.0 : 1.0;
        double rotation = kind == 2 ? -btrcWaylandInt(e)/256.0 * (3.14159265358979323846/180.0) : 0.0;
        if (!input->gestureWindow || frame->gestureKind != kind) return true;
        frame->gesturePhase=2; frame->gestureX+=dx; frame->gestureY+=dy;
        frame->gestureScale=scale; frame->gestureRotation+=rotation;
    } else return false;
    frame->touchTime=time; frame->modifiers=input->display->modifiers;
    return e->valid && btrcWaylandQueueEvent(input->display,*frame);
}

static void release(BtrcWaylandWire *wire, uint32_t *id, bool request) {
    if (!*id) return;
    if (request) btrcWaylandSend(wire,*id,0,"");
    btrcWaylandRetire(wire,*id); *id=0;
}

bool btrcWaylandTouchDevices(BtrcWaylandTouchInput *input, bool touchscreen, uint32_t pointer, uint32_t seatVersion) {
    BtrcWaylandDisplay *d=input->display;
    if (touchscreen && !input->touch) {
        input->touch=btrcWaylandObject(d->wire,"wl_touch",input,touchEvent,0);
        if (!input->touch || !btrcWaylandSend(d->wire,input->seat,2,"u",input->touch)) return false;
    } else if (!touchscreen && input->touch) {
        if (!cancel(input)) return false;
        release(d->wire,&input->touch,seatVersion>=3);
    }
    static const char *const interfaces[]={"zwp_pointer_gesture_swipe_v1","zwp_pointer_gesture_pinch_v1","zwp_pointer_gesture_hold_v1"};
    for (unsigned i=0;i<3;i++) {
        if (!pointer || !d->gestures || (i==2 && d->gestureVersion<3)) {
            if (!endGesture(input,true)) return false;
            release(d->wire,&input->gestures[i],true);
        } else if (!input->gestures[i]) {
            input->gestures[i]=btrcWaylandObject(d->wire,interfaces[i],input,gestureEvent,0);
            if (!input->gestures[i] || !btrcWaylandSend(d->wire,d->gestures,i==2?3:i,"uu",input->gestures[i],pointer)) return false;
        }
    }
    return true;
}

void btrcWaylandTouchForget(BtrcWaylandTouchInput *input, BtrcWaylandWindow *window) {
    for (Contact **at=&input->contacts;*at;) {
        Contact *c=*at;
        if (c->window==window || !window) { *at=c->next; free(c); }
        else at=&c->next;
    }
    if (input->gestureWindow==window || !window) input->gestureWindow=NULL;
}
