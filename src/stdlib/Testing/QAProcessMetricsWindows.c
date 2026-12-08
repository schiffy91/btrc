#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include "QAProcessMetrics.h"

#include <windows.h>

typedef struct BtrcQaWinMemCounters {
	DWORD cb;
	DWORD PageFaultCount;
	SIZE_T PeakWorkingSetSize;
	SIZE_T WorkingSetSize;
	SIZE_T QuotaPeakPagedPoolUsage;
	SIZE_T QuotaPagedPoolUsage;
	SIZE_T QuotaPeakNonPagedPoolUsage;
	SIZE_T QuotaNonPagedPoolUsage;
	SIZE_T PagefileUsage;
	SIZE_T PeakPagefileUsage;
} BtrcQaWinMemCounters;

typedef BOOL(WINAPI *BtrcQaK32GetProcessMemoryInfoFn)(HANDLE, BtrcQaWinMemCounters *, DWORD);

long long btrcQaProcessCpuNanos(void) {
	FILETIME createTime;
	FILETIME exitTime;
	FILETIME kernelTime;
	FILETIME userTime;
	if (!GetProcessTimes(GetCurrentProcess(), &createTime, &exitTime, &kernelTime, &userTime)) {
		return -1LL;
	}
	unsigned long long kernel100ns =
		((unsigned long long)kernelTime.dwHighDateTime << 32) | (unsigned long long)kernelTime.dwLowDateTime;
	unsigned long long user100ns =
		((unsigned long long)userTime.dwHighDateTime << 32) | (unsigned long long)userTime.dwLowDateTime;
	return (long long)((kernel100ns + user100ns) * 100ULL);
}

long long btrcQaProcessRssBytes(void) {
	HMODULE kernel32 = GetModuleHandleA("kernel32.dll");
	if (kernel32 == NULL) {
		return 0LL;
	}
	FARPROC raw = GetProcAddress(kernel32, "K32GetProcessMemoryInfo");
	if (raw == NULL) {
		return 0LL;
	}
	union {
		FARPROC proc;
		BtrcQaK32GetProcessMemoryInfoFn fn;
	} bridge;
	bridge.proc = raw;
	BtrcQaWinMemCounters counters;
	counters.cb = (DWORD)sizeof(counters);
	counters.WorkingSetSize = 0;
	if (!bridge.fn(GetCurrentProcess(), &counters, counters.cb)) {
		return 0LL;
	}
	return (long long)counters.WorkingSetSize;
}
