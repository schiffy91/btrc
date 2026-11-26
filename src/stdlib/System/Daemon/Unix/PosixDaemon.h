#ifndef BTRC_SYSTEM_DAEMON_POSIX_H
#define BTRC_SYSTEM_DAEMON_POSIX_H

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

#endif
