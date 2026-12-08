#include "QAProcessMetrics.h"

#include <mach/mach.h>
#include <sys/resource.h>
#include <time.h>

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
	mach_task_basic_info_data_t info;
	mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
	if (task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &count) == KERN_SUCCESS) {
		return (long long)info.resident_size;
	}
	struct rusage usage;
	if (getrusage(RUSAGE_SELF, &usage) == 0 && usage.ru_maxrss > 0) {
		return (long long)usage.ru_maxrss;
	}
	return 0LL;
}
