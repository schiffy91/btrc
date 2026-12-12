/* The Direct3D 12 backend of the btrc GPU driver.
 *
 * One translation unit: this file and the private headers beside it, which
 * it includes in order (D3D12Api.h, D3D12Batch.h, D3D12Surface.h). It
 * exports `btrc_gpu_d3d12_driver`, the table of
 * src/runtime/gpu/btrc_gpu_driver.h, and consumes DXBC payloads (shader
 * model 5.0) that btrc's own compiler writes. Every root signature and input
 * layout is built from the shader and pipeline descriptors with the
 * conventions of docs/design/gpu-d3d12.md, section 4; nothing is reflected
 * from the bytecode.
 *
 * Loading. Nothing here is linked against Direct3D: d3d12.dll and dxgi.dll
 * are loaded at run time (D3D12Api.h). `device_open` takes the adapter the
 * descriptor names, else the first hardware adapter that creates a feature
 * level 11.0 device, else WARP. BTRC_GPU_D3D12_WARP=1 forces WARP and
 * BTRC_GPU_D3D12_DEBUG=1 enables the debug layer when it is installed.
 *
 * Storage modes (BtrcGpuStorageMode):
 *
 *   DEVICE    a default-heap buffer; no host address.
 *   SHARED    a custom heap in the CPU's memory pool (L0) with write-back
 *             pages, mapped for the buffer's life. Shaders read and write it
 *             through root descriptors like any buffer, so the host's writes
 *             before a submission and the device's writes before a fence are
 *             visible without copies. Zero-copy on UMA adapters, WARP
 *             included; over the bus on a discrete one.
 *   UPLOAD    an upload-heap buffer, mapped; always in GENERIC_READ.
 *   READBACK  a readback-heap buffer, mapped; always in COPY_DEST.
 *
 * The upload ring. Uniform block images are copied, when a command is
 * recorded, into mapped upload-heap chunks the device recycles: a batch takes
 * chunks from the device's free list and returns them when its work
 * completes. A stage's block is bound as a root SRV at its ring address.
 *
 * Barriers. A batch records commands and encodes them into one direct
 * command list at `batch_submit`. Encoding walks the list in order with the
 * state of every texture subresource (kept across batches) and of every
 * buffer (which Direct3D 12 returns to COMMON at the end of each
 * ExecuteCommandLists, so it starts every batch there), and puts the
 * transition and UAV barriers a command's accesses need before it.
 *
 * Waiting. Each submission signals the next value of the device's one
 * ID3D12Fence. A fence is that value: `fence_wait` registers an event with
 * SetEventOnCompletion and waits for it until the caller's deadline; running
 * out of time is reported as pending, never as failure.
 *
 * Lifetime. Destroying an object a batch still uses defers the release until
 * that batch's work completes (or the batch is discarded).
 *
 * Threads. A device is externally synchronized. Fence state and wait and
 * `device_wait_idle` touch only the ID3D12Fence, atomics, and the list of
 * events a timed-out wait leaves behind, which a lock guards.
 *
 * Strict C11; compiles with -pedantic-errors -Wall -Wextra -Werror.
 */
#include "D3D12Api.h"
#include "D3D12Shaders.h"

#include "../../../runtime/gpu/btrc_gpu_driver.h"
#include "../../../runtime/gpu/gpu_telemetry_bridge.h"

/* ------------------------------------------------------------------ */
/* Records                                                             */
/* ------------------------------------------------------------------ */

/* Bytes of one upload ring chunk; a larger uniform block gets its own. */
#define BDX_CHUNK_SIZE (256u * 1024u)
/* Alignment of a uniform block in the ring. Root SRVs need four bytes;
 * 256 keeps every block on its own cache lines. */
#define BDX_UNIFORM_ALIGNMENT 256u
/* Descriptors in one shader-visible heap page. */
#define BDX_VIEW_PAGE 4096u
#define BDX_SAMPLER_PAGE 512u
/* A root signature holds at most 64 DWORDs. */
#define BDX_ROOT_DWORDS 64u
/* Swapchain buffers. */
#define BDX_SWAPCHAIN_BUFFERS 3u
/* Placement rules of CopyTextureRegion's buffer footprints. */
#define BDX_PITCH_ALIGNMENT 256u
#define BDX_PLACEMENT_ALIGNMENT 512u

typedef enum BdxKind {
    BDX_KIND_BUFFER = 1,
    BDX_KIND_TEXTURE = 2,
    BDX_KIND_SAMPLER = 3,
    BDX_KIND_PIPELINE = 4
} BdxKind;

/* The head of every object a batch can reference. `uses` counts the batches
 * that recorded it and have not retired; a destroyed object is released when
 * that reaches zero. */
typedef struct BdxObject {
    uint32_t kind;
    uint32_t uses;
    bool destroyed;
} BdxObject;

/* The state of a buffer or of one texture subresource as the encoder last
 * left it, and the UAV accesses made since the last barrier that ordered
 * them (BDX_UAV_READ, BDX_UAV_WRITE). */
typedef struct BdxTrack {
    D3D12_RESOURCE_STATES state;
    uint8_t uav;
} BdxTrack;

#define BDX_UAV_READ 1u
#define BDX_UAV_WRITE 2u

/* A mapped upload-heap buffer of the ring. */
typedef struct BdxChunk {
    struct BdxChunk* next;
    ID3D12Resource* resource;
    uint8_t* bytes;
    D3D12_GPU_VIRTUAL_ADDRESS address;
    uint64_t size;
    uint64_t used;
} BdxChunk;

/* One shader-visible descriptor heap of a batch. */
typedef struct BdxPage {
    struct BdxPage* next;
    ID3D12DescriptorHeap* heap;
    D3D12_CPU_DESCRIPTOR_HANDLE cpu;
    D3D12_GPU_DESCRIPTOR_HANDLE gpu;
    uint32_t capacity;
    uint32_t used;
} BdxPage;

/* A command allocator and the command list recorded with it. */
typedef struct BdxCommands {
    struct BdxCommands* next;
    ID3D12CommandAllocator* allocator;
    ID3D12GraphicsCommandList* list;
} BdxCommands;

/* An event a wait registered with SetEventOnCompletion and stopped waiting
 * for. The fence still signals it, so it is closed only once it has. */
typedef struct BdxZombie {
    HANDLE event;
    uint64_t value;
} BdxZombie;

/* Shared by a submitted batch and its fence so execution telemetry fires
 * once, whichever side sees completion first. Only while telemetry is on. */
typedef struct BdxExecRecord {
    atomic_uint refs;
    atomic_bool recorded;
    uint64_t submitNs;
} BdxExecRecord;

/* The mipmap pipeline of one render-target format and texture dimension. */
typedef struct BdxMipState {
    DXGI_FORMAT format;
    uint32_t dimension;
    ID3D12PipelineState* state;
} BdxMipState;

struct BtrcGpuDevice {
    IDXGIFactory4* factory;
    IDXGIAdapter1* adapter;
    ID3D12Device* device;
    ID3D12CommandQueue* queue;
    ID3D12Fence* fence;
    BtrcGpuDeviceInfo info;
    bool warp;
    bool uma;
    bool tearing; /* DXGI_FEATURE_PRESENT_ALLOW_TEARING */
    UINT viewIncrement;
    UINT samplerIncrement;
    UINT rtvIncrement;
    UINT dsvIncrement;
    /* The sampler a sampled texture bound without one uses. */
    ID3D12DescriptorHeap* defaultSampler;
    ID3D12CommandSignature* dispatchSignature;
    /* What batch_generate_mipmaps draws with, made on first use. */
    ID3D12RootSignature* mipRoot;
    struct BdxMipState* mipStates;
    uint32_t mipStateCount;
    uint32_t mipStateCapacity;
    atomic_uint_fast64_t submitted;
    atomic_uint_fast64_t allocatedBytes;
    atomic_bool lost;
    CRITICAL_SECTION zombieLock;
    bool zombieLockReady;
    BdxZombie* zombies;
    uint32_t zombieCount;
    uint32_t zombieCapacity;
    BdxChunk* freeChunks;
    BdxPage* freeViewPages;
    BdxPage* freeSamplerPages;
    BdxCommands* freeCommands;
    /* Submitted batches whose work has not been seen to complete, oldest first. */
    BtrcGpuBatch* pendingHead;
    BtrcGpuBatch* pendingTail;
    /* Counts batch encodings; a resource remembers the last one that touched
     * it, which tells the encoder a buffer starts this batch in COMMON. */
    uint64_t encodings;
};

struct BtrcGpuBuffer {
    BdxObject object;
    BtrcGpuDevice* device;
    ID3D12Resource* resource;
    D3D12_GPU_VIRTUAL_ADDRESS address;
    uint64_t size;
    uint64_t allocated;
    uint32_t storage;
    void* contents;
    /* Upload and readback heaps never change state. */
    bool fixed;
    BdxTrack track;
    uint64_t encoding;
};

/* A render-target or depth-stencil view of one mip of one layer. */
typedef struct BdxTarget {
    uint32_t mip;
    uint32_t layer;
    ID3D12DescriptorHeap* heap;
} BdxTarget;

typedef struct BdxFormat {
    DXGI_FORMAT typed;    /* render-target, depth-stencil and copy format */
    DXGI_FORMAT typeless; /* resource format when views differ, else UNKNOWN */
    DXGI_FORMAT srv;
    DXGI_FORMAT uav;
    uint32_t texelSize;
    bool depth;
    bool stencil;
} BdxFormat;

struct BtrcGpuTexture {
    BdxObject object;
    BtrcGpuDevice* device;
    BtrcGpuSurface* surface; /* the swapchain that owns the buffer, or NULL */
    ID3D12Resource* resource;
    BtrcGpuTextureDescriptor descriptor;
    const BdxFormat* format;
    DXGI_FORMAT resourceFormat;
    uint32_t layers; /* array layers; 1 for a 3D texture */
    uint32_t mips;
    uint32_t planes; /* 2 for depth with stencil */
    uint64_t allocated;
    /* CPU-only views: the SRV at 0 and the UAV at 1. */
    ID3D12DescriptorHeap* views;
    bool hasSrv;
    bool hasUav;
    BdxTarget* targets;
    uint32_t targetCount;
    uint32_t targetCapacity;
    BdxTrack* tracks; /* mips * layers records */
    uint64_t encoding;
};

struct BtrcGpuSampler {
    BdxObject object;
    BtrcGpuDevice* device;
    ID3D12DescriptorHeap* heap; /* one CPU-only sampler descriptor */
};

/* Where one binding row of a stage goes in the root signature. */
typedef struct BdxRow {
    uint32_t param;   /* root SRV or UAV of a buffer or the uniform block */
    uint32_t table;   /* index in the stage's SRV/UAV table */
    uint32_t sampler; /* index in the stage's sampler table */
} BdxRow;

/* One stage of a pipeline. The binding rows are copied: the descriptor the
 * front passes for a specialized variant does not outlive the call. */
typedef struct BdxStage {
    BtrcGpuBindingDescriptor bindings[BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t bindingCount;
    bool hasUniforms;
    uint32_t uniformSize;
    uint32_t constantParam;
    uint32_t constantCount;
    uint32_t* constants; /* DWORD 4 + i holds specialization value i */
    uint32_t tableParam; /* UINT32_MAX for none */
    uint32_t tableCount;
    uint32_t samplerParam;
    uint32_t samplerCount;
    BdxRow rows[BTRC_GPU_MAX_BINDING_SLOTS];
} BdxStage;

struct BtrcGpuPipeline {
    BdxObject object;
    BtrcGpuDevice* device;
    ID3D12RootSignature* root;
    ID3D12PipelineState* state;
    bool render;
    /* Compute: index 0. Render: the vertex stage at 0, the pixel stage at 1. */
    uint32_t stageCount;
    BdxStage stages[2];
    D3D_PRIMITIVE_TOPOLOGY topology;
    uint32_t vertexBufferCount;
    uint32_t strides[BTRC_GPU_MAX_VERTEX_BUFFERS];
    /* ExecuteIndirect signatures that also set the first vertex and instance
     * root constants: [0] plain draws, [1] indexed. Made on first use. */
    ID3D12CommandSignature* drawSignatures[2];
};

struct BtrcGpuFence {
    BtrcGpuDevice* device;
    uint64_t value;
    BdxExecRecord* execRecord;
};

/* ------------------------------------------------------------------ */
/* Errors and small helpers                                            */
/* ------------------------------------------------------------------ */

static void bdx_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* format, ...) {
    if (error == NULL) { return; }
    error->status = status;
    va_list arguments;
    va_start(arguments, format);
    vsnprintf(error->message, sizeof error->message, format, arguments);
    va_end(arguments);
}

