/* macOS and iOS: the wrapper over the SQLite the system supplies. */

#include <pthread.h>
#include <sqlite3.h>

typedef pthread_mutex_t BtrcSQLiteLock;
static void lockInit(BtrcSQLiteLock *lock) { pthread_mutex_init(lock, NULL); }
static void lockDestroy(BtrcSQLiteLock *lock) { pthread_mutex_destroy(lock); }
static void lockEnter(BtrcSQLiteLock *lock) { pthread_mutex_lock(lock); }
static void lockLeave(BtrcSQLiteLock *lock) { pthread_mutex_unlock(lock); }
static int backendReady(void) { return 1; }

#include "../SQLiteNativeImplementation.h"
