/* The compute forms and texture dimensions the round-trip test leaves out,
 * through the wgpu backend: a WorkgroupPosition kernel dispatched by group
 * counts and again from an indirect buffer, reading one layer of a 2D array
 * texture and one slice of a 3D texture that were uploaded as several
 * images in one copy. */
#include "wgpu_test.h"

#define EDGE 8u   /* texels along x and y; two 4 x 4 workgroups each way */
#define IMAGES 3u /* layers of the array, slices of the volume */

static const char gather__gpu__wgsl[] =
    "struct Uniforms { btrc_dispatch: vec4u, layer: u32, slice: u32 }\n"
    "@group(0) @binding(0) var<storage, read> uniforms: Uniforms;\n"
    "@group(0) @binding(1) var layers: texture_2d_array<f32>;\n"
    "@group(0) @binding(2) var volume: texture_3d<f32>;\n"
    "@group(0) @binding(3) var<storage, read_write> sums: array<u32>;\n"
    "@compute @workgroup_size(4, 4, 1) fn btrc_gather(@builtin(global_invocation_id) id: vec3u) {\n"
    "    let fromLayer = textureLoad(layers, vec2i(id.xy), i32(uniforms.layer), 0);\n"
    "    let fromSlice = textureLoad(volume, vec3i(vec2i(id.xy), i32(uniforms.slice)), 0);\n"
    "    let index = id.y * 8u + id.x;\n"
    "    sums[index] = sums[index] + u32(round(fromLayer.r * 255.0)) + u32(round(fromSlice.r * 255.0)) * 256u;\n"
    "}\n";

static const BtrcGpuShaderPayload gather__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, gather__gpu__wgsl, sizeof gather__gpu__wgsl, "btrc_gather"},
};

static const BtrcGpuBindingDescriptor gather__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"layers", 1u, BTRC_GPU_BINDING_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
    {"volume", 2u, BTRC_GPU_BINDING_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_3D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
    {"sums", 3u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 4u},
};

static const BtrcGpuShaderDescriptor gather__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "gather",
    .payloads = gather__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = 0u,
    .bindings = gather__gpu__bindings,
    .bindingCount = 4u,
    .uniformSize = 32u,
    .dispatchShape = BTRC_GPU_DISPATCH_GROUPS,
    .workgroupSize = {4u, 4u, 1u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0u,
    .colorTargetCount = 0u,
    .reserved = 0u,
};

struct gather__gpu__GpuUniforms {
    uint32_t btrc_dispatch[4];
    uint32_t layer;
    uint32_t slice;
    uint32_t padding[2];
};
_Static_assert(sizeof(struct gather__gpu__GpuUniforms) == 32, "btrc GPU layout: gather__gpu__GpuUniforms size");

static unsigned char layer_value(uint32_t image, uint32_t row, uint32_t column) { return (unsigned char)(image * 64u + row * 8u + column); }
static unsigned char slice_value(uint32_t image, uint32_t row, uint32_t column) { return (unsigned char)(255u - (image * 64u + row * 8u + column)); }

static BtrcGpuTexture* create_stack(BtrcGpuDevice* device, uint32_t dimension, const char* label) {
    BtrcGpuTextureDescriptor descriptor;
    memset(&descriptor, 0, sizeof(descriptor));
    descriptor.dimension = dimension;
    descriptor.format = BTRC_GPU_FORMAT_R8_UNORM;
    descriptor.width = EDGE;
    descriptor.height = EDGE;
    descriptor.depthOrLayers = IMAGES;
    descriptor.mipLevels = 1u;
    descriptor.sampleCount = 1u;
    descriptor.usage = BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_DESTINATION;
    descriptor.label = label;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuTexture* texture = btrc_gpu_texture_create(device, &descriptor, &error);
    CHECK_OK(texture != NULL, error, label);
    return texture;
}

