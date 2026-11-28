/* Legacy interop of the wgpu backend. REMOVED WITH THE WGSL-STRING CLASSES
 * (slice 3F-a; coordinator amendment A3).
 *
 * The WGSL-string classes of Library.GPU (GPUProgram, GPUComputeProgram,
 * GPUBindLayout, GPUBindResources, GPUUniformBuffer, GPUStorageBuffer, the
 * old GPUTexture, GPUImageTexture, GPUOffscreenTarget) and the UI providers
 * that still feed them speak webgpu.h directly. They share one wgpu device
 * with the driver through the functions below, which WgpuDriver.c defines.
 * Nothing else may call them, and no other backend has an equivalent.
 *
 * Every BtrcGpu* parameter is a FRONT handle (what Library.GPU holds). A
 * function given a handle of another backend returns NULL or
 * WGPUTextureFormat_Undefined and does nothing.
 *
 * Threading follows btrc_gpu_driver.h: one thread at a time per device.
 */
#ifndef BTRC_GPU_WGPU_INTEROP_H
#define BTRC_GPU_WGPU_INTEROP_H

#include <webgpu.h>

#include "../../../runtime/gpu/btrc_gpu_driver.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Opens a wgpu device on an instance the caller made, so a WGPUSurface made
 * from that instance can be presented to. `compatibleSurface` may be NULL.
 * Requests the adapter's maximum limits like `device_open`. Blocks, for at
 * most 30 seconds. The device retains the instance and the adapter. */
BtrcGpuDevice* btrc_gpu_wgpu_device_open_on(WGPUInstance instance, WGPUSurface compatibleSurface, BtrcGpuError* error);

/* Each returns a new reference the caller releases, or NULL. */
WGPUInstance btrc_gpu_wgpu_device_instance(BtrcGpuDevice* device);
WGPUAdapter btrc_gpu_wgpu_device_adapter(BtrcGpuDevice* device);
WGPUDevice btrc_gpu_wgpu_device_handle(BtrcGpuDevice* device);
WGPUQueue btrc_gpu_wgpu_device_queue(BtrcGpuDevice* device);

/* Wraps a surface the caller made from the device's instance. The result is
 * an ordinary BtrcGpuSurface: configure, acquire, present and destroy it
 * through the front. The backend retains `surface` until then. */
BtrcGpuSurface* btrc_gpu_wgpu_surface_adopt(BtrcGpuDevice* device, WGPUSurface surface, BtrcGpuError* error);

/* Borrowed objects behind front handles, valid while the handle is. */
WGPUBuffer btrc_gpu_wgpu_buffer(BtrcGpuBuffer* buffer);
WGPUTexture btrc_gpu_wgpu_texture(BtrcGpuTexture* texture);
/* The view the backend binds for sampling: the whole texture in its own
 * dimension (2D, 2D array or 3D), every mip level. */
WGPUTextureView btrc_gpu_wgpu_texture_view(BtrcGpuTexture* texture);
/* A 2D view of one array layer (or the only layer of a 2D texture), mip
 * level 0: what a render pass attaches. Cached and owned by the texture. */
WGPUTextureView btrc_gpu_wgpu_texture_layer_view(BtrcGpuTexture* texture, uint32_t layer);
WGPUSampler btrc_gpu_wgpu_sampler(BtrcGpuSampler* sampler);

/* The batch's command encoder, for raw commands recorded in order with the
 * driver's. Ends the backend's open compute pass first. NULL while a driver
 * render pass is open, after submit, and for another backend. A raw pass the
 * caller begins on it must be ended before the next driver command. */
WGPUCommandEncoder btrc_gpu_wgpu_batch_encoder(BtrcGpuBatch* batch);
/* The batch's open driver render pass, or NULL. Raw draws recorded on it
 * leave the pipeline and bind groups the driver set undefined: the driver
 * sets both again at its next draw. */
WGPURenderPassEncoder btrc_gpu_wgpu_batch_render_pass(BtrcGpuBatch* batch);

/* BtrcGpuFormat to and from WGPUTextureFormat. Unknown values map to
 * WGPUTextureFormat_Undefined and BTRC_GPU_FORMAT_UNDEFINED. Any thread. */
WGPUTextureFormat btrc_gpu_wgpu_format_to_native(uint32_t format);
uint32_t btrc_gpu_wgpu_format_from_native(WGPUTextureFormat format);

#ifdef __cplusplus
}
#endif

#endif /* BTRC_GPU_WGPU_INTEROP_H */
