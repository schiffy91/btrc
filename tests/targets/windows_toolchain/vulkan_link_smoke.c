/* Open and identify a real device through the same driver table as the app. */
#include "btrc_gpu_driver.h"
#include <stdio.h>

int main(void) {
    const BtrcGpuDriver *driver = btrc_gpu_vulkan_driver();
    BtrcGpuDeviceDescriptor descriptor = {0};
    descriptor.backend = BTRC_GPU_BACKEND_VULKAN;
    descriptor.deviceIndex = -1;
    BtrcGpuError error = {0};
    BtrcGpuDevice *device = driver->device_open(&descriptor, &error);
    if (!device) { fprintf(stderr, "Vulkan device open failed: %s\n", error.message); return 2; }
    BtrcGpuDeviceInfo info = {0};
    driver->device_info(device, &info);
    driver->device_close(device);
    printf("{\"device_opened\":true,\"backend\":%u}\n", (unsigned)info.backend);
    return info.backend == BTRC_GPU_BACKEND_VULKAN ? 0 : 2;
}
