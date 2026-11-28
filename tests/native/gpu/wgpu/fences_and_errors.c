/* Waiting and failing through the wgpu backend: a fence polled with a zero
 * timeout reports PENDING or SIGNALED and never an error, a bounded wait
 * signals, a second thread may wait while the first keeps using the device,
 * and a WGSL payload wgpu refuses fails the dispatch with wgpu's message. */
#include "wgpu_test.h"

#ifndef _WIN32
#include <pthread.h>
#endif

#define ELEMENTS 4096u

/* Enough arithmetic per element that the batch is usually still running
 * when the first poll happens. */
static const char churn__gpu__wgsl[] =
    "struct Uniforms { btrc_dispatch: vec4u, rounds: u32 }\n"
    "@group(0) @binding(0) var<storage, read> uniforms: Uniforms;\n"
    "@group(0) @binding(1) var<storage, read_write> values: array<u32>;\n"
    "@compute @workgroup_size(64) fn btrc_churn(@builtin(global_invocation_id) id: vec3u) {\n"
    "    if (id.x >= uniforms.btrc_dispatch.x) { return; }\n"
    "    var value = id.x;\n"
    "    for (var round = 0u; round < uniforms.rounds; round = round + 1u) {\n"
    "        value = value * 1664525u + 1013904223u;\n"
    "    }\n"
    "    values[id.x] = value;\n"
    "}\n";

static const char broken__gpu__wgsl[] =
    "@compute @workgroup_size(64) fn btrc_broken(@builtin(global_invocation_id) id: vec3u) {\n"
    "    this is not WGSL;\n"
    "}\n";

static const BtrcGpuShaderPayload churn__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, churn__gpu__wgsl, sizeof churn__gpu__wgsl, "btrc_churn"},
};
static const BtrcGpuShaderPayload broken__gpu__payloads[] = {
    {BTRC_GPU_PAYLOAD_WGSL, 0u, broken__gpu__wgsl, sizeof broken__gpu__wgsl, "btrc_broken"},
};

static const BtrcGpuBindingDescriptor churn__gpu__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"values", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 4u},
};

static const BtrcGpuShaderDescriptor churn__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "churn",
    .payloads = churn__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = 0u,
    .bindings = churn__gpu__bindings,
    .bindingCount = 2u,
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

static const BtrcGpuShaderDescriptor broken__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "broken",
    .payloads = broken__gpu__payloads,
    .payloadCount = 1u,
    .requiredFeatures = 0u,
    .bindings = churn__gpu__bindings,
    .bindingCount = 2u,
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

struct churn__gpu__GpuUniforms {
    uint32_t btrc_dispatch[4];
    uint32_t rounds;
    uint32_t padding[3];
};
_Static_assert(sizeof(struct churn__gpu__GpuUniforms) == 32, "btrc GPU layout: churn__gpu__GpuUniforms size");

static uint32_t churned(uint32_t index, uint32_t rounds) {
    uint32_t value = index;
    for (uint32_t round = 0; round < rounds; round++) {
        value = value * 1664525u + 1013904223u;
    }
    return value;
}

static bool dispatch(BtrcGpuBatch* batch, const BtrcGpuShaderDescriptor* shader, BtrcGpuBuffer* values, uint32_t rounds, BtrcGpuError* error) {
    struct churn__gpu__GpuUniforms uniforms;
    memset(&uniforms, 0, sizeof(uniforms));
    uniforms.rounds = rounds;
    BtrcGpuBoundResource resource;
    memset(&resource, 0, sizeof(resource));
    resource.slot = 1u;
    resource.stage = BTRC_GPU_STAGE_COMPUTE;
    resource.buffer = values;
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof(arguments));
    arguments.shaders[0] = shader;
    arguments.uniforms[0] = &uniforms;
    arguments.resources = &resource;
    arguments.resourceCount = 1u;
    return btrc_gpu_batch_dispatch_elements(batch, &arguments, ELEMENTS, error);
}

#ifndef _WIN32
typedef struct Waiter {
    BtrcGpuFence* fence;
    BtrcGpuFenceState state;
    BtrcGpuError error;
} Waiter;

static void* wait_elsewhere(void* context) {
    Waiter* waiter = (Waiter*)context;
    waiter->state = btrc_gpu_fence_wait(waiter->fence, WGPU_TEST_WAIT, &waiter->error);
    return NULL;
}
#endif

