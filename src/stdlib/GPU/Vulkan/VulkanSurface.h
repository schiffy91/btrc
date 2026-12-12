/* Surfaces of the btrc Vulkan backend: a VkSurfaceKHR over a window system
 * object and the swapchain presented to it.
 *
 * Private to VulkanDriver.c, which includes this file once after
 * VulkanBatch.h. The window system handles are borrowed from the
 * BtrcGpuSurfaceSource the UI layer filled (docs/design/gpu-native.md,
 * section 5.7): Wayland on Linux, an ANativeWindow on Android, an HWND on
 * Windows. Every function here runs on the UI thread.
 *
 * Frames. `surface_acquire` hands out one swapchain image as a borrowed
 * texture. Vulkan cannot give an acquired image back, so a discarded frame
 * stays held and the next acquire returns the same image. The submission
 * that first touches an acquired image waits for it; the submission that
 * presents signals a second semaphore the present waits on.
 *
 * Color spaces. A configuration that names a BtrcGpuColorSpace gets a
 * swapchain in exactly that space or fails with BTRC_GPU_UNSUPPORTED; the
 * choice is `bvk_surface_pick` in VulkanSurfaceFormat.h, over the
 * VkSurfaceFormatKHR list the surface reports now. A configuration with
 * BTRC_GPU_COLOR_SPACE_DEFAULT keeps the choice of `bvk_surface_format`.
 */
#ifndef BTRC_GPU_VULKAN_SURFACE_H
#define BTRC_GPU_VULKAN_SURFACE_H

#include "VulkanSurfaceFormat.h"

/* Destroys the swapchain's image records and semaphore rings. The device
 * is idle first, so no submitted work still uses them. */
static void bvk_surface_release_swapchain(BtrcGpuSurface* surface) {
    BtrcGpuDevice* device = surface->device;
    if (device != NULL && device->device != VK_NULL_HANDLE && device->vk.DeviceWaitIdle != NULL) {
        device->vk.DeviceWaitIdle(device->device);
    }
    if (device != NULL) { bvk_collect(device); }
    for (uint32_t index = 0; index < surface->imageCount; index++) {
        BtrcGpuTexture* texture = surface->images[index];
        if (texture == NULL) { continue; }
        if (texture->object.uses == 0) {
            bvk_texture_free(texture);
        } else {
            texture->object.destroyed = true;
        }
    }
    free(surface->images);
    surface->images = NULL;
    surface->imageCount = 0;
    if (device != NULL && device->vk.DestroySemaphore != NULL) {
        if (surface->semaphoreCount > 0u) {
            for (uint32_t index = 0; index < surface->semaphoreCount; index++) {
                if (surface->acquiredSemaphores != NULL && surface->acquiredSemaphores[index] != VK_NULL_HANDLE) {
                    device->vk.DestroySemaphore(device->device, surface->acquiredSemaphores[index], NULL);
                }
                if (surface->renderedSemaphores != NULL && surface->renderedSemaphores[index] != VK_NULL_HANDLE) {
                    device->vk.DestroySemaphore(device->device, surface->renderedSemaphores[index], NULL);
                }
            }
        } else {
            if (surface->acquired != VK_NULL_HANDLE) { device->vk.DestroySemaphore(device->device, surface->acquired, NULL); }
            if (surface->rendered != VK_NULL_HANDLE) { device->vk.DestroySemaphore(device->device, surface->rendered, NULL); }
        }
    }
    free(surface->acquiredSemaphores);
    free(surface->renderedSemaphores);
    free(surface->acquireValues);
    surface->acquiredSemaphores = NULL;
    surface->renderedSemaphores = NULL;
    surface->acquireValues = NULL;
    surface->semaphoreCount = 0;
    surface->acquireCursor = 0;
    surface->acquiredSlot = 0;
    surface->acquired = VK_NULL_HANDLE;
    surface->rendered = VK_NULL_HANDLE;
    surface->holding = false;
    surface->waitPending = false;
    surface->outdated = true;
    surface->lastPresentNs = 0ull;
}

static void bvk_surface_destroy(BtrcGpuSurface* surface) {
    if (surface == NULL) { return; }
    BtrcGpuDevice* device = surface->device;
    bvk_surface_release_swapchain(surface);
    if (surface->swapchain != VK_NULL_HANDLE) { device->vk.DestroySwapchainKHR(device->device, surface->swapchain, NULL); }
    if (surface->surface != VK_NULL_HANDLE) { bvk.DestroySurfaceKHR(bvk.instance, surface->surface, NULL); }
    free(surface);
}

