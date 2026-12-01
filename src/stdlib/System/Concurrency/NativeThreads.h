#ifndef BTRC_SYSTEM_CONCURRENCY_NATIVE_THREADS_H
#define BTRC_SYSTEM_CONCURRENCY_NATIVE_THREADS_H

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stddef.h>
#include <unistd.h>

#if defined(__APPLE__)
extern int sysctlbyname(const char *, void *, size_t *, void *, size_t);
#endif

typedef pthread_mutex_t BtrcSyncMutex;
typedef pthread_cond_t BtrcSyncCond;
typedef pthread_t BtrcSyncThread;
typedef pthread_t BtrcSyncThreadId;

static inline int btrcSyncMutexInit(BtrcSyncMutex *mutex) { return pthread_mutex_init(mutex, NULL); }

static inline int btrcSyncMutexDestroy(BtrcSyncMutex *mutex) { return pthread_mutex_destroy(mutex); }

static inline int btrcSyncMutexLock(BtrcSyncMutex *mutex) { return pthread_mutex_lock(mutex); }

/* 0 = acquired, 1 = busy, -1 = synchronization failure. */
static inline int btrcSyncMutexTryLock(BtrcSyncMutex *mutex) {
	int status = pthread_mutex_trylock(mutex);
	if (status == 0) { return 0; }
	return status == EBUSY ? 1 : -1;
}

static inline int btrcSyncMutexUnlock(BtrcSyncMutex *mutex) { return pthread_mutex_unlock(mutex); }

static inline int btrcSyncCondInit(BtrcSyncCond *cond) { return pthread_cond_init(cond, NULL); }

static inline int btrcSyncCondDestroy(BtrcSyncCond *cond) { return pthread_cond_destroy(cond); }

static inline int btrcSyncCondWait(BtrcSyncCond *cond, BtrcSyncMutex *mutex) { return pthread_cond_wait(cond, mutex); }

static inline int btrcSyncCondSignal(BtrcSyncCond *cond) { return pthread_cond_signal(cond); }

static inline int btrcSyncCondBroadcast(BtrcSyncCond *cond) { return pthread_cond_broadcast(cond); }

static inline BtrcSyncThreadId btrcSyncThreadCurrent(void) { return pthread_self(); }

static inline int btrcSyncThreadEqual(BtrcSyncThreadId left, BtrcSyncThreadId right) { return pthread_equal(left, right); }

static inline int btrcSyncThreadStart(BtrcSyncThread *out, void *(*entry)(void *), void *raw) {
	return pthread_create(out, NULL, entry, raw);
}

static inline int btrcSyncThreadJoin(BtrcSyncThread thread, void **resultOut) { return pthread_join(thread, resultOut); }

static inline int btrcSyncCpuCount(void) {
#if defined(__APPLE__)
	int online = 0;
	size_t size = sizeof(online);
	if (sysctlbyname("hw.activecpu", &online, &size, NULL, 0u) != 0 || online < 1) { return 1; }
	return online > 1024 ? 1024 : online;
#else
	long online = sysconf(_SC_NPROCESSORS_ONLN);
	if (online < 1L) { return 1; }
	return online > 1024L ? 1024 : (int)online;
#endif
}

static inline void btrcSyncThreadYield(void) { (void)sched_yield(); }

#endif
