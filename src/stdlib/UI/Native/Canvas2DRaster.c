#include "Canvas2DRaster.h"

#include <float.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { DISC_LIMIT = 180, CURVE_LIMIT = 512 };
static const double PI = 3.14159265358979323846;
/* How far a flattened curve may stray from the true one, in pixels. */
static const double FLATNESS = 0.1;

typedef struct Level {
	/* Points to pixels: (a x + c y + e, b x + d y + f). */
	double m[6];
	/* One byte of coverage a pixel, or NULL while nothing is clipped. */
	unsigned char *mask;
	bool ownsMask;
} Level;

typedef struct Paint {
	int kind;
	double color[4];
	double geometry[4];
	BtrcCanvasStop stops[BTRC_CANVAS_STOP_LIMIT];
	int stopCount;
} Paint;

/* Flattened figures in the drawing's coordinates. */
typedef struct Outline {
	double *points;
	int count, capacity;
	int *starts;
	bool *closed;
	bool *drawn;
	int figures, figureCapacity;
} Outline;

typedef struct Raster {
	unsigned char *pixels;
	int width, height;
	size_t stride;
	/* Signed area each edge adds to its pixel and the one after it. */
	float *area;
	/* The coverage of the shape being drawn, zero outside the box below. */
	unsigned char *cover;
	int left, top, right, bottom;
	Level levels[BTRC_CANVAS_SAVE_LIMIT + 1];
	int depth;
	Paint fill;
	double strokeColor[4];
	double strokeWidth;
	Outline outline;
	const BtrcCanvasTextSource *text;
	bool failed;
} Raster;

/* Anything that is not a number counts as low, so the result is always safe to cast. */
static double clampTo(double value, double low, double high) { return !(value >= low) ? low : value > high ? high : value; }

static Level *level(Raster *raster) { return &raster->levels[raster->depth]; }

static void apply(const double m[6], double x, double y, double *outX, double *outY) {
	*outX = m[0] * x + m[2] * y + m[4];
	*outY = m[1] * x + m[3] * y + m[5];
}

static bool invert(const double m[6], double inverse[6]) {
	double determinant = m[0] * m[3] - m[1] * m[2];
	if (!isfinite(determinant) || determinant == 0.0) { return false; }
	inverse[0] = m[3] / determinant;
	inverse[1] = -m[1] / determinant;
	inverse[2] = -m[2] / determinant;
	inverse[3] = m[0] / determinant;
	inverse[4] = -(inverse[0] * m[4] + inverse[2] * m[5]);
	inverse[5] = -(inverse[1] * m[4] + inverse[3] * m[5]);
	for (int index = 0; index < 6; ++index) { if (!isfinite(inverse[index])) { return false; } }
	return true;
}

/* The most a transform stretches any length. */
static double stretch(const double m[6]) { return sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2] + m[3] * m[3]); }

/* One edge of a figure, in pixels, added to the area buffer. */
static void edge(Raster *raster, double x0, double y0, double x1, double y1) {
	if (y0 == y1) { return; }
	double direction = 1.0;
	if (y0 > y1) {
		double x = x0, y = y0;
		x0 = x1; y0 = y1; x1 = x; y1 = y;
		direction = -1.0;
	}
	if (y1 <= 0.0 || y0 >= (double)raster->height) { return; }
	double slope = (x1 - x0) / (y1 - y0);
	double x = x0;
	if (y0 < 0.0) { x -= y0 * slope; y0 = 0.0; }
	if (y1 > (double)raster->height) { y1 = (double)raster->height; }
	double limit = (double)raster->width;
	int last = (int)ceil(y1);
	for (int y = (int)y0; y < last; ++y) {
		float *row = raster->area + (size_t)y * raster->stride;
		double rows = fmin((double)y + 1.0, y1) - fmax((double)y, y0);
		double next = x + slope * rows;
		double signedRows = rows * direction;
		/* An edge beyond a side still decides what is inside the surface. */
		double low = clampTo(fmin(x, next), 0.0, limit), high = clampTo(fmax(x, next), 0.0, limit);
		double lowFloor = floor(low), highCeil = ceil(high);
		int first = (int)lowFloor, end = (int)highCeil;
		if (end <= first + 1) {
			double middle = 0.5 * (low + high) - lowFloor;
			row[first] += (float)(signedRows - signedRows * middle);
			row[first + 1] += (float)(signedRows * middle);
		} else {
			double run = 1.0 / (high - low);
			double lead = low - lowFloor;
			double head = 0.5 * run * (1.0 - lead) * (1.0 - lead);
			double trail = high - highCeil + 1.0;
			double tail = 0.5 * run * trail * trail;
			row[first] += (float)(signedRows * head);
			if (end == first + 2) {
				row[first + 1] += (float)(signedRows * (1.0 - head - tail));
			} else {
				double second = run * (1.5 - lead);
				row[first + 1] += (float)(signedRows * (second - head));
				for (int column = first + 2; column < end - 1; ++column) { row[column] += (float)(signedRows * run); }
				double before = second + (double)(end - first - 3) * run;
				row[end - 1] += (float)(signedRows * (1.0 - before - tail));
			}
			row[end] += (float)(signedRows * tail);
		}
		x = next;
	}
}

