#include <metal_stdlib>

using namespace metal;

struct Corner {
    float4 position;
    float2 uv;
    int tint;
};

struct Targets {
    float4 color;
    uint4 ids;
};

struct __StageIn {
    float4 position [[position]];
    float2 v0 [[user(locn0)]];
    int v1 [[user(locn1), flat]];
};

struct __StageOut {
    float4 c0 [[color(0)]];
    uint4 c1 [[color(1)]];
};

static float2 keepLeft(float2 uv) {
    const float __v2 = uv.x;
    const float __v3 = 0x1.8p-1f;
    const bool __v4 = __v2 > __v3;
    if (__v4) {
        discard_fragment();
        return {};
    }
    return uv;
}

fragment __StageOut btrc_splitTargets(
    __StageIn __in [[stage_in]]) {
    const Corner __v1 = Corner{__in.position, __in.v0, __in.v1};
    const float2 __v2 = __v1.uv;
    const float2 __v3 = keepLeft(__v2);
    const float __v4 = __v3.x;
    const float __v5 = __v3.y;
    const float __v6 = 0x0p+0f;
    const float __v7 = 0x1p+0f;
    const float4 __v8 = float4(__v4, __v5, __v6, __v7);
    const float4 __v9 = __v1.position;
    const float __v10 = __v9.x;
    const uint __v11 = uint(__v10);
    const float __v12 = __v9.y;
    const uint __v13 = uint(__v12);
    const int __v14 = __v1.tint;
    const uint __v15 = uint(__v14);
    const uint __v16 = 9u;
    const uint4 __v17 = uint4(__v11, __v13, __v15, __v16);
    const Targets __v18 = Targets{__v8, __v17};
    return __StageOut{__v18.color, __v18.ids};
}
