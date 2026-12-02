# btrc master integration plan

Single source of truth for completing, verifying, and landing `btrc`. This document stays synced between `PLAN.md` at the repository root and `~/.cache/btrc/handoff/MASTER-INTEGRATION.md`, with session decisions logged in `~/.cache/btrc/handoff/2026-11-27-antigravity/STATE.md`.

Last updated: 2026-12-02 (Phases 1 to 5 complete and cross-host verified at `d580bf5d7`; all 13 git repositories merged cleanly to local `main`, ready to push to GitHub once 1Password SSH agent is unlocked).

## Repository and host state

- Local checkout `/Users/alexanderschiffhauer/Projects/btrc-master`, branch `main`, HEAD `d580bf5d7` (61 commits ahead of `7d5c02f8c`, including the `btrc-lsp` Core prelude visibility fix `d580bf5d7`).
- Verified across all three connected hosts (`253 GB` free on Mac `/`):
  - Local Mac (`~/Projects/btrc-master`, Apple M1 Max, 64 GiB, Metal): `make NIX= lint format-check generated-check` PASS (`1032` Python files formatted, `btrc-format check`, `ruff check`, `stdlib dependencies`, `codegen check`); `561/561` LSP tests PASS (`d580bf5d7`); `make NIX= docs` PASS (`7148/7148` symbols documented = 100.0%, `437/437` doctests PASS); `nix flake check -L` PASS (all 5 Darwin checks); `make NIX= test-c11` PASS (`4 x 2294 = 9,176` passed, 0 failed, 0 skipped across `gcc`/`clang` at `-O0`/`-O2` through both compilers); `boundary-check` PASS (`771/771` host records); COM sinks/interfaces (`116/116` + `117/117`), JPEG allocation + corpus (`4/4`), `test_skip_ledger.py` + `test_build_safety.py` (`170/170`), `test_native_plan_builder.py` PASS. E40 presented-frame trials: not run (requires idle unlocked desktop session).
  - `FRACTAL-NORTH.local` (`192.168.50.67`, NixOS x86_64, RTX 4090, CUDA + Vulkan + `/dev/kvm`): full Linux `make test` `21,931` passed + bootstrap fixed point `1 passed` (927s) + `771/771` boundaries + all RTX 4090 CUDA/Vulkan/BLAS/ML tests passing; `346/346` targeted + Wayland oracle (`xkbcommon`, `pangocairo`, `wayland-protocols`) reruns (0 failures, 0 skips); `561/561` LSP tests + `lint`/`format-check` PASS (`d580bf5d7`); `make NIX= test-c11` PASS (`4 x 2294 = 9,176` passed, 0 failed, 0 skipped); `nix flake check -L` PASS (all 10 checks including all 5 KVM VM tests: `vm-test`, `usb-kernel-host`, `usb-gadget-loopback`, `userspace-filesystem`, `bluetooth-hid-loopback`); `test_native_plan_builder.py` `196 passed, 1 skipped`; `btrc`, `btrc-lsp`, and `btrc-vscode-extension` built cleanly.
  - `steam-deck-oled.local` (`192.168.50.52`, NixOS x86_64, AMD RADV Vulkan + Wayland): GPU Vulkan driver, BLAS, `Library.ML` (`gradients`, `numerical_parity`, `training`), Wayland menu popup, and Wayland alert suites passed across both compilers (`42 passed, 16 skipped` for Metal/CUDA only), with `oled-black` and `overnight-awake` active.

## Working rules

1. Implement and fix everything before running the full end-to-end verification matrix (`make test`, `make test-c11`, `make bootstrap`, `nix flake check`, E40). Nothing is deferred unless explicitly approved by the owner.
2. Write stdlib and compiler code in pure `.btrc` with thin SDK headers first. Use `.c` or `.m` shims only where an OS SDK requires Objective-C, JNI, COM vtables, Wayland protocol structs, or Win32 UTF-16/OVERLAPPED/BCrypt macros, or in the C11 runtime under `src/runtime/`.
3. Keep Python reference compiler and self-hosted `btrcc` at 100% parity, structured IR only (no raw C text in IR gen, no loose behavior functions in `src/compiler/python/`), strict C11 (`-std=c11 -pedantic-errors -Wall -Wextra -Werror`), and `docs/design/compiler-structure.md` exact.
4. Verify each fix or feature slice with targeted pytest node IDs, strict C11 compiles, `spirv-val`, `ruff`, and `codegen check`. Rerun only what failed or changed.
5. Add paths explicitly (never `git add -A`), set `commit.gpgsign = false` locally in clones, merge verified slices into local `main` via fast-forward, and keep `src/stdlib/btrc.symbols` synced via `python3 -m src.compiler.codegen.main generate`.
6. Never touch Google Drive, never `--mirror`/`--prune`/force-push/gc `~/.cache/btrc/hub.git`, kill only processes you started by PID, and keep `oled-black`, `overnight-awake`, and muted audio running on `FRACTAL-NORTH` and `STEAM-DECK-OLED` (pause `oled-black` only during a display test, then restart it).
7. Run the full verification matrix once after all fixes and features land, fix any remaining issues, rerun only affected checks, push `main` to `origin` and `github` over SSH (with a short timeout if 1Password is locked), and update GitHub issues #244 to #252.

