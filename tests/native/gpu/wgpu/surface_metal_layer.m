/* A surface through the wgpu backend, on a CAMetalLayer that belongs to no
 * window: the device is opened for the layer, the surface is configured as
 * readable, a frame is acquired, cleared by a render pass, copied to a
 * READBACK buffer and presented, and a second frame follows a resize. The
 * source record is the one Library.UI.Native hands over
 * (docs/design/gpu-native.md, section 5.7). Then the legacy route, which the
 * UI providers use until they are ported: the caller makes the instance and
 * the WGPUSurface, and the backend adopts both. macOS only. */
#import <QuartzCore/CAMetalLayer.h>

#include <webgpu.h>

#include "WgpuInterop.h"
#include "wgpu_test.h"

static void draw_frame(BtrcGpuDevice* device, BtrcGpuSurface* surface, uint32_t size, float red, float green, const char* name) {
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuSurfaceFrame frame;
    memset(&frame, 0, sizeof(frame));
    bool acquired = btrc_gpu_surface_acquire(surface, &frame, &error);
    CHECK_OK(acquired, error, "a frame is acquired");
    CHECK(frame.texture != NULL && frame.width == size && frame.height == size, "the frame has the configured size");
    CHECK(frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM || frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM, "the backend chose an 8-bit RGBA format");
    BtrcGpuBuffer* readback = wgpu_test_buffer(device, (uint64_t)size * size * 4u, 0u, BTRC_GPU_STORAGE_READBACK, "frame");
    BtrcGpuBatch* batch = wgpu_test_batch(device);
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof(pass));
    pass.colorCount = 1u;
    pass.colors[0].texture = frame.texture;
    pass.colors[0].load = BTRC_GPU_LOAD_CLEAR;
    pass.colors[0].store = BTRC_GPU_STORE_KEEP;
    pass.colors[0].clear[0] = red;
    pass.colors[0].clear[1] = green;
    pass.colors[0].clear[2] = 0.0f;
    pass.colors[0].clear[3] = 1.0f;
    pass.depthStencil.depthLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.depthStore = BTRC_GPU_STORE_DISCARD;
    pass.depthStencil.stencilLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.stencilStore = BTRC_GPU_STORE_DISCARD;
    CHECK_OK(btrc_gpu_batch_render_begin(batch, &pass, &error), error, "a render pass begins on the frame");
    btrc_gpu_batch_render_end(batch);
    BtrcGpuTextureRegion whole = wgpu_test_region(frame.texture, 0u, 0u, size, size);
    BtrcGpuTexelLayout layout = {0u, size * 4u, size};
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "a readable frame is copied to a READBACK buffer");
    CHECK_OK(btrc_gpu_batch_present(batch, surface, &error), error, "the frame is scheduled for presentation");
    wgpu_test_run(batch, name);
    const unsigned char* pixels = (const unsigned char*)btrc_gpu_buffer_contents(readback);
    /* The red channel is first in RGBA and third in BGRA. */
    unsigned char redByte = frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM ? pixels[2] : pixels[0];
    CHECK(redByte == (unsigned char)(red * 255.0f) && pixels[1] == (unsigned char)(green * 255.0f) && pixels[3] == 255u, "the presented frame holds the clear color");
    btrc_gpu_buffer_destroy(readback);
}

