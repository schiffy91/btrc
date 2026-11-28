#include <metal_stdlib>

using namespace metal;

struct invert_GpuUniforms {
    uint btrc_dispatch[4];
    float gain;
};

kernel void btrc_invert(
    constant invert_GpuUniforms& uniforms [[buffer(0)]],
    texture2d<float> source [[texture(1)]],
    texture2d<float, access::write> target [[texture(2)]],
    texture2d<float> overlay [[texture(3)]],
    sampler __overlay_sampler [[sampler(4)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const uint __v3 = __global_id.y;
    const int __v5 = 0;
    const uint __v7 = uniforms.btrc_dispatch[__v5];
    const int __v8 = 1;
    const uint __v10 = uniforms.btrc_dispatch[__v8];
    const bool __v11 = __v2 >= __v7;
    const bool __v12 = __v3 >= __v10;
    const bool __v13 = __v11 || __v12;
    if (__v13) {
        return;
    }
    const int __v14 = int(__v2);
    const int __v15 = int(__v3);
    const float4 __v16 = source.read(uint2(__v14, __v15));
    const int2 __v17 = int2(source.get_width(), source.get_height());
    const float __v18 = 0x1p-1f;
    const float __v19 = float(__v2);
    const float __v20 = __v19 + __v18;
    const int __v21 = __v17.x;
    const float __v22 = float(__v21);
    const float __v23 = __v20 / __v22;
    const float __v24 = float(__v3);
    const float __v25 = __v24 + __v18;
    const int __v26 = __v17.y;
    const float __v27 = float(__v26);
    const float __v28 = __v25 / __v27;
    const float2 __v29 = float2(__v23, __v28);
    const float __v30 = 0x0p+0f;
    const float4 __v31 = overlay.sample(__overlay_sampler, __v29, level(__v30));
    const float __v32 = 0x1p+0f;
    const float4 __v33 = float4(__v32);
    const float4 __v34 = __v33 - __v16;
    const float __v36 = uniforms.gain;
    const float4 __v37 = float4(__v36);
    const float4 __v38 = __v34 * __v37;
    const float3 __v39 = __v38.xyz;
    const float __v40 = __v39.x;
    const float __v41 = __v39.y;
    const float __v42 = __v39.z;
    const float __v43 = __v31.w;
    const float4 __v44 = float4(__v40, __v41, __v42, __v43);
    target.write(__v44, uint2(__v14, __v15));
    return;
}
