# Documentation comments

This is the specification of btrc's documentation comments and the authoring
guide for anyone documenting a package. It covers the comment syntax the
compilers accept, the tag grammar `btrcdoc` reads, how the Platform Support
Matrix is computed, and every rule `btrcdoc check` enforces.

A worked example of everything below is `src/stdlib/System/Platform`.

## The two comment forms

```btrc
//! Documents the file this comment is written in.

/// Documents the declaration that follows.
int answer() { return 42; }
```

- `///` opens a declaration doc line. A fourth slash makes it an ordinary
  comment, so `////` rules and banners stay plain.
- `//!` opens a module doc line. It documents the enclosing file wherever it is
  written; put it at the top.
- A line's text is what follows the marker, less one leading space and all
  trailing whitespace. Any further indentation is kept.
- The lines of one kind written between two tokens form one block, joined by
  `"\n"`. Blank lines and ordinary comments between them do not split the
  block. A `///` after code on the same line starts the block for the *next*
  declaration, so do not write trailing doc comments.
- Inside a block comment, a string or a preprocessor directive line, `///` is
  not documentation.

## What a `///` block attaches to

A block documents the declaration whose first token it directly precedes.
Modifiers and annotations are part of the declaration, so the block goes above
`public`, `abstract`, `@gpu` or `keep`.

Documentable declarations:

| Where | Declarations |
| --- | --- |
| File scope | class, interface, struct, union, enum, enum class, typedef, function, variable |
| Class body | field, method, constructor, property |
| Interface body | method signature |
| Struct or union body | field, anonymous struct or union member |
| Enum body | value |
| Enum class body | variant |

A declaration with several declarators (`int a, b;`,
`typedef struct {...} A, *B;`) gives the block to its first.

A block before anything else documents nothing: before an `import` or a
directive, inside a function body, between the tokens of a declaration, before
a parameter, or at the end of the file. The compilers accept it;
`btrcdoc check` reports it as `unattached-doc`.

## In the compilers

Documentation never changes a program. The design keeps it out of every
declaration node:

- **Lexers.** Both lexers recognize the two markers (grammar `@doc_comments`)
  and record each block beside the token stream as a `DOC_COMMENT` or
  `MODULE_DOC_COMMENT` token whose value is the block's text and whose position
  is its first marker. The token stream is the one the same source produces
  with ordinary comments. Python: `Lexer.doc_comments`. Self-hosted:
  `Lexer.docComments()`.
- **Parsers.** A parser that is given the side list binds each `///` block to
  the first declaration node produced by the item it precedes, and stores every
  block in `Program.doc_comments`. Python: `Parser(tokens, doc_comments)`.
  Self-hosted: `parser.documentWith(lexer.docComments())`. A parser without the
  list yields a program with no documentation.
- **AST.** `Program.doc_comments` is a side table of
  `DocComment(text, is_module, target_line, target_col)` nodes in source order.
  `target_line`/`target_col` is the `line`/`col` of the documented declaration
  node, or `0:0` when the block documents none. A module block's target is
  always `0:0`. To find a declaration's documentation, look up its own
  `line`/`col` among the targets.
- **Canonical dump.** `doc_comments` renders after `declarations` only when it
  is non-empty, so a program without doc comments dumps exactly as before. A
  position-free rendering (an interface identity) never includes it.
- **Later stages.** The analyzers, IR generation, the optimizer and the emitter
  never read the side table. Emitted C is identical with or without
  documentation.

Why a side table instead of a `doc` field on each declaration: declarations
keep their structure, so equality, interface digests, the AST cache and generic
cloning are untouched; the parsers gain one small binding step instead of a
field written at every construction site; and the self-hosted fat node grows by
four fields instead of carrying a string on every node kind.

`btrc-format` preserves every comment's text exactly. It also treats a run of
standalone `///` lines as the first lines of the declaration below it: it
removes blank lines between the block and the declaration, and measures the
spacing between two declarations above the block. It refuses any edit that
would change which token a doc block precedes.

