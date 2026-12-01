#pragma once
#include <stdio.h>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <stdlib.h>

static inline wchar_t* btrcCoreUtf8ToWide(const char* text) {
	if (text == NULL) { return NULL; }
	int needed = MultiByteToWideChar(CP_UTF8, 0, text, -1, NULL, 0);
	if (needed <= 0) { return NULL; }
	wchar_t* out = (wchar_t*)calloc((size_t)needed, sizeof(wchar_t));
	if (out != NULL) { MultiByteToWideChar(CP_UTF8, 0, text, -1, out, needed); }
	return out;
}

static inline FILE* btrcCoreFopenUtf8(const char* path, const char* mode) {
	if (path == NULL || mode == NULL) { return NULL; }
	wchar_t* wpath = btrcCoreUtf8ToWide(path);
	wchar_t* wmode = btrcCoreUtf8ToWide(mode);
	FILE* handle = NULL;
	if (wpath != NULL && wmode != NULL) { handle = _wfopen(wpath, wmode); }
	free(wpath);
	free(wmode);
	return handle;
}
#else
static inline FILE* btrcCoreFopenUtf8(const char* path, const char* mode) {
	if (path == NULL || mode == NULL) { return NULL; }
	return fopen(path, mode);
}
#endif
