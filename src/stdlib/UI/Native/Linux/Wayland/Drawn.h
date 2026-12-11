#ifndef BTRC_WAYLAND_DRAWN_H
#define BTRC_WAYLAND_DRAWN_H
#include "Platform.h"

/* A control whose owner supplies finished pixels for its whole frame. The
 * scene places it, clips it and composes it with the controls around it; it
 * takes no input and no focus, so the window's own events pass through. */
typedef struct {
    void (*destroy)(void *state);
    /* Straight-alpha RGBA rows, top row first, for a frame `width` by
     * `height` backing pixels at `scale` pixels to a point, or NULL to show
     * nothing. Borrowed until the next call or destroy. The scene asks each
     * time it composes the window, so the owner keeps what it last made. */
    const unsigned char *(*pixels)(void *state, int width, int height, double scale);
} BtrcWaylandDrawnMethods;

/* Takes ownership of the state, including on allocation failure. Methods live
 * for the duration of the process. */
BtrcShimControl *btrcWaylandAdoptDrawn(unsigned id, void *state, const BtrcWaylandDrawnMethods *methods);
/* NULL once the control is destroyed. */
void *btrcWaylandDrawnState(BtrcShimControl *control);
#endif
