/* Draws a canvas list with Core Graphics and Core Text. AppKit and UIKit
 * share it: each hands over the context of its own layer-backed view. */
#ifndef BTRC_CANVAS2D_QUARTZ_H
#define BTRC_CANVAS2D_QUARTZ_H

#include "Canvas2DList.h"
#include <CoreGraphics/CoreGraphics.h>

typedef struct BtrcCanvasQuartz {
	BtrcCanvasList list;
	/* One decoded image for each of the list's, made the first time it is drawn. */
	CGImageRef images[BTRC_CANVAS_IMAGE_LIMIT];
} BtrcCanvasQuartz;

/* Empty the drawing and release its images. A zeroed value is an empty drawing. */
void btrcCanvasQuartzReset(BtrcCanvasQuartz *canvas);

/* Draw into a context whose origin is the view's top-left corner, with y
 * growing downwards and one unit to a point. */
void btrcCanvasQuartzDraw(BtrcCanvasQuartz *canvas, CGContextRef context);

#endif
