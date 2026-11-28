/* A stand-in for libcuda, cuBLAS and NCCL that runs on host memory.
 *
 * The CUDA backend loads its vendor libraries by name at run time, so a test
 * can put this library on the loader's path under those names and run the
 * backend's own logic on a machine with no NVIDIA GPU: the memory pool, batch
 * replay, the ordering of the compute and transfer streams, fences, deferred
 * releases and error reporting.
 *
 * It models what that logic depends on and nothing more:
 *
 *   - Device memory is host memory, and a device pointer is its address.
 *   - A stream is a queue. Work is not done when it is enqueued; it is done
 *     in queue order when the library is pumped (by an event query or a
 *     synchronize), so a copy reads its source when it executes, as an
 *     asynchronous CUDA copy does.
 *   - cuStreamWaitEvent blocks a queue until the event's record has executed.
 *   - A kernel takes wall-clock time, during which later work on its stream
 *     waits and work on other streams proceeds.
 *   - Using memory that was freed, or calling without a current context, is
 *     reported and aborts: those are the backend's bugs to catch.
 *
 * Kernels are recognised by entry name; tests/native/gpu/cuda/harness.h holds
 * the PTX each name stands for.
 */
#define _POSIX_C_SOURCE 200809L

#include "CudaApi.h"

#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define FAKE_MAX_DEVICES 4
#define FAKE_MAX_POINTERS 4
#define FAKE_MAX_UNIFORM 64

typedef enum FakeKind {
    FAKE_COPY,
    FAKE_FILL,
    FAKE_KERNEL,
    FAKE_RECORD,
    FAKE_WAIT,
    FAKE_GEMM,
    FAKE_COLLECTIVE
} FakeKind;

typedef struct FakeGemm {
    cublasOperation_t transa;
    cublasOperation_t transb;
    int m, n, k;
    float alpha, beta;
    void* a;
    void* b;
    void* c;
    cudaDataType type;
    int lda, ldb, ldc;
    long long strideA, strideB, strideC;
    int batchCount;
} FakeGemm;

/* One NCCL group operation: every member must reach the head of its stream. */
typedef struct FakeCollective {
    int members;
    int calls;
    int arrived;
    int root; /* negative for a sum */
    bool done;
    size_t count;
    ncclDataType_t type;
    void* buffers[FAKE_MAX_DEVICES];
} FakeCollective;

struct CUevent_st {
    unsigned long long recorded;
    unsigned long long completed;
};

struct CUfunc_st {
    const char* name;
    size_t uniformSize;
    int pointerCount;
};

typedef struct FakeOp {
    FakeKind kind;
    struct FakeOp* next;
    void* destination;
    const void* source;
    size_t size;
    bool destinationPinned;
    bool sourcePinned;
    unsigned char fill;
    CUevent event;
    unsigned long long generation;
    const struct CUfunc_st* function;
    unsigned int threads;
    unsigned char uniforms[FAKE_MAX_UNIFORM];
    void* pointers[FAKE_MAX_POINTERS];
    bool started;
    unsigned long long readyAt;
    FakeGemm gemm;
    FakeCollective* collective;
} FakeOp;

struct CUstream_st {
    FakeOp* head;
    FakeOp* tail;
    bool kernelRunning;
    struct CUstream_st* next;
};

struct CUmod_st {
    int unused;
};

struct cublasContext {
    CUstream stream;
};

struct ncclComm {
    int rank;
    int members;
};

typedef struct FakeAllocation {
    char* base;
    size_t size;
    bool live;
    bool pinned;
} FakeAllocation;

static pthread_mutex_t fakeMutex = PTHREAD_MUTEX_INITIALIZER;
static _Thread_local int fakeContextDepth;
static CUstream fakeStreams;
static FakeAllocation* fakeAllocations;
static size_t fakeAllocationCount;
static size_t fakeAllocationCapacity;
static size_t fakeDeviceBytes;
static bool fakeFaulted;
static unsigned long long fakeOverlaps;
static FakeCollective* fakeGroup;
static bool fakeGrouping;

static const struct CUfunc_st fakeFunctions[] = {
    {"btrc_test_add", 32u, 2},
    {"btrc_test_spin", 32u, 1},
    {"btrc_test_fault", 32u, 1},
};

/* What the tests read through dlsym to see that a transfer really ran while
 * a kernel was running on another stream. */
unsigned long long fakeCudaOverlapCount(void);

static int fakeEnvironment(const char* name, int fallback) {
    const char* value = getenv(name);
    return value != NULL && value[0] != '\0' ? atoi(value) : fallback;
}

static unsigned long long fakeNow(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (unsigned long long)now.tv_sec * 1000000000ull + (unsigned long long)now.tv_nsec;
}

static void fakeDie(const char* what) {
    fprintf(stderr, "fake_cuda: %s\n", what);
    abort();
}

static void fakeNeedContext(const char* call) {
    if (fakeContextDepth <= 0) {
        fprintf(stderr, "fake_cuda: %s called with no current context\n", call);
        abort();
    }
}

static FakeAllocation* fakeFind(const void* address, size_t size, bool pinned) {
    const char* begin = (const char*)address;
    for (size_t index = 0; index < fakeAllocationCount; index++) {
        FakeAllocation* allocation = &fakeAllocations[index];
        if (allocation->live && allocation->pinned == pinned && begin >= allocation->base && size <= allocation->size &&
            (size_t)(begin - allocation->base) <= allocation->size - size) {
            return allocation;
        }
    }
    return NULL;
}

static void fakeRequire(const void* address, size_t size, bool pinned, const char* what) {
    if (fakeFind(address, size, pinned) == NULL) {
        fprintf(stderr, "fake_cuda: %s touches %zu bytes of %s memory that is freed or was never allocated\n", what, size,
                pinned ? "page-locked" : "device");
        abort();
    }
}

