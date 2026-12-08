# btrc

Write once and ship truly native apps on iOS, macOS, iPadOS, Windows, Android, Linux, and Web. Every target compiles to strict C11 or WebAssembly with no garbage collector, tiny binaries (KB to a few MB), first-class `@gpu` shaders, and an extensive standard library whose syntax stays familiar to Java, C#, TypeScript, and C developers.

![Native desktop apps written in btrc: Photo Editor, BTRDAW, BTRSmith, SVM, Drive, and VPN](docs/images/hero-showcase.webp)

*Real native apps written in btrc: GPU RAW photo editor, realtime DAW with 2048-pt FFT EQ, 3D guitar trainer, virtual machine hypervisor, cloud sync manager, and WireGuard VPN. Zero Electron, zero GC pauses.*

- **7 native platforms, one codebase:** `Library.UI.Native` maps directly to AppKit, UIKit, Wayland, Win32, Android Views, and browser DOM with zero `#ifdef` forests.
- **No GC pauses, no borrow-checker tax:** automatic reference counting with static retain/release elision, zero-overhead value `struct`s, arenas and pools, plus `@realtime` checks for audio and 120 Hz frames.
- **Unified CPU + `@gpu` shaders:** write `@gpu(compute)`, `@gpu(vertex)`, and `@gpu(pixel)` in btrc and emit native Metal (MSL), Vulkan (SPIR-V), CUDA (PTX), and WebGPU (WGSL).
- **Batteries included + zero-glue interop:** HTTP/TLS, JSON, TOML, SHA-256/Ed25519/AES-GCM, filesystem, audio, images, GPU, ML, and Native UI ship in the stdlib, and `[[native.bindings]]` imports real C, C++, Objective-C, Java, and COM headers directly.

---

## Native UI across every platform

| Photo Editor (Metal + AppKit) | BTRDAW (Realtime Audio + 2048-pt FFT EQ) | BTRSmith (3D GPU Highway + Tablature) |
| :---: | :---: | :---: |
| ![Photo Editor Before/After split develop view](docs/images/showcase-photo-editor.webp) | ![BTRDAW arrangement, vocal waveform, and parametric EQ](docs/images/showcase-btrdaw.webp) | ![BTRSmith 3D note highway, tablature, and fretboard](docs/images/showcase-btrsmith.webp) |

| SVM (Native VM Hypervisor) | Drive (Sync Status & Held-Deletion Review) | VPN (WireGuard Desktop Client & Tray) |
| :---: | :---: | :---: |
| ![SVM virtual machine library and GPU preview](docs/images/showcase-svm.webp) | ![Drive held deletions review table](docs/images/showcase-drive.webp) | ![VPN connected status window](docs/images/showcase-vpn.webp) |

Every window above is built from portable `Library.UI.Native` interfaces (`IWindow`, `IPanel`, `ISlider`, `ILabel`, `IButton`, `IGPUView`, `IScrollView`, `MenuBar`). Your UI code never names a platform:

```btrc
import Library.Interop.Callback;
import Library.Media.Image;
import Library.UI.Native;

class GainDisplay implements ISliderControlEventHandler {
    private ILabel _readout;
    public GainDisplay(ILabel readout) { self._readout = readout; }

    public @ui void sliderEvent(SliderControlEvent event) {
        self._readout.setText(f"{event.value} dB");
    }
}

int main() {
    GUI.initialize();
    var scope = CallbackScope();
    try {
        var window = GUI.createWindow("Studio Monitor", 420.0, 220.0);
        var root = GUI.createPanel(RGBA(24, 26, 31), 0.0);
        root.setDarkAppearance(true);

        var readout = GUI.createLabel("0.0 dB");
        readout.setFont(22.0, true);
        readout.setMonospacedDigits(true);

        var gain = GUI.createSlider(-24.0, 12.0, 360);
        gain.setValue(0.0);
        gain.setDefaultValue(0.0);
        gain.setToolTip("Output trim (double-click to reset)");
        gain.onPreview(GainDisplay(readout), scope);

        var bounce = GUI.createButton("Bounce Mix");
        bounce.setRole(BUTTON_ROLE_PRIMARY);

        var layout = GUI.createColumn(14.0);
        layout.setPadding(24.0, 24.0, 24.0, 24.0);
        layout.attach(readout);
        layout.attach(gain);
        layout.attach(bounce);
        root.attach(layout);
        window.attachRoot(root);
        window.show();
        GUI.run();
    } finally {
        scope.cancel();
        GUI.close();
    }
    return 0;
}
```

