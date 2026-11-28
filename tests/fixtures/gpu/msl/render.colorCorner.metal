#include <metal_stdlib>

using namespace metal;

struct Corner {
    float4 position;
    float2 uv;
    int tint;
};

struct colorCorner_GpuUniforms {
    float4 tints[2];
};

struct __StageIn {
    float4 position [[position]];
    float2 v0 [[user(locn0)]];
    int v1 [[user(locn1), flat]];
};

struct __StageOut {
    float4 c0 [[color(0)]];
};

fragment __StageOut btrc_colorCorner(
    __StageIn __in [[stage_in]],
    constant colorCorner_GpuUniforms& uniforms [[buffer(0)]],
    texture2d<float> image [[texture(1)]],
    sampler __image_sampler [[sampler(2)]]) {
    const Corner __v1 = Corner{__in.position, __in.v0, __in.v1};
    const float2 __v2 = __v1.uv;
    const float4 __v3 = image.sample(__image_sampler, __v2);
    const int __v5 = __v1.tint;
    const float4 __v7 = uniforms.tints[__v5];
    const float4 __v8 = __v3 * __v7;
    return __StageOut{__v8};
}
