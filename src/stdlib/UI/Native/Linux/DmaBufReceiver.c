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
#include <linux/sync_file.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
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
static_assert(sizeof(BtrcDmaBufExtension) == 32, "DMA-BUF extension size");
#else
_Static_assert(sizeof(BtrcDmaBufHeader) == 64, "DMA-BUF header size");
_Static_assert(sizeof(BtrcDmaBufExtension) == 32, "DMA-BUF extension size");
#endif

/* The DRM syncobj interface of include/uapi/drm/drm.h, declared here so the
 * receiver builds against kernel headers older than the eventfd ioctl (6.6). */
typedef struct { uint64_t capability, value; } DrmGetCap;
typedef struct { uint32_t handle, flags; } DrmSyncobjCreate;
typedef struct { uint32_t handle, flags; int32_t fd; uint32_t pad; } DrmSyncobjHandle;
typedef struct { uint32_t handle, pad; } DrmSyncobjDestroy;
typedef struct { uint32_t source, target; uint64_t sourcePoint, targetPoint; uint32_t flags, pad; } DrmSyncobjTransfer;
typedef struct { uint64_t handles, points; int64_t timeout; uint32_t count, flags, first, pad; } DrmSyncobjTimelineWait;
typedef struct { uint64_t handles, points; uint32_t count, flags; } DrmSyncobjTimelineArray;
typedef struct { uint32_t handle, flags; uint64_t point; int32_t fd; uint32_t pad; } DrmSyncobjEventfd;
#define SYNC_GET_CAP _IOWR('d', 0x0C, DrmGetCap)
#define SYNC_CREATE _IOWR('d', 0xBF, DrmSyncobjCreate)
#define SYNC_DESTROY _IOWR('d', 0xC0, DrmSyncobjDestroy)
#define SYNC_FD_TO_HANDLE _IOWR('d', 0xC2, DrmSyncobjHandle)
#define SYNC_TIMELINE_WAIT _IOWR('d', 0xCA, DrmSyncobjTimelineWait)
#define SYNC_TRANSFER _IOWR('d', 0xCC, DrmSyncobjTransfer)
#define SYNC_TIMELINE_SIGNAL _IOWR('d', 0xCD, DrmSyncobjTimelineArray)
#define SYNC_EVENTFD _IOWR('d', 0xCF, DrmSyncobjEventfd)
enum {
    CAP_SYNCOBJ_TIMELINE = 0x14, WAIT_FOR_SUBMIT = 1 << 1, IMPORT_SYNC_FILE = 1 << 0,
    NV12 = 0x3231564E, P010 = 0x30313050,
    /* How long a held frame's acquire point may take before the frame is
     * refused, and how long a kernel without the syncobj eventfd blocks. */
    ACQUIRE_MS = 5000, BLOCKING_MS = 250,
    /* Planes, then an acquire and a release syncobj. */
    DESCRIPTOR_LIMIT = 6
};

/* ---- The render node syncobjs live on ----
 *
 * One for the process, open only while it has users: a receiver whose
 * stream sends syncobjs, and each release point not yet signaled. Any DRM
 * device imports a syncobj another made. */
static struct {
    int fd;
    unsigned users;
} syncDevice = { -1, 0 };

static BtrcDmaBufStatistics statistics;

static void useSyncDevice(void) {
    syncDevice.users++;
    for (int minor = 128; syncDevice.fd < 0 && minor < 192; ++minor) {
        char path[32];
        snprintf(path, sizeof path, "/dev/dri/renderD%d", minor);
        int fd = open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0) { continue; }
        DrmGetCap cap = { CAP_SYNCOBJ_TIMELINE, 0 };
        if (ioctl(fd, SYNC_GET_CAP, &cap) == 0 && cap.value) { syncDevice.fd = fd; }
        else { close(fd); }
    }
}

static void stopUsingSyncDevice(void) {
    if (syncDevice.users > 0 && --syncDevice.users == 0 && syncDevice.fd >= 0) {
        close(syncDevice.fd);
        syncDevice.fd = -1;
    }
}

static void destroySyncobj(uint32_t handle) {
    DrmSyncobjDestroy destroy = { handle, 0 };
    if (handle && syncDevice.fd >= 0) { ioctl(syncDevice.fd, SYNC_DESTROY, &destroy); }
}

/* Initializers name every member, so the file stays warning-free as C++. */
static struct epoll_event readableEvent(void) {
    struct epoll_event event;
    memset(&event, 0, sizeof event);
    event.events = EPOLLIN;
    return event;
}

