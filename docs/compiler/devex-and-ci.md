# DevEx and CI

The tools around the compilers live in `src/devex/`, the tests in `tests/`,
and everything CI needs in `.github/`. This page covers what each one is, how
to run the gates, and how CI decides what to run.

## Developer tools

| Tool | Location | What it does |
| --- | --- | --- |
| `btrc-format` | `src/devex/format/` | Checks and rewrites `.btrc` files in parallel. A btrc program: it parses with the self-hosted compiler's frontend and proves that the result keeps the same tokens and comments. `src/devex/formatter/` is its Python reference, which the language server also formats with. [Style and exit codes](../devex/formatter.md). |
| `btrc-build` | `src/devex/build/` | Builds, tests, checks, bundles and watches a workspace described by its `btrc.toml`, and moves the btrc flake input and `btrc.lock` pins with `update`. Development builds compile the workspace's own code at `-O0 -g`, and units with `@realtime`, `@dsp` or `@gpu` code, `[build].optimize` packages, the standard library and the runtime at `-O1 -g`; `--release` builds compile at `-O2` without debug info. [Commands and manifest tables](../devex/build.md). |
| `btrc-drive` | `src/devex/driver/` | Drives a live btrc app over its driver socket (`tcp://127.0.0.1:<port>` on Windows): input, screenshots, pixel diffs and telemetry budgets, plus the app's commands, queries, undo, history and command journal. `btrc-drive cuj` runs a journey through commands and through real input and compares the journals. Also an MCP server. [Commands, the command-channel contract and journeys](../devex/drive.md). |
| `btrc-lsp` | `src/devex/lsp/` | The language server: completion, hover, navigation, signature help, document symbols, semantic tokens, code actions, and document and range formatting through the formatter's Python reference. Hover, completion and signature help show a declaration's `///` documentation. Its builtin catalog (`catalog/generated.py`) is generated from the compiler's tables, `catalog/docs.toml` and `src/language/builtins_docs.toml`. |
| Debugger | `src/devex/debug/` | A Debug Adapter Protocol adapter over LLDB. It builds the program with `--debug --emit-link-plan` and the native-plan builder, so breakpoints and stepping follow btrc lines. [Design](../design/debugger.md). |
| VS Code extension | `src/devex/vscode/` | The TextMate grammar, which the unified generator writes from `grammar.ebnf`, format on save, and the launchers for the language server and the debugger. `make extension` packages it. |
| Test kit | `src/devex/testkit/` | btrc helpers for tests: `Check`, `TestDirectory`, `CommandLog`, `OwnedProcess`, and the `Lab`, `Guest` and `Framebuffer` types that NixOS VM tests use. |
| Migration codemod | `src/devex/migrate.py` | `btrc-migrate` rewrites a downstream project's sources and manifests for the standard library's domain layout. |

`btrcdoc` (`src/devex/docgen/`) is a btrc program that reads `///` and `//!`
doc comments and builds two searchable sites, one for the standard library and
one for the self-hosted compiler, runtime and tools. It runs the examples in
doc comments as tests and derives a platform support matrix from each
package's `btrc.toml` providers and `/// @platform` annotations; `btrcdoc
check` fails when a partial or unsupported entry has no explanation. The
`docs/user/` and `docs/compiler/` guides are not in the sites yet.
[Doc comments](../design/doc-comments.md) is the specification.

## The test tree

```text
tests/
  harness/      the corpus runner, the self-hosted compiler cache, skip accounting, GUI and target helpers
  unit/         pytest suites: python/ (reference compiler and tools), btrc/ (self-hosted compiler and
                parity), lsp/, formatter/, debug/, vscode/
  corpus/       language programs by topic, each directory with expected/ golden output
  native/       programs and C harnesses that need a native provider, each with its own pytest driver
  targets/      Android, iOS and Windows executors and their templates
  benchmarks/   programs and scripts that measure compile time and generated-code speed
  fixtures/     frozen compiler boundaries, the C-output parity manifest, shared inputs
