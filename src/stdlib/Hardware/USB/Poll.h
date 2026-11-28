#ifndef BTRC_STDLIB_HARDWARE_USB_POLL_H
#define BTRC_STDLIB_HARDWARE_USB_POLL_H

#if defined(_WIN32)
#include <winsock2.h>
#else
#include <poll.h>
#endif

static inline void btrcUSBPollSet(struct pollfd *descriptors, int index, int fd) {
    descriptors[index].fd = fd;
    descriptors[index].events = POLLIN;
    descriptors[index].revents = 0;
}

#endif
