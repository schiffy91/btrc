/* A fault inside submitted work is reported by the batch's fence with the
 * CUDA error's name, and the device then refuses work with DEVICE_LOST. Only
 * the stand-in library can inject the fault without taking a real context
 * down, so on a real device this test does not run. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    if (!harnessIsFake()) {
        cuda->device_close(device);
        printf("skip: only the stand-in library injects a device fault\n");
        return HARNESS_SKIP;
    }
    BtrcGpuPipeline* fault = harnessPipeline(device, &harnessFaultShader);
    BtrcGpuBuffer* output = harnessBuffer(device, 256u, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessOutputKernel(batch, fault, &harnessFaultShader, output, 64u, 0u);
    BtrcGpuFence* fence = harnessSubmit(batch);

    BtrcGpuError error;
    memset(&error, 0, sizeof error);
    CHECK(cuda->fence_wait(fence, 60u * HARNESS_SECOND, &error) == BTRC_GPU_FENCE_FAILED);
    CHECK(error.status == BTRC_GPU_DEVICE_LOST);
    CHECK(strstr(error.message, "CUDA_ERROR_ILLEGAL_ADDRESS") != NULL);
    CHECK(cuda->fence_state(fence) == BTRC_GPU_FENCE_FAILED);
    cuda->fence_destroy(fence);

    /* Everything after that refuses with the same status. */
    memset(&error, 0, sizeof error);
    CHECK(cuda->batch_submit(harnessBatch(device), &error) == NULL);
    CHECK(error.status == BTRC_GPU_DEVICE_LOST);
    memset(&error, 0, sizeof error);
    CHECK(!cuda->device_wait_idle(device, HARNESS_SECOND, &error));
    CHECK(error.status == BTRC_GPU_DEVICE_LOST);
    BtrcGpuBufferDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.size = 64u;
    descriptor.usage = BTRC_GPU_BUFFER_STORAGE;
    descriptor.storage = BTRC_GPU_STORAGE_DEVICE;
    memset(&error, 0, sizeof error);
    CHECK(cuda->buffer_create(device, &descriptor, &error) == NULL);
    CHECK(error.status == BTRC_GPU_DEVICE_LOST);

    cuda->buffer_destroy(output);
    cuda->pipeline_destroy(fault);
    cuda->device_close(device);
    printf("PASS device loss\n");
    return 0;
}
