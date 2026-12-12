# Direct3D 12 backend and DXBC shaders

`Library.GPU` runs on Direct3D 12 on Windows. The backend is
`src/stdlib/GPU/D3D12/D3D12Driver.c` (`btrc_gpu_d3d12_driver`), and its shaders
are DXBC containers (shader model 5.0) that the `@gpu` compiler writes itself:
`src/compiler/python/backend/dxbc_emitter.py` (`DxbcEmitter`) and
`src/compiler/btrc/ir/gpu/Dxbc.btrc` (`GpuDxbcEmitter`), which produce the same
words. Nothing outside Windows itself takes part: no DXC, no `dxil.dll`, no
Agility SDK, no `d3dcompiler_47.dll` at run time. This note records why, and
every convention the emitter and the driver share.

## 1. Choosing the shader format

Direct3D 12 accepts two bytecode formats in `D3D12_SHADER_BYTECODE`:

- **DXIL** (shader model 6.x): LLVM 3.7 bitcode in a `DXIL` chunk, plus
  `PSV0`, `ISG1`, `OSG1` and other chunks. The runtime refuses a DXIL
  container unless its hash field holds the digest the DirectX validator
  (`dxil.dll`) writes after validating it. The hash itself is a variant of
  MD5 whose source is now in the DirectXShaderCompiler repository, so a third
  party can compute it. Microsoft has also described a fixed "bypass" digest
  that newer runtimes accept for unvalidated DXIL; this pass did not
  establish which in-box `d3d12.dll` builds honor it without the Agility SDK,
  so it is not relied on. Writing DXIL also means writing LLVM bitcode with
  its abbreviation tables and metadata, a much larger emitter than any other
  backend's.
- **DXBC** (shader models 4.0 to 5.1): the tokenized program format of
  Direct3D 10 and 11. Direct3D 12 runs SM 5.0 and 5.1 bytecode on every
  device and on WARP, and checks only the container's hash, which is a fixed
  public function of the bytes (section 3). No signing is involved.

btrc writes DXBC shader model 5.0. It needs nothing outside btrc, its token
stream maps one to one onto the IR's structured control flow, and 5.0 keeps
register indices one-dimensional (5.1 adds register spaces, which btrc does
not need). Shader model 6 features DXBC cannot carry are refused (section 6).

## 2. Payload

`gpu.toml` has the target `dxbc` (payload format 6, `BTRC_GPU_PAYLOAD_DXBC`,
backend `d3d12`). The C emitter embeds the container as `uint32_t` words like
SPIR-V, so it is four-byte aligned. Windows' platform row selects `dxbc` for
`--gpu-target auto` and adds `spirv` as a runtime target, so a Windows program
runs on Direct3D 12 by default and on Vulkan when `BTRC_GPU_BACKEND=vulkan` or
the device descriptor asks for it.

## 3. Container

| Offset | Field |
| --- | --- |
| 0 | `DXBC` |
| 4 | 16-byte hash |
| 20 | 1 |
| 24 | total size in bytes |
| 28 | chunk count (3) |
| 32 | chunk offsets |

The chunks are `ISGN` (input signature), `OSGN` (output signature) and `SHEX`
(the program), in that order. There is no `RDEF`: Direct3D 12 binds through a
root signature the driver builds, and never reads reflection. A signature is
a count, the constant 8, one 24-byte element per register (name offset,
semantic index, system value, component type, register, mask | used mask <<
8) and a string table, padded to four bytes. Inputs repeat the mask as the
used mask; outputs write 0 there. A compute shader has empty signatures.

**Hash.** MD5 over the bytes from offset 20 to the end, with a different final
block: when the tail after the last whole 64-byte block is under 56 bytes, the
final block is the bit count (32 bits), the tail, `0x80`, zeros, and
`(bits >> 2) | 1` in its last four bytes. Otherwise the tail, `0x80` and zeros
are compressed as one block, and a final block of zeros with the bit count in
its first four bytes and `(bits >> 2) | 1` in its last four follows. The four
state words are the hash. `test_gpu_dxbc_emitter.py` checks both shapes against
containers `D3DCompile` wrote in the Windows VM; one of them has a 60-byte tail
whose last bytes are not zero, which tells this rule apart from one that keeps
bytes 56 to 59 of the previous block. Direct3D 12 refuses a pipeline whose hash
is wrong with `E_INVALIDARG`, and `D3DDisassemble` refuses the container.

