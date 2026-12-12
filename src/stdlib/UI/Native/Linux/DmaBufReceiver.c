/* Plain C11 that also compiles as C++, so a toolkit module written in C++
 * builds it into itself (Toolkits/Qt/SharedFrame.cpp). */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "DmaBufReceiver.h"
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <poll.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#ifdef __cplusplus
static_assert(sizeof(BtrcDmaBufHeader) == 64, "DMA-BUF header size");
static_assert(sizeof(BtrcDmaBufExtension) == 24, "DMA-BUF extension size");
#else
_Static_assert(sizeof(BtrcDmaBufHeader) == 64, "DMA-BUF header size");
_Static_assert(sizeof(BtrcDmaBufExtension) == 24, "DMA-BUF extension size");
#endif

/* The DRM syncobj interface of include/uapi/drm/drm.h, declared here so the
 * receiver builds against kernel headers older than the eventfd ioctl (6.6). */
typedef struct { uint64_t capability, value; } DrmGetCap;
typedef struct { uint32_t handle, flags; int32_t fd; uint32_t pad; } DrmSyncobjHandle;
typedef struct { uint32_t handle, pad; } DrmSyncobjDestroy;
typedef struct { uint64_t handles, points; int64_t timeout; uint32_t count, flags, first, pad; } DrmSyncobjTimelineWait;
typedef struct { uint32_t handle, flags; uint64_t point; int32_t fd; uint32_t pad; } DrmSyncobjEventfd;
#define SYNC_GET_CAP _IOWR('d', 0x0C, DrmGetCap)
#define SYNC_DESTROY _IOWR('d', 0xC0, DrmSyncobjDestroy)
#define SYNC_FD_TO_HANDLE _IOWR('d', 0xC2, DrmSyncobjHandle)
#define SYNC_TIMELINE_WAIT _IOWR('d', 0xCA, DrmSyncobjTimelineWait)
#define SYNC_EVENTFD _IOWR('d', 0xCF, DrmSyncobjEventfd)
enum {
    CAP_SYNCOBJ_TIMELINE = 0x14, WAIT_FOR_SUBMIT = 1 << 1,
    NV12 = 0x3231564E, P010 = 0x30313050,
    /* How long a held frame's acquire point may take before the frame is
     * refused, and how long a kernel without the syncobj eventfd blocks. */
    ACQUIRE_MS = 5000, BLOCKING_MS = 250
};

struct BtrcDmaBufReceiver {
    /* The socket, and the set the owner watches: the socket, or while a
     * frame is held, the eventfd its acquire point signals. */
    int socket, watch;
    /* A render node that takes syncobjs, opened at the first that arrives. */
    int drm;
    pid_t producer;
    bool holding;
    BtrcDmaBufFrame held;
    uint32_t heldSyncobj;
    int heldEvent;
    long long heldDeadline;
    char directory[sizeof("/tmp/btrc-frame-XXXXXX")];
    struct sockaddr_un address;
};

/* Initializers name every member, so the file stays warning-free as C++. */
static struct epoll_event readableEvent(void) {
    struct epoll_event event;
    memset(&event, 0, sizeof event);
    event.events = EPOLLIN;
    return event;
}

BtrcDmaBufReceiver* btrcDmaBufListen(int producerPid) {
    if (producerPid <= 0) { return NULL; }
    BtrcDmaBufReceiver* receiver = (BtrcDmaBufReceiver*)calloc(1, sizeof *receiver);
    if (!receiver) { return NULL; }
    receiver->producer = producerPid;
    receiver->socket = receiver->watch = receiver->drm = receiver->heldEvent = -1;
    strcpy(receiver->directory, "/tmp/btrc-frame-XXXXXX");
    if (!mkdtemp(receiver->directory)) { free(receiver); return NULL; }
    receiver->address.sun_family = AF_UNIX;
    snprintf(receiver->address.sun_path, sizeof receiver->address.sun_path,
             "%s/frames", receiver->directory);
    receiver->socket = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    receiver->watch = epoll_create1(EPOLL_CLOEXEC);
    int enabled = 1;
    struct epoll_event readable = readableEvent();
    if (receiver->socket < 0 || receiver->watch < 0 ||
        setsockopt(receiver->socket, SOL_SOCKET, SO_PASSCRED, &enabled, sizeof enabled) < 0 ||
        bind(receiver->socket, (struct sockaddr*)&receiver->address, sizeof receiver->address) < 0 ||
        epoll_ctl(receiver->watch, EPOLL_CTL_ADD, receiver->socket, &readable) < 0) {
        btrcDmaBufDisconnect(receiver);
        return NULL;
    }
    return receiver;
}

