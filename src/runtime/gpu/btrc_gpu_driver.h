/* btrc native GPU driver ABI.
 *
 * One header, three readers:
 *
 *   1. Generated C. A unit that declares a `@gpu` entry point, or makes a
 *      typed GPU call, includes this header for the descriptor and argument
 *      records below (`BtrcGpuShaderDescriptor`, `BtrcGpuArguments`). It calls
 *      no function declared here.
 *   2. Library.GPU. The stdlib binds the `btrc_gpu_*` front functions and
 *      nothing else. Its public classes expose only opaque handles from
 *      here, through methods named `driver*` that exist for the compiler and
 *      for platform surface providers.
 *   3. Backends. Metal, Vulkan, CUDA, WebGPU and Direct3D 12 each export one
 *      `BtrcGpuDriver` table. The front (`btrc_gpu.c`) validates, selects a
 *      backend and forwards; a backend never sees an invalid argument.
 *
 * The contract is specified in docs/design/gpu-native.md. This file is
 * strict C11 and must compile with -pedantic-errors -Wall -Wextra.
 *
 * Threading. A device and every object created from it are externally
 * synchronized: one thread at a time. The exceptions are named on the
 * function: fence status and wait, and `btrc_gpu_device_wait_idle`.
 *
 * Ownership. Every `*_create`, `*_open`, `*_wrap_host` and `*_map_file`
 * result is owned by the caller and released with the matching `*_destroy`
 * or `*_close`. Destroying an object that submitted work still uses is
 * legal: the backend defers the release until that work completes. A device
 * must outlive every object created from it.
 *
 * Errors. A fallible function takes a caller-owned `BtrcGpuError*`, which may
 * be NULL. On failure it returns NULL or false and fills the record. On
 * success the record is left untouched. Failures inside submitted work are
 * reported by the batch's fence.
 *
 * Waiting. Every wait is bounded by a time in nanoseconds on a monotonic
 * clock, never by an iteration count, and a wait that runs out of time is
 * not a failure: a fence stays BTRC_GPU_FENCE_PENDING and a bool-returning
 * wait reports BTRC_GPU_TIMEOUT. The work keeps running and may be waited on
 * again. No function in this file polls a fixed number of times.
 *
 * Limits. `device_open` asks the adapter for the largest limits it offers
 * (texture extents, buffer size, binding size, array layers), never an API's
 * defaults, and `BtrcGpuDeviceInfo` reports the limits actually granted.
 */
#ifndef BTRC_GPU_DRIVER_H
#define BTRC_GPU_DRIVER_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Bumped on any incompatible change to a record or a table in this file.
 * Every descriptor the compiler emits carries it, and the front refuses a
 * descriptor or a driver table with another value. */
#define BTRC_GPU_DRIVER_ABI 4u
#define BTRC_GPU_MAX_FUSED_STAGES 16u

/* Limits the compiler enforces and backends may rely on. */
#define BTRC_GPU_MAX_BINDING_SLOTS 16u
#define BTRC_GPU_MAX_COLOR_TARGETS 8u
#define BTRC_GPU_MAX_VERTEX_BUFFERS 8u
#define BTRC_GPU_MAX_VERTEX_ATTRIBUTES 16u
/* Byte size of the dispatch header that starts every compute uniform block:
 * uint32_t x, y, z extents of the dispatch, then one zero word. */
#define BTRC_GPU_DISPATCH_HEADER_SIZE 16u
/* BtrcGpuBindingDescriptor.lengthOffset of a buffer whose length the shader
 * never reads. */
#define BTRC_GPU_NO_LENGTH 0xFFFFFFFFu

/* ------------------------------------------------------------------ */
/* Opaque objects                                                      */
/* ------------------------------------------------------------------ */

typedef struct BtrcGpuDevice BtrcGpuDevice;
typedef struct BtrcGpuBuffer BtrcGpuBuffer;
typedef struct BtrcGpuTexture BtrcGpuTexture;
typedef struct BtrcGpuSampler BtrcGpuSampler;
typedef struct BtrcGpuPipeline BtrcGpuPipeline;
typedef struct BtrcGpuBatch BtrcGpuBatch;
typedef struct BtrcGpuFence BtrcGpuFence;
typedef struct BtrcGpuSurface BtrcGpuSurface;

/* ------------------------------------------------------------------ */
/* Enumerations. Values are ABI: append, never renumber.               */
/* ------------------------------------------------------------------ */

typedef enum BtrcGpuBackend {
    BTRC_GPU_BACKEND_AUTO = 0,
    BTRC_GPU_BACKEND_METAL = 1,
    BTRC_GPU_BACKEND_VULKAN = 2,
    BTRC_GPU_BACKEND_CUDA = 3,
    BTRC_GPU_BACKEND_WEBGPU = 4, /* a browser's navigator.gpu */
    BTRC_GPU_BACKEND_D3D12 = 5   /* Direct3D 12; WARP when no hardware adapter opens */
} BtrcGpuBackend;

typedef enum BtrcGpuStatus {
    BTRC_GPU_OK = 0,
    BTRC_GPU_UNAVAILABLE = 1,      /* no backend, loader, adapter or device */
    BTRC_GPU_UNSUPPORTED = 2,      /* the backend or device lacks the feature */
    BTRC_GPU_INVALID_ARGUMENT = 3, /* rejected by front validation */
    BTRC_GPU_OUT_OF_MEMORY = 4,
    BTRC_GPU_SHADER_REJECTED = 5,  /* the backend refused an embedded payload */
    BTRC_GPU_DEVICE_LOST = 6,
    BTRC_GPU_SURFACE_OUTDATED = 7, /* reconfigure, then acquire again */
    BTRC_GPU_SURFACE_LOST = 8,     /* destroy and recreate the surface */
    BTRC_GPU_TIMEOUT = 9,
    BTRC_GPU_INTERNAL = 10
} BtrcGpuStatus;

/* Non-blocking swapchain acquire retry status (alias of BTRC_GPU_TIMEOUT so
 * every existing surface_acquire caller and GPUSurfaceRenderer map it to
 * GPU_SURFACE_FRAME_RETRY without changing the ABI). */
#define BTRC_GPU_SURFACE_RETRY BTRC_GPU_TIMEOUT

typedef struct BtrcGpuError {
    BtrcGpuStatus status;
    char message[252]; /* NUL-terminated UTF-8, truncated to fit */
} BtrcGpuError;

/* Optional device features. A shader descriptor names the ones it needs and
 * pipeline creation fails with BTRC_GPU_UNSUPPORTED when one is absent. */
typedef enum BtrcGpuFeature {
    BTRC_GPU_FEATURE_FLOAT16 = 1u << 0,           /* Float16 storage and conversion */
    BTRC_GPU_FEATURE_BFLOAT16 = 1u << 1,          /* BFloat16 storage and conversion */
    BTRC_GPU_FEATURE_INT64 = 1u << 2,             /* int64_t and uint64_t values */
    BTRC_GPU_FEATURE_STORAGE_8BIT = 1u << 3,      /* bool and unsigned char in buffers */
    BTRC_GPU_FEATURE_STORAGE_16BIT = 1u << 4,     /* 16-bit elements in buffers */
    BTRC_GPU_FEATURE_FORMATLESS_STORAGE = 1u << 5,/* WriteTexture without a format */
    BTRC_GPU_FEATURE_RENDER = 1u << 6,            /* vertex and pixel stages */
    BTRC_GPU_FEATURE_HOST_NO_COPY = 1u << 7,      /* wrap_host shares the bytes */
    BTRC_GPU_FEATURE_UNIFIED_MEMORY = 1u << 8,    /* SHARED buffers are zero-copy */
    BTRC_GPU_FEATURE_BLAS = 1u << 9,              /* vendor GEMM is available */
    BTRC_GPU_FEATURE_INDIRECT = 1u << 10          /* indirect draws and dispatches */
} BtrcGpuFeature;

