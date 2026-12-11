/* A canvas view's retained drawing, as native code keeps it: the numbers
 * Library.UI.Native.Canvas2D records, checked once, and the images they
 * name. Each platform's painter walks a checked list and never sees a
 * malformed one. */
#ifndef BTRC_CANVAS2D_LIST_H
#define BTRC_CANVAS2D_LIST_H

#include <stdbool.h>

/* The codes of Canvas2DCommand and Canvas2DPathStep. */
enum {
	BTRC_CANVAS_SAVE = 1,
	BTRC_CANVAS_RESTORE = 2,
	BTRC_CANVAS_TRANSFORM = 3,
	BTRC_CANVAS_CLIP_RECT = 4,
	BTRC_CANVAS_CLIP_ROUNDED_RECT = 5,
	BTRC_CANVAS_CLIP_PATH = 6,
	BTRC_CANVAS_FILL_COLOR = 7,
	BTRC_CANVAS_FILL_LINEAR = 8,
	BTRC_CANVAS_FILL_RADIAL = 9,
	BTRC_CANVAS_STROKE_COLOR = 10,
	BTRC_CANVAS_STROKE_WIDTH = 11,
	BTRC_CANVAS_FILL_RECT = 12,
	BTRC_CANVAS_STROKE_RECT = 13,
	BTRC_CANVAS_FILL_ROUNDED_RECT = 14,
	BTRC_CANVAS_STROKE_ROUNDED_RECT = 15,
	BTRC_CANVAS_FILL_PATH = 16,
	BTRC_CANVAS_STROKE_PATH = 17,
	BTRC_CANVAS_FILL_TEXT = 18,
	BTRC_CANVAS_DRAW_IMAGE = 19
};

enum { BTRC_CANVAS_MOVE = 0, BTRC_CANVAS_LINE = 1, BTRC_CANVAS_QUAD = 2, BTRC_CANVAS_CUBIC = 3, BTRC_CANVAS_CLOSE = 4 };

enum {
	BTRC_CANVAS_NUMBER_LIMIT = 4 * 1024 * 1024,
	BTRC_CANVAS_IMAGE_LIMIT = 256,
	BTRC_CANVAS_STOP_LIMIT = 16,
	BTRC_CANVAS_TEXT_LIMIT = 4096,
	BTRC_CANVAS_SAVE_LIMIT = 64
};

/* Straight-alpha RGBA rows, top row first. The list owns the copy. */
typedef struct BtrcCanvasImage {
	unsigned char *pixels;
	int width;
	int height;
} BtrcCanvasImage;

typedef struct BtrcCanvasList {
	double *numbers;
	int count;
	int capacity;
	BtrcCanvasImage images[BTRC_CANVAS_IMAGE_LIMIT];
	int imageCount;
	bool refused;
	bool checked;
} BtrcCanvasList;

/* Empty the list and free what it holds. A zeroed list is an empty one. */
void btrcCanvasListReset(BtrcCanvasList *list);

/* Append one number, or one image by copy. A list that runs out of memory or
 * room remembers it and fails its check. */
void btrcCanvasListNumber(BtrcCanvasList *list, double value);
void btrcCanvasListImage(BtrcCanvasList *list, const unsigned char *rgba, int width, int height);

/* Walk every command once: known codes, whole operands, finite numbers,
 * well-formed paths and gradients, image indexes in range, restores matched
 * by saves. False empties the list. Only a checked list replays. */
bool btrcCanvasListCheck(BtrcCanvasList *list);

typedef enum BtrcCanvasShapeKind { BTRC_CANVAS_RECT, BTRC_CANVAS_ROUNDED_RECT, BTRC_CANVAS_PATH } BtrcCanvasShapeKind;

/* What a fill, stroke or clip applies to. A path's steps are the codes and
 * points of Canvas2DPathStep; a rounded rectangle's radius is already cut to
 * half its shorter side. */
typedef struct BtrcCanvasShape {
	BtrcCanvasShapeKind kind;
	double x, y, width, height, radius;
	const double *steps;
	int stepCount;
} BtrcCanvasShape;

/* One gradient stop: an offset from 0 to 1 and channels from 0 to 255. */
typedef struct BtrcCanvasStop {
	double offset, red, green, blue, alpha;
} BtrcCanvasStop;

/* A platform's drawing calls. Every call gets `context` first. Channels are
 * 0 to 255. A paint set by fillColor, fillLinear or fillRadial stays until
 * the next of them; restore is always followed by the paints it brings back,
 * so a painter keeps no stack of paints. */
typedef struct BtrcCanvasPainter {
	void *context;
	void (*save)(void *context);
	void (*restore)(void *context);
	void (*transform)(void *context, const double matrix[6]);
	void (*clip)(void *context, const BtrcCanvasShape *shape);
	void (*fillColor)(void *context, const double rgba[4]);
	void (*fillLinear)(void *context, const double line[4], const BtrcCanvasStop *stops, int count);
	void (*fillRadial)(void *context, const double circle[3], const BtrcCanvasStop *stops, int count);
	void (*strokeColor)(void *context, const double rgba[4]);
	void (*strokeWidth)(void *context, double width);
	void (*fill)(void *context, const BtrcCanvasShape *shape);
	void (*stroke)(void *context, const BtrcCanvasShape *shape);
	void (*text)(void *context, const char *utf8, double x, double y, double size, int weight);
	void (*image)(void *context, int index, const BtrcCanvasImage *image, double x, double y, double width, double height);
} BtrcCanvasPainter;

/* Replay a checked list through a painter, then undo any save the list left
 * open. An unchecked list draws nothing. */
void btrcCanvasListReplay(const BtrcCanvasList *list, const BtrcCanvasPainter *painter);

#endif
