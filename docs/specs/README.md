# Specifications

These documents are normative. Both compilers must agree with them, and a
difference between a compiler and a specification is a defect in the compiler
unless the specification is changed first. The guides in
[`docs/user/`](../user/) and [`docs/compiler/`](../compiler/) explain; the
records in [`docs/design/`](../design/) say why a decision was made.

## Language

| Document | Covers |
| --- | --- |
| [imports.md](imports.md) | Strict visibility, directed `import` edges, the Core prelude, `#include` compilation units, resolution and deduplication |
| [callbacks.md](callbacks.md) | `CFunction`, `RealtimeFunction`, nullable function pointers, checked callback mappings and owned closures |
| [realtime-primitives.md](realtime-primitives.md) | Fixed arrays, `OwnedBuffer<T>`, `Span<T>`, `Atomic<T>` and the SPSC queue that `@realtime` code is built from |
| [translation-limits.md](translation-limits.md) | When generic specialization is refused: growing specializations and the 32-level nesting backstop |
| [known-language-gaps.md](known-language-gaps.md) | Open gaps, the C that btrc rejects on purpose, and the supported forms of each C construct |

## Machine-read specifications

The compilers and tools are generated from, or read, these files. Edit the
file and regenerate; never edit the generated output.

| File | Covers |
| --- | --- |
| [`src/language/grammar.ebnf`](../../src/language/grammar.ebnf) | Keywords, operators and syntax rules |
| [`src/language/ast.asdl`](../../src/language/ast.asdl) | Every AST node and its fields |
| [`src/language/native_abi.asdl`](../../src/language/native_abi.asdl) | The data model for declarations read from native headers |
| [`src/language/hosted_abi.toml`](../../src/language/hosted_abi.toml) | Hosted C names, platform families and compiler limits |
| [`src/language/targets.toml`](../../src/language/targets.toml) | Compilation targets and the predefined macros `#if` evaluates |
| [`src/language/intrinsic_effects.toml`](../../src/language/intrinsic_effects.toml) | Realtime effects and C callees of intrinsic methods |
| [`src/runtime/core/manifest.toml`](../../src/runtime/core/manifest.toml) | Runtime helpers, their order and their dependencies |

## Packages, structure and toolchains

| Document | Covers |
| --- | --- |
| [`src/language/package-manifest.md`](../../src/language/package-manifest.md) | The `btrc.toml` schema, native bindings and the native link plan |
| [`docs/design/compiler-structure.md`](../design/compiler-structure.md) | The exact file inventory of both compilers, checked by tests |
| [`docs/design/platform-target-contract.md`](../design/platform-target-contract.md) | The shared target contract: target rows, the hosted ABI per target, provider filters and cache identity |
| [`docs/design/platform-toolchain-matrix.md`](../design/platform-toolchain-matrix.md) | The pinned toolchain for each target, read by `.github/ci/toolchain.py` |
| [`docs/devex/formatter.md`](../devex/formatter.md) | The `btrc-format` style and exit codes |
| [`docs/devex/build.md`](../devex/build.md) | The `btrc-build` commands and the workspace tables of `btrc.toml`, `[bundle]` and `[update]` included |
| [`docs/devex/drive.md`](../devex/drive.md) | The `btrc-drive` commands, the command-channel wire contract it expects from `UIAppDriver.attachCommands`, and the CUJ journey format |
