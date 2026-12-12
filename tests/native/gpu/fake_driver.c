/* The recording BtrcGpuDriver declared in fake_driver.h. Strict C11 plus
 * POSIX threads; the tests that use it run on macOS and Linux. */
#if !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE 1
#endif

#include "fake_driver.h"

#ifndef BTRC_GPU_BACKEND_ACCESS_H
#include "btrc_gpu_backend_access.h"
#endif

#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* ------------------------------------------------------------------ */
/* Recording                                                           */
/* ------------------------------------------------------------------ */

#define FAKE_MEMBERS(X) \
    X(available) X(device_open) X(device_close) X(device_info) X(device_wait_idle) \
    X(buffer_create) X(buffer_wrap_host) X(buffer_destroy) X(buffer_contents) X(buffer_did_modify) \
    X(texture_create) X(texture_destroy) X(sampler_create) X(sampler_destroy) \
    X(compute_pipeline_create) X(render_pipeline_create) X(pipeline_destroy) \
    X(batch_begin) X(batch_discard) X(batch_submit) X(batch_dispatch) X(batch_dispatch_indirect) \
    X(batch_copy_buffer) X(batch_copy_texture) X(batch_copy_buffer_to_texture) X(batch_copy_texture_to_buffer) \
    X(batch_generate_mipmaps) X(batch_render_begin) X(batch_render_end) X(batch_set_viewport) X(batch_set_scissor) \
    X(batch_set_stencil_reference) X(batch_set_vertex_buffer) X(batch_set_index_buffer) \
    X(batch_draw) X(batch_draw_indexed) X(batch_draw_indirect) X(batch_present) \
    X(fence_state) X(fence_wait) X(fence_destroy) \
    X(surface_create) X(surface_configure) X(surface_acquire) X(surface_discard) X(surface_destroy) X(surface_capabilities) X(blas_gemm)

typedef enum FakeMember {
#define X(name) FAKE_##name,
    FAKE_MEMBERS(X)
#undef X
    FAKE_MEMBER_COUNT
} FakeMember;

static const char* const fake_member_names[FAKE_MEMBER_COUNT] = {
#define X(name) #name,
    FAKE_MEMBERS(X)
#undef X
};

#define FAKE_DEFAULT_FEATURES ((uint32_t)(BTRC_GPU_FEATURE_FLOAT16 | BTRC_GPU_FEATURE_BFLOAT16 | BTRC_GPU_FEATURE_INT64 | BTRC_GPU_FEATURE_STORAGE_8BIT | BTRC_GPU_FEATURE_STORAGE_16BIT | BTRC_GPU_FEATURE_FORMATLESS_STORAGE | BTRC_GPU_FEATURE_RENDER | BTRC_GPU_FEATURE_INDIRECT))

typedef struct FakeLimits {
    uint32_t maxTextureDimension2D;
    uint32_t maxTextureDimension3D;
    uint32_t maxTextureArrayLayers;
    uint64_t maxBufferSize;
    uint64_t maxBufferBindingSize;
    uint64_t totalMemory;
} FakeLimits;

static const FakeLimits fake_default_limits = {16384u, 2048u, 2048u, (uint64_t)1 << 36, (uint64_t)1 << 32, (uint64_t)1 << 36};

static pthread_mutex_t fake_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t fake_released = PTHREAD_COND_INITIALIZER;
static bool fake_is_available = true;
static bool fake_reject_zero_specialization = false;
static uint32_t fake_fence_mode = 0u;
static uint32_t fake_features = FAKE_DEFAULT_FEATURES;
/* Bit (1 << BtrcGpuColorSpace) for each space a surface presents. */
#define FAKE_DEFAULT_COLOR_SPACES ((1u << BTRC_GPU_COLOR_SPACE_DEFAULT) | (1u << BTRC_GPU_COLOR_SPACE_SRGB))
static uint32_t fake_color_spaces = FAKE_DEFAULT_COLOR_SPACES;
static FakeLimits fake_limits = {16384u, 2048u, 2048u, (uint64_t)1 << 36, (uint64_t)1 << 32, (uint64_t)1 << 36};
/* Pending fences are numbered from 1; one is signaled once the released
 * mark has reached its number. */
static uint64_t fake_pending_issued = 0u;
static uint64_t fake_pending_released = 0u;
static uint32_t fake_counts[FAKE_MEMBER_COUNT];
static uint32_t fake_groups[3];
static char fake_log_text[1u << 18];
static size_t fake_log_length = 0u;

static void fake_note(FakeMember member, const char* format, ...)
#if defined(__GNUC__) || defined(__clang__)
    __attribute__((format(printf, 2, 3)))
#endif
    ;

/* Counts a call and appends its line. A full log drops later lines. */
static void fake_note(FakeMember member, const char* format, ...) {
    va_list arguments;
    size_t room;
    int written;
    pthread_mutex_lock(&fake_lock);
    fake_counts[member]++;
    room = sizeof fake_log_text - fake_log_length;
    written = snprintf(fake_log_text + fake_log_length, room, "%s", fake_member_names[member]);
    if (written > 0 && (size_t)written + 2u < room) {
        size_t start = fake_log_length + (size_t)written;
        fake_log_text[start] = ' ';
        va_start(arguments, format);
        written = vsnprintf(fake_log_text + start + 1u, sizeof fake_log_text - start - 1u, format, arguments);
        va_end(arguments);
        if (written >= 0 && start + 1u + (size_t)written + 2u < sizeof fake_log_text) {
            size_t end = start + 1u + (size_t)written;
            if (written == 0) { end = start; }
            fake_log_text[end] = '\n';
            fake_log_text[end + 1u] = '\0';
            fake_log_length = end + 1u;
        } else {
            fake_log_text[fake_log_length] = '\0';
        }
    } else {
        fake_log_text[fake_log_length] = '\0';
    }
    pthread_mutex_unlock(&fake_lock);
}

static bool fake_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* message) {
    if (error != NULL) {
        error->status = status;
        (void)snprintf(error->message, sizeof error->message, "%s", message);
    }
    return false;
}

static const char* fake_shader(const BtrcGpuShaderDescriptor* shader) { return shader != NULL && shader->name != NULL ? shader->name : "-"; }

/* ------------------------------------------------------------------ */
/* Objects                                                             */
/* ------------------------------------------------------------------ */

typedef struct FakeBuffer {
    uint32_t references; /* the owner plus every recorded command */
    uint64_t size;
    uint32_t usage;
    uint32_t storage;
    unsigned char* bytes;
    BtrcGpuHostRelease release; /* wrapped host memory */
    void* context;
    bool wrapped;
} FakeBuffer;

