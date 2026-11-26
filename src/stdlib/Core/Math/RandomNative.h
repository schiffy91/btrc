#ifndef BTRC_CORE_RANDOM_NATIVE_H
#define BTRC_CORE_RANDOM_NATIVE_H
#include <time.h>

static inline unsigned long long btrcCoreRandomTimeEntropy(void) {
    return (unsigned long long)time(NULL) ^ ((unsigned long long)clock() << 32);
}
#endif
