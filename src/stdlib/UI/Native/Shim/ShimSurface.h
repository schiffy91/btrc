#ifndef BTRC_SHIM_SURFACE_H
#define BTRC_SHIM_SURFACE_H
/* The surface a window's drawn content is presented on, described for the
 * GPU driver (docs/design/gpu-native.md, section 5.7). The driver's backend
 * makes and owns the swapchain; the shim only names the window system's
 * objects. It is a header of its own because it names the driver's records. */
#include <stdbool.h>
#include "../../../../runtime/gpu/btrc_gpu_driver.h"
#include "Shim.h"

/* Fills `source` for the window's content surface. False when the window has
 * no native surface yet. The handles are borrowed: the window must outlive
 * every driver surface made from them. UI thread. */
bool btrcShimWindowSurfaceSource(BtrcShimWindow* window, BtrcGpuSurfaceSource* source);
#endif
