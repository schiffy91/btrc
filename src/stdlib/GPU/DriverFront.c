/* Include the front first so it selects the POSIX interfaces it needs
 * before the SPIR-V implementation includes any system headers. */
#include "../../runtime/gpu/btrc_gpu.c"
#include "../../runtime/gpu/btrc_gpu_spirv_fuse.c"
