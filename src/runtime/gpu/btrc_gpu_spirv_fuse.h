#ifndef BTRC_GPU_SPIRV_FUSE_H
#define BTRC_GPU_SPIRV_FUSE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "btrc_gpu_driver.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Stitch one or more SPIR-V 1.5 stage modules described by descriptor into
 * a single SPIR-V 1.5 GLCompute binary suitable for vkCreateShaderModule.
 * On success returns true and writes a heap-allocated word array to *outWords
 * (caller releases with free()) and its word count to *outWordCount. */
bool btrc_gpu_spirv_fuse(
    const BtrcGpuFusedDescriptor* descriptor,
    uint32_t** outWords,
    size_t* outWordCount,
    BtrcGpuError* error);

#ifdef __cplusplus
}
#endif

#endif
