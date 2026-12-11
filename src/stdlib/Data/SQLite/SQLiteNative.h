#ifndef BTRC_DATA_SQLITE_NATIVE_H
#define BTRC_DATA_SQLITE_NATIVE_H

/* The C boundary of Library.Data.SQLite. It names no SQLite type, so the same
 * header serves the system library (macOS, iOS, Windows) and the bundled
 * amalgamation (Linux, Android, Web).
 *
 * A connection and its statements belong to one thread at a time. A function
 * that returns int returns 0 on success and SQLite's extended result code on
 * failure; the message for the latest failure stays on the connection.
 * Strings and byte buffers a function returns stay valid until the next call
 * on the same handle. */

typedef struct BtrcSQLiteConnection BtrcSQLiteConnection;
typedef struct BtrcSQLiteStatement BtrcSQLiteStatement;

/* The library in use. */
const char *btrcSQLiteLibraryVersion(void);
int btrcSQLiteLibraryBundled(void);

/* access: 0 read-only, 1 read-write, 2 read-write and create. Returns NULL
 * only when memory is exhausted; a failed open returns a connection that is
 * not open and carries the reason. */
BtrcSQLiteConnection *btrcSQLiteOpen(const char *path, int access, int immutable, int busyTimeoutMs);
void btrcSQLiteRelease(BtrcSQLiteConnection *connection);
int btrcSQLiteIsOpen(BtrcSQLiteConnection *connection);
int btrcSQLiteCloseNow(BtrcSQLiteConnection *connection);
int btrcSQLiteErrorCode(BtrcSQLiteConnection *connection);
const char *btrcSQLiteErrorMessage(BtrcSQLiteConnection *connection);
int btrcSQLiteExecute(BtrcSQLiteConnection *connection, const char *sql);
int btrcSQLiteSetBusyTimeout(BtrcSQLiteConnection *connection, int milliseconds);
long long btrcSQLiteChanges(BtrcSQLiteConnection *connection);
long long btrcSQLiteTotalChanges(BtrcSQLiteConnection *connection);
long long btrcSQLiteLastInsertRowId(BtrcSQLiteConnection *connection);
int btrcSQLiteInTransaction(BtrcSQLiteConnection *connection);
int btrcSQLiteIsReadOnly(BtrcSQLiteConnection *connection);
/* Defensive mode refuses SQL that could corrupt the database file. */
int btrcSQLiteSetDefensive(BtrcSQLiteConnection *connection, int enabled);
/* Sets one of SQLite's run-time limits, numbered as SQLITE_LIMIT_*, and
 * returns the value it had; a negative value only reads it. Returns -1 for a
 * closed connection or an unknown limit. */
int btrcSQLiteLimit(BtrcSQLiteConnection *connection, int limit, int value);

/* Returns NULL when the SQL does not compile, holds no statement or holds
 * more than one; the connection carries the reason. */
BtrcSQLiteStatement *btrcSQLitePrepare(BtrcSQLiteConnection *connection, const char *sql);
void btrcSQLiteFinalize(BtrcSQLiteStatement *statement);
/* Finalizes the statement and keeps the handle, which then reports closed. */
void btrcSQLiteStatementCloseNow(BtrcSQLiteStatement *statement);
int btrcSQLiteStatementIsOpen(BtrcSQLiteStatement *statement);
int btrcSQLiteStatementErrorCode(BtrcSQLiteStatement *statement);
const char *btrcSQLiteStatementErrorMessage(BtrcSQLiteStatement *statement);
int btrcSQLiteStatementIsReadOnly(BtrcSQLiteStatement *statement);
long long btrcSQLiteStatementChanges(BtrcSQLiteStatement *statement);
/* 1 when a row is ready, 0 when the statement is done, -1 on failure. */
int btrcSQLiteStep(BtrcSQLiteStatement *statement);
int btrcSQLiteReset(BtrcSQLiteStatement *statement);
int btrcSQLiteClearBindings(BtrcSQLiteStatement *statement);
int btrcSQLiteParameterCount(BtrcSQLiteStatement *statement);
int btrcSQLiteParameterIndex(BtrcSQLiteStatement *statement, const char *name);
int btrcSQLiteBindNull(BtrcSQLiteStatement *statement, int index);
int btrcSQLiteBindInt64(BtrcSQLiteStatement *statement, int index, long long value);
int btrcSQLiteBindDouble(BtrcSQLiteStatement *statement, int index, double value);
int btrcSQLiteBindText(BtrcSQLiteStatement *statement, int index, const char *text);
int btrcSQLiteBindBlob(BtrcSQLiteStatement *statement, int index, const unsigned char *data, int length);
int btrcSQLiteColumnCount(BtrcSQLiteStatement *statement);
const char *btrcSQLiteColumnName(BtrcSQLiteStatement *statement, int column);
/* 0 null, 1 integer, 2 real, 3 text, 4 blob. */
int btrcSQLiteColumnType(BtrcSQLiteStatement *statement, int column);
long long btrcSQLiteColumnInt64(BtrcSQLiteStatement *statement, int column);
double btrcSQLiteColumnDouble(BtrcSQLiteStatement *statement, int column);
const char *btrcSQLiteColumnText(BtrcSQLiteStatement *statement, int column);
const unsigned char *btrcSQLiteColumnBlob(BtrcSQLiteStatement *statement, int column);
int btrcSQLiteColumnBytes(BtrcSQLiteStatement *statement, int column);

#endif
