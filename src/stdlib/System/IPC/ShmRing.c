/* The ring itself: layout, claim, commit, read and recovery, in C11 atomics
 * only. Everything a system does differently is behind ShmRingPlatform.h.
 *
 * Layout of the region, in the byte order of the machine:
 *
 *   0     header (4096 bytes, see ShmRingHeader)
 *   4096  data, `capacity` bytes, a power of two
 *
 * Positions are byte counts since the ring was created and never wrap; a
 * position's place in the data is `position & (capacity - 1)`. The data is a
 * run of records, each starting on an 8-byte boundary with one 64-bit word:
 *
 *   0                              free space; all of it is kept zeroed
 *   pid << 32 | -(length)          claimed by process `pid`, not yet committed
 *   1 << 32 | length               a committed message
 *   2 << 32 | length               padding, skipped by the consumer
 *
 * `length` counts the header word and, for a message, the payload; the next
 * record starts at the next multiple of 8. A record never crosses the end of
 * the data: a producer that would cross it claims the rest as padding and
 * puts its record at the start.
 *
 * A producer announces the position it is about to claim in its slot, moves
 * `writePosition` past the record (one store with a single producer, one
 * compare-and-swap when several share the ring), stores the claimed header,
 * copies the payload and commits by storing the message header. The consumer
 * reads the header at `readPosition`. When it finds free space there although
 * `writePosition` is ahead, or a claim that is not committed, the producer is
 * either in the middle of those steps or dead: it is alive while a slot of a
 * running process announces a position at or before that place, or holds the
 * pid in the claimed header. Otherwise the consumer turns the dead producer's
 * space into padding and reads on. This is the scheme of Aeron's many-to-one
 * ring buffer, with the owner recorded so that recovery waits for a death
 * instead of a timeout. */

#include "ShmRing.h"
#include "ShmRingPlatform.h"

#include <limits.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define RING_MAGIC UINT64_C(0x3147524D48535442) /* "BTSHMRG1" */
#define RING_VERSION 1u
#define RING_HEADER_BYTES 4096u
#define RING_PRODUCER_SLOTS 64u
#define RING_MINIMUM_CAPACITY 64u
#define RING_MAXIMUM_CAPACITY (UINT32_C(1) << 30)
#define RING_WORD 8u
#define RING_NO_CLAIM UINT64_MAX
#define RING_SLICE_MILLISECONDS 50

#define RECORD_MESSAGE UINT64_C(1)
#define RECORD_PADDING UINT64_C(2)

#define SLOT_FREE 0u
#define SLOT_ATTACHED 1u
#define SLOT_CLOSED 2u
#define SLOT_GONE 3u
#define SLOT_ATTACHING 4u

/* One endpoint's place in the header. `state` is a SLOT_* value in the high
 * half and the process id in the low half. `token` tells that process from a
 * later one with the same id. `claim` is the position a producer is claiming,
 * or RING_NO_CLAIM. */
typedef struct ShmRingSlot {
	_Atomic uint64_t state;
	_Atomic uint64_t token;
	_Atomic uint64_t claim;
	uint64_t reserved;
} ShmRingSlot;

typedef struct ShmRingHeader {
	_Atomic uint64_t magic; /* stored last by the creator: the region is ready */
	uint32_t version;
	uint32_t headerBytes;
	uint32_t capacity;
	uint32_t multiProducer;
	uint32_t maxMessage;
	uint32_t producerSlots;
	uint8_t pad0[32];
	_Atomic uint64_t writePosition; /* 64: where the next claim starts */
	uint8_t pad1[56];
	_Atomic uint64_t readPosition; /* 128: where the consumer reads next */
	uint8_t pad2[56];
	_Atomic uint32_t dataSequence; /* 192: bumped on every commit; consumers wait on it */
	_Atomic uint32_t dataWaiters;
	_Atomic uint32_t spaceSequence; /* 200: bumped when space is freed; producers wait on it */
	_Atomic uint32_t spaceWaiters;
	uint8_t pad3[48];
	ShmRingSlot consumer; /* 256 */
	uint8_t pad4[32];
	ShmRingSlot producers[RING_PRODUCER_SLOTS]; /* 320 */
} ShmRingHeader;