typedef struct FakeTexture {
    uint32_t references;
    BtrcGpuTextureDescriptor descriptor;
    unsigned char* texels; /* every mip level, level 0 first */
} FakeTexture;

typedef struct FakePipeline {
    const BtrcGpuShaderDescriptor* first;
    const BtrcGpuShaderDescriptor* second;
} FakePipeline;

typedef enum FakeCommandKind {
    FAKE_COMMAND_COPY_BUFFER,
    FAKE_COMMAND_COPY_TEXTURE,
    FAKE_COMMAND_BUFFER_TO_TEXTURE,
    FAKE_COMMAND_TEXTURE_TO_BUFFER,
    FAKE_COMMAND_CLEAR
} FakeCommandKind;

typedef struct FakeRegion {
    FakeTexture* texture;
    uint32_t mipLevel;
    uint32_t x;
    uint32_t y;
    uint32_t z;
    uint32_t width;
    uint32_t height;
    uint32_t depth;
} FakeRegion;

typedef struct FakeCommand {
    FakeCommandKind kind;
    FakeBuffer* buffer;      /* source of a buffer copy; the buffer of a texel copy */
    FakeBuffer* destination; /* destination of a buffer copy */
    uint64_t sourceOffset;
    uint64_t destinationOffset;
    uint64_t size;
    FakeRegion source;       /* also the cleared region */
    FakeRegion target;
    BtrcGpuTexelLayout layout;
    float clear[4];
} FakeCommand;

typedef struct FakeBatch {
    FakeCommand* commands;
    uint32_t count;
    uint32_t capacity;
} FakeBatch;

typedef struct FakeFence {
    uint32_t mode;
    uint64_t number;
} FakeFence;

typedef struct FakeSurface {
    BtrcGpuSurfaceConfiguration configuration;
    FakeTexture* frame;
} FakeSurface;

static uint32_t fake_texel_size(uint32_t format) {
    switch (format) {
    case BTRC_GPU_FORMAT_R8_UNORM: return 1u;
    case BTRC_GPU_FORMAT_RG8_UNORM:
    case BTRC_GPU_FORMAT_R16_UINT:
    case BTRC_GPU_FORMAT_R16_FLOAT: return 2u;
    case BTRC_GPU_FORMAT_RGBA16_FLOAT:
    case BTRC_GPU_FORMAT_RG32_FLOAT:
    case BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8: return 8u;
    case BTRC_GPU_FORMAT_RGBA32_FLOAT: return 16u;
    default: return 4u;
    }
}

static uint32_t fake_mip(uint32_t extent, uint32_t level) {
    uint32_t reduced = extent >> level;
    return reduced == 0u ? 1u : reduced;
}

/* Layers of one mip level: slices of a 3D texture, else array layers. */
static uint32_t fake_layers(const FakeTexture* texture, uint32_t level) {
    return texture->descriptor.dimension == BTRC_GPU_TEXTURE_3D ? fake_mip(texture->descriptor.depthOrLayers, level) : texture->descriptor.depthOrLayers;
}

static uint64_t fake_level_bytes(const FakeTexture* texture, uint32_t level) {
    return (uint64_t)fake_mip(texture->descriptor.width, level) * fake_mip(texture->descriptor.height, level) * fake_layers(texture, level) * fake_texel_size(texture->descriptor.format);
}

/* The address of texel (x, y) of a layer of a mip level. */
static unsigned char* fake_texel(const FakeTexture* texture, uint32_t level, uint32_t x, uint32_t y, uint32_t layer) {
    uint64_t offset = 0u;
    uint64_t texel = fake_texel_size(texture->descriptor.format);
    uint64_t width = fake_mip(texture->descriptor.width, level);
    uint64_t height = fake_mip(texture->descriptor.height, level);
    for (uint32_t earlier = 0u; earlier < level; earlier++) { offset += fake_level_bytes(texture, earlier); }
    return texture->texels + offset + (((uint64_t)layer * height + y) * width + x) * texel;
}

static FakeTexture* fake_new_texture(const BtrcGpuTextureDescriptor* descriptor) {
    FakeTexture* texture = (FakeTexture*)calloc(1u, sizeof *texture);
    uint64_t bytes = 0u;
    if (texture == NULL) { return NULL; }
    texture->references = 1u;
    texture->descriptor = *descriptor;
    texture->descriptor.label = NULL;
    for (uint32_t level = 0u; level < descriptor->mipLevels; level++) { bytes += fake_level_bytes(texture, level); }
    texture->texels = (unsigned char*)calloc((size_t)bytes, 1u);
    if (texture->texels == NULL) {
        free(texture);
        return NULL;
    }
    return texture;
}

static void fake_release_buffer(FakeBuffer* buffer) {
    if (buffer == NULL || --buffer->references != 0u) { return; }
    if (buffer->wrapped) {
        if (buffer->release != NULL) { buffer->release(buffer->bytes, buffer->size, buffer->context); }
    } else {
        free(buffer->bytes);
    }
    free(buffer);
}

static void fake_release_texture(FakeTexture* texture) {
    if (texture == NULL || --texture->references != 0u) { return; }
    free(texture->texels);
    free(texture);
}

/* ------------------------------------------------------------------ */
/* Devices                                                             */
/* ------------------------------------------------------------------ */

static int fake_device_storage;

static bool fake_available(void) {
    bool available;
    fake_note(FAKE_available, "%s", "");
    pthread_mutex_lock(&fake_lock);
    available = fake_is_available;
    pthread_mutex_unlock(&fake_lock);
    return available;
}

static BtrcGpuDevice* fake_device_open(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    bool available;
    fake_note(FAKE_device_open, "backend=%u requiredFeatures=0x%x preferLowPower=%d preferCompute=%d deviceIndex=%d surface=%d", (unsigned)descriptor->backend, (unsigned)descriptor->requiredFeatures, (int)descriptor->preferLowPower, (int)descriptor->preferCompute, (int)descriptor->deviceIndex, descriptor->compatibleSurface != NULL);
    pthread_mutex_lock(&fake_lock);
    available = fake_is_available;
    pthread_mutex_unlock(&fake_lock);
    if (!available) {
        fake_fail(error, BTRC_GPU_UNAVAILABLE, "the fake GPU is switched off");
        return NULL;
    }
    return (BtrcGpuDevice*)(void*)&fake_device_storage;
}

