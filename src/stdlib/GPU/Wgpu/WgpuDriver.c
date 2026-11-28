/* The wgpu backend of the btrc GPU driver: wgpu-native behind BtrcGpuDriver.
 *
 * One translation unit. It exports `btrc_gpu_wgpu_driver` (the table of
 * src/runtime/gpu/btrc_gpu_driver.h) and the legacy interop entry points of
 * WgpuInterop.h. It consumes WGSL payloads and builds every bind group
 * layout from the shader descriptor's binding records; nothing is reflected.
 *
 * What the WGSL subset cannot express is absent from the capability bits:
 * FLOAT16, BFLOAT16, INT64, STORAGE_8BIT, STORAGE_16BIT, FORMATLESS_STORAGE.
 * wgpu-native has no shared memory and no vendor GEMM, so HOST_NO_COPY,
 * UNIFIED_MEMORY and BLAS are absent too.
 *
 * Storage modes (the "discrete GPU" column of BtrcGpuStorageMode):
 *
 *   DEVICE    a wgpu buffer; no host address.
 *   SHARED    a wgpu buffer and a host mirror. `buffer_did_modify` records a
 *   UPLOAD    dirty range, which `batch_submit` writes to the device before
 *             the batch runs. A SHARED range a batch writes is copied back
 *             into the mirror before that batch's fence signals.
 *   READBACK  a host mirror only. Each copy into one targets a transient
 *             mappable buffer, whose bytes reach the mirror before the
 *             fence signals. It can be nothing but a copy destination.
 *
 * Waiting. wgpu-native delivers completions only while something processes
 * the instance's events, so a wait is a loop of `wgpuInstanceProcessEvents`
 * and a short sleep, bounded by a deadline on the monotonic clock. No wait
 * here counts iterations.
 *
 * Threads. A device is externally synchronized. The exceptions (fence state
 * and wait, `device_wait_idle`) process events and finalize completed
 * submissions under the device's `pump` mutex; completion callbacks touch
 * only atomics, so they may run on whichever thread processes events.
 *
 * Strict C11; compiles with -pedantic-errors -Wall -Wextra -Werror.
 */
#include "WgpuPlatform.h"

#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <webgpu.h>

#include "../../../runtime/gpu/btrc_gpu_backend_access.h"
#include "../../../runtime/gpu/btrc_gpu_driver.h"
#include "WgpuInterop.h"

#define WG_ZERO(value) memset(&(value), 0, sizeof(value))
#define WG_MESSAGE_SIZE 252
/* How long a blocking open, pipeline build or validation result may take. */
#define WG_BLOCKING_NANOSECONDS UINT64_C(30000000000)
/* `available()` probes for an adapter once; this bounds the probe. */
#define WG_PROBE_NANOSECONDS UINT64_C(5000000000)
/* wgpu's row alignment for copies between buffers and textures. */
#define WG_ROW_ALIGNMENT UINT64_C(256)
#define WG_UNIFORM_CHUNK UINT64_C(65536)

/* ------------------------------------------------------------------ */
/* Objects                                                             */
/* ------------------------------------------------------------------ */

/* Errors wgpu reports through the device's uncaptured-error callback. wgpu
 * can call it after the device record is gone (submitted work keeps wgpu's
 * own device alive), so the block is never freed: a closed device's sink is
 * parked on `wg_retired_sinks`, where it stays reachable. */
typedef struct WgErrorSink {
    struct WgErrorSink* retired;
    WgMutex mutex;
    uint32_t count;
    uint32_t type; /* WGPUErrorType of the latest error */
    char message[WG_MESSAGE_SIZE];
    atomic_bool lost;
} WgErrorSink;

/* One asynchronous answer a blocking call waits for: an adapter, a device
 * or the result of an error scope. Shared by the waiter and the callback. */
typedef struct WgCompletion {
    atomic_int references;
    atomic_int done;
    int status;
    int type;
    void* object;
    void (*drop)(void* object);
    char message[WG_MESSAGE_SIZE];
} WgCompletion;

typedef struct WgSubmission WgSubmission;
typedef struct WgMipPipeline WgMipPipeline;

struct BtrcGpuDevice {
    atomic_int references;
    atomic_bool closed;
    WgMutex pump; /* event processing, `pending`, finalization */
    WgErrorSink* errors;
    WGPUInstance instance;
    WGPUAdapter adapter;
    WGPUDevice device;
    WGPUQueue queue;
    /* The surface `device_open` chose the adapter for, kept so that
     * `surface_create` with the same source reuses it. */
    WGPUSurface compatibleSurface;
    BtrcGpuSurfaceSource compatibleSource;
    bool hasCompatibleSource;
    WGPULimits limits;
    BtrcGpuDeviceInfo info;
    WGPUSampler defaultSampler;
    BtrcGpuBuffer* dirty; /* buffers with a host range not yet written */
    WgSubmission* pending; /* submitted, not yet finalized; under `pump` */
    WgMipPipeline* mipPipelines;
    WGPUShaderModule mipModule;
    WGPUSampler mipSampler;
};

struct BtrcGpuBuffer {
    atomic_int references;
    BtrcGpuDevice* device;
    WGPUBuffer buffer; /* NULL for READBACK storage and after destroy */
    uint64_t size;
    uint64_t allocated; /* `size` rounded up to a multiple of four */
    uint32_t storage;
    uint32_t usage;
    unsigned char* mirror; /* `allocated` bytes; NULL for DEVICE storage */
    bool destroyed;
    bool inDirtyList;
    uint64_t dirtyBegin;
    uint64_t dirtyEnd;
    BtrcGpuBuffer* dirtyNext;
};

typedef struct WgAttachmentView {
    uint32_t layer;
    uint32_t mipLevel;
    WGPUTextureView view;
} WgAttachmentView;

struct BtrcGpuTexture {
    BtrcGpuDevice* device;
    WGPUTexture texture;
    BtrcGpuTextureDescriptor descriptor;
    WGPUTextureView full;    /* own dimension, every mip level: sampling and loads */
    WGPUTextureView storage; /* own dimension, mip level 0: storage bindings */
    WgAttachmentView* attachments;
    uint32_t attachmentCount;
    uint32_t attachmentCapacity;
};

struct BtrcGpuSampler {
    WGPUSampler sampler;
};

struct BtrcGpuPipeline {
    BtrcGpuDevice* device;
    WGPUComputePipeline compute;
    WGPURenderPipeline render;
    /* Bind group layouts by group index: compute 0; vertex 0, pixel 1. */
    WGPUBindGroupLayout layouts[2];
    uint32_t layoutCount;
    const BtrcGpuShaderDescriptor* shaders[2];
};

/* A mapped transient buffer uniform block images are packed into. */
typedef struct WgChunk {
    WGPUBuffer buffer;
    unsigned char* bytes;
    uint64_t size;
    uint64_t used;
} WgChunk;

/* A byte range of a SHARED buffer the batch's commands write. */
typedef struct WgWrite {
    BtrcGpuBuffer* buffer; /* referenced */
    uint64_t begin;
    uint64_t end;
} WgWrite;

/* Bytes that must reach a host mirror before the fence signals: `imageCount`
 * images of `imageRows` rows of `rowBytes` bytes, read from a mapped staging
 * buffer and written with the caller's row layout. A plain byte range is one
 * image of one row. */
typedef struct WgRead {
    BtrcGpuBuffer* target; /* referenced */
    WGPUBuffer staging;
    uint64_t stagingSize;
    uint64_t stagingStride;
    uint64_t targetOffset;
    uint64_t targetStride;
    uint64_t targetRowsPerImage;
    uint64_t rowBytes;
    uint64_t imageRows;
    uint64_t imageCount;
    atomic_int mapped; /* 0 pending, 1 mapped, 2 failed */
} WgRead;

struct WgSubmission {
    atomic_int references;
    atomic_int state;       /* BtrcGpuFenceState */
    atomic_int outstanding; /* callbacks not yet delivered */
    atomic_int failed;
    atomic_flag messageClaimed;
    BtrcGpuDevice* device; /* referenced */
    uint32_t status;       /* BtrcGpuStatus of a failure */
    char message[WG_MESSAGE_SIZE];
    WgRead* reads;
    uint32_t readCount;
    WgSubmission* next;
};

struct BtrcGpuFence {
    WgSubmission* submission; /* referenced */
};

struct BtrcGpuBatch {
    BtrcGpuDevice* device;
    WGPUCommandEncoder encoder;
    WGPUComputePassEncoder computePass;
    WGPURenderPassEncoder renderPass;
    WgChunk* chunks;
    uint32_t chunkCount;
    uint32_t chunkCapacity;
    WgWrite* writes;
    uint32_t writeCount;
    uint32_t writeCapacity;
    WgRead* reads;
    uint32_t readCount;
    uint32_t readCapacity;
    BtrcGpuSurface* present;
};

struct BtrcGpuSurface {
    BtrcGpuDevice* device;
    WGPUSurface surface;
    BtrcGpuSurfaceConfiguration configuration;
    WGPUTextureFormat format;
    bool configured;
    bool acquired;
    bool reconfigure; /* the last frame was suboptimal */
    BtrcGpuTexture frame;
};

struct WgMipPipeline {
    WGPUTextureFormat format;
    WGPURenderPipeline pipeline;
    WGPUBindGroupLayout layout;
    WgMipPipeline* next;
};

/* ------------------------------------------------------------------ */
/* Small helpers                                                       */
/* ------------------------------------------------------------------ */

static void wg_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* format, ...) {
    if (error == NULL) {
        return;
    }
    va_list arguments;
    va_start(arguments, format);
    error->status = status;
    vsnprintf(error->message, sizeof(error->message), format, arguments);
    va_end(arguments);
}

static WGPUStringView wg_view(const char* text) {
    WGPUStringView view;
    view.data = text;
    view.length = text == NULL ? WGPU_STRLEN : strlen(text);
    return view;
}

static void wg_copy_view(char* destination, size_t capacity, WGPUStringView view) {
    size_t length = 0;
    if (view.data != NULL) {
        length = view.length == WGPU_STRLEN ? strlen(view.data) : view.length;
    }
    if (length >= capacity) {
        length = capacity - 1;
    }
    if (length > 0) {
        memcpy(destination, view.data, length);
    }
    destination[length] = '\0';
}

static uint64_t wg_round_up(uint64_t value, uint64_t alignment) {
    uint64_t remainder = value % alignment;
    return remainder == 0 ? value : value + (alignment - remainder);
}

static uint64_t wg_deadline(uint64_t timeoutNanoseconds) {
    if (timeoutNanoseconds == UINT64_MAX) {
        return UINT64_MAX;
    }
    uint64_t now = wg_now();
    return timeoutNanoseconds > UINT64_MAX - now ? UINT64_MAX : now + timeoutNanoseconds;
}

/* The pause between two turns of a wait: 100 microseconds, growing to 1 ms. */
static void wg_pause(uint64_t* delay) {
    wg_sleep(*delay);
    if (*delay < UINT64_C(1000000)) {
        *delay *= 2;
        if (*delay > UINT64_C(1000000)) {
            *delay = UINT64_C(1000000);
        }
    }
}

static bool wg_grow(void** items, uint32_t* capacity, uint32_t needed, size_t itemSize) {
    if (needed <= *capacity) {
        return true;
    }
    uint32_t grown = *capacity == 0 ? 8u : *capacity * 2u;
    while (grown < needed) {
        grown *= 2u;
    }
    void* moved = realloc(*items, (size_t)grown * itemSize);
    if (moved == NULL) {
        return false;
    }
    *items = moved;
    *capacity = grown;
    return true;
}

/* ------------------------------------------------------------------ */
/* Formats                                                             */
/* ------------------------------------------------------------------ */

typedef struct WgFormatRow {
    uint32_t format;
    WGPUTextureFormat native;
    uint32_t texelSize;
    bool hasStencil;
    bool isDepth;
} WgFormatRow;

static const WgFormatRow wg_formats[] = {
    {BTRC_GPU_FORMAT_R8_UNORM, WGPUTextureFormat_R8Unorm, 1u, false, false},
    {BTRC_GPU_FORMAT_RG8_UNORM, WGPUTextureFormat_RG8Unorm, 2u, false, false},
    {BTRC_GPU_FORMAT_RGBA8_UNORM, WGPUTextureFormat_RGBA8Unorm, 4u, false, false},
    {BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB, WGPUTextureFormat_RGBA8UnormSrgb, 4u, false, false},
    {BTRC_GPU_FORMAT_BGRA8_UNORM, WGPUTextureFormat_BGRA8Unorm, 4u, false, false},
    {BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB, WGPUTextureFormat_BGRA8UnormSrgb, 4u, false, false},
    {BTRC_GPU_FORMAT_RGB10A2_UNORM, WGPUTextureFormat_RGB10A2Unorm, 4u, false, false},
    {BTRC_GPU_FORMAT_R16_UINT, WGPUTextureFormat_R16Uint, 2u, false, false},
    {BTRC_GPU_FORMAT_R16_FLOAT, WGPUTextureFormat_R16Float, 2u, false, false},
    {BTRC_GPU_FORMAT_RG16_FLOAT, WGPUTextureFormat_RG16Float, 4u, false, false},
    {BTRC_GPU_FORMAT_RGBA16_FLOAT, WGPUTextureFormat_RGBA16Float, 8u, false, false},
    {BTRC_GPU_FORMAT_R32_UINT, WGPUTextureFormat_R32Uint, 4u, false, false},
    {BTRC_GPU_FORMAT_R32_SINT, WGPUTextureFormat_R32Sint, 4u, false, false},
    {BTRC_GPU_FORMAT_R32_FLOAT, WGPUTextureFormat_R32Float, 4u, false, false},
    {BTRC_GPU_FORMAT_RG32_FLOAT, WGPUTextureFormat_RG32Float, 8u, false, false},
    {BTRC_GPU_FORMAT_RGBA32_FLOAT, WGPUTextureFormat_RGBA32Float, 16u, false, false},
    {BTRC_GPU_FORMAT_DEPTH32_FLOAT, WGPUTextureFormat_Depth32Float, 4u, false, true},
    {BTRC_GPU_FORMAT_DEPTH32_FLOAT_STENCIL8, WGPUTextureFormat_Depth32FloatStencil8, 0u, true, true},
};

static const WgFormatRow* wg_format_row(uint32_t format) {
    for (size_t index = 0; index < sizeof(wg_formats) / sizeof(wg_formats[0]); index++) {
        if (wg_formats[index].format == format) {
            return &wg_formats[index];
        }
    }
    return NULL;
}

WGPUTextureFormat btrc_gpu_wgpu_format_to_native(uint32_t format) {
    const WgFormatRow* row = wg_format_row(format);
    return row == NULL ? WGPUTextureFormat_Undefined : row->native;
}

uint32_t btrc_gpu_wgpu_format_from_native(WGPUTextureFormat format) {
    for (size_t index = 0; index < sizeof(wg_formats) / sizeof(wg_formats[0]); index++) {
        if (wg_formats[index].native == format) {
            return wg_formats[index].format;
        }
    }
    return BTRC_GPU_FORMAT_UNDEFINED;
}

/* ------------------------------------------------------------------ */
/* Errors wgpu raises                                                  */
/* ------------------------------------------------------------------ */

static void wg_uncaptured_error(WGPUDevice const* device, WGPUErrorType type, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)device;
    (void)userdata2;
    WgErrorSink* sink = (WgErrorSink*)userdata1;
    if (sink == NULL) {
        return;
    }
    wg_mutex_lock(&sink->mutex);
    sink->count++;
    sink->type = (uint32_t)type;
    wg_copy_view(sink->message, sizeof(sink->message), message);
    wg_mutex_unlock(&sink->mutex);
}

static void wg_device_lost(WGPUDevice const* device, WGPUDeviceLostReason reason, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)device;
    (void)message;
    (void)userdata2;
    WgErrorSink* sink = (WgErrorSink*)userdata1;
    if (sink != NULL && reason != WGPUDeviceLostReason_Destroyed && reason != WGPUDeviceLostReason_InstanceDropped) {
        atomic_store(&sink->lost, true);
    }
}

static uint32_t wg_error_mark(BtrcGpuDevice* device) {
    wg_mutex_lock(&device->errors->mutex);
    uint32_t mark = device->errors->count;
    wg_mutex_unlock(&device->errors->mutex);
    return mark;
}

/* True, with `error` filled, when wgpu raised an error since `mark`. A call
 * that fails validation still returns an object, so every fallible member
 * brackets its wgpu calls with a mark and this check. */
static bool wg_error_since(BtrcGpuDevice* device, uint32_t mark, BtrcGpuStatus validationStatus, const char* what, BtrcGpuError* error) {
    WgErrorSink* sink = device->errors;
    bool raised = false;
    wg_mutex_lock(&sink->mutex);
    if (sink->count != mark) {
        raised = true;
        BtrcGpuStatus status = validationStatus;
        if (sink->type == (uint32_t)WGPUErrorType_OutOfMemory) {
            status = BTRC_GPU_OUT_OF_MEMORY;
        } else if (atomic_load(&sink->lost)) {
            status = BTRC_GPU_DEVICE_LOST;
        }
        wg_fail(error, status, "%s: %s", what, sink->message);
    }
    wg_mutex_unlock(&sink->mutex);
    return raised;
}

/* ------------------------------------------------------------------ */
/* Completions of blocking requests                                    */
/* ------------------------------------------------------------------ */

static WgCompletion* wg_completion_create(void (*drop)(void* object)) {
    WgCompletion* completion = (WgCompletion*)calloc(1, sizeof(WgCompletion));
    if (completion == NULL) {
        return NULL;
    }
    atomic_init(&completion->references, 2); /* the waiter and the callback */
    atomic_init(&completion->done, 0);
    completion->drop = drop;
    return completion;
}

static void wg_completion_release(WgCompletion* completion) {
    if (atomic_fetch_sub(&completion->references, 1) == 1) {
        if (completion->object != NULL && completion->drop != NULL) {
            completion->drop(completion->object);
        }
        free(completion);
    }
}

static void wg_drop_adapter(void* object) { wgpuAdapterRelease((WGPUAdapter)object); }
static void wg_drop_device(void* object) { wgpuDeviceRelease((WGPUDevice)object); }

