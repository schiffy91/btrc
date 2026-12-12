/* Drives the Direct3D 12 backend's BtrcGpuDriver table on a real adapter.
 *
 * Built on Windows with src/stdlib/GPU/D3D12/D3D12Driver.c alone (no driver
 * front, no shader payloads) and run one case per process:
 *
 *   probe <case>      or      probe all
 *
 * A case prints "PASS <case>" and exits 0, prints "FAIL <case>: <why>" and
 * exits 1, or exits 3 after printing "UNAVAILABLE <why>" when no Direct3D 12
 * device opens. Lines starting with "INFO " carry values a test may check:
 * the adapter's name and whether it is WARP. BTRC_GPU_D3D12_WARP=1 makes the
 * backend take WARP even where hardware is present.
 *
 * The cases need no compiled shaders: buffers of every storage mode,
 * copies between buffers and textures whose rows are and are not 256-byte
 * aligned, texture-to-texture copies, cleared and resolved render passes,
 * the backend's own mipmap shaders, fences and idle waits, deferred
 * destruction, and a swapchain on a window the probe creates and never
 * shows. Like tests/native/gpu/vulkan/DriverProbe.c it stands in for the
 * front and passes only arguments the front would have validated.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "btrc_gpu_driver.h"

#define WAIT_NANOSECONDS 30000000000ull

static const BtrcGpuDriver* dx;
static BtrcGpuDevice* device;
static BtrcGpuDeviceInfo info;
static const char* current = "";

/* ------------------------------------------------------------------ */
/* Reporting                                                           */
/* ------------------------------------------------------------------ */

static void fail(const char* format, ...) {
    va_list arguments;
    va_start(arguments, format);
    printf("FAIL %s: ", current);
    vprintf(format, arguments);
    printf("\n");
    va_end(arguments);
    fflush(stdout);
    exit(1);
}

static void check(bool condition, const char* what) {
    if (!condition) { fail("%s", what); }
}

static void succeeded(bool done, const BtrcGpuError* error, const char* what) {
    if (!done) { fail("%s: status %d: %s", what, (int)error->status, error->message); }
}

static uint64_t now_nanoseconds(void) {
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&counter);
    return (uint64_t)((double)counter.QuadPart * 1e9 / (double)frequency.QuadPart);
}

/* ------------------------------------------------------------------ */
/* Objects                                                             */
/* ------------------------------------------------------------------ */

static void open_device(void) {
    dx = btrc_gpu_d3d12_driver();
    check(dx->abi == BTRC_GPU_DRIVER_ABI && dx->backend == BTRC_GPU_BACKEND_D3D12, "the driver table's ABI words");
    check(strcmp(dx->name, "d3d12") == 0, "the driver table's name");
    if (!dx->available()) {
        printf("UNAVAILABLE no Direct3D 12 adapter or WARP\n");
        exit(3);
    }
    BtrcGpuDeviceDescriptor descriptor = {.backend = BTRC_GPU_BACKEND_D3D12, .deviceIndex = -1};
    BtrcGpuError error = {0};
    device = dx->device_open(&descriptor, &error);
    if (device == NULL) {
        printf("UNAVAILABLE %s\n", error.message);
        exit(3);
    }
    dx->device_info(device, &info);
}

static BtrcGpuBuffer* make_buffer(uint64_t size, uint32_t usage, uint32_t storage) {
    BtrcGpuBufferDescriptor descriptor = {.size = size, .usage = usage, .storage = storage, .label = "probe"};
    BtrcGpuError error = {0};
    BtrcGpuBuffer* buffer = dx->buffer_create(device, &descriptor, &error);
    succeeded(buffer != NULL, &error, "buffer_create");
    if (storage == BTRC_GPU_STORAGE_DEVICE) {
        check(dx->buffer_contents(buffer) == NULL, "a DEVICE buffer has no contents");
    } else {
        check(dx->buffer_contents(buffer) != NULL, "a host-visible buffer has contents");
    }
    return buffer;
}

static const uint32_t ALL_BUFFER = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION;
static const uint32_t ALL_TEXTURE = BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION;

static BtrcGpuTexture* make_texture(uint32_t dimension, uint32_t format, uint32_t width, uint32_t height, uint32_t layers, uint32_t mips, uint32_t samples, uint32_t usage) {
    BtrcGpuTextureDescriptor descriptor = {
        .dimension = dimension,
        .format = format,
        .width = width,
        .height = height,
        .depthOrLayers = layers,
        .mipLevels = mips,
        .sampleCount = samples,
        .usage = usage,
        .label = "probe",
    };
    BtrcGpuError error = {0};
    BtrcGpuTexture* texture = dx->texture_create(device, &descriptor, &error);
    succeeded(texture != NULL, &error, "texture_create");
    return texture;
}

static BtrcGpuBatch* begin(void) {
    BtrcGpuError error = {0};
    BtrcGpuBatch* batch = dx->batch_begin(device, &error);
    succeeded(batch != NULL, &error, "batch_begin");
    return batch;
}