/* The pixel box of a set of pixel-space points, cut to the surface. False when it is empty. */
typedef struct Box { int left, top, right, bottom; } Box;

static bool boxOf(const Raster *raster, const double *points, int count, Box *box) {
	double minX = DBL_MAX, minY = DBL_MAX, maxX = -DBL_MAX, maxY = -DBL_MAX;
	for (int index = 0; index < count; ++index) {
		double x = points[index * 2], y = points[index * 2 + 1];
		if (!isfinite(x) || !isfinite(y)) { return false; }
		if (x < minX) { minX = x; }
		if (x > maxX) { maxX = x; }
		if (y < minY) { minY = y; }
		if (y > maxY) { maxY = y; }
	}
	if (count == 0) { return false; }
	box->left = (int)floor(clampTo(minX, 0.0, (double)raster->width));
	box->right = (int)ceil(clampTo(maxX, 0.0, (double)raster->width));
	box->top = (int)floor(clampTo(minY, 0.0, (double)raster->height));
	box->bottom = (int)ceil(clampTo(maxY, 0.0, (double)raster->height));
	return box->top < box->bottom;
}

/* Turn the area buffer inside a box into coverage, keep the larger of it and
 * what the shape already covers, and leave the area buffer clean. */
static void settle(Raster *raster, Box box) {
	size_t clearFrom = (size_t)box.left, clearTo = (size_t)box.right + 2u;
	for (int y = box.top; y < box.bottom; ++y) {
		float *row = raster->area + (size_t)y * raster->stride;
		unsigned char *cover = raster->cover + (size_t)y * (size_t)raster->width;
		float sum = 0.0f;
		for (int x = box.left; x < box.right; ++x) {
			sum += row[x];
			float inside = fabsf(sum);
			unsigned char value = (unsigned char)((inside > 1.0f ? 1.0f : inside) * 255.0f + 0.5f);
			if (value > cover[x]) { cover[x] = value; }
		}
		memset(row + clearFrom, 0, (clearTo - clearFrom) * sizeof *row);
	}
	if (box.left >= box.right) { return; }
	if (raster->left >= raster->right) {
		raster->left = box.left; raster->top = box.top; raster->right = box.right; raster->bottom = box.bottom;
		return;
	}
	if (box.left < raster->left) { raster->left = box.left; }
	if (box.top < raster->top) { raster->top = box.top; }
	if (box.right > raster->right) { raster->right = box.right; }
	if (box.bottom > raster->bottom) { raster->bottom = box.bottom; }
}

/* Forget the shape's coverage once it has been used. */
static void wipe(Raster *raster) {
	for (int y = raster->top; y < raster->bottom && raster->left < raster->right; ++y) {
		memset(raster->cover + (size_t)y * (size_t)raster->width + (size_t)raster->left, 0, (size_t)(raster->right - raster->left));
	}
	raster->left = raster->top = raster->right = raster->bottom = 0;
}

/* Cover one closed figure given in the drawing's coordinates. */
static void piece(Raster *raster, const double *points, int count) {
	/* Zeroed: GCC at -O2 cannot see that boxOf reads only the `count` points written below. */
	double pixels[(DISC_LIMIT + 1) * 2] = {0};
	if (count < 1 || count > DISC_LIMIT) { return; }
	const double *m = level(raster)->m;
	for (int index = 0; index < count; ++index) { apply(m, points[index * 2], points[index * 2 + 1], &pixels[index * 2], &pixels[index * 2 + 1]); }
	Box box;
	if (!boxOf(raster, pixels, count, &box)) { return; }
	for (int index = 0; index < count; ++index) {
		int next = (index + 1) % count;
		edge(raster, pixels[index * 2], pixels[index * 2 + 1], pixels[next * 2], pixels[next * 2 + 1]);
	}
	settle(raster, box);
}