_Static_assert(sizeof(_Atomic uint64_t) == 8 && _Alignof(_Atomic uint64_t) == 8, "64-bit atomics must be plain words");
_Static_assert(sizeof(_Atomic uint32_t) == 4, "32-bit atomics must be plain words");
_Static_assert(ATOMIC_LLONG_LOCK_FREE == 2 && ATOMIC_INT_LOCK_FREE == 2, "the ring needs lock-free atomics");
_Static_assert(sizeof(ShmRingSlot) == 32, "slot layout");
_Static_assert(offsetof(ShmRingHeader, writePosition) == 64, "header layout");
_Static_assert(offsetof(ShmRingHeader, readPosition) == 128, "header layout");
_Static_assert(offsetof(ShmRingHeader, dataSequence) == 192, "header layout");
_Static_assert(offsetof(ShmRingHeader, consumer) == 256, "header layout");
_Static_assert(offsetof(ShmRingHeader, producers) == 320, "header layout");
_Static_assert(sizeof(ShmRingHeader) <= RING_HEADER_BYTES, "header layout");

struct BtrcShmRing {
	BtrcShmMapping mapping;
	ShmRingHeader *header;
	_Atomic uint64_t *words; /* the data, one element per 8 bytes */
	ShmRingSlot *slot;       /* this endpoint's slot */
	uint32_t capacity;
	uint32_t mask;
	uint32_t maxMessage;
	uint32_t processId;
	int consumer;
	int multiProducer;
	int abandoned;
	uint64_t cachedRead; /* producer: the last read position it saw */
	uint64_t readLocal;  /* consumer: its own position */
	char *message;
	size_t messageCapacity;
	int messageLength;
};

static _Thread_local int ringLastError;
static _Thread_local int ringLastSystemError;

static BtrcShmRing *ringFail(int error, int systemError) {
	ringLastError = error;
	ringLastSystemError = systemError;
	return NULL;
}

int btrcShmRingLastError(void) { return ringLastError; }
int btrcShmRingSystemError(void) { return ringLastSystemError; }
int btrcShmRingCapabilities(void) { return btrcShmPlatformCapabilities(); }

static uint64_t slotState(uint32_t kind, uint32_t processId) { return ((uint64_t)kind << 32) | processId; }
static uint32_t slotKind(uint64_t state) { return (uint32_t)(state >> 32); }
static uint32_t slotProcess(uint64_t state) { return (uint32_t)state; }

/* Whether the endpoint in a slot is attached and its process still runs. A
 * slot whose process is dead is marked gone on the way. */
static int slotLive(ShmRingSlot *slot) {
	uint64_t state = atomic_load(&slot->state);
	uint32_t kind = slotKind(state);
	if (kind != SLOT_ATTACHED && kind != SLOT_ATTACHING) { return 0; }
	uint64_t token = btrcShmPlatformProcessToken(slotProcess(state));
	if (token != 0) {
		if (kind == SLOT_ATTACHING) { return 1; }
		uint64_t recorded = atomic_load(&slot->token);
		if (token == 1 || recorded == 1 || token == recorded) { return 1; }
	}
	if (kind == SLOT_ATTACHED) { atomic_compare_exchange_strong(&slot->state, &state, slotState(SLOT_GONE, slotProcess(state))); }
	return 0;
}

/* Takes a slot that no running process holds. */
static int slotAttach(ShmRingSlot *slot, uint32_t processId) {
	for (int attempt = 0; attempt < 4; attempt++) {
		if (slotLive(slot)) { return 0; }
		uint64_t state = atomic_load(&slot->state);
		uint32_t kind = slotKind(state);
		if (kind == SLOT_ATTACHED) { continue; }
		if (kind == SLOT_ATTACHING && btrcShmPlatformProcessToken(slotProcess(state)) != 0) { return 0; }
		if (!atomic_compare_exchange_strong(&slot->state, &state, slotState(SLOT_ATTACHING, processId))) { continue; }
		atomic_store(&slot->token, btrcShmPlatformProcessToken(processId));
		atomic_store(&slot->claim, RING_NO_CLAIM);
		atomic_store(&slot->state, slotState(SLOT_ATTACHED, processId));
		return 1;
	}
	return 0;
}