static BtrcGpuStatus bdx_status(HRESULT result) {
    if (result == E_OUTOFMEMORY) { return BTRC_GPU_OUT_OF_MEMORY; }
    if (bdx_removed(result)) { return BTRC_GPU_DEVICE_LOST; }
    if (result == DXGI_ERROR_UNSUPPORTED || result == E_NOTIMPL || result == E_NOINTERFACE) { return BTRC_GPU_UNSUPPORTED; }
    if (result == DXGI_ERROR_WAS_STILL_DRAWING) { return BTRC_GPU_TIMEOUT; }
    return BTRC_GPU_INTERNAL;
}

/* Reports a failed Direct3D or DXGI call by name and HRESULT. A removed
 * device is remembered, so every fence of the device reports the failure. */
static bool bdx_check(BtrcGpuDevice* device, HRESULT result, const char* what, BtrcGpuError* error) {
    if (SUCCEEDED(result)) { return true; }
    if (device != NULL && bdx_removed(result)) { atomic_store(&device->lost, true); }
    BtrcGpuStatus status = bdx_status(result);
    if (status != BTRC_GPU_TIMEOUT) { btrcGpuTelemetryEmitError((int32_t)status); }
    bdx_fail(error, status, "Direct3D 12: %s failed: HRESULT 0x%08X (%s)", what, (unsigned)result, bdx_result_name(result));
    return false;
}

static uint64_t bdx_now_ns(void) {
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&counter);
    uint64_t ticks = (uint64_t)counter.QuadPart;
    uint64_t rate = (uint64_t)frequency.QuadPart;
    if (rate == 0ull) { return 0ull; }
    return (ticks / rate) * 1000000000ull + ((ticks % rate) * 1000000000ull) / rate;
}

static BdxExecRecord* bdx_exec_record_create(uint64_t submitNs) {
    BdxExecRecord* record = calloc(1u, sizeof *record);
    if (record == NULL) { return NULL; }
    atomic_init(&record->refs, 2u);
    atomic_init(&record->recorded, false);
    record->submitNs = submitNs;
    return record;
}

static void bdx_exec_record_complete(BdxExecRecord* record, bool hadError) {
    if (record == NULL) { return; }
    if (!atomic_exchange_explicit(&record->recorded, true, memory_order_acq_rel)) {
        uint64_t nowNs = bdx_now_ns();
        btrcGpuTelemetryEmitExecution(nowNs >= record->submitNs ? nowNs - record->submitNs : 0ull, hadError);
    }
}

static void bdx_exec_record_release(BdxExecRecord* record) {
    if (record == NULL) { return; }
    if (atomic_fetch_sub_explicit(&record->refs, 1u, memory_order_acq_rel) == 1u) { free(record); }
}

static void bdx_memory_add(BtrcGpuDevice* device, uint64_t bytes) {
    if (bytes == 0u) { return; }
    uint64_t live = (uint64_t)atomic_fetch_add_explicit(&device->allocatedBytes, (uint_fast64_t)bytes, memory_order_relaxed) + bytes;
    btrcGpuTelemetryEmitMemory(live);
}

static void bdx_memory_remove(BtrcGpuDevice* device, uint64_t bytes) {
    if (bytes == 0u) { return; }
    uint_fast64_t current = atomic_load_explicit(&device->allocatedBytes, memory_order_relaxed);
    uint_fast64_t next = 0u;
    do {
        next = current >= (uint_fast64_t)bytes ? current - (uint_fast64_t)bytes : 0u;
    } while (!atomic_compare_exchange_weak_explicit(&device->allocatedBytes, &current, next, memory_order_relaxed, memory_order_relaxed));
    btrcGpuTelemetryEmitMemory((uint64_t)next);
}

/* Returns `items` with room for `needed` records, or NULL (leaving `items`
 * valid) when memory runs out. */
static void* bdx_grow(void* items, uint32_t* capacity, uint32_t needed, size_t itemSize) {
    if (needed <= *capacity) { return items; }
    uint32_t grown = *capacity == 0 ? 8u : *capacity * 2u;
    while (grown < needed) { grown *= 2u; }
    void* moved = realloc(items, (size_t)grown * itemSize);
    if (moved != NULL) { *capacity = grown; }
    return moved;
}

static uint64_t bdx_align(uint64_t value, uint64_t alignment) { return (value + alignment - 1u) / alignment * alignment; }

static uint32_t bdx_mip_extent(uint32_t extent, uint32_t level) {
    uint32_t reduced = extent >> level;
    return reduced > 0 ? reduced : 1u;
}

/* The start of a descriptor heap. The C vtable returns the handle through
 * an out parameter. */
static D3D12_CPU_DESCRIPTOR_HANDLE bdx_heap_cpu(ID3D12DescriptorHeap* heap) {
    D3D12_CPU_DESCRIPTOR_HANDLE handle;
    heap->lpVtbl->GetCPUDescriptorHandleForHeapStart(heap, &handle);
    return handle;
}

static D3D12_GPU_DESCRIPTOR_HANDLE bdx_heap_gpu(ID3D12DescriptorHeap* heap) {
    D3D12_GPU_DESCRIPTOR_HANDLE handle;
    heap->lpVtbl->GetGPUDescriptorHandleForHeapStart(heap, &handle);
    return handle;
}

static D3D12_CPU_DESCRIPTOR_HANDLE bdx_cpu_offset(D3D12_CPU_DESCRIPTOR_HANDLE handle, uint32_t index, UINT increment) {
    handle.ptr += (SIZE_T)index * increment;
    return handle;
}

static bool bdx_descriptor_heap(BtrcGpuDevice* device, D3D12_DESCRIPTOR_HEAP_TYPE type, uint32_t count, bool shaderVisible, ID3D12DescriptorHeap** heap, BtrcGpuError* error) {
    D3D12_DESCRIPTOR_HEAP_DESC desc = {
        .Type = type,
        .NumDescriptors = count,
        .Flags = shaderVisible ? D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE : D3D12_DESCRIPTOR_HEAP_FLAG_NONE,
    };
    return bdx_check(device, ID3D12Device_CreateDescriptorHeap(device->device, &desc, &bdx_IID_ID3D12DescriptorHeap, (void**)heap), "ID3D12Device::CreateDescriptorHeap", error);
}

/* ------------------------------------------------------------------ */
/* Formats                                                             */
/* ------------------------------------------------------------------ */

static const BdxFormat bdx_formats[] = {
    [BTRC_GPU_FORMAT_UNDEFINED] = {DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_UNKNOWN, 0u, false, false},
    [BTRC_GPU_FORMAT_R8_UNORM] = {DXGI_FORMAT_R8_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R8_UNORM, DXGI_FORMAT_R8_UNORM, 1u, false, false},
    [BTRC_GPU_FORMAT_RG8_UNORM] = {DXGI_FORMAT_R8G8_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R8G8_UNORM, DXGI_FORMAT_R8G8_UNORM, 2u, false, false},
    [BTRC_GPU_FORMAT_RGBA8_UNORM] = {DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_R8G8B8A8_UNORM, 4u, false, false},
    /* An sRGB texture a shader stores to is made typeless: UAVs have no sRGB
     * formats, so its UAV is the UNORM view of the same bits. */
    [BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB] = {DXGI_FORMAT_R8G8B8A8_UNORM_SRGB, DXGI_FORMAT_R8G8B8A8_TYPELESS, DXGI_FORMAT_R8G8B8A8_UNORM_SRGB, DXGI_FORMAT_R8G8B8A8_UNORM, 4u, false, false},
    [BTRC_GPU_FORMAT_BGRA8_UNORM] = {DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_B8G8R8A8_UNORM, 4u, false, false},
    [BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB] = {DXGI_FORMAT_B8G8R8A8_UNORM_SRGB, DXGI_FORMAT_B8G8R8A8_TYPELESS, DXGI_FORMAT_B8G8R8A8_UNORM_SRGB, DXGI_FORMAT_B8G8R8A8_UNORM, 4u, false, false},
    /* Red in the low bits, as Vulkan's A2B10G10R10 pack. */
    [BTRC_GPU_FORMAT_RGB10A2_UNORM] = {DXGI_FORMAT_R10G10B10A2_UNORM, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R10G10B10A2_UNORM, DXGI_FORMAT_R10G10B10A2_UNORM, 4u, false, false},
    [BTRC_GPU_FORMAT_R16_UINT] = {DXGI_FORMAT_R16_UINT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R16_UINT, DXGI_FORMAT_R16_UINT, 2u, false, false},
    [BTRC_GPU_FORMAT_R16_FLOAT] = {DXGI_FORMAT_R16_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R16_FLOAT, DXGI_FORMAT_R16_FLOAT, 2u, false, false},
    [BTRC_GPU_FORMAT_RG16_FLOAT] = {DXGI_FORMAT_R16G16_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R16G16_FLOAT, DXGI_FORMAT_R16G16_FLOAT, 4u, false, false},
    [BTRC_GPU_FORMAT_RGBA16_FLOAT] = {DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_R16G16B16A16_FLOAT, 8u, false, false},
    [BTRC_GPU_FORMAT_R32_UINT] = {DXGI_FORMAT_R32_UINT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R32_UINT, DXGI_FORMAT_R32_UINT, 4u, false, false},
    [BTRC_GPU_FORMAT_R32_SINT] = {DXGI_FORMAT_R32_SINT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R32_SINT, DXGI_FORMAT_R32_SINT, 4u, false, false},
    [BTRC_GPU_FORMAT_R32_FLOAT] = {DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_R32_FLOAT, 4u, false, false},
    [BTRC_GPU_FORMAT_RG32_FLOAT] = {DXGI_FORMAT_R32G32_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R32G32_FLOAT, DXGI_FORMAT_R32G32_FLOAT, 8u, false, false},
    [BTRC_GPU_FORMAT_RGBA32_FLOAT] = {DXGI_FORMAT_R32G32B32A32_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R32G32B32A32_FLOAT, DXGI_FORMAT_R32G32B32A32_FLOAT, 16u, false, false},
    /* Depth textures are typeless so one resource has a depth view and a
     * shader view of its depth plane. */
    [BTRC_GPU_FORMAT_DEPTH32_FLOAT] = {DXGI_FORMAT_D32_FLOAT, DXGI_FORMAT_R32_TYPELESS, DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_UNKNOWN, 4u, true, false},
    [BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8] = {DXGI_FORMAT_D32_FLOAT_S8X24_UINT, DXGI_FORMAT_R32G8X24_TYPELESS, DXGI_FORMAT_R32_FLOAT_X8X24_TYPELESS, DXGI_FORMAT_UNKNOWN, 4u, true, true},
};

static const BdxFormat* bdx_format(uint32_t format) {
    if (format >= sizeof bdx_formats / sizeof bdx_formats[0]) { return &bdx_formats[0]; }
    return &bdx_formats[format];
}

static D3D12_COMPARISON_FUNC bdx_compare(uint32_t compare) {
    switch (compare) {
        case BTRC_GPU_COMPARE_NEVER: return D3D12_COMPARISON_FUNC_NEVER;
        case BTRC_GPU_COMPARE_LESS: return D3D12_COMPARISON_FUNC_LESS;
        case BTRC_GPU_COMPARE_EQUAL: return D3D12_COMPARISON_FUNC_EQUAL;
        case BTRC_GPU_COMPARE_LESS_EQUAL: return D3D12_COMPARISON_FUNC_LESS_EQUAL;
        case BTRC_GPU_COMPARE_GREATER: return D3D12_COMPARISON_FUNC_GREATER;
        case BTRC_GPU_COMPARE_NOT_EQUAL: return D3D12_COMPARISON_FUNC_NOT_EQUAL;
        case BTRC_GPU_COMPARE_GREATER_EQUAL: return D3D12_COMPARISON_FUNC_GREATER_EQUAL;
        default: return D3D12_COMPARISON_FUNC_ALWAYS;
    }
}

/* ------------------------------------------------------------------ */
/* Device                                                              */
/* ------------------------------------------------------------------ */

static void bdx_collect(BtrcGpuDevice* device);
static void bdx_batch_retire(BtrcGpuBatch* batch);
static void bdx_device_close(BtrcGpuDevice* device);

static bool bdx_available(void) { return bdx_ready(); }

