#define _POSIX_C_SOURCE 200809L
#include "TouchInput.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

static void sendEvent(int fd, uint32_t object, unsigned op, const uint32_t *args, size_t count) {
    uint32_t header[] = {object, (uint32_t)((count + 2) * 4) << 16 | op};
    assert(write(fd, header, sizeof header) == (ssize_t)sizeof header);
    if (count)
        assert(write(fd, args, count * 4) == (ssize_t)count * 4);
}
static BtrcShimEvent next(BtrcWaylandDisplay *d, unsigned type) {
    BtrcShimEvent e;
    assert(btrcWaylandDisplayPop(d, &e) && e.type == type && e.window == 7);
    return e;
}
int main(void) {
    int pair[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    char name[32];
    snprintf(name, sizeof name, "%d", pair[0]);
    assert(!setenv("WAYLAND_SOCKET", name, 1));
    BtrcWaylandDisplay d = {.wire = btrcWaylandConnect(), .gestureVersion = 3};
    assert(d.wire && !pthread_mutex_init(&d.queueLock, NULL));
    BtrcWaylandWindow w = {.display = &d, .id = 7, .width = 200, .height = 90, .scale = 1};
    d.windows = &w;
    w.surface = btrcWaylandObject(d.wire, "wl_surface", &w, NULL, 0);
    d.gestures = btrcWaylandObject(d.wire, "zwp_pointer_gestures_v1", &d, NULL, 0);
    uint32_t pointer = btrcWaylandObject(d.wire, "wl_pointer", &d, NULL, 0);
    BtrcWaylandTouchInput input = {
        .display = &d, .name = 11, .seat = btrcWaylandObject(d.wire, "wl_seat", &d, NULL, 0)};
    assert(btrcWaylandTouchDevices(&input, true, pointer, 7));
    sendEvent(pair[1], input.touch, 0, (uint32_t[]){12, 100, w.surface, 5, 10 * 256, 20 * 256}, 6);
    sendEvent(pair[1], input.touch, 0, (uint32_t[]){13, 100, w.surface, 9, 30 * 256, 40 * 256}, 6);
    sendEvent(pair[1], input.touch, 3, NULL, 0);
    assert(btrcWaylandPoll(d.wire, 1000) > 0);
    BtrcShimEvent a = next(&d, BTRC_SHIM_EVENT_TOUCH), b = next(&d, BTRC_SHIM_EVENT_TOUCH);
    assert(a.touchRemaining == 1 && !b.touchRemaining && a.touchId != b.touchId);
    assert(a.touchPhase == BTRC_SHIM_TOUCH_BEGAN && b.touchPhase == BTRC_SHIM_TOUCH_BEGAN);
    assert(a.touchWidth == 200 && a.touchHeight == 90 && w.activationSerial == 13);
    sendEvent(pair[1], input.touch, 2, (uint32_t[]){110, 5, 15 * 256, 21 * 256}, 4);
    sendEvent(pair[1], input.touch, 1, (uint32_t[]){14, 110, 9}, 3);
    sendEvent(pair[1], input.touch, 3, NULL, 0);
    sendEvent(pair[1], input.touch, 4, NULL, 0);
    assert(btrcWaylandPoll(d.wire, 1000) > 0);
    BtrcShimEvent end = next(&d, BTRC_SHIM_EVENT_TOUCH), moved = next(&d, BTRC_SHIM_EVENT_TOUCH);
    assert(end.touchPhase == BTRC_SHIM_TOUCH_ENDED && (uint32_t)end.touchId == 9);
    assert(moved.touchPhase == BTRC_SHIM_TOUCH_MOVED && moved.x == 15 && (uint32_t)moved.touchId == 5);
    assert(next(&d, BTRC_SHIM_EVENT_TOUCH).touchPhase == BTRC_SHIM_TOUCH_CANCELLED);
    for (unsigned kind = 1; kind <= 3; kind++) {
        uint32_t id = input.gestures[kind - 1], t = 200 + kind * 10;
        sendEvent(pair[1], id, 0, (uint32_t[]){20, t, w.surface, 3}, 4);
        if (kind < 3)
            sendEvent(pair[1], id, 1, (uint32_t[]){t + 1, 256, 512, 384, 90 * 256}, kind == 1 ? 3 : 5);
        sendEvent(pair[1], id, kind == 3 ? 1 : 2, (uint32_t[]){21, t + 2, kind == 3}, 3);
        assert(btrcWaylandPoll(d.wire, 1000) > 0);
        BtrcShimEvent begin = next(&d, BTRC_SHIM_EVENT_TOUCH_GESTURE);
        assert(begin.gestureKind == kind && begin.gesturePhase == 1 && begin.gestureFingers == 3);
        if (kind < 3) {
            BtrcShimEvent update = next(&d, BTRC_SHIM_EVENT_TOUCH_GESTURE);
            assert(update.gesturePhase == 2 && update.gestureX == 1 && update.gestureY == 2);
            if (kind == 2)
                assert(update.gestureScale == 1.5 && update.gestureRotation < -1.57 && update.gestureRotation > -1.58);
        }
        assert(next(&d, BTRC_SHIM_EVENT_TOUCH_GESTURE).gesturePhase == (kind == 3 ? 4u : 3u));
    }
    assert(btrcWaylandTouchDevices(&input, false, 0, 7));
    btrcWaylandTouchForget(&input, NULL);
    btrcWaylandDisconnect(d.wire);
    close(pair[1]);
    pthread_mutex_destroy(&d.queueLock);
    return 0;
}