## Doc text

Everything before the first tag line is the description. Its first paragraph is
the summary: it appears in listings, search results and editor hovers, so make
it one sentence that stands alone.

Paragraphs are separated by blank doc lines. A pair of backticks marks inline
code. A fenced block (three backticks on a line of their own) in the
description is shown as code and is not compiled. There is no other markup.

## Tags

A tag line is a doc line that starts, in its first column, with `@` and a
lowercase name followed by a space or the end of the line. Tags come last: once
a tag line appears, every later line of the block belongs to the most recent
tag, until the next tag line. A line inside a code fence is never a tag line.

| Tag | Form | Allowed on |
| --- | --- | --- |
| `@param` | `@param name text` | functions, methods, constructors, enum class variants |
| `@returns` | `@returns text` | functions and methods that return a value |
| `@throws` | `@throws text` | functions, methods, constructors |
| `@see` | `@see Symbol` | anything |
| `@example` | `@example [title]`, then a block of code | anything |
| `@platform` | `@platform os level [reason]` | anything |

Continuation lines: for `@param`, `@returns`, `@throws` and `@platform`, the
text continues over the following lines, and the whole text is read as one
line with single spaces. For `@example` the following lines are the code.

### `@param name text`

`name` must be a parameter of the documented declaration. The text is required.

### `@returns text`, `@throws text`

The text is required. `@returns` on a `void` function or a constructor is an
error.

### `@see Symbol`

Exactly one symbol per tag: `Type`, `Type.member`, a function name, a module
name (`Text.Strings`) or an import path (`Library.System.Platform`). A bare
`member` resolves against the enclosing type first. Resolution order: the
enclosing type's members, the same module, then every package given to the
command. A symbol that resolves nowhere is a `broken-see`.

### `@example`

Two block forms:

````btrc
/// @example
///     Counter counter = Counter("requests");
///     counter.add(2);

/// @example Counting twice
/// ```btrc
/// import Library.System.Platform;
///
/// int main() {
///     return Platform.pid() > 0 ? 0 : 1;
/// }
/// ```
````

- Indented: every non-blank line is indented by four spaces or one tab past
  the doc text. That indentation is removed.
- Fenced: the fence may say `btrc` (the default) or `btrc no-run`. A `no-run`
  example is compiled and linked but not executed; use it for code that opens
  a window or needs hardware.

An example is a doctest. If it defines `main`, it is compiled as written.
Otherwise its `import` lines are moved to the top and the rest becomes the
body of `int main()`, followed by `return 0;` unless its last line already
returns. An example imports what it uses, so it can be copied into a file as
it stands. It passes when it compiles, links and exits with status 0 within 60
seconds; inside the body, `return 1;` is how an example reports a wrong
result.

### `@platform os level [reason]`

`os` is one of `linux`, `macos`, `windows`, `ios`, `android`, `web`. `level` is
`full`, `partial` or `unsupported`. The reason is required for `partial` and
`unsupported`; it is the text the wiki shows, verbatim, so write the limitation
and the workaround. One `@platform` per platform per block.

```btrc
/// The effective user id.
///
/// @platform windows partial Always 0: Windows has no POSIX user ids. The
/// value is a placeholder and never grants privileges.
class int euid() { return PlatformProvider.euid(); }
```

Annotations nest. A member inherits its type's annotations, a type its
module's (`//!`), and a module its package's. The innermost annotation for a
platform wins. A package is annotated in `Package.btrc`, a file in the
package directory that holds only a `//!` block: the package's description
and its `@platform` lines. (The manifest is hash-locked, so documentation does
not live in `btrc.toml`.)

## The Platform Support Matrix

Six columns: Linux, macOS, Windows, iOS, Android, Web. Green is `full`, yellow
is `partial`, red is `unsupported`.

Three sources decide a cell, in this order of authority:

