#include <metal_stdlib>

using namespace metal;

struct histogram_GpuUniforms {
    uint btrc_dispatch[4];
    uint btrc_length_bins;
};

kernel void btrc_histogram(
    constant histogram_GpuUniforms& uniforms [[buffer(0)]],
    const device uint* samples [[buffer(1)]],
    device atomic_uint* bins [[buffer(2)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const uint __v9 = samples[__v2];
    const uint __v11 = uniforms.btrc_length_bins;
    const uint __v12 = 0u;
    const bool __v13 = __v11 == __v12;
    const uint __v14 = 1u;
    const uint __v15 = __v13 ? __v14 : __v11;
    const uint __v16 = __v9 % __v15;
    const uint __v17 = __v13 ? __v12 : __v16;
    const bool __v18 = __v17 < __v11;
    if (__v18) {
        const uint __v20 = 1u;
        const uint __v21 = atomic_fetch_add_explicit(&bins[__v17], __v20, memory_order_relaxed);
    }
    return;
}
