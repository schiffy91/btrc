#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "../../Shim/ShimBuiltinNames.h"
#include "SharedFrameCapture.h"
#include "../../../../../runtime/gpu/btrc_gpu_driver.h"
#include <errno.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* A capture of a frame the compositor shows directly. The frame never
 * passes through this process's memory, and the compositor gives no pixels
 * back, so the capture imports the frame's planes into a Vulkan device of
 * its own (Library.GPU's DMA-BUF import), copies the image into a buffer it
 * can read, and hands the rows to the scene.
 *
 * The device is the first Vulkan device that imports the frame, so a
 * software device listed before the GPU that rendered it is passed over. It
 * stays open for the next capture. Application thread. */

enum {
    XRGB8888 = 0x34325258, ARGB8888 = 0x34325241, XBGR8888 = 0x34324258, ABGR8888 = 0x34324241,
    /* How long the producer's rendering and the copy may take. */
    WAIT_MS = 2000,
    /* Vulkan devices tried for a frame no open device imports. */
    DEVICE_LIMIT = 16
};

static BtrcGpuDevice *device;

static BtrcGpuTexture *importOn(BtrcGpuDevice *on, const BtrcGpuDmaBufDescriptor *image, bool *unsupported) {
    BtrcGpuError error = {0};
    BtrcGpuTexture *texture = btrc_gpu_texture_import_dmabuf(on, image, &error);
    *unsupported = !texture && error.status == BTRC_GPU_UNSUPPORTED;
    return texture;
}

/* The image on a device that reads it: the one that read the last frame, or
 * else the first that imports this one. */
static BtrcGpuTexture *import(const BtrcGpuDmaBufDescriptor *image) {
    bool unsupported = true;
    if (device) {
        BtrcGpuTexture *texture = importOn(device, image, &unsupported);
        if (texture || !unsupported) { return texture; }
    }
    for (int32_t index = 0; index < DEVICE_LIMIT; index++) {
        BtrcGpuDeviceDescriptor wanted = {.backend = BTRC_GPU_BACKEND_VULKAN, .deviceIndex = index};
        BtrcGpuDevice *candidate = btrc_gpu_device_open(&wanted, NULL);
        if (!candidate) { continue; }
        BtrcGpuTexture *texture = importOn(candidate, image, &unsupported);
        if (texture) {
            if (device) { btrc_gpu_device_close(device); }
            device = candidate;
            return texture;
        }
        btrc_gpu_device_close(candidate);
    }
    return NULL;
}

static long long now(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (long long)time.tv_sec * 1000 + time.tv_nsec / 1000000;
}

/* A DMA-BUF reads as ready once the writes fenced on it have finished:
 * the producer's rendering, whatever it was when the frame was sent. */
static bool written(const BtrcDmaBufFrame *frame) {
    long long deadline = now() + WAIT_MS;
    for (uint32_t i = 0; i < frame->header.planes; i++) {
        struct pollfd wait = {.fd = frame->fd[i], .events = POLLIN};
        for (;;) {
            long long left = deadline - now();
            int ready = poll(&wait, 1, left > 0 ? (int)left : 0);
            if (ready > 0) { break; }
            if (ready == 0 || errno != EINTR) { return false; }
        }
    }
    return true;
}

/* The image's rows, through a readback buffer. */
static unsigned char *copyOut(BtrcGpuTexture *texture, uint32_t width, uint32_t height) {
    uint64_t rowBytes = (uint64_t)width * 4u, size = rowBytes * height;
    if (size > SIZE_MAX) { return NULL; }
    BtrcGpuBufferDescriptor wanted = {.size = size, .usage = BTRC_GPU_BUFFER_COPY_DESTINATION, .storage = BTRC_GPU_STORAGE_READBACK, .label = "shared frame capture"};
    BtrcGpuBuffer *buffer = btrc_gpu_buffer_create(device, &wanted, NULL);
    if (!buffer) { return NULL; }
    unsigned char *rows = NULL;
    BtrcGpuBatch *batch = btrc_gpu_batch_begin(device, NULL);
    BtrcGpuTextureRegion region = {.texture = texture, .width = width, .height = height, .depth = 1};
    BtrcGpuTexelLayout layout = {.bytesPerRow = (uint32_t)rowBytes, .rowsPerImage = height};
    BtrcGpuFence *fence = NULL;
    if (batch && btrc_gpu_batch_copy_texture_to_buffer(batch, &region, buffer, &layout, NULL)) {
        fence = btrc_gpu_batch_submit(batch, NULL);
        batch = NULL;
    }
    if (batch) { btrc_gpu_batch_discard(batch); }
    if (fence && btrc_gpu_fence_wait(fence, (uint64_t)WAIT_MS * 1000000u, NULL) == BTRC_GPU_FENCE_SIGNALED) {
        const unsigned char *contents = btrc_gpu_buffer_contents(buffer);
        rows = contents ? malloc((size_t)size) : NULL;
        if (rows) { memcpy(rows, contents, (size_t)size); }
    }
    if (fence) { btrc_gpu_fence_destroy(fence); }
    btrc_gpu_buffer_destroy(buffer);
    return rows;
}

static bool readFrame(const BtrcDmaBufFrame *frame, BtrcWaylandCapturedPicture *picture) {
    const BtrcDmaBufHeader *header = &frame->header;
    uint32_t fourcc = header->fourcc;
    if (fourcc != XRGB8888 && fourcc != ARGB8888 && fourcc != XBGR8888 && fourcc != ABGR8888) { return false; }
    if (header->planes < 1 || header->planes > 4 || !written(frame)) { return false; }
    BtrcGpuDmaBufDescriptor image = {
        .width = header->width,
        .height = header->height,
        .fourcc = fourcc,
        .planeCount = header->planes,
        .modifier = header->modifier,
        .usage = BTRC_GPU_TEXTURE_COPY_SOURCE,
        .label = "shared frame",
    };
    for (uint32_t i = 0; i < header->planes; i++) {
        image.planes[i] = (BtrcGpuDmaBufPlane){.fd = frame->fd[i], .offset = header->plane[i].offset, .stride = header->plane[i].stride};
    }
    BtrcGpuTexture *texture = import(&image);
    if (!texture) { return false; }
    unsigned char *rows = copyOut(texture, header->width, header->height);
    btrc_gpu_texture_destroy(texture);
    if (!rows) { return false; }
    /* The scene samples B, G, R, A in memory: swap the red and blue of the
     * formats that keep red first. */
    if (fourcc == XBGR8888 || fourcc == ABGR8888) {
        size_t count = (size_t)header->width * header->height;
        for (size_t i = 0; i < count; i++) {
            unsigned char red = rows[i * 4];
            rows[i * 4] = rows[i * 4 + 2];
            rows[i * 4 + 2] = red;
        }
    }
    *picture = (BtrcWaylandCapturedPicture){
        .pixels = rows,
        .stride = (size_t)header->width * 4,
        .width = (int)header->width,
        .height = (int)header->height,
        .layout = fourcc == XRGB8888 || fourcc == XBGR8888 ? BTRC_WL_DRM_XRGB : BTRC_WL_DRM_ARGB,
    };
    return true;
}

void btrcLinuxFrameCaptureWithGpu(BtrcLinuxFrameView *view) { btrcLinuxFrameSetReader(view, readFrame); }
