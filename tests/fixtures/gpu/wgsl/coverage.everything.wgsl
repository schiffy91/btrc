struct Pair {
    weights: array<f32, 2>,
    code: u32,
    @size(16) axis: vec3<f32>,
}

struct everything_GpuUniforms {
    btrc_dispatch: array<u32, 4>,
    camera: mat4x4<f32>,
}

@group(0) @binding(0) var<storage, read> uniforms: everything_GpuUniforms;
@group(0) @binding(1) var<storage, read_write> values: array<Pair>;

fn bump(amount: f32) {
    return;
}

@compute @workgroup_size(4, 4, 4)
fn btrc_everything(@builtin(global_invocation_id) global_id: vec3<u32>) {
    var grid: array<f32, 2>;
    var packed: Pair;
    var basis: mat3x3<f32>;
    var direction: vec3<f32>;
    let v2: u32 = global_id.x;
    let v3: i32 = i32(v2);
    let v4: f32 = f32(v2);
    let v5: vec3<f32> = vec3<f32>(v4);
    let v6: vec3<i32> = vec3<i32>(v3);
    let v7: vec3<u32> = vec3<u32>(v2);
    let v8: bool = false;
    let v9: i32 = -2147483648;
    let v10: u32 = 4294967295u;
    let v11: f32 = bitcast<f32>(0x7f800000u);
    let v12: f32 = bitcast<f32>(0xff800000u);
    let v13: f32 = bitcast<f32>(0x7fc00000u);
    let v14: f32 = -0x0p+0f;
    let v15: f32 = 0x1.8p+1f;
    let v16: f32 = 0x1p-149f;
    let v17: f32 = 0x1.fffffep+127f;
    let v18: f32 = -v4;
    let v19: i32 = -v3;
    let v20: vec3<i32> = -v6;
    let v21: bool = true;
    let v22: bool = !v21;
    let v23: u32 = ~v2;
    let v24: vec3<i32> = ~v6;
    let v25: i32 = 7;
    let v26: i32 = v3 - v25;
    let v27: vec3<i32> = v6 + v6;
    let v28: i32 = v3 * v3;
    let v29: f32 = 0x1p+1f;
    let v30: f32 = v4 / v29;
    let v31: f32 = 0x1.8p+1f;
    let v32: f32 = v4 % v31;
    let v33: i32 = 3;
    let v34: i32 = v3 % v33;
    let v35: u32 = 1u;
    let v36: u32 = v2 | v35;
    let v37: u32 = 1u;
    let v38: u32 = v2 ^ v37;
    let v39: u32 = 3u;
    let v40: u32 = v2 << v39;
    let v41: i32 = 31;
    let v42: i32 = v3 & v41;
    let v43: i32 = v3 << bitcast<u32>(v42);
    let v44: i32 = 31;
    let v45: vec3<i32> = vec3<i32>(v44);
    let v46: vec3<i32> = v6 & v45;
    let v47: vec3<i32> = v6 >> bitcast<vec3<u32>>(v46);
    let v48: vec3<u32> = v7 >> v7;
    let v49: bool = v22 && v22;
    let v50: bool = v22 || v22;
    let v51: bool = all(v5 == v5);
    let v52: bool = any(v6 != v6);
    let v53: bool = v22 == v22;
    let v54: bool = v4 != v4;
    let v55: bool = v4 < v4;
    let v56: bool = v2 <= v2;
    let v57: bool = v3 > v3;
    let v58: bool = v4 >= v4;
    let v59: vec3<f32> = select(v5, v5, v22);
    let v60: u32 = bitcast<u32>(v4);
    let v61: f32 = bitcast<f32>(v60);
    let v62: vec3<u32> = bitcast<vec3<u32>>(v5);
    let v63: bool = bool(v2);
    let v64: u32 = u32(v22);
    let v65: vec3<i32> = vec3<i32>(v5);
    let v66: vec3<f32> = vec3<f32>(v7);
    let v68: mat4x4<f32> = uniforms.camera;
    let v69: mat3x3<f32> = mat3x3<f32>(v68[0].xyz, v68[1].xyz, v68[2].xyz);
    let v70: mat3x3<f32> = v69 * v69;
    let v71: vec3<f32> = v69 * v5;
    let v72: vec3<f32> = v5 * v69;
    let v73: mat3x3<f32> = v69 + v69;
    let v74: mat4x4<f32> = v68 * v68;
    let v75: mat3x3<f32> = mat3x3<f32>(v5, v5, v5);
    let v76: vec3<f32> = v69[1];
    var v77: mat3x3<f32> = v75;
    if (v22) {
        v77 = v69;
    }
    basis = v69;
    basis[v3] = v5;
    let v82: i32 = 2;
    let v85: f32 = basis[v82][v3];
    direction = v5;
    direction.y = v4;
    direction[v3] = v4;
    let v91: array<f32, 2> = array<f32, 2>(v4, v4);
    grid = v91;
    let v94: array<f32, 2> = grid;
    let v95: f32 = v91[1];
    let v96: Pair = Pair(v91, v2, v5);
    let v98: Pair = packed;
    var v99: Pair = v98;
    if (v22) {
        v99 = v96;
    }
    var v100: array<f32, 2> = v91;
    if (v22) {
        v100 = v91;
    }
    packed = v96;
    let v102: array<f32, 2> = v96.weights;
    let v103: u32 = v96.code;
    let v104: vec2<f32> = v5.zx;
    let v105: vec4<f32> = v5.xxzz;
    let v107: i32 = 1;
    let v109: f32 = grid[v107];
    let v113: f32 = packed.weights[v3];
    packed.axis = v5;
    values[v2] = v96;
    values[v2].code = v2;
    bump(v4);
    let v119: f32 = abs(v4);
    let v120: f32 = sign(v4);
    let v121: f32 = floor(v4);
    let v122: f32 = ceil(v4);
    let v123: f32 = (sign(v4) * floor(abs(v4) + 0.5));
    let v124: f32 = trunc(v4);
    let v125: f32 = fract(v4);
    let v126: f32 = sqrt(v4);
    let v127: f32 = inverseSqrt(v4);
    let v128: f32 = exp(v4);
    let v129: f32 = exp2(v4);
    let v130: vec3<f32> = log(v5);
    let v131: vec3<f32> = log2(v5);
    let v132: vec3<f32> = sin(v5);
    let v133: vec3<f32> = cos(v5);
    let v134: vec3<f32> = tan(v5);
    let v135: vec3<f32> = asin(v5);
    let v136: vec3<f32> = acos(v5);
    let v137: vec3<f32> = atan(v5);
    let v138: vec3<f32> = sinh(v5);
    let v139: vec3<f32> = cosh(v5);
    let v140: vec3<f32> = tanh(v5);
    let v141: vec3<f32> = saturate(v5);
    let v142: f32 = pow(v4, v4);
    let v143: f32 = atan2(v4, v4);
    let v144: f32 = step(v4, v4);
    let v145: f32 = min(v4, v4);
    let v146: f32 = max(v4, v4);
    let v147: f32 = abs(v4 - v4);
    let v148: f32 = (v4 * v4);
    let v149: f32 = (v4 - 2.0 * v4 * v4 * v4);
    let v150: f32 = abs(v4);
    let v151: f32 = sign(v4);
    let v152: f32 = clamp(v4, v4, v4);
    let v153: vec3<f32> = (v5 + (v5 - v5) * v5);
    let v154: f32 = (v4 + (v4 - v4) * v4);
    let v155: vec3<f32> = smoothstep(v5, v5, v5);
    let v156: vec3<f32> = fma(v5, v5, v5);
    let v157: f32 = dot(v5, v5);
    let v158: vec3<f32> = cross(v5, v5);
    let v159: f32 = length(v5);
    let v160: f32 = distance(v5, v5);
    let v161: vec3<f32> = normalize(v5);
    let v162: vec3<f32> = reflect(v5, v5);
    let v163: vec3<f32> = (sign(v5) * floor(abs(v5) + 0.5));
    let v164: bool = (v4 != v4);
    let v165: bool = (abs(v4) > 3.40282347e+38);
    let v166: u32 = countOneBits(v2);
    let v167: vec3<i32> = reverseBits(v6);
    let v168: i32 = abs(v3);
    let v169: vec3<u32> = abs(v7);
    let v170: i32 = sign(v3);
    let v171: vec3<i32> = sign(v6);
    let v172: vec3<i32> = min(v6, v6);
    let v173: u32 = max(v2, v2);
    let v174: u32 = clamp(v2, v2, v2);
    let v175: mat3x3<f32> = transpose(v69);
    let v176: f32 = determinant(v69);
    let v177: f32 = determinant(v68);
    return;
}
