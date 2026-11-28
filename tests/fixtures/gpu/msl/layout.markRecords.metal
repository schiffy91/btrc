#include <metal_stdlib>

using namespace metal;

struct Inner {
    float3 anchor;
    uchar tag;
};

struct Record {
    bool flag;
    uchar byte;
    half narrow;
    int count;
    float3 direction;
    float weight;
    float2 point;
    long big;
    float3x3 basis;
    float samples[3];
    Inner inner;
    uint4 mask;
    bfloat brain;
    float4x4 camera;
    int2 cell;
};

struct markRecords_GpuUniforms {
    uint btrc_dispatch[4];
};

kernel void btrc_markRecords(
    constant markRecords_GpuUniforms& uniforms [[buffer(0)]],
    device Record* records [[buffer(1)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const uint __v9 = 100u;
    const uint __v10 = __v2 * __v9;
    const float __v11 = float(__v10);
    const bool __v13 = true;
    records[__v2].flag = __v13;
    const float __v15 = 0x1p+1f;
    const float __v16 = __v11 + __v15;
    const uchar __v17 = uchar(__v16);
    records[__v2].byte = __v17;
    const float __v19 = 0x1.8p+1f;
    const float __v20 = __v11 + __v19;
    const half __v21 = half(__v20);
    records[__v2].narrow = __v21;
    const float __v23 = 0x1p+2f;
    const float __v24 = __v11 + __v23;
    const int __v25 = int(__v24);
    records[__v2].count = __v25;
    const float __v27 = 0x1.4p+2f;
    const float __v28 = __v11 + __v27;
    const float __v29 = 0x1.8p+2f;
    const float __v30 = __v11 + __v29;
    const float __v31 = 0x1.cp+2f;
    const float __v32 = __v11 + __v31;
    const float3 __v33 = float3(__v28, __v30, __v32);
    records[__v2].direction = __v33;
    const float __v35 = 0x1p+3f;
    const float __v36 = __v11 + __v35;
    records[__v2].weight = __v36;
    const float __v38 = 0x1.2p+3f;
    const float __v39 = __v11 + __v38;
    const float __v40 = 0x1.4p+3f;
    const float __v41 = __v11 + __v40;
    const float2 __v42 = float2(__v39, __v41);
    records[__v2].point = __v42;
    const float __v44 = 0x1.6p+3f;
    const float __v45 = __v11 + __v44;
    const long __v46 = long(__v45);
    records[__v2].big = __v46;
    const int __v48 = 0;
    const float __v50 = 0x1.8p+3f;
    const float __v51 = __v11 + __v50;
    const float3 __v52 = float3(__v51);
    records[__v2].basis[__v48] = __v52;
    const int __v53 = 1;
    const float __v55 = 0x1.ap+3f;
    const float __v56 = __v11 + __v55;
    const float3 __v57 = float3(__v56);
    records[__v2].basis[__v53] = __v57;
    const int __v58 = 2;
    const float __v60 = 0x1.cp+3f;
    const float __v61 = __v11 + __v60;
    const float3 __v62 = float3(__v61);
    records[__v2].basis[__v58] = __v62;
    const float __v64 = 0x1.ep+3f;
    const float __v65 = __v11 + __v64;
    const float __v66 = 0x1p+4f;
    const float __v67 = __v11 + __v66;
    const float __v68 = 0x1.1p+4f;
    const float __v69 = __v11 + __v68;
    const float __v70[3] = {__v65, __v67, __v69};
    records[__v2].samples[0] = __v70[0];
    records[__v2].samples[1] = __v70[1];
    records[__v2].samples[2] = __v70[2];
    const float __v73 = 0x1.2p+4f;
    const float __v74 = __v11 + __v73;
    const float3 __v75 = float3(__v74);
    records[__v2].inner.anchor = __v75;
    const float __v77 = 0x1.3p+4f;
    const float __v78 = __v11 + __v77;
    const uchar __v79 = uchar(__v78);
    records[__v2].inner.tag = __v79;
    const float __v81 = 0x1.4p+4f;
    const float __v82 = __v11 + __v81;
    const uint __v83 = uint(__v82);
    const uint4 __v84 = uint4(__v83);
    records[__v2].mask = __v84;
    const float __v86 = 0x1.5p+4f;
    const float __v87 = __v11 + __v86;
    const bfloat __v88 = bfloat(__v87);
    records[__v2].brain = __v88;
    const int __v90 = 0;
    const float __v92 = 0x1.6p+4f;
    const float __v93 = __v11 + __v92;
    const float4 __v94 = float4(__v93);
    records[__v2].camera[__v90] = __v94;
    const int __v95 = 1;
    const float __v97 = 0x1.7p+4f;
    const float __v98 = __v11 + __v97;
    const float4 __v99 = float4(__v98);
    records[__v2].camera[__v95] = __v99;
    const int __v100 = 2;
    const float __v102 = 0x1.8p+4f;
    const float __v103 = __v11 + __v102;
    const float4 __v104 = float4(__v103);
    records[__v2].camera[__v100] = __v104;
    const int __v105 = 3;
    const float __v107 = 0x1.9p+4f;
    const float __v108 = __v11 + __v107;
    const float4 __v109 = float4(__v108);
    records[__v2].camera[__v105] = __v109;
    const float __v111 = 0x1.ap+4f;
    const float __v112 = __v11 + __v111;
    const int __v113 = int(__v112);
    const int2 __v114 = int2(__v113);
    records[__v2].cell = __v114;
    return;
}
