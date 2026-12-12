"""Generated shared GPU language data. Do not edit by hand."""

from typing import NamedTuple


class GeneratedGpuTargetRow(NamedTuple):
    name: str
    format: int
    backend: str
    backend_value: int


class GeneratedGpuPlatformBackendRow(NamedTuple):
    platform: str
    backend: str
    target: str
    runtime_targets: tuple[str, ...]


class GeneratedGpuScalarRow(NamedTuple):
    ir: str
    names: tuple[str, ...]
    c: str
    size: int
    align: int
    features: int
    storage_features: int
    wgsl: str
    msl: str
    spirv: str
    ptx: str


class GeneratedGpuValueTypeRow(NamedTuple):
    name: str
    c: str
    scalar: str
    rows: int
    columns: int
    size: int
    align: int
    wgsl: str
    msl: str


class GeneratedGpuContextRow(NamedTuple):
    name: str
    stage: str
    shape: str
    workgroup: tuple[int, ...]
    members: tuple[tuple[str, str], ...]


class GeneratedGpuMethodRow(NamedTuple):
    name: str
    params: tuple[str, ...]
    returns: str
    stages: tuple[str, ...]


class GeneratedGpuResourceRow(NamedTuple):
    name: str
    kind: str
    access: str
    stages: tuple[str, ...]
    slots: int
    dimension: int
    argument: str
    binds: str
    handle: str
    members: tuple[tuple[str, str], ...]
    methods: tuple[GeneratedGpuMethodRow, ...]


class GeneratedGpuCallTypeRow(NamedTuple):
    name: str
    stage: str
    c: str


class GeneratedGpuFormatRow(NamedTuple):
    name: str
    value: int
    sample: str
    wgsl: str
    msl: str
    spirv: str


class GeneratedGpuSignatureRow(NamedTuple):
    returns: str
    params: tuple[str, ...]


class GeneratedGpuFunctionRow(NamedTuple):
    name: str
    signatures: tuple[GeneratedGpuSignatureRow, ...]
    stage: str
    op: str
    wgsl: tuple[tuple[str, str], ...]
    msl: tuple[tuple[str, str], ...]
    spirv: tuple[tuple[str, str], ...]
    ptx: tuple[tuple[str, str], ...]


GPU_LIMITS: tuple[tuple[str, int], ...] = (('binding_slots', 16), ('color_targets', 8), ('vertex_buffers', 8), ('vertex_attributes', 16), ('workgroup_extents', 3), ('uniform_block_alignment', 16))

GPU_FEATURE_ROWS: tuple[tuple[str, int], ...] = (('FLOAT16', 0), ('BFLOAT16', 1), ('INT64', 2), ('STORAGE_8BIT', 3), ('STORAGE_16BIT', 4), ('FORMATLESS_STORAGE', 5))

GPU_TARGET_ROWS: tuple[GeneratedGpuTargetRow, ...] = (
    GeneratedGpuTargetRow('msl', 1, 'metal', 1),
    GeneratedGpuTargetRow('spirv', 3, 'vulkan', 2),
    GeneratedGpuTargetRow('ptx', 4, 'cuda', 3),
    GeneratedGpuTargetRow('wgsl', 5, '', 0),
    GeneratedGpuTargetRow('dxbc', 6, 'd3d12', 5),
)

GPU_PLATFORM_BACKEND_ROWS: tuple[GeneratedGpuPlatformBackendRow, ...] = (
    GeneratedGpuPlatformBackendRow('macos', 'metal', 'msl', ()),
    GeneratedGpuPlatformBackendRow('ios', 'metal', 'msl', ()),
    GeneratedGpuPlatformBackendRow('linux', 'vulkan', 'spirv', ()),
    GeneratedGpuPlatformBackendRow('windows', 'd3d12', 'dxbc', ('spirv',)),
    GeneratedGpuPlatformBackendRow('android', 'vulkan', 'spirv', ()),
)

GPU_SIGNED_WRAPPING_OPS: tuple[str, ...] = ('add', 'sub', 'mul', 'neg')

GPU_SIGNED_WRAPPING: tuple[tuple[str, str], ...] = (('wgsl', 'native'), ('msl', 'unsigned'), ('spirv', 'native'), ('ptx', 'native'))

