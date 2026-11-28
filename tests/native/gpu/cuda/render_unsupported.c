/* A CUDA device runs compute only: every texture, sampler, render, surface
 * and present member fails with BTRC_GPU_UNSUPPORTED and leaves the device
 * usable. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#define REFUSED(call)                               \
    do {                                            \
        memset(&error, 0, sizeof error);            \
        CHECK(!(call));                             \
        CHECK(error.status == BTRC_GPU_UNSUPPORTED); \
        CHECK(strstr(error.message, "compute only") != NULL); \
    } while (0)

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    BtrcGpuError error;

    BtrcGpuTextureDescriptor texture;
    memset(&texture, 0, sizeof texture);
    texture.dimension = BTRC_GPU_TEXTURE_2D;
    texture.format = BTRC_GPU_FORMAT_RGBA8_UNORM;
    texture.width = 4u;
    texture.height = 4u;
    texture.depthOrLayers = 1u;
    texture.mipLevels = 1u;
    texture.sampleCount = 1u;
    texture.usage = BTRC_GPU_TEXTURE_SAMPLED;
    REFUSED(cuda->texture_create(device, &texture, &error) != NULL);

    BtrcGpuSamplerDescriptor sampler;
    memset(&sampler, 0, sizeof sampler);
    REFUSED(cuda->sampler_create(device, &sampler, &error) != NULL);

    BtrcGpuRenderPipelineDescriptor pipeline;
    memset(&pipeline, 0, sizeof pipeline);
    REFUSED(cuda->render_pipeline_create(device, &pipeline, &error) != NULL);

    BtrcGpuSurfaceSource source;
    memset(&source, 0, sizeof source);
    REFUSED(cuda->surface_create(device, &source, &error) != NULL);
    BtrcGpuSurfaceConfiguration configuration;
    memset(&configuration, 0, sizeof configuration);
    REFUSED(cuda->surface_configure(NULL, &configuration, &error));
    BtrcGpuSurfaceFrame frame;
    REFUSED(cuda->surface_acquire(NULL, &frame, &error));

    BtrcGpuBatch* batch = harnessBatch(device);
    BtrcGpuBuffer* buffer = harnessBuffer(device, 256u, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuTextureRegion region;
    memset(&region, 0, sizeof region);
    BtrcGpuTexelLayout layout;
    memset(&layout, 0, sizeof layout);
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof pass);
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof arguments);
    REFUSED(cuda->batch_copy_texture(batch, &region, &region, &error));
    REFUSED(cuda->batch_copy_buffer_to_texture(batch, buffer, &layout, &region, &error));
    REFUSED(cuda->batch_copy_texture_to_buffer(batch, &region, buffer, &layout, &error));
    REFUSED(cuda->batch_generate_mipmaps(batch, NULL, &error));
    REFUSED(cuda->batch_render_begin(batch, &pass, &error));
    REFUSED(cuda->batch_draw(batch, NULL, &arguments, 3u, 1u, 0u, 0u, &error));
    REFUSED(cuda->batch_draw_indexed(batch, NULL, &arguments, 3u, 1u, 0u, 0, 0u, &error));
    REFUSED(cuda->batch_draw_indirect(batch, NULL, &arguments, buffer, 0u, 1u, 16u, false, &error));
    REFUSED(cuda->batch_present(batch, NULL, &error));

    /* The members with no result are harmless. */
    cuda->batch_render_end(batch);
    cuda->batch_set_viewport(batch, 0.0f, 0.0f, 4.0f, 4.0f, 0.0f, 1.0f);
    cuda->batch_set_scissor(batch, 0u, 0u, 4u, 4u);
    cuda->batch_set_stencil_reference(batch, 0u);
    cuda->batch_set_vertex_buffer(batch, 0u, buffer, 0u);
    cuda->batch_set_index_buffer(batch, buffer, BTRC_GPU_INDEX_UINT16, 0u);
    cuda->texture_destroy(NULL);
    cuda->sampler_destroy(NULL);
    cuda->surface_discard(NULL);
    cuda->surface_destroy(NULL);

    /* The device still computes: an empty batch submits and completes. */
    harnessRun(batch);
    cuda->buffer_destroy(buffer);
    cuda->device_close(device);
    printf("PASS render members are unsupported\n");
    return 0;
}
