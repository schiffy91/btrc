/* The CUDA backend of the btrc GPU driver: `btrc_gpu_cuda_driver`.
 *
 * Compute only. The NVIDIA driver library is loaded at run time and every
 * entry point is declared by hand in CudaApi.h, so building this unit needs
 * no CUDA Toolkit and linking it adds no load-time dependency. On a machine
 * without the library `available()` is false and nothing else is reached.
 *
 * How the contract of btrc_gpu_driver.h is met:
 *
 *   Context.  A device uses the CUDA device's primary context, pushed around
 *             every call and popped before returning, so no thread owns a
 *             device (design decision 20). The primary context is also the
 *             one cuBLAS and NCCL use, which is why the backend does not
 *             create a context of its own.
 *   Streams.  Kernels, device-to-device copies and cuBLAS run in command
 *             order on the device's compute stream. Copies between pinned
 *             host memory and device memory run on a second, transfer stream
 *             and are ordered against the compute stream with events only
 *             where they touch memory that pending compute work uses, so an
 *             upload or a readback of other memory overlaps a running kernel.
 *   Batches.  A batch records commands and `batch_submit` replays them, so a
 *             batch can be discarded and no recording member touches the GPU.
 *   Fences.   A fence is an event recorded on the compute stream after the
 *             batch's last command and after its transfers. Waiting queries
 *             the event until a deadline on the monotonic clock.
 *   Memory.   DEVICE and SHARED bytes come from a pool that keeps every
 *             device allocation and hands freed blocks out again. SHARED,
 *             UPLOAD and READBACK bytes the host addresses are page-locked.
 *   Lifetime. Buffers and pipelines are reference counted. A submitted batch
 *             holds what it uses until its fence is known complete, so
 *             destroying an object that submitted work still uses is safe.
 *
 * Strict C11.
 */
#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "CudaBackend.h"
#include "../../../runtime/gpu/gpu_telemetry_bridge.h"

#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#include <windows.h>
#else
#include <dlfcn.h>
#include <pthread.h>
#include <time.h>
#endif

/* ------------------------------------------------------------------ */
/* Platform: a mutex, the monotonic clock, a sleep and a library loader */
/* ------------------------------------------------------------------ */

#if defined(_WIN32)

typedef SRWLOCK CudaMutex;
#define CUDA_MUTEX_INITIALIZER SRWLOCK_INIT

static void cudaMutexInit(CudaMutex* mutex) { InitializeSRWLock(mutex); }
static void cudaMutexDestroy(CudaMutex* mutex) { (void)mutex; }
static void cudaMutexLock(CudaMutex* mutex) { AcquireSRWLockExclusive(mutex); }
static void cudaMutexUnlock(CudaMutex* mutex) { ReleaseSRWLockExclusive(mutex); }

static uint64_t cudaNow(void) {
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&counter);
    uint64_t ticks = (uint64_t)counter.QuadPart;
    uint64_t rate = (uint64_t)frequency.QuadPart;
    return (ticks / rate) * 1000000000u + ((ticks % rate) * 1000000000u) / rate;
}

static void cudaSleep(uint64_t nanoseconds) { Sleep((DWORD)((nanoseconds + 999999u) / 1000000u)); }

static void* cudaOpenDriverLibrary(void) { return (void*)LoadLibraryA("nvcuda.dll"); }

static void* cudaOpenBlasLibrary(void) {
    HMODULE library = LoadLibraryA("cublas64_13.dll");
    if (library == NULL) { library = LoadLibraryA("cublas64_12.dll"); }
    if (library == NULL) { library = LoadLibraryA("cublas64_11.dll"); }
    return (void*)library;
}

static bool cudaResolve(void* library, const char* name, void* slot) {
    FARPROC symbol = GetProcAddress((HMODULE)library, name);
    if (symbol == NULL) { return false; }
    memcpy(slot, &symbol, sizeof symbol);
    return true;
}

#else

typedef pthread_mutex_t CudaMutex;
#define CUDA_MUTEX_INITIALIZER PTHREAD_MUTEX_INITIALIZER

static void cudaMutexInit(CudaMutex* mutex) { pthread_mutex_init(mutex, NULL); }
static void cudaMutexDestroy(CudaMutex* mutex) { pthread_mutex_destroy(mutex); }
static void cudaMutexLock(CudaMutex* mutex) { pthread_mutex_lock(mutex); }
static void cudaMutexUnlock(CudaMutex* mutex) { pthread_mutex_unlock(mutex); }

static uint64_t cudaNow(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000000000u + (uint64_t)now.tv_nsec;
}

static void cudaSleep(uint64_t nanoseconds) {
    struct timespec duration;
    duration.tv_sec = (time_t)(nanoseconds / 1000000000u);
    duration.tv_nsec = (long)(nanoseconds % 1000000000u);
    nanosleep(&duration, NULL);
}

static void* cudaOpenDriverLibrary(void) {
    void* library = dlopen("libcuda.so.1", RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) { library = dlopen("libcuda.so", RTLD_NOW | RTLD_LOCAL); }
    return library;
}

static void* cudaOpenBlasLibrary(void) {
    void* library = dlopen("libcublas.so.13", RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) { library = dlopen("libcublas.so.12", RTLD_NOW | RTLD_LOCAL); }
    if (library == NULL) { library = dlopen("libcublas.so.11", RTLD_NOW | RTLD_LOCAL); }
    if (library == NULL) { library = dlopen("libcublas.so", RTLD_NOW | RTLD_LOCAL); }
    return library;
}

/* ISO C has no conversion from an object pointer to a function pointer, so
 * the address is copied into the function pointer's storage, as POSIX
 * recommends for dlsym. */
static bool cudaResolve(void* library, const char* name, void* slot) {
    void* symbol = dlsym(library, name);
    if (symbol == NULL) { return false; }
    memcpy(slot, &symbol, sizeof symbol);
    return true;
}

#endif

/* ------------------------------------------------------------------ */
/* Records                                                             */
/* ------------------------------------------------------------------ */

#define CUDA_DEVICE_MAGIC 0x43554456u /* "CUDV" */
#define CUDA_BLOCK_ALIGNMENT 256u
#define CUDA_SLAB_SIZE (32ull << 20)
#define CUDA_SMALL_LIMIT (4ull << 20)
#define CUDA_LARGE_GRANULE (1ull << 20)
#define CUDA_CLASS_COUNT 32u
#define CUDA_MAX_KERNEL_PARAMETER_BYTES 4096u
#define CUDA_NO_RANGE UINT64_MAX

/* One CUDA allocation that small blocks are cut from. */
typedef struct CudaSlab {
    CUdeviceptr base;
    uint64_t capacity;
    uint64_t used;
    uint32_t liveBlocks;
    struct CudaSlab* next;
} CudaSlab;

/* A range of device memory. It outlives the buffers that use it: a freed
 * block returns to the pool with the record of the last work that touched
 * it, so the next buffer inherits the ordering that work still needs. */
typedef struct CudaBlock {
    CUdeviceptr address;
    uint64_t size;
    CudaSlab* slab;            /* NULL for a block that is its own allocation */
    uint32_t sizeClass;
    uint64_t computeSerial;    /* last submission whose compute work uses it */
    uint64_t computeSequence;  /* position of that work on the compute stream */
    uint64_t transferSerial;   /* last submission with a transfer touching it */
    uint64_t transferSequence; /* position of that transfer on the transfer stream */
    struct CudaBlock* next;
} CudaBlock;

typedef struct CudaPool {
    CudaSlab* slabs;
    CudaBlock* classes[CUDA_CLASS_COUNT];
    CudaBlock* large;
} CudaPool;

struct BtrcGpuBuffer {
    BtrcGpuDevice* device;
    uint64_t size;
    uint32_t usage;
    uint32_t storage;
    CudaBlock* block;       /* device memory, or NULL while only the host holds the bytes */
    void* host;             /* page-locked host memory, or NULL for DEVICE storage */
    uint64_t dirtyBegin;    /* host bytes the device has not seen: [begin, end) */
    uint64_t dirtyEnd;
    uint64_t writtenBegin;  /* device bytes the batch being replayed wrote */
    uint64_t writtenEnd;
    uint32_t references;
    bool live;
    BtrcGpuBuffer* previous;
    BtrcGpuBuffer* next;
};

typedef struct CudaOwnedShader {
    BtrcGpuShaderDescriptor descriptor;
    char* name;
    BtrcGpuBindingDescriptor* bindings;
    char** bindingNames;
    uint32_t bindingCount;
} CudaOwnedShader;

