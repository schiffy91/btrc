/* The Vulkan backend of the btrc GPU driver.
 *
 * One translation unit: this file and the private headers beside it, which
 * it includes in order (VulkanApi.h, VulkanBatch.h, VulkanSurface.h). It
 * exports `btrc_gpu_vulkan_driver`, the table of
 * src/runtime/gpu/btrc_gpu_driver.h, and consumes SPIR-V payloads. Every
 * descriptor set layout, vertex layout and render pass is built from the
 * shader and pipeline descriptors; nothing is reflected from the SPIR-V.
 *
 * Loading. Nothing here is linked against Vulkan. `available` opens the
 * system's loader (`libvulkan.so.1`, `libvulkan.so` on Android,
 * `vulkan-1.dll`) and creates one instance for the process.
 *
 * Storage modes (BtrcGpuStorageMode):
 *
 *   DEVICE    device-local memory; no host address.
 *   SHARED    on unified memory, one host-visible allocation the shaders
 *             bind directly. On a discrete GPU, a device-local buffer and a
 *             mapped host mirror: `buffer_did_modify` records a dirty range,
 *             which `batch_submit` copies to the device before the batch's
 *             commands, and a buffer the batch wrote is copied back to the
 *             mirror after them, so the host reads it once the fence signals.
 *   UPLOAD    host-visible, coherent memory, mapped for the buffer's life.
 *   READBACK  the same, with cached memory preferred.
 *
 * The staging ring. Uniform block images are copied, when a command is
 * recorded, into mapped host-visible chunks the device recycles: a batch
 * takes chunks from the device's free list and returns them when its work
 * completes.
 *
 * Barriers. A batch records commands and encodes them at `batch_submit`.
 * Encoding walks the list in order with the device's record of every
 * buffer's last access and every texture subresource's layout and last
 * access, and puts the pipeline barrier a conflicting access needs before
 * the command that makes it. Two reads in a row need none. The uses of a
 * whole render pass are settled before the pass begins.
 *
 * Render pipelines. Vulkan 1.2 builds a graphics pipeline against a render
 * pass, and passes that resolve different color targets are incompatible,
 * so a render pipeline keeps one VkPipeline per resolve mask it is drawn
 * with: the likely one at creation, any other when a batch first needs it.
 *
 * Waiting. Each submission signals the next value of one timeline semaphore.
 * A fence is that value: `fence_wait` is `vkWaitSemaphores` with the caller's
 * time limit, and a timeout is reported as pending, never as failure.
 *
 * Lifetime. Destroying an object a batch still uses defers the release until
 * that batch's work completes (or the batch is discarded).
 *
 * Threads. A device is externally synchronized. Fence state and wait and
 * `device_wait_idle` touch only the timeline semaphore and atomics.
 *
 * Environment, for tests: BTRC_VULKAN_LOADER (a directory holding the loader),
 * BTRC_GPU_VULKAN_VALIDATION=1 (enable the validation layer when installed),
 * BTRC_GPU_VULKAN_MIRROR_SHARED=1 (use the discrete-GPU form of SHARED
 * buffers on any device).
 *
 * Strict C11; compiles with -pedantic-errors -Wall -Wextra -Werror.
 */
#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "VulkanApi.h"

#include <stdarg.h>
#include <stdatomic.h>
#if !defined(_WIN32)
#include <time.h>
#endif
#if defined(__linux__) && !defined(__ANDROID__)
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

#include "../../../runtime/gpu/btrc_gpu_driver.h"
#include "../../../runtime/gpu/btrc_gpu_spirv_fuse.h"
#include "../../../runtime/gpu/gpu_telemetry_bridge.h"

/* ------------------------------------------------------------------ */
/* Records                                                             */
/* ------------------------------------------------------------------ */

#define BVK_WRITE_ACCESS (VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT)
/* Bytes of one staging ring chunk; a larger uniform block gets its own. */
#define BVK_CHUNK_SIZE (256u * 1024u)
#define BVK_POOL_SETS 256u

typedef enum BvkKind {
    BVK_KIND_BUFFER = 1,
    BVK_KIND_TEXTURE = 2,
    BVK_KIND_SAMPLER = 3,
    BVK_KIND_PIPELINE = 4
} BvkKind;

/* The head of every object a batch can reference. `uses` counts the batches
 * that recorded it and have not retired; a destroyed object is released when
 * that reaches zero. */
typedef struct BvkObject {
    uint32_t kind;
    uint32_t uses;
    bool destroyed;
} BvkObject;

/* Committed synchronization state of a buffer, and of one texture subresource.
 *
 * A prior write stays in `writeStages` / `writeAccess` across read-only
 * commands until a later write supersedes it, so every distinct consumer stage
 * and access (for example COMPUTE_SHADER and DRAW_INDIRECT, or VERTEX_INPUT
 * attribute and index reads) gets a RAW dependency and visibility. `waitStages`
 * accumulates every stage since the previous barrier that a future write (or
 * layout transition) must wait for. `visibleStages` / `visibleAccess` record
 * read (stage, access) pairs already synchronized with the current write; every
 * read access bit used by this driver either belongs to one stage or is the
 * sole read access bit of its stages, so the pair of bitmasks is exact. */
typedef struct BvkUse {
    VkPipelineStageFlags writeStages;
    VkAccessFlags writeAccess;
    VkPipelineStageFlags waitStages;
    VkPipelineStageFlags visibleStages;
    VkAccessFlags visibleAccess;
} BvkUse;

typedef struct BvkImageUse {
    VkImageLayout layout;
    /* Stage(s) and write access of the last write or read-only layout
     * transition; writeAccess is 0 after a read-only layout transition whose
     * writes are already available once syncStages begins. */
    VkPipelineStageFlags syncStages;
    VkAccessFlags writeAccess;
    VkPipelineStageFlags waitStages;
    VkPipelineStageFlags visibleStages;
    VkAccessFlags visibleAccess;
} BvkImageUse;

typedef struct BvkChunk {
    struct BvkChunk* next;
    VkBuffer buffer;
    VkDeviceMemory memory;
    uint64_t memorySize;
    uint8_t* bytes;
    VkDeviceSize size;
    VkDeviceSize used;
} BvkChunk;

/* A render pass is identified by its attachments' formats, sample count and
 * load and store actions. */
typedef struct BvkPassKey {
    uint32_t colorCount;
    uint32_t samples;
    VkFormat colors[BTRC_GPU_MAX_COLOR_TARGETS];
    VkFormat depth;
    uint8_t colorLoad[BTRC_GPU_MAX_COLOR_TARGETS];
    uint8_t colorStore[BTRC_GPU_MAX_COLOR_TARGETS];
    uint8_t resolve[BTRC_GPU_MAX_COLOR_TARGETS];
    uint8_t depthLoad;
    uint8_t depthStore;
    uint8_t stencilLoad;
    uint8_t stencilStore;
} BvkPassKey;

typedef struct BvkPass {
    BvkPassKey key;
    VkRenderPass pass;
} BvkPass;

/* Per-submission VkFence for Vulkan 1.1 devices without timeline semaphores.
 * Reference-counted so fence_wait / fence_state / device_wait_idle can wait
 * without holding the device lock while batches retire on the device thread. */
typedef struct BvkSync {
    atomic_uint refs;
    VkFence fence;
    uint64_t value;
} BvkSync;

/* Optional per-submission execution timer shared by a submitted batch and its
 * fence so execution telemetry fires once regardless of which side observes
 * completion first. Allocated only while GPU telemetry is active. */
typedef struct BvkExecRecord {
    atomic_uint refs;
    atomic_bool recorded;
    uint64_t submitNs;
} BvkExecRecord;

struct BtrcGpuDevice {
    BvkDeviceApi vk;
    VkPhysicalDevice physical;
    VkDevice device;
    VkQueue queue;
    uint32_t queueFamily;
    BtrcGpuDeviceInfo info;
    VkPhysicalDeviceMemoryProperties memory;
    VkPhysicalDeviceLimits limits;
    bool mirrorShared;      /* SHARED buffers keep a host mirror */
    bool multiDrawIndirect;
    bool independentBlend;
    bool anisotropy;
    bool swapchains;        /* VK_KHR_swapchain is enabled */
    bool dmabuf;            /* DMA-BUF images can be imported (texture_import_dmabuf) */
    bool isVulkan12;        /* instance and physical device run Vulkan 1.2+ */
    bool hasTimeline;       /* timeline semaphores (1.2 core or KHR) are active */
    VkDeviceSize hostPointerAlignment; /* zero without VK_EXT_external_memory_host */
    VkPipelineCache pipelineCache;
    VkSampler defaultSampler;
    /* One timeline semaphore when `hasTimeline` is true: submission N signals value N. */
    VkSemaphore timeline;
    atomic_uint_fast64_t submitted;
    atomic_uint_fast64_t completed;
    atomic_uint_fast64_t allocatedBytes;
    atomic_bool lost;
#if defined(_WIN32)
    CRITICAL_SECTION fenceLock;
#else
    pthread_mutex_t fenceLock;
#endif
    bool fenceLockReady;
    BvkSync* lastSync;      /* latest submitted BvkSync when !hasTimeline */
    BvkPass* passes;
    uint32_t passCount;
    uint32_t passCapacity;
    BvkChunk* freeChunks;
    VkDescriptorPool* freeDescriptorPools;
    uint32_t freeDescriptorPoolCount;
    uint32_t freeDescriptorPoolCapacity;
    VkCommandPool* freeCommandPools;
    uint32_t freeCommandPoolCount;
    uint32_t freeCommandPoolCapacity;
    /* Submitted batches whose work has not been seen to complete, oldest first. */
    BtrcGpuBatch* pendingHead;
    BtrcGpuBatch* pendingTail;
    /* Counts batch encodings; a mirrored buffer remembers the last one that
     * looked at it. */
    uint64_t encodings;
};

struct BtrcGpuBuffer {
    BvkObject object;
    BtrcGpuDevice* device;
    VkBuffer buffer;
    VkDeviceMemory memory;
    uint64_t memorySize;
    uint64_t size;
    uint32_t storage;
    void* contents;
    BvkUse use;
    /* The host mirror of a SHARED buffer on a discrete GPU, and the byte
     * range of it the host changed since the last submission. */
    VkBuffer mirror;
    VkDeviceMemory mirrorMemory;
    uint64_t mirrorMemorySize;
    uint64_t dirtyBegin;
    uint64_t dirtyEnd;
    /* The encoding (BtrcGpuDevice.encodings) that last looked at this buffer
     * for mirror work. A counter, not the batch's address: a freed batch's
     * address can come back as a new batch. */
    uint64_t visited;
    bool written;
    /* A wrapped host allocation. */
    BtrcGpuHostRelease release;
    void* releaseContext;
    void* hostBytes;
};

typedef struct BvkView {
    uint32_t layer;
    uint32_t mip;
    VkImageView view;
} BvkView;

struct BtrcGpuTexture {
    BvkObject object;
    BtrcGpuDevice* device;
    BtrcGpuSurface* surface; /* the swapchain that owns the image, or NULL */
    VkImage image;
    VkDeviceMemory memory;
    uint64_t memorySize;
    BtrcGpuTextureDescriptor descriptor;
    VkFormat format;
    VkImageAspectFlags aspect;
    uint32_t layers; /* array layers; 1 for a 3D texture */
    uint32_t mips;
    VkImageView view; /* every mip and layer, for sampling and storage */
    BvkView* views;   /* one mip of one layer or slice, for attachments */
    uint32_t viewCount;
    uint32_t viewCapacity;
    BvkImageUse* uses; /* mips * layers records */
    /* An imported DMA-BUF that no batch has used yet: the first takes it
     * over from its producer (bvk_flush_image). The memory of its second to
     * fourth plane when the planes lie in separate buffers. */
    bool foreignOwned;
    uint32_t planeMemoryCount;
    VkDeviceMemory planeMemory[3];
    uint64_t planeMemorySize[3];
};

struct BtrcGpuSampler {
    BvkObject object;
    BtrcGpuDevice* device;
    VkSampler sampler;
};

/* A render pipeline built for passes that resolve exactly the color targets
 * in `resolveMask`. Vulkan counts resolve attachments in render pass
 * compatibility, and the pipeline descriptor cannot say which a pass will
 * resolve, so a pipeline keeps one VkPipeline per mask it has drawn with. */
typedef struct BvkVariant {
    uint32_t resolveMask;
    VkPipeline pipeline;
} BvkVariant;

typedef struct BvkOwnedShader {
    BtrcGpuShaderDescriptor descriptor;
    char* name;
    BtrcGpuBindingDescriptor* bindings;
    char** bindingNames;
    uint32_t bindingCount;
} BvkOwnedShader;

struct BtrcGpuPipeline {
    BvkObject object;
    BtrcGpuDevice* device;
    VkPipeline pipeline; /* compute; for render, the variant made at creation */
    VkPipelineLayout layout;
    VkPipelineBindPoint bindPoint;
    /* Compute: index 0. Render: the vertex stage at 0, the pixel stage at 1. */
    uint32_t stageCount;
    const BtrcGpuShaderDescriptor* shaders[2];
    BvkOwnedShader* ownedShader; /* heap-allocated descriptor owned by fused pipelines */
    VkDescriptorSetLayout setLayouts[2];
    VkSpecializationInfo specializations[2];
    /* Render only: what a further variant is built from. */
    BtrcGpuRenderPipelineDescriptor render;
    VkShaderModule modules[2];
    const char* entries[2];
    BvkVariant* variants;
    uint32_t variantCount;
    uint32_t variantCapacity;
};

struct BtrcGpuFence {
    BtrcGpuDevice* device;
    uint64_t value;
    BvkSync* sync;             /* non-NULL when !device->hasTimeline */
    BvkExecRecord* execRecord; /* non-NULL when telemetry was active at submit */
};

struct BtrcGpuSurface {
    BtrcGpuDevice* device;
    VkSurfaceKHR surface;
    VkSwapchainKHR swapchain;
    VkSemaphore acquired;            /* signaled when the acquired image may be used */
    VkSemaphore rendered;            /* signaled by the submission that presents */
    VkSemaphore* acquiredSemaphores; /* ring of acquire semaphores to avoid reuse hazards */
    VkSemaphore* renderedSemaphores; /* one render-complete semaphore per swapchain image */
    uint64_t* acquireValues;         /* submission timeline value waiting on each acquire slot */
    uint32_t semaphoreCount;
    uint32_t acquireCursor;
    uint32_t acquiredSlot;
    BtrcGpuTexture** images;
    uint32_t imageCount;
    uint32_t current;
    uint32_t width;
    uint32_t height;
    uint32_t format; /* BtrcGpuFormat */
    VkPresentModeKHR presentMode;
    uint64_t lastPresentNs;
    uint32_t colorSpace; /* BtrcGpuColorSpace the swapchain presents in */
    bool extendedRange;
    bool holding;     /* an image is acquired and not yet presented */
    bool waitPending; /* no submission has waited on `acquired` yet */
    bool outdated;    /* the last acquire or present asked for a reconfigure */
};

/* ------------------------------------------------------------------ */
/* Errors and small helpers                                            */
/* ------------------------------------------------------------------ */

static void bvk_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* format, ...) {
    if (error == NULL) { return; }
    error->status = status;
    va_list arguments;
    va_start(arguments, format);
    vsnprintf(error->message, sizeof error->message, format, arguments);
    va_end(arguments);
}

static const char* bvk_result_name(VkResult result) {
    switch (result) {
        case VK_SUCCESS: return "VK_SUCCESS";
        case VK_NOT_READY: return "VK_NOT_READY";
        case VK_TIMEOUT: return "VK_TIMEOUT";
        case VK_INCOMPLETE: return "VK_INCOMPLETE";
        case VK_SUBOPTIMAL_KHR: return "VK_SUBOPTIMAL_KHR";
        case VK_ERROR_OUT_OF_HOST_MEMORY: return "VK_ERROR_OUT_OF_HOST_MEMORY";
        case VK_ERROR_OUT_OF_DEVICE_MEMORY: return "VK_ERROR_OUT_OF_DEVICE_MEMORY";
        case VK_ERROR_INITIALIZATION_FAILED: return "VK_ERROR_INITIALIZATION_FAILED";
        case VK_ERROR_DEVICE_LOST: return "VK_ERROR_DEVICE_LOST";
        case VK_ERROR_MEMORY_MAP_FAILED: return "VK_ERROR_MEMORY_MAP_FAILED";
        case VK_ERROR_LAYER_NOT_PRESENT: return "VK_ERROR_LAYER_NOT_PRESENT";
        case VK_ERROR_EXTENSION_NOT_PRESENT: return "VK_ERROR_EXTENSION_NOT_PRESENT";
        case VK_ERROR_FEATURE_NOT_PRESENT: return "VK_ERROR_FEATURE_NOT_PRESENT";
        case VK_ERROR_INCOMPATIBLE_DRIVER: return "VK_ERROR_INCOMPATIBLE_DRIVER";
        case VK_ERROR_TOO_MANY_OBJECTS: return "VK_ERROR_TOO_MANY_OBJECTS";
        case VK_ERROR_FORMAT_NOT_SUPPORTED: return "VK_ERROR_FORMAT_NOT_SUPPORTED";
        case VK_ERROR_FRAGMENTED_POOL: return "VK_ERROR_FRAGMENTED_POOL";
        case VK_ERROR_OUT_OF_POOL_MEMORY: return "VK_ERROR_OUT_OF_POOL_MEMORY";
        case VK_ERROR_INVALID_EXTERNAL_HANDLE: return "VK_ERROR_INVALID_EXTERNAL_HANDLE";
        case VK_ERROR_SURFACE_LOST_KHR: return "VK_ERROR_SURFACE_LOST_KHR";
        case VK_ERROR_NATIVE_WINDOW_IN_USE_KHR: return "VK_ERROR_NATIVE_WINDOW_IN_USE_KHR";
        case VK_ERROR_OUT_OF_DATE_KHR: return "VK_ERROR_OUT_OF_DATE_KHR";
        case VK_ERROR_INVALID_SHADER_NV: return "VK_ERROR_INVALID_SHADER_NV";
        default: return "an unnamed VkResult";
    }
}

