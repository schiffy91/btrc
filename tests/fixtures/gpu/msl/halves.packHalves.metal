#include <metal_stdlib>

using namespace metal;

struct packHalves_GpuUniforms {
    uint btrc_dispatch[4];
};

kernel void btrc_packHalves(
    constant packHalves_GpuUniforms& uniforms [[buffer(0)]],
    const device float* source [[buffer(1)]],
    device half* halves [[buffer(2)]],
    device bfloat* brains [[buffer(3)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const float __v9 = source[__v2];
    const half __v11 = half(__v9);
    halves[__v2] = __v11;
    const bfloat __v13 = bfloat(__v9);
    brains[__v2] = __v13;
    return;
}