static bool addPoint(Raster *raster, double x, double y) {
	Outline *outline = &raster->outline;
	if (outline->count == outline->capacity) {
		int capacity = outline->capacity ? outline->capacity * 2 : 256;
		double *grown = outline->capacity <= INT_MAX / 4 ? realloc(outline->points, (size_t)capacity * 2u * sizeof *grown) : NULL;
		if (!grown) { raster->failed = true; return false; }
		outline->points = grown;
		outline->capacity = capacity;
	}
	outline->points[outline->count * 2] = x;
	outline->points[outline->count * 2 + 1] = y;
	++outline->count;
	return true;
}

static bool addFigure(Raster *raster) {
	Outline *outline = &raster->outline;
	if (outline->figures == outline->figureCapacity) {
		int capacity = outline->figureCapacity ? outline->figureCapacity * 2 : 16;
		int *starts = outline->figureCapacity <= INT_MAX / 4 ? realloc(outline->starts, (size_t)capacity * sizeof *starts) : NULL;
		if (starts) { outline->starts = starts; }
		bool *closed = starts ? realloc(outline->closed, (size_t)capacity * sizeof *closed) : NULL;
		if (closed) { outline->closed = closed; }
		bool *drawn = closed ? realloc(outline->drawn, (size_t)capacity * sizeof *drawn) : NULL;
		if (drawn) { outline->drawn = drawn; }
		if (!drawn) { raster->failed = true; return false; }
		outline->figureCapacity = capacity;
	}
	outline->starts[outline->figures] = outline->count;
	outline->closed[outline->figures] = false;
	outline->drawn[outline->figures] = false;
	++outline->figures;
	return true;
}

static int pieces(double bend, double tolerance) {
	double count = ceil(sqrt(bend / tolerance));
	return count < 1.0 ? 1 : count > (double)CURVE_LIMIT ? CURVE_LIMIT : (int)count;
}

static void addCubic(Raster *raster, const double from[2], const double *c, double tolerance) {
	double bendA = hypot(from[0] - 2.0 * c[0] + c[2], from[1] - 2.0 * c[1] + c[3]);
	double bendB = hypot(c[0] - 2.0 * c[2] + c[4], c[1] - 2.0 * c[3] + c[5]);
	int count = pieces(0.75 * fmax(bendA, bendB), tolerance);
	for (int index = 1; index <= count; ++index) {
		double t = (double)index / (double)count, s = 1.0 - t;
		double w0 = s * s * s, w1 = 3.0 * s * s * t, w2 = 3.0 * s * t * t, w3 = t * t * t;
		if (!addPoint(raster, w0 * from[0] + w1 * c[0] + w2 * c[2] + w3 * c[4], w0 * from[1] + w1 * c[1] + w2 * c[3] + w3 * c[5])) { return; }
	}
}

/* A quarter of a circle is this much of its radius along each tangent. */
static const double ARC = 0.5522847498307936;

