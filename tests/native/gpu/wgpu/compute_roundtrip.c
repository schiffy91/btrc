/* A compute kernel over ElementIndex through the wgpu backend: a uniform
 * block (dispatch header, one buffer length word, one float), a ReadBuffer
 * and a ReadWriteBuffer. Run once on SHARED storage, read through
 * buffer_contents after the fence, and once on DEVICE storage with an
 * UPLOAD buffer in and a READBACK buffer out. The descriptor records are
 * written as docs/design/gpu-native.md, section 4.3, lays them out. */
#include "wgpu_test.h"

#define ELEMENTS 1000u /* not a multiple of the workgroup size */

static const char scale__gpu__wgsl[] =
    "struct Uniforms { btrc_dispatch: vec4u, btrc_length_source: u32, factor: f32 }\n"
    "@id(0) override offsetBits: u32 = 0u;\n"
    "@group(0) @binding(0) var<storage, read> uniforms: Uniforms;\n"
    "@group(0) @binding(1) var<storage, read> source: array<f32>;\n"
    "@group(0) @binding(2) var<storage, read_write> result: array<f32>;\n"
    "@compute @workgroup_size(64) fn btrc_scale(@builtin(global_invocation_id) id: vec3u) {\n"
    "    let index = id.x;\n"
    "    if (index >= uniforms.btrc_dispatch.x) { return; }\n"
    "    result[index] = source[index] * (uniforms.factor + bitcast<f32>(offsetBits)) + f32(uniforms.btrc_length_source);\n"
    "}\n";

static const BtrcGpuShaderPayload scale__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, scale__gpu__wgsl, sizeof scale__gpu__wgsl, "btrc_scale"},
};

static const BtrcGpuBindingDescriptor scale__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"source", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, 16u, 4u},
    {"result", 2u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 4u},
};

static const uint32_t scaleTypes[] = {BTRC_GPU_SPECIALIZE_F32};

static const BtrcGpuShaderDescriptor scale__gpu = {
    .specializationCount = 1u,
    .specializationTypes = scaleTypes,
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "scale",
    .payloads = scale__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = 0u,
    .bindings = scale__gpu__bindings,
    .bindingCount = 3u,
    .uniformSize = 32u,
    .dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS,
    .workgroupSize = {64u, 1u, 1u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0u,
    .colorTargetCount = 0u,
    .reserved = 0u,
};

struct scale__gpu__GpuUniforms {
    uint32_t btrc_dispatch[4];
    uint32_t btrc_length_source;
    float factor;
    uint32_t padding[2];
};
_Static_assert(sizeof(struct scale__gpu__GpuUniforms) == 32, "btrc GPU layout: scale__gpu__GpuUniforms size");

static void dispatch_scale(BtrcGpuBatch* batch, BtrcGpuBuffer* source, BtrcGpuBuffer* result, float factor, float offset, const char* name) {
    struct scale__gpu__GpuUniforms uniforms;
    memset(&uniforms, 0, sizeof(uniforms));
    uniforms.factor = factor;
    BtrcGpuBoundResource resources[2];
    memset(resources, 0, sizeof(resources));
    resources[0].slot = 1u;
    resources[0].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[0].buffer = source;
    resources[1].slot = 2u;
    resources[1].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[1].buffer = result;
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof(arguments));
    uint64_t offsetBits = btrc_gpu_specialization_f32(offset);
    arguments.specializationCount[0] = 1u;
    arguments.specializationValues[0] = &offsetBits;
    arguments.shaders[0] = &scale__gpu;
    arguments.uniforms[0] = &uniforms;
    arguments.resources = resources;
    arguments.resourceCount = 2u;
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    CHECK_OK(btrc_gpu_batch_dispatch_elements(batch, &arguments, ELEMENTS, &error), error, name);
}

static bool results_match(const float* result, float factor) {
    for (uint32_t index = 0; index < ELEMENTS; index++) {
        float expected = (float)index * 0.5f * factor + (float)ELEMENTS;
        if (result[index] != expected) {
            fprintf(stderr, "element %u is %f, expected %f\n", (unsigned)index, (double)result[index], (double)expected);
            return false;
        }
    }
    return true;
}

