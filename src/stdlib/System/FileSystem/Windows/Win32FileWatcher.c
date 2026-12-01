#include "Win32FileWatcher.h"
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

typedef struct BtrcWinWatchItem {
	int kind;
	int isDir;
	char* path;
} BtrcWinWatchItem;

struct BtrcWin32FileWatcherImpl {
	HANDLE dirHandle;
	HANDLE eventHandle;
	OVERLAPPED overlapped;
	char* rootUtf8;
	unsigned char buffer[65536];
	bool pending;
	BtrcWinWatchItem* queue;
	size_t head;
	size_t count;
	size_t capacity;
};

static wchar_t* btrcWatcherUtf8ToWide(const char* s) {
	if (!s) { return NULL; }
	int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
	if (n <= 0) { return NULL; }
	wchar_t* w = (wchar_t*)calloc((size_t)n, sizeof(wchar_t));
	if (w) { MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n); }
	return w;
}

static char* btrcWatcherJoinUtf8(const char* root, const wchar_t* rel, DWORD relBytes) {
	int relChars = (int)(relBytes / sizeof(wchar_t));
	int utfLen = WideCharToMultiByte(CP_UTF8, 0, rel, relChars, NULL, 0, NULL, NULL);
	if (utfLen < 0) { return NULL; }
	size_t rootLen = strlen(root);
	bool needSep = rootLen > 0 && root[rootLen - 1] != '\\' && root[rootLen - 1] != '/';
	char* out = (char*)malloc(rootLen + (needSep ? 1u : 0u) + (size_t)utfLen + 1u);
	if (!out) { return NULL; }
	memcpy(out, root, rootLen);
	size_t pos = rootLen;
	if (needSep) { out[pos++] = '\\'; }
	if (utfLen > 0) {
		WideCharToMultiByte(CP_UTF8, 0, rel, relChars, out + pos, utfLen, NULL, NULL);
		pos += (size_t)utfLen;
	}
	out[pos] = '\0';
	return out;
}

static void btrcWatcherPush(struct BtrcWin32FileWatcherImpl* w, int kind, int isDir, char* path) {
	if (!path) { return; }
	if (w->count >= 65536u) {
		free(path);
		return;
	}
	if (w->count == w->capacity) {
		size_t nextCap = w->capacity == 0 ? 64u : w->capacity * 2u;
		BtrcWinWatchItem* next = (BtrcWinWatchItem*)malloc(nextCap * sizeof(BtrcWinWatchItem));
		if (!next) { free(path); return; }
		for (size_t i = 0; i < w->count; i++) {
			next[i] = w->queue[(w->head + i) % w->capacity];
		}
		free(w->queue);
		w->queue = next;
		w->head = 0;
		w->capacity = nextCap;
	}
	size_t tail = (w->head + w->count) % w->capacity;
	w->queue[tail].kind = kind;
	w->queue[tail].isDir = isDir;
	w->queue[tail].path = path;
	w->count++;
}

static bool btrcWatcherArm(struct BtrcWin32FileWatcherImpl* w) {
	if (w->pending) { return true; }
	ResetEvent(w->eventHandle);
	memset(&w->overlapped, 0, sizeof(w->overlapped));
	w->overlapped.hEvent = w->eventHandle;
	DWORD filter = FILE_NOTIFY_CHANGE_FILE_NAME | FILE_NOTIFY_CHANGE_DIR_NAME |
		FILE_NOTIFY_CHANGE_SIZE | FILE_NOTIFY_CHANGE_LAST_WRITE | FILE_NOTIFY_CHANGE_CREATION;
	BOOL ok = ReadDirectoryChangesW(w->dirHandle, w->buffer, (DWORD)sizeof(w->buffer), TRUE, filter, NULL, &w->overlapped, NULL);
	if (!ok && GetLastError() != ERROR_IO_PENDING) { return false; }
	w->pending = true;
	return true;
}

BtrcWin32FileWatcher btrcWin32WatcherOpen(const char* rootPath) {
	if (!rootPath || rootPath[0] == '\0') { return NULL; }
	wchar_t* wroot = btrcWatcherUtf8ToWide(rootPath);
	if (!wroot) { return NULL; }
	HANDLE h = CreateFileW(wroot, FILE_LIST_DIRECTORY, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
		NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED, NULL);
	free(wroot);
	if (h == INVALID_HANDLE_VALUE) { return NULL; }
	HANDLE ev = CreateEventW(NULL, TRUE, FALSE, NULL);
	if (!ev) { CloseHandle(h); return NULL; }
	struct BtrcWin32FileWatcherImpl* w = (struct BtrcWin32FileWatcherImpl*)calloc(1u, sizeof(*w));
	if (!w) { CloseHandle(ev); CloseHandle(h); return NULL; }
	w->dirHandle = h;
	w->eventHandle = ev;
	w->rootUtf8 = _strdup(rootPath);
	if (!w->rootUtf8 || !btrcWatcherArm(w)) {
		btrcWin32WatcherClose(w);
		return NULL;
	}
	return w;
}