static BtrcGpuSurface* bvk_surface_create(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error) {
    if (!device->swapchains || device->vk.CreateSwapchainKHR == NULL) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' cannot present", device->info.name);
        return NULL;
    }
    BtrcGpuSurface* surface = calloc(1, sizeof *surface);
    if (surface == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a surface");
        return NULL;
    }
    surface->device = device;
    if (!bvk_create_window_surface(source, &surface->surface, error)) {
        free(surface);
        return NULL;
    }
    VkBool32 presents = VK_FALSE;
    VkResult result = bvk.GetPhysicalDeviceSurfaceSupportKHR(device->physical, device->queueFamily, surface->surface, &presents);
    if (result != VK_SUCCESS || presents != VK_TRUE) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: device '%s' cannot present to this surface", device->info.name);
        bvk.DestroySurfaceKHR(bvk.instance, surface->surface, NULL);
        free(surface);
        return NULL;
    }
    return surface;
}

/* The surface's formats, every one of them: with VK_EXT_swapchain_colorspace
 * a surface lists each format once per color space. The caller frees the
 * list. */
static bool bvk_surface_formats(BtrcGpuSurface* surface, VkSurfaceFormatKHR** formats, uint32_t* count, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    *formats = NULL;
    *count = 0;
    VkResult result = bvk.GetPhysicalDeviceSurfaceFormatsKHR(device->physical, surface->surface, count, NULL);
    if (result == VK_SUCCESS && *count == 0) { result = VK_ERROR_FORMAT_NOT_SUPPORTED; }
    if (!bvk_check(device, result, "counting the surface's formats", error)) { return false; }
    *formats = calloc(*count, sizeof **formats);
    if (*formats == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory listing a surface's formats");
        return false;
    }
    result = bvk.GetPhysicalDeviceSurfaceFormatsKHR(device->physical, surface->surface, count, *formats);
    /* The list shrank or grew between the two calls; what was read stands. */
    if (result == VK_INCOMPLETE) { result = VK_SUCCESS; }
    if (result == VK_SUCCESS && *count == 0) { result = VK_ERROR_FORMAT_NOT_SUPPORTED; }
    if (!bvk_check(device, result, "listing the surface's formats", error)) {
        free(*formats);
        *formats = NULL;
        return false;
    }
    return true;
}

/* How a swapchain composites transparent frames, or 0 when it cannot.
 * Premultiplied alpha where the surface offers it, as Wayland's do. Android
 * offers only INHERIT, which leaves composition to the window system: a
 * SurfaceView whose format has alpha is blended premultiplied. A Win32
 * surface usually offers OPAQUE alone. */
static VkCompositeAlphaFlagBitsKHR bvk_transparent_alpha(VkCompositeAlphaFlagsKHR supported) {
    if ((supported & (VkCompositeAlphaFlagsKHR)VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR) != 0) { return VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR; }
#if defined(__ANDROID__)
    if ((supported & (VkCompositeAlphaFlagsKHR)VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR) != 0) { return VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR; }
#endif
    return (VkCompositeAlphaFlagBitsKHR)0;
}

/* The color spaces `surface_configure` accepts on the display the surface is
 * on now. The front adds DEFAULT and SRGB. */
static bool bvk_surface_capabilities(BtrcGpuSurface* surface, BtrcGpuSurfaceCapabilities* capabilities, BtrcGpuError* error) {
    VkSurfaceFormatKHR* formats = NULL;
    uint32_t count = 0;
    if (!bvk_surface_formats(surface, &formats, &count, error)) { return false; }
    capabilities->colorSpaces = bvk_surface_spaces(formats, count, bvk.extendedColorSpace);
    free(formats);
    VkSurfaceCapabilitiesKHR surfaceCapabilities;
    VkResult result = bvk.GetPhysicalDeviceSurfaceCapabilitiesKHR(surface->device->physical, surface->surface, &surfaceCapabilities);
    if (!bvk_check(surface->device, result, "querying the surface", error)) { return false; }
    capabilities->transparent = bvk_transparent_alpha(surfaceCapabilities.supportedCompositeAlpha) != 0 ? 1u : 0u;
    return true;
}

/* How many formats a surface configured without a color space chooses among:
 * the size of the list this driver read before color spaces existed. */