static void* fakeAllocate(size_t size, bool pinned) {
    if (fakeAllocationCount == fakeAllocationCapacity) {
        size_t capacity = fakeAllocationCapacity == 0u ? 64u : fakeAllocationCapacity * 2u;
        FakeAllocation* grown = (FakeAllocation*)realloc(fakeAllocations, capacity * sizeof *grown);
        if (grown == NULL) { fakeDie("out of memory"); }
        fakeAllocations = grown;
        fakeAllocationCapacity = capacity;
    }
    /* Garbage, not zero: the backend must not rely on fresh memory. */
    char* base = (char*)malloc(size);
    if (base == NULL) { return NULL; }
    memset(base, 0xA5, size);
    FakeAllocation* allocation = &fakeAllocations[fakeAllocationCount++];
    allocation->base = base;
    allocation->size = size;
    allocation->live = true;
    allocation->pinned = pinned;
    return base;
}

/* The memory stays mapped and poisoned, so late use is caught, not a crash. */
static bool fakeRelease(const void* address, bool pinned) {
    for (size_t index = 0; index < fakeAllocationCount; index++) {
        FakeAllocation* allocation = &fakeAllocations[index];
        if (allocation->live && allocation->pinned == pinned && allocation->base == (const char*)address) {
            allocation->live = false;
            memset(allocation->base, 0xDD, allocation->size);
            if (!pinned) { fakeDeviceBytes -= allocation->size; }
            return true;
        }
    }
    return false;
}

/* ---- 16-bit storage ---- */

static float fakeHalfToFloat(uint16_t bits) {
    uint32_t sign = (uint32_t)(bits >> 15) << 31;
    uint32_t exponent = (bits >> 10) & 0x1Fu;
    uint32_t fraction = bits & 0x3FFu;
    uint32_t word;
    if (exponent == 0u) {
        if (fraction == 0u) {
            word = sign;
        } else {
            int shift = 0;
            while ((fraction & 0x400u) == 0u) {
                fraction <<= 1u;
                shift++;
            }
            word = sign | ((uint32_t)(113 - shift) << 23) | ((fraction & 0x3FFu) << 13);
        }
    } else if (exponent == 31u) {
        word = sign | 0x7F800000u | (fraction << 13);
    } else {
        word = sign | ((exponent + 112u) << 23) | (fraction << 13);
    }
    float value;
    memcpy(&value, &word, sizeof value);
    return value;
}

/* Round to nearest, ties to even. */
static uint16_t fakeFloatToHalf(float value) {
    uint32_t word;
    memcpy(&word, &value, sizeof word);
    uint16_t sign = (uint16_t)((word >> 16) & 0x8000u);
    int exponent = (int)((word >> 23) & 0xFFu) - 127;
    uint32_t fraction = word & 0x7FFFFFu;
    if (exponent == 128) { return (uint16_t)(sign | 0x7C00u | (fraction != 0u ? 0x200u : 0u)); }
    if (exponent > 15) { return (uint16_t)(sign | 0x7C00u); }
    if (exponent >= -14) {
        uint32_t half = ((uint32_t)(exponent + 15) << 10) | (fraction >> 13);
        uint32_t rest = fraction & 0x1FFFu;
        if (rest > 0x1000u || (rest == 0x1000u && (half & 1u) != 0u)) { half++; }
        return (uint16_t)(sign | half);
    }
    if (exponent < -25) { return sign; }
    uint32_t mantissa = fraction | 0x800000u;
    int shift = -exponent - 1; /* 14 .. 24 */
    uint32_t half = mantissa >> shift;
    uint32_t rest = mantissa & ((1u << shift) - 1u);
    uint32_t tie = 1u << (shift - 1);
    if (rest > tie || (rest == tie && (half & 1u) != 0u)) { half++; }
    return (uint16_t)(sign | half);
}

static float fakeBFloatToFloat(uint16_t bits) {
    uint32_t word = (uint32_t)bits << 16;
    float value;
    memcpy(&value, &word, sizeof value);
    return value;
}

static uint16_t fakeFloatToBFloat(float value) {
    uint32_t word;
    memcpy(&word, &value, sizeof word);
    if ((word & 0x7F800000u) == 0x7F800000u && (word & 0x7FFFFFu) != 0u) { return (uint16_t)((word >> 16) | 0x40u); }
    word += 0x7FFFu + ((word >> 16) & 1u);
    return (uint16_t)(word >> 16);
}

static size_t fakeElementSize(cudaDataType type) { return type == CUDA_R_32F ? 4u : 2u; }

static double fakeLoad(const void* base, long long index, cudaDataType type) {
    if (type == CUDA_R_32F) {
        float value;
        memcpy(&value, (const char*)base + index * 4, sizeof value);
        return (double)value;
    }
    uint16_t bits;
    memcpy(&bits, (const char*)base + index * 2, sizeof bits);
    return (double)(type == CUDA_R_16F ? fakeHalfToFloat(bits) : fakeBFloatToFloat(bits));
}

static void fakeStore(void* base, long long index, cudaDataType type, double value) {
    if (type == CUDA_R_32F) {
        float narrow = (float)value;
        memcpy((char*)base + index * 4, &narrow, sizeof narrow);
        return;
    }
    uint16_t bits = type == CUDA_R_16F ? fakeFloatToHalf((float)value) : fakeFloatToBFloat((float)value);
    memcpy((char*)base + index * 2, &bits, sizeof bits);
}

/* ---- executing queued work ---- */

static bool fakeAnotherKernelRuns(const CUstream stream) {
    for (CUstream other = fakeStreams; other != NULL; other = other->next) {
        if (other != stream && other->kernelRunning) { return true; }
    }
    return false;
}

