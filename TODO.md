# btrc Roadmap and Next-Up Ideas (`TODO.md`)

Running backlog of major initiatives to build after the current milestone (`PLAN.md` verification and downstream repository migrations) lands. This document replaces `FORMAL-VERIFICATION.md` and collects both agreed architectural plans and additional high-leverage ideas for agent-authored, verified, high-performance systems.

---

## 1. Formal Verification Mode (`--formal`)

This initiative adds a `--formal` compiler mode (also configurable per package in `btrc.toml`) that turns `btrc` into a formally specified language subset for agent-authored and high-assurance code. When `--formal` is enabled, the compiler rejects raw pointers, unsafe constructs, unannotated side effects, and unrestricted mutable aliasing, and requires explicit ownership qualifiers (`unique`, `readonly`), effect decorators, and behavioral contracts that machine-check across Tiers 1, 2, and 3.

### Problems caused by the lack of formal languages

Mainstream programming languages (C, C++, Python, TypeScript, Go, Java, and unverified `btrc`) were built around human authoring habits and sample-based testing. That model breaks down when AI agents produce and modify large codebases:

1. Tests check examples, never all inputs. An agent can satisfy a test suite while leaving subtle boundary bugs, arithmetic overflows, race conditions, or state-machine violations untouched. Tests also share the agent's blind spots when the agent writes both the code and the tests.
2. Human code review does not scale to machine output volume. Without machine-checked specifications, reviewers have to reconstruct invariants, aliasing assumptions, and error paths in their heads on every diff.
3. Implicit side effects and pervasive aliasing defeat modular reasoning. In a standard imperative or ARC language, two references of the same class type might point to the same object, and any function call might mutate hidden state, allocate, perform I/O, or throw. An agent editing one function cannot tell what callers depend on without reading the whole call graph.
4. Specifications drift from code. Design docs, comments, and `README` guarantees go stale because the compiler never checks them against implementations.
5. Multi-module edits cause silent breakage. Changing an implementation detail in a dependency can violate an undocumented behavioral assumption in a downstream consumer even when types and signatures still match.

### Why vertical integration and a batteries-included stdlib matter

Formal verification breaks down in fragmented ecosystems at every trust boundary. In most languages, even if an application proves its own business logic, the proof stops at the first third-party package, C/C++ binding, HTTP/TLS stack, JSON parser, UI toolkit, database driver, GPU shader compiler, or build script. Every unverified dependency becomes an opaque assumption (`@trusted` hole) that can still corrupt memory, violate invariants, or diverge silently from what the caller assumed.

`btrc` avoids that trust cliff because it is both vertically integrated and batteries-included:

1. One compiler, IR, and verifier across the full stack. `btrc` owns the language grammar, type system, ownership model, structured IR, optimizer, strict-C11 emitter, GPU shader emitters (MSL, SPIR-V, PTX, WGSL), package manager, and `btrc.lock` receipts. Verification metadata, effect checking, and proof receipts flow through one pipeline from application code down to GPU kernels and system bindings instead of stopping at separate external toolchains.
2. Zero third-party native libraries in `src/stdlib/`. Because the 11 stdlib domains (`Core`, `System`, `Net`, `Crypto`, `GPU`, `ML`, `UI`, `Media`, `Hardware`, `Testing`, `Interop`) are authored in pure `btrc` first with thin OS shims only where the OS SDK requires them (`tests/stdlib-dependencies.toml`), the bulk of a real application stack (collections, parsers, TLS 1.3, crypto primitives, HTTP, storage wrappers, sandboxed scripting, UI layout, audio/image decoding, ML kernels) can carry real `--formal` specifications and `btrc.proof` receipts rather than wrapping unverified third-party C/C++ libraries.
3. Thin, auditable OS boundaries. When the entire middleware layer is first-party `btrc`, the only `@trusted` assumptions left in a binary are the minimal OS syscall and SDK shims declared in `[[native.bindings]]`. `--trusted-report` shrinks from hundreds of opaque vendor libraries down to a small, inspectable list of OS entry points.
4. Portable contracts over multi-OS providers. `btrc`'s `[[package.providers]]` architecture lets one formal interface contract govern every platform implementation (macOS, Linux, Windows, iOS, Android, Web), keeping full-stack guarantees intact across targets.
5. Compounding optimizer wins. Because the compiler controls both the standard library and the optimizer, statically proved `unique`, `readonly`, `@pure`, bounds, and non-null facts propagate across application-to-stdlib boundaries into `ArcElisionPass` and `ErrorGuardPruner`, turning full-stack formality into both stronger guarantees and faster strict C11.

