/* Shared by the front_*.c programs: the driver front driven through the
 * recording fake (fake_driver.h). Each program prints one PASS line per
 * section and returns non-zero when a check failed. */
#ifndef BTRC_GPU_FRONT_TEST_H
#define BTRC_GPU_FRONT_TEST_H

#include "btrc_gpu_backend_access.h"
#include "fake_driver.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int front_failures = 0;

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition); \
            front_failures++; \
        } \
    } while (0)

/* `succeeded` is an expression that runs one front call with `&error_` and
 * is true when the call succeeded. The call must fail with `status`, name
 * `text` in its message, and reach no member of the fake. */
#define REJECTED_AS(status_, succeeded, text) \
    do { \
        BtrcGpuError error_; \
        uint32_t before_ = btrc_gpu_fake_call_count(NULL); \
        memset(&error_, 0, sizeof error_); \
        if ((succeeded)) { \
            fprintf(stderr, "FAIL %s:%d: accepted: %s\n", __FILE__, __LINE__, #succeeded); \
            front_failures++; \
        } else if (error_.status != (status_) || strstr(error_.message, (text)) == NULL) { \
            fprintf(stderr, "FAIL %s:%d: status %d, message '%s'; wanted status %d naming '%s'\n", __FILE__, __LINE__, (int)error_.status, error_.message, (int)(status_), (text)); \
            front_failures++; \
        } else if (btrc_gpu_fake_call_count(NULL) != before_) { \
            fprintf(stderr, "FAIL %s:%d: the backend was called before the rejection: %s\n", __FILE__, __LINE__, #succeeded); \
            front_failures++; \
        } \
    } while (0)

#define REJECTED(succeeded, text) REJECTED_AS(BTRC_GPU_INVALID_ARGUMENT, succeeded, text)

/* The call must succeed; a failure prints the front's message. */
#define ACCEPTED(succeeded) \
    do { \
        BtrcGpuError error_; \
        memset(&error_, 0, sizeof error_); \
        if (!(succeeded)) { \
            fprintf(stderr, "FAIL %s:%d: rejected (%d: %s): %s\n", __FILE__, __LINE__, (int)error_.status, error_.message, #succeeded); \
            front_failures++; \
        } \
    } while (0)

static inline int front_finish(const char* program) {
    if (front_failures == 0) { printf("PASS %s\n", program); }
    return front_failures == 0 ? 0 : 1;
}

/* Installs the fake as the only backend and opens a device on it. */
static inline BtrcGpuDevice* front_open_device(void) {
    BtrcGpuDeviceDescriptor descriptor;
    BtrcGpuError error;
    BtrcGpuDevice* device;
    memset(&descriptor, 0, sizeof descriptor);
    memset(&error, 0, sizeof error);
    descriptor.deviceIndex = -1;
    device = btrc_gpu_device_open(&descriptor, &error);
    if (device == NULL) {
        fprintf(stderr, "cannot open the fake GPU device: %s\n", error.message);
        exit(2);
    }
    return device;
}

static inline BtrcGpuBuffer* front_new_buffer(BtrcGpuDevice* device, uint64_t size, uint32_t usage, uint32_t storage) {
    BtrcGpuBufferDescriptor descriptor = {size, usage, storage, "test buffer"};
    BtrcGpuError error;
    BtrcGpuBuffer* buffer;
    memset(&error, 0, sizeof error);
    buffer = btrc_gpu_buffer_create(device, &descriptor, &error);
    if (buffer == NULL) {
        fprintf(stderr, "cannot create a fake GPU buffer: %s\n", error.message);
        exit(2);
    }
    return buffer;
}

static inline BtrcGpuTextureDescriptor front_texture_descriptor(uint32_t dimension, uint32_t format, uint32_t width, uint32_t height, uint32_t depthOrLayers, uint32_t usage) {
    BtrcGpuTextureDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.dimension = dimension;
    descriptor.format = format;
    descriptor.width = width;
    descriptor.height = height;
    descriptor.depthOrLayers = depthOrLayers;
    descriptor.mipLevels = 1u;
    descriptor.sampleCount = 1u;
    descriptor.usage = usage;
    descriptor.label = "test texture";
    return descriptor;
}

static inline BtrcGpuTexture* front_new_texture(BtrcGpuDevice* device, uint32_t dimension, uint32_t format, uint32_t width, uint32_t height, uint32_t depthOrLayers, uint32_t usage) {
    BtrcGpuTextureDescriptor descriptor = front_texture_descriptor(dimension, format, width, height, depthOrLayers, usage);
    BtrcGpuError error;
    BtrcGpuTexture* texture;
    memset(&error, 0, sizeof error);
    texture = btrc_gpu_texture_create(device, &descriptor, &error);
    if (texture == NULL) {
        fprintf(stderr, "cannot create a fake GPU texture: %s\n", error.message);
        exit(2);
    }
    return texture;
}

static inline BtrcGpuBatch* front_new_batch(BtrcGpuDevice* device) {
    BtrcGpuError error;
    BtrcGpuBatch* batch;
    memset(&error, 0, sizeof error);
    batch = btrc_gpu_batch_begin(device, &error);
    if (batch == NULL) {
        fprintf(stderr, "cannot begin a fake GPU batch: %s\n", error.message);
        exit(2);
    }
    return batch;
}

/* Submits, waits without a limit and destroys the fence. */
static inline bool front_run_batch(BtrcGpuBatch* batch) {
    BtrcGpuError error;
    BtrcGpuFence* fence;
    bool signaled;
    memset(&error, 0, sizeof error);
    fence = btrc_gpu_batch_submit(batch, &error);
    if (fence == NULL) {
        fprintf(stderr, "cannot submit a fake GPU batch: %s\n", error.message);
        return false;
    }
    signaled = btrc_gpu_fence_wait(fence, UINT64_MAX, &error) == BTRC_GPU_FENCE_SIGNALED;
    btrc_gpu_fence_destroy(fence);
    return signaled;
}

/* The payload every test shader carries: the fake reports itself as Metal. */
static const char front_payload_text[] = "fake kernel";
static const BtrcGpuShaderPayload front_payloads[] = {{BTRC_GPU_PAYLOAD_MSL_SOURCE, 0u, front_payload_text, sizeof front_payload_text, "entry"}};

/* A descriptor with the given stage and bindings and nothing stage-specific.
 * The front identifies a descriptor by its address and caches a compute
 * pipeline per address, so a caller stores the result in static storage, as
 * the compiler's descriptors are: two descriptors must never share a stack
 * slot. */
static inline BtrcGpuShaderDescriptor front_shader(uint32_t stage, const char* name, const BtrcGpuBindingDescriptor* bindings, uint32_t bindingCount, uint32_t uniformSize) {
    BtrcGpuShaderDescriptor shader;
    memset(&shader, 0, sizeof shader);
    shader.abi = BTRC_GPU_DRIVER_ABI;
    shader.stage = stage;
    shader.name = name;
    shader.payloads = front_payloads;
    shader.payloadCount = 1u;
    shader.bindings = bindings;
    shader.bindingCount = bindingCount;
    shader.uniformSize = uniformSize;
    if (stage == BTRC_GPU_STAGE_COMPUTE) {
        shader.dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS;
        shader.workgroupSize[0] = 64u;
        shader.workgroupSize[1] = 1u;
        shader.workgroupSize[2] = 1u;
    }
    if (stage == BTRC_GPU_STAGE_PIXEL) { shader.colorTargetCount = 1u; }
    return shader;
}

static inline BtrcGpuArguments front_arguments(const BtrcGpuShaderDescriptor* first, const BtrcGpuShaderDescriptor* second, void* firstUniforms, void* secondUniforms, const BtrcGpuBoundResource* resources, uint32_t resourceCount) {
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof arguments);
    arguments.shaders[0] = first;
    arguments.shaders[1] = second;
    arguments.uniforms[0] = firstUniforms;
    arguments.uniforms[1] = secondUniforms;
    arguments.resources = resources;
    arguments.resourceCount = resourceCount;
    return arguments;
}

static inline BtrcGpuBoundResource front_bound_buffer(uint32_t slot, uint32_t stage, BtrcGpuBuffer* buffer) {
    BtrcGpuBoundResource resource;
    memset(&resource, 0, sizeof resource);
    resource.slot = slot;
    resource.stage = stage;
    resource.buffer = buffer;
    return resource;
}

static inline BtrcGpuBoundResource front_bound_texture(uint32_t slot, uint32_t stage, BtrcGpuTexture* texture) {
    BtrcGpuBoundResource resource;
    memset(&resource, 0, sizeof resource);
    resource.slot = slot;
    resource.stage = stage;
    resource.texture = texture;
    return resource;
}

static inline uint32_t front_word(const void* bytes, uint32_t offset) {
    uint32_t value;
    memcpy(&value, (const unsigned char*)bytes + offset, sizeof value);
    return value;
}

#endif /* BTRC_GPU_FRONT_TEST_H */
