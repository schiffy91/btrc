/* Render cases for the Metal driver backend: vertex and pixel entries the
 * Python emitter printed from the hand-built `render` fixture, drawn through
 * the BtrcGpuDriver table, with the targets' pixels read back and checked.
 *
 * The fixture's vertex entry scales a unit quad's x by one half and adds a
 * per-instance offset, so instance 0 at (-0.5, 0) and instance 1 at (0.5, 0)
 * fill the left and right halves of a target. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>

#include "MetalHarness.h"
#include "MetalPayloads.h"

#define VERTEX BTRC_GPU_STAGE_VERTEX
#define PIXEL BTRC_GPU_STAGE_PIXEL
#define TARGET_USAGE (BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_SAMPLED)

enum { WIDTH = 64, HEIGHT = 32 };

typedef struct Vertex {
	float position[2];
	float uv[2];
} Vertex;

/* Counter-clockwise in clip space (y up); uv (0, 0) is the top-left corner. */
static const Vertex quad[6] = {
	{{-1.0f, 1.0f}, {0.0f, 0.0f}}, {{-1.0f, -1.0f}, {0.0f, 1.0f}}, {{1.0f, -1.0f}, {1.0f, 1.0f}},
	{{-1.0f, 1.0f}, {0.0f, 0.0f}}, {{1.0f, -1.0f}, {1.0f, 1.0f}},  {{1.0f, 1.0f}, {1.0f, 0.0f}},
};

static const float identity[16] = {1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f};

/* The 2x2 image the color entry samples: red, green over blue, white. */
static const unsigned char image[16] = {255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255};

typedef struct Scene {
	BtrcGpuBuffer* vertices;
	BtrcGpuBuffer* instances;
	BtrcGpuTexture* image;
	BtrcGpuSampler* nearest;
	unsigned char place[placeCorner__gpu__uniformSize];
	unsigned char color[colorCorner__gpu__uniformSize];
} Scene;

static BtrcGpuBuffer* vertexBuffer(const void* bytes, size_t size) {
	BtrcGpuBuffer* buffer = harnessBuffer(size, BTRC_GPU_STORAGE_SHARED, BTRC_GPU_BUFFER_VERTEX | BTRC_GPU_BUFFER_INDEX | BTRC_GPU_BUFFER_INDIRECT);
	memcpy(harnessDriver->buffer_contents(buffer), bytes, size);
	return buffer;
}