struct BtrcGpuPipeline {
    BtrcGpuDevice* device;
    const BtrcGpuShaderDescriptor* shader;
    CudaOwnedShader* ownedShader; /* heap-allocated descriptor owned by fused pipelines */
    CUmodule module;
    CUfunction function;
    uint32_t uniformSize;
    bool hasUniformBlock;
    uint32_t bufferCount;
    uint32_t bufferSlots[BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t bufferAccess[BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t references;
};

typedef enum CudaCommandKind {
    CUDA_COMMAND_DISPATCH = 1,
    CUDA_COMMAND_COPY = 2,
    CUDA_COMMAND_GEMM = 3
} CudaCommandKind;

typedef struct CudaDispatch {
    BtrcGpuPipeline* pipeline;
    void* uniforms; /* a copy of the caller's uniform block image */
    uint32_t grid[3];
    BtrcGpuBuffer* buffers[BTRC_GPU_MAX_BINDING_SLOTS];
    uint64_t offsets[BTRC_GPU_MAX_BINDING_SLOTS];
    uint64_t sizes[BTRC_GPU_MAX_BINDING_SLOTS];
} CudaDispatch;

typedef struct CudaCopy {
    BtrcGpuBuffer* source;
    uint64_t sourceOffset;
    BtrcGpuBuffer* destination;
    uint64_t destinationOffset;
    uint64_t size;
} CudaCopy;

typedef struct CudaCommand {
    uint32_t kind;
    union {
        CudaDispatch dispatch;
        CudaCopy copy;
        BtrcGpuBlasGemm gemm;
    } as;
} CudaCommand;

typedef struct CudaEvents {
    CUevent* items;
    uint32_t count;
    uint32_t capacity;
} CudaEvents;

/* One submitted batch, or one piece of external stream work. */
typedef struct CudaSubmission {
    uint64_t serial;
    CUevent startEvent;  /* optional timing start event when telemetry is active */
    CUevent event;
    uint64_t submitNs;   /* monotonic fallback timestamp when telemetry is active */
    bool trackTelemetry; /* true when GPU telemetry was active at submission */
    CudaEvents events;   /* cross-stream waits recorded for this submission */
    CudaCommand* commands;
    uint32_t commandCount;
    BtrcGpuBuffer* external;
    uint32_t state; /* BtrcGpuFenceState */
    bool failed;    /* a command could not be issued; reported when the event completes */
    BtrcGpuError error;
    uint32_t references;
    struct CudaSubmission* next;
} CudaSubmission;

struct BtrcGpuFence {
    BtrcGpuDevice* device;
    CudaSubmission* submission;
};

struct BtrcGpuBatch {
    BtrcGpuDevice* device;
    CudaCommand* commands;
    uint32_t count;
    uint32_t capacity;
};

struct BtrcGpuDevice {
    uint32_t magic;
    CudaMutex mutex;
    int ordinal;
    CUdevice handle;
    CUcontext context;
    CUstream computeStream;
    CUstream transferStream;
    BtrcGpuDeviceInfo info;
    uint32_t maxGrid[3];
    bool lost;
    BtrcGpuError lostError;

    uint64_t submitSerial;
    uint64_t completedSerial;
    uint64_t computeSequence;
    uint64_t transferSequence;
    uint64_t computeWaitedTransfer; /* the compute stream waits for transfers up to here */
    uint64_t transferWaitedCompute; /* the transfer stream waits for compute work up to here */
    CudaSubmission* pendingHead;
    CudaSubmission* pendingTail;
    CudaEvents looseEvents; /* events recorded outside a submission; the next one adopts them */

    CudaPool pool;
    BtrcGpuBuffer* buffers;
    BtrcGpuCudaStatistics statistics;
    atomic_uint_fast64_t allocatedBytes;

    cublasHandle_t blas;
    bool blasFloat16;
    bool blasBFloat16;

    BtrcGpuDevice* nextDevice;
};

/* Process-wide: the loaded libraries and the open devices. */
static CudaMutex cudaGlobalMutex = CUDA_MUTEX_INITIALIZER;
static bool cudaLoadAttempted;
static bool cudaUsable;
static int cudaDeviceCount;
static char cudaUnavailableReason[160];
static BtrcCudaApi cuda;
static bool cudaBlasAttempted;
static bool cudaBlasUsable;
static BtrcCublasApi cublas;
static BtrcGpuDevice* cudaDevices;

/* ------------------------------------------------------------------ */
/* Errors                                                              */
/* ------------------------------------------------------------------ */

typedef struct CudaErrorName {
    int code;
    const char* name;
} CudaErrorName;

static const CudaErrorName cudaErrorNames[] = {
    {CUDA_SUCCESS, "CUDA_SUCCESS"},
    {CUDA_ERROR_INVALID_VALUE, "CUDA_ERROR_INVALID_VALUE"},
    {CUDA_ERROR_OUT_OF_MEMORY, "CUDA_ERROR_OUT_OF_MEMORY"},
    {CUDA_ERROR_NOT_INITIALIZED, "CUDA_ERROR_NOT_INITIALIZED"},
    {CUDA_ERROR_DEINITIALIZED, "CUDA_ERROR_DEINITIALIZED"},
    {CUDA_ERROR_PROFILER_DISABLED, "CUDA_ERROR_PROFILER_DISABLED"},
    {CUDA_ERROR_PROFILER_NOT_INITIALIZED, "CUDA_ERROR_PROFILER_NOT_INITIALIZED"},
    {CUDA_ERROR_PROFILER_ALREADY_STARTED, "CUDA_ERROR_PROFILER_ALREADY_STARTED"},
    {CUDA_ERROR_PROFILER_ALREADY_STOPPED, "CUDA_ERROR_PROFILER_ALREADY_STOPPED"},
    {CUDA_ERROR_STUB_LIBRARY, "CUDA_ERROR_STUB_LIBRARY"},
    {CUDA_ERROR_DEVICE_UNAVAILABLE, "CUDA_ERROR_DEVICE_UNAVAILABLE"},
    {CUDA_ERROR_NO_DEVICE, "CUDA_ERROR_NO_DEVICE"},
    {CUDA_ERROR_INVALID_DEVICE, "CUDA_ERROR_INVALID_DEVICE"},
    {CUDA_ERROR_DEVICE_NOT_LICENSED, "CUDA_ERROR_DEVICE_NOT_LICENSED"},
    {CUDA_ERROR_INVALID_IMAGE, "CUDA_ERROR_INVALID_IMAGE"},
    {CUDA_ERROR_INVALID_CONTEXT, "CUDA_ERROR_INVALID_CONTEXT"},
    {CUDA_ERROR_CONTEXT_ALREADY_CURRENT, "CUDA_ERROR_CONTEXT_ALREADY_CURRENT"},
    {CUDA_ERROR_MAP_FAILED, "CUDA_ERROR_MAP_FAILED"},
    {CUDA_ERROR_UNMAP_FAILED, "CUDA_ERROR_UNMAP_FAILED"},
    {CUDA_ERROR_ARRAY_IS_MAPPED, "CUDA_ERROR_ARRAY_IS_MAPPED"},
    {CUDA_ERROR_ALREADY_MAPPED, "CUDA_ERROR_ALREADY_MAPPED"},
    {CUDA_ERROR_NO_BINARY_FOR_GPU, "CUDA_ERROR_NO_BINARY_FOR_GPU"},
    {CUDA_ERROR_ALREADY_ACQUIRED, "CUDA_ERROR_ALREADY_ACQUIRED"},
    {CUDA_ERROR_NOT_MAPPED, "CUDA_ERROR_NOT_MAPPED"},
    {CUDA_ERROR_NOT_MAPPED_AS_ARRAY, "CUDA_ERROR_NOT_MAPPED_AS_ARRAY"},
    {CUDA_ERROR_NOT_MAPPED_AS_POINTER, "CUDA_ERROR_NOT_MAPPED_AS_POINTER"},
    {CUDA_ERROR_ECC_UNCORRECTABLE, "CUDA_ERROR_ECC_UNCORRECTABLE"},
    {CUDA_ERROR_UNSUPPORTED_LIMIT, "CUDA_ERROR_UNSUPPORTED_LIMIT"},
    {CUDA_ERROR_CONTEXT_ALREADY_IN_USE, "CUDA_ERROR_CONTEXT_ALREADY_IN_USE"},
    {CUDA_ERROR_PEER_ACCESS_UNSUPPORTED, "CUDA_ERROR_PEER_ACCESS_UNSUPPORTED"},
    {CUDA_ERROR_INVALID_PTX, "CUDA_ERROR_INVALID_PTX"},
    {CUDA_ERROR_INVALID_GRAPHICS_CONTEXT, "CUDA_ERROR_INVALID_GRAPHICS_CONTEXT"},
    {CUDA_ERROR_NVLINK_UNCORRECTABLE, "CUDA_ERROR_NVLINK_UNCORRECTABLE"},
    {CUDA_ERROR_JIT_COMPILER_NOT_FOUND, "CUDA_ERROR_JIT_COMPILER_NOT_FOUND"},
    {CUDA_ERROR_UNSUPPORTED_PTX_VERSION, "CUDA_ERROR_UNSUPPORTED_PTX_VERSION"},
    {CUDA_ERROR_JIT_COMPILATION_DISABLED, "CUDA_ERROR_JIT_COMPILATION_DISABLED"},
    {CUDA_ERROR_UNSUPPORTED_EXEC_AFFINITY, "CUDA_ERROR_UNSUPPORTED_EXEC_AFFINITY"},
    {CUDA_ERROR_UNSUPPORTED_DEVSIDE_SYNC, "CUDA_ERROR_UNSUPPORTED_DEVSIDE_SYNC"},
    {CUDA_ERROR_INVALID_SOURCE, "CUDA_ERROR_INVALID_SOURCE"},
    {CUDA_ERROR_FILE_NOT_FOUND, "CUDA_ERROR_FILE_NOT_FOUND"},
    {CUDA_ERROR_SHARED_OBJECT_SYMBOL_NOT_FOUND, "CUDA_ERROR_SHARED_OBJECT_SYMBOL_NOT_FOUND"},
    {CUDA_ERROR_SHARED_OBJECT_INIT_FAILED, "CUDA_ERROR_SHARED_OBJECT_INIT_FAILED"},
    {CUDA_ERROR_OPERATING_SYSTEM, "CUDA_ERROR_OPERATING_SYSTEM"},
    {CUDA_ERROR_INVALID_HANDLE, "CUDA_ERROR_INVALID_HANDLE"},
    {CUDA_ERROR_ILLEGAL_STATE, "CUDA_ERROR_ILLEGAL_STATE"},
    {CUDA_ERROR_LOSSY_QUERY, "CUDA_ERROR_LOSSY_QUERY"},
    {CUDA_ERROR_NOT_FOUND, "CUDA_ERROR_NOT_FOUND"},
    {CUDA_ERROR_NOT_READY, "CUDA_ERROR_NOT_READY"},
    {CUDA_ERROR_ILLEGAL_ADDRESS, "CUDA_ERROR_ILLEGAL_ADDRESS"},
    {CUDA_ERROR_LAUNCH_OUT_OF_RESOURCES, "CUDA_ERROR_LAUNCH_OUT_OF_RESOURCES"},
    {CUDA_ERROR_LAUNCH_TIMEOUT, "CUDA_ERROR_LAUNCH_TIMEOUT"},
    {CUDA_ERROR_LAUNCH_INCOMPATIBLE_TEXTURING, "CUDA_ERROR_LAUNCH_INCOMPATIBLE_TEXTURING"},
    {CUDA_ERROR_PEER_ACCESS_ALREADY_ENABLED, "CUDA_ERROR_PEER_ACCESS_ALREADY_ENABLED"},
    {CUDA_ERROR_PEER_ACCESS_NOT_ENABLED, "CUDA_ERROR_PEER_ACCESS_NOT_ENABLED"},
    {CUDA_ERROR_PRIMARY_CONTEXT_ACTIVE, "CUDA_ERROR_PRIMARY_CONTEXT_ACTIVE"},
    {CUDA_ERROR_CONTEXT_IS_DESTROYED, "CUDA_ERROR_CONTEXT_IS_DESTROYED"},
    {CUDA_ERROR_ASSERT, "CUDA_ERROR_ASSERT"},
    {CUDA_ERROR_TOO_MANY_PEERS, "CUDA_ERROR_TOO_MANY_PEERS"},
    {CUDA_ERROR_HOST_MEMORY_ALREADY_REGISTERED, "CUDA_ERROR_HOST_MEMORY_ALREADY_REGISTERED"},
    {CUDA_ERROR_HOST_MEMORY_NOT_REGISTERED, "CUDA_ERROR_HOST_MEMORY_NOT_REGISTERED"},
    {CUDA_ERROR_HARDWARE_STACK_ERROR, "CUDA_ERROR_HARDWARE_STACK_ERROR"},
    {CUDA_ERROR_ILLEGAL_INSTRUCTION, "CUDA_ERROR_ILLEGAL_INSTRUCTION"},
    {CUDA_ERROR_MISALIGNED_ADDRESS, "CUDA_ERROR_MISALIGNED_ADDRESS"},
    {CUDA_ERROR_INVALID_ADDRESS_SPACE, "CUDA_ERROR_INVALID_ADDRESS_SPACE"},
    {CUDA_ERROR_INVALID_PC, "CUDA_ERROR_INVALID_PC"},
    {CUDA_ERROR_LAUNCH_FAILED, "CUDA_ERROR_LAUNCH_FAILED"},
    {CUDA_ERROR_COOPERATIVE_LAUNCH_TOO_LARGE, "CUDA_ERROR_COOPERATIVE_LAUNCH_TOO_LARGE"},
    {CUDA_ERROR_NOT_PERMITTED, "CUDA_ERROR_NOT_PERMITTED"},
    {CUDA_ERROR_NOT_SUPPORTED, "CUDA_ERROR_NOT_SUPPORTED"},
    {CUDA_ERROR_SYSTEM_NOT_READY, "CUDA_ERROR_SYSTEM_NOT_READY"},
    {CUDA_ERROR_SYSTEM_DRIVER_MISMATCH, "CUDA_ERROR_SYSTEM_DRIVER_MISMATCH"},
    {CUDA_ERROR_COMPAT_NOT_SUPPORTED_ON_DEVICE, "CUDA_ERROR_COMPAT_NOT_SUPPORTED_ON_DEVICE"},
    {CUDA_ERROR_MPS_CONNECTION_FAILED, "CUDA_ERROR_MPS_CONNECTION_FAILED"},
    {CUDA_ERROR_MPS_RPC_FAILURE, "CUDA_ERROR_MPS_RPC_FAILURE"},
    {CUDA_ERROR_MPS_SERVER_NOT_READY, "CUDA_ERROR_MPS_SERVER_NOT_READY"},
    {CUDA_ERROR_MPS_MAX_CLIENTS_REACHED, "CUDA_ERROR_MPS_MAX_CLIENTS_REACHED"},
    {CUDA_ERROR_MPS_MAX_CONNECTIONS_REACHED, "CUDA_ERROR_MPS_MAX_CONNECTIONS_REACHED"},
    {CUDA_ERROR_MPS_CLIENT_TERMINATED, "CUDA_ERROR_MPS_CLIENT_TERMINATED"},
    {CUDA_ERROR_CDP_NOT_SUPPORTED, "CUDA_ERROR_CDP_NOT_SUPPORTED"},
    {CUDA_ERROR_CDP_VERSION_MISMATCH, "CUDA_ERROR_CDP_VERSION_MISMATCH"},
    {CUDA_ERROR_STREAM_CAPTURE_UNSUPPORTED, "CUDA_ERROR_STREAM_CAPTURE_UNSUPPORTED"},
    {CUDA_ERROR_STREAM_CAPTURE_INVALIDATED, "CUDA_ERROR_STREAM_CAPTURE_INVALIDATED"},
    {CUDA_ERROR_STREAM_CAPTURE_MERGE, "CUDA_ERROR_STREAM_CAPTURE_MERGE"},
    {CUDA_ERROR_STREAM_CAPTURE_UNMATCHED, "CUDA_ERROR_STREAM_CAPTURE_UNMATCHED"},
    {CUDA_ERROR_STREAM_CAPTURE_UNJOINED, "CUDA_ERROR_STREAM_CAPTURE_UNJOINED"},
    {CUDA_ERROR_STREAM_CAPTURE_ISOLATION, "CUDA_ERROR_STREAM_CAPTURE_ISOLATION"},
    {CUDA_ERROR_STREAM_CAPTURE_IMPLICIT, "CUDA_ERROR_STREAM_CAPTURE_IMPLICIT"},
    {CUDA_ERROR_CAPTURED_EVENT, "CUDA_ERROR_CAPTURED_EVENT"},
    {CUDA_ERROR_STREAM_CAPTURE_WRONG_THREAD, "CUDA_ERROR_STREAM_CAPTURE_WRONG_THREAD"},
    {CUDA_ERROR_TIMEOUT, "CUDA_ERROR_TIMEOUT"},
    {CUDA_ERROR_GRAPH_EXEC_UPDATE_FAILURE, "CUDA_ERROR_GRAPH_EXEC_UPDATE_FAILURE"},
    {CUDA_ERROR_EXTERNAL_DEVICE, "CUDA_ERROR_EXTERNAL_DEVICE"},
    {CUDA_ERROR_INVALID_CLUSTER_SIZE, "CUDA_ERROR_INVALID_CLUSTER_SIZE"},
    {CUDA_ERROR_FUNCTION_NOT_LOADED, "CUDA_ERROR_FUNCTION_NOT_LOADED"},
    {CUDA_ERROR_INVALID_RESOURCE_TYPE, "CUDA_ERROR_INVALID_RESOURCE_TYPE"},
    {CUDA_ERROR_INVALID_RESOURCE_CONFIGURATION, "CUDA_ERROR_INVALID_RESOURCE_CONFIGURATION"},
    {CUDA_ERROR_UNKNOWN, "CUDA_ERROR_UNKNOWN"},
};

static const CudaErrorName cublasErrorNames[] = {
    {CUBLAS_STATUS_SUCCESS, "CUBLAS_STATUS_SUCCESS"},
    {CUBLAS_STATUS_NOT_INITIALIZED, "CUBLAS_STATUS_NOT_INITIALIZED"},
    {CUBLAS_STATUS_ALLOC_FAILED, "CUBLAS_STATUS_ALLOC_FAILED"},
    {CUBLAS_STATUS_INVALID_VALUE, "CUBLAS_STATUS_INVALID_VALUE"},
    {CUBLAS_STATUS_ARCH_MISMATCH, "CUBLAS_STATUS_ARCH_MISMATCH"},
    {CUBLAS_STATUS_MAPPING_ERROR, "CUBLAS_STATUS_MAPPING_ERROR"},
    {CUBLAS_STATUS_EXECUTION_FAILED, "CUBLAS_STATUS_EXECUTION_FAILED"},
    {CUBLAS_STATUS_INTERNAL_ERROR, "CUBLAS_STATUS_INTERNAL_ERROR"},
    {CUBLAS_STATUS_NOT_SUPPORTED, "CUBLAS_STATUS_NOT_SUPPORTED"},
    {CUBLAS_STATUS_LICENSE_ERROR, "CUBLAS_STATUS_LICENSE_ERROR"},
};

static const char* cudaLookupName(const CudaErrorName* names, size_t count, int code, char* scratch, size_t scratchSize) {
    for (size_t index = 0; index < count; index++) {
        if (names[index].code == code) { return names[index].name; }
    }
    snprintf(scratch, scratchSize, "error %d", code);
    return scratch;
}

static void cudaFail(BtrcGpuError* error, BtrcGpuStatus status, const char* format, ...) {
    if (error == NULL) { return; }
    va_list arguments;
    va_start(arguments, format);
    error->status = status;
    vsnprintf(error->message, sizeof error->message, format, arguments);
    va_end(arguments);
}

/* The errors after which CUDA leaves the context unusable. */
static bool cudaResultLosesDevice(CUresult result) {
    switch (result) {
    case CUDA_ERROR_DEINITIALIZED:
    case CUDA_ERROR_CONTEXT_IS_DESTROYED:
    case CUDA_ERROR_ECC_UNCORRECTABLE:
    case CUDA_ERROR_NVLINK_UNCORRECTABLE:
    case CUDA_ERROR_ILLEGAL_ADDRESS:
    case CUDA_ERROR_LAUNCH_TIMEOUT:
    case CUDA_ERROR_ASSERT:
    case CUDA_ERROR_HARDWARE_STACK_ERROR:
    case CUDA_ERROR_ILLEGAL_INSTRUCTION:
    case CUDA_ERROR_MISALIGNED_ADDRESS:
    case CUDA_ERROR_INVALID_ADDRESS_SPACE:
    case CUDA_ERROR_INVALID_PC:
    case CUDA_ERROR_LAUNCH_FAILED:
        return true;
    default:
        return false;
    }
}

static BtrcGpuStatus cudaStatusOf(CUresult result) {
    if (cudaResultLosesDevice(result)) { return BTRC_GPU_DEVICE_LOST; }
    switch (result) {
    case CUDA_ERROR_OUT_OF_MEMORY:
        return BTRC_GPU_OUT_OF_MEMORY;
    case CUDA_ERROR_NOT_SUPPORTED:
    case CUDA_ERROR_UNSUPPORTED_LIMIT:
        return BTRC_GPU_UNSUPPORTED;
    case CUDA_ERROR_INVALID_PTX:
    case CUDA_ERROR_INVALID_IMAGE:
    case CUDA_ERROR_INVALID_SOURCE:
    case CUDA_ERROR_NO_BINARY_FOR_GPU:
    case CUDA_ERROR_UNSUPPORTED_PTX_VERSION:
    case CUDA_ERROR_JIT_COMPILER_NOT_FOUND:
    case CUDA_ERROR_JIT_COMPILATION_DISABLED:
        return BTRC_GPU_SHADER_REJECTED;
    case CUDA_ERROR_NO_DEVICE:
    case CUDA_ERROR_INVALID_DEVICE:
    case CUDA_ERROR_DEVICE_UNAVAILABLE:
    case CUDA_ERROR_SYSTEM_NOT_READY:
    case CUDA_ERROR_SYSTEM_DRIVER_MISMATCH:
    case CUDA_ERROR_STUB_LIBRARY:
        return BTRC_GPU_UNAVAILABLE;
    default:
        return BTRC_GPU_INTERNAL;
    }
}

/* Fills `error` with the call and the CUDA error's name. */
static bool cudaCheck(BtrcGpuError* error, CUresult result, const char* call) {
    if (result == CUDA_SUCCESS) { return true; }
    BtrcGpuStatus status = cudaStatusOf(result);
    if (result != CUDA_ERROR_NOT_READY && result != CUDA_ERROR_TIMEOUT) {
        btrcGpuTelemetryEmitError((int32_t)status);
    }
    char scratch[32];
    const char* name = cudaLookupName(cudaErrorNames, sizeof cudaErrorNames / sizeof cudaErrorNames[0], (int)result, scratch, sizeof scratch);
    cudaFail(error, status, "%s: %s", call, name);
    return false;
}

/* ------------------------------------------------------------------ */
/* Loading the vendor libraries                                        */
/* ------------------------------------------------------------------ */

typedef struct CudaSymbol {
    const char* name;
    size_t offset;
} CudaSymbol;

#define CUDA_SYMBOL(member, exported) {exported, offsetof(BtrcCudaApi, member)}
#define CUBLAS_SYMBOL(member, exported) {exported, offsetof(BtrcCublasApi, member)}

static const CudaSymbol cudaSymbols[] = {
    CUDA_SYMBOL(cuInit, "cuInit"),
    CUDA_SYMBOL(cuDeviceGetCount, "cuDeviceGetCount"),
    CUDA_SYMBOL(cuDeviceGet, "cuDeviceGet"),
    CUDA_SYMBOL(cuDeviceGetName, "cuDeviceGetName"),
    CUDA_SYMBOL(cuDeviceTotalMem, "cuDeviceTotalMem_v2"),
    CUDA_SYMBOL(cuDeviceGetAttribute, "cuDeviceGetAttribute"),
    CUDA_SYMBOL(cuDevicePrimaryCtxRetain, "cuDevicePrimaryCtxRetain"),
    CUDA_SYMBOL(cuDevicePrimaryCtxRelease, "cuDevicePrimaryCtxRelease_v2"),
    CUDA_SYMBOL(cuCtxPushCurrent, "cuCtxPushCurrent_v2"),
    CUDA_SYMBOL(cuCtxPopCurrent, "cuCtxPopCurrent_v2"),
    CUDA_SYMBOL(cuMemAlloc, "cuMemAlloc_v2"),
    CUDA_SYMBOL(cuMemFree, "cuMemFree_v2"),
    CUDA_SYMBOL(cuMemHostAlloc, "cuMemHostAlloc"),
    CUDA_SYMBOL(cuMemFreeHost, "cuMemFreeHost"),
    CUDA_SYMBOL(cuMemcpyHtoDAsync, "cuMemcpyHtoDAsync_v2"),
    CUDA_SYMBOL(cuMemcpyDtoHAsync, "cuMemcpyDtoHAsync_v2"),
    CUDA_SYMBOL(cuMemcpyDtoDAsync, "cuMemcpyDtoDAsync_v2"),
    CUDA_SYMBOL(cuMemsetD8Async, "cuMemsetD8Async"),
    CUDA_SYMBOL(cuStreamCreate, "cuStreamCreate"),
    CUDA_SYMBOL(cuStreamDestroy, "cuStreamDestroy_v2"),
    CUDA_SYMBOL(cuStreamSynchronize, "cuStreamSynchronize"),
    CUDA_SYMBOL(cuStreamWaitEvent, "cuStreamWaitEvent"),
    CUDA_SYMBOL(cuEventCreate, "cuEventCreate"),
    CUDA_SYMBOL(cuEventRecord, "cuEventRecord"),
    CUDA_SYMBOL(cuEventQuery, "cuEventQuery"),
    CUDA_SYMBOL(cuEventDestroy, "cuEventDestroy_v2"),
    CUDA_SYMBOL(cuModuleLoadDataEx, "cuModuleLoadDataEx"),
    CUDA_SYMBOL(cuModuleUnload, "cuModuleUnload"),
    CUDA_SYMBOL(cuModuleGetFunction, "cuModuleGetFunction"),
    CUDA_SYMBOL(cuLaunchKernel, "cuLaunchKernel"),
};

static const CudaSymbol cublasSymbols[] = {
    CUBLAS_SYMBOL(cublasCreate, "cublasCreate_v2"),
    CUBLAS_SYMBOL(cublasDestroy, "cublasDestroy_v2"),
    CUBLAS_SYMBOL(cublasSetStream, "cublasSetStream_v2"),
    CUBLAS_SYMBOL(cublasSgemm, "cublasSgemm_v2"),
    CUBLAS_SYMBOL(cublasSgemmStridedBatched, "cublasSgemmStridedBatched"),
    CUBLAS_SYMBOL(cublasGemmEx, "cublasGemmEx"),
    CUBLAS_SYMBOL(cublasGemmStridedBatchedEx, "cublasGemmStridedBatchedEx"),
};

static bool cudaResolveAll(void* library, void* api, const CudaSymbol* symbols, size_t count, const char** missing) {
    for (size_t index = 0; index < count; index++) {
        if (!cudaResolve(library, symbols[index].name, (char*)api + symbols[index].offset)) {
            *missing = symbols[index].name;
            return false;
        }
    }
    return true;
}

/* Loads libcuda once and counts the devices. Later calls only read the
 * recorded answer. */
static bool cudaEnsureLibrary(void) {
    cudaMutexLock(&cudaGlobalMutex);
    if (!cudaLoadAttempted) {
        cudaLoadAttempted = true;
        void* library = cudaOpenDriverLibrary();
        const char* missing = NULL;
        if (library == NULL) {
            snprintf(cudaUnavailableReason, sizeof cudaUnavailableReason, "the NVIDIA driver library (libcuda) is not installed");
        } else if (!cudaResolveAll(library, &cuda, cudaSymbols, sizeof cudaSymbols / sizeof cudaSymbols[0], &missing)) {
            snprintf(cudaUnavailableReason, sizeof cudaUnavailableReason, "the NVIDIA driver library does not export %s", missing);
        } else {
            /* Optional: enables hardware GPU timing when the driver exports it. */
            (void)cudaResolve(library, "cuEventElapsedTime", &cuda.cuEventElapsedTime);
            BtrcGpuError error;
            int count = 0;
            if (!cudaCheck(&error, cuda.cuInit(0u), "cuInit") || !cudaCheck(&error, cuda.cuDeviceGetCount(&count), "cuDeviceGetCount")) {
                snprintf(cudaUnavailableReason, sizeof cudaUnavailableReason, "%.150s", error.message);
            } else if (count <= 0) {
                snprintf(cudaUnavailableReason, sizeof cudaUnavailableReason, "no CUDA device is present");
            } else {
                cudaDeviceCount = count;
                cudaUsable = true;
            }
        }
    }
    bool usable = cudaUsable;
    cudaMutexUnlock(&cudaGlobalMutex);
    return usable;
}

static bool cudaEnsureBlasLibrary(void) {
    cudaMutexLock(&cudaGlobalMutex);
    if (!cudaBlasAttempted) {
        cudaBlasAttempted = true;
        void* library = cudaOpenBlasLibrary();
        const char* missing = NULL;
        cudaBlasUsable = library != NULL && cudaResolveAll(library, &cublas, cublasSymbols, sizeof cublasSymbols / sizeof cublasSymbols[0], &missing);
    }
    bool usable = cudaBlasUsable;
    cudaMutexUnlock(&cudaGlobalMutex);
    return usable;
}

static bool cudaAvailable(void) { return cudaEnsureLibrary(); }

/* ------------------------------------------------------------------ */
/* Entering a device                                                   */
/* ------------------------------------------------------------------ */

/* Takes the device and makes its context current on this thread. */
static bool cudaEnter(BtrcGpuDevice* device, BtrcGpuError* error) {
    cudaMutexLock(&device->mutex);
    if (!cudaCheck(error, cuda.cuCtxPushCurrent(device->context), "cuCtxPushCurrent")) {
        cudaMutexUnlock(&device->mutex);
        return false;
    }
    return true;
}

static void cudaLeave(BtrcGpuDevice* device) {
    CUcontext previous = NULL;
    cuda.cuCtxPopCurrent(&previous);
    cudaMutexUnlock(&device->mutex);
}

static void cudaMarkLost(BtrcGpuDevice* device, const BtrcGpuError* cause) {
    if (device->lost) { return; }
    device->lost = true;
    device->lostError.status = BTRC_GPU_DEVICE_LOST;
    snprintf(device->lostError.message, sizeof device->lostError.message, "the CUDA device was lost: %.200s", cause->message);
}

static bool cudaRefuseLost(BtrcGpuDevice* device, BtrcGpuError* error) {
    if (!device->lost) { return false; }
    if (error != NULL) { *error = device->lostError; }
    return true;
}

/* ------------------------------------------------------------------ */
/* Events and cross-stream ordering                                    */
/* ------------------------------------------------------------------ */

static bool cudaEventsPush(CudaEvents* events, CUevent event) {
    if (events->count == events->capacity) {
        uint32_t capacity = events->capacity == 0u ? 4u : events->capacity * 2u;
        CUevent* items = (CUevent*)realloc(events->items, (size_t)capacity * sizeof *items);
        if (items == NULL) { return false; }
        events->items = items;
        events->capacity = capacity;
    }
    events->items[events->count++] = event;
    return true;
}

static void cudaEventsDestroy(CudaEvents* events) {
    for (uint32_t index = 0; index < events->count; index++) { cuda.cuEventDestroy(events->items[index]); }
    free(events->items);
    events->items = NULL;
    events->count = 0u;
    events->capacity = 0u;
}

/* Makes everything issued on `after` from now on wait for everything issued
 * on `before` so far. The event lives until the next submission completes. */
static CUresult cudaOrderStreams(BtrcGpuDevice* device, CUstream before, CUstream after) {
    CUevent event = NULL;
    CUresult result = cuda.cuEventCreate(&event, CU_EVENT_DISABLE_TIMING);
    if (result != CUDA_SUCCESS) { return result; }
    result = cuda.cuEventRecord(event, before);
    if (result == CUDA_SUCCESS) { result = cuda.cuStreamWaitEvent(after, event, 0u); }
    if (!cudaEventsPush(&device->looseEvents, event)) {
        /* The wait is already queued; CUDA releases a destroyed event when it completes. */
        cuda.cuEventDestroy(event);
    }
    return result;
}

/* The compute stream is about to use `block` on behalf of submission `serial`. */
static CUresult cudaComputeUse(BtrcGpuDevice* device, CudaBlock* block, uint64_t serial) {
    if (block->transferSequence > device->computeWaitedTransfer) {
        CUresult result = cudaOrderStreams(device, device->transferStream, device->computeStream);
        if (result != CUDA_SUCCESS) { return result; }
        device->computeWaitedTransfer = device->transferSequence;
    }
    block->computeSerial = serial;
    block->computeSequence = ++device->computeSequence;
    return CUDA_SUCCESS;
}

/* The transfer stream is about to read or write `block`. It waits for the
 * compute stream only when compute work that uses the block may still be
 * running; otherwise the transfer overlaps whatever the compute stream does. */
static CUresult cudaTransferUse(BtrcGpuDevice* device, CudaBlock* block, uint64_t serial) {
    if (block->computeSerial > device->completedSerial && block->computeSequence > device->transferWaitedCompute) {
        CUresult result = cudaOrderStreams(device, device->computeStream, device->transferStream);
        if (result != CUDA_SUCCESS) { return result; }
        device->transferWaitedCompute = device->computeSequence;
        device->statistics.orderedTransfers++;
    } else {
        device->statistics.overlappedTransfers++;
    }
    block->transferSerial = serial;
    block->transferSequence = ++device->transferSequence;
    return CUDA_SUCCESS;
}

/* Orders the compute stream after every transfer issued so far. */
static CUresult cudaJoinTransfers(BtrcGpuDevice* device) {
    if (device->transferSequence <= device->computeWaitedTransfer) { return CUDA_SUCCESS; }
    CUresult result = cudaOrderStreams(device, device->transferStream, device->computeStream);
    if (result == CUDA_SUCCESS) { device->computeWaitedTransfer = device->transferSequence; }
    return result;
}

/* ------------------------------------------------------------------ */
/* The device memory pool                                              */
/* ------------------------------------------------------------------ */

static uint32_t cudaSizeClass(uint64_t size, uint64_t* classSize) {
    uint64_t base = CUDA_BLOCK_ALIGNMENT;
    uint32_t index = 0u;
    for (;;) {
        if (size <= base) {
            *classSize = base;
            return index;
        }
        if (size <= base + base / 2u) {
            *classSize = base + base / 2u;
            return index + 1u;
        }
        base <<= 1u;
        index += 2u;
    }
}

static bool cudaBlockIdle(const BtrcGpuDevice* device, const CudaBlock* block) {
    return block->computeSerial <= device->completedSerial && block->transferSerial <= device->completedSerial;
}

static void cudaDeviceFree(BtrcGpuDevice* device, CUdeviceptr address, uint64_t size) {
    if (address == 0u) { return; }
    cuda.cuMemFree(address);
    if (size > 0ull) {
        uint_fast64_t current = atomic_load_explicit(&device->allocatedBytes, memory_order_relaxed);
        uint_fast64_t next = 0u;
        do {
            next = current >= (uint_fast64_t)size ? (current - (uint_fast64_t)size) : 0u;
        } while (!atomic_compare_exchange_weak_explicit(&device->allocatedBytes, &current, next, memory_order_relaxed, memory_order_relaxed));
        btrcGpuTelemetryEmitMemory((uint64_t)next);
    }
}

/* Returns memory to CUDA: cached large blocks, and slabs with no live block,
 * that no pending work can still touch. Called when an allocation fails. */
static void cudaPoolTrim(BtrcGpuDevice* device) {
    CudaPool* pool = &device->pool;
    CudaBlock** link = &pool->large;
    while (*link != NULL) {
        CudaBlock* block = *link;
        if (cudaBlockIdle(device, block)) {
            *link = block->next;
            device->statistics.pooledBytes -= block->size;
            cudaDeviceFree(device, block->address, block->size);
            free(block);
        } else {
            link = &block->next;
        }
    }
    CudaSlab** slabLink = &pool->slabs;
    while (*slabLink != NULL) {
        CudaSlab* slab = *slabLink;
        bool removable = slab->liveBlocks == 0u;
        for (uint32_t index = 0u; removable && index < CUDA_CLASS_COUNT; index++) {
            for (CudaBlock* block = pool->classes[index]; block != NULL; block = block->next) {
                if (block->slab == slab && !cudaBlockIdle(device, block)) {
                    removable = false;
                    break;
                }
            }
        }
        if (!removable) {
            slabLink = &slab->next;
            continue;
        }
        for (uint32_t index = 0u; index < CUDA_CLASS_COUNT; index++) {
            CudaBlock** blockLink = &pool->classes[index];
            while (*blockLink != NULL) {
                CudaBlock* block = *blockLink;
                if (block->slab == slab) {
                    *blockLink = block->next;
                    device->statistics.pooledBytes -= block->size;
                    free(block);
                } else {
                    blockLink = &block->next;
                }
            }
        }
        *slabLink = slab->next;
        cudaDeviceFree(device, slab->base, slab->capacity);
        free(slab);
    }
}

static CUresult cudaDeviceAllocate(BtrcGpuDevice* device, uint64_t size, CUdeviceptr* address) {
    CUresult result = cuda.cuMemAlloc(address, (size_t)size);
    if (result == CUDA_ERROR_OUT_OF_MEMORY) {
        cudaPoolTrim(device);
        result = cuda.cuMemAlloc(address, (size_t)size);
    }
    if (result == CUDA_SUCCESS) {
        device->statistics.deviceAllocations++;
        uint64_t live = (uint64_t)atomic_fetch_add_explicit(&device->allocatedBytes, (uint_fast64_t)size, memory_order_relaxed) + size;
        btrcGpuTelemetryEmitMemory(live);
    }
    return result;
}

static CudaBlock* cudaPoolAllocate(BtrcGpuDevice* device, uint64_t size, BtrcGpuError* error) {
    CudaPool* pool = &device->pool;
    if (size <= CUDA_SMALL_LIMIT) {
        uint64_t classSize = 0u;
        uint32_t sizeClass = cudaSizeClass(size, &classSize);
        CudaBlock* reused = pool->classes[sizeClass];
        if (reused != NULL) {
            pool->classes[sizeClass] = reused->next;
            reused->next = NULL;
            reused->slab->liveBlocks++;
            device->statistics.poolReuses++;
            device->statistics.pooledBytes -= reused->size;
            return reused;
        }
        CudaSlab* slab = pool->slabs;
        while (slab != NULL && slab->capacity - slab->used < classSize) { slab = slab->next; }
        CudaBlock* block = (CudaBlock*)calloc(1u, sizeof *block);
        if (block == NULL) {
            cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA buffer record");
            return NULL;
        }
        if (slab == NULL) {
            slab = (CudaSlab*)calloc(1u, sizeof *slab);
            if (slab == NULL) {
                free(block);
                cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA buffer record");
                return NULL;
            }
            /* A full slab when the device has room for one, else just this block. */
            slab->capacity = CUDA_SLAB_SIZE;
            CUresult result = cudaDeviceAllocate(device, slab->capacity, &slab->base);
            if (result == CUDA_ERROR_OUT_OF_MEMORY) {
                slab->capacity = classSize;
                result = cudaDeviceAllocate(device, slab->capacity, &slab->base);
            }
            if (!cudaCheck(error, result, "cuMemAlloc")) {
                free(slab);
                free(block);
                return NULL;
            }
            slab->next = pool->slabs;
            pool->slabs = slab;
        }
        block->address = slab->base + slab->used;
        block->size = classSize;
        block->slab = slab;
        block->sizeClass = sizeClass;
        slab->used += classSize;
        slab->liveBlocks++;
        return block;
    }

    uint64_t rounded = (size + CUDA_LARGE_GRANULE - 1u) / CUDA_LARGE_GRANULE * CUDA_LARGE_GRANULE;
    CudaBlock** best = NULL;
    for (CudaBlock** link = &pool->large; *link != NULL; link = &(*link)->next) {
        uint64_t candidate = (*link)->size;
        if (candidate >= rounded && candidate - rounded <= rounded / 4u && (best == NULL || candidate < (*best)->size)) { best = link; }
    }
    if (best != NULL) {
        CudaBlock* reused = *best;
        *best = reused->next;
        reused->next = NULL;
        device->statistics.poolReuses++;
        device->statistics.pooledBytes -= reused->size;
        return reused;
    }
    CudaBlock* block = (CudaBlock*)calloc(1u, sizeof *block);
    if (block == NULL) {
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA buffer record");
        return NULL;
    }
    if (!cudaCheck(error, cudaDeviceAllocate(device, rounded, &block->address), "cuMemAlloc")) {
        free(block);
        return NULL;
    }
    block->size = rounded;
    return block;
}

static void cudaPoolRelease(BtrcGpuDevice* device, CudaBlock* block) {
    CudaPool* pool = &device->pool;
    if (block->slab != NULL) {
        block->slab->liveBlocks--;
        block->next = pool->classes[block->sizeClass];
        pool->classes[block->sizeClass] = block;
    } else {
        block->next = pool->large;
        pool->large = block;
    }
    device->statistics.pooledBytes += block->size;
}

/* Frees every device allocation. The streams must be idle. */
static void cudaPoolDestroy(BtrcGpuDevice* device) {
    CudaPool* pool = &device->pool;
    for (uint32_t index = 0u; index < CUDA_CLASS_COUNT; index++) {
        while (pool->classes[index] != NULL) {
            CudaBlock* block = pool->classes[index];
            pool->classes[index] = block->next;
            free(block);
        }
    }
    while (pool->large != NULL) {
        CudaBlock* block = pool->large;
        pool->large = block->next;
        cudaDeviceFree(device, block->address, block->size);
        free(block);
    }
    while (pool->slabs != NULL) {
        CudaSlab* slab = pool->slabs;
        pool->slabs = slab->next;
        cudaDeviceFree(device, slab->base, slab->capacity);
        free(slab);
    }
}

/* Clears a block on the compute stream. The work belongs to no batch, so it
 * is charged to the next submission: nothing treats the block as idle until
 * a later fence has passed. */
static CUresult cudaBlockZero(BtrcGpuDevice* device, CudaBlock* block, uint64_t size) {
    CUresult result = cudaComputeUse(device, block, device->submitSerial + 1u);
    if (result != CUDA_SUCCESS) { return result; }
    return cuda.cuMemsetD8Async(block->address, 0u, (size_t)size, device->computeStream);
}

/* ------------------------------------------------------------------ */
/* Reference-counted objects                                           */
/* ------------------------------------------------------------------ */

static void cudaBufferRelease(BtrcGpuDevice* device, BtrcGpuBuffer* buffer) {
    if (--buffer->references != 0u) { return; }
    if (buffer->block != NULL) { cudaPoolRelease(device, buffer->block); }
    if (buffer->host != NULL) { cuda.cuMemFreeHost(buffer->host); }
    free(buffer);
}

static char* cudaCopyString(const char* text) {
    if (text == NULL) { return NULL; }
    size_t length = strlen(text) + 1u;
    char* copy = (char*)malloc(length);
    if (copy != NULL) { memcpy(copy, text, length); }
    return copy;
}

static void cudaOwnedShaderFree(CudaOwnedShader* owned) {
    if (owned == NULL) { return; }
    if (owned->bindingNames != NULL) {
        for (uint32_t index = 0u; index < owned->bindingCount; index++) {
            free(owned->bindingNames[index]);
        }
        free(owned->bindingNames);
    }
    free(owned->bindings);
    free(owned->name);
    free(owned);
}

static CudaOwnedShader* cudaOwnedShaderClone(const BtrcGpuShaderDescriptor* source) {
    if (source == NULL) { return NULL; }
    CudaOwnedShader* owned = (CudaOwnedShader*)calloc(1u, sizeof *owned);
    if (owned == NULL) { return NULL; }
    owned->descriptor = *source;
    owned->descriptor.name = NULL;
    owned->descriptor.payloads = NULL;
    owned->descriptor.payloadCount = 0u;
    owned->descriptor.bindings = NULL;
    owned->descriptor.bindingCount = 0u;
    owned->descriptor.attributes = NULL;
    owned->descriptor.attributeCount = 0u;
    owned->descriptor.vertexBuffers = NULL;
    owned->descriptor.vertexBufferCount = 0u;
    owned->descriptor.specializationTypes = NULL;
    owned->descriptor.specializationValues = NULL;
    owned->descriptor.specializationCount = 0u;
    if (source->name != NULL) {
        owned->name = cudaCopyString(source->name);
        if (owned->name == NULL) {
            cudaOwnedShaderFree(owned);
            return NULL;
        }
        owned->descriptor.name = owned->name;
    }
    if (source->bindingCount > 0u && source->bindings != NULL) {
        owned->bindings = (BtrcGpuBindingDescriptor*)calloc(source->bindingCount, sizeof *owned->bindings);
        owned->bindingNames = (char**)calloc(source->bindingCount, sizeof *owned->bindingNames);
        if (owned->bindings == NULL || owned->bindingNames == NULL) {
            cudaOwnedShaderFree(owned);
            return NULL;
        }
        owned->bindingCount = source->bindingCount;
        for (uint32_t index = 0u; index < source->bindingCount; index++) {
            owned->bindings[index] = source->bindings[index];
            owned->bindings[index].name = NULL;
            if (source->bindings[index].name != NULL) {
                owned->bindingNames[index] = cudaCopyString(source->bindings[index].name);
                if (owned->bindingNames[index] == NULL) {
                    cudaOwnedShaderFree(owned);
                    return NULL;
                }
                owned->bindings[index].name = owned->bindingNames[index];
            }
        }
        owned->descriptor.bindings = owned->bindings;
        owned->descriptor.bindingCount = source->bindingCount;
    }
    return owned;
}

static void cudaPipelineRelease(BtrcGpuPipeline* pipeline) {
    if (--pipeline->references != 0u) { return; }
    if (pipeline->module != NULL) { cuda.cuModuleUnload(pipeline->module); }
    cudaOwnedShaderFree(pipeline->ownedShader);
    free(pipeline);
}

static void cudaCommandRelease(BtrcGpuDevice* device, CudaCommand* command) {
    switch (command->kind) {
    case CUDA_COMMAND_DISPATCH: {
        CudaDispatch* dispatch = &command->as.dispatch;
        for (uint32_t index = 0u; index < dispatch->pipeline->bufferCount; index++) { cudaBufferRelease(device, dispatch->buffers[index]); }
        cudaPipelineRelease(dispatch->pipeline);
        free(dispatch->uniforms);
        break;
    }
    case CUDA_COMMAND_COPY:
        cudaBufferRelease(device, command->as.copy.source);
        cudaBufferRelease(device, command->as.copy.destination);
        break;
    case CUDA_COMMAND_GEMM:
        cudaBufferRelease(device, command->as.gemm.a.buffer);
        cudaBufferRelease(device, command->as.gemm.b.buffer);
        cudaBufferRelease(device, command->as.gemm.c.buffer);
        break;
    default:
        break;
    }
}

static void cudaCommandsRelease(BtrcGpuDevice* device, CudaCommand* commands, uint32_t count) {
    for (uint32_t index = 0u; index < count; index++) { cudaCommandRelease(device, &commands[index]); }
    free(commands);
}

/* ------------------------------------------------------------------ */
/* Submissions                                                         */
/* ------------------------------------------------------------------ */

static void cudaSubmissionUnreference(CudaSubmission* submission) {
    if (--submission->references == 0u) { free(submission); }
}

/* Settles a pending submission whose event has completed, or whose device
 * is lost, and releases what it held. Context current, device locked. */
static void cudaSubmissionSettle(BtrcGpuDevice* device, CudaSubmission* submission) {
    if (device->lost) {
        submission->state = BTRC_GPU_FENCE_FAILED;
        if (!submission->failed) { submission->error = device->lostError; }
    } else {
        submission->state = submission->failed ? BTRC_GPU_FENCE_FAILED : BTRC_GPU_FENCE_SIGNALED;
    }
    bool hadError = submission->state == BTRC_GPU_FENCE_FAILED;
    if (submission->trackTelemetry || btrcGpuTelemetryIsActive()) {
        uint64_t execNs = 0ull;
        bool measured = false;
        if (!device->lost && submission->startEvent != NULL && submission->event != NULL && cuda.cuEventElapsedTime != NULL) {
            float elapsedMs = 0.0f;
            if (cuda.cuEventElapsedTime(&elapsedMs, submission->startEvent, submission->event) == CUDA_SUCCESS && elapsedMs >= 0.0f) {
                execNs = (uint64_t)((double)elapsedMs * 1000000.0);
                measured = true;
            }
        }
        if (!measured && submission->submitNs != 0ull) {
            uint64_t nowNs = cudaNow();
            execNs = nowNs >= submission->submitNs ? (nowNs - submission->submitNs) : 0ull;
        }
        btrcGpuTelemetryEmitExecution(execNs, hadError);
    }
    if (submission->startEvent != NULL) {
        cuda.cuEventDestroy(submission->startEvent);
        submission->startEvent = NULL;
    }
    if (submission->event != NULL) {
        cuda.cuEventDestroy(submission->event);
        submission->event = NULL;
    }
    cudaEventsDestroy(&submission->events);
    cudaCommandsRelease(device, submission->commands, submission->commandCount);
    submission->commands = NULL;
    submission->commandCount = 0u;
    if (submission->external != NULL) {
        cudaBufferRelease(device, submission->external);
        submission->external = NULL;
    }
}

/* Settles every submission that has completed, oldest first. The compute
 * stream runs in order, so the first pending one ends the scan. */
static void cudaReap(BtrcGpuDevice* device) {
    while (device->pendingHead != NULL) {
        CudaSubmission* submission = device->pendingHead;
        if (!device->lost) {
            CUresult result = submission->event != NULL ? cuda.cuEventQuery(submission->event) : CUDA_SUCCESS;
            if (result == CUDA_ERROR_NOT_READY) { return; }
            if (result != CUDA_SUCCESS) {
                BtrcGpuError cause;
                cudaCheck(&cause, result, "cuEventQuery");
                cudaMarkLost(device, &cause);
            }
        }
        cudaSubmissionSettle(device, submission);
        device->completedSerial = submission->serial;
        device->pendingHead = submission->next;
        if (device->pendingHead == NULL) { device->pendingTail = NULL; }
        submission->next = NULL;
        cudaSubmissionUnreference(submission);
    }
}

/* Records the submission's fence event after its transfers and queues it.
 * Returns the caller's fence, or NULL when no record could be made. */
static BtrcGpuFence* cudaSubmissionFinish(BtrcGpuDevice* device, CudaSubmission* submission, BtrcGpuError* error) {
    BtrcGpuFence* fence = (BtrcGpuFence*)calloc(1u, sizeof *fence);
    unsigned int eventFlags = submission->startEvent != NULL ? CU_EVENT_DEFAULT : CU_EVENT_DISABLE_TIMING;
    CUresult result = cudaJoinTransfers(device);
    if (result == CUDA_SUCCESS) { result = cuda.cuEventCreate(&submission->event, eventFlags); }
    if (result == CUDA_SUCCESS) { result = cuda.cuEventRecord(submission->event, device->computeStream); }
    if (result != CUDA_SUCCESS && !submission->failed) {
        submission->failed = true;
        cudaCheck(&submission->error, result, "cuEventRecord");
    }
    /* The submission adopts the events recorded while it was replayed. */
    submission->events = device->looseEvents;
    device->looseEvents.items = NULL;
    device->looseEvents.count = 0u;
    device->looseEvents.capacity = 0u;

    submission->state = BTRC_GPU_FENCE_PENDING;
    submission->references = fence != NULL ? 2u : 1u;
    if (device->pendingTail != NULL) {
        device->pendingTail->next = submission;
    } else {
        device->pendingHead = submission;
    }
    device->pendingTail = submission;
    if (fence == NULL) {
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA fence");
        return NULL;
    }
    fence->device = device;
    fence->submission = submission;
    return fence;
}

/* ------------------------------------------------------------------ */
/* Devices                                                             */
/* ------------------------------------------------------------------ */

static void cudaRegisterDevice(BtrcGpuDevice* device) {
    cudaMutexLock(&cudaGlobalMutex);
    device->nextDevice = cudaDevices;
    cudaDevices = device;
    cudaMutexUnlock(&cudaGlobalMutex);
}

static void cudaUnregisterDevice(BtrcGpuDevice* device) {
    cudaMutexLock(&cudaGlobalMutex);
    for (BtrcGpuDevice** link = &cudaDevices; *link != NULL; link = &(*link)->nextDevice) {
        if (*link == device) {
            *link = device->nextDevice;
            break;
        }
    }
    cudaMutexUnlock(&cudaGlobalMutex);
}

static bool cudaAttribute(BtrcGpuError* error, CUdevice handle, CUdevice_attribute attribute, const char* what, int* value) {
    CUresult result = cuda.cuDeviceGetAttribute(value, attribute, handle);
    if (result == CUDA_SUCCESS) { return true; }
    char scratch[32];
    cudaFail(error, cudaStatusOf(result), "cuDeviceGetAttribute(%s): %s", what,
             cudaLookupName(cudaErrorNames, sizeof cudaErrorNames / sizeof cudaErrorNames[0], (int)result, scratch, sizeof scratch));
    return false;
}

/* Asks cuBLAS whether it multiplies 16-bit storage with 32-bit arithmetic.
 * The library validates the type combination before it queues anything, so
 * a one-element product answers at once. */
static bool cudaBlasProbe(BtrcGpuDevice* device, cudaDataType type) {
    BtrcGpuError ignored;
    CudaBlock* block = cudaPoolAllocate(device, CUDA_BLOCK_ALIGNMENT, &ignored);
    if (block == NULL) { return false; }
    bool supported = false;
    if (cudaBlockZero(device, block, block->size) == CUDA_SUCCESS) {
        const float one = 1.0f;
        const float zero = 0.0f;
        const void* a = (const void*)(uintptr_t)block->address;
        const void* b = (const void*)(uintptr_t)(block->address + 64u);
        void* c = (void*)(uintptr_t)(block->address + 128u);
        supported = cublas.cublasGemmEx(device->blas, CUBLAS_OP_N, CUBLAS_OP_N, 1, 1, 1, &one, a, type, 1, b, type, 1, &zero, c, type, 1,
                                        CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT) == CUBLAS_STATUS_SUCCESS;
    }
    cudaPoolRelease(device, block);
    return supported;
}

static void cudaDeviceClose(BtrcGpuDevice* device);

static BtrcGpuDevice* cudaDeviceOpen(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    if (!cudaEnsureLibrary()) {
        cudaFail(error, BTRC_GPU_UNAVAILABLE, "CUDA is unavailable: %s", cudaUnavailableReason);
        return NULL;
    }
    if (descriptor->compatibleSurface != NULL) {
        cudaFail(error, BTRC_GPU_UNSUPPORTED, "a CUDA device cannot present to a surface");
        return NULL;
    }
    int ordinal = descriptor->deviceIndex < 0 ? 0 : (int)descriptor->deviceIndex;
    if (ordinal >= cudaDeviceCount) {
        cudaFail(error, BTRC_GPU_UNAVAILABLE, "CUDA device %d does not exist; the machine has %d", ordinal, cudaDeviceCount);
        return NULL;
    }
    BtrcGpuDevice* device = (BtrcGpuDevice*)calloc(1u, sizeof *device);
    if (device == NULL) {
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA device");
        return NULL;
    }
    device->ordinal = ordinal;
    atomic_init(&device->allocatedBytes, 0u);

    int major = 0;
    int minor = 0;
    int threads = 0;
    int gridX = 0;
    int gridY = 0;
    int gridZ = 0;
    size_t totalMemory = 0u;
    if (!cudaCheck(error, cuda.cuDeviceGet(&device->handle, ordinal), "cuDeviceGet") ||
        !cudaAttribute(error, device->handle, CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR, "COMPUTE_CAPABILITY_MAJOR", &major) ||
        !cudaAttribute(error, device->handle, CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR, "COMPUTE_CAPABILITY_MINOR", &minor) ||
        !cudaAttribute(error, device->handle, CU_DEVICE_ATTRIBUTE_MAX_THREADS_PER_BLOCK, "MAX_THREADS_PER_BLOCK", &threads) ||
        !cudaAttribute(error, device->handle, CU_DEVICE_ATTRIBUTE_MAX_GRID_DIM_X, "MAX_GRID_DIM_X", &gridX) ||
        !cudaAttribute(error, device->handle, CU_DEVICE_ATTRIBUTE_MAX_GRID_DIM_Y, "MAX_GRID_DIM_Y", &gridY) ||
        !cudaAttribute(error, device->handle, CU_DEVICE_ATTRIBUTE_MAX_GRID_DIM_Z, "MAX_GRID_DIM_Z", &gridZ) ||
        !cudaCheck(error, cuda.cuDeviceTotalMem(&totalMemory, device->handle), "cuDeviceTotalMem")) {
        free(device);
        return NULL;
    }
    if (major < 6) {
        /* The compiler emits PTX for sm_60. */
        cudaFail(error, BTRC_GPU_UNSUPPORTED, "CUDA device %d has compute capability %d.%d; 6.0 is the oldest supported", ordinal, major, minor);
        free(device);
        return NULL;
    }
    if (!cudaCheck(error, cuda.cuDevicePrimaryCtxRetain(&device->context, device->handle), "cuDevicePrimaryCtxRetain")) {
        free(device);
        return NULL;
    }
    cudaMutexInit(&device->mutex);
    device->magic = CUDA_DEVICE_MAGIC;
    if (!cudaEnter(device, error)) {
        cuda.cuDevicePrimaryCtxRelease(device->handle);
        cudaMutexDestroy(&device->mutex);
        free(device);
        return NULL;
    }
    bool opened = cudaCheck(error, cuda.cuStreamCreate(&device->computeStream, CU_STREAM_NON_BLOCKING), "cuStreamCreate") &&
                  cudaCheck(error, cuda.cuStreamCreate(&device->transferStream, CU_STREAM_NON_BLOCKING), "cuStreamCreate");

    BtrcGpuDeviceInfo* info = &device->info;
    info->backend = BTRC_GPU_BACKEND_CUDA;
    info->features = BTRC_GPU_FEATURE_FLOAT16 | BTRC_GPU_FEATURE_BFLOAT16 | BTRC_GPU_FEATURE_INT64 | BTRC_GPU_FEATURE_STORAGE_8BIT |
                     BTRC_GPU_FEATURE_STORAGE_16BIT;
    if (opened && cuda.cuDeviceGetName(info->name, (int)sizeof info->name, device->handle) != CUDA_SUCCESS) {
        snprintf(info->name, sizeof info->name, "CUDA device %d", ordinal);
    }
    info->maxBufferSize = (uint64_t)totalMemory;
    info->maxBufferBindingSize = (uint64_t)totalMemory;
    /* A kernel's parameters share 4096 bytes: the block, then a pointer for
     * each of the other fifteen slots. */
    info->maxUniformBlockSize = (CUDA_MAX_KERNEL_PARAMETER_BYTES - (BTRC_GPU_MAX_BINDING_SLOTS - 1u) * 8u) / 16u * 16u;
    info->totalMemory = (uint64_t)totalMemory;
    info->maxWorkgroupTotal = (uint32_t)threads;
    /* The header has one limit for three dimensions and CUDA's differ, so the
     * largest is reported and batch_dispatch checks each dimension itself. */
    info->maxWorkgroupsPerDimension = (uint32_t)gridX;
    device->maxGrid[0] = (uint32_t)gridX;
    device->maxGrid[1] = (uint32_t)gridY;
    device->maxGrid[2] = (uint32_t)gridZ;

    if (opened && cudaEnsureBlasLibrary() && cublas.cublasCreate(&device->blas) == CUBLAS_STATUS_SUCCESS) {
        if (cublas.cublasSetStream(device->blas, device->computeStream) == CUBLAS_STATUS_SUCCESS) {
            info->features |= BTRC_GPU_FEATURE_BLAS;
            device->blasFloat16 = cudaBlasProbe(device, CUDA_R_16F);
            device->blasBFloat16 = cudaBlasProbe(device, CUDA_R_16BF);
        } else {
            cublas.cublasDestroy(device->blas);
            device->blas = NULL;
        }
    }
    if (opened && (descriptor->requiredFeatures & ~info->features) != 0u) {
        cudaFail(error, BTRC_GPU_UNSUPPORTED, "the CUDA device lacks required features 0x%x", (unsigned)(descriptor->requiredFeatures & ~info->features));
        opened = false;
    }
    cudaLeave(device);
    if (!opened) {
        cudaDeviceClose(device);
        return NULL;
    }
    cudaRegisterDevice(device);
    return device;
}

/* Waits for submitted work: CUDA memory cannot be freed under a kernel that
 * still runs. */
static void cudaDeviceClose(BtrcGpuDevice* device) {
    cudaUnregisterDevice(device);
    BtrcGpuError ignored;
    if (cudaEnter(device, &ignored)) {
        if (!device->lost) {
            if (device->transferStream != NULL) { cuda.cuStreamSynchronize(device->transferStream); }
            if (device->computeStream != NULL) { cuda.cuStreamSynchronize(device->computeStream); }
        }
        cudaReap(device);
        /* Whatever is still queued after a synchronize belongs to a lost device. */
        while (device->pendingHead != NULL) {
            CudaSubmission* submission = device->pendingHead;
            device->pendingHead = submission->next;
            if (!device->lost) { device->lost = true; }
            cudaSubmissionSettle(device, submission);
            cudaSubmissionUnreference(submission);
        }
        device->pendingTail = NULL;
        cudaEventsDestroy(&device->looseEvents);
        if (device->blas != NULL) { cublas.cublasDestroy(device->blas); }
        cudaPoolDestroy(device);
        if (device->transferStream != NULL) { cuda.cuStreamDestroy(device->transferStream); }
        if (device->computeStream != NULL) { cuda.cuStreamDestroy(device->computeStream); }
        cudaLeave(device);
    }
    cuda.cuDevicePrimaryCtxRelease(device->handle);
    cudaMutexDestroy(&device->mutex);
    device->magic = 0u;
    free(device);
}

static void cudaDeviceInfo(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info) { *info = device->info; }

/* Sleeps toward `deadline` with a growing step, never past it. */
static void cudaBackoff(uint64_t* step, uint64_t deadline, bool bounded) {
    uint64_t duration = *step;
    if (bounded) {
        uint64_t now = cudaNow();
        if (now >= deadline) { return; }
        if (deadline - now < duration) { duration = deadline - now; }
    }
    cudaSleep(duration);
    if (*step < 1000000u) { *step *= 2u; }
}

static uint64_t cudaDeadline(uint64_t timeoutNanoseconds, bool* bounded) {
    uint64_t now = cudaNow();
    *bounded = timeoutNanoseconds != UINT64_MAX && timeoutNanoseconds <= UINT64_MAX - now;
    return *bounded ? now + timeoutNanoseconds : UINT64_MAX;
}

static bool cudaDeviceWaitIdle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    if (!cudaEnter(device, error)) { return false; }
    if (cudaRefuseLost(device, error)) {
        cudaLeave(device);
        return false;
    }
    /* An event after everything queued so far, including work no batch owns. */
    CUevent event = NULL;
    CUresult result = cudaJoinTransfers(device);
    if (result == CUDA_SUCCESS) { result = cuda.cuEventCreate(&event, CU_EVENT_DISABLE_TIMING); }
    if (result == CUDA_SUCCESS) { result = cuda.cuEventRecord(event, device->computeStream); }
    cudaLeave(device);
    if (!cudaCheck(error, result, "cuEventRecord")) {
        if (event != NULL && cudaEnter(device, NULL)) {
            cuda.cuEventDestroy(event);
            cudaLeave(device);
        }
        return false;
    }

    bool bounded = false;
    uint64_t deadline = cudaDeadline(timeoutNanoseconds, &bounded);
    uint64_t step = 20000u;
    for (;;) {
        if (!cudaEnter(device, error)) { return false; }
        result = device->lost ? CUDA_ERROR_UNKNOWN : cuda.cuEventQuery(event);
        if (result != CUDA_ERROR_NOT_READY) {
            if (result != CUDA_SUCCESS && !device->lost) {
                BtrcGpuError cause;
                cudaCheck(&cause, result, "cuEventQuery");
                cudaMarkLost(device, &cause);
            }
            cudaReap(device);
            cuda.cuEventDestroy(event);
            bool idle = !cudaRefuseLost(device, error);
            cudaLeave(device);
            return idle;
        }
        if (bounded && cudaNow() >= deadline) {
            cuda.cuEventDestroy(event);
            cudaLeave(device);
            cudaFail(error, BTRC_GPU_TIMEOUT, "the CUDA device was not idle within %llu ns", (unsigned long long)timeoutNanoseconds);
            return false;
        }
        cudaLeave(device);
        cudaBackoff(&step, deadline, bounded);
    }
}

/* ------------------------------------------------------------------ */
/* Buffers                                                             */
/* ------------------------------------------------------------------ */

static BtrcGpuBuffer* cudaBufferCreate(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuBuffer* buffer = (BtrcGpuBuffer*)calloc(1u, sizeof *buffer);
    if (buffer == NULL) {
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA buffer record");
        return NULL;
    }
    if (!cudaEnter(device, error)) {
        free(buffer);
        return NULL;
    }
    bool created = !cudaRefuseLost(device, error);
    if (created) {
        cudaReap(device);
        buffer->device = device;
        buffer->size = descriptor->size;
        buffer->usage = descriptor->usage;
        buffer->storage = descriptor->storage;
        buffer->dirtyBegin = CUDA_NO_RANGE;
        buffer->writtenBegin = CUDA_NO_RANGE;
        buffer->references = 1u;
    }
    if (created && descriptor->storage != BTRC_GPU_STORAGE_DEVICE) {
        created = cudaCheck(error, cuda.cuMemHostAlloc(&buffer->host, (size_t)descriptor->size, 0u), "cuMemHostAlloc");
        if (created) {
            device->statistics.pinnedAllocations++;
            memset(buffer->host, 0, (size_t)descriptor->size);
        }
    }
    if (created && (descriptor->storage == BTRC_GPU_STORAGE_DEVICE || descriptor->storage == BTRC_GPU_STORAGE_SHARED)) {
        buffer->block = cudaPoolAllocate(device, descriptor->size, error);
        created = buffer->block != NULL && cudaCheck(error, cudaBlockZero(device, buffer->block, descriptor->size), "cuMemsetD8Async");
    }
    if (!created) {
        if (buffer->block != NULL) { cudaPoolRelease(device, buffer->block); }
        if (buffer->host != NULL) { cuda.cuMemFreeHost(buffer->host); }
        free(buffer);
        cudaLeave(device);
        return NULL;
    }
    buffer->live = true;
    buffer->next = device->buffers;
    if (device->buffers != NULL) { device->buffers->previous = buffer; }
    device->buffers = buffer;
    cudaLeave(device);
    return buffer;
}

static BtrcGpuBuffer* cudaBufferWrapHost(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes,
                                         BtrcGpuHostRelease release, void* context, BtrcGpuError* error) {
    (void)device;
    (void)descriptor;
    (void)bytes;
    (void)release;
    (void)context;
    cudaFail(error, BTRC_GPU_UNSUPPORTED, "a CUDA device cannot share host memory without a copy");
    return NULL;
}

static void cudaBufferDestroy(BtrcGpuBuffer* buffer) {
    BtrcGpuDevice* device = buffer->device;
    BtrcGpuError ignored;
    if (!cudaEnter(device, &ignored)) { return; }
    cudaReap(device);
    if (buffer->live) {
        buffer->live = false;
        if (buffer->previous != NULL) {
            buffer->previous->next = buffer->next;
        } else {
            device->buffers = buffer->next;
        }
        if (buffer->next != NULL) { buffer->next->previous = buffer->previous; }
        buffer->previous = NULL;
        buffer->next = NULL;
        cudaBufferRelease(device, buffer);
    }
    cudaLeave(device);
}

static void* cudaBufferContents(BtrcGpuBuffer* buffer) { return buffer->host; }

static void cudaBufferDidModify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size) {
    if (buffer->host == NULL || size == 0u || offset >= buffer->size) { return; }
    uint64_t end = size > buffer->size - offset ? buffer->size : offset + size;
    cudaMutexLock(&buffer->device->mutex);
    if (buffer->dirtyBegin == CUDA_NO_RANGE) {
        buffer->dirtyBegin = offset;
        buffer->dirtyEnd = end;
    } else {
        if (offset < buffer->dirtyBegin) { buffer->dirtyBegin = offset; }
        if (end > buffer->dirtyEnd) { buffer->dirtyEnd = end; }
    }
    cudaMutexUnlock(&buffer->device->mutex);
}