### Core technical problems to solve

1. Aliasing and heap framing under ARC. `btrc` manages heap objects with ARC and cycle collection, so arbitrary objects can be aliased. To prove that mutating `a` leaves `b` unchanged (the frame problem), `--formal` needs explicit aliasing discipline (`unique` for exclusive mutable access, `readonly` for shared immutable views, and explicit `modifies` clauses) so the verifier can prove disjointness locally without global separation logic everywhere.
2. Unchecked escape hatches. Raw pointers (`T*`), pointer arithmetic, unchecked casts, inline C/native calls, and mutable globals bypass any static proof. `--formal` must forbid them outright inside verified modules and isolate every OS/FFI boundary (`[[native.bindings]]`) behind `@trusted` wrapper contracts that are assumed during proof and asserted dynamically at the runtime boundary.
3. Loops, recursion, and termination. Straight-line code translates cleanly to SMT formulas, whereas loops and recursive functions need either bounded unwinding (for bounded model checking) or explicit `invariant` and `decreases` clauses (for unbounded proofs).
4. Exact C11 semantics. `btrc` emits strict C11. The verifier must model exact fixed-width integer arithmetic, signed overflow, division by zero, shifts, nullability (`T?`), and `FixedArray<T, const int N>` bounds accurately so a proved `.btrc` function cannot trigger undefined behavior in generated C11.
5. Modular verification and proof reuse. Re-proving an entire dependency tree on every edit collapses on real repositories and breaks agent loops. Following the contract-provider-proof model (as in Truss), `btrc`'s existing `[[package.providers]]` and interfaces should carry contracts and content-addressed `btrc.proof` receipts pinned in `btrc.lock`, so callers verify only against the contract.
6. Actionable solver diagnostics for agents. Raw SMT failures or `unknown` results cause agents to spin. Every failed proof obligation must emit a structured JSON report naming the `.btrc` span, the failed clause, and a concrete counterexample assignment (or minimal reproducing test case).
7. Dual-compiler parity and zero runtime bloat. `btrc` enforces 100% parity between `src/compiler/python/` and `src/compiler/btrc/` and links zero third-party native libraries into `src/stdlib/`. Keeping syntax, typechecking, and IR metadata small in both compilers while placing SMT/BMC orchestration in one standalone DevEx tool (`src/devex/verify/`) preserves both rules.

### How `--formal` works: frontend vs backend

#### Frontend: what is required, forbidden, and guaranteed

| Category | Rules enforced in `--formal` mode | What the author or agent gets |
| --- | --- | --- |
| Mandatory decorators | Every function, method, class, and interface carries an explicit domain/effect decorator: `@pure`, `@verified` (with explicit effect list such as `@effects(alloc)` or `@effects(io)`), or `@trusted` (permitted only on FFI/native boundary wrappers and audited in manifests). | No hidden I/O, allocation, global mutation, or throwing behavior; exact effect boundaries visible on every signature. |
| Ownership and aliasing qualifiers | Mutable reference parameters and fields require `unique` (single exclusive mutable owner/borrow, linearly tracked) or `readonly` (deeply immutable shared view). Unrestricted mutable shared aliases are rejected in `--formal` code. | Local reasoning about mutation; compile-time proof that two `unique` references or a `unique` and `readonly` reference cannot alias. |
| Hard safety bans | Forbids raw pointers (`T*`), address-of (`&`), pointer arithmetic, unchecked casts, `goto`, uninitialized storage, mutable package globals, and direct `extern`/unwrapped native calls. | Elimination of raw memory corruption and untracked aliasing inside verified modules. |
| Behavioral contracts and refinements | Functions declare `requires(...)`, `ensures(...)`, `modifies(...)`, and `decreases(...)`. Types and parameters support refinement predicates (`int where x > 0`, `int where 0 <= i && i < buf.length`). Classes and interfaces declare `invariant(...)`. Loops require `invariant(...)` when proving unbounded properties. | Executable, compiler-checked specifications directly on interfaces, structs, and functions; LSP and `btrcdoc` surface contracts as first-class documentation. |
| Provider contracts | Every `[[package.providers]]` implementation must satisfy the behavioral contract of the interface it implements, and every `[[native.bindings]]` symbol must enter through a `@trusted` adapter with explicit preconditions and postconditions. | Swappable OS/algorithm providers (macOS, Linux, Windows, iOS, Android, Web) verified against one portable behavioral contract. |
| State-machine specs | Optional `spec` blocks declare abstract state, transitions, and temporal/safety invariants for stateful modules and concurrent protocols. | Design-level verification and automatic conformance test generation before implementation details drift. |