static void submit_and_wait(BtrcGpuBatch* batch) {
    BtrcGpuError error = {0};
    BtrcGpuFence* fence = dx->batch_submit(batch, &error);
    succeeded(fence != NULL, &error, "batch_submit");
    BtrcGpuFenceState state = dx->fence_wait(fence, WAIT_NANOSECONDS, &error);
    if (state != BTRC_GPU_FENCE_SIGNALED) { fail("fence_wait reached state %d: %s", (int)state, error.message); }
    check(dx->fence_state(fence) == BTRC_GPU_FENCE_SIGNALED, "a waited fence reports SIGNALED");
    dx->fence_destroy(fence);
}

static uint8_t pattern(uint32_t index, uint32_t seed) { return (uint8_t)((index * 131u + seed * 17u + (index >> 8)) & 0xFFu); }

static void fill(uint8_t* bytes, size_t size, uint32_t seed) {
    for (size_t index = 0; index < size; index++) { bytes[index] = pattern((uint32_t)index, seed); }
}

/* Uploads `size` bytes of `bytes` into a texture region through an UPLOAD
 * buffer laid out with `bytesPerRow` and `rowsPerImage` after `offset`. */
static void upload_region(const BtrcGpuTextureRegion* region, const uint8_t* bytes, uint32_t texel, uint64_t offset, uint32_t bytesPerRow, uint32_t rowsPerImage) {
    uint32_t images = region->depth;
    uint64_t size = offset + (uint64_t)bytesPerRow * rowsPerImage * images;
    BtrcGpuBuffer* staging = make_buffer(size, BTRC_GPU_BUFFER_COPY_SOURCE, BTRC_GPU_STORAGE_UPLOAD);
    uint8_t* mapped = dx->buffer_contents(staging);
    memset(mapped, 0xEE, (size_t)size);
    uint32_t rowBytes = region->width * texel;
    for (uint32_t image = 0; image < images; image++) {
        for (uint32_t row = 0; row < region->height; row++) {
            memcpy(mapped + offset + (uint64_t)image * bytesPerRow * rowsPerImage + (uint64_t)row * bytesPerRow, bytes + ((size_t)image * region->height + row) * rowBytes, rowBytes);
        }
    }
    dx->buffer_did_modify(staging, 0, size);
    BtrcGpuBatch* batch = begin();
    BtrcGpuError error = {0};
    BtrcGpuTexelLayout layout = {offset, bytesPerRow, rowsPerImage};
    succeeded(dx->batch_copy_buffer_to_texture(batch, staging, &layout, region, &error), &error, "batch_copy_buffer_to_texture");
    submit_and_wait(batch);
    dx->buffer_destroy(staging);
}

/* Reads a texture region back into tightly packed `bytes`, through a
 * READBACK buffer laid out with `bytesPerRow` after `offset`. */