static BtrcGpuStatus bvk_status(VkResult result) {
    switch (result) {
        case VK_ERROR_OUT_OF_HOST_MEMORY:
        case VK_ERROR_OUT_OF_DEVICE_MEMORY:
        case VK_ERROR_OUT_OF_POOL_MEMORY:
        case VK_ERROR_TOO_MANY_OBJECTS: return BTRC_GPU_OUT_OF_MEMORY;
        case VK_ERROR_DEVICE_LOST: return BTRC_GPU_DEVICE_LOST;
        case VK_ERROR_FEATURE_NOT_PRESENT:
        case VK_ERROR_EXTENSION_NOT_PRESENT:
        case VK_ERROR_FORMAT_NOT_SUPPORTED: return BTRC_GPU_UNSUPPORTED;
        case VK_ERROR_INVALID_SHADER_NV: return BTRC_GPU_SHADER_REJECTED;
        case VK_ERROR_SURFACE_LOST_KHR: return BTRC_GPU_SURFACE_LOST;
        case VK_ERROR_OUT_OF_DATE_KHR: return BTRC_GPU_SURFACE_OUTDATED;
        case VK_TIMEOUT:
        case VK_NOT_READY: return BTRC_GPU_TIMEOUT;
        default: return BTRC_GPU_INTERNAL;
    }
}

static uint64_t bvk_now_ns(void) {
#if defined(_WIN32)
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&counter);
    uint64_t ticks = (uint64_t)counter.QuadPart;
    uint64_t rate = (uint64_t)frequency.QuadPart;
    if (rate == 0ull) { return 0ull; }
    return (ticks / rate) * 1000000000ull + ((ticks % rate) * 1000000000ull) / rate;
#elif defined(CLOCK_MONOTONIC)
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) == 0) {
        return (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
    }
    return 0ull;
#else
    struct timespec now;
    if (timespec_get(&now, TIME_UTC) == TIME_UTC) {
        return (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
    }
    return 0ull;
#endif
}

static BvkExecRecord* bvk_exec_record_create(uint64_t submitNs) {
    BvkExecRecord* record = (BvkExecRecord*)calloc(1u, sizeof *record);
    if (record == NULL) { return NULL; }
    atomic_init(&record->refs, 2u);
    atomic_init(&record->recorded, false);
    record->submitNs = submitNs;
    return record;
}

static void bvk_exec_record_complete(BvkExecRecord* record, bool hadError) {
    if (record == NULL) { return; }
    if (!atomic_exchange_explicit(&record->recorded, true, memory_order_acq_rel)) {
        uint64_t nowNs = bvk_now_ns();
        uint64_t elapsedNs = nowNs >= record->submitNs ? (nowNs - record->submitNs) : 0ull;
        btrcGpuTelemetryEmitExecution(elapsedNs, hadError);
    }
}

static void bvk_exec_record_release(BvkExecRecord* record) {
    if (record == NULL) { return; }
    if (atomic_fetch_sub_explicit(&record->refs, 1u, memory_order_acq_rel) == 1u) {
        free(record);
    }
}

/* Reports a failed Vulkan call. A lost device is remembered, so every fence
 * of the device reports the failure. */
static bool bvk_check(BtrcGpuDevice* device, VkResult result, const char* what, BtrcGpuError* error) {
    if (result == VK_SUCCESS) { return true; }
    if (result == VK_ERROR_DEVICE_LOST && device != NULL) { atomic_store(&device->lost, true); }
    BtrcGpuStatus status = bvk_status(result);
    if (status != BTRC_GPU_TIMEOUT) {
        btrcGpuTelemetryEmitError((int32_t)status);
    }
    bvk_fail(error, status, "Vulkan: %s failed: %s", what, bvk_result_name(result));
    return false;
}

static VkResult bvk_memory_allocate(BtrcGpuDevice* device, const VkMemoryAllocateInfo* info, VkDeviceMemory* memory, uint64_t* outSize) {
    VkResult result = device->vk.AllocateMemory(device->device, info, NULL, memory);
    if (result == VK_SUCCESS) {
        uint64_t bytes = (uint64_t)info->allocationSize;
        if (outSize != NULL) { *outSize = bytes; }
        uint64_t live = (uint64_t)atomic_fetch_add_explicit(&device->allocatedBytes, (uint_fast64_t)bytes, memory_order_relaxed) + bytes;
        btrcGpuTelemetryEmitMemory(live);
    } else if (outSize != NULL) {
        *outSize = 0ull;
    }
    return result;
}

static void bvk_memory_free(BtrcGpuDevice* device, VkDeviceMemory memory, uint64_t bytes) {
    if (memory == VK_NULL_HANDLE) { return; }
    device->vk.FreeMemory(device->device, memory, NULL);
    if (bytes > 0ull) {
        uint_fast64_t current = atomic_load_explicit(&device->allocatedBytes, memory_order_relaxed);
        uint_fast64_t next = 0u;
        do {
            next = current >= (uint_fast64_t)bytes ? (current - (uint_fast64_t)bytes) : 0u;
        } while (!atomic_compare_exchange_weak_explicit(&device->allocatedBytes, &current, next, memory_order_relaxed, memory_order_relaxed));
        btrcGpuTelemetryEmitMemory((uint64_t)next);
    }
}

/* Returns `items` with room for `needed` records, or NULL (leaving `items`
 * valid) when memory runs out. */
static void* bvk_grow(void* items, uint32_t* capacity, uint32_t needed, size_t itemSize) {
    if (needed <= *capacity) { return items; }
    uint32_t grown = *capacity == 0 ? 8u : *capacity * 2u;
    while (grown < needed) { grown *= 2u; }
    void* moved = realloc(items, (size_t)grown * itemSize);
    if (moved != NULL) { *capacity = grown; }
    return moved;
}

typedef struct BvkFormat {
    VkFormat format;
    uint32_t texelSize; /* bytes of one texel in a copy */
    VkImageAspectFlags aspect;
    uint32_t numeric;   /* 0 float or normalized, 1 unsigned integer, 2 signed integer */
} BvkFormat;

static const BvkFormat bvk_formats[] = {
    [BTRC_GPU_FORMAT_UNDEFINED] = {VK_FORMAT_UNDEFINED, 0u, 0, 0u},
    [BTRC_GPU_FORMAT_R8_UNORM] = {VK_FORMAT_R8_UNORM, 1u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RG8_UNORM] = {VK_FORMAT_R8G8_UNORM, 2u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RGBA8_UNORM] = {VK_FORMAT_R8G8B8A8_UNORM, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB] = {VK_FORMAT_R8G8B8A8_SRGB, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_BGRA8_UNORM] = {VK_FORMAT_B8G8R8A8_UNORM, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB] = {VK_FORMAT_B8G8R8A8_SRGB, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RGB10A2_UNORM] = {VK_FORMAT_A2B10G10R10_UNORM_PACK32, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_R16_UINT] = {VK_FORMAT_R16_UINT, 2u, VK_IMAGE_ASPECT_COLOR_BIT, 1u},
    [BTRC_GPU_FORMAT_R16_FLOAT] = {VK_FORMAT_R16_SFLOAT, 2u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RG16_FLOAT] = {VK_FORMAT_R16G16_SFLOAT, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RGBA16_FLOAT] = {VK_FORMAT_R16G16B16A16_SFLOAT, 8u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_R32_UINT] = {VK_FORMAT_R32_UINT, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 1u},
    [BTRC_GPU_FORMAT_R32_SINT] = {VK_FORMAT_R32_SINT, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 2u},
    [BTRC_GPU_FORMAT_R32_FLOAT] = {VK_FORMAT_R32_SFLOAT, 4u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RG32_FLOAT] = {VK_FORMAT_R32G32_SFLOAT, 8u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_RGBA32_FLOAT] = {VK_FORMAT_R32G32B32A32_SFLOAT, 16u, VK_IMAGE_ASPECT_COLOR_BIT, 0u},
    [BTRC_GPU_FORMAT_DEPTH32_FLOAT] = {VK_FORMAT_D32_SFLOAT, 4u, VK_IMAGE_ASPECT_DEPTH_BIT, 0u},
    [BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8] = {VK_FORMAT_D32_SFLOAT_S8_UINT, 4u, VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT, 0u},
};

static const BvkFormat* bvk_format(uint32_t format) {
    if (format >= sizeof bvk_formats / sizeof bvk_formats[0]) { return &bvk_formats[0]; }
    return &bvk_formats[format];
}

/* The BtrcGpuFormat of a swapchain's VkFormat; UNDEFINED when it has none. */
static uint32_t bvk_format_of(VkFormat format) {
    for (uint32_t index = 1; index < sizeof bvk_formats / sizeof bvk_formats[0]; index++) {
        if (bvk_formats[index].format == format) { return index; }
    }
    return BTRC_GPU_FORMAT_UNDEFINED;
}

static VkSampleCountFlagBits bvk_samples(uint32_t count) {
    switch (count) {
        case 2: return VK_SAMPLE_COUNT_2_BIT;
        case 4: return VK_SAMPLE_COUNT_4_BIT;
        case 8: return VK_SAMPLE_COUNT_8_BIT;
        default: return VK_SAMPLE_COUNT_1_BIT;
    }
}

static VkCompareOp bvk_compare(uint32_t compare) {
    switch (compare) {
        case BTRC_GPU_COMPARE_NEVER: return VK_COMPARE_OP_NEVER;
        case BTRC_GPU_COMPARE_LESS: return VK_COMPARE_OP_LESS;
        case BTRC_GPU_COMPARE_EQUAL: return VK_COMPARE_OP_EQUAL;
        case BTRC_GPU_COMPARE_LESS_EQUAL: return VK_COMPARE_OP_LESS_OR_EQUAL;
        case BTRC_GPU_COMPARE_GREATER: return VK_COMPARE_OP_GREATER;
        case BTRC_GPU_COMPARE_NOT_EQUAL: return VK_COMPARE_OP_NOT_EQUAL;
        case BTRC_GPU_COMPARE_GREATER_EQUAL: return VK_COMPARE_OP_GREATER_OR_EQUAL;
        default: return VK_COMPARE_OP_ALWAYS;
    }
}

/* ------------------------------------------------------------------ */
/* Device                                                              */
/* ------------------------------------------------------------------ */

static void bvk_collect(BtrcGpuDevice* device);
static void bvk_batch_retire(BtrcGpuBatch* batch);

static bool bvk_available(void) { return bvk_instance_ready(); }

/* The memory type among `typeBits` with the `required` properties,
 * preferring one that also has `preferred`; UINT32_MAX when there is none. */
static uint32_t bvk_memory_type(BtrcGpuDevice* device, uint32_t typeBits, VkMemoryPropertyFlags required, VkMemoryPropertyFlags preferred) {
    for (int pass = 0; pass < 2; pass++) {
        VkMemoryPropertyFlags wanted = pass == 0 ? (required | preferred) : required;
        for (uint32_t index = 0; index < device->memory.memoryTypeCount; index++) {
            if ((typeBits & (1u << index)) == 0) { continue; }
            if ((device->memory.memoryTypes[index].propertyFlags & wanted) == wanted) { return index; }
        }
    }
    return UINT32_MAX;
}

#if defined(BVK_PLATFORM_SURFACE_EXTENSION)
/* Creates the VkSurfaceKHR of a window system object. */
static bool bvk_create_window_surface(const BtrcGpuSurfaceSource* source, VkSurfaceKHR* surface, BtrcGpuError* error) {
    if (!bvk.surfaces) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: the instance has no surface extension for this window system");
        return false;
    }
    VkResult result = VK_ERROR_EXTENSION_NOT_PRESENT;
#if defined(_WIN32)
    if (source->kind == BTRC_GPU_SURFACE_WIN32 && bvk.CreateWin32SurfaceKHR != NULL) {
        VkWin32SurfaceCreateInfoKHR create = {
            .sType = VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR,
            .hinstance = (HINSTANCE)source->first,
            .hwnd = (HWND)source->second,
        };
        result = bvk.CreateWin32SurfaceKHR(bvk.instance, &create, NULL, surface);
    }
#elif defined(__ANDROID__)
    if (source->kind == BTRC_GPU_SURFACE_ANDROID_WINDOW && bvk.CreateAndroidSurfaceKHR != NULL) {
        VkAndroidSurfaceCreateInfoKHR create = {
            .sType = VK_STRUCTURE_TYPE_ANDROID_SURFACE_CREATE_INFO_KHR,
            .window = (struct ANativeWindow*)source->first,
        };
        result = bvk.CreateAndroidSurfaceKHR(bvk.instance, &create, NULL, surface);
    }
#else
    if (source->kind == BTRC_GPU_SURFACE_WAYLAND && bvk.CreateWaylandSurfaceKHR != NULL) {
        VkWaylandSurfaceCreateInfoKHR create = {
            .sType = VK_STRUCTURE_TYPE_WAYLAND_SURFACE_CREATE_INFO_KHR,
            .display = (struct wl_display*)source->first,
            .surface = (struct wl_surface*)source->second,
        };
        result = bvk.CreateWaylandSurfaceKHR(bvk.instance, &create, NULL, surface);
    }
#endif
    if (result == VK_ERROR_EXTENSION_NOT_PRESENT) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: surface kind %u is not this platform's window system", (unsigned)source->kind);
        return false;
    }
    return bvk_check(NULL, result, "creating the window surface", error);
}
#else
static bool bvk_create_window_surface(const BtrcGpuSurfaceSource* source, VkSurfaceKHR* surface, BtrcGpuError* error) {
    (void)source;
    (void)surface;
    bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: this platform has no window surface");
    return false;
}
#endif

/* The first queue family that runs graphics and compute; UINT32_MAX for none. */
static uint32_t bvk_queue_family(VkPhysicalDevice physical) {
    VkQueueFamilyProperties families[32];
    uint32_t count = 32;
    bvk.GetPhysicalDeviceQueueFamilyProperties(physical, &count, families);
    VkQueueFlags wanted = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
    for (uint32_t index = 0; index < count; index++) {
        if ((families[index].queueFlags & wanted) == wanted) { return index; }
    }
    return UINT32_MAX;
}

static void bvk_fence_lock(BtrcGpuDevice* device) {
#if defined(_WIN32)
    EnterCriticalSection(&device->fenceLock);
#else
    pthread_mutex_lock(&device->fenceLock);
#endif
}

static void bvk_fence_unlock(BtrcGpuDevice* device) {
#if defined(_WIN32)
    LeaveCriticalSection(&device->fenceLock);
#else
    pthread_mutex_unlock(&device->fenceLock);
#endif
}

static BvkSync* bvk_sync_retain(BvkSync* sync) {
    if (sync != NULL) { atomic_fetch_add(&sync->refs, 1u); }
    return sync;
}

static void bvk_sync_release(BtrcGpuDevice* device, BvkSync* sync) {
    if (sync == NULL) { return; }
    if (atomic_fetch_sub(&sync->refs, 1u) == 1u) {
        if (sync->fence != VK_NULL_HANDLE && device->device != VK_NULL_HANDLE) {
            device->vk.DestroyFence(device->device, sync->fence, NULL);
        }
        free(sync);
    }
}

static void bvk_mark_completed(BtrcGpuDevice* device, uint64_t value) {
    uint64_t current = atomic_load(&device->completed);
    while (current < value && !atomic_compare_exchange_weak(&device->completed, &current, value)) {}
}

