# btrc Master Integration Plan

Single source of truth for completing, verifying, and landing `btrc`. This document is kept in sync between `PLAN.md` at the repository root and `~/.cache/btrc/handoff/MASTER-INTEGRATION.md`, with session decisions recorded in `~/.cache/btrc/handoff/2026-11-27-antigravity/STATE.md`. Downstream projects are out of scope; downstream feature requests for `btrc` itself are tracked here.

**Last updated:** 2026-11-30 by Perplexity Computer.
**Persistent repository state (`~/Projects/btrc-master`, branch `main`):**
- Merged cleanly through Slice N1 (`365927038`) and Slice N2 (`4fd8654f5`), plus this `PLAN.md` commit.
- **Nothing has been pushed yet:** GitHub `main` is `3c339b4c2` and local hub `~/.cache/btrc/hub.git` `main` is `dd65c307e` (both ancestors of local `main`).
- **Free disk on `/`:** 297 GB (>= 80 GB target).

---

## How we work (owner's rules)

1. **Write and implement everything first.** Do not run full end-to-end gates (`make test`, `make test-c11`, `make bootstrap`, `nix flake check`, E40) until code is complete for the target scope. Nothing is deferred unless explicitly approved by the owner.
2. **Pure `btrc` first, thin OS shims only when required.** Write stdlib and compiler code in pure `.btrc` with thin SDK header declarations wherever possible. Use `.c` / `.m` shims only when an OS SDK genuinely requires Objective-C, JNI, COM vtables, Wayland protocol structs, or Win32 UTF-16/OVERLAPPED/BCrypt macros, or in the C11 runtime itself (`src/runtime/`).
3. **Specific, targeted verification.** Prove each slice with targeted tests covering what changed (strict C11 `-std=c11 -pedantic-errors -Wall -Wextra -Werror`, focused pytest files, `spirv-val`, `ruff check`, `codegen check`).
4. **Frequent feature audits.** Audit against the design docs and platform matrix; a feature on one platform or one compiler only is not complete.
5. **Continuous fast-forward merges to persistent `main`.** Never leave finished work only in `/tmp`. Add paths explicitly (never `git add -A`), commit with `commit.gpgsign = false` in clones, fast-forward merge into `~/Projects/btrc-master`, and keep `src/stdlib/btrc.symbols` synced via `python3 -m src.compiler.codegen.main generate`.
6. **Repository hygiene.** Kill only processes you started by PID; keep >= 80 GB free on `/`; never push or touch GitHub / `~/.cache/btrc/hub.git` / Google Drive until final verification passes.
7. **End-to-end verification only at the end.** On a quiet machine: E40 presented-frame trials and exception equivalence measurement, then full verification matrix once (`make test`, `make test-c11`, `make bootstrap`, `nix flake check`, lint/format/generated checks), fix and rerun only touched items, push fast-forward over SSH, and close/comment issues #244 to #252.

---

## Commit History Merged on Persistent `main` (`~/Projects/btrc-master`)

