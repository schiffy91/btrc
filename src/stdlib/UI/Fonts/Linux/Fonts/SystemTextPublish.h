#ifndef BTRC_SYSTEM_TEXT_PUBLISH_H
#define BTRC_SYSTEM_TEXT_PUBLISH_H

#include <stdbool.h>

typedef void *(*TextOpenDefaultFn)(double, double, bool);
typedef void *(*TextOpenFaceFn)(const char *, double, double);
typedef void (*TextReleaseFn)(void *);
typedef void *(*TextShapeLineFn)(void *, const char *, double, int);
typedef double (*TextMeasureFn)(void *, int);
typedef const unsigned char *(*TextPixelsFn)(void *);
typedef double (*TextCaretFn)(void *, int);
typedef int (*TextHitTestFn)(void *, double);

void btrcSystemTextPublish(TextOpenDefaultFn openDefault, TextOpenFaceFn open, TextReleaseFn closeFace,
                           TextShapeLineFn shape, TextReleaseFn closeRun, TextMeasureFn measure,
                           TextPixelsFn pixels, TextCaretFn caret, TextHitTestFn hitTest);

#endif
