#ifndef BTRC_CRYPTO_AFALG_SHA256_H
#define BTRC_CRYPTO_AFALG_SHA256_H
#include <stddef.h>

/* Computes SHA-256 via Linux/Android kernel AF_ALG socket. Returns 1 on success, 0 if unavailable. */
int btrcLinuxKernelSHA256(const unsigned char* data, size_t len, unsigned char out32[32]);

#endif