static void wg_adapter_ready(WGPURequestAdapterStatus status, WGPUAdapter adapter, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)userdata2;
    WgCompletion* completion = (WgCompletion*)userdata1;
    completion->status = (int)status;
    completion->object = adapter;
    wg_copy_view(completion->message, sizeof(completion->message), message);
    atomic_store(&completion->done, 1);
    wg_completion_release(completion);
}

static void wg_device_ready(WGPURequestDeviceStatus status, WGPUDevice device, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)userdata2;
    WgCompletion* completion = (WgCompletion*)userdata1;
    completion->status = (int)status;
    completion->object = device;
    wg_copy_view(completion->message, sizeof(completion->message), message);
    atomic_store(&completion->done, 1);
    wg_completion_release(completion);
}

static void wg_scope_popped(WGPUPopErrorScopeStatus status, WGPUErrorType type, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)userdata2;
    WgCompletion* completion = (WgCompletion*)userdata1;
    completion->status = (int)status;
    completion->type = (int)type;
    wg_copy_view(completion->message, sizeof(completion->message), message);
    atomic_store(&completion->done, 1);
    wg_completion_release(completion);
}

/* Processes the instance's events until the completion arrives or the
 * deadline passes. `pump` is the device's mutex once a device exists. */
static bool wg_await(WGPUInstance instance, WgMutex* pump, WgCompletion* completion, uint64_t deadline) {
    uint64_t delay = UINT64_C(100000);
    for (;;) {
        if (atomic_load(&completion->done) != 0) {
            return true;
        }
        if (pump != NULL) {
            wg_mutex_lock(pump);
        }
        wgpuInstanceProcessEvents(instance);
        if (pump != NULL) {
            wg_mutex_unlock(pump);
        }
        if (atomic_load(&completion->done) != 0) {
            return true;
        }
        if (wg_now() >= deadline) {
            return false;
        }
        wg_pause(&delay);
    }
}

/* Validation scopes around pipeline builds. `wg_scope_end` blocks, by the
 * deadline rule, for wgpu's answer and reports its message. */
static void wg_scope_begin(BtrcGpuDevice* device) { wgpuDevicePushErrorScope(device->device, WGPUErrorFilter_Validation); }

static bool wg_scope_end(BtrcGpuDevice* device, BtrcGpuStatus status, const char* what, BtrcGpuError* error) {
    WgCompletion* completion = wg_completion_create(NULL);
    if (completion == NULL) {
        WGPUPopErrorScopeCallbackInfo ignored;
        WG_ZERO(ignored);
        ignored.mode = WGPUCallbackMode_AllowProcessEvents;
        wgpuDevicePopErrorScope(device->device, ignored);
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "%s: out of memory", what);
        return false;
    }
    WGPUPopErrorScopeCallbackInfo callback;
    WG_ZERO(callback);
    callback.mode = WGPUCallbackMode_AllowProcessEvents;
    callback.callback = wg_scope_popped;
    callback.userdata1 = completion;
    wgpuDevicePopErrorScope(device->device, callback);
    bool arrived = wg_await(device->instance, &device->pump, completion, wg_deadline(WG_BLOCKING_NANOSECONDS));
    bool valid = false;
    if (!arrived) {
        wg_fail(error, BTRC_GPU_TIMEOUT, "%s: wgpu did not report a validation result within 30 s", what);
    } else if (completion->status != (int)WGPUPopErrorScopeStatus_Success) {
        wg_fail(error, BTRC_GPU_INTERNAL, "%s: wgpu's validation scope failed (%d)", what, completion->status);
    } else if (completion->type != (int)WGPUErrorType_NoError) {
        wg_fail(error, completion->type == (int)WGPUErrorType_OutOfMemory ? BTRC_GPU_OUT_OF_MEMORY : status, "%s: %s", what, completion->message);
    } else {
        valid = true;
    }
    wg_completion_release(completion);
    return valid;
}

/* ------------------------------------------------------------------ */
/* Reference counts                                                    */
/* ------------------------------------------------------------------ */

static void wg_device_retain(BtrcGpuDevice* device) { atomic_fetch_add(&device->references, 1); }

static _Atomic(WgErrorSink*) wg_retired_sinks;

static void wg_device_release(BtrcGpuDevice* device) {
    if (atomic_fetch_sub(&device->references, 1) == 1) {
        WgErrorSink* sink = device->errors;
        if (sink != NULL) {
            WgErrorSink* head = atomic_load(&wg_retired_sinks);
            do {
                sink->retired = head;
            } while (!atomic_compare_exchange_weak(&wg_retired_sinks, &head, sink));
        }
        wg_mutex_destroy(&device->pump);
        free(device);
    }
}

static void wg_buffer_retain(BtrcGpuBuffer* buffer) { atomic_fetch_add(&buffer->references, 1); }

static void wg_buffer_release(BtrcGpuBuffer* buffer) {
    if (atomic_fetch_sub(&buffer->references, 1) == 1) {
        if (buffer->buffer != NULL) {
            wgpuBufferRelease(buffer->buffer);
        }
        free(buffer->mirror);
        wg_device_release(buffer->device);
        free(buffer);
    }
}

static void wg_submission_release(WgSubmission* submission) {
    if (atomic_fetch_sub(&submission->references, 1) == 1) {
        /* Finalization or abandonment has already released what the reads
         * held. The array itself lives until here, because a map callback
         * that arrives after an abandonment still writes its entry. */
        free(submission->reads);
        wg_device_release(submission->device);
        free(submission);
    }
}

static void wg_submission_fail(WgSubmission* submission, BtrcGpuStatus status, const char* message) {
    if (!atomic_flag_test_and_set(&submission->messageClaimed)) {
        submission->status = (uint32_t)status;
        snprintf(submission->message, sizeof(submission->message), "%s", message);
    }
    atomic_store(&submission->failed, 1);
}

/* ------------------------------------------------------------------ */
/* Submissions: completion callbacks and finalization                  */
/* ------------------------------------------------------------------ */

static void wg_submission_callback_done(WgSubmission* submission) {
    atomic_fetch_sub(&submission->outstanding, 1);
    wg_submission_release(submission);
}

static void wg_work_finished(WgSubmission* submission, WGPUQueueWorkDoneStatus status) {
    if (status != WGPUQueueWorkDoneStatus_Success) {
        wg_submission_fail(submission, BTRC_GPU_DEVICE_LOST, "the queue did not complete the submitted work");
    }
    wg_submission_callback_done(submission);
}

/* webgpu.h gave this callback a message parameter after wgpu-native 27; the
 * macro below exists exactly in the headers that have it. */
#ifdef WGPU_QUEUE_WORK_DONE_CALLBACK_INFO_INIT
static void wg_work_done(WGPUQueueWorkDoneStatus status, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)message;
    (void)userdata2;
    wg_work_finished((WgSubmission*)userdata1, status);
}
#else
static void wg_work_done(WGPUQueueWorkDoneStatus status, void* userdata1, void* userdata2) {
    (void)userdata2;
    wg_work_finished((WgSubmission*)userdata1, status);
}
#endif

static void wg_read_mapped(WGPUMapAsyncStatus status, WGPUStringView message, void* userdata1, void* userdata2) {
    (void)message;
    WgSubmission* submission = (WgSubmission*)userdata1;
    WgRead* read = (WgRead*)userdata2;
    if (status == WGPUMapAsyncStatus_Success) {
        atomic_store(&read->mapped, 1);
    } else {
        atomic_store(&read->mapped, 2);
        wg_submission_fail(submission, BTRC_GPU_INTERNAL, "cannot map the bytes read back from the device");
    }
    wg_submission_callback_done(submission);
}

/* Copies one read's mapped bytes into its host mirror, row by row. */
static void wg_read_copy(WgRead* read) {
    BtrcGpuBuffer* target = read->target;
    const unsigned char* source = (const unsigned char*)wgpuBufferGetConstMappedRange(read->staging, 0, (size_t)read->stagingSize);
    if (source == NULL || target->mirror == NULL) {
        return;
    }
    for (uint64_t image = 0; image < read->imageCount; image++) {
        for (uint64_t row = 0; row < read->imageRows; row++) {
            uint64_t from = (image * read->imageRows + row) * read->stagingStride;
            uint64_t to = read->targetOffset + (image * read->targetRowsPerImage + row) * read->targetStride;
            if (from >= read->stagingSize || to >= target->allocated) {
                continue;
            }
            uint64_t count = read->rowBytes;
            if (count > read->stagingSize - from) {
                count = read->stagingSize - from;
            }
            if (count > target->allocated - to) {
                count = target->allocated - to;
            }
            memcpy(target->mirror + to, source + from, (size_t)count);
        }
    }
}

/* Releases a submission's reads; with `copy`, after moving their bytes. */
static void wg_submission_settle(WgSubmission* submission, bool copy) {
    for (uint32_t index = 0; index < submission->readCount; index++) {
        WgRead* read = &submission->reads[index];
        int mapped = atomic_load(&read->mapped);
        if (mapped == 1) {
            if (copy) {
                wg_read_copy(read);
            }
            wgpuBufferUnmap(read->staging);
        }
        wgpuBufferRelease(read->staging);
        wg_buffer_release(read->target);
    }
    submission->readCount = 0;
}

/* Finalizes submissions whose callbacks have all been delivered, oldest
 * first and never out of order: the queue runs batches in submit order, so
 * a later batch's bytes must not reach a host mirror before an earlier
 * batch's. The caller holds `pump`. */
static void wg_reap(BtrcGpuDevice* device) {
    while (device->pending != NULL) {
        WgSubmission* submission = device->pending;
        if (atomic_load(&submission->outstanding) != 0) {
            return;
        }
        bool failed = atomic_load(&submission->failed) != 0;
        wg_submission_settle(submission, !failed);
        atomic_store(&submission->state, failed ? (int)BTRC_GPU_FENCE_FAILED : (int)BTRC_GPU_FENCE_SIGNALED);
        device->pending = submission->next;
        wg_submission_release(submission);
    }
}

/* One turn of event processing and finalization. Any thread. */
static void wg_service(BtrcGpuDevice* device) {
    wg_mutex_lock(&device->pump);
    if (!atomic_load(&device->closed)) {
        wgpuInstanceProcessEvents(device->instance);
        wg_reap(device);
    }
    wg_mutex_unlock(&device->pump);
}

/* ------------------------------------------------------------------ */
/* Devices                                                             */
/* ------------------------------------------------------------------ */

static WGPUSurface wg_surface_from_source(WGPUInstance instance, const BtrcGpuSurfaceSource* source) {
    WGPUSurfaceDescriptor descriptor;
    WG_ZERO(descriptor);
    WGPUSurfaceSourceMetalLayer metal;
    WGPUSurfaceSourceWaylandSurface wayland;
    WGPUSurfaceSourceAndroidNativeWindow android;
    WGPUSurfaceSourceWindowsHWND windows;
    switch (source->kind) {
    case BTRC_GPU_SURFACE_METAL_LAYER:
        WG_ZERO(metal);
        metal.chain.sType = WGPUSType_SurfaceSourceMetalLayer;
        metal.layer = source->first;
        descriptor.nextInChain = &metal.chain;
        break;
    case BTRC_GPU_SURFACE_WAYLAND:
        WG_ZERO(wayland);
        wayland.chain.sType = WGPUSType_SurfaceSourceWaylandSurface;
        wayland.display = source->first;
        wayland.surface = source->second;
        descriptor.nextInChain = &wayland.chain;
        break;
    case BTRC_GPU_SURFACE_ANDROID_WINDOW:
        WG_ZERO(android);
        android.chain.sType = WGPUSType_SurfaceSourceAndroidNativeWindow;
        android.window = source->first;
        descriptor.nextInChain = &android.chain;
        break;
    case BTRC_GPU_SURFACE_WIN32:
        WG_ZERO(windows);
        windows.chain.sType = WGPUSType_SurfaceSourceWindowsHWND;
        windows.hinstance = source->first;
        windows.hwnd = source->second;
        descriptor.nextInChain = &windows.chain;
        break;
    default:
        return NULL;
    }
    return wgpuInstanceCreateSurface(instance, &descriptor);
}

static WGPUAdapter wg_request_adapter(WGPUInstance instance, WGPUSurface surface, bool lowPower, uint64_t timeout, BtrcGpuError* error) {
    WgCompletion* completion = wg_completion_create(wg_drop_adapter);
    if (completion == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot request a GPU adapter: out of memory");
        return NULL;
    }
    WGPURequestAdapterOptions options;
    WG_ZERO(options);
    options.featureLevel = WGPUFeatureLevel_Core;
    options.powerPreference = lowPower ? WGPUPowerPreference_LowPower : WGPUPowerPreference_HighPerformance;
    options.compatibleSurface = surface;
    WGPURequestAdapterCallbackInfo callback;
    WG_ZERO(callback);
    callback.mode = WGPUCallbackMode_AllowProcessEvents;
    callback.callback = wg_adapter_ready;
    callback.userdata1 = completion;
    wgpuInstanceRequestAdapter(instance, &options, callback);
    WGPUAdapter adapter = NULL;
    if (!wg_await(instance, NULL, completion, wg_deadline(timeout))) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "wgpu did not answer the adapter request in time");
    } else if (completion->status != (int)WGPURequestAdapterStatus_Success || completion->object == NULL) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "no GPU adapter (%d): %s", completion->status, completion->message);
    } else {
        adapter = (WGPUAdapter)completion->object;
        completion->object = NULL;
    }
    wg_completion_release(completion);
    return adapter;
}

static void wg_device_destroy_objects(BtrcGpuDevice* device) {
    while (device->mipPipelines != NULL) {
        WgMipPipeline* entry = device->mipPipelines;
        device->mipPipelines = entry->next;
        wgpuRenderPipelineRelease(entry->pipeline);
        wgpuBindGroupLayoutRelease(entry->layout);
        free(entry);
    }
    if (device->mipModule != NULL) { wgpuShaderModuleRelease(device->mipModule); device->mipModule = NULL; }
    if (device->mipSampler != NULL) { wgpuSamplerRelease(device->mipSampler); device->mipSampler = NULL; }
    if (device->defaultSampler != NULL) { wgpuSamplerRelease(device->defaultSampler); device->defaultSampler = NULL; }
    if (device->compatibleSurface != NULL) { wgpuSurfaceRelease(device->compatibleSurface); device->compatibleSurface = NULL; }
    if (device->queue != NULL) { wgpuQueueRelease(device->queue); device->queue = NULL; }
    if (device->device != NULL) { wgpuDeviceRelease(device->device); device->device = NULL; }
    if (device->adapter != NULL) { wgpuAdapterRelease(device->adapter); device->adapter = NULL; }
    if (device->instance != NULL) { wgpuInstanceRelease(device->instance); device->instance = NULL; }
}

/* Opens a device on `instance`, taking over the caller's references to it
 * and to `surface`. Requests the adapter's own limits, never the defaults. */
static BtrcGpuDevice* wg_open(WGPUInstance instance, WGPUSurface surface, bool lowPower, uint32_t requiredFeatures, BtrcGpuError* error) {
    BtrcGpuDevice* device = (BtrcGpuDevice*)calloc(1, sizeof(BtrcGpuDevice));
    WgErrorSink* sink = (WgErrorSink*)calloc(1, sizeof(WgErrorSink));
    if (device == NULL || sink == NULL) {
        free(device);
        free(sink);
        if (surface != NULL) { wgpuSurfaceRelease(surface); }
        wgpuInstanceRelease(instance);
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot open a GPU device: out of memory");
        return NULL;
    }
    atomic_init(&device->references, 1);
    atomic_init(&device->closed, false);
    wg_mutex_init(&device->pump);
    wg_mutex_init(&sink->mutex);
    atomic_init(&sink->lost, false);
    device->errors = sink; /* parked, never freed: see WgErrorSink */
    device->instance = instance;
    device->compatibleSurface = surface;

    const uint32_t features = (uint32_t)BTRC_GPU_FEATURE_RENDER | (uint32_t)BTRC_GPU_FEATURE_INDIRECT;
    if ((requiredFeatures & ~features) != 0u) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend lacks required GPU features (mask 0x%x)", (unsigned)(requiredFeatures & ~features));
        goto fail;
    }
    device->adapter = wg_request_adapter(instance, surface, lowPower, WG_BLOCKING_NANOSECONDS, error);
    if (device->adapter == NULL) {
        goto fail;
    }
    WGPULimits adapterLimits;
    WG_ZERO(adapterLimits);
    if (wgpuAdapterGetLimits(device->adapter, &adapterLimits) != WGPUStatus_Success) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "cannot read the GPU adapter's limits");
        goto fail;
    }
    adapterLimits.nextInChain = NULL;
    static const WGPUFeatureName wanted[] = {
        WGPUFeatureName_Depth32FloatStencil8,
        WGPUFeatureName_Float32Filterable,
        WGPUFeatureName_IndirectFirstInstance,
        WGPUFeatureName_BGRA8UnormStorage,
    };
    WGPUFeatureName enabled[sizeof(wanted) / sizeof(wanted[0])];
    size_t enabledCount = 0;
    for (size_t index = 0; index < sizeof(wanted) / sizeof(wanted[0]); index++) {
        if (wgpuAdapterHasFeature(device->adapter, wanted[index])) {
            enabled[enabledCount++] = wanted[index];
        }
    }
    WgCompletion* completion = wg_completion_create(wg_drop_device);
    if (completion == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot open a GPU device: out of memory");
        goto fail;
    }
    WGPUDeviceDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.requiredFeatureCount = enabledCount;
    descriptor.requiredFeatures = enabledCount == 0 ? NULL : enabled;
    descriptor.requiredLimits = &adapterLimits;
    descriptor.deviceLostCallbackInfo.mode = WGPUCallbackMode_AllowSpontaneous;
    descriptor.deviceLostCallbackInfo.callback = wg_device_lost;
    descriptor.deviceLostCallbackInfo.userdata1 = sink;
    descriptor.uncapturedErrorCallbackInfo.callback = wg_uncaptured_error;
    descriptor.uncapturedErrorCallbackInfo.userdata1 = sink;
    WGPURequestDeviceCallbackInfo callback;
    WG_ZERO(callback);
    callback.mode = WGPUCallbackMode_AllowProcessEvents;
    callback.callback = wg_device_ready;
    callback.userdata1 = completion;
    wgpuAdapterRequestDevice(device->adapter, &descriptor, callback);
    if (!wg_await(instance, NULL, completion, wg_deadline(WG_BLOCKING_NANOSECONDS))) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "wgpu did not answer the device request within 30 s");
    } else if (completion->status != (int)WGPURequestDeviceStatus_Success || completion->object == NULL) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "cannot create the GPU device (%d): %s", completion->status, completion->message);
    } else {
        device->device = (WGPUDevice)completion->object;
        completion->object = NULL;
    }
    wg_completion_release(completion);
    if (device->device == NULL) {
        goto fail;
    }
    device->queue = wgpuDeviceGetQueue(device->device);
    WG_ZERO(device->limits);
    if (device->queue == NULL || wgpuDeviceGetLimits(device->device, &device->limits) != WGPUStatus_Success) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "cannot read the GPU device's queue and limits");
        goto fail;
    }

    BtrcGpuDeviceInfo* info = &device->info;
    WG_ZERO(*info);
    info->backend = BTRC_GPU_BACKEND_WEBGPU;
    info->features = features;
    WGPUAdapterInfo adapterInfo;
    WG_ZERO(adapterInfo);
    if (wgpuAdapterGetInfo(device->adapter, &adapterInfo) == WGPUStatus_Success) {
        WGPUStringView name = adapterInfo.device;
        if (name.data == NULL || name.length == 0) {
            name = adapterInfo.description;
        }
        wg_copy_view(info->name, sizeof(info->name), name);
        wgpuAdapterInfoFreeMembers(adapterInfo);
    }
    if (info->name[0] == '\0') {
        snprintf(info->name, sizeof(info->name), "wgpu");
    }
    info->maxBufferSize = device->limits.maxBufferSize;
    info->maxBufferBindingSize = device->limits.maxStorageBufferBindingSize;
    /* A uniform block is bound as a read-only storage buffer. */
    info->maxUniformBlockSize = device->limits.maxStorageBufferBindingSize;
    info->totalMemory = 0;
    info->maxTextureDimension2D = device->limits.maxTextureDimension2D;
    info->maxTextureDimension3D = device->limits.maxTextureDimension3D;
    info->maxTextureArrayLayers = device->limits.maxTextureArrayLayers;
    info->maxSampleCount = 4u;
    info->maxWorkgroupTotal = device->limits.maxComputeInvocationsPerWorkgroup;
    info->maxWorkgroupsPerDimension = device->limits.maxComputeWorkgroupsPerDimension;

    WGPUSamplerDescriptor sampler;
    WG_ZERO(sampler);
    sampler.addressModeU = WGPUAddressMode_ClampToEdge;
    sampler.addressModeV = WGPUAddressMode_ClampToEdge;
    sampler.addressModeW = WGPUAddressMode_ClampToEdge;
    sampler.magFilter = WGPUFilterMode_Linear;
    sampler.minFilter = WGPUFilterMode_Linear;
    sampler.mipmapFilter = WGPUMipmapFilterMode_Nearest;
    sampler.lodMaxClamp = 32.0f;
    sampler.maxAnisotropy = 1;
    device->defaultSampler = wgpuDeviceCreateSampler(device->device, &sampler);
    if (device->defaultSampler == NULL) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "cannot create the GPU device's default sampler");
        goto fail;
    }
    return device;

