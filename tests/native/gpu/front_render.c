/* Textures, samplers, render passes, draws and surfaces through the front:
 * what it rejects, what it forwards, and how a surface frame lives. */
#include "front_test.h"

static void test_textures_and_samplers(BtrcGpuDevice* device) {
    BtrcGpuTextureDescriptor descriptor = front_texture_descriptor(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 64u, 32u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuTextureDescriptor bad;
    BtrcGpuSamplerDescriptor sampler = {BTRC_GPU_FILTER_LINEAR, BTRC_GPU_FILTER_LINEAR, BTRC_GPU_FILTER_NEAREST, BTRC_GPU_ADDRESS_REPEAT, BTRC_GPU_ADDRESS_REPEAT, BTRC_GPU_ADDRESS_REPEAT, 1u, 0u};
    BtrcGpuSamplerDescriptor badSampler;
    BtrcGpuTexture* texture = NULL;
    BtrcGpuSampler* made = NULL;
#define REJECT_TEXTURE(change, text) \
    bad = descriptor; \
    change; \
    REJECTED(btrc_gpu_texture_create(device, &bad, &error_) != NULL, text)
    REJECT_TEXTURE(bad.width = 0u, "test texture");
    REJECT_TEXTURE(bad.width = 16385u, "between 1 and 16384");
    REJECT_TEXTURE(bad.format = BTRC_GPU_FORMAT_UNDEFINED, "format 0");
    REJECT_TEXTURE(bad.dimension = 4u, "dimension 4");
    REJECT_TEXTURE(bad.depthOrLayers = 2u, "layers or slices");
    REJECT_TEXTURE(bad.mipLevels = 8u, "allows 1 to 7");
    REJECT_TEXTURE(bad.mipLevels = 0u, "mip levels");
    REJECT_TEXTURE(bad.usage = 0u, "usage");
    REJECT_TEXTURE(bad.usage = 1u << 7, "usage");
    REJECT_TEXTURE(bad.sampleCount = 3u, "samples");
    REJECT_TEXTURE(bad.sampleCount = 4u, "multisampled");
    REJECT_TEXTURE((bad.format = BTRC_GPU_FORMAT_DEPTH32_FLOAT, bad.usage = BTRC_GPU_TEXTURE_STORAGE), "depth GPU texture");
    REJECT_TEXTURE((bad.dimension = BTRC_GPU_TEXTURE_2D_ARRAY, bad.depthOrLayers = 4096u), "layers or slices");
    REJECT_TEXTURE((bad.dimension = BTRC_GPU_TEXTURE_3D, bad.width = 4096u), "between 1 and 2048");
#undef REJECT_TEXTURE
    REJECTED(btrc_gpu_texture_create(device, NULL, &error_) != NULL, "descriptor");
    descriptor.mipLevels = 7u;
    ACCEPTED((texture = btrc_gpu_texture_create(device, &descriptor, &error_)) != NULL);
    btrc_gpu_texture_destroy(texture);

    badSampler = sampler;
    badSampler.magFilter = 3u;
    REJECTED(btrc_gpu_sampler_create(device, &badSampler, &error_) != NULL, "filter");
    badSampler = sampler;
    badSampler.addressW = 0u;
    REJECTED(btrc_gpu_sampler_create(device, &badSampler, &error_) != NULL, "address mode");
    badSampler = sampler;
    badSampler.maxAnisotropy = 0u;
    REJECTED(btrc_gpu_sampler_create(device, &badSampler, &error_) != NULL, "anisotropy");
    ACCEPTED((made = btrc_gpu_sampler_create(device, &sampler, &error_)) != NULL);
    btrc_gpu_sampler_destroy(made);
    btrc_gpu_sampler_destroy(NULL);
    printf("PASS textures and samplers\n");
}

static BtrcGpuRenderPassDescriptor pass_on(BtrcGpuTexture* color, BtrcGpuTexture* depth) {
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof pass);
    if (color != NULL) {
        pass.colorCount = 1u;
        pass.colors[0].texture = color;
        pass.colors[0].load = BTRC_GPU_LOAD_CLEAR;
        pass.colors[0].store = BTRC_GPU_STORE_KEEP;
    }
    if (depth != NULL) {
        pass.depthStencil.texture = depth;
        pass.depthStencil.depthLoad = BTRC_GPU_LOAD_CLEAR;
        pass.depthStencil.depthStore = BTRC_GPU_STORE_DISCARD;
        pass.depthStencil.stencilLoad = BTRC_GPU_LOAD_DISCARD;
        pass.depthStencil.stencilStore = BTRC_GPU_STORE_DISCARD;
        pass.depthStencil.clearDepth = 1.0f;
    }
    return pass;
}