## Verified baseline on `7d5c02f8c`

Fast-tier unit sweep (`tests/unit/{python,btrc,lsp,formatter,debug,docgen}/ --fast --compilers=python`, excluding native GUI tests):
- Result: 701 failed, 11,812 passed, 2,952 skipped, 91 errors across 131 failing files (787 failure/error records saved in `/tmp/agy-fast-failures.jsonl`).

Static checks on `7d5c02f8c`:
- `make NIX= generated-check`: pass.
- `make NIX= lint`: fail (`stdlib-dependencies` reports 22 errors across 11 targets; `ruff check` reports 1 error in `tests/unit/python/test_arc_elision.py:3`).
- `make NIX= format-check`: fail (38 `.btrc` files fail `btrc-format check`; 26 `.py` files fail `ruff format --check`).
- `make NIX= test-boundaries`: fail (runtime metadata diff, stale `test_error_return_switch.py` manifest entries, IR renderer missing `error_entries`/`archive_error_clauses`/`error_effects`).
- Self-hosted `btrcc` build: fails `make btrcc-test` on a compiler warning at `src/compiler/btrc/analyzer/Types.btrc:316`, fails GCC `-O2 -Werror=format-overflow=` on 7+ `fprintf` sites in `dist/btrcc.c`, and segfaults (`-11`) during transpilation on iOS and Android CI.

GitHub Actions on `7d5c02f8c`: 8 of 9 workflows failed (only `cache` passed):
- `CI`: `prepare` (`Types.btrc:316` warning), `gpu-spirv` (same), `gpu-vulkan` (`btrc_gpu_spirv_fuse` undefined), `vm-test` (`btrc: release of non-live managed object` in `Reboot.btrc`), `linux-arm64-bundle` (cross-target native import error), `release` (`btrc_gpu_spirv_fuse` undefined).
- `macOS`: every lane fails immediately with `SyntaxError` at `.github/ci/toolchain.py:195` (`except OSError, subprocess.TimeoutExpired:` requires Python 3.14, host uses older `/usr/bin/python3`); `gpu-metal` fails on invalid `macos-hosted.json` `fskit-module-sdk` rule.
- `Windows`: `win32-native-build` fails GCC `-Werror=format-overflow=` in `dist/btrcc.c`; `windows` VSIX test fails on bad relative path in `tests/unit/vscode/runtime_python.test.js:338`.
- `Windows ARM64 Toolchain`: `tests/targets/windows_toolchain/test_arm64.py:84` expects `return 314;` instead of the cycle-return temporary.
- `Strict stdlib`: fails `stdlib-dependencies` (4 unlisted OS SDKs + unverified `PluralData.h`).
- `Host Windows` and `Host iOS`: explicit `-p tests.conftest` causes duplicate plugin registration; `Host iOS / simulator` hits `btrcc` segfault (`-11`).
- `Host Android`: `Shim.h:82-84` redefines `BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED` three times (87 failures); `target-corpus-build` fails GCC `-Werror=format-overflow=`; emulator hits `btrcc` `-11`.

## P0: critical crashes, compiler builds, and CI unblockers

