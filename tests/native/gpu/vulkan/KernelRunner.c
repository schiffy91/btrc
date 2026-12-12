/* Runs compute entries on one backend with deterministic inputs and prints
 * every output's bytes, so two backends' results can be compared.
 *
 * tests/unit/python/test_gpu_vulkan_metal_parity.py builds this file with
 * both backends (src/stdlib/GPU/Vulkan/VulkanDriver.c and
 * src/stdlib/GPU/Metal/MetalDriver.m) and a generated RunnerKernels.h,
 * which defines the shader descriptors (each with an MSL and a SPIR-V
 * payload) and one RunnerKernel per entry: its dispatch extent, the scalar
 * leaves of its uniform block and of each buffer's element, and the
 * textures it binds. Built on Windows with
 * src/stdlib/GPU/D3D12/D3D12Driver.c and DXBC payloads as well, it also runs
 * Direct3D 12 (docs/design/gpu-d3d12.md, section 8). Then
 *
 *   runner <metal|vulkan|d3d12>
 *
 * runs every kernel and prints, per kernel, "KERNEL <name>" and one
 * "OUT <slot> <hex bytes>" line per buffer or storage texture it writes,
 * then "DONE". It exits 3 after "UNAVAILABLE" when the backend opens no
 * device. Like DriverProbe.c it calls the driver tables directly and does
 * the front's part itself: the dispatch header, the length words and the
 * workgroup counts.
 *
 * Inputs depend only on the kernel, the slot and the element, never on the
 * backend: floats are multiples of 1/256 in [-4, 4], signed integers in
 * [-16, 16], unsigned ones in [0, 16], so loop bounds and indices stay small.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "btrc_gpu_driver.h"

enum RunnerScalar {
    RUNNER_F32 = 1,
    RUNNER_F16 = 2,
    RUNNER_BF16 = 3,
    RUNNER_I32 = 4,
    RUNNER_U32 = 5,
    RUNNER_I64 = 6,
    RUNNER_U64 = 7,
    RUNNER_U8 = 8,
    RUNNER_BOOL = 9
};

/* `count` consecutive scalars of one kind at `offset`. */
typedef struct RunnerLeaf {
    uint32_t offset;
    uint32_t scalar;
    uint32_t count;
} RunnerLeaf;

typedef struct RunnerBinding {
    uint32_t slot;
    uint32_t kind;     /* BtrcGpuBindingKind */
    bool output;       /* written by the kernel: its bytes are printed */
    /* Buffers. */
    uint32_t elementSize;
    uint32_t count;
    const RunnerLeaf* leaves;
    uint32_t leafCount;
    /* Textures. */
    uint32_t dimension;
    uint32_t format;
    uint32_t width;
    uint32_t height;
    uint32_t layers;
} RunnerBinding;

typedef struct RunnerKernel {
    const char* name;
    const BtrcGpuShaderDescriptor* shader;
    uint32_t extent[3];
    const RunnerLeaf* uniforms;
    uint32_t uniformCount;
    const RunnerBinding* bindings;
    uint32_t bindingCount;
} RunnerKernel;

#include "RunnerKernels.h"

#define WAIT_NANOSECONDS 30000000000ull

static const BtrcGpuDriver* gpu;
static BtrcGpuDevice* device;

/* Bytes per texel of the formats the runner creates. */
static uint32_t btrc_runner_texel_size(uint32_t format) {
    switch (format) {
        case BTRC_GPU_FORMAT_R8_UNORM: return 1;
        case BTRC_GPU_FORMAT_RG8_UNORM:
        case BTRC_GPU_FORMAT_R16_UINT:
        case BTRC_GPU_FORMAT_R16_FLOAT: return 2;
        case BTRC_GPU_FORMAT_RGBA16_FLOAT:
        case BTRC_GPU_FORMAT_RG32_FLOAT: return 8;
        case BTRC_GPU_FORMAT_RGBA32_FLOAT: return 16;
        default: return 4;
    }
}

static void fail(const char* what, const BtrcGpuError* error) {
    printf("FAIL %s: %s\n", what, error != NULL ? error->message : "");
    exit(1);
}

static uint32_t mix(uint32_t seed, uint32_t slot, uint32_t index) {
    uint32_t value = seed * 2654435761u ^ (slot + 1u) * 40503u ^ (index + 7u) * 2246822519u;
    value ^= value >> 15;
    value *= 2246822519u;
    value ^= value >> 13;
    return value;
}

