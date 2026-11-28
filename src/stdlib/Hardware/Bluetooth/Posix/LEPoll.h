#ifndef BTRC_BLUETOOTH_LE_POLL_H
#define BTRC_BLUETOOTH_LE_POLL_H
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <stdint.h>
#include <time.h>

static inline int64_t leMillis(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static inline int leWait(int fd, short events, int timeout) {
    struct pollfd item = {.fd = fd, .events = events};
    int64_t deadline = leMillis() + timeout;
    for (;;) {
        int64_t left = deadline - leMillis();
        int ready = poll(&item, 1, left > 0 ? (int)left : 0);
        if (ready >= 0 || errno != EINTR) return ready;
    }
}
#endif
