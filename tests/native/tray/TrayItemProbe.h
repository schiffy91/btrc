#pragma once
#include <stdbool.h>

/* Test-only witness on macOS, independent of the tray provider: the status items
 * of this process, found through the windows AppKit keeps for them. */

/* How many status items this process holds, shown or hidden. */
long btrcTrayItemProbeCount(void);
/* How many of them AppKit reports as visible, or -1 when this macOS release does
 * not let the probe reach a status item from its window. */
long btrcTrayItemProbeVisibleCount(void);
/* Whether the button of the status item at `index` is described by `expected`:
 * "<title>|<tooltip>|<picture width>x<picture height>|<template, plain or none>",
 * the picture's size in points. A mismatch prints the real description to stderr. */
bool btrcTrayItemProbeMatches(long index, const char* expected);
