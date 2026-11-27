# DevEx and CI

The tools around the compilers live in `src/devex/`, the tests in `tests/`,
and everything CI needs in `.github/`. This page covers what each one is, how
to run the gates, and how CI decides what to run.

## Developer tools

| Tool | Location | What it does |
| --- | --- | --- |
| `btrc-format` | `src/devex/formatter/` | Checks and rewrites `.btrc` files. It parses with the compiler frontend and proves that the result keeps the same tokens and comments. [Style and exit codes](../devex/formatter.md). |
| `btrc-lsp` | `src/devex/lsp/` | The language server: completion, hover, navigation, signature help, document symbols, semantic tokens and code actions. Its builtin catalog (`catalog/generated.py`) is generated from the compiler's tables. |
| Debugger | `src/devex/debug/` | A Debug Adapter Protocol adapter over LLDB. It builds the program with `--debug` so breakpoints and stepping follow btrc lines. [Design](../design/debugger.md). |
| VS Code extension | `src/devex/vscode/` | The grammar, and the launchers for the language server and the debugger. `make extension` packages it. |
| Test kit | `src/devex/testkit/` | btrc helpers for tests: `Check`, `TestDirectory`, `CommandLog`, `OwnedProcess`, and the `Lab`, `Guest` and `Framebuffer` types that NixOS VM tests use. |
| Migration codemod | `src/devex/migrate.py` | `btrc-migrate` rewrites a downstream project's sources and manifests for the standard library's domain layout. |

`btrcdoc` (`src/devex/docgen/`) is designed and not written yet. It will be a
btrc program that reads `///` and `//!` doc comments, builds two searchable
sites from them and from `docs/user/` and `docs/compiler/`, runs the examples
in doc comments as tests, and derives a platform support matrix from each
package's `btrc.toml` providers and `/// @platform` annotations. `btrcdoc
check` will fail when a partial or unsupported entry has no explanation.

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
fixture and is not run by itself (`tests/harness/corpus_files.py`).

The harness builds the self-hosted compiler once per source revision and
caches it under `build/test-btrcc/<fingerprint>/`
(`tests/harness/selfhost_cache.py`). A change to a compiler source, to a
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

A job that names `local = "<platform>"` in the manifest can be reproduced on
one of the owner's machines. `.github/ci/local.py` derives
`.github/ci/local.json` from those jobs, and a pass recorded there stands in
for the job in CI.

`.github/ci/toolchain.py` reads the pinned versions in
[`docs/design/platform-toolchain-matrix.md`](../design/platform-toolchain-matrix.md).
`.github/ci/targets.nix` lists what CI and `make cache` build for the binary
cache.
