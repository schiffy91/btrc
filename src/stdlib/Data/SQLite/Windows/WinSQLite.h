#ifndef BTRC_DATA_SQLITE_WINDOWS_H
#define BTRC_DATA_SQLITE_WINDOWS_H

/* The SQLite that Windows ships as winsqlite3.dll.
 *
 * The Windows SDK declares it in winsqlite/winsqlite3.h and links it through
 * winsqlite3.lib. The MinGW toolchain carries neither, so the part of the
 * interface this package calls is declared here and resolved from the DLL at
 * run time. The values and prototypes are SQLite's documented C interface,
 * which is the same in every build of the library. */

#if defined(_M_IX86) || defined(__i386__)
#define BTRC_SQLITE_CALL __stdcall
#else
#define BTRC_SQLITE_CALL
#endif

typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
typedef long long sqlite3_int64;
typedef void(BTRC_SQLITE_CALL *sqlite3_destructor_type)(void *);

#define SQLITE_OK 0
#define SQLITE_BUSY 5
#define SQLITE_LOCKED 6
#define SQLITE_NOMEM 7
#define SQLITE_CANTOPEN 14
#define SQLITE_MISUSE 21
#define SQLITE_ROW 100
#define SQLITE_DONE 101

#define SQLITE_OPEN_READONLY 0x00000001
#define SQLITE_OPEN_READWRITE 0x00000002
#define SQLITE_OPEN_CREATE 0x00000004
#define SQLITE_OPEN_URI 0x00000040
#define SQLITE_OPEN_FULLMUTEX 0x00010000

#define SQLITE_INTEGER 1
#define SQLITE_FLOAT 2
#define SQLITE_TEXT 3
#define SQLITE_BLOB 4
#define SQLITE_NULL 5

#define SQLITE_DBCONFIG_DEFENSIVE 1010

#define SQLITE_TRANSIENT ((sqlite3_destructor_type)-1)

/* Result type, name without the sqlite3_ prefix, parameters. */
#define BTRC_WINSQLITE_FUNCTIONS(X)                                                            \
    X(const char *, libversion, (void))                                                        \
    X(int, open_v2, (const char *, sqlite3 **, int, const char *))                             \
    X(int, close_v2, (sqlite3 *))                                                              \
    X(int, extended_result_codes, (sqlite3 *, int))                                            \
    X(int, busy_timeout, (sqlite3 *, int))                                                     \
    X(int, exec, (sqlite3 *, const char *, int(BTRC_SQLITE_CALL *)(void *, int, char **, char **), void *, char **)) \
    X(const char *, errmsg, (sqlite3 *))                                                       \
    X(int, extended_errcode, (sqlite3 *))                                                      \
    X(const char *, errstr, (int))                                                             \
    X(int, changes, (sqlite3 *))                                                               \
    X(int, total_changes, (sqlite3 *))                                                         \
    X(sqlite3_int64, last_insert_rowid, (sqlite3 *))                                           \
    X(int, get_autocommit, (sqlite3 *))                                                        \
    X(int, db_readonly, (sqlite3 *, const char *))                                             \
    X(int, limit, (sqlite3 *, int, int))                                                       \
    X(int, prepare_v2, (sqlite3 *, const char *, int, sqlite3_stmt **, const char **))         \
    X(int, finalize, (sqlite3_stmt *))                                                         \
    X(int, step, (sqlite3_stmt *))                                                             \
    X(int, reset, (sqlite3_stmt *))                                                            \
    X(int, clear_bindings, (sqlite3_stmt *))                                                   \
    X(int, stmt_readonly, (sqlite3_stmt *))                                                    \
    X(int, bind_parameter_count, (sqlite3_stmt *))                                             \
    X(int, bind_parameter_index, (sqlite3_stmt *, const char *))                               \
    X(int, bind_null, (sqlite3_stmt *, int))                                                   \
    X(int, bind_int64, (sqlite3_stmt *, int, sqlite3_int64))                                   \
    X(int, bind_double, (sqlite3_stmt *, int, double))                                         \
    X(int, bind_text, (sqlite3_stmt *, int, const char *, int, sqlite3_destructor_type))       \
    X(int, bind_blob, (sqlite3_stmt *, int, const void *, int, sqlite3_destructor_type))       \
    X(int, column_count, (sqlite3_stmt *))                                                     \
    X(const char *, column_name, (sqlite3_stmt *, int))                                        \
    X(int, column_type, (sqlite3_stmt *, int))                                                 \
    X(sqlite3_int64, column_int64, (sqlite3_stmt *, int))                                      \
    X(double, column_double, (sqlite3_stmt *, int))                                            \
    X(const unsigned char *, column_text, (sqlite3_stmt *, int))                               \
    X(const void *, column_blob, (sqlite3_stmt *, int))                                        \
    X(int, column_bytes, (sqlite3_stmt *, int))

