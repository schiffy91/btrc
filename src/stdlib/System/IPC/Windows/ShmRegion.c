/* Shared regions on Windows.
 *
 * A region is a page-file-backed file mapping named in the session's own
 * namespace ("Local\"), so it reaches the processes of one logon session and
 * needs no privilege. It lives as long as a process holds it open: there is
 * nothing to remove, and nothing left to open once every endpoint has closed.
 * WaitOnAddress only reaches threads of the calling process, so waiters use
 * two named auto-reset events beside the mapping instead. */

#include "../ShmRing.h"
#include "../ShmRingPlatform.h"

#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <windows.h>

typedef struct ShmRegionEvents {
	HANDLE mapping;
	HANDLE wake[2];
} ShmRegionEvents;

#define OBJECT_NAME_UNITS (BTRC_SHM_NAME_LIMIT + 32)

/* "Local\btrc-shm-<name><suffix>" in UTF-16; the name is ASCII by rule. */
static void objectName(const char *name, const char *suffix, WCHAR out[OBJECT_NAME_UNITS]) {
	static const char prefix[] = "Local\\btrc-shm-";
	size_t length = 0;
	for (const char *c = prefix; *c != '\0'; c++) { out[length++] = (WCHAR)*c; }
	for (const char *c = name; *c != '\0'; c++) { out[length++] = (WCHAR)*c; }
	for (const char *c = suffix; *c != '\0'; c++) { out[length++] = (WCHAR)*c; }
	out[length] = 0;
}

int btrcShmPlatformNameValid(const char *name) { return btrcShmPortableName(name); }

static int mapObject(const char *name, HANDLE object, BtrcShmMapping *mapping, int *systemError) {
	ShmRegionEvents *events = (ShmRegionEvents *)calloc(1, sizeof *events);
	void *base = events == NULL ? NULL : MapViewOfFile(object, FILE_MAP_ALL_ACCESS, 0, 0, 0);
	MEMORY_BASIC_INFORMATION information;
	if (base != NULL && VirtualQuery(base, &information, sizeof information) != 0) {
		WCHAR eventName[OBJECT_NAME_UNITS];
		objectName(name, "-data", eventName);
		events->wake[BTRC_SHM_WAIT_DATA] = CreateEventW(NULL, FALSE, FALSE, eventName);
		objectName(name, "-space", eventName);
		events->wake[BTRC_SHM_WAIT_SPACE] = CreateEventW(NULL, FALSE, FALSE, eventName);
		if (events->wake[BTRC_SHM_WAIT_DATA] != NULL && events->wake[BTRC_SHM_WAIT_SPACE] != NULL) {
			events->mapping = object;
			mapping->base = base;
			mapping->bytes = information.RegionSize;
			mapping->descriptor = -1;
			mapping->system = events;
			return BTRC_SHM_RING_ERROR_NONE;
		}
	}
	*systemError = (int)GetLastError();
	if (events != NULL) {
		if (events->wake[BTRC_SHM_WAIT_DATA] != NULL) { CloseHandle(events->wake[BTRC_SHM_WAIT_DATA]); }
		if (events->wake[BTRC_SHM_WAIT_SPACE] != NULL) { CloseHandle(events->wake[BTRC_SHM_WAIT_SPACE]); }
	}
	if (base != NULL) { UnmapViewOfFile(base); }
	CloseHandle(object);
	free(events);
	return events == NULL ? BTRC_SHM_RING_ERROR_MEMORY : BTRC_SHM_RING_ERROR_SYSTEM;
}

int btrcShmPlatformCreate(const char *name, size_t bytes, BtrcShmMapping *mapping, int *systemError) {
	WCHAR objectPath[OBJECT_NAME_UNITS];
	objectName(name, "", objectPath);
	uint64_t size = bytes;
	HANDLE object = CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, (DWORD)(size >> 32), (DWORD)size, objectPath);
	DWORD error = GetLastError();
	if (object == NULL) {
		*systemError = (int)error;
		return BTRC_SHM_RING_ERROR_SYSTEM;
	}
	if (error == ERROR_ALREADY_EXISTS) {
		CloseHandle(object);
		*systemError = (int)error;
		return BTRC_SHM_RING_ERROR_EXISTS;
	}
	return mapObject(name, object, mapping, systemError);
}

int btrcShmPlatformOpen(const char *name, BtrcShmMapping *mapping, int *systemError) {
	WCHAR objectPath[OBJECT_NAME_UNITS];
	objectName(name, "", objectPath);
	HANDLE object = OpenFileMappingW(FILE_MAP_ALL_ACCESS, FALSE, objectPath);
	if (object == NULL) {
		*systemError = (int)GetLastError();
		return *systemError == ERROR_FILE_NOT_FOUND ? BTRC_SHM_RING_ERROR_ABSENT : BTRC_SHM_RING_ERROR_SYSTEM;
	}
	return mapObject(name, object, mapping, systemError);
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
	(void)name;
	(void)systemError;
	return BTRC_SHM_RING_ERROR_UNSUPPORTED;
}

void btrcShmPlatformUnmap(BtrcShmMapping *mapping) {
	ShmRegionEvents *events = (ShmRegionEvents *)mapping->system;
	if (mapping->base != NULL) { UnmapViewOfFile(mapping->base); }
	if (events != NULL) {
		CloseHandle(events->wake[BTRC_SHM_WAIT_DATA]);
		CloseHandle(events->wake[BTRC_SHM_WAIT_SPACE]);
		CloseHandle(events->mapping);
		free(events);
	}
	mapping->base = NULL;
	mapping->system = NULL;
}

int btrcShmPlatformCapabilities(void) {
	return BTRC_SHM_RING_CAN_NAME | BTRC_SHM_RING_CAN_CROSS_PROCESS | BTRC_SHM_RING_CAN_BLOCK | BTRC_SHM_RING_CAN_DETECT_CRASH | BTRC_SHM_RING_CAN_KERNEL_WAIT;
}

uint32_t btrcShmPlatformProcessId(void) { return (uint32_t)GetCurrentProcessId(); }

uint64_t btrcShmPlatformProcessToken(uint32_t processId) {
	HANDLE process = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, (DWORD)processId);
	if (process == NULL) { return GetLastError() == ERROR_ACCESS_DENIED ? 1 : 0; }
	uint64_t token = 0;
	if (WaitForSingleObject(process, 0) == WAIT_TIMEOUT) {
		FILETIME created;
		FILETIME exited;
		FILETIME kernel;
		FILETIME user;
		token = 1;
		if (GetProcessTimes(process, &created, &exited, &kernel, &user)) { token = (((uint64_t)created.dwHighDateTime << 32) | created.dwLowDateTime) + 2u; }
	}
	CloseHandle(process);
	return token;
}

uint64_t btrcShmPlatformNowMilliseconds(void) { return (uint64_t)GetTickCount64(); }

void btrcShmPlatformWait(BtrcShmMapping *mapping, int which, _Atomic uint32_t *word, uint32_t expected, int milliseconds) {
	ShmRegionEvents *events = (ShmRegionEvents *)mapping->system;
	if (atomic_load(word) != expected) { return; }
	WaitForSingleObject(events->wake[which], (DWORD)milliseconds);
}

void btrcShmPlatformWake(BtrcShmMapping *mapping, int which, _Atomic uint32_t *word) {
	ShmRegionEvents *events = (ShmRegionEvents *)mapping->system;
	(void)word;
	SetEvent(events->wake[which]);
}
