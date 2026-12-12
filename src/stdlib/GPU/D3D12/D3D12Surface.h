/* Surfaces of the Direct3D 12 backend: flip-model DXGI swapchains.
 *
 * Private to D3D12Driver.c, which includes it after D3D12Batch.h. Two
 * sources make a surface:
 *
 *   WIN32        `second` is the HWND; the swapchain comes from
 *                CreateSwapChainForHwnd.
 *   COMPOSITION  `first` is a BtrcGpuCompositionTarget; the swapchain comes
 *                from CreateSwapChainForComposition and is handed to the
 *                target's `attach` whenever it is made or resized, and NULL
 *                when the surface goes.
 *
 * Every swapchain is FLIP_DISCARD with three buffers and a frame-latency
 * waitable object. `surface_acquire` waits on that object (at most one
 * second, then BTRC_GPU_TIMEOUT) and takes the buffer
 * GetCurrentBackBufferIndex names; an acquired frame that is discarded stays
 * acquired, so the next acquire returns it without waiting again. The batch
 * that presents a frame calls Present on the queue right after its command
 * list.
 *
 * Color spaces map to DXGI's: DEFAULT and SRGB to G22_NONE_P709 on an 8-bit
 * buffer, EXTENDED_LINEAR_FLOAT16 (and DEFAULT with extendedRange) to
 * G10_NONE_P709 on RGBA16F, REC2020 to G22_NONE_P2020 on RGB10A2. DXGI names
 * no Display P3 space, so DISPLAY_P3 is refused.
 */

/* How long an acquire waits for the swapchain to accept another frame. */
#define BDX_ACQUIRE_TIMEOUT_MS 1000u

struct BtrcGpuSurface {
    BtrcGpuDevice* device;
    uint32_t kind;
    HWND window;
    const BtrcGpuCompositionTarget* target;
    IDXGISwapChain3* swapChain;
    HANDLE waitable;
    UINT flags;
    BtrcGpuTexture* buffers[BDX_SWAPCHAIN_BUFFERS];
    uint32_t width;
    uint32_t height;
    uint32_t format; /* BtrcGpuFormat of the views */
    uint32_t colorSpace;
    bool extended;
    uint32_t presentMode;
    uint32_t current;
    bool holding;  /* a frame is acquired and not yet presented */
    bool outdated; /* configure again before the next acquire */
    uint64_t lastPresentNs;
};

static BtrcGpuSurface* bdx_surface_create(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error) {
    if (source->kind == BTRC_GPU_SURFACE_WIN32) {
        HWND window = (HWND)source->second;
        if (!bdx_is_window(window)) {
            bdx_fail(error, BTRC_GPU_SURFACE_LOST, "Direct3D 12: the surface's HWND is not a window");
            return NULL;
        }
    } else if (source->kind == BTRC_GPU_SURFACE_COMPOSITION) {
        const BtrcGpuCompositionTarget* target = source->first;
        if (target == NULL || target->attach == NULL) {
            bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: a composition surface needs a target with an attach function");
            return NULL;
        }
    } else {
        bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: surface kind %u is not a Windows surface", (unsigned)source->kind);
        return NULL;
    }
    BtrcGpuSurface* surface = calloc(1, sizeof *surface);
    if (surface == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a surface");
        return NULL;
    }
    surface->device = device;
    surface->kind = source->kind;
    if (source->kind == BTRC_GPU_SURFACE_WIN32) {
        surface->window = (HWND)source->second;
    } else {
        surface->target = source->first;
    }
    /* Tearing (immediate presents) is for windows only. */
    surface->flags = DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
    if (device->tearing && surface->window != NULL) { surface->flags |= DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING; }
    return surface;
}

/* Drops the buffers' textures; ResizeBuffers needs every reference gone. */
static void bdx_surface_release_buffers(BtrcGpuSurface* surface) {
    for (uint32_t index = 0; index < BDX_SWAPCHAIN_BUFFERS; index++) {
        if (surface->buffers[index] != NULL) {
            bdx_texture_destroy(surface->buffers[index]);
            surface->buffers[index] = NULL;
        }
    }
    surface->holding = false;
}

/* Waits for the queue to drain and retires every batch, so no command list
 * still uses a buffer of the swapchain. */
