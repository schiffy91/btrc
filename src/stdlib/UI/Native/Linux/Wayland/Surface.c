/* Match ShimWindow's full-window painter. A transparent CPU overlay draws
 * its placed controls, and holes reveal the driver's surface below it. The
 * surface is a subsurface on the window's libwayland connection, because
 * Vulkan's VK_KHR_wayland_surface needs a libwayland
 * wl_display and wl_surface, which the shim's own wire does not provide. */
#include "../../Shim/ShimBuiltinNames.h"
#include "Platform.h"
#include "../../Shim/ShimSurface.h"

bool btrcShimWindowSurfaceSource(BtrcShimWindow *window, BtrcGpuSurfaceSource *source) {
    if (!window || !source) { return false; }
    BtrcWaylandGPUView *child = window->gpu;
    if (!child) {
        child = btrcWaylandWindowAttachGPU(window->native, 0, 0);
        if (!child) { return false; }
        if (!btrcWaylandGPUViewPlaceBelowParent(child)) { btrcWaylandGPUViewDestroy(child); return false; }
        window->gpu = child;
        if (!btrcWaylandScenePresent(window)) {
            window->gpu = NULL;
            btrcWaylandGPUViewDestroy(child);
            return false;
        }
    }
    void *display = btrcWaylandGPUViewDisplay(child);
    void *surface = btrcWaylandGPUViewSurface(child);
    if (!display || !surface) { return false; }
    *source = (BtrcGpuSurfaceSource){.kind = BTRC_GPU_SURFACE_WAYLAND, .first = display, .second = surface};
    return true;
}