/* ------------------------------------------------------------------ */
/* Pipelines                                                           */
/* ------------------------------------------------------------------ */

/* Patch the compiler's fixed-width PTX constant declarations before module JIT. */
static char* cudaSpecialize(const BtrcGpuShaderDescriptor* shader, const BtrcGpuShaderPayload* payload, BtrcGpuError* error) {
    char* text = payload->size < SIZE_MAX ? malloc((size_t)payload->size + 1u) : NULL;
    if (text == NULL) { cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory specializing shader '%s'", shader->name); return NULL; }
    memcpy(text, payload->data, (size_t)payload->size);
    text[payload->size] = '\0';
    char* cursor = text;
    for (uint32_t index = 0; index < shader->specializationCount; index++) {
        char declaration[96];
        int prefix = snprintf(declaration, sizeof declaration, "\n.const .align 8 .u64 __btrc_spec_%u = 0x", index);
        char* start = strstr(cursor, declaration);
        if (start == NULL || strncmp(start + prefix, "0000000000000000;", 17u) != 0) {
            cudaFail(error, BTRC_GPU_SHADER_REJECTED, "shader '%s': PTX has no specialization constant at index %u", shader->name, index);
            free(text);
            return NULL;
        }
        uint64_t bits = shader->specializationValues == NULL ? 0u : shader->specializationValues[index];
        cursor = start + prefix + 16;
        static const char digits[] = "0123456789abcdef";
        for (int digit = 1; digit <= 16; digit++, bits >>= 4) { cursor[-digit] = digits[bits & 15u]; }
    }
    return text;
}

static BtrcGpuPipeline* cudaComputePipelineCreate(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error) {
    const BtrcGpuShaderPayload* payload = NULL;
    for (uint32_t index = 0u; index < shader->payloadCount; index++) {
        if (shader->payloads[index].format == BTRC_GPU_PAYLOAD_PTX) {
            payload = &shader->payloads[index];
            break;
        }
    }
    if (shader->stage != BTRC_GPU_STAGE_COMPUTE || payload == NULL) {
        cudaFail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' has no PTX payload; build it with --gpu-target ptx", shader->name);
        return NULL;
    }
    BtrcGpuPipeline* pipeline = (BtrcGpuPipeline*)calloc(1u, sizeof *pipeline);
    if (pipeline == NULL) {
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA pipeline");
        return NULL;
    }
    pipeline->device = device;
    pipeline->shader = shader;
    pipeline->references = 1u;
    pipeline->uniformSize = shader->uniformSize;
    for (uint32_t index = 0u; index < shader->bindingCount; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[index];
        if (binding->kind == BTRC_GPU_BINDING_UNIFORM_BLOCK) {
            pipeline->hasUniformBlock = true;
        } else if (binding->kind == BTRC_GPU_BINDING_BUFFER && pipeline->bufferCount < BTRC_GPU_MAX_BINDING_SLOTS) {
            /* Kept in slot order: that is the order of the kernel's pointer parameters. */
            uint32_t position = pipeline->bufferCount++;
            while (position > 0u && pipeline->bufferSlots[position - 1u] > binding->slot) {
                pipeline->bufferSlots[position] = pipeline->bufferSlots[position - 1u];
                pipeline->bufferAccess[position] = pipeline->bufferAccess[position - 1u];
                position--;
            }
            pipeline->bufferSlots[position] = binding->slot;
            pipeline->bufferAccess[position] = binding->access;
        }
    }
    if (!cudaEnter(device, error)) {
        free(pipeline);
        return NULL;
    }
    bool created = !cudaRefuseLost(device, error);
    char* specialized = NULL;
    if (created && shader->specializationCount != 0u) {
        specialized = cudaSpecialize(shader, payload, error);
        created = specialized != NULL;
    }
    if (created) {
        char log[2048];
        log[0] = '\0';
        CUjit_option options[2] = {CU_JIT_ERROR_LOG_BUFFER, CU_JIT_ERROR_LOG_BUFFER_SIZE_BYTES};
        void* values[2] = {log, (void*)(uintptr_t)sizeof log};
        CUresult result = cuda.cuModuleLoadDataEx(&pipeline->module, specialized == NULL ? payload->data : (const void*)specialized, 2u, options, values);
        free(specialized);
        if (result != CUDA_SUCCESS) {
            log[sizeof log - 1u] = '\0';
            for (char* cursor = log; *cursor != '\0'; cursor++) {
                if (*cursor == '\n' || *cursor == '\r' || *cursor == '\t') { *cursor = ' '; }
            }
            char scratch[32];
            const char* name = cudaLookupName(cudaErrorNames, sizeof cudaErrorNames / sizeof cudaErrorNames[0], (int)result, scratch, sizeof scratch);
            BtrcGpuStatus status = cudaStatusOf(result);
            BtrcGpuStatus reported = status == BTRC_GPU_INTERNAL ? BTRC_GPU_SHADER_REJECTED : status;
            btrcGpuTelemetryEmitError((int32_t)reported);
            cudaFail(error, reported, "shader '%s': cuModuleLoadDataEx: %s: %s", shader->name, name, log);
            pipeline->module = NULL;
            created = false;
        }
    }
    if (created) {
        CUresult result = cuda.cuModuleGetFunction(&pipeline->function, pipeline->module, payload->entry);
        if (result != CUDA_SUCCESS) {
            btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SHADER_REJECTED);
            char scratch[32];
            cudaFail(error, BTRC_GPU_SHADER_REJECTED, "shader '%s': cuModuleGetFunction(%s): %s", shader->name, payload->entry,
                     cudaLookupName(cudaErrorNames, sizeof cudaErrorNames / sizeof cudaErrorNames[0], (int)result, scratch, sizeof scratch));
            created = false;
        }
    }
    if (!created) {
        cudaPipelineRelease(pipeline);
        pipeline = NULL;
    }
    cudaLeave(device);
    return pipeline;
}

