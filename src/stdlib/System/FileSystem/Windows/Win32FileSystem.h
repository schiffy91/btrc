#ifndef BTRC_SYSTEM_FILESYSTEM_WIN32_FS_H
#define BTRC_SYSTEM_FILESYSTEM_WIN32_FS_H

#include "Win32FileSystem.c"
#include <direct.h>
#include <errno.h>
#include <io.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

/* The writer and the final mutation exclude other writers and renames. Between
 * those operations the staged owner keeps only a shared identity handle. */
static inline int btrcWinOpenStageAt(void *parent, const char *name, int create,
		void *descriptor, void **handle) {
	ACCESS_MASK access = DELETE | FILE_READ_ATTRIBUTES | FILE_WRITE_ATTRIBUTES | READ_CONTROL | SYNCHRONIZE;
	if (create) access |= FILE_WRITE_DATA;
	BtrcWinFileOpen options = { access, FILE_SHARE_READ, create ? FILE_CREATE : FILE_OPEN,
		BTRC_WIN_SHAPE_FILE, descriptor };
	return btrcWinOpenAtOptions(parent, name, &options, handle, NULL);
}

static inline int btrcWinOpenBarrier(const char *path, void **handle) {
	BtrcWinFileOpen options = { FILE_WRITE_DATA | FILE_READ_ATTRIBUTES | READ_CONTROL | SYNCHRONIZE,
		FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, FILE_OPEN, BTRC_WIN_SHAPE_ANY, NULL };
	return btrcWinOpenPathOptions(path, &options, handle);
}

/* MS-FSA 2.1.5.7, product note 80: on non-NTFS Windows file systems a
 * directory flush can return success without persisting the directory. */
static inline int btrcWinFlushDirectory(void *handle) {
	wchar_t filesystem[MAX_PATH + 1];
	if (!GetVolumeInformationByHandleW(handle, NULL, 0, NULL, NULL, NULL, filesystem, MAX_PATH + 1))
		return (int)GetLastError();
	if (CompareStringOrdinal(filesystem, -1, L"NTFS", -1, TRUE) != CSTR_EQUAL)
		return BTRC_WIN_STATUS_UNSUPPORTED;
	return btrcWinFlush(handle);
}

static inline int btrcWinStatPair(
	const char *path,
	int *foundOut,
	int *modeOut,
	long long *sizeOut,
	int *uidOut,
	int *gidOut,
	long long *mtimeOut,
	int *errOut,
	int *linkFoundOut,
	int *linkModeOut,
	int *linkErrOut
) {
	struct _stat64 st;
	errno = 0;
	int ok = _stat64(path, &st) == 0 ? 1 : 0;
	*foundOut = ok;
	*errOut = ok ? 0 : errno;
	*modeOut = ok ? (int)st.st_mode : 0;
	*sizeOut = ok ? (long long)st.st_size : 0LL;
	*uidOut = 0;
	*gidOut = 0;
	*mtimeOut = ok ? (long long)st.st_mtime : 0LL;

	void *handle = NULL;
	int status = btrcWinOpenPath((char *)path, BTRC_WIN_PURPOSE_INSPECT, 0, NULL, &handle);
	if (status != 0) {
		*linkFoundOut = 0;
		*linkModeOut = 0;
		*linkErrOut = (status == ERROR_FILE_NOT_FOUND || status == ERROR_PATH_NOT_FOUND) ? ENOENT : EINVAL;
		return ok;
	}
	long long fields[BTRC_WIN_FIELD_COUNT];
	memset(fields, 0, sizeof(fields));
	status = btrcWinDescribeHandle(handle, fields);
	btrcWinClose(handle);
	if (status != 0) {
		*linkFoundOut = 0;
		*linkModeOut = 0;
		*linkErrOut = EINVAL;
		return ok;
	}
	*linkFoundOut = 1;
	*linkErrOut = 0;
	*linkModeOut = (int)fields[BTRC_WIN_FIELD_MODE];
	if (fields[BTRC_WIN_FIELD_KIND] == BTRC_WIN_KIND_SYMLINK) {
		*modeOut = ok ? *modeOut : (int)fields[BTRC_WIN_FIELD_MODE];
	}
	return ok;
}

static inline int btrcWinChmodPath(const char *path, int mode) {
	return path == NULL ? -1 : _chmod(path, mode);
}

static inline int btrcWinMkdirPath(const char *path, int mode) {
	(void)mode;
	return path == NULL ? -1 : _mkdir(path);
}

static inline int btrcWinRenamePath(const char *source, const char *destination) {
	if (source == NULL || destination == NULL) { return -1; }
	wchar_t *wideSrc = NULL;
	wchar_t *wideDst = NULL;
	if (btrcWinLongPath(source, &wideSrc) != 0) { return -1; }
	if (btrcWinLongPath(destination, &wideDst) != 0) {
		free(wideSrc);
		return -1;
	}
	int ok = MoveFileExW(wideSrc, wideDst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) ? 0 : -1;
	free(wideSrc);
	free(wideDst);
	return ok;
}

static inline int btrcWinUnlinkPath(const char *path) {
	return path == NULL ? -1 : _unlink(path);
}

