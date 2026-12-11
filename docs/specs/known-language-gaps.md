# Known language gaps

These are language features the grammar/spec permits (or the docs imply) but the
reference Python compiler and self-hosted compiler do not yet implement safely.
The historical numbering is retained so fixes and tests can refer to a stable
gap ID.

## Open gaps

### A program's free function retypes a stdlib call to a C function of the same name

A source function may shadow a hosted C name in the program's own files.
Inside the stdlib the call keeps its C binding: the generated C calls the C
function and names the program's function `__btrc_source_<name>`. For a
hosted name with a signature in the hosted ABI tables (`close`, `pipe`,
`socket`) the analyzer types that call from the tables, and this works.

A reserved hosted name with no signature in those tables (`connect`,
`recvmsg`) gets its type from the native header declaration in the global
function table. A free function of the same name in the program replaces that
entry, so the stdlib's call takes the program's parameter and return types.
Both compilers then reject the stdlib file:

```btrc
// Linux. Library.Interop.DBus's transport calls the C library's connect.
import Library.Interop.DBus;

DBusConnection? connect() { return DBusConnection.session(); }

int main() { return connect() == null ? 1 : 0; }
```

The reference compiler reports, among others:

```text
error: Cannot assign 'DBusConnection' to 'int'
  --> src/stdlib/Interop/DBus/Linux/DBusTransportProvider.btrc:365:3
```

and `btrcc` reports, for the call at line 328:

```text
error: Initializer for 'status' cannot persist a managed value as a raw representation; ...
```

Renaming the program's function (`sessionBus`) avoids it, and both
compilers then emit the same C. The fix is to keep a native
header declaration and a source function of the same name apart in the
function table, so stdlib code types the call from the declaration it binds.

### Names that windows.h defines as macros break Windows builds

MinGW-w64's `minwindef.h`, which every `#include <windows.h>` reaches,
defines `near`, `far` and `cdecl` as empty object-like macros and `pascal`
as `__stdcall`. A native header that includes `windows.h` (on Windows,
`Interop/Callback/Callback.h` does, so most programs reach it) makes every
later `near` or `far` in the generated C vanish. A function, parameter or
local with one of these names then fails to compile for `windows-x86_64`
with both compilers. `tests/corpus/gpu/UIGPURenderer.btrc` declares
`bool near(RGBA* color, ...)`, and its compile-only Windows build fails:

```text
program.c:62886:11: error: redefinition of 'RGBA' as different kind of symbol
```

The GPU track renamed a shader parameter `near` to `nearer` for the same
reason. The fix is for the C emitter of both compilers to end the hosted
include prologue with

```c
#ifdef _WIN32
#undef near
#undef far
#undef pascal
#undef cdecl
#endif
```

after the last native include, so no system header comes after it. MinGW
defines `FAR` and `NEAR` empty on their own, so they need nothing; MSVC
defines them as `far` and `near`, so the block would also redefine `FAR` and
`NEAR` as empty where they are defined. The forced-include
`btrc_win_compat.h` cannot do it alone: it is read before `windows.h`, and
including `minwindef.h` there to undefine the names first would bring in
`winnt.h` and the `min` and `max` macros for every Windows unit. The fix
changes the emitted C, so it lands with a rebuilt `btrcc`, plus a corpus
program with a function and a parameter named `near` and `far`, compiled for
`windows-x86_64` by both compilers.

## Tooling gaps

