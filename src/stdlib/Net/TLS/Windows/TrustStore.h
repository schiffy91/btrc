#ifndef BTRC_STDLIB_TLS_WINDOWS_TRUST_STORE_H
#define BTRC_STDLIB_TLS_WINDOWS_TRUST_STORE_H

/* Plain C11 ABI for Windows CryptoAPI ROOT trust store and UTF-8 CA file reads. */
typedef struct BtrcTlsWinBufferStorage *BtrcTlsWinBuffer;

void btrcTlsWinBufferRelease(BtrcTlsWinBuffer buf);
int btrcTlsWinBufferLength(BtrcTlsWinBuffer buf);
const unsigned char* btrcTlsWinBufferBytes(BtrcTlsWinBuffer buf);
BtrcTlsWinBuffer btrcTlsWinReadFile(const char* path);
int btrcTlsWinIsDirectory(const char* path);
int btrcTlsWinStatStatus(const char* path);
BtrcTlsWinBuffer btrcTlsWinSystemAnchors(void);

#endif
