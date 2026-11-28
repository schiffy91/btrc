#include <metal_stdlib>

using namespace metal;

struct Vertex {
    float2 position;
    float2 uv;
};

struct Instance {
    float2 offset;
};

struct Corner {
    float4 position;
    float2 uv;
    int tint;
};

struct placeCorner_GpuUniforms {
    float4x4 transform;
    float depth;
};

struct __StageIn {
    float2 a0 [[attribute(0)]];
    float2 a1 [[attribute(1)]];
    float2 a2 [[attribute(2)]];
};

struct __StageOut {
    float4 position [[position]];
    float2 v0 [[user(locn0)]];
    int v1 [[user(locn1), flat]];
};

vertex __StageOut btrc_placeCorner(
    __StageIn __in [[stage_in]],
    constant placeCorner_GpuUniforms& uniforms [[buffer(0)]],
    uint __instance_index [[instance_id]]) {
    const Vertex __v1 = Vertex{__in.a0, __in.a1};
    const Instance __v2 = Instance{__in.a2};
    const float __v3 = 0x1p-1f;
    const float __v4 = 0x1p+0f;
    const float2 __v5 = float2(__v3, __v4);
    const float2 __v6 = __v1.position;
    const float2 __v7 = __v6 * __v5;
    const float2 __v8 = __v2.offset;
    const float2 __v9 = __v7 + __v8;
    const float __v11 = uniforms.depth;
    const float __v12 = __v9.x;
    const float __v13 = __v9.y;
    const float __v14 = 0x1p+0f;
    const float4 __v15 = float4(__v12, __v13, __v11, __v14);
    const float4x4 __v17 = uniforms.transform;
    const float4 __v18 = __v17 * __v15;
    const int __v20 = int(__instance_index);
    const float2 __v21 = __v1.uv;
    const Corner __v22 = Corner{__v18, __v21, __v20};
    return __StageOut{__v22.position, __v22.uv, __v22.tint};
}