#define BVK_LEGACY_FORMATS 64u

/* Chooses the swapchain format of a configuration that names no color
 * space: the configured one when the surface has it, a 16-bit float
 * extended-range format when that was asked for, else an 8-bit unorm
 * format. */
static VkSurfaceFormatKHR bvk_surface_format(const VkSurfaceFormatKHR* formats, uint32_t count, const BtrcGpuSurfaceConfiguration* configuration, bool* extended) {
    *extended = false;
    if (configuration->extendedRange && bvk.extendedColorSpace) {
        for (uint32_t index = 0; index < count; index++) {
            if (formats[index].format == VK_FORMAT_R16G16B16A16_SFLOAT && formats[index].colorSpace == VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT) {
                *extended = true;
                return formats[index];
            }
        }
    }
    VkFormat wanted = bvk_format(configuration->format)->format;
    for (uint32_t index = 0; index < count && wanted != VK_FORMAT_UNDEFINED; index++) {
        if (formats[index].format == wanted && formats[index].colorSpace == VK_COLOR_SPACE_SRGB_NONLINEAR_KHR) { return formats[index]; }
    }
    const VkFormat preferred[] = {VK_FORMAT_B8G8R8A8_UNORM, VK_FORMAT_R8G8B8A8_UNORM};
    for (uint32_t choice = 0; choice < 2; choice++) {
        for (uint32_t index = 0; index < count; index++) {
            if (formats[index].format == preferred[choice] && formats[index].colorSpace == VK_COLOR_SPACE_SRGB_NONLINEAR_KHR) { return formats[index]; }
        }
    }
    for (uint32_t index = 0; index < count; index++) {
        if (bvk_format_of(formats[index].format) != BTRC_GPU_FORMAT_UNDEFINED) { return formats[index]; }
    }
    return formats[0];
}

static VkPresentModeKHR bvk_present_mode(const VkPresentModeKHR* modes, uint32_t count, uint32_t wanted) {
    if (wanted == BTRC_GPU_PRESENT_IMMEDIATE) {
        const VkPresentModeKHR preferred[] = {VK_PRESENT_MODE_IMMEDIATE_KHR, VK_PRESENT_MODE_MAILBOX_KHR};
        for (uint32_t choice = 0; choice < 2; choice++) {
            for (uint32_t index = 0; index < count; index++) {
                if (modes[index] == preferred[choice]) { return preferred[choice]; }
            }
        }
    }
    return VK_PRESENT_MODE_FIFO_KHR; /* every surface has it */
}

static uint32_t bvk_clamp(uint32_t value, uint32_t low, uint32_t high) {
    if (value < low) { return low; }
    return value > high ? high : value;
}

