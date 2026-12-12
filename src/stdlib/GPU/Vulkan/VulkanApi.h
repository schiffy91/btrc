/* The Vulkan API as the btrc Vulkan backend reaches it.
 *
 * Private to VulkanDriver.c. The declarations come from the Khronos headers
 * vendored under khronos/ (see khronos/KHRONOS-LICENSE.txt); no Vulkan SDK is needed
 * to compile. Nothing is linked: the system's loader is opened at run time
 * and every entry point is looked up through `vkGetInstanceProcAddr` and
 * `vkGetDeviceProcAddr`, so a program that never opens a Vulkan device has no
 * dependency on one.
 *
 * Strict C11; compiles with -pedantic-errors -Wall -Wextra -Werror.
 */
#ifndef BTRC_GPU_VULKAN_API_H
#define BTRC_GPU_VULKAN_API_H

#define VK_NO_PROTOTYPES 1
#include "khronos/vulkan_core.h"

#if defined(_WIN32)
#include <windows.h>

#include "khronos/vulkan_win32.h"
#define BVK_PLATFORM_SURFACE_EXTENSION VK_KHR_WIN32_SURFACE_EXTENSION_NAME
#elif defined(__ANDROID__)
#include <dlfcn.h>
#include <pthread.h>

#include "khronos/vulkan_android.h"
#define BVK_PLATFORM_SURFACE_EXTENSION VK_KHR_ANDROID_SURFACE_EXTENSION_NAME
#elif defined(__linux__)
#include <dlfcn.h>
#include <pthread.h>

/* The Wayland header names these two types and nothing else of Wayland. */
struct wl_display;
struct wl_surface;
#include "khronos/vulkan_wayland.h"
#define BVK_PLATFORM_SURFACE_EXTENSION VK_KHR_WAYLAND_SURFACE_EXTENSION_NAME
#else
/* macOS: Vulkan exists there only as a test tool (MoltenVK), offscreen. */
#include <dlfcn.h>
#include <pthread.h>
#endif

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Entry points that need no instance. */
#define BVK_GLOBAL_FUNCTIONS(X) \
    X(EnumerateInstanceExtensionProperties) \
    X(EnumerateInstanceLayerProperties) \
    X(CreateInstance)

/* Instance-level entry points every Vulkan 1.1 instance has. */
#define BVK_INSTANCE_FUNCTIONS(X) \
    X(DestroyInstance) \
    X(EnumeratePhysicalDevices) \
    X(GetPhysicalDeviceProperties) \
    X(GetPhysicalDeviceProperties2) \
    X(GetPhysicalDeviceFeatures2) \
    X(GetPhysicalDeviceMemoryProperties) \
    X(GetPhysicalDeviceQueueFamilyProperties) \
    X(GetPhysicalDeviceFormatProperties) \
    X(EnumerateDeviceExtensionProperties) \
    X(CreateDevice) \
    X(GetDeviceProcAddr)

/* Instance-level entry points of extensions; NULL when the extension is absent. */
#define BVK_INSTANCE_EXTENSION_FUNCTIONS(X) \
    X(DestroySurfaceKHR) \
    X(GetPhysicalDeviceSurfaceSupportKHR) \
    X(GetPhysicalDeviceSurfaceCapabilitiesKHR) \
    X(GetPhysicalDeviceSurfaceFormatsKHR) \
    X(GetPhysicalDeviceSurfacePresentModesKHR) \
    X(CreateDebugUtilsMessengerEXT) \
    X(DestroyDebugUtilsMessengerEXT) \
    X(GetPhysicalDeviceFormatProperties2)