static void cudaPipelineDestroy(BtrcGpuPipeline* pipeline) {
    BtrcGpuDevice* device = pipeline->device;
    BtrcGpuError ignored;
    if (!cudaEnter(device, &ignored)) { return; }
    cudaReap(device);
    cudaPipelineRelease(pipeline);
    cudaLeave(device);
}

/* ------------------------------------------------------------------ */
/* Recording a batch                                                   */
/* ------------------------------------------------------------------ */

static BtrcGpuBatch* cudaBatchBegin(BtrcGpuDevice* device, BtrcGpuError* error) {
    BtrcGpuBatch* batch = (BtrcGpuBatch*)calloc(1u, sizeof *batch);
    if (batch == NULL) {
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA batch");
        return NULL;
    }
    batch->device = device;
    return batch;
}

static void cudaBatchDiscard(BtrcGpuBatch* batch) {
    BtrcGpuDevice* device = batch->device;
    BtrcGpuError ignored;
    /* Releasing a buffer may free page-locked memory, which needs the context. */
    if (cudaEnter(device, &ignored)) {
        cudaCommandsRelease(device, batch->commands, batch->count);
        cudaLeave(device);
    }
    free(batch);
}

static CudaCommand* cudaBatchAppend(BtrcGpuBatch* batch, BtrcGpuError* error) {
    if (batch->count == batch->capacity) {
        uint32_t capacity = batch->capacity == 0u ? 8u : batch->capacity * 2u;
        CudaCommand* commands = (CudaCommand*)realloc(batch->commands, (size_t)capacity * sizeof *commands);
        if (commands == NULL) {
            cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA batch");
            return NULL;
        }
        batch->commands = commands;
        batch->capacity = capacity;
    }
    CudaCommand* command = &batch->commands[batch->count];
    memset(command, 0, sizeof *command);
    return command;
}

