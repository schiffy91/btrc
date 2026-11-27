#include <metal_stdlib>

using namespace metal;

struct mulAdd_GpuUniforms {
    uint btrc_dispatch[4];
};

kernel void btrc_mulAdd(
    constant mulAdd_GpuUniforms& uniforms [[buffer(0)]],
    const device float* a [[buffer(1)]],
    const device float* b [[buffer(2)]],
    const device float* c [[buffer(3)]],
    device float* separate [[buffer(4)]],
    device float* fused [[buffer(5)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const float __v9 = a[__v2];
    const float __v11 = b[__v2];
    const float __v13 = c[__v2];
    const float __v14 = __v9 * __v11;
    const float __v16 = __v14 + __v13;
    separate[__v2] = __v16;
    const float __v18 = fma(__v9, __v11, __v13);
    fused[__v2] = __v18;
    return;
}
