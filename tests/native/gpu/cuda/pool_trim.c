/* When the device is out of memory the pool gives back what it only caches:
 * freed large blocks and slabs with no live block, once no pending work can
 * touch them. A request that still does not fit fails with the CUDA error's
 * name. The stand-in library sets the 64 MiB device this test needs
 * (FAKE_CUDA_MEMORY_MIB=64); on a real device the test does not run. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#define MIB ((uint64_t)1u << 20)

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    BtrcGpuDeviceInfo info;
    cuda->device_info(device, &info);
    if (!harnessIsFake() || info.totalMemory != 64u * MIB) {
        cuda->device_close(device);
        printf("skip: needs the stand-in library with a 64 MiB device\n");
        return HARNESS_SKIP;
    }
    BtrcGpuError error;
    BtrcGpuCudaStatistics statistics;

    /* 20 MiB cached, plus whatever opening the device left in a slab. */
    BtrcGpuBuffer* first = harnessBuffer(device, 20u * MIB, BTRC_GPU_STORAGE_DEVICE);
    cuda->buffer_destroy(first);
    btrc_gpu_cuda_device_statistics(device, &statistics);
    CHECK(statistics.pooledBytes >= 20u * MIB);

    /* Nothing is given back while the work that cleared the block may run. */
    BtrcGpuBufferDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.usage = BTRC_GPU_BUFFER_STORAGE;
    descriptor.storage = BTRC_GPU_STORAGE_DEVICE;
    descriptor.size = 60u * MIB;
    memset(&error, 0, sizeof error);
    CHECK(cuda->buffer_create(device, &descriptor, &error) == NULL);
    CHECK(error.status == BTRC_GPU_OUT_OF_MEMORY);
    CHECK(strstr(error.message, "CUDA_ERROR_OUT_OF_MEMORY") != NULL);

    /* After a batch has completed, the cached memory is free to return. */
    harnessRun(harnessBatch(device));
    BtrcGpuBuffer* second = harnessBuffer(device, 40u * MIB, BTRC_GPU_STORAGE_DEVICE);
    btrc_gpu_cuda_device_statistics(device, &statistics);
    CHECK(statistics.pooledBytes == 0u);

    /* 40 MiB live: 30 more do not fit, and no slab does, but a small buffer
     * still gets an allocation of its own size. */
    descriptor.size = 30u * MIB;
    memset(&error, 0, sizeof error);
    CHECK(cuda->buffer_create(device, &descriptor, &error) == NULL);
    CHECK(error.status == BTRC_GPU_OUT_OF_MEMORY);
    BtrcGpuBuffer* small = harnessBuffer(device, MIB, BTRC_GPU_STORAGE_DEVICE);

    BtrcGpuBuffer* readback = harnessBuffer(device, MIB, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessCopy(batch, small, readback, MIB);
    harnessRun(batch);
    const unsigned char* bytes = (const unsigned char*)cuda->buffer_contents(readback);
    for (uint64_t index = 0; index < MIB; index++) { CHECK(bytes[index] == 0u); }

    cuda->buffer_destroy(readback);
    cuda->buffer_destroy(small);
    cuda->buffer_destroy(second);
    cuda->device_close(device);
    printf("PASS pool trim\n");
    return 0;
}
