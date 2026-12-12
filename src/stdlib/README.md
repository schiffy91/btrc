# BTRC standard library layout

`src/stdlib` is the compiler-owned standard library. It is written in btrc,
and its directory layout is its import API: `import Library.Net.HTTP.HTTPClient;`
names `Net/HTTP/HTTPClient.btrc`.

## Domains

The library has thirteen top-level domains.

| Domain | Packages | Covers |
| --- | --- | --- |
| `Core` | one package | Collections, text, bytes, compression, math, JSON and TOML, time |
| `System` | `CLI`, `Concurrency`, `Daemon`, `FUSE`, `FileSystem`, `Graph`, `IPC`, `Platform`, `Power`, `Process`, `Terminal` | The host: files, processes, terminals, worker pools, daemons, userspace filesystems, shared-memory rings between processes, wake locks and power events |
| `Net` | `HTTP`, `IPC`, `Sockets`, `TLS` | TCP sockets, first-party TLS 1.2 and 1.3, HTTP client and server, local application channels |
| `Crypto` | `Channel`, `Hash`, `Keys`, `Primitives` | SHA-256 and checksums, Ed25519 signing keys, an encrypted channel, the primitives under them |
| `Data` | `SQLite` | SQLite databases: prepared statements, typed columns, transactions |
| `GPU` | one package | Device, programs, buffers, textures, surface rendering, readback |
| `ML` | one package | Tensors, autograd tape, GPU kernels, optimizers, Safetensors and GGUF model I/O |
| `Scripting` | one package | Sandboxed bytecode VM, compiler, lexer, capability permissions and host value interop |
| `UI` | `Canvas`, `Declarative`, `Fonts`, `Icons`, `Layout`, `Material`, `Native`, `Native/Tray`, `Native/WebView`, `Prefabs`, `Render`, `Theme` | Native windows and controls, retained reactive declarative UI, a canvas element tree, font loading and rasterization, vector icons and system symbols, the layout arena and solver, translucent materials, built-in prefabs with native and themed renderers, render commands, themes and live system appearance, tray, embedded web view |
| `Media` | `Audio`, `Image`, `MIDI`, `Realtime`, `Transport` | Audio devices and realtime callbacks, PNG and JPEG codecs, DDS decoding, MIDI ports and messages, realtime buffers and queues, clip transport |
| `Hardware` | `Bluetooth`, `Gamepad`, `HID`, `USB` | USB descriptors, hosts and gadgets, the HID contract, Bluetooth addresses, pairing and L2CAP, game controllers |
| `Testing` | one package | `Expect` assertions, `TestDir`, `TestCase` and `TestSuite` |
| `Interop` | `COM`, `Callback`, `DBus`, `Java` | Owned C callbacks, a first-party D-Bus client, the COM apartment and the Java VM that generated bindings call |

No `.btrc` file sits at the root of `src/stdlib`. The root holds only
`btrc.toml`, `btrc.lock`, `btrc.symbols` and this file.

## The Core prelude

`Core/btrc.toml` lists a `prelude`. In strict mode both compilers import these
modules into every user source file, so a program uses them without an import:

| Module | Declares |
| --- | --- |
| `Collections.Vector`, `Collections.Map`, `Collections.Set`, `Collections.Array`, `Collections.List` | The collection classes |
| `Collections.Iterable` | `Iterable<T>`, the for-in protocol |
| `Bytes.Bytes` | `Bytes` |
| `Text.StringBuilder`, `Text.Strings` | `StringBuilder`, `Strings`, `UTF8` |
| `Math.Math` | `Math` |
| `Data.JSON` | `JSONValue`, `JSONParser` |
| `Time.DateTime`, `Time.Timer` | `DateTime`, `Timer`, `MonotonicClock` |

A prelude module is skipped when a user file declares a top-level name that the
module also declares, so a program may define its own `Vector`. Everything
else is imported explicitly, including the rest of `Core`
(`import Library.Core.Text.Regex;`, `import Library.Core.Math.Random;`).
`--relaxed-imports` composes the same prelude modules without per-file
visibility. The rule is specified in
[`docs/specs/imports.md`](../../docs/specs/imports.md).

## Packages and dependencies

