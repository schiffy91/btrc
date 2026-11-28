#include <metal_stdlib>

using namespace metal;

struct Scale {
    float factor;
    float3 offset;
};

struct saxpy_GpuUniforms {
    uint btrc_dispatch[4];
    uint btrc_length_y;
    Scale scale;
};

kernel void btrc_saxpy(
    constant saxpy_GpuUniforms& uniforms [[buffer(0)]],
    const device float* x [[buffer(1)]],
    device float* y [[buffer(2)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const float __v9 = x[__v2];
    const float __v11 = y[__v2];
    const float __v14 = uniforms.scale.factor;
    const float __v15 = __v14 * __v9;
    const float __v16 = __v15 + __v11;
    const float __v19 = uniforms.scale.offset.z;
    const float __v20 = __v16 + __v19;
    y[__v2] = __v20;
    return;
}
