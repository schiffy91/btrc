struct invert_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    gain: f32,
}

@group(0) @binding(0) var<storage, read> uniforms: invert_GpuUniforms;
@group(0) @binding(1) var source: texture_2d<f32>;
@group(0) @binding(2) var canvas: texture_storage_2d<rgba8unorm, write>;
@group(0) @binding(3) var overlay: texture_2d<f32>;
@group(0) @binding(4) var overlay_sampler: sampler;
@group(0) @binding(5) var counts: texture_storage_2d<r32uint, write>;

@compute @workgroup_size(8, 8, 1)
fn btrc_invert(@builtin(global_invocation_id) global_id: vec3<u32>) {
    let v2: u32 = global_id.x;
    let v3: u32 = global_id.y;
    let v5: i32 = 0;
    let v7: u32 = uniforms.btrc_dispatch[v5];
    let v8: i32 = 1;
    let v10: u32 = uniforms.btrc_dispatch[v8];
    let v11: bool = v2 >= v7;
    let v12: bool = v3 >= v10;
    let v13: bool = v11 || v12;
    if (v13) {
        return;
    }
    let v14: i32 = i32(v2);
    let v15: i32 = i32(v3);
    let v16: vec4<f32> = textureLoad(source, vec2<i32>(v14, v15), 0);
    let v17: vec2<i32> = vec2<i32>(textureDimensions(source));
    let v18: f32 = 0x1p-1f;
    let v19: f32 = f32(v2);
    let v20: f32 = v19 + v18;
    let v21: i32 = v17.x;
    let v22: f32 = f32(v21);
    let v23: f32 = v20 / v22;
    let v24: f32 = f32(v3);
    let v25: f32 = v24 + v18;
    let v26: i32 = v17.y;
    let v27: f32 = f32(v26);
    let v28: f32 = v25 / v27;
    let v29: vec2<f32> = vec2<f32>(v23, v28);
    let v30: f32 = 0x0p+0f;
    let v31: vec4<f32> = textureSampleLevel(overlay, overlay_sampler, v29, v30);
    let v32: f32 = 0x1p+0f;
    let v33: vec4<f32> = vec4<f32>(v32);
    let v34: vec4<f32> = v33 - v16;
    let v36: f32 = uniforms.gain;
    let v37: vec4<f32> = vec4<f32>(v36);
    let v38: vec4<f32> = v34 * v37;
    let v39: vec3<f32> = v38.xyz;
    let v40: f32 = v39.x;
    let v41: f32 = v39.y;
    let v42: f32 = v39.z;
    let v43: f32 = v31.w;
    let v44: vec4<f32> = vec4<f32>(v40, v41, v42, v43);
    textureStore(canvas, vec2<i32>(v14, v15), v44);
    let v45: u32 = v2 + v3;
    let v46: vec4<u32> = vec4<u32>(v45);
    textureStore(counts, vec2<i32>(v14, v15), v46);
    return;
}