/* The adapter's description as UTF-8. */
static void bdx_adapter_name(const DXGI_ADAPTER_DESC1* description, char* name, size_t size) {
    int written = WideCharToMultiByte(CP_UTF8, 0, description->Description, -1, name, (int)size, NULL, NULL);
    if (written <= 0) { snprintf(name, size, "Direct3D 12 adapter %04x:%04x", (unsigned)description->VendorId, (unsigned)description->DeviceId); }
    name[size - 1] = '\0';
}

/* Creates the device on `adapter`; false when it offers no feature level 11.0. */
static bool bdx_try_adapter(BtrcGpuDevice* device, IDXGIAdapter1* adapter) {
    ID3D12Device* created = NULL;
    HRESULT result = bdx.CreateDevice((IUnknown*)(void*)adapter, D3D_FEATURE_LEVEL_11_0, &bdx_IID_ID3D12Device, (void**)&created);
    if (FAILED(result) || created == NULL) { return false; }
    device->device = created;
    device->adapter = adapter;
    return true;
}

/* Hardware adapter number `ordinal` in EnumAdapters1 order, or NULL. */
static IDXGIAdapter1* bdx_hardware_adapter(IDXGIFactory4* factory, uint32_t ordinal) {
    uint32_t seen = 0;
    for (UINT index = 0;; index++) {
        IDXGIAdapter1* adapter = NULL;
        if (IDXGIFactory4_EnumAdapters1(factory, index, &adapter) != S_OK || adapter == NULL) { return NULL; }
        DXGI_ADAPTER_DESC1 description;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(adapter, &description)) && (description.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0) {
            if (seen++ == ordinal) { return adapter; }
        }
        IDXGIAdapter1_Release(adapter);
    }
}

/* Chooses the adapter and creates the ID3D12Device: the hardware ordinal the
 * descriptor names, else the first hardware adapter by GPU preference that
 * creates a feature level 11.0 device, else WARP. */