The language server applies package-qualified type names
([imports](imports.md#types-with-the-same-name-in-different-packages)) to
the open file's program. It cannot report a qualified name whose module the
open file does not reach at all, because it composes only what the open file
imports; the compiler reports that from the entry point.

## Intentional syntax limits

Multi-dimensional fixed arrays (`int grid[2][3]`, historical gap 9) are not
part of the current language grammar or ASDL: a declaration has one optional
array suffix and `TypeExpr` has one `array_size`. Both parsers now reject a
second dimension explicitly instead of silently producing a partial AST. Adding
multiple dimensions would be a language/specification change, not a missing
implementation of the current grammar.

Grammar keywords are reserved and cannot be used as source identifiers. Code
generators escape schema field names that collide with those keywords, but that
internal escaping does not create quoted identifiers in the language.

`override` is an optional checked method modifier: write
`public override int value() { ... }`. It requires a compatible method in a
parent class, including an ancestor reached through intermediate classes.
The existing signature and static/instance checks apply, and class dispatch
remains static. It can follow `abstract` and precedes execution and ownership
modifiers. Constructors, fields, properties and methods that only implement
an interface cannot use it. Existing overrides without the modifier remain
valid.

`auto` is a declaration storage class, as in `auto int count = 0;`. It is
allowed on block-scope objects and C-for initializers, uses the existing
prefix qualifier syntax, and does not change the generated C. It cannot
declare a parameter, field, function, typedef or file-scope object, or appear
in a type name. Type inference still uses `var`.

`register` is allowed on block-scope objects and parameters. It requires a
scalar plain C value or raw pointer; arrays, records and managed references
are refused. Taking the object's address or capturing it in a lambda or
`spawn` is also refused. It is emitted as C `register` and does not affect
function signature compatibility.

`goto name;` and `name:` labels are supported within a callable. Labels have
a separate namespace from variables, and each lambda has its own labels.
Labels may precede declarations, occur consecutively or end a block. A jump
may target its own block or an enclosing block; entering a nested block,
crossing a try/catch/finally boundary, or leaving a parallel loop is refused.
A forward jump cannot skip a variable-length or managed declaration, or a
plain automatic declaration used on a path reachable from its target.
See [the goto rules](../design/c-goto-labels.md) for the diagnostic contracts.

Tuple element names such as `_0` and `_1` are ordinary postfix members, and
`value.1.0` selects twice: digits after a `.` lex as a field index alone, so
the next `.` is a selector, not a fraction. A `.` after an operand never starts
a floating constant (`t.5` is field 5), while `.5`, `5.` and `1.e5` elsewhere
are C11 floating constants. A spaced or parenthesized numeric literal has no
members (`5 .f` and `(5).x` are refused with `Numeric literal '5' has no field
...`).

BTRC specifies no fixed expression nesting limit. The parsers use an explicit
stack for grouped binary expressions, assignment chains and unary prefixes.
The reference parser has a 2,200-level grouped-expression regression. Numeric
binary lowering and binary C emission also use explicit stacks. Other compiler
passes still depend on the process stack.

The self-hosted compiler uses the stack its host provides. Unix module workers
fork from a single-threaded process. The reference compiler has a 40,000-frame recursion limit and reports
`expression or declaration nested too deeply to compile` if it is reached.
The compiler parity test covers left and right nesting at 2,000 levels in
both compilers. Depths beyond that still need end-to-end qualification.

Exceptions carry string messages. A catch may be untyped or bind `string`; a
different catch annotation is rejected explicitly. The stdlib error classes
are ordinary values and do not introduce typed exception payloads.

## Translation limits

Generic specialization must end. A cycle of type-parameter uses that wraps a
parameter (`class Chain<T>` with a field `Chain<(T, int)>?`, a generic method
calling itself with `(item, depth)`, or two classes that specialize each other
with a growing argument) is refused at the cycle's first growing use, with one
diagnostic, in both compilers: `Generic class 'Chain' grows its own type
arguments through this use, so its specializations never end`. As a
backstop, a derived specialization whose type arguments nest deeper than 32
levels (`limits.generic_argument_nesting` in `src/language/hosted_abi.toml`)
is refused. Types a program writes out are not limited.
[translation-limits.md](translation-limits.md) states
the rule.

## C that btrc rejects on purpose

btrc accepts most C11 as written (the battery in
`tests/unit/btrc/test_c_compatibility_inventory.py` records which constructs, through
both compilers). The refusals below are deliberate: each keeps a btrc rule
that C does not have, and each gives the same diagnostic in both compilers
(`tests/unit/btrc/test_c_compatibility_refusals.py`). Row numbers refer to the
C-compatibility table in `docs/design/c-compatibility.md`.

| Row | C source | btrc's rule | Diagnostic |
|-----|----------|-------------|------------|
| 4 | `char s[3] = "abc";` — the exact fit | A narrow string literal initializes a `char`, `signed char` or `unsigned char` array: `char s[] = "abc"` takes four elements and `char s[4] = "abc"` holds the terminator (`c_compat/CharArrayStringInit.btrc`, locals, statics, globals and struct-field elements). C drops the terminator silently when the literal exactly fills the bound; btrc refuses it (D20). Extents count bytes: a UTF-8 character or universal character name is its encoded length. Only a literal initializes a char array: an f-string or a `string` value is refused, and wide literals wait for row 16. A bound the front end cannot evaluate, such as a C preprocessor macro or a `sizeof`, is left to the C compiler, whose strict flags may or may not catch the exact fit (gcc 15 refuses it; C11 itself allows it). | `String literal fills all 3 elements of the char array and leaves no room for its terminator; declare 4 elements or leave the bound empty` |
| 13 | `struct Buffer b;`, `static struct Buffer b;`, `struct Buffer g;` for a struct with a flexible array member | A struct whose last member is a flexible array member (`int data[];`) exists only behind a pointer to allocated or C-provided storage (`c_compat/FlexibleArrayMembers.btrc`). C11 accepts an object of the struct, whose member then has no elements; btrc refuses every by-value use: objects, parameters, returns, call arguments, casts, records, tuples, rich-enum payloads and generic arguments. `sizeof(struct Buffer)` and `sizeof(*p)` stay allowed; a tuple or generic `sizeof` operand holding the struct is refused. | `Variable 'b' uses struct 'Buffer' with a flexible array member by value; use a pointer` (`Global 'g'` at file scope) |
| 13 | `extern struct Buffer g;` | The same rule refuses an external object of the struct, which C11 6.7.2.1p18 permits. | `Global 'g' uses struct 'Buffer' with a flexible array member by value; use a pointer` |
| 13 | `*a = *b;` for two `struct Buffer*` | C11 6.7.2.1p25 copies only the members before the flexible array member, which is rarely what the code meant; btrc refuses the whole-object copy. Copy the members and elements explicitly, or `memcpy` with the allocated size. | `Struct 'Buffer' with a flexible array member cannot be assigned or copied` |
| 13 | `struct S { int n; int[] data; };` | `int[] data` is btrc's pointer-valued array spelling, and in a struct body the AST cannot tell it from the flexible array member `int data[]` (P1). Write `int data[]` for C's layout or `int* data` for a pointer; a typedef (`typedef int[] Values;`) still declares a pointer-valued field. | `Struct field 'data' cannot use the 'T[] name' spelling; declare a flexible array member as 'T data[]' or a pointer as 'T* data'` |
| 18 | `#if UNKNOWN` (C reads 0) | btrc evaluates `#if`, `#ifdef`, `#ifndef` and `#elif` per file before lexing, against the selected target's predefined macros (`src/language/targets.toml`) and the file's own earlier `#define`s (D20, `c_compat/PreprocessorConditionals.btrc`). An evaluated identifier that is neither is an error, never C's silent 0; test it with `defined(X)`. An unevaluated operand (`0 && X`) is never read. | `Identifier 'UNKNOWN' in #if is not a macro defined earlier in this file or a target macro; test it with defined(UNKNOWN)` |
| 18 | `#ifdef __GNUC__`, `#if __LINE__` | A reserved name (`_` prefix) that is not a target macro names the C implementation btrc cannot see. | `'__GNUC__' is reserved for the C implementation and is not a btrc target macro; #if cannot test it` |
| 18 | `#if PATH_MAX`, `#ifdef NDEBUG`, `#if bool` | A hosted-ABI name, a `foreign_macro_names` entry, a `btrc_`/`BTRC_` name or a package's `[[native.defines]]` name is set by headers or compiler flags, which `#if` runs before. | `'PATH_MAX' is defined by C headers or C compiler flags, not by btrc; #if is evaluated before C compilation and cannot test it` (a package define names its package) |
| 18 | `#if VERSION(2)`, `#define X X` / `#if X`, `#define X a ## b` / `#if X` | `#if` expands only the file's object-like macros, never into themselves, and pastes no tokens. | `Function-like macro 'VERSION' cannot be used in #if; btrc expands only object-like macros there`; `Macro 'X' expands to itself in #if`; `Macro 'X' uses '##', which #if does not evaluate` |
| 18 | `#if 0 && (1, 2)`, `#if '\xff'`, `#if L'a'` | The comma operator is refused even unevaluated; a character constant above 127 and a wide one have target-dependent values. | `',' is not allowed in a #if expression`; `Character constant '\xff' in #if has a target-dependent value; write its integer value`; `Wide character constant L'a' in #if; write its integer value` |
| 18 | `#if -1 << 1`, `#if -1 < 0u` | A negative left shift and a negative value silently converted to unsigned are errors in an evaluated operand. | `Left shift of negative value in #if expression`; `#if expression converts negative value -1 to unsigned for '<'` |
| 18 | `#ifdef USE_FAST` beside an import whose file `#define`s it; `#ifndef HAVE_X` beside `#include "config.h"` or a C import | `#if` sees only target macros and its own file's directives, so a test whose answer another file, a native header or C btrc does not read could change is refused (P1-P4). | `'USE_FAST' is defined in Config.btrc, but #if in Main.btrc cannot see it; #if sees only target macros and #defines earlier in the same file`; `'HAVE_X' may come from C that btrc does not read ("config.h" in Main.btrc); #if is evaluated before C compilation and cannot test it` |
| 18 | `#define N 1` … `#define N 2`; `#undef max` | A redefinition must be identical (C11 6.10.3p2), because `#if` reads a value at its position and code the final one. `#undef` names only a macro a btrc source `#define`s, and code may not use a macro that is `#undef`'d anywhere: every directive is emitted before the program. | `Macro 'N' is redefined with a different replacement; #undef it first (C11 6.10.3p2)`; `#undef of 'max' is not allowed; btrc undefines only macros that its own sources #define`; `Source macro 'WRAP' cannot be used in code because it is #undef'd; btrc emits every #define and #undef before the program` |
| 18 | `#elifdef X`; `%:if 1`; `#/**/if 1`; a `#if` after `// note \`; `#if\f1` | C23 forms, digraph and trigraph spellings of `#`, comments and splices that C removes before it recognizes a directive, and form feeds are refused at every level, also in dead groups. A dead group must still lex. The null directive `#` stays refused by lowering. | `'#elifdef' is C23; write '#elif defined(NAME)'`; `'%:' is not supported as a spelling of '#'; write '#'`; `a comment between '#' and the directive name is unsupported`; `multi-line preprocessor directives are unsupported`; `only spaces and tabs may separate tokens in a preprocessor directive (C11 6.10p5)` |
| 19 | `int x = (1, 2);` — the comma operator | A parenthesized comma list is a tuple literal, so `(1, 2)` is a `Tuple<int, int>`. Only a C-`for` initializer and update accept the comma operator (`c_compat/CommaForHeaders.btrc`). | `Cannot assign 'Tuple<int, int>' to variable 'x' of type 'int'; btrc reads a parenthesized comma list as a tuple, not C's comma operator` |
| 20 | `int string = 0;`, `int f(int self)`, `struct S { int new; };` | Every word in `src/language/grammar.ebnf`'s `@keywords` is reserved, including the btrc words C programs commonly use as names: `in`, `string`, `keep`, `self`, `class`, `interface`, `spawn`, `new`, `var`, `null`, `true`, `false`. There is no quoting syntax for identifiers. | `'string' is a reserved word and cannot be used as a name` |
| 21 | `strlen(s) == 2` | An ABI-dependent integer (`size_t`, `ptrdiff_t`, `intptr_t`, …) never mixes implicitly with a built-in integer type whose width can differ from it; write the conversion: `(int)strlen(s) == 2` or `strlen(s) == (size_t)2`. Covered by `python/test_numeric_comparison_c11.py`, `python/test_numeric_semantics_contract.py` and their `btrc/` counterparts. | `Operator '==' mixes ABI-dependent integer type 'size_t' with 'int'; cast explicitly to a fixed-width or built-in integer type` |
| 22 | `_Bool b = 1;`, `bool b = 1;` | `_Bool` is accepted as a spelling of `bool`, but an integer never converts to `bool` implicitly; write `b = n != 0` or a `true`/`false` literal. | `Cannot assign 'int' to variable 'b' of type 'bool'` |
| 22 | `return f();` in a `void` function | A `return` with an expression in a `void` function violates C11 6.8.6.4, so this refusal is conformance, not policy. Call `f();` and `return;`. | `Void function or method cannot return a value` |
| 24 | `_Atomic int n;`, `_Atomic(int) n;`, `double _Complex z;` | Deferred: neither has a btrc type-system entry yet. For atomic storage use btrc's `Atomic<T>` (`docs/specs/realtime-primitives.md`), which lowers to C11 `_Atomic(T)` with explicit memory orders and stable-storage rules; it is unaffected by this refusal. | `C11 '_Atomic' is not supported; use btrc's Atomic<T> for atomic storage` / `C11 '_Complex' is not supported; btrc has no complex types` |

Deviations from C11 in `#if`, documented rather than refused:

- `true` and `false` are 1 and 0, their C23 values; C11 reads them as 0
  unless `<stdbool.h>` is included.
- `0b` and `0o` constants are accepted; gcc `-pedantic-errors` rejects `0b`
  in C11.
- `#include "X.btrc"` is not textual for `#if`: X's `#define`s and `#undef`s
  do not reach the includer's conditionals (P1 and P4 refuse a test that would
  see a difference).
- C that btrc does not read cannot change what `#if` read: btrc evaluates
  before the C compiler runs.
- A system macro outside the hosted ABI, tested with `defined`, reads 0;
  angle includes are not C evidence for P3.

## Unresolved ALL_CAPS names

A name that resolves to no btrc or imported declaration is an error at its
use site in both compilers: `Unresolved identifier 'NAME' used as a value`.
Before October 2026 an ALL_CAPS spelling was exempt, on the theory that it
was a C macro, so a misspelt or removed constant (`COLOR_BLUE` for an enum
member that does not exist, a constant deleted from a library) transpiled and
failed only as "undeclared" in the C compile. An unresolved ALL_CAPS value now
passes through to C only when the compiler can account for it:

- a hosted ABI macro (`src/language/hosted_abi.toml`, `[names] macros`), such
  as `EOF`, `SEEK_SET` or `_SC_NPROCESSORS_ONLN`;
- a C11 predefined macro (`__FILE__`, `__LINE__`, `__DATE__`, `__TIME__`,
  `__STDC__`, `__STDC_HOSTED__`, `__STDC_VERSION__`);
- in a source file that has a raw quoted `#include "header.h"` (or an
  `import ./file.c`, which becomes one) of a C header or source that the
  importer does not model: the compatibility path. It covers that file only,
  never a module it imports, and angle-bracket includes are not part of it,
  because the hosted ABI already models the system headers.

Everything else needs a declaration the compiler can see. Source macros
(`#define`) and enum members in scope always resolve. An SDK macro or
enumerator of a native binding is imported by naming it in the binding's
`symbols` (`docs/design/native-interop.md`); it then has its C type, and every
module importing the bound module sees it. The Linux GUI and Image
providers name their SDL, fontconfig and TurboJPEG constants that way.
`btrc/test_analyzer_parity_battery.py` pins the diagnostic, its position and
the compatibility path in both compilers.

## Parameter lists (C row 1)

`(void)` is an empty parameter list wherever a parameter list appears, and a
function prototype ending in `;` may leave its parameters unnamed
(`int scale(int, double);`, `c_compat/VoidAndUnnamedParameters.btrc`). The
definition's names are the ones named arguments and defaults use. Refused,
with the same diagnostic in both compilers:

| C source | Diagnostic |
|----------|------------|
| `int f(void x)`, `int f(void, int)`, `int f(const void)` | `A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'` |
| `int f(int) { ... }`, or an unnamed parameter of a method, interface signature, lambda or rich-enum variant | `Parameter name required: only a function prototype without a body may omit it` |
| `void f(keep T);` | `A 'keep' parameter requires a name` |
| `int f(int = 3);` | `An unnamed parameter cannot have a default value` |
| a prototype and definition whose arity, types or `keep` differ | `Conflicting declarations for function 'f'` |

A prototype and definition whose parameter names differ (`int f(int a);`
then `int f(int b) {}`) are accepted, `typedef void V; int f(V);` resolves
as `(void)`, and diagnostics about unnamed parameters name them by 1-based
position.

## Several declarators (C row 3)

One declaration may declare several names, as in C
(`c_compat/MultipleDeclarators.btrc`): locals, globals, struct fields, class
fields (`public int x = 1, y;`, each its own field with the same access),
typedefs (`typedef int Count, *CountPointer;`) and the C-`for` initializer.
`*` and a suffix `[n]` bind to their own declarator, so `int *p, v;` makes `v`
an `int` (PLAN.md D20). Qualifiers, the base type, generic arguments and
btrc's prefix `[]` are the specifier and are copied, so `int[] a = {1}, b =
{2};` declares two arrays. Each declarator keeps its own initializer, its name
is in scope only after its own declarator, initializers run left to right, and
a managed declarator owns its own reference. Refused, with the same diagnostic
in both compilers:

| Source | Diagnostic |
|--------|------------|
| `int a, ;` | `Expected declarator name, got SEMICOLON ';'` |
| `int f(), x;` (legal C) or `int x, f();` | `Function 'f' must be declared on its own, not beside other declarators` |
| `int? a, b;` | `A nullable declaration declares one variable: write one declaration per nullable variable` |
| `var a = 1, b = 2;` | `'var' declares one variable: write one 'var' declaration per variable` |
| `int a, a;` | the ordinary duplicate-name diagnostic for locals, globals, fields and typedefs |
| `int a[], b;` | `Variable 'a' requires an array bound or initializer` |

Typedef declarators support fixed-size array suffixes (`typedef int Row[3];`,
`typedef Row Mat[2];`, and `typedef struct S { ... } Arr[2];`), while a
property declares one name.

## The comma operator in `for` headers (C row 19)

A C-`for` initializer and update take a comma list
(`for (i = 0, j = n - 1; i < j; i++, j--)`, `c_compat/CommaForHeaders.btrc`):
operands run left to right and every value but the last is discarded. The
condition takes one expression, and a declaration list in the initializer is
row 3's (`for (int i = 0, j = 9; …)`). A `@realtime` loop stays provably
bounded when its update steps the induction variable exactly once among other
operands that write neither it nor its bound; a `@gpu` kernel emits one WGSL
statement per operand. Everywhere else `(a, b)` is a tuple, and assigning one
to a non-tuple says so in the diagnostic (table above).

## Function-pointer declarators (C row 7)

`R (*name)(params)` is C's spelling of `CFunction<R, params...>` in local and
global variables, the C-`for` initializer, struct and class fields,
parameters (named, or abstract `R (*)(params)` in a prototype) and typedefs;
`R (*name[n])(params)` is an array of them, and casts and `sizeof` take the
abstract form (`c_compat/FunctionPointer*.btrc`). A statement whose head is
not a type in scope stays an expression, as in C (PLAN.md D20). Refused, with
the same diagnostic in both compilers:

| C source | Diagnostic |
|----------|------------|
| `int (*pick(int))(int)` | `A function returning a function pointer needs a typedef: write 'typedef R (*Name)(...);' and return 'Name'` |
| `int (**p)(int)` | `A pointer to a function pointer needs a typedef: write 'typedef R (*Name)(...);' and use 'Name*'` |
| `int (* const p)(int)` | `A qualified function pointer needs a typedef: write 'typedef R (*Name)(...);' and use 'const Name'` |
| `sizeof(int (*[3])(int))` | `An array of function pointers needs a name: write 'typedef R (*Name)(...);' and use 'Name[n]'` |
| `typedef int (*T[2])(int);` | `A typedef cannot name an array of function pointers: write 'typedef R (*Name)(...);' and declare 'Name ops[n]'` |
| `typedef int F(int);` | `A function type typedef is not supported: write 'typedef R (*Name)(...);' for the pointer` |
| `void (*log)(const char*, ...)` | `A variadic function-pointer type is not supported until variadic definitions (C row 14)` |

Still open: an abstract declarator is not a generic argument
(`Vector<int (*)(int)>`); write `Vector<CFunction<int, int>>`.

## Unions (C row 9)

`union U { … };` and its forward `union U;` declare a C union at file scope,
and `typedef union [Tag] { … } Name, *Pointer;` splices into the union and
its typedefs (`c_compat/UnionDeclaration.btrc`). btrc emits
`typedef union U U;`, so `U` and `union U` are one type; the same holds for
`struct S` and `S`, and for an SDK record imported under its tag. A union may
be a struct or class field, an array or `Vector` element, a generic argument,
a parameter or a return value, and `sizeof` and `offsetof` are the C
compiler's (`c_compat/UnionLayout.btrc` checks them against a C mirror). `{}`
zero-initializes and one positional element sets the first member (C11
6.7.9p17). A designator such as `{.real = 3.5}` selects another member.

Designated initializers also support nested struct fields and array indexes,
such as `{.point.x = 1, .values[2] = 7}`. Indexes must be known integer
constants within the array's bounds. Unsized arrays infer their extent from
the largest initialized index; omitted elements are zero. Values evaluate in
source order. Overlapping paths and GNU index ranges are refused. Compound
literals remain unsupported.

A union cannot tell which member is live, so every member is a plain C value,
transitively: integers, floats, `bool`, `char`, plain enums, raw pointers
whose pointee is not `string`, a class or an interface, `CFunction` pointers
with no managed type in their signature, fixed arrays and records of these,
and foreign C tags. A union has no ARC header and copies bitwise. Reading a
member other than the last one written is C type punning (C11 6.5.2.3
footnote 95): documented, not checked. Refused, with the same diagnostic in
both compilers (`tests/unit/btrc/test_c_compatibility_refusals.py`):

| C source | Diagnostic |
|----------|------------|
| `union H { string text; };` | `Union 'H' member 'text' cannot hold managed type 'string'; a union cannot tell which member is live, so its members must be plain C values` |
| `union H { struct Pair pair; };` with a managed field in `Pair` | `Union 'H' member 'pair' cannot hold 'Pair', which contains managed field 'name'; …` |
| `union U { RealtimeFunction callback; };` | `Union 'U' member 'callback' cannot hold a RealtimeFunction; a union could reinterpret it without its realtime proof` |
| `union U { Atomic<int> counter; };` | `Union field 'U.counter' cannot embed an Atomic<T> owner in shallow copyable storage; …` |
| `union U { int n; int data[]; };` | `Union member 'U.data' cannot be a flexible array member` (C11 6.7.2.1p18 allows one only in a struct) |
| `union U { int[] data; };` | `Union field 'data' cannot use the 'T[] name' spelling; declare a pointer as 'T* data'` |
| `U u = {1, 2};` | `Union 'U' initializer has 2 elements; a positional union initializer sets only the first member (use a designator such as {.f = ...})` |
| `union P p;` for a `struct P` | `'union P' does not name a union: 'P' is a struct` (also for an enum, rich enum, class, interface or typedef, in every type position) |
| `union { int a; };` | `anonymous union at top level must be named` |

As for structs, `==`, `new`, `delete`, `keep` and `release` are refused, and
`@gpu` refuses a union as a non-scalar parameter. Unlike a struct, which
prints as `<struct>`, a union cannot be printed or formatted in an f-string:
`Union 'U' cannot be printed or formatted; a union cannot tell which member is
live, so print one of its members`.
Native union values stay refused; an opaque SDK union imports as a union
record, so `union T*` and `T*` are one type.

A program that spells a btrc record or enum with its tag (`struct Point`,
`union Number`, `enum Color`) under strict imports must import the module
that declares it, as for the bare name. As in C, a tag names only a type: a
module that declares a function `timeval` does not make `struct timeval`
need its import, and a tag needs an import only for a non-generic type the
program declares: a header's own `struct Timer`, or its `struct ListNode`
beside `import Library.Core.Collections.List;` (a generic class owns no C tag), is the
header's. A source record's tag and its bare name are one type everywhere,
generic and tuple arguments and `CFunction` signatures included:
`Vector<struct P>` is `Vector<P>`. When a source record is named like a
generic parameter anywhere in the program (`T`, `K`, `V`, `Buffer`), its
tagged spelling (`struct T`, `union V`) is kept everywhere and bare uses
outside scopes where that name is an active type parameter normalize to
that tagged spelling. Inside a generic declaration that binds that parameter
name, bare `T` remains the type parameter while `struct T` and outer
record-typed declarations stay the concrete record, so specialization never
captures the record.

## Typedef record declarations (C row 8)

`typedef struct [Tag] { ... } Name, *Pointer;` and the corresponding union
and enum forms declare the type and its aliases. An untagged definition
takes its first plain declarator as its tag. Thus `typedef struct { int x; }
Point;` also permits `struct Point`, an extension to C's tag rules.

A plain identity typedef such as `typedef struct Point Point;` is a
redeclaration when the program declares that struct, including later in the
source. The same rule applies to unions and plain enums. Qualifiers, pointers
and arrays do not make an identity typedef. Without a source declaration,
`typedef struct Foreign Foreign;` remains a foreign C typedef.

A tagged record definition can also declare file-scope objects:
`struct Point { int x; } origin = {0}, *pointer = &origin;`.
An untagged definition cannot declare such objects without a typedef.
`enum Color` resolves to the plain enum `Color` in local and global variables,
parameters and return types. These forms are covered by
`c_compat/TypedefRecords.btrc` and the paired declaration tests.

Anonymous struct and union members may nest inside a struct or union.
Their fields are accessible through the enclosing record, and field names
must be unique across that record. Each anonymous member takes one positional
initializer slot with its own braces. Omitted fields are zero-initialized.
The emitted C retains the anonymous bodies, including their array members,
so the C compiler determines layout.

Members must hold plain C values, transitively. Managed values and
`RealtimeFunction` storage are refused; plain `CFunction` pointers retain
the usual refusal of captured environments. Named members of untagged types,
nested tagged definitions and anonymous members in classes are refused.
`c_compat/AnonymousMembers.btrc` exercises initialization and member access;
`c_compat/AnonymousMemberLayout.btrc` compares layout with a C mirror.

Unknown enum tags (`enum Missing`) are refused unless the file provides C
source evidence (a quoted `#include "..."` or a `.c` import).

## Variable-length arrays (C row 23)

A block-scope array whose bound is not a constant expression is a C
variable-length array, and btrc keeps it
(`c_compat/VariableLengthArrays.btrc`). Supported forms:

- a local `T name[expr];` with an integral bound, including inside loop bodies,
  where each iteration gets an array of its own extent;
- `sizeof(name)`, evaluated at run time from the bound;
- a parameter `T name[expr]` whose bound names an earlier parameter (C adjusts
  it to `T*`);
- `for item in name`, which iterates the declared length;
- a lambda reading the array; the lambda's environment holds a pointer to the
  caller's storage, so it borrows the array for its own lexical lifetime.

The bound expression is evaluated exactly once, into a typed local, before the
declaration. **btrc deviates from C on a bound that is zero or negative**: C
leaves that undefined, while btrc gives the array one element of storage
(`sizeof` reports one element) and iteration and GPU dispatch use the declared
length, so they see no elements.

These contexts refuse a runtime bound, with the same diagnostic in both
compilers (`tests/unit/btrc/test_c_compatibility_refusals.py`):

| Context | Diagnostic |
|---------|------------|
| a global, a `static` local, a class field or a struct field | `Array bound for … must be a constant expression` |
| an initializer of any kind | `Variable 'v' is a variable-length array and cannot have an initializer` |
| capture by `spawn` | `spawn cannot capture array storage through 'v'; copy it into a scalar-only struct or managed collection` |

Like a fixed-size local array, a VLA of a managed element type (a class,
`string` or collection) is shallow storage of borrowed references: storing a
freshly owned value in it is refused (`caller-owned temporary cannot be stored
in a shallow aggregate`). A forward `goto` into a VLA's scope is refused.

## Flexible array members (C row 13)

A struct member `T name[]` that is the last member, follows a named member and
sits directly in a named struct's body is a C11 flexible array member (FAM):
`struct Buffer { int count; int data[]; };` emits exactly that declaration,
and its layout is C's (`c_compat/FlexibleArrayLayout.btrc` compares `sizeof`
and the member offset with a C mirror under gcc and clang). Elements are
complete plain C values: scalars (hosted-ABI ones such as `uint8_t` and
`size_t` too), enums, raw and function pointers (nullable ones too), structs without a FAM and fixed arrays of these; managed elements
are refused for now.