const char* btrcDmaBufAddress(BtrcDmaBufReceiver* receiver) {
    return receiver->address.sun_path;
}

static void unhold(BtrcDmaBufReceiver* receiver);

void btrcDmaBufDisconnect(BtrcDmaBufReceiver* receiver) {
    if (!receiver) { return; }
    if (receiver->holding) {
        btrcDmaBufRelease(&receiver->held);
        unhold(receiver);
    }
    if (receiver->drm >= 0) { close(receiver->drm); }
    if (receiver->watch >= 0) { close(receiver->watch); }
    if (receiver->socket >= 0) { close(receiver->socket); }
    unlink(receiver->address.sun_path);
    rmdir(receiver->directory);
    free(receiver);
}

void btrcDmaBufRelease(BtrcDmaBufFrame* frame) {
    for (size_t i = 0; i < 4; ++i) {
        if (frame->fd[i] >= 0) { close(frame->fd[i]); frame->fd[i] = -1; }
    }
}

/* A sync file identifies a DMA-BUF and allows the UI to decline a frame
 * that the producer is still writing, without waiting on its GPU. */
static bool completedBuffer(int fd) {
    struct dma_buf_export_sync_file sync = { .flags = DMA_BUF_SYNC_READ, .fd = -1 };
    if (ioctl(fd, DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &sync) < 0) { return false; }
    struct pollfd fence = { sync.fd, POLLIN, 0 };
    bool ready = poll(&fence, 1, 0) == 1 && (fence.revents & POLLIN) && !(fence.revents & POLLERR);
    close(sync.fd);
    return ready;
}

int btrcDmaBufDescriptor(BtrcDmaBufReceiver* receiver) { return receiver->watch; }

static bool completedFrame(const BtrcDmaBufFrame* frame) {
    for (uint32_t i = 0; i < frame->header.planes; ++i) {
        if (!completedBuffer(frame->fd[i])) { return false; }
    }
    return true;
}

/* ---- Explicit sync ---- */

static long long milliseconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/* The first render node whose driver has timeline syncobjs. Any DRM device
 * imports a syncobj another made. */
static int syncDevice(BtrcDmaBufReceiver* receiver) {
    for (int minor = 128; receiver->drm < 0 && minor < 192; ++minor) {
        char path[32];
        snprintf(path, sizeof path, "/dev/dri/renderD%d", minor);
        int fd = open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0) { continue; }
        DrmGetCap cap = { CAP_SYNCOBJ_TIMELINE, 0 };
        if (ioctl(fd, SYNC_GET_CAP, &cap) == 0 && cap.value) { receiver->drm = fd; }
        else { close(fd); }
    }
    return receiver->drm;
}

/* 1 once the point has signaled, 0 before, -1 on an error. The timeout is
 * absolute on CLOCK_MONOTONIC, and 0 only looks. */
static int reached(int drm, uint32_t handle, uint64_t point, int64_t timeout) {
    DrmSyncobjTimelineWait wait = { (uint64_t)(uintptr_t)&handle, (uint64_t)(uintptr_t)&point, timeout, 1, WAIT_FOR_SUBMIT, 0, 0 };
    if (ioctl(drm, SYNC_TIMELINE_WAIT, &wait) == 0) { return 1; }
    return errno == ETIME || errno == EINTR ? 0 : -1;
}

static void unhold(BtrcDmaBufReceiver* receiver) {
    if (receiver->heldEvent >= 0) {
        epoll_ctl(receiver->watch, EPOLL_CTL_DEL, receiver->heldEvent, NULL);
        close(receiver->heldEvent);
        receiver->heldEvent = -1;
    }
    DrmSyncobjDestroy destroy = { receiver->heldSyncobj, 0 };
    if (receiver->heldSyncobj) { ioctl(receiver->drm, SYNC_DESTROY, &destroy); }
    receiver->heldSyncobj = 0;
    receiver->holding = false;
    /* The queue behind the held frame is watched again. */
    struct epoll_event readable = readableEvent();
    epoll_ctl(receiver->watch, EPOLL_CTL_ADD, receiver->socket, &readable);
}