static void fake_device_close(BtrcGpuDevice* device) {
    (void)device;
    fake_note(FAKE_device_close, "%s", "");
}

static void fake_device_info(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info) {
    (void)device;
    fake_note(FAKE_device_info, "%s", "");
    memset(info, 0, sizeof *info);
    pthread_mutex_lock(&fake_lock);
    info->backend = BTRC_GPU_BACKEND_METAL;
    info->features = fake_features;
    (void)snprintf(info->name, sizeof info->name, "%s", "btrc fake GPU");
    info->maxBufferSize = fake_limits.maxBufferSize;
    info->maxBufferBindingSize = fake_limits.maxBufferBindingSize;
    info->maxUniformBlockSize = 65536u;
    info->totalMemory = fake_limits.totalMemory;
    info->maxTextureDimension2D = fake_limits.maxTextureDimension2D;
    info->maxTextureDimension3D = fake_limits.maxTextureDimension3D;
    info->maxTextureArrayLayers = fake_limits.maxTextureArrayLayers;
    info->maxSampleCount = 8u;
    info->maxWorkgroupTotal = 1024u;
    info->maxWorkgroupsPerDimension = 65535u;
    pthread_mutex_unlock(&fake_lock);
}

static uint64_t fake_monotonic_nanoseconds(void) {
    struct timespec now;
    (void)clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000000000u + (uint64_t)now.tv_nsec;
}

/* Waits, with the lock held, until `fake_pending_released` reaches `number`
 * or the monotonic deadline passes. A timeout of UINT64_MAX never expires.
 * The condition variable is timed on the realtime clock, which is all macOS
 * offers; the monotonic clock decides. */
static bool fake_wait_released(uint64_t number, uint64_t timeoutNanoseconds) {
    uint64_t start = fake_monotonic_nanoseconds();
    while (fake_pending_released < number) {
        if (timeoutNanoseconds == UINT64_MAX) {
            pthread_cond_wait(&fake_released, &fake_lock);
        } else {
            uint64_t elapsed = fake_monotonic_nanoseconds() - start;
            uint64_t remaining;
            struct timespec until;
            if (elapsed >= timeoutNanoseconds) { return false; }
            remaining = timeoutNanoseconds - elapsed;
            if (remaining > 100000000u) { remaining = 100000000u; }
            (void)clock_gettime(CLOCK_REALTIME, &until);
            until.tv_nsec += (long)remaining;
            if (until.tv_nsec >= 1000000000L) {
                until.tv_sec += 1;
                until.tv_nsec -= 1000000000L;
            }
            (void)pthread_cond_timedwait(&fake_released, &fake_lock, &until);
        }
    }
    return true;
}

static bool fake_device_wait_idle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    bool idle;
    (void)device;
    fake_note(FAKE_device_wait_idle, "timeout=%llu", (unsigned long long)timeoutNanoseconds);
    pthread_mutex_lock(&fake_lock);
    idle = fake_wait_released(fake_pending_issued, timeoutNanoseconds);
    pthread_mutex_unlock(&fake_lock);
    return idle ? true : fake_fail(error, BTRC_GPU_TIMEOUT, "fake GPU work is still pending");
}

/* ------------------------------------------------------------------ */
/* Buffers, textures, samplers, pipelines                              */
/* ------------------------------------------------------------------ */

static BtrcGpuBuffer* fake_buffer_create(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error) {
    FakeBuffer* buffer = (FakeBuffer*)calloc(1u, sizeof *buffer);
    (void)device;
    fake_note(FAKE_buffer_create, "size=%llu usage=0x%x storage=%u", (unsigned long long)descriptor->size, (unsigned)descriptor->usage, (unsigned)descriptor->storage);
    if (buffer != NULL) { buffer->bytes = (unsigned char*)calloc((size_t)descriptor->size, 1u); }
    if (buffer == NULL || buffer->bytes == NULL) {
        free(buffer);
        fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory");
        return NULL;
    }
    buffer->references = 1u;
    buffer->size = descriptor->size;
    buffer->usage = descriptor->usage;
    buffer->storage = descriptor->storage;
    return (BtrcGpuBuffer*)(void*)buffer;
}

static BtrcGpuBuffer* fake_buffer_wrap_host(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error) {
    FakeBuffer* buffer = (FakeBuffer*)calloc(1u, sizeof *buffer);
    (void)device;
    fake_note(FAKE_buffer_wrap_host, "size=%llu usage=0x%x storage=%u", (unsigned long long)descriptor->size, (unsigned)descriptor->usage, (unsigned)descriptor->storage);
    if (buffer == NULL) {
        fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory");
        return NULL;
    }
    buffer->references = 1u;
    buffer->size = descriptor->size;
    buffer->usage = descriptor->usage;
    buffer->storage = descriptor->storage;
    buffer->bytes = (unsigned char*)bytes;
    buffer->release = release;
    buffer->context = context;
    buffer->wrapped = true;
    return (BtrcGpuBuffer*)(void*)buffer;
}

static void fake_buffer_destroy(BtrcGpuBuffer* buffer) {
    fake_note(FAKE_buffer_destroy, "%s", "");
    fake_release_buffer((FakeBuffer*)(void*)buffer);
}

static void* fake_buffer_contents(BtrcGpuBuffer* handle) {
    FakeBuffer* buffer = (FakeBuffer*)(void*)handle;
    fake_note(FAKE_buffer_contents, "%s", "");
    return buffer->storage == BTRC_GPU_STORAGE_DEVICE ? NULL : buffer->bytes;
}

static void fake_buffer_did_modify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size) {
    (void)buffer;
    fake_note(FAKE_buffer_did_modify, "offset=%llu size=%llu", (unsigned long long)offset, (unsigned long long)size);
}