A FAM struct exists only behind a pointer. Allocate it with the size of the
struct plus the elements, check the result and free it; no runtime helper is
involved:

```btrc
struct Buffer* b = (struct Buffer*)calloc((size_t)1, sizeof(struct Buffer) + (size_t)n * sizeof(int));
if (b == null) { return 1; }
b->count = n;
b->data[0] = 7;
free(b);
```

Growth uses `realloc` with the same size expression. `p->data[i]` is an
element lvalue, `p->data` decays to `T*`, `&p->data[i]` and pointer
arithmetic on `struct Buffer*` work, and `for x in p->data` is refused because
the member has no provable capacity. These are refused, with the same
diagnostic in both compilers (`btrc/test_flexible_array_member_contract.py`):

| Case | Diagnostic |
|------|------------|
| not the last member | `Flexible array member 'Buffer.data' must be the last field of struct 'Buffer'` |
| no named member before it | `Flexible array member 'Buffer.data' needs a named field before it` |
| inside an anonymous member | `Flexible array member 'data' must be declared directly in a struct, not in an anonymous member` |
| a managed element | `Flexible array member 'Buffer.items' cannot hold managed type 'string'` |
| a by-value use (object, parameter or return of a definition, prototype, interface method or lambda, cast, call argument, conditional expression, list or map literal element, f-string value, tuple or tuple literal, record or class field, rich-enum payload, generic argument (also of `new` and of `sizeof`), also behind a class reference or pointer as in `Box<struct Buffer>?`) | `Parameter 'f.b' uses struct 'Buffer' with a flexible array member by value; use a pointer` |
| a whole-object copy or assignment | `Struct 'Buffer' with a flexible array member cannot be assigned or copied` |
| `sizeof(p->data)` | `sizeof cannot be applied to flexible array member 'Buffer.data'` |
| `&p->data` | `Cannot take the address of flexible array member 'Buffer.data'; use the member itself or an element's address` |
| assigning the member from an array | `Array object 'int[]' is not assignable` (from a pointer, btrcc reports `Cannot assign 'int*' to 'int[]'` first, as it does for a fixed array member) |
| `new Buffer()` | `new requires a class type, got 'Buffer'` |
| a type argument inferred for a generic method (`r.get(p)` with `T get<T>(T* value)`) | `Generic argument 1 for 'Reader.get' uses struct 'Buffer' with a flexible array member by value; use a pointer` |
| a type parameter of a program's own generic named like such a struct (`class Holder<Buffer>`, `pick<Packet>`, `interface Getter<Buffer>`) | `Type parameter 'Buffer' of 'Holder' is named like struct 'Buffer', which has a flexible array member; rename the type parameter` |

