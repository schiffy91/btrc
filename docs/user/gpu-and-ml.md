# GPU and ML

A btrc function can run on the GPU. You mark it, give it plain value types and
buffers, and the compiler produces the shader for each platform along with the
C that binds its arguments.

Both compilers select Metal on Apple targets and Vulkan on Linux, Windows and Android. CUDA compute requires an NVIDIA driver. Use `--gpu-target wgsl` for offline WGSL output.

## Three kinds of GPU function

| Annotation | Runs | Typical use |
| --- | --- | --- |
| `@gpu(compute)` | Once per element, pixel or workgroup position | Image processing, simulation, ML kernels |
| `@gpu(vertex)` | Once per vertex | Placing geometry on screen |
| `@gpu(pixel)` | Once per covered pixel | Coloring that geometry |
| `@gpu(stage)` | Composable per-pixel or per-element pipeline step | Fused image/buffer stage chains |

There is no other GPU annotation. An ordinary function that a GPU function
calls needs no mark: the compiler follows the call graph, checks that each
function it reaches is legal on the GPU and compiles it for the GPU as well.
The same helper can therefore be called from CPU code and from a shader, and
it can live in another package.

## Compute

```btrc
struct AdamSettings {
    float learningRate;
    float beta1;
    float beta2;
    float epsilon;
    float weightDecay;
    float biasCorrection1;
    float biasCorrection2;
}

@gpu(compute)
void adamStep(
    ElementIndex elem,
    AdamSettings settings,
    ReadBuffer<float> gradients,
    ReadWriteBuffer<float> weights,
    ReadWriteBuffer<float> firstMoment,
    ReadWriteBuffer<float> secondMoment
) {
    int i = elem.index;
    float g = gradients[i];
    float m = settings.beta1 * firstMoment[i] + (1.0f - settings.beta1) * g;
    float v = settings.beta2 * secondMoment[i] + (1.0f - settings.beta2) * g * g;
    firstMoment[i] = m;
    secondMoment[i] = v;
    float mHat = m / settings.biasCorrection1;
    float vHat = v / settings.biasCorrection2;
    weights[i] = weights[i] * (1.0f - settings.learningRate * settings.weightDecay)
        - settings.learningRate * mHat / (sqrt(vHat) + settings.epsilon);
}
```

The parameters say how the function is driven and what it may touch.

The first parameter is a context value that tells one invocation where it is:

| Type | Fields |
| --- | --- |
| `ElementIndex` | `index`, `count` |
| `PixelCoordinate` | `column`, `row`, `width`, `height`, `normalizedX`, `normalizedY` |
| `WorkgroupPosition` | `globalIndex`, `localIndex`, `groupIndex`, `groupSize` |
| `VertexContext` | `vertexIndex`, `instanceIndex` |

A scalar or plain `struct` parameter, such as `settings`, is a constant for
the whole dispatch. You pass the struct itself. The compiler places it in the
GPU's uniform storage and checks, with a C11 `_Static_assert`, that the CPU
and GPU layouts are byte-identical.

A buffer parameter states its access. `ReadBuffer<T>` is read-only.
`ReadWriteBuffer<T>` is for outputs and in-place updates. On the CPU side both
are the same `GPUBuffer<T>` object, and the access you declare lets the
runtime order passes and insert the barriers a write needs. Textures work the
same way: the CPU owns a `GPUTexture2D`, and a shader takes it as
`ReadTexture2D`, `WriteTexture2D` or `SampledTexture2D`.

`@gpu(compute, workgroup = [...])` sets the workgroup size. Inside a workgroup,
`SharedMemory<T, N>` is memory the group's invocations share,
`workgroupBarrier()` synchronizes them, and `Atomic<uint>` counts safely
across invocations.

CPU code runs a compute function through `GPUCommandBatch`, with `dispatch`
for one dimension and `dispatch2D` for two. The call's arguments are checked
against the function's parameters at compile time.

## Vertex and pixel

