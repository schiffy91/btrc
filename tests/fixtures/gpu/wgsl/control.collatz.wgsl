struct collatz_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
}

@group(0) @binding(0) var<storage, read> uniforms: collatz_GpuUniforms;
@group(0) @binding(1) var<storage, read_write> values: array<u32>;

@compute @workgroup_size(64, 1, 1)
fn btrc_collatz(@builtin(global_invocation_id) global_id: vec3<u32>) {
    var number: u32;
    var steps: u32;
    var rounds: i32;
    let v2: u32 = global_id.x;
    let v4: i32 = 0;
    let v6: u32 = uniforms.btrc_dispatch[v4];
    let v7: bool = v2 >= v6;
    if (v7) {
        return;
    }
    let v9: u32 = values[v2];
    number = v9;
    let v11: u32 = 0u;
    steps = v11;
    loop {
        let v14: u32 = number;
        let v15: u32 = 1u;
        let v16: bool = v14 <= v15;
        if (v16) {
            break;
        }
        let v18: u32 = steps;
        let v19: u32 = 1u;
        let v20: u32 = v18 + v19;
        steps = v20;
        let v22: u32 = 1000u;
        let v23: bool = v20 >= v22;
        if (v23) {
            break;
        }
        let v24: u32 = 1u;
        let v25: u32 = v14 & v24;
        let v26: u32 = 0u;
        let v27: bool = v25 == v26;
        if (v27) {
            let v28: u32 = 1u;
            let v29: u32 = v14 >> v28;
            number = v29;
            continue;
        }
        let v31: u32 = 3u;
        let v32: u32 = v14 * v31;
        let v33: u32 = 1u;
        let v34: u32 = v32 + v33;
        number = v34;
    }
    let v36: u32 = 4u;
    let v37: u32 = v2 % v36;
    switch (v37) {
        case 0u: {
            break;
        }
        case 1u, 2u: {
            let v39: u32 = steps;
            let v40: u32 = 100u;
            let v41: u32 = v39 + v40;
            steps = v41;
        }
        case 3u: {
            let v44: u32 = steps;
            let v45: u32 = 50u;
            let v46: bool = v44 > v45;
            if (v46) {
                let v47: u32 = 7u;
                steps = v47;
            } else {
                let v50: u32 = steps;
                let v51: u32 = 1000u;
                let v52: u32 = v50 + v51;
                steps = v52;
            }
        }
        default: {
        }
    }
    let v54: i32 = 0;
    rounds = v54;
    loop {
        let v57: i32 = rounds;
        let v58: i32 = 3;
        let v59: bool = v57 >= v58;
        if (v59) {
            break;
        }
        let v60: i32 = 1;
        let v61: i32 = v57 + v60;
        rounds = v61;
        switch (v57) {
            case -1: {
                break;
            }
            default: {
                continue;
            }
        }
    }
    let v64: i32 = rounds;
    let v65: i32 = 2;
    let v66: bool = v64 > v65;
    let v67: u32 = 1u;
    let v68: u32 = 0u;
    let v69: u32 = select(v68, v67, v66);
    let v72: u32 = steps;
    let v73: u32 = v72 + v69;
    values[v2] = v73;
    return;
}