When you want pixel-identical custom rendering alongside OS controls, `Library.UI.Canvas` renders retained trees to GPU/pixel surfaces, and `IGPUView` embeds live hardware-accelerated shaders directly inside any native layout. See [`tests/fixtures/gui/Native.btrc`](tests/fixtures/gui/Native.btrc) for the full portable fixture.

---

## Unified `@gpu` shaders (Metal, Vulkan, CUDA, WebGPU)

Mark kernels with `@gpu(compute)`, `@gpu(vertex)`, or `@gpu(pixel)` using ordinary value `struct`s. The compiler verifies GPU legality and CPU/GPU struct byte layouts at compile time, packs typed arguments automatically, manages barriers, and emits native shaders for every backend.

### Compute shaders (`@gpu(compute)`)

An HDR exposure, saturation, and contrast grading pass dispatched over a 2D texture in one typed call:

```btrc
import Library.GPU.GPUCommandBatch;
import Library.GPU.GPUDevice;
import Library.GPU.GPUTexture;

struct GradeParams {
    Float4 exposureContrast;
    Float4 saturationGamma;
};

@gpu(compute) void gradeFrame(
    PixelCoordinate pixel,
    GradeParams params,
    ReadTexture2D src,
    WriteTexture2D<Rgba16Float> dst
) {
    Float4 sample = src.load(pixel.column, pixel.row);
    Float3 rgb = sample.rgb * pow(2.0f, params.exposureContrast.x);
    Float3 luma = Float3(dot(rgb, Float3(0.2126f, 0.7152f, 0.0722f)));
    rgb = mix(luma, rgb, params.saturationGamma.x);
    rgb = (rgb - Float3(0.5f)) * params.exposureContrast.y + Float3(0.5f);
    dst.store(pixel.column, pixel.row, Float4(max(rgb, Float3(0.0f)), sample.a));
}

void runGrade(GPUDevice device, GPUTexture2D src, GPUTexture2D dst, int width, int height) {
    GradeParams params;
    params.exposureContrast = Float4(0.75f, 1.15f, 0.0f, 0.0f);
    params.saturationGamma = Float4(1.20f, 1.0f, 0.0f, 0.0f);

    var batch = GPUCommandBatch.begin(device);
    batch.dispatch2D(gradeFrame, width, height, params, src, dst);
    batch.submitAndWait();
}
```

### Graphics pipelines (`@gpu(vertex)` + `@gpu(pixel)`)

Render directly into a native `IGPUView` with typed shader entry points and zero descriptor-set boilerplate:

```btrc
import Library.GPU.GPURenderPass;
import Library.GPU.GPURenderPipeline;
import Library.GPU.GPUSurfaceRenderer;
import Library.UI.Native.IGPUView;

struct QuadVertex {
    @position Float4 position;
    Float2 uv;
};

@gpu(vertex) QuadVertex fullScreenQuad(VertexContext ctx) {
    Float2 p = ctx.vertexIndex == 0 ? Float2(-1.0f, -1.0f)
        : (ctx.vertexIndex == 1 ? Float2(3.0f, -1.0f) : Float2(-1.0f, 3.0f));
    QuadVertex out;
    out.position = Float4(p, 0.0f, 1.0f);
    out.uv = p * 0.5f + Float2(0.5f);
    return out;
}

@gpu(pixel) Float4 auroraGlow(QuadVertex v, Float4 accent) {
    Float2 d = v.uv - Float2(0.5f, 0.45f);
    float glow = clamp(1.0f - length(d) * 1.4f, 0.0f, 1.0f);
    return Float4(accent.rgb * (glow * glow), 1.0f);
}

void drawFrame(IGPUView view, GPUSurfaceRenderer renderer) {
    var pipeline = view.createPipeline(fullScreenQuad, auroraGlow,
        GPURenderState().colorTarget(renderer.format(), GPU_BLEND_NONE));
    renderer.pass().draw(pipeline, 3, 1, Float4(0.24f, 0.56f, 0.98f, 1.0f));
}
```

