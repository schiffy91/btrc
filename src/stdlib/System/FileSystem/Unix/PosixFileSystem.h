#ifndef BTRC_SYSTEM_FILESYSTEM_POSIX_FS_H
#define BTRC_SYSTEM_FILESYSTEM_POSIX_FS_H

#include "PosixIO.h"
#include <dirent.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/types.h>

#if defined(__APPLE__)
#include <sys/acl.h>

/* Darwin ACLs can grant permissions independently of the mode bits. An
 * allow entry can also be inherited by a candidate, so keep only deny-only
 * ACLs on directories used as the publication source. */
static inline int btrcPosixStageACLProtected(int descriptor) {
	filesec_t security = filesec_init();
	if (security == NULL) return 0;
	struct stat status;
	int present = 0;
	acl_t acl = NULL;
	int ok = fstatx_np(descriptor, &status, security) == 0 &&
		filesec_query_property(security, FILESEC_ACL, &present) == 0;
	if (ok && present) {
		ok = filesec_get_property(security, FILESEC_ACL, &acl) == 0 && acl != NULL;
		if (ok) {
			acl_entry_t entry;
			int index = ACL_FIRST_ENTRY;
			while (acl_get_entry(acl, index, &entry) == 0) {
				acl_tag_t tag;
				if (acl_get_tag_type(entry, &tag) != 0 || tag != ACL_EXTENDED_DENY) {
					ok = 0;
					break;
				}
				index = ACL_NEXT_ENTRY;
			}
		}
	}
	if (acl != NULL) acl_free(acl);
	filesec_free(security);
	return ok;
}
#endif

/* The source name of a POSIX rename/unlink must be under kernel-enforced
 * ownership. Group or world write access requires a separate private area.
 * A Linux POSIX ACL's group-class mask is reflected in these mode bits. */
static inline int btrcPosixProtectedStageSource(int descriptor, int privateArea) {
	struct stat status;
	if (fstat(descriptor, &status) != 0 || !S_ISDIR(status.st_mode)) return 0;
	if (privateArea) {
		if (status.st_uid != geteuid() || (status.st_mode & 0777) != 0700) return 0;
	} else if ((status.st_uid != geteuid() && status.st_uid != 0) || (status.st_mode & 0022) != 0) {
		return 0;
	}
#if defined(__APPLE__)
	return btrcPosixStageACLProtected(descriptor);
#else
	return 1;
#endif
}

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

static inline int btrcPosixRemoveEmptyDirAt(int directory, const char *name) {
	return unlinkat(directory, name, AT_REMOVEDIR);
}

#endif
