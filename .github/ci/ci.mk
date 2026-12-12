# CI's make targets, included by the root Makefile.
#
# The root Makefile defines the canonical targets, the ones `make help`
# lists. This file holds the rest: the shards and cells each hosted job runs,
# the per-platform release builds, and the helper targets that workflows,
# .github/ci scripts, .github/ci/local.json and tests invoke by name. A target
# here keeps its name and its recipe; nothing here carries `##` help text.
# Variables the root file defines (NIX, PYTEST, SKIP_GATE, TEST_BTRCC,
# NATIVE_GUI_TESTS, the btrcc build variables) are in scope here because the
# include is that file's last line. Two settings that span both files stay
# there, each in one line: which suites run in the embedded-web shell on
# Linux, and the generated C that the strict-C11 cells of one run share.

.PHONY: wheel btrcc-release-c btrcc-release-c-linux btrcc-release-c-macos \
        btrcc-macos-arm64 btrcc-macos-x64 btrcc-linux-x64 btrcc-linux-arm64 btrcc-windows-x64 test-windows \
        test-unit test-btrc-selfhost test-boundaries-observed coverage \
        test-e40-linux test-e40-macos test-c11-compiler test-c11-one \
        test-shard-unit test-native-gui test-shard-gui test-shard-gui-macos \
        test-shard-btrc test-shard-corpus-python test-shard-corpus-btrc test-shard-bootstrap \
        skip-gate test-generate-goldens stdlib-dependencies format-btrc format-btrc-check \
        bench-check bench-baseline bench-regression perf-budget perf-self \
        proofs-cbmc proofs-concurrency proofs-z3 proofs-fuzz cache cache-serve

# ─── Release builds ─────────────────────────────────────────────────────────

# The wheel alone; `make package` builds the sdist and the wheel.
wheel: generated-check
	rm -rf build/lib/ build/bdist.*/ build/python-package/ btrc.egg-info/ src/btrc.egg-info/
	rm -f dist/btrc-*.whl dist/btrc-*.tar.gz
	$(NIX) python3 -m src.compiler.build stage-package build/python-package
	$(NIX) python3 -m build --wheel --no-isolation --outdir dist build/python-package
	$(NIX) $(WHEEL_CHECK) dist/btrc-*.whl $(WHEEL_REQUIRED)

# Each portable C file is generated for one LP64 desktop row and
# cross-compiled for every architecture of its operating system, so the
# release gate regenerates it for the other row and requires byte identity; a
# row whose C differs needs its own release C file
# (platform-target-contract.md §1.8). The Linux and macOS rows differ (their
# stdlib providers do), so each has its own file. A stamp per checked row keeps
# the check incremental: it reruns only when the C file or its inputs change.
BTRCC_RELEASE_C_ROOT := $(BTRCC_BUILD_ROOT)/release-c
# $(call btrcc_row_identity,C file,row label)
define btrcc_row_identity
	@mkdir -p $(BTRCC_RELEASE_C_ROOT)
	$(BTRCC_BUILDER) transpile --entry src/compiler/btrc/BtrccMain.btrc --target $(2) --output $(BTRCC_RELEASE_C_ROOT)/$(2).c
	@cmp -s $(1) $(BTRCC_RELEASE_C_ROOT)/$(2).c || { echo "error: $(1) differs for $(2); that row needs its own release C file" >&2; exit 1; }
	@touch $@
endef

$(BTRCC_RELEASE_C_ROOT)/linux-aarch64.ok: $(BTRCC_C) $(BTRCC_INPUTS) | generated-check
	$(call btrcc_row_identity,$(BTRCC_C),linux-aarch64)

$(BTRCC_RELEASE_C_ROOT)/macos-aarch64.ok: $(BTRCC_MACOS_PORTABLE_C) $(BTRCC_INPUTS) | generated-check
	$(call btrcc_row_identity,$(BTRCC_MACOS_PORTABLE_C),macos-aarch64)

