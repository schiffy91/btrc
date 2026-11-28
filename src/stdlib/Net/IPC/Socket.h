#ifndef BTRC_STDLIB_NET_IPC_SOCKET_H
#define BTRC_STDLIB_NET_IPC_SOCKET_H

#include <errno.h>
#include <poll.h>
#include <stddef.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

enum {
    BTRC_IPC_ERR_GENERIC = 0,
    BTRC_IPC_ERR_NOENT = 1,
    BTRC_IPC_ERR_ACCES = 2,
    BTRC_IPC_ERR_TIMEDOUT = 3,
    BTRC_IPC_ERR_CONNREFUSED = 4,
    BTRC_IPC_ERR_INVAL = 5,
    BTRC_IPC_ERR_IO = 6,
    BTRC_IPC_ERR_OVERFLOW = 7,
    BTRC_IPC_ERR_NOMEM = 8
};

static inline int btrcIpcClassifyErrno(int code) {
    if (code == ENOENT) { return BTRC_IPC_ERR_NOENT; }
    if (code == EACCES) { return BTRC_IPC_ERR_ACCES; }
    if (code == ETIMEDOUT) { return BTRC_IPC_ERR_TIMEDOUT; }
    if (code == ECONNREFUSED) { return BTRC_IPC_ERR_CONNREFUSED; }
    if (code == EINVAL) { return BTRC_IPC_ERR_INVAL; }
    if (code == EIO) { return BTRC_IPC_ERR_IO; }
    if (code == EOVERFLOW) { return BTRC_IPC_ERR_OVERFLOW; }
    if (code == ENOMEM) { return BTRC_IPC_ERR_NOMEM; }
    return BTRC_IPC_ERR_GENERIC;
}

static inline int btrcIpcErrnoValue(int category) {
    if (category == BTRC_IPC_ERR_NOENT) { return ENOENT; }
    if (category == BTRC_IPC_ERR_ACCES) { return EACCES; }
    if (category == BTRC_IPC_ERR_TIMEDOUT) { return ETIMEDOUT; }
    if (category == BTRC_IPC_ERR_CONNREFUSED) { return ECONNREFUSED; }
    if (category == BTRC_IPC_ERR_INVAL) { return EINVAL; }
    if (category == BTRC_IPC_ERR_IO) { return EIO; }
    if (category == BTRC_IPC_ERR_OVERFLOW) { return EOVERFLOW; }
    if (category == BTRC_IPC_ERR_NOMEM) { return ENOMEM; }
    return EIO;
}

static inline int btrcIpcPathFits(const char *path) {
    if (path == NULL) { return 0; }
    size_t len = strlen(path);
    struct sockaddr_un sample;
    return len > 1 && len < sizeof(sample.sun_path) && path[0] == '/' && path[len - 1] != '/';
}

static inline unsigned long long btrcIpcCurrentUser(void) {
    return (unsigned long long)geteuid();
}

static inline int btrcIpcInspectPath(const char *path, int expectDir, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
    struct stat st;
    if (lstat(path, &st) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return errno == ENOENT ? 0 : -1;
    }
    int typeOk = expectDir ? S_ISDIR(st.st_mode) : S_ISSOCK(st.st_mode);
    if (!typeOk || (unsigned long long)st.st_uid != user) {
        if (errOut != NULL) { *errOut = expectDir ? EACCES : EEXIST; }
        return -1;
    }
    if ((st.st_mode & (mode_t)0077) != (mode_t)0) {
        if (errOut != NULL) { *errOut = EACCES; }
        return -1;
    }
    if (devOut != NULL) { *devOut = (unsigned long long)st.st_dev; }
    if (inoOut != NULL) { *inoOut = (unsigned long long)st.st_ino; }
    return 1;
}

static inline int btrcIpcCheckPrivateSockIgnoreMode(const char *path, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
    struct stat st;
    if (lstat(path, &st) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return errno == ENOENT ? 0 : -1;
    }
    if (!S_ISSOCK(st.st_mode) || (unsigned long long)st.st_uid != user) {
        if (errOut != NULL) { *errOut = EEXIST; }
        return -1;
    }
    if (devOut != NULL) { *devOut = (unsigned long long)st.st_dev; }
    if (inoOut != NULL) { *inoOut = (unsigned long long)st.st_ino; }
    return 1;
}