Headless GPU compute works without a window or display server. Below is a 300-epoch `@gpu(compute)` gradient-descent loop fitting `y = 2x + 3` and rasterizing each frame directly from btrc (full graphics readback example in [`tests/fixtures/gpu/Triangle.btrc`](tests/fixtures/gpu/Triangle.btrc)):

![Stochastic gradient descent rendered from headless btrc GPU compute](docs/images/sgd.gif)

---

## Batteries-included standard library

The standard library is written in btrc across 12 domains and links zero third-party native libraries, binding only first-party code and what each OS provides:

| Domain | Built-in Capabilities |
| :--- | :--- |
| `Library.Core` | Collections (`Vector`, `Map`, `Set`), UTF-8/grapheme `Text`, `JSON`, `TOML`, `Compression`, `Math`, `Time`, `Arena`/`SlabPool`/`ObjectPool`/`BufferPool` |
| `Library.System` | `FileSystem` (`FileWatcher`, `MappedFile`, `Trash`), `Process`, `CLI`, `Concurrency` (`Mutex`, `Channel`, `spawn`), `Daemon`, `FUSE`, `Terminal`, `Platform` |
| `Library.Net` | `HTTPClient` & `HTTPServer`, `TLS` (OS trust stores), `Sockets`, `IPC` |
| `Library.Crypto` | `SHA256`, `SHA512`, `BLAKE2b`, `Ed25519`, `X25519`, `ECDSA`, `RSA`, `AES-GCM`, `ChaCha20-Poly1305`, `HKDF`, `SecretStream`, `SigningKey` |
| `Library.GPU` | `GPUDevice`, `GPUBuffer`, `GPUTexture`, `GPUCommandBatch`, `GPURenderPipeline`, `GPUStageChain`, `GPUStagingPool`, `Blas`, `Collective` |
| `Library.ML` | `Tensor`, autograd `Tape`, `Optimizers`, `Kernels`, `GGUF`, and `Safetensors` readers |
| `Library.UI` | `UI.Native` (all 7 platforms + `Tray` + `WebView` + `ImageGallery`), `UI.Canvas`, `UI.Fonts` (OpenType layout & rasterization) |
| `Library.Media` | `Audio` (CoreAudio, PipeWire/ALSA, WASAPI, Oboe, WebAudio), `Image` (PNG, JPEG, RAW, TIFF, HDR), `Realtime` lock-free buffers, `Transport` |
| `Library.Hardware` | `USB`, `HID`, and `Bluetooth` device access |
| `Library.Scripting` | Sandboxed in-language bytecode VM with capability-based permissions for user plugins |
| `Library.Testing` | Assertions (`Expect`), test runners, deterministic clock/fault fixtures |
| `Library.Interop` | Scoped `Callback`, `DBus`, `COM`, and `Java` bindings alongside C/C++/ObjC header import |

Fetch JSON over HTTPS, parse it, verify a SHA-256 digest, render an image, encode PNG, and write it to disk with zero external dependencies:

```btrc
import Library.Core.Data.JSON;
import Library.Crypto.Hash.SHA256;
import Library.Media.Image;
import Library.Media.Image.PNG;
import Library.Net.HTTP;
import Library.System.FileSystem;

int main() {
    var response = HTTPClient().get("https://api.example.com/release.json", []);
    if (!response.ok()) {
        print(f"Request failed: {response.error}");
        return 1;
    }

    var doc = JSONValue.parse(response.body);
    string version = doc.get("version").asString();
    string expected = doc.get("sha256").asString();
    if (SHA256.digest(version) != expected) {
        throw "Release digest mismatch";
    }

    var badge = Image(240, 64);
    badge.fill(RGBA(18, 22, 30));
    badge.fillRect(16, 20, 24, 24, RGBA(52, 199, 89));

    FileSystem.mkdirp("out");
    FileSystem.writeBytes("out/release-badge.png", PNG.encode(badge));
    print(f"Verified {version} and wrote out/release-badge.png");
    return 0;
}
```

