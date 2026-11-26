#pragma once
#include <stdlib.h>

static inline void btrcAppleRandomFill(unsigned char* out, int length) {
	if (out != NULL && length > 0) { arc4random_buf(out, (size_t)length); }
}
