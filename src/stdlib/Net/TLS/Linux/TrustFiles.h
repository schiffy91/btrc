#ifndef BTRC_STDLIB_TLS_LINUX_TRUST_FILES_H
#define BTRC_STDLIB_TLS_LINUX_TRUST_FILES_H

#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct BtrcTlsFileBytesStorage {
	unsigned char* data;
	int length;
} *BtrcTlsFileBytesHandle;

static inline void btrcTlsFileBytesRelease(BtrcTlsFileBytesHandle handle) {
	if (handle == NULL) { return; }
	free(handle->data);
	free(handle);
}

static inline BtrcTlsFileBytesHandle btrcTlsReadTrustFile(const char* path, long long deadlineMs, long long (*remainingFn)(long long)) {
	if (path == NULL || path[0] == '\0') { return NULL; }
	int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
	if (fd < 0) { return NULL; }
	struct stat metadata;
	if (fstat(fd, &metadata) != 0 || !S_ISREG(metadata.st_mode) || metadata.st_size <= 0 || metadata.st_size > 16777216) {
		close(fd);
		return NULL;
	}
	int length = (int)metadata.st_size;
	unsigned char* buffer = (unsigned char*)malloc((size_t)length);
	if (buffer == NULL) {
		close(fd);
		return NULL;
	}
	int at = 0;
	while (at < length && remainingFn(deadlineMs) > 0LL) {
		int left = length - at;
		ssize_t got = read(fd, buffer + at, (size_t)(left > 65536 ? 65536 : left));
		if (got < (ssize_t)0 && errno == EINTR) { continue; }
		if (got <= (ssize_t)0) {
			free(buffer);
			close(fd);
			return NULL;
		}
		at += (int)got;
	}
	unsigned char extra = 0;
	int complete = (at == length && read(fd, &extra, (size_t)1) == (ssize_t)0);
	close(fd);
	if (!complete) {
		free(buffer);
		return NULL;
	}
	BtrcTlsFileBytesHandle handle = (BtrcTlsFileBytesHandle)malloc(sizeof(*handle));
	if (handle == NULL) {
		free(buffer);
		return NULL;
	}
	handle->data = buffer;
	handle->length = length;
	return handle;
}

static inline int btrcTlsReadTrustFileOpen(const char* path, int* outLength, unsigned char* chunk, int chunkCap) {
	(void)chunk;
	(void)chunkCap;
	if (path == NULL || path[0] == '\0' || outLength == NULL) { return -1; }
	int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
	if (fd < 0) { return -1; }
	struct stat metadata;
	if (fstat(fd, &metadata) != 0 || !S_ISREG(metadata.st_mode) || metadata.st_size <= 0 || metadata.st_size > 16777216) {
		close(fd);
		return -1;
	}
	*outLength = (int)metadata.st_size;
	return fd;
}

static inline int btrcTlsReadTrustFd(int fd, unsigned char* chunk, int capacity) {
	while (1) {
		ssize_t got = read(fd, chunk, (size_t)capacity);
		if (got < (ssize_t)0 && errno == EINTR) { continue; }
		return (int)got;
	}
}

static inline void btrcTlsCloseFd(int fd) {
	if (fd >= 0) { close(fd); }
}

static inline int btrcTlsIsDirectory(const char* path) {
	if (path == NULL || path[0] == '\0') { return 0; }
	struct stat info;
	return (stat(path, &info) == 0 && S_ISDIR(info.st_mode)) ? 1 : 0;
}

/* 1 if exists (or non-ENOENT/ENOTDIR error), 0 if missing (ENOENT or ENOTDIR). */
static inline int btrcTlsPathMissing(const char* path) {
	struct stat info;
	if (stat(path, &info) == 0) { return 0; }
	return (errno == ENOENT || errno == ENOTDIR) ? 1 : 0;
}

/* 1 if stat succeeds, 0 if ENOENT, -1 on other error. */
static inline int btrcTlsStatStatus(const char* path) {
	struct stat info;
	if (stat(path, &info) == 0) { return 1; }
	return errno == ENOENT ? 0 : -1;
}

#endif