static void test_render_passes(BtrcGpuDevice* device) {
    uint32_t target = BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE;
    BtrcGpuTexture* color = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 4u, 1u, target);
    BtrcGpuTexture* bgra = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_BGRA8_UNORM, 4u, 4u, 1u, target);
    BtrcGpuTexture* larger = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 1u, target);
    BtrcGpuTexture* layers = front_new_texture(device, BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 4u, 3u, target);
    BtrcGpuTexture* depth = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_DEPTH32_FLOAT, 4u, 4u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* sampled = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 4u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuTextureDescriptor multisampled = front_texture_descriptor(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 4u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* msaa;
    BtrcGpuBuffer* readback = front_new_buffer(device, 4u * 4u * 4u * 2u, 0u, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch = front_new_batch(device);
    BtrcGpuRenderPassDescriptor pass;
    BtrcGpuTextureRegion region;
    BtrcGpuTexelLayout layout = {0u, 16u, 4u};
    BtrcGpuError error;
    unsigned char* pixels;
    multisampled.sampleCount = 4u;
    msaa = btrc_gpu_texture_create(device, &multisampled, &error);
    CHECK(msaa != NULL);

    pass = pass_on(NULL, NULL);
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "at least one attachment");
    pass = pass_on(sampled, NULL);
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "must be a render target");
    pass = pass_on(depth, NULL);
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "color attachment");
    pass = pass_on(color, color);
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "depth attachment");
    pass = pass_on(layers, NULL);
    pass.colors[0].layer = 3u;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "layer 3");
    pass = pass_on(color, NULL);
    pass.colors[0].mipLevel = 1u;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "mip level 1");
    pass = pass_on(color, NULL);
    pass.colors[0].load = 0u;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "load or store action");
    pass = pass_on(color, NULL);
    pass.colorCount = 2u;
    pass.colors[1] = pass.colors[0];
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "one texture twice");
    pass.colors[1].texture = larger;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "differ in size or sample count");
    pass.colors[1].texture = msaa;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "differ in size or sample count");
    pass.colorCount = 9u;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "at most 8 colors");
    /* A resolve target is the single-sample twin of a multisampled one. */
    pass = pass_on(color, NULL);
    pass.colors[0].resolve = bgra;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "single-sample twin");
    pass = pass_on(msaa, NULL);
    pass.colors[0].resolve = bgra;
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "single-sample twin");
    pass.colors[0].resolve = color;
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    btrc_gpu_batch_render_end(batch);

    /* Two color targets and depth; the clears are visible after the batch. */
    pass = pass_on(color, depth);
    pass.colorCount = 2u;
    pass.colors[0].clear[0] = 1.0f;
    pass.colors[0].clear[3] = 1.0f;
    pass.colors[1] = pass.colors[0];
    pass.colors[1].texture = bgra;
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    btrc_gpu_batch_render_end(batch);
    /* Ending a pass twice is harmless. */
    btrc_gpu_batch_render_end(batch);
    CHECK(btrc_gpu_fake_call_count("batch_render_end") == 2u);
    memset(&region, 0, sizeof region);
    region.texture = color;
    region.width = 4u;
    region.height = 4u;
    region.depth = 1u;
    ACCEPTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &region, readback, &layout, &error_));
    region.texture = bgra;
    layout.offset = 64u;
    ACCEPTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &region, readback, &layout, &error_));
    CHECK(front_run_batch(batch));
    pixels = (unsigned char*)btrc_gpu_buffer_contents(readback);
    /* Red, as RGBA and as BGRA. */
    CHECK(pixels[0] == 255u && pixels[1] == 0u && pixels[2] == 0u && pixels[3] == 255u);
    CHECK(pixels[64] == 0u && pixels[66] == 255u && pixels[67] == 255u && pixels[127] == 255u);

    /* A batch submitted with its pass open fails, and is consumed. */
    batch = front_new_batch(device);
    pass = pass_on(color, NULL);
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    memset(&error, 0, sizeof error);
    CHECK(btrc_gpu_batch_submit(batch, &error) == NULL);
    CHECK(error.status == BTRC_GPU_INVALID_ARGUMENT && strstr(error.message, "still open") != NULL);
    CHECK(btrc_gpu_fake_call_count("batch_discard") == 1u);

    btrc_gpu_buffer_destroy(readback);
    btrc_gpu_texture_destroy(color);
    btrc_gpu_texture_destroy(bgra);
    btrc_gpu_texture_destroy(larger);
    btrc_gpu_texture_destroy(layers);
    btrc_gpu_texture_destroy(depth);
    btrc_gpu_texture_destroy(sampled);
    btrc_gpu_texture_destroy(msaa);
    printf("PASS render passes\n");
}

