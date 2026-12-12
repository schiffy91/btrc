.PHONY: all help build btrcc btrcc-dist package gpu btrcc-test \
        test test-suite test-fast test-nightly test-e40 test-boundaries test-c11 bootstrap \
        lint format format-check generate generated-check compiler-codegen-check native-headers native-headers-check \
        bench docs lsp-catalog extension linux-ci devcontainer clean

# The targets `make help` lists are the canonical ones, and each is defined in
# this file with the stages it runs. CI's shards, the per-platform release
# builds and the helper targets that workflows, CI scripts and tests invoke by
# name are in .github/ci/ci.mk, which the last line of this file includes.

SHELL       := $(if $(wildcard /bin/bash),/bin/bash,bash)  # NixOS has no /bin/bash; make searches PATH for a bare name
NIX         := nix develop --command
HOST_AR     := $(if $(filter Darwin,$(shell uname -s)),/usr/bin/ar,ar)
# The dev shell's `cc` is GCC everywhere; on macOS that GCC emulates thread-local
# storage through pthread keys, which roughly halves the speed of every compiled
# btrc program, the self-hosted compiler included. Apple's clang uses native TLS.
HOST_CC     := $(if $(filter Darwin,$(shell uname -s)),clang,cc)
# The C++ driver from the same toolchain, so a native build never links clang's
# objects with GCC's runtime (src.compiler.build.HostCCompiler.default_cxx agrees).
HOST_CXX    := $(if $(filter Darwin,$(shell uname -s)),clang++,c++)
GPU_THREAD_FLAGS ?= $(if $(filter Windows_NT,$(OS)),,-pthread)
NATIVE_CFLAGS := -std=c11 -Wall -Wextra -Werror -pedantic
PYPROJECT   := src/compiler/python/pyproject.toml
PYTEST      := python3 -m pytest -c $(PYPROJECT) --rootdir=.
# The self-host compiler is content-addressed and built at most once per
# source revision, so workers no longer each pay for it. Bounded rather than
# `auto` because every worker also spawns its own C compiler; override freely.
PYTEST_WORKERS ?= 8
# A gate exists to produce the complete failure inventory: -x would stop at the
# first of ~7000 tests and hide the rest, and it would also skip the serial
# bootstrap line behind it. -rs reports skip reasons so a green run cannot be
# confused with a run whose coverage was silently gated away.
# Every session ends with its slowest tests, and its skip ledger leaves a JUnit
# file with each test's time beside the skip report (build/junit*.xml).
PYTEST_DURATIONS ?= --durations=25 --durations-min=1.0
PYTEST_ARGS ?= -q -rs $(PYTEST_DURATIONS) -n $(PYTEST_WORKERS)
PYTEST_SERIAL_ARGS ?= -q -rs $(PYTEST_DURATIONS)
BTRC_FORMAT_PATHS := src tests
# Every tracked Python source: compilers and editor support under src/,
# tests/harness/targets/benchmarks under tests/, and CI scripts under .github/ci/.
PYTHON_PATHS := src/ tests/ .github/ci/
# Every gate's pytest session writes a skip report (tests/harness/skips.py)
# naming each skip, its gating environment and the runners that cover it, and
# the skip gate fails on any skip the runner's manifest under
# .github/ci/expected-skips/ does not expect. CI uploads
# build/skip-report*.json.
SKIP_GATE := python3 -m tests.harness.skips skip-gate
# What `make linux-ci` runs inside the container. Override to reproduce a
# single CI step, e.g. LINUX_CI_TARGETS="lint format-check".
LINUX_CI_TARGETS ?= gpu test
# This fixture is deliberately noncanonical input for formatter grouping tests.
# Keep exclusions exact: btrc-format rejects missing or undiscovered paths.
BTRC_FORMAT_EXCLUDES := --exclude tests/unit/formatter/fixtures/ImportGroups.btrc

all: generated-check build gpu test lint extension ## Build and verify everything

build: generated-check ## Create bin/btrcpy wrapper script
	@mkdir -p bin
	@printf '%s\n' \
		'#!/usr/bin/env python3' \
		'import sys, os' \
		'sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))' \
		'from src.compiler.python.main import main' \
		'main()' > bin/btrcpy
	@chmod +x bin/btrcpy
	@echo "Built bin/btrcpy"

# Runtime inputs whose names no extension glob in pyproject's package-data
# covers. A wheel without them installs a compiler that cannot resolve stdlib
# packages, so both packaging targets open the wheel they built and check.
WHEEL_REQUIRED := src/language/grammar.ebnf src/stdlib/btrc.lock src/stdlib/btrc.symbols \
                  src/stdlib/System/FileSystem/btrc.headers src/stdlib/System/Platform/btrc.headers