## 4. Conventions the emitter and the driver share

### 4.1 Registers per binding slot

The driver binds each stage separately, so a slot number is reused per stage.

| Resource at slot `s` | Shader register | Root signature |
| --- | --- | --- |
| Uniform block | raw SRV `t{s}` | root SRV at a GPU address in the batch's upload ring |
| Buffer, read | raw SRV `t{s}` | root SRV at buffer address + offset |
| Buffer, write or read-write | raw UAV `u{s}` | root UAV at buffer address + offset |
| `Texture2D`, array, 3D | SRV `t{s}` | SRV descriptor table |
| Storage texture | typed UAV `u{s}` | UAV entry of the same table |
| Sampled texture at `s`, `s + 1` | SRV `t{s}` and sampler `s{s + 1}` | SRV in the table, sampler in the sampler table |
| Sampler | `s{s}` | sampler table |

`cb0` holds root constants: `cb0[0].x` is the first vertex and `cb0[0].y` the
first instance of the draw (Direct3D's `SV_VertexID` and `SV_InstanceID` start
at zero, as Vulkan's do not), `cb0[0].zw` are zero, and specialization value
`i` is `cb0[1 + i / 4]` component `i % 4`, a bool as 0 or 1. The shader
declares `cb0` only when it reads one of these; the driver always passes
`4 * (1 + ceil(n / 4))` constants.

### 4.2 Root signature

Per stage, in this order: the root constants (`b0`), one root SRV or UAV per
buffer and uniform block in slot order, one descriptor table holding every
texture SRV and UAV in slot order, one sampler table. A render pipeline lists
the vertex stage's parameters (visibility `VERTEX`) and then the pixel
stage's (visibility `PIXEL`), and sets
`ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT`. A pipeline whose signature exceeds 64
DWORDs fails with `BTRC_GPU_UNSUPPORTED`.

### 4.3 Stage interfaces

| Stage | Register | Semantic |
| --- | --- | --- |
| Vertex input, attribute at location `n` | `v{n}` | `TEXCOORD{n}`; the driver's input layout uses the same |
| Vertex input, `vertex_index`, `instance_index` | the next registers | `SV_VertexID`, `SV_InstanceID` |
| Vertex output, position | `o0` | `SV_Position` |
| Vertex output, varying at location `n` | `o{n + 1}` | `TEXCOORD{n}` (`FLAT{n}` for a flat one) |
| Pixel input | as the vertex output; position is `linear noperspective`, a float varying `linear`, flat and integer ones `constant` | |
| Pixel output, color target `n` | `o{n}` | `SV_Target{n}` |
| Compute | `vThreadID`, `vThreadIDInGroup`, `vThreadGroupID`; `dcl_thread_group` from the workgroup size | |

Clip-space Y up, depth 0 to 1 and the top-left texture origin are native in
Direct3D, so the emitter changes no position, and the driver maps the front
face one to one.

## 5. Lowering the IR

The emitter formats and decides nothing (`gpu-native.md`, section 4).

- **Values.** Every IR value occupies temporary registers: one per scalar or
  vector, one per matrix column, structs and arrays concatenated in field
  order. A scalar constant stays an immediate. Each function allocates its
  registers from 0 with a free list (lowest first), freeing a value after its
  last use; a value used inside a loop it was defined outside of lives to the
  loop's end. The entry's registers come after every helper's, so a `call`
  never clobbers its caller.
- **Locals** live in their own temporaries, except a local an index reaches
  at run time inside an array or matrix, which becomes an indexable temporary
  `x#`.
- **References** stay symbolic until a `load` or `store`: registers plus a
  constant or run-time component (a `movc` chain), an `x#` offset with a
  relative register, or a raw buffer (`t#`, `u#`, `g#`) with a byte offset and
  a run-time register. Memory moves with `ld_raw` and `store_raw` per scalar,
  vector or matrix column, at the C layout offsets of section 2.6.
- **Arithmetic.** Bools are 0 and `0xFFFFFFFF`. Float `add`, `mul`, `div`,
  `mad` carry the `precise` mask so the runtime's compiler never contracts
  them. Signed division and remainder run on magnitudes with `udiv` and fix
  the sign; float remainder is `x - y * trunc(x / y)`. `gt` and `le` swap the
  operands of `lt` and `ge`; vector equality reduces with `and` or `or`.
  Matrix products and `dot` sum the products in index order, like PTX.
- **Built-ins.** Native instructions where SM 5.0 has them; `exp`, `log` and
  `pow` through `exp`/`log` base 2; `sin`, `cos`, `tan` through `sincos`;
  `atan`, `atan2`, `asin`, `acos`, `sinh`, `tanh` from the Cephes
  single-precision polynomials; `round` rounds halves away from zero.
- **Control flow.** `if`, `loop`, `switch` map to the regions of the same
  name. A `case` or `default` that control can leave by its bottom gets a
  `break`, since DXBC cases do not fall through here. `discard` is
  `discard_nz` followed by `ret`.
- **Helpers** are subroutines (`label l#` ... `ret`) after the entry's code,
  called with `call l#`; arguments are copied into the callee's parameter
  registers and the result out of its return registers.

## 6. What DXBC cannot carry

An entry that needs `FLOAT16`, `BFLOAT16`, `INT64`, `STORAGE_8BIT` or
`STORAGE_16BIT`, or has a specialization that is not a 32-bit scalar, gets no
`dxbc` payload. `--gpu-target dxbc` alone names the reason as an error; beside
other targets the entry simply has no DXBC payload, as with `ptx`. Such an
entry runs on Windows only on Vulkan (`BTRC_GPU_BACKEND=vulkan`). Fused `pointwise` and `element` stages get no
payload either; the front runs them unfused.

## 7. The driver

- `device_open` loads `d3d12.dll` and `dxgi.dll` with `LoadLibraryW`, picks the
  first hardware adapter that creates a feature level 11.0 device, and falls
  back to WARP (`IDXGIFactory4::EnumWarpAdapter`). In a VM with no GPU driver
  that is WARP.
- Buffers live in default, upload (`SHARED`) or readback (`READBACK`) heaps.
  Uploads go through a per-batch upload ring; reads go through a readback
  buffer and the fence.
- A batch records one direct command list. The driver tracks each resource's
  state and inserts transition and UAV barriers from the commands' accesses
  (`gpu-native.md` section 5.4).
- Fences are `ID3D12Fence` values waited on with an event and a deadline.
- Surfaces:
  - `BTRC_GPU_SURFACE_WIN32` (`HINSTANCE`, `HWND`): a flip-model swap chain
    from `CreateSwapChainForHwnd`.
  - `BTRC_GPU_SURFACE_COMPOSITION` (`BtrcGpuCompositionTarget*`, NULL): a swap
    chain from `CreateSwapChainForComposition`, handed to the toolkit through
    the target's `attach` callback, which sets it as the content of its
    DirectComposition visual or WinUI `SwapChainPanel`. The callback runs on
    the UI thread from `surface_configure` and after every recreation, and
    with NULL from `surface_destroy`.

## 8. Tests

- `tests/harness/dxbc.py` decodes a container independently of the emitter:
  the hash (MD5 compression checked against `hashlib`), chunk table,
  signatures, every instruction length and operand, declarations before code,
  declared registers and resources, region nesting, and a disassembly in
  `fxc` syntax.
- `tests/unit/python/test_gpu_dxbc_emitter.py` runs it on every corpus entry
  and on the fixtures of the SPIR-V tests, and checks that both compilers
  produce the same words.
- In the Windows VM, `tests/native/gpu/d3d12/` runs the kernel fixtures on
  WARP and compares the results with the Vulkan run on lavapipe.
