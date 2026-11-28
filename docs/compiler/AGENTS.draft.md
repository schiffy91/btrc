# btrc: architecture and development rules

> Draft. This file replaces the root `AGENTS.md` when Checkpoint 4 closes. It
> describes the tree as the plan leaves it. Before swapping it in, check the
> statements that depend on work still in flight: the eleventh stdlib domain
> (`ML`), the error-return exception lowering, and `src/devex/docgen/`. The
> native GPU backends have landed and `wgpu-native` is gone.

These rules apply to every contributor, human or agent. Read the whole file
before changing code. The guides in `docs/compiler/` explain each area, and
`docs/specs/` is normative.

## Before you start

1. Check `git status`. The repository is synced across machines, so `HEAD` can
   move and foreign uncommitted files can appear.
2. Read your memory notes, and the open issues and milestones on GitHub.
3. Run the gates that cover what you are about to touch, so you know what
   already fails.

The project does not fit in one context window. Commit working code often and
leave notes for the next session before context runs out. When context is
low, stop and save state. Do not bypass the architecture to finish faster.

## Layout

```text
README.md  AGENTS.md  LICENSE  Makefile  flake.nix  flake.lock
.github/     workflows, and ci/ (tiers.toml, local.json, ci.mk, expected-skips/, scripts)
nix/         packaging, dev container, the consumer library (btrc.lib.*)
src/
  language/  grammar.ebnf, ast.asdl, native_abi.asdl, hosted_abi.toml, targets.toml,
             intrinsic_effects.toml, package-manifest.md
  compiler/  codegen/, native_readers/, build.py, python/ (reference), btrc/ (self-hosted)
  runtime/   core/, gpu/, windows-posix/, windows-win32/, link_plan/
  stdlib/    11 domains, no loose root .btrc files
  devex/     docgen/, lsp/, formatter/, debug/, vscode/, testkit/
tests/       harness/, unit/, corpus/, native/, targets/, benchmarks/, fixtures/
docs/        user/, compiler/, specs/, design/
```

No tests live under `src/`. No Python lives at the repository root.

## The pipeline

Both compilers implement the same six stages, driven by the specs in
`src/language/`:

```text
source -> 1 Lexer -> 2 Parser -> 3 Analyzer -> 4 IR Gen -> 5 Optimizer -> 6 Emitter -> C11 or a shader
```

1. The lexer builds its keyword and operator tables from `grammar.ebnf`.
2. The parser is hand-written recursive descent and produces AST nodes
   generated from `ast.asdl`.
3. The analyzer registers declarations, then checks bodies: types, scopes,
   access, generic instances, ownership, `@realtime` and `@gpu` legality.
4. IR generation does all lowering and produces structured IR nodes.
5. The optimizer computes reachability, removes what is unreachable, and
   solves the may-throw facts that delete unneeded error checks.
6. The emitters (`C`, `MSL`, `SPIR-V`, `PTX`, `WGSL`) format IR and do no
   lowering.

`docs/compiler/architecture.md` describes each stage. The exact file
inventory of both compilers is normative in
`docs/design/compiler-structure.md` and checked by tests.

## Hard rules

1. IR generation produces structured IR nodes, never C text. Runtime helpers
   are pre-authored under `src/runtime/core/` and selected from the generated
   catalog.
2. IR generation, optimizer and emitter are the only path to output. There is
   no second code generator.
3. The grammar is the single source of keywords and operators. Neither
   compiler hardcodes a list.
4. AST types come from ASDL. Never edit a generated file; change the spec or
   the generator and run `make generate`.
5. Module boundaries follow ownership and cohesion. File size is a review
   signal, never a reason to split.
6. All tests pass. There are no accepted pre-existing failures.
7. Generated C is strict C11 with no compiler extensions.
8. Strict imports are the default. `--relaxed-imports` is the only opt-out
   and exists for compatibility.
9. Behavior belongs to the class that owns its stage or domain. No loose
   module-level behavior functions. Generated modules hold data only.
10. Both compilers change together. A feature lands in `src/compiler/python/`
    and `src/compiler/btrc/` with matching diagnostics and, for the parity
    manifest, byte-identical C.
11. Each language keeps its own spelling. btrc names what it owns in
    camelCase with PascalCase types and PascalCase file names; Python stays
    snake_case. Specs are written once in snake_case and rendered per
    language. Names that belong to C keep their C spelling.
12. When context runs low, save state and stop.

## Standard library

`src/stdlib` has eleven domains: `Core`, `System`, `Net`, `Crypto`, `GPU`,
`ML`, `UI`, `Media`, `Hardware`, `Testing` and `Interop`.
`src/stdlib/README.md` describes the layout. The rules that matter most:

