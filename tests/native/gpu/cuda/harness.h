/* Shared by the native tests of the CUDA backend.
 *
 * Each test is one program that drives `btrc_gpu_cuda_driver()` directly, the
 * way the driver front would: it writes the dispatch header itself and passes
 * workgroup counts. A test exits with HARNESS_SKIP when the machine has no
 * CUDA device, and its Python driver turns that into the named skip.
 *
 * The same programs run against tests/native/gpu/cuda/fake_cuda.c, which
 * recognises the kernels below by entry name and does what their PTX does.
 */
#ifndef BTRC_TEST_GPU_CUDA_HARNESS_H
#define BTRC_TEST_GPU_CUDA_HARNESS_H

#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif

#include "CudaBackend.h"

#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define HARNESS_SKIP 77
#define HARNESS_SECOND 1000000000ull

#define CHECK(condition)                                                                  \
    do {                                                                                  \
        if (!(condition)) {                                                               \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            exit(1);                                                                      \
        }                                                                                 \
    } while (0)

/* A check on a driver call that fills `error` when it fails. */
#define CHECK_CALL(condition, error)                                                                            \
    do {                                                                                                        \
        if (!(condition)) {                                                                                     \
            fprintf(stderr, "%s:%d: %s failed: %s\n", __FILE__, __LINE__, #condition, (error).message);         \
            exit(1);                                                                                            \
        }                                                                                                       \
    } while (0)

/* output[i] = input[i] + bias, for i below the dispatched count. */
static const char harnessAddPtx[] =
    "//\n"
    "// btrc CUDA driver test kernel: output[i] = input[i] + bias\n"
    "//\n"
    ".version 7.0\n"
    ".target sm_60\n"
    ".address_size 64\n"
    "\n"
    ".visible .entry btrc_test_add(\n"
    "    .param .align 16 .b8 uniforms[32],\n"
    "    .param .u64 input,\n"
    "    .param .u64 output\n"
    ")\n"
    "{\n"
    "    .reg .pred %p<2>;\n"
    "    .reg .b32 %r<6>;\n"
    "    .reg .f32 %f<4>;\n"
    "    .reg .b64 %rd<6>;\n"
    "\n"
    "    mov.u32 %r1, %ctaid.x;\n"
    "    mov.u32 %r2, %ntid.x;\n"
    "    mov.u32 %r3, %tid.x;\n"
    "    mad.lo.u32 %r4, %r1, %r2, %r3;\n"
    "    ld.param.u32 %r5, [uniforms];\n"
    "    setp.ge.u32 %p1, %r4, %r5;\n"
    "    @%p1 bra DONE;\n"
    "    ld.param.f32 %f1, [uniforms+16];\n"
    "    ld.param.u64 %rd1, [input];\n"
    "    ld.param.u64 %rd2, [output];\n"
    "    cvt.u64.u32 %rd3, %r4;\n"
    "    shl.b64 %rd3, %rd3, 2;\n"
    "    add.u64 %rd4, %rd1, %rd3;\n"
    "    add.u64 %rd5, %rd2, %rd3;\n"
    "    ld.global.f32 %f2, [%rd4];\n"
    "    add.rn.f32 %f3, %f2, %f1;\n"
    "    st.global.f32 [%rd5], %f3;\n"
    "DONE:\n"
    "    ret;\n"
    "}\n";

/* output[i] = the value i after `iterations` steps of
 * value = value * 1664525 + 1013904223: a kernel that takes as long as the
 * test asks. */
static const char harnessSpinPtx[] =
    "//\n"
    "// btrc CUDA driver test kernel: a loop of a chosen length\n"
    "//\n"
    ".version 7.0\n"
    ".target sm_60\n"
    ".address_size 64\n"
    "\n"
    ".visible .entry btrc_test_spin(\n"
    "    .param .align 16 .b8 uniforms[32],\n"
    "    .param .u64 output\n"
    ")\n"
    "{\n"
    "    .reg .pred %p<3>;\n"
    "    .reg .b32 %r<8>;\n"
    "    .reg .b64 %rd<4>;\n"
    "\n"
    "    mov.u32 %r1, %ctaid.x;\n"
    "    mov.u32 %r2, %ntid.x;\n"
    "    mov.u32 %r3, %tid.x;\n"
    "    mad.lo.u32 %r4, %r1, %r2, %r3;\n"
    "    ld.param.u32 %r5, [uniforms];\n"
    "    setp.ge.u32 %p1, %r4, %r5;\n"
    "    @%p1 bra DONE;\n"
    "    ld.param.u32 %r6, [uniforms+16];\n"
    "    mov.u32 %r7, %r4;\n"
    "    setp.eq.u32 %p2, %r6, 0;\n"
    "    @%p2 bra STORE;\n"
    "LOOP:\n"
    "    mul.lo.u32 %r7, %r7, 1664525;\n"
    "    add.u32 %r7, %r7, 1013904223;\n"
    "    sub.u32 %r6, %r6, 1;\n"
    "    setp.ne.u32 %p2, %r6, 0;\n"
    "    @%p2 bra LOOP;\n"
    "STORE:\n"
    "    ld.param.u64 %rd1, [output];\n"
    "    cvt.u64.u32 %rd2, %r4;\n"
    "    shl.b64 %rd2, %rd2, 2;\n"
    "    add.u64 %rd3, %rd1, %rd2;\n"
    "    st.global.u32 [%rd3], %r7;\n"
    "DONE:\n"
    "    ret;\n"
    "}\n";

/* Stores through a null pointer. Only the stand-in library runs it. */
static const char harnessFaultPtx[] =
    ".version 7.0\n"
    ".target sm_60\n"
    ".address_size 64\n"
    "\n"
    ".visible .entry btrc_test_fault(\n"
    "    .param .align 16 .b8 uniforms[32],\n"
    "    .param .u64 output\n"
    ")\n"
    "{\n"
    "    .reg .b32 %r<2>;\n"
    "    .reg .b64 %rd<2>;\n"
    "\n"
    "    mov.u64 %rd1, 0;\n"
    "    mov.u32 %r1, 1;\n"
    "    st.global.u32 [%rd1], %r1;\n"
    "    ret;\n"
    "}\n";

static const char harnessBrokenPtx[] = "this text is not PTX\n";

/* The uniform block of every test kernel: the dispatch header, then one word. */
typedef struct HarnessUniforms {
    uint32_t dispatch[4];
    union {
        float bias;
        uint32_t iterations;
    } value;
    uint32_t padding[3];
} HarnessUniforms;

_Static_assert(sizeof(HarnessUniforms) == 32, "the test kernels declare a 32-byte uniform block");

static const BtrcGpuBindingDescriptor harnessAddBindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"input", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 4u},
    {"output", 2u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 4u},
};

