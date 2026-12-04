#ifndef BTRC_WAYLAND_TEXT_LAYOUT_BRIDGE_H
#define BTRC_WAYLAND_TEXT_LAYOUT_BRIDGE_H

#include <stddef.h>

typedef size_t (*BtrcWaylandSeparatorSizeFn)(const char *text, size_t end);
typedef double (*BtrcWaylandTabAdvanceFn)(double currentAdvance, double tabWidth, double availableWidth);

void btrcWaylandTextLayoutPublish(BtrcWaylandSeparatorSizeFn separatorFn, BtrcWaylandTabAdvanceFn tabAdvanceFn);

#endif
