# Compiler architecture

btrc has two compilers that implement one pipeline. `src/compiler/python/` is
the reference compiler (`btrcpy`). `src/compiler/btrc/` is the same compiler
written in btrc (`btrcc`), which the reference compiler builds and which can
then build itself. Both are driven by the shared specifications in
`src/language/`.

## The six stages

```text
source.btrc
   | 1. Lexer        token stream          keywords and operators from grammar.ebnf
   | 2. Parser       typed AST             node classes generated from ast.asdl
   | 3. Analyzer     checked AST           scopes, types, generic instances
   | 4. IR Gen       IR tree               all lowering happens here
   | 5. Optimizer    optimized IR tree     reachability, cleanup, effect analysis
   | 6. Emitter      C11 (or a shader)     formatting only
   v
output.c
```

| Stage | Python owner | Self-hosted owner |
| --- | --- | --- |
| Lexer | `lexer/lexer.py` | `lexer/` |
| Parser | `parser/parser.py` | `parser/` |
| Analyzer | `analyzer/` | `analyzer/`, `analyzer/ownership/`, `analyzer/validation/` |
| IR Gen | `ir/lowering/`, `ir/nodes.py` | `ir/lowering/`, `ir/Model.btrc` |
| Optimizer | `ir/optimization/`, `ir/verifier.py` | `ir/optimization/` |
| Emitter | `backend/c_emitter.py`, `backend/wgsl_emitter.py` | `ir/Emitter.btrc`, `ir/gpu/` |

Before the lexer runs, a frontend resolves the program: it reads `btrc.toml`
manifests, follows imports, evaluates `#if` against the target, reads native
headers that bindings name, and checks strict import visibility
(`frontend/` in both compilers).

### Lexer

The lexer builds its keyword table and operator trie from the `@lexical`
section of `src/language/grammar.ebnf` when it starts. No keyword or operator
list exists anywhere else in either compiler.

### Parser

The parser is hand-written recursive descent. It produces AST nodes whose
classes are generated from `src/language/ast.asdl`, and it resolves the
ambiguities a C-like grammar has: a generic `<` against a comparison, a cast
against a parenthesized expression, `for x in` against a C `for`, a tuple type
against a parenthesized group.

### Analyzer

The analyzer makes two passes: it registers declarations, then analyzes
bodies. It infers `var` types, checks access and inheritance, collects the
generic instances the program needs, decides ownership of managed values,
follows null checks for warnings, and validates `@realtime` and `@gpu`
functions.

### IR Gen

IR generation walks the checked AST and builds an `IRModule` of structured
nodes (`IRIf`, `IRCall`, `IRFor`, `IRBinOp` and so on). Every translation from
a btrc construct to a C construct happens in this stage and in no other:

- a class becomes a struct and free functions that take `self`;
- each generic instance becomes its own copy;
- `new` and scope exit become allocation, retains and releases;
- `for x in` becomes an indexed loop, an f-string a formatted buffer, a
  lambda a static function and a capture struct;
- `throw`, `try` and `catch` become explicit control flow;
- operators on classes and methods on strings and collections become calls.

IR generation never produces C text. Runtime helpers are written ahead of
time as C under `src/runtime/core/`, and lowering selects them by name from a
generated catalog.

### Optimizer

The optimizer computes one reachability graph over functions and globals and
removes what the program does not reach: functions, globals, runtime helpers,
GPU kernels, `extern` declarations and typed C declarations. It also works
out which functions can throw, so that code that cannot throw carries no
error handling, normalizes unused parameters and re-selects the runtime
helpers the remaining code needs. `--no-dce` keeps
everything for inspection.

### Emitter

The emitter is a tree walk that prints each IR node as C11. It makes no
decision about meaning. The GPU emitters print shader source from the GPU IR
under the same rule ([GPU IR and backends](gpu-ir-and-backends.md)).

## Looking at each stage

`--emit-tokens`, `--emit-ast`, `--emit-ir` and `--emit-optimized-ir` print a
stage's output and stop. `src/compiler/btrc/tools/` holds three small programs
that expose the self-hosted lexer, parser and frontend the same way, so tests
can compare the two compilers stage by stage.

## Two compilers, one behavior

Every language feature lands in both compilers. They must accept the same
programs, report the same diagnostics, and, for the programs in the C-output
parity manifest (`tests/fixtures/c_output_parity/`), emit byte-identical C.
The corpus under `tests/corpus/` runs through both, and
`tests/fixtures/compiler_boundaries/` freezes the tokens, AST, IR and C of a
set of sources as a contract.

The exact file inventory of both compilers, with the owner of each file, is
normative in [`docs/design/compiler-structure.md`](../design/compiler-structure.md)
and checked by `tests/unit/python/test_python_compiler_structure.py` and
`tests/unit/btrc/test_compiler_structure_contract.py`.

Behavior belongs to the class that owns its stage or domain. Neither compiler
has loose module-level behavior functions, and generated modules hold data
only.

## Self-hosting

```text
btrcpy(btrcc source) -> btrcc1
btrcc1(btrcc source) -> btrcc2
btrcc2(btrcc source) -> btrcc3
```

`make bootstrap` requires stages 2 and 3 to produce identical C, byte for
byte. That fixed point shows the self-built compiler reproduces itself.
`BtrccMain.btrc` is the portable Unix entry point; `cli/WindowsMain.btrc` and
`cli/MacOSMain.btrc` compose the Windows and macOS hosts around the same
driver. [The self-hosting design](../design/self-hosting.md) has the details.

## Units and caches

By default the compiler writes one C file. `--emit-units PREFIX` splits the
output into several translation units, and `--module-units` lowers and emits
one unit per source compilation group, on `--jobs N` worker processes. The
bootstrap proves its fixed point in this mode, so the C compiler works on the
units in parallel ([separate compilation](../design/separate-compilation.md)).
Without `--module-units`, `--jobs N` runs read-only per-function analyses on N
workers: btrcc's body analysis, and btrcpy's ARC parameter escape analysis and
error-return protocol check. btrcpy forks for these only when `--jobs` asks;
the C is the same for every worker count.

Both compilers cache complete emitted generations and publish outputs
atomically under directory locks. `BTRC_CACHE_DIR` moves the cache and
`--no-cache` bypasses it
([artifact publication](../design/artifact-publication.md)).

## Related pages

- [Specs and code generation](specs-and-codegen.md)
- [Runtime and ARC](runtime-and-arc.md)
- [C compatibility and FFI](c-compat-and-ffi.md)
- [GPU IR and backends](gpu-ir-and-backends.md)
- [DevEx and CI](devex-and-ci.md)
