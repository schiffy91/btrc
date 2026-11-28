#ifndef BTRC_SYSTEM_PROCESS_POSIX_H
#define BTRC_SYSTEM_PROCESS_POSIX_H

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* The bound below which a launcher closes inherited descriptors when
 * run()'s own bound is refused: the hard RLIMIT_NOFILE, at least 3, and
 * 1048576 when that limit is unlimited or larger. -1 only when the limit
 * cannot be read. */
static inline int btrcPosixDescriptorLimitBound(void) {
	struct rlimit limit;
	if (getrlimit(RLIMIT_NOFILE, &limit) != 0) { return -1; }
	if (limit.rlim_max == RLIM_INFINITY || limit.rlim_max > (rlim_t)1048576) { return 1048576; }
	if (limit.rlim_max < (rlim_t)3) { return 3; }
	return (int)limit.rlim_max;
}

static inline char **btrcPosixEnviron(void) {
	extern char **environ;
	return environ;
}

static inline int btrcPosixExitCode(int raw) {
	if (raw == -1) { return 127; }
	if (WIFEXITED(raw)) { return WEXITSTATUS(raw); }
	if (WIFSIGNALED(raw)) { return 128 + WTERMSIG(raw); }
	return raw;
}

static inline int btrcPosixTerminatingSignal(int raw) {
	if (raw == -1 || !WIFSIGNALED(raw)) { return 0; }
	return WTERMSIG(raw);
}

static inline void btrcPosixSuppressSigpipe(int descriptor) {
#if defined(__APPLE__)
	if (descriptor >= 0) { fcntl(descriptor, F_SETNOSIGPIPE, 1); }
#else
	(void)descriptor;
#endif
}

static inline ssize_t btrcPosixWriteNoSigpipe(int descriptor, const char *data, size_t count) {
#if defined(__APPLE__)
	return write(descriptor, data, count);
#else
	int pipeSignal = (int)SIGPIPE;
	sigset_t pipeMask;
	sigset_t previousMask;
	sigset_t pendingBefore;
	sigemptyset(&pipeMask);
	sigaddset(&pipeMask, pipeSignal);
	int wasPending = 0;
	if (sigpending(&pendingBefore) == 0) {
		wasPending = sigismember(&pendingBefore, pipeSignal) == 1 ? 1 : 0;
	}
	int masked = pthread_sigmask(SIG_BLOCK, &pipeMask, &previousMask) == 0 ? 1 : 0;
	ssize_t written = write(descriptor, data, count);
	int savedErrno = errno;
	if (written < (ssize_t)0 && savedErrno == EPIPE && !wasPending) {
		sigset_t pendingAfter;
		if (sigpending(&pendingAfter) == 0 && sigismember(&pendingAfter, pipeSignal) == 1) {
			int consumed = 0;
			sigwait(&pipeMask, &consumed);
		}
	}
	if (masked) {
		pthread_sigmask(SIG_SETMASK, &previousMask, NULL);
	}
	errno = savedErrno;
	return written;
#endif
}

#endif