static BtrcGpuTexture* fake_texture_create(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error) {
    FakeTexture* texture = fake_new_texture(descriptor);
    (void)device;
    fake_note(FAKE_texture_create, "dimension=%u format=%u size=%ux%ux%u mips=%u samples=%u usage=0x%x", (unsigned)descriptor->dimension, (unsigned)descriptor->format, (unsigned)descriptor->width, (unsigned)descriptor->height, (unsigned)descriptor->depthOrLayers, (unsigned)descriptor->mipLevels, (unsigned)descriptor->sampleCount, (unsigned)descriptor->usage);
    if (texture == NULL) { fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory"); }
    return (BtrcGpuTexture*)(void*)texture;
}

static void fake_texture_destroy(BtrcGpuTexture* texture) {
    fake_note(FAKE_texture_destroy, "%s", "");
    fake_release_texture((FakeTexture*)(void*)texture);
}

static BtrcGpuSampler* fake_sampler_create(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuSamplerDescriptor* sampler = (BtrcGpuSamplerDescriptor*)malloc(sizeof *sampler);
    (void)device;
    fake_note(FAKE_sampler_create, "min=%u mag=%u mip=%u address=%u,%u,%u anisotropy=%u", (unsigned)descriptor->minFilter, (unsigned)descriptor->magFilter, (unsigned)descriptor->mipFilter, (unsigned)descriptor->addressU, (unsigned)descriptor->addressV, (unsigned)descriptor->addressW, (unsigned)descriptor->maxAnisotropy);
    if (sampler == NULL) {
        fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory");
        return NULL;
    }
    *sampler = *descriptor;
    return (BtrcGpuSampler*)(void*)sampler;
}

static void fake_sampler_destroy(BtrcGpuSampler* sampler) {
    fake_note(FAKE_sampler_destroy, "%s", "");
    free(sampler);
}

static BtrcGpuPipeline* fake_new_pipeline(const BtrcGpuShaderDescriptor* first, const BtrcGpuShaderDescriptor* second, BtrcGpuError* error) {
    FakePipeline* pipeline = (FakePipeline*)malloc(sizeof *pipeline);
    if (pipeline == NULL) {
        fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory");
        return NULL;
    }
    pipeline->first = first;
    pipeline->second = second;
    return (BtrcGpuPipeline*)(void*)pipeline;
}

static BtrcGpuPipeline* fake_compute_pipeline_create(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error) {
    (void)device;
    fake_note(FAKE_compute_pipeline_create, "shader=%s", fake_shader(shader));
    return fake_new_pipeline(shader, NULL, error);
}

static bool fake_has_zero_specialization(const BtrcGpuShaderDescriptor* shader) {
    uint32_t index;
    if (shader == NULL || shader->specializationCount == 0u || shader->specializationValues == NULL) { return false; }
    for (index = 0u; index < shader->specializationCount; index++) {
        if (shader->specializationValues[index] != 0u) { return false; }
    }
    return true;
}

static BtrcGpuPipeline* fake_render_pipeline_create(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error) {
    (void)device;
    fake_note(FAKE_render_pipeline_create, "vertex=%s pixel=%s colors=%u depth=%u samples=%u", fake_shader(descriptor->vertex), fake_shader(descriptor->pixel), (unsigned)descriptor->colorTargetCount, (unsigned)descriptor->depthStencilFormat, (unsigned)descriptor->sampleCount);
    if (fake_reject_zero_specialization && (fake_has_zero_specialization(descriptor->vertex) || fake_has_zero_specialization(descriptor->pixel))) {
        fake_fail(error, BTRC_GPU_SHADER_REJECTED, "fake driver rejected zero specialization tuple");
        return NULL;
    }
    return fake_new_pipeline(descriptor->vertex, descriptor->pixel, error);
}

static void fake_pipeline_destroy(BtrcGpuPipeline* pipeline) {
    fake_note(FAKE_pipeline_destroy, "%s", "");
    free(pipeline);
}

/* ------------------------------------------------------------------ */
/* Batches                                                             */
/* ------------------------------------------------------------------ */

static BtrcGpuBatch* fake_batch_begin(BtrcGpuDevice* device, BtrcGpuError* error) {
    FakeBatch* batch = (FakeBatch*)calloc(1u, sizeof *batch);
    (void)device;
    fake_note(FAKE_batch_begin, "%s", "");
    if (batch == NULL) { fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory"); }
    return (BtrcGpuBatch*)(void*)batch;
}

/* Appends a command and takes a reference on everything it names. */
static bool fake_record(FakeBatch* batch, const FakeCommand* command, BtrcGpuError* error) {
    if (batch->count == batch->capacity) {
        uint32_t capacity = batch->capacity == 0u ? 8u : batch->capacity * 2u;
        FakeCommand* grown = (FakeCommand*)realloc(batch->commands, capacity * sizeof *grown);
        if (grown == NULL) { return fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory"); }
        batch->commands = grown;
        batch->capacity = capacity;
    }
    batch->commands[batch->count++] = *command;
    if (command->buffer != NULL) { command->buffer->references++; }
    if (command->destination != NULL) { command->destination->references++; }
    if (command->source.texture != NULL) { command->source.texture->references++; }
    if (command->target.texture != NULL) { command->target.texture->references++; }
    return true;
}

static void fake_free_batch(FakeBatch* batch) {
    for (uint32_t index = 0u; index < batch->count; index++) {
        fake_release_buffer(batch->commands[index].buffer);
        fake_release_buffer(batch->commands[index].destination);
        fake_release_texture(batch->commands[index].source.texture);
        fake_release_texture(batch->commands[index].target.texture);
    }
    free(batch->commands);
    free(batch);
}

static unsigned char fake_unorm(float value) {
    if (!(value > 0.0f)) { return 0u; }
    if (value >= 1.0f) { return 255u; }
    return (unsigned char)(value * 255.0f + 0.5f);
}

/* One texel of a clear color; formats the fake does not encode clear to zero. */
static void fake_encode(uint32_t format, const float color[4], unsigned char* texel) {
    memset(texel, 0, fake_texel_size(format));
    switch (format) {
    case BTRC_GPU_FORMAT_R8_UNORM: texel[0] = fake_unorm(color[0]); break;
    case BTRC_GPU_FORMAT_RG8_UNORM:
        texel[0] = fake_unorm(color[0]);
        texel[1] = fake_unorm(color[1]);
        break;
    case BTRC_GPU_FORMAT_RGBA8_UNORM:
    case BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB:
        for (uint32_t channel = 0u; channel < 4u; channel++) { texel[channel] = fake_unorm(color[channel]); }
        break;
    case BTRC_GPU_FORMAT_BGRA8_UNORM:
    case BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB:
        texel[0] = fake_unorm(color[2]);
        texel[1] = fake_unorm(color[1]);
        texel[2] = fake_unorm(color[0]);
        texel[3] = fake_unorm(color[3]);
        break;
    case BTRC_GPU_FORMAT_R32_FLOAT:
    case BTRC_GPU_FORMAT_DEPTH32_FLOAT: memcpy(texel, color, 4u); break;
    case BTRC_GPU_FORMAT_RG32_FLOAT: memcpy(texel, color, 8u); break;
    case BTRC_GPU_FORMAT_RGBA32_FLOAT: memcpy(texel, color, 16u); break;
    default: break;
    }
}

static void fake_execute(const FakeCommand* command) {
    uint64_t texel;
    switch (command->kind) {
    case FAKE_COMMAND_COPY_BUFFER:
        memmove(command->destination->bytes + command->destinationOffset, command->buffer->bytes + command->sourceOffset, (size_t)command->size);
        break;
    case FAKE_COMMAND_COPY_TEXTURE:
        texel = fake_texel_size(command->source.texture->descriptor.format);
        for (uint32_t layer = 0u; layer < command->source.depth; layer++) {
            for (uint32_t row = 0u; row < command->source.height; row++) {
                memmove(fake_texel(command->target.texture, command->target.mipLevel, command->target.x, command->target.y + row, command->target.z + layer), fake_texel(command->source.texture, command->source.mipLevel, command->source.x, command->source.y + row, command->source.z + layer), (size_t)(command->source.width * texel));
            }
        }
        break;
    case FAKE_COMMAND_BUFFER_TO_TEXTURE:
    case FAKE_COMMAND_TEXTURE_TO_BUFFER: {
        const FakeRegion* region = command->kind == FAKE_COMMAND_BUFFER_TO_TEXTURE ? &command->target : &command->source;
        texel = fake_texel_size(region->texture->descriptor.format);
        for (uint32_t layer = 0u; layer < region->depth; layer++) {
            for (uint32_t row = 0u; row < region->height; row++) {
                unsigned char* inBuffer = command->buffer->bytes + command->layout.offset + ((uint64_t)layer * command->layout.rowsPerImage + row) * command->layout.bytesPerRow;
                unsigned char* inTexture = fake_texel(region->texture, region->mipLevel, region->x, region->y + row, region->z + layer);
                if (command->kind == FAKE_COMMAND_BUFFER_TO_TEXTURE) {
                    memcpy(inTexture, inBuffer, (size_t)(region->width * texel));
                } else {
                    memcpy(inBuffer, inTexture, (size_t)(region->width * texel));
                }
            }
        }
        break;
    }
    case FAKE_COMMAND_CLEAR: {
        unsigned char encoded[16];
        const FakeRegion* region = &command->source;
        texel = fake_texel_size(region->texture->descriptor.format);
        fake_encode(region->texture->descriptor.format, command->clear, encoded);
        for (uint32_t row = 0u; row < region->height; row++) {
            for (uint32_t column = 0u; column < region->width; column++) { memcpy(fake_texel(region->texture, region->mipLevel, column, row, region->z), encoded, (size_t)texel); }
        }
        break;
    }
    }
}

static void fake_batch_discard(BtrcGpuBatch* batch) {
    fake_note(FAKE_batch_discard, "%s", "");
    fake_free_batch((FakeBatch*)(void*)batch);
}

static BtrcGpuFence* fake_batch_submit(BtrcGpuBatch* handle, BtrcGpuError* error) {
    FakeBatch* batch = (FakeBatch*)(void*)handle;
    FakeFence* fence = (FakeFence*)calloc(1u, sizeof *fence);
    fake_note(FAKE_batch_submit, "commands=%u", (unsigned)batch->count);
    if (fence == NULL) {
        fake_free_batch(batch);
        fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory");
        return NULL;
    }
    for (uint32_t index = 0u; index < batch->count; index++) { fake_execute(&batch->commands[index]); }
    fake_free_batch(batch);
    pthread_mutex_lock(&fake_lock);
    fence->mode = fake_fence_mode;
    if (fence->mode == 1u) { fence->number = ++fake_pending_issued; }
    pthread_mutex_unlock(&fake_lock);
    return (BtrcGpuFence*)(void*)fence;
}

/* The backend consumes the pipeline's persistent copy after the caller's
 * previous argument pack and its scalar array have left scope. */
static bool fake_check_specializations(BtrcGpuPipeline* handle, const BtrcGpuArguments* args, BtrcGpuError* error) {
    FakePipeline* pipeline = (FakePipeline*)(void*)handle;
    const BtrcGpuShaderDescriptor* stages[2] = {pipeline->first, pipeline->second};
    for (uint32_t stage = 0; stage < 2; stage++) {
        const BtrcGpuShaderDescriptor* shader = stages[stage];
        if (shader == NULL || shader->specializationCount == 0u) { continue; }
        if (args->specializationCount[stage] != shader->specializationCount || shader->specializationValues == NULL || args->specializationValues[stage] == NULL ||
            memcmp(shader->specializationValues, args->specializationValues[stage], (size_t)shader->specializationCount * sizeof(uint64_t)) != 0) {
            return fake_fail(error, BTRC_GPU_INTERNAL, "pipeline carries different specialization values");
        }
    }
    return true;
}

static bool fake_batch_dispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error) {
    (void)batch;
    if (!fake_check_specializations(pipeline, arguments, error)) { return false; }
    fake_note(FAKE_batch_dispatch, "shader=%s groups=%u,%u,%u resources=%u", fake_shader(arguments->shaders[0]), (unsigned)x, (unsigned)y, (unsigned)z, (unsigned)arguments->resourceCount);
    pthread_mutex_lock(&fake_lock);
    fake_groups[0] = x;
    fake_groups[1] = y;
    fake_groups[2] = z;
    pthread_mutex_unlock(&fake_lock);
    return true;
}

static bool fake_batch_dispatch_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error) {
    (void)batch;
    if (!fake_check_specializations(pipeline, arguments, error)) { return false; }
    (void)indirect;
    fake_note(FAKE_batch_dispatch_indirect, "shader=%s offset=%llu resources=%u", fake_shader(arguments->shaders[0]), (unsigned long long)offset, (unsigned)arguments->resourceCount);
    return true;
}

static bool fake_batch_copy_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error) {
    FakeCommand command;
    fake_note(FAKE_batch_copy_buffer, "sourceOffset=%llu destinationOffset=%llu size=%llu", (unsigned long long)sourceOffset, (unsigned long long)destinationOffset, (unsigned long long)size);
    memset(&command, 0, sizeof command);
    command.kind = FAKE_COMMAND_COPY_BUFFER;
    command.buffer = (FakeBuffer*)(void*)source;
    command.destination = (FakeBuffer*)(void*)destination;
    command.sourceOffset = sourceOffset;
    command.destinationOffset = destinationOffset;
    command.size = size;
    return fake_record((FakeBatch*)(void*)batch, &command, error);
}