static bool bdx_choose(BtrcGpuDevice* device, const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    bool forceWarp = bdx_env_enabled("BTRC_GPU_D3D12_WARP");
    if (!forceWarp && descriptor->deviceIndex >= 0) {
        IDXGIAdapter1* adapter = bdx_hardware_adapter(device->factory, (uint32_t)descriptor->deviceIndex);
        if (adapter == NULL) {
            bdx_fail(error, BTRC_GPU_UNAVAILABLE, "Direct3D 12: there is no hardware adapter %d", (int)descriptor->deviceIndex);
            return false;
        }
        if (!bdx_try_adapter(device, adapter)) {
            IDXGIAdapter1_Release(adapter);
            bdx_fail(error, BTRC_GPU_UNAVAILABLE, "Direct3D 12: D3D12CreateDevice refused hardware adapter %d at feature level 11.0", (int)descriptor->deviceIndex);
            return false;
        }
        return true;
    }
    if (!forceWarp) {
        IDXGIFactory6* ordered = NULL;
        if (SUCCEEDED(IDXGIFactory4_QueryInterface(device->factory, &bdx_IID_IDXGIFactory6, (void**)&ordered)) && ordered != NULL) {
            DXGI_GPU_PREFERENCE preference = descriptor->preferLowPower ? DXGI_GPU_PREFERENCE_MINIMUM_POWER : DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE;
            for (UINT index = 0; device->device == NULL; index++) {
                IDXGIAdapter1* adapter = NULL;
                if (IDXGIFactory6_EnumAdapterByGpuPreference(ordered, index, preference, &bdx_IID_IDXGIAdapter1, (void**)&adapter) != S_OK || adapter == NULL) { break; }
                DXGI_ADAPTER_DESC1 description;
                bool hardware = SUCCEEDED(IDXGIAdapter1_GetDesc1(adapter, &description)) && (description.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0;
                if (!hardware || !bdx_try_adapter(device, adapter)) { IDXGIAdapter1_Release(adapter); }
            }
            IDXGIFactory6_Release(ordered);
        }
        for (uint32_t ordinal = 0; device->device == NULL; ordinal++) {
            IDXGIAdapter1* adapter = bdx_hardware_adapter(device->factory, ordinal);
            if (adapter == NULL) { break; }
            if (!bdx_try_adapter(device, adapter)) { IDXGIAdapter1_Release(adapter); }
        }
        if (device->device != NULL) { return true; }
    }
    IDXGIAdapter1* warp = NULL;
    HRESULT result = IDXGIFactory4_EnumWarpAdapter(device->factory, &bdx_IID_IDXGIAdapter1, (void**)&warp);
    if (!bdx_check(device, result, "IDXGIFactory4::EnumWarpAdapter", error)) { return false; }
    if (!bdx_try_adapter(device, warp)) {
        IDXGIAdapter1_Release(warp);
        bdx_fail(error, BTRC_GPU_UNAVAILABLE, "Direct3D 12: no hardware adapter and not WARP creates a feature level 11.0 device");
        return false;
    }
    device->warp = true;
    return true;
}

/* The largest sample count every render format this backend uses supports. */
static uint32_t bdx_max_samples(BtrcGpuDevice* device) {
    const DXGI_FORMAT formats[] = {DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_D32_FLOAT};
    for (uint32_t count = 8u; count > 1u; count /= 2u) {
        bool every = true;
        for (uint32_t index = 0; index < sizeof formats / sizeof formats[0] && every; index++) {
            D3D12_FEATURE_DATA_MULTISAMPLE_QUALITY_LEVELS levels = {.Format = formats[index], .SampleCount = count};
            every = SUCCEEDED(ID3D12Device_CheckFeatureSupport(device->device, D3D12_FEATURE_MULTISAMPLE_QUALITY_LEVELS, &levels, sizeof levels)) && levels.NumQualityLevels > 0;
        }
        if (every) { return count; }
    }
    return 1u;
}

static BtrcGpuDevice* bdx_device_open(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    if (!bdx_ready()) {
        bdx_fail(error, BTRC_GPU_UNAVAILABLE, "Direct3D 12: %s", bdx.failure);
        return NULL;
    }
    BtrcGpuDevice* device = calloc(1, sizeof *device);
    if (device == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory opening the device");
        return NULL;
    }
    atomic_init(&device->submitted, 0);
    atomic_init(&device->allocatedBytes, 0);
    atomic_init(&device->lost, false);
    InitializeCriticalSection(&device->zombieLock);
    device->zombieLockReady = true;
    if (!bdx_check(NULL, bdx.CreateFactory2(0, &bdx_IID_IDXGIFactory4, (void**)&device->factory), "CreateDXGIFactory2", error) || !bdx_choose(device, descriptor, error)) {
        bdx_device_close(device);
        return NULL;
    }

    D3D12_COMMAND_QUEUE_DESC queue = {.Type = D3D12_COMMAND_LIST_TYPE_DIRECT, .Priority = D3D12_COMMAND_QUEUE_PRIORITY_NORMAL};
    D3D12_INDIRECT_ARGUMENT_DESC dispatch = {.Type = D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH};
    D3D12_COMMAND_SIGNATURE_DESC signature = {.ByteStride = 12u, .NumArgumentDescs = 1, .pArgumentDescs = &dispatch};
    bool created = bdx_check(device, ID3D12Device_CreateCommandQueue(device->device, &queue, &bdx_IID_ID3D12CommandQueue, (void**)&device->queue), "ID3D12Device::CreateCommandQueue", error)
        && bdx_check(device, ID3D12Device_CreateFence(device->device, 0, D3D12_FENCE_FLAG_NONE, &bdx_IID_ID3D12Fence, (void**)&device->fence), "ID3D12Device::CreateFence", error)
        && bdx_check(device, ID3D12Device_CreateCommandSignature(device->device, &signature, NULL, &bdx_IID_ID3D12CommandSignature, (void**)&device->dispatchSignature), "ID3D12Device::CreateCommandSignature", error)
        && bdx_descriptor_heap(device, D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER, 1, false, &device->defaultSampler, error);
    if (!created) {
        bdx_device_close(device);
        return NULL;
    }
    device->viewIncrement = ID3D12Device_GetDescriptorHandleIncrementSize(device->device, D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
    device->samplerIncrement = ID3D12Device_GetDescriptorHandleIncrementSize(device->device, D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
    device->rtvIncrement = ID3D12Device_GetDescriptorHandleIncrementSize(device->device, D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    device->dsvIncrement = ID3D12Device_GetDescriptorHandleIncrementSize(device->device, D3D12_DESCRIPTOR_HEAP_TYPE_DSV);
    D3D12_SAMPLER_DESC linear = {
        .Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR,
        .AddressU = D3D12_TEXTURE_ADDRESS_MODE_CLAMP,
        .AddressV = D3D12_TEXTURE_ADDRESS_MODE_CLAMP,
        .AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP,
        .MaxAnisotropy = 1,
        .ComparisonFunc = D3D12_COMPARISON_FUNC_NEVER,
        .MaxLOD = D3D12_FLOAT32_MAX,
    };
    ID3D12Device_CreateSampler(device->device, &linear, bdx_heap_cpu(device->defaultSampler));

    IDXGIFactory5* factory5 = NULL;
    if (SUCCEEDED(IDXGIFactory4_QueryInterface(device->factory, &bdx_IID_IDXGIFactory5, (void**)&factory5)) && factory5 != NULL) {
        BOOL tearing = FALSE;
        device->tearing = SUCCEEDED(IDXGIFactory5_CheckFeatureSupport(factory5, DXGI_FEATURE_PRESENT_ALLOW_TEARING, &tearing, sizeof tearing)) && tearing;
        IDXGIFactory5_Release(factory5);
    }

    /* What the adapter offers. */
    D3D12_FEATURE_DATA_ARCHITECTURE architecture = {.NodeIndex = 0};
    if (SUCCEEDED(ID3D12Device_CheckFeatureSupport(device->device, D3D12_FEATURE_ARCHITECTURE, &architecture, sizeof architecture))) { device->uma = architecture.UMA != FALSE; }
    D3D12_FEATURE_DATA_GPU_VIRTUAL_ADDRESS_SUPPORT addresses;
    memset(&addresses, 0, sizeof addresses);
    uint32_t resourceBits = 32u;
    if (SUCCEEDED(ID3D12Device_CheckFeatureSupport(device->device, D3D12_FEATURE_GPU_VIRTUAL_ADDRESS_SUPPORT, &addresses, sizeof addresses)) && addresses.MaxGPUVirtualAddressBitsPerResource > 0) {
        resourceBits = addresses.MaxGPUVirtualAddressBitsPerResource < 63u ? addresses.MaxGPUVirtualAddressBitsPerResource : 63u;
    }
    DXGI_ADAPTER_DESC1 description;
    memset(&description, 0, sizeof description);
    IDXGIAdapter1_GetDesc1(device->adapter, &description);

    BtrcGpuDeviceInfo* info = &device->info;
    info->backend = BTRC_GPU_BACKEND_D3D12;
    bdx_adapter_name(&description, info->name, sizeof info->name);
    /* DXBC (shader model 5.0) carries no 16-bit, 64-bit or byte storage, so
     * those features are absent whatever the adapter offers. A typed UAV
     * store never names its format in the shader: storage textures are
     * formatless by construction. */
    uint32_t features = BTRC_GPU_FEATURE_RENDER | BTRC_GPU_FEATURE_INDIRECT | BTRC_GPU_FEATURE_FORMATLESS_STORAGE;
    if (device->uma) { features |= BTRC_GPU_FEATURE_UNIFIED_MEMORY; }
    info->features = features;
    uint64_t dedicated = (uint64_t)description.DedicatedVideoMemory;
    uint64_t shared = (uint64_t)description.SharedSystemMemory;
    info->totalMemory = dedicated > 0u ? dedicated : shared;
    uint64_t pool = dedicated > shared ? dedicated : shared;
    uint64_t addressable = 1ull << resourceBits;
    info->maxBufferSize = pool > 0u && pool < addressable ? pool : addressable;
    /* Raw buffer loads and stores address bytes with 32-bit offsets. */
    uint64_t binding = 0xFFFFFFFCull;
    info->maxBufferBindingSize = binding < info->maxBufferSize ? binding : info->maxBufferSize;
    info->maxUniformBlockSize = 128ull * 1024ull * 1024ull;
    info->maxTextureDimension2D = D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION;
    info->maxTextureDimension3D = D3D12_REQ_TEXTURE3D_U_V_OR_W_DIMENSION;
    info->maxTextureArrayLayers = D3D12_REQ_TEXTURE2D_ARRAY_AXIS_DIMENSION;
    info->maxSampleCount = bdx_max_samples(device);
    info->maxWorkgroupTotal = D3D12_CS_THREAD_GROUP_MAX_THREADS_PER_GROUP;
    info->maxWorkgroupsPerDimension = D3D12_CS_DISPATCH_MAX_THREAD_GROUPS_PER_DIMENSION;

    if ((descriptor->requiredFeatures & ~features) != 0) {
        bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: device '%s' lacks required features 0x%x", info->name, (unsigned)(descriptor->requiredFeatures & ~features));
        bdx_device_close(device);
        return NULL;
    }
    return device;
}

/* Closes the events timed-out waits left once the fence has set them. With
 * `all`, closes every one: the device is idle or gone. */
static void bdx_reap_zombies(BtrcGpuDevice* device, bool all) {
    if (!device->zombieLockReady) { return; }
    EnterCriticalSection(&device->zombieLock);
    uint32_t kept = 0;
    for (uint32_t index = 0; index < device->zombieCount; index++) {
        BdxZombie zombie = device->zombies[index];
        if (all || WaitForSingleObject(zombie.event, 0) == WAIT_OBJECT_0) {
            CloseHandle(zombie.event);
        } else {
            device->zombies[kept++] = zombie;
        }
    }
    device->zombieCount = kept;
    LeaveCriticalSection(&device->zombieLock);
}

static void bdx_chunk_free(BtrcGpuDevice* device, BdxChunk* chunk) {
    ID3D12Resource_Release(chunk->resource);
    bdx_memory_remove(device, chunk->size);
    free(chunk);
}

static void bdx_pages_free(BdxPage* page) {
    while (page != NULL) {
        BdxPage* next = page->next;
        ID3D12DescriptorHeap_Release(page->heap);
        free(page);
        page = next;
    }
}

static BtrcGpuFenceState bdx_wait_value(BtrcGpuDevice* device, uint64_t value, uint64_t timeoutNanoseconds, BtrcGpuError* error);

static void bdx_device_close(BtrcGpuDevice* device) {
    if (device == NULL) { return; }
    if (device->fence != NULL) {
        bdx_wait_value(device, atomic_load(&device->submitted), UINT64_MAX, NULL);
        while (device->pendingHead != NULL) { bdx_batch_retire(device->pendingHead); }
    }
    while (device->freeChunks != NULL) {
        BdxChunk* chunk = device->freeChunks;
        device->freeChunks = chunk->next;
        bdx_chunk_free(device, chunk);
    }
    bdx_pages_free(device->freeViewPages);
    bdx_pages_free(device->freeSamplerPages);
    while (device->freeCommands != NULL) {
        BdxCommands* commands = device->freeCommands;
        device->freeCommands = commands->next;
        ID3D12GraphicsCommandList_Release(commands->list);
        ID3D12CommandAllocator_Release(commands->allocator);
        free(commands);
    }
    if (device->dispatchSignature != NULL) { ID3D12CommandSignature_Release(device->dispatchSignature); }
    for (uint32_t index = 0; index < device->mipStateCount; index++) { ID3D12PipelineState_Release(device->mipStates[index].state); }
    free(device->mipStates);
    if (device->mipRoot != NULL) { ID3D12RootSignature_Release(device->mipRoot); }
    if (device->defaultSampler != NULL) { ID3D12DescriptorHeap_Release(device->defaultSampler); }
    if (device->fence != NULL) { ID3D12Fence_Release(device->fence); }
    if (device->queue != NULL) { ID3D12CommandQueue_Release(device->queue); }
    if (device->device != NULL) { ID3D12Device_Release(device->device); }
    if (device->adapter != NULL) { IDXGIAdapter1_Release(device->adapter); }
    if (device->factory != NULL) { IDXGIFactory4_Release(device->factory); }
    /* The fence is gone, so nothing signals the remaining events any more. */
    bdx_reap_zombies(device, true);
    if (device->zombieLockReady) { DeleteCriticalSection(&device->zombieLock); }
    free(device->zombies);
    free(device);
}

static void bdx_device_info(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info) { *info = device->info; }

/* The fence's completed value, or false when the device was removed (the
 * fence then reads UINT64_MAX). */
static bool bdx_completed(BtrcGpuDevice* device, uint64_t* completed) {
    if (atomic_load(&device->lost)) { return false; }
    uint64_t value = ID3D12Fence_GetCompletedValue(device->fence);
    if (value == UINT64_MAX && FAILED(ID3D12Device_GetDeviceRemovedReason(device->device))) {
        atomic_store(&device->lost, true);
        return false;
    }
    *completed = value;
    return true;
}

static BtrcGpuFenceState bdx_lost(BtrcGpuDevice* device, BtrcGpuError* error) {
    HRESULT reason = ID3D12Device_GetDeviceRemovedReason(device->device);
    btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_DEVICE_LOST);
    bdx_fail(error, BTRC_GPU_DEVICE_LOST, "Direct3D 12: the device was removed: HRESULT 0x%08X (%s)", (unsigned)reason, bdx_result_name(reason));
    return BTRC_GPU_FENCE_FAILED;
}

/* Waits for the fence to reach `value` until the deadline. PENDING when the
 * time runs out. Any thread: each wait registers its own event. */
static BtrcGpuFenceState bdx_wait_value(BtrcGpuDevice* device, uint64_t value, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    uint64_t completed = 0;
    if (!bdx_completed(device, &completed)) { return bdx_lost(device, error); }
    if (completed >= value) { return BTRC_GPU_FENCE_SIGNALED; }
    if (timeoutNanoseconds == 0u) { return BTRC_GPU_FENCE_PENDING; }
    HANDLE event = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (event == NULL) {
        bdx_fail(error, BTRC_GPU_INTERNAL, "Direct3D 12: CreateEventW failed (error %lu)", (unsigned long)GetLastError());
        return BTRC_GPU_FENCE_FAILED;
    }
    HRESULT result = ID3D12Fence_SetEventOnCompletion(device->fence, value, event);
    if (FAILED(result)) {
        CloseHandle(event);
        bdx_check(device, result, "ID3D12Fence::SetEventOnCompletion", error);
        return BTRC_GPU_FENCE_FAILED;
    }
    uint64_t start = bdx_now_ns();
    for (;;) {
        DWORD milliseconds = INFINITE;
        if (timeoutNanoseconds != UINT64_MAX) {
            uint64_t elapsed = bdx_now_ns() - start;
            uint64_t remaining = elapsed < timeoutNanoseconds ? timeoutNanoseconds - elapsed : 0u;
            uint64_t rounded = (remaining + 999999u) / 1000000u;
            milliseconds = rounded < 0xFFFFFFFEull ? (DWORD)rounded : 0xFFFFFFFEu;
        }
        DWORD waited = WaitForSingleObject(event, milliseconds);
        if (waited == WAIT_OBJECT_0) {
            CloseHandle(event);
            if (!bdx_completed(device, &completed)) { return bdx_lost(device, error); }
            return BTRC_GPU_FENCE_SIGNALED;
        }
        bool expired = waited == WAIT_TIMEOUT && (timeoutNanoseconds != UINT64_MAX && bdx_now_ns() - start >= timeoutNanoseconds);
        if (waited == WAIT_TIMEOUT && !expired) { continue; }
        /* The fence keeps the registration: close the event once it fires. */
        bool parked = false;
        EnterCriticalSection(&device->zombieLock);
        BdxZombie* grown = bdx_grow(device->zombies, &device->zombieCapacity, device->zombieCount + 1, sizeof *device->zombies);
        if (grown != NULL) {
            device->zombies = grown;
            device->zombies[device->zombieCount++] = (BdxZombie){event, value};
            parked = true;
        }
        LeaveCriticalSection(&device->zombieLock);
        if (!parked) {
            /* No room to remember it: keep the handle open rather than let the
             * fence signal a handle value Windows may have reused. */
            (void)event;
        }
        if (waited == WAIT_TIMEOUT) { return BTRC_GPU_FENCE_PENDING; }
        bdx_fail(error, BTRC_GPU_INTERNAL, "Direct3D 12: WaitForSingleObject failed (error %lu)", (unsigned long)GetLastError());
        return BTRC_GPU_FENCE_FAILED;
    }
}

static bool bdx_device_wait_idle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    BtrcGpuFenceState state = bdx_wait_value(device, atomic_load(&device->submitted), timeoutNanoseconds, error);
    if (state == BTRC_GPU_FENCE_PENDING) { bdx_fail(error, BTRC_GPU_TIMEOUT, "Direct3D 12: submitted work did not finish in time"); }
    return state == BTRC_GPU_FENCE_SIGNALED;
}

/* ------------------------------------------------------------------ */
/* Buffers                                                             */
/* ------------------------------------------------------------------ */

static D3D12_RESOURCE_DESC bdx_buffer_desc(uint64_t size, D3D12_RESOURCE_FLAGS flags) {
    return (D3D12_RESOURCE_DESC){
        .Dimension = D3D12_RESOURCE_DIMENSION_BUFFER,
        .Width = size,
        .Height = 1,
        .DepthOrArraySize = 1,
        .MipLevels = 1,
        .Format = DXGI_FORMAT_UNKNOWN,
        .SampleDesc = {1, 0},
        .Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
        .Flags = flags,
    };
}

/* Creates a committed buffer in the heap a storage mode names and maps it
 * when the host addresses it. */
static bool bdx_buffer_allocate(BtrcGpuBuffer* buffer, uint32_t storage, BtrcGpuError* error) {
    BtrcGpuDevice* device = buffer->device;
    D3D12_HEAP_PROPERTIES heap = {.Type = D3D12_HEAP_TYPE_DEFAULT};
    D3D12_RESOURCE_STATES initial = D3D12_RESOURCE_STATE_COMMON;
    D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    if (storage == BTRC_GPU_STORAGE_SHARED) {
        /* Write-back pages in the CPU's pool: coherent for both sides, and
         * unlike an upload heap it can be a UAV and a copy destination. */
        heap.Type = D3D12_HEAP_TYPE_CUSTOM;
        heap.CPUPageProperty = D3D12_CPU_PAGE_PROPERTY_WRITE_BACK;
        heap.MemoryPoolPreference = D3D12_MEMORY_POOL_L0;
    } else if (storage == BTRC_GPU_STORAGE_UPLOAD) {
        heap.Type = D3D12_HEAP_TYPE_UPLOAD;
        initial = D3D12_RESOURCE_STATE_GENERIC_READ;
        flags = D3D12_RESOURCE_FLAG_NONE;
        buffer->fixed = true;
    } else if (storage == BTRC_GPU_STORAGE_READBACK) {
        heap.Type = D3D12_HEAP_TYPE_READBACK;
        initial = D3D12_RESOURCE_STATE_COPY_DEST;
        flags = D3D12_RESOURCE_FLAG_NONE;
        buffer->fixed = true;
    }
    /* Raw views and root descriptors address whole DWORDs. */
    uint64_t size = bdx_align(buffer->size, 4u);
    D3D12_RESOURCE_DESC desc = bdx_buffer_desc(size, flags);
    if (!bdx_check(device, ID3D12Device_CreateCommittedResource(device->device, &heap, D3D12_HEAP_FLAG_NONE, &desc, initial, NULL, &bdx_IID_ID3D12Resource, (void**)&buffer->resource), "ID3D12Device::CreateCommittedResource (buffer)", error)) {
        return false;
    }
    buffer->track.state = initial;
    buffer->address = ID3D12Resource_GetGPUVirtualAddress(buffer->resource);
    if (storage != BTRC_GPU_STORAGE_DEVICE) {
        D3D12_RANGE none = {0, 0};
        HRESULT result = ID3D12Resource_Map(buffer->resource, 0, storage == BTRC_GPU_STORAGE_UPLOAD ? &none : NULL, &buffer->contents);
        if (!bdx_check(device, result, "ID3D12Resource::Map", error)) {
            ID3D12Resource_Release(buffer->resource);
            buffer->resource = NULL;
            return false;
        }
    }
    buffer->allocated = size;
    bdx_memory_add(device, size);
    return true;
}

static BtrcGpuBuffer* bdx_buffer_create(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuBuffer* buffer = calloc(1, sizeof *buffer);
    if (buffer == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a buffer");
        return NULL;
    }
    buffer->object.kind = BDX_KIND_BUFFER;
    buffer->device = device;
    buffer->size = descriptor->size;
    buffer->storage = descriptor->storage;
    if (!bdx_buffer_allocate(buffer, descriptor->storage, error)) {
        free(buffer);
        return NULL;
    }
    return buffer;
}

/* Direct3D 12 can open a heap over host memory only at 64 KiB granularity
 * and not over read-only pages, which is what mapped files are; the device
 * reports no BTRC_GPU_FEATURE_HOST_NO_COPY and the front copies instead. */
static BtrcGpuBuffer* bdx_buffer_wrap_host(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error) {
    (void)descriptor;
    (void)bytes;
    (void)release;
    (void)context;
    bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: device '%s' cannot share host memory without a copy", device->info.name);
    return NULL;
}

static void bdx_buffer_free(BtrcGpuBuffer* buffer) {
    if (buffer->resource != NULL) {
        if (buffer->contents != NULL) { ID3D12Resource_Unmap(buffer->resource, 0, NULL); }
        ID3D12Resource_Release(buffer->resource);
    }
    bdx_memory_remove(buffer->device, buffer->allocated);
    free(buffer);
}

static void bdx_buffer_destroy(BtrcGpuBuffer* buffer) {
    if (buffer == NULL) { return; }
    bdx_collect(buffer->device);
    if (buffer->object.uses == 0) {
        bdx_buffer_free(buffer);
    } else {
        buffer->object.destroyed = true;
    }
}

static void* bdx_buffer_contents(BtrcGpuBuffer* buffer) { return buffer->contents; }

/* SHARED and UPLOAD memory is coherent: nothing to flush. */
static void bdx_buffer_did_modify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size) {
    (void)buffer;
    (void)offset;
    (void)size;
}

/* ------------------------------------------------------------------ */
/* Textures and samplers                                               */
/* ------------------------------------------------------------------ */

static bool bdx_volume(const BtrcGpuTexture* texture) { return texture->descriptor.dimension == BTRC_GPU_TEXTURE_3D; }

static void bdx_texture_free(BtrcGpuTexture* texture) {
    for (uint32_t index = 0; index < texture->targetCount; index++) { ID3D12DescriptorHeap_Release(texture->targets[index].heap); }
    if (texture->views != NULL) { ID3D12DescriptorHeap_Release(texture->views); }
    if (texture->resource != NULL) { ID3D12Resource_Release(texture->resource); }
    bdx_memory_remove(texture->device, texture->allocated);
    free(texture->targets);
    free(texture->tracks);
    free(texture);
}

/* Fills in what every texture has once its resource exists: the state
 * records and the shader views its usage asks for. */
static bool bdx_texture_finish(BtrcGpuTexture* texture, BtrcGpuError* error) {
    BtrcGpuDevice* device = texture->device;
    texture->tracks = calloc((size_t)texture->mips * texture->layers, sizeof *texture->tracks);
    if (texture->tracks == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a texture");
        return false;
    }
    const BtrcGpuTextureDescriptor* descriptor = &texture->descriptor;
    bool multisampled = descriptor->sampleCount > 1u;
    texture->hasSrv = (descriptor->usage & BTRC_GPU_TEXTURE_SAMPLED) != 0 && !multisampled;
    texture->hasUav = (descriptor->usage & BTRC_GPU_TEXTURE_STORAGE) != 0 && !multisampled && !texture->format->depth;
    if (!texture->hasSrv && !texture->hasUav) { return true; }
    if (!bdx_descriptor_heap(device, D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, 2, false, &texture->views, error)) { return false; }
    D3D12_CPU_DESCRIPTOR_HANDLE start = bdx_heap_cpu(texture->views);
    if (texture->hasSrv) {
        D3D12_SHADER_RESOURCE_VIEW_DESC srv;
        memset(&srv, 0, sizeof srv);
        srv.Format = texture->format->srv;
        srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        if (descriptor->dimension == BTRC_GPU_TEXTURE_3D) {
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE3D;
            srv.Texture3D.MipLevels = texture->mips;
        } else if (descriptor->dimension == BTRC_GPU_TEXTURE_2D_ARRAY) {
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
            srv.Texture2DArray.MipLevels = texture->mips;
            srv.Texture2DArray.ArraySize = texture->layers;
        } else {
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
            srv.Texture2D.MipLevels = texture->mips;
        }
        ID3D12Device_CreateShaderResourceView(device->device, texture->resource, &srv, start);
    }
    if (texture->hasUav) {
        /* A storage texture is written at mip 0, every layer or slice. */
        D3D12_UNORDERED_ACCESS_VIEW_DESC uav;
        memset(&uav, 0, sizeof uav);
        uav.Format = texture->format->uav;
        if (descriptor->dimension == BTRC_GPU_TEXTURE_3D) {
            uav.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE3D;
            uav.Texture3D.WSize = descriptor->depthOrLayers;
        } else if (descriptor->dimension == BTRC_GPU_TEXTURE_2D_ARRAY) {
            uav.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE2DARRAY;
            uav.Texture2DArray.ArraySize = texture->layers;
        } else {
            uav.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE2D;
        }
        ID3D12Device_CreateUnorderedAccessView(device->device, texture->resource, NULL, &uav, bdx_cpu_offset(start, 1, device->viewIncrement));
    }
    return true;
}

/* Bytes the texture occupies, for memory telemetry. */
static uint64_t bdx_texture_bytes(const BtrcGpuTexture* texture) {
    const BtrcGpuTextureDescriptor* descriptor = &texture->descriptor;
    uint64_t total = 0;
    for (uint32_t level = 0; level < texture->mips; level++) {
        uint64_t depth = bdx_volume(texture) ? bdx_mip_extent(descriptor->depthOrLayers, level) : texture->layers;
        total += (uint64_t)bdx_mip_extent(descriptor->width, level) * bdx_mip_extent(descriptor->height, level) * depth;
    }
    return total * texture->format->texelSize * (texture->planes == 2u ? 2u : 1u) * descriptor->sampleCount;
}

static BtrcGpuTexture* bdx_texture_create(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error) {
    const BdxFormat* format = bdx_format(descriptor->format);
    BtrcGpuTexture* texture = calloc(1, sizeof *texture);
    if (texture == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a texture");
        return NULL;
    }
    texture->object.kind = BDX_KIND_TEXTURE;
    texture->device = device;
    texture->descriptor = *descriptor;
    texture->descriptor.label = NULL;
    texture->format = format;
    texture->mips = descriptor->mipLevels;
    bool volume = descriptor->dimension == BTRC_GPU_TEXTURE_3D;
    texture->layers = volume ? 1u : descriptor->depthOrLayers;
    texture->planes = format->stencil ? 2u : 1u;
    bool storage = (descriptor->usage & BTRC_GPU_TEXTURE_STORAGE) != 0;
    texture->resourceFormat = format->depth || (storage && format->typeless != DXGI_FORMAT_UNKNOWN) ? format->typeless : format->typed;
    D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE;
    if ((descriptor->usage & BTRC_GPU_TEXTURE_RENDER_TARGET) != 0) { flags |= format->depth ? D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL : D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET; }
    if (storage && !format->depth && descriptor->sampleCount <= 1u) { flags |= D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS; }
    /* batch_generate_mipmaps renders each level from the one above it. */
    if (descriptor->mipLevels > 1u && !format->depth && descriptor->sampleCount <= 1u) { flags |= D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET; }
    D3D12_RESOURCE_DESC desc = {
        .Dimension = volume ? D3D12_RESOURCE_DIMENSION_TEXTURE3D : D3D12_RESOURCE_DIMENSION_TEXTURE2D,
        .Width = descriptor->width,
        .Height = descriptor->height,
        .DepthOrArraySize = (UINT16)descriptor->depthOrLayers,
        .MipLevels = (UINT16)descriptor->mipLevels,
        .Format = texture->resourceFormat,
        .SampleDesc = {descriptor->sampleCount > 0u ? descriptor->sampleCount : 1u, 0},
        .Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN,
        .Flags = flags,
    };
    D3D12_HEAP_PROPERTIES heap = {.Type = D3D12_HEAP_TYPE_DEFAULT};
    HRESULT result = ID3D12Device_CreateCommittedResource(device->device, &heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COMMON, NULL, &bdx_IID_ID3D12Resource, (void**)&texture->resource);
    if (!bdx_check(device, result, "ID3D12Device::CreateCommittedResource (texture)", error) || !bdx_texture_finish(texture, error)) {
        bdx_texture_free(texture);
        return NULL;
    }
    texture->allocated = bdx_texture_bytes(texture);
    bdx_memory_add(device, texture->allocated);
    return texture;
}

static void bdx_texture_destroy(BtrcGpuTexture* texture) {
    if (texture == NULL) { return; }
    bdx_collect(texture->device);
    if (texture->object.uses == 0) {
        bdx_texture_free(texture);
    } else {
        texture->object.destroyed = true;
    }
}

/* The render-target or depth-stencil view of one mip of one layer (or one
 * slice of a 3D texture). Views are made once and kept with the texture. */
static bool bdx_texture_target(BtrcGpuTexture* texture, uint32_t layer, uint32_t mip, D3D12_CPU_DESCRIPTOR_HANDLE* handle, BtrcGpuError* error) {
    for (uint32_t index = 0; index < texture->targetCount; index++) {
        if (texture->targets[index].layer == layer && texture->targets[index].mip == mip) {
            *handle = bdx_heap_cpu(texture->targets[index].heap);
            return true;
        }
    }
    BtrcGpuDevice* device = texture->device;
    BdxTarget* grown = bdx_grow(texture->targets, &texture->targetCapacity, texture->targetCount + 1, sizeof *texture->targets);
    if (grown == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating an attachment view");
        return false;
    }
    texture->targets = grown;
    bool depth = texture->format->depth;
    ID3D12DescriptorHeap* heap = NULL;
    if (!bdx_descriptor_heap(device, depth ? D3D12_DESCRIPTOR_HEAP_TYPE_DSV : D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1, false, &heap, error)) { return false; }
    *handle = bdx_heap_cpu(heap);
    bool multisampled = texture->descriptor.sampleCount > 1u;
    bool array = texture->descriptor.dimension == BTRC_GPU_TEXTURE_2D_ARRAY;
    if (depth) {
        D3D12_DEPTH_STENCIL_VIEW_DESC dsv;
        memset(&dsv, 0, sizeof dsv);
        dsv.Format = texture->format->typed;
        if (multisampled && array) {
            dsv.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2DMSARRAY;
            dsv.Texture2DMSArray.FirstArraySlice = layer;
            dsv.Texture2DMSArray.ArraySize = 1;
        } else if (multisampled) {
            dsv.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2DMS;
        } else if (array) {
            dsv.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2DARRAY;
            dsv.Texture2DArray.MipSlice = mip;
            dsv.Texture2DArray.FirstArraySlice = layer;
            dsv.Texture2DArray.ArraySize = 1;
        } else {
            dsv.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2D;
            dsv.Texture2D.MipSlice = mip;
        }
        ID3D12Device_CreateDepthStencilView(device->device, texture->resource, &dsv, *handle);
    } else {
        D3D12_RENDER_TARGET_VIEW_DESC rtv;
        memset(&rtv, 0, sizeof rtv);
        rtv.Format = texture->format->typed;
        if (bdx_volume(texture)) {
            rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE3D;
            rtv.Texture3D.MipSlice = mip;
            rtv.Texture3D.FirstWSlice = layer;
            rtv.Texture3D.WSize = 1;
        } else if (multisampled && array) {
            rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2DMSARRAY;
            rtv.Texture2DMSArray.FirstArraySlice = layer;
            rtv.Texture2DMSArray.ArraySize = 1;
        } else if (multisampled) {
            rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2DMS;
        } else if (array) {
            rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2DARRAY;
            rtv.Texture2DArray.MipSlice = mip;
            rtv.Texture2DArray.FirstArraySlice = layer;
            rtv.Texture2DArray.ArraySize = 1;
        } else {
            rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2D;
            rtv.Texture2D.MipSlice = mip;
        }
        ID3D12Device_CreateRenderTargetView(device->device, texture->resource, &rtv, *handle);
    }
    texture->targets[texture->targetCount++] = (BdxTarget){mip, layer, heap};
    return true;
}

static D3D12_TEXTURE_ADDRESS_MODE bdx_address(uint32_t mode) {
    if (mode == BTRC_GPU_ADDRESS_REPEAT) { return D3D12_TEXTURE_ADDRESS_MODE_WRAP; }
    if (mode == BTRC_GPU_ADDRESS_MIRROR_REPEAT) { return D3D12_TEXTURE_ADDRESS_MODE_MIRROR; }
    return D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
}

static BtrcGpuSampler* bdx_sampler_create(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuSampler* sampler = calloc(1, sizeof *sampler);
    if (sampler == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a sampler");
        return NULL;
    }
    sampler->object.kind = BDX_KIND_SAMPLER;
    sampler->device = device;
    if (!bdx_descriptor_heap(device, D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER, 1, false, &sampler->heap, error)) {
        free(sampler);
        return NULL;
    }
    /* A basic filter is min << 4 | mag << 2 | mip, each 1 for linear. */
    uint32_t filter = (descriptor->minFilter == BTRC_GPU_FILTER_LINEAR ? 0x10u : 0u) | (descriptor->magFilter == BTRC_GPU_FILTER_LINEAR ? 0x4u : 0u) | (descriptor->mipFilter == BTRC_GPU_FILTER_LINEAR ? 0x1u : 0u);
    uint32_t anisotropy = descriptor->maxAnisotropy > D3D12_MAX_MAXANISOTROPY ? D3D12_MAX_MAXANISOTROPY : descriptor->maxAnisotropy;
    D3D12_SAMPLER_DESC desc = {
        .Filter = anisotropy > 1u ? D3D12_FILTER_ANISOTROPIC : (D3D12_FILTER)filter,
        .AddressU = bdx_address(descriptor->addressU),
        .AddressV = bdx_address(descriptor->addressV),
        .AddressW = bdx_address(descriptor->addressW),
        .MaxAnisotropy = anisotropy > 1u ? anisotropy : 1u,
        .ComparisonFunc = D3D12_COMPARISON_FUNC_NEVER,
        .MaxLOD = D3D12_FLOAT32_MAX,
    };
    ID3D12Device_CreateSampler(device->device, &desc, bdx_heap_cpu(sampler->heap));
    return sampler;
}

static void bdx_sampler_free(BtrcGpuSampler* sampler) {
    ID3D12DescriptorHeap_Release(sampler->heap);
    free(sampler);
}

static void bdx_sampler_destroy(BtrcGpuSampler* sampler) {
    if (sampler == NULL) { return; }
    bdx_collect(sampler->device);
    if (sampler->object.uses == 0) {
        bdx_sampler_free(sampler);
    } else {
        sampler->object.destroyed = true;
    }
}

/* ------------------------------------------------------------------ */
/* Pipelines                                                           */
/* ------------------------------------------------------------------ */

/* The DXBC payload of a descriptor. */
static bool bdx_bytecode(const BtrcGpuShaderDescriptor* shader, D3D12_SHADER_BYTECODE* bytecode, BtrcGpuError* error) {
    for (uint32_t index = 0; index < shader->payloadCount; index++) {
        const BtrcGpuShaderPayload* payload = &shader->payloads[index];
        if (payload->format != BTRC_GPU_PAYLOAD_DXBC || payload->data == NULL || payload->size == 0u) { continue; }
        bytecode->pShaderBytecode = payload->data;
        bytecode->BytecodeLength = (SIZE_T)payload->size;
        return true;
    }
    btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SHADER_REJECTED);
    bdx_fail(error, BTRC_GPU_SHADER_REJECTED, "Direct3D 12: shader '%s' has no DXBC payload", shader->name != NULL ? shader->name : "");
    return false;
}