/* Non-blocking check for whether submission `value` has finished on the GPU. */
static bool bvk_submission_complete(BtrcGpuDevice* device, uint64_t value) {
    if (value == 0u || atomic_load(&device->lost)) { return true; }
    if (device->hasTimeline) {
        if (device->vk.GetSemaphoreCounterValue == NULL) { return true; }
        uint64_t done = 0u;
        VkResult result = device->vk.GetSemaphoreCounterValue(device->device, device->timeline, &done);
        if (result != VK_SUCCESS) {
            if (result == VK_ERROR_DEVICE_LOST) { atomic_store(&device->lost, true); }
            return true;
        }
        return done >= value;
    }
    return atomic_load(&device->completed) >= value;
}

/* Whether `physical` can run this backend: Vulkan 1.1+ and one queue for
 * graphics and compute. */
static bool bvk_suitable(VkPhysicalDevice physical, uint32_t* queueFamily) {
    VkPhysicalDeviceProperties properties;
    bvk.GetPhysicalDeviceProperties(physical, &properties);
    if (properties.apiVersion < VK_API_VERSION_1_1) { return false; }
    *queueFamily = bvk_queue_family(physical);
    return *queueFamily != UINT32_MAX;
}

static int bvk_rank(VkPhysicalDeviceType type, bool preferLowPower) {
    switch (type) {
        case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU: return preferLowPower ? 3 : 4;
        case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU: return preferLowPower ? 4 : 3;
        case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU: return 2;
        default: return 1;
    }
}

/* Chooses the physical device: the ordinal the descriptor names, else the
 * best-ranked suitable one that can present to the surface it names. */
static bool bvk_choose(const BtrcGpuDeviceDescriptor* descriptor, VkPhysicalDevice* chosen, uint32_t* queueFamily, BtrcGpuError* error) {
    VkSurfaceKHR surface = VK_NULL_HANDLE;
    if (descriptor->compatibleSurface != NULL && !bvk_create_window_surface(descriptor->compatibleSurface, &surface, error)) { return false; }
    int best = 0;
    for (uint32_t index = 0; index < bvk.physicalDeviceCount; index++) {
        if (descriptor->deviceIndex >= 0 && (uint32_t)descriptor->deviceIndex != index) { continue; }
        VkPhysicalDevice physical = bvk.physicalDevices[index];
        uint32_t family = 0;
        if (!bvk_suitable(physical, &family)) { continue; }
        if (surface != VK_NULL_HANDLE) {
            VkBool32 presents = VK_FALSE;
            bvk.GetPhysicalDeviceSurfaceSupportKHR(physical, family, surface, &presents);
            if (presents != VK_TRUE) { continue; }
        }
        VkPhysicalDeviceProperties properties;
        bvk.GetPhysicalDeviceProperties(physical, &properties);
        int rank = bvk_rank(properties.deviceType, descriptor->preferLowPower);
        if (rank > best) {
            best = rank;
            *chosen = physical;
            *queueFamily = family;
        }
    }
    if (surface != VK_NULL_HANDLE) { bvk.DestroySurfaceKHR(bvk.instance, surface, NULL); }
    if (best == 0) {
        bvk_fail(error, BTRC_GPU_UNAVAILABLE, "Vulkan: no device supports Vulkan 1.1 with graphics and compute%s", descriptor->compatibleSurface != NULL ? " and can present to the surface" : "");
        return false;
    }
    return true;
}

static uint32_t bvk_max_samples(VkSampleCountFlags counts) {
    if ((counts & VK_SAMPLE_COUNT_8_BIT) != 0) { return 8u; }
    if ((counts & VK_SAMPLE_COUNT_4_BIT) != 0) { return 4u; }
    if ((counts & VK_SAMPLE_COUNT_2_BIT) != 0) { return 2u; }
    return 1u;
}

static void bvk_device_close(BtrcGpuDevice* device);

static BtrcGpuDevice* bvk_device_open(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    if (!bvk_instance_ready()) {
        bvk_fail(error, BTRC_GPU_UNAVAILABLE, "Vulkan: %s", bvk.failure);
        return NULL;
    }
    VkPhysicalDevice physical = VK_NULL_HANDLE;
    uint32_t queueFamily = 0;
    if (!bvk_choose(descriptor, &physical, &queueFamily, error)) { return NULL; }

    BtrcGpuDevice* device = calloc(1, sizeof *device);
    if (device == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory opening the device");
        return NULL;
    }
    device->physical = physical;
    device->queueFamily = queueFamily;
    atomic_init(&device->submitted, 0);
    atomic_init(&device->completed, 0);
    atomic_init(&device->allocatedBytes, 0);
    atomic_init(&device->lost, false);
#if defined(_WIN32)
    InitializeCriticalSection(&device->fenceLock);
    device->fenceLockReady = true;
#else
    if (pthread_mutex_init(&device->fenceLock, NULL) != 0) {
        free(device);
        bvk_fail(error, BTRC_GPU_INTERNAL, "Vulkan: failed to initialize synchronization lock");
        return NULL;
    }
    device->fenceLockReady = true;
#endif

    VkPhysicalDeviceProperties baseProperties;
    bvk.GetPhysicalDeviceProperties(physical, &baseProperties);

    uint32_t extensionCount = 0;
    bvk.EnumerateDeviceExtensionProperties(physical, NULL, &extensionCount, NULL);
    VkExtensionProperties* extensions = calloc(extensionCount > 0 ? extensionCount : 1, sizeof *extensions);
    if (extensions == NULL) {
        bvk_device_close(device);
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory listing device extensions");
        return NULL;
    }
    bvk.EnumerateDeviceExtensionProperties(physical, NULL, &extensionCount, extensions);
    const char* enabled[10];
    uint32_t enabledCount = 0;
    if (bvk.surfaces && bvk_has_extension(extensions, extensionCount, VK_KHR_SWAPCHAIN_EXTENSION_NAME)) {
        enabled[enabledCount++] = VK_KHR_SWAPCHAIN_EXTENSION_NAME;
        device->swapchains = true;
    }
    /* A device that lists the portability subset must have it enabled. */
    if (bvk_has_extension(extensions, extensionCount, "VK_KHR_portability_subset")) { enabled[enabledCount++] = "VK_KHR_portability_subset"; }
    bool hostPointers = bvk_has_extension(extensions, extensionCount, VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME);
    if (hostPointers) { enabled[enabledCount++] = VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME; }

    bool forceV11 = bvk_env_enabled("BTRC_GPU_VULKAN_FORCE_V11");
    bool isVulkan12 = !forceV11 && bvk.apiVersion >= VK_API_VERSION_1_2 && baseProperties.apiVersion >= VK_API_VERSION_1_2;
    device->isVulkan12 = isVulkan12;
    bool hasTimelineExt = !isVulkan12 && !forceV11 && bvk_has_extension(extensions, extensionCount, VK_KHR_TIMELINE_SEMAPHORE_EXTENSION_NAME);
#if defined(__linux__) && !defined(__ANDROID__)
    /* DMA-BUF import: the memory, the image layout a modifier names, and the
     * hand-over from the producer. Vulkan 1.2 has the format list in core. */
    bool formatList = isVulkan12 || bvk_has_extension(extensions, extensionCount, VK_KHR_IMAGE_FORMAT_LIST_EXTENSION_NAME);
    if (formatList && bvk.GetPhysicalDeviceFormatProperties2 != NULL
        && bvk_has_extension(extensions, extensionCount, VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME)
        && bvk_has_extension(extensions, extensionCount, VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME)
        && bvk_has_extension(extensions, extensionCount, VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME)
        && bvk_has_extension(extensions, extensionCount, VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME)) {
        enabled[enabledCount++] = VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME;
        enabled[enabledCount++] = VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME;
        enabled[enabledCount++] = VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME;
        enabled[enabledCount++] = VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME;
        if (!isVulkan12) { enabled[enabledCount++] = VK_KHR_IMAGE_FORMAT_LIST_EXTENSION_NAME; }
        device->dmabuf = true;
    }
#endif
    free(extensions);

    /* What the adapter offers. Vulkan 1.1 devices cannot be queried with the
     * Vulkan 1.2 aggregate feature/property structures. */
    VkPhysicalDeviceFeatures2 offered = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
    VkPhysicalDeviceProperties2 properties = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    bool hasStorage16 = false;
    bool hasStorage8 = false;
    bool hasFloat16 = false;
    bool hasInt8 = false;
    bool hasTimelineFeature = false;
    uint64_t maxAllocationSize = 0;
    if (isVulkan12) {
        VkPhysicalDeviceVulkan12Features offered12 = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
        VkPhysicalDeviceVulkan11Features offered11 = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES, .pNext = &offered12};
        offered.pNext = &offered11;
        bvk.GetPhysicalDeviceFeatures2(physical, &offered);
        VkPhysicalDeviceVulkan11Properties properties11 = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_PROPERTIES};
        properties.pNext = &properties11;
        bvk.GetPhysicalDeviceProperties2(physical, &properties);
        hasStorage16 = offered11.storageBuffer16BitAccess == VK_TRUE;
        hasStorage8 = offered12.storageBuffer8BitAccess == VK_TRUE;
        hasFloat16 = offered12.shaderFloat16 == VK_TRUE;
        hasInt8 = offered12.shaderInt8 == VK_TRUE;
        hasTimelineFeature = offered12.timelineSemaphore == VK_TRUE;
        maxAllocationSize = properties11.maxMemoryAllocationSize;
    } else {
        VkPhysicalDeviceTimelineSemaphoreFeaturesKHR offeredTimeline = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_TIMELINE_SEMAPHORE_FEATURES_KHR};
        VkPhysicalDevice16BitStorageFeatures offered16 = {
            .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_16BIT_STORAGE_FEATURES,
            .pNext = hasTimelineExt ? &offeredTimeline : NULL,
        };
        offered.pNext = &offered16;
        bvk.GetPhysicalDeviceFeatures2(physical, &offered);
        VkPhysicalDeviceMaintenance3Properties maint3 = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MAINTENANCE_3_PROPERTIES};
        properties.pNext = &maint3;
        bvk.GetPhysicalDeviceProperties2(physical, &properties);
        hasStorage16 = offered16.storageBuffer16BitAccess == VK_TRUE;
        hasTimelineFeature = hasTimelineExt && offeredTimeline.timelineSemaphore == VK_TRUE;
        if (hasTimelineFeature) { enabled[enabledCount++] = VK_KHR_TIMELINE_SEMAPHORE_EXTENSION_NAME; }
        maxAllocationSize = maint3.maxMemoryAllocationSize;
    }
    bvk.GetPhysicalDeviceMemoryProperties(physical, &device->memory);
    device->limits = properties.properties.limits;

    /* Every optional feature this backend can use, where the adapter has it. */
    VkPhysicalDeviceVulkan12Features wanted12 = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES,
        .storageBuffer8BitAccess = hasStorage8 ? VK_TRUE : VK_FALSE,
        .shaderFloat16 = hasFloat16 ? VK_TRUE : VK_FALSE,
        .shaderInt8 = hasInt8 ? VK_TRUE : VK_FALSE,
        .timelineSemaphore = hasTimelineFeature ? VK_TRUE : VK_FALSE,
    };
    VkPhysicalDeviceVulkan11Features wanted11 = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES,
        .pNext = &wanted12,
        .storageBuffer16BitAccess = hasStorage16 ? VK_TRUE : VK_FALSE,
    };
    VkPhysicalDeviceTimelineSemaphoreFeaturesKHR wantedTimeline = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_TIMELINE_SEMAPHORE_FEATURES_KHR,
        .timelineSemaphore = VK_TRUE,
    };
    VkPhysicalDevice16BitStorageFeatures wanted16 = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_16BIT_STORAGE_FEATURES,
        .pNext = (!isVulkan12 && hasTimelineFeature) ? &wantedTimeline : NULL,
        .storageBuffer16BitAccess = hasStorage16 ? VK_TRUE : VK_FALSE,
    };
    VkPhysicalDeviceFeatures2 wanted = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,
        .pNext = isVulkan12 ? (void*)&wanted11 : (void*)&wanted16,
        .features = {
            .independentBlend = offered.features.independentBlend,
            .multiDrawIndirect = offered.features.multiDrawIndirect,
            .drawIndirectFirstInstance = offered.features.drawIndirectFirstInstance,
            .fullDrawIndexUint32 = offered.features.fullDrawIndexUint32,
            .samplerAnisotropy = offered.features.samplerAnisotropy,
            .shaderStorageImageExtendedFormats = offered.features.shaderStorageImageExtendedFormats,
            .shaderStorageImageWriteWithoutFormat = offered.features.shaderStorageImageWriteWithoutFormat,
            .shaderInt64 = offered.features.shaderInt64,
            .shaderInt16 = offered.features.shaderInt16,
        },
    };
    device->multiDrawIndirect = offered.features.multiDrawIndirect == VK_TRUE;
    device->independentBlend = offered.features.independentBlend == VK_TRUE;
    device->anisotropy = offered.features.samplerAnisotropy == VK_TRUE;

    float priority = 1.0f;
    VkDeviceQueueCreateInfo queue = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = queueFamily,
        .queueCount = 1,
        .pQueuePriorities = &priority,
    };
    VkDeviceCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .pNext = &wanted,
        .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &queue,
        .enabledExtensionCount = enabledCount,
        .ppEnabledExtensionNames = enabled,
    };
    if (!bvk_check(NULL, bvk.CreateDevice(physical, &create, NULL, &device->device), "vkCreateDevice", error)) {
        bvk_device_close(device);
        return NULL;
    }
#define BVK_LOAD_DEVICE(name) device->vk.name = (PFN_vk##name)bvk.GetDeviceProcAddr(device->device, "vk" #name);
    BVK_DEVICE_FUNCTIONS(BVK_LOAD_DEVICE)
    BVK_DEVICE_EXTENSION_FUNCTIONS(BVK_LOAD_DEVICE)
#undef BVK_LOAD_DEVICE
    bool complete = true;
#define BVK_REQUIRE_DEVICE(name) complete = complete && device->vk.name != NULL;
    BVK_DEVICE_FUNCTIONS(BVK_REQUIRE_DEVICE)
