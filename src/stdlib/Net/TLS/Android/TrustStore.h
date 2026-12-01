#ifndef BTRC_STDLIB_TLS_ANDROID_TRUST_STORE_H
#define BTRC_STDLIB_TLS_ANDROID_TRUST_STORE_H

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct BtrcTlsAndroidBufferStorage {
	unsigned char* data;
	int length;
	int capacity;
} *BtrcTlsAndroidBuffer;

static inline void btrcTlsAndroidBufferRelease(BtrcTlsAndroidBuffer buf) {
	if (buf == NULL) { return; }
	free(buf->data);
	free(buf);
}

static inline int btrcTlsAndroidBufferLength(BtrcTlsAndroidBuffer buf) {
	return buf != NULL ? buf->length : 0;
}

static inline const unsigned char* btrcTlsAndroidBufferBytes(BtrcTlsAndroidBuffer buf) {
	return (buf != NULL && buf->length > 0) ? buf->data : NULL;
}

static inline int btrcTlsAndroidBufferAppend(BtrcTlsAndroidBuffer buf, const unsigned char* bytes, int count) {
	if (buf == NULL || count < 0 || buf->length > 16777216 - count) { return 0; }
	if (count == 0) { return 1; }
	if (buf->length + count > buf->capacity) {
		int nextCap = buf->capacity > 0 ? buf->capacity : 4096;
		while (nextCap < buf->length + count) {
			if (nextCap > 8388608) { nextCap = 16777216; break; }
			nextCap *= 2;
		}
		if (nextCap < buf->length + count) { return 0; }
		unsigned char* grown = (unsigned char*)realloc(buf->data, (size_t)nextCap);
		if (grown == NULL) { return 0; }
		buf->data = grown;
		buf->capacity = nextCap;
	}
	memcpy(buf->data + buf->length, bytes, (size_t)count);
	buf->length += count;
	return 1;
}

static inline BtrcTlsAndroidBuffer btrcTlsAndroidReadFile(const char* path) {
	if (path == NULL || path[0] == '\0') { return NULL; }
	int flags = O_RDONLY | O_NONBLOCK;
#ifdef O_CLOEXEC
	flags |= O_CLOEXEC;
#endif
	int fd = open(path, flags);
	if (fd < 0) { return NULL; }
#ifndef O_CLOEXEC
	(void)fcntl(fd, F_SETFD, FD_CLOEXEC);
#endif
	struct stat st;
	if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > 16777216) {
		close(fd);
		return NULL;
	}
	int length = (int)st.st_size;
	BtrcTlsAndroidBuffer buf = (BtrcTlsAndroidBuffer)calloc(1, sizeof(*buf));
	if (buf == NULL) { close(fd); return NULL; }
	buf->data = (unsigned char*)malloc((size_t)length);
	if (buf->data == NULL) { close(fd); free(buf); return NULL; }
	buf->capacity = length;
	int at = 0;
	while (at < length) {
		int left = length - at;
		ssize_t got = read(fd, buf->data + at, (size_t)(left > 65536 ? 65536 : left));
		if (got < (ssize_t)0 && errno == EINTR) { continue; }
		if (got <= (ssize_t)0) { close(fd); btrcTlsAndroidBufferRelease(buf); return NULL; }
		at += (int)got;
	}
	unsigned char extra = 0;
	int complete = (at == length && read(fd, &extra, 1u) == (ssize_t)0);
	close(fd);
	if (!complete) { btrcTlsAndroidBufferRelease(buf); return NULL; }
	buf->length = length;
	return buf;
}

static inline int btrcTlsAndroidIsDirectory(const char* path) {
	if (path == NULL || path[0] == '\0') { return 0; }
	struct stat info;
	return (stat(path, &info) == 0 && S_ISDIR(info.st_mode)) ? 1 : 0;
}

static inline int btrcTlsAndroidStatStatus(const char* path) {
	if (path == NULL || path[0] == '\0') { return -1; }
	struct stat info;
	if (stat(path, &info) == 0) { return 1; }
	return errno == ENOENT ? 0 : -1;
}

/* Extract PEM blocks (-----BEGIN ...----- through -----END ...-----) from an
 * Android cacerts entry so human-readable OpenSSL metadata headers are skipped. */
static inline void btrcTlsAndroidExtractPem(BtrcTlsAndroidBuffer dst, const unsigned char* src, int len) {
	static const char beginPrefix[] = "-----BEGIN ";
	static const char endPrefix[] = "-----END ";
	int pos = 0;
	int inBlock = 0;
	while (pos < len) {
		int start = pos;
		while (pos < len && src[pos] != '\n') {
			if (src[pos] == 0) { return; }
			pos++;
		}
		int end = pos;
		if (pos < len) { pos++; }
		int lineLen = end - start;
		if (!inBlock) {
			if (lineLen >= 11 && memcmp(src + start, beginPrefix, 11u) == 0) {
				inBlock = 1;
				(void)btrcTlsAndroidBufferAppend(dst, src + start, pos - start);
			}
		} else {
			(void)btrcTlsAndroidBufferAppend(dst, src + start, pos - start);
			if (lineLen >= 9 && memcmp(src + start, endPrefix, 9u) == 0) {
				static const unsigned char nl[1] = {'\n'};
				if (pos == end) { (void)btrcTlsAndroidBufferAppend(dst, nl, 1); }
				inBlock = 0;
			}
		}
	}
}

static inline void btrcTlsAndroidScanDirectory(BtrcTlsAndroidBuffer dst, const char* dirPath) {
	DIR* dir = opendir(dirPath);
	if (dir == NULL) { return; }
	struct dirent* entry;
	while ((entry = readdir(dir)) != NULL) {
		if (entry->d_name[0] == '.') { continue; }
		char fullPath[1024];
		int written = snprintf(fullPath, sizeof(fullPath), "%s/%s", dirPath, entry->d_name);
		if (written <= 0 || (size_t)written >= sizeof(fullPath)) { continue; }
		BtrcTlsAndroidBuffer item = btrcTlsAndroidReadFile(fullPath);
		if (item == NULL) { continue; }
		if (item->length <= 262144) { btrcTlsAndroidExtractPem(dst, item->data, item->length); }
		btrcTlsAndroidBufferRelease(item);
		if (dst->length >= 16000000) { break; }
	}
	closedir(dir);
}

static inline BtrcTlsAndroidBuffer btrcTlsAndroidSystemCacerts(void) {
	BtrcTlsAndroidBuffer out = (BtrcTlsAndroidBuffer)calloc(1, sizeof(*out));
	if (out == NULL) { return NULL; }
	/* Android 14+ Conscrypt APEX takes precedence over legacy /system cacerts. */
	btrcTlsAndroidScanDirectory(out, "/apex/com.android.conscrypt/cacerts");
	if (out->length == 0) {
		btrcTlsAndroidScanDirectory(out, "/system/etc/security/cacerts");
	}
	if (out->length == 0) {
		btrcTlsAndroidBufferRelease(out);
		return NULL;
	}
	return out;
}

#endif
