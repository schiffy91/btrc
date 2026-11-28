/* The driver's vendor GEMM against a CPU reference in double precision:
 * row-major operands, transposes, offsets, row strides, scalars, batches and
 * 16-bit storage. Without cuBLAS the member refuses and nothing else runs. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#include <math.h>

typedef struct Operand {
    uint32_t rows;
    uint32_t columns;
    uint32_t rowStride;
    uint32_t offset; /* elements before the first matrix */
    bool transpose;
} Operand;

static uint32_t elementSize(uint32_t type) { return type == BTRC_GPU_BLAS_FLOAT ? 4u : 2u; }

/* Values here are exactly representable in every storage type. */
static void store(void* base, uint64_t index, uint32_t type, float value) {
    uint32_t word;
    memcpy(&word, &value, sizeof word);
    if (type == BTRC_GPU_BLAS_FLOAT) {
        memcpy((char*)base + index * 4u, &value, sizeof value);
    } else if (type == BTRC_GPU_BLAS_BFLOAT16) {
        uint16_t bits = (uint16_t)(word >> 16);
        memcpy((char*)base + index * 2u, &bits, sizeof bits);
    } else {
        uint16_t bits = 0u;
        if ((word & 0x7FFFFFFFu) != 0u) {
            uint32_t exponent = ((word >> 23) & 0xFFu) - 127u + 15u;
            bits = (uint16_t)(((word >> 16) & 0x8000u) | (exponent << 10) | ((word >> 13) & 0x3FFu));
        }
        memcpy((char*)base + index * 2u, &bits, sizeof bits);
    }
}

static double load(const void* base, uint64_t index, uint32_t type) {
    float value;
    if (type == BTRC_GPU_BLAS_FLOAT) {
        memcpy(&value, (const char*)base + index * 4u, sizeof value);
        return (double)value;
    }
    uint16_t bits;
    memcpy(&bits, (const char*)base + index * 2u, sizeof bits);
    uint32_t word;
    if (type == BTRC_GPU_BLAS_BFLOAT16) {
        word = (uint32_t)bits << 16;
    } else if ((bits & 0x7FFFu) == 0u) {
        word = (uint32_t)(bits & 0x8000u) << 16;
    } else {
        word = ((uint32_t)(bits & 0x8000u) << 16) | ((((uint32_t)(bits >> 10) & 0x1Fu) + 112u) << 23) | ((uint32_t)(bits & 0x3FFu) << 13);
    }
    memcpy(&value, &word, sizeof value);
    return (double)value;
}

static uint64_t batchStride(Operand operand) { return (uint64_t)operand.rows * operand.rowStride + 3u; }

static uint64_t position(Operand operand, uint32_t batch, uint32_t row, uint32_t column) {
    return operand.offset + batch * batchStride(operand) + (uint64_t)row * operand.rowStride + column;
}

/* op(M)[row][column] of batch `batch`. */
static double element(const void* base, Operand operand, uint32_t type, uint32_t batch, uint32_t row, uint32_t column) {
    return operand.transpose ? load(base, position(operand, batch, column, row), type) : load(base, position(operand, batch, row, column), type);
}

static BtrcGpuBlasOperand describe(BtrcGpuBuffer* buffer, Operand operand, uint32_t type) {
    BtrcGpuBlasOperand described;
    memset(&described, 0, sizeof described);
    described.buffer = buffer;
    described.offset = (uint64_t)operand.offset * elementSize(type);
    described.batchStride = batchStride(operand) * elementSize(type);
    described.rows = operand.rows;
    described.columns = operand.columns;
    described.rowStride = operand.rowStride;
    described.transpose = operand.transpose;
    return described;
}

