#ifndef BTRC_SYSTEM_PLATFORM_APPLE_LOCALE_H
#define BTRC_SYSTEM_PLATFORM_APPLE_LOCALE_H

#include <stddef.h>

/* Writes newline-separated UTF-8 preferred language tags into buf; returns bytes written. */
size_t btrcApplePreferredLanguages(char *buf, size_t cap);

#endif
