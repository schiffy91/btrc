/* The render members the first render test leaves out, through the wgpu
 * backend: two vertex buffers (one stepped per instance), an index buffer,
 * a depth attachment, four-sample targets resolved into a single-sample
 * texture, a second pass that keeps color and depth, and an indirect indexed
 * draw. Neither stage has a uniform block or a resource, so both bind groups
 * are empty. */
#include "wgpu_test.h"

#define SIZE 16u

static const char place__gpu__wgsl[] =
    "struct Corner { @location(0) position: vec3f }\n"
    "struct Place { @location(1) offset: vec3f, @location(2) color: vec4f }\n"
    "struct Interface { @builtin(position) position: vec4f, @location(0) color: vec4f }\n"
    "@vertex fn btrc_place(corner: Corner, place: Place) -> Interface {\n"
    "    var out: Interface;\n"
    "    out.position = vec4f(corner.position + place.offset, 1.0);\n"
    "    out.color = place.color;\n"
    "    return out;\n"
    "}\n";

static const char paint__gpu__wgsl[] =
    "struct Interface { @builtin(position) position: vec4f, @location(0) color: vec4f }\n"
    "@fragment fn btrc_paint(input: Interface) -> @location(0) vec4f {\n"
    "    return input.color;\n"
    "}\n";

static const BtrcGpuShaderPayload place__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, place__gpu__wgsl, sizeof place__gpu__wgsl, "btrc_place"},
};
static const BtrcGpuVertexAttribute place__gpu__attributes[] = {
    {"position", 0u, BTRC_GPU_VERTEX_FLOAT3, 0u, 0u},
    {"offset", 1u, BTRC_GPU_VERTEX_FLOAT3, 0u, 1u},
    {"color", 2u, BTRC_GPU_VERTEX_FLOAT4, 16u, 1u},
};
static const BtrcGpuVertexBufferLayout place__gpu__vertexBuffers[] = {{16u, BTRC_GPU_STEP_VERTEX}, {32u, BTRC_GPU_STEP_INSTANCE}};

static const BtrcGpuShaderDescriptor place__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_VERTEX,
    .name = "place",
    .payloads = place__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = BTRC_GPU_FEATURE_RENDER,
    .bindings = NULL,
    .bindingCount = 0u,
    .uniformSize = 0u,
    .dispatchShape = 0u,
    .workgroupSize = {0u, 0u, 0u},
    .attributes = place__gpu__attributes,
    .attributeCount = 3u,
    .vertexBufferCount = 2u,
    .vertexBuffers = place__gpu__vertexBuffers,
    .interfaceHash = 0xC0105EEDull,
    .colorTargetCount = 0u,
    .reserved = 0u,
};

static const BtrcGpuShaderPayload paint__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, paint__gpu__wgsl, sizeof paint__gpu__wgsl, "btrc_paint"},
};

static const BtrcGpuShaderDescriptor paint__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_PIXEL,
    .name = "paint",
    .payloads = paint__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = BTRC_GPU_FEATURE_RENDER,
    .bindings = NULL,
    .bindingCount = 0u,
    .uniformSize = 0u,
    .dispatchShape = 0u,
    .workgroupSize = {0u, 0u, 0u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0xC0105EEDull,
    .colorTargetCount = 1u,
    .reserved = 0u,
};

/* The canonical layout of section 2.6: a Float3 takes 16 bytes. */
struct Corner {
    float position[3];
    float padding;
};
struct Place {
    float offset[3];
    float padding;
    float color[4];
};
_Static_assert(sizeof(struct Corner) == 16 && sizeof(struct Place) == 32, "btrc GPU layout: vertex inputs");

static BtrcGpuTexture* create_target(BtrcGpuDevice* device, uint32_t format, uint32_t samples, uint32_t usage, const char* label) {
    BtrcGpuTextureDescriptor descriptor;
    memset(&descriptor, 0, sizeof(descriptor));
    descriptor.dimension = BTRC_GPU_TEXTURE_2D;
    descriptor.format = format;
    descriptor.width = SIZE;
    descriptor.height = SIZE;
    descriptor.depthOrLayers = 1u;
    descriptor.mipLevels = 1u;
    descriptor.sampleCount = samples;
    descriptor.usage = usage;
    descriptor.label = label;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    BtrcGpuTexture* texture = btrc_gpu_texture_create(device, &descriptor, &error);
    CHECK_OK(texture != NULL, error, label);
    return texture;
}

static bool pixel_is(const unsigned char* pixels, uint32_t column, unsigned char red, unsigned char green, unsigned char blue) {
    const unsigned char* pixel = pixels + (size_t)(SIZE / 2u) * SIZE * 4u + (size_t)column * 4u;
    bool matches = pixel[0] == red && pixel[1] == green && pixel[2] == blue;
    if (!matches) {
        fprintf(stderr, "column %u is %u %u %u\n", (unsigned)column, (unsigned)pixel[0], (unsigned)pixel[1], (unsigned)pixel[2]);
    }
    return matches;
}

