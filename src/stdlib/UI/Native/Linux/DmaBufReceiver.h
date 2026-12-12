#ifndef BTRC_DMABUF_RECEIVER_H
#define BTRC_DMABUF_RECEIVER_H
#include <stdint.h>
#include <stdbool.h>

/* One local Unix datagram per image. Row zero is at the top of the image.
 * The first four bytes name the version, and a receiver takes all three.
 *
 * A "BTF1" datagram is the 64-byte little-endian header alone, and SCM_RIGHTS
 * carries one fd per plane in the same order. The image is complete when it
 * is sent: its writes are fenced on the DMA-BUF itself (implicit sync).
 *
 * A "BTF2" datagram is the same header followed by the first 24 bytes of the
 * extension, which name the color encoding and range of a YUV image and may
 * name an acquire point: with BTRC_DMABUF_ACQUIRE in `sync`, SCM_RIGHTS
 * carries one more fd after the planes, a DRM timeline syncobj, and the image
 * is complete once the syncobj reaches `acquirePoint` (explicit sync, as
 * linux-drm-syncobj-v1 producers render). Such a frame may be sent before its
 * rendering is submitted; the receiver holds it until the point signals.
 *
 * A "BTF3" datagram carries the whole 32-byte extension and may also name a
 * release point: with BTRC_DMABUF_RELEASE in `sync`, the last fd is a second
 * timeline syncobj (it may be the same one), and the receiver signals
 * `releasePoint` on it once nothing reads the planes any more: not the view,
 * not a capture, and not the compositor. The point carries the fences of
 * any reads still running on the GPU, so a producer that waits for it may
 * draw into the buffer again. A refused frame is released too.
 *
 * The datagram is the signal: a view that announces frames watches the
 * receiver's descriptor and counts each valid frame once. It reads two ahead
 * at most, so a producer that outruns the consumer fills the socket's queue
 * and its nonblocking sendmsg fails with EAGAIN. */
typedef struct {
    uint32_t magic, width, height, fourcc;
    uint64_t modifier;
    uint32_t planes, reserved;
    struct { uint32_t stride, offset; } plane[4];
} BtrcDmaBufHeader;

/* How a YUV image's samples map to RGB. */
enum BtrcDmaBufEncoding { BTRC_DMABUF_BT709 = 0, BTRC_DMABUF_BT601 = 1, BTRC_DMABUF_BT2020 = 2 };
enum BtrcDmaBufRange { BTRC_DMABUF_LIMITED = 0, BTRC_DMABUF_FULL = 1 };
/* Bits of `sync`: which syncobjs follow the planes, in this order. */
enum { BTRC_DMABUF_ACQUIRE = 1, BTRC_DMABUF_RELEASE = 2 };

/* All zero for a BTF1 frame: BT.709, limited range, implicit sync. BTF2
 * carries all but `releasePoint`. */
typedef struct {
    uint32_t encoding, range, sync, reserved;
    uint64_t acquirePoint, releasePoint;
} BtrcDmaBufExtension;

/* How a delivered frame's acquire point was waited for: it had none, it had
 * signaled on arrival, the receiver's watch woke on the syncobj's eventfd
 * (Linux 6.6 and later), or the receiver blocked for it briefly (earlier
 * kernels). */
enum BtrcDmaBufWait { BTRC_DMABUF_IMPLICIT, BTRC_DMABUF_SIGNALED, BTRC_DMABUF_EVENTFD, BTRC_DMABUF_BLOCKING };

/* A frame's release point, signaled when its last holder lets go. */
typedef struct BtrcDmaBufLease BtrcDmaBufLease;

typedef struct {
    BtrcDmaBufHeader header;
    BtrcDmaBufExtension extension;
    int fd[4];
    enum BtrcDmaBufWait wait;
    /* The frame's own hold on its release point, or NULL. */
    BtrcDmaBufLease* lease;
} BtrcDmaBufFrame;

typedef struct BtrcDmaBufReceiver BtrcDmaBufReceiver;
BtrcDmaBufReceiver* btrcDmaBufListen(int producerPid);
const char* btrcDmaBufAddress(BtrcDmaBufReceiver* receiver);
void btrcDmaBufDisconnect(BtrcDmaBufReceiver* receiver);
bool btrcDmaBufReceive(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame);
/* As btrcDmaBufReceive, telling an empty queue from a refused datagram:
 * 1 with a frame, 0 when none is ready (nothing waits, or the next frame
 * waits on its acquire point), -1 when one waited and was refused. */
int btrcDmaBufTake(BtrcDmaBufReceiver* receiver, BtrcDmaBufFrame* frame);
/* Readable when a datagram waits or a held frame's acquire point signals.
 * The receiver keeps it. */
int btrcDmaBufDescriptor(BtrcDmaBufReceiver* receiver);
/* Closes the frame's descriptors and lets go of its release point. */
void btrcDmaBufRelease(BtrcDmaBufFrame* frame);
/* Another hold on the frame's release point, for whatever reads its planes
 * after the frame itself is released: NULL when the frame names none. */
BtrcDmaBufLease* btrcDmaBufHold(const BtrcDmaBufFrame* frame);
/* Ends one hold. The last signals the release point. */
void btrcDmaBufLetGo(BtrcDmaBufLease* lease);

/* What the process's receivers have done, for telemetry. Application
 * thread, as every receiver call. */
typedef struct {
    /* Delivered frames by how their acquire point was waited for, and frames
     * refused because it never signaled or could not be awaited. */
    uint64_t implicit, signaled, eventfd, blocking, unacquired;
    /* Release points signaled, and of those, how many behind fences of
     * reads still running when the last holder let go. */
    uint64_t released, fenced;
    enum BtrcDmaBufWait lastWait;
    /* Whether a render node is open for syncobjs: only while a stream uses
     * them or a release point is held. */
    bool syncDeviceOpen;
} BtrcDmaBufStatistics;
void btrcDmaBufStatistics(BtrcDmaBufStatistics* statistics);
#endif
