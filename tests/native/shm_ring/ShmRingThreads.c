/* Drives the ring's C core from threads of one process: several producers,
 * one consumer, a ring small enough to wrap thousands of times. It needs only
 * pthreads, so the same file runs under ThreadSanitizer on a desktop and, built
 * with `emcc -pthread`, in a WebAssembly runtime. */

#include "../../../src/stdlib/System/IPC/ShmRing.h"

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { PRODUCERS = 4, MESSAGES = 20000, RING_BYTES = 1024, LARGEST = 200 };

static const char *ringName = "btrc-test-threads";

/* Payload: producer, sequence, then bytes derived from both. */
static int fill(char *out, uint32_t producer, uint32_t sequence) {
	int length = 8 + (int)((sequence * 7u + producer * 13u) % (LARGEST - 8));
	memcpy(out, &producer, 4);
	memcpy(out + 4, &sequence, 4);
	for (int i = 8; i < length; i++) { out[i] = (char)(sequence + producer + (uint32_t)i); }
	return length;
}

static void *produce(void *argument) {
	uint32_t producer = (uint32_t)(uintptr_t)argument;
	BtrcShmRing *ring = btrcShmRingOpen(ringName, 0);
	if (ring == NULL) {
		fprintf(stderr, "producer %u cannot open: %d\n", producer, btrcShmRingLastError());
		return (void *)1;
	}
	char message[LARGEST];
	for (uint32_t sequence = 0; sequence < MESSAGES; sequence++) {
		int length = fill(message, producer, sequence);
		/* Alternate the two forms so both are exercised under contention. */
		if (sequence % 2u == 0u) {
			int status = btrcShmRingWrite(ring, message, length, 20000);
			if (status != BTRC_SHM_RING_OK) {
				fprintf(stderr, "producer %u write %u: status %d\n", producer, sequence, status);
				return (void *)1;
			}
		} else {
			int written;
			while ((written = btrcShmRingTryWrite(ring, message, length)) == 0) {
				if (btrcShmRingWrite(ring, message, length, 20000) == BTRC_SHM_RING_OK) { break; }
			}
			if (written < 0) { return (void *)1; }
		}
	}
	btrcShmRingClose(ring);
	return NULL;
}

int main(void) {
	btrcShmRingRemove(ringName);
	BtrcShmRing *consumer = btrcShmRingCreate(ringName, RING_BYTES, 1, 1);
	if (consumer == NULL) {
		fprintf(stderr, "cannot create: %d (%d)\n", btrcShmRingLastError(), btrcShmRingSystemError());
		return 1;
	}
	pthread_t threads[PRODUCERS];
	for (uintptr_t i = 0; i < PRODUCERS; i++) {
		if (pthread_create(&threads[i], NULL, produce, (void *)i) != 0) { return 1; }
	}
	uint32_t next[PRODUCERS] = {0};
	char expected[LARGEST];
	long total = 0;
	int failed = 0;
	for (;;) {
		int status = btrcShmRingRead(consumer, 20000);
		if (status == BTRC_SHM_RING_PEER_CLOSED && total == (long)PRODUCERS * MESSAGES) { break; }
		if (status != BTRC_SHM_RING_OK) {
			fprintf(stderr, "read status %d after %ld messages\n", status, total);
			failed = 1;
			break;
		}
		const char *message = (const char *)btrcShmRingMessage(consumer);
		int length = btrcShmRingMessageLength(consumer);
		uint32_t producer = 0;
		uint32_t sequence = 0;
		if (length < 8) {
			failed = 1;
			break;
		}
		memcpy(&producer, message, 4);
		memcpy(&sequence, message + 4, 4);
		if (producer >= PRODUCERS || sequence != next[producer] || length != fill(expected, producer, sequence) || memcmp(expected, message, (size_t)length) != 0) {
			fprintf(stderr, "message %ld is wrong: producer %u sequence %u length %d\n", total, producer, sequence, length);
			failed = 1;
			break;
		}
		next[producer]++;
		total++;
	}
	for (int i = 0; i < PRODUCERS; i++) {
		void *result = NULL;
		pthread_join(threads[i], &result);
		failed |= result != NULL;
	}
	failed |= btrcShmRingPendingBytes(consumer) != 0;
	btrcShmRingClose(consumer);
	btrcShmRingRemove(ringName);
	if (failed) { return 1; }
	printf("PASS: %ld messages from %d producer threads in order\n", total, PRODUCERS);
	return 0;
}