static void upload(BtrcGpuTexture* texture, const void* texels, uint32_t width, uint32_t height, uint32_t layers, uint32_t bytesPerTexel) {
	uint64_t bytes = (uint64_t)width * height * layers * bytesPerTexel;
	BtrcGpuBuffer* staging = harnessBuffer(bytes, BTRC_GPU_STORAGE_UPLOAD, BTRC_GPU_BUFFER_COPY_SOURCE);
	memcpy(harnessDriver->buffer_contents(staging), texels, (size_t)bytes);
	BtrcGpuTextureRegion region = {.texture = texture, .width = width, .height = height, .depth = layers};
	BtrcGpuTexelLayout layout = {.offset = 0u, .bytesPerRow = width * bytesPerTexel, .rowsPerImage = height};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_copy_buffer_to_texture(batch, staging, &layout, &region, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	harnessDriver->buffer_destroy(staging);
}

/* Reads a region of one mip level back into malloc'd bytes. */
static unsigned char* download(BtrcGpuTexture* texture, uint32_t mipLevel, uint32_t z, uint32_t width, uint32_t height, uint32_t layers,
	uint32_t bytesPerTexel) {
	uint64_t bytes = (uint64_t)width * height * layers * bytesPerTexel;
	BtrcGpuBuffer* readback = harnessBuffer(bytes, BTRC_GPU_STORAGE_READBACK, BTRC_GPU_BUFFER_COPY_DESTINATION);
	BtrcGpuTextureRegion region = {.texture = texture, .mipLevel = mipLevel, .z = z, .width = width, .height = height, .depth = layers};
	BtrcGpuTexelLayout layout = {.offset = 0u, .bytesPerRow = width * bytesPerTexel, .rowsPerImage = height};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_copy_texture_to_buffer(batch, &region, readback, &layout, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	unsigned char* result = malloc((size_t)bytes);
	memcpy(result, harnessDriver->buffer_contents(readback), (size_t)bytes);
	harnessDriver->buffer_destroy(readback);
	return result;
}

static Scene sceneCreate(void) {
	Scene scene;
	static const float offsets[4] = {-0.5f, 0.0f, 0.5f, 0.0f};
	static const float tints[8] = {1.0f, 1.0f, 1.0f, 1.0f, 0.5f, 0.25f, 1.0f, 1.0f};
	scene.vertices = vertexBuffer(quad, sizeof quad);
	scene.instances = vertexBuffer(offsets, sizeof offsets);
	scene.image = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 2u, 2u, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_DESTINATION);
	upload(scene.image, image, 2u, 2u, 1u, 4u);
	BtrcGpuSamplerDescriptor sampler = {
		.minFilter = BTRC_GPU_FILTER_NEAREST,
		.magFilter = BTRC_GPU_FILTER_NEAREST,
		.mipFilter = BTRC_GPU_FILTER_NEAREST,
		.addressU = BTRC_GPU_ADDRESS_CLAMP_TO_EDGE,
		.addressV = BTRC_GPU_ADDRESS_CLAMP_TO_EDGE,
		.addressW = BTRC_GPU_ADDRESS_CLAMP_TO_EDGE,
		.maxAnisotropy = 1u,
	};
	scene.nearest = harnessDriver->sampler_create(harnessDevice, &sampler, &harnessError);
	HARNESS_CHECK(scene.nearest != NULL, "%s", harnessError.message);
	memset(scene.place, 0, sizeof scene.place);
	memcpy(scene.place + placeCorner__gpu__offset_transform, identity, sizeof identity);
	float depth = 0.5f;
	memcpy(scene.place + placeCorner__gpu__offset_depth, &depth, sizeof depth);
	memset(scene.color, 0, sizeof scene.color);
	memcpy(scene.color + colorCorner__gpu__offset_tints, tints, sizeof tints);
	return scene;
}

static void sceneDestroy(Scene* scene) {
	harnessDriver->buffer_destroy(scene->vertices);
	harnessDriver->buffer_destroy(scene->instances);
	harnessDriver->texture_destroy(scene->image);
	harnessDriver->sampler_destroy(scene->nearest);
}

static void sceneDepth(Scene* scene, float depth) { memcpy(scene->place + placeCorner__gpu__offset_depth, &depth, sizeof depth); }

static BtrcGpuRenderPipelineDescriptor colorPipeline(uint32_t format) {
	BtrcGpuRenderPipelineDescriptor descriptor = {
		.vertex = &placeCorner__gpu,
		.pixel = &colorCorner__gpu,
		.colorTargetCount = 1u,
		.colorFormats = {format},
		.blend = {BTRC_GPU_BLEND_NONE},
		.depthStencilFormat = BTRC_GPU_FORMAT_UNDEFINED,
		.depthCompare = BTRC_GPU_COMPARE_ALWAYS,
		.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST,
		.cullMode = BTRC_GPU_CULL_BACK,
		.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE,
		.sampleCount = 1u,
		.label = "color",
	};
	return descriptor;
}

static BtrcGpuPipeline* renderPipeline(const BtrcGpuRenderPipelineDescriptor* descriptor) {
	BtrcGpuPipeline* pipeline = harnessDriver->render_pipeline_create(harnessDevice, descriptor, &harnessError);
	HARNESS_CHECK(pipeline != NULL, "%s", harnessError.message);
	return pipeline;
}

static BtrcGpuRenderPassDescriptor clearPass(BtrcGpuTexture* target, float red, float green, float blue, float alpha) {
	BtrcGpuRenderPassDescriptor pass = {.colorCount = 1u};
	pass.colors[0] = (BtrcGpuColorAttachment){
		.texture = target,
		.load = BTRC_GPU_LOAD_CLEAR,
		.store = BTRC_GPU_STORE_KEEP,
		.clear = {red, green, blue, alpha},
	};
	return pass;
}

/* The arguments of a draw with the color entry: both uniform blocks, the
 * image and its sampler. `resources` must outlive the draw call. */
static BtrcGpuArguments colorArguments(Scene* scene, BtrcGpuBoundResource* resources) {
	resources[0] = (BtrcGpuBoundResource){.slot = 1u, .stage = PIXEL, .texture = scene->image, .sampler = scene->nearest};
	BtrcGpuArguments arguments = {
		.shaders = {&placeCorner__gpu, &colorCorner__gpu},
		.uniforms = {scene->place, scene->color},
		.resources = resources,
		.resourceCount = 1u,
	};
	return arguments;
}

static void bindQuad(BtrcGpuBatch* batch, Scene* scene) {
	harnessDriver->batch_set_vertex_buffer(batch, 0u, scene->vertices, 0u);
	harnessDriver->batch_set_vertex_buffer(batch, 1u, scene->instances, 0u);
}

static void expectPixel(const unsigned char* pixels, uint32_t width, uint32_t x, uint32_t y, int red, int green, int blue, int alpha) {
	const unsigned char* pixel = pixels + ((size_t)y * width + x) * 4u;
	int expected[4] = {red, green, blue, alpha};
	for (int channel = 0; channel < 4; channel++) {
		HARNESS_CHECK(abs((int)pixel[channel] - expected[channel]) <= 1, "pixel (%u, %u) is %u %u %u %u, expected %d %d %d %d", x, y,
			pixel[0], pixel[1], pixel[2], pixel[3], red, green, blue, alpha);
	}
}

/* The image's four quadrants in each half, the right half tinted by its
 * instance's `@flat` index. */
static void expectTwoInstances(const unsigned char* pixels) {
	for (uint32_t instance = 0; instance < 2u; instance++) {
		uint32_t left = instance * 32u;
		double tint[3] = {instance == 0u ? 1.0 : 0.5, instance == 0u ? 1.0 : 0.25, 1.0};
		for (uint32_t quadrant = 0; quadrant < 4u; quadrant++) {
			const unsigned char* texel = image + quadrant * 4u;
			uint32_t x = left + (quadrant % 2u) * 16u + 8u;
			uint32_t y = (quadrant / 2u) * 16u + 8u;
			expectPixel(pixels, WIDTH, x, y, (int)lround(texel[0] * tint[0]), (int)lround(texel[1] * tint[1]),
				(int)lround(texel[2] * tint[2]), 255);
		}
	}
}

/* An instanced draw: per-vertex and per-instance vertex buffers, a uniform
 * block per stage, a sampled texture with its sampler, a `@flat` varying,
 * top-left texture origin, y-up clip space and back-face culling. */
static void caseInstanced(void) {
	Scene scene = sceneCreate();
	BtrcGpuTexture* target = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuRenderPipelineDescriptor descriptor = colorPipeline(BTRC_GPU_FORMAT_RGBA8_UNORM);
	BtrcGpuPipeline* pipeline = renderPipeline(&descriptor);
	BtrcGpuRenderPassDescriptor pass = clearPass(target, 0.0f, 0.0f, 0.0f, 0.0f);
	BtrcGpuBoundResource resources[1];
	BtrcGpuArguments arguments = colorArguments(&scene, resources);
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, pipeline, &arguments, 6u, 2u, 0u, 0u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	expectTwoInstances(pixels);
	free(pixels);

	/* The same triangles are back faces once the front face is clockwise. */
	descriptor.frontFace = BTRC_GPU_FRONT_CLOCKWISE;
	BtrcGpuPipeline* culled = renderPipeline(&descriptor);
	pass = clearPass(target, 0.0f, 1.0f, 0.0f, 1.0f);
	batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, culled, &arguments, 6u, 2u, 0u, 0u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	expectPixel(pixels, WIDTH, 8u, 8u, 0, 255, 0, 255);
	expectPixel(pixels, WIDTH, 56u, 24u, 0, 255, 0, 255);
	free(pixels);

	harnessDriver->pipeline_destroy(culled);
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(target);
	sceneDestroy(&scene);
}

/* Indexed draws with a base vertex, a first index and an index buffer
 * offset, in both index widths, and a first instance. */
static void caseIndexed(void) {
	Scene scene = sceneCreate();
	/* Four unused vertices, then the quad's four corners. */
	Vertex corners[8];
	memset(corners, 0, sizeof corners);
	corners[4] = quad[0];
	corners[5] = quad[1];
	corners[6] = quad[2];
	corners[7] = quad[5];
	uint16_t narrow[10] = {9u, 9u, 9u, 9u, 0u, 1u, 2u, 0u, 2u, 3u};
	uint32_t wide[7] = {9u, 0u, 1u, 2u, 0u, 2u, 3u};
	BtrcGpuBuffer* vertices = vertexBuffer(corners, sizeof corners);
	BtrcGpuBuffer* narrowIndices = vertexBuffer(narrow, sizeof narrow);
	BtrcGpuBuffer* wideIndices = vertexBuffer(wide, sizeof wide);
	BtrcGpuTexture* target = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuRenderPipelineDescriptor descriptor = colorPipeline(BTRC_GPU_FORMAT_RGBA8_UNORM);
	BtrcGpuPipeline* pipeline = renderPipeline(&descriptor);
	BtrcGpuRenderPassDescriptor pass = clearPass(target, 0.0f, 0.0f, 0.0f, 0.0f);
	BtrcGpuBoundResource resources[1];
	BtrcGpuArguments arguments = colorArguments(&scene, resources);
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_set_vertex_buffer(batch, 0u, vertices, 0u);
	harnessDriver->batch_set_vertex_buffer(batch, 1u, scene.instances, 0u);
	/* 16-bit indices: skip two with the buffer offset and two more with firstIndex; instance 0. */
	harnessDriver->batch_set_index_buffer(batch, narrowIndices, BTRC_GPU_INDEX_UINT16, 2u * sizeof(uint16_t));
	HARNESS_CHECK(harnessDriver->batch_draw_indexed(batch, pipeline, &arguments, 6u, 1u, 2u, 4, 0u, &harnessError), "%s", harnessError.message);
	/* 32-bit indices; instance 1 through firstInstance. */
	harnessDriver->batch_set_index_buffer(batch, wideIndices, BTRC_GPU_INDEX_UINT32, 0u);
	HARNESS_CHECK(harnessDriver->batch_draw_indexed(batch, pipeline, &arguments, 6u, 1u, 1u, 4, 1u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	expectTwoInstances(pixels);
	free(pixels);

	/* An indexed draw with no index buffer is refused, not executed. */
	batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	BtrcGpuError error = {0};
	HARNESS_CHECK(!harnessDriver->batch_draw_indexed(batch, pipeline, &arguments, 6u, 1u, 0u, 0, 0u, &error), "an indexed draw needs an index buffer");
	HARNESS_CHECK(error.status == BTRC_GPU_INVALID_ARGUMENT, "status %d", (int)error.status);
	harnessDriver->batch_render_end(batch);
	harnessDriver->batch_discard(batch);

	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(target);
	harnessDriver->buffer_destroy(vertices);
	harnessDriver->buffer_destroy(narrowIndices);
	harnessDriver->buffer_destroy(wideIndices);
	sceneDestroy(&scene);
}

/* Indirect draws: records of four words, and of five when indexed, at an
 * offset and a stride. */
static void caseIndirect(void) {
	Scene scene = sceneCreate();
	Vertex corners[4] = {quad[0], quad[1], quad[2], quad[5]};
	uint32_t indices[6] = {0u, 1u, 2u, 0u, 2u, 3u};
	/* One skipped word, then two direct records 24 bytes apart. */
	uint32_t direct[11] = {7u, 6u, 1u, 0u, 0u, 7u, 7u, 6u, 1u, 0u, 1u};
	/* One indexed record: six indices, one instance, first index 0, base vertex 0, first instance 1. */
	uint32_t indexed[5] = {6u, 1u, 0u, 0u, 1u};
	BtrcGpuBuffer* vertices = vertexBuffer(corners, sizeof corners);
	BtrcGpuBuffer* indexBuffer = vertexBuffer(indices, sizeof indices);
	BtrcGpuBuffer* directRecords = vertexBuffer(direct, sizeof direct);
	BtrcGpuBuffer* indexedRecords = vertexBuffer(indexed, sizeof indexed);
	BtrcGpuTexture* target = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuRenderPipelineDescriptor descriptor = colorPipeline(BTRC_GPU_FORMAT_RGBA8_UNORM);
	BtrcGpuPipeline* pipeline = renderPipeline(&descriptor);
	BtrcGpuBoundResource resources[1];
	BtrcGpuArguments arguments = colorArguments(&scene, resources);

	BtrcGpuRenderPassDescriptor pass = clearPass(target, 0.0f, 0.0f, 0.0f, 0.0f);
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	HARNESS_CHECK(harnessDriver->batch_draw_indirect(batch, pipeline, &arguments, directRecords, sizeof(uint32_t), 2u, 24u, false, &harnessError),
		"%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	expectTwoInstances(pixels);
	free(pixels);

	batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_set_vertex_buffer(batch, 0u, vertices, 0u);
	harnessDriver->batch_set_vertex_buffer(batch, 1u, scene.instances, 0u);
	harnessDriver->batch_set_index_buffer(batch, indexBuffer, BTRC_GPU_INDEX_UINT32, 0u);
	HARNESS_CHECK(harnessDriver->batch_draw_indirect(batch, pipeline, &arguments, indexedRecords, 0u, 1u, 20u, true, &harnessError), "%s",
		harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	expectPixel(pixels, WIDTH, 8u, 8u, 0, 0, 0, 0);
	expectPixel(pixels, WIDTH, 40u, 8u, 128, 0, 0, 255);
	expectPixel(pixels, WIDTH, 56u, 24u, 128, 64, 255, 255);
	free(pixels);

	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(target);
	harnessDriver->buffer_destroy(vertices);
	harnessDriver->buffer_destroy(indexBuffer);
	harnessDriver->buffer_destroy(directRecords);
	harnessDriver->buffer_destroy(indexedRecords);
	sceneDestroy(&scene);
}

/* A multisampled target resolved into a single-sample one: an edge that
 * crosses a pixel leaves it partly covered. */
static void caseMultisample(void) {
	Scene scene = sceneCreate();
	BtrcGpuDeviceInfo info;
	harnessDriver->device_info(harnessDevice, &info);
	uint32_t samples = info.maxSampleCount >= 4u ? 4u : info.maxSampleCount;
	HARNESS_CHECK(samples > 1u, "the device has no multisampling");
	/* Move the left instance half a pixel right: its edge falls inside column 32. */
	float shifted[16];
	memcpy(shifted, identity, sizeof shifted);
	shifted[12] = 1.0f / WIDTH;
	memcpy(scene.place + placeCorner__gpu__offset_transform, shifted, sizeof shifted);
	BtrcGpuTexture* multisampled = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, samples,
		BTRC_GPU_TEXTURE_RENDER_TARGET);
	BtrcGpuTexture* resolved = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuRenderPipelineDescriptor descriptor = colorPipeline(BTRC_GPU_FORMAT_RGBA8_UNORM);
	descriptor.sampleCount = samples;
	BtrcGpuPipeline* pipeline = renderPipeline(&descriptor);
	BtrcGpuRenderPassDescriptor pass = clearPass(multisampled, 0.0f, 0.0f, 0.0f, 1.0f);
	pass.colors[0].resolve = resolved;
	pass.colors[0].store = BTRC_GPU_STORE_DISCARD;
	BtrcGpuBoundResource resources[1];
	BtrcGpuArguments arguments = colorArguments(&scene, resources);
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* pixels = download(resolved, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	/* Row 24 is the image's lower half: blue left, white right. */
	expectPixel(pixels, WIDTH, 24u, 24u, 255, 255, 255, 255);
	expectPixel(pixels, WIDTH, 40u, 24u, 0, 0, 0, 255);
	unsigned char edge = pixels[(24u * WIDTH + 32u) * 4u];
	HARNESS_CHECK(edge > 64u && edge < 192u, "the half-covered pixel resolved to %u, not a blend", edge);
	free(pixels);
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(multisampled);
	harnessDriver->texture_destroy(resolved);
	sceneDestroy(&scene);
}

/* Two color targets, a depth test and a discard: a near quad drawn first
 * hides a far one where they overlap, except where its pixels discard. */
static void caseTargetsAndDepth(void) {
	Scene scene = sceneCreate();
	/* Quads of half the width, starting at columns 8 and 24. */
	static const float offsets[4] = {-0.25f, 0.0f, 0.25f, 0.0f};
	memcpy(harnessDriver->buffer_contents(scene.instances), offsets, sizeof offsets);
	BtrcGpuTexture* color = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuTexture* ids = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_R32_UINT, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuTexture* depth = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_DEPTH32_FLOAT, WIDTH, HEIGHT, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE);
	BtrcGpuRenderPipelineDescriptor descriptor = {
		.vertex = &placeCorner__gpu,
		.pixel = &splitTargets__gpu,
		.colorTargetCount = 2u,
		.colorFormats = {BTRC_GPU_FORMAT_RGBA8_UNORM, BTRC_GPU_FORMAT_R32_UINT},
		.blend = {BTRC_GPU_BLEND_NONE, BTRC_GPU_BLEND_NONE},
		.depthStencilFormat = BTRC_GPU_FORMAT_DEPTH32_FLOAT,
		.depthCompare = BTRC_GPU_COMPARE_LESS,
		.depthWrite = true,
		.topology = BTRC_GPU_TOPOLOGY_TRIANGLE_LIST,
		.cullMode = BTRC_GPU_CULL_NONE,
		.frontFace = BTRC_GPU_FRONT_COUNTER_CLOCKWISE,
		.sampleCount = 1u,
	};
	BtrcGpuPipeline* pipeline = renderPipeline(&descriptor);
	BtrcGpuRenderPassDescriptor pass = {.colorCount = 2u};
	pass.colors[0] = (BtrcGpuColorAttachment){.texture = color, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_KEEP, .clear = {0.0f, 0.0f, 1.0f, 1.0f}};
	pass.colors[1] = (BtrcGpuColorAttachment){.texture = ids, .load = BTRC_GPU_LOAD_CLEAR, .store = BTRC_GPU_STORE_KEEP, .clear = {1000.0f, 0.0f, 0.0f, 0.0f}};
	pass.depthStencil = (BtrcGpuDepthStencilAttachment){
		.texture = depth,
		.depthLoad = BTRC_GPU_LOAD_CLEAR,
		.depthStore = BTRC_GPU_STORE_KEEP,
		.stencilLoad = BTRC_GPU_LOAD_DISCARD,
		.stencilStore = BTRC_GPU_STORE_DISCARD,
		.clearDepth = 1.0f,
	};
	BtrcGpuArguments arguments = {.shaders = {&placeCorner__gpu, &splitTargets__gpu}, .uniforms = {scene.place, NULL}};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	/* The uniform block is copied at each draw, so the depth may change between them. */
	sceneDepth(&scene, 0.25f);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 0u, &harnessError), "%s", harnessError.message);
	sceneDepth(&scene, 0.75f);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, pipeline, &arguments, 6u, 1u, 0u, 1u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* colors = download(color, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	unsigned char* columns = download(ids, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	unsigned char* depths = download(depth, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	uint32_t row = 10u;
	for (uint32_t column = 0; column < WIDTH; column++) {
		/* 0 nothing, 1 the near quad (from column 8), 2 the far quad (from column 24). Each discards its right quarter. */
		int drawn = column >= 8u && column < 32u ? 1 : column >= 32u && column < 48u ? 2 : 0;
		uint32_t stored;
		float storedDepth;
		memcpy(&stored, columns + ((size_t)row * WIDTH + column) * 4u, sizeof stored);
		memcpy(&storedDepth, depths + ((size_t)row * WIDTH + column) * 4u, sizeof storedDepth);
		if (drawn == 0) {
			expectPixel(colors, WIDTH, column, row, 0, 0, 255, 255);
			HARNESS_CHECK(stored == 1000u, "column %u: the id target holds %u where nothing drew", column, stored);
			HARNESS_CHECK(storedDepth == 1.0f, "column %u: depth %g where nothing drew", column, storedDepth);
		} else {
			double u = ((double)column + 0.5 - (drawn == 1 ? 8.0 : 24.0)) / 32.0;
			double v = ((double)row + 0.5) / HEIGHT;
			expectPixel(colors, WIDTH, column, row, (int)lround(u * 255.0), (int)lround(v * 255.0), 0, 255);
			/* `@position` in a pixel stage is the pixel centre, from the top-left. */
			HARNESS_CHECK(stored == column, "column %u: the id target holds %u", column, stored);
			HARNESS_CHECK(storedDepth == (drawn == 1 ? 0.25f : 0.75f), "column %u: depth %g", column, storedDepth);
		}
	}
	free(colors);
	free(columns);
	free(depths);
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(color);
	harnessDriver->texture_destroy(ids);
	harnessDriver->texture_destroy(depth);
	sceneDestroy(&scene);
}

/* Stencil: the left instance writes a reference value, and a second draw of
 * both instances passes only where it was written. Also alpha blending. */
static void caseStencil(void) {
	Scene scene = sceneCreate();
	BtrcGpuTexture* target = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuTexture* stencil = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8, WIDTH, HEIGHT, 1u, 1u, 1u,
		BTRC_GPU_TEXTURE_RENDER_TARGET);
	BtrcGpuStencilFace write = {BTRC_GPU_COMPARE_ALWAYS, BTRC_GPU_STENCIL_KEEP, BTRC_GPU_STENCIL_KEEP, BTRC_GPU_STENCIL_REPLACE};
	BtrcGpuStencilFace test = {BTRC_GPU_COMPARE_EQUAL, BTRC_GPU_STENCIL_KEEP, BTRC_GPU_STENCIL_KEEP, BTRC_GPU_STENCIL_KEEP};
	BtrcGpuRenderPipelineDescriptor descriptor = colorPipeline(BTRC_GPU_FORMAT_RGBA8_UNORM);
	descriptor.depthStencilFormat = BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8;
	descriptor.depthCompare = BTRC_GPU_COMPARE_ALWAYS;
	descriptor.stencilEnabled = true;
	descriptor.stencilFront = write;
	descriptor.stencilBack = write;
	descriptor.stencilReadMask = 0xFFu;
	descriptor.stencilWriteMask = 0xFFu;
	BtrcGpuPipeline* writer = renderPipeline(&descriptor);
	descriptor.stencilFront = test;
	descriptor.stencilBack = test;
	descriptor.blend[0] = BTRC_GPU_BLEND_ALPHA;
	BtrcGpuPipeline* tester = renderPipeline(&descriptor);
	BtrcGpuRenderPassDescriptor pass = clearPass(target, 0.0f, 0.0f, 0.0f, 1.0f);
	pass.depthStencil = (BtrcGpuDepthStencilAttachment){
		.texture = stencil,
		.depthLoad = BTRC_GPU_LOAD_CLEAR,
		.depthStore = BTRC_GPU_STORE_DISCARD,
		.stencilLoad = BTRC_GPU_LOAD_CLEAR,
		.stencilStore = BTRC_GPU_STORE_DISCARD,
		.clearDepth = 1.0f,
		.clearStencil = 0u,
	};
	BtrcGpuBoundResource resources[1];
	BtrcGpuArguments arguments = colorArguments(&scene, resources);
	/* The second draw is half transparent white over what the first left. */
	static const float halfWhite[8] = {1.0f, 1.0f, 1.0f, 0.5f, 1.0f, 1.0f, 1.0f, 0.5f};
	unsigned char blended[colorCorner__gpu__uniformSize];
	memcpy(blended, scene.color, sizeof blended);
	memcpy(blended + colorCorner__gpu__offset_tints, halfWhite, sizeof halfWhite);
	BtrcGpuArguments translucent = arguments;
	translucent.uniforms[1] = blended;
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	harnessDriver->batch_set_stencil_reference(batch, 5u);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, writer, &arguments, 6u, 1u, 0u, 0u, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, tester, &translucent, 6u, 2u, 0u, 0u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	/* Left half: the image, then the same image at half alpha over it: unchanged color. Top-left texel is red. */
	expectPixel(pixels, WIDTH, 8u, 8u, 255, 0, 0, 255);
	/* The top-right texel is green (alpha 255 * 0.5 over the first draw's green). */
	expectPixel(pixels, WIDTH, 24u, 8u, 0, 255, 0, 255);
	/* Right half: the stencil is 0 there, so the second draw is rejected and the clear stays. */
	expectPixel(pixels, WIDTH, 40u, 8u, 0, 0, 0, 255);
	expectPixel(pixels, WIDTH, 56u, 24u, 0, 0, 0, 255);
	free(pixels);
	harnessDriver->pipeline_destroy(writer);
	harnessDriver->pipeline_destroy(tester);
	harnessDriver->texture_destroy(target);
	harnessDriver->texture_destroy(stencil);
	sceneDestroy(&scene);
}

/* The viewport maps clip space onto a rectangle measured from the top-left
 * corner, and the scissor cuts what falls outside its own rectangle. */
static void caseViewport(void) {
	Scene scene = sceneCreate();
	BtrcGpuTexture* target = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, WIDTH, HEIGHT, 1u, 1u, 1u, TARGET_USAGE);
	BtrcGpuRenderPipelineDescriptor descriptor = colorPipeline(BTRC_GPU_FORMAT_RGBA8_UNORM);
	BtrcGpuPipeline* pipeline = renderPipeline(&descriptor);
	BtrcGpuRenderPassDescriptor pass = clearPass(target, 0.0f, 0.0f, 0.0f, 0.0f);
	BtrcGpuBoundResource resources[1];
	BtrcGpuArguments arguments = colorArguments(&scene, resources);
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	bindQuad(batch, &scene);
	/* Both instances squeezed into the top-right 32x16 corner; the scissor keeps its left 16 columns. */
	harnessDriver->batch_set_viewport(batch, 32.0f, 0.0f, 32.0f, 16.0f, 0.0f, 1.0f);
	harnessDriver->batch_set_scissor(batch, 32u, 0u, 16u, 16u);
	HARNESS_CHECK(harnessDriver->batch_draw(batch, pipeline, &arguments, 6u, 2u, 0u, 0u, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	harnessFinish(batch);
	unsigned char* pixels = download(target, 0u, 0u, WIDTH, HEIGHT, 1u, 4u);
	expectPixel(pixels, WIDTH, 36u, 4u, 255, 0, 0, 255);   /* instance 0, top-left texel */
	expectPixel(pixels, WIDTH, 44u, 12u, 255, 255, 255, 255); /* instance 0, bottom-right texel */
	expectPixel(pixels, WIDTH, 52u, 4u, 0, 0, 0, 0);       /* instance 1 is scissored away */
	expectPixel(pixels, WIDTH, 8u, 8u, 0, 0, 0, 0);
	expectPixel(pixels, WIDTH, 40u, 24u, 0, 0, 0, 0);
	free(pixels);
	harnessDriver->pipeline_destroy(pipeline);
	harnessDriver->texture_destroy(target);
	sceneDestroy(&scene);
}

/* generate_mipmaps fills every level below the first by downsampling. */
static void caseMipmaps(void) {
	enum { SIZE = 8, LEVELS = 4 };
	unsigned char base[SIZE * SIZE * 4];
	for (uint32_t texel = 0; texel < SIZE * SIZE; texel++) {
		unsigned char value = texel % SIZE < SIZE / 2 ? 255u : 0u;
		base[texel * 4u] = value;
		base[texel * 4u + 1u] = 0u;
		base[texel * 4u + 2u] = (unsigned char)(255u - value);
		base[texel * 4u + 3u] = 255u;
	}
	BtrcGpuTexture* texture = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, SIZE, SIZE, 1u, LEVELS, 1u,
		TARGET_USAGE | BTRC_GPU_TEXTURE_COPY_DESTINATION);
	upload(texture, base, SIZE, SIZE, 1u, 4u);
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_generate_mipmaps(batch, texture, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	unsigned char* second = download(texture, 2u, 0u, 2u, 2u, 1u, 4u);
	expectPixel(second, 2u, 0u, 1u, 255, 0, 0, 255);
	expectPixel(second, 2u, 1u, 0u, 0, 0, 255, 255);
	unsigned char* last = download(texture, 3u, 0u, 1u, 1u, 1u, 4u);
	HARNESS_CHECK(abs((int)last[0] - 128) <= 2 && abs((int)last[2] - 128) <= 2 && last[3] == 255u, "the 1x1 level is %u %u %u %u", last[0],
		last[1], last[2], last[3]);
	free(second);
	free(last);
	harnessDriver->texture_destroy(texture);
}

/* Copies between textures, array layers and 3D slices, and texel uploads
 * and readbacks of several layers. */
static void caseTextureCopies(void) {
	enum { SIZE = 4, LAYERS = 3 };
	unsigned char layers[SIZE * SIZE * LAYERS * 4];
	for (uint32_t index = 0; index < sizeof layers; index++) { layers[index] = (unsigned char)(index * 7u + 3u); }
	size_t layerBytes = SIZE * SIZE * 4u;
	uint32_t usage = BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION;
	BtrcGpuTexture* array = harnessTexture(BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_FORMAT_RGBA8_UNORM, SIZE, SIZE, LAYERS, 1u, 1u, usage);
	BtrcGpuTexture* volume = harnessTexture(BTRC_GPU_TEXTURE_3D, BTRC_GPU_FORMAT_RGBA8_UNORM, SIZE, SIZE, LAYERS, 1u, 1u, usage);
	BtrcGpuTexture* flat = harnessTexture(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, SIZE, SIZE, 1u, 1u, 1u, usage);
	upload(array, layers, SIZE, SIZE, LAYERS, 4u);
	unsigned char* arrayBack = download(array, 0u, 0u, SIZE, SIZE, LAYERS, 4u);
	HARNESS_CHECK(memcmp(arrayBack, layers, sizeof layers) == 0, "an array texture did not round-trip");
	unsigned char* middle = download(array, 0u, 1u, SIZE, SIZE, 1u, 4u);
	HARNESS_CHECK(memcmp(middle, layers + layerBytes, layerBytes) == 0, "layer 1 read back as other bytes");

	/* Array layers 1 and 2 into slices 0 and 1 of the volume; a 2x2 corner of layer 2 into the flat texture. */
	BtrcGpuTextureRegion fromLayers = {.texture = array, .z = 1u, .width = SIZE, .height = SIZE, .depth = 2u};
	BtrcGpuTextureRegion toSlices = {.texture = volume, .z = 0u, .width = SIZE, .height = SIZE, .depth = 2u};
	BtrcGpuTextureRegion fromCorner = {.texture = array, .x = 2u, .y = 2u, .z = 2u, .width = 2u, .height = 2u, .depth = 1u};
	BtrcGpuTextureRegion toCorner = {.texture = flat, .x = 1u, .y = 0u, .width = 2u, .height = 2u, .depth = 1u};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_copy_texture(batch, &fromLayers, &toSlices, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(harnessDriver->batch_copy_texture(batch, &fromCorner, &toCorner, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	unsigned char* slices = download(volume, 0u, 0u, SIZE, SIZE, 2u, 4u);
	HARNESS_CHECK(memcmp(slices, layers + layerBytes, 2u * layerBytes) == 0, "the volume's slices are not the array's layers");
	unsigned char* corner = download(flat, 0u, 0u, SIZE, SIZE, 1u, 4u);
	for (uint32_t y = 0; y < 2u; y++) {
		for (uint32_t x = 0; x < 2u; x++) {
			const unsigned char* expected = layers + 2u * layerBytes + ((y + 2u) * SIZE + x + 2u) * 4u;
			HARNESS_CHECK(memcmp(corner + (y * SIZE + x + 1u) * 4u, expected, 4u) == 0, "corner texel (%u, %u)", x, y);
		}
	}
	free(arrayBack);
	free(middle);
	free(slices);
	free(corner);
	harnessDriver->texture_destroy(array);
	harnessDriver->texture_destroy(volume);
	harnessDriver->texture_destroy(flat);
}

/* A CAMetalLayer surface: the driver sets the layer's device, format and
 * size, vends frames, renders into one and presents it. */
static void caseSurface(void) {
	CAMetalLayer* layer = [CAMetalLayer layer];
	BtrcGpuSurfaceSource source = {.kind = BTRC_GPU_SURFACE_METAL_LAYER, .first = (__bridge void*)layer};
	BtrcGpuSurface* surface = harnessDriver->surface_create(harnessDevice, &source, &harnessError);
	HARNESS_CHECK(surface != NULL, "%s", harnessError.message);
	HARNESS_CHECK(layer.device != nil, "surface_create sets the layer's device");

	BtrcGpuSurfaceFrame frame;
	BtrcGpuError error = {0};
	HARNESS_CHECK(!harnessDriver->surface_acquire(surface, &frame, &error) && error.status == BTRC_GPU_SURFACE_OUTDATED,
		"an unconfigured surface must report SURFACE_OUTDATED");

	BtrcGpuSurfaceConfiguration configuration = {
		.width = 48u,
		.height = 24u,
		.format = BTRC_GPU_FORMAT_UNDEFINED,
		.presentMode = BTRC_GPU_PRESENT_VSYNC,
		.readable = true,
	};
	HARNESS_CHECK(harnessDriver->surface_configure(surface, &configuration, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(layer.pixelFormat == MTLPixelFormatBGRA8Unorm, "the default swapchain format is BGRA8");
	HARNESS_CHECK(layer.drawableSize.width == 48.0 && layer.drawableSize.height == 24.0, "drawable size");
	HARNESS_CHECK(!layer.framebufferOnly, "a readable surface is not framebuffer-only");
	HARNESS_CHECK(harnessDriver->surface_acquire(surface, &frame, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(frame.texture != NULL && frame.width == 48u && frame.height == 24u, "frame %ux%u", frame.width, frame.height);
	HARNESS_CHECK(frame.format == BTRC_GPU_FORMAT_BGRA8_UNORM && !frame.extendedRange, "frame format %u", frame.format);

	BtrcGpuBuffer* readback = harnessBuffer(48u * 24u * 4u, BTRC_GPU_STORAGE_READBACK, BTRC_GPU_BUFFER_COPY_DESTINATION);
	BtrcGpuRenderPassDescriptor pass = clearPass(frame.texture, 1.0f, 0.5f, 0.0f, 1.0f);
	BtrcGpuTextureRegion region = {.texture = frame.texture, .width = 48u, .height = 24u, .depth = 1u};
	BtrcGpuTexelLayout layout = {.offset = 0u, .bytesPerRow = 48u * 4u, .rowsPerImage = 24u};
	BtrcGpuBatch* batch = harnessBatch();
	HARNESS_CHECK(harnessDriver->batch_render_begin(batch, &pass, &harnessError), "%s", harnessError.message);
	harnessDriver->batch_render_end(batch);
	HARNESS_CHECK(harnessDriver->batch_copy_texture_to_buffer(batch, &region, readback, &layout, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(harnessDriver->batch_present(batch, surface, &harnessError), "%s", harnessError.message);
	harnessFinish(batch);
	const unsigned char* pixel = harnessDriver->buffer_contents(readback);
	HARNESS_CHECK(pixel[0] == 0u && abs((int)pixel[1] - 128) <= 1 && pixel[2] == 255u && pixel[3] == 255u, "the frame holds %u %u %u %u (BGRA)",
		pixel[0], pixel[1], pixel[2], pixel[3]);
	memset(&error, 0, sizeof error);
	batch = harnessBatch();
	HARNESS_CHECK(!harnessDriver->batch_present(batch, surface, &error) && error.status == BTRC_GPU_INVALID_ARGUMENT,
		"presenting with no acquired frame must fail");
	harnessDriver->batch_discard(batch);

	/* An extended-range request keeps a 16-bit float swapchain and names an extended colour space. */
	configuration.extendedRange = true;
	configuration.readable = false;
	configuration.presentMode = BTRC_GPU_PRESENT_IMMEDIATE;
	HARNESS_CHECK(harnessDriver->surface_configure(surface, &configuration, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(layer.pixelFormat == MTLPixelFormatRGBA16Float, "an extended-range surface is RGBA16Float");
	HARNESS_CHECK(layer.colorspace != NULL && layer.framebufferOnly, "an extended-range surface has a colour space");
	HARNESS_CHECK(!layer.displaySyncEnabled, "IMMEDIATE turns display sync off");
	HARNESS_CHECK(harnessDriver->surface_acquire(surface, &frame, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(frame.format == BTRC_GPU_FORMAT_RGBA16_FLOAT && frame.extendedRange, "frame format %u", frame.format);
	harnessDriver->surface_discard(surface);

	/* A 10-bit swapchain is kept as asked. */
	configuration.format = BTRC_GPU_FORMAT_RGB10A2_UNORM;
	configuration.extendedRange = false;
	HARNESS_CHECK(harnessDriver->surface_configure(surface, &configuration, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(layer.pixelFormat == MTLPixelFormatRGB10A2Unorm, "a 10-bit surface is RGB10A2Unorm");
	HARNESS_CHECK(harnessDriver->surface_acquire(surface, &frame, &harnessError), "%s", harnessError.message);
	HARNESS_CHECK(frame.format == BTRC_GPU_FORMAT_RGB10A2_UNORM, "frame format %u", frame.format);
	harnessDriver->surface_discard(surface);

	configuration.format = BTRC_GPU_FORMAT_R8_UNORM;
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(!harnessDriver->surface_configure(surface, &configuration, &error) && error.status == BTRC_GPU_UNSUPPORTED,
		"a layer cannot present R8");
	BtrcGpuSurfaceSource foreign = {.kind = BTRC_GPU_SURFACE_WAYLAND, .first = (__bridge void*)layer};
	memset(&error, 0, sizeof error);
	HARNESS_CHECK(harnessDriver->surface_create(harnessDevice, &foreign, &error) == NULL && error.status == BTRC_GPU_UNSUPPORTED,
		"Metal presents to a CAMetalLayer only");
	harnessDriver->buffer_destroy(readback);
	harnessDriver->surface_destroy(surface);
}

int main(int argc, char** argv) {
	static const HarnessCase cases[] = {
		{"instanced_draw", caseInstanced},
		{"indexed_draw", caseIndexed},
		{"indirect_draw", caseIndirect},
		{"multisample_resolve", caseMultisample},
		{"color_targets_and_depth", caseTargetsAndDepth},
		{"stencil_and_blend", caseStencil},
		{"viewport_and_scissor", caseViewport},
		{"mipmaps", caseMipmaps},
		{"texture_copies", caseTextureCopies},
		{"surface", caseSurface},
	};
	@autoreleasepool {
		return harnessMain(argc, argv, cases, sizeof cases / sizeof cases[0]);
	}
}
