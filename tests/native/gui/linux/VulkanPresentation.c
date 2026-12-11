/* Presents frames through the Vulkan backend to a Wayland surface.
 *
 * tests/unit/python/test_gpu_vulkan_surface.py builds this file with
 * src/stdlib/GPU/Vulkan/VulkanDriver.c and libwayland-client. It connects
 * to the session's compositor, makes a wl_surface, and hands the display
 * and surface to the driver as a BtrcGpuSurfaceSource (the borrowed pair of
 * docs/design/gpu-native.md, section 5.7). Then it configures a readable
 * swapchain, acquires a frame, clears it in a render pass, copies it to a
 * READBACK buffer in the same batch, presents it, and checks the copy.
 *
 * It does that twice: with the color space left at DEFAULT, as a caller
 * from before color spaces configures a surface, and with sRGB asked for
 * by name. Both must present the same 8-bit sRGB frame. Then it holds the
 * driver to what `surface_capabilities` says: Display P3 and extended
 * linear each either configure, present a frame that reports that space
 * (extended linear in 16-bit float), or are refused with
 * BTRC_GPU_UNSUPPORTED, and BT.2020 with the sRGB transfer function is
 * always refused, because no Vulkan swapchain color space names it.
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

/* Configures the surface for `colorSpace` and presents one cleared frame.
 * `listed` is whether surface_capabilities named the space: a space it left
 * out must be refused with BTRC_GPU_UNSUPPORTED. An 8-bit frame is copied
 * out in the presenting batch and every pixel checked. */