static int slotPeerState(ShmRingSlot *slot) {
	if (slotLive(slot)) { return BTRC_SHM_PEER_ALIVE; }
	switch (slotKind(atomic_load(&slot->state))) {
	case SLOT_FREE: return BTRC_SHM_PEER_NEVER_ATTACHED;
	case SLOT_CLOSED: return BTRC_SHM_PEER_CLOSED;
	case SLOT_ATTACHED:
	case SLOT_ATTACHING: return BTRC_SHM_PEER_ALIVE; /* taken again while we looked */
	default: return BTRC_SHM_PEER_GONE;
	}
}

int btrcShmRingPeerState(BtrcShmRing *ring) {
	if (!ring->consumer) { return slotPeerState(&ring->header->consumer); }
	/* The producers as one peer: alive while any runs; otherwise gone when
	 * any left without closing, closed when all that came closed. */
	int closed = 0;
	int gone = 0;
	for (uint32_t i = 0; i < RING_PRODUCER_SLOTS; i++) {
		int state = slotPeerState(&ring->header->producers[i]);
		if (state == BTRC_SHM_PEER_ALIVE) { return BTRC_SHM_PEER_ALIVE; }
		closed |= state == BTRC_SHM_PEER_CLOSED;
		gone |= state == BTRC_SHM_PEER_GONE;
	}
	if (gone) { return BTRC_SHM_PEER_GONE; }
	return closed ? BTRC_SHM_PEER_CLOSED : BTRC_SHM_PEER_NEVER_ATTACHED;
}

static uint32_t alignWord(uint32_t bytes) { return (bytes + (RING_WORD - 1u)) & ~(RING_WORD - 1u); }
static uint64_t recordHeader(uint64_t kind, uint32_t length) { return (kind << 32) | length; }
static uint64_t claimedHeader(uint32_t processId, uint32_t length) { return ((uint64_t)processId << 32) | (uint32_t)(-(int32_t)length); }
static _Atomic uint64_t *wordAt(const BtrcShmRing *ring, uint64_t position) { return &ring->words[(position & ring->mask) / RING_WORD]; }

static void ringSignal(BtrcShmRing *ring, int which) {
	ShmRingHeader *header = ring->header;
	_Atomic uint32_t *sequence = which == BTRC_SHM_WAIT_DATA ? &header->dataSequence : &header->spaceSequence;
	_Atomic uint32_t *waiters = which == BTRC_SHM_WAIT_DATA ? &header->dataWaiters : &header->spaceWaiters;
	atomic_fetch_add(sequence, 1u);
	if (atomic_load(waiters) != 0u) { btrcShmPlatformWake(&ring->mapping, which, sequence); }
}

/* ---- create, open, close ---- */

static uint32_t roundCapacity(int capacityBytes) {
	if (capacityBytes < (int)RING_MINIMUM_CAPACITY || (uint32_t)capacityBytes > RING_MAXIMUM_CAPACITY) { return 0; }
	uint32_t capacity = RING_MINIMUM_CAPACITY;
	while (capacity < (uint32_t)capacityBytes) { capacity <<= 1; }
	return capacity;
}

static int headerValid(const BtrcShmMapping *mapping) {
	if (mapping->bytes < RING_HEADER_BYTES) { return BTRC_SHM_RING_ERROR_ABSENT; }
	ShmRingHeader *header = (ShmRingHeader *)mapping->base;
	uint64_t magic = atomic_load(&header->magic);
	if (magic == 0) { return BTRC_SHM_RING_ERROR_ABSENT; } /* created, not yet initialised */
	if (magic != RING_MAGIC || header->version != RING_VERSION || header->headerBytes != RING_HEADER_BYTES) { return BTRC_SHM_RING_ERROR_FORMAT; }
	uint32_t capacity = header->capacity;
	if (capacity < RING_MINIMUM_CAPACITY || capacity > RING_MAXIMUM_CAPACITY || (capacity & (capacity - 1u)) != 0u) { return BTRC_SHM_RING_ERROR_FORMAT; }
	if (header->producerSlots != RING_PRODUCER_SLOTS || header->maxMessage != capacity / 2u - RING_WORD) { return BTRC_SHM_RING_ERROR_FORMAT; }
	if ((size_t)RING_HEADER_BYTES + capacity > mapping->bytes) { return BTRC_SHM_RING_ERROR_FORMAT; }
	return BTRC_SHM_RING_ERROR_NONE;
}