#undef BVK_REQUIRE_DEVICE
    if (!complete) {
        if (device->vk.DestroyDevice != NULL) { device->vk.DestroyDevice(device->device, NULL); }
        device->device = VK_NULL_HANDLE;
        bvk_device_close(device);
        bvk_fail(error, BTRC_GPU_UNAVAILABLE, "Vulkan: the device lacks a Vulkan 1.1 entry point");
        return NULL;
    }
    if (hasTimelineFeature) {
        if (device->vk.WaitSemaphores == NULL) { device->vk.WaitSemaphores = device->vk.WaitSemaphoresKHR; }
        if (device->vk.GetSemaphoreCounterValue == NULL) { device->vk.GetSemaphoreCounterValue = device->vk.GetSemaphoreCounterValueKHR; }
        device->hasTimeline = device->vk.WaitSemaphores != NULL && device->vk.GetSemaphoreCounterValue != NULL;
    }
    device->vk.GetDeviceQueue(device->device, queueFamily, 0, &device->queue);
    device->dmabuf = device->dmabuf && device->vk.GetMemoryFdPropertiesKHR != NULL && device->vk.GetImageMemoryRequirements2 != NULL && device->vk.BindImageMemory2 != NULL;

    if (hostPointers && device->vk.GetMemoryHostPointerPropertiesEXT != NULL) {
        VkPhysicalDeviceExternalMemoryHostPropertiesEXT host = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_MEMORY_HOST_PROPERTIES_EXT};
        VkPhysicalDeviceProperties2 query = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, .pNext = &host};
        bvk.GetPhysicalDeviceProperties2(physical, &query);
        device->hostPointerAlignment = host.minImportedHostPointerAlignment;
    }

    VkPhysicalDeviceType type = properties.properties.deviceType;
    bool unified = type == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU || type == VK_PHYSICAL_DEVICE_TYPE_CPU;
    device->mirrorShared = !unified || bvk_env_enabled("BTRC_GPU_VULKAN_MIRROR_SHARED");

    /* The limits granted: the adapter's own, since Vulkan grants them all. */
    BtrcGpuDeviceInfo* info = &device->info;
    info->backend = BTRC_GPU_BACKEND_VULKAN;
    size_t nameLength = strlen(properties.properties.deviceName);
    if (nameLength >= sizeof info->name) { nameLength = sizeof info->name - 1; }
    memcpy(info->name, properties.properties.deviceName, nameLength);
    info->name[nameLength] = '\0';
    uint32_t features = BTRC_GPU_FEATURE_RENDER | BTRC_GPU_FEATURE_INDIRECT;
    if (hasFloat16) { features |= BTRC_GPU_FEATURE_FLOAT16; }
    if (offered.features.shaderInt16 == VK_TRUE && hasStorage16) { features |= BTRC_GPU_FEATURE_BFLOAT16; }
    if (offered.features.shaderInt64 == VK_TRUE) { features |= BTRC_GPU_FEATURE_INT64; }
    if (hasInt8 && hasStorage8) { features |= BTRC_GPU_FEATURE_STORAGE_8BIT; }
    if (hasStorage16) { features |= BTRC_GPU_FEATURE_STORAGE_16BIT; }
    if (offered.features.shaderStorageImageWriteWithoutFormat == VK_TRUE) { features |= BTRC_GPU_FEATURE_FORMATLESS_STORAGE; }
    if (device->hostPointerAlignment != 0) { features |= BTRC_GPU_FEATURE_HOST_NO_COPY; }
    if (!device->mirrorShared) { features |= BTRC_GPU_FEATURE_UNIFIED_MEMORY; }
    info->features = features;
    uint64_t largestHeap = 0;
    for (uint32_t index = 0; index < device->memory.memoryHeapCount; index++) {
        VkMemoryHeap heap = device->memory.memoryHeaps[index];
        if (heap.size > largestHeap) { largestHeap = heap.size; }
        if ((heap.flags & VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) != 0) { info->totalMemory += heap.size; }
    }
    info->maxBufferSize = (maxAllocationSize > 0 && maxAllocationSize < largestHeap) ? maxAllocationSize : largestHeap;
    info->maxBufferBindingSize = device->limits.maxStorageBufferRange;
    info->maxUniformBlockSize = device->limits.maxStorageBufferRange;
    info->maxTextureDimension2D = device->limits.maxImageDimension2D;
    info->maxTextureDimension3D = device->limits.maxImageDimension3D;
    info->maxTextureArrayLayers = device->limits.maxImageArrayLayers;
    info->maxSampleCount = bvk_max_samples(device->limits.framebufferColorSampleCounts & device->limits.framebufferDepthSampleCounts);
    info->maxWorkgroupTotal = device->limits.maxComputeWorkGroupInvocations;
    uint32_t groups = device->limits.maxComputeWorkGroupCount[0];
    if (device->limits.maxComputeWorkGroupCount[1] < groups) { groups = device->limits.maxComputeWorkGroupCount[1]; }
    if (device->limits.maxComputeWorkGroupCount[2] < groups) { groups = device->limits.maxComputeWorkGroupCount[2]; }
    info->maxWorkgroupsPerDimension = groups;

    if ((descriptor->requiredFeatures & ~features) != 0) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' lacks required features 0x%x", info->name, (unsigned)(descriptor->requiredFeatures & ~features));
        bvk_device_close(device);
        return NULL;
    }

    VkSemaphoreTypeCreateInfo timelineType = {
        .sType = VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO,
        .semaphoreType = VK_SEMAPHORE_TYPE_TIMELINE,
        .initialValue = 0,
    };
    VkSemaphoreCreateInfo timeline = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO, .pNext = &timelineType};
    VkPipelineCacheCreateInfo cache = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
    VkSamplerCreateInfo sampler = {
        .sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .magFilter = VK_FILTER_LINEAR,
        .minFilter = VK_FILTER_LINEAR,
        .mipmapMode = VK_SAMPLER_MIPMAP_MODE_LINEAR,
        .addressModeU = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeV = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .maxAnisotropy = 1.0f,
        .maxLod = VK_LOD_CLAMP_NONE,
    };
    bool created = (!device->hasTimeline || bvk_check(device, device->vk.CreateSemaphore(device->device, &timeline, NULL, &device->timeline), "creating the timeline semaphore", error))
        && bvk_check(device, device->vk.CreatePipelineCache(device->device, &cache, NULL, &device->pipelineCache), "creating the pipeline cache", error)
        && bvk_check(device, device->vk.CreateSampler(device->device, &sampler, NULL, &device->defaultSampler), "creating the default sampler", error);
    if (!created) {
        bvk_device_close(device);
        return NULL;
    }
    return device;
}

static void bvk_chunk_free(BtrcGpuDevice* device, BvkChunk* chunk) {
    device->vk.DestroyBuffer(device->device, chunk->buffer, NULL);
    bvk_memory_free(device, chunk->memory, chunk->memorySize);
    free(chunk);
}

static void bvk_device_close(BtrcGpuDevice* device) {
    if (device == NULL) { return; }
    if (device->device != VK_NULL_HANDLE) {
        device->vk.DeviceWaitIdle(device->device);
        while (device->pendingHead != NULL) {
            BtrcGpuBatch* batch = device->pendingHead;
            bvk_batch_retire(batch);
        }
        if (device->lastSync != NULL) {
            bvk_sync_release(device, device->lastSync);
            device->lastSync = NULL;
        }
        while (device->freeChunks != NULL) {
            BvkChunk* chunk = device->freeChunks;
            device->freeChunks = chunk->next;
            bvk_chunk_free(device, chunk);
        }
        for (uint32_t index = 0; index < device->freeDescriptorPoolCount; index++) { device->vk.DestroyDescriptorPool(device->device, device->freeDescriptorPools[index], NULL); }
        for (uint32_t index = 0; index < device->freeCommandPoolCount; index++) { device->vk.DestroyCommandPool(device->device, device->freeCommandPools[index], NULL); }
        for (uint32_t index = 0; index < device->passCount; index++) { device->vk.DestroyRenderPass(device->device, device->passes[index].pass, NULL); }
        if (device->defaultSampler != VK_NULL_HANDLE) { device->vk.DestroySampler(device->device, device->defaultSampler, NULL); }
        if (device->pipelineCache != VK_NULL_HANDLE) { device->vk.DestroyPipelineCache(device->device, device->pipelineCache, NULL); }
        if (device->timeline != VK_NULL_HANDLE) { device->vk.DestroySemaphore(device->device, device->timeline, NULL); }
        device->vk.DestroyDevice(device->device, NULL);
    }
    if (device->fenceLockReady) {
#if defined(_WIN32)
        DeleteCriticalSection(&device->fenceLock);
#else
        pthread_mutex_destroy(&device->fenceLock);
#endif
    }
    free(device->freeDescriptorPools);
    free(device->freeCommandPools);
    free(device->passes);
    free(device);
}

static void bvk_device_info(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info) { *info = device->info; }

/* Waits for the timeline to reach `value`. PENDING when the time runs out. */
static BtrcGpuFenceState bvk_wait_value(BtrcGpuDevice* device, uint64_t value, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    if (atomic_load(&device->lost)) {
        bvk_fail(error, BTRC_GPU_DEVICE_LOST, "Vulkan: the device was lost");
        return BTRC_GPU_FENCE_FAILED;
    }
    VkSemaphoreWaitInfo wait = {
        .sType = VK_STRUCTURE_TYPE_SEMAPHORE_WAIT_INFO,
        .semaphoreCount = 1,
        .pSemaphores = &device->timeline,
        .pValues = &value,
    };
    VkResult result = device->vk.WaitSemaphores(device->device, &wait, timeoutNanoseconds);
    if (result == VK_SUCCESS) { return BTRC_GPU_FENCE_SIGNALED; }
    if (result == VK_TIMEOUT) { return BTRC_GPU_FENCE_PENDING; }
    bvk_check(device, result, "waiting for submitted work", error);
    return BTRC_GPU_FENCE_FAILED;
}

/* Waits on a per-submission VkFence (Vulkan 1.1 fallback). */
static BtrcGpuFenceState bvk_wait_sync(BtrcGpuDevice* device, BvkSync* sync, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    if (atomic_load(&device->lost)) {
        bvk_fail(error, BTRC_GPU_DEVICE_LOST, "Vulkan: the device was lost");
        return BTRC_GPU_FENCE_FAILED;
    }
    if (sync == NULL || atomic_load(&device->completed) >= sync->value) { return BTRC_GPU_FENCE_SIGNALED; }
    VkResult result = device->vk.WaitForFences(device->device, 1, &sync->fence, VK_TRUE, timeoutNanoseconds);
    if (result == VK_SUCCESS) {
        bvk_mark_completed(device, sync->value);
        return BTRC_GPU_FENCE_SIGNALED;
    }
    if (result == VK_TIMEOUT) { return BTRC_GPU_FENCE_PENDING; }
    bvk_check(device, result, "waiting for submitted work", error);
    return BTRC_GPU_FENCE_FAILED;
}

static bool bvk_device_wait_idle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    if (device->hasTimeline) {
        uint64_t last = atomic_load(&device->submitted);
        BtrcGpuFenceState state = bvk_wait_value(device, last, timeoutNanoseconds, error);
        if (state == BTRC_GPU_FENCE_PENDING) { bvk_fail(error, BTRC_GPU_TIMEOUT, "Vulkan: submitted work did not finish in time"); }
        return state == BTRC_GPU_FENCE_SIGNALED;
    }
    if (atomic_load(&device->lost)) {
        bvk_fail(error, BTRC_GPU_DEVICE_LOST, "Vulkan: the device was lost");
        return false;
    }
    bvk_fence_lock(device);
    BvkSync* last = bvk_sync_retain(device->lastSync);
    bvk_fence_unlock(device);
    if (last == NULL) { return true; }
    BtrcGpuFenceState state = bvk_wait_sync(device, last, timeoutNanoseconds, error);
    bvk_sync_release(device, last);
    if (state == BTRC_GPU_FENCE_PENDING) { bvk_fail(error, BTRC_GPU_TIMEOUT, "Vulkan: submitted work did not finish in time"); }
    return state == BTRC_GPU_FENCE_SIGNALED;
}

/* ------------------------------------------------------------------ */
/* Buffers                                                             */
/* ------------------------------------------------------------------ */

/* Creates a buffer with its own memory. A host-visible one is mapped for
 * its whole life and `*mapped` receives the address. */
static bool bvk_buffer_allocate(BtrcGpuDevice* device, VkDeviceSize size, VkBufferUsageFlags usage, VkMemoryPropertyFlags required, VkMemoryPropertyFlags preferred, VkBuffer* buffer, VkDeviceMemory* memory, uint64_t* allocatedSize, void** mapped, BtrcGpuError* error) {
    VkBufferCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = size,
        .usage = usage,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    if (!bvk_check(device, device->vk.CreateBuffer(device->device, &create, NULL, buffer), "vkCreateBuffer", error)) { return false; }
    VkMemoryRequirements requirements;
    device->vk.GetBufferMemoryRequirements(device->device, *buffer, &requirements);
    uint32_t type = bvk_memory_type(device, requirements.memoryTypeBits, required, preferred);
    if (type == UINT32_MAX) { type = bvk_memory_type(device, requirements.memoryTypeBits, required & (VkMemoryPropertyFlags)~VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 0); }
    VkMemoryAllocateInfo allocate = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = requirements.size,
        .memoryTypeIndex = type,
    };
    uint64_t memBytes = 0ull;
    VkResult result = type == UINT32_MAX ? VK_ERROR_FEATURE_NOT_PRESENT : bvk_memory_allocate(device, &allocate, memory, &memBytes);
    if (result == VK_SUCCESS) { result = device->vk.BindBufferMemory(device->device, *buffer, *memory, 0); }
    if (result == VK_SUCCESS && mapped != NULL) { result = device->vk.MapMemory(device->device, *memory, 0, VK_WHOLE_SIZE, 0, mapped); }
    if (result != VK_SUCCESS) {
        device->vk.DestroyBuffer(device->device, *buffer, NULL);
        if (*memory != VK_NULL_HANDLE) { bvk_memory_free(device, *memory, memBytes); }
        *buffer = VK_NULL_HANDLE;
        *memory = VK_NULL_HANDLE;
        if (allocatedSize != NULL) { *allocatedSize = 0ull; }
        return bvk_check(device, result, "allocating buffer memory", error);
    }
    if (allocatedSize != NULL) { *allocatedSize = memBytes; }
    return true;
}

static VkBufferUsageFlags bvk_buffer_usage(uint32_t usage) {
    /* Every buffer may be a copy operand: mirrors and readbacks need it. */
    VkBufferUsageFlags flags = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    if ((usage & BTRC_GPU_BUFFER_STORAGE) != 0) { flags |= VK_BUFFER_USAGE_STORAGE_BUFFER_BIT; }
    if ((usage & BTRC_GPU_BUFFER_VERTEX) != 0) { flags |= VK_BUFFER_USAGE_VERTEX_BUFFER_BIT; }
    if ((usage & BTRC_GPU_BUFFER_INDEX) != 0) { flags |= VK_BUFFER_USAGE_INDEX_BUFFER_BIT; }
    if ((usage & BTRC_GPU_BUFFER_INDIRECT) != 0) { flags |= VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT; }
    return flags;
}

static BtrcGpuBuffer* bvk_buffer_create(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuBuffer* buffer = calloc(1, sizeof *buffer);
    if (buffer == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a buffer");
        return NULL;
    }
    buffer->object.kind = BVK_KIND_BUFFER;
    buffer->device = device;
    buffer->size = descriptor->size;
    buffer->storage = descriptor->storage;
    VkBufferUsageFlags usage = bvk_buffer_usage(descriptor->usage);
    const VkMemoryPropertyFlags host = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    bool created = false;
    if (descriptor->storage == BTRC_GPU_STORAGE_DEVICE || (descriptor->storage == BTRC_GPU_STORAGE_SHARED && device->mirrorShared)) {
        created = bvk_buffer_allocate(device, descriptor->size, usage, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 0, &buffer->buffer, &buffer->memory, &buffer->memorySize, NULL, error);
        if (created && descriptor->storage == BTRC_GPU_STORAGE_SHARED) {
            VkBufferUsageFlags copies = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
            created = bvk_buffer_allocate(device, descriptor->size, copies, host, VK_MEMORY_PROPERTY_HOST_CACHED_BIT, &buffer->mirror, &buffer->mirrorMemory, &buffer->mirrorMemorySize, &buffer->contents, error);
        }
    } else {
        VkMemoryPropertyFlags preferred = descriptor->storage == BTRC_GPU_STORAGE_SHARED ? VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT : VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
        created = bvk_buffer_allocate(device, descriptor->size, usage, host, preferred, &buffer->buffer, &buffer->memory, &buffer->memorySize, &buffer->contents, error);
    }
    if (!created) {
        if (buffer->buffer != VK_NULL_HANDLE) {
            device->vk.DestroyBuffer(device->device, buffer->buffer, NULL);
            bvk_memory_free(device, buffer->memory, buffer->memorySize);
        }
        free(buffer);
        return NULL;
    }
    return buffer;
}

static BtrcGpuBuffer* bvk_buffer_wrap_host(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error) {
    VkDeviceSize alignment = device->hostPointerAlignment;
    if (alignment == 0) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' cannot import host memory", device->info.name);
        return NULL;
    }
    if (((uintptr_t)bytes % alignment) != 0 || (descriptor->size % alignment) != 0) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: host memory must be aligned to %llu bytes and a multiple of it", (unsigned long long)alignment);
        return NULL;
    }
    BtrcGpuBuffer* buffer = calloc(1, sizeof *buffer);
    if (buffer == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory wrapping host memory");
        return NULL;
    }
    buffer->object.kind = BVK_KIND_BUFFER;
    buffer->device = device;
    buffer->size = descriptor->size;
    buffer->storage = BTRC_GPU_STORAGE_SHARED;
    buffer->contents = bytes;
    const VkExternalMemoryHandleTypeFlagBits handle = VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT;
    VkExternalMemoryBufferCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO,
        .handleTypes = (VkExternalMemoryHandleTypeFlags)handle,
    };
    VkBufferCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .pNext = &external,
        .size = descriptor->size,
        .usage = bvk_buffer_usage(descriptor->usage),
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    VkMemoryHostPointerPropertiesEXT pointer = {.sType = VK_STRUCTURE_TYPE_MEMORY_HOST_POINTER_PROPERTIES_EXT};
    VkResult result = device->vk.CreateBuffer(device->device, &create, NULL, &buffer->buffer);
    if (result == VK_SUCCESS) { result = device->vk.GetMemoryHostPointerPropertiesEXT(device->device, handle, bytes, &pointer); }
    if (result == VK_SUCCESS) {
        VkMemoryRequirements requirements;
        device->vk.GetBufferMemoryRequirements(device->device, buffer->buffer, &requirements);
        uint32_t type = bvk_memory_type(device, requirements.memoryTypeBits & pointer.memoryTypeBits, 0, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT);
        VkImportMemoryHostPointerInfoEXT import = {
            .sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_HOST_POINTER_INFO_EXT,
            .handleType = handle,
            .pHostPointer = bytes,
        };
        VkMemoryAllocateInfo allocate = {
            .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
            .pNext = &import,
            .allocationSize = descriptor->size,
            .memoryTypeIndex = type,
        };
        result = type == UINT32_MAX ? VK_ERROR_FEATURE_NOT_PRESENT : bvk_memory_allocate(device, &allocate, &buffer->memory, &buffer->memorySize);
    }
    if (result == VK_SUCCESS) { result = device->vk.BindBufferMemory(device->device, buffer->buffer, buffer->memory, 0); }
    if (result != VK_SUCCESS) {
        if (buffer->buffer != VK_NULL_HANDLE) { device->vk.DestroyBuffer(device->device, buffer->buffer, NULL); }
        if (buffer->memory != VK_NULL_HANDLE) { bvk_memory_free(device, buffer->memory, buffer->memorySize); }
        free(buffer);
        bvk_check(device, result, "importing host memory", error);
        return NULL;
    }
    buffer->release = release;
    buffer->releaseContext = context;
    buffer->hostBytes = bytes;
    return buffer;
}