/* Flatten a shape into figures of straight lines, in the drawing's coordinates. */
static void trace(Raster *raster, const BtrcCanvasShape *shape) {
	Outline *outline = &raster->outline;
	outline->count = 0;
	outline->figures = 0;
	double tolerance = FLATNESS / fmax(stretch(level(raster)->m), 1.0e-12);
	double x = shape->x, y = shape->y, w = shape->width, h = shape->height, r = shape->radius;
	if (shape->kind == BTRC_CANVAS_RECT) {
		if (!addFigure(raster)) { return; }
		outline->closed[0] = outline->drawn[0] = true;
		if (addPoint(raster, x, y) && addPoint(raster, x + w, y) && addPoint(raster, x + w, y + h)) { addPoint(raster, x, y + h); }
		return;
	}
	if (shape->kind == BTRC_CANVAS_ROUNDED_RECT) {
		if (!addFigure(raster)) { return; }
		outline->closed[0] = outline->drawn[0] = true;
		double k = r * ARC;
		double corners[4][8] = {
			{x + w - r, y, x + w - r + k, y, x + w, y + r - k, x + w, y + r},
			{x + w, y + h - r, x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h},
			{x + r, y + h, x + r - k, y + h, x, y + h - r + k, x, y + h - r},
			{x, y + r, x, y + r - k, x + r - k, y, x + r, y},
		};
		for (int corner = 0; corner < 4; ++corner) {
			if (!addPoint(raster, corners[corner][0], corners[corner][1])) { return; }
			addCubic(raster, corners[corner], corners[corner] + 2, tolerance);
			if (raster->failed) { return; }
		}
		return;
	}
	const double *s = shape->steps;
	double current[2] = {0.0, 0.0};
	int figure = 0;
	for (int at = 0; at < shape->stepCount && !raster->failed;) {
		int code = (int)s[at];
		/* A checked path starts with a move, so there is always a figure below. */
		if (code == BTRC_CANVAS_MOVE || outline->closed[figure]) {
			if (code == BTRC_CANVAS_CLOSE) { at += 1; continue; }
			/* A step after a close carries on from the closed figure's start. */
			double startX = code == BTRC_CANVAS_MOVE ? s[at + 1] : outline->points[outline->starts[figure] * 2];
			double startY = code == BTRC_CANVAS_MOVE ? s[at + 2] : outline->points[outline->starts[figure] * 2 + 1];
			if (!addFigure(raster) || !addPoint(raster, startX, startY)) { return; }
			figure = outline->figures - 1;
			current[0] = startX;
			current[1] = startY;
			if (code == BTRC_CANVAS_MOVE) { at += 3; continue; }
		}
		if (code == BTRC_CANVAS_LINE) {
			addPoint(raster, s[at + 1], s[at + 2]);
			current[0] = s[at + 1]; current[1] = s[at + 2];
			at += 3;
		} else if (code == BTRC_CANVAS_QUAD) {
			int count = pieces(hypot(current[0] - 2.0 * s[at + 1] + s[at + 3], current[1] - 2.0 * s[at + 2] + s[at + 4]) / 4.0, tolerance);
			for (int index = 1; index <= count; ++index) {
				double t = (double)index / (double)count, u = 1.0 - t;
				if (!addPoint(raster, u * u * current[0] + 2.0 * u * t * s[at + 1] + t * t * s[at + 3], u * u * current[1] + 2.0 * u * t * s[at + 2] + t * t * s[at + 4])) { return; }
			}
			current[0] = s[at + 3]; current[1] = s[at + 4];
			at += 5;
		} else if (code == BTRC_CANVAS_CUBIC) {
			addCubic(raster, current, s + at + 1, tolerance);
			current[0] = s[at + 5]; current[1] = s[at + 6];
			at += 7;
		} else {
			outline->closed[figure] = true;
			at += 1;
		}
		outline->drawn[figure] = true;
	}
}

static int figureEnd(const Outline *outline, int figure) { return figure + 1 < outline->figures ? outline->starts[figure + 1] : outline->count; }

/* Cover the inside of the traced outline: every figure closes itself. */
static void coverFill(Raster *raster) {
	Outline *outline = &raster->outline;
	if (raster->failed || outline->count == 0) { return; }
	const double *m = level(raster)->m;
	for (int index = 0; index < outline->count; ++index) {
		double *point = outline->points + index * 2;
		apply(m, point[0], point[1], &point[0], &point[1]);
	}
	Box box;
	if (!boxOf(raster, outline->points, outline->count, &box)) { return; }
	for (int figure = 0; figure < outline->figures; ++figure) {
		int start = outline->starts[figure], end = figureEnd(outline, figure);
		for (int index = start; index < end; ++index) {
			int next = index + 1 < end ? index + 1 : start;
			edge(raster, outline->points[index * 2], outline->points[index * 2 + 1], outline->points[next * 2], outline->points[next * 2 + 1]);
		}
	}
	settle(raster, box);
}

static void disc(Raster *raster, double x, double y, double radius, int sides) {
	double points[DISC_LIMIT * 2];
	for (int index = 0; index < sides; ++index) {
		double angle = 2.0 * PI * (double)index / (double)sides;
		points[index * 2] = x + radius * cos(angle);
		points[index * 2 + 1] = y + radius * sin(angle);
	}
	piece(raster, points, sides);
}

/* Cover a stroke of the traced outline: a quadrilateral along each segment
 * and a disc wherever two meet at an angle or the line ends. */