fail:
    wg_device_destroy_objects(device);
    wg_device_release(device);
    return NULL;
}

static atomic_int wg_availability; /* 0 unknown, 1 available, 2 unavailable */

static bool wg_available(void) {
    int known = atomic_load(&wg_availability);
    if (known != 0) {
        return known == 1;
    }
    bool found = false;
    WGPUInstance instance = wgpuCreateInstance(NULL);
    if (instance != NULL) {
        WGPUAdapter adapter = wg_request_adapter(instance, NULL, false, WG_PROBE_NANOSECONDS, NULL);
        if (adapter != NULL) {
            found = true;
            wgpuAdapterRelease(adapter);
        }
        wgpuInstanceRelease(instance);
    }
    atomic_store(&wg_availability, found ? 1 : 2);
    return found;
}

static BtrcGpuDevice* wg_device_open(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    if (descriptor->deviceIndex > 0) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "the wgpu backend chooses its adapter by power preference; adapter %d cannot be named", (int)descriptor->deviceIndex);
        return NULL;
    }
    WGPUInstance instance = wgpuCreateInstance(NULL);
    if (instance == NULL) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "cannot create a wgpu instance");
        return NULL;
    }
    WGPUSurface surface = NULL;
    if (descriptor->compatibleSurface != NULL) {
        surface = wg_surface_from_source(instance, descriptor->compatibleSurface);
        if (surface == NULL) {
            wgpuInstanceRelease(instance);
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend cannot present to this kind of surface (%u)", (unsigned)descriptor->compatibleSurface->kind);
            return NULL;
        }
    }
    BtrcGpuDevice* device = wg_open(instance, surface, descriptor->preferLowPower, descriptor->requiredFeatures, error);
    if (device != NULL && descriptor->compatibleSurface != NULL) {
        device->compatibleSource = *descriptor->compatibleSurface;
        device->hasCompatibleSource = true;
    }
    return device;
}

static void wg_device_close(BtrcGpuDevice* device) {
    wg_mutex_lock(&device->pump);
    wgpuInstanceProcessEvents(device->instance);
    wg_reap(device);
    /* Work that has not completed is abandoned: its fences report failure. */
    while (device->pending != NULL) {
        WgSubmission* submission = device->pending;
        device->pending = submission->next;
        wg_submission_fail(submission, BTRC_GPU_DEVICE_LOST, "the GPU device was closed before the work completed");
        wg_submission_settle(submission, false);
        atomic_store(&submission->state, (int)BTRC_GPU_FENCE_FAILED);
        wg_submission_release(submission);
    }
    atomic_store(&device->closed, true);
    wg_mutex_unlock(&device->pump);
    while (device->dirty != NULL) {
        BtrcGpuBuffer* buffer = device->dirty;
        device->dirty = buffer->dirtyNext;
        buffer->inDirtyList = false;
        buffer->dirtyNext = NULL;
        wg_buffer_release(buffer);
    }
    wg_device_destroy_objects(device);
    wg_device_release(device);
}

static void wg_device_info(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info) { *info = device->info; }

static bool wg_device_wait_idle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    uint64_t deadline = wg_deadline(timeoutNanoseconds);
    uint64_t delay = UINT64_C(100000);
    for (;;) {
        wg_mutex_lock(&device->pump);
        bool idle = true;
        if (!atomic_load(&device->closed)) {
            wgpuInstanceProcessEvents(device->instance);
            wg_reap(device);
            idle = device->pending == NULL;
        }
        wg_mutex_unlock(&device->pump);
        if (idle) {
            return true;
        }
        if (timeoutNanoseconds == 0 || wg_now() >= deadline) {
            wg_fail(error, BTRC_GPU_TIMEOUT, "submitted GPU work is still running");
            return false;
        }
        wg_pause(&delay);
    }
}

/* ------------------------------------------------------------------ */
/* Buffers                                                             */
/* ------------------------------------------------------------------ */

static BtrcGpuBuffer* wg_buffer_create(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuBuffer* buffer = (BtrcGpuBuffer*)calloc(1, sizeof(BtrcGpuBuffer));
    if (buffer == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU buffer: out of memory");
        return NULL;
    }
    atomic_init(&buffer->references, 1);
    buffer->device = device;
    wg_device_retain(device);
    buffer->size = descriptor->size;
    buffer->allocated = wg_round_up(descriptor->size, 4);
    buffer->storage = descriptor->storage;
    buffer->usage = descriptor->usage;
    if (descriptor->storage != BTRC_GPU_STORAGE_DEVICE) {
        if (buffer->allocated > (uint64_t)SIZE_MAX) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot allocate %llu bytes of host memory for a GPU buffer", (unsigned long long)buffer->allocated);
            wg_buffer_release(buffer);
            return NULL;
        }
        buffer->mirror = (unsigned char*)calloc(1, (size_t)buffer->allocated);
        if (buffer->mirror == NULL) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot allocate %llu bytes of host memory for a GPU buffer", (unsigned long long)buffer->allocated);
            wg_buffer_release(buffer);
            return NULL;
        }
    }
    if (descriptor->storage == BTRC_GPU_STORAGE_READBACK) {
        return buffer; /* a copy destination only: see the file comment */
    }
    WGPUBufferDescriptor native;
    WG_ZERO(native);
    native.label = wg_view(descriptor->label);
    native.size = buffer->allocated;
    native.usage = WGPUBufferUsage_CopySrc | WGPUBufferUsage_CopyDst;
    if ((descriptor->usage & BTRC_GPU_BUFFER_STORAGE) != 0u) { native.usage |= WGPUBufferUsage_Storage; }
    if ((descriptor->usage & BTRC_GPU_BUFFER_VERTEX) != 0u) { native.usage |= WGPUBufferUsage_Vertex; }
    if ((descriptor->usage & BTRC_GPU_BUFFER_INDEX) != 0u) { native.usage |= WGPUBufferUsage_Index; }
    if ((descriptor->usage & BTRC_GPU_BUFFER_INDIRECT) != 0u) { native.usage |= WGPUBufferUsage_Indirect; }
    uint32_t mark = wg_error_mark(device);
    buffer->buffer = wgpuDeviceCreateBuffer(device->device, &native);
    if (wg_error_since(device, mark, BTRC_GPU_INTERNAL, "cannot create a GPU buffer", error) || buffer->buffer == NULL) {
        if (buffer->buffer == NULL) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU buffer of %llu bytes", (unsigned long long)buffer->allocated);
        }
        wg_buffer_release(buffer);
        return NULL;
    }
    return buffer;
}

static BtrcGpuBuffer* wg_buffer_wrap_host(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error) {
    (void)device;
    (void)descriptor;
    (void)bytes;
    (void)release;
    (void)context;
    wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend cannot share host memory with the device");
    return NULL;
}

static void wg_buffer_destroy(BtrcGpuBuffer* buffer) {
    buffer->destroyed = true;
    if (buffer->buffer != NULL) {
        wgpuBufferRelease(buffer->buffer); /* wgpu keeps it for submitted work */
        buffer->buffer = NULL;
    }
    wg_buffer_release(buffer);
}

static void* wg_buffer_contents(BtrcGpuBuffer* buffer) { return buffer->mirror; }

static void wg_buffer_did_modify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size) {
    if (buffer->buffer == NULL || buffer->mirror == NULL || size == 0 || offset >= buffer->allocated) {
        return;
    }
    uint64_t end = size > buffer->allocated - offset ? buffer->allocated : offset + size;
    if (!buffer->inDirtyList) {
        BtrcGpuDevice* device = buffer->device;
        buffer->inDirtyList = true;
        buffer->dirtyBegin = offset;
        buffer->dirtyEnd = end;
        buffer->dirtyNext = device->dirty;
        device->dirty = buffer;
        wg_buffer_retain(buffer);
        return;
    }
    if (offset < buffer->dirtyBegin) { buffer->dirtyBegin = offset; }
    if (end > buffer->dirtyEnd) { buffer->dirtyEnd = end; }
}

/* Writes every dirty host range to the device. Queue writes land before the
 * commands of the next submit, which is the batch being submitted. */
static void wg_flush_dirty(BtrcGpuDevice* device) {
    while (device->dirty != NULL) {
        BtrcGpuBuffer* buffer = device->dirty;
        device->dirty = buffer->dirtyNext;
        buffer->inDirtyList = false;
        buffer->dirtyNext = NULL;
        if (!buffer->destroyed && buffer->buffer != NULL) {
            uint64_t begin = buffer->dirtyBegin - (buffer->dirtyBegin % 4);
            uint64_t end = wg_round_up(buffer->dirtyEnd, 4);
            if (end > buffer->allocated) { end = buffer->allocated; }
            if (end > begin) {
                wgpuQueueWriteBuffer(device->queue, buffer->buffer, begin, buffer->mirror + begin, (size_t)(end - begin));
            }
        }
        wg_buffer_release(buffer);
    }
}

/* ------------------------------------------------------------------ */
/* Textures and samplers                                               */
/* ------------------------------------------------------------------ */

static WGPUTextureViewDimension wg_view_dimension(uint32_t dimension) {
    switch (dimension) {
    case BTRC_GPU_TEXTURE_2D_ARRAY: return WGPUTextureViewDimension_2DArray;
    case BTRC_GPU_TEXTURE_3D: return WGPUTextureViewDimension_3D;
    default: return WGPUTextureViewDimension_2D;
    }
}

static WGPUTextureView wg_texture_whole_view(BtrcGpuTexture* texture, bool firstLevelOnly) {
    WGPUTextureView* cached = firstLevelOnly ? &texture->storage : &texture->full;
    if (*cached != NULL) {
        return *cached;
    }
    WGPUTextureViewDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.format = btrc_gpu_wgpu_format_to_native(texture->descriptor.format);
    descriptor.dimension = wg_view_dimension(texture->descriptor.dimension);
    descriptor.baseMipLevel = 0;
    descriptor.mipLevelCount = firstLevelOnly ? 1u : texture->descriptor.mipLevels;
    descriptor.baseArrayLayer = 0;
    descriptor.arrayLayerCount = texture->descriptor.dimension == BTRC_GPU_TEXTURE_2D_ARRAY ? texture->descriptor.depthOrLayers : 1u;
    descriptor.aspect = WGPUTextureAspect_All;
    *cached = wgpuTextureCreateView(texture->texture, &descriptor);
    return *cached;
}

/* A view of one layer (or, for a 3D texture, of the whole volume) at one mip
 * level: what a render pass attaches. Cached on the texture. */
static WGPUTextureView wg_texture_attachment_view(BtrcGpuTexture* texture, uint32_t layer, uint32_t mipLevel) {
    bool volume = texture->descriptor.dimension == BTRC_GPU_TEXTURE_3D;
    if (volume) {
        layer = 0;
    }
    for (uint32_t index = 0; index < texture->attachmentCount; index++) {
        if (texture->attachments[index].layer == layer && texture->attachments[index].mipLevel == mipLevel) {
            return texture->attachments[index].view;
        }
    }
    void* items = texture->attachments;
    if (!wg_grow(&items, &texture->attachmentCapacity, texture->attachmentCount + 1u, sizeof(WgAttachmentView))) {
        return NULL;
    }
    texture->attachments = (WgAttachmentView*)items;
    WGPUTextureViewDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.format = btrc_gpu_wgpu_format_to_native(texture->descriptor.format);
    descriptor.dimension = volume ? WGPUTextureViewDimension_3D : WGPUTextureViewDimension_2D;
    descriptor.baseMipLevel = mipLevel;
    descriptor.mipLevelCount = 1u;
    descriptor.baseArrayLayer = layer;
    descriptor.arrayLayerCount = 1u;
    descriptor.aspect = WGPUTextureAspect_All;
    WGPUTextureView view = wgpuTextureCreateView(texture->texture, &descriptor);
    if (view == NULL) {
        return NULL;
    }
    WgAttachmentView* entry = &texture->attachments[texture->attachmentCount++];
    entry->layer = layer;
    entry->mipLevel = mipLevel;
    entry->view = view;
    return view;
}

static void wg_texture_release_views(BtrcGpuTexture* texture) {
    if (texture->full != NULL) { wgpuTextureViewRelease(texture->full); texture->full = NULL; }
    if (texture->storage != NULL) { wgpuTextureViewRelease(texture->storage); texture->storage = NULL; }
    for (uint32_t index = 0; index < texture->attachmentCount; index++) {
        wgpuTextureViewRelease(texture->attachments[index].view);
    }
    free(texture->attachments);
    texture->attachments = NULL;
    texture->attachmentCount = 0;
    texture->attachmentCapacity = 0;
}

static BtrcGpuTexture* wg_texture_create(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error) {
    WGPUTextureFormat format = btrc_gpu_wgpu_format_to_native(descriptor->format);
    if (format == WGPUTextureFormat_Undefined) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend has no texture format %u", (unsigned)descriptor->format);
        return NULL;
    }
    if (format == WGPUTextureFormat_Depth32FloatStencil8 && !wgpuDeviceHasFeature(device->device, WGPUFeatureName_Depth32FloatStencil8)) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "this GPU device has no combined depth and stencil format");
        return NULL;
    }
    BtrcGpuTexture* texture = (BtrcGpuTexture*)calloc(1, sizeof(BtrcGpuTexture));
    if (texture == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU texture: out of memory");
        return NULL;
    }
    texture->device = device;
    texture->descriptor = *descriptor;
    texture->descriptor.label = NULL;
    WGPUTextureDescriptor native;
    WG_ZERO(native);
    native.label = wg_view(descriptor->label);
    /* Uploads and readbacks are copies, so every texture can be both ends. */
    native.usage = WGPUTextureUsage_CopyDst | WGPUTextureUsage_CopySrc;
    if ((descriptor->usage & BTRC_GPU_TEXTURE_SAMPLED) != 0u) { native.usage |= WGPUTextureUsage_TextureBinding; }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_STORAGE) != 0u) { native.usage |= WGPUTextureUsage_StorageBinding; }
    if ((descriptor->usage & BTRC_GPU_TEXTURE_RENDER_TARGET) != 0u) { native.usage |= WGPUTextureUsage_RenderAttachment; }
    native.dimension = descriptor->dimension == BTRC_GPU_TEXTURE_3D ? WGPUTextureDimension_3D : WGPUTextureDimension_2D;
    native.size.width = descriptor->width;
    native.size.height = descriptor->height;
    native.size.depthOrArrayLayers = descriptor->depthOrLayers;
    native.format = format;
    native.mipLevelCount = descriptor->mipLevels;
    native.sampleCount = descriptor->sampleCount;
    uint32_t mark = wg_error_mark(device);
    texture->texture = wgpuDeviceCreateTexture(device->device, &native);
    if (wg_error_since(device, mark, BTRC_GPU_INTERNAL, "cannot create a GPU texture", error) || texture->texture == NULL) {
        if (texture->texture == NULL) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU texture");
        } else {
            wgpuTextureRelease(texture->texture);
        }
        free(texture);
        return NULL;
    }
    return texture;
}

