#ifndef BTRC_DATA_SQLITE_NATIVE_IMPLEMENTATION_H
#define BTRC_DATA_SQLITE_NATIVE_IMPLEMENTATION_H

/* The functions of SQLiteNative.h, written once against SQLite's C interface.
 *
 * One unit for each kind of target includes this file after it has declared
 * that interface and the lock below: Apple/SystemSQLite.c from the system's
 * sqlite3.h, Windows/WinSQLite.c from the function table of winsqlite3.dll,
 * Bundled/BundledSQLite.c from the bundled library's sqlite3.h. Keeping the
 * choice in those units means no unit names a library its target lacks.
 *
 * The including unit supplies:
 *   BtrcSQLiteLock, lockInit, lockDestroy, lockEnter, lockLeave
 *       Cleanup may arrive from a thread other than the one using the
 *       connection, so the statement list and the reference count have
 *       their own lock.
 *   backendReady
 *       Whether the library can be called at all.
 *
 * BTRC_SQLITE_TEST_LINKS_BUNDLED is set only by the test that links the
 * bundled library into a macOS program in place of the system one, so that
 * the program reports what it runs. */

#include "SQLiteNative.h"

#include <stdlib.h>
#include <string.h>

struct BtrcSQLiteStatement {
    BtrcSQLiteConnection *connection;
    sqlite3_stmt *raw; /* NULL once finalized or once the connection closed */
    int linked; /* in the connection's list */
    BtrcSQLiteStatement *previous;
    BtrcSQLiteStatement *next;
};

struct BtrcSQLiteConnection {
    BtrcSQLiteLock lock;
    sqlite3 *raw; /* NULL when not open */
    BtrcSQLiteStatement *statements;
    int references; /* the owner, and one for each statement */
    int released;   /* the owner let go while statements were still open */
    int code;       /* the latest failure */
    char *message;
};

static char *copyText(const char *text) {
    size_t length = strlen(text) + 1;
    char *copy = malloc(length);
    if (copy != NULL) {
        memcpy(copy, text, length);
    }
    return copy;
}

static int fail(BtrcSQLiteConnection *connection, int code, const char *message) {
    free(connection->message);
    connection->message = copyText(message != NULL ? message : "unknown error");
    connection->code = code;
    return code;
}

/* Records what SQLite reports for the call that just failed. */
static int failFromLibrary(BtrcSQLiteConnection *connection, int code) {
    int extended = sqlite3_extended_errcode(connection->raw);
    return fail(connection, extended != SQLITE_OK ? extended : code, sqlite3_errmsg(connection->raw));
}

static void dropReference(BtrcSQLiteConnection *connection) {
    lockEnter(&connection->lock);
    int remaining = --connection->references;
    lockLeave(&connection->lock);
    if (remaining == 0) {
        lockDestroy(&connection->lock);
        free(connection->message);
        free(connection);
    }
}

const char *btrcSQLiteLibraryVersion(void) { return backendReady() ? sqlite3_libversion() : ""; }

int btrcSQLiteLibraryBundled(void) {
#if defined(BTRC_SQLITE_BUNDLED) || defined(BTRC_SQLITE_TEST_LINKS_BUNDLED)
    return 1;
#else
    return 0;
#endif
}

/* `file:` and the path with every byte outside the unreserved set escaped,
 * so a path with `?`, `#` or `%` in it still names the same file. */