static void bvk_buffer_free(BtrcGpuBuffer* buffer) {
    BtrcGpuDevice* device = buffer->device;
    device->vk.DestroyBuffer(device->device, buffer->buffer, NULL);
    bvk_memory_free(device, buffer->memory, buffer->memorySize);
    if (buffer->mirror != VK_NULL_HANDLE) {
        device->vk.DestroyBuffer(device->device, buffer->mirror, NULL);
        bvk_memory_free(device, buffer->mirrorMemory, buffer->mirrorMemorySize);
    }
    if (buffer->release != NULL) { buffer->release(buffer->hostBytes, buffer->size, buffer->releaseContext); }
    free(buffer);
}

static void bvk_buffer_destroy(BtrcGpuBuffer* buffer) {
    if (buffer == NULL) { return; }
    bvk_collect(buffer->device);
    if (buffer->object.uses == 0) {
        bvk_buffer_free(buffer);
    } else {
        buffer->object.destroyed = true;
    }
}

static void* bvk_buffer_contents(BtrcGpuBuffer* buffer) { return buffer->contents; }

static void bvk_buffer_did_modify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size) {
    if (buffer->mirror == VK_NULL_HANDLE || size == 0) { return; }
    uint64_t end = offset + size;
    if (buffer->dirtyEnd == buffer->dirtyBegin) {
        buffer->dirtyBegin = offset;
        buffer->dirtyEnd = end;
        return;
    }
    if (offset < buffer->dirtyBegin) { buffer->dirtyBegin = offset; }
    if (end > buffer->dirtyEnd) { buffer->dirtyEnd = end; }
}

/* ------------------------------------------------------------------ */
/* Textures and samplers                                               */
/* ------------------------------------------------------------------ */

static VkImageViewType bvk_view_type(uint32_t dimension) {
    if (dimension == BTRC_GPU_TEXTURE_2D_ARRAY) { return VK_IMAGE_VIEW_TYPE_2D_ARRAY; }
    if (dimension == BTRC_GPU_TEXTURE_3D) { return VK_IMAGE_VIEW_TYPE_3D; }
    return VK_IMAGE_VIEW_TYPE_2D;
}

static void bvk_texture_free(BtrcGpuTexture* texture) {
    BtrcGpuDevice* device = texture->device;
    for (uint32_t index = 0; index < texture->viewCount; index++) { device->vk.DestroyImageView(device->device, texture->views[index].view, NULL); }
    if (texture->view != VK_NULL_HANDLE) { device->vk.DestroyImageView(device->device, texture->view, NULL); }
    /* A swapchain owns its images. */
    if (texture->surface == NULL) {
        if (texture->image != VK_NULL_HANDLE) { device->vk.DestroyImage(device->device, texture->image, NULL); }
        if (texture->memory != VK_NULL_HANDLE) { bvk_memory_free(device, texture->memory, texture->memorySize); }
        for (uint32_t plane = 0; plane < texture->planeMemoryCount; plane++) { bvk_memory_free(device, texture->planeMemory[plane], texture->planeMemorySize[plane]); }
    }
    free(texture->views);
    free(texture->uses);
    free(texture);
}

/* Fills in what every texture has once its image exists: the use records
 * and the whole-image view. */
static bool bvk_texture_finish(BtrcGpuTexture* texture, BtrcGpuError* error) {
    BtrcGpuDevice* device = texture->device;
    texture->uses = calloc((size_t)texture->mips * texture->layers, sizeof *texture->uses);
    if (texture->uses == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a texture");
        return false;
    }
    /* A depth-stencil texture is sampled through its depth aspect. */
    VkImageAspectFlags aspect = (texture->aspect & VK_IMAGE_ASPECT_DEPTH_BIT) != 0 ? VK_IMAGE_ASPECT_DEPTH_BIT : texture->aspect;
    VkImageViewCreateInfo view = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .image = texture->image,
        .viewType = bvk_view_type(texture->descriptor.dimension),
        .format = texture->format,
        .subresourceRange = {aspect, 0, texture->mips, 0, texture->layers},
    };
    return bvk_check(device, device->vk.CreateImageView(device->device, &view, NULL, &texture->view), "vkCreateImageView", error);
}

static BtrcGpuTexture* bvk_texture_create(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error) {
    const BvkFormat* format = bvk_format(descriptor->format);
    BtrcGpuTexture* texture = calloc(1, sizeof *texture);
    if (texture == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a texture");
        return NULL;
    }
    texture->object.kind = BVK_KIND_TEXTURE;
    texture->device = device;
    texture->descriptor = *descriptor;
    texture->descriptor.label = NULL;
    texture->format = format->format;
    texture->aspect = format->aspect;
    texture->mips = descriptor->mipLevels;
    bool volume = descriptor->dimension == BTRC_GPU_TEXTURE_3D;
    texture->layers = volume ? 1u : descriptor->depthOrLayers;
    bool depth = (format->aspect & VK_IMAGE_ASPECT_DEPTH_BIT) != 0;
    VkImageUsageFlags usage = 0;
    if ((descriptor->usage & BTRC_GPU_TEXTURE_SAMPLED) != 0) { usage |= VK_IMAGE_USAGE_SAMPLED_BIT; }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_STORAGE) != 0) { usage |= VK_IMAGE_USAGE_STORAGE_BIT; }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_RENDER_TARGET) != 0) { usage |= depth ? VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT : VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT; }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_COPY_SOURCE) != 0) { usage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT; }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_COPY_DESTINATION) != 0) { usage |= VK_IMAGE_USAGE_TRANSFER_DST_BIT; }
    /* Mip generation blits from one level to the next. */
    if (descriptor->mipLevels > 1) { usage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT; }
    VkImageCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        /* One slice of a 3D render target is attached through a 2D view. */
        .flags = volume && (descriptor->usage & BTRC_GPU_TEXTURE_RENDER_TARGET) != 0 ? VK_IMAGE_CREATE_2D_ARRAY_COMPATIBLE_BIT : 0,
        .imageType = volume ? VK_IMAGE_TYPE_3D : VK_IMAGE_TYPE_2D,
        .format = format->format,
        .extent = {descriptor->width, descriptor->height, volume ? descriptor->depthOrLayers : 1u},
        .mipLevels = descriptor->mipLevels,
        .arrayLayers = texture->layers,
        .samples = bvk_samples(descriptor->sampleCount),
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = usage,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
    };
    VkResult result = device->vk.CreateImage(device->device, &create, NULL, &texture->image);
    if (result == VK_SUCCESS) {
        VkMemoryRequirements requirements;
        device->vk.GetImageMemoryRequirements(device->device, texture->image, &requirements);
        uint32_t type = bvk_memory_type(device, requirements.memoryTypeBits, 0, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        VkMemoryAllocateInfo allocate = {
            .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
            .allocationSize = requirements.size,
            .memoryTypeIndex = type,
        };
        result = type == UINT32_MAX ? VK_ERROR_FEATURE_NOT_PRESENT : bvk_memory_allocate(device, &allocate, &texture->memory, &texture->memorySize);
    }
    if (result == VK_SUCCESS) { result = device->vk.BindImageMemory(device->device, texture->image, texture->memory, 0); }
    if (!bvk_check(device, result, "creating a texture", error) || !bvk_texture_finish(texture, error)) {
        bvk_texture_free(texture);
        return NULL;
    }
    return texture;
}

static void bvk_texture_destroy(BtrcGpuTexture* texture) {
    if (texture == NULL) { return; }
    bvk_collect(texture->device);
    if (texture->object.uses == 0) {
        bvk_texture_free(texture);
    } else {
        texture->object.destroyed = true;
    }
}

/* The 2D view of one mip of one layer (or one slice of a 3D texture), which
 * is what an attachment is. Views are made once and kept with the texture. */
static VkImageView bvk_texture_view(BtrcGpuTexture* texture, uint32_t layer, uint32_t mip, BtrcGpuError* error) {
    for (uint32_t index = 0; index < texture->viewCount; index++) {
        if (texture->views[index].layer == layer && texture->views[index].mip == mip) { return texture->views[index].view; }
    }
    BtrcGpuDevice* device = texture->device;
    BvkView* grown = bvk_grow(texture->views, &texture->viewCapacity, texture->viewCount + 1, sizeof *texture->views);
    if (grown == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating an attachment view");
        return VK_NULL_HANDLE;
    }
    texture->views = grown;
    VkImageViewCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .image = texture->image,
        .viewType = VK_IMAGE_VIEW_TYPE_2D,
        .format = texture->format,
        .subresourceRange = {texture->aspect, mip, 1, layer, 1},
    };
    VkImageView view = VK_NULL_HANDLE;
    if (!bvk_check(device, device->vk.CreateImageView(device->device, &create, NULL, &view), "vkCreateImageView", error)) { return VK_NULL_HANDLE; }
    texture->views[texture->viewCount++] = (BvkView){layer, mip, view};
    return view;
}

#if defined(__linux__) && !defined(__ANDROID__)
/* ---- DMA-BUF import ------------------------------------------------ */

/* Whether the device reads `format` laid out by `modifier` with
 * `planeCount` memory planes for every feature in `needed`, and whether its
 * planes may be bound to separate memory. */
static bool bvk_modifier_supported(BtrcGpuDevice* device, VkFormat format, uint64_t modifier, uint32_t planeCount, VkFormatFeatureFlags needed, bool* disjoint) {
    VkDrmFormatModifierPropertiesListEXT list = {.sType = VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_EXT};
    VkFormatProperties2 properties = {.sType = VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2, .pNext = &list};
    bvk.GetPhysicalDeviceFormatProperties2(device->physical, format, &properties);
    if (list.drmFormatModifierCount == 0) { return false; }
    VkDrmFormatModifierPropertiesEXT* modifiers = calloc(list.drmFormatModifierCount, sizeof *modifiers);
    if (modifiers == NULL) { return false; }
    list.pDrmFormatModifierProperties = modifiers;
    bvk.GetPhysicalDeviceFormatProperties2(device->physical, format, &properties);
    bool supported = false;
    for (uint32_t index = 0; index < list.drmFormatModifierCount; index++) {
        if (modifiers[index].drmFormatModifier != modifier) { continue; }
        VkFormatFeatureFlags features = modifiers[index].drmFormatModifierTilingFeatures;
        supported = modifiers[index].drmFormatModifierPlaneCount == planeCount && (features & needed) == needed;
        *disjoint = (features & VK_FORMAT_FEATURE_DISJOINT_BIT) != 0;
        break;
    }
    free(modifiers);
    return supported;
}

/* Imports one buffer of the image: the whole image, or with `aspect` one
 * memory plane of a disjoint image. The descriptor is duplicated; Vulkan
 * owns the copy once the import succeeds. */
static bool bvk_import_plane(BtrcGpuTexture* texture, int fd, VkImageAspectFlagBits aspect, VkDeviceMemory* memory, uint64_t* size, BtrcGpuError* error) {
    BtrcGpuDevice* device = texture->device;
    VkMemoryFdPropertiesKHR fdProperties = {.sType = VK_STRUCTURE_TYPE_MEMORY_FD_PROPERTIES_KHR};
    VkResult result = device->vk.GetMemoryFdPropertiesKHR(device->device, VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT, fd, &fdProperties);
    if (!bvk_check(device, result, "reading a DMA-BUF's memory types", error)) { return false; }
    VkImagePlaneMemoryRequirementsInfo planeInfo = {.sType = VK_STRUCTURE_TYPE_IMAGE_PLANE_MEMORY_REQUIREMENTS_INFO, .planeAspect = aspect};
    VkImageMemoryRequirementsInfo2 requirementsInfo = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_REQUIREMENTS_INFO_2,
        .pNext = aspect != 0 ? &planeInfo : NULL,
        .image = texture->image,
    };
    VkMemoryRequirements2 requirements = {.sType = VK_STRUCTURE_TYPE_MEMORY_REQUIREMENTS_2};
    device->vk.GetImageMemoryRequirements2(device->device, &requirementsInfo, &requirements);
    uint32_t type = bvk_memory_type(device, fdProperties.memoryTypeBits & requirements.memoryRequirements.memoryTypeBits, 0, 0);
    if (type == UINT32_MAX) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: no memory type of device '%s' holds this DMA-BUF", device->info.name);
        return false;
    }
    /* A unit that fixed its feature macros before this file (strict C11
     * includes first) lacks the POSIX 2008 F_DUPFD_CLOEXEC. */
#if defined(F_DUPFD_CLOEXEC)
    int copy = fcntl(fd, F_DUPFD_CLOEXEC, 0);
#else
    int copy = fcntl(fd, F_DUPFD, 0);
    if (copy >= 0 && fcntl(copy, F_SETFD, FD_CLOEXEC) != 0) {
        close(copy);
        copy = -1;
    }
#endif
    if (copy < 0) {
        bvk_fail(error, BTRC_GPU_INTERNAL, "Vulkan: cannot duplicate a DMA-BUF descriptor");
        return false;
    }
    VkMemoryDedicatedAllocateInfo dedicated = {.sType = VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO, .image = texture->image};
    VkImportMemoryFdInfoKHR import = {
        .sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR,
        /* A disjoint image's planes cannot share one dedicated allocation. */
        .pNext = aspect == 0 ? &dedicated : NULL,
        .handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT,
        .fd = copy,
    };
    VkMemoryAllocateInfo allocate = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .pNext = &import,
        .allocationSize = requirements.memoryRequirements.size,
        .memoryTypeIndex = type,
    };
    result = bvk_memory_allocate(device, &allocate, memory, size);
    if (result != VK_SUCCESS) { close(copy); }
    return bvk_check(device, result, "importing a DMA-BUF", error);
}

/* The same buffer reached through two descriptors. */
static bool bvk_same_buffer(int first, int second) {
    struct stat a, b;
    return first == second || (fstat(first, &a) == 0 && fstat(second, &b) == 0 && a.st_dev == b.st_dev && a.st_ino == b.st_ino);
}

