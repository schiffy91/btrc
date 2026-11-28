/* The compute members of the CUDA driver on one device: buffers of every
 * storage mode, copies, a kernel dispatch, SHARED synchronization, pipeline
 * errors and the members a CUDA device refuses. */
#define _POSIX_C_SOURCE 200809L

#include "harness.h"

#define COUNT 1000u
#define BYTES ((uint64_t)COUNT * 4u)

static void uploadDispatchReadback(BtrcGpuDevice* device, BtrcGpuPipeline* add) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuBuffer* upload = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_UPLOAD);
    BtrcGpuBuffer* input = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* output = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* readback = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_READBACK);
    CHECK(cuda->buffer_contents(input) == NULL);
    float* source = (float*)cuda->buffer_contents(upload);
    const float* result = (const float*)cuda->buffer_contents(readback);
    CHECK(source != NULL && result != NULL);
    for (uint32_t index = 0; index < COUNT; index++) { source[index] = (float)index * 0.25f; }
    cuda->buffer_did_modify(upload, 0u, BYTES);

    BtrcGpuBatch* batch = harnessBatch(device);
    harnessCopy(batch, upload, input, BYTES);
    harnessAdd(batch, add, input, output, 0u, COUNT, 1.5f);
    harnessCopy(batch, output, readback, BYTES);
    harnessRun(batch);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == (float)index * 0.25f + 1.5f); }

    /* A bound offset moves where the kernel writes; the rest keeps its bytes. */
    batch = harnessBatch(device);
    harnessAdd(batch, add, input, output, 400u, 100u, -1.0f);
    harnessCopy(batch, output, readback, BYTES);
    harnessRun(batch);
    for (uint32_t index = 0; index < COUNT; index++) {
        float expected = index >= 100u && index < 200u ? (float)(index - 100u) * 0.25f - 1.0f : (float)index * 0.25f + 1.5f;
        CHECK(result[index] == expected);
    }
    cuda->buffer_destroy(upload);
    cuda->buffer_destroy(input);
    cuda->buffer_destroy(output);
    cuda->buffer_destroy(readback);
}

static void freshBuffersReadZero(BtrcGpuDevice* device) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuBuffer* fresh = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* readback = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBuffer* shared = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_SHARED);
    const unsigned char* bytes = (const unsigned char*)cuda->buffer_contents(readback);
    const unsigned char* sharedBytes = (const unsigned char*)cuda->buffer_contents(shared);
    for (uint64_t index = 0; index < BYTES; index++) { CHECK(bytes[index] == 0u && sharedBytes[index] == 0u); }
    memset(cuda->buffer_contents(readback), 0xFF, (size_t)BYTES);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessCopy(batch, fresh, readback, BYTES);
    harnessRun(batch);
    for (uint64_t index = 0; index < BYTES; index++) { CHECK(bytes[index] == 0u); }
    cuda->buffer_destroy(fresh);
    cuda->buffer_destroy(readback);
    cuda->buffer_destroy(shared);
}

static void sharedBuffersSynchronize(BtrcGpuDevice* device, BtrcGpuPipeline* add) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuBuffer* input = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* output = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_SHARED);
    float* source = (float*)cuda->buffer_contents(input);
    const float* result = (const float*)cuda->buffer_contents(output);
    for (uint32_t index = 0; index < COUNT; index++) { source[index] = (float)index; }
    cuda->buffer_did_modify(input, 0u, BYTES);

    /* Host writes made before the submit are visible to the batch, and the
     * kernel's writes are visible to the host once the fence signals. */
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessAdd(batch, add, input, output, 0u, COUNT, 2.0f);
    harnessRun(batch);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == (float)index + 2.0f); }

    /* Only the range the host names is uploaded again. */
    source[10] = 1000.0f;
    source[20] = 2000.0f;
    cuda->buffer_did_modify(input, 40u, 4u);
    batch = harnessBatch(device);
    harnessAdd(batch, add, input, output, 0u, COUNT, 2.0f);
    harnessRun(batch);
    CHECK(result[10] == 1002.0f);
    CHECK(result[20] == 22.0f);

    /* A SHARED buffer is a copy destination and source like any other. */
    BtrcGpuBuffer* copy = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_SHARED);
    batch = harnessBatch(device);
    harnessCopy(batch, output, copy, BYTES);
    harnessRun(batch);
    CHECK(memcmp(cuda->buffer_contents(copy), result, (size_t)BYTES) == 0);
    cuda->buffer_destroy(copy);
    cuda->buffer_destroy(input);
    cuda->buffer_destroy(output);
}

static void stagingBuffersBindToKernels(BtrcGpuDevice* device, BtrcGpuPipeline* add) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuBuffer* upload = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_UPLOAD);
    BtrcGpuBuffer* readback = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBuffer* second = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_READBACK);
    float* source = (float*)cuda->buffer_contents(upload);
    for (uint32_t index = 0; index < COUNT; index++) { source[index] = 3.0f; }
    cuda->buffer_did_modify(upload, 0u, BYTES);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessAdd(batch, add, upload, readback, 0u, COUNT, 4.0f);
    /* Host memory to host memory goes through the device. */
    harnessCopy(batch, upload, second, BYTES);
    harnessRun(batch);
    const float* result = (const float*)cuda->buffer_contents(readback);
    const float* copied = (const float*)cuda->buffer_contents(second);
    for (uint32_t index = 0; index < COUNT; index++) { CHECK(result[index] == 7.0f && copied[index] == 3.0f); }
    cuda->buffer_destroy(upload);
    cuda->buffer_destroy(readback);
    cuda->buffer_destroy(second);
}