/* Device-level entry points of Vulkan 1.1. */
#define BVK_DEVICE_FUNCTIONS(X) \
    X(DestroyDevice) \
    X(GetDeviceQueue) \
    X(DeviceWaitIdle) \
    X(CreateBuffer) \
    X(DestroyBuffer) \
    X(GetBufferMemoryRequirements) \
    X(AllocateMemory) \
    X(FreeMemory) \
    X(BindBufferMemory) \
    X(MapMemory) \
    X(UnmapMemory) \
    X(CreateImage) \
    X(DestroyImage) \
    X(GetImageMemoryRequirements) \
    X(BindImageMemory) \
    X(CreateImageView) \
    X(DestroyImageView) \
    X(CreateSampler) \
    X(DestroySampler) \
    X(CreateShaderModule) \
    X(DestroyShaderModule) \
    X(CreateDescriptorSetLayout) \
    X(DestroyDescriptorSetLayout) \
    X(CreatePipelineLayout) \
    X(DestroyPipelineLayout) \
    X(CreatePipelineCache) \
    X(DestroyPipelineCache) \
    X(CreateComputePipelines) \
    X(CreateGraphicsPipelines) \
    X(DestroyPipeline) \
    X(CreateRenderPass) \
    X(DestroyRenderPass) \
    X(CreateFramebuffer) \
    X(DestroyFramebuffer) \
    X(CreateDescriptorPool) \
    X(DestroyDescriptorPool) \
    X(ResetDescriptorPool) \
    X(AllocateDescriptorSets) \
    X(UpdateDescriptorSets) \
    X(CreateCommandPool) \
    X(DestroyCommandPool) \
    X(ResetCommandPool) \
    X(AllocateCommandBuffers) \
    X(BeginCommandBuffer) \
    X(EndCommandBuffer) \
    X(QueueSubmit) \
    X(CreateSemaphore) \
    X(DestroySemaphore) \
    X(CreateFence) \
    X(DestroyFence) \
    X(ResetFences) \
    X(GetFenceStatus) \
    X(WaitForFences) \
    X(CmdPipelineBarrier) \
    X(CmdBindPipeline) \
    X(CmdBindDescriptorSets) \
    X(CmdDispatch) \
    X(CmdDispatchIndirect) \
    X(CmdCopyBuffer) \
    X(CmdCopyImage) \
    X(CmdCopyBufferToImage) \
    X(CmdCopyImageToBuffer) \
    X(CmdBlitImage) \
    X(CmdBeginRenderPass) \
    X(CmdEndRenderPass) \
    X(CmdSetViewport) \
    X(CmdSetScissor) \
    X(CmdSetStencilReference) \
    X(CmdBindVertexBuffers) \
    X(CmdBindIndexBuffer) \
    X(CmdDraw) \
    X(CmdDrawIndexed) \
    X(CmdDrawIndirect) \
    X(CmdDrawIndexedIndirect)

/* Device-level entry points of Vulkan 1.2 or extensions; NULL when absent. */
#define BVK_DEVICE_EXTENSION_FUNCTIONS(X) \
    X(WaitSemaphores) \
    X(GetSemaphoreCounterValue) \
    X(WaitSemaphoresKHR) \
    X(GetSemaphoreCounterValueKHR) \
    X(CreateSwapchainKHR) \
    X(DestroySwapchainKHR) \
    X(GetSwapchainImagesKHR) \
    X(AcquireNextImageKHR) \
    X(QueuePresentKHR) \
    X(GetMemoryHostPointerPropertiesEXT) \
    X(GetMemoryFdPropertiesKHR) \
    X(GetImageMemoryRequirements2) \
    X(BindImageMemory2)

#define BVK_DECLARE(name) PFN_vk##name name;

typedef struct BvkDeviceApi {
    BVK_DEVICE_FUNCTIONS(BVK_DECLARE)
    BVK_DEVICE_EXTENSION_FUNCTIONS(BVK_DECLARE)
} BvkDeviceApi;

#define BVK_MAX_PHYSICAL_DEVICES 16u

/* The process's one instance. It is created by the first call that needs
 * Vulkan and lives until the process exits. */
