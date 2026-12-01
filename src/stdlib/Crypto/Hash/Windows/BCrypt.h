#pragma once

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <bcrypt.h>
#include <stdlib.h>

typedef struct BtrcWin32SHA256State {
	BCRYPT_ALG_HANDLE alg;
	BCRYPT_HASH_HANDLE hash;
} *BtrcWin32SHA256Handle;

static inline BtrcWin32SHA256Handle btrcWin32SHA256Create(void) {
	BtrcWin32SHA256Handle state = (BtrcWin32SHA256Handle)calloc(1, sizeof(*state));
	if (state == NULL) { return NULL; }
	if (BCryptOpenAlgorithmProvider(&state->alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) < 0) {
		free(state);
		return NULL;
	}
	if (BCryptCreateHash(state->alg, &state->hash, NULL, 0, NULL, 0, 0) < 0) {
		BCryptCloseAlgorithmProvider(state->alg, 0);
		free(state);
		return NULL;
	}
	return state;
}

static inline int btrcWin32SHA256Update(BtrcWin32SHA256Handle state, const unsigned char* data, int length) {
	if (state == NULL) { return 0; }
	if (data == NULL || length <= 0) { return 1; }
	return BCryptHashData(state->hash, (PUCHAR)data, (ULONG)length, 0) >= 0 ? 1 : 0;
}

static inline int btrcWin32SHA256Finish(BtrcWin32SHA256Handle state, unsigned char* output) {
	if (state == NULL || output == NULL) { return 0; }
	return BCryptFinishHash(state->hash, (PUCHAR)output, 32u, 0) >= 0 ? 1 : 0;
}

static inline void btrcWin32SHA256Destroy(BtrcWin32SHA256Handle state) {
	if (state == NULL) { return; }
	if (state->hash != NULL) { BCryptDestroyHash(state->hash); }
	if (state->alg != NULL) { BCryptCloseAlgorithmProvider(state->alg, 0); }
	free(state);
}