A typedef never makes a FAM: `typedef int[] Values;` and a `Values data;`
field keep btrc's pointer-valued array. Sizing with `offsetof` waits for btrc
`offsetof`, and a native struct's incomplete-array field is still refused by
the importer.

Inside a generic, a type spelled like a type parameter means the parameter,
so a parameter named like a FAM struct would hide the struct's refusals. Such
a generic is refused when its file can name the struct (the struct is
declared there or in a file it imports, transitively). A generic whose file
cannot name it, in the stdlib (`Map<K, V>` beside a program's `struct K`,
`c_compat/FlexibleArrayGenericNames.btrc`) or in an imported user library,
keeps working: inside it the name can only mean the parameter. A generic
argument is refused even where the generic only uses it behind a pointer.
Under `--relaxed-imports` no file's visibility is computed, so every generic
is treated as able to name every struct: an imported library generic whose
type parameter is named like the program's FAM struct is refused there,
though the strict build accepts it. The `struct X` spelling is not covered by
the visibility marks: a file can write `struct Buffer` without importing the
file that declares it, and a type parameter never hides that spelling, so
`struct Buffer` inside `class Holder<Buffer>` still names the struct.

## Adjacent string literals (C row 5)

Adjacent string literals concatenate as in C (`c_compat/AdjacentStringLiterals.btrc`):
each piece decodes on its own before they join, so `"\x4" "1"` is two
characters and `"\x1" "2"` never becomes `"\x12"`; `sizeof` and constant
folding see the decoded total plus one terminator. A triple-quoted piece is
allowed, and a piece may be the name of a source `#define` that expands to
string literals (directly or through other such macros). The generated C keeps
every piece's own spelling, so the C compiler performs the same concatenation.
An import path and an `#include` never concatenate.