static char *immutableName(const char *path) {
    static const char hex[] = "0123456789ABCDEF";
    size_t length = strlen(path);
    char *name = malloc(length * 3 + 32);
    if (name == NULL) {
        return NULL;
    }
    char *out = name;
    memcpy(out, "file:", 5);
    out += 5;
#if defined(_WIN32)
    /* A drive path needs a leading slash: file:///C:/folder/name. */
    if (length >= 2 && path[1] == ':') {
        memcpy(out, "///", 3);
        out += 3;
    }
#endif
    for (size_t index = 0; index < length; index++) {
        unsigned char byte = (unsigned char)path[index];
#if defined(_WIN32)
        if (byte == '\\') {
            byte = '/';
        }
        int plain = byte == ':' && index == 1;
#else
        int plain = 0;
#endif
        if ((byte >= 'A' && byte <= 'Z') || (byte >= 'a' && byte <= 'z') || (byte >= '0' && byte <= '9') ||
            byte == '-' || byte == '.' || byte == '_' || byte == '~' || byte == '/') {
            plain = 1;
        }
        if (plain) {
            *out++ = (char)byte;
        } else {
            *out++ = '%';
            *out++ = hex[byte >> 4];
            *out++ = hex[byte & 15];
        }
    }
    memcpy(out, "?immutable=1", 13);
    return name;
}

BtrcSQLiteConnection *btrcSQLiteOpen(const char *path, int access, int immutable, int busyTimeoutMs) {
    BtrcSQLiteConnection *connection = calloc(1, sizeof(*connection));
    if (connection == NULL) {
        return NULL;
    }
    lockInit(&connection->lock);
    connection->references = 1;
    if (!backendReady()) {
        fail(connection, SQLITE_CANTOPEN, "winsqlite3.dll is not available on this system");
        return connection;
    }
    int flags = SQLITE_OPEN_FULLMUTEX;
    if (access == 0) {
        flags |= SQLITE_OPEN_READONLY;
    } else {
        flags |= SQLITE_OPEN_READWRITE | (access == 2 ? SQLITE_OPEN_CREATE : 0);
    }
    char *name = NULL;
    if (immutable) {
        name = immutableName(path);
        if (name == NULL) {
            fail(connection, SQLITE_NOMEM, "out of memory");
            return connection;
        }
        flags |= SQLITE_OPEN_URI;
    }
    sqlite3 *raw = NULL;
    int code = sqlite3_open_v2(name != NULL ? name : path, &raw, flags, NULL);
    free(name);
    if (code != SQLITE_OK) {
        fail(connection, code, raw != NULL ? sqlite3_errmsg(raw) : sqlite3_errstr(code));
        if (raw != NULL) {
            sqlite3_close_v2(raw);
        }
        return connection;
    }
    sqlite3_extended_result_codes(raw, 1);
    if (busyTimeoutMs > 0) {
        sqlite3_busy_timeout(raw, busyTimeoutMs);
    }
    /* SQLite reads nothing until the first statement, so a file that is not
     * a database would open. Reading the schema finds that out now. A busy
     * or locked file is a database another connection is using. */
    code = sqlite3_exec(raw, "SELECT count(*) FROM sqlite_master", NULL, NULL, NULL);
    if (code != SQLITE_OK && (code & 0xff) != SQLITE_BUSY && (code & 0xff) != SQLITE_LOCKED) {
        int extended = sqlite3_extended_errcode(raw);
        fail(connection, extended != SQLITE_OK ? extended : code, sqlite3_errmsg(raw));
        sqlite3_close_v2(raw);
        return connection;
    }
    connection->raw = raw;
    return connection;
}

int btrcSQLiteIsOpen(BtrcSQLiteConnection *connection) { return connection->raw != NULL; }

/* Finalizes every statement and closes the database. The statement records
 * stay with their owners, which find them closed. */
int btrcSQLiteCloseNow(BtrcSQLiteConnection *connection) {
    lockEnter(&connection->lock);
    sqlite3 *raw = connection->raw;
    connection->raw = NULL;
    if (raw != NULL) {
        for (BtrcSQLiteStatement *statement = connection->statements; statement != NULL; statement = statement->next) {
            if (statement->raw != NULL) {
                sqlite3_finalize(statement->raw);
                statement->raw = NULL;
            }
        }
    }
    lockLeave(&connection->lock);
    return raw != NULL ? sqlite3_close_v2(raw) : SQLITE_OK;
}

