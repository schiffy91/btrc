/* The Vulkan backend's choice of swapchain format and color space, over
 * surface format lists written here.
 *
 * tests/unit/python/test_gpu_vulkan_surface_formats.py builds this file with
 * src/stdlib/GPU/Vulkan/VulkanSurfaceFormat.h, the functions
 * VulkanSurface.h configures a swapchain with. It needs no Vulkan loader,
 * device or window system: the lists stand for what
 * vkGetPhysicalDeviceSurfaceFormatsKHR reports on a desktop with and without
 * wide-gamut and HDR output and on an Android device.
 *
 * Prints "PASS" and exits 0, or "FAIL <why>" and exits 1. Strict C11.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define VK_NO_PROTOTYPES 1
#include "khronos/vulkan_core.h"

#include "btrc_gpu_driver.h"

#include "VulkanSurfaceFormat.h"

#define COUNT(list) ((uint32_t)(sizeof(list) / sizeof((list)[0])))
#define BIT(space) (1u << (space))

static void check(bool condition, const char* what) {
    if (condition) { return; }
    printf("FAIL %s\n", what);
    exit(1);
}

/* An sRGB desktop: 8-bit formats, each also as an _SRGB image format. */
static const VkSurfaceFormatKHR DESKTOP[] = {
    {VK_FORMAT_B8G8R8A8_SRGB, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
};

/* A desktop with HDR output: 10-bit and float formats, the float one in the
 * extended linear space, and HDR10 spaces this driver never asks for. */
static const VkSurfaceFormatKHR HDR_DESKTOP[] = {
    {VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_B8G8R8A8_SRGB, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_HDR10_ST2084_EXT},
    {VK_FORMAT_R16G16B16A16_SFLOAT, VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT},
};

/* An Android device with a wide-gamut display: RGBA order only, Display P3
 * for the 8-bit formats, extended linear for float, and BT.2020 only with
 * the linear, PQ and HLG transfer functions. */
static const VkSurfaceFormatKHR ANDROID[] = {
    {VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_R8G8B8A8_SRGB, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_R5G6B5_UNORM_PACK16, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_PASS_THROUGH_EXT},
    {VK_FORMAT_R8G8B8A8_SRGB, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT},
    {VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT},
    {VK_FORMAT_R16G16B16A16_SFLOAT, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_R16G16B16A16_SFLOAT, VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT},
    {VK_FORMAT_R16G16B16A16_SFLOAT, VK_COLOR_SPACE_EXTENDED_SRGB_NONLINEAR_EXT},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_BT2020_LINEAR_EXT},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_HDR10_ST2084_EXT},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_HDR10_HLG_EXT},
};

/* A wide-gamut compositor that lists the less preferred formats first. */
static const VkSurfaceFormatKHR WIDE[] = {
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT},
    {VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT},
    {VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT},
    {VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
};

/* Display P3 offered with 10 bits only. */
static const VkSurfaceFormatKHR DEEP[] = {
    {VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR},
    {VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT},
};

static bool picks(const VkSurfaceFormatKHR* formats, uint32_t count, uint32_t space, VkFormat wanted, bool wideSpaces, VkFormat format, VkColorSpaceKHR colorSpace) {
    VkSurfaceFormatKHR chosen = {VK_FORMAT_UNDEFINED, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR};
    return bvk_surface_pick(formats, count, space, wanted, wideSpaces, &chosen) && chosen.format == format && chosen.colorSpace == colorSpace;
}

static bool refuses(const VkSurfaceFormatKHR* formats, uint32_t count, uint32_t space, VkFormat wanted, bool wideSpaces) {
    VkSurfaceFormatKHR chosen;
    return !bvk_surface_pick(formats, count, space, wanted, wideSpaces, &chosen);
}