static BtrcGpuTexture* bvk_texture_import_dmabuf(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, const BtrcGpuDmaBufDescriptor* image, BtrcGpuError* error) {
    if (!device->dmabuf) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' lacks DMA-BUF import (VK_EXT_external_memory_dma_buf, VK_EXT_image_drm_format_modifier, VK_EXT_queue_family_foreign)", device->info.name);
        return NULL;
    }
    const BvkFormat* format = bvk_format(descriptor->format);
    VkFormatFeatureFlags needed = 0;
    VkImageUsageFlags usage = 0;
    if ((descriptor->usage & BTRC_GPU_TEXTURE_SAMPLED) != 0) {
        needed |= VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT;
        usage |= VK_IMAGE_USAGE_SAMPLED_BIT;
    }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_COPY_SOURCE) != 0) {
        needed |= VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
        usage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    }
    bool canSplit = false;
    if (!bvk_modifier_supported(device, format->format, image->modifier, image->planeCount, needed, &canSplit)) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' cannot read DRM format 0x%08x with modifier 0x%016llx and %u planes", device->info.name, (unsigned)image->fourcc, (unsigned long long)image->modifier, (unsigned)image->planeCount);
        return NULL;
    }
    bool disjoint = false;
    for (uint32_t plane = 1; plane < image->planeCount; plane++) {
        if (!bvk_same_buffer(image->planes[0].fd, image->planes[plane].fd)) { disjoint = true; }
    }
    if (disjoint && !canSplit) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' cannot bind this modifier's planes to separate buffers", device->info.name);
        return NULL;
    }
    BtrcGpuTexture* texture = calloc(1, sizeof *texture);
    if (texture == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory importing a DMA-BUF");
        return NULL;
    }
    texture->object.kind = BVK_KIND_TEXTURE;
    texture->device = device;
    texture->descriptor = *descriptor;
    texture->descriptor.label = NULL;
    texture->format = format->format;
    texture->aspect = format->aspect;
    texture->mips = 1;
    texture->layers = 1;
    texture->foreignOwned = true;

    VkSubresourceLayout layouts[4];
    memset(layouts, 0, sizeof layouts);
    for (uint32_t plane = 0; plane < image->planeCount; plane++) {
        layouts[plane].offset = image->planes[plane].offset;
        layouts[plane].rowPitch = image->planes[plane].stride;
    }
    VkImageDrmFormatModifierExplicitCreateInfoEXT layout = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_EXPLICIT_CREATE_INFO_EXT,
        .drmFormatModifier = image->modifier,
        .drmFormatModifierPlaneCount = image->planeCount,
        .pPlaneLayouts = layouts,
    };
    VkExternalMemoryImageCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO,
        .pNext = &layout,
        .handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT,
    };
    VkImageCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .pNext = &external,
        .flags = disjoint ? VK_IMAGE_CREATE_DISJOINT_BIT : 0,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = format->format,
        .extent = {image->width, image->height, 1u},
        .mipLevels = 1,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,
        .usage = usage,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        /* External memory starts UNDEFINED (VUID-VkImageCreateInfo-pNext-01443);
         * the producer's contents are kept by the first barrier, which
         * acquires the image from the foreign queue family in GENERAL. */
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
    };
    bool imported = bvk_check(device, device->vk.CreateImage(device->device, &create, NULL, &texture->image), "creating a DMA-BUF image", error);
    if (imported && !disjoint) {
        imported = bvk_import_plane(texture, image->planes[0].fd, 0, &texture->memory, &texture->memorySize, error)
            && bvk_check(device, device->vk.BindImageMemory(device->device, texture->image, texture->memory, 0), "binding a DMA-BUF", error);
    } else if (imported) {
        static const VkImageAspectFlagBits aspects[4] = {
            VK_IMAGE_ASPECT_MEMORY_PLANE_0_BIT_EXT, VK_IMAGE_ASPECT_MEMORY_PLANE_1_BIT_EXT,
            VK_IMAGE_ASPECT_MEMORY_PLANE_2_BIT_EXT, VK_IMAGE_ASPECT_MEMORY_PLANE_3_BIT_EXT,
        };
        VkBindImagePlaneMemoryInfo planes[4];
        VkBindImageMemoryInfo binds[4];
        for (uint32_t plane = 0; imported && plane < image->planeCount; plane++) {
            VkDeviceMemory* memory = plane == 0 ? &texture->memory : &texture->planeMemory[plane - 1];
            uint64_t* size = plane == 0 ? &texture->memorySize : &texture->planeMemorySize[plane - 1];
            imported = bvk_import_plane(texture, image->planes[plane].fd, aspects[plane], memory, size, error);
            if (imported && plane > 0) { texture->planeMemoryCount = plane; }
            planes[plane] = (VkBindImagePlaneMemoryInfo){.sType = VK_STRUCTURE_TYPE_BIND_IMAGE_PLANE_MEMORY_INFO, .planeAspect = aspects[plane]};
            binds[plane] = (VkBindImageMemoryInfo){.sType = VK_STRUCTURE_TYPE_BIND_IMAGE_MEMORY_INFO, .pNext = &planes[plane], .image = texture->image, .memory = *memory};
        }
        imported = imported && bvk_check(device, device->vk.BindImageMemory2(device->device, image->planeCount, binds), "binding a DMA-BUF's planes", error);
    }
    if (imported) {
        texture->uses = calloc(1, sizeof *texture->uses);
        if (texture->uses == NULL) {
            bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory importing a DMA-BUF");
            imported = false;
        } else {
            texture->uses[0].layout = VK_IMAGE_LAYOUT_GENERAL;
        }
    }
    /* A view exists only where one can be made: for sampling. */
    if (imported && (usage & VK_IMAGE_USAGE_SAMPLED_BIT) != 0) {
        VkImageViewCreateInfo view = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
            .image = texture->image,
            .viewType = VK_IMAGE_VIEW_TYPE_2D,
            .format = texture->format,
            .subresourceRange = {texture->aspect, 0, 1, 0, 1},
        };
        imported = bvk_check(device, device->vk.CreateImageView(device->device, &view, NULL, &texture->view), "vkCreateImageView", error);
    }
    if (!imported) {
        bvk_texture_free(texture);
        return NULL;
    }
    return texture;
}
#endif

static VkSamplerAddressMode bvk_address(uint32_t mode) {
    if (mode == BTRC_GPU_ADDRESS_REPEAT) { return VK_SAMPLER_ADDRESS_MODE_REPEAT; }
    if (mode == BTRC_GPU_ADDRESS_MIRROR_REPEAT) { return VK_SAMPLER_ADDRESS_MODE_MIRRORED_REPEAT; }
    return VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
}

static BtrcGpuSampler* bvk_sampler_create(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuSampler* sampler = calloc(1, sizeof *sampler);
    if (sampler == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a sampler");
        return NULL;
    }
    sampler->object.kind = BVK_KIND_SAMPLER;
    sampler->device = device;
    float anisotropy = (float)descriptor->maxAnisotropy;
    if (anisotropy > device->limits.maxSamplerAnisotropy) { anisotropy = device->limits.maxSamplerAnisotropy; }
    bool anisotropic = device->anisotropy && descriptor->maxAnisotropy > 1;
    VkSamplerCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .magFilter = descriptor->magFilter == BTRC_GPU_FILTER_LINEAR ? VK_FILTER_LINEAR : VK_FILTER_NEAREST,
        .minFilter = descriptor->minFilter == BTRC_GPU_FILTER_LINEAR ? VK_FILTER_LINEAR : VK_FILTER_NEAREST,
        .mipmapMode = descriptor->mipFilter == BTRC_GPU_FILTER_LINEAR ? VK_SAMPLER_MIPMAP_MODE_LINEAR : VK_SAMPLER_MIPMAP_MODE_NEAREST,
        .addressModeU = bvk_address(descriptor->addressU),
        .addressModeV = bvk_address(descriptor->addressV),
        .addressModeW = bvk_address(descriptor->addressW),
        .anisotropyEnable = anisotropic ? VK_TRUE : VK_FALSE,
        .maxAnisotropy = anisotropic ? anisotropy : 1.0f,
        .maxLod = VK_LOD_CLAMP_NONE,
    };
    if (!bvk_check(device, device->vk.CreateSampler(device->device, &create, NULL, &sampler->sampler), "vkCreateSampler", error)) {
        free(sampler);
        return NULL;
    }
    return sampler;
}

static void bvk_sampler_free(BtrcGpuSampler* sampler) {
    sampler->device->vk.DestroySampler(sampler->device->device, sampler->sampler, NULL);
    free(sampler);
}

static void bvk_sampler_destroy(BtrcGpuSampler* sampler) {
    if (sampler == NULL) { return; }
    bvk_collect(sampler->device);
    if (sampler->object.uses == 0) {
        bvk_sampler_free(sampler);
    } else {
        sampler->object.destroyed = true;
    }
}

/* ------------------------------------------------------------------ */
/* Pipelines                                                           */
/* ------------------------------------------------------------------ */

static VkShaderStageFlagBits bvk_shader_stage(uint32_t stage) {
    if (stage == BTRC_GPU_STAGE_VERTEX) { return VK_SHADER_STAGE_VERTEX_BIT; }
    if (stage == BTRC_GPU_STAGE_PIXEL) { return VK_SHADER_STAGE_FRAGMENT_BIT; }
    return VK_SHADER_STAGE_COMPUTE_BIT;
}

static VkDescriptorType bvk_descriptor_type(uint32_t kind) {
    switch (kind) {
        case BTRC_GPU_BINDING_TEXTURE: return VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
        case BTRC_GPU_BINDING_STORAGE_TEXTURE: return VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        case BTRC_GPU_BINDING_SAMPLED_TEXTURE: return VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        case BTRC_GPU_BINDING_SAMPLER: return VK_DESCRIPTOR_TYPE_SAMPLER;
        default: return VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; /* buffers and the uniform block */
    }
}

/* The descriptor set layout of one stage: one binding per descriptor row,
 * at the row's slot. */
static bool bvk_set_layout(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, VkDescriptorSetLayout* layout, BtrcGpuError* error) {
    VkDescriptorSetLayoutBinding bindings[BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t count = shader->bindingCount < BTRC_GPU_MAX_BINDING_SLOTS ? shader->bindingCount : BTRC_GPU_MAX_BINDING_SLOTS;
    for (uint32_t index = 0; index < count; index++) {
        bindings[index] = (VkDescriptorSetLayoutBinding){
            .binding = shader->bindings[index].slot,
            .descriptorType = bvk_descriptor_type(shader->bindings[index].kind),
            .descriptorCount = 1,
            .stageFlags = (VkShaderStageFlags)bvk_shader_stage(shader->stage),
        };
    }
    VkDescriptorSetLayoutCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount = count,
        .pBindings = bindings,
    };
    return bvk_check(device, device->vk.CreateDescriptorSetLayout(device->device, &create, NULL, layout), "vkCreateDescriptorSetLayout", error);
}

/* Vulkan 1.1 requires SPIR-V <= 1.3 unless VK_KHR_spirv_1_4 is enabled, and
 * SPIR-V 1.3 forbids non-Input/Output OpVariables in OpEntryPoint interfaces.
 * Downgrade emitted SPIR-V 1.5 payloads cleanly when running on Vulkan 1.1. */
static uint32_t* bvk_downgrade_spirv_1_3(const uint32_t* words, size_t wordCount, size_t* outWordCount) {
    if (wordCount < 5 || words[0] != 0x07230203u || words[1] <= 0x00010300u) { return NULL; }
    uint32_t bound = words[3];
    uint8_t* isIoVar = bound > 0 ? calloc(bound, sizeof *isIoVar) : NULL;
    if (bound > 0 && isIoVar == NULL) { return NULL; }
    for (size_t i = 5; i < wordCount;) {
        uint32_t op = words[i] & 0xffffu;
        uint32_t wc = words[i] >> 16;
        if (wc == 0 || i + wc > wordCount) {
            free(isIoVar);
            return NULL;
        }
        if (op == 59u && wc >= 4u) {
            uint32_t id = words[i + 2];
            uint32_t sc = words[i + 3];
            if (id < bound && (sc == 1u || sc == 3u)) { isIoVar[id] = 1u; }
        }
        i += wc;
    }
    uint32_t* copy = malloc(wordCount * sizeof *copy);
    if (copy == NULL) {
        free(isIoVar);
        return NULL;
    }
    memcpy(copy, words, 5u * sizeof *copy);
    copy[1] = 0x00010300u;
    size_t out = 5;
    for (size_t i = 5; i < wordCount;) {
        uint32_t op = words[i] & 0xffffu;
        uint32_t wc = words[i] >> 16;
        if (op == 15u && wc >= 4u) {
            size_t j = 3;
            while (j < wc) {
                uint32_t w = words[i + j];
                j++;
                if ((w & 0xffu) == 0u || ((w >> 8) & 0xffu) == 0u || ((w >> 16) & 0xffu) == 0u || ((w >> 24) & 0xffu) == 0u) { break; }
            }
            size_t start = out;
            memcpy(copy + out, words + i, j * sizeof *copy);
            out += j;
            for (size_t k = j; k < wc; k++) {
                uint32_t vid = words[i + k];
                if (vid < bound && isIoVar[vid]) { copy[out++] = vid; }
            }
            copy[start] = ((uint32_t)(out - start) << 16) | 15u;
        } else {
            memcpy(copy + out, words + i, wc * sizeof *copy);
            out += wc;
        }
        i += wc;
    }
    free(isIoVar);
    *outWordCount = out;
    return copy;
}

/* The shader module of a descriptor's SPIR-V payload. */
static bool bvk_shader_module(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, VkShaderModule* module, const char** entry, BtrcGpuError* error) {
    for (uint32_t index = 0; index < shader->payloadCount; index++) {
        const BtrcGpuShaderPayload* payload = &shader->payloads[index];
        if (payload->format != BTRC_GPU_PAYLOAD_SPIRV) { continue; }
        uint32_t* downgraded = NULL;
        size_t codeSize = (size_t)payload->size;
        const uint32_t* codeWords = payload->data;
        if (!device->isVulkan12 && (codeSize & 3u) == 0u) {
            size_t downgradedWords = 0;
            downgraded = bvk_downgrade_spirv_1_3(codeWords, codeSize / sizeof(uint32_t), &downgradedWords);
            if (downgraded != NULL) {
                codeWords = downgraded;
                codeSize = downgradedWords * sizeof(uint32_t);
            }
        }
        VkShaderModuleCreateInfo create = {
            .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
            .codeSize = codeSize,
            .pCode = codeWords,
        };
        VkResult result = device->vk.CreateShaderModule(device->device, &create, NULL, module);
        free(downgraded);
        if (result != VK_SUCCESS) {
            if (result == VK_ERROR_DEVICE_LOST) { atomic_store(&device->lost, true); }
            BtrcGpuStatus status = result == VK_ERROR_OUT_OF_HOST_MEMORY || result == VK_ERROR_OUT_OF_DEVICE_MEMORY ? BTRC_GPU_OUT_OF_MEMORY : BTRC_GPU_SHADER_REJECTED;
            btrcGpuTelemetryEmitError((int32_t)status);
            bvk_fail(error, status, "Vulkan: the SPIR-V of shader '%s' was refused: %s", shader->name, bvk_result_name(result));
            return false;
        }
        *entry = payload->entry;
        return true;
    }
    btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SHADER_REJECTED);
    bvk_fail(error, BTRC_GPU_SHADER_REJECTED, "Vulkan: shader '%s' has no SPIR-V payload", shader->name);
    return false;
}

static char* bvk_copy_string(const char* text) {
    if (text == NULL) { return NULL; }
    size_t length = strlen(text) + 1u;
    char* copy = (char*)malloc(length);
    if (copy != NULL) { memcpy(copy, text, length); }
    return copy;
}

static void bvk_owned_shader_free(BvkOwnedShader* owned) {
    if (owned == NULL) { return; }
    if (owned->bindingNames != NULL) {
        for (uint32_t index = 0u; index < owned->bindingCount; index++) {
            free(owned->bindingNames[index]);
        }
        free(owned->bindingNames);
    }
    free(owned->bindings);
    free(owned->name);
    free(owned);
}

static BvkOwnedShader* bvk_owned_shader_clone(const BtrcGpuShaderDescriptor* source) {
    if (source == NULL) { return NULL; }
    BvkOwnedShader* owned = (BvkOwnedShader*)calloc(1u, sizeof *owned);
    if (owned == NULL) { return NULL; }
    owned->descriptor = *source;
    owned->descriptor.name = NULL;
    owned->descriptor.payloads = NULL;
    owned->descriptor.payloadCount = 0u;
    owned->descriptor.bindings = NULL;
    owned->descriptor.bindingCount = 0u;
    owned->descriptor.attributes = NULL;
    owned->descriptor.attributeCount = 0u;
    owned->descriptor.vertexBuffers = NULL;
    owned->descriptor.vertexBufferCount = 0u;
    owned->descriptor.specializationTypes = NULL;
    owned->descriptor.specializationValues = NULL;
    owned->descriptor.specializationCount = 0u;
    if (source->name != NULL) {
        owned->name = bvk_copy_string(source->name);
        if (owned->name == NULL) {
            bvk_owned_shader_free(owned);
            return NULL;
        }
        owned->descriptor.name = owned->name;
    }
    if (source->bindingCount > 0u && source->bindings != NULL) {
        owned->bindings = (BtrcGpuBindingDescriptor*)calloc(source->bindingCount, sizeof *owned->bindings);
        owned->bindingNames = (char**)calloc(source->bindingCount, sizeof *owned->bindingNames);
        if (owned->bindings == NULL || owned->bindingNames == NULL) {
            bvk_owned_shader_free(owned);
            return NULL;
        }
        owned->bindingCount = source->bindingCount;
        for (uint32_t index = 0u; index < source->bindingCount; index++) {
            owned->bindings[index] = source->bindings[index];
            owned->bindings[index].name = NULL;
            if (source->bindings[index].name != NULL) {
                owned->bindingNames[index] = bvk_copy_string(source->bindings[index].name);
                if (owned->bindingNames[index] == NULL) {
                    bvk_owned_shader_free(owned);
                    return NULL;
                }
                owned->bindings[index].name = owned->bindingNames[index];
            }
        }
        owned->descriptor.bindings = owned->bindings;
        owned->descriptor.bindingCount = source->bindingCount;
    }
    return owned;
}

static void bvk_pipeline_free(BtrcGpuPipeline* pipeline) {
    BtrcGpuDevice* device = pipeline->device;
    /* A render pipeline's first variant is `pipeline` itself. */
    for (uint32_t index = 0; index < pipeline->variantCount; index++) {
        if (pipeline->variants[index].pipeline != pipeline->pipeline) { device->vk.DestroyPipeline(device->device, pipeline->variants[index].pipeline, NULL); }
    }
    if (pipeline->pipeline != VK_NULL_HANDLE) { device->vk.DestroyPipeline(device->device, pipeline->pipeline, NULL); }
    if (pipeline->layout != VK_NULL_HANDLE) { device->vk.DestroyPipelineLayout(device->device, pipeline->layout, NULL); }
    for (uint32_t index = 0; index < 2; index++) {
        free((void*)pipeline->specializations[index].pMapEntries);
        if (pipeline->setLayouts[index] != VK_NULL_HANDLE) { device->vk.DestroyDescriptorSetLayout(device->device, pipeline->setLayouts[index], NULL); }
        if (pipeline->modules[index] != VK_NULL_HANDLE) { device->vk.DestroyShaderModule(device->device, pipeline->modules[index], NULL); }
    }
    free(pipeline->variants);
    bvk_owned_shader_free(pipeline->ownedShader);
    free(pipeline);
}

