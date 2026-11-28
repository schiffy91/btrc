#include <metal_stdlib>

using namespace metal;

struct collatz_GpuUniforms {
    uint btrc_dispatch[4];
};

kernel void btrc_collatz(
    constant collatz_GpuUniforms& uniforms [[buffer(0)]],
    device uint* values [[buffer(1)]],
    uint3 __global_id [[thread_position_in_grid]]) {
    uint number;
    uint steps;
    const uint __v2 = __global_id.x;
    const int __v4 = 0;
    const uint __v6 = uniforms.btrc_dispatch[__v4];
    const bool __v7 = __v2 >= __v6;
    if (__v7) {
        return;
    }
    const uint __v9 = values[__v2];
    number = __v9;
    const uint __v11 = 0u;
    steps = __v11;
    while (true) {
        const uint __v14 = number;
        const uint __v15 = 1u;
        const bool __v16 = __v14 <= __v15;
        if (__v16) {
            break;
        }
        const uint __v18 = steps;
        const uint __v19 = 1u;
        const uint __v20 = __v18 + __v19;
        steps = __v20;
        const uint __v22 = 1000u;
        const bool __v23 = __v20 >= __v22;
        if (__v23) {
            break;
        }
        const uint __v24 = 1u;
        const uint __v25 = __v14 & __v24;
        const uint __v26 = 0u;
        const bool __v27 = __v25 == __v26;
        if (__v27) {
            const uint __v28 = 1u;
            const uint __v29 = __v14 >> __v28;
            number = __v29;
            continue;
        }
        const uint __v31 = 3u;
        const uint __v32 = __v14 * __v31;
        const uint __v33 = 1u;
        const uint __v34 = __v32 + __v33;
        number = __v34;
    }
    const uint __v36 = 4u;
    const uint __v37 = __v2 % __v36;
    switch (__v37) {
        case 0: {
            break;
        }
        case 1: case 2: {
            const uint __v39 = steps;
            const uint __v40 = 100u;
            const uint __v41 = __v39 + __v40;
            steps = __v41;
            break;
        }
        case 3: {
            const uint __v44 = steps;
            const uint __v45 = 50u;
            const bool __v46 = __v44 > __v45;
            if (__v46) {
                const uint __v47 = 7u;
                steps = __v47;
            } else {
                const uint __v50 = steps;
                const uint __v51 = 1000u;
                const uint __v52 = __v50 + __v51;
                steps = __v52;
            }
            break;
        }
        default: {
            break;
        }
    }
    const uint __v56 = steps;
    values[__v2] = __v56;
    return;
}
