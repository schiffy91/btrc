struct Corner {
    position: vec4<f32>,
    uv: vec2<f32>,
    tint: i32,
}

struct StageIn {
    @builtin(position) position: vec4<f32>,
    @location(0) v0: vec2<f32>,
    @location(1) @interpolate(flat) v1: i32,
}

struct StageOut {
    @location(0) c0: vec4<f32>,
}

@fragment
fn btrc_cutAway(stage_in: StageIn) -> StageOut {
    let v1: Corner = Corner(stage_in.position, stage_in.v0, stage_in.v1);
    let v2: i32 = v1.tint;
    let v3: i32 = 0;
    let v4: bool = v2 < v3;
    if (v4) {
        discard;
        return StageOut();
    }
    let v5: vec4<f32> = v1.position;
    return StageOut(v5);
}
