#ifndef BTRC_STDLIB_HARDWARE_BLUETOOTH_POLL_H
#define BTRC_STDLIB_HARDWARE_BLUETOOTH_POLL_H

#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <string.h>
#include <unistd.h>

static inline void btrcBluetoothSetPollFd(struct pollfd *descriptors, int index, int fd) {
    descriptors[index].fd = fd;
    descriptors[index].events = POLLIN;
    descriptors[index].revents = 0;
}

static inline int btrcBluetoothPollOne(int fd, int writing, int waitMillis) {
    struct pollfd pending;
    pending.fd = fd;
    pending.events = writing ? POLLOUT : POLLIN;
    pending.revents = 0;
    int ready = poll(&pending, (nfds_t)1, waitMillis);
    if (ready < 0 && errno == EINTR) { return -2; }
    return ready > 0 ? 1 : 0;
}

static inline int btrcBluetoothReadPacket(int fd, unsigned char *buffer, int capacity) {
    int count = (int)read(fd, buffer, (size_t)capacity);
    if (count > 0) { return count; }
    if (count == 0) { return 0; }
    if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) { return -1; }
    return -2;
}

static inline int btrcBluetoothWritePacket(int fd, const unsigned char *buffer, int length) {
    int count = (int)write(fd, buffer, (size_t)length);
    if (count == length) { return 1; }
    if (count < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) { return 0; }
    return -1;
}

static inline void btrcBluetoothCloseFd(int fd) {
    if (fd >= 0) { close(fd); }
}

static inline const char *btrcBluetoothErrorText(int code) {
    return strerror(code);
}

static inline int btrcBluetoothTimedOutCode(void) {
    return ETIMEDOUT;
}

static inline int btrcBluetoothUnsupportedCode(void) {
    return ENOTSUP;
}

#endif