WHEEL_CHECK := python3 -c 'import sys, zipfile; names = set(zipfile.ZipFile(sys.argv[1]).namelist()); \
	missing = [path for path in sys.argv[2:] if path not in names]; \
	sys.exit(f"{sys.argv[1]} lacks {missing}" if missing else 0)'

package: generated-check ## Build the Python sdist and wheel -> dist/
	rm -rf build/lib/ build/bdist.*/ build/python-package/ btrc.egg-info/ src/btrc.egg-info/
	rm -f dist/btrc-*.whl dist/btrc-*.tar.gz
	$(NIX) python3 -m src.compiler.build stage-package build/python-package
	$(NIX) python3 -m build --no-isolation --outdir dist build/python-package
	$(NIX) $(WHEEL_CHECK) dist/btrc-*.whl $(WHEEL_REQUIRED)

# --- Self-hosted compiler (btrcc) native + cross builds ----------------------
# btrcc is btrc source -> transpiled to C by btrcpy -> compiled by a C toolchain.
# Linux uses dist/btrcc.c and macOS cross releases dist/btrcc-macos.c (the
# stdlib's platform providers differ between them); Windows uses its
# capability-specific entry point in dist/btrcc-windows.c. Cross
# builds use `zig cc` (one host -> many OS/arch). Release targets place private
# raw binaries under build/btrcc/, then publish relocatable bundles containing
# bin/btrcc plus share/btrc/{language,stdlib} and deterministic archives.
ZIG     := $(NIX) zig
BTRCC_C := dist/btrcc.c
BTRCC_MACOS_PORTABLE_C := dist/btrcc-macos.c
BTRCC_WINDOWS_C := dist/btrcc-windows.c
BTRCC_MACOS_C := dist/btrcc-macos-native.c
BTRCC_NATIVE_C := $(if $(filter Darwin,$(shell uname -s)),$(BTRCC_MACOS_C),$(BTRCC_C))
BTRCC_NATIVE := bin/btrcc
BTRCC_BUILD_ROOT := build/btrcc
BTRCC_BUNDLER := $(NIX) python3 -m src.compiler.python.main bundle
BTRCC_BUILDER := $(NIX) python3 -m src.compiler.build
# dist/btrcc.c is generated by the Python compiler from the self-hosted
# compiler plus imported stdlib/spec inputs. Keep each source category explicit
# so a change cannot silently reuse stale generated C.
PYTHON_AST := src/compiler/python/syntax/ast/generated.py
BTRC_AST := src/compiler/btrc/generated/ast/Node.btrc
BTRCC_GENERATED_AST := $(PYTHON_AST) $(BTRC_AST)
BTRCC_BOOTSTRAP_SOURCES := $(filter-out src/compiler/python/syntax/ast/generated.py,$(shell find src/compiler/python -type f -name '*.py' ! -path '*/tests/*' -print | LC_ALL=C sort))
BTRCC_SELFHOST_SOURCES := $(filter-out src/compiler/btrc/generated/ast/Node.btrc,$(shell find src/compiler/btrc -type f -name '*.btrc' -print | LC_ALL=C sort))
BTRCC_STDLIB_SOURCES := $(shell find src/stdlib -type f \( -name '*.btrc' -o -name '*.toml' -o -name '*.h' \) -print | LC_ALL=C sort)
BTRCC_LANGUAGE_SPECS := $(shell find src/language -type f \( -name '*.ebnf' -o -name '*.asdl' -o -name '*.toml' \) -print | LC_ALL=C sort)
BTRCC_RUNTIME_SPECS := $(shell find src/runtime/core src/runtime/windows-win32 -type f \( -name '*.c' -o -name '*.h' -o -name '*.toml' \) -print | LC_ALL=C sort)
BTRCC_CODEGEN_SOURCES := $(shell find src/compiler/codegen -type f -name '*.py' -print | LC_ALL=C sort)
BTRCC_WINDOWS_HEADERS := $(shell find src/runtime/windows-posix -type f \( -name '*.c' -o -name '*.h' \) -print | LC_ALL=C sort)
BTRCC_INPUTS := $(BTRCC_BOOTSTRAP_SOURCES) $(BTRCC_SELFHOST_SOURCES) \
	$(BTRCC_STDLIB_SOURCES) $(BTRCC_LANGUAGE_SPECS) $(BTRCC_RUNTIME_SPECS) \
	$(BTRCC_CODEGEN_SOURCES) $(BTRCC_GENERATED_AST) $(BTRCC_WINDOWS_HEADERS) src/compiler/build.py
