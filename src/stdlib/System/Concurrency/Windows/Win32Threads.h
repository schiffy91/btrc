#ifndef BTRC_SYSTEM_CONCURRENCY_WIN32_THREADS_H
#define BTRC_SYSTEM_CONCURRENCY_WIN32_THREADS_H

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <stdlib.h>

typedef struct BtrcSyncMutex BtrcSyncMutex;
typedef struct BtrcSyncCond BtrcSyncCond;
typedef DWORD BtrcSyncThreadId;

struct BtrcWinThreadRecord {
	HANDLE handle;
	void *(*entry)(void *);
	void *arg;
	void *result;
};

typedef struct BtrcWinThreadRecord *BtrcSyncThread;

static inline DWORD WINAPI btrcWinThreadEntry(LPVOID raw) {
	struct BtrcWinThreadRecord *record = (struct BtrcWinThreadRecord *)raw;
	record->result = record->entry(record->arg);
	return 0;
}

static inline BtrcSyncMutex *btrcSyncMutexAlloc(void) {
	return (BtrcSyncMutex *)calloc(1, sizeof(SRWLOCK));
}

static inline void btrcSyncMutexFree(BtrcSyncMutex *mutex) { free((void *)mutex); }

static inline BtrcSyncCond *btrcSyncCondAlloc(void) {
	return (BtrcSyncCond *)calloc(1, sizeof(CONDITION_VARIABLE));
}

static inline void btrcSyncCondFree(BtrcSyncCond *cond) { free((void *)cond); }

static inline int btrcSyncMutexInit(BtrcSyncMutex *mutex) {
	InitializeSRWLock((SRWLOCK *)(void *)mutex);
	return 0;
}

static inline int btrcSyncMutexDestroy(BtrcSyncMutex *mutex) {
	(void)mutex;
	return 0;
}

static inline int btrcSyncMutexLock(BtrcSyncMutex *mutex) {
	AcquireSRWLockExclusive((SRWLOCK *)(void *)mutex);
	return 0;
}

/* 0 = acquired, 1 = busy, -1 = synchronization failure. */
static inline int btrcSyncMutexTryLock(BtrcSyncMutex *mutex) {
	return TryAcquireSRWLockExclusive((SRWLOCK *)(void *)mutex) ? 0 : 1;
}

static inline int btrcSyncMutexUnlock(BtrcSyncMutex *mutex) {
	ReleaseSRWLockExclusive((SRWLOCK *)(void *)mutex);
	return 0;
}

static inline int btrcSyncCondInit(BtrcSyncCond *cond) {
	InitializeConditionVariable((CONDITION_VARIABLE *)(void *)cond);
	return 0;
}

static inline int btrcSyncCondDestroy(BtrcSyncCond *cond) {
	(void)cond;
	return 0;
}

static inline int btrcSyncCondWait(BtrcSyncCond *cond, BtrcSyncMutex *mutex) {
	return SleepConditionVariableSRW((CONDITION_VARIABLE *)(void *)cond, (SRWLOCK *)(void *)mutex, INFINITE, 0) ? 0 : -1;
}

static inline int btrcSyncCondSignal(BtrcSyncCond *cond) {
	WakeConditionVariable((CONDITION_VARIABLE *)(void *)cond);
	return 0;
}

static inline int btrcSyncCondBroadcast(BtrcSyncCond *cond) {
	WakeAllConditionVariable((CONDITION_VARIABLE *)(void *)cond);
	return 0;
}

static inline BtrcSyncThreadId btrcSyncThreadCurrent(void) { return GetCurrentThreadId(); }

static inline int btrcSyncThreadEqual(BtrcSyncThreadId left, BtrcSyncThreadId right) { return left == right ? 1 : 0; }

static inline int btrcSyncThreadStart(BtrcSyncThread *out, void *(*entry)(void *), void *raw) {
	if (out == NULL || entry == NULL) { return -1; }
	struct BtrcWinThreadRecord *record = (struct BtrcWinThreadRecord *)calloc(1, sizeof(struct BtrcWinThreadRecord));
	if (record == NULL) { return -1; }
	record->entry = entry;
	record->arg = raw;
	HANDLE handle = CreateThread(NULL, 0, btrcWinThreadEntry, record, 0, NULL);
	if (handle == NULL) {
		free(record);
		return -1;
	}
	record->handle = handle;
	*out = record;
	return 0;
}

static inline int btrcSyncThreadJoin(BtrcSyncThread thread, void **resultOut) {
	if (thread == NULL) { return -1; }
	if (WaitForSingleObject(thread->handle, INFINITE) != WAIT_OBJECT_0) { return -1; }
	if (resultOut != NULL) { *resultOut = thread->result; }
	CloseHandle(thread->handle);
	free(thread);
	return 0;
}

static inline int btrcSyncCpuCount(void) {
	DWORD online = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
	if (online < 1u) {
		SYSTEM_INFO info;
		GetSystemInfo(&info);
		online = info.dwNumberOfProcessors;
	}
	if (online < 1u) { return 1; }
	return online > 1024u ? 1024 : (int)online;
}

static inline void btrcSyncThreadYield(void) { (void)SwitchToThread(); }

#endif
