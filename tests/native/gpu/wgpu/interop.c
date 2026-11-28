/* The wgpu backend's legacy interop (src/stdlib/GPU/Wgpu/WgpuInterop.h): a
 * device opened on the caller's instance, the raw objects behind front
 * handles, and raw webgpu.h commands recorded in order with the driver's on
 * one batch. This is the path the WGSL-string classes of Library.GPU use
 * until they are removed. */
#include "wgpu_test.h"

#include <webgpu.h>

#include "WgpuInterop.h"

#define SIZE 8u

int main(void) {
    if (!btrc_gpu_available(BTRC_GPU_BACKEND_WEBGPU)) {
        printf("SKIP: requires a GPU device\n");
        return WGPU_TEST_SKIP_STATUS;
    }
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    CHECK(btrc_gpu_wgpu_format_to_native(BTRC_GPU_FORMAT_BGRA8_UNORM) == WGPUTextureFormat_BGRA8Unorm && btrc_gpu_wgpu_format_from_native(WGPUTextureFormat_RGBA16Float) == BTRC_GPU_FORMAT_RGBA16_FLOAT, "formats convert both ways");
    CHECK(btrc_gpu_wgpu_format_to_native(BTRC_GPU_FORMAT_UNDEFINED) == WGPUTextureFormat_Undefined && btrc_gpu_wgpu_format_from_native(WGPUTextureFormat_R8Snorm) == BTRC_GPU_FORMAT_UNDEFINED, "formats without an equivalent are undefined");

    WGPUInstance instance = wgpuCreateInstance(NULL);
    CHECK(instance != NULL, "the caller creates a wgpu instance");
    BtrcGpuDevice* device = btrc_gpu_wgpu_device_open_on(instance, NULL, &error);
    CHECK_OK(device != NULL, error, "a driver device opens on the caller's instance");
    BtrcGpuDeviceInfo info;
    memset(&info, 0, sizeof(info));
    btrc_gpu_device_info(device, &info);
    CHECK(info.backend == BTRC_GPU_BACKEND_WEBGPU && info.maxTextureDimension2D >= 8192u, "the adopted device reports the wgpu backend and its limits");

    WGPUInstance sameInstance = btrc_gpu_wgpu_device_instance(device);
    WGPUAdapter adapter = btrc_gpu_wgpu_device_adapter(device);
    WGPUDevice raw = btrc_gpu_wgpu_device_handle(device);
    WGPUQueue queue = btrc_gpu_wgpu_device_queue(device);
    CHECK(sameInstance == instance && adapter != NULL && raw != NULL && queue != NULL, "the device hands out its instance, adapter, device and queue");
    WGPULimits limits;
    memset(&limits, 0, sizeof(limits));
    CHECK(wgpuDeviceGetLimits(raw, &limits) == WGPUStatus_Success && limits.maxTextureDimension2D == info.maxTextureDimension2D, "the raw device has the limits the driver reports");

    BtrcGpuTexture* target = wgpu_test_texture(device, SIZE, SIZE, BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE, "target");
    WGPUTexture rawTexture = btrc_gpu_wgpu_texture(target);
    WGPUTextureView rawView = btrc_gpu_wgpu_texture_layer_view(target, 0u);
    CHECK(rawTexture != NULL && rawView != NULL && btrc_gpu_wgpu_texture_view(target) != NULL, "a driver texture hands out its raw texture and views");
    CHECK(wgpuTextureGetWidth(rawTexture) == SIZE && btrc_gpu_wgpu_texture_layer_view(target, 0u) == rawView, "the raw texture is the driver's, and its layer view is cached");

    BtrcGpuBuffer* shared = wgpu_test_buffer(device, 64u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "shared");
    BtrcGpuBuffer* readback = wgpu_test_buffer(device, (uint64_t)SIZE * SIZE * 4u, 0u, BTRC_GPU_STORAGE_READBACK, "pixels");
    CHECK(btrc_gpu_wgpu_buffer(shared) != NULL && wgpuBufferGetSize(btrc_gpu_wgpu_buffer(shared)) == 64u, "a driver buffer hands out its raw buffer");
    CHECK(btrc_gpu_wgpu_buffer(readback) == NULL, "a READBACK buffer has no raw buffer on this backend");

    /* A raw render pass that clears the driver's texture, then a driver
     * copy that reads it back: one encoder, commands in call order. */
    BtrcGpuBatch* batch = wgpu_test_batch(device);
    WGPUCommandEncoder encoder = btrc_gpu_wgpu_batch_encoder(batch);
    CHECK(encoder != NULL && btrc_gpu_wgpu_batch_render_pass(batch) == NULL, "an open batch hands out its encoder and has no render pass");
    WGPURenderPassColorAttachment color;
    memset(&color, 0, sizeof(color));
    color.view = rawView;
    color.depthSlice = WGPU_DEPTH_SLICE_UNDEFINED;
    color.loadOp = WGPULoadOp_Clear;
    color.storeOp = WGPUStoreOp_Store;
    color.clearValue.r = 0.0;
    color.clearValue.g = 1.0;
    color.clearValue.b = 0.0;
    color.clearValue.a = 1.0;
    WGPURenderPassDescriptor passDescriptor;
    memset(&passDescriptor, 0, sizeof(passDescriptor));
    passDescriptor.colorAttachmentCount = 1;
    passDescriptor.colorAttachments = &color;
    WGPURenderPassEncoder rawPass = wgpuCommandEncoderBeginRenderPass(encoder, &passDescriptor);
    CHECK(rawPass != NULL, "a raw render pass begins on the batch's encoder");
    wgpuRenderPassEncoderEnd(rawPass);
    wgpuRenderPassEncoderRelease(rawPass);
    BtrcGpuTextureRegion whole = wgpu_test_region(target, 0u, 0u, SIZE, SIZE);
    BtrcGpuTexelLayout layout = {0u, SIZE * 4u, SIZE};
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "a driver copy follows the raw pass");
    wgpu_test_run(batch, "the mixed batch completes");
    const unsigned char* pixels = (const unsigned char*)btrc_gpu_buffer_contents(readback);
    CHECK(pixels[0] == 0u && pixels[1] == 255u && pixels[2] == 0u && pixels[3] == 255u && pixels[SIZE * SIZE * 4u - 3u] == 255u, "the driver's copy sees the raw pass's clear color");

    /* A driver render pass is visible to raw code, and hides the encoder. */
    batch = wgpu_test_batch(device);
    BtrcGpuRenderPassDescriptor pass;
    memset(&pass, 0, sizeof(pass));
    pass.colorCount = 1u;
    pass.colors[0].texture = target;
    pass.colors[0].load = BTRC_GPU_LOAD_CLEAR;
    pass.colors[0].store = BTRC_GPU_STORE_KEEP;
    pass.colors[0].clear[2] = 1.0f;
    pass.colors[0].clear[3] = 1.0f;
    pass.depthStencil.depthLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.depthStore = BTRC_GPU_STORE_DISCARD;
    pass.depthStencil.stencilLoad = BTRC_GPU_LOAD_CLEAR;
    pass.depthStencil.stencilStore = BTRC_GPU_STORE_DISCARD;
    CHECK_OK(btrc_gpu_batch_render_begin(batch, &pass, &error), error, "a driver render pass begins");
    CHECK(btrc_gpu_wgpu_batch_render_pass(batch) != NULL && btrc_gpu_wgpu_batch_encoder(batch) == NULL, "a driver render pass is handed out, and the encoder is not while it is open");
    btrc_gpu_batch_render_end(batch);
    CHECK(btrc_gpu_wgpu_batch_render_pass(batch) == NULL && btrc_gpu_wgpu_batch_encoder(batch) != NULL, "ending the pass returns the encoder");
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "the driver pass is read back");
    wgpu_test_run(batch, "the driver pass batch completes");
    CHECK(pixels[0] == 0u && pixels[1] == 0u && pixels[2] == 255u && pixels[3] == 255u, "the driver pass replaced the raw pass's color");

    /* A raw command wgpu refuses fails the batch's fence with wgpu's
     * message: nothing invalid is submitted silently. */
    batch = wgpu_test_batch(device);
    encoder = btrc_gpu_wgpu_batch_encoder(batch);
    wgpuCommandEncoderCopyBufferToBuffer(encoder, btrc_gpu_wgpu_buffer(shared), 0, btrc_gpu_wgpu_buffer(shared), 0, 16);
    BtrcGpuFence* fence = btrc_gpu_batch_submit(batch, &error);
    CHECK_OK(fence != NULL, error, "a batch holding an invalid raw command is still submitted");
    memset(&error, 0, sizeof(error));
    BtrcGpuFenceState state = btrc_gpu_fence_wait(fence, WGPU_TEST_WAIT, &error);
    printf("invalid batch: [%d] %.100s\n", (int)error.status, error.message);
    CHECK(state == BTRC_GPU_FENCE_FAILED && error.status != BTRC_GPU_OK && error.message[0] != '\0', "the fence of an invalid batch fails with a message");
    CHECK(btrc_gpu_fence_state(fence) == BTRC_GPU_FENCE_FAILED, "a failed fence stays failed");
    btrc_gpu_fence_destroy(fence);

    /* The device still works after a failed batch. */
    batch = wgpu_test_batch(device);
    CHECK_OK(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &layout, &error), error, "a batch is recorded after a failed one");
    wgpu_test_run(batch, "a batch completes after a failed one");

    btrc_gpu_buffer_destroy(readback);
    btrc_gpu_buffer_destroy(shared);
    btrc_gpu_texture_destroy(target);
    wgpuQueueRelease(queue);
    wgpuDeviceRelease(raw);
    wgpuAdapterRelease(adapter);
    wgpuInstanceRelease(sameInstance);
    btrc_gpu_device_close(device);
    wgpuInstanceRelease(instance);
    printf("PASS: interop\n");
    return 0;
}
