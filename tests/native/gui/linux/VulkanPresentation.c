/* Presents one frame through the Vulkan backend to a Wayland surface.
 *
 * tests/unit/python/test_gpu_vulkan_surface.py builds this file with
 * src/stdlib/GPU/Vulkan/VulkanDriver.c and libwayland-client. It connects
 * to the session's compositor, makes a wl_surface, and hands the display
 * and surface to the driver as a BtrcGpuSurfaceSource (the borrowed pair of
 * docs/design/gpu-native.md, section 5.7). Then it configures a readable
 * swapchain, acquires a frame, clears it in a render pass, copies it to a
 * READBACK buffer in the same batch, presents it, and checks the copy.
 *
 * The surface has no shell role: presentation needs none, and nothing here
 * waits for the compositor to show the frame. Exit 0 after "PASS", 1 after
 * "FAIL <why>", 3 without a Vulkan device, 4 without a compositor.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <wayland-client.h>

#include "btrc_gpu_driver.h"

static struct wl_compositor* compositor;

static void announce(void* data, struct wl_registry* registry, uint32_t name, const char* interface, uint32_t version) {
    (void)data;
    if (strcmp(interface, wl_compositor_interface.name) == 0) { compositor = wl_registry_bind(registry, name, &wl_compositor_interface, version < 4 ? version : 4); }
}

static void withdraw(void* data, struct wl_registry* registry, uint32_t name) {
    (void)data;
    (void)registry;
    (void)name;
}

static const struct wl_registry_listener listener = {announce, withdraw};

static void fail(const char* what, const BtrcGpuError* error) {
    printf("FAIL %s: %s\n", what, error != NULL ? error->message : "");
    exit(1);
}

int main(void) {
    struct wl_display* display = wl_display_connect(NULL);
    if (display == NULL) {
        printf("NO-COMPOSITOR\n");
        return 4;
    }
    struct wl_registry* registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &listener, NULL);
    wl_display_roundtrip(display);
    if (compositor == NULL) {
        printf("NO-COMPOSITOR the display offers no wl_compositor\n");
        return 4;
    }
    struct wl_surface* window = wl_compositor_create_surface(compositor);

    const BtrcGpuDriver* vk = btrc_gpu_vulkan_driver();
    if (!vk->available()) {
        printf("UNAVAILABLE\n");
        return 3;
    }
    BtrcGpuSurfaceSource source = {BTRC_GPU_SURFACE_WAYLAND, 0, display, window};
    BtrcGpuDeviceDescriptor descriptor = {.backend = BTRC_GPU_BACKEND_VULKAN, .deviceIndex = -1, .compatibleSurface = &source};
    BtrcGpuError error = {0};
    BtrcGpuDevice* device = vk->device_open(&descriptor, &error);
    if (device == NULL) {
        if (error.status == BTRC_GPU_UNAVAILABLE) {
            printf("UNAVAILABLE %s\n", error.message);
            return 3;
        }
        fail("device_open", &error);
    }
    BtrcGpuSurface* surface = vk->surface_create(device, &source, &error);
    if (surface == NULL) { fail("surface_create", &error); }
    BtrcGpuSurfaceConfiguration configuration = {64, 48, BTRC_GPU_FORMAT_UNDEFINED, BTRC_GPU_PRESENT_IMMEDIATE, false, true};
    if (!vk->surface_configure(surface, &configuration, &error)) { fail("surface_configure", &error); }
    BtrcGpuSurfaceFrame frame;
    bool acquired = false;
    for (int attempt = 0; attempt < 3 && !acquired; attempt++) {
        acquired = vk->surface_acquire(surface, &frame, &error);
        if (!acquired && error.status != BTRC_GPU_TIMEOUT) { fail("surface_acquire", &error); }
    }
    if (!acquired) { fail("surface_acquire timed out three times", &error); }
    bool bgra = frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM || frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB;
    bool rgba = frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM || frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB;
    if (!bgra && !rgba) { fail("the swapchain chose a format other than 8-bit RGBA or BGRA", NULL); }
    printf("INFO format=%u width=%u height=%u\n", (unsigned)frame.format, (unsigned)frame.width, (unsigned)frame.height);

    BtrcGpuBatch* batch = vk->batch_begin(device, &error);
    if (batch == NULL) { fail("batch_begin", &error); }
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof pass);
    pass.colorCount = 1;
    pass.colors[0] = (BtrcGpuColorAttachment){.texture = frame.texture, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_KEEP, .clear = {0.0f, 0.2f, 1.0f, 1.0f}};
    if (!vk->batch_render_begin(batch, &pass, &error)) { fail("batch_render_begin", &error); }
    vk->batch_render_end(batch);
    uint64_t size = (uint64_t)frame.width * frame.height * 4u;
    BtrcGpuBufferDescriptor described = {size, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK, "frame"};
    BtrcGpuBuffer* readback = vk->buffer_create(device, &described, &error);
    if (readback == NULL) { fail("buffer_create", &error); }
    BtrcGpuTexelLayout layout = {0, frame.width * 4u, frame.height};
    BtrcGpuTextureRegion region = {frame.texture, 0, 0, 0, 0, frame.width, frame.height, 1, 0};
    if (!vk->batch_copy_texture_to_buffer(batch, &region, readback, &layout, &error)) { fail("batch_copy_texture_to_buffer", &error); }
    if (!vk->batch_present(batch, surface, &error)) { fail("batch_present", &error); }
    BtrcGpuFence* fence = vk->batch_submit(batch, &error);
    if (fence == NULL) { fail("batch_submit", &error); }
    if (vk->fence_wait(fence, 30000000000ull, &error) != BTRC_GPU_FENCE_SIGNALED) { fail("fence_wait", &error); }
    vk->fence_destroy(fence);

    /* The clear colour in the frame's byte order; an sRGB format encodes 0.2. */
    bool srgb = frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB || frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB;
    int green = srgb ? 124 : 51;
    int expected[4] = {0, green, 255, 255};
    if (bgra) {
        expected[0] = 255;
        expected[2] = 0;
    }
    const uint8_t* texels = vk->buffer_contents(readback);
    for (uint64_t pixel = 0; pixel < (uint64_t)frame.width * frame.height; pixel++) {
        for (int channel = 0; channel < 4; channel++) {
            int actual = texels[pixel * 4 + (uint64_t)channel];
            if (abs(actual - expected[channel]) > 1) {
                printf("FAIL pixel %llu channel %d is %d, not %d\n", (unsigned long long)pixel, channel, actual, expected[channel]);
                return 1;
            }
        }
    }
    vk->buffer_destroy(readback);
    vk->surface_destroy(surface);
    vk->device_close(device);
    wl_surface_destroy(window);
    wl_compositor_destroy(compositor);
    wl_registry_destroy(registry);
    wl_display_disconnect(display);
    printf("PASS\n");
    return 0;
}