| Commit | Scope | Summary |
| --- | --- | --- |
| `949b6bc76` | GPU round 3 | GPU uniform braces (`gcc -Wmissing-braces`), `GpuVectorMathCpu` Float4 indexing, Linux D-Bus transport fix |
| `9f623a070` | Exceptions complete | Error-return cleanup, `TerminalPty` / D15 fixes, gate tests (E3, E4, A3, B7, Z4), `GAP-02`/`GAP-03`/`GAP-13` stdlib concurrency & Windows `MappedFile` |
| `658fcc1f2` | Parity round 4 | +1 managed call-result ownership and optimizer parity fixes |
| `307691729` | Depth round 2 | Iterative deep-expression parser (`5d66e1de3`), ownership epoch cache, optimizer/exception lowering |
| `8e41dbe1b` | Feature 1 | Non-generic classes implementing `Iterable` in both compilers |
| `130baf32f` | Feature 2 | `MPSCQueue`, `ConcurrentQueue`, cross-thread `BackgroundJobExecutor.openShared` / producer |
| `f88141f72` | Feature 3 | CLDR 46.1.0 plural rules (`Core.Text.Plurals`) and 5-OS `Platform.preferredLanguages()` |
| `7c3a9ac2e` | Feature 6 | Stage 5 ARC retain/release elision (items a-e) and cold error helpers |
| `c6cb22f6d` | Feature 4 | Value generics, `FixedArray<T, const int N>`, `SharedMemory` const expressions, `LoraFineTune` const-literal parity |
| `a242e92fa` | Feature 5 | Runtime GPU stage-chain fusion (`@gpu stage` + `GPUStageChain`) |
| `8fd3fcfaf` / `74c7f759c` | Slice B1 | `GAP-01` Display API (refresh rate mHz, displayId, `onScreenChanged`, `confirm`, `setCursor`/`setPixelCursor` on all 5 OSes), `GAP-04` EDR headroom (iOS/Win/Android/Wayland), `GAP-22` Win32 `UI.Native.Tray`, `GAP-23` child cursor fixes, `arc_elision.py` indirect-callee guards |
| `c3d1c97e6` | Slice B2 | `GAP-06` TOML UTF-8 open, `GAP-14` Android `ApplicationDirectories` JNI, `GAP-15` `FileWatcher` Windows `ReadDirectoryChangesW` + Android `LinuxKernel`, `GAP-16` UTF-8 `IO.File`/`savePpm` & `PathTools.isAbsolute` |
| `c0e5da337` | Slice B3a | `GAP-05` Windows IPC `AF_UNIX`, `GAP-07` Windows CNG + LinuxKernel `AF_ALG` SHA-256, `GAP-08` `windows-msvc` support, `GAP-09` Windows WIC + Android image decoders |
| `365927038` | Slice N1 | Linux D-Bus `<sys/wait.h>` (`GAP-21` Linux), `pack4x8unorm`/`unpack4x8unorm` across both compilers + all 4 GPU backends + C11 runtime, A6 `@specialize` retry regression, `ImageGridShaders` SPIR-V validation, widened `test_no_wgpu_native.py` (§9.6), dead expected-skip cleanup, `AppKitDisplay.m` MRC+ARC fix, deduplicated `UI/Native` methods, Feature 5 `btrc_gpu.c`/`fake_driver.c` fixes, and converted `Crypto/Hash/{LinuxKernel,Windows}`, `CoreUtf8Open`, and `Win32Socket` to pure `.btrc` + thin headers (removing 4 `.c` files) |
| `4fd8654f5` | Slice N2 | Removed all 5 raw `#include <...>` lines from `src/compiler/btrc/`, converted all 14 analyzer `exit(1)` ICEs to `throw`, fixed pre-existing `Parser.btrc` build break (`ExpressionFrame`, `openTuple`, `openNew`, `openList`, `openArrowLambda`, `parseArgListInto`, `genericValueParams`) |

---

## Feature Summary Matrix

| Workstream | Code Status | Verification Status | Remaining Work |
| --- | --- | --- | --- |
| **Error-return exceptions** | Complete (`9f623a070`) | Gate tests E3/E4/A3/B7/Z4 written; 35 try/catch pass | Final bootstrap fixed point + quiet-machine equivalence measurement |
| **Deep-expression safety** | Complete + `Parser.btrc` fixed (Slice N2) | 124/124 `src/compiler/btrc/*.btrc` parse clean | Prove 2,000 nested calls & 2,000-long chains in `btrcc` on 8 MiB stack; bootstrap fixed point |
| **Requested 6 features** | **6 of 6 implemented** | Feature 5 (`test_gpu_stage_fusion`) & Feature 6 (`test_arc_elision`) 6/6 pass + GPU front 18/18 pass | Dual-compiler runtime verification for Features 1-4 on Linux/macOS |
| **Native GPU (Track C)** | Core complete (`365927038`) | `test_gpu_scalar_bitcasts` (MSL/WGSL/SPIR-V/PTX/C11), `test_gpu_builtin_catalog`, `test_gpu_driver_front` (22/22), `test_no_wgpu_native` (4/4), `ImageGridShaders` `spirv-val` (4/4) all pass | Add §9.7 expected-skip rules across all 6 manifests; Vulkan qualification on NixOS/Deck; Metal `Library.ML` run; iOS simulator & Android emulator compute tests; Windows Vulkan test; E40 Metal trials; CUDA blocked on NVIDIA hardware |
| **Compiler parity & structure (Track D)** | Core complete (Slice N2: 0 raw `#include`, 0 analyzer `exit(1)`, `Parser.btrc` fixed) | `codegen check` pass; `ruff check` pass; 124/124 `btrcc` files parse | Transpile & C11-compile `BtrccMain.btrc` end-to-end; `btrcc --build-stdlib` / `--stdlib` wiring; corpus parity sweep & `test_module_units.py` triage; `tests/harness/` 23->7 consolidation; non-exported `///` doc comments |
| **Stdlib on every platform (Track B)** | **Linux/NixOS ready**; 14 of 24 audit gaps implemented | 38/38 stdlib `btrc.toml` valid; `Triangle.btrc` macOS GUI+GPU native build pass; `CoreUtf8Open.h` & `AppKitDisplay.m` strict C11/ObjC pass | Remaining non-Linux gaps (`GAP-10`, `GAP-11`, `GAP-12`, `GAP-17`, `GAP-18`, `GAP-19`, `GAP-20`, `GAP-21` Windows COM/Callback) + cross-OS runtime tests |

