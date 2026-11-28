/* Texel traffic through the wgpu backend: an upload from an UPLOAD buffer
 * whose rows are 40 bytes apart (wgpu itself copies only rows 256 bytes
 * apart, so the backend re-lays them), a texture-to-texture copy, a compute
 * kernel over PixelCoordinate that loads one texture, samples another and
 * stores into a WriteTexture2D, and mipmap generation. */
#include "wgpu_test.h"

#define WIDTH 10u
#define HEIGHT 6u

static const char invert__gpu__wgsl[] =
    "struct Uniforms { btrc_dispatch: vec4u, gain: f32 }\n"
    "@group(0) @binding(0) var<storage, read> uniforms: Uniforms;\n"
    "@group(0) @binding(1) var source: texture_2d<f32>;\n"
    "@group(0) @binding(2) var blurred: texture_2d<f32>;\n"
    "@group(0) @binding(3) var blurred_sampler: sampler;\n"
    "@group(0) @binding(4) var output: texture_storage_2d<rgba8unorm, write>;\n"
    "@compute @workgroup_size(8, 8) fn btrc_invert(@builtin(global_invocation_id) id: vec3u) {\n"
    "    if (id.x >= uniforms.btrc_dispatch.x || id.y >= uniforms.btrc_dispatch.y) { return; }\n"
    "    let texel = textureLoad(source, vec2i(id.xy), 0);\n"
    "    let size = vec2f(uniforms.btrc_dispatch.xy);\n"
    "    let sampled = textureSampleLevel(blurred, blurred_sampler, (vec2f(id.xy) + 0.5) / size, 0.0);\n"
    "    textureStore(output, vec2i(id.xy), vec4f((1.0 - texel.rgb) * uniforms.gain, sampled.a));\n"
    "}\n";

static const BtrcGpuShaderPayload invert__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, invert__gpu__wgsl, sizeof invert__gpu__wgsl, "btrc_invert"},
};

static const BtrcGpuBindingDescriptor invert__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"source", 1u, BTRC_GPU_BINDING_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
    {"blurred", 2u, BTRC_GPU_BINDING_SAMPLED_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
    {"output", 4u, BTRC_GPU_BINDING_STORAGE_TEXTURE, BTRC_GPU_ACCESS_WRITE, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_NO_LENGTH, 0u},
};

static const BtrcGpuShaderDescriptor invert__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "invert",
    .payloads = invert__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = 0u,
    .bindings = invert__gpu__bindings,
    .bindingCount = 4u,
    .uniformSize = 32u,
    .dispatchShape = BTRC_GPU_DISPATCH_PIXELS,
    .workgroupSize = {8u, 8u, 1u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0u,
    .colorTargetCount = 0u,
    .reserved = 0u,
};

struct invert__gpu__GpuUniforms {
    uint32_t btrc_dispatch[4];
    float gain;
    uint32_t padding[3];
};
_Static_assert(sizeof(struct invert__gpu__GpuUniforms) == 32, "btrc GPU layout: invert__gpu__GpuUniforms size");

/* A hash, so that no row equals another row shifted: a copy that reads
 * from the wrong offset cannot pass. */
static unsigned char texel_value(uint32_t column, uint32_t row, uint32_t channel) {
    uint32_t mixed = (row * WIDTH + column) * 4u + channel;
    mixed *= 2654435761u;
    mixed ^= mixed >> 15;
    mixed *= 2246822519u;
    return channel == 3u ? 255u : (unsigned char)(mixed >> 13);
}

