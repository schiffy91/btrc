#ifndef BTRC_WAYLAND_TOUCH_INPUT_H
#define BTRC_WAYLAND_TOUCH_INPUT_H
#include "Client.h"

typedef struct {
    BtrcWaylandDisplay *display;
    struct BtrcWaylandContact *contacts;
    uint32_t seat, name, touch, gestures[3];
    uint32_t lastTime;
    uint64_t elapsed;
    BtrcWaylandWindow *gestureWindow;
    BtrcShimEvent gesture;
} BtrcWaylandTouchInput;

bool btrcWaylandTouchDevices(BtrcWaylandTouchInput *input, bool touchscreen, uint32_t pointer, uint32_t seatVersion);
void btrcWaylandTouchForget(BtrcWaylandTouchInput *input, BtrcWaylandWindow *window);
#endif