---

## Detailed Milestones & Remaining Tasks

### 1. NixOS Usability Status (Linux x86_64 / Wayland / Vulkan)
**Ready for use on NixOS after merging Slice N2:**
- [x] Linux D-Bus `<sys/wait.h>` fix (`src/stdlib/Interop/DBus/Linux/Socket.h`).
- [x] Linux kernel `AF_ALG` SHA-256 in pure `.btrc` + thin `AfAlg.h` with automatic pure-`btrc` `SHA256` fallback.
- [x] Wayland Display API (`refreshRateMillihertz`, `displayId`, `onScreenChanged`, `confirm`, `setCursor`/`setPixelCursor`, `wp_color_manager_v1` EDR headroom, `ShimWindow`/`ShimView` deduplicated).
- [x] `pack4x8unorm` & `unpack4x8unorm` across Python + self-hosted compilers, SPIR-V (`GLSL.PackUnorm4x8`/`UnpackUnorm4x8`), WGSL, MSL, PTX, and C11 CPU runtime.
- [x] `ImageGridShaders.btrc` validated cleanly by `spirv-val --target-env vulkan1.2`.
- [x] `src/compiler/btrc/` cleaned to 0 raw `#include` directives, 0 analyzer `exit(1)` ICEs, and `Parser.btrc` compile break fixed.
- [x] `src/stdlib/btrc.toml`, `src/stdlib/README.md`, `src/devex/docgen/DocModel.btrc`, and `src/stdlib/btrc.symbols` synced and validated (`codegen check` rc=0, 38/38 manifests valid).
- [x] Slice N2 (`4fd8654f5`) merged into `~/Projects/btrc-master`.
- [ ] Build native `bin/btrcc` on NixOS (`make NIX= btrcc`).
- [ ] Run Vulkan / Wayland GPU & ML checks on NixOS (see NixOS verification commands below).

### 2. Remaining Track B — Non-Linux Stdlib Platform Gaps (`reviews/audit-stdlib-platforms.md`)
All completed gaps: `GAP-01`, `GAP-02`, `GAP-03`, `GAP-04`, `GAP-05`, `GAP-06`, `GAP-07`, `GAP-08` (partial: Crypto/Daemon/ProcessHost/win_compat), `GAP-09`, `GAP-13`, `GAP-14`, `GAP-15`, `GAP-16`, `GAP-21` (Linux D-Bus), `GAP-22`, `GAP-23`.

Remaining gaps (primarily Windows, iOS, macOS, Android):
- [ ] **GAP-10 (`Net.TLS`):** Implement non-Linux `TLSClientStream` / `TLSServerStream` bindings and OS root trust-store loaders (macOS/iOS Security.framework, Windows CryptoAPI/SChannel, Android system certs); keep logic in pure `.btrc` with thin OS headers.
- [ ] **GAP-11 (`Net.HTTP`):** iOS system proxy lookup (`CFNetworkCopySystemProxySettings`), `Network.framework` transport alignment, and `#undef dispatch_once` UBSan guard.
- [ ] **GAP-12 (`Net.Sockets`):** Windows `TCP_MAXRT`, `TCP_KEEPCNT`, and `WSAEventSelect` poll/readiness fidelity.
- [ ] **GAP-17 (`System.Platform`):** Windows `Platform.hostname()` via `GetComputerNameExW`.
- [ ] **GAP-18 (`System.Process`):** Windows `findExecutable`, `PipeProcess`, and `BackgroundProcess`; Android `/system/bin/sh` shell path.
- [ ] **GAP-19 (`System.Terminal`):** Windows ConPTY (`CreatePseudoConsole`) and Android `openpty` for `PTYProcess`.
- [ ] **GAP-20 (`Hardware.Bluetooth` / `USB`):** macOS `btrcMacClassicError`, Windows `Pairable`, Apple `RunLoop.m` UBSan guard, `USBHost.btrc` `@platform` annotations.
- [ ] **GAP-21 (`Interop` Windows half):** Windows MSVC `SRWLOCK` / `GetCurrentThreadId` in `Interop.Callback` and `Interop.COM`.