/* Wraps a mapped, initialised region in an endpoint and takes its role. */
static BtrcShmRing *ringAttach(BtrcShmMapping *mapping, int consumer) {
	BtrcShmRing *ring = (BtrcShmRing *)calloc(1, sizeof *ring);
	if (ring == NULL) {
		btrcShmPlatformUnmap(mapping);
		return ringFail(BTRC_SHM_RING_ERROR_MEMORY, 0);
	}
	ShmRingHeader *header = (ShmRingHeader *)mapping->base;
	ring->mapping = *mapping;
	ring->header = header;
	ring->words = (_Atomic uint64_t *)(void *)((char *)mapping->base + RING_HEADER_BYTES);
	ring->capacity = header->capacity;
	ring->mask = header->capacity - 1u;
	ring->maxMessage = header->maxMessage;
	ring->multiProducer = header->multiProducer != 0u;
	ring->consumer = consumer != 0;
	ring->processId = btrcShmPlatformProcessId();
	if (ring->consumer) {
		if (slotAttach(&header->consumer, ring->processId)) { ring->slot = &header->consumer; }
	} else {
		uint32_t slots = ring->multiProducer ? RING_PRODUCER_SLOTS : 1u;
		for (uint32_t i = 0; i < slots && ring->slot == NULL; i++) {
			if (slotAttach(&header->producers[i], ring->processId)) { ring->slot = &header->producers[i]; }
		}
	}
	if (ring->slot == NULL) {
		btrcShmPlatformUnmap(&ring->mapping);
		free(ring);
		return ringFail(BTRC_SHM_RING_ERROR_ROLE_TAKEN, 0);
	}
	ring->readLocal = atomic_load(&header->readPosition);
	ring->cachedRead = ring->readLocal;
	ringLastError = BTRC_SHM_RING_ERROR_NONE;
	ringLastSystemError = 0;
	return ring;
}

static void headerInitialise(BtrcShmMapping *mapping, uint32_t capacity, int multiProducer) {
	ShmRingHeader *header = (ShmRingHeader *)mapping->base;
	header->version = RING_VERSION;
	header->headerBytes = RING_HEADER_BYTES;
	header->capacity = capacity;
	header->multiProducer = multiProducer ? 1u : 0u;
	header->maxMessage = capacity / 2u - RING_WORD;
	header->producerSlots = RING_PRODUCER_SLOTS;
	atomic_store(&header->magic, RING_MAGIC);
}

BtrcShmRing *btrcShmRingCreate(const char *name, int capacityBytes, int multiProducer, int consumer) {
	if (!btrcShmPlatformNameValid(name)) { return ringFail(BTRC_SHM_RING_ERROR_NAME, 0); }
	uint32_t capacity = roundCapacity(capacityBytes);
	if (capacity == 0u) { return ringFail(BTRC_SHM_RING_ERROR_CAPACITY, 0); }
	BtrcShmMapping mapping = {NULL, 0, -1, NULL};
	int systemError = 0;
	int error = btrcShmPlatformCreate(name, (size_t)RING_HEADER_BYTES + capacity, &mapping, &systemError);
	if (error != BTRC_SHM_RING_ERROR_NONE) { return ringFail(error, systemError); }
	headerInitialise(&mapping, capacity, multiProducer);
	return ringAttach(&mapping, consumer);
}

BtrcShmRing *btrcShmRingCreateAnonymous(int capacityBytes, int multiProducer, int consumer) {
	uint32_t capacity = roundCapacity(capacityBytes);
	if (capacity == 0u) { return ringFail(BTRC_SHM_RING_ERROR_CAPACITY, 0); }
	BtrcShmMapping mapping = {NULL, 0, -1, NULL};
	int systemError = 0;
	int error = btrcShmPlatformCreateAnonymous((size_t)RING_HEADER_BYTES + capacity, &mapping, &systemError);
	if (error != BTRC_SHM_RING_ERROR_NONE) { return ringFail(error, systemError); }
	headerInitialise(&mapping, capacity, multiProducer);
	return ringAttach(&mapping, consumer);
}

static BtrcShmRing *ringOpenMapped(BtrcShmMapping *mapping, int consumer) {
	int error = headerValid(mapping);
	if (error != BTRC_SHM_RING_ERROR_NONE) {
		btrcShmPlatformUnmap(mapping);
		return ringFail(error, 0);
	}
	return ringAttach(mapping, consumer);
}

