/* Draws a canvas list into memory with no help from a platform: the 2D path
 * of a provider that has none of its own. Portable C11, no platform headers.
 *
 * Fills are anti-aliased by exact area coverage under the nonzero winding
 * rule. A stroke is the union of one quadrilateral for each flattened
 * segment and one disc for each join and end, built in the drawing's own
 * coordinates, so it stays right under any transform. Where two outlines of
 * one shape cross inside a pixel, that pixel's coverage is approximate.
 * Curves are flattened to a tenth of a pixel. Images are sampled bilinearly
 * with no extra filtering when drawn much smaller than they are. */
#ifndef BTRC_CANVAS2D_RASTER_H
#define BTRC_CANVAS2D_RASTER_H

#include "Canvas2DList.h"

/* One rasterized line of text. `left` and `top` place the first pixel from
 * the pen at the baseline, in pixels, y downwards. */
typedef struct BtrcCanvasGlyphs {
	const unsigned char *pixels;
	int width, height;
	int left, top;
	/* False for one byte of coverage a pixel, true for straight-alpha RGBA. */
	bool color;
	/* Straight-alpha RGBA color glyphs of the same size, drawn over a
	 * coverage `pixels` layer, or NULL. */
	const unsigned char *overlay;
	/* The line's height above its baseline, in points. */
	double ascent;
	/* The source's own handle, given back to release. */
	void *owner;
} BtrcCanvasGlyphs;

/* Where text comes from: the caller's text engine. */
typedef struct BtrcCanvasTextSource {
	void *context;
	/* Rasterize one line at `size` points and `density` pixels to a point.
	 * False when the engine cannot draw this text; the line is then left out. */
	bool (*shape)(void *context, const char *utf8, double size, int weight, double density, BtrcCanvasGlyphs *glyphs);
	void (*release)(void *context, BtrcCanvasGlyphs *glyphs);
} BtrcCanvasTextSource;

/* Draw a checked list into `width` by `height` straight-alpha RGBA pixels,
 * top row first, `scale` pixels to a point. The pixels are cleared first.
 * False when memory runs out; the pixels are then transparent. */
bool btrcCanvasRasterize(const BtrcCanvasList *list, unsigned char *rgba, int width, int height, double scale, const BtrcCanvasTextSource *text);

#endif