static const BtrcGpuBindingDescriptor harnessOutputBindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"output", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 4u},
};

static const BtrcGpuShaderPayload harnessAddPayloads[] = {{BTRC_GPU_PAYLOAD_PTX, 0u, harnessAddPtx, sizeof harnessAddPtx, "btrc_test_add"}};
static const BtrcGpuShaderPayload harnessSpinPayloads[] = {{BTRC_GPU_PAYLOAD_PTX, 0u, harnessSpinPtx, sizeof harnessSpinPtx, "btrc_test_spin"}};
static const BtrcGpuShaderPayload harnessFaultPayloads[] = {
    {BTRC_GPU_PAYLOAD_PTX, 0u, harnessFaultPtx, sizeof harnessFaultPtx, "btrc_test_fault"}};
static const BtrcGpuShaderPayload harnessBrokenPayloads[] = {
    {BTRC_GPU_PAYLOAD_PTX, 0u, harnessBrokenPtx, sizeof harnessBrokenPtx, "btrc_test_add"}};

#define HARNESS_SHADER(shaderName, shaderPayloads, shaderBindings, shaderBindingCount) \
    {                                                                                  \
        .abi = BTRC_GPU_DRIVER_ABI,                                                    \
        .stage = BTRC_GPU_STAGE_COMPUTE,                                               \
        .name = shaderName,                                                            \
        .payloads = shaderPayloads,                                                    \
        .payloadCount = 1u,                                                            \
        .requiredFeatures = 0u,                                                        \
        .bindings = shaderBindings,                                                    \
        .bindingCount = shaderBindingCount,                                            \
        .uniformSize = 32u,                                                            \
        .dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS,                                   \
        .workgroupSize = {64u, 1u, 1u},                                                \
        .attributes = NULL,                                                            \
        .attributeCount = 0u,                                                          \
        .vertexBufferCount = 0u,                                                       \
        .vertexBuffers = NULL,                                                         \
        .interfaceHash = 0u,                                                           \
        .colorTargetCount = 0u,                                                        \
        .reserved = 0u,                                                                \
    }

