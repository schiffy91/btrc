#ifndef BTRC_CRYPTO_WIN32_SHA256_H
#define BTRC_CRYPTO_WIN32_SHA256_H
#include <stddef.h>

/* Computes SHA-256 via Windows CNG (BCrypt). Returns 1 on success, 0 on failure. */
int btrcWin32SHA256(const unsigned char* data, size_t len, unsigned char out32[32]);

#endif