typedef enum BtrcGpuStage {
    BTRC_GPU_STAGE_COMPUTE = 1u << 0,
    BTRC_GPU_STAGE_VERTEX = 1u << 1,
    BTRC_GPU_STAGE_PIXEL = 1u << 2,
    BTRC_GPU_STAGE_POINTWISE = 1u << 3,
    BTRC_GPU_STAGE_ELEMENT = 1u << 4
} BtrcGpuStage;

/* How the extents of a compute dispatch are spelled by the caller. */
typedef enum BtrcGpuDispatchShape {
    BTRC_GPU_DISPATCH_ELEMENTS = 1, /* ElementIndex: x elements */
    BTRC_GPU_DISPATCH_PIXELS = 2,   /* PixelCoordinate: x columns, y rows */
    BTRC_GPU_DISPATCH_GROUPS = 3    /* WorkgroupPosition: x, y, z workgroups */
} BtrcGpuDispatchShape;

typedef enum BtrcGpuPayloadFormat {
    BTRC_GPU_PAYLOAD_MSL_SOURCE = 1, /* NUL-terminated MSL text */
    BTRC_GPU_PAYLOAD_METALLIB = 2,   /* a compiled .metallib */
    BTRC_GPU_PAYLOAD_SPIRV = 3,      /* host-endian 32-bit words; size in bytes */
    BTRC_GPU_PAYLOAD_PTX = 4,        /* NUL-terminated PTX text */
    BTRC_GPU_PAYLOAD_WGSL = 5,       /* NUL-terminated WGSL text */
    BTRC_GPU_PAYLOAD_DXBC = 6        /* a DXBC container, shader model 5.0; size in bytes */
} BtrcGpuPayloadFormat;

typedef enum BtrcGpuBindingKind {
    BTRC_GPU_BINDING_UNIFORM_BLOCK = 1,   /* the entry's one uniform block */
    BTRC_GPU_BINDING_BUFFER = 2,          /* ReadBuffer, ReadWriteBuffer */
    BTRC_GPU_BINDING_TEXTURE = 3,         /* ReadTexture2D: load only */
    BTRC_GPU_BINDING_STORAGE_TEXTURE = 4, /* WriteTexture2D */
    BTRC_GPU_BINDING_SAMPLED_TEXTURE = 5, /* texture at slot, sampler at slot + 1 */
    BTRC_GPU_BINDING_SAMPLER = 6
} BtrcGpuBindingKind;

typedef enum BtrcGpuAccess {
    BTRC_GPU_ACCESS_READ = 1,
    BTRC_GPU_ACCESS_WRITE = 2,
    BTRC_GPU_ACCESS_READ_WRITE = 3
} BtrcGpuAccess;

typedef enum BtrcGpuBindingFlag {
    BTRC_GPU_BINDING_ELEMENT_INDEXED = 1u << 0, /* indexed by ElementIndex.index unguarded */
    BTRC_GPU_BINDING_ATOMIC = 1u << 1           /* elements are Atomic<T> */
} BtrcGpuBindingFlag;

typedef enum BtrcGpuTextureDimension {
    BTRC_GPU_TEXTURE_2D = 1,
    BTRC_GPU_TEXTURE_2D_ARRAY = 2,
    BTRC_GPU_TEXTURE_3D = 3
} BtrcGpuTextureDimension;

/* What a shader reads from a texture: the component type of its texels. */
typedef enum BtrcGpuSampleType {
    BTRC_GPU_SAMPLE_FLOAT = 1,
    BTRC_GPU_SAMPLE_INT = 2,
    BTRC_GPU_SAMPLE_UINT = 3,
    BTRC_GPU_SAMPLE_DEPTH = 4
} BtrcGpuSampleType;

typedef enum BtrcGpuFormat {
    BTRC_GPU_FORMAT_UNDEFINED = 0,
    BTRC_GPU_FORMAT_R8_UNORM = 1,
    BTRC_GPU_FORMAT_RG8_UNORM = 2,
    BTRC_GPU_FORMAT_RGBA8_UNORM = 3,
    BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB = 4,
    BTRC_GPU_FORMAT_BGRA8_UNORM = 5,
    BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB = 6,
    BTRC_GPU_FORMAT_RGB10A2_UNORM = 7,
    BTRC_GPU_FORMAT_R16_UINT = 8,
    BTRC_GPU_FORMAT_R16_FLOAT = 9,
    BTRC_GPU_FORMAT_RG16_FLOAT = 10,
    BTRC_GPU_FORMAT_RGBA16_FLOAT = 11,
    BTRC_GPU_FORMAT_R32_UINT = 12,
    BTRC_GPU_FORMAT_R32_SINT = 13,
    BTRC_GPU_FORMAT_R32_FLOAT = 14,
    BTRC_GPU_FORMAT_RG32_FLOAT = 15,
    BTRC_GPU_FORMAT_RGBA32_FLOAT = 16,
    BTRC_GPU_FORMAT_DEPTH32_FLOAT = 17,
    BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8 = 18
} BtrcGpuFormat;

typedef enum BtrcGpuBufferUsage {
    BTRC_GPU_BUFFER_STORAGE = 1u << 0,
    BTRC_GPU_BUFFER_VERTEX = 1u << 1,
    BTRC_GPU_BUFFER_INDEX = 1u << 2,
    BTRC_GPU_BUFFER_INDIRECT = 1u << 3,
    BTRC_GPU_BUFFER_COPY_SOURCE = 1u << 4,
    BTRC_GPU_BUFFER_COPY_DESTINATION = 1u << 5
} BtrcGpuBufferUsage;

/* Where a buffer's bytes live.
 *
 *   DEVICE    GPU memory only. No host pointer. Metal private, Vulkan
 *             device-local, CUDA device memory from the caching allocator.
 *   SHARED    One allocation both sides address. Zero-copy on unified
 *             memory (Metal shared; Vulkan host-visible on integrated GPUs).
 *             On a discrete GPU the backend keeps a pinned host mirror and a
 *             device allocation, and synchronizes them at batch boundaries:
 *             host writes made before `batch_submit` are visible to that
 *             batch, and device writes are visible to the host once the
 *             batch's fence signals.
 *   UPLOAD    Host-written staging. Pinned on CUDA and discrete Vulkan so a
 *             copy to a DEVICE buffer is an asynchronous DMA transfer.
 *   READBACK  Host-read staging: the destination of copies whose bytes the
 *             host reads after the fence signals.
 */
typedef enum BtrcGpuStorageMode {
    BTRC_GPU_STORAGE_DEVICE = 1,
    BTRC_GPU_STORAGE_SHARED = 2,
    BTRC_GPU_STORAGE_UPLOAD = 3,
    BTRC_GPU_STORAGE_READBACK = 4
} BtrcGpuStorageMode;

