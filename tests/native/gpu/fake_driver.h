/* A recording BtrcGpuDriver for tests that need no GPU.
 *
 * The fake implements every member of the table. It keeps real host memory
 * behind every buffer and texture and executes the copies of a batch, in
 * order, when the batch is submitted, so data written through the front can
 * be read back through it. Dispatches, draws and every other command are
 * recorded and otherwise do nothing; a render pass that clears an attachment
 * of a plain 8-bit or 32-bit float format writes the clear value.
 *
 * It reports itself as BTRC_GPU_BACKEND_METAL with the name "fake", so a
 * shader descriptor needs an MSL_SOURCE payload to pass the front. Its device
 * is named "btrc fake GPU".
 *
 * Fences follow `btrc_gpu_fake_set_fence_mode`. `fence_wait` and
 * `device_wait_idle` block on a condition variable against a monotonic
 * deadline and are safe from any thread, as the driver header requires. The
 * controls and queries below are safe from any thread too.
 *
 * The including file may provide btrc_gpu_driver.h itself (a test package
 * that copies this file next to a header of its own does); otherwise it is
 * found on the include path, which is src/runtime/gpu.
 */
#ifndef BTRC_GPU_FAKE_DRIVER_H
#define BTRC_GPU_FAKE_DRIVER_H

#include <stdbool.h>
#include <stdint.h>

#ifndef BTRC_GPU_DRIVER_H
#include "btrc_gpu_driver.h"
#endif

#ifdef __cplusplus
extern "C" {
#endif

const BtrcGpuDriver* btrc_gpu_fake_driver(void);

/* Resets the fake, then makes it the only backend the front selects from
 * (`btrc_gpu_override_backends`). */
void btrc_gpu_fake_install(void);

/* Clears the log and the call counts, signals every pending fence and
 * restores the default availability, fence mode, features, color spaces and
 * limits. */
void btrc_gpu_fake_reset(void);

void btrc_gpu_fake_set_available(bool available);

/* How the fence of every later submit behaves. 0: signaled at submit (the
 * default). 1: pending until `btrc_gpu_fake_release_fences`. 2: failed, with
 * the message "fake fence failure". */
void btrc_gpu_fake_set_fence_mode(uint32_t mode);

/* Every pending fence signals; waiters wake. */
void btrc_gpu_fake_release_fences(void);

/* A BtrcGpuFeature mask. The default is every feature except BLAS,
 * HOST_NO_COPY and UNIFIED_MEMORY. */
void btrc_gpu_fake_set_features(uint32_t features);

/* The color spaces every surface presents and reports: bit
 * (1 << BtrcGpuColorSpace) for each. The default is DEFAULT and SRGB;
 * `surface_configure` refuses any other space that is not set. */
void btrc_gpu_fake_set_color_spaces(uint32_t colorSpaces);

void btrc_gpu_fake_set_limits(uint32_t maxTextureDimension2D, uint32_t maxTextureDimension3D, uint32_t maxTextureArrayLayers, uint64_t maxBufferSize, uint64_t maxBufferBindingSize, uint64_t totalMemory);

/* Calls of one table member since the last reset, by its name in
 * BtrcGpuDriver ("batch_dispatch"). NULL counts every member; an unknown
 * name counts zero. */
uint32_t btrc_gpu_fake_call_count(const char* member);

/* One line per call since the last reset: "member key=value ...". The text
 * is valid until the next call into the fake. */
const char* btrc_gpu_fake_log(void);

/* The workgroup counts of the last `batch_dispatch`: axis 0, 1 or 2. */
uint32_t btrc_gpu_fake_last_groups(uint32_t axis);

/* When true, `render_pipeline_create` rejects descriptors whose vertex or
 * pixel specialization values are all zero. */
void btrc_gpu_fake_set_reject_zero_specialization(bool reject);

#ifdef __cplusplus
}
#endif

#endif /* BTRC_GPU_FAKE_DRIVER_H */
