/* The device memory pool keeps what it allocated and hands freed blocks out
 * again, and a block that submitted work still uses is not handed out while
 * that work can touch it. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#define SMALL ((uint64_t)1u << 20)
#define LARGE ((uint64_t)16u << 20)
#define COUNT 64u

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    BtrcGpuCudaStatistics before;
    BtrcGpuCudaStatistics after;
    BtrcGpuError error;

    /* Small blocks are cut from a slab: many buffers, one allocation. */
    btrc_gpu_cuda_device_statistics(device, &before);
    BtrcGpuBuffer* small[8];
    for (int index = 0; index < 8; index++) { small[index] = harnessBuffer(device, SMALL, BTRC_GPU_STORAGE_DEVICE); }
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.deviceAllocations - before.deviceAllocations <= 1u);

    /* A freed block serves the next buffer of its size class. */
    cuda->buffer_destroy(small[3]);
    CHECK_CALL(cuda->device_wait_idle(device, 120u * HARNESS_SECOND, &error), error);
    btrc_gpu_cuda_device_statistics(device, &before);
    CHECK(before.pooledBytes >= SMALL);
    small[3] = harnessBuffer(device, SMALL - 4096u, BTRC_GPU_STORAGE_DEVICE);
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.poolReuses == before.poolReuses + 1u);
    CHECK(after.deviceAllocations == before.deviceAllocations);
    CHECK(after.pooledBytes == before.pooledBytes - SMALL);

    /* So does a large block, which is its own allocation. */
    BtrcGpuBuffer* large = harnessBuffer(device, LARGE, BTRC_GPU_STORAGE_DEVICE);
    cuda->buffer_destroy(large);
    btrc_gpu_cuda_device_statistics(device, &before);
    large = harnessBuffer(device, LARGE - 100000u, BTRC_GPU_STORAGE_DEVICE);
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.poolReuses == before.poolReuses + 1u);
    CHECK(after.deviceAllocations == before.deviceAllocations);
    /* A much smaller request does not take a block four times its size. */
    cuda->buffer_destroy(large);
    btrc_gpu_cuda_device_statistics(device, &before);
    large = harnessBuffer(device, LARGE / 2u, BTRC_GPU_STORAGE_DEVICE);
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.poolReuses == before.poolReuses);
    CHECK(after.deviceAllocations == before.deviceAllocations + 1u);

    /* A buffer destroyed while its batch runs stays out of the pool until the
     * batch is known complete, and its replacement reads zero. */
    BtrcGpuPipeline* spin = harnessPipeline(device, &harnessSpinShader);
    BtrcGpuBuffer* busy = harnessBuffer(device, SMALL, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* readback = harnessBuffer(device, COUNT * 4u, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessOutputKernel(batch, spin, &harnessSpinShader, busy, COUNT, harnessSpinIterations());
    harnessCopy(batch, busy, readback, COUNT * 4u);
    BtrcGpuFence* fence = harnessSubmit(batch);
    btrc_gpu_cuda_device_statistics(device, &before);
    cuda->buffer_destroy(busy);
    btrc_gpu_cuda_device_statistics(device, &after);
    if (cuda->fence_state(fence) == BTRC_GPU_FENCE_PENDING) { CHECK(after.pooledBytes == before.pooledBytes); }
    harnessFinish(fence);
    const uint32_t* result = (const uint32_t*)cuda->buffer_contents(readback);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == harnessSpinExpected(index, harnessSpinIterations())); }
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.pooledBytes == before.pooledBytes + SMALL);

    BtrcGpuBuffer* replacement = harnessBuffer(device, SMALL, BTRC_GPU_STORAGE_DEVICE);
    batch = harnessBatch(device);
    harnessCopy(batch, replacement, readback, COUNT * 4u);
    harnessRun(batch);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == 0u); }

    cuda->buffer_destroy(replacement);
    cuda->buffer_destroy(readback);
    cuda->buffer_destroy(large);
    for (int index = 0; index < 8; index++) { cuda->buffer_destroy(small[index]); }
    cuda->pipeline_destroy(spin);
    cuda->device_close(device);
    printf("PASS pool reuse\n");
    return 0;
}