static void fakeRunKernel(const FakeOp* op) {
    uint32_t count;
    memcpy(&count, op->uniforms, sizeof count);
    if (count > op->threads) { count = op->threads; }
    if (strcmp(op->function->name, "btrc_test_add") == 0) {
        float bias;
        memcpy(&bias, op->uniforms + 16, sizeof bias);
        fakeRequire(op->pointers[0], (size_t)count * 4u, false, "btrc_test_add input");
        fakeRequire(op->pointers[1], (size_t)count * 4u, false, "btrc_test_add output");
        for (uint32_t index = 0; index < count; index++) {
            float value;
            memcpy(&value, (const char*)op->pointers[0] + (size_t)index * 4u, sizeof value);
            value += bias;
            memcpy((char*)op->pointers[1] + (size_t)index * 4u, &value, sizeof value);
        }
    } else if (strcmp(op->function->name, "btrc_test_spin") == 0) {
        uint32_t iterations;
        memcpy(&iterations, op->uniforms + 16, sizeof iterations);
        fakeRequire(op->pointers[0], (size_t)count * 4u, false, "btrc_test_spin output");
        /* value = value * 1664525 + 1013904223, `iterations` times, by squaring the map. */
        uint32_t scale = 1u;
        uint32_t offset = 0u;
        uint32_t stepScale = 1664525u;
        uint32_t stepOffset = 1013904223u;
        for (uint32_t remaining = iterations; remaining != 0u; remaining >>= 1u) {
            if ((remaining & 1u) != 0u) {
                scale *= stepScale;
                offset = offset * stepScale + stepOffset;
            }
            stepOffset = stepOffset * stepScale + stepOffset;
            stepScale *= stepScale;
        }
        for (uint32_t index = 0; index < count; index++) {
            uint32_t value = index * scale + offset;
            memcpy((char*)op->pointers[0] + (size_t)index * 4u, &value, sizeof value);
        }
    } else {
        fakeFaulted = true;
    }
}

static void fakeRunGemm(const FakeGemm* gemm) {
    size_t elementSize = fakeElementSize(gemm->type);
    for (int batch = 0; batch < gemm->batchCount; batch++) {
        const char* a = (const char*)gemm->a + (size_t)batch * (size_t)gemm->strideA * elementSize;
        const char* b = (const char*)gemm->b + (size_t)batch * (size_t)gemm->strideB * elementSize;
        char* c = (char*)gemm->c + (size_t)batch * (size_t)gemm->strideC * elementSize;
        int rowsA = gemm->transa == CUBLAS_OP_N ? gemm->m : gemm->k;
        int columnsA = gemm->transa == CUBLAS_OP_N ? gemm->k : gemm->m;
        int rowsB = gemm->transb == CUBLAS_OP_N ? gemm->k : gemm->n;
        int columnsB = gemm->transb == CUBLAS_OP_N ? gemm->n : gemm->k;
        fakeRequire(a, ((size_t)(columnsA - 1) * (size_t)gemm->lda + (size_t)rowsA) * elementSize, false, "GEMM operand A");
        fakeRequire(b, ((size_t)(columnsB - 1) * (size_t)gemm->ldb + (size_t)rowsB) * elementSize, false, "GEMM operand B");
        fakeRequire(c, ((size_t)(gemm->n - 1) * (size_t)gemm->ldc + (size_t)gemm->m) * elementSize, false, "GEMM operand C");
        for (int column = 0; column < gemm->n; column++) {
            for (int row = 0; row < gemm->m; row++) {
                double sum = 0.0;
                for (int inner = 0; inner < gemm->k; inner++) {
                    long long indexA = gemm->transa == CUBLAS_OP_N ? (long long)row + (long long)inner * gemm->lda
                                                                   : (long long)inner + (long long)row * gemm->lda;
                    long long indexB = gemm->transb == CUBLAS_OP_N ? (long long)inner + (long long)column * gemm->ldb
                                                                   : (long long)column + (long long)inner * gemm->ldb;
                    sum += fakeLoad(a, indexA, gemm->type) * fakeLoad(b, indexB, gemm->type);
                }
                long long indexC = (long long)row + (long long)column * gemm->ldc;
                double previous = gemm->beta == 0.0f ? 0.0 : (double)gemm->beta * fakeLoad(c, indexC, gemm->type);
                fakeStore(c, indexC, gemm->type, (double)gemm->alpha * sum + previous);
            }
        }
    }
}

static cudaDataType fakeCollectiveType(ncclDataType_t type) {
    return type == ncclFloat16 ? CUDA_R_16F : (type == ncclBfloat16 ? CUDA_R_16BF : CUDA_R_32F);
}

static void fakeRunCollective(FakeCollective* collective) {
    cudaDataType type = fakeCollectiveType(collective->type);
    size_t bytes = collective->count * fakeElementSize(type);
    for (int member = 0; member < collective->members; member++) { fakeRequire(collective->buffers[member], bytes, false, "an NCCL buffer"); }
    for (size_t index = 0; index < collective->count; index++) {
        double value = 0.0;
        if (collective->root >= 0) {
            value = fakeLoad(collective->buffers[collective->root], (long long)index, type);
        } else {
            for (int member = 0; member < collective->members; member++) { value += fakeLoad(collective->buffers[member], (long long)index, type); }
        }
        for (int member = 0; member < collective->members; member++) { fakeStore(collective->buffers[member], (long long)index, type, value); }
    }
    collective->done = true;
}

static void fakeStartKernel(CUstream stream, FakeOp* op, unsigned long long now) {
    if (op->started) { return; }
    uint32_t duration = 0u;
    if (strcmp(op->function->name, "btrc_test_spin") == 0) { memcpy(&duration, op->uniforms + 16, sizeof duration); }
    op->started = true;
    op->readyAt = now + duration; /* one nanosecond per iteration */
    stream->kernelRunning = true;
}