1. **Compilation targets.** With `--targets src/language/targets.toml`, a
   platform with no `[[targets]]` row is `unsupported` for everything, with the
   explanation "btrc has no *os* compilation target". An explicit
   `@platform os unsupported reason` replaces that text.
2. **Providers.** A module with `[[package.providers]]` rows in its package's
   `btrc.toml` is implemented on exactly the platforms those rows select (a row
   without `os` selects all of them). On any other platform it is
   `unsupported`. A row whose implementation is in the `Unsupported` namespace
   only refuses, so it selects nothing and the module needs an
   `@platform os unsupported` explanation there.
3. **Annotations.** Everything else comes from `@platform`; a platform nobody
   annotates is `full`.

How they combine for a module on one platform (the package's annotations count
as the module's own):

| Evidence | No annotation | `full` | `partial` | `unsupported` |
| --- | --- | --- | --- | --- |
| No compilation target | unsupported | **conflict** | **conflict** | unsupported |
| Provider selects the platform | full | full | partial | **conflict** |
| Module has providers, none for the platform | unsupported, **unexplained** | **conflict** | **conflict** | unsupported |
| Module has no providers | full | full | partial | unsupported |

The manifest and the target table win every conflict: the wiki renders what
they say, and `check` fails with `platform-drift` until the annotation agrees.
An unexplained cell fails with `unexplained-platform`.

A declaration inside the module starts from the innermost annotation in force
and may only lower it: one member may be `partial` or `unsupported` where its
module is provided, and says why. A declaration that claims `full` or `partial`
inside a type, module or package that is `unsupported` on that platform is
`platform-drift`.

Cells roll up:

- A module's cell is its own level, lowered to `partial` when the module is
  `full` but a declaration inside it is not.
- A package's cell is `full` when all its exported modules are, `unsupported`
  when all are, and `partial` otherwise.
- A domain (`Core`, `System`, ...) rolls up its packages the same way.

Every `partial` or `unsupported` annotation becomes a callout that carries its
reason text exactly as written, on the declaration's page and under the
package's row on the matrix page. Each package page also shows which provider
implementation each platform selects, its native bindings, and a badge for
every GPU backend its manifest names (Metal, Vulkan, CUDA, WebGPU, Direct3D 12)
with the platforms it is linked on.

## What counts as documented

Coverage is counted over exported symbols: in every module a package's
`btrc.toml` exports, each file-scope declaration, and each class member or
interface method that is not `private`. Names that start with `__` are not
counted. Enum values, enum class variants and struct fields may be documented
and are rendered, but are not counted: their type documents them.

A symbol is documented when its `///` block has a description or at least one
tag. `btrcdoc check` prints the figure:

```text
coverage: 26/26 exported symbols documented (100.0%)
```

## btrcdoc

```text
btrcdoc build --out <dir> [--kind user|compiler] [options] <package roots...>
btrcdoc check [--kind user|compiler] [options] <package roots...>
btrcdoc catalog --out <file> [options] <package roots...>
```

A package root is a directory. Every directory under it that holds a
`btrc.toml` is a package. `--kind user` (the default) documents the exported
modules of those packages. `--kind compiler` documents every `.btrc` file,
private members included, and treats a root without a manifest as one source
tree; a `.c` or `.h` file contributes its `//!` description.

Options shared by the commands:

- `--base <dir>`: the directory import paths are relative to. Give the stdlib
  root when a command is run on one package, so `System/Platform` is still
  `Library.System.Platform`.
- `--prefix <name>`: the first segment of import paths (default `Library`).
- `--targets <file>`: the compilation-target table (see the matrix).

`build` writes a static site: `index.html`, `platforms.html`, one page per
package and per module, and `assets/` with one stylesheet, one script and the
search index. It loads nothing from the network, and its output depends only
on its inputs: entries are sorted and no time or host name is written.

`catalog` writes the documentation strings the LSP catalog needs (see below).

`check` runs every rule and exits with status 1 if any fails. Each problem is
printed as `path:line: [rule] message`, sorted.

| Rule | Fails when |
| --- | --- |
| `doc-syntax` | a block breaks the tag grammar: an unknown tag, a tag missing its text, a malformed `@platform`, a tag on a declaration it cannot describe, a bad `@example` block |
| `unattached-doc` | a `///` block documents nothing |
| `unknown-param` | `@param` names no parameter of the declaration |
| `broken-see` | `@see` names a symbol that does not resolve |
| `undocumented` | an exported symbol has no doc comment |
| `unexplained-platform` | a `partial` or `unsupported` cell has no reason |
| `platform-drift` | an annotation contradicts the providers or the target table |
| `doctest-failed` | an `@example` does not compile, link or exit with status 0 |
| `catalog-drift` | `--catalog <file>` is given and the file differs from what `catalog` would write |

### How doctests run

`btrcdoc` does not link a compiler. It spawns one, so it tests the examples
against whichever compiler it is told to use:

1. `<compiler> --emit-link-plan <plan> <example>.btrc -o <example>.c`
2. `<native-plan> --plan <plan> --generated-c <example>.c --output <example>`
3. `<example>`

`--compiler` defaults to `$BTRCDOC_COMPILER`, then `btrcc`. `--native-plan`
defaults to `$BTRCDOC_NATIVE_PLAN`, then `btrc-native-plan`. `make docs` passes
`$(BTRCDOC_COMPILER)`, which defaults to `bin/btrcc`, the self-hosted compiler.
`--no-doctests` skips the step. Examples are
written to a temporary directory that is removed afterwards.

## The LSP catalog

`src/devex/lsp/catalog/generated.py` carries a `doc` string per builtin member,
per keyword and per intrinsic free function. Its text comes from two places:

- `src/devex/lsp/catalog/docs.toml`, written by `btrcdoc catalog` from the
  `///` summaries of the stdlib's public class members (schema 1, `[[members]]`
  tables). Do not edit it by hand; `make docs` fails when it is stale and
  `make lsp-catalog` writes it again and regenerates the catalog.