int main(void) {
    BtrcGpuDevice* device = wgpu_test_open();
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    const uint32_t stride = WIDTH * 4u; /* 40 bytes: not a multiple of 256 */
    const uint64_t bytes = (uint64_t)stride * HEIGHT;

    BtrcGpuTexture* source = wgpu_test_texture(device, WIDTH, HEIGHT, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION, "source");
    BtrcGpuTexture* copy = wgpu_test_texture(device, WIDTH, HEIGHT, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION, "copy");
    BtrcGpuTexture* output = wgpu_test_texture(device, WIDTH, HEIGHT, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_TEXTURE_STORAGE | BTRC_GPU_TEXTURE_COPY_SOURCE, "output");
    BtrcGpuTextureDescriptor described;
    memset(&described, 0, sizeof(described));
    btrc_gpu_texture_describe(source, &described);
    CHECK(described.width == WIDTH && described.height == HEIGHT && described.format == BTRC_GPU_FORMAT_RGBA8_UNORM, "the front describes the texture");

    BtrcGpuBuffer* upload = wgpu_test_buffer(device, bytes, 0u, BTRC_GPU_STORAGE_UPLOAD, "texels");
    unsigned char* texels = (unsigned char*)btrc_gpu_buffer_contents(upload);
    for (uint32_t row = 0; row < HEIGHT; row++) {
        for (uint32_t column = 0; column < WIDTH; column++) {
            for (uint32_t channel = 0; channel < 4u; channel++) {
                texels[row * stride + column * 4u + channel] = texel_value(column, row, channel);
            }
        }
    }
    btrc_gpu_buffer_did_modify(upload, 0, bytes);
    BtrcGpuBuffer* copied = wgpu_test_buffer(device, bytes, 0u, BTRC_GPU_STORAGE_READBACK, "copied texels");
    BtrcGpuBuffer* inverted = wgpu_test_buffer(device, bytes, 0u, BTRC_GPU_STORAGE_READBACK, "inverted texels");
    BtrcGpuBuffer* shared = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_SHARED, "shared texels");

    BtrcGpuSamplerDescriptor samplerDescriptor;
    memset(&samplerDescriptor, 0, sizeof(samplerDescriptor));
    samplerDescriptor.minFilter = BTRC_GPU_FILTER_NEAREST;
    samplerDescriptor.magFilter = BTRC_GPU_FILTER_NEAREST;
    samplerDescriptor.mipFilter = BTRC_GPU_FILTER_NEAREST;
    samplerDescriptor.addressU = BTRC_GPU_ADDRESS_CLAMP_TO_EDGE;
    samplerDescriptor.addressV = BTRC_GPU_ADDRESS_CLAMP_TO_EDGE;
    samplerDescriptor.addressW = BTRC_GPU_ADDRESS_CLAMP_TO_EDGE;
    samplerDescriptor.maxAnisotropy = 1u;
    BtrcGpuSampler* sampler = btrc_gpu_sampler_create(device, &samplerDescriptor, &error);
    CHECK_OK(sampler != NULL, error, "a sampler is created");

    BtrcGpuBatch* batch = wgpu_test_batch(device);
    BtrcGpuTextureRegion sourceRegion = wgpu_test_region(source, 0u, 0u, WIDTH, HEIGHT);
    BtrcGpuTextureRegion copyRegion = wgpu_test_region(copy, 0u, 0u, WIDTH, HEIGHT);
    BtrcGpuTextureRegion outputRegion = wgpu_test_region(output, 0u, 0u, WIDTH, HEIGHT);
    BtrcGpuTexelLayout layout = {0u, stride, HEIGHT};
    CHECK_OK(btrc_gpu_batch_copy_buffer_to_texture(batch, upload, &layout, &sourceRegion, &error), error, "rows 40 bytes apart are uploaded to a texture");
    CHECK_OK(btrc_gpu_batch_copy_texture(batch, &sourceRegion, &copyRegion, &error), error, "a texture is copied to a texture");
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &copyRegion, copied, &layout, &error), error, "the copy is read back");
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &copyRegion, shared, &layout, &error), error, "the copy is written to a SHARED buffer");

    struct invert__gpu__GpuUniforms uniforms;
    memset(&uniforms, 0, sizeof(uniforms));
    uniforms.gain = 1.0f;
    BtrcGpuBoundResource resources[3];
    memset(resources, 0, sizeof(resources));
    resources[0].slot = 1u;
    resources[0].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[0].texture = source;
    resources[1].slot = 2u;
    resources[1].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[1].texture = copy;
    resources[1].sampler = sampler;
    resources[2].slot = 4u;
    resources[2].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[2].texture = output;
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof(arguments));
    arguments.shaders[0] = &invert__gpu;
    arguments.uniforms[0] = &uniforms;
    arguments.resources = resources;
    arguments.resourceCount = 3u;
    CHECK_OK(btrc_gpu_batch_dispatch_pixels(batch, &arguments, WIDTH, HEIGHT, &error), error, "a kernel over PixelCoordinate with three textures is recorded");
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &outputRegion, inverted, &layout, &error), error, "the kernel's output is read back");
    wgpu_test_run(batch, "the texture batch completes");

    const unsigned char* copiedTexels = (const unsigned char*)btrc_gpu_buffer_contents(copied);
    CHECK(memcmp(copiedTexels, texels, (size_t)bytes) == 0, "the uploaded texels survive two copies byte for byte");
    CHECK(memcmp(btrc_gpu_buffer_contents(shared), texels, (size_t)bytes) == 0, "a texture copied into a SHARED buffer reaches its host bytes");
    const unsigned char* invertedTexels = (const unsigned char*)btrc_gpu_buffer_contents(inverted);
    bool invertedMatches = true;
    for (uint32_t row = 0; row < HEIGHT && invertedMatches; row++) {
        for (uint32_t column = 0; column < WIDTH && invertedMatches; column++) {
            for (uint32_t channel = 0; channel < 4u; channel++) {
                unsigned char expected = channel == 3u ? 255u : (unsigned char)(255u - texel_value(column, row, channel));
                unsigned char actual = invertedTexels[row * stride + column * 4u + channel];
                if (abs((int)actual - (int)expected) > 1) {
                    fprintf(stderr, "texel (%u, %u) channel %u is %u, expected %u\n", (unsigned)column, (unsigned)row, (unsigned)channel, (unsigned)actual, (unsigned)expected);
                    invertedMatches = false;
                }
            }
        }
    }
    CHECK(invertedMatches, "the kernel loaded, sampled and stored every texel");

    /* Mipmaps: a 4x4 texture whose top level is half black, half white
     * averages to mid grey in its 1x1 level. */
    BtrcGpuTextureDescriptor mipDescriptor;
    memset(&mipDescriptor, 0, sizeof(mipDescriptor));
    mipDescriptor.dimension = BTRC_GPU_TEXTURE_2D;
    mipDescriptor.format = BTRC_GPU_FORMAT_RGBA8_UNORM;
    mipDescriptor.width = 4u;
    mipDescriptor.height = 4u;
    mipDescriptor.depthOrLayers = 1u;
    mipDescriptor.mipLevels = 3u;
    mipDescriptor.sampleCount = 1u;
    mipDescriptor.usage = BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION;
    mipDescriptor.label = "mipped";
    BtrcGpuTexture* mipped = btrc_gpu_texture_create(device, &mipDescriptor, &error);
    CHECK_OK(mipped != NULL, error, "a texture with three mip levels is created");
    BtrcGpuBuffer* levelZero = wgpu_test_buffer(device, 64u, 0u, BTRC_GPU_STORAGE_UPLOAD, "level zero");
    unsigned char* levelBytes = (unsigned char*)btrc_gpu_buffer_contents(levelZero);
    for (uint32_t texel = 0; texel < 16u; texel++) {
        unsigned char value = (texel % 4u) < 2u ? 0u : 255u;
        levelBytes[texel * 4u] = value;
        levelBytes[texel * 4u + 1u] = value;
        levelBytes[texel * 4u + 2u] = value;
        levelBytes[texel * 4u + 3u] = 255u;
    }
    btrc_gpu_buffer_did_modify(levelZero, 0, 64u);
    BtrcGpuBuffer* smallest = wgpu_test_buffer(device, 4u, 0u, BTRC_GPU_STORAGE_READBACK, "smallest level");
    batch = wgpu_test_batch(device);
    BtrcGpuTextureRegion top = wgpu_test_region(mipped, 0u, 0u, 4u, 4u);
    BtrcGpuTexelLayout topLayout = {0u, 16u, 4u};
    CHECK_OK(btrc_gpu_batch_copy_buffer_to_texture(batch, levelZero, &topLayout, &top, &error), error, "the top mip level is uploaded");
    bool generated = btrc_gpu_batch_generate_mipmaps(batch, mipped, &error);
    CHECK_OK(generated, error, "mipmaps are generated");
    BtrcGpuTextureRegion last = wgpu_test_region(mipped, 0u, 0u, 1u, 1u);
    last.mipLevel = 2u;
    BtrcGpuTexelLayout lastLayout = {0u, 4u, 1u};
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &last, smallest, &lastLayout, &error), error, "the smallest mip level is read back");
    wgpu_test_run(batch, "the mipmap batch completes");
    const unsigned char* grey = (const unsigned char*)btrc_gpu_buffer_contents(smallest);
    CHECK(grey[0] >= 126u && grey[0] <= 129u && grey[1] == grey[0] && grey[2] == grey[0] && grey[3] == 255u, "the smallest level is the average of the top level");

    btrc_gpu_buffer_destroy(smallest);
    btrc_gpu_buffer_destroy(levelZero);
    btrc_gpu_texture_destroy(mipped);
    btrc_gpu_sampler_destroy(sampler);
    btrc_gpu_buffer_destroy(shared);
    btrc_gpu_buffer_destroy(inverted);
    btrc_gpu_buffer_destroy(copied);
    btrc_gpu_buffer_destroy(upload);
    btrc_gpu_texture_destroy(output);
    btrc_gpu_texture_destroy(copy);
    btrc_gpu_texture_destroy(source);
    btrc_gpu_device_close(device);
    printf("PASS: texture_copies\n");
    return 0;
}
