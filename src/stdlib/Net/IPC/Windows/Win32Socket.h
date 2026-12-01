#pragma once

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <afunix.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum {
	BTRC_IPC_ERR_GENERIC = 0,
	BTRC_IPC_ERR_NOENT = 1,
	BTRC_IPC_ERR_ACCES = 2,
	BTRC_IPC_ERR_TIMEDOUT = 3,
	BTRC_IPC_ERR_CONNREFUSED = 4,
	BTRC_IPC_ERR_INVAL = 5,
	BTRC_IPC_ERR_IO = 6,
	BTRC_IPC_ERR_OVERFLOW = 7,
	BTRC_IPC_ERR_NOMEM = 8
};

static inline void btrcIpcEnsureWsa(void) {
	static bool btrcIpcWsaStarted = false;
	if (!btrcIpcWsaStarted) {
		WSADATA data;
		if (WSAStartup(MAKEWORD(2, 2), &data) == 0) { btrcIpcWsaStarted = true; }
	}
}

static inline wchar_t *btrcIpcUtf8ToWide(const char *s) {
	if (!s) { return NULL; }
	int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
	if (n <= 0) { return NULL; }
	wchar_t *w = (wchar_t *)calloc((size_t)n, sizeof(wchar_t));
	if (w) { MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n); }
	return w;
}

static inline int btrcIpcClassifyErrno(int code) {
	if (code == ENOENT || code == ERROR_FILE_NOT_FOUND || code == ERROR_PATH_NOT_FOUND) { return BTRC_IPC_ERR_NOENT; }
	if (code == EACCES || code == ERROR_ACCESS_DENIED || code == WSAEACCES) { return BTRC_IPC_ERR_ACCES; }
	if (code == ETIMEDOUT || code == WSAETIMEDOUT) { return BTRC_IPC_ERR_TIMEDOUT; }
	if (code == ECONNREFUSED || code == WSAECONNREFUSED) { return BTRC_IPC_ERR_CONNREFUSED; }
	if (code == EINVAL || code == WSAEINVAL || code == ERROR_INVALID_PARAMETER) { return BTRC_IPC_ERR_INVAL; }
	if (code == EIO) { return BTRC_IPC_ERR_IO; }
	if (code == EOVERFLOW) { return BTRC_IPC_ERR_OVERFLOW; }
	if (code == ENOMEM || code == WSA_NOT_ENOUGH_MEMORY || code == ERROR_NOT_ENOUGH_MEMORY) { return BTRC_IPC_ERR_NOMEM; }
	return BTRC_IPC_ERR_GENERIC;
}

static inline int btrcIpcErrnoValue(int category) {
	if (category == BTRC_IPC_ERR_NOENT) { return ENOENT; }
	if (category == BTRC_IPC_ERR_ACCES) { return EACCES; }
	if (category == BTRC_IPC_ERR_TIMEDOUT) { return ETIMEDOUT; }
	if (category == BTRC_IPC_ERR_CONNREFUSED) { return ECONNREFUSED; }
	if (category == BTRC_IPC_ERR_INVAL) { return EINVAL; }
	if (category == BTRC_IPC_ERR_IO) { return EIO; }
	if (category == BTRC_IPC_ERR_OVERFLOW) { return EOVERFLOW; }
	if (category == BTRC_IPC_ERR_NOMEM) { return ENOMEM; }
	return EIO;
}

static inline int btrcIpcPathFits(const char *path) {
	if (!path) { return 0; }
	size_t len = strlen(path);
	SOCKADDR_UN sample;
	if (len < 2u || len >= sizeof(sample.sun_path)) { return 0; }
	bool isAbs = (path[0] == '/' || path[0] == '\\') || (len >= 3u && path[1] == ':' && (path[2] == '/' || path[2] == '\\'));
	return isAbs && path[len - 1u] != '/' && path[len - 1u] != '\\' ? 1 : 0;
}

unsigned long long btrcIpcCurrentUser(void) {
	HANDLE token = NULL;
	unsigned long long hash = 1469598103934665603ULL;
	if (OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) {
		DWORD needed = 0;
		GetTokenInformation(token, TokenUser, NULL, 0, &needed);
		if (needed > 0) {
			void *buf = malloc(needed);
			if (buf && GetTokenInformation(token, TokenUser, buf, needed, &needed)) {
				PSID sid = ((TOKEN_USER *)buf)->User.Sid;
				DWORD sidLen = GetLengthSid(sid);
				const unsigned char *bytes = (const unsigned char *)sid;
				for (DWORD i = 0; i < sidLen; i++) {
					hash ^= (unsigned long long)bytes[i];
					hash *= 1099511628211ULL;
				}
			}
			free(buf);
		}
		CloseHandle(token);
	}
	return hash;
}

