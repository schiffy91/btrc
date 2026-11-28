/* NCCL collectives across two CUDA devices through the binding that
 * Library.GPU.Collective uses. Ends as skipped unless the machine has
 * libnccl and two CUDA devices. With the argument "probe" it only reports
 * whether a collective can be created at all. */
#define _POSIX_C_SOURCE 200809L

#include "CudaCollective.h"
#include "harness.h"

#define COUNT 1000u
#define BYTES ((uint64_t)COUNT * 4u)
#define LIMIT ((long long)(120u * HARNESS_SECOND))

int main(int argumentCount, char** arguments) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* first = harnessOpen(0);
    if (argumentCount > 1 && strcmp(arguments[1], "probe") == 0) {
        BtrcCudaCollective* probe = btrcCudaCollectiveCreate(1);
        printf("collective: %s\n", probe != NULL ? "available" : "unavailable");
        btrcCudaCollectiveClose(probe);
        cuda->device_close(first);
        return 0;
    }
    BtrcGpuDeviceDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.backend = BTRC_GPU_BACKEND_CUDA;
    descriptor.deviceIndex = 1;
    BtrcGpuError error;
    BtrcGpuDevice* second = cuda->device_open(&descriptor, &error);
    BtrcCudaCollective* collective = second != NULL ? btrcCudaCollectiveCreate(2) : NULL;
    if (collective == NULL) {
        if (second != NULL) { cuda->device_close(second); }
        cuda->device_close(first);
        printf("skip: no libnccl or no second CUDA device\n");
        return HARNESS_SKIP;
    }

    /* Only open CUDA devices join, each once. */
    CHECK(!btrcCudaCollectiveConnect(collective));
    CHECK(btrcCudaCollectiveAddDevice(collective, first));
    CHECK(!btrcCudaCollectiveAddDevice(collective, first));
    CHECK(!btrcCudaCollectiveAddDevice(collective, (BtrcGpuDevice*)(void*)collective));
    CHECK(btrcCudaCollectiveAddDevice(collective, second));
    CHECK(btrcCudaCollectiveConnect(collective));
    CHECK(btrcCudaCollectiveDeviceCount(collective) == 2);

    BtrcGpuBuffer* left = harnessBuffer(first, BYTES, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* right = harnessBuffer(second, BYTES, BTRC_GPU_STORAGE_SHARED);
    float* leftHost = (float*)cuda->buffer_contents(left);
    float* rightHost = (float*)cuda->buffer_contents(right);
    for (uint32_t index = 0; index < COUNT; index++) {
        leftHost[index] = (float)index;
        rightHost[index] = 0.5f;
    }
    cuda->buffer_did_modify(left, 0u, BYTES);
    cuda->buffer_did_modify(right, 0u, BYTES);

    /* A buffer goes with its own device, and every device needs one. */
    CHECK(!btrcCudaCollectiveSetBuffer(collective, 0, right));
    CHECK(btrcCudaCollectiveSetBuffer(collective, 0, left));
    CHECK(btrcCudaCollectiveAllReduceSum(collective, BTRC_GPU_BLAS_FLOAT, COUNT, LIMIT) == BTRC_CUDA_COLLECTIVE_FAILED);
    CHECK(strstr(btrcCudaCollectiveError(collective), "no buffer") != NULL);

    CHECK(btrcCudaCollectiveSetBuffer(collective, 0, left));
    CHECK(btrcCudaCollectiveSetBuffer(collective, 1, right));
    if (btrcCudaCollectiveAllReduceSum(collective, BTRC_GPU_BLAS_FLOAT, COUNT, LIMIT) != BTRC_CUDA_COLLECTIVE_DONE) {
        fprintf(stderr, "allReduceSum: %s\n", btrcCudaCollectiveError(collective));
        return 1;
    }
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(leftHost[index] == (float)index + 0.5f && rightHost[index] == (float)index + 0.5f); }

    /* Broadcast copies the root's buffer; the host writes of the root are seen. */
    for (uint32_t index = 0; index < COUNT; index++) { rightHost[index] = -(float)index; }
    cuda->buffer_did_modify(right, 0u, BYTES);
    CHECK(btrcCudaCollectiveSetBuffer(collective, 0, left));
    CHECK(btrcCudaCollectiveSetBuffer(collective, 1, right));
    if (btrcCudaCollectiveBroadcast(collective, BTRC_GPU_BLAS_FLOAT, COUNT, 1, LIMIT) != BTRC_CUDA_COLLECTIVE_DONE) {
        fprintf(stderr, "broadcast: %s\n", btrcCudaCollectiveError(collective));
        return 1;
    }
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(leftHost[index] == -(float)index && rightHost[index] == -(float)index); }

    /* More elements than a buffer holds is refused before NCCL is called. */
    CHECK(btrcCudaCollectiveSetBuffer(collective, 0, left));
    CHECK(btrcCudaCollectiveSetBuffer(collective, 1, right));
    CHECK(btrcCudaCollectiveAllReduceSum(collective, BTRC_GPU_BLAS_FLOAT, COUNT + 1u, LIMIT) == BTRC_CUDA_COLLECTIVE_FAILED);
    CHECK(strstr(btrcCudaCollectiveError(collective), "do not fit") != NULL);
    CHECK(btrcCudaCollectiveBroadcast(collective, BTRC_GPU_BLAS_FLOAT, COUNT, 2, LIMIT) == BTRC_CUDA_COLLECTIVE_FAILED);

    /* The devices still run their own batches afterwards. */
    BtrcGpuError idle;
    CHECK_CALL(cuda->device_wait_idle(first, 120u * HARNESS_SECOND, &idle), idle);
    CHECK_CALL(cuda->device_wait_idle(second, 120u * HARNESS_SECOND, &idle), idle);

    btrcCudaCollectiveClose(collective);
    cuda->buffer_destroy(left);
    cuda->buffer_destroy(right);
    cuda->device_close(second);
    cuda->device_close(first);
    printf("PASS collective sum and broadcast\n");
    return 0;
}