/* Collects one stage's root parameters (docs/design/gpu-d3d12.md, 4.2): the
 * root constants at b0; a root SRV or UAV per buffer and the uniform block,
 * in slot order; one table of every texture SRV and UAV in slot order; one
 * table of samplers. Ranges live in `ranges`, which outlives serialization. */
typedef struct BdxRootBuilder {
    D3D12_ROOT_PARAMETER params[BDX_ROOT_DWORDS];
    D3D12_DESCRIPTOR_RANGE ranges[4u * BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t paramCount;
    uint32_t rangeCount;
    uint32_t dwords;
} BdxRootBuilder;

static bool bdx_root_stage(BdxRootBuilder* builder, BdxStage* stage, const BtrcGpuShaderDescriptor* shader, D3D12_SHADER_VISIBILITY visibility, BtrcGpuError* error) {
    uint32_t count = shader->bindingCount < BTRC_GPU_MAX_BINDING_SLOTS ? shader->bindingCount : BTRC_GPU_MAX_BINDING_SLOTS;
    stage->bindingCount = count;
    stage->uniformSize = shader->uniformSize;
    for (uint32_t index = 0; index < count; index++) {
        stage->bindings[index] = shader->bindings[index];
        stage->bindings[index].name = NULL;
        if (shader->bindings[index].kind == BTRC_GPU_BINDING_UNIFORM_BLOCK) { stage->hasUniforms = true; }
    }
    /* Rows in slot order. */
    uint32_t order[BTRC_GPU_MAX_BINDING_SLOTS];
    for (uint32_t index = 0; index < count; index++) { order[index] = index; }
    for (uint32_t index = 1; index < count; index++) {
        uint32_t row = order[index];
        uint32_t at = index;
        while (at > 0 && shader->bindings[order[at - 1]].slot > shader->bindings[row].slot) {
            order[at] = order[at - 1];
            at--;
        }
        order[at] = row;
    }
    uint32_t specializations = shader->specializationCount;
    stage->constantCount = 4u * (1u + (specializations + 3u) / 4u);
    stage->constants = calloc(stage->constantCount, sizeof *stage->constants);
    if (stage->constants == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a root signature");
        return false;
    }
    for (uint32_t index = 0; index < specializations && shader->specializationValues != NULL; index++) {
        uint64_t value = shader->specializationValues[index];
        bool boolean = shader->specializationTypes != NULL && shader->specializationTypes[index] == BTRC_GPU_SPECIALIZE_BOOL;
        stage->constants[4u + index] = boolean ? (value != 0u ? 1u : 0u) : (uint32_t)value;
    }
    if (builder->paramCount >= BDX_ROOT_DWORDS) { goto full; }
    stage->constantParam = builder->paramCount;
    D3D12_ROOT_PARAMETER* constants = &builder->params[builder->paramCount++];
    memset(constants, 0, sizeof *constants);
    constants->ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    constants->Constants.ShaderRegister = 0;
    constants->Constants.RegisterSpace = 0;
    constants->Constants.Num32BitValues = stage->constantCount;
    constants->ShaderVisibility = visibility;
    builder->dwords += stage->constantCount;

    for (uint32_t index = 0; index < count; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[order[index]];
        if (binding->kind != BTRC_GPU_BINDING_UNIFORM_BLOCK && binding->kind != BTRC_GPU_BINDING_BUFFER) { continue; }
        if (builder->paramCount >= BDX_ROOT_DWORDS) { goto full; }
        stage->rows[order[index]].param = builder->paramCount;
        D3D12_ROOT_PARAMETER* param = &builder->params[builder->paramCount++];
        memset(param, 0, sizeof *param);
        bool writes = binding->kind == BTRC_GPU_BINDING_BUFFER && binding->access != BTRC_GPU_ACCESS_READ;
        param->ParameterType = writes ? D3D12_ROOT_PARAMETER_TYPE_UAV : D3D12_ROOT_PARAMETER_TYPE_SRV;
        param->Descriptor.ShaderRegister = binding->slot;
        param->Descriptor.RegisterSpace = 0;
        param->ShaderVisibility = visibility;
        builder->dwords += 2u;
    }

    uint32_t first = builder->rangeCount;
    stage->tableParam = UINT32_MAX;
    stage->tableCount = 0;
    for (uint32_t index = 0; index < count; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[order[index]];
        bool view = binding->kind == BTRC_GPU_BINDING_TEXTURE || binding->kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE;
        if (!view && binding->kind != BTRC_GPU_BINDING_STORAGE_TEXTURE) { continue; }
        stage->rows[order[index]].table = stage->tableCount++;
        builder->ranges[builder->rangeCount++] = (D3D12_DESCRIPTOR_RANGE){
            .RangeType = view ? D3D12_DESCRIPTOR_RANGE_TYPE_SRV : D3D12_DESCRIPTOR_RANGE_TYPE_UAV,
            .NumDescriptors = 1,
            .BaseShaderRegister = binding->slot,
            .RegisterSpace = 0,
            .OffsetInDescriptorsFromTableStart = D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND,
        };
    }
    if (stage->tableCount > 0) {
        if (builder->paramCount >= BDX_ROOT_DWORDS) { goto full; }
        stage->tableParam = builder->paramCount;
        D3D12_ROOT_PARAMETER* param = &builder->params[builder->paramCount++];
        memset(param, 0, sizeof *param);
        param->ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        param->DescriptorTable.NumDescriptorRanges = stage->tableCount;
        param->DescriptorTable.pDescriptorRanges = &builder->ranges[first];
        param->ShaderVisibility = visibility;
        builder->dwords += 1u;
    }

    first = builder->rangeCount;
    stage->samplerParam = UINT32_MAX;
    stage->samplerCount = 0;
    for (uint32_t index = 0; index < count; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[order[index]];
        if (binding->kind != BTRC_GPU_BINDING_SAMPLER && binding->kind != BTRC_GPU_BINDING_SAMPLED_TEXTURE) { continue; }
        stage->rows[order[index]].sampler = stage->samplerCount++;
        /* A sampled texture at slot s samples with s{s + 1}. */
        builder->ranges[builder->rangeCount++] = (D3D12_DESCRIPTOR_RANGE){
            .RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER,
            .NumDescriptors = 1,
            .BaseShaderRegister = binding->kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE ? binding->slot + 1u : binding->slot,
            .RegisterSpace = 0,
            .OffsetInDescriptorsFromTableStart = D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND,
        };
    }
    if (stage->samplerCount > 0) {
        if (builder->paramCount >= BDX_ROOT_DWORDS) { goto full; }
        stage->samplerParam = builder->paramCount;
        D3D12_ROOT_PARAMETER* param = &builder->params[builder->paramCount++];
        memset(param, 0, sizeof *param);
        param->ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        param->DescriptorTable.NumDescriptorRanges = stage->samplerCount;
        param->DescriptorTable.pDescriptorRanges = &builder->ranges[first];
        param->ShaderVisibility = visibility;
        builder->dwords += 1u;
    }
    if (builder->dwords <= BDX_ROOT_DWORDS) { return true; }
full:
    bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: shader '%s' needs a root signature larger than %u DWORDs", shader->name != NULL ? shader->name : "", BDX_ROOT_DWORDS);
    return false;
}

/* Serializes the collected parameters (root signature version 1.0) and
 * creates the root signature. */
static bool bdx_root_signature(BtrcGpuDevice* device, const BdxRootBuilder* builder, D3D12_ROOT_SIGNATURE_FLAGS flags, const D3D12_STATIC_SAMPLER_DESC* samplers, uint32_t samplerCount, ID3D12RootSignature** root, BtrcGpuError* error) {
    D3D12_ROOT_SIGNATURE_DESC desc = {
        .NumParameters = builder->paramCount,
        .pParameters = builder->params,
        .NumStaticSamplers = samplerCount,
        .pStaticSamplers = samplers,
        .Flags = flags,
    };
    ID3DBlob* blob = NULL;
    ID3DBlob* message = NULL;
    HRESULT result = bdx.SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, &message);
    if (FAILED(result)) {
        const char* text = message != NULL ? (const char*)ID3D10Blob_GetBufferPointer(message) : "";
        bdx_fail(error, bdx_status(result) == BTRC_GPU_INTERNAL ? BTRC_GPU_UNSUPPORTED : bdx_status(result), "Direct3D 12: D3D12SerializeRootSignature failed: HRESULT 0x%08X (%s) %.120s", (unsigned)result, bdx_result_name(result), text);
        if (message != NULL) { ID3D10Blob_Release(message); }
        if (blob != NULL) { ID3D10Blob_Release(blob); }
        return false;
    }
    if (message != NULL) { ID3D10Blob_Release(message); }
    result = ID3D12Device_CreateRootSignature(device->device, 0, ID3D10Blob_GetBufferPointer(blob), ID3D10Blob_GetBufferSize(blob), &bdx_IID_ID3D12RootSignature, (void**)root);
    ID3D10Blob_Release(blob);
    return bdx_check(device, result, "ID3D12Device::CreateRootSignature", error);
}

