#ifndef BTRC_POSIX_PLATFORM_H
#define BTRC_POSIX_PLATFORM_H

#include <stdbool.h>
#include <stdint.h>

int btrcPlatformCpuCount(void);
uint64_t btrcPlatformTotalMemoryBytes(void);
bool btrcPlatformOpenPath(const char* path);
bool btrcPlatformRevealPath(const char* path);

#endif