typedef struct BtrcWinSQLite {
#define BTRC_WINSQLITE_FIELD(result, name, parameters) result(BTRC_SQLITE_CALL *name) parameters;
    BTRC_WINSQLITE_FUNCTIONS(BTRC_WINSQLITE_FIELD)
#undef BTRC_WINSQLITE_FIELD
    /* Variadic, so it is cdecl on every architecture. */
    int (*db_config)(sqlite3 *, int, ...);
} BtrcWinSQLite;

/* The functions of winsqlite3.dll, loaded on first use from the system
 * directory. NULL when the DLL or one of the functions is missing. */
const BtrcWinSQLite *btrcWinSQLite(void);

#define sqlite3_libversion btrcWinSQLite()->libversion
#define sqlite3_open_v2 btrcWinSQLite()->open_v2
#define sqlite3_close_v2 btrcWinSQLite()->close_v2
#define sqlite3_extended_result_codes btrcWinSQLite()->extended_result_codes
#define sqlite3_busy_timeout btrcWinSQLite()->busy_timeout
#define sqlite3_exec btrcWinSQLite()->exec
#define sqlite3_errmsg btrcWinSQLite()->errmsg
#define sqlite3_extended_errcode btrcWinSQLite()->extended_errcode
#define sqlite3_errstr btrcWinSQLite()->errstr
#define sqlite3_changes btrcWinSQLite()->changes
#define sqlite3_total_changes btrcWinSQLite()->total_changes
#define sqlite3_last_insert_rowid btrcWinSQLite()->last_insert_rowid
#define sqlite3_get_autocommit btrcWinSQLite()->get_autocommit
#define sqlite3_db_readonly btrcWinSQLite()->db_readonly
#define sqlite3_limit btrcWinSQLite()->limit
#define sqlite3_db_config btrcWinSQLite()->db_config
#define sqlite3_prepare_v2 btrcWinSQLite()->prepare_v2
#define sqlite3_finalize btrcWinSQLite()->finalize
#define sqlite3_step btrcWinSQLite()->step
#define sqlite3_reset btrcWinSQLite()->reset
#define sqlite3_clear_bindings btrcWinSQLite()->clear_bindings
#define sqlite3_stmt_readonly btrcWinSQLite()->stmt_readonly
#define sqlite3_bind_parameter_count btrcWinSQLite()->bind_parameter_count
#define sqlite3_bind_parameter_index btrcWinSQLite()->bind_parameter_index
#define sqlite3_bind_null btrcWinSQLite()->bind_null
#define sqlite3_bind_int64 btrcWinSQLite()->bind_int64
#define sqlite3_bind_double btrcWinSQLite()->bind_double
#define sqlite3_bind_text btrcWinSQLite()->bind_text
#define sqlite3_bind_blob btrcWinSQLite()->bind_blob
#define sqlite3_column_count btrcWinSQLite()->column_count
#define sqlite3_column_name btrcWinSQLite()->column_name
#define sqlite3_column_type btrcWinSQLite()->column_type
#define sqlite3_column_int64 btrcWinSQLite()->column_int64
#define sqlite3_column_double btrcWinSQLite()->column_double
#define sqlite3_column_text btrcWinSQLite()->column_text
#define sqlite3_column_blob btrcWinSQLite()->column_blob
#define sqlite3_column_bytes btrcWinSQLite()->column_bytes

#endif