BtrcShmRing *btrcShmRingOpen(const char *name, int consumer) {
	if (!btrcShmPlatformNameValid(name)) { return ringFail(BTRC_SHM_RING_ERROR_NAME, 0); }
	BtrcShmMapping mapping = {NULL, 0, -1, NULL};
	int systemError = 0;
	int error = btrcShmPlatformOpen(name, &mapping, &systemError);
	if (error != BTRC_SHM_RING_ERROR_NONE) { return ringFail(error, systemError); }
	return ringOpenMapped(&mapping, consumer);
}

BtrcShmRing *btrcShmRingOpenDescriptor(int descriptor, int consumer) {
	BtrcShmMapping mapping = {NULL, 0, -1, NULL};
	int systemError = 0;
	int error = btrcShmPlatformOpenDescriptor(descriptor, &mapping, &systemError);
	if (error != BTRC_SHM_RING_ERROR_NONE) { return ringFail(error, systemError); }
	return ringOpenMapped(&mapping, consumer);
}

int btrcShmRingRemove(const char *name) {
	if (!btrcShmPlatformNameValid(name)) {
		ringFail(BTRC_SHM_RING_ERROR_NAME, 0);
		return 0;
	}
	int systemError = 0;
	int error = btrcShmPlatformRemove(name, &systemError);
	ringFail(error, systemError);
	return error == BTRC_SHM_RING_ERROR_NONE;
}

void btrcShmRingClose(BtrcShmRing *ring) {
	if (ring == NULL) { return; }
	uint64_t mine = slotState(SLOT_ATTACHED, ring->processId);
	atomic_compare_exchange_strong(&ring->slot->state, &mine, slotState(SLOT_CLOSED, ring->processId));
	/* Wake whoever waits on this side so it sees the close at once. */
	ringSignal(ring, ring->consumer ? BTRC_SHM_WAIT_SPACE : BTRC_SHM_WAIT_DATA);
	btrcShmPlatformUnmap(&ring->mapping);
	free(ring->message);
	free(ring);
}

int btrcShmRingDescriptor(const BtrcShmRing *ring) { return ring->mapping.descriptor; }
int btrcShmRingCapacity(const BtrcShmRing *ring) { return (int)ring->capacity; }
int btrcShmRingMaxMessage(const BtrcShmRing *ring) { return (int)ring->maxMessage; }
int btrcShmRingIsMultiProducer(const BtrcShmRing *ring) { return ring->multiProducer; }
int btrcShmRingIsConsumer(const BtrcShmRing *ring) { return ring->consumer; }

int btrcShmRingPendingBytes(const BtrcShmRing *ring) {
	uint64_t read = atomic_load(&ring->header->readPosition);
	uint64_t write = atomic_load(&ring->header->writePosition);
	if (write <= read) { return 0; }
	return write - read > ring->capacity ? (int)ring->capacity : (int)(write - read);
}

/* ---- producer ---- */

enum { WRITE_WHOLE = 0, WRITE_STOP_BEFORE_HEADER = 1, WRITE_STOP_AFTER_HEADER = 2 };

