#ifndef BTRC_WEB_DOM_CANVAS2D_H
#define BTRC_WEB_DOM_CANVAS2D_H
/* The canvas view on the web: a <canvas> whose 2D context replays one
 * recorded drawing.
 *
 * A drawing arrives between Begin and End as the numbers of
 * Library.UI.Native.Canvas2D and the images they name, images first.
 * Canvas2DList.h checks the numbers; only a checked drawing reaches the
 * page. The page keeps its own copy and redraws from it whenever the
 * element's size or the display's pixel ratio changes, so the program draws
 * once. Coordinates are CSS pixels from the element's top-left corner and
 * the backing store is sized in device pixels.
 *
 * Built for a host there is no page: the checked drawing is kept and the
 * Test functions read it back. */

#include <stdbool.h>

enum { BTRC_WEB_DOM_CANVAS2D_VIEW_LIMIT = 256 };

/* A new, empty and transparent <canvas> element, or 0 when the page already
 * has BTRC_WEB_DOM_CANVAS2D_VIEW_LIMIT of them or the element cannot be made. */
int btrcWebDomCanvas2DCreate(void);

/* Forget the drawing and the view. Call it before the element is destroyed. */
void btrcWebDomCanvas2DRelease(int elementId);

/* Forget the current drawing and start receiving the next. */
void btrcWebDomCanvas2DBegin(int elementId);

/* Append one number of the drawing. */
void btrcWebDomCanvas2DNumber(int elementId, double value);

/* Append one image, copied: straight-alpha RGBA rows, top row first. */
void btrcWebDomCanvas2DImage(int elementId, const unsigned char* rgba, int width, int height);

/* Check the drawing and show it. False when it is malformed or too large;
 * the element is then empty. */
bool btrcWebDomCanvas2DEnd(int elementId);

/* Host builds only. How many numbers and images the view's checked drawing
 * holds, one of the numbers, and how many drawings the view has shown. */
int btrcWebDomCanvas2DTestNumberCount(int elementId);
double btrcWebDomCanvas2DTestNumber(int elementId, int index);
int btrcWebDomCanvas2DTestImageCount(int elementId);
int btrcWebDomCanvas2DTestShownCount(int elementId);

#endif