static const BtrcGpuShaderDescriptor harnessAddShader = HARNESS_SHADER("testAdd", harnessAddPayloads, harnessAddBindings, 3u);
static const BtrcGpuShaderDescriptor harnessSpinShader = HARNESS_SHADER("testSpin", harnessSpinPayloads, harnessOutputBindings, 2u);
static const BtrcGpuShaderDescriptor harnessFaultShader = HARNESS_SHADER("testFault", harnessFaultPayloads, harnessOutputBindings, 2u);
static const BtrcGpuShaderDescriptor harnessBrokenShader = HARNESS_SHADER("testBroken", harnessBrokenPayloads, harnessAddBindings, 3u);

static inline const BtrcGpuDriver* harnessDriver(void) { return btrc_gpu_cuda_driver(); }

static inline uint64_t harnessNow(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * HARNESS_SECOND + (uint64_t)now.tv_nsec;
}

/* The stand-in library's overlap counter, or NULL on a real device. */
typedef unsigned long long (*HarnessOverlapCount)(void);

static inline HarnessOverlapCount harnessFakeOverlaps(void) {
    HarnessOverlapCount counter = NULL;
    void* library = dlopen("libcuda.so.1", RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) { return NULL; }
    void* symbol = dlsym(library, "fakeCudaOverlapCount");
    if (symbol != NULL) { memcpy(&counter, &symbol, sizeof symbol); }
    return counter;
}

static inline bool harnessIsFake(void) { return harnessFakeOverlaps() != NULL; }

/* Opens CUDA device `ordinal`, or ends the test as skipped when the machine
 * has no CUDA device at all. */
static inline BtrcGpuDevice* harnessOpen(int ordinal) {
    const BtrcGpuDriver* cuda = harnessDriver();
    CHECK(cuda->abi == BTRC_GPU_DRIVER_ABI);
    CHECK(cuda->backend == BTRC_GPU_BACKEND_CUDA);
    if (!cuda->available()) {
        printf("skip: no CUDA device\n");
        exit(HARNESS_SKIP);
    }
    BtrcGpuDeviceDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.backend = BTRC_GPU_BACKEND_CUDA;
    descriptor.preferCompute = true;
    descriptor.deviceIndex = ordinal;
    BtrcGpuError error;
    BtrcGpuDevice* device = cuda->device_open(&descriptor, &error);
    CHECK_CALL(device != NULL, error);
    return device;
}

static inline BtrcGpuBuffer* harnessBuffer(BtrcGpuDevice* device, uint64_t size, uint32_t storage) {
    BtrcGpuBufferDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.size = size;
    descriptor.usage = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION;
    descriptor.storage = storage;
    BtrcGpuError error;
    BtrcGpuBuffer* buffer = harnessDriver()->buffer_create(device, &descriptor, &error);
    CHECK_CALL(buffer != NULL, error);
    return buffer;
}

static inline BtrcGpuPipeline* harnessPipeline(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader) {
    BtrcGpuError error;
    BtrcGpuPipeline* pipeline = harnessDriver()->compute_pipeline_create(device, shader, &error);
    CHECK_CALL(pipeline != NULL, error);
    return pipeline;
}