/* Whether the op at the head of `stream` can complete now; runs it if so. */
static bool fakeStep(CUstream stream, FakeOp* op, unsigned long long now) {
    if (fakeFaulted) { return true; }
    switch (op->kind) {
    case FAKE_COPY:
        fakeRequire(op->source, op->size, op->sourcePinned, "a copy source");
        fakeRequire(op->destination, op->size, op->destinationPinned, "a copy destination");
        if ((op->sourcePinned || op->destinationPinned) && fakeAnotherKernelRuns(stream)) { fakeOverlaps++; }
        memmove(op->destination, op->source, op->size);
        return true;
    case FAKE_FILL:
        fakeRequire(op->destination, op->size, false, "a fill");
        memset(op->destination, op->fill, op->size);
        return true;
    case FAKE_KERNEL:
        fakeStartKernel(stream, op, now);
        if (now < op->readyAt) { return false; }
        stream->kernelRunning = false;
        fakeRunKernel(op);
        return true;
    case FAKE_RECORD:
        if (op->generation > op->event->completed) { op->event->completed = op->generation; }
        return true;
    case FAKE_WAIT:
        return op->event->completed >= op->generation;
    case FAKE_GEMM:
        fakeRunGemm(&op->gemm);
        return true;
    case FAKE_COLLECTIVE:
        if (!op->started) {
            op->started = true;
            op->collective->arrived++;
        }
        if (op->collective->arrived < op->collective->members) { return false; }
        if (!op->collective->done) { fakeRunCollective(op->collective); }
        return true;
    default:
        return true;
    }
}

static void fakePump(void) {
    bool progress = true;
    while (progress) {
        progress = false;
        unsigned long long now = fakeNow();
        /* A kernel starts when it reaches the head of its stream, before any
         * other stream's work of this round is looked at. */
        for (CUstream stream = fakeStreams; stream != NULL; stream = stream->next) {
            if (stream->head != NULL && stream->head->kind == FAKE_KERNEL && !fakeFaulted) { fakeStartKernel(stream, stream->head, now); }
        }
        for (CUstream stream = fakeStreams; stream != NULL; stream = stream->next) {
            while (stream->head != NULL && fakeStep(stream, stream->head, now)) {
                FakeOp* done = stream->head;
                stream->head = done->next;
                if (stream->head == NULL) { stream->tail = NULL; }
                free(done);
                progress = true;
            }
        }
    }
}

static FakeOp* fakeEnqueue(CUstream stream, FakeKind kind) {
    FakeOp* op = (FakeOp*)calloc(1u, sizeof *op);
    if (op == NULL) { fakeDie("out of memory"); }
    op->kind = kind;
    if (stream->tail != NULL) {
        stream->tail->next = op;
    } else {
        stream->head = op;
    }
    stream->tail = op;
    return op;
}

#define FAKE_ENTER(call)        \
    fakeNeedContext(call);      \
    pthread_mutex_lock(&fakeMutex)
#define FAKE_LEAVE(result)              \
    do {                                \
        pthread_mutex_unlock(&fakeMutex); \
        return (result);                \
    } while (0)

/* ---- cuda.h ---- */

CUresult cuInit(unsigned int flags);
CUresult cuInit(unsigned int flags) {
    (void)flags;
    return fakeEnvironment("FAKE_CUDA_DEVICES", 1) > 0 ? CUDA_SUCCESS : CUDA_ERROR_NO_DEVICE;
}

CUresult cuDeviceGetCount(int* count);
CUresult cuDeviceGetCount(int* count) {
    *count = fakeEnvironment("FAKE_CUDA_DEVICES", 1);
    if (*count > FAKE_MAX_DEVICES) { *count = FAKE_MAX_DEVICES; }
    return CUDA_SUCCESS;
}

CUresult cuDeviceGet(CUdevice* device, int ordinal);
CUresult cuDeviceGet(CUdevice* device, int ordinal) {
    *device = ordinal;
    return CUDA_SUCCESS;
}

CUresult cuDeviceGetName(char* name, int length, CUdevice device);
CUresult cuDeviceGetName(char* name, int length, CUdevice device) {
    snprintf(name, (size_t)length, "Fake CUDA device %d", device);
    return CUDA_SUCCESS;
}

CUresult cuDeviceTotalMem_v2(size_t* bytes, CUdevice device);
CUresult cuDeviceTotalMem_v2(size_t* bytes, CUdevice device) {
    (void)device;
    *bytes = (size_t)fakeEnvironment("FAKE_CUDA_MEMORY_MIB", 256) << 20;
    return CUDA_SUCCESS;
}

CUresult cuDeviceGetAttribute(int* value, CUdevice_attribute attribute, CUdevice device);
CUresult cuDeviceGetAttribute(int* value, CUdevice_attribute attribute, CUdevice device) {
    (void)device;
    switch (attribute) {
    case CU_DEVICE_ATTRIBUTE_MAX_THREADS_PER_BLOCK:
        *value = 1024;
        break;
    case CU_DEVICE_ATTRIBUTE_MAX_GRID_DIM_X:
        *value = 2147483647;
        break;
    case CU_DEVICE_ATTRIBUTE_MAX_GRID_DIM_Y:
    case CU_DEVICE_ATTRIBUTE_MAX_GRID_DIM_Z:
        *value = 65535;
        break;
    case CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR:
        *value = fakeEnvironment("FAKE_CUDA_CAPABILITY", 8);
        break;
    case CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR:
        *value = 6;
        break;
    default:
        return CUDA_ERROR_INVALID_VALUE;
    }
    return CUDA_SUCCESS;
}

static struct CUctx_st* fakeContexts[FAKE_MAX_DEVICES];

CUresult cuDevicePrimaryCtxRetain(CUcontext* context, CUdevice device);
CUresult cuDevicePrimaryCtxRetain(CUcontext* context, CUdevice device) {
    /* Any distinct non-NULL address serves as a context handle. */
    *context = (CUcontext)(void*)&fakeContexts[device];
    return CUDA_SUCCESS;
}