static void wg_texture_destroy(BtrcGpuTexture* texture) {
    wg_texture_release_views(texture);
    if (texture->texture != NULL) {
        wgpuTextureRelease(texture->texture);
    }
    free(texture);
}

static WGPUAddressMode wg_address_mode(uint32_t mode) {
    switch (mode) {
    case BTRC_GPU_ADDRESS_REPEAT: return WGPUAddressMode_Repeat;
    case BTRC_GPU_ADDRESS_MIRROR_REPEAT: return WGPUAddressMode_MirrorRepeat;
    default: return WGPUAddressMode_ClampToEdge;
    }
}

static BtrcGpuSampler* wg_sampler_create(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuSampler* sampler = (BtrcGpuSampler*)calloc(1, sizeof(BtrcGpuSampler));
    if (sampler == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU sampler: out of memory");
        return NULL;
    }
    WGPUSamplerDescriptor native;
    WG_ZERO(native);
    native.addressModeU = wg_address_mode(descriptor->addressU);
    native.addressModeV = wg_address_mode(descriptor->addressV);
    native.addressModeW = wg_address_mode(descriptor->addressW);
    native.minFilter = descriptor->minFilter == BTRC_GPU_FILTER_LINEAR ? WGPUFilterMode_Linear : WGPUFilterMode_Nearest;
    native.magFilter = descriptor->magFilter == BTRC_GPU_FILTER_LINEAR ? WGPUFilterMode_Linear : WGPUFilterMode_Nearest;
    native.mipmapFilter = descriptor->mipFilter == BTRC_GPU_FILTER_LINEAR ? WGPUMipmapFilterMode_Linear : WGPUMipmapFilterMode_Nearest;
    native.lodMinClamp = 0.0f;
    native.lodMaxClamp = 32.0f;
    /* WebGPU allows anisotropy only when all three filters are linear. */
    bool linear = descriptor->minFilter == BTRC_GPU_FILTER_LINEAR && descriptor->magFilter == BTRC_GPU_FILTER_LINEAR && descriptor->mipFilter == BTRC_GPU_FILTER_LINEAR;
    uint32_t anisotropy = descriptor->maxAnisotropy == 0u ? 1u : descriptor->maxAnisotropy;
    if (anisotropy > 16u) { anisotropy = 16u; }
    native.maxAnisotropy = (uint16_t)(linear ? anisotropy : 1u);
    uint32_t mark = wg_error_mark(device);
    sampler->sampler = wgpuDeviceCreateSampler(device->device, &native);
    if (wg_error_since(device, mark, BTRC_GPU_INTERNAL, "cannot create a GPU sampler", error) || sampler->sampler == NULL) {
        if (sampler->sampler == NULL) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU sampler");
        } else {
            wgpuSamplerRelease(sampler->sampler);
        }
        free(sampler);
        return NULL;
    }
    return sampler;
}

static void wg_sampler_destroy(BtrcGpuSampler* sampler) {
    wgpuSamplerRelease(sampler->sampler);
    free(sampler);
}

/* ------------------------------------------------------------------ */
/* Pipelines                                                           */
/* ------------------------------------------------------------------ */

static WGPUTextureSampleType wg_sample_type(uint32_t sampleType, bool filtered) {
    switch (sampleType) {
    case BTRC_GPU_SAMPLE_INT: return WGPUTextureSampleType_Sint;
    case BTRC_GPU_SAMPLE_UINT: return WGPUTextureSampleType_Uint;
    case BTRC_GPU_SAMPLE_DEPTH: return WGPUTextureSampleType_Depth;
    default: return filtered ? WGPUTextureSampleType_Float : WGPUTextureSampleType_UnfilterableFloat;
    }
}

/* The bind group layout of one stage, from its binding records alone. */
static WGPUBindGroupLayout wg_layout_create(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, WGPUShaderStage visibility, BtrcGpuError* error) {
    WGPUBindGroupLayoutEntry entries[2u * BTRC_GPU_MAX_BINDING_SLOTS];
    size_t count = 0;
    for (uint32_t index = 0; index < shader->bindingCount; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[index];
        if (count + 2 > sizeof(entries) / sizeof(entries[0])) {
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' declares more binding slots than the wgpu backend holds", shader->name);
            return NULL;
        }
        WGPUBindGroupLayoutEntry* entry = &entries[count++];
        WG_ZERO(*entry);
        entry->binding = binding->slot;
        entry->visibility = visibility;
        switch (binding->kind) {
        case BTRC_GPU_BINDING_UNIFORM_BLOCK:
            entry->buffer.type = WGPUBufferBindingType_ReadOnlyStorage;
            break;
        case BTRC_GPU_BINDING_BUFFER:
            entry->buffer.type = (binding->access & BTRC_GPU_ACCESS_WRITE) != 0u ? WGPUBufferBindingType_Storage : WGPUBufferBindingType_ReadOnlyStorage;
            break;
        case BTRC_GPU_BINDING_TEXTURE:
            entry->texture.sampleType = wg_sample_type(binding->sampleType, false);
            entry->texture.viewDimension = wg_view_dimension(binding->dimension);
            break;
        case BTRC_GPU_BINDING_STORAGE_TEXTURE:
            entry->storageTexture.access = WGPUStorageTextureAccess_WriteOnly;
            entry->storageTexture.format = btrc_gpu_wgpu_format_to_native(binding->format);
            entry->storageTexture.viewDimension = wg_view_dimension(binding->dimension);
            if (entry->storageTexture.format == WGPUTextureFormat_Undefined) {
                wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' parameter '%s': the wgpu backend needs a storage texture format", shader->name, binding->name);
                return NULL;
            }
            break;
        case BTRC_GPU_BINDING_SAMPLED_TEXTURE: {
            entry->texture.sampleType = wg_sample_type(binding->sampleType, true);
            entry->texture.viewDimension = wg_view_dimension(binding->dimension);
            WGPUBindGroupLayoutEntry* sampler = &entries[count++];
            WG_ZERO(*sampler);
            sampler->binding = binding->slot + 1u;
            sampler->visibility = visibility;
            sampler->sampler.type = WGPUSamplerBindingType_Filtering;
            break;
        }
        case BTRC_GPU_BINDING_SAMPLER:
            entry->sampler.type = WGPUSamplerBindingType_Filtering;
            break;
        default:
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' parameter '%s' has a binding kind the wgpu backend does not know", shader->name, binding->name);
            return NULL;
        }
    }
    WGPUBindGroupLayoutDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.entryCount = count;
    descriptor.entries = count == 0 ? NULL : entries;
    return wgpuDeviceCreateBindGroupLayout(device->device, &descriptor);
}

static const BtrcGpuShaderPayload* wg_payload(const BtrcGpuShaderDescriptor* shader) {
    for (uint32_t index = 0; index < shader->payloadCount; index++) {
        if (shader->payloads[index].format == BTRC_GPU_PAYLOAD_WGSL) {
            return &shader->payloads[index];
        }
    }
    return NULL;
}

static WGPUShaderModule wg_module_create(BtrcGpuDevice* device, const BtrcGpuShaderPayload* payload) {
    WGPUShaderSourceWGSL source;
    WG_ZERO(source);
    source.chain.sType = WGPUSType_ShaderSourceWGSL;
    source.code.data = (const char*)payload->data;
    /* A text payload's size counts its final NUL. */
    source.code.length = payload->size == 0 ? 0 : (size_t)(payload->size - 1);
    WGPUShaderModuleDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.nextInChain = &source.chain;
    return wgpuDeviceCreateShaderModule(device->device, &descriptor);
}

static void wg_pipeline_destroy(BtrcGpuPipeline* pipeline) {
    if (pipeline->compute != NULL) { wgpuComputePipelineRelease(pipeline->compute); }
    if (pipeline->render != NULL) { wgpuRenderPipelineRelease(pipeline->render); }
    for (uint32_t index = 0; index < pipeline->layoutCount; index++) {
        if (pipeline->layouts[index] != NULL) { wgpuBindGroupLayoutRelease(pipeline->layouts[index]); }
    }
    free(pipeline);
}

/* WebGPU identifies an override declared with @id by its decimal ID. */
static bool wg_specializations(const BtrcGpuShaderDescriptor* shader, WGPUConstantEntry** result, BtrcGpuError* error) {
    size_t count = shader->specializationCount;
    if (count == 0u) { return true; }
    size_t stride = sizeof(WGPUConstantEntry) + 11u;
    WGPUConstantEntry* entries = count > SIZE_MAX / stride ? NULL : calloc(count, stride);
    if (entries == NULL) { wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "out of memory specializing shader '%s'", shader->name); return false; }
    char* keys = (char*)(entries + count);
    for (uint32_t i = 0; i < count; i++) {
        uint32_t bits = shader->specializationValues == NULL ? 0u : (uint32_t)shader->specializationValues[i];
        char* key = keys + (size_t)i * 11u;
        snprintf(key, 11u, "%u", i);
        entries[i].key = wg_view(key);
        switch (shader->specializationTypes[i]) {
        case BTRC_GPU_SPECIALIZE_BOOL: case BTRC_GPU_SPECIALIZE_U32: case BTRC_GPU_SPECIALIZE_F32:
            /* The WGSL reads f32 through bitcast, preserving NaN payloads. */
            entries[i].value = bits; break;
        case BTRC_GPU_SPECIALIZE_I32: { int32_t value; memcpy(&value, &bits, sizeof value); entries[i].value = value; break; }
        default:
            free(entries);
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' has a specialization type that WGSL cannot represent", shader->name);
            return false;
        }
    }
    *result = entries;
    return true;
}

static BtrcGpuPipeline* wg_compute_pipeline_create(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error) {
    const BtrcGpuShaderPayload* payload = wg_payload(shader);
    if (payload == NULL) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' carries no WGSL payload for the wgpu backend", shader->name);
        return NULL;
    }
    BtrcGpuPipeline* pipeline = (BtrcGpuPipeline*)calloc(1, sizeof(BtrcGpuPipeline));
    if (pipeline == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU pipeline: out of memory");
        return NULL;
    }
    pipeline->device = device;
    pipeline->shaders[0] = shader;
    pipeline->layoutCount = 1;
    WGPUConstantEntry* constants = NULL;
    if (!wg_specializations(shader, &constants, error)) { free(pipeline); return NULL; }
    char what[160];
    snprintf(what, sizeof(what), "wgpu rejected shader '%s'", shader->name);
    BtrcGpuError layoutError;
    WG_ZERO(layoutError);
    wg_scope_begin(device);
    WGPUShaderModule module = wg_module_create(device, payload);
    WGPUPipelineLayout layout = NULL;
    pipeline->layouts[0] = wg_layout_create(device, shader, WGPUShaderStage_Compute, &layoutError);
    if (module != NULL && pipeline->layouts[0] != NULL) {
        WGPUPipelineLayoutDescriptor layoutDescriptor;
        WG_ZERO(layoutDescriptor);
        layoutDescriptor.bindGroupLayoutCount = 1;
        layoutDescriptor.bindGroupLayouts = pipeline->layouts;
        layout = wgpuDeviceCreatePipelineLayout(device->device, &layoutDescriptor);
    }
    if (layout != NULL) {
        WGPUComputePipelineDescriptor descriptor;
        WG_ZERO(descriptor);
        descriptor.label = wg_view(shader->name);
        descriptor.layout = layout;
        descriptor.compute.module = module;
        descriptor.compute.entryPoint = wg_view(payload->entry);
        descriptor.compute.constantCount = shader->specializationCount;
        descriptor.compute.constants = constants;
        pipeline->compute = wgpuDeviceCreateComputePipeline(device->device, &descriptor);
    }
    free(constants);
    bool valid = wg_scope_end(device, BTRC_GPU_SHADER_REJECTED, what, error);
    if (layout != NULL) { wgpuPipelineLayoutRelease(layout); }
    if (module != NULL) { wgpuShaderModuleRelease(module); }
    if (valid && layoutError.message[0] != '\0') {
        if (error != NULL) { *error = layoutError; }
        valid = false;
    }
    if (valid && pipeline->compute == NULL) {
        wg_fail(error, BTRC_GPU_SHADER_REJECTED, "%s", what);
        valid = false;
    }
    if (!valid) {
        wg_pipeline_destroy(pipeline);
        return NULL;
    }
    return pipeline;
}

static WGPUCompareFunction wg_compare(uint32_t compare) {
    switch (compare) {
    case BTRC_GPU_COMPARE_NEVER: return WGPUCompareFunction_Never;
    case BTRC_GPU_COMPARE_LESS: return WGPUCompareFunction_Less;
    case BTRC_GPU_COMPARE_EQUAL: return WGPUCompareFunction_Equal;
    case BTRC_GPU_COMPARE_LESS_EQUAL: return WGPUCompareFunction_LessEqual;
    case BTRC_GPU_COMPARE_GREATER: return WGPUCompareFunction_Greater;
    case BTRC_GPU_COMPARE_NOT_EQUAL: return WGPUCompareFunction_NotEqual;
    case BTRC_GPU_COMPARE_GREATER_EQUAL: return WGPUCompareFunction_GreaterEqual;
    default: return WGPUCompareFunction_Always;
    }
}

static WGPUStencilOperation wg_stencil_operation(uint32_t operation) {
    switch (operation) {
    case BTRC_GPU_STENCIL_ZERO: return WGPUStencilOperation_Zero;
    case BTRC_GPU_STENCIL_REPLACE: return WGPUStencilOperation_Replace;
    case BTRC_GPU_STENCIL_INCREMENT_CLAMP: return WGPUStencilOperation_IncrementClamp;
    case BTRC_GPU_STENCIL_DECREMENT_CLAMP: return WGPUStencilOperation_DecrementClamp;
    case BTRC_GPU_STENCIL_INVERT: return WGPUStencilOperation_Invert;
    case BTRC_GPU_STENCIL_INCREMENT_WRAP: return WGPUStencilOperation_IncrementWrap;
    case BTRC_GPU_STENCIL_DECREMENT_WRAP: return WGPUStencilOperation_DecrementWrap;
    default: return WGPUStencilOperation_Keep;
    }
}

static WGPUStencilFaceState wg_stencil_face(const BtrcGpuStencilFace* face, bool enabled) {
    WGPUStencilFaceState state;
    WG_ZERO(state);
    state.compare = enabled ? wg_compare(face->compare) : WGPUCompareFunction_Always;
    state.failOp = enabled ? wg_stencil_operation(face->fail) : WGPUStencilOperation_Keep;
    state.depthFailOp = enabled ? wg_stencil_operation(face->depthFail) : WGPUStencilOperation_Keep;
    state.passOp = enabled ? wg_stencil_operation(face->pass) : WGPUStencilOperation_Keep;
    return state;
}

static WGPUVertexFormat wg_vertex_format(uint32_t format) {
    switch (format) {
    case BTRC_GPU_VERTEX_FLOAT: return WGPUVertexFormat_Float32;
    case BTRC_GPU_VERTEX_FLOAT2: return WGPUVertexFormat_Float32x2;
    case BTRC_GPU_VERTEX_FLOAT3: return WGPUVertexFormat_Float32x3;
    case BTRC_GPU_VERTEX_FLOAT4: return WGPUVertexFormat_Float32x4;
    case BTRC_GPU_VERTEX_INT: return WGPUVertexFormat_Sint32;
    case BTRC_GPU_VERTEX_INT2: return WGPUVertexFormat_Sint32x2;
    case BTRC_GPU_VERTEX_INT3: return WGPUVertexFormat_Sint32x3;
    case BTRC_GPU_VERTEX_INT4: return WGPUVertexFormat_Sint32x4;
    case BTRC_GPU_VERTEX_UINT: return WGPUVertexFormat_Uint32;
    case BTRC_GPU_VERTEX_UINT2: return WGPUVertexFormat_Uint32x2;
    case BTRC_GPU_VERTEX_UINT3: return WGPUVertexFormat_Uint32x3;
    default: return WGPUVertexFormat_Uint32x4;
    }
}

static WGPUPrimitiveTopology wg_topology(uint32_t topology) {
    switch (topology) {
    case BTRC_GPU_TOPOLOGY_TRIANGLE_STRIP: return WGPUPrimitiveTopology_TriangleStrip;
    case BTRC_GPU_TOPOLOGY_LINE_LIST: return WGPUPrimitiveTopology_LineList;
    case BTRC_GPU_TOPOLOGY_POINT_LIST: return WGPUPrimitiveTopology_PointList;
    default: return WGPUPrimitiveTopology_TriangleList;
    }
}

/* False for BTRC_GPU_BLEND_NONE: the target then has no blend state. */
static bool wg_blend(uint32_t blend, WGPUBlendState* state) {
    WG_ZERO(*state);
    state->color.operation = WGPUBlendOperation_Add;
    state->alpha.operation = WGPUBlendOperation_Add;
    switch (blend) {
    case BTRC_GPU_BLEND_ALPHA:
        state->color.srcFactor = WGPUBlendFactor_SrcAlpha;
        state->color.dstFactor = WGPUBlendFactor_OneMinusSrcAlpha;
        state->alpha.srcFactor = WGPUBlendFactor_One;
        state->alpha.dstFactor = WGPUBlendFactor_OneMinusSrcAlpha;
        return true;
    case BTRC_GPU_BLEND_PREMULTIPLIED:
        state->color.srcFactor = WGPUBlendFactor_One;
        state->color.dstFactor = WGPUBlendFactor_OneMinusSrcAlpha;
        state->alpha.srcFactor = WGPUBlendFactor_One;
        state->alpha.dstFactor = WGPUBlendFactor_OneMinusSrcAlpha;
        return true;
    case BTRC_GPU_BLEND_ADDITIVE:
        state->color.srcFactor = WGPUBlendFactor_One;
        state->color.dstFactor = WGPUBlendFactor_One;
        state->alpha.srcFactor = WGPUBlendFactor_One;
        state->alpha.dstFactor = WGPUBlendFactor_One;
        return true;
    default:
        return false;
    }
}