static void runCase(BtrcGpuDevice* device, const char* label, uint32_t type, Operand a, Operand b, Operand c, float alpha, float beta,
                    uint32_t batchCount, double tolerance) {
    const BtrcGpuDriver* cuda = harnessDriver();
    uint64_t countA = a.offset + batchCount * batchStride(a);
    uint64_t countB = b.offset + batchCount * batchStride(b);
    uint64_t countC = c.offset + batchCount * batchStride(c);
    BtrcGpuBuffer* bufferA = harnessBuffer(device, countA * elementSize(type), BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* bufferB = harnessBuffer(device, countB * elementSize(type), BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* bufferC = harnessBuffer(device, countC * elementSize(type), BTRC_GPU_STORAGE_SHARED);
    void* hostA = cuda->buffer_contents(bufferA);
    void* hostB = cuda->buffer_contents(bufferB);
    void* hostC = cuda->buffer_contents(bufferC);
    for (uint64_t index = 0; index < countA; index++) { store(hostA, index, type, (float)((int)((index * 7u) % 17u) - 8) / 4.0f); }
    for (uint64_t index = 0; index < countB; index++) { store(hostB, index, type, (float)((int)((index * 5u) % 13u) - 6) / 2.0f); }
    for (uint64_t index = 0; index < countC; index++) { store(hostC, index, type, (float)(index % 5u) / 2.0f); }
    double* before = (double*)malloc((size_t)countC * sizeof *before);
    CHECK(before != NULL);
    for (uint64_t index = 0; index < countC; index++) { before[index] = load(hostC, index, type); }
    cuda->buffer_did_modify(bufferA, 0u, countA * elementSize(type));
    cuda->buffer_did_modify(bufferB, 0u, countB * elementSize(type));
    cuda->buffer_did_modify(bufferC, 0u, countC * elementSize(type));

    BtrcGpuBlasGemm gemm;
    memset(&gemm, 0, sizeof gemm);
    gemm.type = type;
    gemm.batchCount = batchCount;
    gemm.alpha = alpha;
    gemm.beta = beta;
    gemm.a = describe(bufferA, a, type);
    gemm.b = describe(bufferB, b, type);
    gemm.c = describe(bufferC, c, type);
    BtrcGpuError error;
    BtrcGpuBatch* batch = harnessBatch(device);
    CHECK_CALL(cuda->blas_gemm(batch, &gemm, &error), error);
    harnessRun(batch);

    uint32_t inner = a.transpose ? a.rows : a.columns;
    double* expected = (double*)malloc((size_t)countC * sizeof *expected);
    CHECK(expected != NULL);
    memcpy(expected, before, (size_t)countC * sizeof *expected);
    for (uint32_t index = 0; index < batchCount; index++) {
        for (uint32_t row = 0; row < c.rows; row++) {
            for (uint32_t column = 0; column < c.columns; column++) {
                double sum = 0.0;
                for (uint32_t k = 0; k < inner; k++) { sum += element(hostA, a, type, index, row, k) * element(hostB, b, type, index, k, column); }
                uint64_t at = position(c, index, row, column);
                expected[at] = (double)alpha * sum + (double)beta * before[at];
            }
        }
    }
    for (uint64_t index = 0; index < countC; index++) {
        double actual = load(hostC, index, type);
        double allowed = tolerance * fabs(expected[index]) + 1e-6;
        if (fabs(actual - expected[index]) > allowed) {
            fprintf(stderr, "%s: element %llu is %.9g, expected %.9g\n", label, (unsigned long long)index, actual, expected[index]);
            exit(1);
        }
    }
    free(before);
    free(expected);
    cuda->buffer_destroy(bufferA);
    cuda->buffer_destroy(bufferB);
    cuda->buffer_destroy(bufferC);
    printf("ok %s\n", label);
}

static bool typeSupported(BtrcGpuDevice* device, uint32_t type) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuBuffer* buffer = harnessBuffer(device, 64u, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBlasGemm gemm;
    memset(&gemm, 0, sizeof gemm);
    gemm.type = type;
    gemm.batchCount = 1u;
    gemm.alpha = 1.0f;
    gemm.a.buffer = buffer;
    gemm.a.rows = gemm.a.columns = gemm.a.rowStride = 1u;
    gemm.b = gemm.a;
    gemm.b.offset = 16u;
    gemm.c = gemm.a;
    gemm.c.offset = 32u;
    BtrcGpuError error;
    memset(&error, 0, sizeof error);
    BtrcGpuBatch* batch = harnessBatch(device);
    bool supported = cuda->blas_gemm(batch, &gemm, &error);
    if (!supported) { CHECK(error.status == BTRC_GPU_UNSUPPORTED); }
    cuda->batch_discard(batch);
    cuda->buffer_destroy(buffer);
    return supported;
}

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuDevice* device = harnessOpen(0);
    BtrcGpuDeviceInfo info;
    cuda->device_info(device, &info);
    if ((info.features & BTRC_GPU_FEATURE_BLAS) == 0u) {
        CHECK(!typeSupported(device, BTRC_GPU_BLAS_FLOAT));
        cuda->device_close(device);
        printf("PASS no vendor GEMM: the member refuses\n");
        return 0;
    }
    CHECK(typeSupported(device, BTRC_GPU_BLAS_FLOAT));

    Operand a = {3u, 4u, 4u, 0u, false};
    Operand b = {4u, 5u, 5u, 0u, false};
    Operand c = {3u, 5u, 5u, 0u, false};
    runCase(device, "float plain", BTRC_GPU_BLAS_FLOAT, a, b, c, 1.0f, 0.0f, 1u, 1e-5);
    runCase(device, "float scaled and accumulated", BTRC_GPU_BLAS_FLOAT, a, b, c, 0.5f, 2.0f, 1u, 1e-5);
    Operand aTransposed = {4u, 3u, 3u, 0u, true};
    Operand bTransposed = {5u, 4u, 4u, 0u, true};
    runCase(device, "float transposed A", BTRC_GPU_BLAS_FLOAT, aTransposed, b, c, 1.0f, 0.0f, 1u, 1e-5);
    runCase(device, "float transposed B", BTRC_GPU_BLAS_FLOAT, a, bTransposed, c, 1.0f, 1.0f, 1u, 1e-5);
    runCase(device, "float both transposed", BTRC_GPU_BLAS_FLOAT, aTransposed, bTransposed, c, -1.0f, 0.0f, 1u, 1e-5);
    Operand aStrided = {3u, 4u, 6u, 5u, false};
    Operand bStrided = {4u, 5u, 9u, 2u, false};
    Operand cStrided = {3u, 5u, 7u, 11u, false};
    runCase(device, "float offsets and row strides", BTRC_GPU_BLAS_FLOAT, aStrided, bStrided, cStrided, 1.0f, 0.5f, 1u, 1e-5);
    runCase(device, "float batched", BTRC_GPU_BLAS_FLOAT, aStrided, bTransposed, cStrided, 2.0f, 1.0f, 3u, 1e-5);

    if (typeSupported(device, BTRC_GPU_BLAS_FLOAT16)) {
        runCase(device, "Float16 plain", BTRC_GPU_BLAS_FLOAT16, a, b, c, 1.0f, 0.0f, 1u, 2e-3);
        runCase(device, "Float16 batched and transposed", BTRC_GPU_BLAS_FLOAT16, aTransposed, bStrided, cStrided, 0.5f, 1.0f, 2u, 2e-3);
    } else {
        printf("ok Float16 refused by this cuBLAS\n");
    }
    if (typeSupported(device, BTRC_GPU_BLAS_BFLOAT16)) {
        runCase(device, "BFloat16 plain", BTRC_GPU_BLAS_BFLOAT16, a, b, c, 1.0f, 0.0f, 1u, 1e-2);
        runCase(device, "BFloat16 batched and transposed", BTRC_GPU_BLAS_BFLOAT16, aTransposed, bStrided, cStrided, 0.5f, 1.0f, 2u, 1e-2);
    } else {
        printf("ok BFloat16 refused by this cuBLAS\n");
    }
    cuda->device_close(device);
    printf("PASS vendor GEMM\n");
    return 0;
}
