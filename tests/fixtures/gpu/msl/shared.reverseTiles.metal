#include <metal_stdlib>

using namespace metal;

struct reverseTiles_GpuUniforms {
    uint btrc_dispatch[4];
    uint btrc_length_values;
};

kernel void btrc_reverseTiles(
    constant reverseTiles_GpuUniforms& uniforms [[buffer(0)]],
    device float* values [[buffer(1)]],
    uint3 __global_id [[thread_position_in_grid]],
    uint3 __local_id [[thread_position_in_threadgroup]]) {
    threadgroup float tile[64];
    const uint __v2 = __global_id.x;
    const uint __v4 = __local_id.x;
    const uint __v6 = uniforms.btrc_length_values;
    const bool __v7 = __v2 < __v6;
    if (__v7) {
        const float __v10 = values[__v2];
        tile[__v4] = __v10;
    } else {
        const float __v12 = 0x0p+0f;
        tile[__v4] = __v12;
    }
    threadgroup_barrier(mem_flags::mem_threadgroup);
    const uint __v13 = 63u;
    const uint __v14 = __v13 - __v4;
    const float __v16 = tile[__v14];
    if (__v7) {
        values[__v2] = __v16;
    }
    return;
}