static BtrcGpuPipeline* wg_render_pipeline_create(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error) {
    const BtrcGpuShaderDescriptor* vertex = descriptor->vertex;
    const BtrcGpuShaderDescriptor* pixel = descriptor->pixel;
    const BtrcGpuShaderPayload* vertexPayload = wg_payload(vertex);
    const BtrcGpuShaderPayload* pixelPayload = wg_payload(pixel);
    if (vertexPayload == NULL || pixelPayload == NULL) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' carries no WGSL payload for the wgpu backend", vertexPayload == NULL ? vertex->name : pixel->name);
        return NULL;
    }
    if (vertex->vertexBufferCount > BTRC_GPU_MAX_VERTEX_BUFFERS || vertex->attributeCount > BTRC_GPU_MAX_VERTEX_ATTRIBUTES || descriptor->colorTargetCount > BTRC_GPU_MAX_COLOR_TARGETS) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' exceeds the driver's vertex or color target limits", vertex->name);
        return NULL;
    }
    WGPUTextureFormat depthFormat = WGPUTextureFormat_Undefined;
    const WgFormatRow* depthRow = NULL;
    if (descriptor->depthStencilFormat != BTRC_GPU_FORMAT_UNDEFINED) {
        depthRow = wg_format_row(descriptor->depthStencilFormat);
        if (depthRow == NULL || !depthRow->isDepth) {
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "format %u is not a depth format on the wgpu backend", (unsigned)descriptor->depthStencilFormat);
            return NULL;
        }
        depthFormat = depthRow->native;
    }
    BtrcGpuPipeline* pipeline = (BtrcGpuPipeline*)calloc(1, sizeof(BtrcGpuPipeline));
    if (pipeline == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU pipeline: out of memory");
        return NULL;
    }
    pipeline->device = device;
    pipeline->shaders[0] = vertex;
    pipeline->shaders[1] = pixel;
    pipeline->layoutCount = 2;
    WGPUConstantEntry* vertexConstants = NULL;
    WGPUConstantEntry* pixelConstants = NULL;
    if (!wg_specializations(vertex, &vertexConstants, error) || !wg_specializations(pixel, &pixelConstants, error)) {
        free(vertexConstants); free(pipeline); return NULL;
    }
    char what[200];
    snprintf(what, sizeof(what), "wgpu rejected shaders '%s' and '%s'", vertex->name, pixel->name);
    BtrcGpuError layoutError;
    WG_ZERO(layoutError);

    /* Vertex buffers and their attributes, grouped by buffer index. */
    WGPUVertexAttribute attributes[BTRC_GPU_MAX_VERTEX_ATTRIBUTES];
    WGPUVertexBufferLayout buffers[BTRC_GPU_MAX_VERTEX_BUFFERS];
    size_t attributeCount = 0;
    for (uint32_t buffer = 0; buffer < vertex->vertexBufferCount; buffer++) {
        size_t first = attributeCount;
        for (uint32_t index = 0; index < vertex->attributeCount; index++) {
            const BtrcGpuVertexAttribute* attribute = &vertex->attributes[index];
            if (attribute->buffer != buffer) {
                continue;
            }
            WG_ZERO(attributes[attributeCount]);
            attributes[attributeCount].format = wg_vertex_format(attribute->format);
            attributes[attributeCount].offset = attribute->offset;
            attributes[attributeCount].shaderLocation = attribute->location;
            attributeCount++;
        }
        WG_ZERO(buffers[buffer]);
        buffers[buffer].stepMode = vertex->vertexBuffers[buffer].step == BTRC_GPU_STEP_INSTANCE ? WGPUVertexStepMode_Instance : WGPUVertexStepMode_Vertex;
        buffers[buffer].arrayStride = vertex->vertexBuffers[buffer].stride;
        buffers[buffer].attributeCount = attributeCount - first;
        buffers[buffer].attributes = attributeCount == first ? NULL : &attributes[first];
    }

    WGPUBlendState blends[BTRC_GPU_MAX_COLOR_TARGETS];
    WGPUColorTargetState targets[BTRC_GPU_MAX_COLOR_TARGETS];
    for (uint32_t index = 0; index < descriptor->colorTargetCount; index++) {
        WG_ZERO(targets[index]);
        targets[index].format = btrc_gpu_wgpu_format_to_native(descriptor->colorFormats[index]);
        targets[index].blend = wg_blend(descriptor->blend[index], &blends[index]) ? &blends[index] : NULL;
        targets[index].writeMask = WGPUColorWriteMask_All;
    }

    wg_scope_begin(device);
    WGPUShaderModule vertexModule = wg_module_create(device, vertexPayload);
    WGPUShaderModule pixelModule = wg_module_create(device, pixelPayload);
    pipeline->layouts[0] = wg_layout_create(device, vertex, WGPUShaderStage_Vertex, &layoutError);
    pipeline->layouts[1] = wg_layout_create(device, pixel, WGPUShaderStage_Fragment, &layoutError);
    WGPUPipelineLayout layout = NULL;
    if (pipeline->layouts[0] != NULL && pipeline->layouts[1] != NULL) {
        WGPUPipelineLayoutDescriptor layoutDescriptor;
        WG_ZERO(layoutDescriptor);
        layoutDescriptor.bindGroupLayoutCount = 2;
        layoutDescriptor.bindGroupLayouts = pipeline->layouts;
        layout = wgpuDeviceCreatePipelineLayout(device->device, &layoutDescriptor);
    }
    if (layout != NULL && vertexModule != NULL && pixelModule != NULL) {
        WGPUFragmentState fragment;
        WG_ZERO(fragment);
        fragment.module = pixelModule;
        fragment.entryPoint = wg_view(pixelPayload->entry);
        fragment.constants = pixelConstants;
        fragment.constantCount = pixel->specializationCount;
        fragment.targetCount = descriptor->colorTargetCount;
        fragment.targets = descriptor->colorTargetCount == 0 ? NULL : targets;
        WGPUDepthStencilState depthStencil;
        WG_ZERO(depthStencil);
        if (depthRow != NULL) {
            bool stencil = descriptor->stencilEnabled && depthRow->hasStencil;
            depthStencil.format = depthFormat;
            depthStencil.depthWriteEnabled = descriptor->depthWrite ? WGPUOptionalBool_True : WGPUOptionalBool_False;
            depthStencil.depthCompare = wg_compare(descriptor->depthCompare);
            depthStencil.stencilFront = wg_stencil_face(&descriptor->stencilFront, stencil);
            depthStencil.stencilBack = wg_stencil_face(&descriptor->stencilBack, stencil);
            depthStencil.stencilReadMask = stencil ? descriptor->stencilReadMask : 0xFFFFFFFFu;
            depthStencil.stencilWriteMask = stencil ? descriptor->stencilWriteMask : 0xFFFFFFFFu;
        }
        WGPURenderPipelineDescriptor native;
        WG_ZERO(native);
        native.label = wg_view(descriptor->label);
        native.layout = layout;
        native.vertex.module = vertexModule;
        native.vertex.entryPoint = wg_view(vertexPayload->entry);
        native.vertex.constants = vertexConstants;
        native.vertex.constantCount = vertex->specializationCount;
        native.vertex.bufferCount = vertex->vertexBufferCount;
        native.vertex.buffers = vertex->vertexBufferCount == 0 ? NULL : buffers;
        native.primitive.topology = wg_topology(descriptor->topology);
        native.primitive.stripIndexFormat = WGPUIndexFormat_Undefined;
        native.primitive.frontFace = descriptor->frontFace == BTRC_GPU_FRONT_CLOCKWISE ? WGPUFrontFace_CW : WGPUFrontFace_CCW;
        native.primitive.cullMode = descriptor->cullMode == BTRC_GPU_CULL_FRONT ? WGPUCullMode_Front : (descriptor->cullMode == BTRC_GPU_CULL_BACK ? WGPUCullMode_Back : WGPUCullMode_None);
        native.depthStencil = depthRow == NULL ? NULL : &depthStencil;
        native.multisample.count = descriptor->sampleCount == 0u ? 1u : descriptor->sampleCount;
        native.multisample.mask = 0xFFFFFFFFu;
        native.fragment = &fragment;
        pipeline->render = wgpuDeviceCreateRenderPipeline(device->device, &native);
    }
    free(vertexConstants);
    free(pixelConstants);
    bool valid = wg_scope_end(device, BTRC_GPU_SHADER_REJECTED, what, error);
    if (layout != NULL) { wgpuPipelineLayoutRelease(layout); }
    if (vertexModule != NULL) { wgpuShaderModuleRelease(vertexModule); }
    if (pixelModule != NULL) { wgpuShaderModuleRelease(pixelModule); }
    if (valid && layoutError.message[0] != '\0') {
        if (error != NULL) { *error = layoutError; }
        valid = false;
    }
    if (valid && pipeline->render == NULL) {
        wg_fail(error, BTRC_GPU_SHADER_REJECTED, "%s", what);
        valid = false;
    }
    if (!valid) {
        wg_pipeline_destroy(pipeline);
        return NULL;
    }
    return pipeline;
}

/* ------------------------------------------------------------------ */
/* Batches                                                             */
/* ------------------------------------------------------------------ */

static void wg_surface_release_frame(BtrcGpuSurface* surface);

static void wg_batch_end_compute(BtrcGpuBatch* batch) {
    if (batch->computePass != NULL) {
        wgpuComputePassEncoderEnd(batch->computePass);
        wgpuComputePassEncoderRelease(batch->computePass);
        batch->computePass = NULL;
    }
}

static void wg_batch_end_render(BtrcGpuBatch* batch) {
    if (batch->renderPass != NULL) {
        wgpuRenderPassEncoderEnd(batch->renderPass);
        wgpuRenderPassEncoderRelease(batch->renderPass);
        batch->renderPass = NULL;
    }
}

static BtrcGpuBatch* wg_batch_begin(BtrcGpuDevice* device, BtrcGpuError* error) {
    wg_service(device); /* finalize completed work nobody is waiting on */
    BtrcGpuBatch* batch = (BtrcGpuBatch*)calloc(1, sizeof(BtrcGpuBatch));
    if (batch == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot begin a GPU batch: out of memory");
        return NULL;
    }
    batch->device = device;
    uint32_t mark = wg_error_mark(device);
    batch->encoder = wgpuDeviceCreateCommandEncoder(device->device, NULL);
    if (wg_error_since(device, mark, BTRC_GPU_INTERNAL, "cannot begin a GPU batch", error) || batch->encoder == NULL) {
        if (batch->encoder == NULL) {
            wg_fail(error, BTRC_GPU_INTERNAL, "cannot create a GPU command encoder");
        } else {
            wgpuCommandEncoderRelease(batch->encoder);
        }
        free(batch);
        return NULL;
    }
    return batch;
}

/* Frees the batch's own records: uniform chunks, write notes and any read
 * the batch still owns (a submit has moved its reads to the submission). */
static void wg_batch_free(BtrcGpuBatch* batch) {
    for (uint32_t index = 0; index < batch->chunkCount; index++) {
        if (batch->chunks[index].bytes != NULL) {
            wgpuBufferUnmap(batch->chunks[index].buffer);
        }
        wgpuBufferRelease(batch->chunks[index].buffer);
    }
    for (uint32_t index = 0; index < batch->writeCount; index++) {
        wg_buffer_release(batch->writes[index].buffer);
    }
    for (uint32_t index = 0; index < batch->readCount; index++) {
        wgpuBufferRelease(batch->reads[index].staging);
        wg_buffer_release(batch->reads[index].target);
    }
    free(batch->chunks);
    free(batch->writes);
    free(batch->reads);
    free(batch);
}

static void wg_batch_discard(BtrcGpuBatch* batch) {
    wg_batch_end_compute(batch);
    wg_batch_end_render(batch);
    if (batch->present != NULL) {
        /* The frame was promised to this batch and will not be presented. */
        wg_surface_release_frame(batch->present);
    }
    if (batch->encoder != NULL) {
        wgpuCommandEncoderRelease(batch->encoder);
    }
    wg_batch_free(batch);
}

/* Places one uniform block image in the batch's mapped arena. Each image
 * has bytes of its own, so two calls never share storage. */
static bool wg_batch_uniforms(BtrcGpuBatch* batch, const void* image, uint64_t size, WGPUBuffer* buffer, uint64_t* offset, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    uint64_t alignment = device->limits.minStorageBufferOffsetAlignment < 16u ? 16u : device->limits.minStorageBufferOffsetAlignment;
    uint64_t needed = wg_round_up(size, 16);
    WgChunk* chunk = batch->chunkCount == 0 ? NULL : &batch->chunks[batch->chunkCount - 1u];
    uint64_t start = chunk == NULL ? 0 : wg_round_up(chunk->used, alignment);
    if (chunk == NULL || start + needed > chunk->size) {
        void* items = batch->chunks;
        if (!wg_grow(&items, &batch->chunkCapacity, batch->chunkCount + 1u, sizeof(WgChunk))) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot record GPU uniforms: out of memory");
            return false;
        }
        batch->chunks = (WgChunk*)items;
        WGPUBufferDescriptor descriptor;
        WG_ZERO(descriptor);
        descriptor.size = needed > WG_UNIFORM_CHUNK ? needed : WG_UNIFORM_CHUNK;
        descriptor.usage = WGPUBufferUsage_Storage | WGPUBufferUsage_CopyDst;
        descriptor.mappedAtCreation = 1;
        WGPUBuffer created = wgpuDeviceCreateBuffer(device->device, &descriptor);
        unsigned char* bytes = created == NULL ? NULL : (unsigned char*)wgpuBufferGetMappedRange(created, 0, (size_t)descriptor.size);
        if (bytes == NULL) {
            if (created != NULL) { wgpuBufferRelease(created); }
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot allocate GPU memory for uniforms");
            return false;
        }
        chunk = &batch->chunks[batch->chunkCount++];
        chunk->buffer = created;
        chunk->bytes = bytes;
        chunk->size = descriptor.size;
        chunk->used = 0;
        start = 0;
    }
    memcpy(chunk->bytes + start, image, (size_t)size);
    if (needed > size) {
        memset(chunk->bytes + start + size, 0, (size_t)(needed - size));
    }
    chunk->used = start + needed;
    *buffer = chunk->buffer;
    *offset = start;
    return true;
}

/* Remembers that the batch writes [begin, end) of a SHARED buffer, so that
 * the range is copied back into its host mirror. */
static bool wg_batch_note_write(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint64_t begin, uint64_t end, BtrcGpuError* error) {
    if (buffer->storage != BTRC_GPU_STORAGE_SHARED || buffer->mirror == NULL || end <= begin) {
        return true;
    }
    for (uint32_t index = 0; index < batch->writeCount; index++) {
        WgWrite* known = &batch->writes[index];
        if (known->buffer == buffer && known->begin <= begin && known->end >= end) {
            return true;
        }
    }
    void* items = batch->writes;
    if (!wg_grow(&items, &batch->writeCapacity, batch->writeCount + 1u, sizeof(WgWrite))) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot record a GPU buffer write: out of memory");
        return false;
    }
    batch->writes = (WgWrite*)items;
    WgWrite* write = &batch->writes[batch->writeCount++];
    write->buffer = buffer;
    write->begin = begin;
    write->end = end;
    wg_buffer_retain(buffer);
    return true;
}

/* Adds a transient mappable buffer whose bytes reach `target`'s mirror when
 * the batch completes. Returns it for the caller's copy command. */
static WgRead* wg_batch_add_read(BtrcGpuBatch* batch, BtrcGpuBuffer* target, uint64_t stagingSize, BtrcGpuError* error) {
    void* items = batch->reads;
    if (!wg_grow(&items, &batch->readCapacity, batch->readCount + 1u, sizeof(WgRead))) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot record a GPU readback: out of memory");
        return NULL;
    }
    batch->reads = (WgRead*)items;
    WGPUBufferDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.size = wg_round_up(stagingSize == 0 ? 4 : stagingSize, 4);
    descriptor.usage = WGPUBufferUsage_MapRead | WGPUBufferUsage_CopyDst;
    uint32_t mark = wg_error_mark(batch->device);
    WGPUBuffer staging = wgpuDeviceCreateBuffer(batch->device->device, &descriptor);
    if (wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot allocate a GPU readback buffer", error) || staging == NULL) {
        if (staging == NULL) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot allocate a GPU readback buffer");
        } else {
            wgpuBufferRelease(staging);
        }
        return NULL;
    }
    WgRead* read = &batch->reads[batch->readCount++];
    WG_ZERO(*read);
    read->target = target;
    wg_buffer_retain(target);
    read->staging = staging;
    read->stagingSize = descriptor.size;
    read->stagingStride = descriptor.size;
    read->targetStride = descriptor.size;
    read->targetRowsPerImage = 1;
    read->rowBytes = stagingSize;
    read->imageRows = 1;
    read->imageCount = 1;
    return read;
}

static const BtrcGpuBoundResource* wg_find_resource(const BtrcGpuArguments* arguments, uint32_t stage, uint32_t slot) {
    for (uint32_t index = 0; index < arguments->resourceCount; index++) {
        if (arguments->resources[index].slot == slot && arguments->resources[index].stage == stage) {
            return &arguments->resources[index];
        }
    }
    return NULL;
}

/* The bind group of one stage of one call: its uniform block image and the
 * caller's resources, matched to the binding records by slot. */