### 3. Remaining Track C — GPU Qualification, Skips & Target Tests (`reviews/audit-gpu.md`)
Completed in Slice N1: `pack4x8unorm`/`unpack4x8unorm`, A6 `@specialize` retry regression, `ImageGridShaders` SPIR-V validation, widened `test_no_wgpu_native.py` (§9.6), removed 2 dead skip rules in `macos.json`/`macos-hosted.json`, fixed Feature 5 `btrc_gpu.c`/`fake_driver.c`.

Remaining:
- [ ] **Expected-skip §9.7 rules:** Add explicit rules across `.github/ci/expected-skips/{macos,macos-hosted,linux,linux-hosted,linux-devcontainer,windows}.json` for `requires an NVIDIA GPU with libcuda`, `requires libnccl and two NVIDIA GPUs`, `requires a Metal device`, `requires Xcode's metal compiler (xcrun metal)`, `requires a Vulkan loader and device`, `requires a Wayland compositor`, `requires a GPU device`, and `requires spirv-val`; verify with `pytest tests/unit/python/test_skip_ledger.py`.
- [ ] **Stale WebGPU doc cleanup:** Fold A1-A6 and mark 3F done in `docs/design/gpu-native.md`; remove stale `wgpu` mentions in `docs/design/{native-interop,stdlib-dependencies-handoff,platform-parity,platform-target-contract,platform-toolchain-matrix,native-ui-surfaces-and-hosts}.md`, `docs/design/native-ui-shells/windows.md`, and `tests/targets/windows_toolchain/README.md`.
- [ ] **Vulkan render-pass draw ordering:** Document subpass draw ordering in `docs/design/gpu-native.md` §5.4 or add a subpass self-dependency in `VulkanDriver.c`.
- [ ] **GPU backend execution evidence:**
  - [ ] Linux/NixOS (or Steam Deck RADV): Vulkan compute + render + Wayland surface (`test_gpu_vulkan_surface.py`, `test_gpu_spirv_validation.py`, `Library.ML` on Vulkan).
  - [ ] macOS M1 Max: Metal `Library.ML` parity/gradients/training (`test_ml_numerical_parity.py`, `test_ml_gradients.py`, `test_ml_training.py`), `test_gpu_vulkan_metal_parity.py` (MoltenVK), and E40 presented-frame trials (quiet machine).
  - [ ] iOS simulator compute test (`tests/targets/ios/compute.py`), Android emulator Vulkan compute test, Windows Vulkan probe.
  - [ ] **Hardware-blocked:** NVIDIA CUDA execution (`cuModuleLoadDataEx`, cuBLAS, NCCL two-GPU) — no NVIDIA GPU available locally; record honestly in issue comments.

### 4. Remaining Track D — Compiler Polish & Plan Conformance (`reviews/audit-plan-checkpoints.md`)
Completed in Slice N2: 0 raw `#include` in `src/compiler/btrc/`, 0 `exit(1)` in `src/compiler/btrc/analyzer/`, `Parser.btrc` build break fixed.

Remaining:
- [ ] **`btrcc` stdlib archive CLI parity:** Wire `--build-stdlib` and `--stdlib` in `src/compiler/btrc/cli/Driver.btrc` / `application/` mirroring `src/compiler/python/cli/compiler.py`.
- [ ] **Corpus parity & module units:** Re-sweep the full corpus for byte-exact C parity between Python and `btrcc`; triage `test_module_units.py`; finish remaining focused tests in `test_error_return_switch.py` (retire/port setjmp-era tests) and `test_corpus_strict_imports.py`.
- [ ] **Plan conformance cleanups:**
  - [ ] Consolidate `tests/harness/` (23 modules -> 7 planned modules).
  - [ ] Move C `assert(` in 41 corpus files and `tests/native` / `tests/unit/btrc` fixtures to `Library.Testing.Expect`.
  - [ ] Add `///` / `//!` doc comments on non-exported stdlib declarations, `src/compiler/btrc/`, and `src/runtime/`; audit `Core` raw `#include`/`extern` and `*Outcome` types.

