#ifndef BTRC_SYSTEM_DAEMON_POSIX_H
#define BTRC_SYSTEM_DAEMON_POSIX_H

/* glibc hides O_CLOEXEC, O_NOFOLLOW, lstat and realpath under strict C11.
 * The package manifest defines _GNU_SOURCE for Linux ahead of every include;
 * this covers a translation unit that includes the header first on its own. */
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1
#endif

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

static inline int btrcPosixDaemonFillRandom(unsigned char *bytes) {
	int descriptor = open("/dev/urandom", (int)O_RDONLY | (int)O_CLOEXEC);
	if (descriptor < 0) { return 0; }
	int offset = 0;
	while (offset < 16) {
		ssize_t count = read(descriptor, bytes + offset, (size_t)(16 - offset));
		if (count > (ssize_t)0) {
			offset = offset + (int)count;
		} else if (count < (ssize_t)0 && errno == EINTR) {
			continue;
		} else {
			break;
		}
	}
	close(descriptor);
	return offset == 16 ? 1 : 0;
}

static inline int btrcPosixDaemonOwnedDir(const char *path, unsigned int mask, unsigned int required) {
	struct stat status;
	if (lstat(path, &status) != 0 || !S_ISDIR(status.st_mode) ||
	    (uid_t)status.st_uid != geteuid() || ((unsigned int)status.st_mode & mask) != required) {
		return 0;
	}
	char *canonical = realpath(path, NULL);
	if (canonical == NULL) { return 0; }
	struct stat resolved;
	int matches = stat(canonical, &resolved) == 0 &&
	    resolved.st_dev == status.st_dev && resolved.st_ino == status.st_ino;
	free(canonical);
	return matches ? 1 : 0;
}

static inline int btrcPosixDaemonCreatePrivateDir(const char *path) {
	if (mkdir(path, (mode_t)0700) != 0 && errno != EEXIST) { return 0; }
	return btrcPosixDaemonOwnedDir(path, 0777u, 0700u);
}

static inline char *btrcPosixDaemonRealpath(const char *path) { return realpath(path, NULL); }

static inline int btrcPosixDaemonSecureFileMeta(const char *path, struct stat *out) {
	struct stat inspected;
	if (lstat(path, &inspected) != 0 || !S_ISREG(inspected.st_mode) ||
	    (uid_t)inspected.st_uid != geteuid() || inspected.st_nlink != (nlink_t)1 ||
	    (inspected.st_mode & (mode_t)0777) != (mode_t)0600) {
		return 0;
	}
	if (out != NULL) { *out = inspected; }
	return 1;
}

static inline int btrcPosixDaemonReadSmall(const char *path, char *buffer, int capacity) {
	struct stat inspected;
	if (!btrcPosixDaemonSecureFileMeta(path, &inspected) ||
	    inspected.st_size < (off_t)1 || inspected.st_size > (off_t)128 || capacity < 129) {
		return 0;
	}
	int descriptor = open(path, (int)O_RDONLY | (int)O_NOFOLLOW | (int)O_CLOEXEC);
	if (descriptor < 0) { return 0; }
	struct stat opened;
	if (fstat(descriptor, &opened) != 0 || opened.st_dev != inspected.st_dev ||
	    opened.st_ino != inspected.st_ino || opened.st_uid != inspected.st_uid ||
	    opened.st_nlink != (nlink_t)1 || !S_ISREG(opened.st_mode) ||
	    (opened.st_mode & (mode_t)0777) != (mode_t)0600) {
		close(descriptor);
		return 0;
	}
	int length = 0;
	while (length < 129) {
		ssize_t count = read(descriptor, buffer + length, (size_t)(129 - length));
		if (count > (ssize_t)0) {
			length = length + (int)count;
		} else if (count < (ssize_t)0 && errno == EINTR) {
			continue;
		} else {
			break;
		}
	}
	close(descriptor);
	if (length < 1 || length > 128) { return 0; }
	return length;
}

static inline int btrcPosixDaemonCreateFile(const char *path, const char *content, size_t length) {
	int descriptor = open(path, (int)O_WRONLY | (int)O_CREAT | (int)O_EXCL | (int)O_NOFOLLOW | (int)O_CLOEXEC, (mode_t)0600);
	if (descriptor < 0) { return 0; }
	size_t offset = 0;
	int written = 1;
	while (offset < length) {
		ssize_t count = write(descriptor, content + offset, length - offset);
		if (count > (ssize_t)0) {
			offset = offset + (size_t)count;
		} else if (count < (ssize_t)0 && errno == EINTR) {
			continue;
		} else {
			written = 0;
			break;
		}
	}
	int durable = written && fsync(descriptor) == 0;
	int closed = close(descriptor) == 0;
	if (!durable || !closed) {
		unlink(path);
		return 0;
	}
	return 1;
}

static inline int btrcPosixDaemonRemoveFile(const char *path) {
	struct stat status;
	if (lstat(path, &status) != 0) { return errno == ENOENT ? 1 : 0; }
	if (!btrcPosixDaemonSecureFileMeta(path, NULL)) { return 0; }
	return unlink(path) == 0 ? 1 : 0;
}

static inline int btrcPosixDaemonPrepareLog(const char *path) {
	int descriptor = open(path, (int)O_WRONLY | (int)O_APPEND | (int)O_CREAT | (int)O_NOFOLLOW | (int)O_CLOEXEC, (mode_t)0600);
	if (descriptor < 0) { return 0; }
	struct stat status;
	int safe = fstat(descriptor, &status) == 0 && S_ISREG(status.st_mode) &&
	    (uid_t)status.st_uid == geteuid() && status.st_nlink == (nlink_t)1 &&
	    (status.st_mode & (mode_t)0777) == (mode_t)0600;
	int closed = close(descriptor) == 0;
	return (safe && closed) ? 1 : 0;
}

static inline int btrcPosixDaemonPathAbsent(const char *path) {
	struct stat status;
	if (lstat(path, &status) == 0) { return 0; }
	return errno == ENOENT ? 1 : 0;
}

static inline int btrcPosixDaemonSafeFile(const char *path) {
	return btrcPosixDaemonSecureFileMeta(path, NULL);
}

#endif
