/* The portal family of the Wayland toolkit: a native xdg-foreign export. */
#include "../../Shim/ShimBuiltinNames.h"
#include "Platform.h"
#include "../../Shim/ShimPortal.h"

BtrcShimWindowExport *btrcShimPortalExport(BtrcShimWindow *window) {
    return window ? (BtrcShimWindowExport *)btrcWaylandWindowExport(window->native) : NULL;
}

const char *btrcShimPortalIdentifier(BtrcShimWindowExport *exported) {
    return btrcWaylandExportIdentifier((BtrcWaylandExport *)exported);
}

void btrcShimPortalRelease(BtrcShimWindowExport *exported) {
    btrcWaylandExportRelease((BtrcWaylandExport *)exported);
}
