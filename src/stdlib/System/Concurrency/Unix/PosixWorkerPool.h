#ifndef BTRC_SYSTEM_CONCURRENCY_POSIX_WORKER_POOL_H
#define BTRC_SYSTEM_CONCURRENCY_POSIX_WORKER_POOL_H

/* glibc declares wait4 and struct rusage's BSD members only for _DEFAULT_SOURCE. */
#if defined(__linux__) && !defined(_DEFAULT_SOURCE)
#define _DEFAULT_SOURCE 1
#endif

#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>

#if !defined(MSG_NOSIGNAL)
#define MSG_NOSIGNAL 0
#endif

#endif