static void bdx_surface_idle(BtrcGpuSurface* surface) {
    BtrcGpuDevice* device = surface->device;
    bdx_wait_value(device, atomic_load(&device->submitted), UINT64_MAX, NULL);
    bdx_collect(device);
}

/* The swapchain buffer format and DXGI color space for a configuration. */
static bool bdx_surface_choose(const BtrcGpuSurfaceConfiguration* configuration, uint32_t* format, DXGI_COLOR_SPACE_TYPE* space, bool* extended, BtrcGpuError* error) {
    *extended = false;
    *space = DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709;
    uint32_t wanted = configuration->format;
    switch (configuration->colorSpace) {
        case BTRC_GPU_COLOR_SPACE_DEFAULT:
        case BTRC_GPU_COLOR_SPACE_SRGB:
            if (configuration->colorSpace == BTRC_GPU_COLOR_SPACE_DEFAULT && (configuration->extendedRange || wanted == BTRC_GPU_FORMAT_RGBA16_FLOAT)) {
                *format = BTRC_GPU_FORMAT_RGBA16_FLOAT;
                *space = DXGI_COLOR_SPACE_RGB_FULL_G10_NONE_P709;
                *extended = true;
                return true;
            }
            switch (wanted) {
                case BTRC_GPU_FORMAT_BGRA8_UNORM:
                case BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB:
                case BTRC_GPU_FORMAT_RGBA8_UNORM:
                case BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB: *format = wanted; return true;
                case BTRC_GPU_FORMAT_UNDEFINED: *format = BTRC_GPU_FORMAT_BGRA8_UNORM; return true;
                default: break;
            }
            break;
        case BTRC_GPU_COLOR_SPACE_REC2020:
            if (wanted == BTRC_GPU_FORMAT_UNDEFINED || wanted == BTRC_GPU_FORMAT_RGB10A2_UNORM) {
                *format = BTRC_GPU_FORMAT_RGB10A2_UNORM;
                *space = DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P2020;
                return true;
            }
            break;
        case BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16:
            if (wanted == BTRC_GPU_FORMAT_UNDEFINED || wanted == BTRC_GPU_FORMAT_RGBA16_FLOAT) {
                *format = BTRC_GPU_FORMAT_RGBA16_FLOAT;
                *space = DXGI_COLOR_SPACE_RGB_FULL_G10_NONE_P709;
                *extended = true;
                return true;
            }
            break;
        case BTRC_GPU_COLOR_SPACE_DISPLAY_P3:
            bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: DXGI has no Display P3 swapchain color space");
            return false;
        default: break;
    }
    bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: a swapchain does not present format %u in color space %u", (unsigned)wanted, (unsigned)configuration->colorSpace);
    return false;
}

/* Flip-model buffers have no sRGB formats; an sRGB frame renders through an
 * sRGB view of a UNORM buffer. */
static DXGI_FORMAT bdx_swapchain_format(uint32_t format) {
    if (format == BTRC_GPU_FORMAT_BGRA8_UNORM_SRGB) { return DXGI_FORMAT_B8G8R8A8_UNORM; }
    if (format == BTRC_GPU_FORMAT_RGBA8_UNORM_SRGB) { return DXGI_FORMAT_R8G8B8A8_UNORM; }
    return bdx_format(format)->typed;
}

