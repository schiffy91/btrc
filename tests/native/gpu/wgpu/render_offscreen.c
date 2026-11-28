/* A render pass into an RGBA8 texture through the wgpu backend: a vertex
 * entry with one `@vertex_input` buffer and a uniform block, a pixel entry
 * with a uniform block of its own, a draw, and the pixels read back through
 * a texture-to-buffer copy. The quad covers the target's top-left quarter,
 * which also pins the conventions of section 2.8: clip-space y up, texel
 * rows counted from the top. */
#include "wgpu_test.h"

#define SIZE 64u

static const char place__gpu__wgsl[] =
    "struct Uniforms { shift: vec2f }\n"
    "struct Corner { @location(0) position: vec2f }\n"
    "struct Interface { @builtin(position) position: vec4f, @location(0) shade: f32 }\n"
    "@group(0) @binding(0) var<storage, read> uniforms: Uniforms;\n"
    "@vertex fn btrc_place(corner: Corner) -> Interface {\n"
    "    var out: Interface;\n"
    "    out.position = vec4f(corner.position + uniforms.shift, 0.0, 1.0);\n"
    "    out.shade = 1.0;\n"
    "    return out;\n"
    "}\n";

static const char tint__gpu__wgsl[] =
    "struct Uniforms { color: vec4f }\n"
    "struct Interface { @builtin(position) position: vec4f, @location(0) shade: f32 }\n"
    "@group(1) @binding(0) var<storage, read> uniforms: Uniforms;\n"
    "@fragment fn btrc_tint(input: Interface) -> @location(0) vec4f {\n"
    "    return uniforms.color * input.shade;\n"
    "}\n";

static const BtrcGpuShaderPayload place__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, place__gpu__wgsl, sizeof place__gpu__wgsl, "btrc_place"},
};
static const BtrcGpuBindingDescriptor place__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 16u},
};
static const BtrcGpuVertexAttribute place__gpu__attributes[] = {{"position", 0u, BTRC_GPU_VERTEX_FLOAT2, 0u, 0u}};
static const BtrcGpuVertexBufferLayout place__gpu__vertexBuffers[] = {{8u, BTRC_GPU_STEP_VERTEX}};

static const BtrcGpuShaderDescriptor place__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_VERTEX,
    .name = "place",
    .payloads = place__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = BTRC_GPU_FEATURE_RENDER,
    .bindings = place__gpu__bindings,
    .bindingCount = 1u,
    .uniformSize = 16u,
    .dispatchShape = 0u,
    .workgroupSize = {0u, 0u, 0u},
    .attributes = place__gpu__attributes,
    .attributeCount = 1u,
    .vertexBufferCount = 1u,
    .vertexBuffers = place__gpu__vertexBuffers,
    .interfaceHash = 0x51A7E5EEDull,
    .colorTargetCount = 0u,
    .reserved = 0u,
};

static const BtrcGpuShaderPayload tint__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, tint__gpu__wgsl, sizeof tint__gpu__wgsl, "btrc_tint"},
};
static const BtrcGpuBindingDescriptor tint__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 16u},
};

static const BtrcGpuShaderDescriptor tint__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_PIXEL,
    .name = "tint",
    .payloads = tint__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = BTRC_GPU_FEATURE_RENDER,
    .bindings = tint__gpu__bindings,
    .bindingCount = 1u,
    .uniformSize = 16u,
    .dispatchShape = 0u,
    .workgroupSize = {0u, 0u, 0u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0x51A7E5EEDull,
    .colorTargetCount = 1u,
    .reserved = 0u,
};

struct place__gpu__GpuUniforms {
    float shift[2];
    float padding[2];
};
struct tint__gpu__GpuUniforms {
    float color[4];
};
_Static_assert(sizeof(struct place__gpu__GpuUniforms) == 16, "btrc GPU layout: place__gpu__GpuUniforms size");
_Static_assert(sizeof(struct tint__gpu__GpuUniforms) == 16, "btrc GPU layout: tint__gpu__GpuUniforms size");

static bool pixel_is(const unsigned char* pixels, uint32_t stride, uint32_t column, uint32_t row, unsigned char red, unsigned char green, unsigned char blue) {
    const unsigned char* pixel = pixels + (size_t)row * stride + (size_t)column * 4u;
    /* One step of rounding either way is the driver's to choose. */
    bool matches = abs((int)pixel[0] - (int)red) <= 1 && abs((int)pixel[1] - (int)green) <= 1 && abs((int)pixel[2] - (int)blue) <= 1 && pixel[3] == 255u;
    if (!matches) {
        fprintf(stderr, "pixel (%u, %u) is %u %u %u %u\n", (unsigned)column, (unsigned)row, (unsigned)pixel[0], (unsigned)pixel[1], (unsigned)pixel[2], (unsigned)pixel[3]);
    }
    return matches;
}

