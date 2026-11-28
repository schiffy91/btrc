struct copyNames_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    btrc_length_read: u32,
}

@group(0) @binding(0) var<storage, read> uniforms: copyNames_GpuUniforms;
@group(0) @binding(1) var<storage, read> read_: array<u32>;
@group(0) @binding(2) var<storage, read_write> storage_: array<u32>;
@group(0) @binding(3) var r32float_: texture_storage_2d<r32float, write>;

@compute @workgroup_size(64, 1, 1)
fn btrc_copyNames(@builtin(global_invocation_id) global_id_: vec3<u32>) {
    var v2: u32;
    var global_id: u32;
    let v2_: u32 = global_id_.x;
    let v4: i32 = 0;
    let v6: u32 = uniforms.btrc_dispatch[v4];
    let v7: bool = v2_ >= v6;
    if (v7) {
        return;
    }
    let v9: u32 = read_[v2_];
    v2 = v9;
    let v12: u32 = v2;
    global_id = v12;
    let v16: u32 = global_id;
    storage_[v2_] = v16;
    let v17: i32 = 0;
    let v18: i32 = 0;
    let v19: f32 = 0x1p+0f;
    let v20: vec4<f32> = vec4<f32>(v19);
    textureStore(r32float_, vec2<i32>(v17, v18), v20);
    return;
}