typedef enum BtrcGpuTextureUsage {
    BTRC_GPU_TEXTURE_SAMPLED = 1u << 0,
    BTRC_GPU_TEXTURE_STORAGE = 1u << 1,
    BTRC_GPU_TEXTURE_RENDER_TARGET = 1u << 2,
    BTRC_GPU_TEXTURE_COPY_SOURCE = 1u << 3,
    BTRC_GPU_TEXTURE_COPY_DESTINATION = 1u << 4
} BtrcGpuTextureUsage;

typedef enum BtrcGpuFilter {
    BTRC_GPU_FILTER_NEAREST = 1,
    BTRC_GPU_FILTER_LINEAR = 2
} BtrcGpuFilter;

typedef enum BtrcGpuAddressMode {
    BTRC_GPU_ADDRESS_CLAMP_TO_EDGE = 1,
    BTRC_GPU_ADDRESS_REPEAT = 2,
    BTRC_GPU_ADDRESS_MIRROR_REPEAT = 3
} BtrcGpuAddressMode;

typedef enum BtrcGpuCompare {
    BTRC_GPU_COMPARE_NEVER = 1,
    BTRC_GPU_COMPARE_LESS = 2,
    BTRC_GPU_COMPARE_EQUAL = 3,
    BTRC_GPU_COMPARE_LESS_EQUAL = 4,
    BTRC_GPU_COMPARE_GREATER = 5,
    BTRC_GPU_COMPARE_NOT_EQUAL = 6,
    BTRC_GPU_COMPARE_GREATER_EQUAL = 7,
    BTRC_GPU_COMPARE_ALWAYS = 8
} BtrcGpuCompare;

typedef enum BtrcGpuStencilOperation {
    BTRC_GPU_STENCIL_KEEP = 1,
    BTRC_GPU_STENCIL_ZERO = 2,
    BTRC_GPU_STENCIL_REPLACE = 3,
    BTRC_GPU_STENCIL_INCREMENT_CLAMP = 4,
    BTRC_GPU_STENCIL_DECREMENT_CLAMP = 5,
    BTRC_GPU_STENCIL_INVERT = 6,
    BTRC_GPU_STENCIL_INCREMENT_WRAP = 7,
    BTRC_GPU_STENCIL_DECREMENT_WRAP = 8
} BtrcGpuStencilOperation;

typedef enum BtrcGpuBlend {
    BTRC_GPU_BLEND_NONE = 1,          /* source replaces destination */
    BTRC_GPU_BLEND_ALPHA = 2,         /* straight alpha, source over */
    BTRC_GPU_BLEND_PREMULTIPLIED = 3, /* premultiplied alpha, source over */
    BTRC_GPU_BLEND_ADDITIVE = 4
} BtrcGpuBlend;

typedef enum BtrcGpuTopology {
    BTRC_GPU_TOPOLOGY_TRIANGLE_LIST = 1,
    BTRC_GPU_TOPOLOGY_TRIANGLE_STRIP = 2,
    BTRC_GPU_TOPOLOGY_LINE_LIST = 3,
    BTRC_GPU_TOPOLOGY_POINT_LIST = 4
} BtrcGpuTopology;

typedef enum BtrcGpuCullMode {
    BTRC_GPU_CULL_NONE = 1,
    BTRC_GPU_CULL_FRONT = 2,
    BTRC_GPU_CULL_BACK = 3
} BtrcGpuCullMode;

/* Winding is judged as the triangle appears on the target (clip-space Y up,
 * framebuffer origin top-left), which is how Metal and Vulkan both judge it
 * once the SPIR-V emitter has negated Y, so each backend maps one to one. */
typedef enum BtrcGpuFrontFace {
    BTRC_GPU_FRONT_COUNTER_CLOCKWISE = 1,
    BTRC_GPU_FRONT_CLOCKWISE = 2
} BtrcGpuFrontFace;

typedef enum BtrcGpuIndexFormat {
    BTRC_GPU_INDEX_UINT16 = 1,
    BTRC_GPU_INDEX_UINT32 = 2
} BtrcGpuIndexFormat;

typedef enum BtrcGpuLoadAction {
    BTRC_GPU_LOAD_CLEAR = 1,
    BTRC_GPU_LOAD_KEEP = 2,
    BTRC_GPU_LOAD_DISCARD = 3
} BtrcGpuLoadAction;

typedef enum BtrcGpuStoreAction {
    BTRC_GPU_STORE_KEEP = 1,
    BTRC_GPU_STORE_DISCARD = 2
} BtrcGpuStoreAction;

typedef enum BtrcGpuVertexStep {
    BTRC_GPU_STEP_VERTEX = 1,
    BTRC_GPU_STEP_INSTANCE = 2
} BtrcGpuVertexStep;

/* A vertex attribute's component type and count: the value type of the
 * `@vertex_input` struct field it feeds. */
typedef enum BtrcGpuVertexFormat {
    BTRC_GPU_VERTEX_FLOAT = 1,
    BTRC_GPU_VERTEX_FLOAT2 = 2,
    BTRC_GPU_VERTEX_FLOAT3 = 3,
    BTRC_GPU_VERTEX_FLOAT4 = 4,
    BTRC_GPU_VERTEX_INT = 5,
    BTRC_GPU_VERTEX_INT2 = 6,
    BTRC_GPU_VERTEX_INT3 = 7,
    BTRC_GPU_VERTEX_INT4 = 8,
    BTRC_GPU_VERTEX_UINT = 9,
    BTRC_GPU_VERTEX_UINT2 = 10,
    BTRC_GPU_VERTEX_UINT3 = 11,
    BTRC_GPU_VERTEX_UINT4 = 12
} BtrcGpuVertexFormat;

typedef enum BtrcGpuPresentMode {
    BTRC_GPU_PRESENT_VSYNC = 1,
    BTRC_GPU_PRESENT_IMMEDIATE = 2
} BtrcGpuPresentMode;

typedef enum BtrcGpuSurfaceKind {
    BTRC_GPU_SURFACE_METAL_LAYER = 1,    /* first: CAMetalLayer* */
    BTRC_GPU_SURFACE_WAYLAND = 2,        /* first: wl_display*, second: wl_surface* */
    BTRC_GPU_SURFACE_ANDROID_WINDOW = 3, /* first: ANativeWindow* */
    BTRC_GPU_SURFACE_WIN32 = 4,          /* first: HINSTANCE, second: HWND */
    BTRC_GPU_SURFACE_WEB_CANVAS = 5,     /* first: const char*, the CSS selector of a <canvas> */
    BTRC_GPU_SURFACE_COMPOSITION = 6     /* first: const BtrcGpuCompositionTarget* (Direct3D 12 only) */
} BtrcGpuSurfaceKind;

/* How a surface's pixels are encoded and which display primaries they name.
 * A backend refuses a space it cannot present in `surface_configure` with
 * BTRC_GPU_UNSUPPORTED, and `surface_capabilities` lists the spaces the
 * surface's current display shows; the caller picks the fallback. Vulkan and
 * WebGPU accept exactly what they list. Metal accepts every space its layer
 * formats carry, because Core Animation matches a layer to any display, and
 * lists the ones the display shows without clamping them to sRGB or SDR.
 *
 *   DEFAULT                 What a surface was before color spaces existed:
 *                           8-bit, sRGB-encoded, and on Metal a layer whose
 *                           color space nobody set. Zero, so a record that
 *                           was cleared keeps that behavior.
 *   SRGB                    sRGB primaries and transfer, 8 bits a channel.
 *   DISPLAY_P3              Display P3 primaries, sRGB transfer, 8 bits.
 *   REC2020                 ITU-R BT.2020 primaries, sRGB transfer, 10 bits.
 *   EXTENDED_LINEAR_FLOAT16 sRGB primaries, linear, 16-bit float. 1.0 is SDR
 *                           white; values above it use the display's
 *                           extended range and negative values name colors
 *                           outside sRGB. */