static FakeRegion fake_region(const BtrcGpuTextureRegion* region) {
    FakeRegion copy;
    copy.texture = (FakeTexture*)(void*)region->texture;
    copy.mipLevel = region->mipLevel;
    copy.x = region->x;
    copy.y = region->y;
    copy.z = region->z;
    copy.width = region->width;
    copy.height = region->height;
    copy.depth = region->depth;
    return copy;
}

static bool fake_batch_copy_texture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    FakeCommand command;
    fake_note(FAKE_batch_copy_texture, "source=%u,%u,%u destination=%u,%u,%u size=%ux%ux%u", (unsigned)source->x, (unsigned)source->y, (unsigned)source->z, (unsigned)destination->x, (unsigned)destination->y, (unsigned)destination->z, (unsigned)source->width, (unsigned)source->height, (unsigned)source->depth);
    memset(&command, 0, sizeof command);
    command.kind = FAKE_COMMAND_COPY_TEXTURE;
    command.source = fake_region(source);
    command.target = fake_region(destination);
    return fake_record((FakeBatch*)(void*)batch, &command, error);
}

static bool fake_batch_copy_buffer_to_texture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    FakeCommand command;
    fake_note(FAKE_batch_copy_buffer_to_texture, "offset=%llu bytesPerRow=%u rowsPerImage=%u destination=%u,%u,%u size=%ux%ux%u", (unsigned long long)layout->offset, (unsigned)layout->bytesPerRow, (unsigned)layout->rowsPerImage, (unsigned)destination->x, (unsigned)destination->y, (unsigned)destination->z, (unsigned)destination->width, (unsigned)destination->height, (unsigned)destination->depth);
    memset(&command, 0, sizeof command);
    command.kind = FAKE_COMMAND_BUFFER_TO_TEXTURE;
    command.buffer = (FakeBuffer*)(void*)source;
    command.layout = *layout;
    command.target = fake_region(destination);
    return fake_record((FakeBatch*)(void*)batch, &command, error);
}

