/* Windows: the loader for winsqlite3.dll, and the wrapper over the functions
 * it resolves. */

#include "WinSQLite.h"

#include <windows.h>

static INIT_ONCE btrcWinSQLiteOnce = INIT_ONCE_STATIC_INIT;
static BtrcWinSQLite btrcWinSQLiteTable;
static int btrcWinSQLiteLoaded;

static BOOL CALLBACK btrcWinSQLiteLoad(PINIT_ONCE once, PVOID parameter, PVOID *context) {
    (void)once;
    (void)parameter;
    (void)context;
    /* The system directory only: a DLL beside the program is never loaded. */
    HMODULE library = LoadLibraryExW(L"winsqlite3.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (library == NULL) {
        return TRUE;
    }
    int complete = 1;
#define BTRC_WINSQLITE_RESOLVE(result, name, parameters)                                                  \
    btrcWinSQLiteTable.name =                                                                             \
        (result(BTRC_SQLITE_CALL *) parameters)(void (*)(void))GetProcAddress(library, "sqlite3_" #name); \
    if (btrcWinSQLiteTable.name == NULL) {                                                                \
        complete = 0;                                                                                     \
    }
    BTRC_WINSQLITE_FUNCTIONS(BTRC_WINSQLITE_RESOLVE)
#undef BTRC_WINSQLITE_RESOLVE
    btrcWinSQLiteTable.db_config =
        (int (*)(sqlite3 *, int, ...))(void (*)(void))GetProcAddress(library, "sqlite3_db_config");
    if (btrcWinSQLiteTable.db_config == NULL) {
        complete = 0;
    }
    /* The library stays loaded for the life of the process. */
    btrcWinSQLiteLoaded = complete;
    return TRUE;
}

const BtrcWinSQLite *btrcWinSQLite(void) {
    InitOnceExecuteOnce(&btrcWinSQLiteOnce, btrcWinSQLiteLoad, NULL, NULL);
    return btrcWinSQLiteLoaded ? &btrcWinSQLiteTable : NULL;
}

typedef SRWLOCK BtrcSQLiteLock;
static void lockInit(BtrcSQLiteLock *lock) { InitializeSRWLock(lock); }
static void lockDestroy(BtrcSQLiteLock *lock) { (void)lock; }
static void lockEnter(BtrcSQLiteLock *lock) { AcquireSRWLockExclusive(lock); }
static void lockLeave(BtrcSQLiteLock *lock) { ReleaseSRWLockExclusive(lock); }
static int backendReady(void) { return btrcWinSQLite() != NULL; }

#include "../SQLiteNativeImplementation.h"
