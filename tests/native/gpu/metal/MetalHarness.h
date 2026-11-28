/* Shared by the Metal driver case programs: they drive the backend through
 * its BtrcGpuDriver table with no front, so this header does the front's part
 * of a dispatch (the dispatch header, the buffer length words and the extent
 * to workgroup conversion) and nothing else. MetalPayloads.h, generated from
 * the hand-built IRGpuModule fixtures, supplies the shader descriptors.
 *
 * A case program takes one case name, or --list, and exits 0 on success, 1
 * with a message on stderr when a check fails and 77 without a Metal device.
 */
#ifndef BTRC_METAL_HARNESS_H
#define BTRC_METAL_HARNESS_H

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "btrc_gpu_driver.h"

#define HARNESS_CHECK(condition, ...) \
	do { \
		if (!(condition)) { \
			fprintf(stderr, "%s:%d: check failed: %s: ", __FILE__, __LINE__, #condition); \
			fprintf(stderr, __VA_ARGS__); \
			fputc('\n', stderr); \
			exit(1); \
		} \
	} while (0)

#define HARNESS_SECOND 1000000000ull
#define HARNESS_WAIT (30ull * HARNESS_SECOND)

typedef struct HarnessCase {
	const char* name;
	void (*run)(void);
} HarnessCase;

static const BtrcGpuDriver* harnessDriver;
static BtrcGpuDevice* harnessDevice;
static BtrcGpuError harnessError;

static inline uint64_t harnessNow(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (uint64_t)now.tv_sec * HARNESS_SECOND + (uint64_t)now.tv_nsec;
}

static inline BtrcGpuBuffer* harnessBuffer(uint64_t size, uint32_t storage, uint32_t usage) {
	BtrcGpuBufferDescriptor descriptor = {.size = size, .usage = usage, .storage = storage, .label = "harness"};
	BtrcGpuBuffer* buffer = harnessDriver->buffer_create(harnessDevice, &descriptor, &harnessError);
	HARNESS_CHECK(buffer != NULL, "%s", harnessError.message);
	return buffer;
}

static inline BtrcGpuBuffer* harnessShared(uint64_t size) {
	return harnessBuffer(size, BTRC_GPU_STORAGE_SHARED,
		BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION);
}

static inline BtrcGpuTexture* harnessTexture(uint32_t dimension, uint32_t format, uint32_t width, uint32_t height, uint32_t depthOrLayers,
	uint32_t mipLevels, uint32_t sampleCount, uint32_t usage) {
	BtrcGpuTextureDescriptor descriptor = {
		.dimension = dimension,
		.format = format,
		.width = width,
		.height = height,
		.depthOrLayers = depthOrLayers,
		.mipLevels = mipLevels,
		.sampleCount = sampleCount,
		.usage = usage,
		.label = "harness",
	};
	BtrcGpuTexture* texture = harnessDriver->texture_create(harnessDevice, &descriptor, &harnessError);
	HARNESS_CHECK(texture != NULL, "%s", harnessError.message);
	return texture;
}

static inline BtrcGpuPipeline* harnessComputePipeline(const BtrcGpuShaderDescriptor* shader) {
	BtrcGpuPipeline* pipeline = harnessDriver->compute_pipeline_create(harnessDevice, shader, &harnessError);
	HARNESS_CHECK(pipeline != NULL, "%s", harnessError.message);
	return pipeline;
}

static inline BtrcGpuBatch* harnessBatch(void) {
	BtrcGpuBatch* batch = harnessDriver->batch_begin(harnessDevice, &harnessError);
	HARNESS_CHECK(batch != NULL, "%s", harnessError.message);
	return batch;
}

/* Submits, waits up to thirty seconds and requires the batch to succeed. */
static inline void harnessFinish(BtrcGpuBatch* batch) {
	BtrcGpuFence* fence = harnessDriver->batch_submit(batch, &harnessError);
	HARNESS_CHECK(fence != NULL, "%s", harnessError.message);
	BtrcGpuFenceState state = harnessDriver->fence_wait(fence, HARNESS_WAIT, &harnessError);
	HARNESS_CHECK(state == BTRC_GPU_FENCE_SIGNALED, "fence state %d: %s", (int)state, harnessError.message);
	HARNESS_CHECK(harnessDriver->fence_state(fence) == BTRC_GPU_FENCE_SIGNALED, "fence_state disagrees with fence_wait");
	harnessDriver->fence_destroy(fence);
}

static inline uint32_t harnessGroups(uint32_t extent, uint32_t size) { return (extent + size - 1u) / size; }

/* What btrc_gpu_batch_dispatch_* does before it calls the backend: writes
 * the extents into the dispatch header, writes each buffer's element count
 * into its length word (a bound buffer whose length the shader reads must
 * state `size`), and converts the extents to workgroup counts. */
static inline void harnessDispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuShaderDescriptor* shader, void* uniforms,
	const BtrcGpuBoundResource* resources, uint32_t resourceCount, uint32_t x, uint32_t y, uint32_t z) {
	uint32_t header[4] = {x, y, z, 0u};
	memcpy(uniforms, header, sizeof header);
	for (uint32_t index = 0; index < shader->bindingCount; index++) {
		const BtrcGpuBindingDescriptor* binding = &shader->bindings[index];
		if (binding->kind != BTRC_GPU_BINDING_BUFFER || binding->lengthOffset == BTRC_GPU_NO_LENGTH) { continue; }
		for (uint32_t bound = 0; bound < resourceCount; bound++) {
			if (resources[bound].slot != binding->slot) { continue; }
			HARNESS_CHECK(resources[bound].size != 0u, "buffer '%s' needs a bound size", binding->name);
			uint32_t length = (uint32_t)(resources[bound].size / binding->elementSize);
			memcpy((char*)uniforms + binding->lengthOffset, &length, sizeof length);
		}
	}
	uint32_t groups[3] = {x, y, z};
	if (shader->dispatchShape == BTRC_GPU_DISPATCH_ELEMENTS) {
		groups[0] = harnessGroups(x, shader->workgroupSize[0]);
		groups[1] = 1u;
		groups[2] = 1u;
	} else if (shader->dispatchShape == BTRC_GPU_DISPATCH_PIXELS) {
		groups[0] = harnessGroups(x, shader->workgroupSize[0]);
		groups[1] = harnessGroups(y, shader->workgroupSize[1]);
		groups[2] = 1u;
	}
	BtrcGpuArguments arguments = {
		.shaders = {shader, NULL},
		.uniforms = {uniforms, NULL},
		.resources = resources,
		.resourceCount = resourceCount,
	};
	bool dispatched = harnessDriver->batch_dispatch(batch, pipeline, &arguments, groups[0], groups[1], groups[2], &harnessError);
	HARNESS_CHECK(dispatched, "%s", harnessError.message);
}