btrcc-release-c: btrcc-release-c-linux btrcc-release-c-macos

btrcc-release-c-linux: $(BTRCC_RELEASE_C_ROOT)/linux-aarch64.ok

btrcc-release-c-macos: $(BTRCC_RELEASE_C_ROOT)/macos-aarch64.ok

btrcc-macos-arm64: btrcc-release-c-macos $(BTRCC_MACOS_PORTABLE_C).compiler-build
	@mkdir -p $(BTRCC_BUILD_ROOT)/macos-arm64 dist
	@if [ -e dist/btrcc-macos-arm64 ] && [ ! -d dist/btrcc-macos-arm64 ]; then rm -f dist/btrcc-macos-arm64; fi
	$(BTRCC_BUILDER) compile --input $(BTRCC_MACOS_PORTABLE_C) --output $(BTRCC_BUILD_ROOT)/macos-arm64/btrcc -- $(ZIG) cc -target aarch64-macos $(NATIVE_CFLAGS) -O2 {input} -o {output} -lm
	$(BTRCC_BUNDLER) --binary $(BTRCC_BUILD_ROOT)/macos-arm64/btrcc --target macos-arm64 --output-dir dist --source-root .

btrcc-macos-x64: btrcc-release-c-macos $(BTRCC_MACOS_PORTABLE_C).compiler-build
	@mkdir -p $(BTRCC_BUILD_ROOT)/macos-x64 dist
	@if [ -e dist/btrcc-macos-x64 ] && [ ! -d dist/btrcc-macos-x64 ]; then rm -f dist/btrcc-macos-x64; fi
	$(BTRCC_BUILDER) compile --input $(BTRCC_MACOS_PORTABLE_C) --output $(BTRCC_BUILD_ROOT)/macos-x64/btrcc -- $(ZIG) cc -target x86_64-macos $(NATIVE_CFLAGS) -O2 {input} -o {output} -lm
	$(BTRCC_BUNDLER) --binary $(BTRCC_BUILD_ROOT)/macos-x64/btrcc --target macos-x64 --output-dir dist --source-root .

btrcc-linux-x64: btrcc-release-c-linux $(BTRCC_C).compiler-build
	@mkdir -p $(BTRCC_BUILD_ROOT)/linux-x64 dist
	@if [ -e dist/btrcc-linux-x64 ] && [ ! -d dist/btrcc-linux-x64 ]; then rm -f dist/btrcc-linux-x64; fi
	$(BTRCC_BUILDER) compile --input $(BTRCC_C) --output $(BTRCC_BUILD_ROOT)/linux-x64/btrcc -- $(ZIG) cc -target x86_64-linux-gnu $(NATIVE_CFLAGS) -O2 {input} -o {output} -lm
	$(BTRCC_BUNDLER) --binary $(BTRCC_BUILD_ROOT)/linux-x64/btrcc --target linux-x64 --output-dir dist --source-root .

btrcc-linux-arm64: btrcc-release-c-linux $(BTRCC_C).compiler-build
	@mkdir -p $(BTRCC_BUILD_ROOT)/linux-arm64 dist
	@if [ -e dist/btrcc-linux-arm64 ] && [ ! -d dist/btrcc-linux-arm64 ]; then rm -f dist/btrcc-linux-arm64; fi
	$(BTRCC_BUILDER) compile --input $(BTRCC_C) --output $(BTRCC_BUILD_ROOT)/linux-arm64/btrcc -- $(ZIG) cc -target aarch64-linux-gnu $(NATIVE_CFLAGS) -O2 {input} -o {output} -lm
	$(BTRCC_BUNDLER) --binary $(BTRCC_BUILD_ROOT)/linux-arm64/btrcc --target linux-arm64 --output-dir dist --source-root .

