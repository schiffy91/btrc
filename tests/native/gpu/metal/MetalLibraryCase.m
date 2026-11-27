/* Loads a compiled .metallib of the `saxpy` fixture through the Metal driver
 * backend, as a program built with --gpu-metallib embeds it, and runs it:
 *
 *     MetalLibraryCase PATH
 *
 * Exits 0 when the kernel's results equal the CPU reference, 1 when a check
 * fails and 77 without a Metal device. */
#import <Foundation/Foundation.h>

#include "MetalHarness.h"
#include "MetalPayloads.h"

static NSData* library;

static void caseLibrary(void) {
	enum { COUNT = 500 };
	BtrcGpuShaderPayload payload = {BTRC_GPU_PAYLOAD_METALLIB, 0u, library.bytes, library.length, saxpy__gpu.payloads[0].entry};
	BtrcGpuShaderDescriptor shader = saxpy__gpu;
	shader.payloads = &payload;
	shader.payloadCount = 1u;
	BtrcGpuBuffer* x = harnessShared(COUNT * sizeof(float));
	BtrcGpuBuffer* y = harnessShared(COUNT * sizeof(float));
	float* xs = harnessDriver->buffer_contents(x);
	float* ys = harnessDriver->buffer_contents(y);
	float expected[COUNT];
	for (int index = 0; index < COUNT; index++) {
		xs[index] = (float)index * 0.5f;
		ys[index] = 3.0f;
		float scaled = 2.0f * xs[index];
		float summed = scaled + ys[index];
		expected[index] = summed + 0.25f;
	}
	unsigned char uniforms[saxpy__gpu__uniformSize] = {0};
	float factor = 2.0f;
	float offsetZ = 0.25f;
	memcpy(uniforms + saxpy__gpu__offset_scale + saxpy_Scale__offset_factor, &factor, sizeof factor);
	memcpy(uniforms + saxpy__gpu__offset_scale + saxpy_Scale__offset_offset + 2 * sizeof(float), &offsetZ, sizeof offsetZ);
	BtrcGpuPipeline* pipeline = harnessComputePipeline(&shader);
	BtrcGpuBoundResource resources[] = {
		{.slot = 1u, .stage = BTRC_GPU_STAGE_COMPUTE, .buffer = x},
		{.slot = 2u, .stage = BTRC_GPU_STAGE_COMPUTE, .buffer = y, .size = COUNT * sizeof(float)},
	};
	BtrcGpuBatch* batch = harnessBatch();
	harnessDispatch(batch, pipeline, &shader, uniforms, resources, 2u, COUNT, 1u, 1u);
	harnessFinish(batch);
	for (int index = 0; index < COUNT; index++) {
		HARNESS_CHECK(ys[index] == expected[index], "y[%d] = %a, expected %a", index, ys[index], expected[index]);
	}
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->buffer_destroy(x);
	harnessDriver->buffer_destroy(y);
}

int main(int argc, char** argv) {
	static const HarnessCase cases[] = {{"metallib", caseLibrary}};
	@autoreleasepool {
		if (argc != 2) {
			fprintf(stderr, "usage: %s PATH\n", argv[0]);
			return 2;
		}
		library = [NSData dataWithContentsOfFile:[NSString stringWithUTF8String:argv[1]]];
		if (library == nil) {
			fprintf(stderr, "cannot read %s\n", argv[1]);
			return 2;
		}
		char* arguments[] = {argv[0], "metallib"};
		return harnessMain(2, arguments, cases, 1u);
	}
}
