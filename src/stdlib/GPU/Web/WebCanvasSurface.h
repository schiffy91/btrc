#ifndef BTRC_GPU_WEB_CANVAS_SURFACE_H
#define BTRC_GPU_WEB_CANVAS_SURFACE_H
/* The GPU driver's record for a page's <canvas> (docs/design/gpu-native.md,
 * section 5.7). No application policy. */
#include "../../../runtime/gpu/btrc_gpu_driver.h"

/* The source for the canvas `selector` finds: kind WEB_CANVAS, the selector
 * first. The selector is copied into a table that lives as long as the
 * program, one entry per distinct selector, so the source may outlive the
 * caller's string. A source with kind 0 means the selector was NULL, empty
 * or could not be kept. The canvas is looked up when a surface is made from
 * the source, not here. */
BtrcGpuSurfaceSource btrcGpuWebCanvasSurfaceSource(const char* selector);
#endif