btrcc-windows-x64: $(BTRCC_WINDOWS_C) $(BTRCC_WINDOWS_C).compiler-build
	@mkdir -p $(BTRCC_BUILD_ROOT)/windows-x64 dist
	@rm -f dist/btrcc-windows-x64.exe
	@if [ -e dist/btrcc-windows-x64 ] && [ ! -d dist/btrcc-windows-x64 ]; then rm -f dist/btrcc-windows-x64; fi
	$(BTRCC_BUILDER) compile --input $(BTRCC_WINDOWS_C) --output $(BTRCC_BUILD_ROOT)/windows-x64/btrcc.exe -- $(ZIG) cc -target x86_64-windows-gnu $(NATIVE_CFLAGS) -O2 $(WIN_COMPAT) {input} -o {output} -lm
	$(BTRCC_BUNDLER) --binary $(BTRCC_BUILD_ROOT)/windows-x64/btrcc.exe --target windows-x64 --output-dir dist --source-root .

# Lightweight Windows test env: build the btrcc bundle + a sample btrc program
# to .exe (proves the whole Windows toolchain path end-to-end on ANY host), then run
# the sample under wine if available (Linux/CI), skipping execution gracefully
# elsewhere (e.g. Apple Silicon, where x86_64 wine isn't readily available).
WIN_SAMPLE := tests/corpus/strings/BracesInCodeGen.btrc
WIN_PATH_SAMPLE := tests/corpus/stdlib/PathWindowsLexical.btrc
test-windows: btrcc-windows-x64
	@mkdir -p dist
	@echo "==> cross-compiling sample btrc program to a Windows .exe"
	$(NIX) python3 -m src.compiler.python.main $(WIN_SAMPLE) --no-cache --target windows-x86_64 -o dist/win_sample.c
	$(ZIG) cc -target x86_64-windows-gnu $(NATIVE_CFLAGS) -O2 $(WIN_COMPAT) dist/win_sample.c -o dist/win_sample.exe -lm
	@echo "    built dist/win_sample.exe"
	$(NIX) python3 -m src.compiler.python.main $(WIN_PATH_SAMPLE) --no-cache --target windows-x86_64 -o dist/win_paths.c
	$(ZIG) cc -target x86_64-windows-gnu $(NATIVE_CFLAGS) -O2 -I src/runtime/core -I src/runtime/windows-win32 -c src/runtime/windows-win32/windows_os.c -o $(BTRCC_BUILD_ROOT)/windows-x64/windows_os.o
	$(ZIG) cc -target x86_64-windows-gnu $(NATIVE_CFLAGS) -O2 $(WIN_COMPAT) dist/win_paths.c $(BTRCC_BUILD_ROOT)/windows-x64/windows_os.o -o dist/win_paths.exe -lm -lkernel32 -ladvapi32
	@echo "    built dist/win_paths.exe"
	@if command -v wine64 >/dev/null 2>&1; then WINE=wine64; \
	elif command -v wine >/dev/null 2>&1; then WINE=wine; else WINE=; fi; \
	if [ -n "$$WINE" ]; then \
	  echo "==> running sample under $$WINE"; \
	  out=$$($$WINE dist/win_sample.exe 2>/dev/null); echo "    $$out"; \
	  paths=$$($$WINE dist/win_paths.exe 2>/dev/null); echo "    $$paths"; \
	  echo "$$out" | grep -q "^PASS:" && echo "$$paths" | grep -q "^PASS:" \
	    && echo "PASS: test-windows (ran on Windows via $$WINE)" \
	    || { echo "FAIL: test-windows (unexpected sample output)"; exit 1; }; \
	else \
	  echo "==> wine not available; cross-compile succeeded (execution skipped)"; \
	  echo "SKIP: test-windows execution (install wine, or run on Windows/CI to execute)"; \
	fi

# ─── Narrower runs and checks ───────────────────────────────────────────────
# Parts of what the canonical targets cover, each kept because a workflow, a
# CI script or a test invokes it by name.

test-unit: generated-check
	$(NIX) $(PYTEST) tests/unit/ --ignore=tests/unit/btrc $(PYTEST_ARGS) -m "not e40_qualification"

