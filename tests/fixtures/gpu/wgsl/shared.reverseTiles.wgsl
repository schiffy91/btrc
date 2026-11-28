struct reverseTiles_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    btrc_length_values: u32,
}

@group(0) @binding(0) var<storage, read> uniforms: reverseTiles_GpuUniforms;
@group(0) @binding(1) var<storage, read_write> values: array<f32>;

var<workgroup> tile: array<f32, 64>;
var<workgroup> live: array<atomic<i32>, 1>;

@compute @workgroup_size(64, 1, 1)
fn btrc_reverseTiles(@builtin(global_invocation_id) global_id: vec3<u32>, @builtin(local_invocation_id) local_id: vec3<u32>) {
    let v2: u32 = global_id.x;
    let v4: u32 = local_id.x;
    let v6: u32 = uniforms.btrc_length_values;
    let v7: bool = v2 < v6;
    let v8: u32 = 0u;
    let v9: bool = v4 == v8;
    if (v9) {
        let v10: u32 = 0u;
        let v12: i32 = 0;
        atomicStore(&live[v10], v12);
    }
    if (v7) {
        let v15: f32 = values[v2];
        tile[v4] = v15;
        let v16: u32 = 0u;
        let v18: i32 = 1;
        let v19: i32 = atomicAdd(&live[v16], v18);
    } else {
        let v21: f32 = 0x0p+0f;
        tile[v4] = v21;
    }
    workgroupBarrier();
    let v22: u32 = 0u;
    let v24: i32 = atomicLoad(&live[v22]);
    let v25: u32 = 63u;
    let v26: u32 = v25 - v4;
    let v28: f32 = tile[v26];
    if (v7) {
        let v30: f32 = f32(v24);
        let v31: f32 = v28 + v30;
        values[v2] = v31;
    }
    return;
}