```

A corpus program is a PascalCase `.btrc` file. The runner compiles it with
each compiler, builds the C, runs it and compares standard output with
`expected/<Name>.stdout`. A source that another corpus source imports is a
fixture and is not run by itself (`tests/harness/runner.py`).

The harness builds the self-hosted compiler once per source revision and
caches it under `build/test-btrcc/<fingerprint>/`
(`tests/harness/cache.py`). A change to a compiler source, to a
stdlib module the compiler imports, to a shared spec, to a runtime asset or to
the C compiler invalidates it. `BTRC_TEST_COMPILER_CACHE` names a cache
directory several checkouts share, and `BTRC_TEST_BTRCC` reuses a binary you
built.

## Make targets

`make help` prints the canonical targets, which the root `Makefile` defines.
The ones used most:

| Target | Runs |
| --- | --- |
| `make build` | Writes `bin/btrcpy` |
| `make btrcc` | Builds the self-hosted compiler for this machine |
| `make test-fast` | The edit-loop tier: tests that need neither `btrcc` nor a display, and one corpus pass through the reference compiler |
| `make test` | Everything: unit suites, the corpus through both compilers, the boundary check, the bootstrap |
| `make bootstrap` | The self-hosting fixed point |
| `make test-c11` | Strict C11 with GCC and Clang at `-O0` and `-O2` |
| `make test-nightly` | The long-running loads, and strict C11 at `-O1` and `-O3` |
| `make lint` | Generated-source check, the stdlib dependency rule and `ruff` |
| `make format-check` | `ruff format --check` and `btrc-format check` |
| `make generate` | Regenerates compiler and devex data from the shared specs |
| `make generated-check` | Fails if a generated file is stale |
| `make docs` | Builds `btrcdoc`, checks every stdlib package and writes both sites to `build/docs/` |
| `make lsp-catalog` | Rewrites `catalog/docs.toml` from the stdlib's `///` comments and regenerates the LSP catalog |
| `make linux-ci` | Runs the Linux CI targets in the dev container |

Every other target is in `.github/ci/ci.mk`, which the `Makefile` includes, so
it runs as `make <name>` like the rest: CI's shards and cells
(`test-shard-*`, `test-c11-one`, `test-e40-linux`), the per-platform release
builds below, and helper targets that a workflow, a CI script or a test
invokes by name, such as `make test-generate-goldens`, which regenerates the
corpus golden output, and `make coverage`.

Inside `nix develop`, pass `NIX=` so a target does not start a second shell:
`make NIX= test-fast`.

### Skips

A test that cannot run on a host skips, and a green run looks the same either
way. `tests/harness/skips.py` writes a skip report for each run, and the skip
gate compares it with the manifest for the runner in
`.github/ci/expected-skips/`. A skip the manifest does not explain fails the
gate.

On a Linux desktop, run a gate through `.github/ci/headless-gate.sh`. It
removes the session's display from the environment so no test opens a window
on the desktop.

## Release builds of the compiler

`make btrcc` builds `bin/btrcc` for the machine it runs on. The release
targets (`.github/ci/ci.mk`) cross-compile with `zig cc` and write
relocatable, checksummed archives to `dist/`:

```bash
make btrcc-macos-arm64    # also btrcc-macos-x64, btrcc-linux-x64, btrcc-linux-arm64, btrcc-windows-x64
make btrcc-dist           # all five
```

Each archive is compiled from C that the compiler generated for one explicit
target row, never for the build host. `make btrcc-release-c` regenerates that
C for the other architecture of the same operating system and requires the two
to be byte-identical before a bundle is built.

## Binary cache

Downstream projects need `btrcpy`, `btrcc` and `btrc-native-plan` before they
can build anything, so the repository publishes them to a Nix binary cache.
`.github/ci/targets.nix` is the one list of what is cached and for which
systems; `make cache` and `.github/workflows/cache.yml` both read it.
`make cache` builds and signs this host's attributes, and `make cache-serve`
serves the cache over HTTP to other machines. The signing key stays on the
machine that signs.

`nix/attic-cache.nix` provides the declarative NixOS module for hosting a
shared Attic binary cache backed by Cloudflare R2 (for example on a Hetzner
CAX31 instance) so `FRACTAL-NORTH`, `STEAM-DECK-OLED`, macOS workstations and
GitHub Actions share one deduplicated cache instead of relying on Magic Nix
Cache. To activate it on GitHub Actions, set repository variables
`BTRC_CACHE_URL`, `BTRC_CACHE_PUBLIC_KEY` and `BTRC_ATTIC_CACHE`, and
repository secret `ATTIC_TOKEN`.

## Gates on the shared Mac

One machine runs every gate, guest and agent, so heavy work is serialized:

- Heavy gates (`make test`, `make bootstrap`, `make test-c11`) hold the lock
  `~/.cache/btrc/locks/gate`, taken with
  `~/.cache/btrc/tools/withlock.sh gate <command>`, and run from a clone
  outside Google Drive.
- `make bootstrap` and `make test-c11` run alone. At most one other build runs
  beside `make test`.
- Check free disk space before a gate and stop below 80 GB. Prune
  `build/test-btrcc` to the newest 20 fingerprints.

`AGENTS.md` has the complete rules, including locks for benchmarks, guests
and signing.

## CI

