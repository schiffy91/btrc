struct histogram_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    btrc_length_bins: u32,
}

@group(0) @binding(0) var<storage, read> uniforms: histogram_GpuUniforms;
@group(0) @binding(1) var<storage, read> samples: array<u32>;
@group(0) @binding(2) var<storage, read_write> bins: array<atomic<u32>>;

@compute @workgroup_size(64, 1, 1)
fn btrc_histogram(@builtin(global_invocation_id) global_id: vec3<u32>) {
    let v2: u32 = global_id.x;
    let v4: i32 = 0;
    let v6: u32 = uniforms.btrc_dispatch[v4];
    let v7: bool = v2 >= v6;
    if (v7) {
        return;
    }
    let v9: u32 = samples[v2];
    let v11: u32 = uniforms.btrc_length_bins;
    let v12: u32 = 0u;
    let v13: bool = v11 == v12;
    let v14: u32 = 1u;
    let v15: u32 = select(v11, v14, v13);
    let v16: u32 = v9 % v15;
    let v17: u32 = select(v16, v12, v13);
    let v18: bool = v17 < v11;
    if (v18) {
        let v20: u32 = 1u;
        let v21: u32 = atomicAdd(&bins[v17], v20);
        let v23: u32 = atomicSub(&bins[v17], v21);
        let v25: u32 = atomicAnd(&bins[v17], v21);
        let v27: u32 = atomicOr(&bins[v17], v21);
        let v29: u32 = atomicXor(&bins[v17], v21);
        let v31: u32 = atomicMin(&bins[v17], v21);
        let v33: u32 = atomicMax(&bins[v17], v21);
        let v35: u32 = atomicExchange(&bins[v17], v21);
    }
    return;
}