typedef enum BtrcGpuColorSpace {
    BTRC_GPU_COLOR_SPACE_DEFAULT = 0,
    BTRC_GPU_COLOR_SPACE_SRGB = 1,
    BTRC_GPU_COLOR_SPACE_DISPLAY_P3 = 2,
    BTRC_GPU_COLOR_SPACE_REC2020 = 3,
    BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16 = 4
} BtrcGpuColorSpace;

typedef enum BtrcGpuFenceState {
    BTRC_GPU_FENCE_PENDING = 0,
    BTRC_GPU_FENCE_SIGNALED = 1,
    BTRC_GPU_FENCE_FAILED = 2
} BtrcGpuFenceState;

typedef enum BtrcGpuBlasType {
    BTRC_GPU_BLAS_FLOAT = 1,
    BTRC_GPU_BLAS_FLOAT16 = 2,
    BTRC_GPU_BLAS_BFLOAT16 = 3
} BtrcGpuBlasType;

/* ------------------------------------------------------------------ */
/* Records the compiler embeds in generated C                          */
/* ------------------------------------------------------------------ */

/* One backend's form of one entry point. `data` is static storage. */
typedef struct BtrcGpuShaderPayload {
    uint32_t format;   /* BtrcGpuPayloadFormat */
    uint32_t reserved; /* zero */
    const void* data;
    uint64_t size;     /* bytes; text payloads count their NUL */
    const char* entry; /* the entry symbol inside the payload */
} BtrcGpuShaderPayload;

/* One binding slot of one entry point. Slots are numbered per entry, from
 * zero, in parameter order; a sampled texture takes two. */
typedef struct BtrcGpuBindingDescriptor {
    const char* name;      /* the source parameter name */
    uint32_t slot;
    uint32_t kind;         /* BtrcGpuBindingKind */
    uint32_t access;       /* BtrcGpuAccess */
    uint32_t flags;        /* BtrcGpuBindingFlag mask */
    uint32_t dimension;    /* BtrcGpuTextureDimension, else zero */
    uint32_t sampleType;   /* BtrcGpuSampleType, else zero */
    uint32_t format;       /* BtrcGpuFormat of a storage texture, else zero */
    /* Buffers: byte offset in the entry's uniform block of the uint32_t the
     * front sets to the bound element count, or BTRC_GPU_NO_LENGTH. */
    uint32_t lengthOffset;
    uint64_t elementSize;  /* buffer element stride; uniform block byte size */
} BtrcGpuBindingDescriptor;

typedef struct BtrcGpuVertexAttribute {
    const char* name;   /* the `@vertex_input` struct field */
    uint32_t location;
    uint32_t format;    /* BtrcGpuVertexFormat */
    uint32_t offset;    /* byte offset inside its vertex buffer element */
    uint32_t buffer;    /* index into the descriptor's vertexBuffers */
} BtrcGpuVertexAttribute;

typedef struct BtrcGpuVertexBufferLayout {
    uint32_t stride; /* byte size of one element: sizeof the struct */
    uint32_t step;   /* BtrcGpuVertexStep */
} BtrcGpuVertexBufferLayout;

/* @specialize parameters follow source order. The low bits of a uint64_t
 * carry the scalar representation, including the IEEE bits of a float.
 * Boolean values are 0 or 1, enum values use I32. */
typedef enum BtrcGpuSpecializationType {
    BTRC_GPU_SPECIALIZE_BOOL = 1,
    BTRC_GPU_SPECIALIZE_U8,
    BTRC_GPU_SPECIALIZE_I32,
    BTRC_GPU_SPECIALIZE_U32,
    BTRC_GPU_SPECIALIZE_I64,
    BTRC_GPU_SPECIALIZE_U64,
    BTRC_GPU_SPECIALIZE_F32,
    BTRC_GPU_SPECIALIZE_F16,
    BTRC_GPU_SPECIALIZE_BF16
} BtrcGpuSpecializationType;

static inline uint64_t btrc_gpu_specialization_f32(float value) {
    uint32_t bits;
    memcpy(&bits, &value, sizeof bits);
    return bits;
}

/* One `@gpu` entry point. Static, immutable, and identified by its address:
 * the front caches pipelines by descriptor pointer and specialization values. */
struct BtrcGpuBoundResource;
typedef void (*BtrcGpuCpuStageFn)(
    uint32_t x,
    uint32_t y,
    void* valueIo,
    const void* uniforms,
    const struct BtrcGpuBoundResource* resources,
    uint32_t resourceCount);

typedef struct BtrcGpuShaderDescriptor {
    uint32_t abi;   /* BTRC_GPU_DRIVER_ABI */
    uint32_t stage; /* one BtrcGpuStage */
    const char* name;
    const BtrcGpuShaderPayload* payloads;
    uint32_t payloadCount;
    uint32_t requiredFeatures; /* BtrcGpuFeature mask */
    const BtrcGpuBindingDescriptor* bindings;
    uint32_t bindingCount;
    uint32_t uniformSize;      /* byte size of the uniform block; zero when none */
    /* Compute. */
    uint32_t dispatchShape;    /* BtrcGpuDispatchShape */
    uint32_t workgroupSize[3];
    /* Vertex. */
    const BtrcGpuVertexAttribute* attributes;
    uint32_t attributeCount;
    uint32_t vertexBufferCount;
    const BtrcGpuVertexBufferLayout* vertexBuffers;
    /* Vertex and pixel: a hash of the interface struct's canonical layout.
     * A pipeline's two stages must carry the same value. */
    uint64_t interfaceHash;
    /* Pixel. */
    uint32_t colorTargetCount;
    uint32_t reserved; /* zero */
    uint32_t specializationCount;
    const uint32_t* specializationTypes;
    /* NULL on a source descriptor. A driver receives the selected values
     * for the lifetime of the compiled pipeline. NULL selects all zeros. */
    const uint64_t* specializationValues;
    /* Pointwise / element stage fusion (ABI v3). */
    BtrcGpuCpuStageFn cpuEval;
    uint32_t elementByteSize;
} BtrcGpuShaderDescriptor;

typedef struct BtrcGpuFusedDescriptor {
    uint32_t stageCount;
    const BtrcGpuShaderDescriptor** stages;
    uint32_t dispatchShape;    /* BTRC_GPU_DISPATCH_PIXELS or _ELEMENTS */
    uint32_t elementByteSize;  /* bytes per element (16 for Float4 pointwise) */
    uint32_t uniformOffsets[BTRC_GPU_MAX_FUSED_STAGES];
    uint32_t resourceBases[BTRC_GPU_MAX_FUSED_STAGES];
    uint32_t totalUniformSize;
    uint32_t totalResourceCount;
} BtrcGpuFusedDescriptor;