void btrcWin32WatcherClose(BtrcWin32FileWatcher w) {
	if (!w) { return; }
	if (w->dirHandle && w->dirHandle != INVALID_HANDLE_VALUE) {
		CancelIoEx(w->dirHandle, &w->overlapped);
		CloseHandle(w->dirHandle);
	}
	if (w->eventHandle) { CloseHandle(w->eventHandle); }
	for (size_t i = 0; i < w->count; i++) {
		free(w->queue[(w->head + i) % w->capacity].path);
	}
	free(w->queue);
	free(w->rootUtf8);
	free(w);
}

int btrcWin32WatcherWaitCount(BtrcWin32FileWatcher w, int timeoutMs) {
	if (!w) { return 0; }
	if (w->count > 0) { return (int)w->count; }
	if (!btrcWatcherArm(w)) { return 0; }
	DWORD waitMs = timeoutMs < 0 ? INFINITE : (DWORD)timeoutMs;
	DWORD st = WaitForSingleObject(w->eventHandle, waitMs);
	if (st != WAIT_OBJECT_0) { return (int)w->count; }
	DWORD bytes = 0;
	BOOL ok = GetOverlappedResult(w->dirHandle, &w->overlapped, &bytes, FALSE);
	w->pending = false;
	if (!ok || bytes == 0) {
		btrcWatcherPush(w, 4, 1, _strdup(w->rootUtf8));
		btrcWatcherArm(w);
		return (int)w->count;
	}
	size_t offset = 0;
	for (;;) {
		const FILE_NOTIFY_INFORMATION* fni = (const FILE_NOTIFY_INFORMATION*)(w->buffer + offset);
		int kind = 1;
		if (fni->Action == FILE_ACTION_ADDED) { kind = 0; }
		else if (fni->Action == FILE_ACTION_MODIFIED) { kind = 1; }
		else if (fni->Action == FILE_ACTION_REMOVED) { kind = 2; }
		else if (fni->Action == FILE_ACTION_RENAMED_OLD_NAME || fni->Action == FILE_ACTION_RENAMED_NEW_NAME) { kind = 3; }
		char* full = btrcWatcherJoinUtf8(w->rootUtf8, fni->FileName, fni->FileNameLength);
		int isDir = 0;
		if (full) {
			wchar_t* wf = btrcWatcherUtf8ToWide(full);
			if (wf) {
				DWORD attrs = GetFileAttributesW(wf);
				if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0) { isDir = 1; }
				free(wf);
			}
			btrcWatcherPush(w, kind, isDir, full);
		}
		if (fni->NextEntryOffset == 0) { break; }
		offset += fni->NextEntryOffset;
		if (offset >= bytes) { break; }
	}
	btrcWatcherArm(w);
	return (int)w->count;
}

int btrcWin32WatcherPop(BtrcWin32FileWatcher w, int* kindOut, int* isDirOut, char* pathOut, size_t pathCap, size_t* lenOut) {
	if (!w || w->count == 0) { return 0; }
	BtrcWinWatchItem item = w->queue[w->head];
	w->head = (w->head + 1u) % w->capacity;
	w->count--;
	if (kindOut) { *kindOut = item.kind; }
	if (isDirOut) { *isDirOut = item.isDir; }
	size_t n = item.path ? strlen(item.path) : 0u;
	if (pathCap > 0 && pathOut) {
		size_t copy = n >= pathCap ? pathCap - 1u : n;
		if (copy > 0) { memcpy(pathOut, item.path, copy); }
		pathOut[copy] = '\0';
		if (lenOut) { *lenOut = copy; }
	} else if (lenOut) {
		*lenOut = 0;
	}
	free(item.path);
	return 1;
}
#else
BtrcWin32FileWatcher btrcWin32WatcherOpen(const char* rootPath) { (void)rootPath; return NULL; }
void btrcWin32WatcherClose(BtrcWin32FileWatcher w) { (void)w; }
int btrcWin32WatcherWaitCount(BtrcWin32FileWatcher w, int timeoutMs) { (void)w; (void)timeoutMs; return 0; }
int btrcWin32WatcherPop(BtrcWin32FileWatcher w, int* k, int* d, char* p, size_t c, size_t* l) { (void)w; (void)k; (void)d; (void)p; (void)c; (void)l; return 0; }
#endif