/* 1 written (or abandoned where asked), 0 no room. */
static int ringClaim(BtrcShmRing *ring, const char *data, uint32_t length, int stop) {
	ShmRingHeader *header = ring->header;
	ShmRingSlot *slot = ring->slot;
	uint32_t recordLength = length + RING_WORD;
	uint32_t required = alignWord(recordLength);
	for (;;) {
		uint64_t write = atomic_load(&header->writePosition);
		uint32_t padding;
		for (;;) {
			/* Announced before the position moves, so the consumer never
			 * sees claimed space that no running producer answers for. */
			atomic_store(&slot->claim, write);
			uint32_t toEnd = ring->capacity - (uint32_t)(write & ring->mask);
			padding = required > toEnd ? toEnd : 0u;
			uint64_t needed = (uint64_t)required + padding;
			uint64_t used = write - ring->cachedRead;
			if (used > ring->capacity || needed > ring->capacity - used) {
				ring->cachedRead = atomic_load(&header->readPosition);
				uint64_t current = atomic_load(&header->writePosition);
				if (current != write) {
					write = current; /* another producer moved on; measure again from there */
					continue;
				}
				if (needed > ring->capacity - (write - ring->cachedRead)) {
					atomic_store(&slot->claim, RING_NO_CLAIM);
					return 0;
				}
			}
			if (!ring->multiProducer) {
				atomic_store(&header->writePosition, write + needed);
				break;
			}
			/* On failure `write` holds the position another producer left. */
			if (atomic_compare_exchange_strong(&header->writePosition, &write, write + needed)) { break; }
		}
		if (stop == WRITE_STOP_BEFORE_HEADER) { return 1; }
		uint64_t recordPosition = write + padding;
		uint64_t expected = 0;
		if (padding != 0u && !atomic_compare_exchange_strong(wordAt(ring, write), &expected, recordHeader(RECORD_PADDING, padding))) {
			continue; /* the consumer took this process for dead and reclaimed the space */
		}
		uint64_t claimed = claimedHeader(ring->processId, recordLength);
		expected = 0;
		if (!atomic_compare_exchange_strong(wordAt(ring, recordPosition), &expected, claimed)) { continue; }
		atomic_store(&slot->claim, RING_NO_CLAIM);
		if (stop == WRITE_STOP_AFTER_HEADER) { return 1; }
		if (length != 0u) { memcpy((char *)(wordAt(ring, recordPosition) + 1), data, length); }
		if (!atomic_compare_exchange_strong(wordAt(ring, recordPosition), &claimed, recordHeader(RECORD_MESSAGE, recordLength))) { continue; }
		ringSignal(ring, BTRC_SHM_WAIT_DATA);
		return 1;
	}
}

/* The fault that keeps this endpoint from writing `length` bytes, or 0. */
static int writeFault(const BtrcShmRing *ring, int length) {
	if (ring->consumer) { return BTRC_SHM_RING_FAULT_ROLE; }
	if (ring->abandoned) { return BTRC_SHM_RING_FAULT_ABANDONED; }
	if (length < 0 || (uint32_t)length > ring->maxMessage) { return BTRC_SHM_RING_FAULT_TOO_LARGE; }
	return 0;
}

int btrcShmRingTryWrite(BtrcShmRing *ring, const char *data, int length) {
	int fault = writeFault(ring, length);
	if (fault != 0) { return fault; }
	return ringClaim(ring, data, (uint32_t)length, WRITE_WHOLE);
}

int btrcShmRingAbandonClaim(BtrcShmRing *ring, int payloadBytes, int headerWritten) {
	int fault = writeFault(ring, payloadBytes);
	if (fault != 0) { return fault; }
	int claimed = ringClaim(ring, NULL, (uint32_t)payloadBytes, headerWritten ? WRITE_STOP_AFTER_HEADER : WRITE_STOP_BEFORE_HEADER);
	if (claimed == 1) { ring->abandoned = 1; }
	return claimed;
}

/* The time left of a wait, cut to one slice; 0 when the deadline has passed. */
static int waitSlice(int timeoutMilliseconds, uint64_t deadline) {
	if (timeoutMilliseconds < 0) { return RING_SLICE_MILLISECONDS; }
	uint64_t now = btrcShmPlatformNowMilliseconds();
	if (now >= deadline) { return 0; }
	return deadline - now > RING_SLICE_MILLISECONDS ? RING_SLICE_MILLISECONDS : (int)(deadline - now);
}