/* Creates the swapchain the surface's source asks for. */
static bool bdx_surface_make(BtrcGpuSurface* surface, DXGI_FORMAT format, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    DXGI_SWAP_CHAIN_DESC1 desc;
    memset(&desc, 0, sizeof desc);
    desc.Width = surface->width;
    desc.Height = surface->height;
    desc.Format = format;
    desc.Stereo = FALSE;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = BDX_SWAPCHAIN_BUFFERS;
    desc.Scaling = DXGI_SCALING_STRETCH;
    desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
    desc.Flags = surface->flags;
    IDXGISwapChain1* created = NULL;
    HRESULT result;
    const char* what;
    if (surface->window != NULL) {
        what = "IDXGIFactory2::CreateSwapChainForHwnd";
        result = IDXGIFactory4_CreateSwapChainForHwnd(device->factory, (IUnknown*)(void*)device->queue, surface->window, &desc, NULL, NULL, &created);
    } else {
        what = "IDXGIFactory2::CreateSwapChainForComposition";
        result = IDXGIFactory4_CreateSwapChainForComposition(device->factory, (IUnknown*)(void*)device->queue, &desc, NULL, &created);
    }
    if (!bdx_check(device, result, what, error)) { return false; }
    result = IDXGISwapChain1_QueryInterface(created, &bdx_IID_IDXGISwapChain3, (void**)&surface->swapChain);
    IDXGISwapChain1_Release(created);
    if (!bdx_check(device, result, "IDXGISwapChain1::QueryInterface (IDXGISwapChain3)", error)) {
        surface->swapChain = NULL;
        return false;
    }
    /* Alt+Enter would switch a window to exclusive fullscreen behind the
     * application's back. */
    if (surface->window != NULL) { IDXGIFactory4_MakeWindowAssociation(device->factory, surface->window, DXGI_MWA_NO_ALT_ENTER); }
    IDXGISwapChain3_SetMaximumFrameLatency(surface->swapChain, 2);
    surface->waitable = IDXGISwapChain3_GetFrameLatencyWaitableObject(surface->swapChain);
    return true;
}

/* Wraps the swapchain's buffers as borrowed textures. */
static bool bdx_surface_wrap(BtrcGpuSurface* surface, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    for (uint32_t index = 0; index < BDX_SWAPCHAIN_BUFFERS; index++) {
        BtrcGpuTexture* texture = calloc(1, sizeof *texture);
        if (texture == NULL) {
            bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory wrapping a swapchain buffer");
            return false;
        }
        texture->object.kind = BDX_KIND_TEXTURE;
        texture->device = device;
        texture->surface = surface;
        texture->descriptor = (BtrcGpuTextureDescriptor){
            .dimension = BTRC_GPU_TEXTURE_2D,
            .format = surface->format,
            .width = surface->width,
            .height = surface->height,
            .depthOrLayers = 1,
            .mipLevels = 1,
            .sampleCount = 1,
            .usage = BTRC_GPU_TEXTURE_RENDER_TARGET | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION,
        };
        texture->format = bdx_format(surface->format);
        texture->resourceFormat = bdx_swapchain_format(surface->format);
        texture->mips = 1;
        texture->layers = 1;
        texture->planes = 1;
        HRESULT result = IDXGISwapChain3_GetBuffer(surface->swapChain, index, &bdx_IID_ID3D12Resource, (void**)&texture->resource);
        if (!bdx_check(device, result, "IDXGISwapChain::GetBuffer", error) || !bdx_texture_finish(texture, error)) {
            bdx_texture_free(texture);
            return false;
        }
        /* Buffers start in PRESENT, which is COMMON: the tracks' zero. */
        surface->buffers[index] = texture;
    }
    return true;
}

static void bdx_surface_attach(BtrcGpuSurface* surface) {
    if (surface->target == NULL) { return; }
    surface->target->attach(surface->target->context, surface->swapChain, surface->width, surface->height);
}

static bool bdx_surface_configure(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    uint32_t format = BTRC_GPU_FORMAT_UNDEFINED;
    DXGI_COLOR_SPACE_TYPE space = DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709;
    bool extended = false;
    if (!bdx_surface_choose(configuration, &format, &space, &extended, error)) { return false; }
    if (configuration->transparent) {
        bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: the surface composites opaque frames only");
        return false;
    }
    if (configuration->width == 0 || configuration->height == 0) {
        bdx_fail(error, BTRC_GPU_SURFACE_OUTDATED, "Direct3D 12: the surface has no area to present to");
        return false;
    }
    if (surface->window != NULL && !bdx_is_window(surface->window)) {
        bdx_fail(error, BTRC_GPU_SURFACE_LOST, "Direct3D 12: the surface's window is gone");
        return false;
    }
    bdx_surface_idle(surface);
    bdx_surface_release_buffers(surface);
    surface->outdated = true;
    surface->width = configuration->width;
    surface->height = configuration->height;
    DXGI_FORMAT bufferFormat = bdx_swapchain_format(format);
    if (surface->swapChain != NULL) {
        HRESULT result = IDXGISwapChain3_ResizeBuffers(surface->swapChain, BDX_SWAPCHAIN_BUFFERS, surface->width, surface->height, bufferFormat, surface->flags);
        if (!bdx_check(device, result, "IDXGISwapChain::ResizeBuffers", error)) { return false; }
    } else if (!bdx_surface_make(surface, bufferFormat, error)) {
        return false;
    }
    UINT support = 0;
    HRESULT result = IDXGISwapChain3_CheckColorSpaceSupport(surface->swapChain, space, &support);
    if (FAILED(result) || (support & DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_PRESENT) == 0) {
        bool basic = space == DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709;
        if (!basic) {
            bdx_fail(error, BTRC_GPU_UNSUPPORTED, "Direct3D 12: the swapchain does not present color space %u (IDXGISwapChain3::CheckColorSpaceSupport)", (unsigned)configuration->colorSpace);
            return false;
        }
    } else if (!bdx_check(device, IDXGISwapChain3_SetColorSpace1(surface->swapChain, space), "IDXGISwapChain3::SetColorSpace1", error)) {
        return false;
    }
    surface->format = format;
    surface->colorSpace = configuration->colorSpace;
    surface->extended = extended;
    surface->presentMode = configuration->presentMode;
    if (!bdx_surface_wrap(surface, error)) {
        bdx_surface_release_buffers(surface);
        return false;
    }
    surface->outdated = false;
    bdx_surface_attach(surface);
    return true;
}