/* A vertex stage with a uniform block, one vertex buffer and a buffer whose
 * length it reads; a pixel stage that samples a texture. */
typedef struct Corner {
    float position[4];
} Corner;

static const BtrcGpuBindingDescriptor vertex_bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 16u},
    {"instances", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, 0u, 8u},
};

static const BtrcGpuBindingDescriptor pixel_bindings[] = {
    {"atlas", 0u, BTRC_GPU_BINDING_SAMPLED_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
};

static const BtrcGpuVertexAttribute attributes[] = {{"position", 0u, BTRC_GPU_VERTEX_FLOAT4, 0u, 0u}};
static const BtrcGpuVertexBufferLayout vertex_buffers[] = {{sizeof(Corner), BTRC_GPU_STEP_VERTEX}};

static void test_draws(BtrcGpuDevice* device) {
    static BtrcGpuShaderDescriptor vertex;
    static BtrcGpuShaderDescriptor pixel;
    BtrcGpuTexture* target = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 64u, 32u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* atlas = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuBuffer* instances = front_new_buffer(device, 80u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* corners = front_new_buffer(device, 6u * sizeof(Corner), BTRC_GPU_BUFFER_VERTEX, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* indices = front_new_buffer(device, 12u, BTRC_GPU_BUFFER_INDEX, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* draws = front_new_buffer(device, 80u, BTRC_GPU_BUFFER_INDIRECT, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuRenderPipelineDescriptor state;
    BtrcGpuPipeline* pipeline = NULL;
    BtrcGpuRenderPassDescriptor pass = pass_on(target, NULL);
    BtrcGpuBoundResource resources[2];
    unsigned char uniforms[16];
    BtrcGpuArguments arguments;
    BtrcGpuBatch* batch = front_new_batch(device);
    BtrcGpuError error;
    vertex = front_shader(BTRC_GPU_STAGE_VERTEX, "place", vertex_bindings, 2u, 16u);
    pixel = front_shader(BTRC_GPU_STAGE_PIXEL, "shade", pixel_bindings, 1u, 0u);
    static const uint32_t type[] = {BTRC_GPU_SPECIALIZE_U32};
    uint64_t vertexValue = 3u, pixelValue = 5u;
    uint32_t variants = btrc_gpu_fake_call_count("render_pipeline_create");
    vertex.specializationTypes = pixel.specializationTypes = type;
    vertex.specializationCount = pixel.specializationCount = 1u;
    vertex.attributes = attributes;
    vertex.attributeCount = 1u;
    vertex.vertexBuffers = vertex_buffers;
    vertex.vertexBufferCount = 1u;
    memset(&state, 0, sizeof state);
    state.vertex = &vertex;
    state.pixel = &pixel;
    state.colorTargetCount = 1u;
    state.colorFormats[0] = BTRC_GPU_FORMAT_RGBA8_UNORM;
    state.blend[0] = BTRC_GPU_BLEND_PREMULTIPLIED;
    state.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST;
    state.cullMode = BTRC_GPU_CULL_BACK;
    state.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE;
    state.sampleCount = 1u;
    ACCEPTED((pipeline = btrc_gpu_render_pipeline_create(device, &state, &error_)) != NULL);
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == variants);
    memset(uniforms, 0xEE, sizeof uniforms);
    resources[0] = front_bound_buffer(1u, BTRC_GPU_STAGE_VERTEX, instances);
    resources[1] = front_bound_texture(0u, BTRC_GPU_STAGE_PIXEL, atlas);
    arguments = front_arguments(&vertex, &pixel, uniforms, NULL, resources, 2u);
    arguments.specializationCount[0] = arguments.specializationCount[1] = 1u;
    arguments.specializationValues[0] = &vertexValue;
    arguments.specializationValues[1] = &pixelValue;

    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    /* Every vertex buffer the vertex shader reads must be set. */
    REJECTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error_), "'place' reads 1 vertex buffers");
    btrc_gpu_batch_set_vertex_buffer(batch, 0u, corners, 0u);
    REJECTED(btrc_gpu_batch_draw_indexed(batch, pipeline, &arguments, 6u, 1u, 0u, 0, 0u, &error_), "without an index buffer");
    btrc_gpu_batch_set_index_buffer(batch, indices, BTRC_GPU_INDEX_UINT16, 0u);
    btrc_gpu_batch_set_viewport(batch, 0.0f, 0.0f, 64.0f, 32.0f, 0.0f, 1.0f);
    btrc_gpu_batch_set_scissor(batch, 8u, 8u, 16u, 16u);
    btrc_gpu_batch_set_stencil_reference(batch, 3u);
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 10u, 0u, 0u, &error_));
    /* The vertex stage's length word is written like a compute stage's, and
     * a draw has no dispatch header. */
    CHECK(front_word(uniforms, 0u) == 10u && uniforms[4] == 0xEE);
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == variants + 1u);
    pixelValue = 7u;
    ACCEPTED(btrc_gpu_batch_draw_indexed(batch, pipeline, &arguments, 6u, 1u, 0u, 0, 0u, &error_));
    vertexValue = 5u;
    ACCEPTED(btrc_gpu_batch_draw_indirect(batch, pipeline, &arguments, draws, 0u, 4u, 20u, true, &error_));
    vertexValue = 3u; pixelValue = 5u;
    ACCEPTED(btrc_gpu_batch_draw_indirect(batch, pipeline, &arguments, draws, 16u, 4u, 16u, false, &error_));
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == variants + 3u);
    REJECTED(btrc_gpu_batch_draw_indirect(batch, pipeline, &arguments, draws, 0u, 5u, 20u, true, &error_), "do not fit");
    REJECTED(btrc_gpu_batch_draw_indirect(batch, pipeline, &arguments, draws, 0u, 1u, 12u, false, &error_), "do not fit");
    REJECTED(btrc_gpu_batch_draw_indirect(batch, pipeline, &arguments, corners, 0u, 1u, 16u, false, &error_), "indirect usage");
    /* A draw of nothing is checked and dropped. */
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 0u, 1u, 0u, 0u, &error_));
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 0u, 0u, 0u, &error_));
    CHECK(btrc_gpu_fake_call_count("batch_draw") == 1u && btrc_gpu_fake_call_count("batch_draw_indexed") == 1u && btrc_gpu_fake_call_count("batch_draw_indirect") == 2u);
    CHECK(btrc_gpu_fake_call_count("batch_set_viewport") == 1u && btrc_gpu_fake_call_count("batch_set_scissor") == 1u && btrc_gpu_fake_call_count("batch_set_stencil_reference") == 1u);
    /* A draw's resources are checked like a dispatch's. */
    arguments.resourceCount = 1u;
    REJECTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error_), "nothing is bound to parameter 'atlas'");
    arguments.resourceCount = 2u;
    REJECTED(btrc_gpu_batch_draw(batch, NULL, &arguments, 6u, 1u, 0u, 0u, &error_), "render pipeline");
    btrc_gpu_batch_render_end(batch);

    /* A new pass forgets the buffers of the last one. */
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    REJECTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error_), "vertex buffers");
    /* A rejected setter is reported by the next draw and by submit. */
    btrc_gpu_batch_set_vertex_buffer(batch, 0u, corners, 0u);
    btrc_gpu_batch_set_scissor(batch, 60u, 0u, 16u, 16u);
    CHECK(btrc_gpu_fake_call_count("batch_set_scissor") == 1u);
    REJECTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error_), "scissor rectangle of 16 x 16 at (60, 0)");
    btrc_gpu_batch_render_end(batch);
    memset(&error, 0, sizeof error);
    CHECK(btrc_gpu_batch_submit(batch, &error) == NULL);
    CHECK(error.status == BTRC_GPU_INVALID_ARGUMENT && strstr(error.message, "scissor") != NULL);

    batch = front_new_batch(device);
    btrc_gpu_batch_set_viewport(batch, 0.0f, 0.0f, 1.0f, 1.0f, 0.0f, 1.0f);
    memset(&error, 0, sizeof error);
    CHECK(btrc_gpu_batch_submit(batch, &error) == NULL && strstr(error.message, "outside a render pass") != NULL);
    batch = front_new_batch(device);
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    btrc_gpu_batch_set_viewport(batch, 0.0f, 0.0f, 128.0f, 32.0f, 0.0f, 1.0f);
    btrc_gpu_batch_set_vertex_buffer(batch, 8u, corners, 0u);
    btrc_gpu_batch_set_index_buffer(batch, corners, BTRC_GPU_INDEX_UINT32, 0u);
    REJECTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &error_), "viewport");
    btrc_gpu_batch_discard(batch);
    CHECK(btrc_gpu_fake_call_count("batch_set_viewport") == 1u && btrc_gpu_fake_call_count("batch_set_vertex_buffer") == 2u && btrc_gpu_fake_call_count("batch_set_index_buffer") == 1u);

    btrc_gpu_pipeline_destroy(pipeline);
    btrc_gpu_pipeline_destroy(NULL);
    btrc_gpu_buffer_destroy(draws);
    btrc_gpu_buffer_destroy(indices);
    btrc_gpu_buffer_destroy(corners);
    btrc_gpu_buffer_destroy(instances);
    btrc_gpu_texture_destroy(atlas);
    btrc_gpu_texture_destroy(target);
    printf("PASS draws\n");
}

