#include <metal_stdlib>

using namespace metal;

struct unpackHalves_GpuUniforms {
    uint btrc_dispatch[4];
};

kernel void btrc_unpackHalves(
    constant unpackHalves_GpuUniforms& uniforms [[buffer(0)]],
    const device half* halves [[buffer(1)]],
    const device bfloat* brains [[buffer(2)]],
    device float* wide [[buffer(3)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const half __v9 = halves[__v2];
    const float __v10 = float(__v9);
    const bfloat __v12 = brains[__v2];
    const float __v13 = float(__v12);
    const float __v15 = __v10 + __v13;
    wide[__v2] = __v15;
    return;
}
