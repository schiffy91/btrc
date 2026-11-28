/* What the CUDA backend shares between its own translation units.
 *
 * CudaDriver.c defines these; CudaCollective.c and the backend's native tests
 * call them. They are not part of the driver ABI: nothing outside
 * src/stdlib/GPU/Cuda and tests/native/gpu/cuda may include this header.
 *
 * Every function takes backend objects, the ones the `BtrcGpuDriver` members
 * of `btrc_gpu_cuda_driver()` create and receive.
 */
#ifndef BTRC_GPU_CUDA_BACKEND_H
#define BTRC_GPU_CUDA_BACKEND_H

#include "CudaApi.h"
#include "../../../runtime/gpu/btrc_gpu_driver.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Counters a test reads to see what the backend did. All are totals since
 * the device opened. */
typedef struct BtrcGpuCudaStatistics {
    uint64_t deviceAllocations;   /* cuMemAlloc calls */
    uint64_t poolReuses;          /* buffers served from a freed block */
    uint64_t pooledBytes;         /* bytes held in freed blocks right now */
    uint64_t pinnedAllocations;   /* cuMemHostAlloc calls */
    uint64_t overlappedTransfers; /* host transfers issued without waiting for the compute stream */
    uint64_t orderedTransfers;    /* host transfers that had to wait for the compute stream */
    uint64_t kernelLaunches;
    uint64_t pendingSubmissions;  /* submitted batches not yet known complete */
} BtrcGpuCudaStatistics;

/* Whether `device` is an open device of this backend. Compares addresses
 * only, so any pointer is a legal argument. Any thread. */
bool btrc_gpu_cuda_is_device(const BtrcGpuDevice* device);

/* Whether `buffer` is a live buffer of `device`. Compares addresses only. */
bool btrc_gpu_cuda_owns_buffer(BtrcGpuDevice* device, const BtrcGpuBuffer* buffer);

/* The CUDA device ordinal the device was opened on. */
int btrc_gpu_cuda_device_ordinal(BtrcGpuDevice* device);

void btrc_gpu_cuda_device_statistics(BtrcGpuDevice* device, BtrcGpuCudaStatistics* statistics);

/* Work another library enqueues on the device's compute stream (NCCL).
 *
 * `begin` locks the device, gives the buffer device memory, uploads host
 * bytes the device has not seen, orders the compute stream after every
 * transfer that touches the buffer, and returns the stream and the device
 * address and byte size of the buffer. The caller then enqueues its work on
 * that stream and calls `end`, which schedules the download of the bytes the
 * work wrote (`wrote`), records a fence after it and unlocks the device.
 * `end` must follow every successful `begin`, on the same thread; between
 * the two no other backend function may be called for that device. The
 * fence is owned by the caller and is NULL when the backend could not
 * record one, in which case `error` says why. */
bool btrc_gpu_cuda_external_begin(BtrcGpuDevice* device, BtrcGpuBuffer* buffer, CUstream* stream, CUdeviceptr* address,
                                  uint64_t* byteCount, BtrcGpuError* error);
BtrcGpuFence* btrc_gpu_cuda_external_end(BtrcGpuDevice* device, BtrcGpuBuffer* buffer, bool wrote, uint64_t byteCount,
                                         BtrcGpuError* error);

#ifdef __cplusplus
}
#endif

#endif /* BTRC_GPU_CUDA_BACKEND_H */