static bool bvk_surface_configure(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    bvk_surface_release_swapchain(surface);

    VkSurfaceCapabilitiesKHR capabilities;
    VkSurfaceFormatKHR* formats = NULL;
    VkPresentModeKHR modes[16];
    uint32_t formatCount = 0;
    uint32_t modeCount = 16;
    VkResult result = bvk.GetPhysicalDeviceSurfaceCapabilitiesKHR(device->physical, surface->surface, &capabilities);
    if (result == VK_SUCCESS) { result = bvk.GetPhysicalDeviceSurfacePresentModesKHR(device->physical, surface->surface, &modeCount, modes); }
    if (result == VK_INCOMPLETE) { result = VK_SUCCESS; }
    if (!bvk_check(device, result, "querying the surface", error)) { return false; }
    if (!bvk_surface_formats(surface, &formats, &formatCount, error)) { return false; }

    bool extended = false;
    VkSurfaceFormatKHR format;
    uint32_t legacyCount = formatCount < BVK_LEGACY_FORMATS ? formatCount : BVK_LEGACY_FORMATS;
    if (configuration->colorSpace == BTRC_GPU_COLOR_SPACE_DEFAULT) {
        format = bvk_surface_format(formats, legacyCount, configuration, &extended);
    } else if (bvk_surface_pick(formats, formatCount, configuration->colorSpace, bvk_format(configuration->format)->format, bvk.extendedColorSpace, &format)) {
        extended = format.colorSpace == VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT;
    } else if (configuration->colorSpace == BTRC_GPU_COLOR_SPACE_SRGB && configuration->format == BTRC_GPU_FORMAT_UNDEFINED) {
        /* sRGB is presentable wherever a surface is: one that lists none of
         * the usual sRGB formats gets what it got before color spaces. */
        format = bvk_surface_format(formats, legacyCount, configuration, &extended);
    } else {
        free(formats);
        if (configuration->colorSpace == BTRC_GPU_COLOR_SPACE_REC2020) {
            /* See bvk_color_space: Vulkan names no such swapchain. */
            bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: no swapchain color space has BT.2020 primaries with the sRGB transfer function");
        } else if (configuration->format != BTRC_GPU_FORMAT_UNDEFINED) {
            bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: the surface does not present format %u in color space %u", (unsigned)configuration->format, (unsigned)configuration->colorSpace);
        } else {
            bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: the surface does not present color space %u", (unsigned)configuration->colorSpace);
        }
        return false;
    }
    free(formats);
    if (bvk_format_of(format.format) == BTRC_GPU_FORMAT_UNDEFINED) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: the surface offers no format this driver names");
        return false;
    }
    VkExtent2D extent = capabilities.currentExtent;
    if (extent.width == UINT32_MAX) {
        extent.width = bvk_clamp(configuration->width, capabilities.minImageExtent.width, capabilities.maxImageExtent.width);
        extent.height = bvk_clamp(configuration->height, capabilities.minImageExtent.height, capabilities.maxImageExtent.height);
    }
    if (extent.width == 0 || extent.height == 0) {
        bvk_fail(error, BTRC_GPU_SURFACE_OUTDATED, "Vulkan: the surface has no area to present to");
        return false;
    }
    uint32_t images = capabilities.minImageCount + 1;
    if (capabilities.maxImageCount != 0 && images > capabilities.maxImageCount) { images = capabilities.maxImageCount; }
    VkCompositeAlphaFlagBitsKHR alpha = configuration->transparent ? bvk_transparent_alpha(capabilities.supportedCompositeAlpha) : VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
    if (configuration->transparent && alpha == 0) {
        bvk_fail(error, BTRC_GPU_UNSUPPORTED, "Vulkan: the surface composites opaque frames only (supportedCompositeAlpha 0x%x)", (unsigned)capabilities.supportedCompositeAlpha);
        return false;
    }
    if (!configuration->transparent && (capabilities.supportedCompositeAlpha & (VkCompositeAlphaFlagsKHR)alpha) == 0) {
        alpha = VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR;
        if ((capabilities.supportedCompositeAlpha & (VkCompositeAlphaFlagsKHR)alpha) == 0) { alpha = VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR; }
    }
    VkImageUsageFlags usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    if (configuration->readable && (capabilities.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) != 0) { usage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT; }
    VkSwapchainKHR previous = surface->swapchain;
    VkSwapchainCreateInfoKHR create = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = surface->surface,
        .minImageCount = images,
        .imageFormat = format.format,
        .imageColorSpace = format.colorSpace,
        .imageExtent = extent,
        .imageArrayLayers = 1,
        .imageUsage = usage,
        .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .preTransform = capabilities.currentTransform,
        .compositeAlpha = alpha,
        .presentMode = bvk_present_mode(modes, modeCount, configuration->presentMode),
        .clipped = VK_TRUE,
        .oldSwapchain = previous,
    };
    result = device->vk.CreateSwapchainKHR(device->device, &create, NULL, &surface->swapchain);
    if (previous != VK_NULL_HANDLE) { device->vk.DestroySwapchainKHR(device->device, previous, NULL); }
    if (result != VK_SUCCESS) {
        surface->swapchain = VK_NULL_HANDLE;
        return bvk_check(device, result, "vkCreateSwapchainKHR", error);
    }

    VkImage handles[16];
    uint32_t count = 16;
    result = device->vk.GetSwapchainImagesKHR(device->device, surface->swapchain, &count, handles);
    if (result == VK_INCOMPLETE) { result = VK_SUCCESS; }
    if (result == VK_SUCCESS && count == 0u) { result = VK_ERROR_OUT_OF_DATE_KHR; }
    if (!bvk_check(device, result, "listing the swapchain images", error)) {
        device->vk.DestroySwapchainKHR(device->device, surface->swapchain, NULL);
        surface->swapchain = VK_NULL_HANDLE;
        return false;
    }
    surface->acquiredSemaphores = calloc(count, sizeof *surface->acquiredSemaphores);
    surface->renderedSemaphores = calloc(count, sizeof *surface->renderedSemaphores);
    surface->acquireValues = calloc(count, sizeof *surface->acquireValues);
    surface->images = calloc(count, sizeof *surface->images);
    if (surface->acquiredSemaphores == NULL || surface->renderedSemaphores == NULL || surface->acquireValues == NULL || surface->images == NULL) {
        bvk_surface_release_swapchain(surface);
        device->vk.DestroySwapchainKHR(device->device, surface->swapchain, NULL);
        surface->swapchain = VK_NULL_HANDLE;
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory configuring a surface");
        return false;
    }
    surface->semaphoreCount = count;
    VkSemaphoreCreateInfo semaphore = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    for (uint32_t index = 0; index < count; index++) {
        result = device->vk.CreateSemaphore(device->device, &semaphore, NULL, &surface->acquiredSemaphores[index]);
        if (result == VK_SUCCESS) {
            result = device->vk.CreateSemaphore(device->device, &semaphore, NULL, &surface->renderedSemaphores[index]);
        }
        if (!bvk_check(device, result, "creating swapchain semaphores", error)) {
            bvk_surface_release_swapchain(surface);
            device->vk.DestroySwapchainKHR(device->device, surface->swapchain, NULL);
            surface->swapchain = VK_NULL_HANDLE;
            return false;
        }
    }
    surface->acquired = surface->acquiredSemaphores[0];
    surface->rendered = surface->renderedSemaphores[0];
    surface->width = extent.width;
    surface->height = extent.height;
    surface->format = bvk_format_of(format.format);
    surface->presentMode = create.presentMode;
    surface->extendedRange = extended;
    surface->colorSpace = bvk_color_space_of(format.colorSpace);
    for (uint32_t index = 0; index < count; index++) {
        BtrcGpuTexture* texture = calloc(1, sizeof *texture);
        if (texture == NULL) {
            bvk_surface_release_swapchain(surface);
            device->vk.DestroySwapchainKHR(device->device, surface->swapchain, NULL);
            surface->swapchain = VK_NULL_HANDLE;
            bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory configuring a surface");
            return false;
        }
        texture->object.kind = BVK_KIND_TEXTURE;
        texture->device = device;
        texture->surface = surface;
        texture->image = handles[index];
        texture->format = format.format;
        texture->aspect = VK_IMAGE_ASPECT_COLOR_BIT;
        texture->layers = 1;
        texture->mips = 1;
        texture->descriptor = (BtrcGpuTextureDescriptor){
            .dimension = BTRC_GPU_TEXTURE_2D,
            .format = surface->format,
            .width = extent.width,
            .height = extent.height,
            .depthOrLayers = 1,
            .mipLevels = 1,
            .sampleCount = 1,
            .usage = BTRC_GPU_TEXTURE_RENDER_TARGET | ((usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) != 0 ? (uint32_t)BTRC_GPU_TEXTURE_COPY_SOURCE : 0u),
        };
        surface->images[surface->imageCount++] = texture;
        if (!bvk_texture_finish(texture, error)) {
            bvk_surface_release_swapchain(surface);
            device->vk.DestroySwapchainKHR(device->device, surface->swapchain, NULL);
            surface->swapchain = VK_NULL_HANDLE;
            return false;
        }
    }
    surface->outdated = false;
    return true;
}