The workflows are in `.github/workflows/`: `ci.yml` (Linux), `macos.yml`,
`windows.yml` and `windows-arm64.yml`, the host workflows for Android, iOS
and Windows, `stdlib.yml`, `cache.yml` and `release.yml`.

`.github/ci/tiers.toml` is the tier manifest. `ci.yml`, `macos.yml` and
`windows.yml` each begin with a `scope` job that classifies the event into one
tier and reads the manifest (`.github/ci/tiers.py`) to decide which jobs and
matrix rows run. A job never names its tiers in YAML.

| Tier | When | Runs |
| --- | --- | --- |
| `docs` | A pull request that changes only Markdown no test or tool reads | The static gates |
| `pr` | Any other pull request | Generated, lint and format checks, the unit shard, the corpus directories its paths select, and platform shards whose paths changed |
| `main` | A push to `main`, a pull request that touches the compilers, or a full dispatch | The full matrix |
| `extended` | Nightly | The main matrix plus the remaining C11 cells |
| `release` | A release tag or dispatch | Every hosted job, then one ledger bundle |

Some Markdown is read by tests: `AGENTS.md`, every `README.md`, and several
documents under `docs/design/`. A change to one of those is not a `docs`-tier
change. `TEST_READ_MARKDOWN` in `ci.yml` is the list, and
`tests/unit/python/test_ci_workflow_contracts.py` checks it against what the
tests read.

### What gates

Every job a plan lists gates its run. No job in `.github/workflows/` carries
`continue-on-error`, and the manifest refuses a `report_only` row, so a shard
cannot be scheduled and left advisory. This covers the Wayland GUI partitions
and their union check, the Linux E40 cells, the Windows and Android
`target-corpus` rows, and the iOS simulator corpus step.

Three steps of `ci.yml` keep `continue-on-error`. Each runs `chmod` in the
container after the tests so the runner can read the evidence the uploads
after it keep, and the step that decides the job has already run.
`tests/unit/python/test_ci_workflow_contracts.py` lists them (`QUIET_STEPS`)
and fails on any other.

What still does not fail a job, by design:

- An evidence upload with `if-no-files-found: warn` or `ignore`: a missing
  file does not fail the upload. A skip report is gated by the recipe or step
  that wrote it.
- The `skip-reports` job of `ci.yml` and `macos.yml`, which only names the
  reports a lost shard never uploaded. The shard's own job has failed.
- A corpus cross-build step (`target-corpus-build`, and the iOS simulator
  build). A program that fails to build is recorded as a failed result, and
  the run step that follows fails on it. The build step itself fails only on
  a runner error.
- `cache.yml` without its signing secret: it builds and does not publish.

### GPU lanes

Three hosted lanes run the GPU backend tests. Each is a job whose `tests`
globs in `.github/ci/tiers.toml` are its whole selection, so a new test file
joins its lane by its name. `python3 .github/ci/tiers.py --workflow ci.yml
--tests gpu-spirv` prints what a lane selects.

| Job | Runner | Selects | Runs in |
| --- | --- | --- | --- |
| `ci.yml` `gpu-spirv` | `ubuntu-latest` | `tests/unit/python/test_gpu_spirv*.py` | The dev shell, with `spirv-val` from the flake's nixpkgs on `PATH` |
| `ci.yml` `gpu-vulkan` | `ubuntu-latest` | `tests/unit/python/test_gpu_vulkan*.py` | The dev shell under `.github/ci/virtual-display.sh`, which selects Mesa's software driver (lavapipe) |
| `macos.yml` `gpu-metal` | `macos-latest` | `tests/unit/python/test_gpu_metal*.py` | The dev shell, on the runner's Metal device |

Each lane runs in the `main`, `extended` and `release` tiers, and on a pull
request that changes one of its own test files. A compiler or runtime change
is already the `main` tier. Each ends with the skip gate against its hosted
runner's manifest (`linux-hosted`, `macos-hosted`), so a test that skips
because the validator, the driver or the device is missing fails the lane. A
hosted macOS image has a virtual GPU; a Metal test it cannot run needs a
`hardware` rule in `macos-hosted.json` that names the acceptance Mac before
that skip passes.

While no tracked file matches a lane's globs, its job prints a warning and
runs nothing. `UNMATCHED_SELECTORS` in
`tests/unit/python/test_ci_workflow_contracts.py` lists each such glob with
its reason. That test fails as soon as a file matches, so the entry is
removed when the tests land, and from then on a glob that matches nothing
fails the test.

### Open lanes

Two lanes need hardware that no GitHub-hosted runner has. They are not in
the workflows, and `test_no_job_asks_for_a_self_hosted_runner` keeps it that
way until someone registers a runner and decides to add them. Each would be a
job like the hosted lanes, with a `tests` entry in `tiers.toml`, a
`[[hardware]]` entry for its runner and an expected-skips manifest for that
runner.