static inline int btrcWinRemoveRecursiveAt(void *parentHandle, const char *name) {
	void *child = NULL;
	int status = btrcWinOpenAt(parentHandle, (char *)name, BTRC_WIN_PURPOSE_REMOVE, 0, BTRC_WIN_SHAPE_ANY, NULL, &child);
	if (status == ERROR_FILE_NOT_FOUND || status == ERROR_PATH_NOT_FOUND) { return 0; }
	if (status != 0) { return -1; }
	long long fields[BTRC_WIN_FIELD_COUNT];
	memset(fields, 0, sizeof(fields));
	if (btrcWinDescribeHandle(child, fields) != 0) {
		btrcWinClose(child);
		return -1;
	}
	int result = 0;
	if (fields[BTRC_WIN_FIELD_KIND] == BTRC_WIN_KIND_DIRECTORY) {
		void *cursor = btrcWinDirectoryOpen(child);
		if (cursor == NULL) {
			btrcWinClose(child);
			return -1;
		}
		for (;;) {
			char *entryName = NULL;
			int nextStatus = btrcWinDirectoryNext(cursor, &entryName);
			if (nextStatus != 0) { result = -1; break; }
			if (entryName == NULL) { break; }
			result = btrcWinRemoveRecursiveAt(child, entryName);
			btrcWinFree(entryName);
			if (result != 0) { break; }
		}
		btrcWinDirectoryClose(cursor);
	}
	if (result == 0 && btrcWinDelete(child, 1) != 0) { result = -1; }
	btrcWinClose(child);
	return result;
}

static inline int btrcWinRemoveRecursivePath(const char *path) {
	if (path == NULL || path[0] == '\0') { return -1; }
	char *full = NULL;
	int status = btrcWinFullPath((char *)path, &full);
	if (status != 0 || full == NULL) { return -1; }
	int rootLen = btrcWinRootLength(full);
	if (rootLen <= 0 || full[rootLen] == '\0') {
		btrcWinFree(full);
		return -1;
	}
	void *current = NULL;
	int consumed = 0;
	status = btrcWinOpenRoot(full, &current, &consumed);
	if (status != 0) {
		btrcWinFree(full);
		return -1;
	}
	const char *cursor = full + consumed;
	const char *lastComp = NULL;
	while (*cursor != '\0') {
		while (*cursor == '\\' || *cursor == '/') { cursor++; }
		if (*cursor == '\0') { break; }
		const char *next = cursor;
		while (*next != '\0' && *next != '\\' && *next != '/') { next++; }
		const char *tail = next;
		while (*tail == '\\' || *tail == '/') { tail++; }
		if (*tail == '\0') {
			size_t len = (size_t)(next - cursor);
			char *leaf = (char *)malloc(len + 1);
			if (leaf == NULL) {
				btrcWinClose(current);
				btrcWinFree(full);
				return -1;
			}
			memcpy(leaf, cursor, len);
			leaf[len] = '\0';
			int deleted = btrcWinRemoveRecursiveAt(current, leaf);
			free(leaf);
			btrcWinClose(current);
			btrcWinFree(full);
			return deleted;
		}
		size_t len = (size_t)(next - cursor);
		char *part = (char *)malloc(len + 1);
		if (part == NULL) {
			btrcWinClose(current);
			btrcWinFree(full);
			return -1;
		}
		memcpy(part, cursor, len);
		part[len] = '\0';
		void *child = NULL;
		status = btrcWinOpenAt(current, part, BTRC_WIN_PURPOSE_LIST, 0, BTRC_WIN_SHAPE_DIRECTORY, NULL, &child);
		free(part);
		btrcWinClose(current);
		if (status != 0) {
			btrcWinFree(full);
			return (status == ERROR_FILE_NOT_FOUND || status == ERROR_PATH_NOT_FOUND) ? 0 : -1;
		}
		current = child;
		cursor = next;
	}
	(void)lastComp;
	btrcWinClose(current);
	btrcWinFree(full);
	return -1;
}

static inline char *btrcWinRealPathDup(const char *path) {
	if (path == NULL || path[0] == '\0') { return NULL; }
	void *handle = NULL;
	if (btrcWinOpenPath((char *)path, BTRC_WIN_PURPOSE_INSPECT, 0, NULL, &handle) == 0) {
		char *finalPath = NULL;
		int status = btrcWinFinalPath(handle, &finalPath);
		btrcWinClose(handle);
		if (status == 0 && finalPath != NULL) { return finalPath; }
	}
	char *full = NULL;
	if (btrcWinFullPath((char *)path, &full) == 0 && full != NULL) {
		wchar_t *wide = NULL;
		if (btrcWinLongPath(full, &wide) == 0) {
			DWORD attrs = GetFileAttributesW(wide);
			free(wide);
			if (attrs != INVALID_FILE_ATTRIBUTES) { return full; }
		}
		btrcWinFree(full);
	}
	return NULL;
}

static inline int btrcWinWriteTempAndReplace(const char *path, const char *candidate, const char *data, int total) {
	void *handle = NULL;
	wchar_t *wide = NULL;
	if (btrcWinLongPath(candidate, &wide) != 0) { return 0; }
	HANDLE file = CreateFileW(wide, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
	free(wide);
	if (file == INVALID_HANDLE_VALUE) { return 0; }
	handle = (void *)file;
	if (total > 0 && btrcWinWriteAll(handle, (char *)data, total) != 0) {
		btrcWinDelete(handle, 1);
		btrcWinClose(handle);
		return 0;
	}
	if (btrcWinFlush(handle) != 0) {
		btrcWinDelete(handle, 1);
		btrcWinClose(handle);
		return 0;
	}
	btrcWinClose(handle);
	if (btrcWinRenamePath(candidate, path) != 0) {
		btrcWinUnlinkPath(candidate);
		return 0;
	}
	return 1;
}

#endif