static void download_region(const BtrcGpuTextureRegion* region, uint8_t* bytes, uint32_t texel, uint64_t offset, uint32_t bytesPerRow) {
    uint32_t images = region->depth;
    uint64_t size = offset + (uint64_t)bytesPerRow * region->height * images;
    BtrcGpuBuffer* staging = make_buffer(size, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch = begin();
    BtrcGpuError error = {0};
    BtrcGpuTexelLayout layout = {offset, bytesPerRow, region->height};
    succeeded(dx->batch_copy_texture_to_buffer(batch, region, staging, &layout, &error), &error, "batch_copy_texture_to_buffer");
    submit_and_wait(batch);
    const uint8_t* mapped = dx->buffer_contents(staging);
    uint32_t rowBytes = region->width * texel;
    for (uint32_t image = 0; image < images; image++) {
        for (uint32_t row = 0; row < region->height; row++) {
            memcpy(bytes + ((size_t)image * region->height + row) * rowBytes, mapped + offset + ((uint64_t)image * region->height + row) * bytesPerRow, rowBytes);
        }
    }
    dx->buffer_destroy(staging);
}

static BtrcGpuTextureRegion whole(BtrcGpuTexture* texture, uint32_t mip, uint32_t width, uint32_t height, uint32_t depth) {
    return (BtrcGpuTextureRegion){.texture = texture, .mipLevel = mip, .width = width, .height = height, .depth = depth};
}

/* ------------------------------------------------------------------ */
/* Cases                                                               */
/* ------------------------------------------------------------------ */

static void case_available(void) {
    printf("INFO adapter %s\n", info.name);
    bool warp = strstr(info.name, "Microsoft Basic Render Driver") != NULL;
    printf("INFO warp %s\n", warp ? "yes" : "no");
    check(info.backend == BTRC_GPU_BACKEND_D3D12, "device_info names Direct3D 12");
    check(info.name[0] != '\0', "the adapter has a name");
    const char* forced = getenv("BTRC_GPU_D3D12_WARP");
    if (forced != NULL && strcmp(forced, "1") == 0) { check(warp, "BTRC_GPU_D3D12_WARP=1 opens WARP"); }
}

static void case_limits(void) {
    printf("INFO features 0x%x\n", (unsigned)info.features);
    printf("INFO maxBufferSize %llu\n", (unsigned long long)info.maxBufferSize);
    printf("INFO maxBufferBindingSize %llu\n", (unsigned long long)info.maxBufferBindingSize);
    printf("INFO totalMemory %llu\n", (unsigned long long)info.totalMemory);
    printf("INFO maxTextureDimension2D %u\n", (unsigned)info.maxTextureDimension2D);
    printf("INFO maxSampleCount %u\n", (unsigned)info.maxSampleCount);
    check((info.features & BTRC_GPU_FEATURE_RENDER) != 0, "RENDER is reported");
    check((info.features & BTRC_GPU_FEATURE_INDIRECT) != 0, "INDIRECT is reported");
    uint32_t absent = BTRC_GPU_FEATURE_FLOAT16 | BTRC_GPU_FEATURE_BFLOAT16 | BTRC_GPU_FEATURE_INT64 | BTRC_GPU_FEATURE_STORAGE_8BIT | BTRC_GPU_FEATURE_STORAGE_16BIT | BTRC_GPU_FEATURE_HOST_NO_COPY | BTRC_GPU_FEATURE_BLAS;
    check((info.features & absent) == 0, "shader model 5.0 features only");
    check(info.maxTextureDimension2D >= 16384 && info.maxTextureArrayLayers >= 2048, "feature level 11.0 texture limits");
    check(info.maxWorkgroupTotal == 1024 && info.maxWorkgroupsPerDimension == 65535, "compute limits");
    check(info.maxSampleCount >= 4, "4x MSAA on the common formats");
    BtrcGpuDeviceDescriptor wanting = {.backend = BTRC_GPU_BACKEND_D3D12, .requiredFeatures = BTRC_GPU_FEATURE_FLOAT16, .deviceIndex = -1};
    BtrcGpuError error = {0};
    check(dx->device_open(&wanting, &error) == NULL && error.status == BTRC_GPU_UNSUPPORTED, "a required feature the device lacks fails the open");
}

/* UPLOAD -> DEVICE -> SHARED -> DEVICE -> READBACK, then SHARED read by the
 * host directly, and a copy inside one buffer. */
static void case_buffers(void) {
    const uint64_t size = 65536 + 12;
    uint8_t* expected = malloc((size_t)size);
    fill(expected, (size_t)size, 3);
    BtrcGpuBuffer* upload = make_buffer(size, BTRC_GPU_BUFFER_COPY_SOURCE, BTRC_GPU_STORAGE_UPLOAD);
    BtrcGpuBuffer* first = make_buffer(size, ALL_BUFFER, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* shared = make_buffer(size, ALL_BUFFER, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* second = make_buffer(size, ALL_BUFFER, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* readback = make_buffer(size, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK);
    memcpy(dx->buffer_contents(upload), expected, (size_t)size);
    dx->buffer_did_modify(upload, 0, size);
    BtrcGpuBatch* batch = begin();
    BtrcGpuError error = {0};
    succeeded(dx->batch_copy_buffer(batch, upload, 0, first, 0, size, &error), &error, "upload to device");
    succeeded(dx->batch_copy_buffer(batch, first, 0, shared, 0, size, &error), &error, "device to shared");
    succeeded(dx->batch_copy_buffer(batch, shared, 0, second, 0, size, &error), &error, "shared to device");
    succeeded(dx->batch_copy_buffer(batch, second, 0, readback, 0, size, &error), &error, "device to readback");
    submit_and_wait(batch);
    check(memcmp(dx->buffer_contents(readback), expected, (size_t)size) == 0, "bytes survive four copies");
    check(memcmp(dx->buffer_contents(shared), expected, (size_t)size) == 0, "the host reads a SHARED buffer the device wrote");

    /* Host writes to SHARED are seen by the next batch. */
    uint8_t* hostShared = dx->buffer_contents(shared);
    for (uint64_t index = 0; index < size; index++) { hostShared[index] = (uint8_t)~expected[index]; }
    dx->buffer_did_modify(shared, 0, size);
    batch = begin();
    succeeded(dx->batch_copy_buffer(batch, shared, 0, readback, 0, size, &error), &error, "shared to readback");
    /* Inside one resource: the first 4 KiB onto the next 4 KiB. */
    succeeded(dx->batch_copy_buffer(batch, second, 0, second, 4096, 4096, &error), &error, "a copy inside one buffer");
    succeeded(dx->batch_copy_buffer(batch, second, 4096, first, 0, 4096, &error), &error, "device to device");
    submit_and_wait(batch);
    const uint8_t* read = dx->buffer_contents(readback);
    for (uint64_t index = 0; index < size; index++) {
        if (read[index] != (uint8_t)~expected[index]) { fail("SHARED byte %llu reads %u after a host write", (unsigned long long)index, (unsigned)read[index]); }
    }
    batch = begin();
    succeeded(dx->batch_copy_buffer(batch, first, 0, readback, 0, 4096, &error), &error, "device to readback");
    submit_and_wait(batch);
    check(memcmp(dx->buffer_contents(readback), expected, 4096) == 0, "a copy inside one buffer moves its bytes");

    BtrcGpuBufferDescriptor host = {.size = 4096, .usage = ALL_BUFFER, .storage = BTRC_GPU_STORAGE_SHARED};
    void* bytes = malloc(4096);
    check(dx->buffer_wrap_host(device, &host, bytes, NULL, NULL, &error) == NULL && error.status == BTRC_GPU_UNSUPPORTED, "wrap_host is refused without HOST_NO_COPY");
    free(bytes);
    dx->buffer_destroy(upload);
    dx->buffer_destroy(first);
    dx->buffer_destroy(shared);
    dx->buffer_destroy(second);
    dx->buffer_destroy(readback);
    free(expected);
}

/* Texel copies whose rows are not 256-byte aligned (the backend re-pitches
 * them) and ones that are (copied directly), for 2D, array layers and 3D. */
static void case_textures(void) {
    struct {
        uint32_t dimension;
        uint32_t format;
        uint32_t texel;
        uint32_t width;
        uint32_t height;
        uint32_t depth;
        uint64_t offset;
        uint32_t pitch; /* 0: tightly packed */
    } shapes[] = {
        {BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4, 13, 7, 1, 0, 0},
        {BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4, 64, 9, 1, 512, 256},
        {BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_R8_UNORM, 1, 33, 5, 1, 4, 40},
        {BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA32_FLOAT, 16, 5, 3, 1, 0, 0},
        {BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_FORMAT_RG16_FLOAT, 4, 11, 6, 3, 0, 0},
        {BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_FORMAT_RGBA8_UNORM, 4, 64, 2, 2, 0, 256},
        {BTRC_GPU_TEXTURE_3D, BTRC_GPU_FORMAT_R32_UINT, 4, 7, 5, 4, 0, 0},
        {BTRC_GPU_TEXTURE_3D, BTRC_GPU_FORMAT_R32_FLOAT, 4, 64, 3, 2, 512, 256},
    };
    for (uint32_t index = 0; index < sizeof shapes / sizeof shapes[0]; index++) {
        uint32_t width = shapes[index].width;
        uint32_t height = shapes[index].height;
        uint32_t depth = shapes[index].depth;
        uint32_t texel = shapes[index].texel;
        uint32_t pitch = shapes[index].pitch != 0 ? shapes[index].pitch : width * texel;
        size_t size = (size_t)width * height * depth * texel;
        uint8_t* expected = malloc(size);
        uint8_t* actual = malloc(size);
        fill(expected, size, index + 11u);
        /* Floats: keep every value finite so bytes round-trip. */
        if (shapes[index].format == BTRC_GPU_FORMAT_RGBA32_FLOAT || shapes[index].format == BTRC_GPU_FORMAT_R32_FLOAT) {
            for (size_t at = 3; at < size; at += 4) { expected[at] = 0x3F; }
        }
        if (shapes[index].format == BTRC_GPU_FORMAT_RG16_FLOAT) {
            for (size_t at = 1; at < size; at += 2) { expected[at] = 0x3C; }
        }
        BtrcGpuTexture* texture = make_texture(shapes[index].dimension, shapes[index].format, width, height, depth, 1, 1, ALL_TEXTURE);
        BtrcGpuTextureRegion region = whole(texture, 0, width, height, depth);
        upload_region(&region, expected, texel, shapes[index].offset, pitch, height);
        memset(actual, 0, size);
        download_region(&region, actual, texel, shapes[index].offset, pitch);
        if (memcmp(actual, expected, size) != 0) { fail("shape %u (%ux%ux%u, pitch %u) does not round-trip", (unsigned)index, (unsigned)width, (unsigned)height, (unsigned)depth, (unsigned)pitch); }

        /* Texture to texture, then a sub-region back. */
        BtrcGpuTexture* copy = make_texture(shapes[index].dimension, shapes[index].format, width, height, depth, 1, 1, ALL_TEXTURE);
        BtrcGpuBatch* batch = begin();
        BtrcGpuError error = {0};
        BtrcGpuTextureRegion target = whole(copy, 0, width, height, depth);
        succeeded(dx->batch_copy_texture(batch, &region, &target, &error), &error, "batch_copy_texture");
        submit_and_wait(batch);
        memset(actual, 0, size);
        download_region(&target, actual, texel, 0, width * texel);
        if (memcmp(actual, expected, size) != 0) { fail("shape %u does not survive a texture-to-texture copy", (unsigned)index); }
        dx->texture_destroy(copy);
        dx->texture_destroy(texture);
        free(expected);
        free(actual);
    }
    /* Formats and kinds that only need to be created. */
    dx->texture_destroy(make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_DEPTH32_FLOAT, 64, 64, 1, 1, 1, BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_SAMPLED));
    dx->texture_destroy(make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8, 64, 64, 1, 1, 4, BTRC_GPU_TEXTURE_RENDER_TARGET));
    dx->texture_destroy(make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB, 32, 32, 1, 6, 1, ALL_TEXTURE | BTRC_GPU_TEXTURE_STORAGE | BTRC_GPU_TEXTURE_RENDER_TARGET));
    dx->texture_destroy(make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_BGRA8_UNORM, 32, 32, 1, 1, 4, BTRC_GPU_TEXTURE_RENDER_TARGET));
    dx->texture_destroy(make_texture(BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_FORMAT_R32_FLOAT, 16, 16, 4, 1, 1, ALL_TEXTURE | BTRC_GPU_TEXTURE_STORAGE));
    dx->texture_destroy(make_texture(BTRC_GPU_TEXTURE_3D, BTRC_GPU_FORMAT_RGBA16_FLOAT, 8, 8, 8, 4, 1, ALL_TEXTURE | BTRC_GPU_TEXTURE_STORAGE));
    BtrcGpuSamplerDescriptor sampled = {BTRC_GPU_FILTER_LINEAR, BTRC_GPU_FILTER_NEAREST, BTRC_GPU_FILTER_LINEAR, BTRC_GPU_ADDRESS_REPEAT, BTRC_GPU_ADDRESS_MIRROR_REPEAT, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, 8, 0};
    BtrcGpuError error = {0};
    BtrcGpuSampler* sampler = dx->sampler_create(device, &sampled, &error);
    succeeded(sampler != NULL, &error, "sampler_create");
    dx->sampler_destroy(sampler);
}