/* One resource a typed call binds. `slot` names a BtrcGpuBindingDescriptor
 * of the same stage. For a sampled texture `sampler` may be NULL, which
 * selects the texture's default sampler. */
typedef struct BtrcGpuBoundResource {
    uint32_t slot;
    uint32_t stage;         /* one BtrcGpuStage */
    BtrcGpuBuffer* buffer;  /* buffer kinds, else NULL */
    BtrcGpuTexture* texture;/* texture kinds, else NULL */
    BtrcGpuSampler* sampler;
    uint64_t offset;        /* byte offset of the buffer's first element */
    uint64_t size;          /* bound bytes; zero means to the end */
} BtrcGpuBoundResource;

/* The compiler-built argument pack of one typed GPU call (`GPUArguments`).
 * Every pointer refers to storage that lives until the call returns, so a
 * backend copies what it keeps. Compute calls use index 0 only; a draw uses
 * index 0 for the vertex stage and index 1 for the pixel stage. */
typedef struct BtrcGpuArguments {
    const BtrcGpuShaderDescriptor* shaders[2];
    /* Each stage's uniform block image, `uniformSize` bytes, or NULL. For a
     * compute entry the first BTRC_GPU_DISPATCH_HEADER_SIZE bytes are the
     * dispatch header. The front writes the header and every buffer length
     * word, so the images are writable. */
    void* uniforms[2];
    const BtrcGpuBoundResource* resources;
    uint32_t resourceCount;
    uint32_t reserved; /* zero */
    const uint64_t* specializationValues[2];
    uint32_t specializationCount[2];
} BtrcGpuArguments;

/* ------------------------------------------------------------------ */
/* Records Library.GPU fills                                           */
/* ------------------------------------------------------------------ */

typedef struct BtrcGpuSurfaceSource {
    uint32_t kind;  /* BtrcGpuSurfaceKind */
    uint32_t reserved;
    void* first;
    void* second;
} BtrcGpuSurfaceSource;

/* A composition swapchain's host: what BTRC_GPU_SURFACE_COMPOSITION names.
 * The Direct3D 12 backend makes the swapchain with
 * IDXGIFactory2::CreateSwapChainForComposition and hands it to `attach`,
 * which sets it as the content of the host's visual: a DirectComposition
 * IDCompositionVisual::SetContent followed by a commit, or WinUI's
 * ISwapChainPanelNative::SetSwapChain. `swapChain` is an IDXGISwapChain1*,
 * borrowed: the host adds its own reference if it keeps one. The backend
 * calls `attach` once from `surface_configure` when the swapchain is made,
 * again after any recreation, and with NULL from `surface_destroy`, so the
 * host can drop the old content. `width` and `height` are the swapchain's
 * pixels; the host scales its visual by its own DPI. The record and the
 * context must outlive the surface. UI thread. */
typedef struct BtrcGpuCompositionTarget {
    void* context;
    void (*attach)(void* context, void* swapChain, uint32_t width, uint32_t height);
} BtrcGpuCompositionTarget;

typedef struct BtrcGpuDeviceDescriptor {
    uint32_t backend;          /* BtrcGpuBackend; AUTO applies the platform order */
    uint32_t requiredFeatures; /* BtrcGpuFeature mask; open fails without them */
    bool preferLowPower;
    bool preferCompute;        /* AUTO may pick a compute-only backend (CUDA) */
    int32_t deviceIndex;       /* adapter ordinal; -1 for the default */
    /* A surface the device must be able to present to, or NULL. */
    const BtrcGpuSurfaceSource* compatibleSurface;
} BtrcGpuDeviceDescriptor;

typedef struct BtrcGpuDeviceInfo {
    uint32_t backend;  /* the BtrcGpuBackend in use */
    uint32_t features; /* BtrcGpuFeature mask */
    char name[128];
    /* The limits granted at open: the adapter's maxima, not API defaults. */
    uint64_t maxBufferSize;         /* bytes of one buffer */
    uint64_t maxBufferBindingSize;  /* bytes one ReadBuffer or ReadWriteBuffer binding may span */
    uint64_t maxUniformBlockSize;   /* bytes of one entry's uniform block */
    uint64_t totalMemory;           /* device memory in bytes; zero when unknown */
    uint32_t maxTextureDimension2D; /* texels along one edge of a 2D texture */
    uint32_t maxTextureDimension3D;
    uint32_t maxTextureArrayLayers;
    uint32_t maxSampleCount;
    uint32_t maxWorkgroupTotal;     /* product of a workgroup's three sizes */
    uint32_t maxWorkgroupsPerDimension;
} BtrcGpuDeviceInfo;

typedef struct BtrcGpuBufferDescriptor {
    uint64_t size;    /* bytes; greater than zero */
    uint32_t usage;   /* BtrcGpuBufferUsage mask */
    uint32_t storage; /* BtrcGpuStorageMode */
    const char* label; /* diagnostics only; may be NULL */
} BtrcGpuBufferDescriptor;

typedef struct BtrcGpuTextureDescriptor {
    uint32_t dimension;     /* BtrcGpuTextureDimension */
    uint32_t format;        /* BtrcGpuFormat */
    uint32_t width;
    uint32_t height;
    uint32_t depthOrLayers; /* 1 for a plain 2D texture */
    uint32_t mipLevels;     /* at least 1 */
    uint32_t sampleCount;   /* 1, 2, 4 or 8 */
    uint32_t usage;         /* BtrcGpuTextureUsage mask */
    const char* label;
} BtrcGpuTextureDescriptor;

typedef struct BtrcGpuSamplerDescriptor {
    uint32_t minFilter; /* BtrcGpuFilter */
    uint32_t magFilter;
    uint32_t mipFilter;
    uint32_t addressU;  /* BtrcGpuAddressMode */
    uint32_t addressV;
    uint32_t addressW;
    uint32_t maxAnisotropy; /* 1 disables */
    uint32_t reserved;
} BtrcGpuSamplerDescriptor;

/* One memory plane of a Linux DMA-BUF image. The descriptor is borrowed:
 * the backend duplicates what it keeps, and the caller closes its own. */
typedef struct BtrcGpuDmaBufPlane {
    int32_t fd;
    uint32_t offset; /* bytes from the start of the buffer */
    uint32_t stride; /* bytes per row */
    uint32_t reserved;
} BtrcGpuDmaBufPlane;

/* A Linux DMA-BUF image another process or device rendered, imported as a
 * 2D texture without copying it. The format is a DRM fourcc of four 8-bit
 * channels: XRGB8888 and ARGB8888 become BGRA8_UNORM, XBGR8888 and ABGR8888
 * RGBA8_UNORM. An X format's fourth channel is undefined. `planeCount` is
 * the number of memory planes the modifier has, and planes may lie in one
 * buffer or in several. */
typedef struct BtrcGpuDmaBufDescriptor {
    uint32_t width;
    uint32_t height;
    uint32_t fourcc;     /* DRM_FORMAT_* */
    uint32_t planeCount; /* 1 to 4 */
    uint64_t modifier;   /* DRM_FORMAT_MOD_*; zero is linear */
    uint32_t usage;      /* BTRC_GPU_TEXTURE_SAMPLED and BTRC_GPU_TEXTURE_COPY_SOURCE only */
    uint32_t reserved;
    BtrcGpuDmaBufPlane planes[4];
    const char* label;
} BtrcGpuDmaBufDescriptor;