static bool fake_batch_copy_texture_to_buffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error) {
    FakeCommand command;
    fake_note(FAKE_batch_copy_texture_to_buffer, "source=%u,%u,%u size=%ux%ux%u offset=%llu bytesPerRow=%u rowsPerImage=%u", (unsigned)source->x, (unsigned)source->y, (unsigned)source->z, (unsigned)source->width, (unsigned)source->height, (unsigned)source->depth, (unsigned long long)layout->offset, (unsigned)layout->bytesPerRow, (unsigned)layout->rowsPerImage);
    memset(&command, 0, sizeof command);
    command.kind = FAKE_COMMAND_TEXTURE_TO_BUFFER;
    command.buffer = (FakeBuffer*)(void*)destination;
    command.layout = *layout;
    command.source = fake_region(source);
    return fake_record((FakeBatch*)(void*)batch, &command, error);
}

static bool fake_batch_generate_mipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error) {
    (void)batch;
    (void)error;
    fake_note(FAKE_batch_generate_mipmaps, "mips=%u", (unsigned)((FakeTexture*)(void*)texture)->descriptor.mipLevels);
    return true;
}

static bool fake_batch_render_begin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error) {
    fake_note(FAKE_batch_render_begin, "colors=%u depth=%d", (unsigned)descriptor->colorCount, descriptor->depthStencil.texture != NULL);
    for (uint32_t index = 0u; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        FakeCommand command;
        if (color->load != BTRC_GPU_LOAD_CLEAR) { continue; }
        memset(&command, 0, sizeof command);
        command.kind = FAKE_COMMAND_CLEAR;
        command.source.texture = (FakeTexture*)(void*)color->texture;
        command.source.mipLevel = color->mipLevel;
        command.source.z = color->layer;
        command.source.width = fake_mip(command.source.texture->descriptor.width, color->mipLevel);
        command.source.height = fake_mip(command.source.texture->descriptor.height, color->mipLevel);
        command.source.depth = 1u;
        memcpy(command.clear, color->clear, sizeof command.clear);
        if (!fake_record((FakeBatch*)(void*)batch, &command, error)) { return false; }
    }
    return true;
}

static void fake_batch_render_end(BtrcGpuBatch* batch) {
    (void)batch;
    fake_note(FAKE_batch_render_end, "%s", "");
}

static void fake_batch_set_viewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth) {
    (void)batch;
    fake_note(FAKE_batch_set_viewport, "x=%g y=%g width=%g height=%g depth=%g,%g", (double)x, (double)y, (double)width, (double)height, (double)minDepth, (double)maxDepth);
}

static void fake_batch_set_scissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    (void)batch;
    fake_note(FAKE_batch_set_scissor, "x=%u y=%u width=%u height=%u", (unsigned)x, (unsigned)y, (unsigned)width, (unsigned)height);
}

static void fake_batch_set_stencil_reference(BtrcGpuBatch* batch, uint32_t reference) {
    (void)batch;
    fake_note(FAKE_batch_set_stencil_reference, "reference=%u", (unsigned)reference);
}

static void fake_batch_set_vertex_buffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset) {
    (void)batch;
    (void)buffer;
    fake_note(FAKE_batch_set_vertex_buffer, "index=%u offset=%llu", (unsigned)index, (unsigned long long)offset);
}

static void fake_batch_set_index_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset) {
    (void)batch;
    (void)buffer;
    fake_note(FAKE_batch_set_index_buffer, "format=%u offset=%llu", (unsigned)format, (unsigned long long)offset);
}

static bool fake_batch_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error) {
    (void)batch;
    if (!fake_check_specializations(pipeline, arguments, error)) { return false; }
    fake_note(FAKE_batch_draw, "vertex=%s pixel=%s vertices=%u instances=%u first=%u,%u resources=%u", fake_shader(arguments->shaders[0]), fake_shader(arguments->shaders[1]), (unsigned)vertexCount, (unsigned)instanceCount, (unsigned)firstVertex, (unsigned)firstInstance, (unsigned)arguments->resourceCount);
    return true;
}

static bool fake_batch_draw_indexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error) {
    (void)batch;
    if (!fake_check_specializations(pipeline, arguments, error)) { return false; }
    fake_note(FAKE_batch_draw_indexed, "vertex=%s pixel=%s indices=%u instances=%u first=%u base=%d firstInstance=%u resources=%u", fake_shader(arguments->shaders[0]), fake_shader(arguments->shaders[1]), (unsigned)indexCount, (unsigned)instanceCount, (unsigned)firstIndex, (int)baseVertex, (unsigned)firstInstance, (unsigned)arguments->resourceCount);
    return true;
}

