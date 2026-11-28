/* Shared by the wgpu driver tests: each program drives the wgpu backend
 * through the front (btrc_gpu_* in src/runtime/gpu/btrc_gpu.c) on a real
 * device, prints one PASS line per check and exits non-zero at the first
 * failure. Without a device it prints the skip reason of
 * docs/design/gpu-native.md, section 9.7, and exits with status 77. */
#ifndef BTRC_GPU_WGPU_TEST_H
#define BTRC_GPU_WGPU_TEST_H

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "btrc_gpu_driver.h"

#define WGPU_TEST_SKIP_STATUS 77
/* Ten seconds: far longer than any batch here takes, and still a bound. */
#define WGPU_TEST_WAIT UINT64_C(10000000000)

#define CHECK(condition, name) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "FAIL: %s (%s:%d)\n", name, __FILE__, __LINE__); \
            exit(1); \
        } \
        printf("PASS: %s\n", name); \
    } while (0)

#define CHECK_OK(condition, error, name) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "FAIL: %s: [%d] %s (%s:%d)\n", name, (int)(error).status, (error).message, __FILE__, __LINE__); \
            exit(1); \
        } \
        printf("PASS: %s\n", name); \
    } while (0)

static inline BtrcGpuDevice* wgpu_test_open(void) {
    if (!btrc_gpu_available(BTRC_GPU_BACKEND_WEBGPU)) {
        printf("SKIP: requires a GPU device\n");
        exit(WGPU_TEST_SKIP_STATUS);
    }
    BtrcGpuDeviceDescriptor descriptor;
    memset(&descriptor, 0, sizeof(descriptor));
    descriptor.backend = BTRC_GPU_BACKEND_WEBGPU;
    descriptor.deviceIndex = -1;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuDevice* device = btrc_gpu_device_open(&descriptor, &error);
    CHECK_OK(device != NULL, error, "the wgpu device opens");
    return device;
}

static inline BtrcGpuBuffer* wgpu_test_buffer(BtrcGpuDevice* device, uint64_t size, uint32_t usage, uint32_t storage, const char* label) {
    BtrcGpuBufferDescriptor descriptor;
    memset(&descriptor, 0, sizeof(descriptor));
    descriptor.size = size;
    descriptor.usage = usage;
    descriptor.storage = storage;
    descriptor.label = label;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuBuffer* buffer = btrc_gpu_buffer_create(device, &descriptor, &error);
    if (buffer == NULL) {
        fprintf(stderr, "FAIL: buffer '%s': [%d] %s\n", label, (int)error.status, error.message);
        exit(1);
    }
    return buffer;
}

static inline BtrcGpuTexture* wgpu_test_texture(BtrcGpuDevice* device, uint32_t width, uint32_t height, uint32_t format, uint32_t usage, const char* label) {
    BtrcGpuTextureDescriptor descriptor;
    memset(&descriptor, 0, sizeof(descriptor));
    descriptor.dimension = BTRC_GPU_TEXTURE_2D;
    descriptor.format = format;
    descriptor.width = width;
    descriptor.height = height;
    descriptor.depthOrLayers = 1;
    descriptor.mipLevels = 1;
    descriptor.sampleCount = 1;
    descriptor.usage = usage;
    descriptor.label = label;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuTexture* texture = btrc_gpu_texture_create(device, &descriptor, &error);
    if (texture == NULL) {
        fprintf(stderr, "FAIL: texture '%s': [%d] %s\n", label, (int)error.status, error.message);
        exit(1);
    }
    return texture;
}

static inline BtrcGpuBatch* wgpu_test_batch(BtrcGpuDevice* device) {
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuBatch* batch = btrc_gpu_batch_begin(device, &error);
    if (batch == NULL) {
        fprintf(stderr, "FAIL: batch: [%d] %s\n", (int)error.status, error.message);
        exit(1);
    }
    return batch;
}

/* Submits, waits within the bound, and requires the fence to signal. */
static inline void wgpu_test_run(BtrcGpuBatch* batch, const char* name) {
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuFence* fence = btrc_gpu_batch_submit(batch, &error);
    CHECK_OK(fence != NULL, error, name);
    BtrcGpuFenceState state = btrc_gpu_fence_wait(fence, WGPU_TEST_WAIT, &error);
    if (state != BTRC_GPU_FENCE_SIGNALED) {
        fprintf(stderr, "FAIL: %s: fence state %d: [%d] %s\n", name, (int)state, (int)error.status, error.message);
        exit(1);
    }
    btrc_gpu_fence_destroy(fence);
}

static inline BtrcGpuTextureRegion wgpu_test_region(BtrcGpuTexture* texture, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    BtrcGpuTextureRegion region;
    memset(&region, 0, sizeof(region));
    region.texture = texture;
    region.x = x;
    region.y = y;
    region.width = width;
    region.height = height;
    region.depth = 1;
    return region;
}

#endif /* BTRC_GPU_WGPU_TEST_H */