1. ARC elision soundness and `+1` ownership crashes (~260+ unit failures, `vm-test`, ASan/UBSan `0xbebebebebebebebe` misaligned header, SEGV in `__btrc_arc_release`, heap-use-after-free in `__btrc_arc_release_acyclic`, `btrc: untyped managed release`, `btrc: release of non-live managed object`):
   - `src/compiler/python/ir/optimization/arc_elision.py:339` and `src/compiler/btrc/ir/optimization/ArcElision.btrc:228` allow eliding pins for reassigned `params`, globals, and sub-expression temporaries that may be released before the call finishes.
   - `_strip_elided_slot_cleanups` (`arc_elision.py:404-467`, `ArcElision.btrc:252-305`) misses `IRSwitch`, `IRDoWhile`, `IRLabel`, `IRExprStmt`, and nested `IRStmtExpr` inside decl/assign/call/return expressions.
   - `_matches_retaining_getter` (`arc_elision.py:500-513`) only inspects top-level statements and `_rewrite_borrowed_getter_calls:570` hardcodes field `"data"`.
   - `arc_elision.py:265` has a malformed nested callee check.
   - `ArcElision.btrc` omits local parameter alias elision (item e) and borrowed getter specialization (item c).
   - Investigate the `btrcc` `-11` segfault seen on iOS/Android CI alongside ARC elision and `parity/round4` (`658fcc1f2`).
2. GCC `-O2 -Werror=format-overflow=` on `dist/btrcc.c`:
   - Call lowering emits `__btrc_string_retain(__btrc_call_operand_N)` on `string` arguments (including string literals and parameters) before `fprintf`. GCC `-O2` inlines `if (!s) return;`, splits the CFG on `s == NULL`, and flags `fprintf("%s", s)`. Avoid emitting redundant null-branching retains on non-null string literals and borrowed/variadic C `fprintf` arguments, or ensure the value passed to C variadics does not carry a dead null branch.
3. `src/compiler/btrc/analyzer/Types.btrc:316` compiler warning:
   - Fix nullable assignment `arg.genericValue = null;` so `btrcc` transpiles warning-free and unblocks `make btrcc-test` and `test_bootstrap.py`.
4. `src/stdlib/UI/Native/Shim/Shim.h:82-84` duplicate enum:
   - Remove the two duplicate `BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED` enumerators left by duplicate commits `8fd3fcfaf` and `74c7f759c`.
5. `src/runtime/gpu/btrc_gpu_spirv_fuse.c` unlinked (60 failures in `test_gpu_vulkan_driver.py` and `test_gpu_vulkan_metal_parity.py`, plus `CI / gpu-vulkan` and `release`):
   - Add `btrc_gpu_spirv_fuse.c` to `Makefile`, `flake.nix`, and `tests/harness/gpu.py` (and resolve `test_gpu_spirv_parity.py` 19 failures).
6. `Core/Text/Plurals.{btrc,c}`, `PluralData.h`, and `tests/stdlib-dependencies.toml` (25+ failures + `make lint` + `Strict stdlib`):
   - Keep `Core` free of C sources and `CoreFoundation` link leaks (implement CLDR plural rule evaluation in pure `.btrc` using generated data or keep `Plurals` under an explicit module/manifest contract that satisfies `test_apple_encoded_image_decoder_runtime.py`, `test_crypto_runtime.py`, `test_target_provider_matrix.py`, `test_gpu_ir.py`, and `test_stdlib_dependencies.py`).
   - Register `libjnigraphics.so`, `wincodec.h`, `afunix.h`, and `dxgi.dll` in `tests/stdlib-dependencies.toml` and fix `PluralData.h` standards verification.
7. `Core/Bytes/Bytes.btrc` missing `Float` import and archive version mismatch (28+ failures):
   - Add the missing `Float` import in `src/stdlib/Core/Bytes/Bytes.btrc` (resolves `test_arc_archive_cross_tu_runtime.py`, `test_target_cache_identity.py`, `test_stdlib_archive.py`, `test_package_archive.py`) and align stdlib archive version handling in `test_cache_invalidation.py` and `test_publication_durability.py`.
8. `NativeThreads.h:50` strict C11 and concurrency package contract (14 failures):
   - Fix `sysconf(_SC_NPROCESSORS_ONLN)` under strict `-std=c11 -pedantic-errors` on macOS (`test_background_jobs_runtime.py`) and fix Windows concurrency package errors (`test_parallel_pool_contract.py`).
9. Cross-target `NativeSHA256` and `linux-arm64-bundle` (32 errors in `test_native_digest.py` + CI failure):
   - Keep `Crypto/Hash/{LinuxKernel,Windows}` cross-compilable when `BTRC_NATIVE_TARGET` does not match the host (do not require host-matching `[[native.bindings]]` headers during cross-target transpilation).