Example of a `--formal` module:

```btrc
@verified
interface IAccountLedger {
	invariant(self.totalBalance >= 0L);

	@pure
	long balanceOf(readonly AccountId id)
		ensures(result >= 0L);

	@verified @effects(none)
	void transfer(unique Account from, unique Account to, long amount where amount > 0L)
		requires(from.balance >= amount)
		modifies(from.balance, to.balance)
		ensures(from.balance == old(from.balance) - amount)
		ensures(to.balance == old(to.balance) + amount)
		ensures(from.balance + to.balance == old(from.balance) + old(to.balance));
}
```

#### Backend: what runs under the hood

| Backend layer | What `--formal` enables | Output / artifact |
| --- | --- | --- |
| Stage 3 Analyzer (both compilers) | Enforces decorator completeness, safety bans, `unique`/`readonly` linearity and aliasing rules, refinement well-formedness, effect subset checks (extending `@realtime`, `@gpu`, and `intrinsic_effects.toml`), and contract typechecking. | Exact syntax/type/ownership diagnostics before any solver runs. |
| Stage 4 Structured IR (both compilers) | Attaches structured contract nodes (`IRRequires`, `IREnsures`, `IRInvariant`, `IRModifies`, `IRDecreases`, `IRRefinement`), ownership flags (`unique`, `readonly`), and source span tables directly onto IR functions, types, and blocks. | Canonical serialized IR + contract bundle (`*.btrc-ir.json`) for external verification tools. |
| Stage 5 Optimizer (both compilers) | Uses proven `unique`, `readonly`, `@pure`, and refinement facts to discharge null/bounds/overflow checks, strengthen `ErrorEffectAnalysis`, and allow aggressive stack promotion and non-atomic/elided ARC where uniqueness is statically proved. | Smaller, faster strict C11 with fewer runtime guards and fewer atomic ARC operations. |
| Tier 1 backend: Runtime checks and falsification | Lowers `requires`/`ensures`/`invariant` into runtime boundary assertions (mandatory at `@trusted` and unverified-to-`--formal` call boundaries; selectable in debug/test builds) and emits property-based / fuzzing harnesses for `Library.Testing`. | Immediate executable falsification with minimal failing inputs. |
| Tier 2 backend: C11 BMC (`btrc verify --bmc`) | Emits strict C11 annotated with `__CPROVER_assume` / `__CPROVER_assert` (and `#line` source maps) and drives CBMC or ESBMC against generated C11 for bounded checks of overflow, divide-by-zero, bounds, null derefs, and contracts. | Push-button bounded proof or concrete `.btrc`-mapped counterexample trace in JSON. |
| Tier 2 + 3 backend: Deductive SMT (`btrc verify --prove`) | Translates Stage 4 IR (SSA + path conditions + `unique`/`readonly` disjointness axioms + `modifies` framing + loop invariants + bitvector arithmetic) into SMT-LIB2 and queries Z3 or CVC5 per function, isolated by callee contracts. | Unbounded proof per function, or concrete solver model (`(get-model)`) mapped to `.btrc` variables in JSON. |
| Modular proof receipts (`btrc.proof`) | Records verified obligation hashes (contract hash, provider IR hash, solver/tool version, `@trusted` boundary ledger) into `btrc.proof` and verifies receipts against `btrc.lock` during downstream builds. | Modular build-time verification without re-solving unchanged dependencies; complete audit list of every `@trusted` assumption in the final binary. |
| State-machine simulation (`spec`) | Executes `spec` transitions in `Library.Scripting` (sandboxed, bounded) or translates them to a bounded model checker, then replays generated traces against the real implementation. | Verified protocol invariants and deterministic regression tests. |

### Implementation stages

