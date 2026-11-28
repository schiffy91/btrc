/* What the front does for a compute dispatch before the backend sees it:
 * one pipeline per descriptor, the dispatch header, the buffer length words,
 * and extents converted to workgroup counts. */
#include "front_test.h"

/* A descriptor is identified by its address: the front caches one pipeline
 * per descriptor pointer. Every descriptor here therefore has static
 * storage, as the compiler's have.
 *
 * uniforms: header (16), two length words, one float parameter. */
#define UNIFORM_SIZE 32u

static const BtrcGpuBindingDescriptor scale_bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, UNIFORM_SIZE},
    {"input", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, 16u, 4u},
    {"output", 2u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, 0u, 0u, 0u, 0u, 20u, 8u},
};

static const BtrcGpuBindingDescriptor image_bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 16u},
    {"image", 1u, BTRC_GPU_BINDING_STORAGE_TEXTURE, BTRC_GPU_ACCESS_WRITE, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_NO_LENGTH, 0u},
};

static void test_elements(BtrcGpuDevice* device) {
    static BtrcGpuShaderDescriptor scale;
    BtrcGpuBuffer* input = front_new_buffer(device, 4000u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* output = front_new_buffer(device, 8000u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBoundResource resources[2];
    unsigned char uniforms[UNIFORM_SIZE];
    BtrcGpuArguments arguments;
    BtrcGpuBatch* batch = front_new_batch(device);
    uint32_t pipelines = btrc_gpu_fake_call_count("compute_pipeline_create");
    scale = front_shader(BTRC_GPU_STAGE_COMPUTE, "scale", scale_bindings, 3u, UNIFORM_SIZE);
    memset(uniforms, 0xAB, sizeof uniforms);
    resources[0] = front_bound_buffer(1u, BTRC_GPU_STAGE_COMPUTE, input);
    resources[1] = front_bound_buffer(2u, BTRC_GPU_STAGE_COMPUTE, output);
    /* The second half of the output: 4000 bytes at byte 4000. */
    resources[1].offset = 4000u;
    arguments = front_arguments(&scale, NULL, uniforms, NULL, resources, 2u);

    ACCEPTED(btrc_gpu_batch_dispatch_elements(batch, &arguments, 1000u, &error_));
    CHECK(btrc_gpu_fake_call_count("compute_pipeline_create") == pipelines + 1u);
    /* 1000 elements in workgroups of 64: 16 groups along x. */
    CHECK(btrc_gpu_fake_last_groups(0u) == 16u && btrc_gpu_fake_last_groups(1u) == 1u && btrc_gpu_fake_last_groups(2u) == 1u);
    /* The header holds what the caller dispatched, then zero. */
    CHECK(front_word(uniforms, 0u) == 1000u && front_word(uniforms, 4u) == 1u && front_word(uniforms, 8u) == 1u && front_word(uniforms, 12u) == 0u);
    /* Each length word holds the bound element count. */
    CHECK(front_word(uniforms, 16u) == 1000u && front_word(uniforms, 20u) == 500u);
    /* The rest of the block is the caller's. */
    CHECK(uniforms[24] == 0xAB && uniforms[31] == 0xAB);

    /* An exact multiple of the workgroup size, and one element. */
    ACCEPTED(btrc_gpu_batch_dispatch_elements(batch, &arguments, 960u, &error_));
    CHECK(btrc_gpu_fake_last_groups(0u) == 15u && front_word(uniforms, 0u) == 960u);
    ACCEPTED(btrc_gpu_batch_dispatch_elements(batch, &arguments, 1u, &error_));
    CHECK(btrc_gpu_fake_last_groups(0u) == 1u);
    /* One pipeline per descriptor, however often it is dispatched. */
    ACCEPTED(btrc_gpu_device_prepare(device, &scale, &error_));
    CHECK(btrc_gpu_fake_call_count("compute_pipeline_create") == pipelines + 1u);
    CHECK(btrc_gpu_fake_call_count("batch_dispatch") == 3u);
    CHECK(front_run_batch(batch));
    btrc_gpu_buffer_destroy(input);
    btrc_gpu_buffer_destroy(output);
    printf("PASS elements\n");
}

static void test_specializations(BtrcGpuDevice* device) {
    static BtrcGpuShaderDescriptor shader;
    static const uint32_t types[] = {BTRC_GPU_SPECIALIZE_F32, BTRC_GPU_SPECIALIZE_U64};
    const uint64_t floats[] = {0, 0x80000000u, 0x7fc00001u, 0x7fc00002u};
    uint64_t tuple[2] = {0, 0};
    uint32_t count = btrc_gpu_fake_call_count("compute_pipeline_create");
    shader = front_shader(BTRC_GPU_STAGE_COMPUTE, "choose", NULL, 0u, 0u);
    shader.specializationTypes = types;
    shader.specializationCount = 2u;
    BtrcGpuBatch* batch = front_new_batch(device);
    BtrcGpuArguments args = front_arguments(&shader, NULL, NULL, NULL, NULL, 0u);
    args.specializationCount[0] = 2u;
    args.specializationValues[0] = tuple;
    ACCEPTED(btrc_gpu_device_prepare(device, &shader, &error_));
    for (uint32_t pass = 0u; pass < 2u; pass++) {
        for (uint32_t i = 0u; i < 32u; i++) {
            tuple[0] = floats[i % 4u];
            tuple[1] = (uint64_t)(i / 4u) << 57u;
            ACCEPTED(btrc_gpu_batch_dispatch_elements(batch, &args, 1u, &error_));
        }
        CHECK(btrc_gpu_fake_call_count("compute_pipeline_create") == count + 32u);
    }
    args.specializationCount[0] = 1u;
    REJECTED(btrc_gpu_batch_dispatch_elements(batch, &args, 1u, &error_), "requires 2 specialization values");
    args.specializationCount[0] = 2u;
    tuple[0] = UINT64_MAX;
    REJECTED(btrc_gpu_batch_dispatch_elements(batch, &args, 1u, &error_), "invalid specialization bits");
    CHECK(btrc_gpu_fake_call_count("compute_pipeline_create") == count + 32u);
    CHECK(front_run_batch(batch));
}

static void test_pixels_and_groups(BtrcGpuDevice* device) {
    static BtrcGpuShaderDescriptor paint;
    static BtrcGpuShaderDescriptor tiles;
    BtrcGpuTexture* image = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 100u, 50u, 1u, BTRC_GPU_TEXTURE_STORAGE);
    BtrcGpuBoundResource resource = front_bound_texture(1u, BTRC_GPU_STAGE_COMPUTE, image);
    unsigned char uniforms[16];
    BtrcGpuArguments arguments;
    BtrcGpuBatch* batch = front_new_batch(device);
    uint32_t pipelines = btrc_gpu_fake_call_count("compute_pipeline_create");
    paint = front_shader(BTRC_GPU_STAGE_COMPUTE, "paint", image_bindings, 2u, 16u);
    tiles = front_shader(BTRC_GPU_STAGE_COMPUTE, "tiles", image_bindings, 2u, 16u);
    paint.dispatchShape = BTRC_GPU_DISPATCH_PIXELS;
    paint.workgroupSize[0] = 8u;
    paint.workgroupSize[1] = 8u;
    tiles.dispatchShape = BTRC_GPU_DISPATCH_GROUPS;
    tiles.workgroupSize[0] = 16u;
    tiles.workgroupSize[1] = 16u;
    memset(uniforms, 0, sizeof uniforms);

    arguments = front_arguments(&paint, NULL, uniforms, NULL, &resource, 1u);
    ACCEPTED(btrc_gpu_batch_dispatch_pixels(batch, &arguments, 100u, 50u, &error_));
    /* 100 x 50 pixels in 8 x 8 workgroups: 13 x 7. */
    CHECK(btrc_gpu_fake_last_groups(0u) == 13u && btrc_gpu_fake_last_groups(1u) == 7u && btrc_gpu_fake_last_groups(2u) == 1u);
    CHECK(front_word(uniforms, 0u) == 100u && front_word(uniforms, 4u) == 50u && front_word(uniforms, 8u) == 1u && front_word(uniforms, 12u) == 0u);

    arguments = front_arguments(&tiles, NULL, uniforms, NULL, &resource, 1u);
    ACCEPTED(btrc_gpu_batch_dispatch_groups(batch, &arguments, 7u, 4u, 2u, &error_));
    /* Workgroup counts pass through unchanged. */
    CHECK(btrc_gpu_fake_last_groups(0u) == 7u && btrc_gpu_fake_last_groups(1u) == 4u && btrc_gpu_fake_last_groups(2u) == 2u);
    CHECK(front_word(uniforms, 0u) == 7u && front_word(uniforms, 4u) == 4u && front_word(uniforms, 8u) == 2u);
    /* Two descriptors, two pipelines. */
    CHECK(btrc_gpu_fake_call_count("compute_pipeline_create") == pipelines + 2u);

    /* The device runs at most 65535 workgroups along one dimension. */
    REJECTED(btrc_gpu_batch_dispatch_groups(batch, &arguments, 65536u, 1u, 1u, &error_), "tiles");
    ACCEPTED(btrc_gpu_batch_dispatch_groups(batch, &arguments, 65535u, 1u, 1u, &error_));
    btrc_gpu_batch_discard(batch);
    btrc_gpu_texture_destroy(image);
    printf("PASS pixels and groups\n");
}

static void test_indirect(BtrcGpuDevice* device) {
    static BtrcGpuShaderDescriptor tiles;
    BtrcGpuTexture* image = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 16u, 16u, 1u, BTRC_GPU_TEXTURE_STORAGE);
    BtrcGpuBuffer* counts = front_new_buffer(device, 24u, BTRC_GPU_BUFFER_INDIRECT, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* plain = front_new_buffer(device, 24u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBoundResource resource = front_bound_texture(1u, BTRC_GPU_STAGE_COMPUTE, image);
    unsigned char uniforms[16];
    BtrcGpuArguments arguments;
    BtrcGpuBatch* batch = front_new_batch(device);
    tiles = front_shader(BTRC_GPU_STAGE_COMPUTE, "indirectTiles", image_bindings, 2u, 16u);
    tiles.dispatchShape = BTRC_GPU_DISPATCH_GROUPS;
    memset(uniforms, 0xFF, sizeof uniforms);
    arguments = front_arguments(&tiles, NULL, uniforms, NULL, &resource, 1u);
    ACCEPTED(btrc_gpu_batch_dispatch_indirect(batch, &arguments, counts, 12u, &error_));
    CHECK(btrc_gpu_fake_call_count("batch_dispatch_indirect") == 1u);
    /* The counts are unknown when the call is recorded. */
    CHECK(front_word(uniforms, 0u) == 0u && front_word(uniforms, 12u) == 0u);
    REJECTED(btrc_gpu_batch_dispatch_indirect(batch, &arguments, counts, 16u, &error_), "indirectTiles");
    REJECTED(btrc_gpu_batch_dispatch_indirect(batch, &arguments, plain, 0u, &error_), "indirect usage");
    REJECTED(btrc_gpu_batch_dispatch_indirect(batch, &arguments, NULL, 0u, &error_), "indirect buffer");
    btrc_gpu_batch_discard(batch);
    btrc_gpu_buffer_destroy(counts);
    btrc_gpu_buffer_destroy(plain);
    btrc_gpu_texture_destroy(image);
    printf("PASS indirect\n");
}

/* A device without the INDIRECT feature refuses the indirect form. */
static void test_indirect_unsupported(void) {
    static BtrcGpuShaderDescriptor tiles;
    BtrcGpuDevice* device;
    BtrcGpuBuffer* counts;
    BtrcGpuBatch* batch;
    unsigned char uniforms[16];
    BtrcGpuArguments arguments;
    tiles = front_shader(BTRC_GPU_STAGE_COMPUTE, "plainTiles", NULL, 0u, 16u);
    btrc_gpu_fake_set_features(BTRC_GPU_FEATURE_RENDER);
    device = front_open_device();
    counts = front_new_buffer(device, 24u, BTRC_GPU_BUFFER_INDIRECT, BTRC_GPU_STORAGE_SHARED);
    batch = front_new_batch(device);
    tiles.dispatchShape = BTRC_GPU_DISPATCH_GROUPS;
    memset(uniforms, 0, sizeof uniforms);
    arguments = front_arguments(&tiles, NULL, uniforms, NULL, NULL, 0u);
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_batch_dispatch_indirect(batch, &arguments, counts, 0u, &error_), "no indirect dispatch");
    ACCEPTED(btrc_gpu_batch_dispatch_groups(batch, &arguments, 2u, 2u, 2u, &error_));
    btrc_gpu_batch_discard(batch);
    btrc_gpu_buffer_destroy(counts);
    btrc_gpu_device_close(device);
    printf("PASS indirect unsupported\n");
}

int main(void) {
    BtrcGpuDevice* device;
    btrc_gpu_fake_install();
    device = front_open_device();
    test_elements(device);
    test_pixels_and_groups(device);
    test_indirect(device);
    test_specializations(device);
    btrc_gpu_device_close(device);
    test_indirect_unsupported();
    /* Closing a device destroys the pipelines it cached. */
    CHECK(btrc_gpu_fake_call_count("pipeline_destroy") == btrc_gpu_fake_call_count("compute_pipeline_create"));
    return front_finish("front_dispatch");
}
