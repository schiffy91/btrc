#ifndef BTRC_SYSTEM_FILESYSTEM_WIN32_FILE_IDENTITY_H
#define BTRC_SYSTEM_FILESYSTEM_WIN32_FILE_IDENTITY_H

#include "Win32FileIdentity.c"
#include <sys/stat.h>

static inline int btrcWinPathExists(const char *path) {
	if (!path) { return 0; }
	struct stat st;
	return stat(path, &st) == 0 ? 1 : 0;
}

#endif
