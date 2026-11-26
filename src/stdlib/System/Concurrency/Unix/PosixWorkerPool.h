#ifndef BTRC_SYSTEM_CONCURRENCY_POSIX_WORKER_POOL_H
#define BTRC_SYSTEM_CONCURRENCY_POSIX_WORKER_POOL_H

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