int main(void) {
    BtrcGpuDevice* device = wgpu_test_open();
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));

    BtrcGpuTexture* layers = create_stack(device, BTRC_GPU_TEXTURE_2D_ARRAY, "a 2D array texture is created");
    BtrcGpuTexture* volume = create_stack(device, BTRC_GPU_TEXTURE_3D, "a 3D texture is created");

    /* Rows 256 bytes apart: wgpu's own stride, so each stack is one copy. */
    const uint32_t stride = 256u;
    const uint64_t stackBytes = (uint64_t)stride * EDGE * IMAGES;
    BtrcGpuBuffer* layerTexels = wgpu_test_buffer(device, stackBytes, 0u, BTRC_GPU_STORAGE_UPLOAD, "layer texels");
    /* Rows 8 bytes apart: the backend copies these one row at a time. */
    const uint32_t tight = EDGE;
    BtrcGpuBuffer* sliceTexels = wgpu_test_buffer(device, (uint64_t)tight * EDGE * IMAGES, 0u, BTRC_GPU_STORAGE_UPLOAD, "slice texels");
    unsigned char* layerBytes = (unsigned char*)btrc_gpu_buffer_contents(layerTexels);
    unsigned char* sliceBytes = (unsigned char*)btrc_gpu_buffer_contents(sliceTexels);
    for (uint32_t image = 0; image < IMAGES; image++) {
        for (uint32_t row = 0; row < EDGE; row++) {
            for (uint32_t column = 0; column < EDGE; column++) {
                layerBytes[((size_t)image * EDGE + row) * stride + column] = layer_value(image, row, column);
                sliceBytes[((size_t)image * EDGE + row) * tight + column] = slice_value(image, row, column);
            }
        }
    }
    btrc_gpu_buffer_did_modify(layerTexels, 0, stackBytes);
    btrc_gpu_buffer_did_modify(sliceTexels, 0, (uint64_t)tight * EDGE * IMAGES);

    const uint64_t sumBytes = (uint64_t)EDGE * EDGE * sizeof(uint32_t);
    BtrcGpuBuffer* sums = wgpu_test_buffer(device, sumBytes, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "sums");
    BtrcGpuBuffer* groups = wgpu_test_buffer(device, 12u, BTRC_GPU_BUFFER_INDIRECT, BTRC_GPU_STORAGE_SHARED, "group counts");
    uint32_t* groupCounts = (uint32_t*)btrc_gpu_buffer_contents(groups);
    groupCounts[0] = 2u;
    groupCounts[1] = 2u;
    groupCounts[2] = 1u;
    btrc_gpu_buffer_did_modify(groups, 0, 12u);

    BtrcGpuBatch* batch = wgpu_test_batch(device);
    BtrcGpuTextureRegion layerRegion = wgpu_test_region(layers, 0u, 0u, EDGE, EDGE);
    layerRegion.depth = IMAGES;
    BtrcGpuTexelLayout layerLayout = {0u, stride, EDGE};
    CHECK_OK(btrc_gpu_batch_copy_buffer_to_texture(batch, layerTexels, &layerLayout, &layerRegion, &error), error, "three layers are uploaded in one copy");
    BtrcGpuTextureRegion sliceRegion = wgpu_test_region(volume, 0u, 0u, EDGE, EDGE);
    sliceRegion.depth = IMAGES;
    BtrcGpuTexelLayout sliceLayout = {0u, tight, EDGE};
    CHECK_OK(btrc_gpu_batch_copy_buffer_to_texture(batch, sliceTexels, &sliceLayout, &sliceRegion, &error), error, "three slices with rows 8 bytes apart are uploaded");

    struct gather__gpu__GpuUniforms uniforms;
    memset(&uniforms, 0, sizeof(uniforms));
    uniforms.layer = 1u;
    uniforms.slice = 2u;
    BtrcGpuBoundResource resources[3];
    memset(resources, 0, sizeof(resources));
    resources[0].slot = 1u;
    resources[0].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[0].texture = layers;
    resources[1].slot = 2u;
    resources[1].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[1].texture = volume;
    resources[2].slot = 3u;
    resources[2].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[2].buffer = sums;
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof(arguments));
    arguments.shaders[0] = &gather__gpu;
    arguments.uniforms[0] = &uniforms;
    arguments.resources = resources;
    arguments.resourceCount = 3u;
    CHECK_OK(btrc_gpu_batch_dispatch_groups(batch, &arguments, 2u, 2u, 1u, &error), error, "a kernel is dispatched by workgroup counts");
    wgpu_test_run(batch, "the group dispatch completes");

    const uint32_t* host = (const uint32_t*)btrc_gpu_buffer_contents(sums);
    bool matches = true;
    for (uint32_t row = 0; row < EDGE && matches; row++) {
        for (uint32_t column = 0; column < EDGE; column++) {
            uint32_t expected = (uint32_t)layer_value(1u, row, column) + (uint32_t)slice_value(2u, row, column) * 256u;
            if (host[row * EDGE + column] != expected) {
                fprintf(stderr, "sum (%u, %u) is %u, expected %u\n", (unsigned)column, (unsigned)row, (unsigned)host[row * EDGE + column], (unsigned)expected);
                matches = false;
                break;
            }
        }
    }
    CHECK(matches, "the kernel read the chosen layer and the chosen slice at every texel");

    /* The same kernel from an indirect buffer adds the same values again. */
    batch = wgpu_test_batch(device);
    uniforms.layer = 1u;
    uniforms.slice = 2u;
    CHECK_OK(btrc_gpu_batch_dispatch_indirect(batch, &arguments, groups, 0, &error), error, "a kernel is dispatched from an indirect buffer");
    wgpu_test_run(batch, "the indirect dispatch completes");
    uint32_t first = (uint32_t)layer_value(1u, 0u, 0u) + (uint32_t)slice_value(2u, 0u, 0u) * 256u;
    uint32_t last = (uint32_t)layer_value(1u, EDGE - 1u, EDGE - 1u) + (uint32_t)slice_value(2u, EDGE - 1u, EDGE - 1u) * 256u;
    CHECK(host[0] == 2u * first && host[EDGE * EDGE - 1u] == 2u * last, "the indirect dispatch ran two workgroups each way");

    btrc_gpu_buffer_destroy(groups);
    btrc_gpu_buffer_destroy(sums);
    btrc_gpu_buffer_destroy(sliceTexels);
    btrc_gpu_buffer_destroy(layerTexels);
    btrc_gpu_texture_destroy(volume);
    btrc_gpu_texture_destroy(layers);
    btrc_gpu_device_close(device);
    printf("PASS: compute_shapes\n");
    return 0;
}