int btrcShmRingWrite(BtrcShmRing *ring, const char *data, int length, int timeoutMilliseconds) {
	int fault = writeFault(ring, length);
	if (fault != 0) { return fault; }
	ShmRingHeader *header = ring->header;
	uint64_t deadline = btrcShmPlatformNowMilliseconds() + (timeoutMilliseconds > 0 ? (uint64_t)timeoutMilliseconds : 0u);
	for (;;) {
		uint32_t sequence = atomic_load(&header->spaceSequence);
		if (ringClaim(ring, data, (uint32_t)length, WRITE_WHOLE)) { return BTRC_SHM_RING_OK; }
		int peer = slotPeerState(&header->consumer);
		if (peer == BTRC_SHM_PEER_CLOSED) { return BTRC_SHM_RING_PEER_CLOSED; }
		if (peer == BTRC_SHM_PEER_GONE) { return BTRC_SHM_RING_PEER_GONE; }
		if (timeoutMilliseconds == 0) { return BTRC_SHM_RING_TIMEOUT; }
		if ((btrcShmPlatformCapabilities() & BTRC_SHM_RING_CAN_BLOCK) == 0) { return BTRC_SHM_RING_FAULT_CANNOT_BLOCK; }
		int slice = waitSlice(timeoutMilliseconds, deadline);
		if (slice == 0) { return BTRC_SHM_RING_TIMEOUT; }
		atomic_fetch_add(&header->spaceWaiters, 1u);
		int written = ringClaim(ring, data, (uint32_t)length, WRITE_WHOLE);
		if (!written) { btrcShmPlatformWait(&ring->mapping, BTRC_SHM_WAIT_SPACE, &header->spaceSequence, sequence, slice); }
		uint32_t others = atomic_fetch_sub(&header->spaceWaiters, 1u) - 1u;
		if (written) {
			/* A wake may reach one waiter only; pass it on. */
			if (others != 0u) { btrcShmPlatformWake(&ring->mapping, BTRC_SHM_WAIT_SPACE, &header->spaceSequence); }
			return BTRC_SHM_RING_OK;
		}
	}
}

/* ---- consumer ---- */

/* Whether a running producer answers for the space at `position`: it
 * announced a claim there or before it and has not yet stored its header. */
static int claimPending(BtrcShmRing *ring, uint64_t position) {
	for (uint32_t i = 0; i < RING_PRODUCER_SLOTS; i++) {
		ShmRingSlot *slot = &ring->header->producers[i];
		if (atomic_load(&slot->claim) <= position && slotLive(slot)) { return 1; }
	}
	return 0;
}

/* Whether the process that stored a claimed header still runs as a producer
 * of this ring. */
static int claimantLive(BtrcShmRing *ring, uint32_t processId) {
	for (uint32_t i = 0; i < RING_PRODUCER_SLOTS; i++) {
		ShmRingSlot *slot = &ring->header->producers[i];
		uint64_t state = atomic_load(&slot->state);
		if (slotKind(state) == SLOT_ATTACHED && slotProcess(state) == processId && slotLive(slot)) { return 1; }
	}
	return 0;
}

/* Zeroes a record and moves the read position past it, header word last. */
static void ringRelease(BtrcShmRing *ring, uint64_t position, uint32_t bytes) {
	_Atomic uint64_t *record = wordAt(ring, position);
	for (uint32_t i = bytes / RING_WORD; i-- > 1u;) { atomic_store_explicit(&record[i], 0, memory_order_relaxed); }
	atomic_store(&record[0], 0);
	ring->readLocal = position + bytes;
	atomic_store(&ring->header->readPosition, ring->readLocal);
	ringSignal(ring, BTRC_SHM_WAIT_SPACE);
}

/* Turns the space a dead producer claimed at `position`, and never wrote a
 * header for, into padding: up to the next record, the next claim another
 * producer announced, the end of the data or the write position. */
static void ringSkipDeadClaim(BtrcShmRing *ring, uint64_t position, uint64_t write) {
	uint64_t limit = position + (ring->capacity - (uint32_t)(position & ring->mask));
	if (write < limit) { limit = write; }
	/* Slots before words: a producer stores its header before it withdraws
	 * its announcement, so one of the two always shows it. */
	for (uint32_t i = 0; i < RING_PRODUCER_SLOTS; i++) {
		uint64_t claim = atomic_load(&ring->header->producers[i].claim);
		if (claim > position && claim < limit) { limit = claim; }
	}
	uint64_t end = position + RING_WORD;
	while (end < limit && atomic_load(wordAt(ring, end)) == 0) { end += RING_WORD; }
	uint64_t expected = 0;
	atomic_compare_exchange_strong(wordAt(ring, position), &expected, recordHeader(RECORD_PADDING, (uint32_t)(end - position)));
}