static uint16_t half_of(float value) {
    /* Inputs are multiples of 1/256 in [-4, 4]: exact in binary16. */
    uint32_t bits;
    memcpy(&bits, &value, sizeof bits);
    uint32_t sign = (bits >> 16) & 0x8000u;
    if ((bits & 0x7FFFFFFFu) == 0) { return (uint16_t)sign; }
    int exponent = (int)((bits >> 23) & 0xFFu) - 127 + 15;
    return (uint16_t)(sign | ((uint32_t)exponent << 10) | ((bits & 0x7FFFFFu) >> 13));
}

/* Writes one deterministic scalar of kind `scalar` at `at`. */
static void fill_scalar(uint8_t* at, uint32_t scalar, uint32_t hash) {
    float real = (float)((int32_t)(hash % 2049u) - 1024) / 256.0f;
    int32_t whole = (int32_t)(hash % 33u) - 16;
    uint32_t natural = hash % 17u;
    switch (scalar) {
        case RUNNER_F32: memcpy(at, &real, 4); break;
        case RUNNER_F16: {
            uint16_t half = half_of(real);
            memcpy(at, &half, 2);
            break;
        }
        case RUNNER_BF16: {
            uint32_t bits;
            memcpy(&bits, &real, 4);
            uint16_t brain = (uint16_t)(bits >> 16);
            memcpy(at, &brain, 2);
            break;
        }
        case RUNNER_I32: memcpy(at, &whole, 4); break;
        case RUNNER_U32: memcpy(at, &natural, 4); break;
        case RUNNER_I64: {
            int64_t wide = whole;
            memcpy(at, &wide, 8);
            break;
        }
        case RUNNER_U64: {
            uint64_t wide = natural;
            memcpy(at, &wide, 8);
            break;
        }
        case RUNNER_U8: *at = (uint8_t)natural; break;
        case RUNNER_BOOL: *at = (uint8_t)(hash & 1u); break;
        default: break;
    }
}

static uint32_t scalar_size(uint32_t scalar) {
    switch (scalar) {
        case RUNNER_F16:
        case RUNNER_BF16: return 2;
        case RUNNER_I64:
        case RUNNER_U64: return 8;
        case RUNNER_U8:
        case RUNNER_BOOL: return 1;
        default: return 4;
    }
}

static void fill_leaves(uint8_t* base, const RunnerLeaf* leaves, uint32_t leafCount, uint32_t seed, uint32_t slot, uint32_t element) {
    uint32_t index = 0;
    for (uint32_t leaf = 0; leaf < leafCount; leaf++) {
        for (uint32_t component = 0; component < leaves[leaf].count; component++) {
            uint8_t* at = base + leaves[leaf].offset + component * scalar_size(leaves[leaf].scalar);
            fill_scalar(at, leaves[leaf].scalar, mix(seed, slot, element * 64u + index++));
        }
    }
}

static void print_bytes(uint32_t slot, const uint8_t* bytes, uint64_t size) {
    printf("OUT %u ", (unsigned)slot);
    for (uint64_t index = 0; index < size; index++) { printf("%02x", bytes[index]); }
    printf("\n");
}

static BtrcGpuBatch* begin(void) {
    BtrcGpuError error = {0};
    BtrcGpuBatch* batch = gpu->batch_begin(device, &error);
    if (batch == NULL) { fail("batch_begin", &error); }
    return batch;
}

static void submit_and_wait(BtrcGpuBatch* batch) {
    BtrcGpuError error = {0};
    BtrcGpuFence* fence = gpu->batch_submit(batch, &error);
    if (fence == NULL) { fail("batch_submit", &error); }
    if (gpu->fence_wait(fence, WAIT_NANOSECONDS, &error) != BTRC_GPU_FENCE_SIGNALED) { fail("fence_wait", &error); }
    gpu->fence_destroy(fence);
}

static bool is_texture(uint32_t kind) { return kind == BTRC_GPU_BINDING_TEXTURE || kind == BTRC_GPU_BINDING_STORAGE_TEXTURE || kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE; }

