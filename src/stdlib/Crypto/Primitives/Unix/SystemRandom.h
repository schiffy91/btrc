#pragma once
#include <errno.h>
#include <sys/random.h>

static inline int btrcUnixRandomFill(unsigned char* out, int length) {
	int filled = 0;
	while (filled < length) {
		ssize_t count = getrandom(out + filled, (size_t)(length - filled), 0U);
		if (count > (ssize_t)0) {
			filled += (int)count;
		} else if (count == (ssize_t)0 || errno != EINTR) {
			return -1;
		}
	}
	return 0;
}
