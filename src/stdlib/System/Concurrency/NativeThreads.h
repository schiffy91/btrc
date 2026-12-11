#ifndef BTRC_SYSTEM_CONCURRENCY_NATIVE_THREADS_H
#define BTRC_SYSTEM_CONCURRENCY_NATIVE_THREADS_H

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stddef.h>
#include <stdlib.h>
#include <unistd.h>

#if defined(__APPLE__)
extern int sysctlbyname(const char *, void *, size_t *, void *, size_t);
#endif

typedef struct BtrcSyncMutex BtrcSyncMutex;
typedef struct BtrcSyncCond BtrcSyncCond;
typedef pthread_t BtrcSyncThread;
typedef pthread_t BtrcSyncThreadId;

static inline BtrcSyncMutex *btrcSyncMutexAlloc(void) {
	return (BtrcSyncMutex *)calloc(1, sizeof(pthread_mutex_t));
}

static inline void btrcSyncMutexFree(BtrcSyncMutex *mutex) { free((void *)mutex); }

static inline BtrcSyncCond *btrcSyncCondAlloc(void) {
	return (BtrcSyncCond *)calloc(1, sizeof(pthread_cond_t));
}

static inline void btrcSyncCondFree(BtrcSyncCond *cond) { free((void *)cond); }

static inline int btrcSyncMutexInit(BtrcSyncMutex *mutex) {
	return pthread_mutex_init((pthread_mutex_t *)(void *)mutex, NULL);
}

static inline int btrcSyncMutexDestroy(BtrcSyncMutex *mutex) {
	return pthread_mutex_destroy((pthread_mutex_t *)(void *)mutex);
}

static inline int btrcSyncMutexLock(BtrcSyncMutex *mutex) {
	return pthread_mutex_lock((pthread_mutex_t *)(void *)mutex);
}

/* 0 = acquired, 1 = busy, -1 = synchronization failure. */
static inline int btrcSyncMutexTryLock(BtrcSyncMutex *mutex) {
	int status = pthread_mutex_trylock((pthread_mutex_t *)(void *)mutex);
	if (status == 0) { return 0; }
	return status == EBUSY ? 1 : -1;
}

static inline int btrcSyncMutexUnlock(BtrcSyncMutex *mutex) {
	return pthread_mutex_unlock((pthread_mutex_t *)(void *)mutex);
}

static inline int btrcSyncCondInit(BtrcSyncCond *cond) {
	return pthread_cond_init((pthread_cond_t *)(void *)cond, NULL);
}

static inline int btrcSyncCondDestroy(BtrcSyncCond *cond) {
	return pthread_cond_destroy((pthread_cond_t *)(void *)cond);
}

static inline int btrcSyncCondWait(BtrcSyncCond *cond, BtrcSyncMutex *mutex) {
	return pthread_cond_wait((pthread_cond_t *)(void *)cond, (pthread_mutex_t *)(void *)mutex);
}

static inline int btrcSyncCondSignal(BtrcSyncCond *cond) {
	return pthread_cond_signal((pthread_cond_t *)(void *)cond);
}

static inline int btrcSyncCondBroadcast(BtrcSyncCond *cond) {
	return pthread_cond_broadcast((pthread_cond_t *)(void *)cond);
}

static inline BtrcSyncThreadId btrcSyncThreadCurrent(void) { return pthread_self(); }

static inline int btrcSyncThreadEqual(BtrcSyncThreadId left, BtrcSyncThreadId right) { return pthread_equal(left, right); }

/* A Web build without -pthread has one thread, and Emscripten's
 * pthread_create then fails with EAGAIN as if threads ran out; ENOTSUP says
 * that no thread can ever start there. Mutexes and conditions still work:
 * with one thread they never wait. */
static inline int btrcSyncThreadStart(BtrcSyncThread *out, void *(*entry)(void *), void *raw) {
#if defined(__EMSCRIPTEN__) && !defined(__EMSCRIPTEN_PTHREADS__)
	(void)out;
	(void)entry;
	(void)raw;
	return ENOTSUP;
#else
	return pthread_create(out, NULL, entry, raw);
#endif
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
