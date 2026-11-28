/* Every rule of docs/design/gpu-native.md section 5.3: the front rejects the
 * call with BTRC_GPU_INVALID_ARGUMENT and a message that names the shader
 * and the parameter, and no member of the backend is called. */
#include "front_test.h"

#define UNIFORM_SIZE 32u

static const BtrcGpuBindingDescriptor blend_bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, UNIFORM_SIZE},
    {"weights", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, 16u, 4u},
    {"result", 2u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, 20u, 4u},
    {"mask", 3u, BTRC_GPU_BINDING_SAMPLED_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
    {"canvas", 5u, BTRC_GPU_BINDING_STORAGE_TEXTURE, BTRC_GPU_ACCESS_WRITE, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_NO_LENGTH, 0u},
    {"filter", 6u, BTRC_GPU_BINDING_SAMPLER, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 0u},
};

typedef struct Fixture {
    BtrcGpuDevice* device;
    BtrcGpuDevice* other;
    BtrcGpuShaderDescriptor blend;
    BtrcGpuBuffer* weights;
    BtrcGpuBuffer* result;
    BtrcGpuTexture* mask;
    BtrcGpuTexture* canvas;
    BtrcGpuSampler* filter;
    BtrcGpuBatch* batch;
    BtrcGpuBoundResource resources[5];
    unsigned char uniforms[UNIFORM_SIZE];
    BtrcGpuArguments arguments;
} Fixture;

static BtrcGpuSampler* new_sampler(BtrcGpuDevice* device) {
    BtrcGpuSamplerDescriptor descriptor = {BTRC_GPU_FILTER_LINEAR, BTRC_GPU_FILTER_LINEAR, BTRC_GPU_FILTER_NEAREST, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, BTRC_GPU_ADDRESS_CLAMP_TO_EDGE, 1u, 0u};
    BtrcGpuError error;
    BtrcGpuSampler* sampler = btrc_gpu_sampler_create(device, &descriptor, &error);
    if (sampler == NULL) { exit(2); }
    return sampler;
}

/* A dispatch of `blend` that is valid as it stands; each test breaks one thing. */
static void reset(Fixture* fixture) {
    fixture->resources[0] = front_bound_buffer(1u, BTRC_GPU_STAGE_COMPUTE, fixture->weights);
    fixture->resources[1] = front_bound_buffer(2u, BTRC_GPU_STAGE_COMPUTE, fixture->result);
    fixture->resources[2] = front_bound_texture(3u, BTRC_GPU_STAGE_COMPUTE, fixture->mask);
    fixture->resources[3] = front_bound_texture(5u, BTRC_GPU_STAGE_COMPUTE, fixture->canvas);
    memset(&fixture->resources[4], 0, sizeof fixture->resources[4]);
    fixture->resources[4].slot = 6u;
    fixture->resources[4].stage = BTRC_GPU_STAGE_COMPUTE;
    fixture->resources[4].sampler = fixture->filter;
    fixture->arguments = front_arguments(&fixture->blend, NULL, fixture->uniforms, NULL, fixture->resources, 5u);
}

static bool dispatch(Fixture* fixture, uint64_t count, BtrcGpuError* error) { return btrc_gpu_batch_dispatch_elements(fixture->batch, &fixture->arguments, count, error); }

static void test_shader_descriptors(Fixture* fixture) {
    static const char wgsl[] = "fn main() {}";
    static const BtrcGpuShaderPayload foreign[] = {{BTRC_GPU_PAYLOAD_WGSL, 0u, wgsl, sizeof wgsl, "main"}};
    /* Static, and never accepted, so no stale pipeline can stand in for it. */
    static BtrcGpuShaderDescriptor shader;
    BtrcGpuArguments arguments = fixture->arguments;
    shader = fixture->blend;
    arguments.shaders[0] = &shader;
    shader.name = "otherAbi";
    shader.abi = BTRC_GPU_DRIVER_ABI + 1u;
    REJECTED(btrc_gpu_batch_dispatch_elements(fixture->batch, &arguments, 8u, &error_), "ABI");
    shader = fixture->blend;
    shader.name = "wrongStage";
    shader.stage = BTRC_GPU_STAGE_PIXEL;
    REJECTED(btrc_gpu_batch_dispatch_elements(fixture->batch, &arguments, 8u, &error_), "wrongStage");
    shader = fixture->blend;
    shader.name = "wgslOnly";
    shader.payloads = foreign;
    REJECTED(btrc_gpu_batch_dispatch_elements(fixture->batch, &arguments, 8u, &error_), "wgslOnly");
    shader.payloadCount = 0u;
    REJECTED(btrc_gpu_device_prepare(fixture->device, &shader, &error_), "no payload for the metal backend");
    shader = fixture->blend;
    shader.name = "hugeGroups";
    shader.workgroupSize[0] = 2048u;
    REJECTED(btrc_gpu_device_prepare(fixture->device, &shader, &error_), "hugeGroups");
    shader = fixture->blend;
    shader.name = "badShape";
    shader.dispatchShape = 9u;
    REJECTED(btrc_gpu_device_prepare(fixture->device, &shader, &error_), "badShape");
    /* A feature the device lacks is UNSUPPORTED, as the header specifies. */
    shader = fixture->blend;
    shader.name = "needsBlas";
    shader.requiredFeatures = BTRC_GPU_FEATURE_BLAS;
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_device_prepare(fixture->device, &shader, &error_), "BLAS");
    REJECTED(btrc_gpu_device_prepare(fixture->device, NULL, &error_), "compute shader descriptor");
    printf("PASS shader descriptors\n");
}