typedef struct BvkInstance {
    PFN_vkGetInstanceProcAddr GetInstanceProcAddr;
    BVK_GLOBAL_FUNCTIONS(BVK_DECLARE)
    BVK_INSTANCE_FUNCTIONS(BVK_DECLARE)
    BVK_INSTANCE_EXTENSION_FUNCTIONS(BVK_DECLARE)
#if defined(_WIN32)
    PFN_vkCreateWin32SurfaceKHR CreateWin32SurfaceKHR;
#elif defined(__ANDROID__)
    PFN_vkCreateAndroidSurfaceKHR CreateAndroidSurfaceKHR;
#elif defined(__linux__)
    PFN_vkCreateWaylandSurfaceKHR CreateWaylandSurfaceKHR;
#endif
    VkInstance instance;
    VkDebugUtilsMessengerEXT messenger;
    uint32_t apiVersion;     /* instance API version created (1.1 or 1.2) */
    bool surfaces;           /* VK_KHR_surface and this platform's surface extension */
    bool extendedColorSpace; /* VK_EXT_swapchain_colorspace */
    uint32_t physicalDeviceCount;
    VkPhysicalDevice physicalDevices[BVK_MAX_PHYSICAL_DEVICES];
    bool ready;
    char failure[200]; /* why `ready` is false */
} BvkInstance;

static BvkInstance bvk;

#if !defined(_WIN32)
/* A function pointer from a symbol address. ISO C has no conversion between
 * the two, so the bytes are copied. */
static PFN_vkGetInstanceProcAddr bvk_entry_point(void* symbol) {
    PFN_vkGetInstanceProcAddr entry = NULL;
    if (symbol != NULL) { memcpy(&entry, &symbol, sizeof entry); }
    return entry;
}
#endif

static bool bvk_env_copy(const char* name, char* out, size_t size) {
#if defined(_WIN32)
    DWORD len = GetEnvironmentVariableA(name, out, (DWORD)size);
    return len > 0 && (size_t)len < size;
#else
    const char* value = getenv(name);
    if (value == NULL || value[0] == '\0') { return false; }
    size_t len = strlen(value);
    if (len >= size) { return false; }
    memcpy(out, value, len + 1);
    return true;
#endif
}

static bool bvk_env_enabled(const char* name) {
    char value[16];
    return bvk_env_copy(name, value, sizeof value) && value[0] == '1';
}

/* Opens the loader. `BTRC_VULKAN_LOADER` names a directory to look in first,
 * which is how a Nix shell points at its own loader. */
static PFN_vkGetInstanceProcAddr bvk_open_loader(void) {
#if defined(_WIN32)
    static const char* const names[] = {"vulkan-1.dll"};
#elif defined(__ANDROID__)
    static const char* const names[] = {"libvulkan.so"};
#elif defined(__APPLE__)
    static const char* const names[] = {"libvulkan.1.dylib", "libvulkan.dylib", "libMoltenVK.dylib"};
#else
    static const char* const names[] = {"libvulkan.so.1", "libvulkan.so"};
#endif
    char directory[1024];
    bool hasDirectory = bvk_env_copy("BTRC_VULKAN_LOADER", directory, sizeof directory);
    for (int pass = hasDirectory ? 0 : 1; pass < 2; pass++) {
        for (size_t index = 0; index < sizeof names / sizeof names[0]; index++) {
            char path[1024];
            if (pass == 0) {
#if defined(_WIN32)
                int written = snprintf(path, sizeof path, "%s\\%s", directory, names[index]);
#else
                int written = snprintf(path, sizeof path, "%s/%s", directory, names[index]);
#endif
                if (written < 0 || (size_t)written >= sizeof path) { continue; }
            } else {
                snprintf(path, sizeof path, "%s", names[index]);
            }
#if defined(_WIN32)
            HMODULE library = pass == 0
                ? LoadLibraryExA(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH)
                : LoadLibraryA(path);
            if (library == NULL) { continue; }
            FARPROC symbol = GetProcAddress(library, "vkGetInstanceProcAddr");
            PFN_vkGetInstanceProcAddr entry = NULL;
            if (symbol != NULL) { memcpy(&entry, &symbol, sizeof entry); }
#else
            void* library = dlopen(path, RTLD_NOW | RTLD_LOCAL);
            if (library == NULL) { continue; }
            PFN_vkGetInstanceProcAddr entry = bvk_entry_point(dlsym(library, "vkGetInstanceProcAddr"));
#endif
            if (entry != NULL) { return entry; }
        }
    }
    return NULL;
}

