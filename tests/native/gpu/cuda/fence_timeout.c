/* Waits are bounded by monotonic time, a wait that runs out is not a failure,
 * and the work keeps running and can be waited on again. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#define COUNT 64u
#define MILLISECOND 1000000ull

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    BtrcGpuPipeline* spin = harnessPipeline(device, &harnessSpinShader);
    BtrcGpuBuffer* output = harnessBuffer(device, COUNT * 4u, BTRC_GPU_STORAGE_SHARED);
    uint32_t iterations = harnessSpinIterations();

    BtrcGpuBatch* batch = harnessBatch(device);
    harnessOutputKernel(batch, spin, &harnessSpinShader, output, COUNT, iterations);
    BtrcGpuFence* fence = harnessSubmit(batch);

    /* Running out of time leaves the fence pending and the error untouched. */
    BtrcGpuError error;
    memset(&error, 0x5A, sizeof error);
    BtrcGpuError untouched = error;
    uint64_t start = harnessNow();
    CHECK(cuda->fence_wait(fence, 5u * MILLISECOND, &error) == BTRC_GPU_FENCE_PENDING);
    uint64_t elapsed = harnessNow() - start;
    CHECK(elapsed >= 5u * MILLISECOND);
    CHECK(elapsed < 5u * HARNESS_SECOND);
    CHECK(memcmp(&error, &untouched, sizeof error) == 0);
    CHECK(cuda->fence_state(fence) == BTRC_GPU_FENCE_PENDING);
    /* A zero limit polls. */
    CHECK(cuda->fence_wait(fence, 0u, &error) == BTRC_GPU_FENCE_PENDING);

    /* The device is not idle either, and says so with the timeout status. */
    memset(&error, 0, sizeof error);
    start = harnessNow();
    CHECK(!cuda->device_wait_idle(device, 5u * MILLISECOND, &error));
    CHECK(error.status == BTRC_GPU_TIMEOUT);
    CHECK(harnessNow() - start >= 5u * MILLISECOND);

    /* Objects the pending batch uses can be destroyed now. */
    cuda->pipeline_destroy(spin);
    const uint32_t* result = (const uint32_t*)cuda->buffer_contents(output);

    /* The same fence can be waited on again, and then it signals. */
    CHECK_CALL(cuda->fence_wait(fence, 120u * HARNESS_SECOND, &error) == BTRC_GPU_FENCE_SIGNALED, error);
    CHECK(cuda->fence_state(fence) == BTRC_GPU_FENCE_SIGNALED);
    CHECK(cuda->fence_wait(fence, 0u, &error) == BTRC_GPU_FENCE_SIGNALED);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == harnessSpinExpected(index, iterations)); }
    cuda->fence_destroy(fence);
    CHECK_CALL(cuda->device_wait_idle(device, 120u * HARNESS_SECOND, &error), error);

    /* A fence may be dropped while its batch runs; an unbounded wait returns. */
    spin = harnessPipeline(device, &harnessSpinShader);
    batch = harnessBatch(device);
    harnessOutputKernel(batch, spin, &harnessSpinShader, output, COUNT, iterations / 4u);
    cuda->fence_destroy(harnessSubmit(batch));
    batch = harnessBatch(device);
    harnessOutputKernel(batch, spin, &harnessSpinShader, output, COUNT, 3u);
    fence = harnessSubmit(batch);
    CHECK_CALL(cuda->fence_wait(fence, UINT64_MAX, &error) == BTRC_GPU_FENCE_SIGNALED, error);
    cuda->fence_destroy(fence);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == harnessSpinExpected(index, 3u)); }

    cuda->buffer_destroy(output);
    cuda->pipeline_destroy(spin);
    cuda->device_close(device);
    printf("PASS fences and timeouts\n");
    return 0;
}
