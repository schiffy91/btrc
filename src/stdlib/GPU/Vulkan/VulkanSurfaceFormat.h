/* Swapchain color spaces of the btrc Vulkan backend: which VkColorSpaceKHR
 * presents a BtrcGpuColorSpace, and which VkSurfaceFormatKHR of a surface's
 * list a swapchain is created with.
 *
 * Everything here is a function of the list a surface reports, so the choice
 * is tested without a window system (tests/native/gpu/vulkan/SurfaceFormats.c).
 * VulkanSurface.h includes this file after VulkanApi.h and
 * btrc_gpu_driver.h; it needs only vulkan_core.h and the BtrcGpuColorSpace
 * numbers.
 *
 * A surface configured with BTRC_GPU_COLOR_SPACE_DEFAULT does not come here:
 * `bvk_surface_format` in VulkanSurface.h keeps the choice it made before
 * color spaces existed.
 */
#ifndef BTRC_GPU_VULKAN_SURFACE_FORMAT_H
#define BTRC_GPU_VULKAN_SURFACE_FORMAT_H

/* The VkColorSpaceKHR of an explicit BtrcGpuColorSpace, or false when Vulkan
 * has no name for it.
 *
 * REC2020 has none. The space is BT.2020 primaries with the sRGB transfer
 * function. VkColorSpaceKHR names BT.2020 primaries only with a linear
 * transfer (VK_COLOR_SPACE_BT2020_LINEAR_EXT), with SMPTE ST 2084
 * (VK_COLOR_SPACE_HDR10_ST2084_EXT) or with hybrid log-gamma
 * (VK_COLOR_SPACE_HDR10_HLG_EXT). Presenting sRGB-encoded values under any
 * of those would show the wrong tones, so the driver never reports REC2020
 * and refuses it; Library.GPU then falls back to Display P3. */
static bool bvk_color_space(uint32_t space, VkColorSpaceKHR* named) {
    switch (space) {
    case BTRC_GPU_COLOR_SPACE_SRGB:
        *named = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;
        return true;
    case BTRC_GPU_COLOR_SPACE_DISPLAY_P3:
        *named = VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT;
        return true;
    case BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16:
        *named = VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT;
        return true;
    default:
        return false;
    }
}

/* The BtrcGpuColorSpace a swapchain created with `space` presents in.
 * DEFAULT for a space this driver never asks for by name. */
static uint32_t bvk_color_space_of(VkColorSpaceKHR space) {
    if (space == VK_COLOR_SPACE_SRGB_NONLINEAR_KHR) { return BTRC_GPU_COLOR_SPACE_SRGB; }
    if (space == VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT) { return BTRC_GPU_COLOR_SPACE_DISPLAY_P3; }
    if (space == VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT) { return BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16; }
    return BTRC_GPU_COLOR_SPACE_DEFAULT;
}

/* The image formats a swapchain may have in an explicit space, best first,
 * ending with VK_FORMAT_UNDEFINED. The encoded spaces take unorm formats
 * only: an _SRGB image format would encode the already encoded values a
 * second time. The linear extended space needs the float format, the only
 * one that holds values above 1.0 and below 0.0. */
static const VkFormat* bvk_space_formats(uint32_t space) {
    static const VkFormat encoded[] = {VK_FORMAT_B8G8R8A8_UNORM, VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_FORMAT_UNDEFINED};
    static const VkFormat extended[] = {VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_UNDEFINED};
    return space == BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16 ? extended : encoded;
}

/* Chooses the swapchain format of an explicit color space from the surface's
 * list. `wanted` is the format the caller asked for, or VK_FORMAT_UNDEFINED
 * to take the best one the surface offers in that space. `wideSpaces` says
 * VK_EXT_swapchain_colorspace is enabled: without it only sRGB can be asked
 * for. False when the surface cannot present the space, or cannot present it
 * in the wanted format. */
static bool bvk_surface_pick(const VkSurfaceFormatKHR* formats, uint32_t count, uint32_t space, VkFormat wanted, bool wideSpaces, VkSurfaceFormatKHR* chosen) {
    VkColorSpaceKHR named;
    if (!bvk_color_space(space, &named)) { return false; }
    if (named != VK_COLOR_SPACE_SRGB_NONLINEAR_KHR && !wideSpaces) { return false; }
    for (const VkFormat* candidate = bvk_space_formats(space); *candidate != VK_FORMAT_UNDEFINED; candidate++) {
        if (wanted != VK_FORMAT_UNDEFINED && wanted != *candidate) { continue; }
        for (uint32_t index = 0; index < count; index++) {
            if (formats[index].format == *candidate && formats[index].colorSpace == named) {
                *chosen = formats[index];
                return true;
            }
        }
    }
    return false;
}

/* The explicit color spaces a surface with this list presents: bit
 * (1u << space) per BtrcGpuColorSpace `bvk_surface_pick` finds a format for. */
static uint32_t bvk_surface_spaces(const VkSurfaceFormatKHR* formats, uint32_t count, bool wideSpaces) {
    uint32_t spaces = 0;
    for (uint32_t space = BTRC_GPU_COLOR_SPACE_SRGB; space <= BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16; space++) {
        VkSurfaceFormatKHR chosen;
        if (bvk_surface_pick(formats, count, space, VK_FORMAT_UNDEFINED, wideSpaces, &chosen)) { spaces |= 1u << space; }
    }
    return spaces;
}

#endif /* BTRC_GPU_VULKAN_SURFACE_FORMAT_H */
