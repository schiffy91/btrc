#include <metal_stdlib>

using namespace metal;

struct applyPoly_GpuUniforms {
    uint btrc_dispatch[4];
};

static float square(float x) {
    const float __v2 = x * x;
    return __v2;
}

static float poly(float x, int seed) {
    int mixed;
    const int __v2 = 1664525;
    const int __v3 = int(uint(seed) * uint(__v2));
    const int __v4 = 1013904223;
    const int __v5 = int(uint(__v3) + uint(__v4));
    mixed = __v5;
    const int __v8 = mixed;
    const int __v9 = 255;
    const int __v10 = __v8 & __v9;
    const float __v12 = square(x);
    const float __v13 = float(__v10);
    const float __v14 = __v12 + __v13;
    return __v14;
}

kernel void btrc_applyPoly(
    constant applyPoly_GpuUniforms& uniforms [[buffer(0)]],
    device float* values [[buffer(1)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const float __v9 = values[__v2];
    const int __v10 = int(__v2);
    const float __v11 = poly(__v9, __v10);
    values[__v2] = __v11;
    return;
}