All syntax, AST, and IR extensions follow `AGENTS.md` Hard Rules 3, 4, 9, and 10: define specs once in `src/language/`, generate AST/tables with `make generate`, implement frontend/IR/optimizer changes symmetrically in `src/compiler/python/` and `src/compiler/btrc/`, and keep solver orchestration in a standalone DevEx tool under `src/devex/verify/`.

- [ ] **Stage 1: Specs, `--formal` gate, and ownership/safety rules**
  - Add grammar productions (`src/language/grammar.ebnf`) and AST nodes (`src/language/ast.asdl`) for `unique`, `readonly`, `where`, `requires`, `ensures`, `invariant`, `modifies`, `decreases`, `old`, `result`, `spec`, `@verified`, `@pure`, `@effects(...)`, and `@trusted`; regenerate via `make generate`.
  - Extend `src/language/intrinsic_effects.toml` with formal effect categories (`pure`, `alloc`, `io`, `concurrency`, `native`, `throws`).
  - Add `--formal`, `--emit-formal-ir <path>`, `--formal-runtime-checks` to both CLI drivers and `formal = true` / `[formal]` policy settings to `btrc.toml`.
  - Implement symmetric Stage 3 formal checking passes in `src/compiler/python/analyzer/` and `src/compiler/btrc/analyzer/`.
- [ ] **Stage 2: Structured IR contracts, Tier 1 runtime boundaries, and falsification**
  - Preserve contracts, refinements, `unique`/`readonly` qualifiers, and source spans in Stage 4 IR; emit mandatory boundary wrappers between unverified/`@trusted` code and `--formal` code; emit canonical `--emit-formal-ir` JSON with 100% parity.
  - Generate deterministic property-based / shrinkable fuzz test harnesses from `requires`/`where`/`ensures` inside `src/devex/verify/` + `Library.Testing`.
- [ ] **Stage 3: Tier 2 C11 bounded model checking (`btrc verify --bmc`)**
  - Add strict-C11 verification emitter mode (`__CPROVER_assume`/`__CPROVER_assert` + `#line` maps) and lightweight stub models for verified runtime primitives.
  - Build CBMC/ESBMC orchestration in `src/devex/verify/` emitting `btrc.verify/1` JSON diagnostics with `.btrc`-mapped counterexamples.
- [ ] **Stage 4: Tier 2 + 3 deductive SMT verification and heap framing (`btrc verify --prove`)**
  - Build SSA VC generator from `--emit-formal-ir` into SMT-LIB2 with C11 bitvector arithmetic, `unique` disjointness axioms, `modifies` framing, loop invariants, termination `decreases`, and refinement subtyping.
  - Integrate Z3/CVC5 with deterministic seeds, per-obligation content-addressed caching, and `(get-model)` counterexample mapping to `.btrc` variables.
- [ ] **Stage 5: Modular `btrc.proof` receipts, provider conformance, `spec` blocks, and optimizer feedback**
  - Emit content-addressed `btrc.proof` receipts pinned in `btrc.lock` plus `--trusted-report` boundary auditing.
  - Lower `spec` blocks into bounded simulators runnable in `Library.Scripting` and conformance trace drivers in `Library.Testing`.
  - Feed proved `unique`, `readonly`, non-null, and range facts back into Stage 5 (`ArcElisionPass`, `ErrorGuardPruner`) and surface contracts/proofs in `btrc-lsp` and `btrcdoc`.

### Open design decisions for `--formal`

1. Linear `unique` ergonomics vs ARC interop: decide whether `unique T` can be explicitly converted to shared `readonly T` (freeze) and back to ordinary ARC `T` at unverified boundaries, or stays strictly separated by conversion intrinsics.
2. Default arithmetic semantics in `--formal`: treat signed/unsigned overflow as a proof obligation to forbid by default, with explicit `wrappingAdd`/`saturatingAdd` methods for intentional wraparound.
3. Minimum required proof level under `--formal`: decide whether `--formal` alone checks frontend rules + contracts + Tier 1 boundary checks (leaving `--prove` / `--bmc` to `btrc verify`), or whether `btrc build --formal` also requires valid `btrc.proof` receipts at compile time.
4. Stdlib rollout scope: mark pure core packages (`Core.Collections`, `Core.Data`, `Crypto`, `Scripting`, `GPU` math/kernels) as `--formal` first, then attach portable contracts to multi-OS provider packages (`System.FileSystem`, `Net.TLS`, `Net.HTTP`, `UI.Native`).