GPU_SCALAR_ROWS: tuple[GeneratedGpuScalarRow, ...] = (
    GeneratedGpuScalarRow('bool', ('bool',), 'bool', 1, 1, 0, 8, 'bool', 'bool', 'OpTypeBool', 'u8'),
    GeneratedGpuScalarRow('u8', ('unsigned char', 'byte'), 'unsigned char', 1, 1, 8, 8, '', 'uchar', 'OpTypeInt 8 0', 'u8'),
    GeneratedGpuScalarRow('i32', ('int',), 'int', 4, 4, 0, 0, 'i32', 'int', 'OpTypeInt 32 1', 's32'),
    GeneratedGpuScalarRow('u32', ('uint', 'unsigned int'), 'unsigned int', 4, 4, 0, 0, 'u32', 'uint', 'OpTypeInt 32 0', 'u32'),
    GeneratedGpuScalarRow('i64', ('int64_t',), 'int64_t', 8, 8, 4, 4, '', 'long', 'OpTypeInt 64 1', 's64'),
    GeneratedGpuScalarRow('u64', ('uint64_t',), 'uint64_t', 8, 8, 4, 4, '', 'ulong', 'OpTypeInt 64 0', 'u64'),
    GeneratedGpuScalarRow('f32', ('float',), 'float', 4, 4, 0, 0, 'f32', 'float', 'OpTypeFloat 32', 'f32'),
    GeneratedGpuScalarRow('f16', ('Float16',), 'btrc_Float16', 2, 2, 17, 17, '', 'half', 'OpTypeFloat 16', 'b16'),
    GeneratedGpuScalarRow('bf16', ('BFloat16',), 'btrc_BFloat16', 2, 2, 18, 18, '', 'bfloat', 'OpTypeInt 16 0', 'b16'),
)

GPU_VALUE_TYPE_ROWS: tuple[GeneratedGpuValueTypeRow, ...] = (
    GeneratedGpuValueTypeRow('Float2', 'btrc_Float2', 'f32', 2, 0, 8, 8, 'vec2<f32>', 'float2'),
    GeneratedGpuValueTypeRow('Float3', 'btrc_Float3', 'f32', 3, 0, 16, 16, 'vec3<f32>', 'float3'),
    GeneratedGpuValueTypeRow('Float4', 'btrc_Float4', 'f32', 4, 0, 16, 16, 'vec4<f32>', 'float4'),
    GeneratedGpuValueTypeRow('Int2', 'btrc_Int2', 'i32', 2, 0, 8, 8, 'vec2<i32>', 'int2'),
    GeneratedGpuValueTypeRow('Int3', 'btrc_Int3', 'i32', 3, 0, 16, 16, 'vec3<i32>', 'int3'),
    GeneratedGpuValueTypeRow('Int4', 'btrc_Int4', 'i32', 4, 0, 16, 16, 'vec4<i32>', 'int4'),
    GeneratedGpuValueTypeRow('UInt2', 'btrc_UInt2', 'u32', 2, 0, 8, 8, 'vec2<u32>', 'uint2'),
    GeneratedGpuValueTypeRow('UInt3', 'btrc_UInt3', 'u32', 3, 0, 16, 16, 'vec3<u32>', 'uint3'),
    GeneratedGpuValueTypeRow('UInt4', 'btrc_UInt4', 'u32', 4, 0, 16, 16, 'vec4<u32>', 'uint4'),
    GeneratedGpuValueTypeRow('Matrix3x3', 'btrc_Matrix3x3', 'f32', 3, 3, 48, 16, 'mat3x3<f32>', 'float3x3'),
    GeneratedGpuValueTypeRow('Matrix4x4', 'btrc_Matrix4x4', 'f32', 4, 4, 64, 16, 'mat4x4<f32>', 'float4x4'),
)

GPU_CONTEXT_ROWS: tuple[GeneratedGpuContextRow, ...] = (
    GeneratedGpuContextRow('ElementIndex', 'compute', 'elements', (64, 1, 1), (('index', 'int'), ('count', 'int'))),
    GeneratedGpuContextRow('PixelCoordinate', 'compute', 'pixels', (8, 8, 1), (('column', 'int'), ('row', 'int'), ('width', 'int'), ('height', 'int'), ('normalizedX', 'float'), ('normalizedY', 'float'))),
    GeneratedGpuContextRow('WorkgroupPosition', 'compute', 'groups', (), (('globalIndex', 'Int3'), ('localIndex', 'Int3'), ('groupIndex', 'Int3'), ('groupSize', 'Int3'), ('groupCount', 'Int3'))),
    GeneratedGpuContextRow('VertexContext', 'vertex', '', (), (('vertexIndex', 'int'), ('instanceIndex', 'int'))),
)

