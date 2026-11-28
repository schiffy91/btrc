/* Compute cases for the Metal driver backend: each one runs MSL the Python
 * emitter printed from a hand-built IRGpuModule, through the BtrcGpuDriver
 * table, on the machine's GPU, and compares the result with a CPU reference.
 * Build with -ffp-contract=off so the references round like the shaders. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#include <fcntl.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include <unistd.h>

#include "MetalHarness.h"
#include "MetalPayloads.h"

#define COMPUTE BTRC_GPU_STAGE_COMPUTE

static uint16_t floatToHalf(float value) {
	uint32_t bits;
	memcpy(&bits, &value, sizeof bits);
	uint32_t sign = (bits >> 16) & 0x8000u;
	int32_t exponent = (int32_t)((bits >> 23) & 0xFFu) - 127 + 15;
	uint32_t mantissa = bits & 0x7FFFFFu;
	if (exponent >= 31) { return (uint16_t)(sign | 0x7C00u); }
	if (exponent <= 0) {
		if (exponent < -10) { return (uint16_t)sign; }
		mantissa |= 0x800000u;
		uint32_t shift = (uint32_t)(14 - exponent);
		uint32_t half = mantissa >> shift;
		uint32_t rest = mantissa & ((1u << shift) - 1u);
		uint32_t tie = 1u << (shift - 1u);
		if (rest > tie || (rest == tie && (half & 1u) != 0u)) { half++; }
		return (uint16_t)(sign | half);
	}
	uint32_t half = ((uint32_t)exponent << 10) | (mantissa >> 13);
	uint32_t rest = mantissa & 0x1FFFu;
	if (rest > 0x1000u || (rest == 0x1000u && (half & 1u) != 0u)) { half++; }
	return (uint16_t)(sign | half);
}

static float halfToFloat(uint16_t half) {
	uint32_t sign = ((uint32_t)half & 0x8000u) << 16;
	uint32_t exponent = (half >> 10) & 0x1Fu;
	uint32_t mantissa = half & 0x3FFu;
	uint32_t bits;
	if (exponent == 0u) {
		float magnitude = (float)mantissa * 0x1p-24f;
		memcpy(&bits, &magnitude, sizeof bits);
		bits |= sign;
	} else {
		bits = sign | ((exponent + 112u) << 23) | (mantissa << 13);
	}
	float value;
	memcpy(&value, &bits, sizeof value);
	return value;
}

/* BFloat16 is the high half of a binary32, rounded to nearest, ties to even. */
static uint16_t floatToBrain(float value) {
	uint32_t bits;
	memcpy(&bits, &value, sizeof bits);
	return (uint16_t)((bits + 0x7FFFu + ((bits >> 16) & 1u)) >> 16);
}

static float brainToFloat(uint16_t brain) {
	uint32_t bits = (uint32_t)brain << 16;
	float value;
	memcpy(&value, &bits, sizeof value);
	return value;
}

static float* floats(BtrcGpuBuffer* buffer) { return harnessDriver->buffer_contents(buffer); }
static uint32_t* words(BtrcGpuBuffer* buffer) { return harnessDriver->buffer_contents(buffer); }

static void saxpyUniforms(unsigned char* uniforms, float factor, float offsetZ) {
	memset(uniforms, 0, saxpy__gpu__uniformSize);
	memcpy(uniforms + saxpy__gpu__offset_scale + saxpy_Scale__offset_factor, &factor, sizeof factor);
	memcpy(uniforms + saxpy__gpu__offset_scale + saxpy_Scale__offset_offset + 2 * sizeof(float), &offsetZ, sizeof offsetZ);
}

static float saxpyExpected(float factor, float x, float y, float offsetZ) {
	float scaled = factor * x;
	float summed = scaled + y;
	return summed + offsetZ;
}

static void runSaxpy(BtrcGpuBuffer* x, BtrcGpuBuffer* y, uint32_t count, uint64_t bytes, float factor, float offsetZ) {
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&saxpy__gpu);
	unsigned char uniforms[saxpy__gpu__uniformSize];
	saxpyUniforms(uniforms, factor, offsetZ);
	BtrcGpuBoundResource resources[] = {
		{.slot = 1u, .stage = COMPUTE, .buffer = x},
		{.slot = 2u, .stage = COMPUTE, .buffer = y, .size = bytes},
	};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &saxpy__gpu, uniforms, resources, 2u, count, 1u, 1u);
	harnessFinish(batch);
	harnessDriver->pipeline_destroy(pipeline);
}

/* Zero-copy shared buffers, a uniform struct, and a count that is not a
 * multiple of the workgroup size. */
static void caseSaxpy(void) {
	enum { COUNT = 1000, CAPACITY = 1024 };
	BtrcGpuBuffer* x = harnessShared(CAPACITY * sizeof(float));
	BtrcGpuBuffer* y = harnessShared(CAPACITY * sizeof(float));
	HARNESS_CHECK(floats(x) != NULL && floats(y) != NULL, "a SHARED buffer has host contents");
	float expected[CAPACITY];
	uint32_t seed = 7u;
	for (int index = 0; index < CAPACITY; index++) {
		floats(x)[index] = (float)harnessRandom(&seed) / 65536.0f;
		floats(y)[index] = (float)harnessRandom(&seed) / 4096.0f - 1000.0f;
		expected[index] = index < COUNT ? saxpyExpected(1.7f, floats(x)[index], floats(y)[index], 0.375f) : floats(y)[index];
	}
	runSaxpy(x, y, COUNT, CAPACITY * sizeof(float), 1.7f, 0.375f);
	for (int index = 0; index < CAPACITY; index++) {
		HARNESS_CHECK(floats(y)[index] == expected[index], "y[%d] = %a, expected %a", index, floats(y)[index], expected[index]);
	}
	harnessDriver->buffer_destroy(x);
	harnessDriver->buffer_destroy(y);
}

