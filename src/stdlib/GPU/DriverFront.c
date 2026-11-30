#include "../../runtime/gpu/btrc_gpu_spirv_fuse.c"
/* The driver front as a unit of the GPU package. A package's native sources
 * must lie inside its root, and the front lives with the runtime
 * (src/runtime/gpu/btrc_gpu.c), so this unit is the front and holds no code
 * of its own. */
#include "../../runtime/gpu/btrc_gpu.c"