int main(void) {
    const uint32_t srgb = BTRC_GPU_COLOR_SPACE_SRGB;
    const uint32_t p3 = BTRC_GPU_COLOR_SPACE_DISPLAY_P3;
    const uint32_t rec2020 = BTRC_GPU_COLOR_SPACE_REC2020;
    const uint32_t extended = BTRC_GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16;

    /* The names: three spaces have one, BT.2020 with the sRGB curve has none. */
    VkColorSpaceKHR named;
    check(bvk_color_space(srgb, &named) && named == VK_COLOR_SPACE_SRGB_NONLINEAR_KHR, "sRGB is VK_COLOR_SPACE_SRGB_NONLINEAR_KHR");
    check(bvk_color_space(p3, &named) && named == VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT, "Display P3 is VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT");
    check(bvk_color_space(extended, &named) && named == VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT, "extended linear is VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT");
    check(!bvk_color_space(rec2020, &named), "REC2020 has no VkColorSpaceKHR");
    check(!bvk_color_space(BTRC_GPU_COLOR_SPACE_DEFAULT, &named), "DEFAULT is not an explicit space");
    check(bvk_color_space_of(VK_COLOR_SPACE_SRGB_NONLINEAR_KHR) == srgb, "a swapchain in SRGB_NONLINEAR presents sRGB");
    check(bvk_color_space_of(VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT) == p3, "a swapchain in DISPLAY_P3_NONLINEAR presents Display P3");
    check(bvk_color_space_of(VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT) == extended, "a swapchain in EXTENDED_SRGB_LINEAR presents extended linear");
    check(bvk_color_space_of(VK_COLOR_SPACE_HDR10_ST2084_EXT) == BTRC_GPU_COLOR_SPACE_DEFAULT, "an HDR10 swapchain is none of the named spaces");

    /* An sRGB desktop presents sRGB only, in the unorm format. */
    check(bvk_surface_spaces(DESKTOP, COUNT(DESKTOP), true) == BIT(srgb), "an sRGB desktop presents sRGB only");
    check(picks(DESKTOP, COUNT(DESKTOP), srgb, VK_FORMAT_B8G8R8A8_UNORM, true, VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR), "sRGB with the wanted BGRA8");
    check(picks(DESKTOP, COUNT(DESKTOP), srgb, VK_FORMAT_UNDEFINED, true, VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR), "sRGB with any format is the unorm one, not _SRGB");
    check(refuses(DESKTOP, COUNT(DESKTOP), srgb, VK_FORMAT_R8G8B8A8_UNORM, true), "a format the surface lacks is refused");
    check(refuses(DESKTOP, COUNT(DESKTOP), srgb, VK_FORMAT_B8G8R8A8_SRGB, true), "an _SRGB image format is never chosen for encoded values");
    check(refuses(DESKTOP, COUNT(DESKTOP), p3, VK_FORMAT_UNDEFINED, true), "an sRGB desktop refuses Display P3");
    check(refuses(DESKTOP, COUNT(DESKTOP), extended, VK_FORMAT_UNDEFINED, true), "an sRGB desktop refuses extended linear");

    /* HDR output: extended linear in float16, no Display P3. */
    check(bvk_surface_spaces(HDR_DESKTOP, COUNT(HDR_DESKTOP), true) == (BIT(srgb) | BIT(extended)), "an HDR desktop presents sRGB and extended linear");
    check(picks(HDR_DESKTOP, COUNT(HDR_DESKTOP), extended, VK_FORMAT_R16G16B16A16_SFLOAT, true, VK_FORMAT_R16G16B16A16_SFLOAT, VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT), "extended linear is float16");
    check(refuses(HDR_DESKTOP, COUNT(HDR_DESKTOP), extended, VK_FORMAT_B8G8R8A8_UNORM, true), "extended linear takes no 8-bit format");
    check(refuses(HDR_DESKTOP, COUNT(HDR_DESKTOP), p3, VK_FORMAT_UNDEFINED, true), "an HDR10 surface without Display P3 refuses it");
    check(picks(HDR_DESKTOP, COUNT(HDR_DESKTOP), srgb, VK_FORMAT_A2B10G10R10_UNORM_PACK32, true, VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR), "10-bit sRGB when asked for");

    /* Without VK_EXT_swapchain_colorspace only sRGB can be asked for. */
    check(bvk_surface_spaces(HDR_DESKTOP, COUNT(HDR_DESKTOP), false) == BIT(srgb), "without the extension an HDR desktop presents sRGB only");
    check(refuses(ANDROID, COUNT(ANDROID), p3, VK_FORMAT_UNDEFINED, false), "without the extension Display P3 is refused");
    check(picks(ANDROID, COUNT(ANDROID), srgb, VK_FORMAT_UNDEFINED, false, VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR), "without the extension sRGB is still chosen");

    /* Android: RGBA order, so the renderer's BGRA8 is refused and its retry
     * with no format gets RGBA8. BT.2020 entries never satisfy REC2020. */
    check(bvk_surface_spaces(ANDROID, COUNT(ANDROID), true) == (BIT(srgb) | BIT(p3) | BIT(extended)), "Android presents sRGB, Display P3 and extended linear");
    check(refuses(ANDROID, COUNT(ANDROID), p3, VK_FORMAT_B8G8R8A8_UNORM, true), "Display P3 in BGRA8 is refused where the surface has RGBA8");
    check(picks(ANDROID, COUNT(ANDROID), p3, VK_FORMAT_UNDEFINED, true, VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT), "Display P3 with any format is RGBA8 unorm");
    check(picks(ANDROID, COUNT(ANDROID), extended, VK_FORMAT_UNDEFINED, true, VK_FORMAT_R16G16B16A16_SFLOAT, VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT), "extended linear with any format is float16 in the linear space");
    check(refuses(ANDROID, COUNT(ANDROID), rec2020, VK_FORMAT_UNDEFINED, true), "REC2020 is refused though BT.2020 spaces are listed");
    check(refuses(ANDROID, COUNT(ANDROID), rec2020, VK_FORMAT_A2B10G10R10_UNORM_PACK32, true), "REC2020 is refused in its own format too");

    /* The best format of a space wins whatever the list's order. */
    check(picks(WIDE, COUNT(WIDE), p3, VK_FORMAT_UNDEFINED, true, VK_FORMAT_B8G8R8A8_UNORM, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT), "BGRA8 is preferred over RGBA8 and 10-bit");
    check(picks(WIDE, COUNT(WIDE), p3, VK_FORMAT_R8G8B8A8_UNORM, true, VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT), "a wanted format the space has is taken");
    check(picks(DEEP, COUNT(DEEP), p3, VK_FORMAT_UNDEFINED, true, VK_FORMAT_A2B10G10R10_UNORM_PACK32, VK_COLOR_SPACE_DISPLAY_P3_NONLINEAR_EXT), "a space offered in 10 bits only is taken in 10 bits");
    check(bvk_surface_spaces(DEEP, COUNT(DEEP), true) == (BIT(srgb) | BIT(p3)), "a 10-bit Display P3 surface presents it");

    /* No formats at all: nothing is presentable, and nothing is read. */
    check(bvk_surface_spaces(DESKTOP, 0, true) == 0u, "an empty list presents nothing");
    printf("PASS\n");
    return 0;
}
