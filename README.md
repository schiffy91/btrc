# btrc

Write once and ship *truly native* apps on iOS, macOS, iPadOS, Windows, Android, Linux, and Web. Across every platform, your apps are fast, memory-safe (no garbage collector!), GPU-accelerated, and often very tiny (KB or MB). The compiler and its batteries-included standard library are open source, with syntax close enough to Java, C#, and TypeScript that both coding agents and human reviewers are immediately productive.

## Why another language?

Building cross-platform native software today means choosing which pain you want to live with. Ship a web stack? Your app is now a 150 MB executable that takes half a gig of RAM – just to draw a window. Go native? You split your codebase across Swift, Kotlin, C++, and JavaScript, forcing both humans and coding agents to juggle incompatible toolchains, manage different bugs across different platforms, and specialize per platform.

Basically, every "write once, run anywhere" option carries a heavy catch. You just choose which you're OK with – browser bloat, tracing GC pauses in realtime graphics and audio, no GPU acceleration, complex borrow-checker friction on everyday code, or missing platforms. And these technical compromises aren't just inconveniences – they hit your product and business goals directly. Apps grow too large to download or update over cellular on Apple's App Store and Google's Play Store, they launch slowly, feel sluggish, and drain battery, hurting market penetration, retention, and overall user satisfaction; sometimes you don't even build for a platform because the investment and processes needed are non-trivial.

### What a stack built today needs

- **Cross-platform (write once, deploy everywhere).** Maintaining parallel codebases across iOS, macOS, iPadOS, Windows, Android, Linux, and Web multiplies engineering cost, creates feature drift, and forces constant `#ifdef` workarounds.
- **Open source.** Closed SDKs and proprietary runtimes hide bloat, platform bugs, and security flaws behind black boxes that neither your engineers nor your agents can audit or fix across platforms.
- **Fast.** Interpreted runtimes, heavy abstraction layers, and stop-the-world garbage collection cause dropped frames, audio glitches, slow startups, and sluggish interfaces.
- **Native.** Wrapping apps in an embedded browser or heavy VM blows past mobile cellular download limits, wastes memory and battery, and leaves software feeling foreign on every OS.
- **GPU accelerated.** Modern graphics, media, and ML workloads belong on the GPU, yet writing and maintaining separate Metal, Vulkan, CUDA, and WebGPU codepaths plus hand-packed buffer layouts is slow and error-prone.
- **Memory-safe.** Manual memory management lets leaks, buffer overflows, and use-after-free bugs slip into production, especially at the pace coding agents write code.
- **Formally verified.** Unit tests and code review only check the inputs and timings someone thought of, letting rare edge cases, protocol violations, lock-free races, and silent miscompilations reach production. Proving correctness mathematically today means maintaining a second model in a separate proof language (Lean, Coq, TLA+) that few engineers or agents know and that drifts from the code that actually ships.
- **Supply-chain safe.** Pulling in hundreds of transitive third-party packages for basic plumbing exposes every build to abandoned maintainers, silent regressions, and compromised updates.
- **Package management.** Ad-hoc build scripts, system library mismatches, and fragile vendoring waste hours trying to reproduce a build across developer machines and CI.
- **In-distribution for agents.** Exotic syntax and heavy type-system gymnastics burn agent retries and context, making models fight the compiler instead of solving product problems.
- **Easy for humans to review.** When agents write most of the code, humans still own correctness and architecture; cryptic macros, lifetime puzzles, and dense boilerplate turn review into rubber-stamping.
- **Batteries included.** Hunting down and stitching together third-party libraries for HTTP, TLS, crypto, compression, JSON, audio, images, and UI introduces bloat, version conflicts, and security gaps before you write line one of your app.
- **Extensible with plugins.** Letting users script or extend an app usually forces you to embed a second language (like Lua or JavaScript) and maintain a parallel API bridge, or expose host memory through native shared-library plugins.
- **Reuse existing libraries and code.** Teams cannot rewrite decades of proprietary and battle-tested native libraries (C, C++, Objective-C, Java, COM) from scratch just to adopt a newer language.

## btrc is a sin eater

No existing language checks all of these boxes because solving all of them together is a massive undertaking with no clear financial reward. With the help of coding agents, however, a passionate team can pull this off.

