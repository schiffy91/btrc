/* Shared regions on macOS, iOS, Linux and Android.
 *
 * macOS, iOS and Linux name a region with shm_open. Android has no POSIX
 * shared memory: a region there is an ASharedMemory descriptor that reaches
 * the other process over Binder or a socket, so only the unnamed forms work.
 * Waiting is a futex on Linux and Android, and os_sync_wait_on_address on
 * macOS 14.4 and iOS 17.4 or later; before those a waiter sleeps a
 * millisecond at a time. */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "../ShmRing.h"
#include "../ShmRingPlatform.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#if defined(__APPLE__)
#include <TargetConditionals.h>
#include <dlfcn.h>
#include <sys/sysctl.h>
#elif defined(__linux__)
#include <linux/futex.h>
#include <sys/syscall.h>
#endif

#if defined(__ANDROID__)
#include <android/sharedmem.h>
#endif

/* ---- names ---- */

#if defined(__APPLE__) && TARGET_OS_IPHONE && !TARGET_OS_SIMULATOR
/* A sandboxed iOS process may only name shared memory inside one of its
 * application groups: "<group id>/<name>", passed to shm_open as it is and
 * within the same 31 bytes. */
static int groupName(const char *name) {
	size_t length = strlen(name);
	const char *slash = strchr(name, '/');
	if (slash == NULL || slash == name || slash[1] == '\0' || strchr(slash + 1, '/') != NULL || length > BTRC_SHM_NAME_LIMIT + 1) { return 0; }
	for (size_t i = 0; i < length; i++) {
		char c = name[i];
		int ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-' || c == '/';
		if (!ok) { return 0; }
	}
	return 1;
}
#else
static int groupName(const char *name) {
	(void)name;
	return 0;
}
#endif

int btrcShmPlatformNameValid(const char *name) { return name != NULL && (btrcShmPortableName(name) || groupName(name)); }

#if !defined(__ANDROID__)
static void objectName(const char *name, char path[BTRC_SHM_NAME_LIMIT + 4]) {
	snprintf(path, BTRC_SHM_NAME_LIMIT + 4, "%s%s", strchr(name, '/') == NULL ? "/" : "", name);
}
#endif

/* ---- regions ---- */

static int mapDescriptor(int descriptor, size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	void *base = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, descriptor, 0);
	if (base == MAP_FAILED) {
		*systemError = errno;
		close(descriptor);
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
	mapping->base = base;
	mapping->bytes = bytes;
	mapping->descriptor = descriptor;
	mapping->system = NULL;
	return BTRC_SHM_RING_ERROR_NONE;
}

static int descriptorBytes(int descriptor, size_t *bytes, int *systemError) {
#if defined(__ANDROID__)
	size_t size = ASharedMemory_getSize(descriptor);
	if (size != 0) {
		*bytes = size;
		return 1;
	}
#endif
	struct stat status;
	if (fstat(descriptor, &status) != 0) {
		*systemError = errno;
		return 0;
	}
	*bytes = status.st_size > 0 ? (size_t)status.st_size : 0;
	return 1;
}

#if defined(__ANDROID__)

int btrcShmPlatformCreate(const char *name, size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	(void)name;
	(void)bytes;
	(void)mapping;
	(void)systemError;
	return BTRC_SHM_RING_ERROR_UNSUPPORTED;
}

int btrcShmPlatformOpen(const char *name, BtrcShmMapping *mapping, int *systemError) {
	(void)name;
	(void)mapping;
	(void)systemError;
	return BTRC_SHM_RING_ERROR_UNSUPPORTED;
}

int btrcShmPlatformRemove(const char *name, int *systemError) {
	(void)name;
	(void)systemError;
	return BTRC_SHM_RING_ERROR_UNSUPPORTED;
}