static WGPUBindGroup wg_batch_bind_group(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, uint32_t stageIndex, const BtrcGpuArguments* arguments, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    const BtrcGpuShaderDescriptor* shader = arguments->shaders[stageIndex] != NULL ? arguments->shaders[stageIndex] : pipeline->shaders[stageIndex];
    WGPUBindGroupEntry entries[2u * BTRC_GPU_MAX_BINDING_SLOTS];
    size_t count = 0;
    for (uint32_t index = 0; index < shader->bindingCount; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[index];
        if (count + 2 > sizeof(entries) / sizeof(entries[0])) {
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' declares more binding slots than the wgpu backend holds", shader->name);
            return NULL;
        }
        WGPUBindGroupEntry* entry = &entries[count++];
        WG_ZERO(*entry);
        entry->binding = binding->slot;
        if (binding->kind == BTRC_GPU_BINDING_UNIFORM_BLOCK) {
            uint64_t size = shader->uniformSize != 0u ? shader->uniformSize : binding->elementSize;
            if (arguments->uniforms[stageIndex] == NULL || size == 0) {
                wg_fail(error, BTRC_GPU_INTERNAL, "shader '%s' was called without its uniform block", shader->name);
                return NULL;
            }
            if (!wg_batch_uniforms(batch, arguments->uniforms[stageIndex], size, &entry->buffer, &entry->offset, error)) {
                return NULL;
            }
            entry->size = wg_round_up(size, 16);
            continue;
        }
        const BtrcGpuBoundResource* resource = wg_find_resource(arguments, shader->stage, binding->slot);
        if (resource == NULL) {
            wg_fail(error, BTRC_GPU_INTERNAL, "shader '%s' parameter '%s' has no bound resource", shader->name, binding->name);
            return NULL;
        }
        switch (binding->kind) {
        case BTRC_GPU_BINDING_BUFFER: {
            BtrcGpuBuffer* buffer = resource->buffer;
            if (buffer->buffer == NULL) {
                wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' parameter '%s': the wgpu backend binds no READBACK buffer; it is a copy destination only", shader->name, binding->name);
                return NULL;
            }
            uint64_t size = resource->size != 0 ? resource->size : buffer->size - resource->offset;
            entry->buffer = buffer->buffer;
            entry->offset = resource->offset;
            entry->size = size;
            if ((binding->access & BTRC_GPU_ACCESS_WRITE) != 0u && !wg_batch_note_write(batch, buffer, resource->offset, resource->offset + size, error)) {
                return NULL;
            }
            break;
        }
        case BTRC_GPU_BINDING_TEXTURE:
            entry->textureView = wg_texture_whole_view(resource->texture, false);
            break;
        case BTRC_GPU_BINDING_STORAGE_TEXTURE:
            entry->textureView = wg_texture_whole_view(resource->texture, true);
            break;
        case BTRC_GPU_BINDING_SAMPLED_TEXTURE: {
            entry->textureView = wg_texture_whole_view(resource->texture, false);
            WGPUBindGroupEntry* sampler = &entries[count++];
            WG_ZERO(*sampler);
            sampler->binding = binding->slot + 1u;
            sampler->sampler = resource->sampler != NULL ? resource->sampler->sampler : device->defaultSampler;
            break;
        }
        case BTRC_GPU_BINDING_SAMPLER:
            entry->sampler = resource->sampler != NULL ? resource->sampler->sampler : device->defaultSampler;
            break;
        default:
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "shader '%s' parameter '%s' has a binding kind the wgpu backend does not know", shader->name, binding->name);
            return NULL;
        }
    }
    WGPUBindGroupDescriptor descriptor;
    WG_ZERO(descriptor);
    descriptor.layout = pipeline->layouts[stageIndex];
    descriptor.entryCount = count;
    descriptor.entries = count == 0 ? NULL : entries;
    WGPUBindGroup group = wgpuDeviceCreateBindGroup(device->device, &descriptor);
    if (group == NULL) {
        wg_fail(error, BTRC_GPU_INTERNAL, "cannot bind the resources of shader '%s'", shader->name);
    }
    return group;
}

static bool wg_batch_compute(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuError* error) {
    if (batch->computePass == NULL) {
        WGPUComputePassDescriptor descriptor;
        WG_ZERO(descriptor);
        batch->computePass = wgpuCommandEncoderBeginComputePass(batch->encoder, &descriptor);
        if (batch->computePass == NULL) {
            wg_fail(error, BTRC_GPU_INTERNAL, "cannot begin a GPU compute pass");
            return false;
        }
    }
    WGPUBindGroup group = wg_batch_bind_group(batch, pipeline, 0, arguments, error);
    if (group == NULL) {
        return false;
    }
    wgpuComputePassEncoderSetPipeline(batch->computePass, pipeline->compute);
    wgpuComputePassEncoderSetBindGroup(batch->computePass, 0, group, 0, NULL);
    wgpuBindGroupRelease(group);
    return true;
}

static bool wg_batch_dispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error) {
    uint32_t mark = wg_error_mark(batch->device);
    if (!wg_batch_compute(batch, pipeline, arguments, error)) {
        return false;
    }
    wgpuComputePassEncoderDispatchWorkgroups(batch->computePass, x, y, z);
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record a GPU dispatch", error);
}

static bool wg_batch_dispatch_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error) {
    if (indirect->buffer == NULL) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend reads indirect arguments from no READBACK buffer");
        return false;
    }
    uint32_t mark = wg_error_mark(batch->device);
    if (!wg_batch_compute(batch, pipeline, arguments, error)) {
        return false;
    }
    wgpuComputePassEncoderDispatchWorkgroupsIndirect(batch->computePass, indirect->buffer, offset);
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record an indirect GPU dispatch", error);
}

static bool wg_batch_copy_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error) {
    wg_batch_end_compute(batch);
    if (source->buffer == NULL) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend copies from no READBACK buffer; it is a copy destination only");
        return false;
    }
    uint64_t rounded = wg_round_up(size, 4);
    if (sourceOffset % 4 != 0 || sourceOffset + rounded > source->allocated) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend copies buffers in units of four bytes (source offset %llu, size %llu)", (unsigned long long)sourceOffset, (unsigned long long)size);
        return false;
    }
    uint32_t mark = wg_error_mark(batch->device);
    if (destination->buffer == NULL) {
        WgRead* read = wg_batch_add_read(batch, destination, size, error);
        if (read == NULL) {
            return false;
        }
        read->targetOffset = destinationOffset;
        wgpuCommandEncoderCopyBufferToBuffer(batch->encoder, source->buffer, sourceOffset, read->staging, 0, rounded);
    } else {
        if (destinationOffset % 4 != 0 || destinationOffset + rounded > destination->allocated) {
            wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend copies buffers in units of four bytes (destination offset %llu, size %llu)", (unsigned long long)destinationOffset, (unsigned long long)size);
            return false;
        }
        wgpuCommandEncoderCopyBufferToBuffer(batch->encoder, source->buffer, sourceOffset, destination->buffer, destinationOffset, rounded);
        if (!wg_batch_note_write(batch, destination, destinationOffset, destinationOffset + rounded, error)) {
            return false;
        }
    }
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record a GPU buffer copy", error);
}

static WGPUTexelCopyTextureInfo wg_texture_info(const BtrcGpuTextureRegion* region) {
    WGPUTexelCopyTextureInfo info;
    WG_ZERO(info);
    info.texture = region->texture->texture;
    info.mipLevel = region->mipLevel;
    info.origin.x = region->x;
    info.origin.y = region->y;
    info.origin.z = region->z;
    info.aspect = WGPUTextureAspect_All;
    return info;
}

static bool wg_batch_copy_texture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    wg_batch_end_compute(batch);
    WGPUTexelCopyTextureInfo from = wg_texture_info(source);
    WGPUTexelCopyTextureInfo to = wg_texture_info(destination);
    WGPUExtent3D extent;
    extent.width = source->width;
    extent.height = source->height;
    extent.depthOrArrayLayers = source->depth == 0u ? 1u : source->depth;
    uint32_t mark = wg_error_mark(batch->device);
    wgpuCommandEncoderCopyTextureToTexture(batch->encoder, &from, &to, &extent);
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record a GPU texture copy", error);
}

/* The caller's row layout of a texel region held in a buffer. */
typedef struct WgRows {
    uint64_t rowBytes;     /* texels of one row */
    uint64_t stride;       /* bytes between rows */
    uint64_t rowsPerImage; /* rows between images */
    uint64_t rows;
    uint64_t images;
    uint64_t span;         /* bytes from the first texel to past the last */
} WgRows;

static bool wg_rows(const BtrcGpuTextureRegion* region, const BtrcGpuTexelLayout* layout, WgRows* rows, BtrcGpuError* error) {
    const WgFormatRow* format = wg_format_row(region->texture->descriptor.format);
    if (format == NULL || format->texelSize == 0u) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend copies no texels of format %u between a texture and a buffer", (unsigned)region->texture->descriptor.format);
        return false;
    }
    rows->rowBytes = (uint64_t)region->width * format->texelSize;
    rows->stride = layout->bytesPerRow != 0u ? layout->bytesPerRow : rows->rowBytes;
    rows->rows = region->height;
    rows->images = region->depth == 0u ? 1u : region->depth;
    rows->rowsPerImage = layout->rowsPerImage != 0u ? layout->rowsPerImage : rows->rows;
    if (rows->rows == 0 || rows->rowBytes == 0) {
        rows->span = 0;
    } else {
        rows->span = ((rows->images - 1) * rows->rowsPerImage + (rows->rows - 1)) * rows->stride + rows->rowBytes;
    }
    return true;
}

static bool wg_batch_copy_buffer_to_texture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    wg_batch_end_compute(batch);
    if (source->buffer == NULL) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend copies from no READBACK buffer; it is a copy destination only");
        return false;
    }
    WgRows rows;
    if (!wg_rows(destination, layout, &rows, error)) {
        return false;
    }
    uint32_t mark = wg_error_mark(batch->device);
    WGPUTexelCopyTextureInfo to = wg_texture_info(destination);
    WGPUTexelCopyBufferInfo from;
    WG_ZERO(from);
    from.buffer = source->buffer;
    if (rows.stride % WG_ROW_ALIGNMENT == 0) {
        from.layout.offset = layout->offset;
        from.layout.bytesPerRow = (uint32_t)rows.stride;
        from.layout.rowsPerImage = (uint32_t)rows.rowsPerImage;
        WGPUExtent3D extent;
        extent.width = destination->width;
        extent.height = destination->height;
        extent.depthOrArrayLayers = (uint32_t)rows.images;
        wgpuCommandEncoderCopyBufferToTexture(batch->encoder, &from, &to, &extent);
    } else {
        /* wgpu wants rows a multiple of 256 bytes apart, so a region with
         * another stride is copied row by row. Each row still states a
         * stride: wgpu-native 27 on Metal reads a row whose stride is left
         * undefined from the wrong offset (the offset rounded down to 64
         * when it is a multiple of 16). */
        from.layout.bytesPerRow = (uint32_t)wg_round_up(rows.rowBytes, WG_ROW_ALIGNMENT);
        from.layout.rowsPerImage = 1;
        WGPUExtent3D extent;
        extent.width = destination->width;
        extent.height = 1;
        extent.depthOrArrayLayers = 1;
        for (uint64_t image = 0; image < rows.images; image++) {
            for (uint64_t row = 0; row < rows.rows; row++) {
                from.layout.offset = layout->offset + (image * rows.rowsPerImage + row) * rows.stride;
                to.origin.y = destination->y + (uint32_t)row;
                to.origin.z = destination->z + (uint32_t)image;
                wgpuCommandEncoderCopyBufferToTexture(batch->encoder, &from, &to, &extent);
            }
        }
    }
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record a GPU texture upload", error);
}

static bool wg_batch_copy_texture_to_buffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error) {
    wg_batch_end_compute(batch);
    WgRows rows;
    if (!wg_rows(source, layout, &rows, error)) {
        return false;
    }
    uint32_t mark = wg_error_mark(batch->device);
    WGPUTexelCopyTextureInfo from = wg_texture_info(source);
    WGPUTexelCopyBufferInfo to;
    WG_ZERO(to);
    WGPUExtent3D extent;
    extent.width = source->width;
    extent.height = source->height;
    extent.depthOrArrayLayers = (uint32_t)rows.images;
    if (destination->buffer == NULL) {
        /* READBACK: the staging buffer has wgpu's row stride, and the rows
         * are laid out the caller's way when they reach the mirror. */
        uint64_t stride = wg_round_up(rows.rowBytes, WG_ROW_ALIGNMENT);
        uint64_t total = rows.rows * rows.images;
        uint64_t size = total == 0 ? 0 : (total - 1) * stride + rows.rowBytes;
        WgRead* read = wg_batch_add_read(batch, destination, size, error);
        if (read == NULL) {
            return false;
        }
        read->stagingStride = stride;
        read->targetOffset = layout->offset;
        read->targetStride = rows.stride;
        read->targetRowsPerImage = rows.rowsPerImage;
        read->rowBytes = rows.rowBytes;
        read->imageRows = rows.rows;
        read->imageCount = rows.images;
        to.buffer = read->staging;
        to.layout.offset = 0;
        to.layout.bytesPerRow = (uint32_t)stride;
        to.layout.rowsPerImage = (uint32_t)rows.rows;
        wgpuCommandEncoderCopyTextureToBuffer(batch->encoder, &from, &to, &extent);
    } else {
        to.buffer = destination->buffer;
        if (rows.stride % WG_ROW_ALIGNMENT == 0) {
            to.layout.offset = layout->offset;
            to.layout.bytesPerRow = (uint32_t)rows.stride;
            to.layout.rowsPerImage = (uint32_t)rows.rowsPerImage;
            wgpuCommandEncoderCopyTextureToBuffer(batch->encoder, &from, &to, &extent);
        } else {
            /* Row by row, each with a stated stride: see the upload. */
            to.layout.bytesPerRow = (uint32_t)wg_round_up(rows.rowBytes, WG_ROW_ALIGNMENT);
            to.layout.rowsPerImage = 1;
            extent.height = 1;
            extent.depthOrArrayLayers = 1;
            for (uint64_t image = 0; image < rows.images; image++) {
                for (uint64_t row = 0; row < rows.rows; row++) {
                    to.layout.offset = layout->offset + (image * rows.rowsPerImage + row) * rows.stride;
                    from.origin.y = source->y + (uint32_t)row;
                    from.origin.z = source->z + (uint32_t)image;
                    wgpuCommandEncoderCopyTextureToBuffer(batch->encoder, &from, &to, &extent);
                }
            }
        }
        if (!wg_batch_note_write(batch, destination, layout->offset, layout->offset + rows.span, error)) {
            return false;
        }
    }
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record a GPU texture readback", error);
}

/* ---- Mipmap generation: a linear downsample, one pass per level. ---- */

static const char wg_mip_source[] =
    "struct Corner { @builtin(position) position: vec4f, @location(0) uv: vec2f }\n"
    "@vertex fn corner(@builtin(vertex_index) index: u32) -> Corner {\n"
    "    var out: Corner;\n"
    "    let x = f32((index << 1u) & 2u);\n"
    "    let y = f32(index & 2u);\n"
    "    out.position = vec4f(x * 2.0 - 1.0, 1.0 - y * 2.0, 0.0, 1.0);\n"
    "    out.uv = vec2f(x, y);\n"
    "    return out;\n"
    "}\n"
    "@group(0) @binding(0) var level: texture_2d<f32>;\n"
    "@group(0) @binding(1) var smooth_sampler: sampler;\n"
    "@fragment fn downsample(corner: Corner) -> @location(0) vec4f {\n"
    "    return textureSampleLevel(level, smooth_sampler, corner.uv, 0.0);\n"
    "}\n";

static WgMipPipeline* wg_mip_pipeline(BtrcGpuDevice* device, WGPUTextureFormat format, BtrcGpuError* error) {
    for (WgMipPipeline* entry = device->mipPipelines; entry != NULL; entry = entry->next) {
        if (entry->format == format) {
            return entry;
        }
    }
    WgMipPipeline* entry = (WgMipPipeline*)calloc(1, sizeof(WgMipPipeline));
    if (entry == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot generate mipmaps: out of memory");
        return NULL;
    }
    entry->format = format;
    wg_scope_begin(device);
    if (device->mipModule == NULL) {
        BtrcGpuShaderPayload payload;
        WG_ZERO(payload);
        payload.data = wg_mip_source;
        payload.size = sizeof(wg_mip_source);
        device->mipModule = wg_module_create(device, &payload);
    }
    if (device->mipSampler == NULL) {
        WGPUSamplerDescriptor sampler;
        WG_ZERO(sampler);
        sampler.addressModeU = WGPUAddressMode_ClampToEdge;
        sampler.addressModeV = WGPUAddressMode_ClampToEdge;
        sampler.addressModeW = WGPUAddressMode_ClampToEdge;
        sampler.magFilter = WGPUFilterMode_Linear;
        sampler.minFilter = WGPUFilterMode_Linear;
        sampler.mipmapFilter = WGPUMipmapFilterMode_Nearest;
        sampler.lodMaxClamp = 32.0f;
        sampler.maxAnisotropy = 1;
        device->mipSampler = wgpuDeviceCreateSampler(device->device, &sampler);
    }
    WGPUBindGroupLayoutEntry entries[2];
    WG_ZERO(entries);
    entries[0].binding = 0;
    entries[0].visibility = WGPUShaderStage_Fragment;
    entries[0].texture.sampleType = WGPUTextureSampleType_Float;
    entries[0].texture.viewDimension = WGPUTextureViewDimension_2D;
    entries[1].binding = 1;
    entries[1].visibility = WGPUShaderStage_Fragment;
    entries[1].sampler.type = WGPUSamplerBindingType_Filtering;
    WGPUBindGroupLayoutDescriptor layoutDescriptor;
    WG_ZERO(layoutDescriptor);
    layoutDescriptor.entryCount = 2;
    layoutDescriptor.entries = entries;
    entry->layout = wgpuDeviceCreateBindGroupLayout(device->device, &layoutDescriptor);
    WGPUPipelineLayout layout = NULL;
    if (entry->layout != NULL) {
        WGPUPipelineLayoutDescriptor pipelineLayout;
        WG_ZERO(pipelineLayout);
        pipelineLayout.bindGroupLayoutCount = 1;
        pipelineLayout.bindGroupLayouts = &entry->layout;
        layout = wgpuDeviceCreatePipelineLayout(device->device, &pipelineLayout);
    }
    if (layout != NULL && device->mipModule != NULL) {
        WGPUColorTargetState target;
        WG_ZERO(target);
        target.format = format;
        target.writeMask = WGPUColorWriteMask_All;
        WGPUFragmentState fragment;
        WG_ZERO(fragment);
        fragment.module = device->mipModule;
        fragment.entryPoint = wg_view("downsample");
        fragment.targetCount = 1;
        fragment.targets = &target;
        WGPURenderPipelineDescriptor descriptor;
        WG_ZERO(descriptor);
        descriptor.layout = layout;
        descriptor.vertex.module = device->mipModule;
        descriptor.vertex.entryPoint = wg_view("corner");
        descriptor.primitive.topology = WGPUPrimitiveTopology_TriangleList;
        descriptor.primitive.frontFace = WGPUFrontFace_CCW;
        descriptor.primitive.cullMode = WGPUCullMode_None;
        descriptor.multisample.count = 1;
        descriptor.multisample.mask = 0xFFFFFFFFu;
        descriptor.fragment = &fragment;
        entry->pipeline = wgpuDeviceCreateRenderPipeline(device->device, &descriptor);
    }
    bool valid = wg_scope_end(device, BTRC_GPU_UNSUPPORTED, "the wgpu backend cannot generate mipmaps for this texture format", error);
    if (layout != NULL) { wgpuPipelineLayoutRelease(layout); }
    if (valid && (entry->pipeline == NULL || entry->layout == NULL || device->mipSampler == NULL)) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend cannot generate mipmaps for this texture format");
        valid = false;
    }
    if (!valid) {
        if (entry->pipeline != NULL) { wgpuRenderPipelineRelease(entry->pipeline); }
        if (entry->layout != NULL) { wgpuBindGroupLayoutRelease(entry->layout); }
        free(entry);
        return NULL;
    }
    entry->next = device->mipPipelines;
    device->mipPipelines = entry;
    return entry;
}