static void test_dispatch_forms(Fixture* fixture) {
    reset(fixture);
    REJECTED(btrc_gpu_batch_dispatch_pixels(fixture->batch, &fixture->arguments, 8u, 8u, &error_), "blend");
    REJECTED(btrc_gpu_batch_dispatch_groups(fixture->batch, &fixture->arguments, 1u, 1u, 1u, &error_), "an element count");
    REJECTED(dispatch(fixture, 0u, &error_), "at least 1");
    /* 64 elements per workgroup, 65535 workgroups along x at most. */
    REJECTED(dispatch(fixture, (uint64_t)65536u * 64u, &error_), "workgroups");
    REJECTED(dispatch(fixture, (uint64_t)1 << 33, &error_), "blend");
    REJECTED(btrc_gpu_batch_dispatch_elements(fixture->batch, NULL, 8u, &error_), "arguments");
    REJECTED(btrc_gpu_batch_dispatch_elements(NULL, &fixture->arguments, 8u, &error_), "batch");
    printf("PASS dispatch forms\n");
}

static void test_bindings(Fixture* fixture) {
    BtrcGpuBuffer* vertexOnly = front_new_buffer(fixture->device, 256u, BTRC_GPU_BUFFER_VERTEX, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* odd = front_new_buffer(fixture->device, 258u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* foreign = front_new_buffer(fixture->other, 256u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuTexture* volume = front_new_texture(fixture->device, BTRC_GPU_TEXTURE_3D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 8u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuTexture* integers = front_new_texture(fixture->device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_R32_UINT, 8u, 8u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuTexture* floats = front_new_texture(fixture->device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA32_FLOAT, 8u, 8u, 1u, BTRC_GPU_TEXTURE_STORAGE);
    BtrcGpuTexture* foreignTexture = front_new_texture(fixture->other, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuSampler* foreignSampler = new_sampler(fixture->other);

    /* Exactly one resource per slot. */
    reset(fixture);
    fixture->arguments.resourceCount = 4u;
    REJECTED(dispatch(fixture, 8u, &error_), "nothing is bound to parameter 'filter'");
    reset(fixture);
    fixture->resources[4] = fixture->resources[0];
    REJECTED(dispatch(fixture, 8u, &error_), "'weights' is bound twice");
    reset(fixture);
    fixture->resources[0].slot = 9u;
    REJECTED(dispatch(fixture, 8u, &error_), "slot 9");
    reset(fixture);
    fixture->resources[0].slot = 0u;
    REJECTED(dispatch(fixture, 8u, &error_), "slot 0");
    reset(fixture);
    fixture->resources[0].stage = BTRC_GPU_STAGE_PIXEL;
    REJECTED(dispatch(fixture, 8u, &error_), "stage");
    reset(fixture);
    fixture->arguments.uniforms[0] = NULL;
    REJECTED(dispatch(fixture, 8u, &error_), "uniform block");

    /* The right kind. */
    reset(fixture);
    fixture->resources[0] = front_bound_texture(1u, BTRC_GPU_STAGE_COMPUTE, fixture->mask);
    REJECTED(dispatch(fixture, 8u, &error_), "'weights' needs a buffer");
    reset(fixture);
    fixture->resources[2] = front_bound_buffer(3u, BTRC_GPU_STAGE_COMPUTE, fixture->weights);
    REJECTED(dispatch(fixture, 8u, &error_), "'mask' needs a texture");
    reset(fixture);
    fixture->resources[4].sampler = NULL;
    REJECTED(dispatch(fixture, 8u, &error_), "'filter' needs a sampler");

    /* On the same device. */
    reset(fixture);
    fixture->resources[0].buffer = foreign;
    REJECTED(dispatch(fixture, 8u, &error_), "'weights' belongs to another GPU device");
    reset(fixture);
    fixture->resources[2].texture = foreignTexture;
    REJECTED(dispatch(fixture, 8u, &error_), "'mask' belongs to another GPU device");
    reset(fixture);
    fixture->resources[4].sampler = foreignSampler;
    REJECTED(dispatch(fixture, 8u, &error_), "'filter' belongs to another GPU device");

    /* With usage that allows the access. */
    reset(fixture);
    fixture->resources[0].buffer = vertexOnly;
    REJECTED(dispatch(fixture, 8u, &error_), "storage usage");
    reset(fixture);
    fixture->resources[2].texture = fixture->canvas;
    fixture->resources[3].texture = floats;
    REJECTED(dispatch(fixture, 8u, &error_), "sampled usage");
    reset(fixture);
    fixture->resources[3].texture = fixture->mask;
    fixture->resources[2].texture = volume;
    REJECTED(dispatch(fixture, 8u, &error_), "dimension");

    /* A texture of the descriptor's dimension, sample type and format. */
    reset(fixture);
    fixture->resources[2].texture = volume;
    REJECTED(dispatch(fixture, 8u, &error_), "'mask' takes a single-sample texture of dimension 1");
    reset(fixture);
    fixture->resources[2].texture = integers;
    REJECTED(dispatch(fixture, 8u, &error_), "'mask' reads sample type 1");
    reset(fixture);
    fixture->resources[3].texture = floats;
    REJECTED(dispatch(fixture, 8u, &error_), "'canvas' stores format");

    /* A bound size that is a whole number of elements and fits. */
    reset(fixture);
    fixture->resources[0].buffer = odd;
    REJECTED(dispatch(fixture, 8u, &error_), "whole number");
    reset(fixture);
    fixture->resources[0].size = 6u;
    REJECTED(dispatch(fixture, 1u, &error_), "'weights'");
    reset(fixture);
    fixture->resources[0].offset = 250u;
    fixture->resources[0].size = 8u;
    REJECTED(dispatch(fixture, 1u, &error_), "lie outside its buffer");
    reset(fixture);
    fixture->resources[0].offset = 512u;
    REJECTED(dispatch(fixture, 1u, &error_), "'weights'");

    /* An ElementIndex buffer holds at least `count` elements: 64 here. */
    reset(fixture);
    REJECTED(dispatch(fixture, 65u, &error_), "the buffer bound to 'weights' holds 64");
    reset(fixture);
    fixture->resources[1].size = 32u;
    REJECTED(dispatch(fixture, 9u, &error_), "the buffer bound to 'result' holds 8");

    /* Nothing is written and bound again in one call. */
    reset(fixture);
    fixture->resources[0].buffer = fixture->result;
    REJECTED(dispatch(fixture, 8u, &error_), "'weights' and to 'result'");
    reset(fixture);
    fixture->resources[0].buffer = fixture->result;
    fixture->resources[0].size = 64u;
    fixture->resources[1].offset = 128u;
    REJECTED(dispatch(fixture, 8u, &error_), "one of them writes it");

    /* The valid call still goes through, so the rejections above were the
     * front's and not a broken fixture. */
    reset(fixture);
    ACCEPTED(dispatch(fixture, 64u, &error_));

    btrc_gpu_buffer_destroy(vertexOnly);
    btrc_gpu_buffer_destroy(odd);
    btrc_gpu_buffer_destroy(foreign);
    btrc_gpu_texture_destroy(volume);
    btrc_gpu_texture_destroy(integers);
    btrc_gpu_texture_destroy(floats);
    btrc_gpu_texture_destroy(foreignTexture);
    btrc_gpu_sampler_destroy(foreignSampler);
    printf("PASS bindings\n");
}

static void test_binding_size_limit(Fixture* fixture) {
    BtrcGpuDevice* small;
    BtrcGpuBuffer* weights;
    BtrcGpuBuffer* result;
    BtrcGpuBatch* batch;
    /* A device that binds at most 128 bytes of one buffer. */
    btrc_gpu_fake_set_limits(16384u, 2048u, 2048u, 4096u, 128u, 0u);
    small = front_open_device();
    btrc_gpu_fake_set_limits(16384u, 2048u, 2048u, (uint64_t)1 << 36, (uint64_t)1 << 32, 0u);
    weights = front_new_buffer(small, 256u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    result = front_new_buffer(small, 256u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    batch = front_new_batch(small);
    REJECTED(btrc_gpu_buffer_create(small, &(BtrcGpuBufferDescriptor){8192u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "tooLarge"}, &error_) != NULL, "tooLarge");
    reset(fixture);
    /* The textures and the sampler belong to the first device; only the
     * buffer rule is reached, because resources are checked in order. */
    fixture->resources[0].buffer = weights;
    fixture->resources[1].buffer = result;
    REJECTED(btrc_gpu_batch_dispatch_elements(batch, &fixture->arguments, 8u, &error_), "the device binds at most 128");
    btrc_gpu_batch_discard(batch);
    btrc_gpu_buffer_destroy(weights);
    btrc_gpu_buffer_destroy(result);
    btrc_gpu_device_close(small);
    printf("PASS binding size limit\n");
}

static const BtrcGpuBindingDescriptor none[1];

static void test_passes_and_pipelines(Fixture* fixture) {
    static BtrcGpuShaderDescriptor vertex;
    static BtrcGpuShaderDescriptor pixel;
    static BtrcGpuShaderDescriptor twoTargets;
    static BtrcGpuShaderDescriptor otherInterface;
    BtrcGpuTexture* target = front_new_texture(fixture->device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 32u, 32u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* floatTarget = front_new_texture(fixture->device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA16_FLOAT, 32u, 32u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTextureDescriptor multisampled = front_texture_descriptor(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 32u, 32u, 1u, BTRC_GPU_TEXTURE_RENDER_TARGET);
    BtrcGpuTexture* msaaTarget;
    BtrcGpuRenderPipelineDescriptor state;
    BtrcGpuRenderPassDescriptor pass;
    BtrcGpuPipeline* pipeline = NULL;
    BtrcGpuArguments arguments = front_arguments(&vertex, &pixel, NULL, NULL, NULL, 0u);
    BtrcGpuArguments mismatched = front_arguments(&vertex, &twoTargets, NULL, NULL, NULL, 0u);
    BtrcGpuError error;
    vertex = front_shader(BTRC_GPU_STAGE_VERTEX, "corner", none, 0u, 0u);
    pixel = front_shader(BTRC_GPU_STAGE_PIXEL, "fill", none, 0u, 0u);
    twoTargets = front_shader(BTRC_GPU_STAGE_PIXEL, "fillTwo", none, 0u, 0u);
    otherInterface = front_shader(BTRC_GPU_STAGE_PIXEL, "fillOther", none, 0u, 0u);
    multisampled.sampleCount = 4u;
    msaaTarget = btrc_gpu_texture_create(fixture->device, &multisampled, &error);
    CHECK(msaaTarget != NULL);
    vertex.interfaceHash = 0x1234u;
    pixel.interfaceHash = 0x1234u;
    twoTargets.interfaceHash = 0x1234u;
    twoTargets.colorTargetCount = 2u;
    otherInterface.interfaceHash = 0x9999u;
    memset(&state, 0, sizeof state);
    state.vertex = &vertex;
    state.pixel = &pixel;
    state.colorTargetCount = 1u;
    state.colorFormats[0] = BTRC_GPU_FORMAT_RGBA8_UNORM;
    state.blend[0] = BTRC_GPU_BLEND_ALPHA;
    state.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST;
    state.cullMode = BTRC_GPU_CULL_NONE;
    state.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE;
    state.sampleCount = 1u;

    /* The two stages pair up, and the state matches the pixel shader. */
    state.pixel = &otherInterface;
    REJECTED(btrc_gpu_render_pipeline_create(fixture->device, &state, &error_) != NULL, "'fillOther' does not take the interface struct vertex shader 'corner' returns");
    state.pixel = &twoTargets;
    REJECTED(btrc_gpu_render_pipeline_create(fixture->device, &state, &error_) != NULL, "'fillTwo' writes 2 color targets");
    state.pixel = &vertex;
    REJECTED(btrc_gpu_render_pipeline_create(fixture->device, &state, &error_) != NULL, "'corner' is a vertex entry");
    state.pixel = &pixel;
    state.topology = 0u;
    REJECTED(btrc_gpu_render_pipeline_create(fixture->device, &state, &error_) != NULL, "topology");
    state.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST;
    state.colorFormats[0] = BTRC_GPU_FORMAT_DEPTH32_FLOAT;
    REJECTED(btrc_gpu_render_pipeline_create(fixture->device, &state, &error_) != NULL, "color target 0");
    state.colorFormats[0] = BTRC_GPU_FORMAT_RGBA8_UNORM;
    ACCEPTED((pipeline = btrc_gpu_render_pipeline_create(fixture->device, &state, &error_)) != NULL);

    /* Render commands only inside a pass; compute and copies only outside. */
    REJECTED(btrc_gpu_batch_draw(fixture->batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_), "outside a render pass");
    memset(&pass, 0, sizeof pass);
    pass.colorCount = 1u;
    pass.colors[0].texture = target;
    pass.colors[0].load = BTRC_GPU_LOAD_CLEAR;
    pass.colors[0].store = BTRC_GPU_STORE_KEEP;
    ACCEPTED(btrc_gpu_batch_render_begin(fixture->batch, &pass, &error_));
    reset(fixture);
    REJECTED(dispatch(fixture, 8u, &error_), "inside a render pass");
    REJECTED(btrc_gpu_batch_copy_buffer(fixture->batch, fixture->weights, 0u, fixture->result, 0u, 4u, &error_), "inside a render pass");
    REJECTED(btrc_gpu_batch_render_begin(fixture->batch, &pass, &error_), "still open");
    /* The arguments were packed for this pipeline's shaders. */
    REJECTED(btrc_gpu_batch_draw(fixture->batch, pipeline, &mismatched, 3u, 1u, 0u, 0u, &error_), "'corner' and 'fillTwo'");
    ACCEPTED(btrc_gpu_batch_draw(fixture->batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_));
    btrc_gpu_batch_render_end(fixture->batch);

    /* Attachments agree with the pipeline's formats and sample count. */
    pass.colors[0].texture = floatTarget;
    ACCEPTED(btrc_gpu_batch_render_begin(fixture->batch, &pass, &error_));
    REJECTED(btrc_gpu_batch_draw(fixture->batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_), "'corner' and 'fill'");
    btrc_gpu_batch_render_end(fixture->batch);
    pass.colors[0].texture = msaaTarget;
    ACCEPTED(btrc_gpu_batch_render_begin(fixture->batch, &pass, &error_));
    REJECTED(btrc_gpu_batch_draw(fixture->batch, pipeline, &arguments, 3u, 1u, 0u, 0u, &error_), "1 samples");
    btrc_gpu_batch_render_end(fixture->batch);

    btrc_gpu_pipeline_destroy(pipeline);
    btrc_gpu_texture_destroy(target);
    btrc_gpu_texture_destroy(floatTarget);
    btrc_gpu_texture_destroy(msaaTarget);
    printf("PASS passes and pipelines\n");
}

int main(void) {
    static Fixture fixture;
    btrc_gpu_fake_install();
    memset(&fixture, 0, sizeof fixture);
    fixture.device = front_open_device();
    fixture.other = front_open_device();
    fixture.blend = front_shader(BTRC_GPU_STAGE_COMPUTE, "blend", blend_bindings, 6u, UNIFORM_SIZE);
    fixture.weights = front_new_buffer(fixture.device, 256u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    fixture.result = front_new_buffer(fixture.device, 256u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_DEVICE);
    fixture.mask = front_new_texture(fixture.device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    fixture.canvas = front_new_texture(fixture.device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 1u, BTRC_GPU_TEXTURE_STORAGE);
    fixture.filter = new_sampler(fixture.device);
    fixture.batch = front_new_batch(fixture.device);
    reset(&fixture);

    test_shader_descriptors(&fixture);
    test_dispatch_forms(&fixture);
    test_bindings(&fixture);
    test_binding_size_limit(&fixture);
    test_passes_and_pipelines(&fixture);

    btrc_gpu_batch_discard(fixture.batch);
    btrc_gpu_sampler_destroy(fixture.filter);
    btrc_gpu_texture_destroy(fixture.canvas);
    btrc_gpu_texture_destroy(fixture.mask);
    btrc_gpu_buffer_destroy(fixture.result);
    btrc_gpu_buffer_destroy(fixture.weights);
    btrc_gpu_device_close(fixture.other);
    btrc_gpu_device_close(fixture.device);
    return front_finish("front_validation");
}
