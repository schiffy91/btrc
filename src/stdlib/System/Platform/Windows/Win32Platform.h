#ifndef BTRC_SYSTEM_PLATFORM_WIN32_H
#define BTRC_SYSTEM_PLATFORM_WIN32_H

#include "../../../../runtime/windows-posix/btrc_win_compat.h"

static inline int btrcWinPid(void) { return (int)getpid(); }
static inline int btrcWinSetUmask(int mask) { return (int)umask((mode_t)mask); }

static inline char *btrcWinCurrentDirectory(void) {
	int capacity = 256;
	char *buffer = (char *)malloc((size_t)capacity);
	if (!buffer) { return NULL; }
	while (getcwd(buffer, (size_t)capacity) == NULL) {
		if (errno != ERANGE || capacity > 1073741823) {
			free(buffer);
			return NULL;
		}
		capacity *= 2;
		char *grown = (char *)realloc(buffer, (size_t)capacity);
		if (!grown) {
			free(buffer);
			return NULL;
		}
		buffer = grown;
	}
	return buffer;
}

static inline int btrcWinSetEnv(const char *name, const char *value, int overwrite) {
	return setenv(name, value, overwrite) == 0 ? 1 : 0;
}

static inline int btrcWinUnsetEnv(const char *name) {
	return unsetenv(name) == 0 ? 1 : 0;
}

char *btrcWinHostname(void);

#endif