static bool near_byte(uint8_t actual, int expected, int tolerance) { return abs((int)actual - expected) <= tolerance; }

/* Cleared passes, a load-keep pass and a 4x MSAA clear resolved into a
 * single-sample texture. */
static void case_render(void) {
    const uint32_t size = 24;
    BtrcGpuTexture* target = make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, size, size, 1, 1, 1, ALL_TEXTURE | BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* depth = make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8, size, size, 1, 1, 1, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof pass);
    pass.colorCount = 1;
    pass.colors[0] = (BtrcGpuColorAttachment){.texture = target, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_KEEP, .clear = {0.25f, 0.5f, 0.75f, 1.0f}};
    pass.depthStencil = (BtrcGpuDepthStencilAttachment){.texture = depth, .depthLoad = BTRC_GPU_LOAD_CLEAR, .depthStore = BTRC_GPU_STORE_DISCARD, .stencilLoad = BTRC_GPU_LOAD_CLEAR, .stencilStore = BTRC_GPU_STORE_DISCARD, .clearDepth = 1.0f, .clearStencil = 0};
    BtrcGpuBatch* batch = begin();
    BtrcGpuError error = {0};
    succeeded(dx->batch_render_begin(batch, &pass, &error), &error, "batch_render_begin");
    dx->batch_set_viewport(batch, 0, 0, (float)size, (float)size, 0, 1);
    dx->batch_set_scissor(batch, 0, 0, size, size);
    dx->batch_set_stencil_reference(batch, 1);
    dx->batch_render_end(batch);
    /* A second pass that keeps what the first wrote. */
    pass.colors[0].load = BTRC_GPU_LOAD_KEEP;
    pass.depthStencil.texture = NULL;
    succeeded(dx->batch_render_begin(batch, &pass, &error), &error, "batch_render_begin (keep)");
    dx->batch_render_end(batch);
    submit_and_wait(batch);
    uint8_t* texels = malloc((size_t)size * size * 4);
    BtrcGpuTextureRegion region = whole(target, 0, size, size, 1);
    download_region(&region, texels, 4, 0, size * 4);
    for (uint32_t index = 0; index < size * size; index++) {
        const uint8_t* texel = texels + index * 4;
        if (!near_byte(texel[0], 64, 1) || !near_byte(texel[1], 128, 1) || !near_byte(texel[2], 191, 1) || texel[3] != 255) { fail("texel %u reads %u %u %u %u after the clear", (unsigned)index, texel[0], texel[1], texel[2], texel[3]); }
    }

    BtrcGpuTexture* msaa = make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, size, size, 1, 1, 4, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* resolved = make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, size, size, 1, 1, 1, ALL_TEXTURE | BTRC_GPU_TEXTURE_RENDER_TARGET);
    memset(&pass, 0, sizeof pass);
    pass.colorCount = 1;
    pass.colors[0] = (BtrcGpuColorAttachment){.texture = msaa, .resolve = resolved, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_DISCARD, .clear = {1.0f, 0.0f, 0.5f, 1.0f}};
    batch = begin();
    succeeded(dx->batch_render_begin(batch, &pass, &error), &error, "batch_render_begin (MSAA)");
    dx->batch_render_end(batch);
    submit_and_wait(batch);
    region = whole(resolved, 0, size, size, 1);
    download_region(&region, texels, 4, 0, size * 4);
    for (uint32_t index = 0; index < size * size; index++) {
        const uint8_t* texel = texels + index * 4;
        if (texel[0] != 255 || texel[1] != 0 || !near_byte(texel[2], 128, 1) || texel[3] != 255) { fail("resolved texel %u reads %u %u %u %u", (unsigned)index, texel[0], texel[1], texel[2], texel[3]); }
    }
    free(texels);
    dx->texture_destroy(msaa);
    dx->texture_destroy(resolved);
    dx->texture_destroy(depth);
    dx->texture_destroy(target);
}

