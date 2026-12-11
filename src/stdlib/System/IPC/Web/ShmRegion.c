/* Shared regions on the web.
 *
 * A page has one process. With pthreads its workers share the WebAssembly
 * memory, so a region is a named block of that memory: workers of one page
 * attach to it by name, and nothing outside the page can. Every endpoint
 * reports the same process id, so an endpoint whose worker was terminated
 * without closing still counts as attached. Waiting is emscripten's futex
 * (Atomics.wait), which needs a shared memory, so a page that is
 * cross-origin isolated, and is refused on the browser's main thread. */

#include "../ShmRing.h"
#include "../ShmRingPlatform.h"

#include <emscripten.h>
#include <emscripten/threading.h>
#include <limits.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct ShmRegion {
	char name[BTRC_SHM_NAME_LIMIT + 1];
	void *memory;
	size_t bytes;
	int holders;
	int removed;
	struct ShmRegion *next;
} ShmRegion;

static pthread_mutex_t regionLock = PTHREAD_MUTEX_INITIALIZER;
static ShmRegion *regions;

static ShmRegion *regionFind(const char *name) {
	for (ShmRegion *region = regions; region != NULL; region = region->next) {
		if (!region->removed && strcmp(region->name, name) == 0) { return region; }
	}
	return NULL;
}

/* Frees a removed region nobody holds. Called with the lock held. */
static void regionCollect(ShmRegion *target) {
	if (!target->removed || target->holders != 0) { return; }
	for (ShmRegion **link = &regions; *link != NULL; link = &(*link)->next) {
		if (*link == target) {
			*link = target->next;
			break;
		}
	}
	free(target->memory);
	free(target);
}

int btrcShmPlatformNameValid(const char *name) { return btrcShmPortableName(name); }

int btrcShmPlatformCreate(const char *name, size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	(void)systemError;
	int error = BTRC_SHM_RING_ERROR_NONE;
	pthread_mutex_lock(&regionLock);
	if (regionFind(name) != NULL) {
		error = BTRC_SHM_RING_ERROR_EXISTS;
	} else {
		size_t rounded = (bytes + 63u) & ~(size_t)63u;
		ShmRegion *region = (ShmRegion *)calloc(1, sizeof *region);
		void *memory = region == NULL ? NULL : aligned_alloc(64, rounded);
		if (memory == NULL) {
			free(region);
			error = BTRC_SHM_RING_ERROR_MEMORY;
		} else {
			memset(memory, 0, rounded);
			strcpy(region->name, name);
			region->memory = memory;
			region->bytes = rounded;
			region->holders = 1;
			region->next = regions;
			regions = region;
			mapping->base = memory;
			mapping->bytes = rounded;
			mapping->descriptor = -1;
			mapping->system = region;
		}
	}
	pthread_mutex_unlock(&regionLock);
	return error;
}

int btrcShmPlatformOpen(const char *name, BtrcShmMapping *mapping, int *systemError) {
	(void)systemError;
	int error = BTRC_SHM_RING_ERROR_ABSENT;
	pthread_mutex_lock(&regionLock);
	ShmRegion *region = regionFind(name);
	if (region != NULL) {
		region->holders++;
		mapping->base = region->memory;
		mapping->bytes = region->bytes;
		mapping->descriptor = -1;
		mapping->system = region;
		error = BTRC_SHM_RING_ERROR_NONE;
	}
	pthread_mutex_unlock(&regionLock);
	return error;
}

int btrcShmPlatformCreateAnonymous(size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	(void)bytes;
	(void)mapping;
	(void)systemError;
	return BTRC_SHM_RING_ERROR_UNSUPPORTED;
}

int btrcShmPlatformOpenDescriptor(int descriptor, BtrcShmMapping *mapping, int *systemError) {
	(void)descriptor;
	(void)mapping;
	(void)systemError;
	return BTRC_SHM_RING_ERROR_UNSUPPORTED;
}

int btrcShmPlatformRemove(const char *name, int *systemError) {
	(void)systemError;
	int error = BTRC_SHM_RING_ERROR_ABSENT;
	pthread_mutex_lock(&regionLock);
	ShmRegion *region = regionFind(name);
	if (region != NULL) {
		region->removed = 1;
		regionCollect(region);
		error = BTRC_SHM_RING_ERROR_NONE;
	}
	pthread_mutex_unlock(&regionLock);
	return error;
}

void btrcShmPlatformUnmap(BtrcShmMapping *mapping) {
	ShmRegion *region = (ShmRegion *)mapping->system;
	if (region == NULL) { return; }
	pthread_mutex_lock(&regionLock);
	region->holders--;
	regionCollect(region);
	pthread_mutex_unlock(&regionLock);
	mapping->base = NULL;
	mapping->system = NULL;
}

/* Whether the calling thread may wait: the memory is shared and this is not
 * the browser's main thread, where Atomics.wait throws. */
static int canBlock(void) { return emscripten_has_threading_support() && !emscripten_is_main_browser_thread(); }

int btrcShmPlatformCapabilities(void) {
	int capabilities = BTRC_SHM_RING_CAN_NAME | BTRC_SHM_RING_CAN_PERSIST;
	if (canBlock()) { capabilities |= BTRC_SHM_RING_CAN_BLOCK | BTRC_SHM_RING_CAN_KERNEL_WAIT; }
	return capabilities;
}

uint32_t btrcShmPlatformProcessId(void) { return 1u; }

uint64_t btrcShmPlatformProcessToken(uint32_t processId) { return processId == 1u ? 1u : 0u; }

uint64_t btrcShmPlatformNowMilliseconds(void) { return (uint64_t)emscripten_get_now(); }

void btrcShmPlatformWait(BtrcShmMapping *mapping, int which, _Atomic uint32_t *word, uint32_t expected, int milliseconds) {
	(void)mapping;
	(void)which;
	emscripten_futex_wait((void *)word, expected, (double)milliseconds);
}

void btrcShmPlatformWake(BtrcShmMapping *mapping, int which, _Atomic uint32_t *word) {
	(void)mapping;
	(void)which;
	emscripten_futex_wake((void *)word, INT_MAX);
}