int btrcShmPlatformCreateAnonymous(size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	int descriptor = ASharedMemory_create("btrc-shm-ring", bytes);
	if (descriptor < 0) {
		*systemError = errno;
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
	fcntl(descriptor, F_SETFD, FD_CLOEXEC);
	return mapDescriptor(descriptor, bytes, mapping, systemError);
}

#else

static int createObject(const char *path, size_t bytes, int unlinkAtOnce, BtrcShmMapping *mapping, int *systemError) {
	int descriptor = shm_open(path, O_CREAT | O_EXCL | O_RDWR, 0600);
	if (descriptor < 0) {
		*systemError = errno;
		return errno == EEXIST ? BTRC_SHM_RING_ERROR_EXISTS : BTRC_SHM_RING_ERROR_SYSTEM;
	}
	if (unlinkAtOnce) { shm_unlink(path); }
	fcntl(descriptor, F_SETFD, FD_CLOEXEC);
	/* macOS sizes a shared-memory object once; this is that one call. */
	if (ftruncate(descriptor, (off_t)bytes) != 0) {
		*systemError = errno;
		close(descriptor);
		if (!unlinkAtOnce) { shm_unlink(path); }
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
#if defined(__linux__)
	/* tmpfs hands out pages on first touch and kills the toucher with SIGBUS
	 * when /dev/shm is full; reserving them here turns that into an error. */
	int reserved = posix_fallocate(descriptor, 0, (off_t)bytes);
	if (reserved == ENOSPC || reserved == EFBIG) {
		*systemError = reserved;
		close(descriptor);
		if (!unlinkAtOnce) { shm_unlink(path); }
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
#endif
	int error = mapDescriptor(descriptor, bytes, mapping, systemError);
	if (error != BTRC_SHM_RING_ERROR_NONE && !unlinkAtOnce) { shm_unlink(path); }
	return error;
}

int btrcShmPlatformCreate(const char *name, size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	char path[BTRC_SHM_NAME_LIMIT + 4];
	objectName(name, path);
	return createObject(path, bytes, 0, mapping, systemError);
}

int btrcShmPlatformOpen(const char *name, BtrcShmMapping *mapping, int *systemError) {
	char path[BTRC_SHM_NAME_LIMIT + 4];
	objectName(name, path);
	int descriptor = shm_open(path, O_RDWR, 0);
	if (descriptor < 0) {
		*systemError = errno;
		return errno == ENOENT ? BTRC_SHM_RING_ERROR_ABSENT : BTRC_SHM_RING_ERROR_SYSTEM;
	}
	fcntl(descriptor, F_SETFD, FD_CLOEXEC);
	size_t bytes = 0;
	if (!descriptorBytes(descriptor, &bytes, systemError)) {
		close(descriptor);
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
	if (bytes == 0) { /* created a moment ago and not yet sized */
		close(descriptor);
		return BTRC_SHM_RING_ERROR_ABSENT;
	}
	return mapDescriptor(descriptor, bytes, mapping, systemError);
}

int btrcShmPlatformRemove(const char *name, int *systemError) {
	char path[BTRC_SHM_NAME_LIMIT + 4];
	objectName(name, path);
	if (shm_unlink(path) == 0) { return BTRC_SHM_RING_ERROR_NONE; }
	*systemError = errno;
	return errno == ENOENT ? BTRC_SHM_RING_ERROR_ABSENT : BTRC_SHM_RING_ERROR_SYSTEM;
}

int btrcShmPlatformCreateAnonymous(size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	/* An object that is unlinked as soon as it exists: only its descriptor
	 * leads to it. */
	static _Atomic unsigned counter;
	for (int attempt = 0; attempt < 16; attempt++) {
		struct timespec now;
		clock_gettime(CLOCK_MONOTONIC, &now);
		char path[BTRC_SHM_NAME_LIMIT + 4];
		snprintf(path, sizeof path, "/btrc-%x-%x-%05x", (unsigned)getpid(), atomic_fetch_add(&counter, 1u) & 0xffffu, (unsigned)(now.tv_nsec & 0xfffff));
		int error = createObject(path, bytes, 1, mapping, systemError);
		if (error != BTRC_SHM_RING_ERROR_EXISTS) { return error; }
	}
	return BTRC_SHM_RING_ERROR_SYSTEM;
}

#endif

int btrcShmPlatformOpenDescriptor(int descriptor, BtrcShmMapping *mapping, int *systemError) {
	int own = fcntl(descriptor, F_DUPFD_CLOEXEC, 0);
	if (own < 0) {
		*systemError = errno;
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
	size_t bytes = 0;
	if (!descriptorBytes(own, &bytes, systemError)) {
		close(own);
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
	if (bytes == 0) {
		close(own);
		return BTRC_SHM_RING_ERROR_FORMAT;
	}
	return mapDescriptor(own, bytes, mapping, systemError);
}

void btrcShmPlatformUnmap(BtrcShmMapping *mapping) {
	if (mapping->base != NULL) { munmap(mapping->base, mapping->bytes); }
	if (mapping->descriptor >= 0) { close(mapping->descriptor); }
	mapping->base = NULL;
	mapping->descriptor = -1;
}

/* ---- processes ---- */

uint32_t btrcShmPlatformProcessId(void) { return (uint32_t)getpid(); }

uint64_t btrcShmPlatformProcessToken(uint32_t processId) {
	if (processId == 0u || processId > (uint32_t)INT_MAX) { return 0; }
	if (kill((pid_t)processId, 0) != 0 && errno == ESRCH) { return 0; }
#if defined(__APPLE__)
	/* kill reports a zombie as present; the process table tells it apart. */
	struct kinfo_proc entry;
	size_t length = sizeof entry;
	int query[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, (int)processId};
	if (sysctl(query, 4, &entry, &length, NULL, 0) != 0 || length != sizeof entry) { return 1; }
	if (entry.kp_proc.p_stat == SZOMB) { return 0; }
	return (uint64_t)entry.kp_proc.p_starttime.tv_sec * UINT64_C(1000000) + (uint64_t)entry.kp_proc.p_starttime.tv_usec + 2u;
#else
	/* /proc/<pid>/stat: "pid (name) state ..." with the start time, in clock
	 * ticks since boot, as the 22nd field. The name may hold spaces and
	 * parentheses, so the fields are counted from the last ')'. */
	char path[40];
	char text[1024];
	snprintf(path, sizeof path, "/proc/%u/stat", (unsigned)processId);
	int descriptor = open(path, O_RDONLY | O_CLOEXEC);
	if (descriptor < 0) { return 1; }
	ssize_t count = read(descriptor, text, sizeof text - 1);
	close(descriptor);
	if (count <= 0) { return 1; }
	text[count] = '\0';
	const char *field = strrchr(text, ')');
	if (field == NULL || field[1] != ' ') { return 1; }
	field += 2;
	if (*field == 'Z' || *field == 'X') { return 0; }
	for (int skipped = 0; skipped < 19; skipped++) {
		field = strchr(field, ' ');
		if (field == NULL) { return 1; }
		field++;
	}
	return strtoull(field, NULL, 10) + 2u;
#endif
}

uint64_t btrcShmPlatformNowMilliseconds(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (uint64_t)now.tv_sec * 1000u + (uint64_t)now.tv_nsec / 1000000u;
}

/* ---- waiting ---- */

#if defined(__APPLE__)
/* os_sync_wait_on_address_with_timeout and os_sync_wake_by_address_all exist
 * from macOS 14.4 and iOS 17.4, later than the systems this builds for, so
 * they are looked up when first needed instead of linked. The flag 1 is
 * OS_SYNC_WAIT_ON_ADDRESS_SHARED and OS_SYNC_WAKE_BY_ADDRESS_SHARED, which
 * make the address mean the same in every process that maps the region; the
 * clock 32 is OS_CLOCK_MACH_ABSOLUTE_TIME. */
typedef int (*AddressWait)(void *address, uint64_t value, size_t size, uint32_t flags, uint32_t clock, uint64_t nanoseconds);
typedef int (*AddressWake)(void *address, size_t size, uint32_t flags);

static _Atomic uintptr_t addressWait;
static _Atomic uintptr_t addressWake;
static _Atomic int addressLookup; /* 0 not looked up, 1 found, 2 missing */

static int kernelWait(void) {
	int state = atomic_load(&addressLookup);
	if (state == 0) {
		void *wait = dlsym(RTLD_DEFAULT, "os_sync_wait_on_address_with_timeout");
		void *wake = dlsym(RTLD_DEFAULT, "os_sync_wake_by_address_all");
		state = wait != NULL && wake != NULL ? 1 : 2;
		atomic_store(&addressWait, (uintptr_t)wait);
		atomic_store(&addressWake, (uintptr_t)wake);
		atomic_store(&addressLookup, state);
	}
	return state == 1;
}
#else
static int kernelWait(void) { return 1; }
#endif

int btrcShmPlatformCapabilities(void) {
	int capabilities = BTRC_SHM_RING_CAN_CROSS_PROCESS | BTRC_SHM_RING_CAN_DESCRIPTOR | BTRC_SHM_RING_CAN_BLOCK | BTRC_SHM_RING_CAN_DETECT_CRASH;
#if !defined(__ANDROID__)
	capabilities |= BTRC_SHM_RING_CAN_NAME | BTRC_SHM_RING_CAN_PERSIST;
#endif
	if (kernelWait()) { capabilities |= BTRC_SHM_RING_CAN_KERNEL_WAIT; }
	return capabilities;
}

void btrcShmPlatformWait(BtrcShmMapping *mapping, int which, _Atomic uint32_t *word, uint32_t expected, int milliseconds) {
	(void)mapping;
	(void)which;
#if defined(__APPLE__)
	if (kernelWait()) {
		/* dlsym returns an object pointer; ISO C has no cast from it to a
		 * function pointer, so the bits are copied. */
		uintptr_t address = atomic_load(&addressWait);
		AddressWait wait;
		memcpy(&wait, &address, sizeof wait);
		wait((void *)word, expected, sizeof(uint32_t), 1u, 32u, (uint64_t)milliseconds * UINT64_C(1000000));
		return;
	}
	if (atomic_load(word) != expected) { return; }
	struct timespec nap = {0, 1000000L};
	nanosleep(&nap, NULL);
#else
	struct timespec limit = {milliseconds / 1000, (long)(milliseconds % 1000) * 1000000L};
	syscall(SYS_futex, (void *)word, FUTEX_WAIT, expected, &limit, NULL, 0);
#endif
}

void btrcShmPlatformWake(BtrcShmMapping *mapping, int which, _Atomic uint32_t *word) {
	(void)mapping;
	(void)which;
#if defined(__APPLE__)
	if (kernelWait()) {
		uintptr_t address = atomic_load(&addressWake);
		AddressWake wake;
		memcpy(&wake, &address, sizeof wake);
		wake((void *)word, sizeof(uint32_t), 1u);
	}
#else
	syscall(SYS_futex, (void *)word, FUTEX_WAKE, INT_MAX, NULL, NULL, 0);
#endif
}
