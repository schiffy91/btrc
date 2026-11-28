/* An upload from page-locked memory and a readback into it run while a kernel
 * that does not touch their buffers is still running, and a transfer of a
 * buffer the kernel does touch waits for it. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#define COUNT 4096u
#define BYTES ((uint64_t)COUNT * 4u)
#define SPIN_COUNT 64u

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    BtrcGpuPipeline* spin = harnessPipeline(device, &harnessSpinShader);
    BtrcGpuPipeline* add = harnessPipeline(device, &harnessAddShader);
    BtrcGpuBuffer* upload = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_UPLOAD);
    BtrcGpuBuffer* uploaded = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* prepared = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* readback = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBuffer* spun = harnessBuffer(device, SPIN_COUNT * 4u, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* spunReadback = harnessBuffer(device, SPIN_COUNT * 4u, BTRC_GPU_STORAGE_READBACK);
    float* source = (float*)cuda->buffer_contents(upload);
    const float* result = (const float*)cuda->buffer_contents(readback);
    const uint32_t* spunResult = (const uint32_t*)cuda->buffer_contents(spunReadback);
    uint32_t iterations = harnessSpinIterations();
    BtrcGpuError error;

    /* First batch: put known values in `prepared` and let everything settle. */
    for (uint32_t index = 0; index < COUNT; index++) { source[index] = (float)index; }
    cuda->buffer_did_modify(upload, 0u, BYTES);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessCopy(batch, upload, uploaded, BYTES);
    harnessAdd(batch, add, uploaded, prepared, 0u, COUNT, 0.5f);
    harnessRun(batch);
    CHECK_CALL(cuda->device_wait_idle(device, 120u * HARNESS_SECOND, &error), error);

    /* Second batch: a long kernel on `spun`, then an upload into `uploaded`
     * and a readback of `prepared`, neither of which the kernel uses. */
    for (uint32_t index = 0; index < COUNT; index++) { source[index] = (float)index + 100.0f; }
    cuda->buffer_did_modify(upload, 0u, BYTES);
    memset(cuda->buffer_contents(readback), 0, (size_t)BYTES);
    BtrcGpuCudaStatistics before;
    BtrcGpuCudaStatistics after;
    btrc_gpu_cuda_device_statistics(device, &before);
    HarnessOverlapCount fakeOverlaps = harnessFakeOverlaps();
    unsigned long long fakeBefore = fakeOverlaps != NULL ? fakeOverlaps() : 0u;

    batch = harnessBatch(device);
    harnessOutputKernel(batch, spin, &harnessSpinShader, spun, SPIN_COUNT, iterations);
    harnessCopy(batch, upload, uploaded, BYTES);
    harnessCopy(batch, prepared, readback, BYTES);
    /* This one reads what the kernel writes, so it must wait for the kernel. */
    harnessCopy(batch, spun, spunReadback, SPIN_COUNT * 4u);
    BtrcGpuFence* fence = harnessSubmit(batch);

    /* The readback lands in host memory while the batch is still pending. */
    bool overlapped = false;
    uint64_t deadline = harnessNow() + 120u * HARNESS_SECOND;
    for (;;) {
        BtrcGpuFenceState state = cuda->fence_wait(fence, 200000u, &error);
        CHECK(state != BTRC_GPU_FENCE_FAILED);
        bool arrived = result[0] == 0.5f && result[COUNT - 1u] == (float)(COUNT - 1u) + 0.5f;
        if (state == BTRC_GPU_FENCE_PENDING && arrived) { overlapped = true; }
        if (state == BTRC_GPU_FENCE_SIGNALED) { break; }
        CHECK(harnessNow() < deadline);
    }
    cuda->fence_destroy(fence);
    CHECK(overlapped);
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.overlappedTransfers >= before.overlappedTransfers + 2u);
    CHECK(after.orderedTransfers >= before.orderedTransfers + 1u);
    if (fakeOverlaps != NULL) { CHECK(fakeOverlaps() >= fakeBefore + 2u); }

    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == (float)index + 0.5f); }
    for (uint32_t index = 0; index < SPIN_COUNT; index++) { CHECK(spunResult[index] == harnessSpinExpected(index, iterations)); }

    /* The overlapped upload arrived too: a later batch reads it. */
    batch = harnessBatch(device);
    harnessCopy(batch, uploaded, readback, BYTES);
    harnessRun(batch);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == (float)index + 100.0f); }

    cuda->buffer_destroy(upload);
    cuda->buffer_destroy(uploaded);
    cuda->buffer_destroy(prepared);
    cuda->buffer_destroy(readback);
    cuda->buffer_destroy(spun);
    cuda->buffer_destroy(spunReadback);
    cuda->pipeline_destroy(add);
    cuda->pipeline_destroy(spin);
    cuda->device_close(device);
    printf("PASS pinned transfers overlap a running kernel\n");
    return 0;
}