/* Hold a frame until its acquire point signals: the socket's queue waits
 * behind it, and the owner's watch wakes on the point instead. 1 when the
 * point has already signaled, 0 when held, -1 when it cannot be awaited. */
static int await(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame, int syncobj) {
    int drm = syncDevice(receiver);
    DrmSyncobjHandle imported = { 0, 0, syncobj, 0 };
    int status = drm >= 0 && ioctl(drm, SYNC_FD_TO_HANDLE, &imported) == 0 ? 0 : -1;
    close(syncobj);
    if (status < 0) { return -1; }
    uint64_t point = frame->extension.acquirePoint;
    int already = reached(drm, imported.handle, point, 0);
    if (already != 0) {
        DrmSyncobjDestroy destroy = { imported.handle, 0 };
        ioctl(drm, SYNC_DESTROY, &destroy);
        return already;
    }
    int event = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
    DrmSyncobjEventfd notify = { imported.handle, 0, point, event, 0 };
    struct epoll_event readable = readableEvent();
    if (event >= 0 && ioctl(drm, SYNC_EVENTFD, &notify) == 0 &&
        epoll_ctl(receiver->watch, EPOLL_CTL_ADD, event, &readable) == 0) {
        epoll_ctl(receiver->watch, EPOLL_CTL_DEL, receiver->socket, NULL);
        receiver->holding = true;
        receiver->held = *frame;
        receiver->heldSyncobj = imported.handle;
        receiver->heldEvent = event;
        receiver->heldDeadline = milliseconds() + ACQUIRE_MS;
        return 0;
    }
    /* A kernel before 6.6 has no syncobj eventfd: wait here, briefly. */
    if (event >= 0) { close(event); }
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    int64_t deadline = (int64_t)now.tv_sec * 1000000000 + now.tv_nsec + (int64_t)BLOCKING_MS * 1000000;
    int done = reached(drm, imported.handle, point, deadline);
    DrmSyncobjDestroy destroy = { imported.handle, 0 };
    ioctl(drm, SYNC_DESTROY, &destroy);
    return done == 1 ? 1 : -1;
}

/* The held frame once its point has signaled: 1 with it, 0 while it waits,
 * -1 when it was refused. */
static int takeHeld(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame) {
    int state = reached(receiver->drm, receiver->heldSyncobj, receiver->held.extension.acquirePoint, 0);
    if (state == 0 && milliseconds() < receiver->heldDeadline) { return 0; }
    BtrcDmaBufFrame held = receiver->held;
    unhold(receiver);
    if (state != 1 || !completedFrame(&held)) {
        btrcDmaBufRelease(&held);
        return -1;
    }
    *frame = held;
    return 1;
}

/* No frame: every descriptor closed over, the metadata zero. */
static void emptyFrame(BtrcDmaBufFrame* frame) {
    memset(frame, 0, sizeof *frame);
    for (size_t i = 0; i < 4; ++i) { frame->fd[i] = -1; }
}

bool btrcDmaBufReceive(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame) {
    return btrcDmaBufTake(receiver, frame) == 1;
}

