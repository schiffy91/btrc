#ifndef BTRC_STDLIB_TLS_LINUX_PEER_IDENTITY_H
#define BTRC_STDLIB_TLS_LINUX_PEER_IDENTITY_H

#include <arpa/inet.h>
#include <string.h>

static inline int btrcTlsParseIPv6(const char* text, int length, unsigned char* out16) {
	if (text == NULL || out16 == NULL || length <= 0 || length > 254) { return 0; }
	char spelling[255];
	memcpy(spelling, text, (size_t)length);
	spelling[length] = '\0';
	return inet_pton(AF_INET6, spelling, out16) == 1 ? 1 : 0;
}

#endif
