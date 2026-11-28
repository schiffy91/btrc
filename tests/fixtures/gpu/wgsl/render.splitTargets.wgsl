struct Corner {
    position: vec4<f32>,
    uv: vec2<f32>,
    tint: i32,
}

struct Targets {
    color: vec4<f32>,
    ids: vec4<u32>,
}

struct StageIn {
    @builtin(position) position: vec4<f32>,
    @location(0) v0: vec2<f32>,
    @location(1) @interpolate(flat) v1: i32,
}

struct StageOut {
    @location(0) c0: vec4<f32>,
    @location(1) c1: vec4<u32>,
}

fn keepLeft(uv: vec2<f32>) -> vec2<f32> {
    let v2: f32 = uv.x;
    let v3: f32 = 0x1.8p-1f;
    let v4: bool = v2 > v3;
    if (v4) {
        discard;
        return vec2<f32>();
    }
    return uv;
}

@fragment
fn btrc_splitTargets(stage_in: StageIn) -> StageOut {
    let v1: Corner = Corner(stage_in.position, stage_in.v0, stage_in.v1);
    let v2: vec2<f32> = v1.uv;
    let v3: vec2<f32> = keepLeft(v2);
    let v4: f32 = v3.x;
    let v5: f32 = v3.y;
    let v6: f32 = 0x0p+0f;
    let v7: f32 = 0x1p+0f;
    let v8: vec4<f32> = vec4<f32>(v4, v5, v6, v7);
    let v9: vec4<f32> = v1.position;
    let v10: f32 = v9.x;
    let v11: u32 = u32(v10);
    let v12: f32 = v9.y;
    let v13: u32 = u32(v12);
    let v14: i32 = v1.tint;
    let v15: u32 = u32(v14);
    let v16: u32 = 9u;
    let v17: vec4<u32> = vec4<u32>(v11, v13, v15, v16);
    let v18: Targets = Targets(v8, v17);
    return StageOut(v18.color, v18.ids);
}