---

## 2. Unified Quality, Benchmarking, and Visualization Suite (`btrc quality` / `btrc bench`)

Unify **Correctness**, **Formal Verification**, and **Performance vs SOTA** around one shared 8-domain layout, one versioned artifact ledger, one agent-queryable CLI, and one interactive visualization suite so humans and agents can hill-climb across all three axes in one place without silently trading correctness for speed or speed for memory regressions.

### Shared 8-domain taxonomy

Every test suite, formal check, and benchmark maps to one of eight domains:

| Domain | Correctness (binary PASS/FAIL gate) | Formality (coverage & proofs) | Speed (normalized vs SOTA & HW roofline; 100 = SOTA parity) |
| --- | --- | --- | --- |
| 1. Compile & Toolchain | Dual-compiler parity, bootstrap, frozen boundaries, `lint`/`docs` | `--formal` frontend parity, valid `btrc.proof` receipts | Cold/warm incremental compile ms, lines/sec, compiler peak RSS |
| 2. Core Language & Runtime | Corpus, strict C11 GCC+Clang `-O0`/`-O2`, error-return parity | `@pure`/`@verified` contracts proved via BMC + SMT | Core runtime ratio vs C11 `-O2` & Rust, IPC, branch/cache misses |
| 3. Memory & ARC | ASan/UBSan, cycle-collector stress, ARC elision soundness | `unique`/`readonly` aliasing proofs, 0 raw pointers in formal code | Peak physical RAM (`phys_footprint`/`VmHWM`), bytes/op, binary size, max ARC pause, soak RSS slope |
| 4. Systems & I/O | POSIX/Win/Android/iOS/Web stdlib, TLS/HTTP/FUSE/USB/BT suites | `@trusted` boundary count, provider contract conformance | 4 KiB random & 1 MiB sequential I/O GB/s, syscalls/op, JSON/TOML vs `yyjson`, TLS/HTTP vs `curl`/OpenSSL |
| 5. GPU Compute & Shaders | SPIR-V/MSL/PTX/WGSL validation, CPU/GPU parity, stage chains | Bounds/kernel invariants, verified uniform/buffer layouts | Fused `@gpu(stage)` ms vs unfused & native C++, % hardware DRAM BW & TFLOPS |
| 6. ML Inference & Training | Autodiff gradients, BLAS & numerical parity across backends | Shape/precision contracts, numerical stability bounds | LLM prefill TTFT (tok/s), decode tok/s, p99 inter-token latency, training step ms vs `llama.cpp`, MLX, PyTorch `torch.compile`, peak VRAM |
| 7. 3D Graphics & Presentation | Vulkan/Metal swapchain, subpass & presentation conformance | Frame-graph and resource-state invariants | Avg FPS, **1% & 0.1% low FPS**, worst frame spike, GPU busy %, CPU encode ms, draw calls/sec vs native Metal/Vulkan |
| 8. Native UI & Apps | Cross-OS UI conformance, E40 qualification, `photo-editor`/`SVM`/`nixos` e2e | `spec` state-machine traces, input/layout invariants | 120 Hz / 90 Hz compositor-timestamped **1% & 0.1% low FPS** (`MTLDrawable.presentedTime`, `wp_presentation_feedback`), missed vsyncs, input-to-present p99, RSS soak vs AppKit/Wayland |

### Two non-negotiable architectural rules

1. **Keep correctness binary.** Speed and formality are continuous hill-climbing curves; correctness stays a strict PASS/FAIL gate per domain (zero failures, zero unexpected skips, zero parity diffs, zero ASan/UBSan findings). A speed result only qualifies on the leaderboard when the commit's correctness gate is green.
2. **Share inputs and oracles, separate execution modes.** Reuse fixtures across correctness and benchmarking (`CompileAppScale`, `MiniTransformerTraining`, `RunArc`, Wayland/Metal surface harnesses), while keeping execution isolated: correctness runs parallel with sanitizers, debug checks, and strict skip-gates; benchmarks run serially on a quiet locked host at `-O2` without sanitizers and with hardware counters attached.

### Benchmark series and automated cadence

