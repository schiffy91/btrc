/* Backend selection (docs/design/gpu-native.md, section 5.2, and coordinator
 * amendment A2): the platform default before the table order, CUDA only on
 * request, no fallback once a backend is named, the BTRC_GPU_BACKEND
 * environment variable, and tables of another ABI. */
#if !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "front_test.h"

static bool vulkan_present = false;
static bool metal_present = true;
static bool cuda_present = true;

static bool vulkan_available(void) { return vulkan_present; }
static bool metal_available(void) { return metal_present; }
static bool cuda_available(void) { return cuda_present; }

static BtrcGpuDriver vulkan_driver;
static BtrcGpuDriver metal_driver;
static BtrcGpuDriver cuda_driver;
static const BtrcGpuDriver* drivers[3];

/* Three stand-ins that behave like the fake but answer to other names. */
static void install(void) {
    btrc_gpu_fake_reset();
    vulkan_driver = *btrc_gpu_fake_driver();
    vulkan_driver.backend = BTRC_GPU_BACKEND_VULKAN;
    vulkan_driver.name = "vulkan";
    vulkan_driver.available = vulkan_available;
    metal_driver = *btrc_gpu_fake_driver();
    metal_driver.backend = BTRC_GPU_BACKEND_METAL;
    metal_driver.name = "metal";
    metal_driver.available = metal_available;
    cuda_driver = *btrc_gpu_fake_driver();
    cuda_driver.backend = BTRC_GPU_BACKEND_CUDA;
    cuda_driver.name = "cuda";
    cuda_driver.available = cuda_available;
    drivers[0] = &vulkan_driver;
    drivers[1] = &metal_driver;
    drivers[2] = &cuda_driver;
    btrc_gpu_override_backends(drivers, 3u);
}

static BtrcGpuDeviceDescriptor descriptor_for(uint32_t backend) {
    BtrcGpuDeviceDescriptor descriptor;
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.backend = backend;
    descriptor.deviceIndex = -1;
    return descriptor;
}

/* Opens a device and returns the backend it runs on, or 0 with `error`. */
static uint32_t opened_backend(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuDeviceInfo info;
    BtrcGpuDevice* device = btrc_gpu_device_open(descriptor, error);
    if (device == NULL) { return 0u; }
    btrc_gpu_device_info(device, &info);
    btrc_gpu_device_close(device);
    return info.backend;
}

static void test_table_order(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_AUTO);
    BtrcGpuError error;
    (void)unsetenv("BTRC_GPU_BACKEND");
    install();
    memset(&error, 0, sizeof error);
    /* Vulkan is first but absent, so the next available backend wins. */
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    vulkan_present = true;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    CHECK(btrc_gpu_available(BTRC_GPU_BACKEND_AUTO));
    CHECK(btrc_gpu_available(BTRC_GPU_BACKEND_VULKAN));
    CHECK(btrc_gpu_available(BTRC_GPU_BACKEND_METAL));
    vulkan_present = false;
    printf("PASS table order\n");
}

/* AUTO tries the platform default (gpu.toml, through the generated
 * btrc_gpu_backend_defaults.h) before the table order. A replaced table has
 * none until a test names one. */
static void test_platform_default(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_AUTO);
    BtrcGpuError error;
    (void)unsetenv("BTRC_GPU_BACKEND");
    install();
    memset(&error, 0, sizeof error);
    vulkan_present = true;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    btrc_gpu_override_default_backend(BTRC_GPU_BACKEND_METAL);
    /* The default wins over an earlier row. */
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    /* A default that cannot open a device falls back to the table order. */
    metal_present = false;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    metal_present = true;
    /* A default the table does not hold, and CUDA, are passed over. */
    btrc_gpu_override_backends(drivers, 1u);
    btrc_gpu_override_default_backend(BTRC_GPU_BACKEND_METAL);
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    btrc_gpu_override_default_backend(BTRC_GPU_BACKEND_CUDA);
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    install();
    /* The environment and the descriptor still come first. */
    btrc_gpu_override_default_backend(BTRC_GPU_BACKEND_METAL);
    descriptor.backend = BTRC_GPU_BACKEND_VULKAN;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    descriptor.backend = BTRC_GPU_BACKEND_AUTO;
    (void)setenv("BTRC_GPU_BACKEND", "vulkan", 1);
    install();
    btrc_gpu_override_default_backend(BTRC_GPU_BACKEND_METAL);
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    (void)unsetenv("BTRC_GPU_BACKEND");
    /* Replacing the table again clears the default. */
    install();
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_VULKAN);
    vulkan_present = false;
    printf("PASS platform default\n");
}

static void test_cuda_only_on_request(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_AUTO);
    BtrcGpuSurfaceSource source = {BTRC_GPU_SURFACE_METAL_LAYER, 0u, &source, NULL};
    BtrcGpuError error;
    install();
    memset(&error, 0, sizeof error);
    metal_present = false;
    /* Only CUDA is left, and AUTO does not take it. */
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE);
    descriptor.preferCompute = true;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_CUDA);
    metal_present = true;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_CUDA);
    /* A device that must present cannot be CUDA. */
    descriptor.compatibleSurface = &source;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    descriptor.compatibleSurface = NULL;
    cuda_present = false;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    cuda_present = true;
    printf("PASS cuda only on request\n");
}