# Windows-only compat layer (POSIX builds never see it): shim headers for the
# handful of POSIX includes MinGW-w64 omits (found via -I) plus a force-included
# header that supplies the few missing symbols and safe filesystem seams. See
# src/runtime/windows-posix/README.md. Terminal, process and socket APIs have no Win32
# backend yet; the optimizer removes them from btrcc as unreachable.
WIN_COMPAT := -I src/runtime/windows-posix -include src/runtime/windows-posix/btrc_win_compat.h

$(BTRCC_C): $(BTRCC_INPUTS) | generated-check
	@mkdir -p dist
	$(BTRCC_BUILDER) transpile --entry src/compiler/btrc/BtrccMain.btrc --target linux-x86_64 --output $(BTRCC_C)

$(BTRCC_MACOS_PORTABLE_C): $(BTRCC_INPUTS) | generated-check
	@mkdir -p dist
	$(BTRCC_BUILDER) transpile --entry src/compiler/btrc/BtrccMain.btrc --target macos-x86_64 --output $(BTRCC_MACOS_PORTABLE_C)

$(BTRCC_WINDOWS_C): $(BTRCC_INPUTS) | generated-check
	@mkdir -p dist
	$(BTRCC_BUILDER) transpile --entry src/compiler/btrc/cli/WindowsMain.btrc --target windows-x86_64 --output $(BTRCC_WINDOWS_C)

# This host-only entry imports a checked SDK digest provider. Cross releases
# keep the portable Unix C above and do not acquire a macOS SDK dependency.
$(BTRCC_MACOS_C): $(BTRCC_INPUTS) | generated-check
	@mkdir -p dist
	$(NIX) sh -eu -c 'target=$$(python3 -c "from src.compiler.python.artifacts.archive import TargetCatalog; print(TargetCatalog().host_target())"); python3 -m src.compiler.build transpile --entry src/compiler/btrc/cli/MacOSMain.btrc --target "$$target" --output "$(BTRCC_MACOS_C)"'

# A missing receipt requires regeneration, never stamping an existing C file
# with whatever sources happen to be present now.
$(BTRCC_C).compiler-build: $(BTRCC_C)
	@test -f $@ || $(BTRCC_BUILDER) transpile --entry src/compiler/btrc/BtrccMain.btrc --target linux-x86_64 --output $(BTRCC_C)

$(BTRCC_MACOS_PORTABLE_C).compiler-build: $(BTRCC_MACOS_PORTABLE_C)
	@test -f $@ || $(BTRCC_BUILDER) transpile --entry src/compiler/btrc/BtrccMain.btrc --target macos-x86_64 --output $(BTRCC_MACOS_PORTABLE_C)

$(BTRCC_WINDOWS_C).compiler-build: $(BTRCC_WINDOWS_C)
	@test -f $@ || $(BTRCC_BUILDER) transpile --entry src/compiler/btrc/cli/WindowsMain.btrc --target windows-x86_64 --output $(BTRCC_WINDOWS_C)

$(BTRCC_MACOS_C).compiler-build: $(BTRCC_MACOS_C)
	@test -f $@ || $(NIX) sh -eu -c 'target=$$(python3 -c "from src.compiler.python.artifacts.archive import TargetCatalog; print(TargetCatalog().host_target())"); python3 -m src.compiler.build transpile --entry src/compiler/btrc/cli/MacOSMain.btrc --target "$$target" --output "$(BTRCC_MACOS_C)"'

btrcc: $(BTRCC_NATIVE) ## Build the self-hosted compiler for THIS machine -> bin/btrcc

$(BTRCC_NATIVE): $(BTRCC_NATIVE_C) $(BTRCC_NATIVE_C).compiler-build Makefile
	@mkdir -p bin
	$(BTRCC_BUILDER) compile --input $(BTRCC_NATIVE_C) --output $(BTRCC_NATIVE) -- $(HOST_CC) $(NATIVE_CFLAGS) -DBTRC_SINGLE_THREADED=1 -DBTRC_BATCH_FAST_RUNTIME=1 -O2 {input} -o {output} -lm -lpthread
	@echo "Built bin/btrcc (native $$(uname -s) $$(uname -m))"

btrcc-dist: btrcc-macos-arm64 btrcc-macos-x64 btrcc-linux-x64 btrcc-linux-arm64 btrcc-windows-x64 ## Build all relocatable btrcc distributions -> dist/
	@echo "Relocatable btrcc archives:"; find dist -maxdepth 1 -type f \( -name 'btrcc-*.tar.gz' -o -name 'btrcc-*.zip' -o -name 'btrcc-*.sha256' \) -print | LC_ALL=C sort

