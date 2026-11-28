/* The limits and capability bits the wgpu backend reports: the adapter's
 * maxima, never WebGPU's defaults (which cap a 2D texture at 8192 texels),
 * and no feature the WGSL subset cannot express. */
#include "wgpu_test.h"

int main(void) {
    CHECK(btrc_gpu_format_texel_size(BTRC_GPU_FORMAT_RGBA16_FLOAT) == 8u, "the front knows a format's texel size");
    BtrcGpuDevice* device = wgpu_test_open();
    BtrcGpuDeviceInfo info;
    memset(&info, 0, sizeof(info));
    btrc_gpu_device_info(device, &info);
    printf("device: %s\n", info.name);
    printf("maxTextureDimension2D: %u\n", (unsigned)info.maxTextureDimension2D);
    printf("maxTextureDimension3D: %u\n", (unsigned)info.maxTextureDimension3D);
    printf("maxTextureArrayLayers: %u\n", (unsigned)info.maxTextureArrayLayers);
    printf("maxBufferSize: %llu\n", (unsigned long long)info.maxBufferSize);
    printf("maxBufferBindingSize: %llu\n", (unsigned long long)info.maxBufferBindingSize);
    printf("maxUniformBlockSize: %llu\n", (unsigned long long)info.maxUniformBlockSize);
    printf("maxWorkgroupTotal: %u\n", (unsigned)info.maxWorkgroupTotal);
    printf("maxWorkgroupsPerDimension: %u\n", (unsigned)info.maxWorkgroupsPerDimension);
    printf("maxSampleCount: %u\n", (unsigned)info.maxSampleCount);
    printf("features: 0x%x\n", (unsigned)info.features);

    CHECK(info.backend == BTRC_GPU_BACKEND_WEBGPU && info.name[0] != '\0', "the device names its backend and adapter");
    CHECK((info.features & BTRC_GPU_FEATURE_RENDER) != 0u && (info.features & BTRC_GPU_FEATURE_INDIRECT) != 0u, "the wgpu backend renders and dispatches indirectly");
    const uint32_t absent = BTRC_GPU_FEATURE_FLOAT16 | BTRC_GPU_FEATURE_BFLOAT16 | BTRC_GPU_FEATURE_INT64 | BTRC_GPU_FEATURE_STORAGE_8BIT | BTRC_GPU_FEATURE_STORAGE_16BIT | BTRC_GPU_FEATURE_FORMATLESS_STORAGE | BTRC_GPU_FEATURE_HOST_NO_COPY | BTRC_GPU_FEATURE_UNIFIED_MEMORY | BTRC_GPU_FEATURE_BLAS;
    CHECK((info.features & absent) == 0u, "the wgpu backend reports no feature WGSL cannot express");
    CHECK(info.maxTextureDimension2D >= 8192u && info.maxTextureDimension3D >= 2048u && info.maxTextureArrayLayers >= 256u, "the texture limits are at least WebGPU's defaults");
    CHECK(info.maxBufferSize >= UINT64_C(268435456) && info.maxBufferBindingSize >= UINT64_C(134217728), "the buffer limits are at least WebGPU's defaults");
    CHECK(info.maxWorkgroupTotal >= 256u && info.maxWorkgroupsPerDimension >= 65535u, "the dispatch limits are at least WebGPU's defaults");
#if defined(__APPLE__) && defined(__aarch64__)
    CHECK(info.maxTextureDimension2D >= 16384u, "Apple silicon grants 2D textures of at least 16384 texels");
#endif

    /* A texture as wide as the device says it allows can be created: the
     * limit was granted, not merely reported. */
    BtrcGpuTexture* wide = wgpu_test_texture(device, info.maxTextureDimension2D, 4u, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_TEXTURE_SAMPLED, "widest");
    CHECK(wide != NULL, "a texture of the maximum width is created");
    btrc_gpu_texture_destroy(wide);

    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuTextureDescriptor tooWide;
    memset(&tooWide, 0, sizeof(tooWide));
    tooWide.dimension = BTRC_GPU_TEXTURE_2D;
    tooWide.format = BTRC_GPU_FORMAT_RGBA8_UNORM;
    tooWide.width = info.maxTextureDimension2D + 1u;
    tooWide.height = 4u;
    tooWide.depthOrLayers = 1u;
    tooWide.mipLevels = 1u;
    tooWide.sampleCount = 1u;
    tooWide.usage = BTRC_GPU_TEXTURE_SAMPLED;
    CHECK(btrc_gpu_texture_create(device, &tooWide, &error) == NULL && error.status != BTRC_GPU_OK && error.message[0] != '\0', "a texture past the limit is refused with a message");

    BtrcGpuBufferDescriptor hostBuffer;
    memset(&hostBuffer, 0, sizeof(hostBuffer));
    hostBuffer.size = 16384u;
    hostBuffer.usage = BTRC_GPU_BUFFER_STORAGE;
    hostBuffer.storage = BTRC_GPU_STORAGE_SHARED;
    static unsigned char hostBytes[16384];
    memset(&error, 0, sizeof(error));
    CHECK(btrc_gpu_buffer_wrap_host(device, &hostBuffer, hostBytes, NULL, NULL, &error) == NULL && error.status == BTRC_GPU_UNSUPPORTED, "wrapping host memory is unsupported without HOST_NO_COPY");

    btrc_gpu_device_close(device);
    printf("PASS: limits\n");
    return 0;
}