static void present(const BtrcGpuDriver* vk, BtrcGpuDevice* device, BtrcGpuSurface* surface, uint32_t colorSpace, bool listed) {
    BtrcGpuError error = {0};
    BtrcGpuSurfaceConfiguration configuration = {.width = 64, .height = 48, .format = BTRC_GPU_FORMAT_UNDEFINED, .presentMode = BTRC_GPU_PRESENT_IMMEDIATE, .extendedRange = false, .readable = true, .colorSpace = colorSpace};
    if (!vk->surface_configure(surface, &configuration, &error)) {
        if (listed) { fail("surface_configure", &error); }
        if (error.status != BTRC_GPU_UNSUPPORTED) { fail("a color space the surface does not list failed with another status", &error); }
        printf("INFO space=%u refused: %s\n", (unsigned)colorSpace, error.message);
        return;
    }
    if (!listed) { fail("a color space the surface does not list was configured", NULL); }
    BtrcGpuSurfaceFrame frame;
    bool acquired = false;
    for (int attempt = 0; attempt < 3 && !acquired; attempt++) {
        acquired = vk->surface_acquire(surface, &frame, &error);
        if (!acquired && error.status != BTRC_GPU_TIMEOUT) { fail("surface_acquire", &error); }
    }
    if (!acquired) { fail("surface_acquire timed out three times", &error); }
    printf("INFO space=%u format=%u width=%u height=%u\n", (unsigned)frame.colorSpace, (unsigned)frame.format, (unsigned)frame.width, (unsigned)frame.height);
    uint32_t expectedSpace = colorSpace == BTRC_GPU_COLOR_SPACE_DEFAULT ? (uint32_t)BTRC_GPU_COLOR_SPACE_SRGB : colorSpace;
    if (frame.colorSpace != expectedSpace) { fail("the frame reports another color space than the one configured", NULL); }
    bool bgra = frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM || frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB;
    bool rgba = frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM || frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB;
    bool srgb = frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB || frame.format == BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB;
    bool float16 = frame.format == BTRC_GPU_FORMAT_RGBA16_FLOAT;
    if (colorSpace == BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16) {
        if (!float16 || !frame.extendedRange) { fail("an extended linear swapchain is not 16-bit float with extended range", NULL); }
    } else if (colorSpace == BTRC_GPU_COLOR_SPACE_DISPLAY_P3) {
        /* Encoded values: 8 or 10 bits, never an _SRGB image format or float. */
        if (srgb || float16 || frame.extendedRange) { fail("a Display P3 swapchain has a format that is not for encoded values", NULL); }
    } else if (!bgra && !rgba) {
        fail("the swapchain chose a format other than 8-bit RGBA or BGRA", NULL);
    }
    if (colorSpace == BTRC_GPU_COLOR_SPACE_SRGB && srgb) { fail("sRGB asked for by name got an _SRGB image format", NULL); }

    bool copied = bgra || rgba;
    BtrcGpuBatch* batch = vk->batch_begin(device, &error);
    if (batch == NULL) { fail("batch_begin", &error); }
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof pass);
    pass.colorCount = 1;
    pass.colors[0] = (BtrcGpuColorAttachment){.texture = frame.texture, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_KEEP, .clear = {0.0f, 0.2f, 1.0f, 1.0f}};
    if (!vk->batch_render_begin(batch, &pass, &error)) { fail("batch_render_begin", &error); }
    vk->batch_render_end(batch);
    BtrcGpuBuffer* readback = NULL;
    if (copied) {
        uint64_t size = (uint64_t)frame.width * frame.height * 4u;
        BtrcGpuBufferDescriptor described = {size, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK, "frame"};
        readback = vk->buffer_create(device, &described, &error);
        if (readback == NULL) { fail("buffer_create", &error); }
        BtrcGpuTexelLayout layout = {0, frame.width * 4u, frame.height};
        BtrcGpuTextureRegion region = {frame.texture, 0, 0, 0, 0, frame.width, frame.height, 1, 0};
        if (!vk->batch_copy_texture_to_buffer(batch, &region, readback, &layout, &error)) { fail("batch_copy_texture_to_buffer", &error); }
    }
    if (!vk->batch_present(batch, surface, &error)) { fail("batch_present", &error); }
    BtrcGpuFence* fence = vk->batch_submit(batch, &error);
    if (fence == NULL) { fail("batch_submit", &error); }
    if (vk->fence_wait(fence, 30000000000ull, &error) != BTRC_GPU_FENCE_SIGNALED) { fail("fence_wait", &error); }
    vk->fence_destroy(fence);
    if (!copied) { return; }

    /* The clear colour in the frame's byte order; an sRGB format encodes 0.2. */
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
                printf("FAIL space %u pixel %llu channel %d is %d, not %d\n", (unsigned)colorSpace, (unsigned long long)pixel, channel, actual, expected[channel]);
                exit(1);
            }
        }
    }
    vk->buffer_destroy(readback);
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
    BtrcGpuSurfaceCapabilities capabilities = {0, 0};
    if (vk->surface_capabilities == NULL || !vk->surface_capabilities(surface, &capabilities, &error)) { fail("surface_capabilities", &error); }
    printf("INFO spaces=0x%x\n", (unsigned)capabilities.colorSpaces);
    if ((capabilities.colorSpaces & (1u << BTRC_GPU_COLOR_SPACE_SRGB)) == 0) { fail("the surface does not list sRGB", NULL); }
    if ((capabilities.colorSpaces & (1u << BTRC_GPU_COLOR_SPACE_REC2020)) != 0) { fail("the surface lists BT.2020 with the sRGB transfer function", NULL); }

    BtrcGpuSurfaceConfiguration refused = {.width = 64, .height = 48, .format = BTRC_GPU_FORMAT_UNDEFINED, .presentMode = BTRC_GPU_PRESENT_IMMEDIATE, .readable = true, .colorSpace = BTRC_GPU_COLOR_SPACE_REC2020};
    if (vk->surface_configure(surface, &refused, &error)) { fail("BT.2020 with the sRGB transfer function was configured", NULL); }
    if (error.status != BTRC_GPU_UNSUPPORTED) { fail("refusing BT.2020 did not report BTRC_GPU_UNSUPPORTED", &error); }

    present(vk, device, surface, BTRC_GPU_COLOR_SPACE_DEFAULT, true);
    present(vk, device, surface, BTRC_GPU_COLOR_SPACE_SRGB, true);
    present(vk, device, surface, BTRC_GPU_COLOR_SPACE_DISPLAY_P3, (capabilities.colorSpaces & (1u << BTRC_GPU_COLOR_SPACE_DISPLAY_P3)) != 0);
    present(vk, device, surface, BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16, (capabilities.colorSpaces & (1u << BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16)) != 0);
    /* A surface that presented a wide space goes back to the one it had. */
    present(vk, device, surface, BTRC_GPU_COLOR_SPACE_DEFAULT, true);
    vk->surface_destroy(surface);
    vk->device_close(device);
    wl_surface_destroy(window);
    wl_compositor_destroy(compositor);
    wl_registry_destroy(registry);
    wl_display_disconnect(display);
    printf("PASS\n");
    return 0;
}
