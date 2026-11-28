struct applyPoly_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
}

@group(0) @binding(0) var<storage, read> uniforms: applyPoly_GpuUniforms;
@group(0) @binding(1) var<storage, read_write> values: array<f32>;

fn square(x: f32) -> f32 {
    let v2: f32 = x * x;
    return v2;
}

fn note(read_: f32) {
    return;
}

fn poly(x: f32, seed: i32) -> f32 {
    var mixed: i32;
    let v2: i32 = 1664525;
    let v3: i32 = seed * v2;
    let v4: i32 = 1013904223;
    let v5: i32 = v3 + v4;
    mixed = v5;
    let v8: i32 = mixed;
    let v9: i32 = 255;
    let v10: i32 = v8 & v9;
    let v12: f32 = square(x);
    note(v12);
    let v13: f32 = f32(v10);
    let v14: f32 = v12 + v13;
    return v14;
}

@compute @workgroup_size(64, 1, 1)
fn btrc_applyPoly(@builtin(global_invocation_id) global_id: vec3<u32>) {
    let v2: u32 = global_id.x;
    let v4: i32 = 0;
    let v6: u32 = uniforms.btrc_dispatch[v4];
    let v7: bool = v2 >= v6;
    if (v7) {
        return;
    }
    let v9: f32 = values[v2];
    let v10: i32 = i32(v2);
    let v11: f32 = poly(v9, v10);
    values[v2] = v11;
    return;
}
