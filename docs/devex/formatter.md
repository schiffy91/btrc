# BTRC formatter

`btrc-format` is the syntax-validated BTRC style checker and writer. It parses
each input with the compiler frontend, formats through a lossless token/trivia
model, then proves the result preserves compiler tokens and comment contents.

It is a compiled btrc program (`src/devex/format/`) that formats files in
worker processes, one for each CPU by default. `make format-btrc-check`
builds it into `build/format/bin/btrc-format` on first use: a few seconds with
`bin/btrcc`, about a minute with the reference compiler in a checkout that has
no `bin/btrcc` yet.

```bash
# From this checkout: the repository gate (`src` and `tests`, minus the
# intentional fixtures in the Makefile's BTRC_FORMAT_EXCLUDES).
make format-btrc-check
make format-btrc        # rewrite the same set in place

# Individual files or directories.
nix develop -c btrc-format check --diff App.btrc
nix develop -c btrc-format write App.btrc

# From a pinned flake input.
nix run github:schiffy91/btrc#btrc-format -- check App.btrc
```

Directories are searched recursively for `.btrc` files in stable path order.
Check mode returns `0` when clean, `1` when files would change, and `2` for
usage, parse, read, or write failures. Write mode replaces changed files
atomically and preserves their permission bits.

`--jobs N` sets the number of worker processes. Output does not depend on it:
diffs and diagnostics are printed in path order whichever worker finishes
first.

`--exclude FILE` omits one exact file discovered beneath the requested paths
and is repeatable. A missing, misspelled, or undiscovered exclusion is an error,
so an intentional syntax/layout fixture cannot turn a repository gate into a
false green through a broad glob.

## Default style

- Tabs; four columns are used only when tabs must be measured.
- Unlimited line width.
- Function/method signatures and control conditions occupy one physical line.
- Ordinary calls, assignments, returns, and expression statements occupy one
  physical line. Explicitly multiline collection/table literals retain their
  structural layout unless `--single-line-data` is set.
- An opening parenthesis stays with its construct. An explicitly multiline
  construct puts its closing parenthesis on its own line.
- Trivial bodies are compact, for example
  `public int getNumber() { return 0; }`.
- Consecutive functions have one blank line. Consecutive fields and both class
  edges have none.
- Imports form two stable groups: standard-library `Library.*` imports first,
  then user BTRC imports and compatibility `#include` directives. Relative
  order within each group is retained, groups have one blank line between
  them, and entries within a group have none. C extern declarations are ordinary declarations, not imports.

## Overrides

Every default is a command-line option and applies identically in `check` and
`write` modes:

```text
--indent-style tabs|spaces
--indent-width N
--line-width N                         # 0 means unlimited
--exclude FILE                         # repeatable exact fixture path
--jobs N                               # worker processes; one per CPU by default
--[no-]single-line-signatures
--[no-]single-line-conditions
--[no-]single-line-statements
--[no-]single-line-data
--opening-paren same-line|next-line
--multiline-closing-paren own-line|same-line
--[no-]compact-trivial-functions
--blank-lines-between-functions N
--blank-lines-between-fields N
--blank-lines-after-class-opening N
--blank-lines-before-class-closing N
--[no-]group-imports
--blank-lines-between-import-groups N
--blank-lines-within-import-groups N
```

`--line-width` wraps signatures at parameter commas and conditions at top-level
boolean operators. An indivisible token may exceed the requested width. A line
comment inside a construct prevents that construct from being joined, because
joining would change which source the comment owns.

## The Python reference

`src/devex/formatter/` is the formatter the compiled program was ported from,
kept the way `btrcpy` is kept beside `btrcc`: `python3 -m src.devex.formatter`
takes the same command line and prints the same bytes, and
`tests/unit/formatter/test_compiled_parity.py` fails on any difference over
every `.btrc` file under `src` and `tests`. Set `BTRC_FORMAT_PARITY_ROOTS` to
more directories, separated like `PATH`, to compare over them as well. The
rest of `tests/unit/formatter/` runs against both.

The two differ where the two compilers do. The compiled formatter parses with
the self-hosted compiler and the reference with the Python one, so a file
that does not parse is refused with the same code, line and column but in
that parser's words, and a few malformed files are refused by one parser
only. The parity test records examples of both.

Inside `nix develop`, `btrc-format` runs `build/format/bin/btrc-format` when it
is newer than its sources and the reference otherwise, so the shell never
waits for a compile. `nix run .#btrc-format` is always the compiled program.

## In the editor

The language server formats with the reference engine in its own process: `textDocument/formatting`
formats the whole buffer and `textDocument/rangeFormatting` keeps only the
changed lines that overlap the selection. Layout and indentation depend on the
whole file, so a range is formatted in that context; a range whose edit alone
would change the token stream, such as part of an import block that regroups,
is refused. The client's `insertSpaces` and `tabSize` choose the indent style
and width, and every other setting is the default style above. A buffer that
does not parse gets no edits, and the reason goes to the server's log.

The VS Code extension turns on `editor.formatOnSave` for btrc files, with this
server as the default formatter and tabs four wide. Turn it off with
`"[btrc]": { "editor.formatOnSave": false }`. The `btrc: Format Document`
command formats the active btrc editor through the server whichever formatter
VS Code would otherwise pick.
