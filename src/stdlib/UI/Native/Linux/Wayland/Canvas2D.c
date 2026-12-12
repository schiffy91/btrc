/* The canvas control of the Wayland provider. There is no 2D library to
 * hand the drawing to, so the provider's own rasterizer draws it into
 * memory once, at the control's backing size, and the scene composes those
 * pixels with the controls around it every time it presents the window.
 * The drawing is rasterized again only when it, the control's size or the
 * backing scale changes. */
#include "../../Shim/ShimBuiltinNames.h"
#include "Drawn.h"
#include "ButtonHost.h"
#include "../../Canvas2DRaster.h"
#include "../../Shim/Canvas2D.h"
#include "../../../Fonts/Linux/Fonts/SystemText.h"
#include <limits.h>
#include <stdlib.h>

typedef struct Canvas {
    BtrcCanvasList list;
    /* The last rasterization and what it was made for. */
    unsigned char *pixels;
    int width, height;
    double scale;
    bool current;
} Canvas;

/* The provider's text engine opens the desktop's sans face at two weights:
 * 400 and 500 draw regular, 600 and 700 draw bold. A line it cannot shape
 * is left out. */
static bool shape(void *context, const char *utf8, double size, int weight, double density, BtrcCanvasGlyphs *glyphs) {
    (void)context;
    BtrcSystemTextFont *font = btrcSystemTextOpenDefaultFont(size, density, weight >= 600);
    if (!font) { return false; }
    BtrcSystemTextRun *run = btrcSystemTextShapeLine(font, utf8, 0.0, BTRC_TEXT_UNBOUNDED);
    /* A run owns its raster and outlives its font. */
    btrcSystemTextCloseFont(font);
    if (!run) { return false; }
    int format = btrcSystemTextPixelFormat(run);
    bool known = format == BTRC_TEXT_MASK8 || format == BTRC_TEXT_STRAIGHT_RGBA8 || format == BTRC_TEXT_MASK8_RGBA8;
    const unsigned char *pixels = known ? btrcSystemTextPixels(run) : NULL;
    size_t plane = (size_t)btrcSystemTextInkWidth(run) * (size_t)btrcSystemTextInkHeight(run);
    *glyphs = (BtrcCanvasGlyphs){
        .pixels = pixels,
        .overlay = pixels && format == BTRC_TEXT_MASK8_RGBA8 ? pixels + plane : NULL,
        .width = btrcSystemTextInkWidth(run),
        .height = btrcSystemTextInkHeight(run),
        .left = btrcSystemTextInkLeft(run),
        .top = btrcSystemTextInkTop(run),
        .color = format == BTRC_TEXT_STRAIGHT_RGBA8,
        .ascent = btrcSystemTextAscent(run),
        .owner = run,
    };
    return true;
}

static void release(void *context, BtrcCanvasGlyphs *glyphs) {
    (void)context;
    btrcSystemTextCloseRun(glyphs->owner);
}

static const BtrcCanvasTextSource systemText = {NULL, shape, release};

static void forget(Canvas *canvas) {
    free(canvas->pixels);
    canvas->pixels = NULL;
    canvas->width = canvas->height = 0;
    canvas->current = false;
}

static void destroy(void *state) {
    Canvas *canvas = state;
    forget(canvas);
    btrcCanvasListReset(&canvas->list);
    free(canvas);
}

static const unsigned char *pixels(void *state, int width, int height, double scale) {
    Canvas *canvas = state;
    if (!canvas->list.checked || canvas->list.count == 0) { return NULL; }
    if (canvas->current && canvas->width == width && canvas->height == height && canvas->scale == scale) { return canvas->pixels; }
    if (width <= 0 || height <= 0 || width > INT_MAX / 4 / height) { return NULL; }
    if (canvas->width != width || canvas->height != height) {
        forget(canvas);
        canvas->pixels = malloc((size_t)width * (size_t)height * 4u);
        if (!canvas->pixels) { return NULL; }
        canvas->width = width;
        canvas->height = height;
    }
    canvas->scale = scale;
    /* A failure is a shortage of memory: show nothing now and try again at the next presentation. */
    canvas->current = btrcCanvasRasterize(&canvas->list, canvas->pixels, width, height, scale, &systemText);
    return canvas->current ? canvas->pixels : NULL;
}

static const BtrcWaylandDrawnMethods methods = {destroy, pixels};

BtrcShimControl *btrcShimCanvasCreate(unsigned int id) {
    Canvas *canvas = calloc(1, sizeof *canvas);
    return canvas ? btrcWaylandAdoptDrawn(id, canvas, &methods) : NULL;
}

void btrcShimCanvasBegin(BtrcShimControl *control) {
    Canvas *canvas = btrcWaylandDrawnState(control);
    if (!canvas) { return; }
    btrcCanvasListReset(&canvas->list);
    canvas->current = false;
}

void btrcShimCanvasNumber(BtrcShimControl *control, double value) {
    Canvas *canvas = btrcWaylandDrawnState(control);
    if (canvas) { btrcCanvasListNumber(&canvas->list, value); }
}

void btrcShimCanvasImage(BtrcShimControl *control, const unsigned char *rgba, int width, int height) {
    Canvas *canvas = btrcWaylandDrawnState(control);
    if (canvas) { btrcCanvasListImage(&canvas->list, rgba, width, height); }
}

bool btrcShimCanvasEnd(BtrcShimControl *control) {
    Canvas *canvas = btrcWaylandDrawnState(control);
    if (!canvas) { return false; }
    bool accepted = btrcCanvasListCheck(&canvas->list);
    canvas->current = false;
    /* The scene composes the window again and asks for the new pixels then. */
    btrcWaylandControlChanged(control);
    return accepted;
}
