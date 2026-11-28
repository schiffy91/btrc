/* btrc native GPU driver: what the front offers a backend besides the table.
 *
 * `btrc_gpu_driver.h` is the whole contract between generated C, Library.GPU
 * and a backend. This header is not part of it. It exists for two callers:
 *
 *   1. A backend's own interop entry points, which receive the front handles
 *      Library.GPU holds and need the backend object behind one, or hand the
 *      front an object they opened outside `device_open` and `surface_create`.
 *      The wgpu backend's legacy interop (src/stdlib/GPU/Wgpu/WgpuInterop.h)
 *      is the only such caller today.
 *   2. Tests, which replace the platform's backend table with a recording
 *      driver (tests/native/gpu/fake_driver.h).
 *
 * Strict C11; compiles with -pedantic-errors -Wall -Wextra.
 */
#ifndef BTRC_GPU_BACKEND_ACCESS_H
#define BTRC_GPU_BACKEND_ACCESS_H

#include "btrc_gpu_driver.h"

#ifdef __cplusplus
extern "C" {
#endif

/* The backend's object behind a front handle. NULL when the handle is NULL or
 * its device runs a backend other than `backend` (a BtrcGpuBackend). The
 * result is borrowed and lives as long as the front handle. */
BtrcGpuDevice* btrc_gpu_backend_device(BtrcGpuDevice* device, uint32_t backend);
BtrcGpuBuffer* btrc_gpu_backend_buffer(BtrcGpuBuffer* buffer, uint32_t backend);
BtrcGpuTexture* btrc_gpu_backend_texture(BtrcGpuTexture* texture, uint32_t backend);
BtrcGpuSampler* btrc_gpu_backend_sampler(BtrcGpuSampler* sampler, uint32_t backend);
BtrcGpuBatch* btrc_gpu_backend_batch(BtrcGpuBatch* batch, uint32_t backend);
BtrcGpuSurface* btrc_gpu_backend_surface(BtrcGpuSurface* surface, uint32_t backend);

/* Wraps a device the backend opened itself, as `btrc_gpu_device_open` wraps
 * the result of `driver->device_open`. The front takes ownership of
 * `backendDevice`: on failure it closes it through the driver and returns
 * NULL with the error filled. */
BtrcGpuDevice* btrc_gpu_device_adopt(const BtrcGpuDriver* driver, BtrcGpuDevice* backendDevice, BtrcGpuError* error);

/* The same for a surface the backend made from an object of its own API.
 * `device` is a front handle of that backend. On failure the front destroys
 * `backendSurface` through the driver. */
BtrcGpuSurface* btrc_gpu_surface_adopt(BtrcGpuDevice* device, BtrcGpuSurface* backendSurface, BtrcGpuError* error);

/* Tests only. Replaces the platform's backend table for the rest of the
 * process: selection (`btrc_gpu_available`, `btrc_gpu_device_open`) then sees
 * exactly `drivers`, in that order. The array and the tables must outlive
 * every later call. `count` zero restores the platform table. Not thread-safe:
 * call it before any device is opened. It also discards the cached value of
 * the BTRC_GPU_BACKEND environment variable, which is read again at the next
 * selection. A replaced table has no platform default (AUTO follows its
 * order alone); restoring the platform table restores the default. */
void btrc_gpu_override_backends(const BtrcGpuDriver* const* drivers, uint32_t count);

/* Tests only. The BtrcGpuBackend that AUTO tries before the table order, as
 * the platform default of btrc_gpu_backend_defaults.h is for the platform
 * table; BTRC_GPU_BACKEND_AUTO for none. Same threading rule as above. */
void btrc_gpu_override_default_backend(uint32_t backend);

#ifdef __cplusplus
}
#endif

#endif /* BTRC_GPU_BACKEND_ACCESS_H */