static void run(const RunnerKernel* kernel, uint32_t seed) {
    const BtrcGpuShaderDescriptor* shader = kernel->shader;
    BtrcGpuError error = {0};
    BtrcGpuPipeline* pipeline = gpu->compute_pipeline_create(device, shader, &error);
    if (pipeline == NULL) { fail(kernel->name, &error); }
    BtrcGpuBoundResource resources[BTRC_GPU_MAX_BINDING_SLOTS];
    BtrcGpuBuffer* buffers[BTRC_GPU_MAX_BINDING_SLOTS] = {0};
    BtrcGpuTexture* textures[BTRC_GPU_MAX_BINDING_SLOTS] = {0};
    BtrcGpuSamplerDescriptor nearest = {BTRC_GPU_FILTER_NEAREST, BTRC_GPU_FILTER_NEAREST, BTRC_GPU_FILTER_NEAREST, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, 1, 0};
    BtrcGpuSampler* sampler = gpu->sampler_create(device, &nearest, &error);
    if (sampler == NULL) { fail("sampler_create", &error); }
    uint8_t* uniforms = calloc(1, shader->uniformSize > 0 ? shader->uniformSize : 1);
    fill_leaves(uniforms, kernel->uniforms, kernel->uniformCount, seed, 99u, 0);
    uint32_t header[4] = {kernel->extent[0], kernel->extent[1], kernel->extent[2], 0};
    if (shader->uniformSize >= sizeof header) { memcpy(uniforms, header, sizeof header); }

    uint32_t count = 0;
    BtrcGpuBatch* uploads = begin();
    for (uint32_t index = 0; index < kernel->bindingCount; index++) {
        const RunnerBinding* binding = &kernel->bindings[index];
        BtrcGpuBoundResource* resource = &resources[count++];
        memset(resource, 0, sizeof *resource);
        resource->slot = binding->slot;
        resource->stage = BTRC_GPU_STAGE_COMPUTE;
        if (binding->kind == BTRC_GPU_BINDING_BUFFER) {
            uint64_t size = (uint64_t)binding->elementSize * binding->count;
            BtrcGpuBufferDescriptor described = {size, BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_SHARED, "runner"};
            BtrcGpuBuffer* buffer = gpu->buffer_create(device, &described, &error);
            if (buffer == NULL) { fail("buffer_create", &error); }
            uint8_t* bytes = gpu->buffer_contents(buffer);
            memset(bytes, 0, (size_t)size);
            for (uint32_t element = 0; element < binding->count; element++) { fill_leaves(bytes + (size_t)element * binding->elementSize, binding->leaves, binding->leafCount, seed, binding->slot, element); }
            gpu->buffer_did_modify(buffer, 0, size);
            buffers[index] = buffer;
            resource->buffer = buffer;
            for (uint32_t row = 0; row < shader->bindingCount; row++) {
                const BtrcGpuBindingDescriptor* described = &shader->bindings[row];
                if (described->slot == binding->slot && described->lengthOffset != BTRC_GPU_NO_LENGTH) { memcpy(uniforms + described->lengthOffset, &binding->count, sizeof binding->count); }
            }
        } else if (is_texture(binding->kind)) {
            uint32_t usage = BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION;
            if (binding->kind == BTRC_GPU_BINDING_STORAGE_TEXTURE) { usage |= BTRC_GPU_TEXTURE_STORAGE; }
            BtrcGpuTextureDescriptor described = {binding->dimension, binding->format, binding->width, binding->height, binding->layers, 1, 1, usage, "runner"};
            BtrcGpuTexture* texture = gpu->texture_create(device, &described, &error);
            if (texture == NULL) { fail("texture_create", &error); }
            textures[index] = texture;
            resource->texture = texture;
            if (binding->kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE) { resource->sampler = sampler; }
            uint32_t texel = btrc_runner_texel_size(binding->format);
            uint64_t size = (uint64_t)binding->width * binding->height * binding->layers * texel;
            BtrcGpuBufferDescriptor staging = {size, BTRC_GPU_BUFFER_COPY_SOURCE, BTRC_GPU_STORAGE_UPLOAD, "runner"};
            BtrcGpuBuffer* buffer = gpu->buffer_create(device, &staging, &error);
            if (buffer == NULL) { fail("buffer_create", &error); }
            uint8_t* bytes = gpu->buffer_contents(buffer);
            for (uint64_t byte = 0; byte < size; byte++) { bytes[byte] = binding->output ? 0 : (uint8_t)(mix(seed, binding->slot, (uint32_t)byte) & 0xFFu); }
            BtrcGpuTexelLayout layout = {0, binding->width * texel, binding->height};
            BtrcGpuTextureRegion region = {texture, 0, 0, 0, 0, binding->width, binding->height, binding->layers, 0};
            if (!gpu->batch_copy_buffer_to_texture(uploads, buffer, &layout, &region, &error)) { fail("batch_copy_buffer_to_texture", &error); }
            buffers[index] = buffer;
        } else if (binding->kind == BTRC_GPU_BINDING_SAMPLER) {
            resource->sampler = sampler;
        } else {
            count--; /* the uniform block travels in `uniforms` */
        }
    }
    submit_and_wait(uploads);

    uint32_t groups[3] = {kernel->extent[0], kernel->extent[1], kernel->extent[2]};
    if (shader->dispatchShape != BTRC_GPU_DISPATCH_GROUPS) {
        for (int axis = 0; axis < 3; axis++) { groups[axis] = (groups[axis] + shader->workgroupSize[axis] - 1) / shader->workgroupSize[axis]; }
    }
    BtrcGpuArguments arguments = {
        .shaders = {shader, NULL}, .uniforms = {shader->uniformSize > 0 ? uniforms : NULL, NULL},
        .resources = resources, .resourceCount = count,
    };
    BtrcGpuBatch* batch = begin();
    if (!gpu->batch_dispatch(batch, pipeline, &arguments, groups[0], groups[1], groups[2], &error)) { fail("batch_dispatch", &error); }
    BtrcGpuBuffer* readbacks[BTRC_GPU_MAX_BINDING_SLOTS] = {0};
    for (uint32_t index = 0; index < kernel->bindingCount; index++) {
        const RunnerBinding* binding = &kernel->bindings[index];
        if (!binding->output || binding->kind != BTRC_GPU_BINDING_STORAGE_TEXTURE) { continue; }
        uint32_t texel = btrc_runner_texel_size(binding->format);
        uint64_t size = (uint64_t)binding->width * binding->height * binding->layers * texel;
        BtrcGpuBufferDescriptor described = {size, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK, "runner"};
        readbacks[index] = gpu->buffer_create(device, &described, &error);
        if (readbacks[index] == NULL) { fail("buffer_create", &error); }
        BtrcGpuTexelLayout layout = {0, binding->width * texel, binding->height};
        BtrcGpuTextureRegion region = {textures[index], 0, 0, 0, 0, binding->width, binding->height, binding->layers, 0};
        if (!gpu->batch_copy_texture_to_buffer(batch, &region, readbacks[index], &layout, &error)) { fail("batch_copy_texture_to_buffer", &error); }
    }
    submit_and_wait(batch);

    printf("KERNEL %s\n", kernel->name);
    for (uint32_t index = 0; index < kernel->bindingCount; index++) {
        const RunnerBinding* binding = &kernel->bindings[index];
        if (binding->output && binding->kind == BTRC_GPU_BINDING_BUFFER) { print_bytes(binding->slot, gpu->buffer_contents(buffers[index]), (uint64_t)binding->elementSize * binding->count); }
        if (readbacks[index] != NULL) {
            print_bytes(binding->slot, gpu->buffer_contents(readbacks[index]), (uint64_t)binding->width * binding->height * binding->layers * btrc_runner_texel_size(binding->format));
            gpu->buffer_destroy(readbacks[index]);
        }
        if (buffers[index] != NULL) { gpu->buffer_destroy(buffers[index]); }
        if (textures[index] != NULL) { gpu->texture_destroy(textures[index]); }
    }
    gpu->sampler_destroy(sampler);
    gpu->pipeline_destroy(pipeline);
    free(uniforms);
}

