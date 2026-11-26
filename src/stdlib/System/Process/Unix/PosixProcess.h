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
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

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
