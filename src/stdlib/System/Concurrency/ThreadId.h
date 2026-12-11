#ifndef BTRC_CONCURRENCY_THREAD_ID_H
#define BTRC_CONCURRENCY_THREAD_ID_H

/* The number the operating system gives the calling thread: unique among the
 * process's live threads, never 0, and the one a debugger or `ps -M` shows
 * (pthread_threadid_np on Apple systems, gettid on Linux and Android,
 * GetCurrentThreadId on Windows). The browser has no thread number, so the
 * address of the pthread is used there. */

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
static inline long long btrcThreadIdCurrent(void) {
	return (long long)GetCurrentThreadId();
}
#elif defined(__APPLE__)
#include <pthread.h>
#include <stdint.h>
static inline long long btrcThreadIdCurrent(void) {
	uint64_t number = 0;
	(void)pthread_threadid_np(NULL, &number);
	return (long long)number;
}
#elif defined(__linux__) || defined(__ANDROID__)
#include <sys/syscall.h>
#include <unistd.h>
static inline long long btrcThreadIdCurrent(void) {
	return (long long)syscall(SYS_gettid);
}
#else
#include <pthread.h>
#include <stdint.h>
static inline long long btrcThreadIdCurrent(void) {
	return (long long)(uintptr_t)pthread_self();
}
#endif

#endif
