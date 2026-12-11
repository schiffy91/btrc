/* The canvas control of the shim provider: one recorded drawing that the
 * platform keeps and redraws itself. Each platform implements these once, on
 * its own accelerated 2D path. UI thread only.
 *
 * A drawing arrives between Begin and End as the numbers of
 * Library.UI.Native.Canvas2D and the images they name, in order. Images come
 * before the numbers that name them. Canvas2DList.h checks the numbers and
 * walks them. */
#pragma once

#include "ShimControls.h"
#include <stdbool.h>

/* A control that is placed, clipped, hidden and destroyed like any other
 * (btrcShimControlDestroy). It starts empty and transparent. */
BtrcShimControl *btrcShimCanvasCreate(unsigned int id);

/* Forget the current drawing and start receiving the next. */
void btrcShimCanvasBegin(BtrcShimControl *canvas);

/* Append one number of the drawing. */
void btrcShimCanvasNumber(BtrcShimControl *canvas, double value);

/* Append one image, copied: straight-alpha RGBA rows, top row first. */
void btrcShimCanvasImage(BtrcShimControl *canvas, const unsigned char *rgba, int width, int height);

/* Check the drawing and show it. False when it is malformed or too large;
 * the control is then empty. */
bool btrcShimCanvasEnd(BtrcShimControl *canvas);
