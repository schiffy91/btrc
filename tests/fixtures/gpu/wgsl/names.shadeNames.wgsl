struct image_sampler {
    weight: f32,
}

struct Corner {
    position: vec4<f32>,
    uv: vec2<f32>,
}

struct shadeNames_GpuUniforms {
    workgroup: f32,
}

struct StageIn {
    @builtin(position) position: vec4<f32>,
    @location(0) v0: vec2<f32>,
}

struct StageOut_ {
    @location(0) c0: vec4<f32>,
}

@group(1) @binding(0) var image: texture_2d<f32>;
@group(1) @binding(1) var image_sampler_: sampler;
@group(1) @binding(2) var<storage, read> StageOut: shadeNames_GpuUniforms;

@fragment
fn btrc_shadeNames(stage_in_: StageIn) -> StageOut_ {
    var stage_in: vec2<f32>;
    let v1: Corner = Corner(stage_in_.position, stage_in_.v0);
    let v2: vec2<f32> = v1.uv;
    stage_in = v2;
    let v5: vec2<f32> = stage_in;
    let v6: vec4<f32> = textureSample(image, image_sampler_, v5);
    let v8: f32 = StageOut.workgroup;
    let v9: vec4<f32> = vec4<f32>(v8);
    let v10: vec4<f32> = v6 * v9;
    return StageOut_(v10);
}