typedef struct BtrcGpuStencilFace {
    uint32_t compare;     /* BtrcGpuCompare */
    uint32_t fail;        /* BtrcGpuStencilOperation */
    uint32_t depthFail;
    uint32_t pass;
} BtrcGpuStencilFace;

typedef struct BtrcGpuRenderPipelineDescriptor {
    const BtrcGpuShaderDescriptor* vertex;
    const BtrcGpuShaderDescriptor* pixel;
    uint32_t colorTargetCount;
    uint32_t colorFormats[BTRC_GPU_MAX_COLOR_TARGETS]; /* BtrcGpuFormat */
    uint32_t blend[BTRC_GPU_MAX_COLOR_TARGETS];        /* BtrcGpuBlend */
    uint32_t depthStencilFormat; /* BtrcGpuFormat; UNDEFINED for none */
    uint32_t depthCompare;       /* BtrcGpuCompare */
    bool depthWrite;
    bool stencilEnabled;
    BtrcGpuStencilFace stencilFront;
    BtrcGpuStencilFace stencilBack;
    uint32_t stencilReadMask;
    uint32_t stencilWriteMask;
    uint32_t topology;    /* BtrcGpuTopology */
    uint32_t cullMode;    /* BtrcGpuCullMode */
    uint32_t frontFace;   /* BtrcGpuFrontFace */
    uint32_t sampleCount; /* matches every attachment */
    const char* label;
} BtrcGpuRenderPipelineDescriptor;

typedef struct BtrcGpuColorAttachment {
    BtrcGpuTexture* texture;
    BtrcGpuTexture* resolve; /* single-sample target of an MSAA resolve, or NULL */
    uint32_t layer;          /* array layer or 3D slice */
    uint32_t mipLevel;
    uint32_t load;           /* BtrcGpuLoadAction */
    uint32_t store;          /* BtrcGpuStoreAction */
    float clear[4];
} BtrcGpuColorAttachment;

typedef struct BtrcGpuDepthStencilAttachment {
    BtrcGpuTexture* texture; /* NULL for no depth or stencil */
    uint32_t depthLoad;
    uint32_t depthStore;
    uint32_t stencilLoad;
    uint32_t stencilStore;
    float clearDepth;
    uint32_t clearStencil;
} BtrcGpuDepthStencilAttachment;

typedef struct BtrcGpuRenderPassDescriptor {
    uint32_t colorCount;
    uint32_t reserved;
    BtrcGpuColorAttachment colors[BTRC_GPU_MAX_COLOR_TARGETS];
    BtrcGpuDepthStencilAttachment depthStencil;
} BtrcGpuRenderPassDescriptor;

typedef struct BtrcGpuTextureRegion {
    BtrcGpuTexture* texture;
    uint32_t mipLevel;
    uint32_t x;
    uint32_t y;
    uint32_t z;      /* array layer or 3D slice */
    uint32_t width;
    uint32_t height;
    uint32_t depth;  /* layers or slices; 1 for 2D */
    uint32_t reserved;
} BtrcGpuTextureRegion;

/* Row layout of texel bytes held in a buffer or in host memory. */
typedef struct BtrcGpuTexelLayout {
    uint64_t offset;
    uint32_t bytesPerRow;
    uint32_t rowsPerImage;
} BtrcGpuTexelLayout;

typedef struct BtrcGpuSurfaceConfiguration {
    uint32_t width;       /* pixels */
    uint32_t height;
    uint32_t format;      /* BtrcGpuFormat; UNDEFINED lets the backend choose */
    uint32_t presentMode; /* BtrcGpuPresentMode */
    bool extendedRange;   /* ask for an HDR swapchain format; only with colorSpace DEFAULT */
    bool readable;        /* acquired textures may be copy sources */
    /* Present with premultiplied alpha, so what is beneath the surface shows
     * where a frame is transparent. Only where the capabilities say so. */
    bool transparent;
    uint32_t colorSpace;  /* BtrcGpuColorSpace */
} BtrcGpuSurfaceConfiguration;

typedef struct BtrcGpuSurfaceFrame {
    BtrcGpuTexture* texture; /* borrowed; valid until present or discard */
    uint32_t width;
    uint32_t height;
    uint32_t format;         /* BtrcGpuFormat actually in use */
    bool extendedRange;
    uint32_t colorSpace;     /* BtrcGpuColorSpace actually in use */
} BtrcGpuSurfaceFrame;

/* What a surface can be configured with on the display it is on now. */
typedef struct BtrcGpuSurfaceCapabilities {
    /* Bit (1u << space) is set for each BtrcGpuColorSpace `surface_configure`
     * accepts. DEFAULT and SRGB are always set. */
    uint32_t colorSpaces;
    /* Nonzero when `surface_configure` accepts `transparent`: the window
     * system composites the surface's frames with premultiplied alpha. */
    uint32_t transparent;
} BtrcGpuSurfaceCapabilities;

/* Vendor GEMM: C = alpha * op(A) * op(B) + beta * C, row-major, repeated
 * `batchCount` times with each operand advanced by its batch stride. */
typedef struct BtrcGpuBlasOperand {
    BtrcGpuBuffer* buffer;
    uint64_t offset;      /* bytes */
    uint64_t batchStride; /* bytes between consecutive matrices */
    uint32_t rows;
    uint32_t columns;
    uint32_t rowStride;   /* elements between consecutive rows */
    bool transpose;
} BtrcGpuBlasOperand;

typedef struct BtrcGpuBlasGemm {
    uint32_t type; /* BtrcGpuBlasType */
    uint32_t batchCount;
    float alpha;
    float beta;
    BtrcGpuBlasOperand a;
    BtrcGpuBlasOperand b;
    BtrcGpuBlasOperand c;
} BtrcGpuBlasGemm;

/* Called once when a wrapped host allocation is no longer referenced by the
 * device. It may run on any thread. */
typedef void (*BtrcGpuHostRelease)(void* bytes, uint64_t size, void* context);

/* ------------------------------------------------------------------ */
/* The backend table                                                   */
/* ------------------------------------------------------------------ */

/* A backend implements every member. One that cannot support an operation
 * fills the error with BTRC_GPU_UNSUPPORTED and fails; it never leaves a
 * member NULL except `blas_gemm`, whose absence means "no vendor GEMM".
 * The front has already validated every argument against the descriptors,
 * so a backend performs no argument checking of its own.
 *
 * Blocking. `device_open`, `compute_pipeline_create`,
 * `render_pipeline_create`, `fence_wait`, `device_wait_idle` and
 * `surface_acquire` may block. No other member blocks on the GPU. */
