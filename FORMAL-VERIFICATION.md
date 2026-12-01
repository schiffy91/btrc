# Formal verification mode in btrc

This document outlines a `--formal` compiler mode (also configurable per package in `btrc.toml`) that turns `btrc` into a formally specified language subset for agent-authored and high-assurance code. When `--formal` is enabled, the compiler rejects raw pointers, unsafe constructs, unannotated side effects, and unrestricted mutable aliasing, and requires explicit ownership qualifiers (`unique`, `readonly`), effect decorators, and behavioral contracts that machine-check across Tiers 1, 2, and 3.

## Problems caused by the lack of formal languages

Mainstream programming languages (C, C++, Python, TypeScript, Go, Java, and unverified `btrc`) were built around human authoring habits and sample-based testing. That model breaks down when AI agents produce and modify large codebases:

1. Tests check examples, never all inputs. An agent can satisfy a test suite while leaving subtle boundary bugs, arithmetic overflows, race conditions, or state-machine violations untouched. Tests also share the agent's blind spots when the agent writes both the code and the tests.
2. Human code review does not scale to machine output volume. Without machine-checked specifications, reviewers have to reconstruct invariants, aliasing assumptions, and error paths in their heads on every diff.
3. Implicit side effects and pervasive aliasing defeat modular reasoning. In a standard imperative or ARC language, two references of the same class type might point to the same object, and any function call might mutate hidden state, allocate, perform I/O, or throw. An agent editing one function cannot tell what callers depend on without reading the whole call graph.
4. Specifications drift from code. Design docs, comments, and `README` guarantees go stale because the compiler never checks them against implementations.
5. Multi-module edits cause silent breakage. Changing an implementation detail in a dependency can violate an undocumented behavioral assumption in a downstream consumer even when types and signatures still match.

## Why vertical integration and a batteries-included stdlib matter

Formal verification breaks down in fragmented ecosystems at every trust boundary. In most languages, even if an application proves its own business logic, the proof stops at the first third-party package, C/C++ binding, HTTP/TLS stack, JSON parser, UI toolkit, database driver, GPU shader compiler, or build script. Every unverified dependency becomes an opaque assumption (`@trusted` hole) that can still corrupt memory, violate invariants, or diverge silently from what the caller assumed.

`btrc` avoids that trust cliff because it is both vertically integrated and batteries-included:

1. One compiler, IR, and verifier across the full stack. `btrc` owns the language grammar, type system, ownership model, structured IR, optimizer, strict-C11 emitter, GPU shader emitters (MSL, SPIR-V, PTX, WGSL), package manager, and `btrc.lock` receipts. Verification metadata, effect checking, and proof receipts flow through one pipeline from application code down to GPU kernels and system bindings instead of stopping at separate external toolchains.
2. Zero third-party native libraries in `src/stdlib/`. Because the 11 stdlib domains (`Core`, `System`, `Net`, `Crypto`, `GPU`, `ML`, `UI`, `Media`, `Hardware`, `Testing`, `Interop`) are authored in pure `btrc` first with thin OS shims only where the OS SDK requires them (`tests/stdlib-dependencies.toml`), the bulk of a real application stack (collections, parsers, TLS 1.3, crypto primitives, HTTP, SQLite/storage wrappers, sandboxed scripting, UI layout, audio/image decoding, ML kernels) can carry real `--formal` specifications and `btrc.proof` receipts rather than wrapping unverified third-party C/C++ libraries.
3. Thin, auditable OS boundaries. When the entire middleware layer is first-party `btrc`, the only `@trusted` assumptions left in a binary are the minimal OS syscall and SDK shims declared in `[[native.bindings]]`. `--trusted-report` shrinks from hundreds of opaque vendor libraries down to a small, inspectable list of OS entry points.
4. Portable contracts over multi-OS providers. `btrc`'s `[[package.providers]]` architecture lets one formal interface contract govern every platform implementation (macOS, Linux, Windows, iOS, Android, Web), keeping full-stack guarantees intact across targets.
5. Compounding optimizer wins. Because the compiler controls both the standard library and the optimizer, statically proved `unique`, `readonly`, `@pure`, bounds, and non-null facts propagate across application-to-stdlib boundaries into `ArcElisionPass` and `ErrorGuardPruner`, turning full-stack formality into both stronger guarantees and faster strict C11.

## Core problems to solve

Extending `btrc` from a memory-safe, strict-C11 compiled language to a formally verifiable one requires solving seven concrete technical problems:

