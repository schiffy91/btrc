#pragma once
#include <CommonCrypto/CommonDigest.h>
#include <stdlib.h>

typedef struct BtrcAppleSHA256State {
	CC_SHA256_CTX ctx;
} *BtrcAppleSHA256Handle;

static inline BtrcAppleSHA256Handle btrcAppleSHA256Create(void) {
	BtrcAppleSHA256Handle state = calloc(1, sizeof(*state));
	if (state != NULL) { CC_SHA256_Init(&state->ctx); }
	return state;
}

static inline void btrcAppleSHA256Update(BtrcAppleSHA256Handle state, const unsigned char* data, CC_LONG length) {
	if (state != NULL && data != NULL && length > 0) { CC_SHA256_Update(&state->ctx, data, length); }
}

static inline int btrcAppleSHA256Finish(BtrcAppleSHA256Handle state, unsigned char* output) {
	if (state == NULL || output == NULL) { return 0; }
	return CC_SHA256_Final(output, &state->ctx) == 1 ? 1 : 0;
}

static inline void btrcAppleSHA256Destroy(BtrcAppleSHA256Handle state) { free(state); }
