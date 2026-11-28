#ifndef BTRC_STDLIB_HARDWARE_BLUETOOTH_POLL_H
#define BTRC_STDLIB_HARDWARE_BLUETOOTH_POLL_H

#include <errno.h>
#include <limits.h>
#include <string.h>
#ifdef __APPLE__
#include <TargetConditionals.h>
#if TARGET_OS_OSX
#include "MacOS/Classic.h"
#endif
#endif
#ifdef _WIN32
#include <winsock2.h>
#include <stdint.h>
#else
#include <poll.h>
#include <unistd.h>
#endif

static inline void btrcBluetoothSetPollFd(struct pollfd *descriptors, int index, int fd) {
    descriptors[index].fd = fd;
    descriptors[index].events = POLLIN;
    descriptors[index].revents = 0;
}

static inline int btrcBluetoothPollOne(int fd, int writing, int waitMillis) {
#if defined(__APPLE__) && TARGET_OS_OSX
    if (writing) {
        int result = btrcMacClassicWriteReady(fd, waitMillis);
        if (result != -3) return result;
    }
#endif
    struct pollfd pending;
    pending.fd = fd;
    pending.events = writing ? POLLOUT : POLLIN;
    pending.revents = 0;
#ifdef _WIN32
    int ready = WSAPoll(&pending, 1, waitMillis);
    if (ready == SOCKET_ERROR && WSAGetLastError() == WSAEINTR) return -2;
#else
    int ready = poll(&pending, (nfds_t)1, waitMillis);
    if (ready < 0 && errno == EINTR) { return -2; }
#endif
    return ready > 0 ? 1 : 0;
}

static inline int btrcBluetoothReadPacket(int fd, unsigned char *buffer, int capacity) {
#ifdef _WIN32
    int count = recv((SOCKET)(uintptr_t)(unsigned)fd, (char *)buffer, capacity, 0);
    if (count < 0) return WSAGetLastError() == WSAEWOULDBLOCK ? -1 : -2;
#else
    int count = (int)read(fd, buffer, (size_t)capacity);
#endif
    if (count > 0) { return count; }
    if (count == 0) { return 0; }
    if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) { return -1; }
    return -2;
}

static inline int btrcBluetoothWritePacket(int fd, const unsigned char *buffer, int length) {
#if defined(__APPLE__) && TARGET_OS_OSX
    int result = btrcMacClassicWrite(fd, buffer, length);
    if (result != -3) return result;
#endif
#ifdef _WIN32
    int count = send((SOCKET)(uintptr_t)(unsigned)fd, (const char *)buffer, length, 0);
    if (count < 0) return WSAGetLastError() == WSAEWOULDBLOCK ? 0 : -1;
#else
    int count = (int)write(fd, buffer, (size_t)length);
#endif
    if (count == length) { return 1; }
    if (count < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) { return 0; }
    return -1;
}

static inline void btrcBluetoothCloseFd(int fd) {
#if defined(__APPLE__) && TARGET_OS_OSX
    if (btrcMacClassicClose(fd)) return;
#endif
#ifdef _WIN32
    if (fd >= 0) closesocket((SOCKET)(uintptr_t)(unsigned)fd);
#else
    if (fd >= 0) close(fd);
#endif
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