Each package is a folder with its own `btrc.toml`, named
`btrc_stdlib_<domain>_<package>` (`btrc_stdlib_net_http`), or
`btrc_stdlib_<domain>` when the domain is one package (`btrc_stdlib_core`,
`btrc_stdlib_gpu`, `btrc_stdlib_testing`). The manifest declares the modules
the package exports, its target providers, and its native bindings, sources,
frameworks and libraries. Module names inside a manifest are relative to the
package (`MacOS.MacOSWindow`).

Every package lists the packages it imports under `[dependencies]`, by
relative path:

```toml
# src/stdlib/Net/TLS/btrc.toml
[dependencies]
Core = { path = "../../Core" }
System_Platform = { path = "../../System/Platform" }
Crypto_Hash = { path = "../../Crypto/Hash" }
Crypto_Primitives = { path = "../../Crypto/Primitives" }
```

`Core` has no dependencies. The root `btrc.toml` is the
`btrc_stdlib_runtime` package: it exports nothing and depends on all 43
packages by path, so one root `btrc.lock` covers the graph and no package
carries its own lock.

The library may require first-party code and what the target's operating
system supplies. `tests/stdlib-dependencies.toml` lists what each system
supplies and the remaining third-party rows, and
`tests/harness/dependencies.py` fails on a requirement without a row.

## Facades and module paths

A package with more than one public module usually has a facade module named
after its folder: `Net/HTTP/HTTP.btrc`, `System/FileSystem/FileSystem.btrc`,
`Media/Image/Image.btrc`, `UI/Canvas/Canvas.btrc`. `import Library.Net.HTTP;`
selects the facade, and the other modules are addressed by path
(`Library.Net.HTTP.HTTPClient`, `Library.System.FileSystem.FileTree`,
`Library.Crypto.Hash.SHA256`). A facade only imports. Write the package name
once: `Library.Net.HTTP` is the facade, and a path that repeats the name is
rejected by `tests/unit/btrc/test_naming_convention_contract.py`.

Some packages have no facade, and a consumer imports the modules it uses:
`GPU` (`Library.GPU.GPUDevice`), `Media/Realtime`
(`Library.Media.Realtime.OwnedBuffer`), `Media/Transport`, `Interop/COM`,
`Interop/Java`, and the folders inside `Core`
(`Library.Core.Collections.Vector`).

GPU buffer and command modules use Metal on Apple devices and Vulkan on Linux, Windows and Android. Compute programs can request CUDA. The compiler emits WGSL with `--gpu-target wgsl`.

Files are named after their primary class, in PascalCase with capitalized
acronyms (`HTTPClient.btrc`, `MacOSWindow.btrc`).

## Platform code

Platform code lives in a platform subfolder of its package and implements the
package's portable contract: `UI/Native/MacOS`, `UI/Native/Windows`,
`Media/Audio/Linux`, `Net/Sockets/Windows`, `System/Process/Unix`. `Unix` holds
what the POSIX targets share, and `Apple` holds what macOS, iOS and iPadOS
share. A `[[package.providers]]` entry maps a portable module to its
implementation for each target OS:

```toml
# src/stdlib/Media/Audio/btrc.toml
[[package.providers]]
module = "Audio"
implementation = "MacOS.AudioProvider"
os = ["macos"]
```

Consumers import the portable module and never name a platform module.
Selection follows the compilation target, so a program transpiled on one host
for another passes `--target`.

Native headers that a package binds sit beside the code they describe
(`UI/Native/MacOS/AppKit.h`, `Media/Image/Apple/ImageIO.h`,
`System/Concurrency/NativeThreads.h`). The Windows POSIX header overlays are
not stdlib modules: they live in `src/runtime/windows-posix/`.

## Naming

Interfaces are `I`-prefixed (`IView`, `IWindow`, `IDirectoryPicker`,
`IEncodedImageDecoder`). Providers are `<Platform><Capability>`. Value types
carry no platform prefix. `Iterable<T>` is the one interface without the
prefix, because it is the language's for-in protocol.

Enum members are prefixed constants in upper snake case that carry their
enum's stem (`AUDIO_DEVICE_BUSY`, `STACK_ALIGN_START`), because a bare
`Pending` or `Start` would claim a top-level name that every importer sees.

## `btrc.symbols`

`btrc.symbols` maps each top-level stdlib symbol to the module that declares
it, so strict import checks do not parse the library on every compile. It is
generated: `make generate` rewrites it, and
`make generated-check` fails on a stale index.

