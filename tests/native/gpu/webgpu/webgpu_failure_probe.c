/* Drives the WebGPU backend's driver table directly, for the two paths a
 * btrc program cannot reach. A shader the browser refuses: the compilers only
 * emit WGSL that compiles, so this probe hands the driver text that does not.
 * A lost device: the probe has the page destroy the browser's device behind
 * the driver's back, which is how a browser reports any loss.
 *
 * tests/unit/python/test_gpu_webgpu_driver.py builds this with emcc beside
 * src/stdlib/GPU/Web/WebGPUDriver.c and runs it in headless Chrome. It prints
 * one line per check and BTRC_WEB_EXIT with the status, which the harness's
 * page reports on. Strict C11. */
#include "btrc_gpu_driver.h"

#include <emscripten.h>
#include <stdio.h>
#include <string.h>

const BtrcGpuDriver* btrc_gpu_webgpu_driver(void);

static const char brokenText[] = "@compute @workgroup_size(1) fn run() { let value: u32 = missing; }";
static const char validText[] = "@compute @workgroup_size(1) fn run() { }";

static BtrcGpuShaderDescriptor compute_shader(const char* name, const BtrcGpuShaderPayload* payload) {
    BtrcGpuShaderDescriptor shader;
    memset(&shader, 0, sizeof shader);
    shader.abi = BTRC_GPU_DRIVER_ABI;
    shader.stage = BTRC_GPU_STAGE_COMPUTE;
    shader.name = name;
    shader.payloads = payload;
    shader.payloadCount = 1u;
    shader.dispatchShape = BTRC_GPU_DISPATCH_GROUPS;
    shader.workgroupSize[0] = 1u;
    shader.workgroupSize[1] = 1u;
    shader.workgroupSize[2] = 1u;
    return shader;
}

static int probe(void) {
    const BtrcGpuDriver* driver = btrc_gpu_webgpu_driver();
    const BtrcGpuShaderPayload brokenPayload = {BTRC_GPU_PAYLOAD_WGSL, 0u, brokenText, sizeof brokenText, "run"};
    const BtrcGpuShaderPayload validPayload = {BTRC_GPU_PAYLOAD_WGSL, 0u, validText, sizeof validText, "run"};
    const BtrcGpuShaderDescriptor broken = compute_shader("broken", &brokenPayload);
    const BtrcGpuShaderDescriptor valid = compute_shader("valid", &validPayload);
    BtrcGpuDeviceDescriptor descriptor;
    BtrcGpuError error;
    BtrcGpuDevice* device;
    BtrcGpuPipeline* pipeline;
    BtrcGpuBatch* batch;
    int failures = 0;
    if (!driver->available()) {
        printf("SKIP: requires a GPU device\n");
        return 77;
    }
    memset(&descriptor, 0, sizeof descriptor);
    descriptor.backend = BTRC_GPU_BACKEND_WEBGPU;
    descriptor.deviceIndex = -1;
    memset(&error, 0, sizeof error);
    device = driver->device_open(&descriptor, &error);
    if (device == NULL) {
        printf("FAIL: no device: %s\n", error.message);
        return 1;
    }
    memset(&error, 0, sizeof error);
    pipeline = driver->compute_pipeline_create(device, &broken, &error);
    printf("broken shader: pipeline %s status %u\n", pipeline == NULL ? "none" : "made", (unsigned)error.status);
    printf("message: %s\n", error.message);
    if (pipeline != NULL || error.status != BTRC_GPU_SHADER_REJECTED || strstr(error.message, "missing") == NULL) { failures++; }
    if (pipeline != NULL) { driver->pipeline_destroy(pipeline); }
    /* The device is still usable after a refusal. */
    memset(&error, 0, sizeof error);
    pipeline = driver->compute_pipeline_create(device, &valid, &error);
    printf("valid shader: pipeline %s status %u %s\n", pipeline == NULL ? "none" : "made", (unsigned)error.status, error.message);
    if (pipeline == NULL) { failures++; } else { driver->pipeline_destroy(pipeline); }
    /* The driver keeps its devices in Module.btrcGpu.objects. The loss
     * reaches it through the device's `lost` promise, which settles only
     * once the program yields to the page. */
    emscripten_run_script("Module.btrcGpu.objects.forEach(function(o) { if (o && o.kind === 'device') { o.device.destroy(); } });");
    emscripten_sleep(100);
    memset(&error, 0, sizeof error);
    batch = driver->batch_begin(device, &error);
    printf("lost device: batch %s status %u\n", batch == NULL ? "none" : "made", (unsigned)error.status);
    printf("loss: %s\n", error.message);
    if (batch != NULL || error.status != BTRC_GPU_DEVICE_LOST) { failures++; }
    if (batch != NULL) { driver->batch_discard(batch); }
    driver->device_close(device);
    printf(failures == 0 ? "PASS: webgpu_failure_probe\n" : "FAIL: webgpu_failure_probe\n");
    return failures == 0 ? 0 : 1;
}

int main(void) {
    int status = probe();
    printf("BTRC_WEB_EXIT %d\n", status);
    return status;
}
