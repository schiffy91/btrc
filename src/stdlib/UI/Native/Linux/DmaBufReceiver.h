#ifndef BTRC_DMABUF_RECEIVER_H
#define BTRC_DMABUF_RECEIVER_H
#include <stdint.h>
#include <stdbool.h>

/* One local Unix datagram per image. Row zero is at the top of the image.
 *
 * A "BTF1" datagram is the 64-byte little-endian header alone, and SCM_RIGHTS
 * carries one fd per plane in the same order. The image is complete when it
 * is sent: its writes are fenced on the DMA-BUF itself (implicit sync).
 *
 * A "BTF2" datagram is the same header followed by the 24-byte extension,
 * which names the color encoding and range of a YUV image and may name an
 * acquire point: with `sync` set, SCM_RIGHTS carries one more fd after the
 * planes, a DRM timeline syncobj, and the image is complete once the syncobj
 * reaches `acquirePoint` (explicit sync, as linux-drm-syncobj-v1 producers
 * render). Such a frame may be sent before its rendering is submitted; the
 * receiver holds it until the point signals.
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
/* `sync` of a frame whose last fd is a DRM syncobj. */
enum { BTRC_DMABUF_SYNCOBJ = 1 };

/* All zero for a BTF1 frame: BT.709, limited range, implicit sync. */
typedef struct {
    uint32_t encoding, range, sync, reserved;
    uint64_t acquirePoint;
} BtrcDmaBufExtension;

typedef struct {
    BtrcDmaBufHeader header;
    BtrcDmaBufExtension extension;
    int fd[4];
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
void btrcDmaBufRelease(BtrcDmaBufFrame* frame);
#endif
