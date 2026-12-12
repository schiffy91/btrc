# Native GPU: frozen interfaces for Checkpoint 3

Status: **implemented specification (amendments A1 to A6 folded; Slices 3A through 3F complete in source)**.
Slices 3A to 3F landed on `main` against this specification and amendments A1 to A6, which are now folded into the sections and "Decisions" table below. Slice 3F-b removed `wgpu-native`, `src/stdlib/GPU/Wgpu/`, `WebGPU.btrc`, and `WebGPUCompat.c` in `6db468f23`, leaving `WgslEmitter` behind `--gpu-target wgsl`. Remaining hardware qualification and E40 presented-frame trials are tracked in `PLAN.md`.

Three files committed with this document are normative where they overlap it,
because they are the declarations the slices compile against:

- `src/runtime/gpu/btrc_gpu_driver.h`: the driver ABI (section 5).
- `src/compiler/python/ir/nodes.py`, the `IRGpu*` records (section 3).
- `src/compiler/btrc/ir/Model.btrc`, the same records in btrc spelling.

`grammar.ebnf` and `ast.asdl` carry the productions of section 2 (including `@specialize` from A6) in both parsers.

## 1. Shape of the system

```text
@gpu(compute) / @gpu(vertex) / @gpu(pixel) functions, value structs, pure helpers
        |  Stage 3: GpuAnalyzer (legality over the call graph, GpuStructLayout)
        |  Stage 4: GpuLowerer -> IRGpuModule (one per translation unit)
        |  Stage 5: IROptimizer drops entries no typed call or pipeline names
        |  Stage 6: CEmitter writes one BtrcGpuShaderDescriptor per entry and asks
        |           GpuShaderEmitters for its payloads:
        |             WgslEmitter | MslEmitter | SpirvEmitter | PtxEmitter
        v
generated C: static descriptors + payloads, typed argument packs (BtrcGpuArguments)
        |
Library.GPU (btrc): GPUDevice, GPUBuffer<T>, GPUCommandBatch, GPURenderPass, ...
        |  binds only the btrc_gpu_* front functions
front: src/runtime/gpu/btrc_gpu.c  (validation, backend choice, pipeline cache)
        |  BtrcGpuDriver table
Metal (GPU/Metal) | Vulkan (GPU/Vulkan) | CUDA (GPU/Cuda)
```

Generated C calls no GPU function. It only defines data: descriptors,
payloads and argument packs. Every call into the driver is made by
`Library.GPU`, so a program that declares entry points and never imports
`Library.GPU` links nothing.

## 2. Language surface

### 2.1 Grammar (`src/language/grammar.ebnf`)

The annotation table becomes:

```ebnf
  @annotations {
    gpu           -- followed by a stage word: a GPU entry point
    realtime      -- requires a transitively realtime-safe function body
    position      -- struct field: clip-space position out of a vertex stage,
                  --   pixel-centre coordinate into a pixel stage
    flat          -- struct field: passed to the pixel stage without interpolation
    vertex_input  -- vertex entry parameter: read from a vertex buffer
  }
```

The lexer emits `AT_GPU`, `AT_REALTIME`, `AT_POSITION`, `AT_FLAT` and
`AT_VERTEX_INPUT`. `vertex_input` keeps its underscore: the spelling is the
plan's locked contract.

New and changed productions:

```ebnf
  gpu_annotation = "@gpu" "(" gpu_stage ")" ;

  gpu_stage   = "compute" [ "," "workgroup" "=" "[" expr { "," expr } "]" ]
              | "vertex"
              | "pixel"
              | "stage"
                (* compute, vertex, pixel, stage, workgroup and instance are
                   contextual words: IDENT tokens with these spellings, read
                   as stage words only here. They are not keywords.
                   "workgroup" is only allowed for the "compute" stage, with
                   one to three extents, each an integer constant expression. *) ;

  member_body = [ "abstract" ] [ "override" ] [ gpu_annotation ] [ "@realtime" ]
                [ "keep" ] method_or_field_or_property ;

  function_decl = [ gpu_annotation ] [ "keep" ] type_expr IDENT
                  ( "(" param_list ")" block | "(" prototype_param_list ")" ";" ) ;

  param_annotation = "@vertex_input" [ "(" "instance" ")" ] ;
                (* Prefix of one parameter in param_list, before "keep" and
                   the type. *)

  field_annotation = "@position" | "@flat" ;

  struct_member = { field_annotation } type_expr struct_declarator
                  { "," { "*" } struct_declarator } ";"
                | record_keyword "{" { struct_member } "}" ";"
                | type_expr ":" expr ";" ;

  struct_decl = record_keyword [ IDENT ] "{" { struct_member } "}" [ ";" ]
              | record_keyword IDENT ";"
                (* The ";" after a record body is optional. After "}" the
                   parser reads a declarator list, as today, only when the
                   next tokens are { "*" } IDENT followed by one of
                   ";" "," "=" "[" "(", or are "(" "*". Otherwise the
                   declaration ends at "}" and a following ";" is consumed. *) ;

  generic_args = "<" generic_arg { "," generic_arg } ">" ;
  generic_arg  = type_expr | INT_LITERAL
                (* An integer argument is accepted syntactically everywhere
                   and semantically only as the N of SharedMemory<T, N>. *) ;
```

`@gpu` with no stage word, or with any other word, is the parse error D01 of
section 2.12. `struct Foo x;`, `struct Foo { ... };` and every other C form keep
parsing exactly as today.

### 2.2 AST (`src/language/ast.asdl`)

```asdl
    -- kind is "compute", "vertex" or "pixel". workgroup holds the one to
    -- three extents of `@gpu(compute, workgroup = [...])`, empty otherwise.
    gpu_stage = GpuStage(string kind, expr* workgroup)
                attributes(int line, int col)

    decl = ...
         | FunctionDecl(type_expr return_type, identifier name,
                        param* params, block? body, gpu_stage? gpu,
                        bool is_realtime,
                        bool keep_return, int name_line, int name_col)

    class_member = ...
                 | MethodDecl(string access, type_expr return_type,
                              identifier name, bool is_constructor,
                              identifier* generic_params,
                              param* params,
                              block? body, gpu_stage? gpu, bool is_realtime,
                              bool is_abstract, bool is_override,
                              bool keep_return, int name_line, int name_col)

    -- vertex_input is "" (not annotated), "vertex" or "instance".
    param = Param(type_expr type, identifier name, expr? default,
                   bool keep, string vertex_input, int name_line, int name_col)
            attributes(int line, int col)

    field_def    = FieldDef(type_expr type, identifier name, expr? value,
                            bool is_position, bool is_flat)
                 | AnonymousMember(bool is_union, field_def* fields)
```

`bool is_gpu` is removed from `FunctionDecl` and `MethodDecl`; a declaration is
a GPU entry point exactly when `gpu` is present. An integer generic argument is
a `TypeExpr` whose `base` is the literal's decimal text and whose other fields
are defaults; no new node. `AstCanonicalRenderer` in both compilers prints the
new fields (the generator check requires it).

### 2.3 Built-in value types

These names are always in scope, need no import, and cannot be redeclared.
They are ordinary value types on the CPU too. Their C definitions live in
`src/runtime/core/btrc_rt.h` (owned by 3A) and fix the layout every backend
must reproduce.

| btrc type | C definition | size | align | components |
| --- | --- | --- | --- | --- |
| `Float2` | `typedef struct btrc_Float2 { _Alignas(8) float x; float y; } btrc_Float2;` | 8 | 8 | x y |
| `Float3` | `typedef struct btrc_Float3 { _Alignas(16) float x; float y; float z; } btrc_Float3;` | 16 | 16 | x y z |
| `Float4` | `typedef struct btrc_Float4 { _Alignas(16) float x; float y; float z; float w; } btrc_Float4;` | 16 | 16 | x y z w |
| `Int2` `Int3` `Int4` | as above with `int32_t`, names `btrc_Int2`.. | 8, 16, 16 | 8, 16, 16 | as above |
| `UInt2` `UInt3` `UInt4` | as above with `uint32_t`, names `btrc_UInt2`.. | 8, 16, 16 | 8, 16, 16 | as above |
| `Matrix3x3` | `typedef struct btrc_Matrix3x3 { btrc_Float3 columns[3]; } btrc_Matrix3x3;` | 48 | 16 | 3 `Float3` columns |
| `Matrix4x4` | `typedef struct btrc_Matrix4x4 { btrc_Float4 columns[4]; } btrc_Matrix4x4;` | 64 | 16 | 4 `Float4` columns |
| `Float16` | `typedef struct btrc_Float16 { uint16_t bits; } btrc_Float16;` | 2 | 2 | IEEE 754 binary16 |
| `BFloat16` | `typedef struct btrc_BFloat16 { uint16_t bits; } btrc_BFloat16;` | 2 | 2 | the high 16 bits of a binary32 |

A three-component vector occupies 16 bytes. Its fourth word is padding whose
value is unspecified; no member that follows it is packed into that word. This
is the native layout of MSL `float3` and of Apple `simd_float3`, it satisfies
std430, and WGSL reproduces it with `@size(16)`.

GPU scalar types, with their C twin and layout:

| btrc type | C type | size | align | feature needed |
| --- | --- | --- | --- | --- |
| `bool` | `bool` | 1 | 1 | `STORAGE_8BIT` when stored in a buffer or struct |
| `unsigned char`, `byte` | `unsigned char` | 1 | 1 | `STORAGE_8BIT` |
| `int` | `int` | 4 | 4 | none |
| `uint`, `unsigned int` | `unsigned int` | 4 | 4 | none |
| `float` | `float` | 4 | 4 | none |
| `int64_t` | `int64_t` | 8 | 8 | `INT64` |
| `uint64_t` | `uint64_t` | 8 | 8 | `INT64` |
| `Float16` | `btrc_Float16` | 2 | 2 | `FLOAT16`, `STORAGE_16BIT` |
| `BFloat16` | `btrc_BFloat16` | 2 | 2 | `BFLOAT16`, `STORAGE_16BIT` |

`double`, `long`, `short`, `char`, `string`, pointers, classes, collections,
tuples, nullable types and function types are not GPU types.

**Constructors** (expressions; `T` is the component type, `n` the width):

| Form | Meaning |
| --- | --- |
| `Float3(x, y, z)` | one scalar per component; same for every vector type |
| `Float3(s)` | every component set to `s` |
| `Float3(Float2 xy, z)`, `Float4(Float3 xyz, w)`, `Float4(Float2 xy, Float2 zw)`, `Float4(Float2 xy, z, w)` | concatenation; the listed forms only |
| `Float3(Int3 v)`, `Int3(Float3 v)`, `UInt3(Int3 v)` and every other same-width pair | component-wise conversion, truncating toward zero like a C cast |
| `Matrix4x4(Float4 c0, Float4 c1, Float4 c2, Float4 c3)`, `Matrix3x3(Float3 c0, Float3 c1, Float3 c2)` | from columns |
| `Matrix4x4(s)`, `Matrix3x3(s)` | `s` on the diagonal, zero elsewhere |
| `Matrix3x3(Matrix4x4 m)` | the upper-left 3x3 |
| `Float16(float v)`, `BFloat16(float v)` | round to nearest, ties to even |

A brace initializer `{...}` initializes a vector or matrix as the C struct it
is. A declaration without an initializer leaves a value type indeterminate, as
in C.

**Members**

- Components `x y z w` are readable and assignable. `r g b a` are aliases of
  `x y z w` in that order.
- A swizzle of two to four letters, all from `xyzw` or all from `rgba`, is a
  read-only expression of the vector type with that width and the same
  component type: `v.xy`, `c.bgr`, `v.xxzz`. A swizzle is not assignable.
- `v[i]` reads or writes component `i` (`int` or `uint`). On a matrix `m[c]` is
  column `c` and `m[c][r]` one element. Indexing follows section 2.9.

**Operators**

| Operands | Operators | Result |
| --- | --- | --- |
| vector, vector (same type) | `+ - * /` | component-wise, same type |
| vector, scalar and scalar, vector (scalar of the component type) | `+ - * /` | scalar applied to every component |
| integer vectors, as the two rows above | `% & \| ^ << >>` | component-wise |
| vector | unary `-`; `~` on integer vectors | component-wise |
| vector, vector | `==` `!=` | `bool`: all components equal, or any differs |
| matrix, matrix (same type) | `+ -` | component-wise |
| matrix, matrix (same type) | `*` | linear-algebra product |
| `MatrixNxN`, `FloatN` | `*` | matrix times column vector |
| `FloatN`, `MatrixNxN` | `*` | row vector times matrix |
| matrix, `float` and `float`, matrix | `*` | scaled matrix |
| any of the above | `+= -= *= /=` and, for integer vectors, `%= &= \|= ^= <<= >>=` | as the binary form |

No other operator applies. In particular `<`, `<=`, `>`, `>=`, `&&`, `||` and
`!` do not accept vectors, and there is no implicit conversion between vector
types or from `int` to `float` components: `Float2(1, 2)` converts its integer
arguments like a C initializer, `v * 2` on a `Float3` is error D21.

**`Float16` and `BFloat16` are storage types.** A value of either type converts
implicitly to `float` wherever it is read in an expression, and a `float`
converts implicitly (round to nearest even) where one is stored. No arithmetic
is performed in 16 bits, on the CPU or on a GPU. `Float16`/`BFloat16` are
legal as buffer elements, struct fields, array elements, locals and
parameters.

### 2.4 Built-in functions

Callable from GPU functions and from CPU code. `F` is `float`, `Float2`,
`Float3` or `Float4` (applied per component); `I` is `int`, `uint` or an
integer vector; `N` is `F` or `I`.

| Signature | Notes |
| --- | --- |
| `N abs(N)`, `N min(N, N)`, `N max(N, N)`, `N clamp(N value, N low, N high)`, `N sign(N)` | `sign` is not defined for unsigned types |
| `F floor(F)`, `F ceil(F)`, `F round(F)`, `F trunc(F)`, `F fract(F)` | `round` rounds half away from zero, as C `roundf` |
| `F sqrt(F)`, `F inverseSqrt(F)`, `F exp(F)`, `F exp2(F)`, `F log(F)`, `F log2(F)`, `F pow(F, F)` | |
| `F sin(F)`, `F cos(F)`, `F tan(F)`, `F asin(F)`, `F acos(F)`, `F atan(F)`, `F atan2(F y, F x)`, `F sinh(F)`, `F cosh(F)`, `F tanh(F)` | |
| `F saturate(F)`, `F mix(F a, F b, F t)`, `F mix(F a, F b, float t)`, `F step(F edge, F x)`, `F smoothstep(F low, F high, F x)`, `F fma(F a, F b, F c)` | `mix` is `a + (b - a) * t` |
| `float dot(F, F)`, `Float3 cross(Float3, Float3)`, `float length(F)`, `float distance(F, F)`, `F normalize(F)`, `F reflect(F incident, F normal)` | |
| `bool isNan(float)`, `bool isInf(float)` | |
| `float uintBitsToFloat(uint)`, `uint floatBitsToUint(float)` | Require the declared 32-bit scalar type. CPU calls copy its bytes. Shaders emit the target’s bit reinterpretation instruction. |
| `I countOneBits(I)`, `I reverseBits(I)` | |
| `Matrix transpose(Matrix)`, `float determinant(Matrix)` | both matrix types |
| `void workgroupBarrier()` | compute entries only (D30) |
| `void discardPixel()` | pixel entries and their helpers only (D31) |

A shader that carries arbitrary words through a floating-point value inherits its target’s floating-point rules. In WGSL, an implementation may flush a subnormal bitcast result to zero, disregard the sign of zero, or produce an indeterminate result for a nonfinite runtime value. [WGSL floating-point evaluation](https://www.w3.org/TR/WGSL/#floating-point-evaluation)

Resolution. When a call's name is in this table, no declaration of that name
is visible (ordinary scope and import rules), and the arguments match a row,
the call is the built-in. A visible source or hosted C declaration wins, as
today. Inside a GPU compilation (section 2.9) the built-in wins over a hosted C
declaration of the same name (`abs`, `sqrt`, `pow`, `floor`, `sin`, ...) when
the arguments match a row; a user-defined function of that name still wins and
is compiled as a helper. CPU implementations are runtime helpers
`__btrc_gpu_<name>_<type>` in `src/runtime/core/gpu.c`, listed in the runtime
manifest.

The table, the value types of 2.3, the resource types of 2.7 and the texture
formats are one shared spec, `src/language/gpu.toml` (3A creates it), rendered
into `src/compiler/python/gpu/generated.py` and
`src/compiler/btrc/generated/gpu/Tables.btrc` by a new
`src/compiler/codegen/gpu.py`. Each row carries the btrc name, the signature
rows, and each backend's spelling (WGSL name, MSL name, GLSL.std.450 or core
SPIR-V opcode, PTX strategy), so no emitter owns a hand-written built-in table.

### 2.5 Structs

- `struct Foo { ... }` declares a value type named `Foo`; `Foo` and
  `struct Foo` are the same type (already true today). The closing `;` is
  optional (2.1).
- A struct is **GPU-legal** when every field is a GPU scalar, a built-in vector
  or matrix, a fixed array `T name[N]` (`N` a positive integer constant, one
  extent) of a GPU-legal type, or a GPU-legal struct. Unions, anonymous
  members, bit-fields, flexible array members, function pointers and
  `#pragma pack` make a struct not GPU-legal. Legality is a property of the
  declaration alone.
- A struct **crosses the GPU boundary** when it is the type (or the element or
  field type, transitively) of an entry parameter, of a `ReadBuffer`,
  `ReadWriteBuffer`, `SharedMemory` or `GPUBuffer` argument, of an entry's
  return value, or of a local or helper parameter in the GPU call graph. Such
  a struct must be GPU-legal (D10 to D12).
- A struct that never crosses the boundary keeps every C feature it has today.
- `@position` and `@flat` are legal only on fields of a struct, and are checked
  when the struct is used as a stage interface (2.8).

### 2.6 Layout rule and the C checks

The canonical GPU layout of a type **is the C11 layout of its C twin**, with the
C definitions of 2.3. There is no second rule, no reordering and no GPU-only
padding:

- scalar and built-in types: the size and alignment in the tables of 2.3;
- array `T[N]`: alignment of `T`, stride `sizeof(T)`, size `N * sizeof(T)`;
- struct: fields in declaration order, each at the next offset that is a
  multiple of its alignment; alignment is the largest field alignment; size is
  rounded up to the alignment.

`GpuStructLayout` (Stage 3, in `analyzer/gpu.py` and `analyzer/GPU.btrc`)
computes `(size, align, offset per field)` once per struct with that rule. The
result is stored on `AnalyzedProgram` and copied into `IRGpuStruct`. For every
struct that crosses the boundary and is defined in the unit being emitted, the
C emitter writes, directly after the struct definition:

```c
_Static_assert(sizeof(StrokeSettings) == 40, "btrc GPU layout: StrokeSettings size");
_Static_assert(_Alignof(StrokeSettings) == 8, "btrc GPU layout: StrokeSettings alignment");
_Static_assert(offsetof(StrokeSettings, radius) == 0, "btrc GPU layout: StrokeSettings.radius offset");
_Static_assert(offsetof(StrokeSettings, startPoint) == 8, "btrc GPU layout: StrokeSettings.startPoint offset");
/* one offsetof line per field, in declaration order */
```

The unit includes `<stddef.h>` for `offsetof`. The same three kinds of line are
written for each compiler-made uniform block (2.8). The checks are structured
IR (`IRStaticAssert` records added by 3A to the C IR), not emitted text.

Each emitter must reproduce the offsets in `IRGpuStruct` exactly; section 4.4
says how each one does it.

### 2.7 Resource and context types

All of these are built-in names, legal only as parameter types of entry points
(D15). They have no CPU representation and cannot be constructed, stored,
returned, or passed to a helper.

**Buffers**

| Type | Members | Access |
| --- | --- | --- |
| `ReadBuffer<T>` | `T operator[](int)` read; `int length` | read; legal in all three stages |
| `ReadWriteBuffer<T>` | `operator[]` read and write, including compound assignment; `int length` | read and write; compute only (D16) |

`T` is a GPU scalar, a built-in vector or matrix, a GPU-legal struct, or
`Atomic<int>` / `Atomic<uint>` (in `ReadWriteBuffer` only). A field of a struct
element is read and written in place: `particles[i].velocity.x = 0.0f`.
`length` is the bound element count.

**Atomics.** `Atomic<int>` and `Atomic<uint>` are the existing CPU types. As a
buffer or shared-memory element they offer `load()`, `store(v)`,
`exchange(v)`, `fetchAdd(v)`, `fetchSub(v)`, `fetchAnd(v)`, `fetchOr(v)`,
`fetchXor(v)`, `fetchMin(v)` and `fetchMax(v)`; each `fetch*` returns the
previous value. `compareExchangeStrong` is not available on the GPU (D32). The
element's layout is that of its `int` or `uint`, so a `GPUBuffer<uint>` binds a `ReadWriteBuffer<Atomic<uint>>` parameter.

**Textures.** Coordinates are `int` texels with the origin at the top-left
texel; `uv` coordinates are normalized with `(0, 0)` at the top-left corner of
the top-left texel. `C` is the texel type argument: `Float4` (the default when
the type is written without an argument), `Int4` or `UInt4`.

| Type | Members | Stages |
| --- | --- | --- |
| `ReadTexture2D`, `ReadTexture2D<C>` | `C load(int column, int row)`; `int width`; `int height` | all |
| `WriteTexture2D`, `WriteTexture2D<Format>` | `void store(int column, int row, Float4 value)`; `int width`; `int height` | compute |
| `SampledTexture2D` | `Float4 sample(Float2 uv)`; `Float4 sampleLevel(Float2 uv, float level)`; `Float4 load(int column, int row)`; `int width`; `int height` | all; `sample` is pixel-only (D17) |
| `Texture2DArray` | `Float4 sample(Float2 uv, int layer)`; `Float4 sampleLevel(Float2 uv, int layer, float level)`; `Float4 load(int column, int row, int layer)`; `int width`; `int height`; `int layers` | all; `sample` is pixel-only |
| `Texture3D` | `Float4 sample(Float3 uvw)`; `Float4 sampleLevel(Float3 uvw, float level)`; `Float4 load(int column, int row, int slice)`; `int width`; `int height`; `int depth` | all; `sample` is pixel-only |
| `Sampler` | none; passed to `ReadTexture2D.sample(Sampler sampler, Float2 uv)` and `sampleLevel(Sampler sampler, Float2 uv, float level)`, which exist only in this form | all |

`SampledTexture2D`, `Texture2DArray` and `Texture3D` carry their own sampler:
the one the bound CPU texture was created with. `Format` is one of the
built-in format names `R8Unorm`, `Rg8Unorm`, `Rgba8Unorm`, `Bgra8Unorm`,
`Rgb10a2Unorm`, `R16UInt`, `R16Float`, `Rg16Float`, `Rgba16Float`, `R32UInt`,
`R32SInt`, `R32Float`, `Rg32Float`, `Rgba32Float`. They are meaningful only as
that type argument. A `WriteTexture2D` without one accepts any storage format
and requires `FORMATLESS_STORAGE`; the WGSL target rejects it (D33). A load
outside the texture returns zero and a store outside it is discarded.