test-btrc-selfhost: generated-check
	$(NIX) $(PYTEST) tests/harness/runner.py --compilers=btrc tests/unit/btrc/ \
		--ignore=tests/unit/btrc/test_bootstrap.py $(PYTEST_ARGS)

test-boundaries-observed: generated-check
	$(NIX) python3 -m src.compiler.codegen.main boundary-check --require-observed

# Line coverage of the standard library and of both compilers: one command,
# one report (build/coverage/report.md, and report.json beside it). It is the
# fast tier run once more with every corpus program built for gcov and
# coverage.py watching the reference compiler, then the corpus through a
# self-hosted compiler built for gcov (tests/harness/runner.py says what each
# number is and what it leaves out). It needs gcc and its gcov, and is not a
# gate: a test that fails under instrumentation stops it before the report.
COVERAGE_DIR := build/coverage
coverage: generated-check gpu
	$(NIX) python3 -m tests.harness.runner coverage census --output $(COVERAGE_DIR) --workers $(PYTEST_WORKERS)
	$(NIX) env -u DISPLAY -u WAYLAND_DISPLAY BTRC_TEST_LINE_COVERAGE="$(abspath $(COVERAGE_DIR))/lines" \
		$(PYTEST) tests/unit/python/ tests/unit/lsp/ tests/unit/formatter/ tests/harness/runner.py \
		--fast --compilers=python $(addprefix --ignore=,$(NATIVE_GUI_TESTS)) \
		--cov=src/compiler/python --cov-report=json:$(COVERAGE_DIR)/reference.json --cov-report= \
		-q -n $(PYTEST_WORKERS) --dist worksteal
	$(NIX) python3 -m tests.harness.runner coverage selfhost-build --output $(COVERAGE_DIR)
	$(NIX) env BTRC_TEST_BTRCC="$(abspath $(COVERAGE_DIR))/btrcc/btrcc" \
		$(PYTEST) tests/harness/runner.py --compilers=btrc -q -n $(PYTEST_WORKERS) --dist worksteal
	$(NIX) python3 -m tests.harness.runner coverage report --output $(COVERAGE_DIR)

test-generate-goldens: generated-check
	$(NIX) python3 -m tests.harness.runner generate-expected

stdlib-dependencies:
	$(NIX) python3 -m tests.harness.native check
	$(NIX) python3 -m tests.harness.native report --check

# The BTRC half of `make format` and `make format-check`: the checkout's own
# build of the compiled formatter, which needs nothing from the dev shell to run.
format-btrc: $(BTRC_FORMAT)
	$(BTRC_FORMAT) write $(BTRC_FORMAT_EXCLUDES) $(BTRC_FORMAT_PATHS)

format-btrc-check: $(BTRC_FORMAT)
	$(BTRC_FORMAT) check $(BTRC_FORMAT_EXCLUDES) $(BTRC_FORMAT_PATHS)

# ─── E40 cells ──────────────────────────────────────────────────────────────

E40_FRONTEND ?= python
E40_VARIANT ?= plain
E40_SESSION ?= wayland
E40_CELL := $(E40_SESSION)-$(E40_FRONTEND)-$(E40_VARIANT)
E40_BTRCC = $(if $(filter selfhost,$(E40_FRONTEND)),BTRC_TEST_BTRCC="$(abspath $(TEST_BTRCC))")
E40_BTRCC_BUILD = $(if $(filter selfhost,$(E40_FRONTEND)),$(TEST_BTRCC_BUILD))

test-e40-linux: generated-check gpu $(E40_BTRCC_BUILD)
	$(NIX) env $(E40_BTRCC) BTRC_VIRTUAL_DISPLAY=$(E40_SESSION) .github/ci/virtual-display.sh \
		python3 -m tests.harness.gui e40 --frontend $(E40_FRONTEND) --variant $(E40_VARIANT) --session $(E40_SESSION)
	$(NIX) $(SKIP_GATE) build/skip-report-e40-$(E40_CELL).json