static bool fake_batch_draw_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error) {
    (void)batch;
    if (!fake_check_specializations(pipeline, arguments, error)) { return false; }
    (void)indirect;
    fake_note(FAKE_batch_draw_indirect, "vertex=%s pixel=%s offset=%llu draws=%u stride=%u indexed=%d", fake_shader(arguments->shaders[0]), fake_shader(arguments->shaders[1]), (unsigned long long)offset, (unsigned)drawCount, (unsigned)stride, (int)indexed);
    return true;
}

static bool fake_batch_present(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error) {
    (void)batch;
    (void)surface;
    (void)error;
    fake_note(FAKE_batch_present, "%s", "");
    return true;
}

static bool fake_blas_gemm(BtrcGpuBatch* batch, const BtrcGpuBlasGemm* gemm, BtrcGpuError* error) {
    (void)batch;
    (void)error;
    fake_note(FAKE_blas_gemm, "type=%u batches=%u a=%ux%u b=%ux%u c=%ux%u", (unsigned)gemm->type, (unsigned)gemm->batchCount, (unsigned)gemm->a.rows, (unsigned)gemm->a.columns, (unsigned)gemm->b.rows, (unsigned)gemm->b.columns, (unsigned)gemm->c.rows, (unsigned)gemm->c.columns);
    return true;
}

/* ------------------------------------------------------------------ */
/* Fences                                                              */
/* ------------------------------------------------------------------ */

/* With the lock held. */
static BtrcGpuFenceState fake_fence_state_locked(const FakeFence* fence) {
    if (fence->mode == 2u) { return BTRC_GPU_FENCE_FAILED; }
    if (fence->mode == 1u && fake_pending_released < fence->number) { return BTRC_GPU_FENCE_PENDING; }
    return BTRC_GPU_FENCE_SIGNALED;
}

static BtrcGpuFenceState fake_fence_state(BtrcGpuFence* fence) {
    BtrcGpuFenceState state;
    fake_note(FAKE_fence_state, "%s", "");
    pthread_mutex_lock(&fake_lock);
    state = fake_fence_state_locked((FakeFence*)(void*)fence);
    pthread_mutex_unlock(&fake_lock);
    return state;
}

static BtrcGpuFenceState fake_fence_wait(BtrcGpuFence* handle, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    FakeFence* fence = (FakeFence*)(void*)handle;
    BtrcGpuFenceState state;
    fake_note(FAKE_fence_wait, "timeout=%llu", (unsigned long long)timeoutNanoseconds);
    pthread_mutex_lock(&fake_lock);
    if (fence->mode == 1u) { (void)fake_wait_released(fence->number, timeoutNanoseconds); }
    state = fake_fence_state_locked(fence);
    pthread_mutex_unlock(&fake_lock);
    if (state == BTRC_GPU_FENCE_FAILED) { fake_fail(error, BTRC_GPU_INTERNAL, "fake fence failure"); }
    return state;
}

static void fake_fence_destroy(BtrcGpuFence* fence) {
    fake_note(FAKE_fence_destroy, "%s", "");
    free(fence);
}

/* ------------------------------------------------------------------ */
/* Surfaces                                                            */
/* ------------------------------------------------------------------ */

