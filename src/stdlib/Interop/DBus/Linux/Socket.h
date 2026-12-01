#pragma once

/* SDK includes for the Unix-domain socket the D-Bus transport is. The typed
 * binding imports the socket address, which the hosted ABI does not carry. */
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <poll.h>
#include <pwd.h>
#include <sys/stat.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/uio.h>
#include <sys/wait.h>
#include <unistd.h>

typedef struct sockaddr_un DBusSocketAddress;

/* Attach rights to the first payload byte. A positive short write transfers all
 * rights, so the caller writes the remaining bytes without a control record. */
static inline ssize_t btrcDBusSendDescriptors(int socketFd, const unsigned char* data,
                                              size_t size, const int* descriptors, int count) {
    if (count < 1 || count > 16 || size == 0) { errno = EINVAL; return -1; }
    union {
        struct cmsghdr alignment;
        unsigned char bytes[CMSG_SPACE(16 * sizeof(int))];
    } control = {0};
    struct iovec part = {(void*)data, size};
    struct msghdr message = {0};
    size_t bytes = (size_t)count * sizeof(int);
    message.msg_iov = &part;
    message.msg_iovlen = 1;
    message.msg_control = control.bytes;
    message.msg_controllen = CMSG_SPACE(bytes);
    struct cmsghdr* field = CMSG_FIRSTHDR(&message);
    field->cmsg_level = SOL_SOCKET;
    field->cmsg_type = SCM_RIGHTS;
    field->cmsg_len = CMSG_LEN(bytes);
    memcpy(CMSG_DATA(field), descriptors, bytes);
    return sendmsg(socketFd, &message, MSG_NOSIGNAL);
}

/* Receive one part of a single frame. SCM_RIGHTS uses the CMSG macros and
 * an aligned variable-length control record. Return all installed handles
 * close-on-exec, including those delivered before a truncation error. Linux
 * limits one SCM_RIGHTS send to 253 descriptors. Space for 256 also accounts
 * for trailing control-record padding. */
static inline ssize_t btrcDBusReceive(int socketFd, unsigned char* data, size_t size,
                                     int* descriptors, int* received) {
    union {
        struct cmsghdr alignment;
        unsigned char bytes[CMSG_SPACE(sizeof(int) * 256)];
    } control;
    struct iovec part = {data, size};
    struct msghdr message = {0};
    message.msg_iov = &part;
    message.msg_iovlen = 1;
    message.msg_control = control.bytes;
    message.msg_controllen = sizeof(control.bytes);
    *received = 0;
    ssize_t result = recvmsg(socketFd, &message, MSG_CMSG_CLOEXEC);
    if (result < 0) { return result; }
    for (struct cmsghdr* field = CMSG_FIRSTHDR(&message); field; field = CMSG_NXTHDR(&message, field)) {
        if (field->cmsg_level == SOL_SOCKET && field->cmsg_type == SCM_RIGHTS) {
            size_t bytes = field->cmsg_len - CMSG_LEN(0);
            memcpy(descriptors + *received, CMSG_DATA(field), bytes);
            *received += (int)(bytes / sizeof(int));
        }
    }
    if (message.msg_flags & MSG_CTRUNC) {
        errno = EMSGSIZE;
        return -1;
    }
    return result;
}

static inline int btrcDBusStatIsDir(const struct stat *status) { return S_ISDIR(status->st_mode) ? 1 : 0; }
static inline int btrcDBusStatIsSock(const struct stat *status) { return S_ISSOCK(status->st_mode) ? 1 : 0; }
static inline int btrcDBusStatIsReg(const struct stat *status) { return S_ISREG(status->st_mode) ? 1 : 0; }
static inline unsigned long long btrcDBusStatUid(const struct stat *status) { return (unsigned long long)status->st_uid; }
static inline int btrcDBusStatModeDisallowed(const struct stat *status, mode_t disallowed) {
    return (status->st_mode & disallowed) != (mode_t)0 ? 1 : 0;
}

static inline char** btrcDBusEnviron(void) {
    extern char** environ;
    return environ;
}
