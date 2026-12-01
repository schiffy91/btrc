#include "Win32SHA256.h"
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>

int btrcWin32SHA256(const unsigned char* data, size_t len, unsigned char out32[32]) {
	if (!out32) { return 0; }
	BCRYPT_ALG_HANDLE alg = NULL;
	BCRYPT_HASH_HANDLE hash = NULL;
	int ok = 0;
	if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) == 0) {
		if (BCryptCreateHash(alg, &hash, NULL, 0, NULL, 0, 0) == 0) {
			if (len == 0 || BCryptHashData(hash, (PUCHAR)data, (ULONG)len, 0) == 0) {
				if (BCryptFinishHash(hash, out32, 32u, 0) == 0) { ok = 1; }
			}
			BCryptDestroyHash(hash);
		}
		BCryptCloseAlgorithmProvider(alg, 0);
	}
	return ok;
}
#else
int btrcWin32SHA256(const unsigned char* data, size_t len, unsigned char out32[32]) {
	(void)data; (void)len; (void)out32; return 0;
}
#endif
