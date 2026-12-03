#ifndef BTRC_WAYLAND_UNICODE_BRIDGE_H
#define BTRC_WAYLAND_UNICODE_BRIDGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef int (*BtrcWaylandGraphemeFn)(const char *text, size_t bytes, uint32_t **outOffsets, size_t *outCount);
typedef int (*BtrcWaylandLineBreakFn)(const char *text, size_t bytes, uint32_t **outOffsets, bool **outMandatory,
                                      size_t *outCount);

void btrcWaylandUnicodePublish(BtrcWaylandGraphemeFn graphemeFn, BtrcWaylandLineBreakFn lineBreakFn);

#endif
