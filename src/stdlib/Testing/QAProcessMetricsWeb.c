#include "QAProcessMetrics.h"

#include <time.h>

long long btrcQaProcessCpuNanos(void) {
	clock_t ticks = clock();
	if (ticks < (clock_t)0 || CLOCKS_PER_SEC <= 0) {
		return 0LL;
	}
	return (long long)(((double)ticks / (double)CLOCKS_PER_SEC) * 1000000000.0);
}

long long btrcQaProcessRssBytes(void) {
	return 0LL;
}