- [ ] **Migrate existing tests into the 8-domain quality ledger:** tag every test module/corpus family with its vertical domain and emit `correctness.json` alongside JUnit/skip-gate reports with per-host coverage (`macOS`, `FRACTAL-NORTH`, `STEAM-DECK-OLED`, `Windows`, `iOS`, `Android`, `Web`) and explicit gap tracking for every domain.
- [ ] **Series A (`core-gate`, ~2 to 3 min, every PR/commit):** `btrcc` cold/warm compile & peak RSS, C11-paired runtime tax (`RunArc`, `RunArcElision`, `RunCollections`, `RunStrings`, `RunDispatch`, `RunExceptions`), and fast systems checks (`RunFileIO`, `RunJsonParse`, `RunTomlParse`). Hard CI regression gate.
- [ ] **Series B (`systems-soak`, ~10 to 15 min, nightly on macOS + Linux):** full POSIX I/O matrix (4K random, 1M stream, `mmap`, 100k tree walk), `Net.TLS` + `Net.HTTP` loopback, `Library.Scripting` VM vs Lua/Python, and a 5-minute allocation/cycle-collector soak checking RSS drift and max pause.
- [ ] **Series C (`gpu-ml-hardware`, ~15 to 20 min, nightly on M1 Max, `FRACTAL-NORTH` RTX 4090, `STEAM-DECK-OLED`):** `@gpu(stage)` multi-pass image fusion vs native shaders, BLAS GEMM roofline sweeps, 7B to 8B LLM inference (prefill + decode on 4090 & M1 Max; 1B to 3B on Steam Deck) vs `llama.cpp`/MLX, and MiniTransformer + LoRA training vs PyTorch `torch.compile`/MLX.
- [ ] **Series D (`graphics-ui-apps`, ~15 to 20 min, nightly / milestone on real displays):** instanced 3D PBR scene (Metal/Vulkan/RADV), 100k-row virtualized scroll + high-res canvas pan/zoom + resize storm at 120 Hz / 90 Hz using compositor presentation timestamps, plus end-to-end app probes (`photo-editor` batch develop & pan, `SVM` guest frame pacing, `btrcc` bootstrap).
- [ ] **Standardized 5-step runner + 4 telemetry layers:** host preflight & lock (`~/.cache/btrc/locks/bench`, thermal/load check, `oled-black` pause/restore trap) -> build & mandatory output-hash/numerical verification -> separate cold-start vs warmed steady-state capture -> hardware telemetry (`perf stat`, cgroup `memory.peak`/`VmHWM`, CUPTI/Nsight, DRM `fdinfo`, `phys_footprint`, Metal GPU timestamps, `btrcc --profile-phases`, ARC pause histograms) -> immutable versioned artifact write.
- [ ] **Structured ledger and agent CLI (`quality-runs/<date>-<sha>-<host>/`):**
  - `summary.json`, `correctness.json`, `formal.json`, `metrics.jsonl`, `timelines/<workload>.json` (Gantt spans), and on-regression `profiles/<workload>.{folded,c}`.
  - Agent/human CLI: `btrc quality status --json`, `btrc quality diff <revA> <revB> --json`, `btrc quality top-gaps --json`, `btrc quality explain <workload>`, and `btrc bench bisect`.
- [ ] **Interactive visualization suite (`btrc quality report`):** self-contained static dashboard generated from the run store with four drill-down views:
  1. 8-axis radar ("spider") chart overlaying current commit, previous milestone, and `100` SOTA ring per host, with hard PASS/FAIL correctness badges and formality % per axis.
  2. Gantt / waterfall breakdown per workload (compile stages, UI/3D frame stages, LLM prefill/decode stages).
  3. Per-frame / per-token latency & memory traces (`p50`/`p99`/`1% low`/`0.1% low`, CDF, RSS/VRAM curves, ARC drain & shader-compile spike markers).
  4. Commit history sparklines and side-by-side `btrc` vs SOTA hardware-counter diff inspector linking directly to collapsed flamegraphs and emitted C11 hot loops.

---

## 3. Previously Flagged Repo Gaps and Deferred Infrastructure

Items already identified in repository metadata and verification runs that belong in the post-milestone queue:

