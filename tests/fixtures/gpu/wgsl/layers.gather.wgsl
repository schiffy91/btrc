struct gather_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    level: f32,
}

@group(0) @binding(0) var<storage, read> uniforms: gather_GpuUniforms;
@group(0) @binding(1) var layers: texture_2d_array<f32>;
@group(0) @binding(2) var layers_sampler: sampler;
@group(0) @binding(3) var volume: texture_3d<f32>;
@group(0) @binding(4) var volume_sampler: sampler;
@group(0) @binding(5) var plain: texture_2d<f32>;
@group(0) @binding(6) var nearest: sampler;
@group(0) @binding(7) var labels: texture_2d<i32>;
@group(0) @binding(8) var masks: texture_2d<u32>;
@group(0) @binding(9) var<storage, read_write> results: array<vec4<f32>>;

@compute @workgroup_size(4, 4, 4)
fn btrc_gather(@builtin(global_invocation_id) global_id: vec3<u32>, @builtin(local_invocation_id) local_id: vec3<u32>, @builtin(workgroup_id) group_id: vec3<u32>) {
    let v4: u32 = global_id.x;
    let v5: i32 = i32(v4);
    let v6: u32 = local_id.y;
    let v7: i32 = i32(v6);
    let v8: u32 = group_id.z;
    let v9: i32 = i32(v8);
    let v11: f32 = uniforms.level;
    let v12: vec3<i32> = vec3<i32>(vec2<i32>(textureDimensions(layers)), i32(textureNumLayers(layers)));
    let v13: vec3<i32> = vec3<i32>(textureDimensions(volume));
    let v14: vec3<i32> = v12 + v13;
    let v15: vec4<f32> = textureLoad(layers, vec2<i32>(v5, v7), v9, 0);
    let v16: vec4<f32> = textureLoad(volume, vec3<i32>(v5, v7, v9), 0);
    let v17: vec2<f32> = vec2<f32>(v11);
    let v18: vec3<f32> = vec3<f32>(v11);
    let v19: vec4<f32> = textureSampleLevel(layers, layers_sampler, v17, v9, v11);
    let v20: vec4<f32> = textureSampleLevel(volume, volume_sampler, v18, v11);
    let v21: vec4<f32> = textureSampleLevel(plain, nearest, v17, v11);
    let v22: vec4<i32> = textureLoad(labels, vec2<i32>(v5, v7), 0);
    let v23: vec4<u32> = textureLoad(masks, vec2<i32>(v5, v7), 0);
    let v24: vec4<f32> = v15 + v16;
    let v25: vec4<f32> = v24 + v19;
    let v26: vec4<f32> = v25 + v20;
    let v27: vec4<f32> = v26 + v21;
    let v28: i32 = v22.x;
    let v29: u32 = v23.y;
    let v30: i32 = bitcast<i32>(v29);
    let v31: i32 = v28 + v30;
    let v32: i32 = v14.z;
    let v33: i32 = v31 + v32;
    let v34: f32 = f32(v33);
    let v35: u32 = global_id.x;
    let v37: vec4<f32> = vec4<f32>(v34);
    let v38: vec4<f32> = v27 * v37;
    results[v35] = v38;
    return;
}