gpu: ## Build the GPU driver front and the platform's backends into libbtrc_gpu.a
	@$(NIX) bash -c '\
		D=src/runtime/gpu && O=build/stdlib/GPU && mkdir -p "$$O" && \
		archive="$$O/libbtrc_gpu.a" && rm -f "$$archive" && \
		trap "rm -f \"$$archive\"" EXIT && \
		$(CC) $(GPU_THREAD_FLAGS) $(NATIVE_CFLAGS) -O2 -c "$$D/btrc_gpu.c" -o "$$O/btrc_gpu.o" && \
		$(CC) $(GPU_THREAD_FLAGS) $(NATIVE_CFLAGS) -O2 -c "$$D/btrc_gpu_spirv_fuse.c" -o "$$O/btrc_gpu_spirv_fuse.o" && \
		objects=("$$O/btrc_gpu.o" "$$O/btrc_gpu_spirv_fuse.o") && \
		if [ "$$(uname -s)" = Darwin ]; then \
			$(CC) $(GPU_THREAD_FLAGS) $(NATIVE_CFLAGS) -Isrc/runtime/gpu -O2 -c src/stdlib/GPU/Metal/MetalDriver.m -o "$$O/metal_driver.o" && \
			objects+=("$$O/metal_driver.o"); \
		else \
			$(CC) $(GPU_THREAD_FLAGS) $(NATIVE_CFLAGS) -Isrc/runtime/gpu -O2 -c src/stdlib/GPU/Vulkan/VulkanDriver.c -o "$$O/vulkan_driver.o" && \
			$(CC) $(GPU_THREAD_FLAGS) $(NATIVE_CFLAGS) -Isrc/runtime/gpu -O2 -c src/stdlib/GPU/Cuda/CudaDriver.c -o "$$O/cuda_driver.o" && \
			objects+=("$$O/vulkan_driver.o" "$$O/cuda_driver.o"); \
		fi && \
		$(HOST_AR) rcs "$$archive" "$${objects[@]}" && \
		trap - EXIT && echo "Built: $$archive"'

# ─── The suite's self-hosted compiler ───────────────────────────────────────
# One content-addressed cache serves every gate (tests/harness/cache.py):
# `make test` takes its compiler from it through the fixture, and the shard,
# strict-C11 and E40 targets through `btrcc-test`, which builds or reuses the
# tree's compiler there and points build/btrcc-test at it. So `make test`,
# `make test-c11` and every shard of one tree share one build; `bin/btrcc`
# (`make btrcc`) is the product build, which the benchmarks and releases use.
# BTRC_TEST_COMPILER_CACHE names the cache when checkouts share one; the
# default is this checkout's build/test-btrcc. TEST_BTRCC=<path> hands the
# shards a compiler built elsewhere (with `-o btrcc-test` to skip the build).
# The target is a btrcc-* one, not test-*: every test-* target is a pytest
# gate, and the workflows' contract holds a job that runs one to a skip report.
#
# On macOS the shards keep the product build: it is generated from
# cli/MacOSMain.btrc, which composes the SDK digest provider the hosted jobs
# qualify, where the cache holds the portable entry point `make test` uses.
TEST_BTRCC_BUILD := $(if $(filter Darwin,$(shell uname -s)),btrcc,btrcc-test)
TEST_BTRCC := $(if $(filter Darwin,$(shell uname -s)),$(BTRCC_NATIVE),build/btrcc-test/btrcc)
btrcc-test: generated-check
	$(NIX) python3 -m tests.harness.cache ensure

# ─── Test ────────────────────────────────────────────────────────────────────

# The gate has three stages that need nothing from each other but the suite's
# cached compiler: the parallel suite, the frozen boundaries and the bootstrap
# fixed point. They run side by side. Each takes the compiler under the cache's
# lock, so a tree that has none builds it once while the reference-compiler
# tests go on; the boundary check runs it and the bootstrap starts from it,
# where each used to spend the reference build again, one after the other.
# The two side stages are a few processes beside the suite's workers, and their
# few lines of output land between the suite's.
# The E40 bursts follow alone: they qualify timing and own the machine.
# A stage's own prerequisites are met by this target, so its make skips them.
TEST_STAGES := test-suite test-boundaries bootstrap
STAGE_FLAGS := --no-print-directory -o generated-check -o compiler-codegen-check -o gpu
test: generated-check gpu ## Run everything: unit + LSP + debugger + language corpus on BOTH compilers
	$(MAKE) $(STAGE_FLAGS) -j$(words $(TEST_STAGES)) $(TEST_STAGES)
	$(MAKE) $(STAGE_FLAGS) test-e40 E40_BURST_REPETITIONS=$(E40_GATE_BURST_REPETITIONS)