Packages with behavior worth explaining have their own `README.md`.

## Drift findings

The structure-first review of the stdlib, the compilers' stdlib-facing code,
tests, tools and CI between 2026-10-01 and 2026-10-03 ranked 77 btrc findings
(`btrc-D001` to `btrc-D077`; the BTRSmith findings are tracked in the BTRSmith
repository). 76 are closed and 1 has a documented exception. Evidence is the
commit or commits that closed it. The Area column uses the directory names of
that review, before the library was arranged into domains.

- **D024 (exception).** The Linux dev shell has no lldb whose Python matches
  the DAP adapter, and the native header reader has no Linux compiler
  provider, so the Linux runner skips the lldb, pugixml, native-compiler
  provider and native-receipt provider tests with `covered_by = "macos"`
  (`.github/ci/expected-skips/linux-devcontainer.json`). Closing it means adding
  both to the Linux shell and deleting those four skip rules.
- **D044.** `ImageIoCleanup`'s packaged binding is proved only on macOS,
  where the native header reader runs it.
- **D067.** `tests/fixtures/native-package/Makefile` is standalone so
  the flake's `native-package-plan` check copies only that directory into its
  sandbox. Its header comment says so.

| Finding | Severity | Area | Status | Evidence |
| --- | --- | --- | --- | --- |
| D001 | high | build/packaging | closed | `3120693`, `c61a14b` |
| D002 | high | ci | closed | `75b8911`, `de086fd` |
| D003 | high | stdlib/GUI/Linux | closed | `91ac9c6` |
| D004 | high | stdlib/GUI | closed | `88f5023` |
| D005 | medium | stdlib/GUI/Linux | closed | `f7aefd7` |
| D006 | medium | stdlib/GUI/Linux | closed | `14975a1` |
| D007 | medium | stdlib/GUI/Linux | closed | `f92b761`, `eff50b8` |
| D008 | medium | stdlib/GUI/MacOS | closed | `2e8cf3d`, `f0f19ce` |
| D009 | medium | stdlib/Audio/Linux | closed | `b17bf68` |
| D010 | medium | stdlib/Audio/Linux | closed | `b17bf68` |
| D011 | medium | stdlib/Realtime | closed | `7948af0`, `c920421` |
| D012 | medium | stdlib/root Process | closed | `58bf9bb`, `c278e58` |
| D013 | medium | stdlib/root TOML,Platform | closed | `61e1c95`, `f95af8f` |
| D014 | medium | stdlib/root collections | closed | `12c0838` |
| D015 | medium | stdlib/root JSON | closed | `fae27b4` |
| D016 | medium | stdlib/root Callback | closed | `d1efd49` |
| D017 | medium | stdlib/Image,GPU | closed | `5aa4913`, `a60d01a` |
| D018 | medium | stdlib/UI | closed | `8d2fe02` |
| D019 | medium | stdlib/Tray/Linux | closed | `84483ad` |
| D020 | medium | stdlib/BackgroundJobs,FileSystem | closed | `49e5563`, `7b6ef8a` |
| D021 | medium | tests harness | closed | `6f013a8`, `5f02b09` |
| D022 | medium | build | closed | `82298db`, `799dc97` |
| D023 | medium | gates | closed | `76d85da`, `c61a14b` |
| D024 | medium | nix | exception | `7948af0` |
| D025 | medium | tools | closed | `6f013a8`, `5cd6899` |
| D026 | low | stdlib/GUI | closed | `a12db55`, `1525bfb` |
| D027 | low | stdlib/root Process | closed | `58bf9bb` |
| D028 | low | stdlib FileSystem/Daemon/BackgroundJobs | closed | `eb4db15` |
| D029 | low | stdlib misc correctness | closed | `1e0f757`, `86177db`, `1525bfb`, `b17bf68` |
| D030 | low | test coverage | closed | `3e778bf`, `88f5023`, `d22ae5f`, `5472e1a` |
| D031 | high | stdlib/Realtime structure | closed | `c920421`, `dd3f334`, `bf77ad9` |
| D032 | high | stdlib/UI structure | closed | `8d2fe02` |
| D033 | high | stdlib/GUI manifest | closed | `a26efb0` |
| D034 | medium | stdlib/GUI legacy toolkit | closed | `1bdbfd4` |
| D035 | medium | stdlib/GUI contracts | closed | `1525bfb` |
| D036 | medium | stdlib facades | closed | `dad13d0`, `5aa4913`, `e4825f3` |
| D037 | medium | stdlib/Tray | closed | `84483ad` |
| D038 | medium | stdlib native code | closed | `b6348f0`, `84483ad` |
| D039 | medium | stdlib/LocalApplicationChannel | closed | `b3eb878` |
| D040 | medium | stdlib/BackgroundJobs | closed | `49e5563`, `f79e68a`, `0613211` |
| D041 | medium | stdlib/GPU runtime placement | closed | `1532655` |
| D042 | medium | stdlib/root JSON,Datetime | closed | `86177db`, `16b8d0c` |
| D043 | medium | compiler python structure | closed | `ec1d7b8` |
| D044 | medium | tests structure | closed | `571d2ff`, `a06e9a3`, `ebff3e9`, `95f0406`, `906fcad`, `dcdade3`, `e495f69` |
| D045 | medium | stdlib/GUI/Linux structure | closed | `66cffb1` |
| D046 | medium | examples native | closed | `bb3845a`, `5be7366` |
| D047 | low | manifests | closed | `0429f6e`, `2e8cf3d`, `b6348f0` |
| D048 | low | strict imports and externs | closed | `bb04d06`, `0f2cb5d`, `ece02ef` |
| D049 | low | native header reader | closed | `c51b9da`, `425e5c0` |
| D050 | medium | stdlib duplication UTF-8 | closed | `ac713c5` |
| D051 | medium | stdlib duplication primitives | closed | `ac713c5`, `d2dc5a0`, `0f2cb5d` |
| D052 | medium | stdlib/root Strings | closed | `eb4db15` |
| D053 | medium | stdlib/Audio duplication | closed | `eb4db15` |
| D054 | medium | stdlib/Image duplication | closed | `5aa4913` |
| D055 | medium | stdlib/GUI duplication | closed | `a87bc6b`, `53288fb`, `f0f19ce` |
| D056 | medium | stdlib/GUI dead code | closed | `2e8cf3d`, `f0f19ce`, `66cffb1`, `b17bf68` |
| D057 | medium | stdlib/UI,App dead code | closed | `66aa56c`, `8d2fe02`, `bf77ad9` |
| D058 | medium | stdlib HTTP/Terminal dead code | closed | `0f2cb5d`, `125139d` |
| D059 | medium | stdlib root dead code | closed | `ece02ef`, `58bf9bb`, `d1efd49`, `80c2089` |
| D060 | medium | runtime/compiler aliases | closed | `eb4db15` |
| D061 | low | stdlib FileSystem/Daemon dead code | closed | `11bcd43`, `a34c4bc`, `bbaf468`, `ae628c8` |
| D062 | low | stdlib misc duplication | closed | `a60d01a`, `d1efd49`, `5aa4913`, `8d2fe02` |
| D063 | medium | stdlib/root Math | closed | `032c566` |
| D064 | medium | tests dead code | closed | `3a6d389` |
| D065 | medium | tools dead code and aliases | closed | `dab92e3` |
| D066 | low | tools | closed | `641778b`, `cf7b714`, `2cf1910`, `8957eee` |
| D067 | medium | examples | closed | `812fe83`, `9fa3481` |
| D068 | medium | naming interfaces and files | closed | `755f1d8`, `5edc98a`, `d4539b4`, `1618560` |
| D069 | medium | naming identifiers | closed | `6c0f375`, `efd0cf2`, `8acf2ee`, `71c07cb` |
| D070 | low | facade spelling | closed | `34c5551` |
| D071 | high | docs UI | closed | `8d2fe02` |
| D072 | medium | docs README.md | closed | `180f2d9` |
| D073 | medium | docs AGENTS.md | closed | `180f2d9`, `7f0131e`, `4c9af96` |
| D074 | medium | docs design | closed | `180f2d9` |
| D075 | medium | docs stdlib | closed | `1e940f1`, `c7f785e` |
| D076 | low | docs in-source comments | closed | `eb4db15` |
| D077 | low | repo hygiene | closed | `88a5c36`, `5f02b09` |
