#ifndef BTRC_FSKIT_SESSION_H
#define BTRC_FSKIT_SESSION_H
#include "../Native/Host.h"
#include <arpa/inet.h>
#include <CommonCrypto/CommonHMAC.h>
#include <CommonCrypto/CommonDigest.h>
#include <sys/socket.h>
#include <unistd.h>
/* Both endpoints run on the same Mac. The resource identifies this private
 * session and contains no BTRC addresses or process-local file descriptors. */
typedef struct {
    char magic[16];
    unsigned char uuid[16], secret[32];
    unsigned short port;
    int writable, links, xattrs, allowOthers, uid, gid, kernelPermissions;
    char name[91];
} BtrcFSKitResource;
#define BTRC_FSKIT_MAGIC "BTRC-FSKIT-v1"
enum { BtrcFSKitDetach = 100 };
typedef struct {
    long node, otherNode, handle, offset, count;
    int operation, flags, mode, amount;
    unsigned nameSize, otherSize, dataSize;
    BtrcFSAttributes attributes;
} BtrcFSKitRequest;
typedef struct {
    BtrcFSReply reply;
    int error, size;
} BtrcFSKitReply;
static inline int btrcFSKitTransfer(int fd, void *bytes, size_t count, int writing) {
    unsigned char *p = bytes;
    while (count) {
        ssize_t n = writing ? send(fd, p, count, 0) : recv(fd, p, count, 0);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return n < 0 ? errno : ENOTCONN;
        p += n;
        count -= (size_t)n;
    }
    return 0;
}
/* Authenticate both peers without sending the disk resource's capability to a
 * process that acquired the same loopback port after the host exited. */
typedef struct {
    unsigned char client[32], server[32], role;
} BtrcFSKitChallenge;
static inline void btrcFSKitProof(const BtrcFSKitResource *session, BtrcFSKitChallenge *challenge, unsigned char role,
                                  unsigned char out[32]) {
    challenge->role = role;
    CCHmac(kCCHmacAlgSHA256, session->secret, sizeof(session->secret), challenge, sizeof(*challenge), out);
}
static inline int btrcFSKitAuthenticate(int fd, const BtrcFSKitResource *session, int isServer) {
    BtrcFSKitChallenge challenge = {0};
    unsigned char proof[32], expected[32];
    if (!isServer)
        arc4random_buf(challenge.client, sizeof(challenge.client));
    int e = btrcFSKitTransfer(fd, challenge.client, sizeof(challenge.client), !isServer);
    if (e)
        return e;
    if (isServer)
        arc4random_buf(challenge.server, sizeof(challenge.server));
    e = btrcFSKitTransfer(fd, challenge.server, sizeof(challenge.server), isServer);
    if (e)
        return e;
    btrcFSKitProof(session, &challenge, 'S', expected);
    if (isServer)
        memcpy(proof, expected, sizeof(proof));
    e = btrcFSKitTransfer(fd, proof, sizeof(proof), isServer);
    if (e)
        return e;
    if (!isServer && timingsafe_bcmp(proof, expected, sizeof(proof)))
        return EACCES;
    btrcFSKitProof(session, &challenge, 'C', expected);
    if (!isServer)
        memcpy(proof, expected, sizeof(proof));
    e = btrcFSKitTransfer(fd, proof, sizeof(proof), !isServer);
    if (e)
        return e;
    return isServer && timingsafe_bcmp(proof, expected, sizeof(proof)) ? EACCES : 0;
}
#endif