static bool bvk_has_extension(const VkExtensionProperties* extensions, uint32_t count, const char* name) {
    for (uint32_t index = 0; index < count; index++) {
        if (strcmp(extensions[index].extensionName, name) == 0) { return true; }
    }
    return false;
}

/* The validation layer's reports go to stderr with a fixed prefix, so a test
 * can require that none were made. */
static VKAPI_ATTR VkBool32 VKAPI_CALL bvk_debug_report(VkDebugUtilsMessageSeverityFlagBitsEXT severity, VkDebugUtilsMessageTypeFlagsEXT types, const VkDebugUtilsMessengerCallbackDataEXT* data, void* user) {
    (void)severity;
    (void)types;
    (void)user;
    fprintf(stderr, "btrc-vulkan-validation: %s\n", data != NULL && data->pMessage != NULL ? data->pMessage : "");
    return VK_FALSE;
}

static void bvk_instance_fail(const char* reason) { snprintf(bvk.failure, sizeof bvk.failure, "%s", reason); }

/* Creates the instance and lists the physical devices. Runs once. */
static void bvk_instance_create(void) {
    bvk.GetInstanceProcAddr = bvk_open_loader();
    if (bvk.GetInstanceProcAddr == NULL) {
        bvk_instance_fail("the Vulkan loader could not be opened");
        return;
    }
#define BVK_LOAD_GLOBAL(name) bvk.name = (PFN_vk##name)bvk.GetInstanceProcAddr(NULL, "vk" #name);
    BVK_GLOBAL_FUNCTIONS(BVK_LOAD_GLOBAL)
#undef BVK_LOAD_GLOBAL
    if (bvk.CreateInstance == NULL || bvk.EnumerateInstanceExtensionProperties == NULL) {
        bvk_instance_fail("the Vulkan loader has no vkCreateInstance");
        return;
    }
    /* A Vulkan 1.0 loader has no vkEnumerateInstanceVersion; 1.1 is required. */
    PFN_vkEnumerateInstanceVersion enumerateVersion = (PFN_vkEnumerateInstanceVersion)bvk.GetInstanceProcAddr(NULL, "vkEnumerateInstanceVersion");
    uint32_t version = VK_API_VERSION_1_0;
    if (enumerateVersion != NULL) { enumerateVersion(&version); }
    if (version < VK_API_VERSION_1_1) {
        bvk_instance_fail("the Vulkan loader is older than Vulkan 1.1");
        return;
    }
    uint32_t requested = (version >= VK_API_VERSION_1_2 && !bvk_env_enabled("BTRC_GPU_VULKAN_FORCE_V11"))
        ? VK_API_VERSION_1_2
        : VK_API_VERSION_1_1;

    uint32_t extensionCount = 0;
    bvk.EnumerateInstanceExtensionProperties(NULL, &extensionCount, NULL);
    VkExtensionProperties* extensions = calloc(extensionCount > 0 ? extensionCount : 1, sizeof *extensions);
    if (extensions == NULL) {
        bvk_instance_fail("out of memory listing instance extensions");
        return;
    }
    bvk.EnumerateInstanceExtensionProperties(NULL, &extensionCount, extensions);

    const char* enabled[9];
    uint32_t enabledCount = 0;
    VkInstanceCreateFlags flags = 0;
    const void* instanceNext = NULL;
#if defined(__APPLE__)
    /* On Apple Paravirtualized Graphics (hosted macOS VMs), MoltenVK 1.4.x hangs
     * indexed draws when VkBuffer memory is placed on MTLHeap or when Metal3
     * argument buffers are active. Disable both via VK_EXT_layer_settings unless
     * the caller explicitly overrides the corresponding environment variable. */
    VkLayerSettingEXT mvkSettings[2];
    uint32_t mvkSettingCount = 0;
    int32_t mvkUseMtlHeap = 0;
    VkBool32 mvkUseArgBuffers = VK_FALSE;
    VkLayerSettingsCreateInfoEXT layerSettings = {
        .sType = VK_STRUCTURE_TYPE_LAYER_SETTINGS_CREATE_INFO_EXT,
        .pNext = NULL,
        .settingCount = 0,
        .pSettings = mvkSettings,
    };
    if (bvk_has_extension(extensions, extensionCount, VK_EXT_LAYER_SETTINGS_EXTENSION_NAME)) {
        char overrideValue[32];
        if (!bvk_env_copy("MVK_CONFIG_USE_MTLHEAP", overrideValue, sizeof overrideValue)) {
            mvkSettings[mvkSettingCount++] = (VkLayerSettingEXT){
                .pLayerName = "MoltenVK",
                .pSettingName = "MVK_CONFIG_USE_MTLHEAP",
                .type = VK_LAYER_SETTING_TYPE_INT32_EXT,
                .valueCount = 1,
                .pValues = &mvkUseMtlHeap,
            };
        }
        if (!bvk_env_copy("MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS", overrideValue, sizeof overrideValue)) {
            mvkSettings[mvkSettingCount++] = (VkLayerSettingEXT){
                .pLayerName = "MoltenVK",
                .pSettingName = "MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS",
                .type = VK_LAYER_SETTING_TYPE_BOOL32_EXT,
                .valueCount = 1,
                .pValues = &mvkUseArgBuffers,
            };
        }
        if (mvkSettingCount > 0) {
            enabled[enabledCount++] = VK_EXT_LAYER_SETTINGS_EXTENSION_NAME;
            layerSettings.settingCount = mvkSettingCount;
            instanceNext = &layerSettings;
        }
    }
#endif
#if defined(BVK_PLATFORM_SURFACE_EXTENSION)
    if (bvk_has_extension(extensions, extensionCount, VK_KHR_SURFACE_EXTENSION_NAME) && bvk_has_extension(extensions, extensionCount, BVK_PLATFORM_SURFACE_EXTENSION)) {
        enabled[enabledCount++] = VK_KHR_SURFACE_EXTENSION_NAME;
        enabled[enabledCount++] = BVK_PLATFORM_SURFACE_EXTENSION;
        bvk.surfaces = true;
        if (bvk_has_extension(extensions, extensionCount, VK_EXT_SWAPCHAIN_COLOR_SPACE_EXTENSION_NAME)) {
            enabled[enabledCount++] = VK_EXT_SWAPCHAIN_COLOR_SPACE_EXTENSION_NAME;
            bvk.extendedColorSpace = true;
        }
    }
#endif
    /* A layered implementation (MoltenVK) is listed only on request. */
    if (bvk_has_extension(extensions, extensionCount, VK_KHR_PORTABILITY_ENUMERATION_EXTENSION_NAME)) {
        enabled[enabledCount++] = VK_KHR_PORTABILITY_ENUMERATION_EXTENSION_NAME;
        flags |= VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR;
    }
    /* BTRC_GPU_VULKAN_VALIDATION=1 turns the Khronos validation layer on when
     * it is installed; its reports go to stderr. */
    const char* layers[1];
    uint32_t layerCount = 0;
    bool debug = false;
    if (bvk_env_enabled("BTRC_GPU_VULKAN_VALIDATION") && bvk.EnumerateInstanceLayerProperties != NULL) {
        uint32_t available = 0;
        bvk.EnumerateInstanceLayerProperties(&available, NULL);
        VkLayerProperties* properties = calloc(available > 0 ? available : 1, sizeof *properties);
        if (properties != NULL) {
            bvk.EnumerateInstanceLayerProperties(&available, properties);
            for (uint32_t index = 0; index < available; index++) {
                if (strcmp(properties[index].layerName, "VK_LAYER_KHRONOS_validation") == 0) { layers[layerCount++] = "VK_LAYER_KHRONOS_validation"; }
            }
            free(properties);
        }
        if (layerCount > 0 && bvk_has_extension(extensions, extensionCount, VK_EXT_DEBUG_UTILS_EXTENSION_NAME)) {
            enabled[enabledCount++] = VK_EXT_DEBUG_UTILS_EXTENSION_NAME;
            debug = true;
        }
    }
    free(extensions);

    VkApplicationInfo application = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "btrc",
        .pEngineName = "btrc",
        .apiVersion = requested,
    };
    VkInstanceCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pNext = instanceNext,
        .flags = flags,
        .pApplicationInfo = &application,
        .enabledLayerCount = layerCount,
        .ppEnabledLayerNames = layers,
        .enabledExtensionCount = enabledCount,
        .ppEnabledExtensionNames = enabled,
    };
    VkResult result = bvk.CreateInstance(&create, NULL, &bvk.instance);
    if (result == VK_ERROR_INCOMPATIBLE_DRIVER && requested > VK_API_VERSION_1_1) {
        requested = VK_API_VERSION_1_1;
        application.apiVersion = requested;
        result = bvk.CreateInstance(&create, NULL, &bvk.instance);
    }
    if (result != VK_SUCCESS) {
        char message[96];
        snprintf(message, sizeof message, "vkCreateInstance failed (VkResult %d)", (int)result);
        bvk_instance_fail(message);
        return;
    }
    bvk.apiVersion = requested;