---

## Compile-time guarantees & direct native interop

### Checked call-graph contracts

Annotations verify thread affinity, blocking calls, allocation budgets, nullability, and linear resource cleanup across call graphs in both the reference and self-hosted compilers:

```btrc
@must_close(close)
class FileLease {
    public @nothrow void close() { /* ... */ }
}

@blocking(heavy_compute)
Image decodeThumbnail(Bytes encoded) {
    /* rejected if called synchronously from @ui */
}

@alloc(arena)
void packTile(Arena scratch, Span<float> dst) {
    /* may allocate from scratch Arena, never arbitrary heap/ARC */
}

@ui
void onRowClick(string? selectedPath) {
    if (selectedPath == null) { return; }        // strict T? narrowing required
    var lease = FileLease();
    try { /* ... */ } finally { lease.close(); }   // @must_close checked on all paths
}
```

Pass `--report-ui-escapes` to audit every `@ui(blocking)` waiver, and run with `BTRC_UI_WATCHDOG_FAIL=1` to catch UI-thread stalls during testing. `@realtime` enforces bounded execution (forbidding heap allocation, throws, unbounded loops, and recursion) for audio callbacks.

### Zero-glue C, C++, Objective-C, Java, and COM interop

Native interop is a manifest declaration, not a hand-written bridge. The compiler reads real headers through Clang so types never drift, enforces unique ownership, and inserts `release` automatically on scope exit:

```toml
# btrc.toml
[[native.bindings]]
module = "Sessions"
header = "sessions.h"
language = "c"
symbols = ["Session", "session_open", "session_count", "session_close"]
borrowed-parameters = ["session_count.session"]

[native.bindings.resources.Session]
ownership = "unique"
release = "session_close"
```

```btrc
var session = session_open("library");
if (session == null) { throw "cannot open the session"; }
print(f"{session_count(session)} entries");
// session_close runs automatically when session leaves scope
```

C++, Objective-C, Java, and COM libraries bind the same way (which is how CoreAudio, AppKit, UIKit, Wayland, Win32, and the GPU backends are implemented). Raw C `struct`s, pointers, `keep`, `release`, and `delete` remain available whenever you explicitly opt in. See [`docs/design/native-interop.md`](docs/design/native-interop.md).

---

## Why another language? btrc is a sin eater

Building cross-platform native software today forces a painful compromise. Ship a web stack and a simple window becomes a 150 MB executable burning half a gigabyte of RAM. Go native and you split your codebase across Swift, Kotlin, C++, and JavaScript, forcing both humans and coding agents to juggle incompatible toolchains and platform-specific bugs. Every other "write once, run anywhere" option carries a catch: browser bloat, tracing GC pauses in realtime audio/graphics, no unified GPU shaders, borrow-checker friction on everyday UI code, or missing platforms.

