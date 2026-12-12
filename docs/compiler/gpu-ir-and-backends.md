# GPU IR and backends

GPU functions go through the same six stages as CPU code. The analyzer
validates them, IR generation lowers them to a GPU module, and one emitter per
shader language prints that module. The C emitter prints the descriptors that
connect the shader to its CPU call sites.

## Frontend

`grammar.ebnf` and `ast.asdl` carry the four entry annotations (`@gpu(compute)`,
with an optional `workgroup = [...]`, `@gpu(vertex)`, `@gpu(pixel)` and
`@gpu(stage)`), the field annotations `@position`, `@flat` and `@vertex_input`, and
the built-in value, resource and context types. A struct may be named without
the `struct` keyword, and C's `struct Foo` spelling still parses.

A scalar or plain enum parameter of an entry point can carry `@specialize`.
The caller passes it in its declared position. For example, in
`@gpu(compute) void scale(ElementIndex e, @specialize float gain, ReadWriteBuffer<float> data)`,
each distinct bit pattern of `gain` selects a pipeline. The shader reads it
as a constant. It occupies no uniform space. Each stage numbers its marked
parameters from zero in declaration order. A draw supplies both stage tuples.

MSL writes function constants, SPIR-V writes specialization constants, and
WGSL writes overrides. The CUDA driver fills the PTX constant declarations
before submitting the module to the JIT. A device owns its compute variants.
A render pipeline owns the variants of its vertex and pixel stages for its
attachment formats and raster state. Preparing an entry uses zero defaults.

## Legality and layout (Stage 3)

The analyzer's GPU owner starts at each entry point and follows the call
graph. Ordinary functions that an entry reaches are collected as GPU helpers
without any annotation. For everything it reaches it rejects:

- a `class`, `string`, `Vector` or raw pointer in a function or in a struct
  that crosses to the GPU;
- exceptions, virtual dispatch and recursion.

`GpuStructLayout` computes one canonical aligned byte layout for every struct
the GPU uses. The C emitter prints `_Static_assert(sizeof(...))` and
`offsetof(...)` checks from it, so a C compiler that lays the struct out
differently fails the build instead of corrupting a uniform.

A package archive built with `--build-package` keeps the body of each
exported pure, value-only function, as it already keeps generic bodies, so a
consumer's GPU function can call a helper from a precompiled package.

## `IRGpuModule` (Stages 4 and 5)

IR generation lowers the GPU functions of a program into an `IRGpuModule`,
which replaces `IRGpuKernel`. It is typed, in SSA form, and independent of any
shader language. It holds:

- the structs, with their byte offsets;
- the helper functions;
- the entry points, each typed as compute, vertex or pixel;
- a descriptor for every resource an entry binds, with its access
  (`ReadBuffer` or `ReadWriteBuffer`, and the texture equivalents);
- structured control flow: every `if`, loop and `switch` records its merge
  block, which SPIR-V and WGSL both require.

All lowering happens here.

The optimizer treats GPU entry points like functions in its reachability
graph and removes shaders that no CPU code dispatches.

## Emitters (Stage 6)

Each emitter prints an `IRGpuModule` and performs no lowering.

| Emitter | Python | Self-hosted | Output |
| --- | --- | --- | --- |
| `MslEmitter` | `backend/msl_emitter.py` | `ir/gpu/Msl.btrc` | MSL source, or a `.metallib` built offline with `xcrun metal` |
| `SpirvEmitter` | `backend/spirv_emitter.py` | `ir/gpu/Spirv.btrc` | SPIR-V 1.5 or 1.6 as 32-bit words |
| `PtxEmitter` | `backend/ptx_emitter.py` | `ir/gpu/Ptx.btrc` | PTX for compute entry points |
| `WgslEmitter` | `backend/wgsl_emitter.py` | `ir/gpu/Wgsl.btrc` | WGSL, behind `--gpu-target wgsl` |
| `DxbcEmitter` | `backend/dxbc_emitter.py` | `ir/gpu/Dxbc.btrc` | DXBC shader model 5.0 containers as 32-bit words, for Direct3D 12 |

Backend details stay inside each emitter's output format:

- MSL maps `Float16` and `BFloat16` to `half` and `bfloat`, `SharedMemory` to
  `threadgroup` storage and `workgroupBarrier()` to `threadgroup_barrier`. Its
  emitter also normalizes clip-space depth to `[0, 1]` and the orientation of
  texture coordinates, so vertex and pixel code is the same on Metal and
  Vulkan.
- SPIR-V carries explicit `Offset`, `ArrayStride` and `MatrixStride`
  decorations from `GpuStructLayout`, and `OpSelectionMerge` and `OpLoopMerge`
  from the module's merge blocks. CI runs `spirv-val` on every emitted module.
- PTX is loaded by the NVIDIA driver with `cuModuleLoadDataEx`, so a program
  needs no CUDA Toolkit at run time.
- WGSL links nothing on desktop. It is kept so a browser target can use it.

The C emitter prints a typed descriptor for each kernel and pipeline. Calls to
`GPUCommandBatch.dispatch`, `dispatch2D` and `GPURenderPass.draw` are checked
against those descriptors at compile time, so user code has no binding
indices or float-offset tables.

## Runtime drivers

`Library.GPU`'s public classes (`GPUDevice`, `GPUBuffer<T>`, the textures,
`GPUCommandBatch`, `GPUSurfaceRenderer`, `GPUReadback`, the pipelines) sit on
an internal driver interface, `BtrcGpuDriver`. Three drivers implement it:

| Driver | Location | Links |
| --- | --- | --- |
| Metal | `src/stdlib/GPU/Metal/` | `Metal.framework`, `QuartzCore` |
| Vulkan | `src/stdlib/GPU/Vulkan/` | `libvulkan`, loaded at run time |
| CUDA | `src/stdlib/GPU/Cuda/` | `libcuda`, loaded at run time |

The driver interface supports 64-bit buffer sizes and offsets, shared and
memory-mapped buffers that need no copy on Apple Silicon, vertex, index,
instanced and indirect draws, depth and stencil, MSAA, several render targets
and completion fences. The runtime tracks buffer barriers and texture layouts
for each pass from the declared access of each resource.

`src/runtime/gpu/` holds the runtime that compiled compute dispatches call.
The driver selects Metal on macOS and iOS, Vulkan on Linux, Windows and Android, and CUDA on request. WGSL is an offline shader target.

## Testing

GPU corpus programs live in `tests/corpus/gpu/` and run through both
compilers. The checkpoint that lands the backends also compares a CPU `double`
reference against Metal, Vulkan and CUDA results on matrix multiplication,
attention, normalization, softmax, cross-entropy and finite-difference
gradients.
