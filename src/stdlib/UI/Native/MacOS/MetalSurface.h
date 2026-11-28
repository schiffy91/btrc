#ifndef BTRC_MACOS_METAL_SURFACE_H
#define BTRC_MACOS_METAL_SURFACE_H
/* The GPU driver's record for a view's CAMetalLayer (docs/design/gpu-native.md,
 * section 5.7). No application policy. */
#include "../../../../runtime/gpu/btrc_gpu_driver.h"

/* The layer a GPU view presents on. The binding types `layer` as the
 * CAMetalLayer it is, so a call borrows the layer object and takes no claim
 * on it. */
typedef struct BtrcMetalLayerSurface {
	void* layer;
} BtrcMetalLayerSurface;

/* The source for the layer: kind METAL_LAYER, the layer first. The layer is
 * borrowed and must outlive every driver surface made from the source. */
BtrcGpuSurfaceSource btrcMetalLayerSurfaceSource(const BtrcMetalLayerSurface* surface);
#endif
