#ifndef BTRC_SYSTEM_FILESYSTEM_POSIX_IO_H
#define BTRC_SYSTEM_FILESYSTEM_POSIX_IO_H

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static inline int btrcPosixDescriptorCloseOnExec(int descriptor) {
	int flags = fcntl(descriptor, F_GETFD, 0);
	return (flags >= 0 && fcntl(descriptor, F_SETFD, flags | FD_CLOEXEC) == 0) ? 1 : 0;
}

static inline int btrcPosixDescriptorNonblocking(int descriptor) {
	int flags = fcntl(descriptor, F_GETFL, 0);
	return (flags >= 0 && fcntl(descriptor, F_SETFL, flags | O_NONBLOCK) == 0) ? 1 : 0;
}

static inline int btrcPosixPathExists(const char *path) {
	if (!path) { return 0; }
	struct stat st;
	return stat(path, &st) == 0 ? 1 : 0;
}

static inline void btrcPosixFillSnapshotFields(
	const struct stat *status,
	int *kindOut,
	long long *sizeOut,
	unsigned long long *devOut,
	unsigned long long *inoOut,
	unsigned long long *modeOut,
	unsigned long long *mtimeSecOut,
	unsigned long long *mtimeNsecOut,
	unsigned long long *ctimeSecOut,
	unsigned long long *ctimeNsecOut
) {
	int kind = 3;
	if (S_ISREG(status->st_mode)) { kind = 0; }
	else if (S_ISDIR(status->st_mode)) { kind = 1; }
	else if (S_ISLNK(status->st_mode)) { kind = 2; }
	const struct timespec *modified = (const struct timespec *)&status->st_mtime;
	const struct timespec *changed = (const struct timespec *)&status->st_ctime;
	*kindOut = kind;
	*sizeOut = (long long)status->st_size;
	*devOut = (unsigned long long)status->st_dev;
	*inoOut = (unsigned long long)status->st_ino;
	*modeOut = (unsigned long long)status->st_mode;
	*mtimeSecOut = (unsigned long long)modified->tv_sec;
	*mtimeNsecOut = (unsigned long long)modified->tv_nsec;
	*ctimeSecOut = (unsigned long long)changed->tv_sec;
	*ctimeNsecOut = (unsigned long long)changed->tv_nsec;
}

static inline int btrcPosixDescribeStream(
	FILE *stream,
	int *nativeErr,
	int *kindOut,
	long long *sizeOut,
	unsigned long long *devOut,
	unsigned long long *inoOut,
	unsigned long long *modeOut,
	unsigned long long *mtimeSecOut,
	unsigned long long *mtimeNsecOut,
	unsigned long long *ctimeSecOut,
	unsigned long long *ctimeNsecOut
) {
	struct stat status;
	errno = 0;
	if (fstat(fileno(stream), &status) != 0) {
		*nativeErr = errno;
		return 1;
	}
	btrcPosixFillSnapshotFields(&status, kindOut, sizeOut, devOut, inoOut, modeOut, mtimeSecOut, mtimeNsecOut, ctimeSecOut, ctimeNsecOut);
	return 0;
}

#endif