static void test_named_backend_has_no_fallback(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_VULKAN);
    BtrcGpuError error;
    install();
    memset(&error, 0, sizeof error);
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE && strstr(error.message, "vulkan") != NULL);
    btrc_gpu_override_backends(drivers, 1u);
    descriptor.backend = BTRC_GPU_BACKEND_METAL;
    memset(&error, 0, sizeof error);
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE && strstr(error.message, "not part of this build") != NULL);
    install();
    descriptor.backend = BTRC_GPU_BACKEND_CUDA;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_CUDA);
    descriptor.backend = 99u;
    memset(&error, 0, sizeof error);
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_INVALID_ARGUMENT);
    printf("PASS named backend\n");
}

static void test_environment(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_AUTO);
    BtrcGpuError error;
    memset(&error, 0, sizeof error);
    (void)setenv("BTRC_GPU_BACKEND", "cuda", 1);
    install();
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_CUDA);
    /* Read once per process: a later change is not seen. */
    (void)setenv("BTRC_GPU_BACKEND", "metal", 1);
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_CUDA);
    /* The descriptor's own choice comes first. */
    descriptor.backend = BTRC_GPU_BACKEND_METAL;
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    descriptor.backend = BTRC_GPU_BACKEND_AUTO;
    /* Named by the environment, absent on the machine: no fallback. */
    (void)setenv("BTRC_GPU_BACKEND", "vulkan", 1);
    install();
    memset(&error, 0, sizeof error);
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE);
    CHECK(!btrc_gpu_available(BTRC_GPU_BACKEND_AUTO));
    (void)setenv("BTRC_GPU_BACKEND", "opengl", 1);
    install();
    memset(&error, 0, sizeof error);
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE && strstr(error.message, "opengl") != NULL && strstr(error.message, "metal, vulkan, cuda, webgpu and d3d12") != NULL);
    (void)setenv("BTRC_GPU_BACKEND", "", 1);
    install();
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    (void)unsetenv("BTRC_GPU_BACKEND");
    install();
    printf("PASS environment\n");
}

static void test_foreign_abi(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_AUTO);
    BtrcGpuError error;
    install();
    memset(&error, 0, sizeof error);
    vulkan_present = true;
    vulkan_driver.abi = BTRC_GPU_DRIVER_ABI + 1u;
    /* AUTO passes over a table it cannot trust. */
    CHECK(opened_backend(&descriptor, &error) == BTRC_GPU_BACKEND_METAL);
    CHECK(!btrc_gpu_available(BTRC_GPU_BACKEND_VULKAN));
    descriptor.backend = BTRC_GPU_BACKEND_VULKAN;
    CHECK(opened_backend(&descriptor, &error) == 0u);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE && strstr(error.message, "ABI") != NULL);
    vulkan_present = false;
    printf("PASS foreign ABI\n");
}

static void test_descriptor_and_empty_table(void) {
    BtrcGpuDeviceDescriptor descriptor = descriptor_for(BTRC_GPU_BACKEND_AUTO);
    BtrcGpuError error;
    BtrcGpuDeviceInfo info;
    BtrcGpuDevice* device;
    install();
    memset(&error, 0, sizeof error);
    CHECK(btrc_gpu_device_open(NULL, &error) == NULL && error.status == BTRC_GPU_INVALID_ARGUMENT);
    descriptor.deviceIndex = -2;
    CHECK(btrc_gpu_device_open(&descriptor, &error) == NULL && error.status == BTRC_GPU_INVALID_ARGUMENT);
    descriptor.deviceIndex = -1;
    /* A feature the device lacks fails the open with UNSUPPORTED. */
    descriptor.requiredFeatures = BTRC_GPU_FEATURE_BLAS;
    memset(&error, 0, sizeof error);
    CHECK(btrc_gpu_device_open(&descriptor, &error) == NULL);
    CHECK(error.status == BTRC_GPU_UNSUPPORTED && strstr(error.message, "BLAS") != NULL);
    descriptor.requiredFeatures = BTRC_GPU_FEATURE_RENDER;
    device = btrc_gpu_device_open(&descriptor, &error);
    CHECK(device != NULL);
    btrc_gpu_device_info(device, &info);
    /* The front reports the backend of the table it chose. */
    CHECK(info.backend == BTRC_GPU_BACKEND_METAL && strcmp(info.name, "btrc fake GPU") == 0);
    btrc_gpu_device_close(device);
    btrc_gpu_device_close(NULL);
    /* This program is built without platform backends. */
    btrc_gpu_override_backends(NULL, 0u);
    memset(&error, 0, sizeof error);
    descriptor.requiredFeatures = 0u;
    CHECK(btrc_gpu_device_open(&descriptor, &error) == NULL);
    CHECK(error.status == BTRC_GPU_UNAVAILABLE);
    CHECK(!btrc_gpu_available(BTRC_GPU_BACKEND_AUTO));
    printf("PASS descriptor and empty table\n");
}

int main(void) {
    test_table_order();
    test_platform_default();
    test_cuda_only_on_request();
    test_named_backend_has_no_fallback();
    test_environment();
    test_foreign_abi();
    test_descriptor_and_empty_table();
    return front_finish("front_selection");
}
