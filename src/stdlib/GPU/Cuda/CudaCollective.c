/* Multi-GPU collectives over NCCL for Library.GPU.Collective.
 *
 * NCCL is loaded at run time and its entry points are declared by hand in
 * CudaApi.h. It exists only for Linux, and it needs the CUDA backend of the
 * same build, so every other target compiles the small unavailable form at
 * the end of this file and links nothing else.
 *
 * NCCL enqueues its work on a stream the caller names. Each device's compute
 * stream is used, through the backend's external-work bracket, so a
 * collective is ordered against the device's batches like any other command
 * and its completion is an ordinary fence.
 *
 * Strict C11.
 */
#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "CudaCollective.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* BTRC_GPU_CUDA_COLLECTIVE_ENABLED lets the backend's tests build the real
 * form on a host that is not Linux, against a stand-in for NCCL. */
#if (defined(__linux__) && !defined(__ANDROID__)) || defined(BTRC_GPU_CUDA_COLLECTIVE_ENABLED)

#include "CudaBackend.h"

#include <dlfcn.h>
#include <pthread.h>
#include <time.h>

struct BtrcCudaCollective {
    int capacity;
    int count;
    bool connected;
    BtrcGpuDevice** devices;
    BtrcGpuBuffer** buffers;
    ncclComm_t* communicators;
    CUstream* streams;
    CUdeviceptr* addresses;
    BtrcGpuFence** fences;
    char message[256];
};

static pthread_mutex_t collectiveLoadMutex = PTHREAD_MUTEX_INITIALIZER;
static bool collectiveLoadAttempted;
static bool collectiveUsable;
static int collectiveVersion;
static BtrcNcclApi nccl;

typedef struct CollectiveSymbol {
    const char* name;
    size_t offset;
} CollectiveSymbol;

static const CollectiveSymbol collectiveSymbols[] = {
    {"ncclGetVersion", offsetof(BtrcNcclApi, ncclGetVersion)},
    {"ncclCommInitAll", offsetof(BtrcNcclApi, ncclCommInitAll)},
    {"ncclCommDestroy", offsetof(BtrcNcclApi, ncclCommDestroy)},
    {"ncclGetErrorString", offsetof(BtrcNcclApi, ncclGetErrorString)},
    {"ncclGroupStart", offsetof(BtrcNcclApi, ncclGroupStart)},
    {"ncclGroupEnd", offsetof(BtrcNcclApi, ncclGroupEnd)},
    {"ncclAllReduce", offsetof(BtrcNcclApi, ncclAllReduce)},
    {"ncclBroadcast", offsetof(BtrcNcclApi, ncclBroadcast)},
};

static bool collectiveEnsureLibrary(void) {
    pthread_mutex_lock(&collectiveLoadMutex);
    if (!collectiveLoadAttempted) {
        collectiveLoadAttempted = true;
        void* library = dlopen("libnccl.so.2", RTLD_NOW | RTLD_LOCAL);
        bool resolved = library != NULL;
        for (size_t index = 0; resolved && index < sizeof collectiveSymbols / sizeof collectiveSymbols[0]; index++) {
            /* ISO C has no conversion from an object pointer to a function
             * pointer, so the address is copied into the pointer's storage. */
            void* symbol = dlsym(library, collectiveSymbols[index].name);
            resolved = symbol != NULL;
            if (resolved) { memcpy((char*)&nccl + collectiveSymbols[index].offset, &symbol, sizeof symbol); }
        }
        collectiveUsable = resolved && nccl.ncclGetVersion(&collectiveVersion) == ncclSuccess;
    }
    bool usable = collectiveUsable;
    pthread_mutex_unlock(&collectiveLoadMutex);
    return usable;
}

static uint64_t collectiveNow(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000000000u + (uint64_t)now.tv_nsec;
}

