/* The fake driver behind FakeGPU.h. A test package holds this file, the
 * fake (../fake_driver.c, ../fake_driver.h) and the two driver headers it
 * includes side by side, so every include resolves beside it. The driver
 * front itself comes from Library.GPU. */
#include "btrc_gpu_driver.h"
#include "btrc_gpu_backend_access.h"
#include "fake_driver.c"

#include "FakeGPU.h"

void fakeGpuInstall(void) { btrc_gpu_fake_install(); }
void fakeGpuSetFenceMode(uint32_t mode) { btrc_gpu_fake_set_fence_mode(mode); }
void fakeGpuReleaseFences(void) { btrc_gpu_fake_release_fences(); }
void fakeGpuSetLimits(uint32_t maxTextureDimension2D, uint32_t maxTextureDimension3D, uint32_t maxTextureArrayLayers, uint64_t maxBufferSize, uint64_t maxBufferBindingSize, uint64_t totalMemory) {
    btrc_gpu_fake_set_limits(maxTextureDimension2D, maxTextureDimension3D, maxTextureArrayLayers, maxBufferSize, maxBufferBindingSize, totalMemory);
}
void fakeGpuSetColorSpaces(uint32_t colorSpaces) { btrc_gpu_fake_set_color_spaces(colorSpaces); }
BtrcGpuSurfaceSource fakeGpuSurfaceSource(void) {
    static int window = 0;
    BtrcGpuSurfaceSource source = {BTRC_GPU_SURFACE_METAL_LAYER, 0u, &window, NULL};
    return source;
}
uint32_t fakeGpuCallCount(const char* member) { return btrc_gpu_fake_call_count(member); }
