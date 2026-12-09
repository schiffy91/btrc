# btrc

btrc is a self-hosted, memory-safe language that compiles to strict C11 and WebAssembly for native apps across macOS, Linux (Wayland), Windows, iOS, Android, and Web without tracing GC pauses or browser runtimes.

![Native desktop apps written in btrc: Photo Editor, BTRDAW, BTRSmith, SVM, Drive, and VPN](docs/images/hero-showcase.webp)

*Native apps written in btrc: GPU RAW photo editor, realtime DAW, 3D guitar trainer, VM hypervisor, cloud sync client, and WireGuard VPN.*

## What stands out

- Two compilers implement the same six-stage pipeline from shared `grammar.ebnf` and `ast.asdl` specs: `btrcpy` (Python reference) and `btrcc` (self-hosted btrc), verified by a three-stage byte-identical bootstrap (`btrcc2.c == btrcc3.c`).
- Automatic reference counting combines static retain/release elision, stack promotion, zeroing `weak T?` references (zero extra header bytes until used), and cycle collection with zero-overhead value `struct`s and `Arena`, `SlabPool`, `ObjectPool`, and `GPUStagingPool` allocators.
- First-class `@gpu` compute, vertex, and pixel shaders compile from one source file to Metal (MSL), Vulkan (SPIR-V), CUDA (PTX), and WebGPU (WGSL) with compile-time layout and legality checks.
- Call-graph checks run on shipping code: `@realtime` forbids heap allocations, throws, and unbounded loops; `@ui` rejects `@blocking` calls and routes background drops of `@ui` objects back to the main thread automatically; `@alloc`, `@noThrow`, `@resource`, strict `T?`, and user-defined `@effect` rules run in the same pass.
- Compile-time `@aspect` weaving (`enter`, `exit`, `onThrow`, `around`) emits directly into IR with zero reflection, while declarative `@state` patches mounted native widgets in O(1) with demand-driven display-link rendering and zero idle redraws.
- A 12-domain, 39-package standard library spans all six native platforms with zero third-party native dependencies (`tests/stdlib-dependencies.toml`), alongside Clang-parsed C, C++, Objective-C, Java, and COM bindings in `btrc.toml`.
- Built-in six-platform game-dev `UITelemetry` (5 ms hitch watchdog, GPU frame pacing, dropped-vsync counts, high-DPI input coalescing, memory and CPU snapshots) pairs with `bin/btrc-drive`, a zero-dependency CLI and stdio MCP live app driver with PNG pixel-diff verification.

## Examples

Declarative UI mounts directly onto OS controls (AppKit, UIKit, Wayland, Win32, Android Views, and browser DOM) with O(1) `@state` updates, or drops to `Library.UI.Native` (`IWindow`, `IGPUView`, `ISharedFrameView`) and `Library.UI.Canvas` for custom rendering:

```btrc
@state double volume = 0.8;

UI.run(UI.window("Mixer", 360, 180).dark().body(
    UI.column(gap=12, pad=20, children=[
        UI.label(() => f"Volume: {(int)(volume * 100)}%").font(20, bold=true),
        UI.slider(0.0, 1.0, value=volume),
        UI.button("Reset", onClick=() => { volume = 0.8; }),
    ])
));
```

Compute and graphics `@gpu` shaders type-check alongside host code and emit native MSL, SPIR-V, PTX, and WGSL:

```btrc
// Compute: brighten every pixel in parallel on the GPU
@gpu(compute)
void brighten(PixelCoordinate xy, float gain, ReadTexture2D src, WriteTexture2D dst) {
    dst.put(xy, src.get(xy) * gain);
}

batch.dispatch2D(brighten, width, height, 1.5f, inputTex, outputTex);
```

```btrc
// Graphics: shade a smooth UV color gradient inside any native IGPUView
@gpu(pixel)
Float4 gradient(Float2 uv) { return Float4(uv.x, uv.y, 0.8f, 1.0f); }
```

Async HTTPS with OS trust-store verification ships in `Library.Net`:

```btrc
// Async HTTPS GET using the OS trust store, zero third-party packages
HTTP.getAsync("https://api.example.com/health", (res) => { print(res.ok() ? "OK" : "Failed"); });
```