static void coverStroke(Raster *raster) {
	Outline *outline = &raster->outline;
	if (raster->failed) { return; }
	double half = raster->strokeWidth / 2.0;
	double pixels = half * stretch(level(raster)->m);
	if (!(pixels > 0.0) || !isfinite(pixels)) { return; }
	int sides = 8;
	if (pixels > FLATNESS) {
		double wanted = ceil(PI / acos(1.0 - FLATNESS / pixels));
		sides = wanted < 8.0 ? 8 : wanted > (double)DISC_LIMIT ? DISC_LIMIT : (int)wanted;
	}
	for (int figure = 0; figure < outline->figures; ++figure) {
		if (!outline->drawn[figure]) { continue; }
		int start = outline->starts[figure], count = figureEnd(outline, figure) - start;
		const double *points = outline->points + start * 2;
		bool closed = outline->closed[figure];
		int segments = closed ? count : count - 1;
		double lastX = 0.0, lastY = 0.0;
		bool hasLast = false;
		for (int index = 0; index < segments; ++index) {
			const double *from = points + index * 2, *to = points + ((index + 1) % count) * 2;
			double dx = to[0] - from[0], dy = to[1] - from[1];
			double length = hypot(dx, dy);
			if (!(length > 0.0)) { continue; }
			dx /= length; dy /= length;
			double quad[8] = {
				from[0] - dy * half, from[1] + dx * half, to[0] - dy * half, to[1] + dx * half,
				to[0] + dy * half, to[1] - dx * half, from[0] + dy * half, from[1] - dx * half,
			};
			piece(raster, quad, 4);
			/* A join too slight to leave a gap a pixel could show needs no disc. */
			bool turns = !hasLast || fabs(lastX * dy - lastY * dx) * pixels > 0.02 || lastX * dx + lastY * dy < 0.0;
			if (turns) { disc(raster, from[0], from[1], half, sides); }
			lastX = dx; lastY = dy;
			hasLast = true;
		}
		/* The far end, and a figure with no length at all: round ends make it a dot. */
		const double *end = points + (closed ? 0 : (count - 1) * 2);
		disc(raster, end[0], end[1], half, sides);
	}
}

/* The colour of the paint at a pixel's centre: straight, each channel 0 to 1. */
static void colorAt(const Paint *paint, const double inverse[6], int x, int y, double color[4]) {
	if (paint->kind == BTRC_CANVAS_FILL_COLOR) { memcpy(color, paint->color, 4 * sizeof *color); return; }
	double px, py, t;
	apply(inverse, (double)x + 0.5, (double)y + 0.5, &px, &py);
	const double *g = paint->geometry;
	if (paint->kind == BTRC_CANVAS_FILL_RADIAL) {
		t = hypot(px - g[0], py - g[1]) / g[2];
	} else {
		double dx = g[2] - g[0], dy = g[3] - g[1];
		double squared = dx * dx + dy * dy;
		t = squared > 0.0 ? ((px - g[0]) * dx + (py - g[1]) * dy) / squared : 1.0;
	}
	const BtrcCanvasStop *stops = paint->stops;
	int last = paint->stopCount - 1;
	const BtrcCanvasStop *low = &stops[last], *high = &stops[last];
	double mix = 0.0;
	if (!(t > stops[0].offset)) { low = high = &stops[0]; }
	else if (t < stops[last].offset) {
		int index = 0;
		while (index + 1 < last && stops[index + 1].offset <= t) { ++index; }
		low = &stops[index];
		high = &stops[index + 1];
		mix = high->offset > low->offset ? (t - low->offset) / (high->offset - low->offset) : 1.0;
	}
	color[0] = (low->red + (high->red - low->red) * mix) / 255.0;
	color[1] = (low->green + (high->green - low->green) * mix) / 255.0;
	color[2] = (low->blue + (high->blue - low->blue) * mix) / 255.0;
	color[3] = (low->alpha + (high->alpha - low->alpha) * mix) / 255.0;
}

/* Source over, into a premultiplied pixel. `amount` is coverage from 0 to 1. */
static void blend(unsigned char *pixel, const double color[4], double amount) {
	double alpha = color[3] * amount;
	if (!(alpha > 0.0)) { return; }
	double keep = 1.0 - alpha;
	for (int channel = 0; channel < 3; ++channel) { pixel[channel] = (unsigned char)(color[channel] * alpha * 255.0 + (double)pixel[channel] * keep + 0.5); }
	pixel[3] = (unsigned char)(alpha * 255.0 + (double)pixel[3] * keep + 0.5);
}

/* Paint the covered pixels and forget the coverage. */
static void pour(Raster *raster, const Paint *paint) {
	double inverse[6] = {0.0};
	const unsigned char *mask = level(raster)->mask;
	if (raster->left < raster->right && (paint->kind == BTRC_CANVAS_FILL_COLOR || invert(level(raster)->m, inverse))) {
		for (int y = raster->top; y < raster->bottom; ++y) {
			size_t row = (size_t)y * (size_t)raster->width;
			for (int x = raster->left; x < raster->right; ++x) {
				unsigned covered = raster->cover[row + (size_t)x];
				if (mask) { covered = (covered * mask[row + (size_t)x] + 127u) / 255u; }
				if (!covered) { continue; }
				double color[4];
				colorAt(paint, inverse, x, y, color);
				blend(raster->pixels + (row + (size_t)x) * 4u, color, (double)covered / 255.0);
			}
		}
	}
	wipe(raster);
}

static void save(void *context) {
	Raster *raster = context;
	raster->levels[raster->depth + 1] = raster->levels[raster->depth];
	++raster->depth;
	level(raster)->ownsMask = false;
}