GPU_RESOURCE_ROWS: tuple[GeneratedGpuResourceRow, ...] = (
    GeneratedGpuResourceRow(
        'ReadBuffer',
        'buffer',
        'read',
        ('compute', 'vertex', 'pixel', 'stage'),
        1,
        0,
        'element',
        'GPUBuffer',
        'driverBuffer',
        (('length', 'int'),),
        (
        ),
    ),
    GeneratedGpuResourceRow(
        'ReadWriteBuffer',
        'buffer',
        'readwrite',
        ('compute',),
        1,
        0,
        'element',
        'GPUBuffer',
        'driverBuffer',
        (('length', 'int'),),
        (
        ),
    ),
    GeneratedGpuResourceRow(
        'ReadTexture2D',
        'texture',
        'read',
        ('compute', 'vertex', 'pixel', 'stage'),
        1,
        1,
        'texel',
        'GPUTexture2D',
        'driverTexture',
        (('width', 'int'), ('height', 'int')),
        (
            GeneratedGpuMethodRow('load', ('int', 'int'), 'C', ()),
            GeneratedGpuMethodRow('get', ('PixelCoordinate',), 'C', ()),
            GeneratedGpuMethodRow('sample', ('Sampler', 'Float2'), 'Float4', ('pixel',)),
            GeneratedGpuMethodRow('sampleLevel', ('Sampler', 'Float2', 'float'), 'Float4', ()),
        ),
    ),
    GeneratedGpuResourceRow(
        'WriteTexture2D',
        'storage',
        'write',
        ('compute',),
        1,
        1,
        'format',
        'GPUTexture2D',
        'driverTexture',
        (('width', 'int'), ('height', 'int')),
        (
            GeneratedGpuMethodRow('store', ('int', 'int', 'Float4'), 'void', ()),
            GeneratedGpuMethodRow('put', ('PixelCoordinate', 'Float4'), 'void', ()),
        ),
    ),
    GeneratedGpuResourceRow(
        'SampledTexture2D',
        'sampled',
        'read',
        ('compute', 'vertex', 'pixel', 'stage'),
        2,
        1,
        '',
        'GPUTexture2D',
        'driverTexture',
        (('width', 'int'), ('height', 'int')),
        (
            GeneratedGpuMethodRow('sample', ('Float2',), 'Float4', ('pixel',)),
            GeneratedGpuMethodRow('sampleLevel', ('Float2', 'float'), 'Float4', ()),
            GeneratedGpuMethodRow('load', ('int', 'int'), 'Float4', ()),
            GeneratedGpuMethodRow('get', ('PixelCoordinate',), 'Float4', ()),
        ),
    ),
    GeneratedGpuResourceRow(
        'Texture2DArray',
        'sampled',
        'read',
        ('compute', 'vertex', 'pixel', 'stage'),
        2,
        2,
        '',
        'GPUTexture2DArray',
        'driverTexture',
        (('width', 'int'), ('height', 'int'), ('layers', 'int')),
        (
            GeneratedGpuMethodRow('sample', ('Float2', 'int'), 'Float4', ('pixel',)),
            GeneratedGpuMethodRow('sampleLevel', ('Float2', 'int', 'float'), 'Float4', ()),
            GeneratedGpuMethodRow('load', ('int', 'int', 'int'), 'Float4', ()),
        ),
    ),
    GeneratedGpuResourceRow(
        'Texture3D',
        'sampled',
        'read',
        ('compute', 'vertex', 'pixel', 'stage'),
        2,
        3,
        '',
        'GPUTexture3D',
        'driverTexture',
        (('width', 'int'), ('height', 'int'), ('depth', 'int')),
        (
            GeneratedGpuMethodRow('sample', ('Float3',), 'Float4', ('pixel',)),
            GeneratedGpuMethodRow('sampleLevel', ('Float3', 'float'), 'Float4', ()),
            GeneratedGpuMethodRow('load', ('int', 'int', 'int'), 'Float4', ()),
        ),
    ),
    GeneratedGpuResourceRow(
        'Sampler',
        'sampler',
        'read',
        ('compute', 'vertex', 'pixel', 'stage'),
        1,
        0,
        '',
        'GPUSampler',
        'driverSampler',
        (),
        (
        ),
    ),
    GeneratedGpuResourceRow(
        'SharedMemory',
        'shared',
        'readwrite',
        ('compute',),
        0,
        0,
        'element_length',
        '',
        '',
        (('length', 'int'),),
        (
        ),
    ),
)

GPU_CALL_TYPE_ROWS: tuple[GeneratedGpuCallTypeRow, ...] = (
    GeneratedGpuCallTypeRow('GPUComputeShader', 'compute', 'const BtrcGpuShaderDescriptor*'),
    GeneratedGpuCallTypeRow('GPUVertexShader', 'vertex', 'const BtrcGpuShaderDescriptor*'),
    GeneratedGpuCallTypeRow('GPUPixelShader', 'pixel', 'const BtrcGpuShaderDescriptor*'),
    GeneratedGpuCallTypeRow('GPUStageShader', 'stage', 'const BtrcGpuShaderDescriptor*'),
    GeneratedGpuCallTypeRow('GPUArguments', '', 'BtrcGpuArguments'),
)

