/* The native driver's Vulkan loader resolves queue presentation through two
 * dispatch tables. Use the loader's device-independent trampolines so any
 * window and device still dispatches through its own ICD. */
#ifndef BTRC_TEST_VULKAN_PRESENT_H
#define BTRC_TEST_VULKAN_PRESENT_H
#include "GPU/Vulkan/khronos/vulkan_core.h"
#include <assert.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>

static void observedPresent(VkSurfaceKHR surface);
static PFN_vkGetInstanceProcAddr instanceProc;
static PFN_vkGetDeviceProcAddr deviceProc;
static PFN_vkQueuePresentKHR queuePresent;
static PFN_vkCreateSwapchainKHR createSwapchain;
static PFN_vkDestroySwapchainKHR destroySwapchain;

struct ObservedSwapchain {
    VkSwapchainKHR swapchain;
    VkSurfaceKHR surface;
    struct ObservedSwapchain *next;
};
static pthread_mutex_t surfaceLock = PTHREAD_MUTEX_INITIALIZER;
static struct ObservedSwapchain *surfaces;

static VKAPI_ATTR VkResult VKAPI_CALL observeCreateSwapchain(VkDevice device, const VkSwapchainCreateInfoKHR *info,
        const VkAllocationCallbacks *allocator, VkSwapchainKHR *swapchain) {
    VkResult result = createSwapchain(device, info, allocator, swapchain);
    if (result == VK_SUCCESS) {
        struct ObservedSwapchain *entry = malloc(sizeof *entry);
        assert(entry != NULL);
        pthread_mutex_lock(&surfaceLock);
        *entry = (struct ObservedSwapchain){ *swapchain, info->surface, surfaces };
        surfaces = entry;
        pthread_mutex_unlock(&surfaceLock);
    }
    return result;
}

static VKAPI_ATTR void VKAPI_CALL observeDestroySwapchain(VkDevice device, VkSwapchainKHR swapchain,
        const VkAllocationCallbacks *allocator) {
    pthread_mutex_lock(&surfaceLock);
    struct ObservedSwapchain **slot = &surfaces;
    while (*slot && (*slot)->swapchain != swapchain) slot = &(*slot)->next;
    if (*slot) {
        struct ObservedSwapchain *entry = *slot;
        *slot = entry->next;
        free(entry);
    }
    pthread_mutex_unlock(&surfaceLock);
    destroySwapchain(device, swapchain, allocator);
}

static VKAPI_ATTR VkResult VKAPI_CALL observeQueuePresent(VkQueue queue, const VkPresentInfoKHR *info) {
    VkResult result = queuePresent(queue, info);
    for (uint32_t i = 0; i < info->swapchainCount; i++) {
        VkResult status = info->pResults ? info->pResults[i] : result;
        if (status == VK_SUCCESS || status == VK_SUBOPTIMAL_KHR) {
            pthread_mutex_lock(&surfaceLock);
            struct ObservedSwapchain *entry = surfaces;
            while (entry && entry->swapchain != info->pSwapchains[i]) entry = entry->next;
            assert(entry != NULL);
            VkSurfaceKHR surface = entry->surface;
            pthread_mutex_unlock(&surfaceLock);
            observedPresent(surface);
        }
    }
    return result;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL observeDeviceProc(VkDevice device, const char *name) {
    PFN_vkVoidFunction fn = deviceProc(device, name);
    if (fn && queuePresent && createSwapchain && destroySwapchain) {
        if (strcmp(name, "vkCreateSwapchainKHR") == 0) return (PFN_vkVoidFunction)observeCreateSwapchain;
        if (strcmp(name, "vkDestroySwapchainKHR") == 0) return (PFN_vkVoidFunction)observeDestroySwapchain;
        if (strcmp(name, "vkQueuePresentKHR") == 0) return (PFN_vkVoidFunction)observeQueuePresent;
    }
    return fn;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL observeInstanceProc(VkInstance instance, const char *name) {
    PFN_vkVoidFunction fn = instanceProc(instance, name);
    if (fn && deviceProc && strcmp(name, "vkGetDeviceProcAddr") == 0) return (PFN_vkVoidFunction)observeDeviceProc;
    return fn;
}

void *__real_dlsym(void *library, const char *name);
void *__wrap_dlsym(void *library, const char *name) {
    void *symbol = __real_dlsym(library, name);
    if (symbol && strcmp(name, "vkGetInstanceProcAddr") == 0) {
        void *device = __real_dlsym(library, "vkGetDeviceProcAddr");
        void *present = __real_dlsym(library, "vkQueuePresentKHR");
        void *create = __real_dlsym(library, "vkCreateSwapchainKHR");
        void *destroy = __real_dlsym(library, "vkDestroySwapchainKHR");
        _Static_assert(sizeof symbol == sizeof instanceProc, "function pointer representation");
        memcpy(&instanceProc, &symbol, sizeof instanceProc);
        memcpy(&deviceProc, &device, sizeof deviceProc);
        memcpy(&queuePresent, &present, sizeof queuePresent);
        memcpy(&createSwapchain, &create, sizeof createSwapchain);
        memcpy(&destroySwapchain, &destroy, sizeof destroySwapchain);
        PFN_vkGetInstanceProcAddr observer = observeInstanceProc;
        memcpy(&symbol, &observer, sizeof symbol);
    }
    return symbol;
}
#endif
