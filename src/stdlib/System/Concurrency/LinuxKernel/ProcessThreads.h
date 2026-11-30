#ifndef BTRC_SYSTEM_CONCURRENCY_LINUX_KERNEL_PROCESS_THREADS_H
#define BTRC_SYSTEM_CONCURRENCY_LINUX_KERNEL_PROCESS_THREADS_H

#include <dirent.h>
#include <errno.h>
#include <stddef.h>

/* Linux/Android thread count: each thread of the process is one /proc/self/task entry. */
static inline int btrcProcTaskThreadCount(void) {
	DIR *tasks = opendir("/proc/self/task");
	if (tasks == NULL) { return -1; }
	int count = 0;
	errno = 0;
	struct dirent *entry = readdir(tasks);
	while (entry != NULL) {
		if (entry->d_name[0] != '.') { count = count + 1; }
		errno = 0;
		entry = readdir(tasks);
	}
	int readError = errno;
	closedir(tasks);
	return readError == 0 ? count : -1;
}

#endif