static void cudaRetainBuffer(BtrcGpuDevice* device, BtrcGpuBuffer* buffer) {
    cudaMutexLock(&device->mutex);
    buffer->references++;
    cudaMutexUnlock(&device->mutex);
}

static bool cudaBatchDispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y,
                              uint32_t z, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    const BtrcGpuShaderDescriptor* shader = pipeline->shader;
    if (x > device->maxGrid[0] || y > device->maxGrid[1] || z > device->maxGrid[2]) {
        cudaFail(error, BTRC_GPU_INVALID_ARGUMENT, "shader '%s': %u x %u x %u workgroups exceed the CUDA grid limit %u x %u x %u", shader->name,
                 (unsigned)x, (unsigned)y, (unsigned)z, (unsigned)device->maxGrid[0], (unsigned)device->maxGrid[1], (unsigned)device->maxGrid[2]);
        return false;
    }
    CudaDispatch dispatch;
    memset(&dispatch, 0, sizeof dispatch);
    dispatch.pipeline = pipeline;
    dispatch.grid[0] = x;
    dispatch.grid[1] = y;
    dispatch.grid[2] = z;
    for (uint32_t index = 0u; index < pipeline->bufferCount; index++) {
        const BtrcGpuBoundResource* bound = NULL;
        for (uint32_t candidate = 0u; candidate < arguments->resourceCount; candidate++) {
            const BtrcGpuBoundResource* resource = &arguments->resources[candidate];
            if (resource->slot == pipeline->bufferSlots[index] && resource->buffer != NULL && (resource->stage & ~(uint32_t)BTRC_GPU_STAGE_COMPUTE) == 0u) {
                bound = resource;
                break;
            }
        }
        if (bound == NULL || bound->offset > bound->buffer->size) {
            cudaFail(error, BTRC_GPU_INTERNAL, "shader '%s': no buffer reached the CUDA backend for binding slot %u", shader->name,
                     (unsigned)pipeline->bufferSlots[index]);
            return false;
        }
        dispatch.buffers[index] = bound->buffer;
        dispatch.offsets[index] = bound->offset;
        dispatch.sizes[index] = bound->size != 0u ? bound->size : bound->buffer->size - bound->offset;
    }
    if (pipeline->hasUniformBlock) {
        if (arguments->uniforms[0] == NULL || pipeline->uniformSize == 0u) {
            cudaFail(error, BTRC_GPU_INTERNAL, "shader '%s': no uniform block image reached the CUDA backend", shader->name);
            return false;
        }
        dispatch.uniforms = malloc(pipeline->uniformSize);
        if (dispatch.uniforms == NULL) {
            cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA batch");
            return false;
        }
        memcpy(dispatch.uniforms, arguments->uniforms[0], pipeline->uniformSize);
    }
    CudaCommand* command = cudaBatchAppend(batch, error);
    if (command == NULL) {
        free(dispatch.uniforms);
        return false;
    }
    command->kind = CUDA_COMMAND_DISPATCH;
    command->as.dispatch = dispatch;
    batch->count++;
    cudaMutexLock(&device->mutex);
    pipeline->references++;
    for (uint32_t index = 0u; index < pipeline->bufferCount; index++) { dispatch.buffers[index]->references++; }
    cudaMutexUnlock(&device->mutex);
    return true;
}

static bool cudaBatchDispatchIndirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect,
                                      uint64_t offset, BtrcGpuError* error) {
    (void)batch;
    (void)arguments;
    (void)indirect;
    (void)offset;
    /* CUDA launches take their grid from the host. Reading it from device
     * memory would block batch_submit on the work that produces it. */
    cudaFail(error, BTRC_GPU_UNSUPPORTED, "shader '%s': a CUDA device has no indirect dispatch", pipeline->shader->name);
    return false;
}

static bool cudaBatchCopyBuffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination,
                                uint64_t destinationOffset, uint64_t size, BtrcGpuError* error) {
    CudaCommand* command = cudaBatchAppend(batch, error);
    if (command == NULL) { return false; }
    command->kind = CUDA_COMMAND_COPY;
    command->as.copy.source = source;
    command->as.copy.sourceOffset = sourceOffset;
    command->as.copy.destination = destination;
    command->as.copy.destinationOffset = destinationOffset;
    command->as.copy.size = size;
    batch->count++;
    cudaRetainBuffer(batch->device, source);
    cudaRetainBuffer(batch->device, destination);
    return true;
}

static uint32_t cudaBlasElementSize(uint32_t type) { return type == BTRC_GPU_BLAS_FLOAT ? 4u : 2u; }

static bool cudaBlasGemm(BtrcGpuBatch* batch, const BtrcGpuBlasGemm* gemm, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    if (device->blas == NULL) {
        cudaFail(error, BTRC_GPU_UNSUPPORTED, "cuBLAS is not installed");
        return false;
    }
    if ((gemm->type == BTRC_GPU_BLAS_FLOAT16 && !device->blasFloat16) || (gemm->type == BTRC_GPU_BLAS_BFLOAT16 && !device->blasBFloat16)) {
        cudaFail(error, BTRC_GPU_UNSUPPORTED, "this cuBLAS does not multiply %s matrices", gemm->type == BTRC_GPU_BLAS_FLOAT16 ? "Float16" : "BFloat16");
        return false;
    }
    uint32_t elementSize = cudaBlasElementSize(gemm->type);
    if (gemm->batchCount > 1u &&
        (gemm->a.batchStride % elementSize != 0u || gemm->b.batchStride % elementSize != 0u || gemm->c.batchStride % elementSize != 0u)) {
        cudaFail(error, BTRC_GPU_INVALID_ARGUMENT, "a GEMM batch stride is not a whole number of elements");
        return false;
    }
    CudaCommand* command = cudaBatchAppend(batch, error);
    if (command == NULL) { return false; }
    command->kind = CUDA_COMMAND_GEMM;
    command->as.gemm = *gemm;
    batch->count++;
    cudaRetainBuffer(device, gemm->a.buffer);
    cudaRetainBuffer(device, gemm->b.buffer);
    cudaRetainBuffer(device, gemm->c.buffer);
    return true;
}

/* ------------------------------------------------------------------ */
/* Replaying a batch                                                   */
/* ------------------------------------------------------------------ */

/* Records the first failure of a replay; later commands are not issued. */
static bool cudaIssued(CudaSubmission* submission, CUresult result, const char* call) {
    if (result == CUDA_SUCCESS) { return true; }
    if (!submission->failed) {
        submission->failed = true;
        cudaCheck(&submission->error, result, call);
    }
    return false;
}

static void cudaMarkWritten(BtrcGpuBuffer* buffer, uint64_t begin, uint64_t end) {
    if (buffer->host == NULL || begin >= end) { return; }
    if (end > buffer->size) { end = buffer->size; }
    if (buffer->writtenBegin == CUDA_NO_RANGE) {
        buffer->writtenBegin = begin;
        buffer->writtenEnd = end;
    } else {
        if (begin < buffer->writtenBegin) { buffer->writtenBegin = begin; }
        if (end > buffer->writtenEnd) { buffer->writtenEnd = end; }
    }
}

/* Gives a host-only buffer device memory. The whole host image becomes
 * pending for upload, so the two copies agree before the first use. */
static bool cudaEnsureDeviceMemory(BtrcGpuDevice* device, CudaSubmission* submission, BtrcGpuBuffer* buffer) {
    if (buffer->block != NULL) { return true; }
    BtrcGpuError error;
    buffer->block = cudaPoolAllocate(device, buffer->size, &error);
    if (buffer->block == NULL) {
        if (!submission->failed) {
            submission->failed = true;
            submission->error = error;
        }
        return false;
    }
    buffer->dirtyBegin = 0u;
    buffer->dirtyEnd = buffer->size;
    return true;
}

/* Uploads the host bytes the device has not seen yet. */
static bool cudaUploadDirty(BtrcGpuDevice* device, CudaSubmission* submission, BtrcGpuBuffer* buffer) {
    if (buffer->host == NULL || buffer->block == NULL || buffer->dirtyBegin == CUDA_NO_RANGE) { return true; }
    uint64_t begin = buffer->dirtyBegin;
    uint64_t count = buffer->dirtyEnd - begin;
    buffer->dirtyBegin = CUDA_NO_RANGE;
    buffer->dirtyEnd = 0u;
    return cudaIssued(submission, cudaTransferUse(device, buffer->block, submission->serial), "cuStreamWaitEvent") &&
           cudaIssued(submission,
                      cuda.cuMemcpyHtoDAsync(buffer->block->address + begin, (const char*)buffer->host + begin, (size_t)count, device->transferStream),
                      "cuMemcpyHtoDAsync");
}

/* Downloads the device bytes this batch wrote into the host mirror. */
static bool cudaDownloadWritten(BtrcGpuDevice* device, CudaSubmission* submission, BtrcGpuBuffer* buffer) {
    if (buffer->writtenBegin == CUDA_NO_RANGE) { return true; }
    uint64_t begin = buffer->writtenBegin;
    uint64_t count = buffer->writtenEnd - begin;
    buffer->writtenBegin = CUDA_NO_RANGE;
    buffer->writtenEnd = 0u;
    if (submission->failed || buffer->host == NULL || buffer->block == NULL) { return !submission->failed; }
    return cudaIssued(submission, cudaTransferUse(device, buffer->block, submission->serial), "cuStreamWaitEvent") &&
           cudaIssued(submission,
                      cuda.cuMemcpyDtoHAsync((char*)buffer->host + begin, buffer->block->address + begin, (size_t)count, device->transferStream),
                      "cuMemcpyDtoHAsync");
}

static uint32_t cudaCommandBuffers(CudaCommand* command, BtrcGpuBuffer** buffers) {
    switch (command->kind) {
    case CUDA_COMMAND_DISPATCH: {
        uint32_t count = command->as.dispatch.pipeline->bufferCount;
        for (uint32_t index = 0u; index < count; index++) { buffers[index] = command->as.dispatch.buffers[index]; }
        return count;
    }
    case CUDA_COMMAND_COPY:
        buffers[0] = command->as.copy.source;
        buffers[1] = command->as.copy.destination;
        return 2u;
    case CUDA_COMMAND_GEMM:
        buffers[0] = command->as.gemm.a.buffer;
        buffers[1] = command->as.gemm.b.buffer;
        buffers[2] = command->as.gemm.c.buffer;
        return 3u;
    default:
        return 0u;
    }
}

static const char* cublasName(cublasStatus_t status, char* scratch, size_t scratchSize) {
    return cudaLookupName(cublasErrorNames, sizeof cublasErrorNames / sizeof cublasErrorNames[0], (int)status, scratch, scratchSize);
}

/* C = alpha * op(A) * op(B) + beta * C on row-major operands.
 *
 * cuBLAS is column-major. A row-major matrix with r rows, c columns and row
 * stride s is, read column-major, its own transpose: c rows, r columns,
 * leading dimension s. Transposing the whole product gives
 * C^T = alpha * op(B)^T * op(A)^T + beta * C^T, so the operands swap, each
 * keeps its own transpose flag, and the result's dimensions swap. */