static bool wg_batch_generate_mipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    wg_batch_end_compute(batch);
    const BtrcGpuTextureDescriptor* shape = &texture->descriptor;
    if (shape->mipLevels <= 1u) {
        return true;
    }
    const WgFormatRow* format = wg_format_row(shape->format);
    bool renderable = (shape->usage & BTRC_GPU_TEXTURE_RENDER_TARGET) != 0u && (shape->usage & BTRC_GPU_TEXTURE_SAMPLED) != 0u;
    if (shape->dimension == BTRC_GPU_TEXTURE_3D || shape->sampleCount > 1u || format == NULL || format->isDepth || !renderable) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend generates mipmaps only for single-sample 2D color textures created with the sampled and render target usages");
        return false;
    }
    WgMipPipeline* pipeline = wg_mip_pipeline(device, format->native, error);
    if (pipeline == NULL) {
        return false;
    }
    uint32_t mark = wg_error_mark(device);
    uint32_t layers = shape->dimension == BTRC_GPU_TEXTURE_2D_ARRAY ? shape->depthOrLayers : 1u;
    for (uint32_t layer = 0; layer < layers; layer++) {
        for (uint32_t level = 1; level < shape->mipLevels; level++) {
            WGPUTextureView from = wg_texture_attachment_view(texture, layer, level - 1u);
            WGPUTextureView to = wg_texture_attachment_view(texture, layer, level);
            if (from == NULL || to == NULL) {
                wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot generate mipmaps: out of memory");
                return false;
            }
            WGPUBindGroupEntry entries[2];
            WG_ZERO(entries);
            entries[0].binding = 0;
            entries[0].textureView = from;
            entries[1].binding = 1;
            entries[1].sampler = device->mipSampler;
            WGPUBindGroupDescriptor groupDescriptor;
            WG_ZERO(groupDescriptor);
            groupDescriptor.layout = pipeline->layout;
            groupDescriptor.entryCount = 2;
            groupDescriptor.entries = entries;
            WGPUBindGroup group = wgpuDeviceCreateBindGroup(device->device, &groupDescriptor);
            WGPURenderPassColorAttachment color;
            WG_ZERO(color);
            color.view = to;
            color.depthSlice = WGPU_DEPTH_SLICE_UNDEFINED;
            color.loadOp = WGPULoadOp_Clear;
            color.storeOp = WGPUStoreOp_Store;
            WGPURenderPassDescriptor passDescriptor;
            WG_ZERO(passDescriptor);
            passDescriptor.colorAttachmentCount = 1;
            passDescriptor.colorAttachments = &color;
            WGPURenderPassEncoder pass = wgpuCommandEncoderBeginRenderPass(batch->encoder, &passDescriptor);
            if (pass != NULL && group != NULL) {
                wgpuRenderPassEncoderSetPipeline(pass, pipeline->pipeline);
                wgpuRenderPassEncoderSetBindGroup(pass, 0, group, 0, NULL);
                wgpuRenderPassEncoderDraw(pass, 3, 1, 0, 0);
            }
            if (pass != NULL) {
                wgpuRenderPassEncoderEnd(pass);
                wgpuRenderPassEncoderRelease(pass);
            }
            if (group != NULL) {
                wgpuBindGroupRelease(group);
            }
        }
    }
    return !wg_error_since(device, mark, BTRC_GPU_UNSUPPORTED, "the wgpu backend cannot generate mipmaps for this texture", error);
}

/* ---- Render passes ---- */

static WGPULoadOp wg_load(uint32_t action) {
    /* WebGPU has no "discard on load"; clearing is the cheapest legal form. */
    return action == BTRC_GPU_LOAD_KEEP ? WGPULoadOp_Load : WGPULoadOp_Clear;
}

static WGPUStoreOp wg_store(uint32_t action) { return action == BTRC_GPU_STORE_DISCARD ? WGPUStoreOp_Discard : WGPUStoreOp_Store; }

static bool wg_batch_render_begin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error) {
    wg_batch_end_compute(batch);
    wg_batch_end_render(batch);
    WGPURenderPassColorAttachment colors[BTRC_GPU_MAX_COLOR_TARGETS];
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* attachment = &descriptor->colors[index];
        WGPURenderPassColorAttachment* color = &colors[index];
        WG_ZERO(*color);
        color->view = wg_texture_attachment_view(attachment->texture, attachment->layer, attachment->mipLevel);
        color->depthSlice = attachment->texture->descriptor.dimension == BTRC_GPU_TEXTURE_3D ? attachment->layer : WGPU_DEPTH_SLICE_UNDEFINED;
        color->resolveTarget = attachment->resolve == NULL ? NULL : wg_texture_attachment_view(attachment->resolve, 0, 0);
        color->loadOp = wg_load(attachment->load);
        color->storeOp = wg_store(attachment->store);
        color->clearValue.r = attachment->clear[0];
        color->clearValue.g = attachment->clear[1];
        color->clearValue.b = attachment->clear[2];
        color->clearValue.a = attachment->clear[3];
        if (color->view == NULL || (attachment->resolve != NULL && color->resolveTarget == NULL)) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot attach a GPU render target: out of memory");
            return false;
        }
    }
    WGPURenderPassDepthStencilAttachment depthStencil;
    WG_ZERO(depthStencil);
    const BtrcGpuDepthStencilAttachment* depth = &descriptor->depthStencil;
    if (depth->texture != NULL) {
        const WgFormatRow* format = wg_format_row(depth->texture->descriptor.format);
        depthStencil.view = wg_texture_attachment_view(depth->texture, 0, 0);
        depthStencil.depthLoadOp = wg_load(depth->depthLoad);
        depthStencil.depthStoreOp = wg_store(depth->depthStore);
        depthStencil.depthClearValue = depth->clearDepth;
        if (format != NULL && format->hasStencil) {
            depthStencil.stencilLoadOp = wg_load(depth->stencilLoad);
            depthStencil.stencilStoreOp = wg_store(depth->stencilStore);
            depthStencil.stencilClearValue = depth->clearStencil;
        } else {
            depthStencil.stencilLoadOp = WGPULoadOp_Undefined;
            depthStencil.stencilStoreOp = WGPUStoreOp_Undefined;
        }
        if (depthStencil.view == NULL) {
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot attach a GPU depth target: out of memory");
            return false;
        }
    }
    WGPURenderPassDescriptor native;
    WG_ZERO(native);
    native.colorAttachmentCount = descriptor->colorCount;
    native.colorAttachments = descriptor->colorCount == 0u ? NULL : colors;
    native.depthStencilAttachment = depth->texture == NULL ? NULL : &depthStencil;
    uint32_t mark = wg_error_mark(batch->device);
    batch->renderPass = wgpuCommandEncoderBeginRenderPass(batch->encoder, &native);
    if (wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot begin a GPU render pass", error) || batch->renderPass == NULL) {
        if (batch->renderPass == NULL) {
            wg_fail(error, BTRC_GPU_INTERNAL, "cannot begin a GPU render pass");
        } else {
            wg_batch_end_render(batch);
        }
        return false;
    }
    return true;
}

static void wg_batch_render_end(BtrcGpuBatch* batch) { wg_batch_end_render(batch); }

static void wg_batch_set_viewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth) {
    if (batch->renderPass != NULL) {
        wgpuRenderPassEncoderSetViewport(batch->renderPass, x, y, width, height, minDepth, maxDepth);
    }
}

static void wg_batch_set_scissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    if (batch->renderPass != NULL) {
        wgpuRenderPassEncoderSetScissorRect(batch->renderPass, x, y, width, height);
    }
}

static void wg_batch_set_stencil_reference(BtrcGpuBatch* batch, uint32_t reference) {
    if (batch->renderPass != NULL) {
        wgpuRenderPassEncoderSetStencilReference(batch->renderPass, reference);
    }
}

/* A READBACK buffer has no device object. The front never lets one be a
 * vertex or index buffer (it lacks the usage), so these only guard. */
static void wg_batch_set_vertex_buffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset) {
    if (batch->renderPass != NULL && buffer->buffer != NULL) {
        wgpuRenderPassEncoderSetVertexBuffer(batch->renderPass, index, buffer->buffer, offset, WGPU_WHOLE_SIZE);
    }
}

static void wg_batch_set_index_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset) {
    if (batch->renderPass != NULL && buffer->buffer != NULL) {
        wgpuRenderPassEncoderSetIndexBuffer(batch->renderPass, buffer->buffer, format == BTRC_GPU_INDEX_UINT16 ? WGPUIndexFormat_Uint16 : WGPUIndexFormat_Uint32, offset, WGPU_WHOLE_SIZE);
    }
}

/* Sets the pipeline and both stages' bind groups for one draw. */
static bool wg_batch_draw_state(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuError* error) {
    if (batch->renderPass == NULL) {
        wg_fail(error, BTRC_GPU_INTERNAL, "a draw was recorded outside a render pass");
        return false;
    }
    WGPUBindGroup vertex = wg_batch_bind_group(batch, pipeline, 0, arguments, error);
    if (vertex == NULL) {
        return false;
    }
    WGPUBindGroup pixel = wg_batch_bind_group(batch, pipeline, 1, arguments, error);
    if (pixel == NULL) {
        wgpuBindGroupRelease(vertex);
        return false;
    }
    wgpuRenderPassEncoderSetPipeline(batch->renderPass, pipeline->render);
    wgpuRenderPassEncoderSetBindGroup(batch->renderPass, 0, vertex, 0, NULL);
    wgpuRenderPassEncoderSetBindGroup(batch->renderPass, 1, pixel, 0, NULL);
    wgpuBindGroupRelease(vertex);
    wgpuBindGroupRelease(pixel);
    return true;
}

static bool wg_batch_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error) {
    uint32_t mark = wg_error_mark(batch->device);
    if (!wg_batch_draw_state(batch, pipeline, arguments, error)) {
        return false;
    }
    wgpuRenderPassEncoderDraw(batch->renderPass, vertexCount, instanceCount, firstVertex, firstInstance);
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record a GPU draw", error);
}

static bool wg_batch_draw_indexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error) {
    uint32_t mark = wg_error_mark(batch->device);
    if (!wg_batch_draw_state(batch, pipeline, arguments, error)) {
        return false;
    }
    wgpuRenderPassEncoderDrawIndexed(batch->renderPass, indexCount, instanceCount, firstIndex, baseVertex, firstInstance);
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record an indexed GPU draw", error);
}

static bool wg_batch_draw_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error) {
    if (indirect->buffer == NULL) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend reads indirect arguments from no READBACK buffer");
        return false;
    }
    uint32_t mark = wg_error_mark(batch->device);
    if (!wg_batch_draw_state(batch, pipeline, arguments, error)) {
        return false;
    }
    for (uint32_t draw = 0; draw < drawCount; draw++) {
        uint64_t at = offset + (uint64_t)draw * stride;
        if (indexed) {
            wgpuRenderPassEncoderDrawIndexedIndirect(batch->renderPass, indirect->buffer, at);
        } else {
            wgpuRenderPassEncoderDrawIndirect(batch->renderPass, indirect->buffer, at);
        }
    }
    return !wg_error_since(batch->device, mark, BTRC_GPU_INTERNAL, "cannot record an indirect GPU draw", error);
}

static bool wg_batch_present(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error) {
    if (!surface->acquired) {
        wg_fail(error, BTRC_GPU_INTERNAL, "the surface has no acquired frame to present");
        return false;
    }
    batch->present = surface;
    return true;
}

static BtrcGpuFence* wg_batch_submit(BtrcGpuBatch* batch, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    wg_batch_end_compute(batch);
    wg_batch_end_render(batch);

    BtrcGpuFence* fence = (BtrcGpuFence*)calloc(1, sizeof(BtrcGpuFence));
    WgSubmission* submission = (WgSubmission*)calloc(1, sizeof(WgSubmission));
    if (fence == NULL || submission == NULL) {
        free(fence);
        free(submission);
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot submit a GPU batch: out of memory");
        wg_batch_discard(batch);
        return NULL;
    }

    /* Copy what the batch wrote into SHARED buffers back out, after every
     * other command, so the host mirror sees the final bytes. */
    for (uint32_t index = 0; index < batch->writeCount; index++) {
        WgWrite* write = &batch->writes[index];
        BtrcGpuBuffer* buffer = write->buffer;
        if (buffer->destroyed || buffer->buffer == NULL) {
            continue;
        }
        uint64_t begin = write->begin - (write->begin % 4);
        uint64_t end = wg_round_up(write->end, 4);
        if (end > buffer->allocated) { end = buffer->allocated; }
        if (end <= begin) {
            continue;
        }
        WgRead* read = wg_batch_add_read(batch, buffer, end - begin, NULL);
        if (read == NULL) {
            free(fence);
            free(submission);
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot submit a GPU batch: out of memory");
            wg_batch_discard(batch);
            return NULL;
        }
        read->targetOffset = begin;
        wgpuCommandEncoderCopyBufferToBuffer(batch->encoder, buffer->buffer, begin, read->staging, 0, end - begin);
    }

    for (uint32_t index = 0; index < batch->chunkCount; index++) {
        wgpuBufferUnmap(batch->chunks[index].buffer);
        batch->chunks[index].bytes = NULL;
    }
    wg_flush_dirty(device);

    atomic_init(&submission->state, (int)BTRC_GPU_FENCE_PENDING);
    atomic_init(&submission->failed, 0);
    atomic_flag_clear(&submission->messageClaimed);
    submission->device = device;
    wg_device_retain(device);
    submission->reads = batch->reads;
    submission->readCount = batch->readCount;
    batch->reads = NULL;
    batch->readCount = 0;
    for (uint32_t index = 0; index < submission->readCount; index++) {
        atomic_init(&submission->reads[index].mapped, 0);
    }
    fence->submission = submission;

    /* wgpu-native aborts the process when an invalid command buffer is
     * submitted, so the encoder's verdict is read before the submit: wgpu
     * reports every recording error when the encoder finishes. */
    BtrcGpuError invalid;
    WG_ZERO(invalid);
    wg_scope_begin(device);
    WGPUCommandBuffer commands = wgpuCommandEncoderFinish(batch->encoder, NULL);
    bool valid = wg_scope_end(device, BTRC_GPU_INTERNAL, "the GPU batch is invalid", &invalid);
    wgpuCommandEncoderRelease(batch->encoder);
    batch->encoder = NULL;
    if (valid && commands == NULL) {
        wg_fail(&invalid, BTRC_GPU_INTERNAL, "cannot finish the GPU batch's commands");
        valid = false;
    }
    if (!valid) {
        /* Nothing is submitted. The fence is born failed and carries the
         * reason; a frame the batch was to present is given back. */
        if (commands != NULL) {
            wgpuCommandBufferRelease(commands);
        }
        wg_submission_fail(submission, invalid.status, invalid.message);
        wg_submission_settle(submission, false);
        atomic_init(&submission->references, 1);
        atomic_init(&submission->outstanding, 0);
        atomic_store(&submission->state, (int)BTRC_GPU_FENCE_FAILED);
        if (batch->present != NULL) {
            wg_surface_release_frame(batch->present);
        }
        wg_batch_free(batch);
        return fence;
    }

    /* One reference each: the fence, the device's pending list, and every
     * callback. `outstanding` is set whole before any callback can run. */
    int callbacks = 1 + (int)submission->readCount;
    atomic_init(&submission->references, 2 + callbacks);
    atomic_init(&submission->outstanding, callbacks);

    wgpuQueueSubmit(device->queue, 1, &commands);
    wgpuCommandBufferRelease(commands);

    if (batch->present != NULL) {
        BtrcGpuSurface* surface = batch->present;
        if (wgpuSurfacePresent(surface->surface) != WGPUStatus_Success) {
            wg_submission_fail(submission, BTRC_GPU_SURFACE_LOST, "cannot present the GPU frame");
        }
        wg_surface_release_frame(surface);
    }

    WGPUQueueWorkDoneCallbackInfo done;
    WG_ZERO(done);
    done.mode = WGPUCallbackMode_AllowProcessEvents;
    done.callback = wg_work_done;
    done.userdata1 = submission;
    wgpuQueueOnSubmittedWorkDone(device->queue, done);

    for (uint32_t index = 0; index < submission->readCount; index++) {
        WgRead* read = &submission->reads[index];
        WGPUBufferMapCallbackInfo mapped;
        WG_ZERO(mapped);
        mapped.mode = WGPUCallbackMode_AllowProcessEvents;
        mapped.callback = wg_read_mapped;
        mapped.userdata1 = submission;
        mapped.userdata2 = read;
        wgpuBufferMapAsync(read->staging, WGPUMapMode_Read, 0, (size_t)read->stagingSize, mapped);
    }

    wg_mutex_lock(&device->pump);
    submission->next = NULL;
    WgSubmission** tail = &device->pending;
    while (*tail != NULL) {
        tail = &(*tail)->next;
    }
    *tail = submission;
    wg_mutex_unlock(&device->pump);

    wg_batch_free(batch);
    return fence;
}

/* ------------------------------------------------------------------ */
/* Fences                                                              */
/* ------------------------------------------------------------------ */

static BtrcGpuFenceState wg_fence_state(BtrcGpuFence* fence) {
    WgSubmission* submission = fence->submission;
    int state = atomic_load(&submission->state);
    if (state == (int)BTRC_GPU_FENCE_PENDING) {
        wg_service(submission->device);
        state = atomic_load(&submission->state);
    }
    return (BtrcGpuFenceState)state;
}