Instead of pushing those sins into every application codebase (`#ifdef` forests, duplicated UI stacks, bloated browser shells, brittle FFI bridges, sprawling dependency lockfiles), btrc acts as a [sin eater](https://en.wikipedia.org/wiki/Sin-eater). The language, compiler, and standard library absorb that complexity once, while manual overrides let you choose which controls to take back.

| Capability | btrc | Rust | Swift | TypeScript / Electron | Go | C / C++ | Zig |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fast, tiny native binaries (KB/MB), no GC pauses | Yes | Yes | Yes | No | No (GC) | Yes | Yes |
| Memory-safe by default, manual override when needed | Yes | Borrow checker | Yes | Yes (GC) | Yes (GC) | No | No |
| Built-in compile-time & formal checks (no separate proof language) | Yes (SMT/MC planned) | External (Kani / Verus) | Partial | No | No | External (CBMC) | No |
| Links existing native libraries (C, C++, ObjC, Java, COM) | Yes | FFI / `unsafe` | Interop layer | Native glue | `cgo` overhead | Partial | C native / partial |
| Unified CPU + GPU shaders (Metal, Vulkan, CUDA, WebGPU) | Yes | External crates | Metal only | No | No | No | No |
| Native UI + batteries-included stdlib (all 7 platforms) | Yes | No | Apple-first | Webview only | Partial | No | No |
| In-distribution syntax for agents & fast human review | Yes | Steep | Moderate | Yes | Yes | Rough | Moderate |
| Built-in sandboxed plugins in the same language | Yes | No | No | Partial | No | No | No |
| Open-source compiler, stdlib, and native package manager | Yes | Yes | Yes | External npm | Yes | Partial | Yes |

---

## How it works

btrc is a self-hosted six-stage compiler (Lexer, Parser, Analyzer, IR Generator, Optimizer, and Emitters) driven by formal grammar (`src/language/grammar.ebnf`) and AST (`src/language/ast.asdl`) specifications. Both the Python reference compiler (`btrcpy`) and self-hosted compiler (`btrcc`) lower every feature into structured IR before emission:

- **Strict C11 and WebAssembly output:** CPU code emits warning-free strict C11 across parallel module units compiled by Clang, GCC, MSVC, or Emscripten (`web-wasm32`), inheriting decades of backend optimization, native debuggers, and ASan/UBSan/TSan with zero VM overhead.
- **ARC without GC pauses:** classes use automatic reference counting with a cycle collector. Static borrowed-parameter inference, retain/release elision, escape-analysis stack promotion, and thread-local counts remove most refcount traffic; value `struct`s carry zero header overhead, and `Arena`, `SlabPool<T>`, `ObjectPool<T>`, `BufferPool`, and `GPUStagingPool` eliminate hot-loop heap churn.
- **Verification built into the language and stdlib:** strict `T?` nullability, `@must_close`, `@nothrow`, `@noalloc`/`@alloc(arena)`, `@ui`/`@blocking`, and `@realtime` run on every build today. Deeper SMT `@requires`/`@ensures` contracts, lock-free concurrency model checking, and translation validation are planned on the same source and stdlib primitives.
- **Sandboxed plugins in the same language:** `Library.Scripting` embeds a virtualized bytecode VM with capability permissions so apps can host user plugins written in btrc without embedding Lua or JavaScript.

### There is no free lunch

Every tradeoff is explicit:

- Heap class instances carry a 48-byte ARC header. Compile-time elision and stack promotion eliminate most refcount work, and value `struct`s carry zero header overhead for millions of dense entities. Even 1 million heap objects (+48 MB) stays far below an Electron shell.
- Monomorphized generics trade a small amount of binary size for zero runtime dispatch overhead.
- Transpiling to C11 adds a front-end step before Clang/GCC/MSVC builds native code, offset by cached parallel module-unit compilation.
- The ecosystem is young and opinionated, driven directly by real production apps built in btrc.

---

## Quick start

```bash
nix develop                # Python, C/C++ toolchains, and every tool the repo uses
make NIX= build            # writes bin/btrcpy (the reference compiler)
./bin/btrcpy tests/corpus/basics/Hello.btrc -o hello.c
cc -std=c11 hello.c -o hello -lm -lpthread
./hello
```

`make btrcc` builds the self-hosted compiler at `bin/btrcc`, which accepts the same flags.

## Documentation

- [User guide](docs/user/getting-started.md): language tour, memory and concurrency, GPU and ML, packages, interop, and cookbook.
- [Compiler guide](docs/compiler/architecture.md): six-stage pipeline, shared specs, runtime, C compatibility, and CI.
- [Specifications](docs/specs/README.md): normative language contracts and tracked gaps.
- Platform support: [pinned targets and toolchains](docs/design/platform-toolchain-matrix.md). Every stdlib package declares its OS providers in `btrc.toml`.

`make docs` runs `btrcdoc` over the inline `///` documentation across the standard library, self-hosted compiler, runtime, and tools, emitting searchable sites to `build/docs/` with a generated platform support matrix.

## License

MIT. See [LICENSE](LICENSE).