static void restore(void *context) {
	Raster *raster = context;
	if (level(raster)->ownsMask) { free(level(raster)->mask); }
	--raster->depth;
}

static void transform(void *context, const double t[6]) {
	double *m = level(context)->m;
	double next[6] = {
		m[0] * t[0] + m[2] * t[1], m[1] * t[0] + m[3] * t[1],
		m[0] * t[2] + m[2] * t[3], m[1] * t[2] + m[3] * t[3],
		m[0] * t[4] + m[2] * t[5] + m[4], m[1] * t[4] + m[3] * t[5] + m[5],
	};
	memcpy(m, next, sizeof next);
}

static void clip(void *context, const BtrcCanvasShape *shape) {
	Raster *raster = context;
	trace(raster, shape);
	coverFill(raster);
	if (raster->failed) { wipe(raster); return; }
	size_t size = (size_t)raster->width * (size_t)raster->height;
	unsigned char *mask = calloc(size, 1);
	if (!mask) { raster->failed = true; wipe(raster); return; }
	Level *current = level(raster);
	for (int y = raster->top; y < raster->bottom; ++y) {
		size_t row = (size_t)y * (size_t)raster->width;
		for (int x = raster->left; x < raster->right; ++x) {
			unsigned covered = raster->cover[row + (size_t)x];
			mask[row + (size_t)x] = (unsigned char)(current->mask ? (covered * current->mask[row + (size_t)x] + 127u) / 255u : covered);
		}
	}
	if (current->ownsMask) { free(current->mask); }
	current->mask = mask;
	current->ownsMask = true;
	wipe(raster);
}

static void unit(const double rgba[4], double color[4]) {
	for (int channel = 0; channel < 4; ++channel) { color[channel] = rgba[channel] / 255.0; }
}

static void fillColor(void *context, const double rgba[4]) {
	Raster *raster = context;
	raster->fill.kind = BTRC_CANVAS_FILL_COLOR;
	unit(rgba, raster->fill.color);
}

static void fillGradient(Raster *raster, int kind, const double *geometry, int numbers, const BtrcCanvasStop *stops, int count) {
	raster->fill.kind = kind;
	memcpy(raster->fill.geometry, geometry, (size_t)numbers * sizeof *geometry);
	memcpy(raster->fill.stops, stops, (size_t)count * sizeof *stops);
	raster->fill.stopCount = count;
}

static void fillLinear(void *context, const double line[4], const BtrcCanvasStop *stops, int count) { fillGradient(context, BTRC_CANVAS_FILL_LINEAR, line, 4, stops, count); }

static void fillRadial(void *context, const double circle[3], const BtrcCanvasStop *stops, int count) { fillGradient(context, BTRC_CANVAS_FILL_RADIAL, circle, 3, stops, count); }

static void strokeColor(void *context, const double rgba[4]) { unit(rgba, ((Raster *)context)->strokeColor); }

static void strokeWidth(void *context, double width) { ((Raster *)context)->strokeWidth = width; }

static void fill(void *context, const BtrcCanvasShape *shape) {
	Raster *raster = context;
	trace(raster, shape);
	coverFill(raster);
	pour(raster, &raster->fill);
}

static void stroke(void *context, const BtrcCanvasShape *shape) {
	Raster *raster = context;
	trace(raster, shape);
	coverStroke(raster);
	Paint paint = {.kind = BTRC_CANVAS_FILL_COLOR};
	memcpy(paint.color, raster->strokeColor, sizeof paint.color);
	pour(raster, &paint);
}

/* Cover a rectangle of the drawing's coordinates, for what is then sampled into it. */
static void coverBox(Raster *raster, double x, double y, double width, double height) {
	double corners[8] = {x, y, x + width, y, x + width, y + height, x, y + height};
	piece(raster, corners, 4);
}

/* One premultiplied sample of straight RGBA rows, between pixel centres, with the edge pixels repeated. */
static void sampleImage(const BtrcCanvasImage *image, double u, double v, double color[4]) {
	u = clampTo(u, 0.0, (double)(image->width - 1));
	v = clampTo(v, 0.0, (double)(image->height - 1));
	int left = (int)u, top = (int)v;
	double fx = u - (double)left, fy = v - (double)top;
	double sum[4] = {0.0, 0.0, 0.0, 0.0};
	for (int j = 0; j < 2; ++j) {
		int row = top + j < image->height ? top + j : top;
		for (int i = 0; i < 2; ++i) {
			int column = left + i < image->width ? left + i : left;
			const unsigned char *source = image->pixels + ((size_t)row * (size_t)image->width + (size_t)column) * 4u;
			double weight = (i ? fx : 1.0 - fx) * (j ? fy : 1.0 - fy);
			double alpha = (double)source[3] / 255.0 * weight;
			sum[0] += (double)source[0] / 255.0 * alpha;
			sum[1] += (double)source[1] / 255.0 * alpha;
			sum[2] += (double)source[2] / 255.0 * alpha;
			sum[3] += alpha;
		}
	}
	color[3] = sum[3];
	for (int channel = 0; channel < 3; ++channel) { color[channel] = sum[3] > 0.0 ? sum[channel] / sum[3] : 0.0; }
}