static bool bvk_surface_acquire(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error) {
    BtrcGpuDevice* device = surface->device;
    if (surface->swapchain == VK_NULL_HANDLE || surface->outdated) {
        /* A swapchain that a resize made suboptimal or out of date is
         * recreated by the caller: a drawable retry, not a GPU error. A
         * surface with no swapchain at all was never configured, or its
         * configuration failed, and that is an error. */
        btrcGpuTelemetryEmitAcquire(0ull, true);
        if (surface->swapchain == VK_NULL_HANDLE) { btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_SURFACE_OUTDATED); }
        bvk_fail(error, BTRC_GPU_SURFACE_OUTDATED, "Vulkan: the surface must be configured again");
        return false;
    }
    if (!surface->holding) {
        uint32_t slot = surface->semaphoreCount > 0u ? (surface->acquireCursor % surface->semaphoreCount) : 0u;
        if (surface->acquireValues != NULL && surface->semaphoreCount > 0u && surface->acquireValues[slot] != 0u) {
            bvk_collect(device);
            if (!bvk_submission_complete(device, surface->acquireValues[slot])) {
                /* All acquire semaphores still have in-flight GPU waits; retry
                 * without stalling the UI thread (parity with Metal's inFlight cap). */
                btrcGpuTelemetryEmitAcquire(0ull, true);
                bvk_fail(error, BTRC_GPU_SURFACE_RETRY, "Vulkan: swapchain busy (all acquire semaphores in flight)");
                return false;
            }
            surface->acquireValues[slot] = 0u;
        }
        VkSemaphore acquireSem = surface->semaphoreCount > 0u ? surface->acquiredSemaphores[slot] : surface->acquired;
        bool telemetryActive = btrcGpuTelemetryIsActive();
        uint64_t acquireStartNs = telemetryActive ? bvk_now_ns() : 0ull;
        /* Non-blocking acquire (timeout = 0) so an exhausted swapchain returns
         * BTRC_GPU_SURFACE_RETRY immediately instead of freezing the UI thread. */
        VkResult result = device->vk.AcquireNextImageKHR(device->device, surface->swapchain, 0ull, acquireSem, VK_NULL_HANDLE, &surface->current);
        uint64_t acquireEndNs = telemetryActive ? bvk_now_ns() : 0ull;
        uint64_t waitNs = (telemetryActive && acquireEndNs >= acquireStartNs) ? (acquireEndNs - acquireStartNs) : 0ull;
        if (result == VK_TIMEOUT || result == VK_NOT_READY) {
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            bvk_fail(error, BTRC_GPU_SURFACE_RETRY, "Vulkan: swapchain image not ready");
            return false;
        }
        if (result == VK_ERROR_OUT_OF_DATE_KHR) {
            /* The window changed size: recreate, a retry rather than an error. */
            surface->outdated = true;
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            bvk_fail(error, BTRC_GPU_SURFACE_OUTDATED, "Vulkan: the swapchain is out of date");
            return false;
        }
        if (result == VK_ERROR_SURFACE_LOST_KHR) {
            surface->outdated = true;
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            return bvk_check(device, result, "acquiring a surface frame", error);
        }
        if (result != VK_SUCCESS && result != VK_SUBOPTIMAL_KHR) {
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            return bvk_check(device, result, "acquiring a surface frame", error);
        }
        if (surface->current >= surface->imageCount || surface->images[surface->current] == NULL) {
            surface->outdated = true;
            btrcGpuTelemetryEmitAcquire(waitNs, true);
            btrcGpuTelemetryEmitError((int32_t)BTRC_GPU_INTERNAL);
            bvk_fail(error, BTRC_GPU_INTERNAL, "Vulkan: AcquireNextImageKHR returned invalid image index %u", (unsigned)surface->current);
            return false;
        }
        if (result == VK_SUBOPTIMAL_KHR) {
            /* The image was acquired and its semaphore will signal; present or
             * discard this frame, then trigger clean swapchain recreation on the
             * next acquire without leaking semaphores or fences. */
            surface->outdated = true;
        }
        btrcGpuTelemetryEmitAcquire(waitNs, false);
        if (telemetryActive) {
            btrcGpuTelemetryEmitMemory((uint64_t)atomic_load_explicit(&device->allocatedBytes, memory_order_relaxed));
        }
        surface->acquired = acquireSem;
        surface->acquiredSlot = slot;
        if (surface->semaphoreCount > 0u) {
            surface->acquireCursor = (slot + 1u) % surface->semaphoreCount;
            if (surface->current < surface->semaphoreCount) {
                surface->rendered = surface->renderedSemaphores[surface->current];
            }
        }
        surface->holding = true;
        surface->waitPending = true;
        /* The submission waits for the image at every stage, so the first
         * transition out of the presented layout chains with that wait. */
        if (surface->images[surface->current]->uses != NULL) {
            BvkImageUse* use = &surface->images[surface->current]->uses[0];
            use->syncStages = 0;
            use->writeAccess = 0;
            use->waitStages = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
            use->visibleStages = 0;
            use->visibleAccess = 0;
        }
    } else {
        btrcGpuTelemetryEmitAcquire(0ull, false);
    }
    frame->texture = surface->images[surface->current];
    frame->width = surface->width;
    frame->height = surface->height;
    frame->format = surface->format;
    frame->extendedRange = surface->extendedRange;
    frame->colorSpace = surface->colorSpace;
    return true;
}

/* The frame stays held: the next acquire hands the same image out again. */
static void bvk_surface_discard(BtrcGpuSurface* surface) { (void)surface; }

#endif /* BTRC_GPU_VULKAN_SURFACE_H */