# The hosted workflow supplies both admission variables. A local invocation
# never acquires visibility merely by choosing this target.
test-e40-macos: generated-check gpu $(E40_BTRCC_BUILD)
	$(NIX) env $(E40_BTRCC) python3 -m tests.harness.gui e40 --provider macos --frontend $(E40_FRONTEND) --variant $(E40_VARIANT)
	$(NIX) $(SKIP_GATE) build/skip-report-e40-macos-$(E40_FRONTEND)-$(E40_VARIANT).json

# ─── CI shards ──────────────────────────────────────────────────────────────
# One parallel CI job each; together they cover exactly what `test` and
# `test-c11` cover. Each takes the suite's self-host compiler ($(TEST_BTRCC))
# and hands it to every test through BTRC_TEST_BTRCC, so a shard that sets
# BTRC_CC for the programs under test does not build a second compiler with it.
# `env` because the shard recipes run this through $(NIX): `nix develop
# --command` execs its arguments without a shell, so a bare VAR=value would
# be taken as the program to run. With NIX= (CI in the devcontainer) env is
# a harmless no-op.
SHARD_BTRCC := env BTRC_TEST_BTRCC="$(abspath $(TEST_BTRCC))"

test-shard-unit: generated-check gpu $(TEST_BTRCC_BUILD)
	$(NIX) $(SHARD_BTRCC) $(PYTEST) tests/ \
		--ignore=tests/unit/btrc --ignore=tests/harness/runner.py --ignore=tests/targets --skip-report=build/skip-report-unit.json $(UNIT_GUI_ARGS) $(if $(UNIT_PARTITION),--unit-partition=$(UNIT_PARTITION)) $(PYTEST_ARGS) -m "not e40_qualification"
	$(NIX) $(SKIP_GATE) build/skip-report-unit.json

# The planner delegates only to complete required platform partitions and
# their union check. Standalone unit runs keep the full selection.
UNIT_GUI_DELEGATED ?= 0
UNIT_GUI_ARGS = $(if $(filter 1,$(UNIT_GUI_DELEGATED)),$(addprefix --ignore=,$(NATIVE_GUI_TESTS)))

# The focused native-GUI gate (ui-0-focused-gate): the root Makefile's
# NATIVE_GUI_TESTS alone, for CI's focus=native-gui dispatch. On Linux it runs
# under .github/ci/virtual-display.sh, which keeps an existing display.
test-native-gui: generated-check $(TEST_BTRCC_BUILD)
	$(NIX) $(SHARD_BTRCC) .github/ci/virtual-display.sh $(PYTEST) $(NATIVE_GUI_TESTS) --skip-report=build/skip-report-native-gui.json $(PYTEST_ARGS) -m "not e40_qualification"
	$(NIX) $(SKIP_GATE) build/skip-report-native-gui.json

# Hosted macOS splits the same complete selection across isolated runners.
# The standalone test-native-gui target above still executes every selected test.
MACOS_GUI_DIR = build/macos-gui/macos-$(GUI_PARTITION)
test-shard-gui-macos: generated-check $(TEST_BTRCC_BUILD)
	$(NIX) $(SHARD_BTRCC) python3 -m tests.harness.gui run --session macos --index $(GUI_PARTITION) --count $(GUI_PARTITIONS) \
		--output $(MACOS_GUI_DIR) --skip-report build/skip-report-native-gui-macos-$(GUI_PARTITION).json \
		--selectors $(NATIVE_GUI_TESTS) -- $(PYTEST_ARGS) -n $(PYTEST_WORKERS) -m "not e40_qualification"
	$(NIX) $(SKIP_GATE) build/skip-report-native-gui-macos-$(GUI_PARTITION).json