1. Aliasing and heap framing under ARC. `btrc` manages heap objects with ARC and cycle collection, so arbitrary objects can be aliased. To prove that mutating `a` leaves `b` unchanged (the frame problem), `--formal` needs explicit aliasing discipline (`unique` for exclusive mutable access, `readonly` for shared immutable views, and explicit `modifies` clauses) so the verifier can prove disjointness locally without global separation logic everywhere.
2. Unchecked escape hatches. Raw pointers (`T*`), pointer arithmetic, unchecked casts, inline C/native calls, and mutable globals bypass any static proof. `--formal` must forbid them outright inside verified modules and isolate every OS/FFI boundary (`[[native.bindings]]`) behind `@trusted` wrapper contracts that are assumed during proof and asserted dynamically at the runtime boundary.
3. Loops, recursion, and termination. Straight-line code translates cleanly to SMT formulas, whereas loops and recursive functions need either bounded unwinding (for bounded model checking) or explicit `invariant` and `decreases` clauses (for unbounded proofs).
4. Exact C11 semantics. `btrc` emits strict C11. The verifier must model exact fixed-width integer arithmetic, signed overflow, division by zero, shifts, nullability (`T?`), and `FixedArray<T, const int N>` bounds accurately so a proved `.btrc` function cannot trigger undefined behavior in generated C11.
5. Modular verification and proof reuse. Re-proving an entire dependency tree on every edit collapses on real repositories and breaks agent loops. Following the contract-provider-proof model (as in Truss), `btrc`'s existing `[[package.providers]]` and interfaces should carry contracts and content-addressed `btrc.proof` receipts pinned in `btrc.lock`, so callers verify only against the contract.
6. Actionable solver diagnostics for agents. Raw SMT failures or `unknown` results cause agents to spin. Every failed proof obligation must emit a structured JSON report naming the `.btrc` span, the failed clause, and a concrete counterexample assignment (or minimal reproducing test case).
7. Dual-compiler parity and zero runtime bloat. `btrc` enforces 100% parity between `src/compiler/python/` and `src/compiler/btrc/` and links zero third-party native libraries into `src/stdlib/`. Keeping syntax, typechecking, and IR metadata small in both compilers while placing SMT/BMC orchestration in one standalone DevEx tool (`btrc-verify`) preserves both rules.

## How `--formal` works: frontend vs backend

Enabling `--formal` (or `formal = true` in `btrc.toml`) changes both what the compiler accepts at the source level (frontend) and what analyses, proof artifacts, and codegen paths run underneath (backend).

### Frontend: what is required, forbidden, and guaranteed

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

### Backend: what runs under the hood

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

## Implementation plan in btrc

All syntax, AST, and IR extensions follow `AGENTS.md` Hard Rules 3, 4, 9, and 10: define specs once in `src/language/`, generate AST/tables with `make generate`, implement frontend/IR/optimizer changes symmetrically in `src/compiler/python/` and `src/compiler/btrc/`, and keep solver orchestration in a standalone DevEx tool under `src/devex/verify/`.

### Stage 1: Specs, `--formal` gate, and ownership/safety rules

1. Specs (`src/language/`):
   - Add keywords and grammar productions in `grammar.ebnf` for `unique`, `readonly`, `where`, `requires`, `ensures`, `invariant`, `modifies`, `decreases`, `old`, `result`, and `spec`, plus decorators `@verified`, `@pure`, `@effects(...)`, `@trusted`.
   - Add structured AST nodes in `ast.asdl` and regenerate both compilers' ASTs via `make generate`.
   - Extend `intrinsic_effects.toml` with formal effect categories (`pure`, `alloc`, `io`, `concurrency`, `native`, `throws`) building on the existing `@realtime` effect table.
2. CLI and manifest:
   - Add `--formal` (and `--formal-emit-ir <path>`, `--formal-runtime-checks`) to both `src/compiler/python/` and `src/compiler/btrc/` CLI drivers.
   - Add `formal = true` and `[formal]` policy settings (such as `allow_trusted = [...]`) to `btrc.toml` (`src/language/package-manifest.md`).
3. Stage 3 Analyzer (`analyzer/` in both compilers):
   - Add a dedicated formal verifier pass (mirroring `Realtime.btrc` / `realtime.py` and `gpu.py`):
     - Require explicit decorators on every declaration when `--formal` is active.
     - Reject raw pointers, pointer arithmetic, unsafe casts, `goto`, mutable globals, and unwrapped native calls.
     - Implement `unique` move/exclusive-borrow checking and deep `readonly` immutability checking so mutable aliasing is ruled out statically.
     - Typecheck `requires`, `ensures`, `invariant`, `modifies`, `decreases`, `where` refinements, `old(...)`, and `result` (restricting contract expressions to `@pure` expressions).

### Stage 2: Structured IR contracts, Tier 1 runtime boundaries, and falsification

1. Stage 4 IR (`ir/lowering/` in both compilers):
   - Preserve contracts, refinements, `unique`/`readonly` qualifiers, and exact source spans on structured IR nodes.
   - Emit mandatory runtime precondition/postcondition wrappers on every boundary crossing from unverified or `@trusted` code into `--formal` code.
   - Add a canonical JSON IR + contract serializer (`--emit-formal-ir`) with 100% parity between Python and `btrcc`.
