/* The bundled SQLite. sqlite3.c is compiled only through this unit, so that
 * Options.h always comes first and so that the warnings it would raise under
 * the tree's strict flags are silenced for that one file and nothing else.
 *
 * sqlite3.c and sqlite3.h are SQLite 3.53.3, unmodified. ../README.md says
 * where they come from and tests/stdlib-dependencies.toml pins their SHA-256. */

#include "Options.h"

/* SQLite 3.53.3 compiles without a diagnostic under -std=c11
 * -pedantic-errors -Wall -Wextra with zig cc for Linux, the Android NDK's
 * clang, Apple clang, and GCC 15 building for macOS. Emscripten turns memory
 * mapping off, which leaves ten parameters of the functions that would map a
 * file unused. */
#if defined(__clang__) || defined(__GNUC__)
#pragma GCC diagnostic push
#if defined(__EMSCRIPTEN__)
#pragma GCC diagnostic ignored "-Wunused-parameter"
#endif
#endif

#include "sqlite3.c"

#if defined(__clang__) || defined(__GNUC__)
#pragma GCC diagnostic pop
#endif