static bool bdx_surface_acquire(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    if (surface->swapChain == NULL || surface->outdated) {
        btrcGpuTelemetryEmitAcquire(0ull, true);
        btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SURFACE_OUTDATED);
        bdx_fail(error, BTRC_GPU_SURFACE_OUTDATED, "Direct3D 12: the surface must be configured again");
        return false;
    }
    if (atomic_load(&device->lost)) {
        bdx_lost(device, error);
        return false;
    }
    if (!surface->holding) {
        bool telemetry = btrcGpuTelemetryIsActive();
        uint64_t start = telemetry ? bdx_now_ns() : 0u;
        DWORD waited = surface->waitable != NULL ? WaitForSingleObjectEx(surface->waitable, BDX_ACQUIRE_TIMEOUT_MS, FALSE) : WAIT_OBJECT_0;
        uint64_t waitNs = telemetry ? bdx_now_ns() - start : 0u;
        if (waited == WAIT_TIMEOUT) {
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            bdx_fail(error, BTRC_GPU_SURFACE_RETRY, "Direct3D 12: the swapchain took no new frame within %u ms", BDX_ACQUIRE_TIMEOUT_MS);
            return false;
        }
        if (waited != WAIT_OBJECT_0) {
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            bdx_fail(error, BTRC_GPU_INTERNAL, "Direct3D 12: waiting for the frame-latency object failed (error %lu)", (unsigned long)GetLastError());
            return false;
        }
        btrcGpuTelemetryEmitAcquire(waitNs, false);
        surface->current = IDXGISwapChain3_GetCurrentBackBufferIndex(surface->swapChain) % BDX_SWAPCHAIN_BUFFERS;
        surface->holding = true;
    }
    frame->texture = surface->buffers[surface->current];
    frame->width = surface->width;
    frame->height = surface->height;
    frame->format = surface->format;
    frame->extendedRange = surface->extended;
    frame->colorSpace = surface->colorSpace;
    return true;
}

/* The acquired frame stays acquired: its latency slot was already taken. */
static void bdx_surface_discard(BtrcGpuSurface* surface) { (void)surface; }

static bool bdx_batch_present(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error) {
    if (!surface->holding || surface->buffers[surface->current] == NULL) {
        bdx_fail(error, BTRC_GPU_SURFACE_OUTDATED, "Direct3D 12: the surface holds no acquired frame to present");
        return false;
    }
    BtrcGpuTexture* texture = surface->buffers[surface->current];
    if (!bdx_reference(batch, &texture->object, error)) { return false; }
    BdxCommand* command = bdx_command(batch, BDX_OP_PRESENT, error);
    if (command == NULL) { return false; }
    command->u.present.surface = surface;
    command->u.present.texture = texture;
    return true;
}

/* Presents the acquired frame; called by batch_submit right after the
 * command list that drew it. */