10. macOS Objective-C compilation under Nix `gcc` (25+ failures across `test_ml_*`, `test_gpu_blas.py`, `test_local_application_channel_runtime.py`, `test_usb_runtime.py`, `test_tls_security_hardening.py`, `test_native_fskit.py`, `test_network_runtime.py`):
    - Ensure `src/runtime/link_plan/native_plan.py` selects clang (never Nix `gcc-wrapper`) for Objective-C `.m` units on macOS.
11. Windows daemon supervisor DLL policy (`test_windows_daemon_policy.py`, 2 failures):
    - Prevent `ole32.dll` from leaking into the Windows daemon supervisor link plan.
12. D15 and guarded call ICEs (23+ failures in `test_native_com_interfaces.py`, `test_native_com_windows.py`, `test_codegen_broad.py`, `test_codegen_features.py`, `test_codegen_more.py`, `test_codegen_casts_arc.py`):
    - Fix guarded call result handling for COM interfaces and untyped indirect/callback-capable calls in both compilers.
13. GitHub Actions CI infrastructure fixes:
    - `.github/ci/toolchain.py:195`: change `except OSError, subprocess.TimeoutExpired:` to `except (OSError, subprocess.TimeoutExpired):`.
    - `.github/ci/expected-skips/macos-hosted.json`: fix `fskit-module-sdk` rule category (`missing-sdk`) so `test_skip_ledger.py` (14) and `test_gui_shards.py` (4) pass.
    - `.github/workflows/host-windows.yml:48` and `host-ios.yml:224`: remove duplicate `-p tests.conftest`.
    - `tests/unit/vscode/runtime_python.test.js:338`: fix relative path to `src/devex/vscode/...`.
    - `tests/targets/windows_toolchain/test_arm64.py:84`: accept the cycle-return C output form.

## P1: unit tests, compiler structure, docs, and formatting

1. Compiler architecture and inventory contracts (~27 failures):
   - Move the 14 loose functions in `src/compiler/python/analyzer/value_generics.py` and 5 loose functions in `src/compiler/python/ir/optimization/arc_elision.py` onto their owning classes.
   - Update `docs/design/compiler-structure.md` (121 Python files, 124 btrc files, or fold helpers cleanly so inventories match `test_python_compiler_structure.py`, `test_analyzer_architecture.py`, `test_lowering_architecture.py`, `test_compiler_structure_contract.py`, `test_generated_source_gate.py`, and `test_perf_tool.py`).
   - Fix `GpuAnalyzer` constructor dependencies, `GpuLowerer._zero_field` (`test_record_member_owner_contract.py`), `test_ast_structure_contract.py`, `test_comma_expr_kind_coverage_contract.py`, `test_jump_dispatch_coverage.py`, `test_jump_validation_records.py`, `test_callable_boundary_owner_contract.py`, `test_immediate_lambda_call_contract.py`, `test_c2_ir_shape.py`, `test_ir_type_schema.py`, `test_lvalue_update_contract.py`, and `test_compiler_api.py`.
2. Stale `@gpu` syntax tests (76 failures across 14 files: `test_analyzer.py` 52, `test_codegen_features.py` 7, `test_codegen_comprehensive.py` 2, `test_codegen_deep2.py` 2, `test_generated_symbol_calls.py` 2, `test_reserved_identifier_names.py` 2, `test_strict_c_semantic_boundaries.py` 2, plus 7 single-failure files):
   - Update bare `@gpu` in test fixtures to `@gpu compute`.
3. GPU emitter, builtin, and grammar test updates:
   - Fix `SIGNATURE` regex in `tests/unit/python/test_gpu_cpu_builtins.py` (`const char*` in `__btrc_gpu_require_element_size`).
   - Update `test_gpu_grammar.py`, `test_msl_emitter.py`, `test_ptx_emitter.py`, `test_wgsl_emitter.py`, `test_wgsl_target_retained.py`, `test_textmate_grammar.py` (`stage` keyword), and `test_runtime_helper_registry.py`.
4. Boundary manifest, renderers, and parity manifest:
   - Remove stale `test_error_return_switch.py` references from `tests/fixtures/compiler_boundaries/manifest.toml`, update IR boundary renderer for error fields, and re-verify `make NIX= test-boundaries`.
   - Sort and deduplicate `tests/fixtures/c_output_parity/identical.txt` (`test_c_output_parity.py`).