/* DEVICE storage has no host pointer; data goes in through an UPLOAD buffer
 * and comes back through a READBACK buffer, in one batch. */
static void caseStorage(void) {
	enum { COUNT = 256 };
	uint64_t bytes = COUNT * sizeof(float);
	uint32_t copies = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION;
	BtrcGpuBuffer* upload = harnessBuffer(2u * bytes, BTRC_GPU_STORAGE_UPLOAD, BTRC_GPU_BUFFER_COPY_SOURCE);
	BtrcGpuBuffer* x = harnessBuffer(bytes, BTRC_GPU_STORAGE_DEVICE, copies);
	BtrcGpuBuffer* y = harnessBuffer(bytes, BTRC_GPU_STORAGE_DEVICE, copies);
	BtrcGpuBuffer* readback = harnessBuffer(bytes, BTRC_GPU_STORAGE_READBACK, BTRC_GPU_BUFFER_COPY_DESTINATION);
	HARNESS_CHECK(harnessDriver->buffer_contents(x) == NULL, "a DEVICE buffer has no host pointer");
	HARNESS_CHECK(floats(upload) != NULL && floats(readback) != NULL, "staging buffers have host pointers");
	float expected[COUNT];
	for (int index = 0; index < COUNT; index++) {
		floats(upload)[index] = (float)index * 0.25f;
		floats(upload)[COUNT + index] = (float)(COUNT - index);
		expected[index] = saxpyExpected(3.0f, floats(upload)[index], floats(upload)[COUNT + index], -2.0f);
	}
	harnessDriver->buffer_did_modify(upload, 0u, 2u * bytes);
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&saxpy__gpu);
	unsigned char uniforms[saxpy__gpu__uniformSize];
	saxpyUniforms(uniforms, 3.0f, -2.0f);
	BtrcGpuBoundResource resources[] = {
		{.slot = 1u, .stage = COMPUTE, .buffer = x},
		{.slot = 2u, .stage = COMPUTE, .buffer = y, .size = bytes},
	};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_copy_buffer(batch, upload, 0u, x, 0u, bytes, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(harnessDriver->batch_copy_buffer(batch, upload, bytes, y, 0u, bytes, &harnessError), "%s", harnessError.message);
	harnessDispatch(batch, pipeline, &saxpy__gpu, uniforms, resources, 2u, COUNT, 1u, 1u);
	HARNESS_CHECK(harnessDriver->batch_copy_buffer(batch, y, 0u, readback, 0u, bytes, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	for (int index = 0; index < COUNT; index++) {
		HARNESS_CHECK(floats(readback)[index] == expected[index], "readback[%d] = %a, expected %a", index,
			floats(readback)[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(upload);
	harnessDriver->buffer_destroy(x);
	harnessDriver->buffer_destroy(y);
	harnessDriver->buffer_destroy(readback);
}

static atomic_int released;
static void* releasedBytes;
static uint64_t releasedSize;

static void recordRelease(void* bytes, uint64_t size, void* context) {
	releasedBytes = bytes;
	releasedSize = size;
	atomic_store((atomic_int*)context, 1);
}

/* buffer_wrap_host shares the caller's pages: the kernel's writes are
 * visible through the original pointer with no copy, and the release
 * callback runs once the device has let go of the bytes. */
static void caseWrapHost(void) {
	enum { COUNT = 3000 };
	size_t page = (size_t)getpagesize();
	uint64_t bytes = COUNT * sizeof(float);
	size_t mapped = ((size_t)bytes + page - 1u) / page * page;
	float* host = mmap(NULL, mapped, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
	HARNESS_CHECK(host != MAP_FAILED, "mmap failed");
	BtrcGpuBufferDescriptor descriptor = {.size = bytes, .usage = BTRC_GPU_BUFFER_STORAGE, .storage = BTRC_GPU_STORAGE_SHARED};
	BtrcGpuBuffer* y = harnessDriver->buffer_wrap_host(harnessDevice, &descriptor, host, recordRelease, &released, &harnessError);
	HARNESS_CHECK(y != NULL, "%s", harnessError.message);
	HARNESS_CHECK(harnessDriver->buffer_contents(y) == (void*)host, "the wrapped buffer's contents are the host pages");
	BtrcGpuBuffer* x = harnessShared(bytes);
	float* expected = malloc((size_t)bytes);
	for (int index = 0; index < COUNT; index++) {
		floats(x)[index] = (float)index;
		host[index] = 0.5f;
		expected[index] = saxpyExpected(2.0f, (float)index, 0.5f, 1.0f);
	}
	runSaxpy(x, y, COUNT, bytes, 2.0f, 1.0f);
	for (int index = 0; index < COUNT; index++) {
		HARNESS_CHECK(host[index] == expected[index], "host[%d] = %a, expected %a", index, host[index], expected[index]);
	}
	HARNESS_CHECK(atomic_load(&released) == 0, "the release callback ran while the buffer was alive");
	harnessDriver->buffer_destroy(y);
	uint64_t deadline = harnessNow() + 10u * HARNESS_SECOND;
	while (atomic_load(&released) == 0 && harnessNow() < deadline) { usleep(1000); }
	HARNESS_CHECK(atomic_load(&released) == 1, "the release callback did not run");
	HARNESS_CHECK(releasedBytes == (void*)host && releasedSize == bytes, "the release callback got other bytes");
	munmap(host, mapped);

	/* An address inside a page cannot be wrapped. */
	float* misaligned = mmap(NULL, 2u * page, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
	BtrcGpuError error = {0};
	BtrcGpuBuffer* refused = harnessDriver->buffer_wrap_host(harnessDevice, &descriptor, misaligned + 1, NULL, NULL, &error);
	HARNESS_CHECK(refused == NULL && error.status == BTRC_GPU_UNSUPPORTED, "a misaligned wrap must fail as unsupported");
	munmap(misaligned, 2u * page);
	free(expected);
	harnessDriver->buffer_destroy(x);
}

/* The zero-copy path of btrc_gpu_buffer_map_file: a read-only file mapping
 * is wrapped and a kernel reads the file's bytes. */
static void caseMappedFile(void) {
	enum { COUNT = 5000 };
	uint64_t bytes = COUNT * sizeof(float);
	char path[] = "/tmp/btrc-metal-mapped-XXXXXX";
	int file = mkstemp(path);
	HARNESS_CHECK(file >= 0, "mkstemp failed");
	float* written = malloc((size_t)bytes);
	for (int index = 0; index < COUNT; index++) { written[index] = (float)index * 0.5f; }
	HARNESS_CHECK(write(file, written, (size_t)bytes) == (ssize_t)bytes, "short write");
	const float* host = mmap(NULL, (size_t)bytes, PROT_READ, MAP_PRIVATE, file, 0);
	HARNESS_CHECK(host != MAP_FAILED, "mmap failed");
	BtrcGpuBufferDescriptor descriptor = {.size = bytes, .usage = BTRC_GPU_BUFFER_STORAGE, .storage = BTRC_GPU_STORAGE_SHARED};
	BtrcGpuBuffer* x = harnessDriver->buffer_wrap_host(harnessDevice, &descriptor, (void*)(uintptr_t)host, NULL, NULL, &harnessError);
	HARNESS_CHECK(x != NULL, "%s", harnessError.message);
	BtrcGpuBuffer* y = harnessShared(bytes);
	memset(floats(y), 0, (size_t)bytes);
	runSaxpy(x, y, COUNT, bytes, 4.0f, 0.0f);
	for (int index = 0; index < COUNT; index++) {
		float expected = saxpyExpected(4.0f, written[index], 0.0f, 0.0f);
		HARNESS_CHECK(floats(y)[index] == expected, "y[%d] = %a, expected %a", index, floats(y)[index], expected);
	}
	harnessDriver->buffer_destroy(x);
	harnessDriver->buffer_destroy(y);
	munmap((void*)(uintptr_t)host, (size_t)bytes);
	close(file);
	unlink(path);
	free(written);
}

/* A 2D texture kernel: load, sample at a level, size and store, with
 * extents that are not multiples of the workgroup. */
static void caseTextures(void) {
	enum { WIDTH = 37, HEIGHT = 21, TEXELS = WIDTH * HEIGHT };
	uint64_t bytes = TEXELS * 4u;
	BtrcGpuTexture* source = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_DESTINATION);
	BtrcGpuTexture* overlay = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_DESTINATION);
	BtrcGpuTexture* target = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_STORAGE | BTRC_GPU_TEXTURE_COPY_SOURCE);
	BtrcGpuBuffer* upload = harnessBuffer(2u * bytes, BTRC_GPU_STORAGE_UPLOAD, BTRC_GPU_BUFFER_COPY_SOURCE);
	BtrcGpuBuffer* readback = harnessBuffer(bytes, BTRC_GPU_STORAGE_READBACK, BTRC_GPU_BUFFER_COPY_DESTINATION);
	unsigned char* texels = harnessDriver->buffer_contents(upload);
	uint32_t seed = 99u;
	for (uint32_t index = 0; index < 2u * bytes; index++) { texels[index] = (unsigned char)harnessRandom(&seed); }
	BtrcGpuTextureRegion whole = {.mipLevel = 0u, .width = WIDTH, .height = HEIGHT, .depth = 1u};
	BtrcGpuTextureRegion sourceRegion = whole;
	sourceRegion.texture = source;
	BtrcGpuTextureRegion overlayRegion = whole;
	overlayRegion.texture = overlay;
	BtrcGpuTextureRegion targetRegion = whole;
	targetRegion.texture = target;
	BtrcGpuTexelLayout first = {.offset = 0u, .bytesPerRow = WIDTH * 4u, .rowsPerImage = HEIGHT};
	BtrcGpuTexelLayout second = {.offset = bytes, .bytesPerRow = WIDTH * 4u, .rowsPerImage = HEIGHT};
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&invert__gpu);
	unsigned char uniforms[invert__gpu__uniformSize] = {0};
	float gain = 0.5f;
	memcpy(uniforms + invert__gpu__offset_gain, &gain, sizeof gain);
	/* The overlay binds no sampler, which selects the driver's default. */
	BtrcGpuBoundResource resources[] = {
		{.slot = 1u, .stage = COMPUTE, .texture = source},
		{.slot = 2u, .stage = COMPUTE, .texture = target},
		{.slot = 3u, .stage = COMPUTE, .texture = overlay},
	};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_copy_buffer_to_texture(batch, upload, &first, &sourceRegion, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(harnessDriver->batch_copy_buffer_to_texture(batch, upload, &second, &overlayRegion, &harnessError), "%s", harnessError.message);
	harnessDispatch(batch, pipeline, &invert__gpu, uniforms, resources, 3u, WIDTH, HEIGHT, 1u);
	HARNESS_CHECK(harnessDriver->batch_copy_texture_to_buffer(batch, &targetRegion, readback, &first, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	const unsigned char* result = harnessDriver->buffer_contents(readback);
	for (uint32_t texel = 0; texel < TEXELS; texel++) {
		for (uint32_t channel = 0; channel < 4u; channel++) {
			double expected = channel == 3u
				? (double)texels[bytes + texel * 4u + 3u]
				: (255.0 - (double)texels[texel * 4u + channel]) * 0.5;
			double actual = (double)result[texel * 4u + channel];
			HARNESS_CHECK(fabs(actual - expected) <= 1.0, "texel %u channel %u = %.0f, expected %.1f", texel, channel, actual, expected);
		}
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(source);
	harnessDriver->texture_destroy(overlay);
	harnessDriver->texture_destroy(target);
	harnessDriver->buffer_destroy(upload);
	harnessDriver->buffer_destroy(readback);
}

static void reverseExpected(const float* values, float* expected, uint32_t length, uint32_t groups) {
	for (uint32_t element = 0; element < groups * 64u; element++) {
		uint32_t mirrored = element / 64u * 64u + (63u - element % 64u);
		if (element < length) { expected[element] = mirrored < length ? values[mirrored] : 0.0f; }
	}
}

/* SharedMemory and the workgroup barrier, dispatched by workgroups, over a
 * buffer whose length is not a multiple of the workgroup. */
static void caseShared(void) {
	enum { LENGTH = 300, GROUPS = 5 };
	BtrcGpuBuffer* values = harnessShared(LENGTH * sizeof(float));
	float expected[LENGTH];
	for (int index = 0; index < LENGTH; index++) { floats(values)[index] = (float)index + 0.25f; }
	reverseExpected(floats(values), expected, LENGTH, GROUPS);
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&reverseTiles__gpu);
	unsigned char uniforms[reverseTiles__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = values, .size = LENGTH * sizeof(float)}};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &reverseTiles__gpu, uniforms, resources, 1u, GROUPS, 1u, 1u);
	harnessFinish(batch);
	for (int index = 0; index < LENGTH; index++) {
		HARNESS_CHECK(floats(values)[index] == expected[index], "values[%d] = %g, expected %g", index, floats(values)[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(values);
}

/* dispatch_indirect reads its workgroup counts from a buffer. */
static void caseIndirect(void) {
	enum { LENGTH = 192, GROUPS = 3 };
	BtrcGpuBuffer* values = harnessShared(LENGTH * sizeof(float));
	BtrcGpuBuffer* counts = harnessBuffer(8u * sizeof(uint32_t), BTRC_GPU_STORAGE_SHARED, BTRC_GPU_BUFFER_INDIRECT);
	float expected[LENGTH];
	for (int index = 0; index < LENGTH; index++) { floats(values)[index] = (float)(index * 3); }
	reverseExpected(floats(values), expected, LENGTH, GROUPS);
	uint32_t record[8] = {99u, 99u, GROUPS, 1u, 1u, 99u, 99u, 99u};
	memcpy(words(counts), record, sizeof record);
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&reverseTiles__gpu);
	unsigned char uniforms[reverseTiles__gpu__uniformSize] = {0};
	uint32_t length = LENGTH;
	memcpy(uniforms + reverseTiles__gpu__offset_btrc_length_values, &length, sizeof length);
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = values}};
	BtrcGpuArguments arguments = {.shaders = {&reverseTiles__gpu, NULL}, .uniforms = {uniforms, NULL}, .resources = resources, .resourceCount = 1u};
	BtrcGpuBatch* batch = harnessBatch();
	bool dispatched = harnessDriver->batch_dispatch_indirect(batch, pipeline, &arguments, counts, 2u * sizeof(uint32_t), &harnessError);
	HARNESS_CHECK(dispatched, "%s", harnessError.message);
	harnessFinish(batch);
	for (int index = 0; index < LENGTH; index++) {
		HARNESS_CHECK(floats(values)[index] == expected[index], "values[%d] = %g, expected %g", index, floats(values)[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(values);
	harnessDriver->buffer_destroy(counts);
}

/* Atomic<uint> elements updated from every thread of the dispatch. */
static void caseHistogram(void) {
	enum { SAMPLES = 50000, BINS = 37 };
	BtrcGpuBuffer* samples = harnessShared(SAMPLES * sizeof(uint32_t));
	BtrcGpuBuffer* bins = harnessShared(BINS * sizeof(uint32_t));
	uint32_t expected[BINS] = {0};
	uint32_t seed = 3u;
	for (int index = 0; index < SAMPLES; index++) {
		words(samples)[index] = harnessRandom(&seed);
		expected[words(samples)[index] % BINS]++;
	}
	memset(words(bins), 0, BINS * sizeof(uint32_t));
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&histogram__gpu);
	unsigned char uniforms[histogram__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[] = {
		{.slot = 1u, .stage = COMPUTE, .buffer = samples},
		{.slot = 2u, .stage = COMPUTE, .buffer = bins, .size = BINS * sizeof(uint32_t)},
	};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &histogram__gpu, uniforms, resources, 2u, SAMPLES, 1u, 1u);
	harnessFinish(batch);
	for (int index = 0; index < BINS; index++) {
		HARNESS_CHECK(words(bins)[index] == expected[index], "bins[%d] = %u, expected %u", index, words(bins)[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(samples);
	harnessDriver->buffer_destroy(bins);
}

/* Float16 and BFloat16 storage: stores round to nearest even, loads widen. */
static void caseHalves(void) {
	enum { COUNT = 512 };
	BtrcGpuBuffer* source = harnessShared(COUNT * sizeof(float));
	BtrcGpuBuffer* halves = harnessShared(COUNT * sizeof(uint16_t));
	BtrcGpuBuffer* brains = harnessShared(COUNT * sizeof(uint16_t));
	BtrcGpuBuffer* wide = harnessShared(COUNT * sizeof(float));
	uint32_t seed = 11u;
	float special[] = {
		0.0f, -0.0f, 1.0f, -2.5f, 65504.0f, 0x1p-14f, 0x1p-20f,
		1.0f + 0x1p-11f, 1.0f + 0x1.8p-10f, /* ties of binary16 */
		1.0f + 0x1p-8f, 1.0f + 0x1.8p-7f,   /* ties of bfloat16 */
		100.0f, 0.1f, 3.14159274f,
	};
	for (int index = 0; index < COUNT; index++) {
		float value = ((float)harnessRandom(&seed) - 8388608.0f) / 65536.0f;
		floats(source)[index] = index < (int)(sizeof special / sizeof special[0]) ? special[index] : value;
	}
	BtrcGpuPipeline* pack = harnessComputePipeline(&packHalves__gpu);
	BtrcGpuPipeline* unpack = harnessComputePipeline(&unpackHalves__gpu);
	unsigned char packUniforms[packHalves__gpu__uniformSize] = {0};
	unsigned char unpackUniforms[unpackHalves__gpu__uniformSize] = {0};
	BtrcGpuBoundResource packed[] = {
		{.slot = 1u, .stage = COMPUTE, .buffer = source},
		{.slot = 2u, .stage = COMPUTE, .buffer = halves},
		{.slot = 3u, .stage = COMPUTE, .buffer = brains},
	};
	BtrcGpuBoundResource unpacked[] = {
		{.slot = 1u, .stage = COMPUTE, .buffer = halves},
		{.slot = 2u, .stage = COMPUTE, .buffer = brains},
		{.slot = 3u, .stage = COMPUTE, .buffer = wide},
	};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pack, &packHalves__gpu, packUniforms, packed, 3u, COUNT, 1u, 1u);
	harnessDispatch(batch, unpack, &unpackHalves__gpu, unpackUniforms, unpacked, 3u, COUNT, 1u, 1u);
	harnessFinish(batch);
	const uint16_t* halfBits = harnessDriver->buffer_contents(halves);
	const uint16_t* brainBits = harnessDriver->buffer_contents(brains);
	for (int index = 0; index < COUNT; index++) {
		float value = floats(source)[index];
		uint16_t half = floatToHalf(value);
		uint16_t brain = floatToBrain(value);
		HARNESS_CHECK(halfBits[index] == half, "half(%a) = 0x%04x, expected 0x%04x", value, halfBits[index], half);
		HARNESS_CHECK(brainBits[index] == brain, "bfloat(%a) = 0x%04x, expected 0x%04x", value, brainBits[index], brain);
		float sum = halfToFloat(half) + brainToFloat(brain);
		HARNESS_CHECK(floats(wide)[index] == sum, "wide[%d] = %a, expected %a", index, floats(wide)[index], sum);
	}
	harnessDriver->pipeline_destroy(pack);
	harnessDriver->pipeline_destroy(unpack);
	harnessDriver->buffer_destroy(source);
	harnessDriver->buffer_destroy(halves);
	harnessDriver->buffer_destroy(brains);
	harnessDriver->buffer_destroy(wide);
}

static uint32_t collatzExpected(uint32_t start, uint32_t element) {
	uint32_t number = start;
	uint32_t steps = 0u;
	while (number > 1u) {
		steps++;
		if (steps >= 1000u) { break; }
		number = (number & 1u) == 0u ? number >> 1 : number * 3u + 1u;
	}
	switch (element % 4u) {
	case 0u: break;
	case 1u:
	case 2u: steps += 100u; break;
	default: steps = steps > 50u ? 7u : steps + 1000u; break;
	}
	return steps;
}

/* Structured if, loop with break and continue, and switch. */
static void caseControl(void) {
	enum { COUNT = 4000 };
	BtrcGpuBuffer* values = harnessShared(COUNT * sizeof(uint32_t));
	uint32_t expected[COUNT];
	for (uint32_t index = 0; index < COUNT; index++) {
		words(values)[index] = index * 7u + 1u;
		expected[index] = collatzExpected(index * 7u + 1u, index);
	}
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&collatz__gpu);
	unsigned char uniforms[collatz__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = values}};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &collatz__gpu, uniforms, resources, 1u, COUNT, 1u, 1u);
	harnessFinish(batch);
	for (int index = 0; index < COUNT; index++) {
		HARNESS_CHECK(words(values)[index] == expected[index], "values[%d] = %u, expected %u", index, words(values)[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(values);
}

/* Helper functions, and signed arithmetic that wraps. */
static void caseHelpers(void) {
	enum { COUNT = 2048 };
	BtrcGpuBuffer* values = harnessShared(COUNT * sizeof(float));
	float expected[COUNT];
	for (uint32_t index = 0; index < COUNT; index++) {
		float value = (float)index * 0.125f - 100.0f;
		uint32_t mixed = index * 1664525u + 1013904223u;
		float squared = value * value;
		floats(values)[index] = value;
		expected[index] = squared + (float)(mixed & 255u);
	}
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&applyPoly__gpu);
	unsigned char uniforms[applyPoly__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = values}};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &applyPoly__gpu, uniforms, resources, 1u, COUNT, 1u, 1u);
	harnessFinish(batch);
	for (int index = 0; index < COUNT; index++) {
		HARNESS_CHECK(floats(values)[index] == expected[index], "values[%d] = %a, expected %a", index, floats(values)[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(values);
}

/* `a * b + c` is two rounded operations and only `fma` fuses: the library
 * is compiled with fast math off. */
static void caseContraction(void) {
	enum { COUNT = 64 };
	BtrcGpuBuffer* buffers[5];
	for (int index = 0; index < 5; index++) { buffers[index] = harnessShared(COUNT * sizeof(float)); }
	for (int index = 0; index < COUNT; index++) {
		float step = (float)(index + 1) * 0x1p-12f;
		float a = 1.0f + step;
		float b = 1.0f + step;
		float product = a * b;
		floats(buffers[0])[index] = a;
		floats(buffers[1])[index] = b;
		floats(buffers[2])[index] = -product;
	}
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&mulAdd__gpu);
	unsigned char uniforms[mulAdd__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[5];
	for (uint32_t index = 0; index < 5u; index++) {
		resources[index] = (BtrcGpuBoundResource){.slot = index + 1u, .stage = COMPUTE, .buffer = buffers[index]};
	}
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &mulAdd__gpu, uniforms, resources, 5u, COUNT, 1u, 1u);
	harnessFinish(batch);
	int differing = 0;
	for (int index = 0; index < COUNT; index++) {
		float a = floats(buffers[0])[index];
		float b = floats(buffers[1])[index];
		float c = floats(buffers[2])[index];
		float fused = fmaf(a, b, c);
		HARNESS_CHECK(floats(buffers[3])[index] == 0.0f, "separate[%d] = %a: the multiply and add were contracted", index, floats(buffers[3])[index]);
		HARNESS_CHECK(floats(buffers[4])[index] == fused, "fused[%d] = %a, expected %a", index, floats(buffers[4])[index], fused);
		if (fused != 0.0f) { differing++; }
	}
	HARNESS_CHECK(differing > 0, "the inputs never tell a fused result from a separate one");
	harnessDriver->pipeline_destroy(pipeline);
	for (int index = 0; index < 5; index++) { harnessDriver->buffer_destroy(buffers[index]); }
}

/* A uniform block larger than the 4 KiB Metal copies inline. */
static void caseLookup(void) {
	enum { COUNT = 5000, TABLE = 2048 };
	BtrcGpuBuffer* values = harnessShared(COUNT * sizeof(float));
	unsigned char* uniforms = calloc(1, tableLookup__gpu__uniformSize);
	float* table = malloc(TABLE * sizeof(float));
	for (int index = 0; index < TABLE; index++) { table[index] = (float)(index * index) * 0.5f; }
	memcpy(uniforms + tableLookup__gpu__offset_table, table, TABLE * sizeof(float));
	memset(floats(values), 0, COUNT * sizeof(float));
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&tableLookup__gpu);
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = values}};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &tableLookup__gpu, uniforms, resources, 1u, COUNT, 1u, 1u);
	harnessFinish(batch);
	for (int index = 0; index < COUNT; index++) {
		HARNESS_CHECK(floats(values)[index] == table[index % TABLE], "values[%d] = %g, expected %g", index, floats(values)[index], table[index % TABLE]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(values);
	free(table);
	free(uniforms);
}

static float floatAt(const unsigned char* record, size_t offset) {
	float value;
	memcpy(&value, record + offset, sizeof value);
	return value;
}

static int32_t intAt(const unsigned char* record, size_t offset) {
	int32_t value;
	memcpy(&value, record + offset, sizeof value);
	return value;
}

#define LAYOUT_FLOATS(field, count, stride, first) \
	for (size_t item = 0; item < (size_t)(count); item++) { \
		float found = floatAt(record, (size_t)layout_Record__offset_##field + item * (size_t)(stride)); \
		HARNESS_CHECK(found == base + (float)(first) + (float)item, "element %d: " #field "[%zu] = %g", element, item, found); \
	}

/* Struct layout: MSL's native layout of every field is the offset the IR
 * states, which is the C11 layout of the struct's twin. */
static void caseLayout(void) {
	enum { COUNT = 2 };
	uint64_t bytes = (uint64_t)COUNT * layout_Record__size;
	BtrcGpuBuffer* records = harnessShared(bytes);
	memset(harnessDriver->buffer_contents(records), 0xEE, (size_t)bytes);
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&markRecords__gpu);
	unsigned char uniforms[markRecords__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = records}};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &markRecords__gpu, uniforms, resources, 1u, COUNT, 1u, 1u);
	harnessFinish(batch);
	for (int element = 0; element < COUNT; element++) {
		const unsigned char* record = (const unsigned char*)harnessDriver->buffer_contents(records) + (size_t)element * layout_Record__size;
		float base = (float)(element * 100);
		uint16_t narrow;
		uint16_t brain;
		int64_t big;
		memcpy(&narrow, record + layout_Record__offset_narrow, sizeof narrow);
		memcpy(&brain, record + layout_Record__offset_brain, sizeof brain);
		memcpy(&big, record + layout_Record__offset_big, sizeof big);
		HARNESS_CHECK(record[layout_Record__offset_flag] == 1u, "element %d: flag", element);
		HARNESS_CHECK(record[layout_Record__offset_byte] == (unsigned char)(base + 2.0f), "element %d: byte", element);
		HARNESS_CHECK(narrow == floatToHalf(base + 3.0f), "element %d: narrow", element);
		HARNESS_CHECK(intAt(record, layout_Record__offset_count) == (int32_t)(base + 4.0f), "element %d: count", element);
		LAYOUT_FLOATS(direction, 3, sizeof(float), 5)
		LAYOUT_FLOATS(weight, 1, sizeof(float), 8)
		LAYOUT_FLOATS(point, 2, sizeof(float), 9)
		HARNESS_CHECK(big == (int64_t)(base + 11.0f), "element %d: big", element);
		/* Each matrix column was filled with one marker; columns are 16 bytes apart. */
		LAYOUT_FLOATS(basis, 3, 16, 12)
		LAYOUT_FLOATS(samples, 3, sizeof(float), 15)
		size_t inner = layout_Record__offset_inner;
		HARNESS_CHECK(floatAt(record, inner + layout_Inner__offset_anchor + 2u * sizeof(float)) == base + 18.0f, "element %d: inner.anchor", element);
		HARNESS_CHECK(record[inner + layout_Inner__offset_tag] == (unsigned char)(base + 19.0f), "element %d: inner.tag", element);
		HARNESS_CHECK(intAt(record, layout_Record__offset_mask + 3u * sizeof(uint32_t)) == (int32_t)(base + 20.0f), "element %d: mask", element);
		HARNESS_CHECK(brain == floatToBrain(base + 21.0f), "element %d: brain", element);
		LAYOUT_FLOATS(camera, 4, 16, 22)
		HARNESS_CHECK(floatAt(record, layout_Record__offset_camera + 3u * 16u + 3u * sizeof(float)) == base + 25.0f, "element %d: camera[3].w", element);
		HARNESS_CHECK(intAt(record, layout_Record__offset_cell + sizeof(int32_t)) == (int32_t)(base + 26.0f), "element %d: cell", element);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(records);
}

/* Fences signal, report a timeout as PENDING without touching the error,
 * and can be waited on again; device_wait_idle times out distinctly. The
 * buffers and the pipeline are destroyed while the batch still runs. */
static void caseFences(void) {
	enum { COUNT = 1 << 24 };
	BtrcGpuBuffer* values = harnessShared((uint64_t)COUNT * sizeof(uint32_t));
	for (uint32_t index = 0; index < COUNT; index++) { words(values)[index] = 0x00FFFFFFu - index; }
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&collatz__gpu);
	unsigned char uniforms[collatz__gpu__uniformSize] = {0};
	BtrcGpuBoundResource resources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = values}};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &collatz__gpu, uniforms, resources, 1u, COUNT, 1u, 1u);
	BtrcGpuFence* fence = harnessDriver->batch_submit(batch, &harnessError);
	HARNESS_CHECK(fence != NULL, "%s", harnessError.message);
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(values);

	BtrcGpuError untouched = {.status = BTRC_GPU_INTERNAL, .message = "untouched"};
	uint64_t started = harnessNow();
	BtrcGpuFenceState state = harnessDriver->fence_wait(fence, 2000000u, &untouched);
	uint64_t waited = harnessNow() - started;
	HARNESS_CHECK(state == BTRC_GPU_FENCE_PENDING, "a 2 ms wait on a long batch reported state %d", (int)state);
	HARNESS_CHECK(waited >= 2000000u, "the wait returned after %llu ns, before its 2 ms limit", (unsigned long long)waited);
	HARNESS_CHECK(waited < 2u * HARNESS_SECOND, "a 2 ms wait took %llu ns", (unsigned long long)waited);
	HARNESS_CHECK(untouched.status == BTRC_GPU_INTERNAL && strcmp(untouched.message, "untouched") == 0, "a timed-out wait wrote the error");
	HARNESS_CHECK(harnessDriver->fence_wait(fence, 0u, &untouched) == BTRC_GPU_FENCE_PENDING, "a zero timeout polls");
	HARNESS_CHECK(harnessDriver->fence_state(fence) == BTRC_GPU_FENCE_PENDING, "fence_state of a running batch");

	BtrcGpuError idle = {0};
	started = harnessNow();
	bool finished = harnessDriver->device_wait_idle(harnessDevice, 2000000u, &idle);
	waited = harnessNow() - started;
	HARNESS_CHECK(!finished && idle.status == BTRC_GPU_TIMEOUT, "device_wait_idle must time out with BTRC_GPU_TIMEOUT");
	HARNESS_CHECK(waited >= 2000000u, "device_wait_idle returned after %llu ns", (unsigned long long)waited);

	state = harnessDriver->fence_wait(fence, UINT64_MAX, &harnessError);
	HARNESS_CHECK(state == BTRC_GPU_FENCE_SIGNALED, "the batch ended in state %d: %s", (int)state, harnessError.message);
	HARNESS_CHECK(harnessDriver->fence_state(fence) == BTRC_GPU_FENCE_SIGNALED, "fence_state after completion");
	HARNESS_CHECK(harnessDriver->fence_wait(fence, 0u, NULL) == BTRC_GPU_FENCE_SIGNALED, "a signalled fence stays signalled");
	HARNESS_CHECK(harnessDriver->device_wait_idle(harnessDevice, HARNESS_WAIT, &harnessError), "%s", harnessError.message);
	harnessDriver->fence_destroy(fence);

	/* A fence may be destroyed before its batch completes. */
	BtrcGpuBuffer* small = harnessShared(64u * sizeof(uint32_t));
	memset(words(small), 0, 64u * sizeof(uint32_t));
	pipeline = harnessComputePipeline(&collatz__gpu);
	BtrcGpuBoundResource smallResources[] = {{.slot = 1u, .stage = COMPUTE, .buffer = small}};
	batch = harnessBatch();
	harnessDispatch(batch, pipeline, &collatz__gpu, uniforms, smallResources, 1u, 64u, 1u, 1u);
	fence = harnessDriver->batch_submit(batch, &harnessError);
	HARNESS_CHECK(fence != NULL, "%s", harnessError.message);
	harnessDriver->fence_destroy(fence);
	HARNESS_CHECK(harnessDriver->device_wait_idle(harnessDevice, HARNESS_WAIT, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(words(small)[1] == 100u, "the batch whose fence was destroyed did not run");
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(small);

	/* A batch that is never submitted is discarded. */
	batch = harnessBatch();
	harnessDriver->batch_discard(batch);
}

/* The device reports the adapter's own limits, not an API's defaults. */
static void caseLimits(void) {
	id<MTLDevice> device = MTLCreateSystemDefaultDevice();
	BtrcGpuDeviceInfo info;
	harnessDriver->device_info(harnessDevice, &info);
	HARNESS_CHECK(info.backend == BTRC_GPU_BACKEND_METAL, "backend %u", info.backend);
	HARNESS_CHECK(strcmp(info.name, device.name.UTF8String) == 0, "name '%s'", info.name);
	HARNESS_CHECK(info.maxBufferSize == (uint64_t)device.maxBufferLength, "maxBufferSize %llu", (unsigned long long)info.maxBufferSize);
	HARNESS_CHECK(info.maxBufferBindingSize == (uint64_t)device.maxBufferLength, "maxBufferBindingSize");
	HARNESS_CHECK(info.totalMemory == (uint64_t)device.recommendedMaxWorkingSetSize, "totalMemory");
	HARNESS_CHECK(((info.features & BTRC_GPU_FEATURE_UNIFIED_MEMORY) != 0u) == device.hasUnifiedMemory, "unified memory bit");
	HARNESS_CHECK(info.maxWorkgroupTotal == (uint32_t)device.maxThreadsPerThreadgroup.width, "maxWorkgroupTotal %u", info.maxWorkgroupTotal);
	HARNESS_CHECK([device supportsTextureSampleCount:info.maxSampleCount], "maxSampleCount %u", info.maxSampleCount);
	uint32_t always = BTRC_GPU_FEATURE_FLOAT16 | BTRC_GPU_FEATURE_INT64 | BTRC_GPU_FEATURE_STORAGE_8BIT | BTRC_GPU_FEATURE_STORAGE_16BIT |
		BTRC_GPU_FEATURE_FORMATLESS_STORAGE | BTRC_GPU_FEATURE_RENDER | BTRC_GPU_FEATURE_HOST_NO_COPY | BTRC_GPU_FEATURE_INDIRECT;
	HARNESS_CHECK((info.features & always) == always, "features 0x%x", info.features);
	if (device.hasUnifiedMemory) {
		HARNESS_CHECK(info.maxTextureDimension2D >= 16384u, "Apple silicon allows 16384 texels, reported %u", info.maxTextureDimension2D);
	}
	BtrcGpuTexture* widest = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_R8_UNORM, info.maxTextureDimension2D, 1u, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_SAMPLED);
	harnessDriver->texture_destroy(widest);
	printf("device '%s' features 0x%x maxBuffer %llu maxTexture2D %u maxSamples %u workgroup %u groups/axis %u memory %llu\n", info.name,
		info.features, (unsigned long long)info.maxBufferSize, info.maxTextureDimension2D, info.maxSampleCount, info.maxWorkgroupTotal,
		info.maxWorkgroupsPerDimension, (unsigned long long)info.totalMemory);

	BtrcGpuError error = {0};
	BtrcGpuDeviceDescriptor demanding = {.backend = BTRC_GPU_BACKEND_METAL, .requiredFeatures = 1u << 31, .deviceIndex = -1};
	HARNESS_CHECK(harnessDriver->device_open(&demanding, &error) == NULL && error.status == BTRC_GPU_UNSUPPORTED, "an unknown required feature must fail");
	BtrcGpuDeviceDescriptor absent = {.backend = BTRC_GPU_BACKEND_METAL, .deviceIndex = 99};
	HARNESS_CHECK(harnessDriver->device_open(&absent, &error) == NULL && error.status == BTRC_GPU_UNAVAILABLE, "adapter 99 must be unavailable");
	BtrcGpuDeviceDescriptor first = {.backend = BTRC_GPU_BACKEND_METAL, .deviceIndex = 0};
	BtrcGpuDevice* indexed = harnessDriver->device_open(&first, &error);
	HARNESS_CHECK(indexed != NULL, "%s", error.message);
	harnessDriver->device_close(indexed);
}

/* Pipeline creation failures carry the shader's name and the compiler's words. */
static void caseRejected(void) {
	static const char broken[] = "#include <metal_stdlib>\nkernel void btrc_broken() { this is not MSL }\n";
	BtrcGpuShaderPayload payload = {BTRC_GPU_PAYLOAD_MSL_SOURCE, 0u, broken, sizeof broken, "btrc_broken"};
	BtrcGpuShaderDescriptor shader = saxpy__gpu;
	shader.name = "broken";
	shader.payloads = &payload;
	BtrcGpuError error = {0};
	HARNESS_CHECK(harnessDriver->compute_pipeline_create(harnessDevice, &shader, &error) == NULL, "broken MSL must be rejected");
	HARNESS_CHECK(error.status == BTRC_GPU_SHADER_REJECTED && strstr(error.message, "broken") != NULL, "status %d: %s", (int)error.status, error.message);

	BtrcGpuShaderPayload foreign = {BTRC_GPU_PAYLOAD_SPIRV, 0u, broken, sizeof broken, "main"};
	shader.payloads = &foreign;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(harnessDriver->compute_pipeline_create(harnessDevice, &shader, &error) == NULL, "a shader without a Metal payload must be rejected");
	HARNESS_CHECK(error.status == BTRC_GPU_SHADER_REJECTED, "status %d: %s", (int)error.status, error.message);

	static const unsigned char garbage[] = {'M', 'T', 'L', 'B', 0, 1, 2, 3, 4, 5, 6, 7};
	BtrcGpuShaderPayload library = {BTRC_GPU_PAYLOAD_METALLIB, 0u, garbage, sizeof garbage, "btrc_saxpy"};
	shader.payloads = &library;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(harnessDriver->compute_pipeline_create(harnessDevice, &shader, &error) == NULL, "a corrupt metallib must be rejected");
	HARNESS_CHECK(error.status == BTRC_GPU_SHADER_REJECTED, "status %d: %s", (int)error.status, error.message);

	shader = saxpy__gpu;
	BtrcGpuShaderPayload misnamed = saxpy__gpu.payloads[0];
	misnamed.entry = "btrc_missing";
	shader.payloads = &misnamed;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(harnessDriver->compute_pipeline_create(harnessDevice, &shader, &error) == NULL, "a missing entry must be rejected");
	HARNESS_CHECK(error.status == BTRC_GPU_SHADER_REJECTED && strstr(error.message, "btrc_missing") != NULL, "%s", error.message);

	shader = saxpy__gpu;
	shader.workgroupSize[0] = 1u << 20;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(harnessDriver->compute_pipeline_create(harnessDevice, &shader, &error) == NULL, "an oversized workgroup must be refused");
	HARNESS_CHECK(error.status == BTRC_GPU_UNSUPPORTED, "status %d: %s", (int)error.status, error.message);

	/* The coverage fixture needs MSL 3.1 for `bfloat`. */
	BtrcGpuPipeline* everything = harnessComputePipeline(&everything__gpu);
	harnessDriver->pipeline_destroy(everything);
}

int main(int argc, char** argv) {
	static const HarnessCase cases[] = {
		{"limits", caseLimits},
		{"saxpy", caseSaxpy},
		{"storage", caseStorage},
		{"wrap_host", caseWrapHost},
		{"mapped_file", caseMappedFile},
		{"textures", caseTextures},
		{"shared_memory", caseShared},
		{"indirect_dispatch", caseIndirect},
		{"atomic_histogram", caseHistogram},
		{"half_types", caseHalves},
		{"control_flow", caseControl},
		{"helpers", caseHelpers},
		{"contraction", caseContraction},
		{"large_uniforms", caseLookup},
		{"struct_layout", caseLayout},
		{"fences", caseFences},
		{"rejected_shaders", caseRejected},
	};
	@autoreleasepool {
		return harnessMain(argc, argv, cases, sizeof cases / sizeof cases[0]);
	}
}