Two forms are refused, with the same diagnostic in both compilers, at the
first piece:

| Source | Diagnostic |
|--------|------------|
| an f-string beside a literal (`f"{n}" " tail"`) | `An f-string cannot be concatenated with an adjacent string literal` |
| a piece naming anything but a source macro that expands to string literals, including a native macro such as `PRId64` that the front end cannot resolve (D20) | `Cannot concatenate 'PRId64' with an adjacent string literal: it is not a source macro that expands to a string literal` |

## Rich enums with managed payloads are lexical borrows

A rich-enum value is a by-value tagged union that never retains its payloads.
A rich enum whose payloads hold (directly, or through a struct, tuple, array
or nested rich enum) a `string`, a class, an interface or a collection is
therefore **nonescaping**, like `Span<T>`
([realtime-primitives.md](realtime-primitives.md#borrowed-spans)): it
may be one direct local, initialized where it is declared, or a parameter.
A payload read out of it (`Probe p = r.data.Detached.child;`, or a `return` of
one) takes an ordinary reference that outlives the enum. A rich enum with only
scalar payloads is an ordinary value and is unrestricted.

The following escape and storage flows are refused, with the same diagnostic
in both compilers (`btrc/test_rich_enum_payload_borrows.py`;
allowed flows in `enums/RichEnumBorrowedPayloads.btrc`). The reason clause
`R` is `its managed payloads are borrowed references that it never retains`:

| Flow | Diagnostic |
|------|------------|
| a function, method, interface-method or declared lambda return type | `Return type of function 'f' cannot be nonescaping rich enum 'E'; R` |
| a lambda whose inferred return is one, or contains one (an immediately invoked lambda too) | `Lambda return type cannot be nonescaping rich enum 'E'; R` (`… cannot contain nonescaping rich enum 'E' in aggregate or managed storage`) |
| a constructed class instance that would hold one (`new Box<E>(…)`, an inferred `Box(e)`) | `Constructed 'Box' cannot contain nonescaping rich enum 'E' in aggregate or managed storage` |
| a generic method type argument that is or holds one | `Generic argument 1 for method 'm' cannot contain nonescaping rich enum 'E'` |
| a class or struct field, a rich-enum payload | `Field 'C.f' cannot store nonescaping rich enum 'E'; R` |
| a global, `static` or `extern` variable | `Global 'g' cannot store nonescaping rich enum 'E'; R` |
| a `var` whose inferred type is or contains one, at file scope or in a disallowed shape | the same diagnostics as the declared type |
| a local without an initializer | `Variable 'v' must initialize its nonescaping rich enum 'E' borrow` |
| reassigning it, or storing into its own payload slots, including nested structs, tuples and arrays (a write through a managed payload object is allowed) | `Nonescaping rich enum 'E' cannot be reassigned; R, so declare a new local` (`Payload of nonescaping rich enum …` for a payload store) |
| any collection, tuple, generic, `Thread<T>` or `Mutex<T>` that contains one | `Variable 'v' cannot contain nonescaping rich enum 'E' in aggregate or managed storage` |
| a pointer, nullable or array shape | `Rich enum 'E' borrows its managed payloads and must be one direct value; pointer, nullable and array shapes are not supported` |
| a spawned lambda whose result is or contains one, stored or joined at once (`spawn(…).join()`) | `Thread<T> aggregate result type cannot contain string or class references; return the managed value directly or use a scalar-only aggregate` |
| a lambda or `spawn` capture | `A lambda cannot capture nonescaping rich enum 'v'` |

Two hazards remain, shared with `Span<T>` and every shallow aggregate: the
rule does not stop the payload's owner itself from being reassigned or
released while the enum is alive (`Probe c = Probe(1); E r = E.Held(c); c =
Probe(2);` leaves `r` dangling), and a struct with a class field
(`struct S { Probe p; }`) is not yet nonescaping, so returning one built from a
local reads freed memory in both compilers.

## Nullable references are checked by warnings

A nullable reference (`T?`) and a non-nullable one (`T`) share one
representation, and the type system does not refuse a store of one into the
other. Both compilers instead report path-sensitive **warnings**: a
non-optional access on a value of nullable type (`x.f` where `x` is `T?`), and
a possibly-null value (`null`, a `T?` value, a `?:` with such an arm, an
`a ?? b` whose fallback may be null) stored into a non-nullable class,
interface or `string` reference by an initializer, `=`, `return`, a call
argument, or a field or parameter default. A null check, an early `return`,
`throw` or call that never returns (`exit`, `abort`, or a function every path
of which ends in one), or a store of a non-null value silences them on the
paths it proves. A warning never fails a compile; the compiler, the stdlib and
the examples are kept free of them. `docs/design/compiler-parity.md` records
the exact rule.

## Closed gaps

| # | Feature | Resolution | Regression test |
|---|---------|------------|-----------------|
| 1 | `typedef` aliases | Lowered as typed `IRTypedefDef` declarations and emitted before dependent declarations. | `basics/TypedefAliasLowering.btrc` |
| 2 | Local storage qualifiers | `static`, `extern`, and `volatile` are preserved as `IRVarDecl` metadata in ordinary declarations and loop initializers. | `basics/LocalStorageQualifiers.btrc` |
| 3 | Class C-style casts | Class targets lower to pointer C types. Non-generic interfaces support managed runtime values, proven implementation upcasts and checked nullable interface queries. Unchecked interface-to-class downcasts and generic interface values remain rejected. | `classes/ClassCastLowering.btrc`, `python/test_interface_runtime_boundaries.py` |
| 4 | Wide and unsigned integer string conversion | Dedicated helpers and matching format specifiers cover `long long`, unsigned integer widths, and `long double`. | `basics/WideIntegerStrings.btrc` |
| 5 | Rich enums in by-value declarations | Rich enums use structured tagged-union IR and are completed before callable declarations or class fields that use them by value. | `enums/RichEnumSignatures.btrc` |
| 6 | Class compound assignment | Compound operators call the corresponding overload once and assign its result. | `classes/ClassCompoundAssignment.btrc` |
| 7 | Nullable class element in a generic collection (`Vector<Box?>`) | `keep` and keep-parameter retains are null-guarded in both compilers; generic ownership paths use the terminal destructor. | `memory/NullableGenericArc.btrc`, `memory/NullableOwnershipOps.btrc` |
| 8 | Valid multi-word C integer spellings | The parsers accept the valid signed/unsigned `short`, `long`, and `long long` spellings; invalid `long long double` is no longer treated as a supported base type. | `basics/ExtendedIntTypes.btrc` |
| — | C11 floating constants with a bare point (`.5f`, `5.f`, `1.e5f`) | Both lexers read them as floating literals; `(int).5f` and `(int)5.f` are integral constants and valid case labels, and `(long long).25` compiles. A tuple field after `)` (`f().0`) and chained `t.0.1` still select. | `c_compat/FloatingConstantForms.btrc`, `btrc/test_floating_constant_parity.py` |
| — | `f` literals at the binary32 edges | The range check compares the exact decimal with the binary32 midpoints (2^128 - 2^103 and 2^-150), not a double first rounded onto one, so literals just inside either edge are accepted as C accepts them. Fuzzed against `strtof`. | `btrc/test_floating_constant_parity.py`, `python/test_lexer.py` |
| — | btrcc's float literal value | The AST stores a floating literal as a C `double` (ASDL `float`), so `1.0 / 1e-50` is not a known division by zero in btrcc, as in the reference. | `c_compat/FloatingConstantForms.btrc` |
| — | Out-of-range floating casts in static initializers | `static int big = (int)1e30;` is refused in both compilers, naming the constant and the integer type, instead of emitting C that strict compilers reject. | `btrc/test_floating_constant_parity.py` |
| — | Self-host parser diagnostics | Token expectations record one fatal expected/actual diagnostic, unwind to the program boundary, and prevent malformed ASTs from entering analysis or IR generation. | `btrc/test_parser_diagnostics.py` |
| 10 | Capturing IIFEs | The call site creates a typed stack environment, initializes it in an `IRCommaExpr`, and passes its address to the lifted expression- or block-body lambda. Only the inert declaration is hoisted, so branches and loop conditions retain source evaluation semantics. | `functions/LambdaCaptureIife.btrc` |
| 11 | Capturing lambda conversion to exact `CFunction<Signature>` | `CFunction` is the public spelling of one noncapturing C function-pointer word; result, parameter, pointer, and `const` shapes are checked recursively from the canonical hosted-ABI manifest. A direct inferred local may retain an associated environment only through its dedicated lexical path. Every environment-erasing conversion—explicit storage, aliasing, return, argument, assignment, default/field, or recursively nested collection literal—is rejected once at its source site. Direct `spawn(lambda)` and capturing IIFEs retain their environment-aware lowerings; the self-hosted compiler also fails closed at unsafe IR boundaries. | `btrc/test_cfunction_callback_contract.py`, `python/test_analyzer_lambda_contracts.py`, `functions/LambdaCaptureLocal.btrc` |
| 12 | Self-hosted `@gpu` lowering | `btrcc` now registers typed kernel/buffer/uniform IR, emits collision-safe checked WGSL, builds host dispatch/setup/readback/cleanup as structured C IR, prunes unreachable shaders, and provides per-invocation CPU fallbacks for void and array-output kernels. Checked bounds/arithmetic status is read before user data; post-submit transfer failures fail closed, while pre-submit failures use the CPU worker. The native compute context is acquired through an atomic process singleton. Kernel validation is an analyzer-stage contract in both compilers: every `@gpu` declaration is checked whether or not a dispatch reaches it, with identical diagnostics, and both emit byte-identical WGSL. | `btrc/test_gpu_boundary.py`, `btrc/test_gpu_diagnostics_parity.py`, `btrc/fixtures/GpuCheckedSemantics.btrc`, `btrc/fixtures/GpuCompoundSemantics.btrc` |
| - | Generic class inheritance | Generic classes may extend concrete or parameterized generic base classes (`class Box<T> extends Base`, `class TaggedBox<U> extends Box<U>`, `class IntSub extends Box<int>`). Inherited fields, properties, `super` calls, overrides, upcasts, interface dispatch, ARC destructors, and cycle visitors lower per specialization while preserving cycle, arity, abstract, override, and access checks. | `btrc/test_generic_language_features.py` |
| - | Static storage on generic classes | Static fields and static properties on generic classes use per-specialization mangled static globals (`Box<int>.count` is distinct from `Box<string>.count`). Auto-backed and custom static properties work on both ordinary and generic classes; bare unspecialized `Box.count` and `Box.prop` are rejected in both compilers. | `btrc/test_generic_language_features.py` |
| - | Static methods on generic classes | Qualified static method calls (`Box<int>.make(42)`), generic static methods on generic classes, and static method values (`__fn_ptr<Box<int>, int>`) specialize against the concrete receiver type arguments across single-unit and `--module-units` builds. Bare `Box.make()` and unspecialized generic static method values are rejected. | `btrc/test_generic_language_features.py` |
| - | Lambda expressions inside generic declarations | Arrow and function-literal lambdas declared inside generic classes and generic methods lift per specialization with substituted parameter, return, and capture-environment types (including `self`, managed values, and captured array lengths), preserving nonescaping borrow, `@realtime`, and growing-type checks. | `btrc/test_generic_language_features.py` |
| - | `spawn` expressions inside generic declarations | `spawn` expressions inside generic classes and generic methods specialize their thread entry wrapper, heap capture environment, and disposal hooks per concrete specialization, enforcing sendability and nonescaping borrow rules per specialization. | `btrc/test_generic_language_features.py` |

Single-dimensional top-level fixed arrays are also represented by typed
`IRGlobalDecl` nodes and covered by `basics/GlobalFixedArray.btrc`.

For an interface reference, `(IButton?)view` queries the receiver's actual
implementation. It returns the same object, or `null` for a missing interface or
null receiver. The nullable target is required for a query; implicit conversions
remain proven upcasts. Raw pointers and unrelated concrete objects cannot be
converted into interface references this way. Queries evaluate their operand
once, reuse the existing per-class dispatch directory, and allocate no adapter.
A temporary operand is released on a miss; on success its normal managed
ownership follows the result, including exception cleanup. Empty marker
interfaces and interfaces inherited by a class participate in the same lookup.