/* The backend's own DXBC mipmap shaders on 2D, array and 3D textures: a
 * 2x2 checkerboard of 0 and 255 averages to about 128 one level down, and a
 * solid color stays itself down to 1x1. */
static void case_mipmaps(void) {
    uint32_t dimensions[] = {BTRC_GPU_TEXTURE_2D, BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_TEXTURE_3D};
    for (uint32_t which = 0; which < 3; which++) {
        uint32_t dimension = dimensions[which];
        const uint32_t size = 16;
        uint32_t depth = dimension == BTRC_GPU_TEXTURE_2D ? 1u : 2u;
        BtrcGpuTexture* texture = make_texture(dimension, BTRC_GPU_FORMAT_RGBA8_UNORM, size, size, depth, 5, 1, ALL_TEXTURE);
        size_t bytes = (size_t)size * size * depth * 4;
        uint8_t* texels = malloc(bytes);
        for (uint32_t z = 0; z < depth; z++) {
            for (uint32_t y = 0; y < size; y++) {
                for (uint32_t x = 0; x < size; x++) {
                    uint8_t* texel = texels + (((size_t)z * size + y) * size + x) * 4;
                    texel[0] = ((x + y) & 1u) != 0 ? 255 : 0; /* checkerboard */
                    texel[1] = 200;                          /* solid */
                    texel[2] = (uint8_t)(z * 100u);          /* per layer or slice */
                    texel[3] = 255;
                }
            }
        }
        BtrcGpuTextureRegion region = whole(texture, 0, size, size, depth);
        upload_region(&region, texels, 4, 0, size * 4, size);
        BtrcGpuBatch* batch = begin();
        BtrcGpuError error = {0};
        succeeded(dx->batch_generate_mipmaps(batch, texture, &error), &error, "batch_generate_mipmaps");
        submit_and_wait(batch);
        for (uint32_t mip = 1; mip < 5; mip++) {
            uint32_t extent = size >> mip;
            uint32_t levels = dimension == BTRC_GPU_TEXTURE_3D ? (depth >> mip > 0 ? depth >> mip : 1u) : depth;
            BtrcGpuTextureRegion level = whole(texture, mip, extent, extent, levels);
            download_region(&level, texels, 4, 0, extent * 4);
            for (uint32_t index = 0; index < extent * extent * levels; index++) {
                const uint8_t* texel = texels + (size_t)index * 4;
                uint32_t layer = index / (extent * extent);
                int blue = dimension == BTRC_GPU_TEXTURE_3D ? 50 : (int)(layer * 100u);
                if (!near_byte(texel[0], 128, 2) || !near_byte(texel[1], 200, 1) || !near_byte(texel[2], blue, 2) || texel[3] != 255) {
                    fail("dimension %u mip %u texel %u reads %u %u %u %u", (unsigned)dimension, (unsigned)mip, (unsigned)index, texel[0], texel[1], texel[2], texel[3]);
                }
            }
        }
        free(texels);
        dx->texture_destroy(texture);
    }
}