# The Linux GUI and audio CI shard (PLAN Stage 31, qualification-ci-linux-gui-audio):
# the focused gate runs inside one private headless session per display
# protocol (GUI_SESSION=x11|wayland), with Mesa's lavapipe as the GPU adapter.
# The audio suite supplies its own PCM and Pulse peers. The session's bus also carries
# `python3 -m tests.harness.gui status-notifier-watcher`, a stand-in StatusNotifierWatcher, so the
# Linux tray provider registers its item here instead of skipping.
# `python3 -m tests.harness.gui session-evidence` dumps the session's AT-SPI tree to
# build/linux-gui/<session>/atspi.json, and pytest's working directories stay
# under build/linux-gui for CI to keep.
GUI_SESSION ?= wayland
GUI_PARTITION ?= 0
GUI_PARTITIONS ?= 1
# Native execution already holds one display lease. A single worker also keeps
# compile-only cases from competing with the large sanitized provider builds.
GUI_PYTEST_WORKERS ?= 1
GUI_CELL := $(GUI_SESSION)-$(GUI_PARTITION)
GUI_SHARD_DIR := build/linux-gui/$(GUI_CELL)
GUI_SHARD_TESTS := $(NATIVE_GUI_TESTS)

test-shard-gui: generated-check gpu $(TEST_BTRCC_BUILD)
	$(NIX) $(SHARD_BTRCC) BTRC_TEST_RUNNER=linux-devcontainer .github/ci/headless-session.sh --$(GUI_SESSION) -- \
		python3 -m tests.harness.gui status-notifier-watcher -- python3 -m tests.harness.gui session-evidence --output $(GUI_SHARD_DIR) -- \
		python3 -m tests.harness.gui run --session $(GUI_SESSION) --index $(GUI_PARTITION) --count $(GUI_PARTITIONS) \
		--output $(GUI_SHARD_DIR) --skip-report build/skip-report-gui-$(GUI_CELL).json \
		--selectors $(GUI_SHARD_TESTS) -- $(PYTEST_ARGS) -n $(GUI_PYTEST_WORKERS) -m "not e40_qualification"
	$(NIX) $(SKIP_GATE) build/skip-report-gui-$(GUI_CELL).json

test-shard-btrc: generated-check gpu $(TEST_BTRCC_BUILD)
	$(NIX) $(SHARD_BTRCC) $(PYTEST) tests/unit/btrc/ \
		--ignore=tests/unit/btrc/test_bootstrap.py --skip-report=build/skip-report-btrc.json $(PYTEST_ARGS)
	$(NIX) $(SKIP_GATE) build/skip-report-btrc.json

test-shard-corpus-python: generated-check gpu
	$(NIX) $(PYTEST) tests/harness/runner.py --compilers=python --skip-report=build/skip-report-corpus-python.json $(PYTEST_ARGS)
	$(NIX) $(SKIP_GATE) build/skip-report-corpus-python.json

test-shard-corpus-btrc: generated-check gpu $(TEST_BTRCC_BUILD)
	$(NIX) $(SHARD_BTRCC) $(PYTEST) tests/harness/runner.py --compilers=btrc \
		--skip-report=build/skip-report-corpus-btrc.json $(PYTEST_ARGS)
	$(NIX) $(SKIP_GATE) build/skip-report-corpus-btrc.json

test-shard-bootstrap: generated-check test-boundaries gpu bootstrap

# One C compiler's cells in sequence, sharing their generated C: a CI row.
test-c11-compiler: generated-check gpu $(TEST_BTRCC_BUILD)
	@for opt in $(C11_LEVELS); do \
		$(MAKE) --no-print-directory test-c11-one C11_CC=$(C11_CC) C11_OPT=$$opt || exit 1; \
	done

C11_CC ?= gcc
C11_OPT ?= O2
test-c11-one: generated-check gpu $(TEST_BTRCC_BUILD)
	$(NIX) bash -c '\
		echo "=== $(C11_CC) -std=c11 -$(C11_OPT) ===" && \
		$(SHARD_BTRCC) BTRC_CC=$(C11_CC) $(if $(C11_CORPUS_C),BTRC_TEST_CORPUS_C="$(C11_CORPUS_C)") \
			BTRC_CFLAGS="-std=c11 -pedantic-errors -Wall -Wextra -Werror -$(C11_OPT)" \
			$(PYTEST) tests/harness/runner.py --compilers=python,btrc \
			--skip-report=build/skip-report-c11-$(C11_CC)-$(C11_OPT).json $(PYTEST_ARGS)'
	$(NIX) $(SKIP_GATE) build/skip-report-c11-$(C11_CC)-$(C11_OPT).json