Compile-time `@ui` and `@aspect` passes catch blocking UI calls and weave hooks directly into IR without runtime reflection:

```btrc
// Compile error: @ui cannot call @blocking(io) (inherited from FileSystem.readText)
@ui
void onClick() { FileSystem.readText("app.toml"); }
```

```btrc
// Trace entry and exit on every public method of a class at compile time
@aspect
class Log {
    public void enter(CallSite call) { print(f"-> {call.qualifiedName}"); }
    public void exit(CallSite call)  { print(f"<- {call.qualifiedName}"); }
}

@Log
class BillingService {
    public void charge(int cents) { /* enter and exit woven here at compile time */ }
}
```

Native headers bind directly in `btrc.toml`, parsed by Clang so types stay synced and owned handles close on scope exit ([`docs/design/native-interop.md`](docs/design/native-interop.md)):

```toml
[[native.bindings]]
header = "sqlite3.h"
symbols = ["sqlite3", "sqlite3_open", "sqlite3_close"]
[native.bindings.resources.sqlite3]
ownership = "unique"
release = "sqlite3_close"
```

```btrc
// Main.btrc: call directly, zero wrapper code, automatic close on scope exit
var db = sqlite3_open("app.db");
// sqlite3_close(db) runs automatically when db leaves scope
```

## Standard library

| Domain | Included modules |
| :--- | :--- |
| `Library.Core` | `Vector`, `Map`, `Set`, UTF-8 `Text`, `JSON`, `TOML`, `Compression`, `Math`, `Time`, `Arena`, `SlabPool`, `ObjectPool` |
| `Library.System` | `FileSystem`, `Process`, `CLI`, `Concurrency` (`Mutex`, `Channel`, `spawn`), `Daemon`, `FUSE`, `Terminal` |
| `Library.Net` | `HTTPClient`, `HTTPServer`, first-party `TLS` 1.2/1.3 (OS trust stores), `Sockets`, `IPC` |
| `Library.Crypto` | `SHA256`, `SHA512`, `BLAKE2b`, `Ed25519`, `X25519`, `ECDSA`, `RSA`, `AES-GCM`, `ChaCha20-Poly1305`, `HKDF`, `SecretStream` |
| `Library.GPU` | `GPUDevice`, `GPUBuffer`, `GPUTexture`, `GPUCommandBatch`, `GPURenderPipeline`, `GPUStagingPool`, `Blas`, `Collective` |
| `Library.ML` | `Tensor`, autograd `Tape`, `Optimizers`, `Kernels`, `GGUF` and `Safetensors` readers |
| `Library.UI` | `UI.Declarative`, `UI.Native` (6 platforms, `Tray`, `WebView`, `ImageGallery`, `UITelemetry`, `UIAppDriver`), `UI.Canvas`, `UI.Fonts` |
| `Library.Media` | `Audio` (CoreAudio, PipeWire/ALSA, WASAPI, Oboe, WebAudio), `Image` (PNG, JPEG, RAW, TIFF, HDR), `Realtime`, `Transport` |
| `Library.Hardware` | `USB`, `HID`, `Bluetooth` |
| `Library.Scripting` | Sandboxed in-language bytecode VM with capability permissions |
| `Library.Testing` | `Expect`, `QASuite` (state graphs, user journeys, seeded monkey testing), deterministic clock and fault fixtures |
| `Library.Interop` | Scoped `Callback`, `DBus`, `COM`, `Java`, and C/C++/ObjC header bindings |

## Quick start

```bash
git clone https://github.com/schiffy91/btrc.git && cd btrc
nix develop                 # Python, C/C++ toolchains, and repo tools
make NIX= build             # writes bin/btrcpy (use `make NIX= btrcc` for the self-hosted compiler)
./bin/btrcpy tests/corpus/basics/Hello.btrc -o hello.c
cc -std=c11 hello.c -o hello -lm -lpthread && ./hello
```

## Documentation and license

Read the [user guide](docs/user/getting-started.md), [compiler guide](docs/compiler/architecture.md), [specifications](docs/specs/README.md), and [platform toolchain matrix](docs/design/platform-toolchain-matrix.md), or run `make docs` to generate searchable stdlib and compiler docs into `build/docs/`. Licensed under MIT ([LICENSE](LICENSE)).
