#ifndef BTRC_DATA_SQLITE_BUNDLED_OPTIONS_H
#define BTRC_DATA_SQLITE_BUNDLED_OPTIONS_H

/* The compile-time options of the bundled SQLite, fixed here so that the
 * amalgamation and the code that calls it always agree. */

/* Serialized: a connection may be shared between threads. */
#define SQLITE_THREADSAFE 1
/* No run-time extension loading, so the library needs no dlopen. */
#define SQLITE_OMIT_LOAD_EXTENSION 1
/* A double-quoted name is an identifier, never a string literal. */
#define SQLITE_DQS 0
/* No global allocation counters, and none of the interfaces SQLite keeps
 * only for old programs. */
#define SQLITE_DEFAULT_MEMSTATUS 0
#define SQLITE_OMIT_DEPRECATED 1
#define SQLITE_OMIT_SHARED_CACHE 1
/* A busy timeout waits in milliseconds; without usleep it waits in whole
 * seconds. */
#define HAVE_USLEEP 1
#define HAVE_LOCALTIME_R 1
#define HAVE_GMTIME_R 1
/* Android and the browser have no temporary directory SQLite can find, so
 * temporary tables and indices live in memory there. */
#if defined(__ANDROID__) || defined(__EMSCRIPTEN__)
#define SQLITE_TEMP_STORE 3
#else
#define SQLITE_TEMP_STORE 2
#endif

#endif
