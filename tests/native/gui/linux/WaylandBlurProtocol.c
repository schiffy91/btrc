/* The request stream btrcWaylandWindowSetBlur sends for each blur protocol
 * a compositor may offer (argv[1]: 0 none, 1 org_kde_kwin_blur_manager,
 * 2 ext_background_effect_manager_v1). The peer of the socket in
 * WAYLAND_SOCKET reads what was sent; test_wayland_material.py checks it. */
#include "Client.h"
#include <assert.h>
#include <stdlib.h>

int main(int count, char **args) {
    assert(count == 2);
    int protocol = atoi(args[1]);
    BtrcWaylandDisplay d = {.wire = btrcWaylandConnect()};
    assert(d.wire);
    d.registry = btrcWaylandObject(d.wire, "wl_registry", &d, NULL, 0);
    d.compositor = btrcWaylandObject(d.wire, "wl_compositor", &d, NULL, 0);
    BtrcWaylandWindow w = {.display = &d, .barHeight = 30};
    w.surface = btrcWaylandObject(d.wire, "wl_surface", &w, NULL, 0);
    if (protocol == 2) {
        d.effectManager = btrcWaylandObject(d.wire, "ext_background_effect_manager_v1", &d, NULL, 0);
        d.effectCapabilities = 1;
    } else if (protocol == 1) {
        d.blurManager = btrcWaylandObject(d.wire, "org_kde_kwin_blur_manager", &d, NULL, 0);
    }
    assert(btrcWaylandDisplayBlur(&d) == protocol);
    const int rectangles[] = {10, 20, 100, 1, 0, 21, 120, 40};
    assert(btrcWaylandWindowSetBlur(&w, rectangles, 2) == (protocol != 0));
    if (protocol) {
        /* The region the compositor has is not sent again. */
        assert(btrcWaylandWindowSetBlur(&w, rectangles, 2));
        assert(btrcWaylandWindowSetBlur(&w, NULL, 0));
    }
    btrcWaylandDisconnect(d.wire);
    return 0;
}