SKIP_REPORTS ?= build/skip-report.json
skip-gate:
	$(NIX) $(SKIP_GATE) --list $(SKIP_REPORTS)

# ─── Benchmarks and profiles ────────────────────────────────────────────────

bench-check: generated-check btrcc
	$(NIX) $(BENCH) check $(BENCH_OPTIONS)
	$(NIX) python3 -m tests.benchmarks.regression --self-test

BENCH_BASELINE ?=
BENCH_CURRENT ?=
bench-regression:
	@if [ -n "$(BENCH_BASELINE)" ] && [ -n "$(BENCH_CURRENT)" ]; then \
		$(NIX) python3 -m tests.benchmarks.regression --baseline "$(BENCH_BASELINE)" --current "$(BENCH_CURRENT)"; \
	else \
		$(NIX) python3 -m tests.benchmarks.regression --self-test; \
	fi

FUZZ_SEEDS ?= 25
proofs-cbmc: generated-check
	$(NIX) python3 tests/proofs/cbmc/run_cbmc.py --c11-smoke --cc "$(HOST_CC)"

proofs-concurrency:
	$(NIX) python3 tests/proofs/genmc/run_genmc.py --cc "$(HOST_CC)"

proofs-z3: generated-check
	$(NIX) python3 tests/proofs/z3/contract_verifier.py
	$(NIX) python3 tests/proofs/z3/opt_validator.py --self-test

proofs-fuzz: generated-check $(TEST_BTRCC_BUILD)
	$(NIX) python3 tests/proofs/fuzz/diff_fuzz.py --seeds $(FUZZ_SEEDS) --btrcc "$(abspath $(TEST_BTRCC))" --cc "$(HOST_CC)"

bench-baseline: generated-check btrcc
	$(NIX) $(BENCH) baseline $(BENCH_OPTIONS)

BUDGET_BENCH := python3 -m tests.benchmarks.budget_bench
BUDGET_BENCH_ARGS ?=
BUDGET_BENCH_OUT ?= build/perf/budget
BTRSMITH ?= ../btrsmith
BUDGET_BENCH_OPTIONS = --btrcc "$(abspath $(BTRCC_NATIVE))" --workspace "$(BTRSMITH)"
perf-budget: btrcc
	$(NIX) $(BUDGET_BENCH) $(BUDGET_BENCH_OPTIONS) --out "$(BUDGET_BENCH_OUT)" $(BUDGET_BENCH_ARGS)

# One program's cold build through both compilers, by phase and peak memory,
# then the native build of the result (tests/benchmarks/perf.py; used by perf-self).
PERF := python3 -m tests.benchmarks.perf
PERF_ARGS ?=
PERF_OPTIONS := --btrcc "$(abspath $(BTRCC_NATIVE))" --cc "$(HOST_CC)" --cxx "$(HOST_CXX)" $(PERF_ARGS)

perf-self: btrcc
	$(NIX) $(PERF) src/compiler/btrc/BtrccMain.btrc --json build/perf/self.json $(PERF_OPTIONS)

# ─── Binary cache ───────────────────────────────────────────────────────────

CACHE_DIR ?= $(or $(XDG_CACHE_HOME),$(HOME)/.cache)/nix-cache
PORT ?= 8080
cache:
	sh .github/ci/cache-publish.sh

cache-serve:
	@printf 'serving %s on port %s; substituter: http://%s.local:%s\n' "$(CACHE_DIR)" "$(PORT)" "$$(hostname)" "$(PORT)"
	@python3 -m http.server "$(PORT)" --directory "$(CACHE_DIR)"