### 5. Final Verification & Landing (Run Only When Ready to Publish)
- [ ] E40 presented-frame trials on Metal (quiet macOS machine).
- [ ] Exception equivalence measurement & benchmark baseline (quiet machine).
- [ ] `make NIX= test` (macOS + NixOS/Linux).
- [ ] `make NIX= test-c11` (both compilers, gcc + clang, `-O0` and `-O2`).
- [ ] `make NIX= bootstrap` (stage-2 == stage-3 fixed point on ordinary 8 MiB stack, alone on machine).
- [ ] `nix flake check`.
- [ ] `make NIX= lint format-check generated-check` + repository hygiene check.
- [ ] Fast-forward push `main` to GitHub (`git push github main`) and local hub (`git push origin main`) over SSH.
- [ ] Close or comment GitHub issues #244 to #252 with verified evidence and hardware-blocked CUDA note.

---

## Verified Test Evidence (Recorded on Persistent `main` + Slice N2)

| Check | Result | Commit |
| --- | --- | --- |
| `pytest tests/unit/python/test_gpu_scalar_bitcasts.py` (incl. `pack4x8unorm`/`unpack4x8unorm` on MSL, WGSL, SPIR-V `spirv-val`, live PTX interpreter, strict C11 CPU run) | **3/3 passed** | `365927038` |
| `pytest tests/unit/python/test_gpu_builtin_catalog.py` | **1/1 passed** | `365927038` |
| `pytest tests/unit/python/test_gpu_driver_front.py` (incl. A6 `@specialize` retry regression in `front_render.c` + Feature 5 driver table & prototype checks) | **18/18 passed** | `365927038` |
| `pytest tests/unit/python/test_no_wgpu_native.py` (incl. §9.6 `stdlib-dependencies.toml`, widened `src/` scan, and full native macOS `Triangle.btrc` GUI+GPU build & `otool -L`) | **4/4 passed** | `365927038` |
| `spirv-val --target-env vulkan1.2` on `tests/fixtures/gpu/ImageGridShaders.btrc` | **4/4 payloads valid** | `365927038` |
| `python3 -m src.compiler.codegen.main check` | **exit 0 (in sync)** | `365927038` |
| `ruff check` on all modified Python compiler & test files | **All checks passed** | `365927038` |
| All 38 stdlib `btrc.toml` manifests + pure-btrc `Crypto/Hash/{LinuxKernel,Windows}` parse + `CoreUtf8Open.h` strict C11 + `AppKitDisplay.m` strict MRC & ARC | **100% pass** | `365927038` |
| All 124 `src/compiler/btrc/*.btrc` parsed; 0 raw `#include` in `src/compiler/btrc/`; 0 `exit(1)` in `src/compiler/btrc/analyzer/` | **124/124 pass** | `4fd8654f5` |
| `pytest tests/unit/python/test_gpu_stage_fusion.py tests/unit/python/test_arc_elision.py` | **6/6 passed** | `4fd8654f5` |

---

## Quick Start & Verification Commands for Your NixOS Machine

Once `~/Projects/btrc-master` is synced to your NixOS machine:

```bash
# 1. Enter the Nix dev shell
nix develop

# 2. Build the self-hosted compiler (native Linux x86_64)
make NIX= btrcc

# 3. Run fast NixOS smoke checks (compiler, GPU SPIR-V, Vulkan, Wayland, ML, ARC elision, stage fusion)
python3 -m pytest -q \
  tests/unit/python/test_gpu_scalar_bitcasts.py \
  tests/unit/python/test_gpu_builtin_catalog.py \
  tests/unit/python/test_gpu_driver_front.py \
  tests/unit/python/test_gpu_spirv_validation.py \
  tests/unit/python/test_gpu_stage_fusion.py \
  tests/unit/python/test_arc_elision.py \
  tests/unit/python/test_no_wgpu_native.py

# 4. Run live Linux Vulkan + Wayland + ML GPU checks (on a NixOS Wayland desktop with Vulkan ICD)
python3 -m pytest -q \
  tests/unit/python/test_gpu_vulkan_surface.py \
  tests/unit/python/test_ml_numerical_parity.py

# 5. When ready for the full Linux verification matrix
make NIX= lint format-check generated-check
make NIX= test-c11
make NIX= bootstrap
nix flake check
```