int main(void) {
    if (!btrc_gpu_available(BTRC_GPU_BACKEND_WEBGPU)) {
        printf("SKIP: requires a GPU device\n");
        return WGPU_TEST_SKIP_STATUS;
    }
    CAMetalLayer* layer = [CAMetalLayer layer];
    BtrcGpuSurfaceSource source;
    memset(&source, 0, sizeof(source));
    source.kind = BTRC_GPU_SURFACE_METAL_LAYER;
    source.first = (__bridge void*)layer;

    BtrcGpuDeviceDescriptor descriptor;
    memset(&descriptor, 0, sizeof(descriptor));
    descriptor.backend = BTRC_GPU_BACKEND_WEBGPU;
    descriptor.deviceIndex = -1;
    descriptor.compatibleSurface = &source;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuDevice* device = btrc_gpu_device_open(&descriptor, &error);
    CHECK_OK(device != NULL, error, "a device opens for the layer");
    BtrcGpuSurface* surface = btrc_gpu_surface_create(device, &source, &error);
    CHECK_OK(surface != NULL, error, "a surface is created from the layer");

    BtrcGpuSurfaceFrame early;
    memset(&early, 0, sizeof(early));
    CHECK(!btrc_gpu_surface_acquire(surface, &early, &error) && error.status != BTRC_GPU_OK, "a frame cannot be acquired before the surface is configured");

    BtrcGpuSurfaceConfiguration configuration;
    memset(&configuration, 0, sizeof(configuration));
    configuration.width = 64u;
    configuration.height = 64u;
    configuration.format = BTRC_GPU_FORMAT_UNDEFINED;
    configuration.presentMode = BTRC_GPU_PRESENT_VSYNC;
    configuration.readable = true;
    memset(&error, 0, sizeof(error));
    CHECK_OK(btrc_gpu_surface_configure(surface, &configuration, &error), error, "the surface is configured");
    draw_frame(device, surface, 64u, 1.0f, 0.0f, "the first frame is presented");

    configuration.width = 32u;
    configuration.height = 32u;
    configuration.presentMode = BTRC_GPU_PRESENT_IMMEDIATE;
    CHECK_OK(btrc_gpu_surface_configure(surface, &configuration, &error), error, "the surface is configured again at another size");
    draw_frame(device, surface, 32u, 0.0f, 1.0f, "a frame is presented after the resize");

    /* A frame that is acquired and discarded leaves the surface usable. */
    BtrcGpuSurfaceFrame unused;
    memset(&unused, 0, sizeof(unused));
    CHECK_OK(btrc_gpu_surface_acquire(surface, &unused, &error), error, "a frame is acquired to be discarded");
    btrc_gpu_surface_discard(surface);
    draw_frame(device, surface, 32u, 1.0f, 1.0f, "a frame is presented after a discard");

    /* A format the layer does not offer is refused, not substituted. */
    configuration.format = BTRC_GPU_FORMAT_R8_UNORM;
    memset(&error, 0, sizeof(error));
    CHECK(!btrc_gpu_surface_configure(surface, &configuration, &error) && error.status == BTRC_GPU_UNSUPPORTED, "a format the surface does not offer is BTRC_GPU_UNSUPPORTED");

    btrc_gpu_surface_destroy(surface);
    btrc_gpu_device_close(device);

    /* The legacy route: an instance and a surface of the caller's making. */
    CAMetalLayer* legacyLayer = [CAMetalLayer layer];
    WGPUInstance instance = wgpuCreateInstance(NULL);
    WGPUSurfaceSourceMetalLayer legacySource;
    memset(&legacySource, 0, sizeof(legacySource));
    legacySource.chain.sType = WGPUSType_SurfaceSourceMetalLayer;
    legacySource.layer = (__bridge void*)legacyLayer;
    WGPUSurfaceDescriptor legacyDescriptor;
    memset(&legacyDescriptor, 0, sizeof(legacyDescriptor));
    legacyDescriptor.nextInChain = &legacySource.chain;
    WGPUSurface raw = wgpuInstanceCreateSurface(instance, &legacyDescriptor);
    CHECK(instance != NULL && raw != NULL, "the caller makes an instance and a surface");
    memset(&error, 0, sizeof(error));
    device = btrc_gpu_wgpu_device_open_on(instance, raw, &error);
    CHECK_OK(device != NULL, error, "a device opens on the caller's instance for the caller's surface");
    surface = btrc_gpu_wgpu_surface_adopt(device, raw, &error);
    CHECK_OK(surface != NULL, error, "the caller's surface is adopted");
    configuration.format = BTRC_GPU_FORMAT_UNDEFINED;
    configuration.width = 48u;
    configuration.height = 48u;
    CHECK_OK(btrc_gpu_surface_configure(surface, &configuration, &error), error, "the adopted surface is configured");
    draw_frame(device, surface, 48u, 1.0f, 0.0f, "a frame is presented on the adopted surface");
    btrc_gpu_surface_destroy(surface);
    btrc_gpu_device_close(device);
    wgpuSurfaceRelease(raw);
    wgpuInstanceRelease(instance);
    printf("PASS: surface_metal_layer\n");
    return 0;
}
