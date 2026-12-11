# `Library.Data.SQLite`

SQLite databases behind one API on every target. `import Library.Data.SQLite;`
brings in the whole group.

| Module | Owns |
|--------|------|
| `Library.Data.SQLite.SQLiteDatabase` | `SQLiteDatabase` (a connection), `SQLiteStatement` (a prepared statement), `SQLiteTransaction` (rolls back at scope exit), `SQLite` (library version), and the enums `SQLiteCode`, `SQLiteLocking` and `SQLiteBound`. |
| `Library.Data.SQLite.SQLiteRow` | `SQLiteValue` (one value to bind or one value read), `SQLiteRow`, `SQLiteRows` (a finished result for `for row in`) and `SQLiteType`. Values only, no I/O. |

```btrc
import Library.Data.SQLite;

SQLiteDatabase catalog = SQLiteDatabase.create(path, 2000);
catalog.execute("CREATE TABLE IF NOT EXISTS photo(id INTEGER PRIMARY KEY, name TEXT NOT NULL, rating INTEGER)");
{
	SQLiteTransaction transaction = catalog.begin(SQLITE_LOCKING_IMMEDIATE);
	SQLiteStatement insert = catalog.prepare("INSERT INTO photo(name, rating) VALUES (?, :rating)");
	for name in names {
		insert.bindText(1, name);
		insert.bindNamed(":rating", SQLiteValue.ofNull());
		insert.run();
	}
	transaction.commit();
}
for row in catalog.query("SELECT id, name FROM photo WHERE rating IS NULL ORDER BY name") {
	print(f"{row.getInt(0)} {row.getText(1)}");
}
```

Leaving the block before `commit`, by a `throw` or a `return`, rolls the
transaction back.

## Errors

A failure throws a string: `SQLite: <SQLite's message> (code <extended result
code>) in: <the SQL>`. Opening throws `SQLite: cannot open <path>: <message>
(code <code>)`. `lastErrorCode` keeps the extended code of the latest failure
and `lastPrimaryErrorCode` its low byte, which `SQLiteCode` names. A file that
is not a database fails when it is opened, with code 26, not at the first
query.

## Threads

A connection and its statements belong to one thread at a time. To read while
another thread writes, give the reader its own connection. With `PRAGMA
journal_mode=WAL` a reader does not wait for a writer, and each read
transaction sees one committed state. `tests/native/sqlite/ConcurrencyCases.btrc`
checks that.

## Which SQLite a program gets

| Target | Library | Unit |
|--------|---------|------|
| macOS, iOS, iPadOS | The system's `libsqlite3`, linked | `Apple/SystemSQLite.c` |
| Windows | `winsqlite3.dll`, loaded from the system directory at run time | `Windows/WinSQLite.c` |
| Linux, Android, web | SQLite 3.53.3, compiled from `Bundled/` | `Bundled/BundledSQLite.c`, `Bundled/Amalgamation.c` |

`SQLite.libraryVersion()` and `SQLite.isBundled()` report it. The system
libraries are whatever version the operating system ships, so a program that
needs a recent feature (STRICT tables need 3.37) checks the version. On
Windows, opening a database throws when `winsqlite3.dll` is missing or lacks
one of the functions the package calls. On the web the database lives in
Emscripten's file system, which is in memory unless the program mounts a
persistent one.

The three units share `SQLiteNativeImplementation.h`. Each unit declares
SQLite's interface its own way first: the SDK's `<sqlite3.h>`, the first-party
declarations in `Windows/WinSQLite.h`, or the bundled `sqlite3.h`. No unit
outside `Bundled/` includes a bundled file.

## The bundled amalgamation

`Bundled/sqlite3.c` and `Bundled/sqlite3.h` are third-party source, carried
by the owner decision recorded in `tests/stdlib-dependencies.toml` under
`[[vendored-sources]]`. That row pins both files by SHA-256 and limits them to
this package on Android, Linux and the web. `python3 -m tests.harness.native
check` fails when either file changes or when anything else includes them.

| | |
|---|---|
| Version | SQLite 3.53.3, source id `2026-06-26 20:14:12 d4c0e51e4aeb96955b99185ab9cde75c339e2c29c3f3f12428d364a10d782c62` |
| License | Public domain |
| Source | `https://sqlite.org/2026/sqlite-src-3530300.zip`, SRI hash `sha256-u4C/ijv/wZJBzoq6WkvHTpw5gAE8sLXw8JdqmVFpQq8=` |
| Fetched as | `sqlite.src` of nixpkgs `38ecf12a383071a988ae94e929e06447d74a34e4`, from the Nix binary cache |
| `sqlite3.c` | 9514279 bytes, SHA-256 `87497ab605bedd0dbee27a209c1eeff8c89b229b13f921a7efdbb81a13f779fd` |
| `sqlite3.h` | 690838 bytes, SHA-256 `4ff81af4849acabc76fc8349abb926814395072617ca18e08800abf734ab7612` |

The files are what SQLite's own build writes, unmodified. This Nix expression
reproduces them:

```nix
let
  pkgs = (builtins.getFlake "github:NixOS/nixpkgs/38ecf12a383071a988ae94e929e06447d74a34e4").legacyPackages.${builtins.currentSystem};
in pkgs.runCommandCC "sqlite-amalgamation-3.53.3" { src = pkgs.sqlite.src; nativeBuildInputs = [ pkgs.unzip ]; } ''
  unzip -q $src
  cd sqlite-src-*
  ./configure > configure.log
  make sqlite3.c sqlite3.h > make.log
  mkdir -p $out
  cp sqlite3.c sqlite3.h $out/
''
```

Build it with `nix build --impure -f <file>`, compare the two SHA-256 values,
and to move to a new SQLite replace both files and both pins in one change.

`Bundled/Options.h` fixes the compile-time options, and both bundled units
include it first: thread-safe (serialized), no extension loading, double
quotes never mean a string literal, no memory statistics, no deprecated
interfaces, no shared cache, and temporary tables in memory on Android and the
web.

`sqlite3.c` is compiled only through `Bundled/Amalgamation.c`, under the same
`-std=c11 -pedantic-errors -Wall -Wextra -Werror` as first-party C. It raises
no diagnostic with zig cc for Linux, the Android NDK r29 clang, Apple clang, or
GCC 15.2 building for macOS (GCC on Linux has not been run). Emscripten 5.0.6
raises `-Wunused-parameter` ten times, because it
turns memory mapping off and the functions that would map a file then ignore
their arguments. `Amalgamation.c` silences that one warning, for that one
include, under Emscripten only. Nothing is silenced for any other compiler.