static void bvk_pipeline_destroy(BtrcGpuPipeline* pipeline) {
    if (pipeline == NULL) { return; }
    bvk_collect(pipeline->device);
    if (pipeline->object.uses == 0) {
        bvk_pipeline_free(pipeline);
    } else {
        pipeline->object.destroyed = true;
    }
}

/* The map addresses the low bytes of each canonical 64-bit slot. All
 * supported Vulkan targets are little-endian. SPIR-V Boolean uses VkBool32. */
static bool bvk_specializations(const BtrcGpuShaderDescriptor* shader, VkSpecializationInfo* info, BtrcGpuError* error) {
    uint32_t count = shader->specializationCount;
    if (count == 0u || shader->specializationValues == NULL) { return true; }
    if (count > UINT32_MAX / sizeof(uint64_t)) {
        bvk_fail(error, BTRC_GPU_INVALID_ARGUMENT, "Vulkan: invalid specialization data for shader '%s'", shader->name);
        return false;
    }
    VkSpecializationMapEntry* entries = calloc(count, sizeof *entries);
    if (entries == NULL) { bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory specializing shader '%s'", shader->name); return false; }
    for (uint32_t i = 0u; i < count; i++) {
        size_t size;
        switch (shader->specializationTypes[i]) {
        case BTRC_GPU_SPECIALIZE_U8: size = 1u; break;
        case BTRC_GPU_SPECIALIZE_F16: case BTRC_GPU_SPECIALIZE_BF16: size = 2u; break;
        case BTRC_GPU_SPECIALIZE_I64: case BTRC_GPU_SPECIALIZE_U64: size = 8u; break;
        default: size = 4u; break;
        }
        entries[i] = (VkSpecializationMapEntry){.constantID = i, .offset = i * (uint32_t)sizeof(uint64_t), .size = size};
    }
    *info = (VkSpecializationInfo){.mapEntryCount = count, .pMapEntries = entries, .dataSize = (size_t)count * sizeof(uint64_t), .pData = shader->specializationValues};
    return true;
}

/* Allocates a pipeline record with its set layouts and pipeline layout:
 * descriptor set s belongs to stage s. */
static BtrcGpuPipeline* bvk_pipeline_begin(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* first, const BtrcGpuShaderDescriptor* second, BtrcGpuError* error) {
    BtrcGpuPipeline* pipeline = calloc(1, sizeof *pipeline);
    if (pipeline == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a pipeline");
        return NULL;
    }
    pipeline->object.kind = BVK_KIND_PIPELINE;
    pipeline->device = device;
    pipeline->shaders[0] = first;
    pipeline->shaders[1] = second;
    pipeline->stageCount = second != NULL ? 2u : 1u;
    for (uint32_t stage = 0; stage < pipeline->stageCount; stage++) {
        if (!bvk_specializations(pipeline->shaders[stage], &pipeline->specializations[stage], error) || !bvk_set_layout(device, pipeline->shaders[stage], &pipeline->setLayouts[stage], error)) {
            bvk_pipeline_free(pipeline);
            return NULL;
        }
    }
    VkPipelineLayoutCreateInfo layout = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .setLayoutCount = pipeline->stageCount,
        .pSetLayouts = pipeline->setLayouts,
    };
    if (!bvk_check(device, device->vk.CreatePipelineLayout(device->device, &layout, NULL, &pipeline->layout), "vkCreatePipelineLayout", error)) {
        bvk_pipeline_free(pipeline);
        return NULL;
    }
    return pipeline;
}

static BtrcGpuPipeline* bvk_compute_pipeline_create(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error) {
    BtrcGpuPipeline* pipeline = bvk_pipeline_begin(device, shader, NULL, error);
    if (pipeline == NULL) { return NULL; }
    pipeline->bindPoint = VK_PIPELINE_BIND_POINT_COMPUTE;
    VkShaderModule module = VK_NULL_HANDLE;
    const char* entry = NULL;
    if (!bvk_shader_module(device, shader, &module, &entry, error)) {
        bvk_pipeline_free(pipeline);
        return NULL;
    }
    VkComputePipelineCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .stage = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
            .stage = VK_SHADER_STAGE_COMPUTE_BIT,
            .module = module,
            .pName = entry,
            .pSpecializationInfo = shader->specializationCount == 0u ? NULL : &pipeline->specializations[0],
        },
        .layout = pipeline->layout,
    };
    VkResult result = device->vk.CreateComputePipelines(device->device, device->pipelineCache, 1, &create, NULL, &pipeline->pipeline);
    device->vk.DestroyShaderModule(device->device, module, NULL);
    if (!bvk_check(device, result, "vkCreateComputePipelines", error)) {
        bvk_pipeline_free(pipeline);
        return NULL;
    }
    return pipeline;
}

static VkAttachmentLoadOp bvk_load(uint32_t action) {
    if (action == BTRC_GPU_LOAD_CLEAR) { return VK_ATTACHMENT_LOAD_OP_CLEAR; }
    if (action == BTRC_GPU_LOAD_KEEP) { return VK_ATTACHMENT_LOAD_OP_LOAD; }
    return VK_ATTACHMENT_LOAD_OP_DONT_CARE;
}

static VkAttachmentStoreOp bvk_store(uint32_t action) { return action == BTRC_GPU_STORE_KEEP ? VK_ATTACHMENT_STORE_OP_STORE : VK_ATTACHMENT_STORE_OP_DONT_CARE; }

/* The render pass for a key, made once per device. Attachments are the
 * colors in order, then the resolve targets of those that have one, then
 * depth-stencil. Every attachment enters and leaves in its attachment
 * layout: the encoder puts the transitions around the pass itself. */
static VkRenderPass bvk_render_pass(BtrcGpuDevice* device, const BvkPassKey* key, BtrcGpuError* error) {
    for (uint32_t index = 0; index < device->passCount; index++) {
        if (memcmp(&device->passes[index].key, key, sizeof *key) == 0) { return device->passes[index].pass; }
    }
    BvkPass* grown = bvk_grow(device->passes, &device->passCapacity, device->passCount + 1, sizeof *device->passes);
    if (grown == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a render pass");
        return VK_NULL_HANDLE;
    }
    device->passes = grown;
    VkAttachmentDescription attachments[2 * BTRC_GPU_MAX_COLOR_TARGETS + 1];
    VkAttachmentReference colors[BTRC_GPU_MAX_COLOR_TARGETS];
    VkAttachmentReference resolves[BTRC_GPU_MAX_COLOR_TARGETS];
    VkAttachmentReference depth = {VK_ATTACHMENT_UNUSED, VK_IMAGE_LAYOUT_UNDEFINED};
    uint32_t count = 0;
    bool resolving = false;
    for (uint32_t index = 0; index < key->colorCount; index++) {
        attachments[count] = (VkAttachmentDescription){
            .format = key->colors[index],
            .samples = bvk_samples(key->samples),
            .loadOp = bvk_load(key->colorLoad[index]),
            .storeOp = bvk_store(key->colorStore[index]),
            .stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
            .stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
            .initialLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
            .finalLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
        };
        colors[index] = (VkAttachmentReference){count++, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    }
    for (uint32_t index = 0; index < key->colorCount; index++) {
        resolves[index] = (VkAttachmentReference){VK_ATTACHMENT_UNUSED, VK_IMAGE_LAYOUT_UNDEFINED};
        if (key->resolve[index] == 0) { continue; }
        resolving = true;
        attachments[count] = (VkAttachmentDescription){
            .format = key->colors[index],
            .samples = VK_SAMPLE_COUNT_1_BIT,
            .loadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
            .storeOp = VK_ATTACHMENT_STORE_OP_STORE,
            .stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
            .stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
            .initialLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
            .finalLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
        };
        resolves[index] = (VkAttachmentReference){count++, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    }
    if (key->depth != VK_FORMAT_UNDEFINED) {
        attachments[count] = (VkAttachmentDescription){
            .format = key->depth,
            .samples = bvk_samples(key->samples),
            .loadOp = bvk_load(key->depthLoad),
            .storeOp = bvk_store(key->depthStore),
            .stencilLoadOp = bvk_load(key->stencilLoad),
            .stencilStoreOp = bvk_store(key->stencilStore),
            .initialLayout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL,
            .finalLayout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL,
        };
        depth = (VkAttachmentReference){count++, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL};
    }
    VkSubpassDescription subpass = {
        .pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS,
        .colorAttachmentCount = key->colorCount,
        .pColorAttachments = colors,
        .pResolveAttachments = resolving ? resolves : NULL,
        .pDepthStencilAttachment = key->depth != VK_FORMAT_UNDEFINED ? &depth : NULL,
    };
    VkRenderPassCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
        .attachmentCount = count,
        .pAttachments = attachments,
        .subpassCount = 1,
        .pSubpasses = &subpass,
    };
    VkRenderPass pass = VK_NULL_HANDLE;
    if (!bvk_check(device, device->vk.CreateRenderPass(device->device, &create, NULL, &pass), "vkCreateRenderPass", error)) { return VK_NULL_HANDLE; }
    device->passes[device->passCount].key = *key;
    device->passes[device->passCount].pass = pass;
    device->passCount++;
    return pass;
}

static VkFormat bvk_vertex_format(uint32_t format) {
    static const VkFormat formats[] = {
        [BTRC_GPU_VERTEX_FLOAT] = VK_FORMAT_R32_SFLOAT,
        [BTRC_GPU_VERTEX_FLOAT2] = VK_FORMAT_R32G32_SFLOAT,
        [BTRC_GPU_VERTEX_FLOAT3] = VK_FORMAT_R32G32B32_SFLOAT,
        [BTRC_GPU_VERTEX_FLOAT4] = VK_FORMAT_R32G32B32A32_SFLOAT,
        [BTRC_GPU_VERTEX_INT] = VK_FORMAT_R32_SINT,
        [BTRC_GPU_VERTEX_INT2] = VK_FORMAT_R32G32_SINT,
        [BTRC_GPU_VERTEX_INT3] = VK_FORMAT_R32G32B32_SINT,
        [BTRC_GPU_VERTEX_INT4] = VK_FORMAT_R32G32B32A32_SINT,
        [BTRC_GPU_VERTEX_UINT] = VK_FORMAT_R32_UINT,
        [BTRC_GPU_VERTEX_UINT2] = VK_FORMAT_R32G32_UINT,
        [BTRC_GPU_VERTEX_UINT3] = VK_FORMAT_R32G32B32_UINT,
        [BTRC_GPU_VERTEX_UINT4] = VK_FORMAT_R32G32B32A32_UINT,
    };
    if (format >= sizeof formats / sizeof formats[0]) { return VK_FORMAT_UNDEFINED; }
    return formats[format];
}

static VkStencilOp bvk_stencil_operation(uint32_t operation) {
    switch (operation) {
        case BTRC_GPU_STENCIL_ZERO: return VK_STENCIL_OP_ZERO;
        case BTRC_GPU_STENCIL_REPLACE: return VK_STENCIL_OP_REPLACE;
        case BTRC_GPU_STENCIL_INCREMENT_CLAMP: return VK_STENCIL_OP_INCREMENT_AND_CLAMP;
        case BTRC_GPU_STENCIL_DECREMENT_CLAMP: return VK_STENCIL_OP_DECREMENT_AND_CLAMP;
        case BTRC_GPU_STENCIL_INVERT: return VK_STENCIL_OP_INVERT;
        case BTRC_GPU_STENCIL_INCREMENT_WRAP: return VK_STENCIL_OP_INCREMENT_AND_WRAP;
        case BTRC_GPU_STENCIL_DECREMENT_WRAP: return VK_STENCIL_OP_DECREMENT_AND_WRAP;
        default: return VK_STENCIL_OP_KEEP;
    }
}

static VkStencilOpState bvk_stencil_face(const BtrcGpuStencilFace* face, const BtrcGpuRenderPipelineDescriptor* descriptor) {
    return (VkStencilOpState){
        .failOp = bvk_stencil_operation(face->fail),
        .passOp = bvk_stencil_operation(face->pass),
        .depthFailOp = bvk_stencil_operation(face->depthFail),
        .compareOp = bvk_compare(face->compare),
        .compareMask = descriptor->stencilReadMask,
        .writeMask = descriptor->stencilWriteMask,
    };
}

static VkPipelineColorBlendAttachmentState bvk_blend(uint32_t blend) {
    VkPipelineColorBlendAttachmentState state = {
        .colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT | VK_COLOR_COMPONENT_B_BIT | VK_COLOR_COMPONENT_A_BIT,
    };
    if (blend == BTRC_GPU_BLEND_ALPHA || blend == BTRC_GPU_BLEND_PREMULTIPLIED || blend == BTRC_GPU_BLEND_ADDITIVE) {
        state.blendEnable = VK_TRUE;
        state.colorBlendOp = VK_BLEND_OP_ADD;
        state.alphaBlendOp = VK_BLEND_OP_ADD;
        state.srcColorBlendFactor = blend == BTRC_GPU_BLEND_ALPHA ? VK_BLEND_FACTOR_SRC_ALPHA : VK_BLEND_FACTOR_ONE;
        state.srcAlphaBlendFactor = VK_BLEND_FACTOR_ONE;
        state.dstColorBlendFactor = blend == BTRC_GPU_BLEND_ADDITIVE ? VK_BLEND_FACTOR_ONE : VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA;
        state.dstAlphaBlendFactor = state.dstColorBlendFactor;
    }
    return state;
}

static VkPrimitiveTopology bvk_topology(uint32_t topology) {
    if (topology == BTRC_GPU_TOPOLOGY_TRIANGLE_STRIP) { return VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP; }
    if (topology == BTRC_GPU_TOPOLOGY_LINE_LIST) { return VK_PRIMITIVE_TOPOLOGY_LINE_LIST; }
    if (topology == BTRC_GPU_TOPOLOGY_POINT_LIST) { return VK_PRIMITIVE_TOPOLOGY_POINT_LIST; }
    return VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
}

/* The VkPipeline of a render pipeline for passes that resolve the color
 * targets in `resolveMask`. Its render pass differs from the batch's only in
 * load and store actions, which compatibility ignores. */
static bool bvk_render_pipeline_build(BtrcGpuDevice* device, BtrcGpuPipeline* pipeline, uint32_t resolveMask, VkPipeline* built, BtrcGpuError* error) {
    const BtrcGpuRenderPipelineDescriptor* descriptor = &pipeline->render;
    BvkPassKey key;
    memset(&key, 0, sizeof key);
    key.colorCount = descriptor->colorTargetCount;
    key.samples = descriptor->sampleCount;
    for (uint32_t index = 0; index < descriptor->colorTargetCount; index++) {
        key.colors[index] = bvk_format(descriptor->colorFormats[index])->format;
        key.colorLoad[index] = BTRC_GPU_LOAD_KEEP;
        key.colorStore[index] = BTRC_GPU_STORE_KEEP;
        key.resolve[index] = (resolveMask & (1u << index)) != 0 ? 1 : 0;
    }
    key.depth = bvk_format(descriptor->depthStencilFormat)->format;
    if (key.depth != VK_FORMAT_UNDEFINED) {
        key.depthLoad = BTRC_GPU_LOAD_KEEP;
        key.depthStore = BTRC_GPU_STORE_KEEP;
        key.stencilLoad = BTRC_GPU_LOAD_KEEP;
        key.stencilStore = BTRC_GPU_STORE_KEEP;
    }
    VkRenderPass pass = bvk_render_pass(device, &key, error);
    if (pass == VK_NULL_HANDLE) { return false; }
    VkPipelineShaderStageCreateInfo stages[2] = {
        {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_VERTEX_BIT, .module = pipeline->modules[0], .pName = pipeline->entries[0], .pSpecializationInfo = descriptor->vertex->specializationCount == 0u ? NULL : &pipeline->specializations[0]},
        {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_FRAGMENT_BIT, .module = pipeline->modules[1], .pName = pipeline->entries[1], .pSpecializationInfo = descriptor->pixel->specializationCount == 0u ? NULL : &pipeline->specializations[1]},
    };

    const BtrcGpuShaderDescriptor* vertex = descriptor->vertex;
    VkVertexInputBindingDescription buffers[BTRC_GPU_MAX_VERTEX_BUFFERS];
    VkVertexInputAttributeDescription attributes[BTRC_GPU_MAX_VERTEX_ATTRIBUTES];
    uint32_t bufferCount = vertex->vertexBufferCount < BTRC_GPU_MAX_VERTEX_BUFFERS ? vertex->vertexBufferCount : BTRC_GPU_MAX_VERTEX_BUFFERS;
    uint32_t attributeCount = vertex->attributeCount < BTRC_GPU_MAX_VERTEX_ATTRIBUTES ? vertex->attributeCount : BTRC_GPU_MAX_VERTEX_ATTRIBUTES;
    for (uint32_t index = 0; index < bufferCount; index++) {
        buffers[index] = (VkVertexInputBindingDescription){
            .binding = index,
            .stride = vertex->vertexBuffers[index].stride,
            .inputRate = vertex->vertexBuffers[index].step == BTRC_GPU_STEP_INSTANCE ? VK_VERTEX_INPUT_RATE_INSTANCE : VK_VERTEX_INPUT_RATE_VERTEX,
        };
    }
    for (uint32_t index = 0; index < attributeCount; index++) {
        attributes[index] = (VkVertexInputAttributeDescription){
            .location = vertex->attributes[index].location,
            .binding = vertex->attributes[index].buffer,
            .format = bvk_vertex_format(vertex->attributes[index].format),
            .offset = vertex->attributes[index].offset,
        };
    }
    VkPipelineVertexInputStateCreateInfo input = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO,
        .vertexBindingDescriptionCount = bufferCount,
        .pVertexBindingDescriptions = buffers,
        .vertexAttributeDescriptionCount = attributeCount,
        .pVertexAttributeDescriptions = attributes,
    };
    VkPipelineInputAssemblyStateCreateInfo assembly = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        .topology = bvk_topology(descriptor->topology),
    };
    VkPipelineViewportStateCreateInfo viewport = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount = 1,
        .scissorCount = 1,
    };
    VkCullModeFlags cull = VK_CULL_MODE_NONE;
    if (descriptor->cullMode == BTRC_GPU_CULL_FRONT) { cull = VK_CULL_MODE_FRONT_BIT; }
    if (descriptor->cullMode == BTRC_GPU_CULL_BACK) { cull = VK_CULL_MODE_BACK_BIT; }
    VkPipelineRasterizationStateCreateInfo raster = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
        .polygonMode = VK_POLYGON_MODE_FILL,
        .cullMode = cull,
        /* The emitter negated clip-space y, so winding on the target reads
         * as the source wrote it and the two values map one to one. */
        .frontFace = descriptor->frontFace == BTRC_GPU_FRONT_CLOCKWISE ? VK_FRONT_FACE_CLOCKWISE : VK_FRONT_FACE_COUNTER_CLOCKWISE,
        .lineWidth = 1.0f,
    };
    VkPipelineMultisampleStateCreateInfo multisample = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
        .rasterizationSamples = bvk_samples(descriptor->sampleCount),
    };
    bool depth = key.depth != VK_FORMAT_UNDEFINED;
    VkPipelineDepthStencilStateCreateInfo depthStencil = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO,
        .depthTestEnable = depth && (descriptor->depthWrite || descriptor->depthCompare != BTRC_GPU_COMPARE_ALWAYS) ? VK_TRUE : VK_FALSE,
        .depthWriteEnable = depth && descriptor->depthWrite ? VK_TRUE : VK_FALSE,
        .depthCompareOp = bvk_compare(descriptor->depthCompare),
        .stencilTestEnable = depth && descriptor->stencilEnabled ? VK_TRUE : VK_FALSE,
        .front = bvk_stencil_face(&descriptor->stencilFront, descriptor),
        .back = bvk_stencil_face(&descriptor->stencilBack, descriptor),
        .maxDepthBounds = 1.0f,
    };
    VkPipelineColorBlendAttachmentState blends[BTRC_GPU_MAX_COLOR_TARGETS];
    for (uint32_t index = 0; index < descriptor->colorTargetCount; index++) { blends[index] = bvk_blend(descriptor->blend[index]); }
    VkPipelineColorBlendStateCreateInfo blend = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
        .attachmentCount = descriptor->colorTargetCount,
        .pAttachments = blends,
    };
    const VkDynamicState dynamics[] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR, VK_DYNAMIC_STATE_STENCIL_REFERENCE};
    VkPipelineDynamicStateCreateInfo dynamic = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO,
        .dynamicStateCount = 3,
        .pDynamicStates = dynamics,
    };
    VkGraphicsPipelineCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,
        .stageCount = 2,
        .pStages = stages,
        .pVertexInputState = &input,
        .pInputAssemblyState = &assembly,
        .pViewportState = &viewport,
        .pRasterizationState = &raster,
        .pMultisampleState = &multisample,
        .pDepthStencilState = &depthStencil,
        .pColorBlendState = &blend,
        .pDynamicState = &dynamic,
        .layout = pipeline->layout,
        .renderPass = pass,
    };
    return bvk_check(device, device->vk.CreateGraphicsPipelines(device->device, device->pipelineCache, 1, &create, NULL, built), "vkCreateGraphicsPipelines", error);
}