CUresult cuDevicePrimaryCtxRelease_v2(CUdevice device);
CUresult cuDevicePrimaryCtxRelease_v2(CUdevice device) {
    (void)device;
    return CUDA_SUCCESS;
}

CUresult cuCtxPushCurrent_v2(CUcontext context);
CUresult cuCtxPushCurrent_v2(CUcontext context) {
    if (context == NULL) { return CUDA_ERROR_INVALID_CONTEXT; }
    fakeContextDepth++;
    return CUDA_SUCCESS;
}

CUresult cuCtxPopCurrent_v2(CUcontext* context);
CUresult cuCtxPopCurrent_v2(CUcontext* context) {
    if (fakeContextDepth <= 0) { fakeDie("cuCtxPopCurrent with no pushed context"); }
    fakeContextDepth--;
    *context = NULL;
    return CUDA_SUCCESS;
}

CUresult cuMemAlloc_v2(CUdeviceptr* address, size_t size);
CUresult cuMemAlloc_v2(CUdeviceptr* address, size_t size) {
    FAKE_ENTER("cuMemAlloc");
    size_t limit = (size_t)fakeEnvironment("FAKE_CUDA_MEMORY_MIB", 256) << 20;
    if (size == 0u || size > limit - fakeDeviceBytes) { FAKE_LEAVE(size == 0u ? CUDA_ERROR_INVALID_VALUE : CUDA_ERROR_OUT_OF_MEMORY); }
    void* base = fakeAllocate(size, false);
    if (base == NULL) { FAKE_LEAVE(CUDA_ERROR_OUT_OF_MEMORY); }
    fakeDeviceBytes += size;
    *address = (CUdeviceptr)(uintptr_t)base;
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuMemFree_v2(CUdeviceptr address);
CUresult cuMemFree_v2(CUdeviceptr address) {
    FAKE_ENTER("cuMemFree");
    FAKE_LEAVE(fakeRelease((void*)(uintptr_t)address, false) ? CUDA_SUCCESS : CUDA_ERROR_INVALID_VALUE);
}

CUresult cuMemHostAlloc(void** address, size_t size, unsigned int flags);
CUresult cuMemHostAlloc(void** address, size_t size, unsigned int flags) {
    (void)flags;
    FAKE_ENTER("cuMemHostAlloc");
    *address = fakeAllocate(size, true);
    FAKE_LEAVE(*address != NULL ? CUDA_SUCCESS : CUDA_ERROR_OUT_OF_MEMORY);
}

CUresult cuMemFreeHost(void* address);
CUresult cuMemFreeHost(void* address) {
    FAKE_ENTER("cuMemFreeHost");
    FAKE_LEAVE(fakeRelease(address, true) ? CUDA_SUCCESS : CUDA_ERROR_INVALID_VALUE);
}

static CUresult fakeCopy(CUstream stream, void* destination, bool destinationPinned, const void* source, bool sourcePinned, size_t size) {
    FakeOp* op = fakeEnqueue(stream, FAKE_COPY);
    op->destination = destination;
    op->destinationPinned = destinationPinned;
    op->source = source;
    op->sourcePinned = sourcePinned;
    op->size = size;
    return fakeFaulted ? CUDA_ERROR_ILLEGAL_ADDRESS : CUDA_SUCCESS;
}

CUresult cuMemcpyHtoDAsync_v2(CUdeviceptr destination, const void* source, size_t size, CUstream stream);
CUresult cuMemcpyHtoDAsync_v2(CUdeviceptr destination, const void* source, size_t size, CUstream stream) {
    FAKE_ENTER("cuMemcpyHtoDAsync");
    FAKE_LEAVE(fakeCopy(stream, (void*)(uintptr_t)destination, false, source, true, size));
}

CUresult cuMemcpyDtoHAsync_v2(void* destination, CUdeviceptr source, size_t size, CUstream stream);
CUresult cuMemcpyDtoHAsync_v2(void* destination, CUdeviceptr source, size_t size, CUstream stream) {
    FAKE_ENTER("cuMemcpyDtoHAsync");
    FAKE_LEAVE(fakeCopy(stream, destination, true, (const void*)(uintptr_t)source, false, size));
}

CUresult cuMemcpyDtoDAsync_v2(CUdeviceptr destination, CUdeviceptr source, size_t size, CUstream stream);
CUresult cuMemcpyDtoDAsync_v2(CUdeviceptr destination, CUdeviceptr source, size_t size, CUstream stream) {
    FAKE_ENTER("cuMemcpyDtoDAsync");
    FAKE_LEAVE(fakeCopy(stream, (void*)(uintptr_t)destination, false, (const void*)(uintptr_t)source, false, size));
}

CUresult cuMemsetD8Async(CUdeviceptr destination, unsigned char value, size_t size, CUstream stream);
CUresult cuMemsetD8Async(CUdeviceptr destination, unsigned char value, size_t size, CUstream stream) {
    FAKE_ENTER("cuMemsetD8Async");
    FakeOp* op = fakeEnqueue(stream, FAKE_FILL);
    op->destination = (void*)(uintptr_t)destination;
    op->fill = value;
    op->size = size;
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuStreamCreate(CUstream* stream, unsigned int flags);
CUresult cuStreamCreate(CUstream* stream, unsigned int flags) {
    (void)flags;
    FAKE_ENTER("cuStreamCreate");
    CUstream created = (CUstream)calloc(1u, sizeof *created);
    if (created == NULL) { fakeDie("out of memory"); }
    created->next = fakeStreams;
    fakeStreams = created;
    *stream = created;
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuStreamDestroy_v2(CUstream stream);
CUresult cuStreamDestroy_v2(CUstream stream) {
    FAKE_ENTER("cuStreamDestroy");
    fakePump();
    if (stream->head != NULL) { fakeDie("cuStreamDestroy on a stream with queued work"); }
    for (CUstream* link = &fakeStreams; *link != NULL; link = &(*link)->next) {
        if (*link == stream) {
            *link = stream->next;
            break;
        }
    }
    free(stream);
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuStreamSynchronize(CUstream stream);
CUresult cuStreamSynchronize(CUstream stream) {
    FAKE_ENTER("cuStreamSynchronize");
    for (;;) {
        fakePump();
        if (stream->head == NULL) { break; }
        pthread_mutex_unlock(&fakeMutex);
        struct timespec pause = {0, 100000};
        nanosleep(&pause, NULL);
        pthread_mutex_lock(&fakeMutex);
    }
    FAKE_LEAVE(fakeFaulted ? CUDA_ERROR_ILLEGAL_ADDRESS : CUDA_SUCCESS);
}

CUresult cuStreamWaitEvent(CUstream stream, CUevent event, unsigned int flags);
CUresult cuStreamWaitEvent(CUstream stream, CUevent event, unsigned int flags) {
    (void)flags;
    FAKE_ENTER("cuStreamWaitEvent");
    FakeOp* op = fakeEnqueue(stream, FAKE_WAIT);
    op->event = event;
    op->generation = event->recorded;
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuEventCreate(CUevent* event, unsigned int flags);
CUresult cuEventCreate(CUevent* event, unsigned int flags) {
    (void)flags;
    FAKE_ENTER("cuEventCreate");
    /* Never freed: queued work may still name an event that was destroyed. */
    *event = (CUevent)calloc(1u, sizeof **event);
    if (*event == NULL) { fakeDie("out of memory"); }
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuEventRecord(CUevent event, CUstream stream);
CUresult cuEventRecord(CUevent event, CUstream stream) {
    FAKE_ENTER("cuEventRecord");
    FakeOp* op = fakeEnqueue(stream, FAKE_RECORD);
    op->event = event;
    op->generation = ++event->recorded;
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuEventQuery(CUevent event);
CUresult cuEventQuery(CUevent event) {
    FAKE_ENTER("cuEventQuery");
    fakePump();
    if (fakeFaulted) { FAKE_LEAVE(CUDA_ERROR_ILLEGAL_ADDRESS); }
    FAKE_LEAVE(event->completed >= event->recorded ? CUDA_SUCCESS : CUDA_ERROR_NOT_READY);
}

CUresult cuEventDestroy_v2(CUevent event);
CUresult cuEventDestroy_v2(CUevent event) {
    (void)event;
    FAKE_ENTER("cuEventDestroy");
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuModuleLoadDataEx(CUmodule* module, const void* image, unsigned int optionCount, CUjit_option* options, void** values);
CUresult cuModuleLoadDataEx(CUmodule* module, const void* image, unsigned int optionCount, CUjit_option* options, void** values) {
    FAKE_ENTER("cuModuleLoadDataEx");
    const char* text = (const char*)image;
    if (strstr(text, ".version") == NULL || strstr(text, ".address_size 64") == NULL) {
        char* log = NULL;
        size_t logSize = 0u;
        for (unsigned int index = 0; index < optionCount; index++) {
            if (options[index] == CU_JIT_ERROR_LOG_BUFFER) { log = (char*)values[index]; }
            if (options[index] == CU_JIT_ERROR_LOG_BUFFER_SIZE_BYTES) { logSize = (size_t)(uintptr_t)values[index]; }
        }
        if (log != NULL && logSize != 0u) { snprintf(log, logSize, "ptxas application ptx input, line 1; fatal   : Parsing error near '': syntax error\n"); }
        FAKE_LEAVE(CUDA_ERROR_INVALID_PTX);
    }
    *module = (CUmodule)calloc(1u, sizeof **module);
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuModuleUnload(CUmodule module);
CUresult cuModuleUnload(CUmodule module) {
    FAKE_ENTER("cuModuleUnload");
    for (CUstream stream = fakeStreams; stream != NULL; stream = stream->next) {
        for (const FakeOp* op = stream->head; op != NULL; op = op->next) {
            if (op->kind == FAKE_KERNEL && !fakeFaulted) { fakeDie("cuModuleUnload while a kernel is queued"); }
        }
    }
    free(module);
    FAKE_LEAVE(CUDA_SUCCESS);
}

CUresult cuModuleGetFunction(CUfunction* function, CUmodule module, const char* name);
CUresult cuModuleGetFunction(CUfunction* function, CUmodule module, const char* name) {
    (void)module;
    FAKE_ENTER("cuModuleGetFunction");
    for (size_t index = 0; index < sizeof fakeFunctions / sizeof fakeFunctions[0]; index++) {
        if (strcmp(fakeFunctions[index].name, name) == 0) {
            /* The table is constant; CUDA's handle type is not const. */
            memcpy(function, &(const struct CUfunc_st*){&fakeFunctions[index]}, sizeof *function);
            FAKE_LEAVE(CUDA_SUCCESS);
        }
    }
    FAKE_LEAVE(CUDA_ERROR_NOT_FOUND);
}

CUresult cuLaunchKernel(CUfunction function, unsigned int gridX, unsigned int gridY, unsigned int gridZ, unsigned int blockX, unsigned int blockY,
                        unsigned int blockZ, unsigned int sharedBytes, CUstream stream, void** parameters, void** extra);
CUresult cuLaunchKernel(CUfunction function, unsigned int gridX, unsigned int gridY, unsigned int gridZ, unsigned int blockX, unsigned int blockY,
                        unsigned int blockZ, unsigned int sharedBytes, CUstream stream, void** parameters, void** extra) {
    (void)sharedBytes;
    (void)extra;
    FAKE_ENTER("cuLaunchKernel");
    if (gridX == 0u || gridY == 0u || gridZ == 0u || gridY > 65535u || gridZ > 65535u || (unsigned long long)blockX * blockY * blockZ > 1024u) {
        FAKE_LEAVE(CUDA_ERROR_INVALID_VALUE);
    }
    if (fakeFaulted) { FAKE_LEAVE(CUDA_ERROR_ILLEGAL_ADDRESS); }
    FakeOp* op = fakeEnqueue(stream, FAKE_KERNEL);
    op->function = function;
    op->threads = gridX * gridY * gridZ * blockX * blockY * blockZ;
    /* Parameters are copied at the call, as CUDA copies them. */
    memcpy(op->uniforms, parameters[0], function->uniformSize);
    for (int index = 0; index < function->pointerCount; index++) {
        CUdeviceptr address;
        memcpy(&address, parameters[1 + index], sizeof address);
        op->pointers[index] = (void*)(uintptr_t)address;
    }
    FAKE_LEAVE(CUDA_SUCCESS);
}

unsigned long long fakeCudaOverlapCount(void) {
    pthread_mutex_lock(&fakeMutex);
    unsigned long long count = fakeOverlaps;
    pthread_mutex_unlock(&fakeMutex);
    return count;
}

/* ---- cublas_api.h ---- */

cublasStatus_t cublasCreate_v2(cublasHandle_t* handle);
cublasStatus_t cublasCreate_v2(cublasHandle_t* handle) {
    fakeNeedContext("cublasCreate");
    *handle = (cublasHandle_t)calloc(1u, sizeof **handle);
    return *handle != NULL ? CUBLAS_STATUS_SUCCESS : CUBLAS_STATUS_ALLOC_FAILED;
}

cublasStatus_t cublasDestroy_v2(cublasHandle_t handle);
cublasStatus_t cublasDestroy_v2(cublasHandle_t handle) {
    free(handle);
    return CUBLAS_STATUS_SUCCESS;
}

cublasStatus_t cublasSetStream_v2(cublasHandle_t handle, CUstream stream);
cublasStatus_t cublasSetStream_v2(cublasHandle_t handle, CUstream stream) {
    handle->stream = stream;
    return CUBLAS_STATUS_SUCCESS;
}

static cublasStatus_t fakeGemm(cublasHandle_t handle, const FakeGemm* gemm) {
    fakeNeedContext("cuBLAS GEMM");
    if (gemm->m < 0 || gemm->n < 0 || gemm->k < 0 || gemm->lda < 1 || gemm->ldb < 1 || gemm->ldc < (gemm->m > 1 ? gemm->m : 1)) {
        return CUBLAS_STATUS_INVALID_VALUE;
    }
    if (gemm->type != CUDA_R_32F && fakeEnvironment("FAKE_CUDA_NO_HALF_GEMM", 0) != 0) { return CUBLAS_STATUS_NOT_SUPPORTED; }
    pthread_mutex_lock(&fakeMutex);
    FakeOp* op = fakeEnqueue(handle->stream, FAKE_GEMM);
    op->gemm = *gemm;
    pthread_mutex_unlock(&fakeMutex);
    return CUBLAS_STATUS_SUCCESS;
}

cublasStatus_t cublasSgemm_v2(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k, const float* alpha,
                              const float* a, int lda, const float* b, int ldb, const float* beta, float* c, int ldc);
cublasStatus_t cublasSgemm_v2(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k, const float* alpha,
                              const float* a, int lda, const float* b, int ldb, const float* beta, float* c, int ldc) {
    FakeGemm gemm = {transa, transb, m, n, k, *alpha, *beta, (void*)(uintptr_t)a, (void*)(uintptr_t)b, c, CUDA_R_32F, lda, ldb, ldc, 0, 0, 0, 1};
    return fakeGemm(handle, &gemm);
}

cublasStatus_t cublasSgemmStridedBatched(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k,
                                         const float* alpha, const float* a, int lda, long long int strideA, const float* b, int ldb,
                                         long long int strideB, const float* beta, float* c, int ldc, long long int strideC, int batchCount);
cublasStatus_t cublasSgemmStridedBatched(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k,
                                         const float* alpha, const float* a, int lda, long long int strideA, const float* b, int ldb,
                                         long long int strideB, const float* beta, float* c, int ldc, long long int strideC, int batchCount) {
    FakeGemm gemm = {transa, transb, m, n, k, *alpha, *beta, (void*)(uintptr_t)a, (void*)(uintptr_t)b, c, CUDA_R_32F, lda, ldb, ldc,
                     strideA, strideB, strideC, batchCount};
    return fakeGemm(handle, &gemm);
}

cublasStatus_t cublasGemmEx(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k, const void* alpha,
                            const void* a, cudaDataType typeA, int lda, const void* b, cudaDataType typeB, int ldb, const void* beta, void* c,
                            cudaDataType typeC, int ldc, cublasComputeType_t computeType, cublasGemmAlgo_t algorithm);
cublasStatus_t cublasGemmEx(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k, const void* alpha,
                            const void* a, cudaDataType typeA, int lda, const void* b, cudaDataType typeB, int ldb, const void* beta, void* c,
                            cudaDataType typeC, int ldc, cublasComputeType_t computeType, cublasGemmAlgo_t algorithm) {
    (void)algorithm;
    if (computeType != CUBLAS_COMPUTE_32F || typeA != typeB || typeA != typeC) { return CUBLAS_STATUS_NOT_SUPPORTED; }
    FakeGemm gemm = {transa, transb, m, n, k, *(const float*)alpha, *(const float*)beta, (void*)(uintptr_t)a, (void*)(uintptr_t)b, c, typeA,
                     lda, ldb, ldc, 0, 0, 0, 1};
    return fakeGemm(handle, &gemm);
}

cublasStatus_t cublasGemmStridedBatchedEx(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k,
                                          const void* alpha, const void* a, cudaDataType typeA, int lda, long long int strideA, const void* b,
                                          cudaDataType typeB, int ldb, long long int strideB, const void* beta, void* c, cudaDataType typeC,
                                          int ldc, long long int strideC, int batchCount, cublasComputeType_t computeType,
                                          cublasGemmAlgo_t algorithm);
cublasStatus_t cublasGemmStridedBatchedEx(cublasHandle_t handle, cublasOperation_t transa, cublasOperation_t transb, int m, int n, int k,
                                          const void* alpha, const void* a, cudaDataType typeA, int lda, long long int strideA, const void* b,
                                          cudaDataType typeB, int ldb, long long int strideB, const void* beta, void* c, cudaDataType typeC,
                                          int ldc, long long int strideC, int batchCount, cublasComputeType_t computeType,
                                          cublasGemmAlgo_t algorithm) {
    (void)algorithm;
    if (computeType != CUBLAS_COMPUTE_32F || typeA != typeB || typeA != typeC) { return CUBLAS_STATUS_NOT_SUPPORTED; }
    FakeGemm gemm = {transa, transb, m, n, k, *(const float*)alpha, *(const float*)beta, (void*)(uintptr_t)a, (void*)(uintptr_t)b, c, typeA,
                     lda, ldb, ldc, strideA, strideB, strideC, batchCount};
    return fakeGemm(handle, &gemm);
}

/* ---- nccl.h ---- */

ncclResult_t ncclGetVersion(int* version);
ncclResult_t ncclGetVersion(int* version) {
    *version = fakeEnvironment("FAKE_NCCL_VERSION", 22304);
    return ncclSuccess;
}

ncclResult_t ncclCommInitAll(ncclComm_t* communicators, int count, const int* devices);
ncclResult_t ncclCommInitAll(ncclComm_t* communicators, int count, const int* devices) {
    if (count <= 0 || count > FAKE_MAX_DEVICES) { return ncclInvalidArgument; }
    for (int index = 0; index < count; index++) {
        for (int other = 0; other < index; other++) {
            if (devices[other] == devices[index]) { return ncclInvalidUsage; }
        }
        communicators[index] = (ncclComm_t)calloc(1u, sizeof **communicators);
        if (communicators[index] == NULL) { return ncclSystemError; }
        communicators[index]->rank = index;
        communicators[index]->members = count;
    }
    return ncclSuccess;
}

ncclResult_t ncclCommDestroy(ncclComm_t communicator);
ncclResult_t ncclCommDestroy(ncclComm_t communicator) {
    free(communicator);
    return ncclSuccess;
}

const char* ncclGetErrorString(ncclResult_t result);
const char* ncclGetErrorString(ncclResult_t result) {
    switch (result) {
    case ncclSuccess:
        return "no error";
    case ncclInvalidArgument:
        return "invalid argument";
    case ncclInvalidUsage:
        return "invalid usage";
    default:
        return "unhandled error";
    }
}

ncclResult_t ncclGroupStart(void);
ncclResult_t ncclGroupStart(void) {
    pthread_mutex_lock(&fakeMutex);
    fakeGrouping = true;
    fakeGroup = NULL;
    pthread_mutex_unlock(&fakeMutex);
    return ncclSuccess;
}

ncclResult_t ncclGroupEnd(void);
ncclResult_t ncclGroupEnd(void) {
    pthread_mutex_lock(&fakeMutex);
    bool complete = fakeGroup == NULL || fakeGroup->calls == fakeGroup->members;
    fakeGrouping = false;
    fakeGroup = NULL;
    pthread_mutex_unlock(&fakeMutex);
    return complete ? ncclSuccess : ncclInvalidUsage;
}

static ncclResult_t fakeCollectiveCall(void* buffer, size_t count, ncclDataType_t type, int root, ncclComm_t communicator, CUstream stream) {
    if (fakeContextDepth != 0) { fakeDie("NCCL called while the backend holds a context current"); }
    pthread_mutex_lock(&fakeMutex);
    if (!fakeGrouping) {
        pthread_mutex_unlock(&fakeMutex);
        return ncclInvalidUsage;
    }
    if (fakeGroup == NULL) {
        fakeGroup = (FakeCollective*)calloc(1u, sizeof *fakeGroup);
        if (fakeGroup == NULL) { fakeDie("out of memory"); }
        fakeGroup->members = communicator->members;
        fakeGroup->root = root;
        fakeGroup->count = count;
        fakeGroup->type = type;
    }
    fakeGroup->buffers[communicator->rank] = buffer;
    fakeGroup->calls++;
    FakeOp* op = fakeEnqueue(stream, FAKE_COLLECTIVE);
    op->collective = fakeGroup;
    pthread_mutex_unlock(&fakeMutex);
    return ncclSuccess;
}

ncclResult_t ncclAllReduce(const void* send, void* receive, size_t count, ncclDataType_t type, ncclRedOp_t operation, ncclComm_t communicator,
                           CUstream stream);
ncclResult_t ncclAllReduce(const void* send, void* receive, size_t count, ncclDataType_t type, ncclRedOp_t operation, ncclComm_t communicator,
                           CUstream stream) {
    if (send != receive || operation != ncclSum) { return ncclInvalidArgument; }
    return fakeCollectiveCall(receive, count, type, -1, communicator, stream);
}

ncclResult_t ncclBroadcast(const void* send, void* receive, size_t count, ncclDataType_t type, int root, ncclComm_t communicator, CUstream stream);
ncclResult_t ncclBroadcast(const void* send, void* receive, size_t count, ncclDataType_t type, int root, ncclComm_t communicator, CUstream stream) {
    if (send != receive || root < 0 || root >= communicator->members) { return ncclInvalidArgument; }
    return fakeCollectiveCall(receive, count, type, root, communicator, stream);
}
