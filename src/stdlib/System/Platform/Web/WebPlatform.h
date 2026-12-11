#ifndef BTRC_WEB_PLATFORM_H
#define BTRC_WEB_PLATFORM_H

#include <stdbool.h>

bool btrcWebPlatformIsAppleUserAgent(void);
int btrcWebPlatformCpuCount(void);
const char* btrcWebPlatformPreferredLanguage(void);

#endif