/* A deterministic sequence for test data. */
static inline uint32_t harnessRandom(uint32_t* state) {
	*state = *state * 1664525u + 1013904223u;
	return *state >> 8;
}

static inline int harnessMain(int argc, char** argv, const HarnessCase* cases, size_t count) {
	if (argc != 2) {
		fprintf(stderr, "usage: %s CASE | --list\n", argv[0]);
		return 2;
	}
	if (strcmp(argv[1], "--list") == 0) {
		for (size_t index = 0; index < count; index++) { printf("%s\n", cases[index].name); }
		return 0;
	}
	harnessDriver = btrc_gpu_metal_driver();
	if (!harnessDriver->available()) {
		fprintf(stderr, "no Metal device\n");
		return 77;
	}
	for (size_t index = 0; index < count; index++) {
		if (strcmp(argv[1], cases[index].name) != 0) { continue; }
		BtrcGpuDeviceDescriptor descriptor = {.backend = BTRC_GPU_BACKEND_METAL, .deviceIndex = -1};
		harnessDevice = harnessDriver->device_open(&descriptor, &harnessError);
		HARNESS_CHECK(harnessDevice != NULL, "%s", harnessError.message);
		cases[index].run();
		harnessDriver->device_close(harnessDevice);
		printf("ok %s\n", cases[index].name);
		return 0;
	}
	fprintf(stderr, "unknown case '%s'\n", argv[1]);
	return 2;
}

#endif /* BTRC_METAL_HARNESS_H */
