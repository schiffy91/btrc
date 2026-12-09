# btrc

**One language. Seven native platforms. Zero Electron. Zero GC pauses.**

Write once in familiar syntax (close to Java, C#, TypeScript, and C) and ship tiny, fast, GPU-accelerated native apps for iOS, macOS, iPadOS, Windows, Android, Linux, and Web. Compiles to strict C11 or WebAssembly with automatic memory safety, first-class `@gpu` shaders, compile-time decorators, direct C/C++/Objective-C/Java/COM interop, and a batteries-included standard library.

![Native desktop apps written in btrc: Photo Editor, BTRDAW, BTRSmith, SVM, Drive, and VPN](docs/images/hero-showcase.webp)

*Real apps built with btrc: GPU RAW photo editor, realtime DAW with 2048-pt FFT EQ, 3D guitar trainer, VM hypervisor, cloud sync client, and WireGuard VPN.*

---

## Why btrc?

Shipping native cross-platform software today forces an ugly choice. Pick a web wrapper and a simple window becomes a 150 MB binary eating half a gigabyte of RAM. Go native and you split your product across Swift, Kotlin, C++, and JavaScript, multiplying bugs, build systems, and context switching for both humans and coding agents.

Every other "write once, run anywhere" stack carries a heavy catch: browser bloat, tracing GC pauses in audio and 120 Hz rendering, no unified GPU shaders, borrow-checker friction on everyday UI code, or missing platforms. Those compromises show up directly in your product as slow launches, bloated cellular downloads, battery drain, and platforms you never ship on.

### What a modern stack actually needs

- **Write once, ship native everywhere:** one codebase across iOS, macOS, iPadOS, Windows, Android, Linux, and Web with real OS widgets and zero `#ifdef` forests.
- **Fast and tiny:** ahead-of-time native binaries (KB to a few MB) with zero VM overhead and zero tracing GC pauses.
- **GPU-first:** write compute, vertex, and pixel shaders in the same language and emit native Metal, Vulkan, CUDA, and WebGPU with compile-time layout checks.
- **Memory-safe without borrow-checker friction:** automatic reference counting with static elision, zero-overhead value `struct`s, and memory pools by default, with explicit manual escape hatches when you want them.
- **Verification built into shipping code:** null safety, linear resource cleanup, UI-thread non-blocking checks, `@realtime` bounds, allocation budgets, and contracts verified on the code you ship, not a separate proof model.
- **Composable compile-time decorators (AOP):** weave logging, thread guards, watchdogs, locking, and custom call-graph rules directly into IR with zero runtime reflection.
- **Batteries included and supply-chain safe:** networking, TLS, JSON, TOML, crypto, filesystem, audio, images, GPU, ML, native UI, and hardware ship in the stdlib with zero third-party native dependencies.
- **Built for both humans and coding agents:** clean, in-distribution syntax and reproducible package manifests without macro noise or lifetime puzzles.
- **Sandboxed in-language plugins:** embed user extensions safely through `Library.Scripting` instead of bolting on Lua or JavaScript.
- **Zero-glue native interop:** point `btrc.toml` at real C, C++, Objective-C, Java, or COM headers and call existing libraries directly.

### btrc is a sin eater

Instead of pushing platform glue, FFI bridges, bloated runtimes, and sprawling lockfiles into every app you build, btrc acts as a [sin eater](https://en.wikipedia.org/wiki/Sin-eater). The compiler and standard library absorb that complexity once, while manual overrides let you take control whenever you need it.

| Capability | btrc | Rust | Swift | TypeScript / Electron | Go | C / C++ | Zig |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fast, tiny native binaries (KB/MB), no GC pauses | Yes | Yes | Yes | No | No (GC) | Yes | Yes |
| Memory-safe by default, manual override when needed | Yes | Borrow checker | Yes | Yes (GC) | Yes (GC) | No | No |
| Built-in compile-time checks & AOP (no separate proof language) | Yes (SMT/MC planned) | External (Kani / Verus) | Partial | No | No | External (CBMC) | No |
| Links existing native libraries (C, C++, ObjC, Java, COM) | Yes | FFI / `unsafe` | Interop layer | Native glue | `cgo` overhead | Partial | C native / partial |
| Unified CPU + GPU shaders (Metal, Vulkan, CUDA, WebGPU) | Yes | External crates | Metal only | No | No | No | No |
| Native UI + batteries-included stdlib (all 7 platforms) | Yes | No | Apple-first | Webview only | Partial | No | No |
| Familiar syntax for agents & fast human review | Yes | Steep | Moderate | Yes | Yes | Rough | Moderate |
| Built-in sandboxed plugins in the same language | Yes | No | No | Partial | No | No | No |
| Open-source compiler, stdlib, and native package manager | Yes | Yes | Yes | External npm | Yes | Partial | Yes |

---

## Real native UI, written once

| Photo Editor (Metal + AppKit) | BTRDAW (Realtime Audio + 2048-pt FFT EQ) | BTRSmith (3D GPU Highway + Tablature) |
| :---: | :---: | :---: |
| ![Photo Editor Before/After split develop view](docs/images/showcase-photo-editor.webp) | ![BTRDAW arrangement, vocal waveform, and parametric EQ](docs/images/showcase-btrdaw.webp) | ![BTRSmith 3D note highway, tablature, and fretboard](docs/images/showcase-btrsmith.webp) |

| SVM (Native VM Hypervisor) | Drive (Sync Status & Held-Deletion Review) | VPN (WireGuard Desktop Client & Tray) |
| :---: | :---: | :---: |
| ![SVM virtual machine library and GPU preview](docs/images/showcase-svm.webp) | ![Drive held deletions review table](docs/images/showcase-drive.webp) | ![VPN connected status window](docs/images/showcase-vpn.webp) |

Declarative UI mounts once onto real OS controls (AppKit, UIKit, Wayland, Win32, Android Views, and browser DOM). `@state` patches only the changed native widget in O(1), with zero virtual-DOM diffing and zero view rebuilds:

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

Need lower-level control? Drop directly to `Library.UI.Native` (`IWindow`, `IGPUView`, `ISharedFrameView`) or `Library.UI.Canvas` for pixel-exact custom rendering.

---

## First-class `@gpu` shaders

Write compute and graphics shaders in plain btrc. The compiler verifies GPU legality and struct layouts at compile time and emits native **Metal (MSL)**, **Vulkan (SPIR-V)**, **CUDA (PTX)**, and **WebGPU (WGSL)** from one source file:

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

---

## Batteries-included standard library

Twelve domains ship with the compiler and link zero third-party native libraries. Make an async HTTPS request with OS TLS verification out of the box:

```btrc
// Async HTTPS GET using the OS trust store, zero third-party packages
HTTP.getAsync("https://api.example.com/health", (res) => { print(res.ok() ? "OK" : "Failed"); });
```

| Domain | Built-in Capabilities |
| :--- | :--- |
| `Library.Core` | `Vector`, `Map`, `Set`, UTF-8 `Text`, `JSON`, `TOML`, `Compression`, `Math`, `Time`, `Arena`, `SlabPool`, `ObjectPool` |
| `Library.System` | `FileSystem` (`FileWatcher`, `MappedFile`, `Trash`), `Process`, `CLI`, `Concurrency` (`Mutex`, `Channel`, `spawn`), `Daemon`, `FUSE`, `Terminal` |
| `Library.Net` | `HTTPClient`, `HTTPServer`, `TLS` (OS trust stores), `Sockets`, `IPC` |
| `Library.Crypto` | `SHA256`, `SHA512`, `BLAKE2b`, `Ed25519`, `X25519`, `ECDSA`, `RSA`, `AES-GCM`, `ChaCha20-Poly1305`, `HKDF`, `SecretStream` |
| `Library.GPU` | `GPUDevice`, `GPUBuffer`, `GPUTexture`, `GPUCommandBatch`, `GPURenderPipeline`, `GPUStagingPool`, `Blas`, `Collective` |
| `Library.ML` | `Tensor`, autograd `Tape`, `Optimizers`, `Kernels`, `GGUF`, and `Safetensors` readers |
| `Library.UI` | `UI.Declarative`, `UI.Native` (all 7 platforms + `Tray` + `WebView` + `ImageGallery`), `UI.Canvas`, `UI.Fonts` |
| `Library.Media` | `Audio` (CoreAudio, PipeWire/ALSA, WASAPI, Oboe, WebAudio), `Image` (PNG, JPEG, RAW, TIFF, HDR + SDF 2D), `Realtime`, `Transport` |
| `Library.Hardware` | `USB`, `HID`, and `Bluetooth` device access |
| `Library.Scripting` | Sandboxed in-language bytecode VM with capability permissions for user plugins |
| `Library.Testing` | Assertions (`Expect`), `QASuite` (state graphs, user journeys, seeded monkey testing), test runners, deterministic clock and fault fixtures |
| `Library.Interop` | Scoped `Callback`, `DBus`, `COM`, `Java`, and C/C++/ObjC header bindings |

---

## Compile-time safety & composable decorators (AOP)

### Catch thread, realtime, and resource bugs before you run

```btrc
// Compile error: @ui cannot call @blocking(io) (inherited from FileSystem.readText)
@ui
void onClick() { FileSystem.readText("app.toml"); }
```

The same call-graph analyzer enforces `@realtime` (no allocations, throws, or unbounded loops), `@alloc(none|arena)`, `@noThrow`, `@resource` (linear cleanup on every path), `@requires`/`@ensures`, and strict `T?` nullability.

### Composable compile-time decorators (`@aspect`)

Define `enter`, `exit`, `onThrow`, or `around` hooks on an `@aspect` class and attach it to a method or an entire class (with explicit `@skip`). Hooks weave directly into IR at compile time with zero runtime reflection and zero overhead:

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

Define your own compile-time call-graph rules (`@effect(forbids=[@blocking, @network]) annotation @audioSafe;`) checked by the same analyzer.

---

## Zero-glue native interop (C, C++, Objective-C, Java, COM)

Point `btrc.toml` at an existing header. The compiler reads it with Clang so types never drift, enforces unique ownership, and inserts cleanup automatically:

```c
// sqlite3.h (existing C library, untouched)
int sqlite3_open(const char* path, sqlite3** db);
int sqlite3_close(sqlite3* db);
```

```toml
# btrc.toml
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

C++, Objective-C, Java, and COM bind the same way. Raw C `struct`s, pointers, `keep`, `release`, and `delete` remain available whenever you explicitly opt in. See [`docs/design/native-interop.md`](docs/design/native-interop.md).

---

## How it works

btrc is a self-hosted six-stage compiler (Lexer, Parser, Analyzer, IR Generator, Optimizer, Emitters) driven by formal grammar (`src/language/grammar.ebnf`) and AST (`src/language/ast.asdl`) specifications:

- **Strict C11 and WebAssembly output:** emits warning-free C11 across parallel module units compiled by Clang, GCC, MSVC, or Emscripten (`web-wasm32`), keeping native debuggers and ASan/UBSan/TSan with zero VM overhead.
- **ARC without GC pauses:** classes use automatic reference counting with a cycle collector. Borrowed-parameter inference, retain/release elision, stack promotion, and thread-local counts strip out most refcount traffic; value `struct`s carry zero header overhead, and `Arena`/`SlabPool`/`ObjectPool`/`GPUStagingPool` eliminate hot-loop heap churn.
- **Verification built in:** strict `T?`, `@resource`, `@noThrow`, `@alloc(none|arena)`, `@ui`/`@blocking`, `@realtime`, and custom `@effect` rules run on every build today, with SMT `@requires`/`@ensures` proofs, lock-free concurrency model checking, and translation validation planned on the same source.

### Tradeoffs (no free lunch)

- Heap class instances carry a 48-byte ARC header. Static elision and stack promotion eliminate most refcount work, and value `struct`s have zero header overhead for dense entities. Even 1 million heap objects (+48 MB) stays well below an Electron shell.
- Monomorphized generics trade a small amount of binary size for zero runtime dispatch overhead.
- Transpiling to C11 adds a front-end step before Clang/GCC/MSVC builds native code, offset by cached parallel module-unit builds.
- The ecosystem is young and opinionated, shaped directly by real production apps written in btrc.

---

## Quick start

```bash
git clone https://github.com/schiffy91/btrc.git
cd btrc
nix develop                # Python, C/C++ toolchains, and every tool the repo uses
make NIX= build            # writes bin/btrcpy (or `make btrcc` for the self-hosted compiler)
./bin/btrcpy tests/corpus/basics/Hello.btrc -o hello.c
cc -std=c11 hello.c -o hello -lm -lpthread
./hello
```

## Documentation

- [User guide](docs/user/getting-started.md): language tour, memory and concurrency, GPU and ML, packages, interop, and cookbook.
- [Compiler guide](docs/compiler/architecture.md): six-stage pipeline, shared specs, runtime, C compatibility, and CI.
- [Specifications](docs/specs/README.md): normative language contracts and tracked gaps.
- Platform support: [pinned targets and toolchains](docs/design/platform-toolchain-matrix.md). Every stdlib package declares its OS providers in `btrc.toml`.

`make docs` runs `btrcdoc` over the inline `///` documentation across the standard library, self-hosted compiler, runtime, and tools, emitting searchable sites to `build/docs/` with a generated platform support matrix.

## License

MIT. See [LICENSE](LICENSE).