static void discardedBatchesRunNothing(BtrcGpuDevice* device, BtrcGpuPipeline* add) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuBuffer* input = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBuffer* output = harnessBuffer(device, BYTES, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuCudaStatistics before;
    BtrcGpuCudaStatistics after;
    btrc_gpu_cuda_device_statistics(device, &before);
    BtrcGpuBatch* batch = harnessBatch(device);
    harnessAdd(batch, add, input, output, 0u, COUNT, 5.0f);
    cuda->batch_discard(batch);
    /* The batch held its buffers; destroying them now must still be clean. */
    cuda->buffer_destroy(input);
    cuda->buffer_destroy(output);
    BtrcGpuError error;
    CHECK_CALL(cuda->device_wait_idle(device, 120u * HARNESS_SECOND, &error), error);
    btrc_gpu_cuda_device_statistics(device, &after);
    CHECK(after.kernelLaunches == before.kernelLaunches);
}

static void refusals(BtrcGpuDevice* device, BtrcGpuPipeline* add) {
    const BtrcGpuDriver* cuda = harnessDriver();
    BtrcGpuError error;
    memset(&error, 0, sizeof error);
    CHECK(cuda->compute_pipeline_create(device, &harnessBrokenShader, &error) == NULL);
    CHECK(error.status == BTRC_GPU_SHADER_REJECTED);
    CHECK(strstr(error.message, "testBroken") != NULL);
    CHECK(strstr(error.message, "CUDA_ERROR_") != NULL);

    BtrcGpuBufferDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.size = 4096u;
    descriptor.usage = BTRC_GPU_BUFFER_STORAGE;
    descriptor.storage = BTRC_GPU_STORAGE_SHARED;
    static char bytes[4096];
    memset(&error, 0, sizeof error);
    CHECK(cuda->buffer_wrap_host(device, &descriptor, bytes, NULL, NULL, &error) == NULL);
    CHECK(error.status == BTRC_GPU_UNSUPPORTED);

    BtrcGpuBuffer* indirect = harnessBuffer(device, 64u, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBatch* batch = harnessBatch(device);
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof arguments);
    memset(&error, 0, sizeof error);
    CHECK(!cuda->batch_dispatch_indirect(batch, add, &arguments, indirect, 0u, &error));
    CHECK(error.status == BTRC_GPU_UNSUPPORTED);

    /* A workgroup count past the grid limit of its dimension names the shader. */
    HarnessUniforms uniforms;
    memset(&uniforms, 0, sizeof uniforms);
    arguments.shaders[0] = &harnessAddShader;
    arguments.uniforms[0] = &uniforms;
    memset(&error, 0, sizeof error);
    CHECK(!cuda->batch_dispatch(batch, add, &arguments, 1u, 70000u, 1u, &error));
    CHECK(error.status == BTRC_GPU_INVALID_ARGUMENT);
    CHECK(strstr(error.message, "testAdd") != NULL);
    cuda->batch_discard(batch);
    cuda->buffer_destroy(indirect);
}

int main(void) {
    const BtrcGpuDriver* cuda = harnessDriver();
    CHECK(strcmp(cuda->name, "cuda") == 0);
    BtrcGpuDevice* device = harnessOpen(0);
    CHECK(btrc_gpu_cuda_is_device(device));
    CHECK(!btrc_gpu_cuda_is_device((const BtrcGpuDevice*)(const void*)cuda));

    BtrcGpuDeviceInfo info;
    cuda->device_info(device, &info);
    uint32_t expected = BTRC_GPU_FEATURE_FLOAT16 | BTRC_GPU_FEATURE_BFLOAT16 | BTRC_GPU_FEATURE_INT64 | BTRC_GPU_FEATURE_STORAGE_8BIT |
                        BTRC_GPU_FEATURE_STORAGE_16BIT;
    CHECK(info.backend == BTRC_GPU_BACKEND_CUDA);
    CHECK((info.features & expected) == expected);
    CHECK((info.features & (BTRC_GPU_FEATURE_RENDER | BTRC_GPU_FEATURE_HOST_NO_COPY | BTRC_GPU_FEATURE_UNIFIED_MEMORY | BTRC_GPU_FEATURE_INDIRECT)) == 0u);
    CHECK(info.name[0] != '\0');
    CHECK(info.totalMemory > 0u && info.maxBufferSize == info.totalMemory);
    CHECK(info.maxWorkgroupTotal >= 512u && info.maxWorkgroupsPerDimension >= 65535u);
    CHECK(info.maxUniformBlockSize >= 1024u && info.maxUniformBlockSize % 16u == 0u);
    CHECK(info.maxTextureDimension2D == 0u);

    BtrcGpuPipeline* add = harnessPipeline(device, &harnessAddShader);
    uploadDispatchReadback(device, add);
    freshBuffersReadZero(device);
    sharedBuffersSynchronize(device, add);
    stagingBuffersBindToKernels(device, add);
    discardedBatchesRunNothing(device, add);
    refusals(device, add);
    cuda->pipeline_destroy(add);

    BtrcGpuCudaStatistics statistics;
    btrc_gpu_cuda_device_statistics(device, &statistics);
    CHECK(statistics.pendingSubmissions == 0u);
    cuda->device_close(device);
    CHECK(!btrc_gpu_cuda_is_device(device));
    printf("PASS compute members\n");
    return 0;
}
