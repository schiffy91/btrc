# Getting started

btrc compiles a `.btrc` source file to one C11 file, and a C compiler turns
that file into a native program. This page builds the compiler, compiles a
first program and points at the rest of the guide.

## Build the compiler

The repository's Nix shell supplies Python, a C compiler and the other tools.
Without Nix you need Python 3.14 or later and a C11 compiler.

```bash
nix develop
make NIX= build        # writes bin/btrcpy
```

`bin/btrcpy` is the reference compiler, written in Python. `make btrcc` builds
`bin/btrcc`, the compiler written in btrc itself. They accept the same
language and the same arguments, and the test corpus runs through both.
Inside the shell, `btrc-format` and `btrc-lsp` are also on the path.

## A first program

Save this as `words.btrc`:

```btrc
class Counter {
    private Map<string, int> counts = {};

    public void add(string word) {
        self.counts.put(word, self.counts.getOrDefault(word, 0) + 1);
    }

    public int of(string word) { return self.counts.getOrDefault(word, 0); }
}

int main() {
    Counter counter = Counter();
    for word in Strings.split("the quick fox jumps over the lazy dog", " ") {
        counter.add(word);
    }
    print(f"the: {counter.of("the")}, fox: {counter.of("fox")}, cat: {counter.of("cat")}");
    return 0;
}
```

Compile it, build the C and run the result:

```bash
./bin/btrcpy words.btrc -o words.c
cc -std=c11 words.c -o words -lm -lpthread
./words
```

```text
the: 2, fox: 1, cat: 0
```

The program never calls `free` and has no header file or import line.
`Counter` and its map are reference counted and released when `main` returns. `Map`, `Strings` and
the other everyday types come from the Core prelude, which every file imports
without saying so.

## What the compiler writes

`words.c` is self-contained: it holds the program, the parts of the standard
library the program uses and the runtime helpers they need. Any C11 compiler
can build it. The repository tests the generated C with GCC and Clang.

A program that uses a package with native code (a window, a socket, a C
library of your own) also needs a link plan, which
[Packages and interop](packages-and-interop.md) covers.

The compiler can stop after any stage and print what it has:

| Flag | Output |
| --- | --- |
| `--emit-tokens` | The token stream |
| `--emit-ast` | The parsed AST |
| `--emit-ir` | The IR before optimization |
| `--emit-optimized-ir` | The IR after optimization |
| (none) | The C file |

`--debug` adds `#line` directives so a C debugger shows btrc source lines.
`--target OS-ARCH` compiles for another platform, for example
`--target linux-x86_64`. `./bin/btrcpy --help` lists every option.

## Imports

A file imports the standard-library modules it uses, apart from the prelude:

```btrc
import Library.Core.Math.Random;
import Library.System.Platform;

int main() {
    Random rng = Random();
    rng.seed(7);
    int roll = rng.randint(1, 6);
    print(roll >= 1 && roll <= 6 ? "rolled" : "out of range");
    print(Platform.isWindows() ? "windows" : "unix");
    return 0;
}
```

An import path is the module's path under `src/stdlib`. Your own files are
imported by relative path (`import ./Model.btrc;`), and packages by name.
[The language guide](language.md#imports) has the forms, and
[`src/stdlib/README.md`](../../src/stdlib/README.md) lists what the library
holds.

## Formatting and the editor

`btrc-format check words.btrc` reports whether a file follows the standard
style, and `btrc-format write words.btrc` rewrites it. The style is described
in [the formatter guide](../devex/formatter.md).

`make extension` packages the VS Code extension as a `.vsix`. It provides
syntax highlighting, the language server (completion, hover, navigation,
signature help) and the debugger adapter.

## Where to go next

- [The language](language.md): types, classes, generics, collections, errors.
- [Memory and concurrency](memory-and-concurrency.md): reference counting,
  ownership keywords, threads and realtime code.
- [GPU and ML](gpu-and-ml.md): functions that run on the GPU.
- [Packages and interop](packages-and-interop.md): `btrc.toml`, dependencies
  and binding C libraries.
- [Cookbook](cookbook.md): short programs for common tasks.