void btrcSQLiteRelease(BtrcSQLiteConnection *connection) {
    if (connection == NULL) {
        return;
    }
    lockEnter(&connection->lock);
    connection->released = 1;
    int idle = connection->statements == NULL;
    lockLeave(&connection->lock);
    if (idle) {
        btrcSQLiteCloseNow(connection);
    }
    dropReference(connection);
}

int btrcSQLiteErrorCode(BtrcSQLiteConnection *connection) { return connection->code; }

const char *btrcSQLiteErrorMessage(BtrcSQLiteConnection *connection) {
    return connection->message != NULL ? connection->message : "";
}

static int closedConnection(BtrcSQLiteConnection *connection) {
    return fail(connection, SQLITE_MISUSE, "the database is closed");
}

int btrcSQLiteExecute(BtrcSQLiteConnection *connection, const char *sql) {
    if (connection->raw == NULL) {
        return closedConnection(connection);
    }
    int code = sqlite3_exec(connection->raw, sql, NULL, NULL, NULL);
    return code == SQLITE_OK ? 0 : failFromLibrary(connection, code);
}

int btrcSQLiteSetBusyTimeout(BtrcSQLiteConnection *connection, int milliseconds) {
    if (connection->raw == NULL) {
        return closedConnection(connection);
    }
    int code = sqlite3_busy_timeout(connection->raw, milliseconds > 0 ? milliseconds : 0);
    return code == SQLITE_OK ? 0 : failFromLibrary(connection, code);
}

long long btrcSQLiteChanges(BtrcSQLiteConnection *connection) {
    return connection->raw != NULL ? (long long)sqlite3_changes(connection->raw) : 0;
}

long long btrcSQLiteTotalChanges(BtrcSQLiteConnection *connection) {
    return connection->raw != NULL ? (long long)sqlite3_total_changes(connection->raw) : 0;
}

long long btrcSQLiteLastInsertRowId(BtrcSQLiteConnection *connection) {
    return connection->raw != NULL ? (long long)sqlite3_last_insert_rowid(connection->raw) : 0;
}

int btrcSQLiteInTransaction(BtrcSQLiteConnection *connection) {
    return connection->raw != NULL && sqlite3_get_autocommit(connection->raw) == 0;
}

int btrcSQLiteIsReadOnly(BtrcSQLiteConnection *connection) {
    return connection->raw != NULL && sqlite3_db_readonly(connection->raw, "main") == 1;
}

int btrcSQLiteSetDefensive(BtrcSQLiteConnection *connection, int enabled) {
    if (connection->raw == NULL) {
        return closedConnection(connection);
    }
    int code = sqlite3_db_config(connection->raw, SQLITE_DBCONFIG_DEFENSIVE, enabled != 0, (int *)NULL);
    return code == SQLITE_OK ? 0 : failFromLibrary(connection, code);
}

int btrcSQLiteLimit(BtrcSQLiteConnection *connection, int limit, int value) {
    if (connection->raw == NULL) {
        return -1;
    }
    return sqlite3_limit(connection->raw, limit, value);
}

BtrcSQLiteStatement *btrcSQLitePrepare(BtrcSQLiteConnection *connection, const char *sql) {
    if (connection->raw == NULL) {
        closedConnection(connection);
        return NULL;
    }
    sqlite3_stmt *raw = NULL;
    const char *rest = NULL;
    int code = sqlite3_prepare_v2(connection->raw, sql, -1, &raw, &rest);
    if (code != SQLITE_OK) {
        failFromLibrary(connection, code);
        return NULL;
    }
    if (raw == NULL) {
        fail(connection, SQLITE_MISUSE, "the SQL holds no statement");
        return NULL;
    }
    /* Whatever follows the first statement must compile to nothing: only
     * white space and comments may follow it. */
    if (rest != NULL && *rest != '\0') {
        sqlite3_stmt *second = NULL;
        code = sqlite3_prepare_v2(connection->raw, rest, -1, &second, NULL);
        if (code != SQLITE_OK) {
            failFromLibrary(connection, code);
            sqlite3_finalize(raw);
            return NULL;
        }
        if (second != NULL) {
            sqlite3_finalize(second);
            sqlite3_finalize(raw);
            fail(connection, SQLITE_MISUSE, "the SQL holds more than one statement");
            return NULL;
        }
    }
    BtrcSQLiteStatement *statement = calloc(1, sizeof(*statement));
    if (statement == NULL) {
        sqlite3_finalize(raw);
        fail(connection, SQLITE_NOMEM, "out of memory");
        return NULL;
    }
    statement->connection = connection;
    statement->raw = raw;
    lockEnter(&connection->lock);
    statement->next = connection->statements;
    if (statement->next != NULL) {
        statement->next->previous = statement;
    }
    connection->statements = statement;
    statement->linked = 1;
    connection->references++;
    lockLeave(&connection->lock);
    return statement;
}

