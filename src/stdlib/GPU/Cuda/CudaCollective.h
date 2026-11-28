/* The native side of Library.GPU.Collective: multi-GPU collectives over NCCL.
 *
 * NCCL (libnccl.so.2) is loaded at run time and exists only for Linux, so on
 * every other target `btrcCudaCollectiveCreate` returns NULL and nothing else
 * is reached. A collective is one opaque handle; every other parameter is a
 * scalar or a driver handle, so the btrc side holds no pointer of its own.
 *
 * A collective and the devices in it follow the driver's threading rule: one
 * thread at a time. An operation locks its devices in the order they were
 * added, enqueues the NCCL work on each device's compute stream, and waits
 * for it with a time limit on the monotonic clock.
 */
#ifndef BTRC_GPU_CUDA_COLLECTIVE_H
#define BTRC_GPU_CUDA_COLLECTIVE_H

#include "../../../runtime/gpu/btrc_gpu_driver.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct BtrcCudaCollective BtrcCudaCollective;
typedef struct BtrcCudaCollective *BtrcCudaCollectiveHandle;

/* What an operation returns. */
#define BTRC_CUDA_COLLECTIVE_DONE 0
#define BTRC_CUDA_COLLECTIVE_TIMED_OUT 1 /* the work continues; the collective stays usable */
#define BTRC_CUDA_COLLECTIVE_FAILED 2    /* btrcCudaCollectiveError says why */

/* A collective for `deviceCount` devices, or NULL when NCCL cannot be loaded
 * on this machine or the count is not positive. Owned by the caller. */
BtrcCudaCollectiveHandle btrcCudaCollectiveCreate(int deviceCount);
void btrcCudaCollectiveClose(BtrcCudaCollectiveHandle collective);

/* Adds the next device. False when it is not an open CUDA device, when it
 * was added already, or when the collective is full. */
bool btrcCudaCollectiveAddDevice(BtrcCudaCollectiveHandle collective, BtrcGpuDevice* device);
/* Creates one NCCL communicator per device, once all were added. Blocks while
 * NCCL connects the devices. */
bool btrcCudaCollectiveConnect(BtrcCudaCollectiveHandle collective);
int btrcCudaCollectiveDeviceCount(BtrcCudaCollectiveHandle collective);

/* Names the buffer device `index` contributes to the next operation. False
 * when the buffer does not belong to that device. */
bool btrcCudaCollectiveSetBuffer(BtrcCudaCollectiveHandle collective, int index, BtrcGpuBuffer* buffer);

/* Every device's buffer becomes the element-wise sum of all of them.
 * `type` is a BtrcGpuBlasType. A negative time limit waits without bound. */
int btrcCudaCollectiveAllReduceSum(BtrcCudaCollectiveHandle collective, int type, long long elementCount, long long timeoutNanoseconds);
/* Every device's buffer becomes a copy of device `rootDevice`'s. */
int btrcCudaCollectiveBroadcast(BtrcCudaCollectiveHandle collective, int type, long long elementCount, int rootDevice,
                                long long timeoutNanoseconds);

/* The message of the last failure; valid until the next call on the collective. */
const char* btrcCudaCollectiveError(BtrcCudaCollectiveHandle collective);

#ifdef __cplusplus
}
#endif

#endif /* BTRC_GPU_CUDA_COLLECTIVE_H */