2. Tier 1 falsification (`src/devex/verify/` + `Library.Testing`):
   - Generate deterministic property-based / shrinkable fuzz test harnesses from `requires`, `where`, and `ensures` clauses so agents can immediately falsify broken implementations even before invoking a solver.

### Stage 3: Tier 2 C11 bounded model checking (`btrc verify --bmc`)

1. Verification C11 emission (`backend/` in both compilers):
   - Add a strict-C11 verification emitter mode that lowers `requires`/`where` to assumptions (`__CPROVER_assume`), `ensures`/`invariant`/bounds/overflow/null checks to assertions (`__CPROVER_assert`), and emits `#line` span mappings back to `.btrc`.
   - Provide lightweight stub models for verified runtime primitives (fixed-width arithmetic, `FixedArray`, non-aliasing `unique` objects) so BMC does not blow up inside general cycle-collector internals.
2. Driver (`src/devex/verify/`):
   - Spawn CBMC or ESBMC per function or harness, parse counterexample traces, map variable values and line numbers back to `.btrc`, and return a stable JSON diagnostic schema (`btrc.verify/1`).

### Stage 4: Tier 2 + 3 deductive SMT verification and heap framing (`btrc verify --prove`)

1. VC generator (`src/devex/verify/`):
   - Consume canonical Stage 4 IR (`--emit-formal-ir`), convert each function to SSA form, and generate per-obligation verification conditions in SMT-LIB2 (fixed-width bitvectors for C11 integers, arrays/select-store maps for `FixedArray` and heap fields).
   - Encode `unique` disjointness axioms and `modifies` frame axioms: any `unique` reference is distinct from every other live reference in scope, and any callee mutates only the locations named in its `modifies` clause, keeping proofs modular across function calls.
   - Verify loop `invariant` preservation, `decreases` termination measures, class/interface `invariant` preservation across public methods, and refinement subtyping at every assignment and call site.
2. Solver integration and caching:
   - Run Z3 or CVC5 per obligation with deterministic seeds and configurable per-obligation timeouts.
   - Cache results by `(obligation_ir_hash, callee_contract_hashes, solver_version)` so editing one function body re-verifies only that function while callers stay cached.
   - Parse `(get-model)` on `sat` counterexamples into concrete `.btrc` variable assignments in `btrc.verify/1` JSON output.

### Stage 5: Modular `btrc.proof` receipts, provider conformance, and `spec` blocks

1. Contract-provider proof receipts (Truss model):
   - Generate a content-addressed `btrc.proof` manifest for each verified package listing every contract hash, provider hash, proved obligation digest, verifier version, and every `@trusted` native boundary in its transitive closure.
   - Pin proof digests in `btrc.lock` and check receipts during builds so downstream packages trust a provider's contract without re-proving its body.
   - Add a `--trusted-report` command that prints every `@trusted` native binding and unverified boundary a binary depends on.
2. Executable state-machine specs:
   - Lower `spec` blocks into bounded state-space simulators runnable inside `Library.Scripting`'s deterministic sandboxed VM and into conformance trace drivers in `Library.Testing` for stateful packages (`Daemon`, `FUSE`, `UI`, `Net`, `Scripting`).
3. Optimizer and DevEx integration:
   - Feed statically verified `unique`, `readonly`, non-null, and range facts back into Stage 5 (`ArcElisionPass` and bounds/error-guard pruning) so formal mode produces both stronger guarantees and faster strict C11.
   - Surface contracts, proof status, counterexamples, and `@trusted` boundaries in `btrc-lsp` and `btrcdoc`.

## Open design decisions

1. Linear `unique` ergonomics vs ARC interop: decide whether `unique T` can be explicitly converted to shared `readonly T` (freeze) and back to ordinary ARC `T` at unverified boundaries, or stays strictly separated by conversion intrinsics.
2. Default arithmetic semantics in `--formal`: treat signed/unsigned overflow as a proof obligation to forbid by default, with explicit `wrappingAdd`/`saturatingAdd` methods for intentional wraparound.
3. Minimum required proof level under `--formal`: decide whether `--formal` alone checks frontend rules + contracts + Tier 1 boundary checks (leaving `--prove` / `--bmc` to `btrc verify`), or whether `btrc build --formal` also requires valid `btrc.proof` receipts at compile time.
4. Stdlib rollout scope: start by marking pure core packages (`Core.Collections`, `Core.Data`, `Crypto`, `Scripting`, `GPU` math/kernels) as `--formal` first, then attach portable contracts to multi-OS provider packages (`System.FileSystem`, `Net.TLS`, `Net.HTTP`, `UI.Native`).