void btrcSQLiteStatementCloseNow(BtrcSQLiteStatement *statement) {
    BtrcSQLiteConnection *connection = statement->connection;
    lockEnter(&connection->lock);
    sqlite3_stmt *raw = statement->raw;
    statement->raw = NULL;
    if (statement->linked) {
        statement->linked = 0;
        if (statement->previous != NULL) {
            statement->previous->next = statement->next;
        } else {
            connection->statements = statement->next;
        }
        if (statement->next != NULL) {
            statement->next->previous = statement->previous;
        }
        statement->previous = NULL;
        statement->next = NULL;
    }
    /* The owner let go earlier and this was the last statement. */
    int last = connection->released && connection->statements == NULL;
    lockLeave(&connection->lock);
    if (raw != NULL) {
        sqlite3_finalize(raw);
    }
    if (last) {
        btrcSQLiteCloseNow(connection);
    }
}

void btrcSQLiteFinalize(BtrcSQLiteStatement *statement) {
    if (statement == NULL) {
        return;
    }
    BtrcSQLiteConnection *connection = statement->connection;
    btrcSQLiteStatementCloseNow(statement);
    free(statement);
    dropReference(connection);
}

int btrcSQLiteStatementIsOpen(BtrcSQLiteStatement *statement) { return statement->raw != NULL; }

int btrcSQLiteStatementErrorCode(BtrcSQLiteStatement *statement) { return statement->connection->code; }

const char *btrcSQLiteStatementErrorMessage(BtrcSQLiteStatement *statement) {
    return btrcSQLiteErrorMessage(statement->connection);
}

static int closedStatement(BtrcSQLiteStatement *statement) {
    return fail(statement->connection, SQLITE_MISUSE,
                statement->connection->raw == NULL ? "the database is closed" : "the statement is closed");
}

/* The outcome of a bind, reset or clear call. */
static int statementResult(BtrcSQLiteStatement *statement, int code) {
    return code == SQLITE_OK ? 0 : failFromLibrary(statement->connection, code);
}

int btrcSQLiteStatementIsReadOnly(BtrcSQLiteStatement *statement) {
    return statement->raw != NULL && sqlite3_stmt_readonly(statement->raw) != 0;
}

long long btrcSQLiteStatementChanges(BtrcSQLiteStatement *statement) {
    return btrcSQLiteChanges(statement->connection);
}

int btrcSQLiteStep(BtrcSQLiteStatement *statement) {
    if (statement->raw == NULL) {
        closedStatement(statement);
        return -1;
    }
    int code = sqlite3_step(statement->raw);
    if (code == SQLITE_ROW) {
        return 1;
    }
    if (code != SQLITE_DONE) {
        failFromLibrary(statement->connection, code);
    }
    /* A finished or failed statement is reset at once, so it holds no lock
     * and can run again with the values still bound. */
    sqlite3_reset(statement->raw);
    return code == SQLITE_DONE ? 0 : -1;
}

int btrcSQLiteReset(BtrcSQLiteStatement *statement) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    /* Reset repeats the failure of the last step, which was reported then. */
    sqlite3_reset(statement->raw);
    return 0;
}