static void bdx_pipeline_free(BtrcGpuPipeline* pipeline) {
    for (uint32_t index = 0; index < 2; index++) {
        free(pipeline->stages[index].constants);
        if (pipeline->drawSignatures[index] != NULL) { ID3D12CommandSignature_Release(pipeline->drawSignatures[index]); }
    }
    if (pipeline->state != NULL) { ID3D12PipelineState_Release(pipeline->state); }
    if (pipeline->root != NULL) { ID3D12RootSignature_Release(pipeline->root); }
    free(pipeline);
}

static void bdx_pipeline_destroy(BtrcGpuPipeline* pipeline) {
    if (pipeline == NULL) { return; }
    bdx_collect(pipeline->device);
    if (pipeline->object.uses == 0) {
        bdx_pipeline_free(pipeline);
    } else {
        pipeline->object.destroyed = true;
    }
}

/* A refused pipeline state names the shaders: the bytecode is the likely
 * cause, so E_INVALIDARG reads as a refused payload. */
static bool bdx_check_pipeline(BtrcGpuDevice* device, HRESULT result, const char* what, const char* names, BtrcGpuError* error) {
    if (SUCCEEDED(result)) { return true; }
    if (result != E_INVALIDARG) { return bdx_check(device, result, what, error); }
    btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SHADER_REJECTED);
    bdx_fail(error, BTRC_GPU_SHADER_REJECTED, "Direct3D 12: %s refused the DXBC of %s: HRESULT 0x%08X (E_INVALIDARG)", what, names, (unsigned)result);
    return false;
}