int main(void) {
    BtrcGpuDevice* device = wgpu_test_open();
    const uint64_t bytes = (uint64_t)ELEMENTS * sizeof(float);
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));

    /* SHARED: the host writes the mirror, tells the driver, and reads the
     * kernel's output from the mirror once the fence has signaled. */
    BtrcGpuBuffer* source = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "source");
    BtrcGpuBuffer* result = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "result");
    float* sourceBytes = (float*)btrc_gpu_buffer_contents(source);
    float* resultBytes = (float*)btrc_gpu_buffer_contents(result);
    CHECK(sourceBytes != NULL && resultBytes != NULL, "SHARED buffers have a host address");
    CHECK(btrc_gpu_buffer_storage(source) == BTRC_GPU_STORAGE_SHARED && btrc_gpu_buffer_size(source) == bytes, "the front reports the buffer's storage and size");
    for (uint32_t index = 0; index < ELEMENTS; index++) {
        sourceBytes[index] = (float)index * 0.5f;
    }
    btrc_gpu_buffer_did_modify(source, 0, bytes);
    BtrcGpuBatch* batch = wgpu_test_batch(device);
    dispatch_scale(batch, source, result, 2.5f, 0.5f, "a dispatch over SHARED buffers is recorded");
    wgpu_test_run(batch, "the SHARED batch completes");
    CHECK(resultBytes == (float*)btrc_gpu_buffer_contents(result), "a buffer's host address is stable");
    CHECK(results_match(resultBytes, 3.0f), "the kernel's writes reach the SHARED buffer's host bytes");

    /* The same buffers again: a host write after the first batch is seen by
     * the second, and the pipeline comes from the front's cache. */
    for (uint32_t index = 0; index < ELEMENTS; index++) {
        sourceBytes[index] = (float)index * 0.5f;
    }
    btrc_gpu_buffer_did_modify(source, 0, bytes);
    batch = wgpu_test_batch(device);
    dispatch_scale(batch, source, result, -2.5f, 0.5f, "a second dispatch reuses the pipeline");
    wgpu_test_run(batch, "the second SHARED batch completes");
    CHECK(results_match(resultBytes, -2.0f), "the second batch's writes replace the first's");

    /* DEVICE: bytes go in through an UPLOAD buffer and out through a
     * READBACK buffer, both by copies inside the batch. */
    BtrcGpuBuffer* upload = wgpu_test_buffer(device, bytes, 0u, BTRC_GPU_STORAGE_UPLOAD, "upload");
    BtrcGpuBuffer* deviceSource = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_DEVICE, "device source");
    BtrcGpuBuffer* deviceResult = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE, BTRC_GPU_STORAGE_DEVICE, "device result");
    BtrcGpuBuffer* readback = wgpu_test_buffer(device, bytes, 0u, BTRC_GPU_STORAGE_READBACK, "readback");
    CHECK(btrc_gpu_buffer_contents(deviceSource) == NULL, "a DEVICE buffer has no host address");
    float* uploadBytes = (float*)btrc_gpu_buffer_contents(upload);
    float* readbackBytes = (float*)btrc_gpu_buffer_contents(readback);
    CHECK(uploadBytes != NULL && readbackBytes != NULL, "UPLOAD and READBACK buffers have a host address");
    for (uint32_t index = 0; index < ELEMENTS; index++) {
        uploadBytes[index] = (float)index * 0.5f;
    }
    btrc_gpu_buffer_did_modify(upload, 0, bytes);
    batch = wgpu_test_batch(device);
    CHECK_OK(btrc_gpu_batch_copy_buffer(batch, upload, 0, deviceSource, 0, bytes, &error), error, "an UPLOAD buffer is copied to DEVICE storage");
    dispatch_scale(batch, deviceSource, deviceResult, 1.25f, -1.0f, "a dispatch over DEVICE buffers is recorded");
    CHECK_OK(btrc_gpu_batch_copy_buffer(batch, deviceResult, 0, readback, 0, bytes, &error), error, "DEVICE storage is copied to a READBACK buffer");
    wgpu_test_run(batch, "the DEVICE batch completes");
    CHECK(results_match(readbackBytes, 0.25f), "the kernel's writes reach the READBACK buffer's host bytes");

    /* A range copy into the middle of a READBACK buffer leaves the rest. */
    readbackBytes[0] = -1.0f;
    batch = wgpu_test_batch(device);
    CHECK_OK(btrc_gpu_batch_copy_buffer(batch, deviceResult, 40, readback, 80, 16, &error), error, "a byte range is copied to a READBACK buffer");
    wgpu_test_run(batch, "the range batch completes");
    CHECK(readbackBytes[0] == -1.0f && readbackBytes[20] == readbackBytes[10] && readbackBytes[24] == (float)24 * 0.5f * 0.25f + (float)ELEMENTS, "a range copy writes only its range of the READBACK buffer");

    btrc_gpu_buffer_destroy(readback);
    btrc_gpu_buffer_destroy(deviceResult);
    btrc_gpu_buffer_destroy(deviceSource);
    btrc_gpu_buffer_destroy(upload);
    btrc_gpu_buffer_destroy(result);
    btrc_gpu_buffer_destroy(source);
    CHECK_OK(btrc_gpu_device_wait_idle(device, WGPU_TEST_WAIT, &error), error, "the device becomes idle");
    btrc_gpu_device_close(device);
    printf("PASS: compute_roundtrip\n");
    return 0;
}