**Workgroup memory.** `SharedMemory<T, N>` is an array of `N` elements shared
by the invocations of one workgroup, with `operator[]` read and write and
`int length`. `T` is a GPU scalar, vector, matrix, GPU-legal struct or
`Atomic`. Compute entries only (D30). Its contents are indeterminate when a
workgroup starts.

**Context types.** Exactly one, as the first parameter.

| Type | Members (all read-only `int` unless noted) | Entry | Dispatch |
| --- | --- | --- | --- |
| `ElementIndex` | `index` (0 .. count-1), `count` | compute | `dispatch(kernel, count, ...)`; default workgroup `[64]` |
| `PixelCoordinate` | `column`, `row`, `width`, `height`, `float normalizedX` = `(column + 0.5) / width`, `float normalizedY` = `(row + 0.5) / height` | compute | `dispatch2D(kernel, width, height, ...)`; default workgroup `[8, 8]` |
| `WorkgroupPosition` | `Int3 globalIndex`, `Int3 localIndex`, `Int3 groupIndex`, `Int3 groupSize`, `Int3 groupCount` | compute | `dispatchGroups(kernel, x, y, z, ...)`; `workgroup = [...]` is required (D05) |
| `VertexContext` | `vertexIndex`, `instanceIndex` | vertex | draws |

For `ElementIndex` and `PixelCoordinate` the compiler guards the body: an
invocation whose index lies outside the dispatched extent returns before the
first statement, so a count that is not a multiple of the workgroup size is
safe.

### 2.8 Entry points

An entry point is a free function or a `class` (static) method with a body
(D06). It is not generic, not `keep`, not `@realtime`, takes no default
arguments, and is never called like a function (D07): it is named in a typed
GPU call (2.10).

| Stage | Parameters, in order | Return type |
| --- | --- | --- |
| `@gpu(compute)` | one compute context type; then any mix of uniform, buffer, texture, sampler and `SharedMemory` parameters | `void` |
| `@gpu(vertex)` | optional `VertexContext`; then zero or more `@vertex_input` struct parameters; then uniform, `ReadBuffer`, texture and sampler parameters | a struct with exactly one `@position Float4` field: the **interface struct** |
| `@gpu(pixel)` | the interface struct; then uniform, `ReadBuffer`, texture and sampler parameters | `Float4`, or a struct of one to eight `Float4`, `Int4` or `UInt4` fields (one color target each, in order) |

**Uniforms.** Every parameter whose type is a GPU scalar, a built-in vector or
matrix, or a GPU-legal struct is a uniform. It is read-only in the body
(D18). The compiler gathers an entry's uniforms into one **uniform block**, a
compiler-made struct (`<E>__GpuUniforms` in C, where `E` is the entry's
descriptor name of section 4.3):

1. compute entries only: `uint btrc_dispatch[4]` (the dispatch header: extents
   x, y, z, then zero), written by the driver front;
2. one `uint btrc_length_<name>` for each buffer parameter whose `length` the
   body reads or whose indices the compiler guards, in parameter order,
   written by the driver front from the bound size;
3. one field per uniform parameter, in parameter order, with the parameter's
   name and type. A `bool` parameter is stored as `uint` (0 or 1).

The block is laid out by 2.6, then its size is rounded up to 16. The caller
passes uniform arguments by value at the call; there is no uniform buffer
object in the language or in `Library.GPU`.

**Binding slots.** Per entry, numbered from 0 in this order: the uniform block
(when the entry has one), then each resource parameter in order. A buffer,
`ReadTexture2D`, `WriteTexture2D` or `Sampler` takes one slot. A
`SampledTexture2D`, `Texture2DArray` or `Texture3D` takes two: the texture, then
its sampler. An entry may use at most 16 slots (D19). `SharedMemory` and
context parameters take none.

**Stage interface.** The fields of the interface struct other than the
`@position` field are varyings, at locations 0, 1, ... in field order. A
varying is a `float`, `int`, `uint` or built-in vector; integer varyings must be
`@flat` (D22). In the pixel stage the `@position` field holds the pixel-centre
coordinate: x and y in pixels from the top-left corner, z the depth in
`[0, 1]`. A pipeline pairs a vertex entry with a pixel entry whose first
parameter has the vertex entry's return type (D23).

**Vertex input.** A `@vertex_input` parameter is a GPU-legal struct whose
fields are `float`, `int`, `uint` or built-in vectors (D24). Its fields are
attributes, at locations numbered across all such parameters in order. Each
parameter is one vertex buffer, numbered from 0 in parameter order, whose
element is the struct (stride `sizeof`); `@vertex_input(instance)` advances it
per instance. At most 8 vertex buffers and 16 attributes.

**Conventions every backend presents to source code.** Clip space has x right,
y up, z in `[0, 1]`. Framebuffer and texture coordinates have their origin at
the top-left. Counter-clockwise triangles in that clip space are front-facing
by default. Section 4.4 assigns the work of making each backend agree.

An entry parameter of scalar or plain enum type can be marked `@specialize`.
The call keeps the same argument order. Each stage numbers these read-only
parameters from zero in declaration order and carries their scalar types in
the shader descriptor. Dispatch and draw pack their bits separately from
uniforms. See [GPU IR and backends](../compiler/gpu-ir-and-backends.md).

### 2.9 GPU compilation of a function body

The **GPU call graph** of an entry is the entry plus every function reachable
from it through direct calls. Membership needs no annotation. Each member is
validated and lowered for the GPU from its analyzed AST; its CPU compilation is
unchanged and independent. A function exported from a package keeps its AST in
the package archive when it is **GPU-eligible** (its signature uses only GPU
value types and its body passes the checks below), exactly as a generic's body
is kept, so a downstream entry can reach it.

Inside a GPU compilation:

1. **No `double`.** An unsuffixed floating literal is a `float`. An expression
   the CPU types as `double` only because of such a literal is typed `float`. A
   declared `double` (local, parameter, field, return, cast) is error D13. CPU
   and GPU results of one helper may therefore differ by rounding; tests
   compare with a tolerance.
2. **Allowed statements:** block, local declaration (GPU types, fixed arrays),
   expression statement (assignment, compound assignment, `++`/`--`, call),
   `if`/`else`, `while`, `do`/`while`, C `for`, `switch` on `int` or `uint`
   without fallthrough, `break`, `continue`, `return`. Everything else is
   D14: `goto`, labels, `for`-`in`, `try`/`catch`/`throw`, `delete`, `keep`,
   `release`, `spawn`, lambdas.
3. **Allowed expressions:** literals of GPU types, locals, parameters, `const`
   globals with a constant initializer of a GPU type, operators on GPU types,
   the ternary, casts between GPU scalars, constructors of 2.3, field,
   component, swizzle and index access, calls to built-ins, calls to other
   functions of the GPU call graph, and resource members. No `self`, no
   method call on a class, no string, no `sizeof` of a non-GPU type, no
   address-of or dereference.
4. **Helpers** take and return GPU value types only, by value. Recursion,
   direct or mutual, is D08. A helper may not take a resource or context
   parameter (D15).