- `Core/btrc.toml` lists the prelude, which strict mode imports into every
  user file. Everything else is imported explicitly.
- Each package has its own `btrc.toml` with explicit `[dependencies]`.
- Platform code lives in a platform subfolder and is selected by
  `[[package.providers]]`. Consumers never name a platform module.
- The library requires first-party code and what the target's operating
  system supplies. It links no third-party native library;
  `tests/stdlib-dependencies.toml` is the checked list.
- Native code is bound with `[[native.bindings]]`, not with raw `extern`
  declarations or `#include` in btrc source.

Style for every `.btrc` file: `.length` for size, `==` for equality, `[]` and
`{}` literals for collections, `T?`, `enum class` and `throw` for failure,
private raw pointers, `0o` for octal. `tests/corpus/c_compat/` stays C-style on
purpose. Run `btrc-format` before committing.

## Writing

Prose in this repository leads with the point and uses plain words, specific
facts and natural sentences. No filler, praise or sales language. No em or en
dashes. Keep text as short as the task allows, and never state a fact you have
not checked against the tree.

## Host capacity

One Mac carries every gate, guest and agent: Apple M1 Max, 8P+2E, 64 GiB,
macOS 27.0. Record exactly that host provenance string in manifests and bench
JSON.

| Resident load | Memory |
| --- | --- |
| `make test` (8 xdist workers) | most of the machine; nothing heavy beside it |
| `make bootstrap` | runs alone |
| Dedicated podman `linux-ci` configuration (`podman-machine-default`) | 24 GiB, 6 CPUs, 40 GB disk |
| Android emulator | about 4 GiB each |
| iOS simulator | about 2 to 3 GiB each |

The existing podman machine is shared with other projects. Reuse it as it is;
never recreate, reset or resize it. Never stop or disturb another project's
virtual machines. Agents never change system settings.

- Gates run from a clone outside Google Drive, one at a time, holding
  `~/.cache/btrc/locks/gate`. Take a lock with
  `~/.cache/btrc/tools/withlock.sh <name> <cmd>`.
- `make bootstrap` and `make test-c11` run alone. At most one agent build runs
  beside `make test`, and other agents stay read-only while a gate runs.
- Measurements need every guest stopped and a workspace under
  `~/.cache/btrc/bench.noindex/`.
- Agents clone from `~/.cache/btrc/hub.git`, never from a Drive checkout. At
  most 6 writer clones at a time.
- Check free disk space at the start of every stage and stop below 80 GB.
  Prune `build/test-btrcc` to the newest 20 fingerprints, plus any pinned by
  `BTRC_TEST_BTRCC`.

## Gates

| Gate | Covers |
| --- | --- |
| `make lint`, `make format-check` | Generated sources, the stdlib dependency rule, `ruff`, `btrc-format` |
| `make test-fast` | The edit loop: no `btrcc`, no display |
| `make test` | Unit suites, the corpus through both compilers, frozen boundaries, the bootstrap |
| `make test-c11` | Strict C11 with GCC and Clang at `-O0` and `-O2` |
| `btrcdoc check` | Doc links, doc examples and documentation coverage of the stdlib |

`make help` lists the canonical targets, which the root `Makefile` defines.
CI's shards, the per-platform release builds and the helper targets that
workflows, CI scripts and tests invoke by name are in `.github/ci/ci.mk`, which
the `Makefile` includes.

Within a checkpoint, run fast targeted checks. Run the heavy gates once at the
checkpoint boundary, and do not repeat `make bootstrap` after a green
`make test`, which already includes it. Do not claim completion until every
gate passes on the final tree.

A skipped test looks the same as a passing one. The skip gate
(`.github/ci/expected-skips/`) classifies every skip, and a skip is coverage
the run did not get.

Every hosted job gates its run. No job carries `continue-on-error`, and
`.github/ci/tiers.toml` has no report-only rows. A lane that needs a
self-hosted runner is written up as open in `docs/compiler/devex-and-ci.md`
until the runner exists.

The harness caches the self-hosted compiler under
`build/test-btrcc/<fingerprint>/`. Any change to a compiler source, a stdlib
module the compiler imports, a spec or a runtime asset rebuilds it, so batch
such edits. `BTRC_TEST_COMPILER_CACHE` shares the cache between checkouts.

Before measuring a compile or changing the compiler for speed, read
"Measuring a compile" and "Performance changes already measured and rejected"
in `docs/design/compile-performance.md`.