# The suite's longest tests sit together in a few files, and the default
# distribution hands a worker its tests in runs of neighbours: one worker was
# left with minutes of them while the others had finished. An idle worker
# takes waiting tests from a busy one instead (SUITE_DISTRIBUTION).
SUITE_DISTRIBUTION ?= --dist worksteal
# These suites build the optional WebKitGTK client alongside ordinary GUI programs.
ifeq ($(shell uname -s),Linux)
test-suite test-unit test-shard-unit test-native-gui test-shard-gui: private NIX := nix develop .\#embedded-web --command
endif
test-suite: generated-check gpu
	$(NIX) $(PYTEST) tests/ \
		--ignore=tests/unit/btrc/test_bootstrap.py --ignore=tests/targets --skip-report=build/skip-report.json $(PYTEST_ARGS) $(SUITE_DISTRIBUTION) -m "not e40_qualification"
	$(NIX) $(SKIP_GATE) build/skip-report.json

# The fast tier, for the edit loop: every test under tests/unit/python, LSP
# and formatter that needs neither the self-hosted compiler nor a display
# (`--fast`, tests/conftest.py), and one pass of the language corpus through
# the reference compiler. It never builds btrcc or a helper driver, so a stdlib
# edit costs it nothing, and it runs without the session's display, so the GUI
# suites it leaves out cannot reach a desktop. It is not a gate: `make test`
# runs everything here and the rest, and only gates check skips against a
# runner's manifest. Its report (build/skip-report-fast.json, build/junit-fast.xml)
# lists what the tier left to `make test`.
FAST_WORKERS ?= auto
PYTEST_FAST_ARGS ?= -q -rs $(PYTEST_DURATIONS) -n $(FAST_WORKERS) --dist worksteal
test-fast: generated-check ## Fast tier: in-process tests, LSP, formatter and one reference-compiler corpus pass
	$(NIX) env -u DISPLAY -u WAYLAND_DISPLAY $(PYTEST) tests/unit/python/ tests/unit/lsp/ tests/unit/formatter/ tests/harness/runner.py \
		--fast --compilers=python $(addprefix --ignore=,$(NATIVE_GUI_TESTS)) --skip-report=build/skip-report-fast.json $(PYTEST_FAST_ARGS)

# E40 qualifying loads own one serial process. Native macOS runtime still
# requires its explicit hosted opt-in; this target never supplies it. The
# sustained 600-second Linux loads are marked `nightly` as well and run in
# `make test-nightly`; their 10-second diagnostic form stays in the parallel
# suite and the repeated bursts stay here.
# A burst case repeats its burst E40_BURST_REPETITIONS times: 100 is the
# qualification count, which this target, `make test-nightly` and CI's linux-e40
# cells run. `make test` runs every case at E40_GATE_BURST_REPETITIONS, a
# quarter of it: the same 64 cases, both frontends, plain and sanitized, in a
# quarter of the serial wall clock.
E40_BURST_REPETITIONS ?= 100
E40_GATE_BURST_REPETITIONS ?= 25
test-e40: generated-check gpu ## E40 qualifying bursts: one serial process, 100 repetitions a case
	$(NIX) env BTRC_E40_BURST_REPETITIONS=$(E40_BURST_REPETITIONS) .github/ci/virtual-display.sh $(PYTEST) tests/unit/ -m "e40_qualification and not nightly" \
		--skip-report=build/skip-report-e40.json $(PYTEST_SERIAL_ARGS) -n 0
	$(NIX) $(SKIP_GATE) build/skip-report-e40.json

# The nightly set: what is required but too long for every gate. It is a named
# set, not a schedule; nothing runs it on a timer. It holds
#   - the four 600-second Linux E40 loads (both frontends, plain and
#     sanitized), 40 minutes of serial wall clock that `make test` used to
#     spend; CI's linux-e40 cells (`make test-e40-linux`) still run them with
#     their evidence checks;
#   - the repeated E40 bursts at the qualification count of 100, where `make
#     test` repeats each a quarter as often;
#   - the strict-C11 cells at -O1 and -O3 with gcc and clang, which `make
#     test-c11` used to run beside -O0 and -O2.
# CI's nightly is the `extended` tier (.github/ci/tiers.toml), which adds the same C11
# cells to what every push runs.
test-nightly: generated-check gpu ## The nightly set: the 600-second Linux E40 loads, and strict C11 at -O1 and -O3
	$(NIX) .github/ci/virtual-display.sh $(PYTEST) tests/unit/ -m "e40_qualification and nightly" \
		--skip-report=build/skip-report-nightly-e40.json $(PYTEST_SERIAL_ARGS) -n 0
	$(NIX) $(SKIP_GATE) build/skip-report-nightly-e40.json
	$(MAKE) --no-print-directory test-e40 E40_BURST_REPETITIONS=100
	$(MAKE) --no-print-directory test-c11 C11_SET=nightly

