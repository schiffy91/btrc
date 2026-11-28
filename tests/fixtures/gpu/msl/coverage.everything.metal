#include <metal_stdlib>

using namespace metal;

struct Pair {
    float weights[2];
    bool on;
    uchar code;
};

struct everything_GpuUniforms {
    uint btrc_dispatch[4];
    uint btrc_length_values;
    float4x4 camera;
};

static void bump(float amount) {
    return;
}

kernel void btrc_everything(
    constant everything_GpuUniforms& uniforms [[buffer(0)]],
    device Pair* values [[buffer(1)]],
    texture2d_array<float> layers [[texture(2)]],
    sampler __layers_sampler [[sampler(3)]],
    texture3d<float> volume [[texture(4)]],
    sampler __volume_sampler [[sampler(5)]],
    texture2d<float> plain [[texture(6)]],
    sampler nearest [[sampler(7)]],
    texture2d<uint, access::read_write> counts [[texture(8)]],
    device atomic_uint* cells [[buffer(9)]],
    texture2d<int> labels [[texture(10)]],
    uint3 __global_id [[thread_position_in_grid]],
    uint3 __group_id [[threadgroup_position_in_grid]]) {
    threadgroup atomic_int counters[64];
    float grid[2];
    Pair packed;
    const uint __v3 = __global_id.x;
    const int __v4 = int(__v3);
    const float __v5 = float(__v3);
    const float3 __v6 = float3(__v5);
    const int3 __v7 = int3(__v4);
    const bool __v8 = false;
    const uchar __v9 = 200u;
    const int __v10 = (-2147483647 - 1);
    const long __v11 = (-9223372036854775807L - 1L);
    const long __v12 = 5000000000L;
    const ulong __v13 = 18446744073709551615ul;
    const float __v14 = INFINITY;
    const float __v15 = -INFINITY;
    const float __v16 = NAN;
    const float __v17 = -0x0p+0f;
    const half __v18 = half(0x1.8p+0f);
    const bfloat __v19 = bfloat(0x1p-2f);
    const float __v20 = -__v5;
    const int __v21 = int(-uint(__v4));
    const int3 __v22 = int3(-uint3(__v7));
    const bool __v23 = true;
    const bool __v24 = !__v23;
    const uint __v25 = ~__v3;
    const int __v26 = 7;
    const int __v27 = int(uint(__v4) - uint(__v26));
    const int3 __v28 = int3(uint3(__v7) + uint3(__v7));
    const long __v29 = long(ulong(__v12) * ulong(__v12));
    const float __v30 = 0x1p+1f;
    const float __v31 = __v5 / __v30;
    const float __v32 = 0x1.8p+1f;
    const float __v33 = fmod(__v5, __v32);
    const int __v34 = 3;
    const int __v35 = __v4 % __v34;
    const uint __v36 = 1u;
    const uint __v37 = __v3 | __v36;
    const uint __v38 = 1u;
    const uint __v39 = __v3 ^ __v38;
    const uint __v40 = 3u;
    const uint __v41 = __v3 << __v40;
    const int __v42 = 1;
    const int __v43 = __v4 >> __v42;
    const bool __v44 = __v24 && __v24;
    const bool __v45 = all(__v6 == __v6);
    const bool __v46 = any(__v7 != __v7);
    const bool __v47 = __v5 != __v5;
    const bool __v48 = __v5 < __v5;
    const bool __v49 = __v4 > __v4;
    const float3 __v50 = __v24 ? __v6 : __v6;
    const uint __v51 = as_type<uint>(__v5);
    const float __v52 = as_type<float>(__v51);
    const bool __v53 = bool(__v3);
    const int3 __v54 = int3(__v6);
    const ulong __v55 = ulong(__v3);
    const float4x4 __v57 = uniforms.camera;
    const float3x3 __v58 = float3x3(__v57[0].xyz, __v57[1].xyz, __v57[2].xyz);
    const float3x3 __v59 = __v58 * __v58;
    const float3 __v60 = __v58 * __v6;
    const float3 __v61 = __v6 * __v58;
    const float3x3 __v62 = __v58 + __v58;
    const float3x3 __v63 = float3x3(__v6, __v6, __v6);
    const float3 __v64 = __v58[1];
    const float3x3 __v65 = transpose(__v58);
    const float __v66 = determinant(__v58);
    const float __v67[2] = {__v5, __v5};
    grid[0] = __v67[0];
    grid[1] = __v67[1];
    const float __v70[2] = {grid[0], grid[1]};
    const float __v71 = __v67[1];
    const uchar __v72 = 3u;
    const Pair __v73 = Pair{{__v67[0], __v67[1]}, __v24, __v72};
    packed = __v73;
    const float __v75[2] = {__v73.weights[0], __v73.weights[1]};
    const bool __v76 = __v73.on;
    const float2 __v77 = __v6.zx;
    const float4 __v78 = __v6.xxzz;
    const int __v80 = 1;
    const float __v82 = grid[__v80];
    const float __v86 = packed.weights[__v4];
    values[__v3] = __v73;
    bump(__v5);
    const float __v88 = abs(__v5);
    const float __v89 = sign(__v5);
    const float __v90 = floor(__v5);
    const float __v91 = ceil(__v5);
    const float __v92 = round(__v5);
    const float __v93 = trunc(__v5);
    const float __v94 = fract(__v5);
    const float __v95 = sqrt(__v5);
    const float __v96 = rsqrt(__v5);
    const float __v97 = exp(__v5);
    const float __v98 = exp2(__v5);
    const float3 __v99 = log(__v6);
    const float3 __v100 = log2(__v6);
    const float3 __v101 = sin(__v6);
    const float3 __v102 = cos(__v6);
    const float3 __v103 = tan(__v6);
    const float3 __v104 = asin(__v6);
    const float3 __v105 = acos(__v6);
    const float3 __v106 = atan(__v6);
    const float3 __v107 = sinh(__v6);
    const float3 __v108 = cosh(__v6);
    const float3 __v109 = tanh(__v6);
    const float3 __v110 = saturate(__v6);
    const float __v111 = pow(__v5, __v5);
    const float __v112 = atan2(__v5, __v5);
    const float __v113 = step(__v5, __v5);
    const float __v114 = min(__v5, __v5);
    const float __v115 = max(__v5, __v5);
    const float __v116 = fabs(__v5 - __v5);
    const float __v117 = __v5 * __v5;
    const float __v118 = __v5 - 2.0f * (__v5 * __v5) * __v5;
    const float __v119 = fabs(__v5);
    const float __v120 = __v5 / fabs(__v5);
    const float __v121 = clamp(__v5, __v5, __v5);
    const float3 __v122 = mix(__v6, __v6, __v6);
    const float3 __v123 = mix(__v6, __v6, __v5);
    const float3 __v124 = smoothstep(__v6, __v6, __v6);
    const float3 __v125 = fma(__v6, __v6, __v6);
    const float __v126 = dot(__v6, __v6);
    const float3 __v127 = cross(__v6, __v6);
    const float __v128 = length(__v6);
    const float __v129 = distance(__v6, __v6);
    const float3 __v130 = normalize(__v6);
    const float3 __v131 = reflect(__v6, __v6);
    const bool __v132 = isnan(__v5);
    const bool __v133 = isinf(__v5);
    const uint __v134 = popcount(__v3);
    const uint __v135 = reverse_bits(__v3);
    const int __v136 = abs(__v4);
    const int __v137 = clamp(__v4, -1, 1);
    const int3 __v138 = clamp(__v7, -1, 1);
    const int3 __v139 = min(__v7, __v7);
    const uint __v140 = clamp(__v3, __v3, __v3);
    const int3 __v141 = int3(layers.get_width(), layers.get_height(), layers.get_array_size());
    const int3 __v142 = int3(volume.get_width(), volume.get_height(), volume.get_depth());
    const float4 __v143 = layers.read(uint2(__v4, __v4), uint(__v4));
    const float4 __v144 = volume.read(uint3(__v4, __v4, __v4));
    const float2 __v145 = float2(__v5);
    const float4 __v146 = layers.sample(__layers_sampler, __v145, uint(__v4), level(__v5));
    const float4 __v147 = volume.sample(__volume_sampler, __v6, level(__v5));
    const float4 __v148 = plain.sample(nearest, __v145, level(__v5));
    const uint4 __v149 = counts.read(uint2(__v4, __v4));
    const int4 __v150 = labels.read(uint2(__v4, __v4));
    atomic_store_explicit(&counters[__v3], __v4, memory_order_relaxed);
    const int __v152 = atomic_load_explicit(&counters[__v3], memory_order_relaxed);
    const uint __v154 = atomic_fetch_add_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v155 = atomic_fetch_sub_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v156 = atomic_fetch_and_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v157 = atomic_fetch_or_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v158 = atomic_fetch_xor_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v159 = atomic_fetch_min_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v160 = atomic_fetch_max_explicit(&cells[__v3], __v3, memory_order_relaxed);
    const uint __v161 = atomic_exchange_explicit(&cells[__v3], __v3, memory_order_relaxed);
    threadgroup_barrier(mem_flags::mem_threadgroup);
    switch (__v4) {
        default: {
            const int __v163 = 0;
            grid[__v163] = __v5;
            break;
        }
    }
    switch (__v3) {
        case 4u: {
            return;
        }
        default: {
            break;
        }
    }
    return;
}