```btrc
struct PlaneSettings {
    Float4 rectangle;
    Float4 crop;
    Float4 tint;
}

struct CornerData {
    @position Float4 screenPosition;
    Float2 imageCoord;
}

@gpu(vertex)
CornerData placePlaneCorner(VertexContext context, PlaneSettings settings) {
    Float2 corners[6] = {
        Float2(0.0f, 0.0f), Float2(1.0f, 0.0f), Float2(0.0f, 1.0f),
        Float2(0.0f, 1.0f), Float2(1.0f, 0.0f), Float2(1.0f, 1.0f)
    };
    Float2 corner = corners[context.vertexIndex];
    CornerData out;
    out.screenPosition = Float4(
        settings.rectangle.x + corner.x * settings.rectangle.z,
        settings.rectangle.y - corner.y * settings.rectangle.w,
        0.0f, 1.0f
    );
    out.imageCoord = Float2(settings.crop.x + corner.x * settings.crop.z, settings.crop.y + corner.y * settings.crop.w);
    return out;
}

@gpu(pixel)
Float4 colorPlanePixel(CornerData point, PlaneSettings settings, SampledTexture2D image) {
    Float4 sample = image.sample(point.imageCoord);
    return Float4(sample.r * settings.tint.r, sample.g * settings.tint.g, sample.b * settings.tint.b, sample.a * settings.tint.a);
}
```

The vertex function returns a struct. Its `@position` field is the clip-space
position, and the other fields are interpolated and handed to the pixel
function as its first parameter. `@flat` on a field turns interpolation off.
The pixel function returns the color. Clip-space depth and texture coordinates
mean the same thing on every backend, so one pair of functions draws the same
image on Metal and Vulkan.

CPU code draws with `GPURenderPass.draw`, and `GPUSurfaceRenderer` presents to
a window's surface.

## What GPU code may use

GPU functions and the structs that cross to the GPU hold plain values only:

- scalars, including the half-precision `Float16` and `BFloat16`;
- the vector and matrix types `Float2` to `Float4`, `Int2` to `Int4`, `UInt2`
  to `UInt4`, `Matrix3x3` and `Matrix4x4`;
- fixed arrays and nested structs of the same.

A `class`, a `string`, a `Vector` or a raw pointer inside such a struct is a
compile error, and so are exceptions, virtual dispatch and recursion in a
function the GPU reaches. A struct used only on the CPU keeps full C pointer
support. Classes stay on the CPU, where they own the buffers, textures and
pipelines.

## Backends

| Platform | Backend | Shader form | Runtime requirement |
| --- | --- | --- | --- |
| macOS, iOS | Metal | MSL | The OS's `Metal.framework` |
| Linux, Android, Windows | Vulkan | SPIR-V | The system or driver Vulkan loader |
| Linux and Windows with an NVIDIA GPU (compute) | CUDA | PTX | The NVIDIA driver's `libcuda` |
| Web | WebGPU | WGSL (`--gpu-target wgsl`) | A browser; a later phase |

The shader is produced at compile time and embedded in the program. No shader
compiler ships with your application, and the standard library links no
third-party GPU library.

`GPUBuffer<T>` hides the memory model. On Apple Silicon the CPU and GPU share
memory, so a buffer, or a memory-mapped model file, is visible to both without
a copy. On a discrete GPU the data lives in video memory and inputs are
transferred asynchronously from pinned host memory.

## Library.ML

This section describes the design until the implementation lands.

`Library.ML` is the standard library's eleventh domain. It is written in btrc
on top of `Library.GPU`:

- `Tensor` is an N-dimensional view, with shape and strides, over a
  `GPUBuffer<T>`.
- Reverse-mode automatic differentiation records operations on a tape, and
  `backward()` computes gradients. It supports gradient accumulation and
  clipping, and mixed precision with `BFloat16` activations and `float` master
  weights.
- The kernels are `@gpu(compute)` functions that run unchanged on Metal, Vulkan
  and CUDA: elementwise and broadcast operations, RMSNorm and LayerNorm, RoPE,
  softmax, SiLU and GELU, cross-entropy, tiled attention, the AdamW step, and
  4-bit and 8-bit dequantization.
- `Library.GPU.Blas` supplies matrix multiplication from the platform: cuBLAS
  on NVIDIA, Metal Performance Shaders on Apple Silicon and a tiled compute
  kernel on Vulkan.
- Weights load from and save to Safetensors and GGUF files, memory-mapped
  without a copy on Apple Silicon.
