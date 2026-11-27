/* The Metal driver's vendor GEMM (the `blas_gemm` table member, over
 * MPSMatrixMultiplication) against a CPU reference computed in double:
 * C = alpha * op(A) * op(B) + beta * C, row-major, with row strides, byte
 * offsets, transposed operands and batches.
 *
 * The tolerance is section 9.5's for float, relative 1e-5 with an absolute
 * floor of 1e-6, measured against the magnitude of the terms,
 * |alpha| * sum(|a| * |b|) + |beta| * |c|. A float sum cannot be held to a
 * fraction of its own value where its terms cancel; for terms of one sign
 * the two readings are the same number. */
#import <Foundation/Foundation.h>

#include "MetalHarness.h"

typedef struct Matrix {
	BtrcGpuBuffer* buffer;
	uint32_t rows;
	uint32_t columns;
	uint32_t stride;  /* elements between rows */
	uint64_t offset;  /* elements before the first matrix */
	uint64_t advance; /* elements between consecutive matrices */
	bool transpose;
	bool half;
} Matrix;

static size_t elementSize(const Matrix* matrix) { return matrix->half ? sizeof(uint16_t) : sizeof(float); }

static double element(const Matrix* matrix, uint32_t batch, uint32_t row, uint32_t column) {
	size_t index = (size_t)(matrix->offset + matrix->advance * batch) + (size_t)row * matrix->stride + column;
	return (double)((const float*)harnessDriver->buffer_contents(matrix->buffer))[index];
}

/* op(M)[row][column]. */
static double operandElement(const Matrix* matrix, uint32_t batch, uint32_t row, uint32_t column) {
	return matrix->transpose ? element(matrix, batch, column, row) : element(matrix, batch, row, column);
}

static Matrix matrixCreate(uint32_t rows, uint32_t columns, uint32_t padding, uint64_t offset, uint32_t batches, bool transpose, bool half,
	uint32_t* seed) {
	Matrix matrix = {.rows = rows, .columns = columns, .stride = columns + padding, .offset = offset, .transpose = transpose, .half = half};
	matrix.advance = (uint64_t)rows * matrix.stride + 5u;
	uint64_t elements = offset + matrix.advance * batches;
	matrix.buffer = harnessShared(elements * elementSize(&matrix));
	void* contents = harnessDriver->buffer_contents(matrix.buffer);
	for (uint64_t index = 0; index < elements; index++) {
		/* Half buffers are only ever refused, so their bytes do not matter. */
		if (!half) { ((float*)contents)[index] = ((float)(harnessRandom(seed) % 2001u) - 1000.0f) / 500.0f; }
	}
	return matrix;
}

static BtrcGpuBlasOperand operand(const Matrix* matrix) {
	BtrcGpuBlasOperand result = {
		.buffer = matrix->buffer,
		.offset = matrix->offset * elementSize(matrix),
		.batchStride = matrix->advance * elementSize(matrix),
		.rows = matrix->rows,
		.columns = matrix->columns,
		.rowStride = matrix->stride,
		.transpose = matrix->transpose,
	};
	return result;
}

