#ifndef BTRC_SYSTEM_FILESYSTEM_POSIX_FS_H
#define BTRC_SYSTEM_FILESYSTEM_POSIX_FS_H

#include "PosixIO.h"
#include <dirent.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/types.h>

static inline int btrcPosixMonotonicSeed(void) {
	struct timespec now;
	if (clock_gettime(CLOCK_MONOTONIC, &now) == 0) {
		return (int)now.tv_nsec;
	}
	return 0;
}

static inline int btrcPosixSearchAccessFlag(void) {
#if defined(__linux__) || defined(__ANDROID__)
	return (int)O_PATH;
#elif defined(__APPLE__)
	return (int)O_SEARCH;
#else
	return (int)O_RDONLY;
#endif
}

static inline void btrcPosixSnapshotFromStat(const struct stat *status, long long *fields) {
	int kind = 3;
	long long size = 0LL;
	unsigned long long dev = 0ULL;
	unsigned long long ino = 0ULL;
	unsigned long long mode = 0ULL;
	unsigned long long mtimeSec = 0ULL;
	unsigned long long mtimeNsec = 0ULL;
	unsigned long long ctimeSec = 0ULL;
	unsigned long long ctimeNsec = 0ULL;
	btrcPosixFillSnapshotFields(status, &kind, &size, &dev, &ino, &mode, &mtimeSec, &mtimeNsec, &ctimeSec, &ctimeNsec);
	fields[0] = (long long)kind;
	fields[1] = size;
	fields[2] = (long long)dev;
	fields[3] = (long long)ino;
	fields[4] = (long long)mode;
	fields[5] = (long long)mtimeSec;
	fields[6] = (long long)mtimeNsec;
	fields[7] = (long long)ctimeSec;
	fields[8] = (long long)ctimeNsec;
	fields[12] = 0LL;
}

static inline int btrcPosixStatPair(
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
	struct stat st;
	errno = 0;
	int ok = stat(path, &st) == 0 ? 1 : 0;
	*foundOut = ok;
	*errOut = ok ? 0 : errno;
	*modeOut = ok ? (int)st.st_mode : 0;
	*sizeOut = ok ? (long long)st.st_size : 0LL;
	*uidOut = ok ? (int)st.st_uid : 0;
	*gidOut = ok ? (int)st.st_gid : 0;
	*mtimeOut = ok ? (long long)st.st_mtime : 0LL;
	struct stat lst;
	errno = 0;
	int lok = lstat(path, &lst) == 0 ? 1 : 0;
	*linkFoundOut = lok;
	*linkErrOut = lok ? 0 : errno;
	*linkModeOut = lok ? (int)lst.st_mode : 0;
	return ok;
}

static inline int btrcPosixStatIsLink(const struct stat *status) { return S_ISLNK(status->st_mode) ? 1 : 0; }
static inline int btrcPosixStatIsReg(const struct stat *status) { return S_ISREG(status->st_mode) ? 1 : 0; }
static inline int btrcPosixStatIsDir(const struct stat *status) { return S_ISDIR(status->st_mode) ? 1 : 0; }
static inline int btrcPosixStatModePerm(const struct stat *status) { return (int)(status->st_mode & (mode_t)0777); }
static inline unsigned long long btrcPosixStatMode(const struct stat *status) { return (unsigned long long)status->st_mode; }
static inline unsigned long long btrcPosixStatUid(const struct stat *status) { return (unsigned long long)status->st_uid; }
static inline long long btrcPosixStatSize(const struct stat *status) { return (long long)status->st_size; }
static inline long long btrcPosixStatNlink(const struct stat *status) { return (long long)status->st_nlink; }
static inline int btrcPosixStatSameIdentity(const struct stat *left, const struct stat *right) {
	return (left->st_dev == right->st_dev && left->st_ino == right->st_ino) ? 1 : 0;
}

#endif