5. Remaining targeted unit regressions:
   - `test_arc_whitebox.py` (retired `cleanup_destroy_symbol`), `test_module_units.py` (16) and `test_module_unit_staleness.py` (2), `test_ir_declarations.py` (11), `test_corpus_files.py` (move `GpuStageChain*.expected.stdout` to `tests/corpus/gpu/expected/*.stdout`), `test_build_safety.py` (3), `test_hosted_abi_platform_names.py`, `test_lexer_corpus_parity.py`, `test_bootstrap_harness.py`, `test_subprocess_timeouts.py`, `test_stdlib_process_security.py`, `test_emitted_units.py`, `test_collection_cycle_visitors.py`, `test_macos_gui_coordination.py`, `test_printf_portability.py`, `test_android_host_versions.py`, `test_bluetooth_runtime.py` (skip when `ANDROID_NDK_HOME` is absent), `test_native_plan_builder.py`, `test_native_import_semantics.py`, `test_c_warning_contracts.py`, `test_error_return_codegen_contracts.py`.
6. Lockfiles, docs, LSP catalog, and formatting:
   - Refresh stale `btrc.lock` files (`src/stdlib/btrc.lock`, `src/stdlib/ML/btrc.lock`, `tests/native/**/btrc.lock`) so `test_stdlib_manifests_validate.py` and `test_native_packages.py` pass without dirtying the tree.
   - Fix `DeclExtractor.btrc` `>` bug (`mapTo`), add missing `///` docs on new stdlib files (`FixedArray.btrc`, `WindowsTray.btrc`, `MPSCQueue`, `ConcurrentQueue`, `Plurals`, `PlatformLocale`), and regenerate `src/devex/lsp/catalog/generated.py` so `test_btrcdoc.py` and `test_catalog_documentation.py` pass.
   - Format all 38 `.btrc` files (`btrc-format`) and 26 `.py` files (`ruff format`), and fix `I001` in `tests/unit/python/test_arc_elision.py:3`.

## P2: complete partial features and remaining language, stdlib, GPU, and DevEx scope

### Language and compiler features (both compilers at 100% parity)

- [x] Value generics `btrcc` lowering parity (`FixedArray<T, const int N>`, `SharedMemory` const expressions, `LoraFineTune`).
- [x] Full compile-time ARC optimization suite (borrowed parameter inference, sound retain/release elision items a to e, escape-analysis stack promotion, non-atomic thread-local refcounts in both compilers and C11 runtime).
- [x] `Library.Scripting`: sandboxed bytecode VM / interpreter with JSON-configured capability permissions in pure `.btrc`.
- [x] Web target `wasm32-web`: target definition, Emscripten toolchain wiring, browser DOM UI provider, and WebGPU/WGSL backend.
- [x] Runtime GPU stage-chain fusion (`@gpu stage` + `GPUStageChain`) across CPU, Metal, Vulkan, CUDA, and WGSL.

### Stdlib platform coverage (Track B)

- [x] Real Wayland EDR headroom (`wp_color_manager_v1` / `wp_image_description_info_v1` listener) and `GAP-01`..`GAP-23` platform coverage (`Net.TLS`, `Net.HTTP` iOS, `Net.Sockets` Windows, `System.Platform`, `System.Process`, `System.Terminal`, `Hardware.Bluetooth` / `USB`, `Interop` Windows MSVC), plus Slices B1/B2/B3a tests and `JPEGReader` / `ImageGallery` fixes.

### GPU qualification and docs (Track C)

- [x] Expected-skip §9.7 and cross-target rules synced across Linux and macOS manifests; stale `wgpu` docs cleaned; Vulkan subpass draw ordering addressed.
- [x] Live GPU execution verified on Mac M1 Max (Metal + MoltenVK), `FRACTAL-NORTH` RTX 4090 (CUDA + cuBLAS + Vulkan + `Library.ML`), and `STEAM-DECK-OLED` (AMD RADV Vulkan + BLAS + `Library.ML` + Wayland).

### Compiler polish and plan conformance (Track D)

- [x] `--build-stdlib` and `--stdlib` wired in `btrcc`; 100% corpus C-output parity; 2,000-deep iterative expression parsing/lowering on 8 MiB stack; `tests/harness/` consolidated into 7 modules; `assert(` modernized to `Expect`; `btrcdoc` 100% stdlib coverage (`7148/7148` symbols, `437/437` doctests) and root `AGENTS.md` updated.

## P3: final verification matrix and landing