Instead of forcing every application team to absorb those sins into its own codebase (`#ifdef` forests, duplicated platform stacks, bloated browser shells, brittle FFI bridges, and sprawling lockfiles), btrc acts as a [sin eater](https://en.wikipedia.org/wiki/Sin-eater). The language, compiler, and standard library take on that pain for you, and manual overrides let you choose exactly which sins you want to keep around.

| Capability | btrc | Rust | Swift | TypeScript / Electron | Go | C / C++ | Zig |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fast, tiny native binaries (KB/MB), no GC pauses | Yes | Yes | Yes | No | No (GC) | Yes | Yes |
| Memory-safe by default, manual override when needed | Yes | Borrow checker | Yes | Yes (GC) | Yes (GC) | No | No |
| Built-in compile-time and formal verification (no separate proof language) | Yes (SMT/MC planned) | External (Kani / Verus) | Partial | No | No | External (CBMC) | No |
| Links existing native libraries (C, C++, ObjC, Java, COM) | Yes | FFI / `unsafe` | Interop layer | Native glue | `cgo` overhead | Partial | C native / partial |
| Unified CPU + GPU shaders (Metal, Vulkan, CUDA, WebGPU) | Yes | External crates | Metal only | No | No | No | No |
| Native UI + batteries-included stdlib (all 7 platforms) | Yes | No | Apple-first | Webview only | Partial | No | No |
| In-distribution syntax for agents & fast human review | Yes | Steep | Moderate | Yes | Yes | Rough | Moderate |
| Built-in sandboxed plugins in the same language | Yes | No | No | Partial | No | No | No |
| Open-source compiler, stdlib, and native package manager | Yes | Yes | Yes | External npm | Yes | Partial | Yes |

## How it works

btrc is a self-hosted six-stage compiler (Lexer, Parser, Analyzer, IR Generator, Optimizer, and Emitters) driven by formal grammar and AST specifications. Every language feature is lowered in IR before reaching the backend emitters:

- **Strict C11 and WebAssembly output.** For CPU code, btrc emits clean, warning-free C11 across parallel module units compiled by Clang, GCC, MSVC, or Emscripten (`wasm32-web`). You get decades of native codegen optimization, standard debuggers, and sanitizers (ASan, UBSan, TSan) with zero runtime VM overhead.
- **Memory management without a GC.** Classes use automatic reference counting with a cycle collector, avoiding stop-the-world pauses. The optimizer eliminates most refcount traffic statically through borrowed parameter inference, retain/release elision, escape-analysis stack promotion, and non-atomic thread-local counts. Value `struct`s carry zero header overhead, `Library.Core.Memory` (`Arena`, `SlabPool<T>`, `ObjectPool<T>`, `BufferPool`) and `GPUStagingPool` eliminate hot-loop heap churn, and raw pointers remain available when you opt in.
- **Verification built into the language and stdlib.** Instead of asking every app team to maintain a separate theorem-prover model, btrc eats the verification burden once in the compiler and standard library so your batteries-included foundation is rock solid. Fast decidable proofs run on every build today: strict `T?` nullability, `@must_close` linear handles (`GPUFence`, `GPUCommandBatch`, file leases, snapshots), `@nothrow` cleanup paths, `@noalloc` / `@alloc(arena)` allocation bounds, `@ui` + `@blocking(category)` non-blocking call graphs (with `--report-ui-escapes` and `UIWatchdog`), and `@realtime` bounded execution (forbidding allocation, throws, unbounded loops, and recursion). Deeper formal proofs are planned on the same btrc source and stdlib primitives: SMT `@requires`/`@ensures` contracts across codecs, parsers, and memory pools, lock-free concurrency model checking on emitted C11 (`SPSCQueue`, `MPSCQueue`, executors, ARC gates), and compiler translation validation, so apps inherit verified primitives without writing proof scripts.
- **First-class GPU shaders.** Mark functions `@gpu(compute)`, `@gpu(vertex)`, `@gpu(pixel)`, or `@gpu(stage)` using plain value `struct`s and regular pure btrc helpers. The compiler verifies GPU legality and CPU/GPU struct byte layouts at compile time, then emits native **Metal (MSL)** on Apple, **Vulkan (SPIR-V)** on Linux, Windows, and Android, **CUDA (PTX + cuBLAS)** on NVIDIA, and **WebGPU (WGSL)** on Web.
- **Native OS integration and zero-copy interop.** The 11-domain standard library is written in btrc and binds directly to each OS (`UI.Native` maps to AppKit, UIKit, Wayland, Win32, Android Views, and real browser DOM; `UI.Canvas` renders directly to native GPU surfaces). Existing C, C++, Objective-C, Java, COM, and DBus libraries link through `btrc.toml`, and `Library.Scripting` embeds a virtualized bytecode VM with JSON-configured permissions for safe user plugins in the same language.

## There is no free lunch

btrc solves all those problems – but at what cost? We think the costs are low given the benefits, and, if you disagree, feel free to contribute PRs to improve the language and its ecosystem (or just use something else!)

- Heap class instances carry a 48-byte ARC header and refcounting overhead. Compile-time ARC elision removes most of the refcount CPU work, and escape analysis can stack-allocate short-lived objects; for objects that do live on the heap, that 48-byte header remains. In extreme scenarios with millions of discrete entities, use `struct`s instead of classes. Even with 1 million heap objects, +48 MB is still less than the RAM cost of Electron.
- Monomorphized generics trade off binary size for zero runtime dispatch overhead. Each unique generic instantiation adds bytes, though in practice this adds very little space.
- Transpiling to C11 adds a front-end compilation step before Clang, GCC, or any other C11 compiler builds the native binary (offset by cached parallel module-unit builds).
- Young and maturing ecosystem, with a benevolent ruler who makes changes based on taste, opinions, and real usage of the language.

## What it looks like

### Ordinary code

```
interface Priced {
    int cents();
}

class Item implements Priced {
    public string name;
    public int price;

    public Item(string name, int price) {
        self.name = name;
        self.price = price;
    }

    public int cents() { return self.price; }

    public string toString() {
        return f"{self.name}: {self.price / 100}.{self.price % 100}";
    }
}

int main() {
    Vector<Item> cart = [];
    cart.push(Item("coffee", 350));
    cart.push(Item("bagel", 275));
    cart.push(Item("orange", 95));

    int total = 0;
    for item in cart {
        print(item.toString());
        total += item.cents();
    }

    Vector<Item> cheap = cart.filter(bool function(Item i) { return i.cents() < 300; });
    print(f"{cart.length} items, {cheap.length} under 3.00, {total} cents total");
    return 0;
}
```

```
coffee: 3.50
bagel: 2.75
orange: 0.95
3 items, 2 under 3.00, 720 cents total
```

No manual `free`, no `strlen`, no `printf` format string, no header file. The
`Item` objects are reference counted and released when `cart` goes out of
scope, and the whole program is one self-contained `.c` file when you are done.

### It is still C

Nothing above replaces C -- it sits on top of it. Structs, pointers, `malloc`,
the preprocessor and any C library you want are all still right there, in the
same file, with no binding layer in between. And when reference counting is not
the ownership model you want, `release` and `delete` hand you the refcount
directly.

```
#include <math.h>

struct Vec2 { float x; float y; };

float length(struct Vec2* v) {
    return sqrtf(v->x * v->x + v->y * v->y);
}

class Node {
    public int value;
    public Node(int value) { self.value = value; }
}

int main() {
    struct Vec2 v = {3.0f, 4.0f};
    printf("len = %f\n", length(&v));

    int* buf = (int*)malloc((size_t)4 * sizeof(int));
    buf[0] = 7;
    free(buf);

    Node a = new Node(1);    // refcounted: released for you when a leaves scope
    Node b = new Node(2);
    release b;               // rc--: that was the last reference, so b is
                             //   destroyed here and set to null
    Node c = new Node(3);
    delete c;                // destroy right now, whatever the count
    return 0;
}
```

`keep` is the other half of that: `keep p;` pins an object across a boundary
the compiler cannot see -- a pointer handed to a C callback, say -- and the
matching `release` on the far side lets it go. A `keep` parameter does the same
for the duration of one call.

btrc is a little stricter than C where C is genuinely dangerous: that
`(size_t)4` is required, because mixing `int` with `size_t` in an arithmetic
operator is a compile error rather than a platform-dependent surprise.

### Compile-time guarantees

Annotations let the compiler verify thread, allocation, exception, nullability,
and resource-lifetime rules across call graphs in both the reference and
self-hosted compilers:

```
@must_close(close)
class FileLease {
    public @nothrow void close() { /* ... */ }
}

@blocking(heavy_compute)
Image decodeThumbnail(Bytes encoded) {
    /* heavy decode: rejected when called synchronously from @ui */
}

@alloc(arena)
void packTile(Arena scratch, Span<float> dst) {
    /* may allocate from scratch Arena, never arbitrary heap/ARC */
}

@ui
void onRowClick(string? selectedPath) {
    if (selectedPath == null) { return; }      // strict T? narrowing required
    var lease = FileLease();
    try { /* ... */ } finally { lease.close(); } // @must_close checked on all paths
}
```

Pass `--report-ui-escapes` to list every `@ui(blocking)` waiver in a build, and
run apps with `BTRC_UI_WATCHDOG_FAIL=1` to catch runtime UI-thread stalls or
blocking calls during testing.

### GPU compute

Mark a compute entry with `@gpu(compute)`. The compiler checks resource types,
lays out the scalar arguments and emits the shader for the platform.

~~~btrc
@gpu(compute) void sgdUpdate(ElementIndex e, float lr, ReadWriteBuffer<float> weights, ReadBuffer<float> gradients) {
    int i = e.index;
    float w = weights[i];
    weights[i] = w - lr * (gradients[i] + 0.001f * w);
}
~~~

A batch dispatches the entry over the weights and returns a fence on submission.

Here is that kernel fitting `y = 2x + 3` by gradient descent -- gradients on the
CPU, the weight update on the GPU, 300 epochs:

![Stochastic gradient descent, rendered from btrc](docs/images/sgd.gif)

Every frame of that animation was drawn from btrc, running the training loop and
rasterizing each epoch to an offscreen surface -- no window, no display server.

### Hardware-accelerated 3D

A GPU view is an ordinary object you hand a shader and some uniforms. This is
the note highway from [BTRSmith](https://github.com/schiffy91/btrsmith), a
guitar-learning app written entirely in btrc: the song plays, the chart scrolls
toward you, and every note is a lit, bevelled tile with its fret number:

![BTRSmith's player: tablature, the 3D note highway and the fretboard, all drawn by btrc](docs/images/btrsmith-player.png)

Each frame starts on the CPU as plain btrc values. The projection walks the
authored arrangement against the transport clock, keeps the notes inside the
look-ahead window, works out where the fretting hand should be, and hands the
renderer one `Highway3DFrame`:

```
/* Highway3DProjection.btrc: one frame from the transport clock. */
if (note.start().value() <= horizon && note.end().value() >= now) {
    visible.push(Highway3DNote(index, note.stringIndex(), note.fret(),
        note.start().value() - now,                              // frames until impact
        note.end().value() > now ? note.end().value() - now : 0LL,  // sustain left
        self.techniques(authored),
        showFret=self._fretLabels.get(index), chordName=self._chordNames.at(index)));
}
// ...
return Highway3DProjectionOutcome.ready(Highway3DFrame(clock.session(), clock.epoch(),
    clock.deviceFrame(), TransportFrame(now), self._spec.lookAheadFrames,
    self._timeline.stringCount(), visible, truncated, hand,
    HighwayFretRange(firstFret, lastFret), impacts));
```

The BTRSmith image above records the renderer used for that capture. The current
GPU view accepts typed shader entry points. The Triangle example creates its
pipeline after the surface reports its pixel format. Each draw passes a color
value to the pixel shader.

```
@gpu(pixel) Float4 triangleColor(TriangleCorner corner, Float4 color) { return color; }

var pipeline = view.createPipeline(triangleCorner, triangleColor,
    GPURenderState().colorTarget(renderer.format(), GPU_BLEND_NONE));
renderer.pass().draw(pipeline, 3, 1, Float4(1.0f, 0.0f, 0.0f, 1.0f));
```

The example can also read the frame back and check the red center pixel and
black background. [Triangle source](tests/fixtures/gpu/Triangle.btrc)

### Native UI

There are two ways to put something on screen, and btrc ships both.

**Real platform controls.** `GUI` creates an actual window with actual native
widgets -- AppKit views on macOS, native Wayland controls on
Linux -- behind the portable `IWindow`, `IButton`, `ITextField` interfaces, so
the program never names a platform:

```
var window = GUI.createWindow("Native BTRC", 440.0, 180.0);
var content = GUI.createColumn(16.0);
var title = GUI.createTextField("Native BTRC", "Window title");
var rename = GUI.createButton("Apply title");

window.attachRoot(content);
content.attach(title);
rename.onAction(RenameWindow(window, title), actions);
window.show();
GUI.run();
```

**A toolkit btrc draws itself.** When you want to own every pixel, `View` builds
a tree and rasterizes it, with the same layout on every platform:

```
View build() {
    return View.column().pad(16).withGap(8).kids([
        View.text("Hello — héllo"),
        View.button("Increment", "inc"),
        View.checkbox("Word wrap", "wrap", true),
        View.spacer(),
        View.row().withGap(8).kids([
            View.button("Save", "save"),
            View.button("Quit", "quit"),
        ]),
    ]);
}
```

Here is the first way at full size: BTRSmith's library, 922 albums scanned
from a Rocksmith DLC folder, with artwork decoded off the main thread and a
recycled pool of native cells behind a scroll view:

![BTRSmith's library screen, built from btrc's native controls](docs/images/btrsmith-library.png)

An album card is a handful of native controls that get rebound as the grid
scrolls. Only what changed reaches the platform -- text, visibility and frames
are compared before a setter is called, and artwork already decoded on a worker
is presented as a handle rather than re-encoded:

```
/* AlbumGrid.btrc: bind one recycled card to an album. */
public void bind(AlbumCellView cell, bool opensSection, AlbumLibraryNativeLayout layout,
                 double x, double y, string unknownYear) {
    string identity = cell.album.id().value();
    bool hasArtwork = cell.artwork != null;
    if (identity != self._identity || cell.artworkRevision != self._artworkRevision || hasArtwork != self._hasArtwork) {
        if (cell.artworkHandle != null) { self._artwork.setImageHandle(cell.artworkHandle); }
        else { self._artwork.setImage(cell.artwork); }
        self._identity = identity;
        self._artworkRevision = cell.artworkRevision;
        self._hasArtwork = hasArtwork;
    }
    string artistText = cell.album.artist();
    if (artistText != self._artistText) { self._artistText = artistText; self._artist.setText(artistText); }
    string yearText = cell.album.year().isKnown() ? f"{cell.album.year().value()}" : unknownYear;
    if (yearText != self._yearText) { self._yearText = yearText; self._year.setText(yearText); }
    string statusText = hasArtwork ? "" : (cell.artworkLoading ? "Loading artwork…"
        : (cell.artworkError.isEmpty() ? "No artwork" : f"Artwork unavailable: {cell.artworkError}"));
    if (statusText != self._statusText) { self._statusText = statusText; self._artworkStatus.setText(statusText); }
    // ...
}
```

The cell's controls are created once (`GUI.createPanel`, `GUI.createImageView`,
`GUI.createLabel`) and live in the card for the life of the grid; the same
source produces the AppKit screen on macOS and the drawn screen above on Linux.
[`Native.btrc`](tests/fixtures/gui/Native.btrc) holds the portable native fixture.

### Wrapping a C library

Native interop is a declaration, not a bridge. Say which header you want, which
symbols to take from it, and who owns what. Given this C library:

```c
/* sessions.h */
typedef struct Session Session;

Session* session_open(const char* name);
int      session_count(Session* session);
void     session_close(Session* session);
```

the whole binding is:

```toml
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

and `Session` is now a typed btrc value:

```
var session = session_open("library");
if (session == null) { throw "cannot open the session"; }
print(f"{session_count(session)} entries");
/* session_close runs when the owner goes out of scope */
```

Three things are doing the work there. `header` means the compiler reads the
real header with Clang, so the types are the header's actual types rather than
a hand-transcribed guess that drifts. `ownership = "unique"` makes `Session` a
value that cannot be copied out of its owner, so it cannot be used after it is
closed. `release` names the function that frees it, so it cannot leak or be
closed twice, and you never write the call.

The real bindings look the same, only longer:
[`src/stdlib/Core/btrc.toml`](src/stdlib/Core/btrc.toml) binds the grapheme
segmenter this way and
[`src/stdlib/Core/Text/Grapheme.btrc`](src/stdlib/Core/Text/Grapheme.btrc)
is the btrc side of it. C++ and Objective-C work the same way, projected
through one generated `extern "C"` adapter, which is how CoreAudio, AppKit,
ImageIO and the native GPU library are all reached.
[docs/design/native-interop.md](docs/design/native-interop.md) inventories the
hand-written C that remains and tracks its migration.

## Quick start

```bash
nix develop                # Python, a C compiler and every tool the repository uses
make NIX= build            # writes bin/btrcpy, the reference compiler
./bin/btrcpy tests/corpus/basics/Hello.btrc -o hello.c
cc -std=c11 hello.c -o hello -lm -lpthread
./hello
```

`make btrcc` builds the self-hosted compiler as `bin/btrcc`, which takes the
same arguments.

## Documentation

- [User guide](docs/user/getting-started.md): the language, memory and
  concurrency, GPU and ML, packages and interop, and a cookbook.
- [Compiler guide](docs/compiler/architecture.md): the six stages, the shared
  specs, the runtime, C compatibility, and the tools and CI around them.
- [Specifications](docs/specs/README.md): the normative language contracts
  and the list of known gaps.
- Platform support: [the pinned targets and toolchains](docs/design/platform-toolchain-matrix.md).
  Each standard-library package states its providers per operating system in
  its `btrc.toml`.

`make docs` runs `btrcdoc` over the doc comments of the standard library and
of the self-hosted compiler, runtime and tools, and writes two searchable sites
to `build/docs/`, with a platform support matrix generated from the package
manifests. The guides above are not in those sites yet, so read them as
Markdown.

## License

MIT. See [LICENSE](LICENSE).
