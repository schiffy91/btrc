#ifndef BTRC_CORE_MATH_NATIVE_H
#define BTRC_CORE_MATH_NATIVE_H
#include <float.h>
#include <math.h>
#include <stdbool.h>

static inline float btrcCoreMathInfinityFloat(void) { return (float)INFINITY; }
static inline double btrcCoreMathInfinityDouble(void) { return (double)INFINITY; }
static inline double btrcCoreMathMaxFiniteFloat(void) { return (double)FLT_MAX; }
static inline bool btrcCoreMathIsFiniteFloat(float x) { return isfinite(x); }
static inline bool btrcCoreMathIsFiniteDouble(double x) { return isfinite(x); }
static inline bool btrcCoreMathIsNanFloat(float x) { return isnan(x); }
static inline bool btrcCoreMathIsNanDouble(double x) { return isnan(x); }
#endif