/* Multiplies on the GPU and compares every element of every batch. */
static void multiply(Matrix* a, Matrix* b, Matrix* c, uint32_t batches, float alpha, float beta) {
	uint32_t interior = a->transpose ? a->rows : a->columns;
	size_t results = (size_t)batches * c->rows * c->columns;
	double* expected = malloc(results * sizeof(double));
	double* magnitude = malloc(results * sizeof(double));
	for (uint32_t batch = 0; batch < batches; batch++) {
		for (uint32_t row = 0; row < c->rows; row++) {
			for (uint32_t column = 0; column < c->columns; column++) {
				double sum = 0.0;
				double terms = 0.0;
				for (uint32_t inner = 0; inner < interior; inner++) {
					double product = operandElement(a, batch, row, inner) * operandElement(b, batch, inner, column);
					sum += product;
					terms += fabs(product);
				}
				size_t at = ((size_t)batch * c->rows + row) * c->columns + column;
				expected[at] = (double)alpha * sum + (double)beta * element(c, batch, row, column);
				magnitude[at] = fabs((double)alpha) * terms + fabs((double)beta * element(c, batch, row, column));
			}
		}
	}
	BtrcGpuBlasGemm gemm = {
		.type = BTRC_GPU_BLAS_FLOAT,
		.batchCount = batches,
		.alpha = alpha,
		.beta = beta,
		.a = operand(a),
		.b = operand(b),
		.c = operand(c),
	};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->blas_gemm(batch, &gemm, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	double worst = 0.0;
	for (uint32_t index = 0; index < batches; index++) {
		for (uint32_t row = 0; row < c->rows; row++) {
			for (uint32_t column = 0; column < c->columns; column++) {
				size_t at = ((size_t)index * c->rows + row) * c->columns + column;
				double wanted = expected[at];
				double found = element(c, index, row, column);
				double allowed = magnitude[at] * 1e-5 > 1e-6 ? magnitude[at] * 1e-5 : 1e-6;
				double error = fabs(found - wanted);
				if (magnitude[at] > 0.0 && error / magnitude[at] > worst) { worst = error / magnitude[at]; }
				HARNESS_CHECK(error <= allowed, "batch %u c[%u][%u] = %.9g, expected %.9g", index, row, column, found, wanted);
			}
		}
	}
	printf("worst error %.3g of the terms' magnitude over %zu elements\n", worst, results);
	free(expected);
	free(magnitude);
	harnessDriver->buffer_destroy(a->buffer);
	harnessDriver->buffer_destroy(b->buffer);
	harnessDriver->buffer_destroy(c->buffer);
}

static void requireBlas(void) {
	BtrcGpuDeviceInfo info;
	harnessDriver->device_info(harnessDevice, &info);
	HARNESS_CHECK((info.features & BTRC_GPU_FEATURE_BLAS) != 0u, "the device reports no vendor GEMM");
	HARNESS_CHECK(harnessDriver->blas_gemm != NULL, "the Metal table has a blas_gemm member");
}

static void caseFloat(void) {
	requireBlas();
	uint32_t seed = 1u;
	Matrix a = matrixCreate(17u, 23u, 0u, 0u, 1u, false, false, &seed);
	Matrix b = matrixCreate(23u, 9u, 0u, 0u, 1u, false, false, &seed);
	Matrix c = matrixCreate(17u, 9u, 0u, 0u, 1u, false, false, &seed);
	multiply(&a, &b, &c, 1u, 1.0f, 0.0f);
}

/* alpha and beta, rows wider than their matrices, and matrices that start
 * inside their buffers. */
static void caseStridesAndScaling(void) {
	requireBlas();
	uint32_t seed = 2u;
	Matrix a = matrixCreate(64u, 48u, 3u, 7u, 1u, false, false, &seed);
	Matrix b = matrixCreate(48u, 31u, 1u, 12u, 1u, false, false, &seed);
	Matrix c = matrixCreate(64u, 31u, 5u, 4u, 1u, false, false, &seed);
	multiply(&a, &b, &c, 1u, 0.75f, -1.5f);
}

static void caseTransposed(void) {
	requireBlas();
	uint32_t seed = 3u;
	/* op(A) is 12x20 and op(B) is 20x15. */
	Matrix a = matrixCreate(20u, 12u, 2u, 0u, 1u, true, false, &seed);
	Matrix b = matrixCreate(15u, 20u, 0u, 3u, 1u, true, false, &seed);
	Matrix c = matrixCreate(12u, 15u, 0u, 0u, 1u, false, false, &seed);
	multiply(&a, &b, &c, 1u, 2.0f, 0.5f);
	Matrix left = matrixCreate(20u, 12u, 0u, 0u, 1u, true, false, &seed);
	Matrix right = matrixCreate(20u, 15u, 0u, 0u, 1u, false, false, &seed);
	Matrix result = matrixCreate(12u, 15u, 0u, 0u, 1u, false, false, &seed);
	multiply(&left, &right, &result, 1u, 1.0f, 0.0f);
}

static void caseBatched(void) {
	requireBlas();
	uint32_t seed = 4u;
	Matrix a = matrixCreate(8u, 16u, 1u, 2u, 4u, false, false, &seed);
	Matrix b = matrixCreate(16u, 8u, 0u, 0u, 4u, false, false, &seed);
	Matrix c = matrixCreate(8u, 8u, 2u, 1u, 4u, false, false, &seed);
	multiply(&a, &b, &c, 4u, 1.0f, 1.0f);
}

/* A larger product, the size of a small attention head. */
static void caseLarge(void) {
	requireBlas();
	uint32_t seed = 5u;
	Matrix a = matrixCreate(256u, 384u, 0u, 0u, 1u, false, false, &seed);
	Matrix b = matrixCreate(384u, 192u, 0u, 0u, 1u, false, false, &seed);
	Matrix c = matrixCreate(256u, 192u, 0u, 0u, 1u, false, false, &seed);
	multiply(&a, &b, &c, 1u, 1.0f, 0.0f);
}

/* What MPS cannot multiply to the language's rules is refused, so
 * Library.GPU.Blas runs its own kernel: MPS has no BFloat16 product, does
 * its Float16 product in 16-bit arithmetic, and cannot write a transposed
 * result. */
static void caseUnsupported(void) {
	requireBlas();
	uint32_t seed = 6u;
	Matrix a = matrixCreate(4u, 4u, 0u, 0u, 1u, false, true, &seed);
	Matrix b = matrixCreate(4u, 4u, 0u, 0u, 1u, false, true, &seed);
	Matrix c = matrixCreate(4u, 4u, 0u, 0u, 1u, false, true, &seed);
	BtrcGpuBlasGemm gemm = {.type = BTRC_GPU_BLAS_BFLOAT16, .batchCount = 1u, .alpha = 1.0f, .a = operand(&a), .b = operand(&b), .c = operand(&c)};
	BtrcGpuError error = {0};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(!harnessDriver->blas_gemm(batch, &gemm, &error) && error.status == BTRC_GPU_UNSUPPORTED, "BFloat16 GEMM must be unsupported");
	gemm.type = BTRC_GPU_BLAS_FLOAT16;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(!harnessDriver->blas_gemm(batch, &gemm, &error) && error.status == BTRC_GPU_UNSUPPORTED, "Float16 GEMM must be unsupported");
	gemm.type = BTRC_GPU_BLAS_FLOAT;
	gemm.c.transpose = true;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(!harnessDriver->blas_gemm(batch, &gemm, &error) && error.status == BTRC_GPU_UNSUPPORTED, "a transposed result must be unsupported");
	harnessDriver->batch_discard(batch);
	harnessDriver->buffer_destroy(a.buffer);
	harnessDriver->buffer_destroy(b.buffer);
	harnessDriver->buffer_destroy(c.buffer);
}

int main(int argc, char** argv) {
	static const HarnessCase cases[] = {
		{"gemm_float", caseFloat},
		{"gemm_strides_and_scaling", caseStridesAndScaling},
		{"gemm_transposed", caseTransposed},
		{"gemm_batched", caseBatched},
		{"gemm_large", caseLarge},
		{"gemm_unsupported", caseUnsupported},
	};
	@autoreleasepool {
		return harnessMain(argc, argv, cases, sizeof cases / sizeof cases[0]);
	}
}