static void bdx_surface_presented(BtrcGpuSurface* surface) {
    if (surface->swapChain == NULL) { return; }
    bool immediate = surface->presentMode == BTRC_GPU_PRESENT_IMMEDIATE;
    UINT flags = immediate && (surface->flags & DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING) != 0 ? DXGI_PRESENT_ALLOW_TEARING : 0u;
    HRESULT result = IDXGISwapChain3_Present(surface->swapChain, immediate ? 0u : 1u, flags);
    surface->holding = false;
    if (bdx_removed(result)) {
        atomic_store(&surface->device->lost, true);
        btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_DEVICE_LOST);
        return;
    }
    if (FAILED(result)) {
        surface->outdated = true;
        btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SURFACE_OUTDATED);
        return;
    }
    if (btrcGpuTelemetryIsActive()) {
        uint64_t now = bdx_now_ns();
        uint64_t interval = surface->lastPresentNs != 0u && now >= surface->lastPresentNs ? now - surface->lastPresentNs : 0u;
        surface->lastPresentNs = now;
        btrcGpuTelemetryEmitPresent(now, interval);
    } else {
        surface->lastPresentNs = 0u;
    }
}

static void bdx_surface_destroy(BtrcGpuSurface* surface) {
    if (surface == NULL) { return; }
    bdx_surface_idle(surface);
    bdx_surface_release_buffers(surface);
    if (surface->target != NULL && surface->swapChain != NULL) { surface->target->attach(surface->target->context, NULL, 0, 0); }
    if (surface->waitable != NULL) { CloseHandle(surface->waitable); }
    if (surface->swapChain != NULL) { IDXGISwapChain3_Release(surface->swapChain); }
    free(surface);
}

/* The output the surface shows on: the swapchain's, else the one holding
 * most of the window. NULL when neither is known. */
static IDXGIOutput* bdx_surface_output(BtrcGpuSurface* surface) {
    IDXGIOutput* output = NULL;
    if (surface->swapChain != NULL && SUCCEEDED(IDXGISwapChain3_GetContainingOutput(surface->swapChain, &output)) && output != NULL) { return output; }
    if (surface->window == NULL || bdx.MonitorFromWindow == NULL) { return NULL; }
    HMONITOR monitor = bdx.MonitorFromWindow(surface->window, MONITOR_DEFAULTTONEAREST);
    for (UINT index = 0;; index++) {
        if (IDXGIAdapter1_EnumOutputs(surface->device->adapter, index, &output) != S_OK || output == NULL) { return NULL; }
        DXGI_OUTPUT_DESC desc;
        if (SUCCEEDED(IDXGIOutput_GetDesc(output, &desc)) && desc.Monitor == monitor) { return output; }
        IDXGIOutput_Release(output);
    }
}

/* DEFAULT and SRGB always; extended linear when the display runs HDR, and
 * BT.2020 when the swapchain also says it presents that space. */
static bool bdx_surface_capabilities(BtrcGpuSurface* surface, BtrcGpuSurfaceCapabilities* capabilities, BtrcGpuError* error) {
    (void)error;
    capabilities->colorSpaces = (1u << BTRC_GPU_COLOR_SPACE_DEFAULT) | (1u << BTRC_GPU_COLOR_SPACE_SRGB);
    /* Its swap chains present opaque frames: no premultiplied alpha yet. */
    capabilities->transparent = 0u;
    IDXGIOutput* output = bdx_surface_output(surface);
    if (output == NULL) { return true; }
    IDXGIOutput6* output6 = NULL;
    bool hdr = false;
    if (SUCCEEDED(IDXGIOutput_QueryInterface(output, &bdx_IID_IDXGIOutput6, (void**)&output6)) && output6 != NULL) {
        DXGI_OUTPUT_DESC1 desc;
        if (SUCCEEDED(IDXGIOutput6_GetDesc1(output6, &desc))) { hdr = desc.ColorSpace == DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020; }
        IDXGIOutput6_Release(output6);
    }
    IDXGIOutput_Release(output);
    if (!hdr) { return true; }
    capabilities->colorSpaces |= 1u << BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16;
    UINT support = 0;
    if (surface->swapChain != NULL && SUCCEEDED(IDXGISwapChain3_CheckColorSpaceSupport(surface->swapChain, DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P2020, &support)) && (support & DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_PRESENT) != 0) {
        capabilities->colorSpaces |= 1u << BTRC_GPU_COLOR_SPACE_REC2020;
    }
    return true;
}