GPU_TYPED_CALL_NAMES: tuple[tuple[str, str], ...] = (('render_pipeline', 'GPURenderPipeline'), ('erased_buffer', 'IGPUBuffer'), ('erased_buffer_handle', 'driverBuffer'))

GPU_FORMAT_ROWS: tuple[GeneratedGpuFormatRow, ...] = (
    GeneratedGpuFormatRow('R8Unorm', 1, 'f32', 'r8unorm', 'MTLPixelFormatR8Unorm', 'R8'),
    GeneratedGpuFormatRow('Rg8Unorm', 2, 'f32', 'rg8unorm', 'MTLPixelFormatRG8Unorm', 'Rg8'),
    GeneratedGpuFormatRow('Rgba8Unorm', 3, 'f32', 'rgba8unorm', 'MTLPixelFormatRGBA8Unorm', 'Rgba8'),
    GeneratedGpuFormatRow('Bgra8Unorm', 5, 'f32', 'bgra8unorm', 'MTLPixelFormatBGRA8Unorm', 'Unknown'),
    GeneratedGpuFormatRow('Rgb10a2Unorm', 7, 'f32', 'rgb10a2unorm', 'MTLPixelFormatRGB10A2Unorm', 'Rgb10A2'),
    GeneratedGpuFormatRow('R16UInt', 8, 'u32', 'r16uint', 'MTLPixelFormatR16Uint', 'R16ui'),
    GeneratedGpuFormatRow('R16Float', 9, 'f32', 'r16float', 'MTLPixelFormatR16Float', 'R16f'),
    GeneratedGpuFormatRow('Rg16Float', 10, 'f32', 'rg16float', 'MTLPixelFormatRG16Float', 'Rg16f'),
    GeneratedGpuFormatRow('Rgba16Float', 11, 'f32', 'rgba16float', 'MTLPixelFormatRGBA16Float', 'Rgba16f'),
    GeneratedGpuFormatRow('R32UInt', 12, 'u32', 'r32uint', 'MTLPixelFormatR32Uint', 'R32ui'),
    GeneratedGpuFormatRow('R32SInt', 13, 'i32', 'r32sint', 'MTLPixelFormatR32Sint', 'R32i'),
    GeneratedGpuFormatRow('R32Float', 14, 'f32', 'r32float', 'MTLPixelFormatR32Float', 'R32f'),
    GeneratedGpuFormatRow('Rg32Float', 15, 'f32', 'rg32float', 'MTLPixelFormatRG32Float', 'Rg32f'),
    GeneratedGpuFormatRow('Rgba32Float', 16, 'f32', 'rgba32float', 'MTLPixelFormatRGBA32Float', 'Rgba32f'),
)