int main(void) {
    BtrcGpuDevice* device = wgpu_test_open();
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));

    BtrcGpuTexture* target = wgpu_test_texture(device, SIZE, SIZE, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE, "target");

    BtrcGpuRenderPipelineDescriptor pipelineDescriptor;
    memset(&pipelineDescriptor, 0, sizeof(pipelineDescriptor));
    pipelineDescriptor.vertex = &place__gpu;
    pipelineDescriptor.pixel = &tint__gpu;
    pipelineDescriptor.colorTargetCount = 1u;
    pipelineDescriptor.colorFormats[0] = BTRC_GPU_FORMAT_RGBA8_UNORM;
    pipelineDescriptor.blend[0] = BTRC_GPU_BLEND_NONE;
    pipelineDescriptor.depthStencilFormat = BTRC_GPU_FORMAT_UNDEFINED;
    pipelineDescriptor.depthCompare = BTRC_GPU_COMPARE_ALWAYS;
    pipelineDescriptor.stencilFront.compare = BTRC_GPU_COMPARE_ALWAYS;
    pipelineDescriptor.stencilFront.fail = BTRC_GPU_STENCIL_KEEP;
    pipelineDescriptor.stencilFront.depthFail = BTRC_GPU_STENCIL_KEEP;
    pipelineDescriptor.stencilFront.pass = BTRC_GPU_STENCIL_KEEP;
    pipelineDescriptor.stencilBack = pipelineDescriptor.stencilFront;
    pipelineDescriptor.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST;
    pipelineDescriptor.cullMode = BTRC_GPU_CULL_BACK;
    pipelineDescriptor.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE;
    pipelineDescriptor.sampleCount = 1u;
    pipelineDescriptor.label = "quarter";
    BtrcGpuPipeline* pipeline = btrc_gpu_render_pipeline_create(device, &pipelineDescriptor, &error);
    CHECK_OK(pipeline != NULL, error, "the render pipeline is created from two WGSL payloads");

    /* Two counter-clockwise triangles one unit left of the top-left quarter;
     * the vertex stage's uniform shifts them into it. */
    static const float corners[12] = {-2.0f, 0.0f, -1.0f, 0.0f, -1.0f, 1.0f, -2.0f, 0.0f, -1.0f, 1.0f, -2.0f, 1.0f};
    BtrcGpuBuffer* vertices = wgpu_test_buffer(device, sizeof(corners), BTRC_GPU_BUFFER_VERTEX, BTRC_GPU_STORAGE_SHARED, "corners");
    memcpy(btrc_gpu_buffer_contents(vertices), corners, sizeof(corners));
    btrc_gpu_buffer_did_modify(vertices, 0, sizeof(corners));

    const uint32_t stride = SIZE * 4u;
    BtrcGpuBuffer* readback = wgpu_test_buffer(device, (uint64_t)stride * SIZE, 0u, BTRC_GPU_STORAGE_READBACK, "pixels");
    /* A second readback with rows 120 bytes apart, which is not a stride
     * wgpu copies with directly. */
    const uint32_t narrowWidth = 30u;
    const uint32_t narrowRows = 4u;
    const uint32_t narrowStride = narrowWidth * 4u;
    BtrcGpuBuffer* narrow = wgpu_test_buffer(device, (uint64_t)narrowStride * narrowRows, 0u, BTRC_GPU_STORAGE_READBACK, "narrow pixels");

    BtrcGpuBatch* batch = wgpu_test_batch(device);
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof(pass));
    pass.colorCount = 1u;
    pass.colors[0].texture = target;
    pass.colors[0].load = BTRC_GPU_LOAD_CLEAR;
    pass.colors[0].store = BTRC_GPU_STORE_KEEP;
    pass.colors[0].clear[0] = 0.0f;
    pass.colors[0].clear[1] = 0.0f;
    pass.colors[0].clear[2] = 1.0f;
    pass.colors[0].clear[3] = 1.0f;
    pass.depthStencil.depthLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.depthStore = BTRC_GPU_STORE_DISCARD;
    pass.depthStencil.stencilLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.stencilStore = BTRC_GPU_STORE_DISCARD;
    CHECK_OK(btrc_gpu_batch_render_begin(batch, &pass, &error), error, "a render pass begins on the texture");
    btrc_gpu_batch_set_vertex_buffer(batch, 0u, vertices, 0);

    struct place__gpu__GpuUniforms placeUniforms = {{1.0f, 0.0f}, {0.0f, 0.0f}};
    struct tint__gpu__GpuUniforms tintUniforms = {{1.0f, 0.5f, 0.25f, 1.0f}};
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof(arguments));
    arguments.shaders[0] = &place__gpu;
    arguments.shaders[1] = &tint__gpu;
    arguments.uniforms[0] = &placeUniforms;
    arguments.uniforms[1] = &tintUniforms;
    CHECK_OK(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error), error, "a draw with both stages' uniform blocks is recorded");
    btrc_gpu_batch_render_end(batch);

    BtrcGpuTextureRegion whole = wgpu_test_region(target, 0u, 0u, SIZE, SIZE);
    BtrcGpuTexelLayout layout = {0u, stride, SIZE};
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "the target is copied to a READBACK buffer");
    BtrcGpuTextureRegion part = wgpu_test_region(target, 17u, 30u, narrowWidth, narrowRows);
    BtrcGpuTexelLayout narrowLayout = {0u, narrowStride, narrowRows};
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &part, narrow, &narrowLayout, &error), error, "a region is copied with a row stride of 120 bytes");
    wgpu_test_run(batch, "the render batch completes");

    const unsigned char* pixels = (const unsigned char*)btrc_gpu_buffer_contents(readback);
    CHECK(pixel_is(pixels, stride, 16u, 16u, 255u, 128u, 64u), "the quad is drawn with the pixel stage's uniform color");
    CHECK(pixel_is(pixels, stride, 48u, 16u, 0u, 0u, 255u), "the top-right quarter keeps the clear color");
    CHECK(pixel_is(pixels, stride, 16u, 48u, 0u, 0u, 255u), "the bottom-left quarter keeps the clear color");
    CHECK(pixel_is(pixels, stride, 31u, 31u, 255u, 128u, 64u) && pixel_is(pixels, stride, 32u, 32u, 0u, 0u, 255u), "the quad ends at the target's center");

    /* The region starts at column 17, row 30: its rows 0 and 1 cross the
     * quad's right edge at column 32, rows 2 and 3 lie below the quad. */
    const unsigned char* narrowPixels = (const unsigned char*)btrc_gpu_buffer_contents(narrow);
    CHECK(pixel_is(narrowPixels, narrowStride, 0u, 0u, 255u, 128u, 64u) && pixel_is(narrowPixels, narrowStride, 14u, 1u, 255u, 128u, 64u), "the narrow readback holds the quad's texels");
    CHECK(pixel_is(narrowPixels, narrowStride, 15u, 1u, 0u, 0u, 255u) && pixel_is(narrowPixels, narrowStride, 0u, 2u, 0u, 0u, 255u) && pixel_is(narrowPixels, narrowStride, 29u, 3u, 0u, 0u, 255u), "the narrow readback holds the clear color around the quad");

    /* A second pass that keeps the target: its content survives. */
    batch = wgpu_test_batch(device);
    pass.colors[0].load = BTRC_GPU_LOAD_KEEP;
    CHECK_OK(btrc_gpu_batch_render_begin(batch, &pass, &error), error, "a render pass that keeps its target begins");
    btrc_gpu_batch_set_scissor(batch, 40u, 40u, 8u, 8u);
    btrc_gpu_batch_set_viewport(batch, 0.0f, 0.0f, (float)SIZE, (float)SIZE, 0.0f, 1.0f);
    btrc_gpu_batch_set_vertex_buffer(batch, 0u, vertices, 0);
    placeUniforms.shift[0] = 2.0f;
    placeUniforms.shift[1] = -1.0f; /* the bottom-right quarter, cut by the scissor */
    tintUniforms.color[0] = 0.0f;
    tintUniforms.color[1] = 1.0f;
    tintUniforms.color[2] = 0.0f;
    CHECK_OK(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error), error, "a scissored draw is recorded");
    btrc_gpu_batch_render_end(batch);
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "the target is read back again");
    wgpu_test_run(batch, "the second render batch completes");
    CHECK(pixel_is(pixels, stride, 16u, 16u, 255u, 128u, 64u), "a kept target still holds the first pass");
    CHECK(pixel_is(pixels, stride, 44u, 44u, 0u, 255u, 0u) && pixel_is(pixels, stride, 52u, 52u, 0u, 0u, 255u), "the scissor bounds the second draw");

    btrc_gpu_buffer_destroy(narrow);
    btrc_gpu_buffer_destroy(readback);
    btrc_gpu_buffer_destroy(vertices);
    btrc_gpu_pipeline_destroy(pipeline);
    btrc_gpu_texture_destroy(target);
    btrc_gpu_device_close(device);
    printf("PASS: render_offscreen\n");
    return 0;
}
