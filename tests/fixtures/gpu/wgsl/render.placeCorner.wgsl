struct Vertex {
    @size(16) position: vec3<f32>,
    uv: vec2<f32>,
}

struct Instance {
    offset: vec2<f32>,
}

struct Corner {
    position: vec4<f32>,
    uv: vec2<f32>,
    tint: i32,
}

struct placeCorner_GpuUniforms {
    transform: mat4x4<f32>,
    depth: f32,
}

struct StageIn {
    @location(0) a0: vec3<f32>,
    @location(1) a1: vec2<f32>,
    @location(2) a2: vec2<f32>,
}

struct StageOut {
    @builtin(position) position: vec4<f32>,
    @location(0) v0: vec2<f32>,
    @location(1) @interpolate(flat) v1: i32,
}

@group(0) @binding(0) var<storage, read> uniforms: placeCorner_GpuUniforms;

@vertex
fn btrc_placeCorner(stage_in: StageIn, @builtin(vertex_index) vertex_index: u32, @builtin(instance_index) instance_index: u32) -> StageOut {
    let v1: Vertex = Vertex(stage_in.a0, stage_in.a1);
    let v2: Instance = Instance(stage_in.a2);
    let v3: vec3<f32> = v1.position;
    let v4: vec2<f32> = v3.xy;
    let v5: vec2<f32> = v2.offset;
    let v6: vec2<f32> = v4 + v5;
    let v8: f32 = uniforms.depth;
    let v9: f32 = v6.x;
    let v10: f32 = v6.y;
    let v11: f32 = 0x1p+0f;
    let v12: vec4<f32> = vec4<f32>(v9, v10, v8, v11);
    let v14: mat4x4<f32> = uniforms.transform;
    let v15: vec4<f32> = v14 * v12;
    let v18: u32 = instance_index + vertex_index;
    let v19: i32 = i32(v18);
    let v20: vec2<f32> = v1.uv;
    let v21: Corner = Corner(v15, v20, v19);
    return StageOut(v21.position, v21.uv, v21.tint);
}