static void test_surfaces(BtrcGpuDevice* device) {
    int window = 0;
    BtrcGpuSurfaceSource source = {BTRC_GPU_SURFACE_METAL_LAYER, 0u, &window, NULL};
    BtrcGpuSurfaceSource empty = {BTRC_GPU_SURFACE_WAYLAND, 0u, NULL, NULL};
    BtrcGpuSurfaceConfiguration configuration = {.width = 320u, .height = 200u, .format = BTRC_GPU_FORMAT_UNDEFINED, .presentMode = BTRC_GPU_PRESENT_VSYNC, .colorSpace = BTRC_GPU_COLOR_SPACE_DEFAULT};
    BtrcGpuSurfaceConfiguration bad;
    BtrcGpuSurface* surface = NULL;
    BtrcGpuSurfaceFrame frame;
    BtrcGpuSurfaceFrame next;
    BtrcGpuTextureDescriptor described;
    BtrcGpuRenderPassDescriptor pass;
    BtrcGpuTextureRegion region;
    BtrcGpuTexelLayout layout = {0u, 320u * 4u, 200u};
    BtrcGpuBuffer* readback = front_new_buffer(device, 320u * 200u * 4u, 0u, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch;
    memset(&frame, 0, sizeof frame);
    memset(&next, 0, sizeof next);
    REJECTED(btrc_gpu_surface_create(device, &empty, &error_) != NULL, "native object");
    REJECTED(btrc_gpu_surface_create(device, NULL, &error_) != NULL, "surface source");
    ACCEPTED((surface = btrc_gpu_surface_create(device, &source, &error_)) != NULL);
    REJECTED(btrc_gpu_surface_acquire(surface, &frame, &error_), "not configured");
    bad = configuration;
    bad.width = 0u;
    REJECTED(btrc_gpu_surface_configure(surface, &bad, &error_), "0 x 200");
    bad = configuration;
    bad.format = BTRC_GPU_FORMAT_DEPTH32_FLOAT;
    REJECTED(btrc_gpu_surface_configure(surface, &bad, &error_), "format 17");
    bad = configuration;
    bad.presentMode = 0u;
    REJECTED(btrc_gpu_surface_configure(surface, &bad, &error_), "present mode 0");
    ACCEPTED(btrc_gpu_surface_configure(surface, &configuration, &error_));

    /* The frame is an ordinary render target of the surface's size. */
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    CHECK(frame.texture != NULL && frame.width == 320u && frame.height == 200u && frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM);
    btrc_gpu_texture_describe(frame.texture, &described);
    CHECK(described.width == 320u && described.format == BTRC_GPU_FORMAT_BGRA8_UNORM && described.usage == BTRC_GPU_TEXTURE_RENDER_TARGET);
    REJECTED(btrc_gpu_surface_acquire(surface, &next, &error_), "neither presented nor discarded");
    batch = front_new_batch(device);
    pass = pass_on(frame.texture, NULL);
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    REJECTED(btrc_gpu_batch_present(batch, surface, &error_), "inside a render pass");
    btrc_gpu_batch_render_end(batch);
    /* Not configured as readable, so the frame is not a copy source. */
    memset(&region, 0, sizeof region);
    region.texture = frame.texture;
    region.width = 320u;
    region.height = 200u;
    region.depth = 1u;
    REJECTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &region, readback, &layout, &error_), "copy-source usage");
    ACCEPTED(btrc_gpu_batch_present(batch, surface, &error_));
    /* Presenting ends the frame: it cannot be named again or presented twice. */
    REJECTED(btrc_gpu_batch_render_begin(batch, &pass, &error_), "already presented");
    REJECTED(btrc_gpu_batch_present(batch, surface, &error_), "no acquired frame");
    CHECK(front_run_batch(batch));
    /* Destroying a frame's texture is the surface's business. */
    btrc_gpu_texture_destroy(frame.texture);

    /* A readable configuration makes the next frame a copy source. */
    configuration.readable = true;
    configuration.extendedRange = true;
    ACCEPTED(btrc_gpu_surface_configure(surface, &configuration, &error_));
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    CHECK(frame.format == BTRC_GPU_FORMAT_RGBA16_FLOAT && frame.extendedRange);
    btrc_gpu_texture_describe(frame.texture, &described);
    CHECK(described.usage == (BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE));
    /* A frame that is not presented goes back to the backend once. */
    btrc_gpu_surface_discard(surface);
    btrc_gpu_surface_discard(surface);
    CHECK(btrc_gpu_fake_call_count("surface_discard") == 1u);
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    /* Reconfiguring, like destroying, gives back an outstanding frame. */
    ACCEPTED(btrc_gpu_surface_configure(surface, &configuration, &error_));
    CHECK(btrc_gpu_fake_call_count("surface_discard") == 2u);
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    btrc_gpu_surface_destroy(surface);
    CHECK(btrc_gpu_fake_call_count("surface_discard") == 3u && btrc_gpu_fake_call_count("surface_destroy") == 1u);
    btrc_gpu_surface_destroy(NULL);
    btrc_gpu_buffer_destroy(readback);
    printf("PASS surfaces\n");
}