static void image(void *context, int index, const BtrcCanvasImage *source, double x, double y, double width, double height) {
	Raster *raster = context;
	(void)index;
	double inverse[6];
	coverBox(raster, x, y, width, height);
	const unsigned char *mask = level(raster)->mask;
	if (raster->left < raster->right && invert(level(raster)->m, inverse)) {
		for (int py = raster->top; py < raster->bottom; ++py) {
			size_t row = (size_t)py * (size_t)raster->width;
			for (int px = raster->left; px < raster->right; ++px) {
				unsigned covered = raster->cover[row + (size_t)px];
				if (mask) { covered = (covered * mask[row + (size_t)px] + 127u) / 255u; }
				if (!covered) { continue; }
				double ux, uy, color[4];
				apply(inverse, (double)px + 0.5, (double)py + 0.5, &ux, &uy);
				sampleImage(source, (ux - x) / width * (double)source->width - 0.5, (uy - y) / height * (double)source->height - 0.5, color);
				blend(raster->pixels + (row + (size_t)px) * 4u, color, (double)covered / 255.0);
			}
		}
	}
	wipe(raster);
}

/* The coverage (and, for colour glyphs, the colour) of a line's bitmap at a point between its pixel centres. Outside it there is none. */
static double sampleGlyphs(const BtrcCanvasGlyphs *glyphs, double u, double v, double color[3]) {
	double left = floor(u), top = floor(v);
	double fx = u - left, fy = v - top;
	double coverage = 0.0, sum[3] = {0.0, 0.0, 0.0};
	for (int j = 0; j < 2; ++j) {
		for (int i = 0; i < 2; ++i) {
			double column = left + (double)i, row = top + (double)j;
			if (column < 0.0 || row < 0.0 || column >= (double)glyphs->width || row >= (double)glyphs->height) { continue; }
			size_t at = (size_t)row * (size_t)glyphs->width + (size_t)column;
			double weight = (i ? fx : 1.0 - fx) * (j ? fy : 1.0 - fy);
			if (!glyphs->color) { coverage += (double)glyphs->pixels[at] / 255.0 * weight; continue; }
			const unsigned char *source = glyphs->pixels + at * 4u;
			double alpha = (double)source[3] / 255.0 * weight;
			for (int channel = 0; channel < 3; ++channel) { sum[channel] += (double)source[channel] / 255.0 * alpha; }
			coverage += alpha;
		}
	}
	if (glyphs->color && coverage > 0.0) { for (int channel = 0; channel < 3; ++channel) { color[channel] = sum[channel] / coverage; } }
	return coverage;
}

