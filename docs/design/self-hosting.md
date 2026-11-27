# Self-hosted compiler

The repository has two implementations of one language pipeline:

- `src/compiler/python/` is the reference implementation and bootstrap compiler.
- `src/compiler/btrc/` is the self-hosted implementation used by `btrcc`.

Both consume `src/language/grammar.ebnf` and `src/language/ast.asdl`, then run
lexer, parser, analyzer, IR generation, optimization, and C emission. Language
tests share the same source fixtures and golden runtime output.

The self-hosted destination is an exact 104-file `.btrc` inventory: 101
compiler/generated files and three stage-inspection tool files. At the package
root, `Compiler.btrc` is the public application object and `BtrccMain.btrc` is
the portable Unix process entry point. `cli/WindowsMain.btrc` composes the
Windows host without Unix SDK scanning; `cli/MacOSMain.btrc` composes the
Unix reader and a managed native artifact digest provider for native macOS
builds. The file-by-file inventory is recorded
in [Compiler Structure](compiler-structure.md).

## Bootstrap contract

The Python compiler creates stage 1, which then builds two self-hosted stages:

```text
btrcpy(btrcc source) -> btrcc1
btrcc1(btrcc source) -> btrcc2
btrcc2(btrcc source) -> btrcc3.c
```

`tests/unit/btrc/test_bootstrap.py` requires `btrcc2.c == btrcc3.c` byte for
byte. This fixed point proves that the self-built compiler reproduces itself;
the same suite also compiles and runs a representative program with the
self-built binary.

Bootstrap stages use an explicit compiler-host target from `TargetCatalog`.
On macOS with a configured SDK reader, the harness selects `cli/MacOSMain.btrc`;
without that reader it preserves the portable entry. Native `make btrcc` and
the macOS Nix package select the accelerated entry. Cross-release C continues
to use the portable Unix entry, avoiding a new SDK dependency on cross hosts.
The compiler's host selection does not force a target on programs it compiles.

## Stage contracts

| Stage | Self-host modules | Output |
|---|---|---|
| Package graph | `frontend/Packages.btrc` | strict lock and native link plan |
| Grammar/lexer | `syntax/Grammar.btrc`, `syntax/Tokens.btrc`, `lexer/Lexer.btrc` | token stream |
| Parser | `parser/Parser.btrc` | fat tagged `Node` AST |
| Analyzer | `analyzer/Stage.btrc`, `analyzer/Analyzer.btrc` | symbol/type/generic metadata |
| IR generation | `ir/Model.btrc`, `ir/lowering/Lowerer.btrc` | structured fat tagged IR |
| Optimization | `ir/optimization/Optimizer.btrc` | reachable, normalized IR |
| C emission | `ir/Emitter.btrc` | strict C11 text |

The frontend package composes imports and the standard library through
`frontend/Resolver.btrc`; `frontend/Packages.btrc` owns recursive local package
graphs, schema-3 locks, and native plans, with source I/O, stdlib, and
visibility retained by their sibling owners.
`BtrccMain.btrc` is the thin production entry point; `cli/Driver.btrc` owns
the command. The small lexer, parser, and front-end drivers under `tools/`
exist for stage-boundary inspection.

The package ownership is exact:

- `pipeline/` contains the imports-only stage manifest, the mutable option and
  result transports for one compilation (`pipeline/Models.btrc`),
  `CompilerPipeline`, and `ModuleUnitCompiler`.
- `syntax/`, `lexer/`, `frontend/`, and `parser/` own the complete front end;
  parser source-macro definitions remain with the parser.
- `analyzer/` owns semantic composition, declarations, types, expressions,
  generics, operators, hosted ABI, source macros, GPU policy, and realtime-effect
  proof;
  `analyzer/ownership/` owns managed values and cycles, while
  `analyzer/validation/` contains one validator composition owner and ten
  focused domain validators.
- `ir/` owns the imports-only stage manifest, complete structured model,
  `CEmitter`, and `RuntimeUnitState` (runtime linkage across emitted units);
  `ir/runtime/` owns catalog selection and reference collection.
- `ir/lowering/` contains source reachability, `LoweringContext`, `IRLowerer`,
  `CallableFlowState`, and the type, declaration, generic, function, statement, control-flow, expression, call,
  callable, assignment, aggregate, string, and concurrency lowerers. Its
  `ownership/` package contains the six ownership-specific lowerers.
- `ir/gpu/` owns WGSL rendering and GPU pipeline planning;
  `ir/optimization/` owns reachability/normalization, cleanup validation, the
  structured-IR realtime backstop, and the two setjmp analysis/safety owners.
- `generated/` contains the generated AST, hosted-ABI, native-ABI, and runtime
  catalogs. They are data/schema declarations, except that `Node.btrc` also
  carries the generated accessors of its lazily allocated list fields.
  `tools/` contains the three stage-inspection entry points (`LexMain`,
  `ParseMain`, `FrontendMain`).

Stage manifests contain imports only. Concrete leaves own behavior, and public
class names remain globally unique because directories do not create btrc
namespaces.

## Fat tagged nodes

btrc does not provide the Python implementation's dynamic `isinstance`-style
AST traversal. Its generated AST therefore uses one `Node` class with a `kind`
tag and the union of fields needed by every ASDL variant. The IR follows the
same representation. Dispatch is explicit and lowering remains isolated in IR
generation; the emitter only formats structured IR.

`src/compiler/btrc/generated/ast/Node.btrc` is generated from
`src/language/ast.asdl` by `src/compiler/codegen/ast.py`.
`make compiler-codegen-generate` regenerates and validates it. Never edit the generated
node file directly.

## Shared runtime contract

`src/runtime/core/manifest.toml` describes helper names, dependencies, headers,
features, source markers, and deterministic order for the shared pre-authored
runtime assets: `core.c`, `collections.c`, `cycles.c`, `mutex.c`, `process.c`,
`strings.c`, `threads.c`, `trycatch.c`, `gpu.c`, and `btrc_rt.h`.
`src/compiler/btrc/generated/runtime/Catalog.btrc` contains generated rows
with public fields that consumers treat as read-only by convention; `ir/runtime/Catalog.btrc` and `ir/runtime/References.btrc` retain query,
selection, dependency, and reference behavior. Lowering and C emission do not
assemble runtime source.

## Verification

Structural audits come first on any change: exact-tree and stale-path,
generated-source checks, parse/import and dependency/SCC checks, loose-behavior
audits, and `git diff --check`. Corpus, parity, bootstrap, and broad correctness
runs all apply too — the mandatory final matrix is:

```bash
make test-selfhost          # lexer parity
make test-btrc-selfhost     # shared language corpus through btrcc
make bootstrap              # self-hosted fixed point
make test-c11               # GCC/Clang optimization matrix, warnings as errors
```

The unified runner is `tests/harness/runner.py`; `--compilers=python,btrc` selects
both implementations. Compiler failure is always a failure—there is no legacy
runner that converts unsupported self-host cases into skips.

## Parser diagnostics

The self-host parser records the first failed token expectation with its
line/column and expected/actual token, then unwinds to `parseProgram()` without
process termination in token helpers. Both parser-stage and production drivers
report the diagnostic, return nonzero, and stop before analysis or IR
generation. `tests/unit/btrc/test_parser_diagnostics.py` exercises the built
drivers on invalid and valid source.
