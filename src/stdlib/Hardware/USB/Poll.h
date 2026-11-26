#ifndef BTRC_STDLIB_HARDWARE_USB_POLL_H
#define BTRC_STDLIB_HARDWARE_USB_POLL_H

#include <poll.h>

static inline void btrcUSBPollSet(struct pollfd *descriptors, int index, int fd) {
    descriptors[index].fd = fd;
    descriptors[index].events = POLLIN;
    descriptors[index].revents = 0;
}

#endif