NVIDIA CUDA, on a self-hosted Linux runner with an NVIDIA GPU and driver:

```yaml
  gpu-cuda:
    needs: scope
    if: contains(fromJSON(needs.scope.outputs.plan).jobs, 'gpu-cuda')
    runs-on: [self-hosted, linux, x64, nvidia]
    timeout-minutes: 60
    env:
      BTRC_TEST_RUNNER: linux-nvidia
    steps:
      - uses: actions/checkout@<pinned commit>
      - name: Select the lane's tests
        id: select
        run: |
          tests=$(python3 .github/ci/tiers.py --workflow "$CI_WORKFLOW" --tests gpu-cuda | tr '\n' ' ')
          echo "tests=$tests" >> "$GITHUB_OUTPUT"
      - name: Record the driver and the device
        run: nvidia-smi
      - name: Run the lane's tests on the NVIDIA device
        env:
          TESTS: ${{ steps.select.outputs.tests }}
        run: nix develop --command python3 -m pytest -c src/compiler/python/pyproject.toml --rootdir=. -q -rs $TESTS --skip-report=build/skip-report-gpu-cuda.json
      - name: Gate the lane's skips
        run: nix develop --command python3 -m tests.harness.skips skip-gate build/skip-report-gpu-cuda.json
      - name: Retain the skip report
        if: always()
        uses: actions/upload-artifact@<pinned commit>
        with:
          name: skip-report-ci-gpu-cuda
          path: build/skip-report*.json
          if-no-files-found: warn
```

```toml
[[jobs]]
workflow = "ci.yml"
job = "gpu-cuda"
tiers = ["main", "extended", "release"]
tests = ["tests/unit/python/test_gpu_cuda*.py"]
reports = ["skip-report"]
```

Vulkan on a real driver, on a self-hosted Linux or Windows runner with a
GPU. It runs the files `gpu-vulkan` runs, without the wrapper that selects
lavapipe, so the loader picks the machine's own driver:

```yaml
  gpu-vulkan-hardware:
    needs: scope
    if: contains(fromJSON(needs.scope.outputs.plan).jobs, 'gpu-vulkan-hardware')
    runs-on: [self-hosted, linux, x64, vulkan]
    timeout-minutes: 60
    env:
      BTRC_TEST_RUNNER: linux
    steps:
      - uses: actions/checkout@<pinned commit>
      - name: Select the lane's tests
        id: select
        run: |
          tests=$(python3 .github/ci/tiers.py --workflow "$CI_WORKFLOW" --tests gpu-vulkan-hardware | tr '\n' ' ')
          echo "tests=$tests" >> "$GITHUB_OUTPUT"
      - name: Record the driver and the device
        run: nix shell --inputs-from . nixpkgs#vulkan-tools --command vulkaninfo --summary
      - name: Run the lane's tests on the machine's driver
        env:
          TESTS: ${{ steps.select.outputs.tests }}
        run: nix develop --command python3 -m pytest -c src/compiler/python/pyproject.toml --rootdir=. -q -rs $TESTS --skip-report=build/skip-report-gpu-vulkan-hardware.json
      - name: Gate the lane's skips
        run: nix develop --command python3 -m tests.harness.skips skip-gate build/skip-report-gpu-vulkan-hardware.json
      - name: Retain the skip report
        if: always()
        uses: actions/upload-artifact@<pinned commit>
        with:
          name: skip-report-ci-gpu-vulkan-hardware
          path: build/skip-report*.json
          if-no-files-found: warn
```

```toml
[[jobs]]
workflow = "ci.yml"
job = "gpu-vulkan-hardware"
tiers = ["main", "extended", "release"]
tests = ["tests/unit/python/test_gpu_vulkan*.py"]
reports = ["skip-report"]
```

Before either is added: register the runner, add its name to `RUNNERS` in
`tests/harness/skips.py` if it is new (`linux-nvidia` above is not one yet),
write its expected-skips manifest, and add the job to `NOT_LOCAL` or give it
a `local` platform. A self-hosted runner must not run pull requests from
forks.

A job that names `local = "<platform>"` in the manifest can be reproduced on
one of the owner's machines. `.github/ci/local.py` derives
`.github/ci/local.json` from those jobs, and a pass recorded there stands in
for the job in CI.

`.github/ci/toolchain.py` reads the pinned versions in
[`docs/design/platform-toolchain-matrix.md`](../design/platform-toolchain-matrix.md).
`.github/ci/targets.nix` lists what CI and `make cache` build for the binary
cache.
