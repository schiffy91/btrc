struct Scale {
    factor: f32,
    @size(16) offset: vec3<f32>,
    bias: f32,
}

struct saxpy_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    btrc_length_y: u32,
    scale: Scale,
}

@group(0) @binding(0) var<storage, read> uniforms: saxpy_GpuUniforms;
@group(0) @binding(1) var<storage, read> x: array<f32>;
@group(0) @binding(2) var<storage, read_write> y: array<f32>;

@compute @workgroup_size(64, 1, 1)
fn btrc_saxpy(@builtin(global_invocation_id) global_id: vec3<u32>) {
    let v2: u32 = global_id.x;
    let v4: i32 = 0;
    let v6: u32 = uniforms.btrc_dispatch[v4];
    let v7: bool = v2 >= v6;
    if (v7) {
        return;
    }
    let v9: f32 = x[v2];
    let v11: f32 = y[v2];
    let v14: f32 = uniforms.scale.factor;
    let v15: f32 = v14 * v9;
    let v16: f32 = v15 + v11;
    let v19: f32 = uniforms.scale.offset.z;
    let v20: f32 = v16 + v19;
    y[v2] = v20;
    return;
}
