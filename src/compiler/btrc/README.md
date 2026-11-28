# Self-hosted btrc compiler

`btrcc` is the production self-hosted implementation of the same six-stage
pipeline as the Python reference compiler. It reads the shared grammar and AST
specifications, resolves the explicit dependency graph, enforces per-file
import visibility, analyzes the program, lowers it to structured IR, and emits
strict C11.

Because btrc has no dynamic downcasts, the self-hosted AST and IR use fat tagged
nodes: one node class per layer, a `kind` tag, and the union of fields needed by
all variants. The AST node source is generated from
[`src/language/ast.asdl`](../../language/ast.asdl); do not edit
[`generated/ast/Node.btrc`](generated/ast/Node.btrc) by hand.

## Application and pipeline ownership

`BtrccMain.btrc` is only the process entry point. `Compiler.btrc` owns the
production application object, `cli/Driver.btrc` owns command-line and process
orchestration, and `pipeline/Pipeline.btrc` owns ordered compilation.
`BtrccOptions` defaults to strict imports before any of those owners can observe
it.

The destination contains exactly 116 `.btrc` files: 113 compiler/generated files
and three stage-inspection tool files. `Compiler.btrc` and
`BtrccMain.btrc` are the only `.btrc` files at this package root.

Each stage exposes one manifest. The manifests record dependency direction and
are the stable navigation surface; implementation leaves are not separate
public stages.

| Domain | Manifest or primary owner |
|---|---|
| Application and command | `Compiler.btrc`, `cli/Driver.btrc`, `pipeline/Stage.btrc` |
| Packages, front end, and visibility | `frontend/Stage.btrc`, `frontend/Packages.btrc`, `frontend/Resolver.btrc`, `frontend/Visibility.btrc` |
| Grammar and lexer | `lexer/Stage.btrc` |
| Parser | `parser/Stage.btrc` |
| Semantic analysis | `analyzer/Stage.btrc`, `analyzer/Analyzer.btrc` |
| IR lowering | `ir/Stage.btrc`, `ir/lowering/Lowerer.btrc`, `ir/lowering/Context.btrc` |
| IR optimization | `ir/optimization/Optimizer.btrc`, `ir/optimization/Cleanup.btrc`, `ir/optimization/JavaAdapters.btrc` |
| C and WGSL emission | `ir/Emitter.btrc`, `ir/gpu/Wgsl.btrc` |

The exact owner packages are `cli/`, `pipeline/`, `syntax/`, `lexer/`,
`frontend/`, `frontend/native/`, `parser/`, `analyzer/`, `analyzer/ownership/`,
`analyzer/validation/`, `ir/`, `ir/runtime/`, `ir/lowering/`,
`ir/lowering/ownership/`, `ir/lowering/native/`, `ir/gpu/`, `ir/optimization/`,
`ir/optimization/exceptions/`, `ir/optimization/setjmp/`, `generated/`, and
`tools/`. The complete 116-file
inventory is recorded in
[`docs/design/compiler-structure.md`](../../../docs/design/compiler-structure.md).

`ir/lowering/` contains the retained context/composition owners and the type,
declaration, generic, function, statement, control-flow, expression, call,
callable, assignment, aggregate, string, and concurrency lowerers. Its
`ownership/` package contains the six ownership lowerers, and its `native/`
package the shared boundary owner and the C, COM, C++, Java and Objective-C
adapter lowerers. Ordinary and generic
paths use these same owners; specialization supplies views rather than a second
lowering stack.

The small `src/compiler/btrc/tools/LexMain.btrc`, `src/compiler/btrc/tools/ParseMain.btrc`, and
`src/compiler/btrc/tools/FrontendMain.btrc` programs are stage-boundary inspection drivers. The
AST catalog `generated/ast/Node.btrc` comes from the one generator,
`src/compiler/codegen/ast.py`.

Runtime C is shared with the Python compiler. `src/runtime/core/manifest.toml`
describes helper metadata and stable order for the pre-authored `core.c`,
`cycles.c`, `mutex.c`, `process.c`, `strings.c`, `threads.c`,
`trycatch.c`, and `gpu.c` assets plus `btrc_rt.h`. Generated immutable rows live
in `generated/runtime/Catalog.btrc`; handwritten lookup, selection, dependency,
and reference behavior lives in `ir/runtime/Catalog.btrc` and
`ir/runtime/References.btrc`. Lowerers and emitters never assemble runtime C.

Reachable top-level `@gpu` functions follow the same checked WGSL and structured
host-dispatch model as the Python compiler. Unsupported GPU syntax fails closed;
unreachable kernels and shader constants are removed by DCE. Pre-submit GPU
failures execute per-invocation C fallbacks, including array outputs. Failures
after a successful submission clean up and terminate without applying a
fallback to partially transferred data.

## Build and verify

The developer build resolves the repository data from `bin/btrcc`'s real path;
release bundles resolve `share/btrc` beside their `bin` directory. Neither mode
uses the current directory as an implicit data source.

Structural audits — exact-tree and stale-path, generation and parse/import
checks, dependency/SCC and loose-behavior audits, and `git diff --check` — are
the first pass on a change. Behavior, parity, corpus, and bootstrap checks all
apply as well; the matrix below is the finish line.

```bash
make btrcc                  # native bin/btrcc
make test-selfhost          # lexer parity
make test-btrc-selfhost     # full shared corpus through btrcc
make bootstrap              # fixed-point self-hosting proof
```

`btrcc --stdlib-dir` prints the active standard-library directory. Set
`BTRC_HOME` to an alternate data root containing `language/grammar.ebnf` and
`stdlib/`; an invalid explicit override fails rather than falling back. The
cross-build targets emit relocatable `.tar.gz`/`.zip` archives and SHA-256
sidecars in `dist/`.

Strict imports are the default. `--strict-imports` explicitly reasserts that
mode; `--relaxed-imports` is the only legacy compatibility opt-out and enables
implicit cross-file visibility plus whole-stdlib composition.

Native-module output keeps its C header include. Compile it with the active
stdlib and relevant module directory on the include path, such as
`-I "$(btrcc --stdlib-dir)" -I "$(btrcc --stdlib-dir)/GUI"`, then link the
module runtime described in that stdlib directory.

`btrcc` resolves strict version-1 local package graphs with dependency-local
aliases, recursive cycle detection, canonical schema-3 locks, and native link
plans. `--target OS-ARCH[-ENV] --emit-link-plan PATH` emits the same plan bytes as
the reference compiler. `btrcc` requires the target explicitly for a
version-1 manifest and fails closed if it is omitted. Git acquisition remains
owned by `btrcpy`; `btrcc`
rejects Git dependencies precisely instead of invoking a shell or accepting an
unpinned checkout. Local path imports remain supported explicitly as
`import ./dep.btrc` or a quoted path, and a package name never falls back to a
same-named local file.

For parser-stage inspection:

```bash
python3 -m src.compiler.python.main \
  src/compiler/btrc/tools/ParseMain.btrc --no-cache -o /tmp/parse.c
cc -std=c11 -pedantic-errors /tmp/parse.c -lm -lpthread -o /tmp/btrcparse
/tmp/btrcparse program.btrc
```

## Parser diagnostics

`Parser.expect()` and generic-close handling record a sticky fatal diagnostic
with line/column and expected/actual token details. `parseProgram()` stops at
that boundary; `src/compiler/btrc/tools/ParseMain.btrc` and `BtrccMain.btrc` report the error and
return nonzero before analysis or IR generation. The built-driver regression
suite is `tests/unit/btrc/test_parser_diagnostics.py`.