int btrcDmaBufTake(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame) {
    emptyFrame(frame);
    if (receiver->holding) { return takeHeld(receiver, frame); }
    union {
        struct cmsghdr align;
        char data[CMSG_SPACE(sizeof(struct ucred)) + CMSG_SPACE(5 * sizeof(int))];
    } ancillary;
    struct iovec payload[2] = { { &frame->header, sizeof frame->header },
                                { &frame->extension, sizeof frame->extension } };
    struct msghdr msg;
    memset(&msg, 0, sizeof msg);
    msg.msg_iov = payload;
    msg.msg_iovlen = 2;
    msg.msg_control = ancillary.data;
    msg.msg_controllen = sizeof ancillary.data;
    ssize_t size = recvmsg(receiver->socket, &msg, MSG_CMSG_CLOEXEC);
    if (size < 0) { return 0; }

    bool authorized = false;
    size_t count = 0;
    int fds[5] = {-1, -1, -1, -1, -1};
    for (struct cmsghdr* c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
        if (c->cmsg_level != SOL_SOCKET) { continue; }
        if (c->cmsg_type == SCM_CREDENTIALS && c->cmsg_len == CMSG_LEN(sizeof(struct ucred))) {
            struct ucred peer;
            memcpy(&peer, CMSG_DATA(c), sizeof peer);
            authorized = peer.pid == receiver->producer && peer.uid == getuid();
        } else if (c->cmsg_type == SCM_RIGHTS) {
            size_t n = (c->cmsg_len - CMSG_LEN(0)) / sizeof(int);
            for (size_t i = 0; i < n; ++i) {
                int fd;
                memcpy(&fd, CMSG_DATA(c) + i * sizeof fd, sizeof fd);
                if (count < 5) { fds[count] = fd; }
                else { close(fd); }
                ++count;
            }
        }
    }

    BtrcDmaBufHeader* h = &frame->header;
    BtrcDmaBufExtension* e = &frame->extension;
    h->width = le32toh(h->width);
    h->height = le32toh(h->height);
    h->fourcc = le32toh(h->fourcc);
    h->modifier = le64toh(h->modifier);
    h->planes = le32toh(h->planes);
    bool first = !memcmp(&h->magic, "BTF1", 4), second = !memcmp(&h->magic, "BTF2", 4);
    if (first) {
        memset(e, 0, sizeof *e);
    } else {
        e->encoding = le32toh(e->encoding);
        e->range = le32toh(e->range);
        e->sync = le32toh(e->sync);
        e->reserved = le32toh(e->reserved);
        e->acquirePoint = le64toh(e->acquirePoint);
    }
    size_t expected = first ? sizeof *h : sizeof *h + sizeof *e;
    bool valid = authorized && (first || second) && (size_t)size == expected
        && !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) && !h->reserved && h->fourcc &&
        h->width && h->width <= 32768 && h->height && h->height <= 32768 &&
        e->encoding <= BTRC_DMABUF_BT2020 && e->range <= BTRC_DMABUF_FULL &&
        e->sync <= BTRC_DMABUF_SYNCOBJ && !e->reserved &&
        h->planes >= 1 && h->planes <= 4 && count == h->planes + e->sync;
    for (size_t i = 0; i < 4; ++i) { frame->fd[i] = valid && i < h->planes ? fds[i] : -1; }
    int syncobj = valid && e->sync ? fds[h->planes] : -1;
    if (!valid) {
        for (size_t i = 0; i < 5; ++i) { if (fds[i] >= 0) { close(fds[i]); } }
        return -1;
    }
    for (size_t i = 0; valid && i < h->planes; ++i) {
        h->plane[i].stride = le32toh(h->plane[i].stride);
        h->plane[i].offset = le32toh(h->plane[i].offset);
        /* Wayland compositors disconnect the entire client on out-of-bounds
         * planes. Inspect metadata before the buffer reaches the display. A
         * linear plane's rows are checked whole: all of the first plane's,
         * and half of them in the chroma plane of a 4:2:0 image. */
        off_t size = lseek(frame->fd[i], 0, SEEK_END);
        bool halved = h->fourcc == NV12 || h->fourcc == P010;
        uint64_t rows = h->modifier ? 1 : i == 0 ? h->height : i == 1 && halved ? (h->height + 1) / 2 : 1;
        uint64_t end = h->plane[i].offset + rows * h->plane[i].stride;
        valid = size > 0 && h->plane[i].stride && end <= (uint64_t)size;
        if (size >= 0) { lseek(frame->fd[i], 0, SEEK_SET); }
    }
    if (valid && syncobj >= 0) {
        int acquired = await(receiver, frame, syncobj);
        syncobj = -1;
        if (acquired == 0) {
            emptyFrame(frame);
            return 0;
        }
        valid = acquired == 1;
    }
    if (syncobj >= 0) { close(syncobj); }
    valid = valid && completedFrame(frame);
    if (!valid) { btrcDmaBufRelease(frame); }
    return valid ? 1 : -1;
}
