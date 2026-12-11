/* The bundled SQLite and its wrapper, driven through the binding header.
 *
 * The web target cannot run the BTRC conformance program on a build machine,
 * so this program checks the same C layer under Node: values of every type
 * through a prepared statement, the error codes, a rollback, and a database
 * file written, closed and reopened read-only in Emscripten's file system. */
#include "SQLiteNative.h"

#include <stdio.h>
#include <string.h>

static int failures;

static void check(int condition, const char *what) {
    if (!condition) {
        failures++;
        printf("FAIL: %s\n", what);
    }
}

static long long count(BtrcSQLiteConnection *database, const char *sql) {
    BtrcSQLiteStatement *statement = btrcSQLitePrepare(database, sql);
    long long value = btrcSQLiteStep(statement) == 1 ? btrcSQLiteColumnInt64(statement, 0) : -1;
    btrcSQLiteFinalize(statement);
    return value;
}

static void values(void) {
    BtrcSQLiteConnection *database = btrcSQLiteOpen(":memory:", 2, 0, 0);
    check(btrcSQLiteIsOpen(database) == 1, "an in-memory database opens");
    check(btrcSQLiteExecute(database, "CREATE TABLE v(i INTEGER, r REAL, t TEXT, b BLOB, n); CREATE TABLE u(k PRIMARY KEY)") == 0,
          "two statements run in one execute");
    BtrcSQLiteStatement *insert = btrcSQLitePrepare(database, "INSERT INTO v VALUES(?, ?, ?, :blob, ?)");
    check(btrcSQLiteStatementIsOpen(insert) == 1, "an insert prepares");
    check(btrcSQLiteParameterCount(insert) == 5, "five parameters");
    check(btrcSQLiteParameterIndex(insert, ":blob") == 4, "a named parameter has its index");
    const unsigned char blob[5] = {0, 255, 1, 0, 128};
    check(btrcSQLiteBindInt64(insert, 1, 9007199254740993LL) == 0, "bind an integer");
    check(btrcSQLiteBindDouble(insert, 2, 0.1) == 0, "bind a real");
    check(btrcSQLiteBindText(insert, 3, "gr\xc3\xbc\xc3\x9f dich") == 0, "bind text");
    check(btrcSQLiteBindBlob(insert, 4, blob, 5) == 0, "bind a blob");
    check(btrcSQLiteBindNull(insert, 5) == 0, "bind null");
    check(btrcSQLiteBindNull(insert, 6) != 0 && btrcSQLiteStatementErrorCode(insert) == 25, "index 6 is out of range");
    check(btrcSQLiteStep(insert) == 0, "the insert finishes");
    check(btrcSQLiteChanges(database) == 1 && btrcSQLiteLastInsertRowId(database) == 1, "one row, row id 1");
    btrcSQLiteFinalize(insert);

    BtrcSQLiteStatement *select = btrcSQLitePrepare(database, "SELECT i, r, t, b, n FROM v");
    check(btrcSQLiteColumnCount(select) == 5 && strcmp(btrcSQLiteColumnName(select, 3), "b") == 0, "column names");
    check(btrcSQLiteStep(select) == 1, "one row comes back");
    check(btrcSQLiteColumnType(select, 0) == 1 && btrcSQLiteColumnInt64(select, 0) == 9007199254740993LL, "the integer");
    check(btrcSQLiteColumnType(select, 1) == 2 && btrcSQLiteColumnDouble(select, 1) == 0.1, "the real");
    check(btrcSQLiteColumnType(select, 2) == 3 && strcmp(btrcSQLiteColumnText(select, 2), "gr\xc3\xbc\xc3\x9f dich") == 0, "the text");
    check(btrcSQLiteColumnType(select, 3) == 4 && btrcSQLiteColumnBytes(select, 3) == 5 &&
              memcmp(btrcSQLiteColumnBlob(select, 3), blob, 5) == 0,
          "the blob");
    check(btrcSQLiteColumnType(select, 4) == 0, "the null");
    check(btrcSQLiteStep(select) == 0, "no second row");
    btrcSQLiteFinalize(select);

    BtrcSQLiteStatement *bad = btrcSQLitePrepare(database, "SELEKT 1");
    check(btrcSQLiteStatementIsOpen(bad) == 0 && btrcSQLiteErrorCode(database) == 1, "bad SQL is code 1");
    check(strstr(btrcSQLiteErrorMessage(database), "SELEKT") != NULL, "the message names the token");
    btrcSQLiteFinalize(bad);
    check(btrcSQLiteExecute(database, "INSERT INTO u VALUES(1)") == 0, "a key inserts");
    check(btrcSQLiteExecute(database, "INSERT INTO u VALUES(1)") != 0 && btrcSQLiteErrorCode(database) == 1555,
          "a repeated primary key is code 1555");

    check(btrcSQLiteExecute(database, "BEGIN; INSERT INTO u VALUES(2)") == 0 && btrcSQLiteInTransaction(database) == 1,
          "a transaction begins");
    check(btrcSQLiteExecute(database, "ROLLBACK") == 0 && btrcSQLiteInTransaction(database) == 0, "it rolls back");
    check(count(database, "SELECT count(*) FROM u") == 1, "the rolled back row is gone");

    check(btrcSQLiteCloseNow(database) == 0 && btrcSQLiteIsOpen(database) == 0, "the database closes");
    check(btrcSQLiteExecute(database, "SELECT 1") != 0 && btrcSQLiteErrorCode(database) == 21, "use after close is code 21");
    btrcSQLiteRelease(database);
}

