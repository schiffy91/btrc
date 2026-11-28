struct Corner {
    position: vec4<f32>,
    uv: vec2<f32>,
    tint: i32,
}

struct colorCorner_GpuUniforms {
    tints: array<vec4<f32>, 2>,
}

struct StageIn {
    @builtin(position) position: vec4<f32>,
    @location(0) v0: vec2<f32>,
    @location(1) @interpolate(flat) v1: i32,
}

struct StageOut {
    @location(0) c0: vec4<f32>,
}

@group(1) @binding(0) var<storage, read> uniforms: colorCorner_GpuUniforms;
@group(1) @binding(1) var image: texture_2d<f32>;
@group(1) @binding(2) var image_sampler: sampler;

@fragment
fn btrc_colorCorner(stage_in: StageIn) -> StageOut {
    let v1: Corner = Corner(stage_in.position, stage_in.v0, stage_in.v1);
    let v2: vec2<f32> = v1.uv;
    let v3: vec4<f32> = textureSample(image, image_sampler, v2);
    let v5: i32 = v1.tint;
    let v7: vec4<f32> = uniforms.tints[v5];
    let v8: vec4<f32> = v3 * v7;
    return StageOut(v8);
}