/* Color spaces: the front validates the space and bounds the capability
 * mask; whether the display presents a space is the backend's answer. */
static void test_surface_color_spaces(BtrcGpuDevice* device) {
    int window = 0;
    BtrcGpuSurfaceSource source = {BTRC_GPU_SURFACE_METAL_LAYER, 0u, &window, NULL};
    BtrcGpuSurfaceConfiguration configuration = {.width = 320u, .height = 200u, .format = BTRC_GPU_FORMAT_UNDEFINED, .presentMode = BTRC_GPU_PRESENT_VSYNC, .colorSpace = BTRC_GPU_COLOR_SPACE_DEFAULT};
    BtrcGpuSurfaceConfiguration bad;
    BtrcGpuSurfaceCapabilities capabilities;
    BtrcGpuSurfaceFrame frame;
    BtrcGpuError refused;
    BtrcGpuSurface* surface = NULL;
    const uint32_t standard = (1u << BTRC_GPU_COLOR_SPACE_DEFAULT) | (1u << BTRC_GPU_COLOR_SPACE_SRGB);
    memset(&frame, 0, sizeof frame);
    memset(&capabilities, 0, sizeof capabilities);
    ACCEPTED((surface = btrc_gpu_surface_create(device, &source, &error_)) != NULL);
    bad = configuration;
    bad.colorSpace = BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16 + 1u;
    REJECTED(btrc_gpu_surface_configure(surface, &bad, &error_), "color space 5");
    /* A named space selects the range by itself. */
    bad = configuration;
    bad.colorSpace = BTRC_GPU_COLOR_SPACE_SRGB;
    bad.extendedRange = true;
    REJECTED(btrc_gpu_surface_configure(surface, &bad, &error_), "color space alone");

    /* The mask always holds DEFAULT and SRGB, whatever the backend says, and
     * never a bit past the last color space. */
    REJECTED(btrc_gpu_surface_capabilities(surface, NULL, &error_), "a record");
    REJECTED(btrc_gpu_surface_capabilities(NULL, &capabilities, &error_), "the surface");
    btrc_gpu_fake_set_color_spaces(0u);
    ACCEPTED(btrc_gpu_surface_capabilities(surface, &capabilities, &error_));
    CHECK(capabilities.colorSpaces == standard);
    btrc_gpu_fake_set_color_spaces(0xffffffffu);
    ACCEPTED(btrc_gpu_surface_capabilities(surface, &capabilities, &error_));
    CHECK(capabilities.colorSpaces == (1u << (BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16 + 1u)) - 1u);

    /* A space the display lacks is refused by the backend; one it has
     * reaches the frame with the format the space implies. */
    btrc_gpu_fake_set_color_spaces(standard | (1u << BTRC_GPU_COLOR_SPACE_DISPLAY_P3));
    bad = configuration;
    bad.colorSpace = BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16;
    memset(&refused, 0, sizeof refused);
    CHECK(!btrc_gpu_surface_configure(surface, &bad, &refused) && refused.status == BTRC_GPU_UNSUPPORTED);
    bad.colorSpace = BTRC_GPU_COLOR_SPACE_DISPLAY_P3;
    ACCEPTED(btrc_gpu_surface_configure(surface, &bad, &error_));
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    CHECK(frame.colorSpace == BTRC_GPU_COLOR_SPACE_DISPLAY_P3 && frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM && !frame.extendedRange);
    btrc_gpu_fake_set_color_spaces(standard | (1u << BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16));
    bad.colorSpace = BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16;
    ACCEPTED(btrc_gpu_surface_configure(surface, &bad, &error_));
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    CHECK(frame.colorSpace == BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16 && frame.format == BTRC_GPU_FORMAT_RGBA16_FLOAT && frame.extendedRange);
    /* The unnamed space keeps the frame a surface always had. */
    ACCEPTED(btrc_gpu_surface_configure(surface, &configuration, &error_));
    ACCEPTED(btrc_gpu_surface_acquire(surface, &frame, &error_));
    CHECK(frame.colorSpace == BTRC_GPU_COLOR_SPACE_DEFAULT && frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM && !frame.extendedRange);
    btrc_gpu_surface_destroy(surface);
    printf("PASS surface color spaces\n");
}