5. **Indexing.** An index is `int` or `uint`. A read outside a buffer,
   `SharedMemory`, fixed array or vector yields zero; a write outside is
   discarded. Stage 4 lowers that as an explicit guard, except where the index
   is `ElementIndex.index` (the dispatch then checks, at run time on the CPU,
   that `count` does not exceed the buffer's length, and throws if it does) and
   where the index is a constant inside a fixed extent. `--gpu-unchecked`
   removes the lowered guards; out-of-range access is then undefined.
6. **Integer arithmetic** wraps. `x / 0` and `x % 0` yield 0, and
   `INT_MIN / -1` yields `INT_MIN`; Stage 4 lowers a guard unless the divisor
   is a non-zero constant. A shift count is taken modulo 32 (64 for 64-bit
   operands).
7. **`&&`, `||` and `?:`** evaluate lazily, as in C. Stage 4 lowers them to
   structured `if` regions when an operand has a side effect or a guarded
   access, and to `and`/`or`/`select` otherwise.

There is no CPU fallback for an entry point and no implicit dispatch. An
entry's body is never compiled to C.

### 2.10 Typed GPU calls

Three built-in types name entry points in expressions:

| Type | A value of it is | C lowering |
| --- | --- | --- |
| `GPUComputeShader` | the name of a `@gpu(compute)` entry | `const BtrcGpuShaderDescriptor*` |
| `GPUVertexShader` | the name of a `@gpu(vertex)` entry | `const BtrcGpuShaderDescriptor*` |
| `GPUPixelShader` | the name of a `@gpu(pixel)` entry | `const BtrcGpuShaderDescriptor*` |

An entry's name is an expression of the matching type and nothing else; it
converts to no other type. A value of these types can be passed, stored and
compared, but a typed call needs the name itself (below).

`GPUArguments` is a fourth built-in type, lowered to `BtrcGpuArguments` by
value. Source code cannot construct it. A **typed GPU call** is a call to a
function or method whose last declared parameter has type `GPUArguments`. At
such a call the arguments after the declared ones are the **binding
arguments**, and the compiler checks and packs them:

- **Compute form.** The callee declares a `GPUComputeShader` parameter. The
  argument for it must be an entry's name (D25). The binding arguments are
  matched, in order, against that entry's uniform and resource parameters.
- **Render form.** The callee declares a `GPURenderPipeline` parameter. The
  argument's static type must be `GPURenderPipeline<V, P>` (below; D26). The
  binding arguments are matched against V's uniform and resource parameters in
  order, then P's, skipping a P parameter whose name already occurred in V; the
  two must then have the same type (D27), and the one argument binds to both
  stages.

Matching rules, per parameter:

| Entry parameter | Argument must be |
| --- | --- |
| uniform of type `T` | an expression assignable to `T` |
| `ReadBuffer<T>`, `ReadWriteBuffer<T>` | a `GPUBuffer<T>` with the identical `T`, checked here; or an expression of type `IGPUBuffer` (an erased buffer, as `Library.ML.Tensor` holds), whose `elementSize()` the dispatch compares with the size of `T` at run time and throws on a mismatch |
| `ReadTexture2D<C>`, `WriteTexture2D`, `SampledTexture2D` | a `GPUTexture2D` |
| `Texture2DArray` | a `GPUTexture2DArray` |
| `Texture3D` | a `GPUTexture3D` |
| `Sampler` | a `GPUSampler` |

Too few, too many or mistyped binding arguments are D28. `SharedMemory`,
context and `@vertex_input` parameters take no argument. The same buffer passed
to a `ReadWriteBuffer` parameter and to any other parameter of one call is D29
when the two arguments are the same local or field; aliasing the compiler
cannot see is checked by the driver front at run time.

The pack is built on the caller's stack: one uniform block image per stage
(the uniform arguments stored into the stage's uniform block struct), and one
`BtrcGpuBoundResource` per resource parameter, whose handle comes from calling
the argument's `driverBuffer()`, `driverTexture()` or `driverSampler()` method
(section 6). Those three method names are part of the compiler contract.

**`GPURenderPipeline<V, P>`.** `GPURenderPipeline` is an ordinary class in
`Library.GPU`. The compiler accepts two arguments on it, the names of a vertex
and a pixel entry, as a **shader refinement**: `GPURenderPipeline<placeCorner,
colorPixel>`. Refinement is checked (D23) and then erased: every refinement
lowers to the one C type of the class. A refined type converts to the plain
type and to an identical refinement only. A call whose declared return type is
`GPURenderPipeline` and that passes a `GPUVertexShader` and a `GPUPixelShader`
argument by name has the refined static type, so
`var pipeline = GPURenderPipeline.create(device, placeCorner, colorPixel, state);`
is fully typed, and fields and parameters spell the refinement out.

### 2.11 Existing bare `@gpu` programs

Bare `@gpu`, array parameters, array-returning kernels, `gpu_id()`, the
implicit synchronous dispatch at a call, the status buffer and the CPU fallback
are removed. 3A migrates `tests/corpus/gpu` and the unit fixtures by these
rules; `src/devex/migrate.py` gains the first three as a codemod (the fourth
needs judgment about buffer reuse and stays a hand port):

| Old | New |
| --- | --- |
| `@gpu void f(float[] a, float s)` | `@gpu(compute) void f(ElementIndex element, ReadWriteBuffer<float> a, float s)`; an array the body never writes becomes `ReadBuffer<float>` |
| `@gpu float[] f(float[] a)` with `return expr;` | `@gpu(compute) void f(ElementIndex element, ReadBuffer<float> a, ReadWriteBuffer<float> result)`; each `return expr;` becomes `result[element.index] = expr; return;` |
| `gpu_id()` | `element.index` |
| `float[] r = f(a);` | create `new GPUBuffer<float>(device, count)` objects, `write` the inputs, `batch.dispatch(f, count, a, result)`, `batch.submitAndWait()`, `result.toArray()` |

A program that only declares a kernel and never dispatches it (most of today's
corpus) migrates by the first three rows alone and still needs no GPU to run.

### 2.12 Diagnostics

Exact texts. `F` is the entry's name, `H` a helper's, `S` a struct, `P` a
parameter, `T` a type as written. Each is reported at the offending node. Both
compilers print them identically; the parity test of section 9 pins that.

| Id | Text |
| --- | --- |
| D01 | `'@gpu' requires a stage: write '@gpu(compute)', '@gpu(vertex)', '@gpu(pixel)' or '@gpu(stage)'` |
| D02 | `'@gpu(compute)' workgroup must have one to three positive integer constants` |
| D03 | `'@position' is only allowed on a struct field` (and the same sentence for `'@flat'`) |
| D04 | `'@vertex_input' is only allowed on a parameter of a '@gpu(vertex)' function` |
| D05 | `@gpu function 'F': a WorkgroupPosition kernel must state its size: '@gpu(compute, workgroup = [x, y, z])'` |
| D06 | `@gpu function 'F': an entry point must be a free function or a static method with a body` |
| D07 | `@gpu function 'F' cannot be called; dispatch it through GPUCommandBatch or draw it through GPURenderPass` |
| D08 | `@gpu function 'F': 'H' is recursive, and GPU code cannot recurse` |
| D09 | `@gpu function 'F': the first parameter of a compute entry must be ElementIndex, PixelCoordinate or WorkgroupPosition` (vertex: `a vertex entry must return a struct with one '@position Float4' field`; pixel: `the first parameter of a pixel entry must be the struct its vertex stage returns`, `a pixel entry must return Float4 or a struct of color targets`) |
| D10 | `struct 'S' crosses the GPU boundary but field 'S.f' has type 'T'; a GPU struct holds only bool, int, uint, float, Float16, BFloat16, 64-bit integers, vectors, matrices, fixed arrays and GPU structs` |
| D11 | `struct 'S' crosses the GPU boundary but is a union, is packed, or has an anonymous member, a bit-field or a flexible array member` |
| D12 | `struct 'S' crosses the GPU boundary but its array field 'S.f' has no constant extent` |
| D13 | `@gpu function 'F': 'double' is not a GPU type; use 'float'` (reported in the helper when the declaration is there: `function 'H', called from @gpu function 'F': ...`; the same prefix rule applies to D14, D20 and D21) |
| D14 | `@gpu function 'F': <construct> is not allowed in GPU code`, where `<construct>` is one of `goto`, `a labeled statement`, `for-in`, `try/catch`, `throw`, `delete`, `keep`, `release`, `spawn`, `a lambda`, `a string`, `a class value`, `a pointer`, `a nullable value`, `a tuple`, `a collection`, `sizeof`, `self`, `a method call`, `an indirect call`, `a switch case that falls through`, `a global variable` |
| D15 | `@gpu function 'F': 'T' is only allowed as a parameter of an entry point` (resource and context types anywhere else, including helper parameters) |
| D16 | `@gpu function 'F': parameter 'P' is a ReadWriteBuffer, which only a compute entry may take` (same sentence with `WriteTexture2D` and `SharedMemory`) |
| D17 | `@gpu function 'F': 'sample' needs screen-space derivatives and is only available in a pixel stage; use 'sampleLevel'` |
| D18 | `@gpu function 'F': parameter 'P' is a uniform and cannot be assigned` (same sentence for `ReadBuffer` elements: `parameter 'P' is a ReadBuffer and cannot be written`) |
| D19 | `@gpu function 'F' needs N binding slots; the limit is 16` |
| D20 | `@gpu function 'F': call to 'H' cannot be compiled for the GPU because <reason>`, where `<reason>` is `it has no body`, `it is a method of a class instance`, `it is generic`, `its package archive did not keep its body`, or `its signature uses the non-GPU type 'T'` |
| D21 | `@gpu function 'F': operator 'op' is not defined for 'T1' and 'T2'` |
| D22 | `struct 'S': varying 'S.f' has an integer type and must be '@flat'` |
| D23 | `vertex shader 'V' returns 'S1' but pixel shader 'P' takes 'S2'; a pipeline's stages must share one interface struct` |
| D24 | `@gpu function 'F': '@vertex_input' parameter 'P' must be a struct of float, int, uint and vector fields` |
| D25 | `the kernel of a typed GPU call must be the name of a '@gpu(compute)' function` |
| D26 | `the shaders of this pipeline are not known here; declare it as 'GPURenderPipeline<vertexFunction, pixelFunction>'` |
| D27 | `parameter 'P' has type 'T1' in vertex shader 'V' and 'T2' in pixel shader 'P2'; a parameter shared by both stages must have one type` |
| D28 | `'F' expects N GPU arguments (LIST), got M` and `GPU argument K of 'F' ('P') must be 'T1', got 'T2'`, where `LIST` is the parameter names separated by `, ` |
| D29 | `'X' is bound to ReadWriteBuffer 'P1' and to 'P2' of 'F' in one call` |
| D30 | `@gpu function 'F': workgroupBarrier and SharedMemory are only available in a compute entry` |
| D31 | `@gpu function 'F': discardPixel is only available in a pixel stage` |
| D32 | `@gpu function 'F': 'compareExchangeStrong' is not available on a GPU Atomic` |
| D33 | `--gpu-target wgsl: <reason>`, where `<reason>` is `WriteTexture2D parameter 'P' of 'F' must name its format`, `'F' stores the 1-byte type 'T' in a buffer or struct`, `'F' uses the 64-bit type 'T'`, or `'F' uses 'T'` for `Float16`/`BFloat16` |
| D34 | `--gpu-target ptx: 'F' is a vertex or pixel stage and CUDA runs compute only` (a warning-free skip when another target is also selected: the entry simply has no PTX payload) |
| D35 | `'T' is a built-in GPU type and cannot be redeclared` |

## 3. `IRGpuModule`

### 3.1 Records

The declarations are committed in `src/compiler/python/ir/nodes.py` and
`src/compiler/btrc/ir/Model.btrc` and are normative. The tables below pair the
two spellings. Python enums whose values are strings use the dump spelling as
the value; the btrc model uses integer enums (`IRGPU_*`) in the same order.

3A adds the owning field to each C IR module: `gpu_module: IRGpuModule | None`
on Python `IRModule` and `public IRGpuModule? gpuModule` on btrc `IRModule`. It
is not committed yet because the Python canonical renderer would print it into
every frozen `--emit-ir` fixture. `IRGpuKernel`, `IRGpuBuffer`,
`IRGpuShaderModule`, `IRGpuUniform`, `GpuDispatchNames` and
`IRModule.gpu_kernels` are deleted by 3A.

| Record | Python fields | btrc fields |
| --- | --- | --- |
| `IRGpuType` (immutable) | `kind: IRGpuTypeKind`, `scalar: IRGpuScalar \| None`, `rows: int`, `columns: int`, `element: IRGpuType \| None`, `length: int`, `struct_name: str` | `int kind`, `int scalar`, `int rows`, `int columns`, `IRGpuType? element`, `int length`, `string structName` |
| `IRGpuField` | `name`, `type: IRGpuType`, `offset`, `size`, `align` | `string name`, `IRGpuType type`, `int offset`, `int size`, `int align` |
| `IRGpuStruct` | `name`, `fields: list[IRGpuField]`, `size`, `align`, `c_name` | `string name`, `Vector<IRGpuField> fields`, `int size`, `int align`, `string cName` |
| `IRGpuResource` | `name`, `slot`, `kind: IRGpuResourceKind`, `access: IRGpuAccess`, `element: IRGpuType \| None`, `dimension`, `sample_type: IRGpuScalar \| None`, `format`, `element_indexed: bool` | `string name`, `int slot`, `int kind`, `int access`, `IRGpuType? element`, `int dimension`, `int sampleType`, `int format`, `bool elementIndexed` |
| `IRGpuSharedMemory` | `name`, `element: IRGpuType`, `length` | `string name`, `IRGpuType element`, `int length` |
| `IRGpuInterfaceField` | `name`, `type`, `role: IRGpuInterfaceRole`, `location`, `field_index`, `buffer`, `offset` | `string name`, `IRGpuType type`, `int role`, `int location`, `int fieldIndex`, `int buffer`, `int offset` |
| `IRGpuVertexBuffer` | `struct_name`, `stride`, `per_instance: bool` | `string structName`, `int stride`, `bool perInstance` |
| `IRGpuSlot` | `name`, `type` | `string name`, `IRGpuType type` |
| `IRGpuInstruction` | `op: IRGpuOp`, `result: int`, `type: IRGpuType \| None`, `operands: list[int]`, `index: int` (default -1), `text: str`, `labels: list[int]`, `line: int` | `int op`, `int result`, `IRGpuType? type`, `Vector<int> operands`, `int index`, `string text`, `Vector<int> labels`, `int line` |
| `IRGpuFunction` | `name`, `return_type`, `params: list[IRGpuSlot]`, `locals: list[IRGpuSlot]`, `instructions`, `value_count`, `label_count` | `string name`, `IRGpuType returnType`, `Vector<IRGpuSlot> params`, `Vector<IRGpuSlot> locals`, `Vector<IRGpuInstruction> instructions`, `int valueCount`, `int labelCount` |
| `IRGpuEntry` | `name`, `c_name`, `symbol`, `stage: IRGpuStage`, `function_index`, `functions: list[int]`, `structs: list[int]`, `uniform_struct: str`, `resources`, `shared`, `dispatch_shape: IRGpuDispatchShape \| None`, `workgroup_size: tuple[int, int, int]`, `inputs`, `outputs`, `vertex_buffers`, `interface_hash: int`, `required_features: int` | `string name`, `string cName`, `string symbol`, `int stage`, `int functionIndex`, `Vector<int> functions`, `Vector<int> structs`, `string uniformStruct`, `Vector<IRGpuResource> resources`, `Vector<IRGpuSharedMemory> shared`, `int dispatchShape`, `int workgroupX`, `int workgroupY`, `int workgroupZ`, `Vector<IRGpuInterfaceField> inputs`, `outputs`, `Vector<IRGpuVertexBuffer> vertexBuffers`, `unsigned long long interfaceHash`, `int requiredFeatures` |
| `IRGpuModule` | `structs: list[IRGpuStruct]`, `functions: list[IRGpuFunction]`, `entries: list[IRGpuEntry]` | `Vector<IRGpuStruct> structs`, `Vector<IRGpuFunction> functions`, `Vector<IRGpuEntry> entries` |

Type spellings (used by the dump and by this document):

| Kind | Spelling | Fields set |
| --- | --- | --- |
| void | `void` | none |
| scalar | `bool` `u8` `i32` `u32` `i64` `u64` `f32` `f16` `bf16` | `scalar` |
| vector | `f32x3`, `i32x2`, `u32x4` | `scalar`, `rows` (2 to 4) |
| matrix | `f32x3x3`, `f32x4x4` (columns then rows) | `scalar`, `columns`, `rows` |
| array | `[T;N]` | `element`, `length` |
| struct | `struct.Name` | `struct_name` |
| atomic | `atomic.i32`, `atomic.u32` | `scalar` |

How source names arrive in the IR:

- A uniform block is an `IRGpuStruct` named `<entry>_GpuUniforms` with
  `c_name` `<entry c name>__GpuUniforms`. Its compiler-made fields are named
  `btrc_dispatch` (`[u32;4]`) and `btrc_length_<parameter>` (`u32`).
- `IRGpuEntry.symbol` is `btrc_<mangled function name>`; `c_name` is
  `<mangled function name>__gpu`.
- Every name in the module is a legal identifier in WGSL, MSL and C, is not a
  reserved word of any of them (the reserved list is in `gpu.toml`), and is
  unique in its scope. Stage 4 appends `_` to a source name that would break
  that rule and never emits a name starting with `__`.
- An entry's function has no parameters for resources, uniforms or context.
  Its `params` are the stage inputs only: one struct per `@vertex_input`
  parameter for a vertex entry, the interface struct for a pixel entry, none
  for a compute entry.

### 3.2 Opcodes

"ref" is a value that denotes storage. Only `load`, `store`, the `ref.*`
opcodes and the `atomic.*` opcodes take one. Columns: R = defines a result,
whose type is `type`.

| Mnemonic | R | `operands` | `index` | `text` | `labels` |
| --- | --- | --- | --- | --- | --- |
| `const` | yes | | | canonical literal: `true`/`false`; decimal for `i32` `i64`; decimal with `u` for `u8` `u32` `u64`; C99 hexadecimal float (`0x1.8p+1`, `-0x0p+0`, `inf`, `-inf`, `nan`) for `f32`. Scalars only. | |
| `param` | yes | | parameter number | | |
| `input` | yes | | | `global_id`, `local_id`, `group_id` (`u32x3`); `vertex_index`, `instance_index` (`u32`) | |
| `ref.local` | ref | | local number | | |
| `ref.uniform` | ref | | field number in the uniform block | | |
| `ref.buffer` | ref | element index | resource slot | | |
| `ref.shared` | ref | element index | shared-memory number | | |
| `ref.field` | ref | ref | field number | | |
| `ref.index` | ref | ref, index | | | |
| `ref.component` | ref | ref | component 0 to 3 | | |
| `load` | yes | ref | | | |
| `store` | no | ref, value | | | |
| `neg` `not` `bitnot` | yes | value | | | |
| `add` `sub` `mul` `div` `rem` `bitand` `bitor` `bitxor` `shl` `shr` `and` `or` | yes | left, right (same type) | | | |
| `eq` `ne` `lt` `le` `gt` `ge` | yes (`bool`) | left, right (same scalar type; `eq`/`ne` also vectors) | | | |
| `matmul` | yes | left, right (matrix or vector) | | | |
| `select` | yes | condition, if-true, if-false | | | |
| `convert` | yes | value | | | |
| `bitcast` | yes | value (same size) | | | |
| `splat` | yes (vector) | scalar | | | |
| `construct` | yes | vector: one scalar per component; matrix: one vector per column; struct: one value per field; array: one per element | | | |
| `extract` | yes | aggregate value | component, field, element or column number | | |
| `swizzle` | yes | vector | | letters from `xyzw`, 2 to 4 | |
| `call` | yes unless `void` | arguments | module function index | | |
| `builtin` | yes unless `void` | arguments | | the function's name in `gpu.toml` | |
| `texture.size` | yes (`i32x2`, or `i32x3` for arrays and 3D) | | resource slot | | |
| `texture.load` | yes | column, row, then layer or slice when the texture has one | resource slot | | |
| `texture.store` | no | column, row, value | resource slot | | |
| `texture.sample` | yes | uv, then layer for an array | texture slot | decimal slot of the sampler | |
| `texture.samplelevel` | yes | uv, then layer for an array, then level | texture slot | decimal slot of the sampler | |
| `atomic.load` | yes | ref | | | |
| `atomic.store` | no | ref, value | | | |
| `atomic.update` | yes (previous value) | ref, value | | `add` `sub` `and` `or` `xor` `min` `max` `exchange` | |
| `barrier` | no | | | | |
| `if` | no | condition | 1 when control can reach the merge label, else 0 | | then, else, merge. Without an `else` region the else label equals the merge label. |
| `else` `endif` | no | | | | |
| `loop` | no | | 1 when control can reach the merge label, else 0 | | header, body, continue, merge |
| `endloop` | no | | | | |
| `break` `continue` | no | | | | |
| `switch` | no | selector (`i32` or `u32`) | 1 when control can reach the merge label, else 0 | | merge |
| `case` | no | | | comma-separated decimal literals | the case's label |
| `default` | no | | | | the default's label |
| `endswitch` `switchbreak` | no | | | | |
| `return` | no | none, or the value | | | |
| `discard` | no | | | | |

A loop is `loop ... endloop`: the body runs again when control reaches
`endloop` or a `continue`, and leaves at a `break`. There is no loop condition
and no continuing section. Stage 4 lowers `while (c) body` to
`loop; if !c; break; endif; body; endloop`, puts a `for` loop's update before
`endloop` and before every `continue` of that loop, and puts a `do`/`while`
test before `endloop` and before every `continue`. The continue label is
therefore always an empty block that jumps to the header, which is all SPIR-V
needs. A `switch` always has a `default` region (possibly empty) and it comes
last.

### 3.3 Invariants: what a Stage 6 emitter may assume

`IRVerifier` (Python, `ir/verifier.py`) and `GpuModuleVerifier` (btrc,
`ir/gpu/Verifier.btrc`) check all of these after Stage 4 and after Stage 5. An
emitter that meets a violation raises an internal error; it never repairs one.

1. **Typed.** Every result has a type. Operand types are exactly those the
   opcode table states; there is no implicit conversion, promotion or splat
   left. Conditions are `bool`.
2. **Single assignment, region-local.** A value number is defined once, before
   its uses, and is used only inside the region that defines it or a region
   nested in it. Data crosses a merge through locals.
3. **References do not escape.** A ref is consumed in the region that defines
   it, is never an operand of `call`, `construct`, `select` or `return`, and is
   never stored.
4. **Structured.** Regions nest properly and every opener has its closer. A
   `break`, `continue`, `switchbreak`, `return` or `discard` is the last
   instruction of its region; no instruction is unreachable. `break` and
   `continue` occur only inside a `loop`. No `break` lies inside a `switch`
   nested in the loop it exits (Stage 4 uses a flag local and a `break` after
   `endswitch`). `switchbreak` occurs only inside a `switch`.
5. **Labels are final.** Every label of 3.2 is assigned, unique in the
   function and at most `label_count`. An emitter that needs block names uses
   them unchanged.
6. **Lowered.** None of these survive Stage 4: short-circuit evaluation,
   compound assignment, `++`/`--`, the `r g b a` aliases, context-type members
   (`ElementIndex.index` and the rest are arithmetic on `input` values and the
   dispatch header), the guard of 2.7 on out-of-extent invocations, bounds and
   division guards (2.9), `bool` uniform widening, buffer `length` (a
   `ref.uniform` load), resource member calls, struct and array copies that a
   backend cannot express as one assignment.
7. **Calls go backwards.** `call.index` names a function listed earlier in the
   entry's `functions`. There is no recursion.
8. **Closed entries.** `entry.functions` and `entry.structs` list everything
   the entry's function reaches, callees and members first, with no
   duplicates. An emitter formats exactly those and looks nothing else up.
9. **Layouts are complete.** Every struct has size, alignment and one offset
   per field by 2.6. Resource slots follow 2.8 and stay under the limits in
   `btrc_gpu_driver.h`. `required_features` is the full set the body needs.
10. **Literals are canonical** (3.2), so two emitters print one constant the
    same way and the dump is stable.

### 3.4 Canonical dump

`--emit-gpu-ir` prints the module in this form, as Stage 5 leaves it, and
nothing else. It is byte for byte the same from both compilers, which is the
parity check. `--emit-ir` (before Stage 5) and `--emit-optimized-ir` (after)
embed the same lines: the Python renderer encodes `IRModule.gpu_module` as
`{"$gpu": [<lines>]}`, and the btrc renderer prints them under a `gpu-module`
heading.

```text
gpu-module
struct NAME size=N align=N c=CNAME
  field NAME TYPE offset=N size=N align=N
function INDEX NAME(TYPE NAME, ...) -> TYPE values=N labels=N
  local INDEX NAME TYPE
  INSTRUCTION
entry INDEX STAGE NAME c=CNAME symbol=SYMBOL function=INDEX features=0xHEX
  functions INDEX INDEX ...
  structs INDEX INDEX ...
  uniform NAME
  workgroup X Y Z shape=elements|pixels|groups
  resource SLOT NAME KIND ACCESS element=TYPE dimension=N sample=SCALAR format=N indexed=0|1
  shared INDEX NAME TYPE length=N
  vertexbuffer INDEX STRUCT stride=N step=vertex|instance
  input NAME TYPE ROLE location=N field=N buffer=N offset=N
  output NAME TYPE ROLE location=N field=N
  hash=0xHEX
```

- Records appear in module order. Within an entry the lines appear in the order
  shown; a line whose list is empty or whose value is absent is omitted
  (`uniform` without a block, `workgroup` on a non-compute entry, `hash` on a
  compute entry). `c=` is omitted when `c_name` is empty. `KIND` is `uniform`,
  `buffer`, `texture`, `storage`, `sampled` or `sampler`; `ACCESS` is `read`,
  `write` or `readwrite`; an absent `element` or `sample` prints `-`.
- An instruction line is indented two spaces plus two per open region (the
  opener itself is at the outer depth; `else`, `case` and `default` are at the
  depth of their opener). Its form is:

  ```text
  [%RESULT = ]MNEMONIC[ TYPE]{ %OPERAND}[ #INDEX][ "TEXT"][ ^LABEL{,LABEL}][ @LINE]
  ```

  `TYPE` is printed when `type` is set, `#INDEX` when `index` is not -1,
  `"TEXT"` when `text` is not empty, `^` when `labels` is not empty and `@LINE`
  when `line` is not 0. Hexadecimal numbers are lower case without padding.

`interface_hash` is the 64-bit FNV-1a hash of the UTF-8 text of the interface
struct's `struct` and `field` lines followed by the entry's `output` lines (a
vertex entry) or `input` lines (a pixel entry), each terminated by `\n`, with
`output` rewritten to `input` so the two stages hash the same text.

## 4. Emitters

### 4.1 Classes and entry methods

Each emitter is one class with one public method. It receives the module and
one entry and returns that entry's payload: the entry's function, the helpers
in `entry.functions` and the structs in `entry.structs`, self-contained.

| Target | Python file and method | btrc file and method | Owner |
| --- | --- | --- | --- |
| WGSL | `src/compiler/python/backend/wgsl_emitter.py`: `WgslEmitter.emit(module: IRGpuModule, entry: IRGpuEntry) -> str` | `src/compiler/btrc/ir/gpu/Wgsl.btrc`: `GpuWgslEmitter`, `public string emit(IRGpuModule module, IRGpuEntry entry)` | 3A |
| MSL | `src/compiler/python/backend/msl_emitter.py`: `MslEmitter.emit(module, entry) -> str` | `src/compiler/btrc/ir/gpu/Msl.btrc`: `GpuMslEmitter`, `public string emit(IRGpuModule module, IRGpuEntry entry)` | 3C |
| SPIR-V | `src/compiler/python/backend/spirv_emitter.py`: `SpirvEmitter.emit(module, entry) -> list[int]` | `src/compiler/btrc/ir/gpu/Spirv.btrc`: `GpuSpirvEmitter`, `public Vector<unsigned int> emit(IRGpuModule module, IRGpuEntry entry)` | 3D |
| PTX | `src/compiler/python/backend/ptx_emitter.py`: `PtxEmitter.emit(module, entry) -> str` | `src/compiler/btrc/ir/gpu/Ptx.btrc`: `GpuPtxEmitter`, `public string emit(IRGpuModule module, IRGpuEntry entry)` | 3E |
| DXBC | `src/compiler/python/backend/dxbc_emitter.py`: `DxbcEmitter.emit(module, entry) -> list[int]` | `src/compiler/btrc/ir/gpu/Dxbc.btrc`: `GpuDxbcEmitter`, `public Vector<unsigned int> emit(IRGpuModule module, IRGpuEntry entry)` | docs/design/gpu-d3d12.md |

The Python methods are `@classmethod`s. The btrc classes have a public
constructor with no parameters; the caller makes one object per call. Text
ends with one `\n`, uses `\n` line ends and four-space indentation, and
contains no source paths, timestamps or host names, so output is reproducible.
SPIR-V is a list of 32-bit words in module order starting with the magic
number `0x07230203`, version 1.5, generator 0, with ids numbered densely from 1
in first-use order. An emitter raises `GpuEmissionError` (Python, declared in
`backend/gpu_shaders.py`) or calls `GpuShaderEmitters.internalError(message)`
(btrc) only for a broken invariant.

The two compilers' output for one module must be identical: the same text, the
same words.

### 4.2 Registry and CLI

`GpuShaderEmitters` (3A; Python `backend/gpu_shaders.py`, btrc
`ir/gpu/Shaders.btrc`) is the only caller of the four emitters. `CEmitter`
asks it for an entry's payloads and formats the result:

```python
@dataclass(frozen=True)
class GpuShaderPayload:
    format: int                 # BtrcGpuPayloadFormat
    suffix: str                 # "msl", "metallib", "spirv", "ptx", "wgsl"
    text: str | None            # text payloads
    words: tuple[int, ...] | None   # SPIR-V
    data: bytes | None          # metallib

class GpuShaderEmitters:
    def __init__(self, targets: tuple[str, ...], metallib: bool) -> None: ...
    def payloads(self, module: IRGpuModule, entry: IRGpuEntry) -> tuple[GpuShaderPayload, ...]: ...
```

```btrc
class GpuShaderPayload {
	public int format;
	public string suffix;
	public string text;
	public Vector<unsigned int> words;
	public Bytes data;
}

class GpuShaderEmitters {
	public GpuShaderEmitters(Vector<string> targets, bool metallib)
	public Vector<GpuShaderPayload> payloads(IRGpuModule module, IRGpuEntry entry)
	class void internalError(string message)
}
```

CLI flags, identical in `btrcpy` and `btrcc`:

| Flag | Meaning |
| --- | --- |
| `--gpu-target LIST` | Comma-separated subset of `msl`, `spirv`, `ptx`, `wgsl`, `dxbc`, or the single word `auto` (default). Given once. `auto` is `msl` for a macOS or iOS target; `spirv` for Linux and Android; `dxbc` plus `spirv` (for an explicit Vulkan choice) for Windows; nothing for a freestanding target. |
| `--gpu-metallib` | With `msl`: compile each MSL payload with `xcrun metal` and `xcrun metallib` at build time and embed the `.metallib` instead of the source. Fails when the tools are missing. |
| `--gpu-unchecked` | Stage 4 lowers no bounds guards (2.9). |
| `--emit-gpu-ir` | Print the canonical dump (3.4) and stop. |

Which payloads an entry gets, in this order: `msl` (or `metallib`), `spirv`,
`ptx`, `wgsl`, `dxbc`.

| Target | Entry gets a payload when | Otherwise |
| --- | --- | --- |
| `msl`, `spirv` | always | |
| `ptx` | the stage is compute and the entry has no texture or sampler resource | no PTX payload; error D34 only when `ptx` is the sole target |
| `wgsl` | `required_features` has none of `FLOAT16`, `BFLOAT16`, `INT64`, `STORAGE_8BIT`, `STORAGE_16BIT`, `FORMATLESS_STORAGE` | error D33 |
| `dxbc` | the stage is compute, vertex or pixel, `required_features` has none of `FLOAT16`, `BFLOAT16`, `INT64`, `STORAGE_8BIT`, `STORAGE_16BIT`, and every specialization is a 32-bit scalar | no DXBC payload; an error only when `dxbc` is the sole target |

The flags do not change the `IRGpuModule` except `--gpu-unchecked`.

### 4.3 What the C emitter writes per entry

`E` is `entry.c_name`. Everything except the descriptor is `static`. The
descriptor has external linkage and is defined once, in the unit that defines
the function; other units see `extern const BtrcGpuShaderDescriptor E;`. A unit
with any of this includes `"btrc_gpu_driver.h"`, `<stddef.h>` and
`<stdint.h>`. These are structured C IR declarations, produced by Stage 4 and
filled with payload initializers by `CEmitter`; no C text is assembled in
Stage 4.

```c
/* One per selected payload. Text is a char array of decimal byte values with
 * a final 0, sixteen per line, never a string literal: strict C11 guarantees
 * only 4095 characters in a literal. */
static const char E__msl[] = {35, 105, 110, /* ... */ 10, 0};
static const unsigned char E__metallib[] = {77, 84, 76, 66, /* ... */};
static const uint32_t E__spirv[] = {0x07230203u, 0x00010500u, /* ... */};
static const char E__ptx[] = {/* ... */ 0};
static const char E__wgsl[] = {/* ... */ 0};

static const BtrcGpuShaderPayload E__payloads[] = {
    {BTRC_GPU_PAYLOAD_MSL_SOURCE, 0u, E__msl, sizeof E__msl, "btrc_paintStroke"},
    {BTRC_GPU_PAYLOAD_SPIRV, 0u, E__spirv, sizeof E__spirv, "btrc_paintStroke"},
};

/* One per binding slot's first slot, in slot order. Positional initializers
 * in the member order of BtrcGpuBindingDescriptor. */
static const BtrcGpuBindingDescriptor E__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 64u},
    {"prevMask", 1u, BTRC_GPU_BINDING_TEXTURE, BTRC_GPU_ACCESS_READ, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
    {"nextMask", 2u, BTRC_GPU_BINDING_STORAGE_TEXTURE, BTRC_GPU_ACCESS_WRITE, 0u, BTRC_GPU_TEXTURE_2D, BTRC_GPU_SAMPLE_FLOAT, 0u, BTRC_GPU_NO_LENGTH, 0u},
};

/* Vertex entries only. */
static const BtrcGpuVertexAttribute E__attributes[] = {{"position", 0u, BTRC_GPU_VERTEX_FLOAT3, 0u, 0u}};
static const BtrcGpuVertexBufferLayout E__vertexBuffers[] = {{32u, BTRC_GPU_STEP_VERTEX}};

const BtrcGpuShaderDescriptor E = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "paintStroke",
    .payloads = E__payloads,
    .payloadCount = 2u,
    .requiredFeatures = 0u,
    .bindings = E__bindings,
    .bindingCount = 3u,
    .uniformSize = 64u,
    .dispatchShape = BTRC_GPU_DISPATCH_PIXELS,
    .workgroupSize = {8u, 8u, 1u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0u,
    .colorTargetCount = 0u,
    .reserved = 0u,
};

/* The uniform block, with the checks of 2.6. */
struct E__GpuUniforms {
    uint32_t btrc_dispatch[4];
    StrokeSettings settings;
};
_Static_assert(sizeof(struct E__GpuUniforms) == 64, "btrc GPU layout: E__GpuUniforms size");
_Static_assert(offsetof(struct E__GpuUniforms, settings) == 16, "btrc GPU layout: E__GpuUniforms.settings offset");
```

A typed call lowers to an ordinary call of the stdlib method with a compound
literal for its last argument. For `batch.dispatch2D(paintStroke, width,
height, settings, prevMask, nextMask)`:

```c
GPUCommandBatch_dispatch2D(batch, &paintStroke__gpu, width, height,
    (BtrcGpuArguments){
        .shaders = {&paintStroke__gpu, NULL},
        .uniforms = {&(struct paintStroke__gpu__GpuUniforms){.settings = settings}, NULL},
        .resources = (BtrcGpuBoundResource[]){
            {.slot = 1u, .stage = BTRC_GPU_STAGE_COMPUTE, .texture = GPUTexture2D_driverTexture(prevMask)},
            {.slot = 2u, .stage = BTRC_GPU_STAGE_COMPUTE, .texture = GPUTexture2D_driverTexture(nextMask)},
        },
        .resourceCount = 2u,
    });
```

(Function names are shown unmangled.) Arguments are evaluated left to right
into temporaries first, under the existing call-argument rules, so ownership
and evaluation order are those of any other call. For a draw, `.shaders` and
`.uniforms` have both elements set and each resource carries its stage; an
argument shared by both stages appears once per stage.

### 4.4 Duties per backend

An emitter formats; it does not choose. This table is the complete list of
target conventions an emitter (E) or a driver (D) applies. Nothing else may
differ between backends.

| Concern | WGSL | MSL | SPIR-V | PTX | DXBC |
| --- | --- | --- | --- | --- | --- |
| Clip-space Y (source: up) | native | native | E: every store to the position output negates y | not applicable | native |
| Clip-space Z (source: 0 to 1) | native | native | native; D creates no `[-1, 1]` depth state | not applicable | native |
| Texture and framebuffer origin (source: top-left) | native | native | native | not applicable | native |
| Front face | D maps one to one | D maps one to one | D maps one to one; the y negation above keeps on-screen winding | not applicable | D maps one to one |
| Struct layout (2.6) | E: `@size(16)` on every three-component vector member; the rest is native | native: `float2/3/4`, `float3x3`, `float4x4`, `half`, `bfloat`, `bool`, `uchar` in field order | E: `Offset` per member, `ArrayStride`, `MatrixStride 16`, `ColMajor`, all from the IR | E: byte offsets from the IR | E: `ld_raw`/`store_raw` at the byte offsets of the IR |
| Uniform block | `@group(g) @binding(0) var<storage, read>` | `constant T& [[buffer(0)]]`; D uses `setBytes` | `StorageBuffer` + `NonWritable` at binding 0; D sub-allocates from a per-batch ring | by-value kernel parameter `.param .align 16 .b8 name[size]` | raw SRV `t{s}`; D binds a root SRV in a per-batch upload ring |
| Buffer at slot s | `@binding(s) var<storage, read>` or `read_write` | `device T* [[buffer(s)]]` (`const` for read) | `StorageBuffer` block holding a runtime array, binding s, `NonWritable` for read | one `.param .u64` pointer per buffer, in slot order after the uniform block | raw SRV `t{s}` for read, raw UAV `u{s}` otherwise; D binds root descriptors |
| Texture at slot s | `@binding(s)` | `[[texture(s)]]` | binding s | no payload (4.2) | `t{s}` (storage: typed UAV `u{s}`) in a descriptor table |
| Sampled texture at slots s, s+1 | texture at s, sampler at s+1 | `[[texture(s)]]`, `[[sampler(s + 1)]]` | one combined image sampler at binding s; s+1 unused | no payload | `t{s}` and sampler `s{s + 1}` |
| Stage set or group g | compute 0, vertex 0, pixel 1 | separate argument tables per stage, native | descriptor set: compute 0, vertex 0, pixel 1 | not applicable | one root signature; vertex then pixel parameters by visibility |
| Vertex buffer i | `@location` attributes | `[[stage_in]]` struct; D binds buffer i at index 30 - i | `Location` inputs; D binds at binding i | not applicable | `TEXCOORD{location}` inputs; D's input layout slot i |
| Workgroup size | `@workgroup_size` | none in the shader; D passes it to `dispatchThreadgroups` | `LocalSize` execution mode | D launches blocks of that size | `dcl_thread_group` |
| `SharedMemory` | module `var<workgroup>` | `threadgroup` local of the kernel | `Workgroup` storage class variable | `.shared` array | `dcl_tgsm_raw g#` |
| `barrier` | `workgroupBarrier()` | `threadgroup_barrier(mem_flags::mem_threadgroup)` | `OpControlBarrier` (workgroup scope, workgroup memory) | `bar.sync 0` | `sync_g_t` |
| `f16` | rejected (D33) | `half` | `OpTypeFloat 16`; capabilities `Float16`, `StorageBuffer16BitAccess` | 16-bit load, `cvt.f32.f16` | rejected |
| `bf16` | rejected | `bfloat` (MSL 3.1) | stored as `u16`; `convert` to `f32` is zero-extend, shift left 16, bitcast; from `f32` is the fixed round-to-nearest-even sequence in `gpu.toml`; capabilities `Int16`, `StorageBuffer16BitAccess` | the same two bit sequences | rejected |
| `bool`, `u8` in storage | rejected | native | capabilities `Int8`, `StorageBuffer8BitAccess`; `bool` is loaded as `u8 != 0` and stored as `select(1, 0)` | 8-bit load and store | rejected |
| `i64`, `u64` | rejected | `long`, `ulong` | capability `Int64` | native | rejected |
| Format-less `WriteTexture2D` | rejected | native | image format `Unknown`; capability `StorageImageWriteWithoutFormat` | no payload | typed UAV declared with the sample type; D supplies the view format |
| Floating-point contraction and fast math (must be off, so `a * b + c` is two rounded operations everywhere and only `fma` fuses) | native: WGSL does not contract | D compiles the library with fast math disabled (`MTLCompileOptions.mathMode = MTLMathModeSafe`, or `fastMathEnabled = NO` before macOS 15); `--gpu-metallib` passes `-fno-fast-math` | E decorates every floating-point arithmetic result `NoContraction` | E never emits `fma` for separate multiply and add | E sets the `precise` mask on every float `add`, `mul`, `div` |
| Language version | WGSL as accepted by `naga` 29 | MSL 3.0; 3.1 when the entry needs `BFLOAT16` | SPIR-V 1.5 for Vulkan 1.2 | PTX ISA 7.0, 64-bit addresses, target `sm_60` | DXBC shader model 5.0 (docs/design/gpu-d3d12.md) |

The `bf16` conversions and the reserved-word list are data in `gpu.toml`, so
the two emitters that need them format the same sequence.

## 5. The driver layer

`src/runtime/gpu/btrc_gpu_driver.h` is the complete, committed declaration:
every enum, record, the `BtrcGpuDriver` table and the `btrc_gpu_*` front
functions, each with its ownership, threading and blocking rule in a comment.
This section adds what a header cannot say.

### 5.1 Layers and files

| Layer | File | Owner | Contents |
| --- | --- | --- | --- |
| ABI | `src/runtime/gpu/btrc_gpu_driver.h` | committed here; later changes go through 3B | records, table, front prototypes |
| Front | `src/runtime/gpu/btrc_gpu.c` | 3B | every `btrc_gpu_*` function: validation, backend selection, the per-device compute pipeline cache, dispatch header and buffer length words, extent to workgroup conversion, `map_file`, `format_texel_size`, alias checks |
| Metal | `src/stdlib/GPU/Metal/MetalDriver.m` | 3C | `btrc_gpu_metal_driver` |
| Vulkan | `src/stdlib/GPU/Vulkan/VulkanDriver.c` | 3D | `btrc_gpu_vulkan_driver` |
| CUDA | `src/stdlib/GPU/Cuda/CudaDriver.c` | 3E | `btrc_gpu_cuda_driver` |
| WebGPU | `src/stdlib/GPU/Web/WebGPUDriver.c` | Milestone 2 | `btrc_gpu_webgpu_driver`: the browser's `navigator.gpu`, bound with `EM_JS`; WGSL payloads |

Each backend is **one translation unit** with that exact path. It may include
any number of private headers from its own directory, which 3B's manifest does
not list. That keeps `src/stdlib/GPU/btrc.toml` a file only 3B edits. 3B
writes the manifest records for all three sources up front.

The old `btrc_gpu_async.{c,h}`, `btrc_gpu_compute_internal.h`,
`btrc_gpu_compute_singleton.h` and `btrc_gpu_pending_list.h` are deleted by 3B
with their native tests.

### 5.2 Backend selection and registration

A backend registers by defining its one exported function. The front holds a
static table chosen at compile time and references only the functions of that
platform:

```c
#if defined(__APPLE__)
static const BtrcGpuDriver* (*const btrc_gpu_backends[])(void) = {btrc_gpu_metal_driver};
#elif defined(__ANDROID__)
static const BtrcGpuDriver* (*const btrc_gpu_backends[])(void) = {btrc_gpu_vulkan_driver};
#elif defined(__EMSCRIPTEN__)
static const BtrcGpuDriver* (*const btrc_gpu_backends[])(void) = {btrc_gpu_webgpu_driver};
#elif defined(_WIN32)
static const BtrcGpuDriver* (*const btrc_gpu_backends[])(void) = {btrc_gpu_d3d12_driver, btrc_gpu_vulkan_driver, btrc_gpu_cuda_driver};
#else /* Linux */
static const BtrcGpuDriver* (*const btrc_gpu_backends[])(void) = {btrc_gpu_vulkan_driver, btrc_gpu_cuda_driver};
#endif
```

Vulkan and CUDA load their vendor library at run time (`libvulkan.so.1`,
`vulkan-1.dll`, `libvulkan.so`; `libcuda.so.1`, `nvcuda.dll`), so linking both
on Linux and Windows adds no load-time dependency. Direct3D 12 likewise loads
`d3d12.dll` and `dxgi.dll` at run time; it is Windows' default and opens WARP
when no hardware adapter has a driver (docs/design/gpu-d3d12.md). `available()` reports
whether the library loads and a device exists. WebGPU links nothing but
Emscripten's runtime: `available()` asks the page for an adapter.

`btrc_gpu_device_open` chooses as follows:

1. `descriptor.backend` names a backend: use it, or fail with
   `BTRC_GPU_UNAVAILABLE`. No fallback.
2. Otherwise the environment variable `BTRC_GPU_BACKEND` (`metal`, `vulkan`, `d3d12`,
   `cuda`, `webgpu`), read once per process: as rule 1.
3. Otherwise `AUTO`: with `preferCompute` set and no `compatibleSurface`, CUDA
   when it is in the table and available; then the first available backend in
   table order.

A device has one backend for its life. A CUDA device has no
`BTRC_GPU_FEATURE_RENDER`: every render, surface and texture member fails with
`BTRC_GPU_UNSUPPORTED`. A program that wants CUDA compute and Vulkan
presentation opens two devices and moves data through the host.

`device_open` requests the adapter's maximum limits and every optional feature
of `BtrcGpuFeature` the adapter offers, then reports what it got in
`BtrcGpuDeviceInfo` (`maxTextureDimension2D`, `maxTextureDimension3D`,
`maxTextureArrayLayers`, `maxBufferSize`, `maxBufferBindingSize`,
`maxUniformBlockSize`, `maxSampleCount`, `maxWorkgroupTotal`,
`maxWorkgroupsPerDimension`, `totalMemory`). There is no "default limits" mode.
On this Mac the Metal probe reports `maxBufferLength` 41747087360, which is
why sizes and offsets are 64-bit throughout.

### 5.3 Rules the front enforces before a backend is called

- ABI words match; enum values are in range; required pointers are not NULL.
- A pipeline's shaders have a payload the backend accepts and the device has
  every `requiredFeatures` bit; vertex and pixel `interfaceHash` are equal;
  `colorTargetCount` equals the pixel descriptor's.
- A dispatch form matches the descriptor's `dispatchShape`; extents are
  non-zero; workgroup counts fit `maxWorkgroupsPerDimension`.
- Every binding slot of each stage has exactly one `BtrcGpuBoundResource` of
  the right kind, on the same device, with usage flags that allow the access
  (`STORAGE` for buffers, `SAMPLED`/`STORAGE` for textures), a texture
  dimension and sample type equal to the descriptor's, and a bound size that
  is a multiple of `elementSize` and at most `maxBufferBindingSize`.
- A buffer with `BTRC_GPU_BINDING_ELEMENT_INDEXED` holds at least `count`
  elements.
- No buffer or texture is bound for writing and for anything else in one call.
- Render commands occur only between `render_begin` and `render_end`; compute
  and copy commands only outside. Attachments agree with the pipeline's
  formats and sample count.

A violation fails the call with `BTRC_GPU_INVALID_ARGUMENT` and a message that
names the shader and parameter. The backend is not called.

### 5.4 Barriers, layouts and synchronization

The backend derives these from the batch's command list. Its inputs are
exactly: the access of each bound resource (`BtrcGpuBindingDescriptor.access`
through the slot), the role of each copy operand, the load and store actions of
each attachment, and the order of the commands. No caller ever states a
barrier, a layout or a "compute pass".

| Backend | What it must do with those inputs |
| --- | --- |
| Metal | Nothing for hazards within a command buffer. Group consecutive dispatches into one compute encoder and consecutive draws into the open render encoder. |
| Vulkan | Track the layout of every texture subresource and the last access of every buffer and texture per batch and across batches; emit the pipeline barrier before a command whose access conflicts with the previous one. Two consecutive commands that only read a resource need none. |
| CUDA | Commands run in order on one stream, which serializes them. `SHARED` buffers are synchronized as the header states. |

**Vulkan render-pass subpass draw ordering.** `bvk_render_pass`
(`src/stdlib/GPU/Vulkan/VulkanDriver.c`) creates a single-subpass `VkRenderPass`
with no subpass self-dependency (`subpassCount = 1`, `dependencyCount = 0`).
Because Vulkan does not allow general `vkCmdPipelineBarrier` calls inside a
render pass without a subpass self-dependency, `bvk_encode_render_begin`
(`src/stdlib/GPU/Vulkan/VulkanBatch.h`) scans all attachments, draw bindings,
and vertex, index, and indirect buffers in the pass ahead of time and flushes
their layout transitions and memory barriers before `vkCmdBeginRenderPass`.
Within one render pass, consecutive draws preserve Vulkan rasterization order
for color and depth-stencil attachment operations (blending, depth, and stencil
tests). Storage-buffer and storage-texture writes from one draw are not
synchronized against reads or writes by a later draw in the same render pass.
Callers that require write-to-read or write-to-write visibility on a storage
resource between draws must end the render pass and begin a new one, or move
the write into a compute dispatch outside the pass.

### 5.5 Waiting

Every wait takes a time limit in nanoseconds on a monotonic clock. Running out
of time is reported distinctly and cancels nothing:

| Call | Timed out | Failed |
| --- | --- | --- |
| `btrc_gpu_fence_wait` | returns `BTRC_GPU_FENCE_PENDING`, error untouched | returns `BTRC_GPU_FENCE_FAILED`, error filled |
| `btrc_gpu_device_wait_idle` | returns false with `BTRC_GPU_TIMEOUT` | returns false with another status |
| `btrc_gpu_surface_acquire` | returns false with `BTRC_GPU_TIMEOUT` (at most one second) | `SURFACE_OUTDATED`, `SURFACE_LOST`, `DEVICE_LOST` |

`SURFACE_OUTDATED` after a resize is the normal signal to configure the
surface again. The UI telemetry counts it as a drawable retry and not as a
GPU error, whether acquire or present reported it; a lost surface, a surface
that was never configured and a lost device count as errors.

No backend may implement a wait by polling a fixed number of times. Metal uses
a completion handler and a condition variable with a deadline; Vulkan uses
timeline semaphores with `vkWaitSemaphores`; CUDA uses `cuEventSynchronize` on
a helper thread or `cuEventQuery` with a deadline sleep.

### 5.6 Reading results back

There is one pattern: copy into a `READBACK` buffer inside a batch (or bind a
`SHARED` buffer), submit, wait for the fence, then read
`btrc_gpu_buffer_contents`. On unified memory a `SHARED` buffer needs no copy.
`Library.GPU` builds `GPUBuffer.read`, `toArray`, the texture `readback*`
methods and `GPUReadback` on that pattern.

A texture can also come from outside: `btrc_gpu_texture_import_dmabuf` wraps
a Linux DMA-BUF (DRM fourcc, modifier, up to four planes with offset and
stride) as a 2D texture with `SAMPLED` and `COPY_SOURCE` usage. The driver
member `texture_import_dmabuf` is optional and NULL on every backend but
Vulkan on Linux, so the front reports `BTRC_GPU_UNSUPPORTED` elsewhere; the
ABI word did not change. Vulkan needs `VK_EXT_external_memory_dma_buf`,
`VK_EXT_image_drm_format_modifier` and `VK_EXT_queue_family_foreign`, and
reads only a modifier the device lists for the format with the same plane
count. The image is created `UNDEFINED`, as external memory must be; the
first batch that uses it acquires it from `VK_QUEUE_FAMILY_FOREIGN_EXT` in
`GENERAL`, which keeps the producer's contents, so the caller makes sure the
producer finished writing (for example by polling the DMA-BUF for
`POLLIN`) and imports again to see later writes. The Wayland shared-frame
capture reads 8-bit RGB frames this way. Frames the import refuses (a
modifier no device lists, such as NVIDIA's compressed default) and formats it
does not take (10-bit RGB, `NV12`, `P010`) are read through EGL and OpenGL ES
in `Library.UI.Native` instead, not through this ABI.

### 5.7 Surfaces

`Library.UI.Native` produces a `BtrcGpuSurfaceSource` for a window or view and
hands it to `Library.GPU`. It does nothing else for the GPU. The backend owns
the swapchain.

| Window system | `kind` | `first`, `second` | Produced by (3F) | Consumed by |
| --- | --- | --- | --- | --- |
| AppKit, UIKit | `METAL_LAYER` | `CAMetalLayer*`, NULL | `MacOS/MacOSGPUSurface.btrc`, `IOS/UIKitSurface.c` | Metal: sets the layer's device, pixel format and drawable size; `extendedRange` selects `RGBA16Float` with an extended-range colour space and leaves `wantsExtendedDynamicRangeContent` to the UI layer |
| Wayland | `WAYLAND` | `wl_display*`, `wl_surface*` | `Linux/Wayland/Surface.c` | Vulkan: `VK_KHR_wayland_surface` |
| Android | `ANDROID_WINDOW` | `ANativeWindow*`, NULL | `Android/AndroidSurface.c` | Vulkan: `VK_KHR_android_surface` |
| Win32 | `WIN32` | `HINSTANCE`, `HWND` | `Windows/Win32Surface.c` | Direct3D 12: a flip-model swap chain (`CreateSwapChainForHwnd`); Vulkan: `VK_KHR_win32_surface` |
| DirectComposition, WinUI `SwapChainPanel` | `COMPOSITION` | `BtrcGpuCompositionTarget*`, NULL | the Windows toolkits | Direct3D 12: `CreateSwapChainForComposition`, handed to the target's `attach` callback after every (re)creation and NULL on destroy |
| Web | `WEB_CANVAS` | `const char*` CSS selector of a `<canvas>`, NULL | `GPU/Web/WebCanvasSurface.c` (`WebCanvasSurface.source`) | WebGPU: the canvas's `webgpu` context, configured with the device |

The handles are borrowed: the window system object must outlive the
`BtrcGpuSurface`. The shim's C interface in `Shim/ShimSurface.h` becomes one
function, replacing `btrcShimCreateInstance` and `btrcShimWindowCreateSurface`:

```c
#include "btrc_gpu_driver.h"
/* Fills `source` for the window's content surface. False when the window has
 * no native surface yet. UI thread. */
bool btrcShimWindowSurfaceSource(BtrcShimWindow* window, BtrcGpuSurfaceSource* source);
```

Surface calls (`surface_create`, `configure`, `acquire`, `discard`, `destroy`
and `batch_present`) run on the UI thread on every platform.

A canvas has no acquire step: the browser lends the texture of the current
frame and presents it when the page's task ends. The WebGPU backend resolves
that texture when the batch that draws to it is encoded, so a frame is drawn
and submitted in the task that acquired it.

**Color spaces (ABI 4).** `BtrcGpuSurfaceConfiguration.colorSpace` names
`DEFAULT` (zero: the surface as it was before color spaces, with
`extendedRange` still honored), `SRGB`, `DISPLAY_P3`, `REC2020` or
`EXTENDED_LINEAR_FLOAT16`. A backend refuses a space it cannot present with
`BTRC_GPU_UNSUPPORTED`; the optional `surface_capabilities` member reports
the spaces the surface's current display presents, and a backend without it
presents `DEFAULT` and `SRGB` only. What each backend does:

| Backend | Configure | Capabilities |
| --- | --- | --- |
| Metal | sets the layer's pixel format (BGRA8, RGB10A2 for BT.2020 on macOS, RGBA16Float for extended linear), its `colorspace`, and `wantsExtendedDynamicRangeContent` for extended linear only; BT.2020 is refused on UIKit, extended linear before iOS 16 | P3 (and on macOS BT.2020) when the screen represents the P3 gamut; extended linear when the screen's potential EDR headroom is above 1.0 |
| Vulkan | the surface format of the wanted `VkColorSpaceKHR`; BT.2020 is refused because no surface color space pairs BT.2020 primaries with the sRGB curve | read from the surface's format list |
| WebGPU | `GPUCanvasContext.configure` with `colorSpace` `srgb` or `display-p3`, or `rgba16float`, `srgb-linear` and tone mapping `extended`; BT.2020 is refused, as a canvas has no such space | what the browser's canvas accepts |

`Library.GPU.GPUSurfaceRenderer.configure(GPUViewConfiguration)` adds the
depth attachment (`GPU_DEPTH_NONE`, `GPU_DEPTH_FLOAT32`,
`GPU_DEPTH_FLOAT32_STENCIL8`), 1 or 4 samples resolved into the frame, and
the fallback when a space is unavailable: extended linear and BT.2020 fall
back to Display P3, Display P3 to sRGB. `IGPUView.configure` passes the same
value to the view's renderer on every platform; the Shim views render
offscreen and the window's painter converts each view into the widest space
its views use.

### 5.8 Checked on the acceptance Mac

These were run while this interface was written (Apple M1 Max, macOS 27):

- `btrc_gpu_driver.h` compiles with `-std=c11 -pedantic-errors -Wall -Wextra
  -Werror` under clang and gcc, and as C++17. A descriptor, a uniform block
  with its `_Static_assert`s and a typed-call argument pack written exactly as
  in 4.3 compile against it under the same flags.
- Metal compiles at run time, from source, a kernel that uses `threadgroup`
  memory, `threadgroup_barrier`, `atomic_fetch_add_explicit` on a
  `device atomic_uint*`, `half`, and a `constant` struct passed with
  `setBytes`; `dispatchThreads` with a count that is not a multiple of the
  threadgroup size runs it correctly.
- `bfloat` compiles under `MTLLanguageVersion3_1` and `simdgroup_float8x8`
  under `MTLLanguageVersion3_0`.
- `newBufferWithBytesNoCopy` over a page-aligned anonymous `mmap` returns a
  buffer whose `contents` is the mapped address, and a kernel's writes are
  visible through the original pointer: the zero-copy path of
  `buffer_wrap_host` and `buffer_map_file`.
- The device reports `hasUnifiedMemory` and `maxBufferLength` 41747087360.
- Both IR models hold the committed `IRGpu*` records: the Python module
  imports and walks them, and the reference compiler transpiles the
  self-hosted compiler with them in `Model.btrc`.

## 6. `Library.GPU`

### 6.1 Package

```toml
[package]
name = "btrc_stdlib_gpu"
exports = ["Blas", "Collective", "GPUBuffer", "GPUCommandBatch", "GPUDevice", "GPUFence", "GPUReadback", "GPURenderPass", "GPURenderPipeline", "GPUSampler", "GPUSurfaceRenderer", "GPUTexture"]
```

Internal, not exported: `Driver` (the binding of `btrc_gpu_driver.h`),
`Cuda.CollectiveBinding`. Native records: the front source for every OS;
`Metal/MetalDriver.m` (`objective-c`) with frameworks `Metal`, `QuartzCore`,
`Foundation`, `MetalPerformanceShaders` for `macos` and `ios`;
`Vulkan/VulkanDriver.c` for `linux`, `android`, `windows`;
`Cuda/CudaDriver.c` and `Cuda/CudaCollective.c` for `linux` and `windows`;
`libdl` where the platform needs it. No `[[native.pkg-config]]` and no
third-party library.

Module contents: `GPUDevice` (device, enums), `GPUBuffer` (`IGPUBuffer`,
`GPUBuffer<T>`, `GPUMappedBuffer`), `GPUTexture` (`GPUTextureFormat`, `GPUTexture2D`,
`GPUTexture2DArray`, `GPUTexture3D`), `GPUSampler`, `GPUCommandBatch`,
`GPUFence`, `GPURenderPass` (`GPURenderTargets`, `GPURenderPass`),
`GPURenderPipeline` (`GPURenderState`, `GPURenderPipeline`),
`GPUSurfaceRenderer`, `GPUReadback`, `Blas`, `Collective`.

### 6.2 Rules that hold for every class

- **Threads.** A device and its objects may be used from any thread, by one
  thread at a time. The creating-thread requirement of today's classes
  (`requireExecutor`) is gone. `GPUSurfaceRenderer` and `GPUReadback` of a
  surface stay on the UI thread. `GPUFence` is safe from any thread.
- **Limits.** `GPUDevice` always opens with the adapter's maximum limits. The
  limit methods report what was granted.
- **Waiting.** Every blocking method takes `long timeoutMilliseconds = 30000`.
  When the time runs out it throws
  `"GPU work did not finish within <n> ms"`; the work continues and the object
  stays usable. A failure throws `"GPU work failed: <driver message>"`. Code
  that must tell the two apart without a `catch` uses `GPUFence.wait`, which
  returns a state.
- **Errors.** Constructors and commands throw a `string`. No method returns a
  status code and none calls `exit`.
- **Lifetime.** Every class has `close()`, idempotent, and `__del__` calls it.
  Closing an object that submitted work still uses is safe.
- **Bulk data.** Data moves between `Array<T>`, `Bytes` and GPU objects by
  range copies implemented in native code. No method below is a per-element
  loop, and none needs a general `Array` range copy (which Core does not have;
  that gap is reported, not fixed here).
- **Generic construction.** `GPUBuffer<T>` is built with `new`:
  `var weights = new GPUBuffer<float>(device, count);`. Checked with the
  reference compiler: `new Box<float>(1)` and `new Box<Pair>(0)` compile and
  run for a user generic class, while `Box<float>(1)` is a parse error,
  `Box<Pair>(0)` is read as two comparisons, and a static call
  `Box<float>.of(...)` is a parse error. So no generic class in this API has a
  static factory.

### 6.3 Declarations

Signatures only; `class` marks a static method. These are the public surface
after 3B. Methods named `driver*` exist for the compiler (2.10) and for
platform providers; applications do not call them.

```btrc
/* ---- Library.GPU.GPUDevice ---- */
enum GPUBackend { GPU_BACKEND_METAL, GPU_BACKEND_VULKAN, GPU_BACKEND_CUDA };

enum GPUFeature {
	GPU_FEATURE_FLOAT16, GPU_FEATURE_BFLOAT16, GPU_FEATURE_INT64, GPU_FEATURE_STORAGE_8BIT,
	GPU_FEATURE_STORAGE_16BIT, GPU_FEATURE_FORMATLESS_STORAGE, GPU_FEATURE_RENDER,
	GPU_FEATURE_HOST_NO_COPY, GPU_FEATURE_UNIFIED_MEMORY, GPU_FEATURE_BLAS, GPU_FEATURE_INDIRECT
};

/* Kept with all six values so existing switches compile. A device is READY
 * from construction until close or loss. */
enum GPUDeviceState {
	GPU_DEVICE_REQUESTING_ADAPTER, GPU_DEVICE_REQUESTING_DEVICE, GPU_DEVICE_READY,
	GPU_DEVICE_FAILED, GPU_DEVICE_CLOSING, GPU_DEVICE_CLOSED
};

class GPUDevice {
	class bool isAvailable()
	class GPUDevice open(bool preferLowPower = false)          /* blocks; throws when no GPU */
	class GPUDevice openHeadless()                              /* kept; same as open() */
	class GPUDevice headless()                                  /* kept; same as open() */
	class GPUDevice openForCompute()                            /* CUDA when present, else as open() */
	class GPUDevice openWithBackend(GPUBackend backend)
	class GPUDevice openForSurface(BtrcGpuSurfaceSource source, bool preferLowPower = false)

	public GPUBackend backend()
	public string name()
	public bool supports(GPUFeature feature)
	public GPUDeviceState state()
	public GPUDeviceState poll()                                /* kept; returns state() */
	public string error()
	public void pumpEvents()                                    /* kept; does nothing */

	public int maxTextureDimension2D()
	public int maxTextureDimension3D()
	public int maxTextureArrayLayers()
	public unsigned long long maxBufferSize()
	public unsigned long long maxStorageBufferBindingSize()
	public unsigned long long totalMemory()

	public void prepare(GPUComputeShader kernel)                /* compile now, not at first dispatch */
	public void waitIdle(long timeoutMilliseconds = 30000)
	public CallbackCancellation close()                         /* kept type; always COMPLETE */
	public BtrcGpuDevice driverDevice()
}

/* ---- Library.GPU.GPUBuffer ---- */
enum GPUBufferStorage { GPU_BUFFER_DEVICE, GPU_BUFFER_SHARED, GPU_BUFFER_UPLOAD, GPU_BUFFER_READBACK };

const int GPU_BUFFER_USE_STORAGE = 1;
const int GPU_BUFFER_USE_VERTEX = 2;
const int GPU_BUFFER_USE_INDEX = 4;
const int GPU_BUFFER_USE_INDIRECT = 8;

interface IGPUBuffer {
	GPUDevice device();
	bool isOpen();
	unsigned long long byteCount();
	int elementSize();
	int elementCount();
	GPUBufferStorage storage();
	BtrcGpuBuffer driverBuffer();
	void close();
}

/* T is any type a ReadBuffer<T> accepts (2.7). The element layout is 2.6, so
 * a GPUBuffer<Particle> and an Array<Particle> hold the same bytes. */
class GPUBuffer<T> implements IGPUBuffer {
	public GPUBuffer(GPUDevice device, int length, GPUBufferStorage storage = GPU_BUFFER_SHARED, int usage = GPU_BUFFER_USE_STORAGE)
	public int length { get; }

	/* Bulk range copies. count -1 means "to the end of the source". */
	public void write(Array<T> source, int sourceIndex = 0, int destinationIndex = 0, int count = -1)
	public void writeBytes(Bytes source, long sourceByteOffset = 0, long destinationByteOffset = 0, long byteCount = -1)
	public void read(Array<T> destination, int sourceIndex = 0, int destinationIndex = 0, int count = -1, long timeoutMilliseconds = 30000)
	public Array<T> toArray(int sourceIndex = 0, int count = -1, long timeoutMilliseconds = 30000)
	public Bytes toBytes(long byteOffset = 0, long byteCount = -1, long timeoutMilliseconds = 30000)
	public void clearZero()

	/* Single elements of a SHARED, UPLOAD or READBACK buffer; throws on DEVICE storage. */
	public T get(int index)
	public void set(int index, T value)

	/* IGPUBuffer */
	public GPUDevice device()
	public bool isOpen()
	public unsigned long long byteCount()
	public int elementSize()
	public int elementCount()
	public GPUBufferStorage storage()
	public BtrcGpuBuffer driverBuffer()
	public void close()
}

/* A read-only buffer over a byte range of a file: mapped and shared with the
 * GPU where the device has GPU_FEATURE_HOST_NO_COPY (Apple silicon), read and
 * uploaded once otherwise. byteOffset must be a multiple of the page size for
 * the zero-copy path; any other offset takes the upload path. Not generic,
 * because a generic class has no static factory; it binds to a ReadBuffer<T>
 * through the IGPUBuffer rule of 2.10. */
class GPUMappedBuffer implements IGPUBuffer {
	class GPUMappedBuffer open(GPUDevice device, string path, unsigned long long byteOffset, unsigned long long byteCount, int elementSize)
	public bool isZeroCopy()
	/* plus every IGPUBuffer method */
}

/* ---- Library.GPU.GPUTexture ---- */
enum GPUTextureFormat {
	GPU_FORMAT_RGBA8_UNORM, GPU_FORMAT_BGRA8_UNORM, GPU_FORMAT_R8_UNORM, GPU_FORMAT_R16_UINT,
	GPU_FORMAT_RGBA16_FLOAT, GPU_FORMAT_RGBA32_FLOAT, GPU_FORMAT_RGB10A2_UNORM,       /* existing seven, same order */
	GPU_FORMAT_RG8_UNORM, GPU_FORMAT_RGBA8_UNORM_SRGB, GPU_FORMAT_BGRA8_UNORM_SRGB, GPU_FORMAT_R16_FLOAT,
	GPU_FORMAT_RG16_FLOAT, GPU_FORMAT_R32_UINT, GPU_FORMAT_R32_SINT, GPU_FORMAT_R32_FLOAT, GPU_FORMAT_RG32_FLOAT,
	GPU_FORMAT_DEPTH32_FLOAT, GPU_FORMAT_DEPTH32_FLOAT_STENCIL8
};

const int GPU_TEXTURE_USE_SAMPLED = 1;
const int GPU_TEXTURE_USE_STORAGE = 2;
const int GPU_TEXTURE_USE_RENDER_TARGET = 4;
const int GPU_TEXTURE_USE_COPY_SOURCE = 8;

class GPUTextureFormats {
	class int bytesPerPixel(GPUTextureFormat format)
	class bool isFilterable(GPUTextureFormat format)
	class float halfToFloat(unsigned short halfBits)
}

class GPUTexture2D {
	class GPUTexture2D create(GPUDevice device, int width, int height, GPUTextureFormat format, int usage = GPU_TEXTURE_USE_SAMPLED, bool linearFilter = true, int mipLevels = 1, int sampleCount = 1)
	class GPUTexture2D fromImage(GPUDevice device, Image image, bool linearFilter = true)

	public GPUDevice device()
	public bool isOpen()
	public int width()
	public int height()
	public int mipLevels()
	public int sampleCount()
	public GPUTextureFormat format()

	public void uploadBytes(Array<unsigned char> data, int bytesPerRow)
	public void uploadRegionBytes(Array<unsigned char> data, int dstX, int dstY, int width, int height, int srcBytesPerRow)
	public void uploadImage(Image image)
	public void uploadImageRegion(Image image, int dstX, int dstY)
	public void uploadFloats(Array<float> data)
	public void generateMipmaps(GPUCommandBatch batch)

	public Array<unsigned char> readbackBytes(long timeoutMilliseconds = 30000)
	public Array<float> readbackFloats(long timeoutMilliseconds = 30000)
	public Image readbackImage(long timeoutMilliseconds = 30000)

	public BtrcGpuTexture driverTexture()
	public BtrcGpuSampler driverSampler()     /* the default sampler: clamp, linear or nearest */
	public void close()
}

/* The same members as GPUTexture2D plus `layers()`; every upload and readback
 * takes a trailing `int layer = 0`. */
class GPUTexture2DArray {
	class GPUTexture2DArray create(GPUDevice device, int width, int height, int layers, GPUTextureFormat format, int usage = GPU_TEXTURE_USE_SAMPLED, bool linearFilter = true)
	public int layers()
}

/* The same members as GPUTexture2D plus `depth()`; uploads and readbacks cover
 * the whole volume, slice-major. */
class GPUTexture3D {
	class GPUTexture3D create(GPUDevice device, int width, int height, int depth, GPUTextureFormat format, int usage = GPU_TEXTURE_USE_SAMPLED, bool linearFilter = true)
	public int depth()
}

/* ---- Library.GPU.GPUSampler ---- */
enum GPUFilter { GPU_FILTER_NEAREST, GPU_FILTER_LINEAR };
enum GPUAddressMode { GPU_ADDRESS_CLAMP_TO_EDGE, GPU_ADDRESS_REPEAT, GPU_ADDRESS_MIRROR_REPEAT };

class GPUSampler {
	class GPUSampler create(GPUDevice device, GPUFilter filter = GPU_FILTER_LINEAR, GPUAddressMode address = GPU_ADDRESS_CLAMP_TO_EDGE, GPUFilter mipFilter = GPU_FILTER_NEAREST, int maxAnisotropy = 1)
	public BtrcGpuSampler driverSampler()
	public void close()
}

/* ---- Library.GPU.GPUFence ---- */
enum GPUFenceState { GPU_FENCE_PENDING, GPU_FENCE_SIGNALED, GPU_FENCE_FAILED };

class GPUFence {
	public GPUFenceState state()
	public GPUFenceState wait(long timeoutMilliseconds = 30000)   /* PENDING means the time ran out */
	public string error()
	public void close()
}

/* ---- Library.GPU.GPUCommandBatch ---- */
class GPUCommandBatch {
	class GPUCommandBatch begin(GPUDevice device)

	/* Typed GPU calls (2.10): the arguments after the declared ones are the kernel's. */
	public void dispatch(GPUComputeShader kernel, int count, GPUArguments arguments)
	public void dispatch2D(GPUComputeShader kernel, int width, int height, GPUArguments arguments)
	public void dispatchGroups(GPUComputeShader kernel, int groupsX, int groupsY, int groupsZ, GPUArguments arguments)
	public void dispatchIndirect(GPUComputeShader kernel, IGPUBuffer groups, long byteOffset, GPUArguments arguments)

	public void copyBufferToBuffer(IGPUBuffer source, long sourceByteOffset, IGPUBuffer destination, long destinationByteOffset, long byteCount)
	public void copyTextureToTexture(GPUTexture2D source, int sourceX, int sourceY, GPUTexture2D destination, int destinationX, int destinationY, int width, int height)
	public void copyTextureLayer(GPUTexture2DArray source, int sourceLayer, GPUTexture2DArray destination, int destinationLayer)

	public GPURenderPass beginRenderPass(GPURenderTargets targets)

	public GPUFence submit()
	public void submitAndWait(long timeoutMilliseconds = 30000)
	public void close()                                           /* discards an unsubmitted batch */

	public void computeBarrier()     /* kept; does nothing: barriers are automatic */
	public void endComputePass()     /* kept; does nothing */

	public BtrcGpuBatch driverBatch()
}

/* ---- Library.GPU.GPURenderPass ---- */
enum GPULoadAction { GPU_LOAD_CLEAR, GPU_LOAD_KEEP, GPU_LOAD_DISCARD };
enum GPUIndexFormat { GPU_INDEX_UINT16, GPU_INDEX_UINT32 };

class GPURenderTargets {
	public GPURenderTargets()
	public GPURenderTargets color(GPUTexture2D target, GPULoadAction load = GPU_LOAD_CLEAR, double red = 0.0, double green = 0.0, double blue = 0.0, double alpha = 1.0)
	public GPURenderTargets colorLayer(GPUTexture2DArray target, int layer, GPULoadAction load = GPU_LOAD_CLEAR, double red = 0.0, double green = 0.0, double blue = 0.0, double alpha = 1.0)
	public GPURenderTargets resolveInto(GPUTexture2D target)       /* MSAA resolve of the last color target added */
	public GPURenderTargets depthStencil(GPUTexture2D target, GPULoadAction load = GPU_LOAD_CLEAR, double depth = 1.0, int stencil = 0)
}

class GPURenderPass {
	public void setViewport(double x, double y, double width, double height, double minDepth = 0.0, double maxDepth = 1.0)
	public void setScissor(int x, int y, int width, int height)
	public void setStencilReference(int reference)
	public void setVertexBuffer(int index, IGPUBuffer buffer, long byteOffset = 0)
	public void setIndexBuffer(IGPUBuffer buffer, GPUIndexFormat format, long byteOffset = 0)

	/* Typed GPU calls, render form (2.10). */
	public void draw(GPURenderPipeline pipeline, int vertexCount, int instanceCount, GPUArguments arguments)
	public void drawIndexed(GPURenderPipeline pipeline, int indexCount, int instanceCount, int firstIndex, int baseVertex, GPUArguments arguments)
	public void drawIndirect(GPURenderPipeline pipeline, IGPUBuffer draws, long byteOffset, int drawCount, GPUArguments arguments)
	public void drawIndexedIndirect(GPURenderPipeline pipeline, IGPUBuffer draws, long byteOffset, int drawCount, GPUArguments arguments)

	public void end()
}

/* ---- Library.GPU.GPURenderPipeline ---- */
enum GPUBlend { GPU_BLEND_NONE, GPU_BLEND_ALPHA, GPU_BLEND_PREMULTIPLIED, GPU_BLEND_ADDITIVE };
enum GPUCompare { GPU_COMPARE_NEVER, GPU_COMPARE_LESS, GPU_COMPARE_EQUAL, GPU_COMPARE_LESS_EQUAL, GPU_COMPARE_GREATER, GPU_COMPARE_NOT_EQUAL, GPU_COMPARE_GREATER_EQUAL, GPU_COMPARE_ALWAYS };
enum GPUTopology { GPU_TOPOLOGY_TRIANGLE_LIST, GPU_TOPOLOGY_TRIANGLE_STRIP, GPU_TOPOLOGY_LINE_LIST, GPU_TOPOLOGY_POINT_LIST };
enum GPUCullMode { GPU_CULL_NONE, GPU_CULL_FRONT, GPU_CULL_BACK };

class GPURenderState {
	public GPURenderState()
	public GPURenderState colorTarget(GPUTextureFormat format, GPUBlend blend = GPU_BLEND_ALPHA)   /* one call per target, in order */
	public GPURenderState depth(GPUTextureFormat format, GPUCompare compare = GPU_COMPARE_LESS, bool write = true)
	public GPURenderState topology(GPUTopology topology)
	public GPURenderState cull(GPUCullMode mode, bool frontCounterClockwise = true)
	public GPURenderState samples(int sampleCount)
}

/* Written GPURenderPipeline<vertexFunction, pixelFunction> where a draw needs
 * the shaders (2.10). Creation blocks while the backend compiles. */
class GPURenderPipeline {
	class GPURenderPipeline create(GPUDevice device, GPUVertexShader vertex, GPUPixelShader pixel, GPURenderState state)
	public GPUDevice device()
	public BtrcGpuPipeline driverPipeline()
	public void close()
}

/* ---- Library.GPU.GPUSurfaceRenderer ---- */
enum GPUFrameAvailability { GPU_SURFACE_FRAME_READY, GPU_SURFACE_FRAME_EMPTY, GPU_SURFACE_FRAME_RETRY, GPU_SURFACE_FRAME_UNAVAILABLE };

class GPUSurfaceRenderer {
	class GPUSurfaceRenderer forSurface(GPUDevice device, BtrcGpuSurfaceSource source, bool capture = false, bool preferHDR = false)
	class GPUSurfaceRenderer offscreen(GPUDevice device, GPUTexture2D target, bool capture = false)

	public bool isOpen()
	public bool isHDR()
	public bool captureEnabled()
	public void requestCapture()
	public int width()
	public int height()
	public GPUTextureFormat format()                     /* replaces nativeFormat() */
	public string error()
	public GPUDevice device()
	public unsigned long long frameNumber()
	public bool frameActive(unsigned long long number)
	public void resize(int width, int height)

	public GPUFrameAvailability beginFrame(double red, double green, double blue, double alpha = 1.0)
	public GPURenderPass pass()                          /* the frame's open render pass; replaces nativePass() */
	public GPUCommandBatch batch()                       /* the frame's batch, for compute and copies before drawing */
	public GPUTexture2D frameTexture()                   /* borrowed; valid until present or discardFrame */
	public void finishDrawing()
	public bool present()
	public unsigned long long presentedCount()
	public void discardFrame()
	public void close()
}

/* ---- Library.GPU.GPUReadback ---- */
enum GPUReadbackState { GPU_READBACK_ENCODED, GPU_READBACK_MAPPING, GPU_READBACK_READY, GPU_READBACK_FAILED, GPU_READBACK_CLOSING, GPU_READBACK_CLOSED };

/* Non-blocking capture of a frame or a buffer. poll() never blocks. */
class GPUReadback implements ICallbackRegistration {
	class GPUReadback create(GPUSurfaceRenderer surface, int maximumPixels = 16777216, CallbackScope? owner = null)
	class GPUReadback ofBuffer(GPUCommandBatch batch, IGPUBuffer source, long byteOffset, long byteCount, CallbackScope? owner = null)
	class GPUReadback ofTexture(GPUCommandBatch batch, GPUTexture2D source, CallbackScope? owner = null)

	public bool submit()
	public GPUReadbackState state()
	public GPUReadbackState poll()
	public bool isOpen()
	public string error()
	public Image takeImage()
	public Bytes takeBytes()
	public CallbackCancellation cancel()
	public CallbackCancellation pollCompletion()
	public CallbackCancellation close()
}

/* ---- Library.GPU.Blas (3E) ---- */
enum BlasType { BLAS_FLOAT, BLAS_FLOAT16, BLAS_BFLOAT16 };

/* One operand: rows x columns, row-major, starting at elementOffset, with
 * rowStride elements between rows (0 means columns). */
class BlasMatrix {
	public BlasMatrix(IGPUBuffer buffer, int rows, int columns, long elementOffset = 0, int rowStride = 0, bool transpose = false)
}

class Blas {
	/* c = alpha * op(a) * op(b) + beta * c. Vendor GEMM where the device has
	 * GPU_FEATURE_BLAS (cuBLAS, MPS), else the tiled @gpu(compute) kernel. */
	class void gemm(GPUCommandBatch batch, BlasType type, BlasMatrix a, BlasMatrix b, BlasMatrix c, float alpha = 1.0f, float beta = 0.0f)
	/* batchCount multiplications; each operand advances by its batch stride in elements. */
	class void gemmBatched(GPUCommandBatch batch, BlasType type, int batchCount, BlasMatrix a, long aBatchStride, BlasMatrix b, long bBatchStride, BlasMatrix c, long cBatchStride, float alpha = 1.0f, float beta = 0.0f)
	class bool usesVendorKernel(GPUDevice device)
}

/* ---- Library.GPU.Collective (3E) ---- */
/* Multi-GPU collectives over NCCL. Available only for CUDA devices on a
 * machine with libnccl; open returns null everywhere else. */
class Collective {
	class Collective? open(Vector<GPUDevice> devices)
	public int deviceCount()
	public void allReduceSum(Vector<IGPUBuffer> buffers, BlasType type, long elementCount)
	public void broadcast(Vector<IGPUBuffer> buffers, BlasType type, long elementCount, int rootDevice)
	public void close()
}
```

`BtrcGpuDevice`, `BtrcGpuBuffer`, `BtrcGpuTexture`, `BtrcGpuSampler`,
`BtrcGpuPipeline`, `BtrcGpuBatch` and `BtrcGpuSurfaceSource` are the opaque
handle and record types of the `Driver` binding. They appear only in the
`driver*` methods and in the two surface entry points.

### 6.4 What stays source-compatible

Nothing that names a shader stays compatible: WGSL strings cannot run without
`wgpu-native`, so `GPUProgram`, `GPUComputeProgram`, `GPUBindLayout`,
`GPUBindResources` and `GPUUniformBuffer` have no successor with the same
shape. What does stay, unchanged in spelling and meaning:

- `GPUDevice.openHeadless()`, `GPUDevice.headless()`, `state()`, `poll()`,
  `error()`, `pumpEvents()`, `maxTextureDimension2D()`,
  `maxTextureArrayLayers()`, `maxBufferSize()`,
  `maxStorageBufferBindingSize()`, `close()`;
- `GPUCommandBatch.begin`, `copyBufferToBuffer`, `submit` (now returns a
  `GPUFence`; discarding the result is legal), `submitAndWait`,
  `computeBarrier`, `endComputePass`, `close`;
- `GPUTextureFormat` and its seven existing values;
- texture `uploadBytes`, `uploadRegionBytes`, `uploadImage`,
  `uploadImageRegion`, `uploadFloats`, `readbackBytes`, `readbackFloats`,
  `readbackImage`, `width`, `height`, `format`, `device`, `isOpen`, `close`
  (on the new class names);
- `GPUSurfaceRenderer.offscreen` (target type changes), `isOpen`, `isHDR`,
  `captureEnabled`, `requestCapture`, `width`, `height`, `error`, `device`,
  `frameNumber`, `frameActive`, `resize`, `beginFrame`, `finishDrawing`,
  `present`, `presentedCount`, `discardFrame`, `close`;
- `GPUReadback.create` and all its instance methods;
- `GPUFrameAvailability`, `GPUDeviceState`, `GPUReadbackState`.

### 6.5 Migration table (porting guide for downstream code)

"Codemod" means `src/devex/migrate.py` can do the row mechanically: a rename
or a fixed rewrite of one expression. "Hand" means the code must be restated.

Two behaviour changes apply to every row:

- **Thread affinity changes.** Today every `Library.GPU` object must be used
  on the thread that created its device. After the change any thread may use a
  device and its objects, one thread at a time; the caller provides the
  exclusion. Surface renderers and surface readbacks remain UI-thread objects.
  Code that hopped to the creating thread only to satisfy the check can stop.
- **Adapter limits change.** Today the device is created with WebGPU's default
  limits unless the stdlib is patched, which caps 2D textures at 8192 pixels.
  After the change every device requests the adapter's maxima and there is no
  option to ask for less. The limit accessors keep their names and now report
  the granted maxima (16384 for 2D textures on Apple silicon). Code that tiled
  images only to stay under 8192 can check `maxTextureDimension2D()` instead.

| Old | New | How |
| --- | --- | --- |
| `import Library.GPU.WebGPU;` | removed | codemod (delete) |
| `import Library.GPU.GPUStorageBuffer;`, `GPUUniformBuffer`, `GPUComputeProgram`, `GPUProgram`, `GPUImageTexture`, `GPUOffscreenTarget`, `GPUCompletionPump` | `Library.GPU.GPUBuffer`, `Library.GPU.GPUTexture`, `Library.GPU.GPURenderPipeline`, `Library.GPU.GPURenderPass` as used | codemod for the buffer and texture imports; the program imports go with their hand-ported code |
| `GPUDevice(instance, surface)` | `GPUDevice.openForSurface(source)` | hand (platform providers only) |
| `GPUDevice.headless()` then a `poll()` loop | unchanged; the loop exits on its first turn | none |
| `GPUDevice.openHeadless()` | unchanged | none |
| `device.nativeInstance()`, `nativeDevice()`, `nativeAdapter()`, `nativeQueue()` | removed; no replacement | hand |
| `device.maxTextureDimension2D()`, `maxTextureArrayLayers()`, `maxBufferSize()`, `maxStorageBufferBindingSize()` | unchanged names; report adapter maxima | none |
| `GPUStorageBuffer.create(device, byteCount, copySrc, uniform)` | `new GPUBuffer<T>(device, byteCount / sizeof(T))` with `T` the element type the shader declares; `copySrc` and `uniform` have no meaning | hand: the element type must be chosen |
| `buffer.writeFloats(data, dstFloatOffset)` | `GPUBuffer<float>.write(data, 0, dstFloatOffset)` | codemod once the buffer's type is known |
| `buffer.writeInts(...)`, `writeUints(...)` | `GPUBuffer<int>.write(...)`, `GPUBuffer<uint>.write(...)` | codemod once the buffer's type is known |
| `buffer.writeBytes(data, dstByteOffset)` | `buffer.writeBytes(bytes, 0, dstByteOffset)` with a `Bytes` source | hand (source type changes from `Array<unsigned char>`) |
| `buffer.readbackFloats()`, `readbackInts()`, `readbackUints()` | `buffer.toArray()` | codemod |
| `buffer.readbackBytes()` | `buffer.toBytes()` | hand (result type is `Bytes`) |
| `buffer.clearZero()`, `byteCount()`, `device()`, `isOpen()`, `close()` | unchanged | none |
| `buffer.nativeBuffer()` | removed | hand |
| `GPUStorageReadbackSlot.create(...)` (not in this tree; from the photo-dev stdlib edits) | `GPUReadback.ofBuffer(batch, buffer, byteOffset, byteCount)` then `poll()` and `takeBytes()` | hand |
| `GPUUniformBuffer(device, floatCount)`, `set(index, value)`, `setAll(array)`, `uploadNow()`, `uploadFor(surface)` | removed. Declare a `struct` with named fields, take it as a parameter of the shader, and pass a value at the dispatch or draw | hand |
| `GPUBindLayout()` and every `add*` method; `GPU_STAGE_*` constants; `GPUBindingKind` | removed. The shader's parameter list is the layout | hand |
| `GPUBindResources()` and `bindUniform`, `bindStorage`, `bindTexture`, `bindTextureLayer`, `bindSampler` | removed. Pass the objects as the trailing arguments of `dispatch`, `dispatch2D` or `draw`, in the shader's parameter order | hand |
| `GPUComputeProgram.create(...)`, `createSync(device, wgsl, layout, entry)` and its `state`, `poll`, `error`, `cancel`, `close` | removed. Write the kernel as a `@gpu(compute)` function. `device.prepare(kernel)` compiles it early; otherwise the first dispatch does | hand: the WGSL becomes btrc |
| `batch.dispatchCompute(program, resources, groupsX, groupsY, groupsZ)` | `batch.dispatch(kernel, count, args...)`, `batch.dispatch2D(kernel, width, height, args...)` or `batch.dispatchGroups(kernel, x, y, z, args...)`. Extents are elements or pixels, not workgroup counts | hand |
| `batch.computeBarrier()`, `batch.endComputePass()` | unchanged calls that do nothing; delete at leisure | codemod (delete) |
| `batch.submit()` | unchanged; now returns a `GPUFence` | none |
| `batch.submitAndWait()` | unchanged; takes an optional time limit, default 30 s, and throws a distinct message on timeout | none |
| `batch.copyBufferToBuffer(src, srcOffset, dst, dstOffset, byteCount)` | unchanged; operands are `IGPUBuffer` | none |
| `batch.copyTextureToTexture(src, srcX, srcY, srcLayer, dst, dstX, dstY, dstLayer, w, h)` | `copyTextureToTexture(src, srcX, srcY, dst, dstX, dstY, w, h)` for 2D textures; `copyTextureLayer` for array layers | hand |
| `batch.beginRenderPass(target, r, g, b, a, layer)` | `batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, r, g, b, a))`, which returns the pass | codemod for `layer == 0`; hand otherwise |
| `batch.drawProgram(program, resources, vertexCount, instanceCount)` | `pass.draw(pipeline, vertexCount, instanceCount, args...)` | hand |
| `batch.endRenderPass()` | `pass.end()` | hand (needs the pass variable) |
| `GPUTexture.create2D(device, w, h, format, storage, renderTarget, copySrc, linearFilter)` | `GPUTexture2D.create(device, w, h, format, usage, linearFilter)` with `usage` the sum of `GPU_TEXTURE_USE_SAMPLED` and, per true flag, `_STORAGE`, `_RENDER_TARGET`, `_COPY_SOURCE` | codemod |
| `GPUTexture.createArray(device, w, h, layers, format, storage, copySrc, linearFilter)` | `GPUTexture2DArray.create(device, w, h, layers, format, usage, linearFilter)` | codemod |
| `GPUTexture.create3D(device, w, h, depth, format, copySrc, linearFilter)` | `GPUTexture3D.create(device, w, h, depth, format, usage, linearFilter)` | codemod |
| a variable or field of type `GPUTexture` | `GPUTexture2D`, `GPUTexture2DArray` or `GPUTexture3D`, from its factory | codemod when the factory is in the same file; hand otherwise |
| `texture.depthOrLayers()`, `dimension()` | `layers()` or `depth()` on the specific class | hand |
| `texture.uploadBytes`, `uploadRegionBytes`, `uploadImage`, `uploadImageRegion`, `uploadFloats`, `readbackBytes`, `readbackFloats`, `readbackImage` | unchanged; the readbacks take an optional time limit | none |
| `GPUTexture.bytesPerPixel(f)`, `isFilterableFormat(f)`, `halfToFloat(b)` | `GPUTextureFormats.bytesPerPixel(f)`, `isFilterable(f)`, `halfToFloat(b)` | codemod |
| `GPUTexture.toNativeFormat(f)`, `texture.nativeFormat()`, `nativeTexture()`, `nativeView()`, `nativeLayerView(layer)`, `nativeSampler()` | removed | hand |
| `GPUImageTexture(device, image)` | `GPUTexture2D.fromImage(device, image)` | codemod |
| `imageTexture.update(image)`, `updateRegion(image, x, y, w, h)` | `texture.uploadImage(image)`, `texture.uploadImageRegion(regionImage, x, y)` | codemod for `update`; hand for `updateRegion` |
| `imageTexture.viewFor(surface)`, `nativeView()`, `nativeSampler()` | removed; pass the texture to the draw | hand |
| `GPUOffscreenTarget(device, format)` and `resize` | a `GPUTexture2D` with `GPU_TEXTURE_USE_RENDER_TARGET`; recreate it to resize | hand |
| `GPUProgram.create(...)`, `createWithLayout(...)`, `createWithLayoutSync(...)`, `state`, `poll`, `error`, `cancel` | `GPURenderPipeline.create(device, vertexFunction, pixelFunction, state)` with `@gpu(vertex)` and `@gpu(pixel)` functions; creation is synchronous | hand: the WGSL becomes btrc |
| `program.draw(surface, uniform, vertexCount, texture)`, `program.drawInstanced(surface, resources, vertexCount, instanceCount)` | `surface.pass().draw(pipeline, vertexCount, instanceCount, args...)` | hand |
| `GPUSurfaceRenderer(device, surface, capture, target, preferHDR)` | `GPUSurfaceRenderer.forSurface(device, source, capture, preferHDR)` | hand (platform providers only) |
| `GPUSurfaceRenderer.offscreen(device, offscreenTarget, capture)` | `GPUSurfaceRenderer.offscreen(device, texture2D, capture)` | hand |
| `surface.nativeFormat()` | `surface.format()`, a `GPUTextureFormat` | codemod |
| `surface.nativePass()`, `nativeEncoder()`, `nativeTexture()` | `surface.pass()`, `surface.batch()`, `surface.frameTexture()` | codemod for the name; hand where the result's WebGPU methods were used |
| `IGPUView.createProgram(source, uniformFloatCount, textured, sourceOver, vertexEntry, fragmentEntry)` | `IGPUView.createPipeline(vertexFunction, pixelFunction, state)` (3F) | hand |
| `IGPUView.frameRenderer()`, `beginFrame`, `readback`, `requestCapture`, `poll`, `error`, `backingScale`, `pixelWidth`, `pixelHeight`, `setExtendedDynamicRange`, `isHDR` | unchanged | none |
| `ImageGrid.createForFormat`, `createForSurface`, `renderGridOffscreen(target, ...)`, `renderGridToSurface(...)` | unchanged names; `GPUTexture` parameters become `GPUTexture2D`; the constructor taking a `WGPUTextureFormat` is removed | none for callers of the two factories |
| `ImageGallery(window, view, source, options, enableStreaming, verifyCapture)`, `view()` | unchanged | none |
| `ImageGallery.setActiveViewerTextureOverride(itemIndex, GPUTexture?)` | parameter type `GPUTexture2D?` | codemod with the texture rows |
| `ImageMicroAtlas`, `ImageThumbnailAtlas` constructors; `.texture` field | unchanged constructors; `.texture` is a `GPUTexture2DArray` | none |
| `ImagePreviewCache.getTexture`, `uploadImage`; `ImagePreviewEntry(itemIndex, texture, tick, pinned)` | `GPUTexture2D` in place of `GPUTexture` | codemod with the texture rows |
| bare `@gpu` kernels, `gpu_id()`, array-returning kernels, kernel calls | section 2.11 | codemod for the declaration, hand for call sites |

Order of work for a compute-heavy application: port each WGSL string to a
`@gpu(compute)` function with a settings `struct`; replace its layout, resource
and uniform objects with the trailing arguments of a dispatch; then run the
codemod for the renames. The compiler reports every mismatch between a kernel
and a dispatch (D28), so the port is checked as it is written.

## 7. `Library.ML` (slice 3E)

Package `btrc_stdlib_ml` at `src/stdlib/ML/`, depending on `core`, `gpu` and
`system_filesystem`. Exports: `Tensor`, `Tape`, `Optimizers`, `Kernels`,
`Safetensors`, `GGUF`.

```btrc
/* ---- Library.ML.Tensor ---- */
enum TensorType { TENSOR_FLOAT, TENSOR_FLOAT16, TENSOR_BFLOAT16, TENSOR_INT, TENSOR_UINT8, TENSOR_Q4_0, TENSOR_Q8_0 };

/* An N-dimensional row-major view over an IGPUBuffer: shape, strides in
 * elements, an element offset, a type. Views share storage; no method copies
 * unless its name says so. Q4_0 and Q8_0 tensors hold GGUF blocks and support
 * only dequantize, shape queries and serialization. */
class Tensor {
	class Tensor zeros(GPUDevice device, Vector<int> shape, TensorType type = TENSOR_FLOAT)
	class Tensor fromFloats(GPUDevice device, Vector<int> shape, Array<float> values, TensorType type = TENSOR_FLOAT)
	class Tensor fromInts(GPUDevice device, Vector<int> shape, Array<int> values)
	class Tensor fromBuffer(IGPUBuffer buffer, Vector<int> shape, TensorType type, long elementOffset = 0)

	public GPUDevice device()
	public TensorType type()
	public int rank()
	public Vector<int> shape()
	public int dimension(int axis)
	public long elementCount()
	public bool isContiguous()
	public IGPUBuffer buffer()
	public long elementOffset()

	/* Views. */
	public Tensor reshape(Vector<int> shape)
	public Tensor transpose(int axisA, int axisB)
	public Tensor slice(int axis, int start, int length)
	public Tensor select(int axis, int index)

	/* Copies, bulk. */
	public Tensor contiguous(GPUCommandBatch batch)
	public Tensor cast(GPUCommandBatch batch, TensorType type)
	public Tensor dequantize(GPUCommandBatch batch, TensorType type = TENSOR_FLOAT)
	public void writeFloats(Array<float> values, long elementOffset = 0)
	public Array<float> toFloats(long timeoutMilliseconds = 30000)
	public Array<int> toInts(long timeoutMilliseconds = 30000)
	public float item(long timeoutMilliseconds = 30000)        /* a one-element tensor */
	public void close()
}

/* ---- Library.ML.Tape ---- */
/* A trainable tensor: its value, its accumulated gradient and, for mixed
 * precision, the float master copy the optimizer updates. */
class Parameter {
	public Parameter(string name, Tensor value, bool keepFloatMaster = false)
	public string name()
	public Tensor value()
	public Tensor gradient()
	public Tensor? master()
	public void zeroGradient(GPUCommandBatch batch)
}

interface ICheckpointBlock {
	Tensor forward(Tape tape, Tensor input);
}

/* Reverse-mode automatic differentiation. Every operation records into the
 * tape's current batch and returns a new tensor; backward replays the record
 * in reverse and accumulates into each Parameter's gradient. One tape, one
 * thread. */
class Tape {
	public Tape(GPUDevice device, TensorType computeType = TENSOR_FLOAT)
	public GPUDevice device()
	public Tensor parameter(Parameter parameter)                 /* the tracked value of a Parameter */
	public Tensor constant(Tensor value)

	public Tensor add(Tensor a, Tensor b)                         /* broadcasting */
	public Tensor subtract(Tensor a, Tensor b)
	public Tensor multiply(Tensor a, Tensor b)
	public Tensor divide(Tensor a, Tensor b)
	public Tensor scale(Tensor a, float factor)
	public Tensor matmul(Tensor a, Tensor b)                      /* Library.GPU.Blas */
	public Tensor reshape(Tensor a, Vector<int> shape)
	public Tensor transpose(Tensor a, int axisA, int axisB)
	public Tensor concatenate(Vector<Tensor> parts, int axis)
	public Tensor sum(Tensor a, int axis, bool keepDimension = false)
	public Tensor mean(Tensor a, int axis, bool keepDimension = false)
	public Tensor silu(Tensor a)
	public Tensor gelu(Tensor a)
	public Tensor softmax(Tensor a, int axis = -1)
	public Tensor rmsNorm(Tensor a, Tensor weight, float epsilon = 1e-6f)
	public Tensor layerNorm(Tensor a, Tensor weight, Tensor bias, float epsilon = 1e-5f)
	public Tensor rope(Tensor a, int positionOffset = 0, float base = 10000.0f)
	public Tensor embedding(Tensor table, Tensor tokenIds)
	public Tensor attention(Tensor query, Tensor key, Tensor value, bool causal = true)   /* tiled; heads on axis 1 */
	public Tensor crossEntropy(Tensor logits, Tensor targetIds)                            /* mean over elements, a scalar */
	public Tensor checkpoint(ICheckpointBlock block, Tensor input)                         /* recompute in backward, keep no activations */

	public void backward(Tensor loss)
	public float clipGradients(Vector<Parameter> parameters, float maximumNorm)            /* returns the norm before clipping */
	public void flush(long timeoutMilliseconds = 30000)          /* submit the current batch and wait */
	public void reset()                                           /* drop the record; keep parameters */
	public void close()
}

/* ---- Library.ML.Optimizers ---- */
interface IOptimizer {
	void step(GPUCommandBatch batch);
	void zeroGradients(GPUCommandBatch batch);
}

struct AdamSettings {
	float learningRate;
	float beta1;
	float beta2;
	float epsilon;
	float weightDecay;
	float biasCorrection1;
	float biasCorrection2;
}

class AdamW implements IOptimizer {
	public AdamW(Vector<Parameter> parameters, float learningRate = 1e-3f, float beta1 = 0.9f, float beta2 = 0.999f, float epsilon = 1e-8f, float weightDecay = 0.01f)
	public void setLearningRate(float learningRate)
	public int stepCount()
	public void step(GPUCommandBatch batch)
	public void zeroGradients(GPUCommandBatch batch)
}

class SGD implements IOptimizer {
	public SGD(Vector<Parameter> parameters, float learningRate, float momentum = 0.0f)
	public void step(GPUCommandBatch batch)
	public void zeroGradients(GPUCommandBatch batch)
}

/* ---- Library.ML.Safetensors / Library.ML.GGUF ---- */
class SafetensorsFile {
	class SafetensorsFile open(string path)
	public Vector<string> names()
	public Vector<int> shapeOf(string name)
	public TensorType typeOf(string name)
	public Map<string, string> metadata()
	/* Maps the tensor's bytes: zero-copy with GPU_FEATURE_HOST_NO_COPY when the
	 * tensor's file offset is page-aligned, one upload otherwise. */
	public Tensor load(GPUDevice device, string name)
	class void save(string path, Map<string, Tensor> tensors, Map<string, string> metadata, long timeoutMilliseconds = 30000)
	public void close()
}

class GGUFFile {
	class GGUFFile open(string path)
	public Vector<string> names()
	public Vector<int> shapeOf(string name)
	public TensorType typeOf(string name)
	public string? metadataString(string key)
	public long? metadataInteger(string key)
	public double? metadataNumber(string key)
	public Vector<string> metadataStrings(string key)
	public Tensor load(GPUDevice device, string name)            /* Q4_0 and Q8_0 stay quantized; use Tensor.dequantize */
	public void close()
}
```

**Fused kernels** (`Library.ML.Kernels`). Each is a `@gpu(compute)` function
that runs unchanged on Metal, Vulkan and CUDA. Strided or broadcast operands
are described by a settings struct, never by extra buffers. `Tape` and the
optimizers are their only intended callers, but they are public and usable
directly. Every settings struct is declared beside its kernel.

```btrc
/* Elementwise and broadcast. BroadcastSettings holds rank, the three shapes
 * and strides (up to 6 axes) and the element offsets. operation selects
 * add, subtract, multiply, divide, maximum, minimum. */
@gpu(compute) void broadcastBinary(ElementIndex element, BroadcastSettings settings, ReadBuffer<float> left, ReadBuffer<float> right, ReadWriteBuffer<float> result)
@gpu(compute) void scaleAdd(ElementIndex element, float scale, float offset, ReadBuffer<float> input, ReadWriteBuffer<float> result)
@gpu(compute) void accumulate(ElementIndex element, float scale, ReadBuffer<float> source, ReadWriteBuffer<float> target)      /* target += scale * source */
@gpu(compute) void reduceSum(ElementIndex element, ReduceSettings settings, ReadBuffer<float> input, ReadWriteBuffer<float> result)

/* Activations, forward and backward. */
@gpu(compute) void siluForward(ElementIndex element, ReadBuffer<float> input, ReadWriteBuffer<float> result)
@gpu(compute) void siluBackward(ElementIndex element, ReadBuffer<float> input, ReadBuffer<float> upstream, ReadWriteBuffer<float> gradient)
@gpu(compute) void geluForward(ElementIndex element, ReadBuffer<float> input, ReadWriteBuffer<float> result)
@gpu(compute) void geluBackward(ElementIndex element, ReadBuffer<float> input, ReadBuffer<float> upstream, ReadWriteBuffer<float> gradient)

/* Normalization. One element per row; NormSettings holds rowLength, rowCount, epsilon. */
@gpu(compute) void rmsNormForward(ElementIndex row, NormSettings settings, ReadBuffer<float> input, ReadBuffer<float> weight, ReadWriteBuffer<float> result, ReadWriteBuffer<float> inverseRms)
@gpu(compute) void rmsNormBackward(ElementIndex row, NormSettings settings, ReadBuffer<float> input, ReadBuffer<float> weight, ReadBuffer<float> inverseRms, ReadBuffer<float> upstream, ReadWriteBuffer<float> inputGradient, ReadWriteBuffer<Atomic<uint>> weightGradientBits)
@gpu(compute) void layerNormForward(ElementIndex row, NormSettings settings, ReadBuffer<float> input, ReadBuffer<float> weight, ReadBuffer<float> bias, ReadWriteBuffer<float> result, ReadWriteBuffer<float> statistics)
@gpu(compute) void layerNormBackward(ElementIndex row, NormSettings settings, ReadBuffer<float> input, ReadBuffer<float> weight, ReadBuffer<float> statistics, ReadBuffer<float> upstream, ReadWriteBuffer<float> inputGradient, ReadWriteBuffer<float> rowWeightGradient, ReadWriteBuffer<float> rowBiasGradient)

/* Rotary position embedding, in place over pairs. */
@gpu(compute) void ropeApply(ElementIndex pair, RopeSettings settings, ReadWriteBuffer<float> values)

/* Softmax and cross-entropy over rows. */
@gpu(compute) void softmaxForward(ElementIndex row, NormSettings settings, ReadBuffer<float> logits, ReadWriteBuffer<float> probabilities)
@gpu(compute) void softmaxBackward(ElementIndex row, NormSettings settings, ReadBuffer<float> probabilities, ReadBuffer<float> upstream, ReadWriteBuffer<float> gradient)
@gpu(compute) void crossEntropyForward(ElementIndex row, NormSettings settings, ReadBuffer<float> logits, ReadBuffer<int> targets, ReadWriteBuffer<float> rowLoss, ReadWriteBuffer<float> probabilities)
@gpu(compute) void crossEntropyBackward(ElementIndex row, NormSettings settings, ReadBuffer<float> probabilities, ReadBuffer<int> targets, float scale, ReadWriteBuffer<float> gradient)

/* Embedding lookup and its scatter-add gradient. */
@gpu(compute) void embeddingForward(ElementIndex element, EmbeddingSettings settings, ReadBuffer<float> table, ReadBuffer<int> tokens, ReadWriteBuffer<float> result)
@gpu(compute) void embeddingBackward(ElementIndex element, EmbeddingSettings settings, ReadBuffer<int> tokens, ReadBuffer<float> upstream, ReadWriteBuffer<Atomic<uint>> tableGradientBits)

/* Tiled attention: one workgroup per (query tile, head). Streams key tiles
 * through SharedMemory with a running maximum and sum, so no score matrix is
 * stored. The backward kernel recomputes the scores. */
@gpu(compute, workgroup = [16, 16, 1]) void attentionForward(WorkgroupPosition position, AttentionSettings settings, ReadBuffer<float> query, ReadBuffer<float> key, ReadBuffer<float> value, ReadWriteBuffer<float> result, ReadWriteBuffer<float> rowStatistics, SharedMemory<float, 256> tile)
@gpu(compute, workgroup = [16, 16, 1]) void attentionBackward(WorkgroupPosition position, AttentionSettings settings, ReadBuffer<float> query, ReadBuffer<float> key, ReadBuffer<float> value, ReadBuffer<float> rowStatistics, ReadBuffer<float> upstream, ReadWriteBuffer<float> queryGradient, ReadWriteBuffer<Atomic<uint>> keyGradientBits, ReadWriteBuffer<Atomic<uint>> valueGradientBits, SharedMemory<float, 256> tile)

/* Portable GEMM for Library.GPU.Blas when the device has no vendor kernel. */
@gpu(compute, workgroup = [8, 8, 1]) void gemmTiled(WorkgroupPosition position, GemmSettings settings, ReadBuffer<float> a, ReadBuffer<float> b, ReadWriteBuffer<float> c, SharedMemory<float, 128> tile)

/* Optimizers. */
@gpu(compute) void adamStep(ElementIndex element, AdamSettings settings, ReadBuffer<float> gradients, ReadWriteBuffer<float> weights, ReadWriteBuffer<float> firstMoment, ReadWriteBuffer<float> secondMoment)
@gpu(compute) void sgdStep(ElementIndex element, float learningRate, float momentum, ReadBuffer<float> gradients, ReadWriteBuffer<float> weights, ReadWriteBuffer<float> velocity)
@gpu(compute) void gradientSquareSum(ElementIndex element, ReadBuffer<float> gradients, ReadWriteBuffer<Atomic<uint>> partialSumBits)

/* Mixed precision and quantization. */
@gpu(compute) void floatToBFloat16(ElementIndex element, ReadBuffer<float> input, ReadWriteBuffer<BFloat16> result)
@gpu(compute) void bfloat16ToFloat(ElementIndex element, ReadBuffer<BFloat16> input, ReadWriteBuffer<float> result)
@gpu(compute) void floatToFloat16(ElementIndex element, ReadBuffer<float> input, ReadWriteBuffer<Float16> result)
@gpu(compute) void float16ToFloat(ElementIndex element, ReadBuffer<Float16> input, ReadWriteBuffer<float> result)
@gpu(compute) void dequantizeQ4(ElementIndex block, ReadBuffer<uint> blocks, ReadWriteBuffer<float> result)     /* GGUF Q4_0: 32 weights per 18-byte block, read as words */
@gpu(compute) void dequantizeQ8(ElementIndex block, ReadBuffer<uint> blocks, ReadWriteBuffer<float> result)     /* GGUF Q8_0: 32 weights per 34-byte block */
```

A `ReadWriteBuffer<Atomic<uint>>` named `...Bits` accumulates floats from many
invocations by a compare-free scheme: the kernel adds fixed-point contributions
with `fetchAdd`, and a second, single-writer kernel (`accumulate`) folds the
result into the float gradient. Mixed precision: `Tape` with
`computeType = TENSOR_BFLOAT16` stores activations and working weights as
`BFloat16`, runs kernels on `float` values converted at each load and store
(2.3), and `AdamW` updates each `Parameter`'s float master and writes the
`BFloat16` working copy back.

## 8. Ownership map

No two slices edit the same file. A slice that needs something in another
slice's file gets it from this document, which already states it, never by
editing the file. Merge order: 3A and 3B first (either order), then 3C, 3D and
3E (any order), then 3F. All six can be written at the same time.

### 8.1 Rules for the files several slices could want

| File or area | Owner | What the others do instead |
| --- | --- | --- |
| Everything under `src/compiler/python/` and `src/compiler/btrc/` except the six emitter files below | 3A | nothing; the emitters need only the IR records, which are committed |
| `backend/msl_emitter.py`, `ir/gpu/Msl.btrc` | 3C | 3A commits a placeholder at each of the six backend emitter paths (the frozen class whose `emit` raises "not implemented") so its registry imports resolve. At merge the backend slice's file replaces the placeholder whole; that add/add conflict is resolved by taking the backend slice's side, always. |
| `backend/spirv_emitter.py`, `ir/gpu/Spirv.btrc` | 3D | as above |
| `backend/ptx_emitter.py`, `ir/gpu/Ptx.btrc` | 3E | as above |
| `docs/design/compiler-structure.md`, `AGENTS.md`, `tests/unit/python/test_python_compiler_structure.py`, `tests/unit/btrc/test_compiler_structure_contract.py` | 3A | 3A writes the final inventory for all of Checkpoint 3, including the six emitter files, once |
| `src/language/**`, `src/compiler/codegen/**`, every generated source | 3A | a backend that needs a built-in's spelling or a reserved word adds nothing: `gpu.toml` carries all four backends' columns, filled by 3A from section 4.4 |
| `src/runtime/core/**` | 3A | |
| `src/runtime/gpu/**` | 3B | a backend that finds a gap in `btrc_gpu_driver.h` reports it to the coordinator; it does not edit the header |
| `src/stdlib/GPU/*.btrc`, `src/stdlib/GPU/btrc.toml`, `src/stdlib/GPU/DriverImports.h` | 3B, except `Blas.btrc` and `Collective.btrc` (3E) | 3B's manifest lists `Blas`, `Collective`, the three backend sources, `Cuda/CudaCollective.c` and its binding header `Cuda/CudaCollective.h` by the names in this document |
| `src/stdlib/GPU/Metal/**` | 3C | |
| `src/stdlib/GPU/Vulkan/**` | 3D | |
| `src/stdlib/GPU/Cuda/**`, `src/stdlib/ML/**` | 3E | |
| `src/stdlib/btrc.toml`, `src/stdlib/btrc.lock`, `src/stdlib/README.md` | 3B | 3B adds the `ML` package entry for 3E (`btrc_stdlib_ml`, path `ML`) |
| `src/stdlib/btrc.symbols` and every other generated index | regenerated at each merge by the merging slice | never hand-merged |
| `src/stdlib/UI/**` (all of it, including `UI/Native/btrc.toml` and every per-OS surface file) | 3F | 3C and 3D consume a `BtrcGpuSurfaceSource` (5.7) and never touch the UI package |
| `Makefile`, `src/runtime/link_plan/**` | 3B until 3B merges, then 3F | 3D and 3E need no target: their tests are pytest files |
| `flake.nix`, `nix/**` | 3D until 3D merges (adds `spirv-tools`, and the Vulkan loader with MoltenVK for the Darwin shell), then 3F (removes `wgpu-native`) | 3B, 3C and 3E need nothing from nix |
| `.github/**` (workflows, tiers, expected-skip manifests) | 3F | every slice's skip reasons are fixed in section 9.7, so 3F writes the rules without asking |
| `tests/stdlib-dependencies.toml`, `tests/harness/**` | 3F, except `tests/harness/corpus.py` and `runner*.py` (3A) | 3E's new corpus directory `tests/corpus/ml` is discovered like any other |
| `src/devex/**` | 3A | formatter, LSP data and `migrate.py` follow the grammar |
| `docs/design/gpu-native.md` | the coordinator | a slice proposes a change; it does not edit this file |

### 8.2 Files per slice

**3A: frontend, `IRGpuModule`, WGSL.**

- Creates: `src/language/gpu.toml`; `src/compiler/codegen/gpu.py`;
  `src/compiler/python/gpu/__init__.py`, `gpu/generated.py`, `gpu/catalog.py`
  (`GpuCatalog`); `src/compiler/python/backend/gpu_shaders.py`
  (`GpuShaderEmitters`, `GpuShaderPayload`, `GpuEmissionError`);
  `src/compiler/btrc/generated/gpu/Tables.btrc`, `ir/gpu/Catalog.btrc`
  (`GpuCatalog`), `ir/gpu/Shaders.btrc` (`GpuShaderEmitters`),
  `ir/gpu/Verifier.btrc` (`GpuModuleVerifier`); the six placeholders.
- Rewrites: `analyzer/gpu.py` (`GpuAnalyzer`, `GpuStructLayout`, the call-graph
  validator), `ir/lowering/gpu.py` (`GpuLowerer`), `backend/wgsl_emitter.py`;
  `analyzer/GPU.btrc`, `ir/gpu/Pipeline.btrc`, `ir/gpu/Wgsl.btrc`.
- Edits: `grammar.ebnf`, `ast.asdl`, `codegen/main.py`, `codegen/verification.py`
  and the generated sources; both parsers and canonical AST renderers; both
  analyzers' type, expression, call and declaration owners (built-in types,
  typed calls, shader refinement); `ir/nodes.py` and `ir/Model.btrc` (add the
  `IRModule` field, `IRStaticAssert`, delete the old kernel records); both
  verifiers, optimizers and C emitters; both CLIs and option records;
  `artifacts/package_archive.py` and `artifacts/PackageArchive.btrc` (keep
  GPU-eligible bodies); `src/runtime/core/btrc_rt.h`, `gpu.c`, `manifest.toml`;
  `src/devex/formatter/**`, `src/devex/migrate.py`, generated LSP data.
- Tests: section 9.1.
- Inventory: Python +4, btrc +4.

**3B: driver front and `Library.GPU`.**

- Creates: `src/runtime/gpu/btrc_gpu.c` (rewritten in place);
  `src/stdlib/GPU/DriverImports.h`, `Driver.btrc`, `GPUBuffer.btrc`,
  `GPUSampler.btrc`, `GPUFence.btrc`, `GPURenderPass.btrc`,
  `GPURenderPipeline.btrc`.
- Rewrites: `GPUDevice.btrc`, `GPUCommandBatch.btrc`, `GPUTexture.btrc`,
  `GPUSurfaceRenderer.btrc`, `GPUReadback.btrc`, `btrc.toml`.
- Deletes: `src/runtime/gpu/btrc_gpu_async.c`, `btrc_gpu_async.h`,
  `btrc_gpu_compute_internal.h`, `btrc_gpu_compute_singleton.h`,
  `btrc_gpu_pending_list.h`; `src/stdlib/GPU/GPUProgram.btrc`,
  `GPUComputeProgram.btrc`, `GPUUniformBuffer.btrc`, `GPUStorageBuffer.btrc`,
  `GPUImageTexture.btrc`, `GPUOffscreenTarget.btrc`, `GPUCompletionPump.btrc`,
  `WebGPU.btrc`, `WebGPUCompat.c`, `WebGPUImports.h`.
- Edits: `Makefile` (`gpu` and `gpu-required` build the front and the
  platform's backends into `libbtrc_gpu.a` for the native tests),
  `src/runtime/link_plan/hosted_platform.py` (`GPU_RUNTIME_HEADERS` names the
  three deleted headers; it becomes `("btrc_gpu_driver.h",)`),
  `src/stdlib/btrc.toml`, `btrc.lock`, `README.md`.
- Tests: section 9.2. Inventory: none.

**3C: Metal.**

- Creates: `backend/msl_emitter.py`, `ir/gpu/Msl.btrc`;
  `src/stdlib/GPU/Metal/MetalDriver.m` and private headers beside it (the
  `blas_gemm` member over `MPSMatrixMultiplication` lives here).
- Tests: section 9.3. Inventory: Python +1, btrc +1.

**3D: Vulkan.**

- Creates: `backend/spirv_emitter.py`, `ir/gpu/Spirv.btrc`;
  `src/stdlib/GPU/Vulkan/VulkanDriver.c`, private headers, and
  `Vulkan/khronos/` (the Khronos `vulkan_core.h`, `vk_platform.h` and the
  three platform headers, Apache-2.0 OR MIT, with their notice).
- Edits: `flake.nix` (dev shell gains `spirv-tools`; the Darwin shell gains the
  Vulkan loader and MoltenVK as test tools).
- Tests: section 9.4. Inventory: Python +1, btrc +1.

**3E: CUDA, Blas, ML.**

- Creates: `backend/ptx_emitter.py`, `ir/gpu/Ptx.btrc`;
  `src/stdlib/GPU/Cuda/CudaDriver.c`, `CudaApi.h` (hand-written declarations
  of the driver API entry points it loads; NVIDIA's headers are not
  redistributable), `CudaCollective.c`, `CudaCollective.h`;
  `src/stdlib/GPU/Blas.btrc`, `Collective.btrc`; `src/stdlib/ML/btrc.toml`,
  `Tensor.btrc`, `Tape.btrc`, `Optimizers.btrc`, `Kernels.btrc`,
  `Safetensors.btrc`, `GGUF.btrc`.
- Tests: section 9.5. Inventory: Python +1, btrc +1.

**3F: GUI migration and `wgpu-native` removal (done; split into 3F-a and 3F-b under A4).**

Amendments A1 through A5 sequenced the transition so `main` stayed buildable while UI consumers migrated: during intermediate integration before 3F-b, `wgpu-native` stayed temporarily behind a `GPU/Wgpu/` driver backend consuming WGSL payloads from `IRGpuModule` (A1), and the legacy WGSL-string classes stayed compiling until their last in-tree UI users were ported (A3). Before 3F-b deleted `wgpu-native`, `btrsmith` golden frames were captured on M1 Max (A5).

- **3F-a (done):** ported `src/stdlib/UI/Native/ImageGrid.btrc` and
  `Shim/ShimPainter.btrc` from inline WGSL to `@gpu(vertex)` and `@gpu(pixel)`
  functions with settings structs; updated `IGPUView.btrc` (`createProgram` to
  `createPipeline`), `ImageGallery.btrc`, `ImageTileCache.btrc`,
  `MacOS/MacOSGPUSurface.btrc`, `MacOS/MacOSGPUView.btrc`,
  `IOS/UIKitSurface.c`, `Shim/ShimSurface.h`, `Shim/ShimGPUSurface.btrc`,
  `Shim/ShimGPUView.btrc`, `Shim/ShimWindow.btrc`, `Shim/ShimView.btrc`,
  `Shim/DialogPump.btrc`, `Linux/Wayland/Surface.c`, `Android/AndroidSurface.c`,
  `Windows/Win32Surface.c`, `UI/Native/btrc.toml`, and `UI/Native/README.md`;
  deleted the legacy WGSL-string classes (`GPUProgram.btrc`,
  `GPUComputeProgram.btrc`, `GPUUniformBuffer.btrc`, `GPUStorageBuffer.btrc`,
  `GPUImageTexture.btrc`, `GPUOffscreenTarget.btrc`, `GPUCompletionPump.btrc`).
- **3F-b (done in `6db468f23`):** deleted `src/stdlib/GPU/Wgpu/`,
  `WebGPU.btrc`, `WebGPUCompat.c`, `WebGPUImports.h`,
  `UI/Native/MacOS/WebGPUSurface.btrc`, `WebGPUSurface.h`,
  `Linux/Wayland/GPUWire.c`, `nix/wgpu-native-prebuilt.nix`,
  `tests/targets/windows_toolchain/wgpu_link_smoke.c`, and
  `tests/native/gpu/webgpu.h`; flipped Linux, Windows, and Android platform
  defaults to `vulkan` in `src/language/gpu.toml` (A2); removed `wgpu-native`
  packages and flags from `flake.nix`, `nix/containerfile.nix`, `Makefile`,
  `tests/stdlib-dependencies.toml`, and `.github/**`; retained `WgslEmitter`
  behind `--gpu-target wgsl`; added `tests/unit/python/test_no_wgpu_native.py`.
  Remaining hardware qualification and E40 presented-frame trials are tracked
  in `PLAN.md`.
- Tests: section 9.6. Inventory: none.

### 8.3 Structure inventory

Counts are deltas on the trees as they stand when a slice merges, because the
exception-lowering work adds files of its own. Today: 96 Python, 104 btrc.

| After | Python | btrc | Files |
| --- | --- | --- | --- |
| 3A | +4 (100) | +4 (108) | `gpu/__init__.py`, `gpu/generated.py`, `gpu/catalog.py`, `backend/gpu_shaders.py`; `generated/gpu/Tables.btrc`, `ir/gpu/Catalog.btrc`, `ir/gpu/Shaders.btrc`, `ir/gpu/Verifier.btrc` |
| 3B | +0 | +0 | |
| 3C | +1 (101) | +1 (109) | `backend/msl_emitter.py`; `ir/gpu/Msl.btrc` |
| 3D | +1 (102) | +1 (110) | `backend/spirv_emitter.py`; `ir/gpu/Spirv.btrc` |
| 3E | +1 (103) | +1 (111) | `backend/ptx_emitter.py`; `ir/gpu/Ptx.btrc` |
| 3F | +0 | +0 | |

3A's own branch carries the placeholders, so its tree already counts +7 on
each side and its structure tests pin 103 and 111 (plus whatever the
exception work added). The table says which slice's real file accounts for
each unit.

## 9. Tests

No test in this section is run while the slices are written; the suites run
once at the end of the checkpoint. Every test that needs hardware or a tool
skips with one of the exact reasons of 9.7.

### 9.1 Slice 3A

| File | Asserts |
| --- | --- |
| `tests/corpus/gpu/*.btrc` (the 80 existing programs, migrated by 2.11) | each compiles on both compilers and prints its golden output; programs that never dispatch need no GPU |
| `tests/corpus/gpu/GpuStructUniform.btrc`, `GpuReadWriteBuffers.btrc`, `GpuStructBuffer.btrc`, `GpuTexture2DLoadStore.btrc`, `GpuTexture3DSample.btrc`, `GpuTextureArray.btrc`, `GpuSharedMemoryBarrier.btrc`, `GpuAtomicHistogram.btrc`, `GpuSharedHelper.btrc`, `GpuVectorMath.btrc`, `GpuMatrixMath.btrc`, `GpuHalfTypes.btrc`, `GpuSwitchLoops.btrc`, `GpuBoundsAndDivision.btrc`, `GpuDispatch2D.btrc`, `GpuWorkgroups.btrc`, `GpuOffscreenTriangle.btrc` (vertex, pixel, `@flat`), `GpuVertexInput.btrc`, `GpuRenderTargets.btrc` (two color targets, depth) | each dispatches or draws through `Library.GPU`, reads the result back and compares it with a CPU computation in the same program; golden `expected/<Name>.stdout`. They run on whichever backend the host has. |
| `tests/corpus/gpu/package/` (a two-package fixture) | an unannotated helper exported from a package archive is reached by a kernel in another package |
| `tests/unit/python/test_gpu_grammar.py`, `tests/unit/btrc/test_gpu_grammar_parity.py` | every production of 2.1 parses to the AST of 2.2; `struct` without `;` and with a declarator both parse; canonical AST dumps are equal across compilers |
| `tests/unit/python/test_analyzer_gpu.py` (rewritten), `tests/unit/btrc/test_gpu_diagnostics_parity.py` (rewritten) | each diagnostic D01 to D35 fires on a minimal program with the exact text, line and column, identically in both compilers |
| `tests/unit/python/test_gpu_struct_layout.py`, `tests/unit/btrc/test_gpu_struct_layout_parity.py` | `GpuStructLayout` for a table of structs (every built-in type, nesting, arrays, `bool`) equals `sizeof`, `_Alignof` and `offsetof` measured by compiling the emitted C with clang and gcc; the `_Static_assert` lines are present |
| `tests/unit/python/test_gpu_ir.py`, `tests/unit/btrc/test_gpu_ir_parity.py` | `--emit-gpu-ir` is byte-identical between compilers over the whole GPU corpus; each invariant of 3.3 is rejected by the verifier when broken by hand |
| `tests/unit/python/test_gpu_typed_calls.py`, `tests/unit/btrc/test_gpu_typed_calls_parity.py` | the emitted C of dispatches and draws matches 4.3; descriptors compile as strict C11 against `btrc_gpu_driver.h`; the refinement rules of 2.10 hold |
| `tests/unit/python/test_wgsl_emitter.py`, `tests/unit/btrc/test_wgsl_emitter_parity.py` | WGSL from `IRGpuModule` for the corpus is accepted by `naga`, is identical between compilers, and D33 fires for each unsupported feature |
| `tests/unit/python/test_gpu_builtin_catalog.py` | `gpu.toml` covers every function of 2.4 with a spelling for each backend; generated tables are current |
| `tests/unit/python/test_gpu_cpu_builtins.py` | each CPU runtime helper agrees with a Python `struct`-rounded float32 reference |
| `tests/unit/python/test_migrate_gpu.py` | the codemod rewrites the three mechanical rows of 2.11 on fixtures |

Deleted or replaced by 3A: `test_gpu_checked_contracts.py`,
`test_gpu_dispatch_contracts.py`, `test_gpu_dispatch_failures.py`,
`test_gpu_dispatch_ir.py`, `test_gpu_inferred_array_bindings.py` (both trees),
`test_gpu_output_result_lifetime.py`, `test_gpu_projection_lifetime.py`,
`test_gpu_compute_pipeline.py`, `test_gpu_boundary.py`,
`test_gpu_explicit_output_bounds.py`, `test_gpu_result_context_contract.py`,
the `gpu_stub_*` harnesses and the `GpuCalled*`/`GpuChecked*`/`GpuCompound*`
fixtures: they test the removed implicit dispatch.

### 9.2 Slice 3B

| File | Asserts |
| --- | --- |
| `tests/native/gpu/fake_driver.c`, `fake_driver.h` | a recording `BtrcGpuDriver` used by the tests below (replaces `fake_webgpu_runtime.*`) |
| `tests/unit/python/test_gpu_driver_header.py` | `btrc_gpu_driver.h` compiles as C11 with `-pedantic-errors -Wall -Wextra -Werror` under clang and gcc and as C++17; enum values match `IRGpuResourceKind`, `IRGpuAccess`, `IRGpuDispatchShape` in both IR models and the `GPU*` enums of `Library.GPU` |
| `tests/unit/python/test_gpu_driver_front.py` (drives `tests/native/gpu/front_*.c`) | every rule of 5.3 rejects with `BTRC_GPU_INVALID_ARGUMENT` before the fake driver is called; the dispatch header and length words are written; extents convert to workgroup counts; the pipeline cache creates one pipeline per descriptor and specialization tuple; selection follows 5.2 including `BTRC_GPU_BACKEND` |
| `tests/unit/python/test_gpu_waits.py` | with a fake driver whose fence never signals, `GPUFence.wait(50)` returns `PENDING` after at least 50 ms of monotonic time, `submitAndWait(50)` throws the timeout message, and a later signal makes both succeed; a failing fence throws the failure message |
| `tests/unit/python/test_gpu_device_limits.py` | `GPUDevice` reports the fake driver's limits unchanged; on a real device `maxTextureDimension2D()` is at least 16384 on Apple silicon and a texture of that width can be created |
| `tests/unit/python/test_gpu_stdlib_api.py` | every declaration of 6.3 exists with that signature (checked from the analyzed stdlib); every `driver*` method the compiler calls exists |
| `tests/corpus/stdlib/GPUBufferRanges.btrc`, `GPUTextureUploads.btrc`, `GPUMappedFile.btrc`, `GPUReadbackPolling.btrc`, `GPUCrossThreadUse.btrc` | bulk `write`/`read`/`toArray` ranges and their bounds errors; uploads and readbacks round-trip; a mapped file's bytes are visible to a kernel and `isZeroCopy()` is true on unified memory; a device created on one thread works on another |

Deleted by 3B: `tests/native/gpu/fake_webgpu_runtime.*`,
`gpu_async_state_machine.c`, `tests/native/gpu_compute_singleton.c`,
`gpu_pending_list.c`, `gpu_runtime_invalid.c`, `gpu_shader_validation.c`,
`tests/unit/python/test_native_gpu_runtime.py`, `test_gpu_async_runtime.py`,
`test_native_webgpu_imports.py`.

### 9.3 Slice 3C

| File | Asserts |
| --- | --- |
| `tests/unit/python/test_msl_emitter.py`, `tests/unit/btrc/test_msl_emitter_parity.py` | MSL for hand-built modules covering every opcode and every row of 4.4; identical between compilers; every corpus entry's MSL compiles with `newLibraryWithSource` through a small Objective-C harness (`tests/native/gpu/metal/CompileProbe.m`) |
| `tests/unit/python/test_msl_struct_layout.py` | for the layout table of 9.1, a kernel writes `sizeof` and member offsets into a buffer and they equal `IRGpuStruct` |
| `tests/unit/python/test_gpu_metal_driver.py` (drives `tests/native/gpu/metal/*.m`) | each `BtrcGpuDriver` member on a real device: storage modes, `wrap_host` shares memory (a kernel's write is visible through the host pointer with no copy), fences signal and time out, limits equal the device's, MSAA resolve, two color targets, depth, indexed, instanced and indirect draws, mip generation |
| `tests/unit/python/test_gpu_metallib.py` | `--gpu-metallib` embeds a library the driver loads |
| `tests/unit/python/test_gpu_blas_metal.py` | `blas_gemm` over MPS against a CPU `double` reference (9.5 tolerances) |
| `tests/unit/python/test_gpu_macos_linkage.py` | `otool -L` of a GPU corpus binary and of a GUI example lists no `libwgpu_native` |

The GPU corpus of 9.1 and the ML suite of 9.5 run on Metal on this Mac. The
macOS `IGPUView` capture tests and `test_image_grid.py` belong to 3F, because
they need the migrated shaders.

### 9.4 Slice 3D

| File | Asserts |
| --- | --- |
| `tests/unit/python/test_spirv_emitter.py`, `tests/unit/btrc/test_spirv_emitter_parity.py` | words for hand-built modules covering every opcode and every row of 4.4; identical between compilers |
| `tests/unit/python/test_spirv_validation.py` | `spirv-val --target-env vulkan1.2` accepts the module of every entry in `tests/corpus/gpu`, `tests/corpus/ml`, `Library.ML.Kernels` and the migrated UI shaders, on both compilers. This is the "`spirv-val` on every emitted module" gate; it needs no GPU. |
| `tests/unit/python/test_gpu_vulkan_driver.py` (drives `tests/native/gpu/vulkan/*.c`) | the members of 9.3's driver test on a Vulkan device, plus: barriers (a read after a write in one batch sees the write, with the validation layer silent when it is installed), image layout tracking across batches, the staging ring, timeline-semaphore fences with timeouts |
| `tests/unit/python/test_gpu_vulkan_metal_parity.py` | on a machine with both backends, each GPU corpus kernel and each ML kernel produces results within 1 ULP of Metal's when it uses only `+ - * /`, `sqrt`, `fma`, comparisons and conversions, and within 4 ULP otherwise; 8-bit render targets differ by at most 1/255 per channel |
| `tests/native/gui/linux/VulkanPresentation.c` with `tests/unit/python/test_gpu_vulkan_surface.py` | a Wayland surface presents a frame and a readback matches |

### 9.5 Slice 3E

| File | Asserts |
| --- | --- |
| `tests/unit/python/test_ptx_emitter.py`, `tests/unit/btrc/test_ptx_emitter_parity.py` | PTX for hand-built compute modules covering every opcode it supports; identical between compilers; D34 |
| `tests/unit/python/test_ptx_assembles.py` | every compute entry's PTX loads with `cuModuleLoadDataEx` |
| `tests/unit/python/test_gpu_cuda_driver.py` (drives `tests/native/gpu/cuda/*.c`) | the compute members on a CUDA device: pinned upload and readback overlap a running kernel, the caching allocator reuses a freed block, fences time out, render members fail with `UNSUPPORTED` |
| `tests/unit/python/test_ml_numerical_parity.py` (drives `tests/corpus/ml/Parity*.btrc`) | for GEMM (including transposed and batched), attention (causal and not), RMSNorm, softmax, cross-entropy: the backend's result against a CPU `double` reference computed in the same program. Tolerance: relative error at most `1e-5` for `float`, `2e-3` for `Float16` and `1e-2` for `BFloat16` storage, with absolute floor `1e-6`. One parametrized case per available backend. |
| `tests/unit/python/test_ml_gradients.py` (drives `tests/corpus/ml/Gradient*.btrc`) | for every `Tape` operation, the analytic gradient against a central finite difference (`h = 1e-3`, `float` compute) within relative `2e-2`; gradient accumulation and clipping |
| `tests/corpus/ml/TensorViews.btrc`, `TensorBulkCopy.btrc`, `SafetensorsRoundTrip.btrc`, `GGUFRead.btrc`, `DequantizeQ4Q8.btrc`, `AdamWStep.btrc`, `MixedPrecision.btrc`, `Checkpointing.btrc` | views share storage; bulk copies; files round-trip byte for byte and map without a copy on unified memory; dequantized values equal a CPU decode; one optimizer step equals the CPU formula; `BFloat16` training keeps a float master |
| `tests/corpus/ml/MiniTransformerTraining.btrc`, `LoraFineTune.btrc`, `AutoregressiveInference.btrc` | a two-layer transformer's loss on a fixed synthetic task falls below a fixed threshold in a fixed number of steps; a LoRA adapter trains with the base frozen; greedy decoding reproduces a memorized sequence. Run on Metal here and on CUDA where there is an NVIDIA GPU. |
| `tests/unit/python/test_gpu_blas.py` | `Blas.gemm` picks the vendor kernel when the device reports `GPU_FEATURE_BLAS` and the tiled kernel otherwise; both pass the GEMM parity cases |
| `tests/unit/python/test_gpu_collective.py` | `Collective.open` returns null without NCCL; with two CUDA devices, `allReduceSum` sums |

### 9.6 Slice 3F

| File | Asserts |
| --- | --- |
| `tests/unit/python/test_image_grid.py` (existing, updated) | `ImageGrid` renders the same pixels as its committed reference through the native backend, within 1/255 |
| the macOS `IGPUView` capture tests (`tests/native/gui/webgpu_child/**` renamed `gpu_child/**`, with `CaptureProbe.m`, `CompletionProbe.*`, `Ownership.btrc`, `Portable.btrc`) and `tests/native/gui/linux/WaylandGPUPresentation.*` | a child GPU view presents, captures and tears down as before, on Metal and on Vulkan |
| `tests/unit/python/test_shim_painter_shaders.py` | `ShimPainter`'s `@gpu` shaders render its primitive set equal to committed references within 1/255 |
| `tests/unit/python/test_wgsl_target_retained.py` | `--gpu-target wgsl` compiles the GPU corpus and the UI shaders (the subset 4.2 allows) to WGSL that `naga` accepts, with no `wgpu-native` on the machine |
| `tests/unit/python/test_no_wgpu_native.py` | no tracked file names `wgpu`, `webgpu.h` or `WGPU` outside this document and the retained-WGSL test; `tests/stdlib-dependencies.toml` lists no third-party native exception; `otool -L` (macOS) and `readelf -d` (Linux) of the built examples list no `wgpu_native` |
| `tests/fixtures/gpu/Triangle.btrc` (rewritten) | the fixture used by the GUI tests draws through `@gpu(vertex)` and `@gpu(pixel)` |

### 9.7 Hardware and tool requirements

This Mac has Metal. It has no NVIDIA GPU, and today no Vulkan loader and no
`spirv-val`. 3D adds `spirv-tools` to the dev shell (so `spirv-val` tests run
here) and the Vulkan loader with MoltenVK to the Darwin dev shell as test
tools (so the Vulkan driver and the Vulkan-against-Metal parity test run
here). If MoltenVK cannot be made to work in the shell, those tests skip with
the reason below and run on Linux CI with lavapipe.

Skip reasons, exact, for the expected-skip manifests 3F maintains:

| Reason string | Tests | Where it is expected |
| --- | --- | --- |
| `requires a Metal device` | 9.3 driver, MSL compile, metallib, MPS, linkage | every non-Apple runner |
| `requires Xcode's metal compiler (xcrun metal)` | `test_gpu_metallib.py` | Macs with only the command line tools; the nix `xcrun` |
| `requires a Vulkan loader and device` | 9.4 driver, surface | this Mac if MoltenVK is not in the shell; hosted macOS runners |
| `requires both a Metal and a Vulkan device` | `test_gpu_vulkan_metal_parity.py` | every runner but this Mac with MoltenVK |
| `requires spirv-val` | `test_spirv_validation.py` | nowhere once 3D lands; a skip is then unexpected |
| `requires an NVIDIA GPU with libcuda` | 9.5 CUDA driver, `test_ptx_assembles.py`, the CUDA cases of the parity and training tests | every runner but the NVIDIA box |
| `requires libnccl and two NVIDIA GPUs` | the two-device case of `test_gpu_collective.py` | every runner here |
| `requires a GPU device` | corpus programs that dispatch or draw; the Metal or Vulkan cases of the ML suites | runners with no GPU and no software Vulkan |
| `requires a Wayland compositor` | `test_gpu_vulkan_surface.py`, the Linux view tests | macOS; headless Linux gates |

A test that needs a backend asks `GPUDevice.isAvailable()` or
`btrc_gpu_available(backend)` and skips with the matching string. It never
passes vacuously.

## 10. Decisions

Each decision was taken to freeze the interface. Those marked **challenge**
are the ones a reviewer should push on, because a different answer is
defensible and changing it later is expensive.

| # | Decision | Reason |
| --- | --- | --- |
| 1 | Stage words (`compute`, `vertex`, `pixel`, `workgroup`, `instance`) are contextual identifiers, not keywords. | Existing code uses these words as names. |
| 2 | The AST carries `GpuStage(string kind, expr* workgroup)` and `string vertex_input`, not sum types with field-less constructors. | No constructor in `ast.asdl` is field-less today; the generators and both canonical renderers are untested for that shape. |
| 3 | **challenge.** Entry points are never called. Implicit synchronous dispatch, array parameters, array results, `gpu_id()`, the status buffer and the CPU fallback are removed. | The plan allows no bare `@gpu` and wants every dispatch typed through `GPUCommandBatch`. Keeping the old call form would keep a second lowering path and a hidden device. The cost: a kernel that today aborts on an out-of-range index or a division by zero no longer reports it, and a program no longer runs its kernels without a GPU. |
| 4 | **challenge.** Typed calls are ordinary stdlib methods whose last parameter is the built-in `GPUArguments`; the compiler checks and packs the trailing arguments. A draw learns its shaders from the static type `GPURenderPipeline<V, P>`, a refinement the compiler checks and erases. | It keeps every driver call in btrc code, makes `dispatch` and `draw` declarable in the stdlib, and types a draw without repeating both shader names at each call. The alternative is to pass the two names to every `draw`. The refinement is a new kind of type argument that both analyzers must implement. |
| 5 | **challenge.** The canonical GPU layout is the C11 layout of the built-in types' C definitions: vectors aligned to their size, three-component vectors 16 bytes. | It is MSL's and `simd`'s native layout, satisfies std430 without the scalar-layout feature, and WGSL reaches it with `@size(16)`. It makes layout a property of a declaration, so it cannot depend on whether some other unit uses the struct on a GPU. The cost: a `Float3` is 16 bytes on the CPU and an `Array<Float3>` wastes a quarter. The alternative, C's natural 12 bytes, needs packed types in MSL, scalar block layout in Vulkan and field splitting in WGSL. |
| 6 | **challenge.** `bool` and `unsigned char` keep their 1-byte C layout in GPU structs and buffers, behind the `STORAGE_8BIT` feature. The WGSL target rejects them. | The plan's own example has a `bool` field, and widening it would change the layout of existing C-compatible structs by a non-local rule. Metal and CUDA read bytes natively; Vulkan needs `storageBuffer8BitAccess`, which desktop drivers and lavapipe have and some Android devices lack. The alternative is to forbid `bool` in GPU structs. |
| 7 | `Float16` and `BFloat16` are storage types: reading converts to `float`, no 16-bit arithmetic exists. | It gives the bandwidth and memory win mixed precision wants with one conversion opcode. Native `bfloat` arithmetic exists only in MSL 3.1; SPIR-V has no widely available `bfloat16`. |
| 8 | **challenge.** An entry's uniforms form one block, passed by value at each call, and bound as a read-only storage-class buffer on SPIR-V and WGSL. | A struct has one layout (decision 5), and std140 and WGSL's uniform address space cannot hold it (array strides and nested alignment of 16). The alternative, a second layout for uniform use, breaks "byte-identical". The cost is one storage-buffer binding per stage, which counts against WebGPU's limit of eight. |
| 9 | Buffer lengths and dispatch extents travel in the uniform block, written by the driver front. | MSL and PTX have no `arrayLength`. One mechanism serves all four backends and the bounds guards. |
| 10 | **challenge.** Out-of-range reads yield zero and writes are discarded, by guards lowered in Stage 4; integer division by zero yields zero. `--gpu-unchecked` removes the guards. | Defined behaviour on every backend with no emitter involvement. `ElementIndex.index` is exempt and checked once per dispatch on the CPU, which covers the common case at no shader cost. Inner loops of ML kernels pay for guards unless built unchecked. |
| 11 | A function has one source meaning. Its GPU compilation types unsuffixed floating literals as `float` and rejects declared `double`; its CPU compilation is untouched. | No annotation marks helpers, so CPU semantics cannot depend on GPU reachability, least of all across package archives. CPU and GPU results of a helper may differ by rounding, which they would anyway. |
| 12 | Built-in function names lose to any visible declaration on the CPU and win over hosted C declarations only inside a GPU compilation. | Existing programs that call `sqrt` or `abs` keep their meaning. |
| 13 | "Typed SSA" means single-assignment values plus explicit local slots, in a flat instruction list with structured regions and pre-assigned labels. No phi nodes, no loop continuing section. | Text emitters need no out-of-SSA pass, SPIR-V needs only `OpVariable` and the given labels, and both IR models are plain records, so the dump can be identical across compilers. |
| 14 | Payloads and binding slots are per entry; stages get separate descriptor sets; a pipeline's stages are matched by an interface hash. | A vertex and a pixel entry can come from different packages and be paired later without re-emitting either. |
| 15 | Shader text is embedded as byte arrays, not string literals. | Strict C11 guarantees only 4095 characters per literal and `-pedantic-errors` enforces it. |
| 16 | **Amended (A2).** Platform default backends are data in `src/language/gpu.toml` (`metal` on macOS/iOS, `vulkan` on Linux/Windows/Android after 3F-b, CUDA opt-in). `--gpu-target auto` embeds `msl` on Apple targets and `spirv` on Linux, Windows, and Android. | Request `--gpu-target ptx` for CUDA, or `--gpu-target spirv,ptx` to ship both payloads. |
| 17 | The SPIR-V emitter negates clip-space y; the driver uses a positive viewport. | The plan assigns normalization to emitters, and it keeps the driver's viewport, scissor and winding mapping identical across backends. A negative viewport height in the driver is the usual alternative. |
| 18 | One driver header; the front is the only validator; one translation unit per backend; a static table per platform; CUDA only on request (`preferCompute`, an explicit backend, or `BTRC_GPU_BACKEND`). | Backends stay thin and a wrong argument has one message. Weak symbols and constructor registration are not strict C11. |
| 19 | Errors are caller-owned out-records; every wait is bounded by monotonic time and reports a timeout distinctly; `device_open` requests adapter maxima. Public waits default to 30 s. | Required by the profiling of photo-editor: pump-count waits expired under load, and default limits capped 2D textures at 8192. |
| 20 | Devices are not bound to their creating thread. | Metal is thread-safe, Vulkan is externally synchronized, and the CUDA driver pushes its context per call. The old affinity came from `wgpu-native`'s callback pump. |
| 21 | **Amended (A1, A3, A4).** Legacy WGSL-string classes stayed compiling over a temporary `GPU/Wgpu/` driver backend through 3B, were deleted in 3F-a once in-tree UI users were ported, and `GPU/Wgpu/`, `WebGPU.btrc`, `WebGPUCompat.c`, and `wgpu-native` were deleted in 3F-b (`6db468f23`). | Keeping the temporary bridge kept `main` buildable while UI consumers migrated; once 3F-a finished, 3F-b removed the third-party dependency cleanly while retaining `WgslEmitter` behind `--gpu-target wgsl`. Section 6.4 lists what survives. |
| 22 | **Amended (A4, A5).** `Library.UI.Native` only hands over a `BtrcGpuSurfaceSource`; every UI file belonged to 3F (split into 3F-a for UI migration and 3F-b for `wgpu-native` removal, preceded by M1 Max `btrsmith` golden captures under A5). | It removed file overlap between backend slices and the GUI slice and kept visual regression baselines in place before the cutover. |
| 23 | Built-in types, functions, formats, reserved words and backend spellings are one shared spec, `src/language/gpu.toml`. | Two compilers and four emitters would otherwise each hold a table. |
| 24 | **challenge.** Vulkan's headers are vendored from Khronos under `src/stdlib/GPU/Vulkan/khronos/`; CUDA's entry points are declared by hand. | The plan wants no SDK dependency at compile time. Khronos's headers are Apache-2.0 OR MIT. This is third-party text in the stdlib tree, which the dependency check must be taught to allow as declarations of an OS interface. |
| 25 | `Tensor` is not generic; a typed call accepts an `IGPUBuffer` with a run-time element-size check. | A tensor's element type is data (a file says it), and an autograd graph mixes types. Without the `IGPUBuffer` rule no ML code could dispatch. |
| 26 | Generic classes are constructed with `new` and have no static factories in this API. | Without `new`, a generic constructor call and a static call on a generic class do not parse today (6.2 lists what was checked). The API does not wait for a parser change. |
| 27 | Indices and counts are `int`. Byte sizes and offsets are 64-bit. | A buffer may exceed 4 GiB (this Mac allows 41 GiB) but not 2^31 elements; `int` matches every other collection's `length`. |
| 28 | Left out of this checkpoint: pixel-shader depth output, `compareExchangeStrong`, vectors of `bool`, `double` on any backend, textures on CUDA, user-visible `simdgroup_matrix` and warp-shuffle intrinsics. | None has a construct in the locked language surface, and none is needed by the tests the plan names. |
| 29 | 3A commits placeholder emitters; this document is edited only by the coordinator. | It lets every slice's tree resolve its imports while the slices are written apart. |
| 30 | **Added (A6).** `@specialize` scalar and enum entry parameters are compile-time pipeline specialization constants, not uniform-block fields. They lower to MSL function constants, SPIR-V specialization constants, WGSL `override` constants, and PTX constant substitution; the driver front caches one pipeline per `(descriptor, value tuple)`. | Keeps compile-time branching and tiling parameters out of runtime uniform buffers without duplicating shader declarations. Stage-chain fusion and neighborhood stages live in a separate design (`stage-fusion.md`). |

## 11. Where the plans contradict themselves or cannot be built as written

1. **Metal gate before the shaders are ported.** The source plan's Phase 2
   gate runs `test_image_grid.py` and the `IGPUView` capture tests on Metal,
   but `ImageGrid` keeps inline WGSL until Phase 5, and nothing can compile
   WGSL for Metal. Those tests move to 3F.
2. **"Keep `main` pullable" against removing the WGSL API.** Checkpoint 3
   removes every shader-string class; btrsmith and photo-editor migrate in
   Checkpoint 5. Between the two they cannot build against `main` and must
   stay on their pinned revision.
3. **One layout, uniforms, and `bool`.** "No `Uniform<T>`", "byte-identical
   layout" and the example's `bool erase` cannot all hold on WGSL (no 1-byte
   host-shareable type) or in a Vulkan uniform buffer (std140). Decisions 6
   and 8 resolve it; the WGSL target supports a subset (D33), so Wave 12B
   inherits a restriction, not a finished path.
4. **"Within 1 ULP of Metal."** That is achievable only for kernels built
   from correctly rounded operations with contraction off (section 4.4). GPU
   `exp`, `pow`, `sin` and friends are not correctly rounded on any vendor.
   The parity test uses 1 ULP for the first class and 4 ULP for the rest.
5. **"Typed SSA" with "zero lowering in Stage 6" and "flat".** Classical SSA
   with phi nodes forces an out-of-SSA pass into the two text emitters.
   Decision 13 keeps the three properties by using local slots.
6. **`SharedMemory<T, N>`.** The AST has no integer type argument. Section 2.2
   encodes it without a new node.
7. **Helper retention "just like generics".** "Pure" is not a declared
   property. Section 2.9 defines GPU-eligible and retains those bodies, which
   grows every package archive that exports small numeric functions.
8. **`simdgroup_matrix` and warp shuffles.** The plan asks the MSL and PTX
   emitters to emit them, but no source construct maps to either. They are
   reachable only through the vendor GEMM (decision 28).
9. **`GPUStorageReadbackSlot`.** Named as a downstream dependency; it is not
   in this tree. The migration table maps it to `GPUReadback.ofBuffer`.
10. **Offline `.metallib`.** It needs Xcode's `metal` tool, which neither the
    command line tools nor the nix shell provide, so the flag's test skips on
    most machines.
11. **Hardware.** CUDA cannot be exercised on this Mac at all, and Vulkan only
    if MoltenVK is added to the dev shell. Everything CUDA-specific in 3E is
    written against the header and the PTX specification and first runs on the
    NVIDIA box.
12. **Generic construction.** A `GPUBuffer<T>` must be created with `new`:
    a generic constructor call without it, and a static call on a generic
    class, do not parse today.
