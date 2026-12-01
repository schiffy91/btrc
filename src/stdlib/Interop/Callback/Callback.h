#ifndef BTRC_STDLIB_INTEROP_CALLBACK_H
#define BTRC_STDLIB_INTEROP_CALLBACK_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct BtrcCallbackThread {
	uint64_t lo;
	uint64_t hi;
} BtrcCallbackThread;

typedef struct BtrcCallbackMutex BtrcCallbackMutex;

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

struct BtrcCallbackMutex {
	SRWLOCK lock;
};

static inline BtrcCallbackThread btrcCallbackCurrentThread(void) {
	BtrcCallbackThread out = {(uint64_t)GetCurrentThreadId(), 0u};
	return out;
}

static inline int btrcCallbackThreadsEqual(BtrcCallbackThread a, BtrcCallbackThread b) {
	return a.lo == b.lo ? 1 : 0;
}

static inline BtrcCallbackMutex* btrcCallbackMutexCreate(void) {
	BtrcCallbackMutex* mutex = (BtrcCallbackMutex*)calloc(1, sizeof(BtrcCallbackMutex));
	if (mutex != NULL) { InitializeSRWLock(&mutex->lock); }
	return mutex;
}

static inline void btrcCallbackMutexDestroy(BtrcCallbackMutex* mutex) {
	free(mutex);
}

static inline void btrcCallbackMutexLock(BtrcCallbackMutex* mutex) {
	AcquireSRWLockExclusive(&mutex->lock);
}

static inline void btrcCallbackMutexUnlock(BtrcCallbackMutex* mutex) {
	ReleaseSRWLockExclusive(&mutex->lock);
}

static inline void btrcCallbackYield(void) {
	(void)SwitchToThread();
}

static inline void btrcCallbackSleepMicros(unsigned int micros) {
	DWORD ms = (DWORD)((micros + 999u) / 1000u);
	Sleep(ms > 0u ? ms : 1u);
}
#else
#include <pthread.h>
#include <sched.h>
#include <time.h>

struct BtrcCallbackMutex {
	pthread_mutex_t lock;
};

static inline BtrcCallbackThread btrcCallbackCurrentThread(void) {
	BtrcCallbackThread out = {0u, 0u};
	pthread_t self = pthread_self();
	_Static_assert(sizeof(pthread_t) <= sizeof(out), "pthread_t exceeds BtrcCallbackThread");
	memcpy(&out, &self, sizeof(self));
	return out;
}

static inline int btrcCallbackThreadsEqual(BtrcCallbackThread a, BtrcCallbackThread b) {
	pthread_t pa;
	pthread_t pb;
	memcpy(&pa, &a, sizeof(pa));
	memcpy(&pb, &b, sizeof(pb));
	return pthread_equal(pa, pb) != 0 ? 1 : 0;
}

static inline BtrcCallbackMutex* btrcCallbackMutexCreate(void) {
	BtrcCallbackMutex* mutex = (BtrcCallbackMutex*)calloc(1, sizeof(BtrcCallbackMutex));
	if (mutex == NULL) { return NULL; }
	if (pthread_mutex_init(&mutex->lock, NULL) != 0) {
		free(mutex);
		return NULL;
	}
	return mutex;
}

static inline void btrcCallbackMutexDestroy(BtrcCallbackMutex* mutex) {
	if (mutex == NULL) { return; }
	pthread_mutex_destroy(&mutex->lock);
	free(mutex);
}

static inline void btrcCallbackMutexLock(BtrcCallbackMutex* mutex) {
	(void)pthread_mutex_lock(&mutex->lock);
}

static inline void btrcCallbackMutexUnlock(BtrcCallbackMutex* mutex) {
	(void)pthread_mutex_unlock(&mutex->lock);
}

static inline void btrcCallbackYield(void) {
	(void)sched_yield();
}

static inline void btrcCallbackSleepMicros(unsigned int micros) {
	struct timespec delay;
	delay.tv_sec = (time_t)(micros / 1000000u);
	delay.tv_nsec = (long)((micros % 1000000u) * 1000u);
	nanosleep(&delay, NULL);
}
#endif

#endif