static BtrcGpuFenceState wg_fence_wait(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    WgSubmission* submission = fence->submission;
    uint64_t deadline = wg_deadline(timeoutNanoseconds);
    uint64_t delay = UINT64_C(100000);
    for (;;) {
        BtrcGpuFenceState state = wg_fence_state(fence);
        if (state == BTRC_GPU_FENCE_SIGNALED) {
            return state;
        }
        if (state == BTRC_GPU_FENCE_FAILED) {
            wg_fail(error, submission->status == 0u ? BTRC_GPU_INTERNAL : (BtrcGpuStatus)submission->status, "%s", submission->message[0] == '\0' ? "the submitted GPU work failed" : submission->message);
            return state;
        }
        if (timeoutNanoseconds == 0 || wg_now() >= deadline) {
            return BTRC_GPU_FENCE_PENDING;
        }
        wg_pause(&delay);
    }
}

static void wg_fence_destroy(BtrcGpuFence* fence) {
    wg_submission_release(fence->submission);
    free(fence);
}

/* ------------------------------------------------------------------ */
/* Surfaces                                                            */
/* ------------------------------------------------------------------ */

static BtrcGpuSurface* wg_surface_wrap(BtrcGpuDevice* device, WGPUSurface native, BtrcGpuError* error) {
    BtrcGpuSurface* surface = (BtrcGpuSurface*)calloc(1, sizeof(BtrcGpuSurface));
    if (surface == NULL) {
        wgpuSurfaceRelease(native);
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "cannot create a GPU surface: out of memory");
        return NULL;
    }
    surface->device = device;
    surface->surface = native;
    surface->frame.device = device;
    return surface;
}

static BtrcGpuSurface* wg_surface_create(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error) {
    WGPUSurface native = NULL;
    if (device->hasCompatibleSource && device->compatibleSurface != NULL && device->compatibleSource.kind == source->kind && device->compatibleSource.first == source->first && device->compatibleSource.second == source->second) {
        native = device->compatibleSurface;
        wgpuSurfaceAddRef(native);
    } else {
        uint32_t mark = wg_error_mark(device);
        native = wg_surface_from_source(device->instance, source);
        if (wg_error_since(device, mark, BTRC_GPU_UNSUPPORTED, "cannot create a GPU surface", error) || native == NULL) {
            if (native == NULL) {
                wg_fail(error, BTRC_GPU_UNSUPPORTED, "the wgpu backend cannot present to this kind of surface (%u)", (unsigned)source->kind);
            } else {
                wgpuSurfaceRelease(native);
            }
            return NULL;
        }
    }
    return wg_surface_wrap(device, native, error);
}

static void wg_surface_release_frame(BtrcGpuSurface* surface) {
    if (!surface->acquired) {
        return;
    }
    wg_texture_release_views(&surface->frame);
    if (surface->frame.texture != NULL) {
        wgpuTextureRelease(surface->frame.texture);
        surface->frame.texture = NULL;
    }
    surface->acquired = false;
}

/* Applies the stored configuration. The format is taken from what the
 * surface offers: an explicit one must be offered; UNDEFINED picks an
 * extended-range format when asked for one, else 8-bit BGRA or RGBA. */
static bool wg_surface_apply(BtrcGpuSurface* surface, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    const BtrcGpuSurfaceConfiguration* wanted = &surface->configuration;
    WGPUSurfaceCapabilities capabilities;
    WG_ZERO(capabilities);
    if (wgpuSurfaceGetCapabilities(surface->surface, device->adapter, &capabilities) != WGPUStatus_Success) {
        wgpuSurfaceCapabilitiesFreeMembers(capabilities);
        wg_fail(error, BTRC_GPU_SURFACE_LOST, "cannot read the GPU surface's capabilities");
        return false;
    }
    WGPUTextureFormat format = WGPUTextureFormat_Undefined;
    if (wanted->format != BTRC_GPU_FORMAT_UNDEFINED) {
        WGPUTextureFormat explicitFormat = btrc_gpu_wgpu_format_to_native(wanted->format);
        for (size_t index = 0; index < capabilities.formatCount; index++) {
            if (capabilities.formats[index] == explicitFormat && explicitFormat != WGPUTextureFormat_Undefined) { format = explicitFormat; break; }
        }
    } else {
        if (wanted->extendedRange) {
            for (size_t index = 0; index < capabilities.formatCount && format == WGPUTextureFormat_Undefined; index++) {
                if (capabilities.formats[index] == WGPUTextureFormat_RGBA16Float) { format = WGPUTextureFormat_RGBA16Float; }
            }
            for (size_t index = 0; index < capabilities.formatCount && format == WGPUTextureFormat_Undefined; index++) {
                if (capabilities.formats[index] == WGPUTextureFormat_RGB10A2Unorm) { format = WGPUTextureFormat_RGB10A2Unorm; }
            }
        }
        for (size_t index = 0; index < capabilities.formatCount && format == WGPUTextureFormat_Undefined; index++) {
            if (capabilities.formats[index] == WGPUTextureFormat_BGRA8Unorm || capabilities.formats[index] == WGPUTextureFormat_RGBA8Unorm) { format = capabilities.formats[index]; }
        }
    }
    /* Immediate presentation only when the surface offers it: WebGPU
     * guarantees Fifo alone. */
    WGPUPresentMode presentMode = WGPUPresentMode_Fifo;
    if (wanted->presentMode == BTRC_GPU_PRESENT_IMMEDIATE) {
        for (size_t index = 0; index < capabilities.presentModeCount; index++) {
            if (capabilities.presentModes[index] == WGPUPresentMode_Immediate) { presentMode = WGPUPresentMode_Immediate; break; }
        }
    }
    bool hasAlpha = capabilities.alphaModeCount > 0;
    WGPUCompositeAlphaMode alphaMode = hasAlpha ? capabilities.alphaModes[0] : WGPUCompositeAlphaMode_Auto;
    bool renderable = (capabilities.usages & WGPUTextureUsage_RenderAttachment) != 0;
    bool readable = (capabilities.usages & WGPUTextureUsage_CopySrc) != 0;
    wgpuSurfaceCapabilitiesFreeMembers(capabilities);
    if (format == WGPUTextureFormat_Undefined || !hasAlpha || !renderable) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "%s", wanted->format != BTRC_GPU_FORMAT_UNDEFINED ? "the GPU surface does not offer the requested format" : "the GPU surface has no supported RGBA rendering configuration");
        return false;
    }
    if (wanted->readable && !readable) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "the GPU surface does not support pixel capture");
        return false;
    }
    WGPUSurfaceConfiguration native;
    WG_ZERO(native);
    native.device = device->device;
    native.format = format;
    native.usage = WGPUTextureUsage_RenderAttachment;
    if (wanted->readable) { native.usage |= WGPUTextureUsage_CopySrc; }
    native.width = wanted->width;
    native.height = wanted->height;
    native.alphaMode = alphaMode;
    native.presentMode = presentMode;
    uint32_t mark = wg_error_mark(device);
    wgpuSurfaceConfigure(surface->surface, &native);
    if (wg_error_since(device, mark, BTRC_GPU_INTERNAL, "cannot configure the GPU surface", error)) {
        surface->configured = false;
        return false;
    }
    surface->format = format;
    surface->configured = true;
    surface->reconfigure = false;
    return true;
}

static bool wg_surface_configure(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error) {
    wg_surface_release_frame(surface);
    surface->configuration = *configuration;
    return wg_surface_apply(surface, error);
}

static bool wg_surface_acquire(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error) {
    if (!surface->configured) {
        wg_fail(error, BTRC_GPU_SURFACE_OUTDATED, "the GPU surface is not configured");
        return false;
    }
    wg_surface_release_frame(surface);
    if (surface->reconfigure && !wg_surface_apply(surface, error)) {
        return false;
    }
    WGPUSurfaceTexture current;
    WG_ZERO(current);
    wgpuSurfaceGetCurrentTexture(surface->surface, &current);
    bool usable = current.status == WGPUSurfaceGetCurrentTextureStatus_SuccessOptimal || current.status == WGPUSurfaceGetCurrentTextureStatus_SuccessSuboptimal;
    if (!usable || current.texture == NULL) {
        if (current.texture != NULL) {
            wgpuTextureRelease(current.texture);
        }
        switch (current.status) {
        case WGPUSurfaceGetCurrentTextureStatus_Timeout:
            wg_fail(error, BTRC_GPU_TIMEOUT, "the GPU surface had no frame ready");
            break;
        case WGPUSurfaceGetCurrentTextureStatus_Outdated:
            wg_fail(error, BTRC_GPU_SURFACE_OUTDATED, "the GPU surface changed; configure it again");
            break;
        case WGPUSurfaceGetCurrentTextureStatus_Lost:
            wg_fail(error, BTRC_GPU_SURFACE_LOST, "the GPU surface was lost");
            break;
        case WGPUSurfaceGetCurrentTextureStatus_DeviceLost:
            wg_fail(error, BTRC_GPU_DEVICE_LOST, "the GPU device was lost");
            break;
        case WGPUSurfaceGetCurrentTextureStatus_OutOfMemory:
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "the GPU surface has no memory for a frame");
            break;
        default:
            wg_fail(error, BTRC_GPU_SURFACE_LOST, "cannot acquire a GPU frame (%d)", (int)current.status);
            break;
        }
        return false;
    }
    surface->reconfigure = current.status == WGPUSurfaceGetCurrentTextureStatus_SuccessSuboptimal;
    BtrcGpuTexture* texture = &surface->frame;
    texture->texture = current.texture;
    WG_ZERO(texture->descriptor);
    texture->descriptor.dimension = BTRC_GPU_TEXTURE_2D;
    texture->descriptor.format = btrc_gpu_wgpu_format_from_native(surface->format);
    texture->descriptor.width = wgpuTextureGetWidth(current.texture);
    texture->descriptor.height = wgpuTextureGetHeight(current.texture);
    texture->descriptor.depthOrLayers = 1;
    texture->descriptor.mipLevels = 1;
    texture->descriptor.sampleCount = 1;
    texture->descriptor.usage = (uint32_t)BTRC_GPU_TEXTURE_RENDER_TARGET | (surface->configuration.readable ? (uint32_t)BTRC_GPU_TEXTURE_COPY_SOURCE : 0u);
    surface->acquired = true;
    frame->texture = texture;
    frame->width = texture->descriptor.width;
    frame->height = texture->descriptor.height;
    frame->format = texture->descriptor.format;
    frame->extendedRange = surface->format == WGPUTextureFormat_RGBA16Float || surface->format == WGPUTextureFormat_RGB10A2Unorm;
    return true;
}

static void wg_surface_discard(BtrcGpuSurface* surface) { wg_surface_release_frame(surface); }

static void wg_surface_destroy(BtrcGpuSurface* surface) {
    wg_surface_release_frame(surface);
    if (surface->configured) {
        wgpuSurfaceUnconfigure(surface->surface);
    }
    wgpuSurfaceRelease(surface->surface);
    free(surface);
}

/* ------------------------------------------------------------------ */
/* The table                                                           */
/* ------------------------------------------------------------------ */

static const BtrcGpuDriver wg_driver = {
    BTRC_GPU_DRIVER_ABI,
    BTRC_GPU_BACKEND_WEBGPU,
    "wgpu",
    wg_available,
    wg_device_open,
    wg_device_close,
    wg_device_info,
    wg_device_wait_idle,
    wg_buffer_create,
    wg_buffer_wrap_host,
    wg_buffer_destroy,
    wg_buffer_contents,
    wg_buffer_did_modify,
    wg_texture_create,
    wg_texture_destroy,
    wg_sampler_create,
    wg_sampler_destroy,
    wg_compute_pipeline_create,
    wg_render_pipeline_create,
    wg_pipeline_destroy,
    wg_batch_begin,
    wg_batch_discard,
    wg_batch_submit,
    wg_batch_dispatch,
    wg_batch_dispatch_indirect,
    wg_batch_copy_buffer,
    wg_batch_copy_texture,
    wg_batch_copy_buffer_to_texture,
    wg_batch_copy_texture_to_buffer,
    wg_batch_generate_mipmaps,
    wg_batch_render_begin,
    wg_batch_render_end,
    wg_batch_set_viewport,
    wg_batch_set_scissor,
    wg_batch_set_stencil_reference,
    wg_batch_set_vertex_buffer,
    wg_batch_set_index_buffer,
    wg_batch_draw,
    wg_batch_draw_indexed,
    wg_batch_draw_indirect,
    wg_batch_present,
    wg_fence_state,
    wg_fence_wait,
    wg_fence_destroy,
    wg_surface_create,
    wg_surface_configure,
    wg_surface_acquire,
    wg_surface_discard,
    wg_surface_destroy,
    NULL, /* blas_gemm: wgpu-native has no vendor GEMM */
};

const BtrcGpuDriver* btrc_gpu_wgpu_driver(void) { return &wg_driver; }

/* ------------------------------------------------------------------ */
/* Legacy interop (WgpuInterop.h); removed with the WGSL-string classes */
/* ------------------------------------------------------------------ */

BtrcGpuDevice* btrc_gpu_wgpu_device_open_on(WGPUInstance instance, WGPUSurface compatibleSurface, BtrcGpuError* error) {
    if (instance == NULL) {
        wg_fail(error, BTRC_GPU_INVALID_ARGUMENT, "a wgpu device needs an instance");
        return NULL;
    }
    wgpuInstanceAddRef(instance);
    if (compatibleSurface != NULL) {
        wgpuSurfaceAddRef(compatibleSurface);
    }
    BtrcGpuDevice* device = wg_open(instance, compatibleSurface, false, 0u, error);
    if (device == NULL) {
        return NULL;
    }
    return btrc_gpu_device_adopt(&wg_driver, device, error);
}

WGPUInstance btrc_gpu_wgpu_device_instance(BtrcGpuDevice* device) {
    BtrcGpuDevice* own = btrc_gpu_backend_device(device, BTRC_GPU_BACKEND_WEBGPU);
    if (own == NULL || own->instance == NULL) {
        return NULL;
    }
    wgpuInstanceAddRef(own->instance);
    return own->instance;
}

WGPUAdapter btrc_gpu_wgpu_device_adapter(BtrcGpuDevice* device) {
    BtrcGpuDevice* own = btrc_gpu_backend_device(device, BTRC_GPU_BACKEND_WEBGPU);
    if (own == NULL || own->adapter == NULL) {
        return NULL;
    }
    wgpuAdapterAddRef(own->adapter);
    return own->adapter;
}

WGPUDevice btrc_gpu_wgpu_device_handle(BtrcGpuDevice* device) {
    BtrcGpuDevice* own = btrc_gpu_backend_device(device, BTRC_GPU_BACKEND_WEBGPU);
    if (own == NULL || own->device == NULL) {
        return NULL;
    }
    wgpuDeviceAddRef(own->device);
    return own->device;
}

WGPUQueue btrc_gpu_wgpu_device_queue(BtrcGpuDevice* device) {
    BtrcGpuDevice* own = btrc_gpu_backend_device(device, BTRC_GPU_BACKEND_WEBGPU);
    if (own == NULL || own->queue == NULL) {
        return NULL;
    }
    wgpuQueueAddRef(own->queue);
    return own->queue;
}

BtrcGpuSurface* btrc_gpu_wgpu_surface_adopt(BtrcGpuDevice* device, WGPUSurface surface, BtrcGpuError* error) {
    BtrcGpuDevice* own = btrc_gpu_backend_device(device, BTRC_GPU_BACKEND_WEBGPU);
    if (own == NULL || surface == NULL) {
        wg_fail(error, BTRC_GPU_INVALID_ARGUMENT, "a wgpu surface needs a wgpu device and a surface");
        return NULL;
    }
    wgpuSurfaceAddRef(surface);
    BtrcGpuSurface* wrapped = wg_surface_wrap(own, surface, error);
    if (wrapped == NULL) {
        return NULL;
    }
    return btrc_gpu_surface_adopt(device, wrapped, error);
}

WGPUBuffer btrc_gpu_wgpu_buffer(BtrcGpuBuffer* buffer) {
    BtrcGpuBuffer* own = btrc_gpu_backend_buffer(buffer, BTRC_GPU_BACKEND_WEBGPU);
    return own == NULL ? NULL : own->buffer;
}

WGPUTexture btrc_gpu_wgpu_texture(BtrcGpuTexture* texture) {
    BtrcGpuTexture* own = btrc_gpu_backend_texture(texture, BTRC_GPU_BACKEND_WEBGPU);
    return own == NULL ? NULL : own->texture;
}

WGPUTextureView btrc_gpu_wgpu_texture_view(BtrcGpuTexture* texture) {
    BtrcGpuTexture* own = btrc_gpu_backend_texture(texture, BTRC_GPU_BACKEND_WEBGPU);
    return own == NULL || own->texture == NULL ? NULL : wg_texture_whole_view(own, false);
}

WGPUTextureView btrc_gpu_wgpu_texture_layer_view(BtrcGpuTexture* texture, uint32_t layer) {
    BtrcGpuTexture* own = btrc_gpu_backend_texture(texture, BTRC_GPU_BACKEND_WEBGPU);
    return own == NULL || own->texture == NULL ? NULL : wg_texture_attachment_view(own, layer, 0);
}

WGPUSampler btrc_gpu_wgpu_sampler(BtrcGpuSampler* sampler) {
    BtrcGpuSampler* own = btrc_gpu_backend_sampler(sampler, BTRC_GPU_BACKEND_WEBGPU);
    return own == NULL ? NULL : own->sampler;
}

WGPUCommandEncoder btrc_gpu_wgpu_batch_encoder(BtrcGpuBatch* batch) {
    BtrcGpuBatch* own = btrc_gpu_backend_batch(batch, BTRC_GPU_BACKEND_WEBGPU);
    if (own == NULL || own->encoder == NULL || own->renderPass != NULL) {
        return NULL;
    }
    wg_batch_end_compute(own);
    return own->encoder;
}

WGPURenderPassEncoder btrc_gpu_wgpu_batch_render_pass(BtrcGpuBatch* batch) {
    BtrcGpuBatch* own = btrc_gpu_backend_batch(batch, BTRC_GPU_BACKEND_WEBGPU);
    return own == NULL ? NULL : own->renderPass;
}