int btrcSQLiteClearBindings(BtrcSQLiteStatement *statement) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    return statementResult(statement, sqlite3_clear_bindings(statement->raw));
}

int btrcSQLiteParameterCount(BtrcSQLiteStatement *statement) {
    return statement->raw != NULL ? sqlite3_bind_parameter_count(statement->raw) : 0;
}

int btrcSQLiteParameterIndex(BtrcSQLiteStatement *statement, const char *name) {
    return statement->raw != NULL ? sqlite3_bind_parameter_index(statement->raw, name) : 0;
}

int btrcSQLiteBindNull(BtrcSQLiteStatement *statement, int index) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    return statementResult(statement, sqlite3_bind_null(statement->raw, index));
}

int btrcSQLiteBindInt64(BtrcSQLiteStatement *statement, int index, long long value) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    return statementResult(statement, sqlite3_bind_int64(statement->raw, index, (sqlite3_int64)value));
}

int btrcSQLiteBindDouble(BtrcSQLiteStatement *statement, int index, double value) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    return statementResult(statement, sqlite3_bind_double(statement->raw, index, value));
}

int btrcSQLiteBindText(BtrcSQLiteStatement *statement, int index, const char *text) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    if (text == NULL) {
        return fail(statement->connection, SQLITE_MISUSE, "text to bind is missing");
    }
    return statementResult(statement, sqlite3_bind_text(statement->raw, index, text, -1, SQLITE_TRANSIENT));
}

int btrcSQLiteBindBlob(BtrcSQLiteStatement *statement, int index, const unsigned char *data, int length) {
    if (statement->raw == NULL) {
        return closedStatement(statement);
    }
    if (length < 0 || (data == NULL && length > 0)) {
        return fail(statement->connection, SQLITE_MISUSE, "bytes to bind are missing");
    }
    /* SQLite binds NULL for a null pointer; an empty blob needs an address. */
    const void *bytes = length > 0 ? (const void *)data : (const void *)"";
    return statementResult(statement, sqlite3_bind_blob(statement->raw, index, bytes, length, SQLITE_TRANSIENT));
}

int btrcSQLiteColumnCount(BtrcSQLiteStatement *statement) {
    return statement->raw != NULL ? sqlite3_column_count(statement->raw) : 0;
}

const char *btrcSQLiteColumnName(BtrcSQLiteStatement *statement, int column) {
    return statement->raw != NULL ? sqlite3_column_name(statement->raw, column) : NULL;
}

int btrcSQLiteColumnType(BtrcSQLiteStatement *statement, int column) {
    if (statement->raw == NULL) {
        return 0;
    }
    switch (sqlite3_column_type(statement->raw, column)) {
    case SQLITE_INTEGER:
        return 1;
    case SQLITE_FLOAT:
        return 2;
    case SQLITE_TEXT:
        return 3;
    case SQLITE_BLOB:
        return 4;
    default:
        return 0;
    }
}

long long btrcSQLiteColumnInt64(BtrcSQLiteStatement *statement, int column) {
    return statement->raw != NULL ? (long long)sqlite3_column_int64(statement->raw, column) : 0;
}

double btrcSQLiteColumnDouble(BtrcSQLiteStatement *statement, int column) {
    return statement->raw != NULL ? sqlite3_column_double(statement->raw, column) : 0.0;
}

const char *btrcSQLiteColumnText(BtrcSQLiteStatement *statement, int column) {
    return statement->raw != NULL ? (const char *)sqlite3_column_text(statement->raw, column) : NULL;
}

const unsigned char *btrcSQLiteColumnBlob(BtrcSQLiteStatement *statement, int column) {
    return statement->raw != NULL ? (const unsigned char *)sqlite3_column_blob(statement->raw, column) : NULL;
}

int btrcSQLiteColumnBytes(BtrcSQLiteStatement *statement, int column) {
    return statement->raw != NULL ? sqlite3_column_bytes(statement->raw, column) : 0;
}

#endif