/* 1 a message is in ring->message, 0 nothing ready, negative a fault. */
static int ringTake(BtrcShmRing *ring) {
	ShmRingHeader *header = ring->header;
	for (;;) {
		uint64_t position = ring->readLocal;
		_Atomic uint64_t *record = wordAt(ring, position);
		uint64_t word = atomic_load(record);
		if (word == 0) {
			uint64_t write = atomic_load(&header->writePosition);
			if (write == position || claimPending(ring, position)) { return 0; }
			ringSkipDeadClaim(ring, position, write);
			continue;
		}
		int32_t length = (int32_t)(uint32_t)word;
		uint32_t toEnd = ring->capacity - (uint32_t)(position & ring->mask);
		if (length < 0) {
			uint32_t claimed = (uint32_t)(-(int64_t)length);
			if (claimed < RING_WORD || claimed > toEnd) { return BTRC_SHM_RING_FAULT_CORRUPT; }
			if (claimantLive(ring, (uint32_t)(word >> 32))) { return 0; }
			atomic_compare_exchange_strong(record, &word, recordHeader(RECORD_PADDING, alignWord(claimed)));
			continue;
		}
		uint64_t kind = word >> 32;
		uint32_t bytes = alignWord((uint32_t)length);
		if ((uint32_t)length < RING_WORD || bytes > toEnd || (kind != RECORD_MESSAGE && kind != RECORD_PADDING)) { return BTRC_SHM_RING_FAULT_CORRUPT; }
		if (kind == RECORD_PADDING) {
			ringRelease(ring, position, bytes);
			continue;
		}
		size_t payload = (size_t)length - RING_WORD;
		if (payload > ring->messageCapacity || ring->message == NULL) {
			size_t capacity = payload < 256 ? 256 : payload;
			char *grown = (char *)realloc(ring->message, capacity);
			if (grown == NULL) { return BTRC_SHM_RING_FAULT_MEMORY; }
			ring->message = grown;
			ring->messageCapacity = capacity;
		}
		if (payload != 0) { memcpy(ring->message, (const char *)(record + 1), payload); }
		ring->messageLength = (int)payload;
		/* Marked consumed before it is zeroed: a consumer that dies half way
		 * leaves padding behind, not a message with a hole in it. */
		atomic_store(record, recordHeader(RECORD_PADDING, bytes));
		ringRelease(ring, position, bytes);
		return 1;
	}
}

int btrcShmRingTryRead(BtrcShmRing *ring) { return ring->consumer ? ringTake(ring) : BTRC_SHM_RING_FAULT_ROLE; }

int btrcShmRingRead(BtrcShmRing *ring, int timeoutMilliseconds) {
	if (!ring->consumer) { return BTRC_SHM_RING_FAULT_ROLE; }
	ShmRingHeader *header = ring->header;
	uint64_t deadline = btrcShmPlatformNowMilliseconds() + (timeoutMilliseconds > 0 ? (uint64_t)timeoutMilliseconds : 0u);
	for (;;) {
		uint32_t sequence = atomic_load(&header->dataSequence);
		int taken = ringTake(ring);
		if (taken != 0) { return taken == 1 ? BTRC_SHM_RING_OK : taken; }
		int peer = btrcShmRingPeerState(ring);
		if (peer == BTRC_SHM_PEER_CLOSED || peer == BTRC_SHM_PEER_GONE) {
			/* What the producers wrote before they left is still delivered. */
			taken = ringTake(ring);
			if (taken != 0) { return taken == 1 ? BTRC_SHM_RING_OK : taken; }
			return peer == BTRC_SHM_PEER_CLOSED ? BTRC_SHM_RING_PEER_CLOSED : BTRC_SHM_RING_PEER_GONE;
		}
		if (timeoutMilliseconds == 0) { return BTRC_SHM_RING_TIMEOUT; }
		if ((btrcShmPlatformCapabilities() & BTRC_SHM_RING_CAN_BLOCK) == 0) { return BTRC_SHM_RING_FAULT_CANNOT_BLOCK; }
		int slice = waitSlice(timeoutMilliseconds, deadline);
		if (slice == 0) { return BTRC_SHM_RING_TIMEOUT; }
		atomic_fetch_add(&header->dataWaiters, 1u);
		taken = ringTake(ring);
		if (taken == 0) { btrcShmPlatformWait(&ring->mapping, BTRC_SHM_WAIT_DATA, &header->dataSequence, sequence, slice); }
		atomic_fetch_sub(&header->dataWaiters, 1u);
		if (taken != 0) { return taken == 1 ? BTRC_SHM_RING_OK : taken; }
	}
}

const void *btrcShmRingMessage(BtrcShmRing *ring) { return ring->message; }
int btrcShmRingMessageLength(BtrcShmRing *ring) { return ring->messageLength; }