static inline BtrcGpuBatch* harnessBatch(BtrcGpuDevice* device) {
    BtrcGpuError error;
    BtrcGpuBatch* batch = harnessDriver()->batch_begin(device, &error);
    CHECK_CALL(batch != NULL, error);
    return batch;
}

static inline void harnessDispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuShaderDescriptor* shader,
                                   HarnessUniforms* uniforms, uint32_t count, const BtrcGpuBoundResource* resources, uint32_t resourceCount) {
    uniforms->dispatch[0] = count;
    uniforms->dispatch[1] = 1u;
    uniforms->dispatch[2] = 1u;
    uniforms->dispatch[3] = 0u;
    BtrcGpuArguments arguments;
    memset(&arguments, 0, sizeof arguments);
    arguments.shaders[0] = shader;
    arguments.uniforms[0] = uniforms;
    arguments.resources = resources;
    arguments.resourceCount = resourceCount;
    BtrcGpuError error;
    uint32_t groups = (count + shader->workgroupSize[0] - 1u) / shader->workgroupSize[0];
    CHECK_CALL(harnessDriver()->batch_dispatch(batch, pipeline, &arguments, groups, 1u, 1u, &error), error);
}

/* output[outputOffset / 4 + i] = input[i] + bias for i below `count`. */
static inline void harnessAdd(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, BtrcGpuBuffer* input, BtrcGpuBuffer* output, uint64_t outputOffset,
                              uint32_t count, float bias) {
    HarnessUniforms uniforms;
    memset(&uniforms, 0, sizeof uniforms);
    uniforms.value.bias = bias;
    BtrcGpuBoundResource resources[2];
    memset(resources, 0, sizeof resources);
    resources[0].slot = 1u;
    resources[0].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[0].buffer = input;
    resources[1].slot = 2u;
    resources[1].stage = BTRC_GPU_STAGE_COMPUTE;
    resources[1].buffer = output;
    resources[1].offset = outputOffset;
    harnessDispatch(batch, pipeline, &harnessAddShader, &uniforms, count, resources, 2u);
}

static inline void harnessOutputKernel(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuShaderDescriptor* shader, BtrcGpuBuffer* output,
                                       uint32_t count, uint32_t iterations) {
    HarnessUniforms uniforms;
    memset(&uniforms, 0, sizeof uniforms);
    uniforms.value.iterations = iterations;
    BtrcGpuBoundResource resource;
    memset(&resource, 0, sizeof resource);
    resource.slot = 1u;
    resource.stage = BTRC_GPU_STAGE_COMPUTE;
    resource.buffer = output;
    harnessDispatch(batch, pipeline, shader, &uniforms, count, &resource, 1u);
}

static inline uint32_t harnessSpinExpected(uint32_t index, uint32_t iterations) {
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
    return index * scale + offset;
}

/* How many loop steps make the spin kernel run long enough to observe:
 * about 50 ms in the stand-in, a second or more on a real device. */
static inline uint32_t harnessSpinIterations(void) { return harnessIsFake() ? 50000000u : 2000000000u; }

static inline void harnessCopy(BtrcGpuBatch* batch, BtrcGpuBuffer* source, BtrcGpuBuffer* destination, uint64_t size) {
    BtrcGpuError error;
    CHECK_CALL(harnessDriver()->batch_copy_buffer(batch, source, 0u, destination, 0u, size, &error), error);
}

static inline BtrcGpuFence* harnessSubmit(BtrcGpuBatch* batch) {
    BtrcGpuError error;
    BtrcGpuFence* fence = harnessDriver()->batch_submit(batch, &error);
    CHECK_CALL(fence != NULL, error);
    return fence;
}

static inline void harnessFinish(BtrcGpuFence* fence) {
    BtrcGpuError error;
    CHECK_CALL(harnessDriver()->fence_wait(fence, 120u * HARNESS_SECOND, &error) == BTRC_GPU_FENCE_SIGNALED, error);
    harnessDriver()->fence_destroy(fence);
}

static inline void harnessRun(BtrcGpuBatch* batch) { harnessFinish(harnessSubmit(batch)); }

#endif /* BTRC_TEST_GPU_CUDA_HARNESS_H */
