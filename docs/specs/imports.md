# Imports and compilation units

Status: **normative language contract**.

btrc resolves source dependencies before semantic analysis. Dependency edges
have language meaning; they are not merely an ordering hint.

## Strict visibility

Strict visibility is the default for compiler APIs and command-line tools. A
source file may reference a language-owned top-level symbol only when the file
that owns the symbol is visible through the dependency graph.

Visibility covers:

- classes, interfaces, functions, structs, enums, rich enums, and typedefs;
- top-level variables, including references from other global initializers;
- bare members of simple enums; and
- compiler-recognized source macros declared with `#define`.

Lexical locals, parameters, loop and catch bindings, and generic parameters do
not create import requirements. Compiler built-ins and names supplied by an
external C header are not owned by a btrc source file and therefore are outside
this graph check.

A list or map literal names no symbol, so it creates no import requirement of
its own; `for x in [1, 2, 3]` needs no import when some module of the program
declares `Vector`. Where the literal must become a collection value, as a
`var` initializer or a for-in iterable, the program must declare that class
(`Vector` for a list literal, `Map` for a map literal). Otherwise both
compilers reject the literal with `List literal needs the Vector class; add
'import Library.Core.Collections.Vector;'` (or the `Map` equivalent). A literal whose type is
inferred, wherever it stands (nested in another literal, in a lambda, a
conditional or a receiver), takes its type from its first element or entry,
and another one that does not fit is rejected (`Map value 1 has type 'string'
but expected 'int'`); a null entry fits only a type that can hold null, and an
empty `[]` or `{}` entry takes the literal's type. A literal written into
storage whose type it fills, such as an array, a declared `Vector<Animal>`, an
assignment, a return, a field or parameter default, or a `Map<string, double>`
parameter, follows that type instead, and each element is checked against it:
`[1, 2]` passed as `Vector<double>` is a `Vector<double>`, and
`[Dog(), Bird()]` fills a `Vector<Animal>`.

`--strict-imports` remains accepted as an explicit assertion of the default.
`--relaxed-imports` is the only compatibility opt-out. Relaxed mode preserves
the legacy implicit-stdlib behavior and does not enforce per-file visibility.

## `import` is directed

For an edge `a.btrc -> b.btrc` created by `import`:

- declarations in `a.btrc` may reference declarations in `b.btrc`;
- that visibility is transitive through imports made by `b.btrc`;
- `b.btrc` does not gain visibility into `a.btrc`; and
- two modules imported by the same parent do not automatically see one
  another.

Directory and standard-library import forms create one directed edge to every
resolved module. Each imported module must still declare its own dependencies.

```btrc
import Library.System.FileSystem;
import Library.{Core.Text.Regex, System.Platform};
import ./Model.btrc;
import ./commands/*;
```

## Types with the same name in different packages

Two files may each declare a class, an interface or an `enum class` with the
same name. A program is still one C namespace, so each compiler renames every
such declaration outside the standard library before analysis:

- a declaration in a package becomes `<package>__<Name>`, where `<package>`
  is the `name` in the package's `btrc.toml`;
- a file outside any package uses the name of its directory;
- when two modules of one package declare the name, the module joins the
  qualifier: `<package>_<Module>__<Name>`; and
- a standard library declaration keeps its plain name.

Each reference is then bound to the declaration its file means, trying in
order: the one declared in the same file, the one in a module the file
imports directly, the one in the file's own package, and the only one the
file can reach at all. A reference that still fits two declarations is an
error that names both owners:

```text
error: 'Clock' is ambiguous here: package 'audio' and package 'video' each
declare it and this file can use both; write the qualified name, such as
'audio__Clock'
```

A qualified name is an ordinary identifier, `<qualifier>__<Name>`, and it is
valid wherever the bare name is: as a type, a constructor, a parent, or the
left side of a static call. It names the type whether or not the program
currently has a collision, so code written to settle one keeps compiling
when the other declaration goes away.

```btrc
import audio.Scheduler;
import video.Scheduler;
import Library.Core.Text.Glob;

audio__Clock first = audio__Clock(1);
Vector<video__Scheduler> queues = [];
bool source = Library__Glob.matches("*.btrc", path);   // the standard library's Glob
```

The qualifier is the package name, the package name and module
(`app_Fast__Clock`) when the package declares the name twice, the directory
name for a file outside any package, and `Library` for the standard library.
The file must still be able to reach the module that declares the type: a
qualified name does not replace an import. A dotted form (`audio.Clock`) is
not part of the language, because in a type position it reads as member
access.

A local variable, parameter or type parameter of the same name still hides the
type inside its scope and is never renamed. Two declarations of one name in the
same file, or two in the standard library, remain a duplicate. A name declared
once is left alone, so a program without a collision compiles to the same C as
before. Diagnostics and the generated C show the qualified name
(`audio__Clock`). Relaxed mode does no per-file binding, so there a repeated
name is still a duplicate and a qualified name is not recognized.

Incremental builds: the renames a program applies are part of every module's
cache key, so adding or removing a colliding declaration recompiles the
modules of that program once.

## The Core prelude

In strict mode every user source file imports the modules listed under
`prelude` in `src/stdlib/Core/btrc.toml` without writing an import: `Vector`,
`Map`, `Set`, `Array`, `List`, `Iterable`, `Bytes`, `StringBuilder`, `Strings`,
`Math`, `JSON`, `DateTime` and `Timer`. The resolver adds one directed edge
from each user file to each prelude module, so the visibility rules above
apply to them unchanged.

A prelude module is left out of a compilation when a user file declares a
top-level name that the module, or a module it imports, also declares. A
program that defines its own `Vector` therefore compiles, and loses the
library one. Every other standard-library module needs an explicit import.

## `#include` creates one compilation unit

`#include "fragment.btrc"` is the legacy textual-composition operation. Files
connected by btrc `#include` edges form one compilation unit, so visibility is
reciprocal within that include-connected component. The component can use the
directed imports made by any of its members, but an imported module cannot see
back into the including component unless it imports it itself.

C header includes remain C preprocessor directives and do not create btrc
declaration ownership.

## Resolution and deduplication

Declarations are textually composed once, using canonical file identity to
break cycles and repeated imports. The dependency graph retains every resolved
edge even when a target's text was already composed; visibility therefore does
not depend on which importer happened to reach the file first.

Explicit imports are always resolved. In strict mode every program and
`--build-package` build also imports the Core prelude (the modules
`src/stdlib/Core/btrc.toml` lists under `prelude`), so `Vector`, `Map`,
`Strings` and the rest need no import. `--no-stdlib` composes no stdlib
implicitly: it turns the Core prelude off in strict mode and the whole-stdlib
composition off in relaxed compatibility mode. A file compiled with it imports
each stdlib module it names, and a strict-import diagnostic for a prelude name
says that `--no-stdlib` left the prelude out.

Both reference and self-hosted compilers must produce the same visibility
decision and source-mapped diagnostic for the same dependency graph.
