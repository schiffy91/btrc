#ifndef BTRC_STDLIB_NET_IPC_APPLE_PEER_CREDENTIALS_H
#define BTRC_STDLIB_NET_IPC_APPLE_PEER_CREDENTIALS_H

#include <sys/types.h>
#include <unistd.h>

static inline int btrcIpcPeerUser(int descriptor, unsigned long long *userOut) {
    uid_t user = 0;
    gid_t group = 0;
    if (getpeereid(descriptor, &user, &group) != 0) { return -1; }
    *userOut = (unsigned long long)user;
    return 0;
}

#endif