static inline int btrcIpcFileId(const char *path, int expectDir, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
	wchar_t *wpath = btrcIpcUtf8ToWide(path);
	if (!wpath) { if (errOut) *errOut = ENOMEM; return -1; }
	DWORD attrs = GetFileAttributesW(wpath);
	if (attrs == INVALID_FILE_ATTRIBUTES) {
		DWORD e = GetLastError();
		free(wpath);
		if (errOut) { *errOut = (e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND) ? ENOENT : (int)e; }
		return (e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND) ? 0 : -1;
	}
	bool isDir = (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0;
	if (expectDir && !isDir) { free(wpath); if (errOut) *errOut = EACCES; return -1; }
	if (!expectDir && isDir) { free(wpath); if (errOut) *errOut = EEXIST; return -1; }
	HANDLE h = CreateFileW(wpath, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING,
		FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
	free(wpath);
	if (h != INVALID_HANDLE_VALUE) {
		BY_HANDLE_FILE_INFORMATION info;
		if (GetFileInformationByHandle(h, &info)) {
			if (devOut) *devOut = (unsigned long long)info.dwVolumeSerialNumber;
			if (inoOut) *inoOut = (((unsigned long long)info.nFileIndexHigh) << 32) | (unsigned long long)info.nFileIndexLow;
		}
		CloseHandle(h);
	}
	return 1;
}

static inline int btrcIpcInspectPath(const char *path, int expectDir, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
	(void)user;
	return btrcIpcFileId(path, expectDir, devOut, inoOut, errOut);
}

static inline int btrcIpcCheckPrivateSockIgnoreMode(const char *path, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
	(void)user;
	return btrcIpcFileId(path, 0, devOut, inoOut, errOut);
}

static inline int btrcIpcUnlinkEndpoint(const char *path, unsigned long long user, unsigned long long dev, unsigned long long ino, int *errOut) {
	unsigned long long curDev = 0, curIno = 0;
	int st = btrcIpcCheckPrivateSockIgnoreMode(path, user, &curDev, &curIno, errOut);
	if (st <= 0) { return st == 0 ? 1 : -1; }
	if ((dev != 0ULL || ino != 0ULL) && (curDev != dev || curIno != ino)) { return 1; }
	wchar_t *wpath = btrcIpcUtf8ToWide(path);
	if (!wpath) { if (errOut) *errOut = ENOMEM; return -1; }
	BOOL ok = DeleteFileW(wpath);
	free(wpath);
	if (!ok && GetLastError() != ERROR_FILE_NOT_FOUND) {
		if (errOut) *errOut = (int)GetLastError();
		return -1;
	}
	return 1;
}

static inline int btrcIpcCreateSocket(void) {
	btrcIpcEnsureWsa();
	SOCKET s = socket(AF_UNIX, SOCK_STREAM, 0);
	if (s == INVALID_SOCKET) { return -1; }
	u_long nb = 1;
	ioctlsocket(s, FIONBIO, &nb);
	return (int)s;
}

static inline int btrcIpcFillAddr(const char *path, SOCKADDR_UN *addr, int *errOut) {
	if (!btrcIpcPathFits(path)) { if (errOut) *errOut = EINVAL; return 0; }
	memset(addr, 0, sizeof(*addr));
	addr->sun_family = AF_UNIX;
	size_t n = strlen(path);
	memcpy(addr->sun_path, path, n + 1u);
	return 1;
}

static inline int btrcIpcConnectStart(int fd, const char *path, int *errOut) {
	SOCKADDR_UN addr;
	if (!btrcIpcFillAddr(path, &addr, errOut)) { return -1; }
	int rc = connect((SOCKET)fd, (struct sockaddr *)&addr, (int)sizeof(addr));
	if (rc == 0) { return 1; }
	int e = WSAGetLastError();
	if (e == WSAEWOULDBLOCK || e == WSAEINPROGRESS) { return 0; }
	if (errOut) *errOut = e;
	return -1;
}

static inline int btrcIpcFinishConnect(int fd, int *errOut) {
	int soErr = 0;
	int len = (int)sizeof(soErr);
	if (getsockopt((SOCKET)fd, SOL_SOCKET, SO_ERROR, (char *)&soErr, &len) != 0) {
		if (errOut) *errOut = WSAGetLastError();
		return -1;
	}
	if (soErr != 0) { if (errOut) *errOut = soErr; return -1; }
	return 1;
}

static inline int btrcIpcPollOne(int fd, int writing, int waitMillis, int *errOut);

static inline int btrcIpcProbe(int fd, const char *path, int *errOut) {
	int st = btrcIpcConnectStart(fd, path, errOut);
	if (st == 1) { return 1; }
	if (st == 0) {
		int p = btrcIpcPollOne(fd, 1, 250, errOut);
		if (p <= 0) { return 0; }
		return btrcIpcFinishConnect(fd, errOut) > 0 ? 1 : 0;
	}
	return 0;
}

static inline int btrcIpcBindAndSecure(int fd, const char *path, int backlog, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
	SOCKADDR_UN addr;
	if (!btrcIpcFillAddr(path, &addr, errOut)) { return -1; }
	if (bind((SOCKET)fd, (struct sockaddr *)&addr, (int)sizeof(addr)) != 0) {
		if (errOut) *errOut = WSAGetLastError();
		return -1;
	}
	if (listen((SOCKET)fd, backlog > 0 ? backlog : 16) != 0) {
		if (errOut) *errOut = WSAGetLastError();
		return -1;
	}
	(void)btrcIpcInspectPath(path, 0, user, devOut, inoOut, NULL);
	return 1;
}

static inline int btrcIpcAccept(int fd, int *errOut) {
	SOCKET c = accept((SOCKET)fd, NULL, NULL);
	if (c == INVALID_SOCKET) {
		int e = WSAGetLastError();
		if (e == WSAEWOULDBLOCK) { return -2; }
		if (errOut) *errOut = e;
		return -1;
	}
	u_long nb = 1;
	ioctlsocket(c, FIONBIO, &nb);
	return (int)c;
}

static inline int btrcIpcPollOne(int fd, int writing, int waitMillis, int *errOut) {
	WSAPOLLFD pfd;
	memset(&pfd, 0, sizeof(pfd));
	pfd.fd = (SOCKET)fd;
	pfd.events = writing ? POLLWRNORM : POLLRDNORM;
	int rc = WSAPoll(&pfd, 1, waitMillis);
	if (rc < 0) { if (errOut) *errOut = WSAGetLastError(); return -1; }
	if (rc == 0) { return 0; }
	if ((pfd.revents & POLLNVAL) != 0) { if (errOut) *errOut = EINVAL; return -1; }
	return 1;
}

static inline int btrcIpcRecv(int fd, unsigned char *buffer, int length, int *errOut) {
	int n = recv((SOCKET)fd, (char *)buffer, length, 0);
	if (n >= 0) { return n; }
	int e = WSAGetLastError();
	if (e == WSAEWOULDBLOCK) { return -2; }
	if (errOut) *errOut = e;
	return -1;
}

static inline int btrcIpcSend(int fd, const unsigned char *buffer, int length, int *errOut) {
	int n = send((SOCKET)fd, (const char *)buffer, length, 0);
	if (n >= 0) { return n; }
	int e = WSAGetLastError();
	if (e == WSAEWOULDBLOCK) { return -2; }
	if (errOut) *errOut = e;
	return -1;
}

static inline void btrcIpcClose(int fd) {
	if (fd >= 0) { closesocket((SOCKET)fd); }
}
#else
static inline int btrcIpcClassifyErrno(int code) { (void)code; return 0; }
static inline int btrcIpcErrnoValue(int category) { (void)category; return 0; }
static inline int btrcIpcPathFits(const char *path) { (void)path; return 0; }
unsigned long long btrcIpcCurrentUser(void) { return 0ULL; }
static inline int btrcIpcInspectPath(const char *p, int d, unsigned long long u, unsigned long long *a, unsigned long long *b, int *e) { (void)p;(void)d;(void)u;(void)a;(void)b;(void)e; return -1; }
static inline int btrcIpcCheckPrivateSockIgnoreMode(const char *p, unsigned long long u, unsigned long long *a, unsigned long long *b, int *e) { (void)p;(void)u;(void)a;(void)b;(void)e; return -1; }
static inline int btrcIpcUnlinkEndpoint(const char *p, unsigned long long u, unsigned long long a, unsigned long long b, int *e) { (void)p;(void)u;(void)a;(void)b;(void)e; return -1; }
static inline int btrcIpcCreateSocket(void) { return -1; }
static inline int btrcIpcConnectStart(int fd, const char *p, int *e) { (void)fd;(void)p;(void)e; return -1; }
static inline int btrcIpcFinishConnect(int fd, int *e) { (void)fd;(void)e; return -1; }
static inline int btrcIpcProbe(int fd, const char *p, int *e) { (void)fd;(void)p;(void)e; return 0; }
static inline int btrcIpcBindAndSecure(int fd, const char *p, int bl, unsigned long long u, unsigned long long *a, unsigned long long *b, int *e) { (void)fd;(void)p;(void)bl;(void)u;(void)a;(void)b;(void)e; return -1; }
static inline int btrcIpcAccept(int fd, int *e) { (void)fd;(void)e; return -1; }
static inline int btrcIpcPollOne(int fd, int w, int ms, int *e) { (void)fd;(void)w;(void)ms;(void)e; return -1; }
static inline int btrcIpcRecv(int fd, unsigned char *b, int l, int *e) { (void)fd;(void)b;(void)l;(void)e; return -1; }
static inline int btrcIpcSend(int fd, const unsigned char *b, int l, int *e) { (void)fd;(void)b;(void)l;(void)e; return -1; }
static inline void btrcIpcClose(int fd) { (void)fd; }
#endif