static void drawText(void *context, const char *utf8, double x, double y, double size, int weight) {
	Raster *raster = context;
	const double *m = level(raster)->m;
	if (!raster->text) { return; }
	/* Rasterize at the size the line has on the surface, so an upright line needs no resampling. */
	double density = sqrt(fabs(m[0] * m[3] - m[1] * m[2]));
	if (!(density > 0.0) || !isfinite(density) || size * density > 4096.0) { return; }
	BtrcCanvasGlyphs glyphs = {0};
	if (!raster->text->shape(raster->text->context, utf8, size, weight, density, &glyphs)) { return; }
	if (glyphs.pixels && glyphs.width > 0 && glyphs.height > 0) {
		/* Bitmap pixel (i, j) covers the drawing's square from origin + (i, j) / density. */
		double originX = x + (double)glyphs.left / density, originY = y + glyphs.ascent + (double)glyphs.top / density;
		double toPixels[6] = {m[0] / density, m[1] / density, m[2] / density, m[3] / density, 0.0, 0.0};
		apply(m, originX, originY, &toPixels[4], &toPixels[5]);
		bool upright = fabs(toPixels[0] - 1.0) < 1.0e-6 && fabs(toPixels[3] - 1.0) < 1.0e-6 && fabs(toPixels[1]) < 1.0e-6 && fabs(toPixels[2]) < 1.0e-6;
		if (upright) {
			/* Keep the engine's own pixels: put the bitmap on the pixel grid. */
			toPixels[0] = toPixels[3] = 1.0;
			toPixels[1] = toPixels[2] = 0.0;
			toPixels[4] = floor(toPixels[4] + 0.5);
			toPixels[5] = floor(toPixels[5] + 0.5);
		}
		double corners[8], fromPixels[6], paintInverse[6] = {0.0};
		apply(toPixels, -1.0, -1.0, &corners[0], &corners[1]);
		apply(toPixels, (double)glyphs.width + 1.0, -1.0, &corners[2], &corners[3]);
		apply(toPixels, (double)glyphs.width + 1.0, (double)glyphs.height + 1.0, &corners[4], &corners[5]);
		apply(toPixels, -1.0, (double)glyphs.height + 1.0, &corners[6], &corners[7]);
		Box box;
		bool solid = raster->fill.kind == BTRC_CANVAS_FILL_COLOR;
		if (boxOf(raster, corners, 4, &box) && box.left < box.right && invert(toPixels, fromPixels) && (solid || invert(m, paintInverse))) {
			const unsigned char *mask = level(raster)->mask;
			/* A coverage layer, then any color glyphs over it. */
			BtrcCanvasGlyphs layer = glyphs;
			for (int pass = 0; pass < 2; ++pass) {
				if (pass == 1) {
					if (!glyphs.overlay || glyphs.color) { break; }
					layer.pixels = glyphs.overlay;
					layer.color = true;
				}
				for (int py = box.top; py < box.bottom; ++py) {
					size_t row = (size_t)py * (size_t)raster->width;
					for (int px = box.left; px < box.right; ++px) {
						double u, v, color[4];
						apply(fromPixels, (double)px + 0.5, (double)py + 0.5, &u, &v);
						colorAt(&raster->fill, paintInverse, px, py, color);
						double coverage = sampleGlyphs(&layer, u - 0.5, v - 0.5, color);
						if (mask) { coverage *= (double)mask[row + (size_t)px] / 255.0; }
						blend(raster->pixels + (row + (size_t)px) * 4u, color, coverage);
					}
				}
			}
		}
	}
	raster->text->release(raster->text->context, &glyphs);
}

bool btrcCanvasRasterize(const BtrcCanvasList *list, unsigned char *rgba, int width, int height, double scale, const BtrcCanvasTextSource *source) {
	if (!rgba || width <= 0 || height <= 0 || width > 32768 || height > 32768 || !(scale > 0.0) || !isfinite(scale)) { return false; }
	size_t count = (size_t)width * (size_t)height;
	memset(rgba, 0, count * 4u);
	Raster *raster = calloc(1, sizeof *raster);
	if (!raster) { return false; }
	raster->pixels = rgba;
	raster->width = width;
	raster->height = height;
	raster->stride = (size_t)width + 2u;
	raster->area = calloc(raster->stride * (size_t)height, sizeof *raster->area);
	raster->cover = calloc(count, 1);
	raster->text = source;
	raster->levels[0].m[0] = raster->levels[0].m[3] = scale;
	raster->fill.kind = BTRC_CANVAS_FILL_COLOR;
	raster->fill.color[3] = 1.0;
	raster->strokeColor[3] = 1.0;
	raster->strokeWidth = 1.0;
	raster->failed = !raster->area || !raster->cover;
	if (!raster->failed) {
		BtrcCanvasPainter painter = {raster, save, restore, transform, clip, fillColor, fillLinear, fillRadial, strokeColor, strokeWidth, fill, stroke, drawText, image};
		btrcCanvasListReplay(list, &painter);
	}
	if (raster->levels[0].ownsMask) { free(raster->levels[0].mask); }
	bool drawn = !raster->failed;
	free(raster->outline.points);
	free(raster->outline.starts);
	free(raster->outline.closed);
	free(raster->outline.drawn);
	free(raster->area);
	free(raster->cover);
	free(raster);
	if (!drawn) { memset(rgba, 0, count * 4u); return false; }
	/* The surface was composed premultiplied; hand it back straight. */
	for (size_t index = 0; index < count; ++index) {
		unsigned char *pixel = rgba + index * 4u;
		unsigned alpha = pixel[3];
		if (alpha == 0u || alpha == 255u) { if (!alpha) { pixel[0] = pixel[1] = pixel[2] = 0; } continue; }
		for (int channel = 0; channel < 3; ++channel) {
			unsigned value = ((unsigned)pixel[channel] * 255u + alpha / 2u) / alpha;
			pixel[channel] = (unsigned char)(value > 255u ? 255u : value);
		}
	}
	return true;
}