/* A6 retry regression: rejecting the zero specialization tuple does not poison
 * the cache; a nonzero draw succeeds, and a later zero draw retries and installs
 * exactly one more variant. */
static void test_specialization_retry(BtrcGpuDevice* device) {
    static const BtrcGpuBindingDescriptor spec_bindings[] = {
        {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 16u},
    };
    static const uint32_t spec_type[] = {BTRC_GPU_SPECIALIZE_U32};
    static BtrcGpuShaderDescriptor vertex;
    static BtrcGpuShaderDescriptor pixel;
    uint64_t zero = 0u, nonzero_v = 3u, nonzero_p = 5u;
    unsigned char uniforms[16];
    BtrcGpuTexture* target = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 4u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuRenderPassDescriptor pass = pass_on(target, NULL);
    BtrcGpuRenderPipelineDescriptor state;
    BtrcGpuArguments arguments;
    BtrcGpuPipeline* pipeline = NULL;
    BtrcGpuBatch* batch = front_new_batch(device);
    uint32_t creates = btrc_gpu_fake_call_count("render_pipeline_create");
    vertex = front_shader(BTRC_GPU_STAGE_VERTEX, "spec_v", spec_bindings, 1u, 16u);
    pixel = front_shader(BTRC_GPU_STAGE_PIXEL, "spec_p", spec_bindings, 1u, 16u);
    vertex.specializationTypes = pixel.specializationTypes = spec_type;
    vertex.specializationCount = pixel.specializationCount = 1u;
    memset(uniforms, 0, sizeof uniforms);
    memset(&state, 0, sizeof state);
    state.vertex = &vertex;
    state.pixel = &pixel;
    state.colorTargetCount = 1u;
    state.colorFormats[0] = BTRC_GPU_FORMAT_RGBA8_UNORM;
    state.blend[0] = BTRC_GPU_BLEND_PREMULTIPLIED;
    state.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST;
    state.cullMode = BTRC_GPU_CULL_BACK;
    state.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE;
    state.sampleCount = 1u;
    ACCEPTED((pipeline = btrc_gpu_render_pipeline_create(device, &state, &error_)) != NULL);
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == creates);
    ACCEPTED(btrc_gpu_batch_render_begin(batch, &pass, &error_));
    arguments = front_arguments(&vertex, &pixel, uniforms, uniforms, NULL, 0u);
    arguments.specializationCount[0] = arguments.specializationCount[1] = 1u;
    arguments.specializationValues[0] = &zero;
    arguments.specializationValues[1] = &zero;
    btrc_gpu_fake_set_reject_zero_specialization(true);
    { BtrcGpuError retry_err = {0}; CHECK(!btrc_gpu_batch_draw(batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &retry_err)); CHECK(retry_err.status == BTRC_GPU_SHADER_REJECTED && strstr(retry_err.message, "zero specialization") != NULL); }
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == creates + 1u);
    arguments.specializationValues[0] = &nonzero_v;
    arguments.specializationValues[1] = &nonzero_p;
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_));
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == creates + 2u);
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_));
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == creates + 2u);
    btrc_gpu_fake_set_reject_zero_specialization(false);
    arguments.specializationValues[0] = &zero;
    arguments.specializationValues[1] = &zero;
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_));
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == creates + 3u);
    ACCEPTED(btrc_gpu_batch_draw(batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_));
    CHECK(btrc_gpu_fake_call_count("render_pipeline_create") == creates + 3u);
    btrc_gpu_batch_render_end(batch);
    btrc_gpu_batch_discard(batch);
    btrc_gpu_pipeline_destroy(pipeline);
    btrc_gpu_texture_destroy(target);
    printf("PASS specialization retry\n");
}