int main(void) {
    BtrcGpuDevice* device = wgpu_test_open();
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));

    BtrcGpuTexture* color = create_target(device, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, BTRC_GPU_TEXTURE_RENDER_TARGET, "a four-sample color target is created");
    BtrcGpuTexture* depth = create_target(device, BTRC_GPU_FORMAT_DEPTH32_FLOAT, 4u, BTRC_GPU_TEXTURE_RENDER_TARGET, "a four-sample depth target is created");
    BtrcGpuTexture* resolved = create_target(device, BTRC_GPU_FORMAT_RGBA8_UNORM, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE, "a resolve target is created");

    BtrcGpuRenderPipelineDescriptor pipelineDescriptor;
    memset(&pipelineDescriptor, 0, sizeof(pipelineDescriptor));
    pipelineDescriptor.vertex = &place__gpu;
    pipelineDescriptor.pixel = &paint__gpu;
    pipelineDescriptor.colorTargetCount = 1u;
    pipelineDescriptor.colorFormats[0] = BTRC_GPU_FORMAT_RGBA8_UNORM;
    pipelineDescriptor.blend[0] = BTRC_GPU_BLEND_NONE;
    pipelineDescriptor.depthStencilFormat = BTRC_GPU_FORMAT_DEPTH32_FLOAT;
    pipelineDescriptor.depthCompare = BTRC_GPU_COMPARE_LESS;
    pipelineDescriptor.depthWrite = true;
    pipelineDescriptor.stencilFront.compare = BTRC_GPU_COMPARE_ALWAYS;
    pipelineDescriptor.stencilFront.fail = BTRC_GPU_STENCIL_KEEP;
    pipelineDescriptor.stencilFront.depthFail = BTRC_GPU_STENCIL_KEEP;
    pipelineDescriptor.stencilFront.pass = BTRC_GPU_STENCIL_KEEP;
    pipelineDescriptor.stencilBack = pipelineDescriptor.stencilFront;
    pipelineDescriptor.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST;
    pipelineDescriptor.cullMode = BTRC_GPU_CULL_BACK;
    pipelineDescriptor.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE;
    pipelineDescriptor.sampleCount = 4u;
    pipelineDescriptor.label = "instanced";
    BtrcGpuPipeline* pipeline = btrc_gpu_render_pipeline_create(device, &pipelineDescriptor, &error);
    CHECK_OK(pipeline != NULL, error, "a pipeline with depth, two vertex buffers and four samples is created");

    /* A quad over the left half of the target at depth 0.5. */
    static const struct Corner corners[4] = {{{-1.0f, -1.0f, 0.5f}, 0.0f}, {{0.0f, -1.0f, 0.5f}, 0.0f}, {{0.0f, 1.0f, 0.5f}, 0.0f}, {{-1.0f, 1.0f, 0.5f}, 0.0f}};
    static const uint16_t indices[8] = {0u, 1u, 2u, 0u, 2u, 3u, 0u, 0u};
    /* Red in place and nearest; green half a target to the right and behind
     * it; blue a whole half to the right and in front of everything. */
    static const struct Place places[3] = {
        {{0.0f, 0.0f, -0.25f}, 0.0f, {1.0f, 0.0f, 0.0f, 1.0f}},
        {{0.5f, 0.0f, 0.0f}, 0.0f, {0.0f, 1.0f, 0.0f, 1.0f}},
        {{1.0f, 0.0f, -0.4f}, 0.0f, {0.0f, 0.0f, 1.0f, 1.0f}},
    };
    static const uint32_t indirect[5] = {6u, 1u, 0u, 0u, 0u};
    BtrcGpuBuffer* cornerBuffer = wgpu_test_buffer(device, sizeof(corners), BTRC_GPU_BUFFER_VERTEX, BTRC_GPU_STORAGE_SHARED, "corners");
    BtrcGpuBuffer* placeBuffer = wgpu_test_buffer(device, sizeof(places), BTRC_GPU_BUFFER_VERTEX, BTRC_GPU_STORAGE_SHARED, "places");
    BtrcGpuBuffer* indexBuffer = wgpu_test_buffer(device, sizeof(indices), BTRC_GPU_BUFFER_INDEX, BTRC_GPU_STORAGE_SHARED, "indices");
    BtrcGpuBuffer* indirectBuffer = wgpu_test_buffer(device, sizeof(indirect), BTRC_GPU_BUFFER_INDIRECT, BTRC_GPU_STORAGE_SHARED, "indirect");
    memcpy(btrc_gpu_buffer_contents(cornerBuffer), corners, sizeof(corners));
    memcpy(btrc_gpu_buffer_contents(placeBuffer), places, sizeof(places));
    memcpy(btrc_gpu_buffer_contents(indexBuffer), indices, sizeof(indices));
    memcpy(btrc_gpu_buffer_contents(indirectBuffer), indirect, sizeof(indirect));
    btrc_gpu_buffer_did_modify(cornerBuffer, 0, sizeof(corners));
    btrc_gpu_buffer_did_modify(placeBuffer, 0, sizeof(places));
    btrc_gpu_buffer_did_modify(indexBuffer, 0, sizeof(indices));
    btrc_gpu_buffer_did_modify(indirectBuffer, 0, sizeof(indirect));
    BtrcGpuBuffer* readback = wgpu_test_buffer(device, (uint64_t)SIZE * SIZE * 4u, 0u, BTRC_GPU_STORAGE_READBACK, "pixels");

    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof(pass));
    pass.colorCount = 1u;
    pass.colors[0].texture = color;
    pass.colors[0].resolve = resolved;
    pass.colors[0].load = BTRC_GPU_LOAD_CLEAR;
    pass.colors[0].store = BTRC_GPU_STORE_KEEP;
    pass.colors[0].clear[3] = 1.0f;
    pass.depthStencil.texture = depth;
    pass.depthStencil.depthLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.depthStore = BTRC_GPU_STORE_KEEP;
    pass.depthStencil.stencilLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.stencilStore = BTRC_GPU_STORE_DISCARD;
    pass.depthStencil.clearDepth = 1.0f;

    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof(arguments));
    arguments.shaders[0] = &place__gpu;
    arguments.shaders[1] = &paint__gpu;
    BtrcGpuTextureRegion whole = wgpu_test_region(resolved, 0u, 0u, SIZE, SIZE);
    BtrcGpuTexelLayout layout = {0u, SIZE * 4u, SIZE};

    BtrcGpuBatch* batch = wgpu_test_batch(device);
    CHECK_OK(btrc_gpu_batch_render_begin(batch, &pass, &error), error, "a pass with a depth target and a resolve target begins");
    btrc_gpu_batch_set_vertex_buffer(batch, 0u, cornerBuffer, 0);
    btrc_gpu_batch_set_vertex_buffer(batch, 1u, placeBuffer, 0);
    btrc_gpu_batch_set_index_buffer(batch, indexBuffer, BTRC_GPU_INDEX_UINT16, 0);
    CHECK_OK(btrc_gpu_batch_draw_indexed(batch, pipeline, &arguments, 6u, 2u, 0u, 0, 0u, &error), error, "an indexed draw of two instances is recorded");
    btrc_gpu_batch_render_end(batch);
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "the resolve target is read back");
    wgpu_test_run(batch, "the instanced batch completes");
    const unsigned char* pixels = (const unsigned char*)btrc_gpu_buffer_contents(readback);
    CHECK(pixel_is(pixels, 2u, 255u, 0u, 0u), "the first instance is drawn in place");
    CHECK(pixel_is(pixels, 6u, 255u, 0u, 0u), "the depth test keeps the nearer instance where two overlap");
    CHECK(pixel_is(pixels, 10u, 0u, 255u, 0u), "the second instance is drawn at its offset");
    CHECK(pixel_is(pixels, 14u, 0u, 0u, 0u), "the rest of the target keeps the clear color");

    /* A second pass keeps color and depth and draws the third instance
     * through an indirect buffer: it is nearer than both. */
    pass.colors[0].load = BTRC_GPU_LOAD_KEEP;
    pass.depthStencil.depthLoad = BTRC_GPU_LOAD_KEEP;
    batch = wgpu_test_batch(device);
    CHECK_OK(btrc_gpu_batch_render_begin(batch, &pass, &error), error, "a pass that keeps color and depth begins");
    btrc_gpu_batch_set_vertex_buffer(batch, 0u, cornerBuffer, 0);
    btrc_gpu_batch_set_vertex_buffer(batch, 1u, placeBuffer, 2u * sizeof(struct Place));
    btrc_gpu_batch_set_index_buffer(batch, indexBuffer, BTRC_GPU_INDEX_UINT16, 0);
    CHECK_OK(btrc_gpu_batch_draw_indirect(batch, pipeline, &arguments, indirectBuffer, 0, 1u, 20u, true, &error), error, "an indirect indexed draw is recorded");
    btrc_gpu_batch_render_end(batch);
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "the resolve target is read back again");
    wgpu_test_run(batch, "the indirect batch completes");
    CHECK(pixel_is(pixels, 2u, 255u, 0u, 0u) && pixel_is(pixels, 6u, 255u, 0u, 0u), "the kept target still holds the first pass");
    CHECK(pixel_is(pixels, 10u, 0u, 0u, 255u) && pixel_is(pixels, 14u, 0u, 0u, 255u), "the indirect draw passes the kept depth and covers the right half");

    btrc_gpu_buffer_destroy(readback);
    btrc_gpu_buffer_destroy(indirectBuffer);
    btrc_gpu_buffer_destroy(indexBuffer);
    btrc_gpu_buffer_destroy(placeBuffer);
    btrc_gpu_buffer_destroy(cornerBuffer);
    btrc_gpu_pipeline_destroy(pipeline);
    btrc_gpu_texture_destroy(resolved);
    btrc_gpu_texture_destroy(depth);
    btrc_gpu_texture_destroy(color);
    btrc_gpu_device_close(device);
    printf("PASS: render_features\n");
    return 0;
}