static BtrcGpuPipeline* bdx_pipeline_begin(BtrcGpuDevice* device, bool render, BtrcGpuError* error) {
    BtrcGpuPipeline* pipeline = calloc(1, sizeof *pipeline);
    if (pipeline == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a pipeline");
        return NULL;
    }
    pipeline->object.kind = BDX_KIND_PIPELINE;
    pipeline->device = device;
    pipeline->render = render;
    pipeline->stageCount = render ? 2u : 1u;
    return pipeline;
}

static BtrcGpuPipeline* bdx_compute_pipeline_create(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error) {
    D3D12_SHADER_BYTECODE bytecode;
    if (!bdx_bytecode(shader, &bytecode, error)) { return NULL; }
    BtrcGpuPipeline* pipeline = bdx_pipeline_begin(device, false, error);
    if (pipeline == NULL) { return NULL; }
    BdxRootBuilder builder;
    memset(&builder, 0, sizeof builder);
    if (!bdx_root_stage(&builder, &pipeline->stages[0], shader, D3D12_SHADER_VISIBILITY_ALL, error) || !bdx_root_signature(device, &builder, D3D12_ROOT_SIGNATURE_FLAG_NONE, NULL, 0, &pipeline->root, error)) {
        bdx_pipeline_free(pipeline);
        return NULL;
    }
    D3D12_COMPUTE_PIPELINE_STATE_DESC desc = {.pRootSignature = pipeline->root, .CS = bytecode};
    HRESULT result = ID3D12Device_CreateComputePipelineState(device->device, &desc, &bdx_IID_ID3D12PipelineState, (void**)&pipeline->state);
    char names[160];
    snprintf(names, sizeof names, "compute shader '%.100s'", shader->name != NULL ? shader->name : "");
    if (!bdx_check_pipeline(device, result, "ID3D12Device::CreateComputePipelineState", names, error)) {
        bdx_pipeline_free(pipeline);
        return NULL;
    }
    return pipeline;
}

static DXGI_FORMAT bdx_vertex_format(uint32_t format) {
    static const DXGI_FORMAT formats[] = {
        [BTRC_GPU_VERTEX_FLOAT] = DXGI_FORMAT_R32_FLOAT,
        [BTRC_GPU_VERTEX_FLOAT2] = DXGI_FORMAT_R32G32_FLOAT,
        [BTRC_GPU_VERTEX_FLOAT3] = DXGI_FORMAT_R32G32B32_FLOAT,
        [BTRC_GPU_VERTEX_FLOAT4] = DXGI_FORMAT_R32G32B32A32_FLOAT,
        [BTRC_GPU_VERTEX_INT] = DXGI_FORMAT_R32_SINT,
        [BTRC_GPU_VERTEX_INT2] = DXGI_FORMAT_R32G32_SINT,
        [BTRC_GPU_VERTEX_INT3] = DXGI_FORMAT_R32G32B32_SINT,
        [BTRC_GPU_VERTEX_INT4] = DXGI_FORMAT_R32G32B32A32_SINT,
        [BTRC_GPU_VERTEX_UINT] = DXGI_FORMAT_R32_UINT,
        [BTRC_GPU_VERTEX_UINT2] = DXGI_FORMAT_R32G32_UINT,
        [BTRC_GPU_VERTEX_UINT3] = DXGI_FORMAT_R32G32B32_UINT,
        [BTRC_GPU_VERTEX_UINT4] = DXGI_FORMAT_R32G32B32A32_UINT,
    };
    if (format >= sizeof formats / sizeof formats[0]) { return DXGI_FORMAT_UNKNOWN; }
    return formats[format];
}

static D3D12_STENCIL_OP bdx_stencil_operation(uint32_t operation) {
    switch (operation) {
        case BTRC_GPU_STENCIL_ZERO: return D3D12_STENCIL_OP_ZERO;
        case BTRC_GPU_STENCIL_REPLACE: return D3D12_STENCIL_OP_REPLACE;
        case BTRC_GPU_STENCIL_INCREMENT_CLAMP: return D3D12_STENCIL_OP_INCR_SAT;
        case BTRC_GPU_STENCIL_DECREMENT_CLAMP: return D3D12_STENCIL_OP_DECR_SAT;
        case BTRC_GPU_STENCIL_INVERT: return D3D12_STENCIL_OP_INVERT;
        case BTRC_GPU_STENCIL_INCREMENT_WRAP: return D3D12_STENCIL_OP_INCR;
        case BTRC_GPU_STENCIL_DECREMENT_WRAP: return D3D12_STENCIL_OP_DECR;
        default: return D3D12_STENCIL_OP_KEEP;
    }
}

static D3D12_DEPTH_STENCILOP_DESC bdx_stencil_face(const BtrcGpuStencilFace* face) {
    return (D3D12_DEPTH_STENCILOP_DESC){
        .StencilFailOp = bdx_stencil_operation(face->fail),
        .StencilDepthFailOp = bdx_stencil_operation(face->depthFail),
        .StencilPassOp = bdx_stencil_operation(face->pass),
        .StencilFunc = bdx_compare(face->compare),
    };
}

static D3D12_RENDER_TARGET_BLEND_DESC bdx_blend(uint32_t blend) {
    D3D12_RENDER_TARGET_BLEND_DESC state = {
        .BlendEnable = FALSE,
        .LogicOpEnable = FALSE,
        .SrcBlend = D3D12_BLEND_ONE,
        .DestBlend = D3D12_BLEND_ZERO,
        .BlendOp = D3D12_BLEND_OP_ADD,
        .SrcBlendAlpha = D3D12_BLEND_ONE,
        .DestBlendAlpha = D3D12_BLEND_ZERO,
        .BlendOpAlpha = D3D12_BLEND_OP_ADD,
        .LogicOp = D3D12_LOGIC_OP_NOOP,
        .RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL,
    };
    if (blend == BTRC_GPU_BLEND_ALPHA || blend == BTRC_GPU_BLEND_PREMULTIPLIED || blend == BTRC_GPU_BLEND_ADDITIVE) {
        state.BlendEnable = TRUE;
        state.SrcBlend = blend == BTRC_GPU_BLEND_ALPHA ? D3D12_BLEND_SRC_ALPHA : D3D12_BLEND_ONE;
        state.SrcBlendAlpha = D3D12_BLEND_ONE;
        state.DestBlend = blend == BTRC_GPU_BLEND_ADDITIVE ? D3D12_BLEND_ONE : D3D12_BLEND_INV_SRC_ALPHA;
        state.DestBlendAlpha = state.DestBlend;
    }
    return state;
}

static BtrcGpuPipeline* bdx_render_pipeline_create(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error) {
    D3D12_SHADER_BYTECODE vertexCode;
    D3D12_SHADER_BYTECODE pixelCode;
    if (!bdx_bytecode(descriptor->vertex, &vertexCode, error) || !bdx_bytecode(descriptor->pixel, &pixelCode, error)) { return NULL; }
    BtrcGpuPipeline* pipeline = bdx_pipeline_begin(device, true, error);
    if (pipeline == NULL) { return NULL; }
    BdxRootBuilder builder;
    memset(&builder, 0, sizeof builder);
    bool rooted = bdx_root_stage(&builder, &pipeline->stages[0], descriptor->vertex, D3D12_SHADER_VISIBILITY_VERTEX, error)
        && bdx_root_stage(&builder, &pipeline->stages[1], descriptor->pixel, D3D12_SHADER_VISIBILITY_PIXEL, error)
        && bdx_root_signature(device, &builder, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT, NULL, 0, &pipeline->root, error);
    if (!rooted) {
        bdx_pipeline_free(pipeline);
        return NULL;
    }

    /* Vertex attribute n is TEXCOORDn in the stage's input signature. */
    const BtrcGpuShaderDescriptor* vertex = descriptor->vertex;
    D3D12_INPUT_ELEMENT_DESC elements[BTRC_GPU_MAX_VERTEX_ATTRIBUTES];
    uint32_t attributeCount = vertex->attributeCount < BTRC_GPU_MAX_VERTEX_ATTRIBUTES ? vertex->attributeCount : BTRC_GPU_MAX_VERTEX_ATTRIBUTES;
    pipeline->vertexBufferCount = vertex->vertexBufferCount < BTRC_GPU_MAX_VERTEX_BUFFERS ? vertex->vertexBufferCount : BTRC_GPU_MAX_VERTEX_BUFFERS;
    for (uint32_t index = 0; index < pipeline->vertexBufferCount; index++) { pipeline->strides[index] = vertex->vertexBuffers[index].stride; }
    for (uint32_t index = 0; index < attributeCount; index++) {
        const BtrcGpuVertexAttribute* attribute = &vertex->attributes[index];
        bool instanced = attribute->buffer < pipeline->vertexBufferCount && vertex->vertexBuffers[attribute->buffer].step == BTRC_GPU_STEP_INSTANCE;
        elements[index] = (D3D12_INPUT_ELEMENT_DESC){
            .SemanticName = "TEXCOORD",
            .SemanticIndex = attribute->location,
            .Format = bdx_vertex_format(attribute->format),
            .InputSlot = attribute->buffer,
            .AlignedByteOffset = attribute->offset,
            .InputSlotClass = instanced ? D3D12_INPUT_CLASSIFICATION_PER_INSTANCE_DATA : D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,
            .InstanceDataStepRate = instanced ? 1u : 0u,
        };
    }

    D3D12_GRAPHICS_PIPELINE_STATE_DESC desc;
    memset(&desc, 0, sizeof desc);
    desc.pRootSignature = pipeline->root;
    desc.VS = vertexCode;
    desc.PS = pixelCode;
    desc.BlendState.AlphaToCoverageEnable = FALSE;
    desc.BlendState.IndependentBlendEnable = TRUE;
    for (uint32_t index = 0; index < 8u; index++) { desc.BlendState.RenderTarget[index] = bdx_blend(index < descriptor->colorTargetCount ? descriptor->blend[index] : BTRC_GPU_BLEND_NONE); }
    desc.SampleMask = UINT32_MAX;
    desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    desc.RasterizerState.CullMode = descriptor->cullMode == BTRC_GPU_CULL_FRONT ? D3D12_CULL_MODE_FRONT : descriptor->cullMode == BTRC_GPU_CULL_BACK ? D3D12_CULL_MODE_BACK : D3D12_CULL_MODE_NONE;
    /* Clip-space Y up and a top-left origin are native: winding on the target
     * reads as the source wrote it, one to one. */
    desc.RasterizerState.FrontCounterClockwise = descriptor->frontFace == BTRC_GPU_FRONT_COUNTER_CLOCKWISE ? TRUE : FALSE;
    desc.RasterizerState.DepthClipEnable = TRUE;
    desc.RasterizerState.MultisampleEnable = descriptor->sampleCount > 1u ? TRUE : FALSE;
    desc.RasterizerState.ConservativeRaster = D3D12_CONSERVATIVE_RASTERIZATION_MODE_OFF;
    const BdxFormat* depthFormat = bdx_format(descriptor->depthStencilFormat);
    bool depth = depthFormat->depth;
    desc.DepthStencilState.DepthEnable = depth && (descriptor->depthWrite || descriptor->depthCompare != BTRC_GPU_COMPARE_ALWAYS) ? TRUE : FALSE;
    desc.DepthStencilState.DepthWriteMask = depth && descriptor->depthWrite ? D3D12_DEPTH_WRITE_MASK_ALL : D3D12_DEPTH_WRITE_MASK_ZERO;
    desc.DepthStencilState.DepthFunc = bdx_compare(descriptor->depthCompare);
    desc.DepthStencilState.StencilEnable = depthFormat->stencil && descriptor->stencilEnabled ? TRUE : FALSE;
    desc.DepthStencilState.StencilReadMask = (UINT8)(descriptor->stencilReadMask & 0xFFu);
    desc.DepthStencilState.StencilWriteMask = (UINT8)(descriptor->stencilWriteMask & 0xFFu);
    desc.DepthStencilState.FrontFace = bdx_stencil_face(&descriptor->stencilFront);
    desc.DepthStencilState.BackFace = bdx_stencil_face(&descriptor->stencilBack);
    desc.InputLayout.pInputElementDescs = attributeCount > 0 ? elements : NULL;
    desc.InputLayout.NumElements = attributeCount;
    desc.IBStripCutValue = D3D12_INDEX_BUFFER_STRIP_CUT_VALUE_DISABLED;
    switch (descriptor->topology) {
        case BTRC_GPU_TOPOLOGY_LINE_LIST:
            desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_LINE;
            pipeline->topology = D3D_PRIMITIVE_TOPOLOGY_LINELIST;
            break;
        case BTRC_GPU_TOPOLOGY_POINT_LIST:
            desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_POINT;
            pipeline->topology = D3D_PRIMITIVE_TOPOLOGY_POINTLIST;
            break;
        case BTRC_GPU_TOPOLOGY_TRIANGLE_STRIP:
            desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
            pipeline->topology = D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP;
            break;
        default:
            desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
            pipeline->topology = D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST;
            break;
    }
    desc.NumRenderTargets = descriptor->colorTargetCount;
    for (uint32_t index = 0; index < descriptor->colorTargetCount && index < 8u; index++) { desc.RTVFormats[index] = bdx_format(descriptor->colorFormats[index])->typed; }
    desc.DSVFormat = depth ? depthFormat->typed : DXGI_FORMAT_UNKNOWN;
    desc.SampleDesc.Count = descriptor->sampleCount > 0u ? descriptor->sampleCount : 1u;
    desc.SampleDesc.Quality = 0;
    HRESULT result = ID3D12Device_CreateGraphicsPipelineState(device->device, &desc, &bdx_IID_ID3D12PipelineState, (void**)&pipeline->state);
    char names[200];
    snprintf(names, sizeof names, "vertex shader '%.80s' and pixel shader '%.80s'", vertex->name != NULL ? vertex->name : "", descriptor->pixel->name != NULL ? descriptor->pixel->name : "");
    if (!bdx_check_pipeline(device, result, "ID3D12Device::CreateGraphicsPipelineState", names, error)) {
        bdx_pipeline_free(pipeline);
        return NULL;
    }
    return pipeline;
}

