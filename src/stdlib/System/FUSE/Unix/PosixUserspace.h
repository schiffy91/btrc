#ifndef BTRC_SYSTEM_FUSE_POSIX_H
#define BTRC_SYSTEM_FUSE_POSIX_H

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <time.h>

/* The Windows CRT omits ESTALE. WSAESTALE is its native stale-handle error. */
#if defined(_WIN32) && !defined(ESTALE)
#define BTRC_FS_STALE 10070
#else
#define BTRC_FS_STALE ESTALE
#endif

#if defined(_WIN32) && !defined(EDQUOT)
#define BTRC_FS_QUOTA 10069
#else
#define BTRC_FS_QUOTA EDQUOT
#endif

#endif