static inline int btrcIpcUnlinkEndpoint(const char *path, unsigned long long user, unsigned long long dev, unsigned long long ino, int *errOut) {
    struct stat st;
    if (lstat(path, &st) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    if (!S_ISSOCK(st.st_mode) || (unsigned long long)st.st_uid != user || (unsigned long long)st.st_dev != dev || (unsigned long long)st.st_ino != ino) {
        if (errOut != NULL) { *errOut = EAGAIN; }
        return -1;
    }
    if (unlink(path) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    return 0;
}

static inline int btrcIpcCreateSocket(void) {
    return socket(AF_UNIX, SOCK_STREAM, 0);
}

static inline int btrcIpcFillAddress(const char *path, struct sockaddr_un *address, int *errOut) {
    if (!btrcIpcPathFits(path)) {
        if (errOut != NULL) { *errOut = EINVAL; }
        return 0;
    }
    memset(address, 0, sizeof(*address));
    address->sun_family = AF_UNIX;
    size_t len = strlen(path);
    memcpy(address->sun_path, path, len + 1);
    return 1;
}

static inline int btrcIpcConnectStart(int fd, const char *path, int *errOut) {
    struct sockaddr_un address;
    if (!btrcIpcFillAddress(path, &address, errOut)) { return -1; }
    if (connect(fd, (struct sockaddr *)&address, (socklen_t)sizeof(address)) == 0) { return 1; }
    int code = errno;
    if (errOut != NULL) { *errOut = code; }
    return code == EINPROGRESS ? 0 : -1;
}

static inline int btrcIpcFinishConnect(int fd, int *errOut) {
    int error = 0;
    socklen_t length = (socklen_t)sizeof(error);
    if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &length) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    if ((size_t)length != sizeof(error)) {
        if (errOut != NULL) { *errOut = EIO; }
        return -1;
    }
    if (error != 0) {
        if (errOut != NULL) { *errOut = error; }
        return -1;
    }
    return 0;
}

static inline int btrcIpcProbe(int fd, const char *path, int *errOut) {
    struct sockaddr_un address;
    if (!btrcIpcFillAddress(path, &address, errOut)) { return -1; }
    int result = connect(fd, (struct sockaddr *)&address, (socklen_t)sizeof(address));
    int code = errno;
    if (errOut != NULL) { *errOut = code; }
    if (result == 0 || code == EINPROGRESS || code == EAGAIN || code == EWOULDBLOCK) { return 1; }
    return (code == ECONNREFUSED || code == ENOENT) ? 0 : -1;
}

static inline int btrcIpcBindAndSecure(int fd, const char *path, int backlog, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut) {
    struct sockaddr_un address;
    if (!btrcIpcFillAddress(path, &address, errOut)) { return -1; }
    if (bind(fd, (struct sockaddr *)&address, (socklen_t)sizeof(address)) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    struct stat status;
    if (lstat(path, &status) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    if (!S_ISSOCK(status.st_mode) || (unsigned long long)status.st_uid != user) {
        if (errOut != NULL) { *errOut = EACCES; }
        return -1;
    }
    unsigned long long dev = (unsigned long long)status.st_dev;
    unsigned long long ino = (unsigned long long)status.st_ino;
    if (devOut != NULL) { *devOut = dev; }
    if (inoOut != NULL) { *inoOut = ino; }
    if (chmod(path, (mode_t)0600) != 0 || listen(fd, backlog) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    if (lstat(path, &status) != 0) {
        if (errOut != NULL) { *errOut = errno; }
        return -1;
    }
    if (!S_ISSOCK(status.st_mode) || (unsigned long long)status.st_uid != user || (unsigned long long)status.st_dev != dev || (unsigned long long)status.st_ino != ino || (status.st_mode & (mode_t)0077) != (mode_t)0) {
        if (errOut != NULL) { *errOut = EACCES; }
        return -1;
    }
    return 0;
}

static inline int btrcIpcAccept(int fd, int *errOut) {
    int peer = accept(fd, NULL, NULL);
    int code = peer < 0 ? errno : 0;
    if (errOut != NULL) { *errOut = code == EINTR || code == EAGAIN || code == EWOULDBLOCK ? 0 : code; }
    return peer;
}

static inline int btrcIpcPollOne(int fd, int writing, int waitMillis, int *errOut) {
    struct pollfd pending;
    pending.fd = fd;
    pending.events = writing ? POLLOUT : POLLIN;
    pending.revents = 0;
    int ready = poll(&pending, (nfds_t)1, waitMillis);
    if (ready < 0) {
        int code = errno;
        if (code == EINTR) { return -2; }
        if (errOut != NULL) { *errOut = code; }
        return -1;
    }
    if (ready == 0) {
        if (errOut != NULL) { *errOut = ETIMEDOUT; }
        return 0;
    }
    if (!writing) {
        if ((pending.revents & POLLNVAL) != 0) {
            if (errOut != NULL) { *errOut = EBADF; }
            return -1;
        }
        /* recv drains queued bytes on hangup and supplies the socket's own
         * error (including a reset) when poll reports POLLERR. */
        if ((pending.revents & (POLLIN | POLLHUP | POLLERR)) != 0) { return 1; }
    } else if ((pending.revents & POLLOUT) != 0) {
        return 1;
    }
    if (errOut != NULL) { *errOut = EIO; }
    return -1;
}

static inline int btrcIpcRecv(int fd, unsigned char *buffer, int length, int *errOut) {
    ssize_t count = recv(fd, buffer, (size_t)length, 0);
    if (count > 0) { return (int)count; }
    if (count == 0) { return 0; }
    int code = errno;
    if (code == EINTR || code == EAGAIN || code == EWOULDBLOCK) { return -2; }
    if (errOut != NULL) { *errOut = code; }
    return -1;
}

static inline int btrcIpcSend(int fd, const unsigned char *buffer, int length, int *errOut) {
    ssize_t count = send(fd, buffer, (size_t)length, MSG_NOSIGNAL);
    if (count > 0) { return (int)count; }
    if (count == 0) {
        if (errOut != NULL) { *errOut = EIO; }
        return -1;
    }
    int code = errno;
    if (code == EINTR || code == EAGAIN || code == EWOULDBLOCK) { return -2; }
    if (errOut != NULL) { *errOut = code; }
    return -1;
}

static inline void btrcIpcClose(int fd) {
    if (fd < 0) { return; }
    shutdown(fd, SHUT_RDWR);
    close(fd);
}

#endif
