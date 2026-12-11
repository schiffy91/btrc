#ifndef BTRC_SYSTEM_IPC_SHM_RING_H
#define BTRC_SYSTEM_IPC_SHM_RING_H

/* This header includes nothing, so that it reads the same for every target
 * without that target's C library at hand. */

/* One endpoint of a shared-memory ring: the mapping, the role this process
 * took in it, and the buffer the last message read was copied into. */
typedef struct BtrcShmRing BtrcShmRing;

/* Why the last create, open or remove on this thread failed. */
enum {
	BTRC_SHM_RING_ERROR_NONE = 0,
	BTRC_SHM_RING_ERROR_NAME = 1,          /* the name is not one every system takes */
	BTRC_SHM_RING_ERROR_CAPACITY = 2,      /* the capacity is out of range */
	BTRC_SHM_RING_ERROR_EXISTS = 3,        /* create: a region of that name exists */
	BTRC_SHM_RING_ERROR_ABSENT = 4,        /* open: no initialised region of that name */
	BTRC_SHM_RING_ERROR_UNSUPPORTED = 5,   /* this system has no such kind of region */
	BTRC_SHM_RING_ERROR_SYSTEM = 6,        /* the system refused; see btrcShmRingSystemError */
	BTRC_SHM_RING_ERROR_FORMAT = 7,        /* the region does not hold a ring of this version */
	BTRC_SHM_RING_ERROR_ROLE_TAKEN = 8,    /* a live process already holds that role */
	BTRC_SHM_RING_ERROR_MEMORY = 9         /* out of memory */
};

/* What a blocking read or write came back with. Negative values are faults. */
enum {
	BTRC_SHM_RING_OK = 0,
	BTRC_SHM_RING_TIMEOUT = 1,
	BTRC_SHM_RING_PEER_CLOSED = 2,
	BTRC_SHM_RING_PEER_GONE = 3,
	BTRC_SHM_RING_FAULT_CORRUPT = -1,
	BTRC_SHM_RING_FAULT_CANNOT_BLOCK = -2,
	BTRC_SHM_RING_FAULT_MEMORY = -3,
	BTRC_SHM_RING_FAULT_ABANDONED = -4,
	BTRC_SHM_RING_FAULT_TOO_LARGE = -5,
	BTRC_SHM_RING_FAULT_ROLE = -6
};

/* The other side of the ring, as this endpoint sees it. */
enum {
	BTRC_SHM_PEER_NEVER_ATTACHED = 0,
	BTRC_SHM_PEER_ALIVE = 1,
	BTRC_SHM_PEER_CLOSED = 2,
	BTRC_SHM_PEER_GONE = 3
};

/* Bits of btrcShmRingCapabilities. */
enum {
	BTRC_SHM_RING_CAN_NAME = 1,            /* regions can be created and opened by name */
	BTRC_SHM_RING_CAN_CROSS_PROCESS = 2,   /* another process can attach */
	BTRC_SHM_RING_CAN_DESCRIPTOR = 4,      /* regions can be created unnamed and opened by descriptor */
	BTRC_SHM_RING_CAN_BLOCK = 8,           /* the calling thread may wait */
	BTRC_SHM_RING_CAN_DETECT_CRASH = 16,   /* a peer that died without closing is told apart */
	BTRC_SHM_RING_CAN_PERSIST = 32,        /* a named region outlives its endpoints until removed */
	BTRC_SHM_RING_CAN_KERNEL_WAIT = 64     /* waiters are woken by the system, not by polling */
};

int btrcShmRingCapabilities(void);
int btrcShmRingLastError(void);
int btrcShmRingSystemError(void);

BtrcShmRing *btrcShmRingCreate(const char *name, int capacityBytes, int multiProducer, int consumer);
BtrcShmRing *btrcShmRingOpen(const char *name, int consumer);
BtrcShmRing *btrcShmRingCreateAnonymous(int capacityBytes, int multiProducer, int consumer);
BtrcShmRing *btrcShmRingOpenDescriptor(int descriptor, int consumer);
int btrcShmRingRemove(const char *name);
void btrcShmRingClose(BtrcShmRing *ring);

int btrcShmRingDescriptor(const BtrcShmRing *ring);
int btrcShmRingCapacity(const BtrcShmRing *ring);
int btrcShmRingMaxMessage(const BtrcShmRing *ring);
int btrcShmRingIsMultiProducer(const BtrcShmRing *ring);
int btrcShmRingIsConsumer(const BtrcShmRing *ring);
int btrcShmRingPendingBytes(const BtrcShmRing *ring);
int btrcShmRingPeerState(BtrcShmRing *ring);

/* 1 when the message was written, 0 when the ring has no room for it, or a
 * negative fault. */
int btrcShmRingTryWrite(BtrcShmRing *ring, const char *data, int length);
/* A status. A negative timeout waits without limit. */
int btrcShmRingWrite(BtrcShmRing *ring, const char *data, int length, int timeoutMilliseconds);
/* 1 when a message was taken, 0 when none is ready, or a negative fault. */
int btrcShmRingTryRead(BtrcShmRing *ring);
/* A status. The message is read with the two functions below. */
int btrcShmRingRead(BtrcShmRing *ring, int timeoutMilliseconds);
/* The message the last successful read took, valid until the next read. */
const void *btrcShmRingMessage(BtrcShmRing *ring);
int btrcShmRingMessageLength(BtrcShmRing *ring);

/* Fault injection: claims room for a payload and stops where a producer that
 * died mid-write would, before (headerWritten 0) or after it stored the
 * record header. 1 when the claim was made, 0 when the ring has no room. */
int btrcShmRingAbandonClaim(BtrcShmRing *ring, int payloadBytes, int headerWritten);

#endif
