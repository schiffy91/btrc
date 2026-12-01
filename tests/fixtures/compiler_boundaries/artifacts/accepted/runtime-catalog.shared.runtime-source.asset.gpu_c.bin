/* btrc-runtime-helper:begin __btrc_gpu_index_check */
static inline int __btrc_gpu_index_check(int index, int length) {
    if (index < 0 || index >= length) {
        fputs("GPU array index out of bounds\n", stderr); exit(1);
    }
    return index;
}
/* btrc-runtime-helper:end __btrc_gpu_index_check */
/* btrc-runtime-helper:begin __btrc_gpu_value_types */
typedef struct btrc_Float2 { _Alignas(8) float x; float y; } btrc_Float2;
typedef struct btrc_Float3 { _Alignas(16) float x; float y; float z; } btrc_Float3;
typedef struct btrc_Float4 { _Alignas(16) float x; float y; float z; float w; } btrc_Float4;
typedef struct btrc_Int2 { _Alignas(8) int32_t x; int32_t y; } btrc_Int2;
typedef struct btrc_Int3 { _Alignas(16) int32_t x; int32_t y; int32_t z; } btrc_Int3;
typedef struct btrc_Int4 { _Alignas(16) int32_t x; int32_t y; int32_t z; int32_t w; } btrc_Int4;
typedef struct btrc_UInt2 { _Alignas(8) uint32_t x; uint32_t y; } btrc_UInt2;
typedef struct btrc_UInt3 { _Alignas(16) uint32_t x; uint32_t y; uint32_t z; } btrc_UInt3;
typedef struct btrc_UInt4 { _Alignas(16) uint32_t x; uint32_t y; uint32_t z; uint32_t w; } btrc_UInt4;
typedef struct btrc_Matrix3x3 { btrc_Float3 columns[3]; } btrc_Matrix3x3;
typedef struct btrc_Matrix4x4 { btrc_Float4 columns[4]; } btrc_Matrix4x4;
typedef struct btrc_Float16 { uint16_t bits; } btrc_Float16;
typedef struct btrc_BFloat16 { uint16_t bits; } btrc_BFloat16;
/* btrc-runtime-helper:end __btrc_gpu_value_types */
/* btrc-runtime-helper:begin __btrc_gpu_to_float_Float16 */
static inline float __btrc_gpu_to_float_Float16(btrc_Float16 value) {
    union { uint32_t bits; float value; } pun;
    uint32_t sign = ((uint32_t)value.bits & 0x8000u) << 16;
    uint32_t exponent = ((uint32_t)value.bits >> 10) & 0x1Fu;
    uint32_t mantissa = (uint32_t)value.bits & 0x3FFu;
    if (exponent == 0u) {
        if (mantissa == 0u) {
            pun.bits = sign;
        } else {
            uint32_t shift = 0u;
            while ((mantissa & 0x400u) == 0u) {
                mantissa <<= 1;
                shift += 1u;
            }
            pun.bits = sign | ((113u - shift) << 23) | ((mantissa & 0x3FFu) << 13);
        }
    } else if (exponent == 0x1Fu) {
        pun.bits = sign | 0x7F800000u | (mantissa << 13);
    } else {
        pun.bits = sign | ((exponent + 112u) << 23) | (mantissa << 13);
    }
    return pun.value;
}
/* btrc-runtime-helper:end __btrc_gpu_to_float_Float16 */
/* btrc-runtime-helper:begin __btrc_gpu_from_float_Float16 */
/* Round to nearest, ties to even; NaN stays a quiet NaN, overflow becomes infinity. */
static inline btrc_Float16 __btrc_gpu_from_float_Float16(float value) {
    union { float value; uint32_t bits; } pun;
    btrc_Float16 result;
    pun.value = value;
    uint32_t sign = (pun.bits >> 16) & 0x8000u;
    uint32_t exponent = (pun.bits >> 23) & 0xFFu;
    uint32_t mantissa = pun.bits & 0x7FFFFFu;
    if (exponent == 0xFFu) {
        result.bits = (uint16_t)(sign | 0x7C00u | (mantissa != 0u ? 0x200u | (mantissa >> 13) : 0u));
        return result;
    }
    int32_t biased = (int32_t)exponent - 112;
    if (biased >= 31) {
        result.bits = (uint16_t)(sign | 0x7C00u);
        return result;
    }
    if (biased <= 0) {
        if (biased < -10) {
            result.bits = (uint16_t)sign;
            return result;
        }
        uint32_t full = mantissa | 0x800000u;
        uint32_t shift = (uint32_t)(14 - biased);
        uint32_t kept = full >> shift;
        uint32_t dropped = full & ((1u << shift) - 1u);
        uint32_t halfway = 1u << (shift - 1u);
        if (dropped > halfway || (dropped == halfway && (kept & 1u) != 0u)) {
            kept += 1u;
        }
        result.bits = (uint16_t)(sign | kept);
        return result;
    }
    uint32_t bits = sign | ((uint32_t)biased << 10) | (mantissa >> 13);
    uint32_t dropped = mantissa & 0x1FFFu;
    if (dropped > 0x1000u || (dropped == 0x1000u && (bits & 1u) != 0u)) {
        bits += 1u;
    }
    result.bits = (uint16_t)bits;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_from_float_Float16 */
/* btrc-runtime-helper:begin __btrc_gpu_to_float_BFloat16 */
static inline float __btrc_gpu_to_float_BFloat16(btrc_BFloat16 value) {
    union { uint32_t bits; float value; } pun;
    pun.bits = (uint32_t)value.bits << 16;
    return pun.value;
}
/* btrc-runtime-helper:end __btrc_gpu_to_float_BFloat16 */
/* btrc-runtime-helper:begin __btrc_gpu_from_float_BFloat16 */
/* The steps of [bfloat16].from_float in src/language/gpu.toml. */
static inline btrc_BFloat16 __btrc_gpu_from_float_BFloat16(float value) {
    union { float value; uint32_t bits; } pun;
    btrc_BFloat16 result;
    pun.value = value;
    uint32_t high = pun.bits >> 16;
    uint32_t bias = (high & 1u) + 32767u;
    uint32_t nearest = (pun.bits + bias) >> 16;
    result.bits = (uint16_t)(value != value ? (high | 64u) : nearest);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_from_float_BFloat16 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Float2 */
static inline btrc_Float2 __btrc_gpu_make_Float2(float x, float y) {
    btrc_Float2 result;
    result.x = x;
    result.y = y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Float2 */
static inline btrc_Float2 __btrc_gpu_splat_Float2(float value) {
    btrc_Float2 result;
    result.x = value;
    result.y = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Float2 */
static inline btrc_Float2 __btrc_gpu_add_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = a.x + b.x;
    result.y = a.y + b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Float2 */
static inline btrc_Float2 __btrc_gpu_sub_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = a.x - b.x;
    result.y = a.y - b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Float2 */
static inline btrc_Float2 __btrc_gpu_mul_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = a.x * b.x;
    result.y = a.y * b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_div_Float2 */
static inline btrc_Float2 __btrc_gpu_div_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = a.x / b.x;
    result.y = a.y / b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_Float2 */
static inline btrc_Float2 __btrc_gpu_neg_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = -a.x;
    result.y = -a.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_Float2 */
static inline bool __btrc_gpu_eq_Float2(btrc_Float2 a, btrc_Float2 b) {
    return a.x == b.x && a.y == b.y;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Float2 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline float __btrc_gpu_get_Float2(btrc_Float2 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    default: return 0.0f;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Float2 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline float* __btrc_gpu_at_Float2(btrc_Float2* v, int64_t i) {
    static _Thread_local float discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    default:
        discarded = 0.0f;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_Float2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float2 __btrc_gpu_swizzle2_Float2(btrc_Float2 v, int a, int b) {
    btrc_Float2 result;
    result.x = __btrc_gpu_get_Float2(v, a);
    result.y = __btrc_gpu_get_Float2(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_Float2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float3 __btrc_gpu_swizzle3_Float2(btrc_Float2 v, int a, int b, int c) {
    btrc_Float3 result;
    result.x = __btrc_gpu_get_Float2(v, a);
    result.y = __btrc_gpu_get_Float2(v, b);
    result.z = __btrc_gpu_get_Float2(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_Float2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float4 __btrc_gpu_swizzle4_Float2(btrc_Float2 v, int a, int b, int c, int d) {
    btrc_Float4 result;
    result.x = __btrc_gpu_get_Float2(v, a);
    result.y = __btrc_gpu_get_Float2(v, b);
    result.z = __btrc_gpu_get_Float2(v, c);
    result.w = __btrc_gpu_get_Float2(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Float3 */
static inline btrc_Float3 __btrc_gpu_make_Float3(float x, float y, float z) {
    btrc_Float3 result;
    result.x = x;
    result.y = y;
    result.z = z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Float3 */
static inline btrc_Float3 __btrc_gpu_splat_Float3(float value) {
    btrc_Float3 result;
    result.x = value;
    result.y = value;
    result.z = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Float3 */
static inline btrc_Float3 __btrc_gpu_add_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = a.x + b.x;
    result.y = a.y + b.y;
    result.z = a.z + b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Float3 */
static inline btrc_Float3 __btrc_gpu_sub_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = a.x - b.x;
    result.y = a.y - b.y;
    result.z = a.z - b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Float3 */
static inline btrc_Float3 __btrc_gpu_mul_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = a.x * b.x;
    result.y = a.y * b.y;
    result.z = a.z * b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_div_Float3 */
static inline btrc_Float3 __btrc_gpu_div_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = a.x / b.x;
    result.y = a.y / b.y;
    result.z = a.z / b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_Float3 */
static inline btrc_Float3 __btrc_gpu_neg_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = -a.x;
    result.y = -a.y;
    result.z = -a.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_Float3 */
static inline bool __btrc_gpu_eq_Float3(btrc_Float3 a, btrc_Float3 b) {
    return a.x == b.x && a.y == b.y && a.z == b.z;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Float3 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline float __btrc_gpu_get_Float3(btrc_Float3 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    case 2: return v.z;
    default: return 0.0f;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Float3 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline float* __btrc_gpu_at_Float3(btrc_Float3* v, int64_t i) {
    static _Thread_local float discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    case 2: return &v->z;
    default:
        discarded = 0.0f;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_Float3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float2 __btrc_gpu_swizzle2_Float3(btrc_Float3 v, int a, int b) {
    btrc_Float2 result;
    result.x = __btrc_gpu_get_Float3(v, a);
    result.y = __btrc_gpu_get_Float3(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_Float3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float3 __btrc_gpu_swizzle3_Float3(btrc_Float3 v, int a, int b, int c) {
    btrc_Float3 result;
    result.x = __btrc_gpu_get_Float3(v, a);
    result.y = __btrc_gpu_get_Float3(v, b);
    result.z = __btrc_gpu_get_Float3(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_Float3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float4 __btrc_gpu_swizzle4_Float3(btrc_Float3 v, int a, int b, int c, int d) {
    btrc_Float4 result;
    result.x = __btrc_gpu_get_Float3(v, a);
    result.y = __btrc_gpu_get_Float3(v, b);
    result.z = __btrc_gpu_get_Float3(v, c);
    result.w = __btrc_gpu_get_Float3(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Float4 */
static inline btrc_Float4 __btrc_gpu_make_Float4(float x, float y, float z, float w) {
    btrc_Float4 result;
    result.x = x;
    result.y = y;
    result.z = z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Float4 */
static inline btrc_Float4 __btrc_gpu_splat_Float4(float value) {
    btrc_Float4 result;
    result.x = value;
    result.y = value;
    result.z = value;
    result.w = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Float4 */
static inline btrc_Float4 __btrc_gpu_add_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = a.x + b.x;
    result.y = a.y + b.y;
    result.z = a.z + b.z;
    result.w = a.w + b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Float4 */
static inline btrc_Float4 __btrc_gpu_sub_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = a.x - b.x;
    result.y = a.y - b.y;
    result.z = a.z - b.z;
    result.w = a.w - b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Float4 */
static inline btrc_Float4 __btrc_gpu_mul_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = a.x * b.x;
    result.y = a.y * b.y;
    result.z = a.z * b.z;
    result.w = a.w * b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_div_Float4 */
static inline btrc_Float4 __btrc_gpu_div_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = a.x / b.x;
    result.y = a.y / b.y;
    result.z = a.z / b.z;
    result.w = a.w / b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_Float4 */
static inline btrc_Float4 __btrc_gpu_neg_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = -a.x;
    result.y = -a.y;
    result.z = -a.z;
    result.w = -a.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_Float4 */
static inline bool __btrc_gpu_eq_Float4(btrc_Float4 a, btrc_Float4 b) {
    return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Float4 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline float __btrc_gpu_get_Float4(btrc_Float4 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    case 2: return v.z;
    case 3: return v.w;
    default: return 0.0f;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Float4 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline float* __btrc_gpu_at_Float4(btrc_Float4* v, int64_t i) {
    static _Thread_local float discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    case 2: return &v->z;
    case 3: return &v->w;
    default:
        discarded = 0.0f;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_Float4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float2 __btrc_gpu_swizzle2_Float4(btrc_Float4 v, int a, int b) {
    btrc_Float2 result;
    result.x = __btrc_gpu_get_Float4(v, a);
    result.y = __btrc_gpu_get_Float4(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_Float4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float3 __btrc_gpu_swizzle3_Float4(btrc_Float4 v, int a, int b, int c) {
    btrc_Float3 result;
    result.x = __btrc_gpu_get_Float4(v, a);
    result.y = __btrc_gpu_get_Float4(v, b);
    result.z = __btrc_gpu_get_Float4(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_Float4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Float4 __btrc_gpu_swizzle4_Float4(btrc_Float4 v, int a, int b, int c, int d) {
    btrc_Float4 result;
    result.x = __btrc_gpu_get_Float4(v, a);
    result.y = __btrc_gpu_get_Float4(v, b);
    result.z = __btrc_gpu_get_Float4(v, c);
    result.w = __btrc_gpu_get_Float4(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat21_Float3 */
static inline btrc_Float3 __btrc_gpu_concat21_Float3(btrc_Float2 xy, float z) {
    btrc_Float3 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat21_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_concat31_Float4 */
static inline btrc_Float4 __btrc_gpu_concat31_Float4(btrc_Float3 xyz, float w) {
    btrc_Float4 result;
    result.x = xyz.x;
    result.y = xyz.y;
    result.z = xyz.z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat31_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat22_Float4 */
static inline btrc_Float4 __btrc_gpu_concat22_Float4(btrc_Float2 xy, btrc_Float2 zw) {
    btrc_Float4 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = zw.x;
    result.w = zw.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat22_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat211_Float4 */
static inline btrc_Float4 __btrc_gpu_concat211_Float4(btrc_Float2 xy, float z, float w) {
    btrc_Float4 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat211_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Int2 */
static inline btrc_Int2 __btrc_gpu_make_Int2(int32_t x, int32_t y) {
    btrc_Int2 result;
    result.x = x;
    result.y = y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Int2 */
static inline btrc_Int2 __btrc_gpu_splat_Int2(int32_t value) {
    btrc_Int2 result;
    result.x = value;
    result.y = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Int2 */
static inline btrc_Int2 __btrc_gpu_add_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = (int32_t)((uint32_t)a.x + (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y + (uint32_t)b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Int2 */
static inline btrc_Int2 __btrc_gpu_sub_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = (int32_t)((uint32_t)a.x - (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y - (uint32_t)b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Int2 */
static inline btrc_Int2 __btrc_gpu_mul_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = (int32_t)((uint32_t)a.x * (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y * (uint32_t)b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_div_Int2 */
static inline btrc_Int2 __btrc_gpu_div_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = b.x == 0 ? 0 : (a.x == INT32_MIN && b.x == -1 ? INT32_MIN : a.x / b.x);
    result.y = b.y == 0 ? 0 : (a.y == INT32_MIN && b.y == -1 ? INT32_MIN : a.y / b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_rem_Int2 */
static inline btrc_Int2 __btrc_gpu_rem_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = b.x == 0 || (a.x == INT32_MIN && b.x == -1) ? 0 : a.x % b.x;
    result.y = b.y == 0 || (a.y == INT32_MIN && b.y == -1) ? 0 : a.y % b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_rem_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_and_Int2 */
static inline btrc_Int2 __btrc_gpu_and_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = a.x & b.x;
    result.y = a.y & b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_and_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_or_Int2 */
static inline btrc_Int2 __btrc_gpu_or_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = a.x | b.x;
    result.y = a.y | b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_or_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_xor_Int2 */
static inline btrc_Int2 __btrc_gpu_xor_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = a.x ^ b.x;
    result.y = a.y ^ b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_xor_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_shl_Int2 */
static inline btrc_Int2 __btrc_gpu_shl_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = (int32_t)((uint32_t)a.x << ((uint32_t)b.x & 31u));
    result.y = (int32_t)((uint32_t)a.y << ((uint32_t)b.y & 31u));
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shl_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_shr_Int2 */
static inline btrc_Int2 __btrc_gpu_shr_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = a.x >> ((uint32_t)b.x & 31u);
    result.y = a.y >> ((uint32_t)b.y & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shr_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_Int2 */
static inline btrc_Int2 __btrc_gpu_neg_Int2(btrc_Int2 a) {
    btrc_Int2 result;
    result.x = (int32_t)(0u - (uint32_t)a.x);
    result.y = (int32_t)(0u - (uint32_t)a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_not_Int2 */
static inline btrc_Int2 __btrc_gpu_not_Int2(btrc_Int2 a) {
    btrc_Int2 result;
    result.x = ~a.x;
    result.y = ~a.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_not_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_Int2 */
static inline bool __btrc_gpu_eq_Int2(btrc_Int2 a, btrc_Int2 b) {
    return a.x == b.x && a.y == b.y;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Int2 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline int32_t __btrc_gpu_get_Int2(btrc_Int2 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    default: return 0;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Int2 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline int32_t* __btrc_gpu_at_Int2(btrc_Int2* v, int64_t i) {
    static _Thread_local int32_t discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    default:
        discarded = 0;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_Int2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int2 __btrc_gpu_swizzle2_Int2(btrc_Int2 v, int a, int b) {
    btrc_Int2 result;
    result.x = __btrc_gpu_get_Int2(v, a);
    result.y = __btrc_gpu_get_Int2(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_Int2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int3 __btrc_gpu_swizzle3_Int2(btrc_Int2 v, int a, int b, int c) {
    btrc_Int3 result;
    result.x = __btrc_gpu_get_Int2(v, a);
    result.y = __btrc_gpu_get_Int2(v, b);
    result.z = __btrc_gpu_get_Int2(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_Int2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int4 __btrc_gpu_swizzle4_Int2(btrc_Int2 v, int a, int b, int c, int d) {
    btrc_Int4 result;
    result.x = __btrc_gpu_get_Int2(v, a);
    result.y = __btrc_gpu_get_Int2(v, b);
    result.z = __btrc_gpu_get_Int2(v, c);
    result.w = __btrc_gpu_get_Int2(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Int3 */
static inline btrc_Int3 __btrc_gpu_make_Int3(int32_t x, int32_t y, int32_t z) {
    btrc_Int3 result;
    result.x = x;
    result.y = y;
    result.z = z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Int3 */
static inline btrc_Int3 __btrc_gpu_splat_Int3(int32_t value) {
    btrc_Int3 result;
    result.x = value;
    result.y = value;
    result.z = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Int3 */
static inline btrc_Int3 __btrc_gpu_add_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = (int32_t)((uint32_t)a.x + (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y + (uint32_t)b.y);
    result.z = (int32_t)((uint32_t)a.z + (uint32_t)b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Int3 */
static inline btrc_Int3 __btrc_gpu_sub_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = (int32_t)((uint32_t)a.x - (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y - (uint32_t)b.y);
    result.z = (int32_t)((uint32_t)a.z - (uint32_t)b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Int3 */
static inline btrc_Int3 __btrc_gpu_mul_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = (int32_t)((uint32_t)a.x * (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y * (uint32_t)b.y);
    result.z = (int32_t)((uint32_t)a.z * (uint32_t)b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_div_Int3 */
static inline btrc_Int3 __btrc_gpu_div_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = b.x == 0 ? 0 : (a.x == INT32_MIN && b.x == -1 ? INT32_MIN : a.x / b.x);
    result.y = b.y == 0 ? 0 : (a.y == INT32_MIN && b.y == -1 ? INT32_MIN : a.y / b.y);
    result.z = b.z == 0 ? 0 : (a.z == INT32_MIN && b.z == -1 ? INT32_MIN : a.z / b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_rem_Int3 */
static inline btrc_Int3 __btrc_gpu_rem_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = b.x == 0 || (a.x == INT32_MIN && b.x == -1) ? 0 : a.x % b.x;
    result.y = b.y == 0 || (a.y == INT32_MIN && b.y == -1) ? 0 : a.y % b.y;
    result.z = b.z == 0 || (a.z == INT32_MIN && b.z == -1) ? 0 : a.z % b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_rem_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_and_Int3 */
static inline btrc_Int3 __btrc_gpu_and_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = a.x & b.x;
    result.y = a.y & b.y;
    result.z = a.z & b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_and_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_or_Int3 */
static inline btrc_Int3 __btrc_gpu_or_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = a.x | b.x;
    result.y = a.y | b.y;
    result.z = a.z | b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_or_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_xor_Int3 */
static inline btrc_Int3 __btrc_gpu_xor_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = a.x ^ b.x;
    result.y = a.y ^ b.y;
    result.z = a.z ^ b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_xor_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_shl_Int3 */
static inline btrc_Int3 __btrc_gpu_shl_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = (int32_t)((uint32_t)a.x << ((uint32_t)b.x & 31u));
    result.y = (int32_t)((uint32_t)a.y << ((uint32_t)b.y & 31u));
    result.z = (int32_t)((uint32_t)a.z << ((uint32_t)b.z & 31u));
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shl_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_shr_Int3 */
static inline btrc_Int3 __btrc_gpu_shr_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = a.x >> ((uint32_t)b.x & 31u);
    result.y = a.y >> ((uint32_t)b.y & 31u);
    result.z = a.z >> ((uint32_t)b.z & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shr_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_Int3 */
static inline btrc_Int3 __btrc_gpu_neg_Int3(btrc_Int3 a) {
    btrc_Int3 result;
    result.x = (int32_t)(0u - (uint32_t)a.x);
    result.y = (int32_t)(0u - (uint32_t)a.y);
    result.z = (int32_t)(0u - (uint32_t)a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_not_Int3 */
static inline btrc_Int3 __btrc_gpu_not_Int3(btrc_Int3 a) {
    btrc_Int3 result;
    result.x = ~a.x;
    result.y = ~a.y;
    result.z = ~a.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_not_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_Int3 */
static inline bool __btrc_gpu_eq_Int3(btrc_Int3 a, btrc_Int3 b) {
    return a.x == b.x && a.y == b.y && a.z == b.z;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Int3 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline int32_t __btrc_gpu_get_Int3(btrc_Int3 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    case 2: return v.z;
    default: return 0;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Int3 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline int32_t* __btrc_gpu_at_Int3(btrc_Int3* v, int64_t i) {
    static _Thread_local int32_t discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    case 2: return &v->z;
    default:
        discarded = 0;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_Int3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int2 __btrc_gpu_swizzle2_Int3(btrc_Int3 v, int a, int b) {
    btrc_Int2 result;
    result.x = __btrc_gpu_get_Int3(v, a);
    result.y = __btrc_gpu_get_Int3(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_Int3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int3 __btrc_gpu_swizzle3_Int3(btrc_Int3 v, int a, int b, int c) {
    btrc_Int3 result;
    result.x = __btrc_gpu_get_Int3(v, a);
    result.y = __btrc_gpu_get_Int3(v, b);
    result.z = __btrc_gpu_get_Int3(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_Int3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int4 __btrc_gpu_swizzle4_Int3(btrc_Int3 v, int a, int b, int c, int d) {
    btrc_Int4 result;
    result.x = __btrc_gpu_get_Int3(v, a);
    result.y = __btrc_gpu_get_Int3(v, b);
    result.z = __btrc_gpu_get_Int3(v, c);
    result.w = __btrc_gpu_get_Int3(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Int4 */
static inline btrc_Int4 __btrc_gpu_make_Int4(int32_t x, int32_t y, int32_t z, int32_t w) {
    btrc_Int4 result;
    result.x = x;
    result.y = y;
    result.z = z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Int4 */
static inline btrc_Int4 __btrc_gpu_splat_Int4(int32_t value) {
    btrc_Int4 result;
    result.x = value;
    result.y = value;
    result.z = value;
    result.w = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Int4 */
static inline btrc_Int4 __btrc_gpu_add_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = (int32_t)((uint32_t)a.x + (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y + (uint32_t)b.y);
    result.z = (int32_t)((uint32_t)a.z + (uint32_t)b.z);
    result.w = (int32_t)((uint32_t)a.w + (uint32_t)b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Int4 */
static inline btrc_Int4 __btrc_gpu_sub_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = (int32_t)((uint32_t)a.x - (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y - (uint32_t)b.y);
    result.z = (int32_t)((uint32_t)a.z - (uint32_t)b.z);
    result.w = (int32_t)((uint32_t)a.w - (uint32_t)b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Int4 */
static inline btrc_Int4 __btrc_gpu_mul_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = (int32_t)((uint32_t)a.x * (uint32_t)b.x);
    result.y = (int32_t)((uint32_t)a.y * (uint32_t)b.y);
    result.z = (int32_t)((uint32_t)a.z * (uint32_t)b.z);
    result.w = (int32_t)((uint32_t)a.w * (uint32_t)b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_div_Int4 */
static inline btrc_Int4 __btrc_gpu_div_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = b.x == 0 ? 0 : (a.x == INT32_MIN && b.x == -1 ? INT32_MIN : a.x / b.x);
    result.y = b.y == 0 ? 0 : (a.y == INT32_MIN && b.y == -1 ? INT32_MIN : a.y / b.y);
    result.z = b.z == 0 ? 0 : (a.z == INT32_MIN && b.z == -1 ? INT32_MIN : a.z / b.z);
    result.w = b.w == 0 ? 0 : (a.w == INT32_MIN && b.w == -1 ? INT32_MIN : a.w / b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_rem_Int4 */
static inline btrc_Int4 __btrc_gpu_rem_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = b.x == 0 || (a.x == INT32_MIN && b.x == -1) ? 0 : a.x % b.x;
    result.y = b.y == 0 || (a.y == INT32_MIN && b.y == -1) ? 0 : a.y % b.y;
    result.z = b.z == 0 || (a.z == INT32_MIN && b.z == -1) ? 0 : a.z % b.z;
    result.w = b.w == 0 || (a.w == INT32_MIN && b.w == -1) ? 0 : a.w % b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_rem_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_and_Int4 */
static inline btrc_Int4 __btrc_gpu_and_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = a.x & b.x;
    result.y = a.y & b.y;
    result.z = a.z & b.z;
    result.w = a.w & b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_and_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_or_Int4 */
static inline btrc_Int4 __btrc_gpu_or_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = a.x | b.x;
    result.y = a.y | b.y;
    result.z = a.z | b.z;
    result.w = a.w | b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_or_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_xor_Int4 */
static inline btrc_Int4 __btrc_gpu_xor_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = a.x ^ b.x;
    result.y = a.y ^ b.y;
    result.z = a.z ^ b.z;
    result.w = a.w ^ b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_xor_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_shl_Int4 */
static inline btrc_Int4 __btrc_gpu_shl_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = (int32_t)((uint32_t)a.x << ((uint32_t)b.x & 31u));
    result.y = (int32_t)((uint32_t)a.y << ((uint32_t)b.y & 31u));
    result.z = (int32_t)((uint32_t)a.z << ((uint32_t)b.z & 31u));
    result.w = (int32_t)((uint32_t)a.w << ((uint32_t)b.w & 31u));
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shl_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_shr_Int4 */
static inline btrc_Int4 __btrc_gpu_shr_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = a.x >> ((uint32_t)b.x & 31u);
    result.y = a.y >> ((uint32_t)b.y & 31u);
    result.z = a.z >> ((uint32_t)b.z & 31u);
    result.w = a.w >> ((uint32_t)b.w & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shr_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_Int4 */
static inline btrc_Int4 __btrc_gpu_neg_Int4(btrc_Int4 a) {
    btrc_Int4 result;
    result.x = (int32_t)(0u - (uint32_t)a.x);
    result.y = (int32_t)(0u - (uint32_t)a.y);
    result.z = (int32_t)(0u - (uint32_t)a.z);
    result.w = (int32_t)(0u - (uint32_t)a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_not_Int4 */
static inline btrc_Int4 __btrc_gpu_not_Int4(btrc_Int4 a) {
    btrc_Int4 result;
    result.x = ~a.x;
    result.y = ~a.y;
    result.z = ~a.z;
    result.w = ~a.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_not_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_Int4 */
static inline bool __btrc_gpu_eq_Int4(btrc_Int4 a, btrc_Int4 b) {
    return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Int4 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline int32_t __btrc_gpu_get_Int4(btrc_Int4 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    case 2: return v.z;
    case 3: return v.w;
    default: return 0;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Int4 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline int32_t* __btrc_gpu_at_Int4(btrc_Int4* v, int64_t i) {
    static _Thread_local int32_t discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    case 2: return &v->z;
    case 3: return &v->w;
    default:
        discarded = 0;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_Int4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int2 __btrc_gpu_swizzle2_Int4(btrc_Int4 v, int a, int b) {
    btrc_Int2 result;
    result.x = __btrc_gpu_get_Int4(v, a);
    result.y = __btrc_gpu_get_Int4(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_Int4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int3 __btrc_gpu_swizzle3_Int4(btrc_Int4 v, int a, int b, int c) {
    btrc_Int3 result;
    result.x = __btrc_gpu_get_Int4(v, a);
    result.y = __btrc_gpu_get_Int4(v, b);
    result.z = __btrc_gpu_get_Int4(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_Int4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_Int4 __btrc_gpu_swizzle4_Int4(btrc_Int4 v, int a, int b, int c, int d) {
    btrc_Int4 result;
    result.x = __btrc_gpu_get_Int4(v, a);
    result.y = __btrc_gpu_get_Int4(v, b);
    result.z = __btrc_gpu_get_Int4(v, c);
    result.w = __btrc_gpu_get_Int4(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat21_Int3 */
static inline btrc_Int3 __btrc_gpu_concat21_Int3(btrc_Int2 xy, int32_t z) {
    btrc_Int3 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat21_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_concat31_Int4 */
static inline btrc_Int4 __btrc_gpu_concat31_Int4(btrc_Int3 xyz, int32_t w) {
    btrc_Int4 result;
    result.x = xyz.x;
    result.y = xyz.y;
    result.z = xyz.z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat31_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat22_Int4 */
static inline btrc_Int4 __btrc_gpu_concat22_Int4(btrc_Int2 xy, btrc_Int2 zw) {
    btrc_Int4 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = zw.x;
    result.w = zw.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat22_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat211_Int4 */
static inline btrc_Int4 __btrc_gpu_concat211_Int4(btrc_Int2 xy, int32_t z, int32_t w) {
    btrc_Int4 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat211_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_make_UInt2 */
static inline btrc_UInt2 __btrc_gpu_make_UInt2(uint32_t x, uint32_t y) {
    btrc_UInt2 result;
    result.x = x;
    result.y = y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_UInt2 */
static inline btrc_UInt2 __btrc_gpu_splat_UInt2(uint32_t value) {
    btrc_UInt2 result;
    result.x = value;
    result.y = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_add_UInt2 */
static inline btrc_UInt2 __btrc_gpu_add_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x + b.x;
    result.y = a.y + b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_UInt2 */
static inline btrc_UInt2 __btrc_gpu_sub_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x - b.x;
    result.y = a.y - b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_UInt2 */
static inline btrc_UInt2 __btrc_gpu_mul_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x * b.x;
    result.y = a.y * b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_div_UInt2 */
static inline btrc_UInt2 __btrc_gpu_div_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = b.x == 0u ? 0u : a.x / b.x;
    result.y = b.y == 0u ? 0u : a.y / b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_rem_UInt2 */
static inline btrc_UInt2 __btrc_gpu_rem_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = b.x == 0u ? 0u : a.x % b.x;
    result.y = b.y == 0u ? 0u : a.y % b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_rem_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_and_UInt2 */
static inline btrc_UInt2 __btrc_gpu_and_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x & b.x;
    result.y = a.y & b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_and_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_or_UInt2 */
static inline btrc_UInt2 __btrc_gpu_or_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x | b.x;
    result.y = a.y | b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_or_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_xor_UInt2 */
static inline btrc_UInt2 __btrc_gpu_xor_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x ^ b.x;
    result.y = a.y ^ b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_xor_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_shl_UInt2 */
static inline btrc_UInt2 __btrc_gpu_shl_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x << (b.x & 31u);
    result.y = a.y << (b.y & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shl_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_shr_UInt2 */
static inline btrc_UInt2 __btrc_gpu_shr_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x >> (b.x & 31u);
    result.y = a.y >> (b.y & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shr_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_UInt2 */
static inline btrc_UInt2 __btrc_gpu_neg_UInt2(btrc_UInt2 a) {
    btrc_UInt2 result;
    result.x = 0u - a.x;
    result.y = 0u - a.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_not_UInt2 */
static inline btrc_UInt2 __btrc_gpu_not_UInt2(btrc_UInt2 a) {
    btrc_UInt2 result;
    result.x = ~a.x;
    result.y = ~a.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_not_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_UInt2 */
static inline bool __btrc_gpu_eq_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    return a.x == b.x && a.y == b.y;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_get_UInt2 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline uint32_t __btrc_gpu_get_UInt2(btrc_UInt2 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    default: return 0u;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_at_UInt2 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline uint32_t* __btrc_gpu_at_UInt2(btrc_UInt2* v, int64_t i) {
    static _Thread_local uint32_t discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    default:
        discarded = 0u;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_UInt2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt2 __btrc_gpu_swizzle2_UInt2(btrc_UInt2 v, int a, int b) {
    btrc_UInt2 result;
    result.x = __btrc_gpu_get_UInt2(v, a);
    result.y = __btrc_gpu_get_UInt2(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_UInt2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt3 __btrc_gpu_swizzle3_UInt2(btrc_UInt2 v, int a, int b, int c) {
    btrc_UInt3 result;
    result.x = __btrc_gpu_get_UInt2(v, a);
    result.y = __btrc_gpu_get_UInt2(v, b);
    result.z = __btrc_gpu_get_UInt2(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_UInt2 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt4 __btrc_gpu_swizzle4_UInt2(btrc_UInt2 v, int a, int b, int c, int d) {
    btrc_UInt4 result;
    result.x = __btrc_gpu_get_UInt2(v, a);
    result.y = __btrc_gpu_get_UInt2(v, b);
    result.z = __btrc_gpu_get_UInt2(v, c);
    result.w = __btrc_gpu_get_UInt2(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_make_UInt3 */
static inline btrc_UInt3 __btrc_gpu_make_UInt3(uint32_t x, uint32_t y, uint32_t z) {
    btrc_UInt3 result;
    result.x = x;
    result.y = y;
    result.z = z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_UInt3 */
static inline btrc_UInt3 __btrc_gpu_splat_UInt3(uint32_t value) {
    btrc_UInt3 result;
    result.x = value;
    result.y = value;
    result.z = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_add_UInt3 */
static inline btrc_UInt3 __btrc_gpu_add_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x + b.x;
    result.y = a.y + b.y;
    result.z = a.z + b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_UInt3 */
static inline btrc_UInt3 __btrc_gpu_sub_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x - b.x;
    result.y = a.y - b.y;
    result.z = a.z - b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_UInt3 */
static inline btrc_UInt3 __btrc_gpu_mul_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x * b.x;
    result.y = a.y * b.y;
    result.z = a.z * b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_div_UInt3 */
static inline btrc_UInt3 __btrc_gpu_div_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = b.x == 0u ? 0u : a.x / b.x;
    result.y = b.y == 0u ? 0u : a.y / b.y;
    result.z = b.z == 0u ? 0u : a.z / b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_rem_UInt3 */
static inline btrc_UInt3 __btrc_gpu_rem_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = b.x == 0u ? 0u : a.x % b.x;
    result.y = b.y == 0u ? 0u : a.y % b.y;
    result.z = b.z == 0u ? 0u : a.z % b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_rem_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_and_UInt3 */
static inline btrc_UInt3 __btrc_gpu_and_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x & b.x;
    result.y = a.y & b.y;
    result.z = a.z & b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_and_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_or_UInt3 */
static inline btrc_UInt3 __btrc_gpu_or_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x | b.x;
    result.y = a.y | b.y;
    result.z = a.z | b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_or_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_xor_UInt3 */
static inline btrc_UInt3 __btrc_gpu_xor_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x ^ b.x;
    result.y = a.y ^ b.y;
    result.z = a.z ^ b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_xor_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_shl_UInt3 */
static inline btrc_UInt3 __btrc_gpu_shl_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x << (b.x & 31u);
    result.y = a.y << (b.y & 31u);
    result.z = a.z << (b.z & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shl_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_shr_UInt3 */
static inline btrc_UInt3 __btrc_gpu_shr_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x >> (b.x & 31u);
    result.y = a.y >> (b.y & 31u);
    result.z = a.z >> (b.z & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shr_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_UInt3 */
static inline btrc_UInt3 __btrc_gpu_neg_UInt3(btrc_UInt3 a) {
    btrc_UInt3 result;
    result.x = 0u - a.x;
    result.y = 0u - a.y;
    result.z = 0u - a.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_not_UInt3 */
static inline btrc_UInt3 __btrc_gpu_not_UInt3(btrc_UInt3 a) {
    btrc_UInt3 result;
    result.x = ~a.x;
    result.y = ~a.y;
    result.z = ~a.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_not_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_UInt3 */
static inline bool __btrc_gpu_eq_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    return a.x == b.x && a.y == b.y && a.z == b.z;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_get_UInt3 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline uint32_t __btrc_gpu_get_UInt3(btrc_UInt3 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    case 2: return v.z;
    default: return 0u;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_at_UInt3 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline uint32_t* __btrc_gpu_at_UInt3(btrc_UInt3* v, int64_t i) {
    static _Thread_local uint32_t discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    case 2: return &v->z;
    default:
        discarded = 0u;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_UInt3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt2 __btrc_gpu_swizzle2_UInt3(btrc_UInt3 v, int a, int b) {
    btrc_UInt2 result;
    result.x = __btrc_gpu_get_UInt3(v, a);
    result.y = __btrc_gpu_get_UInt3(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_UInt3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt3 __btrc_gpu_swizzle3_UInt3(btrc_UInt3 v, int a, int b, int c) {
    btrc_UInt3 result;
    result.x = __btrc_gpu_get_UInt3(v, a);
    result.y = __btrc_gpu_get_UInt3(v, b);
    result.z = __btrc_gpu_get_UInt3(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_UInt3 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt4 __btrc_gpu_swizzle4_UInt3(btrc_UInt3 v, int a, int b, int c, int d) {
    btrc_UInt4 result;
    result.x = __btrc_gpu_get_UInt3(v, a);
    result.y = __btrc_gpu_get_UInt3(v, b);
    result.z = __btrc_gpu_get_UInt3(v, c);
    result.w = __btrc_gpu_get_UInt3(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_make_UInt4 */
static inline btrc_UInt4 __btrc_gpu_make_UInt4(uint32_t x, uint32_t y, uint32_t z, uint32_t w) {
    btrc_UInt4 result;
    result.x = x;
    result.y = y;
    result.z = z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_UInt4 */
static inline btrc_UInt4 __btrc_gpu_splat_UInt4(uint32_t value) {
    btrc_UInt4 result;
    result.x = value;
    result.y = value;
    result.z = value;
    result.w = value;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_add_UInt4 */
static inline btrc_UInt4 __btrc_gpu_add_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x + b.x;
    result.y = a.y + b.y;
    result.z = a.z + b.z;
    result.w = a.w + b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_UInt4 */
static inline btrc_UInt4 __btrc_gpu_sub_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x - b.x;
    result.y = a.y - b.y;
    result.z = a.z - b.z;
    result.w = a.w - b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_UInt4 */
static inline btrc_UInt4 __btrc_gpu_mul_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x * b.x;
    result.y = a.y * b.y;
    result.z = a.z * b.z;
    result.w = a.w * b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_div_UInt4 */
static inline btrc_UInt4 __btrc_gpu_div_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = b.x == 0u ? 0u : a.x / b.x;
    result.y = b.y == 0u ? 0u : a.y / b.y;
    result.z = b.z == 0u ? 0u : a.z / b.z;
    result.w = b.w == 0u ? 0u : a.w / b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_div_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_rem_UInt4 */
static inline btrc_UInt4 __btrc_gpu_rem_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = b.x == 0u ? 0u : a.x % b.x;
    result.y = b.y == 0u ? 0u : a.y % b.y;
    result.z = b.z == 0u ? 0u : a.z % b.z;
    result.w = b.w == 0u ? 0u : a.w % b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_rem_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_and_UInt4 */
static inline btrc_UInt4 __btrc_gpu_and_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x & b.x;
    result.y = a.y & b.y;
    result.z = a.z & b.z;
    result.w = a.w & b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_and_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_or_UInt4 */
static inline btrc_UInt4 __btrc_gpu_or_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x | b.x;
    result.y = a.y | b.y;
    result.z = a.z | b.z;
    result.w = a.w | b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_or_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_xor_UInt4 */
static inline btrc_UInt4 __btrc_gpu_xor_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x ^ b.x;
    result.y = a.y ^ b.y;
    result.z = a.z ^ b.z;
    result.w = a.w ^ b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_xor_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_shl_UInt4 */
static inline btrc_UInt4 __btrc_gpu_shl_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x << (b.x & 31u);
    result.y = a.y << (b.y & 31u);
    result.z = a.z << (b.z & 31u);
    result.w = a.w << (b.w & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shl_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_shr_UInt4 */
static inline btrc_UInt4 __btrc_gpu_shr_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x >> (b.x & 31u);
    result.y = a.y >> (b.y & 31u);
    result.z = a.z >> (b.z & 31u);
    result.w = a.w >> (b.w & 31u);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_shr_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_neg_UInt4 */
static inline btrc_UInt4 __btrc_gpu_neg_UInt4(btrc_UInt4 a) {
    btrc_UInt4 result;
    result.x = 0u - a.x;
    result.y = 0u - a.y;
    result.z = 0u - a.z;
    result.w = 0u - a.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_neg_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_not_UInt4 */
static inline btrc_UInt4 __btrc_gpu_not_UInt4(btrc_UInt4 a) {
    btrc_UInt4 result;
    result.x = ~a.x;
    result.y = ~a.y;
    result.z = ~a.z;
    result.w = ~a.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_not_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_eq_UInt4 */
static inline bool __btrc_gpu_eq_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;
}
/* btrc-runtime-helper:end __btrc_gpu_eq_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_get_UInt4 */
/* Component i; zero outside the vector (docs/design/gpu-native.md 2.9). */
static inline uint32_t __btrc_gpu_get_UInt4(btrc_UInt4 v, int64_t i) {
    switch (i) {
    case 0: return v.x;
    case 1: return v.y;
    case 2: return v.z;
    case 3: return v.w;
    default: return 0u;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_get_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_at_UInt4 */
/* Component i as storage; outside the vector a write is discarded and a read is zero. */
static inline uint32_t* __btrc_gpu_at_UInt4(btrc_UInt4* v, int64_t i) {
    static _Thread_local uint32_t discarded;
    switch (i) {
    case 0: return &v->x;
    case 1: return &v->y;
    case 2: return &v->z;
    case 3: return &v->w;
    default:
        discarded = 0u;
        return &discarded;
    }
}
/* btrc-runtime-helper:end __btrc_gpu_at_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle2_UInt4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt2 __btrc_gpu_swizzle2_UInt4(btrc_UInt4 v, int a, int b) {
    btrc_UInt2 result;
    result.x = __btrc_gpu_get_UInt4(v, a);
    result.y = __btrc_gpu_get_UInt4(v, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle2_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle3_UInt4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt3 __btrc_gpu_swizzle3_UInt4(btrc_UInt4 v, int a, int b, int c) {
    btrc_UInt3 result;
    result.x = __btrc_gpu_get_UInt4(v, a);
    result.y = __btrc_gpu_get_UInt4(v, b);
    result.z = __btrc_gpu_get_UInt4(v, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle3_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_swizzle4_UInt4 */
/* The components named by a swizzle, as component indexes. */
static inline btrc_UInt4 __btrc_gpu_swizzle4_UInt4(btrc_UInt4 v, int a, int b, int c, int d) {
    btrc_UInt4 result;
    result.x = __btrc_gpu_get_UInt4(v, a);
    result.y = __btrc_gpu_get_UInt4(v, b);
    result.z = __btrc_gpu_get_UInt4(v, c);
    result.w = __btrc_gpu_get_UInt4(v, d);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_swizzle4_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat21_UInt3 */
static inline btrc_UInt3 __btrc_gpu_concat21_UInt3(btrc_UInt2 xy, uint32_t z) {
    btrc_UInt3 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat21_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_concat31_UInt4 */
static inline btrc_UInt4 __btrc_gpu_concat31_UInt4(btrc_UInt3 xyz, uint32_t w) {
    btrc_UInt4 result;
    result.x = xyz.x;
    result.y = xyz.y;
    result.z = xyz.z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat31_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat22_UInt4 */
static inline btrc_UInt4 __btrc_gpu_concat22_UInt4(btrc_UInt2 xy, btrc_UInt2 zw) {
    btrc_UInt4 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = zw.x;
    result.w = zw.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat22_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_concat211_UInt4 */
static inline btrc_UInt4 __btrc_gpu_concat211_UInt4(btrc_UInt2 xy, uint32_t z, uint32_t w) {
    btrc_UInt4 result;
    result.x = xy.x;
    result.y = xy.y;
    result.z = z;
    result.w = w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_concat211_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Float2_Int2 */
static inline btrc_Float2 __btrc_gpu_convert_Float2_Int2(btrc_Int2 v) {
    btrc_Float2 result;
    result.x = (float)v.x;
    result.y = (float)v.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Float2_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Float2_UInt2 */
static inline btrc_Float2 __btrc_gpu_convert_Float2_UInt2(btrc_UInt2 v) {
    btrc_Float2 result;
    result.x = (float)v.x;
    result.y = (float)v.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Float2_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Int2_Float2 */
static inline btrc_Int2 __btrc_gpu_convert_Int2_Float2(btrc_Float2 v) {
    btrc_Int2 result;
    result.x = (int32_t)v.x;
    result.y = (int32_t)v.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Int2_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Int2_UInt2 */
static inline btrc_Int2 __btrc_gpu_convert_Int2_UInt2(btrc_UInt2 v) {
    btrc_Int2 result;
    result.x = (int32_t)v.x;
    result.y = (int32_t)v.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Int2_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_UInt2_Float2 */
static inline btrc_UInt2 __btrc_gpu_convert_UInt2_Float2(btrc_Float2 v) {
    btrc_UInt2 result;
    result.x = (uint32_t)v.x;
    result.y = (uint32_t)v.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_UInt2_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_UInt2_Int2 */
static inline btrc_UInt2 __btrc_gpu_convert_UInt2_Int2(btrc_Int2 v) {
    btrc_UInt2 result;
    result.x = (uint32_t)v.x;
    result.y = (uint32_t)v.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_UInt2_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Float3_Int3 */
static inline btrc_Float3 __btrc_gpu_convert_Float3_Int3(btrc_Int3 v) {
    btrc_Float3 result;
    result.x = (float)v.x;
    result.y = (float)v.y;
    result.z = (float)v.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Float3_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Float3_UInt3 */
static inline btrc_Float3 __btrc_gpu_convert_Float3_UInt3(btrc_UInt3 v) {
    btrc_Float3 result;
    result.x = (float)v.x;
    result.y = (float)v.y;
    result.z = (float)v.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Float3_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Int3_Float3 */
static inline btrc_Int3 __btrc_gpu_convert_Int3_Float3(btrc_Float3 v) {
    btrc_Int3 result;
    result.x = (int32_t)v.x;
    result.y = (int32_t)v.y;
    result.z = (int32_t)v.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Int3_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Int3_UInt3 */
static inline btrc_Int3 __btrc_gpu_convert_Int3_UInt3(btrc_UInt3 v) {
    btrc_Int3 result;
    result.x = (int32_t)v.x;
    result.y = (int32_t)v.y;
    result.z = (int32_t)v.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Int3_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_UInt3_Float3 */
static inline btrc_UInt3 __btrc_gpu_convert_UInt3_Float3(btrc_Float3 v) {
    btrc_UInt3 result;
    result.x = (uint32_t)v.x;
    result.y = (uint32_t)v.y;
    result.z = (uint32_t)v.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_UInt3_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_UInt3_Int3 */
static inline btrc_UInt3 __btrc_gpu_convert_UInt3_Int3(btrc_Int3 v) {
    btrc_UInt3 result;
    result.x = (uint32_t)v.x;
    result.y = (uint32_t)v.y;
    result.z = (uint32_t)v.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_UInt3_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Float4_Int4 */
static inline btrc_Float4 __btrc_gpu_convert_Float4_Int4(btrc_Int4 v) {
    btrc_Float4 result;
    result.x = (float)v.x;
    result.y = (float)v.y;
    result.z = (float)v.z;
    result.w = (float)v.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Float4_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Float4_UInt4 */
static inline btrc_Float4 __btrc_gpu_convert_Float4_UInt4(btrc_UInt4 v) {
    btrc_Float4 result;
    result.x = (float)v.x;
    result.y = (float)v.y;
    result.z = (float)v.z;
    result.w = (float)v.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Float4_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Int4_Float4 */
static inline btrc_Int4 __btrc_gpu_convert_Int4_Float4(btrc_Float4 v) {
    btrc_Int4 result;
    result.x = (int32_t)v.x;
    result.y = (int32_t)v.y;
    result.z = (int32_t)v.z;
    result.w = (int32_t)v.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Int4_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_Int4_UInt4 */
static inline btrc_Int4 __btrc_gpu_convert_Int4_UInt4(btrc_UInt4 v) {
    btrc_Int4 result;
    result.x = (int32_t)v.x;
    result.y = (int32_t)v.y;
    result.z = (int32_t)v.z;
    result.w = (int32_t)v.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_Int4_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_UInt4_Float4 */
static inline btrc_UInt4 __btrc_gpu_convert_UInt4_Float4(btrc_Float4 v) {
    btrc_UInt4 result;
    result.x = (uint32_t)v.x;
    result.y = (uint32_t)v.y;
    result.z = (uint32_t)v.z;
    result.w = (uint32_t)v.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_UInt4_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_convert_UInt4_Int4 */
static inline btrc_UInt4 __btrc_gpu_convert_UInt4_Int4(btrc_Int4 v) {
    btrc_UInt4 result;
    result.x = (uint32_t)v.x;
    result.y = (uint32_t)v.y;
    result.z = (uint32_t)v.z;
    result.w = (uint32_t)v.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_convert_UInt4_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Matrix3x3 */
static inline btrc_Matrix3x3 __btrc_gpu_add_Matrix3x3(btrc_Matrix3x3 a, btrc_Matrix3x3 b) {
    btrc_Matrix3x3 result;
    result.columns[0].x = a.columns[0].x + b.columns[0].x;
    result.columns[0].y = a.columns[0].y + b.columns[0].y;
    result.columns[0].z = a.columns[0].z + b.columns[0].z;
    result.columns[1].x = a.columns[1].x + b.columns[1].x;
    result.columns[1].y = a.columns[1].y + b.columns[1].y;
    result.columns[1].z = a.columns[1].z + b.columns[1].z;
    result.columns[2].x = a.columns[2].x + b.columns[2].x;
    result.columns[2].y = a.columns[2].y + b.columns[2].y;
    result.columns[2].z = a.columns[2].z + b.columns[2].z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Matrix3x3 */
static inline btrc_Matrix3x3 __btrc_gpu_sub_Matrix3x3(btrc_Matrix3x3 a, btrc_Matrix3x3 b) {
    btrc_Matrix3x3 result;
    result.columns[0].x = a.columns[0].x - b.columns[0].x;
    result.columns[0].y = a.columns[0].y - b.columns[0].y;
    result.columns[0].z = a.columns[0].z - b.columns[0].z;
    result.columns[1].x = a.columns[1].x - b.columns[1].x;
    result.columns[1].y = a.columns[1].y - b.columns[1].y;
    result.columns[1].z = a.columns[1].z - b.columns[1].z;
    result.columns[2].x = a.columns[2].x - b.columns[2].x;
    result.columns[2].y = a.columns[2].y - b.columns[2].y;
    result.columns[2].z = a.columns[2].z - b.columns[2].z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Matrix3x3 */
/* The linear-algebra product; each element sums its products in column order. */
static inline btrc_Matrix3x3 __btrc_gpu_mul_Matrix3x3(btrc_Matrix3x3 a, btrc_Matrix3x3 b) {
    btrc_Matrix3x3 result;
    {
        float sum = a.columns[0].x * b.columns[0].x;
        float product1 = a.columns[1].x * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[0].z;
        sum = sum + product2;
        result.columns[0].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[0].x;
        float product1 = a.columns[1].y * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[0].z;
        sum = sum + product2;
        result.columns[0].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[0].x;
        float product1 = a.columns[1].z * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[0].z;
        sum = sum + product2;
        result.columns[0].z = sum;
    }
    {
        float sum = a.columns[0].x * b.columns[1].x;
        float product1 = a.columns[1].x * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[1].z;
        sum = sum + product2;
        result.columns[1].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[1].x;
        float product1 = a.columns[1].y * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[1].z;
        sum = sum + product2;
        result.columns[1].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[1].x;
        float product1 = a.columns[1].z * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[1].z;
        sum = sum + product2;
        result.columns[1].z = sum;
    }
    {
        float sum = a.columns[0].x * b.columns[2].x;
        float product1 = a.columns[1].x * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[2].z;
        sum = sum + product2;
        result.columns[2].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[2].x;
        float product1 = a.columns[1].y * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[2].z;
        sum = sum + product2;
        result.columns[2].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[2].x;
        float product1 = a.columns[1].z * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[2].z;
        sum = sum + product2;
        result.columns[2].z = sum;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_mulvec_Matrix3x3 */
/* Matrix times column vector. */
static inline btrc_Float3 __btrc_gpu_mulvec_Matrix3x3(btrc_Matrix3x3 m, btrc_Float3 v) {
    btrc_Float3 result;
    {
        float sum = m.columns[0].x * v.x;
        float product1 = m.columns[1].x * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].x * v.z;
        sum = sum + product2;
        result.x = sum;
    }
    {
        float sum = m.columns[0].y * v.x;
        float product1 = m.columns[1].y * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].y * v.z;
        sum = sum + product2;
        result.y = sum;
    }
    {
        float sum = m.columns[0].z * v.x;
        float product1 = m.columns[1].z * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].z * v.z;
        sum = sum + product2;
        result.z = sum;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mulvec_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_vecmul_Matrix3x3 */
/* Row vector times matrix. */
static inline btrc_Float3 __btrc_gpu_vecmul_Matrix3x3(btrc_Float3 v, btrc_Matrix3x3 m) {
    btrc_Float3 result;
    {
        float sum = v.x * m.columns[0].x;
        float product1 = v.y * m.columns[0].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[0].z;
        sum = sum + product2;
        result.x = sum;
    }
    {
        float sum = v.x * m.columns[1].x;
        float product1 = v.y * m.columns[1].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[1].z;
        sum = sum + product2;
        result.y = sum;
    }
    {
        float sum = v.x * m.columns[2].x;
        float product1 = v.y * m.columns[2].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[2].z;
        sum = sum + product2;
        result.z = sum;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_vecmul_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_scale_Matrix3x3 */
static inline btrc_Matrix3x3 __btrc_gpu_scale_Matrix3x3(btrc_Matrix3x3 m, float s) {
    btrc_Matrix3x3 result;
    result.columns[0].x = m.columns[0].x * s;
    result.columns[0].y = m.columns[0].y * s;
    result.columns[0].z = m.columns[0].z * s;
    result.columns[1].x = m.columns[1].x * s;
    result.columns[1].y = m.columns[1].y * s;
    result.columns[1].z = m.columns[1].z * s;
    result.columns[2].x = m.columns[2].x * s;
    result.columns[2].y = m.columns[2].y * s;
    result.columns[2].z = m.columns[2].z * s;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_scale_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Matrix3x3 */
static inline btrc_Matrix3x3 __btrc_gpu_make_Matrix3x3(btrc_Float3 c0, btrc_Float3 c1, btrc_Float3 c2) {
    btrc_Matrix3x3 result;
    result.columns[0] = c0;
    result.columns[1] = c1;
    result.columns[2] = c2;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Matrix3x3 */
/* s on the diagonal, zero elsewhere. */
static inline btrc_Matrix3x3 __btrc_gpu_splat_Matrix3x3(float s) {
    btrc_Matrix3x3 result;
    result.columns[0].x = s;
    result.columns[0].y = 0.0f;
    result.columns[0].z = 0.0f;
    result.columns[1].x = 0.0f;
    result.columns[1].y = s;
    result.columns[1].z = 0.0f;
    result.columns[2].x = 0.0f;
    result.columns[2].y = 0.0f;
    result.columns[2].z = s;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Matrix3x3 */
/* Column c; zero outside the matrix. */
static inline btrc_Float3 __btrc_gpu_get_Matrix3x3(btrc_Matrix3x3 m, int64_t c) {
    btrc_Float3 zero;
    if (c >= 0 && c < 3) {
        return m.columns[c];
    }
    zero.x = 0.0f;
    zero.y = 0.0f;
    zero.z = 0.0f;
    return zero;
}
/* btrc-runtime-helper:end __btrc_gpu_get_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Matrix3x3 */
/* Column c as storage; outside the matrix a write is discarded and a read is zero. */
static inline btrc_Float3* __btrc_gpu_at_Matrix3x3(btrc_Matrix3x3* m, int64_t c) {
    static _Thread_local btrc_Float3 discarded;
    if (c >= 0 && c < 3) {
        return &m->columns[c];
    }
    discarded.x = 0.0f;
    discarded.y = 0.0f;
    discarded.z = 0.0f;
    return &discarded;
}
/* btrc-runtime-helper:end __btrc_gpu_at_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_transpose_Matrix3x3 */
static inline btrc_Matrix3x3 __btrc_gpu_transpose_Matrix3x3(btrc_Matrix3x3 m) {
    btrc_Matrix3x3 result;
    result.columns[0].x = m.columns[0].x;
    result.columns[0].y = m.columns[1].x;
    result.columns[0].z = m.columns[2].x;
    result.columns[1].x = m.columns[0].y;
    result.columns[1].y = m.columns[1].y;
    result.columns[1].z = m.columns[2].y;
    result.columns[2].x = m.columns[0].z;
    result.columns[2].y = m.columns[1].z;
    result.columns[2].z = m.columns[2].z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_transpose_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_add_Matrix4x4 */
static inline btrc_Matrix4x4 __btrc_gpu_add_Matrix4x4(btrc_Matrix4x4 a, btrc_Matrix4x4 b) {
    btrc_Matrix4x4 result;
    result.columns[0].x = a.columns[0].x + b.columns[0].x;
    result.columns[0].y = a.columns[0].y + b.columns[0].y;
    result.columns[0].z = a.columns[0].z + b.columns[0].z;
    result.columns[0].w = a.columns[0].w + b.columns[0].w;
    result.columns[1].x = a.columns[1].x + b.columns[1].x;
    result.columns[1].y = a.columns[1].y + b.columns[1].y;
    result.columns[1].z = a.columns[1].z + b.columns[1].z;
    result.columns[1].w = a.columns[1].w + b.columns[1].w;
    result.columns[2].x = a.columns[2].x + b.columns[2].x;
    result.columns[2].y = a.columns[2].y + b.columns[2].y;
    result.columns[2].z = a.columns[2].z + b.columns[2].z;
    result.columns[2].w = a.columns[2].w + b.columns[2].w;
    result.columns[3].x = a.columns[3].x + b.columns[3].x;
    result.columns[3].y = a.columns[3].y + b.columns[3].y;
    result.columns[3].z = a.columns[3].z + b.columns[3].z;
    result.columns[3].w = a.columns[3].w + b.columns[3].w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_add_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_sub_Matrix4x4 */
static inline btrc_Matrix4x4 __btrc_gpu_sub_Matrix4x4(btrc_Matrix4x4 a, btrc_Matrix4x4 b) {
    btrc_Matrix4x4 result;
    result.columns[0].x = a.columns[0].x - b.columns[0].x;
    result.columns[0].y = a.columns[0].y - b.columns[0].y;
    result.columns[0].z = a.columns[0].z - b.columns[0].z;
    result.columns[0].w = a.columns[0].w - b.columns[0].w;
    result.columns[1].x = a.columns[1].x - b.columns[1].x;
    result.columns[1].y = a.columns[1].y - b.columns[1].y;
    result.columns[1].z = a.columns[1].z - b.columns[1].z;
    result.columns[1].w = a.columns[1].w - b.columns[1].w;
    result.columns[2].x = a.columns[2].x - b.columns[2].x;
    result.columns[2].y = a.columns[2].y - b.columns[2].y;
    result.columns[2].z = a.columns[2].z - b.columns[2].z;
    result.columns[2].w = a.columns[2].w - b.columns[2].w;
    result.columns[3].x = a.columns[3].x - b.columns[3].x;
    result.columns[3].y = a.columns[3].y - b.columns[3].y;
    result.columns[3].z = a.columns[3].z - b.columns[3].z;
    result.columns[3].w = a.columns[3].w - b.columns[3].w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sub_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_mul_Matrix4x4 */
/* The linear-algebra product; each element sums its products in column order. */
static inline btrc_Matrix4x4 __btrc_gpu_mul_Matrix4x4(btrc_Matrix4x4 a, btrc_Matrix4x4 b) {
    btrc_Matrix4x4 result;
    {
        float sum = a.columns[0].x * b.columns[0].x;
        float product1 = a.columns[1].x * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[0].z;
        sum = sum + product2;
        float product3 = a.columns[3].x * b.columns[0].w;
        sum = sum + product3;
        result.columns[0].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[0].x;
        float product1 = a.columns[1].y * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[0].z;
        sum = sum + product2;
        float product3 = a.columns[3].y * b.columns[0].w;
        sum = sum + product3;
        result.columns[0].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[0].x;
        float product1 = a.columns[1].z * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[0].z;
        sum = sum + product2;
        float product3 = a.columns[3].z * b.columns[0].w;
        sum = sum + product3;
        result.columns[0].z = sum;
    }
    {
        float sum = a.columns[0].w * b.columns[0].x;
        float product1 = a.columns[1].w * b.columns[0].y;
        sum = sum + product1;
        float product2 = a.columns[2].w * b.columns[0].z;
        sum = sum + product2;
        float product3 = a.columns[3].w * b.columns[0].w;
        sum = sum + product3;
        result.columns[0].w = sum;
    }
    {
        float sum = a.columns[0].x * b.columns[1].x;
        float product1 = a.columns[1].x * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[1].z;
        sum = sum + product2;
        float product3 = a.columns[3].x * b.columns[1].w;
        sum = sum + product3;
        result.columns[1].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[1].x;
        float product1 = a.columns[1].y * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[1].z;
        sum = sum + product2;
        float product3 = a.columns[3].y * b.columns[1].w;
        sum = sum + product3;
        result.columns[1].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[1].x;
        float product1 = a.columns[1].z * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[1].z;
        sum = sum + product2;
        float product3 = a.columns[3].z * b.columns[1].w;
        sum = sum + product3;
        result.columns[1].z = sum;
    }
    {
        float sum = a.columns[0].w * b.columns[1].x;
        float product1 = a.columns[1].w * b.columns[1].y;
        sum = sum + product1;
        float product2 = a.columns[2].w * b.columns[1].z;
        sum = sum + product2;
        float product3 = a.columns[3].w * b.columns[1].w;
        sum = sum + product3;
        result.columns[1].w = sum;
    }
    {
        float sum = a.columns[0].x * b.columns[2].x;
        float product1 = a.columns[1].x * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[2].z;
        sum = sum + product2;
        float product3 = a.columns[3].x * b.columns[2].w;
        sum = sum + product3;
        result.columns[2].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[2].x;
        float product1 = a.columns[1].y * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[2].z;
        sum = sum + product2;
        float product3 = a.columns[3].y * b.columns[2].w;
        sum = sum + product3;
        result.columns[2].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[2].x;
        float product1 = a.columns[1].z * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[2].z;
        sum = sum + product2;
        float product3 = a.columns[3].z * b.columns[2].w;
        sum = sum + product3;
        result.columns[2].z = sum;
    }
    {
        float sum = a.columns[0].w * b.columns[2].x;
        float product1 = a.columns[1].w * b.columns[2].y;
        sum = sum + product1;
        float product2 = a.columns[2].w * b.columns[2].z;
        sum = sum + product2;
        float product3 = a.columns[3].w * b.columns[2].w;
        sum = sum + product3;
        result.columns[2].w = sum;
    }
    {
        float sum = a.columns[0].x * b.columns[3].x;
        float product1 = a.columns[1].x * b.columns[3].y;
        sum = sum + product1;
        float product2 = a.columns[2].x * b.columns[3].z;
        sum = sum + product2;
        float product3 = a.columns[3].x * b.columns[3].w;
        sum = sum + product3;
        result.columns[3].x = sum;
    }
    {
        float sum = a.columns[0].y * b.columns[3].x;
        float product1 = a.columns[1].y * b.columns[3].y;
        sum = sum + product1;
        float product2 = a.columns[2].y * b.columns[3].z;
        sum = sum + product2;
        float product3 = a.columns[3].y * b.columns[3].w;
        sum = sum + product3;
        result.columns[3].y = sum;
    }
    {
        float sum = a.columns[0].z * b.columns[3].x;
        float product1 = a.columns[1].z * b.columns[3].y;
        sum = sum + product1;
        float product2 = a.columns[2].z * b.columns[3].z;
        sum = sum + product2;
        float product3 = a.columns[3].z * b.columns[3].w;
        sum = sum + product3;
        result.columns[3].z = sum;
    }
    {
        float sum = a.columns[0].w * b.columns[3].x;
        float product1 = a.columns[1].w * b.columns[3].y;
        sum = sum + product1;
        float product2 = a.columns[2].w * b.columns[3].z;
        sum = sum + product2;
        float product3 = a.columns[3].w * b.columns[3].w;
        sum = sum + product3;
        result.columns[3].w = sum;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mul_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_mulvec_Matrix4x4 */
/* Matrix times column vector. */
static inline btrc_Float4 __btrc_gpu_mulvec_Matrix4x4(btrc_Matrix4x4 m, btrc_Float4 v) {
    btrc_Float4 result;
    {
        float sum = m.columns[0].x * v.x;
        float product1 = m.columns[1].x * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].x * v.z;
        sum = sum + product2;
        float product3 = m.columns[3].x * v.w;
        sum = sum + product3;
        result.x = sum;
    }
    {
        float sum = m.columns[0].y * v.x;
        float product1 = m.columns[1].y * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].y * v.z;
        sum = sum + product2;
        float product3 = m.columns[3].y * v.w;
        sum = sum + product3;
        result.y = sum;
    }
    {
        float sum = m.columns[0].z * v.x;
        float product1 = m.columns[1].z * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].z * v.z;
        sum = sum + product2;
        float product3 = m.columns[3].z * v.w;
        sum = sum + product3;
        result.z = sum;
    }
    {
        float sum = m.columns[0].w * v.x;
        float product1 = m.columns[1].w * v.y;
        sum = sum + product1;
        float product2 = m.columns[2].w * v.z;
        sum = sum + product2;
        float product3 = m.columns[3].w * v.w;
        sum = sum + product3;
        result.w = sum;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mulvec_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_vecmul_Matrix4x4 */
/* Row vector times matrix. */
static inline btrc_Float4 __btrc_gpu_vecmul_Matrix4x4(btrc_Float4 v, btrc_Matrix4x4 m) {
    btrc_Float4 result;
    {
        float sum = v.x * m.columns[0].x;
        float product1 = v.y * m.columns[0].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[0].z;
        sum = sum + product2;
        float product3 = v.w * m.columns[0].w;
        sum = sum + product3;
        result.x = sum;
    }
    {
        float sum = v.x * m.columns[1].x;
        float product1 = v.y * m.columns[1].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[1].z;
        sum = sum + product2;
        float product3 = v.w * m.columns[1].w;
        sum = sum + product3;
        result.y = sum;
    }
    {
        float sum = v.x * m.columns[2].x;
        float product1 = v.y * m.columns[2].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[2].z;
        sum = sum + product2;
        float product3 = v.w * m.columns[2].w;
        sum = sum + product3;
        result.z = sum;
    }
    {
        float sum = v.x * m.columns[3].x;
        float product1 = v.y * m.columns[3].y;
        sum = sum + product1;
        float product2 = v.z * m.columns[3].z;
        sum = sum + product2;
        float product3 = v.w * m.columns[3].w;
        sum = sum + product3;
        result.w = sum;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_vecmul_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_scale_Matrix4x4 */
static inline btrc_Matrix4x4 __btrc_gpu_scale_Matrix4x4(btrc_Matrix4x4 m, float s) {
    btrc_Matrix4x4 result;
    result.columns[0].x = m.columns[0].x * s;
    result.columns[0].y = m.columns[0].y * s;
    result.columns[0].z = m.columns[0].z * s;
    result.columns[0].w = m.columns[0].w * s;
    result.columns[1].x = m.columns[1].x * s;
    result.columns[1].y = m.columns[1].y * s;
    result.columns[1].z = m.columns[1].z * s;
    result.columns[1].w = m.columns[1].w * s;
    result.columns[2].x = m.columns[2].x * s;
    result.columns[2].y = m.columns[2].y * s;
    result.columns[2].z = m.columns[2].z * s;
    result.columns[2].w = m.columns[2].w * s;
    result.columns[3].x = m.columns[3].x * s;
    result.columns[3].y = m.columns[3].y * s;
    result.columns[3].z = m.columns[3].z * s;
    result.columns[3].w = m.columns[3].w * s;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_scale_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_make_Matrix4x4 */
static inline btrc_Matrix4x4 __btrc_gpu_make_Matrix4x4(btrc_Float4 c0, btrc_Float4 c1, btrc_Float4 c2, btrc_Float4 c3) {
    btrc_Matrix4x4 result;
    result.columns[0] = c0;
    result.columns[1] = c1;
    result.columns[2] = c2;
    result.columns[3] = c3;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_make_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_splat_Matrix4x4 */
/* s on the diagonal, zero elsewhere. */
static inline btrc_Matrix4x4 __btrc_gpu_splat_Matrix4x4(float s) {
    btrc_Matrix4x4 result;
    result.columns[0].x = s;
    result.columns[0].y = 0.0f;
    result.columns[0].z = 0.0f;
    result.columns[0].w = 0.0f;
    result.columns[1].x = 0.0f;
    result.columns[1].y = s;
    result.columns[1].z = 0.0f;
    result.columns[1].w = 0.0f;
    result.columns[2].x = 0.0f;
    result.columns[2].y = 0.0f;
    result.columns[2].z = s;
    result.columns[2].w = 0.0f;
    result.columns[3].x = 0.0f;
    result.columns[3].y = 0.0f;
    result.columns[3].z = 0.0f;
    result.columns[3].w = s;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_splat_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_get_Matrix4x4 */
/* Column c; zero outside the matrix. */
static inline btrc_Float4 __btrc_gpu_get_Matrix4x4(btrc_Matrix4x4 m, int64_t c) {
    btrc_Float4 zero;
    if (c >= 0 && c < 4) {
        return m.columns[c];
    }
    zero.x = 0.0f;
    zero.y = 0.0f;
    zero.z = 0.0f;
    zero.w = 0.0f;
    return zero;
}
/* btrc-runtime-helper:end __btrc_gpu_get_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_at_Matrix4x4 */
/* Column c as storage; outside the matrix a write is discarded and a read is zero. */
static inline btrc_Float4* __btrc_gpu_at_Matrix4x4(btrc_Matrix4x4* m, int64_t c) {
    static _Thread_local btrc_Float4 discarded;
    if (c >= 0 && c < 4) {
        return &m->columns[c];
    }
    discarded.x = 0.0f;
    discarded.y = 0.0f;
    discarded.z = 0.0f;
    discarded.w = 0.0f;
    return &discarded;
}
/* btrc-runtime-helper:end __btrc_gpu_at_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_transpose_Matrix4x4 */
static inline btrc_Matrix4x4 __btrc_gpu_transpose_Matrix4x4(btrc_Matrix4x4 m) {
    btrc_Matrix4x4 result;
    result.columns[0].x = m.columns[0].x;
    result.columns[0].y = m.columns[1].x;
    result.columns[0].z = m.columns[2].x;
    result.columns[0].w = m.columns[3].x;
    result.columns[1].x = m.columns[0].y;
    result.columns[1].y = m.columns[1].y;
    result.columns[1].z = m.columns[2].y;
    result.columns[1].w = m.columns[3].y;
    result.columns[2].x = m.columns[0].z;
    result.columns[2].y = m.columns[1].z;
    result.columns[2].z = m.columns[2].z;
    result.columns[2].w = m.columns[3].z;
    result.columns[3].x = m.columns[0].w;
    result.columns[3].y = m.columns[1].w;
    result.columns[3].z = m.columns[2].w;
    result.columns[3].w = m.columns[3].w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_transpose_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_resize_Matrix3x3 */
/* The upper-left 3x3 of a 4x4 matrix. */
static inline btrc_Matrix3x3 __btrc_gpu_resize_Matrix3x3(btrc_Matrix4x4 m) {
    btrc_Matrix3x3 result;
    result.columns[0].x = m.columns[0].x;
    result.columns[0].y = m.columns[0].y;
    result.columns[0].z = m.columns[0].z;
    result.columns[1].x = m.columns[1].x;
    result.columns[1].y = m.columns[1].y;
    result.columns[1].z = m.columns[1].z;
    result.columns[2].x = m.columns[2].x;
    result.columns[2].y = m.columns[2].y;
    result.columns[2].z = m.columns[2].z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_resize_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_determinant_Matrix3x3 */
/* Laplace expansion along row 0, element m[c][r] = m.columns[c] component r. */
static inline float __btrc_gpu_determinant_Matrix3x3(btrc_Matrix3x3 m) {
    float t1 = m.columns[1].y * m.columns[2].z;
    float t2 = m.columns[2].y * m.columns[1].z;
    float t3 = t1 - t2;
    float t4 = m.columns[0].x * t3;
    float t5 = m.columns[0].y * m.columns[2].z;
    float t6 = m.columns[2].y * m.columns[0].z;
    float t7 = t5 - t6;
    float t8 = m.columns[1].x * t7;
    float t9 = t4 - t8;
    float t10 = m.columns[0].y * m.columns[1].z;
    float t11 = m.columns[1].y * m.columns[0].z;
    float t12 = t10 - t11;
    float t13 = m.columns[2].x * t12;
    float t14 = t9 + t13;
    return t14;
}
/* btrc-runtime-helper:end __btrc_gpu_determinant_Matrix3x3 */
/* btrc-runtime-helper:begin __btrc_gpu_determinant_Matrix4x4 */
/* Laplace expansion along row 0, element m[c][r] = m.columns[c] component r. */
static inline float __btrc_gpu_determinant_Matrix4x4(btrc_Matrix4x4 m) {
    float t1 = m.columns[2].z * m.columns[3].w;
    float t2 = m.columns[3].z * m.columns[2].w;
    float t3 = t1 - t2;
    float t4 = m.columns[1].y * t3;
    float t5 = m.columns[1].z * m.columns[3].w;
    float t6 = m.columns[3].z * m.columns[1].w;
    float t7 = t5 - t6;
    float t8 = m.columns[2].y * t7;
    float t9 = t4 - t8;
    float t10 = m.columns[1].z * m.columns[2].w;
    float t11 = m.columns[2].z * m.columns[1].w;
    float t12 = t10 - t11;
    float t13 = m.columns[3].y * t12;
    float t14 = t9 + t13;
    float t15 = m.columns[0].x * t14;
    float t16 = m.columns[2].z * m.columns[3].w;
    float t17 = m.columns[3].z * m.columns[2].w;
    float t18 = t16 - t17;
    float t19 = m.columns[0].y * t18;
    float t20 = m.columns[0].z * m.columns[3].w;
    float t21 = m.columns[3].z * m.columns[0].w;
    float t22 = t20 - t21;
    float t23 = m.columns[2].y * t22;
    float t24 = t19 - t23;
    float t25 = m.columns[0].z * m.columns[2].w;
    float t26 = m.columns[2].z * m.columns[0].w;
    float t27 = t25 - t26;
    float t28 = m.columns[3].y * t27;
    float t29 = t24 + t28;
    float t30 = m.columns[1].x * t29;
    float t31 = t15 - t30;
    float t32 = m.columns[1].z * m.columns[3].w;
    float t33 = m.columns[3].z * m.columns[1].w;
    float t34 = t32 - t33;
    float t35 = m.columns[0].y * t34;
    float t36 = m.columns[0].z * m.columns[3].w;
    float t37 = m.columns[3].z * m.columns[0].w;
    float t38 = t36 - t37;
    float t39 = m.columns[1].y * t38;
    float t40 = t35 - t39;
    float t41 = m.columns[0].z * m.columns[1].w;
    float t42 = m.columns[1].z * m.columns[0].w;
    float t43 = t41 - t42;
    float t44 = m.columns[3].y * t43;
    float t45 = t40 + t44;
    float t46 = m.columns[2].x * t45;
    float t47 = t31 + t46;
    float t48 = m.columns[1].z * m.columns[2].w;
    float t49 = m.columns[2].z * m.columns[1].w;
    float t50 = t48 - t49;
    float t51 = m.columns[0].y * t50;
    float t52 = m.columns[0].z * m.columns[2].w;
    float t53 = m.columns[2].z * m.columns[0].w;
    float t54 = t52 - t53;
    float t55 = m.columns[1].y * t54;
    float t56 = t51 - t55;
    float t57 = m.columns[0].z * m.columns[1].w;
    float t58 = m.columns[1].z * m.columns[0].w;
    float t59 = t57 - t58;
    float t60 = m.columns[2].y * t59;
    float t61 = t56 + t60;
    float t62 = m.columns[3].x * t61;
    float t63 = t47 - t62;
    return t63;
}
/* btrc-runtime-helper:end __btrc_gpu_determinant_Matrix4x4 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_float */
static inline float __btrc_gpu_abs_float(float a) {
    float result;
    result = fabsf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_float */
/* btrc-runtime-helper:begin __btrc_gpu_abs_Float2 */
static inline btrc_Float2 __btrc_gpu_abs_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = fabsf(a.x);
    result.y = fabsf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_Float3 */
static inline btrc_Float3 __btrc_gpu_abs_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = fabsf(a.x);
    result.y = fabsf(a.y);
    result.z = fabsf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_Float4 */
static inline btrc_Float4 __btrc_gpu_abs_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = fabsf(a.x);
    result.y = fabsf(a.y);
    result.z = fabsf(a.z);
    result.w = fabsf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_int */
static inline int32_t __btrc_gpu_abs_int(int32_t a) {
    int32_t result;
    result = a < 0 ? (int32_t)(0u - (uint32_t)a) : a;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_int */
/* btrc-runtime-helper:begin __btrc_gpu_abs_uint */
static inline uint32_t __btrc_gpu_abs_uint(uint32_t a) {
    uint32_t result;
    result = a;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_uint */
/* btrc-runtime-helper:begin __btrc_gpu_abs_Int2 */
static inline btrc_Int2 __btrc_gpu_abs_Int2(btrc_Int2 a) {
    btrc_Int2 result;
    result.x = a.x < 0 ? (int32_t)(0u - (uint32_t)a.x) : a.x;
    result.y = a.y < 0 ? (int32_t)(0u - (uint32_t)a.y) : a.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_Int3 */
static inline btrc_Int3 __btrc_gpu_abs_Int3(btrc_Int3 a) {
    btrc_Int3 result;
    result.x = a.x < 0 ? (int32_t)(0u - (uint32_t)a.x) : a.x;
    result.y = a.y < 0 ? (int32_t)(0u - (uint32_t)a.y) : a.y;
    result.z = a.z < 0 ? (int32_t)(0u - (uint32_t)a.z) : a.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_Int4 */
static inline btrc_Int4 __btrc_gpu_abs_Int4(btrc_Int4 a) {
    btrc_Int4 result;
    result.x = a.x < 0 ? (int32_t)(0u - (uint32_t)a.x) : a.x;
    result.y = a.y < 0 ? (int32_t)(0u - (uint32_t)a.y) : a.y;
    result.z = a.z < 0 ? (int32_t)(0u - (uint32_t)a.z) : a.z;
    result.w = a.w < 0 ? (int32_t)(0u - (uint32_t)a.w) : a.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_UInt2 */
static inline btrc_UInt2 __btrc_gpu_abs_UInt2(btrc_UInt2 a) {
    btrc_UInt2 result;
    result.x = a.x;
    result.y = a.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_UInt3 */
static inline btrc_UInt3 __btrc_gpu_abs_UInt3(btrc_UInt3 a) {
    btrc_UInt3 result;
    result.x = a.x;
    result.y = a.y;
    result.z = a.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_abs_UInt4 */
static inline btrc_UInt4 __btrc_gpu_abs_UInt4(btrc_UInt4 a) {
    btrc_UInt4 result;
    result.x = a.x;
    result.y = a.y;
    result.z = a.z;
    result.w = a.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_abs_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_min_float */
static inline float __btrc_gpu_min_float(float a, float b) {
    float result;
    result = fminf(a, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_float */
/* btrc-runtime-helper:begin __btrc_gpu_min_Float2 */
static inline btrc_Float2 __btrc_gpu_min_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = fminf(a.x, b.x);
    result.y = fminf(a.y, b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_min_Float3 */
static inline btrc_Float3 __btrc_gpu_min_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = fminf(a.x, b.x);
    result.y = fminf(a.y, b.y);
    result.z = fminf(a.z, b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_min_Float4 */
static inline btrc_Float4 __btrc_gpu_min_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = fminf(a.x, b.x);
    result.y = fminf(a.y, b.y);
    result.z = fminf(a.z, b.z);
    result.w = fminf(a.w, b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_min_int */
static inline int32_t __btrc_gpu_min_int(int32_t a, int32_t b) {
    int32_t result;
    result = a < b ? a : b;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_int */
/* btrc-runtime-helper:begin __btrc_gpu_min_uint */
static inline uint32_t __btrc_gpu_min_uint(uint32_t a, uint32_t b) {
    uint32_t result;
    result = a < b ? a : b;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_uint */
/* btrc-runtime-helper:begin __btrc_gpu_min_Int2 */
static inline btrc_Int2 __btrc_gpu_min_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = a.x < b.x ? a.x : b.x;
    result.y = a.y < b.y ? a.y : b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_min_Int3 */
static inline btrc_Int3 __btrc_gpu_min_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = a.x < b.x ? a.x : b.x;
    result.y = a.y < b.y ? a.y : b.y;
    result.z = a.z < b.z ? a.z : b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_min_Int4 */
static inline btrc_Int4 __btrc_gpu_min_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = a.x < b.x ? a.x : b.x;
    result.y = a.y < b.y ? a.y : b.y;
    result.z = a.z < b.z ? a.z : b.z;
    result.w = a.w < b.w ? a.w : b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_min_UInt2 */
static inline btrc_UInt2 __btrc_gpu_min_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x < b.x ? a.x : b.x;
    result.y = a.y < b.y ? a.y : b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_min_UInt3 */
static inline btrc_UInt3 __btrc_gpu_min_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x < b.x ? a.x : b.x;
    result.y = a.y < b.y ? a.y : b.y;
    result.z = a.z < b.z ? a.z : b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_min_UInt4 */
static inline btrc_UInt4 __btrc_gpu_min_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x < b.x ? a.x : b.x;
    result.y = a.y < b.y ? a.y : b.y;
    result.z = a.z < b.z ? a.z : b.z;
    result.w = a.w < b.w ? a.w : b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_min_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_max_float */
static inline float __btrc_gpu_max_float(float a, float b) {
    float result;
    result = fmaxf(a, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_float */
/* btrc-runtime-helper:begin __btrc_gpu_max_Float2 */
static inline btrc_Float2 __btrc_gpu_max_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = fmaxf(a.x, b.x);
    result.y = fmaxf(a.y, b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_max_Float3 */
static inline btrc_Float3 __btrc_gpu_max_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = fmaxf(a.x, b.x);
    result.y = fmaxf(a.y, b.y);
    result.z = fmaxf(a.z, b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_max_Float4 */
static inline btrc_Float4 __btrc_gpu_max_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = fmaxf(a.x, b.x);
    result.y = fmaxf(a.y, b.y);
    result.z = fmaxf(a.z, b.z);
    result.w = fmaxf(a.w, b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_max_int */
static inline int32_t __btrc_gpu_max_int(int32_t a, int32_t b) {
    int32_t result;
    result = a > b ? a : b;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_int */
/* btrc-runtime-helper:begin __btrc_gpu_max_uint */
static inline uint32_t __btrc_gpu_max_uint(uint32_t a, uint32_t b) {
    uint32_t result;
    result = a > b ? a : b;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_uint */
/* btrc-runtime-helper:begin __btrc_gpu_max_Int2 */
static inline btrc_Int2 __btrc_gpu_max_Int2(btrc_Int2 a, btrc_Int2 b) {
    btrc_Int2 result;
    result.x = a.x > b.x ? a.x : b.x;
    result.y = a.y > b.y ? a.y : b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_max_Int3 */
static inline btrc_Int3 __btrc_gpu_max_Int3(btrc_Int3 a, btrc_Int3 b) {
    btrc_Int3 result;
    result.x = a.x > b.x ? a.x : b.x;
    result.y = a.y > b.y ? a.y : b.y;
    result.z = a.z > b.z ? a.z : b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_max_Int4 */
static inline btrc_Int4 __btrc_gpu_max_Int4(btrc_Int4 a, btrc_Int4 b) {
    btrc_Int4 result;
    result.x = a.x > b.x ? a.x : b.x;
    result.y = a.y > b.y ? a.y : b.y;
    result.z = a.z > b.z ? a.z : b.z;
    result.w = a.w > b.w ? a.w : b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_max_UInt2 */
static inline btrc_UInt2 __btrc_gpu_max_UInt2(btrc_UInt2 a, btrc_UInt2 b) {
    btrc_UInt2 result;
    result.x = a.x > b.x ? a.x : b.x;
    result.y = a.y > b.y ? a.y : b.y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_max_UInt3 */
static inline btrc_UInt3 __btrc_gpu_max_UInt3(btrc_UInt3 a, btrc_UInt3 b) {
    btrc_UInt3 result;
    result.x = a.x > b.x ? a.x : b.x;
    result.y = a.y > b.y ? a.y : b.y;
    result.z = a.z > b.z ? a.z : b.z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_max_UInt4 */
static inline btrc_UInt4 __btrc_gpu_max_UInt4(btrc_UInt4 a, btrc_UInt4 b) {
    btrc_UInt4 result;
    result.x = a.x > b.x ? a.x : b.x;
    result.y = a.y > b.y ? a.y : b.y;
    result.z = a.z > b.z ? a.z : b.z;
    result.w = a.w > b.w ? a.w : b.w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_max_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_float */
static inline float __btrc_gpu_clamp_float(float a, float b, float c) {
    float result;
    result = fminf(fmaxf(a, b), c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_float */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_Float2 */
static inline btrc_Float2 __btrc_gpu_clamp_Float2(btrc_Float2 a, btrc_Float2 b, btrc_Float2 c) {
    btrc_Float2 result;
    result.x = fminf(fmaxf(a.x, b.x), c.x);
    result.y = fminf(fmaxf(a.y, b.y), c.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_Float3 */
static inline btrc_Float3 __btrc_gpu_clamp_Float3(btrc_Float3 a, btrc_Float3 b, btrc_Float3 c) {
    btrc_Float3 result;
    result.x = fminf(fmaxf(a.x, b.x), c.x);
    result.y = fminf(fmaxf(a.y, b.y), c.y);
    result.z = fminf(fmaxf(a.z, b.z), c.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_Float4 */
static inline btrc_Float4 __btrc_gpu_clamp_Float4(btrc_Float4 a, btrc_Float4 b, btrc_Float4 c) {
    btrc_Float4 result;
    result.x = fminf(fmaxf(a.x, b.x), c.x);
    result.y = fminf(fmaxf(a.y, b.y), c.y);
    result.z = fminf(fmaxf(a.z, b.z), c.z);
    result.w = fminf(fmaxf(a.w, b.w), c.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_int */
static inline int32_t __btrc_gpu_clamp_int(int32_t a, int32_t b, int32_t c) {
    int32_t result;
    {
        int32_t raised = a > b ? a : b;
        result = raised < c ? raised : c;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_int */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_uint */
static inline uint32_t __btrc_gpu_clamp_uint(uint32_t a, uint32_t b, uint32_t c) {
    uint32_t result;
    {
        uint32_t raised = a > b ? a : b;
        result = raised < c ? raised : c;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_uint */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_Int2 */
static inline btrc_Int2 __btrc_gpu_clamp_Int2(btrc_Int2 a, btrc_Int2 b, btrc_Int2 c) {
    btrc_Int2 result;
    {
        int32_t raised = a.x > b.x ? a.x : b.x;
        result.x = raised < c.x ? raised : c.x;
    }
    {
        int32_t raised = a.y > b.y ? a.y : b.y;
        result.y = raised < c.y ? raised : c.y;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_Int3 */
static inline btrc_Int3 __btrc_gpu_clamp_Int3(btrc_Int3 a, btrc_Int3 b, btrc_Int3 c) {
    btrc_Int3 result;
    {
        int32_t raised = a.x > b.x ? a.x : b.x;
        result.x = raised < c.x ? raised : c.x;
    }
    {
        int32_t raised = a.y > b.y ? a.y : b.y;
        result.y = raised < c.y ? raised : c.y;
    }
    {
        int32_t raised = a.z > b.z ? a.z : b.z;
        result.z = raised < c.z ? raised : c.z;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_Int4 */
static inline btrc_Int4 __btrc_gpu_clamp_Int4(btrc_Int4 a, btrc_Int4 b, btrc_Int4 c) {
    btrc_Int4 result;
    {
        int32_t raised = a.x > b.x ? a.x : b.x;
        result.x = raised < c.x ? raised : c.x;
    }
    {
        int32_t raised = a.y > b.y ? a.y : b.y;
        result.y = raised < c.y ? raised : c.y;
    }
    {
        int32_t raised = a.z > b.z ? a.z : b.z;
        result.z = raised < c.z ? raised : c.z;
    }
    {
        int32_t raised = a.w > b.w ? a.w : b.w;
        result.w = raised < c.w ? raised : c.w;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_UInt2 */
static inline btrc_UInt2 __btrc_gpu_clamp_UInt2(btrc_UInt2 a, btrc_UInt2 b, btrc_UInt2 c) {
    btrc_UInt2 result;
    {
        uint32_t raised = a.x > b.x ? a.x : b.x;
        result.x = raised < c.x ? raised : c.x;
    }
    {
        uint32_t raised = a.y > b.y ? a.y : b.y;
        result.y = raised < c.y ? raised : c.y;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_UInt3 */
static inline btrc_UInt3 __btrc_gpu_clamp_UInt3(btrc_UInt3 a, btrc_UInt3 b, btrc_UInt3 c) {
    btrc_UInt3 result;
    {
        uint32_t raised = a.x > b.x ? a.x : b.x;
        result.x = raised < c.x ? raised : c.x;
    }
    {
        uint32_t raised = a.y > b.y ? a.y : b.y;
        result.y = raised < c.y ? raised : c.y;
    }
    {
        uint32_t raised = a.z > b.z ? a.z : b.z;
        result.z = raised < c.z ? raised : c.z;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_clamp_UInt4 */
static inline btrc_UInt4 __btrc_gpu_clamp_UInt4(btrc_UInt4 a, btrc_UInt4 b, btrc_UInt4 c) {
    btrc_UInt4 result;
    {
        uint32_t raised = a.x > b.x ? a.x : b.x;
        result.x = raised < c.x ? raised : c.x;
    }
    {
        uint32_t raised = a.y > b.y ? a.y : b.y;
        result.y = raised < c.y ? raised : c.y;
    }
    {
        uint32_t raised = a.z > b.z ? a.z : b.z;
        result.z = raised < c.z ? raised : c.z;
    }
    {
        uint32_t raised = a.w > b.w ? a.w : b.w;
        result.w = raised < c.w ? raised : c.w;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_clamp_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_sign_float */
static inline float __btrc_gpu_sign_float(float a) {
    float result;
    result = a > 0.0f ? 1.0f : (a < 0.0f ? -1.0f : 0.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_float */
/* btrc-runtime-helper:begin __btrc_gpu_sign_Float2 */
static inline btrc_Float2 __btrc_gpu_sign_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = a.x > 0.0f ? 1.0f : (a.x < 0.0f ? -1.0f : 0.0f);
    result.y = a.y > 0.0f ? 1.0f : (a.y < 0.0f ? -1.0f : 0.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_sign_Float3 */
static inline btrc_Float3 __btrc_gpu_sign_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = a.x > 0.0f ? 1.0f : (a.x < 0.0f ? -1.0f : 0.0f);
    result.y = a.y > 0.0f ? 1.0f : (a.y < 0.0f ? -1.0f : 0.0f);
    result.z = a.z > 0.0f ? 1.0f : (a.z < 0.0f ? -1.0f : 0.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_sign_Float4 */
static inline btrc_Float4 __btrc_gpu_sign_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = a.x > 0.0f ? 1.0f : (a.x < 0.0f ? -1.0f : 0.0f);
    result.y = a.y > 0.0f ? 1.0f : (a.y < 0.0f ? -1.0f : 0.0f);
    result.z = a.z > 0.0f ? 1.0f : (a.z < 0.0f ? -1.0f : 0.0f);
    result.w = a.w > 0.0f ? 1.0f : (a.w < 0.0f ? -1.0f : 0.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_sign_int */
static inline int32_t __btrc_gpu_sign_int(int32_t a) {
    int32_t result;
    result = a > 0 ? 1 : (a < 0 ? -1 : 0);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_int */
/* btrc-runtime-helper:begin __btrc_gpu_sign_Int2 */
static inline btrc_Int2 __btrc_gpu_sign_Int2(btrc_Int2 a) {
    btrc_Int2 result;
    result.x = a.x > 0 ? 1 : (a.x < 0 ? -1 : 0);
    result.y = a.y > 0 ? 1 : (a.y < 0 ? -1 : 0);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_sign_Int3 */
static inline btrc_Int3 __btrc_gpu_sign_Int3(btrc_Int3 a) {
    btrc_Int3 result;
    result.x = a.x > 0 ? 1 : (a.x < 0 ? -1 : 0);
    result.y = a.y > 0 ? 1 : (a.y < 0 ? -1 : 0);
    result.z = a.z > 0 ? 1 : (a.z < 0 ? -1 : 0);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_sign_Int4 */
static inline btrc_Int4 __btrc_gpu_sign_Int4(btrc_Int4 a) {
    btrc_Int4 result;
    result.x = a.x > 0 ? 1 : (a.x < 0 ? -1 : 0);
    result.y = a.y > 0 ? 1 : (a.y < 0 ? -1 : 0);
    result.z = a.z > 0 ? 1 : (a.z < 0 ? -1 : 0);
    result.w = a.w > 0 ? 1 : (a.w < 0 ? -1 : 0);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sign_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_floor_float */
static inline float __btrc_gpu_floor_float(float a) {
    float result;
    result = floorf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_floor_float */
/* btrc-runtime-helper:begin __btrc_gpu_floor_Float2 */
static inline btrc_Float2 __btrc_gpu_floor_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = floorf(a.x);
    result.y = floorf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_floor_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_floor_Float3 */
static inline btrc_Float3 __btrc_gpu_floor_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = floorf(a.x);
    result.y = floorf(a.y);
    result.z = floorf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_floor_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_floor_Float4 */
static inline btrc_Float4 __btrc_gpu_floor_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = floorf(a.x);
    result.y = floorf(a.y);
    result.z = floorf(a.z);
    result.w = floorf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_floor_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_ceil_float */
static inline float __btrc_gpu_ceil_float(float a) {
    float result;
    result = ceilf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_ceil_float */
/* btrc-runtime-helper:begin __btrc_gpu_ceil_Float2 */
static inline btrc_Float2 __btrc_gpu_ceil_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = ceilf(a.x);
    result.y = ceilf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_ceil_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_ceil_Float3 */
static inline btrc_Float3 __btrc_gpu_ceil_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = ceilf(a.x);
    result.y = ceilf(a.y);
    result.z = ceilf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_ceil_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_ceil_Float4 */
static inline btrc_Float4 __btrc_gpu_ceil_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = ceilf(a.x);
    result.y = ceilf(a.y);
    result.z = ceilf(a.z);
    result.w = ceilf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_ceil_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_round_float */
static inline float __btrc_gpu_round_float(float a) {
    float result;
    result = roundf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_round_float */
/* btrc-runtime-helper:begin __btrc_gpu_round_Float2 */
static inline btrc_Float2 __btrc_gpu_round_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = roundf(a.x);
    result.y = roundf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_round_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_round_Float3 */
static inline btrc_Float3 __btrc_gpu_round_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = roundf(a.x);
    result.y = roundf(a.y);
    result.z = roundf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_round_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_round_Float4 */
static inline btrc_Float4 __btrc_gpu_round_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = roundf(a.x);
    result.y = roundf(a.y);
    result.z = roundf(a.z);
    result.w = roundf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_round_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_trunc_float */
static inline float __btrc_gpu_trunc_float(float a) {
    float result;
    result = truncf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_trunc_float */
/* btrc-runtime-helper:begin __btrc_gpu_trunc_Float2 */
static inline btrc_Float2 __btrc_gpu_trunc_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = truncf(a.x);
    result.y = truncf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_trunc_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_trunc_Float3 */
static inline btrc_Float3 __btrc_gpu_trunc_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = truncf(a.x);
    result.y = truncf(a.y);
    result.z = truncf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_trunc_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_trunc_Float4 */
static inline btrc_Float4 __btrc_gpu_trunc_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = truncf(a.x);
    result.y = truncf(a.y);
    result.z = truncf(a.z);
    result.w = truncf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_trunc_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_fract_float */
static inline float __btrc_gpu_fract_float(float a) {
    float result;
    {
        float whole = floorf(a);
        result = a - whole;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fract_float */
/* btrc-runtime-helper:begin __btrc_gpu_fract_Float2 */
static inline btrc_Float2 __btrc_gpu_fract_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    {
        float whole = floorf(a.x);
        result.x = a.x - whole;
    }
    {
        float whole = floorf(a.y);
        result.y = a.y - whole;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fract_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_fract_Float3 */
static inline btrc_Float3 __btrc_gpu_fract_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    {
        float whole = floorf(a.x);
        result.x = a.x - whole;
    }
    {
        float whole = floorf(a.y);
        result.y = a.y - whole;
    }
    {
        float whole = floorf(a.z);
        result.z = a.z - whole;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fract_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_fract_Float4 */
static inline btrc_Float4 __btrc_gpu_fract_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    {
        float whole = floorf(a.x);
        result.x = a.x - whole;
    }
    {
        float whole = floorf(a.y);
        result.y = a.y - whole;
    }
    {
        float whole = floorf(a.z);
        result.z = a.z - whole;
    }
    {
        float whole = floorf(a.w);
        result.w = a.w - whole;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fract_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_sqrt_float */
static inline float __btrc_gpu_sqrt_float(float a) {
    float result;
    result = sqrtf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sqrt_float */
/* btrc-runtime-helper:begin __btrc_gpu_sqrt_Float2 */
static inline btrc_Float2 __btrc_gpu_sqrt_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = sqrtf(a.x);
    result.y = sqrtf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sqrt_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_sqrt_Float3 */
static inline btrc_Float3 __btrc_gpu_sqrt_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = sqrtf(a.x);
    result.y = sqrtf(a.y);
    result.z = sqrtf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sqrt_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_sqrt_Float4 */
static inline btrc_Float4 __btrc_gpu_sqrt_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = sqrtf(a.x);
    result.y = sqrtf(a.y);
    result.z = sqrtf(a.z);
    result.w = sqrtf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sqrt_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_inverseSqrt_float */
static inline float __btrc_gpu_inverseSqrt_float(float a) {
    float result;
    {
        float root = sqrtf(a);
        result = 1.0f / root;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_inverseSqrt_float */
/* btrc-runtime-helper:begin __btrc_gpu_inverseSqrt_Float2 */
static inline btrc_Float2 __btrc_gpu_inverseSqrt_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    {
        float root = sqrtf(a.x);
        result.x = 1.0f / root;
    }
    {
        float root = sqrtf(a.y);
        result.y = 1.0f / root;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_inverseSqrt_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_inverseSqrt_Float3 */
static inline btrc_Float3 __btrc_gpu_inverseSqrt_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    {
        float root = sqrtf(a.x);
        result.x = 1.0f / root;
    }
    {
        float root = sqrtf(a.y);
        result.y = 1.0f / root;
    }
    {
        float root = sqrtf(a.z);
        result.z = 1.0f / root;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_inverseSqrt_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_inverseSqrt_Float4 */
static inline btrc_Float4 __btrc_gpu_inverseSqrt_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    {
        float root = sqrtf(a.x);
        result.x = 1.0f / root;
    }
    {
        float root = sqrtf(a.y);
        result.y = 1.0f / root;
    }
    {
        float root = sqrtf(a.z);
        result.z = 1.0f / root;
    }
    {
        float root = sqrtf(a.w);
        result.w = 1.0f / root;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_inverseSqrt_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_exp_float */
static inline float __btrc_gpu_exp_float(float a) {
    float result;
    result = expf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp_float */
/* btrc-runtime-helper:begin __btrc_gpu_exp_Float2 */
static inline btrc_Float2 __btrc_gpu_exp_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = expf(a.x);
    result.y = expf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_exp_Float3 */
static inline btrc_Float3 __btrc_gpu_exp_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = expf(a.x);
    result.y = expf(a.y);
    result.z = expf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_exp_Float4 */
static inline btrc_Float4 __btrc_gpu_exp_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = expf(a.x);
    result.y = expf(a.y);
    result.z = expf(a.z);
    result.w = expf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_exp2_float */
static inline float __btrc_gpu_exp2_float(float a) {
    float result;
    result = exp2f(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp2_float */
/* btrc-runtime-helper:begin __btrc_gpu_exp2_Float2 */
static inline btrc_Float2 __btrc_gpu_exp2_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = exp2f(a.x);
    result.y = exp2f(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp2_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_exp2_Float3 */
static inline btrc_Float3 __btrc_gpu_exp2_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = exp2f(a.x);
    result.y = exp2f(a.y);
    result.z = exp2f(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp2_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_exp2_Float4 */
static inline btrc_Float4 __btrc_gpu_exp2_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = exp2f(a.x);
    result.y = exp2f(a.y);
    result.z = exp2f(a.z);
    result.w = exp2f(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_exp2_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_log_float */
static inline float __btrc_gpu_log_float(float a) {
    float result;
    result = logf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log_float */
/* btrc-runtime-helper:begin __btrc_gpu_log_Float2 */
static inline btrc_Float2 __btrc_gpu_log_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = logf(a.x);
    result.y = logf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_log_Float3 */
static inline btrc_Float3 __btrc_gpu_log_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = logf(a.x);
    result.y = logf(a.y);
    result.z = logf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_log_Float4 */
static inline btrc_Float4 __btrc_gpu_log_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = logf(a.x);
    result.y = logf(a.y);
    result.z = logf(a.z);
    result.w = logf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_log2_float */
static inline float __btrc_gpu_log2_float(float a) {
    float result;
    result = log2f(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log2_float */
/* btrc-runtime-helper:begin __btrc_gpu_log2_Float2 */
static inline btrc_Float2 __btrc_gpu_log2_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = log2f(a.x);
    result.y = log2f(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log2_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_log2_Float3 */
static inline btrc_Float3 __btrc_gpu_log2_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = log2f(a.x);
    result.y = log2f(a.y);
    result.z = log2f(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log2_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_log2_Float4 */
static inline btrc_Float4 __btrc_gpu_log2_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = log2f(a.x);
    result.y = log2f(a.y);
    result.z = log2f(a.z);
    result.w = log2f(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_log2_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_pow_float */
static inline float __btrc_gpu_pow_float(float a, float b) {
    float result;
    result = powf(a, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_pow_float */
/* btrc-runtime-helper:begin __btrc_gpu_pow_Float2 */
static inline btrc_Float2 __btrc_gpu_pow_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = powf(a.x, b.x);
    result.y = powf(a.y, b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_pow_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_pow_Float3 */
static inline btrc_Float3 __btrc_gpu_pow_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = powf(a.x, b.x);
    result.y = powf(a.y, b.y);
    result.z = powf(a.z, b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_pow_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_pow_Float4 */
static inline btrc_Float4 __btrc_gpu_pow_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = powf(a.x, b.x);
    result.y = powf(a.y, b.y);
    result.z = powf(a.z, b.z);
    result.w = powf(a.w, b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_pow_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_sin_float */
static inline float __btrc_gpu_sin_float(float a) {
    float result;
    result = sinf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sin_float */
/* btrc-runtime-helper:begin __btrc_gpu_sin_Float2 */
static inline btrc_Float2 __btrc_gpu_sin_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = sinf(a.x);
    result.y = sinf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sin_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_sin_Float3 */
static inline btrc_Float3 __btrc_gpu_sin_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = sinf(a.x);
    result.y = sinf(a.y);
    result.z = sinf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sin_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_sin_Float4 */
static inline btrc_Float4 __btrc_gpu_sin_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = sinf(a.x);
    result.y = sinf(a.y);
    result.z = sinf(a.z);
    result.w = sinf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sin_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_cos_float */
static inline float __btrc_gpu_cos_float(float a) {
    float result;
    result = cosf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cos_float */
/* btrc-runtime-helper:begin __btrc_gpu_cos_Float2 */
static inline btrc_Float2 __btrc_gpu_cos_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = cosf(a.x);
    result.y = cosf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cos_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_cos_Float3 */
static inline btrc_Float3 __btrc_gpu_cos_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = cosf(a.x);
    result.y = cosf(a.y);
    result.z = cosf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cos_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_cos_Float4 */
static inline btrc_Float4 __btrc_gpu_cos_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = cosf(a.x);
    result.y = cosf(a.y);
    result.z = cosf(a.z);
    result.w = cosf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cos_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_tan_float */
static inline float __btrc_gpu_tan_float(float a) {
    float result;
    result = tanf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tan_float */
/* btrc-runtime-helper:begin __btrc_gpu_tan_Float2 */
static inline btrc_Float2 __btrc_gpu_tan_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = tanf(a.x);
    result.y = tanf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tan_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_tan_Float3 */
static inline btrc_Float3 __btrc_gpu_tan_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = tanf(a.x);
    result.y = tanf(a.y);
    result.z = tanf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tan_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_tan_Float4 */
static inline btrc_Float4 __btrc_gpu_tan_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = tanf(a.x);
    result.y = tanf(a.y);
    result.z = tanf(a.z);
    result.w = tanf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tan_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_asin_float */
static inline float __btrc_gpu_asin_float(float a) {
    float result;
    result = asinf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_asin_float */
/* btrc-runtime-helper:begin __btrc_gpu_asin_Float2 */
static inline btrc_Float2 __btrc_gpu_asin_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = asinf(a.x);
    result.y = asinf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_asin_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_asin_Float3 */
static inline btrc_Float3 __btrc_gpu_asin_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = asinf(a.x);
    result.y = asinf(a.y);
    result.z = asinf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_asin_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_asin_Float4 */
static inline btrc_Float4 __btrc_gpu_asin_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = asinf(a.x);
    result.y = asinf(a.y);
    result.z = asinf(a.z);
    result.w = asinf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_asin_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_acos_float */
static inline float __btrc_gpu_acos_float(float a) {
    float result;
    result = acosf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_acos_float */
/* btrc-runtime-helper:begin __btrc_gpu_acos_Float2 */
static inline btrc_Float2 __btrc_gpu_acos_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = acosf(a.x);
    result.y = acosf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_acos_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_acos_Float3 */
static inline btrc_Float3 __btrc_gpu_acos_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = acosf(a.x);
    result.y = acosf(a.y);
    result.z = acosf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_acos_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_acos_Float4 */
static inline btrc_Float4 __btrc_gpu_acos_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = acosf(a.x);
    result.y = acosf(a.y);
    result.z = acosf(a.z);
    result.w = acosf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_acos_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_atan_float */
static inline float __btrc_gpu_atan_float(float a) {
    float result;
    result = atanf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan_float */
/* btrc-runtime-helper:begin __btrc_gpu_atan_Float2 */
static inline btrc_Float2 __btrc_gpu_atan_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = atanf(a.x);
    result.y = atanf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_atan_Float3 */
static inline btrc_Float3 __btrc_gpu_atan_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = atanf(a.x);
    result.y = atanf(a.y);
    result.z = atanf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_atan_Float4 */
static inline btrc_Float4 __btrc_gpu_atan_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = atanf(a.x);
    result.y = atanf(a.y);
    result.z = atanf(a.z);
    result.w = atanf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_atan2_float */
static inline float __btrc_gpu_atan2_float(float a, float b) {
    float result;
    result = atan2f(a, b);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan2_float */
/* btrc-runtime-helper:begin __btrc_gpu_atan2_Float2 */
static inline btrc_Float2 __btrc_gpu_atan2_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = atan2f(a.x, b.x);
    result.y = atan2f(a.y, b.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan2_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_atan2_Float3 */
static inline btrc_Float3 __btrc_gpu_atan2_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = atan2f(a.x, b.x);
    result.y = atan2f(a.y, b.y);
    result.z = atan2f(a.z, b.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan2_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_atan2_Float4 */
static inline btrc_Float4 __btrc_gpu_atan2_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = atan2f(a.x, b.x);
    result.y = atan2f(a.y, b.y);
    result.z = atan2f(a.z, b.z);
    result.w = atan2f(a.w, b.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_atan2_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_sinh_float */
static inline float __btrc_gpu_sinh_float(float a) {
    float result;
    result = sinhf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sinh_float */
/* btrc-runtime-helper:begin __btrc_gpu_sinh_Float2 */
static inline btrc_Float2 __btrc_gpu_sinh_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = sinhf(a.x);
    result.y = sinhf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sinh_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_sinh_Float3 */
static inline btrc_Float3 __btrc_gpu_sinh_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = sinhf(a.x);
    result.y = sinhf(a.y);
    result.z = sinhf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sinh_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_sinh_Float4 */
static inline btrc_Float4 __btrc_gpu_sinh_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = sinhf(a.x);
    result.y = sinhf(a.y);
    result.z = sinhf(a.z);
    result.w = sinhf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_sinh_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_cosh_float */
static inline float __btrc_gpu_cosh_float(float a) {
    float result;
    result = coshf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cosh_float */
/* btrc-runtime-helper:begin __btrc_gpu_cosh_Float2 */
static inline btrc_Float2 __btrc_gpu_cosh_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = coshf(a.x);
    result.y = coshf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cosh_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_cosh_Float3 */
static inline btrc_Float3 __btrc_gpu_cosh_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = coshf(a.x);
    result.y = coshf(a.y);
    result.z = coshf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cosh_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_cosh_Float4 */
static inline btrc_Float4 __btrc_gpu_cosh_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = coshf(a.x);
    result.y = coshf(a.y);
    result.z = coshf(a.z);
    result.w = coshf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cosh_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_tanh_float */
static inline float __btrc_gpu_tanh_float(float a) {
    float result;
    result = tanhf(a);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tanh_float */
/* btrc-runtime-helper:begin __btrc_gpu_tanh_Float2 */
static inline btrc_Float2 __btrc_gpu_tanh_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = tanhf(a.x);
    result.y = tanhf(a.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tanh_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_tanh_Float3 */
static inline btrc_Float3 __btrc_gpu_tanh_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = tanhf(a.x);
    result.y = tanhf(a.y);
    result.z = tanhf(a.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tanh_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_tanh_Float4 */
static inline btrc_Float4 __btrc_gpu_tanh_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = tanhf(a.x);
    result.y = tanhf(a.y);
    result.z = tanhf(a.z);
    result.w = tanhf(a.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_tanh_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_saturate_float */
static inline float __btrc_gpu_saturate_float(float a) {
    float result;
    result = fminf(fmaxf(a, 0.0f), 1.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_saturate_float */
/* btrc-runtime-helper:begin __btrc_gpu_saturate_Float2 */
static inline btrc_Float2 __btrc_gpu_saturate_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    result.x = fminf(fmaxf(a.x, 0.0f), 1.0f);
    result.y = fminf(fmaxf(a.y, 0.0f), 1.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_saturate_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_saturate_Float3 */
static inline btrc_Float3 __btrc_gpu_saturate_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    result.x = fminf(fmaxf(a.x, 0.0f), 1.0f);
    result.y = fminf(fmaxf(a.y, 0.0f), 1.0f);
    result.z = fminf(fmaxf(a.z, 0.0f), 1.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_saturate_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_saturate_Float4 */
static inline btrc_Float4 __btrc_gpu_saturate_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    result.x = fminf(fmaxf(a.x, 0.0f), 1.0f);
    result.y = fminf(fmaxf(a.y, 0.0f), 1.0f);
    result.z = fminf(fmaxf(a.z, 0.0f), 1.0f);
    result.w = fminf(fmaxf(a.w, 0.0f), 1.0f);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_saturate_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_mix_float */
static inline float __btrc_gpu_mix_float(float a, float b, float c) {
    float result;
    {
        float span = b - a;
        float scaled = span * c;
        result = a + scaled;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mix_float */
/* btrc-runtime-helper:begin __btrc_gpu_mix_Float2 */
static inline btrc_Float2 __btrc_gpu_mix_Float2(btrc_Float2 a, btrc_Float2 b, btrc_Float2 c) {
    btrc_Float2 result;
    {
        float span = b.x - a.x;
        float scaled = span * c.x;
        result.x = a.x + scaled;
    }
    {
        float span = b.y - a.y;
        float scaled = span * c.y;
        result.y = a.y + scaled;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mix_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_mix_Float3 */
static inline btrc_Float3 __btrc_gpu_mix_Float3(btrc_Float3 a, btrc_Float3 b, btrc_Float3 c) {
    btrc_Float3 result;
    {
        float span = b.x - a.x;
        float scaled = span * c.x;
        result.x = a.x + scaled;
    }
    {
        float span = b.y - a.y;
        float scaled = span * c.y;
        result.y = a.y + scaled;
    }
    {
        float span = b.z - a.z;
        float scaled = span * c.z;
        result.z = a.z + scaled;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mix_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_mix_Float4 */
static inline btrc_Float4 __btrc_gpu_mix_Float4(btrc_Float4 a, btrc_Float4 b, btrc_Float4 c) {
    btrc_Float4 result;
    {
        float span = b.x - a.x;
        float scaled = span * c.x;
        result.x = a.x + scaled;
    }
    {
        float span = b.y - a.y;
        float scaled = span * c.y;
        result.y = a.y + scaled;
    }
    {
        float span = b.z - a.z;
        float scaled = span * c.z;
        result.z = a.z + scaled;
    }
    {
        float span = b.w - a.w;
        float scaled = span * c.w;
        result.w = a.w + scaled;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_mix_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_step_float */
static inline float __btrc_gpu_step_float(float a, float b) {
    float result;
    result = b < a ? 0.0f : 1.0f;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_step_float */
/* btrc-runtime-helper:begin __btrc_gpu_step_Float2 */
static inline btrc_Float2 __btrc_gpu_step_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    result.x = b.x < a.x ? 0.0f : 1.0f;
    result.y = b.y < a.y ? 0.0f : 1.0f;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_step_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_step_Float3 */
static inline btrc_Float3 __btrc_gpu_step_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    result.x = b.x < a.x ? 0.0f : 1.0f;
    result.y = b.y < a.y ? 0.0f : 1.0f;
    result.z = b.z < a.z ? 0.0f : 1.0f;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_step_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_step_Float4 */
static inline btrc_Float4 __btrc_gpu_step_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    result.x = b.x < a.x ? 0.0f : 1.0f;
    result.y = b.y < a.y ? 0.0f : 1.0f;
    result.z = b.z < a.z ? 0.0f : 1.0f;
    result.w = b.w < a.w ? 0.0f : 1.0f;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_step_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_smoothstep_float */
static inline float __btrc_gpu_smoothstep_float(float a, float b, float c) {
    float result;
    {
        float offset = c - a;
        float width = b - a;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result = square * rest;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_smoothstep_float */
/* btrc-runtime-helper:begin __btrc_gpu_smoothstep_Float2 */
static inline btrc_Float2 __btrc_gpu_smoothstep_Float2(btrc_Float2 a, btrc_Float2 b, btrc_Float2 c) {
    btrc_Float2 result;
    {
        float offset = c.x - a.x;
        float width = b.x - a.x;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.x = square * rest;
    }
    {
        float offset = c.y - a.y;
        float width = b.y - a.y;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.y = square * rest;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_smoothstep_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_smoothstep_Float3 */
static inline btrc_Float3 __btrc_gpu_smoothstep_Float3(btrc_Float3 a, btrc_Float3 b, btrc_Float3 c) {
    btrc_Float3 result;
    {
        float offset = c.x - a.x;
        float width = b.x - a.x;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.x = square * rest;
    }
    {
        float offset = c.y - a.y;
        float width = b.y - a.y;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.y = square * rest;
    }
    {
        float offset = c.z - a.z;
        float width = b.z - a.z;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.z = square * rest;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_smoothstep_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_smoothstep_Float4 */
static inline btrc_Float4 __btrc_gpu_smoothstep_Float4(btrc_Float4 a, btrc_Float4 b, btrc_Float4 c) {
    btrc_Float4 result;
    {
        float offset = c.x - a.x;
        float width = b.x - a.x;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.x = square * rest;
    }
    {
        float offset = c.y - a.y;
        float width = b.y - a.y;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.y = square * rest;
    }
    {
        float offset = c.z - a.z;
        float width = b.z - a.z;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.z = square * rest;
    }
    {
        float offset = c.w - a.w;
        float width = b.w - a.w;
        float ratio = offset / width;
        float t = fminf(fmaxf(ratio, 0.0f), 1.0f);
        float twice = 2.0f * t;
        float rest = 3.0f - twice;
        float square = t * t;
        result.w = square * rest;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_smoothstep_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_fma_float */
static inline float __btrc_gpu_fma_float(float a, float b, float c) {
    float result;
    result = fmaf(a, b, c);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fma_float */
/* btrc-runtime-helper:begin __btrc_gpu_fma_Float2 */
static inline btrc_Float2 __btrc_gpu_fma_Float2(btrc_Float2 a, btrc_Float2 b, btrc_Float2 c) {
    btrc_Float2 result;
    result.x = fmaf(a.x, b.x, c.x);
    result.y = fmaf(a.y, b.y, c.y);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fma_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_fma_Float3 */
static inline btrc_Float3 __btrc_gpu_fma_Float3(btrc_Float3 a, btrc_Float3 b, btrc_Float3 c) {
    btrc_Float3 result;
    result.x = fmaf(a.x, b.x, c.x);
    result.y = fmaf(a.y, b.y, c.y);
    result.z = fmaf(a.z, b.z, c.z);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fma_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_fma_Float4 */
static inline btrc_Float4 __btrc_gpu_fma_Float4(btrc_Float4 a, btrc_Float4 b, btrc_Float4 c) {
    btrc_Float4 result;
    result.x = fmaf(a.x, b.x, c.x);
    result.y = fmaf(a.y, b.y, c.y);
    result.z = fmaf(a.z, b.z, c.z);
    result.w = fmaf(a.w, b.w, c.w);
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_fma_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_int */
static inline int32_t __btrc_gpu_countOneBits_int(int32_t a) {
    int32_t result;
    {
        uint32_t bits = (uint32_t)a;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result = (int32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_int */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_uint */
static inline uint32_t __btrc_gpu_countOneBits_uint(uint32_t a) {
    uint32_t result;
    {
        uint32_t bits = (uint32_t)a;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result = (uint32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_uint */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_Int2 */
static inline btrc_Int2 __btrc_gpu_countOneBits_Int2(btrc_Int2 a) {
    btrc_Int2 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.x = (int32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.y = (int32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_Int3 */
static inline btrc_Int3 __btrc_gpu_countOneBits_Int3(btrc_Int3 a) {
    btrc_Int3 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.x = (int32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.y = (int32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.z = (int32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_Int4 */
static inline btrc_Int4 __btrc_gpu_countOneBits_Int4(btrc_Int4 a) {
    btrc_Int4 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.x = (int32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.y = (int32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.z = (int32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.w;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.w = (int32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_UInt2 */
static inline btrc_UInt2 __btrc_gpu_countOneBits_UInt2(btrc_UInt2 a) {
    btrc_UInt2 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.x = (uint32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.y = (uint32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_UInt3 */
static inline btrc_UInt3 __btrc_gpu_countOneBits_UInt3(btrc_UInt3 a) {
    btrc_UInt3 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.x = (uint32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.y = (uint32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.z = (uint32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_countOneBits_UInt4 */
static inline btrc_UInt4 __btrc_gpu_countOneBits_UInt4(btrc_UInt4 a) {
    btrc_UInt4 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.x = (uint32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.y = (uint32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.z = (uint32_t)count;
    }
    {
        uint32_t bits = (uint32_t)a.w;
        uint32_t count = 0u;
        while (bits != 0u) {
            count += bits & 1u;
            bits >>= 1;
        }
        result.w = (uint32_t)count;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_countOneBits_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_int */
static inline int32_t __btrc_gpu_reverseBits_int(int32_t a) {
    int32_t result;
    {
        uint32_t bits = (uint32_t)a;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result = (int32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_int */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_uint */
static inline uint32_t __btrc_gpu_reverseBits_uint(uint32_t a) {
    uint32_t result;
    {
        uint32_t bits = (uint32_t)a;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result = (uint32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_uint */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_Int2 */
static inline btrc_Int2 __btrc_gpu_reverseBits_Int2(btrc_Int2 a) {
    btrc_Int2 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.x = (int32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.y = (int32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_Int2 */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_Int3 */
static inline btrc_Int3 __btrc_gpu_reverseBits_Int3(btrc_Int3 a) {
    btrc_Int3 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.x = (int32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.y = (int32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.z = (int32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_Int3 */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_Int4 */
static inline btrc_Int4 __btrc_gpu_reverseBits_Int4(btrc_Int4 a) {
    btrc_Int4 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.x = (int32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.y = (int32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.z = (int32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.w;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.w = (int32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_Int4 */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_UInt2 */
static inline btrc_UInt2 __btrc_gpu_reverseBits_UInt2(btrc_UInt2 a) {
    btrc_UInt2 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.x = (uint32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.y = (uint32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_UInt2 */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_UInt3 */
static inline btrc_UInt3 __btrc_gpu_reverseBits_UInt3(btrc_UInt3 a) {
    btrc_UInt3 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.x = (uint32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.y = (uint32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.z = (uint32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_UInt3 */
/* btrc-runtime-helper:begin __btrc_gpu_reverseBits_UInt4 */
static inline btrc_UInt4 __btrc_gpu_reverseBits_UInt4(btrc_UInt4 a) {
    btrc_UInt4 result;
    {
        uint32_t bits = (uint32_t)a.x;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.x = (uint32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.y;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.y = (uint32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.z;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.z = (uint32_t)reversed;
    }
    {
        uint32_t bits = (uint32_t)a.w;
        uint32_t reversed = 0u;
        for (int bit = 0; bit < 32; bit++) {
            reversed = (reversed << 1) | (bits & 1u);
            bits >>= 1;
        }
        result.w = (uint32_t)reversed;
    }
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reverseBits_UInt4 */
/* btrc-runtime-helper:begin __btrc_gpu_dot_float */
static inline float __btrc_gpu_dot_float(float a, float b) {
    float result;
    result = a * b;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_dot_float */
/* btrc-runtime-helper:begin __btrc_gpu_length_float */
static inline float __btrc_gpu_length_float(float a) {
    return fabsf(a);
}
/* btrc-runtime-helper:end __btrc_gpu_length_float */
/* btrc-runtime-helper:begin __btrc_gpu_distance_float */
static inline float __btrc_gpu_distance_float(float a, float b) {
    float difference = a - b;
    return fabsf(difference);
}
/* btrc-runtime-helper:end __btrc_gpu_distance_float */
/* btrc-runtime-helper:begin __btrc_gpu_normalize_float */
static inline float __btrc_gpu_normalize_float(float a) {
    return a > 0.0f ? 1.0f : (a < 0.0f ? -1.0f : 0.0f);
}
/* btrc-runtime-helper:end __btrc_gpu_normalize_float */
/* btrc-runtime-helper:begin __btrc_gpu_reflect_float */
/* i - 2 * n * n * i, evaluated left to right as the shader spellings are. */
static inline float __btrc_gpu_reflect_float(float a, float b) {
    float twice = 2.0f * b;
    float square = twice * b;
    float scaled = square * a;
    return a - scaled;
}
/* btrc-runtime-helper:end __btrc_gpu_reflect_float */
/* btrc-runtime-helper:begin __btrc_gpu_dot_Float2 */
static inline float __btrc_gpu_dot_Float2(btrc_Float2 a, btrc_Float2 b) {
    float result;
    float sum = a.x * b.x;
    float product_y = a.y * b.y;
    sum = sum + product_y;
    result = sum;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_dot_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_length_Float2 */
static inline float __btrc_gpu_length_Float2(btrc_Float2 a) {
    float squared;
    float sum = a.x * a.x;
    float product_y = a.y * a.y;
    sum = sum + product_y;
    squared = sum;
    return sqrtf(squared);
}
/* btrc-runtime-helper:end __btrc_gpu_length_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_distance_Float2 */
static inline float __btrc_gpu_distance_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 difference;
    difference.x = a.x - b.x;
    difference.y = a.y - b.y;
    float squared;
    float sum = difference.x * difference.x;
    float product_y = difference.y * difference.y;
    sum = sum + product_y;
    squared = sum;
    return sqrtf(squared);
}
/* btrc-runtime-helper:end __btrc_gpu_distance_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_normalize_Float2 */
static inline btrc_Float2 __btrc_gpu_normalize_Float2(btrc_Float2 a) {
    btrc_Float2 result;
    float squared;
    float sum = a.x * a.x;
    float product_y = a.y * a.y;
    sum = sum + product_y;
    squared = sum;
    float length = sqrtf(squared);
    result.x = a.x / length;
    result.y = a.y / length;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_normalize_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_reflect_Float2 */
/* incident - 2 * dot(normal, incident) * normal */
static inline btrc_Float2 __btrc_gpu_reflect_Float2(btrc_Float2 a, btrc_Float2 b) {
    btrc_Float2 result;
    float projection;
    float sum = b.x * a.x;
    float product_y = b.y * a.y;
    sum = sum + product_y;
    projection = sum;
    float twice = 2.0f * projection;
    float offset_x = twice * b.x;
    result.x = a.x - offset_x;
    float offset_y = twice * b.y;
    result.y = a.y - offset_y;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reflect_Float2 */
/* btrc-runtime-helper:begin __btrc_gpu_dot_Float3 */
static inline float __btrc_gpu_dot_Float3(btrc_Float3 a, btrc_Float3 b) {
    float result;
    float sum = a.x * b.x;
    float product_y = a.y * b.y;
    sum = sum + product_y;
    float product_z = a.z * b.z;
    sum = sum + product_z;
    result = sum;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_dot_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_length_Float3 */
static inline float __btrc_gpu_length_Float3(btrc_Float3 a) {
    float squared;
    float sum = a.x * a.x;
    float product_y = a.y * a.y;
    sum = sum + product_y;
    float product_z = a.z * a.z;
    sum = sum + product_z;
    squared = sum;
    return sqrtf(squared);
}
/* btrc-runtime-helper:end __btrc_gpu_length_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_distance_Float3 */
static inline float __btrc_gpu_distance_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 difference;
    difference.x = a.x - b.x;
    difference.y = a.y - b.y;
    difference.z = a.z - b.z;
    float squared;
    float sum = difference.x * difference.x;
    float product_y = difference.y * difference.y;
    sum = sum + product_y;
    float product_z = difference.z * difference.z;
    sum = sum + product_z;
    squared = sum;
    return sqrtf(squared);
}
/* btrc-runtime-helper:end __btrc_gpu_distance_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_normalize_Float3 */
static inline btrc_Float3 __btrc_gpu_normalize_Float3(btrc_Float3 a) {
    btrc_Float3 result;
    float squared;
    float sum = a.x * a.x;
    float product_y = a.y * a.y;
    sum = sum + product_y;
    float product_z = a.z * a.z;
    sum = sum + product_z;
    squared = sum;
    float length = sqrtf(squared);
    result.x = a.x / length;
    result.y = a.y / length;
    result.z = a.z / length;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_normalize_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_reflect_Float3 */
/* incident - 2 * dot(normal, incident) * normal */
static inline btrc_Float3 __btrc_gpu_reflect_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    float projection;
    float sum = b.x * a.x;
    float product_y = b.y * a.y;
    sum = sum + product_y;
    float product_z = b.z * a.z;
    sum = sum + product_z;
    projection = sum;
    float twice = 2.0f * projection;
    float offset_x = twice * b.x;
    result.x = a.x - offset_x;
    float offset_y = twice * b.y;
    result.y = a.y - offset_y;
    float offset_z = twice * b.z;
    result.z = a.z - offset_z;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reflect_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_dot_Float4 */
static inline float __btrc_gpu_dot_Float4(btrc_Float4 a, btrc_Float4 b) {
    float result;
    float sum = a.x * b.x;
    float product_y = a.y * b.y;
    sum = sum + product_y;
    float product_z = a.z * b.z;
    sum = sum + product_z;
    float product_w = a.w * b.w;
    sum = sum + product_w;
    result = sum;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_dot_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_length_Float4 */
static inline float __btrc_gpu_length_Float4(btrc_Float4 a) {
    float squared;
    float sum = a.x * a.x;
    float product_y = a.y * a.y;
    sum = sum + product_y;
    float product_z = a.z * a.z;
    sum = sum + product_z;
    float product_w = a.w * a.w;
    sum = sum + product_w;
    squared = sum;
    return sqrtf(squared);
}
/* btrc-runtime-helper:end __btrc_gpu_length_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_distance_Float4 */
static inline float __btrc_gpu_distance_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 difference;
    difference.x = a.x - b.x;
    difference.y = a.y - b.y;
    difference.z = a.z - b.z;
    difference.w = a.w - b.w;
    float squared;
    float sum = difference.x * difference.x;
    float product_y = difference.y * difference.y;
    sum = sum + product_y;
    float product_z = difference.z * difference.z;
    sum = sum + product_z;
    float product_w = difference.w * difference.w;
    sum = sum + product_w;
    squared = sum;
    return sqrtf(squared);
}
/* btrc-runtime-helper:end __btrc_gpu_distance_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_normalize_Float4 */
static inline btrc_Float4 __btrc_gpu_normalize_Float4(btrc_Float4 a) {
    btrc_Float4 result;
    float squared;
    float sum = a.x * a.x;
    float product_y = a.y * a.y;
    sum = sum + product_y;
    float product_z = a.z * a.z;
    sum = sum + product_z;
    float product_w = a.w * a.w;
    sum = sum + product_w;
    squared = sum;
    float length = sqrtf(squared);
    result.x = a.x / length;
    result.y = a.y / length;
    result.z = a.z / length;
    result.w = a.w / length;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_normalize_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_reflect_Float4 */
/* incident - 2 * dot(normal, incident) * normal */
static inline btrc_Float4 __btrc_gpu_reflect_Float4(btrc_Float4 a, btrc_Float4 b) {
    btrc_Float4 result;
    float projection;
    float sum = b.x * a.x;
    float product_y = b.y * a.y;
    sum = sum + product_y;
    float product_z = b.z * a.z;
    sum = sum + product_z;
    float product_w = b.w * a.w;
    sum = sum + product_w;
    projection = sum;
    float twice = 2.0f * projection;
    float offset_x = twice * b.x;
    result.x = a.x - offset_x;
    float offset_y = twice * b.y;
    result.y = a.y - offset_y;
    float offset_z = twice * b.z;
    result.z = a.z - offset_z;
    float offset_w = twice * b.w;
    result.w = a.w - offset_w;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_reflect_Float4 */
/* btrc-runtime-helper:begin __btrc_gpu_cross_Float3 */
static inline btrc_Float3 __btrc_gpu_cross_Float3(btrc_Float3 a, btrc_Float3 b) {
    btrc_Float3 result;
    float yz = a.y * b.z;
    float zy = a.z * b.y;
    float zx = a.z * b.x;
    float xz = a.x * b.z;
    float xy = a.x * b.y;
    float yx = a.y * b.x;
    result.x = yz - zy;
    result.y = zx - xz;
    result.z = xy - yx;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_cross_Float3 */
/* btrc-runtime-helper:begin __btrc_gpu_isNan_float */
static inline bool __btrc_gpu_isNan_float(float a) {
    return a != a;
}
/* btrc-runtime-helper:end __btrc_gpu_isNan_float */
/* btrc-runtime-helper:begin __btrc_gpu_isInf_float */
static inline bool __btrc_gpu_isInf_float(float a) {
    return fabsf(a) > FLT_MAX;
}
/* btrc-runtime-helper:end __btrc_gpu_isInf_float */

/* btrc-runtime-helper:begin __btrc_gpu_uintBitsToFloat_uint */
static inline float __btrc_gpu_uintBitsToFloat_uint(uint32_t value) {
    float result;
    _Static_assert(sizeof(result) == sizeof(value), "bit reinterpretation requires a 32-bit float");
    memcpy(&result, &value, sizeof(result));
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_uintBitsToFloat_uint */

/* btrc-runtime-helper:begin __btrc_gpu_floatBitsToUint_float */
static inline uint32_t __btrc_gpu_floatBitsToUint_float(float value) {
    uint32_t result;
    _Static_assert(sizeof(result) == sizeof(value), "bit reinterpretation requires a 32-bit float");
    memcpy(&result, &value, sizeof(result));
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_floatBitsToUint_float */

/* btrc-runtime-helper:begin __btrc_gpu_require_element_size */
/* A typed GPU call binds an erased IGPUBuffer only when its elements have the
 * shader's size; on a mismatch the call raises its message. */
static inline void __btrc_gpu_require_element_size(int actual, int expected, const char* message) {
    if (actual != expected) __btrc_error_raise(message);
}
/* btrc-runtime-helper:end __btrc_gpu_require_element_size */

/* btrc-runtime-helper:begin __btrc_gpu_pack4x8unorm_Float4 */
static inline uint32_t __btrc_gpu_pack4x8unorm_Float4(btrc_Float4 value) {
    float lanes[4] = { value.x, value.y, value.z, value.w };
    uint32_t packed = 0u;
    for (int i = 0; i < 4; i++) {
        float c = lanes[i];
        float clamped = c > 0.0f ? (c < 1.0f ? c : 1.0f) : 0.0f;
        uint32_t byte_val = (uint32_t)floorf(clamped * 255.0f + 0.5f);
        packed |= (byte_val & 0xFFu) << (unsigned)(i * 8);
    }
    return packed;
}
/* btrc-runtime-helper:end __btrc_gpu_pack4x8unorm_Float4 */

/* btrc-runtime-helper:begin __btrc_gpu_unpack4x8unorm_uint */
static inline btrc_Float4 __btrc_gpu_unpack4x8unorm_uint(uint32_t value) {
    btrc_Float4 result;
    result.x = (float)(value & 0xFFu) / 255.0f;
    result.y = (float)((value >> 8u) & 0xFFu) / 255.0f;
    result.z = (float)((value >> 16u) & 0xFFu) / 255.0f;
    result.w = (float)((value >> 24u) & 0xFFu) / 255.0f;
    return result;
}
/* btrc-runtime-helper:end __btrc_gpu_unpack4x8unorm_uint */