int main(int argc, char** argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <metal|vulkan|d3d12>\n", argv[0]);
        return 2;
    }
    if (strcmp(argv[1], "vulkan") == 0) {
        gpu = btrc_gpu_vulkan_driver();
#if defined(__APPLE__)
    } else if (strcmp(argv[1], "metal") == 0) {
        gpu = btrc_gpu_metal_driver();
#endif
#if defined(_WIN32)
    } else if (strcmp(argv[1], "d3d12") == 0) {
        gpu = btrc_gpu_d3d12_driver();
#endif
    } else {
        fprintf(stderr, "no backend %s here\n", argv[1]);
        return 2;
    }
    if (!gpu->available()) {
        printf("UNAVAILABLE\n");
        return 3;
    }
    BtrcGpuDeviceDescriptor descriptor = {.backend = gpu->backend, .deviceIndex = -1};
    BtrcGpuError error = {0};
    device = gpu->device_open(&descriptor, &error);
    if (device == NULL) {
        printf("UNAVAILABLE %s\n", error.message);
        return 3;
    }
    BtrcGpuDeviceInfo info;
    gpu->device_info(device, &info);
    for (uint32_t index = 0; index < sizeof runner_kernels / sizeof runner_kernels[0]; index++) {
        const RunnerKernel* kernel = &runner_kernels[index];
        if ((kernel->shader->requiredFeatures & ~info.features) != 0) {
            printf("KERNEL %s\nSKIPPED features\n", kernel->name);
            continue;
        }
        run(kernel, index + 1u);
    }
    gpu->device_close(device);
    printf("DONE\n");
    return 0;
}
