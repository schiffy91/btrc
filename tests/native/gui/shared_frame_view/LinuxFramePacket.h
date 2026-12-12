/* Independent BTF1, BTF2 and BTF3 encoder shared by the EGL and kernel-buffer test producers. */
#ifndef BTRC_TEST_LINUX_FRAME_PACKET_H
#define BTRC_TEST_LINUX_FRAME_PACKET_H
#include <endian.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#define REQUIRE(x) do { if (!(x)) { fprintf(stderr, "%s failed at line %d\n", #x, __LINE__); exit(1); } } while (0)

/* The extension of BTF2 and BTF3: a YUV image's encoding (0 BT.709, 1 BT.601,
 * 2 BT.2020) and range (0 limited, 1 full); with `syncobj` >= 0 the DRM
 * timeline syncobj whose `acquirePoint` marks the image complete, and with
 * `releaseSyncobj` >= 0 (BTF3) the one whose `releasePoint` the receiver
 * signals once nothing reads the image. Descriptors of -1 send none. */
typedef struct {
    uint32_t encoding, range;
    uint64_t acquirePoint, releasePoint;
    int syncobj, releaseSyncobj;
} FrameExtension;

/* Encode one image's planes independently of the receiver: one descriptor
 * per plane, the layout the producer's allocator chose. With an extension
 * the datagram is BTF2, or BTF3 when it names a release point, and the
 * syncobjs follow the planes' descriptors, acquire first. */
static inline void sendExtended(const char* path, const int* fds, unsigned planes, unsigned width, unsigned height, uint32_t fourcc,
                                uint64_t modifier, const uint32_t* strides, const uint32_t* offsets, const FrameExtension* extension) {
    REQUIRE(planes >= 1 && planes <= 4);
    uint32_t words[24] = { 0, htole32(width), htole32(height), htole32(fourcc),
                           htole32((uint32_t)modifier), htole32((uint32_t)(modifier >> 32)), htole32(planes), 0 };
    for (unsigned i = 0; i < planes; i++) {
        words[8 + 2 * i] = htole32(strides[i]);
        words[9 + 2 * i] = htole32(offsets[i]);
    }
    int sent[6];
    unsigned count = planes;
    memcpy(sent, fds, planes * sizeof(int));
    bool releases = extension && extension->releaseSyncobj >= 0;
    if (extension) {
        bool acquires = extension->syncobj >= 0;
        words[16] = htole32(extension->encoding);
        words[17] = htole32(extension->range);
        words[18] = htole32((acquires ? 1u : 0u) | (releases ? 2u : 0u));
        words[19] = 0;
        words[20] = htole32((uint32_t)extension->acquirePoint);
        words[21] = htole32((uint32_t)(extension->acquirePoint >> 32));
        words[22] = htole32((uint32_t)extension->releasePoint);
        words[23] = htole32((uint32_t)(extension->releasePoint >> 32));
        if (acquires) { sent[count++] = extension->syncobj; }
        if (releases) { sent[count++] = extension->releaseSyncobj; }
    }
    memcpy(words, !extension ? "BTF1" : releases ? "BTF3" : "BTF2", 4);
    size_t length = (!extension ? 16 : releases ? 24 : 22) * sizeof(uint32_t);
    struct sockaddr_un peer = { .sun_family = AF_UNIX };
    REQUIRE(strlen(path) < sizeof peer.sun_path);
    strcpy(peer.sun_path, path);
    struct iovec payload = {words, length};
    union { struct cmsghdr align; char bytes[CMSG_SPACE(6 * sizeof(int))]; } control;
    struct msghdr msg = { .msg_name = &peer, .msg_namelen = sizeof peer, .msg_iov = &payload, .msg_iovlen = 1,
        .msg_control = control.bytes, .msg_controllen = CMSG_SPACE(count * sizeof(int)) };
    struct cmsghdr* c = CMSG_FIRSTHDR(&msg);
    c->cmsg_level = SOL_SOCKET;
    c->cmsg_type = SCM_RIGHTS;
    c->cmsg_len = CMSG_LEN(count * sizeof(int));
    memcpy(CMSG_DATA(c), sent, count * sizeof(int));
    int sock = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    REQUIRE(sock >= 0);
    ssize_t size = sendmsg(sock, &msg, MSG_DONTWAIT);
    if (size < 0 && (errno == ENOENT || errno == ECONNREFUSED)) { puts("closed"); }
    else { REQUIRE(size == (ssize_t)length); puts("sent"); }
    close(sock);
    fflush(stdout);
}

static inline void sendPlanes(const char* path, const int* fds, unsigned planes, unsigned width, unsigned height, uint32_t fourcc,
                       uint64_t modifier, const uint32_t* strides, const uint32_t* offsets) {
    sendExtended(path, fds, planes, width, height, fourcc, modifier, strides, offsets, NULL);
}

/* One linear plane. An invalid request points past the end of a real
 * DMA-BUF of the right format. */
static inline void sendFrame(const char* path, int backingFd, unsigned width, unsigned height, uint32_t fourcc, uint32_t stride, uint32_t offset) {
    sendPlanes(path, &backingFd, 1, width, height, fourcc, 0, &stride, &offset);
}
#endif