/* From the handles Library.GPU holds to the backend's objects.
 *
 * Today these are the same objects. If the driver front comes to wrap what a
 * backend returns, these two functions are where the front's unwrap is
 * called; nothing else in this file reads a handle. A handle that is not a
 * CUDA object is refused by address comparison, never dereferenced. */
static BtrcGpuDevice* collectiveBackendDevice(BtrcGpuDevice* handle) { return btrc_gpu_cuda_is_device(handle) ? handle : NULL; }

static BtrcGpuBuffer* collectiveBackendBuffer(BtrcGpuDevice* device, BtrcGpuBuffer* handle) {
    return btrc_gpu_cuda_owns_buffer(device, handle) ? handle : NULL;
}

BtrcCudaCollective* btrcCudaCollectiveCreate(int deviceCount) {
    if (deviceCount <= 0 || !collectiveEnsureLibrary()) { return NULL; }
    BtrcCudaCollective* collective = (BtrcCudaCollective*)calloc(1u, sizeof *collective);
    if (collective == NULL) { return NULL; }
    size_t count = (size_t)deviceCount;
    collective->capacity = deviceCount;
    collective->devices = (BtrcGpuDevice**)calloc(count, sizeof *collective->devices);
    collective->buffers = (BtrcGpuBuffer**)calloc(count, sizeof *collective->buffers);
    collective->communicators = (ncclComm_t*)calloc(count, sizeof *collective->communicators);
    collective->streams = (CUstream*)calloc(count, sizeof *collective->streams);
    collective->addresses = (CUdeviceptr*)calloc(count, sizeof *collective->addresses);
    collective->fences = (BtrcGpuFence**)calloc(count, sizeof *collective->fences);
    if (collective->devices == NULL || collective->buffers == NULL || collective->communicators == NULL || collective->streams == NULL ||
        collective->addresses == NULL || collective->fences == NULL) {
        btrcCudaCollectiveClose(collective);
        return NULL;
    }
    return collective;
}

void btrcCudaCollectiveClose(BtrcCudaCollective* collective) {
    if (collective == NULL) { return; }
    if (collective->connected) {
        for (int index = 0; index < collective->count; index++) { nccl.ncclCommDestroy(collective->communicators[index]); }
    }
    free(collective->devices);
    free(collective->buffers);
    free(collective->communicators);
    free(collective->streams);
    free(collective->addresses);
    free(collective->fences);
    free(collective);
}

bool btrcCudaCollectiveAddDevice(BtrcCudaCollective* collective, BtrcGpuDevice* device) {
    BtrcGpuDevice* backend = collectiveBackendDevice(device);
    if (backend == NULL || collective->connected || collective->count == collective->capacity) { return false; }
    for (int index = 0; index < collective->count; index++) {
        if (collective->devices[index] == backend) { return false; }
    }
    collective->devices[collective->count++] = backend;
    return true;
}

bool btrcCudaCollectiveConnect(BtrcCudaCollective* collective) {
    if (collective->connected || collective->count != collective->capacity) { return false; }
    int* ordinals = (int*)calloc((size_t)collective->count, sizeof *ordinals);
    if (ordinals == NULL) { return false; }
    for (int index = 0; index < collective->count; index++) { ordinals[index] = btrc_gpu_cuda_device_ordinal(collective->devices[index]); }
    ncclResult_t result = nccl.ncclCommInitAll(collective->communicators, collective->count, ordinals);
    free(ordinals);
    if (result != ncclSuccess) {
        snprintf(collective->message, sizeof collective->message, "ncclCommInitAll: %s", nccl.ncclGetErrorString(result));
        return false;
    }
    collective->connected = true;
    return true;
}

int btrcCudaCollectiveDeviceCount(BtrcCudaCollective* collective) { return collective->count; }

bool btrcCudaCollectiveSetBuffer(BtrcCudaCollective* collective, int index, BtrcGpuBuffer* buffer) {
    if (index < 0 || index >= collective->count) { return false; }
    BtrcGpuBuffer* backend = collectiveBackendBuffer(collective->devices[index], buffer);
    if (backend == NULL) { return false; }
    collective->buffers[index] = backend;
    return true;
}

