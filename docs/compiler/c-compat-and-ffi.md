# C compatibility and FFI

btrc relates to C in two ways. It accepts C syntax in btrc source, so a C
program is close to a btrc program. And it binds existing native libraries
through typed declarations read from their real headers.

## C in btrc source

Most C11 compiles as written: declarations, pointers, structs and unions,
function pointers, `goto` and labels, variable-length arrays, flexible array
members, `#include` and `#define`. The corpus under `tests/corpus/c_compat/`
holds one program per construct, and
`tests/unit/btrc/test_c_compatibility_inventory.py` records, for each
construct, that both compilers accept it.

btrc refuses some valid C on purpose, where a btrc rule and a C rule cannot
both hold. Each refusal has the same diagnostic in both compilers and a test
in `tests/unit/btrc/test_c_compatibility_refusals.py`. The ones a C programmer
meets first:

| C source | btrc's rule |
| --- | --- |
| `int x = (1, 2);` | A parenthesized comma list is a tuple. The comma operator is accepted only in a C `for` header. |
| `strlen(s) == 2` | An ABI-dependent integer (`size_t`, `ptrdiff_t`) does not mix with a built-in integer. Write `(int)strlen(s) == 2`. |
| `bool b = 1;` | An integer does not convert to `bool`. Write `b = n != 0`. |
| `int string = 0;` | Every btrc keyword is reserved, including `string`, `self`, `in`, `keep`, `class` and `new`. |
| `struct Buffer b;` where `Buffer` ends in a flexible array member | Such a struct exists only behind a pointer. |
| `_Atomic int n;`, `double _Complex z;` | Not supported yet. Use `Atomic<T>` for atomics. |

[The known gaps](../specs/known-language-gaps.md) has the complete table, the
supported forms of each construct and the open gaps.
[The C compatibility design](../design/c-compatibility.md) records the
decisions row by row.

### The preprocessor

btrc evaluates `#if`, `#ifdef`, `#ifndef` and `#elif` itself, per file, before
lexing. A condition can test the selected target's predefined macros (from
`src/language/targets.toml`) and the file's own earlier `#define`s. It cannot
test a name that a C header or a compiler flag would define, such as
`PATH_MAX` or `__GNUC__`, because btrc decides before the C compiler runs and
would decide wrongly. Those tests are errors, not silent zeros.

Object-like `#define`s in btrc source are source macros that the compiler
knows about, and strict imports apply to them. `#include` of a C header is
passed through to the generated C.

### Generated C

The output is strict C11 with no compiler extensions. `make test-c11` builds
the corpus output with GCC and Clang at `-O0` and `-O2`, and the nightly set
adds `-O1` and `-O3`. `--freestanding` routes every runtime symbol through
`btrc_rt.h` so the output can target a kernel or firmware
([freestanding](../design/freestanding.md)).

On Windows the generated C still uses POSIX names. Header overlays in
`src/runtime/windows-posix/` supply them over Win32, and
`src/runtime/windows-win32/` holds the runtime's Win32 services. Neither is a
stdlib module.

## Typed native bindings

A `[[native.bindings]]` entry in a package's `btrc.toml` names a header, a
language and the symbols to import, with ownership facts the header cannot
express ([Packages and interop](../user/packages-and-interop.md) shows one).
The path from that entry to generated code:

1. The frontend runs the native header reader on the header, with the real
   target, SDK, language standard and the package's defines and include
   directories. The reader is `src/compiler/native_readers/NativeHeaderReader.cpp`,
   built on Clang; `JavaClassReader.c` does the same for Java classes. The dev
   shell provides both through `BTRC_NATIVE_HEADER_READER` and
   `BTRC_JAVA_CLASS_READER`.
2. The reader reports declarations, records, layouts, enums and ownership
   attributes in the schema of `src/language/native_abi.asdl`. Both compilers
   decode that data with generated models. Results are cached by the inputs
   and the contents of every header read, never by path alone.
3. The imported declarations join the module the binding names. Visibility,
   analysis and types treat them like btrc declarations.
4. IR generation lowers calls, ownership and callbacks. The adapter lowerers
   live under `ir/lowering/native/` in both compilers, one per language (`c`,
   `cpp`, `objc`, `java`, `com`) with a shared boundary owner.
5. Generated btrc translation units stay C11. Where a language needs it, the
   compiler emits a separate adapter unit: one `extern "C"` unit for C++, an
   Objective-C unit for message sends and blocks, JNI glue for Java.

The compiler refuses what it cannot type. An unknown layout, ambiguous
ownership or an API unavailable on the target is a source-mapped error. It
does not erase a type to `void*` or guess a return type.

### Ownership across the boundary

The manifest states who owns what, and the compiler enforces it:

- A unique resource (`ownership = "unique"` with a `release` function) has one
  owner and is released when that owner goes away.
- A reference-counted C resource maps its retain and release functions onto
  btrc's counting.
- A parameter is borrowed for the call unless the binding says the callee
  keeps it.
- A callback is either call-scoped, with its receiver kept alive until the
  native call returns, or stored until an unregister call.

An error thrown in btrc code that C called does not unwind through the C
frames. [Runtime and ARC](runtime-and-arc.md#errors) describes the boundary.
The contracts are in [callback representations](../specs/callbacks.md) and
[native interop ownership](../design/native-interop-ownership.md).

### `@realtime` and native calls

A hosted or native function is callable from `@realtime` code only when its
row in the hosted ABI or its binding says it is safe. A function with no
summary is treated as unsafe.

## The link plan

A program with native inputs cannot be built from one C file. The compiler
therefore produces a link plan: canonical JSON, written by
`--emit-link-plan PATH`, that lists for one target the translation units,
headers, include directories, defines, frameworks, libraries and pkg-config
packages of the modules the program imports. Both compilers write
byte-identical plans.

`src/runtime/link_plan/native_plan.py` (installed as `btrc-native-plan`)
compiles and links from a plan. It compiles generated C and native units at
`-O2` with strict warnings by default; `--optimization` selects a level from 0
to 3, `--object-cache` reuses unchanged objects and `--debug-info` keeps
debugger sources. `--hot-optimization N` compiles hot units at level N
instead: a generated unit whose `#line` sources declare `@realtime`, `@dsp`
or `@gpu` code, and any unit from a file or directory named by `--hot-path`.
With `--workspace-path DIR`, units holding no code from DIR (the standard
library, the runtime) are hot as well.
A manifest cannot add flags or commands, so a plan can be
followed by Make, Nix or CMake without running package-supplied code.

`--target OS-ARCH[-ENV]` selects a row of `targets.toml`, which decides the
`os` and `arch` predicates of every manifest entry and provider. The plan
schema is specified in
[`src/language/package-manifest.md`](../../src/language/package-manifest.md#native-link-plan-schemas).