typedef struct BtrcGpuDriver {
    uint32_t abi;     /* BTRC_GPU_DRIVER_ABI */
    uint32_t backend; /* BtrcGpuBackend */
    const char* name; /* "metal", "vulkan", "cuda", "webgpu", "d3d12" */

    /* Whether the backend can open a device on this machine at all. Cheap
     * after the first call; loads the vendor library on first use. */
    bool (*available)(void);

    /* Requests the adapter's maximum limits and every feature it offers
     * from BtrcGpuFeature. */
    BtrcGpuDevice* (*device_open)(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error);
    void (*device_close)(BtrcGpuDevice* device);
    void (*device_info)(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info);
    /* Blocks until every submitted batch has completed or the time runs
     * out, which fails with BTRC_GPU_TIMEOUT and cancels nothing. Any thread. */
    bool (*device_wait_idle)(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error);

    BtrcGpuBuffer* (*buffer_create)(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error);
    /* Wraps page-aligned host memory without copying. `release` is called
     * when the device no longer uses the bytes. Fails with UNSUPPORTED when
     * the device lacks BTRC_GPU_FEATURE_HOST_NO_COPY. */
    BtrcGpuBuffer* (*buffer_wrap_host)(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error);
    void (*buffer_destroy)(BtrcGpuBuffer* buffer);
    /* The host address of a SHARED, UPLOAD or READBACK buffer, stable for
     * its lifetime; NULL for DEVICE storage. */
    void* (*buffer_contents)(BtrcGpuBuffer* buffer);
    /* Tells the backend the host changed a byte range of a SHARED or UPLOAD
     * buffer. A no-op on unified memory. */
    void (*buffer_did_modify)(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size);

    BtrcGpuTexture* (*texture_create)(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error);
    void (*texture_destroy)(BtrcGpuTexture* texture);
    BtrcGpuSampler* (*sampler_create)(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error);
    void (*sampler_destroy)(BtrcGpuSampler* sampler);

    /* Picks its payload from the descriptor, compiles or loads it, and
     * reflects nothing: the descriptor is the layout. */
    BtrcGpuPipeline* (*compute_pipeline_create)(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error);
    BtrcGpuPipeline* (*render_pipeline_create)(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error);
    void (*pipeline_destroy)(BtrcGpuPipeline* pipeline);

    /* A batch records commands in call order and executes them in that
     * order. The backend derives every barrier, layout transition and
     * host/device synchronization from the access each command declares. */
    BtrcGpuBatch* (*batch_begin)(BtrcGpuDevice* device, BtrcGpuError* error);
    /* Discards a batch that was not submitted. */
    void (*batch_discard)(BtrcGpuBatch* batch);
    /* Consumes the batch. The fence is owned by the caller. */
    BtrcGpuFence* (*batch_submit)(BtrcGpuBatch* batch, BtrcGpuError* error);

    /* `x`, `y`, `z` are workgroup counts; the front converted element and
     * pixel extents and wrote the dispatch header. */
    bool (*batch_dispatch)(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error);
    /* Workgroup counts come from three uint32_t at `offset` in `indirect`. */
    bool (*batch_dispatch_indirect)(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error);

    bool (*batch_copy_buffer)(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error);
    bool (*batch_copy_texture)(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error);
    bool (*batch_copy_buffer_to_texture)(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error);
    bool (*batch_copy_texture_to_buffer)(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error);
    /* Fills every mip level below the first by linear downsampling. */
    bool (*batch_generate_mipmaps)(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error);

    /* At most one render pass is open per batch. Draw state is reset by
     * `batch_render_begin`; the viewport defaults to the whole target. */
    bool (*batch_render_begin)(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error);
    void (*batch_render_end)(BtrcGpuBatch* batch);
    void (*batch_set_viewport)(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth);
    void (*batch_set_scissor)(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height);
    void (*batch_set_stencil_reference)(BtrcGpuBatch* batch, uint32_t reference);
    void (*batch_set_vertex_buffer)(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset);
    void (*batch_set_index_buffer)(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset);
    bool (*batch_draw)(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error);
    bool (*batch_draw_indexed)(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error);
    /* Each draw is four (or, indexed, five) uint32_t at `offset` plus a
     * multiple of `stride`, in the argument order of the direct call. */
    bool (*batch_draw_indirect)(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error);

    /* Schedules the surface's acquired frame for presentation when the
     * batch completes its rendering. */
    bool (*batch_present)(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error);

    /* Any thread. */
    BtrcGpuFenceState (*fence_state)(BtrcGpuFence* fence);
    /* Any thread. Blocks up to the timeout on a monotonic clock; zero polls
     * and UINT64_MAX waits without bound. Returns the state reached: PENDING
     * means the time ran out and leaves the error untouched, FAILED fills
     * the error with the cause. A timed-out fence may be waited on again. */
    BtrcGpuFenceState (*fence_wait)(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error);
    void (*fence_destroy)(BtrcGpuFence* fence);

    BtrcGpuSurface* (*surface_create)(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error);
    bool (*surface_configure)(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error);
    /* Non-blocking swapchain acquire: returns immediately when no image is
     * ready so the UI thread never stalls. On failure the status says whether
     * to retry (BTRC_GPU_SURFACE_RETRY / BTRC_GPU_TIMEOUT), reconfigure
     * (BTRC_GPU_SURFACE_OUTDATED) or recreate (BTRC_GPU_SURFACE_LOST). */
    bool (*surface_acquire)(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error);
    /* Releases an acquired frame that will not be presented. */
    void (*surface_discard)(BtrcGpuSurface* surface);
    void (*surface_destroy)(BtrcGpuSurface* surface);
    /* Optional: NULL when the backend has no vendor GEMM. Records the
     * multiplication into the batch like any other command. */
    bool (*blas_gemm)(BtrcGpuBatch* batch, const BtrcGpuBlasGemm* gemm, BtrcGpuError* error);

    /* Optional (ABI v3): NULL causes the front to fall back cleanly to
     * individual dispatches or CPU evaluation. */
    BtrcGpuPipeline* (*fused_pipeline_create)(BtrcGpuDevice* device, const BtrcGpuFusedDescriptor* descriptor, BtrcGpuError* error);

    /* Optional (ABI v4): NULL means the backend's surfaces present
     * BTRC_GPU_COLOR_SPACE_DEFAULT and BTRC_GPU_COLOR_SPACE_SRGB only. Fills
     * `capabilities` for the display the surface is on now. Cheap; the answer
     * can change when the window moves to another display. */
    bool (*surface_capabilities)(BtrcGpuSurface* surface, BtrcGpuSurfaceCapabilities* capabilities, BtrcGpuError* error);

    /* Optional, after ABI v4: NULL means the backend imports no DMA-BUF.
     * Wraps the planes in a texture of the front's `texture` description
     * (2D, one mip level, one sample). The first batch that uses the
     * texture takes it over from the image's producer, so that batch sees the
     * contents the producer left; to see what the producer writes after that,
     * import the image again. Fails with BTRC_GPU_UNSUPPORTED when the device
     * cannot import this format and modifier for the usage asked. */
    BtrcGpuTexture* (*texture_import_dmabuf)(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* texture, const BtrcGpuDmaBufDescriptor* image, BtrcGpuError* error);
} BtrcGpuDriver;

/* Each backend's one exported symbol. A build links exactly the tables its
 * platform selects (docs/design/gpu-native.md, "Backend selection"); a
 * symbol the platform does not select is never referenced. */
const BtrcGpuDriver* btrc_gpu_metal_driver(void);
const BtrcGpuDriver* btrc_gpu_vulkan_driver(void);
const BtrcGpuDriver* btrc_gpu_cuda_driver(void);
const BtrcGpuDriver* btrc_gpu_webgpu_driver(void);
const BtrcGpuDriver* btrc_gpu_d3d12_driver(void);
/* ------------------------------------------------------------------ */
/* The front: what Library.GPU binds                                   */
/* ------------------------------------------------------------------ */

/* Whether `backend` (or, for AUTO, any backend of this platform) can open a
 * device. Never fails. Any thread. */
bool btrc_gpu_available(uint32_t backend);

