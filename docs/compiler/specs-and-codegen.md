# Specs and code generation

Both compilers read the same machine-readable specifications. A generator
turns each one into data for the Python compiler and data for the self-hosted
compiler, so a keyword, an AST field or a hosted C name is written once.

## The specifications

All of them live in `src/language/`, except the runtime manifest.

| File | Defines |
| --- | --- |
| `grammar.ebnf` | `@lexical`: the keyword and operator tables, operators longest first. `@syntax`: the grammar rules, as a readable specification that the hand-written parsers follow. |
| `ast.asdl` | Every AST node as a Zephyr ASDL sum or product type. The field names are the API the analyzer, IR generation, the language server and the tests use. |
| `native_abi.asdl` | The data model for what the native header reader reports: declarations, records and interfaces of a C, C++ or Objective-C header. |
| `hosted_abi.toml` | The hosted C names the compilers know (`size_t`, `printf` and their neighbours), which target lacks which name, and compiler limits such as generic nesting depth. |
| `targets.toml` | The 11 compilation targets, the predefined macros that `#if` evaluates for each, and the reserved and foreign macro names. |
| `intrinsic_effects.toml` | For each intrinsic method, its C callee and whether `@realtime` code may call it. |
| `src/runtime/core/manifest.toml` | The runtime helpers: their names, order, dependencies and the libc calls a freestanding build must supply. |

`src/language/package-manifest.md` specifies `btrc.toml`. It is prose, and
both compilers implement its validator by hand.

## The generator

`src/compiler/codegen/` is one Python package with one entry point:

```bash
python3 -m src.compiler.codegen.main generate   # rewrite every generated file
python3 -m src.compiler.codegen.main check      # fail if any is stale
```

`make compiler-codegen-generate` and `make generated-check` run them. `lint`,
`build` and the test targets depend on `generated-check`.

| Generator | Reads | Writes |
| --- | --- | --- |
| `asdl.py`, `ast.py` | `ast.asdl` | `src/compiler/python/syntax/ast/generated.py`, `src/compiler/btrc/generated/ast/Node.btrc` |
| `asdl.py` | `native_abi.asdl` | `src/compiler/python/abi/native_generated.py`, `src/compiler/btrc/generated/native_abi/Models.btrc` |
| `hosted_abi.py` | `hosted_abi.toml`, `targets.toml` | `src/compiler/python/abi/generated.py`, `src/compiler/btrc/generated/hosted_abi/Tables.btrc` |
| `runtime.py`, `intrinsic_effects.py` | the runtime manifest, `intrinsic_effects.toml` | `src/compiler/python/runtime/generated.py`, `src/compiler/btrc/generated/runtime/Catalog.btrc` |
| `stdlib_symbols.py` | `src/stdlib` | `src/stdlib/btrc.symbols` |
| `builtins.py` | the stdlib manifests and the compiler's builtin tables | `src/devex/lsp/catalog/generated.py` |
| `unicode/` | Unicode data | `src/stdlib/Core/Text/Unicode/GraphemeData.h`, `LineBreakData.h` |

Never edit a generated file. Change the specification or the generator and
regenerate.

## What generated code may contain

Generated modules hold data and schema declarations. Lookup, validation,
selection and rendering belong to a handwritten owner in each compiler. For
example, `generated/runtime/Catalog.btrc` holds the helper rows, and
`ir/runtime/Catalog.btrc` decides which helpers a program needs.

There is one exception. `generated/ast/Node.btrc` also carries generated
accessors for the lazily allocated list fields named in `_LAZY_LIST_FIELDS`
in `src/compiler/codegen/ast.py`. Those accessors own that storage's
allocation and nothing else.

The canonical AST printer is handwritten (`AstCanonicalRenderer` in
`syntax/Identity.btrc`), and the generator check verifies that it covers every
ASDL constructor and field.

## One name, two spellings

A specification names each field once, in snake_case. The generator renders
it in the convention of the language it emits: `generated.py` keeps
snake_case and the `.btrc` catalogs use camelCase. A field `is_gpu` reaches
the Python compiler as `is_gpu` and the self-hosted compiler as `isGpu`.

Handwritten code follows its own language as well. Every `.btrc` file spells
what it owns in camelCase with PascalCase types, and every `.btrc` file name
is PascalCase. Names that belong to C keep their C spelling.
`tests/unit/btrc/test_naming_convention_contract.py` checks each tracked
source.

## The hosted ABI and its families

`hosted_abi.toml` says, for each target, which `[platform]` names its C
library does not declare. Targets of one operating-system family lack almost
the same names, so the file is factored by family: a `[[platform_families]]`
table lists what every member lacks, and a target row lists only what its
family chain does not already cover. Each compiler's `HostedAbiRepository`
expands a row along its chain when it is asked for a target's set.

Do not edit that section, or its `family` and `parent` keys, by hand. The
`fold-platform` operation merges a row that the hosted-platform extractor
wrote and moves rows between families without changing what any other target
lacks:

```bash
python3 -m src.compiler.codegen.main fold-platform --fragment row.toml
```

[The family design](../design/hosted-abi-families.md) is the contract, and
[the target contract](../design/platform-target-contract.md) covers how
targets flow through both compilers, the header reader and the caches.

## Frozen boundaries

`tests/fixtures/compiler_boundaries/manifest.toml` freezes the output of each
stage for a set of sources: tokens, AST, IR and C, per compiler. The
`boundary-check` operation recomputes them and compares:

```bash
python3 -m src.compiler.codegen.main boundary-check
```

A change that alters a boundary on purpose re-records the fixture in the same
commit, so the diff shows what moved.

## Adding a language feature

1. Add the keyword or operator to `grammar.ebnf` and the node or field to
   `ast.asdl`.
2. Regenerate.
3. Implement the feature in the parser, analyzer and IR generation of both
   compilers. The emitter changes only if a new IR node needs printing.
4. Add corpus programs under `tests/corpus/` with golden output, and run them
   through both compilers.