# The check's self-hosted "c" and "diagnostics" boundaries run the compiler the
# reference compiler builds from this tree. On Linux that is the suite's cached
# one, so the check runs it instead of building it again; on macOS the shards'
# compiler is the product's host composition, and the check builds its own.
BOUNDARY_BTRCC_BUILD := $(if $(filter Darwin,$(shell uname -s)),,btrcc-test)
BOUNDARY_BTRCC := $(if $(filter Darwin,$(shell uname -s)),,--selfhost-compiler $(TEST_BTRCC))
test-boundaries: generated-check $(BOUNDARY_BTRCC_BUILD)
	$(NIX) python3 -m src.compiler.codegen.main boundary-check --report build/boundary-report.json $(BOUNDARY_BTRCC)

bootstrap: generated-check ## Prove the self-hosted compiler reproduces itself bit-for-bit (fixed point)
	$(NIX) $(PYTEST) tests/unit/btrc/test_bootstrap.py -v --skip-report=build/skip-report-bootstrap.json $(PYTEST_SERIAL_ARGS)
	$(NIX) $(SKIP_GATE) build/skip-report-bootstrap.json

# The strict-C11 cells: the corpus through both compilers, compiled by one C
# compiler at one optimisation level. Every gate runs -O0 and -O2 with gcc and
# clang; -O1 and -O3 are in the nightly set (`make test-nightly`).
#
# The cells of one `test-c11` or `test-c11-compiler` run share their generated
# C (tests/harness/cache.py): it does not depend on the C compiler or its
# flags, so each program is transpiled once per frontend and every further
# cell compiles and runs what the first one generated. A cell run on its own
# (`make test-c11-one`) shares nothing.
C11_COMPILERS := gcc clang
C11_GATE_LEVELS := O0 O2
C11_NIGHTLY_LEVELS := O1 O3
# C11_SET names the levels a run covers: gate, or nightly.
C11_SET ?= gate
C11_LEVELS := $(if $(filter nightly,$(C11_SET)),$(C11_NIGHTLY_LEVELS),$(C11_GATE_LEVELS))
C11_CORPUS_C_ROOT := $(abspath build/corpus-c)
test-c11 test-c11-compiler: export C11_CORPUS_C := $(C11_CORPUS_C_ROOT)
test-c11: generated-check gpu $(TEST_BTRCC_BUILD) ## Strict C11: both compilers with gcc + clang at -O0 and -O2 (-O1 and -O3 are nightly)
	@for cc in $(C11_COMPILERS); do \
		for opt in $(C11_LEVELS); do \
			$(MAKE) --no-print-directory test-c11-one C11_CC=$$cc C11_OPT=$$opt || exit 1; \
		done; \
	done
	@echo "All C11 compliance tests passed (gcc + clang, $(C11_LEVELS))."

# The native-GUI suites: the GUI, tray and provider tests, which the fast tier
# leaves out and CI's GUI shards run (.github/ci/ci.mk). UI and UI2 suites join
# through the filename globs below, so new fixtures do not need individual entries.
NATIVE_GUI_TESTS := $(addprefix tests/unit/python/,test_native_gui_runtime.py test_native_gui_appkit.py \
	test_native_pointer_runtime.py test_native_control_sizing_runtime.py test_native_font_runtime.py \
	test_native_app_runtime.py test_native_tray_runtime.py test_native_linux_providers.py \
	test_native_linux_call_shapes.py test_native_gpu_imports.py test_native_gpu_child.py test_native_gpu_view_configuration.py \
	test_first_party_wayland_window.py \
	test_linux_portal_picker.py test_gui_shared_frame_view.py test_gui_grapheme.py \
	test_gui_line_break.py) $(sort $(wildcard tests/unit/python/test_native_ui_*.py tests/unit/python/test_native_ui2_*.py \
	tests/unit/python/test_wayland_*.py tests/unit/python/test_ui_*_gui.py tests/unit/python/test_ui_*_wayland.py tests/unit/python/test_ui_*_web.py))

generate: ## Regenerate compiler and devex data from the shared specs
	$(NIX) python3 -m src.compiler.codegen.main generate

compiler-codegen-check:
	$(NIX) python3 -m src.compiler.codegen.main check

# Rewrite the stdlib's header descriptions using the pinned target sysroots.
native-headers:
	$(NIX) python3 -m src.compiler.codegen.main native-headers

native-headers-check:
	$(NIX) python3 -m src.compiler.codegen.main native-headers-check

generated-check: compiler-codegen-check native-headers-check ## Check every committed generated source without modifying it