static BtrcGpuSurface* fake_surface_create(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error) {
    FakeSurface* surface = (FakeSurface*)calloc(1u, sizeof *surface);
    (void)device;
    fake_note(FAKE_surface_create, "kind=%u", (unsigned)source->kind);
    if (surface == NULL) { fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory"); }
    return (BtrcGpuSurface*)(void*)surface;
}

static bool fake_surface_configure(BtrcGpuSurface* handle, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error) {
    FakeSurface* surface = (FakeSurface*)(void*)handle;
    uint32_t spaces;
    fake_note(FAKE_surface_configure, "size=%ux%u format=%u presentMode=%u extendedRange=%d readable=%d colorSpace=%u", (unsigned)configuration->width, (unsigned)configuration->height, (unsigned)configuration->format, (unsigned)configuration->presentMode, (int)configuration->extendedRange, (int)configuration->readable, (unsigned)configuration->colorSpace);
    pthread_mutex_lock(&fake_lock);
    spaces = fake_color_spaces;
    pthread_mutex_unlock(&fake_lock);
    if (configuration->colorSpace > BTRC_GPU_COLOR_SPACE_SRGB && (spaces & (1u << configuration->colorSpace)) == 0u) {
        return fake_fail(error, BTRC_GPU_UNSUPPORTED, "the fake display does not present the color space");
    }
    surface->configuration = *configuration;
    return true;
}

static bool fake_surface_capabilities(BtrcGpuSurface* surface, BtrcGpuSurfaceCapabilities* capabilities, BtrcGpuError* error) {
    (void)surface;
    (void)error;
    fake_note(FAKE_surface_capabilities, "%s", "");
    pthread_mutex_lock(&fake_lock);
    capabilities->colorSpaces = fake_color_spaces;
    pthread_mutex_unlock(&fake_lock);
    return true;
}

/* The format of a frame whose configuration names none. */
static uint32_t fake_surface_format(const BtrcGpuSurfaceConfiguration* configuration) {
    if (configuration->format != BTRC_GPU_FORMAT_UNDEFINED) { return configuration->format; }
    if (configuration->extendedRange || configuration->colorSpace == BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16) { return BTRC_GPU_FORMAT_RGBA16_FLOAT; }
    return configuration->colorSpace == BTRC_GPU_COLOR_SPACE_REC2020 ? (uint32_t)BTRC_GPU_FORMAT_RGB10A2_UNORM : (uint32_t)BTRC_GPU_FORMAT_BGRA8_UNORM;
}

/* The frame is a fresh texture of the configured size; an undefined format
 * becomes BGRA8_UNORM, RGB10A2_UNORM for BT.2020, or RGBA16_FLOAT when
 * extended range or the extended linear space was asked for. */
static bool fake_surface_acquire(BtrcGpuSurface* handle, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error) {
    FakeSurface* surface = (FakeSurface*)(void*)handle;
    BtrcGpuTextureDescriptor descriptor;
    fake_note(FAKE_surface_acquire, "%s", "");
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.dimension = BTRC_GPU_TEXTURE_2D;
    descriptor.format = fake_surface_format(&surface->configuration);
    descriptor.width = surface->configuration.width;
    descriptor.height = surface->configuration.height;
    descriptor.depthOrLayers = 1u;
    descriptor.mipLevels = 1u;
    descriptor.sampleCount = 1u;
    descriptor.usage = BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE;
    fake_release_texture(surface->frame);
    surface->frame = fake_new_texture(&descriptor);
    if (surface->frame == NULL) { return fake_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the fake GPU is out of host memory"); }
    frame->texture = (BtrcGpuTexture*)(void*)surface->frame;
    frame->width = descriptor.width;
    frame->height = descriptor.height;
    frame->format = descriptor.format;
    frame->colorSpace = surface->configuration.colorSpace;
    frame->extendedRange = descriptor.format == BTRC_GPU_FORMAT_RGBA16_FLOAT && (surface->configuration.extendedRange || frame->colorSpace == BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16);
    return true;
}

static void fake_surface_discard(BtrcGpuSurface* surface) {
    (void)surface;
    fake_note(FAKE_surface_discard, "%s", "");
}

static void fake_surface_destroy(BtrcGpuSurface* handle) {
    FakeSurface* surface = (FakeSurface*)(void*)handle;
    fake_note(FAKE_surface_destroy, "%s", "");
    fake_release_texture(surface->frame);
    free(surface);
}

/* ------------------------------------------------------------------ */
/* The table and its controls                                          */
/* ------------------------------------------------------------------ */

static const BtrcGpuDriver fake_driver = {
    BTRC_GPU_DRIVER_ABI,
    BTRC_GPU_BACKEND_METAL,
    "fake",
    fake_available,
    fake_device_open,
    fake_device_close,
    fake_device_info,
    fake_device_wait_idle,
    fake_buffer_create,
    fake_buffer_wrap_host,
    fake_buffer_destroy,
    fake_buffer_contents,
    fake_buffer_did_modify,
    fake_texture_create,
    fake_texture_destroy,
    fake_sampler_create,
    fake_sampler_destroy,
    fake_compute_pipeline_create,
    fake_render_pipeline_create,
    fake_pipeline_destroy,
    fake_batch_begin,
    fake_batch_discard,
    fake_batch_submit,
    fake_batch_dispatch,
    fake_batch_dispatch_indirect,
    fake_batch_copy_buffer,
    fake_batch_copy_texture,
    fake_batch_copy_buffer_to_texture,
    fake_batch_copy_texture_to_buffer,
    fake_batch_generate_mipmaps,
    fake_batch_render_begin,
    fake_batch_render_end,
    fake_batch_set_viewport,
    fake_batch_set_scissor,
    fake_batch_set_stencil_reference,
    fake_batch_set_vertex_buffer,
    fake_batch_set_index_buffer,
    fake_batch_draw,
    fake_batch_draw_indexed,
    fake_batch_draw_indirect,
    fake_batch_present,
    fake_fence_state,
    fake_fence_wait,
    fake_fence_destroy,
    fake_surface_create,
    fake_surface_configure,
    fake_surface_acquire,
    fake_surface_discard,
    fake_surface_destroy,
    fake_blas_gemm,
    NULL,
    fake_surface_capabilities,
    NULL,
};

static const BtrcGpuDriver* const fake_backends[] = {&fake_driver};

const BtrcGpuDriver* btrc_gpu_fake_driver(void) { return &fake_driver; }

void btrc_gpu_fake_reset(void) {
    pthread_mutex_lock(&fake_lock);
    fake_is_available = true;
    fake_reject_zero_specialization = false;
    fake_fence_mode = 0u;
    fake_features = FAKE_DEFAULT_FEATURES;
    fake_color_spaces = FAKE_DEFAULT_COLOR_SPACES;
    fake_limits = fake_default_limits;
    fake_pending_released = fake_pending_issued;
    memset(fake_counts, 0, sizeof fake_counts);
    memset(fake_groups, 0, sizeof fake_groups);
    fake_log_length = 0u;
    fake_log_text[0] = '\0';
    pthread_cond_broadcast(&fake_released);
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_install(void) {
    btrc_gpu_fake_reset();
    btrc_gpu_override_backends(fake_backends, 1u);
}

void btrc_gpu_fake_set_reject_zero_specialization(bool reject) {
    pthread_mutex_lock(&fake_lock);
    fake_reject_zero_specialization = reject;
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_set_available(bool available) {
    pthread_mutex_lock(&fake_lock);
    fake_is_available = available;
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_set_fence_mode(uint32_t mode) {
    pthread_mutex_lock(&fake_lock);
    fake_fence_mode = mode <= 2u ? mode : 0u;
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_release_fences(void) {
    pthread_mutex_lock(&fake_lock);
    fake_pending_released = fake_pending_issued;
    pthread_cond_broadcast(&fake_released);
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_set_features(uint32_t features) {
    pthread_mutex_lock(&fake_lock);
    fake_features = features;
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_set_color_spaces(uint32_t colorSpaces) {
    pthread_mutex_lock(&fake_lock);
    fake_color_spaces = colorSpaces;
    pthread_mutex_unlock(&fake_lock);
}

void btrc_gpu_fake_set_limits(uint32_t maxTextureDimension2D, uint32_t maxTextureDimension3D, uint32_t maxTextureArrayLayers, uint64_t maxBufferSize, uint64_t maxBufferBindingSize, uint64_t totalMemory) {
    pthread_mutex_lock(&fake_lock);
    fake_limits.maxTextureDimension2D = maxTextureDimension2D;
    fake_limits.maxTextureDimension3D = maxTextureDimension3D;
    fake_limits.maxTextureArrayLayers = maxTextureArrayLayers;
    fake_limits.maxBufferSize = maxBufferSize;
    fake_limits.maxBufferBindingSize = maxBufferBindingSize;
    fake_limits.totalMemory = totalMemory;
    pthread_mutex_unlock(&fake_lock);
}

uint32_t btrc_gpu_fake_call_count(const char* member) {
    uint32_t count = 0u;
    pthread_mutex_lock(&fake_lock);
    for (uint32_t index = 0u; index < FAKE_MEMBER_COUNT; index++) {
        if (member == NULL || strcmp(member, fake_member_names[index]) == 0) { count += fake_counts[index]; }
    }
    pthread_mutex_unlock(&fake_lock);
    return count;
}

const char* btrc_gpu_fake_log(void) { return fake_log_text; }

uint32_t btrc_gpu_fake_last_groups(uint32_t axis) {
    uint32_t groups;
    pthread_mutex_lock(&fake_lock);
    groups = axis < 3u ? fake_groups[axis] : 0u;
    pthread_mutex_unlock(&fake_lock);
    return groups;
}