static bool cudaIssueGemm(BtrcGpuDevice* device, CudaSubmission* submission, const BtrcGpuBlasGemm* gemm) {
    const BtrcGpuBlasOperand* a = &gemm->a;
    const BtrcGpuBlasOperand* b = &gemm->b;
    const BtrcGpuBlasOperand* c = &gemm->c;
    if (!cudaIssued(submission, cudaComputeUse(device, a->buffer->block, submission->serial), "cuStreamWaitEvent") ||
        !cudaIssued(submission, cudaComputeUse(device, b->buffer->block, submission->serial), "cuStreamWaitEvent") ||
        !cudaIssued(submission, cudaComputeUse(device, c->buffer->block, submission->serial), "cuStreamWaitEvent")) {
        return false;
    }
    cudaMarkWritten(c->buffer, c->offset, c->buffer->size);

    int rows = (int)(a->transpose ? a->columns : a->rows);    /* of op(A) and of C */
    int inner = (int)(a->transpose ? a->rows : a->columns);   /* columns of op(A), rows of op(B) */
    int columns = (int)(b->transpose ? b->rows : b->columns); /* of op(B) and of C */
    int leadingA = (int)(a->rowStride != 0u ? a->rowStride : a->columns);
    int leadingB = (int)(b->rowStride != 0u ? b->rowStride : b->columns);
    int leadingC = (int)(c->rowStride != 0u ? c->rowStride : c->columns);
    cublasOperation_t first = b->transpose ? CUBLAS_OP_T : CUBLAS_OP_N;
    cublasOperation_t second = a->transpose ? CUBLAS_OP_T : CUBLAS_OP_N;
    const void* addressA = (const void*)(uintptr_t)(a->buffer->block->address + a->offset);
    const void* addressB = (const void*)(uintptr_t)(b->buffer->block->address + b->offset);
    void* addressC = (void*)(uintptr_t)(c->buffer->block->address + c->offset);
    uint32_t elementSize = cudaBlasElementSize(gemm->type);
    bool batched = gemm->batchCount > 1u;
    long long strideA = (long long)(a->batchStride / elementSize);
    long long strideB = (long long)(b->batchStride / elementSize);
    long long strideC = (long long)(c->batchStride / elementSize);

    cublasStatus_t status;
    const char* call;
    if (gemm->type == BTRC_GPU_BLAS_FLOAT) {
        if (batched) {
            call = "cublasSgemmStridedBatched";
            status = cublas.cublasSgemmStridedBatched(device->blas, first, second, columns, rows, inner, &gemm->alpha, (const float*)addressB,
                                                      leadingB, strideB, (const float*)addressA, leadingA, strideA, &gemm->beta,
                                                      (float*)addressC, leadingC, strideC, (int)gemm->batchCount);
        } else {
            call = "cublasSgemm";
            status = cublas.cublasSgemm(device->blas, first, second, columns, rows, inner, &gemm->alpha, (const float*)addressB, leadingB,
                                        (const float*)addressA, leadingA, &gemm->beta, (float*)addressC, leadingC);
        }
    } else {
        /* 16-bit storage, 32-bit arithmetic: the scalars are floats. */
        cudaDataType type = gemm->type == BTRC_GPU_BLAS_FLOAT16 ? CUDA_R_16F : CUDA_R_16BF;
        if (batched) {
            call = "cublasGemmStridedBatchedEx";
            status = cublas.cublasGemmStridedBatchedEx(device->blas, first, second, columns, rows, inner, &gemm->alpha, addressB, type, leadingB,
                                                       strideB, addressA, type, leadingA, strideA, &gemm->beta, addressC, type, leadingC,
                                                       strideC, (int)gemm->batchCount, CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT);
        } else {
            call = "cublasGemmEx";
            status = cublas.cublasGemmEx(device->blas, first, second, columns, rows, inner, &gemm->alpha, addressB, type, leadingB, addressA,
                                         type, leadingA, &gemm->beta, addressC, type, leadingC, CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT);
        }
    }
    if (status == CUBLAS_STATUS_SUCCESS) { return true; }
    BtrcGpuStatus gpuStatus = status == CUBLAS_STATUS_ALLOC_FAILED ? BTRC_GPU_OUT_OF_MEMORY : BTRC_GPU_INTERNAL;
    btrcGpuTelemetryEmitError((int32_t)gpuStatus);
    if (!submission->failed) {
        char scratch[32];
        submission->failed = true;
        cudaFail(&submission->error, gpuStatus, "%s: %s", call,
                 cublasName(status, scratch, sizeof scratch));
    }
    return false;
}

static bool cudaIssueDispatch(BtrcGpuDevice* device, CudaSubmission* submission, CudaDispatch* dispatch) {
    BtrcGpuPipeline* pipeline = dispatch->pipeline;
    const BtrcGpuShaderDescriptor* shader = pipeline->shader;
    CUdeviceptr addresses[BTRC_GPU_MAX_BINDING_SLOTS];
    void* parameters[BTRC_GPU_MAX_BINDING_SLOTS + 1u];
    uint32_t count = 0u;
    if (pipeline->hasUniformBlock) { parameters[count++] = dispatch->uniforms; }
    for (uint32_t index = 0u; index < pipeline->bufferCount; index++) {
        BtrcGpuBuffer* buffer = dispatch->buffers[index];
        if (!cudaIssued(submission, cudaComputeUse(device, buffer->block, submission->serial), "cuStreamWaitEvent")) { return false; }
        addresses[index] = buffer->block->address + dispatch->offsets[index];
        parameters[count++] = &addresses[index];
        if ((pipeline->bufferAccess[index] & BTRC_GPU_ACCESS_WRITE) != 0u) {
            cudaMarkWritten(buffer, dispatch->offsets[index], dispatch->offsets[index] + dispatch->sizes[index]);
        }
    }
    device->statistics.kernelLaunches++;
    return cudaIssued(submission,
                      cuda.cuLaunchKernel(pipeline->function, dispatch->grid[0], dispatch->grid[1], dispatch->grid[2], shader->workgroupSize[0],
                                          shader->workgroupSize[1], shader->workgroupSize[2], 0u, device->computeStream, parameters, NULL),
                      "cuLaunchKernel");
}

static bool cudaIssueCopy(BtrcGpuDevice* device, CudaSubmission* submission, CudaCopy* copy) {
    BtrcGpuBuffer* source = copy->source;
    BtrcGpuBuffer* destination = copy->destination;
    if (source->block != NULL && destination->block != NULL) {
        cudaMarkWritten(destination, copy->destinationOffset, copy->destinationOffset + copy->size);
        return cudaIssued(submission, cudaComputeUse(device, source->block, submission->serial), "cuStreamWaitEvent") &&
               cudaIssued(submission, cudaComputeUse(device, destination->block, submission->serial), "cuStreamWaitEvent") &&
               cudaIssued(submission,
                          cuda.cuMemcpyDtoDAsync(destination->block->address + copy->destinationOffset, source->block->address + copy->sourceOffset,
                                                 (size_t)copy->size, device->computeStream),
                          "cuMemcpyDtoDAsync");
    }
    if (destination->block != NULL) {
        /* Page-locked host memory to the device: one asynchronous transfer. */
        cudaMarkWritten(destination, copy->destinationOffset, copy->destinationOffset + copy->size);
        return cudaIssued(submission, cudaTransferUse(device, destination->block, submission->serial), "cuStreamWaitEvent") &&
               cudaIssued(submission,
                          cuda.cuMemcpyHtoDAsync(destination->block->address + copy->destinationOffset,
                                                 (const char*)source->host + copy->sourceOffset, (size_t)copy->size, device->transferStream),
                          "cuMemcpyHtoDAsync");
    }
    /* The device to page-locked host memory. */
    return cudaIssued(submission, cudaTransferUse(device, source->block, submission->serial), "cuStreamWaitEvent") &&
           cudaIssued(submission,
                      cuda.cuMemcpyDtoHAsync((char*)destination->host + copy->destinationOffset, source->block->address + copy->sourceOffset,
                                             (size_t)copy->size, device->transferStream),
                      "cuMemcpyDtoHAsync");
}

static void cudaReplay(BtrcGpuDevice* device, CudaSubmission* submission) {
    BtrcGpuBuffer* buffers[BTRC_GPU_MAX_BINDING_SLOTS];
    bool issuing = true;
    /* Device memory for everything a kernel or cuBLAS addresses, and for a
     * copy between two host-only buffers, which goes through its destination. */
    for (uint32_t index = 0u; issuing && index < submission->commandCount; index++) {
        CudaCommand* command = &submission->commands[index];
        uint32_t count = cudaCommandBuffers(command, buffers);
        if (command->kind == CUDA_COMMAND_COPY) {
            if (buffers[0]->block == NULL && buffers[1]->block == NULL) { issuing = cudaEnsureDeviceMemory(device, submission, buffers[1]); }
            continue;
        }
        for (uint32_t member = 0u; issuing && member < count; member++) { issuing = cudaEnsureDeviceMemory(device, submission, buffers[member]); }
    }
    /* Host writes made before the submit are visible to the batch. */
    for (uint32_t index = 0u; issuing && index < submission->commandCount; index++) {
        uint32_t count = cudaCommandBuffers(&submission->commands[index], buffers);
        for (uint32_t member = 0u; issuing && member < count; member++) { issuing = cudaUploadDirty(device, submission, buffers[member]); }
    }
    for (uint32_t index = 0u; issuing && index < submission->commandCount; index++) {
        CudaCommand* command = &submission->commands[index];
        switch (command->kind) {
        case CUDA_COMMAND_DISPATCH:
            issuing = cudaIssueDispatch(device, submission, &command->as.dispatch);
            break;
        case CUDA_COMMAND_COPY:
            issuing = cudaIssueCopy(device, submission, &command->as.copy);
            break;
        case CUDA_COMMAND_GEMM:
            issuing = cudaIssueGemm(device, submission, &command->as.gemm);
            break;
        default:
            break;
        }
    }
    /* Device writes reach the host mirrors before the fence signals. */
    for (uint32_t index = 0u; index < submission->commandCount; index++) {
        uint32_t count = cudaCommandBuffers(&submission->commands[index], buffers);
        for (uint32_t member = 0u; member < count; member++) { cudaDownloadWritten(device, submission, buffers[member]); }
    }
}

static BtrcGpuFence* cudaBatchSubmit(BtrcGpuBatch* batch, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    CudaSubmission* submission = (CudaSubmission*)calloc(1u, sizeof *submission);
    if (submission == NULL || !cudaEnter(device, error)) {
        if (submission == NULL) { cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA submission"); }
        free(submission);
        cudaBatchDiscard(batch);
        return NULL;
    }
    cudaReap(device);
    if (cudaRefuseLost(device, error)) {
        cudaCommandsRelease(device, batch->commands, batch->count);
        cudaLeave(device);
        free(batch);
        free(submission);
        return NULL;
    }
    submission->serial = ++device->submitSerial;
    submission->commands = batch->commands;
    submission->commandCount = batch->count;
    free(batch);
    if (btrcGpuTelemetryIsActive()) {
        submission->trackTelemetry = true;
        submission->submitNs = cudaNow();
        if (cuda.cuEventElapsedTime != NULL) {
            if (cuda.cuEventCreate(&submission->startEvent, CU_EVENT_DEFAULT) == CUDA_SUCCESS) {
                if (cuda.cuEventRecord(submission->startEvent, device->computeStream) != CUDA_SUCCESS) {
                    cuda.cuEventDestroy(submission->startEvent);
                    submission->startEvent = NULL;
                }
            }
        }
    }
    cudaReplay(device, submission);
    BtrcGpuFence* fence = cudaSubmissionFinish(device, submission, error);
    cudaLeave(device);
    return fence;
}

/* ------------------------------------------------------------------ */
/* Fences                                                              */
/* ------------------------------------------------------------------ */

static BtrcGpuFenceState cudaFenceObserve(BtrcGpuFence* fence, BtrcGpuError* error) {
    BtrcGpuDevice* device = fence->device;
    CudaSubmission* submission = fence->submission;
    BtrcGpuError enterError;
    if (!cudaEnter(device, &enterError)) {
        if (error != NULL) { *error = enterError; }
        return BTRC_GPU_FENCE_FAILED;
    }
    cudaReap(device);
    BtrcGpuFenceState state = (BtrcGpuFenceState)submission->state;
    if (state == BTRC_GPU_FENCE_FAILED && error != NULL) { *error = submission->error; }
    cudaLeave(device);
    return state;
}

static BtrcGpuFenceState cudaFenceState(BtrcGpuFence* fence) { return cudaFenceObserve(fence, NULL); }

static BtrcGpuFenceState cudaFenceWait(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    bool bounded = false;
    uint64_t deadline = cudaDeadline(timeoutNanoseconds, &bounded);
    uint64_t step = 20000u;
    for (;;) {
        BtrcGpuFenceState state = cudaFenceObserve(fence, error);
        if (state != BTRC_GPU_FENCE_PENDING) { return state; }
        if (bounded && cudaNow() >= deadline) { return BTRC_GPU_FENCE_PENDING; }
        cudaBackoff(&step, deadline, bounded);
    }
}

static void cudaFenceDestroy(BtrcGpuFence* fence) {
    BtrcGpuDevice* device = fence->device;
    cudaMutexLock(&device->mutex);
    cudaSubmissionUnreference(fence->submission);
    cudaMutexUnlock(&device->mutex);
    free(fence);
}

/* ------------------------------------------------------------------ */
/* What a compute-only device does not have                            */
/* ------------------------------------------------------------------ */

static bool cudaNoRendering(BtrcGpuError* error, const char* what) {
    cudaFail(error, BTRC_GPU_UNSUPPORTED, "a CUDA device runs compute only and has no %s", what);
    return false;
}

static BtrcGpuTexture* cudaTextureCreate(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error) {
    (void)device;
    (void)descriptor;
    cudaNoRendering(error, "textures");
    return NULL;
}

static void cudaTextureDestroy(BtrcGpuTexture* texture) { (void)texture; }

static BtrcGpuSampler* cudaSamplerCreate(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error) {
    (void)device;
    (void)descriptor;
    cudaNoRendering(error, "samplers");
    return NULL;
}

static void cudaSamplerDestroy(BtrcGpuSampler* sampler) { (void)sampler; }

static BtrcGpuPipeline* cudaRenderPipelineCreate(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error) {
    (void)device;
    (void)descriptor;
    cudaNoRendering(error, "render pipelines");
    return NULL;
}

static bool cudaBatchCopyTexture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination,
                                 BtrcGpuError* error) {
    (void)batch;
    (void)source;
    (void)destination;
    return cudaNoRendering(error, "textures");
}

static bool cudaBatchCopyBufferToTexture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout,
                                         const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    (void)batch;
    (void)source;
    (void)layout;
    (void)destination;
    return cudaNoRendering(error, "textures");
}

static bool cudaBatchCopyTextureToBuffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination,
                                         const BtrcGpuTexelLayout* layout, BtrcGpuError* error) {
    (void)batch;
    (void)source;
    (void)destination;
    (void)layout;
    return cudaNoRendering(error, "textures");
}

static bool cudaBatchGenerateMipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error) {
    (void)batch;
    (void)texture;
    return cudaNoRendering(error, "textures");
}

static bool cudaBatchRenderBegin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error) {
    (void)batch;
    (void)descriptor;
    return cudaNoRendering(error, "render passes");
}

static void cudaBatchRenderEnd(BtrcGpuBatch* batch) { (void)batch; }

static void cudaBatchSetViewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth) {
    (void)batch;
    (void)x;
    (void)y;
    (void)width;
    (void)height;
    (void)minDepth;
    (void)maxDepth;
}

static void cudaBatchSetScissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    (void)batch;
    (void)x;
    (void)y;
    (void)width;
    (void)height;
}

static void cudaBatchSetStencilReference(BtrcGpuBatch* batch, uint32_t reference) {
    (void)batch;
    (void)reference;
}

static void cudaBatchSetVertexBuffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset) {
    (void)batch;
    (void)index;
    (void)buffer;
    (void)offset;
}

static void cudaBatchSetIndexBuffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset) {
    (void)batch;
    (void)buffer;
    (void)format;
    (void)offset;
}

