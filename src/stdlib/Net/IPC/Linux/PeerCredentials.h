#ifndef BTRC_STDLIB_NET_IPC_LINUX_PEER_CREDENTIALS_H
#define BTRC_STDLIB_NET_IPC_LINUX_PEER_CREDENTIALS_H

#include <errno.h>
#include <sys/socket.h>
#include <sys/types.h>

static inline int btrcIpcPeerUser(int descriptor, unsigned long long *userOut) {
    struct ucred credentials;
    socklen_t size = (socklen_t)sizeof(credentials);
    if (getsockopt(descriptor, SOL_SOCKET, SO_PEERCRED, &credentials, &size) != 0) { return -1; }
    if ((size_t)size != sizeof(credentials)) {
        errno = EIO;
        return -1;
    }
    *userOut = (unsigned long long)credentials.uid;
    return 0;
}

#endif