/* `rootDevice` is negative for an all-reduce. */
static int collectiveRun(BtrcCudaCollective* collective, int type, long long elementCount, int rootDevice, long long timeoutNanoseconds) {
    collective->message[0] = '\0';
    ncclDataType_t dataType = ncclFloat32;
    uint64_t elementSize = 4u;
    if (type == BTRC_GPU_BLAS_FLOAT16) {
        dataType = ncclFloat16;
        elementSize = 2u;
    } else if (type == BTRC_GPU_BLAS_BFLOAT16) {
        dataType = ncclBfloat16;
        elementSize = 2u;
        if (collectiveVersion < 21000) {
            snprintf(collective->message, sizeof collective->message, "this NCCL has no BFloat16 type; version 2.10 added it");
            return BTRC_CUDA_COLLECTIVE_FAILED;
        }
    } else if (type != BTRC_GPU_BLAS_FLOAT) {
        snprintf(collective->message, sizeof collective->message, "unknown element type %d", type);
        return BTRC_CUDA_COLLECTIVE_FAILED;
    }
    if (!collective->connected || elementCount <= 0 || rootDevice >= collective->count) {
        snprintf(collective->message, sizeof collective->message, "the collective is not connected, or the count or root device is out of range");
        return BTRC_CUDA_COLLECTIVE_FAILED;
    }
    for (int index = 0; index < collective->count; index++) {
        if (collective->buffers[index] == NULL) {
            snprintf(collective->message, sizeof collective->message, "device %d has no buffer for this operation", index);
            return BTRC_CUDA_COLLECTIVE_FAILED;
        }
    }
    uint64_t byteCount = (uint64_t)elementCount * elementSize;
    uint64_t start = collectiveNow();
    BtrcGpuError error;
    error.message[0] = '\0';

    /* Lock every device, in the order they were added, and learn where its
     * buffer lives. */
    int begun = 0;
    bool issued = true;
    for (int index = 0; issued && index < collective->count; index++) {
        uint64_t size = 0u;
        if (!btrc_gpu_cuda_external_begin(collective->devices[index], collective->buffers[index], &collective->streams[index],
                                          &collective->addresses[index], &size, &error)) {
            snprintf(collective->message, sizeof collective->message, "device %d: %.200s", index, error.message);
            issued = false;
            break;
        }
        begun++;
        if (byteCount > size) {
            snprintf(collective->message, sizeof collective->message, "device %d: %lld elements do not fit its buffer", index, elementCount);
            issued = false;
        }
    }
    if (issued) {
        ncclResult_t result = nccl.ncclGroupStart();
        for (int index = 0; result == ncclSuccess && index < collective->count; index++) {
            void* address = (void*)(uintptr_t)collective->addresses[index];
            if (rootDevice < 0) {
                result = nccl.ncclAllReduce(address, address, (size_t)elementCount, dataType, ncclSum, collective->communicators[index],
                                            collective->streams[index]);
            } else {
                result = nccl.ncclBroadcast(address, address, (size_t)elementCount, dataType, rootDevice, collective->communicators[index],
                                            collective->streams[index]);
            }
        }
        ncclResult_t ended = nccl.ncclGroupEnd();
        if (result == ncclSuccess) { result = ended; }
        if (result != ncclSuccess) {
            snprintf(collective->message, sizeof collective->message, "NCCL: %s", nccl.ncclGetErrorString(result));
            issued = false;
        }
    }
    /* Unlock every device that was locked, with a fence after the work. */
    for (int index = 0; index < begun; index++) {
        collective->fences[index] = btrc_gpu_cuda_external_end(collective->devices[index], collective->buffers[index], issued, byteCount, &error);
        if (collective->fences[index] == NULL && issued) {
            snprintf(collective->message, sizeof collective->message, "device %d: %.200s", index, error.message);
            issued = false;
        }
    }

    const BtrcGpuDriver* driver = btrc_gpu_cuda_driver();
    int outcome = issued ? BTRC_CUDA_COLLECTIVE_DONE : BTRC_CUDA_COLLECTIVE_FAILED;
    for (int index = 0; index < begun; index++) {
        BtrcGpuFence* fence = collective->fences[index];
        collective->fences[index] = NULL;
        if (fence == NULL) { continue; }
        if (outcome == BTRC_CUDA_COLLECTIVE_DONE) {
            uint64_t remaining = UINT64_MAX;
            if (timeoutNanoseconds >= 0) {
                uint64_t elapsed = collectiveNow() - start;
                remaining = elapsed >= (uint64_t)timeoutNanoseconds ? 0u : (uint64_t)timeoutNanoseconds - elapsed;
            }
            BtrcGpuFenceState state = driver->fence_wait(fence, remaining, &error);
            if (state == BTRC_GPU_FENCE_PENDING) {
                outcome = BTRC_CUDA_COLLECTIVE_TIMED_OUT;
            } else if (state == BTRC_GPU_FENCE_FAILED) {
                snprintf(collective->message, sizeof collective->message, "device %d: %.200s", index, error.message);
                outcome = BTRC_CUDA_COLLECTIVE_FAILED;
            }
        }
        driver->fence_destroy(fence);
    }
    for (int index = 0; index < collective->count; index++) { collective->buffers[index] = NULL; }
    return outcome;
}