- `src/language/builtins_docs.toml`, written by hand, for what the language
  defines without stdlib source (schema 2): `[[keywords]]` for every keyword of
  `grammar.ebnf`, `[[functions]]` for `print`, `len`, `range` and `exit`, and
  `[[members]]` for the members of `string`, `Atomic` and `Span` and the
  intrinsic members of the collections (`Map.forEach`).

The catalog generator (`python3 -m src.compiler.codegen.main generate`) reads
both. A stdlib member with no entry keeps its name as a placeholder, so the
number of placeholders left is the number of members still to document. A
language built-in with no entry, or an entry for something that is not one,
fails generation.

The language server reads `///` blocks from the sources it parses, the stdlib
included, so hover, completion and signature help show a declaration's whole
block: its description, `@param`, `@returns` and `@throws` text, and every
`partial` or `unsupported` `@platform` annotation in force on it (its own, its
type's, its module's and its package's). The catalog strings serve what has no
source: the language built-ins, and members the server meets only through the
catalog.

## Authoring checklist

1. Add `Package.btrc` with the package description and any package-wide
   `@platform` lines.
2. Give each exported module a `//!` block: what it is for, in a sentence, then
   detail.
3. Give every exported symbol a `///` block. Lead with a summary sentence. Add
   `@param` for each parameter whose meaning is not obvious from its name and
   type, `@returns` for what comes back and when it is empty or null, and
   `@throws` for each failure.
4. Read the provider implementations side by side. Wherever one platform
   behaves differently, write `@platform os partial reason` on that member,
   with the difference and the workaround. Where a member cannot work at all,
   write `unsupported`.
5. Add at least one `@example` per type. Keep it runnable.
6. Run `btrcdoc check --base src/stdlib --targets src/language/targets.toml
   <package>` until it prints 100% and no problems, then `make lsp-catalog` so
   editors pick up the new text.