/* Fences: an empty batch, a zero timeout, idle waits, and two batches
 * submitted out of the order they began in. */
static void case_fence(void) {
    BtrcGpuError error = {0};
    BtrcGpuBatch* empty = begin();
    BtrcGpuFence* fence = dx->batch_submit(empty, &error);
    succeeded(fence != NULL, &error, "batch_submit (empty)");
    BtrcGpuFenceState state = dx->fence_wait(fence, 0, &error);
    check(state == BTRC_GPU_FENCE_SIGNALED || state == BTRC_GPU_FENCE_PENDING, "a zero-timeout wait reports SIGNALED or PENDING");
    uint64_t start = now_nanoseconds();
    check(dx->fence_wait(fence, WAIT_NANOSECONDS, &error) == BTRC_GPU_FENCE_SIGNALED, "an empty batch's fence signals");
    printf("INFO empty_batch_wait_ns %llu\n", (unsigned long long)(now_nanoseconds() - start));
    dx->fence_destroy(fence);

    BtrcGpuBuffer* source = make_buffer(1 << 20, ALL_BUFFER, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* middle = make_buffer(1 << 20, ALL_BUFFER, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* target = make_buffer(1 << 20, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK);
    fill(dx->buffer_contents(source), 1 << 20, 5);
    BtrcGpuBatch* early = begin();
    BtrcGpuBatch* late = begin();
    succeeded(dx->batch_copy_buffer(late, middle, 0, target, 0, 1 << 20, &error), &error, "copy in the batch begun second");
    succeeded(dx->batch_copy_buffer(early, source, 0, middle, 0, 1 << 20, &error), &error, "copy in the batch begun first");
    BtrcGpuFence* first = dx->batch_submit(early, &error);
    succeeded(first != NULL, &error, "batch_submit (first)");
    BtrcGpuFence* second = dx->batch_submit(late, &error);
    succeeded(second != NULL, &error, "batch_submit (second)");
    succeeded(dx->device_wait_idle(device, WAIT_NANOSECONDS, &error), &error, "device_wait_idle");
    check(dx->fence_state(first) == BTRC_GPU_FENCE_SIGNALED && dx->fence_state(second) == BTRC_GPU_FENCE_SIGNALED, "idle means every fence signaled");
    check(memcmp(dx->buffer_contents(target), dx->buffer_contents(source), 1 << 20) == 0, "batches run in submit order");
    dx->fence_destroy(first);
    dx->fence_destroy(second);

    /* A discarded batch releases its references and runs nothing. */
    BtrcGpuBatch* dropped = begin();
    succeeded(dx->batch_copy_buffer(dropped, middle, 0, target, 0, 16, &error), &error, "copy in a discarded batch");
    dx->batch_discard(dropped);
    dx->buffer_destroy(source);
    dx->buffer_destroy(middle);
    dx->buffer_destroy(target);
    succeeded(dx->device_wait_idle(device, 0, &error), &error, "device_wait_idle with nothing pending");
}

/* Objects destroyed while a submitted batch uses them live until it ends. */
static void case_lifetime(void) {
    BtrcGpuError error = {0};
    const uint64_t size = 8u << 20;
    BtrcGpuBuffer* source = make_buffer(size, ALL_BUFFER, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* target = make_buffer(size, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuTexture* texture = make_texture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 256, 256, 1, 1, 1, ALL_TEXTURE);
    BtrcGpuBatch* batch = begin();
    for (int round = 0; round < 8; round++) { succeeded(dx->batch_copy_buffer(batch, source, 0, target, 0, size, &error), &error, "batch_copy_buffer"); }
    BtrcGpuTexelLayout layout = {0, 1024, 256};
    BtrcGpuTextureRegion region = whole(texture, 0, 256, 256, 1);
    succeeded(dx->batch_copy_buffer_to_texture(batch, source, &layout, &region, &error), &error, "batch_copy_buffer_to_texture");
    BtrcGpuFence* fence = dx->batch_submit(batch, &error);
    succeeded(fence != NULL, &error, "batch_submit");
    dx->buffer_destroy(source);
    dx->texture_destroy(texture);
    check(dx->fence_wait(fence, WAIT_NANOSECONDS, &error) == BTRC_GPU_FENCE_SIGNALED, "the batch finishes after its objects were destroyed");
    dx->fence_destroy(fence);
    dx->buffer_destroy(target);
    /* A new batch collects the retired one and frees what it held. */
    dx->batch_discard(begin());
}

/* ------------------------------------------------------------------ */
/* Surface                                                             */
/* ------------------------------------------------------------------ */

static LRESULT CALLBACK probe_window_procedure(HWND window, UINT message, WPARAM wParam, LPARAM lParam) { return DefWindowProcW(window, message, wParam, lParam); }

/* A window that is never shown, so the probe takes no input and draws
 * nothing on screen; a swapchain still presents to it. */
static HWND hidden_window(void) {
    WNDCLASSEXW windowClass;
    memset(&windowClass, 0, sizeof windowClass);
    windowClass.cbSize = sizeof windowClass;
    windowClass.lpfnWndProc = probe_window_procedure;
    windowClass.hInstance = GetModuleHandleW(NULL);
    windowClass.lpszClassName = L"BtrcD3D12Probe";
    RegisterClassExW(&windowClass);
    HWND window = CreateWindowExW(0, L"BtrcD3D12Probe", L"btrc d3d12 probe", WS_OVERLAPPEDWINDOW, 0, 0, 160, 120, NULL, NULL, windowClass.hInstance, NULL);
    check(window != NULL, "CreateWindowExW makes a hidden window");
    return window;
}

static void present_frame(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, float red, bool readBack) {
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof pass);
    pass.colorCount = 1;
    pass.colors[0] = (BtrcGpuColorAttachment){.texture = frame->texture, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_KEEP, .clear = {red, 0.25f, 0.0f, 1.0f}};
    BtrcGpuBatch* batch = begin();
    BtrcGpuError error = {0};
    succeeded(dx->batch_render_begin(batch, &pass, &error), &error, "batch_render_begin (frame)");
    dx->batch_render_end(batch);
    BtrcGpuBuffer* readback = NULL;
    if (readBack) {
        readback = make_buffer((uint64_t)frame->width * frame->height * 4, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_READBACK);
        BtrcGpuTexelLayout layout = {0, frame->width * 4, frame->height};
        BtrcGpuTextureRegion region = whole(frame->texture, 0, frame->width, frame->height, 1);
        succeeded(dx->batch_copy_texture_to_buffer(batch, &region, readback, &layout, &error), &error, "copy from the frame");
    }
    succeeded(dx->batch_present(batch, surface, &error), &error, "batch_present");
    submit_and_wait(batch);
    if (readback != NULL) {
        const uint8_t* texel = dx->buffer_contents(readback);
        /* BGRA8: blue, green, red, alpha. */
        check(near_byte(texel[2], (int)(red * 255.0f + 0.5f), 1) && near_byte(texel[1], 64, 1) && texel[0] == 0 && texel[3] == 255, "the presented frame holds the clear color");
        dx->buffer_destroy(readback);
    }
}

static void case_surface(void) {
    HWND window = hidden_window();
    BtrcGpuSurfaceSource source = {.kind = BTRC_GPU_SURFACE_WIN32, .first = GetModuleHandleW(NULL), .second = window};
    BtrcGpuError error = {0};
    BtrcGpuSurface* surface = dx->surface_create(device, &source, &error);
    succeeded(surface != NULL, &error, "surface_create");
    BtrcGpuSurfaceFrame frame;
    check(!dx->surface_acquire(surface, &frame, &error) && error.status == BTRC_GPU_SURFACE_OUTDATED, "an unconfigured surface acquires nothing");
    BtrcGpuSurfaceCapabilities capabilities = {0};
    succeeded(dx->surface_capabilities(surface, &capabilities, &error), &error, "surface_capabilities");
    printf("INFO color_spaces 0x%x\n", (unsigned)capabilities.colorSpaces);
    check((capabilities.colorSpaces & 3u) == 3u, "DEFAULT and SRGB are always listed");

    BtrcGpuSurfaceConfiguration configuration = {.width = 64, .height = 48, .format = BTRC_GPU_FORMAT_UNDEFINED, .presentMode = BTRC_GPU_PRESENT_VSYNC, .readable = true};
    succeeded(dx->surface_configure(surface, &configuration, &error), &error, "surface_configure");
    for (int round = 0; round < 6; round++) {
        succeeded(dx->surface_acquire(surface, &frame, &error), &error, "surface_acquire");
        check(frame.width == 64 && frame.height == 48 && frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM && frame.texture != NULL, "the frame's size and format");
        present_frame(surface, &frame, (float)round / 8.0f, round == 0);
    }
    /* A discarded frame is acquired again without waiting. */
    succeeded(dx->surface_acquire(surface, &frame, &error), &error, "surface_acquire before discard");
    BtrcGpuTexture* held = frame.texture;
    dx->surface_discard(surface);
    succeeded(dx->surface_acquire(surface, &frame, &error), &error, "surface_acquire after discard");
    check(frame.texture == held, "a discarded frame comes back");
    present_frame(surface, &frame, 0.5f, false);

    /* Resize, immediate presents, and color spaces. */
    configuration.width = 128;
    configuration.height = 96;
    configuration.presentMode = BTRC_GPU_PRESENT_IMMEDIATE;
    succeeded(dx->surface_configure(surface, &configuration, &error), &error, "surface_configure (resize)");
    succeeded(dx->surface_acquire(surface, &frame, &error), &error, "surface_acquire (resized)");
    check(frame.width == 128 && frame.height == 96, "the resized frame");
    present_frame(surface, &frame, 1.0f, true);
    configuration.colorSpace = BTRC_GPU_COLOR_SPACE_DISPLAY_P3;
    check(!dx->surface_configure(surface, &configuration, &error) && error.status == BTRC_GPU_UNSUPPORTED, "Display P3 is refused");
    configuration.colorSpace = BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16;
    if (dx->surface_configure(surface, &configuration, &error)) {
        printf("INFO extended_linear accepted\n");
        succeeded(dx->surface_acquire(surface, &frame, &error), &error, "surface_acquire (extended)");
        check(frame.format == BTRC_GPU_FORMAT_RGBA16_FLOAT && frame.extendedRange, "an extended-range frame is RGBA16F");
        present_frame(surface, &frame, 0.75f, false);
    } else {
        check(error.status == BTRC_GPU_UNSUPPORTED, "an extended-range refusal is UNSUPPORTED");
        printf("INFO extended_linear refused: %s\n", error.message);
    }
    configuration.colorSpace = BTRC_GPU_COLOR_SPACE_SRGB;
    configuration.format = BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB;
    succeeded(dx->surface_configure(surface, &configuration, &error), &error, "surface_configure (sRGB view)");
    succeeded(dx->surface_acquire(surface, &frame, &error), &error, "surface_acquire (sRGB view)");
    check(frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB, "an sRGB view of the frame");
    present_frame(surface, &frame, 0.25f, false);
    dx->surface_destroy(surface);
    DestroyWindow(window);

    BtrcGpuSurfaceSource wrong = {.kind = BTRC_GPU_SURFACE_WAYLAND};
    check(dx->surface_create(device, &wrong, &error) == NULL && error.status == BTRC_GPU_UNSUPPORTED, "a non-Windows surface is refused");
}

/* ------------------------------------------------------------------ */
/* Main                                                                */
/* ------------------------------------------------------------------ */

typedef struct ProbeCase {
    const char* name;
    void (*run)(void);
} ProbeCase;

static const ProbeCase cases[] = {
    {"available", case_available},
    {"limits", case_limits},
    {"buffers", case_buffers},
    {"textures", case_textures},
    {"render", case_render},
    {"mipmaps", case_mipmaps},
    {"fence", case_fence},
    {"lifetime", case_lifetime},
    {"surface", case_surface},
};

int main(int argc, char** argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <case|all>\n", argv[0]);
        return 2;
    }
    bool all = strcmp(argv[1], "all") == 0;
    bool found = false;
    open_device();
    for (size_t index = 0; index < sizeof cases / sizeof cases[0]; index++) {
        if (!all && strcmp(argv[1], cases[index].name) != 0) { continue; }
        found = true;
        current = cases[index].name;
        cases[index].run();
        printf("PASS %s\n", current);
        fflush(stdout);
    }
    dx->device_close(device);
    if (!found) {
        fprintf(stderr, "unknown case %s\n", argv[1]);
        return 2;
    }
    return 0;
}