/* A compute-only device has no pipelines, passes or surfaces to offer. */
static void test_without_render(void) {
    int window = 0;
    BtrcGpuSurfaceSource source = {BTRC_GPU_SURFACE_METAL_LAYER, 0u, &window, NULL};
    BtrcGpuRenderPipelineDescriptor state;
    BtrcGpuRenderPassDescriptor pass;
    BtrcGpuDevice* device;
    BtrcGpuBatch* batch;
    btrc_gpu_fake_set_features(0u);
    device = front_open_device();
    batch = front_new_batch(device);
    memset(&state, 0, sizeof state);
    memset(&pass, 0, sizeof pass);
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_render_pipeline_create(device, &state, &error_) != NULL, "no vertex and pixel stages");
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_batch_render_begin(batch, &pass, &error_), "no render passes");
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_surface_create(device, &source, &error_) != NULL, "cannot present");
    btrc_gpu_batch_discard(batch);
    btrc_gpu_device_close(device);
    printf("PASS without render\n");
}

int main(void) {
    BtrcGpuDevice* device;
    btrc_gpu_fake_install();
    device = front_open_device();
    test_textures_and_samplers(device);
    btrc_gpu_fake_reset();
    test_render_passes(device);
    btrc_gpu_fake_reset();
    test_draws(device);
    btrc_gpu_fake_reset();
    test_specialization_retry(device);
    btrc_gpu_fake_reset();
    test_surfaces(device);
    btrc_gpu_fake_reset();
    test_surface_color_spaces(device);
    btrc_gpu_device_close(device);
    test_without_render();
    return front_finish("front_render");
}