/* No frame: every descriptor closed over, the metadata zero. */
static void emptyFrame(BtrcDmaBufFrame* frame) {
    memset(frame, 0, sizeof *frame);
    for (size_t i = 0; i < 4; ++i) { frame->fd[i] = -1; }
}

struct BtrcDmaBufReceiver {
    /* The socket, and the set the owner watches: the socket, or while a
     * frame is held, the eventfd its acquire point signals. */
    int socket, watch;
    /* The stream sends syncobjs: the receiver uses the sync device until a
     * frame arrives without one, or the stream ends. */
    bool explicitStream;
    pid_t producer;
    bool holding;
    BtrcDmaBufFrame held;
    uint32_t heldSyncobj;
    int heldEvent;
    long long heldDeadline;
    char directory[sizeof("/tmp/btrc-frame-XXXXXX")];
    struct sockaddr_un address;
};

BtrcDmaBufReceiver* btrcDmaBufListen(int producerPid) {
    if (producerPid <= 0) { return NULL; }
    BtrcDmaBufReceiver* receiver = (BtrcDmaBufReceiver*)calloc(1, sizeof *receiver);
    if (!receiver) { return NULL; }
    receiver->producer = producerPid;
    receiver->socket = receiver->watch = receiver->heldEvent = -1;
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

/* The stream's syncobjs stop or start. */
static void streamSyncobjs(BtrcDmaBufReceiver* receiver, bool sending) {
    if (sending == receiver->explicitStream) { return; }
    receiver->explicitStream = sending;
    if (sending) { useSyncDevice(); }
    else { stopUsingSyncDevice(); }
}

void btrcDmaBufDisconnect(BtrcDmaBufReceiver* receiver) {
    if (!receiver) { return; }
    if (receiver->holding) {
        BtrcDmaBufFrame held = receiver->held;
        unhold(receiver);
        btrcDmaBufRelease(&held);
    }
    streamSyncobjs(receiver, false);
    if (receiver->watch >= 0) { close(receiver->watch); }
    if (receiver->socket >= 0) { close(receiver->socket); }
    unlink(receiver->address.sun_path);
    rmdir(receiver->directory);
    free(receiver);
}

/* ---- Release points ---- */

struct BtrcDmaBufLease {
    unsigned holders;
    /* The release syncobj on the sync device, and the point to signal. */
    uint32_t handle;
    uint64_t point;
    /* One descriptor of each DMA-BUF the planes live in, for the fences of
     * reads still running when the last holder lets go. */
    int buffers[4];
    unsigned bufferCount;
};

static void signalAndEnd(BtrcDmaBufLease* lease);

/* A frame's lease on `handle`, holding a use of the sync device. Takes the
 * handle; NULL when out of memory, with the point signaled at once. */
static BtrcDmaBufLease* lease(const BtrcDmaBufFrame* frame, uint32_t handle) {
    BtrcDmaBufLease* made = (BtrcDmaBufLease*)calloc(1, sizeof *made);
    useSyncDevice();
    if (made) {
        made->holders = 1;
        made->handle = handle;
        made->point = frame->extension.releasePoint;
        ino_t seen[4];
        for (uint32_t i = 0; i < frame->header.planes; ++i) {
            struct stat info;
            if (fstat(frame->fd[i], &info) != 0) { continue; }
            bool repeated = false;
            for (unsigned j = 0; j < made->bufferCount; ++j) { repeated = repeated || seen[j] == info.st_ino; }
            int copy = repeated ? -1 : fcntl(frame->fd[i], F_DUPFD_CLOEXEC, 0);
            if (copy >= 0) { seen[made->bufferCount] = info.st_ino; made->buffers[made->bufferCount++] = copy; }
        }
        return made;
    }
    BtrcDmaBufLease bare = { 0, handle, frame->extension.releasePoint, { -1, -1, -1, -1 }, 0 };
    signalAndEnd(&bare);
    return NULL;
}

/* One sync file for every access, read or write, still running on the
 * lease's buffers; -1 when none can be had. */
static int outstanding(const BtrcDmaBufLease* lease) {
    int fence = -1;
    for (unsigned i = 0; i < lease->bufferCount; ++i) {
        struct dma_buf_export_sync_file exported = { DMA_BUF_SYNC_WRITE, -1 };
        if (ioctl(lease->buffers[i], DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &exported) < 0) {
            if (fence >= 0) { close(fence); }
            return -1;
        }
        if (fence < 0) { fence = exported.fd; continue; }
        struct sync_merge_data merged = { "btrc release", exported.fd, -1, 0, 0 };
        int status = ioctl(fence, SYNC_IOC_MERGE, &merged);
        close(exported.fd);
        close(fence);
        if (status < 0) { return -1; }
        fence = merged.fence;
    }
    return fence;
}

/* Signal the point behind the reads that are still running, or at once when
 * none are. True when it is signaled, or will be. */
static bool signalRelease(const BtrcDmaBufLease* lease) {
    int drm = syncDevice.fd;
    if (drm < 0) { return false; }
    int fence = outstanding(lease);
    struct pollfd done = { fence, POLLIN, 0 };
    if (fence >= 0 && poll(&done, 1, 0) == 0) {
        DrmSyncobjCreate temporary = { 0, 0 };
        bool fenced = ioctl(drm, SYNC_CREATE, &temporary) == 0;
        DrmSyncobjHandle imported = { temporary.handle, IMPORT_SYNC_FILE, fence, 0 };
        DrmSyncobjTransfer transfer = { temporary.handle, lease->handle, 0, lease->point, 0, 0 };
        fenced = fenced && ioctl(drm, SYNC_FD_TO_HANDLE, &imported) == 0 && ioctl(drm, SYNC_TRANSFER, &transfer) == 0;
        if (temporary.handle) { destroySyncobj(temporary.handle); }
        close(fence);
        if (fenced) { statistics.fenced++; return true; }
    } else if (fence >= 0) {
        close(fence);
    }
    /* Nothing is reading, or the fences cannot be had: the CPU signals. */
    uint32_t handle = lease->handle;
    uint64_t point = lease->point;
    DrmSyncobjTimelineArray signal = { (uint64_t)(uintptr_t)&handle, (uint64_t)(uintptr_t)&point, 1, 0 };
    return ioctl(drm, SYNC_TIMELINE_SIGNAL, &signal) == 0;
}

BtrcDmaBufLease* btrcDmaBufHold(const BtrcDmaBufFrame* frame) {
    if (frame->lease) { frame->lease->holders++; }
    return frame->lease;
}

/* The last holder has let go: signal, and give back what the lease holds. */
static void signalAndEnd(BtrcDmaBufLease* lease) {
    if (signalRelease(lease)) { statistics.released++; }
    destroySyncobj(lease->handle);
    for (unsigned i = 0; i < lease->bufferCount; ++i) { close(lease->buffers[i]); }
    stopUsingSyncDevice();
}

void btrcDmaBufLetGo(BtrcDmaBufLease* lease) {
    if (!lease || --lease->holders > 0) { return; }
    signalAndEnd(lease);
    free(lease);
}

void btrcDmaBufRelease(BtrcDmaBufFrame* frame) {
    for (size_t i = 0; i < 4; ++i) {
        if (frame->fd[i] >= 0) { close(frame->fd[i]); frame->fd[i] = -1; }
    }
    BtrcDmaBufLease* held = frame->lease;
    frame->lease = NULL;
    btrcDmaBufLetGo(held);
}

/* A sync file identifies a DMA-BUF and allows the UI to decline a frame
 * that the producer is still writing, without waiting on its GPU. */
static bool completedBuffer(int fd) {
    struct dma_buf_export_sync_file sync = { DMA_BUF_SYNC_READ, -1 };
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

void btrcDmaBufStatistics(BtrcDmaBufStatistics* out) {
    *out = statistics;
    out->syncDeviceOpen = syncDevice.fd >= 0;
}

/* ---- Acquire points ---- */

static long long milliseconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/* The syncobj `fd` names, on the sync device: 0 when it is none. Takes fd. */
static uint32_t importSyncobj(int fd) {
    DrmSyncobjHandle imported = { 0, 0, fd, 0 };
    bool done = syncDevice.fd >= 0 && ioctl(syncDevice.fd, SYNC_FD_TO_HANDLE, &imported) == 0;
    close(fd);
    return done ? imported.handle : 0;
}

/* 1 once the point has signaled, 0 before, -1 on an error. The timeout is
 * absolute on CLOCK_MONOTONIC, and 0 only looks. */
static int reached(uint32_t handle, uint64_t point, int64_t timeout) {
    DrmSyncobjTimelineWait wait = { (uint64_t)(uintptr_t)&handle, (uint64_t)(uintptr_t)&point, timeout, 1, WAIT_FOR_SUBMIT, 0, 0 };
    if (ioctl(syncDevice.fd, SYNC_TIMELINE_WAIT, &wait) == 0) { return 1; }
    return errno == ETIME || errno == EINTR ? 0 : -1;
}

static void unhold(BtrcDmaBufReceiver* receiver) {
    if (receiver->heldEvent >= 0) {
        epoll_ctl(receiver->watch, EPOLL_CTL_DEL, receiver->heldEvent, NULL);
        close(receiver->heldEvent);
        receiver->heldEvent = -1;
    }
    destroySyncobj(receiver->heldSyncobj);
    receiver->heldSyncobj = 0;
    receiver->holding = false;
    /* The queue behind the held frame is watched again. */
    struct epoll_event readable = readableEvent();
    epoll_ctl(receiver->watch, EPOLL_CTL_ADD, receiver->socket, &readable);
}

/* Hold a frame until its acquire point signals: the socket's queue waits
 * behind it, and the owner's watch wakes on the point instead. 1 when the
 * point has signaled, 0 when held, -1 when it cannot be awaited. */
static int await(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame, uint32_t handle) {
    uint64_t point = frame->extension.acquirePoint;
    int already = reached(handle, point, 0);
    if (already != 0) {
        destroySyncobj(handle);
        frame->wait = BTRC_DMABUF_SIGNALED;
        return already;
    }
    int event = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
    DrmSyncobjEventfd notify = { handle, 0, point, event, 0 };
    struct epoll_event readable = readableEvent();
    if (event >= 0 && ioctl(syncDevice.fd, SYNC_EVENTFD, &notify) == 0 &&
        epoll_ctl(receiver->watch, EPOLL_CTL_ADD, event, &readable) == 0) {
        epoll_ctl(receiver->watch, EPOLL_CTL_DEL, receiver->socket, NULL);
        frame->wait = BTRC_DMABUF_EVENTFD;
        receiver->holding = true;
        receiver->held = *frame;
        receiver->heldSyncobj = handle;
        receiver->heldEvent = event;
        receiver->heldDeadline = milliseconds() + ACQUIRE_MS;
        return 0;
    }
    /* A kernel before 6.6 has no syncobj eventfd: wait here, briefly. */
    if (event >= 0) { close(event); }
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    int64_t deadline = (int64_t)now.tv_sec * 1000000000 + now.tv_nsec + (int64_t)BLOCKING_MS * 1000000;
    int done = reached(handle, point, deadline);
    destroySyncobj(handle);
    frame->wait = BTRC_DMABUF_BLOCKING;
    return done == 1 ? 1 : -1;
}

/* Count a frame on its way out: 1 delivered, or refused and released. */
static int deliver(BtrcDmaBufFrame* frame, bool valid, bool acquired) {
    if (valid && acquired) { valid = completedFrame(frame); }
    if (!valid) {
        if (!acquired) { statistics.unacquired++; }
        btrcDmaBufRelease(frame);
        return -1;
    }
    switch (frame->wait) {
    case BTRC_DMABUF_IMPLICIT: statistics.implicit++; break;
    case BTRC_DMABUF_SIGNALED: statistics.signaled++; break;
    case BTRC_DMABUF_EVENTFD: statistics.eventfd++; break;
    case BTRC_DMABUF_BLOCKING: statistics.blocking++; break;
    }
    statistics.lastWait = frame->wait;
    return 1;
}

/* The held frame once its point has signaled: 1 with it, 0 while it waits,
 * -1 when it was refused. */
static int takeHeld(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame) {
    int state = reached(receiver->heldSyncobj, receiver->held.extension.acquirePoint, 0);
    if (state == 0 && milliseconds() < receiver->heldDeadline) { return 0; }
    *frame = receiver->held;
    unhold(receiver);
    return deliver(frame, true, state == 1);
}

bool btrcDmaBufReceive(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame) {
    return btrcDmaBufTake(receiver, frame) == 1;
}

/* What a version's datagram holds after the header, and the `sync` bits it
 * may set. */
static bool version(const BtrcDmaBufHeader* header, size_t* extension, uint32_t* syncBits) {
    if (!memcmp(&header->magic, "BTF1", 4)) { *extension = 0; *syncBits = 0; return true; }
    if (!memcmp(&header->magic, "BTF2", 4)) { *extension = offsetof(BtrcDmaBufExtension, releasePoint); *syncBits = BTRC_DMABUF_ACQUIRE; return true; }
    if (!memcmp(&header->magic, "BTF3", 4)) { *extension = sizeof(BtrcDmaBufExtension); *syncBits = BTRC_DMABUF_ACQUIRE | BTRC_DMABUF_RELEASE; return true; }
    return false;
}

int btrcDmaBufTake(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame) {
    emptyFrame(frame);
    if (receiver->holding) { return takeHeld(receiver, frame); }
    union {
        struct cmsghdr align;
        char data[CMSG_SPACE(sizeof(struct ucred)) + CMSG_SPACE(DESCRIPTOR_LIMIT * sizeof(int))];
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
    int fds[DESCRIPTOR_LIMIT] = {-1, -1, -1, -1, -1, -1};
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
                if (count < DESCRIPTOR_LIMIT) { fds[count] = fd; }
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
    size_t extended = 0;
    uint32_t syncBits = 0;
    bool known = version(h, &extended, &syncBits);
    /* What a shorter version does not carry is zero. */
    memset((char*)e + extended, 0, sizeof *e - extended);
    e->encoding = le32toh(e->encoding);
    e->range = le32toh(e->range);
    e->sync = le32toh(e->sync);
    e->reserved = le32toh(e->reserved);
    e->acquirePoint = le64toh(e->acquirePoint);
    e->releasePoint = le64toh(e->releasePoint);
    bool acquires = e->sync & BTRC_DMABUF_ACQUIRE, releases = e->sync & BTRC_DMABUF_RELEASE;
    size_t syncobjs = (size_t)acquires + (size_t)releases;
    bool valid = authorized && known && (size_t)size == sizeof *h + extended
        && !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) && !h->reserved && h->fourcc &&
        h->width && h->width <= 32768 && h->height && h->height <= 32768 &&
        e->encoding <= BTRC_DMABUF_BT2020 && e->range <= BTRC_DMABUF_FULL &&
        !(e->sync & ~syncBits) && !e->reserved && releases == (e->releasePoint != 0) &&
        h->planes >= 1 && h->planes <= 4 && count == h->planes + syncobjs;
    if (!valid) {
        for (size_t i = 0; i < DESCRIPTOR_LIMIT; ++i) { if (fds[i] >= 0) { close(fds[i]); } }
        return -1;
    }
    for (size_t i = 0; i < 4; ++i) { frame->fd[i] = i < h->planes ? fds[i] : -1; }
    int acquireFd = acquires ? fds[h->planes] : -1;
    int releaseFd = releases ? fds[h->planes + (size_t)acquires] : -1;

    if (syncobjs) { useSyncDevice(); }
    uint32_t acquire = acquires ? importSyncobj(acquireFd) : 0;
    uint32_t release = releases ? importSyncobj(releaseFd) : 0;
    /* Released whatever becomes of the frame. */
    if (release) { frame->lease = lease(frame, release); }
    valid = acquires == (acquire != 0) && releases == (release != 0);
    /* A stream whose syncobjs import uses the sync device until it stops
     * sending them or ends; the device is not opened for anything else. */
    streamSyncobjs(receiver, acquire || release);
    if (syncobjs) { stopUsingSyncDevice(); }

    for (size_t i = 0; valid && i < h->planes; ++i) {
        h->plane[i].stride = le32toh(h->plane[i].stride);
        h->plane[i].offset = le32toh(h->plane[i].offset);
        /* Wayland compositors disconnect the entire client on out-of-bounds
         * planes. Inspect metadata before the buffer reaches the display. A
         * linear plane's rows are checked whole: all of the first plane's,
         * and half of them in the chroma plane of a 4:2:0 image. */
        off_t length = lseek(frame->fd[i], 0, SEEK_END);
        bool halved = h->fourcc == NV12 || h->fourcc == P010;
        uint64_t rows = h->modifier ? 1 : i == 0 ? h->height : i == 1 && halved ? (h->height + 1) / 2 : 1;
        uint64_t end = h->plane[i].offset + rows * h->plane[i].stride;
        valid = length > 0 && h->plane[i].stride && end <= (uint64_t)length;
        if (length >= 0) { lseek(frame->fd[i], 0, SEEK_SET); }
    }
    if (!valid) {
        destroySyncobj(acquire);
        return deliver(frame, false, true);
    }
    if (!acquire) { return deliver(frame, true, true); }
    int acquired = await(receiver, frame, acquire);
    if (acquired == 0) {
        emptyFrame(frame);
        return 0;
    }
    return deliver(frame, true, acquired == 1);
}
