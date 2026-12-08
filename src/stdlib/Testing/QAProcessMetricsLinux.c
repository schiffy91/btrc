#define _POSIX_C_SOURCE 200809L

#include "QAProcessMetrics.h"

#include <stdio.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

long long btrcQaProcessCpuNanos(void) {
#if defined(CLOCK_PROCESS_CPUTIME_ID)
	struct timespec ts;
	if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts) == 0 && ts.tv_sec >= 0 && ts.tv_nsec >= 0) {
		return (long long)ts.tv_sec * 1000000000LL + (long long)ts.tv_nsec;
	}
#endif
	struct rusage usage;
	if (getrusage(RUSAGE_SELF, &usage) != 0) {
		return -1LL;
	}
	long long sec = (long long)usage.ru_utime.tv_sec + (long long)usage.ru_stime.tv_sec;
	long long usec = (long long)usage.ru_utime.tv_usec + (long long)usage.ru_stime.tv_usec;
	return sec * 1000000000LL + usec * 1000LL;
}

long long btrcQaProcessRssBytes(void) {
	FILE *f = fopen("/proc/self/statm", "r");
	if (f != NULL) {
		unsigned long long sizePages = 0ULL;
		unsigned long long rssPages = 0ULL;
		int matched = fscanf(f, "%llu %llu", &sizePages, &rssPages);
		fclose(f);
		if (matched == 2) {
			long pageSize = sysconf(_SC_PAGESIZE);
			if (pageSize > 0L) {
				return (long long)(rssPages * (unsigned long long)pageSize);
			}
		}
	}
	struct rusage usage;
	if (getrusage(RUSAGE_SELF, &usage) == 0 && usage.ru_maxrss > 0) {
		return (long long)usage.ru_maxrss * 1024LL;
	}
	return 0LL;
}