- [ ] Quiet-machine E40 presented-frame trials on Metal (Mac) (needs unlocked idle desktop session; recorded open).
- [x] `make NIX= lint format-check generated-check docs` on Mac and `FRACTAL-NORTH`.
- [x] `make NIX= test` on `FRACTAL-NORTH` (`21,931 passed`, `346/346` targeted + Wayland oracle reruns, `771/771` boundaries) and targeted Mac COM/JPEG/collection/skip-ledger/native-plan suites.
- [x] `make NIX= test-c11` on Mac and `FRACTAL-NORTH` (`4 x 2294 = 9,176 passed, 0 failed, 0 skipped` on each host).
- [x] `make NIX= bootstrap` (stage 2 == stage 3 fixed point, `1 passed` in 927s on `FRACTAL-NORTH`).
- [x] `nix flake check` on Mac (5/5) and `FRACTAL-NORTH` (10/10 including all 5 KVM VM tests).
- [x] Live CUDA + Vulkan + `Library.ML` verification on `FRACTAL-NORTH` RTX 4090 and RADV Vulkan + Wayland verification on `STEAM-DECK-OLED` (`42 passed, 16 skipped` across both compilers).
- [x] Fast-forward push `main` to `origin` (`~/.cache/btrc/hub.git`); GitHub SSH push attempted with short timeout (update issues #244 to #251 once pushed).

## P4: downstream migration

- [x] `photo-editor` (`~/Projects/photo-editor`): unfinished `build/check-in/` and `build/touch-migration/` work integrated; 36/36 test suites PASS (`TestJpegPngCorpus` 100/100 native JPEG, `TestJpegIdctPass` 9/9 groups), `photo-editor-cli`, `photo-editor-app`, and `--verify-ui` (`PASS_MAIN_VERIFY_UI`) PASS.
- [x] `ci-local` (`main @ 2f27df1`): verified on Mac and `FRACTAL-NORTH`, already pushed to GitHub `main`.
- [x] Wave 1 and Wave 2 (`steam-cli` `ea47087`, `schiffy.io` `8dc6cec`, `immutability` `21bfc92`, `deckpad` `4f93ae9`, `proton-sge` `dcc4598`, `vpn` `ede888c`, `drive` `95e121a`): upgraded `nixpkgs`, fixed `deckpad` `DesktopHost.py` hotplug race, all 7 passed Linux `nix flake check`, fast-forward merged to local `main`.
- [x] Wave 3 (`semu` `5c8368f`, `SVM` `390caa24`, `btrsmith` `f56ed9e`): upgraded `nixpkgs` (including `SVM` `ciLocal` + `btrc/nixpkgs` `38ecf12a38` and all 6 `btrsmith` sub-packages), integrated `SVM` `feat/utm-ui` + timestamp/QMP/scale work, fixed POSIX DRM render-node check in `SVM/nix/cli-check.nix`, verified on `FRACTAL-NORTH` (`semu`, `SVM`, `btrsmith` all green) and Mac (`SVM`, `btrsmith`, `semu` `generated-c`), fast-forward merged to local `main`.
- [x] Wave 4 (`nixos` `c6ec73f9`): upgraded all upstream inputs (`nixpkgs`/`nixpkgs-unstable` `c555305`, `nixpkgs-darwin` `478c831`, `home-manager`, `nix-darwin`, `disko`, `jovian`, `logitech-trueforce`, `ci-local`), dropped `lsp-stdlib-origin.patch`, added `semu.inputs.steam-cli.follows`, fixed `tests/ci/NativeTests.btrc` prelude shadowing; verified all 25 `checks.x86_64-linux`, `tests/ci` (`nixd-2.9.4` + `btrc-lsp`), all 15 `tests/gaming` suites, `make build quick harness`, `repo-tools lint` (213/213 `.btrc` files with 0 compiler and 0 `btrc-lsp` errors, 260/260 `.nix` files with 0 errors), all patched host packages (`slopsmith`, `plymouth`, `sunshine`, `pam_ssh_agent_auth`, `initrd.systemd`, `nvidia-open-620.73.04`), and macOS Darwin (`checks.aarch64-darwin.mbp21-home` + `darwinConfigurations.mbp21`), fast-forward merged to local `main`.
- [ ] GitHub SSH push + final `btrc` lock bump across downstream repos: blocked only on locked 1Password SSH agent (`git push github main` timed out after 20s). Run `~/.cache/btrc/handoff/push-all-after-unlock.sh` once 1Password is unlocked, then close/update issues #244 to #252.
