#ifndef BTRC_SYSTEM_FILESYSTEM_WIN32_FILE_IDENTITY_H
#define BTRC_SYSTEM_FILESYSTEM_WIN32_FILE_IDENTITY_H

#include "Win32FileIdentity.c"
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>

static inline wchar_t *btrcWinIdentityUtf8ToWide(const char *text) {
	if (!text) { return NULL; }
	int needed = MultiByteToWideChar(CP_UTF8, 0, text, -1, NULL, 0);
	if (needed <= 0) { return NULL; }
	wchar_t *out = (wchar_t *)calloc((size_t)needed, sizeof(wchar_t));
	if (out) { MultiByteToWideChar(CP_UTF8, 0, text, -1, out, needed); }
	return out;
}

static inline int btrcWinPathExists(const char *path) {
	if (!path) { return 0; }
	wchar_t *wpath = btrcWinIdentityUtf8ToWide(path);
	if (!wpath) { return 0; }
	DWORD attrs = GetFileAttributesW(wpath);
	free(wpath);
	return attrs != INVALID_FILE_ATTRIBUTES ? 1 : 0;
}

static inline FILE *btrcWinOpenStream(const char *path, const char *mode) {
	if (!path || !mode) { return NULL; }
	wchar_t *wpath = btrcWinIdentityUtf8ToWide(path);
	wchar_t *wmode = btrcWinIdentityUtf8ToWide(mode);
	FILE *handle = NULL;
	if (wpath && wmode) { handle = _wfopen(wpath, wmode); }
	free(wpath);
	free(wmode);
	return handle;
}

#endif
