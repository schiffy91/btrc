#ifndef BTRC_STDLIB_INTEROP_CALLBACK_H
#define BTRC_STDLIB_INTEROP_CALLBACK_H

#include <stddef.h>
#include <stdlib.h>
#include <string.h>

typedef struct BtrcCallbackThread {
	unsigned long long lo;
	unsigned long long hi;
} BtrcCallbackThread;

typedef struct BtrcCallbackMutex BtrcCallbackMutex;

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

static inline BtrcCallbackThread btrcCallbackCurrentThread(void) {
	BtrcCallbackThread out = {(unsigned long long)GetCurrentThreadId(), 0ULL};
	return out;
}

static inline int btrcCallbackThreadsEqual(BtrcCallbackThread a, BtrcCallbackThread b) {
	return a.lo == b.lo ? 1 : 0;
}

static inline BtrcCallbackMutex* btrcCallbackMutexCreate(void) {
	SRWLOCK* lock = (SRWLOCK*)malloc(sizeof(SRWLOCK));
	if (lock != NULL) {
		memset(lock, 0, sizeof(SRWLOCK));
		InitializeSRWLock(lock);
	}
	return (BtrcCallbackMutex*)lock;
}

static inline void btrcCallbackMutexDestroy(BtrcCallbackMutex* mutex) {
	free((void*)mutex);
}

static inline void btrcCallbackMutexLock(BtrcCallbackMutex* mutex) {
	AcquireSRWLockExclusive((SRWLOCK*)(void*)mutex);
}

static inline void btrcCallbackMutexUnlock(BtrcCallbackMutex* mutex) {
	ReleaseSRWLockExclusive((SRWLOCK*)(void*)mutex);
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

static inline void btrcCallbackCopyBytes(void* dst, const void* src, size_t n) {
	unsigned char* out = (unsigned char*)dst;
	const unsigned char* in = (const unsigned char*)src;
	for (size_t i = 0; i < n; i++) { out[i] = in[i]; }
}

static inline BtrcCallbackThread btrcCallbackCurrentThread(void) {
	BtrcCallbackThread out = {0ULL, 0ULL};
	pthread_t self = pthread_self();
	_Static_assert(sizeof(pthread_t) <= sizeof(out), "pthread_t exceeds BtrcCallbackThread");
	btrcCallbackCopyBytes(&out, &self, sizeof(self));
	return out;
}

static inline int btrcCallbackThreadsEqual(BtrcCallbackThread a, BtrcCallbackThread b) {
	pthread_t pa;
	pthread_t pb;
	btrcCallbackCopyBytes(&pa, &a, sizeof(pa));
	btrcCallbackCopyBytes(&pb, &b, sizeof(pb));
	return pthread_equal(pa, pb) != 0 ? 1 : 0;
}

static inline BtrcCallbackMutex* btrcCallbackMutexCreate(void) {
	pthread_mutex_t* lock = (pthread_mutex_t*)malloc(sizeof(pthread_mutex_t));
	if (lock == NULL) { return NULL; }
	memset(lock, 0, sizeof(pthread_mutex_t));
	if (pthread_mutex_init(lock, NULL) != 0) {
		free(lock);
		return NULL;
	}
	return (BtrcCallbackMutex*)lock;
}

static inline void btrcCallbackMutexDestroy(BtrcCallbackMutex* mutex) {
	if (mutex == NULL) { return; }
	pthread_mutex_t* lock = (pthread_mutex_t*)(void*)mutex;
	pthread_mutex_destroy(lock);
	free(lock);
}

static inline void btrcCallbackMutexLock(BtrcCallbackMutex* mutex) {
	(void)pthread_mutex_lock((pthread_mutex_t*)(void*)mutex);
}

static inline void btrcCallbackMutexUnlock(BtrcCallbackMutex* mutex) {
	(void)pthread_mutex_unlock((pthread_mutex_t*)(void*)mutex);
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