/* The variant of a render pipeline for a pass that resolves `resolveMask`,
 * built on first use. */
static VkPipeline bvk_render_variant(BtrcGpuPipeline* pipeline, uint32_t resolveMask, BtrcGpuError* error) {
    for (uint32_t index = 0; index < pipeline->variantCount; index++) {
        if (pipeline->variants[index].resolveMask == resolveMask) { return pipeline->variants[index].pipeline; }
    }
    BvkVariant* grown = bvk_grow(pipeline->variants, &pipeline->variantCapacity, pipeline->variantCount + 1, sizeof *pipeline->variants);
    if (grown == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a render pipeline");
        return VK_NULL_HANDLE;
    }
    pipeline->variants = grown;
    VkPipeline built = VK_NULL_HANDLE;
    if (!bvk_render_pipeline_build(pipeline->device, pipeline, resolveMask, &built, error)) { return VK_NULL_HANDLE; }
    pipeline->variants[pipeline->variantCount++] = (BvkVariant){resolveMask, built};
    return built;
}

static BtrcGpuPipeline* bvk_render_pipeline_create(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error) {
    if (!device->independentBlend) {
        for (uint32_t index = 1; index < descriptor->colorTargetCount; index++) {
            if (descriptor->blend[index] != descriptor->blend[0]) {
                bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' blends every color target the same way", device->info.name);
                return NULL;
            }
        }
    }
    BtrcGpuPipeline* pipeline = bvk_pipeline_begin(device, descriptor->vertex, descriptor->pixel, error);
    if (pipeline == NULL) { return NULL; }
    pipeline->bindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS;
    pipeline->render = *descriptor;
    pipeline->render.label = NULL;
    bool ready = bvk_shader_module(device, descriptor->vertex, &pipeline->modules[0], &pipeline->entries[0], error)
        && bvk_shader_module(device, descriptor->pixel, &pipeline->modules[1], &pipeline->entries[1], error);
    /* Build the variant a pass most likely needs now, so a pipeline that
     * cannot be built fails here: a multisampled one resolves every target. */
    uint32_t resolveMask = descriptor->sampleCount > 1 ? (1u << descriptor->colorTargetCount) - 1u : 0u;
    pipeline->pipeline = ready ? bvk_render_variant(pipeline, resolveMask, error) : VK_NULL_HANDLE;
    if (pipeline->pipeline == VK_NULL_HANDLE) {
        bvk_pipeline_free(pipeline);
        return NULL;
    }
    return pipeline;
}

/* Releases an object no batch references any more, if it was destroyed. */
static void bvk_object_unuse(BvkObject* object) {
    object->uses--;
    if (object->uses != 0 || !object->destroyed) { return; }
    switch (object->kind) {
        case BVK_KIND_BUFFER: bvk_buffer_free((BtrcGpuBuffer*)object); break;
        case BVK_KIND_TEXTURE: bvk_texture_free((BtrcGpuTexture*)object); break;
        case BVK_KIND_SAMPLER: bvk_sampler_free((BtrcGpuSampler*)object); break;
        default: bvk_pipeline_free((BtrcGpuPipeline*)object); break;
    }
}

#include "VulkanBatch.h"
#include "VulkanSurface.h"

/* ------------------------------------------------------------------ */
/* The table                                                           */
/* ------------------------------------------------------------------ */

static BtrcGpuPipeline* bvk_fused_pipeline_create(BtrcGpuDevice* device, const BtrcGpuFusedDescriptor* desc, BtrcGpuError* error);

static const BtrcGpuDriver bvk_driver = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .backend = BTRC_GPU_BACKEND_VULKAN,
    .name = "vulkan",
    .available = bvk_available,
    .device_open = bvk_device_open,
    .device_close = bvk_device_close,
    .device_info = bvk_device_info,
    .device_wait_idle = bvk_device_wait_idle,
    .buffer_create = bvk_buffer_create,
    .buffer_wrap_host = bvk_buffer_wrap_host,
    .buffer_destroy = bvk_buffer_destroy,
    .buffer_contents = bvk_buffer_contents,
    .buffer_did_modify = bvk_buffer_did_modify,
    .texture_create = bvk_texture_create,
    .texture_destroy = bvk_texture_destroy,
    .sampler_create = bvk_sampler_create,
    .sampler_destroy = bvk_sampler_destroy,
    .compute_pipeline_create = bvk_compute_pipeline_create,
    .render_pipeline_create = bvk_render_pipeline_create,
    .pipeline_destroy = bvk_pipeline_destroy,
    .batch_begin = bvk_batch_begin,
    .batch_discard = bvk_batch_discard,
    .batch_submit = bvk_batch_submit,
    .batch_dispatch = bvk_batch_dispatch,
    .batch_dispatch_indirect = bvk_batch_dispatch_indirect,
    .batch_copy_buffer = bvk_batch_copy_buffer,
    .batch_copy_texture = bvk_batch_copy_texture,
    .batch_copy_buffer_to_texture = bvk_batch_copy_buffer_to_texture,
    .batch_copy_texture_to_buffer = bvk_batch_copy_texture_to_buffer,
    .batch_generate_mipmaps = bvk_batch_generate_mipmaps,
    .batch_render_begin = bvk_batch_render_begin,
    .batch_render_end = bvk_batch_render_end,
    .batch_set_viewport = bvk_batch_set_viewport,
    .batch_set_scissor = bvk_batch_set_scissor,
    .batch_set_stencil_reference = bvk_batch_set_stencil_reference,
    .batch_set_vertex_buffer = bvk_batch_set_vertex_buffer,
    .batch_set_index_buffer = bvk_batch_set_index_buffer,
    .batch_draw = bvk_batch_draw,
    .batch_draw_indexed = bvk_batch_draw_indexed,
    .batch_draw_indirect = bvk_batch_draw_indirect,
    .batch_present = bvk_batch_present,
    .fence_state = bvk_fence_state,
    .fence_wait = bvk_fence_wait,
    .fence_destroy = bvk_fence_destroy,
    .surface_create = bvk_surface_create,
    .surface_configure = bvk_surface_configure,
    .surface_acquire = bvk_surface_acquire,
    .surface_discard = bvk_surface_discard,
    .surface_destroy = bvk_surface_destroy,
    .blas_gemm = NULL,
    .fused_pipeline_create = bvk_fused_pipeline_create,
    .surface_capabilities = bvk_surface_capabilities,
#if defined(__linux__) && !defined(__ANDROID__)
    .texture_import_dmabuf = bvk_texture_import_dmabuf,
#else
    .texture_import_dmabuf = NULL,
#endif
};


static BtrcGpuPipeline* bvk_fused_pipeline_create(BtrcGpuDevice* device, const BtrcGpuFusedDescriptor* desc, BtrcGpuError* error) {
    if (desc == NULL || desc->stageCount == 0u || desc->stageCount > BTRC_GPU_MAX_FUSED_STAGES) {
        bvk_fail(error, BTRC_GPU_INVALID_ARGUMENT, "Vulkan: invalid fused stage descriptor");
        return NULL;
    }
    uint32_t* words = NULL;
    size_t wordCount = 0u;
    if (!btrc_gpu_spirv_fuse(desc, &words, &wordCount, error)) {
        return NULL;
    }
    bool isPixels = desc->dispatchShape == BTRC_GPU_DISPATCH_PIXELS;
    BtrcGpuBindingDescriptor bindings[BTRC_GPU_MAX_BINDING_SLOTS];
    uint32_t bindingCount = 0u;
    memset(bindings, 0, sizeof bindings);

    /* Slot 0: concatenated uniform block */
    bindings[bindingCount].name = "uniforms";
    bindings[bindingCount].slot = 0u;
    bindings[bindingCount].kind = BTRC_GPU_BINDING_UNIFORM_BLOCK;
    bindings[bindingCount].access = BTRC_GPU_ACCESS_READ;
    bindings[bindingCount].lengthOffset = BTRC_GPU_NO_LENGTH;
    bindings[bindingCount].elementSize = desc->totalUniformSize;
    bindingCount++;

    /* Slot 1: input texture or buffer */
    bindings[bindingCount].name = "_src";
    bindings[bindingCount].slot = 1u;
    bindings[bindingCount].kind = isPixels ? BTRC_GPU_BINDING_TEXTURE : BTRC_GPU_BINDING_BUFFER;
    bindings[bindingCount].access = BTRC_GPU_ACCESS_READ;
    bindings[bindingCount].dimension = isPixels ? BTRC_GPU_TEXTURE_2D : 0u;
    bindings[bindingCount].sampleType = isPixels ? BTRC_GPU_SAMPLE_FLOAT : 0u;
    bindings[bindingCount].lengthOffset = BTRC_GPU_NO_LENGTH;
    bindingCount++;

    /* Slot 2: output texture or buffer */
    bindings[bindingCount].name = "_dst";
    bindings[bindingCount].slot = 2u;
    bindings[bindingCount].kind = isPixels ? BTRC_GPU_BINDING_STORAGE_TEXTURE : BTRC_GPU_BINDING_BUFFER;
    bindings[bindingCount].access = isPixels ? BTRC_GPU_ACCESS_WRITE : BTRC_GPU_ACCESS_READ_WRITE;
    bindings[bindingCount].dimension = isPixels ? BTRC_GPU_TEXTURE_2D : 0u;
    bindings[bindingCount].lengthOffset = BTRC_GPU_NO_LENGTH;
    bindingCount++;

    for (uint32_t i = 0u; i < desc->stageCount; i++) {
        const BtrcGpuShaderDescriptor* st = desc->stages[i];
        uint32_t auxIdx = 0u;
        for (uint32_t b = 0u; b < st->bindingCount; b++) {
            if (st->bindings[b].kind == BTRC_GPU_BINDING_UNIFORM_BLOCK) { continue; }
            if (bindingCount >= BTRC_GPU_MAX_BINDING_SLOTS) {
                free(words);
                bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: fused stage chain exceeds binding slots");
                return NULL;
            }
            bindings[bindingCount] = st->bindings[b];
            bindings[bindingCount].slot = st->bindings[b].slot > 0u
                ? (desc->resourceBases[i] + (st->bindings[b].slot - 1u))
                : (desc->resourceBases[i] + auxIdx);
            auxIdx++;
            bindingCount++;
        }
    }
    BtrcGpuShaderPayload payload = {
        .format = BTRC_GPU_PAYLOAD_SPIRV,
        .data = (const uint8_t*)words,
        .size = (uint64_t)(wordCount * sizeof(uint32_t)),
        .entry = "btrc_fused_main",
    };
    BtrcGpuShaderDescriptor synth;
    memset(&synth, 0, sizeof synth);
    synth.abi = BTRC_GPU_DRIVER_ABI;
    synth.stage = BTRC_GPU_STAGE_COMPUTE;
    synth.name = "btrc_fused_main";
    synth.bindings = bindings;
    synth.bindingCount = bindingCount;
    synth.uniformSize = desc->totalUniformSize;
    synth.dispatchShape = desc->dispatchShape;
    synth.workgroupSize[0] = isPixels ? 8u : 64u;
    synth.workgroupSize[1] = isPixels ? 8u : 1u;
    synth.workgroupSize[2] = 1u;
    BvkOwnedShader* ownedShader = bvk_owned_shader_clone(&synth);
    if (ownedShader == NULL) {
        free(words);
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory allocating fused shader descriptor");
        return NULL;
    }
    ownedShader->descriptor.payloads = &payload;
    ownedShader->descriptor.payloadCount = 1u;
    BtrcGpuPipeline* pipe = bvk_compute_pipeline_create(device, &ownedShader->descriptor, error);
    ownedShader->descriptor.payloads = NULL;
    ownedShader->descriptor.payloadCount = 0u;
    free(words);
    if (pipe == NULL) {
        bvk_owned_shader_free(ownedShader);
        return NULL;
    }
    pipe->ownedShader = ownedShader;
    return pipe;
}

const BtrcGpuDriver* btrc_gpu_vulkan_driver(void) { return &bvk_driver; }