GPU_FUNCTION_ROWS: tuple[GeneratedGpuFunctionRow, ...] = (
    GeneratedGpuFunctionRow(
        'abs',
        (
            GeneratedGpuSignatureRow('N', ('N',)),
        ),
        '',
        'builtin',
        (('default', 'abs'),),
        (('default', 'abs'), ('f', 'fabs'), ('fv', 'fabs'), ('u', '$0'), ('uv', '$0')),
        (('default', 'GLSL.SAbs'), ('f', 'GLSL.FAbs'), ('fv', 'GLSL.FAbs'), ('u', '$0'), ('uv', '$0')),
        (('default', 'inst:abs'), ('u', 'copy'), ('uv', 'copy')),
    ),
    GeneratedGpuFunctionRow(
        'min',
        (
            GeneratedGpuSignatureRow('N', ('N', 'N')),
        ),
        '',
        'builtin',
        (('default', 'min'),),
        (('default', 'min'), ('f', 'fmin'), ('fv', 'fmin')),
        (('default', 'GLSL.SMin'), ('f', 'GLSL.FMin'), ('fv', 'GLSL.FMin'), ('u', 'GLSL.UMin'), ('uv', 'GLSL.UMin')),
        (('default', 'inst:min'),),
    ),
    GeneratedGpuFunctionRow(
        'max',
        (
            GeneratedGpuSignatureRow('N', ('N', 'N')),
        ),
        '',
        'builtin',
        (('default', 'max'),),
        (('default', 'max'), ('f', 'fmax'), ('fv', 'fmax')),
        (('default', 'GLSL.SMax'), ('f', 'GLSL.FMax'), ('fv', 'GLSL.FMax'), ('u', 'GLSL.UMax'), ('uv', 'GLSL.UMax')),
        (('default', 'inst:max'),),
    ),
    GeneratedGpuFunctionRow(
        'clamp',
        (
            GeneratedGpuSignatureRow('N', ('N', 'N', 'N')),
        ),
        '',
        'builtin',
        (('default', 'clamp'),),
        (('default', 'clamp'),),
        (('default', 'GLSL.SClamp'), ('f', 'GLSL.FClamp'), ('fv', 'GLSL.FClamp'), ('u', 'GLSL.UClamp'), ('uv', 'GLSL.UClamp')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'sign',
        (
            GeneratedGpuSignatureRow('G', ('G',)),
        ),
        '',
        'builtin',
        (('default', 'sign'),),
        (('default', 'sign'), ('i', 'clamp($0, -1, 1)'), ('iv', 'clamp($0, -1, 1)')),
        (('default', 'GLSL.FSign'), ('i', 'GLSL.SSign'), ('iv', 'GLSL.SSign')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'floor',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'floor'),),
        (('default', 'floor'),),
        (('default', 'GLSL.Floor'),),
        (('default', 'inst:cvt.rmi'),),
    ),
    GeneratedGpuFunctionRow(
        'ceil',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'ceil'),),
        (('default', 'ceil'),),
        (('default', 'GLSL.Ceil'),),
        (('default', 'inst:cvt.rpi'),),
    ),
    GeneratedGpuFunctionRow(
        'round',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', '(sign($0) * floor(abs($0) + 0.5))'),),
        (('default', 'round'),),
        (('default', 'OpFMul(GLSL.FSign($0), GLSL.Floor(OpFAdd(GLSL.FAbs($0), 0.5)))'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'trunc',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'trunc'),),
        (('default', 'trunc'),),
        (('default', 'GLSL.Trunc'),),
        (('default', 'inst:cvt.rzi'),),
    ),
    GeneratedGpuFunctionRow(
        'fract',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'fract'),),
        (('default', 'fract'),),
        (('default', 'GLSL.Fract'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'sqrt',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'sqrt'),),
        (('default', 'sqrt'),),
        (('default', 'GLSL.Sqrt'),),
        (('default', 'inst:sqrt.rn'),),
    ),
    GeneratedGpuFunctionRow(
        'inverseSqrt',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'inverseSqrt'),),
        (('default', 'rsqrt'),),
        (('default', 'GLSL.InverseSqrt'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'exp',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'exp'),),
        (('default', 'exp'),),
        (('default', 'GLSL.Exp'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'exp2',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'exp2'),),
        (('default', 'exp2'),),
        (('default', 'GLSL.Exp2'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'log',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'log'),),
        (('default', 'log'),),
        (('default', 'GLSL.Log'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'log2',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'log2'),),
        (('default', 'log2'),),
        (('default', 'GLSL.Log2'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'pow',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'pow'),),
        (('default', 'pow'),),
        (('default', 'GLSL.Pow'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'sin',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'sin'),),
        (('default', 'sin'),),
        (('default', 'GLSL.Sin'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'cos',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'cos'),),
        (('default', 'cos'),),
        (('default', 'GLSL.Cos'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'tan',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'tan'),),
        (('default', 'tan'),),
        (('default', 'GLSL.Tan'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'asin',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'asin'),),
        (('default', 'asin'),),
        (('default', 'GLSL.Asin'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'acos',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'acos'),),
        (('default', 'acos'),),
        (('default', 'GLSL.Acos'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'atan',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'atan'),),
        (('default', 'atan'),),
        (('default', 'GLSL.Atan'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'atan2',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'atan2'),),
        (('default', 'atan2'),),
        (('default', 'GLSL.Atan2'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'sinh',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'sinh'),),
        (('default', 'sinh'),),
        (('default', 'GLSL.Sinh'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'cosh',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'cosh'),),
        (('default', 'cosh'),),
        (('default', 'GLSL.Cosh'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'tanh',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'tanh'),),
        (('default', 'tanh'),),
        (('default', 'GLSL.Tanh'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'saturate',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'saturate'),),
        (('default', 'saturate'),),
        (('default', 'GLSL.FClamp($0, 0.0, 1.0)'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'mix',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F', 'F')),
            GeneratedGpuSignatureRow('F', ('F', 'F', 'float')),
        ),
        '',
        'builtin',
        (('default', '($0 + ($1 - $0) * $2)'),),
        (('default', '($0 + ($1 - $0) * $2)'),),
        (('default', 'OpFAdd($0, OpFMul(OpFSub($1, $0), $2))'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'step',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'step'),),
        (('default', 'step'),),
        (('default', 'GLSL.Step'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'smoothstep',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'smoothstep'),),
        (('default', 'smoothstep'),),
        (('default', 'GLSL.SmoothStep'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'fma',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'fma'),),
        (('default', 'fma'),),
        (('default', 'GLSL.Fma'),),
        (('default', 'inst:fma.rn'),),
    ),
    GeneratedGpuFunctionRow(
        'dot',
        (
            GeneratedGpuSignatureRow('float', ('F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'dot'), ('f', '($0 * $1)')),
        (('default', 'dot'), ('f', '($0 * $1)')),
        (('default', 'OpDot'), ('f', 'OpFMul($0, $1)')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'cross',
        (
            GeneratedGpuSignatureRow('Float3', ('Float3', 'Float3')),
        ),
        '',
        'builtin',
        (('default', 'cross'),),
        (('default', 'cross'),),
        (('default', 'GLSL.Cross'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'length',
        (
            GeneratedGpuSignatureRow('float', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'length'), ('f', 'abs')),
        (('default', 'length'), ('f', 'fabs')),
        (('default', 'GLSL.Length'), ('f', 'GLSL.FAbs')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'distance',
        (
            GeneratedGpuSignatureRow('float', ('F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'distance'), ('f', 'abs($0 - $1)')),
        (('default', 'distance'), ('f', 'fabs($0 - $1)')),
        (('default', 'GLSL.Distance'), ('f', 'GLSL.FAbs(OpFSub($0, $1))')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'normalize',
        (
            GeneratedGpuSignatureRow('F', ('F',)),
        ),
        '',
        'builtin',
        (('default', 'normalize'), ('f', 'sign')),
        (('default', 'normalize'), ('f', 'sign')),
        (('default', 'GLSL.Normalize'), ('f', 'GLSL.FSign')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'reflect',
        (
            GeneratedGpuSignatureRow('F', ('F', 'F')),
        ),
        '',
        'builtin',
        (('default', 'reflect'), ('f', '($0 - 2.0 * $1 * $1 * $0)')),
        (('default', 'reflect'), ('f', '($0 - 2.0 * $1 * $1 * $0)')),
        (('default', 'GLSL.Reflect'), ('f', 'OpFSub($0, OpFMul(OpFMul(OpFMul(2.0, $1), $1), $0))')),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'isNan',
        (
            GeneratedGpuSignatureRow('bool', ('float',)),
        ),
        '',
        'builtin',
        (('default', '($0 != $0)'),),
        (('default', 'isnan'),),
        (('default', 'OpIsNan'),),
        (('default', 'inst:testp.notanumber'),),
    ),
    GeneratedGpuFunctionRow(
        'isInf',
        (
            GeneratedGpuSignatureRow('bool', ('float',)),
        ),
        '',
        'builtin',
        (('default', '(abs($0) > 3.40282347e+38)'),),
        (('default', 'isinf'),),
        (('default', 'OpIsInf'),),
        (('default', 'inst:testp.infinite'),),
    ),
    GeneratedGpuFunctionRow(
        'uintBitsToFloat',
        (
            GeneratedGpuSignatureRow('float', ('uint',)),
        ),
        '',
        'bitcast',
        (('default', 'bitcast<f32>($0)'),),
        (('default', 'as_type<float>($0)'),),
        (('default', 'OpBitcast'),),
        (('default', 'inst:mov.b32'),),
    ),
    GeneratedGpuFunctionRow(
        'floatBitsToUint',
        (
            GeneratedGpuSignatureRow('uint', ('float',)),
        ),
        '',
        'bitcast',
        (('default', 'bitcast<u32>($0)'),),
        (('default', 'as_type<uint>($0)'),),
        (('default', 'OpBitcast'),),
        (('default', 'inst:mov.b32'),),
    ),
    GeneratedGpuFunctionRow(
        'pack4x8unorm',
        (
            GeneratedGpuSignatureRow('uint', ('Float4',)),
        ),
        '',
        'builtin',
        (('default', 'pack4x8unorm'),),
        (('default', 'pack_float_to_unorm4x8'),),
        (('default', 'GLSL.PackUnorm4x8'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'unpack4x8unorm',
        (
            GeneratedGpuSignatureRow('Float4', ('uint',)),
        ),
        '',
        'builtin',
        (('default', 'unpack4x8unorm'),),
        (('default', 'unpack_unorm4x8_to_float'),),
        (('default', 'GLSL.UnpackUnorm4x8'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'countOneBits',
        (
            GeneratedGpuSignatureRow('I', ('I',)),
        ),
        '',
        'builtin',
        (('default', 'countOneBits'),),
        (('default', 'popcount'),),
        (('default', 'OpBitCount'),),
        (('default', 'inst:popc'),),
    ),
    GeneratedGpuFunctionRow(
        'reverseBits',
        (
            GeneratedGpuSignatureRow('I', ('I',)),
        ),
        '',
        'builtin',
        (('default', 'reverseBits'),),
        (('default', 'reverse_bits'),),
        (('default', 'OpBitReverse'),),
        (('default', 'inst:brev'),),
    ),
    GeneratedGpuFunctionRow(
        'transpose',
        (
            GeneratedGpuSignatureRow('M', ('M',)),
        ),
        '',
        'builtin',
        (('default', 'transpose'),),
        (('default', 'transpose'),),
        (('default', 'OpTranspose'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'determinant',
        (
            GeneratedGpuSignatureRow('float', ('M',)),
        ),
        '',
        'builtin',
        (('default', 'determinant'),),
        (('default', 'determinant'),),
        (('default', 'GLSL.Determinant'),),
        (('default', 'soft'),),
    ),
    GeneratedGpuFunctionRow(
        'workgroupBarrier',
        (
            GeneratedGpuSignatureRow('void', ()),
        ),
        'compute',
        'barrier',
        (('default', 'workgroupBarrier'),),
        (('default', 'threadgroup_barrier(mem_flags::mem_threadgroup)'),),
        (('default', 'OpControlBarrier'),),
        (('default', 'inst:bar.sync'),),
    ),
    GeneratedGpuFunctionRow(
        'discardPixel',
        (
            GeneratedGpuSignatureRow('void', ()),
        ),
        'pixel',
        'discard',
        (('default', 'discard'),),
        (('default', 'discard_fragment'),),
        (('default', 'OpKill'),),
        (('default', ''),),
    ),
)

GPU_BFLOAT16_TO_FLOAT: tuple[str, ...] = (
    'wide = zero_extend value',
    'bits = shift_left wide 16',
    'result = bitcast_float bits',
)

GPU_BFLOAT16_FROM_FLOAT: tuple[str, ...] = (
    'bits = bitcast_uint value',
    'high = shift_right bits 16',
    'tie = and high 1',
    'bias = add tie 32767',
    'rounded = add bits bias',
    'nearest = shift_right rounded 16',
    'quiet = or high 64',
    'is_nan = is_nan value',
    'result = select is_nan quiet nearest',
)

GPU_RESERVED_WORDS: tuple[str, ...] = (
    'NULL',
    'Self',
    'abs',
    'abstract',
    'access',
    'acos',
    'active',
    'alias',
    'alignas',
    'alignof',
    'all',
    'and',
    'and_eq',
    'any',
    'array',
    'arrayLength',
    'as',
    'as_type',
    'asin',
    'asm',
    'asm_fragment',
    'async',
    'atan',
    'atan2',
    'atomic',
    'atomicAdd',
    'atomicAnd',
    'atomicExchange',
    'atomicLoad',
    'atomicMax',
    'atomicMin',
    'atomicOr',
    'atomicStore',
    'atomicSub',
    'atomicXor',
    'atomic_int',
    'atomic_uint',
    'attribute',
    'auto',
    'await',
    'become',
    'bfloat',
    'bgra8unorm',
    'binding_array',
    'bitand',
    'bitcast',
    'bitor',
    'bool',
    'break',
    'case',
    'cast',
    'catch',
    'ceil',
    'char',
    'char16_t',
    'char32_t',
    'clamp',
    'class',
    'co_await',
    'co_return',
    'co_yield',
    'coherent',
    'column_major',
    'common',
    'compile',
    'compile_fragment',
    'compl',
    'concept',
    'config',
    'const',
    'const_assert',
    'const_cast',
    'constant',
    'consteval',
    'constexpr',
    'constinit',
    'continue',
    'continuing',
    'cos',
    'cosh',
    'countOneBits',
    'crate',
    'cross',
    'debugger',
    'decltype',
    'default',
    'delete',
    'demote',
    'demote_to_helper',
    'determinant',
    'device',
    'diagnostic',
    'discard',
    'discard_fragment',
    'distance',
    'do',
    'dot',
    'double',
    'dynamic_cast',
    'e',
    'else',
    'enable',
    'enum',
    'exp',
    'exp2',
    'explicit',
    'export',
    'extends',
    'extern',
    'external',
    'f16',
    'f32',
    'fabs',
    'fallthrough',
    'false',
    'filter',
    'final',
    'finally',
    'float',
    'float2',
    'float2x2',
    'float3',
    'float3x3',
    'float4',
    'float4x4',
    'floor',
    'fma',
    'fmax',
    'fmin',
    'fn',
    'for',
    'fract',
    'fragment',
    'friend',
    'from',
    'function',
    'fxgroup',
    'get',
    'goto',
    'groupshared',
    'half',
    'half2',
    'half3',
    'half4',
    'handle',
    'highp',
    'i32',
    'if',
    'impl',
    'implements',
    'import',
    'in',
    'inline',
    'inout',
    'instanceof',
    'int',
    'int16_t',
    'int2',
    'int3',
    'int32_t',
    'int4',
    'int64_t',
    'int8_t',
    'interface',
    'invariant',
    'inverseSqrt',
    'isinf',
    'isnan',
    'kernel',
    'layout',
    'length',
    'let',
    'log',
    'log2',
    'long',
    'loop',
    'lowp',
    'macro',
    'macro_rules',
    'main',
    'main0',
    'mat2x2',
    'mat2x3',
    'mat2x4',
    'mat3x2',
    'mat3x3',
    'mat3x4',
    'mat4x2',
    'mat4x3',
    'mat4x4',
    'match',
    'max',
    'mediump',
    'mem_flags',
    'mem_threadgroup',
    'meta',
    'metal',
    'min',
    'mod',
    'module',
    'move',
    'mut',
    'mutable',
    'namespace',
    'new',
    'nil',
    'noexcept',
    'noinline',
    'nointerpolation',
    'noperspective',
    'normalize',
    'not',
    'not_eq',
    'null',
    'nullptr',
    'of',
    'operator',
    'or',
    'or_eq',
    'out',
    'override',
    'pack4x8unorm',
    'pack_float_to_unorm4x8',
    'package',
    'packoffset',
    'partition',
    'pass',
    'patch',
    'pixelfragment',
    'popcount',
    'pow',
    'precise',
    'precision',
    'premerge',
    'priv',
    'private',
    'protected',
    'ptr',
    'ptrdiff_t',
    'pub',
    'public',
    'r16float',
    'r16uint',
    'r32float',
    'r32sint',
    'r32uint',
    'r8unorm',
    'readonly',
    'ref',
    'reflect',
    'regardless',
    'register',
    'reinterpret_cast',
    'require',
    'requires',
    'resource',
    'restrict',
    'return',
    'reverseBits',
    'reverse_bits',
    'rg16float',
    'rg32float',
    'rg8unorm',
    'rgb10a2unorm',
    'rgba16float',
    'rgba32float',
    'rgba8unorm',
    'round',
    'rsqrt',
    'sampler',
    'sampler_comparison',
    'saturate',
    'select',
    'self',
    'set',
    'shared',
    'short',
    'sign',
    'signed',
    'sin',
    'sinh',
    'size_t',
    'sizeof',
    'smooth',
    'smoothstep',
    'snorm',
    'sqrt',
    'static',
    'static_assert',
    'static_cast',
    'std',
    'step',
    'struct',
    'subroutine',
    'super',
    'switch',
    'tan',
    'tanh',
    'target',
    'template',
    'texture2d',
    'texture2d_array',
    'texture3d',
    'textureDimensions',
    'textureLoad',
    'textureNumLayers',
    'textureSample',
    'textureSampleLevel',
    'textureStore',
    'texture_2d',
    'texture_2d_array',
    'texture_3d',
    'texture_storage_2d',
    'this',
    'thread_local',
    'threadgroup',
    'threadgroup_barrier',
    'throw',
    'trait',
    'transpose',
    'true',
    'trunc',
    'try',
    'type',
    'typedef',
    'typeid',
    'typename',
    'typeof',
    'u32',
    'uchar',
    'uint',
    'uint16_t',
    'uint2',
    'uint3',
    'uint32_t',
    'uint4',
    'uint64_t',
    'uint8_t',
    'ulong',
    'union',
    'unless',
    'unorm',
    'unpack4x8unorm',
    'unpack_unorm4x8_to_float',
    'unsafe',
    'unsigned',
    'unsized',
    'use',
    'ushort',
    'using',
    'var',
    'varying',
    'vec2',
    'vec2f',
    'vec2i',
    'vec2u',
    'vec3',
    'vec3f',
    'vec3i',
    'vec3u',
    'vec4',
    'vec4f',
    'vec4i',
    'vec4u',
    'vertex',
    'virtual',
    'void',
    'volatile',
    'wchar_t',
    'wgsl',
    'where',
    'while',
    'with',
    'workgroupBarrier',
    'writeonly',
    'xor',
    'xor_eq',
    'yield',
)
