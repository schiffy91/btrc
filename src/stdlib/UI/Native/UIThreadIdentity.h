#ifndef BTRC_UI_THREAD_IDENTITY_H
#define BTRC_UI_THREAD_IDENTITY_H

#include <stdint.h>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
static inline uint64_t btrcUiCurrentThreadToken(void) {
	uint64_t token = (uint64_t)GetCurrentThreadId();
	return token == 0ULL ? 1ULL : token;
}
#elif defined(__EMSCRIPTEN__)
static inline uint64_t btrcUiCurrentThreadToken(void) {
	return 1ULL;
}
#else
#include <pthread.h>
#include <string.h>
static inline uint64_t btrcUiCurrentThreadToken(void) {
	pthread_t current = pthread_self();
	uint64_t token = 0ULL;
	size_t copyBytes = sizeof(current) < sizeof(token) ? sizeof(current) : sizeof(token);
	memcpy(&token, &current, copyBytes);
	return token == 0ULL ? 1ULL : token;
}
#endif

#endif