/* The ExecuteIndirect signature of a render pipeline: two root constants
 * (the first vertex and first instance, cb0[0].xy) then the draw. */
static ID3D12CommandSignature* bdx_draw_signature(BtrcGpuPipeline* pipeline, bool indexed, BtrcGpuError* error) {
    ID3D12CommandSignature** slot = &pipeline->drawSignatures[indexed ? 1 : 0];
    if (*slot != NULL) { return *slot; }
    D3D12_INDIRECT_ARGUMENT_DESC arguments[2];
    memset(arguments, 0, sizeof arguments);
    arguments[0].Type = D3D12_INDIRECT_ARGUMENT_TYPE_CONSTANT;
    arguments[0].Constant.RootParameterIndex = pipeline->stages[0].constantParam;
    arguments[0].Constant.DestOffsetIn32BitValues = 0;
    arguments[0].Constant.Num32BitValuesToSet = 2;
    arguments[1].Type = indexed ? D3D12_INDIRECT_ARGUMENT_TYPE_DRAW_INDEXED : D3D12_INDIRECT_ARGUMENT_TYPE_DRAW;
    D3D12_COMMAND_SIGNATURE_DESC desc = {.ByteStride = indexed ? 28u : 24u, .NumArgumentDescs = 2, .pArgumentDescs = arguments};
    HRESULT result = ID3D12Device_CreateCommandSignature(pipeline->device->device, &desc, pipeline->root, &bdx_IID_ID3D12CommandSignature, (void**)slot);
    if (!bdx_check(pipeline->device, result, "ID3D12Device::CreateCommandSignature (draw)", error)) {
        *slot = NULL;
        return NULL;
    }
    return *slot;
}

/* Releases an object no batch references any more, if it was destroyed. */
static void bdx_object_unuse(BdxObject* object) {
    object->uses--;
    if (object->uses != 0 || !object->destroyed) { return; }
    switch (object->kind) {
        case BDX_KIND_BUFFER: bdx_buffer_free((BtrcGpuBuffer*)object); break;
        case BDX_KIND_TEXTURE: bdx_texture_free((BtrcGpuTexture*)object); break;
        case BDX_KIND_SAMPLER: bdx_sampler_free((BtrcGpuSampler*)object); break;
        default: bdx_pipeline_free((BtrcGpuPipeline*)object); break;
    }
}

/* The root signature of the mipmap shaders (D3D12Shaders.h): four root
 * constants at b0, a table holding the source level's SRV at t0, and a
 * static linear clamp sampler at s0, all for the pixel stage. */
static bool bdx_mip_root(BtrcGpuDevice* device, BtrcGpuError* error) {
    if (device->mipRoot != NULL) { return true; }
    BdxRootBuilder builder;
    memset(&builder, 0, sizeof builder);
    builder.paramCount = 2;
    builder.params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    builder.params[0].Constants.Num32BitValues = 4;
    builder.params[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    builder.ranges[0] = (D3D12_DESCRIPTOR_RANGE){.RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_SRV, .NumDescriptors = 1, .OffsetInDescriptorsFromTableStart = D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
    builder.params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    builder.params[1].DescriptorTable.NumDescriptorRanges = 1;
    builder.params[1].DescriptorTable.pDescriptorRanges = builder.ranges;
    builder.params[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    D3D12_STATIC_SAMPLER_DESC sampler = {
        .Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR,
        .AddressU = D3D12_TEXTURE_ADDRESS_MODE_CLAMP,
        .AddressV = D3D12_TEXTURE_ADDRESS_MODE_CLAMP,
        .AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP,
        .MaxAnisotropy = 1,
        .ComparisonFunc = D3D12_COMPARISON_FUNC_NEVER,
        .BorderColor = D3D12_STATIC_BORDER_COLOR_TRANSPARENT_BLACK,
        .MaxLOD = D3D12_FLOAT32_MAX,
        .ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL,
    };
    return bdx_root_signature(device, &builder, D3D12_ROOT_SIGNATURE_FLAG_NONE, &sampler, 1, &device->mipRoot, error);
}

/* The mipmap pipeline for a texture's view format and dimension. */
static ID3D12PipelineState* bdx_mip_pipeline(BtrcGpuDevice* device, const BtrcGpuTexture* texture, BtrcGpuError* error) {
    DXGI_FORMAT format = texture->format->typed;
    uint32_t dimension = texture->descriptor.dimension;
    for (uint32_t index = 0; index < device->mipStateCount; index++) {
        if (device->mipStates[index].format == format && device->mipStates[index].dimension == dimension) { return device->mipStates[index].state; }
    }
    if (!bdx_mip_root(device, error)) { return NULL; }
    BdxMipState* grown = bdx_grow(device->mipStates, &device->mipStateCapacity, device->mipStateCount + 1, sizeof *device->mipStates);
    if (grown == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a mipmap pipeline");
        return NULL;
    }
    device->mipStates = grown;
    D3D12_GRAPHICS_PIPELINE_STATE_DESC desc;
    memset(&desc, 0, sizeof desc);
    desc.pRootSignature = device->mipRoot;
    desc.VS = (D3D12_SHADER_BYTECODE){bdx_mip_vertex, sizeof bdx_mip_vertex};
    if (dimension == BTRC_GPU_TEXTURE_3D) {
        desc.PS = (D3D12_SHADER_BYTECODE){bdx_mip_pixel_3d, sizeof bdx_mip_pixel_3d};
    } else if (dimension == BTRC_GPU_TEXTURE_2D_ARRAY) {
        desc.PS = (D3D12_SHADER_BYTECODE){bdx_mip_pixel_array, sizeof bdx_mip_pixel_array};
    } else {
        desc.PS = (D3D12_SHADER_BYTECODE){bdx_mip_pixel_2d, sizeof bdx_mip_pixel_2d};
    }
    desc.BlendState.RenderTarget[0] = bdx_blend(BTRC_GPU_BLEND_NONE);
    desc.SampleMask = UINT32_MAX;
    desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    desc.RasterizerState.DepthClipEnable = TRUE;
    desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    desc.NumRenderTargets = 1;
    desc.RTVFormats[0] = format;
    desc.SampleDesc.Count = 1;
    ID3D12PipelineState* state = NULL;
    HRESULT result = ID3D12Device_CreateGraphicsPipelineState(device->device, &desc, &bdx_IID_ID3D12PipelineState, (void**)&state);
    if (!bdx_check_pipeline(device, result, "ID3D12Device::CreateGraphicsPipelineState", "the mipmap shaders", error)) { return NULL; }
    device->mipStates[device->mipStateCount++] = (BdxMipState){format, dimension, state};
    return state;
}

#include "D3D12Batch.h"
#include "D3D12Surface.h"

/* ------------------------------------------------------------------ */
/* The table                                                           */
/* ------------------------------------------------------------------ */

static const BtrcGpuDriver bdx_driver = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .backend = BTRC_GPU_BACKEND_D3D12,
    .name = "d3d12",
    .available = bdx_available,
    .device_open = bdx_device_open,
    .device_close = bdx_device_close,
    .device_info = bdx_device_info,
    .device_wait_idle = bdx_device_wait_idle,
    .buffer_create = bdx_buffer_create,
    .buffer_wrap_host = bdx_buffer_wrap_host,
    .buffer_destroy = bdx_buffer_destroy,
    .buffer_contents = bdx_buffer_contents,
    .buffer_did_modify = bdx_buffer_did_modify,
    .texture_create = bdx_texture_create,
    .texture_destroy = bdx_texture_destroy,
    .sampler_create = bdx_sampler_create,
    .sampler_destroy = bdx_sampler_destroy,
    .compute_pipeline_create = bdx_compute_pipeline_create,
    .render_pipeline_create = bdx_render_pipeline_create,
    .pipeline_destroy = bdx_pipeline_destroy,
    .batch_begin = bdx_batch_begin,
    .batch_discard = bdx_batch_discard,
    .batch_submit = bdx_batch_submit,
    .batch_dispatch = bdx_batch_dispatch,
    .batch_dispatch_indirect = bdx_batch_dispatch_indirect,
    .batch_copy_buffer = bdx_batch_copy_buffer,
    .batch_copy_texture = bdx_batch_copy_texture,
    .batch_copy_buffer_to_texture = bdx_batch_copy_buffer_to_texture,
    .batch_copy_texture_to_buffer = bdx_batch_copy_texture_to_buffer,
    .batch_generate_mipmaps = bdx_batch_generate_mipmaps,
    .batch_render_begin = bdx_batch_render_begin,
    .batch_render_end = bdx_batch_render_end,
    .batch_set_viewport = bdx_batch_set_viewport,
    .batch_set_scissor = bdx_batch_set_scissor,
    .batch_set_stencil_reference = bdx_batch_set_stencil_reference,
    .batch_set_vertex_buffer = bdx_batch_set_vertex_buffer,
    .batch_set_index_buffer = bdx_batch_set_index_buffer,
    .batch_draw = bdx_batch_draw,
    .batch_draw_indexed = bdx_batch_draw_indexed,
    .batch_draw_indirect = bdx_batch_draw_indirect,
    .batch_present = bdx_batch_present,
    .fence_state = bdx_fence_state,
    .fence_wait = bdx_fence_wait,
    .fence_destroy = bdx_fence_destroy,
    .surface_create = bdx_surface_create,
    .surface_configure = bdx_surface_configure,
    .surface_acquire = bdx_surface_acquire,
    .surface_discard = bdx_surface_discard,
    .surface_destroy = bdx_surface_destroy,
    .blas_gemm = NULL,
    .fused_pipeline_create = NULL,
    .surface_capabilities = bdx_surface_capabilities,
};

/* The Direct3D 12 backend's driver table (docs/design/gpu-d3d12.md). */
const BtrcGpuDriver* btrc_gpu_d3d12_driver(void) { return &bdx_driver; }
