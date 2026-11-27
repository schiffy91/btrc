#include <metal_stdlib>

using namespace metal;

struct tableLookup_GpuUniforms {
    uint btrc_dispatch[4];
    float table[2048];
};

kernel void btrc_tableLookup(
    constant tableLookup_GpuUniforms& uniforms [[buffer(0)]],
    device float* values [[buffer(1)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const uint __v8 = 2048u;
    const uint __v9 = __v2 % __v8;
    const float __v12 = uniforms.table[__v9];
    values[__v2] = __v12;
    return;
}