#define BVK_LOAD_INSTANCE(name) bvk.name = (PFN_vk##name)bvk.GetInstanceProcAddr(bvk.instance, "vk" #name);
    BVK_INSTANCE_FUNCTIONS(BVK_LOAD_INSTANCE)
    BVK_INSTANCE_EXTENSION_FUNCTIONS(BVK_LOAD_INSTANCE)
#if defined(_WIN32)
    BVK_LOAD_INSTANCE(CreateWin32SurfaceKHR)
#elif defined(__ANDROID__)
    BVK_LOAD_INSTANCE(CreateAndroidSurfaceKHR)
#elif defined(__linux__)
    BVK_LOAD_INSTANCE(CreateWaylandSurfaceKHR)
#endif
#undef BVK_LOAD_INSTANCE
#define BVK_REQUIRE_INSTANCE(name) \
    if (bvk.name == NULL) { \
        bvk_instance_fail("the Vulkan instance has no vk" #name); \
        return; \
    }
    BVK_INSTANCE_FUNCTIONS(BVK_REQUIRE_INSTANCE)
#undef BVK_REQUIRE_INSTANCE

    if (debug && bvk.CreateDebugUtilsMessengerEXT != NULL) {
        VkDebugUtilsMessengerCreateInfoEXT messenger = {
            .sType = VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT,
            .messageSeverity = VK_DEBUG_UTILS_MESSAGE_SEVERITY_WARNING_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT,
            .messageType = VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT,
            .pfnUserCallback = bvk_debug_report,
        };
        bvk.CreateDebugUtilsMessengerEXT(bvk.instance, &messenger, NULL, &bvk.messenger);
    }

    bvk.physicalDeviceCount = BVK_MAX_PHYSICAL_DEVICES;
    result = bvk.EnumeratePhysicalDevices(bvk.instance, &bvk.physicalDeviceCount, bvk.physicalDevices);
    if (result != VK_SUCCESS && result != VK_INCOMPLETE) {
        bvk.physicalDeviceCount = 0;
        bvk_instance_fail("vkEnumeratePhysicalDevices failed");
        return;
    }
    if (bvk.physicalDeviceCount == 0) {
        bvk_instance_fail("the Vulkan loader lists no device");
        return;
    }
    bvk.ready = true;
}

#if defined(_WIN32)
static INIT_ONCE bvk_once = INIT_ONCE_STATIC_INIT;

static BOOL CALLBACK bvk_once_run(PINIT_ONCE once, PVOID parameter, PVOID* context) {
    (void)once;
    (void)parameter;
    (void)context;
    bvk_instance_create();
    return TRUE;
}

/* Whether the instance exists, creating it on first use. Any thread. */
static bool bvk_instance_ready(void) {
    InitOnceExecuteOnce(&bvk_once, bvk_once_run, NULL, NULL);
    return bvk.ready;
}
#else
static pthread_once_t bvk_once = PTHREAD_ONCE_INIT;

/* Whether the instance exists, creating it on first use. Any thread. */
static bool bvk_instance_ready(void) {
    pthread_once(&bvk_once, bvk_instance_create);
    return bvk.ready;
}
#endif

#endif /* BTRC_GPU_VULKAN_API_H */