static bool cudaBatchDraw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount,
                          uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error) {
    (void)batch;
    (void)pipeline;
    (void)arguments;
    (void)vertexCount;
    (void)instanceCount;
    (void)firstVertex;
    (void)firstInstance;
    return cudaNoRendering(error, "draws");
}

static bool cudaBatchDrawIndexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount,
                                 uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error) {
    (void)batch;
    (void)pipeline;
    (void)arguments;
    (void)indexCount;
    (void)instanceCount;
    (void)firstIndex;
    (void)baseVertex;
    (void)firstInstance;
    return cudaNoRendering(error, "draws");
}

static bool cudaBatchDrawIndirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect,
                                  uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error) {
    (void)batch;
    (void)pipeline;
    (void)arguments;
    (void)indirect;
    (void)offset;
    (void)drawCount;
    (void)stride;
    (void)indexed;
    return cudaNoRendering(error, "draws");
}

static bool cudaBatchPresent(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error) {
    (void)batch;
    (void)surface;
    return cudaNoRendering(error, "surfaces");
}

static BtrcGpuSurface* cudaSurfaceCreate(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error) {
    (void)device;
    (void)source;
    cudaNoRendering(error, "surfaces");
    return NULL;
}

static bool cudaSurfaceConfigure(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error) {
    (void)surface;
    (void)configuration;
    return cudaNoRendering(error, "surfaces");
}

static bool cudaSurfaceAcquire(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error) {
    (void)surface;
    (void)frame;
    return cudaNoRendering(error, "surfaces");
}

static void cudaSurfaceDiscard(BtrcGpuSurface* surface) { (void)surface; }

static void cudaSurfaceDestroy(BtrcGpuSurface* surface) { (void)surface; }

/* ------------------------------------------------------------------ */
/* The table                                                           */
/* ------------------------------------------------------------------ */

static BtrcGpuPipeline* cudaFusedPipelineCreate(BtrcGpuDevice* device, const BtrcGpuFusedDescriptor* desc, BtrcGpuError* error);

static const BtrcGpuDriver cudaDriver = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .backend = BTRC_GPU_BACKEND_CUDA,
    .name = "cuda",
    .available = cudaAvailable,
    .device_open = cudaDeviceOpen,
    .device_close = cudaDeviceClose,
    .device_info = cudaDeviceInfo,
    .device_wait_idle = cudaDeviceWaitIdle,
    .buffer_create = cudaBufferCreate,
    .buffer_wrap_host = cudaBufferWrapHost,
    .buffer_destroy = cudaBufferDestroy,
    .buffer_contents = cudaBufferContents,
    .buffer_did_modify = cudaBufferDidModify,
    .texture_create = cudaTextureCreate,
    .texture_destroy = cudaTextureDestroy,
    .sampler_create = cudaSamplerCreate,
    .sampler_destroy = cudaSamplerDestroy,
    .compute_pipeline_create = cudaComputePipelineCreate,
    .render_pipeline_create = cudaRenderPipelineCreate,
    .pipeline_destroy = cudaPipelineDestroy,
    .batch_begin = cudaBatchBegin,
    .batch_discard = cudaBatchDiscard,
    .batch_submit = cudaBatchSubmit,
    .batch_dispatch = cudaBatchDispatch,
    .batch_dispatch_indirect = cudaBatchDispatchIndirect,
    .batch_copy_buffer = cudaBatchCopyBuffer,
    .batch_copy_texture = cudaBatchCopyTexture,
    .batch_copy_buffer_to_texture = cudaBatchCopyBufferToTexture,
    .batch_copy_texture_to_buffer = cudaBatchCopyTextureToBuffer,
    .batch_generate_mipmaps = cudaBatchGenerateMipmaps,
    .batch_render_begin = cudaBatchRenderBegin,
    .batch_render_end = cudaBatchRenderEnd,
    .batch_set_viewport = cudaBatchSetViewport,
    .batch_set_scissor = cudaBatchSetScissor,
    .batch_set_stencil_reference = cudaBatchSetStencilReference,
    .batch_set_vertex_buffer = cudaBatchSetVertexBuffer,
    .batch_set_index_buffer = cudaBatchSetIndexBuffer,
    .batch_draw = cudaBatchDraw,
    .batch_draw_indexed = cudaBatchDrawIndexed,
    .batch_draw_indirect = cudaBatchDrawIndirect,
    .batch_present = cudaBatchPresent,
    .fence_state = cudaFenceState,
    .fence_wait = cudaFenceWait,
    .fence_destroy = cudaFenceDestroy,
    .surface_create = cudaSurfaceCreate,
    .surface_configure = cudaSurfaceConfigure,
    .surface_acquire = cudaSurfaceAcquire,
    .surface_discard = cudaSurfaceDiscard,
    .surface_destroy = cudaSurfaceDestroy,
    .blas_gemm = cudaBlasGemm,
        .fused_pipeline_create = cudaFusedPipelineCreate,
    /* Compute only: no images to import. */
    .texture_import_dmabuf = NULL,
};


static BtrcGpuPipeline* cudaFusedPipelineCreate(BtrcGpuDevice* device, const BtrcGpuFusedDescriptor* desc, BtrcGpuError* error) {
    if (desc == NULL || desc->stageCount == 0u || desc->stageCount > BTRC_GPU_MAX_FUSED_STAGES) {
        if (error != NULL) {
            error->status = BTRC_GPU_INVALID_ARGUMENT;
            snprintf(error->message, sizeof error->message, "CUDA: invalid fused stage descriptor");
        }
        return NULL;
    }
    if (desc->dispatchShape != BTRC_GPU_DISPATCH_ELEMENTS) {
        if (error != NULL) {
            error->status = BTRC_GPU_UNSUPPORTED;
            snprintf(error->message, sizeof error->message, "CUDA: stage fusion supports element chains only");
        }
        return NULL;
    }
    size_t cap = 4096u;
    size_t len = 0u;
    char* buf = (char*)malloc(cap);
    if (buf == NULL) {
        if (error != NULL) {
            error->status = BTRC_GPU_OUT_OF_MEMORY;
            snprintf(error->message, sizeof error->message, "CUDA: out of memory assembling PTX stage chain");
        }
        return NULL;
    }
    const char* header = ".version 7.0\n.target sm_70\n.address_size 64\n\n";
    len = strlen(header);
    memcpy(buf, header, len);
    for (uint32_t i = 0u; i < desc->stageCount; i++) {
        const BtrcGpuShaderDescriptor* st = desc->stages[i];
        const BtrcGpuShaderPayload* pl = NULL;
        for (uint32_t p = 0u; st != NULL && p < st->payloadCount; p++) {
            if (st->payloads[p].format == BTRC_GPU_PAYLOAD_PTX && st->payloads[p].data != NULL && st->payloads[p].size > 0u) {
                pl = &st->payloads[p];
                break;
            }
        }
        if (pl == NULL) {
            free(buf);
            if (error != NULL) {
                error->status = BTRC_GPU_UNSUPPORTED;
                snprintf(error->message, sizeof error->message, "CUDA: stage %u has no PTX payload", (unsigned)i);
            }
            return NULL;
        }
        if (len + (size_t)pl->size + 1024u > cap) {
            cap = (len + (size_t)pl->size + 2048u) * 2u;
            char* grown = (char*)realloc(buf, cap);
            if (grown == NULL) {
                free(buf);
                return NULL;
            }
            buf = grown;
        }
        memcpy(buf + len, pl->data, (size_t)pl->size);
        len += (size_t)pl->size;
        buf[len++] = '\n';
    }
    const char* epilogue =
        ".visible .entry btrc_fused_main(.param .u64 _u, .param .u64 _src, .param .u64 _dst) {\n"
        "  .reg .u32 %tid, %ntid, %ctaid, %gid, %n;\n"
        "  .reg .pred %p;\n"
        "  .reg .u64 %uptr, %sptr, %dptr, %off;\n"
        "  .reg .f32 %v;\n"
        "  ld.param.u64 %uptr, [_u];\n"
        "  ld.param.u64 %sptr, [_src];\n"
        "  ld.param.u64 %dptr, [_dst];\n"
        "  mov.u32 %tid, %tid.x;\n"
        "  mov.u32 %ntid, %ntid.x;\n"
        "  mov.u32 %ctaid, %ctaid.x;\n"
        "  mad.lo.u32 %gid, %ctaid, %ntid, %tid;\n"
        "  ld.global.u32 %n, [%uptr];\n"
        "  setp.ge.u32 %p, %gid, %n;\n"
        "  @%p bra _done;\n"
        "  mul.wide.u32 %off, %gid, 4;\n"
        "  add.u64 %sptr, %sptr, %off;\n"
        "  add.u64 %dptr, %dptr, %off;\n"
        "  ld.global.f32 %v, [%sptr];\n"
        "  st.global.f32 [%dptr], %v;\n"
        "_done:\n"
        "  ret;\n"
        "}\n";
    size_t eLen = strlen(epilogue);
    if (len + eLen + 1u > cap) {
        char* grown = (char*)realloc(buf, len + eLen + 1u);
        if (grown == NULL) {
            free(buf);
            return NULL;
        }
        buf = grown;
    }
    memcpy(buf + len, epilogue, eLen + 1u);
    len += eLen;

    BtrcGpuBindingDescriptor bindings[BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t bindingCount = 0u;
    memset(bindings, 0, sizeof bindings);

    /* Slot 0: concatenated uniform block */
    bindings[bindingCount].name = "uniforms";
    bindings[bindingCount].slot = 0u;
    bindings[bindingCount].kind = BTRC_GPU_BINDING_UNIFORM_BLOCK;
    bindings[bindingCount].access = BTRC_GPU_ACCESS_READ;
    bindings[bindingCount].lengthOffset = BTRC_GPU_NO_LENGTH;
    bindings[bindingCount].elementSize = desc->totalUniformSize;
    bindingCount++;

    /* Slot 1: input buffer */
    bindings[bindingCount].name = "_src";
    bindings[bindingCount].slot = 1u;
    bindings[bindingCount].kind = BTRC_GPU_BINDING_BUFFER;
    bindings[bindingCount].access = BTRC_GPU_ACCESS_READ;
    bindings[bindingCount].lengthOffset = BTRC_GPU_NO_LENGTH;
    bindingCount++;

    /* Slot 2: output buffer */
    bindings[bindingCount].name = "_dst";
    bindings[bindingCount].slot = 2u;
    bindings[bindingCount].kind = BTRC_GPU_BINDING_BUFFER;
    bindings[bindingCount].access = BTRC_GPU_ACCESS_READ_WRITE;
    bindings[bindingCount].lengthOffset = BTRC_GPU_NO_LENGTH;
    bindingCount++;

    BtrcGpuShaderPayload payload = {
        .format = BTRC_GPU_PAYLOAD_PTX,
        .data = (const uint8_t*)buf,
        .size = (uint64_t)len,
        .entry = "btrc_fused_main",
    };
    BtrcGpuShaderDescriptor synth;
    memset(&synth, 0, sizeof synth);
    synth.abi = BTRC_GPU_DRIVER_ABI;
    synth.stage = BTRC_GPU_STAGE_COMPUTE;
    synth.name = "btrc_fused_main";
    synth.bindings = bindings;
    synth.bindingCount = bindingCount;
    synth.uniformSize = desc->totalUniformSize;
    synth.dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS;
    synth.workgroupSize[0] = 64u;
    synth.workgroupSize[1] = 1u;
    synth.workgroupSize[2] = 1u;
    CudaOwnedShader* ownedShader = cudaOwnedShaderClone(&synth);
    if (ownedShader == NULL) {
        free(buf);
        cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a fused CUDA shader descriptor");
        return NULL;
    }
    ownedShader->descriptor.payloads = &payload;
    ownedShader->descriptor.payloadCount = 1u;
    BtrcGpuPipeline* pipe = cudaComputePipelineCreate(device, &ownedShader->descriptor, error);
    ownedShader->descriptor.payloads = NULL;
    ownedShader->descriptor.payloadCount = 0u;
    free(buf);
    if (pipe == NULL) {
        cudaOwnedShaderFree(ownedShader);
        return NULL;
    }
    pipe->ownedShader = ownedShader;
    return pipe;
}

const BtrcGpuDriver* btrc_gpu_cuda_driver(void) { return &cudaDriver; }

/* ------------------------------------------------------------------ */
/* What the backend's other units and its tests use (CudaBackend.h)    */
/* ------------------------------------------------------------------ */

bool btrc_gpu_cuda_is_device(const BtrcGpuDevice* device) {
    bool found = false;
    cudaMutexLock(&cudaGlobalMutex);
    for (const BtrcGpuDevice* candidate = cudaDevices; candidate != NULL; candidate = candidate->nextDevice) {
        if (candidate == device) {
            found = true;
            break;
        }
    }
    cudaMutexUnlock(&cudaGlobalMutex);
    return found;
}

bool btrc_gpu_cuda_owns_buffer(BtrcGpuDevice* device, const BtrcGpuBuffer* buffer) {
    bool found = false;
    cudaMutexLock(&device->mutex);
    for (const BtrcGpuBuffer* candidate = device->buffers; candidate != NULL; candidate = candidate->next) {
        if (candidate == buffer) {
            found = true;
            break;
        }
    }
    cudaMutexUnlock(&device->mutex);
    return found;
}

int btrc_gpu_cuda_device_ordinal(BtrcGpuDevice* device) { return device->ordinal; }

void btrc_gpu_cuda_device_statistics(BtrcGpuDevice* device, BtrcGpuCudaStatistics* statistics) {
    BtrcGpuError ignored;
    if (cudaEnter(device, &ignored)) {
        cudaReap(device);
        cudaLeave(device);
    }
    cudaMutexLock(&device->mutex);
    *statistics = device->statistics;
    statistics->pendingSubmissions = 0u;
    for (const CudaSubmission* submission = device->pendingHead; submission != NULL; submission = submission->next) { statistics->pendingSubmissions++; }
    cudaMutexUnlock(&device->mutex);
}

bool btrc_gpu_cuda_external_begin(BtrcGpuDevice* device, BtrcGpuBuffer* buffer, CUstream* stream, CUdeviceptr* address, uint64_t* byteCount,
                                  BtrcGpuError* error) {
    if (!cudaEnter(device, error)) { return false; }
    cudaReap(device);
    bool ready = !cudaRefuseLost(device, error);
    if (ready) {
        /* The work is charged to the submission `end` will create. */
        CudaSubmission scratch;
        memset(&scratch, 0, sizeof scratch);
        scratch.serial = device->submitSerial + 1u;
        ready = cudaEnsureDeviceMemory(device, &scratch, buffer) && cudaUploadDirty(device, &scratch, buffer) &&
                cudaIssued(&scratch, cudaComputeUse(device, buffer->block, scratch.serial), "cuStreamWaitEvent");
        if (!ready && error != NULL) { *error = scratch.error; }
    }
    if (!ready) {
        cudaLeave(device);
        return false;
    }
    *stream = device->computeStream;
    *address = buffer->block->address;
    *byteCount = buffer->size;
    /* The device stays locked until `end`; the context does not stay current. */
    CUcontext previous = NULL;
    cuda.cuCtxPopCurrent(&previous);
    return true;
}

BtrcGpuFence* btrc_gpu_cuda_external_end(BtrcGpuDevice* device, BtrcGpuBuffer* buffer, bool wrote, uint64_t byteCount, BtrcGpuError* error) {
    CudaSubmission* submission = (CudaSubmission*)calloc(1u, sizeof *submission);
    if (submission == NULL || !cudaCheck(error, cuda.cuCtxPushCurrent(device->context), "cuCtxPushCurrent")) {
        if (submission == NULL) { cudaFail(error, BTRC_GPU_OUT_OF_MEMORY, "out of host memory for a CUDA submission"); }
        free(submission);
        cudaMutexUnlock(&device->mutex);
        return NULL;
    }
    submission->serial = ++device->submitSerial;
    submission->external = buffer;
    buffer->references++;
    if (wrote) {
        cudaMarkWritten(buffer, 0u, byteCount);
        cudaDownloadWritten(device, submission, buffer);
    }
    BtrcGpuFence* fence = cudaSubmissionFinish(device, submission, error);
    cudaLeave(device);
    return fence;
}
