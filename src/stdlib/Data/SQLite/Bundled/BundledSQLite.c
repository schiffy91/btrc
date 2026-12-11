/* Linux, Android and the web: the wrapper over the bundled SQLite, which
 * Amalgamation.c compiles. */

#define BTRC_SQLITE_BUNDLED 1

#include "Options.h"
#include "sqlite3.h"

#include <pthread.h>

typedef pthread_mutex_t BtrcSQLiteLock;
static void lockInit(BtrcSQLiteLock *lock) { pthread_mutex_init(lock, NULL); }
static void lockDestroy(BtrcSQLiteLock *lock) { pthread_mutex_destroy(lock); }
static void lockEnter(BtrcSQLiteLock *lock) { pthread_mutex_lock(lock); }
static void lockLeave(BtrcSQLiteLock *lock) { pthread_mutex_unlock(lock); }
static int backendReady(void) { return 1; }

#include "../SQLiteNativeImplementation.h"
