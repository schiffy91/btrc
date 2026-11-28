#ifndef BTRC_SYSTEM_PLATFORM_POSIX_H
#define BTRC_SYSTEM_PLATFORM_POSIX_H

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <crt_externs.h>
#include <stdint.h>
#include <string.h>
#include <mach-o/dyld.h>
#endif

static inline int btrcPosixPid(void) { return (int)getpid(); }
static inline int btrcPosixUid(void) { return (int)getuid(); }
static inline int btrcPosixEuid(void) { return (int)geteuid(); }
static inline int btrcPosixSetUmask(int mask) { return (int)umask((mode_t)mask); }

static inline int btrcPosixDisableCoreDumps(void) {
	struct rlimit limit;
	limit.rlim_cur = 0;
	limit.rlim_max = 0;
	return setrlimit(RLIMIT_CORE, &limit) == 0 ? 1 : 0;
}

static inline int btrcPosixHostname(char *buffer, int capacity) {
	if (!buffer || capacity <= 1) { return -1; }
	if (gethostname(buffer, (size_t)(capacity - 1)) != 0) { return -1; }
	buffer[capacity - 1] = '\0';
	return 0;
}

static inline char *btrcPosixCurrentDirectory(void) {
	int capacity = 256;
	char *buffer = (char *)malloc((size_t)capacity);
	if (!buffer) { return NULL; }
	while (getcwd(buffer, (size_t)capacity) == NULL) {
		if (errno != ERANGE || capacity > 1073741823) {
			free(buffer);
			return NULL;
		}
		capacity *= 2;
		char *grown = (char *)realloc(buffer, (size_t)capacity);
		if (!grown) {
			free(buffer);
			return NULL;
		}
		buffer = grown;
	}
	return buffer;
}

static inline char *btrcPosixProgramName(void) {
#if defined(__linux__)
	int fd = open("/proc/self/cmdline", O_RDONLY | O_CLOEXEC);
	if (fd >= 0) {
		int capacity = 256;
		int length = 0;
		char *buffer = (char *)malloc((size_t)capacity);
		if (!buffer) {
			close(fd);
			return NULL;
		}
		int sawNul = 0;
		while (!sawNul && capacity <= 1048576) {
			ssize_t got = read(fd, buffer + length, (size_t)(capacity - 1 - length));
			if (got < 0) {
				if (errno == EINTR) { continue; }
				break;
			}
			if (got == 0) { break; }
			int limit = length + (int)got;
			while (length < limit) {
				if (buffer[length] == '\0') {
					sawNul = 1;
					break;
				}
				length++;
			}
			if (!sawNul && length >= capacity - 1) {
				capacity *= 2;
				char *grown = (char *)realloc(buffer, (size_t)capacity);
				if (!grown) {
					free(buffer);
					close(fd);
					return NULL;
				}
				buffer = grown;
			}
		}
		close(fd);
		if (length > 0) {
			buffer[length] = '\0';
			return buffer;
		}
		free(buffer);
	}
	int exeCap = 256;
	while (exeCap >= 2 && exeCap <= 1048576) {
		char *exeBuf = (char *)malloc((size_t)exeCap);
		if (!exeBuf) { return NULL; }
		ssize_t exeLen = readlink("/proc/self/exe", exeBuf, (size_t)(exeCap - 1));
		if (exeLen < 0) {
			free(exeBuf);
			return NULL;
		}
		if (exeLen < (ssize_t)(exeCap - 1)) {
			exeBuf[(int)exeLen] = '\0';
			return exeBuf;
		}
		free(exeBuf);
		exeCap *= 2;
	}
	return NULL;
#elif defined(__APPLE__)
	char **arguments = *_NSGetArgv();
	if (arguments && arguments[0]) {
		size_t size = strlen(arguments[0]) + 1;
		char *name = (char *)malloc(size);
		if (name) { memcpy(name, arguments[0], size); }
		return name;
	}
	uint32_t size = 0;
	(void)_NSGetExecutablePath(NULL, &size);
	if (size == 0 || size > 1048576u) { return NULL; }
	char *buffer = (char *)malloc((size_t)size);
	if (!buffer) { return NULL; }
	if (_NSGetExecutablePath(buffer, &size) != 0) {
		free(buffer);
		return NULL;
	}
	return buffer;
#else
	return NULL;
#endif
}

static inline int btrcPosixSetEnv(const char *name, const char *value, int overwrite) {
	return setenv(name, value, overwrite) == 0 ? 1 : 0;
}

static inline int btrcPosixUnsetEnv(const char *name) {
	return unsetenv(name) == 0 ? 1 : 0;
}

#endif