lint: generated-check stdlib-dependencies ## Run generated-policy checks, the stdlib dependency rule and ruff linter
	$(NIX) ruff check --config $(PYPROJECT) $(PYTHON_PATHS)

format: format-btrc ## Format Python and BTRC sources
	$(NIX) ruff format --config $(PYPROJECT) $(PYTHON_PATHS)

format-check: format-btrc-check ## Check Python and BTRC formatting (CI)
	$(NIX) ruff format --check --config $(PYPROJECT) $(PYTHON_PATHS)

BENCH_ARGS ?=
BENCH := python3 -m tests.benchmarks
BENCH_OPTIONS := --btrcc "$(abspath $(BTRCC_NATIVE))" --cc "$(HOST_CC)" --json build/bench/results.json $(BENCH_ARGS)
bench: generated-check btrcc ## Measure compile time, startup, emitted-C size, cc time and generated-code speed
	$(NIX) $(BENCH) run $(BENCH_OPTIONS)

# ─── Documentation (btrcdoc) ────────────────────────────────────────────────
# Build btrcdoc through the reference compiler and its native link plan.
# The check covers every stdlib domain, runs examples and compares the LSP catalog.
BTRCDOC := build/docs/bin/btrcdoc
BTRCDOC_SOURCES := $(shell find src/devex/docgen -type f -name '*.btrc' -print | LC_ALL=C sort)
BTRCDOC_STDLIB := --base src/stdlib --targets src/language/targets.toml
BTRCDOC_CATALOG := src/devex/lsp/catalog/docs.toml
BTRCDOC_COMPILER ?= $(BTRCC_NATIVE)
BTRCDOC_COMPILER_DEP := $(if $(filter $(BTRCC_NATIVE),$(BTRCDOC_COMPILER)),$(BTRCC_NATIVE),$(if $(filter bin/btrcpy,$(BTRCDOC_COMPILER)),build,))
BTRCDOC_COMPILER_ROOTS := src/compiler/btrc src/runtime src/devex

# The link-plan builder as one executable, for btrcdoc's doctests to spawn.
BTRCDOC_NATIVE_PLAN := build/docs/bin/btrc-native-plan

$(BTRCDOC_NATIVE_PLAN): Makefile
	@mkdir -p $(dir $@)
	@printf '%s\n' '#!/bin/sh' 'PYTHONPATH="$(CURDIR)" exec python3 -P -m src.runtime.link_plan.native_plan --cc "$(HOST_CC)" --cxx "$(HOST_CXX)" "$$@"' > $@
	@chmod +x $@

$(BTRCDOC): $(BTRCDOC_SOURCES) $(BTRCC_STDLIB_SOURCES) $(BTRCC_BOOTSTRAP_SOURCES) $(BTRCC_GENERATED_AST) $(BTRCDOC_NATIVE_PLAN)
	$(NIX) python3 -m src.compiler.python.main --emit-link-plan $@.plan.json src/devex/docgen/BtrcdocMain.btrc -o $@.c
	$(NIX) $(BTRCDOC_NATIVE_PLAN) --plan $@.plan.json --generated-c $@.c --output $@

docs: $(BTRCDOC_COMPILER_DEP) $(BTRCDOC) ## Check every stdlib package and build both wikis -> build/docs/
	$(NIX) $(BTRCDOC) check $(BTRCDOC_STDLIB) --compiler $(BTRCDOC_COMPILER) --native-plan $(BTRCDOC_NATIVE_PLAN) --catalog $(BTRCDOC_CATALOG) src/stdlib
	rm -rf build/docs/user build/docs/compiler
	$(NIX) $(BTRCDOC) build --out build/docs/user $(BTRCDOC_STDLIB) src/stdlib
	$(NIX) $(BTRCDOC) build --out build/docs/compiler --kind compiler $(BTRCDOC_COMPILER_ROOTS)

# Rewrite the catalog's strings from every stdlib /// comment, then regenerate
# src/devex/lsp/catalog/generated.py from them and src/language/builtins_docs.toml.
# Run it after documenting stdlib members; `docs` fails until it has been run.
lsp-catalog: $(BTRCDOC) ## Refresh the LSP catalog's documentation from the stdlib's /// comments
	$(NIX) $(BTRCDOC) catalog --out $(BTRCDOC_CATALOG) $(BTRCDOC_STDLIB) src/stdlib
	$(NIX) python3 -m src.compiler.codegen.main generate