- [ ] **Retire or cleanly isolate `WebKitGTK` (`tests/stdlib-dependencies.toml`):** `WebKitGTK` (used by optional Linux `src/stdlib/UI/Native/WebView`) is the sole remaining entry listed as awaiting removal in `tests/stdlib-dependencies.toml`. Decide whether to keep it permanently optional outside the core stdlib closure or replace Linux embedded web rendering cleanly.
- [ ] **Self-hosted hardware CI runners (`docs/compiler/devex-and-ci.md`):** wire `FRACTAL-NORTH` (RTX 4090 CUDA/Vulkan/Wayland/KVM), `STEAM-DECK-OLED` (AMD RADV/Wayland), Apple Silicon Mac (Metal/E40/iOS simulator), Android emulator, and Windows ARM64 MSVC into automated non-PR nightly/merge-queue lanes so the remaining `covered_by: []` skips in `.github/ci/expected-skips/` become actively gated.
- [ ] **Real `emcc` + headless Chromium WebGPU CI lane for `web-wasm32`:** pin Emscripten in `nix develop .#platforms` (removing the `target-abi-emscripten-bound` skip on platforms-enabled hosts) and add automated browser execution tests covering `wasm32-web` DOM UI and WebGPU/WGSL shaders end to end.
- [ ] **Compiler cold-start speedups (`r-snapshot` bottleneck):** today `BenchHello` spends ~109 ms out of ~247 ms inside `r-snapshot`. Binary/memory-mapped stdlib metadata snapshots and cached pre-parsed prelude graphs can cut single-file compile times by 2x to 4x for interactive edit loops and LSP responsiveness.
- [ ] **First-party LLM inference kernels in `Library.ML` + `Library.GPU`:** add paged KV-cache, fused FlashAttention via `@gpu(stage)`, and INT4/INT8 quantized GEMV/GEMM kernels so `btrc` can compete head-to-head with `llama.cpp` and MLX on M1 Max and RTX 4090.

---

## 4. Potential Future Investigations

Exploratory ideas worth investigating once Sections 1 through 3 are underway; none are committed scope yet, and each compounds directly with `--formal`, `btrc quality`, and `btrc`'s vertically integrated stack:

- [ ] **Deterministic simulation testing (`--sim-seed=<N>`):** because `Library.System`, `Library.Net`, `Library.UI`, and `Library.Hardware` already route OS interaction through `[[package.providers]]`, adding a deterministic virtual provider (virtual clock, virtual filesystem with fault injection, virtual packet-dropping/reordering network, deterministic task scheduler) unlocks FoundationDB/Antithesis-style simulation testing across `Daemon`, `FUSE`, `Net.TLS`, `Net.HTTP`, `UI`, and `SVM`. Any failure reproduces bit-for-bit from one 64-bit seed.
- [ ] **Scoped `arena` / region allocators for `@realtime` and frame loops:** combine opt-in scoped bump arenas with `@realtime` and `unique` so audio callbacks, 120 Hz UI layout/render passes, and 3D frame loops allocate temporary objects at O(1) cost with zero ARC traffic and zero cycle-collector pause risk.
- [ ] **Unified machine-readable diagnostics (`--diagnostics-format=json`):** extend structured JSON output beyond `--formal` to every compiler error, warning, fix-it hint, runtime exception trace, and ARC cycle-leak graph (reporting the exact object cycle path in JSON) so AI agents fix compiler and memory bugs in one iteration without scraping text.
- [ ] **Automated Profile-Guided Optimization (`btrc build --pgo`) and ThinLTO:** use `btrc bench` workloads to drive automated Clang/GCC PGO and ThinLTO builds for `btrcc` itself and downstream apps (`photo-editor`, `SVM`, `semu`, `btrsmith`).
- [ ] **Cross-target formal equivalence between CPU and GPU kernels:** extend `--formal` so `@gpu(compute)` and `@gpu(stage)` kernels can be checked against pure-CPU reference implementations for bounds safety, race-free `SharedMemory` indexing, and bounded numerical error across Metal, SPIR-V, PTX, and WGSL.
- [ ] **First-party reproducible release and upgrade tooling (`btrc upgrade --check`):** combine `btrc.lock`, `btrc.proof`, and `src.devex.migrate` into a one-command downstream upgrade workflow that applies codemods, verifies lockfiles and proof receipts, and runs smoke checks across dependent repositories.
- [ ] **Interactive ARC & GPU debugger (`src/devex/debug/`):** build on existing LLDB/DWARF integration to inspect live ARC retain-count histories, cycle-collector roots, and GPU buffer/shader state directly from VS Code and CLI.