int main(void) {
    BtrcGpuDevice* device = wgpu_test_open();
    BtrcGpuError error;
    memset(&error, 0, sizeof(error));
    const uint64_t bytes = (uint64_t)ELEMENTS * sizeof(uint32_t);
    const uint32_t rounds = 20000u;
    BtrcGpuBuffer* values = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "values");
    const uint32_t* host = (const uint32_t*)btrc_gpu_buffer_contents(values);

    BtrcGpuBatch* batch = wgpu_test_batch(device);
    CHECK_OK(dispatch(batch, &churn__gpu, values, rounds, &error), error, "a long kernel is recorded");
    BtrcGpuFence* fence = btrc_gpu_batch_submit(batch, &error);
    CHECK_OK(fence != NULL, error, "the batch is submitted");

    BtrcGpuError untouched;
    memset(&untouched, 0x5A, sizeof(untouched));
    BtrcGpuError before = untouched;
    BtrcGpuFenceState polled = btrc_gpu_fence_wait(fence, 0, &untouched);
    printf("first poll: %s\n", polled == BTRC_GPU_FENCE_PENDING ? "PENDING" : "SIGNALED");
    CHECK(polled == BTRC_GPU_FENCE_PENDING || polled == BTRC_GPU_FENCE_SIGNALED, "a zero timeout polls: PENDING or SIGNALED");
    CHECK(memcmp(&untouched, &before, sizeof(untouched)) == 0, "a poll that does not fail leaves the error record untouched");
    BtrcGpuFenceState shortWait = btrc_gpu_fence_wait(fence, UINT64_C(1000), &untouched);
    CHECK((shortWait == BTRC_GPU_FENCE_PENDING || shortWait == BTRC_GPU_FENCE_SIGNALED) && memcmp(&untouched, &before, sizeof(untouched)) == 0, "a wait that runs out of time is not a failure");

    BtrcGpuFenceState waited = btrc_gpu_fence_wait(fence, WGPU_TEST_WAIT, &error);
    CHECK_OK(waited == BTRC_GPU_FENCE_SIGNALED, error, "a bounded wait reaches SIGNALED");
    CHECK(btrc_gpu_fence_state(fence) == BTRC_GPU_FENCE_SIGNALED && btrc_gpu_fence_wait(fence, 0, &error) == BTRC_GPU_FENCE_SIGNALED, "a signaled fence stays signaled");
    btrc_gpu_fence_destroy(fence);
    CHECK(host[0] == churned(0u, rounds) && host[ELEMENTS - 1u] == churned(ELEMENTS - 1u, rounds), "the long kernel's result is visible once the fence has signaled");
    CHECK_OK(btrc_gpu_device_wait_idle(device, 0, &error), error, "an idle device answers a zero-timeout wait");

#ifndef _WIN32
    /* Fence waits are legal on any thread: one thread waits on the first
     * batch while this one records, submits and waits on a second. */
    BtrcGpuBuffer* other = wgpu_test_buffer(device, bytes, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "other values");
    batch = wgpu_test_batch(device);
    CHECK_OK(dispatch(batch, &churn__gpu, values, rounds + 1u, &error), error, "a batch for another thread's wait is recorded");
    Waiter waiter;
    memset(&waiter, 0, sizeof(waiter));
    waiter.fence = btrc_gpu_batch_submit(batch, &error);
    CHECK_OK(waiter.fence != NULL, error, "the first of two batches is submitted");
    pthread_t thread;
    CHECK(pthread_create(&thread, NULL, wait_elsewhere, &waiter) == 0, "a second thread starts waiting");
    batch = wgpu_test_batch(device);
    CHECK_OK(dispatch(batch, &churn__gpu, other, 7u, &error), error, "the device is used while another thread waits");
    wgpu_test_run(batch, "the second of two batches completes");
    pthread_join(thread, NULL);
    CHECK_OK(waiter.state == BTRC_GPU_FENCE_SIGNALED, waiter.error, "the other thread's wait reaches SIGNALED");
    btrc_gpu_fence_destroy(waiter.fence);
    CHECK(host[5] == churned(5u, rounds + 1u), "the batch another thread waited on wrote its result");
    CHECK(((const uint32_t*)btrc_gpu_buffer_contents(other))[5] == churned(5u, 7u), "the batch this thread waited on wrote its result");
    btrc_gpu_buffer_destroy(other);
#endif

    /* A payload wgpu cannot compile fails the dispatch that first needs it,
     * with wgpu's diagnosis, and leaves the batch and the device usable. */
    batch = wgpu_test_batch(device);
    memset(&error, 0, sizeof(error));
    bool recorded = dispatch(batch, &broken__gpu, values, 1u, &error);
    printf("rejected: [%d] %.100s\n", (int)error.status, error.message);
    CHECK(!recorded && error.status == BTRC_GPU_SHADER_REJECTED, "a WGSL payload wgpu refuses is BTRC_GPU_SHADER_REJECTED");
    CHECK(strstr(error.message, "broken") != NULL, "the rejection names the shader");
    memset(&error, 0, sizeof(error));
    CHECK_OK(dispatch(batch, &churn__gpu, values, 3u, &error), error, "the batch still records after a rejected shader");
    wgpu_test_run(batch, "the batch still completes after a rejected shader");
    CHECK(host[9] == churned(9u, 3u), "the device still computes after a rejected shader");

    /* A batch that is begun and discarded submits nothing. */
    batch = wgpu_test_batch(device);
    CHECK_OK(dispatch(batch, &churn__gpu, values, 99u, &error), error, "a batch to discard is recorded");
    btrc_gpu_batch_discard(batch);
    CHECK_OK(btrc_gpu_device_wait_idle(device, WGPU_TEST_WAIT, &error), error, "the device is idle after a discard");
    CHECK(host[9] == churned(9u, 3u), "a discarded batch wrote nothing");

    btrc_gpu_buffer_destroy(values);
    btrc_gpu_device_close(device);
    printf("PASS: fences_and_errors\n");
    return 0;
}