static void files(void) {
    BtrcSQLiteConnection *missing = btrcSQLiteOpen("/absent.db", 0, 0, 0);
    check(btrcSQLiteIsOpen(missing) == 0 && btrcSQLiteErrorCode(missing) == 14, "a missing file is code 14");
    btrcSQLiteRelease(missing);

    BtrcSQLiteConnection *created = btrcSQLiteOpen("/catalog.db", 2, 0, 0);
    check(btrcSQLiteIsOpen(created) == 1, "a file database is created");
    check(btrcSQLiteExecute(created, "CREATE TABLE photo(id INTEGER PRIMARY KEY, name TEXT);"
                                     "INSERT INTO photo(name) VALUES('a.dng'), ('b.dng'), ('c.dng')") == 0,
          "it takes rows");
    btrcSQLiteRelease(created);

    BtrcSQLiteConnection *reopened = btrcSQLiteOpen("/catalog.db", 0, 0, 0);
    check(btrcSQLiteIsOpen(reopened) == 1 && btrcSQLiteIsReadOnly(reopened) == 1, "it reopens read-only");
    check(count(reopened, "SELECT count(*) FROM photo") == 3, "the rows are in the file");
    check(btrcSQLiteExecute(reopened, "DELETE FROM photo") != 0 && btrcSQLiteErrorCode(reopened) == 8,
          "a write to a read-only database is code 8");
    btrcSQLiteRelease(reopened);

    FILE *text = fopen("/notes.txt", "w");
    check(text != NULL, "a text file is written");
    if (text != NULL) {
        for (int line = 0; line < 64; line++) {
            fputs("this file is plain text, not a database\n", text);
        }
        fclose(text);
    }
    BtrcSQLiteConnection *other = btrcSQLiteOpen("/notes.txt", 0, 0, 0);
    check(btrcSQLiteIsOpen(other) == 0 && btrcSQLiteErrorCode(other) == 26, "a text file is code 26");
    btrcSQLiteRelease(other);
}

int main(void) {
    check(btrcSQLiteLibraryBundled() == 1, "the web target uses the bundled library");
    values();
    files();
    if (failures == 0) {
        printf("web sqlite ok %s\n", btrcSQLiteLibraryVersion());
    }
    return failures == 0 ? 0 : 1;
}