BtrcGpuDevice* btrc_gpu_device_open(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error);
void btrc_gpu_device_close(BtrcGpuDevice* device);
void btrc_gpu_device_info(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info);
bool btrc_gpu_device_wait_idle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error);
/* Creates the compute pipeline for a shader now instead of at first
 * dispatch. Blocks while the backend compiles. */
bool btrc_gpu_device_prepare(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error);

BtrcGpuBuffer* btrc_gpu_buffer_create(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error);
BtrcGpuBuffer* btrc_gpu_buffer_wrap_host(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error);
/* Maps `size` bytes of a file at `offset` read-only and exposes them as a
 * buffer: wrapped without a copy where the device has
 * BTRC_GPU_FEATURE_HOST_NO_COPY, otherwise uploaded once into DEVICE
 * storage. `offset` must be a multiple of the page size. Blocks on file I/O
 * only in the fallback. */
BtrcGpuBuffer* btrc_gpu_buffer_map_file(BtrcGpuDevice* device, const char* path, uint64_t offset, uint64_t size, uint32_t usage, BtrcGpuError* error);
void btrc_gpu_buffer_destroy(BtrcGpuBuffer* buffer);
uint64_t btrc_gpu_buffer_size(BtrcGpuBuffer* buffer);
uint32_t btrc_gpu_buffer_storage(BtrcGpuBuffer* buffer);
void* btrc_gpu_buffer_contents(BtrcGpuBuffer* buffer);
void btrc_gpu_buffer_did_modify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size);

BtrcGpuTexture* btrc_gpu_texture_create(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error);
void btrc_gpu_texture_destroy(BtrcGpuTexture* texture);
void btrc_gpu_texture_describe(BtrcGpuTexture* texture, BtrcGpuTextureDescriptor* descriptor);
/* Imports a Linux DMA-BUF image as a texture (BtrcGpuDmaBufDescriptor).
 * Fails with BTRC_GPU_UNSUPPORTED on a backend or device that cannot, which
 * today is every backend but Vulkan on Linux. Before a batch reads the
 * texture, the caller makes sure the producer has finished writing it, for
 * example by polling a plane's descriptor for reading. */
BtrcGpuTexture* btrc_gpu_texture_import_dmabuf(BtrcGpuDevice* device, const BtrcGpuDmaBufDescriptor* descriptor, BtrcGpuError* error);
BtrcGpuSampler* btrc_gpu_sampler_create(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error);
void btrc_gpu_sampler_destroy(BtrcGpuSampler* sampler);
/* Bytes per texel of a format; zero for UNDEFINED. Any thread. */
uint32_t btrc_gpu_format_texel_size(uint32_t format);

BtrcGpuPipeline* btrc_gpu_render_pipeline_create(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error);
void btrc_gpu_pipeline_destroy(BtrcGpuPipeline* pipeline);

BtrcGpuBatch* btrc_gpu_batch_begin(BtrcGpuDevice* device, BtrcGpuError* error);
void btrc_gpu_batch_discard(BtrcGpuBatch* batch);
BtrcGpuFence* btrc_gpu_batch_submit(BtrcGpuBatch* batch, BtrcGpuError* error);

/* The three compute forms. Each checks the shader's dispatch shape, creates
 * or reuses the device's cached pipeline for `arguments->shaders[0]`, writes
 * the dispatch header and converts extents to workgroup counts. */
bool btrc_gpu_batch_dispatch_elements(BtrcGpuBatch* batch, const BtrcGpuArguments* arguments, uint64_t count, BtrcGpuError* error);
bool btrc_gpu_batch_dispatch_pixels(BtrcGpuBatch* batch, const BtrcGpuArguments* arguments, uint32_t width, uint32_t height, BtrcGpuError* error);
bool btrc_gpu_batch_dispatch_groups(BtrcGpuBatch* batch, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error);
bool btrc_gpu_batch_dispatch_indirect(BtrcGpuBatch* batch, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error);

bool btrc_gpu_batch_copy_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error);
bool btrc_gpu_batch_copy_texture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error);
bool btrc_gpu_batch_copy_buffer_to_texture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error);
bool btrc_gpu_batch_copy_texture_to_buffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error);
bool btrc_gpu_batch_generate_mipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error);

bool btrc_gpu_batch_render_begin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error);
void btrc_gpu_batch_render_end(BtrcGpuBatch* batch);
void btrc_gpu_batch_set_viewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth);
void btrc_gpu_batch_set_scissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height);
void btrc_gpu_batch_set_stencil_reference(BtrcGpuBatch* batch, uint32_t reference);
void btrc_gpu_batch_set_vertex_buffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset);
void btrc_gpu_batch_set_index_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset);
bool btrc_gpu_batch_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error);
bool btrc_gpu_batch_draw_indexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error);
bool btrc_gpu_batch_draw_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error);
bool btrc_gpu_batch_present(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error);

BtrcGpuFenceState btrc_gpu_fence_state(BtrcGpuFence* fence);
BtrcGpuFenceState btrc_gpu_fence_wait(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error);
void btrc_gpu_fence_destroy(BtrcGpuFence* fence);

BtrcGpuSurface* btrc_gpu_surface_create(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error);
bool btrc_gpu_surface_configure(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error);
bool btrc_gpu_surface_acquire(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error);
void btrc_gpu_surface_discard(BtrcGpuSurface* surface);
void btrc_gpu_surface_destroy(BtrcGpuSurface* surface);
/* The color spaces the surface accepts on its current display. UI thread. */
bool btrc_gpu_surface_capabilities(BtrcGpuSurface* surface, BtrcGpuSurfaceCapabilities* capabilities, BtrcGpuError* error);

/* Fails with BTRC_GPU_UNSUPPORTED when the device's backend has no vendor
 * GEMM; Library.GPU.Blas then runs its portable kernel. */
bool btrc_gpu_blas_gemm(BtrcGpuBatch* batch, const BtrcGpuBlasGemm* gemm, BtrcGpuError* error);

#ifdef __cplusplus
}
#endif


/* Stage-chain runtime fusion and CPU evaluation (ABI v3). */
bool btrc_gpu_batch_dispatch_fused(
    BtrcGpuBatch* batch,
    uint32_t stageCount,
    const BtrcGpuShaderDescriptor** stages,
    const BtrcGpuArguments* stageArgs,
    BtrcGpuTexture* sourceTex,
    BtrcGpuTexture* destTex,
    BtrcGpuBuffer* sourceBuf,
    BtrcGpuBuffer* destBuf,
    uint32_t widthOrCount,
    uint32_t height,
    uint32_t elementByteSize,
    BtrcGpuError* error);

bool btrc_gpu_stage_chain_execute_cpu_float4(
    uint32_t stageCount,
    const BtrcGpuShaderDescriptor** stages,
    const BtrcGpuArguments* stageArgs,
    const float* srcPixels,
    float* dstPixels,
    uint32_t width,
    uint32_t height,
    BtrcGpuError* error);

bool btrc_gpu_stage_chain_execute_cpu_elements(
    uint32_t stageCount,
    const BtrcGpuShaderDescriptor** stages,
    const BtrcGpuArguments* stageArgs,
    const void* srcData,
    void* dstData,
    uint32_t count,
    uint32_t elementByteSize,
    BtrcGpuError* error);

#endif /* BTRC_GPU_DRIVER_H */