# ─── Formatter (btrc-format) ────────────────────────────────────────────────
# btrc-format is a btrc program (src/devex/format) that reads sources with the
# self-hosted compiler's lexer and parser. bin/btrcc compiles it in a few
# seconds. A fresh checkout has no bin/btrcc, so the reference compiler does
# it there, which takes about a minute; it also takes over when a bin/btrcc
# older than the sources fails. The runtime flags are the ones bin/btrcc is
# built with: the single-threaded batch string runtime, which suits a program
# that forks its workers, formats and exits.
BTRC_FORMAT := build/format/bin/btrc-format
BTRC_FORMAT_SOURCES := $(shell find src/devex/format src/compiler/btrc/frontend src/compiler/btrc/generated src/compiler/btrc/lexer src/compiler/btrc/parser src/compiler/btrc/syntax -type f \( -name '*.btrc' -o -name '*.toml' \) -print | LC_ALL=C sort)
BTRC_FORMAT_ENTRY := src/devex/format/Main.btrc
BTRC_FORMAT_RUNTIME := --compile-flag=-DBTRC_SINGLE_THREADED=1 --compile-flag=-DBTRC_BATCH_FAST_RUNTIME=1 --compile-flag=-O2

$(BTRC_FORMAT): $(BTRC_FORMAT_SOURCES) $(BTRCC_STDLIB_SOURCES) $(BTRCC_RUNTIME_SPECS) $(BTRCDOC_NATIVE_PLAN)
	@mkdir -p $(dir $@)
	@if [ -x $(BTRCC_NATIVE) ] && $(NIX) $(BTRCC_NATIVE) --emit-link-plan $@.plan.json $(BTRC_FORMAT_ENTRY) -o $@.c; then \
		echo "Compiled btrc-format with $(BTRCC_NATIVE)"; \
	else \
		echo "Compiling btrc-format with the reference compiler (about a minute)"; \
		$(NIX) python3 -m src.compiler.python.main --strict-imports --emit-link-plan $@.plan.json $(BTRC_FORMAT_ENTRY) -o $@.c; \
	fi
	$(NIX) $(BTRCDOC_NATIVE_PLAN) $(BTRC_FORMAT_RUNTIME) --plan $@.plan.json --generated-c $@.c --output $@

# ─── VSCode Extension ───────────────────────────────────────────────────────

extension: generated-check ## Package VSCode extension (.vsix)
	$(NIX) bash -c 'set -euo pipefail; \
		export BTRC_PACKAGING_PYTHON="$$(command -v python3)"; \
		node src/devex/vscode/packaging/prepare.js; \
		cd build/devex/vscode && npm ci && npm test && npm run package'

# ─── Infrastructure ─────────────────────────────────────────────────────────

linux-ci: ## Run LINUX_CI_TARGETS in the devcontainer, the way Linux CI does
	@.github/ci/linux-ci.sh $(LINUX_CI_TARGETS)

# CI (GitHub sets CI=true) builds the image without Claude Code.
DEVCONTAINER_OUTPUT ?= $(if $(CI),devcontainer-ci,devcontainer)
devcontainer: ## Generate .devcontainer/ and build image (DEVCONTAINER_OUTPUT=devcontainer-ci omits Claude Code)
	@set -e; \
	mkdir -p .devcontainer; \
	nix build .#$(DEVCONTAINER_OUTPUT) --out-link .devcontainer/.result; \
	install -m 644 .devcontainer/.result/devcontainer.json .devcontainer/devcontainer.json; \
	install -m 644 .devcontainer/.result/Containerfile .devcontainer/Containerfile; \
	install -m 644 .devcontainer/.result/bashrc .devcontainer/bashrc; \
	install -m 755 .devcontainer/.result/host.sh .devcontainer/host.sh; \
	rm -f .devcontainer/.result; \
	podman build -f .devcontainer/Containerfile -t btrc-devcontainer:latest .; \
	echo "Done. Image: btrc-devcontainer:latest"

clean: ## Remove all build artifacts
	rm -rf bin/ dist/ .btrc-cache/ .devcontainer/
	rm -rf .pytest_cache/ .ruff_cache/ htmlcov/ .coverage .coverage.* coverage.json coverage.xml
	rm -rf build/generated/ build/devex/vscode/ build/stdlib/ build/out/ build/lib/ build/bdist.*/ build/btrcc/ build/test-btrcc/ build/btrcc-test build/corpus-c/ build/docs/ build/format/ build/python-package/ build/temp.*/
	rm -rf btrc.egg-info/ src/btrc.egg-info/
	find src tests -type d \( -name __pycache__ -o -name .pytest_cache \) -prune -exec rm -rf {} +
	find src tests -type d -name '*.dSYM' -prune -exec rm -rf {} +
	find src tests -type f \( -name '*.pyc' -o -name '*.o' \) -delete

help: ## List the canonical targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(firstword $(MAKEFILE_LIST)) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-26s\033[0m %s\n", $$1, $$2}'

include .github/ci/ci.mk