int btrcCudaCollectiveAllReduceSum(BtrcCudaCollective* collective, int type, long long elementCount, long long timeoutNanoseconds) {
    return collectiveRun(collective, type, elementCount, -1, timeoutNanoseconds);
}

int btrcCudaCollectiveBroadcast(BtrcCudaCollective* collective, int type, long long elementCount, int rootDevice, long long timeoutNanoseconds) {
    if (rootDevice < 0) {
        snprintf(collective->message, sizeof collective->message, "the root device is out of range");
        return BTRC_CUDA_COLLECTIVE_FAILED;
    }
    return collectiveRun(collective, type, elementCount, rootDevice, timeoutNanoseconds);
}

const char* btrcCudaCollectiveError(BtrcCudaCollective* collective) { return collective->message; }

#else /* no NCCL on this target */

BtrcCudaCollective* btrcCudaCollectiveCreate(int deviceCount) {
    (void)deviceCount;
    return NULL;
}

void btrcCudaCollectiveClose(BtrcCudaCollective* collective) { (void)collective; }

bool btrcCudaCollectiveAddDevice(BtrcCudaCollective* collective, BtrcGpuDevice* device) {
    (void)collective;
    (void)device;
    return false;
}

bool btrcCudaCollectiveConnect(BtrcCudaCollective* collective) {
    (void)collective;
    return false;
}

int btrcCudaCollectiveDeviceCount(BtrcCudaCollective* collective) {
    (void)collective;
    return 0;
}

bool btrcCudaCollectiveSetBuffer(BtrcCudaCollective* collective, int index, BtrcGpuBuffer* buffer) {
    (void)collective;
    (void)index;
    (void)buffer;
    return false;
}

int btrcCudaCollectiveAllReduceSum(BtrcCudaCollective* collective, int type, long long elementCount, long long timeoutNanoseconds) {
    (void)collective;
    (void)type;
    (void)elementCount;
    (void)timeoutNanoseconds;
    return BTRC_CUDA_COLLECTIVE_FAILED;
}

int btrcCudaCollectiveBroadcast(BtrcCudaCollective* collective, int type, long long elementCount, int rootDevice, long long timeoutNanoseconds) {
    (void)collective;
    (void)type;
    (void)elementCount;
    (void)rootDevice;
    (void)timeoutNanoseconds;
    return BTRC_CUDA_COLLECTIVE_FAILED;
}

const char* btrcCudaCollectiveError(BtrcCudaCollective* collective) {
    (void)collective;
    return "";
}

#endif
